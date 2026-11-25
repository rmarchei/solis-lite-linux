#!/usr/bin/env python3
"""Generate synthetic vendor (ext4) and nvram (MTK BinRegion) partitions for
QEMU Wi-Fi runtime-firmware tests (W11/W12).  Uses only synthetic dummy blobs
and a locally administered test MAC (02:53:4f:4c:49:57) — zero real vendor data.
"""
import hashlib
import os
import struct
import subprocess
import sys
from pathlib import Path

TEST_MAC = bytes.fromhex("02534f4c4957")  # locally administered unicast
NVRAM_OFFSET_IN_LIB = 0x1290C


def make_nvram_record(mac=b"\x00" * 6):
    rec = bytearray(1024)
    struct.pack_into("<HH", rec, 0, 0x0105, 0x0001)  # version, country/misc
    rec[4:10] = mac
    rec[196] = 1
    rec[197] = 0
    struct.pack_into("<H", rec, 250, 1024)
    struct.pack_into("<HH", rec, 256, 0x0001, 0x0001)
    rec[262] = 1
    return bytes(rec)


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: mkwifisrc.py <work_dir> <helper_h>")
    wdir = Path(sys.argv[1])
    wdir.mkdir(parents=True, exist_ok=True)

    vroot = wdir / "wifisrc-vendor-root"
    if vroot.exists():
        subprocess.run(["rm", "-rf", str(vroot)], check=True)
    (vroot / "firmware").mkdir(parents=True)
    (vroot / "lib").mkdir(parents=True)

    blobs = {
        "WMT_SOC.cfg": b"# synthetic WMT_SOC.cfg for QEMU W11\nco_clock_flag=0\n",
        "ROMv2_lm_patch_1_0_hdr.bin": b"SOLIS_TEST_PATCH_1_0" + bytes(range(64)),
        "ROMv2_lm_patch_1_1_hdr.bin": b"SOLIS_TEST_PATCH_1_1" + bytes(range(64, 128)),
        "WIFI_RAM_CODE_6755": b"SOLIS_TEST_WIFI_RAM_CODE" + bytes(range(128, 256)),
    }
    pins = []
    for name, data in blobs.items():
        (vroot / "firmware" / name).write_bytes(data)
        pins.append(f"{sha256_bytes(data)}  {name}")

    default_rec = make_nvram_record(b"\x00" * 6)
    unit_rec = make_nvram_record(TEST_MAC)

    lib_data = bytearray(NVRAM_OFFSET_IN_LIB + 1024)
    lib_data[0:4] = b"\x7fELF"
    lib_data[NVRAM_OFFSET_IN_LIB : NVRAM_OFFSET_IN_LIB + 1024] = default_rec
    (vroot / "lib" / "libcustom_nvram.so").write_bytes(lib_data)
    pins.append(f"{sha256_bytes(lib_data)}  libcustom_nvram.so")

    (wdir / "wifisrc.pins").write_text("\n".join(pins) + "\n")
    (wdir / "wifisrc.default.rec").write_bytes(default_rec)
    (wdir / "wifisrc.unit.rec").write_bytes(unit_rec)

    vendor_img = wdir / "p30-wifisrc.img"
    if vendor_img.exists():
        vendor_img.unlink()
    subprocess.run(
        ["mke2fs", "-q", "-F", "-t", "ext4", "-d", str(vroot), str(vendor_img), "4M"],
        check=True,
    )
    subprocess.run(["rm", "-rf", str(vroot)], check=True)

    # Synthetic MTK BinRegion for p20 (nvram):
    #   offset 0: table_end = 52 + 140 = 192
    #   offset 52: entry (stride 140): +16 off=0x3c, +20 size=1026, +24 path (116 bytes)
    #   Include 73 nonzero padding bytes AFTER the NUL terminator, matching the
    #   real factory MTK BinRegion layout (regression test for NUL-terminated parsing).
    #   offset 0x20000 + 0x3c: 1024-byte unit record + 2 dummy bytes
    nvram_buf = bytearray(0x20000 + 0x3C + 1026 + 4096)
    struct.pack_into("<I", nvram_buf, 0, 52 + 140)
    struct.pack_into("<II", nvram_buf, 52 + 16, 0x3C, 1026)
    path = b"/vendor/nvdata/APCFG/APRDEB/WIFI"
    pad_start = 52 + 24 + len(path) + 1
    nvram_buf[52 + 24 : 52 + 24 + len(path)] = path
    nvram_buf[52 + 24 + len(path)] = 0
    pad_bytes = (b"STALE_BINREGION_TAIL_PADDING_" * 4)[: (52 + 140) - pad_start]
    nvram_buf[pad_start : pad_start + len(pad_bytes)] = pad_bytes
    nvram_buf[0x20000 + 0x3C : 0x20000 + 0x3C + 1024] = unit_rec
    (wdir / "p20-wifisrc.img").write_bytes(nvram_buf)


if __name__ == "__main__":
    main()
