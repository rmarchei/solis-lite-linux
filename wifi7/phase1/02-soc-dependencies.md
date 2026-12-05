# 02 — SoC / hardware dependencies of Wi-Fi on the Solis Lite (MT6739 CONSYS + MT6625LN)

Audit for the port of the vendor Wi-Fi stack (BTIF + wmt_drv + wlan gen2) to mainline 7.3.6 (32-bit ARM,
base series `solis-base`). Scope: what the mainline glue must do, at register level, to power CONSYS
and talk to it. Read-only work; nothing was run on the device.

## 0. Answer and key facts

**Can CONSYS be powered up on mainline from what was recovered? Yes.** The whole platform sequence was
rebuilt from the stock binaries, and the GPL MT6739 platform source that has since appeared in `wifi7/ref/`
matches it instruction for instruction. Every register in it is a plain AP-side MMIO or PMIC write, plus
the EMI MPU region sets, which go through EL3 SMCs (§3; not needed for function; done by the port with patches
0184-0195 when `emi_mpu` is 1 or 2, off by default). Mainline already contains most of the building blocks:

- the CONN power domain is bit-for-bit the MT8183 one in `mtk-pm-domains`;
- the TOPRGU reset controller exists in `mtk_wdt` (MT6739 just needs `toprgu_sw_rst_num`);
- the MT6357 regulator driver has all four VCN rails;
- the infracfg syscon exists;
- the BTIF and APDMA clocks exist in the base clock driver.

Still missing:

- a reserved-memory node;
- the MT6739 power-domain data;
- six direct PMIC "op-mode" writes;
- the stage-2 PMIC regulators node;
- a BTIF driver (vendor source port);
- stubs for about 15 MediaTek services, none of them functionally essential.

| Fact | Value | Evidence |
| :--- | :--- | :--- |
| CONSYS register map used by wmt_drv | `of_iomap(consys, 0..3)` = MCU cfg 0x18070000, TOPRGU 0x10007000, TOPCKGEN 0x10000000 (window reaches INFRACFG_AO), SPM 0x10006000 | `consys_read_reg_from_dts` @wmt_drv.ko 0x2234 (log strings "mcu/ap_rgu/topckgen/spm register base") |
| CONSYS alive check | MCU 0x18070008 == **0x00000699** | `polling_consys_chipid` @0x2640: `movw r3,#0x699` |
| CONN power domain | SPM 0x1000632c bits 0–4, ack 0x10006180/0x184 bit 1; bus protect INFRACFG_AO 0x2a0/0x2a4/0x228 mask 0x6000 | stock `spm_mtcmos_ctrl_conn` @0xc08b3b10 |
| CONN MCU reset | TOPRGU 0x10007018 bit 12, key 0x88000000 | `consys_hw_reset_bit_set` @0x28b4 |
| EMI window | 2 MiB at **0x77800000**, no-map; remap INFRACFG_AO 0x10001380 \|= (base>>21) \| BIT(13) = 0x23BC | DT line 334, pstore "PHY layout", `consys_emi_set_remapping_reg` @0x2838 |
| Clock mode on this board | co-clock (`co_clock_flag=1` in vendor/firmware/WMT_SOC.cfg) | `wmt_plat_init` @0x42bc; regulator summary (vcn28 use 0) |
| Rails with Wi-Fi up | vcn18 1.8 V on, vcn33_bt 3.3 V on, vcn33_wifi 3.3 V on, vcn28 2.8 V **off** | live regulator_summary.txt lines 30–40 |
| IRQs | BGF/wakeup SPI 233 L, Wi-Fi HIF SPI 234 L, BTIF SPI 112, BTIF TX/RX DMA SPI 108/109 | live interrupts.txt lines 39–41, 47, 63 |

Conventions:

- `@0xNNNN` without a prefix is a `.text` offset in `stock/vendor/lib/modules/wmt_drv.ko`. `wlan@0x…` means `wlan_drv_gen2.ko`.
- `0xc0……` is a stock 4.4 kernel address (`kernel7/phase1/stock_Image`, symbols from `stock_kallsyms.txt`).
- ATF addresses are `atfx.py` virtual addresses: the BL31 address minus 0x44600000 (the ATF image in the dump is identical to the live one).
- All listings are under `wifi7/phase1/analysis-soc/` (§14).
- "Source" means `wifi7/ref/moto-kmod-connectivity/common@25bdf47d-o1-snapshot-2018-06-02/common_main/platform/{mt6739.c,include/mt6739.h,mtk_wcn_consys_hw.c}`. That is the Android-O-era MT6739 platform code; it was cross-checked against the binary, and differences are listed in §13.

---

## 1. Device-tree resources

### 1.1 Verbatim extracts (`wifi7/phase1/dt/`)

All extracts come from `kernel7/phase1/live_fdt.dts`, the tree LK handed to the stock kernel after merging the overlay.
They were made with `analysis-soc/dt_extract.py` (brace matching). Each file's header lists its line ranges.

| File | Nodes (live_fdt.dts lines) |
| :--- | :--- |
| `consys.dtsi` | consys@18070000 (3344–3360) |
| `wifi-hif.dtsi` | wifi@180f0000 (2758–2765) |
| `btif-apdma.dtsi` | btif@1100c000 (2347–2355), ap_dma@11000000 (1968–1972) |
| `reserved-memory-consys.dtsi` | consys-reserve-memory (334–342) |
| `consys-pinctrl.dtsi` | consys_default (764–767), gpslna@0/1/2 (769–779, 781–790, 792–801) |
| `vcn-regulators.dtsi` | ldo_vcn33_bt / ldo_vcn33_wifi / ldo_vcn28 / ldo_vcn18 (3969–4005) |
| `clock-power-providers.dtsi` | topckgen, infracfg_ao, scpsys, sleep@10006000 (SPM), toprgu, clk26m, clk32k |
| `emi-pwrap-clkbuf.dtsi` | emi@10219000, pwrap@1000d000, pmic_clock_buffer_ctrl, intpol-controller (sysirq) |

The vendor's own appended DTB (`stock_boot_appended.dts` 2276–2286) has the same consys node without the
pinctrl properties. Those come from the ODM overlay (`stock_odmdtbo_0.dts` fragment@10/11).

### 1.2 Decoding

**consys@18070000** (`compatible = "mediatek,mt6739-consys"`)

| reg idx | Range | Block | What wmt_drv touches there |
| :-- | :-- | :-- | :-- |
| 0 | 0x18070000 / 0x200 | CONN MCU config (in the CONN power domain) | +0x8 chip ID, +0x110 ACR (bit 18), +0x160 CPUPCR (debug) |
| 1 | 0x10007000 / 0x100 | TOPRGU (shared with the watchdog) | +0x18 WDT_SWSYSRST bit 12 |
| 2 | 0x10000000 / 0x2000 | TOPCKGEN 0x10000000 **plus INFRACFG_AO 0x10001000** | only +0x1380 (EMI remap = INFRACFG_AO+0x380) and +0x1f00 (AP2CONN_OSC_EN/wakeup bit 9, debug "force assert" only) |
| 3 | 0x10006000 / 0x1000 | SPM | +0x180, +0x184, +0x32c, read only for the failure dump |

- **interrupts**:
  - `<0 0xe9 8>` = GIC SPI 233, level-low before the sysirq inverter. This is the BGF/CONN→AP wakeup line, requested as `"BTIF_WAKEUP_IRQ"`.
  - `<0 0xeb 2>` = SPI 235, falling edge. No vendor module requests it, and it is absent from live interrupts.txt.
- **clocks** `<0x1a 0x03>`, name "conn": phandle 0x1a is `scpsys@10001000`, and index 3 is `pg_conn` (stock power-gate table @0xc0f7bc04, entry 3 = {id 3, "pg_conn", no parent, subsys 3}; `analysis-soc/stock_mem.py pgtab`). It is not a real clock but the CONN MTCMOS (§4).
- **pinctrl**: `consys_default` is empty. pinctrl-1..3 (`gps_lna_state_*`) put GPIO118 (pins `0x7600` = pin 118, func 0) low/high for the GPS LNA. GPS only.

**wifi@180f0000** (`"mediatek,wifi"`)

- reg 0x180f0000/0x5c is the CONSYS AHB-slave HIF window. The driver hardcodes it and does not read `reg` (§8).
- Interrupt SPI 234 level-low, `"AHB_SLAVE_HIF"`.
- Clock `<0x19 0x28>` = infracfg_ao gate 40 = `infra_ap_dma` (INFRA_AO set/clr/sta 0x88/0x8c/0x94 bit 18; stock_clk_tables.txt line 111), name "wifi-dma".
- `dma_addrmask = <0x24>` (36) is **not read** by any vendor module: the string is absent from the .ko files.

**btif@1100c000** (`"mediatek,btif"`)

- reg[0] 0x1100c000/0x1000 is BTIF; reg[1] 0x11000600/0x80 is APDMA BTIF-TX channel; reg[2] 0x11000680/0x80 is APDMA BTIF-RX channel.
- Interrupts (all level-low): SPI 112 BTIF, SPI 108 TX DMA, SPI 109 RX DMA.
- Clocks: gate 26 = `infra_btif` (INFRA_AO 0x80/0x84/0x90 bit 31) as "btifc"; gate 40 = `infra_ap_dma` as "apdmac".
- The stock BTIF code also reads raw cells:
  - `interrupts` as 9 u32 (flags at cells 2, 5, 8);
  - `reg` u32 indices 1, 5, 9 (the low address words of the three ranges).

  Evidence: `hal_btif_info_get` @0xc0718f9c and `hal_btif_dma_info_get` @0xc071758c, in `stock_btif_hal.dis.txt`. **A mainline DT must keep 2-cell addresses and 3-cell interrupts in exactly this order.**

**ap_dma@11000000**: the APDMA global block (SPI 82). The Wi-Fi HIF DMA channel 0x11000080/0x80 lies in it, but wlan hardcodes it.

**Reserved memory**: `consys-reserve-memory` is dynamic: size 2 MiB, alignment 2 MiB, alloc-ranges 0x40000000 + 0x38000000, no-map. §2 has the details.

**Regulators** (vendor mt_pmic DT, matched by name in 4.4, see §5):

| Rail | Constraints |
| :--- | :--- |
| vcn33_bt | 3.3–3.5 V, enable ramp 264 µs |
| vcn33_wifi | 3.3–3.5 V, enable ramp 264 µs |
| vcn28 | fixed 2.8 V |
| vcn18 | fixed 1.8 V |

**Clock and power providers**:

- `scpsys@10001000`: reg[0] = INFRACFG_AO 0x10001000, reg[1] = SPM 0x10006000, reg[2] = INFRACFG 0x1020e000. `mt_scpsys_init` @0xc0f4e4a4 stores reg[1] as the SPM base and reg[0] as the INFRACFG_AO base, at 0xc135e718/0xc135e71c; `stm r7,{r5,r8}` at 0xc0f4e548.
- `infracfg_ao@10001000`: syscon, `#clock-cells` 1.
- `sleep@10006000` (SPM): SPI 177.
- `toprgu@10007000`: SPI 139.

