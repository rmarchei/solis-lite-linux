#!/usr/bin/env python3
"""
Dump the MT6739 pinctrl/EINT tables straight out of the stock 4.4.95 kernel
Image (dump/boot.img -> phase1/stock_Image).  Nothing here is typed in by
hand: every table address and count is read from the stock binary, starting
from the `struct mtk_pinctrl_devdata` pointer that mtk_pinctrl_probe() passes
to mtk_pctrl_init().

How the layouts were recovered (see `kd <symbol>` for the disassembly):

  mtk_pinctrl_probe          ldr r1,=devdata ; bl mtk_pctrl_init
  mtk_pctrl_init             pin descriptors walked with stride 0x14,
                             regmap[i] = syscon(of_parse_phandle(np,
                             "mediatek,pctl-regmap", i)) for i < devdata[0x120]
  mtk_pctrl_is_function_valid  functions walked with stride 8, {name, u8 muxval}
  mtk_find_pin_by_eint_num   eintnum is the byte at desc+0xd (eintmux at +0xc)
  mtk_pinctrl_get_gpio_value struct mtk_pin_info is 12 bytes:
                             {u32 pin; u32 offset; u8 bit; u8 width; u8 ip_num}
                             and regmap = pctl->regmap[ip_num]
  mtk_pinmux_get             mode table   = devdata[0x18], count [0x1c]
  mtk_ies_get                ies table    = devdata[0x20]
  mtk_smt_get                smt table    = devdata[0x28]
  mtk_pinctrl_get_gpio_pu_pd pu table     = devdata[0x40], pd = devdata[0x48]
  mtk_gpio_get_out           dout table   = devdata[0x50]
  mtk_gpio_get_in            din table    = devdata[0x58]
  mtk_gpio_get_direction     dir table    = devdata[0x60]
  mtk_pinctrl_get_gpio_pupd_r1r0
                             pupd = devdata[0x70], r0 = [0x78], r1 = [0x80]
                             ([0x68] would be a combined pupd/r1/r0 table: NULL)
  mtk_driving_get            drv table    = devdata[0x88]
  mtk_eint_get_offset & co.  eint_offsets at devdata[0x124..], port_mask [0x170],
                             ports [0x171], ap_num [0x174], db_cnt [0x178]
  mt6739_spec_debounce_select  debounce table pointer + count (literal pool)

Usage:
  stock_pinctrl_dump.py            -> writes phase1/stock_pinctrl_tables.txt
  stock_pinctrl_dump.py -          -> prints to stdout
"""
import bisect
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHASE1 = HERE / "../phase1"
BASE = 0xC0008000

# struct mtk_pinctrl_devdata field offsets (recovered, see docstring)
DD_PINS, DD_NPINS = 0x00, 0x04
DD_TABLES = {  # name -> offset of {pointer, count}
    "mode": 0x18,
    "ies": 0x20,
    "smt": 0x28,
    "pullen": 0x30,       # NULL on MT6739 (assumed name; never dereferenced)
    "pullsel": 0x38,      # NULL on MT6739 (assumed name; never dereferenced)
    "pu": 0x40,
    "pd": 0x48,
    "dout": 0x50,
    "din": 0x58,
    "dir": 0x60,
    "pupd_r1r0": 0x68,    # NULL on MT6739 (combined 3-bit field variant)
    "pupd": 0x70,
    "r0": 0x78,
    "r1": 0x80,
    "drv": 0x88,
}
DD_FUNCS = {  # function pointers that are populated
    0xE0: "set_pull (spec)",
    0xE8: "get_pullsel (spec)",
    0xEC: "get_pullen (spec)",
    0xF0: "spec_debounce_select",
}
DD_TYPE1_START, DD_TYPE1_END = 0x118, 0x11A   # u16
DD_PORT_SHF, DD_PORT_MASK, DD_PORT_ALIGN = 0x11C, 0x11D, 0x11E  # u8
DD_REGMAP_NUM = 0x120
DD_EINT_NAME = 0x124
EINT_REG_NAMES = ["stat", "ack", "mask", "mask_set", "mask_clr", "sens",
                  "sens_set", "sens_clr", "soft", "soft_set", "soft_clr",
                  "pol", "pol_set", "pol_clr", "dom_en", "dbnc_ctrl",
                  "dbnc_set", "dbnc_clr"]
