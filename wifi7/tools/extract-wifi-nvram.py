#!/usr/bin/env python3
"""Extract / check the MT6739 / MT6625LN Wi-Fi NVRAM record (1024 bytes).

Modes (run with `python3 -I`):
  --from-lib LIB -o OUT                project-default record from libcustom_nvram.so
  --from-nvram-img IMG [--with-unit-mac] -o OUT
                                       record from the raw nvram partition image;
                                       bytes 4..9 (MAC) are zeroed unless
                                       --with-unit-mac is given
  --check FILE                         validate an existing nvram/WIFI file

Privacy: the MAC value is never printed. Only validity flags are reported.
"""
import argparse
import hashlib
import os
import struct
import sys

REC = 1024
MAC = slice(4, 10)
WIFI_PATH = b"/vendor/nvdata/APCFG/APRDEB/WIFI"
LIB_SYMBOL = "stWifiCfgDefault"
BIN_TABLE = 0x34
BIN_STRIDE = 0x8C
BIN_BASE = 0x20000


class Fail(Exception):
    pass


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def validate_record(r):
    """Structure plausibility per 01-stock-stack.md E.1. Returns list of problems."""
    p = []
    if len(r) != REC:
        return ["record size %d != %d" % (len(r), REC)]
    if u16(r, 0x00) == 0:
        p.append("Part1OwnVersion (@0x00) is zero")
    if u16(r, 0x02) > 0x200:
        p.append("Part1PeerVersion (@0x02) > 0x200")
    if u16(r, 0x100) == 0:
        p.append("Part2OwnVersion (@0x100) is zero")
    if u16(r, 0x102) > 0x200:
        p.append("Part2PeerVersion (@0x102) > 0x200")
    if u16(r, 0xFA) < 1024:
        p.append("NVRAM ext size (@0xfa) = %d < 1024" % u16(r, 0xFA))
    for off, name in ((0xC4, "ucTxPwrValid"), (0xC5, "ucSupport5GBand"),
                      (0x106, "ucEnable5GBand")):
        if r[off] > 1:
            p.append("%s (@0x%x) is not 0/1" % (name, off))
    return p


def mac_state(r):
    m = r[MAC]
    if m == bytes(6):
        return "all-zero"
    if m == b"\xff" * 6:
        return "all-ff"
    if m[0] & 1:
        return "multicast"
    return "valid-looking (non-zero, unicast)"


def summary(r, size=None, note=None):
    z = bytearray(r)
    z[MAC] = bytes(6)
    out = []
    out.append("record size: %d bytes" % len(r) + ("" if size is None else " (file %d)" % size))
    out.append("sha256 (bytes 4..9 zeroed): %s" % hashlib.sha256(bytes(z)).hexdigest())
    out.append("MAC bytes 4..9: %s" % mac_state(r))
    out.append("versions: Part1Own=0x%04x Part1Peer=0x%04x Part2Own=0x%04x Part2Peer=0x%04x"
               % (u16(r, 0), u16(r, 2), u16(r, 0x100), u16(r, 0x102)))
    out.append("ext size @0xfa: %d" % u16(r, 0xFA))
    out.append("country code @0x0a: %s" % ("zero" if r[0x0A] == 0 and r[0x0B] == 0 else
                                            "non-zero"))
    out.append("TX power table @0x0c..0x33: %s" % (
        "all-zero" if not any(r[0x0C:0x34]) else "populated"))
    out.append("ucTxPwrValid=%d ucSupport5GBand=%d ucEnable5GBand=%d "
               "uc2G4BwFixed20M=%d ucRegChannelListMap=%d"
               % (r[0xC4], r[0xC5], r[0x106], r[0x104], r[0xCA]))
    if note:
        out.append(note)
    for l in out:
        print(l, file=sys.stderr)


