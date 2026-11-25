# 03: Reference sources for the MT6739 CONSYS / MT6625LN Wi-Fi port

Date: 2026-11-24. Author: reference-source scout (phase 1).
Everything below comes from files under `wifi7/ref/` and from the read-only stock artefacts.
Every number was produced by `wifi7/ref/tools/run_measurements.sh`. Its full output is in
`wifi7/ref/tools/measurements.txt`.

## 0. Verdict

**YES, there is a credible porting base, and it is the exact MediaTek code the stock modules were built from, not just a sibling.**

MediaTek's own out-of-tree connectivity modules are on GitHub, published by Motorola:
`vendor-mediatek-kernel_modules-connectivity-{common,wlan-core-gen2,wlan-adaptor}`.
The repos carry MediaTek's full internal history (14,511 commits in `common`). Their root snapshot is
`import from mediatek/master to mediatek/alps-mp-o1.mp1`, dated 2018-06-02. It contains
`common_main/platform/mt6739.c`, `wlan/core/gen2/os/linux/{plat,hif/ahb}/mt6739` and the matching
`wmt_chrdev_wifi.c`. The stock firmware reports `ro.mediatek.version.release=alps-mp-o1.mp1-V1.197_P42`,
i.e. the same MediaTek branch (alps-mp-o1.mp1). Measured against the stock binaries:

| stock module | best source snapshot | stock FUNC symbols found | stock strings found in source | remaining delta |
|---|---|---|---|---|
| wmt_drv.ko (837 funcs) | common@25bdf47d (O1 snapshot) | 834 = 99.6 % (836 = 99.9 % with MT6739 kernel `mt-plat` headers) | 88.6 % | 1 function: `mtk_wcn_consys_hw_efuse_paldo_ctrl`. Source exists in later commit `cde9bd75`. |
| wlan_drv_gen2.ko (1679) | wlan-core-gen2@11c7acf (O1 snapshot) | 1671 = 99.5 % | 90.2 % | 8 functions: 6 are a Skyroam/ODM `customer_specific_tag` procfs add-on, plus `qmDetectRxInvalidEAPOL` and `wlanoidConfigRoaming` |
| wmt_chrdev_wifi.ko (6) | wlan-adaptor@75f01f5 (O1 snapshot) | 6/6 = 100 % | 100 % of source literals are in the .ko | none |
| in-kernel BTIF (128 kallsyms) | Motorola MT6739 kernel 4.4.146 (`android-9-release-poa`) | 128/128 | 83.3 % of source literals in stock Image | none |
| build-in adapter + cmb stub (27) | same | 27/27 | n/a | none |
| conn_md (31) / emi_mpu (9) | same | 31/31, 9/9 | n/a | none |

The CONSYS platform file is **mt6739.c of the O1 snapshot**:

- All 28 functions it defines are in stock `wmt_drv.ko`.
- All 23 stock `consys_*` / `polling_consys*` functions are defined in it.
- The `of_device_id` table of `mtk_wcn_consys_hw.c` is identical to stock: 15 compatibles in the same order.
- Later mt6739.c versions add functions that stock does not have (2 in Pie, 7 in Android 13).

frank-w's BPI-R2 tree is an **older generation** of the same stack. It uses the `conn_soc` layout and the 2012-era
`MT6620_WIFI_DRIVER_V2_3` gen2. Against stock it scores 68 % (wmt_drv), 83 % (gen2), 100 % (chrdev) and 100 % (BTIF).
It is still the best **API forward-port reference for gen2 and BTIF**, because it reaches kernel 6.0.
MediaTek itself forward-ported the **WMT common** driver up to kernel 6.1 (GKI). The commits are in the same Motorola repo,
which changes the plan for WMT: we do not have to do that API work from scratch.

## 1. Stock identity (facts used for matching)

- Build: `ro.mediatek.version.release=alps-mp-o1.mp1-V1.197_P42`, `ro.mediatek.version.branch=alps-trunk-o1.bsp`,
  Android 8.1.0, built 2025-10-29. All modules: `vermagic=4.4.95+ SMP preempt mod_unload modversions ARMv7 p2v8`,
  compiled with `Linaro GCC 6.3-2017.05`.
- Embedded build paths show the source layout:
  `.../obj/ETC/wmt_drv.ko_intermediates/LINKED/common_main/{core,linux}/*.c` and
  `.../wlan_drv_gen2.ko_intermediates/LINKED/{common,mgmt,nic,os/linux/hif/ahb}/*.c`.
  That is the vendor/mediatek/kernel_modules/connectivity layout (`common_main`), **not** frank-w's `conn_soc` layout.
