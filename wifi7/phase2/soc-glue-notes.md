# SoC glue for CONSYS on the MT6739 (Skyroam Solis Lite): notes

Branch `wifi-soc` in `wifi7/src/wt-soc`, based on `wifi-import`. Mainline 7.3.6, 32-bit ARM.
Nothing here has run on hardware. File:line references are to the `wt-soc` tree at `wifi-soc`.
"Audit" means `wifi7/phase1/02-soc-dependencies.md`, "stock" the vendor 4.4 kernel and modules from the device.

## 0. Status

Done, builds with no warnings, all static checks pass. Five commits (the fifth is the coordinator's follow-up). **Rebased onto the
Rev 7 base: see §13; the SHAs below are the pre-Rev-7 ones, the current ones are in §13.2.**

| Commit | Subject | Files |
| :-- | :-- | :-- |
| 163740677 | pmdomain: mediatek: add MT6739 CONN power domain | `drivers/pmdomain/mediatek/mt6739-pm-domains.h` (new), `mtk-pm-domains.c`, `include/linux/soc/mediatek/infracfg.h`, `include/dt-bindings/power/mediatek,mt6739-power.h` (new), YAML `power/mediatek,power-controller.yaml`, `mfd/mediatek,mt8195-scpsys.yaml` |
| 7b4f4eaa8 | watchdog: mtk_wdt: expose the MT6739 CONSYS MCU reset | `drivers/watchdog/mtk_wdt.c`, `include/dt-bindings/reset/mediatek,mt6739-resets.h` (new), YAML `watchdog/mediatek,mtk-wdt.yaml` |
| a635798ed | ARM: dts: mediatek: mt6739: add SPM power controller, CONSYS, Wi-Fi and BTIF | `arch/arm/boot/dts/mediatek/mt6739.dtsi` |
| 9589d33cc | ARM: dts: mediatek: add Skyroam Solis Lite Wi-Fi bring-up board | `mt6739-skyroam-solis-lite-wifi.dts` (new), dts `Makefile` |
| c94341ab3 | ARM: dts: mediatek: mt6739: attach the CONN domain through a child node | `mt6739.dtsi`: `power-domains` moved from consys into the child `conn-power`, removed from wifi (§1.5, §5a) |

Outside the tree: `wifi7/config/wifi-soc.fragment`, this file, `wifi7/logs/soc-build.log` (first four commits) and
`wifi7/logs/soc-build-connchild.log` (after c94341ab3). Scratch in `wifi7/tmp/soc/`
(`dtcheck.py`, the decompiled trees, the overlay-merged tree, the dtc diffs).

Nothing under `drivers/misc/mediatek/` was touched (`git diff --name-only wifi-import..wifi-soc`: 12 files, none there).

Where I deviated from the brief (details in the sections below):

1. The CONN domain is flagged `MTK_SCPD_KEEP_DEFAULT_OFF`. MT8183's CONN entry does not have that flag. Without it the
   driver would power CONN up at probe and genpd would keep it up until sync_state (§1.5).
2. The bus-protection regmap comes from `access-controllers = <&infracfg>` on the power controller. The audit template put
   `mediatek,infracfg` on the domain node, which the 7.3.6 binding marks deprecated.
3. `resets`/`reset-names`, `memory-region`, `mediatek,pmic`, the supplies and the watchdog `#reset-cells` are in the
   board file, not the .dtsi. The PMIC and the reservation are board-level anyway. `#reset-cells` belongs in the .dtsi,
   but there it would add a property to the enabled watchdog node of the stage-1/2 trees, and dtc warns about `resets`
   without `#reset-cells`. The final DTB carries the contract exactly.
4. The consys node is labelled `soc_consys`, because `consys` is one of the 37 labels the vendor ODM overlay resolves
   (PORT_NOTES §4.3 convention, as `soc_i2cN`).
5. The reset ID is named `MT6739_TOPRGU_CONN_MCU_SW_RST` (MT8183 uses that name for the same bit 12). The reset count
   (13) is a driver-local define like `MT7988_TOPRGU_SW_RST_NUM`, not part of the binding header.
6. I also listed `mediatek,mt6739-wdt` in the watchdog YAML and `mediatek,mt6739-scpsys` in the SCPSYS MFD YAML.
7. Binding and driver share a commit, as the brief asked. checkpatch therefore warns "DT binding docs and includes
   should be a separate patch"; those are its only warnings.

## 1. CONN power domain

### 1.1 Field-by-field derivation

The primary evidence is the stock `spm_mtcmos_ctrl_conn` @0xc08b3b10 (`phase1/analysis-soc/stock_spm_mtcmos_ctrl_conn.dis.txt`),
which I re-read instruction by instruction. `r4` = 0xc135e718: `[r4]` is the SPM base and `[r4+4]` the INFRACFG_AO base
(audit §1.2, `mt_scpsys_init`).

| Field | Value | Stock evidence (disassembly) | Vendor source | In the driver |
| :-- | :-- | :-- | :-- | :-- |
| `ctl_offs` | 0x32c | every RMW is `ldr/str r3,[r2,#0x32c]` with r2 = SPM | `CONSYS_TOP1_PWR_CTRL_OFFSET 0x32c` (mt6739.h:58) | `0x032c` |
| control bits | RST_B 0, ISO 1, PWR_ON 2, PWR_ON_2ND 3, CLK_DIS 4 | `orr #4`, `orr #8`, `bic #0x10`, `bic #2`, `orr #1` (on); `orr #2`, `orr #0x10`, `bic #1`, `bic #4`, `bic #8` (off) | `CONSYS_SPM_PWR_RST/ISO_S/ON/ON_S/CLK_CTRL_BIT` (mt6739.h:123-127) | generic `PWR_*_BIT` (mtk-pm-domains.c:46-50) |
| `pwr_sta_offs` | 0x180 | `add r1,r3,#0x180; ldr r2,[r1]` | `CONSYS_PWR_CONN_ACK_OFFSET 0x180` (mt6739.h:59) | `0x0180` |
| `pwr_sta2nd_offs` | 0x184 | `ldr r2,[r3,#0x184]` | `CONSYS_PWR_CONN_ACK_S_OFFSET 0x184` (mt6739.h:60) | `0x0184` |
| `sta_mask` | BIT(1) | `tst r2,#2` in both polls | `CONSYS_PWR_ON_ACK_BIT`, `..._ACK_S_BIT` = BIT(1) | `PWR_STATUS_CONN` (= BIT(1)); `sta2nd_mask` 0, so the same mask is used for 0x184 |
| SRAM bits | none | no bit 8-15 operation anywhere in the function | mt6739.h:128 defines `CONSYS_SRAM_CONN_PD_BIT` (bit 8), but nothing in mt6739.c uses it | `sram_pdn_bits = 0`, `sram_pdn_ack_bits = 0` |
| bus protection SET | INFRACFG_AO+0x2a0 := 0x6000 | `mov r5,#0x6000; str r5,[r3,#0x2a0]` (r3 = INFRACFG_AO), 0xc08b3b28 | `CONSYS_PROT_MASK` = BIT(13)\|BIT(14) (mt6739.h:117) | `MT6739_TOP_AXI_PROT_EN_SET 0x2a0` |
| bus protection CLR | INFRACFG_AO+0x2a4 := 0x6000 | `str r2,[r3,#0x2a4]`, 0xc08b3c80 | (as above) | `MT6739_TOP_AXI_PROT_EN_CLR 0x2a4` |
| bus protection STA | INFRACFG_AO+0x228, all mask bits set | `spm_topaxi_protect_ready1(0x6000)`: `add r2,r2,#0x228`, loops while `mask & ~sta` | `CONSYS_TOPAXI_PROT_STA1_OFFSET 0x1228` relative to TOPCKGEN = INFRACFG_AO+0x228 | `MT6739_TOP_AXI_PROT_EN_STA1 0x228` |
| bus mask | BIT(13)\|BIT(14) | literal 0x6000 | `CONSYS_PROT_MASK` | `MT6739_TOP_AXI_PROT_EN_CONN` |
| clear ack | not awaited | after the CLR store the function only does `dsb; arm_heavy_mb` and returns | — | `BUS_PROT_WR_IGN` (`BUS_PROT_IGNORE_CLR_ACK`) |
| caps | `MTK_SCPD_KEEP_DEFAULT_OFF` | (stock never powers CONN outside wmt) | — | see §1.5 |

The audit's "bit-for-bit the MT8183 entry" holds for the register values only. MT8183 uses the same offsets and the
same mask, but `BUS_PROT_WR` (it waits for the clear ack) and no caps flag.

Two side notes:
- The vendor header's alternative non-API sequence (mt6739.c:483-545, used only if `CONSYS_PWR_ON_OFF_API_AVAILABLE`
  were 0; it is 1 at mt6739.h:33) uses the plain read-modify-write register TOPAXI_PROTECTEN at INFRACFG_AO+0x220, and it
  does wait for the clear ack. The shipped binary uses the SET/CLR aliases 0x2a0/0x2a4, which is what I used.
- The generic `INFRA_TOPAXI_PROTECTEN_SET/CLR` defines (0x260/0x264, infracfg.h:449-450) are the MT8173 layout and would
  be wrong for MT6739. That is why the MT6739 constants are separate.

### 1.2 Power-on order: stock against 7.3.6

genpd's `power_on` is `scpsys_power_on` (mtk-pm-domains.c:697). With no clocks, no supply, no subsys clocks, no
ext-buck and no SRAM bits, the only steps that touch the hardware are:

| Stock step (audit 4.2) | Stock address | Mainline (7.3.6 + this branch) |
| :-- | :-- | :-- |
| 13a PWR_ON := 1 | 0xc08b3be4 | `scpsys_ctl_pwrseq_on` :486 |
| 13b PWR_ON_2ND := 1 | 0xc08b3bfc | :487 |
| 13c poll 0x180 and 0x184 bit 1 set (no timeout) | 0xc08b3c14-0xc08b3c30 | :490 `readx_poll_timeout(scpsys_domain_is_on)`, both bits (:90-105), 10 µs period, 1 s timeout |
| 13d CLK_DIS := 0 | 0xc08b3c34 | :495 |
| 13e ISO := 0 | 0xc08b3c48 | :496 |
| 13f RST_B := 1 | 0xc08b3c60 | :497 |
| — | — | :732 `scpsys_bus_protect_disable(pd, BUS_PROT_IGNORE_SUBCLK)`: our entry lacks IGNORE_SUBCLK and is skipped (:293-295) |
| — | — | :750 `scpsys_sram_enable`: masks are 0, so one read of 0x32c and no write (regmap.c:3278 skips unchanged writes); the poll is satisfied at once |
| 13g INFRACFG_AO+0x2a4 := 0x6000, no ack wait | 0xc08b3c78 | :755 then `scpsys_bus_protect_clear` :232 `regmap_write(clr, 0x6000)`, :234 returns without polling (IGN) |