# ---------------------------------------------------------------- library
def elf_symbol_offset(d, name):
    """Return file offset of an ELF32/64 LE symbol, or None."""
    if d[:4] != b"\x7fELF" or d[5] != 1:
        raise Fail("not a little-endian ELF file")
    is64 = d[4] == 2
    if is64:
        shoff, = struct.unpack_from("<Q", d, 0x28)
        shentsize, shnum = struct.unpack_from("<HH", d, 0x3A)
    else:
        shoff, = struct.unpack_from("<I", d, 0x20)
        shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    secs = []
    for i in range(shnum):
        b = shoff + i * shentsize
        if is64:
            nm, ty, fl, addr, off, sz, link, info, al, es = struct.unpack_from("<IIQQQQIIQQ", d, b)
        else:
            nm, ty, fl, addr, off, sz, link, info, al, es = struct.unpack_from("<IIIIIIIIII", d, b)
        secs.append((ty, addr, off, sz, link, es))
    for ty, addr, off, sz, link, es in secs:
        if ty not in (2, 11):  # SYMTAB, DYNSYM
            continue
        stt = secs[link]
        for j in range(sz // es):
            e = off + j * es
            if is64:
                n, info, other, shndx, val, size = struct.unpack_from("<IBBHQQ", d, e)
            else:
                n, val, size, info, other, shndx = struct.unpack_from("<IIIBBH", d, e)
            s = stt[2] + n
            nm = d[s:d.index(b"\0", s)].decode("latin1")
            if nm != name or shndx == 0:
                continue
            if size != REC:
                raise Fail("symbol %s has size %d, expected %d" % (name, size, REC))
            # map vaddr -> file offset via the containing section
            for sty, saddr, soff, ssz, _, _ in secs:
                if sty not in (0, 8) and saddr and saddr <= val < saddr + ssz:
                    return soff + (val - saddr)
            raise Fail("symbol %s vaddr 0x%x not inside a file-backed section" % (name, val))
    return None


def find_in_lib(d):
    """Returns (offset, how)."""
    off = elf_symbol_offset(d, LIB_SYMBOL)
    if off is not None:
        return off, "ELF symbol %s" % LIB_SYMBOL
    # structural scan: ext-size field == 1024 at +0xfa and record validates
    cands = []
    pat = struct.pack("<H", 1024)
    i = d.find(pat)
    while i != -1:
        o = i - 0xFA
        if o >= 0 and o + REC <= len(d) and not validate_record(d[o:o + REC]) \
                and u16(d, o) == 0x010D:
            cands.append(o)
        i = d.find(pat, i + 1)
    if len(cands) != 1:
        raise Fail("could not locate default record in library by structure "
                   "(%d candidates)" % len(cands))
    return cands[0], "structure scan"


def record_from_lib(path):
    d = open(path, "rb").read()
    off, how = find_in_lib(d)
    r = d[off:off + REC]
    if len(r) != REC:
        raise Fail("record runs past end of library")
    return r, off, how


# ---------------------------------------------------------------- nvram img
def record_from_img(path):
    with open(path, "rb") as f:
        d = f.read()
    if len(d) < BIN_BASE:
        raise Fail("image too small for a BinRegion")
    table_end = struct.unpack_from("<I", d, 0)[0]
    if table_end < BIN_TABLE or table_end > BIN_BASE or (table_end - BIN_TABLE) % BIN_STRIDE:
        raise Fail("implausible BinRegion table end 0x%x" % table_end)
    n = (table_end - BIN_TABLE) // BIN_STRIDE
    hits = []
    for i in range(n):
        e = BIN_TABLE + i * BIN_STRIDE
        off, size = struct.unpack_from("<II", d, e + 0x10)
        raw = d[e + 0x18:e + 0x18 + 116]
        p = raw.split(b"\0", 1)[0]
        if p == WIFI_PATH:
            hits.append((off, size))
    if len(hits) != 1:
        raise Fail("expected exactly one %s entry, found %d" % (WIFI_PATH.decode(), len(hits)))
    off, size = hits[0]
    if size != REC + 2:
        raise Fail("WIFI entry size %d != %d" % (size, REC + 2))
    a = BIN_BASE + off
    if a + size > len(d):
        raise Fail("WIFI entry outside image")
    return d[a:a + REC], a


# ---------------------------------------------------------------- output
def write_out(path, data, force):
    if os.path.exists(path) and not force:
        raise Fail("refusing to overwrite existing %s (use --force)" % path)
    tmp = path + ".tmp%d" % os.getpid()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def masked(r):
    z = bytearray(r)
    z[MAC] = bytes(6)
    return bytes(z)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-lib", metavar="LIB")
    ap.add_argument("--from-nvram-img", metavar="IMG")
    ap.add_argument("--with-unit-mac", action="store_true",
                    help="keep the unit MAC (only with --from-nvram-img); never printed")
    ap.add_argument("--verify-against", metavar="FILE",
                    help="other source (lib or nvram img, auto-detected); records must "
                         "match outside bytes 4..9")
    ap.add_argument("--check", metavar="FILE")
    ap.add_argument("-o", "--output")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    try:
        modes = [bool(a.from_lib), bool(a.from_nvram_img), bool(a.check)]
        if sum(modes) != 1:
            raise Fail("choose exactly one of --from-lib, --from-nvram-img, --check")
        if a.with_unit_mac and not a.from_nvram_img:
            raise Fail("--with-unit-mac requires --from-nvram-img")
        if a.check:
            d = open(a.check, "rb").read()
            if len(d) not in (REC, REC + 2):
                raise Fail("file size %d is neither 1024 nor 1026" % len(d))
            r = d[:REC]
            probs = validate_record(r)
            summary(r, size=len(d))
            if probs:
                raise Fail("structure check failed: " + "; ".join(probs))
            print("check OK", file=sys.stderr)
            return 0
        if not a.output:
            raise Fail("-o OUT is required")
        if a.from_lib:
            r, off, how = record_from_lib(a.from_lib)
            where = "library record at file offset 0x%x (found via %s)" % (off, how)
            if r[MAC] == bytes(6):
                note = "library copy: bytes 4..9 are all-zero (no placeholder MAC)"
            else:
                note = ("library copy: bytes 4..9 are a NON-ZERO value (not printed; "
                        "not assumed to be a generic default)")
            out = r
        else:
            r, off = record_from_img(a.from_nvram_img)
            where = "nvram image record at image offset 0x%x" % off
            out = r if a.with_unit_mac else masked(r)
            note = "unit MAC included: %s" % ("yes" if a.with_unit_mac else "no")
            if a.with_unit_mac:
                note += "\nunit MAC looks valid: %s" % (
                    "yes" if mac_state(r).startswith("valid") else "NO (%s)" % mac_state(r))
        probs = validate_record(r)
        print(where, file=sys.stderr)
        summary(out, note=note)
        if probs:
            raise Fail("structure check failed: " + "; ".join(probs))
        if a.verify_against:
            vd = open(a.verify_against, "rb").read()
            if vd[:4] == b"\x7fELF":
                vr, voff, _ = record_from_lib(a.verify_against) if a.from_nvram_img \
                    else (None, None, None)
                if vr is None:
                    raise Fail("--verify-against: cannot verify a library against a library")
            else:
                if a.from_nvram_img:
                    raise Fail("--verify-against: cannot verify an image against an image")
                vr, voff = record_from_img(a.verify_against)
            diff = [i for i in range(REC) if r[i] != vr[i]]
            bad = [i for i in diff if not 4 <= i < 10]
            if bad:
                raise Fail("verify-against: %d differing bytes outside 4..9 (first at 0x%x)"
                           % (len(bad), bad[0]))
            print("verify-against: records identical outside bytes 4..9 "
                  "(MAC bytes %s)" % ("differ" if diff else "equal"), file=sys.stderr)
        write_out(a.output, out, a.force)
        print("wrote %s (%d bytes)" % (a.output, len(out)), file=sys.stderr)
        return 0
    except Fail as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    except OSError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
