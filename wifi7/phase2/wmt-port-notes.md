# WMT / BTIF forward port to Linux 7.3.6 — port notes

Date: 2026-11-24. Worktree `wifi7/src/wt-wmt`, branch `wifi-wmt`, rebased onto `wifi-soc` (tip
`c94341ab3`). Build dir `wifi7/out/build-wmt`. Toolchain GCC 14.2 (`wifi7/env.sh`), 32-bit ARM.
`.config` = `solis_defconfig` + `config/wifi-base.fragment` + `config/wifi-soc.fragment` +
`config/wifi-mtk.fragment` (+ `tmp/wmt/no-wifi.fragment`, see "Logs").

Guiding rule: fidelity. Vendor register/wire behaviour is unchanged; only what the 7.3 API forces was
changed, and every deviation is listed here and commented in the source ("Mainline port:"). Two
deliberate deviations were requested by the coordinator and are marked as such: a failed CONSYS
power-on is aborted and undone (section l), and the Android user-space interfaces are off by default
(section h).

Status: **btif.ko, wmt_drv.ko and mtk_wcn_mainline.ko build with zero errors and modpost clean; the
whole kernel (zImage, dtbs incl. `mt6739-skyroam-solis-lite-wifi.dtb`, modules) builds.** The MT6739
CONSYS platform glue is real (power domain, MCU reset, EMI remap, PMIC op-mode bits, regulators,
reserved memory), wmt_loader and wmt_launcher are replaced by kernel code, and the default
configuration registers no Android interface. Nothing was tested on hardware.

Commits on `wifi-wmt` after `wifi-soc` (oldest first, `git log --reverse wifi-soc..wifi-wmt`):

API port (first task, rebased; SHAs refreshed):
- `13e4cb1c8` misc: mediatek: connectivity: replace vendor Makefile with in-tree wiring
- `cf75db5b2` misc: mediatek: btif, wmt: convert vendor Makefiles to in-tree Kbuild
- `de4d29a57` misc: mediatek: add mtk_wcn_mainline shim for BSP-only kernel services
- `fd01d97bc` misc: mediatek: btif: forward-port to Linux 7.3
- `522c17830` misc: mediatek: wmt: route BSP headers through the shim, fix shared headers
- `b6a4bbcce` misc: mediatek: wmt: osal: wakeup sources, timers, 64-bit time, strings
- `572bfa9d0` misc: mediatek: wmt: stp_uart: follow the tty line-discipline API
- `0dcd8d2ef` misc: mediatek: wmt: stp_dbg: follow the generic netlink API
- `0d9190ba5` misc: mediatek: wmt: forward-port char/proc/platform/MMC/fb API users
- `25eee1081` misc: mediatek: wmt: mt6739: route the CONN power domain through the shim
- `253a9f91a` misc: mediatek: btif: emulate the stock BSP Kconfig values the driver tests
- `88895d752` misc: mediatek: Kconfig: update the header comment
- `7c06cb3e8` misc: mediatek: mtk_wcn_mainline: use the BSP prototype of mt_irq_dump_status()
- `b23285f33` misc: mediatek: wmt: fix four obvious one-line bounds bugs

Platform glue (follow-up task):
- `f45b862fc` [ALPS03861606] wmt: update power on sequence (sw_init part) — import-fidelity fix (l, m)
- `c5006a612` misc: mediatek: mtk_wcn_mainline: implement the MT6739 CONSYS platform glue
- `9446a6ea9` wmt: mt6739: route CONN MCU reset, EMI remap and OSC_EN writes through the glue
- `04ed296ca` wmt: mt6739: skip the PMIC DCXO co-clock probing, use WMT_SOC.cfg
- `ec4861fa5` wmt: consys: balanced regulator votes, abort and undo a failed power-on
- `0501f0274` wmt: ctrl: keep WMT state consistent with a failed power-on or reset
- `844835c60` btif: do the setup in probe, propagate clock errors and deferral, undo it in remove
- `bb93d6206` wmt: consys: disable runtime PM again on a failed probe

Loader, launcher, firmware:
- `588ab32a7` wmt: dev: fix the WMT_init() error unwinding and the early consys deinit
- `7a3fc6f04` wmt: replace wmt_loader and the launcher start-up with in-kernel logic
- `76e6d4fe0` wmt: load all wmt_drv firmware from mediatek/mt6739/ for the consys device
- `b8aa074c3` wmt: search the ROM patches in the kernel instead of asking wmt_launcher

Interfaces and hardening:
- `674673362` misc: mediatek: gate the Android user-space interfaces behind MTK_COMBO_LEGACY_UAPI
- `d29fee2a0` misc: mediatek: debug command files only with MTK_COMBO_DEBUG_PROC, root only
- `3fee18e2c` wmt: do not build the N_MTKSTP line discipline for the BTIF-only MT6739
- `c20efac10` wmt: stp_core: do not use firmware assert text as a format string
- `c2d595598` wmt: refuse FW debug-log enabling and the endless paged-trace dump
- `5ae492e82` wmt: stp_dbg: admin-only STP_DBG genetlink commands, track registration
- `a28190e44` btif: fix the state-mutex double unlock and the /dev/btif poll wait queue
- `808175bce` wmt: harden the BGW netlink input and the wmt_aee proc reader
- `4dfda396e` wmt: bound firmware-supplied lengths in the STP/WMT/IDC parsers
- `bb5ac5bab` wmt: do not hand uninitialised memory to user space or the firmware

(`bb93d6206` was committed last; it is listed with the glue commits by theme.)

**Audit-fix pass** (Codex audit + internal review): branch `fix-wmt` in `wifi7/src/wt-wmt`, from the
integrated tip `0edc2e997` (branch `wifi`); only owned paths changed. Oldest first; the
finding-to-commit map with verification and residual risk is section (q), the exported-behaviour
contracts for the wlan worker are section (r). Sections (h), (k), (l), (m), (p) below are updated to
this tip; file:line references in them are for the `fix-wmt` tip.
- `0e77d6f40` misc: mediatek: mtk_wcn_mainline: confirm CONN power transitions with both SPM acks, latch faults
- `a2aeabe5c` wmt: consys: account every rail operation individually
- `e13eb8362` wmt: keep CONSYS rails and WMT state while CONN is not confirmed off
- `fce77c4ed` wmt: validate firmware-supplied EMI ranges; no CONN debug reads outside the mapping or the domain
- `642b37df0` misc: mediatek: enforce the CONSYS memory-region contract before the EMI remap
- `a0b29b396` btif: bound the DMA polls and the IRQ drains, fix the clock refcount, propagate init failures
- `eb55962a5` wmt: unregistering a callback waits for its in-flight invocations
- `99a2ab85d` wmt: debug procfs: bound the coex dump, parse every token on its own
- `cd4df9072` wmt: stp_sdio: stop flushing the system workqueue on unload
- `f51f074b9` wmt: wmt_conf: do not store an uninitialised value for a bad number
- `0b6f01777` wmt: stp_dbg: bound the firmware assert-string copies
- `8086d67cf` wmt, btif: kthread_create() failure is an ERR_PTR, not NULL
- `96fb041c5` wmt: stop the STP timers synchronously before their owners go away
- `3ae02cd08` wmt: core: a failed hardware reset fails the whole-chip reset step

Follow-up (items 1–5 from the Wi-Fi worker and the auditor, section q "Follow-up"):
- `b52f9d9e2` wmt: lib: never recycle a WMT op that mtk_wmtd can still touch
- `cad57f14c` wmt: reset: bound the HW_RST wait by the real worst case, never queue overlapping resets
- `0365b2358` wmt: reset: exactly one RESET_END per RESET_START, one reset at a time
- `82b6225a6` misc: mediatek: read-only CONSYS pre-flight report at probe, pre-flight-only mode

Corrections after the documentation pass:
- `75d1ca8e0` wmt: correct the documented whole-chip reset bound (comments only)
- `37f626e50` wmt: in-kernel launcher: skip the FW log mode write in pre-flight mode

---

## (a) Summary of changes by category

| category | what | commits |
|---|---|---|
| Kbuild | connectivity/Makefile = the agreed 3 lines; btif/ and wmt/ converted to in-tree Kbuild (vendor object list for `CONSYS_6739`, stock feature macros, vendor-Kconfig emulation block); `stp_uart.o` replaced by `stp_uart_stub.o` for MT6739 | 13e4cb1c8, cf75db5b2, 253a9f91a, 3fee18e2c |
| Kconfig | `MTK_WCN_MAINLINE` (hidden), `MTK_COMBO` (depends on `MMC && TTY && NET`, selects `ZLIB_DEFLATE`, `CRC32`), new `MTK_COMBO_LEGACY_UAPI` and `MTK_COMBO_DEBUG_PROC` (both default n) | 88895d752, 674673362 |
| Shim layer | `include/mtk_wcn_mainline.h` + `mtk_wcn_mainline.c` (`mtk_wcn_mainline.ko`): MT6739 CONSYS glue (section k) and inert stand-ins | de4d29a57, 7c06cb3e8, c5006a612 |
| BTIF | 7.3 API port; probe-time setup with deferral and full teardown; state-mutex and poll fixes | fd01d97bc, 844835c60, a28190e44 |
| WMT API port | headers/includes, osal, stp_uart, stp_dbg, char/proc/platform/MMC/fb | 522c17830 … 0d9190ba5 |
| CONSYS power | CONN power domain, MCU reset, EMI remap, PMIC op-mode, regulator votes, abort-and-undo power-on | 25eee1081, 9446a6ea9, 04ed296ca, ec4861fa5, 0501f0274, bb93d6206 |
| import fidelity | sw_init EFUSE PALDO ON removed as in upstream 416970f4 / stock binary | f45b862fc |
| loader / launcher / firmware | in-kernel loader, STP mode, ROM patch search, `mediatek/mt6739/` prefix | 588ab32a7, 7a3fc6f04, 76e6d4fe0, b8aa074c3 |
| hardening | see section h | b23285f33, c20efac10 … bb5ac5bab |

No `LINUX_VERSION_CODE` ladders. No blanket warning flags (no `-w`, `-Wno-error`, `-fpermissive`, no
`-Wno-<class>`), no `KBUILD_MODPOST_WARN`. No kernel-side file I/O (grep in "Logs").

### Kbuild details

- `drivers/misc/mediatek/connectivity/Makefile`: the three agreed lines.
- `btif/Makefile` + `btif/common/Makefile` → **`btif.ko`** (vendor `btif-y`; kept on coordinator answer 1).
- `connectivity/wmt/Makefile` → **`wmt_drv.ko`**: common_detect (5 + 6 drv_init objects), platform
  (`mt6739.o` via `CONFIG_MTK_COMBO_CHIP_CONSYS_6739`, `wmt_plat_alps.o`, `mtk_wcn_consys_hw.o`,
  `mtk_wcn_cmb_hw.o`), core (15 objects incl. the combo IC files, as stock), linux (10 + `stp_btif.o`;
  `stp_uart_stub.o` instead of `stp_uart.o` for MT6739, section h).
- `drivers/misc/mediatek/Makefile`: `obj-$(CONFIG_MTK_WCN_MAINLINE) += mtk_wcn_mainline.o`.
- Not built (other platforms): `platform/mt6755.c`, `mt6763.c`, `mt6771.c`, `wmt_plat_stub.c`.

### Build-in adapter (connectivity/common) decision

Unchanged from the API port: the BSP `connadp` adapters are not built; what wmt_drv/btif/wlan call
moved into the shim; `connectivity_build_in_adapter.h` and `wmt_build_in_adapter.h` are compat
headers over `<mtk_wcn_mainline.h>`. Changed since: `gConEmiPhyBase`/`gConEmiSize` are now set from
the consys node's `memory-region` phandle in the consys probe (no lookup by compatible any more).

---

## (b) Shim table

`drivers/misc/mediatek/include/mtk_wcn_mainline.h` / `mtk_wcn_mainline.c` (`mtk_wcn_mainline.ko`).
**Real** = implemented against the SoC branch DT contract (soc-glue-notes.md §5); **inert** = no
hardware access, one `pr_info_once()` stating the boot-chain assumption (or a debug stub).

| service | vendor API | status | behaviour |
|---|---|---|---|
| CONSYS resources | — (new) `mtk_wcn_mainline_consys_probe/remove/dev` | **real** | section k |
| CONSYS reserved memory | `gConEmiPhyBase`, `gConEmiSize` | **real** | `memory-region` → `of_reserved_mem_lookup()`; probe fails (-ENODEV, message) if absent |
| CONN power domain | stock CCF "conn" → `mtk_wcn_mainline_conn_pwr_get/on/off/is_on` | **real** | recipe 5a, power-off confirmed (section k) |
| CONN MCU reset | (vendor TOPRGU RMW) → `mtk_wcn_mainline_conn_mcu_reset` | **real** | reset control "conn" (mtk_wdt) |
| EMI remap | (vendor INFRACFG alias RMW) → `mtk_wcn_mainline_emi_remap` | **real** | infracfg syscon +0x380, exact read-back |
| AP2CONN_OSC_EN (assert debug pin) | (vendor alias RMW) → `mtk_wcn_mainline_infracfg_update_bits/read` | **real** | infracfg syscon +0xf00 |
| PMIC fields | `connectivity_export_pmic_set_register_value` (now returns int) | **real** for the six CONSYS fields | regmap of the `mediatek,pmic` device's parent (pwrap); other ids WARN_ONCE + -EINVAL, no write |
| PMIC raw | `_pmic_config_interface`, `_pmic_read_interface`, `_upmu_set_reg_value` | refused | WARN_ONCE, -EOPNOTSUPP (only the dropped DCXO probe used them) |
| clock buffer | `clk_buf_ctrl(CLK_BUF_CONN, x)` | inert | pr_info_once "XO_WCN assumed enabled by the boot chain, as on stock" (audit §4.3) |
| RTC 32k | `rtc_gpio_*_32k` | inert | external-combo path only |
| EMI MPU | `emi_mpu_set_region_protection` | inert by default; **real** with `emi_mpu` 1 or 2 (patches 0184-0195) | was pr_info_once (no SMC). Opted in, the wmt probe's region 22 call sets regions 22 and 21 (and the shim then 23 with `emi_mpu=2`) through ATF SMC 0x82000209, read back, and wlan's region 21 call only verifies region 21; the default `emi_mpu=0` only logs once (`EMI MPU not programmed (emi_mpu=0): the CONSYS memory is not fenced`) and returns 0 (WIFI_PORT_NOTES §3.8) |
| SPM write-enable (POWERON_CONFIG_EN) | — | untouched | neither stock nor the port writes it (audit §4.3) |
| SPM/PPM, AEE, show_stack, conn_md, cmb stub bridge, SDIO glue, `mtk_wcn_strncpy` | unchanged | inert/real as in the API port | |

