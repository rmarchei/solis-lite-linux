#!/usr/bin/env python3
"""
Generate the mainline-style MT6739 clock driver and its DT binding header from
the tables found in the device's own stock 4.4.95 kernel (see stock_clk_dump.py).

  gen_clk_mt6739.py <linux-tree>

Writes:
  include/dt-bindings/clock/mediatek,mt6739-clk.h
  drivers/clk/mediatek/clk-mt6739.c

Numbering: mainline's mtk_clk_simple_probe() sizes the onecell array by the
number of clocks, so IDs must be dense.  infracfg_ao IDs are
identical to the vendor (stock DT) numbering, apmixedsys IDs are vendor - 1,
topckgen factor IDs 0..39 are
identical too, f_f26m_ck takes the free slot 40, and the muxes are renumbered
densely from 41 (vendor used 41, 44..66).  The vendor ID is kept in a comment.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stock_clk_dump as S  # noqa: E402

T = S.dump()

# PLL table (76-byte vendor mtk_pll_data) @ 0xc0bb0144, 6 entries
PLLS = []
for i in range(6):
    a = 0xC0BB0144 + 76 * i
    f = [S.u32(a + 4 * k) for k in range(19)]
    PLLS.append(dict(id=f[0], name=S.cstr(f[1]), reg=f[2], pwr_reg=f[3], en_mask=f[4], pd_reg=f[5],
                     pd_shift=f[7], flags=f[8], rst_bar_mask=f[10], fmax=f[11], fmin=f[12],
                     pcwibits=f[14], pcwbits=f[15], pcw_reg=f[16], pcw_shift=f[17]))

# Clocks the vendor kernel never gates (its init masks INFRA CG*_SET leave these
# bits alone and no vendor driver owns them) and that the system depends on.
CRITICAL_GATES = {
    "infra_pmic_tmr": "PMIC wrapper timer",
    "infra_pmic_ap": "PMIC wrapper (AP channel)",
    "infra_pmic_md": "PMIC wrapper (modem channel, shared SPI master)",
    "infra_pmic_conn": "PMIC wrapper (connsys channel, shared SPI master)",
    "infra_apxgpt": "APXGPT system timer block",
    "infra_dvfsrc": "DVFSRC (vcore arbitration, owned by firmware)",
    "infra_dapc": "device APC (bus access permission controller)",
    "infra_dramc26": "DRAM controller 26 MHz",
}


def cid(prefix, name):
    return f"CLK_{prefix}_{name.upper()}"


def gen_header():
    o = []
    o.append("/* SPDX-License-Identifier: (GPL-2.0-only OR BSD-2-Clause) */")
    o.append("/*")
    o.append(" * MediaTek MT6739 clock IDs.")
    o.append(" *")
    o.append(" * infracfg_ao and topckgen IDs 0..39 match the vendor 4.4 kernel numbering,")
    o.append(" * apmixedsys IDs are vendor ID - 1 and the topckgen muxes are renumbered\n * densely (vendor ID in the comment).")
    o.append(" */")
    o.append("")
    o.append("#ifndef _DT_BINDINGS_CLK_MEDIATEK_MT6739_H")
    o.append("#define _DT_BINDINGS_CLK_MEDIATEK_MT6739_H")
    o.append("")
    o.append("/* APMIXEDSYS */")
    for p in PLLS:
        o.append(f"#define {cid('APMIXED', p['name']):<34} {p['id'] - 1}\t/* vendor {p['id']} */")
    o.append("")
    o.append("/* TOPCKGEN */")
    for f in T["factors"]:
        o.append(f"#define {cid('TOP', f['name']):<34} {f['id']}")
    o.append(f"#define {cid('TOP', 'f_f26m_ck'):<34} 40")
    for n, m in enumerate(T["muxes"]):
        o.append(f"#define {cid('TOP', m['name']):<34} {41 + n}\t/* vendor {m['id']} */")
    o.append("")
    o.append("/* INFRACFG_AO */")
    for g in sorted(T["infra_gates"], key=lambda g: g["id"]):
        o.append(f"#define {cid('INFRA', g['name'][6:]):<34} {g['id']}")
    o.append("")
    o.append("#endif /* _DT_BINDINGS_CLK_MEDIATEK_MT6739_H */")
    return "\n".join(o) + "\n"


def gen_driver():
    o = []
    A = o.append
    A("// SPDX-License-Identifier: GPL-2.0-only")
    A("/*")
    A(" * MediaTek MT6739 clock driver: apmixedsys PLLs, topckgen and infracfg_ao.")
    A(" *")
    A(" * All register offsets, bit positions, parent lists and PLL parameters were")
    A(" * extracted from the clock tables of a vendor Linux 4.4.95 MT6739 kernel")
    A(" * (mtk_apmixed_init / mtk_top_init / mtk_infra_init); this file is generated")
    A(" * from those tables, do not edit the tables by hand.")
    A(" *")
    A(" * Not covered (no user on headless boards): mmsys, imgsys, vencsys, audio and")
    A(" * the scpsys power domains.")
    A(" */")
    A("")
    A("#include <linux/clk-provider.h>")
    A("#include <linux/io.h>")
    A("#include <linux/mod_devicetable.h>")
    A("#include <linux/module.h>")
    A("#include <linux/of_address.h>")
    A("#include <linux/platform_device.h>")
    A("")
    A("#include \"clk-gate.h\"")
    A("#include \"clk-mtk.h\"")
    A("#include \"clk-mux.h\"")
    A("#include \"clk-pll.h\"")
    A("")
    A("#include <dt-bindings/clock/mediatek,mt6739-clk.h>")
    A("")
    A("static DEFINE_SPINLOCK(mt6739_clk_lock);")
    A("")
    A("/* topckgen */")
    A("static const struct mtk_fixed_clk top_fixed_clks[] = {")
    f = T["fixed"][0]
    A(f"\tFIXED_CLK({cid('TOP', f['name'])}, \"{f['name']}\", \"{f['parent']}\", {f['rate']}),")
    A("};")
    A("")
    A("/*")
    A(" * syspll_d3/d5/d7 have active-high output enables in MAINPLL_CON0[30:28],")
    A(" * which the vendor driver models as gated factors.  Here the apmixedsys probe")
    A(" * switches all three on once and they are plain factors.")
    A(" */")
    A("static const struct mtk_fixed_factor top_divs[] = {")
    for f in T["factors"]:
        A(f"\tFACTOR({cid('TOP', f['name'])}, \"{f['name']}\", \"{f['parent']}\", {f['mult']}, {f['div']}),")
    A("};")
    A("")
    for m in T["muxes"]:
        A(f"static const char * const {m['name']}_parents[] = {{")
        line = "\t"
        for p in m["parents"]:
            item = f"\"{p}\", "
            if len(line) + len(item) > 78:
                A(line.rstrip())
                line = "\t"
            line += item
        A(line.rstrip().rstrip(","))
        A("};")
        A("")
    A("static const struct mtk_mux top_muxes[] = {")
    for m in T["muxes"]:
        ident = cid("TOP", m["name"])
        par = f"{m['name']}_parents"
        regs = f"{m['mux_ofs']:#05x}, {m['set_ofs']:#05x}, {m['clr_ofs']:#05x}"
        upd_ofs = 0 if m["upd_ofs"] == 0xFFFFFFFF else m["upd_ofs"]
        if m["gate_shift"] < 0:
            flags = "CLK_SET_RATE_PARENT"
            if m["name"] == "axi_sel":
                flags = "CLK_IS_CRITICAL | CLK_SET_RATE_PARENT"
            A(f"\tGATE_CLR_SET_UPD_FLAGS({ident}, \"{m['name']}\", {par},")
            A(f"\t\t\t       {regs}, {m['mux_shift']}, {m['mux_width']}, 0,")
            A(f"\t\t\t       {upd_ofs:#05x}, {m['upd_shift']}, {flags},")
            A("\t\t\t       mtk_mux_clr_set_upd_ops),")
        else:
            A(f"\tMUX_GATE_CLR_SET_UPD({ident}, \"{m['name']}\", {par},")
            A(f"\t\t\t     {regs}, {m['mux_shift']}, {m['mux_width']}, {m['gate_shift']},")
            A(f"\t\t\t     {upd_ofs:#05x}, {m['upd_shift']}),")
    A("};")
    A("")
    A("static const struct mtk_clk_desc topckgen_desc = {")
    A("\t.fixed_clks = top_fixed_clks,")
    A("\t.num_fixed_clks = ARRAY_SIZE(top_fixed_clks),")
    A("\t.factor_clks = top_divs,")
    A("\t.num_factor_clks = ARRAY_SIZE(top_divs),")
    A("\t.mux_clks = top_muxes,")
    A("\t.num_mux_clks = ARRAY_SIZE(top_muxes),")
    A("\t.clk_lock = &mt6739_clk_lock,")
    A("};")
    A("")
    A("/* infracfg_ao */")
    regsets = sorted({(g["set"], g["clr"], g["sta"]) for g in T["infra_gates"]})
    names = {}
    for n, (s, c, st) in enumerate(regsets):
        names[(s, c, st)] = f"infra{n}_cg_regs"
        A(f"static const struct mtk_gate_regs infra{n}_cg_regs = {{")
        A(f"\t.set_ofs = {s:#04x},")
        A(f"\t.clr_ofs = {c:#04x},")
        A(f"\t.sta_ofs = {st:#04x},")
        A("};")
        A("")
    for n in range(len(regsets)):
        A(f"#define GATE_INFRA{n}_FLAGS(_id, _name, _parent, _shift, _flags)\t\\")
        A(f"\tGATE_MTK_FLAGS(_id, _name, _parent, &infra{n}_cg_regs, _shift,\t\\")
        A("\t\t       &mtk_clk_gate_ops_setclr, _flags)")
        A("")
        A(f"#define GATE_INFRA{n}(_id, _name, _parent, _shift)\t\t\t\\")
        A(f"\tGATE_INFRA{n}_FLAGS(_id, _name, _parent, _shift, 0)")
        A("")
    A("static const struct mtk_gate infra_clks[] = {")
    for g in T["infra_gates"]:
        assert g["ops"] == "0xc0bafeb0", g  # vendor mtk_clk_gate_ops_setclr for every infra gate
        n = regsets.index((g["set"], g["clr"], g["sta"]))
        ident = cid("INFRA", g["name"][6:])
        if g["name"] in CRITICAL_GATES:
            A(f"\t/* {CRITICAL_GATES[g['name']]}: never gated by the vendor kernel */")
            A(f"\tGATE_INFRA{n}_FLAGS({ident}, \"{g['name']}\", \"{g['parent']}\", {g['shift']},")
            A("\t\t\t  CLK_IS_CRITICAL),")
        else:
            A(f"\tGATE_INFRA{n}({ident}, \"{g['name']}\", \"{g['parent']}\", {g['shift']}),")
    A("};")
    A("")
    A("static const struct mtk_clk_desc infra_desc = {")
    A("\t.clks = infra_clks,")
    A("\t.num_clks = ARRAY_SIZE(infra_clks),")
    A("};")
    A("")
    A("/* apmixedsys */")
    A("#define MT6739_PLL_FMAX\t\t(3000UL * MHZ)")
    A("#define MT6739_PLL_FMIN\t\t(1000UL * MHZ)")
    A("#define MT6739_CON0_RST_BAR\tBIT(24)")
    A("")
    A("#define MT6739_MAINPLL_CON0\t0x220")
    A("#define MT6739_MAINPLL_DIV_EN\tGENMASK(30, 28)\t/* syspll_d7, _d5, _d3 */")
    A("")
    A("#define MT6739_PLL_PWR_ON\tBIT(0)\t/* xPLL_PWR_CON0 */")
    A("#define MT6739_PLL_EN\t\tBIT(0)\t/* xPLL_CON0 */")
    A("")
    A("/*")
    A(" * PLL handover from the boot chain.")
    A(" *")
    A(" * The vendor driver's prepare returns at once when xPLL_PWR_CON0 bit 0")
    A(" * (PWR_ON) is set and otherwise runs the power-up sequence; it never looks")
    A(" * at the enable bit.  The generic mtk_pll_prepare() always runs the sequence,")
    A(" * which on a running PLL means ORing the enable mask into the control")
    A(" * register of a PLL the system is being clocked from right now.")
    A(" *")
    A(" *   PWR_ON  EN   vendor          here")
    A(" *     1     1   leave alone     leave alone  (running: mainpll, univpll...)")
    A(" *     0     1   power up        leave alone  (should not exist; it outputs)")
    A(" *     1     0   leave alone     leave alone and warn: the clock stays off,")
    A(" *                               exactly as it would under the vendor kernel")
    A(" *     0     0   power up        power up     (vendor sequence and mask)")
    A(" *")
    A(" * So a PLL is only ever programmed when it is neither powered nor enabled.")
    A(" */")
    A("static int mt6739_pll_prepare(struct clk_hw *hw)")
    A("{")
    A("\tstruct mtk_clk_pll *pll = to_mtk_clk_pll(hw);")
    A("\tbool pwr_on = readl(pll->pwr_addr) & MT6739_PLL_PWR_ON;")
    A("\tbool enabled = readl(pll->base_addr) & MT6739_PLL_EN;")
    A("")
    A("\tif (!pwr_on && !enabled)")
    A("\t\treturn mtk_pll_prepare(hw);")
    A("")
    A("\tif (!enabled)")
    A("\t\tpr_warn(\"%s: powered but not enabled at handover, left as is\\n\",")
    A("\t\t\tclk_hw_get_name(hw));")
    A("")
    A("\treturn 0;")
    A("}")
    A("")
    A("static const struct clk_ops mt6739_pll_ops = {")
    A("\t.is_prepared = mtk_pll_is_prepared,")
    A("\t.prepare = mt6739_pll_prepare,")
    A("\t.unprepare = mtk_pll_unprepare,")
    A("\t.recalc_rate = mtk_pll_recalc_rate,")
    A("\t.determine_rate = mtk_pll_determine_rate,")
    A("\t.set_rate = mtk_pll_set_rate,")
    A("};")
    A("")
    A("#define PLL(_id, _name, _reg, _pwr_reg, _en_mask, _flags, _pcwbits,\t\\")
    A("\t    _pcwibits, _pd_reg, _pd_shift, _pcw_reg, _pcw_shift) {\t\\")
    A("\t\t.id = _id,\t\t\t\t\t\t\\")
    A("\t\t.name = _name,\t\t\t\t\t\t\\")
    A("\t\t.parent_name = \"clk26m\",\t\t\t\t\\")
    A("\t\t.reg = _reg,\t\t\t\t\t\t\\")
    A("\t\t.pwr_reg = _pwr_reg,\t\t\t\t\t\\")
    A("\t\t.en_mask = _en_mask,\t\t\t\t\t\\")
    A("\t\t.flags = _flags,\t\t\t\t\t\\")
    A("\t\t.rst_bar_mask = MT6739_CON0_RST_BAR,\t\t\t\\")
    A("\t\t.fmax = MT6739_PLL_FMAX,\t\t\t\t\\")
    A("\t\t.fmin = MT6739_PLL_FMIN,\t\t\t\t\\")
    A("\t\t.pcwbits = _pcwbits,\t\t\t\t\t\\")
    A("\t\t.pcwibits = _pcwibits,\t\t\t\t\t\\")
    A("\t\t.pd_reg = _pd_reg,\t\t\t\t\t\\")
    A("\t\t.pd_shift = _pd_shift,\t\t\t\t\t\\")
    A("\t\t.pcw_reg = _pcw_reg,\t\t\t\t\t\\")
    A("\t\t.pcw_shift = _pcw_shift,\t\t\t\t\\")
    A("\t\t.ops = &mt6739_pll_ops,\t\t\t\t\\")
    A("\t}")
    A("")
    A("/* en_mask, flags and field layout are the vendor values */")
    A("static const struct mtk_pll_data plls[] = {")
    for p in PLLS:
        assert p["fmax"] == 3000000000 and p["fmin"] == 1000000000 and p["rst_bar_mask"] == 1 << 24
        en = p["en_mask"]
        flags = "HAVE_RST_BAR" if p["flags"] & 1 else "0"
        if p["name"] == "mainpll":
            flags = "HAVE_RST_BAR | PLL_AO"
        A(f"\tPLL({cid('APMIXED', p['name'])}, \"{p['name']}\", {p['reg']:#06x}, {p['pwr_reg']:#06x},")
        A(f"\t    {en:#010x}, {flags}, {p['pcwbits']}, {p['pcwibits']},")
        A(f"\t    {p['pd_reg']:#06x}, {p['pd_shift']}, {p['pcw_reg']:#06x}, {p['pcw_shift']}),")
    A("};")
    A("")
    A("""static int clk_mt6739_apmixed_probe(struct platform_device *pdev)
{
	struct clk_hw_onecell_data *clk_data;
	void __iomem *base;
	int ret;

	clk_data = mtk_devm_alloc_clk_data(&pdev->dev, ARRAY_SIZE(plls));
	if (!clk_data)
		return -ENOMEM;
	platform_set_drvdata(pdev, clk_data);

	/*
	 * MAINPLL_CON0[30:28] gate the /7, /5 and /3 outputs of the main PLL
	 * (1 = on).  The vendor driver flips each bit when its divider gains or
	 * loses the last user; mainline's fixed-factor clocks cannot gate, and
	 * a divider the bootloader happened to leave off would be a clock that
	 * reports a rate but does not tick.  So all three are switched on once
	 * here, with the same OR-in-a-bit write the vendor performs on the
	 * running PLL at run time.  It is the only write this driver makes to a
	 * live PLL; the cost is the idle power of three dividers.
	 */
	base = of_iomap(pdev->dev.of_node, 0);
	if (!base)
		return -ENOMEM;
	writel(readl(base + MT6739_MAINPLL_CON0) | MT6739_MAINPLL_DIV_EN,
	       base + MT6739_MAINPLL_CON0);
	iounmap(base);

	ret = mtk_clk_register_plls(&pdev->dev, plls, ARRAY_SIZE(plls),
				    clk_data);
	if (ret)
		return dev_err_probe(&pdev->dev, ret,
				     "failed to register PLLs\\n");

	ret = devm_of_clk_add_hw_provider(&pdev->dev, of_clk_hw_onecell_get,
					  clk_data);
	if (ret)
		mtk_clk_unregister_plls(plls, ARRAY_SIZE(plls), clk_data);

	return ret;
}