**EMI**:

- `emi@10219000`: reg EMI 0x10219000, CHN 0x1021a000, **EMI MPU 0x10226000**.
- The MPU violation interrupt is SPI 144 ("mt_emi_mpu" in interrupts.txt line 21).

**pmic_clock_buffer_ctrl**: `clkbuf-config = <2 1 1 2 0 0 0>` means XO_SOC HW, **XO_WCN SW-controlled**, XO_NFC SW, XO_CEL HW, AUD/PD/EXT off (§4.3).

### 1.3 Pins that are not in any DT

CONSYS talks to the MT6625LN over dedicated pins, all in mode 1 on the live system:

- GPIO142 F2W_DATA, GPIO143 F2W_CK;
- GPIO144 WB_RSTB, GPIO145 WB_SCLK, GPIO146 WB_SDATA, GPIO147 WB_SEN;
- GPIO148–153 WB_CTRL0–5.

Evidence: `live/gpio_state.txt`, for example `142: 100010100` = mode 1, input, pull-down enabled, IES 1. Function names come from `stock_pinctrl_tables.txt` lines 193–204.

The stock kernel never claims these pins: pinmux-pins in gpio_state.txt lists only GPIO118 for 18070000.consys. **The bootloader muxes them.** Mainline must simply leave them alone; an optional explicit pinmux is in §11. GPIO56/57 (SRCLKENA0/1) and GPIO136 (SRCLKENAI0) are also in mode 1. They are the SoC/PMIC clock-request lines and are also bootloader-owned.

---

## 2. CONSYS reserved EMI memory

**Placement.**

1. The stock DT asks for a *dynamic* 2 MiB, 2 MiB-aligned, no-map block anywhere in 0x40000000–0x77ffffff (`reserved-memory-consys.dtsi`).
2. The kernel allocates top-down. Everything from 0x77ab0000 up is LK-reserved (MCUPM 0x77ab0000, SPM 0x77ac0000, framebuffer 0x77ad0000–0x77ffffff; live_fdt.dts 253–310). The highest free 2 MiB-aligned slot is therefore **0x77800000–0x779fffff**.
3. The stock boot log shows it. The pstore copy is bit-flipped:
   - `pstore_console-ramoops` line 7: `consyS-reservE-memory 2 x75800000 - 0x'79fffff (0x200 00(`, which reads 0x77800000–0x779fffff (0x200000);
   - line 10: `kernel : 0x76c00000 - 0X777ffff@`, i.e. RAM ends just below.

   PORT_NOTES §3.5 also records the 0x77800000 hole in the live /proc/iomem.
4. The same slot results in a recovery boot, because LK's MCUPM/SPM/framebuffer reservations remain there (PORT_NOTES §3.5, trial 1).

**How the driver gets the address.**

1. The stock kernel has `RESERVEDMEM_OF_DECLARE` on compatible `"mediatek,consys-reserve-memory"`, i.e. the `of_device_id` at 0xc0f80d24 whose `.data` (0xc0f80de4) is `reserve_memory_consys_fn` @0xc07111b8.
2. That function stores `rmem->base` into the exported global `gConEmiPhyBase` (32-bit `phys_addr_t`; stock config has no LPAE) and `rmem->size` into `gConEmiSize` (u64). It logs `[CONNADP]%s: name: %s, base: 0x%llx, size: 0x%llx`.
3. wmt_drv and wlan_drv_gen2 both import `gConEmiPhyBase`; wmt also imports `gConEmiSize`.
4. The reference `connectivity_build_in_adapter.c` (moto-kernel-mtk-mt6739-poa, lines 83–93) is identical.

**How CONSYS learns the address** (`consys_emi_set_remapping_reg` @0x2838, called from probe @0x58ec and from `mtk_wcn_consys_hw_restore`):

```
INFRACFG_AO + 0x380 (0x10001380)  |=  ((gConEmiPhyBase >> 21) & 0x1fff) | BIT(13)
                                   =  0x3BC | 0x2000 = 0x23BC   for base 0x77800000
```

The binary does an OR with no mask (`orr r3,r3,r1,lsr #21; orr r3,r3,#0x2000`). Source (mt6739.c:1020) adds `& 0x1FFF` and labels bit 13 "enable consys to ap emi remapping".

The CONN-side window is fixed. CONN address 0xF0000000 maps to physical `base`, and the firmware's EMI base is **0xF0080000 = base + 0x80000**. The data `mtk_wcn_emi_addr_info` (.data 0xdc) holds:

- 0xf0080000;
- paged-trace offset 0x400;
- paged-dump offset 0x8400;
- full-dump offset 0x10400.

These are identical to `CONSYS_EMI_FW_PHY_BASE`/`CONSYS_EMI_*_OFFSET` in mt6739.h.

**What lives there.**

- **[base, base+0x80000)** is the first 512 KiB.
  - The AP never maps it.
  - wlan programs EMI MPU region 21 over it with AP *forbidden* and CONN allowed (§3).
  - It is therefore CONSYS-private. *Inferred:* firmware/patch working memory of the CONN MCU.
- **[base+0x80000, base+0x80000+0x55c00)** is 343 KiB.
  - At probe wmt ioremaps it and zeroes it (`mtk_wmt_probe` @0x5900–0x5948: `ioremap(base+0x80000, 0x55c00)`, `mmioset(…,0,0x55c00)`).
  - It is shared host/firmware memory: the "fw dbg mode" word (`wmt_plat_set_dbg_mode` @0x55f8), host/chip sync counters (offset table `mtk_wcn_emi_state_off` .data 0x178), firmware info (`wmt_lib_get_fwinfor_from_emi`), and the paged trace, paged coredump and full coredump areas.
  - Stock logs print `fw dbg mode register value(0x00000000)` (pstore line 980), which shows this window in use.
- The rest of the 2 MiB, up to base+0x1fffff, has no known use. EMI MPU region 22 (§3) covers [base+0x80000, base+0x1fffff]: the 343 KiB shared window and this remainder.

**Mainline status.**

- The base DTS (`arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite.dts` `reserved-memory`) reserves the pstore megabyte and, with patch 0184, this window: the node below is its last child, so the stage 1, stage 2 and Wi-Fi DTBs all reserve 0x77800000-0x779fffff.
- LK rewrites `/memory` to the full 1 GiB and adds only its own `mblock-*` children. Without the node, 0x77800000-0x779fffff would be **ordinary System RAM under mainline**.
- No-map is **mandatory**, not cosmetic:
  - ARM32 `ioremap()` refuses mapped RAM (`arch/arm/mm/ioremap.c:285`, `WARN_ON(memblock_is_map_memory(...))`), so the vendor `ioremap(base+0x80000)` only works on a no-map region.
  - Region 21 forbids AP accesses, so a linear mapping could cause speculative-access MPU violations.

**Proposed node** (static, identical to stock; §11 has the full fragment):

```dts
reserved-memory {
	consys_mem: consys@77800000 {
		compatible = "mediatek,consys-reserve-memory";
		reg = <0 0x77800000 0 0x200000>;
		no-map;
	};
};
```

- Static is preferred over dynamic because it is deterministic and does not depend on the mainline memblock allocation order. It does not collide with any LK mblock (closest neighbours: modem no-map up to 0x76bfffff, MCUPM from 0x77ab0000).
- `RESERVEDMEM_OF_DECLARE` is not usable from modules. The port should set `gConEmiPhyBase/gConEmiSize` in the consys probe from `of_reserved_mem_lookup(of_parse_phandle(np, "memory-region", 0))`.

---

## 3. EMI MPU

The stock system programs **three** regions, all through EL3 (SMC 0x82000209):

| Region | Range | APC word | Meaning (D0..D7) | Set by |
| :-- | :-- | :-- | :-- | :-- |
| 23 ("AP region") | [0x40000000, 0x40000000+DRAM size-1] = 0x40000000-0x7fffffff | 0x04ba8b68 | lock=1; D0 (AP) and D4 no-protect, D6 SEC_R_NSEC_RW, **D2 (CONN)** and D1, D3, D5, D7 forbidden (0-5-5-5-0-5-6-5) | stock kernel `emi_mpu_mod_init` 0xc0f31380 (device_initcall; the call is at 0xc0f31498-0xc0f314c8), at every boot, before any Wi-Fi module |
| 22 | [base+0x80000, base+gConEmiSize-1] = 0x77880000-0x779fffff | 0x04b6da28 | lock=1; D0 (AP) no-protect, D1 (MD) forbidden, **D2 (CONN) no-protect**, D3-D7 forbidden (0-5-0-5-5-5-5-5) | wmt `consys_emi_mpu_set_region_protection` @0x242c, in the probe, before the remap, the ioremap and the clear |
| 21 | [base, base+0x7ffff] = 0x77800000-0x7787ffff | 0x00b6da2d | unlocked; **D0 (AP) forbidden**, D1 forbidden, D2 (CONN) no-protect, others forbidden (5-5-0-5-5-5-5-5) | wlan `HifPdmaInit` wlan@0x5dc2c-0x5dc4c, log "[wlan] MPU region 21, 0x%08x - 0x%08x" |

The decoding uses the 3-bit-per-domain layout, D0 in bits 2:0: 0 NO_PROTECTION, 1 SEC_RW, 2 SEC_RW_NSEC_R,
3 SEC_RW_NSEC_W, 4 SEC_R_NSEC_R, 5 FORBIDDEN, 6 SEC_R_NSEC_RW. In the SMC argument, bit 26 is the lock and bits 31:27 the
region. The value meanings come from the vendor source; ATF writes bits 23:0 and treats bit 26 only as its own software
lock. Source mt6739.c line 998 ff. writes `SET_ACCESS_PERMISSON(LOCK, FORBIDDEN x5, NO_PROTECTION, FORBIDDEN, NO_PROTECTION)`
for region 22 (mt6739.c:1008), which agrees. Region 23 is not in the WMT platform source: the stock kernel's own
`emi_mpu` driver sets it (stock kernel binary). That driver has no other caller of the region set except the sysfs
file `/sys/bus/platform/drivers/emi_mpu_ctrl/mpu_config` (0644).

**Nesting.** *Inferred:* where regions overlap, the lower region number decides. On that rule region 23 is the default
for all DRAM, and regions 21 and 22 carve the CONSYS window out of it: CONN (D2) reaches the 2 MiB window and nothing
else, and the AP is kept off the first 512 KiB. Stock sets region 21 only at the Wi-Fi start, so until then (and in a
session that starts Bluetooth only) CONN is forbidden from [base, base+0x7ffff] as well (the port sets it at the wmt
probe, below). The rule is not stated in
any source found. It rests on three design-level observations, none of them an observed denial: the stock 23-vs-22/21
nesting only works this way; LK's stricter regions 7..17 lie inside its region 18 and would have no effect under a
"union of permissions" rule; and
the public MT8192 TF-A places a catch-all in a higher region than its specific protections.

**Call chain.** The stock kernel's `emi_mpu_set_region_protection` @0xc04ab12c does:

1. `mt_secure_call(0x82000208, 4, 0, 0)`: a dummy READ. 0x82000208 dispatches (0xa854-0xa860) to 0xb190, the READ
   handler 0x5bbc. It returns the 32-bit word at EMI_MPU+0x004 in r0 and writes nothing. The stock kernel discards
   it (r0 is overwritten at 0xc04ab174). What +0x004 is, and whether reading it has side effects, is unknown.
   (0x5b8c, named here in earlier versions of this note, is the handler of 0x82000207: a raw WRITE `EMI_MPU+off := value`.)
2. `mt_secure_call_all(0x82000209, start>>16, end>>16, (region<<27)|(perm & 0x04ffffff), ...)`. r4 repeats the
   packed word; ATF ignores it. The stock kernel ignores the return value. ATF handler at 0x5aec, in this order:
   1. region (bits 31:27) > 23: returns -3;
   2. the region's ATF lock flag is set: returns -4, whatever the values, also for identical ones;
   3. bit 26 set: sets the lock flag, a byte in a BL31 .bss table (0x4461ea88[region]; zeroed at cold boot, never
      cleared). This happens **before** the range check, and bit 26 is never written to hardware;
   4. start = end = 0: SA = EA = 0 are written as they are (this is how a region is cleared);
   5. otherwise 0x4000 (the 0x40000000 DRAM base in 64 KiB units) is subtracted from both; end < start returns -3,
      with the lock flag of step 3 already set on an unprogrammed region;
   6. writes `0x10226100+4r := SA`, then `0x10226200+4r := EA`, then `0x10226300+4r := word & 0xffffff`, each after
      `dsb sy`, and returns 0.

   There is no DRAM-bounds or secure-memory check. Listing: `analysis-soc/atf_emimpu_handlers.dis.txt`.

**SMC rules** (ATF disassembly, all verified there):
- From an AArch32 caller only the 0x8200020x IDs work; the 0xc200020x forms return -1 (0xffffffff).
- Only r0 (`res.a0`) is meaningful; a1..a3 come back stale.
- 0x82000207 and 0x82000208 bound the offset by 0x91c only and check no alignment. An EL3 fault ends in a `wfi`
  loop (0x157e4): the CPU hangs.
- The lock is ATF software state only. A locked region cannot be set again until the next reset (-4), but
  0x82000207 could still overwrite its registers.
- ATF programs nothing at boot and locks nothing in advance. Apart from the three SiP handlers, its only EMI MPU
  code is the AMMS (modem) handlers 0xe084/0xe270, which program region 6, unlocked, at run time on a modem request.

For base 0x77800000, region 22 therefore becomes SA 0x3788, EA 0x379f, APC 0xb6da28; region 21 SA 0x3780, EA 0x3787,
APC 0xb6da2d; stock region 23 (SMC arguments 0x4000, 0x7fff, 0xbcba8b68) SA 0, EA 0x3fff, APC 0xba8b68.

**What the boot chain programs.**

- **LK, normal boot**: regions 7..20, through the same SMC 0x82000209. The writer 0x4601af4c (log "LK set emi mpu
  region protection...") has one caller, at 0x460218d6 in the modem loader (function from 0x460210cc, which contains
  0x4602159c; `lkx.py xref`). It loops over a table at 0x46081438. The LK console of two normal boots (`kernel7`
  trials 2 and 5b, logs not committed) shows identical ranges. Regions 7..18 are locked, 19 and 20 are not. **All 14
  words forbid D2.** Expected read-back: SA and EA = (address - 0x40000000) >> 16, APC = logged word & 0xffffff.

  | Region | Range | apc (logged) | D0..D7 | Content | Read-back SA, EA, APC |
  | :-- | :-- | :-- | :-- | :-- | :-- |
  | 7 | 0x66600000-0x6660ffff | 0x3c96db64 | 4-4-5-5-5-5-5-4 | modem image part | 0x2660, 0x2660, 0x96db64 |
  | 8 | 0x62000000-0x6325ffff | 0x4496db64 | 4-4-5-5-5-5-5-4 | modem image (ROM) | 0x2200, 0x2325, 0x96db64 |
  | 9 | 0x64800000-0x65c8ffff | 0x4c96db44 | 4-0-5-5-5-5-5-4 | modem image | 0x2480, 0x25c8, 0x96db44 |
  | 10 | 0x63c00000-0x6400ffff | 0x5416db64 | 4-4-5-5-5-5-5-0 | modem image | 0x23c0, 0x2400, 0x16db64 |
  | 11 | 0x69000000-0x696fffff | 0x5c96db64 | 4-4-5-5-5-5-5-4 | md1dsp | 0x2900, 0x296f, 0x96db64 |
  | 12 | 0x69700000-0x69c4ffff | 0x6416db44 | 4-0-5-5-5-5-5-0 | md1dsp | 0x2970, 0x29c4, 0x16db44 |
  | 13 | 0x65c90000-0x6650ffff | 0x6c16db44 | 4-0-5-5-5-5-5-0 | modem image | 0x25c9, 0x2650, 0x16db44 |
  | 14 | 0x69000000-0x69c4ffff | 0x7416db44 | 4-0-5-5-5-5-5-0 | padding split | 0x2900, 0x29c4, 0x16db44 |
  | 15 | 0x66600000-0x6660ffff | 0x7c16db44 | 4-0-5-5-5-5-5-0 | padding split | 0x2660, 0x2660, 0x16db44 |
  | 16 | 0x66520000-0x6652ffff | 0x8416db44 | 4-0-5-5-5-5-5-0 | padding split | 0x2652, 0x2652, 0x16db44 |
  | 17 | 0x66540000-0x6656ffff | 0x8c16db44 | 4-0-5-5-5-5-5-0 | padding split | 0x2654, 0x2656, 0x16db44 |
  | 18 | 0x62000000-0x71ffffff | 0x94ba8b60 | 0-4-5-5-0-5-6-5 | whole 256 MiB modem block | 0x2200, 0x31ff, 0xba8b60 |
  | 19 | 0x76000000-0x76bfffff | 0x9816db40 | 0-0-5-5-5-5-5-0 | CCB, unlocked | 0x3600, 0x36bf, 0x16db40 |
  | 20 | 0x72000000-0x720fffff | 0xa016db40 | 0-0-5-5-5-5-5-0 | AP-MD1 share, unlocked | 0x3200, 0x320f, 0x16db40 |

- **LK, recovery boot**: no modem is loaded, so *inferred* no region is set.
- **ATF**: nothing at boot (above); region 6 only for the modem at run time, which the port never requests.
- **Preloader**: regions 0..5 are **unknown**; nothing in the repository shows whether it uses any.
- So on a normal boot no region over 0x77800000 is known to be set before the kernel, and regions 21..23 are empty
  unless something unknown sets them. The port reads the table on the device (WIFI_PORT_NOTES §3.8, `emi_mpu_state`).

**Domains.** D0 = AP is verified (`MPU_DOMAIN_ID_AP = 0`). Everything else about the master-to-domain map is set by
the preloader or by reset defaults, is not in the repository and cannot be read from the normal world (the DEVAPC
MAS_DOM registers are secure-only; a read raises SPI 142). *Inferred (strong):* CONSYS is D2, and no AP-side DMA master
(AP_DMA with the PDMA and BTIF channels, MSDC0, USB20) is in D2. The two bases: stock ran all of them under region
23, which forbids D2 on all DRAM outside the window; and the port has run them since Rev 24 on reclaimed memory of the
modem block that only LK region 18 covers (D2 forbidden), including an 808 MiB fill-and-verify. Neither is an
observed blocked access.

**Uncovered addresses** allow access: verified for D0 (the port runs from all of DRAM with no region 23) and for
CONSYS (Wi-Fi worked in the port with no region over the window), assuming the preloader left nothing there.
**Unknown**:
- whether an all-zero region (SA = EA = APC = 0) is inert, or covers 0x40000000-0x4000ffff with every domain
  NO_PROTECTION (on the lower-wins rule an empty region 0..22 would then open that 64 KiB to D2; stock had the same
  exposure);
- whether the region registers survive a reset;
- what the hardware does to a violating access (blocked, bus error, hang), and the hardware register widths and end
  inclusiveness;
- what EMI_MPU+0x004 is.

**Violation reporting** (stock `mpu_check_violation`). The status is plain MMIO in CEN_EMI 0x10219000:
- EMI_MPUS +0x1f0: master ID [15:0] = AXI ID << 3 | port, port [2:0] = 0 APMCU, 1 MM, 2 INFRA, 3 MDMCU, 4 MDDMA,
  5 MFG; CONNSYS is master 0x12 (port 2, AXI 0x2); region [20:16]; domain [24:21]; out of range [28:27];
  read/write [30:29] (1 = write, 2 = read).
- Address = EMI_MPUT (+0x1f8) + ((EMI_MPUT_2ND (+0x1fc) & 0xf) << 32) + 0x40000000.
- Clear: 0xffffffff to +0x160+4d and 3 to +0x200+4d for d = 0..7, then 0x80000000 to +0x1f0.
- SPI 144, level low, goes to Linux; ATF has no handler. Stock showed `mt_emi_mpu` with count 0 (§7).

**Mainline.** Nothing is required for function: Wi-Fi ran in the port with no region over the window. The earlier
version of this note said that neither stock region gives CONN anything it would otherwise lack. That holds for 21
and 22 alone, but it misses region 23: stock took all DRAM outside the window away from CONN, and 21/22 gave the
window back. Stock therefore did confine the CONN MCU; reproducing only 21 and 22 would not.

**What the port does** (patches 0184-0195; design, modes and evidence in WIFI_PORT_NOTES §3.8). The default
`emi_mpu=0` programs nothing. Opted in, the shim `mtk_wcn_mainline` programs region 22 from the stock wmt-probe call
(the stock word without the lock, 0x00b6da28) and region 21 right after it, at the same probe, and with `emi_mpu=2`
then region 23 over all DRAM with **only D2 forbidden** (word 0x00000140, unlocked), not the stock word. Stock sets
region 21 at wlan init (`HifPdmaInit`, the Wi-Fi start); the port keeps that call but only verifies the region there.
The reasons: every 0x82000209 of the port runs with CONSYS confirmed stopped, which a Wi-Fi start cannot promise
(CONSYS may run for Bluetooth), and region 23 must never stand without 21 and 22, as it did on stock until the first
Wi-Fi start. Nothing on the AP side maps the first 512 KiB, so setting region 21 early takes nothing away. It uses
only 0x82000208 (at stock-read offsets) and 0x82000209, never 0x82000207, and only on a machine that is MT6739 with
SMCCC conduit SMC. This remains safe only with the no-map reservation, because region 21 forbids the AP.

---

## 4. CONSYS power-on / power-off / reset sequence

### 4.1 Code structure

- `mtk_wcn_consys_hw_pwr_on(co)` @0x6130:
  1. refuses if `gConEmiPhyBase == 0` ("EMI base address is invalid, CONNSYS can not be powered on!");
  2. `mtk_wcn_consys_hw_reg_ctrl(1, co)` @0x5ba4;
  3. `mtk_wcn_consys_hw_gpio_ctrl(1)` @0x5fa4.
