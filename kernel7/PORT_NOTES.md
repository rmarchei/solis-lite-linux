# Mainline Linux 7.3.6 on the Skyroam Solis Lite (S018L / MT6739) — port notes

> **Current Status (Revision 24 — LIVE NORMAL-BOOT CUTOVER & GATE 2 PASS):** See §19 (Rev 23 VBUS-gated USB2 peripheral hotplug, live hardware verified) and §20 (Rev 24 LK CCCI modem padding RAM reclaim, Gate 1 `GO` + Gate 2 live normal-boot `+196,480 KiB` reclaim, `808 MiB` LowMem+HighMem RAM stress, and unattended normal reboot verified on `mmcblk0p25`). Current reproducible boot image hashes are in [`SHA256SUMS`](SHA256SUMS) (`73` base patches `0001`–`0073` + `151` Wi-Fi/BT patches in `patches/wifi.series`). The top summary below preserves the historical Revision 18 milestone; §§18–20 document Revisions 19–24 chronologically.

**Status (Revision 18 — Real `MT6357` Hardware Power-Off + Off-State `K_EOSC` RTC Retention LIVE PASS).**
Revision 18 builds on Rev 17A (`patches/0001`–`0053` + `patches/wifi.series` 148 patches, `TREE_SHA`: `base=da065632…`, `wifi=573ccd4e…`) to implement real hardware power-off through the `MT6357` PMIC without disturbing Android's RTC calendar or spare/boot registers:
- **Shared MFD RTC mutex & shutdown IRQ drain (Patch `0050`):** moves the `mt6397-rtc` transaction mutex onto `struct mt6397_chip` (`rtc_lock`) so `mt6357-rtc` and `mt6357-pwrc` serialize staged RTC writes + `WRTGR` + `CBUSY`/`CLR` polls cleanly, and adds `mtk_rtc_shutdown()` calling `disable_irq()` to mask and synchronously drain any threaded alarm IRQ during `device_shutdown()` before `SYS_OFF_MODE_POWER_OFF_PREPARE`.
- **Independent MT6739 `PSCI SYSTEM_OFF` guard (Patch `0051`):** registers a `SYS_OFF_MODE_POWER_OFF` restart fallback (`SYS_OFF_PRIO_HIGH - 1` = `191`, ahead of legacy `pm_power_off = psci_sys_poweroff` at `0`) in `mtk_wdt.c` for `mt6739-wdt`, calling `emergency_restart()` via TOPRGU (priority `192`) even if `mt6357-pwrc` fails probe or is unbound (logging `dev_warn` without failing watchdog probe on registration error).
- **`MT6357` PMIC power-off driver & MFD cell (Patch `0052`):** adds `drivers/power/reset/mt6357-poweroff.c` (`mediatek,mt6357-pwrc`), MFD cell in `mt6397-core.c`, and DT schema in `Documentation/devicetree/bindings/mfd/mediatek,mt6357.yaml`. Runs under `chip->rtc_lock` in blocking `SYS_OFF_MODE_POWER_OFF_PREPARE` (legal for the mutex-locked `pwrap` regmap, after `device_shutdown()` has inhibited BQ25601 CE GPIO26 and unmounted filesystems) following stock `hal_rtc_bbpu_pwdn()`: disables 2-second auto-reboot (`RTC_AL_SEC` bits `8`/`6` cleared, alarm seconds `[5:0]` preserved), enables calibrated off-state embedded `K_EOSC32` (`SCK_TOP_CKPDN_CON0/CLR`, `TOP_CON` bits `1`/`3`, `EOSC_CALI_CON0[7:5]=6`, `DCXO_CW02` bit `0=0`, `RTC_AL_YEA[10:8]=5` preserving alarm year `[6:0]`, keyed `RTC_OSC32CON` `0x1a57`/`0x2b68`/bit `8`), gates unused 32 kHz output (`RTC_CON.F32KOB` bit `5` when `RTC_PDN1[12:8]==0`), clears pending LPSD/SPAR wake (`RTC_BBPU=0x4303`, `RTC_AL_MASK=0x10`, `WRTGR`, poll `!CLR`), enables PMIC shutdown sequencing delay (`TOP_TMA_KEY=0x9ca8` → `PSEQ_ELR8.RG_SDN_DLY_ENB=0` → mandatory relock `0`), reloads `RTC_BBPU`, enforces pre-cut RTC readback postconditions (`AL_SEC` bits `8`/`6` clear, `BBPU` `CBUSY`/`CLR` clear, `OSC32CON` bit `8` set), and cuts rails via a single locked `regmap_write_bits(PPCCTL0, RG_PWRHOLD, 0)`. Any prerequisite, relock, or postcondition failure preserves `RG_PWRHOLD` and defers to the priority-`192` `SYS_OFF_MODE_POWER_OFF` `emergency_restart()` handler (also reached after `1500 ms` if rails survive). Zero writes to `RTC_TC_*`, `RTC_PDN1`/`PDN2`, or `RTC_SPAR0`/`SPAR1`; no personal `MODULE_AUTHOR` embedded in `modules.builtin.modinfo`.
- **DT wiring, exitramfs `poweroff` & verifier (`0053`, `debian-shutdown`, `test.py`, `verify.sh`):** wires `pwrc` under MT6357 in stage 2 (inherited by Wi-Fi) and enables `CONFIG_POWER_RESET_MT6357=y` in `solis.fragment` / `solis_defconfig`; `debian-shutdown` verifies `force_ro=1` readback and bound `mt6357-pwrc` (failing closed if `/proc/device-tree/compatible` is unreadable) before invoking `poweroff -f`, keeping `halt` and dirty teardown on reboot; QEMU `test.py debian` (`debian-4`) verifies real `poweroff` (`solis-shutdown: powering off` → kernel `Power down` → clean exit, `force_ro=1`, `CP_UMOUNT_FLAG`, `fsck.f2fs` clean); tightened `verify.sh:132` FIFO exit-code assertions.
- **Reproducibility & offline audits verified (Rev 18):**
  - All 4 boot images (`SHA256SUMS`) verified byte-identical across 2× `./build.sh` runs (`boot_mainline7_debian_wifi.img` `11,532,288` bytes, `fc65b104…`); `tools/apply_patches.sh` reproduces `TREE_SHA` (`base=da065632…`, `wifi=573ccd4e…`) cleanly across all 201 patches; modular `-Werror` + `modpost` PASS on `mt6357-poweroff.ko`, `rtc-mt6397.ko`, and `mtk_wdt.ko`; 12-case C failure-injection & postcondition harness PASS; `debian/verify.sh` ALL CHECKS PASSED; QEMU `test.py debian` **99/99 PASS**.
  - **Independent pre-flash audits:** unanimous explicit **`GO`** from both **Codex (Round 3)** and **Claude (Round 3)** on exact `boot_mainline7_debian_wifi.img` SHA-256 `fc65b104106095966cba617cf93b042f79222544be38baf8609c03b65e2a5056` (including independent 58-access fault sweeps, ARM BusyBox exitrd fixture tests, and fresh 99/99 QEMU run).
- **Live Rev 18 hardware pass (physical Solis Lite, Option B `recovery` = `mmcblk0p2`):**
  - Flashed `boot_mainline7_debian_wifi.img` (`11,532,288` bytes, `fc65b104…`) to `mmcblk0p2` with exact 5631-block SHA-256 readback and clean `para` (`75d35621…`).
  - **Stage 1 (Boot & binding):** `7.3.6-solis-wifi7`, `systemctl is-system-running` = `running`, `mt6357-pwrc` bound cleanly (`registered MT6357 PWRHOLD power-off handler`), zero fallback warnings, `bq256xx` CE guard inhibited (`CHARGE=off`).
  - **Stage 2 (USB-attached `sudo systemctl poweroff`):** `mt6357-pwrc` passed all three pre-cut RTC postconditions on silicon and cut main rails via `RG_PWRHOLD = 0`; with USB VBUS present (`5.03 V`), PMIC cold-woke into Stock Android offline charging (`KPOC`, USB `0e8d:20ff` HID) and cleared volatile DRAM (`console-ramoops-2` no longer held the prior mainline boot). Waking via power button returned to Stock Android cleanly with `ANDROID_UTC` within `1 s` of host UTC after 1 h 23 m and `/proc/pl_lk` reporting `rtc_boot_check1 powerkey1 = 0xA357, powerkey2 = 0x67D2, without LPD`.
  - **Stage 3 (Battery-only `sudo systemctl poweroff` + 21.5 min off-state soak):** scheduled a 15 s delayed `systemctl poweroff` and unplugged USB; all LEDs went completely dark on schedule and stayed off for **21 min 26 s** with zero self-restart and `BAT_CAP=100%`. Powering back on via the physical power button booted Stock Android cleanly with **`0 s` RTC drift** (`HOST_UTC = ANDROID_UTC = 2026-11-27 07:52:15 UTC`), `/proc/pl_lk` confirming `PONSTS[0xC]=0x1` (`PWRKEY`), `POFFSTS[0xE]=0x80` (`PWRHOLD` clean software cut), `sec = 0x2400` (`BBPU_2SEC_EN` and `BBPU_AUTO_PDN_SEL` cleared vs `0x2540` on reboot), `yea = 0xC52A`, `without LPD`, clean `para` (`75d35621…`), and clean F2FS `/data` mount.
- **Earlier revisions (Rev 12–17A):** Rev 17A passed read-only `TI BQ25601` CE GPIO26 opt-in charging guard + early pinctrl inhibit + `.shutdown` inhibit + `solis-charge` (`4f9463ad…`, `e470d621…`, Patches `0048`–`0049`); Rev 16C passed full `299–1495 MHz` MT6739 DVFS (`CKDIV1` `/1 ↔ /2`, eFuse speed-bin level 1 = `1495 MHz`, 16 OPPs, `schedutil`, `962 MHz` reboot park, `5.0×` linear scaling) + Wi-Fi 802.11w MFP & atomic `wlanoidSetCfg80211Connect` + quiet TX logs (`76fbb7c3…`); Rev 16B passed `546–1105 MHz` cpufreq & passive cooling (`b18af5f6…`, `84a95f41…`); Rev 16A passed MT6739 SoC die thermal sensor (`MTK_THERMAL_V4` + read-only `mtk-efuse`), MT6357 `VSRAM` `0x7f` mask fix, `generic-adc-battery` FULL clamp fix, and 8-LED ring / `solis-powerbtn` (`f74b8b55…`, `2c44720d…`); Rev 15 passed 8 h idle uptime + live battery/charger/VBUS/NTC telemetry + Patch `0173` `iw power_save` fix + clean-clone bootstrap (`38981621…`, `2fda12ed…`); Rev 14 passed live STA/AP (`b674a9ae…`); Patch `0025` (MT6739 stock I2C parity) passed 12/12+ boots; Stages 1–3 passed live in Trials 3–5b.

Flashing and all trials were done by the user and the reviewing agent, not by
me; I have not written anything to the device. For revision 8 the device was not
touched at all, and neither were `dump/` and `wifi7/`.

Work directory: `./kernel7/` (`./kernel6` is a symlink to it, so paths from the
original brief still resolve). `./dump/` was only ever read. The device was only
read from (`solis_adb.py shell`/`pull` of `/proc`, `/sys`, one block-device read
of the `tee1` partition and, after trial 2, of the first 942 KiB of `expdb`);
nothing was written to it.

---

## 1. Deliverables

| Path | What |
| :--- | :--- |
| `boot_mainline7.img` | **Stage 1** boot image, revision 18 (9,725,952 bytes, `7.3.6-solis`). sha256 `d03271d22d0465d9cc5d0b7b1ebbbf460de141b7a0bf9caa16b6b80bd4e45333` |
| `boot_mainline7_stage2.img` | **Stage 2** boot image, revision 18 (9,728,000 bytes, `7.3.6-solis`). sha256 `33d83fecde502b6a3ea7705e009fcddae661b9c04d4f46feae4769a955e2e18b` |
| `boot_mainline7_debian.img` | **Stage 3** Debian boot image (non-Wi-Fi), revision 18 (10,276,864 bytes, `7.3.6-solis`, `-stage2.dtb`). sha256 `9a48c8f346b27033e6185d4b91e3c642bb667db6a05b44131ddc9c411f73a40b` |
| `boot_mainline7_debian_wifi.img` | **Stage 3 Debian + Wi-Fi** boot image, revision 18 (11,532,288 bytes, `7.3.6-solis-wifi7`, `-wifi.dtb`, stage 3 initramfs + concatenated `modules_wifi.cpio.gz` with 6 `.ko` modules, blob-free). sha256 `fc65b104106095966cba617cf93b042f79222544be38baf8609c03b65e2a5056`. **Verified live (Rev 18: real MT6357 `PWRHOLD` + `K_EOSC` hardware power-off, USB→KPOC & 21.5 min battery soak with `0 s` RTC drift + Rev 17A CE guard + Rev 16C DVFS/MFP)** |
| `out/debian/debian.img` | Debian 13.8 armhf root filesystem, 3072 MiB ext4, 187 packages incl. `sudo`, `hostapd`, `rfkill`, `regulatory.db-upstream`, `solis-battery`, `solis-charge`, `solis-powerbtn`, unprivileged `ping`, 0 embedded SSH keys, 0 vendor firmware blobs, 0 global MACs. sha256 `e470d6216744d0ba6e68fe31ee06bc8898865f9b2b9d97e5f0011132e67e1e08` |
| `out/debian/debian.img.gz` | The same, compressed for transfer (95 MiB). sha256 `7f6a19f157d1928397b5a941dd77d1175b25f19147563825daf10ae9636ab45c` |
| `SHA256SUMS` | Hashes of all four boot images, rewritten by every build |
| `SOURCES.sha256`, `SOURCES.urls` | Pinned upstream download manifests for `tools/bootstrap.sh` |
| `patches/0001…0053-*.patch`, `series`, `wifi.series`, `TREE_SHA`, `SHA256SUMS` | Canonical 53 base patches + 148 Wi-Fi series references (`../wifi7/patches/`) on top of pristine 7.3.6; reproduced by `tools/apply_patches.sh` |
| `initramfs/overlay-debian/` | Stage 3 initramfs additions incl. `deb_modules_export()` handover to `/run/solis-modules`, real `poweroff` support in `debian-shutdown`, and loop (`debian.img`) or direct (ext4 `userdata`) root, see section 22 |
| `debian/` | Builder, pinned `mke2fs.conf`, overlay (`solis-wifi`, `solis-battery`, `solis-charge`, `boot-report`, sysctl/profile QoL), offline checks (`verify.sh`), host-side `migrate-to-ext4.sh`, and QEMU tests (`test.py`: 99/99 `debian` + 73/73 `wifi`; `test_direct.py` for direct mode) |
| `config/solis.fragment` | Kernel configuration source (allnoconfig + this = `solis_defconfig`; Wi-Fi kernel adds `solis_wifi.config`) |
| `initramfs/overlay/`, `initramfs/nodes.list` | Init scripts of the bring-up image |
| `build.sh`, `env.sh`, `tools/` | Build, clean-clone bootstrap (`bootstrap.sh`, `apk.lock`, `fetch_apk.sh`, `make_alpine_root.sh`), patch export/apply (`export_patches.sh`, `apply_patches.sh`), and analysis tooling |
| `phase1/` | Everything extracted from the dumps and the live device (gitignored, see §10 for privacy) |
| `logs_trial*/` | Hardware trial captures (gitignored; device data, see §10) |
| `trial_images/` | Historical trial artifacts (gitignored) |
| `config/solis.defaults-off` | Reviewed list of default-on kernel options that are deliberately off (§4.4) |
| `out/merged_stage{1,2}.dtb/.dts`, `out/merged_wifi.dtb/.dts` | Packaged DTB + stock ODM overlay (skipped gracefully if `phase1/stock_odmdtbo_0.dtbo` is absent on clean clones) |
| `src/linux-7.3.6/` | Local kernel git tree (tag `v7.3.6-pristine` + 53 base commits `solis-base-r18` + 148 Wi-Fi commits `solis-wifi-r18`) |

Image name: the brief asked for `boot_mainline6.img`; since the kernel is 7.3.6 the
file is called `boot_mainline7.img`.

### Rebuild

```sh
cd kernel7
./tools/bootstrap.sh                # clean clone: fetch SOURCES, toolchain, host bc, alpine-root, apply_patches.sh
./build.sh                          # both kernels (7.3.6-solis + 7.3.6-solis-wifi7) + 4 boot images + checks
./build.sh defconfig                # same, regenerating solis_defconfig first
debian/build.sh                     # Debian 13.8 image (out/debian/debian.img), no root needed
debian/verify.sh                    # offline checks (incl. blob-free & zero-global-MAC assertions)
../tools/verify-repro.sh            # end-to-end cross-umask / cross-TZ reproducibility check
debian/qemu/test.py debian          # 99/99 Debian + real poweroff + QoL emulator tests
debian/qemu/test.py wifi            # 73/73 Wi-Fi packaging/fail-safe/runtime-firmware emulator tests
debian/qemu/test.py direct          # direct mode: ext4 userdata root, refusals, solis-debian, migration
debian/qemu/test.py all             # full emulator suite (helper.sh, build-kernel.sh, mkdisk.sh first)
```

The build is cross-umask reproducible (`env.sh` enforces `umask 022`, `LC_ALL=C`,
`TZ=UTC`, `LOCALVERSION=`, `PAHOLE=/nonexistent/pahole`, `RUSTC=/nonexistent/rustc`,
`BINDGEN=/nonexistent/bindgen`; `make_initramfs.sh` normalizes overlay modes and uses
`gen_initramfs.sh -u squash -g squash`; `debian/image.sh` uses pinned `mke2fs.conf`,
normalizes overlay modes, and checks for stray xattrs). All 4 boot images and `debian.img`
were verified byte-identical across differing host umasks (`000`, `022`, `077`) and
`TZ`/`LANG` values. In Rev 18, `tools/apply_patches.sh` reproduces `base` tree
`da065632198c57f8e68f3ddd214c0446421f63c6` and `wifi` tree
`573ccd4ebd5c7bd9d8de08c003ab4e1ee25a4022` cleanly from pristine `linux-7.3.6.tar.xz`.

### Inputs (all checksum-verified at download)

| Input | Version | sha256 |
| :--- | :--- | :--- |
| `linux-7.3.6.tar.xz` (cdn.kernel.org) | 7.3.6 | `8183d475a76a0faffa92d6cd500af421f589dfd0300a0f1060bb875e11d45723` |
| kernel.org crosstool, arm-linux-gnueabi | GCC 14.2.0, binutils 2.42 | `11db633415164c2b99b1616b67cdc2ebdbe7a57e19f88734e2104dc8449c2642` |
| kernel.org crosstool, aarch64-linux (unused so far) | GCC 14.2.0 | `53deb48c660f1453ca79fa224d44de1145c8c5377d90040934af063d1b726b29` |
| Alpine minirootfs armv7 | 3.24.4 | `2054061dafea7fe4cd38015701ee77119e780dd0382d0c32fad56986fe31b699` |
| Alpine `busybox-extras` (telnetd, udhcpd, httpd) | 1.37.0-r31 | `6ca5c2ba1e828c402fa5f0154773e368a8e34b452c979e74d12547a848a0ab71` (index RSA signature + control/data hashes checked with `tools/apk_verify.py`) |
| `bc` (host tool the kernel build needs) | 7.0.3 | `91eb74caed0ee6655b669711a4f350c25579778694df248e28363318e03c7fc4` |

No system packages were installed; `dtc`/`fdtoverlay` come from the kernel tree.

---

## 2. Kernel version and architecture

**Version.** Target is Linux **7.3.6** as requested. Note that kernel.org's
`releases.json` (2026-11-24) lists 7.3.6 as `stable`, not `longterm`; the longterm
series are 6.18.y and 6.12.y. Nothing in the port depends on 7.3-only features
that I know of, but it was only built against 7.3.6. There is no MT6739 support of
any kind in 7.3.6 (`grep -r mt6739` over the tree is empty).

**Architecture: the images are 32-bit ARM (ARMv7, non-LPAE), like the vendor
kernel.** Both are supported by this device's boot chain, established by
disassembly (§3.2, §3.3):

| | 32-bit `zImage` (what is built) | 64-bit `Image.gz` (not built) |
| :--- | :--- | :--- |
| LK selects it by | third `bootopt=` field `32` | third `bootopt=` field `64` |
| Kernel blob | zImage + DTB directly appended | gzip'ed Image + DTB appended (found by scanning backwards for the FDT magic); LK gunzips it, max 50 MiB |
| Load address | 0x40008000 (factory default) | must have the low 19 bits clear (e.g. 0x40080000), otherwise LK hangs |
| Entry state set by ATF | HYP mode, `r0=0 r1=machtype r2=FDT` | EL2h, `x0=FDT` |
| Exercised by the vendor on this device | **yes, every boot** | never |

Root filesystem compatibility:

| Userspace | With the 32-bit kernel (this port) | With a 64-bit kernel (possible follow-up) |
| :--- | :--- | :--- |
| Alpine `armv7` / `armhf` | yes (the initramfs is Alpine armv7) | yes, through `CONFIG_COMPAT` |
| Debian `armhf` | yes | yes, through `CONFIG_COMPAT` |
| Ubuntu `armhf` | yes | yes, through `CONFIG_COMPAT` |
| Alpine `aarch64`, Debian/Ubuntu `arm64` | **no** | yes |

A 64-bit build would reuse all drivers and the device tree (the DTS would move to
`arch/arm64` and include the `.dtsi`); what is missing is evidence that LK's 64-bit
path and ATF's AArch64 entry actually work on this unit, since the vendor never
uses them. I recommend validating the 32-bit image first.

---

## 3. Phase 1 findings

Addresses of the form `0x4602....` are in `phase1/lk.bin` (LK payload, linked at
0x46000000, Thumb-2, position independent); `tools/lkx.py` disassembles and resolves
its string references. `0xc0......` addresses are in `phase1/stock_Image`
(vendor kernel, `tools/kd`). ATF offsets are for `tools/atfx.py`.

### 3.1 Factory boot image (`dump/boot.img`)

Android boot header **v0**, page size 2048, no MediaTek `0x58881688` sub-headers on
kernel or ramdisk:

| Field | Value |
| :--- | :--- |
| kernel | 0x674b42 bytes → **0x40008000**; ARM zImage (0x664618 bytes) + one appended DTB (0x1052a bytes) |
| ramdisk | 0xf6a57 bytes (gzip cpio) → **0x45000000** |
| second | none (addr 0x40f00000) |
| tags / FDT work area | **0x44000000** |
| cmdline | `bootopt=64S3,32S1,32S1 buildvariant=user` |
| trailer | a MediaTek `cert1` blob after the images; the already-running `work/boot_permissive.img` has none, so the unlocked LK does not need it |

The vendor kernel has `CONFIG_ARM_APPENDED_DTB` off: the appended DTB is there for
LK to find, the kernel receives LK's processed copy in `r2`.

### 3.2 What LK does with a boot image

1. **Addresses.** If kernel/ramdisk/tags addresses equal the built-in defaults
   (they do in the factory image and in ours) nothing special happens. Otherwise LK
   reserves them through `mblock` and ASSERTs if it cannot get exactly those
   (0x46024fac ff.). We keep the factory addresses.
2. **32 vs 64 bit** (`0x46024eb8`): scans the header cmdline for `bootopt=` and
   compares the two characters at offset 18 with `"64"` / `"32"`.
3. **Finding the DTB.** 32-bit: at `kernel + (zImage_end - zImage_start)` using the
   zImage header words at 0x2c/0x28; the FDT magic must be exactly there or LK
   prints "Can't find device tree" and loops forever (0x46025578). 64-bit: last FDT
   magic in the final 512 KiB of the kernel blob.
4. **Size limits.** DTB ≤ 0x80000 ("dtb_size too large"); it is copied to the tags
   address and opened into a 512 KiB buffer.
5. **Overlay merge** (`0x46024c24`). LK loads the `odmdtbo` partition and applies
   it to *our* DTB with libufdt. If the partition cannot be loaded, or the merged
   tree exceeds 512 KiB, it carries on without it. **If `ufdt_apply_overlay()`
   fails, LK hits `ASSERT` (mt_boot.c:407)** — the device does not boot. The stock
   overlay has 57 fragments and refers to 37 labels of the vendor tree, all of which
   must resolve through `/__symbols__` to nodes that have a phandle. See §4.3.
6. **Fixups LK insists on** (`0x46025424` ff.):
   - `/memory`: created if missing; `reg` is written as **16 bytes (2+2 cells)**
     unconditionally → the root node must use `#address-cells = #size-cells = 2`.
   - `/chosen`: must exist; LK ASSERTs if it cannot set `linux,initrd-start` there.
   - `/reserved-memory`: LK adds `mblock-N-<name>` children (ATF, modem, SPM/MCUPM
     firmware, framebuffer, log store), `no-map` where required.
   - `bootargs` is **replaced** by LK's own ~700-byte string (`console=ttyMT0…
     vmalloc=496M slub_debug=OFZPU maxcpus=8 …` + the header cmdline + boot stats);
     what the DTB says is ignored.
7. **Jump** (`0x460253e4` → ARM stub `0x46022478`): for both kernel types
   `smc #0` with `r0 = 0x82000200`, `r1 = entry`, `r2`/`r3` = arguments,
   `r4 = 0` (32-bit) or `1` (64-bit).