- Stock kernel config: `CONFIG_MTK_COMBO_CHIP="CONSYS_6739"`, `MTK_BTIF=y`, `MTK_CONN_MD=y`, `MTK_EMI_MPU=y`,
  `MTK_COMBO_{BT,GPS,WIFI}=y`, `MTK_FM_CHIP="MT6625_FM"`.
- Symbol counts: wmt_drv 839 FUNC (837 without `init_module`/`cleanup_module`), wlan_drv_gen2 1681, wmt_chrdev_wifi 8.
  Module dependencies: `wlan_drv_gen2` depends on `wmt_drv,wmt_chrdev_wifi`. `wmt_drv` also contains the MT6620/28/30/32 SDIO/UART combo code.
- Version macros are useless as discriminators. Every candidate has `MTK_WMT_DATE "2013/01/20"`, "Consys WMT Driver - v1.0"
  and `NIC_DRIVER_VERSION_STRING "201607271200"` (the last is not even compiled into the binary).
- Device nodes and file names in stock: `stpwmt`, `wmtdetect`, `wmtWifi`, `wlan0`/`p2p%d`, `WMT_SOC.cfg`, `mt66xx_patch_hdr.bin`,
  `WIFI_RAM_CODE_` + chip suffix (gives `WIFI_RAM_CODE_6755`), `/proc/driver/wmt_psm`, `/proc/driver/wmt_aee`.
  The O1 sources contain all of them.
- Firmware: the stock `ROMv2_lm_patch_1_{0,1}_hdr.bin` (build 20181022, platform "1746") and the BPI-R2 ones (20151206, "ALPS")
  carry the same header fields `hw_ver=0x008a sw_ver=0x008a` and patch ids 0x22/0x21. That is the same CONSYS ROMv2 as MT7623
  (verified by hexdump, section 6).
- Stock DT nodes `btif@1100c000` and `consys@18070000` match `arch/arm/boot/dts/mt6739.dts` of the Motorola 4.4 tree exactly:
  same regs, IRQs 112/108/109 and 233/235, clock-names `btifc`/`apdmac` and `conn`, and `consys-reserve-memory` of 2 MiB.

## 2. Candidates

All candidates are on disk under `wifi7/ref/`. Each has a `SOURCE.txt` with URL, ref, full SHA, date and subset.
In the table, "funcs" means the share of stock FUNC symbols that occur as identifiers in the candidate.
"str" is `ko->src / src->ko` (section 3).

