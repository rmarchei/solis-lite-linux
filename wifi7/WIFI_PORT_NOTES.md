# Wi-Fi port for the Skyroam Solis Lite (MT6739 CONSYS + MT6625LN) on mainline Linux 7.3.6

Top-level technical notes for the series in `wifi7/`: the map and the verdict sheet over the worker notes. All paths are
relative to `wifi7/` (`$W7`) unless they start with `../` (the outer repository, read only at commit 385747c).
Commits are cited as "subject (sha)", with the SHA on the integrated branch `wifi`; the audit fixes also carry their patch number ("0107").

Commits that are not on `wifi` are always labelled as such:
- 385747c (outer repository: the base snapshot);
- the vendor source commits (§2.4);
- the audited tree 0edc2e997 (pre-rebase history);
- the fix-branch source tips 37f626e50 (`fix-wmt`) and 51e16c387 (`fix-wlan`), named only where provenance is described.

`patches/AUDIT-FIX-MAP.txt` maps every fix-branch SHA to its `wifi` SHA.

---

## 0. Status

| | |
| :-- | :-- |
| What | MediaTek's GPL connectivity stack for the MT6739 SoC: BTIF transport, WMT common driver, `/dev/wmtWifi` adaptor and gen2 cfg80211 Wi-Fi driver. It is forward-ported from vendor 4.4 to mainline 7.3.6 (32-bit ARM), with new SoC glue (CONN power domain, CONN MCU reset, DT, MT6357 regulators, reserved EMI). It sits on top of the board team's Rev 7 base (16 patches). |
| Handed over | Branch `wifi` in `src/linux-7.3.6`, 155 commits on tag `solis-base-r7`. |
| `wifi` tip | `b830251e495d3111176c1168a77f763129e89200` |
| `wifi` tree | `5c9f32648bb10d52539efa813b292d2fee8d4be7` |
| Base | Tag `solis-base-r7` = 61ada060a, tree `9aeb7a546ab98d296afc4baa6309d19b524aa9ac` = `v7.3.6-pristine` (tree `bc4caf7c84845bbd19117a4986759bb29508a0c0`) + `base-patches/0001-0016`. These are a byte-identical snapshot of outer-repository commit `385747ccdd57efd1769696ecde0938d8818d3ed6` ("kernel7: Stage 2 (Rev 7) eMMC/pinctrl/PMIC/RTC verified live (Trial #4)"), `kernel7/patches/`. |
| Patches | `patches/0017` … `patches/0171`: 155 patches (series, `README.md`, `AUDIT-FIX-MAP.txt`). Groups: import 0017-0024 (8), SoC glue 0025-0029 (5), BTIF + WMT 0030-0065 (36), Wi-Fi 0066-0105 (40), config 0106 (1), audit & hardware fixes 0107-0171 (65). |
| sha256 of `patches/SHA256SUMS` | `e8539893a664c679871f096a2901e13b05e20f35d11d4abeed6bb8bdaef99cba` |
| sha256 of `base-patches/SHA256SUMS` | `a401d35dd9a6041822bbcbcf9fe053c8801fac78099c5c8b78c135b909b0edf3` |
| Kernel release | `7.3.6-solis-wifi7`. MODVERSIONS is off, so the zImage, the DTB and the modules of one build belong together (§7.4). Every module's vermagic is `7.3.6-solis-wifi7 SMP mod_unload ARMv7 p2v8` (`out/RELEASE.txt`). |
| Toolchain | `arm-linux-gnueabi-gcc (GCC) 14.2.0` from `../kernel7/toolchain` (`env.sh`). The build is deterministic (`KBUILD_BUILD_TIMESTAMP`, `SOURCE_DATE_EPOCH`, `LOCALVERSION=`). |
| Artefacts | `out/boot/`, `out/modules/lib/modules/7.3.6-solis-wifi7/`, `out/firmware/` (not redistributable). Identity sheet: `out/MANIFEST.txt`. Checksums: `out/SHA256SUMS`. |

| Artefact (`out/`) | sha256 |
| :-- | :-- |
| `boot/zImage` | `d1d2c7f6b77b903b0d6f439c4cebabb69cf14ca3220486be5447764a39546215` |
| `boot/mt6739-skyroam-solis-lite.dtb` | `cb93aa9c28d9611f846d5e8cf7c1b9bdbb08b3e5af3af1edb02609c320aff177` |
| `boot/mt6739-skyroam-solis-lite-stage2.dtb` | `4bfb1214ccafea743842015688b28c0588a54d1327567994e34f936daaaf2018` |
| `boot/mt6739-skyroam-solis-lite-wifi.dtb` | `c877c3adf7aa5658aa5654c98da2ddf24d542d4ee7b764724f0b31a2fda423bd` |
| `…/kernel/drivers/misc/mediatek/mtk_wcn_mainline.ko` | `a08917355294feb35a87bdef2c2beda65364d0093f11d2d1c5000e91ceb13adc` |
| `…/kernel/drivers/misc/mediatek/btif/common/btif.ko` | `a085573b0b7388aea7edcd8633864fd879c1cd80ad76d044fdbf3d06544efece` |
| `…/kernel/drivers/misc/mediatek/connectivity/wmt/wmt_drv.ko` | `4f93d068bfced232ec68c30dd9c27cf2f2709548efe0ce43e47aecb2a6adb26e` |
| `…/kernel/drivers/misc/mediatek/connectivity/wlan/adaptor/wmt_chrdev_wifi.ko` | `3dd9f1fcd48f117d75030ce15ec65925581dbcc2e6f51bdd5679e6e7342e8ec2` |
| `…/kernel/drivers/misc/mediatek/connectivity/wlan/gen2/wlan_drv_gen2.ko` | `197b51a6106f810c4f809399a8025ff6c2abc81e5b64c7ea0b5614a0d4c5b354` |
| `…/kernel/lib/zlib_deflate/zlib_deflate.ko` | `7dc914d6f25c8ab067e238377c0af69203bb7fcf308d003757ebb471aa28a154` |

`…` is `modules/lib/modules/7.3.6-solis-wifi7`. All ten hashes were re-computed for this document with `sha256sum` and match `out/MANIFEST.txt`. `out/SHA256SUMS` and `patches/SHA256SUMS` verify.

**Verification verdict** (`logs/verify-summary.txt`, `tools/verify-from-pristine.sh` at 2026-11-25T20:06:43Z, wifi tip `b830251e4`): "RESULT: trees identical, build OK, all binaries byte-identical". In detail:
- the tarball sha256 is correct;
- the tree after the base patches equals `solis-base-r7^{tree}`, and the tree after all 155 patches equals `wifi^{tree}`;
- the from-scratch build exits 0 with 0 errors and 125 warnings;
- 12 of 12 binaries are byte-identical to `out/`;
- the ODM overlay check passes on all three DTBs;
- offline verbatim-extracted host regression suites (`tools/test-psm-regression.py`, `logs/psm-regression.txt`: 39/39 PASS; `tools/test-i2c-regression.py`, `logs/i2c-regression.txt`: 14/14 PASS; `tools/test-wlan-regression.py`, `logs/wlan-regression.txt`: 11/11 PASS against live staged `regulatory.db`) pass 64/64 checks.
- repacked read-only trial image `out/boot_mainline7_wifi.img` (`13445120 bytes`, sha256 `e05a4dcbf1769e03106579473e1cc0f8c02e9688827951a5354e1109c214727a`, verified byte-identical across differing host umasks) passes `mkbootimg_solis.py check` (`mmcblk.default_ro_main=1`, 0 SSH keys).

**What it proves**: the exported series applied to pristine 7.3.6 reproduces exactly the reviewed tree and exactly the shipped binaries.

**State.**
- **Live Step 1 (`preflight_only=1`, read-only) PASSED on physical Solis Lite silicon** (`logs_trial_step1/` on `04679dea4`, and clean re-check `logs_trial_step1_recheck/` on `9ad76c4a6`):
  - Read-only `[CONSYS preflight]` passed with **0 `MISMATCH` lines** and **0 fault latches**; `consys@77800000` reserved cleanly with `/proc/iomem` hole; `mmcblk0/force_ro = 1`; `conn off-0`; all 4 VCN rails off at exact voltages; all 15 CONSYS/WB pins (GPIO56, 57, 136, 142–153) confirmed mode 1 via `/sys/kernel/debug/pinctrl/*/pins`.
  - Clean `rmmod wmt_drv btif mtk_wcn_mainline` completed with `rc=0` in 1.7 ms; device rebooted cleanly back to Stock Android 8.1.
