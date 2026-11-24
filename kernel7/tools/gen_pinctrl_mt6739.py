#!/usr/bin/env python3
"""
Generate the mainline (pinctrl-paris) MT6739 pin controller sources from the
tables recovered by stock_pinctrl_dump.py:

  drivers/pinctrl/mediatek/pinctrl-mt6739.c
  drivers/pinctrl/mediatek/pinctrl-mtk-mt6739.h
  arch/arm/boot/dts/mediatek/mt6739-pinfunc.h

Every generated register table is verified by re-parsing the emitted C text,
running mainline's mtk_hw_pin_field_lookup() algorithm (binary search + field
arithmetic) for every pin and comparing the result against the stock table.

Usage:  gen_pinctrl_mt6739.py               generate + verify
        gen_pinctrl_mt6739.py --check       verify only, write nothing
        gen_pinctrl_mt6739.py --check-obj <pinctrl-mt6739.o>
                                            additionally decode the range tables
                                            from the compiled object and compare
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stock_pinctrl_dump as spd  # noqa: E402

HERE = Path(__file__).resolve().parent
KSRC = (HERE / "../src/linux-7.3.6").resolve()
OUT_C = KSRC / "drivers/pinctrl/mediatek/pinctrl-mt6739.c"
OUT_H = KSRC / "drivers/pinctrl/mediatek/pinctrl-mtk-mt6739.h"
OUT_PINFUNC = KSRC / "arch/arm/boot/dts/mediatek/mt6739-pinfunc.h"

X_ADDRS = 0x10      # register pitch (base, +4 = SET, +8 = CLR), GPIO and IOCFG alike
SZ_REG = 32

# mainline PINCTRL_PIN_REG_* <- stock table name
REG_MAP = [
    ("MODE", "mode", "mode"),
    ("DIR", "dir", "dir"),
    ("DI", "di", "din"),
    ("DO", "do", "dout"),
    ("SMT", "smt", "smt"),
    ("PD", "pd", "pd"),
    ("PU", "pu", "pu"),
    ("DRV", "drv", "drv"),
    ("PUPD", "pupd", "pupd"),
    ("R0", "r0", "r0"),
    ("R1", "r1", "r1"),
    ("IES", "ies", "ies"),
]


def field(e):
    return (e["ip"], e["offset"], e["bit"], e["width"])


def calc(r, pin):
    """mainline mtk_hw_pin_field_lookup() arithmetic for one range entry."""
    s_pin, e_pin, base, s_addr, x_addrs, s_bit, x_bits, fixed = r
    bits = s_bit if fixed else s_bit + (pin - s_pin) * x_bits
    return (base, s_addr + x_addrs * (bits // SZ_REG), bits % SZ_REG, x_bits)


def compress(ents):
    """Turn a per-pin stock table into mainline mtk_pin_field_calc ranges."""
    ents = sorted(ents, key=lambda e: e["pin"])
    pins = [e["pin"] for e in ents]
    assert len(set(pins)) == len(pins), "duplicate pin in stock table"
    for e in ents:
        assert e["bit"] + e["width"] <= SZ_REG, e
        assert e["offset"] % X_ADDRS == 0, e
    out, i = [], 0
    while i < len(ents):
        s = ents[i]
        reg = (s["pin"], s["pin"], s["ip"], s["offset"], X_ADDRS, s["bit"], s["width"], 0)
        # regular run: bit position advances by the field width per pin
        n_reg = 1
        while (i + n_reg < len(ents) and ents[i + n_reg]["pin"] == s["pin"] + n_reg
               and calc(reg, ents[i + n_reg]["pin"]) == field(ents[i + n_reg])):
            n_reg += 1
        # fixed run: consecutive pins share one field
        n_fix = 1
        while (i + n_fix < len(ents) and ents[i + n_fix]["pin"] == s["pin"] + n_fix
               and field(ents[i + n_fix]) == field(s)):
            n_fix += 1
        if n_fix > n_reg:
            out.append((s["pin"], s["pin"] + n_fix - 1, s["ip"], s["offset"], X_ADDRS, s["bit"], s["width"], 1))
            i += n_fix
        else:
            out.append((s["pin"], s["pin"] + n_reg - 1, s["ip"], s["offset"], X_ADDRS, s["bit"], s["width"], 0))
            i += n_reg
    return out


def emit_range(r):
    s_pin, e_pin, base, s_addr, x_addrs, s_bit, x_bits, fixed = r
    if base == 0:
        assert not fixed
        return f"\tPIN_FIELD({s_pin}, {e_pin}, 0x{s_addr:x}, 0x{x_addrs:x}, {s_bit}, {x_bits}),"
    macro = "PINS_FIELD_BASE" if fixed else "PIN_FIELD_BASE"
    return f"\t{macro}({s_pin}, {e_pin}, {base}, 0x{s_addr:04x}, 0x{x_addrs:x}, {s_bit}, {x_bits}),"


def gen_c(d):
    bases = d["bases"]
    L = []
    P = L.append
    P("// SPDX-License-Identifier: GPL-2.0")
    P("/*")
    P(" * MediaTek MT6739 pin controller driver")
    P(" *")
    P(" * Based on pinctrl-mt6765.c, Copyright (C) 2018 MediaTek Inc.")
    P(" *")
    P(" * The register tables were recovered from the pinctrl data of the v4.4")
    P(" * vendor kernel shipped on an MT6739 device (see the generator,")
    P(" * gen_pinctrl_mt6739.py); they are not taken from a datasheet.")
    P(" */")
    P("")
    P("#include <linux/module.h>")
    P('#include "pinctrl-mtk-mt6739.h"')
    P('#include "pinctrl-paris.h"')
    P("")
    P("/* MT6739 have multiple bases to program pin configuration listed as the below:")
    row = [f"iocfg[{i}]:0x{a:08X}" for i, (_n, a) in enumerate(bases)]
    P(" * " + ", ".join(row[0:3]) + ",")
    P(" * " + ", ".join(row[3:6]) + ",")
    P(" * " + ", ".join(row[6:8]) + ".")
    P(" * iocfg[0] is the GPIO block (mode/dir/din/dout), iocfg[1..7] are the")
    P(" * IOCFG_LT, _LM, _LB, _BL, _BM, _RB and _RT blocks in that order.")
    P(" * _i_base could be used to indicate what base the pin should be mapped into.")
    P(" */")
    P("")
    P("#define PIN_FIELD_BASE(_s_pin, _e_pin, _i_base, _s_addr, _x_addrs, _s_bit, _x_bits)	\\")
    P("	PIN_FIELD_CALC(_s_pin, _e_pin, _i_base, _s_addr, _x_addrs, _s_bit,	\\")
    P("		       _x_bits, 32, 0)")
    P("")
    P("#define PINS_FIELD_BASE(_s_pin, _e_pin, _i_base, _s_addr, _x_addrs, _s_bit, _x_bits)	\\")
    P("	PIN_FIELD_CALC(_s_pin, _e_pin, _i_base, _s_addr, _x_addrs, _s_bit,	\\")
    P("		      _x_bits, 32, 1)")
    P("")
    for _reg, cname, sname in REG_MAP:
        P(f"static const struct mtk_pin_field_calc mt6739_pin_{cname}_range[] = {{")
        for r in compress(d["tables"][sname]):
            P(emit_range(r))
        P("};")
        P("")
    P("static const struct mtk_pin_reg_calc mt6739_reg_cals[PINCTRL_PIN_REG_MAX] = {")
    for reg, cname, _s in REG_MAP:
        P(f"	[PINCTRL_PIN_REG_{reg}] = MTK_RANGE(mt6739_pin_{cname}_range),")
    P("};")
    P("")
    P("static const char * const mt6739_pinctrl_register_base_names[] = {")
    P('	"iocfg0", "iocfg1", "iocfg2", "iocfg3", "iocfg4", "iocfg5",')
    P('	"iocfg6", "iocfg7",')
    P("};")
    P("")
    e = d["eint"]
    P("/* Debounce periods in us, indexed by the EINT DBNC prescaler setting */")
    P("static const unsigned int mt6739_debounce_time[] = {")
    P("	" + ", ".join(str(x) for x in e["db_time"]) + ", 0")
    P("};")
    P("")
    P("static const struct mtk_eint_hw mt6739_eint_hw = {")
    P(f"	.port_mask = {e['port_mask']},")
    P(f"	.ports     = {e['ports']},")
    P(f"	.ap_num    = {e['ap_num']},")
    P(f"	.db_cnt    = {e['db_cnt']},")
    P("	.db_time   = mt6739_debounce_time,")
    P("};")
    P("")
    P("static const struct mtk_pin_soc mt6739_data = {")
    P("	.reg_cal = mt6739_reg_cals,")
    P("	.pins = mtk_pins_mt6739,")
    P("	.npins = ARRAY_SIZE(mtk_pins_mt6739),")
    P("	.ngrps = ARRAY_SIZE(mtk_pins_mt6739),")
    P("	.eint_hw = &mt6739_eint_hw,")
    P("	.gpio_m = 0,")
    P("	.base_names = mt6739_pinctrl_register_base_names,")
    P("	.nbase_names = ARRAY_SIZE(mt6739_pinctrl_register_base_names),")
    P("	.bias_set_combo = mtk_pinconf_bias_set_combo,")
    P("	.bias_get_combo = mtk_pinconf_bias_get_combo,")
    P("	.drive_set = mtk_pinconf_drive_set_raw,")
    P("	.drive_get = mtk_pinconf_drive_get_raw,")
    P("	.adv_pull_get = mtk_pinconf_adv_pull_get,")
    P("	.adv_pull_set = mtk_pinconf_adv_pull_set,")
    P("};")
    P("")
    P("static const struct of_device_id mt6739_pinctrl_of_match[] = {")
    P('	{ .compatible = "mediatek,mt6739-pinctrl", .data = &mt6739_data },')
    P("	{ }")
    P("};")
    P("MODULE_DEVICE_TABLE(of, mt6739_pinctrl_of_match);")
    P("")
    P("static struct platform_driver mt6739_pinctrl_driver = {")
    P("	.driver = {")
    P('		.name = "mt6739-pinctrl",')
    P("		.of_match_table = mt6739_pinctrl_of_match,")
    P("	},")
    P("	.probe = mtk_paris_pinctrl_probe,")
    P("};")
    P("")
    P("static int __init mt6739_pinctrl_init(void)")
    P("{")
    P("	return platform_driver_register(&mt6739_pinctrl_driver);")
    P("}")
    P("arch_initcall(mt6739_pinctrl_init);")
    P("")
    P('MODULE_LICENSE("GPL v2");')
    P('MODULE_DESCRIPTION("MediaTek MT6739 Pinctrl Driver");')
    return "\n".join(L) + "\n"


def is_virtual(d, p):
    """EINT-only pin: has an EINT but no entry in any register table."""
    return (p["eintnum"] != spd.NO_EINT
            and not any(p["number"] == e["pin"] for t in d["tables"].values() for e in t))


def gen_h(d):
    L = []
    P = L.append
    P("/* SPDX-License-Identifier: GPL-2.0 */")
    P("/*")
    P(" * MediaTek MT6739 pin descriptors")
    P(" *")
    P(" * Based on pinctrl-mtk-mt6765.h, Copyright (C) 2018 MediaTek Inc.")
    P(" *")
    P(" * Pin, EINT and function data recovered from the mtk_pins_mt6739[] table")
    P(" * of the v4.4 vendor kernel shipped on an MT6739 device.")
    P(" *")
    P(" * GPIO154..163 (the RDN/RDP/RCN camera receiver pads) only have a mode")
    P(" * field in the vendor tables: no direction, data, pull or drive registers.")
    P(" * GPIO164..168 are virtual pins that only exist to carry the SoC-internal")
    P(" * EINT 178..182 (no pad, no registers).")
    P(" *")
    P(" * The drive strength fields are programmed with raw register values, so")
    P(" * the DRV_GRP4 group below is only a placeholder.")
    P(" */")
    P("")
    P("#ifndef __PINCTRL_MTK_MT6739_H")
    P("#define __PINCTRL_MTK_MT6739_H")
    P("")
    P('#include "pinctrl-paris.h"')
    P("")
    P("static struct mtk_pin_desc mtk_pins_mt6739[] = {")
    for i, p in enumerate(d["pins"]):
        assert p["number"] == i and p["name"] == f"GPIO{i}"
        assert p["funcs"][0] == (0, f"GPIO{i}")
        muxes = [m for m, _n in p["funcs"]]
        assert muxes == sorted(set(muxes)) and max(muxes) <= 7
        P("	MTK_PIN(")
        P(f'		{i}, "{p["name"]}",')
        if p["eintnum"] == spd.NO_EINT:
            assert p["eintmux"] == spd.NO_EINT
            P("		MTK_EINT_FUNCTION(NO_EINT_SUPPORT, NO_EINT_SUPPORT),")
        else:
            # mainline's mtk_is_virt_gpio() indexes funcs[] with eint_m
            assert p["eintmux"] == 0, p
            P(f'		MTK_EINT_FUNCTION({p["eintmux"]}, {p["eintnum"]}),')
        P("		DRV_GRP4,")
        if is_virtual(d, p):
            assert p["funcs"] == [(0, f"GPIO{i}")] and p["eintmux"] == 0
            P("		MTK_FUNCTION(0, NULL)")
        else:
            for k, (m, n) in enumerate(p["funcs"]):
                P(f'		MTK_FUNCTION({m}, "{n}")' + ("," if k < len(p["funcs"]) - 1 else ""))
        P("	),")
    P("};")
    P("")
    P("#endif /* __PINCTRL_MTK_MT6739_H */")
    return "\n".join(L) + "\n"


def gen_pinfunc(d):
    L = []
    P = L.append
    P("/* SPDX-License-Identifier: GPL-2.0 */")
    P("/*")
    P(" * MediaTek MT6739 pin function definitions")
    P(" *")
    P(" * Recovered from the mtk_pins_mt6739[] table of the v4.4 vendor kernel")
    P(" * shipped on an MT6739 device.")
    P(" */")
    P("")
    P("#ifndef __MT6739_PINFUNC_H")
    P("#define __MT6739_PINFUNC_H")
    P("")
    P("#include <dt-bindings/pinctrl/mt65xx.h>")
    for p in d["pins"]:
        if is_virtual(d, p):
            continue
        P("")
        for m, n in p["funcs"]:
            assert re.fullmatch(r"[A-Za-z0-9_]+", n), n
            P(f"#define PINMUX_GPIO{p['number']}__FUNC_{n} (MTK_PIN_NO({p['number']}) | {m})")
    P("")
    P("#endif /* __MT6739_PINFUNC_H */")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- verification

RANGE_RE = re.compile(r"^\t(PIN_FIELD|PIN_FIELD_BASE|PINS_FIELD_BASE)\(([^)]*)\),$")


def parse_c_ranges(text):
    """Parse the emitted C back into {cname: [range tuples]}."""
    tabs, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"^static const struct mtk_pin_field_calc mt6739_pin_(\w+)_range\[\] = \{$", line)
        if m:
            cur = tabs.setdefault(m.group(1), [])
            continue
        if line == "};":
            cur = None
            continue
        m = RANGE_RE.match(line)
        if m and cur is not None:
            a = [int(x, 0) for x in m.group(2).split(",")]
            if m.group(1) == "PIN_FIELD":
                s_pin, e_pin, s_addr, x_addrs, s_bit, x_bits = a
                cur.append((s_pin, e_pin, 0, s_addr, x_addrs, s_bit, x_bits, 0))
            else:
                s_pin, e_pin, base, s_addr, x_addrs, s_bit, x_bits = a
                cur.append((s_pin, e_pin, base, s_addr, x_addrs, s_bit, x_bits,
                            1 if m.group(1) == "PINS_FIELD_BASE" else 0))
    return tabs


def lookup(ranges, pin):
    """Faithful copy of mtk_hw_pin_field_lookup()'s binary search."""
    start, end = 0, len(ranges) - 1
    while start <= end:
        check = (start + end) >> 1
        r = ranges[check]
        if r[0] <= pin <= r[1]:
            f = calc(r, pin)
            assert f[2] + f[3] <= SZ_REG, ("field straddles a register", r, pin)
            return f
        if start == end:
            break
        if pin < r[0]:
            end = check - 1
        else:
            start = check + 1
    return None


