#!/usr/bin/env python3
"""
Pack and verify an Android boot image the way the Solis Lite's LK expects it.

  mkbootimg_solis.py pack  --zimage Z --dtb D --ramdisk R -o OUT [--cmdline ...]
  mkbootimg_solis.py check IMG [--dtbo phase1/stock_odmdtbo_0.dtbo --fdtoverlay BIN]

Layout (identical to the factory boot.img, see PORT_NOTES.md):
  Android boot header v0, page size 2048, no MediaTek 0x58881688 sub-headers,
  kernel  = ARM zImage immediately followed by the DTB   -> 0x40008000
  ramdisk = gzip cpio                                     -> 0x45000000
  tags/FDT work area                                      -> 0x44000000
The header command line carries "bootopt=64S3,32S1,32S1": LK reads the third
field to decide between a 32-bit ("32") and a 64-bit ("64") kernel.

"check" replays what LK does with the image (rules taken from the disassembly
of dump/lk.img) and fails loudly if any of them would not hold.
"""
import argparse
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

PAGE = 2048
KERNEL_ADDR = 0x40008000
RAMDISK_ADDR = 0x45000000
SECOND_ADDR = 0x40F00000
TAGS_ADDR = 0x44000000
OS_VERSION = 0x10040142          # as in the factory image (Android 8.1.0, 2018-02)
DEFAULT_CMDLINE = "bootopt=64S3,32S1,32S1 buildvariant=user"
PART_SIZE = 24 * 1024 * 1024     # boot and recovery partitions are both 24 MiB
DTB_MAX = 0x80000                # LK: "dtb_size too large" / merged DTB_MAX_SIZE
LK_BASE = 0x46000000             # LK itself runs here while it loads the images
FDT_MAGIC = 0xD00DFEED
ZIMAGE_MAGIC = 0x016F2818


def pad(b, n=PAGE):
    return b + b"\0" * (-len(b) % n)


def zimage_span(z):
    magic, start, end = struct.unpack_from("<III", z, 0x24)
    if magic != ZIMAGE_MAGIC:
        sys.exit("not an ARM zImage (magic at 0x24)")
    return end - start


def pack(a):
    z = Path(a.zimage).read_bytes()
    d = Path(a.dtb).read_bytes()
    r = Path(a.ramdisk).read_bytes()
    span = zimage_span(z)
    if len(z) > span:
        sys.exit(f"zImage file ({len(z):#x}) larger than its header says ({span:#x})")
    z = z + b"\0" * (span - len(z))       # LK looks for the DTB at kernel + (end - start)
    if struct.unpack_from(">I", d, 0)[0] != FDT_MAGIC:
        sys.exit("DTB magic missing")
    kernel = z + d
    cmd = a.cmdline.encode()
    if len(cmd) >= 512:
        sys.exit("cmdline too long")
    sha = hashlib.sha1()
    for blob in (kernel, r, b""):
        sha.update(blob)
        sha.update(struct.pack("<I", len(blob)))
    hdr = b"ANDROID!" + struct.pack("<10I", len(kernel), KERNEL_ADDR, len(r), RAMDISK_ADDR,
                                     0, SECOND_ADDR, TAGS_ADDR, PAGE, 0, OS_VERSION)
    hdr += b"\0" * 16                      # product name
    hdr += cmd.ljust(512, b"\0")
    hdr += sha.digest().ljust(32, b"\0")
    hdr += b"\0" * 1024                    # extra cmdline
    img = pad(hdr) + pad(kernel) + pad(r)
    if len(img) > PART_SIZE:
        sys.exit(f"image {len(img)} bytes does not fit the 24 MiB partition")
    Path(a.output).write_bytes(img)
    print(f"wrote {a.output}: {len(img)} bytes, sha256 {hashlib.sha256(img).hexdigest()}")