---

## (c) Feature macros vs the stock module

Unchanged (see the API-port table, kept below). `WMT_IDC_SUPPORT=1`, `MTK_WCN_WMT_STP_EXP_SYMBOL_ABSTRACT`,
`WMT_PLAT_ALPS=1`, `MTK_WCN_SOC_CHIP_SUPPORT`, no `MTK_WCN_COMBO_CHIP_SUPPORT`, `MTK_WCN_WLAN_GEN2`,
`WMT_UART_RX_MODE_WORK=0`, `WMT_SDIO_MODE=1`, `WMT_CREATE_NODE_DYNAMIC=1`, `WMT_DBG_SUPPORT=0`,
`BTIF_DBG_SUPPORT=0`; vendor-Kconfig emulation `CONFIG_MTK_PMIC_CHIP_MT6357`, `CONFIG_MTK_GMO_RAM_OPTIMIZE`,
`CONFIG_MTK_FMRADIO/COMBO_GPS/COMBO_BT`, `CONFIG_MTK_GIC_V3_EXT` (btif). New mainline Kconfig symbols:
`CONFIG_MTK_COMBO_LEGACY_UAPI`, `CONFIG_MTK_COMBO_DEBUG_PROC` (section h). The LTE-coex question is
answered in section o.

---

## (d) Firmware files

All wmt_drv requests go through `wmt_dev_fw_request()` (linux/wmt_dev.c:483), used by
`wmt_dev_patch_get()` and `wmt_dev_is_file_exist()`: `firmware_request_nowarn()` for the consys
platform device (set by the loader, `wmt_dev_set_fw_device()`), with **`WMT_FW_PREFIX`
`"mediatek/mt6739/"`** (wmt_dev.c:452, next to the patch table at :471) prepended at this one place;
callers and the patch info keep the vendor's bare names. `-EAGAIN` is retried at most 10 times, 100 ms
apart (vendor: forever, NULL device). A missing file logs one error with the full path and errno.
`CONFIG_FW_LOADER_USER_HELPER` is off, so no 60 s fallback wait.

| file (under `/lib/firmware/mediatek/mt6739/`) | requested from | when | staged |
|---|---|---|---|
| `WMT_SOC.cfg` | core/wmt_conf.c:472 | module load (`wmt_lib_init`, wmt_lib.c:205); **missing → module load fails** (vendor semantics) | yes |
| `ROMv2_lm_patch_1_0_hdr.bin`, `ROMv2_lm_patch_1_1_hdr.bin` | patch search wmt_dev.c:546 (headers), download core/wmt_ctrl.c `wmt_ctrl_get_patch` | first CONSYS power-on (search), every power-on (download) | yes |
| crystal-trim file (MT6630 path) | core/wmt_ctrl.c:774 | not reached on SOC (`CFG_WMT_CRYSTAL_TIMING_SET 0`) | no |
| `WIFI_RAM_CODE_6755`, NVRAM | wlan driver (other worker) | | `WIFI_RAM_CODE_6755` staged |

Staged tree: `wifi7/out/firmware/lib/firmware/mediatek/mt6739/` (`WMT_SOC.cfg` with `co_clock_flag=1`,
both ROM patches, `WIFI_RAM_CODE_6755`, `nvram/`).

---

## (e) In-kernel loader and launcher

### Call chain: module load → ready for `mtk_wcn_wmt_func_on(WMTDRV_TYPE_WIFI)`

Paths relative to `drivers/misc/mediatek/connectivity/wmt/` (`D` = common_detect, `L` =
common_main/linux, `C` = common_main/core, `P` = common_main/platform), line numbers at the tip.

1. `module_init(wmt_detect_driver_init)` D/wmt_detect.c:526 → `wmt_detect_driver_init` :448.
2. `of_find_compatible_node(NULL, NULL, "mediatek,mt6739-consys")` + `of_device_is_available` :453.
   **Absent/disabled → return 0, nothing registered** (no char device, no platform driver, no SDIO
   driver, no threads).
3. `of_find_device_by_node` (consys platform device, bound or not) → `wmt_dev_set_fw_device()` :467.
4. Only with `MTK_COMBO_LEGACY_UAPI`: `/dev/wmtdetect` (`wmt_detect_cdev_init`) :477.
5. `wmt_detect_in_kernel_loader` :408 — wmt_loader B.1 steps 5–7:
   - `wmt_plat_get_soc_chipid()` :413 (= GET_SOC_CHIP_ID, 0x6739, else -ENODEV);
   - `mtk_wcn_wmt_set_chipid()` + `wmt_detect_set_chip_type()` :420 (= SET_CHIP_ID; chip type SOC);
   - MODULE_CLEANUP: nothing (sdio_detect is no longer registered at load only to be removed);
   - `mtk_wcn_common_drv_init()` :422 (= DO_MODULE_INIT) → L/wmt_dev.c:1834 → `WMT_init` :1693:
     `mtk_wcn_hif_sdio_drv_init` :1703, `stp_drv_init` :1704, [`/dev/stpwmt` only with LEGACY_UAPI],
     `wmt_lib_init` :1735 → C/wmt_lib.c:192: `wmt_conf_read_file` :205 (WMT_SOC.cfg via
     C/wmt_conf.c:472), `osal_thread_create(mtk_wmtd)` :217, `wmt_core_init` :226, `wmt_plat_init`
     :280 → P/wmt_plat_alps.c:335 (co-clock :341, section n; `mtk_wcn_consys_hw_init` :366 →
     `platform_driver_register` P/mtk_wcn_consys_hw.c:799 → **consys probe** `mtk_wmt_probe` :150 →
     `mtk_wcn_mainline_consys_probe` :165, section k), `osal_thread_run` :303; then the thermal
     callback and the remaining vendor init (stp_uart stub, stp_sdio); procs/netlink only with the
     options (section h).
6. `wmt_dev_launcher_init()` L/wmt_dev.c:1076 — wmt_launcher B.2 start-up:
   - `wmt_dev_set_stp_mode(0x23)` :1080 (= SET_STP_MODE; body of the vendor ioctl, :1024):
     `wmt_lib_set_hif` (hifType BTIF, FM mode 2) and the async `WMT_OPID_HIF_CONF` op, run by mtk_wmtd
     in `opfunc_hif_conf` C/wmt_core.c:1030 (sets `WMT_OP_HIF_BIT`);
   - `wmt_lib_set_stp_wmt_last_close(0)` :1086 (= SET_LAUNCHER_KILL(0));
   - `wmt_plat_set_dbg_mode(0)` :1089 if the consys probe has run (= the main loop's
     FW_DBGLOG_CTRL(0); FW debug-log word in EMI = 0).
7. Ready. `mtk_wcn_wmt_func_on(WIFI)` (C/wmt_exp.c:157) → `opfunc_func_on` C/wmt_core.c:1159 →
   `opfunc_pwr_on` :1051 → `WMT_CTRL_HW_PWR_ON` :1073 → C/wmt_ctrl.c:355 → `wmt_plat_pwr_ctrl(FUNC_ON)`
   → `mtk_wcn_consys_hw_pwr_on` (P/wmt_plat_alps.c:544) → power-on (section l); then
   `wmt_core_stp_init` :695 (BTIF open :744), `mtk_wcn_soc_sw_init` C/wmt_ic_soc.c:1036, which on the
   first power-on (patch number 0, :1121) calls `mtk_wcn_soc_patch_info_prepare` :1123 →
   `WMT_CTRL_PATCH_SEARCH` → `wmt_ctrl_patch_search` C/wmt_ctrl.c:542 → **`wmt_dev_patch_search`**
   L/wmt_dev.c:546, then the vendor patch download.

Module exit undoes 3–6 (`mtk_wcn_common_drv_exit` only if it ran; the consys platform driver's remove
powers CONSYS off before the glue detaches the domain).

### In-kernel patch search (replaces the launcher's "srh_patch" answer)

`wmt_dev_patch_search()` (L/wmt_dev.c:546), re-implemented from the algorithm (audit B.2, launcher
`cmd_hdr_sch_patch`; cross-checked with BPI-R2 `stp_uart_launcher.c:640-720`, no code copied):
- candidate table keyed by the WMT chip id (`mtk_wcn_wmt_chipid_query()`): 0x6739 →
  `ROMv2_lm_patch_1_0_hdr.bin`, `ROMv2_lm_patch_1_1_hdr.bin`;
- per file: `firmware_request_nowarn` (quiet if missing); accept if `hdr[23] == (WMTCHIN_FWVER & 0xff)`
  (launcher: `((b22<<8|b23) ^ fwver) & 0xff == 0`), otherwise skip; `count = hdr[24] >> 4`,
  `seq = hdr[24] & 0xf`, `addr = {0, hdr[25], hdr[26], hdr[27]}`, name = bare file name;
- result stored where SET_PATCH_NUM/INFO put it: `pAtchNum`, `pPatchInfo[seq-1]`,
  `wmt_lib_set_patch_num()`, `wmt_lib_set_patch_info()`;
- **validation (new)**: same count in every accepted file and 1..`MAX_PATCH_NUM`; each seq 1..count
  exactly once; number of accepted files == count; every file longer than the 28-byte header. Any
  violation stores nothing and fails the function-on naming the file ("patch search: <file>: …").
  Expected on this unit (C.2): `_1_1` seq 1 addr 0x000af0, `_1_0` seq 2 addr 0x000600, count 2,
  `hdr[23]` = 0x00.

Disagreements found while cross-checking:
| item | stock launcher (audit) | BPI-R2 launcher | port |
|---|---|---|---|
| `patchName` | bare `d_name` | full path `pPatchPath + "/" + d_name` | bare name (prefix added at request time) |
| key for the prefix | GET_CHIP_INFO(0) = `gDevWmt.chip_id` (hw code 0x0699 or chip id 0x6739, both → `ROMv2_lm`) | chip name string (`mt7623` → `ROMv2_lm`) | loader chip id 0x6739 |
| directory | `/vendor/firmware` hard-coded (overrides `-p`) | `-p` path | `mediatek/mt6739/` via the firmware loader |
| build time (16 bytes) | stored in `persist.mtk.wcn.patch.version` | logged | logged |
| incomplete/duplicate set | accepted (patchNum set from the first file; info published only after N calls, so a short set left `pWmtPatchInfo` NULL and patch download indexed it) | same | refused |

### Launcher duties without kernel counterpart

| launcher duty | consequence of dropping it |
|---|---|
| property gate `service.wcn.driver.ready`, `persist.mtk.wcn.combo.chipid` | none (module order) |
| external-combo detection (EXT_CHIP_PWR_ON/DETECT, SDIO autok) | none: fails on stock too ("combo chip is not supported") |
| `chown` of `/proc/driver/wmt_dbg`, `wmt_aee` | none (root-only files, only with the options) |
| LPBK_POWER_CTRL(1) thread | none: no-op on stock (`always_pwr_on_flag` = 0) |
| SIGTERM → SET_LAUNCHER_KILL(1) | STP TX is never blocked "because the launcher died" (there is none) |
| `persist.mtk.wcn.fwlog.status=yes` → FW log dump thread | FW log to EMI stays off; enabling it is refused (section h) |
| `persist.mtk.wcn.dynamic.dump` → DYNAMIC_DUMP_CTRL | firmware dynamic-dump config stays at its default |
| UART commands (`baud_*`, `open_stp`, `close_stp`, `rst_stp`) | none on BTIF (hifType BTIF uses `mtk_wcn_stp_open/close_btif` directly) |
| coredump receiver (`stp_dump3` over STP_DBG genl, coredump mode 2) | default mode is 1 (AEE path = `pr_err` via shim); mode 2 needs LEGACY_UAPI |

---

## (f) Headers visible to the wlan driver; export lists

Unchanged from the API port except:
| header | change | impact on wlan |
|---|---|---|
| `mtk_wcn_consys_hw.h` | hook typedefs `CONSYS_IC_HW_RESET_BIT_SET`, `_VCN28_HW_MODE_CTRL`, `_EMI_SET_REMAPPING_REG` return `INT32`; `mtk_wcn_consys_hw_vcn28_ctrl(enable, gps)`; new `mtk_wcn_consys_hw_wifi_paldo_ctrl_wmt()` | none: wlan only calls the exported `mtk_wcn_consys_hw_wifi_paldo_ctrl(UINT32)` (unchanged signature) |
| `mtk_wcn_mainline.h` | `connectivity_export_pmic_set_register_value` returns `int` (was void); PMIC raw functions refuse; section F glue prototypes | wlan does not call the PMIC functions |