DD_EINT_REGS = 0x128
DD_EINT_PORT_MASK, DD_EINT_PORTS = 0x170, 0x171
DD_AP_NUM, DD_DB_CNT = 0x174, 0x178

PIN_DESC_SIZE = 0x14     # {u32 number; char *name; void *drv_data; u8 eintmux; u8 eintnum; u16 pad; funcs *}
FUNC_SIZE = 8            # {char *name; u8 muxval}
PIN_INFO_SIZE = 12       # {u32 pin; u32 offset; u8 bit; u8 width; u8 ip_num; u8 pad}
NO_EINT = 0xFF


class Image:
    def __init__(self, img=PHASE1 / "stock_Image", syms=PHASE1 / "stock_kallsyms.txt"):
        self.img = Path(img).read_bytes()
        self.syms = {}
        for line in open(syms):
            a, _t, n = line.split()[:3]
            self.syms.setdefault(n, int(a, 16))
        self.end = BASE + len(self.img)

    def u32(self, va):
        return struct.unpack_from("<I", self.img, va - BASE)[0]

    def u16(self, va):
        return struct.unpack_from("<H", self.img, va - BASE)[0]

    def u8(self, va):
        return self.img[va - BASE]

    def cstr(self, va):
        if va == 0:
            return None
        o = va - BASE
        return self.img[o:self.img.index(b"\0", o)].decode()

    def is_ptr(self, v):
        return BASE <= v < self.end

    def literals(self, sym, size):
        """Return PC-relative literal loads (ldr rX, [pc, #imm]) of a function."""
        a = self.syms[sym]
        out = []
        for pc in range(a, a + size, 4):
            w = self.u32(pc)
            if (w & 0x0F7F0000) == 0x051F0000:      # ldr/ldrb rd, [pc, #+-imm12]
                imm = w & 0xFFF
                tgt = pc + 8 + (imm if w & 0x00800000 else -imm)
                out.append(((w >> 12) & 0xF, self.u32(tgt)))
        return out


def parse_stock_dt(dts=PHASE1 / "live_fdt.dts"):
    """ip_num -> (node name, phys base) from mediatek,pctl-regmap phandle order."""
    stack, nodes = [], {}
    for line in open(dts):
        s = line.strip()
        m = re.match(r"^(/|[\w,@.+-]+)\s*\{$", s)
        if m:
            stack.append(m.group(1))
            nodes["/".join(stack)] = {}
            continue
        if s.startswith("};"):
            if stack:
                stack.pop()
            continue
        m = re.match(r"^([\w,#-]+)\s*=\s*<(.*)>;$", s)
        if m and stack:
            nodes["/".join(stack)][m.group(1)] = [int(x, 16) for x in m.group(2).split()]
    by_phandle = {v["phandle"][0]: (k, v) for k, v in nodes.items() if "phandle" in v}
    pctl = next(v for k, v in nodes.items() if k.endswith("pinctrl@1000b000"))
    res = []
    for ph in pctl["mediatek,pctl-regmap"]:
        name, n = by_phandle[ph]
        res.append((name.split("/")[-1], n["reg"][1]))
    return res, pctl