- **Live Step 2 PASSED on physical MT6739 + MT6625LN silicon (`b830251e4`, Codex explicit `GO` on `e05a4dcb…`, `logs_trial_step2/`):**
  - **58/58 hard checks passed (`exit 0`, `0` kernel warnings, `Not tainted`, `0` regulatory warnings, `0` forbidden/trouble strings).**
  - **Pre-check & normal load:** `consys@77800000` reserved with `/proc/iomem` hole, `mmcblk0/force_ro = 1`, `conn off`, normal `modprobe` chain (`mtk_wcn_mainline -> wmt_drv -> wmt_chrdev_wifi -> wlan_drv_gen2`), `EMI remap INFRACFG_AO+0x380: old 0x00000000, vendor value 0x000023bc`, `iw reg set DE` accepted with zero subband-truncation warnings.
  - **Cycle 1 ON & dual-band live scan:** `CONSYS-HW-PWR-ON finish(0)`, `retry(8)consys chipId(0x00000699)`, `SOC_CONSYS.E2 (0x8b00/0x8a00)`, both ROM patches downloaded (`ROMv2_lm_patch_1_1_hdr.bin` `1/2` + `1_0` `2/2`, `frag(320, 724) ok` + `frag(180, 891) ok`), `WIFI_RAM_CODE_6755`, 1024-byte NVRAM (`NVRAM 5G Enable(1)`), `ProductID: 0x6571 FwVer: 0xb01.8d`, `wlan0` registered, `WMT turn on WIFI success!`, `conn` active, `vcn18`/`vcn33_bt`/`vcn33_wifi` `use=1` (`vcn28` released). Live `iw dev wlan0 scan` found **14 APs** (**10 on 2.4 GHz**, **4 on 5 GHz**: 2437, 2442, 2457, 2462, 2472, 5180, 5220 MHz; raw scan kept strictly in gitignored `logs_trial_step2/`).
  - **Cycle 1 OFF -> Cycle 2 ON/OFF -> unload:** Clean `CONSYS-HW-PWR-OFF finish(0)`, `WMT turn off WIFI OK!`, `wlan0` gone, `conn off`, all `vcn*` rails `use=0`. Cycle 2 cleanly powered CONSYS back on (`chipId 0x00000699`, both ROM patches re-downloaded from WMT's cached patch list `frag(320, 724) ok` + `frag(180, 891) ok`, `WIFI_RAM_CODE_6755` + NVRAM reloaded, `wlan0` up), then powered cleanly back off (`conn off`, `vcn* use=0`). Clean `modprobe -r` unloaded all 5 modules (`lsmod` empty, `Not tainted`, `0` warnings; `vsnprintf` and `vfree` bugs fixed in Patch `0168` verified gone). Patch `0169` I2C parity ran 67 clean I2C1 transfers on `leds-et6034a` (`CLOCK_DIV = 0x0404`, `CONTROL = 0x032c`, `dma->main`) with 0 errors. Device rebooted cleanly back to Stock Android (`para = 75d35621…`).
  - **Early-boot freeze stability update (Patch `0169` — 12/12 consecutive freeze-free boots):**
    - Following Step 2 on `b830251e4`, two 5-boot automated recovery stability batches (10 additional boots, 35 s live hold each, 167 I2C1 transfers/boot, gitignored `logs_trial_stability/`) plus Step 2 and the Rev 14 Debian+Wi-Fi live boot all booted cleanly with **0 freezes (12/12 consecutive clean boots since Patch `0169`**, vs ~31–37% pre-`0169` freeze rate).
    - Patch `0170` live boot telemetry confirmed `armpll_ll con0=0xb00001e1 con1=0x811244ec (~949999 kHz) mcucfg_mux=0x100 ckdiv1=0x0` and `mtk-wdt inherited: mode 0x5d length 0x5000 status 0x0 req_mode 0x3a0033 req_irq_en 0x3a0030`.
  - **Patch `0172`–`0173` & Unified `kernel7` Rev 14–15 Debian 13.8 + Wi-Fi (STA + AP) LIVE PASS:**
    - Patch `0172` (`patches/0172-wlan_gen2-stop-dumping-RegInfo-aucMacAddr-in-glLoadNvram.patch`, verified by `WLAN-0c` in `tools/test-wlan-regression.py`) removes `DBGLOG_MEM8_IE_ONE_LINE(INIT, INFO, "RegInfo", ...)` in `glLoadNvram()`, eliminating both the unit MAC leak to `dmesg`/`pstore` and a `REG_INFO_T` over-read.
    - Patch `0173` (`patches/0173-wlan_gen2-align-WIPHY_FLAG_PS_ON_BY_DEFAULT-with-initial-firmware-PS.patch`, verified by `WLAN-0d` in `tools/test-wlan-regression.py`) preserves `WIPHY_FLAG_PS_ON_BY_DEFAULT` in `gl_init.c` and `gl_p2p.c` when `CFG_INIT_POWER_SAVE_PROF != ENUM_PSP_CONTINUOUS_ACTIVE` under `CFG_SUPPORT_PWR_MGT`, keeping cfg80211's `wdev->ps` aligned with firmware's initial `ENUM_PSP_FAST_SWITCH` so `iw dev wlan0 get power_save` reports `Power save: on` initially and the very first `iw dev wlan0 set power_save off` immediately transitions the firmware to `CAM (0)`.
    - The unified `kernel7` Rev 14 build (`../kernel7/boot_mainline7_debian_wifi.img` `b674a9ae…` + blob-free `debian.img` `851134be…`) passed Codex `GO` and live silicon testing (STA scan 16 APs + AP `hostapd` `ap0` ch 6 + clean teardowns). Rev 15 (`38981621…` + `2fda12ed…`) passed Codex `GO` and live silicon verification of Patch `0173` (`initial: Power save: on` -> first `set power_save off` logged `Set Wi-Fi PS mode to CAM (0)` -> `set power_save on` logged `Set Wi-Fi PS mode to FAST PS (2)`), `wifi_white` LED hook, and battery/charger telemetry. See `../kernel7/PORT_NOTES.md`.
- Every audit finding is answered (§1). The 27 audit-fix commits are 0107-0133:
  - 0107-0124: 18 on the WMT/BTIF/SoC side, of which 0121-0124 are follow-ups found after the audit;
  - 0125-0131: 7 on the WLAN side, of which 0131 is a follow-up;
  - 0132-0133: the 2 late WMT commits.

  Totals:
  - 17 findings: 12 from the audit (B1-B6, I1-I6) and 5 minors from the port's internal review (M1-M5). B1 was fixed by the base rebase and the amended config commit (0106); I6 by the bring-up notes and 0124; all others by the audit-fix commits.
  - 8 follow-ups found by the port's own review: F1-F8 (§1.3), including the two late items F7 (reset-bound text, 0132) and F8 (pre-flight launcher guard, 0133). F3 was refuted.
  - 27 commits: 14 audit fixes (0107-0120), 4 WMT follow-ups (0121-0124), 6 WLAN audit fixes (0125-0130), 1 WLAN follow-up (0131) and 2 late WMT commits (0132-0133).
- The author does not give a GO; that is the auditor's call.

**Evidence classes used throughout.**
- **S**: derived from the stock binaries, firmware or DT, or seen on the running stock system (worker notes in `phase1/`).
- **L**: proven live under mainline on this device by the board team (Trial #3 or #4, `../kernel7/PORT_NOTES.md` @385747c §13).
- **C**: checked statically here (code reading, build, DTB comparison). Not executed.
- **I**: inferred.
- **U**: unknown until measured on the device.

**Check on the device before and during the first trial.** Details and abort criteria are in §10.2.
- Step 1 needs no module loaded.
- Steps 2-6 are read by the **pre-flight load**: `modprobe mtk_wcn_mainline preflight_only=1`, then `modprobe wmt_drv`.
  - The consys probe prints a read-only `[CONSYS preflight]` report before its first write, and in this mode writes nothing (67795daf9, 0124, §10.2 TA3).
  - Then unload, and only then do the normal load.
  - Every expected value below is an inference from the stock analysis (I).

1. `OF: reserved mem: 0x77800000..0x779fffff (2048 KiB) nomap non-reusable consys@77800000`, with no "failed to reserve" and no "OVERLAP DETECTED". `/proc/iomem` has a hole there. (**Verified live in Step 1.**)
2. CONN is off at entry: no "A default off power domain has been ON". Pre-flight: CONN ack bit 1 = `0 / 0`, `CONN_PWR_CON` bits[4:0] = `0x12`, `TOPAXI_PROTECTSTA1` CONN bits 13/14 = `0/0` (cold-boot POR, observed `0xfe1f99b8` live on MT6739) or `1/1` (post-`scpsys_power_off()`), never half-set; once CONN has ever been powered on in this boot (`conn_ever_powered = true`, Patch `0162`), every subsequent off check strictly requires `1/1`. (**Verified live in Step 1.**)
3. Pre-flight: `SPM 0x000 POWERON_CONFIG_EN`: bit 0 = 1 (observed `0x00000001` live). (**Verified live in Step 1.**)
4. **26 MHz XO_WCN**: pre-flight `PMIC 0x788 DCXO_CW00 = 0x4e1d: XO_EXTBUF2_MODE as [4:3] = 3 …`. `PMIC 0x44a RG_SRCLKEN_IN3_EN` (bit 0) is hardware-driven by PMIC-WRAP DCXO auto-control (`DCXO_CONN_ADR0/WDATA0/ADR1/WDATA1 = 0x44a 0 44a 1`, `PWRAP+0x188 DCXO_EN = 0x2`, configured by preloader and preserved by mainline `pwrap_mt6739`): it reads `0` at cold boot while CONN is off and switches to `1` automatically when CONN powers on and asserts `SRCLKEN` (logged informational; Patch `0162`). (**Verified live in Step 1 & Stock Android.**)
5. Pre-flight: `INFRACFG_AO 0x380 EMI remap = 0x00000000` (or `0x000023bc`). (**Verified live in Step 1.**)
6. Record the rest of the pre-flight report: TOPRGU SWSYSRST bit 12, the six op-mode fields, the four rails. Also record `regulator_summary` and the pinmux mode of GPIO142-153, 56, 57 and 136 (mode 1 in `/sys/kernel/debug/pinctrl/*/pins`; `pinmux-pins` reports ownership only). (**Verified live in Step 1: 15/15 pins mode 1.**)
   **Any `[CONSYS preflight] MISMATCH:` line (XO_WCN, SPM write-enable, CONN acks, CONN_PWR_CON, bus protect, EMI remap) or any required read failure: stop. Do not do the normal load.**
7. After the normal `modprobe` (without the parameter), before Wi-Fi on:
   - CONN is still off, and `genpd:0:18070000.consys:conn-power` is attached and suspended.
   - The EMI remap log reads `EMI remap INFRACFG_AO+0x380: old 0x00000000` (or `0x000023bc`) `, vendor value 0x000023bc`.
   - There is no "EMI remap read back … expected" error.
8. At the first `printf 1 > /dev/wmtWifi`:
   - `retry(N)consys chipId(0x00000699)`. One preceding `Read CONSYS chipId(0x00000000)` is normal; stock did the same.
   - `CONSYS-HW-REG-CTRL(0x00000001),finish`.
   - `patch search: ROMv2_lm_patch_1_1_hdr.bin: seq 1/2, address 0x000af0, …` and `…_1_0_hdr.bin: seq 2/2, address 0x000600, …`. A "patch search: N of M patches found" line means failure (§11 row 12).
   - `wlan0` appears.
   - None of these may appear: "NOT confirmed", "fault latched", "deliberately leaked", "still busy after", "Maybe has a consys power on issue".
9. After `printf 0`: CONN is off in `pm_genpd_summary`, and the vcn18, vcn33_bt and vcn33_wifi use counts are back to 0.
10. Set the country (`iw reg set XX`) before associating. TX power is not limited by the regulatory core (§5).

---

## 1. Audit response (findings on the audited tree 0edc2e997, pre-rebase history, not on `wifi`)

How the "Verification" column was done, unless a row says more:
- **WMT/BTIF rows**: the WMT worker read the failing path before and after the fix (`phase2/wmt-port-notes.md` §(q)). Builds of the fix branch gave rc 0, 0 errors and modpost clean, in the default configuration and with both debug options (`logs/fix-wmt-build.log`, `logs/fix-wmt-build-options.log`; `logs/fix-wmt-build2.log` with the follow-ups).
- **WLAN rows**: the WLAN worker's finding → commit → argument table is wlan-port-notes §(x). Builds of the fix branch gave 0 errors, 42 warnings and modpost clean, in the default configuration and with ENG_MODE, ANDROID_VENDOR and NL80211_TESTMODE on (`logs/fix-wlan-build.log`, `logs/fix-wlan-build-options.log`; `logs/fix-wlan-build2.log` with the follow-up).
- **Final integrated build**: §8.3 and §8.4.
- **Re-reading by the author of this document**: the functions named in the row were re-read in the code. The integrated code on `wifi` is identical to what was read: `git diff` of the WMT-side paths against the fix-wmt source tip 37f626e50, and of the wlan path against the fix-wlan source tip 51e16c387, is empty. Line numbers are those on `wifi` 2b280819b. Each row says whether the code matches the worker's description. The deviations are collected in §1.4 (WLAN) and §1.5 (WMT follow-ups).
- **Hardware**: nothing was run on hardware for any row.

### 1.1 Blockers

| # | Finding (abridged) | Status | Commits | Verification | Residual risk |
| :-- | :-- | :-- | :-- | :-- | :-- |
| B1 | Stale base snapshot ending at 0010. Missing Rev 7 0011-0016 (pwrap cold init / INT_EN overwrite, mtk-pmic-keys, mmc0 without empty pinctrl states, `mmcblk.default_ro_main=1`). Build kernel, DTB and modules together under a distinct release; MODVERSIONS off. | **Fixed** | `base-patches/` holds the 16 Rev 7 patches taken from 385747c (`base-patches/SNAPSHOT.txt`). The base was re-created as tag `solis-base-r7` (61ada060a, tree 9aeb7a54…). All 90 commits were rebased with 0 conflicts. "ARM: configs: add solis_wifi.config fragment for the MT6739 CONSYS Wi-Fi stack (fc3a11543, 0106)" was amended: `CONFIG_LOCALVERSION="-solis-wifi7"`, `LOCALVERSION_AUTO` off, `MODVERSIONS` off with the reason stated. | 16/16 patches are `cmp`-identical to `git show 385747c:kernel7/patches/<n>`, re-run by this author, and `SHA256SUMS` verifies. 89/90 patch-ids are unchanged. the diff between the audited tree 0edc2e997 and the rebased series equals the base delta, and `drivers/misc/mediatek` is identical (soc-glue §13.2). verify-from-pristine reports the base tree equal to `solis-base-r7^{tree}` 9aeb7a546ab98d296afc4baa6309d19b524aa9ac (`logs/verify-summary.txt`). `out/RELEASE.txt`: every module has vermagic `7.3.6-solis-wifi7 SMP mod_unload ARMv7 p2v8`, PASS. The forced command line contains `mmcblk.default_ro_main=1` (`solis_defconfig:57`). The wifi DTB's mmc0 is byte-identical to the stage-2 mmc0, empty `default`/`state_uhs` states included (soc-glue §13.4). Final run on `wifi` 2b280819b: base tree IDENTICAL, wifi tree IDENTICAL, 12/12 binaries byte-identical (`logs/verify-summary.txt`). | Rev 7 Stage 2 was proven live (L) with the board team's own kernel. This zImage has a different configuration (the CONN pm-domain and MT6357 regulator drivers are built in, §7.4), so Stage 2 under *this* kernel is C only. Only the PORT_NOTES text is committed for Trial #4, not the captures (soc-glue §13.5). |
| B2 | CONN SPM power-on/off confirmation fails open in both directions:<br>- generic scpsys accepts either ack clearing;<br>- the shim accepted a single bit on ON;<br>- rail votes were released and POWER_OFF recorded after a failed shutdown;<br>- bookkeeping was cleared after a failed disable. | **Fixed differently** (why: see the Verification cell) | "misc: mediatek: mtk_wcn_mainline: confirm CONN power transitions with both SPM acks, latch faults (14a3aad8e, 0107)"<br>"wmt: consys: account every rail operation individually (3c1bdc4d2, 0108)"<br>"wmt: keep CONSYS rails and WMT state while CONN is not confirmed off (f0cb577ca, 0109)"<br>"wmt: core: a failed hardware reset fails the whole-chip reset step (755ba7683, 0120)" | **Why "differently"**: the generic `mtk-pm-domains` code is left untouched. Its off-poll still ends when either bit clears (soc-glue §1.4 D2). Instead the shim adds its own confirmation on top of genpd, with the rules in §3.4:<br>- **on**: both acks set within 1 s;<br>- **off**: `GENPD_NOTIFY_OFF` plus both acks clear within 1 s;<br>- otherwise a file-static `conn_fault` latches. While it is latched, rails stay on, WMT does not record POWER_OFF, and power-on and reset refuse until a confirmed off.<br>**Checked**: re-read `mtk_wcn_conn_wait_acks`, `mtk_wcn_conn_off_locked`, `mtk_wcn_conn_retry_off_locked`, `mtk_wcn_mainline_conn_pwr_on/off` and the probe-time ack check (`drivers/misc/mediatek/mtk_wcn_mainline.c`), plus `g_pwr_off_unconfirmed` in `wmt_core.c:1057-1191`. The failure table is in wmt-port-notes §(l). | The 1 s bound and the meaning of the two acks are unverified on hardware. Stock waits without any bound (S). Mainline still clears PWR_ON_2ND before PWR_ON on power-off (D1, stock does the reverse). A domain that never confirms off keeps the CORE rails on until reboot (intended). A faulted unbind leaks regulator handles on purpose (wmt-port-notes §(m)). |
| B3 | WLAN PDMA can start with an invalid DMA address and outlive its mapping:<br>- failed clock lookup ignored;<br>- PDMA marked enabled early;<br>- `dma_mapping_error` ignored on RX/TX;<br>- stop on timeout only masks the IRQ;<br>- 36-bit DMA mask on ARM32. | **Fixed** | "wlan: ahb: PDMA - fail setup errors, never start on a bad address, prove the engine idle (be620732d, 0125)" | **Checked: matches the description.**<br>**Setup**:<br>- `glSetHifInfo()` now returns -errno. It looks up the `wifi-dma` clock once per binding and checks the ioremaps; `wlanNetCreate()` then fails the start (`gl_init.c:2346`).<br>- `HifPdmaInit()` checks the clock, the AP-DMA ioremap, the mask and the buffer, and proves the channel idle. Only then, as its last two statements, does it set `DmaOps` and `fgDmaEnable` (`ahb_pdma.c:270-341`).<br>**Address**:<br>- the mask is 32 bits (`DMA_MASK_BITS 32`, `ahb_pdma.c:94`);<br>- there is one bounce buffer, mapped once with `dma_mapping_error` checked;<br>- it is refused if `pa + size - 1 > DMA_BIT_MASK(32)` (`HifPdmaBufGet`, `:204-255`).<br>No per-transfer mapping remains, and caller or stack memory is never a DMA target.<br>**Transfer** (`HifAhbDmaXfer`, `ahb.c:840`):<br>- size and clock are checked before the engine is touched;<br>- after INT or the 5 s timeout: mask, ack, bounded EN poll;<br>- then `HifPdmaReset()`: warm RST=1 with a 1000 µs poll, then hard RST=2, 1 ms, RST=0 with a 100 µs poll (`ahb_pdma.c:729`);<br>- the clock is gated and the buffer synced back only when EN reads 0.<br>**Quarantine** (when EN never clears): `HifPdmaQuarantine()` keeps the clock reference and leaves the buffer mapped and allocated. `WlanDmaFatalErr` then refuses every transfer and register access, and the chip-reset trigger runs. The next `HifPdmaInit()` must prove the channel idle again. `glResetHif()` enables the clock around its own idle proof. | EN is the only idle indicator; the meaning of `DEBUG_STATUS` is unknown. A channel that never stops keeps Wi-Fi off until reboot. Each data-port transfer costs a memcpy (at most 89 600 B), and there is one extra allocation at platform probe. Transfers are serialised by having one HIF owner context at a time, as on stock (`AP_DMA_HIF_LOCK` is a no-op). **Coordinator's decision**: the engine uses one module-lifetime bounce buffer, so that caller-owned or stack memory is never a DMA target and nothing is unmapped under a possibly running engine (§1.4 item 3). |
| B4 | BTIF: unbounded spin loops, unbounded IRQ FIFO drain, clock refcount leak, ignored init failure. | **Fixed** | "btif: bound the DMA polls and the IRQ drains, fix the clock refcount, propagate init failures (70acc0070, 0112)"<br>"wmt, btif: kthread_create() failure is an ERR_PTR, not NULL (bfab63055, 0118)" | **Polls**: `readx_poll_timeout_atomic`, 1 µs period, 1 ms bound (`BTIF_DMA_POLL_TIMEOUT_US`, `btif_dma_plat.c:416-432`). The bound comes from mainline `mtk-uart-apdma.c` (same AP-DMA VFF block, 100 µs) with a 10x margin.<br>**IRQ drain**: budget of one vFIFO (8 KiB) or 256 B in PIO (`BTIF_PIO_RX_BUDGET`, `btif_plat.c:750`). The rest is deferred with Rx IER off and `rx_pending` set; IER is re-enabled only when empty.<br>**Clock count**: changes only after a successful enable or disable.<br>**Init errors**: propagated up to function-on (wmt-port-notes §(q) B4). | A DMA channel that needs more than 1 ms to reset now fails the open (none is known). The PIO path in tasklet context does not `cond_resched`; MT6739 uses DMA mode. |
| B5 | WMT fault reporting can fault the AP:<br>- firmware-supplied EMI addresses unchecked (`mtk_wcn_consys_hw.c`, `stp_dbg_soc.c` paged dump and paged trace);<br>- MCU debug reads at 0x408/0x40c through a 0x200-byte DT resource. | **Fixed** | "wmt: validate firmware-supplied EMI ranges; no CONN debug reads outside the mapping or the domain (c28cff69d, 0110)" | **EMI ranges**: one overflow-safe helper, `mtk_wcn_consys_emi_range_get(offset, len)` (`mtk_wcn_consys_hw.c:989`). It returns NULL, logged once, unless the whole range is inside the 0x55c00-byte window. Every user was re-found with `git grep`: `wmt_lib_get_fwinfor_from_emi` (`wmt_lib.c:2268-2302`), paged dump and paged trace (`stp_dbg_soc.c:251`, `:409`), and the control words and dynamic dump.<br>**Debug reads**: DEBUG_CR1/CR2 are skipped when outside `mcu_size` (`stp_dbg_soc.c:535`). CONN registers are read only when `mtk_wcn_mainline_conn_confirmed_on()` (`stp_dbg_soc.c:510`, `mtk_wcn_consys_hw.c:1071`). | The firmware can still write anywhere it can master, because the EMI MPU is not programmed (§3.8, §9.4). DEBUG_CR1/2 no longer appear in coredump logs. The DT resource stays at 0x200 (the stock DT). |
| B6 | WLAN teardown without owning the halt lock: `wlanRemove` ignores the 3 s `kalHaltLock` timeout and unlocks unconditionally; probe does not check `kthread_run`. | **Fixed** | "wlan: teardown - quiesce entries, own the halt lock, check thread creation (9109f3bca, 0126)" | **Checked: matches, with one harmless gap.**<br>**Quiesce flag** `kalSetHalted()`/`kalIsHalted()` (`WRITE_ONCE` + `smp_mb` / `READ_ONCE`, `gl_kal.c:4327-4336`). It is checked:<br>- first in `kalIoctl()` (`gl_kal.c:1692`);<br>- through `GLUE_QUIESCE_RETURN(-ENETDOWN)` in the cfg80211 ops of both wiphys (27 + 28 uses);<br>- in the vendor commands, TDLS, wext and private gates, SIOCDEVPRIVATE and xmit, which drops.<br>The one op without the check is `mtk_cfg80211_mgmt_tx_cancel_wait`, an unimplemented stub that returns -EINVAL and touches nothing.<br>**`wlanRemove()` order** (`gl_init.c:3606-3698`):<br>1. IRQ freed;<br>2. flag set;<br>3. `glQuiesceEntries()`: `synchronize_net`, rtnl, both wiphy mutexes;<br>4. `kalHaltLockDrain()`: waits in 1 s slices, reports every 5 s, never proceeds without the lock;<br>5. main thread stopped, then `glResetHif` and `wlanAdapterStop`;<br>6. `kalHaltUnlock()` as owner.<br>`kalHaltUnlock()` refuses a non-owner with `WARN_ON_ONCE` (`gl_kal.c:4272`).<br>**Threads**: `kthread_run` is `IS_ERR`-checked, and failure unwinds through `THREAD_START_FAIL` (`gl_init.c:3163-3179`). Later probe failures quiesce, drain and stop the same way (`:3385-3397`). | By design, teardown waits as long as an owner holds the lock, and reports every 5 s. The worst case is about 35 s for a `kalIoctl` owner. The WMT waits around it: a function-off waiter gives up after 12 s and abandons the op to `mtk_wmtd`, which never recycles it while it still runs. The chip-reset HW_RST wait is now 90 s, and a reset never overlaps another (§1.3 F1, F2). |

### 1.2 Important

| # | Finding | Status | Commits | Verification | Residual risk |
| :-- | :-- | :-- | :-- | :-- | :-- |
| I1 | Reset callback lifetime and `/dev/wmtWifi` hang:<br>- callback published before work init;<br>- dispatch vs plain pointer clear;<br>- `wr_mtx` held across RESET_START..RESET_END;<br>- incompatible callback cast warning. | **Fixed** (both halves) | WMT: "wmt: unregistering a callback waits for its in-flight invocations (141e04875, 0113)".<br>WLAN: "wlan: reset - callback lifetime, adaptor reset state machine, powered after failure (b35f68a12, 0127)". | **WMT** (checked): `wmt_msgcb_rwsem` (`wmt_lib.c:1781-2147`) and `wmt_wlan_cb_rwsem` (`wmt_exp.c:531-620`). Each dispatch holds the read side; reg/unreg take the write side. The contract is in `include/wmt_exp.h` and wmt-port-notes §(r).<br>**WLAN** (checked: matches, with one nuance):<br>- `glResetInit()` runs `INIT_WORK` on both works before `mtk_wcn_wmt_msgcb_reg()`. The callback has the `PF_WMT_CB` prototype, so the cast warning is gone.<br>- `glResetUninit()`: unregister, set `fgResetUninit` under `rst_lock` so nothing can re-arm a work, `cancel_work_sync` both works, then `wifi_reset_abort()` (`gl_rst.c`).<br>- Adaptor: `wr_mtx` is gone. `wifi_mtx` is held only for one write or one RESET_START/END handler, plus a `wifi_rst_state` IDLE/RESETTING.<br>- Writers in `wifi_lock_idle()` wait interruptibly for IDLE, at most 30 s (`WIFI_RST_WAIT_MS`), then get -EBUSY.<br>- END_FAIL, a failed restart or an abort set `powered = 0` and mode HALT.<br>- `HifAhbProbe()` calls `try_module_get()` first.<br>The nuance: the 30 s bound applies to a pending reset. A writer waiting for another writer is interruptible, but bounded in time only by that writer's WMT op. | By contract, a callback that blocks forever also blocks `_unreg()` forever. Safe WLAN unload relies on the WMT contract (141e04875, 0113). A RESET_START that is never followed by an END while wlan stays loaded keeps writers at -EBUSY, without a hang. That every RESET_START gets exactly one RESET_END or END_FAIL is now a WMT guarantee (contract point 5 in `include/wmt_exp.h`, §1.3 F4), so a pending reset ends for the adaptor. The writer wait behind another writer is bounded transitively by the WMT op bounds: about 38.5 s for func-on, about 32 s for func-off (wlan-port-notes §(x)). The one wait without its own limit is the kernel's netdev-reference wait in `unregister_netdev`, as for any netdev driver. |
| I2 | WLAN MTKW firmware container validation. | **Fixed** | "wlan: firmware - validate the MTKW container before anything is sent (a4a1b6209, 0128)" | **Checked: matches.** `wlanFwContainerCheck()` (`wlan_lib.c:2541`) checks, in order:<br>1. the 16-byte header fits;<br>2. the MTKW signature;<br>3. 1 ≤ n ≤ 32 sections, and the table fits the file;<br>4. per section: length ≠ 0; source after the table and inside the file, with no wrapping addition; destination `len - 1 ≤ 0xffffffff - dest`;<br>5. then CRC32 over `file[8..]`.<br>It runs in `kalFirmwareImageMapping()` with the file name, right after `request_firmware` and before the chip is started (`gl_kal.c:211`). It runs again in `wlanAdapterStart()` (`wlan_lib.c:400`) and `nicpmSetAcpiPowerD0()` (`nic_pwr_mgt.c:281`). The raw (non-MTKW) download path is removed: an `#error` prevents building it.<br>Host replica `tmp/wlan/fwcheck.py`: the staged file passes (4 sections, CRC 0x67ba1703), and 18 malformed variants are rejected (`tmp/wlan/fwcheck.out`). | The destination check enforces only the 32-bit range, not the ROM loader's accepted address map, which is undocumented. The vendor's unbounded `-EAGAIN` retry around `request_firmware` in `kalFirmwareImageMapping` is now bounded by 79fdb6883, 0131 (§1.3 F6). |
| I3 | QoS map use-after-free and IE bounds. | **Fixed**. The worker found the race not reachable in the current call graph and fixed it anyway; the bounds bug is confirmed. | "wlan: qosmap - RCU replacement of the QoS map, validate the element against the frame (2055f342f, 0129)" | **Checked: matches.**<br>- `qosMapSet` is `__rcu` (`cnm_mem.h:508`).<br>- The reader `getUpFromDscp` uses `rcu_read_lock`/`rcu_dereference` (`qosmap.c:260`).<br>- Writers go through `qosMapSetReplace()`: `xchg` publish plus `kfree_rcu` (`:94-105`). It is called from the QoS Map Configure frame, the association response (`que_mgt.c:3833`, which also fixes the leak on repeated IEs) and the release path.<br>- `qosParseQosMapSet()` receives the bytes actually available (frame length, or the IE remainder) and checks: header and length fit; length 16..58 and even; DSCP 0..63 or 255; UP 0..7; ranges l ≤ h ≤ 63, or both 255.<br>I did not re-trace the worker's claim that every reader and writer runs in tx_thread. | None known. Elements that violate the standard, which stock accepted, are now ignored, and priority falls back to IP precedence. |
| I4 | Regulatory update failure gating. Also: "document per-channel power limit and project-default nvram/WIFI provenance clearly". | **Fixed**; documentation in §4.3 and §5 | "wlan: regulatory - latch "out of sync" when a push fails, gate scan/connect/AP/TX (a2c2a7ffe, 0130)" | **Checked: matches.**<br>**State** `ucRegSync`: PENDING, OK or FAILED (`gl_kal.h:797-802`). PENDING is 0, so it is the state of every new instance (the glue is zeroed); the first OK comes from the card-ready push.<br>**Push** (`glRegSync()`, under rtnl): card not ready gives FAILED. Otherwise `kalIoctl(wlanoidSetRegDomain)`. Its OID completes only after the last of the three commands (domain, power limit, passive) reached the HIF without a bus error (`rlmDomainSendCmdOid`, `rlm_domain.c:977`).<br>**Gate** `glRegRefuse()` (`gl_init.c:2014`), through `GLUE_REG_SYNC_RETURN(-EPERM)`, blocks:<br>- STA: scan, connect, IBSS, ROC, mgmt TX, sched scan, assoc;<br>- P2P: scan, IBSS, AP start, ROC, mgmt TX, connect;<br>- TDLS mgmt TX; P2P wext discovery/connect;<br>- the 8 scan/connect OIDs in `kalIoctl()` (`wlanIsRegGatedOid`);<br>- data: xmit drops on wlan0 and on p2p, and carrier goes off. | "Reached the firmware" means handed to the HIF without a bus error; the firmware sends no acknowledgement for these commands. A transient failure keeps the gate closed until the next regulatory change or Wi-Fi restart. The firmware's own background and roaming scans are not gated. **Coordinator's decision**: existing links (STA association, a running AP/GO) are not torn down while out of sync; new operations and data TX are gated. This is a residual. |
| I5 | EMI reservation contract: 2 MiB alignment and minimum size, checked before the remap and before the probe-time clear. | **Fixed** | "misc: mediatek: enforce the CONSYS memory-region contract before the EMI remap (02be6245a, 0111)" | **Shim probe** (`mtk_wcn_mainline_consys_probe`) rejects, before anything else touches hardware:<br>- a base that is not 2 MiB aligned;<br>- `base >> 21 > 0x1fff`;<br>- a size below `MTK_WCN_CONSYS_EMI_MIN_SIZE` = 0x80000 + 0x55c00 = 0xd5c00 (`include/mtk_wcn_mainline.h:206-208`).<br>**consys probe** re-checks the size before `ioremap` + `memset_io`, and a `BUILD_BUG_ON` ties the minimum to `CONSYS_EMI_MEM_SIZE` (`mtk_wcn_consys_hw.c:216-217`).<br>**Remap function** `mtk_wcn_mainline_emi_remap` also refuses an unrepresentable base, refuses an old value with bits outside 0x23BC, and requires an exact read-back. | None known. The DT region (2 MiB at 0x77800000) meets the contract. |
| I6 | The bring-up sequence must name the integrated `wifi` branch and `out/build-arm`, and note the read-only DCXO / SRCLKEN_IN3 check before the first CONN access. | **Fixed** in `phase2/bringup-sequence.md`:<br>- §0 names branch `wifi`, `out/build-arm`, `out/boot`, `out/modules`;<br>- new §0a: 0x788 [4:3] = 0b11 and 0x44a bit 0 = 1 before any CONN access.<br>Also in this document, §10.2.<br>Corrected by the author of this document: §0a now uses the in-kernel pre-flight report, with its real log lines and expected values, instead of a whole-regmap dump, and says why a whole-map read must not be used. §2 no longer lists the failure-only "N of M patches found" line as expected (§11 row 12).<br>The check itself is now done in the kernel before the first CONSYS write: "misc: mediatek: read-only CONSYS pre-flight report at probe, pre-flight-only mode (67795daf9, 0124)" (§1.3 F5, §10.2 TA3). | notes only, not in git; 67795daf9 (0124) | re-read in the code | The expected values are inferences from the stock analysis (§3.10). |

### 1.3 Found by the port's own review after the audit

These items were not in the auditor's list:
- the internal review's five minors (M);
- the follow-ups that the WLAN worker and this document raised while answering the audit (F);
- smaller fixes made alongside.

**Minors from the internal review (WMT side)**

| # | Finding | Status, commit | Note |
| :-- | :-- | :-- | :-- |
| M1 | Paged-dump clamp above 32 KiB | Fixed: "wmt: validate firmware-supplied EMI ranges; no CONN debug reads outside the mapping or the domain (c28cff69d, 0110)" | `dump_len` is clamped once, right after the `< 0` check. An over-long page is reported and not sent, as on stock. |
| M2 | `wmt_dbg` zero-length read underflow | Fixed: "wmt: debug procfs: bound the coex dump, parse every token on its own (ae5dcf1ce, 0114)" | `count == 0` returns 0. Only reachable with `MTK_COMBO_DEBUG_PROC=y` (off). |
| M3 | SDIO workqueue unload splat (`flush_scheduled_work`) | Fixed: "wmt: stp_sdio: stop flushing the system workqueue on unload (080a9c0b2, 0115)" | The hif_sdio probe work moved to a private workqueue, flushed by name. Warning count 86 → 85 on the WMT side. |
| M4 | Assert-text parser bounds | Fixed: "wmt: stp_dbg: bound the firmware assert-string copies (fa49c37c4, 0117)" | Covers the 500-byte clamp at offset 17 of `info[501]` and a negative `remain_array_len`. |
| M5 | Three inaccurate statements in the WMT notes | Corrected in wmt-port-notes §(h): the two "Correction (internal review M5)" paragraphs and the `wmt_dbg_read` table row | (1) The commit message of "wmt: stp_dbg: admin-only STP_DBG genetlink commands, track registration (ebf45b252)" about `stp_dbg_nl_deinit()` in every `sw_init`. (2) "Parsed value defaults to 0" for "misc: mediatek: debug command files only with MTK_COMBO_DEBUG_PROC, root only (ae70390f6)". (3) "`wmt_dbg_read` max/min bug fixed" by the same commit. The code side is in 0114. The WMT notes cite the two commits by their pre-rebase SHAs. |

**Cross-module follow-ups and late fixes**: F1-F5 (0121-0124), F6 (0131), F7-F8 (0132-0133). Each was re-read in the code.

| # | Finding | Status | Commit | Verification | Residual risk |
| :-- | :-- | :-- | :-- | :-- | :-- |
| F1 | A WMT op is returned to the free queue when its waiter times out, or when a reset wakes it, while `mtk_wmtd` still holds it queued or is running it. It is then handed out twice, its parameters are overwritten, and results are written into a returned waiter's stack. Raised by the WLAN worker; open at the audit. | **Fixed** | "wmt: lib: never recycle a WMT op that mtk_wmtd can still touch (2796b80f9, 0121)" | **Checked: matches.**<br>**Owner states** of a synchronous op, under `wmt_op_own_lock` (`wmt_lib.c:930-1063`): FREE → QUEUED → RUNNING → DONE, or ABANDONED.<br>**Who frees it**:<br>- DONE: the waiter.<br>- ABANDONED while still queued: `mtk_wmtd` drops it without running it (`wmt_lib_op_start`).<br>- ABANDONED while running: `mtk_wmtd` frees it after the handler and logs "finished after its waiter gave up … discarded" (`wmt_lib_op_finish`).<br>**Other rules**:<br>- `wmt_lib_state_init` completes a drained, never-run op with -1, or frees it if it was abandoned.<br>- A late successful FUNC_ON is undone by an asynchronous FUNC_OFF.<br>- The reset "kick" only completes the signal of an op in RUNNING (`wmt_lib_kick_current_op`).<br>- Ops whose parameters point into the waiter's memory (REG_RW, EFUSE_RW, LPBK, CMD_TEST, BGW_DS, ADIE_LPBK_TEST, FLASH_PATCH_DOWN, ANT_RAM_DOWN) are abandoned only while queued. A running one is waited for. | **Vendor pattern, kept**: after a *successful* wait the op is already back in the FIFO free queue when callers read its integer result fields. 15 other allocations would have to come first (16 ops). A waiter on a running caller-memory op waits without its own bound, relying on the handler's STP/WMT command timeouts. |
| F2 | The HW_RST wait (2 s) was shorter than the Wi-Fi function-off inside it and the op queued in front of it. Every timeout queued another HW_RST, and they ran one after another after RESET_END_FAIL. | **Fixed** | "wmt: reset: bound the HW_RST wait by the real worst case, never queue overlapping resets (2af1db5ed, 0122)" | **Checked: matches.**<br>- `MAX_HW_RST_TIME` = 90 000 ms (`core/include/wmt_lib.h:114`). The derivation is in the comment: queueing about 35 s + Wi-Fi function-off about 35 s + CONSYS power cycle with fault retries about 16 s = 86 s.<br>- `wmt_lib_cmb_rst` (`wmt_lib.c:2004`) leaves the loop on -ETIMEDOUT (abandoned attempt). It retries only attempts that ended with an error, at most 10 times.<br>- The SW_RST wait stays `MAX_FUNC_ON_TIME` (18.5 s). | The 90 s is derived, not measured. "RESET_END_FAIL at the latest about 90 s after RESET_START" (contract point 5) holds when an attempt is abandoned. With errors returned and retried, the code's bound is 10 × (GPIO_STATE 2 s + HW_RST 90 s + SW_RST 18.5 s) plus the RESET_START dispatch (§1.5 item 1). |
| F3 | A registered callback read twice (check, then call) | **Refuted**: already covered by 141e04875 (0113). The cleanup is in 3b5265fb5 (0123). | "wmt: reset: exactly one RESET_END per RESET_START, one reset at a time (3b5265fb5, 0123)" | `wmt_cdev_rstmsg_snd` reads `fDrvRst[i]` once into a local, with `wmt_msgcb_rwsem` held for reading. reg/unreg take it for writing (`wmt_lib.c:1764-1800`, `:2115-2150`). | — |
| F4 | Every RESET_START must be followed by exactly one RESET_END or END_FAIL. Before: overlapping resets, END to callbacks registered mid-reset, START before the previous END. | **Fixed** | 3b5265fb5 (0123) (above) | **Checked: matches.**<br>- `wmt_rst_lock` (trylock; a second trigger gets ONGOING) spans START..END.<br>- A per-type bit `wmt_rst_started` is set when START is delivered. END/END_FAIL goes only to types whose bit is set (test-and-clear).<br>- reg and unreg clear the bit under the write lock.<br>- Every path out of the retry loop reaches the END send.<br>Contract point 5 is in `include/wmt_exp.h`. | A registration removed between START and END gets no END, by design. The WLAN side then ends its adaptor state itself (`glResetUninit` → `wifi_reset_abort`, I1). |
| F5 | Read-only pre-flight report before the first CONSYS write, and a mode in which the stack writes nothing (auditor request, I6) | **New** | "misc: mediatek: read-only CONSYS pre-flight report at probe, pre-flight-only mode (67795daf9, 0124)" | **Checked: matches, with the notes in §1.5.** What it reads, where it runs, what the mode blocks and which writes still happen: §10.2 TA3. | The expected values are inferences from the stock analysis. The read of SPM POWERON_CONFIG_EN is supported only by a stock string; its call site was not traced. |
| F6 | The vendor's unbounded `-EAGAIN` loop around the Wi-Fi RAM code request (found while checking the Wi-Fi fixes against the code, §1.4 item 4) | **Fixed** | "wlan: firmware - bound the -EAGAIN retry of the Wi-Fi RAM code request (79fdb6883, 0131)" | **Checked: matches.** At most 10 tries (`WLAN_FW_EAGAIN_RETRIES`) with 100 ms between them (`WLAN_FW_EAGAIN_DELAY_MS`, `gl_kal.c:133-195`). The final failure fails the Wi-Fi start. | — |
| F7 | The documented reset bound ("RESET_END_FAIL at the latest about 90 s") did not match the code's retry loop (found by this document, §1.5 item 1) | **Fixed** (comments only) | "wmt: correct the documented whole-chip reset bound (comments only) (45d9be49e, 0132)" | **Checked on `wifi`.** Contract point 5 in `include/wmt_exp.h` now states: 90 s after an abandoned attempt; otherwise up to 10 attempts of 2 + 90 + 18.5 s, "about 10 x 110.5 s (~18 min)" plus the RESET_START dispatch. `core/include/wmt_lib.h:94-114` says the 90 s is "Derived from those estimates, not measured" and that it bounds one attempt only. No code line changed. | The bound is derived, not measured. |
| F8 | In pre-flight mode the in-kernel launcher still attempted the FW-log-mode EMI write and logged two error lines; nothing was written (found by this document, §1.5 item 5) | **Fixed** | "wmt: in-kernel launcher: skip the FW log mode write in pre-flight mode (2b280819b, 0133)" | **Checked on `wifi`.** `wmt_dev_launcher_init()` (`linux/wmt_dev.c:1092-1094`) now checks `mtk_wcn_mainline_preflight_only()` first and logs only `in-kernel launcher: pre-flight mode, FW log mode word untouched`. | — |

Fixed while working on the list: "wmt: wmt_conf: do not store an uninitialised value for a bad number (dee4a6cdb, 0116)" and "wmt: stop the STP timers synchronously before their owners go away (94313d863, 0119)". Also, inside 70acc0070 (0112), the BTIF PIO Rx chunk accounting and the Tx zero-length retry loop.

Fixed alongside on the WLAN side (wlan-port-notes §(x)):
- RX into an on-stack buffer that was `dma_map_single`d (`nicRxWaitResponse` callers);
- `glResetHif()` touching the channel with its clock gated;
- `devm_clk_get()` on every Wi-Fi on;
- an inverted ioremap test in `HifPdmaRegDump()`;
- the unchecked allocation in the multicast work;
- the missing unwind after a FW-config procfs failure;
- `fgResetTriggered` never cleared, which allowed only one WLAN-triggered reset per module load.

### 1.4 WLAN fixes: where the code differs from the worker's description

Every mechanism in B3, B6, I1-I4 and F6 was re-read in the code. None contradicts its description. The differences are nuances:

1. **B6**: `mtk_cfg80211_mgmt_tx_cancel_wait` has no quiesce check. The description says "every cfg80211 op". It is an unimplemented stub that returns -EINVAL without touching the adapter, so this is harmless.
2. **I1**: the "≤ 30 s" writer wait applies to a pending chip reset. A writer waiting for another writer (`mutex_lock_interruptible(&wifi_mtx)`) is interruptible, and is bounded only by what the first writer does. The worker's analysis (wlan-port-notes §(x)) bounds every WMT operation the first writer can be inside: func-on about 38.5 s, func-off about 32 s, plus the `psm_lock` wait (bounded transitively). The only wait without its own limit is the kernel's netdev-reference wait in `unregister_netdev`. No code change was made, deliberately.
3. **B3 / coordinator's note "a compile-time option the vendor already had"**: the vendor option is `MTK_DMA_BUF_MEMCPY_SUP`, an RX bounce buffer (`kalDmaBufGet`). It is still commented out (`gl_kal.c:65`, `ahb.c:60`). The port does not enable it: it implements its own module-lifetime buffer in `ahb_pdma.c` (`HifPdmaBufGet`). The concept is the vendor's; the code is new.
4. **I2**: the vendor's unbounded `do { request_firmware } while (-EAGAIN)` in `kalFirmwareImageMapping` remained after 0130. It is fixed by 0131 (§1.3 F6).
5. **B6**: `wlanRemove()` still frees the IRQ before setting the quiesce flag (stock order). The description lists only the steps from the flag onwards.

### 1.5 WMT follow-ups: where the code or the notes differed, and how each was settled

F1-F5 were re-read in the code, and the mechanisms match their descriptions. The differences found when these fixes were first checked against the code were in bounds, usage text and write lists. All seven are settled on `wifi` or in wmt-port-notes (re-read at the final tip):

1. **F2 bound.** The contract text said "at the latest about 90 s". This held only when an attempt is abandoned. With retried errors the code's hard bound is 10 × (2 + 90 + 18.5 s), about 18 min. **Settled**: the text was corrected by F7 (45d9be49e, 0132) and in wmt-port-notes §(l).
2. **Kernel command line.** WMT notes §(s) offered `mtk_wcn_mainline.preflight_only=1` on the kernel command line, which `CONFIG_CMDLINE_FORCE=y` (`solis_defconfig:58`) makes impossible. **Settled** in §(s): "The kernel command line cannot carry the parameter on this board".
3. **Autoload.** §(s) warned of modalias autoload. There is none on this board: `modules.alias` has only SDIO aliases for `wmt_drv`, and no `of:` alias for the consys, btif or wifi nodes. **Settled** in §(s): "Autoload: none on this board".
4. **Writes that still happen in pre-flight mode.** §(s) said mtk-pm-domains writes CONN "if the domain is already on", and that the unused-clock disable runs. In the code the `KEEP_DEFAULT_OFF` branch only reads and warns (`mtk-pm-domains.c:992-1002`), and `clk_ignore_unused` / `regulator_ignore_unused` disable both late passes. **Settled** in §(s), now "checked against the code".
5. **Launcher in pre-flight mode** logged `EMI base address is NULL` / `get vir address fail`. **Settled** in code by F8 (2b280819b, 0133).
6. **PMIC reads are wrapper transactions.** Each read writes the read command to `PWRAP_WACS2_CMD` (`mtk-pmic-wrap.c:1464`), the same mechanism Stage 2 uses (L). **Settled**: footnote added to §(s).
7. **Step name.** §(s) now says "WIFI_PORT_NOTES TA3", and notes this document's additional CONN-ack stop.

---

## 2. Architecture

### 2.1 Module stack (all `=m`)

The dependency chain is taken from `.modinfo depends=` (wlan-port-notes §(v)); the export counts are from wmt-port-notes §(f) and §(i).

| Module | Depends on | Role | Exports |
| :-- | :-- | :-- | :-- |
| `mtk_wcn_mainline.ko` (`drivers/misc/mediatek/mtk_wcn_mainline.c`) | — | **New.** Stands in for BSP-only kernel services, and contains the real MT6739 CONSYS glue: reserved memory, CONN power domain with confirmation, MCU reset, EMI remap, the six PMIC fields, SPM ack reads. Everything else is an inert stand-in that logs once: clock buffer, EMI MPU, RTC 32k, conn_md, AEE, SPM/PPM. It also holds the read-only pre-flight report and the `preflight_only` parameter (67795daf9, 0124). | 62 |
| `btif.ko` (`drivers/misc/mediatek/btif/`) | mtk_wcn_mainline | Vendor BTIF UART + AP-DMA driver. It carries STP, the WMT command channel, to CONSYS. Wi-Fi data does not go through it. | 13 |
| `wmt_drv.ko` (`connectivity/wmt/`) | btif, mtk_wcn_mainline, zlib_deflate | Vendor WMT common driver: CONSYS power sequencing (`platform/mt6739.c`, `mtk_wcn_consys_hw.c`), STP mux, ROM-patch download, whole-chip reset, plus the in-kernel loader and launcher (§2.3). | 78, identical to stock |
| `wmt_chrdev_wifi.ko` (`connectivity/wlan/adaptor/`) | wmt_drv | `/dev/wmtWifi` (major 153). Its writes `0`/`1`/`A`/`P`/`S` switch Wi-Fi power and mode. | 3 |
| `wlan_drv_gen2.ko` (`connectivity/wlan/gen2/`) | wmt_drv, wmt_chrdev_wifi, mtk_wcn_mainline | gen2 cfg80211 driver. It owns two wiphys (station; P2P/AP), registered at module load. The HIF is AHB at 0x180f0000 plus an AP-DMA channel and SPI 234. It also handles NVRAM and firmware load and the MAC address, and follows the regulatory domain. | — |

`modprobe wlan_drv_gen2` loads the whole chain. Unload order is the reverse. `rmmod wlan_drv_gen2` is refused while Wi-Fi is up, by "wlan: gen2: no rmmod while Wi-Fi is up; undo the wiphys when module init fails (a00c94ae0)".

Built in, from this series:
- the `mtk-pm-domains` MT6739 CONN entry;
- the `mtk_wdt` reset controller;
- the MT6357 regulator driver;
- cfg80211 with WEXT (`arch/arm/configs/solis_wifi.config`).

### 2.2 Call path: `printf 1 > /dev/wmtWifi` to an associated station

Function names are used instead of line numbers, because the fixes moved lines. The full table with failure modes is wlan-port-notes §(w); the WMT side is wmt-port-notes §(e) and §(l).

1. `WIFI_write()` (adaptor) takes `wr_mtx` and calls `mtk_wcn_wmt_func_on(WMTDRV_TYPE_WIFI)` (`wmt/common_main/core/wmt_exp.c`). That queues an op for the `mtk_wmtd` thread and waits up to about 18.5 s.
2. `opfunc_func_on` → `opfunc_pwr_on` (`core/wmt_core.c`) → `wmt_ctrl_hw_pwr_on` (`core/wmt_ctrl.c`) → `mtk_wcn_consys_hw_pwr_on` → `mtk_wcn_consys_hw_reg_ctrl(1)` (`platform/mtk_wcn_consys_hw.c`). This step runs:
   - the rail votes;
   - MCU reset assert;
   - `mtk_wcn_mainline_conn_pwr_on()` (genpd plus both acks);
   - chip ID 0x0699;
   - ACR;
   - reset release;
   - the BGF IRQ.

   The sequence is in §3.1.
3. `wmt_core_stp_init` opens BTIF and STP. Then `mtk_wcn_soc_sw_init` (`core/wmt_ic_soc.c`) runs, which on the first power-on calls `wmt_dev_patch_search()` (`linux/wmt_dev.c`). The ROM patches are then downloaded over STP/BTIF, followed by the WMT init commands and calibration.
4. `wmt_func_wifi_on` (`core/wmt_func.c`) calls the registered probe `HifAhbProbe` (`gen2/os/linux/hif/ahb/ahb.c`). It checks that STP is ready, takes the vcn33_wifi vote through `mtk_wcn_consys_hw_wifi_paldo_ctrl(1)`, and calls `wlanProbe` (`gen2/os/linux/gl_init.c`), which does:
   - HIF and PDMA setup and the IRQ. Any failure fails the start (B3).
   - `glLoadNvram` and `glNvramStartAllowed`;
   - `kalFirmwareImageMapping` (`WIFI_RAM_CODE_6755`). The MTKW container is checked before the chip is started (I2).
   - `wlanAdapterStart` (`common/wlan_lib.c`): firmware download, NVRAM pushed as CMD 0xEF, MAC selection, `glRegApplyCfg80211Domain`;
   - the threads, with `kthread_run` checked (B6);
   - the card-ready regulatory push `glRegSync`. Until that push is confirmed, scan, connect, AP start and data TX are refused (I4).
   - `register_netdev(wlan0)`.
5. User space runs `wpa_supplicant -Dnl80211`. Scan and connect go `mtk_cfg80211_scan`/`mtk_cfg80211_connect` (`gl_cfg80211.c`) → `kalIoctl` (`gl_kal.c`) → main thread → OID `wlanoidSetConnect` (`common/wlan_oid.c`) → firmware. The association event leads to `cfg80211_connect_result` (`gl_kal.c`). EAPOL and data run over the AHB HIF and AP-DMA.

### 2.3 What replaced `wmt_loader` and `wmt_launcher`

Behaviour of the stock helpers (S): 01-stock-stack §B. The kernel replacement is in "wmt: replace wmt_loader and the launcher start-up with in-kernel logic (f82bb2ef8)" and "wmt: search the ROM patches in the kernel instead of asking wmt_launcher (59420994a)".

| Stock helper duty | In-kernel replacement (wmt-port-notes §(e)) |
| :-- | :-- |
| loader `GET_SOC_CHIP_ID`, `SET_CHIP_ID(0x6739)`, `DO_MODULE_INIT` | `wmt_detect_in_kernel_loader()` at `wmt_drv` init, which runs only if an enabled `mediatek,mt6739-consys` node exists. Without one, nothing is registered. |
| launcher `SET_STP_MODE(0x23)` (BTIF, FM mode 2) | `wmt_dev_launcher_init()` → `wmt_dev_set_stp_mode(0x23)` |
| launcher `SET_LAUNCHER_KILL(0)`, `FW_DBGLOG_CTRL(0)` | same calls, at init |
| launcher `srh_patch` answer | `wmt_dev_patch_search()`. Candidates `ROMv2_lm_patch_1_{0,1}_hdr.bin`. A file is accepted if `hdr[23]` equals the low byte of the chip FW version. `count = hdr[24]>>4`, `seq = hdr[24]&0xf`, `addr = {0, hdr[25..27]}`. A whole set that is short, duplicated or inconsistent is refused, where stock accepted it. |
| `service.wcn.driver.ready` property, `insmod` ordering | module dependencies |
| HAL writes `1`/`STA`/`AP` to `/dev/wmtWifi` | the user writes `1`/`A`/`S`/`0` (bringup-sequence §2-§4) |

Dropped without a kernel counterpart:
- the external-combo detection;
- the LPBK power thread, which is a no-op on stock;
- the FW-log dump thread (enabling it is refused);
- the dynamic-dump knob;
- the coredump receiver.

### 2.4 Provenance of the imported code

Fidelity: `diff -r` of each import commit against the reference clone exits 0. Excluded from the comparison: `SOURCE.txt`, `Android.mk`, `*.rc`, `.git` (`logs/import.log`). No CRLF conversion was needed.

| Component, import commit | Upstream repository, commit | Measured against the stock binary (03-reference-sources §0) |
| :-- | :-- | :-- |
| BTIF: "misc: mediatek: import BTIF driver from the MT6739 4.4.146 BSP (73b7b57c1)" | MotorolaMobilityLLC/kernel-mtk `android-9-release-poa` 04062a2f4f4d04132ffac7052c100a75fe23d8c8 `drivers/misc/mediatek/btif/` | 128/128 BTIF kallsyms; 83.3 % of source literals are in the stock Image |
| Build-in adapter: "misc: mediatek: import connectivity build-in adapter from the MT6739 4.4.146 BSP (3cbfe5bd9)" | same | 27/27. **Not built**: replaced by the shim. |
| WMT common: "misc: mediatek: import WMT common driver (alps-mp-o1.mp1) (97e5db824)" | vendor-mediatek-kernel_modules-connectivity-common 25bdf47d3dc34a631fb60c4ed30d488413cff68f ("import from mediatek/master to mediatek/alps-mp-o1.mp1", 2018-06-02) | 834/837 FUNC symbols (99.6 %, 99.9 % with mt-plat headers); 88.6 % of stock strings found |
| plus "[ALPS03979403] WMT: Set VCN28 HW mode for TCXO (b3c616553)" | cherry-pick of cde9bd754ee1a3579094d2796e68ca14cde540d7 (by hand) | adds the one missing stock function `mtk_wcn_consys_hw_efuse_paldo_ctrl` |
| plus "[ALPS03861606] wmt: update power on sequence (sw_init part) (dc2603946)" | partial cherry-pick of 416970f41454159e1478b3f47c16c27156a835c3 | Removes the extra EFUSE PALDO ON. The stock binary has none (disassembly cited in the commit). |
| Adaptor: "misc: mediatek: import Wi-Fi adaptor (wmt_chrdev_wifi, alps-mp-o1.mp1) (a131aefc0)" | …-connectivity-wlan-adaptor 75f01f514962f103e26af6d27216c2cc0d20a95d | 6/6 functions, 100 % of literals |
| gen2: "misc: mediatek: import wlan gen2 driver (alps-mp-o1.mp1) (9eaa1c32d)" | …-connectivity-wlan-core-gen2 11c7acf6ce05bf583ed0d22d77d898749a90b839 | 1671/1679 (99.5 %). The missing 8: 6 belong to the Skyroam `customer_specific_tag` add-on, plus `qmDetectRxInvalidEAPOL` and `wlanoidConfigRoaming`. |
| plus "[ALPS04356786] Wlan: Empty prBlack when removing from blacklist (f5ddbdbf7)" | cherry-pick of 5cd63421d6fd21c5ca17f3c376beb18066cec7fc | brings in `wlanoidConfigRoaming` |
| plus "wlan: gen2: reconstruct qmDetectRxInvalidEAPOL() from the stock module (35f0b6745)" | decoded from stock `.text` 0x2e23c, all 11 field offsets checked (wlan-port-notes §(j)) | stock-equivalent |

The stock build is `alps-mp-o1.mp1-V1.197_P42`, the same branch (S, 03-reference-sources §1). **Function bodies were not compared**: the 2018 snapshot is matched by symbols and strings only (03-reference-sources §6).

After the port:
- `wmt_drv`: 821 of 839 stock FUNC symbols remain, and the 18 missing ones are explained (wmt-port-notes §(i)). Its exports are 78/78 identical.
- `wlan_drv_gen2`: the stock-only functions are the `customer_specific_tag` add-on (6), testmode (16, config), `kalFile*` (4), renamed API (2), and `p2pDoIOCTL` (inlined) (wlan-port-notes §(r)).

### 2.5 Deliberately not ported

| Item | State in this port | Source |
| :-- | :-- | :-- |
| BT, GPS, FM function drivers (stock `bt_drv.ko`, `gps_drv.ko`, FM) | Not imported. The WMT side keeps their hooks, with the vendor-Kconfig emulation of `MTK_FMRADIO`, `COMBO_GPS` and `COMBO_BT` so the WMT code paths match stock. | wmt-port-notes §(c) |
| conn_md / LTE coexistence | The conn_md bridge is a stub in the shim: `mtk_conn_md_bridge_send_msg` returns `CONN_MD_ERR_OTHERS`. gen2 builds with `CFG_WMT_LTE_COEX_HANDLING=0`, as stock did, and there is no ABI hazard. | `mtk_wcn_mainline.c` §K; wmt-port-notes §(o) |
| EMI MPU programming (stock regions 21 and 22 via ATF SMC 0x82000209) | Not done. Both shims log the assumption once. | §3.8 |
| Android interfaces: `/dev/stpwmt`, `/dev/wmtdetect`, `/dev/btif`, BGW netlink, STP_DBG genl, `/proc/driver/wmt_aee` | Behind `MTK_COMBO_LEGACY_UAPI` (default n) | §9.1 |
| Android Wi-Fi HAL vendor nl80211 commands and events; nl80211 testmode | `MTK_COMBO_WIFI_ANDROID_VENDOR` and `NL80211_TESTMODE` (default n) | §9.1 |
| N_MTKSTP tty line discipline (`stp_uart.c`) | Not built for MT6739. A stub keeps its two exports. | "wmt: do not build the N_MTKSTP line discipline for the BTIF-only MT6739 (cff096219)" |
| Skyroam `customer_specific_tag` procfs | Not reconstructed | wlan-port-notes §(j) |
| SPM deep-idle request and PPM CPU boost (`kalBoostCpu`), AEE, MET, fb blank notifier | Silent no-ops / `pr_warn` / dropped. Wakelocks become wakeup sources, which are no-ops with `PM_SLEEP` off. | wlan-port-notes §(f), §(r) |
| `wifi_autostart`, rfkill, `add_virtual_intf` | Not added. `ap0`/`p2p0` are created only through `/dev/wmtWifi`, as on stock. | 01-stock-stack §G.4 |

---

## 3. Hardware

The register-level stock sequences are in 02-soc-dependencies §4 (S). The mainline genpd mapping is in soc-glue-notes §1.2-§1.4 (C). The sequence as the code performs it is in wmt-port-notes §(l) (C).

### 3.1 Power-on (`mtk_wcn_consys_hw_reg_ctrl(1)`, co-clock)

Stock addresses: `@0x…` is an offset in the stock `wmt_drv.ko`, `0xc0…` an address in the stock kernel.

| # | Register / action | Value | Delay | Stock evidence (S) | Port: where, how (C) | Status |
| :-- | :-- | :-- | :-- | :-- | :-- | :-- |
| 1-2 | PMIC 0x1a58 bit 0 (VCN18_EN), 0x1a5a bit 0 (VCN18_SW_OP_EN) | 1, 1 | — | `vcn18_ctrl` @0x24d4/@0x24e0 | CORE vote → `mt6739.c` rail function. Shim field writes through the pwrap regmap. | Wrapper writes work: L (Trial #4 PMIC readback). These fields were never written live: U. |
| 3 | regulator vcn18 | 1.8 V, enable | — | @0x24f8 | `devm_regulator_get("vcn18")`; DT fixed 1.8 V | C |
| 4 | regulator vcn33_bt | 3.3 V, enable (also for Wi-Fi only) | — | @0x2528; vendor source mt6739.c (02 §4.2) | same | C |
| 5-6 | PMIC 0x1b1e bit 1, 0x1b24 bit 1 (VCN33 HW0 OP_EN/CFG) | 0, 0 | — | @0x255c/@0x2568 | shim fields | C / U |
| 7 | — | — | udelay(150) | @0x5c2c (constant ÷ 322122) | `udelay(150)` | S / C |
| 8 | `clk_buf_ctrl(CONN, 1)` | no register write on stock | — | 02 §4.3 | inert, logs once | I (XO_WCN left on by the preloader) |
| 9 | PMIC 0x1b8a bit 1, 0x1b90 bit 1 (VCN28 HW0) | 0, 0 | — | @0x2b2c | shim fields, checked | C / U |
| 10 | regulator vcn28 (efuse read) | 2.8 V, enable | — | @0x5798 → @0x2d2c | EFUSE vote | C |
| 11 | TOPRGU 0x10007018: assert CONN MCU reset | `\|= 0x88000000 \| BIT(12)` | — | @0x28b4 | `reset_control_assert`. mtk_wdt does the same RMW (soc-glue §2). | S / C |
| 12 | spm_clk_gating | empty | — | @0x2e14 | empty | S |
| 13a-b | SPM 0x1000632c PWR_ON (bit 2), then PWR_ON_2ND (bit 3) | set | — | 0xc08b3be4/…bfc | `pm_runtime_resume_and_get(pd)` → `scpsys_power_on` | S / C |
| 13c | SPM 0x180 and 0x184 bit 1 | poll until both set | stock: unbounded | 0xc08b3c14-…c30 | genpd: both, 10 µs / 1 s. Then the shim waits again for **both** set, 1 s. Otherwise it runs the off path and returns -EIO. | C; the bound is U |
| 13d-f | 0x32c CLK_DIS:=0, ISO:=0, RST_B:=1 | — | — | 0xc08b3c34-…c60 | genpd, same order | S / C |
| 13g | INFRACFG_AO 0x100012a4 (bus-protect CLR) | 0x6000, no ack wait | — | 0xc08b3c78 | `BUS_PROT_WR_IGN` | S / C |
| 14 | — | — | udelay(10) | @0x5ce0 | same | S / C |
| 16 | CONN MCU 0x18070008 | read until 0x00000699, at most 10 tries | msleep(20) per miss | @0x2640; stock boot log: first read 0x0 | Same loop, but **fails with -ETIMEDOUT** (stock returned 0). Reached only with CONN confirmed on. | C |
| 18 | CONN MCU 0x18070110 (ACR) | `\|= BIT(18)` | — | @0x2204 | same | S / C |
| 20 | TOPRGU 0x10007018: release | `(v & ~BIT(12)) \| 0x88000000` | — | @0x28b4 | `reset_control_deassert` | S / C |
| 21 | — | — | msleep(20) | @0x5d6c | same | S / C |
| 22 | IRQ SPI 233 | `request_threaded_irq`, flags = DT cell 8 (IRQF_TRIGGER_LOW), then disabled | — | @0x5fa4 | same, recorded once per power-on | S / C |

**Unwind on any failure** (wmt-port-notes §(l), "Unwind"):
- The steps are undone in reverse order.
- If CONN may still be on (fault latched), the CORE rails, the clock-buffer request and (TCXO only) VCN28 stay on, loudly logged.
- The MCU reset stays asserted.
- WMT stays POWER_OFF.

**Probe-time steps**, done once in the consys probe:
- **P3**: the memory-region contract (I5).
- **P5**: the EMI remap, `INFRACFG_AO+0x380 := 0x23BC` after the old-value check.
- **P6**: `ioremap(base+0x80000, 0x55c00)` and zero it.
- **P7**: the regulators, looked up before the remap.
- The stock **P4** (MPU region 22) is not done.

### 3.2 Power-off (`reg_ctrl(0)`) and reset

| Step | Stock (S) | Port (C) |
| :-- | :-- | :-- |
| O2a | INFRACFG_AO 0x100012a0 := 0x6000 (bus protect SET) | genpd `scpsys_bus_protect_set` |
| O2b | poll 0x10001228 & 0x6000 == 0x6000, at most 900001 polls, then WARN and **continue** | genpd: 10 µs / 1 s. On timeout it **aborts**: protection stays set and the domain stays on. The shim sees no `GENPD_NOTIFY_OFF` and latches the fault. |
| O2c | 0x32c: ISO:=1, CLK_DIS:=1, RST_B:=0, PWR_ON:=0, PWR_ON_2ND:=0 | Same, except that PWR_ON_2ND is cleared before PWR_ON (D1, accepted) |
| O2d | poll until 0x180 **and** 0x184 bit 1 clear, unbounded | genpd stops when **either** bit is clear (D2). The shim then requires both clear within 1 s **plus** `GENPD_NOTIFY_OFF`. |
| O3 | `clk_buf_ctrl(CONN, 0)`, no write | only if not keep; inert |
| O4 | VCN18_EN:=1, SW_OP_EN:=1, vcn33_bt off, the same two writes again, vcn18 off | Only if CONN is confirmed off, in stock order. A failed disable keeps its vote and state bits (3c1bdc4d2, 0108). |
| leftover votes EFUSE, BT, WIFI_WMT | stock switches them off with CONSYS powered | always released |
| O5 | free SPI 233 | once per power-on |

- The MCU reset is not asserted on power-off on either side. The next power-on asserts it (step 11).
- **Whole-chip reset** is `reg_ctrl(0)` followed by `reg_ctrl(1)`, up to 10 retries (`wmt_lib_cmb_rst`):
  - if the power-off is not confirmed, the step aborts;
  - since 755ba7683 (0120) a failed hardware reset fails the step, where the vendor reported success;
  - after the last failure the result is `RESET_END_FAIL`.

### 3.3 Differences from stock (complete list)

All items are C:
1. A failed power-on is aborted and undone (deliberate, requested). A chip-ID timeout is an error.
2. Power-on and power-off are confirmed and faults latch (§3.4).
3. D1, D2 and the 1 s bounds in the generic `mtk-pm-domains` driver (soc-glue §1.4). Stock waits without a bound.
4. The MCU reset goes through mtk_wdt's reset controller (same value). The EMI remap goes through the infracfg syscon, with the old-value check, exact read-back and contract. AP2CONN_OSC_EN goes through the syscon.
5. No PMIC DCXO co-clock probing (0x701E/0x7000 are outside the MT6357 map). Co-clock comes from `WMT_SOC.cfg` `co_clock_flag=1`, which stock also used whenever it was non-zero (wmt-port-notes §(n)).
6. The `sw_init` EFUSE PALDO ON is removed, to match the stock binary.
7. Regulator reference counts are kept per user vote. They equal the stock counts in normal operation.
8. VCN18_EN:=0 on the error path of a failed VCN18 power-on.
9. In the probe, the regulator lookup comes before the remap. A failed remap, ioremap or pinctrl fails the probe. The reservation contract is enforced (I5).
10. A failed hardware reset fails the whole-chip reset step (755ba7683, 0120). The vendor reported success.
11. No EMI MPU programming: neither stock P4 (region 22) nor the WLAN region 21 (§3.8).

wmt-port-notes §(l) "All differences" covers items 1-10.

### 3.4 Confirmation and fault-latching rules (`drivers/misc/mediatek/mtk_wcn_mainline.c`, C)

- **Confirmed on**: genpd power-on returned 0, and then SPM+0x180 **and** +0x184 bit 1 read set within 1 s (10 µs poll). Only then is `conn_confirmed_on` set. No CONN register is touched before that: the chip-ID poll, ACR, the debug readers and the HIF.
- **Confirmed off**: `pm_runtime_put_sync`, then both acks read clear within 1 s, **and** the genpd notifier saw `GENPD_NOTIFY_OFF`.
- **Latch** (file-static `conn_fault`, which survives a rebind and is cleared only by a confirmed off) is set when any of these happens:
  - power-on fails with an ack left set;
  - acks are not confirmed after a power-on and the off path fails;
  - an off is not confirmed;
  - an ack is set at probe, before the first power-on.
- **While latched**:
  - power-off and remove keep CORE (vcn18, vcn33_bt plus op bits), the clock-buffer request and, with TCXO only, VCN28;
  - WMT keeps POWER_ON with `g_pwr_off_unconfirmed`;
  - the next power-on first does one runtime-PM get/put "retry-off" cycle. If that is not confirmed, the power-on returns -EBUSY and nothing is touched;
  - a faulted unbind deliberately leaks the enabled regulator handles instead of calling `regulator_put()` on them.
- **Bounds**: the 1 s timeout and 10 µs period are the ones `mtk-pm-domains` uses for the same bits (`MTK_POLL_TIMEOUT`, `MTK_POLL_DELAY_US`).

### 3.5 Device-tree contract

Full listing: soc-glue §5. These are all `status = "disabled"` in `mt6739.dtsi` and enabled in `mt6739-skyroam-solis-lite-wifi.dts`.

| Node | Key properties | Why |
| :-- | :-- | :-- |
| `/reserved-memory/consys@77800000` (`consys_mem`) | `compatible = "mediatek,consys-reserve-memory"`, `reg = <0 0x77800000 0 0x200000>`, `no-map` | §3.8 |
| `/soc/syscon@10006000` (SPM, `scpsys`) → `power-controller` (`spm`) | `mediatek,mt6739-power-controller`, `access-controllers = <&infracfg>`, `power-domain@0` = `MT6739_POWER_DOMAIN_CONN` | CONN genpd provider, `MTK_SCPD_KEEP_DEFAULT_OFF` |
| `/soc/watchdog@10007000` | `#reset-cells = <1>` (board file). `reg` size 0x1000 since Rev 7. | `MT6739_TOPRGU_CONN_MCU_SW_RST` = 12 |
| `/soc/pwrap@1000d000/pmic` (`pmic`) `regulators` | `ldo-vcn18` 1.8 V, `ldo-vcn28` 2.8 V, `ldo-vcn33-bt` 3.3 V, `ldo-vcn33-wifi` 3.3 V, each with enable-ramp 264 µs, no always-on | the CONSYS supplies |
| `/soc/consys@18070000` (`soc_consys`) | `mediatek,mt6739-consys`; reg[0] MCU 0x18070000+0x200, reg[1] TOPRGU 0x10007000+0x100, reg[2] TOPCKGEN..INFRACFG_AO 0x10000000+0x2000, reg[3] SPM 0x10006000+0x1000; IRQ SPI 233 level-low and SPI 235 edge-falling (unused); `resets`/`reset-names = "conn"`, `memory-region`, `mediatek,infracfg`, `mediatek,pmic`, four `*-supply`. **No `power-domains`.** | Overlapping regs are mapped with `devm_ioremap`, without a region request. |
| `consys/conn-power` | compatible-less child, only `power-domains = <&spm MT6739_POWER_DOMAIN_CONN>` | §3.9 |
| `/soc/wifi@180f0000` | `mediatek,wifi`, reg 0x5c, SPI 234 level-low, `clocks = <&infracfg CLK_INFRA_AP_DMA>` "wifi-dma". **No `power-domains`.** No `mac-address` in this board file. | gen2 HIF |
| `/soc/btif@1100c000` | three regs (BTIF, AP-DMA TX 0x11000600, RX 0x11000680), SPI 112/108/109, clocks `btifc` = `CLK_INFRA_BTIF`, `apdmac` = `CLK_INFRA_AP_DMA` | BTIF |

The label is `soc_consys` and not `consys`, so the ODM overlay's `consys` fragment lands in `/vendor-overlay-sink`.

### 3.6 Regulators and the six PMIC mode bits

Sources: 02 §5 (S), soc-glue §3 (C), wmt-port-notes §(k).

| Rail | Stock state with Wi-Fi up (S, live) | Used for | Mainline |
| :-- | :-- | :-- | :-- |
| vcn18 | on, 1.8 V | CONSYS core, always while CONSYS is on | `ldo-vcn18` (0x1a58 bit 0) |
| vcn33_bt | on, 3.3 V | switched on with vcn18 in every power-on, also for Wi-Fi only | `ldo-vcn33-bt` (0x1b1c bit 0; vsel 0x1c1c [9:8], shared) |
| vcn33_wifi | on, 3.3 V | Wi-Fi function (wlan probe and remove) | `ldo-vcn33-wifi` (0x1b2a bit 0) |
| vcn28 | **off** (use 0) | co-clock: only for the efuse read at power-on | `ldo-vcn28` (0x1b88 bit 0) |

| PMIC field id | Register, bit | Written by the port |
| :-- | :-- | :-- |
| 0xc2f VCN18_EN | 0x1a58 bit 0 | yes |
| 0xc31 VCN18_SW_OP_EN | 0x1a5a bit 0 | yes |
| 0xd03 VCN33_HW0_OP_EN | 0x1b1e bit 1 | yes |
| 0xd08 VCN33_HW0_OP_CFG | 0x1b24 bit 1 | yes |
| 0xd3b VCN28_HW0_OP_EN | 0x1b8a bit 1 | yes |
| 0xd41 VCN28_HW0_OP_CFG | 0x1b90 bit 1 | yes |

- The six fields are written only through `connectivity_export_pmic_set_register_value()` with `regmap_update_bits` on the pwrap regmap. Any other id gets `WARN_ONCE` and -EINVAL, with no write. Raw PMIC access is refused.
- **At registration** (soc-glue §3), only one write is possible: if the boot chain left the shared VCN33 selector at another value, it is moved to 3.3 V and the core logs "Bringing … into 3300000-3300000uV".
- Rails without a DT node get no constraints and are never written.
- `regulator_ignore_unused` (forced command line) disables the late cleanup.
- **Rail state at kernel entry: U.**

### 3.7 Clocks and IRQs

Sources: 02 §6, §7 (S); soc-glue §5.

- **Clocks**:
  - `CLK_INFRA_BTIF` (26) for BTIF.
  - `CLK_INFRA_AP_DMA` (40) for BTIF DMA and the Wi-Fi HIF DMA.
  - `CLK_INFRA_PMIC_CONN` is `CLK_IS_CRITICAL` in the base clock driver.
  - CONN power is a power domain, not a clock.
  - The CONSYS AHB clock is an empty stub on MT6739.
  - `clk_ignore_unused` is on the command line.
- **IRQs** (all through `sysirq`, which inverts the polarity for the GIC as on stock). The vendor code passes the raw DT flags cell (8 = `IRQF_TRIGGER_LOW`) to `request_irq`.

  | Line | Name | Requested by |
  | :-- | :-- | :-- |
  | SPI 233 L | `BTIF_WAKEUP_IRQ` | wmt |
  | SPI 234 L | `AHB_SLAVE_HIF` | wlan |
  | SPI 112 | BTIF | btif |
  | SPI 108, 109 | BTIF TX and RX DMA | btif |
  | SPI 235 | — | requested by nobody, on stock either |

### 3.8 Reserved EMI region, remap, EMI MPU

| Item | Value | Status |
| :-- | :-- | :-- |
| Region | 2 MiB at 0x77800000, `no-map`, static. Stock used a dynamic node that always resolved to this slot. | S (pstore "PHY layout", bit-flipped; DT constraints; LK mblocks) |
| No overlap with LK mblocks | normal boot (live FDT) and recovery boot (mainline trial-3 dmesg) | C (soc-glue §4). Not re-confirmed in a Stage-2 boot, because the Trial #4 captures are not committed. |
| `no-map` is mandatory | ARM32 `ioremap()` refuses mapped RAM (`arch/arm/mm/ioremap.c:285`) | C |
| Driver lookup | `memory-region` phandle → `of_reserved_mem_lookup()` → `gConEmiPhyBase`/`gConEmiSize`. The probe fails without it. | C |
| Contract | 2 MiB aligned, `base >> 21 <= 0x1fff`, size >= 0xd5c00. Checked before the remap and before the clear. | C (I5) |
| Remap | INFRACFG_AO+0x380 := `((base>>21) & 0x1fff) \| BIT(13)` = 0x23BC. CONN address 0xF0000000 maps to `base`. The firmware EMI base is 0xF0080000 = base + 0x80000. | S (@0x2838) / C |
| Layout | [base, +0x80000): CONSYS-private (I). [+0x80000, +0x55c00): shared window, ioremapped and zeroed at probe, holding the paged trace and dump, control words and FW info. The rest: use undetermined. | S / I |
| Stock EMI MPU | Region 22 = [base+0x80000, end]: locked; AP and CONN allowed, others forbidden (wmt probe). Region 21 = [base, base+0x7ffff]: **AP forbidden** (wlan `HifPdmaInit`). Both via ATF SMC 0x82000209. | S (02 §3) |
| Port EMI MPU | **Not programmed.** Both shims log the assumption once. No MPU region covers the window before the kernel. | I (02 §3: LK's only MPU writer is called only by the modem loader; the default-allow semantics are assumed) |

### 3.9 CONN power-domain consumer design

Sources: soc-glue §1.5, §5a.

1. The CONN domain is flagged `MTK_SCPD_KEEP_DEFAULT_OFF`. At probe, genpd only reads 0x180/0x184 and starts off, so CONN is never powered at boot. Without the flag the provider would power CONN at probe and keep it on until sync_state.
2. **No bindable node carries `power-domains`.** For a device with one `power-domains` entry, `platform_probe` → `genpd_dev_pm_attach` powers the domain before the driver's `probe()`, and 7.3.6 has no opt-out (soc-glue §1.5). On `consys` that would release the CONSYS MCU before the remap, the rails and the reset assert. On `wifi` it would happen at every wlan bind.
3. So `consys/conn-power` is a compatible-less child that only holds the property. The consys probe:
   - creates it with `of_platform_device_create()` (never bound);
   - attaches with `dev_pm_domain_attach_by_id(&cpdev->dev, 0)`, which does not power on;
   - treats a NULL result as -ENODEV;
   - adds a genpd notifier.
4. Power is switched explicitly: `pm_runtime_resume_and_get(pd)` at stock step 13, and `pm_runtime_put_sync(pd)` at O2, each followed by the confirmation of §3.4. `put_sync` cannot tell whether the domain went off (genpd swallows a failed power-off), which is why the notifier and the SPM acks are required.
5. **Teardown**: power off first (confirmed), then `dev_pm_domain_detach`, then `of_platform_device_destroy`. Destroy clears `OF_POPULATED`, so a rebind can create the child again.
6. The SoC-worker recipe accepted the notifier *or* the SPM bits as confirmation. The code requires both (stricter; §11).

### 3.10 Boot-chain assumptions (nothing in this series writes these)

Since 0124 the consys probe reads each of these, read-only, before its first write. It logs one `[CONSYS preflight]` line per register, and a `[CONSYS preflight] MISMATCH:` line when the value differs from the stock analysis. The "expected" values are inferences from that analysis (I), except where marked. A clean report retires an assumption for that boot only. The first-trial use is in §10.2 TA3.

| Assumption | Evidence | If wrong | Retired by (pre-flight line) |
| :-- | :-- | :-- | :-- |
| SPM POWERON_CONFIG_EN (SPM+0x000) = 0x0b160001 (write enable, key 0x0b16) | No writer in the stock kernel or modules; the vendor write is commented out (I; 02 §4.3) | SPM writes are ignored. The first power-on returns -ETIMEDOUT after 1 s, with no hang (C). | `SPM 0x000 POWERON_CONFIG_EN = 0x…: bit 0 = 1`. MISMATCH if bit 0 = 0. |
| 26 MHz XO_WCN on: PMIC 0x788 [4:3] XO_EXTBUF2_MODE = 3; PMIC 0x44a bit 0 RG_SRCLKEN_IN3_EN = 0 at cold boot (PWRAP hardware-driven to 1 when CONN powers on) | Stock `clk_buf_ctrl(CONN)` does zero writes for `XO_WCN`; preloader sets `DCXO_CW00 = 0x4e1d` (`mode = 3`) and PWRAP `DCXO_CONN_ADR0/WDATA0/ADR1/WDATA1 = 0x44a 0 44a 1`, `DCXO_EN = 0x2` (verified on Stock Android `/sys/power/clk_buf/clk_buf_ctrl` and live Step 1; L/S). Mainline `pwrap_mt6739` preserves PWRAP DCXO registers. | If `DCXO_CW00` mode ≠ 3, CONSYS has no 26 MHz clock and chip ID never reads `0x0699`. | `PMIC 0x788 DCXO_CW00 = 0x4e1d: XO_EXTBUF2_MODE as [4:3] = 3 …` (MISMATCH if mode ≠ 3); `PMIC 0x44a = 0x0000: RG_SRCLKEN_IN3_EN (bit 0) = 0` logged informational (Patch `0162`). |
| CONN off at entry: 0x180/0x184 bit 1 = 0; CONN_PWR_CON [4:0] = 0x12 (ISO + CLK_DIS); bus protect 0x228 bits 13/14 = 0/0 at cold-boot POR (or 1/1 after power-off; strictly 1/1 once `conn_ever_powered` is set) | Measured live on physical MT6739 in Step 1 (`0x180/0x184 = 0x30005f4c`, `0x32c = 0x32`, `0x228 = 0xfe1f99b8` -> bits 13/14 = `0/0`; L). After any `scpsys_power_off()`, bits 13/14 become `1/1` (S). Half-set (`0/1` or `1/0`) is always rejected (Patch `0162`). | A set ack makes genpd warn at boot; the glue latches `conn_fault` and refuses normal load / EMI remap. | `SPM 0x180 = …, 0x184 = …: CONN ack bit 1 = 0 / 0`; `SPM 0x32c CONN_PWR_CON = …: bits[4:0] = 0x12 …`; `INFRACFG_AO 0x228 TOPAXI_PROTECTSTA1 = …: CONN bits 13/14 = 0/0` (cold POR) or `1/1` (post-power-off). Also TA2. |
| INFRACFG_AO+0x380 = 0 (cold) or 0x23BC at entry | formula V (02 §12 item 3) | In a normal load, the probe refuses (prints both values) if bits outside 0x23BC are set | `INFRACFG_AO 0x380 EMI remap = 0x…`. MISMATCH if neither 0 nor the value for this region. |
| CONN MCU reset bit (TOPRGU 0x10007018 bit 12) at entry | **U**: not in any earlier log | Only matters if CONN were powered at entry. The port asserts it before every power-on. | `TOPRGU 0x18 SWSYSRST = …: bit 12 (CONN MCU reset) = …`. Logged only, no MISMATCH: no expected value is known. |
| Rail states at entry (vcn18/28/33) and the six PMIC op-mode fields | **U** (02 §5, §12 item 7) | Not functional. The regulator core sees the boot state. | `PMIC 0x1a58 = …: … (bit 0) = …` (six lines) and `regulator vcn18: enabled N, NNNNNNN uV` (four lines). Logged only. Also `regulator_summary` (TA4). |
| EMI MPU: no region over 0x77800000; default allow | LK's MPU writer runs only from the modem loader; ATF only handles AMMS (I) | CONSYS EMI accesses are blocked, so firmware download or the shared memory fails | **Not retired**: not readable from mainline (no MPU driver, not in the report). Only the stock `mpu_config` can show it (02 §12 #9). |
| RF pinmux GPIO142-153 mode 1; SRCLKENA GPIO56/57/136 mode 1 | live stock `gpio_state.txt`; stage-2 pinctrl does not change modes (S) | no RF link to the MT6625LN | Not in the report: TA5, debugfs pinctrl |

---

## 4. Firmware and NVRAM

### 4.1 Files (`/lib/firmware/mediatek/mt6739/`)

| File | Stock source (S) | Size | Requested | Validation before use |
| :-- | :-- | :-- | :-- | :-- |
| `WMT_SOC.cfg` | `/vendor/firmware/WMT_SOC.cfg` (CRLF; `coex_wmt_ant_mode=1`, `wmt_gps_lna_pin=0`, `wmt_gps_lna_enable=0`, `co_clock_flag=1`) | 83 B | `wmt_drv` module load (`wmt_conf_read_file`). **Missing → module load fails** (vendor semantics). | Vendor key=value parser. A bad number is no longer stored uninitialised (dee4a6cdb, 0116). |
| `ROMv2_lm_patch_1_1_hdr.bin`, `ROMv2_lm_patch_1_0_hdr.bin` | `/vendor/firmware/` | 319 752 B, 179 919 B | Patch search at the first CONSYS power-on; download at every power-on | 28-byte header, no checksum (S, 01 §C.2). In-kernel search (§2.3): size > 28, `hdr[23]` equal to the FW version low byte, same count in all files, seq 1..count each exactly once. Expected on this unit: `_1_1` is seq 1 at addr 0x000af0, `_1_0` is seq 2 at 0x000600 (S); the FW-version low byte 0x00 is I. |
| `WIFI_RAM_CODE_6755` | `/vendor/firmware/` | 448 480 B | Each Wi-Fi start (`kalFirmwareImageMapping` from `wlanProbe`) | MTKW container, 4 sections, CRC32 over `file[8:]` = 0x67ba1703 (S). Before anything is sent, `wlanFwContainerCheck()` validates header, section table, source and destination ranges, then the CRC (a4a1b6209, 0128, §1.2 I2; host replica `tmp/wlan/fwcheck.py`). The name follows from HIF reg 0x180f0000 & 0xffff = 0x0699 → 0x6755 (I, 01 §C.1). |
| `nvram/WIFI` | `libcustom_nvram.so` symbol `stWifiCfgDefault`, file offset 0x1290c. Stock runtime path: `/vendor/nvdata/APCFG/APRDEB/WIFI`. | 1024 B | Each Wi-Fi start (`glLoadNvram`) | §4.2 |
| `wifi.cfg`, `wifi_fw.cfg` (optional) | absent on stock | — | `firmware_request_nowarn` | silently skipped if absent |

Loader behaviour:
- WMT: one place prepends `mediatek/mt6739/` (`WMT_FW_PREFIX`, `linux/wmt_dev.c:452`) and passes a real device. -EAGAIN is retried at most 10 times, 100 ms apart (the vendor retried forever).
- `CONFIG_FW_LOADER_USER_HELPER` is off, so there is no 60 s fallback wait.
- wlan: `WLAN_FW_NAME_PREFIX` (gl_mainline_compat.h). It passes the HIF platform device. `-EAGAIN` is retried at most 10 times, 100 ms apart, the same as on the WMT side ("wlan: firmware - bound the -EAGAIN retry of the Wi-Fi RAM code request (79fdb6883, 0131)"; the vendor looped forever without a delay).
- **Timing**: `WMT_SOC.cfg` must be in the root file system **before** `modprobe` (it is read at module init). The other files are requested only after `printf 1`.

**Staging.** `tools/stage-firmware.sh [--src DIR] [--dest DIR] [--with-unit-mac IMG] [--allow-hash-mismatch]`:
- copies the four stock files after a sha256 check against values pinned in the script. They are identical to `phase1/stock/MANIFEST.sha256`, re-checked by this author.
- extracts `nvram/WIFI` with `tools/extract-wifi-nvram.py`, writes `README.txt` and `SHA256SUMS`, and runs `extract-wifi-nvram.py --check`.

The output is `out/firmware/lib/firmware/mediatek/mt6739/` (949 258 bytes). See `tools/README-firmware.md`.

**Redistribution.** The firmware is MediaTek/vendor property taken from the user's own device. It is not part of the patches and is not redistributable with this project (README-firmware, stage-firmware README.txt).

### 4.2 NVRAM record

- **Format**: the raw 1024-byte `WIFI_CFG_PARAM_STRUCT`, little-endian. Field offsets are in 01 §E.1 and wlan-port-notes §(e):
  - versions at 0x00/0x02/0x100/0x102;
  - MAC at bytes 4..9;
  - country at 0x0a;
  - TX power table `rTxPwr` 0x0c..0x33;
  - efuse override 0x34..0xc3;
  - `ucTxPwrValid`/`ucSupport5GBand` at 0xc4/0xc5;
  - band edge 0xc6..0xc9;
  - channel map 0xca/0xcb;
  - ext size u16 at 0xfa;
  - `ucEnable5GBand` at 0x106.
- **The 1024/1026 rule**: a 1024-byte (bare) or 1026-byte (the device's nvdata file, with a 2-byte trailer) record is accepted, and only the first 1024 bytes are used. Any other size gives "NVRAM record mediatek/mt6739/nvram/WIFI has N bytes, expected 1024 or 1026" (`platform.c`).
- **Refusal**: with a missing or rejected record, `glNvramStartAllowed()` (in `wlanProbe` right after `glLoadNvram`) fails the start with -ENOENT: "no valid NVRAM record (expected /lib/firmware/mediatek/mt6739/nvram/WIFI, 1024 or 1026 bytes): Wi-Fi not started …". Stock carried on with firmware defaults.
- **Override**: the module parameter `allow_missing_nvram=1` (bool, 0444) restores the vendor behaviour, with a warning at every start. It is for bring-up only.
- **Firmware push** (vendor, unchanged): `wlanLoadManufactureData` requires own versions ≠ 0 and peer versions ≤ 0x200. If ext size ≥ 1024, it sends all 1024 bytes as CMD 0xEF, then applies TX power, band edge and domain (01 §E.1).
- **Writes**: NVRAM writes (OID/iwpriv) are compiled out (`CFG_WLAN_ANDROID_DEBUG_IO=0`). They fail, and the cached copy is unchanged.
- **MAC precedence** ("wlan: gen2: MAC address precedence DT > NVRAM > efuse > random; no MAC in default logs (3d5d6eb05)"):
  1. `of_get_mac_address()` on the `mediatek,wifi` node (`mac-address`, `local-mac-address`, nvmem cell);
  2. NVRAM bytes 4..9 if `is_valid_ether_addr`;
  3. efuse;
  4. `eth_random_addr()` with a warning.

  Only the source is logged at INFO, never the address. The wifi board DTS has no MAC and the staged record's MAC is zero, so **as staged** the MAC comes from efuse if valid, else it is random per start. The vendor "NVRAM WARNING" pseudo-BSS then appears in scans (wlan-port-notes §(s) 4).
- **Where the unit MAC lives** (no value quoted): bytes 4..9 of the WIFI record inside the eMMC `nvram` partition (MTK BinRegion, record at image offset 0x2003c, MAC at +4). `proinfo` holds no copy (01 §E.2). `stage-firmware.sh --with-unit-mac IMG` copies it into a private staging tree. The tools never print it.

### 4.3 Provenance of the staged project-default record

| Question | Answer | Status |
| :-- | :-- | :-- |
| What is staged | The `stWifiCfgDefault` object in the stock `vendor/lib/libcustom_nvram.so`, file offset 0x1290c, 1024 bytes. The library's sha256 121d9985… is listed in `phase1/stock/MANIFEST.sha256`; `stage-firmware.sh` checks only that the file exists. The extractor locates the object by its ELF symbol (and requires symbol size 1024) or, failing that, by a unique structural match. It then validates the record. Its MAC bytes are zero in the library itself. | S. `out/firmware/…/nvram/WIFI`: 1024 B, MAC all-zero, Part1Own 0x010d, Part2Own 0x0001, ext size 1024, `ucTxPwrValid=1`, 5 GHz supported and enabled, country 0x0000, TX table populated, channel-list map 0. Checked here with `extract-wifi-nvram.py --check`. |
| Evidence that the unit's own record equals it except the MAC | The unit's record was taken from `dump/nvram.img` (image offset 0x2003c, 0x402 bytes) and compared byte for byte with the library object: identical except bytes 0x4-0x9. | S, 01-stock-stack §E.2 (phase-1 worker). Reproducible with `extract-wifi-nvram.py --from-nvram-img IMG --verify-against LIB`, which fails on any difference outside 4..9. Not re-run for this document. |
| What it implies | The unit's NVRAM carries no per-unit Wi-Fi calibration. The staged record gives the firmware exactly the TX-power table, band-edge values, 5 GHz flags and efuse-override bytes the stock unit sends (CMD 0xEF). | S |
| What it does not imply | That the unit has no per-unit RF calibration: per-unit trim is believed to live in the MT6625 efuse and to be applied by the firmware itself (I). That the stock TX table is right for any country. Anything about other units, since only one unit was examined. | I / U |

---

## 5. TX power: who controls what

| Controlled by | What | Evidence |
| :-- | :-- | :-- |
| NVRAM record (CMD 0xEF + `nicUpdateTxPower`) | Per-rate TX power table `rTxPwr` (0x0c..0x33, valid flag 0xc4 = 1 in the staged record), band-edge values (0xc6..0xc9), 5 GHz enable. In the staged record these are the project defaults (§4.3). | 01 §E.1 (S) |
| Vendor per-country power-limit table | `CFG_SUPPORT_PWR_LIMIT_COUNTRY = 1` (`gen2/include/config.h:807`); `rlmDomainSendPwrLimitCmd()` (`mgmt/rlm_domain.c:947`). The port selects the table by cfg80211's alpha2. Country 0 / world has no entry (wlan-port-notes §(p), §(q)). | C |
| Firmware and efuse defaults | used for everything above if NVRAM is absent (`allow_missing_nvram=1`), and for per-unit trim (I) | 01 §E.1 |
| TX power back-off | `PRIV_CMD_SET_TX_POWER`, behind CAP_NET_ADMIN (SAR use) | wlan-port-notes §(m) |
| cfg80211 / regulatory core | Channel set, NO_IR / passive and RADAR flags, AP start (`cfg80211_reg_can_beacon`), and no DFS beaconing (no radar detection capability). The driver turns the flags into the firmware channel and passive-scan plan. | wlan-port-notes §(q) (C) |
| **Not** controlled by the regulatory core | TX power. The driver advertises `max_power = 30` (dBm) on every channel (`gl_init.c` CHAN2G/CHAN5G and the P2P copies), and the firmware does not receive `max_reg_power`/EIRP. | C (wlan-port-notes §(q) "Not derived from cfg80211") |

**Per-channel limits: what the driver sends to the firmware.** Sources: wlan-port-notes §(x) "TX-power provenance". Spot-checked on `wifi`; see the last column.

| # | Path | Command(s) sent | When | Checked here |
| :-- | :-- | :-- | :-- | :-- |
| 1 | NVRAM per-rate table `rTxPwr`, sent when `ucTxPwrValid ≠ 0` (NVRAM version 0x0001 forces valid). Per-channel/mode back-off `arRlmMitigatedPwrByChByMode` (`CFG_SUPPORT_TX_POWER_BACK_OFF=1`, `config.h:782`). With ext size ≥ 1024, the whole record also goes to the firmware, which may read its own power fields from it. | `nicUpdateTxPower` → `CMD_ID_SET_TX_PWR`; `nicUpdateTxPowerOffset` → `CMD_ID_SET_TX_PWR_OFFSET`; `CMD_ID_SET_NVRAM_SETTINGS` (the CMD 0xEF of §4.2) | adapter start | `wlanLoadManufactureData` path in `wlan_lib.c` |
| 2 | 2.4 GHz band edge: NVRAM `fg2G4BandEdgePwrUsed`, `cBandEdgeMaxPwrCCK/OFDM20/OFDM40`, with `cBandEdgeCert = getBandEdgeCert()`. That function returns **KCC** if the first 2.4 GHz run of the channel plan starts at 1 and has 13 channels, else FCC (`wlan_lib.c:3807`). | `CMD_ID_SET_EDGE_TXPWR_LIMIT` | adapter start only; not re-sent on a regulatory change | yes |
| 3 | 5 GHz band edge: NVRAM `aucEFUSE[10..12]` (valid flag, OFDM20, OFDM40) | `CMD_ID_SET_5G_EDGE_TXPWR_LIMIT` | adapter start only | yes |
| 4 | Vendor per-country table (`CFG_SUPPORT_PWR_LIMIT_COUNTRY=1`). cfg80211's alpha2 → `glRegCountryCode()`: A-Z pairs only, otherwise `COUNTRY_CODE_NULL` (`gl_init.c:1989`) → `rlmDomainSendPwrLimitCmd()`. It picks an entry of `g_rRlmPowerLimitDefault[]` (`include/mgmt/rlm_txpwr_init.h:47`), with per-sub-band limits for ch 1-14, 36-48, 52-64, 100-144, 149-165, plus per-channel overrides from `g_rRlmPowerLimitConfiguration[]`. The units are 0.5 dB (I, vendor convention). **The world domain or an unlisted country sends country 0 with no channel entries: no country limit.** | `CMD_ID_SET_COUNTRY_POWER_LIMIT` | adapter start and every successful regulatory push (its result now gates, §6) | `glRegCountryCode`, the table location, the send path |
| 5 | Firmware and efuse defaults | — | — | not visible to the driver (I) |
| — | User-settable | only `PRIV_CMD_SET_TX_POWER` ("set_txpower", CAP_NET_ADMIN). The station wiphy has no `set_tx_power` op. The P2P op returns -EINVAL ("not implemented yet", `gl_p2p_cfg80211.c`). wext `SIOCSIWTXPOW` only switches the radio state. | — | the station op table has no `set_tx_power` |

**Consequences** (stated plainly; also §10.1 R8):
- The regulatory core's power limits (`max_power`, `max_reg_power`, `max_antenna_gain`, the regdb EIRP rules) never reach the firmware. It influences TX power only through the alpha2, which selects the vendor table of path 4, and through the allowed and passive channel sets.
- **"KCC" band-edge classification**: path 2 classifies any plan whose first 2.4 GHz run is 1-13 as "KCC". The port derives the plan from cfg80211, so an ETSI 1-13 domain gets "KCC", as stock did for its own 1-13 group. By the same rule this probably applies to the world domain (I: `glRegAddRuns` not traced). What KCC changes in the firmware's band-edge handling is unknown (U).

---

## 6. Regulatory behaviour

| | Stock (S/C, wlan-port-notes §(p)) | Port (C, wlan-port-notes §(q)) |
| :-- | :-- | :-- |
| wiphy flags | `REGULATORY_CUSTOM_REG` on both wiphys, no `reg_notifier`, no hint. The core never applied its world domain to them. | No `CUSTOM_REG`: the core's current domain applies. `mtk_reg_notifier` is set, and the P2P wiphy has its own channel tables. |
| Domain at start, staged NVRAM (country 0) | Driver default index 20: 2.4 GHz 1-13; 5 GHz 36-48, 52-64, 100-144, 149-165, **all active**, no DFS flag to the firmware. `wlanUpdateChannelTable` advertised them without NO_IR or RADAR. | **World domain**: 2.4 GHz 12-13 and all of 5 GHz are passive/no-IR, and AP only on 1-11 (bringup §3). The firmware plan is built from cfg80211's flags (`glRegBuildDomains`) and pushed at adapter start, so the firmware never receives the permissive default. |
| `iw reg set XX` | Changed only cfg80211's view; the firmware kept its own | Core applies → `mtk_reg_notifier` (under RTNL) → `wlanoidSetRegDomain` via `kalIoctl`. It is skipped while Wi-Fi is off or halted, and the next start picks the domain up. |
| Other country setters | `/proc/net/wlan/country`, wext `COUNTRY`, vendor command, NVRAM/`wifi.cfg` | All of them become `regulatory_hint()` ("wlan: gen2: follow cfg80211's regulatory domain (reg_notifier) (a7b1c07f8)", "wlan: gen2: wext SIOCSIWPRIV "COUNTRY xx" becomes a regulatory hint (7927597da)") |
| Limits | — | At most 6 runs per band (`MAX_SUBBAND_NUM`); excess runs are dropped (the plan can only shrink). Beacon hints that lift NO_IR do not reach the firmware (more restrictive). The firmware's interpretation of the domain and passive commands is inferred, not tested (I). |
| Failure gating (what happens when the push fails) | Stock: failures only logged; the OID returned success right after queueing | "wlan: regulatory - latch "out of sync" when a push fails, gate scan/connect/AP/TX (a2c2a7ffe, 0130)", §1.2 I4.<br>- **State**: PENDING per instance until the card-ready push succeeds; OK; FAILED after any failed push (allocation, queueing, send failure, OID timeout, card not ready).<br>- **While not OK**: scan, sched scan, connect, assoc, IBSS, ROC, mgmt TX, AP start, TDLS mgmt TX and P2P discovery/connect return -EPERM. The scan/connect OIDs are refused in `kalIoctl`. Data TX is dropped and carrier is off on wlan0 and the P2P interface.<br>- **Retry**: the next regulatory notifier, or the next adapter start.<br>- **Coordinator's decision**: existing links are not torn down, and firmware background scans are not gated. |

Check with `iw reg get` and, as root, `cat /proc/net/wlan/country`. `CONFIG_CFG80211_REQUIRE_SIGNED_REGDB=y`, so user space needs `wireless-regdb` (signed `regulatory.db`).

---

## 7. Integration with `../kernel7`

### 7.1 Base

- **Source**: outer commit 385747ccdd57efd1769696ecde0938d8818d3ed6, "kernel7: Stage 2 (Rev 7) eMMC/pinctrl/PMIC/RTC verified live (Trial #4)".
- **Snapshot**: `git -C .. show 385747c:kernel7/patches/<name> > base-patches/<name>` (`base-patches/SNAPSHOT.txt`). 16 files; `SHA256SUMS` sha256 a401d35dd9a6041822bbcbcf9fe053c8801fac78099c5c8b78c135b909b0edf3. The Rev 4 snapshot is kept in `base-patches-r4/`.
- **Base branch**: `git am --committer-date-is-author-date` on `v7.3.6-pristine` (tree bc4caf7c84845bbd19117a4986759bb29508a0c0) gives tag `solis-base-r7` = 61ada060a, tree 9aeb7a546ab98d296afc4baa6309d19b524aa9ac. verify-from-pristine reproduces it from the tarball.
- **The 16 patches**: PORT_NOTES §4.1 @385747c. 0001-0009 are the board port; 0010 TOPRGU reset; 0011 TOPRGU logging; 0012 pwrap warm handover; 0013 pmic-keys release IRQ; 0014 `default_ro_main`; 0015 empty mmc0 pinctrl states; 0016 `MMC_BLOCK_MINORS=64` and `mmcblk.default_ro_main=1`.

### 7.2 Overlap with the base and how to absorb a new base revision

Files of the base series that this series also changes (`git diff --name-only solis-base-r7 wifi`; the audit fixes touch nothing outside `drivers/misc/mediatek`):

| File (base patch) | This series | Conflict risk |
| :-- | :-- | :-- |
| `drivers/watchdog/mtk_wdt.c` (0010, 0011) | One define and one `.toprgu_sw_rst_num` line in `mt6739_data`. Relies on 0010's "register the reset controller only if `toprgu_sw_rst_num`". | Low. Git merged it automatically. |
| `arch/arm/boot/dts/mediatek/mt6739.dtsi` (0008) | One `#include` and three insertion points (after `pinctrl@10005000`, after `i2c@11009000`, at the end of `soc`) | Medium if 0008 is restructured |
| `arch/arm/boot/dts/mediatek/Makefile` (0008) | one line after the stage-2 DTB | Low |

The wifi board `#include`s `mt6739-skyroam-solis-lite-stage2.dts` and depends on:
- the labels `watchdog` and `pwrap`;
- the child name `pmic`;
- the stage-2 PMIC having no `regulators` node and no `pmic` label.

`solis_defconfig` is not touched (soc-glue §9).

**Rebase procedure** (as done for Rev 7, soc-glue §13.1-§13.2):
1. Snapshot the new patches from the committed outer tree, then verify with `cmp` and `SHA256SUMS`.
2. `git am --committer-date-is-author-date` them on `v7.3.6-pristine`, and tag the result.
3. `git rebase --committer-date-is-author-date --onto <new-base> solis-base-r7 wifi`.
4. Check:
   - patch-ids unchanged;
   - `git diff old-tip new-tip` equals `git diff old-base new-base`;
   - `git diff --quiet old-tip new-tip -- drivers/misc/mediatek`.
5. Then run the DTB comparison (soc-glue §13.4) and `tools/run-all.sh`.

### 7.3 The three DTBs

| DTB | Difference from the board team's build of the same name |
| :-- | :-- |
| `mt6739-skyroam-solis-lite.dtb` (stage 1) | Adds four **disabled** subtrees (`syscon@10006000` + `power-controller`, `btif`, `consys`, `wifi`). The new `power-controller` phandle renumbers later phandles by +1. A phandle-aware compare gives 0 other differences (soc-glue §11, §13.4). |
| `…-stage2.dtb` | same |
| `…-wifi.dtb` (new) | Stage 2 plus the reserved region, the PMIC regulators, `consys`/`wifi`/`btif`/SPM enabled, `#reset-cells` on the watchdog, and a phandle on `pmic`. Against stage 2 there are exactly three differences outside the added or enabled subtrees: watchdog `#reset-cells`, the watchdog phandle and the pmic phandle. pinctrl, pwrap, keys, rtc, mmc0, the static reservations and the overlay sink are identical (soc-glue §13.4). |

**ODM overlay check** (LK merges the stock `odmdtbo` into our tree): `tools/check-odm-overlay.sh DTB DTBO KBUILD`.
- It applies the stock dtbo with `fdtoverlay`.
- It requires byte-identical `/reserved-memory`, SPM, consys (with `conn-power`), wifi, btif, regulators and watchdog, and a merged size of at most 512 KiB.
- Final result on the `wifi` build: PASS for all three (55 649 / 56 095 / 56 987 bytes; `logs/final-overlay-check.txt`). The verification build (`logs/verify-summary.txt`) also passes all three.
- Caveat: LK uses libufdt, not libfdt (PORT_NOTES §4.3).
- The dtbo comes from `../kernel7/phase1/stock_odmdtbo_0.dtbo`, which is not committed at 385747c. Its identity with the factory dump was checked by the SoC worker (soc-glue §13.4).

### 7.4 Configuration and release rule

- `make solis_defconfig solis_wifi.config`. The fragment equals `config/wifi-{base,soc,mtk,wlan}.fragment` merged in that order, plus the release block (`logs/final-config-equiv.log`: identical).
- It sets:
  - `MODULES`/`MODULE_UNLOAD`, `CFG80211` + `CFG80211_WEXT`, `FW_LOADER`, `RFKILL`, `PACKET`;
  - `MTK_SCPSYS_PM_DOMAINS` (→ `PM_GENERIC_DOMAINS(_OF)`), `REGULATOR_MT6357`;
  - `MTK_BTIF`, `MTK_COMBO`, `MTK_COMBO_WIFI` (=m), `MTK_COMBO_CHIP_CONSYS_6739`;
  - the five interface options, all off (§9.1).
- **Release `7.3.6-solis-wifi7`** (`CONFIG_LOCALVERSION="-solis-wifi7"`, `LOCALVERSION_AUTO` off, build with `LOCALVERSION=` exported). The board kernel is `7.3.6-solis`.
- **MODVERSIONS is off**, so the module loader checks only the vermagic string. Install the zImage, the wifi DTB and the whole `lib/modules/7.3.6-solis-wifi7` from one build, never separately. `tools/collect-outputs.sh` fails the build if any module's vermagic differs (`out/RELEASE.txt`).

### 7.5 Inherited forced command line and what it means during a Wi-Fi trial

`console=ttyS0,921600n8 rdinit=/init clk_ignore_unused regulator_ignore_unused watchdog.stop_on_reboot=0 mmcblk.default_ro_main=1 panic=5 oops=panic softlockup_panic=1 workqueue.watchdog_thresh=10 rcupdate.rcu_cpu_stall_timeout=10 loglevel=7 printk.devkmsg=on` (`CONFIG_CMDLINE_FORCE=y`, `solis_defconfig:57-58`).

| Setting | Effect on a Wi-Fi trial |
| :-- | :-- |
| `oops=panic`, `CONFIG_PANIC_ON_OOPS=y`, `panic=5` | Any oops in a vendor module panics, and the board reboots 5 s later through TOPRGU (patch 0010). The live state is lost. The log survives only on the serial console (ttyS0, 921 600 baud) and in pstore: mainline sees the previous log as `console-ramoops-0`, the vendor kernel as `console-ramoops-2`. Survival across a warm reset was not measured (PORT_NOTES §3.6). WARNs do not panic (no `panic_on_warn`). |
| `softlockup_panic=1` | A CPU that does not schedule for about 20 s (2 × the default `watchdog_thresh`) panics. The BTIF polls are now bounded (B4). |
| hard-lockup detector (buddy), `BOOTPARAM_HARDLOCKUP_PANIC` off | A CPU stuck with interrupts off is reported by a buddy CPU, without a panic. This is useful if a CONN bus access stalls one core. |
| `DEFAULT_HUNG_TASK_TIMEOUT=10`, `BOOTPARAM_HUNG_TASK_PANIC=0` | "blocked for more than 10 seconds" warnings are **expected and harmless**. The `/dev/wmtWifi` writer waits up to ~18.5 s for `func_on`, and the patch download is long. |
| `workqueue.watchdog_thresh=10`, `rcupdate.rcu_cpu_stall_timeout=10` | warnings only (`BOOTPARAM_WQ_STALL_PANIC=0`) |
| `clk_ignore_unused`, `regulator_ignore_unused` | No unused clock or rail is switched off at late init. The VCN rails stay as the boot chain or the driver left them. |
| `mmcblk.default_ro_main=1` (eMMC read-only guard) | The eMMC main area is read-only from birth. The Wi-Fi stack writes no files: no kernel file I/O in WMT/BTIF, and the gen2 file writes are compiled out (`CFG_WLAN_ANDROID_DEBUG_IO=0`). So modules and firmware must be in the initramfs or copied to tmpfs. |
| `watchdog.stop_on_reboot=0`, initramfs monitor | The board team's initramfs services the watchdog every 2 s, never mounts the eMMC, and reboots at 600 s uptime unless `touch /run/stay-up` (PORT_NOTES §4.5). A run that ends in a watchdog reset makes LK write its crash dump to `expdb` (PORT_NOTES §3.4, §7). Whether a `panic=5` reboot counts as such a reset is not established here. |

### 7.6 What the board team would have to do to adopt the series

1. Append `patches/0017-0133` (117 patches, `patches/series`) after their 0016, or rebase as in §7.2.
2. Build with `make solis_defconfig solis_wifi.config` and `LOCALVERSION=` exported. The release is then `7.3.6-solis-wifi7`.
3. Boot with `mt6739-skyroam-solis-lite-wifi.dtb`. Their stage-1/2 DTBs gain disabled nodes (§7.3), and their overlay check still applies.
4. Put into the initramfs:
   - `lib/modules/7.3.6-solis-wifi7/` (six unstripped modules, 2 435 484 bytes at the final tip, plus `modules.dep`);
   - the firmware tree (§4.1, 949 258 bytes, not redistributable);
   - `iw`, `wpa_supplicant`, `wireless-regdb`, a DHCP client, and optionally `hostapd`.
5. The `WMT_SOC.cfg` file must be present before `modprobe`.

---

## 8. Build and reproduction

### 8.1 Commands

```sh
. wifi7/env.sh                    # toolchain from ../kernel7/toolchain, KSRC=src/linux-7.3.6, KOUT=out/build-arm, deterministic vars
wifi7/build.sh clean              # solis_defconfig solis_wifi.config; olddefconfig; make -j6 zImage dtbs modules
                                  #  -> logs/final-build.log; then tools/collect-outputs.sh:
                                  #     out/boot, out/modules, out/RELEASE.txt (vermagic check), logs/final-overlay-check.txt,
                                  #     logs/final-warnings.txt, out/SHA256SUMS
wifi7/tools/integrate-fixes.sh    # cherry-pick fix-wmt, fix-wlan (their commits on top of the audited tree 0edc2e997) onto `wifi`; patch-ids checked
wifi7/tools/export-patches.sh     # git format-patch solis-base-r7..wifi -> patches/0017-…, series, SHA256SUMS, README.md
                                  #  (deterministic: --zero-commit --full-index --binary -N; refuses a dirty tree)
wifi7/tools/verify-from-pristine.sh  # tarball sha256 8183d475…45723 -> git am base + series -> trees vs solis-base-r7/wifi
                                  #  -> from-scratch build -> byte compare vs out/ -> overlay check -> logs/verify-summary.txt
wifi7/tools/run-all.sh            # build.sh clean -> export-patches -> verify-from-pristine -> out/MANIFEST.txt
sh wifi7/tools/stage-firmware.sh  # -> out/firmware (section 4.1)
```

### 8.2 Patch series layout

| Patches | Group | Count |
| :-- | :-- | :-- |
| 0001-0016 (`base-patches/`) | Rev 7 board base | 16 |
| 0017-0024 | vendor imports and cherry-picks, Kconfig skeleton | 8 |
| 0025-0029 | SoC glue (pm-domain, TOPRGU reset, DT) | 5 |
| 0030-0065 | BTIF + WMT port, glue, loader/launcher, hardening | 36 |
| 0066-0105 | Wi-Fi (gen2 + adaptor) | 40 |
| 0106 | `solis_wifi.config` | 1 |
| 0107-0133 | audit fixes, in this order: 0107-0124 WMT/BTIF/SoC side (14 audit fixes + 4 follow-ups); 0125-0131 WLAN side (6 + 1 follow-up); 0132-0133 the two late WMT commits (§1.3 F7, F8) | 27 |

Notes:
- The groups come from `patches/README.md`, which is generated.
- `wlan/gen2/include/nic_cmd_event.h` contains one Windows-1252 byte. It is carried raw, so do not pass the patches through a re-encoding tool.

### 8.3 Warning inventory

Final build of `wifi` 2b280819b (`logs/final-warnings.txt`, from `logs/final-build.log`, exit status 0): **127 warnings, 0 errors, all 127 under `drivers/misc/mediatek`**, none outside. All are in unchanged vendor code (wmt-port-notes §(g), wlan-port-notes §(h)). The verification build gives the same 127 (`logs/verify-summary.txt`). The split is counted from the log with header warnings attributed to the compiling `.c`: 85 WMT/BTIF and 42 WLAN.

| Class | Count | Where |
| :-- | :-- | :-- |
| `-Wmissing-prototypes` | 74 | 66 WMT, 8 BTIF vendor functions |
| `-Waddress` | 16 | gen2 |
| `-Wcast-function-type` | 10 | gen2 callback casts. The `gl_rst.c` one is gone (I1, b35f68a12, 0127). |
| `-Wimplicit-fallthrough` | 9 | 8 gen2, 1 WMT |
| `-Wempty-body` | 5 | gen2. One `ahb_pdma.c` warning is gone, because its code was replaced (B3). |
| `-Wold-style-declaration` | 4 | `wmt_func.c` |
| `-Wenum-conversion` | 3 | 2 BTIF, 1 gen2 |
| `-Wenum-int-mismatch` | 2 | WMT |
| `-Wmisleading-indentation` | 2 | `hif_sdio.c`; `gl_bow.c:900`, a kept vendor bug where BoW TX stops its subqueue on every packet |
| `-Wframe-larger-than` | 1 | `wmt_core.c` `opfunc_idc_msg_handling`, 1400 B |
| `-Wunused-but-set-parameter` | 1 | `wlan_bow.c` |

Compared with the audited tree's 130, three warnings are gone:
- the `stp_sdio.c` `-Wattribute-warning` (`flush_scheduled_work`, M3, 080a9c0b2, 0115);
- the `gl_rst.c` cast;
- the `ahb_pdma.c` empty body.

None was added.

- **The one targeted flag** is `ccflags-y += -Wno-missing-prototypes -Wno-missing-declarations` in `connectivity/wlan/gen2/Makefile:74`, gen2 only ("wlan: warnings: targeted -Wno-missing-{prototypes,declarations} for gen2 (04836e3e9)"). There are about 100 non-static vendor functions without prototypes (102 and 98 instances). There is no other suppression: no `-w`, no `-Wno-error`, no `KBUILD_MODPOST_WARN`. modpost is clean.

### 8.4 Reproducibility

`tools/verify-from-pristine.sh` on `wifi` 2b280819b (`logs/verify-summary.txt`, 2026-11-24T21:24:06Z) gave:
- tarball sha256 `8183d475…45723` OK;
- the pristine tree from the tarball (`bc4caf7c…`) equals the `v7.3.6-pristine` tree;
- after the 16 base patches the tree is `9aeb7a54…` = `solis-base-r7^{tree}` (IDENTICAL);
- after all 117 patches of `patches/series` the tree is `7b589c84…` = `wifi^{tree}` (IDENTICAL);
- the from-scratch build has exit status 0, 0 errors and 127 warnings, with `.config` identical to `out/boot/config-7.3.6-solis-wifi`;
- **12/12 binaries byte-identical** to `out/`: zImage, the 3 DTBs, System.map, Module.symvers and the 6 modules;
- the ODM overlay check passes for all three DTBs;
- "RESULT: trees identical, build OK, all binaries byte-identical".

`tools/run-all.sh` wrote `out/MANIFEST.txt` from the same run. The run proves the reproducibility of the exported series, nothing about run-time behaviour (§0).

---

## 9. Security

### 9.1 Default user-space surface (default configuration)

| Object | Owner, mode, gate | Source |
| :-- | :-- | :-- |
| `btif.ko`, `wmt_drv.ko`, `mtk_wcn_mainline.ko` | **Nothing**: no char device, procfs, debugfs, netlink, genl family or line discipline. Only the standard driver-model sysfs entries. | wmt-port-notes §(h) |
| `/dev/wmtWifi` (static major 153) | `device_create` with no mode hook, so devtmpfs gives 0600 root. Writes of at most 11 bytes into a zeroed buffer. A writer waits for a pending chip reset interruptibly, at most 30 s, then gets -EBUSY (I1). | `adaptor/wmt_chrdev_wifi.c` (C) |
| `/proc/net/wlan/{dbgLevel,TxDoneCfg,autoPerfCfg,country,wlanThermo,setCAM,cfg}`, `/proc/net/wlan0/met_{ctrl,port}` | root 0600 | `gl_proc.c:1058-1327`, `gl_kal.c:4044-4045` (C) |
| `/proc/net/wlan/cmdDebug` | root 0400 | same |
| wext private ioctls on wlan0 and p2p0, all numbers | CAP_NET_ADMIN (`wext_priv_gate`, `mtk_p2p_wext_priv_gate`) | "wlan: gen2: require CAP_NET_ADMIN on every private ioctl and driver command (22f06e05c)" |
| `SIOCDEVPRIVATE+1` "DRIVER" commands | CAP_NET_ADMIN (`wlanDoSiocDevPrivate`, `p2pDoSiocDevPrivate`) | same |
| wext standard SET / nl80211 set, connect, scan, AP and key ops | core: CAP_NET_ADMIN / `GENL_UNS_ADMIN_PERM` | wlan-port-notes §(m) |
| Unprivileged | wext standard GETs (output bounded by the core's buffers), `SIOCGIWSTATS`, `/proc/net/wireless`, `SIOCGIWPRIV`, nl80211 get/dump | re-checked by the WLAN worker (wlan-port-notes §(m)) |
| nl80211 vendor commands and events, testmode, `/dev/ampc0`, AHB misc device | not registered, not compiled, or not created | — |
| Module parameters | `allow_missing_nvram` 0444; `WIFI_major` and `gWmtDetectMajor` perm 0 | C |

What each option adds when enabled:

| Option | Adds |
| :-- | :-- |
| `CONFIG_MTK_COMBO_LEGACY_UAPI` | `/dev/wmtdetect` (154), `/dev/stpwmt` (190), BGW netlink protocol 17, the STP_DBG genl family (coredump mode 2), `/proc/driver/wmt_aee` (0600), `/dev/btif` |
| `CONFIG_MTK_COMBO_DEBUG_PROC` | `/proc/driver/wmt_dbg`, `stp_sdio_{rx,tx}dbg`, `stp_sdio_own`, the BTIF `flag` attribute, all 0600 |
| `CONFIG_MTK_COMBO_WIFI_ENG_MODE` | MCR, EEPROM/efuse and NVRAM read/write; sw-ctrl; RF test mode; FW memory dump; TDLS unit tests; `/dev/ampc0` (MCR offsets bounded to the 0x5c mapping) |
| `CONFIG_MTK_COMBO_WIFI_ANDROID_VENDOR` | vendor nl80211 commands and events on the station wiphy only, CAP_NET_ADMIN, payloads validated |
| `CONFIG_NL80211_TESTMODE` | testmode, CAP_NET_ADMIN; `sw_cmd` needs ENG_MODE |

### 9.2 Vendor bugs fixed

| Group | Commits |
| :-- | :-- |
| WMT parsers and firmware-supplied lengths | "misc: mediatek: wmt: fix four obvious one-line bounds bugs (d25876448)"<br>"wmt: bound firmware-supplied lengths in the STP/WMT/IDC parsers (2c791a343)"<br>"wmt: stp_core: do not use firmware assert text as a format string (70cae6a24)"<br>"wmt: refuse FW debug-log enabling and the endless paged-trace dump (4467defef)"<br>c28cff69d (0110), fa49c37c4 (0117), dee4a6cdb (0116) |
| WMT/BTIF user surface | "wmt: do not build the N_MTKSTP line discipline for the BTIF-only MT6739 (cff096219)": before, any local user with a pty could feed the STP parser.<br>"wmt: stp_dbg: admin-only STP_DBG genetlink commands, track registration (ebf45b252)"<br>"wmt: harden the BGW netlink input and the wmt_aee proc reader (6459f83fc)"<br>"wmt: do not hand uninitialised memory to user space or the firmware (243920822)"<br>"misc: mediatek: gate the Android user-space interfaces behind MTK_COMBO_LEGACY_UAPI (4d3f0c17b)"<br>"misc: mediatek: debug command files only with MTK_COMBO_DEBUG_PROC, root only (ae70390f6)"<br>ae5dcf1ce (0114) |
| WMT/BTIF lifetime and errors | "btif: fix the state-mutex double unlock and the /dev/btif poll wait queue (dc1754665)"<br>"btif: do the setup in probe, propagate clock errors and deferral, undo it in remove (2d1a68b08)"<br>"wmt: dev: fix the WMT_init() error unwinding and the early consys deinit (d4ea0fc28)"<br>70acc0070 (0112), 141e04875 (0113), bfab63055 (0118), 94313d863 (0119), 080a9c0b2 (0115) |
| WMT op and reset lifecycle (follow-ups, §1.3) | "wmt: lib: never recycle a WMT op that mtk_wmtd can still touch (2796b80f9, 0121)"<br>"wmt: reset: bound the HW_RST wait by the real worst case, never queue overlapping resets (2af1db5ed, 0122)"<br>"wmt: reset: exactly one RESET_END per RESET_START, one reset at a time (3b5265fb5, 0123)"<br>"misc: mediatek: read-only CONSYS pre-flight report at probe, pre-flight-only mode (67795daf9, 0124)" |
| WLAN local | "wlan: gen2: bounds fixes for user-reachable buffers (inherited vendor bugs) (c2a33b13b)": 12 items, among them an unprivileged 64 KiB heap overflow in `IOCTL_GET_STRING`.<br>22f06e05c (above)<br>"wlan: add Kconfig options; engineering-mode operations behind MTK_COMBO_WIFI_ENG_MODE (2b3e17022)"<br>"wlan: gen2: procfs entries root:root, 0600/0400 (6f6c41781)"<br>"wlan: gen2: Android vendor commands/events behind MTK_COMBO_WIFI_ANDROID_VENDOR (cc57aa136)": also fixes the P2P-wiphy type confusion.<br>"wlan: gen2: remove crashing TDLS test commands; P2P_MODE and MIRACAST fail cleanly (1f151ab01)" |
| WLAN from the air or LAN | "wlan: gen2: bounds fixes for frames from the air (inherited vendor bugs) (c5227ee0d)": TSM overflow, reassoc IE wrap, DHCP over-read, neighbour report, ADDTS/DELTS, beacon report, BA TID, SSID length, the PMF category, **one spoofed unprotected frame resetting the whole chip**, CSA channel, BTM leak (wlan-port-notes §(m)).<br>"wlan: gen2: reconstruct qmDetectRxInvalidEAPOL() from the stock module (35f0b6745)" |
| WLAN lifetime | "wlan: gen2: HIF probe: honour the vcn33_wifi vote result, refuse an unpowered chip (eab9003bb)"<br>"wlan: adaptor: no /dev/wmtWifi without an enabled CONSYS node; init the lock first (4e3cc4ac4)"<br>a00c94ae0<br>"wlan: gen2: flush the reset works when the module is unloaded (6c5b48013)" |
| WLAN audit fixes and follow-up (0125-0131) | "wlan: ahb: PDMA - fail setup errors, never start on a bad address, prove the engine idle (be620732d, 0125)"<br>"wlan: teardown - quiesce entries, own the halt lock, check thread creation (9109f3bca, 0126)"<br>"wlan: reset - callback lifetime, adaptor reset state machine, powered after failure (b35f68a12, 0127)"<br>"wlan: firmware - validate the MTKW container before anything is sent (a4a1b6209, 0128)"<br>"wlan: qosmap - RCU replacement of the QoS map, validate the element against the frame (2055f342f, 0129)": this one is air-side, from the associated AP.<br>"wlan: regulatory - latch "out of sync" when a push fails, gate scan/connect/AP/TX (a2c2a7ffe, 0130)"<br>"wlan: firmware - bound the -EAGAIN retry of the Wi-Fi RAM code request (79fdb6883, 0131)" |

### 9.3 Still open, ranked by reachability

Sources: wlan-port-notes §(m), §(w), §(x); wmt-port-notes §(h). The WLAN rows show the state on `wifi`; the air-side items not fixed there stay open by decision (wlan-port-notes §(m), §(w)).

| Reach | Item | Effect | Status |
| :-- | :-- | :-- | :-- |
| Remote, unauthenticated (radio range) | `scan.c` `scanAddToBssDesc`: a spoofed beacon with the connected BSSID can recycle the connected BssDesc (stale `prTargetBssDesc`) | memory safety (I) | open |
| Remote, unauthenticated | `privacy.c` `secCheckClassError`: data from the AP being joined is accepted before association | spoofing, low | open |
| Remote, unauthenticated | Firmware-side FragAttacks classes (defragmentation and A-MSDU are in firmware: CVE-2020-24588/26146/26147/26145/26144) | depends on the closed firmware (RAM code built "Jun 4 2021", S) | not fixable here |
| Remote, associated | QoS map free vs xmit read (use-after-free race); QoS Map Set element read past the frame | memory safety | **fixed** (2055f342f, 0129, I3) |
| Remote, associated (P2P GO / BSS peer) | `tdls.c` `MTKTdlsStaAdd` allocates per new source address and never frees; `TdlsexRxFrameHandle` StaRec per setup source | memory / StaRec exhaustion (DoS) | open |
| Remote, associated / LAN | `qmInsertNoNeedWaitPkt`: one vmalloc per ARP/ICMP/DHCP/DNS frame in a BA session, no cap; a BA window > 255 wraps `ucNumIndPacket`; beacon-report entry per BSSID during an RM measurement | DoS | open |
| Firmware (semi-trusted) | PMKID event length wrap; header-length check only for DATA; NoA count not clamped; `ucStaRecIdx` unchecked in one path | memory safety if the firmware misbehaves | open |
| Local, unprivileged | none known in the default configuration (the GET paths were re-checked) | — | — |
| Local, CAP_NET_ADMIN or root | `wext_set_encode_ext` key over-read; `_priv_set_string` 4096 bytes without NUL; `CH_ENV_GET` slack overrun; `wmmDumpActiveTspecs` miscount; debug `kalMemCmp` over-reads; `_priv_set_ints` latent negative index; `cfgRead` `%s` of a firmware reply; `kalMet*` uninitialised int | low | open |
| Local, root (driver lifecycle) | (1) WMT op recycled while `mtk_wmtd` still owns it; (2) HW_RST wait 2 s against a long Wi-Fi function-off, overlapping resets; (3) callback read twice; (4) one RESET_END per RESET_START | memory safety on an op timeout; overlapping resets | **fixed**: (1) 2796b80f9 (0121), (2) 2af1db5ed (0122), (4) 3b5265fb5 (0123); (3) refuted, already covered by 141e04875, 0113; §1.3 F1-F4. Residuals: callers read integer result fields from an op already back in the free pool (vendor pattern), and the derived 90 s HW_RST bound. |
| Local, root | `/dev/wmtWifi` stranded across RESET_START..END, `powered` stuck at 1 after END_FAIL | hang / unusable device | **fixed** (b35f68a12, 0127, I1) |

### 9.4 Trust boundary: CONSYS firmware and the EMI MPU

- The ROM patches and `WIFI_RAM_CODE_6755` are closed MediaTek binaries.
- They run on the CONN MCU, which reaches DRAM through the INFRACFG remap window and DMA-capable bus access.
- On stock, the EMI MPU fenced the 2 MiB window: region 21 kept the AP off the first 512 KiB, and region 22 kept masters other than AP and CONN off the rest.
- **In this port the EMI MPU is not programmed**, so no hardware fence limits CONSYS beyond what the remap and the CONN bus fabric allow. Exactly what that is, is not known (U).
- The Wi-Fi data path uses an AP-side DMA engine (AP-DMA HIF channel) programmed by the driver. Since B3 it only ever reads or writes one module-lifetime bounce buffer, at a checked 32-bit address. If the engine cannot be proven idle, that buffer stays allocated and mapped (quarantine). The engine's reach is therefore fenced by software, not by hardware.

### 9.5 FragAttacks status

- **Reconstructed** `qmDetectRxInvalidEAPOL` (35f0b6745), the stock mitigation for CVE-2020-26139 in AP/GO mode. **Coordinator's decision**: it is kept exactly as in the stock binary and not extended. EAPOL frames that would be forwarded to other stations are dropped while the sender's TX key is not installed.
- It reproduces stock exactly:
  - it also drops `HOST_WITH_FORWARD`;
  - it does not cover ethertype 0x88C7;
  - keyed stations are still forwarded;
  - it has one deviation: a NULL STA record means no drop instead of a NULL dereference.
- STA mode is unaffected. There is no host-side port control (`secRxPortControlCheck` returns TRUE).
- Defragmentation and A-MSDU handling, and with them the plaintext-on-keyed-link class, are firmware-only (wlan-port-notes §(i), §(j), §(m)).

---

## 10. Risks and the first trial

### 10.1 Residual risks and accepted limitations, ranked by consequence

Each residual risk appears once, in one row. Rows marked *accepted* are deliberate decisions, not oversights, and each is a reason the auditor may object. Nothing has run on hardware (R20), so every symptom below is an expectation.

| # | Consequence | Risk or limitation | Earliest observable symptom | Check that retires it | Where |
| :-- | :-- | :-- | :-- | :-- | :-- |
| R1 | **Bus hang** | A CONN register access (chip ID, ACR, HIF) while the domain is not really on. Mitigated by the confirmation in §3.4 (both acks plus `GENPD_NOTIFY_OFF`), but what the acks mean and the **1 s ack bound are unverified** in both directions; stock waits without a bound. Too short a bound gives a false fault latch (R7); a dead domain is reported after 1 s instead of hanging. | Console stops between `CONSYS-HW-REG-CTRL(0x00000001),start` and the chip-ID line. A buddy hard-lockup report from another CPU. | TB2/TC1: SPM 0x180/0x184/0x32c and the chip-ID and finish lines match §3.1 on the first power-on | §3.4 |
| R2 | Bus hang or fault latch (*accepted*) | **The generic power-domain differences are left untouched** in `mtk-pm-domains`:<br>- D1: power-off clears PWR_ON_2ND before PWR_ON, stock the reverse;<br>- D2: the off poll ends when either ack clears;<br>- the 1 s timeouts abort instead of stock's WARN-and-continue on the bus-protect ack.<br>The shim compensates for D2 (both acks plus `GENPD_NOTIFY_OFF`), but not for D1. The off sequence is not bit-identical to stock; the effect on hardware is unknown (D1 judged low risk in soc-glue §1.4). | "CONN power-off NOT confirmed … fault latched" at `printf 0` | TC3/TC4 off/on cycles clean | §3.2, §3.4; soc-glue §1.4 |
| R3 | Bus hang | WLAN HIF or PDMA touched with CONN or the clock off. Mitigated by B3: the clock is checked before the engine, and stopped only when proven idle. B6: no entry runs during teardown. `HifAhbProbe` refuses unless STP is up. | freeze or oops at Wi-Fi start or stop; "PDMA … timeout", "channel still active" | TC1-TC4 clean, with no PDMA error lines | §1.1 B3, B6 |
| R4 | **Memory corruption** (*accepted* for the MPU) | CONSYS writes DRAM outside its window: a wrong remap, a firmware bug or compromise. **The EMI MPU is not programmed**: the closed firmware has unfenced bus-master access. Stock regions 21/22 are not reproduced, although the ATF SMC handlers were verified; this was deferred in phase 1 as a hardening item (02 §3). The AP is not blocked from the CONSYS-private 512 KiB. The MPU state at kernel entry cannot be read from mainline. | random oops after the first power-on | TA1 and the remap log (TB1); the reserved region intact. The MPU itself: only the stock `mpu_config` can show it (02 §12 #9). | §3.8, §9.4 |
| R5 | Memory corruption | PDMA DMA to a stale or invalid address. Designed out by B3: one bounce buffer at a checked 32-bit address, quarantined if the engine is not proven idle. The residual is a channel whose EN bit lies about idle (**EN is the only indicator**). A quarantined channel keeps Wi-Fi off until a re-init proves it idle, in the worst case until reboot. | oops or corruption under traffic; "engine not proven idle … deliberate leak" | TC2 traffic, then TC3/TC4 cycles, with no PDMA errors | §1.1 B3 |
| R6 | Hang (bounded per waiter) | A whole-chip reset during a slow Wi-Fi teardown. The HW_RST wait is 90 s, **derived (35 + 35 + 16 s), not measured**. 90 s bounds one waiter; an abandoned attempt keeps recovery latched until the worker finishes or drops it, so a stuck worker can postpone `RESET_END_FAIL` indefinitely, while resets never overlap. A slow but progressing reset completes. If attempts keep failing with errors, `RESET_END_FAIL` comes at the hard bound of about 18 min (10 × (2 + 90 + 18.5 s)). While a reset is pending, `/dev/wmtWifi` writers get -EBUSY after 30 s (including mutex wait). | "teardown: waited … for the halt lock"; "opId(…) … abandoned to mtk_wmtd"; "[whole chip reset] fail" | TC5 (optional), one reset with a clean RESET_END | §1.3 F2, F7; §1.5 item 1 |
| R7 | **Rails left on** (*accepted*) | An unconfirmed off latches a fault. CORE (vcn18, vcn33_bt plus op bits), the clock-buffer request and, with TCXO, VCN28 then stay on until a confirmed power-off or a reboot (by design). A false fault from a too-short bound (R1) has the same effect. **A faulted unbind deliberately leaks** the enabled regulator handles. | "CONN power-off NOT confirmed … fault latched, rails kept"; regulator_summary use counts > 0 after `printf 0`; "deliberately leaked" at `rmmod` | TC3/TC4 off/on cycles; record both ack values from the message. After a leak: reboot. | §3.4; wmt-port-notes §(m) |
| R8 | **Transmit out of regulation** (*accepted*) | **TX power is not tied to the regulatory EIRP limits.** The firmware uses the NVRAM table, the band-edge values and the vendor per-country table. The world domain and unlisted countries get no country limit. The 2.4 GHz band-edge certification is "KCC" for any 1-13 plan, which includes ETSI. Radiated power is the stock-tuned power, whatever `iw reg set` says. | not observable without RF equipment | `iw reg set` before associating; short trial on 2.4 GHz channels 1-11; no AP on DFS (refused by cfg80211) | §5 |
| R9 | Transmit out of regulation | The world domain leaves 12-13 and 5 GHz passive, but a firmware that ignores the passive plan would probe actively. The firmware's handling of the passive plan is I. | — | U, needs RF measurement | §6 |
| R10 | Transmit out of regulation (*accepted*) | Regulatory gate: existing links are **not torn down** when a push fails (coordinator's decision). Firmware background scans are not gated. "Applied" means handed to the HIF without a bus error. A stale plan may stay in effect for an existing link. | "NOT applied to the firmware" while a link is up | U | §6; §1.2 I4 |
| R11 | Memory or CPU exhaustion from peers (*accepted*) | **Air-side DoS items remain open**: TDLS per-source allocations and StaRecs; vmalloc per ARP/ICMP/DHCP/DNS frame in a BA session; BA window over 255; beacon-report entries; spoofed-beacon recycling of the connected BssDesc; data accepted before association. Inherited from stock, open by decision. | OOM or soft lockup with hostile peers in range or in the BSS | none in the first trial | §9.3 |
| R12 | Wrong result value (unlikely) (*accepted*) | WMT lifecycle residual after F1-F4: after a successful wait, callers read integer result fields from an op already back in the FIFO free pool (vendor pattern, 16 ops). | a wrong value only if the pool turned over in between (I: needs 15 allocations first) | — | §1.3 F1 |
| R13 | **Merely fail** | Missing `WMT_SOC.cfg` (module load fails), missing NVRAM (Wi-Fi not started), FW-version byte ≠ 0 (patch search "skipped"), SPM write-enable missing (-ETIMEDOUT), XO_WCN off (chip ID -ETIMEDOUT, I; a bus stall on the chip-ID read cannot be excluded, hence TA3 first), regulator or PMIC errors, BTIF DMA reset > 1 ms ("still busy after 1000 us"), an invalid RAM-code container ("invalid Wi-Fi RAM code"), PDMA setup errors ("Wi-Fi start refused"), a failed regulatory push (carrier off, operations -EPERM: "NOT applied to the firmware") | the named log line, and `printf 1` returns EIO (except the regulatory case: `wlan0` up, carrier off) | each fails cleanly with an error (C) | §10.2 |
| R14 | Merely fail | wext semantics on wlan0/p2p0 (new dispatch), cfg80211 BSS lookup at connect, P2P ROC holding the wiphy lock for 2 s | `iwconfig` oddities; WARN at connect | use nl80211 tools | wlan-port-notes §(s) |
| R15 | Merely fail | Hung-task warnings during `func_on` | "blocked for more than 10 seconds" | expected | §7.5 |
| R16 | Merely fail (*accepted*) | **No dt-schema validation.** `dtschema`/`dt-validate` is not installed (soc-glue §11). The consys, wifi and btif vendor compatibles have no YAML binding. dtc W=1 and the phandle checks are clean. | binding errors would only show at run time, as probe failures | TB1 (all probes succeed) | soc-glue §11 |
| R17 | Less diagnostics (*accepted*) | **The DEBUG_CR1/CR2 reads (MCU 0x408/0x40c) were dropped** instead of enlarging the 0x200-byte DT resource. | two debug values missing from coredump logs | — | §1.1 B5 |
| R18 | Unknown state at entry | Unknown until the first pre-flight report: the TOPRGU SWSYSRST bit 12, the rail states, the op-mode fields. | — | TA3, TA4 | §3.10 |
| R19 | Pre-flight caveat (*accepted*) | The pre-flight mode still lets the generic providers do their own probe-time writes (VCN33 selector, pwrap/MFD IRQ setup, GIC trigger types), and PMIC reads are wrapper command transactions. "Writes nothing" means nothing from this stack, not nothing at all. | — | — | §10.2 TA3 |
| R20 | Evidence | Function bodies were never compared with the stock binaries (symbols and strings only), and **nothing has run on hardware**. Every run-time statement is I. | — | the first trial (§10.2) | §2.4 |

### 10.2 First-trial plan

**Prerequisite**: the build identified in §0 (`wifi` `da546ab21`; compare the files on the device with the sha256 table there).
- Use branch `wifi` built into `out/build-arm` and collected to `out/boot` and `out/modules`, and `out/firmware` from `tools/stage-firmware.sh`.
- Check the files on the device against `out/SHA256SUMS` and `out/firmware/SHA256SUMS`.
- Boot `zImage` with `mt6739-skyroam-solis-lite-wifi.dtb`.
- Have in the initramfs: modules, firmware, `iw`, `wpa_supplicant` and `wireless-regdb`.
- Capture the full serial console at 921 600 baud for the whole session.
- `touch /run/stay-up` early.
- `mount -t debugfs none /sys/kernel/debug` if it is not mounted.

This plan follows soc-glue §10, wmt-port-notes §(p) and bringup-sequence §0-§5 (its §0a is step TA3 here). Steps are labelled TA/TB/TC so they cannot be confused with the audit IDs of §1.

**TA. Wifi DTB, read only** (soc-glue §10 A):

| Step | Check | Abort if |
| :-- | :-- | :-- |
| TA1 | No vendor module loaded. dmesg `OF: reserved mem: 0x77800000..0x779fffff … consys@77800000`; `/proc/iomem` has the hole; record which LK mblocks exist. | "failed to reserve memory for node 'consys@77800000'" or "OVERLAP DETECTED" |
| TA2 | No "power-domain@0: A default off power domain has been ON"; `pm_genpd_summary` shows `conn` off. | the message appears: do the pre-flight load (TA3), but no normal load |
| TA3 | **Pre-flight load: the first on-device step that loads anything, before any CONN access.** Commands and the report are below. | the stop conditions below |
| TA4 | `regulator_summary`; any "Bringing … into 3300000-3300000uV" (a possible boot-time VCN33 selector write by the regulator core during registration) | none: record it, it is the post-probe rail state (regulator core can move the shared VCN33 selector to 3.3 V during registration, and PMIC reads go over PWRAP) |
| TA5 | pinctrl debugfs (`/sys/kernel/debug/pinctrl/*/pins`, since `pinmux-pins` reports ownership only): GPIO142-153, 56, 57, 136 in mode 1 | not mode 1 |

**TA3 commands** (67795daf9, 0124; `WMT_SOC.cfg` must already be in place, because `wmt_drv` reads it at module init before the consys probe):

```sh
modprobe mtk_wcn_mainline preflight_only=1
cat /sys/module/mtk_wcn_mainline/parameters/preflight_only   # Y
modprobe wmt_drv          # pulls in btif (stays unbound) and runs the consys probe, which prints the report
dmesg | grep -e '\[CONSYS preflight\]' -e 'pre-flight'
rmmod wmt_drv btif mtk_wcn_mainline
```

Only then do the normal load (TB), without the parameter. The kernel command line cannot carry the parameter: `CONFIG_CMDLINE_FORCE=y` (§1.5 item 2).

**The report.** Formats are copied from `mtk_wcn_mainline_consys_preflight()` (`drivers/misc/mediatek/mtk_wcn_mainline.c`). Each line is a `dev_info` on the consys device:

```
[CONSYS preflight] ---- begin (read only, before the first CONSYS write); pre-flight mode: nothing will be written ----
[CONSYS preflight] PMIC 0x788 DCXO_CW00 = 0x%04x: XO_EXTBUF2_MODE as [4:3] = %u, as [5:3] = %u; bit 5 (XO_EXTBUF2_EN_M) = %u
[CONSYS preflight] PMIC 0x44a = 0x%04x: RG_SRCLKEN_IN3_EN (bit 0) = %u
[CONSYS preflight] SPM 0x000 POWERON_CONFIG_EN = 0x%08x: bit 0 = %u
[CONSYS preflight] SPM 0x180 = 0x%08x, 0x184 = 0x%08x: CONN ack bit 1 = %u / %u
[CONSYS preflight] SPM 0x32c CONN_PWR_CON = 0x%08x: bits[4:0] = 0x%02x (RST_B %u, ISO %u, PWR_ON %u, PWR_ON_2ND %u, CLK_DIS %u), bits[15:8] = 0x%02x
[CONSYS preflight] TOPRGU 0x18 SWSYSRST = 0x%08x: bit 12 (CONN MCU reset) = %u
[CONSYS preflight] INFRACFG_AO 0x380 EMI remap = 0x%08x
[CONSYS preflight] INFRACFG_AO 0x228 TOPAXI_PROTECTSTA1 = 0x%08x: CONN bits 13/14 = %u/%u
[CONSYS preflight] PMIC 0x%04x = 0x%04x: %s (bit %u) = %u        (six op-mode fields: 0x1a58, 0x1a5a, 0x1b1e, 0x1b24, 0x1b8a, 0x1b90)
[CONSYS preflight] regulator %s: enabled %d, %d uV               (vcn18, vcn28, vcn33_bt, vcn33_wifi)
[CONSYS preflight] ---- end ----
```

A failed read prints `…: read failed (%d)` instead.

**Stop conditions** (the `MISMATCH` lines are `dev_warn`s; updated in Patch `0162` after Live Step 1 silicon verification):

| `[CONSYS preflight] MISMATCH:` line starts with | Meaning | Action |
| :-- | :-- | :-- |
| `XO_WCN expected on from the preloader, XO_EXTBUF2_MODE [4:3] = 3 …` | CONSYS may have no 26 MHz clock | **stop**: no normal load. Record 0x788; compare with the stock system (02 §12 item 8). |
| `SPM POWERON_CONFIG_EN bit 0 expected set by the boot firmware …` | SPM power-control writes may be ignored | **stop**. The power-on would only fail with -ETIMEDOUT, but the boot-chain assumption is broken. |
| `CONN acks expected clear before the first power-on …` | CONN left powered; the glue has latched a fault | **stop** on a first trial and record SPM 0x32c/0x180/0x184. The stack would first retry a confirmed power-off. |
| `EMI remap expected 0 or 0x… for this memory-region …` | INFRACFG_AO+0x380 was programmed by someone else | **stop**. A normal load would refuse the remap and fail the probe anyway (I5). |
| `CONN_PWR_CON bits[4:0] expected 0x12 …` or `CONN bus protect (0x228 bits 13/14) …` (cold-boot `0/0` or `1/1` accepted before first power-on; `1/1` strictly required after any power-on/off attempt) or any required read failed | not the confirmed safe-OFF state. The probe latches `conn_fault`, so a normal load refuses before EMI remap/clear (`-EIO`). | **stop**: no normal load. Record SPM 0x180/0x184/0x32c and INFRACFG 0x228. |

`PMIC 0x44a` (`RG_SRCLKEN_IN3_EN`: `0` at cold boot while CONN is off, driven to `1` by PMIC-WRAP DCXO auto-control when CONN powers on), TOPRGU bit 12, the six op-mode fields and the rails are logged informational.

**Other lines expected in pre-flight mode:**
- `[CONNADP] memory-region … CONN domain attached (off)`, `in-kernel loader: chip 0x6739, WMT initialised`, `in-kernel launcher: STP mode 0x23 set`, `WMT-CORE: WMT HIF info added`;
- `pre-flight mode (mtk_wcn_mainline.preflight_only=1): consys probe stops after the report, nothing written; Wi-Fi cannot be switched on`;
- `pre-flight mode (mtk_wcn_mainline.preflight_only=1): BTIF not set up`;
- `in-kernel launcher: pre-flight mode, FW log mode word untouched` (F8, 2b280819b, 0133). It replaced the two error lines `EMI base address is NULL` / `get vir address fail` of earlier builds. Some expected lines are printed at error level by vendor convention, for example `WMT-CORE: WMT HIF info added`.

**Where the report runs.** In `mtk_wmt_probe()` (`platform/mtk_wcn_consys_hw.c`), after every provider is acquired and before the probe's first write (the EMI remap and the EMI clear). Before it, the probe does only lookups and mappings:
- the glue probe: memory-region contract, reset control, infracfg syscon, PMIC regmap, SPM mapping, conn-power device, genpd attach without power-on, plus one read of the acks;
- `devm_ioremap` of reg[0..3];
- `devm_regulator_get` ×4.

It also runs in normal mode. **It writes nothing:** only `regmap_read`, `readl`, `regulator_is_enabled` and `regulator_get_voltage` (C).

**What `preflight_only=1` blocks** (C):
- the consys probe returns 0 right after the report: no EMI remap, no EMI ioremap or clear, no pinctrl, no reset-control store;
- the BTIF probe returns -ENODEV before `clk_get`/`clk_prepare`, register mapping and IRQ mapping;
- every write entry point of the glue returns -EPERM: CONN power-on and power-off, CONN MCU reset, EMI remap write, PMIC op-mode write, INFRACFG write;
- rail votes refuse to switch on, so `mtk_wcn_consys_hw_wifi_paldo_ctrl(1)` returns -EPERM;
- `reg_ctrl(1)` is refused and `reg_ctrl(0)` is a no-op;
- `mtk_wcn_wmt_func_on()` fails ("pre-flight mode is active (mtk_wcn_mainline.preflight_only=1): function on (type N) refused") and `func_off()` returns success;
- consys and glue remove do no power operation.

Every other shim export that could write is inert or refused anyway: raw PMIC access, clock buffer, EMI MPU, the MMC hook.

**Writes that still happen in pre-flight mode.** None from this stack. The generic providers, independent of these modules, do their own boot-time work (checked; it agrees with the corrected wmt-port-notes §(s)):
- the MT6357 regulator core may set the shared VCN33 selector to 3.3 V at registration (§3.6);
- the pwrap and the MT6357 MFD/IRQ set up at boot, as in Stage 2 (L);
- the GIC trigger type is programmed for interrupts other drivers map.

What does not write:
- `mtk-pm-domains` only reads 0x180/0x184 at probe; genpd's unused-domain pass does nothing to an off CONN;
- the unused-clock disable and the regulator late cleanup are disabled by `clk_ignore_unused` / `regulator_ignore_unused`;
- no pinctrl state is applied: neither the consys nor the btif node has `pinctrl-names`.

Every PMIC read is itself a wrapper command transaction (a write to `PWRAP_WACS2_CMD`), the same as any PMIC read (§1.5 item 6).

**Not used: a user-space PMIC read.** A `grep` over `/sys/kernel/debug/regmap/1000d000.pwrap/registers` makes regmap read every readable PMIC register through the wrapper, and that this is free of side effects is not established (§11 row 1). The report reads only the registers above, each of which the stock kernel or a mainline driver reads in normal operation (comment above the function). For POWERON_CONFIG_EN the only evidence is a stock string.

**TB. `modprobe wlan_drv_gen2`, Wi-Fi off:**

| Step | Expect | Abort if |
| :-- | :-- | :-- |
| TB1 | `[CONNADP] memory-region … base 0x77800000 size 0x200000; CONN domain attached (off)`; `EMI remap INFRACFG_AO+0x380: old 0x00000000, vendor value 0x000023bc` (or old `0x000023bc`); `in-kernel loader: chip 0x6739, WMT initialised`; `in-kernel launcher: STP mode 0x23 set`; `/dev/wmtWifi` exists (0600 root); two wiphys | the probe fails ("old value … has bits outside"; report both values); "EMI remap read back"; -EPROBE_DEFER loop; "reports power before the first power-on" |
| TB2 | `pm_genpd_summary`: `conn` off, `genpd:0:18070000.consys:conn-power` attached and suspended; SPM 0x180/0x184 bit 1 still 0 | CONN on |

**TC. Power and station:**

| Step | Action | Expect | Abort if |
| :-- | :-- | :-- | :-- |
| TC1 | `iw reg set XX`, then `printf 1 > /dev/wmtWifi` | rails in stock order (vcn18 1, vcn33_bt 1, vcn28 0 after sw_init, vcn33_wifi 1 after probe); no CONN error line, then `retry(N)consys chipId(0x00000699)` (one `Read CONSYS chipId(0x00000000)` before it is normal) and `CONSYS-HW-REG-CTRL(0x00000001),finish`; `patch search: chip 0x6739, fw version 0x…`, then "…_1_1_hdr.bin: seq 1/2, address 0x000af0" and "…_1_0_hdr.bin: seq 2/2, address 0x000600"; `NVRAM record … 1024 bytes`; `FW mediatek/mt6739/WIFI_RAM_CODE_6755: request done`; MAC source line; `mtk_reg_notifier … XX`; "WMT turn on WIFI success!" | "CONN power-on NOT confirmed" or "CONN power-on failed"; "fault latched"; "Maybe has a consys power on issue" (its dump includes TOPRGU SWSYSRST; go back to TA3/TA4); BTIF "still busy"; any oops (it reboots by itself) |
| TC2 | `iw dev wlan0 scan`, then `wpa_supplicant -Dnl80211`, then DHCP | association, `iw dev wlan0 link` | WARN at connect; repeated chip resets |
| TC3 | `printf 0 > /dev/wmtWifi` | "WMT turn off WIFI OK!", `conn` off, regulators back to 0, no "NOT confirmed" | fault latched (record both ack values) |
| TC4 | repeat TC1/TC3 a few times; then `modprobe -r` the chain and load it again | the child device is recreated; no "unbalanced", "enabled at put", hung `kthread_stop` or "Flushing system-wide workqueues" | any of these |
| TC5 | optional, last: AP mode `printf A`, then `hostapd` on 2.4 GHz channel 1-11; whole-chip reset | bringup §3, §5 | — |

**Capture after each phase:** dmesg, `pm_genpd_summary`, `regulator_summary`, `/proc/interrupts` (SPI 233/234/108/109/112), `/proc/iomem`. After an unexpected reboot, `console-ramoops-0` on the next mainline boot.

---

## 11. Where the notes and the code (or each other) disagreed

Where the code and a note disagree, the code wins. Rows marked **Settled** were corrected in the worker notes or in the code after the first draft of this document; the others stand as corrections of a note that was not changed.

| # | Statement | Resolution |
| :-- | :-- | :-- |
| 1 | bringup-sequence §0a reads PMIC 0x788/0x44a by `grep` over the whole `/sys/kernel/debug/regmap/1000d000.pwrap/registers` dump, "read-only in effect [inferred]". soc-glue §10 A4: read single registers, because a whole-map read "is not obviously free of side effects". | Code cannot settle this: it is a hardware property of PMIC reads, and both positions are I. **Settled**: the check is now done in the kernel. The consys probe's pre-flight report reads only the needed registers, before its first write (67795daf9, 0124). Bringup §0a was rewritten by this author to use it, with the real log lines, and says why a whole-map read must not be used. Plan step TA3 follows it. |
| 2 | wlan-port-notes §(w) `printf 0`: an unconfirmed CONN power-off "is logged … and returned, the state is set to off anyway" | Written against the audited tree. On `wifi`, `opfunc_pwr_off` keeps POWER_ON and sets `g_pwr_off_unconfirmed`, and the rails are kept (`wmt_core.c:1188`; wmt-port-notes §(l)). **Settled**: the WLAN worker removed the statement from the refreshed §(w). |
| 3 | soc-glue §5a step 2: confirm the off by the notifier **or** the SPM bits | The shim requires `GENPD_NOTIFY_OFF` **and** both acks clear, and also confirms the power-on (§3.4). |
| 4 | soc-glue §5 notes and 02 §4.4: EMI remap with `regmap_update_bits(…, 0x3fff, …)` | Not used: no vendor snapshot has a field mask. The code writes the exact vendor value only if the old value has no bits outside it (wmt-port-notes §(k)). |
| 5 | 02 §0: the CONN domain is "bit-for-bit the MT8183 entry" | Register values only. MT6739 uses `BUS_PROT_WR_IGN` and `KEEP_DEFAULT_OFF` (soc-glue §1.1). |
| 6 | 02 §4.4: the MT8183 CONN sequence "is identical" apart from the bus-protect clear ack | Not identical: D1 (PWR_ON_2ND cleared first) and D2 (the poll ends on either bit). They are accepted, and the shim compensates for D2 (soc-glue §1.4). |
| 7 | 02 §12 item 8: PMIC 0x788 "bits [5:3]" for XO_EXTBUF2_MODE; 02 §4.3: the mode written via 0x78a "[4:3]" | `pmic_fields_clkbuf.txt`: mode at shift 3 (two bits, per the neighbouring fields; the mask is not given) and EN_M at bit 5. Read [4:3] and expect 3; record bit 5 separately (§10.2 TA3). |
| 8 | 01 §G.5 proposed `mediatek/mt6739/wifi_nvram.bin`; wlan-port-notes §(e) part 1 used `WIFI` | Implemented name: `mediatek/mt6739/nvram/WIFI` (`platform.c:336`). |
| 9 | 02 §4.4: the reset define `MT6739_TOPRGU_CONN_SW_RST` | Implemented as `MT6739_TOPRGU_CONN_MCU_SW_RST` = 12. |
| 10 | wlan-port-notes §(b)/§(c): "36-bit `dma_set_mask()`" | Fixed by B3 (be620732d, 0125): `DMA_MASK_BITS 32` (`ahb_pdma.c:94`). A bounce buffer that does not fit 32 bits is refused, not truncated. |
| 11 | The phase-2 notes cite pre-rebase SHAs | This document cites `wifi` SHAs only. Look up any subject with `git log --format='%h %s' solis-base-r7..wifi`. The fix-branch → `wifi` map is `patches/AUDIT-FIX-MAP.txt`. The older maps are soc-glue §13.2 and wlan-port-notes §(t). |
| 12 | bringup-sequence §2 lists `patch search: 2 of 2 patches found in mediatek/mt6739/` as an expected success line | `wmt_dev.c:631` prints "N of M patches found" only on failure (`found != num`, -ENOENT). Success shows the per-file "seq 1/2" and "seq 2/2" lines (`wmt_dev.c:619`). **Settled**: corrected in bringup §2 by this author. Also, `mtk_wcn_mainline_conn_pwr_on()` logs only failures: a good power-on shows as `retry(N)consys chipId(0x00000699)` and `CONSYS-HW-REG-CTRL(0x00000001),finish`. |
| 13 | wmt-port-notes §(s): `preflight_only=1` can go on the kernel command line; the modules may autoload by modalias; mtk-pm-domains writes CONN at probe if it is already on; the unused-clock disable runs. | None of these held on this build: `CMDLINE_FORCE`; no `of:` aliases; the `KEEP_DEFAULT_OFF` branch only reads; `clk_ignore_unused`. **Settled**: the WMT worker corrected §(s) on all four points and on the step name (§1.5 items 2-4, 7). |
| 14 | `include/wmt_exp.h` contract point 5 and wmt-port-notes §(l): RESET_END_FAIL "at the latest about 90 s" after RESET_START | That holds only for an abandoned attempt; the hard bound is about 18 min. **Settled**: corrected in the code comments (45d9be49e, 0132) and in §(l). |

---

## 12. Map of `wifi7/` and pointers

| Path | What |
| :-- | :-- |
| `WIFI_PORT_NOTES.md` | this document |
| `env.sh`, `build.sh` | build environment and the full build (§8.1) |
| `config/wifi-{base,soc,mtk,wlan}.fragment` | the four fragments that `solis_wifi.config` reproduces |
| `base-patches/` | the 16 Rev 7 base patches from 385747c, `SNAPSHOT.txt`, `SHA256SUMS` |
| `base-patches-r4/` | the earlier Rev 4 snapshot (0001-0010), historical |
| `patches/` | generated: the series 0017-…, `series`, `SHA256SUMS`, `README.md` (§8.2) |
| `src/linux-7.3.6` | main repository, branch `wifi`, tags `v7.3.6-pristine`, `solis-base-r7` |
| `src/wt-soc` | worktree of `wifi-r7`: the 90 rebased commits before the fixes (historical; its commits are 0017-0106 of `wifi`) |
| `src/wt-wmt` | worktree of `fix-wmt` (source tip 37f626e50 of 0107-0124 and 0132-0133) |
| `src/wt-wlan` | worktree of `fix-wlan` (source tip 51e16c387 of 0125-0131) |
| `out/boot`, `out/modules`, `out/RELEASE.txt`, `out/SHA256SUMS`, `out/MANIFEST.txt` | final artefacts (§0) |
| `out/firmware` | staged firmware (private, not redistributable) |
| `out/build-{arm,soc,wmt,wlan}` | build directories (final; per-worker) |
| `logs/` | build logs (`final-*`, `verify-*`, `r7-build`, `fix-wmt-build*`, `combined-build*`, `wlan-*`, `wmt-*`, `soc-build*`, `import.log`) |
| `phase1/01-stock-stack.md` | stock software stack, loader/launcher, firmware, NVRAM, MAC (S) |
| `phase1/02-soc-dependencies.md` | register-level CONSYS sequences, regulators, clocks, IRQs, EMI, MPU, re-verify list (S) |
| `phase1/03-reference-sources.md` | provenance and the measured match of the GPL sources |
| `phase1/{stock,analysis-soc,analysis-stack,dt}` | stock artefacts, disassembly, decoded tables, DT extracts |
| `phase2/soc-glue-notes.md` | pm-domain, reset, DT contract, CONN consumer recipe, overlay, Rev 7 rebase (§13) |
| `phase2/wmt-port-notes.md` | BTIF/WMT port, shim, loader/launcher, sequences, Codex fixes and follow-ups §(q), contracts §(r), pre-flight report §(s) |
| `phase2/wlan-port-notes.md` | gen2 and adaptor port, hardening, NVRAM/MAC, regulatory, end-to-end paths. Part 4 §(x): Codex fixes, TX-power provenance, WMT contract dependencies |
| `phase2/bringup-sequence.md` | command sequence for STA/AP. Its §0a, the clock-buffer pre-check, points to the pre-flight report (see §11 rows 1 and 12) |
| `ref/` | reference clones (Motorola vendor repos, frank-w BPI-R2, BPI tools) and the measurement tools |
| `tools/` build helpers | `collect-outputs.sh`, `export-patches.sh`, `verify-from-pristine.sh`, `run-all.sh`, `integrate-fixes.sh`, `check-odm-overlay.sh` (§8.1) |
| `tools/` firmware helpers | `stage-firmware.sh`, `extract-wifi-nvram.py`, `README-firmware.md` (§4) |
| `tmp/` | worker scratch: DT comparisons in `tmp/soc/`, warning tools, verification tree, `tmp/wlan/fwcheck.py` with `fwcheck.out` (host replica of the firmware container check) |
| `review/` | empty |

| Topic | Detailed notes |
| :-- | :-- |
| Stock helpers and what replaced them | 01 §B; wmt-port-notes §(e) |
| Stock power sequence (registers) | 02 §4.2 |
| genpd mapping, D1-D8 | soc-glue §1.2-§1.4 |
| Sequences as the code performs them, failure table | wmt-port-notes §(l) |
| CONN consumer recipe | soc-glue §5a |
| DT contract, reserved memory | soc-glue §4, §5; 02 §2 |
| EMI MPU | 02 §3 |
| Regulator votes, deferral | wmt-port-notes §(m) |
| Firmware loading | 01 §C; wmt-port-notes §(d); wlan-port-notes §(o); `tools/README-firmware.md` |
| NVRAM, MAC | 01 §E, §G.5; wlan-port-notes §(o) |
| Regulatory | wlan-port-notes §(p), §(q) |
| User-space surface, hardening | wmt-port-notes §(h); wlan-port-notes §(m), §(n) |
| Air-side audit | wlan-port-notes §(m) |
| Codex fixes, WLAN side; TX-power provenance | wlan-port-notes §(x) |
| Module dependencies, combined build | wlan-port-notes §(v) |
| Rev 7 rebase and re-validation | soc-glue §13 |
| First-boot checklists | soc-glue §10; wmt-port-notes §(p), §(s); bringup-sequence §0a-§5 |
| Exported contracts between WMT and WLAN | wmt-port-notes §(r) |