Export lists: **wmt_drv.ko 78**, identical to stock (the two stp_uart exports are kept by
`stp_uart_stub.c`); **btif.ko 13** (unchanged); **mtk_wcn_mainline.ko 57** (new glue
exports `mtk_wcn_mainline_consys_probe/remove/dev`, `_conn_pwr_is_on`, `_conn_mcu_reset`,
`_emi_remap`, `_infracfg_update_bits/read`). `fix-wmt`: mtk_wcn_mainline.ko **60**
(`mtk_wcn_mainline_conn_fault`, `_conn_may_be_on`, `_conn_confirmed_on`), wmt_drv.ko 78 and btif.ko
13 unchanged; `include/wmt_exp.h` gains the callback contract comment and three WMT-internal
prototypes (`wmt_exp_wlan_probe_call/remove_call/bus_cnt_call`, not exported); no type or signature
visible to wlan changed.

---

## (g) Remaining compiler warnings

Clean rebuild of `drivers/misc/mediatek` in the final full build (logs/wmt-final-build.log): **86
warnings, 0 errors** (API port: 88). All are in unchanged vendor code: `-Wmissing-prototypes` 74,
`-Wold-style-declaration` 4 (wmt_func.c), `-Wenum-int-mismatch` 2 (wmt_plat_alps.c, stp_core.c),
`-Wenum-conversion` 2 (btif_plat.c), `-Wmisleading-indentation` 1 (hif_sdio.c),
`-Wimplicit-fallthrough` 1 (stp_dbg.h via stp_dbg_soc.c), `-Wframe-larger-than` 1 (wmt_core.c
`opfunc_idc_msg_handling`, 1400 B), `-Wattribute-warning` 1 (stp_sdio.c `flush_scheduled_work`,
reported at include/linux/workqueue.h). A file+message diff against the API-port build shows exactly
two warnings gone (`stp_uart.c`, no longer built) and **none added**: the new code (shim glue, loader,
launcher, patch search, stub, BTIF probe, hardening) is warning-free. The both-options-on build has the
identical 86.

**`fix-wmt` tip (`3ae02cd08`)**, full build after deleting every object under drivers/misc/mediatek
(logs/fix-wmt-build.log, `solis_defconfig solis_wifi.config`): rc=0, 0 errors, modpost clean (no
`WARNING:` lines; `KBUILD_MODPOST_WARN` not set). Warnings attributable to the owned directories:
**85** (baseline at `0edc2e997`, same procedure: 86). File+message diff (line numbers stripped)
against the baseline: exactly one gone — `-Wattribute-warning` "Please avoid flushing system-wide
workqueues" (stp_sdio.c `flush_scheduled_work`, cd4df9072) — and **none added**. The log's total of
129 also contains 44 from `connectivity/wlan/**` (39 direct, 5 `-Wimplicit-fallthrough` reported at
include/linux/printk.h from wlan_oid.c, stats.c, gl_p2p_cfg80211.c), not owned here and unchanged.
Both options on (`MTK_COMBO_LEGACY_UAPI=y`, `MTK_COMBO_DEBUG_PROC=y`; logs/fix-wmt-build-options.log):
rc=0, modpost clean, the identical warning set.

**Follow-up tip (`82b6225a6`)**, same procedure (logs/fix-wmt-build2.log): rc=0, 0 errors, modpost clean,
**85** warnings in the owned directories, file+message list identical to the `3ae02cd08` build (none
added, none removed; 129 in total with the 44 wlan ones). Exports: btif 13, wmt_drv 78, mtk_wcn_mainline
62 (+ `mtk_wcn_mainline_preflight_only`, `mtk_wcn_mainline_consys_preflight`).

**Correction tip (`37f626e50`)**, same procedure (logs/fix-wmt-build3.log): rc=0, 0 errors, modpost clean,
85 warnings in the owned directories, list identical to the `82b6225a6` build; exports unchanged.

---

## (h) User-space surface and security

### Options

| option (default) | registers when on |
|---|---|
| `CONFIG_MTK_COMBO_LEGACY_UAPI` (n) | `/dev/wmtdetect` (major 154), `/dev/stpwmt` (major 190: ioctl/read/write/poll, launcher command queue, LPBK/test ioctls), BGW netlink protocol 17, STP_DBG genl family (in coredump mode 2), `/proc/driver/wmt_aee` (0600), `/dev/btif` (dynamic major) |
| `CONFIG_MTK_COMBO_DEBUG_PROC` (n) | `/proc/driver/wmt_dbg`, `/proc/driver/stp_sdio_rxdbg`, `stp_sdio_txdbg`, `stp_sdio_own`, BTIF driver attribute `flag` — all **0600**; write handlers bounded (len < buffer); a missing or empty token takes the handler's documented default, a token that does not parse rejects the write with -EINVAL (99a2ab85d) |

With LEGACY_UAPI off, `wmt_ctrl_ul_cmd()` (launcher command queue) returns -EOPNOTSUPP at once.
Internal state set-up does not depend on either option (the gated calls only create interfaces;
stp_sdio counters are still initialised). Both options were cleanly separable; nothing had to stay
registered "root-only" in the default configuration. **Both-on build**: rc=0, modpost clean, the same
86 warnings (logs/wmt-both-options-on-build.log).

### Default configuration: remaining user-visible objects

| object | mode | writable by non-root | kernel pointers / uninit memory to non-root |
|---|---|---|---|
| none created by btif.ko, wmt_drv.ko, mtk_wcn_mainline.ko besides the standard driver-model sysfs entries (platform driver/device directories, `uevent`, `driver_override`, module directory) | standard (0644/0200 root) | no | no |
| `/sys/class/wakeup/*` for the WMT/BTIF wakeup sources | (only with `CONFIG_PM_SLEEP`, off in solis_defconfig) | no | no |
| module parameter `gWmtDetectMajor` | perm 0, not in sysfs | — | — |

No char device, procfs file, debugfs file, netlink socket, genl family or tty line discipline is
registered by these modules in the default configuration (the N_MTKSTP discipline is not built for
MT6739 at all). Kernel log only: the vendor code prints some kernel addresses with `%zx`/raw `%x`
(wmtd op data, BTIF `hal_log_print` without `__printf`); that is dmesg, governed by
`dmesg_restrict`, not a user-space interface of these modules.

### Fixed in this task (commit)

| item | where | reachable by default before? |
|---|---|---|
| DO_MODULE_INIT not idempotent; SET_CHIP_ID could flip the chip type at runtime | D/wmt_detect.c (7a3fc6f04) | no (needs /dev/wmtdetect) |
| `n_mtkstp` line discipline: any user could attach it and feed the STP parser (stack overflow, over-reads, spoofed WMT events, parser race) | not built (3fee18e2c) | **yes** (any local user with a pty) |
| firmware text used as a format string (`osal_dbg_assert_aee(rx_buf, rx_buf)`) | C/stp_core.c (c20efac10) | yes, from firmware asserts |
| FW_DBGLOG_CTRL enable: endless loop + 8 KiB `.bss` overflow from firmware-controlled lengths | L/wmt_dev.c, L/wmt_dbg.c (c2d595598) | no (needs /dev/stpwmt) |
| STP_DBG genl ops without `GENL_ADMIN_PERM`; unregister of a stale family id | L/stp_dbg.c (5ae492e82) | no (needs coredump mode 2) |

Correction (internal review M5) to the 5ae492e82 commit message, which cannot be rewritten on the
integrated branch: `stp_dbg_nl_deinit()` does **not** run in every `mtk_wcn_soc_sw_init()`.
`mtk_wcn_stp_coredump_flag_ctrl()` (C/stp_core.c:1714) keeps the previous mode in a function-static
`pre_coredump_mode` and calls init/deinit only on a change: the first sw_init after module load
(0 → 1) calls deinit once (a no-op with the registration tracking); later sw_inits (1 → 1) call
nothing; only after a user switched to mode 2 does the next sw_init (2 → 1) unregister the family. The
fix itself (registration tracked, act only on a state change) is unaffected.
| BTIF `_btif_init` double unlock of `state_mtx` | btif mtk_btif.c (a28190e44) | yes, on a failed BTIF open from wmt_drv |
| BTIF poll on an uninitialised wait queue | btif mtk_btif.c (a28190e44) | no (needs /dev/btif) |
| BTIF probe: NULL device dereference without node / with deferral; clock errors ignored; leaks and a hung `kthread_stop` at unload | btif (844835c60) | yes at module load without a btif node |
| `/proc/driver/wmt_aee` reader race (kernel memory disclosure), world-readable | L/wmt_dev.c (808175bce) + 0600 | yes before (0664) |
| BGW netlink: any user could register as daemon; 128-byte over-read; skb leak per message; 1023 stale heap bytes in replies | L/bgw_desense.c (808175bce, bb5ac5bab) | yes before (any user) |
| `wmt_parser_data`, `wmt_idc_msg_to_lte_handing`, coredump-end check, paged dump: firmware lengths unchecked | (4dfda396e) | from firmware |
| uninitialised memory to user space / firmware (btm_core fake coredump end, DYNAMIC_DUMP int_buf, stp_sdio buffers), wmt_aee write returning 0 | (bb5ac5bab) | no |
| `wmt_dbg_read` max/min bug (512-byte stack buffer), unparsed `res` in wmt_dbg / stp_sdio_own | (d29fee2a0), **completed in 99a2ab85d** | no (WMT_DBG_SUPPORT=0; procs now root-only and off) |

Correction (internal review M5): what d29fee2a0 did for the second item was only to initialise `res`
to 0. Contrary to the earlier "parsed value defaults to 0", wmt_dbg_write() used **one** `res` for x,
y and z and ignored osal_strtol()'s result, so a token that did not parse (including the empty token
a trailing newline leaves, e.g. `echo "15 1"` → z) took the value of the previous token;
stp_sdio_own_write() ran command 0 (OWN_CLR, wake the chip) for any unparsable token. And d29fee2a0's
read limit still underflowed for a zero-byte read (internal review M2). Both are fixed in 99a2ab85d
(per-token parse with default for missing/empty, -EINVAL for unparsable; count == 0 returns 0, limit
min((512 - 2) / 5, (count - 1) / 5), scnprintf into the space left).
| `WMT_init` error path (stale SDIO driver after failed load, chrdev region leak, deinit before init); consys driver unregistered without registration | (588ab32a7) | yes, e.g. missing WMT_SOC.cfg |
| earlier (API port, b23285f33): SET_PATCH_NUM heap overflow, unterminated patchName, DYNAMIC_DUMP row terminator, `stp_parser_dmp_num` stack overflow | | |

### Not fixed; unreachable in the default configuration

| item | why unreachable by default |
|---|---|
| BTIF cdev ioctls and the `flag` test hooks bypass owner registration / `ops_mtx` (CLOSE under WMT, DMA_CTRL on a live link, LPBK while closed) | `/dev/btif` needs LEGACY_UAPI; `flag` needs DEBUG_PROC and root |
| BTIF rx_notify-only path spins in btif_rxd | rx_notify is only registered by the `/dev/btif` ioctl open |
| remaining `/dev/stpwmt` ioctl surface (raw cmds 10/11 wakelock counter, LPBK_TEST global buffer race, kmalloc-failure returns of 0) | needs LEGACY_UAPI |
| `/proc/driver/wmt_dbg` physical-memory and efuse commands | compiled in only with `WMT_DBG_SUPPORT=1`; the file needs DEBUG_PROC |
| STP_DBG retry stall when a bound listener closes | genl family needs LEGACY_UAPI + coredump mode 2 + CAP_NET_ADMIN |

(The former row "timed-out WMT op returned to the free queue while mtk_wmtd may still own it" is fixed
without a redesign: b52f9d9e2, section q "Follow-up".)

(The former row "paged-dump EMI address from firmware not range-checked" is fixed: fce77c4ed, section q.)

---

## (i) Function-level comparison with the stock wmt_drv.ko

Method unchanged (`wifi7/tmp/wmt/nmcmp.sh`, readelf FUNC symbols, compiler suffixes stripped; lists in
`wifi7/tmp/wmt/nmcmp/`), default configuration.

| set | API port | now |
|---|---|---|
| stock FUNC symbols | 839 | 839 |
| port FUNC symbols | 881 | 877 |
| in both | 837 | **821** |
| stock only | 2 | **18** |
| port only | 44 | **56** |

Stock only (18):
| functions | why |
|---|---|
| `rtc_clock_enable`, `rtc_lpsd_restore_al_mask` | BSP header weak functions (as in the API port) |
| `mtk_wcn_uart_tx`, `stp_uart_rx_handling`, `stp_uart_tty_open/close/read/write/ioctl/poll/receive/wakeup` (10) | `stp_uart.c` not built for MT6739; `stp_uart_stub.c` keeps its two exports (section h) |
| `stp_sdio_rxdbg_read/write`, `stp_sdio_txdbg_read/write`, `stp_sdio_own_read/write` (6) | static proc handlers, now only referenced with `MTK_COMBO_DEBUG_PROC=y` (present in the both-on build) |

Port only (56): the 44 of the API port (`osal_do_gettimeofday`, `osal_timer_trampoline`,
`wmt_detect_driver_init/exit`, 40 statics inlined by the stock compiler) plus
`stp_sdio_host_info_op` (static, now out of line) and 11 new port functions:
`consys_rail_on` (mt6739.c), `consys_rail_vote`, `consys_rail_vote_op`, `consys_rail_vote_release`,
`mtk_wcn_consys_hw_wifi_paldo_ctrl_wmt` (votes, section m), `wmt_detect_cdev_exit` (loader),
`wmt_dev_set_stp_mode`, `wmt_dev_launcher_init`, `wmt_dev_set_fw_device`, `wmt_dev_fw_request`,
`wmt_dev_patch_search` (launcher/firmware). Other new helpers (`wmt_detect_in_kernel_loader`,
`wmt_dev_cdev_init`, `consys_rail_vote_release_all`, …) are inlined. Exports: **78/78 identical** to
the stock module (diff of the lists empty).

---

## (j) Open questions / decisions for the coordinator

1. Stock-compatible but unusual: `/dev/stpwmt` and `/dev/wmtdetect` keep their static majors (190,
   154) when LEGACY_UAPI is on.
