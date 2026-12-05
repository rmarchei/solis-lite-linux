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
| Original handover patches | `patches/0017` … `patches/0171`: 155 patches (series, `README.md`, `AUDIT-FIX-MAP.txt`). Groups: import 0017-0024 (8), SoC glue 0025-0029 (5), BTIF + WMT 0030-0065 (36), Wi-Fi 0066-0105 (40), config 0106 (1), audit & hardware fixes 0107-0171 (65). |
| Current patch series | 180 patches (0017-0196). The unified kernel applies 74 base patches and 168 Wi-Fi/BT patches. |
| Handover sha256 of `patches/SHA256SUMS` | `e8539893a664c679871f096a2901e13b05e20f35d11d4abeed6bb8bdaef99cba` |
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
  - Read-only `[CONSYS preflight]` passed with **0 `MISMATCH` lines** and **0 fault latches**; `consys@77800000` reserved cleanly with `/proc/iomem` hole; `mmcblk0/force_ro = 1`; `conn off-0`; all 4 VCN rails off at exact voltages; all 15 CONSYS/WB pins (GPIO56, 57, 136, 142-153) confirmed mode 1 via `/sys/kernel/debug/pinctrl/*/pins`.
  - Clean `rmmod wmt_drv btif mtk_wcn_mainline` completed with `rc=0` in 1.7 ms; device rebooted cleanly back to Stock Android 8.1.