def load():
    im = Image()
    probe = im.syms["mtk_pinctrl_probe"]
    lits = im.literals("mtk_pinctrl_probe", 0x30)
    # r1 = devdata for the bl mtk_pctrl_init
    dd = next(v for r, v in lits if r == 1)
    assert im.is_ptr(dd), hex(dd)
    out = {"devdata": dd, "probe": probe}

    npins = im.u32(dd + DD_NPINS)
    pins_va = im.u32(dd + DD_PINS)
    out["pins_va"], out["npins"] = pins_va, npins
    pins = []
    for i in range(npins):
        e = pins_va + PIN_DESC_SIZE * i
        fp = im.u32(e + 16)
        funcs = []
        while im.u32(fp):
            funcs.append((im.u8(fp + 4), im.cstr(im.u32(fp))))
            fp += FUNC_SIZE
        pins.append(dict(number=im.u32(e), name=im.cstr(im.u32(e + 4)),
                         eintmux=im.u8(e + 12), eintnum=im.u8(e + 13),
                         funcs=funcs, funcs_va=im.u32(e + 16)))
        assert im.u32(e + 8) == 0 and im.u16(e + 14) == 0
    out["pins"] = pins

    # property tables.  Table extents are cross-checked against each other:
    # they are laid out back to back in .data, so a count that runs into the
    # next table is a (harmless, stock) over-count -> clip and remember.
    starts = sorted(im.u32(dd + o) for o in DD_TABLES.values() if im.u32(dd + o))
    tables, meta = {}, {}
    for name, o in DD_TABLES.items():
        va, cnt = im.u32(dd + o), im.u32(dd + o + 4)
        if not va:
            meta[name] = dict(va=0, count=cnt, used=0)
            continue
        nxt = [s for s in starts if s > va]
        real = cnt
        if nxt and va + cnt * PIN_INFO_SIZE > nxt[0]:
            real = (nxt[0] - va) // PIN_INFO_SIZE
        ents = []
        for i in range(real):
            e = va + PIN_INFO_SIZE * i
            assert im.u8(e + 11) == 0
            ents.append(dict(pin=im.u32(e), offset=im.u32(e + 4), bit=im.u8(e + 8),
                             width=im.u8(e + 9), ip=im.u8(e + 10)))
        tables[name] = ents
        meta[name] = dict(va=va, count=cnt, used=real)
    out["tables"], out["table_meta"] = tables, meta

    out["funcs"] = {o: next((n for n, a in im.syms.items() if a == im.u32(dd + o)), hex(im.u32(dd + o)))
                    for o in DD_FUNCS}
    out["type1"] = (im.u16(dd + DD_TYPE1_START), im.u16(dd + DD_TYPE1_END))
    out["port"] = dict(shf=im.u8(dd + DD_PORT_SHF), mask=im.u8(dd + DD_PORT_MASK),
                       align=im.u8(dd + DD_PORT_ALIGN))
    out["regmap_num"] = im.u32(dd + DD_REGMAP_NUM)
    out["eint"] = dict(
        name=im.cstr(im.u32(dd + DD_EINT_NAME)),
        regs={n: im.u32(dd + DD_EINT_REGS + 4 * i) for i, n in enumerate(EINT_REG_NAMES)},
        port_mask=im.u8(dd + DD_EINT_PORT_MASK), ports=im.u8(dd + DD_EINT_PORTS),
        ap_num=im.u32(dd + DD_AP_NUM), db_cnt=im.u32(dd + DD_DB_CNT))

    # debounce table: mt6739_spec_debounce_select: mov r1,#count ; ldr r0,=table
    f = im.syms["mt6739_spec_debounce_select"]
    tbl = next(v for r, v in im.literals("mt6739_spec_debounce_select", 0x20) if r == 0)
    cnt = None
    for pc in range(f, f + 0x20, 4):
        w = im.u32(pc)
        if (w & 0xFFFFF000) == 0xE3A01000:      # mov r1, #imm
            cnt = w & 0xFF
    out["eint"]["db_time_va"] = tbl
    out["eint"]["db_time"] = [im.u32(tbl + 4 * i) for i in range(cnt)]

    bases, pctl = parse_stock_dt()
    assert len(bases) == out["regmap_num"]
    out["bases"] = bases
    out["dt_pinctrl"] = pctl
    return out