2. The chip-ID poll failure is now an error (vendor returned 0 after 10 misses; audit §4.2 step 16
   recommends this). It aborts the power-on like the other failures.
3. ldisc number 16 question from the API port is moot (not built for MT6739).
4. The remaining "inert" services (clock buffer, RTC 32k, EMI MPU, SPM write-enable) rely on the boot
   chain; check them on first boot (section p). With patches 0184-0195 the EMI MPU is programmed by the shim
   when `emi_mpu` is 1 or 2; the default 0 leaves it to the boot chain (WIFI_PORT_NOTES §3.8).

---

## (k) CONSYS platform glue (Step 1)

All lookups are in `mtk_wcn_mainline_consys_probe()` (mtk_wcn_mainline.c:266), called first from the
consys probe (P/mtk_wcn_consys_hw.c:165), device-managed, so -EPROBE_DEFER or any later failure leaves
nothing behind; `mtk_wcn_glue_clear` (devm action) clears the state.

| resource | implementation | errors |
|---|---|---|
| reserved memory | `of_parse_phandle(np, "memory-region", 0)` + `of_reserved_mem_lookup()` :284–290 → `gConEmiPhyBase`/`gConEmiSize` | missing → -ENODEV "no memory-region: CONSYS EMI memory is mandatory" |
| CONN MCU reset | `devm_reset_control_get_exclusive(dev, "conn")` :293; assert/deassert :485 (mtk_wdt does the vendor `readl ± BIT(12) \| 0x88000000`); vendor ordering/delays unchanged (assert before the domain power-on, deassert after ACR, then `msleep(20)`) | returned (incl. -EPROBE_DEFER) |
| EMI remap | `syscon_regmap_lookup_by_phandle(np, "mediatek,infracfg")` :298; `mtk_wcn_mainline_emi_remap()` :494: `expected = ((base >> 21) & 0x1fff) \| BIT(13)` (0x23BC for 0x77800000); reads and logs the old value; **refuses** (-EINVAL, both values logged, probe fails) if the old value has bits outside `expected` (the vendor `\|=` would then not produce `expected`); writes `expected`; read-back must equal it exactly (-EIO). No field mask exists in any vendor snapshot (O1 25bdf47d mt6739.c:1025, P 364afcfd :1030, A13 cc76ec08 :1047: all `REG \|= addrPhy`); the SoC notes' `0x3fff` mask was therefore not used | probe fails |
| PMIC op-mode | `of_parse_phandle(np, "mediatek,pmic")` → `of_find_device_by_node` (NULL → -EPROBE_DEFER) → `dev_get_regmap(parent)` (NULL → -EPROBE_DEFER) :303–313; `connectivity_export_pmic_set_register_value()` :91 writes **only** the six fields (0xc2f VCN18_EN 0x1a58.0, 0xc31 VCN18_SW_OP_EN 0x1a5a.0, 0xd03 VCN33_HW0_OP_EN 0x1b1e.1, 0xd08 VCN33_HW0_OP_CFG 0x1b24.1, 0xd3b VCN28_HW0_OP_EN 0x1b8a.1, 0xd41 VCN28_HW0_OP_CFG 0x1b90.1) with `regmap_update_bits`; other ids WARN_ONCE + -EINVAL, no write | errors returned to the rail functions, which undo |
| SPM status (read-only) | `of_address_to_resource(np, 3)` + `devm_ioremap` :318 (no region request) | |
| CONN power domain | recipe 5a: `of_get_child_by_name("conn-power")` → `of_platform_device_create` (never bound) → `dev_pm_domain_attach_by_id(&cpdev->dev, 0)` (IS_ERR → dev_err_probe; NULL → -ENODEV) → `dev_pm_genpd_add_notifier` :325–347; teardown (devm, reverse): remove notifier, detach, `of_platform_device_destroy` | -EPROBE_DEFER propagated |
| power on | `mtk_wcn_mainline_conn_pwr_on()` :531 — superseded by section (l) "CONN domain": `pm_runtime_resume_and_get`, then **both** SPM 0x180 and 0x184 bit 1 must read set within 1 s (10 µs poll), else the off path runs and -EIO is returned (0e77d6f40) | |
| power off | `mtk_wcn_mainline_conn_pwr_off()` :589: `pm_runtime_put_sync`, then genpd `GENPD_NOTIFY_OFF` **and** both acks clear within 1 s; otherwise the CONN fault latches (static `conn_fault`, survives rebinding), -EIO; a later power-off or power-on first obtains a confirmed off or refuses (section l) | |
| regulators | `devm_regulator_get` vcn18/vcn28/vcn33_bt/vcn33_wifi (P/mt6739.c:366), IS_ERR → probe error | section m |
| BTIF clocks | `devm_clk_get` "btifc"/"apdmac" + prepare in the BTIF probe; errors incl. -EPROBE_DEFER returned; a failed second prepare undoes the first | |