8. **Order of the early steps matters for recovery boots.** The DTB load and
   overlay merge above run early in `platform_init` (profile label "early load
   dtb", 0x46002264). To choose between the `boot` and `recovery` partition at
   that point LK only *reads* the RTC recovery mark (`0x4601ecc0`: PMIC register
   0x5b4, bits 5:4 == 01; called from the loader at 0x46024f58). The mark is
   cleared later, in the RTC boot check (function at 0x4601e8ac, label "RTC boot
   check Init" at 0x460026d4; Codex located the clearing write at 0x4601e92c — I
   confirmed the test and the branch to it, not the write itself). So an image
   that makes LK fail *during the merge* is hit again on the next boot, with the
   mark still set. See §7.
9. LK also reads the merged tree for itself early in its own init ("early load
   dtb"): LED nodes, the modem attribute node. Missing LED nodes are handled
   gracefully ("Cannot find LED node from dts"). I did not audit every such
   consumer — see risk R2.

### 3.3 ATF (`tee1` partition, read from the live device)

`v1.3(debug):15527f0`, built Oct 29 2025, MediaTek mt6739 platform. Kernel entry
preparation at `atfx` VA 0x58d0 / 0x5984:

- 32-bit: SPSR `0x1da` = **HYP mode**, ARM state, A/I/F masked; `r0=0, r1=machtype, r2=FDT`.
- 64-bit: reads `ID_AA64PFR0_EL1.EL2`; SPSR `0x3c1 | (mode << 2)` → **EL2h** on this
  CPU; `x0 = FDT`.
- PSCI 0.2 over SMC (vendor DT: `arm,psci-0.2`, `method = "smc"`), used by the
  vendor 32-bit kernel for all four cores.

**PSCI `SYSTEM_RESET` does not work on this firmware.** The handler at `atfx` VA
0xc7a0 consists of two log calls ("MTK System Reset", "MTK System Reset:
operation not handled.") followed by a call to ATF's panic; it writes no
register. A kernel that asks PSCI for a reset therefore hangs in EL3. Trial 1
ran into exactly this (§13); patch 0010 makes the kernel reset through TOPRGU
first. (The firmware reports PSCI v1.0.)

**Secure interrupts.** ATF runs the GIC with two security states (0x37 written
to what, by value and the bit-31 poll after it, is `GICD_CTLR`, at 0xc164) and
registers exactly two FIQs (`request_fiq`, called from `atfx` VA 0xc194 and
0xc1b0): interrupt 171 = SPI 139, the TOPRGU watchdog, and 182 = SPI 150,
`ap_ccif1` in the vendor DT (handler 0xdff4: acknowledges CCIF channels and
returns). Linux can neither see nor mask these. The watchdog handler (0x44d0)
passes the event to the other cores with a secure SGI
(`wdt_notify_other_cores`), and each core ends at the test at 0x43a8: unless a
kernel callback was registered (`MTK_SIP_KERNEL_WDT`; the vendor kernel has the
matching `aee_wdt_atf_entry`, mainline has nothing of the kind) it prints "Receive WDT/SGI while this cpu is in EL1/EL2
initial state, busy loop in ATF" and branches to itself at 0x43b8. **Under a
mainline kernel the first watchdog stage therefore parks all four cores in EL3**
until the second stage resets the SoC. (The busy loop was located by Codex; I
confirmed it and found the two registrations and the SGI fan-out.)

The vendor kernel contains no "cpuxgpt"/system-counter enabling code, so the
13 MHz counter behind the architected timer is started by firmware. CNTFRQ is not
relied upon (the vendor DT passes `clock-frequency = <13000000>`; ours does too).

### 3.4 Watchdog (TOPRGU, 0x10007000)

`mtk_wdt_init` in LK (`0x4600ad98`): timeout **10 s**, mode
`EN | EXTEN | IRQ_EN | AUTO_START | DUAL_MODE` (key 0x22). Right before the jump LK
only **kicks** it (`0x460267a0` → `0x4600ad88`, `RESTART = 0x1971`); the disable
function (`0x4600ad54`) is not called on the normal boot path. **The kernel starts
with the watchdog armed.** In dual mode the first expiry raises an interrupt and
the second one resets, so a kernel that never services it is reset roughly
10–20 s after the jump.

Who services it afterwards:

1. Mainline's `mtk_wdt` (compatible `mediatek,mt6589-wdt`, built in) detects the
   running watchdog, sets its timeout to 31 s and the watchdog core pings it from
   the kernel — but only for **60 s** (`CONFIG_WATCHDOG_OPEN_TIMEOUT=60`).
2. Within that minute `/etc/solis/monitor` opens `/dev/watchdog` and writes to it
   every 2 s; it never writes the "magic close" character, so closing the device
   does not stop the watchdog.
3. If the initramfs never gets that far, or the monitor stalls, nothing services
   the watchdog any more and the device resets. Once user space has opened the
   device the kernel's own worker stops for good (`watchdog_need_worker()`:
   active, and the 31 s timeout does not exceed the hardware maximum), and the
   device can be open only once (`watchdog_open()` returns `-EBUSY`). Up to
   revision 4 this made the death of the monitor unrecoverable, see §13;
   revision 5 lets a respawned monitor take the watchdog over again.
4. `watchdog.stop_on_reboot=0` is on the kernel command line. `mtk_wdt` registers
   `watchdog_stop_on_reboot()` (mtk_wdt.c:445), which would clear the enable bit
   in the reboot notifier; with the override the watchdog keeps running through
   `reboot`, so a restart that hangs still ends in a reset.

**How long after the last service the reset comes.** Revision 2 of these notes
said that opening the device goes through `mtk_wdt_start()` and thereby leaves
LK's dual mode. That was wrong: for a watchdog that is already running and whose
driver has a `.ping`, the core's `watchdog_start()` only pings (watchdog_dev.c),
so `mtk_wdt_start()` is never called on this path and the mode register stays as
LK left it (`IRQ_EN | DUAL_MODE`): first expiry 31 s after the last service
raises the watchdog interrupt, the reset follows at the second expiry.

Trial 1 is consistent with that: the kernel last serviced the watchdog when the
driver probed (0.05 s), panicked at 0.19 s, and the device came back with boot
reason `wdt_by_pass_pwk` after roughly 65 s — two 31 s periods plus the boot
chain. So a hang costs about a minute, not 31 s. Trial 2 fits the same
arithmetic to a few tenths of a second (§13): `LENGTH = 0xf808` is 1984 units of
512 ticks of the 32 kHz clock, nominally 31.0 s, and the reset came 62 s after the monitor's
fourth (possibly fifth) write.

**What the first stage does.** It is not a warning the kernel could act on: the
interrupt is a secure FIQ, and ATF parks all four cores (§3.3). From the first
expiry on — 31 s after the last reload — nothing runs and nothing is logged; the
second expiry is only the reset. Dual mode buys no diagnostics here, just 31 s of
dead time. Revision 5 leaves the mode as LK set it (the reviewer's
recommendation, and it keeps trial 3 comparable with trial 2). Clearing
`DUAL_MODE | IRQ_EN` when the driver takes the watchdog over would turn a missed
service into a plain reset after 31 s.

**What a watchdog reset sets off in the boot chain.** `/proc/pl_lk` of the stock
boot after trial 2 (`logs_trial2/stock_pl_lk_after_reset.txt`) shows LK's
"kedump mini" reporting `last is full pmic reset!`, `found content in expdb`, and
reading `SYS_PSTORE_RAW` (0xe0000 bytes) and `SYS_RAMCONSOLE_RAW` back **from the
`expdb` partition**; the host saw the preloader twice (15:00:44 and 15:00:50)
before Android came up. So after a watchdog reset the vendor bootloader saves the
pstore area to `expdb`, forces a full PMIC reset and restores the area on the
boot after that. I have only the log of that second boot; that the first one
wrote the dump is inferred from the three facts just quoted. Consequences:

- This is how `console-ramoops-2` survives, and it means **every trial that ends
  in a watchdog reset makes the vendor LK write to `expdb`** (its crash-dump
  partition; stock Android's own watchdog resets do the same). Nothing of ours
  writes there.
- After the full reset the RGU registers are back at their defaults
  (`MODE 0x4D`, `LENGTH 0xFFE0`, `STA 0`), so the reset cause is no longer in
  TOPRGU; the preloader reports `g_rgu_status 0x800` and LK the boot reason
  `wdt_by_pass_pwk`.
- Nothing about where the cores were survives. LK only restores pstore and its
  2 KiB RAM-console header; ATF's log of the previous boot is not exposed by the
  stock kernel (`/proc/atf_log/atf_log` returned nothing, there is no
  `/dev/mem`), and the first 942 KiB of `expdb` read as zeros.

**Restart order.** The kernel's own restart did nothing in trial 1: PSCI's
restart handler (priority 129) ran before the TOPRGU one (128) and never came
back (§3.3). With patch 0010 the TOPRGU handler has priority 192 on MT6739;
`mtk_wdt_restart()` clears `IRQ_EN` and writes the software-reset key, which
should reset at once. That path has not been exercised on hardware yet; if it
does not work the watchdog fallback above still applies.

### 3.5 Physical memory map

1 GiB at 0x40000000. LK sets `/memory` to the full range and describes the holes.
From the live device tree and `/proc/iomem`:

| Range | Size | Owner | In our DT |
| :--- | :--- | :--- | :--- |
| 0x40008000 … | 5.8 MiB loaded, 12.0 MiB decompressed (+bss) | kernel | — |
| 0x44000000 – 0x4407ffff | 512 KiB | FDT work area (tags address) | passed in `r2` |
| 0x44400000 – 0x4440ffff | 64 KiB | vendor `ram_console` | static, `no-map` |
| 0x44410000 – 0x4449efff | 572 KiB | vendor pstore: 79 oops records, console 1 | static, `no-map` |
| 0x4449f000 – 0x444defff | 256 KiB | vendor pstore console 2 = **mainline `ramoops`** | static, `ramoops` |
| 0x444df000 – 0x444effff | 68 KiB | vendor pstore: ftrace, pmsg | static, `no-map` |
| 0x444f0000 – 0x444fffff | 64 KiB | vendor mini ram dump | static, `no-map` |
| 0x44600000 – 0x4463ffff | 256 KiB | ATF | added by LK, `no-map` |
| 0x45000000 – 0x45318a1f | 3.1 MiB | initramfs (must end below 0x46000000) | `linux,initrd-*` by LK |
| 0x46000000 – 0x463fffff | 4 MiB | LK while it runs (free afterwards) | — |
| 0x62000000 – 0x71ffffff | 256 MiB | modem (`mblock-8-ccci`, mapped) | added by LK |
| 0x72000000, 0x76000000 | 1 MiB, 12 MiB | modem, `no-map` | added by LK |
| 0x77ab0000 – 0x77ffffff | 5.3 MiB | MCUPM, SPM firmware, framebuffer, `no-map` | added by LK |
| 0x7fe00000 – 0x7fe3ffff | 256 KiB | ATF log, `no-map` | added by LK |
| 0x7ff80000 – 0x7fffffff | 512 KiB | LK log store | added by LK |

The 256 MiB modem block is reserved but mapped; mainline will keep it reserved, so
about 650 MiB are usable until that is handled (there is no modem driver that
would need it).

Observed in trial 1 (a `recovery` boot): LK added no modem (`ccci`) reservations
at all — it does not load the modem in recovery mode — and the kernel reported
`Memory: 1012448K/1048576K available`. On a boot from the `boot` partition the
modem blocks above are expected to be present.

The vendor tree's `consys-reserve-memory` (2 MiB, 2 MiB aligned, `no-map`,
allocated dynamically by the vendor kernel for the MT6625 connectivity firmware:
the 0x77800000 hole in the live `/proc/iomem`) is reproduced statically. The Wi-Fi
series' patch 0184 adds `consys@77800000` to the base board tree, so every stage,
the rescue images included, leaves 0x77800000-0x779fffff out of RAM.

### 3.6 pstore / ramoops

**Correction (revision 2).** The first version of these notes assumed the vendor
ramoops used the upstream 4.4 zone layout and gave mainline the whole
0x44410000 + 0xe0000 range. Both halves were wrong, as the Codex audit found; I
re-checked it in the vendor binary (`ramoops_probe` @0xc0388340, four
`ramoops_init_prz` calls; `ramoops_pstore_read` @0xc0387dd4):

| Zone (vendor 4.4.95) | Address | Size | File under the vendor kernel |
| :--- | :--- | :--- | :--- |
| oops records | 0x44410000 | 79 × 4 KiB | `dmesg-ramoops-N` |
| console 1 (kernel log) | 0x4445f000 | 256 KiB | `console-ramoops` |
| console 2 (MediaTek addition, record id 2) | 0x4449f000 | 256 KiB | `console-ramoops-2` |
| ftrace | 0x444df000 | 4 KiB | `ftrace-ramoops-0` |
| pmsg | 0x444e0000 | 64 KiB | `pmsg-ramoops-0` |

(live module parameters: `mem_address=0x44410000 mem_size=0xe0000
record_size=0x1000 console_size=0x40000 ftrace_size=0x1000 pmsg_size=0x10000
ecc=0`.) Mainline 7.3.6 lays a region out as records, one console, **pmsg, then
ftrace**, so given the same range and sizes it would have put its console where
the vendor's second console is, its pmsg and ftrace at other offsets, and used
the vendor's first console — the vendor kernel's last log — as oops-record space.

What the device tree does now: the whole megabyte 0x44400000–0x444fffff stays
reserved, everything in it `no-map` except one `ramoops` node that is **exactly
the vendor's console 2**: `reg = <0x4449f000 0x40000>`, `console-size = 0x40000`,
record/ftrace/pmsg size 0, no ECC. Same zone address, size and buffer header
(signature `DBGC`, no zone-specific signature on either side).

Consequences:
- After a mainline boot, the vendor kernel shows mainline's console log as
  **`/sys/fs/pstore/console-ramoops-2`**; its own previous log in
  `console-ramoops` is untouched.
- Mainline does not see the vendor kernel log (console 1). Its
  `/sys/fs/pstore/console-ramoops-0` shows whatever was in console 2 before: the
  previous mainline boot, or the few bytes the vendor kernel writes there.
- Mainline stores no separate oops records; an oops is in the console stream.

Survival across resets, observed: the vendor console log currently in pstore was
written by the boot that ended in a PMIC hard reset (button held); it is intact in
structure with about 1.7 % of bytes corrupted (bit flips) — readable. Survival
across a *warm* (watchdog/`reboot`) reset was not measured; it should be at least
as good. Checking this needs one `reboot` of the stock system, which I did not do.

Limit: ramoops registers at `postcore_initcall` and its device appears at
`arch_initcall_sync`; the whole log buffer is replayed into it then. A kernel that
dies earlier (GIC, timer, SMP bring-up, clock registration) leaves **no** trace
in pstore. I looked at adding an earlier RAM console and decided against it for
now: on 32-bit ARM it needs an arch hook after `paging_init`, and a bug in such
code would itself be an undiagnosable boot failure.

### 3.7 ET6034A LED driver (I2C1, 0x23)

No datasheet was found; the map is what the vendor driver does
(`phase1/stock_et6034a_disasm.txt`, `et6034a_probe` @0xc0500af8,
`et6034a_hw_control` @0xc04fffc0, `et6034a_hw_shutdown` @0xc04ffdc0):

| Register | Use |
| :--- | :--- |
| 0x00 | 0x00 = operating, 0x01 = software shutdown |
| 0x01 | 0x3f at init, 0x00 at shutdown (output enable; exact meaning unknown) |
| 0x02 – 0x09 | brightness of outputs 0–7 |
| 0x0c – 0x12 | brightness of outputs 8–14 |

Output numbers come from the vendor overlay (`et6034a,<name>` nodes, property
`data`): `state_bar7…0` = 0…7, `signal_white` 8, `signal_red` 9, `data_white` 10,
`data_red` 11, `wifi_red` 12, `wifi_white` 13, `state_red` 14. The vendor driver
caps `state_*` at 20/255 and the others at 255; the DT carries the same limits as
`max-brightness`. The vendor never reads the chip, so readability is unknown.

### 3.8 Clocks

Extracted verbatim from the vendor kernel's init tables
(`tools/stock_clk_dump.py` → `phase1/stock_clk_tables.txt`):

| Block | Table @ | Content |
| :--- | :--- | :--- |
| apmixedsys | 0xc0bb0144 | 6 PLLs (mainpll, mfgpll, mmpll, univpll, msdcpll, apll1), 76-byte records |
| topckgen | 0xc0f7d884 / 0xc0f7d894 / 0xc0f7dcf4 | 1 fixed, 40 factors, 24 muxes (set/clr/update style) |
| infracfg_ao | 0xc0f7e054 | 79 gates in 4 set/clr/status register groups |

PLL parameters: CON0/PWR at 0x220/0x22c (main), 0x230 (univ), 0x240 (mfg), 0x250
(msdc), 0x270 (mm), 0x2a0 (apll1); 21-bit PCW with 7 integer bits and post-divider
at CON1[26:24]; apll1 32-bit PCW with 8 integer bits. Live rates for comparison are
in `phase1/live/clk_summary.txt` (mainpll 1092 MHz, univpll 1248 MHz, msdcpll
384 MHz).

Deviations from the vendor driver, on purpose:
- `syspll_d3/d5/d7` have active-high output enables in MAINPLL_CON0[30:28]
  (`clk_fixed_factor_enable` @0xc08b2ad0 ORs the bit in) which the vendor models as
  gated factors; here the apmixedsys probe sets the three bits once and they are
  plain factors.
- PLL handover. The vendor's `prepare` (`mtk_pll_prepare` @0xc08b2128) returns
  at once when `xPLL_PWR_CON0` bit 0 (PWR_ON) is set and never looks at the enable
  bit; mainline's generic `prepare` always runs the power-up sequence, ORing the
  enable mask into a PLL the system is running from. `mt6739_pll_prepare()` reads
  both bits and programs a PLL **only when it is neither powered nor enabled**:

  | PWR_ON | EN | vendor | this driver |
  | :-- | :-- | :--- | :--- |
  | 1 | 1 | leave alone | leave alone (running: mainpll, univpll, …) |
  | 0 | 1 | power up | leave alone (should not exist; it would be outputting) |
  | 1 | 0 | leave alone | leave alone and log a warning — the clock stays off, as under the vendor kernel |
  | 0 | 0 | power up | power up with the vendor sequence and mask |

  The first revision tested only the enable bit; that also never touched a running
  PLL, but it differed from the vendor in the third row.
- `MAINPLL_CON0[30:28]` are set once at probe. They gate the main PLL's /7, /5, /3
  outputs; the vendor flips each bit as its divider gains or loses users, mainline
  factor clocks cannot gate, and a divider left off by the bootloader would be a
  clock that reports a rate but does not tick. It is the vendor's own
  OR-in-one-bit operation on the running PLL and the only write this driver makes
  to a live PLL.
- Eight infra gates that the vendor kernel never
  gates and nothing owns (PMIC wrapper clocks, APXGPT, DVFSRC, device APC, DRAMC)
  and `axi_sel` are marked critical.
- mmsys/imgsys/vencsys/audio/scpsys are not ported.

### 3.9 PMIC wrapper, I2C, MMC, USB — what was checked

- **pwrap (0x1000d000)**: `WACS2_CMD/RDATA/VLDCLR` = 0xc20/0xc24/0xc28, init-done
  bit 21 and FSM field as in mainline (`pwrap_wacs2_hal` @0xc0563034);
  `INT_FLG/CLR` 0xbc/0xc0, `INT1_FLG/CLR` 0xcc/0xd0 (`mt_pmic_wrap_irq`);
  `WDT_UNIT` 0xf0, `WDT_SRC_EN(_1)` 0xf4/0xf8, `TIMER_EN` 0xe8, `INT_EN`/`INT1_EN`
  0xb4/0xc4, `INIT_DONE2` 0xa0 (tail of `pwrap_init`). All identical to mainline's
  **MT8365** table, which the new compatible reuses. The init sequence itself was
  not compared (LK always initialises the wrapper).
- **I2C**: v1 register layout (IO_CONFIG 0x40, SOFTRESET 0x50, DCM 0x54, PATH_DIR
  0x60, CLOCK_DIV 0x70) **plus a low-period timing register at 0x2c**. No mainline
  variant has that combination, so `mediatek,mt6739-i2c` gets its own table. The
  per-register evidence is weaker here than elsewhere (derived from access patterns
  in `__mt_i2c_transfer`/`i2c_set_speed`, not from a clean table).
- **MMC (0x11230000 + pad block 0x11cd0000)**: `MSDC_CFG` clock mode field at bits
  21:20 → 12-bit divider generation; a pad/"top" block exists. Fallback compatible
  `mediatek,mt8183-mmc`. The tuning-related differences between MT6739 and MT8183
  were **not** checked. The controller is therefore disabled in stage 1; stage 2
  enables it limited to 8-bit high speed ≤ 50 MHz with the source clock as the
  bootloader left it.
- **USB**: MUSB at 0x11200000; the PHY code of the vendor kernel uses
  `0x11cc0000 + 0x800 + {0x14,0x18,0x1c,0x20,0x68,0x6c}` with the bit meanings of
  mainline's T-PHY v1 USB2 bank (`usb_phy_recover`). Hence `mediatek,mtk-musb` +
  `mediatek,generic-tphy-v1`.

### 3.10 Pin controller

Done by a delegated agent with the same method; I reviewed its report, not every
table. `tools/stock_pinctrl_dump.py` → `phase1/stock_pinctrl_tables.txt`,
`tools/gen_pinctrl_mt6739.py` generates the driver and can re-verify it
(`--check`, `--check-obj`).

- 169 pins: GPIO0–153 pads, 154–163 mode-only (camera lanes), 164–168 virtual
  (EINT 178–182). Mode: 4 bits/pin at GPIO base + 0x300.
- Register bases, in `reg` order: GPIO 0x10005000, IOCFG 0x10002000/2200/2400/
  2600/2800/2a00/2c00, EINT 0x1000b000 (GIC SPI 167). 192 EINTs.
- Board usage read from the live system (`phase1/live/gpio_state.txt`):

| Function | Pins |
| :--- | :--- |
| I2C1 SDA/SCL (LEDs, charger) | GPIO130/131 |
| UART0 RX/TX | GPIO20/21 |
| eMMC (MSDC0) | GPIO38–49 |
| PMIC interrupt | EINT 182 (internal, no pad) |
| USB ID / DRVVBUS | GPIO1 (EINT1) / GPIO32 |
| SD card detect | GPIO15 |

- Unverified, as flagged by the agent: mainline writes direction/output/pull
  registers read-modify-write where the vendor driver uses separate SET/CLR
  registers (assumed equivalent because MT6765 is laid out the same way); drive
  strength is passed through as a raw field value; nothing was exercised on
  hardware.

### 3.11 MT6357 power key: a mainline bug that matters here

`mtk-pmic-keys` rewrites the PMIC's long-press reset control when it probes. For
MT6357 mainline 7.3.6 uses the MT6397 bit positions (enable bit 6, time bits 9:8,
and an index constant as the home-key mask). The vendor accessors
(`mt6357_upmu_set_rg_pwrkey_rst_en` shift 9, `…_rst_td` shift 12 width 2,
`…_homekey_rst_en` shift 8, all on `TOP_RST_MISC` 0x14c) show the MT6331-style
layout instead. Unpatched, the driver would **clear the real enable bit and switch
off the "hold the button 12–15 s" hardware reset** — the only way to reset this
sealed, battery-backed device when software is stuck. Patch 0005 fixes the table;
the stage-2 DT sets `mediatek,long-press-mode = <1>` and `power-off-time-sec = <0>`,
i.e. the vendor configuration (`CONFIG_ONEKEY_REBOOT_*`, `CONFIG_KPD_PMIC_LPRST_TD=0`).
Stage 1 does not load any PMIC driver.

---

## 4. Phase 2: the port

### 4.1 Patches

| # | Subject | Notes |
| :-- | :--- | :--- |
| 0001 | clk: mediatek: add MT6739 | generated by `tools/gen_clk_mt6739.py` |
| 0002 | pinctrl: mediatek: add MT6739 | generated by `tools/gen_pinctrl_mt6739.py` |
| 0003 | soc: mediatek: pwrap: add MT6739 | reuses MT8365 register table |
| 0004 | i2c: mt65xx: add MT6739 | v1 layout + LTIMING |
| 0005 | Input: mtk-pmic-keys: fix MT6357 long-press reset bits | see §3.11 |
| 0006 | leds: add ET6034A driver | + binding, vendor prefix `etek` |
| 0007 | ARM: mediatek: add MACH_MT6739 | selects GICv3 + architected timer on 32-bit |
| 0008 | ARM: dts: MT6739 + Skyroam Solis Lite | `mt6739.dtsi`, stage 1 and stage 2 DTS |
| 0009 | ARM: configs: solis_defconfig | |
| 0010 | watchdog: mtk_wdt: reset through TOPRGU before PSCI on MT6739 | §3.3, §3.4; added after trial 1 |
| 0011 | watchdog: mtk_wdt: log TOPRGU state around reloads | diagnostics for trial 3 (§4.5); not meant for upstream |
| 0012 | soc: mediatek: pwrap: preserve bootloader config on MT6739 warm handover | checks `INIT_DONE2[0]`, `WACS2_RDATA[21]`, FSM idle; skips cold init & preserves LK regs |
| 0013 | Input: mtk-pmic-keys: enable MT6357 release IRQ and harden reset setup | sets `.key_release_irq = true`, checks debounce read, strict `TOP_RST_MISC` readback |
| 0014 | mmc: block: add `default_ro_main` boot parameter for read-only bring-up | calls `set_disk_ro()` before `add_disk_fwnode()` for main user area |
| 0015 | ARM: dts: mediatek: solis-lite-stage2: add empty `mmc0` pinctrl states | satisfies `mtk-sd` `default`/`state_uhs` lookup without altering LK pad config |
| 0016 | ARM: configs: solis_defconfig: Stage 2 eMMC read-only guard and 64 minors | `CONFIG_MMC_BLOCK_MINORS=64` + `mmcblk.default_ro_main=1` on `CONFIG_CMDLINE` |
| 0017 | watchdog: mtk_wdt: make the reload diagnostics switchable | `ping_log` parameter, on by default; Debian turns the 10 s log line off |
| 0018 | mmc: block: add a write window for the main area | `write_window` attribute; writes outside it are failed in the driver; `force_ro` cannot be cleared without one when `default_ro_main` is set (§14.2) |
| 0019 | ARM: configs: solis_defconfig: options for a Debian/systemd root filesystem | §14.4 |
| 0020 | i2c: mt65xx: fix IRQ mask/clock-gate race and flush MTK clk-gate MMIO writes | revision 13; backported unchanged from the `wifi7` series (commit `78d3bb064683`, both files byte-identical): masks all I2C interrupts and waits for the handler before gating the clock, keeps the clock on across `request_irq`, and reads the gate status back after every clock-gate write. Aimed at the non-NMI-responsive hard lockups seen on the device (`logs_trial5b/boot4-ramoops-2.txt`, "hard LOCKUP on cpu 3"; that log has no backtrace, so the link to this bug is the `wifi7` analysis, not shown here). Not booted |
| 0021 | i2c: mt65xx: disable IRQ across clock-off intervals and quiesce DMA before unmap | revision 13; backported unchanged from the `wifi7` series (commit `b4efc95da0b7`, file byte-identical): the interrupt is requested with `IRQF_NO_AUTOEN` and is enabled only between `clk_bulk_enable()` and `disable_irq()` + `clk_bulk_disable()` of a transfer (balanced on every path of `mtk_i2c_transfer()`); after a timeout or an ACK error the AP_DMA channel is stopped and the controller reset while clocks and mappings are still live, and the bounce buffers are released with `xferred = false`. Not booted |
| 0022 | i2c: mt65xx: poll AP_DMA idle after reset, preserve stuck buffers, handle ARB_LOST | revision 13; backported unchanged from the `wifi7` series (commit `d8247eede5f0`, file byte-identical): before any unmap the AP_DMA enable register must read 0 within 1 ms (`readl_poll_timeout_atomic`), also after a transfer that completed normally; a transfer whose DMA is still active is reset and fails with `-EIO`, and if it stays active after the reset the buffers are deliberately not unmapped or freed. Arbitration loss is now a failed transfer (`-EAGAIN`, no read copy-back). The stock driver does the same two checks (`__mt_i2c_transfer`: enable register read before each start, "DMA hard reset before start"; bounded poll after completion, "complete with DMA still active"), which is the evidence that the enable bit normally clears by itself; if it did not on this SoC, every transfer would fail with `-EIO`, so the first boot must be checked for that. Not booted |
| 0023 | i2c: mt65xx: latch stuck-DMA fault, use adapter-owned DMA buffers, handle isolated ARB_LOST | revision 13; backported unchanged from the `wifi7` series (commit `b55a34c0ff28`, the amended version of its patch 0158; file byte-identical): every transfer now goes through a buffer the adapter allocates itself (`kmalloc`, copy in for writes, copy back for reads that completed), so a buffer kept after a stuck DMA can never be one the caller frees; a stuck AP_DMA latches `dma_fault`, after which the clocks and the bus regulator stay on, every further transfer is refused with `-EIO`, suspend returns `-EBUSY`, and only a reboot clears it; the interrupt handler also completes on arbitration loss alone, instead of leaving the transfer to time out. Zero-length messages are refused: `mt6739_compat` now carries `mt8183_i2c_quirks` (`I2C_AQ_NO_ZERO_LEN`, so the I2C core rejects them and the adapter no longer advertises SMBus quick), and `mtk_i2c_transfer()` and `mtk_i2c_do_transfer()` return `-EOPNOTSUPP` for a zero-length read, write or write-then-read before any AP_DMA setup. Not booted |
| 0024 | i2c: mt65xx: verify AP_DMA idle in probe, resume, and before starting transfers | revision 13; backported unchanged from the `wifi7` series (commit `cb45bdc631c8`, file byte-identical): a helper `mtk_i2c_wait_dma_idle()` (the 1 ms poll of 0022) is now also used in three more places. In `mtk_i2c_probe()`, after the controller reset: if the AP_DMA enable register is still set, the probe fails with `-EIO` and deliberately leaves the clocks enabled. In `mtk_i2c_resume_noirq()`: the fault is latched and the clocks stay on. Before every transfer: if the register is not 0 the controller is reset first, and if it stays set the fault is latched and the transfer fails with `-EIO` (the stock driver's "DMA hard reset before start"). On this board a stuck DMA at probe would mean no I2C1 adapter and therefore no LED controller. Not booted |

All new/changed C files compile without warnings at `W=1`; checkpatch is clean on
the new files. No binding YAML was written for the clock, pinctrl, pwrap and I2C
compatibles (only for the LED chip), and `dtbs_check` was not run — this is a
bring-up tree, not an upstream submission.

### 4.2 Stages

| | Stage 1 (`mt6739-skyroam-solis-lite.dts`) | Stage 2 (`…-stage2.dts`) |
| :--- | :--- | :--- |
| CPU ×4 via PSCI, GICv3, sysirq, arch timer | yes | yes |
| Watchdog, ramoops | yes | yes |
| Clocks | yes | yes |
| UART0 (921600), I2C1 + 15 LEDs | yes | yes |
| USB device (RNDIS + ACM) | yes | yes |
| eMMC controller | **no (node disabled)** | yes, restricted, never mounted |
| pinctrl / GPIO / EINT | no | yes |
| PMIC wrapper, MT6357 power key + RTC | no | yes |
| MT6357 regulators | no (driver not built) | no |
| BQ25601 charger | no (runs on its own) | no |

Stage 1 writes to: the watchdog, clock gates and muxes (set/clear registers, the
main PLL's three divider enables), I2C1, the LED chip, the USB controller and PHY.
It does not touch the eMMC controller or card, the PMIC, the charger or GPIO
registers. Stage 2 is not meant as a first boot.

### 4.3 Device tree and the vendor overlay

Because LK merges the stock ODM overlay into our tree (§3.2), the board DTS has a
`/vendor-overlay-sink` node with 37 empty children and a hand-written
`/__symbols__` that maps the 37 vendor labels onto them. The sink has no
`compatible` and is not under a bus, so the ~1500 lines the overlay adds
(sensors, camera, charger tables, the vendor LED nodes…) never become devices.
The tree is deliberately built without `-@`, so the labels of the real devices
are not offered to the overlay; SoC I2C labels are `soc_i2cN` to stay out of the
vendor namespace.

Checked offline on every build (`tools/mkbootimg_solis.py check`): the stock
overlay applies with `fdtoverlay`, everything it adds ends up under the sink, and
the merged tree is 54 KiB (limit 512 KiB). Caveat: that is libfdt's overlay code,
LK uses an older libufdt; they implement the same format but are different code.

### 4.4 Kernel configuration highlights

- `CONFIG_CMDLINE_FORCE` with
  `console=ttyS0,921600n8 rdinit=/init clk_ignore_unused regulator_ignore_unused watchdog.stop_on_reboot=0 panic=5 oops=panic softlockup_panic=1 workqueue.watchdog_thresh=10 rcupdate.rcu_cpu_stall_timeout=10 loglevel=7 printk.devkmsg=on`.
  LK's replacement bootargs are ignored on purpose. The two `…=10` parameters,
  `CONFIG_HARDLOCKUP_DETECTOR`, `CONFIG_DEFAULT_HUNG_TASK_TIMEOUT=10` and
  `CONFIG_WATCHDOG_SYSFS` are the revision 5 diagnostics (§4.5). No `earlycon` (it would spin
  forever on an unclocked UART).
- `CONFIG_ARM_APPENDED_DTB=n` (LK passes the merged tree), `ARM_PSCI`, `HIGHMEM`,
  `VMSPLIT_3G`, no LPAE, ARM (not Thumb-2) kernel.
- MUSB in PIO-only mode for now; gadget functions through configfs.
- `CONFIG_WATCHDOG_OPEN_TIMEOUT=60` and `watchdog.stop_on_reboot=0` (§3.4).
- No `/dev/mem` (`CONFIG_DEVMEM` off): the image has a passwordless root shell on
  USB. debugfs and sysrq are on — bring-up conveniences, not for a product image.
- **How the configuration is made, and the trap in it.** `solis_defconfig` is
  `allnoconfig` plus `config/solis.fragment`. `allnoconfig` switches off every
  option that has a visible prompt, including ones that default to y, and with
  `CONFIG_EXPERT` that includes basics. That is how `CONFIG_ARM_THUMB` ended up
  off and trial 1 could not execute the (Thumb-2) Alpine binaries. Revision 4
  enables the 34 dropped defaults a normal user space depends on (Thumb, POSIX
  timers, file locking, 32-bit `time_t` syscalls, kuser helpers, the namespaces,
  …; see the block at the top of the fragment). `tools/make_defconfig.sh` now
  builds the same fragment on `alldefconfig` as well and fails the build if any
  other dropped default is not in the reviewed list `config/solis.defaults-off`
  (290 options are dropped at present: hardening that was not in the kernel
  proven in trial 1, VDSO, hotplug/suspend, tracing, VT, other SoCs' drivers, …).
- Any oops or soft lockup panics and reboots after 5 s, so a broken driver sends
  the device back to the bootloader with the log in pstore instead of leaving it
  half alive.

### 4.5 Initramfs behaviour (identical in both images)

Alpine 3.24.4 armv7 minirootfs + `busybox-extras`, 3.1 MiB compressed; busybox
`init` with `/etc/inittab`; scripts in `/etc/solis/`. It never mounts the eMMC.

**Hard reboot deadline.** At **600 s of uptime** the image reboots, whatever
state USB is in (`HARD_DEADLINE_SECS` in `/etc/solis.conf`). A host merely
enumerating or configuring the gadget does not cancel it. The only way to keep the
system up is for a person to run, from a working shell:

```sh
touch /run/stay-up
```

The deadline is measured against `/proc/uptime`, so a respawned monitor does not
restart it. When it fires the monitor stops servicing the watchdog before calling
`reboot -f`, and the watchdog is not stopped by the reboot path (§3.4), so a
reboot that does not happen ends in a watchdog reset. Two failure cases are
closed off explicitly: if the uptime cannot be read or is not a number while the
deadline is armed, that is treated as the deadline having expired; and a
`HARD_DEADLINE_SECS` that is empty or not a number falls back to 600, never to
"no deadline". Every shell prints the deadline when it starts.

| LED | Meaning |
| :--- | :--- |
| `state_bar0` blinking | kernel heartbeat (clocks, I2C and LED driver work). Stops = hang or panic |
| `state_bar1` on | userspace started |
| `state_bar2` on | USB services verified: gadget bound with both functions, `/dev/ttyGS0` present, `usb0` has its address, DHCP server running, telnet and HTTP listening |
| `state_bar3` + `data_white` on | a USB host has configured the gadget |
| `signal_red` short flash every 2 s | reboot deadline armed (goes dark after `touch /run/stay-up`) |

USB: composite gadget `1d6b:0104`, "Skyroam / Solis Lite (mainline Linux
bring-up)", RNDIS + CDC ACM. The setup script is idempotent and is retried every
2 s until the controller has registered and everything above checks out; it does
not bind the gadget unless both functions are linked into the configuration.
- Serial: a root shell on the ACM port (`/dev/ttyACM*` on a Linux host).
- Network: device 172.16.42.1, host gets 172.16.42.2 by DHCP; `telnet 172.16.42.1`
  is a passwordless root shell, `http://172.16.42.1/dmesg.txt` is the kernel log.
  These are open to whatever is on the USB link — acceptable for bring-up only.
- `/run/pstore-prev/` holds a copy of what was in this kernel's pstore zone at boot.

**Watchdog servicing and diagnostics (revision 5).** Everything below goes to
the kernel log and so to pstore.

- `/etc/solis/monitor` — same duties as before (watchdog every 2 s, deadline,
  gadget, LEDs, log snapshot). New: it prints
  `monitor[pid]: n=… up=… pet=… ok=… fail=… late=… udc=… irq i2c=… musb=…` for
  its first eight loops, then every 10 s, and at once when a watchdog write
  fails or a loop comes round 5 s or more late. `pet` is the real exit status of
  the write (it used to be discarded). It logs before and after every LED write,
  the arming of the deadline LED and the first three log snapshots, so a step
  that never returns leaves its opening line as the last one. It opens the
  watchdog with `command exec`, which does not kill the script on failure,
  retries on every loop, counts its own starts, and closes the watchdog
  descriptor for the gadget script, the daemons and even its `sleep`.
- `/etc/solis/probe` — new, independent of the monitor, touches neither the
  watchdog nor LEDs nor USB. Every 10 s:
  `probe[pid]: up=… monitor n/up='…' age=… wdt=… load=… irq/cpu timer=a/b/c/d
  resched=… i2c=… musb=… uart=… usb0 rx/tx=…` — per-CPU interrupt counts (the
  heartbeat LED keeps I2C busy, so a count that stands still marks a dead device
  or a dead CPU) and the RNDIS packet counters. If the monitor's heartbeat file
  is 6 s old it prints `MONITOR STALLED`, the monitor's state, wait channel,
  last CPU, kernel stack and children, each CPU's current task, and asks the
  kernel for blocked tasks and per-CPU backtraces (SysRq `w` and `l`), at most
  twice.
- Kernel: patch 0011 prints the inherited `MODE/LENGTH/STATUS` once, and for the
  first five reloads and then every 10 s who reloaded and the hardware counter at
  0x514 before the reload, right after it and 250 µs later (the watchdog node's
  `reg` now covers 0x1000 so that register is mapped). The hard-lockup detector
  is on (ARM has no NMI, so it is the "buddy" kind: each CPU checks that its
  neighbour's timer interrupt still fires — it catches a core that stops,
  whatever the reason). Hung tasks are reported after 10 s, a stuck workqueue
  after 10 s (`workqueue.watchdog_thresh=10`), an RCU stall after 10 s. All of
  these only print; `softlockup_panic=1` is unchanged from revision 4.

About three extra lines per 10 s, roughly 40 KiB over the 600 s — well inside the
256 KiB console zone (which keeps the newest text if it ever fills).

**Probe report.** `/etc/solis/rc` writes a few `solis-init: report: …` lines to
the kernel log (and so to pstore): I2C adapters and devices with their drivers,
number of LEDs and the heartbeat trigger, UDC name, USB/PHY driver bindings,
deferred probes, watchdog (identity, state, timeout — `CONFIG_WATCHDOG_SYSFS`
is now on; the I2C adapter line used a path that does not exist and is fixed),
interrupt counts, rate and enable counts of the clocks stage 1 uses, memory. Together with the new `leds-et6034a … ET6034A initialised, 15 LEDs
registered` message this is meant to answer from the log alone whether I2C1, the
LED chip and the USB controller came up.

## 5. Verification

Done for revision 5:
- Kernel + both DTBs build with no warnings; changed drivers also at `W=1`.
- Clock and pinctrl tables are generated from the vendor binary, not typed.
- Boot images re-parsed with LK's rules (header, `bootopt`, zImage magic, DTB
  position and size, ramdisk below LK, SHA-1 id, overlay merge, root cells,
  `/chosen`, `/memory`, `/reserved-memory`): all pass for both images. The merged
  trees are kept as `out/merged_stage{1,2}.dts`.
- Init scripts pass `ash -n` under the target busybox (qemu-user). The new
  monitor and probe were also **run** there against a fake clock, a file standing
  in for `/dev/watchdog` and a file standing in for `/proc/sysrq-trigger`:
  normal run, watchdog not openable, late loops, stale monitor heartbeat. That
  exercises the shell logic, not the kernel interfaces.
- The three shell facts the redesign rests on were tested, not assumed: a failed
  `command exec 3> …` leaves the shell running; a daemonised busybox `httpd`
  keeps a descriptor inherited from the shell that started it (the revision 4
  defect, §13); a child started with `3>&-` cannot write to it.
- Clean rebuild reproduces both images bit for bit; the patch series reproduces
  the tree.

Shown on hardware (trial 1 with revision 3, trial 2 with revision 4, §13):
- LK accepts the image, merges the stock overlay into our DTB without asserting,
  and enters the 32-bit kernel; the kernel's reserved-memory list shows LK's
  entries next to ours.
- Decompression, MMU, GICv3, architected timer at 13 MHz, PSCI bring-up of all
  four cores in HYP mode, 1 GiB of memory with highmem.
- `clk-mt6739`: UART baud clock, I2C and USB clocks, main and universal PLL
  rates as the vendor has them.
- UART0, the watchdog driver taking over the running watchdog, ramoops at the
  vendor's second console zone and its readability from stock Android as
  `console-ramoops-2`.
- I2C1 and the ET6034A (15 LEDs registered, heartbeat trigger), MUSB and its PHY
  with no deferred probe, the composite gadget enumerating at high speed, RNDIS
  with DHCP to the host, the init scripts up to the monitor loop.
- The watchdog fallback and the return to stock Android through option B, twice.

Not shown: anything after 2.6 s of uptime; the ACM shell, telnet and HTTP (nobody
got to them in time); the kernel's own restart through TOPRGU (patch 0010 — the
600 s deadline was never reached); whether the LEDs were actually seen to light.

Not done:
- No emulator run. No `qemu-system-arm` is installed and I did not install one.
- No hardware register was read to compare against the new drivers' assumptions
  (the vendor kernel has no `/dev/mem`; its `/proc/clkdbg` needs a write).
- Revision 5 has not been booted.

---

## 6. What trial 3 should look like

Up to 2.6 s trial 2 is the reference (`logs_trial2/console-ramoops-2.txt`):
`state_bar0` heartbeat from 0.05 s, user space at 0.2 s, gadget bound at 0.45 s,
USB services at 0.52 s, host configured within the first second.

New lines to expect in revision 5, in order:

```
mtk-wdt 10007000.watchdog: inherited: mode 0x… length 0x… status 0x… counter 0x…
mtk-wdt 10007000.watchdog: ping #1 by swapper/0[1]: mode … length 0xf808 counter a -> b -> c
solis-init: report: watchdog: mtk-wdt state inactive status 0x… timeout 31s; /dev/watchdog /dev/watchdog0
solis-init: report: irqs: arch_timer …/…/…/… i2c … musb … uart …
solis-init: monitor[N]: start #1, /dev/watchdog opened
mtk-wdt 10007000.watchdog: ping #2 by watchdogd[…] or monitor[N]: …   (up to #5, then one per 10 s)
solis-init: monitor[N]: n=0 up=0 pet=0 ok=1 fail=0 late=0 udc=… irq i2c=… musb=…
solis-init: probe[M]: start
solis-init: probe[M]: up=0 monitor n/up='0 0' age=0 wdt=active load=… irq/cpu timer=… …
solis-init: monitor[N]: led state_bar2 <- 20 ... / done (rc 0)
```

Then `monitor … n=…` every 2 s up to n=7 and every 10 s after, `probe … up=…`
every 10 s, `ping #…` every 10 s. If it stays up: connect (`/dev/ttyACM*` or
`telnet 172.16.42.1`) and `touch /run/stay-up`, or the image reboots at 600 s —
which would be the first test of patch 0010.

A timestamped `ping -D -i 0.5 172.16.42.1` on the host from the moment the
interface appears would record, independently of the device, the second at which
the device stops answering.

How to read the log if the reset happens again:

| What the log shows | Meaning |
| :--- | :--- |
| `monitor … pet=0` and `ping #…` lines continue to the last second, counter values change across each reload | The reload is issued and reaches TOPRGU, and the SoC resets anyway: a hardware/firmware question (compare the three counter values and `mode`) |
| `monitor …` lines continue but `pet=` is not 0, `fail=` counts up | The write to `/dev/watchdog` fails; the status and the absence of `ping` lines show where |
| `monitor …` lines stop; `probe … MONITOR STALLED` follows with a stack | The monitor is blocked. Its last line without a matching `done`, the wait channel and the stack say in what |
| `monitor` and `probe` both stop; later `Watchdog detected hard LOCKUP on cpu N`, `BUG: workqueue lockup`, `task … blocked for more than 10 seconds` or an RCU stall | A core or the kernel underneath stopped. The message names the core; the last `probe` line shows which per-CPU counters had already stopped |
| Everything stops at the same timestamp, no kernel message at all | All cores went at once (the first watchdog stage does exactly that, §3.3) — check against the last `ping` line plus 31 s |
| Nothing goes wrong | Timing-dependent, and the instrumentation moved it. Stay up, collect `dmesg`, repeat |

Earlier failure classes (unchanged):

| Observation | Likely stage | Where to look next |
| :--- | :--- | :--- |
| Nothing, device resets after ~10–30 s | before the watchdog driver, or LK rejected the image | `console-ramoops-2` on the next stock boot; no mainline text there = died before `arch_initcall_sync` or in LK (§3.6) |
| Heartbeat but no USB device, `state_bar2` dark | MUSB/PHY/clock problem | `console-ramoops-2` |
| Heartbeat stops | panic (reboots itself after 5 s) or hang (watchdog reset about a minute later, §3.4) | `console-ramoops-2` |

---

## 7. Flashing — not done, for review

I have executed none of this. Trials 1 and 2 (§13) were run by the user and the
reviewing agent with option B, after backing up `recovery`, `para`, `tee1` and
`tee2`, and both times the device returned to stock Android on its own. The
choice and the go-ahead for each further trial remain yours and the reviewer's.
Stage 2 is still not a candidate.

One side effect to be aware of: a trial that ends in a watchdog reset makes the
vendor bootloader write its crash dump (our pstore zone and its RAM-console
header) to the `expdb` partition and reset once more (§3.4). That is the vendor's
own mechanism and the same thing happens after a stock watchdog reset, but it is
a write to the eMMC that the trial causes. `expdb` was not among the partitions
backed up.

**Option A — `boot` partition:** `mtk.py w boot kernel7/boot_mainline7.img`.
Every boot is then mainline (the image reboots itself every 10 minutes unless
someone creates `/run/stay-up`); getting stock back needs the preloader window
and `mtk.py w boot work/boot_permissive.img` (the currently running rooted image;
`dump/boot.img` is the factory one).

**Option B — `recovery` partition** (recommended by the audit once the fixes are
in and backups exist): the device has a 24 MiB `recovery` partition
(`mmcblk0p2`) that LK loads with the same header code. The stock kernel's
`arch_reset()` calls `rtc_mark_recovery()` for `reboot recovery`, and LK clears
that mark during its RTC boot check (§3.2 item 8; located by Codex, test and
branch confirmed by me). `boot` stays untouched; `reboot recovery` from the rooted
Android starts the test; once LK has got past the RTC check, any later reset —
watchdog, panic, the 600 s deadline, the button — boots stock Android again, with
the mainline log in `/sys/fs/pstore/console-ramoops-2`.

What option B does **not** cover: LK merges the overlay into the `recovery`
image's DTB *before* it clears the mark. If LK rejects our device tree there
(risk R2), the mark is still set, the next boot tries `recovery` again, and the
device loops without ever reaching stock. Getting out then needs the preloader
window and `mtkclient` to write a good `recovery` back — the same tool and
window as option A, but it is not self-recovering in exactly the case where LK is
the problem.

A second, independent way into `recovery` exists and it is **persistent**: LK
also reads the `para` partition and selects recovery when it finds the
`boot-recovery` command there (`0x4602316c`, reached from the early loader via
`0x46005218`; located by Codex, I confirmed the string comparison). Nothing in
this plan writes such a command — `reboot recovery` only sets the RTC mark — but
if one is ever present (Android writes it for some recovery requests, and
normally the recovery system itself clears it), the device keeps booting
`recovery` regardless of the RTC mark until `para` is cleared. With a mainline
image in `recovery` nothing would clear it. Hence `para` belongs in the backup
and should be checked before the test.

Before option B:
1. Back up `recovery` and `para` with `mtkclient` and verify the dumps (they are
   **not** in `./dump/`; neither are `tee1`, `tee2`). Keep the sha256. Check that
   `para` holds no `boot-recovery` command.
2. Know the restore command (`mtk.py w recovery <backup>`) and that the preloader
   is reachable (README step 2).
3. Charge the battery; use a current-limited supply (R7).

Either way the first thing to do after a mainline boot that looks dead is to boot
stock and read `console-ramoops-2`.

## 8. Open risks, most serious first

| # | Risk | Why I think so | Mitigation |
| :-- | :--- | :--- | :--- |
| R0 | **Something stops 6.6–8.6 s after boot and it is not understood.** | Trial 2 (§13): the watchdog was last reloaded then, the host's packets were apparently no longer taken either, the kernel still printed at 31.8 s, and no detector fired. A script-only failure and a core dropping out both fit. | Revision 5 only observes (§4.5, §6). The watchdog returned the device to stock, as designed. Do not move to stage 2 before this is explained. |
| R1 | Everything after the first seconds of user space is untested on hardware. | Trial 2 proved the drivers of stage 1 (§5) but ended at 2.6 s of useful log. The shells, telnet/HTTP, the 600 s deadline and the TOPRGU restart have never run. Revision 5 adds kernel options (hard-lockup detector, watchdog sysfs) and patch 0011 that have not run on the device either. | Option B returned the device to stock by itself in both trials; the log goes to pstore. |
| R2 | LK rejects or mishandles a DTB. | For the stage 1 tree this is now disproved by trial 1: LK merged the overlay and booted. It applies again to any tree that changes what the overlay touches (stage 2 adds nodes but no vendor labels). With option B it remains the one failure that does not fall back to stock (§7). | Keep the sink/`__symbols__` part unchanged; `build.sh` checks the merge on every build. |
| R3 | Early hang leaves no log. | pstore only captures from `arch_initcall_sync` on; no UART without opening the case. Trial 1 got well past that point, so this now matters only if a later change breaks early boot. | Keep the early path as proven in trial 1 (the dropped hardening defaults stay off for that reason). |
| R4 | Clock handover from the bootloader. | A PLL is programmed only if it is neither powered nor enabled (§3.8); the one write to the live main PLL sets its three divider-output enables, which the vendor kernel does at run time. In stage 1 only mainpll and univpll have users. The clock tree state at handover is unknown (it was only seen under the vendor kernel), and gate/mux enables are written for every clock a driver claims. | If stage 1 dies when the first clock consumer probes, look here first; `clk_ignore_unused` keeps everything unclaimed as the bootloader left it. |
| R5 | I2C timing wrong → no LEDs. | The LTIMING/CLOCK_DIV layout is the least solidly evidenced part. | Harmless to hardware; USB still works; visible in the log. |
| R6 | MMC controller differences vs MT8183 (stage 2 only). | Only the divider layout was checked; MSDCPLL would be this driver's first consumer of a PLL that may not be running. | Not in stage 1 at all. In stage 2 restricted and never mounted; a failure costs the eMMC in that image, not data. |
| R7 | Charger left unmanaged; no thermal management. | The vendor driver's periodic register dump in `phase1/live/dmesg.txt` shows `REG00=0x04` (input limit 500 mA), `REG05=0x9f` (40 s charger watchdog), `REG0B=0x11`. With no driver that watchdog expires. Per the audit's reading of TI's BQ25601 datasheet the input current limit is *not* reset by the watchdog, so 500 mA persists; it would only become 2.4 A if the chip re-runs input source detection with PSEL low. I have not re-read the datasheet myself. Charge voltage/current do fall back to chip defaults (lower than the vendor's 4.4 V). `CONFIG_THERMAL` is off and there is no cpufreq. | Use a current-limited supply for the first boots and watch the case temperature; the image idles. |
| R8 | Stage 2: pinctrl RMW assumption, pwrap interrupt masks. | §3.10, §3.9. | Only after stage 1 works; the long-press reset is preserved (§3.11). |
| R9 | 7.3.6 is not a longterm kernel. | kernel.org listing. | Rebase the patches onto 6.18.y if long-term maintenance matters. |

---

## 9. Tools (`kernel7/tools/`)

| Tool | Purpose |
| :--- | :--- |
| `extract_stock.py` | Split `dump/boot.img`, `odmdtbo.img`, `lk.img` into `phase1/` |
| `kallsyms4.py` | Recover the symbol table of the vendor 4.4 Image (49,758 symbols) |
| `kdis.py`, `kd` | Annotated ARM disassembly of the vendor kernel by symbol |
| `lkx.py` | LK: string search with PIC cross references, disassembly, caller search |
| `atfx.py` | Same for the AArch64 ATF image |
| `stock_clk_dump.py`, `gen_clk_mt6739.py` | Clock tables → driver + binding header |
| `stock_pinctrl_dump.py`, `gen_pinctrl_mt6739.py`, `live_gpio_report.py` | Pin tables → driver; live GPIO decode |
| `make_defconfig.sh`, `make_initramfs.sh`, `mkbootimg_solis.py`, `apk_verify.py` | Build pipeline pieces (`make_initramfs.sh debian` builds stage 3's variant) |
| `fetch_apk.sh` | Download Alpine packages named in the signed index, verify them with `apk_verify.py`, unpack (stage 3: `e2fsprogs`, `losetup` and their libraries) |

`tools/venv` holds `capstone` only. An attempt to install `vmlinux-to-elf` from
GitHub was blocked by the session's permission policy; `kallsyms4.py` replaces it.

## 10. Privacy

`phase1/live_fdt.dtb`/`.dts`, `logs_trial1/*`, `logs_trial2/*`, `logs_trial3/*`, `phase1/live/*` (dmesg, pstore copies, `tee1.img`)
and anything derived from the running device contain unit-specific data (the
`atag,devinfo`/`masp` blobs, logs). Treat them like `dump/nvram.img` and
`hwparam.json`: do not publish. The eMMC CID in `phase1/live/mmc0.txt` is truncated.

## 11. Suggested next steps

1. Audit of revision 8. In order of how much depends on it: patch 0018 (new code
   on the eMMC write path), `initramfs/overlay-debian/etc/solis/debian-lib`
   (what gets unlocked and mounted, and the undo path), the f2fs question in
   §14.3/§14.8 S1, then `debian/`.
2. Trial 5a (stage 3 image, no `debian.img`), then 5b (§14.9).
3. Once Debian runs: teach `rtc-mt6397` the stock firmware's year encoding so
   that the RTC can be written safely; turn the hardening options back on
   (§14.4) now that there is an emulator to catch an early-boot regression
   before the device does; a power-off handler; then Wi-Fi from `wifi7/`.
4. Still open from stage 2: regulators and the BQ25601 with the vendor's limits;
   eMMC HS200/HS400; USB DMA and OTG host (ID on GPIO1, VBUS switch on GPIO32);
   cpufreq/thermal.
5. If arm64 userspace is wanted: build the 64-bit variant and test LK's 64-bit path.

## 12. Review log

**Codex Phase 2 audit of revision 1** confirmed the packaging, the nine patches,
the 37 overlay symbols, patch 0005 and the 2,028 pinctrl lookups, and asked for
five fixes. All are in revision 2:

| # | Finding | Change |
| :-- | :--- | :--- |
| 1 | PLL guard tested the enable bit, the vendor tests PWR_ON | Guard reads both and programs a PLL only when neither is set; truth table and the divider-enable rationale in the driver and §3.8 |
| 2 | Vendor ramoops has two consoles and a different zone order than I had assumed; mainline would have used the vendor's kernel-log zone for oops records | `ramoops` is now exactly the vendor's console 2 (0x4449f000, 256 KiB); the rest of the megabyte is reserved `no-map`; §3.6 corrected. I re-derived the vendor layout from `ramoops_probe`/`ramoops_pstore_read` rather than taking it on trust; it matches the audit |
| 3 | Stage 1 probed the eMMC | `mmc0` disabled in stage 1, enabled in stage 2 |
| 4 | Failsafe cancellable by mere USB enumeration; kernel pinged the watchdog forever; one-shot gadget setup; `/dev/mem` | Hard 600 s deadline cancelled only by `touch /run/stay-up`, uptime-based; `WATCHDOG_OPEN_TIMEOUT=60` + userspace servicing that stops at the deadline; idempotent, retried, verified gadget setup; `CONFIG_DEVMEM` off |
| 5 | Stale `out/merged_stage1.dtb`; notes | `build.sh` regenerates the merged trees; §3.2, §3.5, §3.6, §7, §8 updated |

**Codex re-audit of revision 2** passed fixes 1, 2, 3 and 5 and asked for three
more changes. All are in revision 3:

| # | Finding | Change |
| :-- | :--- | :--- |
| 1 | `mtk_wdt` stops the watchdog in the reboot notifier, so a hanging reboot had no fallback; §3.4 wrongly claimed the first open leaves LK's dual mode; `para` can select recovery too | `watchdog.stop_on_reboot=0` in the forced command line; §3.4 corrected (first open only pings, mode and reset bound unverified); `para` BCB path and backup added to §7 |
| 2 | Monitor kept petting if the uptime was unreadable | Empty or non-numeric uptime while the deadline is armed is handled as expiry; additionally a non-numeric `HARD_DEADLINE_SECS` now means 600, not "no deadline" (my addition, same failure class) |
| 3 | Gadget could be bound with a function missing; HTTP not verified | Both config links are required before the UDC is written; readiness also requires the telnet, HTTP and DHCP processes and the telnet and HTTP listeners |

I checked each of the three kernel/LK statements in the sources before acting
(`mtk_wdt.c:445`, `watchdog_start()` in watchdog_dev.c, the string comparison at
0x460231a0); they hold. The uptime and setting validation was run with fake
values under the target busybox shell; the rest of the script logic still has
not been executed.

**Revision 4, after trial 1** (§13):

| # | Trial 1 observation | Change |
| :-- | :--- | :--- |
| 1 | `Failed to execute /init (error -8)`: `CONFIG_ARM_THUMB` off | Enabled, together with 33 other dropped defaults user space relies on; build-time audit of dropped defaults (§4.4) |
| 2 | `usb_phy_generic … dummy supplies not allowed … (id=vbus)` | No change: harmless, and there is nothing a device tree could wire up (§13) |
| 3 | No message from I2C1, the LED driver or MUSB | `dev_info` in `leds-et6034a` on successful probe; probe report from the initramfs (§4.5) |
| 4 | "Rebooting in 5 seconds.." took about 65 s | Root cause is ATF's PSCI `SYSTEM_RESET` stub (§3.3); patch 0010 resets through TOPRGU first. `pd_ignore_unused` (unknown parameter) dropped from the command line |
| 5 | `Machine model: MT6739WW` | None needed: the overlay's `model` replaces ours, which shows LK merged it |

Re-verified after the changes: two consecutive builds give identical images
(`SHA256SUMS`), and `patches/` on the pristine tarball gives the built tree.

**Revision 5, after trial 2** (§13). Codex's diagnosis asked for three things;
all are in, plus what my own reading of the evidence called for:

| # | Request / finding | Change |
| :-- | :--- | :--- |
| a | Map the whole TOPRGU block so the counter at 0x514 can be read | `reg` of `watchdog@10007000` is 0x1000 (patch 0008). I checked the offset in the vendor kernel's `wdt_dump_reg` and in ATF's RGU dump (0x10007514) |
| b | Log `MODE`, `LENGTH` and the counter around the reload | Patch 0011 (§4.5): first five reloads, then every 10 s, with the name and pid of whoever reloads |
| c | `pet()` must not hide the result; sequence, uptime and result in the log; log around the LED writes and the snapshot | Done in the monitor (§4.5) |
| d | (mine) The monitor's watchdog descriptor leaked into the daemons, so a respawned monitor could never reopen the device and died on the attempt | Descriptor closed for children; non-fatal open with retry; start counter |
| e | (mine) Host-side timing says the stall began at 6.6–8.6 s, not at the LED writes, and that USB reception stopped long before the watchdog's first stage — more than a script may be involved | Independent `probe` with per-CPU interrupt and packet counters; hard-lockup detector; hung-task, workqueue and RCU reporting at 10 s |
| f | (mine) Report lines that printed nothing in trial 2 | I2C adapter path fixed; `CONFIG_WATCHDOG_SYSFS` for the watchdog line |

Not changed, deliberately: the watchdog mode (dual stage, as LK leaves it), the
31 s timeout, the 60 s open timeout, the 600 s deadline, every driver.

Re-verified after the changes: clean rebuild gives identical images
(`SHA256SUMS`), and `patches/` on the pristine tarball gives the built tree.

## 13. Hardware trials

### Trial 1 — revision 3 stage 1 image from the `recovery` partition

Done by the user and the reviewing agent: `recovery`, `para`, `tee1`, `tee2`
backed up, `boot_mainline7.img` (sha256 `cd5b32c2…`) written to `recovery`,
`reboot recovery`. The device returned to rooted stock Android by itself; the
mainline log was read there as `console-ramoops-2` and saved to
`logs_trial1/console-ramoops-2.txt` (157 lines, complete from the first line).

What the log shows, with line numbers in that file:

| Lines | Finding |
| :--- | :--- |
| 1–3 | Our kernel (`7.3.6-solis+ … solis@port`), Cortex-A53 r0p4 as ARMv7 |
| 5 | `Machine model: MT6739WW` — the stock overlay's `model`; LK merged the overlay |
| 7–18 | LK's reserved-memory entries (ATF, MCUPM/SPM firmware, framebuffer, log store) and ours; no modem entries in recovery mode |
| 19–23 | PSCI v1.0 through SMC |
| 53–58, 76–78 | GICv3, 256 SPIs, all four redistributors |
| 61–65 | Architected timer at 13.00 MHz |
| 75–83 | Four CPUs, "All CPU(s) started in HYP mode", 1012448K of 1048576K available |
| 92–94 | ramoops console at 0x4449f000 registered at 0.017 s; everything before it was replayed |
| 116–117 | UART0 as ttyS0 with `base_baud = 1625000`, i.e. the 26 MHz `uart_sel` from the new clock driver |
| 133 | The `vbus` warning (below) |
| 135 | `mtk-wdt … Watchdog enabled (timeout=31 sec)` |
| 145–156 | initramfs unpacked; `/init`, `/sbin/init`, `/bin/sh` fail with error -8; panic at 0.185 s |
| 157 | "Rebooting in 5 seconds.." — last line; the reset came about 65 s later |

Answers to the questions raised by the log:

1. **`error -8` (ENOEXEC).** Confirmed. `bin/busybox`, `bin/busybox-extras` and
   `lib/ld-musl-armhf.so.1` all have odd ELF entry points (Thumb);
   `arch/arm/kernel/elf.c` rejects such a binary when `HWCAP_THUMB` is not set,
   and `setup.c` clears that capability when `CONFIG_ARM_THUMB` is off. The option
   was off because of how the configuration is generated (§4.4) — my mistake.
2. **The `vbus` line is not a failure.** `phy-generic.c` asks for an exclusive
   `vbus` regulator and treats "none" as "no VBUS control"
   (`if (PTR_ERR(nop->vbus_draw) == -ENODEV) nop->vbus_draw = NULL`); the
   regulator core prints the warning on the way. The device that prints it,
   `usb_phy_generic.0.auto`, is created by the MUSB glue itself and has no
   device-tree node, so there is no place to attach a supply from the DT. Its
   presence shows that `mtk_musb_probe()` ran at least that far; the later error
   paths of that function print messages (except a failing clock enable), and
   none appeared. Whether a UDC was registered cannot be told from this log —
   nothing prints on success and user space never ran. Trial 2's report answers it.
3. **Silence from I2C1, LEDs, MUSB.** Same reason: these drivers print only on
   error. No error and no I2C timeout (each would cost seconds; the whole boot
   took 0.18 s) is weak evidence that the LED chip acknowledged its 17 setup
   writes, but not proof that the driver bound. Nobody reported the LEDs.
   Probe order is not an issue as far as the log goes: clocks are registered at
   `arch_initcall`, their devices appear at `arch_initcall_sync`, and the UART —
   a consumer of both clock controllers — probed normally.
4. **The 65 s.** After the 5 s panic delay the kernel called its restart
   handlers; the first one, PSCI (priority 129), entered ATF, whose
   `SYSTEM_RESET` handler only logs and panics (§3.3). The TOPRGU handler (128)
   was never reached, and "Reboot failed -- System halted" was never printed
   because the call did not return. The reset came from the hardware watchdog's
   second stage (§3.4). A panic does not go through the reboot notifiers, so
   `watchdog.stop_on_reboot=0` was not what kept the watchdog alive here; it
   matters for an orderly `reboot`.
5. **`MT6739WW`.** Harmless, see above.

### Trial 2 — revision 4 stage 1 image from the `recovery` partition

Done by the user and the reviewing agent, same procedure as trial 1, image
sha256 `29f8a853…` (kept in `trial_images/`). Log:
`logs_trial2/console-ramoops-2.txt`, 177 lines.

What worked, with line numbers in that file:

| Lines | Finding |
| :--- | :--- |
| 80, 82 | Four cores in HYP mode, 1012224K available |
| 135 | `leds-et6034a 1-0023: ET6034A initialised, 15 LEDs registered` at 0.053 s |
| 136 | Watchdog taken over, timeout 31 s |
| 149–152 | `/init` runs (the trial 1 failure is fixed), user space at 0.22 s |
| 155–159 | I2C device bound, UDC `musb-hdrc.1.auto`, MUSB glue and T-PHY bound, no deferred probes |
| 161–169 | Clock report: mainpll 1092 MHz, univpll 1248 MHz, msdcpll off, I2C/USB clocks as intended |
| 174–176 | Gadget bound at 0.447 s, services up at 0.522 s, host configuration seen at 2.552 s |
| 177 | `regulator: Not disabling unused regulators` at 31.805 s — the last line |

Nothing was logged between 2.552 s and 31.805 s, and nothing after. The monitor
of revision 4 only logged on events, so its silence proves nothing either way.

**Timeline.** The device log has no wall-clock time, so I matched it against this
host's kernel log (`logs_trial2/host_kernel_usb.txt`) instead of the 2 s polling
of the monitor:

| Host time | Device time | Event |
| :--- | :--- | :--- |
| 14:59:34.665 | ≥ 0.447 s + connect/reset | host sees a new high-speed device (the gadget was bound, i.e. pulled up, at 0.447 s) |
| 14:59:34.79 | ≤ 2.552 s | host sets the configuration (monitor saw "configured" on its next poll) |
| 14:59:36.89 | | DHCP lease 172.16.42.2 — the device was answering |
| 15:00:11.6 | reset − 31 s | first watchdog stage; from here all cores sit in ATF (§3.3) |
| 15:00:15.89 | | last frame the host could hand to its RNDIS driver; the transmit queue was full |
| 15:00:20.94 | | host: `NETDEV WATCHDOG … transmit queue 0 timed out 5047 ms` |
| 15:00:42.569 | 68.5–70.3 s | USB disconnect: the SoC reset |
| 15:00:44.4, 15:00:50.5 | | preloader twice (LK's dump pass, then the boot after the PMIC reset, §3.4) |
| 15:01:08.4 | | stock Android |

The two USB events bound the device's time zero to 14:59:32.24…34.05, hence the
reset at 68.5–70.3 s of device time. (The relayed estimate of "about 70 s" took
the monitor's 2.552 s line as the moment of enumeration; it is the upper end of
this range.)

**What that says about the watchdog.**

- The reset is 2 × 31 s after the last effective reload (§3.4), so that reload
  happened at **6.5–8.3 s**. The monitor wrote at about 0.42, 2.54, 4.57, 6.59,
  8.62, 10.64 s (first write just before the gadget was bound; second iteration
  logged at 2.552 s; 2.02 s per loop). The fourth write fits; the fifth is 0.3 s
  outside the window, which I would not call excluded.
- So user-space reloads did reach the hardware — for the first four or five
  writes. A watchdog that ignored them would have reset 62 s after the kernel's
  own reload at 0.05 s; the USB events put the reset at 68.5 s at the earliest.
- The monitor did not stop at the LED writes that follow its last message
  (2.55 s): that would have put the reset at 64.6 s or earlier. It ran at least
  two more loops.
- The first stage came at 15:00:11.6 host time. The host's transmit queue was
  already full 4.3 s later; `usbnet` stops it at 58 frames in flight
  (`60 × 1518 / 1558` at high speed). Fifty-eight frames in 4.3 s on an idle
  link is not plausible, so **the device most likely stopped taking RNDIS frames
  well before the first watchdog stage** — which would mean the MUSB interrupt
  was no longer being handled, not just that a shell script hung. This is an
  inference: I do not know how much the host sent (it runs avahi, tailscale and
  NetworkManager on that link; one `curl` was reported). Revision 5 records the
  packet and interrupt counters every 10 s to settle it.

**What stopped at 6.6–8.6 s is not known.** What I can say:

- A failure confined to the monitor is sufficient to explain the reset, because
  of a defect in the revision 4 script: the daemons started from the monitor
  (`udhcpd`, `telnetd`, `httpd`) inherited its open `/dev/watchdog` descriptor
  (confirmed for `httpd` under qemu-user). The device can be opened once, so a
  respawned monitor got `-EBUSY`, and a failed `exec` redirection ends an `ash`
  script. One death of the monitor, for whatever reason, was therefore final,
  and nothing would have been logged. I found nothing in the script that should
  kill or block it at that point, and nothing was different about the fourth or
  fifth loop.
- A core dropping out fits the USB observation better: all device interrupts are
  routed to CPU0, a task that last ran there never runs again, and the other
  cores carry on (the 31.8 s message). None of the detectors in the revision 4
  kernel would have reported it in time: the soft-lockup check needs the stuck
  core's own timer interrupt, there was no hard-lockup detector, the workqueue
  watchdog looks only every 30 s, the hung-task check after 120 s, and an RCU
  stall needs a grace period to be pending.
- ATF is not the cause of the stall itself: its only secure interrupts are the
  watchdog and CCIF1 (§3.3), and the watchdog one cannot have fired before
  31.8 s, because it stops every core.
- MUSB in PIO mode with RNDIS: I found no evidence for or against a wedge. It
  enumerated at high speed and carried DHCP; after that there is no data.

Answers to the questions raised with the log:

1. **Does leaving LK's dual mode work with `WDT_RST_RELOAD`?** Yes as far as
   trial 2 can show: reloads from user space held the watchdog off for the first
   6.6–8.6 s and the reset came exactly two periods later. Stock and mainline
   write the same values (`0x1971` to `+0x08`, `0xf808` to `+0x04`; confirmed in
   the vendor's `mtk_wdt_restart`). What dual mode does do is turn the first
   expiry into a full stop in ATF.
2. **Did the monitor block in `led state_bar3 20`?** No, see above.
3. **Was the silence from ~31–40 s the first-stage FIQ?** From 37.5–39.3 s of
   device time on, yes, entirely. The reason the watchdog was not reloaded
   lies 30 s earlier.

### Trial 3 — revision 5 stage 1 image from the `recovery` partition (LIVE SUCCESS)

Flashed revision 5 `boot_mainline7.img` (`9,431,040` bytes, sha256
`89a0cb7c0c3b5e0bfeb42bcdc08016fc4bcb3887966e7931cb4b737b3d11da70`) to
`recovery` (`mmcblk0p2`), verified exact SHA-256 readback, and ran
`reboot recovery`. Captures saved locally (gitignored) in `logs_trial3/`:
`dmesg_0..5.txt`, `index_0..5.txt`, `host_ping.txt`, `live_clk_summary.txt`.

Verified live over USB RNDIS (`172.16.42.1`) and interactive telnet:

- **Kernel & userspace:** `Linux solis 7.3.6-solis+ #1 SMP 2026-11-24 00:00:00 UTC armv7l Linux`, Alpine `3.24.4`, `load average: 0.00, 0.00, 0.00`.
- **Memory:** `Mem: 994 MiB total, 16 MiB used, 970 MiB free, 958 MiB available` (all 4 Cortex-A53 cores online with `aes pmull sha1 sha2 crc32 neon vfpv4`).
- **Watchdog reloads proven on hardware:** Patch 0011 confirmed `mtk-wdt` `COUNTER@0x10007514` reloads cleanly on every `monitor` write (e.g. `ping #20 by monitor[164]: mode 0x5d length 0xf800 counter 0xe7c9d -> 0xe7c9d -> 0xf81f9`, showing the ~250 µs 32 kHz sync delay before the reloaded count reads back). Fixing the revision 4 `monitor` fd-3 leak / non-fatal open eliminated the ~69 s reset cleanly.
- **I2C1 + ET6034A LEDs:** `i2c-1=i2c-mt65xx`, `1-0023=leds-et6034a`, all 15 LEDs registered and driven smoothly (`i2c=191/0/0/0` IRQs by 41 s, zero errors).
- **USB RNDIS + HTTP + telnet + ACM:** `1d6b:0104` enumerated at high speed, DHCP leased `172.16.42.2/24`, **189/189 consecutive ICMP pings (`0.18–0.36 ms` RTT, 0% loss)** across 95 s of automated watching (`uptime: 131 s`), 6/6 HTTP fetches of `index.txt` + `dmesg.txt` succeeded, live 28.8 KiB `clk_summary` captured over telnet, and `touch /run/stay-up` cancelled the 600 s failsafe deadline cleanly.
- **Next milestone:** Stage 2 audit & trial (`boot_mainline7_stage2.img`: eMMC, pinctrl/GPIO, MT6357 power button & RTC) and optional Wi-Fi integration once `wifi7/` completes review.

### Trial 4 — revision 7 stage 2 image from the `recovery` partition (LIVE SUCCESS)

After Codex's initial Stage 2 audit returned `FIX-FIRST` on Revision 6 (`4c5aa771…`), Revision 7 fixed all four findings (Patches 0012–0016: empty `mmc0` pinctrl dummy states, `mtk-pmic-keys` MT6357 `key_release_irq` + strict `TOP_RST_MISC` readback/error propagation, `mtk-pmic-wrap` MT6739 warm-handover preservation, and `mmcblk.default_ro_main=1` before `add_disk_fwnode()`), rebuilt 2× reproducibly (`boot_mainline7_stage2.img`, `9,433,088` bytes, sha256 `a019680aa41ad0216dedf2289b68b6d6dc01439b069e364a62edcc0ec85f9b07`), and received Codex **`GO`** for Trial #4.

Clean `reboot` from live Stage 1 dropped mainline in **1.0 s** (confirming Patch 0010 TOPRGU fast reset) and returned to rooted stock Android in 21.4 s. After verifying `para` BCB clean (`75d35621…`, all-zero first 64 bytes), flashing `recovery`, and verifying exact SHA-256 readback, `reboot recovery` brought Stage 2 online in 18.0 s. Captures saved locally (gitignored) in `logs_trial4/`: `dmesg_{0,1}.txt`, `index_{0,1}.txt`, `stage2_live_checks.txt`, `stage2_emmc_verify.txt`, `host_ping.txt`.

Verified live over USB RNDIS (`172.16.42.1`):

- **eMMC (`11230000.mmc` / SK Hynix `H8G4a2` 7.28 GiB):** Bound cleanly at **8-bit MMC High-Speed, 48.0 MHz** (`actual clock: 47999984 Hz`, 3.0 V VCC, 1.8 V signaling). Published read-only from birth (`mmcblk0: mmc0:0001 H8G4a2 7.28 GiB (ro)`, `ro=1`, `force_ro=1`). All **34 GPT partitions** (`mmcblk0p1`..`mmcblk0p34`, including `mmcblk0p33` `userdata` at 5.38 GiB) plus `mmcblk0boot0`/`boot1` (`ro=1`) and `mmcblk0rpmb` enumerated cleanly. Read-only DMA integrity verified: reading 9.4 MiB from `/dev/mmcblk0p2` (`recovery`) returned SHA-256 `a019680aa41ad0216dedf2289b68b6d6dc01439b069e364a62edcc0ec85f9b07` — **bit-exact match** to the flashed image.
- **pinctrl / GPIO / EINT (`10005000.pinctrl`):** `gpiochip0: 169 GPIOs, pinctrl_paris` bound cleanly; virtual `gpio-168` wired to `mt-eint 182 Level` for `mt6358-irq`.
- **PMIC wrapper (`1000d000.pwrap`):** Warm handover passed (`INIT_DONE2=0x1`, `WACS2_RDATA=0x80705721`), preserving LK's `WDT_UNIT=0xf`, `WDT_SRC=0xffffffff/ffffffff`, `TIMER_EN=0x1`, `INT_EN=0xffffffff`, `INT1_EN=0xffffffff` (one stale `int1=0x800000` cleared at probe, 0 thereafter).
- **MT6357 power key (`mt6357-keys` / `/dev/input/event0`):** `TOP_RST_MISC (0x14c)` read `0x1225` (LK had `PWRKEY_RST_EN=1`, `RST_TD=1`), updated & verified readback `0x225` (`PWRKEY_RST_EN=1`, `RST_TD=0`, mask `0x3300`). Both press (`mt6358-irq 48`) and release (`mt6358-irq 50`) IRQs registered cleanly. *(Physical short-press down/up check pending user press.)*
- **MT6357 RTC (`mt6357-rtc` / `rtc0`):** Advancing monotonically at 1 Hz across live samples (`3688905213` at 0.06 s → `3688905218` → `3688905221` → `3688905224` → `3688905234` → `3688905323` at 110.01 s). *(Note: reads year `2086` = `2026 + 60` because stock MTK RTC uses a `1968` epoch base vs mainline `mt6397-rtc`'s `1900` base.)*
- **Stability & networking:** 994 MiB RAM (`958 MiB` free), zero deferred probes, **30/30 pings (`0.312 ms` avg, 0% loss)**, watchdog reloading cleanly (`counter 0xe6f2a -> 0xf81fa`).

## 14. Stage 3: Debian from an image file on Android's userdata (revision 11)

**Trial 5a (read-only look on hardware) passed cleanly** with Revision 8 (`logs_trial5a/`); **Trial 5b (live Debian boot) has not yet been run.** Revision 9 incorporated all Codex Revision 8 audit fixes, Trial 5a's real-device F2FS v1.8 findings, a `systemd-shutdown` `/backing` mount-propagation fix caught in QEMU, and a key-free default `solis`/`sudo` USB-only SSH policy (zero personal SSH keys embedded). Revision 10 closed Codex's Revision 9 findings (`rc` hold-file guard, strict `deb_f2fs_clean()`, freestanding `FS_IOC_FIEMAP` verifier `solis-check-extents`, and long-timeout installer verification). Revision 11 tightens `deb_f2fs_clean()` so any same-device `drop all fsynced data` anywhere in the probe interval unconditionally vetoes unlock and any early/duplicate `Mounted`/`check_only`/marker completion is rejected, and checks & `sync`s the durable `OK` status write in `install-debian.sh` — without altering `debian.img`. Nothing in `dump/` or `wifi7/` was touched.

### 14.0 Trial 5a — revision 8 read-only look on real eMMC/userdata (LIVE SUCCESS)

Flashed Revision 8 `boot_mainline7_debian.img` (`639d729e…`) to `recovery`, verified exact SHA-256 readback, verified `para` clean (`75d35621…`), and booted via `reboot recovery`. Captures saved locally in `logs_trial5a/` (`dmesg.txt`, `console-ramoops-2.txt`, `debian-boot.txt`, `index.txt`, `trial5a_live_checks.txt`):

- `mmcblk0p33` identified as `'userdata', f2fs, 5511 MiB, ro=1`; mounted `ro,norecovery` cleanly (`F2FS-fs (mmcblk0p33): Mounted with checkpoint version = 5e612e38`), confirmed `no regular file debian.img on userdata`, unmounted, and fell back cleanly to the rescue system with all 35 `mmcblk*` devices at `ro=1`, `force_ro=1`, and `write_window=none` (zero writes to eMMC).
- Real on-disk F2FS superblock read from `mmcblk0p33`: **F2FS v1.8** (`1020f5f2 0100 0800`), `feature=0x00000000` (no `encrypt`, no `quota`, no optional features, no volume label).
- `reboot` returned cleanly to rooted Stock Android with `/data` untouched and `console-ramoops-2` intact.

### 14.1 What stage 3 is

| Piece | What |
| :--- | :--- |
| `boot_mainline7_debian.img` | Same kernel as stages 1 and 2 (`65e0dd7e289a794be7d9479558889694e7fe6ba11df97f7cc3ec754709836323`, 2× reproducible), the stage 2 device tree, and an initramfs that is the rescue system **plus** `e2fsck`, `losetup`, `solis-check-extents` (zero-libc `FS_IOC_FIEMAP` verifier), and the scripts in `initramfs/overlay-debian/` |
| `out/debian/debian.img` | 3072 MiB ext4 (label `solis-debian`), Debian 13.8 "trixie" armhf, **185 packages** (including `sudo`), ~276 MiB used, **0 embedded SSH keys**, sha256 `3e8775bed166f98cc7d823dd43831d763c589b7dbcda06fa21a724a802c9f88f` (2× from-scratch reproducible). Goes onto Android's userdata as `/data/debian.img` |
| `out/debian/debian.img.gz` | The same image compressed for transfer (94 MiB), sha256 `7b0bb96444fae00ab10ff611b451bdca469693a229d25be6a3d2feec57af3ff3` |
| `boot_mainline7.img` / `boot_mainline7_stage2.img` | Rebuilt with Revision 10 (`0001`–`0019` + `rc` hold-file guard): `b421561603b34659588b2a92b64fe777865ab0152cc44355f23aa5ada6b14e18` / `3b959a37ad956853d8b5110c8a6b6b93b452ad30b03c6748053d5ae8a2e48f10` (both 2× reproducible, `mkbootimg_solis.py check` + ODM overlay PASS) |

**Revision 9 changes since Revision 8 (closing all Codex audit findings + QEMU shutdown fix):**
- **Clean-unmount & roll-forward gate (`debian-lib`, `0017`–`0018`):** the read-only look checks the F2FS checkpoint flags (`CP_UMOUNT_FLAG`, no pending fsync roll-forward data) and refuses to unlock/mount userdata unless cleanly unmounted (never writing to a dirty Android F2FS). `DEB_F2FS_CLEAN=checkpoint` only relaxes missing `CP_UMOUNT_FLAG`, never pending fsync data.
- **Non-sparse image & loop zero-out proof:** refuses sparse `debian.img` in the read-only look; sets `discard_max_bytes=0` on `loop0` (blocking both `REQ_OP_DISCARD` and `REQ_OP_WRITE_ZEROES` in `drivers/block/loop.c:259`).
- **Watchdog safety on slow boot/fsck/shutdown:** initramfs hands watchdog petting to a bounded helper during unlock/mount/`e2fsck -p` (100 s `e2fsck` cap, 150 s hard helper cap so a hung mount resets via watchdog); `debian-shutdown` pets `/dev/watchdog` during take-down with a 90 s hard bound.
- **Synchronous `debian-shutdown` unmount fix:** breaks mount propagation (`mount --make-rprivate` on `/` and `/oldroot`) and unmounts `systemd-shutdown`'s cloned `/backing` mount before `mount --move /oldroot/run/initramfs/backing /backing`, plus a bounded retry loop around `umount /backing` to ride past `loop.c:__loop_clr_fd()` releasing sysfs `backing_file` (`loop.c:1169`) before `fput(filp)` (`loop.c:1209`), guaranteeing synchronous F2FS clean unmount (`CP_UMOUNT_FLAG`) and `force_ro=1` on every orderly reboot.
- **Rescue shell fixes:** `solis-debian attach/detach` holds a monitor lock so `/etc/solis/monitor` preserves `mmcblk0p33` writable while guarding all other partitions; rescue `ttyGS0` `reboot` restarts cleanly without init's kill-all hang.
- **Staged Android installer (`debian/android/install-debian.sh`, `debian/install-on-device.sh`):** stages to `/data/.debian.img.tmp`, verifies free space + exact byte size + full non-sparse block allocation + SHA-256, atomically renames to `/data/debian.img`, re-verifies SHA-256, and recommends graceful `setprop sys.powerctl reboot,recovery` (so Android's `init` cleanly unmounts `/data` before Stage 3 boots).
- **Zero embedded personal SSH keys (`debian/image.sh`, `configure.sh`, `overlay/etc/ssh/sshd_config.d/solis.conf`):** `SOLIS_SSH_PUBKEYS` is strictly opt-in (never scrapes `~/.ssh`); default image ships 0 keys, keeps `root` password locked (`PermitRootLogin prohibit-password`), and provides deterministic user `solis` (`uid/gid 1000`, `sudo` group, default password `solis`) with `PasswordAuthentication yes` restricted strictly to `Match Address 172.16.42.0/24 User solis` (USB gadget network only; `PasswordAuthentication no` globally).

**Revision 10 changes since Revision 9 (closing all 4 Codex Revision 9 audit findings; `debian.img` untouched):**
- **Rescue `rc` hold-file guard (`initramfs/overlay/etc/solis/rc`):** checks `/run/solis-debian.hold` before applying `blockdev --setro` (matching `/etc/solis/monitor`), so an automatic fallback with a still-mounted `/mnt/userdata` never forces `mmcblk0`/`mmcblk0p33` read-only under a live read-write F2FS mount while still locking all 33 other partitions (`ro=1`).
- **Strict ordered `deb_f2fs_clean()` evidence check (`initramfs/overlay-debian/etc/solis/debian-lib`):** fails on `dmesg` errors and requires the ordered Linux 7.3 F2FS `ro,norecovery` sequence (`marker` → `F2FS-fs (<dev>): f2fs_recover_fsync_data: recovery fsync data, check_only: 1` → [optional `drop all fsynced data`] → `F2FS-fs (<dev>): Mounted with checkpoint version =`); missing or out-of-order kernel evidence refuses unlock instead of failing open.
- **Exact `FS_IOC_FIEMAP` full-extent verification (`tools/solis-check-extents.c`, `tools/make_initramfs.sh`, `debian-lib`, `debian/android/install-debian.sh`):** freestanding zero-libc static ARM32 EABI verifier (`out/solis-check-extents`, 3,996 bytes, installed at `/usr/local/bin/solis-check-extents` in the Debian initramfs and pushed to Android by `install-on-device.sh`) verifies every byte `[0, st_size)` is backed by allocated physical extents with no holes, no unwritten prealloc (`FIEMAP_EXTENT_UNWRITTEN`), no `DELALLOC`, and no `UNKNOWN`/`ENCODED` extents — closing the F2FS indirect-node `st_blocks` slack that could hide small holes.
- **Long-timeout & durable Android staging (`solis_adb.py`, `debian/android/install-debian.sh`, `debian/install-on-device.sh`):** adds `--timeout SECS` / `SOLIS_ADB_TIMEOUT_MS` to `solis_adb.py`, records durable `/data/local/tmp/install-debian.status` (`OK <sha256> <bytes>`) after staging + FIEMAP + atomic rename, and verifies both durable status and an independent post-rename `sha256sum /data/debian.img` (`--timeout 900` / `600`) before cleanup.

Android stays what the device boots by default. As with stages 1 and 2 the
boot image goes into the `recovery` partition and `reboot recovery` starts it
once (§7, option B); any reset afterwards is Android again.

**Boot**, each step logged as `solis-init: debian: …` (kernel log, pstore):

1. Wait up to 5 s for `mmcblk0p33`. It must be a partition of `mmcblk0`, its GPT
   name must be `userdata`, no other partition may have that name, and it must
   start with an f2fs superblock. The eMMC is read-only at this point, as in
   stage 2 (`mmcblk.default_ro_main=1`).
2. **Look before unlocking.** Mount it `ro,norecovery` while the block device is
   still read-only. In that state f2fs writes nothing at all: no orphan cleanup
   (`fs/f2fs/checkpoint.c:1020`), no roll-forward (`super.c:5489`), no superblock
   update (`super.c:4709`). Stop here if `.disable-debian` exists, or
   `debian.img` is missing, not a regular file, under 256 MiB, not a multiple of
   4096 bytes, or has no ext4 magic. Unmount.
3. Unlock **only** userdata: give every other partition its own read-only flag
   (`BLKROSET`), declare the write window (patch 0018) as exactly userdata's
   sectors, clear `force_ro`, then verify: `mmcblk0p33` writable, the other 33
   partitions and both boot areas read-only.
4. Mount userdata read-write with
   `noatime,nodiscard,background_gc=off,fastboot`, attach the image to a loop
   device with direct I/O, switch discards off on the loop device, run
   `e2fsck -p` (35 s limit), mount the image, check that it has an executable
   `/sbin/init` and that this kernel can run its binaries.
5. Give Debian a second, **read-only** mount of userdata at `/mnt/userdata`, put
   a small shutdown environment into `/run/initramfs`, take the read-write mount
   out of the tree (it lives on for as long as the loop device holds the image),
   move `/run`, `/sys`, `/dev`, `/proc` over and `switch_root` to `/sbin/init`.
   `/dev/watchdog` is never opened: the kernel services the watchdog for its
   first 60 s (`CONFIG_WATCHDOG_OPEN_TIMEOUT`) and systemd takes it over with
   `RuntimeWatchdogSec=15s`.

**Fallback.** If any step up to and including 4 or the first half of 5 fails,
everything is undone in reverse order — unmount, detach, `force_ro=1`, verified —
and `/init` continues as the rescue system of stage 2, unchanged: USB network
172.16.42.1, telnet, HTTP `dmesg.txt`, 600 s reboot deadline. The reason is in
the kernel log (`debian: NOT booting Debian: …`), at
`http://172.16.42.1/debian-boot.txt`, and `solis-debian status` in the shell.
`solis-debian check|attach|fsck|detach` repeat the steps by hand from there,
without a time limit because the rescue system's monitor services the watchdog.
A failure after the point of no return in step 5 (a mount move or the final exec)
ends `/init`, the kernel panics and reboots after 5 s: Android.

**Shutdown.** Debian's root is a loop device on a file on a filesystem that is
mounted inside that root; nothing running from it can take that apart. systemd
therefore ends by switching into `/run/initramfs` (the dracut convention), where
`shutdown` unmounts the Debian root, detaches the loop device — which releases
the last reference to userdata, so f2fs writes its clean-unmount checkpoint —
waits until f2fs is really gone, verifies `force_ro=1` readback, and reboots —
or, since Revision 18, invokes `poweroff -f` when `poweroff` was requested,
take-down succeeded (`clean=1` including `force_ro=1`), and `mt6357-pwrc` is
bound (`halt` and incomplete take-down continue to reboot rather than leaving a
headless board waiting on the watchdog).

### 14.2 `force_ro`, and what actually keeps the rest of the eMMC read-only

The question was whether clearing `/sys/block/mmcblk0/force_ro` reaches the
partition devices that already exist, and whether it can be confined to
`mmcblk0p33`. From the 7.3.6 sources:

- It reaches them at once. A partition has no read-only state of its own that
  could go stale: `bdev_read_only()` is the partition's `BD_READ_ONLY` flag **or**
  the disk's (`include/linux/blkdev.h:829`), evaluated on every use, and
  `force_ro_store()` flips the disk's (`drivers/mmc/core/block.c:330`).
- It cannot be confined: all 34 partitions are the same disk, so one write to
  `force_ro` makes all of them writable. Only `mmcblk0boot0`/`boot1` are separate
  disks with their own `force_ro` (set at creation, `mmc.c:325`) and stay
  read-only; they are not touched.
- The block layer does not refuse a write request to a read-only device; it
  prints a warning once and lets it through (`bio_check_ro()`,
  `block/blk-core.c:566`). What "read-only" enforces is the ways in: mounting
  read-write (`fs/super.c:1754`), `write()` on the device node
  (`block/fops.c:768`), discard and friends (`block/ioctl.c`). The MMC driver
  itself only refuses a card with its write-protect switch set.

So stage 3 does two things beyond `force_ro=0`:

1. **Per-partition flags**, set before the disk is unlocked, so no other
   partition is writable even for a moment. This covers every partition node.
   It does not cover the whole-disk node `/dev/mmcblk0`, which cannot be
   read-only without making all partitions read-only again.
2. **A write window in the driver** (patch 0018, `write_window` next to
   `force_ro`). Once declared, the MMC block driver fails every write, discard,
   secure-erase and write-zeroes request outside it before the request is
   started, whichever node it came through, and logs the task. It can be
   declared once per boot and not widened or removed. With
   `mmcblk.default_ro_main=1`, `force_ro` refuses to be cleared until a window
   exists, so stages 1 and 2 and the rescue shell cannot unlock the whole eMMC
   with one `echo` any more.

What this does not stop: `MMC_IOC_CMD` ioctls (raw card commands; they bypass
the block layer, need `CAP_SYS_RAWIO`, and no tool that issues them is in either
image), and root deliberately changing things inside userdata.

### 14.3 What is done to keep Android's filesystem as Android left it

The image lives on a filesystem that Android's 4.4 kernel must be able to use
again afterwards. Going by its symbols, the vendor kernel's f2fs is a backport at
roughly the level of Linux 4.14 (it has quota files and inode checksums, not
pinned files or checkpoint disabling). f2fs keeps old on-disk layouts
compatible, so that kernel should understand what 7.3 writes into a filesystem
that has none of the newer features — I could not test that, and the less 7.3
writes there, the less has to be taken on trust:

| Measure | Effect |
| :--- | :--- |
| Read-only look first (step 2) | Without `debian.img`, or with `.disable-debian`, the eMMC is never unlocked and never written: stage 3 then behaves exactly like stage 2 |
| Image fully allocated (written in full under Android, never sparse) | Debian's writes need no block allocation in f2fs |
| Loop device with direct I/O | f2fs overwrites the image's blocks in place (`f2fs_map_blocks()` with `F2FS_GET_BLOCK_DIO` in non-LFS mode); no log-structured rewriting, no double caching |
| Discards off at the loop device; `fstrim.timer` masked | Nothing can punch holes into the image |
| `mke2fs -E lazy_itable_init=0,lazy_journal_init=0` | Nothing left for ext4 to zero on first mount (that would be write-zeroes requests, which f2fs turns into reallocation) |
| `background_gc=off`, `nodiscard`, `noatime` | 7.3 does not move, trim or touch Android's own data |
| `fastboot` | Every fsync of the image becomes a full checkpoint (`need_do_checkpoint()`, `fs/f2fs/file.c:303`). After a crash or watchdog reset the filesystem is at its last checkpoint with **nothing to roll forward** — otherwise the next kernel to replay 7.3's fsync records would be Android's |
| Clean shutdown path | Android normally finds a cleanly unmounted filesystem |
| `/mnt/userdata` read-only in Debian; the read-write mount unreachable | Nothing in Debian modifies Android's files by accident |
| `CONFIG_FS_ENCRYPTION`, `CONFIG_QUOTA` | If Android's `make_f2fs` set the "encrypt" or "quota" feature, a read-write mount is possible at all and the quota files stay consistent |

Residual risk: see S1 in §14.8.

### 14.4 Kernel configuration audit

Already present before this revision (checked in `out/build-arm/.config`):
devtmpfs (+mount), cgroups with memory, pids, cpu, cpuset, io, device, freezer;
all namespaces; inotify, fanotify, signalfd, timerfd, epoll, fhandle; autofs;
tmpfs with POSIX ACLs and xattrs; seccomp with filter; ext4 and f2fs with ACLs;
loop (8 devices); overlayfs, FUSE, squashfs; IPv6, fq_codel, nftables with NAT
and masquerade, iptables-nft compatibility, bridge, veth, tun, WireGuard;
configfs USB gadget with RNDIS/ECM/NCM/ACM.

Added (patch 0019):

| Option | Why |
| :--- | :--- |
| `KCMP`, `CGROUP_BPF`, `CFS_BANDWIDTH` | systemd: fd comparison, device/IP policies on cgroup v2, `CPUQuota=` |
| `CRYPTO_USER_API_HASH`, `CRYPTO_HMAC`, `CRYPTO_SHA256` | listed as required by systemd's README |
| `BPF_UNPRIV_DEFAULT_OFF` | upstream default that the allnoconfig base had dropped; unprivileged BPF was on |
| `EXT4_FS_SECURITY`, `F2FS_FS_SECURITY` | `security.*` xattrs (file capabilities; Android's SELinux labels are kept as they are) |
| `FS_ENCRYPTION`, `QUOTA`, `QFMT_V2` | userdata's possible f2fs features, §14.3 |

Deliberately unchanged: `RTC_SYSTOHC` off (§14.5), `CMDLINE_FORCE` with
`mmcblk.default_ro_main=1`, no `/dev/mem`, no `BINFMT_MISC`, `AUDIT`, `PSI`,
hugetlbfs or tracing (systemd skips the units that want them), no BPF JIT, and
the hardening options that are off since trial 1 (§4.4). The last point matters
more for a system that stays up and gets a network than for the rescue image;
it is listed under next steps.

### 14.5 The Debian image

Built by `debian/build.sh` without root: the official Debian minbase tree for
armhf (the root filesystem Debian's image maintainers publish, pinned by commit
and sha256 in `debian/pins.sh`) is unpacked inside an unprivileged user
namespace (`debian/ns.sh`: the caller is uid 0 there and the `/etc/subuid` range
supplies the other ids), `apt` installs `debian/packages.txt` from the same
snapshot.debian.org timestamp (`20261123T000000Z`) under qemu-user,
`debian/overlay/` and `debian/configure.sh` are applied, timestamps are clamped,
and `mke2fs -d` packs the tree with a fixed UUID, hash seed and time. Docker was
not usable (the user is not in the `docker` group), and neither debootstrap nor
dpkg/apt exist on the host; nothing was installed on it.

| Requirement | How |
| :--- | :--- |
| Hardware watchdog | `/etc/systemd/system.conf.d/solis-watchdog.conf`: `RuntimeWatchdogSec=15s`, `RebootWatchdogSec=30s`. In the watchdog's two-stage mode a hung PID 1 is reset after 2 × 15 s |
| Failsafe | `solis-failsafe.service`, started at `sysinit` and kept through rescue/emergency mode: at 600 s uptime `systemctl reboot` (then forced after 90 s, then SysRq), unless `/run/stay-up` or `/etc/solis/disable-failsafe` exists; `signal_red` flashes while armed |
| USB gadget | `solis-usb-gadget.service`: the rescue system's gadget (`1d6b:0104`, RNDIS + ACM, same MAC addresses and serial). `usb0` is configured by systemd-networkd: 172.16.42.1/24 and its built-in DHCP server leasing 172.16.42.2, announcing no router and no DNS. That replaces `dnsmasq`/`udhcpd`; neither is installed |
| Serial console | udev starts `serial-getty@ttyGS0` when the port appears. It says nothing until the host sends a carriage return — open `/dev/ttyACM0` and press Enter — and then logs root in without a password, as the rescue system does (the internal UART gets the same shell at once). Silent on purpose: see the first finding in §14.7 |
| SSH | `openssh-server` on 172.16.42.1:22 only, `PermitRootLogin prohibit-password`, root password locked, global `PasswordAuthentication no`, `Match Address 172.16.42.0/24 User solis` -> `PasswordAuthentication yes` (default user `solis`, uid/gid 1000, in `sudo` group, default password `solis`), host keys generated on first boot, 0 personal keys embedded by default |
| LEDs | `solis-status.service`: `state_bar1` user space, `state_bar2` USB services ready, `state_bar3` + `data_white` host connected; `state_bar0` remains the kernel's heartbeat |
| Journal | volatile, 16 MiB at most; nothing is logged to the eMMC. `systemd-pstore` is masked so the previous boot's log stays in pstore |
| Flash wear | apt timers, `fstrim`, `e2scrub`, `dpkg-db-backup` masked; `noatime` |
| Uplink | `solis-uplink` routes through the USB host (which must NAT); nothing is routed by default |
| Report | `solis-boot-report.timer`: 45 s after boot, once systemd has finished starting, a `solis-debian: report: …` block goes to the kernel log — system state, failed units, watchdog, which eMMC devices are writable, mounts, USB, failsafe. It is what to read in pstore after a boot nobody could log in to |
| Packages asked for | systemd, udev, iproute2, iputils-ping, openssh-server, curl, ca-certificates, e2fsprogs, f2fs-tools, i2c-tools, evtest, gpiod, sudo, nano, htop, iw, wpasupplicant; plus dbus, libpam-systemd, systemd-timesyncd, systemd-resolved, kmod, netbase, nftables, wireless-regdb, usbutils, less, procps, psmisc, bash-completion, zstd, xz-utils |

**SSH & default credentials (zero personal keys embedded).** The image builder
never reads `~/.ssh` automatically, so built images contain **zero personal SSH
keys** (`out/debian/authorized_keys` is 0 bytes) and are machine-independent
and byte-reproducible. Out of the box, log in over the USB link via
`ssh solis@172.16.42.1` (password `solis`, member of `sudo`) or directly on the
USB serial console (`/dev/ttyACM0`, press Enter for passwordless root shell).
Root password login is locked (`passwd -l root`, `PermitRootLogin
prohibit-password`), and password authentication is disabled globally except for
user `solis` over the USB subnet (`172.16.42.0/24`). Anyone who wants key-based
login baked in can opt in explicitly with `SOLIS_SSH_PUBKEYS="file …" ./build.sh
image`, which installs ordinary public keys (rejecting certificates) for both
`solis` and `root`.

**Clock.** The stock firmware stores the RTC year as `year − 1968`; mainline's
`rtc-mt6397` reads the same field as `year − 1900` and, for values before 1968,
adds the length of its 1900–2027 range (`rtc_device_get_offset()`), which is why
trial 4 read 2086. Written back from mainline, the year would land 68 years
ahead for Android. So: `RTC_SYSTOHC` stays off, the image has no `hwclock`, and
`solis-rtc-clock.service` only reads — it subtracts the driver's range
(4039286400 s) to get the stored date and adds the 68 years (trial 4's
`3688905213` → stored `1958-11-24 15:53:33` → 2026-11-24 15:53:33 UTC, which is
when trial 4 ran). `timedatectl set-time` and anything else that sets the RTC
must not be used; the login notice says so. The proper fix is to teach the
driver the stock encoding, after which writes would be harmless.

**Not in the image on purpose:** partition editors (`fdisk`, `parted`, `gdisk`),
`mmc-utils`, `hwclock`. `f2fs-tools` is there because it was asked for; do not
run `fsck.f2fs` on `mmcblk0p33` from Debian — Android's filesystem should only
ever be repaired by Android.

### 14.6 Files

| Path | What |
| :--- | :--- |
| `initramfs/overlay-debian/init` | first process of stage 3 |
| `initramfs/overlay-debian/etc/solis/debian-lib` | the steps of §14.1 |
| `initramfs/overlay-debian/etc/solis/debian-shutdown` | becomes `/run/initramfs/shutdown` |
| `initramfs/overlay-debian/etc/solis-debian.conf` | partition, file names, mount options, limits |
| `initramfs/overlay-debian/usr/local/bin/solis-debian` | `status`, `check`, `attach`, `fsck`, `detach` from the rescue shell |
| `tools/fetch_apk.sh` | fetches and verifies the Alpine `e2fsprogs` and `losetup` packages for the initramfs |
| `debian/build.sh`, `image.sh`, `configure.sh`, `ns.sh`, `pins.sh`, `packages.txt`, `overlay/` | the image builder |
| `debian/verify.sh` | offline checks of the image |
| `debian/qemu/` | emulator tests: `helper.sh` (native Debian tree with qemu-system-arm and f2fs-tools, no root), `virt.fragment` + `build-kernel.sh` (test kernel), `mkdisk.sh` (stand-in eMMC), `run.sh`, `test.py` |
| `out/debian/` | everything generated: downloads, trees, `debian.img`, manifests, test disks and logs (ignored by git) |

The rescue initramfs of stages 1 and 2 is byte-for-byte what it was
(`out/initramfs.cpio.gz`, sha256 `66c99ba6…`); stage 3 only adds a second
variant. The stage 1 and 2 **images** have new hashes because the kernel
configuration changed; the images that ran in trials 3 and 4 are kept in
`trial_images/`.

### 14.7 Verification (Revision 12)

**Static** (`debian/verify.sh`, **ALL CHECKS PASSED**, saved in `out/debian/verify.log`): image checksum (`3e8775be…`, unchanged from Rev 11 and already staged & verified on the device at `/data/debian.img` with 1 single contiguous F2FS extent)
and gzip round-trip (`7b0bb964…`), `e2fsck -fn` clean, 185 packages / 13,491 tree
entries; under qemu-user `systemd --version` (257.13), `sshd -t` and effective
`sshd -T` settings (USB address only, password enabled only for `solis` on
`172.16.42.0/24`), `solis` uid 1000 in `sudo`, `systemd-analyze verify`, shell
syntax, `dpkg --audit`; enabled/masked units; no host keys, empty machine-id,
locked root password, 0 embedded SSH keys, no container leftovers.
`out/solis-check-extents` (3,996-byte freestanding static ARM32 EABI binary) was
verified both under `qemu-arm-static` and natively on the live device under Stock
Android 8.1 (`ok: 1 extents, 3221225472 bytes fully mapped`).
`mkbootimg_solis.py check` and stock ODM overlay merge pass for all three boot
images (2× byte-reproducible; Revision 12 `boot_mainline7_debian.img` SHA-256
`b9d45f66d8bbc3cb79e2d3f4b97a58fdf509a3a6ba68ca9f2fc0a4c1c3915007`; stage 1 and
stage 2 images unchanged).

**End to end in an emulator** (`debian/qemu/test.py`, Revision 12 logs in
`out/debian/qemu/logs/r12-rescue.txt` (**36/36**) and
`out/debian/qemu/logs/r12-debian.txt` (**97/97**), totaling **133 of 133 checks
passed** on the exact Revision 12 image `b9d45f66…`; untouched `fallback` 56/56
and `slow` 22/22 previously passed in `r10-final.txt`).
**Revision 13** (test kernel rebuilt from the tree with patches 0020 to 0024,
the unchanged initramfs and `debian.img`): `r13-rescue.txt` **36/36** and
`r13-debian.txt` **97/97**, the same 133 checks, all passed in one run on an
idle host; `fallback` and `slow` were not re-run. (The earlier runs with 0020,
0020–0021, 0020–0022 and 0020–0023, kept as `r13-*.0020-only.txt`,
`r13-*.0020-0021.txt`, `r13-*.0020-0022.txt` and `r13-*.0020-0023.txt`, gave the
same result.) The emulated machine has neither the MediaTek I2C controller nor
its clock gates (`solis-init: report: i2c adapters:` is empty), so these runs
show that nothing else regressed, not that the fixes work.

Two failures of the test setup turned up on the way, neither caused by a patch:

- **Host load.** One `debian` attempt (0020–0023 build) failed at its second
  check while another kernel build kept the host at load 9.5: the guest stalled
  for 9.5 s and 17 s and the software watchdog rebooted it (`softdog:
  Initiating system reboot` at 49 s). Kept as `r13-debian.hostload-fail.txt` and
  `debian-1.hostload-fail.log`; the repeat passed.
- **A race in `test.py rescue`, fixed in this revision.** On an idle host the
  check "USB serial shell: silent until the host sends a byte, then banner and
  shell" failed three times in a row (`r13-rescue.acm-race-fail.txt`,
  `r13-rescue.repeat{1,2}.txt`, console log `rescue.acm-fail.log`). The harness
  starts that step right after "USB services ready" (2.82 s of guest uptime),
  but the emulated machine's own host controller only creates `/dev/ttyACM0`
  at about 3.03 s, so the step ran with an empty device name. It had always
  passed before because every earlier run had a busier host. The step now
  waits up to 10 s for the node (`debian/qemu/test.py`, 5 lines); a diagnostic
  boot showed the node appearing after 0.4 s and the shell answering with its
  banner. The `debian` group's own ACM check comes after a "gadget configured"
  check and is not affected.
`qemu-system-arm -M virt`, 4 cores, 1 GiB, runs the exact Revision 12 initramfs
(`b9d45f66…`) and key-free `debian.img` (`3e8775be…`) with a card model matching
Trial 5a's real F2FS (`feature=0`, 34 partitions at real sector offsets):

| Scenario | Result |
| :--- | :--- |
| `fallback` (`disabled`, `missing`, `badname`, `nof2fs`, `corrupt`) | All 56 checks pass (`r10-final.txt`). Rescue system comes up, all 35 block devices read-only, disk never unlocked (except `corrupt` which cleanly detaches/re-locks with clean F2FS), card outside userdata bit-for-bit unchanged (and userdata unchanged for look-only refusals) |
| `rescue` (`solis-debian status/attach/fsck/detach`, write-window edges, page-cache refusal after `force_ro=1`, `deb_f2fs_clean` 9-case evidence matrix across `checkpoint` and `umount`, single 4 KiB hole FIEMAP rejection, sparse image refusal, automatic busy-backing-mount fallback → rescue → `detach` → relock, instant `reboot`) | All 36 checks pass (`r12-rescue.txt`); `deb_f2fs_clean()` rejects failed `dmesg`, missing marker, missing `check_only`, `drop all fsynced data` in any order (before or after `check_only`), early `Mounted`, and duplicate `Mounted` under `DEB_F2FS_CLEAN=checkpoint` while preserving `force_ro=1` and `write_window=none`; accepts clean sequence under both `checkpoint` and `umount` |
| `debian-1` (first boot + 45 s delayed shutdown) | All checks pass (`r12-debian.txt`): systemd `running` (0 failed units); watchdog active at 15 s / 30 s; write-window exact edges + discards outside userdata refused; `loop0` direct I/O + `discard_max_bytes=0`; USB RNDIS DHCP `172.16.42.2`, `/dev/ttyACM0` silent-until-Enter root shell; **SSH: `solis` USB password login + `sudo` -> uid 0 works, root password refused, non-USB password auth off, 0 personal keys embedded, throw-away key root login works**; 45 s slow shutdown completes cleanly (`umount /backing` synchronous, `force_ro=1`, `CP_UMOUNT_FLAG` set, `fsck.f2fs` clean, zero `NOT CLEAN`) |
| `debian-2` (second boot + SysRq-c crash) | Image clean on boot, host keys persisted, panic resets after 5 s; card outside userdata unchanged |
| `debian-3` (`umount` refusal, default `checkpoint` pending-fsync refusal, and Stock Android `CP_SYNC` recovery) | Explicit `DEB_F2FS_CLEAN=umount` still refuses missing `CP_UMOUNT_FLAG` (0 bytes written); **default `DEB_F2FS_CLEAN=checkpoint` still strictly refuses pending Android fsync data** (`debian-3c`, 0 bytes written to card); stand-in Android replays fsynced file intact and leaves a clean `CP_SYNC` checkpoint (`unmount` flag clear, matching S018L's live `cp_status=0x44`) |
| `debian-4` (fourth boot on Stock Android `CP_SYNC` checkpoint + `poweroff`) | Default `DEB_F2FS_CLEAN=checkpoint` accepts `clean unmount no, orphans no, error no, fsck wanted no; fsync data to roll forward: no`, replays ext4 journal cleanly (`e2fsck -p: ok`), verifies all files intact & systemd `running`, and `poweroff` turns into clean reboot with `CP_UMOUNT_FLAG` set and `fsck.f2fs` clean |
| `slow` (83 s mount+e2fsck, hung shutdown, 100 s e2fsck limit, hung mount) | Watchdog serviced throughout 83 s boot; hung shutdown exits at 90 s -> watchdog reset; 100 s `e2fsck` cap detaches/re-locks cleanly and hands to rescue; hung mount stops petting at 150 s -> watchdog reset with card bit-for-bit unchanged (`r10-final.txt`) |

**Additional defect caught and fixed in Revision 9:**
6. *`systemd-shutdown` cloned `/backing` before `debian-shutdown` moved it.*
   `systemd-shutdown` recursively bind-mounts `/run/initramfs`, leaving a
   duplicate `/backing` mount alongside `/oldroot/run/initramfs/backing` while
   `loop0` held the image; a single `umount /backing` then left one mount behind.
   `debian-shutdown` now sets `mount --make-rprivate` on `/` and `/oldroot`,
   unmounts any duplicate `/backing` clone before `mount --move`, and retries
   `umount /backing` briefly while `loop.c:__loop_clr_fd()` completes `fput(filp)`.

**Reproducibility.** Two clean builds of `kernel7/build.sh` produce
byte-identical `boot_mainline7.img`, `boot_mainline7_stage2.img`, and
`boot_mainline7_debian.img` (`SHA256SUMS`). Two independent from-scratch builds
of `debian/build.sh` (`out/debian` and `out/debian-repro-r9`, each downloading
and unpacking minbase, running `apt` under qemu-user, applying overlay and
`configure.sh`, and packing with `mke2fs -d`) produced **byte-for-byte
identical** `debian.img` (`3e8775be…`), `debian.img.gz` (`7b0bb964…`),
`rootfs.files`, `rootfs.sha256`, `packages.manifest`, and 0-byte
`authorized_keys` — now completely machine-independent since no host SSH keys
are embedded.

### 14.8 Risks specific to stage 3

| # | Risk | Assessment |
| :-- | :--- | :--- |
| S1 | Android's 4.4 kernel has to use a filesystem that Linux 7.3 mounted read-write. | By design f2fs keeps old on-disk layouts compatible, and the vendor backport is new enough to know the two things 7.3 uses here that old kernels did not (checkpoint CRC in node footers, node summaries in the checkpoint) — but this was read from sources and symbol tables, not tested. §14.3 reduces what 7.3 writes to in-place data, the image's inode times and checkpoints, and removes roll-forward after a crash. It is still the one thing in this design that cannot be tested without the device and Android. Trial 5a below costs nothing and exercises the read-only half first; before 5b a backup of what matters in `/data` is cheap insurance |
| S2 | Patch 0018 is new code on the eMMC write path. | Small and reject-only, tested in the emulator for writes inside (a whole Debian session) and outside the window — but on SDHCI, not on the MSDC host; the code is host-independent (`mmc_mq_queue_rq`) |
| S3 | The real userdata's f2fs features are unknown (it was never read from mainline). | If the kernel cannot mount it, step 2 or 4 fails and the rescue system starts. Trial 5a answers it |
| S4 | `e2fsck -p` after a crash must fit into the watchdog's kernel-serviced first minute. | It only replays the journal, seconds on this image. A longer check is stopped after 35 s and the rescue system starts, where `solis-debian attach` has no limit |
| S5 | Something writes the RTC. | Nothing does by itself (§14.5); a person can |
| S6 | Stages 1 and 2 were rebuilt with the new kernel configuration and patches 0017–0018; those builds have not run. | Their initramfs is unchanged and the proven images are in `trial_images/`. Use those for anything other than stage 3 until the new kernel has booted once |
| S7 | Debian comes up but is unreachable, or hangs. | 600 s failsafe; systemd's watchdog; panic → reboot. All end in Android. A system stuck before `solis-failsafe` starts but with PID 1 alive would need the button (long press: PMIC reset) |

### 14.9 Trial 5b Live Results (Attempts 1–2 on Rev 11) and Proposed Boot 3 (Rev 12)

Trial 5a (§14.0) proved read-only F2FS v1.8 (`feature=0`) access and zero-write
fallback on the real device.

**Live Trial 5b Staging + Attempts 1 & 2 on Revision 11 (`65e0dd7e…`):**
1. Verified `para` clean (`75d35621…`, all-zero BCB), flashed Revision 11
   `boot_mainline7_debian.img` (`65e0dd7e…`) to `recovery` with exact readback.
2. Staged `/data/debian.img` (`3e8775be…`, 3072 MiB) via `debian/install-on-device.sh`:
   `solis-check-extents` passed natively on Stock Android 8.1 (`ok: 1 extents,
   3221225472 bytes fully mapped`), atomic rename + durable `OK` + independent
   post-rename SHA-256 verified.
3. **Attempt 1 (`setprop sys.powerctl reboot,recovery`, logs in `logs_trial5b_attempt1/`):**
   Mainline `7.3.6-solis+` ran `deb_f2fs_clean()`, observed `cp_status = 0x44`
   (`clean unmount no, orphans no, error no, fsck wanted no; fsync data to roll
   forward: no`), safely refused unlock under `DEB_F2FS_CLEAN=umount`
   (`force_ro=1`, `write_window=none`), and fell back to rescue. Over live
   telnet, a read-only check with `DEB_F2FS_CLEAN=checkpoint` passed 100%
   (`found debian.img (3072 MiB, ext4, fully allocated) and no .disable-debian`,
   `force_ro=1`, `write_window=none`). The 600 s failsafe rebooted cleanly to
   Stock Android at `600.292 s`.
4. **Attempt 2 (`svc power reboot recovery`, logs in `logs_trial5b_attempt2/`):**
   Android's previous-boot `android-console-ramoops.txt` confirmed Stock Android
   8.1's `init` fails `umount("/data"): Device or resource busy` (`ro.build.shutdown_timeout`
   unset / `0`; `surfaceflinger`/ION clients finish exiting ~30 ms later) and
   always remounts `/data` read-only -> leaving `cp_status = 0x44` (`CP_SYNC`
   without `CP_UMOUNT_FLAG`, zero orphans/errors/fsck/fsync). (Note: Attempt 2
   also hit an early rescue stall at `7.772 s` after `n=3 up=7`, safely recovered
   by the 2-stage hardware watchdog ~62 s later with `g_rgu_status=0x800`.)

**Live Trial 5b Boot 3 — Revision 12 (`b9d45f66…`) — PASS (logs in `logs_trial5b/`):**

1. Verified `para` clean (`75d35621…`), `/data/debian.img` (`3e8775be…`, absent
   `.disable-debian`), flashed Revision 12 (`b9d45f66…`) to `recovery` (Option B),
   verified exact `10,160,128`-byte readback (`b9d45f66…`), re-verified `para`
   clean (`75d35621…`), and triggered `setprop sys.powerctl reboot,recovery`.
2. **Live boot & runtime verification (`logs_trial5b/dmesg.txt`, `journal.txt`, `live_checks.txt`):**
   - `deb_f2fs_clean()` read Stock Android's `cp_status = 0x44` (`clean unmount
     no, orphans no, error no, fsck wanted no; fsync data to roll forward: no`)
     and accepted it; `solis-check-extents` confirmed `debian.img (3072 MiB,
     ext4, fully allocated)` (`0.92 s`).
   - `mmcblk0: writes confined to sectors 3948544..15237086 until the next boot`;
     `force_ro=0`, writable devices strictly `mmcblk0` and `mmcblk0p33`, all 35
     other block devices (`33` partitions + `boot0`/`boot1`) `ro=1`.
   - `/dev/loop0` attached with `direct I/O = 1` and `discard_max_bytes = 0`;
     `e2fsck -p: ok (solis-debian: clean, 13500/196608 files, 95490/786432
     blocks)`; handed over to `/sbin/init` at `1.88 s`; `mtk-wdt` hardware
     watchdog active at `15 s`; `solis-rtc-clock` decoded exact UTC (`2026-11-25`)
     without writing RTC; USB gadget `1d6b:0104 "Solis Lite (Debian, mainline
     Linux)"` + `/dev/ttyACM0` + `usb0 172.16.42.1/24` + `sshd` ready at `12.88 s`.
   - Host received DHCP `172.16.42.2/24`, `ping 172.16.42.1` 0% loss (`0.464 ms`
     avg RTT). Logged in over USB SSH as key-free default user `solis` (`uid=1000`,
     `sudo id -u = 0`). `systemctl is-system-running` = **`running`**, `0` failed
     units, `/mnt/userdata` enforced `Read-only file system`, wrote & synced
     `/home/solis/.trial5b-persist` (`eee0355e…`).
3. **Clean failsafe shutdown & Android 8.1 F2FS return (`logs_trial5b/console-ramoops-2.txt`):**
   - At `601.13 s` (`solis-failsafe`), Debian ran orderly shutdown -> pivoted
     into `solis-shutdown` (`603.47 s`): `Debian root unmounted` (`603.59 s`),
     `/dev/loop0 released` (`603.59 s`), **`mmcblk0p33 unmounted cleanly`**
     (`603.63 s`), **`mmcblk0 force_ro=1`** (`603.66 s`), `reboot: Restarting
     system` (`603.68 s`), **zero `NOT CLEAN`**.
   - Device booted back cleanly into Stock Android 8.1 (Linux 4.4) with
     `/dev/block/mmcblk0p33` mounted rw at `/data` (`5.3G`, `2.1G` free) —
     **proving Linux 7.3 rw -> Linux 4.4 F2FS interoperability (Risk S1) live on
     hardware!** Native `solis-check-extents /data/debian.img 3221225472` under
     Android confirmed `ok: 3 extents, 3221225472 bytes fully mapped` (0 holes).
4. **Follow-up Boot 4 observation (`logs_trial5b/boot4-ramoops-2.txt`):**
   - A second live Debian boot reached `USB services ready` at `10.53 s`, then
     hit an intermittent `CPU2: Watchdog detected hard LOCKUP on cpu 3` at
     `36.01 s` (same intermittent stall family seen once in read-only rescue on
     Attempt 2 and Trial #2). The hardware watchdog reset cleanly and Stock
     Android 8.1 again mounted `/data` rw cleanly, validating `fastboot` F2FS
     crash resilience in practice; investigating the intermittent CPU hard
     lockup remains an open board-bringup item.

---

## 15. Revision 19 — Native 1968 RTC, Supervised BQ25601 Charging, and Idle Power (LIVE VERIFIED)

Built on top of Revision 18 (`2a50e94`, real `MT6357` `RG_PWRHOLD` hardware power-off + off-state `K_EOSC32` RTC retention).

### 15.1 Kernel Changes (Patches `0054`–`0058`, `TREE_SHA` base=`fe63a0d9…`, wifi=`5fd5b562…`)

- **`0054` (`rtc-mt6397.c`) & `0055` (DTS + `solis.fragment`):** Added `mediatek,base-year = <1968>` and `skyroam,stock-s32-limit` (clamping RTC writes to `1970-01-01..2038-01-19 03:14:07 UTC` for Stock Android 32-bit compatibility), hardened RTC time/alarm writes with `mtk_rtc_write_trigger()` verification, and enabled `CONFIG_RTC_SYSTOHC=y` so `rtc_hctosys` and NTP sync keep the hardware RTC accurate natively without a `+68 yr` offset.
- **`0056` (`bq256xx_charger.c`), `0057` (DTS), & `0058` (`mt6358-irq.c`):** Added `skyroam,managed-charging` supervised host-managed charging for the TI BQ25601 (`1-006b`) with:
  - Write filter blocking `REG07` (BATFET/ship mode) and `REG0B` (chip reset); zero I²C writes on probe or never-enabled stop.
  - Non-sleeping MMIO `/CE` (`GPIO26`) serialized under `spinlock_t ce_lock` with a `30 s` `CLOCK_MONOTONIC` `hrtimer` cutoff (`10 s` before the `40 s` BQ25601 hardware watchdog) and PMIC `MT6357_IRQ_CHRDET_EDGE` (hwirq 54) VBUS-edge immediate inhibit.
  - Strict USB-safe direct sysfs ceiling (`<= 500 mA IINDPM` / `<= 480 mA ICHG` / `<= 4.352 V VREG`), cold `< 10 °C` dual derating (`<= 480 mA / 500 mA`), tighter `> 1 A` thermal window (`43/41 °C`), 2-sample OV latch, and atomic generation-bound session-only wall grant (`charge_source_gen` / `charge_wall_gen`, `-ESTALE` on any source change).
  - Multi-phase permanent hardware inhibit on driver stop (`REG00 <= 500 mA`, independent `REG01 CHG_CONFIG=0` and `REG02 ICHG=0`, `REG05 WATCHDOG=00`, post-disable re-verification, `12 s` bounded synchronous retries with verified `100 mA` fallback and retained `10 s` shutdown supervision) plus `.suppress_bind_attrs = true`.
  - `mt6358-irq.c` (`0058`): only updates the cached enable mask after `regmap_update_bits()` succeeds.

### 15.2 Debian Userspace & Idle Power (`kernel7/debian/overlay/`)

- **RTC (`solis-rtc`, `rtc-clock`):** Added ioctl-based `solis-rtc` (`status`/`sync`/`set`) with affirmative DT capability gating (refuses writes on legacy/unknown/malformed kernels); `rtc-clock` leaves the kernel `hctosys` clock intact when native `1968` mode is active.
- **Charging (`charge.conf`, `solis-charge`, `solis-battery`):** Default `CHARGE=on` (`4352 mV / 480 mA / 500 mA`) at `multi-user.target`, fail-closed on legacy pre-Rev-19 kernels; `solis-charge profile <usb|longevity|wall>` and `solis-charge wall [source_gen]` with canonical nonzero generation validation; Wi-Fi PS status shown in `solis-battery`.
- **Single-authority LEDs & Idle Power (`power.conf`, `status`, `powerbtn`):** Added `/etc/solis/power.conf` (`LED_BATTERY_IDLE=auto`, darkening white bars on healthy battery idle while short-press lights the animated gauge); split `status` into independent charger (`chg_telemetry_loop`) and battery (`bat_telemetry_loop`) collectors so a blocked battery ADC read or failed rename cannot mask charger/guard faults (`~1 s` foreground lockless `charge_guard` cadence); `powerbtn` short-press animations never write `state_red`. CPU idle remains plain WFI (no PSCI cpuidle/MCDI).

### 15.3 Verification & Live Hardware Results

- **Offline:** `30/30` BQ25601 + `13/13` RTC host C unit/fault tests (`-Wall -Wextra -Werror`), clean-tree `apply_patches.sh` replay (`TREE_SHA` exact), 2× clean reproducible `./build.sh` (`boot_mainline7_debian_wifi.img` `11,538,432` B SHA-256 `b6b839c377ab147ea164393524cde05e485f77fbd7d25528007201d0c4971713`, `/sys/kernel/notes` SHA-256 `e07f92b8fc4ed888e12f696111c1b39be8614ae4055c4fbf98288f6497205055`, `debian.img` SHA-256 `aafaa88081c14fa3efa192fc4bba5134e65385b445170491e029d83af665586f`), built-in `[Y]` + modular `[M]` `-Werror` + `modpost -e`, `verify.sh` ALL CHECKS PASSED, QEMU `99/99` (`debian`) + `73/73` (`wifi`).
- **Live on Solis Lite (`mmcblk0p2` Option B, verified readback + `/sys/kernel/notes` attestation, clean `para` BCB, `tainted=0`):**
  - Boot at `0.071 s`: `mt6397-rtc: using hardware RTC base year 1968 (write range 1970..2038-01-19)` -> `rtc_hctosys` set exact `2026-11-27 UTC`; `bq256xx-charger 1-006b` probed in supervised managed mode (`REG0B=0x11, vbus_irq=232`, `mt6358-irq 54 Edge` registered with 0 spurious IRQs).
  - Live BQ25601 registers verified at `T=0 s` and `T=50 s` (`> 40 s` WDT): `0x00=0x04 0x01=0x1b 0x02=0x88 0x03=0x22 0x04=0x78 0x05=0x9f 0x06=0x67 0x08=0x74 0x09=0x00 0x0b=0x11` (`WDT_FAULT=0` held continuously); direct sysfs overrides and invalid/stale wall tokens rejected; `longevity` (`0x58` / `4.208 V`) and `usb` (`0x78` / `4.352 V`) verified; `charge_guard_test hot` asserted solid `state_red=20` in `0.8 s` and recovered in `0.9 s`; `solis-charge off` held `Not charging` with `state_red=0` past `50 s` WDT expiry and recovered cleanly on `solis-charge on` (`guard=ok, r9=0x00`).
  - Live `solis-rtc sync` verified `0 s` offset (`native-mtk-s32`), followed by `sudo systemctl reboot` into Stock Android 8.1: Android booted with exact UTC (`2026-11-27 20:21:14 UTC` vs host `2026-11-27 20:21:15 UTC`, `rtc_invalid 0`, zero `+68 yr` jump), `BAT_STATUS=Charging` (`USB_ONLINE=1`, `bq25601:charging_enable`), and clean all-zero `para` BCB sector 0.

---

## 16. Revision 20 — Watchdog/Lockup Hardening and MT6357 RTC Boot-Mode Marks (LIVE VERIFIED)

Built on top of Revision 19 (`5b058c5`). `drivers/power/supply/bq256xx_charger.c` is byte-identical to Rev 19.

### 16.1 Kernel Changes (Patches `0059`–`0065`, `solis-base-r20` / `solis-wifi-r20`)

- `TREE_SHA`: `pristine` `bc4caf7c84845bbd19117a4986759bb29508a0c0`, `base` `c69ee9f738a03c615c7c37002cf0bc593fed45b2`, `wifi` `5b4fa2eca235caaac48447565dccfb11d0c4bdf3`.
- **`0059` (`M1`, `solis.fragment` + `solis_defconfig`):** Enabled `CONFIG_BOOTPARAM_HARDLOCKUP_PANIC=y` so hard lockups trigger immediate kernel panic + ramoops flush + `CONFIG_PANIC_TIMEOUT=5` reboot instead of sitting until the external watchdog fires.
- **`0060` (`M2`, `drivers/watchdog/mtk_wdt.c`):** Registered an ARM32 ATF stage-1 watchdog FIQ entry (`mt6739_wdt_fiq_entry`, 23-instruction assembly trampoline gated on `IS_BUILTIN(CONFIG_MEDIATEK_WATCHDOG)` and `BUILD_BUG_ON(IS_ENABLED(CONFIG_THUMB2_KERNEL))`, toggleable via `mtk_wdt.atf_fiq`, default `1`):
  - Disables IRQ/FIQ, runs atomic `ldrex`/`strex` single-CPU election without touching the inherited stack, parks non-winning CPUs in `wfe`, switches the winner to a dedicated 8-byte-aligned 8 KiB static `.bss` stack (`mt6739_fiq_stack`), restores `TPIDRURO` from `this_cpu(__entry_task)` via `TPIDRPRW` + `isb` (preventing user-TLS corruption from `ret_fast_syscall`), and tail-branches to `mt6739_wdt_fiq_panic`.
  - Validates the ATF-returned AEE buffer physical address strictly (`mt6739_aee_range_valid`: 4 KiB aligned, entire 16 KiB window inside DT `no-map` `mediatek,atf-log-reserved`, `!memblock_is_map_memory` on every page), registers after all fallible probe steps, and logs saved per-CPU PC/LR/CPSR + TOPRGU status before calling `panic()`.
- **`0061` (`N1`, `drivers/mmc/host/mtk-sd.c`):** Bounded `msdc_reset_hw` (`int`, 2× 5 ms atomic polls, tracks `reset_failed`) and `msdc_set_mclk` (20 ms sleepable poll; leaves `CKPDN` clear, zeroes `actual_clock`/`mclk`, sets `mclk_failed`, restores `MSDC_INTEN`, and skips caching `timing` on timeout); checked active DMA (`MSDC_DMA_CFG_STS`) in `msdc_data_xfer_done` and latched `dma_fault` without releasing/unmapping active DMA buffers (`msdc_unprepare_data`, `msdc_post_req`, `msdc_start_command` honor `dma_fault`); serialized `msdc_fail_start_command` ownership under `host->lock`; avoided duplicate reset in `msdc_request_done` when `reset_failed` is already set.
- **`0062` (`N2`, `drivers/usb/musb/musb_gadget_ep0.c`):** Bounded the EP0 `RXPKTRDY` clear poll in hard IRQ (`musb_read_setup` returns `int`, 1 ms `read_poll_timeout_atomic`, resets `ep0_state = MUSB_EP0_STAGE_IDLE` and `ackpend = 0` on `-ETIMEDOUT` before returning without dispatching SETUP).
- **`0063` (`N3`, `drivers/pinctrl/mediatek/mtk-eint.c`):** Capped `mtk_eint_flip_edge` at 16 iterations returning `-EBUSY`; both `mtk_eint_irq_handler` and `mtk_eint_unmask` raise the pin's software interrupt on `< 0`.
- **`0064` (`N6`, `drivers/i2c/busses/i2c-mt65xx.c`):** Upgraded I²C transfer timeout and arbitration-loss logs to `dev_warn_ratelimited` while keeping ACK errors at `dev_dbg`.
- **`0065` (`G3`, `drivers/power/reset/mt6357-poweroff.c`):** Added `MT6357_RTC_PDN1` (`0x5b4`) boot-mode mark support (`BOOT_RECOVERY = BIT(4)` in bits `5:4`, optional `FASTBOOT = BIT(13)` gated by default-off `fastboot_mark` param):
  - Tracks `pdn1_dirty` + `pdn1_known` + `pdn1_confirmed` to roll back shadow register state across any number of consecutive pre-`WRTGR` failures; commits via `WRTGR=1` + `!CBUSY` + `mt6357_reload_bbpu(pwrc, false)` + readback verify (`-EIO` on mismatch; no `RTC_PROT` unlock).
  - Exposes `0644` sysfs `next_boot` (`normal`/`recovery`, returns `-EIO` while dirty) via `driver.dev_groups` and registers a `devm_register_reboot_notifier` (`SYS_RESTART` with `"recovery"` or gated `"bootloader"` arms the mark; plain `reboot` and `SYS_POWER_OFF` preserve any armed mark).

### 16.2 Built Artifacts & Offline Verification

- **2× clean reproducible `./build.sh` (`kernel7/SHA256SUMS`):**
  - `boot_mainline7.img` (`9,736,192` B): `6729bccd3437b4e4d6de221bffd0e5e3f5d4a31fb156a4c2d0b724e2d787b839`
  - `boot_mainline7_stage2.img` (`9,740,288` B): `bdbe529d12ab4608b838172aeade5462e4d8c91249af0abf3d056f5262d58387`
  - `boot_mainline7_debian.img` (`10,289,152` B): `f9a2aacf44daa2a00c5e3107e6875e6f28f771b52673a30c91fabcc763f6a0a6`
  - `boot_mainline7_debian_wifi.img` (`11,542,528` B): `e2e432073b42be691f26f6013912df55af6f5bc51fadb18b184f16c5bd6134af`
  - Base kernel (`7.3.6-solis`): Build ID `b09c95178c498669dff7ad2d0b2a466818ecaff1`, `/sys/kernel/notes` SHA-256 `4edee82c5f46d8280074ad94b0b3da59215134785b096466ebe4b4b5958c7256`.
  - Wi-Fi kernel (`7.3.6-solis-wifi7`): Build ID `300adf1912f0ece271790ef94fc9419d9c72a31a`, `/sys/kernel/notes` SHA-256 `b565b651cee5d1ab6111e9c37618101d0414f0ca323f9029927036eb85543b5a`.
- **Offline gates:** `tools/make_defconfig.sh` (`0` mismatches), built-in `[Y]` and modular `[M]` `-Werror` + `modpost -e`, `apply_patches.sh` clean tarball replay (`TREE_SHA` exact), `153,497/153,497` host C unit and fault-injection checks under GCC ASan+UBSan `-Werror` (`151,544` `mt6357-poweroff`, `595` `mtk_wdt` + `7` guard-off + Thumb-2 `BUILD_BUG_ON` negative compile test, `1,187` N1 `mtk-sd`, `51` N2 `musb_gadget_ep0`, `120` N3 `mtk-eint`), QEMU `Q3` (`99/99` `debian` + `73/73` `wifi`), and QEMU `Q4` (`M1` `test_lockup.ko disable_irq=1` -> `Watchdog detected hard LOCKUP` -> `Kernel panic` -> 5 s reboot).

### 16.3 Live Hardware Verification (Option B `recovery` `mmcblk0p2`; `boot` `mmcblk0p25` Untouched)

- **Stage 2 (`boot_mainline7_stage2.img`, RAM-only rescue, `mmcblk0 force_ro=1`, `write_window=none`, 0 eMMC mounts, `tainted=0`):**
  - **L1:** `mtk-wdt`: `ATF watchdog entry registered, AEE buffer 0x7fe3c000` (4 KiB aligned, mapped, wholly inside `[0x7fe00000, 0x7fe40000)`), inherited `mode 0x5d`, `req_mode 0x3a0033`, `req_irq_en 0x3a0030`, `hardlockup_panic=1`, `mtk_wdt.atf_fiq=Y`, zero Rev 20 bounded-wait or eMMC DMA warnings.
  - **T-G3-1:** `/sys/bus/platform/drivers/mt6357-pwrc/mt6357-pwrc/next_boot` (`0644`, `fastboot_mark=N`): `normal` <-> `recovery` live write + readback verified through MT6357 RTC `WRTGR` + `reload_bbpu`; invalid inputs (`bootloader`, `foo`, `'recovery '`, empty) rejected; zero RTC errors.
  - **T-G3-2:** Armed `next_boot=recovery` + plain reboot (`/usr/local/bin/reboot`) -> returned to Stage 2 (`mode=recovery`) in `15 s` with mark consumed by LK (`next_boot=normal`).
  - **T-G3-3:** Unarmed (`next_boot=normal`) + `reboot(LINUX_REBOOT_CMD_RESTART2, "recovery")` -> reboot notifier logged `armed RTC boot mark for 'recovery'` in `console-ramoops-0` -> returned to Stage 2 in `15 s` with mark consumed by LK.
  - **L2 + L3 + T-G3-4:** Armed `next_boot=recovery` + `kill -STOP monitor` (`31 s` watchdog period) -> at `31.8 s`, ATF stage-1 FIQ invoked `mt6739_wdt_fiq_entry`, elected CPU 1, and panicked cleanly into `console-ramoops-0`:
    `Kernel panic - not syncing: TOPRGU FIQ on cpu1: sta=0xa0000000 req=0x3a0033/0x3a0030 pc=c0027e68/c0027e68/c0027e68/c0027e68 lr=c08f34dc/c08f34dc/c08f34dc/c08f34dc cpsr=60000093/60000093/60000093/60000093`
    (4/4 cores captured at `cpu_v7_do_idle+0x8` / `default_idle_call+0x24`), waited `CONFIG_PANIC_TIMEOUT=5`, produced **1** single MediaTek preloader enumeration (`0e8d:2000`) at `40.8 s` (software restart), and rebooted straight back into Stage 2 in `15 s` with `next_boot` consumed by LK (`normal`).
  - **T-G3-6:** Unarmed plain reboot -> completed normal Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, `uid 0`, year `2026 UTC`, all-zero `para` BCB sector 0).
- **Debian + Wi-Fi (`boot_mainline7_debian_wifi.img`, `7.3.6-solis-wifi7`, `62/62` checks passed):**
  - Attested `/sys/kernel/notes` (`b565b651…`) + Build ID (`300adf19…`), `is-system-running=running`, `0` failed units, `tainted=0` (before and after Wi-Fi), `L1` (`AEE 0x7fe3c000`, `mode 0x5d`, zero BUG/WARNING/oops/stall/lockup or Rev 20 warnings), `T-G3-1` passed.
  - **L6 non-regression:** `mtk-cpufreq` `schedutil` (`16` OPPs `299–1495 MHz`, `3,621` transitions across all 16 OPPs, CPUs `0–3`), `mt6397-rtc` `base-year=1968` (`native-mtk-s32 (writable)`, `2026-11-28 UTC`), `bq256xx-charger` managed mode (`charge_guard=ok`, `health=Good`, `status=Charging`, `480 mA / 500 mA`, `0` fault lines in 477-line kernel journal, zero out-of-band `REG09` reads), `ET6034A` LEDs (`state_red=0`, `state_bar0..7` active, `wifi_white=64`), Wi-Fi `wlan0` (`operstate=up`, `WPA2-PSK`, `2.4 GHz`, `gateway_ping=3/3`, `-58 dBm`), followed by `T-G3-6` clean `systemctl reboot` back to completed Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, clean `para` BCB).
  - *(T-G3-5 — armed `next_boot=recovery` + battery-only `poweroff` with USB physically unplugged + cold power-on — deferred to the physical pre-cutover test.)*

---

## 17. Revision 21 — Offline Charger Mode (G8) and Hardened Maintenance Flasher (G9) (LIVE VERIFIED)

Built on top of Revision 20 (`8a7e461`). Unattended `/init` auto-flash (`FLASH_AUTO`) is intentionally deferred (Decision D1); Rev 21 ships terminal offline charger mode (`G8`) and manual rescue-shell maintenance flashing (`G9`).

### 17.1 Kernel & Tooling Changes (Patch `0066`, `solis-base-r21` / `solis-wifi-r21`)

- `TREE_SHA`: `pristine` `bc4caf7c84845bbd19117a4986759bb29508a0c0`, `base` `8ad80c9018b236d88009db6864d5c8c4c7c21b17`, `wifi` `39efd386e818ac1cd813006f5a2b99b5aa377ecf`.
- **`0066` (`drivers/mmc/core/block.c`):** Added per-disk monotonic `atomic64_t wr_refused` counter exposed as read-only `/sys/block/mmcblk0/write_window_refused`, incremented on every `mmc_blk_write_denied()` rejection (un-ratelimited, immune to `printk` suppression).
- **`tools/solis-rawio.c` (`/usr/local/bin/solis-rawio`, zero-libc static ARM32 EABI, `-O2 -Wall -Wextra -Werror -ffreestanding -nostdlib -static`, 8,104 B stripped):**
  - `read`: strict `O_DIRECT` 4 KiB-aligned `.bss` buffer block reads (`O_CREAT|O_EXCL|O_NOFOLLOW` + `fstat64` `S_IFREG` check on destination).
  - `write`: strict `O_RDWR|O_EXCL|O_DIRECT|O_SYNC|O_LARGEFILE|O_NOFOLLOW` aligned block writes with `fsync -> BLKFLSBUF -> fsync -> close` verification.
  - `settle`: pre-unlock F2 writeback settling across target partition (`O_EXCL`) and parent disk while read-only (tolerates at most `0` or `-EIO` on first `fsync`, checked `BLKFLSBUF`, clean second `fsync`).
  - `keyheld-fd` / `keywait-fd`: `EVIOCGKEY` startup/reopen baseline query and single-event (16 B) `poll()`/`SYN_DROPPED` reader persisting dropped-stream and `KEY_POWER` state across calls and timeouts.
  - `cpio-last`: walks concatenated `newc` cpio archives across all `TRAILER!!!` boundaries (invalidating on later non-regular/oversized overrides) to extract effective `/etc/solis/kernel-notes.sha256` and `/etc/solis/initramfs-variant`.
- **`tools/mkbootimg_solis.py`, `tools/make_initramfs.sh`, `build.sh`:** Tightened `bootopt=` scan bound to `0..489` (`0x1E9`, matching LK `0x46024ee0`), embedded deterministic `/etc/solis/kernel-notes.sha256` and `/etc/solis/initramfs-variant` (`rescue` / `debian` / `debian_wifi`) into initramfs/Wi-Fi modules archives, and updated `export_patches.sh` / `apply_patches.sh` to `r21`.

### 17.2 Initramfs Userspace (`G8` Charger Mode & `G9` Maintenance Flasher)

- **`overlay-debian/init` & `overlay-debian/etc/solis/charger` (`G8`):**
  - Strictly terminal `mode=charger` dispatch before `debian-lib` is ever sourced; unreadable or returning handler locks `force_ro=1`, inhibits charging, and powers off/restarts without ever entering Debian.
  - Continuous 3-state (`pending`/`safe`/`unsafe`) eMMC safety verification on every tick requiring exact `mmcblk0p1..p34` inventory, `force_ro=1`, `write_window=none`, hardware `boot0`/`boot1` RO, and zero eMMC/loop mounts or swaps by device number; debug hatch is withheld unless `safe` and actively torn down on violation.
  - Rev 19 managed BQ25601 charging (`500 mA in / 480 mA chg / 4.352 V`) with between-tick reprobe/drift recovery, lockless `charge_guard` fault priority around telemetry reads and key denial, persistent read-only `mtk-pmic-keys` fd (`solis-rawio keywait-fd`), strict VBUS ADC fallback with independent monotonic unplug timer, exact NUL-separated `linux,dummy-virt` check, and confirmed `inhibit-charge` dry-run exit (`CHG_DRY_RUN=1`) independent of battery node presence.
- **`overlay-debian/etc/solis/solis-flash`, `overlay/etc/solis/monitor`, `overlay-debian/usr/local/bin/solis-debian`, `debian-lib` (`G9`):**
  - Manual maintenance CLI (`status`, `verify-img`, `write-recovery`, `bcb-set`, `bcb-clear`, `promote-step`); refuses all mutating commands (and `solis-debian check/attach/fsck/detach`) in charger mode.
  - Serialized via `/run/solis-maint.lock` (`flock`) and `/run/solis-hold.lock` with atomic `pid=<PID>:start=<TICKS>` holds; `monitor` writes an atomic 5-field heartbeat (`n uptime pid pet_rc last_pet_ok_up`) and verifies dead-owner starttime, maint lock, mount scan, and per-node RO before auto-relocking stale holds.
  - Requires `/sys/module/mmcblk/parameters/default_ro_main == Y/1`, exact 34-partition Solis Lite GPT geometry (`recovery@2112`, `para@51264`, `boot@553216`, `userdata@3948544`), active watchdog + successful pet age `0..10 s` + `>= 120 s` deadline margin (rechecked after settling/sibling-RO/RTC right before committing `write_window`), and `/run` tmpfs space headroom.
  - Declares exact image-sector write windows (`$start $((len/512))`), brackets writes with pre-settle, post-settle, and post-relock `write_window_refused` + `diskseq` checks, requires explicit canonical destination and return-slot boot pins (plus S0 `--from-boot`), validates full FDT header + reserve-map terminator walk + `gzip -t` + SHA-1 + running `(kernel-notes.sha256, initramfs-variant)` binding, classifies BCB into 5 states (`clear`, `set`, `torn-set`, `torn-clear`, `foreign`), skips matching recovery unless `--force` (Decision D4), and propagates any relock or hold-release error with exit `3`.

### 17.3 Built Artifacts & Offline Verification

- **2× clean reproducible `./build.sh` (`kernel7/SHA256SUMS`, `apply_patches.sh` clean replay exact `TREE_SHA`):**
  - `boot_mainline7.img` (`9,738,240` B): `3fad79d1280449e1ea6eb8a80422bb72627cce73a563536ba216674c4dadb74c`
  - `boot_mainline7_stage2.img` (`9,742,336` B): `839b0bb80de1ef1833ea51ae8f045114f917ed33aa40974b5f7032c8f90b1fc5`
  - `boot_mainline7_debian.img` (`10,323,968` B): `8a033b7a13855d5db24a2e31499121a5a7e1639ca53bd85dab61dcbee12159e1`
  - `boot_mainline7_debian_wifi.img` (`11,577,344` B): `4be2371e5ec6381263c705d87c1e0cdca58a60787e1b81cfe12f1213ea089220`
  - Base kernel (`7.3.6-solis`): Build ID `48ce08ef5e9699212dc86e8047d7529060f9001c`, `/sys/kernel/notes` SHA-256 `4548dfd070a1dbd4f266c127b0a38b5e00af28e8c0aa580b368ce66aa3ff7884`.
  - Wi-Fi kernel (`7.3.6-solis-wifi7`): Build ID `bbd137543a822a338768b770080ee8cfd666d6e1`, `/sys/kernel/notes` SHA-256 `0613293fc2947edcaaeb581d765eeffc3477e5655b8a0241e482c1f3736daeae`.
  - Packaged executables: `solis-rawio` `572892365c3b463bc47cb38c415334c30198cb749f7aaf6c8a6b80ea7edaff39`, `charger` `cd07ca9d5dea78759c438785099e3bb8f8f53cebf7e63d4ac61ae0e14a04d901`, `solis-flash` `7789cdf27a3969d3666057632c1e7ce7678768f17f9cdd0d334d8040fb086825`, `monitor` `ec3a5cb1b46956a8a1eefbfd673b433db01d753225bc662fbb254a1be537af16`.
- **Offline gates:** QEMU `charger` **35/35**, `flash` **28/28** (including equal-length deterministic partial-S1 write tear + retry, both `torn-set` & `torn-clear`, foreign BCB preservation, real post-settle BCB clear after refused write, tightened tail-padding bit-identity, dead-PID+starttime auto-relock, TERM mid-write relock), `rescue` **36/36**, `debian` **99/99**, `wifi` **73/73** (**271/271** total); **11/11** host boundary/fault groups (1,026 BCB cuts, exact DT match, G8-4 dry-exit faults, post-settle counter/`diskseq`/watchdog gates, cleanup failure propagation, `cpio-last` override invalidation); **2,558** live-runner self-test checks; Codex Round 4 independent audit `APPROVED FOR LIVE OPTION-B`.

### 17.4 Live Hardware Verification (Option B `recovery` `mmcblk0p2` + `para` BCB; `boot` `mmcblk0p25` Untouched)

- **RAM-only rescue gates (`boot_mainline7_debian_wifi.img` `4be2371e…`, `/data/.disable-debian` switch, explicit Stock `boot` pin `7,782,400` B `41e6e32dc0518bfff1bfd13093c0a2858519e8d00befdd8df234823fd07af416` — `214/214` checks passed, `0` failed, `0` warnings):**
  - **`attest`:** Verified `7.3.6-solis-wifi7`, `/sys/kernel/notes` (`0613293f…`), Build ID (`bbd13754…`), `charger`/`solis-flash`/`solis-rawio` SHA-256 & mode `0755`, `/etc/solis/kernel-notes.sha256` & `initramfs-variant = debian_wifi`, `default_ro_main=Y`, `force_ro=1`, `write_window=none`, 34 partitions RO, `0` eMMC mounts, `tainted=0`, `monitor` holding `/dev/watchdog`.
  - **`T-G8-L` (live charger dry soak):** `CHG_DRY_RUN=1 /etc/solis/charger` ran 6 ticks (~14 s), verified `eMMC force_ro=1 write_window=none parts=34 (SAFE)` every tick, accepted managed BQ25601 limits (`500000 / 480000 / 4352000`, `[auto] inhibit-charge`, `charge_guard=ok`, `Charging`), drove ET6034A LED ring (`bars=charging:8`, `red=off`), opened `mtk-pmic-keys`, left `/dev/watchdog` owned by `monitor`, and exited `0` in `0.2 s` on `TERM` confirming `auto [inhibit-charge]` and LEDs off.
  - **`T-G9-1` (status & dry runs):** `status`, `verify-img` (`21/21` rules ok), and `--dry-run` of `bcb-set`, `write-recovery` (`WINDOW=2112 22612`, `RECOVERY_BEFORE=match`), and `promote-step` (`STATE=S0 ACTION=bcb-set WINDOW=51264 1`, running kernel notes + variant matched) all succeeded with `write_window=none`, `force_ro=1`, `write_window_refused=0`, and `para`/`boot` untouched.
  - **`T-G9-2` (live `write-recovery --force` + trial boot):** Wrote `11,577,344` B to `mmcblk0p2` (`WINDOW=2112 22612`) via `solis-rawio O_DIRECT|O_SYNC`, verified `READBACK_SHA256 = 4be2371e…`, `LOCKED=yes`, `write_window_refused=0`, `para`/`boot` unchanged, then armed `next_boot=recovery` and booted the freshly rewritten `recovery` cleanly (new boot ID, uptime `5 s`, `next_boot` consumed to `normal`).
  - **`T-G9-3` (live `para` BCB round trip through real MT6739 LK):** Ran `solis-flash bcb-set` (`WINDOW=51264 1`, `ENV_v1`/`PICACHU` verified unchanged, `refused=0`, `LOCKED=yes`) -> plain `/usr/local/bin/reboot` with `next_boot=normal` -> **MT6739 LK booted mainline `recovery` solely via `para` BCB (`uptime 5 s`, `next_boot=normal`, BCB still `set`, `ENV_v1`/`PICACHU` unchanged)** -> ran `solis-flash bcb-clear` (validating Stock Android `boot` `41e6e32d…`, `512` zero bytes read back, `ENV_v1`/`PICACHU` unchanged, `refused=0`, `LOCKED=yes`) -> plain reboot -> completed normal Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, year `2026 UTC`, all-zero `para` sector 0).
- **L6 Debian + Wi-Fi live non-regression (after removing `/data/.disable-debian`):**
  - Booted Rev 21 `boot_mainline7_debian_wifi.img` (`7.3.6-solis-wifi7`, `/sys/kernel/notes` `0613293f…`, `tainted=0`, `default_ro_main=Y`, `write_window=3948544 11288543`, `write_window_refused=0`), `is-system-running=running`, `0` failed units, `0` kernel BUG/WARNING/lockup lines, `schedutil` (`16` OPPs), `solis-rtc` `native-mtk-s32 (writable)` (`2026 UTC`), `bq256xx-charger` (`ok/Charging/Good`, `state_red=0`), `watchdog0=active`, `wlan0` up (`gateway_ping=3/3`, `wifi_white=64`, `tainted=0`, `write_window_refused=0`), followed by clean `systemctl reboot` back to completed normal Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, clean `para` BCB, `boot` `41e6e32d…` untouched).
  - *(Physical battery-only off-state tests — `T-G3-5` and real USB-plugged off-state `mode=charger` — remain for the dedicated physical pre-cutover check.)*

---

## 18. Revision 22 — Native Linux Bluetooth (`btmtkstp` + BlueZ 5.82 over Shared CONSYS WMT/STP) (LIVE VERIFIED)

Revision 22 adds native Linux Bluetooth support on the `MT6625LN` CONSYS combo chip (`solis-wifi-r22`, 2 new Wi-Fi/CONSYS patches `0177`–`0178` on top of `solis-wifi-r21`, bringing `wifi.series` to 150 entries; base 66 patches unchanged at `base=8ad80c9018b236d88009db6864d5c8c4c7c21b17`, `wifi=538b9583d8bd4e14009a0fd1694d585d66a7af73`). It shares the `MT6739` `mtk_wcn_mainline` / `btif` / `wmt_drv` CONSYS transport safely alongside `wlan_drv_gen2` Wi-Fi with zero vendor blobs committed and strict Bluetooth address privacy.

### 18.1 Kernel Changes (`wifi7/patches/0177`–`0178`)

- **Patch `0177` (`misc: mediatek: connectivity: RCU STP callbacks, persistent bt_state, WMT length checks, and privacy`):**
  - **RCU-protected STP callback registration (`stp_exp.c`):** replaces bare function pointers in `mtk_wcn_stp_register_if_rx()`, `mtk_wcn_stp_register_event_cb()`, and `mtk_wcn_stp_register_tx_event_cb()` with `rcu_assign_pointer()` + `synchronize_rcu()` on unregister/replace so `btmtkstp` unload cannot race against in-flight BTIF/STP callbacks.
  - **Epoch-fenced STP TX & quick-PS TX wake-hold (`stp_core.c`, `psm_core.c`, `psm_core.h`):** exports `mtk_wcn_stp_tx_epoch()` and `mtk_wcn_stp_send_data_epoch()` so HCI frames from a stale or reset session return `-ESTALE` rather than crossing a WMT reset boundary. Adds synchronous `stp_psm_tx_wake_hold()` / `stp_psm_tx_wake_release()` / `stp_psm_tx_wake_signal()` called *before* acquiring `stp_psm->stp_psm_lock` so `stp_psmd` can complete `WAKEUP` (`7-0-2`) without lock inversion and hold quick-PS in `ACT` across frame submission (avoiding immediate quick-PS sleep on empty `hold_fifo`).
  - **Persistent `bt_state` & WMT hardening (`mtk_wcn_mainline.c`, `wmt_core.c`, `stp_dbg.c`, `mtk_btif.c`):** publishes read-only `/sys/module/mtk_wcn_mainline/parameters/bt_state` (`off`, `turning_on`, `on`, `turning_off`, `unknown`) with sticky `unknown` module-pinning on unconfirmed off; enforces strict WMT reply length and unacknowledged power-off accounting; strips raw HCI/STP payload hex dumps from `stp_dbg.c`, `stp_core.c`, `stp_sdio.c`, and `mtk_btif.c` so unit Bluetooth addresses never enter kernel logs.
- **Patch `0178` (`Bluetooth: mediatek: add btmtkstp HCI driver over CONSYS WMT/STP`):**
  - Adds `drivers/misc/mediatek/connectivity/bt/btmtkstp.c` (`CONFIG_MTK_COMBO_BT_HCI=m`, built alongside `bluetooth`, `rfcomm`, `bnep`, `ecc`, `ecdh_generic`, `kpp`, `cmac`, `algif_skcipher` — 15 total modules in `modules_wifi.cpio.gz`).
  - Implements an `hci_dev` transport over `BT_TASK_INDX` STP with H:4 reassembly (`h4_recv_buf`), bounded TX worker with epoch checks, `HCI_QUIRK_NON_PERSISTENT_SETUP` + `HCI_QUIRK_INVALID_BDADDR` handling (including early-open reconfiguration failure), and read-only `BT_Addr` firmware consumption (`0xFC1A` Set BD_ADDR + `0x1009` Read BD_ADDR verification without logging the address).
  - Leaves the controller unconfigured (`missing options: public-address`) and turns BT off cleanly whenever the staged address record is absent or vendor-default; refuses load when `mtk_wcn_mainline preflight_only=Y`; quarantines and reports `unknown` cleanly on unconfirmed power-off or whole-chip reset failures; adds `net/bluetooth/hci_core.c` support for preserving unconfigured-controller fallback cleanly.

### 18.2 Debian Userspace & Coexistence (`kernel7/debian/`)

- **Packages & defaults (`packages.txt`, `configure.sh`, `verify.sh`):** installs `bluez` (`5.82-1.1`, `bluetoothd` + `btmgmt`, 193 total packages); keeps `BT_MODE=off` and empty `BT_ADDRESS` by default in `0600 root:root` `/etc/solis/bt.conf`; blacklists `btmtkstp` in `/etc/modprobe.d/solis-bt.conf`; disables `bluetooth.service` and removes D-Bus auto-activation (`dbus-org.bluez.service`); enables `solis-bt.timer` (150 s boot delay, after `solis-wifi.timer` at 90 s).
- **Shared CONSYS accounting & lock (`usr/local/lib/solis/consys`, `wifi`, `bt`):** serializes Wi-Fi and Bluetooth lifecycle transitions under `/run/solis-consys.lock` with bounded command helpers, shared `/run/solis-consys/users` ownership records, durable unconfirmed-off latches in `/var/lib/solis/consys/`, safe `solis-wifi down --unload` (unloading CONSYS base modules only when no Bluetooth user or `btmtkstp` remains), and four independent off switches (`/etc/solis/bt-disable`, `/mnt/userdata/.disable-debian-bt`, `solis.nobt`, and crash-attempt auto-disable in `/var/lib/solis/bt/`).
- **Bluetooth address privacy:** classifies unit `nvdata` / `nvram` BinRegion or `bt.conf` `BT_ADDRESS` records without printing or persisting the address outside RAM (`/run/solis-bt/BT_Addr` `0600` + RAM firmware tree), validates single-line/raw-byte integrity, and atomically retires all RAM copies and scratch files whenever Bluetooth is down (with durable `retire-pending` recovery on sync failure).

### 18.3 Built Artifacts & Offline Verification

- **2× byte-reproducible `./kernel7/build.sh` (`kernel7/SHA256SUMS`):**
  - `boot_mainline7.img` (`9,738,240` B): `ee665b8d93e1918d5f4a90ecdc4fc3cafd03bd72b60609af7917fe3ae214ca9d`
  - `boot_mainline7_stage2.img` (`9,742,336` B): `a8812e044ee20c340b1f005c9809daa466f4847641c0a0d111d7a4e02c1aed39`
  - `boot_mainline7_debian.img` (`10,323,968` B): `d35868c56be69ef936444fe0135c96f40aa7ee75f37c3bd2ad3b26481e9822a3`
  - `boot_mainline7_debian_wifi.img` (`12,013,568` B): `346c83d980f468177f3d390aed3d9203799c224f535826544a10827e63aff405`
  - Base kernel (`7.3.6-solis`): Build ID `801747fb35fdd688fc9631442740960b3fedb5b5`, `/sys/kernel/notes` SHA-256 `63f28ec484cc4ee68afb3dec917166a015f15f4d03f819fa4b7360f41423c8d9`.
  - Wi-Fi+BT kernel (`7.3.6-solis-wifi7`): Build ID `e01030a021d402dcbb607f3579424cf5ab04b86f`, `/sys/kernel/notes` SHA-256 `5cb043e07d0af7ee5804f0fc53cd8cd8cc90db89353945d31954fcb5dd524cf0`.
- **2× byte-reproducible `./kernel7/debian/build.sh image`:**
  - `out/debian/debian.img` (`3,221,225,472` B, 193 packages): `562121d8f43177e0e517c80d8c145d60325ec8ebc56d4513bb3f877fbc9afaac`
  - `out/debian/debian.img.gz` (`102,759,168` B): `461e516027a603e60267b146625793c17a509022b5b32ecd7f69bb15687f9299`
- **Offline gates:**
  - Pristine `linux-7.3.6.tar.xz` replay via `tools/apply_patches.sh`: exact `TREE_SHA` (`base=8ad80c90…`, `wifi=538b9583…`).
  - `checkpatch.pl --strict`: `0` errors / `0` warnings / `0` checks on `btmtkstp.c`, `hci_core.diff`, and the `psm_core`/`stp_core` quick-PS wake-hold diff; `W=1 -Werror` clean on `btmtkstp.o`.
  - Host C ASan+UBSan suite (`run_bt_host_tests.sh`): **4,704/4,704** assertions, **301** fidelity checks, **4/4** negative controls, **152/152** strict mutants caught (`0` infra errors), **11/11** transport privacy rules + negative controls.
  - Shell & ARM `dash` / BlueZ 5.82 `btmgmt` suites: **1,643/1,643** checks, **160** negative controls, **46/46** real ARM `btmgmt 5.82` checks; verifier self-tests **5,552/5,552** + image tests **1,910/1,910** + **188/188** verifier mutants.
  - `./kernel7/debian/verify.sh`: **ALL CHECKS PASSED** (193 packages, 0 blobs, 0 global MACs, 0 BT addresses).
  - QEMU emulator suites against final `debian.img`: `bt` **128/128**, `wifi` **73/73**.

### 18.4 Live Hardware Verification (Option B `recovery` `mmcblk0p2`; `boot` `mmcblk0p25` Untouched)

- Flashed final reproducible `boot_mainline7_debian_wifi.img` (`12,013,568` B, `346c83d9…`) to `recovery` (`mmcblk0p2`) with exact SHA-256 readback (`boot` `mmcblk0p25` untouched at `408592b4…`), upgraded the device's `/data/debian.img` in place with `bluez 5.82-1.1` and the Rev 22 overlay while leaving `/etc/solis/wifi.conf` untouched, and ran `live_verify_r22.py --all --from-build --stay-up` (no `--force`, synthetic locally-administered unicast test address in tmpfs bind-overlay): **`245 passed, 0 failed/unknown/blocked, 2 warnings -> RESULT: ALL CHECKS PASSED`**.
- **`attest`:** Verified `7.3.6-solis-wifi7`, `/sys/kernel/notes` (`5cb043e0…`), Build ID (`e01030a0…`), all 10 overlay files and all 15 handed-over `.ko` modules (plus GNU build-IDs of loaded modules), `tainted=0`, `write_window_refused=0`, whole-boot ring buffer (`476` lines) + journal (`476` lines) clean from boot banner.
- **`step0_wifi`:** `solis-wifi.timer` (90 s) brought `wlan0` up (`wpa_state=COMPLETED`, `gateway_ping=3/3`, observed rails `vcn18=1 vcn28=0 vcn33_bt=1 vcn33_wifi=1 conn=on`) while `solis-bt.timer` (150 s) skipped cleanly (`btmtkstp` and `bluetooth` never loaded); `systemctl stop solis-wifi.service` returned all rails to `0/0/0/0 conn=off-0`.
- **`step1_unconf` (`BT_MODE=mgmt`, empty `BT_ADDRESS`):** `solis-bt` classified the unit's `nvdata` record as `vendor-default` without staging it; `btmtkstp` logged `BT function on`, `address record: missing`, `controller left unconfigured`, `BT function off OK`; `btmgmt --index 0 config` confirmed `missing options: public-address`; clean unload returned all rails to `0/0/0/0 conn=off-0` with zero RAM address files.
- **`step2_bt_only` (`BT_MODE=mgmt`, synthetic test address):** `btmtkstp` logged `BT function on`, `address record: usable`, `address programmed` (`0xFC1A` + `0x1009` readback verified); observed rails **`vcn18=1 vcn28=0 vcn33_bt=1 vcn33_wifi=0 conn=on`** (real silicon shares a single `vcn33_bt=1` vote across CONSYS/BT rather than `2`); `hci0` `UP RUNNING` (`powered br/edr`); live over-the-air BR/EDR discovery (`btmgmt find -b`) found **1 nearby Bluetooth device** in 12 s (`RX 608 -> 877 bytes / 30 -> 33 events`, `TX 654 -> 663 bytes / 30 -> 31 commands`, `err_rx=0`, `err_tx=0`); zero test-address matches across kernel log, journal, and status; clean unload + RAM retirement.
- **`step3_coex` (`solis-wifi` + `BT_MODE=on` with isolated tmpfs `/var/lib/bluetooth`):** brought up `wlan0` (`gateway_ping=3/3`) and then `solis-bt.service` + `bluetooth.service` (`bluetoothd`) simultaneously — `address programmed`, `hci0` powered, `bluetooth.service` active, observed rails **`vcn18=1 vcn28=0 vcn33_bt=1 vcn33_wifi=1 conn=on`**, simultaneous `wlan0` `gateway_ping=3/3` + `hci0` powered + `bluetooth.service` active; stopping `solis-bt.service` cleanly confirmed `BT function off OK` + `btmtkstp` unloaded while **`wlan0` remained up (`gateway_ping=3/3`, `vcn33_wifi num_users=1`)**; unmounted tmpfs `/var/lib/bluetooth` leaving on-disk state untouched; stopped Wi-Fi cleanly.
- **`step4_cleanup_return`:** `solis-wifi down --unload` cleanly unloaded all CONSYS modules (`btmtkstp`, `wlan_drv_gen2`, `wmt_chrdev_wifi`, `wmt_drv`, `btif`, `mtk_wcn_mainline`); **0 test-address matches** across `1,101` kernel log lines, `2,361` journal lines, `59` status lines, and `3,071` on-disk paths; whole-boot ring buffer (`1,102` lines) + journal (`1,100` lines) clean; `3/3` all-off rail samples (`0/0/0/0 conn=off-`); `tainted=0`, `write_window_refused=0`; clean `systemctl reboot` returned automatically to completed normal Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, all-zero `para` sector 0, `boot` untouched).
- *Note:* Phase 2 Bluetooth RF calibration (`0xFC79`/`0xFC93`/`0xFC7A`) remains optional future work; standard BR/EDR discovery and HCI operation work out of the box on stock firmware defaults.

### 18.5 Physical Battery-Only `T-G3-5` Pre-Cutover Verification (LIVE PASS + USB Hotplug Finding)

- **Procedure (Option B `recovery` `mmcblk0p2` `346c83d9…`, Stock Android `boot` `mmcblk0p25` untouched at `408592b4…`, `para` BCB all zeros):**
  - Booted Option-B Debian (`boot_id=c9706af1-72e6-4924-9ba5-a943125abdfa`, `mode=recovery`, `para` sector 0 all zeros), wrote `recovery` to `/sys/bus/platform/drivers/mt6357-pwrc/mt6357-pwrc/next_boot` (readback confirmed `recovery`), scheduled a 20 s delayed `systemctl poweroff`, and physically unplugged USB during the countdown.
  - All LEDs went completely dark on hardware `MT6357` `PWRHOLD` cut and stayed off on battery; with USB still unplugged, cold pressing the power button booted **mainline `7.3.6-solis-wifi7` (`recovery`) solely from the `MT6357` `RTC_PDN1` `BOOT_RECOVERY` mark** (captured in `console-ramoops-2`, `32,410` B):
    - `mt6397-rtc` restored exact wall time (`2026-11-28T23:41:28 UTC`) with `<= 1 s` drift across real battery power-off, cold boot, and return reboot (`HOST_UTC 23:49:03Z` vs `ANDROID_UTC 23:49:02Z`).
    - `systemd` reached `running` with `0` failed units, `0` kernel BUG/WARNING/Oops/lockup lines, `bq256xx-charger` managed charging (`ok`, `4352 mV / 480 mA / 500 mA`), `schedutil` (`1495 MHz`), `solis-powerbtn` short-press (`8/8` white bars) and 3 s hold clean reboot -> clean exitramfs unmount, `/dev/loop0` released, `mmcblk0p33` cleanly unmounted, `mmcblk0 force_ro=1`, `cpu0` parked at `962 MHz`, `bq256xx` CE inhibited.
    - Plain return reboot landed cleanly in Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, `boot` untouched `408592b4…`, `para` sector 0 all zeros); `/proc/pl_lk` confirmed `pdn1 = 0x0` (mark consumed by LK) and `without LPD`.