def verify(d, c_text):
    tabs = parse_c_ranges(c_text)
    assert set(tabs) == {c for _r, c, _s in REG_MAP}, set(tabs)
    npins = d["npins"]
    total = 0
    for _reg, cname, sname in REG_MAP:
        stock = {e["pin"]: field(e) for e in d["tables"][sname]}
        rs = tabs[cname]
        assert all(rs[i][1] < rs[i + 1][0] for i in range(len(rs) - 1)), f"{cname}: unsorted/overlap"
        for pin in range(npins):
            got = lookup(rs, pin)
            assert got == stock.get(pin), (cname, pin, got, stock.get(pin))
            total += 1
        print(f"  {cname:5s}: {len(stock):3d} stock entries -> {len(rs):3d} ranges, all {npins} pins match")
    # no two properties may claim overlapping bits of the same register, and
    # inside one property two pins either share a whole field or are disjoint
    used = {}
    for _reg, _c, sname in REG_MAP:
        for e in d["tables"][sname]:
            for b in range(e["bit"], e["bit"] + e["width"]):
                k = (e["ip"], e["offset"], b)
                owner = (sname, e["bit"], e["width"])
                assert used.setdefault(k, owner) == owner, (k, used[k], owner, e["pin"])
    # every table offset stays inside its 0x200 IOCFG window / the GPIO block
    for _reg, _c, sname in REG_MAP:
        for e in d["tables"][sname]:
            assert e["offset"] < (0x1000 if e["ip"] == 0 else 0x200), e
    print(f"  {total} (property, pin) lookups verified; no cross-property bit overlap")