| # | dir under `ref/` | origin, ref, commit | vintage | contents | licence | wmt_drv funcs / str | gen2 funcs / str | chrdev funcs / str | in-kernel |
|---|---|---|---|---|---|---|---|---|---|
| A | `moto-kmod-connectivity/{common@25bdf47d,wlan-core-gen2@11c7acf,wlan-adaptor@75f01f5}-o1-snapshot-2018-06-02` | MotorolaMobilityLLC `vendor-mediatek-kernel_modules-connectivity-*`, root commits `25bdf47d3dc3…`, `11c7acf6ce05…`, `75f01f514962…` | MediaTek alps-mp-o1.mp1 import, 2018-06-02, 4.4-era | WMT common + **mt6739.c**, gen2 + **plat/mt6739, hif/ahb/mt6739**, wifi adaptor | GPLv2 text header on 263/263 .c/.h; Android.mk files carry the MTK proprietary header | **99.6 %** (99.9 % with kernel hdrs) / **88.6 / 84.9** | **99.5 %** / **90.2 / 68.2** | **6/6** / 55.8 / **100** | – |
| B | `moto-kmod-connectivity/*@{364afcfd,940a70e,e84d47e}-poa-mt6739-pie-*` | same repos, branch `android-9-release-poa` (Motorola MT6739 product) | alps-p0, 2019-07/10 | same + Pie additions (debug_utility, fw_log, wmt_step) | GPLv2 headers (5 debug_utility files without header) | 99.8 % / 86.9 / 74.4 | 99.5 % / 89.8 / 66.6 | 6/6 / 55.8 / 44.1 | – |
| C | `moto-kmod-connectivity/*@{cc76ec08,ac5fd68,4a794a2}-thas33.31-*` | same repos, branch `android-13-release-thas33.31` (2024-06-11) | alps-t0; common has KERNEL_VERSION checks to 5.15, gen2 to 4.19 | still ships **mt6739.c** and gen2 `plat/mt6739` | GPLv2 | 99.0 % / 84.1 / 70.6 | 99.3 % / 89.1 / 63.4 | 6/6 / 51.2 / 18.8 (rewritten adaptor) | – |
| D | `moto-kmod-connectivity/common@7e965f6c-w1vhs36h-a16-k6.x-noplat-2026-08-07` | branch `android-16-release-w1vhs36h.80-34-2-2-1-5`, "Fix build breaks after kernel update to 6.1.157" | alps-u0/main, kernel 6.1 GKI | WMT common with MediaTek's 5.4/5.10/5.15/6.0/GKI ports; **no** mtXXXX.c | GPLv2 | 96.1 % / 82.2 / 70.8 | – | – | – |
| E | `frankw-bpi-r2-5.15-main` | github.com/frank-w/BPI-Router-Linux (ex BPI-R2-4.14), `5.15-main` @ `27f32fbbe2b8…` (merge v5.15.220, 2026-09-06) | MT7623 BSP (~2015/16) forward-ported; **newest maintained branch that builds it** (CI, defconfig `MTK_COMBO=y`) | `drivers/misc/mediatek/{btif,connectivity/common(conn_soc),connectivity/wlan/gen2}` | btif/common GPLv2 text; **152/161 gen2 files have no licence header** | 68.1 % / 46.6 / 68.9 | 82.8 % / 55.2 / 61.3 | 6/6 / 53.5 / 74.2 | btif 128/128 (81.8 % str); build-in adapter 7/27 |
| F | `frankw-bpi-r2-6.0-mt6625` | same repo, `6.0-mt6625` @ `7a062657c7c0…` (2022-08-23, 6.0-rc1) | newest-API port attempt (WIP) | same | same | 68.0 % / 46.6 / 68.9 | 82.8 % / 55.2 / 61.3 | 6/6 | btif 128/128 |
| G | `frankw-bpi-r2-5.19-main` | same repo, `5.19-main` @ `b7d0d50cc8ac…` (2022-08-01) | newest mainline-version branch that builds it | same (6 files differ from F) | same | ≈F | ≈F | ≈F | ≈F |
| H | `moto-kernel-mtk-mt6739-poa` | MotorolaMobilityLLC/kernel-mtk `android-9-release-poa` @ `04062a2f4f4d…` (2020-03-04) | **MT6739 ARM32, kernel 4.4.146**, `bali_defconfig`/`k39tv1_bsp_defconfig` with `CONSYS_6739` | btif, connectivity (build-in adapters), conn_md, emi_mpu, mt-plat headers, mt6739.dts | GPLv2 text on all 31 files | (mt-plat/mtk_rtc.h supplies the 2 weak `rtc_*` stubs) | – | – | **btif 128/128 (83.3 % str), adapter 27/27, conn_md 31/31, emi_mpu 9/9** |
| I | `moto-kernel-mtk-k419-thas33.31` | kernel-mtk `android-13-release-thas33.31` @ `acd9090501df…` (2024-06-07) | **MT6739 ARM32, kernel 4.19.191** (`k39tv1_bsp_k419_defconfig`, `CONSYS_6739`) | same subset, forward-ported to 4.19 | GPLv2 | – | – | – | btif 128/128 (70.6 % str), adapter 26/27 (`reserve_memory_consys_fn` moved), conn_md 31/31, emi_mpu 9/9 |
| J | `bpi-r2-bsp-userspace-tools` | BPI-SINOVOIP/BPI-R2-bsp `master` @ `591910e127cd…` (2018-10-09) | – | `wmt_loader.c`, `stp_uart_launcher.c`, `wmt_ioctl.h`, `WMT_SOC.cfg` | **unclear**: no header on loader/launcher; `wmt_loopback.c` has the MTK proprietary header | – | – | – | – |

Looked at and not downloaded:

- **Xiaomi `MiCode/MTK_kernel_modules`** (forks: Happynico7504, omajili-manbu). It has the same `common_main` + gen2/gen3/gen4m
  layout, but only for its own SoCs (dandelion-q-oss: mt6765.c; begonia-p-oss: mt6771/mt6785). There is no mt6739.
- **Other Motorola branches** that carry mt6739.c: Pie-9-release-POBS/POES, pie-9.0.0-release-poker, Q-10-release-QOD,
  android-10-release-{QOGS,qof,qol}. They score in between B and C and add nothing.
- **abbradar/mt6625l-wlan-gen2** (8 commits, last 2019-09-01). An out-of-tree gen2 for BPI-R2 OpenWrt. Stale, a subset of E.
- **OpenWrt / Armbian / postmarketOS**: no maintained MT6625L or gen2 forward port found. The BPI forum confirms the
  last community work is frank-w's 5.x/6.0 branches. A forum post says the 6.x port was abandoned.
