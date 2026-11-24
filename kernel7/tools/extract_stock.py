#!/usr/bin/env python3
"""
Phase 1 extractor: split the untouched factory dumps (opened READ-ONLY) into
their components under kernel7/phase1/.

  dump/boot.img     -> stock_zImage, stock_boot_appended.dtb, stock_ramdisk.cpio.gz,
                       stock_Image (decompressed kernel), boot_trailer.bin
  dump/odmdtbo.img  -> stock_odmdtbo_<n>.dtbo
  dump/lk.img       -> lk.bin (payload without the 0x200 MTK header)

Usage: extract_stock.py <dump_dir> <out_dir>
"""
import gzip
import struct
import sys
import zlib
from pathlib import Path

MTK_MAGIC = 0x58881688
FDT_MAGIC = 0xD00DFEED


def mtk_hdr(buf, off=0):
    """Parse a MediaTek 'mkimage' partition header (0x200 bytes)."""
    magic, size = struct.unpack_from("<II", buf, off)
    if magic != MTK_MAGIC:
        return None
    name = buf[off + 8:off + 40].split(b"\0")[0].decode()
    maddr, mode, ext_magic, hdr_size, hdr_ver, img_type, img_list_end, align = struct.unpack_from(
        "<IIIIIIII", buf, off + 40)
    return dict(size=size, name=name, maddr=maddr, mode=mode, ext_magic=ext_magic,
                hdr_size=hdr_size, hdr_ver=hdr_ver, img_type=img_type,
                img_list_end=img_list_end, align=align)


def fdt_total(buf, off):
    magic, total = struct.unpack_from(">II", buf, off)
    return total if magic == FDT_MAGIC else None


def main():
    dump, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- boot.img
    b = (dump / "boot.img").read_bytes()
    assert b[:8] == b"ANDROID!"
    ks, ka, rs, ra, ss, sa, tags, page = struct.unpack_from("<8I", b, 8)
    unused, osver = struct.unpack_from("<2I", b, 40)
    cmdline = b[64:64 + 512].split(b"\0")[0].decode()
    pg = lambda n: (n + page - 1) // page * page
    koff = page
    roff = koff + pg(ks)
    soff = roff + pg(rs)
    end = soff + pg(ss)
    print(f"[boot] hdr v0: kernel {ks:#x}@{ka:#x}  ramdisk {rs:#x}@{ra:#x}  second {ss:#x}@{sa:#x}  "
          f"tags@{tags:#x}  page={page}  os_version={osver:#x}")
    print(f"[boot] cmdline: {cmdline!r}")
    kern = b[koff:koff + ks]
    rd = b[roff:roff + rs]
    print(f"[boot] kernel MTK hdr: {mtk_hdr(kern)}  ramdisk MTK hdr: {mtk_hdr(rd)}")

    # ARM zImage header: magic @0x24, start @0x28, end @0x2c
    zmagic, zstart, zend = struct.unpack_from("<III", kern, 0x24)
    assert zmagic == 0x016F2818, "not an ARM zImage"
    print(f"[boot] ARM zImage magic ok, zImage size {zend - zstart:#x}; "
          f"appended blob {ks - zend:#x} bytes")
    (out / "stock_zImage").write_bytes(kern[:zend])
    off, n = zend, 0
    while off < ks and fdt_total(kern, off):
        t = fdt_total(kern, off)
        name = "stock_boot_appended.dtb" if n == 0 else f"stock_boot_appended_{n}.dtb"
        (out / name).write_bytes(kern[off:off + t])
        print(f"[boot] appended DTB #{n}: {t:#x} bytes at kernel+{off:#x} -> {name}")
        off += t
        n += 1
    print(f"[boot] bytes after last appended DTB: {ks - off}")
    (out / "stock_ramdisk.cpio.gz").write_bytes(rd)
    trailer = b[end:]
    th = mtk_hdr(trailer)
    print(f"[boot] trailer after images @ {end:#x}: {th}")
    if th:
        (out / "boot_trailer.bin").write_bytes(trailer[:0x200 + th["size"] + 0x400])

    # decompress the zImage payload (try gzip / raw-lzma / lz4 legacy / xz)
    img = None
    for m in range(len(kern) - 4):
        if kern[m:m + 3] == b"\x1f\x8b\x08":
            try:
                d = zlib.decompressobj(31)
                img = d.decompress(kern[m:zend])
                if len(img) > 0x400000:
                    print(f"[boot] gzip payload @ zImage+{m:#x} -> Image {len(img):#x} bytes")
                    break
                img = None
            except zlib.error:
                img = None
    if img is None:
        print("[boot] no gzip payload found (LZ4/XZ/LZO?) - magic scan:")
        for sig, nm in ((b"\x02\x21\x4c\x18", "lz4-legacy"), (b"\xfd7zXZ\x00", "xz"),
                        (b"\x89LZO\x00", "lzo"), (b"\x5d\x00\x00", "lzma")):
            i = kern.find(sig)
            print(f"   {nm}: {i:#x}" if i >= 0 else f"   {nm}: -")
    else:
        (out / "stock_Image").write_bytes(img)

    # ------------------------------------------------------------- odmdtbo.img
    o = (dump / "odmdtbo.img").read_bytes()
    oh = mtk_hdr(o)
    print(f"[dtbo] MTK hdr: {oh}")
    body = o[0x200:0x200 + oh["size"]]
    print(f"[dtbo] body head: {body[:32].hex()}")
    n = 0
    i = body.find(struct.pack(">I", FDT_MAGIC))
    while i >= 0:
        t = fdt_total(body, i)
        if t and i + t <= len(body):
            (out / f"stock_odmdtbo_{n}.dtbo").write_bytes(body[i:i + t])
            print(f"[dtbo] FDT #{n}: {t:#x} bytes at body+{i:#x}")
            n += 1
            i = body.find(struct.pack(">I", FDT_MAGIC), i + t)
        else:
            i = body.find(struct.pack(">I", FDT_MAGIC), i + 4)

    # ------------------------------------------------------------------ lk.img
    l = (dump / "lk.img").read_bytes()
    off = 0
    n = 0
    while True:
        h = mtk_hdr(l, off)
        if not h:
            break
        print(f"[lk] image #{n} @ {off:#x}: {h}")
        payload = l[off + h["hdr_size"]:off + h["hdr_size"] + h["size"]]
        nm = "lk.bin" if h["name"] == "lk" else f"lk_part_{n}_{h['name']}.bin"
        (out / nm).write_bytes(payload)
        nxt = off + h["hdr_size"] + h["size"]
        al = h["align"] or 16
        off = (nxt + al - 1) // al * al
        n += 1
        if off >= len(l):
            break
    print(f"[lk] trailing data starts @ {off:#x}: {l[off:off + 16].hex()}")


if __name__ == "__main__":
    main()