- **Pre-cutover finding caught by `T-G3-5` (battery cold-boot USB gadget attach):**
  - When cold-booting **on battery with USB unplugged**, `solis-usb-gadget` bound `musb-hdrc.2.auto` at `3.66 s`, and `bq256xx-charger` detected USB plug-in (`31.2 s`), unplug (`266.3 s`), and replug (`278.5 s`), **but `udc` remained `not attached`** and never enumerated on the host (`mt6739.dtsi` `&usb`/`&u2phy` currently lack a `VUSB33` regulator supply / VBUS-driven attach path when Preloader/LK did not initialize USB on a battery cold-boot). Fixing battery cold-boot USB gadget attach is strongly recommended before Debian-only cutover.

---

## 19. Revision 23 — VBUS-Gated USB2 Peripheral Hotplug (Battery Cold-Boot Fix) (LIVE VERIFIED)

Revision 23 resolves the `T-G3-5` battery cold-boot USB gadget attach bug by driving MT6739 USB2 PHY UTMI session signalling and MUSB peripheral pull-up directly from real VBUS presence reported by the `BQ25601` charger (`solis-base-r23` `dfdf5e6dd`, 5 new base patches `0067`–`0071` on top of `solis-base-r21`, bringing the base series to 71 patches; `solis-wifi-r23` `8659f38a8` rebases the 150 Wi-Fi/BT patches unchanged).