- **cateajansmedya/android_kernel_mediatek_mt6739** (`android-7.1`) and **fukehan/kernel-4.4** (`ALPS-P0-MP1-TB`): MT6739 kernel
  trees, superseded by H and I, which ship matching defconfigs and come from the same vendor as A–D.
- **Mainline 7.3.6** (`wifi7/src/linux-7.3.6`, grep results):
  - No WMT, STP, CONSYS, gen2 or MT6625 code anywhere.
  - `drivers/net/wireless/mediatek/` has only `mt76` and `mt7601u`.
  - `drivers/bluetooth/btmtk{,sdio,uart}.c`: `btmtkuart` drives MT7622 Bluetooth over a BTIF used as a UART. That is a
    different BT core, not the MT6625 STP protocol.
  - The 8250 binding lists `mediatek,mt7622-btif` / `mediatek,mt7623-btif` / `mediatek,mtk-btif` (BTIF as a plain 16550).
  - MT6739 support present: `clk-mt6739.c` (has `CLK_INFRA_BTIF`, `CLK_INFRA_AP_DMA`, `CLK_INFRA_PMIC_CONN`), `pinctrl-mt6739`,
    pwrap, and `mt6357-regulator` (the VCN18/28/33 supplies).
  - **There is no MT6739 CONN power domain / scpsys**, and `mt6739.dtsi` has no btif or consys node.

### frank-w specifics (asked for)

- Driver location: `drivers/misc/mediatek/{btif,connectivity}` on branches 4.14-main … 5.19-main and 6.0-mt6625.
  It is **absent from every later branch checked**: 6.0-main, 6.0-rc, 6.1-rc, 6.1-main, 6.6-main, 6.12-main, 6.18-main,
  7.0-main and 7.3-main. For each, `drivers/misc/mediatek/Kconfig` returns 404 on raw.githubusercontent and `drivers/misc/Makefile`
  has no `mediatek/` line.
- **5.15-main** is the newest branch that is maintained and still builds it: CI badge, v5.15.220 merged 2026-09-06, defconfig
  `CONFIG_MTK_COMBO=y CONSYS_7623 WIFI=y BT=m`.
- **6.0-mt6625** is the furthest API port (6.0-rc1). The last forum status (2022-08-22) says it still failed on
  `wireless_dev->preset_chandef`. The branch tip has that line commented out. I did not compile it.
- Firmware loading in frank-w:
  - The WMT patch is read with `filp_open`/`kernel_read` (`conn_soc/linux/pri/wmt_dev.c`).
  - Patch names and patch count come from **userspace** via ioctl (`WMT_IOCTL_SET_PATCH_NAME/NUM/INFO`).
  - The gen2 RAM code is loaded by `filp_open("/etc/firmware/" CFG_FW_FILENAME)` with a `request_firmware` fallback.
  - Bring-up still needs the BPI userspace tools: `wmt_loader`, `stp_uart_launcher -p /etc/firmware &`, then
    `echo 1 > /dev/wmtWifi` (STA) or `echo A > /dev/wmtWifi` (AP), per the fw-web.de BPI-R2 wiki.
  - Tool sources are in candidate J (licence unclear).
- The stock/O1 base loads `WMT_SOC.cfg` and the patches with `request_firmware`. It still gets patch names and count from the
  stock userspace `/vendor/bin/wmt_launcher` through the same ioctls ("get patch num from launcher" is in the stock .ko).

## 3. Method

### Measurements

- Tools (mine, in `ref/tools/`):
  - `symoverlap.py`: strips C comments and strings, tokenises identifiers, and finds function definitions with a brace-depth
    heuristic.
  - `strovl.py`: string-literal overlap.
  - `perfile.py`: per-file breakdown.
  - `run_measurements.sh`: driver script. Output is in `measurements.txt` and `perfile_frankw_vs_stock_wmt_drv.txt`.
- Stock symbol lists:
  ```
  readelf -sW X.ko | awk '$4=="FUNC" && $7!="UND"{print $8}' | sed 's/\.\(constprop\|isra\|part\|cold\)\..*//' | sort -u
  readelf -sW X.ko | awk '$7=="UND" && $8!=""{print $8}' | sort -u                     # imports
  awk '{print $3}' kernel7/phase1/stock_kallsyms.txt | grep -i btif …                  # in-kernel lists
  ```
  `stock_kallsyms.txt` is text-only (`CONFIG_KALLSYMS_ALL` is not set). Data imports such as `gConEmiPhyBase`, `gConEmiSize`,
  `mtk_wcn_cmb_sdio_pm_cb/_data` and `wifi_irq` were therefore resolved by grepping the kernel sources, not kallsyms.
