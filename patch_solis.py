#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Reproducible binary patcher for Skyroam Solis Lite (S018L / GVQS018L / MT6739V).
Reads untouched factory dumps from ./dump/ and atomically generates patched images in ./work/:
  1. work/boot_permissive.img:
       Patches 2 bytes inside the `init` ELF member of the ramdisk cpio archive
       (security_setenforce: `mov r4, r0` -> `movs r4, #0`), preserving all cpio metadata.
       Explicitly zero-pads past any trailing factory MediaTek cert1/cert2 records so no
       stale signature tail remains on flash.
  2. work/sys_blk_adbd_code.bin (4 KiB ext4 block for /system/bin/adbd offset 0x3660):
       Patches 4 bytes in adbd_main (`bl minijail_new` -> `b +0x60; nop`), skipping UID/GID/cap drop.
  3. work/sys_blk_adbd_data.bin (4 KiB ext4 block for /system/bin/adbd offset 0xd1124):
       Patches 1 byte (`auth_required = 1` -> `0`), disabling ADB RSA key challenge.
  4. work/sys_blk_prop.bin (4 KiB ext4 block for /system/etc/prop.default):
       Patches 3 property-value bytes (ro.secure=0, ro.adb.secure=0, ro.debuggable=1)
       within the exact inode file size.