### 19.1 Root Cause (Confirmed on Real Silicon)

- Live Part A1 telemetry on Rev 23 confirmed the board-level hardware wiring:
  - At boot handover on a cable-in boot, `mtk-tphy` inherited `DTM1=0x00003f2f (forced 0xf)` with `ACR6=0x00000488 (vbuscmp 0)` and `DMON1=0x2a200000 (ad_vbusvalid 0)`.
  - Even after enabling the analog VBUS comparator (`ACR6=0x00100482 vbuscmp_en 1`) with 5 V VBUS physically present, `DMON1` still read `0x2a20ff50 (ad_vbusvalid 0, ad_sessend 1, ad_bvalid 0, ad_avalid 0)`.
- On the Solis Lite PCB, external VBUS is wired to the `TI BQ25601` charger and `MT6357` `CHRDET` interrupt, not to the MT6739 USB2 PHY analog VBUS comparator. Cable-in boots previously worked only because Preloader/LK left `DTM1` forced valid; on a battery cold-boot LK never forced `DTM1`, leaving MUSB permanently offline even after USB was plugged in.

### 19.2 Architecture (5-Patch Base Series `0067`–`0071`)

- **`0067` (`bq256xx_charger`):** Always emits `power_supply_changed()` on managed `MT6357_IRQ_CHRDET_EDGE` transitions even when the charge guard remains in `HOT`/`COLD`/`LATCHED`/`DEADLINE`, so VBUS consumers never miss plug/unplug edges.
- **`0068` (`dt-bindings`):** Documents `mediatek,mt6739-tphy`, `mediatek,force-vbus`, `mediatek,mt6739-musb`, and `vbus-power-supply` (restricted to `dr_mode: peripheral`).
- **`0069` (`phy-mtk-tphy`):** Adds opt-in `mediatek,force-vbus` mapping PHY `power_on`/`power_off` to atomic UTMI session `VALID`/`SESSEND` (`DTM1`), restores hardware control on exit, logs boot handover registers and exposes read-only debugfs state (`vbus`) torn down safely via LIFO `devm_add_action_or_reset`.
- **`0070` (`musb` core + `mediatek` glue):**
  - Gates `musb_pullup()` natively on `musb->softconnect && (!musb->vbus_gated || musb->vbus_active)` (avoiding `usb_udc_vbus_handler()`'s pre-bind `gadget->connected` lockout and `soft_connect` bypass).
  - Registers the `vbus-power-supply` notifier and `device_link_add(DL_FLAG_AUTOREMOVE_CONSUMER)` before `musb_gadget_setup()` with a single serialized workqueue, bounded rechecks, fail-closed sampling (`ONLINE == 1 || 2`), and balanced teardown (`pre_exit` + `cancel_work_sync(&musb->vbus_detach_work)` before `musb_gadget_cleanup()`, `flush_delayed_work(&musb->gadget_work)` after `usb_del_gadget_udc()`).
  - Publishes `musb->g.irq` (renaming `musb->nIrq` -> `musb->irq`), adds `.udc_async_callbacks` + `vbus_lock`/`synchronize_irq()` fencing in `musb_gadget_stop()`, caches gadget driver pointers across unlocked callbacks, serializes `musb_restore_context()` `POWER`/`INTRUSBE`/`DEVCTL` restores under `musb->lock`, publishes `pullup_pending` at request time, resyncs the glue via `vbus_resync` after deferred core detach recovery, and masks/ignores host/OTG-only `MUSB_INTR_SESSREQ` and `MUSB_INTR_CONNECT` throughout gated peripheral mode (preserving exact ungated behavior).
- **`0071` (`mt6739-skyroam-solis-lite-stage2.dts`):** Opts Stage 2 / Debian / Wi-Fi into `mediatek,force-vbus` (`&u2port0`) and `vbus-power-supply = <&charger>` (`&usb`). **Stage 1 (`mt6739-skyroam-solis-lite.dts`) is completely untouched** (zero opt-in properties).

### 19.3 Offline Verification & Independent Audit (Gate 1 `GO`)

- **7-round adversarial code review (Codex):** Explicit **Gate 1 `GO`** with zero remaining defects.
- **Style, schemas & builds:** `checkpatch.pl --strict --show-types` **0 errors / 0 warnings / 0 checks** on all 5 patches; `W=1 KCFLAGS=-Werror` clean across 7 configs (`build-arm`, `build-arm-wifi`, `nodbg`, `nopsy`, `hostonly`, `gadgetonly`, `tusb6010`); `dt_binding_check` and `dt-validate` clean on Stage 1, Stage 2, Wi-Fi, and pruned ODM-merged DTBs; zero new kernel-doc warnings.
- **Host & mutation suites (ASan + UBSan):** T-PHY registers **63,579,473/63,579,473** + lifetime **35/35**, MUSB real-core/UDC/glue suite **640/640**, BQ25601 edges **23/23** + managed suite **30/30**, live verification scripts **161/161** (`ShellCheck 0.11.0` clean), and **128/128** mutants killed by named assertions (**0** signals).
- **Pristine tarball replay:** `./kernel7/tools/apply_patches.sh` reproduced `base=1f1406ff6e4eb644c363b1df008de0844378cc6a` and `wifi=6a1dcdca6e8b250fca07fd4290546dc950960b7d` cleanly from `linux-7.3.6.tar.xz`.
- **2× clean byte-reproducible builds (`./kernel7/build.sh`):** 4/4 boot images byte-for-byte identical across clean rebuilds (`mkbootimg_solis.py check --dtbo` passed on all 4):
  - `boot_mainline7.img`: `aa4ef8e13b55f40f07fe032aa9be6a458e95ec0fd2b9d53a6534240967029cb9`
  - `boot_mainline7_stage2.img`: `681418a7026d77b577f74fa49be67e078a563385e6fdf44a7ba82c41069ddcc4`
  - `boot_mainline7_debian.img`: `ac103c6b090327fa438c291e80cc7e4f0178594dc1b0ef01f4c8f5bc56d7ff05`
  - `boot_mainline7_debian_wifi.img`: `f83ca0422bb24f0b462d1a844afa7c9cb85994fb5f556a7e309d2aa4bbb5a913`
- **QEMU non-regression (rebuilt `-M virt` Rev 23 kernel):** **371/371** checks passed (`rescue` 36/36, `debian` 99/99, `charger` 35/35, `wifi` 73/73, `bt` 128/128).

### 19.4 Live Hardware Verification (Option B `recovery` `mmcblk0p2`; `boot` `mmcblk0p25` Untouched — PASS)

- Flashed Rev 23 `boot_mainline7_debian_wifi.img` (`12,019,712` B) to **`recovery` (`mmcblk0p2`) only** with exact SHA-256 readback (`f83ca042…`); Stock Android `boot` (`mmcblk0p25`) remained untouched (`408592b4…`).
- **Part A1 (`A1-r23-plugged`, cable attached):**
  - Fresh `1d6b:0104` high-speed enumeration on physical port, `rndis_host` + `cdc_acm` bound, DHCP lease + route + `ping 5/5`.
  - Allowlisted device snapshot passed raw-register verification (`27/27` lines kept, `0` dropped): `force-vbus: valid`, `mode: device`, `powered: 1`, `DTM1 0x00003f2f`, `ACR6 0x00100482 (vbuscmp_en 1)`, `BC12C 0x00000000`, `Power 0xf0 (softconn=1)`, `DevCtl 0x99 (session=1 vbus=3)`, `udc state=configured speed=high-speed`, `gadget_suspended=0`, `bq256xx-charger online=1 Charging`.
  - 50 MiB bulk transfer over USB gadget passed (`XFER_OK`); cleared `T-G3-5` Wi-Fi disabled marker (`solis-wifi enable`), brought up `solis-wifi` (`wlan0 operstate=up`, gateway ping `3/3`); `tainted=0`, `write_window_refused=0`, `0` kernel `WARNING`/`BUG`/`Oops` lines.
- **Part A4 (`A4-unplug-replug`, live 65 s electrical unplug & replug):**
  - `150 s` local recorder (`run 54-1125`, `97` samples spanning `149 s`, max gap `1.6 s`, `2,876/2,876` allowlist lines kept, `0` dropped) verified `hostx14 -> offx40 -> hostx37` (**PASS**).
  - Across all **40 consecutive unplugged samples (`61 s`)**: `force-vbus: sessend`, `mode: device`, `powered: 0`, `DTM1 0x00003f13 (vbusvalid 0 sessend 1 bvalid 0 avalid 0)`, `ACR6 0x00000482 (vbuscmp_en 0)`, `Power 0xa0 (softconn=0)`, `DevCtl 0x80 (session=0 vbus=0)`, `udc state=not_attached speed=UNKNOWN`, `usb0 operstate=down carrier=0`, `bq256xx-charger online=0 Discharging`, and **`musb_irqs count=368 -> 368` (`0` spurious IRQs while unplugged)**.
  - Replug re-enumerated cleanly at high speed (`480 Mbps`), restored DHCP/route/`ping 5/5`, and returned all raw registers to valid host-session state.
- **Part B (`B1-battery-cold-boot`, real battery-only cold-boot first attach — PASS):**
  - Powered completely off on battery (`next_boot=recovery`, USB unplugged before `MT6357 PWRHOLD` cut, all LEDs dark), cold-booted `7.3.6-solis-wifi7` on battery with USB unplugged (**zero** `0e8d:2000` MediaTek Preloader seen on USB), waited ~41 s, and plugged USB into the pinned physical port.
  - Boot handover confirmed untouched hardware state: `inherited DTM0 0x02040000 DTM1 0x00000000 ACR6 0x00900488 BC12C 0x00000000 DMON1 0x2ae00000 (forced 0x0, vbuscmp 1, chgdt 0, ad_vbusvalid 0)`.
  - `solis-usb-gadget` bound offline at `3.61 s` (`charge guard: standby`); on physical USB plug-in at `41.41 s`, `mtk-tphy` set `session valid (DTM1 0x00003e2e)`, `musb-mtk` logged `vbus online: enabling peripheral session`, and the host enumerated `1d6b:0104` at `480 Mbps` high speed (`43.51 s`, `ping 5/5`, `27/27` allowlist lines, `tainted=0`, `write_window_refused=0`, `0` kernel warnings/oopses).
  - Additional early-unplug observation: unplugging at `2.27 s` (before gadget bind) cleanly triggered `vbus offline`, and plugging in at `130.65 s` enumerated cleanly at `480 Mbps`.
- **Clean return to Stock Android 8.1 (`A5` & post-Part-B):**
  - `systemctl reboot` cleanly executed `solis-shutdown` (`Debian root unmounted`, `/dev/loop0 released`, `mmcblk0p33 unmounted cleanly`, `mmcblk0 force_ro=1`, `Restarting system`).
  - Verified normal Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, `para` sector 0 all zeros, `boot` `mmcblk0p25` untouched `408592b4…`, clean `console-ramoops-2`).