- `reg_ctrl` calls through `consys_ic_ops` (.data 0xf4; slot→function map from `.rel.data` relocations, `analysis-soc/wmt_drv.relocs.txt` 12xxx):
  - +0x00 clock_buffer_ctrl, +0x04 hw_reset_bit_set, +0x08 spm_clk_gating (empty), +0x0c hw_power_ctrl (clk "conn");
  - +0x10 ahb_clock_ctrl (empty), +0x14 polling_consys_chipid, +0x18 rom_desel (NULL), +0x20 acr_reg_setting;
  - +0x24 afe_reg_setting (empty), +0x28 vcn18_ctrl, +0x2c vcn28_hw_mode_ctrl, +0x30 vcn28_ctrl;
  - +0x34 wifi_vcn33, +0x38 bt_vcn33, +0x40 emi_mpu, +0x44 emi_remap;
  - +0x4c clk_get, +0x50 pmic_get, +0x54 irq_from_dts, +0x58 reg_from_dts;
  - +0x64 co_clock_type;
  - +0x7c set_if_pinmux (NULL).
- Delays come from inlined `udelay()` constants passed to `arm_delay_ops.const_udelay`:
  - `0x02e1475c` = 150 × 322122 → `udelay(150)`;
  - `0x003126e4` = 10 × 322122 → `udelay(10)`.

  322122 is UDELAY_MULT for HZ=300 (stock `CONFIG_HZ=300`; the stock kernel itself has 15 literals of 322122 and none of the HZ=300 value 644245 of the newer formula). The source has `udelay(150)` / `udelay(10)`.
- **Clock mode: co-clock.** `wmt_plat_init` @0x42bc stores `gCoClockFlag = cfg ? cfg : hw_detect`. Here cfg is the WMT conf byte +0x103 (`wmt_lib_init` @0x1ca1c). `vendor/firmware/WMT_SOC.cfg` contains `co_clock_flag=1`. Two other signs agree:
  - the hardware detector reads PMIC 0x701E/0x7000 (`PMIC_DCXO_CW15/16` in mt6739.h), addresses outside the MT6357 map;
  - the live vcn28 use-count is 0 with Wi-Fi up, which only the co-clock path produces (VCN28 is switched off again after efuse use).

### 4.2 Sequences

PMIC "field" IDs passed by wmt_drv to `connectivity_export_pmic_set_register_value` were resolved through the stock kernel's
`pmu_flags_table` (0xc0b66868, 12-byte records `{id, reg, mask, shift}`; `pmic_set_register_value` @0xc050e340).
Names come from the stock accessors (`analysis-soc/pmic_accessor_map.py`, output `pmic_fields_consys.txt`), and
the source uses the same names:

| ID | Field | Register / bit | Name |
| :--- | :--- | :--- | :--- |
| 0xc2f | VCN18_EN | 0x1a58 bit 0 | `RG_LDO_VCN18_EN` (= MT6357_LDO_VCN18_CON0) |
| 0xc31 | VCN18_SW_OP_EN | 0x1a5a bit 0 | `RG_LDO_VCN18_SW_OP_EN` (= LDO_VCN18_OP_EN) |
| 0xd03 | VCN33_HW0_OP_EN | 0x1b1e bit 1 | `RG_LDO_VCN33_HW0_OP_EN` |
| 0xd08 | VCN33_HW0_OP_CFG | 0x1b24 bit 1 | `RG_LDO_VCN33_HW0_OP_CFG` |
| 0xd3b | VCN28_HW0_OP_EN | 0x1b8a bit 1 | `RG_LDO_VCN28_HW0_OP_EN` |
| 0xd41 | VCN28_HW0_OP_CFG | 0x1b90 bit 1 | `RG_LDO_VCN28_HW0_OP_CFG` |

#### Probe time (`mtk_wmt_probe` @0x581c, once)

| # | Action / register | Value | Purpose | Evidence |
| :-- | :-- | :-- | :-- | :-- |
| P1 | `of_iomap(np,0..3)` | — | MCU / TOPRGU / TOPCKGEN / SPM bases | @0x2234 |
| P2 | `devm_clk_get(dev,"conn")` | — | CONN MTCMOS handle | @0x2aac |
| P3 | require `gConEmiPhyBase != 0` | — | else "gConEmiPhyBase invalid" | @0x58c0 |
| P4 | EMI MPU region 22 (SMC 0x82000208, 0x82000209) | see §3 | protection | @0x242c, 0xc04ab12c, ATF 0x5aec |
| P5 | INFRACFG_AO 0x10001380 \|= (base>>21)\|BIT(13) | 0x23BC | CONN→EMI remap | @0x2838 |
| P6 | ioremap base+0x80000 size 0x55c00, zero it | — | shared memory | @0x5900–0x5948 |
| P7 | `regulator_get` "vcn18", "vcn28", "vcn33_bt", "vcn33_wifi" | — | supplies | @0x2348 |
| P8 | `devm_pinctrl_get`; `of_parse_phandle("pinctrl-1")`→`pins_cmd_dat`→`pins` | GPIO118 | GPS LNA only | @0x597c–0x5a10 |

#### Power-on, co-clock (`mtk_wcn_consys_hw_reg_ctrl(1, 1)`)

| # | Register (block + offset) | Mask / value | Delay | Purpose | Evidence |
| :-- | :-- | :-- | :-- | :-- | :-- |
| 1 | PMIC 0x1a58 | bit0 := 1 | — | VCN18 EN (direct) | vcn18_ctrl @0x24d4 |
| 2 | PMIC 0x1a5a | bit0 := 1 | — | VCN18 SW_OP_EN (SW controls the LDO) | @0x24e0 |
| 3 | regulator vcn18 | set 1.8 V (0x1b7740), enable | — | MT6625/CONSYS 1.8 V | @0x24f8–0x2500 |
| 4 | regulator **vcn33_bt** | set 3.3 V (0x325aa0), enable | — | always switched on with VCN18, even for Wi-Fi only | @0x2528–0x2538; source mt6739.c:769 |
| 5 | PMIC 0x1b1e | bit1 := 0 | — | VCN33 HW0_OP_EN off | @0x255c |
| 6 | PMIC 0x1b24 | bit1 := 0 | — | VCN33 HW0_OP_CFG = 0 | @0x2568 |
| 7 | — | — | **udelay(150)** | rail settle | @0x5c2c–0x5c38 |
| 8 | `clk_buf_ctrl(CLK_BUF_CONN=1, 1)` | no register write in this configuration (§4.3) | — | 26 MHz XO_WCN buffer request | @0x2de0 → 0xc04d7b70 |
| 9 | PMIC 0x1b8a; PMIC 0x1b90 | bit1 := 0; bit1 := 0 | — | VCN28 HW0 mode off (co-clock) | vcn28_hw_mode_ctrl(0) @0x2b2c |
| 10 | regulator vcn28 | set 2.8 V (0x2ab980), enable | — | efuse PALDO for CONSYS efuse read | efuse_paldo_ctrl(1,1) @0x5798 → @0x2d2c |
| 11 | TOPRGU 0x10007018 | RMW: `\|= 0x88000000 \| BIT(12)` | — | **assert** CONN MCU SW reset | hw_reset_bit_set(1) @0x28b4 |
| 12 | (spm_clk_gating_enable) | empty | — | — | @0x2e14 |
| 13a | SPM 0x1000632c | `\|= BIT(2)` | — | PWR_ON | `spm_mtcmos_ctrl_conn` @0xc08b3be4 |
| 13b | SPM 0x1000632c | `\|= BIT(3)` | — | PWR_ON_2ND | 0xc08b3bfc |
| 13c | SPM 0x10006180 and 0x10006184 | poll until BIT(1) set in both | **no timeout** | power ack | 0xc08b3c14–0xc08b3c30 |
| 13d | SPM 0x1000632c | `&= ~BIT(4)` | — | PWR_CLK_DIS off | 0xc08b3c34 |
| 13e | SPM 0x1000632c | `&= ~BIT(1)` | — | PWR_ISO off | 0xc08b3c48 |
| 13f | SPM 0x1000632c | `\|= BIT(0)` | — | PWR_RST_B (domain out of reset) | 0xc08b3c60 |
| 13g | INFRACFG_AO 0x100012a4 | `:= 0x6000` | **no ack wait** | TOPAXI_PROTECTEN_CLR bits 13/14 (release bus protect) | 0xc08b3c78 |
| 14 | — | — | **udelay(10)** | — | @0x5ce0–0x5ce8 |
| 15 | (ahb_clock_ctrl) | empty, returns 0 | — | — | @0x2074 |
| 16 | CONN MCU 0x18070008 | read until **== 0x00000699**, max 10 reads | **msleep(20)** after each miss | CONSYS alive. Stock boot log: first read 0x0, then success (pstore line 896; no "power on issue" line) | @0x2640 |
| 17 | (rom_desel) | NULL slot | — | — | ops+0x18 |
| 18 | CONN MCU 0x18070110 | `\|= BIT(18)` | — | ACR real-speed MBIST (source comment) | @0x2204 |
| 19 | (afe_reg_setting) | empty (`CONSYS_AFE_REG_SETTING 0`) | — | — | @0x2088 |
| 20 | TOPRGU 0x10007018 | RMW: `(v & ~BIT(12)) \| 0x88000000` | — | **release** CONN MCU, which boots | hw_reset_bit_set(0) @0x28b4 |
| 21 | — | — | **msleep(20)** | — | @0x5d6c |
| 22 | IRQ SPI 233 | `request_threaded_irq(irq, wmt_plat_bgf_irq_isr, NULL, flags=DT cell[2]=8 (IRQF_TRIGGER_LOW), "BTIF_WAKEUP_IRQ", NULL)`, then disabled | — | CONN→AP wakeup (STP-PSM). GPS pin states are also set (not Wi-Fi). | hw_gpio_ctrl(1) @0x5fa4 → eirq_ctrl @0x4b4c |

Failure handling at step 16: after 10 misses the code prints 0x10007018, 0x10006180, 0x10006184, 0x1000632c and **still returns 0**. A mainline glue should return an error instead.

#### After power-on, through WMT/STP commands

- **Efuse PALDO off.** `wmt_plat_soc_paldo_ctrl(type 6, 0)` @0x5334 calls `efuse_paldo_ctrl(0, co=1)`, which calls `regulator_disable(vcn28)`. This is why vcn28 shows "use 0" while Wi-Fi is up.
- **Wi-Fi function on.**
  1. wlan `HifAhbProbe` wlan@0x5bc00 calls `mtk_wcn_consys_hw_wifi_paldo_ctrl(1)`, which calls `consys_hw_wifi_vcn33_ctrl(1)` @0x2c44.
  2. That function enables regulator **vcn33_wifi** at 3.3 V, then sets PMIC 0x1b1e bit1 := 1 (VCN33_HW0_OP_EN) and 0x1b24 bit1 := 0.
- **Wi-Fi function off.** `HifAhbRemove` wlan@0x5ba80 calls `wifi_paldo_ctrl(0)`: 0x1b1e bit1 := 0, 0x1b24 bit1 := 0, then `regulator_disable(vcn33_wifi)`.