def verify_header(d, h_text, pf_text):
    """Re-parse the emitted pin descriptor header and pinfunc header."""
    blocks = re.findall(r"\tMTK_PIN\(\n(.*?)\n\t\),", h_text, re.S)
    assert len(blocks) == d["npins"], len(blocks)
    nfunc = 0
    for p, b in zip(d["pins"], blocks):
        m = re.match(r'\t\t(\d+), "(\w+)",\n\t\tMTK_EINT_FUNCTION\((\w+), (\w+)\),\n\t\tDRV_GRP4,\n(.*)', b, re.S)
        num, name, em, en, rest = m.groups()
        assert (int(num), name) == (p["number"], p["name"])
        if en == "NO_EINT_SUPPORT":
            assert em == "NO_EINT_SUPPORT" and p["eintnum"] == spd.NO_EINT
        else:
            assert (int(em), int(en)) == (p["eintmux"], p["eintnum"])
        funcs = [(int(a), b_) for a, b_ in re.findall(r'MTK_FUNCTION\((\d+), "(\w+)"\)', rest)]
        if is_virtual(d, p):
            assert rest.strip() == "MTK_FUNCTION(0, NULL)"
        else:
            assert funcs == p["funcs"], (num, funcs, p["funcs"])
            nfunc += len(funcs)
    defs = re.findall(r"^#define PINMUX_GPIO(\d+)__FUNC_(\w+) \(MTK_PIN_NO\((\d+)\) \| (\d+)\)$", pf_text, re.M)
    want = [(str(p["number"]), n, str(p["number"]), str(m)) for p in d["pins"] if not is_virtual(d, p)
            for m, n in p["funcs"]]
    assert defs == want
    assert len({(a, b_) for a, b_, _c, _d in defs}) == len(defs), "duplicate pinfunc macro"
    print(f"  pin header: {len(blocks)} pins / {nfunc} functions and {len(defs)} PINMUX macros match the stock table")