Shared-block alias accesses that remain (consys `reg[1]` TOPRGU, `reg[2]` TOPCKGEN/INFRACFG,
`reg[3]` SPM; mapped with `devm_ioremap`, no region request), **all reads**:
| file:line | access |
|---|---|
| P/mt6739.c:711 | R `reg[1]+0x18` (TOPRGU SWSYSRST) in the chip-ID failure dump |
| P/mt6739.c:713, :715, :717 | R `reg[3]+0x180/0x184/0x32c` (SPM CONN status/ctrl) in the same dump |
| L/stp_dbg_soc.c:494 | R `reg[2]+emi_remap_offset` (debug CR dump on coredump) |
| mtk_wcn_mainline.c:224–225 | R SPM 0x180/0x184 (power-off confirmation; the shim's own read-only mapping of reg[3]) |
Writes through the aliases remain only in code that is not compiled: P/mt6739.c:464–470, :1032–1036,
:1146–1156 (`#if 0`, kept next to their replacements) and :526–558, :613–639 (raw SPM path,
`CONSYS_PWR_ON_OFF_API_AVAILABLE` = 1 selects the domain API).

Untouched by design, one-time `pr_info_once` each: EMI MPU (no SMC), clock buffer (XO_WCN assumed on),
RTC 32k (internal on SOC), and no SPM POWERON_CONFIG_EN write (neither stock nor mainline writes it).
With patches 0184-0195 the EMI MPU is programmed when `emi_mpu` is 1 or 2; the default 0 issues no SMC (WIFI_PORT_NOTES §3.8).

---

## (l) CONSYS sequences as the code performs them (re-derived at the `fix-wmt` tip)

`mtk_wcn_consys_hw_reg_ctrl()` P/mtk_wcn_consys_hw.c:491; rail functions P/mt6739.c:878–1110; CONN
domain functions in mtk_wcn_mainline.c ("S"); co-clock = 1 on this board (WMT_SOC.cfg, section n).
**keep** = `mtk_wcn_mainline_conn_may_be_on()` (S:619) = a runtime-PM reference is held **or** a CONN
fault is latched. "Confirmed" always means: both SPM acks (0x180 bit 1 and 0x184 bit 1) read set
(on) / clear (off) within the bound, and for off additionally genpd reported `GENPD_NOTIFY_OFF`.

### CONN domain (S)

| operation | sequence | returns |
|---|---|---|
| power-on S:531 | reference already held → -EBUSY. Fault latched → **retry-off** first (below); not confirmed → -EBUSY (refused, nothing touched). `pm_runtime_resume_and_get` → mtk-pm-domains sequence. Error: if any ack is set the hardware may be half on → **latch**; return the error. Success: wait for **both** acks set (S:569); timeout → run the off path (S:467; latches if that is not confirmed either) and return -EIO. Only then `conn_confirmed_on` | 0 only when confirmed on |
| power-off S:589 | reference held → **off path** S:467: `pm_runtime_put_sync`, wait for both acks clear, require `GENPD_NOTIFY_OFF`; otherwise latch, -EIO. No reference but fault latched → retry-off. Neither → 0 | 0 only when confirmed off (or nothing was on) |
| retry-off S:501 | one runtime-PM get/put cycle: covers "genpd refused the off" (get runs no sequence, put retries the off) and "genpd has it off, hardware not" (get runs the on sequence, put the off sequence). Get fails and no ack set → fault cleared; get fails with an ack set → -EIO | |
| probe S:416 | an ack already set before the first power-on → latch (an earlier, faulted instance) | |
| remove S:434 | held or fault → power-off (retry); a fault that remains stays latched for the next binding (`conn_fault` is file-static, outside the glue state that devm clears) | |

Bounds: `MTK_WCN_CONN_ACK_TIMEOUT_US` = 1 s, poll 10 µs (S:88–89) = `MTK_POLL_TIMEOUT` /
`MTK_POLL_DELAY_US` that drivers/pmdomain/mediatek/mtk-pm-domains.c itself uses for these ack bits.
Stock (`spm_mtcmos_ctrl_conn`, stock_spm_mtcmos_ctrl_conn.dis.txt:47) waits for the acks without any
bound in both directions; the stock sequence completes in microseconds, so 1 s only bounds a broken
domain. The off wait is needed although genpd already polled: mtk-pm-domains ends its off poll when
**either** bit is clear (D2), stock waits for both.

### Power-on (`reg_ctrl(1)`)

| audit step | code (P/mtk_wcn_consys_hw.c unless noted) | port behaviour | on failure |
|---|---|---|---|
| (pinmux) | :509 | vendor hook (none for MT6739) | — |
| 1–6 VCN18_EN, SW_OP_EN, vcn18 1.8 V, vcn33_bt 3.3 V, VCN33 HW0 op bits := 0 | :512 vote CORE → mt6739.c:967 | as stock; each completed effect recorded in the vote's state bits (mt6739.c:878) | the rail function undoes what it did; what it cannot undo stays recorded and the vote held |
| 7 udelay(150) | :516 | as stock | |
| 8 clock buffer request | :521 | inert (no register write on stock either) | |
| 9 VCN28 HW0 op bits := 0 (co-clock) | :529 → mt6739.c:1011 | as stock, checked | `fail_core` |
| 10 vcn28 2.8 V for efuse | :549 vote EFUSE → mt6739.c:1028 | as stock | `fail_vcn28` |
| 11 assert CONN MCU reset | :554 → mt6739.c:511 → S reset control | same write (mtk_wdt) | `fail_efuse` |
| 12 spm_clk_gating | :559 | empty | |
| 13 CONN MTCMOS on | :561 → mt6739.c:562 → S power-on | genpd sequence, then both acks confirmed (table above) | `fail_efuse` (MCU reset stays asserted) |
| 14 udelay(10), 15 ahb clock | :566, :569 | as stock / empty | |
| 16 chip-ID poll 0x0699, 10 × msleep(20) | :571 → mt6739.c:745 | -ETIMEDOUT unless 0x0699 (deviation, as before); only reached with CONN confirmed on | `fail_power` |
| 17–19 rom_desel, ACR, AFE | :576–580 | as stock | |
| 20 release CONN MCU reset | :582 | same write | `fail_power` |
| 21 msleep(20) | :587 | as stock | |
| 22 BGF IRQ | `mtk_wcn_consys_hw_pwr_on` :824 | as stock; `consys_hw_gpio_on` records it | not reached after a failure (:820) |

Unwind (:591–631): `fail_power` = ahb off + S power-off (confirmed, or the fault latches);
`fail_efuse` = EFUSE vote off (stock switches vcn28-efuse off with CONSYS powered, sw_init); then,
**only if not keep**: VCN28_NOCO and its HW mode (TCXO only), clock-buffer request, CORE vote,
pinmux. With keep the CORE rails, the clock-buffer request and (TCXO) VCN28 stay on, loudly logged:
stock switches them off only after the domain is down. `mtk_wcn_consys_hw_pwr_on` returns the error
(no IRQ); `wmt_ctrl_hw_pwr_on` clears `WMT_STAT_PWR` (C/wmt_ctrl.c:393); `opfunc_pwr_on` fails and
WMT stays POWER_OFF; with a latched fault the next power-on goes through S retry-off first.

### Power-off (`reg_ctrl(0)`)

| audit step | code | port behaviour |
|---|---|---|
| O1 ahb clock off | :644 | empty |
| O2 CONN MTCMOS off | :646 → mt6739.c:562 → S power-off | confirmed or fault latched (-EIO) |
| keep? | :651 | keep → result -EIO, log "CONN NOT confirmed off: VCN18/VCN33_BT … kept" |
| O3 clock buffer release | :657 | only if not keep (inert anyway) |
| (TCXO only) VCN28 HW mode off + VCN28_NOCO | :662–669 | only if not keep |
| leftover votes EFUSE, WIFI_WMT, BT | :671–673 | always released (stock switches them off with CONSYS powered) |
| O4 CORE: EN/SW_OP_EN := 1, vcn33_bt off, EN/SW_OP_EN := 1, vcn18 off | :675 → mt6739.c:927 | only if not keep; stock order; continues after errors, first error returned; an effect that did not go off keeps its state bit and the vote |
| (pinmux) | :679 | only if not keep |
| O5 BGF IRQ free | `mtk_wcn_consys_hw_pwr_off` :843 | once per power-on (`consys_hw_gpio_on`), so a retried power-off does not `free_irq()` twice |

WMT state after an unconfirmed off: `wmt_ctrl_hw_pwr_off` (C/wmt_ctrl.c:338) re-sets `WMT_STAT_PWR`;
`opfunc_pwr_off` (C/wmt_core.c:1143) keeps `DRV_STS_POWER_ON` and sets `g_pwr_off_unconfirmed`
instead of the vendor's unconditional POWER_OFF. A confirmed off with a failed rail disable records
POWER_OFF (the domain is off) and reports the error; the held vote finishes the disable on its next
operation.

### Next power-on after an unconfirmed transition (three layers, each refuses)

1. `opfunc_pwr_on` (C/wmt_core.c:1059): POWER_ON + `g_pwr_off_unconfirmed` → HW_PWR_OFF again; still
   may be on → -1.
2. `wmt_ctrl_hw_pwr_on` (C/wmt_ctrl.c:362): `WMT_STAT_PWR` set and fault latched → FUNC_OFF first;
   error → refused.
3. S power-on: fault latched → retry-off; not confirmed → -EBUSY before any sequence.
No CONN register is accessed in between: the chip-ID poll and everything after step 13 are reached
only after a confirmed power-on; `stp_dbg_soc_read_debug_crs` and `mtk_wcn_consys_read_cpupcr` read
CONN registers only while `mtk_wcn_mainline_conn_confirmed_on()` (fce77c4ed).

### Whole-chip reset

`wmt_lib_cmb_rst()` (C/wmt_lib.c:2004), BTM thread (debug test command: any thread):

| step | code | bound / rule |
|---|---|---|
| 0 | `mutex_trylock(&wmt_rst_lock)` (0365b2358); then `WMT_STAT_RST_ON` | a concurrent trigger returns ONGOING and touches nothing (vendor: its exit cleared the running reset's flag) |
| 1 | `mtk_wcn_stp_enable(0)` | — |
| 2 | RESET_START to every registered msgcb (`wmt_cdev_rstmsg_snd`, :1764), bit set in `wmt_rst_started` per delivery | synchronous; a callback may wait for the Wi-Fi adaptor's write lock, whose holder waits for a WMT op ≤ its own timeout (≤ 18.5 s) |
| 3 | kick: complete the signal of the op mtk_wmtd is running (`wmt_lib_kick_current_op`, :1055) + `wmt_dev_rx_event_cb()` | the waiter abandons that op; mtk_wmtd finishes its handler (b52f9d9e2) |
| 4 | up to `RETRYTIMES` (10) × { `wmt_lib_hw_rst_op` (:1906): drain queue, GPIO_STATE op (2 s), HW_RST op **90 s** (`MAX_HW_RST_TIME`, cad57f14c; vendor 2 s) → `opfunc_hw_rst` (C/wmt_core.c:1979): power on first if WMT is POWER_OFF; BT PALDO off, Wi-Fi func_off; WMT := POWER_OFF; `WMT_CTRL_HW_RST` → `wmt_ctrl_hw_rst` (C/wmt_ctrl.c:454) → `mtk_wcn_consys_hw_rst` (P/mtk_wcn_consys_hw.c:881) = `reg_ctrl(0)`, **abort with the error if not confirmed off**, else `reg_ctrl(1)`; STP close; **-1 if the hardware reset failed** (3ae02cd08) — then `wmt_lib_sw_rst_op` (:1954): SW_RST op 18.5 s } | attempt completed with an error → retry; attempt **abandoned** (-ETIMEDOUT: still queued or running after its bound) → stop at once (cad57f14c) |
| 5 | clear `WMT_STAT_RST_ON`; RESET_END or RESET_END_FAIL to the callbacks whose `wmt_rst_started` bit is set; `mutex_unlock` | exactly one END per START per registration (0365b2358) |

90 s = queueing behind the interrupted op (a Wi-Fi function-off, ~35 s worst per the Wi-Fi worker) + the
Wi-Fi function-off inside `opfunc_hw_rst` (~35 s) + CONSYS power cycle with confirmed transitions and
fault retries (~16 s), rounded up (C/include/wmt_lib.h). The figure is **derived** from those estimates,
not measured. On a failed hardware reset: CONSYS may be on →
WMT POWER_ON + `g_pwr_off_unconfirmed`, `WMT_STAT_PWR` kept, and the next attempt's `reg_ctrl(0)` obtains
the confirmed off first; CONSYS off (power-on half failed) → POWER_OFF, `WMT_STAT_PWR` cleared, the next
attempt powers on first. After the last failure, or after an abandoned attempt: one RESET_END_FAIL.

**Bound on RESET_END_FAIL** (corrected; the cad57f14c commit message and the first version of these
notes said "at most 90 s", which holds only for the abandoned case): an abandoned attempt ends the reset
at once, so RESET_END_FAIL follows ≈ 90 s after that attempt started. Attempts that *complete* with an
error are retried up to 10 times, and each attempt is bounded by its op waits — GPIO_STATE 2 s +
HW_RST 90 s + SW_RST 18.5 s = 110.5 s — so the hard bound of the code is about 10 × 110.5 s ≈ 1105 s
(~18 min) plus the RESET_START dispatch time. Realistically a failing attempt returns within seconds
(an unconfirmed power-off fails after its 1 s ack wait and the retry-off, a BTIF or patch failure after
its own command timeouts), so a reset that keeps failing ends after tens of seconds. The Wi-Fi adaptor
does not depend on this figure: its writers time out on their own after 30 s, and the END still arrives
later. An abandoned HW_RST still running in
mtk_wmtd discards its result when it returns; WMT state is then what it recorded (fault rules), and a
queued abandoned op is dropped unexecuted, so no reset runs after RESET_END_FAIL.

### Failure paths, one table

| failure | CONN afterwards | rails | WMT | next |
|---|---|---|---|---|
| genpd power-on error, no ack set | off | all undone | POWER_OFF, PWR bit clear | normal power-on |
| genpd power-on error, an ack set | maybe half on, **fault** | EFUSE off; CORE, clock buffer, (TCXO VCN28) kept | POWER_OFF, PWR bit clear | S power-on retries the off first or -EBUSY |
| acks not both set within 1 s | off path ran: confirmed → off; else **fault** | as the two rows above | POWER_OFF | as above |
| chip ID / reset release fails | `fail_power` off path: off or **fault** | as above | POWER_OFF | as above |
| power-off not confirmed | **fault** | CORE, clock buffer, (TCXO VCN28) kept; EFUSE/BT/WIFI_WMT released | POWER_ON + flag, PWR bit set | three-layer retry above |
| power-off confirmed, a rail disable fails | off | that vote stays held (state bits), -EIO reported | POWER_OFF | the vote's next enable finishes the off first |
| reset: power-off half not confirmed | **fault** | as "power-off not confirmed" | POWER_ON + flag | reset loop retries; RESET_END_FAIL |
| reset: power-on half fails | off, or fault per its own off path | per the power-on rows | POWER_OFF, PWR bit clear | reset loop retries |
| reset: HW_RST/SW_RST op abandoned (> 90 s / 18.5 s) | whatever the still-running handler leaves (fault rules apply when it returns) | per that handler | per that handler; result discarded | RESET_END_FAIL at once, no further attempt queued |
| platform remove with fault | **fault** (persists) | CORE (+ TCXO VCN28_NOCO) votes kept; enables and handles deliberately leaked | — | next binding: probe warns; first power-on needs a confirmed off |

### All differences to stock, in one list

1. Power-on failures abort and undo (deliberate, requested); chip-ID poll failure is an error.
2. Power-on is confirmed (both acks within 1 s) before any CONN register access; power-off is
   confirmed (genpd OFF event + both acks within 1 s). An unconfirmed transition latches a CONN fault
   that only a confirmed power-off clears; while latched, the rails stock switches off after the
   domain stay on, WMT does not record the transition, power-on and reset refuse until a confirmed
   off is obtained.
3. D1, D2, D3 (mtk-pm-domains, SoC branch; accepted by the coordinator). Stock waits unbounded.
4. MCU reset through mtk_wdt's reset controller (same value), EMI remap through the syscon with
   old-value check, exact read-back and the memory-region contract (642b37df0), AP2CONN_OSC_EN through
   the syscon.
5. No PMIC DCXO co-clock probing (0x701E/0x7000); co-clock from WMT_SOC.cfg (section n).
6. sw_init EFUSE PALDO ON removed (import-fidelity fix towards the stock binary).
7. Regulator refcounts through per-user votes with per-operation state (equal to stock counts in
   normal operation; no leak or underflow after vendor error exits or failed disables).
8. VCN18_EN := 0 on the error path of a failed VCN18 power-on (vendor never wrote 0).
9. Probe: regulator lookup moved before the EMI remap; EMI remap/ioremap failures and a deferred
   pinctrl fail the probe; reservation rejected unless 2 MiB aligned, representable and ≥ 0xd5c00.
10. A failed hardware reset fails the reset step (vendor reported success).

---

## (m) Regulator balance and probe deferral

**Votes.** Each logical user holds at most one vote (P/mtk_wcn_consys_hw.c:308–489): `CORE` (vcn18 +
vcn33_bt + op bits), `VCN28_NOCO` (TCXO only), `EFUSE` (vcn28 for the efuse read), `BT` (vcn33_bt:
BT_PALDO from the BT function and the sw_init calibration), `WIFI_WMT` (vcn33_wifi: WIFI_PALDO from
WMT's calibration), `WIFI_WLAN` (vcn33_wifi: the exported `mtk_wcn_consys_hw_wifi_paldo_ctrl` used by
wlan HifAhbProbe/Remove), `FM`, `GPS` (vcn28). A rail function is called only on a vote transition,
under `consys_rail_lock`, so the regulator use count equals the number of users holding a vote — the
stock reference counting, including vcn33_bt = 2 while BT is on, vcn28 = 0 with Wi-Fi up.

**Per-operation bookkeeping (a2aeabe5c).** Each vote has a state word in which the rail function
records every effect it put in place (mt6739.c:878: `EN18` VCN18_EN written outside the regulator
framework, `REG18`/`REG33BT`/`REG33WIFI`/`REG28` an enable through our handle, `OP33` VCN33 HW0 op bits
written), and every regulator handle a count of the enables it holds (`consys_reg_en_cnt`). An
operation clears a bit only when that step succeeded. A vote is held while its "on" bit or any state
bit is set; a failed `regulator_disable()` or PMIC write keeps the vote, the call returns the error,
and the next operation on that vote first finishes the "off" (an enable with leftover state clears it
first and refuses if it cannot). A disable without a vote is a no-op (no regulator underflow WARN); a
second enable is a no-op (no leak). Votes before the probe: enable → -ENODEV.

**Remove.** `mtk_wmt_remove()` (:323) powers CONSYS off if it may be on. If CONN is then confirmed off
it releases every vote; with a latched fault it releases only EFUSE, BT, WIFI_WMT, WIFI_WLAN, FM and GPS
(rails stock switches off with CONSYS powered) and keeps CORE and VCN28_NOCO. The devm action
`consys_pmic_put()` (mt6739.c:409) then `regulator_put()`s every handle whose count is 0 and, for a
handle still enabled, logs "regulator … still enabled … deliberately leaked" and neither disables nor
puts it: the enable and the handle are leaked on purpose (the regulator core WARNs on
`regulator_put()` of an enabled consumer and would not switch the rail off anyway; the leaked consumer
keeps the rail on, its device is the DT-created consys platform device that outlives the driver). No
WARN is triggered on any path.

**Deferral / no half-init.** The consys probe propagates -EPROBE_DEFER from the reset control,
syscon, PMIC device/regmap, power domain attach, regulators and pinctrl; the BTIF probe from its
clocks. Everything is device-managed (glue state via a devm action, conn-power device destroyed, domain
detached, mappings via `devm_ioremap`, regulators/clocks devm); the remaining non-devm items are undone
on the error path (EMI ioremap, runtime PM enable for other chips, `g_pdev`). A second probe after a
deferral starts from a clean state (conn-power's `OF_POPULATED` is cleared by
`of_platform_device_destroy`); only `conn_fault` survives, deliberately. The BTIF driver suppresses
sysfs unbind; its remove runs only at module unload, when wmt_drv is gone. The consys platform
driver's remove powers off before the glue teardown. `WMT_init` failures unwind (588ab32a7) and
`mtk_wcn_consys_hw_deinit` unregisters only what was registered.

---

## (n) Co-clock: where the value comes from

1. C/wmt_lib.c:205 `wmt_conf_read_file()` reads `WMT_SOC.cfg` (`co_clock_flag=1` on this board).
2. :280 `wmt_plat_init(&pwrSeqTime, co_clock_flag & 0x0f)` (:283 `wmt_plat_init(NULL, 0)` without cfg).
3. P/wmt_plat_alps.c:341 calls `mtk_wcn_consys_co_clock_type()` → P/mt6739.c:403
   `consys_co_clock_type()`; stock: PMIC DCXO backup/write 7/read/restore at 0x701E/0x7000 (outside the
   MT6357 map; it also runs before the consys platform driver exists). :342–343 use the result **only
   if the cfg value is 0** and the result is ≥ 0. :344 stores `gCoClockFlag`.
4. C/wmt_lib.c:287 copies `gCoClockFlag` back into the config.
Port: `consys_co_clock_type()` returns -1 without PMIC access (vendor body under `#if 0`), so the cfg
value (1) is used, as it already was on stock whenever non-zero. No DCXO write is performed. Without a
cfg file the module does not load (`wmt_conf_read_file` failure), so the TCXO fallback is not reached.

---

## (o) LTE coexistence: IDC mismatch and ABI

- **Stock had the same split.** The pristine vendor `wlan-core-gen2@11c7acf` Makefile and Android.mk
  define neither `WMT_IDC_SUPPORT`/`CFG_WMT_LTE_COEX_HANDLING` nor
  `MTK_WCN_WMT_STP_EXP_SYMBOL_ABSTRACT` (so `stp_exp.h` never defines the macro and `#if
  CFG_WMT_LTE_COEX_HANDLING` evaluates to 0 in wlan_drv_gen2); the pristine `wlan-adaptor@75f01f5`
  Makefile sets `WMT_IDC_SUPPORT=1` (from `CONFIG_MTK_CONN_LTE_IDC_SUPPORT=y`) and ABSTRACT, as wmt_drv.
  The wlan worker's Makefiles reproduce exactly this (gen2: `-DCFG_WMT_LTE_COEX_HANDLING=0`; adaptor:
  `WMT_IDC_SUPPORT=1`).
- **Dependent types:** `ENUM_PIN_ID` (`PIN_TDM_REQ`, `PIN_ID_MAX` 15 vs 14, wmt_plat.h:126) and
  `COEX_TASK_INDX`/`MTKSTP_MAX_TASK_NUM` (9 vs 8, stp_exp.h:53), plus internal structs in wmt_core.h,
  wmt_lib.h, wmt_ctrl.h, btm_core.h, wmt_idc.h.
- **Boundary:** wlan_drv_gen2 imports 10 wmt_drv symbols (`mtk_wcn_consys_hw_wifi_paldo_ctrl`,
  `mtk_wcn_set_connsys_power_off_flag`, `mtk_wcn_stp_coredump_start_get`,
  `mtk_wcn_wmt_assert_timeout`, `mtk_wcn_wmt_msgcb_reg/unreg`, `mtk_wcn_wmt_set_wifi_ver`,
  `mtk_wcn_wmt_wlan_reg/unreg`, `wmt_lib_get_fwinfor_from_emi`; phase1 deps) and wmt_chrdev_wifi 2
  (`mtk_wcn_wmt_func_on/off`). Their parameter types are scalars, `ENUM_WMTDRV_TYPE_T`,
  `ENUM_WMTMSG_TYPE_T`, `PF_WMT_CB` and `MTK_WCN_WMT_WLAN_CB_INFO` (four function pointers) — none
  depends on the coex macro. The coex-dependent identifiers do not occur anywhere in the wlan sources
  (pristine or ported). **No ABI hazard**; nothing was changed on the wlan side.

---

## (p) First hardware boot: what to check

0. First load in pre-flight mode (section s): `[CONSYS preflight]` block, no MISMATCH line for XO_WCN,
   SRCLKEN_IN3, SPM write-enable or EMI remap; then unload and load normally. In normal mode the same
   block is logged at every consys probe.
1. `dmesg | grep -i connadp`: "memory-region … base 0x77800000 size 0x200000; CONN domain attached
   (off)"; no -EPROBE_DEFER loop.
2. EMI remap log: old value of INFRACFG_AO+0x380 (expected 0 or 0x23BC); new 0x23BC read back.
   If the probe fails with "old value has bits outside", report both values (boot chain wrote it).
3. `wmt_drv` load: "in-kernel loader: chip 0x6739", "in-kernel launcher: STP mode 0x23 set",
   WMT_SOC.cfg found under `mediatek/mt6739/`.
4. First `func_on(WIFI)`: rail enables in stock order (regulator_summary: vcn18 1, vcn33_bt 1, vcn28 0
   after sw_init, vcn33_wifi 1 after wlan probe), CONN power-on returns 0 and SPM 0x180/0x184 bit 1
   set, chip ID 0x0699 within 10 reads, "patch search: … seq 1/2 … seq 2/2", patch download OK.
5. Wi-Fi off and on again: "CONN power-off NOT confirmed", "CONN power-on NOT confirmed", "fault
   latched" and "deliberately leaked" must not appear; regulators return to 0. If a fault does latch,
   note both ack values from the message: they decide whether 1 s is too short or the domain is
   really stuck.
6. Whole-chip reset (e.g. trigger assert via the WMT path): power cycle with confirmed off.
7. XO_WCN (26 MHz) and SPM POWERON_CONFIG_EN are left by the boot chain (inert services): if the chip
   ID never reads 0x0699, check these first (audit §12).
8. Unload order `wlan` → `wmt_drv` → `btif` → `mtk_wcn_mainline`: no regulator "unbalanced" or
   "enabled at put" warnings, no hung `kthread_stop`, no "Flushing system-wide workqueues" stack dump.
9. BTIF: no "…: still busy after 1000 us" messages (btif_dma_plat.c, warm reset / stop) at function-on; under heavy
   Rx (BT/Wi-Fi coex traffic) no "irq … nobody cared" for the BTIF/AP-DMA lines.

---

## (q) Codex audit fixes (branch `fix-wmt`, base `0edc2e997`)

Every finding was first checked against the cited code at `0edc2e997`; all were **confirmed** (none
refuted). Verification for all of them: code reading of the failing path before and after, compile
of the touched objects, the full default build and the both-options build (section g), modpost
clean. Nothing was run on hardware.

| finding | confirmed scenario at `0edc2e997` | fix (commit) | verification argument | residual risk |
|---|---|---|---|---|
| B2a CONN power-on fails open | `mtk_wcn_mainline_conn_pwr_on()` only `dev_warn`ed when the SPM acks did not report on and returned 0; reg_ctrl then polled the chip ID and wrote ACR/AFE in a domain that was not on (bus hang on MT6739) | both acks (0x180 bit 1 **and** 0x184 bit 1) polled set, 10 µs / 1 s; else off path + -EIO; genpd error with an ack set latches (0e77d6f40) | the only callers of CONN register accesses after step 13 sit behind a 0 return; debug readers check `conn_confirmed_on` (fce77c4ed) | 1 s bound and ack semantics unverified on hardware (stock never bounded) |
| B2b power-off fails open | ack check was a single read right after `put_sync` and accepted "either bit"; mtk-pm-domains stops polling when either bit is clear (D2) | both acks polled clear, 1 s, **and** `GENPD_NOTIFY_OFF` (0e77d6f40) | off is reported only when stock's own condition (both clear) holds | as above |
| B2c unconfirmed transition = latched fault | `conn_stuck_on` lived in the glue state (lost on rebind), a failed power-on with half-set acks was not latched, rails were cut under a powered domain, WMT recorded POWER_OFF anyway (`opfunc_pwr_off`), and a reset whose power-off was not confirmed was aborted in the platform but reported as success by `opfunc_hw_rst`, so the software reset ran on unreset hardware | file-static `conn_fault`, cleared only by a confirmed off; keep logic for CORE / clock buffer / TCXO VCN28 on off path, power-on unwind and remove; WMT state not recorded (`WMT_STAT_PWR`, POWER_ON + `g_pwr_off_unconfirmed`); three-layer refusal; remove leaks enabled handles loudly (0e77d6f40, e13eb8362, a2aeabe5c); failed hardware reset fails the reset step (3ae02cd08) | section (l) failure table walks every path; no `regulator_put()` of an enabled consumer remains (remove path, `consys_pmic_put`) | a CONSYS that never confirms off keeps CORE rails on until reboot (intended); the regulator handles leak per faulted unbind |
| B2d per-op rail bookkeeping | vote bit cleared before a failed disable; a failed PMIC write in an "on" left unrecorded effects | state bits per vote, per-handle enable counts, vote held until nothing is left (a2aeabe5c) | each bit set only after its step succeeded, cleared only after its undo succeeded; enable finishes a leftover off first | PMIC write failures are only as reliable as the regmap error report |
| B4 BTIF unbounded polls | `btif_dma_plat.c:413/446/524/556` spin forever (possibly under spinlocks) | `readx_poll_timeout_atomic`, 1 µs / 1 ms; error returned (a0b29b396) | bound from mtk-uart-apdma.c (same AP-DMA VFF block: 100 µs for warm reset and stop), 10× margin; stock unbounded | a channel that needs > 1 ms (none known) now fails the open |
| B4 IRQ drain | `btif_dma_plat.c:1014` and PIO `btif_plat.c:794/845` drain in hard IRQ while data keeps arriving | budget one vFIFO (8 KiB) / 256 B PIO per IRQ; remainder: Rx IER off, `rx_pending`, picked up by the Rx bottom half (`btif_rx_data_consummer` → same drain, `cond_resched` between chunks), IER back on only when empty; nothing found → `IRQ_NONE` (a0b29b396) | ordering: single drain function in pointer order under `g_clk_cg_spinlock` into the ring read in order; a stuck line returns `IRQ_NONE` repeatedly → IRQ core disables it, so no livelock; a zero-length step ends the loop | PIO path in tasklet context does not `cond_resched` (not used: DMA mode on MT6739) |
| B4 clock refcount | `btif_dma_plat.c:287`, `btif_plat.c:360` counted before `clk_enable`, kept on failure | rollback on failure, no underflow on disable (a0b29b396) | count changes only with a successful enable/disable | — |
| B4 init failures ignored | `mtk_btif.c:1358` and Tx twin ignored DMA hw init and IRQ request | propagated: open fails, WMT function-on fails; IRQ request failure undoes and falls back to PIO (a0b29b396); `kthread_create` ERR_PTR (8086d67cf) | traced `hal_btif_dma_hw_init` → `_btif_rx/tx_dma_setup` → controller setup → `_btif_init` → `btif_open` → `mtk_wcn_btif_open` → STP open → func_on | — |
| B5 firmware EMI addresses | `mtk_wcn_consys_hw.c:837`, `stp_dbg_soc.c:216` (paged dump), `:384` (paged trace), `wmt_lib_get_fwinfor_from_emi` used firmware offsets/lengths into the 343 KiB mapping unchecked | one helper `mtk_wcn_consys_emi_range_get(offset, len)` (overflow-safe, `pr_err_once`, NULL) used by every caller, wrapper `wmt_plat_get_emi_virt_range` (fce77c4ed) | grep of every `pEmibaseaddr` / `emi_virt_addr_get` user: all go through the helper | firmware can still write anywhere in EMI it can master (EMI MPU is the boot chain's job; with patches 0184-0195 the shim programs it when `emi_mpu` is 1 or 2, WIFI_PORT_NOTES §3.8) |
| B5 0x408/0x40c through a 0x200 resource | `wmt_plat.h:223` DEBUG_CR1/2 read via the 0x200-byte reg[0] mapping | reads bounded by the mapped size (`mcu_size`), not read when outside; CONN debug reads only when confirmed on and no fault (fce77c4ed) | DT resource unchanged | DEBUG_CR1/2 values are lost from coredump logs (they were out-of-bounds reads) |
| EMI reservation contract | probe accepted any region; remap truncated an unaligned or high base; a small region was cleared beyond its end | reject unaligned (2 MiB), base > 13-bit field, size < 0xd5c00 (= 512 KiB Wi-Fi/FW + 0x55c00 WMT window) before the remap write and before any clear (642b37df0) | `MTK_WCN_CONSYS_EMI_MIN_SIZE` derived from the users: FW view at +0 (Wi-Fi's first 512 KiB), WMT window `CONSYS_EMI_MEM_SIZE` at +0x80000; BUILD_BUG_ON ties them | — |
| reset-callback lifetime | dispatch read the pointer and called it while `_unreg()` only cleared it (`wmt_lib.c:1568/1863`, wlan reg/unreg) → module text freed under an in-flight callback | rw_semaphore per kind, read-held per invocation, write-held by reg/unreg; contract in `wmt_exp.h` (eb55962a5) | see (r) and the deadlock analysis in the commit | a callback that blocks forever blocks `_unreg()` forever (by contract) |
| M1 paged-dump clamp | the clamp limited only the copy into the 32 KiB buffer; `dump_len` stayed unclamped and the "coredump end" `strnstr` scanned past the buffer for a firmware length > 32 KiB | `dump_len` clamped once, right after the `< 0` check; an over-long page is reported and not sent, as on stock (fce77c4ed) | every later use of `dump_len` sees the clamped value | — |
| M2 `wmt_dbg_read` count 0 | `(min(512, count) - 1) / 5` underflows; up to 642 bytes into `msg_info[512]` | (99a2ab85d) | arithmetic in the commit | — |
| M3 `flush_scheduled_work` | warning + stack dump on unload | private hif_sdio probe workqueue, flushed by name (cd4df9072) | the flush was the only barrier against a pending hif_sdio probe worker running module code; kept, without the system queue | — |
| M4 assert-string copies | `stp_dbg.c:397-405` 500-byte clamp at offset 17 of `info[501]`, head over-read; `:1743-1767` negative `remain_array_len` → huge memcpy | (0b6f01777) | bounds in the commit | — |
| M5 notes / parsing | see section (h) corrections | code 99a2ab85d; notes (h) | — | — |
| vendor extras | `osal_thread_create` NULL test of an ERR_PTR; `tx_timer` / `trigger_assert_timer` never deleted | 8086d67cf (also BTIF's identical test); 96fb041c5 (also `dmp_timer` stopped synchronously before its object is freed) | — | a caller re-arming a timer after deinit (none at module exit) |

Beyond the list (found while fixing): BTIF PIO Rx chunk accounting and Tx zero-length retry loop
(a0b29b396); `wmt_conf` parsers storing an uninitialised value (f51f074b9); hif_sdio unregistering an
SDIO driver it never registered (cd4df9072); the failed-hardware-reset success report (3ae02cd08). Noted,
not changed: the vendor `opfunc_pwr_on` HW_PWR_ON retry tests `retry-- == 0` with `retry` = 2, so a
failed CONSYS power-on is never retried there (only a failed STP init is, twice) — behaviour kept, and
with a latched fault it is the safe choice; the BTIF rx_notify-only spin (needs `/dev/btif`, LEGACY_UAPI).

Nothing outside the owned paths needs changing for these fixes. The wlan side should rely on the
contracts in (r); in particular it must handle an error from `mtk_wcn_consys_hw_wifi_paldo_ctrl()`.

### Follow-up: items from the Wi-Fi worker and the auditor (base `3ae02cd08`)

| item | verdict and evidence | commit | correctness argument | residual risk |
|---|---|---|---|---|
| 1 op lifetime on timeout | **confirmed.** Lifecycle at `3ae02cd08`: callers take an op from `rFreeOpQ` (`wmt_lib_get_free_op`), fill it, `wmt_lib_put_act_op` puts it in `rActiveOpQ`; synchronous (timeoutValue ≠ 0): the waiter returned it to `rFreeOpQ` after the wait **whatever the outcome**, mtk_wmtd only completed the signal; asynchronous: mtk_wmtd frees it after execution. On a timeout, or when `wmt_lib_cmb_rst` completed the running op's signal with -1, the op went back to the free queue while still queued (then in both queues, handed out twice) or running (parameters memset by the next user under the running handler; mtk_wmtd then completed a foreign op's signal or freed an op it no longer owned; handlers wrote through `au4OpData` pointers into the returned waiter's stack: REG_RW/EFUSE_RW `&value`, CMD_TEST/LPBK/BGW_DS/ADIE/ANT/patch buffers). All 22 callers pass a timeout except PWR_SV and the wmt_dev async op; BTM and PSM queues are asynchronous only (timeoutValue 0 at every put), not affected | `b52f9d9e2` | owner field FREE→QUEUED→RUNNING→DONE / ABANDONED under `wmt_op_own_lock`: the waiter frees only after DONE (and after `complete()` returned, which runs under the lock); an abandoned op belongs to mtk_wmtd, which drops it unexecuted if queued and frees it after the handler if running; ops pointing into the waiter's memory are only abandoned while queued, otherwise waited for (their handlers are bounded by STP/WMT command timeouts); the kick completes only a RUNNING op's signal; the queue drain completes queued ops as DONE(-1) or frees abandoned ones; no path frees an op that another party can still reach. Late result: logged, reported to nobody; a late successful FUNC_ON is undone by an asynchronous FUNC_OFF of the same type; other late results leave the state the handler recorded (an unconfirmed power-off stays a latched fault: POWER_ON + `g_pwr_off_unconfirmed`, so the next power-on still needs a confirmed off) | after a *successful* wait callers still read result fields from an op that is back in the FIFO free queue (vendor pattern; reuse needs 15 other allocations; integer fields only); proper fix: callers release the op themselves after reading (touches all 22 callers). A pointer-carrying op whose handler hangs forever blocks its waiter forever (by design: the alternative is stack corruption) |
| 2 reset vs function-off timing | **confirmed.** HW_RST waited 2 s (`MAX_GPIO_CTRL_TIME`) for an op that queues behind the interrupted op and itself runs the Wi-Fi function-off (driver halt lock: < 1 s normally, ~35 s worst); each timeout queued another HW_RST (10 × 2 s), RESET_END_FAIL was sent, then mtk_wmtd ran the queued resets one after the other | `cad57f14c` | HW_RST bound 90 s from the worst case (derivation in wmt_lib.h and the reset table above); a slow but progressing reset completes; retries only after an attempt that *completed* with an error; an abandoned attempt ends the loop (no second HW_RST behind a running one; a queued abandoned one is dropped, item 1); SW_RST keeps 18.5 s (no teardown, nothing queued before it) | a reset stuck for more than 90 s in one attempt ends with RESET_END_FAIL while its handler may still run; CONSYS state becomes defined only when that handler returns (fault rules); a reset whose worst case exceeds the Wi-Fi worker's 35 s estimate is abandoned at 90 s. Repeatedly *failing* attempts are retried: hard bound ≈ 10 × 110.5 s (~18 min) + RESET_START dispatch, realistically tens of seconds (section l, "Bound on RESET_END_FAIL"); 90 s is derived, not measured |
| 3 callback read twice | **refuted (already covered).** Sites that read and call a registered callback: `wmt_cdev_rstmsg_snd` (msgcb `fDrvRst[]`), `wmt_exp_wlan_probe_call` / `_remove_call` / `_bus_cnt_call` (wlan probe/remove/bus counter; callers wmt_func.c Wi-Fi on/off, wmt_dev.c bus counter) and the deferred probe in `mtk_wcn_wmt_wlan_reg` (under the downgraded write lock). Every read and call is inside the rw_semaphore read side since eb55962a5, so the pointer cannot change between check and call; `rstmsg_snd` now reads it once into a local (in 0365b2358). Not covered and out of scope: the STP event/rx callbacks (`mtk_wcn_stp_register_event_cb/_if_rx/_tx_event_cb`) and the SDIO/hif_sdio client callbacks: no module in this build registers them (BT/FM/GPS/ANT drivers are not built; wlan uses none) | — (0365b2358) | — | if the BT/FM/GPS STP drivers are ever added, their STP callbacks need the same treatment |
| 4 one END per START | **confirmed** (two defects): the "ongoing" exit cleared `WMT_STAT_RST_ON` of the running reset (overlapping resets, START, START, END, END); a reset started between the vendor's clearing of `WMT_STAT_RST_ON` and its END sent its START before the previous END; END went to callbacks registered mid-reset (END without START). Paths that were already right: unconfirmed power-off / failed hardware reset (retries, END_FAIL), failed BTIF reopen (SW_RST fails, retries, END_FAIL), op timeouts (item 2: END_FAIL) | `0365b2358` | `wmt_rst_lock` spans START…END; `wmt_rst_started` bit per type set at START delivery, cleared at END delivery and at (un)registration, both under the msgcb rwsem write side; END only to set bits; no exit between START and END. Unregistration during a reset: `_unreg` waits for an in-flight dispatch and clears the bit → that registration gets no END after `_unreg` returned (it left the protocol); registration during a reset → no END for it. Module unload: wmt_drv cannot be unloaded while the Wi-Fi driver (the only msgcb user) is loaded; a wmt_drv unload with no callback registered sends nothing | a callback blocked forever in RESET_START blocks the reset (and its END) forever — inherent to synchronous dispatch |
| 5 pre-flight report and mode | new (auditor request) | `82b6225a6` | section (s) | SPM POWERON_CONFIG_EN read evidence is a stock string only (call site not traced); the expected CONN_PWR_CON / protect values at cold boot are inferences from the stock powered-down state |

---

## (r) Exported behaviour that changed (contracts for the wlan worker)

| symbol | contract now | change vs `0edc2e997` |
|---|---|---|
| `mtk_wcn_wmt_msgcb_reg(type, cb)` / `mtk_wcn_wmt_msgcb_unreg(type)` | exactly as documented in `include/wmt_exp.h` above `mtk_wcn_wmt_wlan_reg`: (1) `_unreg()` returns only after no invocation of the unregistered callback is in progress and none can start; (2) callbacks run in process context (STP BTM thread for reset messages, mtk_wmtd or the registering thread for probe/remove) with no WMT spinlock held and may sleep; (3) registering while a dispatch of the previous callback is in flight is safe, `_reg()` waits; (4) a callback must not call `_reg()`/`_unreg()` of its own kind. `_unreg()` waits as long as a running invocation runs (e.g. RESET_START blocked on the adaptor's write lock until a pending WMT op times out) and for nothing else. Types accepted by `_unreg()`: up to `WMTDRV_TYPE_ANT` (as `_reg()`) | waits (was: pointer cleared, no wait); type range aligned |
| reset messages (msgcb), follow-up | contract point 5 in `wmt_exp.h`: one whole-chip reset at a time; every RESET_START delivered to a registered callback is followed by exactly one RESET_END or RESET_END_FAIL to the same registration on every path, unless it unregisters in between (no END after `_unreg()` returned); a registration made during a reset gets no END; timing as corrected in 75d1ca8e0: ≈ 90 s after the start of an abandoned attempt, otherwise hard bound ≈ 10 × 110.5 s (~18 min) + the START dispatch time, realistically tens of seconds; the adaptor does not depend on it (30 s writer timeout) | 0365b2358, 75d1ca8e0 |
| `mtk_wcn_wmt_func_on/off()` timeouts, follow-up | a function-on/off whose WMT op times out (18.5 s / 12 s) returns FALSE; the op is abandoned to mtk_wmtd and its late result is reported to nobody; a function-on that completes after its caller got FALSE is switched off again by WMT (asynchronous FUNC_OFF); a function-off that completes late leaves the function off | b52f9d9e2 |
| pre-flight mode (`mtk_wcn_mainline.preflight_only=1`) | `mtk_wcn_wmt_func_on()` returns FALSE ("pre-flight mode is active"), `func_off()` returns TRUE, `mtk_wcn_consys_hw_wifi_paldo_ctrl(1)` returns -EPERM; the BTIF device stays unbound | 82b6225a6 |
| new export (mtk_wcn_mainline.ko) | `mtk_wcn_mainline_preflight_only()`, `mtk_wcn_mainline_consys_preflight()` (62 exports) | 82b6225a6 |
| `mtk_wcn_wmt_wlan_reg(info)` / `mtk_wcn_wmt_wlan_unreg()` | same contract for the probe, remove and bus-counter get/clear callbacks; a registration racing with a function-on does not miss the deferred probe (`gWifiProbed` under the same lock; deferred probe runs under the read side) | as above |
| `mtk_wcn_consys_hw_wifi_paldo_ctrl(enable)` | returns 0 or a negative error. enable: -ENODEV before the consys probe; error if the rail could not be switched on, or a leftover from a failed earlier disable could not be cleared (vote then not taken). disable: error if `regulator_disable()` or the PMIC op-bit write failed — the vote is **kept** and the next call on this vote (disable again, or enable) finishes the disable first. Repeated enable / disable without a vote: 0, no-op | failed disable keeps the vote (was: dropped, regulator count lost); leftover handling new |
| `wmt_lib_get_fwinfor_from_emi(section, offset, buf, len)` | returns NULL as before; `buf == NULL` or `len == 0` → nothing copied; section 0 copies at most 1024 bytes; any source range outside the EMI window is not copied (buffer left untouched, logged once) | range checks new |
| `mtk_wcn_wmt_func_on/off()` (adaptor) | function-on also fails when CONN cannot be confirmed on, a CONN fault is latched and no confirmed off can be obtained, or the BTIF DMA channel does not reset within 1 ms; function-off may report failure when CONN is not confirmed off (WMT stays POWER_ON and retries the off before the next power-on) | new failure causes, no new call semantics |
| whole-chip reset (RESET_START/END to msgcb) | a failed hardware reset is retried up to 10 times and ends with `WMTRSTMSG_RESET_END_FAIL` instead of a software reset on unreset hardware | new failure outcome |
| `mtk_wcn_mainline_conn_pwr_on/off()` (mtk_wcn_mainline.ko, used by wmt_drv) | on: 0 only when confirmed on; -EBUSY (reference held, or fault latched and no confirmed off obtainable), -EIO (acks not set; off path ran), genpd error. off: 0 only when confirmed off or nothing was on; -EIO (not confirmed; fault latched) | -EIO/-EBUSY new |
| new: `mtk_wcn_mainline_conn_fault()`, `_conn_may_be_on()`, `_conn_confirmed_on()` | fault latched; reference held or fault; confirmed on and no fault | new exports (mtk_wcn_mainline.ko: 60) |
| `mtk_wcn_btif_open()` (btif.ko, used by wmt_drv) | fails (-ETIMEDOUT) when a DMA channel does not finish its warm reset; no silent PIO fallback in that case | new error |
| internal: `wmt_plat_read_cpupcr()` / `mtk_wcn_consys_read_cpupcr()` | 0 when CONN is not confirmed on (no CONN read) | new |

---

## (s) Pre-flight report and pre-flight-only mode (82b6225a6)

**Where.** `mtk_wcn_mainline_consys_preflight()` (mtk_wcn_mainline.c:520), called by the consys probe
(P/mtk_wcn_consys_hw.c:209, through the mt6739 ic op `consys_preflight`) after every provider is acquired
(glue probe: memory-region, reset control, infracfg syscon, PMIC regmap, SPM mapping, CONN power domain
attached without power-on; vendor: reg[0..3] mappings, regulator handles) and **before the probe's first
write** (EMI remap, EMI clear). It runs at every probe, in normal mode too.

**Log lines** (dev_info on the consys device, all prefixed `[CONSYS preflight] `, one block):
```
[CONSYS preflight] ---- begin (read only, before the first CONSYS write)[; pre-flight mode: nothing will be written] ----
[CONSYS preflight] PMIC 0x788 DCXO_CW00 = 0x....: XO_EXTBUF2_MODE as [4:3] = N, as [5:3] = N; bit 5 (XO_EXTBUF2_EN_M) = N
[CONSYS preflight] PMIC 0x44a = 0x....: RG_SRCLKEN_IN3_EN (bit 0) = N
[CONSYS preflight] SPM 0x000 POWERON_CONFIG_EN = 0x........: bit 0 = N
[CONSYS preflight] SPM 0x180 = 0x........, 0x184 = 0x........: CONN ack bit 1 = N / N
[CONSYS preflight] SPM 0x32c CONN_PWR_CON = 0x........: bits[4:0] = 0x.. (RST_B N, ISO N, PWR_ON N, PWR_ON_2ND N, CLK_DIS N), bits[15:8] = 0x..
[CONSYS preflight] TOPRGU 0x18 SWSYSRST = 0x........: bit 12 (CONN MCU reset) = N
[CONSYS preflight] INFRACFG_AO 0x380 EMI remap = 0x........
[CONSYS preflight] INFRACFG_AO 0x228 TOPAXI_PROTECTSTA1 = 0x........: CONN bits 13/14 = N/N
[CONSYS preflight] PMIC 0x1a58 = 0x....: LDO_VCN18_CON0.EN (bit 0) = N      (and 0x1a5a, 0x1b1e, 0x1b24, 0x1b8a, 0x1b90)
[CONSYS preflight] regulator vcn18: enabled N, NNNNNNN uV                   (and vcn28, vcn33_bt, vcn33_wifi)
[CONSYS preflight] ---- end ----
```
then one dev_warn per assumption that does not hold, each starting `[CONSYS preflight] MISMATCH:`.
Other lines expected in pre-flight mode: `mtk_btif ...: pre-flight mode (mtk_wcn_mainline.preflight_only=1):
BTIF not set up`; the consys probe's `pre-flight mode (mtk_wcn_mainline.preflight_only=1): consys probe
stops after the report, nothing written; Wi-Fi cannot be switched on` (error level, intended); `in-kernel
launcher: pre-flight mode, FW log mode word untouched` (37f626e50).

**Expected values** (phase1/02-soc-dependencies.md; I = inferred, V = verified):

| value | expected | evidence | mismatch line |
|---|---|---|---|
| 0x788 [4:3] (XO_EXTBUF2_MODE) | 3 (§12 lists [5:3]: both decodes are printed; `pmic_fields_clkbuf.txt`: mode at shift 3, EN_M at bit 5) | I (strong), §4.3, §12 item 8: preloader sets it, stock never writes it | yes |
| 0x44a bit 0 (RG_SRCLKEN_IN3_EN) | 1 | I, §4.3, §12 item 8 | yes |
| SPM POWERON_CONFIG_EN bit 0 | 1 (stock value 0x0b160001) | I, §4.3, §12 item 1 (no kernel writer) | yes |
| SPM 0x180/0x184 bit 1 | 0 / 0 (domain off, KEEP_DEFAULT_OFF) | V for the stock off state, §4.2, §12 item 2 | yes; a set ack also latches the CONN fault (glue probe) |
| CONN_PWR_CON [4:0] | 0x12 (ISO + CLK_DIS) | I for cold boot (V only for the stock Wi-Fi-down state), §12 item 2 | yes |
| 0x228 bits 13/14 | set (0x6000) | I for cold boot (V for the stock down state), §4.2 O2b, §12 item 4 | yes |
| INFRACFG_AO 0x380 | 0 or `((base >> 21) & 0x1fff) | BIT(13)` = 0x23bc for 0x77800000 | V (formula), §12 item 3 | yes |
| TOPRGU bit 12 | unknown at kernel entry (0 while running on stock, §12 item 5) | — | log only |
| six PMIC op-mode fields, four rails | what LK leaves (§12 item 7: "capture right after boot") | — | log only |

Read side effects: every register is read the way the stock kernel or a mainline driver reads it in
normal operation (evidence per register in the comment above the function: stock disassembly addresses
for 0x788 and 0x44a, stock read-modify-write for the op-mode fields, TOPRGU, EMI remap and CONN_PWR_CON,
stock/mtk-pm-domains polls for the acks and 0x228, mt6357-regulator for the rails). SPM
POWERON_CONFIG_EN is supported only by the stock kernel string `[ccci%d/cif]AP_POWERON_CONFIG_EN = 0x%x`
(its CCCI debug dump reads it; the call site and address were not traced) and by its nature (key-
protected configuration register, not a status register): included, with that caveat. TOPRGU is read
through the consys driver's existing reg[1] mapping, SPM through the glue's reg[3] mapping, INFRACFG_AO
and the PMIC through their regmaps; no new mapping exists.

**Pre-flight-only mode.** Module parameter `mtk_wcn_mainline.preflight_only` (bool, 0444). It is a shim
parameter, not a wmt_drv one, because btif.ko is loaded (and probed) before wmt_drv.ko and both depend on
the shim. When set:
- consys probe: the report, then return 0 — no EMI remap, no EMI ioremap/clear, no pinctrl, no reset
  control store; remove(): no power operation;
- BTIF probe: returns -ENODEV before `clk_get`/`clk_prepare`, register and IRQ mapping (unbound device;
  every BTIF entry point fails);
- every glue write refuses with -EPERM (CONN power-on/off, CONN MCU reset, EMI remap, PMIC op-mode write,
  INFRACFG write); rail votes refuse to switch on; `reg_ctrl(1)` refuses, `reg_ctrl(0)` is a no-op;
  `mtk_wcn_wmt_func_on()` fails with "pre-flight mode is active (mtk_wcn_mainline.preflight_only=1):
  function on (type N) refused".
Writes that still happen, all by generic providers at their own probe/initcalls, independent of these
modules (checked against the code):
- the regulator core when the MT6357 regulators register (machine constraints: possible vsel write or
  enable of always-on/boot-on rails, as the SoC notes describe), and the PMIC wrapper/MFD init;
- **mtk-pm-domains does not write CONN at all**: CONN is `MTK_SCPD_KEEP_DEFAULT_OFF`
  (drivers/pmdomain/mediatek/mt6739-pm-domains.h). For such a domain `scpsys_add_one_domain()`
  (mtk-pm-domains.c:992–1002) only *reads* its status (`scpsys_domain_is_on()`) and, if it is on, logs
  "A default off power domain has been ON"; it never calls `power_on`, and registers it with
  `pm_genpd_init(..., is_off = true)` (:1017–1018). genpd's late "power off unused domains" pass
  (`genpd_power_off_unused`, late_initcall_sync) then skips it, because `genpd_power_off()` returns at
  once for a domain whose status is off (pmdomain/core.c:966). A CONN domain left on by the preloader
  therefore stays on, untouched, and our probe latches the CONN fault. (Other domains, not
  KEEP_DEFAULT_OFF, are powered on at probe and may be switched off by that pass; none is CONSYS-related.)
- not happening on this board: the clock framework's unused-clock disable and the regulator core's late
  "disable unused regulators" cleanup, because `clk_ignore_unused` and `regulator_ignore_unused` are on
  the forced command line (solis_defconfig `CONFIG_CMDLINE`, `CONFIG_CMDLINE_FORCE=y`).
From our modules: none — no pinctrl state is applied by the driver core (neither the consys nor the btif
node has `pinctrl-names`), the genpd attach of conn-power does not power the domain, the in-kernel
launcher skips its FW log mode write (37f626e50; before that it found no EMI mapping and logged "EMI base
address is NULL" / "get vir address fail", writing nothing), and the only register accesses are the reads
listed above (plus the glue probe's ack read).

Footnote: every PMIC read is itself a command written to the PMIC wrapper (PWRAP WACS2 request
registers), the same mechanism the board port's Stage 2 already uses for its register reads. So "writes
nothing" means: no write to CONSYS, its rails, its power domain, its reset, the EMI remap or BTIF.

**Autoload: none on this board** (checked). `out/modules/lib/modules/7.3.6-solis-wifi7/modules.alias`
(and `modinfo` of the modules built in out/build-wmt) has no OF alias for any of the five modules; its
only entries for them are twelve `sdio:c*v037Ad....*`
aliases of wmt_drv (hif_sdio's table for MediaTek combo SDIO chips, vendor 0x037a), which match only
an SDIO card of such a chip — Solis has none (its CONSYS is not on SDIO). In the source: the consys
(`mediatek,mt6739-consys`) and btif (`mediatek,btif`) OF tables have no `MODULE_DEVICE_TABLE`;
wmt_detect's OF table (`mediatek,connectivity-combo`, with `MODULE_DEVICE_TABLE`) is compiled only with
`MTK_WCN_COMBO_CHIP_SUPPORT`, which the SoC build does not define; mtk_wcn_mainline, wlan_drv_gen2 and
wmt_chrdev_wifi have no device table. So the modules load only when something runs `modprobe`
explicitly (btif and mtk_wcn_mainline as dependencies of wmt_drv).

**First-trial usage.** The kernel command line cannot carry the parameter on this board:
`CONFIG_CMDLINE_FORCE=y` (solis_defconfig) makes the kernel ignore the bootloader's arguments. Use the
modprobe argument below, or an `options mtk_wcn_mainline preflight_only=1` line in modprobe.d. If
mtk_wcn_mainline is already loaded without the parameter, unload the three modules first.
```
modprobe mtk_wcn_mainline preflight_only=1
modprobe wmt_drv                 # pulls in btif; BTIF stays unbound, consys probe logs the report
dmesg | grep -e '\[CONSYS preflight\]' -e 'pre-flight'
cat /sys/module/mtk_wcn_mainline/parameters/preflight_only   # Y
rmmod wmt_drv btif mtk_wcn_mainline
modprobe wmt_drv                 # normal load
```
Stop before the normal load if a MISMATCH line names XO_WCN, SRCLKEN_IN3, the SPM write-enable or the
EMI remap (WIFI_PORT_NOTES TA3; that document also stops on a CONN-ack MISMATCH for a first trial).

---

## Logs, files, verification

Logs (`wifi7/logs/`), `fix-wmt` follow-up:
- `fix-wmt-build2.log` — tip `82b6225a6`, same procedure as `fix-wmt-build.log` (default
  configuration, mediatek objects deleted, `zImage dtbs modules`); results in section (g).
- `fix-wmt-build3.log` — tip `37f626e50` (corrections), same procedure; results in section (g).

Logs (`wifi7/logs/`), `fix-wmt` pass:
- `fix-wmt-build.log` — tip `3ae02cd08`: `make O=out/build-wmt solis_defconfig solis_wifi.config`
  (config lines for MTK_BTIF/MTK_COMBO* in the header), all objects under drivers/misc/mediatek
  deleted, `make -j6 zImage dtbs modules`: rc=0, 0 errors, modpost clean, 85 warnings in owned
  directories (section g). Export counts: btif 13, wmt_drv 78, mtk_wcn_mainline 60.
- `fix-wmt-build-options.log` — same tip, the default config plus `MTK_COMBO_LEGACY_UAPI=y` and
  `MTK_COMBO_DEBUG_PROC=y` (merge_config + olddefconfig), objects deleted, full build: rc=0, modpost
  clean, identical warnings. Afterwards the default config was regenerated (byte-identical to the one
  of the default build) and zImage/modules rebuilt, so out/build-wmt holds the default build.
- Scratch: `wifi7/tmp/wmt/fix-warn.base` / `fix-warn.final` / `fix-warn.options` (normalised warning
  lists), `fix-baseline.log` (baseline build of `0edc2e997`), `wifi7/tmp/wmt/fix/` (helper scripts,
  commit-message drafts).

Definition-of-done checks for `fix-wmt`: `git status --short` empty; `git diff --name-only
0edc2e997..fix-wmt` lists only files under `drivers/misc/mediatek/{btif,connectivity/wmt,include}/`
and `drivers/misc/mediatek/mtk_wcn_mainline.c` (no Kconfig/Makefile touched, nothing under
`connectivity/wlan`, DTS, pmdomain or watchdog); no `-w`/`-Wno-*`/`-fpermissive`/`KBUILD_MODPOST_WARN`/
`LINUX_VERSION_CODE` added; no file I/O from kernel context added.

Earlier logs:
- `wmt-final-build.log` — `make O=out/build-wmt -j6 zImage dtbs modules` at tip `bb93d6206`, config
  regenerated from the fragments (header lines), all objects under drivers/misc/mediatek deleted
  first: **rc=0, 0 errors, 86 warnings** (section g); zImage and all dtbs incl.
  `mt6739-skyroam-solis-lite-wifi.dtb` built.
- `wmt-modpost.log` — modpost output (only "MODPOST Module.symvers"; `KBUILD_MODPOST_WARN` not set);
  every undefined symbol of btif.ko (77), wmt_drv.ko (212), mtk_wcn_mainline.ko (40) found in
  Module.symvers; exports btif 13, wmt_drv 78 (identical to stock), mtk_wcn_mainline 57; modinfo
  (`wmt_drv` depends on `btif,mtk_wcn_mainline,zlib_deflate`; `btif` on `mtk_wcn_mainline`).
- `wmt-both-options-on-build.log` — modules with `MTK_COMBO_LEGACY_UAPI=y` and
  `MTK_COMBO_DEBUG_PROC=y` (second pass in out/build-wmt after the final build; afterwards the default
  config was restored and the modules rebuilt, so out/build-wmt holds the default build): rc=0,
  modpost clean, 86 warnings identical to the default build.
- `wmt-initial-full-build.log` — first full build of the API port (historical).

Note: the first both-on attempt failed at modpost (`dev_pm_genpd_add/remove_notifier` undefined)
because `out/build-wmt/vmlinux` was still the pre-SoC-fragment image; the final full build rebuilt
vmlinux with `PM_GENERIC_DOMAINS`, after which modpost is clean. Not a source problem.

Config: `wifi7/config/wifi-mtk.fragment` (MTK_BTIF=m, MTK_COMBO=m, MTK_COMBO_CHIP_CONSYS_6739=y,
MTK_COMBO_WIFI=m, MTK_COMBO_LEGACY_UAPI and MTK_COMBO_DEBUG_PROC not set, with comments). The worker
build additionally unsets `CONFIG_MTK_COMBO_WIFI` (`wifi7/tmp/wmt/no-wifi.fragment`) because
`connectivity/wlan/` in this worktree is the unported vendor import (the wlan worker's branch builds
it).

Definition-of-done checks at the tip: `git status --short` empty; `git diff --stat wifi-soc..wifi-wmt --
drivers/misc/mediatek/connectivity/wlan` empty; every changed path is under
`drivers/misc/mediatek/{Kconfig,Makefile,btif/,connectivity/Makefile,connectivity/wmt/,include/,mtk_wcn_mainline.c}`;
`grep -rnE 'filp_open|kernel_read|kernel_write|vfs_read|vfs_write|set_fs|get_fs'` over the owned
directories: no hits; no `-w`/`-Wno-*`/`-fpermissive`/`KBUILD_MODPOST_WARN`/`LINUX_VERSION_CODE` added.

Verified (commands run): build/link/modpost of the three modules and the full kernel in both option
settings; warning diff; export list identical to stock; function list (section i); the stock binary's
`polling_consys_chipid` compares with 0x699 and `mtk_wcn_soc_sw_init` has no EFUSE ON; the pristine
vendor wlan/adaptor Makefiles (section o); vendor snapshots for an EMI-remap field mask (none);
BPI-R2 launcher algorithm (section e).

Assumed / not verified (no hardware): every runtime behaviour, in particular the CONN power domain
sequence and its confirmation, the regulator/PMIC writes, the EMI remap old value, the ROM patch
header values on this unit (C.2 says `hdr[23]` = 0 and the chip FW version low byte must be 0),
the chip ID read 0x0699, the boot-chain state of XO_WCN, EMI MPU and SPM POWERON_CONFIG_EN; that the
timed-out-op race (section h) does not trigger in practice.