#### Power-off (`mtk_wcn_consys_hw_reg_ctrl(0, 1)`)

| # | Register | Mask / value | Delay | Purpose | Evidence |
| :-- | :-- | :-- | :-- | :-- | :-- |
| O1 | (ahb_clock_ctrl 0) | empty | — | — | @0x5dd4 |
| O2a | INFRACFG_AO 0x100012a0 | `:= 0x6000` | — | TOPAXI_PROTECTEN_SET | 0xc08b3b28 |
| O2b | INFRACFG_AO 0x10001228 | poll `(v & 0x6000) == 0x6000` | ≤ 900001 polls, WARN, continue | bus-protect ack | `spm_topaxi_protect_ready1` @0xc08b3730 |
| O2c | SPM 0x1000632c | `\|= BIT(1)`, `\|= BIT(4)`, `&= ~BIT(0)`, `&= ~BIT(2)`, `&= ~BIT(3)` (in this order) | — | ISO, CLK_DIS, RST_B=0, PWR_ON=0, PWR_ON_2ND=0 | 0xc08b3b44–0xc08b3bb8 |
| O2d | SPM 0x10006180 and 0x10006184 | poll until BIT(1) clear in both | no timeout | off ack | 0xc08b3bbc–0xc08b3bd8 |
| O3 | `clk_buf_ctrl(CONN, 0)` | no register write here | — | — | @0x5e0c |
| O4 | PMIC 0x1a58 bit0 := 1, 0x1a5a bit0 := 1; `regulator_disable(vcn33_bt)`; 0x1a58 bit0 := 1, 0x1a5a bit0 := 1; `regulator_disable(vcn18)` | — | — | VCN18/VCN33_BT off. The EN=1 writes before `regulator_disable` match source mt6739.c:782 and :792. | vcn18_ctrl(0) @0x2594–0x25d8 |
| O5 | IRQ SPI 233 | disable, `free_irq` | — | — | hw_gpio_ctrl(0) |

- The MCU reset bit is *not* asserted on power-off. Step 11 asserts it on the next power-on.
- **Reset** (`mtk_wcn_consys_hw_rst` @0x6278) is `reg_ctrl(0)` followed by `reg_ctrl(1)`.

### 4.3 26 MHz and 32 kHz clocks

- CONSYS's 26 MHz comes from PMIC buffer **XO_EXTBUF2 (XO_WCN)**. The underlying hardware write is `clk_buf_ctrl_internal(1, on)` @0xc04d8170:
  - on: PMIC `DCXO_CW00_SET` 0x78a, bits [4:3] := 3 (`XO_EXTBUF2_MODE`); PMIC 0x44a bit0 := 1 (`RG_SRCLKEN_IN3_EN`); PWRAP+0x188 := flag word;
  - off: `DCXO_CW00_CLR` 0x78c bits [4:3]; 0x44a bit0 := 0.

  Names come from `pmic_fields_clkbuf.txt`.
- The public `clk_buf_ctrl(CLK_BUF_CONN, x)` @0xc04d7b70 used by wmt only *records* the request, without touching hardware. The conditions are XO_WCN configured as SW (DT value 1) and bit 1 set in the status word 0xc1053b94 (initial value 3). Nothing in the image writes that word except `clk_buf_ctrl_internal` and the sysfs/debug stores. The init path (`clk_buf_init_pmic_swctrl` @0xc04d91c0) leaves XO_WCN alone when its config is non-zero.
- **Conclusion (strong inference):** the preloader leaves XO_WCN in mode 3 with SRCLKEN_IN3 enabled, and nothing on the stock kernel ever changes it. Mainline has no clock-buffer driver and does not touch DCXO_CW00 or TOP_SPI_CON1 (no hits in `drivers/mfd/mt6397-core.c`, `drivers/regulator/mt6357-regulator.c`, `drivers/clk/mediatek/`). **Nothing to do, but verify** (§12).
- **32 kHz:** wmt imports `rtc_gpio_enable_32k`, but uses it only in `wmt_plat_rtc_ctrl`/`wmt_detect` (pin-table slot 2, reached only on the external-combo path; the SOC path in `wmt_plat_pwr_ctrl` @0x44f0 goes straight to `mtk_wcn_consys_hw_pwr_on`). The SOC CONSYS gets 32 kHz internally. **No mainline action.**
- **SPM POWERON_CONFIG_EN (SPM+0x000 = 0x0b160001):** neither wmt_drv nor the stock kernel writes it. No literal 0x0b16000x and no `movt #0xb16` anywhere in stock_Image. The source has the write commented out under CONFIG_OF (mt6739.c `consys_hw_spm_clk_gating_enable`). The boot firmware must therefore set it; mainline `mtk-pm-domains` does not write it either. Verify (§12).

### 4.4 Mainline mapping of the sequence

| Stock step | Mainline 7.3.6 equivalent |
| :--- | :--- |
| 13a–13g / O2a–O2d (CONN MTCMOS) | `drivers/pmdomain/mediatek/mtk-pm-domains.c` `scpsys_ctl_pwrseq_on/off` + bus protect. The MT8183 CONN entry (`mt8183-pm-domains.h:26–41`: ctl 0x32c, sta 0x180/0x184, `PWR_STATUS_CONN` = BIT(1), sram 0, `BUS_PROT_WR(INFRA, BIT(13)\|BIT(14), 0x2a0, 0x2a4, 0x228)`) is identical. One difference: mainline waits for the bus-protect *clear* ack and stock does not, so use `BUS_PROT_WR_IGN(...)` to match. **Missing:** MT6739 SoC data, binding header, `CONFIG_MTK_SCPSYS_PM_DOMAINS` (off in `solis_defconfig:237`). Define only CONN, so that genpd's unused-domain power-off never touches MD1/MFG/DIS. |
| 11 / 20 (MCU reset) | `drivers/watchdog/mtk_wdt.c` `toprgu_reset_update` does exactly `readl(SWSYSRST) ±BIT(id) \| 0x88000000` (lines 163–188). **Missing:** `mt6739_data` (line 100) has no `toprgu_sw_rst_num`; the watchdog node has no `#reset-cells`. Add `.toprgu_sw_rst_num = 13` (at least) and `#define MT6739_TOPRGU_CONN_SW_RST 12`. |
| P5 (EMI remap) | `syscon_regmap_lookup_by_phandle(np,"mediatek,infracfg")`, then `regmap_update_bits(map, 0x380, 0x3fff, (base>>21)\|BIT(13))`. The infracfg node is already a syscon (`mt6739.dtsi:119–120`). Writing with a mask, not an OR, is safer if the register is not 0 at entry. |
| 1–10, O4 (rails) | `mt6357-regulator` (§5) plus six direct writes through the pwrap regmap (`dev_get_regmap(&pwrap_pdev->dev, NULL)`; the regmap is created in `mtk-pmic-wrap.c:2614`, and `mt6397-core.c:369` uses the same one). |
| 16, 18 | plain MMIO on reg[0]. Note: reg[1] (TOPRGU) and reg[2] (INFRACFG_AO) overlap ranges claimed by `mtk_wdt` and `clk-mt6739`. The port must use `of_iomap`/`devm_ioremap`, never `devm_ioremap_resource`, or switch to the reset controller and syscon above. |

---

## 5. Regulators

| Rail | Stock state with Wi-Fi up (`live/regulator_summary.txt`) | Used for | Mainline `mt6357-regulator` |
| :--- | :--- | :--- | :--- |
| vcn18 | use 1, 1800 mV, consumer 18070000.consys (lines 39–40) | CONSYS/MT6625 1.8 V, **always while CONSYS is on** | `ldo-vcn18`, fixed 1.8 V, enable `MT6357_LDO_VCN18_CON0` 0x1a58 bit0 (`mt6357-regulator.c:397`) |
| vcn33_bt | use 1, 3300 mV (lines 30–31) | **switched on with VCN18 in every power-on, Wi-Fi-only included** (§4.2 step 4) | `ldo-vcn33-bt`, enable `LDO_VCN33_CON0_0` 0x1b1c bit0, vsel `VCN33_ANA_CON0` 0x1c1c [9:8], table {–, 3.3, 3.4, 3.5 V} (lines 360–361) |
| vcn33_wifi | use 1, 3300 mV (lines 33–34) | Wi-Fi function only (wlan probe/remove) | `ldo-vcn33-wifi`, enable `LDO_VCN33_CON0_1` 0x1b2a bit0, same vsel register (lines 362–363) |
| vcn28 | **use 0**, 2800 mV (lines 36–37) | co-clock: only briefly at power-on for efuse; also FM/GPS | `ldo-vcn28`, fixed 2.8 V, enable `LDO_VCN28_CON0` 0x1b88 bit0 (line 398) |

- **At kernel entry:** not determinable offline. No LK string or code path for VCN rails was found (`lk_strings.txt`). §12 lists the check.
- **Stock name matching:** the stock DT has no `*-supply` properties in the consys node. The 4.4 `regulator_get` falls back to matching `regulator-name`. **Mainline has no such fallback**, so the port needs `vcn18-supply`, `vcn28-supply`, `vcn33_bt-supply`, `vcn33_wifi-supply` in the consys node. Supply names are the exact strings passed to `regulator_get` (@0x2348).
- **Constraints:** mainline needs explicit voltage constraints (3.3 V fixed for VCN33, see §11), otherwise `regulator_set_voltage` fails.

**Base-series status:**

- Stage 1 has no pwrap.
- Stage 2 (`mt6739-skyroam-solis-lite-stage2.dts`) enables the pwrap and an `mediatek,mt6357` PMIC with keys and RTC only.
- `mt6397-core.c` (lines 169–175) always adds the `mt6357-regulator` cell, but `CONFIG_REGULATOR_MT6357` is not in `solis_defconfig`, and the DTS has no `regulators` node ("MT6357 regulators: no", PORT_NOTES §4.2).
- `regulator_ignore_unused` is on the forced command line (PORT_NOTES §4.4), so enabling the driver does not switch off unlisted rails.

**PMIC registers written directly** (no regulator-framework equivalent):

| Register | Write | When | Mainline |
| :--- | :--- | :--- | :--- |
| 0x1a5a bit0 (VCN18_SW_OP_EN) | 1 | every VCN18 on/off | regmap write (needed: without it, `EN` may not control the LDO) |
| 0x1a58 bit0 (VCN18_EN) | 1 | on, and before disable | duplicate of the regulator enable bit; optional |
| 0x1b1e bit1 (VCN33_HW0_OP_EN) | 0 at CONSYS on; 1 at Wi-Fi on; 0 at Wi-Fi off | — | regmap write (parity) |
| 0x1b24 bit1 (VCN33_HW0_OP_CFG) | 0 | always | regmap write (parity) |
| 0x1b8a bit1 / 0x1b90 bit1 (VCN28_HW0_OP_EN/CFG) | 0 / 0 (co-clock) | power-on | regmap write (parity) |
| 0x701E / 0x7000 (DCXO_CW15/16, co-clock detect) | backup, write 7, read, restore | `wmt_plat_init` | **do not port**: addresses outside the MT6357 map (`registers.h` ends at 0x2340); force co_clock = 1 |
| 0x78a/0x78c [4:3], 0x44a bit0 | via clkbuf | not exercised on this configuration | none needed (§4.3) |