def check(a):
    b = Path(a.image).read_bytes()
    ok = True

    def rule(cond, msg):
        nonlocal ok
        print(("  ok   " if cond else "  FAIL ") + msg)
        ok = ok and bool(cond)

    print(f"{a.image}: {len(b)} bytes, sha256 {hashlib.sha256(b).hexdigest()}")
    rule(b[:8] == b"ANDROID!", "Android boot magic")
    ks, ka, rs, ra, ss, sa, tags, page, hv, osv = struct.unpack_from("<10I", b, 8)
    cmd = b[64:576].split(b"\0")[0].decode()
    print(f"  header: kernel {ks:#x}@{ka:#x} ramdisk {rs:#x}@{ra:#x} second {ss:#x}@{sa:#x} "
          f"tags@{tags:#x} page {page} hdr_ver {hv} os_version {osv:#x}")
    print(f"  cmdline: {cmd!r}")
    rule(len(b) <= PART_SIZE, f"fits the 24 MiB boot/recovery partition ({len(b) / 2**20:.2f} MiB)")
    rule((ka, ra, tags) == (KERNEL_ADDR, RAMDISK_ADDR, TAGS_ADDR),
         "load addresses equal LK's defaults (no mblock re-reservation path)")
    rule(page == PAGE and hv == 0 and ss == 0, "header v0, 2048-byte pages, no second stage")

    # LK bootopt parser (0x46024eb8): cursor increments before comparing with base+490,
    # scanning starts 0..489 (0x1E9), then compares 2 chars at +18 with "64"/"32".
    i = cmd.find("bootopt=")
    rule(i >= 0 and i <= 0x1E9, "'bootopt=' present within the scanned part of the cmdline")
    field = cmd[i + 18:i + 20] if i >= 0 else ""
    rule(field == "32", f"bootopt third field is {field!r} -> LK takes the 32-bit kernel path")

    pg = lambda n: (n + page - 1) // page * page
    k = b[page:page + ks]
    r = b[page + pg(ks):page + pg(ks) + rs]
    rule(k[:4] != struct.pack("<I", 0x58881688) and r[:4] != struct.pack("<I", 0x58881688),
         "no MediaTek mkimage sub-headers (as in the factory image)")
    magic, zs, ze = struct.unpack_from("<III", k, 0x24)
    rule(magic == ZIMAGE_MAGIC, "ARM zImage magic at +0x24")
    zsize = ze - zs
    # 32-bit path: dtb = kernel + ([k+0x2c] - [k+0x28]); magic must be d00dfeed or LK hangs
    rule(zsize < ks and struct.unpack_from(">I", k, zsize)[0] == FDT_MAGIC,
         f"FDT magic exactly at kernel+{zsize:#x} (zImage end - start)")
    dsize = struct.unpack_from(">I", k, zsize + 4)[0]
    rule(zsize + dsize == ks, f"appended DTB ({dsize} bytes) ends the kernel blob")
    rule(dsize <= DTB_MAX, "DTB <= 512 KiB")
    # early loader reads 0x80000 bytes from the page-aligned offset of the DTB
    rule(page + zsize + dsize <= len(b), "DTB lies inside the image")
    rule(r[:2] == b"\x1f\x8b", "ramdisk is gzip")
    rule(ra + rs <= LK_BASE, f"ramdisk end {ra + rs:#x} below LK at {LK_BASE:#x}")
    rule(ka + ks <= tags, f"loaded kernel blob end {ka + ks:#x} below the FDT area {tags:#x}")
    sha = hashlib.sha1()
    for blob in (k, r, b""):
        sha.update(blob)
        sha.update(struct.pack("<I", len(blob)))
    rule(b[576:596] == sha.digest(), "header SHA-1 id matches kernel+ramdisk")

    dtb = k[zsize:zsize + dsize]
    if a.dtbo and a.fdtoverlay:
        with tempfile.TemporaryDirectory() as t:
            base, out = Path(t) / "base.dtb", Path(t) / "merged.dtb"
            base.write_bytes(dtb)
            p = subprocess.run([a.fdtoverlay, "-i", str(base), "-o", str(out), a.dtbo],
                               capture_output=True, text=True)
            rule(p.returncode == 0, "stock ODM overlay applies to the appended DTB (all labels resolve)"
                 + ("" if p.returncode == 0 else f": {p.stderr.strip()}"))
            if p.returncode == 0:
                msize = out.stat().st_size
                rule(msize <= DTB_MAX, f"merged tree {msize} bytes <= LK's 512 KiB limit")
                if a.dtc:
                    dts = subprocess.run([a.dtc, "-I", "dtb", "-O", "dts", "-q", str(out)],
                                         capture_output=True, text=True).stdout
                    root = dts[dts.find("/ {"):]
                    head = root[:root.find("\n\n")]   # root properties, before the first child
                    rule("#address-cells = <0x02>" in head and "#size-cells = <0x02>" in head,
                         "root uses 2 address / 2 size cells (LK writes /memory reg as 2+2)")
                    for node in ("chosen", "reserved-memory"):
                        rule(f"\n\t{node} {{" in dts, f"/{node} exists (LK fixups need it)")
                    rule("\n\tmemory" in dts, "/memory exists")
    print("RESULT:", "all checks passed" if ok else "FAILED")
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--zimage", required=True)
    p.add_argument("--dtb", required=True)
    p.add_argument("--ramdisk", required=True)
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--cmdline", default=DEFAULT_CMDLINE)
    c = sub.add_parser("check")
    c.add_argument("image")
    c.add_argument("--dtbo")
    c.add_argument("--fdtoverlay")
    c.add_argument("--dtc")
    a = ap.parse_args()
    pack(a) if a.cmd == "pack" else check(a)


if __name__ == "__main__":
    main()