Same order and same writes.

### 1.3 Power-off order: stock against 7.3.6

genpd's `power_off` is `scpsys_power_off_internal` (:785).

| Stock step | Stock address | Mainline |
| :-- | :-- | :-- |
| O2a INFRACFG_AO+0x2a0 := 0x6000 | 0xc08b3b28 | :790 then `scpsys_bus_protect_set` :253 |
| O2b poll 0x228 until (v & 0x6000) == 0x6000; at most 900001 polls, then WARN and **continue** | 0xc08b3730 | :255-257 poll, 10 µs period, 1 s timeout; on timeout it **returns -ETIMEDOUT** and the power-off is abandoned (:790-792) |
| — | — | :799 `scpsys_sram_disable`: read only |
| — | — | :810 IGNORE_SUBCLK pass: skipped |
| O2c ISO := 1 | 0xc08b3b44 | `scpsys_ctl_pwrseq_off` :582 |
| CLK_DIS := 1 | 0xc08b3b5c | :588 |
| RST_B := 0 | 0xc08b3b74 | :589 |
| **PWR_ON := 0** | 0xc08b3b8c (`bic #4`) | :590 clears **PWR_ON_2ND** first |
| **PWR_ON_2ND := 0** | 0xc08b3ba4 (`bic #8`) | :591 clears **PWR_ON** second |
| O2d poll until bit 1 is clear in **both** 0x180 and 0x184 (no timeout) | 0xc08b3bbc-0xc08b3bd8 | :594 `readx_poll_timeout(..., !tmp)`; `scpsys_domain_is_on` returns `status && status2`, so the poll ends when **either** bit is clear; 1 s timeout |

### 1.4 Differences, however small

| # | Difference | Risk / note |
| :-- | :-- | :-- |
| D1 | Off: mainline clears PWR_ON_2ND before PWR_ON (:590-591); stock clears PWR_ON first. The audit's "identical" missed this. | Low. MediaTek's own alternative sequence clears both bits in one write (mt6739.c:592-595, `~(PWR_ON \| PWR_ON_S)`), and the legacy mainline `mtk-scpsys.c` uses the stock order (:388-391). It is a generic driver property; changing it would affect every SoC. Not fixed. |
| D2 | Off: the final ack poll ends when one of the two status bits is clear; stock waits for both. | Low. At worst the power-off returns while the second switch still reports on. The next power-on waits for both bits set anyway. |
| D3 | All polls have a 1 s timeout; stock spins forever (power acks) or WARNs and carries on (bus-protect set ack). In mainline a bus-protect timeout on power-off aborts with protection **set** and the domain **still on**. A power-on ack timeout leaves PWR_ON/PWR_ON_2ND set with ISO and CLK_DIS still set (no rollback). | Power-on failures reach the caller as -ETIMEDOUT. Power-off failures are **swallowed** by genpd (§5a step 6: detect them through the genpd notifier or the SPM status). |
| D4 | `regmap_set_bits`/`regmap_clear_bits` skip the write when the bit already has the target value (regmap.c:3262-3279; mmio regmaps have no `reg_update_bits`). Stock always writes back. | None expected (level control bits). |
| D5 | Barriers: stock does `dsb sy; arm_heavy_mb` after every store. Mainline uses regmap-mmio `writel` (barrier before the store); the next RMW's `readl` from the same device follows it. | None expected. Same device, same program order. |
| D6 | Extra reads of SPM+0x32c in `scpsys_sram_enable`/`_disable` with zero masks. | None. |
| D7 | Boot: with KEEP_DEFAULT_OFF the driver only reads 0x180/0x184 at probe (:992-1002), as stock touches nothing until wmt. The bind-time power-on of the first version is gone: no bindable node carries `power-domains` (§1.5, §5a). | Removed by c94341ab3. |
| D8 | Bus-protect clear ack: ignored on both sides. Set-before-ISO on power-off and CLR-after-RST_B on power-on: same on both sides. | — |

D1-D3 were reviewed by the coordinator and accepted as they are; the generic driver code stays untouched.

### 1.5 Boot behaviour and how the domain is consumed

**At probe** (`scpsys_add_one_domain`): without KEEP_DEFAULT_OFF the driver calls `power_on` unconditionally (:1004),
initialises genpd as on (`pm_genpd_init(..., false)`), and genpd then sets `stay_on` (pmdomain/core.c:2378). That would
keep CONN powered from `device_initcall` until the provider's sync_state, i.e. until both vendor modules have bound,
which may be never. During that time the CONSYS MCU would run from ROM:
- its TOPRGU reset bit 12 is 0 after reset (stock asserts it before every power-on, step 11);
- VCN18/VCN33 may be off;
- the EMI remap (INFRACFG_AO+0x380) is not programmed.

With KEEP_DEFAULT_OFF the driver only reads the status and warns "A default off power domain has been ON" if the
bootloader left CONN on (:992-1002). genpd starts in the off state (:1017-1018), so `stay_on` is false.
`genpd_power_off_unused` (late_initcall_sync, core.c:1367-1387) does nothing to an off domain (:966). Net effect: genpd
never touches CONN at boot. If the boot chain left it on, it stays on until the first consumer cycle. This is what we
want, and it matches stock.

**Why no consumer node carries `power-domains` directly** (commit c94341ab3). For a device with exactly one
`power-domains` entry, binding a platform driver powers the domain up before the driver's probe() runs:
- `platform_probe` calls `dev_pm_domain_attach(dev, PD_FLAG_ATTACH_POWER_ON | ...)` (drivers/base/platform.c:1501).
- `dev_pm_domain_attach` honours that flag only for ACPI (drivers/base/power/common.c:110).
- `genpd_dev_pm_attach` (core.c:3448-3461) always passes `power_on = true`, so `genpd_power_on` runs
  (:3411-3415).

There is no driver or bus flag to opt out. On consys that would start the CONSYS MCU before its driver can program the
EMI remap, switch on the rails and assert the MCU reset (stock order: remap once at probe, then rails, reset, MTCMOS).
On wifi the same would happen whenever the wlan module binds. Therefore, per the coordinator's decision:
- consys has no `power-domains`. Its compatible-less child `conn-power` is the only holder of the property.
- wifi has none at all; stock has none there either.

The consys driver attaches through the child with `dev_pm_domain_attach_by_id()`, which does not power the domain, and
switches CONN explicitly. The exact sequence is in §5a.

## 2. CONN MCU reset (TOPRGU bit 12)

- `mt6739_data.toprgu_sw_rst_num = MT6739_TOPRGU_SW_RST_NUM` (13; mtk_wdt.c:67, :102). `mtk_wdt_probe` registers the
  reset controller because the count is non-zero (:471-477). `toprgu_register_reset_controller` (:224-240) sets
  `nr_resets` = 13 and writes no register.
- Lookup: the reset core uses `fwnode_reset_simple_xlate` with 1 cell (drivers/reset/core.c:117-120, :146-149). That
  needs `#reset-cells = <1>` on the watchdog node (board file) and `id < 13`; id 12 qualifies.
- Write: `toprgu_reset_update` (mtk_wdt.c:165-190), under a spinlock (:173):
  - :178 `tmp = readl(base + 0x18)`;
  - :180 assert: `tmp |= BIT(12)`, or :182 deassert: `tmp &= ~BIT(12)`;
  - :183 `tmp |= 0x88000000`;
  - :184 `writel(tmp, base + 0x18)`.
- `has_swsysrst_en` is false for MT6739, so register 0xfc is not touched (:175, :186).
- Stock is identical in result. Source mt6739.c:421-434. Binary `consys_hw_reset_bit_set` @0x28b4: assert
  `orrne #0x88000000; orrne #0x1000`; deassert `biceq #0x88000000; biceq #0x1000; orreq #0x88000000`, i.e.
  `(v & ~BIT(12)) | 0x88000000`; then `str [ap_rgu+0x18]`.
- Only bit 12 is verified for MT6739. IDs 0-11 are reachable but referenced nowhere.
- The new kernel also registers the reset controller when booted with the stage-1/2 trees. That is harmless (no
  consumers, no register writes).

## 3. Regulators

- Node names `ldo-vcn18`, `ldo-vcn28`, `ldo-vcn33-bt`, `ldo-vcn33-wifi` under `pmic/regulators` match the driver's
  `of_match` strings with `regulators_node = "regulators"` (mt6357-regulator.c:360-363, :397-398). The core finds them
  by child name (of_regulator.c:486-511).
- The MFD cell `mt6357-regulator` has no compatible (mt6397-core.c:174). The driver borrows the PMIC's node
  (`device_set_of_node_from_dev`, mt6357-regulator.c:413).
- Voltage tables:
  - vcn33_bt/vcn33_wifi: table {0, 3.3, 3.4, 3.5 V} (:199-204), vsel 0x1c1c[9:8] shared by both. 3.3 V is selector 1.
  - vcn18/vcn28: fixed ops with n_voltages 1 and min_uV 1.8/2.8 V. `list_voltage(0)` returns that value
    (core.c:4819-4820).
- The constraints are satisfiable, and the vendor's `regulator_set_voltage(r, X, X)` calls (mt6739.c:760, 769, 841, 907,
  959) succeed: min == max means no `REGULATOR_CHANGE_VOLTAGE`, and `regulator_set_voltage_unlocked` returns success when
  the present voltage is inside the request (core.c:4078-4083).
- Register offsets match `registers.h`: VCN18_CON0 0x1a58, VCN33_CON0_0/1 0x1b1c/0x1b2a, VCN28_CON0 0x1b88, VCN33_ANA_CON0
  0x1c1c.
- **One possible write at registration.** `apply_uV` (of_regulator.c:111, core.c:1314-1360) moves a rail that is outside
  its constraint into range. For the fixed rails that cannot happen. For VCN33, if the bootloader left the shared
  selector at 0 (0 µV), 2 (3.4 V) or 3 (3.5 V), the core writes selector 1 (3.3 V) at boot and logs "Bringing ... into
  3300000-3300000uV". Stock would have written the same value later, at Wi-Fi power-on. The vendor tree allowed
  3.3-3.5 V; I narrowed it to 3.3 V as the brief says.
- **Rails without a node.** The driver registers all MT6357 rails (:415-428). Those without a DT node get empty
  constraints: no `valid_ops_mask`, no `apply_uV`, no always-on, so registration writes nothing. Consumers cannot
  enable, disable or set them (they are not even reachable: on DT systems `regulator_get` has no by-name fallback).
  `regulator_late_cleanup` skips them because `REGULATOR_CHANGE_STATUS` is absent (core.c:6819-6820). They stay as the
  boot chain left them, with or without `regulator_ignore_unused`.