---

## 6. Clocks and bus gates

| Consumer | Stock clock (DT name) | Live state (`live/clk_summary.txt`) | Base series clock ID |
| :--- | :--- | :--- | :--- |
| BTIF | `infra_btif` ("btifc"), INFRA_AO 0x80/0x84/0x90 bit 31 | line 157: enable 0, prepare 1 (enabled on demand) | `CLK_INFRA_BTIF` 26, plain gate (`clk-mt6739.c:363`) |
| BTIF APDMA, Wi-Fi HIF DMA | `infra_ap_dma` ("apdmac", "wifi-dma"), 0x88/0x8c/0x94 bit 18 | line 149: enable 0, prepare 2 | `CLK_INFRA_AP_DMA` 40 (`clk-mt6739.c:380`); I2C also uses it |
| CONSYS↔PMIC wrapper channel | `infra_pmic_conn`, 0x80/0x84/0x90 bit 3 | line 198: 0/0 in CCF, but never gated by the vendor | `CLK_INFRA_PMIC_CONN` 3, **CLK_IS_CRITICAL** (`clk-mt6739.c:336–338`) |
| CONN power domain | `pg_conn` (scpsys clock 3) | line 213: enable 1 | not a clock in mainline; power domain (§4.4) |
| Wi-Fi HIF block 0x180f0000 | none: lives in the CONN domain | — | — |
| AHB to CONSYS | `consys_ahb_clock_ctrl` is an empty stub on MT6739 (@0x2074) | — | nothing needed |

`clk_ignore_unused` is on the forced command line. No missing clock IDs.

---

## 7. Interrupts

| Line | DT | Live (`live/interrupts.txt`) | Requested by | Name / flags |
| :--- | :--- | :--- | :--- | :--- |
| SPI 233 | consys idx 0, `<0 0xe9 8>` | line 63: `MT_SYSIRQ 233 Level BTIF_WAKEUP_IRQ`, count 4 | wmt `wmt_plat_eirq_ctrl` @0x4b4c (`irq_of_parse_and_map(np,0)`, flags = `interrupts[2]`) | "BTIF_WAKEUP_IRQ", flags 8 = IRQF_TRIGGER_LOW, handler `wmt_plat_bgf_irq_isr`, dev_id NULL |
| SPI 235 | consys idx 1, `<0 0xeb 2>` | absent | nobody | — |
| SPI 234 | wifi, `<0 0xea 8>` | line 47: `AHB_SLAVE_HIF`, count ~60 | wlan `glBusSetIrq` wlan@0x5c23c (`of_find_compatible_node("mediatek,wifi")`, idx 0, flags = `interrupts[2]`) | "AHB_SLAVE_HIF", IRQF_TRIGGER_LOW, handler `HifAhbISR`, dev_id = GlueInfo |
| SPI 112 | btif idx 0 | line 39: "mtk btif irq", count 1 | stock BTIF `_btif_irq_reg` 0xc071274c | flags from DT cell |
| SPI 108 | btif idx 1 | line 40: "mtk btif tx dma irq", ~3900 | BTIF DMA | — |
| SPI 109 | btif idx 2 | line 41: "mtk btif rx dma irq", ~4700 | BTIF DMA | — |
| SPI 144 | emi idx 1 | line 21: mt_emi_mpu, 0 | EMI MPU driver. Port: the shim's violation handler "mtk_emi_mpu", Wi-Fi DTB only (patches 0184-0195, §3) | level low |

- Mainline writes these as `<GIC_SPI n IRQ_TYPE_LEVEL_LOW>`. The root `interrupt-parent = <&sysirq>` in `mt6739.dtsi` inverts polarity as on stock.
- The vendor code reads cell [2] raw and passes it to `request_irq`: 8 = IRQF_TRIGGER_LOW, consistent.
- SPI 233 is required for STP power saving (CONSYS wakes the AP or BTIF through it).

---

## 8. Wi-Fi HIF specifics (`wlan_drv_gen2.ko`)

- **Binding:** platform driver with `of_match` {"mediatek,wifi" data 0, "mediatek,mt7623-wifi" data 0x7623} (`.rodata` 0x6204; `analysis-soc/ko_ofmatch.py`). Probe `HifAhbPltmProbe` only registers with WMT (`mtk_wcn_wmt_wlan_reg`). The real probe runs when WMT turns the Wi-Fi function on.
- **Register windows** (`glSetHifInfo` wlan@0x5be78), all **hardcoded** `ioremap`; DT `reg` is ignored:

| Address / size | Use |
| :--- | :--- |
| 0x180f0000 / 0x5c | HIF registers. +0x0 low 16 bits = HW ID, used when match data is 0 (0x699 maps to chip 0x6755 in this driver); +0x4 interrupt ack; +0x14/+0x58 DMA enhance mode |
| 0x18070000 / 0x200 | CONN MCU, read-only: +0x8 chip ID, +0x160 CPUPCR (debug prints) |
| 0x18090000 / 0x10100 | only `kalGetAPMCUMen` (debug memory dump) |

- **DMA:**
  - `HifPdmaInit` wlan@0x5db94 ioremaps the **AP DMA Wi-Fi channel at 0x11000080/0x80**, hardcoded.
  - It calls `dma_supported(dev, 0xF_FFFFFFFF)` and sets a 36-bit mask.
  - It enables the "wifi-dma" clock around transfers (`HifPdmaClockCtrl` wlan@0x5da2c).
  - Channel registers (`HifPdmaConfig` wlan@0x5d5b4, `HifPdmaStart/Stop/Reset`):

    | Offset | Register |
    | :--- | :--- |
    | +0x00 | INT_FLAG (bit0 acked by writing 0) |
    | +0x04 | INT_EN |
    | +0x08 | EN |
    | +0x0c | RST (1 = warm, 2 = hard, then `udelay(1000)`, then 0) |
    | +0x18 | CON |
    | +0x1c | SRC |
    | +0x20 | DST |
    | +0x24 | LEN (20 bits) |
    | +0x54 / +0x58 | SRC2 / DST2 (written 0) |

  - Buffers use **streaming** DMA (`dma_map_page`/`unmap_page` through `arm_dma_ops` +0x10/+0x14 in `kalDevPortRead/Write`), not coherent pools.
  - The engine is programmed directly by wlan, so **no mainline DMA driver is needed**. It does not conflict with `mtk-uart-apdma` (not enabled; it would use UART channels).
- **MPU region 21** is programmed here (§3).
- **Own power control:** only `mtk_wcn_consys_hw_wifi_paldo_ctrl` (VCN33_WIFI, §4.2). No GPIO or pin control at all.
  - No antenna-select, LNA or FEM GPIO is driven by wlan or by wmt for Wi-Fi.
  - The only GPIO wmt drives is the GPS LNA on GPIO118.
  - `coex_wmt_ant_mode=1` (WMT_SOC.cfg) is sent to firmware.
  - The RF pins are hardware functions muxed by the bootloader (§1.3).

---

## 9. MediaTek-only kernel services used by the stack

Imports were taken from `nm -u` on each module (listings `analysis-soc/*.nm.txt`). Providers were checked in `stock_kallsyms.txt` (text only) and in `wmt_chrdev_wifi.ko`, which exports `wifi_reset_start/end` and `register_set_p2p_mode_handler`.

| Service (symbols) | Used by | Essential for STA/AP? | Minimal replacement |
| :--- | :--- | :--- | :--- |
| **BTIF** (`mtk_wcn_btif_open/close/write/rx_cb_register/wakeup_consys/dpidle_ctrl/loopback_ctrl/dbg_ctrl/parser_wmt_evt`) | wmt (STP transport for every WMT command, including Wi-Fi on/off and firmware patch) | **Yes** | Port the vendor BTIF driver (built into stock: 0xc07117d4–0xc0719f28; GPL source in moto-kernel-mtk-mt6739-poa `drivers/misc/mediatek/btif`, BPI-R2 tree). It needs the DT in §11, the clocks `btifc`/`apdmac`, SPI 112/108/109, and its own APDMA virtual-FIFO channel code. dpidle hooks become no-ops. |
| CONSYS power glue (`clk "conn"`, regulators, EMI globals `gConEmiPhyBase/gConEmiSize`) | wmt, wlan | **Yes** | §2, §4.4, §5 |
| PMIC register API (`connectivity_export_pmic_set_register_value/config_interface/read_interface`) | wmt | Yes (VCN18 SW_OP_EN); others for parity | Shim that maps the six field IDs (table in §4.2) to `regmap_update_bits` on the pwrap regmap; drop the 0x701E/0x7000 co-clock detect |
| Clock buffer (`connectivity_export_clk_buf_ctrl`) | wmt | No (no-op on stock in this configuration) | Stub returning 0 |
| EMI MPU (`emi_mpu_set_region_protection`) | wmt, wlan | No (protection only) | `arm_smccc_smc(0x82000209, ...)` with the checks of §3; done by the port with patches 0184-0195 when `emi_mpu` is 1 or 2 (§3) |
| RTC 32k (`rtc_gpio_enable_32k`) | wmt combo path only | No | Stub |
| conn_md bridge (`mtk_conn_md_bridge_reg/unreg/send_msg`) | wmt (LTE IDC coexistence with the modem; `CONFIG_MTK_CONN_MD=y`) | No | Stub returning 0 (no modem stack on mainline) |
| Combo/build-in adapter (`wmt_export_platform_bridge_register/unregister`, `wmt_export_mtk_wcn_cmb_sdio_disable_eirq`, `wmt_export_mtk_wcn_sdio_irq_flag_set`, `mtk_wcn_cmb_sdio_pm_cb/_data`, `wifi_irq`, `connectivity_export_mmc_io_rw_direct`, `sdio_*`) | wmt SDIO/external-combo paths | No | Stubs; compile out the SDIO HIF (otherwise wmt needs `CONFIG_MMC` for `sdio_*`) |
| SPM / CPU boost (`spm_resource_req`, `mt_ppm_sysboost_freq`; wmt `connectivity_export_spm_resource_req`) | wlan `kalBoostCpu` | No: mainline has no SPM deep idle on MT6739 to protect against | Stubs |
| Thermal query | wmt provides it (`wmt_plat_thermal_ctrl_cb_reg`); the firmware measures, temperature arrives over WMT | No | Nothing needed |
| Wakelocks (`wakeup_source_add/prepare/drop/remove`, `__pm_stay_awake/__pm_relax`) | wmt, wlan | No (`CONFIG_SUSPEND` off) | `wakeup_source_register()` + `__pm_stay_awake`; `prepare/drop` no longer exist in 7.3 |
| AEE (`aee_kernel_warning_api`, `aee_kernel_dal_api`, `aed_combo_exception_api`) | wmt, wlan | No | `pr_err` + `dump_stack` stubs |
| Debug exports (`connectivity_export_show_stack`, `connectivity_export_dump_thread_state`, `connectivity_export_tracing_record_cmdline`, `set_logtoomuch_enable`) | wmt, wlan | No | Stubs |
| fb/earlysuspend (`fb_register_client/unregister`) | wmt, wlan | No | Mainline stubs it to 0 without `CONFIG_FB_NOTIFY` (`include/linux/fb.h:155–168`) |
| `kallsyms_lookup_name` | wlan MET profiling (`kalMetProfilingStart/Finish`) | No | Not exported since 5.7: compile MET out |
| Boot-mode queries | none imported | — | — |