- **funcs / ident_hit**: share of stock FUNC symbols that occur as an identifier in the candidate's build set (the primary number).
  - Build set for common: exclude other `platform/mtXXXX.c`, `wmt_plat_stub.c` and `test/`.
  - Build set for gen2: exclude `plat|ahb/mtXXXX` other than mt6739.
  - `def_hit` (stock symbol found as a *definition*) is a lower bound. The parser undercounts gen2, whose `#if/#else` signatures
    unbalance braces.
  - `src_defs_not_in_stock` is inflated by static/inline helpers that the compiler folded. Use it only to compare snapshots
    with each other.
- **str**:
  - `ko->src`: share of the .ko's printable non-identifier strings, with log prefixes like `[WMT-CORE][E]%s(%d):` /
    `[wlan]%s:(AIS INFO)` stripped, that occur in the candidate's concatenated string literals.
  - `src->ko`: share of the candidate's literals (≥16 chars) found in the .ko.
  - `src->ko` drops when a source is newer than the binary.
  - The residual misses in `ko->src` are mostly ASSERT() stringifications and macro-built prefixes, not code differences.
- In-kernel string check: `strovl.py --ko kernel7/phase1/stock_Image` (src->ko only).

### History scan

The best-matching commit in `connectivity-common` was located by measuring 25 commits sampled every 8th along the
191-commit first-parent chain `25bdf47d → 364afcfd`.

- Overlap decreases monotonically with age: `src_defs_not_in_stock` 27.6 % → 43 %, `src->ko` 84.9 % → 74.4 %.
- The root snapshot is therefore the closest code (`ref/.tmp/scan-common.tsv`).
- The one stock-only function was traced with:
  ```
  git log -S mtk_wcn_consys_hw_efuse_paldo_ctrl 25bdf47d..364afcfd
  ```
  The result is `cde9bd754ee1a3579094d2796e68ca14cde540d7` (2018-07-12), "[ALPS03979403] WMT: Set VCN28 HW mode for TCXO".
  It matters here: stock `WMT_SOC.cfg` has `co_clock_flag=1`, and stock has the strings "turn on/off vcn28 for efuse usage
  in co-clock mode".

### Other commands

- Licence audit: first 4 KB of every .c/.h scanned for `SPDX-License-Identifier`, "GNU General Public"/"GPL", and
  "confidential and proprietary|strictly prohibited".
- frank-w branch survey: for each branch, raw.githubusercontent of `drivers/misc/Makefile` and `drivers/misc/mediatek/Kconfig`.
- Motorola repo survey:
  ```
  api.github.com/orgs/MotorolaMobilityLLC/repos          # anonymous, 3 calls
  git ls-remote; partial bare clones
  ```

### Selected figures from `measurements.txt`

```
common@25bdf47d-o1-snapshot   stock_n=837 ident_hit=834 (99.6%) src_defs_not_in_stock=318 (27.6%) | src->ko 84.9% ko->src 88.6%
common@364afcfd-poa (Pie)     stock_n=837 ident_hit=835 (99.8%) src_defs_not_in_stock=630 (43.0%) | src->ko 74.4% ko->src 86.9%
common@cc76ec08-a13           stock_n=837 ident_hit=829 (99.0%)                                    | src->ko 70.6% ko->src 84.1%
common@7e965f6c-a16 (k6.1)    stock_n=837 ident_hit=804 (96.1%)                                    | src->ko 70.8% ko->src 82.2%
frankw-5.15/6.0 common        stock_n=837 ident_hit=570 (68.1%)                                    | src->ko 68.9% ko->src 46.6%
common@25bdf47d + poa mt-plat ident_hit=836 (99.9%)  still missing: mtk_wcn_consys_hw_efuse_paldo_ctrl
mt6739.c@25bdf47d extra_defs: (none)   @364afcfd: consys_emi_coredump_remapping consys_reset_emi_coredump
gen2@11c7acf-o1   stock_n=1679 ident_hit=1671 (99.5%) | src->ko 68.2% ko->src 90.2%
gen2@940a70e-poa  stock_n=1679 ident_hit=1671 (99.5%) | src->ko 66.6% ko->src 89.8%
gen2@ac5fd68-a13  stock_n=1679 ident_hit=1667 (99.3%) | src->ko 63.4% ko->src 89.1%
frankw gen2       stock_n=1679 ident_hit=1390 (82.8%) | src->ko 61.3% ko->src 55.2%
adaptor@75f01f5-o1 6/6, src->ko 27/27 (100%)    frankw wmt_chrdev_wifi.c 6/6, src->ko 74.2%
poa btif 128/128 (83.3% lits in stock Image)  frankw btif 128/128 (81.8%)  k419 btif 128/128 (70.6%)
poa connectivity+mt-plat 27/27, conn_md 31/31, emi_mpu 9/9   frankw build-in adapter 7/27
```