- *(Optional nice-to-have soak checks from `LIVE_TEST_PLAN.md` — wall-charger/host-suspend sub-checks B4b and 20-minute unplugged idle C4 — can be run anytime if desired; core battery cold-boot attach and electrical detach/replug are fully verified on real silicon.)*

---

## 20. Revision 24 — LK CCCI Modem Padding RAM Reclaim (+191.875 MiB on Normal Boot) (GATE 1 GO + GATE 2 LIVE NORMAL-BOOT VERIFIED)

Revision 24 recovers the **191.875 MiB (`0xbfe0000` bytes = `196,480 KiB`, 49,120 pages)** of unused modem padding memory that MediaTek's Little Kernel (LK) reserves inside the 256 MiB `mediatek,ccci` block (`0x62000000`–`0x71ffffff`) on a normal `boot` (`mmcblk0p25`) and marks `free_in_kernel=1` for Linux to release (`solis-base-r24` `fd21be162`, 2 new base patches `0072`–`0073` -> 73 base patches total; `solis-wifi-r24` `052388af8`, 1 new Wi-Fi config patch `0179` -> 151 Wi-Fi/BT patches total).

### 20.1 Motivation & Scope

- On Option-B `recovery` (`mmcblk0p2`) boots, LK does not load `md1img`, leaving `~991 MiB` usable (`MemTotal: 1,014,872 kB`).
- On a normal `boot` (`mmcblk0p25`) cutover, LK reserves 256 MiB (`0x62000000..0x71ffffff`) plus 1 MiB SMEM (`0x72000000`) and 12 MiB CCB (`0x76000000`), leaving mainline with only `~736 MiB` unless LK's `retrieve0..retrieve6` padding ranges are returned to the page allocator (the remaining `~64 MiB` stays locked RO/protected by ATF EMI MPU regions).
- Because this device has no physical SIM card slot (cloud-vSIM only), the LTE modem remains off; releasing LK's `free_in_kernel=1` ranges at `subsys_initcall` restores normal-boot RAM to `~932 MiB` (matching Stock Android's `927 MiB`) without loading any modem driver.
- `CONFIG_MTK_LK_CCCI_RECLAIM` defaults to `n` (off in Stage 1, Stage 2, and base Debian `solis_defconfig`) and is enabled only in `arch/arm/configs/solis_wifi.config` (`0179`), with a `mtk_lk_ccci_reclaim=off` kernel command-line kill-switch. On recovery boots (absent or all-zero `/chosen/ccci,modem_info_v2`) and non-`mediatek,mt6739` machines it is a completely silent no-op.