static void clk_mt6739_apmixed_remove(struct platform_device *pdev)
{
	struct clk_hw_onecell_data *clk_data = platform_get_drvdata(pdev);

	mtk_clk_unregister_plls(plls, ARRAY_SIZE(plls), clk_data);
}

static const struct of_device_id of_match_clk_mt6739_apmixed[] = {
	{ .compatible = "mediatek,mt6739-apmixedsys" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, of_match_clk_mt6739_apmixed);

static struct platform_driver clk_mt6739_apmixed_drv = {
	.probe = clk_mt6739_apmixed_probe,
	.remove = clk_mt6739_apmixed_remove,
	.driver = {
		.name = "clk-mt6739-apmixed",
		.of_match_table = of_match_clk_mt6739_apmixed,
	},
};

static const struct of_device_id of_match_clk_mt6739[] = {
	{ .compatible = "mediatek,mt6739-topckgen", .data = &topckgen_desc },
	{ .compatible = "mediatek,mt6739-infracfg-ao", .data = &infra_desc },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, of_match_clk_mt6739);

static struct platform_driver clk_mt6739_drv = {
	.probe = mtk_clk_simple_probe,
	.remove = mtk_clk_simple_remove,
	.driver = {
		.name = "clk-mt6739",
		.of_match_table = of_match_clk_mt6739,
	},
};

static struct platform_driver * const clk_mt6739_drivers[] = {
	&clk_mt6739_apmixed_drv,
	&clk_mt6739_drv,
};

/*
 * Registered early: the eMMC, I2C and PMIC wrapper all sit behind these clocks
 * and there is no serial console to tell a deferred-probe stall apart.
 */
static int __init clk_mt6739_init(void)
{
	return platform_register_drivers(clk_mt6739_drivers,
					 ARRAY_SIZE(clk_mt6739_drivers));
}
arch_initcall(clk_mt6739_init);

static void __exit clk_mt6739_exit(void)
{
	platform_unregister_drivers(clk_mt6739_drivers,
				    ARRAY_SIZE(clk_mt6739_drivers));
}
module_exit(clk_mt6739_exit);

MODULE_DESCRIPTION("MediaTek MT6739 clock driver");
MODULE_LICENSE("GPL");""")
    return "\n".join(o) + "\n"


def main():
    tree = Path(sys.argv[1])
    (tree / "include/dt-bindings/clock/mediatek,mt6739-clk.h").write_text(gen_header())
    (tree / "drivers/clk/mediatek/clk-mt6739.c").write_text(gen_driver())
    print("wrote mediatek,mt6739-clk.h and clk-mt6739.c:",
          len(PLLS), "PLLs,", len(T["factors"]), "factors,", len(T["muxes"]), "muxes,",
          len(T["infra_gates"]), "infra gates")


if __name__ == "__main__":
    main()