frank-w per-file coverage of stock wmt_drv (`perfile_frankw_vs_stock_wmt_drv.txt`):

- SOC core files: 80–100 %.
- `wmt_ic_66xx`, `hif_sdio`, `stp_sdio`, `stp_uart`, `mtk_wcn_cmb_hw`, `stp_dbg_soc`: 0–8 % (frank-w is SOC-only).
- `platform/mt6739.c`: 3.6 % (frank-w has an MT7623 `mtk_wcn_consys_hw.c` instead).
- Total: 68.4 %.

## 4. Imports of the stock modules and who provides them

The 3 modules import 35 vendor symbols that the kernel must provide. Providers in the Motorola MT6739 4.4 tree (H), file paths
relative to `drivers/misc/mediatek/`:

| import(s) | used by | provider (tree H) | also in I (4.19) | frank-w |
|---|---|---|---|---|
| `mtk_wcn_btif_{open,close,write,rx_cb_register,wakeup_consys,dpidle_ctrl,loopback_ctrl,dbg_ctrl,parser_wmt_evt}` | wmt_drv | `btif/common/mtk_btif_exp.c` (+ mtk_btif.c, btif_plat.c, btif_dma_plat.c) | yes | yes (same driver lineage; 884 changed lines vs H) |
| `connectivity_export_{clk_buf_ctrl,pmic_*,mmc_io_rw_direct,show_stack,dump_thread_state,tracing_record_cmdline}`, `gConEmiPhyBase`, `gConEmiSize` (reserved-mem `mediatek,consys-reserve-memory`) | wmt_drv, gen2 | `connectivity/common/connectivity_build_in_adapter.c` | yes (reserve-mem hook moved) | no |
| `wmt_export_platform_bridge_{register,unregister}`, `wmt_export_mtk_wcn_cmb_sdio_disable_eirq`, `wmt_export_mtk_wcn_sdio_irq_flag_set`, `mtk_wcn_cmb_sdio_pm_cb/_data`, `wifi_irq` | wmt_drv | `connectivity/common/wmt_build_in_adapter.c` | yes | no |
| `mtk_conn_md_bridge_{reg,unreg,send_msg}` | wmt_drv | `conn_md/conn_md_exp.c` | yes | no |
| `emi_mpu_set_region_protection` | wmt_drv, gen2 | `emi_mpu/mt6739/emi_mpu.c`. Goes to ATF via `emi_mpu_smc_set()`. | yes | no |
| `rtc_clock_enable`, `rtc_lpsd_restore_al_mask` (defined *inside* wmt_drv) | – | weak stubs in `include/mt-plat/mtk_rtc.h` | yes | – |
| `aee_kernel_warning_api`, `aee_kernel_dal_api`, `spm_resource_req`, `mt_ppm_sysboost_freq`, `rtc_gpio_enable_32k` | wmt_drv / gen2 | other MTK subsystems (aee, base/power spm and ppm, rtc), not fetched | – | – |

For mainline, the last row's symbols become stubs, or map to the regulator API (MT6357) or the clock API.

Exports *between* modules (no kernel source needed):

- `mtk_wcn_wmt_*`, `wmt_lib_get_fwinfor_from_emi`, `mtk_wcn_consys_hw_wifi_paldo_ctrl`, … go from `wmt_drv` to gen2/adaptor.
- `register_set_p2p_mode_handler`, `wifi_reset_start/end` go from `wmt_chrdev_wifi` to gen2.

## 5. RECOMMENDATION