### 20.2 Architecture (`0072`–`0073` Base + `0179` Wi-Fi Config)

- **`0072` (`ARM: devtree: pass actual DTB physical address to early_init_dt_verify()`):** Fixes an upstream ARM32 bug where `setup_machine_fdt()` passed `__pa(FDT_VIRT_BASE(__atags_pointer))` (wrong linear translation of the `0xff800000` fixmap address, e.g., `0x7f802000` instead of `0x48002000` on QEMU) into `early_init_dt_verify()`. Passing `__atags_pointer` makes `initial_boot_params_pa` match the true physical DTB span reserved by `setup_arch()`.
- **`0073` (`soc: mediatek: add LK CCCI modem padding memory reclaim`):** Built-in `drivers/soc/mediatek/mtk-lk-ccci-reclaim.c` (`__init`/`__initdata`/`__initconst` throughout; 0 bytes runtime `.text`/`.data`/`.rodata`/`.bss`). Releases pages via a single `memblock_phys_free()` call per range (which in Linux 7.3.6 `mm/memblock.c:988-1005` both removes the range from `memblock.reserved` and calls `__free_reserved_area(..., -1)` / `free_reserved_page()` safely across LowMem and HighMem with no double-free), strictly after fail-closed all-or-nothing validation:
  - **Pre-merge exclusive BLOCK reservation (`RESERVEDMEM_OF_DECLARE`):** `node_validate()`/`node_fixup()`/`node_init()` (all returning `-ENODEV` so normal `of_reserved_mem` behavior is unchanged) capture `!memblock_is_region_reserved(base, size)` strictly on Pass 1 before `early_init_dt_reserve_memory()` merges BLOCK into `memblock.reserved`, catching any overlapping earlier reservation (kernel image, `swapper_pg_dir`, DTB, initrd, `elfcorehdr`, `mdesc->reserve()`).
  - **Boot-FDT `/reserved-memory` & SMEM validation:** Scans `initial_boot_params` directly via `libfdt` (immune to `CONFIG_OF_KOBJ=n` dropping disabled nodes), validates `#address-cells`/`#size-cells`/`ranges`, exact single-tuple `reg` on `mediatek,ccci` nodes, all sibling `reg` tuples (including disabled nodes), plus dynamic regions via `of_reserved_mem_lookup()`, `/memreserve/`, DTB (`initial_boot_params_pa`), and initrd. Proves the SMEM tag block lies in `memblock.memory` with `MEMBLOCK_NOMAP` before `memremap(MEMREMAP_WB)` -> `kmemdup()` -> `memunmap()` (read-once copy, never written).
  - **Tag walker, `CHECK_HEADER` v6 layout parity & MPU/image cross-checks:** Enforces LK's exact packed tag layout (`tag_num <= 64`, 76-byte headers, 8-byte alignment, no duplicate required tags, `free_in_kernel == 1`), verifies `hdr_tbl_inf` (`BLOCK.start` + `mem_size` + `md1rom` load size + `md_img_size`), validates unique MPU region IDs (`0..23`), APC mask (`0x04ffffff`, domain codes `0..6`), whole-BLOCK AP domain 0 R/W access (`0`), full `md1rom`, `md1dsp` (`0xb8`/`0xbc`), and optional `drdi` (`0x16c`/`0x170`) / `ext_region` (`0x174`/`0x178`) containment in locked MPU regions with zero reclaim overlap, and recomputes all ranges using LK's exact 32-bit split algorithm and 4-split MPU budget.
  - **Two-pass PFN ownership check:** Verifies `CONFIG_ARCH_KEEP_MEMBLOCK`, `slab_is_available()`, `memblock_is_region_memory()`, `pfn_valid()`, `memblock_is_map_memory()`, `memblock_is_reserved()`, `PageReserved()`, `!folio_mapped()`, and `page_count() == 1` across every PFN of every range before releasing a single page.