- **`regulator_ignore_unused`** is still on the forced command line of this tree (`solis_defconfig:57`, `CMDLINE_FORCE`
  at :58), and the 7.3.6 core still honours it (core.c:6854-6871). So the late cleanup does nothing.
  - Without it: 30 s after boot (core.c:6909), any of the **four listed rails** that is on with use count 0 would be
    switched off. They get `REGULATOR_CHANGE_STATUS` because they are not always-on (of_regulator.c:133-134).
  - For CONSYS that is harmless (it is off then).
  - The risk is a rail that powers something on this board that the tree does not describe. VCN28 is the candidate:
    TCXO or GPS LNA on other designs. On this co-clock board stock leaves it at use count 0.
  - The eMMC rails are not MT6357 nodes here (stage 1 keeps its fixed dummies), so they cannot be affected.
- `MTK_REGULATOR_COUPLER` (already on in the baseline) returns at once on non-MT8183/86/88/92 machines
  (mtk-regulator-coupler.c:148-152).

## 4. Reserved memory: 2 MiB no-map at 0x77800000

The node is in the base board tree (`mt6739-skyroam-solis-lite.dts`, the last child of `reserved-memory`, patch 0184),
so the stage 1, stage 2 and Wi-Fi DTBs all reserve the window; the trial-3 boot cited below ran a tree without it.

**Inside declared RAM.**
- LK rewrites `/memory` to 0x40000000 + 0x40000000 (live FDT :221-227; PORT_NOTES §3.2/§3.5). The base DTS
  placeholder `memory@40000000` is matched by libfdt's "/memory" lookup.
- The mainline trial-3 boot (stage 1, recovery, `kernel7/logs_trial3/dmesg_0.txt:24-37`) shows the early memory map with
  `[mem 0x44640000-0x77aaffff]` as one RAM range. 0x77800000-0x779fffff lies inside it.
- It is in HighMem (lowmem ends at 0x70000000, dmesg :25-26), which no-map handles fine.

**No overlap.** Every reservation, normal and recovery boot:

| Region | Range | Source |
| :-- | :-- | :-- |
| vendor ram_console / pstore / ramoops / minirdump (our DTS) | 0x44400000-0x444fffff | board DTS :71-99 |
| ATF | 0x44600000-0x4463ffff | LK, live FDT and trial 3 |
| FDT / initramfs / LK while running | 0x44000000-0x4407ffff / 0x45000000-0x45ffffff / 0x46000000-0x463fffff | PORT_NOTES §3.5 |
| modem (normal boot only) | 0x62000000-0x71ffffff, 0x72000000-0x720fffff, 0x76000000-0x76bfffff | live FDT mblock-8/7/9 |
| **CONSYS (new)** | **0x77800000-0x779fffff** | this branch |
| DRAMC dummy read (LK, *dynamic*, 4 KiB) | 0x77aaf000 in trial 3 | LK string 5599; trial-3 dmesg :7 |
| MCUPM, SPM, framebuffer | 0x77ab0000-0x77ffffff | LK |
| ATF log, LK log store | 0x7fe00000-0x7fe3ffff, 0x7ff80000-0x7fffffff | LK |

- Neighbours: below, free from 0x76c00000 (stock "kernel: 0x76c00000-0x777fffff" chunk); above, free 0x77a00000-0x77aaefff.
- The fdt header has no `/memreserve/` entries (none in the live FDT).
- LK inserts its children *before* ours, as the trial-3 order shows (libfdt adds subnodes first). Its static blocks are
  therefore reserved first. If one of them ever overlapped, *our* node would fail:
  - `early_init_dt_reserve_memory` returns -EBUSY for no-map over reserved memory (of_reserved_mem.c:121-137);
  - the kernel logs "failed to reserve memory for node 'consys@77800000'" (:175-177);
  - `__rmem_check_for_overlap` prints "OVERLAP DETECTED!" (:227-247);
  - the region is still registered for `of_reserved_mem_lookup` (:300-312). The first-boot checklist looks for this.