def verify_object(d, obj):
    """Decode the mt6739_pin_*_range arrays out of the compiled (ARM, little
    endian ELF32 or ELF64) object and compare them with the stock tables."""
    import struct
    b = Path(obj).read_bytes()
    assert b[:4] == b"\x7fELF" and b[5] == 1
    is64 = b[4] == 2
    if is64:
        shoff, = struct.unpack_from("<Q", b, 0x28)
        shentsize, shnum, _shstrndx = struct.unpack_from("<HHH", b, 0x3A)
    else:
        shoff, = struct.unpack_from("<I", b, 0x20)
        shentsize, shnum, _shstrndx = struct.unpack_from("<HHH", b, 0x2E)
    secs = []
    for i in range(shnum):
        o = shoff + i * shentsize
        if is64:
            _n, typ, _f, _a, off, size, link, _i, _al, ent = struct.unpack_from("<IIQQQQIIQQ", b, o)
        else:
            _n, typ, _f, _a, off, size, link, _i, _al, ent = struct.unpack_from("<IIIIIIIIII", b, o)
        secs.append((typ, off, size, link, ent))
    symtab = next(s for s in secs if s[0] == 2)
    strtab = secs[symtab[3]]
    syms = {}
    for o in range(symtab[1], symtab[1] + symtab[2], symtab[4]):
        if is64:
            name, _info, _other, shndx, value, size = struct.unpack_from("<IBBHQQ", b, o)
        else:
            name, value, size, _info, _other, shndx = struct.unpack_from("<IIIBBH", b, o)
        s = strtab[1] + name
        syms[b[s:b.index(b"\0", s)].decode()] = (shndx, value, size)
    ENT = 20     # struct mtk_pin_field_calc
    total = 0
    for _reg, cname, sname in REG_MAP:
        shndx, value, size = syms[f"mt6739_pin_{cname}_range"]
        assert size % ENT == 0
        base = secs[shndx][1] + value
        rs = []
        for i in range(size // ENT):
            s_pin, e_pin, i_base, s_addr, x_addrs, s_bit, x_bits, sz_reg, fixed = \
                struct.unpack_from("<HHB3xIBBBBB3x", b, base + ENT * i)
            assert sz_reg == SZ_REG
            rs.append((s_pin, e_pin, i_base, s_addr, x_addrs, s_bit, x_bits, fixed))
        stock = {e["pin"]: field(e) for e in d["tables"][sname]}
        for pin in range(d["npins"]):
            assert lookup(rs, pin) == stock.get(pin), (cname, pin)
            total += 1
    print(f"  object {obj}: {total} (property, pin) lookups decoded from the compiled tables match the stock tables")


def main():
    d = spd.load()
    c_text, h_text, pf_text = gen_c(d), gen_h(d), gen_pinfunc(d)
    print("verifying generated register tables against the stock tables:")
    verify(d, c_text)
    verify_header(d, h_text, pf_text)
    if "--check-obj" in sys.argv:
        verify_object(d, sys.argv[sys.argv.index("--check-obj") + 1])
    if "--check" in sys.argv or "--check-obj" in sys.argv:
        for path, text in ((OUT_C, c_text), (OUT_H, h_text), (OUT_PINFUNC, pf_text)):
            same = path.exists() and path.read_text() == text
            print(f"  {'up to date' if same else 'DIFFERS   '}  {path}")
        return
    for path, text in ((OUT_C, c_text), (OUT_H, h_text), (OUT_PINFUNC, pf_text)):
        path.write_text(text)
        print(f"wrote {path} ({len(text.splitlines())} lines)")


if __name__ == "__main__":
    main()