---

## 10. Gap table

| Dependency | Stock mechanism | Mainline 7.3.6 + base series | Proposed solution | Effort | Confidence |
| :--- | :--- | :--- | :--- | :--- | :--- |
| EMI reservation 0x77800000 | dynamic reserved-memory + `RESERVEDMEM_OF_DECLARE` → `gConEmiPhyBase` | absent; region is System RAM | static `no-map` node + `memory-region` + `of_reserved_mem_lookup` in consys probe | S | High |
| EMI remap | INFRACFG_AO+0x380 \|= base>>21 \| BIT13 | infracfg syscon exists | regmap write in consys probe | S | High |
| EMI MPU regions 21/22/23 | SMC 0x82000209 via kernel `emi_mpu` (23 at boot, 22 at wmt probe, 21 at Wi-Fi start) | none | not needed for function; with patches 0184-0195 the port programs 22 and then 21 at the wmt probe with `emi_mpu` 1 or 2 (21 only verified at the Wi-Fi start), and a D2-only region 23 after them with 2; the default 0 programs none (§3) | S | High for the SMC path; the domain map and overlap rule are inferred (§3) |
| CONN power domain | stock clk pg `pg_conn` → `spm_mtcmos_ctrl_conn` | `mtk-pm-domains` supports the identical MT8183 domain; no MT6739 data; `MTK_SCPSYS_PM_DOMAINS` off | add `mt6739-pm-domains.h` (CONN only, `BUS_PROT_WR_IGN`), binding header, SPM syscon node; port replaces `clk "conn"` with `pm_runtime_get_sync` | M | High |
| SPM POWERON_CONFIG_EN | set by boot firmware (no kernel write) | same | verify; optionally write 0x0b160001 if bit 0 is clear | S | Medium |
| CONN MCU reset | TOPRGU+0x18 bit 12, key 0x88 | `mtk_wdt` reset controller, MT6739 `toprgu_sw_rst_num` missing | add `rst_num` + binding define + `#reset-cells`; port uses `reset_control_assert/deassert` | S | High |
| Chip-ID poll / ACR | MMIO 0x18070008 / 0x18070110 | — | keep vendor code (`of_iomap` reg[0]); fail on timeout | S | High |
| Rails VCN18/28/33_BT/33_WIFI | vendor mt_pmic regulators by name | `mt6357-regulator` covers all 4; not built; no DT node; pwrap only in stage 2 | enable `REGULATOR_MT6357`, add regulators node and supplies (§11) | S | High |
| PMIC op-mode bits (6 writes) | `pmic_set_register_value` | none | small shim through the pwrap regmap | S | High |
| 26 MHz XO_WCN | PMIC DCXO buffer, preloader state, no stock write | untouched | nothing; verify | — | Medium |
| RF pins GPIO142–153 | bootloader mux mode 1 | pinctrl only in stage 2, does not change modes | leave alone (optional explicit pinmux) | S | Medium |
| BTIF transport | built-in vendor driver | none | port vendor BTIF (DT §11) | L | High (resources), Medium (effort) |
| Wi-Fi HIF + APDMA channel | wlan hardcoded MMIO + streaming DMA | clock `CLK_INFRA_AP_DMA` exists | keep (optionally move addresses to DT) | S | High |
| IRQs 233/234/112/108/109 | DT | sysirq + GIC present | DT entries (§11) | S | High |
| cfg80211 | — | `CONFIG_WIRELESS`/`WLAN` off (`solis_defconfig:114,142`) | enable cfg80211 (other worker) | S | High |
| MediaTek service stubs (§9) | in-kernel MTK code | none | one "connectivity adapter" module with stubs | M | High |

---

## 11. Proposed mainline DT fragment

This is consistent with what the vendor code parses:

| Property | Read by |
| :--- | :--- |
| `reg` idx 0..3 | `of_iomap`, @0x2234 |
| `interrupts` cell [2] | `of_property_read_u32_array(np,"interrupts",3)`, @0x2a0c |
| `clock-names "conn"` | @0x2ac0 (replaced by `power-domains` in the port) |
| supplies | `regulator_get` names, @0x2364–0x23dc |
| `pinctrl-1`/`pins_cmd_dat`/`pins` | @0x59bc–0x59e4 (optional) |
| wifi `interrupts` | wlan@0x5c2e8 |
| wifi `"wifi-dma"` | wlan@0x5bf98 |
| btif `reg` u32 idx 1/5/9 and 9-cell `interrupts` | 0xc0719158 / 0xc0717688 / 0xc07177d8 |
| btif `btifc`/`apdmac` | 0xc0719280 / 0xc07192e4 |

New properties for the port (not read by the stock binaries) are marked `/* port */`. Raw values are used because the base series has no MT6739 pinfunc or power binding headers yet.

```dts
/* add to mt6739-skyroam-solis-lite(-stage2).dts; requires pwrap/pmic from stage 2 */
/ {
	reserved-memory {
		consys_mem: consys@77800000 {
			compatible = "mediatek,consys-reserve-memory";	/* stock name */
			reg = <0 0x77800000 0 0x200000>;
			no-map;						/* mandatory, see section 2 */
		};
	};
};

&watchdog {
	#reset-cells = <1>;					/* port: mt6739_data.toprgu_sw_rst_num >= 13 */
};

&soc {
	spm: syscon@10006000 {					/* port: SPM as syscon parent of the PD */
		compatible = "mediatek,mt6739-scpsys", "syscon", "simple-mfd";
		reg = <0 0x10006000 0 0x1000>;

		scpsys: power-controller {
			compatible = "mediatek,mt6739-power-controller";
			#address-cells = <1>;
			#size-cells = <0>;
			#power-domain-cells = <1>;

			/* CONN: ctl 0x32c, sta 0x180/0x184 bit1, bus prot 0x2a0/0x2a4/0x228 mask 0x6000 */
			pd_conn: power-domain@0 {			/* MT6739_POWER_DOMAIN_CONN = 0 */
				reg = <0>;
				mediatek,infracfg = <&infracfg>;
				#power-domain-cells = <0>;
			};
		};
	};

	consys: consys@18070000 {
		compatible = "mediatek,mt6739-consys";
		reg = <0 0x18070000 0 0x200>,		/* 0: CONN MCU cfg (chip id 0x8, ACR 0x110, CPUPCR 0x160) */
		      <0 0x10007000 0 0x100>,		/* 1: TOPRGU (SWSYSRST 0x18), shared with watchdog */
		      <0 0x10000000 0 0x2000>,		/* 2: TOPCKGEN+INFRACFG_AO (remap 0x1380, OSC_EN 0x1f00) */
		      <0 0x10006000 0 0x1000>;		/* 3: SPM (debug reads only) */
		interrupts = <GIC_SPI 233 IRQ_TYPE_LEVEL_LOW>,	/* BGF / BTIF_WAKEUP_IRQ (used) */
			     <GIC_SPI 235 IRQ_TYPE_EDGE_FALLING>;	/* unused by stock */
		power-domains = <&scpsys 0>;		/* port: replaces clocks = <&scpsys 3>, "conn" */
		resets = <&watchdog 12>;		/* port: CONN MCU SW reset, TOPRGU bit 12 */
		reset-names = "conn";
		memory-region = <&consys_mem>;		/* port */
		mediatek,infracfg = <&infracfg>;	/* port: EMI remap via syscon */
		mediatek,pmic = <&pmic>;		/* port: regmap for op-mode bits */
		vcn18-supply = <&mt6357_vcn18>;
		vcn28-supply = <&mt6357_vcn28>;
		vcn33_bt-supply = <&mt6357_vcn33_bt>;
		vcn33_wifi-supply = <&mt6357_vcn33_wifi>;
		/* optional, keeps bootloader mux explicit: GPIO142..153 function 1 (F2W/WB_*) */
		/* pinctrl-names = "default"; pinctrl-0 = <&consys_rf_pins>; */
	};

	wifi@180f0000 {
		compatible = "mediatek,wifi";
		reg = <0 0x180f0000 0 0x5c>;		/* informative: wlan hardcodes it */
		interrupts = <GIC_SPI 234 IRQ_TYPE_LEVEL_LOW>;
		clocks = <&infracfg CLK_INFRA_AP_DMA>;
		clock-names = "wifi-dma";
		power-domains = <&scpsys 0>;		/* port (optional): HIF lives in CONN */
	};

	btif@1100c000 {
		compatible = "mediatek,btif";
		reg = <0 0x1100c000 0 0x1000>,		/* BTIF   (u32 index 1 read as phys) */
		      <0 0x11000600 0 0x80>,		/* TX DMA (u32 index 5) */
		      <0 0x11000680 0 0x80>;		/* RX DMA (u32 index 9) */
		interrupts = <GIC_SPI 112 IRQ_TYPE_LEVEL_LOW>,
			     <GIC_SPI 108 IRQ_TYPE_LEVEL_LOW>,
			     <GIC_SPI 109 IRQ_TYPE_LEVEL_LOW>;
		clocks = <&infracfg CLK_INFRA_BTIF>, <&infracfg CLK_INFRA_AP_DMA>;
		clock-names = "btifc", "apdmac";
	};
};

&pwrap {
	pmic: pmic {						/* add the label to the stage-2 node */
		regulators {
			mt6357_vcn18: ldo-vcn18 {
				regulator-name = "vcn18";
				regulator-min-microvolt = <1800000>;
				regulator-max-microvolt = <1800000>;
				regulator-enable-ramp-delay = <264>;
			};
			mt6357_vcn28: ldo-vcn28 {
				regulator-name = "vcn28";
				regulator-min-microvolt = <2800000>;
				regulator-max-microvolt = <2800000>;
				regulator-enable-ramp-delay = <264>;
			};
			mt6357_vcn33_bt: ldo-vcn33-bt {
				regulator-name = "vcn33_bt";
				regulator-min-microvolt = <3300000>;
				regulator-max-microvolt = <3300000>;
				regulator-enable-ramp-delay = <264>;
			};
			mt6357_vcn33_wifi: ldo-vcn33-wifi {
				regulator-name = "vcn33_wifi";
				regulator-min-microvolt = <3300000>;
				regulator-max-microvolt = <3300000>;
				regulator-enable-ramp-delay = <264>;
			};
		};
	};
};
```

Notes:

- No `regulator-always-on`: the CONSYS driver owns these rails.
- The 264 µs ramp is the stock DT value.
- VCN33_BT and VCN33_WIFI share the vsel field 0x1c1c [9:8]. Both request 3.3 V, so they cannot conflict.

---

## 12. Must be re-verified on hardware

### On the stock system (read-only)