- Dynamic regions (LK's dram_r0/r1 dummy reads) are allocated only after all static ones are reserved
  (fdt_scan_reserved_mem). They cannot land on ours.

**What if a dynamic consys node is injected as well?** Neither LK nor the overlay does that today.
- LK's DT writers only create `mblock-%d-%s` and `reserve-memory-dram_r0/r1_dummy_read` (lk_strings 5085-5093, 5599-5600).
- The overlay has no reserved-memory fragment, and the merge confirms nothing is added there (§6).
- The stock dynamic `consys-reserve-memory` node lives in the vendor kernel's own appended DTB
  (`stock_boot_appended.dts:231`), which we do not ship.

If it ever appeared:
- No name collision: "consys-reserve-memory" is not "consys@77800000". An injection under our exact name would fail
  in libfdt with `FDT_ERR_EXISTS`.
- Mainline has no `RESERVEDMEM_OF_DECLARE` for "mediatek,consys-reserve-memory". Both nodes would just reserve.
- The dynamic one would be allocated top-down in 0x40000000-0x77ffffff around the static regions, likely
  0x77600000-0x777fffff: 2 MiB wasted, no overlap.
- The vendor port must find its region through `memory-region` (phandle), not by compatible, or it could pick the
  wrong one. `of_reserved_mem_lookup` matches by node name (of_reserved_mem.c:852-866), so there is no ambiguity through
  the phandle.

**Kernel side.**
- `early_init_fdt_scan_reserved_mem` (arch/arm/mm/init.c:193) runs `__reserved_mem_reserve_reg` (of_reserved_mem.c:143-180)
  and then `memblock_mark_nomap`.
- `fdt_init_reserved_mem_node` (:635-677) finds no init function (-ENODEV is accepted), registers the region and prints
  "OF: reserved mem: 0x77800000..0x779fffff (2048 KiB) nomap non-reusable consys@77800000".
- No platform device is created (not in `reserved_mem_matches`, drivers/of/platform.c:490-499).
- `memory-region` is not a fw_devlink supplier binding in 7.3.6 (drivers/of/property.c supplier list), so it cannot
  hold up the consumer's probe.
- No-map is what lets the vendor `ioremap(base+0x80000, 0x55c00)` work: arch/arm/mm/ioremap.c:285 refuses mapped RAM.

## 5. Device-tree contract as implemented (final `mt6739-skyroam-solis-lite-wifi.dtb`)

Verified on the decompiled DTB. All phandles resolve (`tmp/soc/wifi-resolve.txt`, "unresolved: 0").

```
/reserved-memory/consys@77800000      (label consys_mem)
    compatible = "mediatek,consys-reserve-memory"; reg = <0 0x77800000 0 0x200000>; no-map;

/soc/watchdog@10007000                (label watchdog)
    compatible = "mediatek,mt6739-wdt", "mediatek,mt6589-wdt"; reg = <0 0x10007000 0 0x1000>; #reset-cells = <1>;   /* reg size 0x1000 since Rev 7 */

/soc/syscon@10006000                  (label scpsys)
    compatible = "mediatek,mt6739-scpsys", "syscon", "simple-mfd"; reg = <0 0x10006000 0 0x1000>;
    power-controller                  (label spm)
        compatible = "mediatek,mt6739-power-controller"; #address-cells = <1>; #size-cells = <0>;
        #power-domain-cells = <1>; access-controllers = <&infracfg>;
        power-domain@0 { reg = <MT6739_POWER_DOMAIN_CONN /* 0 */>; #power-domain-cells = <0>; };

/soc/pwrap@1000d000/pmic              (label pmic; compatible "mediatek,mt6357", from stage 2)
    regulators
        ldo-vcn18      (mt6357_vcn18)      regulator-name "vcn18";      1800000..1800000 uV; enable-ramp-delay 264
        ldo-vcn28      (mt6357_vcn28)      regulator-name "vcn28";      2800000..2800000 uV; enable-ramp-delay 264
        ldo-vcn33-bt   (mt6357_vcn33_bt)   regulator-name "vcn33_bt";   3300000..3300000 uV; enable-ramp-delay 264
        ldo-vcn33-wifi (mt6357_vcn33_wifi) regulator-name "vcn33_wifi"; 3300000..3300000 uV; enable-ramp-delay 264

/soc/consys@18070000                  (label soc_consys)
    compatible = "mediatek,mt6739-consys";
    reg = <0 0x18070000 0 0x200>,    /* 0 CONSYS MCU cfg: +0x8 chip id, +0x110 ACR, +0x160 CPUPCR */
          <0 0x10007000 0 0x100>,    /* 1 TOPRGU (overlaps watchdog) */
          <0 0x10000000 0 0x2000>,   /* 2 TOPCKGEN..INFRACFG_AO (+0x1380 remap, +0x1f00 OSC_EN) */
          <0 0x10006000 0 0x1000>;   /* 3 SPM (debug reads) */
    interrupts = <GIC_SPI 233 IRQ_TYPE_LEVEL_LOW>,     /* 0 BGF / "BTIF_WAKEUP_IRQ", cells 0 0xe9 8 */
                 <GIC_SPI 235 IRQ_TYPE_EDGE_FALLING>;  /* 1 unused by stock, cells 0 0xeb 2 */
    /* NO power-domains here, on purpose (§1.5) */
    resets = <&watchdog MT6739_TOPRGU_CONN_MCU_SW_RST /* 12 */>; reset-names = "conn";
    memory-region = <&consys_mem>;
    mediatek,infracfg = <&infracfg>;   /* /soc/clock-controller@10001000, syscon */
    mediatek,pmic = <&pmic>;           /* /soc/pwrap@1000d000/pmic */
    vcn18-supply = <&mt6357_vcn18>; vcn28-supply = <&mt6357_vcn28>;
    vcn33_bt-supply = <&mt6357_vcn33_bt>; vcn33_wifi-supply = <&mt6357_vcn33_wifi>;

    conn-power                        (child, no compatible, no status, no reg; never bound by any driver)
        power-domains = <&spm MT6739_POWER_DOMAIN_CONN>;   /* the only reference to CONN in the tree */

/soc/wifi@180f0000                    (label wifi)
    compatible = "mediatek,wifi"; reg = <0 0x180f0000 0 0x5c>;
    interrupts = <GIC_SPI 234 IRQ_TYPE_LEVEL_LOW>;     /* cells 0 0xea 8 */
    clocks = <&infracfg CLK_INFRA_AP_DMA /* 40 */>; clock-names = "wifi-dma";
    /* NO power-domains: the HIF sits in CONN, but CONN is switched by the consys driver only (as on stock) */

/soc/btif@1100c000                    (label btif)
    compatible = "mediatek,btif";
    reg = <0 0x1100c000 0 0x1000>, <0 0x11000600 0 0x80>, <0 0x11000680 0 0x80>;
    interrupts = <GIC_SPI 112 IRQ_TYPE_LEVEL_LOW>, <GIC_SPI 108 IRQ_TYPE_LEVEL_LOW>, <GIC_SPI 109 IRQ_TYPE_LEVEL_LOW>;
    clocks = <&infracfg CLK_INFRA_BTIF /* 26 */>, <&infracfg CLK_INFRA_AP_DMA /* 40 */>; clock-names = "btifc", "apdmac";
```

All of these are `status = "disabled"` in mt6739.dtsi (the SPM syscon parent is the disabled node) and `okay` in the
wifi board. Binding headers: `<dt-bindings/power/mediatek,mt6739-power.h>` (`MT6739_POWER_DOMAIN_CONN` 0) and
`<dt-bindings/reset/mediatek,mt6739-resets.h>` (`MT6739_TOPRGU_CONN_MCU_SW_RST` 12).

### Notes for the porting workers

- **Cell layout matches stock, no mismatch.** The `soc` node has `#address-cells = #size-cells = 2`, like the stock root.
  The interrupt parent is `sysirq` with `#interrupt-cells = 3`.
  - BTIF: `reg` u32 indices 1/5/9 = 0x1100c000/0x11000600/0x11000680; `interrupts` is 9 cells with flags at 2/5/8 = 8
    (btif_plat.c:224-231, btif_dma_plat.c:176-210).
  - consys and wifi read 3 interrupt cells, flag at [2] (mt6739.c:1047-1059, ahb.c:555).
  - Passing the raw cell (8 = IRQF_TRIGGER_LOW) to `request_irq` is consistent with the DT trigger. Mainline's sysirq
    inverts the polarity for the GIC, as on stock.
  - The stock nodes' own `#address-cells/#size-cells` (inside consys/btif) are not needed and not present.
- **Do not `request_mem_region` consys reg[1]/reg[2].** reg[1] overlaps the region `mtk_wdt` claims with
  `devm_platform_ioremap_resource`; reg[2] overlaps topckgen/infracfg. Use `of_iomap`/`devm_ioremap`. Better:
  - MCU reset: `devm_reset_control_get_exclusive(dev, "conn")`;
  - EMI remap: `syscon_regmap_lookup_by_phandle(np, "mediatek,infracfg")`, then
    `regmap_update_bits(map, 0x380, 0x3fff, (base >> 21) | BIT(13))` (offset relative to INFRACFG_AO 0x10001000;
    0x23bc for this base; the debug OSC_EN is at INFRACFG_AO+0xf00, also inside the syscon).
- **Memory:**
  - `rmem = of_reserved_mem_lookup(of_parse_phandle(np, "memory-region", 0))`, or
    `of_reserved_mem_region_to_resource(np, 0, &res)` (exported, of_reserved_mem.c:903);
  - then `gConEmiPhyBase = 0x77800000`, `gConEmiSize = 0x200000`. `ioremap` of the no-map region works.
- **PMIC op-mode bits:** `pdev = of_find_device_by_node(of_parse_phandle(np, "mediatek,pmic", 0))`, then
  `regmap = dev_get_regmap(pdev->dev.parent, NULL)`. That is the pwrap regmap, as mt6397-core.c:369 does. 16-bit PMIC
  registers (0x1a5a, 0x1b1e, 0x1b24, 0x1b8a, 0x1b90).
- **Supplies:** `regulator_get(dev, "vcn18")` etc. returns `ERR_PTR` on failure, never NULL; the vendor code checks for
  NULL (mt6739.c:370-381). All four rails exist only in this board tree.
- **Power:** only through the `conn-power` child, exactly as in §5a. The provider is built in and present before any
  module loads. The wlan driver has no power-domain handling at all; it must not touch the HIF unless WMT has CONN on.
- No `ap_dma@11000000` node is provided: no vendor module reads it (audit §1.2/§8).
- fw_devlink suppliers:
  - consys: watchdog (resets), PMIC MFD device (`-supply`, nearest compatible ancestor), sysirq; plus a
    SYNC_STATE_ONLY proxy link to the power controller through `conn-power`, which does not order probes (§5a);
  - wifi and btif: infracfg (clocks), sysirq.
  All are built in, so nothing defers module probes. `mediatek,infracfg`, `mediatek,pmic` and `memory-region` are not
  fw_devlink properties.

## 5a. Consumer recipe for CONN (wmt consys driver), validated against 7.3.6

Names below:
- `pdev`: the consys platform device the wmt driver binds to. It has no PM domain.
- `cpdev`: a platform device the driver creates for `consys/conn-power`. Nothing ever binds it.
- `pd`: the genpd virtual device returned by the attach.

File:line references are to 7.3.6 as in `wt-soc`.

### Probe
1. Obtain the resources as now: `of_iomap`/syscon/reset control/regulators/memory-region, see the §5 notes. Programme
   the EMI remap (stock P5).
   - CONN is unpowered and untouched at this point: KEEP_DEFAULT_OFF at boot, and no bindable node carries
     `power-domains`.
   - `pdev`'s own attach in `platform_probe` (platform.c:1501) finds no `power-domains` on consys, so it does nothing
     (`genpd_dev_pm_attach` requires exactly one entry, core.c:3457-3459).
2. `np = of_get_child_by_name(pdev->dev.of_node, "conn-power");` If NULL, return -ENODEV.
3. Create the child device:
   - `cpdev = of_platform_device_create(np, NULL, &pdev->dev);` (drivers/of/platform.c:197-203).
   - If NULL, return -ENODEV. That also happens if `OF_POPULATED` is still set from an earlier probe that did not
     destroy the device (:161-162).
   - Then `of_node_put(np)`: the device holds its own reference (`platform_device_set_of_node` takes it at
     of/platform.c:129 / base/platform.c:714-745 and drops it on release (base/platform.c:608)).
   - Side effects, all inert: the device is named `18070000.consys:conn-power`; no driver matches (no compatible).
   - fw_devlink adds a link `cpdev` -> power controller. Its flags are `DL_FLAG_PM_RUNTIME | AUTOPROBE_CONSUMER`,
     because the default in 7.3.6 is `fw_devlink=rpm` (base/core.c:1720-1727). The link is inert: `cpdev` never has
     runtime PM enabled, and the power controller device's own runtime PM does not drive CONN.
4. Attach:
   - `pd = dev_pm_domain_attach_by_id(&cpdev->dev, 0);` (common.c:147-153, which leads to core.c:3481-3527).
   - Preconditions, all met:
     - `cpdev->pm_domain == NULL` (common.c:150-151). It was never bound, so `platform_probe` never attached it.
     - `of_node` is set (:3488-3489).
     - The index is checked against the child's **own** `power-domains` count (1) (:3492-3495).
     - `genpd_bus_registered` is set at `core_initcall` (:3497, :3761-3772).
     - `device_register(virt_dev)` (:3510) succeeds unless a virtual device of the same name
       (`genpd:0:18070000.consys:conn-power`) still exists, i.e. only one attach at a time.
     - `__genpd_dev_pm_attach(..., power_on = false)` (:3517): provider lookup, then `genpd_add_device`, which never
       powers on (:1925-1966; mtk-pm-domains has no `attach_dev`). The OPP helpers are no-ops here: no required-opps,
       `CONFIG_PM_OPP` not enabled (:3316-3359).
   - Errors:
     - `IS_ERR(pd)`: `return dev_err_probe(dev, PTR_ERR(pd), ...)`. A missing provider gives -EPROBE_DEFER, or
       -ETIMEDOUT after the deferred-probe timeout (core.c:3376-3383, dd.c:286-299). Other errors come from
       allocation or `device_register`.
     - **`pd == NULL` means "no PM domain"** (:3494-3495, e.g. the property was lost). Treat it as -ENODEV, never as
       success, or the driver would run without power control.
   - On success:
     - CONN is **not** powered.
     - `pd` has runtime PM enabled (:3523) and is RPM_SUSPENDED.
     - genpd queued a power-off check (:3524). That check returns at once because the domain is off (core.c:966-968).
       Nothing logs.
5. Optional, recommended because of power-off step 2: `dev_pm_genpd_add_notifier(pd, &nb)` (core.c:2065-2096). Only one per
   device.
6. Do **not**:
   - enable autosuspend (`pm_runtime_use_autosuspend`) or `pm_runtime_irq_safe` on `pd`;
   - add PM QoS constraints to `pd`;
   - parent devices to `pd` or add `DL_FLAG_PM_RUNTIME` links to it;
   - attach a second time;
   - use `dev_pm_domain_attach()` or `of_genpd_add_device()` on `pdev`.
   Each of these either stops or delays the power-off, or brings back implicit power-ons; see "skip conditions" below.
7. On any later probe failure, undo steps 3-5 as in "Teardown".

### Power-on (where the vendor code calls `clk_prepare_enable(clk_scp_conn_main)`, mt6739.c:475)
- Earlier vendor steps unchanged, in order: VCN18 (+SW_OP_EN), VCN33_BT, op-mode bits, `udelay(150)`, clock buffer
  (no-op), VCN28 HW mode/efuse rail, **`reset_control_assert(conn)`** (step 11).
- `ret = pm_runtime_resume_and_get(pd);` (pm_runtime.h:537-540, which calls 516-527):
  - It is synchronous: `rpm_resume`, then `genpd_runtime_resume` (core.c:1285), `genpd_power_on` (:1310) and
    `_genpd_power_on`, then `scpsys_power_on` (mtk-pm-domains.c:697) in the caller's context.
  - Its error comes back unchanged: core.c:1314; `rpm_callback` only rewrites -EACCES (runtime.c:444-475).
  - A power or acknowledge timeout is **-ETIMEDOUT after 1 s** (mtk-pm-domains.c:38, :490).
  - On error the usage count is dropped (pm_runtime.h:522) and the status goes back to RPM_SUSPENDED
    (runtime.c:943-945). No sticky `runtime_error` is set (only `rpm_suspend` sets it, runtime.c:756), so a retry runs
    the whole sequence again.
- On error:
  - Do not continue to the chip-ID poll; undo the reset and rails as the vendor error path does, and return the error.
  - The hardware may be half on (D3): PWR_ON/PWR_ON_2ND set, ISO/CLK_DIS/bus protection still set. genpd still
    considers the domain off, so there is no genpd call that would run the off sequence.
- Then stock: `udelay(10)`, chip-ID poll (fail with an error after 10 tries), ACR, `reset_control_deassert`,
  `msleep(20)`, IRQ.
- Exactly one get per power-on. A nested get on an active `pd` returns 0 without any sequence (runtime.c:824-826).

### Power-off (where the vendor code calls `clk_disable_unprepare(clk_scp_conn_main)`, mt6739.c:558)
1. `pm_runtime_put_sync(pd);` (pm_runtime.h:677-680):
   - The usage count drops to 0 and `rpm_idle` runs synchronously.
   - genpd has no `runtime_idle` (core.c:2420-2421), so `rpm_suspend(RPM_AUTO)` runs at once (runtime.c:529, :563).
   - There is no autosuspend delay: `use_autosuspend` is false, so the expiration is 0 (runtime.c:182-183).
   - Then `genpd_runtime_suspend` (core.c:1209), `genpd_power_off(genpd, one_dev_on = true)` (:1270) and
     `scpsys_power_off_internal` (mtk-pm-domains.c:785), all in the caller's context.
2. **The return value does not tell whether CONN went off.**
   - `genpd_power_off` is void. If the power-off callback fails (bus-protect or power-ack timeout, 1 s each, D3), it
     counts a rejection, keeps the domain ON (core.c:1013-1014), and `genpd_runtime_suspend` still returns 0.
   - Worse, the next `pm_runtime_resume_and_get` returns 0 **without** running the power-on sequence, because the
     status is still ON (core.c:1043-1044). WMT's whole-chip reset would then get no power cycle at all.
   - So after the put, confirm the domain is off, either way:
     - the notifier from step 5 reported `GENPD_NOTIFY_OFF` (core.c:919) and not `GENPD_NOTIFY_ON` after
       `PRE_OFF` (rejected: core.c:922-923);
     - SPM+0x180 and SPM+0x184 bit 1 are clear (consys reg[3]).
   - If not, report the reset as failed instead of proceeding as if CONN had been cycled.
3. Then the rails off (stock O4).

**Skip and deferral conditions for the power-off, complete for this setup.** With balanced get/put and step 6 obeyed,
none applies except the callback failure above.
- **genpd side**, `genpd_power_off` (core.c:951-1027):
  - domain already off;
  - system-sleep `prepared_count` (`CONFIG_SUSPEND` and `CONFIG_HIBERNATION` are off);
  - `GENPD_FLAG_ALWAYS_ON` / `RPM_ALWAYS_ON` (not set);
  - `stay_on` (false from init with KEEP_DEFAULT_OFF, core.c:2378; sync_state only ever clears it);
  - subdomains (none);
  - another attached device not runtime-suspended (only `pd` is attached), or a per-device `rpm_always_on`
    (not used);
  - a governor veto (none: `pm_genpd_init(..., NULL, true)`, mtk-pm-domains.c:1018);
  - the power-off callback failing.
- **Runtime-PM side** (`rpm_check_suspend_allowed`, runtime.c:271-295):
  - usage count above 0;
  - runtime PM disabled on `pd`;
  - `runtime_error` set (impossible here: `genpd_runtime_suspend` cannot fail without a governor);
  - children of `pd`;
  - PM QoS resume latency 0 (-EPERM);
  - an autosuspend timer;
  - `irq_safe` on `pd`: genpd then never powers the domain off (core.c:1266).
- **Provider probe window or sync_state:** not a factor. The provider probed at `device_initcall`, long before the
  module, and `stay_on` is already false.
- **No asynchronous power-off of CONN** happens apart from the harmless power-off checks queued at attach and detach.

### Teardown (remove, and probe-error unwind after step 4)
1. If CONN is on, run the normal power-off first (put, confirm, rails off).
   - Do not rely on detach for this. Detach removes `pd` and only **queues** a power-off (core.c:3298), which runs
     later on `pm_wq`, after the driver may already have cut the rails. That is the reverse of the stock order.
2. `dev_pm_domain_detach(pd, true);` (common.c:360-365, then core.c:3256-3303):
   - It disables runtime PM on `pd` (:3274), removes `pd` from the genpd (:3283), queues a power-off check (:3298),
     then unregisters and frees `pd` (:3302).
   - The `power_off` argument is unused by genpd ("Currently not used"). Never touch `pd` afterwards.
3. `of_platform_device_destroy(&cpdev->dev, NULL);` (drivers/of/platform.c:613-635).
   - It clears `OF_POPULATED` and unregisters `cpdev`. This is required so the next probe can create it again.
   - A plain `platform_device_unregister()` leaves the flag set, and the next `of_platform_device_create()` then
     returns NULL.
   - `base_dev` (`cpdev`) is not retained by genpd: it is used only for the CPU and OPP lookups at attach. The order
     detach-then-destroy is still the clean one.
4. devm: `devm_add_action_or_reset(&pdev->dev, ...)` for "destroy `cpdev`", then for "detach `pd`", works (devres
   releases in reverse order). There is no devm variant of `attach_by_id` in 7.3.6.

**Unbind while CONN is on** (a driver bug):
- After step 2 genpd has no devices left, and the queued work powers CONN off asynchronously in the mainline off
  order. The MCU reset and rails stay as the driver left them.
- The driver core's own runtime-PM calls around unbind (`pm_runtime_get_sync`/`put_sync` on `pdev`, dd.c:1332/:1355)
  never reach CONN, because `pdev` has no PM domain. That is the main reason not to attach the genpd to `pdev` itself.

### fw_devlink
- When consys is added, the child's `power-domains` produces only a **SYNC_STATE_ONLY proxy link** consys -> power
  controller (non-own link, base/core.c:2218-2221; recursion over child fwnodes :2358-2384).
  - It gives **no probe ordering**. That is irrelevant here: the provider is built in and the consumer is a module.
    If it were missing, step 4 would return -EPROBE_DEFER.
  - It has **no runtime-PM coupling**: SYNC_STATE_ONLY links cannot carry PM_RUNTIME. Nothing on that link can
    resume consys or power CONN.
- `pd` has only `of_node`, no `fwnode`, so `device_add` creates no fw_devlink links for it (base/core.c:3758).
- `cpdev`'s own link is covered in step 3.
- Side effect: once `cpdev` exists, the provider's sync_state never runs, because `cpdev` never binds. That is
  harmless, since for this domain sync_state could only attempt a power-off of an already-off or in-use domain.
- In the stage-1/2 trees consys is disabled, so neither it nor its child is parsed (fw_devlink recurses over available
  nodes only).

### Simpler alternatives in 7.3.6: none found
- No flag exists:
  - `platform_probe` attaches unconditionally (platform.c:1501);
  - `PD_FLAG_ATTACH_POWER_ON` is read only for ACPI (common.c:110);
  - `genpd_dev_pm_attach` hard-codes power-on (core.c:3461).
- `dev_pm_domain_attach_list()` (common.c:196-296) is the same mechanism (`attach_by_id`/`by_name` per entry, :244).
  It refuses a device that already has a PM domain (:207), so it would need the same child device. It also adds a
  STATELESS|PM_RUNTIME link from that device to `pd` unless `PD_FLAG_NO_DEV_LINK` (:204). No gain.
- `of_genpd_add_device(&args, &pdev->dev)` (core.c:3102-3125, exported) attaches consys itself without power-on.
  Rejected:
  - the driver core's runtime-PM calls on `pdev` (`pm_request_idle` after probe, dd.c:870; `pm_runtime_get_sync` at
    unbind, dd.c:1332) would then act on CONN;
  - genpd's detach callback is not set up on that path.
