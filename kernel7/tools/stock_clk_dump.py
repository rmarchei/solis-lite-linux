#!/usr/bin/env python3
"""
Dump the MT6739 CCF tables straight out of the stock 4.4.95 kernel Image
(dump/boot.img -> phase1/stock_Image).  Table addresses/counts come from the
disassembly of mtk_apmixed_init / mtk_top_init / mtk_infra_init.
"""
import bisect
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMG = (HERE / "../phase1/stock_Image").read_bytes()
BASE = 0xC0008000
SYMS = sorted((int(l.split()[0], 16), l.split()[2]) for l in open(HERE / "../phase1/stock_kallsyms.txt"))
SA = [s[0] for s in SYMS]


def u32(va):
    return struct.unpack_from("<I", IMG, va - BASE)[0]


def s8(va):
    return struct.unpack_from("<b", IMG, va - BASE)[0]


def cstr(va):
    if va == 0:
        return None
    o = va - BASE
    return IMG[o:IMG.index(b"\0", o)].decode()


def sym(va):
    i = bisect.bisect_right(SA, va) - 1
    return SYMS[i][1] if i >= 0 and SYMS[i][0] == va else hex(va)


def dump():
    out = {}
    # ---- topckgen fixed clocks: {id, name, parent, rate} x1 @ 0xc0f7d884
    out["fixed"] = []
    for i in range(1):
        a = 0xC0F7D884 + 16 * i
        out["fixed"].append(dict(id=u32(a), name=cstr(u32(a + 4)), parent=cstr(u32(a + 8)), rate=u32(a + 12)))
    # ---- topckgen factors (pdn variant, 28 bytes) x40 @ 0xc0f7d894
    out["factors"] = []
    for i in range(0x28):
        a = 0xC0F7D894 + 28 * i
        out["factors"].append(dict(id=u32(a), name=cstr(u32(a + 4)), parent=cstr(u32(a + 8)),
                                   mult=u32(a + 12), div=u32(a + 16),
                                   pdn_shift=struct.unpack_from("<i", IMG, a + 20 - BASE)[0], extra=u32(a + 24)))
    # ---- topckgen muxes (clr/set/upd, 36 bytes) x24 @ 0xc0f7dcf4
    out["muxes"] = []
    for i in range(0x18):
        a = 0xC0F7DCF4 + 36 * i
        n = s8(a + 32)
        pn = u32(a + 8)
        out["muxes"].append(dict(id=u32(a), name=cstr(u32(a + 4)),
                                 parents=[cstr(u32(pn + 4 * k)) for k in range(n)],
                                 mux_ofs=u32(a + 12), set_ofs=u32(a + 16), clr_ofs=u32(a + 20), upd_ofs=u32(a + 24),
                                 mux_shift=s8(a + 28), mux_width=s8(a + 29), gate_shift=s8(a + 30), upd_shift=s8(a + 31)))
    # ---- infracfg_ao gates (24 bytes) x79 @ 0xc0f7e054
    out["infra_gates"] = []
    for i in range(0x4F):
        a = 0xC0F7E054 + 24 * i
        r = u32(a + 12)
        out["infra_gates"].append(dict(id=u32(a), name=cstr(u32(a + 4)), parent=cstr(u32(a + 8)),
                                       sta=u32(r), clr=u32(r + 4), set=u32(r + 8),
                                       shift=u32(a + 16), ops=sym(u32(a + 20))))
    return out


if __name__ == "__main__":
    o = dump()
    print("== topckgen fixed")
    for f in o["fixed"]:
        print(f)
    print("== topckgen factors (id name parent mult/div pdn_shift extra)")
    for f in o["factors"]:
        print(f"{f['id']:3d} {f['name']:<18} {f['parent']:<14} {f['mult']}/{f['div']:<3} pdn_shift={f['pdn_shift']:<3} extra={f['extra']:#x}")
    print("== topckgen muxes")
    for m in o["muxes"]:
        print(f"{m['id']:3d} {m['name']:<18} mux={m['mux_ofs']:#05x} set={m['set_ofs']:#05x} clr={m['clr_ofs']:#05x} "
              f"upd={m['upd_ofs']:#05x} shift={m['mux_shift']:<2} width={m['mux_width']} gate={m['gate_shift']:<2} "
              f"upd_shift={m['upd_shift']:<2} parents={m['parents']}")
    print("== infracfg_ao gates")
    for g in o["infra_gates"]:
        print(f"{g['id']:3d} {g['name']:<18} {g['parent']:<16} sta={g['sta']:#05x} set={g['set']:#05x} clr={g['clr']:#05x} "
              f"bit={g['shift']:<2} {g['ops']}")