- **`0179` (`ARM: configs: solis_wifi: enable MTK_LK_CCCI_RECLAIM`):** Enables `CONFIG_MTK_LK_CCCI_RECLAIM=y` in `arch/arm/configs/solis_wifi.config` only.

### 20.3 Offline Verification & Independent Gate 1 Audit (`GO`)

- **Multi-round independent audit (Codex Round 1 -> Round 2/3 fixes -> isolated Gate 1 `GO`):** Resolved Round 1 blockers `B1` (ARM32 `initial_boot_params_pa`), `B2` (pre-merge exclusive BLOCK reservation), majors `M1`–`M4` (SMEM `MEMBLOCK_NOMAP` proof, MPU permissions/IDs/full image extents including `md1dsp`/`drdi`/`ext_region`, boot-FDT `libfdt` scan for `CONFIG_OF_KOBJ=n`, scoped `W=1 -Werror`), and QEMU assertions; final Gate 1 audit reported **0 Blocker / 0 Major / 0 actionable Minor**.
- **Style & multi-config builds:** `checkpatch.pl --strict --show-types` **0 errors / 0 warnings / 0 checks** on `0072`, `0073`, and `0179`; `W=1 KCFLAGS=-Werror` clean on all added/changed objects (`mtk-lk-ccci-reclaim.o`, `devtree.o`, `setup.o`) across 7 configs (`build-arm-wifi`, `no-highmem`, `lpae`, `compile-test`, `of-kobj-n`, `no-keep-memblock`, `arm64`) + `solis_defconfig` invariance control (`0073` changes 0 objects when disabled); **0 section mismatches** across all 6 `vmlinux` and 3 `zImage` links.
- **Host, differential & mutation suites (ASan + UBSan + LSan, `-Werror`, kernel `libfdt`):** **102 tests, 3,119 checks, 0 failures** in each of 4 modes (32-/64-bit `phys_addr_t`, exact/slack allocations), **20,029/20,029** differential LK layout vectors matching `parse_md1_layout.py`, **67/67** Phase 0 reference tests, and **262/262 mutants killed by named assertions** (**0** signals, **0** survived, **0** invalid).
- **Dedicated ARM32 HighMem QEMU reclaim suite (`-M virt,highmem=off`, 1 GiB, LowMem boundary `0x70000000`):** **17 boots, 303 checks, 0 failures** — normal boot (`1` and `6` with `init_on_free=1`) reclaims exact **`+196,480 KiB`** (`Normal +40,928` pages, `HighMem +8,192` pages) with 872 MB fill/verify RAM stress (`0` bad words), untouched SMEM/CCB/CONSYS (`0x77800000+0x200000`), exact `initial_boot_params_pa == QEMU DTB` on every boot, silent recovery/other-machine no-ops, and live ARM32 refusals for `B1` (DTB in range, case `8a`/`8b`) and `B2` (kernel image in BLOCK, case `9a`/`9b`).
- **Pristine tarball replay:** `./kernel7/tools/apply_patches.sh` reproduced `base=2049ad9602483a292e375bf4227438f66852e073` and `wifi=5f1b4e4971961f045f79ebac3ad71ad8e4ca3e5e` cleanly from `linux-7.3.6.tar.xz`.
- **2× clean byte-reproducible builds (`./kernel7/build.sh`):** 4/4 boot images byte-for-byte identical across clean rebuilds (`mkbootimg_solis.py check --dtbo` passed on all 4; `CONFIG_MTK_LK_CCCI_RECLAIM` verified off in `build-arm` and `=y` in `build-arm-wifi`):
  - `boot_mainline7.img`: `a9f4b0247a38132a5f35559260bc30314531b66719248842f591ef640e5b4c68`
  - `boot_mainline7_stage2.img`: `56691c50b26dfa881107042ab807e20a60005443935a010042b1d897fdce361a`
  - `boot_mainline7_debian.img`: `5a74ad10953a8ef3e20b974991571d535c50ad19522a646ddcf877e1481348bc`
  - `boot_mainline7_debian_wifi.img`: `8fbe02c03a9336a341e3cb46e66241eb3e7e36a4c6607b6609751096527688da` (`12,025,856` B = `11.47 MiB`)
- **QEMU non-regression (rebuilt `-M virt` Rev 24 kernel):** **371/371** checks passed (`rescue` 36/36, `debian` 99/99, `charger` 35/35, `wifi` 73/73, `bt` 128/128).

### 20.4 Live Option-B `recovery` No-Op Sanity Boot (`mmcblk0p2`; `boot` `mmcblk0p25` Untouched — PASS)

- Flashed Rev 24 `boot_mainline7_debian_wifi.img` (`12,025,856` B) to **`recovery` (`mmcblk0p2`) only** with exact SHA-256 readback (`8fbe02c0…`); Stock Android `boot` (`mmcblk0p25`) remained untouched (`408592b4…`).
- Booted `7.3.6-solis-wifi7` (`CONFIG_MTK_LK_CCCI_RECLAIM=y`, `mtk_lk_ccci_reclaim_init` and `__of_table_mtk_lk_ccci` verified in `/proc/kallsyms`, `/sys/firmware/fdt` 85,983 B CRC-valid, USB `1d6b:0104` at `480 Mbps`):
  - `/proc/device-tree/chosen/ccci,modem_info_v2`: 48 zero bytes -> **`0` `mtk-lk-ccci-reclaim` log lines in `dmesg`** (silent recovery no-op).
  - `MemTotal: 1,014,872 kB` (unchanged full recovery RAM), `tainted=0`, `write_window_refused=0`, `systemd=running`, `0` kernel `WARNING`/`BUG`/`Oops` lines.
- Clean return via `systemctl reboot` (`solis-shutdown` unmounted Debian root, released `/dev/loop0`, cleanly unmounted `mmcblk0p33`, re-engaged `force_ro=1`, parked `cpu0` at `962 MHz`, stopped charge guard) to completed Stock Android 8.1 (`4.4.95+`, `ro.bootmode=normal`, `sys.boot_completed=1`, `para` sector 0 all zeros, `boot` untouched `408592b4…`, clean `console-ramoops-2`).

### 20.5 Live Normal-Boot Cutover & Gate 2 Hardware Verification (`boot` `mmcblk0p25` — PASS)