- Two identical entries in consys' own `power-domains` would make the bus skip the attach (core.c:3457-3459) and allow
  `attach_by_id` on `pdev` without a child device. Rejected as a DT hack that misdescribes the hardware.

## 6. Overlay merge (as kernel7/build.sh does it)

`fdtoverlay -i mt6739-skyroam-solis-lite-wifi.dtb -o tmp/soc/wifi-merged.dtb kernel7/phase1/stock_odmdtbo_0.dtbo`:
- **rc 0, the overlay applies.** Merged tree 56931 bytes (LK limit 524288). Root keeps `#address-cells/#size-cells = 2`;
  `/chosen`, `/memory@40000000` and `/reserved-memory` exist.
- Phandle-aware comparison of the merged tree against the input, ignoring `/vendor-overlay-sink` and `/__symbols__`:
  **0 differences**.
  - `/__symbols__` grew from 37 to 142 entries. All 105 new ones point into `/vendor-overlay-sink/`; none of the 37
    existing ones changed.
  - `/reserved-memory`, consys, wifi, btif, power-controller, `pmic/regulators` and the watchdog are
    **byte-identical** before and after.
- The overlay's `consys` fragment (fragment@11, consys pinctrl states) lands in `/vendor-overlay-sink/consys`, not in
  our node: our node's label is `soc_consys` and our tree is built without `-@`.

Caveat as in PORT_NOTES §4.3: LK uses libufdt, not libfdt's overlay code.

## 7. Probe walk-through (why each piece binds)

**Power controller.**
- `syscon@10006000` is `simple-mfd`, which is in `of_default_bus_match_table` (drivers/of/platform.c:478). Its child
  `power-controller` becomes a platform device whose parent is the syscon device.
- The compatible matches `scpsys_of_match` (mtk-pm-domains.c:1290); the driver is a `builtin_platform_driver` (:1466).
- `scpsys_probe` (:1360):
  - `syscon_node_to_regmap(parent->of_node)` (:1408) creates the SPM regmap; the node has "syscon"; `MFD_SYSCON=y`.
  - `access-controllers` is present (:1414), so `scpsys_get_bus_protection` (:1240) runs: its count of 1 matches
    `num_bus_prot_blocks` (:1246), and `device_node_to_regmap(infracfg)` (:1273) returns the regmap the infracfg clock
    gates already use (clk-gate.c:267).
  - The child `power-domain@0` has `reg = <0>`, below `num_domains` (1), with non-zero `sta_mask`.
  - With KEEP_DEFAULT_OFF the domain is read, not powered (:992-1002), and genpd is initialised off (:1018).
  - `of_genpd_add_provider_onecell` (:1444).
- fw_devlink makes it wait for infracfg (`access-controllers` is a supplier binding with 0 cells,
  drivers/of/property.c:1297-1311). That is the built-in clk-mt6739 driver.
- What happens to CONN at boot: nothing; see §1.5. If it was on, a warning is printed and it stays on.
- Not touched at all: every other SPM register; only 0x180/0x184 are read at probe.
- Consumers: none at boot. No bound node carries `power-domains`; `consys/conn-power` is never populated, because
  consys is not a bus. The only consumer is the genpd virtual device the wmt driver creates (§5a).

**Reset controller.** `mtk_wdt` matches "mediatek,mt6739-wdt" (`mt6739_data`) and registers the watchdog. Because
`toprgu_sw_rst_num` = 13 it then registers the reset controller (mtk_wdt.c:471-477), with `#reset-cells = <1>` from the
board file. `reset_control_get(dev, "conn")` on consys resolves `reset-names` index 0 to `<&watchdog 12>`, which
`fwnode_reset_simple_xlate` accepts (reset/core.c:117-120).

**Regulators.**
- pwrap probes and populates its child (mtk-pmic-wrap.c:2618).
- The mt6397 MFD probes `mediatek,mt6357`, takes the pwrap regmap (mt6397-core.c:369) and adds the cells, among them
  `mt6357-regulator` (:174).