def render(d):
    L = []
    P = L.append
    P("MT6739 pinctrl tables recovered from the stock 4.4.95 kernel (phase1/stock_Image)")
    P("generated by tools/stock_pinctrl_dump.py -- do not edit")
    P("")
    P(f"mtk_pinctrl_probe @ {d['probe']:#x} -> devdata @ {d['devdata']:#x}")
    P(f"pins  @ {d['pins_va']:#x}  npins = {d['npins']}  (struct mtk_desc_pin = {PIN_DESC_SIZE} bytes, "
      f"struct mtk_desc_function = {FUNC_SIZE} bytes)")
    P(f"struct mtk_pin_info = {PIN_INFO_SIZE} bytes {{u32 pin; u32 offset; u8 bit; u8 width; u8 ip_num}}")
    P("")
    P("== register bases: ip_num -> stock DT node (mediatek,pctl-regmap[ip_num]) -> phys")
    for i, (n, a) in enumerate(d["bases"]):
        P(f"  ip {i}: {a:#010x}  {n}")
    P(f"  EINT block: reg of pinctrl@1000b000 = {d['dt_pinctrl']['reg'][1]:#010x}, "
      f"interrupts = <{' '.join(hex(x) for x in d['dt_pinctrl']['interrupts'])}>")
    P("")
    P("== devdata scalars")
    P(f"  regmap_num = {d['regmap_num']}")
    P(f"  type1_start/end = {d['type1'][0]}/{d['type1'][1]}")
    P(f"  port_shf = {d['port']['shf']}  port_mask = {d['port']['mask']:#x}  port_align = {d['port']['align']}"
      "   (SET register = offset + port_align, CLR = offset + 2*port_align)")
    for o, n in d["funcs"].items():
        P(f"  devdata[{o:#x}] {DD_FUNCS[o]:22s} = {n}")
    P("")
    e = d["eint"]
    P("== EINT")
    P(f"  name = {e['name']}  ap_num = {e['ap_num']}  db_cnt = {e['db_cnt']}  "
      f"port_mask = {e['port_mask']}  ports = {e['ports']}")
    P("  regs: " + "  ".join(f"{n}={v:#x}" for n, v in e["regs"].items()))
    P(f"  debounce table @ {e['db_time_va']:#x} (us): {e['db_time']}")
    P("")
    P("== property tables in devdata (pointer, count as stored, entries really present)")
    for n, m in d["table_meta"].items():
        note = ""
        if m["va"] and m["used"] != m["count"]:
            note = "   <-- stock count overruns into the next table; clipped"
        P(f"  devdata[{DD_TABLES[n]:#04x}] {n:10s} @ {m['va']:#010x}  count {m['count']:3d}  used {m['used']:3d}{note}")
    P("")
    P("== pins: number name eint(mux,num) : muxval:function ...")
    for p in d["pins"]:
        ei = "eint(-,-)   " if p["eintnum"] == NO_EINT else f"eint({p['eintmux']},{p['eintnum']:3d})"
        P(f"  {p['number']:3d} {p['name']:8s} {ei} : " + " ".join(f"{m}:{n}" for m, n in p["funcs"]))
    P("")
    for n, ents in d["tables"].items():
        m = d["table_meta"][n]
        P(f"== {n}: {len(ents)} entries @ {m['va']:#010x}   (pin -> ip, phys base, offset, bit, width)")
        for t in ents:
            b = d["bases"][t["ip"]][1]
            P(f"  {t['pin']:3d} -> ip {t['ip']}  {b:#010x} + {t['offset']:#05x}  bit {t['bit']:2d}  width {t['width']}")
        P("")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    text = render(load())
    if len(sys.argv) > 1 and sys.argv[1] == "-":
        sys.stdout.write(text)
    else:
        dst = (PHASE1 / "stock_pinctrl_tables.txt").resolve()
        dst.write_text(text)
        print(f"wrote {dst} ({len(text.splitlines())} lines)")