- Flashed Rev 24 `boot_mainline7_debian_wifi.img` (`12,025,856` B, `8fbe02c03a9336a341e3cb46e66241eb3e7e36a4c6607b6609751096527688da`) to **`boot` (`mmcblk0p25`)** with exact 5,872-block SHA-256 readback (`recovery` `mmcblk0p2` also verified holding `8fbe02c0…`, factory backup safely preserved in `dump/boot.img`) and triggered a normal `reboot`.
- **First live normal boot (`mode=normal`) with LK modem loaded & EMI MPU active:**
  - `/proc/device-tree/chosen/ccci,modem_info_v2`: `base=0x72000000`, `size=0xd90`, `version=2`, `tag_num=29`, `ld_flag=1` (exact match to offline fixture).
  - **`dmesg`:** `[    0.099385] mtk-lk-ccci-reclaim: reclaimed 7 ranges (196480 KiB) of LK modem padding` on the very first boot.
  - **`/proc/meminfo` & `/proc/zoneinfo`:** `MemTotal: 935,888 kB` (`914.0 MiB` — 9 MiB above Stock Android's `905 MiB`), `MemAvailable: 854,588 kB` idle (`Normal: 173,828` pages from `start_pfn 0x40000`, `HighMem: 60,144` pages from `start_pfn 0x70000`).
  - **`/sys/kernel/debug/memblock/reserved`:** Exactly the 7 protected LK MPU spans remained inside `0x62000000..0x71ffffff` (`0x62000000..0x6325ffff`, `0x63c00000..0x6400ffff`, `0x64800000..0x6650ffff`, `0x66520000..0x6652ffff`, `0x66540000..0x6656ffff`, `0x66600000..0x6660ffff`, `0x69000000..0x69c4ffff`), matching `lk_parity_check.txt` byte-for-byte.
- **Full-RAM fill-and-verify stress under active MT6739 EMI MPU (`nolibc` static ARM32 binary in `/run`):**
  - Allocated, wrote unique per-word patterns across, and verified **`847,249,408` B (`808 MiB`, `206,848` pages)** with **`unmapped=0`** and **`bad_words=0`**.
  - `/proc/self/pagemap` verified **`34,276` reclaimed pages** directly exercised across all 7 ranges (`retrieve0..5`: `100%` = `15,408 / 15,408` pages; `retrieve6`: `18,868 / 33,712` pages including **`1,540` real HighMem pages above `0x70000000`**), confirming AP R/W access under active EMI MPU Region 18 with `tainted=0` and `0` kernel warnings/oopses/bus aborts.
- **Normal-boot subsystems & unattended reboot:**
  - `solis-wifi up` brought `wlan0` cleanly up (`operstate=up`, gateway ping `3/3`, `0%` loss, avg `22.7 ms`, `MemAvailable: 833,144 kB`); `solis-battery` (`94%`, `4.315 V`, `30.5 C`, `guard: ok`, `1495 MHz`); `solis-rtc` (`native-mtk-s32`, `+0 s` offset).
  - Created `/etc/solis/disable-failsafe` and verified an unattended normal `systemctl reboot` cleanly executed `solis-shutdown` (`console-ramoops-2` clean) and returned straight into normal-mode Rev 24 Debian (`mode=normal`, `reclaimed 7 ranges (196480 KiB)`, `MemTotal: 935,888 kB`, `solis-failsafe` inactive, `tainted=0`, `write_window_refused=0`, `0` warnings/oopses).

---

## 21. Debian `.deb` Kernel & System Packaging (`kernel7/deb-kernel/`) (LIVE VERIFIED ON `trixie-backports` `7.3.4`)

To support standard Debian `dpkg` / `apt` kernel and userspace upgrades without requiring `dpkg-deb`/root on build hosts or non-essential runtimes on the lean Solis Lite Debian image, `kernel7/deb-kernel/` packages five reproducible `.deb` archives (`solis-boot-tools`, `solis-system`, `solis-archive-keyring`, `linux-image-<krel>`, and `linux-image-solis` metapackage), generates a GPG-signed static Debian archive via `make-apt-repo.py` (`pool/main/`, `dists/trixie/` with SHA-512 `InRelease` + `Release.gpg`, `solis-archive-keyring.pgp`, incremental `--merge`, and `gpgv`-verified live `fetch`), and includes a `workflow_dispatch` GitHub Actions workflow (`.github/workflows/build-deb-kernel.yml`) with an opt-in `publish_pages` job:

- **`solis-boot-tools_1.0-solis24_armhf.deb` (`435c2548…`):** Depends only on Essential Debian packages (`perl-base`, `gzip`, `coreutils`). Installs `/usr/lib/solis-boot/mkbootimg_solis` (pure `perl-base` LK packer, validator, and deterministic `newc` cpio module repacker), stage-3 `initramfs_debian.cpio.gz`, `/usr/sbin/solis-bootimg` (`build|verify|status|clean`), `/etc/kernel/postinst.d/zz-solis-bootimg` (sorts after DKMS hooks and dynamically repacks modules if `/lib/modules/<krel>/{updates,extra}` contains `.ko` files), and `/etc/kernel/postrm.d/zz-solis-bootimg`. Never modifies raw eMMC partitions automatically; stages LK-verified boot images atomically under `/var/lib/solis/pending-boot/`.
- **`solis-system_1.0-solis24_all.deb`:** Packages all Solis Lite userspace tools, systemd units, udev/networkd/modprobe/sysctl/sshd rules, the dynamic `/etc/update-motd.d/20-solis` login banner directly from `kernel7/debian/overlay/`, and the inactive DEB822 template `/usr/share/solis-system/solis-apt.sources.example`. User-editable `/etc/solis/*.conf` templates live under `/usr/share/solis-system/defaults/` and are installed in `postinst` only when absent (preserving edits and `0600` on `bt.conf`); `postinst` migrates the exact legacy Option-B static `/etc/motd` (`3933fb05…`) to empty without touching custom `/etc/motd` files.
- **`solis-archive-keyring_1.0-solis24_all.deb`:** Installs the public-only OpenPGP archive key (`/usr/share/keyrings/solis-archive-keyring.pgp`, 311 B, fingerprint `95DCCB3AF5CB12B9D0DE368EDC021A8D5129999B`, SHA-256 `20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6`) and `/etc/apt/sources.list.d/solis.sources` (`conffile`) for one-package `apt` setup and automatic future key renewals; CI verifies `cmp` against the imported signing secret key before publishing.
- **`linux-image-<krel>_<ver>_armhf.deb` & `linux-image-solis_<ver>_armhf.deb`:** Supports both `--source debian-backports` (primary target: fetches official `deb.debian.org` `trixie-backports` `linux-source-7.3`, verifies SHA-256 against `Packages.xz`, force-adds past Debian's Salsa `/*` `.gitignore`, applies two auto-gated pre-7.3.6 upstream compatibility patches in `backports-compat/` for `generic-adc-battery` and `net/bluetooth/hci_h4` when absent, applies all 73 base + 151 Wi-Fi/BT patches cleanly, sets `CONFIG_LOCALVERSION="+deb13-solis"` to match Debian's `<ver>+deb13-<flavour>` convention, cross-compiles `armhf`, and runs `mkbootimg_solis.py check --dtbo`) and `--source local` (`7.3.6-solis-wifi7`, `f1d8faac…`). `linux-image-solis` depends on the exact built `linux-image-<krel>` version and `solis-boot-tools` so `sudo apt full-upgrade` automatically follows future kernel version bumps.
- **Offline verification (`./kernel7/deb-kernel/test-deb-kernel.sh`):** **40/40 checks passed** (syntax checks, pure `perl-base` `mkbootimg_solis pack` byte-identical to `boot_mainline7_debian_wifi.img`, 5 negative fail-closed corruption rejections, 2× clean reproducible `.deb` + `apt` repo builds, `linux-image-solis` metapackage dependency check, `solis-archive-keyring` public-only key + `conffiles` check, simulated `solis-system` non-clobbering `postinst` + inactive `solis-apt.sources.example` + dynamic MOTD checks, simulated `postinst.d`/DKMS dynamic repacking/`postrm.d`, plus 19 ephemeral-GPG `make-apt-repo.py` tests covering `gpgv` `InRelease`/`Release.gpg` verification, `Release`/`Packages` hash verification, incremental `--merge`, loopback HTTP `fetch`, and tamper/conflict/missing-key fail-closed rejections).
- **Live real-silicon verification on official Debian `trixie-backports` `7.3.4-1~bpo13+1` (`7.3.4+deb13-solis`):**
  - Built `linux-image-7.3.4+deb13-solis_7.3.4-1~bpo13+1+solis24_armhf.deb` (`7ada7a24…`, `9,529,946` B) from Debian `linux-source-7.3_7.3.4-1~bpo13+1_all.deb` (`703e369d…`).
  - Installed `solis-boot-tools`, `linux-image-7.3.4+deb13-solis`, and `solis-system` via `sudo dpkg -i` on the live Solis Lite: `/etc/kernel/postinst.d/zz-solis-bootimg` packed and LK-verified `/boot/solis-boot-7.3.4+deb13-solis.img` (`12,019,712` B, SHA-256 `ef7a04c9d8d730eae55cb3cd32c3dd6041e594e003b16730f661f80e9ceeb4af` — byte-for-byte identical to the host ODM-overlay-checked build); `solis-system` preserved every `/etc/solis/*.conf` byte-for-byte (`bt.conf` `0600`) and migrated `/etc/motd` cleanly to dynamic `/etc/update-motd.d/20-solis`.
  - Flashed `ef7a04c9…` to `boot` (`mmcblk0p25`, exact SHA-256 readback; `recovery` kept on Rev 24 `7.3.6-solis-wifi7`) and booted live in normal mode (`mode=normal`): `uname -r` = `7.3.4+deb13-solis`, `.notes` SHA-256 matched `a889b8e6…`, Rev 24 reclaim logged `reclaimed 7 ranges (196480 KiB) of LK modem padding` (`MemTotal: 935,904 kB`, `MemAvailable: 855,100 kB`), `dpkg --purge` of the superseded kernel fired `/etc/kernel/postrm.d/zz-solis-bootimg` cleanly, `wlan0` brought up cleanly (`3/3` gateway pings, `0%` loss, avg `26.4 ms`), `btmtkstp` + `bluetooth` (`h4_recv_skb`) loaded and linked cleanly, `solis-battery` (`96%`, `4.353 V`, `28.9 C`), `solis-rtc` (`+0 s`), `tainted=0`, `write_window_refused=0`, `0` kernel warnings/oopses.

---

## 22. Native ext4 on `userdata` (Direct Mode) Next to the `debian.img` Loop (LIVE VERIFIED)

The stage-3 initramfs boots either layout of `userdata` (`mmcblk0p33`): Android's f2fs holding `debian.img` through `loop0` (**loop mode**), or an ext4 labelled `solis-debian` filling the partition (**direct mode**: all 5.3 GiB, no loop device, no f2fs checkpoint policy). No kernel, patch or kernel-config change. Packages are revision 25 (`1.0-solis25`, `+solis25`).

- **Guards before anything is touched (both modes):** `mmcblk.default_ro_main=Y`, `force_ro=1`, 512-byte sectors, hardware boot areas read-only (real board). The board's complete table `p1..p34` is read once into an inventory (the disk's device number, its `diskseq`, which must read as a number, and size; for every partition its number, name, start, size and device number, each `/dev` node required to be that device), from checked reads only: no overlap, `userdata` the only partition with that name and exactly at sectors `3948544+11288543`. The write window comes from these pinned values; the inventory is compared again before the hold is taken, a last time under the hold lock right before the first flag is cleared, and in the unlocked read-back, which also requires all 33 other partitions `ro=1` by number.
- **Single-device filesystems only:** before any mount or `e2fsck`, an f2fs must name no further device in either superblock (`devs[]` at byte 2201 of the superblocks at 1024 and 5120 all zero) and an ext4 (the partition, `debian.img`, a loop device in the rescue CLI) must have its own internal journal (`has_journal`, a journal inode, no journal device number or UUID, not a journal device); the ext4 rules are checked again after `e2fsck -p`, right before the read-write mount. Layout (`deb_classify`, shared with `solis-debian status`): both signatures read, both at once refused; for ext4 the exact label, block size, a zero high word and a count that fits.
- **Nothing from `userdata` runs before the handover:** probes mount `ro,nodev,nosuid,noexec` (`noload` for ext4, `norecovery` for f2fs). `solis-guard inspect-root` looks `/sbin/init`, its program interpreter and `os-release` up with `openat2(O_PATH, RESOLVE_IN_ROOT | RESOLVE_NO_MAGICLINKS | RESOLVE_NO_XDEV)` on the mounted root (the kernel's own walk, confined to it; the `EAGAIN` such a walk through `..` returns when any rename or mount raced it, as the rescue monitor's heartbeat rename can, is retried up to 1000 times; `/usr/lib/os-release` is tried only when the lookup of `/etc/os-release` itself finds nothing there (`ENOENT`, `ELOOP`, `ENOTDIR`, the cases `rootcheck.py` treats as missing); any other lookup failure, and any failing `fstat` of what was found, is final), checks the type of what it found, and opens only a regular file for reading, through `/proc/self/fd` of that very descriptor (`O_NONBLOCK`, the inode compared again): a FIFO or a device node is never opened. Init and interpreter must be regular, executable 32-bit little-endian ARM EABI5 ELF (interpreter `ET_DYN` without one of its own), every `PT_LOAD` inside the file and no larger on disk than in memory, the entry point in executable file-backed code; `os-release` (at most 8 KiB) is read through its descriptor and only its `PRETTY_NAME` and `ID` are printed, as printable ASCII on one line each, like the found names, so the shell never opens a path from the image. `rootcheck.py` applies the same rules offline through `debugfs`: symlink targets bounded to 4096 bytes before they are read, anything `debugfs` reports in another form refused, names limited to what `debugfs` can be given exactly.
- **Direct mode:** `deb_unlock` marks the 33 siblings read-only (`BLKROSET`, each read back), sets the window and clears `force_ro`, then verifies all of it. `deb_attach` runs `e2fsck -p` on the partition (a journal replay alone exits 0; exit 1 needs a clean second run) and mounts `rw,noatime,errors=remount-ro`. `deb_handover` checks the handover directories, writes `/run/solis-boot.id`, masks `systemd-gpt-auto-generator` in `/run/systemd/system-generators` (systemd's highest precedence) and moves the API filesystems, moving them back if one fails; a failure half way is logged as irrecoverable.
- **What booted, measured:** the first thing `/init` does, before anything is mounted or written, is `solis-guard measure /`: SHA-256 over the unpacked rootfs in a canonical form (per entry in path order: path, mode, owner, device numbers, size, then a file's data or a symlink's target). `/run/solis-boot.id` records that `TREE_ID`, the base's `INITRAMFS_ID`, the `BOOT_BUNDLE_ID` and variant, the running kernel's notes digest, the layout, LK's boot mode and the root device.
- **Boot images (`mkbootimg_solis`, `build.sh`, `solis-bootimg`):** the stage-3 base initramfs is the same for every kernel (no notes, no variant; built and compiled in a directory of the run's own) and carries its own identity (`etc/solis/initramfs-id`). A boot image's ramdisk is the base followed by a bundle (`pack-bundle`) holding only `etc/solis/{initramfs-variant,kernel-notes.sha256,boot-bundle.id}`, `lib/modules/<krel>/` and the directories to them, never a name of the base; `boot-bundle.id` is the SHA-256 over the base identity, the kernel and DTB bytes, the bundle's content and the variant (`debian` or `debian_wifi`; `rescue` is the single-archive stage 1/2 ramdisk). `identity` reads a ramdisk strictly within fixed limits (64 MiB unpacked, 20000 members, 32 MiB a file) and by the kernel's own unpacking rules (`init/initramfs.c`: the unpacker must be between entries where each gzip member ends; `lib/decompress_inflate.c` skips no gzip header field but a name): gzip members back to back, nothing before, between or after them, each `1f 8b 08` without flags and holding exactly one whole archive, found by trying every place a member could start after a whole one (`gzip -t` also takes members of other formats and trailing zero bytes, so those starts and a member that is still whole without its last byte are refused); `070701` only, zero padding, canonical relative names below directories already there, owner 0, modes of 16 bits, everything but a directory with one link and an inode number of its own (Linux hard-links the rest, device nodes too), symlink targets of at most 4096 bytes, devices only below `dev/` of the base, no FIFO or socket, one or two archives; it recomputes the bundle identity and the tree the kernel unpacks (its built-in `dev`, `dev/console`, `root` first). `pack-bundle` keeps to the same limits and checks the base with its new bundle as `identity` would before publishing it; `pack-linux-image.sh` takes only a plain release without `..` (as `solis-bootimg` requires), a Debian version (`[epoch:]upstream[-revision]`, no empty revision) and a one-line description, and fails on a notes digest or module list it cannot make. The packaged candidate (`7.3.4+deb13-solis` from backports, `7.3.6-solis-wifi7` from the local tree) passes as `debian_wifi`; `build-deb.sh` checks it in both modes by running `solis-bootimg build` on the unpacked packages, and in local mode it equals `boot_mainline7_debian_wifi.img` byte for byte. Debian 13's armhf `perl-base`, `gzip` and `coreutils` give the same identities and bundle bytes as the host.
- **One time budget, a watchdog that is really serviced:** all `e2fsck` runs of a boot share a budget that ends `DEB_TEARDOWN_RESERVE` (30 s) before the 150 s watchdog-helper deadline; a run over its time gets TERM, 5 s later KILL, and is always waited for. The helper counts as started only once it has opened the watchdog, serviced it once and is still running. The shutdown take-down waits up to 3 s for its helper to report the same; without it, it takes only the reduced take-down (no unmount, no relock: remount read-only, sync, reboot; storage I/O like any other, with no time bound promised, under the watchdog the boot chain left running). In the rescue shell `attach`, `repair` and `fsck` get at most what is left before the rescue system's 600 s reboot, less the same reserve, and refuse to start with too little; started with `/run/stay-up` they hold a lease, a shared `flock` on `/run/solis-stay-up.lease` through descriptor 7, which their `e2fsck` inherits (as it does the maintenance lock; the timeout killer and the watchdog helper close both), so the monitor's deadline stays off until the command and all it started have ended, even if `/run/stay-up` goes and the command is killed. The monitor's relock after a dead owner runs in one background worker at a time (its PID and start time in `/run/solis-relock.run`), so a claim that waits in the kernel or a `force_ro` write that drains the MMC queue never stops the watchdog from being serviced; and when the deadline has passed while such a hold still waits for its relock (a leased repair killed, its `e2fsck` just ended), the reboot waits for that relock, at most 120 s from when it was first put off, the watchdog serviced all along, and says whether the hold was relocked or the grace ran out; it is put off only once that start is recorded in `/run/solis-deadline-cleanup` (written, renamed into place and read back, so a respawned monitor goes on from it) and kept in the monitor as well; if it cannot be recorded, there is no grace and the reboot comes at the deadline.
- **State and ownership:** every mount is recorded in `/run/solis-debian.state` before it is made; the clean-up works from that record, from what the process knows and from what is actually mounted at the paths stage 3 uses and every loop device on the image, so a mount whose record was lost is still undone, and failing to update the record never stops a clean-up. While a command works on the partition the hold is `pid=<pid>:start=<ticks> mmcblk0 mmcblk0p33`. If that process dies, the rescue monitor (maintenance lock free, nothing of the eMMC mounted in its view) relocks only through `solis-guard relock /dev/mmcblk0`: an exclusive claim on the whole disk, refused while anything holds any partition (a lazily unmounted filesystem, one in another namespace, a checker), so hold and state stay until the last user is gone, and both are removed after the full read-back. A successful `attach` hands the hold to the session (untagged) until `detach`. Writing the shutdown environment fails as a whole if any part of it fails.
- **Relock only with nothing left:** the take-down unmounts through `solis-guard umount-tree` and `umount-dev`, which read `/proc/self/mountinfo` themselves and decode each mount point exactly (`\040 \011 \012 \134`, any other escape refused) before passing it to `umount2`, only while a walk to that point ends in the very mount selected (`statx` `STATX_MNT_ID` and its device: a mount hidden below another one at the same point, and that other one, are left alone), reading the table again after each mount removed and with every mount made private first; nothing is detached lazily if a mount of a listed device is stacked on it, and `remount-ro-dev` checks afterwards that mountinfo shows each mount of the device read-only; `userdata`- and loop-backed mounts are unmounted synchronously and never lazily, checked by device number, and the eMMC is relocked with `solis-guard relock`, which holds an exclusive (`O_EXCL`) claim on `userdata` across writing `1` to the claimed disk's own `force_ro` (checked through `/sys/dev/block/<major:minor>`) and reading exactly `1\n` back through the descriptor it checked. Otherwise `NOT CLEAN`: remount read-only, sync, reboot. Rescue `detach` uses the same claim.
- **Userspace (`debian/overlay/`, `configure.sh`, `solis-system`):** `fstab` root by `LABEL=solis-debian`; `boot-report` names a direct root only when `/` is ext4 on `mmcblk0p33` by device number; the Wi-Fi/BT `/mnt/userdata` switches are absent in direct mode. `solis-system`'s `postinst` masks `systemd-gpt-auto-generator` in `/etc/systemd/system-generators/` only where nothing is, with a symlink to its own empty file `/usr/share/solis-system/gpt-auto-generator.mask` (systemd masks with an empty file); `postrm` removes only that symlink, so an administrator's file or own mask stays, even a `/dev/null` symlink put in its place later; `configure.sh` makes the same mask for fresh images. `solis-grow-root` opens `/` and `/dev/mmcblk0p33` (no symlink) once each and checks through those descriptors that the root is an ext4 mount of that device, then the pinned geometry, name, partition number, label, internal journal, window and writability; it runs `EXT4_IOC_RESIZE_FS`, `syncfs` on the root's descriptor, and reads the superblock back through the same device descriptor: an error of the resize, of the flush, or a changed block size or label or a count outside the old one and all of `userdata` is a failure whatever the block count shows (`resize2fs` cannot grow it: `CONFIG_BLK_DEV_WRITE_MOUNTED` is off).
- **Cutover gate (`solis-cutover-check`, on the device):** ready only if the loop root's backing file is the image on the pinned `userdata` (kernel backing device and inode); stage 3 recorded this boot in loop mode; LK reports the mode `normal` (no mode is not normal); both packages are `1.0-solis25` or newer, and every file used here (`mkbootimg_solis`, `solis-bootimg`, the base, `reference-images.sha256`, `solis-cutover-check`, `solis-grow-root`, the mask; the kernel package's zImage, DTB and notes) is a regular file with exactly one record in its package's `md5sums` that it matches, with `dpkg --verify` of the package succeeding and reporting none of them (it is silent about a file without a record, and exits 0 even when it reports one); the generator is masked as systemd decides it (an empty file or the null device `1:3`, symlinks followed, first of `/run`, `/etc`, `/usr/local/lib`, `/usr/lib`; another character device is refused; or `systemd.gpt_auto=0`) both for this boot and on disk (without `/run`); `solis-grow-root` is installed. The staged candidate is read once through one descriptor (opened without following a symlink or blocking, `fstat` a regular file of 1 byte to 24 MiB) into a private copy that every later step uses: exactly one valid LK image (`check`), a ramdisk `identity` accepts as the dual-mode stage 3, its kernel and DTB byte for byte those of the running release's kernel package (`kernel-id` of `/boot/vmlinuz-<release>` and its DTB, `dpkg --verify` intact), its notes the package's and the running kernel's, its base the installed `solis-boot-tools'`, and its unpacked tree the one this boot measured. The `boot` slot (`mmcblk0p25`, pinned geometry and device number, read through one descriptor whose `fstat` is that block device) holds exactly it; `recovery` (`mmcblk0p2`, read the same way) holds it too, or one of this release's reference boot images (`reference-images.sha256` = `kernel7/SHA256SUMS`), checked the same way. In local mode `build-deb.sh` builds the kernel first and refuses an `out/` initramfs that is not this source's.
- **Migration (`debian/migrate-to-ext4.sh`, host side only):** `seal-backup` records the SHA-256 of a full `mtk.py r userdata` backup of a single-device f2fs; `prepare --from-userdata` takes only a sealed, still matching backup, works on a reflink/sparse copy that is checked against the seal and as single-device again, requires a clean-unmount checkpoint and a passing `fsck.f2fs --dry-run`, and extracts `/debian.img` with `dump.f2fs`; `--from-image` takes any ext4 image. Every filesystem is checked to be single-device before a tool reads it and again after `e2fsck -f -y` and `resize2fs`. The tools (`e2fsck`, `resize2fs`, `dumpe2fs`, `debugfs`, the f2fs tools, `rootcheck.py`) run in `debian/sandbox.sh`: user, mount, PID, network, IPC and UTS namespaces, a tmpfs root (`pivot_root`, old root detached) with read-only `/usr` and the `/bin`, `/lib` links, an empty mount table, a `/dev` with only `null`, `zero`, `full`, `random`, `urandom` (each bound on its own), at `/work` either the script's private work directory or, for the checks of an image, a read-only tmpfs holding only that file (bound by itself, checked by device and inode after binding), never its directory; every mount of a host file `nodev,nosuid`, `/work` and `/tmp` `noexec` as well; no `/proc`, `/sys` or other host files; every descriptor above 2 closed (`close_range`); no capability left (bounding, permitted, effective, inheritable and ambient sets empty, `no_new_privs`); it refuses to run as root. The copy gets `e2fsck -f -y`, `resize2fs` to `1411067` blocks unless `--size keep` (refused if `resize2fs` leaves a last block group out), then `rootcheck.py` (the boot's rules plus the image payload of step 1: generator mask, `solis-grow-root`), which decides as the guard does at boot: os-release a regular file of at most 8192 bytes, `/usr/lib/os-release` only when `/etc/os-release` cannot be found; anything it cannot follow exactly is refused, never passed over; a mask is an empty file or the null device (`1:3` in the image, or `/dev/null`); `/dev/null/` or a path below it is no directory and so skipped, as systemd skips it (the next directory decides); any other mask path into `/dev`, `/run`, `/proc` or `/sys` is refused. `seal-backup` writes nothing if the hash command fails. The image and its checksum are published as one new `--out` directory with `RENAME_NOREPLACE`, never over anything; the printed commands check the read-back name before anything is written; a path with a comma is refused (mtkclient splits its arguments there). `verify-readback` compares a full 5,779,734,016-byte read-back with the image; `verify-restore` checks a restored `userdata` against the sealed backup. Cutover order: dual-mode boot image and revision 25 packages booted on `debian.img` (`solis-cutover-check` ready), clean poweroff, sealed backup, prepare, flash, read back, verify, boot; the backup is the way back.
- **Repository and tests (`make-apt-repo.py`, `fetch-published.sh`):** `fetch` keeps `InRelease`, `Release`, `Release.gpg` and every index with the pool and verifies the result; a site without a repository is an error unless `--allow-empty` (the workflow input `initial_publication`); `check-upgrade` verifies the published copy and refuses a missing or empty one, two candidates of one package and anything not strictly newer. `fetch-published.sh` verifies a kept copy before each use (fetching anew if that fails, one run at a time under `out/.published.lock`, the verified new copy exchanged with the old one in one `renameat2`), hands a caller a private verified copy (`--copy`), or uses `SOLIS_PUBLISHED_FIXTURE`; the tests take the published `1.0-solis24` set pinned by name and SHA-256 (`published-1.0-solis24.sha256`) from such a copy. `solis-bootimg` stages one generation at a time: `candidate.img` (copied from the image this run built and verified, never from its `--output` path), `.sha256` and `.meta` are written, synced and checked in a new directory beside `pending-boot`, which, a symlink, is switched to it in one rename (`flock` on `/var/lib/solis/.pending-boot.lock`, which `status` takes too); a plain staging directory of an older build is exchanged for that symlink in one `renameat2(RENAME_EXCHANGE)` (`mkbootimg_solis swap-path`, the syscall number of the running perl's own ABI: 382 on ARM, 316 on x86-64, 276 on the generic table), the link made before anything is touched; a reader sees one whole generation, never a mix and never nothing, whatever stops a build. The emulator cards are made one run at a time (`out/debian/qemu/.mkdisk.lock`) in a directory of the run's own and put in place whole, and the tests copy a card together with the files made with it (ramdisks, firmware pins) under a shared lock on the same file; the gate trio with its two ramdisks, and the Wi-Fi source card with its firmware files, are built as one group whose manifest (each file's device, inode, size and mtime) is removed before any of it is rebuilt and written only once all of it is in place, and the tests take nothing of a group that does not match its manifest; a hash that cannot be computed stops the run.
- **Offline verification (Codex Round 7 `GO`):** QEMU `test.py all` 907/907: fallback 57, rescue 36, debian 99, wifi 73, bt 128, charger 35, flash (`solis-flash`) 28, slow 23, direct 428. Direct covers, besides the earlier rounds' cases, the deadline reboot waiting for a killed leased repair's stalled relock, and (D13b) a relock that keeps failing while the start of its grace cannot be recorded (the marker's temporary name taken): no grace, the reboot at the deadline; D12 also refuses a fixture group with a file other than the one committed, and `fixture_group()` enforces exact expected member sets. Host: `test-solis-guard.sh` 111/111 (ARM and ASan/UBSan, plus a host build with an injected failing `fstat` of the `/etc/os-release` found, as `ENOENT`, `ELOOP` and `ENOTDIR`: final, no fallback), `test-migrate.sh` 93/93, `test-deb-kernel.sh` 53/53 (from an older plain staging directory, a build whose link cannot be made or whose exchange fails leaves the old candidate intact and nothing of its own, the next one converts it in one step; Debian 13 armhf `perl-base` exchanges a directory and a link with `swap-path`), `verify.sh` 72/72; ShellCheck clean on every changed script. Artifacts: `boot_mainline7.img` `5bc0e1f8…`, `boot_mainline7_stage2.img` `ac2c03a7…`, `boot_mainline7_debian.img` `bf206033…`, `boot_mainline7_debian_wifi.img` `7cbfb68d…` (boot bundle `9b6f6801…`), `initramfs_debian.cpio.gz` `365584b8…` (base identity `57913235…`), `debian.img` `cf94f7ae…`, `solis-boot-tools_1.0-solis25` `807b99a7…` and `solis-system_1.0-solis25` `f8ddc2c9…` (identical from local and backports builds), `linux-image-7.3.4+deb13-solis_7.3.4-1~bpo13+1+solis25` `80a5a59e…`.
- **Live real-silicon cutover (rev 25, `7.3.4+deb13-solis`):**
  - Published all 5 rev 25 packages (`debian-backports`, `rev=25`) to the signed GitHub Pages `apt` repo (GitHub Actions run `46668462475`; `make-apt-repo.py fetch` verified all 10 published `.deb` packages for rev 24 + rev 25 against `solis-archive-keyring.pgp`).
  - Upgraded on-device over Wi-Fi (`sudo apt full-upgrade`), which ran `/etc/kernel/postinst.d/zz-solis-bootimg` on MT6739 (migrating the legacy plain staging directory to symlink atomically via `swap-path`) and staged `/var/lib/solis/pending-boot/candidate.img` (`12,046,336` B, SHA-256 `84f989df3cc26a4a480b4c49ef6a906cab386f64c87c4665d0841e1332d04323`, `VARIANT=debian_wifi`, `BOOT_BUNDLE_ID=1bf6e1a2…`, `TREE_ID=250838d5…`, `KERNEL_NOTES=a889b8e6…`).
  - Flashed `84f989df…` to both `recovery` (`mmcblk0p2`) and `boot` (`mmcblk0p25`) with exact SHA-256 readback, booted in loop mode, and passed `sudo solis-cutover-check` (`11/11`, `ready`).
  - Clean `sudo systemctl poweroff`, dumped full `userdata` (`5,779,734,016` B) and sealed with `migrate-to-ext4.sh seal-backup` (`a88b3b00…`), ran `migrate-to-ext4.sh prepare --size keep` (verified clean f2fs `unmount` checkpoint, `fsck.f2fs --dry-run`, `dump.f2fs` extraction of `/debian.img`, `e2fsck -f -y`, `rootcheck.py`, producing `3,221,225,472` B / `786,432` blocks, SHA-256 `a146a314…`), flashed to `userdata`, and confirmed full `5,779,734,016` B readback byte-for-byte with `verify-readback`.
  - First direct boot on `/dev/mmcblk0p33` handed over in `5.58 s` (`DEB_MODE=direct`, `BOOT_MODE=normal`, zero loop devices, `force_ro=0`, `write_window=3948544 11288543`, all 33 sibling partitions and both hardware boot areas `ro=1`, `tainted=0`, `write_window_refused=0`, `0` failed systemd units, `solis-battery` `guard: ok`, `solis-rtc` `+1 s`).
  - `sudo solis-grow-root` expanded `/` online from `786,432` to `1,411,067` 4 KiB blocks (`5.3 GiB`, `504 MiB` used, `4.7 GiB` available; second invocation confirmed idempotent), `wlan0` and `sudo apt-get update` verified live in direct mode (all 15 kernel modules including `btmtkstp.ko` and `bluetooth.ko` present in `/run/solis-modules`), and an unattended `sudo systemctl reboot` recorded clean direct-mode teardown in `/sys/fs/pstore/console-ramoops-0` (`solis-shutdown: leaving Debian (reboot, direct mode)`, `Debian root unmounted`, `mmcblk0p33 unmounted cleanly (exclusive claim held while relocking)`, `mmcblk0 force_ro=1`, `bq256xx-charger`: `charge guard: stopped`) followed by a hands-free `5.58 s` reboot (`5511 of 5511 MiB`, `e2fsck -p: ok (solis-debian: clean, 14110/360448 files, 170948/1411067 blocks)`, `tainted=0`, `write_window_refused=0`, `0` failed units, `wlan0` `up`).
