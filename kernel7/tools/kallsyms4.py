#!/usr/bin/env python3
"""
Recover the built-in kallsyms table from a raw 32-bit little-endian Linux 4.4
kernel Image (pre-4.6 layout: absolute kallsyms_addresses[], no
KALLSYMS_BASE_RELATIVE).

Table layout emitted by scripts/kallsyms.c (every label 4-byte aligned):

    kallsyms_addresses    u32 * num_syms
    kallsyms_num_syms     u32
    kallsyms_names        { u8 len; u8 token[len]; } * num_syms
    kallsyms_markers      u32 * ceil(num_syms / 256)
    kallsyms_token_table  256 NUL-terminated strings
    kallsyms_token_index  u16 * 256

Usage: kallsyms4.py <Image> [out.txt]
"""
import struct
import sys


def find_token_index(img):
    """Locate kallsyms_token_index: 256 ascending u16 offsets, first == 0, that
    index NUL-separated strings placed immediately before it."""
    hits = []
    pos = 0
    n = len(img)
    while True:
        # token_index[0] == 0 and token_index[1] is a small non-zero offset
        pos = img.find(b"\x00\x00", pos)
        if pos < 0 or pos + 512 > n:
            break
        if pos & 3:
            pos += 1
            continue
        idx = struct.unpack_from("<256H", img, pos)
        if idx[0] == 0 and all(0 < idx[i + 1] - idx[i] < 64 for i in range(255)):
            # token table must end just before pos (up to 3 pad bytes)
            total = idx[255]
            # token table ends before pos, followed by NUL terminator + alignment padding
            end = pos
            while end > 0 and img[end - 1] == 0:
                end -= 1
            end += 1  # include the terminating NUL of the last token
            last_start = img.rfind(b"\x00", 0, end - 1) + 1
            table = last_start - total
            if table >= 0 and idx[1] > 1 and all(img[table + idx[i] - 1] == 0 for i in range(1, 256)):
                hits.append((table, pos))
        pos += 4
    return hits


def main():
    img = open(sys.argv[1], "rb").read()
    hits = find_token_index(img)
    if not hits:
        sys.exit("token table not found")
    table, tindex = hits[0]
    idx = struct.unpack_from("<256H", img, tindex)
    tokens = []
    for i in range(256):
        s = table + idx[i]
        e = img.index(b"\x00", s)
        tokens.append(img[s:e].decode("latin1"))

    # markers: u32 array ending right before the token table (4-aligned), ascending from 0
    mend = table & ~3
    # skip possible zero padding words that are not part of markers: markers are strictly ascending
    m = mend - 4
    while struct.unpack_from("<I", img, m)[0] == 0:
        m -= 4  # alignment padding between markers[] and the token table
    vals = []
    while True:
        v = struct.unpack_from("<I", img, m)[0]
        if vals and v >= vals[-1]:
            break
        vals.append(v)
        if v == 0:
            break
        m -= 4
    markers = vals[::-1]
    mstart = m if markers[0] == 0 else m + 4
    nm = len(markers)

    # names + num_syms: search backwards for the count word
    found = None
    approx = markers[-1]  # bytes of names before the last marker block
    p = (mstart - approx) & ~3
    p += 0x100
    lo = max(0, p - 0x8000)
    while p > lo:
        w = struct.unpack_from("<I", img, p)[0]
        if (nm - 1) * 256 < w <= nm * 256:
            # try decoding w names from p+4 (skipping alignment padding: a name never has len 0)
            q = p + 4
            while img[q] == 0 and q < p + 68:
                q += 1
            names = q
            ok = True
            for i in range(w):
                if (i & 255) == 0 and markers[i >> 8] != q - names:
                    ok = False
                    break
                q += 1 + img[q]
                if q > mstart:
                    ok = False
                    break
            if ok and 0 <= mstart - q < 64 and not any(img[q:mstart]):
                found = (p, w, names)
                break
        p -= 4
    if not found:
        sys.exit("names/num_syms not found")
    pnum, num, pnames = found
    pend = pnum
    while struct.unpack_from("<I", img, pend - 4)[0] == 0:
        pend -= 4  # alignment padding between addresses[] and num_syms
    paddr = pend - 4 * num
    addrs = struct.unpack_from(f"<{num}I", img, paddr)
    # some kernels pad between addresses and num_syms; sanity check ordering
    assert all(addrs[i] <= addrs[i + 1] for i in range(num - 1)), "addresses not sorted"

    out = []
    q = pnames
    for i in range(num):
        ln = img[q]
        s = "".join(tokens[t] for t in img[q + 1:q + 1 + ln])
        q += 1 + ln
        out.append((addrs[i], s[0], s[1:]))

    dst = open(sys.argv[2], "w") if len(sys.argv) > 2 else sys.stdout
    for a, t, nme in out:
        dst.write(f"{a:08x} {t} {nme}\n")
    print(f"kallsyms: {num} symbols; addresses@{paddr:#x} num@{pnum:#x} names@{pnames:#x} "
          f"markers@{mstart:#x} tokens@{table:#x} index@{tindex:#x}", file=sys.stderr)
    print(f"first: {out[0]}  last: {out[-1]}", file=sys.stderr)


if __name__ == "__main__":
    main()