Total modified content: 7 binary bytes + 3 property-value bytes (written as patched boot + 3 x 4 KiB blocks).
All checks use explicit RuntimeError guards (safe under `python -O`), and all outputs are staged
in memory and written atomically only if every verification succeeds.
"""
import argparse
import gzip
import hashlib
import os
import re
import struct
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
DUMP = os.path.join(ROOT, "dump")
WORK = os.path.join(ROOT, "work")
DEFAULT_SYSTEM_GPT_OFFSET = 0x31800000  # Observed on this S018L via `mtk printgpt`


def require(cond: bool, msg: str):
    if not cond:
        raise RuntimeError(msg)


def align(n: int, p: int) -> int:
    return ((n + p - 1) // p) * p


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_ext4_layout(img_path: str) -> int:
    out = subprocess.check_output(["debugfs", "-R", "stats", img_path], stderr=subprocess.DEVNULL).decode()
    m_bs = re.search(r"^Block size:\s+(\d+)", out, re.MULTILINE)
    require(m_bs is not None, "Failed to parse ext4 block size from debugfs stats")
    bsize = int(m_bs.group(1))
    require(bsize == 4096, f"Expected 4096-byte ext4 block size, got {bsize}")
    m_feat = re.search(r"^Filesystem features:\s+(.+)", out, re.MULTILINE)
    require(m_feat is not None, "Failed to parse ext4 features from debugfs stats")
    feats = set(m_feat.group(1).split())
    require("metadata_csum" not in feats, "ext4 has metadata_csum enabled; raw block patching is unsafe")
    return bsize


def map_ext4_logical_block(img_path: str, internal_path: str, logical_block: int) -> int:
    """Resolve logical file block -> physical ext4 block using the extent tree (`debugfs ex`)."""
    out = subprocess.check_output(["debugfs", "-R", f"ex {internal_path}", img_path], stderr=subprocess.DEVNULL).decode()
    # Lines look like: " 0/ 0   1/  1     0 -   283  17506 -  17789    284"
    extents = []
    for line in out.splitlines():
        m = re.match(r"^\s*\d+/\s*\d+\s+\d+/\s*\d+\s+(\d+)\s*-\s*(\d+)\s+(\d+)\s*-\s*(\d+)\s+(\d+)", line)
        if m:
            l_start, l_end, p_start, p_end, length = (int(x) for x in m.groups())
            require(
                (l_end - l_start + 1) == length and (p_end - p_start + 1) == length,
                f"Inconsistent ext4 extent entry for {internal_path}: {line!r}",
            )
            extents.append((l_start, l_end, p_start))
    require(bool(extents), f"No ext4 extents found for {internal_path}")
    for l_start, l_end, p_start in extents:
        if l_start <= logical_block <= l_end:
            return p_start + (logical_block - l_start)
    raise RuntimeError(f"Logical block {logical_block} of {internal_path} falls in a sparse hole or past EOF")


def get_ext4_file_size(img_path: str, internal_path: str) -> int:
    out = subprocess.check_output(["debugfs", "-R", f"stat {internal_path}", img_path], stderr=subprocess.DEVNULL).decode()
    m = re.search(r"\bSize:\s*(\d+)", out)
    require(m is not None, f"Failed to parse inode size for {internal_path}")
    return int(m.group(1))


def find_cpio_member(cpio: bytes, target_name: str) -> tuple[int, int]:
    """Parse SVR4 newc cpio archive and return (data_start, data_end) for target_name."""
    off = 0
    n = len(cpio)
    while off + 110 <= n:
        magic = cpio[off : off + 6]
        require(magic in (b"070701", b"070702"), f"Invalid cpio magic at 0x{off:x}: {magic!r}")
        filesize = int(cpio[off + 54 : off + 62], 16)
        namesize = int(cpio[off + 94 : off + 102], 16)
        name_start = off + 110
        name_end = name_start + namesize
        name = cpio[name_start:name_end].rstrip(b"\x00").decode("utf-8", errors="replace")
        data_start = align(name_end, 4)
        data_end = data_start + filesize
        require(data_end <= n, f"Truncated cpio entry {name!r}")
        if name == "TRAILER!!!":
            break
        if name == target_name:
            return data_start, data_end
        off = align(data_end, 4)
    raise RuntimeError(f"Member {target_name!r} not found in ramdisk cpio")


def build_patched_boot() -> tuple[bytes, str]:
    boot_path = os.path.join(DUMP, "boot.img")
    boot = open(boot_path, "rb").read()
    require(boot[:8] == b"ANDROID!", "dump/boot.img is not an Android boot image")
    ksize, kaddr, rsize, raddr, ssize, saddr, tags, psize, hdr_ver, extra = struct.unpack("<10I", boot[8:48])
    require(psize in (2048, 4096), f"Unexpected boot.img page size: {psize}")
    k_off = psize
    r_off = k_off + align(ksize, psize)
    s_off = r_off + align(rsize, psize)
    orig_payload_end = s_off + align(ssize, psize)
    kernel = boot[k_off : k_off + ksize]
    rd_orig = boot[r_off : r_off + rsize]
    second = boot[s_off : s_off + ssize]

    # Detect any non-zero trailing bytes after the Android payload (e.g. MediaTek cert1/cert2)
    tail_nonzero_end = orig_payload_end
    for pos in range(len(boot) - 1, orig_payload_end - 1, -1):
        if boot[pos] != 0:
            tail_nonzero_end = align(pos + 1, 4096)
            break

    cpio = bytearray(gzip.decompress(rd_orig))
    init_start, init_end = find_cpio_member(bytes(cpio), "init")
    init_elf = bytes(cpio[init_start:init_end])
    require(init_elf[:4] == b"\x7fELF" and init_elf[4] == 1, "ramdisk init is not a 32-bit ELF")
    e_machine = struct.unpack("<H", init_elf[18:20])[0]
    require(e_machine == 40, f"ramdisk init is not ARM32 (e_machine={e_machine})")

    # Thumb-2 security_setenforce prologue in /init (vaddr 0x4e084):
    #   push.w {r4-r8, lr}; sub.w sp, sp, #0x1020; mov r4, r0; ldr r0, [pc, #0x90]; add r6, sp, #4; add r0, pc
    sig_orig = bytes.fromhex("2de9f041adf5815d0446244801ae7844")
    sig_new = bytes.fromhex("2de9f041adf5815d0024244801ae7844")  # mov r4, r0 -> movs r4, #0
    matches = init_elf.count(sig_orig)
    require(matches == 1, f"Expected 1 security_setenforce match inside ramdisk /init, found {matches}")
    rel_pos = init_elf.index(sig_orig)
    abs_pos = init_start + rel_pos
    cpio[abs_pos : abs_pos + len(sig_orig)] = sig_new

    rd_new = gzip.compress(bytes(cpio), compresslevel=9)
    hdr = bytearray(boot[:psize])
    struct.pack_into("<I", hdr, 16, len(rd_new))
    h = hashlib.sha1()
    h.update(kernel)
    h.update(struct.pack("<I", len(kernel)))
    h.update(rd_new)
    h.update(struct.pack("<I", len(rd_new)))
    h.update(second)
    h.update(struct.pack("<I", len(second)))
    hdr[576:596] = h.digest()
    hdr[596:608] = b"\x00" * 12

    new_boot = (
        bytes(hdr)
        + kernel.ljust(align(len(kernel), psize), b"\x00")
        + rd_new.ljust(align(len(rd_new), psize), b"\x00")
        + second.ljust(align(len(second), psize), b"\x00")
    )
    # Zero-pad past any factory cert1/cert2 tail so stale signature records are explicitly cleared
    pad_target = max(len(new_boot), tail_nonzero_end)
    if pad_target > len(new_boot):
        new_boot = new_boot.ljust(pad_target, b"\x00")
    require(len(new_boot) <= len(boot), "Patched boot.img exceeds partition size")

    note = (
        f"init ELF patched @ init+0x{rel_pos:x} (cpio+0x{abs_pos:x}); "
        f"zero-padded to 0x{len(new_boot):x} (clearing factory cert1/cert2 tail through 0x{tail_nonzero_end:x})"
    )
    return new_boot, note


def build_patched_system_blocks(system_gpt_offset: int) -> tuple[dict[str, bytes], list[tuple[int, str]]]:
    sys_img = os.path.join(DUMP, "system.img")
    bsize = verify_ext4_layout(sys_img)

    # Resolve logical blocks through ext4 extent table
    blk_code = map_ext4_logical_block(sys_img, "bin/adbd", 0x3660 // bsize)
    blk_data = map_ext4_logical_block(sys_img, "bin/adbd", 0xD1124 // bsize)
    prop_size = get_ext4_file_size(sys_img, "etc/prop.default")
    require(0 < prop_size <= bsize, f"Unexpected etc/prop.default size: {prop_size}")
    blk_prop = map_ext4_logical_block(sys_img, "etc/prop.default", 0)

    with open(sys_img, "rb") as f:
        # 1. Patch adbd_main @ file offset 0x3660 (4 bytes)
        f.seek(blk_code * bsize)
        b_code_orig = f.read(bsize)
        b_code = bytearray(b_code_orig)
        orig_ins = bytes(b_code[0x660:0x664])
        require(orig_ins == bytes.fromhex("47f0eaf8"), f"Unexpected adbd code bytes: {orig_ins.hex()}")
        b_code[0x660:0x664] = bytes.fromhex("30e000bf")  # b +0x60 (to 0xb6c4); nop
        diff_code = sum(a != b for a, b in zip(b_code_orig, b_code))
        require(diff_code == 4, f"Expected 4-byte diff in adbd code block, got {diff_code}")

        # 2. Patch auth_required @ file offset 0xd1124 (1 byte)
        f.seek(blk_data * bsize)
        b_data_orig = f.read(bsize)
        b_data = bytearray(b_data_orig)
        require(b_data[0x124] == 1, f"Unexpected auth_required byte: {b_data[0x124]}")
        b_data[0x124] = 0
        diff_data = sum(a != b for a, b in zip(b_data_orig, b_data))
        require(diff_data == 1, f"Expected 1-byte diff in adbd data block, got {diff_data}")

        # 3. Patch etc/prop.default in place within exact inode size (3 bytes)
        f.seek(blk_prop * bsize)
        b_prop_orig = f.read(bsize)
        b_prop = bytearray(b_prop_orig)
        orig_prop = bytes(b_prop[:prop_size])
        for needle in (b"ro.secure=1", b"ro.adb.secure=1", b"ro.debuggable=0"):
            require(orig_prop.count(needle) == 1, f"Expected exactly 1 occurrence of {needle!r} in etc/prop.default")
        patched_prop = (
            orig_prop.replace(b"ro.secure=1", b"ro.secure=0")
            .replace(b"ro.adb.secure=1", b"ro.adb.secure=0")
            .replace(b"ro.debuggable=0", b"ro.debuggable=1")
        )
        require(len(patched_prop) == prop_size, "Patched prop.default changed size")
        b_prop[:prop_size] = patched_prop
        diff_prop = sum(a != b for a, b in zip(b_prop_orig, b_prop))
        require(diff_prop == 3, f"Expected 3-byte diff in prop.default block, got {diff_prop}")

    outputs = {
        "sys_blk_adbd_code.bin": bytes(b_code),
        "sys_blk_adbd_data.bin": bytes(b_data),
        "sys_blk_prop.bin": bytes(b_prop),
    }
    flash_plan = [
        (system_gpt_offset + blk_code * bsize, "work/sys_blk_adbd_code.bin"),
        (system_gpt_offset + blk_data * bsize, "work/sys_blk_adbd_data.bin"),
        (system_gpt_offset + blk_prop * bsize, "work/sys_blk_prop.bin"),
    ]
    return outputs, flash_plan


def write_atomic(path: str, data: bytes, mode: int = 0o644):
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main():
    ap = argparse.ArgumentParser(description="Generate reproducible Skyroam Solis Lite root patches from ./dump/")
    ap.add_argument(
        "--system-gpt-offset",
        type=lambda s: int(s, 0),
        default=DEFAULT_SYSTEM_GPT_OFFSET,
        help=f"GPT byte offset of the system partition from `mtk printgpt` (default: 0x{DEFAULT_SYSTEM_GPT_OFFSET:x})",
    )
    args = ap.parse_args()

    # Stage and verify EVERYTHING before writing any output files
    new_boot, boot_note = build_patched_boot()
    sys_outputs, flash_plan = build_patched_system_blocks(args.system_gpt_offset)

    os.makedirs(WORK, mode=0o755, exist_ok=True)
    os.chmod(WORK, 0o755)
    boot_out = os.path.join(WORK, "boot_permissive.img")
    write_atomic(boot_out, new_boot)
    for name, data in sys_outputs.items():
        write_atomic(os.path.join(WORK, name), data)

    print(f"[OK] work/boot_permissive.img ({len(new_boot)} bytes, sha256={sha256_hex(new_boot)[:16]}...)")
    print(f"     {boot_note}")
    print(f"[OK] System 4 KiB blocks written (system GPT offset 0x{args.system_gpt_offset:x} - VERIFY against `mtk printgpt`!):")
    for off, rel in flash_plan:
        data = sys_outputs[os.path.basename(rel)]
        print(f"  mtk.py wo 0x{off:x} 4096 {rel}   # sha256={sha256_hex(data)[:16]}...")


if __name__ == "__main__":
    main()