| component | porting base (code to start from) | MT6739 truth reference | API forward-port reference |
|---|---|---|---|
| **WMT common (wmt_drv) + MT6739 platform** | `moto-kmod-connectivity/common@25bdf47d…` (O1 snapshot) **+ cherry-pick `cde9bd75`** (efuse/VCN28 for TCXO co-clock). Consider dropping the MT66xx combo/SDIO/UART files. | same; `mt6739.c` + `include/mt6739.h` of that snapshot are exactly the stock platform file | **MediaTek's own ports** in `moto-kmod-connectivity/git/connectivity-common.git`: `dc0ccb5b` (kernel-5.4 R porting), `555acc3c` (5.4), `bcf06bcf` (stp_uart_tty_read for 5.10), `06716e18` (5.15), `5f1367ce` (kernel-6.0 build), `e245edf7` (GKI mixed build), `7e965f6c` (6.1.157). Snapshot `common@cc76ec08` shows the same mt6739.c in a ≤5.15 code base. frank-w 6.0-mt6625 `conn_soc` is secondary. |
| **Wi-Fi adaptor (wmt_chrdev_wifi)** | `wlan-adaptor@75f01f5…` (exact match, 1 file) | same | frank-w `conn_soc/linux/pub/wmt_chrdev_wifi.c` (6.0); `wlan-adaptor@4a794a2` |
| **WLAN gen2 (wlan_drv_gen2)** | `wlan-core-gen2@11c7acf…` (O1 snapshot, has `plat/mt6739` and `hif/ahb/mt6739`, explicit GPLv2 headers). Add `wlanoidConfigRoaming` from gen2 history (`5cd6342`, present in Q-10 and thas33.31). Reconstruct `qmDetectRxInvalidEAPOL` from the stock binary. Skip the Skyroam `customer_specific_tag` procfs unless userspace needs it. | same | **frank-w 6.0-mt6625 `wlan/gen2`**: the only cfg80211/netdev/timer/proc port of a gen2 beyond 4.19 (older V2.3 lineage, so changes must be transplanted, not merged). `wlan-core-gen2@ac5fd68` is MediaTek's own port to 4.19. Nothing public beyond 6.0; 6.0 → 7.3 is new work. |
| **BTIF (in-kernel)** | frank-w `6.0-mt6625/drivers/misc/mediatek/btif` (same driver as the MT6739 one, already carries the 4.4→6.0 API work) with the MT6739 deltas re-applied from H: single `mediatek,btif` node with 3 reg / 3 irq, clocks `btifc`/`apdmac`, irq_info[9], plus the `mtk_btif.c` changes. | `moto-kernel-mtk-mt6739-poa/drivers/misc/mediatek/btif` (128/128, closest strings) | frank-w 6.0; `moto-kernel-mtk-k419-thas33.31` btif (4.19) |
| **In-kernel stubs** (connectivity_build_in_adapter, wmt_build_in_adapter, conn_md, emi_mpu, mt-plat headers, reserved memory) | `moto-kernel-mtk-mt6739-poa` (27/27, 31/31, 9/9) | same; DT nodes are identical to stock | `moto-kernel-mtk-k419-thas33.31` (4.19). Most of this becomes thin shims on mainline: PMIC to regulator, clk_buf, AEE/PPM/SPM to no-ops, conn_md to stub. |

Overall API forward-port reference:

- WMT common: MediaTek's own commit series. This is the same code lineage, so the patches should mostly apply.
- gen2 and BTIF: frank-w `6.0-mt6625`, cross-checked against `5.15-main`, which is maintained and builds.
- Mainline 7.3.6 is the final authority for everything after 6.1.

Fallbacks:

1. If the O1 snapshot misbehaves, use the MT6739 Pie product branch `android-9-release-poa` (B; 99.8 % / 99.5 % / 100 %).
   All three components plus the matching 4.4.146 kernel come from that one product.
2. For gen2 only: frank-w gen2 (82.8 %) with the MT6739 `plat/` and `hif/ahb/` bits transplanted from A.
3. For BTIF: mainline `8250_mtk` with `mediatek,mtk-btif`, and STP over a tty line discipline (the `stp_uart.c` path already
   in wmt_drv) instead of the vendor DMA BTIF driver.

## 6. Verified vs assumed

Verified (commands run, on disk):

- Every SHA in the table was resolved with `git rev-parse`/`git log` on the clones.
- All overlap figures.
- Identical `of_device_id` list; mt6739.c function-set match (28/28 and 23/23).
- `cde9bd75` is the origin of the one missing wmt_drv function.
- frank-w branch survey (Kconfig 404 from 6.0-main on); 5.15-main at v5.15.220.
- DT node equality between stock DTB and tree H.
- ROMv2 header fields (hexdump).
- Licence header audit.
- Mainline grep.

Assumed / not verified:

- **Function bodies.** The O1 snapshot dated 2018-06-02 is not byte-identical to the V1.197_P42 code (built 2025). Symbol and
  string evidence shows only a handful of later cherry-picks, but bodies were not compared. Compiling the snapshot with GCC 6
  against tree H headers and diffing function sizes or code against stock would quantify it (not done).
- frank-w 6.0-mt6625 builds on 6.0: not compiled, based only on the forum and the commented-out `preset_chandef`.
- The Motorola "import … alps-mp-o1.mp1" label is taken at face value. The content and identical compatible list support it.

## 7. Open questions / things that change the plan

1. **MediaTek ported WMT common to kernel 6.1 themselves** (commit series in item 5). This reduces WMT effort substantially.
   Gen2 has no public port past 4.19 (MediaTek) / 6.0 (frank-w), so **gen2 is the long pole**.