- **Live Step 2 PASSED on physical MT6739 + MT6625LN silicon (`b830251e4`, Codex explicit `GO` on `e05a4dcb…`, `logs_trial_step2/`):**
  - **58/58 hard checks passed (`exit 0`, `0` kernel warnings, `Not tainted`, `0` regulatory warnings, `0` forbidden/trouble strings).**
  - **Pre-check & normal load:** `consys@77800000` reserved with `/proc/iomem` hole, `mmcblk0/force_ro = 1`, `conn off`, normal `modprobe` chain (`mtk_wcn_mainline -> wmt_drv -> wmt_chrdev_wifi -> wlan_drv_gen2`), `EMI remap INFRACFG_AO+0x380: old 0x00000000, vendor value 0x000023bc`, `iw reg set DE` accepted with zero subband-truncation warnings.
  - **Cycle 1 ON & dual-band live scan:** `CONSYS-HW-PWR-ON finish(0)`, `retry(8)consys chipId(0x00000699)`, `SOC_CONSYS.E2 (0x8b00/0x8a00)`, both ROM patches downloaded (`ROMv2_lm_patch_1_1_hdr.bin` `1/2` + `1_0` `2/2`, `frag(320, 724) ok` + `frag(180, 891) ok`), `WIFI_RAM_CODE_6755`, 1024-byte NVRAM (`NVRAM 5G Enable(1)`), `ProductID: 0x6571 FwVer: 0xb01.8d`, `wlan0` registered, `WMT turn on WIFI success!`, `conn` active, `vcn18`/`vcn33_bt`/`vcn33_wifi` `use=1` (`vcn28` released). Live `iw dev wlan0 scan` found **14 APs** (**10 on 2.4 GHz**, **4 on 5 GHz**: 2437, 2442, 2457, 2462, 2472, 5180, 5220 MHz; raw scan kept strictly in gitignored `logs_trial_step2/`).
  - **Cycle 1 OFF -> Cycle 2 ON/OFF -> unload:** Clean `CONSYS-HW-PWR-OFF finish(0)`, `WMT turn off WIFI OK!`, `wlan0` gone, `conn off`, all `vcn*` rails `use=0`. Cycle 2 cleanly powered CONSYS back on (`chipId 0x00000699`, both ROM patches re-downloaded from WMT's cached patch list `frag(320, 724) ok` + `frag(180, 891) ok`, `WIFI_RAM_CODE_6755` + NVRAM reloaded, `wlan0` up), then powered cleanly back off (`conn off`, `vcn* use=0`). Clean `modprobe -r` unloaded all 5 modules (`lsmod` empty, `Not tainted`, `0` warnings; `vsnprintf` and `vfree` bugs fixed in Patch `0168` verified gone). Patch `0169` I2C parity ran 67 clean I2C1 transfers on `leds-et6034a` (`CLOCK_DIV = 0x0404`, `CONTROL = 0x032c`, `dma->main`) with 0 errors. Device rebooted cleanly back to Stock Android (`para = 75d35621…`).
  - **Early-boot freeze stability update (Patch `0169` - 12/12 consecutive freeze-free boots):**
    - Following Step 2 on `b830251e4`, two 5-boot automated recovery stability batches (10 additional boots, 35 s live hold each, 167 I2C1 transfers/boot, gitignored `logs_trial_stability/`) plus Step 2 and the Rev 14 Debian+Wi-Fi live boot all booted cleanly with **0 freezes (12/12 consecutive clean boots since Patch `0169`**, vs ~31-37% pre-`0169` freeze rate).
    - Patch `0170` live boot telemetry confirmed `armpll_ll con0=0xb00001e1 con1=0x811244ec (~949999 kHz) mcucfg_mux=0x100 ckdiv1=0x0` and `mtk-wdt inherited: mode 0x5d length 0x5000 status 0x0 req_mode 0x3a0033 req_irq_en 0x3a0030`.
  - **Patch `0172`-`0173` & Unified `kernel7` Rev 14-15 Debian 13.8 + Wi-Fi (STA + AP) LIVE PASS:**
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
- **EMI MPU fence of the CONSYS MCU (patches 0184-0195): built and checked statically, not yet run on hardware, off by default.** The default `emi_mpu=0` programs nothing and issues no SMC on its own. Opted in through `/etc/modprobe.d`, `emi_mpu=1` programs the stock regions 21 and 22 through ATF (22 without the ATF lock), and `emi_mpu=2` also region 23 over all DRAM with only D2 (CONSYS, inferred) forbidden, provided LK's `orig_dram_info` confirms the DRAM end; in these two modes a region that cannot be set and read back fails the Wi-Fi/CONSYS start (fail closed). The CONSYS window is reserved in the stage 1, stage 2 and Wi-Fi trees alike. Design, lifecycle per mode and evidence levels: §3.8. Risks: §10.1 R4, R21-R23. Hardware verification plan (not executed): §10.3. Settled and open decisions: §10.4. Which report lines stop the radios: §3.8 "Report and start-script contract".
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
11. EMI MPU (patches 0184-0195): the default `emi_mpu=0` needs no setting and programs nothing; §10.3 opts into 1, then 2.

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
| B5 | WMT fault reporting can fault the AP:<br>- firmware-supplied EMI addresses unchecked (`mtk_wcn_consys_hw.c`, `stp_dbg_soc.c` paged dump and paged trace);<br>- MCU debug reads at 0x408/0x40c through a 0x200-byte DT resource. | **Fixed** | "wmt: validate firmware-supplied EMI ranges; no CONN debug reads outside the mapping or the domain (c28cff69d, 0110)" | **EMI ranges**: one overflow-safe helper, `mtk_wcn_consys_emi_range_get(offset, len)` (`mtk_wcn_consys_hw.c:989`). It returns NULL, logged once, unless the whole range is inside the 0x55c00-byte window. Every user was re-found with `git grep`: `wmt_lib_get_fwinfor_from_emi` (`wmt_lib.c:2268-2302`), paged dump and paged trace (`stp_dbg_soc.c:251`, `:409`), and the control words and dynamic dump.<br>**Debug reads**: DEBUG_CR1/CR2 are skipped when outside `mcu_size` (`stp_dbg_soc.c:535`). CONN registers are read only when `mtk_wcn_mainline_conn_confirmed_on()` (`stp_dbg_soc.c:510`, `mtk_wcn_consys_hw.c:1071`). | Outside the window the firmware is limited only by the EMI MPU. With patches 0184-0195 the opt-in `emi_mpu=2` forbids D2 (CONSYS, inferred) on all DRAM outside the window, as stock did; this is stock parity, not verified on hardware, and with the default `emi_mpu=0` or with `1` the firmware can still write anywhere it can master (§3.8, §9.4, §10.1 R4). DEBUG_CR1/2 no longer appear in coredump logs. The DT resource stays at 0x200 (the stock DT). |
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
| F3 | A registered callback read twice (check, then call) | **Refuted**: already covered by 141e04875 (0113). The cleanup is in 3b5265fb5 (0123). | "wmt: reset: exactly one RESET_END per RESET_START, one reset at a time (3b5265fb5, 0123)" | `wmt_cdev_rstmsg_snd` reads `fDrvRst[i]` once into a local, with `wmt_msgcb_rwsem` held for reading. reg/unreg take it for writing (`wmt_lib.c:1764-1800`, `:2115-2150`). | - |
| F4 | Every RESET_START must be followed by exactly one RESET_END or END_FAIL. Before: overlapping resets, END to callbacks registered mid-reset, START before the previous END. | **Fixed** | 3b5265fb5 (0123) (above) | **Checked: matches.**<br>- `wmt_rst_lock` (trylock; a second trigger gets ONGOING) spans START..END.<br>- A per-type bit `wmt_rst_started` is set when START is delivered. END/END_FAIL goes only to types whose bit is set (test-and-clear).<br>- reg and unreg clear the bit under the write lock.<br>- Every path out of the retry loop reaches the END send.<br>Contract point 5 is in `include/wmt_exp.h`. | A registration removed between START and END gets no END, by design. The WLAN side then ends its adaptor state itself (`glResetUninit` → `wifi_reset_abort`, I1). |
| F5 | Read-only pre-flight report before the first CONSYS write, and a mode in which the stack writes nothing (auditor request, I6) | **New** | "misc: mediatek: read-only CONSYS pre-flight report at probe, pre-flight-only mode (67795daf9, 0124)" | **Checked: matches, with the notes in §1.5.** What it reads, where it runs, what the mode blocks and which writes still happen: §10.2 TA3. | The expected values are inferences from the stock analysis. The read of SPM POWERON_CONFIG_EN is supported only by a stock string; its call site was not traced. |
| F6 | The vendor's unbounded `-EAGAIN` loop around the Wi-Fi RAM code request (found while checking the Wi-Fi fixes against the code, §1.4 item 4) | **Fixed** | "wlan: firmware - bound the -EAGAIN retry of the Wi-Fi RAM code request (79fdb6883, 0131)" | **Checked: matches.** At most 10 tries (`WLAN_FW_EAGAIN_RETRIES`) with 100 ms between them (`WLAN_FW_EAGAIN_DELAY_MS`, `gl_kal.c:133-195`). The final failure fails the Wi-Fi start. | - |
| F7 | The documented reset bound ("RESET_END_FAIL at the latest about 90 s") did not match the code's retry loop (found by this document, §1.5 item 1) | **Fixed** (comments only) | "wmt: correct the documented whole-chip reset bound (comments only) (45d9be49e, 0132)" | **Checked on `wifi`.** Contract point 5 in `include/wmt_exp.h` now states: 90 s after an abandoned attempt; otherwise up to 10 attempts of 2 + 90 + 18.5 s, "about 10 x 110.5 s (~18 min)" plus the RESET_START dispatch. `core/include/wmt_lib.h:94-114` says the 90 s is "Derived from those estimates, not measured" and that it bounds one attempt only. No code line changed. | The bound is derived, not measured. |
| F8 | In pre-flight mode the in-kernel launcher still attempted the FW-log-mode EMI write and logged two error lines; nothing was written (found by this document, §1.5 item 5) | **Fixed** | "wmt: in-kernel launcher: skip the FW log mode write in pre-flight mode (2b280819b, 0133)" | **Checked on `wifi`.** `wmt_dev_launcher_init()` (`linux/wmt_dev.c:1092-1094`) now checks `mtk_wcn_mainline_preflight_only()` first and logs only `in-kernel launcher: pre-flight mode, FW log mode word untouched`. | - |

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
| `mtk_wcn_mainline.ko` (`drivers/misc/mediatek/mtk_wcn_mainline.c`) | - | **New.** Stands in for BSP-only kernel services, and contains the real MT6739 CONSYS glue: reserved memory, CONN power domain with confirmation, MCU reset, EMI remap, the six PMIC fields, SPM ack reads. Everything else is an inert stand-in that logs once: clock buffer, RTC 32k, conn_md, AEE, SPM/PPM. It also holds the read-only pre-flight report and the `preflight_only` parameter (67795daf9, 0124), and, from patches 0184-0195, the EMI MPU regions through ATF, the `emi_mpu` and `emi_mpu_state` parameters and the platform driver for the central EMI node with its violation handler (§3.8). | 70 |
| `btif.ko` (`drivers/misc/mediatek/btif/`) | mtk_wcn_mainline | Vendor BTIF UART + AP-DMA driver. It carries STP, the WMT command channel, to CONSYS. Wi-Fi data does not go through it. | 13 |
| `wmt_drv.ko` (`connectivity/wmt/`) | btif, mtk_wcn_mainline, zlib_deflate | Vendor WMT common driver: CONSYS power sequencing (`platform/mt6739.c`, `mtk_wcn_consys_hw.c`), STP mux, ROM-patch download, whole-chip reset, plus the in-kernel loader and launcher (§2.3). | 78, identical to stock |
| `wmt_chrdev_wifi.ko` (`connectivity/wlan/adaptor/`) | wmt_drv | `/dev/wmtWifi` (major 153). Its writes `0`/`1`/`A`/`P`/`S` switch Wi-Fi power and mode. | 3 |
| `wlan_drv_gen2.ko` (`connectivity/wlan/gen2/`) | wmt_drv, wmt_chrdev_wifi, mtk_wcn_mainline | gen2 cfg80211 driver. It owns two wiphys (station; P2P/AP), registered at module load. The HIF is AHB at 0x180f0000 plus an AP-DMA channel and SPI 234. It also handles NVRAM and firmware load and the MAC address, and follows the regulatory domain. | - |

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
| Stock EMI MPU region 23 word (0x04ba8b68: D1, D2, D3, D5, D7 forbidden, D6 limited, locked) | Not reproduced. With the opt-in `emi_mpu=2` (patches 0184-0195) the port's region 23 forbids only D2, unlocked; with `emi_mpu` 1 or 2 regions 21 and 22 are programmed as on stock, region 22 without the ATF lock. The default `emi_mpu=0` programs none. | §3.8 |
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
| 1-2 | PMIC 0x1a58 bit 0 (VCN18_EN), 0x1a5a bit 0 (VCN18_SW_OP_EN) | 1, 1 | - | `vcn18_ctrl` @0x24d4/@0x24e0 | CORE vote → `mt6739.c` rail function. Shim field writes through the pwrap regmap. | Wrapper writes work: L (Trial #4 PMIC readback). These fields were never written live: U. |
| 3 | regulator vcn18 | 1.8 V, enable | - | @0x24f8 | `devm_regulator_get("vcn18")`; DT fixed 1.8 V | C |
| 4 | regulator vcn33_bt | 3.3 V, enable (also for Wi-Fi only) | - | @0x2528; vendor source mt6739.c (02 §4.2) | same | C |
| 5-6 | PMIC 0x1b1e bit 1, 0x1b24 bit 1 (VCN33 HW0 OP_EN/CFG) | 0, 0 | - | @0x255c/@0x2568 | shim fields | C / U |
| 7 | - | - | udelay(150) | @0x5c2c (constant ÷ 322122) | `udelay(150)` | S / C |
| 8 | `clk_buf_ctrl(CONN, 1)` | no register write on stock | - | 02 §4.3 | inert, logs once | I (XO_WCN left on by the preloader) |
| 9 | PMIC 0x1b8a bit 1, 0x1b90 bit 1 (VCN28 HW0) | 0, 0 | - | @0x2b2c | shim fields, checked | C / U |
| 10 | regulator vcn28 (efuse read) | 2.8 V, enable | - | @0x5798 → @0x2d2c | EFUSE vote | C |
| 11 | TOPRGU 0x10007018: assert CONN MCU reset | `\|= 0x88000000 \| BIT(12)` | - | @0x28b4 | `reset_control_assert`. mtk_wdt does the same RMW (soc-glue §2). | S / C |
| 12 | spm_clk_gating | empty | - | @0x2e14 | empty | S |
| 13a-b | SPM 0x1000632c PWR_ON (bit 2), then PWR_ON_2ND (bit 3) | set | - | 0xc08b3be4/…bfc | `pm_runtime_resume_and_get(pd)` → `scpsys_power_on` | S / C |
| 13c | SPM 0x180 and 0x184 bit 1 | poll until both set | stock: unbounded | 0xc08b3c14-…c30 | genpd: both, 10 µs / 1 s. Then the shim waits again for **both** set, 1 s. Otherwise it runs the off path and returns -EIO. | C; the bound is U |
| 13d-f | 0x32c CLK_DIS:=0, ISO:=0, RST_B:=1 | - | - | 0xc08b3c34-…c60 | genpd, same order | S / C |
| 13g | INFRACFG_AO 0x100012a4 (bus-protect CLR) | 0x6000, no ack wait | - | 0xc08b3c78 | `BUS_PROT_WR_IGN` | S / C |
| 14 | - | - | udelay(10) | @0x5ce0 | same | S / C |
| 16 | CONN MCU 0x18070008 | read until 0x00000699, at most 10 tries | msleep(20) per miss | @0x2640; stock boot log: first read 0x0 | Same loop, but **fails with -ETIMEDOUT** (stock returned 0). Reached only with CONN confirmed on. | C |
| 18 | CONN MCU 0x18070110 (ACR) | `\|= BIT(18)` | - | @0x2204 | same | S / C |
| 20 | TOPRGU 0x10007018: release | `(v & ~BIT(12)) \| 0x88000000` | - | @0x28b4 | `reset_control_deassert` | S / C |
| 21 | - | - | msleep(20) | @0x5d6c | same | S / C |
| 22 | IRQ SPI 233 | `request_threaded_irq`, flags = DT cell 8 (IRQF_TRIGGER_LOW), then disabled | - | @0x5fa4 | same, recorded once per power-on | S / C |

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
- **P4**: EMI MPU regions 22 and then 21 through ATF, before the remap, with CONN confirmed stopped (patches 0184-0195; only with `emi_mpu` 1 or 2, not with the default 0). A failure fails the probe (§3.8).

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
11. EMI MPU (patches 0184-0195, §3.8), only with `emi_mpu` 1 or 2: regions 21 and 22 as on stock, but region 22 is not ATF-locked, region 21 is set at the wmt probe right after region 22 instead of at the Wi-Fi start (which only verifies it), and a failed set fails the start (stock ignored the result). With 2, region 23 forbids only D2 where stock forbade D1, D2, D3, D5 and D7, is unlocked, and is set by the shim at the wmt probe and checked before every CONN power-up instead of once at boot. Regions 21, 22 and 23 are withdrawn at module unload and at reboot when CONSYS is confirmed stopped, region 23 first and 21 and 22 only once it reads empty. With the default `emi_mpu=0` nothing is programmed (the behaviour before these patches).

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

Full listing: soc-glue §5. The reservation is in the base board tree (`mt6739-skyroam-solis-lite.dts`, patch 0184), so the stage 1, stage 2 and Wi-Fi trees all have it; the central EMI node is in `mt6739-skyroam-solis-lite-wifi.dts` only (patch 0195). The others are all `status = "disabled"` in `mt6739.dtsi` and enabled in `mt6739-skyroam-solis-lite-wifi.dts`.

| Node | Key properties | Why |
| :-- | :-- | :-- |
| `/reserved-memory/consys@77800000` (`consys_mem`) | `compatible = "mediatek,consys-reserve-memory"`, `reg = <0 0x77800000 0 0x200000>`, `no-map`; the last child of the base tree's `reserved-memory` | §3.8 |
| `/soc/memory-controller@10219000` | `mediatek,mt6739-emi` (no binding), reg CEN_EMI 0x10219000 size 0x1000, SPI 144 level low | EMI MPU violation status and interrupt (§3.8) |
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
  | SPI 235 | - | requested by nobody, on stock either |

### 3.8 Reserved EMI region, remap, EMI MPU

| Item | Value | Status |
| :-- | :-- | :-- |
| Region | 2 MiB at 0x77800000, `no-map`, static, in the base board tree (patch 0184): the stage 1, stage 2 and Wi-Fi DTBs all reserve 0x77800000-0x779fffff, so no kernel booted with one of them maps or hands out the window. Stock used a dynamic node that always resolved to this slot. | S (pstore "PHY layout", bit-flipped; DT constraints; LK mblocks) |
| No overlap with LK mblocks | normal boot (live FDT) and recovery boot (mainline trial-3 dmesg) | C (soc-glue §4). Not re-confirmed in a Stage-2 boot, because the Trial #4 captures are not committed. |
| `no-map` is mandatory | ARM32 `ioremap()` refuses mapped RAM (`arch/arm/mm/ioremap.c:285`) | C |
| Driver lookup | `memory-region` phandle → `of_reserved_mem_lookup()` → `gConEmiPhyBase`/`gConEmiSize`. The probe fails without it. | C |
| Contract | 2 MiB aligned, `base >> 21 <= 0x1fff`, size >= 0xd5c00. Checked before the remap and before the clear. | C (I5) |
| Remap | INFRACFG_AO+0x380 := `((base>>21) & 0x1fff) \| BIT(13)` = 0x23BC. CONN address 0xF0000000 maps to `base`. The firmware EMI base is 0xF0080000 = base + 0x80000. | S (@0x2838) / C |
| Layout | [base, +0x80000): CONSYS-private (I). [+0x80000, +0x55c00): shared window, ioremapped and zeroed at probe, holding the paged trace and dump, control words and FW info. The rest: use undetermined. | S / I |
| Stock EMI MPU | Region 23 = all DRAM: locked; D2 (CONN) and D1, D3, D5, D7 forbidden (stock kernel, at boot). Region 22 = [base+0x80000, end]: locked; AP and CONN allowed, others forbidden (wmt probe). Region 21 = [base, base+0x7ffff]: **AP forbidden** (wlan `HifPdmaInit`). All via ATF SMC 0x82000209. | S (02 §3) |
| Port EMI MPU | Patches 0184-0195. The default `emi_mpu=0` programs nothing. Opted in, `emi_mpu=1` programs regions 21 and 22 as on stock (22 without the ATF lock), and `emi_mpu=2` also region 23 with only D2 forbidden (below). Nothing is known to cover the window before the kernel. | C (code); the effect on hardware: I/U (below) |

#### EMI MPU fence and WMT probe mode (13 patches, 0184-0196)

Stock facts, ATF behaviour and the boot-chain regions are in 02 §3 (S). The patches, in series order:

| Patch | Subject |
| :-- | :-- |
| 0184 | "ARM: dts: mediatek: mt6739-skyroam-solis-lite: reserve the CONSYS memory in every stage" |
| 0185 | "misc: mediatek: mtk_wcn_mainline: read the EMI MPU region table through ATF" |
| 0186 | "misc: mediatek: wmt: fail the consys probe when EMI MPU region 22 fails" |
| 0187 | "misc: mediatek: wmt: mt6739: program EMI MPU region 22 unlocked" |
| 0188 | "misc: mediatek: mtk_wcn_mainline: program EMI MPU regions 21 and 22 through ATF" |
| 0189 | "wlan_gen2: verify EMI MPU region 21 through the shim, refuse the Wi-Fi start on failure" |
| 0190 | "wlan: ahb: PDMA - log the bounce buffer address at allocation" |
| 0191 | "btif: log the vFIFO addresses at allocation" |
| 0192 | "misc: mediatek: mtk_wcn_mainline: withdraw EMI MPU regions 21 and 22 at unload and reboot" |
| 0193 | "misc: mediatek: mtk_wcn_mainline: fence CONSYS off the rest of DRAM with EMI MPU region 23" |
| 0194 | "misc: mediatek: mtk_wcn_mainline: report EMI MPU violations" |
| 0195 | "ARM: dts: mediatek: mt6739-skyroam-solis-lite-wifi: add the central EMI node" |
| 0196 | "misc: mediatek: wmt: add a wmt_probe_mode device attribute that exists only after a completed probe" |

**Regions** (base = 0x77800000; read-back units are 64 KiB above 0x40000000). None is ATF-locked: the lock bit
(bit 26 of the SMC's third argument) is never set.

| Region | Range | Word (D0..D7) | Who programs it, when | Modes | Read-back SA, EA, APC |
| :-- | :-- | :-- | :-- | :-- | :-- |
| 22 | [base+0x80000, base+0x1fffff] = 0x77880000-0x779fffff | 0x00b6da28 (0-5-0-5-5-5-5-5): the stock word without its lock bit | the wmt probe (`mtk_wmt_probe()`, the consys device's probe) through the stock call, with CONN confirmed stopped, before the remap, the ioremap and the clear | 1, 2 | 0x3788, 0x379f, 0x00b6da28 |
| 21 | [base, base+0x7ffff] = 0x77800000-0x7787ffff | 0x00b6da2d (5-5-0-5-5-5-5-5), stock | the shim, at the wmt probe right after region 22, in the same stock call and with CONN confirmed stopped; at every Wi-Fi start `HifPdmaInit()`'s stock call only verifies it (a read, no write) before PDMA is enabled | 1, 2 | 0x3780, 0x3787, 0x00b6da2d |
| 23 | [0x40000000, DRAM end] = 0x40000000-0x7fffffff | 0x00000140 (0-0-5-0-0-0-0-0): only D2 forbidden | the shim, at the wmt probe right after regions 22 and 21, with CONN confirmed stopped; checked before every CONN power-up, and set there if it is missing only with CONN confirmed stopped; set or accepted only while 21 and 22 hold this driver's words, and only when LK's `orig_dram_info` confirms the DRAM end | 2 | 0x0000, 0x3fff, 0x00000140 |

**Design rule** (modes 1 and 2; both hold in the code, and the host harness checks them after every single store):
- **A.** Every 0x82000209 is issued under the CONN power mutex with CONSYS confirmed stopped (below). The check sits in
  the function that issues the call, with no exception (`EMI MPU region N not written: <reason>`, -EBUSY); that
  function also refuses, with a kernel warning, when the CONN power mutex is not held.
- **B.** The driver never creates or leaves a region 23 that forbids D2 unless regions 21 and 22 both hold its words
  (a stock region 23 found at load is the stock system's). The wmt probe sets 22, then
  21, then (mode 2) 23; the fence is set or accepted, at the probe and at every power-up check, only with both in place
  (`EMI MPU regions 0x... do not hold the CONSYS words: region 23 neither set nor accepted`); a withdrawal removes 23
  first, and 21 and 22 only once 23 reads empty or at APC 0. A region 23 set rests on one table read: the read on
  which the whole fence predicate was checked (trusted table, valid window, no region of another owner in the window,
  no region outside it that leaves D2 open, 21 and 22 holding this driver's words, 23 empty or relaxed) is the last
  before the SMC, with no other read in between.

Stock sets region 21 at the Wi-Fi start. The port sets it at the wmt probe instead: at a Wi-Fi start CONSYS may be
running for Bluetooth (rule A), and a fence set before the first Wi-Fi start would stand without 21 until then (rule
B). The Wi-Fi start keeps the stock call, which now only verifies region 21. Setting it early takes nothing from the
AP: no AP code maps the first 512 KiB of the window (evidence table below).

**D2 nesting** (mode 2). On the inferred rule that the lower region number decides (02 §3), CONSYS (D2) reaches
regions 21 and 22, that is the 2 MiB window, and nothing else, from the wmt probe on; region 21 keeps the AP off the
first 512 KiB. Stock forbade D2 on those 512 KiB until its first Wi-Fi start (region 23 without 21). For D2 the ranges
and the D2 fields are the stock ones. In mode 1 there is no
region 23: CONSYS is limited only where LK's regions forbid D2, as before these patches, and regions 21 and 22 keep
every other domain off the window, except the AP on the shared part above the first 512 KiB.

**Why region 23.** It reproduces, for D2, the only layout this hardware is known to have run (stock). It is the lowest
priority on the inferred rule, so it cannot change what any earlier region decides (LK's 7..20, the unknown 0..5).
Flank regions that leave the window uncovered would need a second free region among 0..5, whose preloader use is
unknown, and a low-numbered fence would override LK's regions. It is set only after a read shows it empty, holding
this driver's bounds with APC 0 (re-armed) or holding this fence (left as it is), and only with regions 21 and 22 in
place (rule B); a stock word there is kept and counts as the fence. There is no fallback to another region number.

**Why only D2, and why unlocked.** The stock word also forbade D1, D3, D5 and D7 and limited D6. Which masters sit in
those domains is not known (02 §3), and this port does not run the stock modem stack. A word that leaves every domain
except D2 at NO_PROTECTION cannot take access away from any master outside D2, under any overlap rule. None of the
three regions is locked: the ATF lock does nothing against CONSYS (it cannot issue SMCs), and a locked region could not
be withdrawn before the reset. ATF answers -4 for a region whose lock flag an earlier call set; no call of this driver
sets one, and -4 is an error for every region.

**Modes**: `mtk_wcn_mainline.emi_mpu`, int, 0444, read at module load, **default 0**. The forced command line cannot
carry it, so it is set in `/etc/modprobe.d` (§10.3).
- **0** (default): no SMC on the shim's own initiative: not at load, at a probe, in the report (pre-flight mode
  included), at a Wi-Fi start or a power-up, at unload or at a reboot. Only a root read of `emi_mpu_state` reads the
  table. `emi_mpu_set_region_protection()` logs `EMI MPU not programmed (emi_mpu=0): the CONSYS memory is not fenced`
  once per module load and returns 0, for region 22 and region 21 alike. CEN_EMI is mapped for reads only (Wi-Fi
  DTB), the violation IRQ is not requested, nothing is cleared, nothing is withdrawn.
- **1**: regions 22 and 21, both set at the wmt probe; region 21 is verified, not written, at every Wi-Fi start. At
  the wmt probe, after regions 22 and 21 and with CONN confirmed stopped, a region 23 that holds
  this driver's fence or its bounds with APC 0 (left by an earlier `emi_mpu=2` load or boot) is withdrawn in the two
  steps below (`EMI MPU region 23 withdrawn at the wmt probe (emi_mpu=1)`); a stock region 23, or one with other
  words, is kept and is no error. CONSYS not confirmed stopped there, a table that cannot be trusted, or a failed
  withdrawal of this driver's region 23 fails the wmt probe (wmt: `EMI MPU region 23 failed(N)`): mode 1 never
  starts with this driver's fence in place. This does not mark the driver as going down.
- **2**: mode 1 plus region 23, set or accepted only when LK's `orig_dram_info` confirms the DRAM end (fail-closed
  rules below); modes 0 and 1 use the merged span of the memory nodes as it is.
- Any other value fails the module load (`emi_mpu=N: must be 0, 1 or 2`).
- **`preflight_only=1`** overrides every mode: no 0x82000209, no violation IRQ, no withdrawal; with 1 or 2 the table is
  still read for the report. Every set and every CONN power-up is refused in that mode anyway.

**CONSYS confirmed stopped** (the condition of every 0x82000209, rule A: the sets at the wmt probe, a region 23 set at
a CONN power-up and every withdrawal step, checked under the power lock): nothing holds CONN, no CONN fault, transport fault or quarantine is latched, the consys
probe has run, and SPM and INFRACFG_AO read back the safe OFF state (§3.4). Otherwise the reason is one of `a
transport fault is latched, CONN stays powered`, `a CONN fault is latched`, `CONN is held on`, `the CONN power state is
not readable (no consys probe yet)` or `CONN is not in the safe OFF state`.

**Lifecycle per mode.**

| Event | `emi_mpu=0` (default) | `emi_mpu=1` | `emi_mpu=2` |
| :-- | :-- | :-- | :-- |
| Module load | the SMC gate and the DRAM span are evaluated, and whether `orig_dram_info` confirms its end (no SMC); the platform driver for the EMI node and the reboot notifier are registered | as 0 | as 0 |
| EMI node probe (Wi-Fi DTB, gate open) | CEN_EMI mapped, read only; no IRQ | CEN_EMI mapped, the storm flag and its one-second window reset (a rebind starts clean), then the IRQ requested (`EMI MPU violation IRQ N`; a deferred IRQ lookup defers the probe, any other IRQ error leaves violations unreported: `no violation interrupt (N): violations are not reported`); nothing is written before the IRQ is owned, so a status latched earlier is taken by the handler first, like any violation | as 1 |
| consys probe | the `memory-region` node is checked (compatible `mediatek,consys-reserve-memory`, `no-map`, not `reusable`, 2 MiB at a 2 MiB boundary inside the DRAM span), and so is the running kernel's exclusion of it (no System RAM resource over it, every page with a struct page marked reserved); then it is published as the CONSYS window; no SMC | as 0; without a valid window no region is set | as 1 |
| wmt probe | report without the table; the region 22 call logs the line above and returns 0; no region 23 step | report with table and plans; a latched CONN fault fails the probe before any set; with CONN confirmed stopped region 22, then region 21 (else `EMI MPU regions 22 and 21 not programmed: <reason>`, -EBUSY); a failure of either fails the probe (wmt logs `EMI MPU region 22 or 21 failed(N)`); then this driver's region 23, if any, withdrawn, and the probe fails if that cannot be done (wmt logs `EMI MPU region 23 failed(N)`; modes above) | report; regions 22 and 21 as in 1; then the fence check (the DRAM end confirmed by `orig_dram_info`, trusted table, no `FOREIGN`, no region outside the window that leaves D2 open, regions 21 and 22 holding the CONSYS words) and region 23 set, on that same table read, unless it holds this fence or the stock word; a failure is logged (`EMI MPU region 23 fence not set at probe (N): CONN power-ups will be refused`) and the probe goes on |
| Wi-Fi start (`HifPdmaInit()`) | the region 21 call returns 0, no SMC | no 0x82000209 (CONSYS may be running for Bluetooth): the table is read and region 21 must hold this driver's words (`EMI MPU region 21 0x77800000-0x7787ffff word 0x00b6da2d verified, not programmed`); otherwise, or once a withdrawal began, the start is refused (`EMI MPU region 21 ... NOT verified, not programmed (N)`, then `PDMA: EMI MPU region 21 not verified (N), Wi-Fi start refused`) | as 1 |
| CONN power-up (Wi-Fi or Bluetooth function on, the fault-recovery cycle) | no EMI check | refused once a withdrawal began (`EMI MPU regions being withdrawn: CONN power-up refused`) | as 1, and the fence check of the wmt probe again under the power lock; a missing region 23 is set only with CONSYS confirmed stopped, otherwise `EMI MPU region 23 does not hold the fence, not programmed: <reason>`; any failure refuses (`EMI MPU fence not verified (N): CONN power-up refused`) |
| consys unbind | nothing | the regions stay | as 1 |
| Module unload, restart, halt, power-off | nothing | under the power lock: with CONSYS confirmed stopped, the driver is marked as going down, region 23 is withdrawn first, then regions 21 and 22 if region 23 reads empty or at APC 0 (below); otherwise every region is kept and one line says why | as 1 |
| Panic, emergency restart (SysRq b), watchdog reset | nothing | nothing runs: the regions stay as far as the hardware keeps them (§10.1 R21) | as 1 |
| `preflight_only=1` | report only | report with the table; no 0x82000209, no IRQ, no withdrawal; power-ups refused | as 1 |

**Withdrawal** (modes 1 and 2; at module unload and in the reboot notifier, `<when>` being `unload`, `restart`,
`halt` or `power-off`). Under the power lock, and only with CONSYS confirmed stopped; otherwise every region is kept,
the driver goes on (sets and power-ups continue), and one line says why: `EMI MPU regions kept at <when>: <reason>`.
With CONSYS stopped the driver is marked as going down and the table is read (untrusted: `EMI MPU table not trusted
(N): regions kept at <when>`). Then:
1. Region 23 first, if it holds this driver's fence or its bounds with APC 0. A stock region 23 is never written
   (`EMI MPU region 23 holds the stock fence: kept at <when>`).
2. The table is read again. Only if region 23 is now empty or at this driver's bounds with APC 0 are regions 21 and
   then 22 withdrawn, each on its own (a failure on 21 does not stop 22). Otherwise both stay: `EMI MPU regions 21 and
   22 kept at <when>: region 23 <reason>, and they keep the CONSYS window open to D2 under it`, the reason being
   `holds the stock fence`, `still holds this driver's fence` (its withdrawal failed), `holds other words` or `is not
   known (table not trusted)`. Region 23 forbids D2 on all DRAM, and only regions 21 and 22 open the window to it: with
   them gone and region 23 left, a later kernel that does not program them (mode 0, a rescue image) would leave CONSYS
   without its memory.

Other words in region 21 or 22 are left (`EMI MPU region N left at <when>: not this driver's words`). ATF stores SA,
then EA, then APC, so zeroing a programmed region in one call would pass through SA 0 with the old EA and APC: for
region 21, the AP forbidden from the DRAM base up to the window while the other CPUs run. Each region therefore takes
two steps, and logs `EMI MPU region N withdrawn at <when>` or `EMI MPU region N NOT withdrawn at <when> (ATF A, R)`:
- **Step 1**: the region's own bounds with APC 0 (skipped when APC is already 0), read back. From here the region
  spans its old range with every domain at NO_PROTECTION, so on the inferred lower-wins rule its range is open to every
  domain wherever no lower region decides: for region 23, D2 on all DRAM outside regions 0..22 (the fence is gone, while
  21 and 22 still decide the window); for region 21, the AP and D1, D3..D7 on the first 512 KiB of the window; for
  region 22, D1, D3..D7 on the rest of the window.
- **Step 2**: a read-back of the step-1 state, then 0x82000209 with 0, 0, region << 27, read back as empty. Within this
  call the first store sets SA 0 with the old EA and APC 0: for a moment region 21 or 22 spans 0x40000000 up to its old
  end with every domain allowed. No higher region restricts that range any more (region 23 went first, region 22 does
  not overlap region 21's), so the moment adds no access beyond what uncovered memory allows. Region 23's SA is already
  0: its call shrinks it to the first 64 KiB at APC 0 before it reads as empty. Afterwards the old range falls to the
  remaining regions or is uncovered, open to every domain.

Once the driver is marked as going down, every set fails with -ESHUTDOWN and every CONN power-up is refused until the
module is loaded again or the system resets; `emi_mpu_state` says `withdrawal started: no set and no CONN power-up
until the reset`.

A withdrawal that stopped after step 1 leaves the **relaxed state**: this driver's bounds with APC 0, every domain at
NO_PROTECTION. The report flags such a row `consys relaxed`; a later set re-arms it (only APC changes), and a later
withdrawal completes it with step 2. A relaxed region 23 forbids nothing, so the withdrawal goes on to 21 and 22.

A reset between two ATF stores of one call leaves region 21 or 22 in an **interrupted state**, half of this driver's
bounds with APC 0: its SA with EA 0 (a set from empty cut after the SA store), or SA 0 with its EA (a zeroing cut
after the SA store). Both restrict nobody, since ATF stores APC last. The table stays trusted, the report flags the row
`consys interrupted`, a later set re-arms it, and a later withdrawal completes it with the zeroing step only, also
after a read-back. Region 23 has no such form: its SA is 0, so a cut leaves it relaxed or empty. Any other half-written
word stays `FOREIGN` (nothing is programmed).

A new load in the same boot starts from what the hardware holds: empty regions
after a withdrawal; after a kept unload, this driver's words, which it sets again with the same values (ATF 0), region
23 read back in mode 2 and withdrawn in mode 1.

**The report** (every consys probe, §3.10). Every mode prints the header (`EMI MPU: emi_mpu=N; ATF SMC enabled; DRAM
0x40000000-0x7fffffff`), the +0x004 line (`EMI MPU +0x004: no set yet (read only right before a set)` until the first
set of this module load), the CEN_EMI status as read and the violation counters.
- Mode 0: `EMI MPU table skipped: emi_mpu=0 issues no SMC on its own (emi_mpu_state reads it on request)` in place of
  the table, and no EMI MISMATCH line.
- Modes 1 and 2: the 24 regions (72 SMCs 0x82000208), a verdict and one plan line each for R22, R21 and R23 with the
  range, the word and the moment; in pre-flight mode each plan ends in ` (dry run, pre-flight mode writes nothing)`.
  Row flags: `consys`, `consys relaxed`, `consys interrupted`, `stock fence`, `FOREIGN`, `D2-open`. Healthy verdict:
  `table plausible; consys 0x..., foreign 0x000000, D2 open outside the window 0x...` (bit masks of region numbers),
  with `, consys relaxed 0x...` when a region is relaxed and `, consys interrupted 0x...` when one is interrupted.
- Healthy plans: `empty, would be programmed and read back`; `already set, would be set again and read back` (21, 22);
  `already set, would be read back` (23); `this driver's bounds with APC 0, would be re-armed and read back`; `half of
  this driver's bounds with APC 0, would be re-armed and read back` (21, 22); `holds the stock fence, kept` (23, mode 2); with mode 1, R23 `not programmed with this emi_mpu`, or `this driver's words, would
  be withdrawn` when it holds this driver's fence or its relaxed form. The mode-1 R23 plan is never `REFUSED`; when the
  wmt probe will not withdraw the region it says `this driver's words, kept: <reason>` (`a transport fault is latched,
  the wmt probe fails` or `a CONN fault is latched, the wmt probe fails`, whichever is latched; `the regions are being
  withdrawn`; `the wmt probe fails at R22`), and each of these comes with a
  line the start scripts reject (a MISMATCH, a refused R22 plan, `not read`).
- A plan of a region that will not be programmed says `REFUSED, <reason>`, and a MISMATCH line after `---- end ----`
  gives the cause: `REFUSED, no valid CONSYS window or DRAM span`, `REFUSED, region table check failed`, `REFUSED, CONN
  is not in the safe OFF state at the wmt probe`, `REFUSED, the regions are being withdrawn`, and with mode 2 (R23)
  `REFUSED, no orig_dram_info confirms the DRAM end` and `REFUSED, D2 open outside the CONSYS window`.
- With mode 1 a region outside the window that leaves D2 open is a note after `---- end ----`: `EMI MPU regions 0x...
  outside the CONSYS window do not forbid D2 (CONSYS)`.

**Read-only node**: `/sys/module/mtk_wcn_mainline/parameters/emi_mpu_state`, 0400, writes return -EPERM. Every read
issues a fresh table read (72 SMCs 0x82000208) in every mode, pre-flight included, whenever the gate below is open. It
prints, one item per line: `emi_mpu N` (` (pre-flight mode)`), `smc enabled|disabled`, `dram 0x40000000-0x7fffffff` (or
`dram unknown`), the window (`window 0x77800000-0x779fffff valid`, `window not known yet (no consys probe)` or `window
... INVALID: <reason>`), the 24 rows and the verdict as in the report, `RNN sets N last R ATF A` per region this load
has written (withdrawal steps included), the +0x004 word read before the last set, `withdrawal started: no set and no
CONN power-up until the reset` once a withdrawal began, the violation counters, and the violation status read now, not
cleared (without the EMI node: `violation status not read: CEN_EMI not mapped`, in mode 0 `violation status skipped
(emi_mpu=0): CEN_EMI not mapped`).

**Fail-closed rules** (modes 1 and 2; all C):
- Every SMC is under one mutex. Every 0x82000209 also holds the power lock and is issued only with CONSYS confirmed
  stopped (rule A); every set and every power-up check keeps rule B. Arguments are checked
  before the call (only the exact tuple of the table above, 64 KiB alignment, inside the DRAM span), so ATF's -3 path,
  which can leave a lock on an unprogrammed region, is unreachable.
- DRAM span: every available `memory` node, all ranges merged; it must be one interval from 0x40000000 with a 64 KiB
  aligned end below 4 GiB, and `orig_dram_info` must agree if present. Without a span nothing is programmed. Region 23
  covers the span up to its end, and the span comes from memory nodes whose `reg` LK writes (kernel7/PORT_NOTES.md,
  fixups LK insists on); nodes that end short of the DRAM would leave its top open to D2, so mode 2 sets or accepts
  region 23 only when `orig_dram_info` is present and agrees (`EMI MPU: DRAM ... orig_dram_info agrees` at module load).
  Otherwise the fence is neither set nor accepted (`EMI MPU region 23 neither set nor accepted: no orig_dram_info
  confirms the DRAM end 0x...`), the report carries the R23 plan `REFUSED, no orig_dram_info confirms the DRAM end` and
  `MISMATCH: EMI MPU DRAM end expected confirmed by LK's orig_dram_info (the memory nodes alone may end short of the
  DRAM): region 23 and every CONN power-up are refused`, and every CONN power-up is refused. Modes 0 and 1 keep the
  merged span, which only has to contain the window. That LK passes the property to this kernel is inferred, not
  observed: the tree LK handed to the stock kernel has it in `/memory`, LK's fixup routine writes it into the memory
  node of the tree it boots, and that fixup passed in a logged port boot; no port kernel has printed the line yet (§10.3
  step 2).
- CONSYS window: the `memory-region` checks of the consys probe (lifecycle table). The node's `no-map` alone proves
  nothing: when the early no-map fails (the range overlaps an earlier reservation), the kernel registers the reserved
  region all the same and the range stays ordinary memory. So the running kernel's exclusion is checked too: no System
  RAM resource may intersect the window (`System RAM (the no-map reservation failed)`), and every page of it that has
  a struct page must be marked reserved (`a page not reserved (the no-map reservation failed)`). A correct no-map
  range keeps its struct pages, all reserved, and has no System RAM resource. Without a valid window nothing is
  programmed (`EMI MPU region N not programmed: CONSYS window <reason>`).
- Before every set the 24 regions are read. Nothing is programmed if the table is untrusted (a word 0xffffffff or
  0xfffffffd, SA/EA beyond the span, APC above 24 bits, an inverted region), or if a region other than this driver's
  own overlaps the window, or region 21, 22 or 23 holds other words (`FOREIGN`). The target region must be empty, hold
  this driver's words, its bounds with APC 0, or (21, 22) the interrupted half of them; an interrupted region's EA below
  its SA does not make the table untrusted. A region outside the window that does not forbid D2 (`D2-open`)
  refuses the fence in mode 2, because the lower region decides; in mode 1 it is reported only. For region 23 that
  read is the one the SMC rests on (rule B): no second read is taken between the check and the call.
- Read before write: EMI_MPU+0x004 is read right before each set, as stock does. Read-back after each set: SA, EA and
  APC must equal the tuple, else -EIO (`EMI MPU region N reads back ..., expected ...`).
- ATF result: only 0 is accepted. -4 (`EMI MPU region N is ATF-locked (ATF -4): not written, and it cannot be withdrawn
  before the reset`) and any other value (`EMI MPU region N: ATF returned N`) are errors, for every region. A reload
  sets equal values again and gets 0.
- Region 22 or 21 failure at the wmt probe: the probe fails (`EMI MPU region 22 or 21 failed(N)`)
  before the remap, the ioremap and the clear: no Wi-Fi and no Bluetooth. Region 23 is then not set (rule B).
- Mode 1, this driver's region 23 not withdrawn at the wmt probe (CONSYS not confirmed stopped, an untrusted table, a
  failed withdrawal): the probe fails (`EMI MPU region 23 failed(N)`), no Wi-Fi and no Bluetooth.
- Region 21 not verified at a Wi-Fi start: the start is refused (`PDMA: EMI MPU region 21 not verified (N), Wi-Fi start
  refused`) before PDMA is enabled.
- Mode 2: every CONN power-up runs the fence check (the DRAM end confirmed by `orig_dram_info` and regions 21 and 22
  holding the CONSYS words included) and is refused on any failure; a missing region 23 is set there only with CONSYS
  confirmed stopped (lifecycle table).
- No automatic withdrawal on violations.

**Violation reporting.** The Wi-Fi DTB gets `memory-controller@10219000` (`mediatek,mt6739-emi`, reg CEN_EMI
0x10219000 size 0x1000, SPI 144 level low); the stage 1 and stage 2 DTBs do not have it, and EMI_MPU 0x10226000 is not
described (ATF only). The compatible has no binding (checkpatch warns). The shim's platform driver `mtk_emi_mpu` binds
to it when the gate is open. In modes 1 and 2 it requests the threaded IRQ `mtk_emi_mpu` (`mtk_emi_mpu
10219000.memory-controller: EMI MPU violation IRQ N`) and clears nothing before that: a status latched before the
driver keeps the level line asserted and is taken by the handler first. Each violation is logged rate-limited, cleared
with the stock sequence, counted, and kept as the last event:
`EMI MPU violation: MPUS 0x... MPUT 0x... MPUT_2ND 0x...: write|read 0x<address>, master 0xMMMM (<port>, AXI 0xA[, CONNSYS]), domain D, region R[, write/read out of range]`.
An interrupt with MPUS = 0 counts as spurious and is cleared too. A status that does not clear is logged rate-limited
(`EMI MPU violation status does not clear: MPUS 0x...`). Storm guard: if the status does not clear, or more than 100
interrupts come within one second, the IRQ is disabled once (`EMI MPU violation IRQ N disabled (status stuck or over 100
per second); the regions stay`). Every probe of the EMI node clears the storm flag and starts the one-second window anew
before it requests the IRQ, so a rebind gets a working IRQ again; the counters are kept. In mode 0 and pre-flight mode
CEN_EMI is only read. The report prints the status as read in every mode (`CEN_EMI violation status (read, not cleared):
...`): in modes 1 and 2 after the handler took any latched status, so normally `no violation latched`; in mode 0 and
pre-flight mode a status latched before the driver stays and is printed decoded. Nothing refuses on it, neither the shim
nor the start scripts: it is information for the person reading the report (§10.3).

**Report and start-script contract.** The EMI section is printed between the pre-existing rows and `---- end ----`;
its MISMATCH lines and the mode-1 note follow `---- end ----` with the other MISMATCH lines. Both start scripts judge
the report with the shared functions of `/usr/lib/solis/consys`, given the mode the loaded kernel reports
(`consys_emi_mode`: `/sys/module/mtk_wcn_mainline/parameters/emi_mpu`, read while the module is loaded; `none` when
that file positively does not exist, `unreadable` when it cannot be read):
- **Pre-flight** (`preflight_run` of `solis-wifi`; the Bluetooth start runs the same pre-flight): `consys_report_ok` on
  the whole kernel log captured since the pre-flight mark, with the mode read before the unload. `preflight.log` keeps
  only the `[CONSYS preflight]` lines of that capture; the check does not run on that filtered copy, so a report line
  without its prefix (for example an `EMI MPU plan R23 ...: REFUSED` line) fails the frame here as it does at a normal
  load. A failure disables Wi-Fi and Bluetooth (sticky): `CONSYS pre-flight MISMATCH, read failure, or incomplete
  report (emi_mpu: N; see .../preflight.log)`.
- **Normal load** (`up` of `solis-wifi` and of `solis-bt`): right before the load that prints the report
  (`wlan_drv_gen2`, `btmtkstp`), the script records whether the WMT driver has already completed a normal probe of the
  CONSYS device (`consys_wmt_bound`); such a device is not probed again and prints no report. The only proof is the
  device attribute `/sys/bus/platform/devices/18070000.consys/wmt_probe_mode`, which the WMT driver declares in its
  `dev_groups`: the driver core creates it only after `probe()` returned 0, and it reads `normal`, or `preflight` when
  the shim was loaded with `preflight_only=1`. The result is `yes` only when the attribute reads exactly `normal`, `no`
  when it is positively absent or reads anything else, `unknown` when it cannot be looked up or read. The driver's
  link `/sys/bus/platform/drivers/mtk_wmt/18070000.consys` can exist while a probe is still running. The driver
  core removes it when the probe returns `-EPROBE_DEFER`. The mode read before the load is `none` whenever the shim
  is not loaded yet, so accepting the link in that mode could let a silent, incomplete probe pass. A kernel without the
  attribute therefore never counts as bound, and a start that finds the base modules loaded but gets no report fails
  cleanly. After the load:
  `BAD` (contains `MISMATCH`) on every kernel line since the start mark, then `consys_load_report_ok`: no `read
  failed`, `not read` or `no handle` in any `[CONSYS preflight]` line, the frame below over the whole log since the
  mark, and then either the normal report of this load, after at most one pre-flight report (which `preflight_run` has
  judged), passing `consys_report_ok` in its normal form, or no report line at all, which passes only with `yes`. A
  pre-flight report without a normal one fails. A failure fails the start cleanly, not sticky (`kernel during load:
  <line>`, or `CONSYS normal-load pre-flight report with a MISMATCH or read failure, incomplete, outside its markers,
  or missing (emi_mpu: N; WMT bound before the load: yes|no|unknown)`); the unit stays failed until the next boot
  (`Restart=no`). Wi-Fi checks before the radio is switched on, Bluetooth after the `btmtkstp` load, which powers
  CONSYS at once.

**Frame** (`consys_report_frame`, in both checks). A report line is a `[CONSYS preflight]` line, or a line in one of
the report's EMI forms without that prefix (header, +0x004, table-skipped line, verdict, row, plan, violation
counter, CEN_EMI status, begin marker), which the kernel never prints. Every report line lies between a begin marker
and the next `---- end ----`, or right after an end among the lines the kernel prints there (`MISMATCH: ...` and the
mode-1 D2 note), up to the next begin. A begin before the previous end, an end without a begin, a begin without an
end, and any other report line outside a pair fail. A report whose begin marker is missing therefore fails, whatever
its rows hold and whether or not WMT was bound.

`consys_report_ok <log> <mode> [normal]` requires, in the `[CONSYS preflight]` lines:
- the frame with exactly one pair, whose begin marker has the expected form (pre-flight: `... before the first CONSYS
  write); pre-flight mode: nothing will be written ----`; normal load: `... before the first CONSYS write) ----`);
- no `MISMATCH`, `read failed`, `not read` or `no handle`;
- the fixed rows (PMIC 0x788 and 0x44a, SPM 0x000, 0x180/0x184 with the CONN ack bits, SPM 0x32c, TOPRGU 0x18,
  INFRACFG_AO 0x380 and 0x228, the six PMIC op-mode fields) and the four rails as `regulator <name>: enabled 0|1, <N>
  uV` with N > 0;
- no plan that says `REFUSED`, in any mode, with or without a header;
- an EMI section that fits the mode. `none` (an older kernel without the EMI MPU code) allows no `EMI MPU` or
  `CEN_EMI` line at all. 0, 1 and 2 require exactly one header, naming that mode. With 0: exactly one `EMI MPU table
  skipped` line and no EMI line besides it, the header, the +0x004 line, the CEN_EMI line and the violation counter
  (no row, verdict or plan). With 1 and 2: no table-skipped line, and exactly one each of the +0x004 line, the
  verdict, the rows R00 to R23, the plans R22, R21 and R23, the CEN_EMI line and the violation counter (`EMI MPU
  violations N, spurious N, not cleared N; ...`, printed right after the CEN_EMI status). `unreadable`, or any other
  mode, fails.

Only the structure of the EMI lines is judged, not their wording: the healthy states above (kept, relaxed,
interrupted, stock fence, the mode-1 note) pass, while an EMI section without the parameter, or the parameter without the section, fails.
These EMI lines stop a start, each only with `emi_mpu` 1 or 2 and only on a real failure:

| Line | Cause | Matches |
| :-- | :-- | :-- |
| `MISMATCH: EMI MPU ATF SMC expected on MT6739 (machine compatible, SMCCC conduit SMC); the region table cannot be read` | SMC gate closed | `MISMATCH` |
| `MISMATCH: EMI MPU DRAM span expected from the memory nodes (their ranges merged into one span from 0x40000000)` | no DRAM span | `MISMATCH` |
| `MISMATCH: EMI MPU DRAM end expected confirmed by LK's orig_dram_info (the memory nodes alone may end short of the DRAM): region 23 and every CONN power-up are refused` | mode 2, no `orig_dram_info` in the memory node, or one that disagrees | `MISMATCH` |
| `MISMATCH: EMI MPU table expected plausible: nothing can be programmed` | untrusted table | `MISMATCH` |
| `MISMATCH: EMI MPU CONSYS window expected (memory-region compatible with ...): nothing can be programmed` | the reservation node fails a check, or the running kernel did not keep the window out of System RAM and the page allocator | `MISMATCH` |
| `MISMATCH: EMI MPU regions 0x... expected outside the CONSYS window, or equal to the CONSYS words: nothing can be programmed` | a `FOREIGN` region | `MISMATCH` |
| `MISMATCH: EMI MPU regions 0x... outside the CONSYS window expected to forbid D2 (CONSYS): they override region 23, the fence and every CONN power-up are refused` | mode 2, a `D2-open` region | `MISMATCH` |
| `MISMATCH: CONN expected in the safe OFF state for the EMI MPU sets at the wmt probe (<reason>): no region is programmed` | a CONN or transport fault latched | `MISMATCH` |
| `MISMATCH: EMI MPU regions expected in place: a withdrawal began, nothing is programmed until the reset` | a consys probe after a withdrawal began | `MISMATCH` |
| `EMI MPU plan R.. ...: REFUSED, <reason>` | each of the above, on the plans it stops | `REFUSED` |
| `EMI MPU table not read (N)` | the table read failed (-19 with the gate closed) | `not read` |
| `CEN_EMI: not mapped, violation status not read` | no EMI node in the DTB, CEN_EMI not mapped, or the gate closed | `not read` |

In the pre-flight any of them fails the gate: Wi-Fi is disabled (sticky) and so is Bluetooth. In a normal load the start
fails cleanly before the radio is switched on. In these cases the shim refuses the sets as well, so in a normal load the
wmt probe fails too, except for three: the CEN_EMI line refuses nothing in the shim, and with a `D2-open` region or an
unconfirmed DRAM end in mode 2 the probe goes on and every power-up is refused. With `emi_mpu=0` none of these lines can
appear: the table is skipped, no EMI MISMATCH is printed, and an unmapped CEN_EMI reads `CEN_EMI: not mapped, violation
status skipped (emi_mpu=0)`. No other line the series adds matches these rules or `BAD_OFF`.

**Gate.** No SMC unless `CONFIG_HAVE_ARM_SMCCC_DISCOVERY`, the machine is compatible with `mediatek,mt6739`, and the
SMCCC conduit is SMC; evaluated once at load (`EMI MPU: ATF SMC enabled (MT6739, SMCCC conduit SMC); emi_mpu=N`). On
QEMU virt (`linux,dummy-virt`, PSCI over HVC) the gate is closed, and the vendor modules are not built for the QEMU
kernel anyway. With the gate closed, modes 1 and 2 fail closed (the wmt probe fails) and the EMI node is not bound;
mode 0 is unaffected. The gate trusts any MT6739: the SiP calls were verified against this unit's BL31 only.

**Evidence levels.**

| Statement | Class |
| :-- | :-- |
| SMC IDs and semantics, the stock words and call sites, LK's regions 7..20 (all forbid D2) | S (02 §3) |
| The code behaves as described above; the stage 1, stage 2 and Wi-Fi DTBs reserve the window, and only the Wi-Fi DTB has the EMI node | C |
| The lifecycle per mode and rules A and B | C: the final functions run on the host against a mock ATF, SPM and CONN power domain, for every mode: the sets, the two-step withdrawals, the kept cases, the reload, the relaxed state, a stock region 23, a region that leaves D2 open, every injected ATF failure, and a reset after every single store |
| Recoverability after a reset at any single store | C: the lifecycle harness cuts every store of the mode-1 and mode-2 lifecycles from several start tables and boots again in modes 0, 1 and 2; every mode-1 and mode-2 boot probes successfully and ends with regions 21 and 22 holding this driver's words and region 23 empty (mode 1) or the fence (mode 2), the interrupted states included |
| The AP never maps the first 512 KiB of the window | C: every tree reserves the window `no-map`, so it is outside the linear map and the page allocator, and the shim checks that at run time (no System RAM resource over the window, every page of it reserved) before it publishes the window; the only ioremaps of the window (`mtk_wmt_probe()` and `mtk_wcn_consys_hw_restore()` in `mtk_wcn_consys_hw.c`) start at base + 512 KiB and span 0x55c00 bytes, and every firmware-supplied EMI range is checked against that mapping (B5); wlan uses `gConEmiPhyBase` only for a log line and the region 21 arguments; the PDMA and BTIF DMA buffers are coherent allocations from ordinary RAM (their addresses are logged) |
| The report and start-script contract above | C: the report functions run on the host against a mock ATF and CEN_EMI; the QEMU fixtures of the shared report check (W12b pre-flight, W12d normal load) hold, with this unit's LK regions, exactly the EMI lines those functions print: modes 0, 1 and 2, regions kept from an earlier mode-2 load, the relaxed state, an interrupted region 21 (both forms), a stock region 23, the D2 note and refusal, and an older kernel's report; every frame, mode and no-report rule above has a W12b or W12d case that passes without that rule |
| LK passes `orig_dram_info` to this kernel (mode 2 depends on it) | I: the tree LK handed to the stock kernel has it in `/memory`, LK's fixup writes it into the tree it boots, and that fixup passed in a logged port boot; U until the first load prints `orig_dram_info agrees` (§10.3 step 2) |
| Master-to-domain map (preloader or reset defaults) | U: not in the repository, not readable from the normal world |
| CONSYS = D2; no AP-side DMA master (AP_DMA PDMA and BTIF channels, MSDC0, USB20) in D2 | I (strong): stock ran everything under a D2-forbidden region 23; the port has run on reclaimed memory under LK region 18 (D2 forbidden) since Rev 24 |
| Lower region number wins | I (02 §3) |
| An all-zero region is inert; the registers survive a reset; what the hardware does on a violation | U |
| A read-back equal to the tuple | proves the register contents only, not enforcement (EMI_MPU_CTRL +0x000 is never read) |
| A withdrawal opens each region's old range to every domain: from step 1 (APC 0) until the next set or the reset, and within the step-2 call, for a moment, from 0x40000000 up to the old end of region 21 or 22 (Withdrawal above) | residual, accepted (I: the lower-wins rule): CONSYS is confirmed stopped at that point, the AP keeps off the window anyway (`no-map`), the step-2 moment adds nothing to what uncovered memory allows, and the modem, which the stock words also keep out, never runs in the port |
| Any of it on hardware | U until §10.3 |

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
| EMI MPU at entry (with `emi_mpu` 1 or 2 this series writes regions 21-23; this row is the state it finds): no region over 0x77800000; regions 21-23 empty; LK's 7..20 as in 02 §3; regions 0..5 (preloader) unknown; uncovered addresses allowed | LK's regions come only from the modem loader and all forbid D2; ATF programs nothing at boot (S). Uncovered access works for D0 and CONSYS (live port runs). | A region in the window or an implausible table: modes 1 and 2 refuse every set, so the wmt probe fails (fail closed). A region over the window that forbids D2: CONSYS EMI accesses blocked. | With patches 0184-0195 the report prints, with `emi_mpu` 1 or 2, the 24 regions, a verdict and the plan (dry run in pre-flight mode; §3.8); with the default `emi_mpu=0` it reads no table. Retired for one boot by `EMI MPU table plausible; consys ..., foreign 0x000000, D2 open outside the window 0x000000` with no `MISMATCH: EMI MPU` line, or in any mode by the same verdict in `emi_mpu_state` (§10.3 step 2). |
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
| `wifi.cfg`, `wifi_fw.cfg` (optional) | absent on stock | - | `firmware_request_nowarn` | silently skipped if absent |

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
| 5 | Firmware and efuse defaults | - | - | not visible to the driver (I) |
| - | User-settable | only `PRIV_CMD_SET_TX_POWER` ("set_txpower", CAP_NET_ADMIN). The station wiphy has no `set_tx_power` op. The P2P op returns -EINVAL ("not implemented yet", `gl_p2p_cfg80211.c`). wext `SIOCSIWTXPOW` only switches the radio state. | - | the station op table has no `set_tx_power` |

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
| Limits | - | At most 6 runs per band (`MAX_SUBBAND_NUM`); excess runs are dropped (the plan can only shrink). Beacon hints that lift NO_IR do not reach the firmware (more restrictive). The firmware's interpretation of the domain and passive commands is inferred, not tested (I). |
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
| `mt6739-skyroam-solis-lite.dtb` (stage 1) | Adds four **disabled** subtrees (`syscon@10006000` + `power-controller`, `btif`, `consys`, `wifi`). The new `power-controller` phandle renumbers later phandles by +1. A phandle-aware compare gives 0 other differences (soc-glue §11, §13.4). Patch 0184 adds the CONSYS reservation `/reserved-memory/consys@77800000` (2 MiB `no-map`, the last child) to the base board tree, so a kernel booted with this tree, the rescue images included, leaves 0x77800000-0x779fffff out of its RAM. |
| `…-stage2.dtb` | same, the reservation included |
| `…-wifi.dtb` (new) | Stage 2 (with the reservation) plus the PMIC regulators, `consys`/`wifi`/`btif`/SPM enabled, `#reset-cells` on the watchdog, a phandle on `pmic`, and the central EMI node `memory-controller@10219000` (patch 0195). Against stage 2 there are exactly three differences outside the added or enabled subtrees: watchdog `#reset-cells`, the watchdog phandle and the pmic phandle. pinctrl, pwrap, keys, rtc, mmc0, the static reservations and the overlay sink are identical (soc-glue §13.4). |

**ODM overlay check** (LK merges the stock `odmdtbo` into our tree): `tools/check-odm-overlay.sh DTB DTBO KBUILD`.
- It applies the stock dtbo with `fdtoverlay`.
- It requires byte-identical `/reserved-memory`, SPM, consys (with `conn-power`), wifi, btif, regulators and watchdog, and a merged size of at most 512 KiB.
- Final result on the `wifi` build: PASS for all three (55 649 / 56 095 / 56 987 bytes; `logs/final-overlay-check.txt`). The verification build (`logs/verify-summary.txt`) also passes all three.
- With patches 0184-0195 the check (and `mkbootimg_solis.py check` with the overlay) passes on all three blobs, merged 56 893 / 60 148 / 63 894 bytes. The stock overlay targets no `reserved-memory` node, and the base tree is built without symbols, so the `consys_mem` label is not exported from the stage 1 and stage 2 blobs.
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
3. Boot with `mt6739-skyroam-solis-lite-wifi.dtb`. Their stage-1/2 DTBs gain disabled nodes and the CONSYS reservation (§7.3), and their overlay check still applies.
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
| nl80211 vendor commands and events, testmode, `/dev/ampc0`, AHB misc device | not registered, not compiled, or not created | - |
| Module parameters | `allow_missing_nvram` 0444; `WIFI_major` and `gWmtDetectMajor` perm 0; `mtk_wcn_mainline`: `preflight_only` and `emi_mpu` 0444, `emi_mpu_state` 0400 (root, read only; each read issues 72 read SMCs to ATF; writes return -EPERM; patches 0184-0195, §3.8) | C |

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
| Local, unprivileged | none known in the default configuration (the GET paths were re-checked) | - | - |
| Local, CAP_NET_ADMIN or root | `wext_set_encode_ext` key over-read; `_priv_set_string` 4096 bytes without NUL; `CH_ENV_GET` slack overrun; `wmmDumpActiveTspecs` miscount; debug `kalMemCmp` over-reads; `_priv_set_ints` latent negative index; `cfgRead` `%s` of a firmware reply; `kalMet*` uninitialised int | low | open |
| Local, root (driver lifecycle) | (1) WMT op recycled while `mtk_wmtd` still owns it; (2) HW_RST wait 2 s against a long Wi-Fi function-off, overlapping resets; (3) callback read twice; (4) one RESET_END per RESET_START | memory safety on an op timeout; overlapping resets | **fixed**: (1) 2796b80f9 (0121), (2) 2af1db5ed (0122), (4) 3b5265fb5 (0123); (3) refuted, already covered by 141e04875, 0113; §1.3 F1-F4. Residuals: callers read integer result fields from an op already back in the free pool (vendor pattern), and the derived 90 s HW_RST bound. |
| Local, root | `/dev/wmtWifi` stranded across RESET_START..END, `powered` stuck at 1 after END_FAIL | hang / unusable device | **fixed** (b35f68a12, 0127, I1) |

### 9.4 Trust boundary: CONSYS firmware and the EMI MPU

- The ROM patches and `WIFI_RAM_CODE_6755` are closed MediaTek binaries.
- They run on the CONN MCU, which reaches DRAM through the INFRACFG remap window and DMA-capable bus access.
- On stock, the EMI MPU confined CONN: region 23 forbade D2 (CONN) on all DRAM, region 22 gave AP and CONN the rest of the 2 MiB window (the shared memory and the remainder) and kept other masters off it, and region 21 gave CONN the first 512 KiB and kept the AP off it (02 §3).
- **With `emi_mpu=2` (opt-in, patches 0184-0195) the port reproduces this for D2**: regions 21 and 22 as on stock, and region 23 over all DRAM with only D2 forbidden, set only when LK's `orig_dram_info` confirms the DRAM end (§3.8). The fence rests on inferences: that CONSYS is D2, that the lower region number decides, and that the hardware enforces what reads back (I/U). It has not run on hardware (§10.3). With the default `emi_mpu=0`, or with `emi_mpu=1` outside the window, no fence of this port limits CONSYS beyond what the remap, the CONN bus fabric and LK's regions allow, and exactly what that is, is not known (U).
- Root can get around the fence: by powering the CONN domain through the genpd virtual device's `power/control` (`genpd:0:18070000.consys:conn-power`), which skips the fence check and the rail and reset sequence; and, only with `CONFIG_MTK_COMBO_DEBUG_PROC` (off by default), through the `/proc/driver/wmt_dbg` AP-register commands, which `ioremap` any physical address. Both are root-only and outside the CONSYS threat model (§10.1 R23).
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
| R4 | **Memory corruption** (unchanged in the default; stock parity for D2 with the opt-in `emi_mpu=2`, not proven) | CONSYS writes DRAM outside its window: a wrong remap, a firmware bug or compromise. **The default `emi_mpu=0` programs nothing**, so a release image keeps the exposure it had before patches 0184-0195: unfenced bus-master access, limited only where LK's regions forbid D2. The fence exists but stays off until the trial of §10.3 passes and the default is changed (§10.4 (b), (e)). With `emi_mpu=2` the shim programs regions 21 and 22 as on stock and region 23 forbidding D2 on all DRAM, the stock region 23 restricted to D2 (§3.8). That is **stock parity for D2, not a proven fence**: a read-back proves register contents only; that CONSYS is D2 and that the lower region number decides are inferences; no blocked access has been observed; **it has never run on hardware**. If an all-zero region is active, empty regions below 23 open 0x40000000-0x4000ffff (swapper_pg_dir, the start of the kernel text) to D2, as on stock (U). With `1`, only the window is restricted for other masters. | random oops after the first power-on; `EMI MPU violation: ... domain 2` (modes 1 and 2 only: mode 0 requests no violation IRQ) | §10.3 steps 2-6, then the default changed to 2. Fully retired only by an observed D2 violation on SPI 144 (or a canary test) that shows enforcement. Also TA1 and the remap log (TB1). | §3.8, §9.4 |
| R5 | Memory corruption | PDMA DMA to a stale or invalid address. Designed out by B3: one bounce buffer at a checked 32-bit address, quarantined if the engine is not proven idle. The residual is a channel whose EN bit lies about idle (**EN is the only indicator**). A quarantined channel keeps Wi-Fi off until a re-init proves it idle, in the worst case until reboot. | oops or corruption under traffic; "engine not proven idle … deliberate leak" | TC2 traffic, then TC3/TC4 cycles, with no PDMA errors | §1.1 B3 |
| R6 | Hang (bounded per waiter) | A whole-chip reset during a slow Wi-Fi teardown. The HW_RST wait is 90 s, **derived (35 + 35 + 16 s), not measured**. 90 s bounds one waiter; an abandoned attempt keeps recovery latched until the worker finishes or drops it, so a stuck worker can postpone `RESET_END_FAIL` indefinitely, while resets never overlap. A slow but progressing reset completes. If attempts keep failing with errors, `RESET_END_FAIL` comes at the hard bound of about 18 min (10 × (2 + 90 + 18.5 s)). While a reset is pending, `/dev/wmtWifi` writers get -EBUSY after 30 s (including mutex wait). | "teardown: waited … for the halt lock"; "opId(…) … abandoned to mtk_wmtd"; "[whole chip reset] fail" | TC5 (optional), one reset with a clean RESET_END | §1.3 F2, F7; §1.5 item 1 |
| R7 | **Rails left on** (*accepted*) | An unconfirmed off latches a fault. CORE (vcn18, vcn33_bt plus op bits), the clock-buffer request and, with TCXO, VCN28 then stay on until a confirmed power-off or a reboot (by design). A false fault from a too-short bound (R1) has the same effect. **A faulted unbind deliberately leaks** the enabled regulator handles. | "CONN power-off NOT confirmed … fault latched, rails kept"; regulator_summary use counts > 0 after `printf 0`; "deliberately leaked" at `rmmod` | TC3/TC4 off/on cycles; record both ack values from the message. After a leak: reboot. | §3.4; wmt-port-notes §(m) |
| R8 | **Transmit out of regulation** (*accepted*) | **TX power is not tied to the regulatory EIRP limits.** The firmware uses the NVRAM table, the band-edge values and the vendor per-country table. The world domain and unlisted countries get no country limit. The 2.4 GHz band-edge certification is "KCC" for any 1-13 plan, which includes ETSI. Radiated power is the stock-tuned power, whatever `iw reg set` says. | not observable without RF equipment | `iw reg set` before associating; short trial on 2.4 GHz channels 1-11; no AP on DFS (refused by cfg80211) | §5 |
| R9 | Transmit out of regulation | The world domain leaves 12-13 and 5 GHz passive, but a firmware that ignores the passive plan would probe actively. The firmware's handling of the passive plan is I. | - | U, needs RF measurement | §6 |
| R10 | Transmit out of regulation (*accepted*) | Regulatory gate: existing links are **not torn down** when a push fails (coordinator's decision). Firmware background scans are not gated. "Applied" means handed to the HIF without a bus error. A stale plan may stay in effect for an existing link. | "NOT applied to the firmware" while a link is up | U | §6; §1.2 I4 |
| R11 | Memory or CPU exhaustion from peers (*accepted*) | **Air-side DoS items remain open**: TDLS per-source allocations and StaRecs; vmalloc per ARP/ICMP/DHCP/DNS frame in a BA session; BA window over 255; beacon-report entries; spoofed-beacon recycling of the connected BssDesc; data accepted before association. Inherited from stock, open by decision. | OOM or soft lockup with hostile peers in range or in the BSS | none in the first trial | §9.3 |
| R12 | Wrong result value (unlikely) (*accepted*) | WMT lifecycle residual after F1-F4: after a successful wait, callers read integer result fields from an op already back in the FIFO free pool (vendor pattern, 16 ops). | a wrong value only if the pool turned over in between (I: needs 15 allocations first) | - | §1.3 F1 |
| R13 | **Merely fail** | Missing `WMT_SOC.cfg` (module load fails), missing NVRAM (Wi-Fi not started), FW-version byte ≠ 0 (patch search "skipped"), SPM write-enable missing (-ETIMEDOUT), XO_WCN off (chip ID -ETIMEDOUT, I; a bus stall on the chip-ID read cannot be excluded, hence TA3 first), regulator or PMIC errors, BTIF DMA reset > 1 ms ("still busy after 1000 us"), an invalid RAM-code container ("invalid Wi-Fi RAM code"), PDMA setup errors ("Wi-Fi start refused"), a failed regulatory push (carrier off, operations -EPERM: "NOT applied to the firmware") | the named log line, and `printf 1` returns EIO (except the regulatory case: `wlan0` up, carrier off) | each fails cleanly with an error (C) | §10.2 |
| R14 | Merely fail | wext semantics on wlan0/p2p0 (new dispatch), cfg80211 BSS lookup at connect, P2P ROC holding the wiphy lock for 2 s | `iwconfig` oddities; WARN at connect | use nl80211 tools | wlan-port-notes §(s) |
| R15 | Merely fail | Hung-task warnings during `func_on` | "blocked for more than 10 seconds" | expected | §7.5 |
| R16 | Merely fail (*accepted*) | **No dt-schema validation.** `dtschema`/`dt-validate` is not installed (soc-glue §11). The consys, wifi and btif vendor compatibles have no YAML binding. dtc W=1 and the phandle checks are clean. | binding errors would only show at run time, as probe failures | TB1 (all probes succeed) | soc-glue §11 |
| R17 | Less diagnostics (*accepted*) | **The DEBUG_CR1/CR2 reads (MCU 0x408/0x40c) were dropped** instead of enlarging the 0x200-byte DT resource. | two debug values missing from coredump logs | - | §1.1 B5 |
| R18 | Unknown state at entry | Unknown until the first pre-flight report: the TOPRGU SWSYSRST bit 12, the rail states, the op-mode fields. | - | TA3, TA4 | §3.10 |
| R19 | Pre-flight caveat (*accepted*) | The pre-flight mode still lets the generic providers do their own probe-time writes (VCN33 selector, pwrap/MFD IRQ setup, GIC trigger types), and PMIC reads are wrapper command transactions. "Writes nothing" means nothing from this stack, not nothing at all. | - | - | §10.2 TA3 |
| R20 | Evidence | Function bodies were never compared with the stock binaries (symbols and strings only), and **nothing has run on hardware**. Every run-time statement is I. | - | the first trial (§10.2) | §2.4 |
| R21 | **Regions retained across a reset** (*accepted*; harmless to a rescue boot, since every tree reserves the window) | What can be retained, if the registers survive a reset at all: (1) the kept cases of this driver: every region stays when Wi-Fi or Bluetooth holds CONN at a withdrawal (a forced reboot that skips the service stop: `EMI MPU regions kept at restart: CONN is held on`), when a CONN or transport fault is latched or the table cannot be trusted, and at a panic (`panic=5 oops=panic`), an emergency restart (SysRq b) or a watchdog reset, where nothing runs; regions 21 and 22 also stay, on purpose, when region 23 cannot go (`EMI MPU regions 21 and 22 kept at <when>: region 23 ...`); mode 0 and the pre-flight mode never withdraw. (2) A table left by a reset in the middle of the probe sequence or of a withdrawal: region 22 alone, 22 and 21, all three, a region in its relaxed state (APC 0), or, after a reset between two ATF stores of one call, region 21 or 22 in an interrupted state (half of its bounds, APC 0; §3.8). All of these restrict nobody beyond this driver's words, and the next mode-1 or mode-2 load recognises them and completes or re-arms them. (3) An inherited stock table: stock sets region 23 at boot and 22 at its wmt probe, both locked, and 21 unlocked at its first Wi-Fi start.<br>Why it is harmless now: the stage 1, stage 2 and Wi-Fi trees all reserve 0x77800000-0x779fffff `no-map`, so no kernel maps or hands out the memory that regions 21 and 22 take from the AP and the other masters. This driver never leaves a region 23 that forbids D2 without regions 21 and 22 (§3.8 rule B, checked after every single store), so whatever it leaves keeps the window open to CONSYS. The rescue trees keep CONSYS disabled. No region of this driver is locked, so a later mode-1 or mode-2 load takes them over (22 and 21 set again with ATF 0; 23 read back in mode 2, withdrawn at the wmt probe in mode 1) and its unload withdraws them.<br>What remains unknown: whether the registers survive a reboot, an emergency restart or a power-off at all (U, §10.3 step 6), and whether an all-zero region is inert. A mode-0 boot neither shows nor removes retained regions (only `emi_mpu_state` reads them). Only an inherited stock table can hold region 23 without 21 and 22 (a reset of the stock system before its wmt probe): a mode-0 boot would then leave CONSYS without its memory (I, lower-wins; a functional failure, not corruption), while modes 1 and 2 accept the stock fence and set 22 and 21 under it. | `EMI MPU regions kept at <when>: ...`, `regions 21 and 22 kept` or `NOT withdrawn` on the console or in pstore; R21-R23 not empty in an `emi_mpu_state` read after a reset | §10.3 step 6 | §3.8; §10.4 (a) (settled), (f) |
| R22 | **Wi-Fi and Bluetooth do not start** (opt-in modes only; *accepted* pending the trial) | Fail-closed applies only to `emi_mpu` 1 and 2, which stay opt-in until the trial of §10.3 passes; the default 0 issues no SMC and refuses nothing. In modes 1 and 2 the shim fails closed on register behaviour that has never been read on the device: an implausible word, a region in the window that is not this driver's, an invalid reservation node or a window the running kernel did not keep out of System RAM, no DRAM span, CONN not confirmed stopped at the wmt probe, a refused SMC (ATF -4 included) or a read-back mismatch fail the wmt probe (no Wi-Fi, no Bluetooth), and a region 21 that does not hold its words refuses the Wi-Fi start; in mode 1 this driver's region 23 that cannot be withdrawn at the wmt probe fails the probe as well; in mode 2 a region outside the window that leaves D2 open refuses every power-up. **Mode 2 also depends on LK's `orig_dram_info`**: region 23 is set or accepted only when that property, in the memory node of the tree LK boots, confirms the DRAM end of the merged span; without it every CONN power-up is refused in mode 2 (modes 0 and 1 are unaffected). The evidence that LK supplies it is indirect (the stock tree LK handed over has it, LK's fixup writes it, and that fixup passed in a logged port boot); the first device load's `EMI MPU: DRAM ... orig_dram_info agrees|absent` line settles it (§10.3 step 2). Recovery: remove the option from `/etc/modprobe.d` (or set 0) and reboot. Two behaviours of the existing start script, not changed by these patches, shape what the owner sees:<br>- **Misleading sticky disable.** When the kernel refuses the CONN power-up of a Wi-Fi start (mode 2, `EMI MPU fence not verified`), or the wmt probe failed on a region 22 or 21 set after a clean report (ATF error or read-back mismatch), `printf 1 > /dev/wmtWifi` fails. The rollback writes `0`, the driver answers `WIFI is already power off!` instead of `WMT turn off WIFI OK!`, and `solis-wifi` records an unconfirmed Wi-Fi power-off for this boot plus `/var/lib/solis/wifi/disabled` with the reason `unconfirmed power-off during rollback after: ...`, although CONN was never powered. Bluetooth skips this boot on the unconfirmed record. `solis-wifi down --unload` writes `0` again and latches again, and `solis-wifi reconcile` refuses while `wlan_drv_gen2` is loaded, so the recovery is: `setmode 0` (§10.3) or fix the cause, `reboot`, then `solis-wifi enable` (and `solis-bt enable` if `/var/lib/solis/bt/disabled` exists).<br>- **No EMI dry run on an upgraded unit.** `/var/lib/solis/wifi/preflight-ok` is not tied to the kernel version, so with `WIFI_PREFLIGHT=first` (the default) a unit that passed a pre-flight under an earlier kernel never runs one again: its first mode-1 or mode-2 load programs the regions without a dry run, and only the shim's own checks and the normal-load rules (§3.8 contract) stand in front of the first set. To force a pre-flight with the mode in `/etc/modprobe.d`: `rm -f /var/lib/solis/wifi/preflight-ok` before the start. | `EMI MPU region 22 or 21 failed`, `EMI MPU region 23 failed`, `not programmed: region table ...`, `orig_dram_info absent`, `no orig_dram_info confirms the DRAM end`, `CONN power-up refused`; `solis-debian: wifi: DISABLED: unconfirmed power-off during rollback after: ...` | §10.3 steps 4-5 | §3.8; decisions (c) and (d) in §10.4 |
| R23 | Fence bypass by root (*accepted*) | Root can power the CONN domain through the genpd virtual device's `power/control`, skipping the fence check and the rail and reset sequence. With `CONFIG_MTK_COMBO_DEBUG_PROC` (off by default) the `/proc/driver/wmt_dbg` AP-register commands `ioremap` any physical address, so root could make the AP touch the region-21 window or rewrite registers around the fence. | none | none (root-only, outside the CONSYS threat model) | §9.4 |

### 10.2 First-trial plan

The EMI MPU verification of patches 0184-0195 is a separate plan on the stage 3 Debian + Wi-Fi image: §10.3.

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
[CONSYS preflight] EMI MPU: emi_mpu=%d; ATF SMC %s; DRAM 0x%llx-0x%llx   (patches 0184-0195; the EMI MPU section, §3.8)
[CONSYS preflight] EMI MPU +0x004: no set yet (read only right before a set)   (after a set: +0x004 = 0x%08x (read before the last set))
[CONSYS preflight] EMI MPU table skipped: emi_mpu=0 issues no SMC on its own (emi_mpu_state reads it on request)   (emi_mpu=0 only, instead of the next three lines)
[CONSYS preflight] EMI MPU R%02d SA 0x%08x EA 0x%08x APC 0x%08x ...  (24 lines)
[CONSYS preflight] EMI MPU table plausible; consys 0x%06x, foreign 0x%06x, D2 open outside the window 0x%06x   (, consys relaxed 0x%06x and , consys interrupted 0x%06x when a region is in that state)
[CONSYS preflight] EMI MPU plan R22|R21|R23 ... (dry run, pre-flight mode writes nothing)   (three lines)
[CONSYS preflight] CEN_EMI violation status (read, not cleared): MPUS 0x%08x MPUT 0x%08x MPUT_2ND 0x%08x: ...
[CONSYS preflight] EMI MPU violations %lu, spurious %lu, not cleared %lu; IRQ not requested; last MPUS ...
[CONSYS preflight] ---- end ----
```

A failed read prints `…: read failed (%d)` instead. The EMI section has its own failure lines (`EMI MPU table not
read (N)`, `CEN_EMI: not mapped, violation status not read`, the EMI MISMATCH lines, a `REFUSED` plan), all with `emi_mpu` 1 or 2
only; which of them stop the radios through `solis-wifi`: §3.8 "Report and start-script contract".

**Stop conditions** (the `MISMATCH` lines are `dev_warn`s; updated in Patch `0162` after Live Step 1 silicon verification):

| `[CONSYS preflight] MISMATCH:` line starts with | Meaning | Action |
| :-- | :-- | :-- |
| `XO_WCN expected on from the preloader, XO_EXTBUF2_MODE [4:3] = 3 …` | CONSYS may have no 26 MHz clock | **stop**: no normal load. Record 0x788; compare with the stock system (02 §12 item 8). |
| `SPM POWERON_CONFIG_EN bit 0 expected set by the boot firmware …` | SPM power-control writes may be ignored | **stop**. The power-on would only fail with -ETIMEDOUT, but the boot-chain assumption is broken. |
| `CONN acks expected clear before the first power-on …` | CONN left powered; the glue has latched a fault | **stop** on a first trial and record SPM 0x32c/0x180/0x184. The stack would first retry a confirmed power-off. |
| `EMI remap expected 0 or 0x… for this memory-region …` | INFRACFG_AO+0x380 was programmed by someone else | **stop**. A normal load would refuse the remap and fail the probe anyway (I5). |
| `EMI MPU ATF SMC expected on MT6739 ...`, `EMI MPU DRAM span expected ...`, `EMI MPU DRAM end expected confirmed by LK's orig_dram_info ...`, `EMI MPU table expected plausible ...`, `EMI MPU CONSYS window expected ...`, `EMI MPU regions 0x... expected outside the CONSYS window ...`, `EMI MPU regions 0x... outside the CONSYS window expected to forbid D2 ...`, `CONN expected in the safe OFF state for the EMI MPU sets ...` or `EMI MPU regions expected in place ...` (patches 0184-0195; `emi_mpu` 1 and 2 only) | the region table cannot be read or trusted, the reservation node or the running kernel's exclusion of the window fails a check, a region that is not this driver's covers the window, a region leaves D2 open (mode 2), no `orig_dram_info` confirms the DRAM end (mode 2), a CONN fault is latched, or a withdrawal began | **stop**: go back to `emi_mpu=0`; report the EMI MPU lines (§10.3). In modes 1 and 2 a normal load would fail the wmt probe, or with the D2 or DRAM-end case refuse every power-up. |
| `CONN_PWR_CON bits[4:0] expected 0x12 …` or `CONN bus protect (0x228 bits 13/14) …` (cold-boot `0/0` or `1/1` accepted before first power-on; `1/1` strictly required after any power-on/off attempt) or any required read failed | not the confirmed safe-OFF state. The probe latches `conn_fault`, so a normal load refuses before EMI remap/clear (`-EIO`). | **stop**: no normal load. Record SPM 0x180/0x184/0x32c and INFRACFG 0x228. |

`PMIC 0x44a` (`RG_SRCLKEN_IN3_EN`: `0` at cold boot while CONN is off, driven to `1` by PMIC-WRAP DCXO auto-control when CONN powers on), TOPRGU bit 12, the six op-mode fields and the rails are logged informational. So is the CEN_EMI violation status: in pre-flight mode nothing clears it, and a violation latched before the driver is printed decoded with no MISMATCH line and refused by nothing. Read it by hand: record the line, and **stop** if it names domain 2 or an address in 0x77800000-0x779fffff (§10.3).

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

Every other shim export that could write is inert or refused anyway: raw PMIC access, clock buffer, the MMC hook. EMI MPU region programming is refused with -EPERM, and no 0x82000209 SMC is issued in any `emi_mpu` mode (§3.8); with `emi_mpu` 1 or 2 the pre-flight report reads the region table through ATF (0x82000208), and with `emi_mpu=0` it issues no SMC at all.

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
| TC5 | optional, last: AP mode `printf A`, then `hostapd` on 2.4 GHz channel 1-11; whole-chip reset | bringup §3, §5 | - |

**Capture after each phase:** dmesg, `pm_genpd_summary`, `regulator_summary`, `/proc/interrupts` (SPI 233/234/108/109/112), `/proc/iomem`. After an unexpected reboot, `console-ramoops-0` on the next mainline boot.

### 10.3 EMI MPU hardware verification (patches 0184-0196; not executed)

Nothing in this plan has been run. It is for the stage 3 Debian + Wi-Fi boot image (`-wifi.dtb`) built with patches
0184-0196, from a root shell (USB serial or SSH).

**First boot: no setting.** The default `emi_mpu=0` programs nothing, so a new image behaves as before these patches
and its first boot needs no file. The trial opts in through `/etc/modprobe.d`: `solis-wifi.service` and
`solis-bt.service` start the stack after `multi-user.target` with `modprobe -d /run/solis-modules`, which applies
`/etc/modprobe.d`; the forced command line cannot carry module parameters (`CONFIG_CMDLINE_FORCE`). The mode is read
at module load (§3.8), so a mode change needs the whole stack unloaded, or a reboot. An older kernel ignores the option
(`unknown parameter 'emi_mpu' ignored`).

**Prerequisite for every opt-in (steps 3 to 7).** Every boot image installed on the unit, stage 1, stage 2 and the
rescue images included, is rebuilt from this series first. An image built before patch 0184 does not reserve the
window, and a region 21 can be kept across a reboot with CONN on or a panic (§10.1 R21): a kernel from such an image
would use memory that the region forbids to the AP. A kernel booted from a current image logs the reservation among
its reserved-memory lines: `OF: reserved mem: 0x77800000..0x779fffff (2048 KiB) nomap non-reusable consys@77800000`
(`dmesg | grep 'reserved mem'`). Check it once in the boot log of each image.

**Read on the first load: `orig_dram_info`.** At module load, in every mode, the shim logs `EMI MPU: DRAM
0x40000000-0x7fffffff merged from N range(s) of M memory node(s); orig_dram_info agrees` or `... orig_dram_info
absent`. No port kernel has printed this line yet, and only it shows whether LK hands `orig_dram_info` to this kernel
(§3.8, DRAM span). Record it in step 2. `agrees` is a precondition of every mode-2 step (5 and 6, and the default
change of §10.4 (e)). With `absent`: LK does not pass the property to this kernel after all (also check
`ls /proc/device-tree/memory*/`); modes 0 and 1 work as described, but mode 2 can only refuse region 23 and every CONN
power-up (`EMI MPU region 23 neither set nor accepted: no orig_dram_info confirms the DRAM end 0x...`, the R23 plan
`REFUSED, no orig_dram_info confirms the DRAM end` and its MISMATCH, so a mode-2 start fails), so do not run steps 5
and 6; run steps 3 and 4, record the memory node's properties, and report: mode 2 then needs a decision on where the
DRAM end can be confirmed. A line that ends neither way, or no line at all, is a stop.

Which report lines make the start scripts stop the radios: §3.8 "Report and start-script contract" (no EMI line with
`emi_mpu=0`). `/var/lib/solis/wifi/preflight-ok` from an earlier kernel stays valid, so the start script runs no
pre-flight of its own on an upgraded unit (§10.1 R22); step 4 removes it on purpose.

Shorthands and the mode change used below:

```sh
S=/sys/module/mtk_wcn_mainline/parameters
setmode() { printf 'options mtk_wcn_mainline emi_mpu=%s\n' "$1" > /etc/modprobe.d/solis-emi-mpu.conf; }
unload_all() {
	systemctl stop solis-bt solis-wifi
	solis-wifi down --unload
	grep -E '^(btmtkstp|wlan_drv_gen2|wmt_chrdev_wifi|wmt_drv|btif|mtk_wcn_mainline) ' /proc/modules
}   # no output expected; if a module stays loaded, reboot instead of reloading
```

**Capture in every step:** the full `dmesg`, `cat $S/emi_mpu_state`, `grep mtk_emi_mpu /proc/interrupts`,
`solis-wifi status`, and after any unexpected reboot `/sys/fs/pstore/console-ramoops-0` on the next boot.

In modes 1 and 2, `unload_all` and a clean reboot withdraw this driver's regions only with CONSYS confirmed stopped,
each in two steps: region 23 first, then 21 and 22 if region 23 reads empty or at this driver's bounds with APC 0
(`EMI MPU region N withdrawn at unload|restart`). Otherwise one line keeps them all (`EMI MPU regions kept at <when>:
<reason>`), or, when region 23 stays, one line keeps 21 and 22 (`EMI MPU regions 21 and 22 kept at <when>: region 23
<reason>, and they keep the CONSYS window open to D2 under it`).

In steps 4 to 7, a region 23 at this driver's bounds with APC 0 is a permitted, known state: the relaxed state of
§3.8 (`R23 SA 0x00000000 EA 0x00003fff APC 0x00000000 0x40000000-0x7fffffff D0-7 00000000 consys relaxed`, verdict
`..., consys relaxed 0x800000`). A withdrawal leaves it when its zeroing call fails (`EMI MPU region 23 NOT withdrawn
at <when> (ATF A, R)`, then the region 21 and 22 withdrawals, since a relaxed region 23 forbids nothing) or when a
reset cuts it after step 1 (no line); a mode-2 set of region 23 leaves it when a reset cuts the set before its APC
store. It is not a refusal and stops no start: the next opt-in re-arms it (`emi_mpu=2`: plan R23 `this driver's
bounds with APC 0, would be re-armed and read back`) or withdraws it (`emi_mpu=1`: `this driver's words, would be
withdrawn`). From it a step may conclude only that a withdrawal or a set of region 23 stopped short (the console or
pstore lines before it may tell which), and, when it is read on the boot after a reset, that the registers survived
that reset (§10.1 R21). It says nothing about whether the fence was enforced (APC 0 forbids nothing), and a `NOT
withdrawn` line that came with it is still a stop as in step 4.

| Step | Commands | Expected | Stop and report if |
| :-- | :-- | :-- | :-- |
| 1. First boot, mode 0 | Boot the new image from a power-off, not a reboot, so that the read of step 2 is a cold-boot table. No `/etc/modprobe.d` file. | Wi-Fi and Bluetooth start as before; `cat $S/emi_mpu` gives `0`. | Wi-Fi or Bluetooth fail where the previous build worked. |
| 2. Mode-0 state read | `cat $S/emi_mpu_state`; `dmesg \| grep -E 'EMI MPU\|CEN_EMI\|MPU region 21\|coherent DMA buffer at\|reserved mem'`; `grep mtk_emi_mpu /proc/interrupts` | dmesg: `OF: reserved mem: 0x77800000..0x779fffff (2048 KiB) nomap non-reusable consys@77800000`, `EMI MPU: DRAM 0x40000000-0x7fffffff merged from N range(s) of M memory node(s); orig_dram_info agrees` (record it: `absent` rules out steps 5 and 6, see above), `EMI MPU: ATF SMC enabled (MT6739, SMCCC conduit SMC); emi_mpu=0`, `EMI MPU not programmed (emi_mpu=0): the CONSYS memory is not fenced` (once), `[wlan] MPU region 21, 0x77800000 - 0x7787ffff`; the three DMA buffers, whose addresses are recorded for reading a violation (below): `PDMA: N-byte coherent DMA buffer at 0x...` (first Wi-Fi start of the module load only), `MTK-BTIF: Tx vFIFO: 8192-byte coherent DMA buffer at 0x...` and `MTK-BTIF: Rx vFIFO: ...` (BTIF probe). The consys report has no table in mode 0: `EMI MPU: emi_mpu=0; ATF SMC enabled; DRAM 0x40000000-0x7fffffff`, `EMI MPU +0x004: no set yet (read only right before a set)`, `EMI MPU table skipped: emi_mpu=0 issues no SMC on its own (emi_mpu_state reads it on request)`, `CEN_EMI violation status (read, not cleared): MPUS 0x00000000 ...: no violation latched`, `EMI MPU violations 0, spurious 0, not cleared 0; IRQ not requested; ...`, and no EMI MISMATCH line. No `violation IRQ` line, no `mtk_emi_mpu` interrupt. The table comes only from `emi_mpu_state`: `emi_mpu 0`, `smc enabled`, `dram 0x40000000-0x7fffffff`, `window 0x77800000-0x779fffff valid`; R07..R20 exactly as in 02 §3 (for example `R18 SA 0x00002200 EA 0x000031ff APC 0x00ba8b60 0x62000000-0x71ffffff D0-7 04550565`); R21, R22, R23 `empty`; R00..R06 recorded (unknown, `empty` expected); `table plausible; consys 0x000000, foreign 0x000000, D2 open outside the window 0x000000`; `+0x004: no set yet (read only right before a set)`; `violations 0, spurious 0, not cleared 0; IRQ not requested; ...`; `violation status now (read, not cleared): MPUS 0x00000000 ...: no violation latched`. | the read hangs (the 0x82000208 assumption is wrong on this unit: power-cycle, stay in mode 0); `smc disabled`; `dram unknown`; no `EMI MPU: DRAM` line, or one without `orig_dram_info agrees` or `absent`; a window that is not `valid`; `table not read` or `UNTRUSTED`; any `FOREIGN` or `D2-open`; R21..R23 not empty after a cold boot; R07..R20 differ from 02 §3; a latched violation in the report or in the state. Mode 0 never clears the status and nothing refuses on it, so this check is by hand. |
| 3. Optional dry run (`preflight_only=1`) | `unload_all`; check that `cat /sys/module/firmware_class/parameters/path` reads `/run/solis-wifi/firmware` (staged by the start in step 1); `modprobe -d /run/solis-modules mtk_wcn_mainline preflight_only=1 emi_mpu=2` (with `emi_mpu=0` the pre-flight reads no table, so the mode is given); `cat $S/preflight_only $S/emi_mpu` (`Y`, `2`); `modprobe -d /run/solis-modules wmt_drv`; `dmesg \| grep -F '[CONSYS preflight]'`; `cat $S/emi_mpu_state`; `rmmod wmt_drv btif mtk_wcn_mainline`; then `systemctl start solis-wifi solis-bt` (mode 0 again) | The report of §10.2 TA3 with no `MISMATCH` line, and its EMI MPU section: `EMI MPU: emi_mpu=2; ATF SMC enabled; DRAM 0x40000000-0x7fffffff`, `EMI MPU +0x004: no set yet (read only right before a set)`, the 24 regions as in step 2, the same verdict, `EMI MPU plan R22 0x77880000-0x779fffff word 0x00b6da28 at the wmt probe: empty, would be programmed and read back (dry run, pre-flight mode writes nothing)`, the same for R21 (`0x77800000-0x7787ffff word 0x00b6da2d at the wmt probe after R22`) and R23 (`0x40000000-0x7fffffff word 0x00000140 at the wmt probe after R22 and R21, and at every CONN power-up`); the CEN_EMI status and `IRQ not requested`. Nothing is programmed. | any `MISMATCH`, `not read` or `REFUSED` (with `orig_dram_info absent` from step 2 the R23 plan reads `REFUSED, no orig_dram_info confirms the DRAM end`, with its MISMATCH: expected then, record it and go on to step 4 only); a decoded violation in the CEN_EMI status line (pre-flight mode does not clear it and nothing refuses on it: read it by hand). |
| 4. Mode 1 | Prerequisite above met. `unload_all`; `setmode 1`; `rm -f /var/lib/solis/wifi/preflight-ok`, so that the start script runs its own pre-flight with `emi_mpu=1` and checks the EMI section once on the device; `systemctl start solis-wifi solis-bt`; `cat /var/lib/solis/wifi/preflight.log`; bring Wi-Fi up and pass traffic; then the captures. Reload test: `unload_all`; `systemctl start solis-wifi solis-bt`; captures again. | `solis-debian: wifi: pre-flight load (...)`, then the start; `preflight-ok` written again, and `preflight.log` holds the report of step 3 with `emi_mpu=1` and the R23 plan `not programmed with this emi_mpu`. `mtk_emi_mpu 10219000.memory-controller: EMI MPU violation IRQ N`, and a `mtk_emi_mpu` line in `/proc/interrupts` with count 0. At the wmt probe `EMI MPU region 22 0x77880000-0x779fffff word 0x00b6da28 programmed and read back (ATF 0)`, then `EMI MPU region 21 0x77800000-0x7787ffff word 0x00b6da2d programmed and read back (ATF 0)`; at each Wi-Fi start `EMI MPU region 21 0x77800000-0x7787ffff word 0x00b6da2d verified, not programmed`. State: R21 `SA 0x00003780 EA 0x00003787 APC 0x00b6da2d 0x77800000-0x7787ffff D0-7 55055555 consys`, R22 `SA 0x00003788 EA 0x0000379f APC 0x00b6da28 0x77880000-0x779fffff D0-7 05055555 consys`, R23 `empty`; verdict `table plausible; consys 0x600000, foreign 0x000000, D2 open outside the window 0x000000`; `R21 sets 1 last 0 ATF 0`, `R22 sets 1 last 0 ATF 0`; `+0x004 0x... (read before the last set)` (record; meaning unknown). At the unload: `EMI MPU region 21 withdrawn at unload`, then `EMI MPU region 22 withdrawn at unload` (R23 is empty: no line for it). After the reload: the region 22 and 21 lines again with `(ATF 0)`, and the state shows `R21 sets 1 last 0 ATF 0` and `R22 sets 1 last 0 ATF 0`. Wi-Fi and Bluetooth work as in mode 0. | any `NOT programmed`, `NOT verified`, `not written`, `NOT withdrawn`, `not programmed`, `reads back`, `ATF returned`, `ATF-locked`, `not trusted`, `region 22 or 21 failed`, `region 23 failed`, `region 21 not verified`, `kept at unload`; any `EMI MPU violation` line; Wi-Fi or Bluetooth fail; `solis-debian: wifi: DISABLED: CONSYS pre-flight MISMATCH, read failure, or incomplete report (emi_mpu: 1; ...)` (the pre-flight refused: Wi-Fi and Bluetooth stay disabled until `setmode 0`, `solis-wifi enable` and `solis-bt enable`). Then `setmode 0` and reboot; for a refused start see below. |
| 5. Mode 2 soak | Only after step 2 read `orig_dram_info agrees` (above). `unload_all`; `setmode 2`; `systemctl start solis-wifi solis-bt`; then a soak whose length the owner sets: Wi-Fi traffic with a checksum-verified transfer, several `systemctl restart solis-wifi` cycles, Bluetooth on and off, AP mode if it is used, eMMC I/O with verification (write a few hundred MiB, `sync`, `echo 3 > /proc/sys/vm/drop_caches`, compare checksums), a USB gadget transfer both ways with checksums. Captures before and after. | At the wmt probe the region 22 and region 21 lines, then right after them `EMI MPU region 23 0x40000000-0x7fffffff word 0x00000140 (D2 forbidden) programmed and read back (ATF 0)`; region 21 `verified, not programmed` at each Wi-Fi start. No `fence not verified`. State: R21, R22, R23 `consys` (R23 `SA 0x00000000 EA 0x00003fff APC 0x00000140 0x40000000-0x7fffffff D0-7 00500000 consys`), verdict `table plausible; consys 0xe00000, foreign 0x000000, D2 open outside the window 0x000000`. After the soak: `violations 0, spurious 0, not cleared 0`, interrupt count 0, no oops, every checksum equal. | any refusal line as in step 4; `fence not verified`, `does not hold the fence`, `do not hold the CONSYS words`, `no orig_dram_info confirms the DRAM end` or `CONN power-up refused`; any `EMI MPU violation` line (below); any oops or checksum difference. Then `setmode 1` or `0`, reboot, report; for a refused start see below. |
| 6. Persistence | Each case starts from mode 2 with Wi-Fi up (step 5) and ends with `setmode 0` before the reset, so that the next boot reads the table without writing it (`cat $S/emi_mpu_state`, and `grep 'EMI MPU' /sys/fs/pstore/console-ramoops-0` for the lines before the reset). (a) Clean reboot: `reboot`. (b) Forced reboot: `systemctl reboot -ff` (no service stop, so CONN is still held at the restart notifier). (c) Emergency restart: `sync; echo b > /proc/sysrq-trigger` (no notifier at all). (d) `systemctl poweroff -ff`, wait, power on. | (a) The services power CONN off (the modules stay loaded), then the restart notifier withdraws: `EMI MPU region 23 withdrawn at restart`, `EMI MPU region 21 withdrawn at restart`, `EMI MPU region 22 withdrawn at restart`, in this order; the next boot reads R21..R23 `empty`. (b) The notifier finds CONN held: `EMI MPU regions kept at restart: CONN is held on`; (c) prints nothing; (d) `EMI MPU regions kept at power-off: CONN is held on`. (b), (c) and (d) measure whether the registers survive: on the next boot R21..R23 are all `empty` (they do not) or all hold this driver's words, as in step 5 (`consys`, verdict `consys 0xe00000`; they do, §10.1 R21). A region kept this way is harmless to the AP and to a rescue boot (prerequisite above). The next opt-in takes it over: with `emi_mpu=2` the plans read `already set, would be set again and read back` (R21, R22) and `already set, would be read back` (R23), the region 22 and 21 lines end in `(ATF 0)`, and no region 23 line follows; with `emi_mpu=1` the R23 plan reads `this driver's words, would be withdrawn`, and `EMI MPU region 23 withdrawn at the wmt probe (emi_mpu=1)` follows the region 21 line. (d) is expected `empty` (I). | a retained region that is not this driver's words, its relaxed state or (21, 22) its interrupted state (`consys interrupted`, §3.8); a refusal when the next opt-in takes them over. |
| 7. Rollback | `unload_all` while mode 1 or 2 is loaded (withdraws, see above), `rm /etc/modprobe.d/solis-emi-mpu.conf`, `systemctl start solis-wifi solis-bt`; or remove the file and `reboot` cleanly, or power off. Reading `emi_mpu_state` afterwards shows R21..R23 `empty`. | the behaviour before these patches | |

**A start refused by the kernel in steps 4 and 5.** If the shim refuses the CONN power-up (`EMI MPU fence not verified
(N): CONN power-up refused`) or the wmt probe failed on region 22 or 21 after a clean report (`EMI MPU region 22 or 21
failed`), or in mode 1 on region 23 (`EMI MPU region 23 failed`), `solis-wifi` logs `DISABLED: unconfirmed power-off
during rollback after: ...` although CONN was never on (existing start-script behaviour, §10.1 R22). Take the kernel
line as the cause, not the rollback reason. Do not use `unload_all` then: `solis-wifi down --unload` latches again.
Recovery: `setmode 0`; `reboot`; `solis-wifi enable`; and `solis-bt enable` if `/var/lib/solis/bt/disabled` exists.

**The D2-opening refusal** (not provoked; step 2 stops before it). If a region outside the window leaves D2 open
while `emi_mpu=2` is set, the report carries `EMI MPU plan R23 ...: REFUSED, D2 open outside the CONSYS window` and,
after `---- end ----`, `MISMATCH: EMI MPU regions
0x... outside the CONSYS window expected to forbid D2 (CONSYS): they override region 23, the fence and every CONN
power-up are refused`; the region rows carry `D2-open`. The wmt probe sets regions 22 and 21, then logs `EMI MPU regions 0x... leave D2 (CONSYS)
open outside the CONSYS window: region 23 cannot fence it` and `EMI MPU region 23 fence not set at probe (-17): CONN
power-ups will be refused`, and every power-up logs `EMI MPU fence not verified (-17): CONN power-up refused`. The
start scripts stop on the report (pre-flight: sticky disable; normal load: a clean failure). With `emi_mpu=1` the same
table gives only the note `EMI MPU regions 0x... outside the CONSYS window do not forbid D2 (CONSYS)` after `---- end
----` and starts normally. Record the rows, go back to `emi_mpu=0`, report.

Mode 0 never sets or withdraws anything; the withdrawals come from unloading or rebooting a module loaded in mode 1 or
2. The rescue images (stage 1 and stage 2 trees) have no shim: they can neither read nor withdraw a region; built from
this series, they keep the window out of RAM.

**Reading a violation line** (modes 1 and 2; in mode 0 only the report and `emi_mpu_state` show a latched status).
The address is physical. Check it against the CONSYS window 0x77800000-0x779fffff and the three AP-side DMA buffers
recorded in step 2 (PDMA, BTIF Tx vFIFO, BTIF Rx vFIFO, from the same module load), and read the master and the domain
decoded in the line. What each result means:
- `domain 2`, address inside one of the three buffers: the AP DMA engine (its PDMA or BTIF channel) reaching its own
  buffer, flagged as D2 whatever the master decodes to. That refutes the inference that no AP-side DMA master is in D2
  (§3.8): `emi_mpu=0` at once; report.
- `domain 2`, address outside the buffers and the window, the CONNSYS master
  (`EMI MPU violation: MPUS 0x... MPUT 0x... MPUT_2ND 0x...: write 0x<address>, master 0x0012 (INFRA, AXI 0x2, CONNSYS), domain 2, region 23`):
  CONSYS outside its window. That is the fence acting (the first observed enforcement) and a firmware access outside
  the window. Record it; drop to `emi_mpu=1` or `0`; report.
- `domain 2`, address outside the buffers, another master, for example `master 0x010a (INFRA, AXI 0x21)` (DMA_EXT),
  `0x000a (INFRA, AXI 0x1)` (MSDC0) or `0x068a (INFRA, AXI 0xd1)` (USB20) in the stock master table: an AP-side master
  in D2, the same refutation: `emi_mpu=0` at once; report.
- `domain 2`, address inside the window: CONSYS blocked from its own memory, against the inference that the lower
  region number decides: `emi_mpu=0` at once; report.
- Any other domain or region: LK's regions also report (for example the AP writing a read-only modem region). Record.

**Known gaps for this plan.**
- The PDMA address is printed only on the first Wi-Fi start of a module load (`solis-wifi` lowers the wlan log level
  after it), and the BTIF addresses only at the BTIF probe: after a reload, take them from the new load.
- The two start-script behaviours of §10.1 R22 (misleading unconfirmed latch after a kernel refusal; `preflight-ok`
  not tied to the kernel) are unchanged; decisions (c) and (d) in §10.4.

**Pass criteria for changing the default to `emi_mpu=2`** (decision (e) in §10.4):
1. The prerequisite: every boot image on the unit logs the `consys@77800000` reservation.
2. Step 2: `orig_dram_info agrees`, plausible table, R07..R20 equal to 02 §3, R21..R23 empty after a cold boot, no
   `FOREIGN`, no `D2-open`, no latched violation; R00..R06 recorded.
3. Step 4: the start script's own pre-flight passes with `emi_mpu=1`. Steps 4 and 5: every set logs `programmed and
   read back (ATF 0)`, the reload too; every Wi-Fi start logs `verified, not programmed`; every withdrawal of a clean
   unload or reboot logs `withdrawn` for each region it holds, with no `kept at` line; no refusal line.
4. Step 5: the soak ends with zero violations and zero spurious interrupts, no oops, equal checksums, and Wi-Fi and
   Bluetooth behave as in mode 0.
5. Step 6 is done, and its result is recorded in §10.1 R21.

Even then the fence is stock parity, not proven enforcement (R4): this series has no canary test, so only an observed
D2 violation would show that the hardware enforces region 23.

### 10.4 Settled and open decisions

(a) and (b) are settled by the code; (c) to (f) are open.

**(a) Settled: region 22 is unlocked, and every tree reserves the window.** Region 22 takes the stock word without the
ATF lock (0x00b6da28). The lock adds nothing against the firmware, since CONSYS cannot issue SMCs; unlocked, region 22
is withdrawn at unload and reboot like 21 and 23, and a reload sets the same values again with ATF 0. The base board
tree carries the 2 MiB `no-map` reservation (patch 0184), so the stage 1, stage 2 and Wi-Fi DTBs all leave
0x77800000-0x779fffff out of RAM. A region kept across a reset therefore never covers memory a rescue kernel uses,
whatever step 6 of §10.3 finds; the cost is 2 MiB of RAM in the rescue stages and rescue DTBs that differ from the
earlier ones (§7.3).

**(b) Settled: the default is `emi_mpu=0`.** Modes 1 and 2 fail closed on register behaviour never read on the device
(§10.1 R22). With 0 an image behaves as before these patches (R4 unchanged) and needs no setting; the trial opts into
1, then 2, through `/etc/modprobe.d` (§10.3). When to change the default is (e).

**(c) Whether `solis-wifi` should tell a refused power-up from an unconfirmed power-off.** Today a Wi-Fi start whose
power-up the kernel refuses (or whose wmt probe failed) is rolled back as if CONN might be on: an unconfirmed record
for the boot and a sticky disable with the reason `unconfirmed power-off during rollback after: ...` (§10.1 R22). That
is the cautious reading, and it needs a reboot and `solis-wifi enable` to recover. The script could instead accept
`WIFI is already power off!` plus CONN and the rails off as a confirmed off when no `WMT turn on WIFI success!` was
seen after the start mark, giving a clean, non-sticky failure. This applies to any refused power-up, not only to the
EMI MPU ones.

**(d) Whether a kernel change should invalidate `/var/lib/solis/wifi/preflight-ok`.** The marker records a passed
pre-flight without the kernel release or build, so with `WIFI_PREFLIGHT=first` an upgraded unit never runs a new
kernel's pre-flight (here: never the EMI dry run) unless someone removes the marker (§10.1 R22). Tying the marker to
the kernel would run one pre-flight after each kernel change, at the cost of one more module load and unload at that
boot and of a sticky disable of Wi-Fi and Bluetooth if the new report fails.

**(e) The default after the trial.** Once the pass criteria of §10.3 are met: change the kernel default to 2, or keep
it at 0 and ship `options mtk_wcn_mainline emi_mpu=2` in the image's `/etc/modprobe.d`, which one unit can override
without a kernel change. Mode 1 is the fallback if region 23 is refused on the device (a `D2-open` region) while
regions 21 and 22 pass.

**(f) Whether a mode-0 load should remove this driver's regions left by an earlier boot.** Mode 0 issues no SMC of its
own, so regions kept across a reset stay until a mode-1 or mode-2 load takes them over and withdraws them, or a reset
clears them (§10.1 R21). This driver never leaves region 23 without 21 and 22, so the case that would matter is an
inherited stock table with region 23 alone, if the registers survive into this boot (§10.3 step 6). Removing regions in
mode 0 would need the table read and the CONN check that mode 0 avoids on purpose, and the same withdrawal order as at
unload.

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
| 15 | 02 §3 (before patches 0184-0195): stock programs "two" regions; the dummy SMC 0x82000208 writes "EMI_MPU+0x004 := 0" through handler 0x5b8c; "ATF's only MPU code is the AMMS handler"; "neither stock region gives CONN anything it would otherwise lack"; "skip in phase 1". 02 §12 item 9: "no region covering 0x77800000" after boot. | The stock kernel also sets region 23 over all DRAM (D2 forbidden) at boot, so stock did confine CONN. 0x82000208 is a read (handler 0x5bbc) whose result stock discards; 0x5b8c serves 0x82000207. ATF also has the three SiP handlers, and its lock is latched before the range check. **Settled**: 02 §0, §2, §3, §7, §9, §10, §12 and §13 corrected; the port programs the regions when `emi_mpu` is 1 or 2 (§3.8). |
| 16 | soc-glue §8, wmt-port-notes §(b), §(j), §(k), §(q) and wlan-port-notes §(f), §(g), §(l), §(r), §(s), §(u), §(w): the EMI MPU shims are inert and region 21 is not programmed | True before patches 0184-0195, and still true with the default `emi_mpu=0`. **Settled**: each place carries a short note pointing to §3.8. |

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
| EMI MPU | 02 §3 (stock, ATF, boot chain); §3.8 (port design); §10.3 (hardware plan) |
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