- `mt6357_regulator_probe` (mt6357-regulator.c:406) borrows the PMIC node and registers every rail.
- The four rails find `regulators/ldo-*` (of_regulator.c:486-511) and get their constraints.
- `CONFIG_REGULATOR_MT6357=y` (fragment).

**Reserved memory.** §4, "Kernel side". It needs no driver.

## 8. Assumptions inherited from the stock boot chain (decision 2: not written by this branch)

| Item | Assumption | Evidence that stock never writes it | If wrong on mainline | Verify (audit §12) |
| :-- | :-- | :-- | :-- | :-- |
| SPM POWERON_CONFIG_EN, SPM+0x000 = 0x0b160001 (bit 0 = SPM register write enable; key 0x0b16) | set by preloader/ATF/LK and never cleared | no literal 0x0b16000x or `movt #0xb16` in stock_Image; the vendor write is commented out (mt6739.c:453-454) | SPM writes ignored: the CONN power-on ack poll times out after 1 s and `pm_runtime_resume_and_get` returns -ETIMEDOUT at the first Wi-Fi power-on (§5a). scpsys itself prints nothing. | stock #1; mainline: read SPM+0x0 through the SPM syscon regmap in debugfs |
| 26 MHz XO_WCN (PMIC DCXO XO_EXTBUF2 mode 3, `RG_SRCLKEN_IN3_EN` = 1) | preloader enables it permanently; stock `clk_buf_ctrl(CONN)` only records the request | audit §4.3 (`clk_buf_ctrl` @0xc04d7b70, `clk_buf_init_pmic_swctrl` @0xc04d91c0); mainline has no clock-buffer driver | CONSYS has no clock: the chip-ID poll (0x699) fails | stock #8 (PMIC 0x788 [5:3], 0x44a bit 0); mainline: the same PMIC registers through the pwrap regmap |
| EMI MPU (state at entry; with patches 0184-0195 the shim programs regions 21-23 itself when `emi_mpu` is 1 or 2, off by default, WIFI_PORT_NOTES §3.8) | no region covers 0x77800000 before the kernel; access outside regions is unrestricted | LK programs regions 7..20 from the modem loader only, all outside the window; ATF programs nothing at boot (audit §3) | a region over the window: CONSYS EMI accesses blocked, and the shim refuses to program (wmt probe fails in `emi_mpu` 1 and 2) | mainline: `emi_mpu_state` (WIFI_PORT_NOTES §10.3); stock #9 |
| RF pinmux GPIO142-153 mode 1, SRCLKENA GPIO56/57/136 mode 1 | bootloader muxes them; stage-2 pinctrl does not change modes | live gpio_state.txt; stock never claims them | no RF link to the MT6625LN | stock #12; mainline: `/sys/kernel/debug/pinctrl/*/pinmux-pins` and the mode registers |
| INFRACFG_AO+0x380 (EMI remap) | 0 at kernel entry on a cold boot; the vendor driver programs it in probe | — | none: the driver programs it before the first power-on, and CONN is never powered before that (§5a) | stock #3; mainline: infracfg syscon regmap |

## 9. Overlaps with the base series (rebase)

Current base: **Rev 7** (16 patches, tag `solis-base-r7`, §13). The rebase onto it needed no conflict resolution. The
overlaps below are where a future base revision is most likely to conflict.

- **`drivers/watchdog/mtk_wdt.c`**:
  - 0010 created `mt6739_data`, the `restart_priority` member and the "register the reset controller only if
    `toprgu_sw_rst_num`" condition (now :533).
  - 0011 added the diagnostics fields and defines (`WDT_STA`, `WDT_COUNTER`) and the probe/ping logging.
  - Ours adds one line inside `mt6739_data` (`.toprgu_sw_rst_num = MT6739_TOPRGU_SW_RST_NUM,`) and one `#define`
    above `MT7988_TOPRGU_SW_RST_NUM`.
  - Git merged ours with 0011 automatically.
  - Semantically ours relies on 0010's condition. With unpatched 7.3.6 the controller is registered whenever there is
    match data.
- **`arch/arm/boot/dts/mediatek/mt6739.dtsi`** (0008): one new `#include` and three insertion points:
  - after `pinctrl@10005000`;
  - after `i2c@11009000`;
  - at the end of `soc`, after `t-phy@11cc0000`.
  Rev 7's only change there (watchdog `reg` 0x1000) is outside our hunks.
- **`arch/arm/boot/dts/mediatek/Makefile`** (0008): one line after the stage-2 DTB.
- **Board files** (0008, 0015) are not modified. The wifi board depends on:
  - the file name `mt6739-skyroam-solis-lite-stage2.dts`;
  - the labels `watchdog` and `pwrap`;
  - the stage-2 child node name `pmic` (extended as `&pwrap { pmic: pmic { regulators {...} } }`);
  - the stage-2 PMIC node having no `regulators` child and no `pmic` label (true in Rev 7).
- **`solis_defconfig`** (0009, 0016) is not touched.
  - `solis_wifi.config` (and `wifi-soc.fragment`) set `MTK_SCPSYS_PM_DOMAINS` and `REGULATOR_MT6357`, which
    `solis_defconfig` lists as "is not set". The fragment wins as long as it is merged after the defconfig.
  - `solis_wifi.config` also overrides `CONFIG_LOCALVERSION` ("-solis" -> "-solis-wifi7").
- If the base series later moves `#reset-cells` into the .dtsi, drop it from the wifi board (dtc would not complain
  about the duplicate, but it is redundant).
- The stage-1/2 DTBs gain disabled nodes and the CONSYS reservation (§4), and their phandles from 0x0a up shift by one (§11). The overlay is
  unaffected, since libufdt resolves labels to paths.

## 10. First hardware boot: checks in order (read-only first)

Prerequisite: stage 2 has booted (pwrap, PMIC, eMMC). It did, live, as Rev 7 in Trial #4 (§13.5). The wifi tree
includes that exact Stage 2 unchanged (§13.4).

**A. Boot the wifi DTB with no vendor modules loaded. Read only:**
1. dmesg:
   - `OF: reserved mem: 0x77800000..0x779fffff (2048 KiB) nomap non-reusable consys@77800000`;
   - **no** "failed to reserve memory for node 'consys@77800000'" and **no** "OVERLAP DETECTED";
   - `/proc/iomem`: a hole at 0x77800000-0x779fffff.
   - Record which LK mblocks are present (normal vs recovery boot).
2. dmesg must **not** contain "power-domain@0: A default off power domain has been ON". If it does, the boot chain left
   CONN powered; record SPM 0x32c/0x180/0x184.
   - `/sys/kernel/debug/pm_genpd/pm_genpd_summary`: `conn` is off.
   - `genpd: Disabling unused power domains` appears, with no effect.
3. Regulators:
   - dmesg shows `regulator: Not disabling unused regulators`.
   - Any "Bringing ...uV into 3300000-3300000uV" for vcn33_bt/vcn33_wifi means the shared selector was not 3.3 V and
     was rewritten at boot.
   - `/sys/kernel/debug/regulator/regulator_summary` gives the enable state of the four rails at kernel entry, which
     answers audit §13 "rail state at kernel entry".
4. Register reads through regmap debugfs (`/sys/kernel/debug/regmap/`; syscon maps are named after their node; there is
   no `/dev/mem` here):
   - SPM: 0x000 (expect 0x0b160001), 0x32c (off: bits[4:0] = 0b10010), 0x180/0x184 (bit 1 = 0);
   - INFRACFG_AO: 0x228 & 0x6000 (off: 0x6000), 0x380 (EMI remap at entry);
   - PMIC through the pwrap map: 0x1a58, 0x1a5a, 0x1b1c, 0x1b1e, 0x1b24, 0x1b2a, 0x1b88, 0x1b8a, 0x1b90, 0x1c1c, 0x788,
     0x44a (audit §12 items 1-4, 7, 8).
   - Read single registers with an offset into the `registers` file, not a whole-map dump: the pwrap map is large, and
     reading every PMIC register is not obviously free of side effects.
   - TOPRGU 0x10007018 is not reachable this way (`mtk_wdt` uses a plain ioremap); the vendor driver dumps it on failure.
5. Pinmux of GPIO142-153, 56, 57, 136 (debugfs pinctrl): mode 1.

**B. Load the ported vendor modules.**
1. After `insmod` of wmt and of wlan, before any Wi-Fi on:
   - `pm_genpd_summary` must show `conn` **off**, with the device `genpd:0:18070000.consys:conn-power` attached and
     suspended;
   - SPM 0x180/0x184 bit 1 must still be 0.
   This checks that nothing powers CONN at bind any more.
2. Watch the first power-on:
   - a failure of the power controller now appears as -ETIMEDOUT from `pm_runtime_resume_and_get` (for example SPM
     writes blocked by POWERON_CONFIG_EN);
   - then the chip ID reads 0x699 within 10 tries and ACR bit 18 is set.
3. Wi-Fi off: `pm_genpd_summary` must show `conn` **off** afterwards, and the driver's post-put check (§5a power-off
   step 2) must agree.
4. Whole-chip reset: confirm the MTCMOS actually cycles (the genpd on/off counters in debugfs, and the driver's
   notifier).
5. `rmmod` and `insmod` again: the child device must be recreated (no "-ENODEV" from `of_platform_device_create`), and
   CONN must stay off in between.

## 11. Build and static verification (what was run)

```
. $W7/env.sh; export KSRC=$W7/src/wt-soc KOUT=$W7/out/build-soc
make solis_defconfig; merge_config.sh -m ... wifi-base.fragment wifi-soc.fragment; make olddefconfig
make -j6 zImage dtbs modules        -> logs/soc-build.log, rc=0
```

- **0 errors, 0 warnings** (C and dtc). The log ends with a forced rebuild of the three Solis DTBs (they were up to date
  from an earlier `make dtbs` in the same directory), so the DTC lines are in it too.
- The new C files compile clean with W=1.
- checkpatch on each commit: 0 errors; warnings only for "binding and driver in one patch" and the usual MAINTAINERS
  note.
- `.config` delta against `out/build-arm/.config`: `+MTK_SCPSYS_PM_DOMAINS`, `+PM_GENERIC_DOMAINS`,
  `+PM_GENERIC_DOMAINS_OF`, `+REGULATOR_MT6357`. `CONFIG_MTK_BTIF` and the other connectivity symbols stay unset.