2. **CONN power domain.** Stock powers CONSYS through CCF clock `conn` = `<&scpsys SCP_SYS_CONN>`, using the
   `CONSYS_PWR_ON_OFF_API_AVAILABLE=1`, `!CONFIG_MTK_CLKMGR` path in mt6739.c. Mainline 7.3.6 has no MT6739 scpsys or CONN
   domain. Options:
   - add a pmdomain;
   - set `CONSYS_PWR_ON_OFF_API_AVAILABLE=0` to use the raw SPM register sequence already present in mt6739.c
     (`CONSYS_TOP1_PWR_CTRL` / `PWR_CONN_ACK` / TOPAXI prot).
3. **EMI MPU and reserved memory.** `emi_mpu_set_region_protection` goes to ATF via SMC (`emi_mpu_smc_set`). The 2 MiB
   `consys-reserve-memory` (2 MiB aligned, alloc-range 0x40000000+0x38000000) must be recreated in the mainline DT. Need to
   confirm which SMC IDs the stock ATF accepts.
4. **Userspace launcher.**
   - Stock relies on the proprietary `/vendor/bin/wmt_launcher` and `wmt_loader` to pass patch names and count via
     `WMT_IOCTL_SET_PATCH_NUM/INFO`.
   - Either hard-code the two patch names in-kernel (`ROMv2_lm_patch_1_{0,1}_hdr.bin`; `request_firmware` is already used) or
     write a small new tool.
   - The BPI tools (J) have no licence header or a proprietary one: use them as reference only.
5. **BTIF transport**: port the vendor BTIF driver (DMA, deep-idle hooks) or use mainline 8250 `mediatek,mtk-btif` plus STP
   over a tty? Decide before porting BTIF.
6. **Scope cut**: drop MT6620/6628/6630/6632 combo, SDIO and UART code from wmt_drv? From the per-file table that is
   `wmt_ic_66xx` + `hif_sdio` + `stp_sdio` + `stp_uart` + `sdio_detect` + `stp_dbg_combo` + `mtk_wcn_cmb_hw`
   = 114 of 848 per-file stock function hits, about 13 %. frank-w shows a SOC-only build is viable.
   Keep `stp_uart.c` if the STP-over-tty option of item 5 is chosen.
7. **Stock-only gen2 code.**
   - `qmDetectRxInvalidEAPOL` has no public source and must be reconstructed from disassembly. From the stock string
     "drop EAPOL packet not in sec mode", it appears to be an EAPOL sanity/security fix.
   - `customer_specific_tag` (`/proc` file, Skyroam add-on) is probably irrelevant on Linux. Confirm that nothing in the
     Skyroam userspace needs it.
8. **conn_md** (LTE/Wi-Fi coexistence messaging with the modem). The puck has an LTE modem, but a stub should do for first
   bring-up. Coexistence may matter later.
9. **Licence**: everything recommended has explicit GPLv2 headers. frank-w gen2 files mostly have **no** header (GPL only via
   MODULE_LICENSE and the kernel tree). Prefer A as the code base and use frank-w as a diff/idea source.
10. **Remaining exact-match gap**: no MT6739 **Android O (alps-mp-o1) 4.4.95** kernel tree was found. H is alps-p0 4.4.146,
    which matches all in-kernel symbols but not necessarily every body. Low risk, since the in-kernel pieces are small.

## 8. Paths

- `wifi7/ref/moto-kmod-connectivity/`: snapshots A–D. `git/` holds the partial-clone histories:
  `connectivity-common.git`, `connectivity-wlan-core-gen2.git`, `connectivity-wlan-adaptor.git`. Blobs are lazily fetched
  from GitHub.
- `wifi7/ref/moto-kernel-mtk-mt6739-poa/` (H), `wifi7/ref/moto-kernel-mtk-k419-thas33.31/` (I).
- `wifi7/ref/frankw-bpi-r2-{5.15-main,5.19-main,6.0-mt6625}/` (E, G, F).
- `wifi7/ref/bpi-r2-bsp-userspace-tools/` (J).
- `wifi7/ref/tools/`: measurement scripts, `measurements.txt`, `perfile_frankw_vs_stock_wmt_drv.txt`.
- `wifi7/ref/.tmp/`: scratch. Derived stock symbol lists (`stock/`), history scan (`scan-common.tsv`), dumps of missing and extra
  symbols (`res-*`, `str-*`).
- Total download is about 160 MB. Kernel trees were fetched as `--depth 1 --filter=blob:none` sparse subsets.