Register reads use the stock `/proc/clkdbg` command interface (`reg_read`; strings at stock_Image clkdbg table) and the MT6357 `pmic_access` attribute: writing a single address only triggers a read, see the "read PMU reg" string. Find the attribute with `find /sys -name pmic_access`. Example:

```
echo "reg_read 0x10006000" > /proc/clkdbg; cat /proc/clkdbg
echo 0x1a5a > <path>/pmic_access; cat <path>/pmic_access
```

Run each check with Wi-Fi **up**, then with Wi-Fi **down** (`svc wifi disable`; that is a state change of the stock OS, not of hardware registers).

| # | Check | Expected |
| :-- | :-- | :-- |
| 1 | SPM 0x10006000 (POWERON_CONFIG_EN) | 0x0b160001 (bit 0 set by firmware) |
| 2 | SPM 0x1000632c / 0x10006180 / 0x10006184 | up: ctl bits[4:0] = 0b01101 (RST_B, PWR_ON, PWR_ON_2ND set; ISO and CLK_DIS clear), status bit 1 set in both; down: bits[4:0] = 0b10010 (ISO+CLK_DIS), status bit 1 clear. Also note bits 8–15 (SRAM PDN/ACK, not touched by stock code). |
| 3 | INFRACFG_AO 0x10001380 | 0x000023bc (confirms the field and that nothing else is set) |
| 4 | INFRACFG_AO 0x10001228 & 0x6000 | 0 when up, 0x6000 when down |
| 5 | TOPRGU 0x10007018 | bit 12 = 0 while running (also shows the readback format of the key byte) |
| 6 | 0x18070008, 0x18070110 (only while up) | 0x00000699; bit 18 set |
| 7 | PMIC 0x1a58, 0x1a5a, 0x1b1c, 0x1b2a, 0x1b1e, 0x1b24, 0x1b88, 0x1b8a, 0x1b90, 0x1c1c | `OP_EN`/`OP_CFG`/`EN` bits as in §4.2, vsel [9:8] = 1. **Also capture them right after boot before Wi-Fi starts**: this answers "what LK leaves on". |
| 8 | PMIC 0x788 (DCXO_CW00) bits [5:3], 0x44a bit 0 | expected `XO_EXTBUF2_MODE` = 3, `RG_SRCLKEN_IN3_EN` = 1, permanently. Confirms the §4.3 inference. `cat` the clkbuf `clk_buf_ctrl` sysfs node (`find /sys -name clk_buf_ctrl`) for the driver's view. |
| 9 | EMI MPU: `cat` the emi_mpu `mpu_config` attribute (`find /sys -name mpu_config`) | R23 over all DRAM (APC 0xba8b68) from boot, R22 from the wmt probe, R21 only after the first Wi-Fi start, R07..R20 as in §3 (LK). An earlier version expected "no region covering 0x77800000" before Wi-Fi; that was wrong, region 23 covers it. |
| 10 | Clean early `dmesg` right after boot: `dmesg \| grep -E "CONNADP\|PHY layout\|consys"` | `reserve_memory_consys_fn: … base: 0x77800000, size: 0x200000`. The pstore copy is bit-flipped. |
| 11 | `cat /sys/kernel/debug/clk/clk_summary`, `/proc/interrupts` with Wi-Fi off | `pg_conn` 0; IRQ 233 freed |
| 12 | pinmux of GPIO142–153 right after boot, before wmt starts (`mt_gpio` node in gpio_state.txt) | mode 1 already set by the bootloader |
| 13 | wlan dmesg line `[WiFi/HIF] ChipID=0x…` | 0x6755 (HIF+0 low 16 bits = 0x0699) |

### On the first mainline boot with the glue (before turning Wi-Fi on)

Read the same registers through debugfs/regmap: items 1–3, 5, 7, 8 and 12. Then power on and confirm that the chip-ID poll returns 0x699 within 10 tries.

The EMI MPU table (item 9) is read on mainline with `cat /sys/module/mtk_wcn_mainline/parameters/emi_mpu_state` (patches 0184-0195, in every mode; plan in WIFI_PORT_NOTES §10.3).

---

## 13. Verified vs inferred

| Item | Status | Basis |
| :--- | :--- | :--- |
| reg map of the consys node and the meaning of each index | **Verified** | `consys_read_reg_from_dts` log strings; source |
| CONN MTCMOS bit sequence, offsets, polls, bus-protect regs and mask | **Verified** | disassembly of `spm_mtcmos_ctrl_conn` / `spm_topaxi_protect_ready1`; scpsys reg order from DT + `mt_scpsys_init`; mt6739.h `CONSYS_TOP1_PWR_CTRL` 0x32c, ACK 0x180/0x184, PROT mask BIT(13)\|BIT(14) |
| Equivalence with mainline MT8183 CONN domain | **Verified** (code comparison); hardware not tested | `mt8183-pm-domains.h:26–41`, `mtk-pm-domains.c:478–520` |
| TOPRGU bit 12 / key 0x88; order relative to power-on and chip-ID poll | **Verified** | @0x28b4, @0x5ba4; source |
| Chip ID 0x699, retry 10× / 20 ms, ACR bit 18 | **Verified** | @0x2640, @0x2204; source; boot log line 896 |
| udelay 150 / 10, msleep 20 | **Verified** | constants ÷ 322122 (HZ=300; 15 kernel literals of 322122); source |
| PMIC field IDs → registers / bits | **Verified** | stock `pmu_flags_table` + accessor scan; source names; mainline `registers.h` offsets |
| Co-clock mode = 1 on this board | **Inferred (strong)** | WMT_SOC.cfg, `wmt_plat_init` logic, vcn28 use 0. That conf byte +0x103 is `co_clock_flag` was not traced through the parser (software worker). |
| `clk_buf_ctrl(CONN)` is a no-op here; XO_WCN on from the preloader | **Inferred** | stock `clk_buf_ctrl` / `clk_buf_init_pmic_swctrl` logic; runtime flag value not observed |
| SPM POWERON_CONFIG_EN set by firmware | **Inferred** | no kernel or module writer found |
| EMI address 0x77800000 | **Verified** (with bit-flip caveat) | DT allocation constraints + LK mblocks + pstore line 7 + PORT_NOTES §3.5 |
| EMI remap formula and register | **Verified** | @0x2838; source (binary drops the redundant `& 0x1fff`) |
| EMI MPU regions 21/22/23: values, call sites and SMC path; ATF handler order (lock before range check, -3/-4) | **Verified** | wmt, wlan, stock kernel, ATF disassembly; source macro for region 22 (§3) |
| LK programs regions 7..20 (all forbid D2) on a normal boot; ATF programs nothing at boot | **Verified** | LK and ATF disassembly; two LK console logs (§3) |
| Regions 0..5 at kernel entry (preloader) | **Unknown** | not analysed; read on the device (`emi_mpu_state`) |
| No region over the CONSYS window before the kernel; regions 21..23 empty at entry | **Inferred** | nothing found that programs them; not yet read on the device |
| Uncovered addresses unrestricted; MPU not needed for function | **Verified** for D0 and CONSYS by live port runs | assumes the preloader left nothing there |
| Overlap rule "lower region number wins" | **Inferred** | stock 23-vs-22/21 nesting, LK 7..17 inside 18, public MT8192 TF-A (§3) |
| CONSYS = D2; no AP-side DMA master in D2 | **Inferred (strong)** | stock ran everything under a D2-forbidden region 23; the port has run on reclaimed memory under LK region 18 since Rev 24. The master-to-domain map itself (preloader) is not provable. |
| All-zero region inert; region registers survive a reset; hardware response to a violation; meaning of EMI_MPU+0x004 | **Unknown** | §3 |
| Contents of the first 512 KiB (CONN private) | **Inferred** | region-21 permissions; never mapped by the AP |
| Regulators needed and states | **Verified** | regulator_summary + disassembly. VCN33_BT is always on with CONSYS: verified in code. |
| Rail state at kernel entry | **Unknown** | §12 item 7 |
| RF pins bootloader-muxed | **Verified** (live state + no kernel claim) | gpio_state.txt |
| Wi-Fi HIF addresses hardcoded; APDMA channel layout; streaming DMA | **Verified** | `glSetHifInfo`, `HifPdma*` |
| IRQ names, flags, usage | **Verified** | disassembly + interrupts.txt |
| BTIF DT parsing (indices) | **Verified** | stock kernel disassembly |
| SPI 235 unused | **Verified** for these binaries | no request site; absent from interrupts.txt |

**Source vs binary differences** (o1 snapshot `mt6739.c` against the stock wmt_drv.ko):

- remap: source masks `(base>>21) & 0x1FFF`; the binary omits the mask (no effect for 32-bit addresses);
- `wifi_vcn33_ctrl`: the source calls `mtk_wcn_consys_hw_bt_paldo_ctrl()` under `CONSYS_BT_WIFI_SHARE_V33`, which is 0 here; the binary has no such call, consistent;
- the `MT6351_*` lines in the source are compiled out (MT6357 build).

No functional difference was found.

---

## 14. Files created

- `wifi7/phase1/02-soc-dependencies.md`: this report.
- `wifi7/phase1/dt/`: verbatim stock DT extracts, each with source and line-range header:
  - `consys.dtsi`, `wifi-hif.dtsi`, `btif-apdma.dtsi`, `reserved-memory-consys.dtsi`;
  - `consys-pinctrl.dtsi`, `vcn-regulators.dtsi`, `clock-power-providers.dtsi`, `emi-pwrap-clkbuf.dtsi`.
- `wifi7/phase1/analysis-soc/`:
  - disassembly with relocations and annotated strings:
    - `wmt_drv.dis.txt` / `.ann.txt`, `wlan_drv_gen2.dis.txt` / `.ann.txt`, `wmt_chrdev_wifi.dis.txt` / `.ann.txt`;
    - `*.nm.txt`, `*.sections.txt`, `wmt_drv.relocs.txt`;
  - stock kernel listings:
    - `stock_spm_mtcmos_ctrl_conn.dis.txt`, `stock_clk_pg.dis.txt`;
    - `stock_emi_mpu_consys_exports.dis.txt`, `stock_pmic_api.dis.txt`;
    - `stock_clkbuf.dis.txt`, `stock_clkbuf_init.dis.txt`, `stock_clkbuf_misc.dis.txt`;
    - `stock_btif_hal.dis.txt`;
  - ATF listings: `atf_plat_sip_handler.dis.txt`, `atf_emimpu_handlers.dis.txt`;
  - PMIC tables: `pmic_fields_consys.txt`, `pmic_fields_clkbuf.txt`;
  - scripts:
    - `annotate_ko.py` (string annotation of `objdump -dr`), `ko_ofmatch.py` (of_device_id tables in .ko);
    - `stock_mem.py` (words, strings and the pg table of stock_Image), `pmic_accessor_map.py` (MT6357 field names);
    - `dt_extract.py`;
    - copies of `kdis.py`, `kallsyms4.py`, `stock_clk_dump.py`, plus `kd`, `atfx.py`, `lkx.py`, adapted to absolute input paths and a local venv;
  - `venv/` (capstone, pyelftools).