- Stage-1/2 DTBs against `out/build-arm` (`tmp/soc/*.dtc.diff`):
  - `cmp` differs, as expected.
  - The dtc diff contains only:
    - the four added subtrees (`syscon@10006000` with `power-controller`, `btif@1100c000`, `consys@18070000`,
      `wifi@180f0000`), all disabled through their own or their parent's `status`;
    - one new phandle (`power-controller`, 0x0a), which renumbers the 37 overlay-sink phandles and the `vendor-labels`
      list by +1.
  - `tmp/soc/dtcheck.py compare` (phandles compared as target paths) reports **0 differences** outside the added
    subtrees for both trees. The tool does report differences when given stage 1 against stage 2.
- Wifi DTB: every phandle reference resolves, with the cell counts taken from the providers.

**After c94341ab3** (child node `conn-power`, no `power-domains` on consys and wifi):
- Same configure and build steps, with a forced rebuild of the three Solis DTBs, logged in
  `logs/soc-build-connchild.log`: rc=0, **0 errors, 0 warnings**, three DTC lines.
- The zImage was not rebuilt; there is no C change.
- `make W=1 mediatek/mt6739-skyroam-solis-lite-wifi.dtb` (extra dtc checks such as `unit_address_vs_reg` and
  `avoid_unnecessary_addr_size`): no output. dtc does not object to a child node that holds only `power-domains`.
- `dtbs_check` (dt-schema) could not be run: `dtschema`/`dt-validate` is not installed, and installing is outside this
  job's rules. consys has no YAML binding anyway (vendor compatible).
- The wifi DTB has exactly one `power-domains` property, `/soc/consys@18070000/conn-power` ->
  `/soc/syscon@10006000/power-controller` 0; all phandles resolve.
- Stage-1/2 DTBs: phandle-aware compare against `out/build-arm`, ignoring the four added subtrees, gives
  **0 differences** for both. The diff is unchanged in kind: added disabled subtrees, and the +1 renumbering caused by
  the power-controller phandle, now referenced from `conn-power`.
- Overlay merge: rc 0, 56931 bytes, 0 differences outside the sink and `__symbols__`. 105 new symbols, all in the sink;
  0 existing ones changed. `/reserved-memory`, consys (including `conn-power`), wifi, btif, the SPM syscon, the
  regulators and the watchdog are byte-identical after the merge.

## 12. Verified vs inferred

**Verified** (code or binary read here, or run here):
- CONN register values and the stock on/off order, re-derived from the disassembly; consistent with the vendor header.
- The mainline sequence order and the differences D1-D8, by reading 7.3.6.
- The reset write is equivalent: vendor source, binary @0x28b4 and mtk_wdt.c.
- Regulator node names, tables and constraint handling.
- The DT cell layout against the vendor's raw parsing.
- Placement of the reservation against the LK layout: live FDT (normal boot) and the trial-3 mainline dmesg (recovery
  boot, real hardware).
- Overlay merge, DTB identity apart from added nodes, phandle resolution, warning-free build (also after c94341ab3).
- The CONN consumer recipe (§5a), by reading every function on the attach, runtime-PM, power-off, detach and
  fw_devlink paths in 7.3.6. Hardware-independent, but not executed.

**Inferred:**
- That the CONSYS MCU starts from ROM whenever the MTCMOS powers up with TOPRGU bit 12 clear. This follows from the
  intent of the vendor sequence and was the basis of the attach-time concern, now designed out by c94341ab3.
- That D1/D2 are harmless.
- That LK's libufdt merges like fdtoverlay.
- That LK never injects a consys reservation (string and overlay evidence, not a full LK audit).
- The boot-chain assumptions in §8.
- That reading the listed registers through debugfs is side-effect free.

**Unknown:**
- The rail states and the CONN state at kernel entry.
- (Resolved since: Rev 7 Stage 2 booted live in Trial #4, §13.5.)
- The CONN MCU reset bit (TOPRGU SWSYSRST bit 12) at kernel entry: no log shows it (§13.5).
- Everything at runtime.

## 13. Rev 7 base (board-port series of 16 patches), rebase and re-validation

### 13.1 What changed in the base
- **Snapshot.** `wifi7/base-patches/` now holds the 16 Rev 7 patches, byte-identical to
  `git -C $WS show 385747c:kernel7/patches/<name>` (16/16 `cmp`). Commit 385747c is "kernel7: Stage 2 (Rev 7)
  eMMC/pinctrl/PMIC/RTC verified live (Trial #4)", Tue Nov 24 19:18:05 2026 +0100. `SHA256SUMS` verifies and
  `SNAPSHOT.txt` lists files and sizes. The old snapshot (0001-0010, Rev 4) is in `wifi7/base-patches-r4/`; its
  `SHA256SUMS` still verifies.
- **Against the old snapshot:**
  - 0001-0007 and 0010 are identical.
  - 0008 changed one line: the watchdog `reg` is 0x1000 instead of 0x100, so that 0011 can read the counter at 0x514.
  - 0009 changed the forced command line, `WATCHDOG_SYSFS`, the hard-lockup detector and a 10 s hung-task timeout.
  - 0011-0016 are new:
    - 0011 TOPRGU logging;
    - 0012 pwrap warm handover;
    - 0013 pmic-keys release IRQ and checked `TOP_RST_MISC` setup;
    - 0014 `mmcblk.default_ro_main`;
    - 0015 empty mmc0 pinctrl states;
    - 0016 `MMC_BLOCK_MINORS=64` and `mmcblk.default_ro_main=1` on the forced command line.
- **New base:** `git am --committer-date-is-author-date` of the 16 patches on `v7.3.6-pristine`, in wt-soc on branch
  `base-r7`, tagged **`solis-base-r7`** = commit 61ada060a, **tree 9aeb7a546ab98d296afc4baa6309d19b524aa9ac**.
  - The first seven commits reproduce the old `solis-base` SHAs exactly.
  - `git diff solis-base solis-base-r7` touches 7 files: stage-2 DTS, `mt6739.dtsi`, `solis_defconfig`,
    `mtk-pmic-keys.c`, `mmc/core/block.c`, `mtk-pmic-wrap.c`, `mtk_wdt.c`.
  - Patch 0011's author line is the other team's (a real name). `git am` keeps it as committed; it was not rewritten.

### 13.2 Rebase of the integrated series
- `wifi-r7` = 0edc2e997 rebased with `git rebase --committer-date-is-author-date --onto solis-base-r7 solis-base`.
  - **90 commits, linear, no merges.** Authors, author dates, messages and order are identical to
    `solis-base..0edc2e997`.
  - **No conflicts at all**: git merged every overlap automatically, including our `mtk_wdt.c` lines next to
    0010/0011 and our `mt6739.dtsi` nodes next to 0008's watchdog change.
  - Each auto-merge was checked:
    - 89 of 90 commits have the same `git patch-id --stable` as before;
    - `git diff 0edc2e997 wifi-r7` equals `git diff solis-base solis-base-r7` line for line, apart from blob ids and
      hunk offsets (7 files, listed above);
    - `git diff --quiet 0edc2e997 wifi-r7 -- drivers/misc/mediatek` succeeds.
- **The last commit was amended (only that one)** and is now fc3a11543 (tip). It adds:
  - a release block, `CONFIG_LOCALVERSION="-solis-wifi7"` with `LOCALVERSION_AUTO` off, giving release
    **7.3.6-solis-wifi7** against the board-port's 7.3.6-solis (Rev 7 `solis_defconfig`: `CONFIG_LOCALVERSION="-solis"`);
  - the existing `# CONFIG_MODVERSIONS is not set`, with the reason now stated;
  - a comment that zImage, DTB and modules of one build go together. Build with `LOCALVERSION=` exported, otherwise
    `setlocalversion` appends "+".
- **SoC commit SHAs:**
  - 163740677 -> 4d0a82694 (pm-domains);
  - 7b4f4eaa8 -> a0b77720d (watchdog reset);
  - a635798ed -> f00959f57 (dtsi nodes);
  - 9589d33cc -> 61d984aba (wifi board);
  - c94341ab3 -> 077e1cc4a (conn-power child).

### 13.3 Re-validation against Rev 7
**a. PMIC wrapper (0012).**
- For MT6739 the wrapper now has `PWRAP_CAP_BOOTLOADER_INIT` and no RESET/BRIDGE/DCM caps, so the probe writes
  nothing before the handover check.
- It refuses to probe (-ENODEV, with an error message) unless all of these hold:
  - `INIT_DONE2` bit 0 is set;
  - `WACS2_RDATA` shows init done;
  - the WACS2 FSM goes idle within the poll timeout.
  So it never runs the unvalidated cold init.
- It writes none of `WDT_UNIT`, `WDT_SRC_EN(_1)`, `TIMER_EN`, `INT_EN`, `INT1_EN`; it only logs them.
- Its only remaining writes are `INT_CLR`/`INT1_CLR` in the interrupt handler (Trial #4 saw one stale `int1=0x800000`
  cleared).
- The regmap is unchanged: `devm_regmap_init(..., pwrap_regmap_config16)`, followed by `of_platform_populate()` of the
  `pmic` child.
- So these are all still one and the same regmap:
  - `dev_get_regmap(parent)` in mt6397-core (mt6397-core.c:369);
  - `mt6357->regmap` in the regulator driver;
  - our glue's `dev_get_regmap(pmic_pdev->dev.parent, NULL)` (drivers/misc/mediatek/mtk_wcn_mainline.c:313).
- The regulator side is unchanged by Rev 7 (mt6357-regulator.c, regulator core and `mt6397-core.c` are not in the
  delta). With only our four VCN rails described, registration still writes nothing to the PMIC except the possible
  shared VCN33 selector write (§3).
- Live evidence: wrapper access by mainline is now **proven on hardware** (Trial #4, committed PORT_NOTES):
  - warm handover with `INIT_DONE2=0x1`, `WACS2_RDATA=0x80705721`;
  - the PMIC read and written through the wrapper (`TOP_RST_MISC` 0x14c read 0x1225, written and read back 0x225);
  - RTC reads, PMIC interrupts through `mt6358-irq` (press and release IRQs).
  The pwrap regmap our glue writes the op-mode bits through therefore works in principle. No CONSYS register has been
  accessed on mainline yet.

**b. Stage-2 board file (Rev 7).**
- It has no `regulators` node, no `pmic` label and no PMIC children other than `keys` and `rtc`, so nothing collides
  with what the wifi board adds (`pmic:` label, `regulators`). The wifi board still `#include`s it unchanged.
- Its header comment still says "MT6357 regulators (driver not built)"; that stays true for stage 2. The wifi board's
  own header says what it adds.
- DTB check: see 13.4.

**c. Configuration** (`make solis_defconfig solis_wifi.config`, from scratch):
- Release `7.3.6-solis-wifi7` (`include/config/kernel.release`).
- `CONFIG_CMDLINE_FORCE=y`, with the full command line:
  `console=ttyS0,921600n8 rdinit=/init clk_ignore_unused regulator_ignore_unused watchdog.stop_on_reboot=0 mmcblk.default_ro_main=1 panic=5 oops=panic softlockup_panic=1 workqueue.watchdog_thresh=10 rcupdate.rcu_cpu_stall_timeout=10 loglevel=7 printk.devkmsg=on`
  It contains `mmcblk.default_ro_main=1`, `regulator_ignore_unused` and `clk_ignore_unused`.
- `# CONFIG_MODVERSIONS is not set`.
- Every symbol of the four `wifi7/config` fragments, and of `solis_wifi.config`, is in effect (0 mismatches;
  10 + 3 + 6 + 3 and 24 lines checked).
- Against the previous final configuration (`out/build-arm/.config`, tip 0edc2e997) the only changes are:
  - the command line;
  - `MMC_BLOCK_MINORS` 8 -> 64;
  - `WATCHDOG_SYSFS=y`;
  - the hard-lockup detector (buddy) on, `BOOTPARAM_HARDLOCKUP_PANIC` off;
  - `DEFAULT_HUNG_TASK_TIMEOUT` 120 -> 10;
  - `LOCALVERSION`.
- What the stack depends on is unchanged: `MMC=y` (and `MMC_MTK=y`; wmt_drv's Kconfig needs MMC), `TTY=y`, `NET=y`,
  `PM=y`, `PM_GENERIC_DOMAINS=y`, `MODULES=y`, `SUSPEND` off.
- **New for the vendor stack:** a task blocked in D state for more than 10 s now gets a "blocked for more than 10
  seconds" backtrace. It is a warning only (`BOOTPARAM_HUNG_TASK_PANIC=0`, no `hung_task_panic` on the command line).
  A long WMT/STP wait (firmware patch download) may print one; it is not a failure. `softlockup_panic=1` was already
  there.

**d. `mtk_wdt.c` after the merge.**
- `mt6739_data` = `{ .toprgu_sw_rst_num = MT6739_TOPRGU_SW_RST_NUM (13), .restart_priority = 192 }`
  (mtk_wdt.c:111-114). The define is at :73.
- 0010's restart priority is used at :510-512, and the reset controller is registered when the count is non-zero
  (:533).
- 0011's logging is intact: the inherited state at probe (:516) and around pings (:298-326).
- `toprgu_reset_update` (:175-202) is unchanged: `readl(base+0x18)`, `|=`/`&= ~BIT(id)`, `|= 0x88000000`,
  `writel(base+0x18)`. For id 12 that is still exactly the stock write.
- **0011 neither reads nor writes SWSYSRST (0x18).** It reads MODE (0x00), LENGTH (0x04), STA (0x0c) and the counter
  (0x514) only. SWSYSRST is touched solely by the reset controller (:188/:194).
- Rev 7's watchdog `reg` of 0x1000 means `mtk_wdt` now claims 0x10007000-0x10007fff. consys `reg[1]`
  (0x10007000/0x100) lies inside it, as before. Both users of that range in our stack map it with `devm_ioremap`,
  which does not claim it (mt6739.c:1103, mtk_wcn_mainline.c:320), so there is no conflict.

**e. Reserved memory and overlay:** 13.4.

### 13.4 DT checks on the rebased tree
All DTBs come from the from-scratch build in `out/build-soc` (tip fc3a11543). Copies, decompiled trees and results are
in `wifi7/tmp/soc/r7/`.
- **What Rev 7 changed in our three DTBs.** Phandle-aware compare against `out/build-arm`, the 0edc2e997 build:
  - stage 1: only the watchdog `reg` size (0x100 -> 0x1000);
  - stage 2 and wifi: that, plus mmc0 `pinctrl-names = "default", "state_uhs"` with empty `pinctrl-0` and
    `pinctrl-1`.
  Nothing else changed.
- **mmc0 in the wifi DTB** is byte-for-byte the stage-2 mmc0: status okay, 8-bit, 50 MHz max, `vmmc`/`vqmmc` as in
  stage 1, and the empty `default`/`state_uhs` states. The wifi board inherits it unchanged.
- **Nothing of Stage 2 was altered by our additions.** Phandle-aware compare of the stage-2 DTB against the wifi DTB,
  ignoring the subtrees the wifi board adds or enables (`/reserved-memory/consys@77800000`, `pmic/regulators`,
  `syscon@10006000`, `consys`, `wifi`, `btif`), shows exactly three differences:
  - `watchdog@10007000` gains `#reset-cells = <1>` and a phandle (for `resets`);
  - `pwrap/pmic` gains a phandle (for `mediatek,pmic`).
  pinctrl, pwrap, keys, rtc, mmc0, the static reservations and the overlay sink are identical.
- **Wifi DTB.** All phandles resolve. The only `power-domains` property is `consys/conn-power`. The contract of §5 is
  unchanged, except that the watchdog `reg` is now 0x1000 (Rev 7).
- **Reserved memory (§4 repeated).** The node is still `consys@77800000`, `reg = <0 0x77800000 0 0x200000>`, `no-map`.
  - The other static reservations (0x44400000-0x444fffff) and the `/memory` placeholder are unchanged; Rev 7 touches
    neither.
  - LK and its mblock layout are the same boot chain as before, so the no-overlap proof of §4 stands.
  - The Trial #4 notes (994 MiB RAM in a recovery Stage-2 boot) do not contradict it.
- **Overlay merge.** `wifi7/tools/check-odm-overlay.sh DTB DTBO KERNEL_BUILD_DIR` (new, for the final verification):
  - It applies the overlay with the build's `fdtoverlay`.
  - It compares, recursively and byte-for-byte, `/reserved-memory`, the SPM power controller, consys (with
    `conn-power`), wifi, btif, `pmic/regulators` and the watchdog.
  - It fails (exit 1) if the overlay does not apply, changes anything there, or the merged tree exceeds LK's 512 KiB.
    Usage errors exit 2.
  - Results with the stock dtbo:
    - stage 1 PASS (55649 bytes);
    - stage 2 PASS (56095);
    - wifi PASS (56987).
  - Negative tests behave as specified: watching `/vendor-overlay-sink/consys` gives FAIL/exit 1; applying to a tree
    without `__symbols__` gives FAIL/exit 1.
- **Overlay input.** The dtbo is not committed at 385747c, so it was copied from `$WS/kernel7/phase1/stock_odmdtbo_0.dtbo`
  (sha256 d8d5912b...c8b6, 52260 bytes). Its provenance was checked independently: it is byte-identical to the first
  overlay in the factory partition dump `$WS/dump/odmdtbo.img` (offset 0x400), whose sha256 matches `dump/SHA256SUMS`.

### 13.5 What Trial #4 says about our assumptions
- Only `PORT_NOTES.md` is committed at 385747c. The Trial #4 captures (`logs_trial4/`) are gitignored, and so is the
  stock dtbo, so the only committed evidence is PORT_NOTES' Trial 4 section. I did not use the uncommitted capture
  files.
- **PMIC wrapper:**
  - mainline's wrapper access (warm handover, reads and writes, readback) works on the device;
  - our op-mode-bit writes and the regulator driver go through that same regmap;
  - assumption strengthened (wrapper level only).
- **SWSYSRST / CONN MCU reset bit at kernel entry:** no evidence exists. Patch 0011 does not log SWSYSRST (13.3 d), so
  the value is not in any Trial #4 log. It stays open: §10 A4 (not readable through debugfs; the vendor driver dumps it on failure).
- **Memory:** PORT_NOTES reports 994 MiB RAM in the Stage-2 recovery boot (958 MiB free). It contains no
  reserved-memory listing. The reservation proof (§4) therefore still rests on:
  - the live stock FDT (normal boot);
  - the trial-3 mainline dmesg I read earlier (recovery boot, the same LK).
  It is not contradicted.
- **Not touched by Trial #4:** regulators (driver not built), the CONN domain, CONSYS. No clock or regulator message
  contradicts §3/§6.
- Recommendation to the board team: commit (or hand over) `logs_trial4/dmesg_0.txt`; its `OF: reserved mem` lines
  would re-confirm the layout for a Stage-2 boot.

### 13.6 Build of the rebased tip (from scratch)
- Steps, logged in `wifi7/logs/r7-build.log` (exit status is the last line):
  - `rm -rf out/build-soc`;
  - `make solis_defconfig solis_wifi.config` with `LOCALVERSION=` exported;
  - `make -j6 zImage dtbs modules`.
- **Result: exit status 0, 0 errors.**
  - zImage built; `Linux version 7.3.6-solis-wifi7 (solis@port) ... #1 SMP 2026-11-24 00:00:00 UTC`.
  - The three Solis DTBs were built (3 DTC lines). They are the ones checked in 13.4, byte-identical.
- Modules:
  - `btif.ko`, `wmt_drv.ko`, `mtk_wcn_mainline.ko`, `wlan_drv_gen2.ko`, `wmt_chrdev_wifi.ko`;
  - plus `zlib_deflate.ko`, which the previous build also had.
  - modpost printed nothing beyond `MODPOST Module.symvers`.
  - Every module's vermagic is `7.3.6-solis-wifi7 SMP mod_unload ARMv7 p2v8`.
- **Warnings: 130**, compared with `logs/final-build.log`, the raw log behind `final-warnings.txt` (tip 0edc2e997):
  - Same multiset by (file, message), ignoring line numbers: 0 added, 0 removed. All 130 come from
    `drivers/misc/mediatek` compilation units; none come from Rev 7 code or anything else.
  - Tool: `wifi7/tmp/soc/r7/warncmp.py`. It attributes header warnings to the `.c` being compiled.
  - Its per-unit view shows one swap: the `workqueue.h` `__warn_flushing_systemwide_wq` warning is attributed to
    `stp_dbg_soc.c` and `wlan_p2p.c` respectively. That is an artefact of interleaved parallel output: in both logs
    the warning's own expansion note points to the same source, `wmt/common_main/linux/stp_sdio.c:3607`
    (`flush_scheduled_work`).

### 13.7 Verified vs assumed (Rev 7 part)
**Verified here:**
- snapshot byte identity (16/16 against 385747c), `SHA256SUMS`;
- the `solis-base-r7` tree;
- linear 90-commit rebase with identical patch-ids (89; the amended config commit is the intended exception);
- tip delta == base delta, `drivers/misc/mediatek` identical;
- the pwrap, regulator, `mtk_wdt` and DTS readings above;
- the `.config` contents;
- the DTB comparisons and overlay merges (with negative tests);
- the build, warnings and vermagic.

**From committed PORT_NOTES only (not re-checked):** the Trial #4 live results (pwrap handover values, PMIC readback,
eMMC read-only, 994 MiB RAM).

**Assumed / open:**
- the SWSYSRST bit 12 state at kernel entry (no log has it);
- the reserved-memory layout in a Stage-2 boot (the same LK; uncommitted Trial #4 captures not used);
- everything about CONSYS at runtime.
