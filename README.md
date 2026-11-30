# Running Debian 13 on a Skyroam Solis Lite (`S018L`)

<p align="center">
  <img src="docs/solis-lite.jpg" alt="Skyroam Solis Lite" width="400">
</p>

I had an old 2019 **Skyroam (now SIMO) Solis Lite** sitting in a drawer and didn't know what to do with it, so I tried unlocking it and running Debian (with a modern kernel) on it.

Originally, the Solis Lite (`model S018L` / `sr39_solis2_lite`, FCC ID [`GVQS018L`](https://fccid.io/GVQS018L), later re-filed by SIMO Holdings Inc. as [`2A9UPS018L`](https://fccid.io/2A9UPS018L)) is a pocket **4G LTE virtual-SIM Wi-Fi travel hotspot** and **4,700 mAh USB power bank**. It has no physical SIM card slot (connectivity relies on Skyroam's paid cloud vSIM service) and ships with a stripped-down Android 8.1.0 image on an EOL Linux `4.4.95+` kernel.

Inside that orange puck, though, is a surprisingly capable little battery-backed Linux computer:

- **CPU:** MediaTek `MT6739V`, quad-core ARM Cortex-A53 up to 1.5 GHz (`armv7l`, NEON/AES/SHA1/SHA2/CRC32)
- **RAM:** 1 GB LPDDR3 (`~914 MiB` usable on a normal `boot` with Rev 24 reclaim; `~991 MiB` on a `recovery` boot)
- **Storage:** 8 GB eMMC 5.1 flash (`~5.3 GiB` userdata partition)
- **Wireless:** MediaTek `MT6625LN` dual-band 2.4 + 5 GHz 802.11a/b/g/n Wi-Fi + Bluetooth 4.2/BLE (+ GPS)
- **Power:** 4,700 mAh Li-Ion battery, MediaTek `MT6357` PMIC/RTC/AUXADC, and TI `BQ25601` I2C charger
- **UI & I/O:** 15 individual PWM LEDs (`ET6034A`), power button, USB-C gadget port (RNDIS Ethernet + CDC ACM serial)

This repository contains the full lab notes, rooting tools, reproducible kernel patch stack, and Debian packaging pipeline to unlock the unit and run **Debian 13 (`trixie`, `armhf`) on a patched Debian `trixie-backports` `7.3` kernel (`7.3.4+deb13-solis`)** (plus a pinned mainline `7.3.6` reference tree) with dual-band Wi-Fi, native Bluetooth, supervised battery charging, persistent RTC, CPUfreq/thermal management, LED/button control, battery cold-boot USB hotplug, and standard `.deb` / `apt` kernel and userspace upgrades.

> **AI-assisted development note:** Most of the kernel patches, driver forward-ports, userspace tooling, and test suites in this repository were written and iteratively audited with the help of AI coding agents (using separate implementing and adversarial-review agents, host/mutation test suites, QEMU emulation, and step-by-step verification on real hardware).

> **Disclaimer (observed on this 2019 unit & Oct 2025 stock firmware):** On this unit, the `MT6739V` Preloader reported `Target config: 0x0` (`SBC`, `SLA`, `DAA` all `False`), exposed MediaTek Preloader (`0e8d:2000`) for ~2-3 seconds on cold USB plug-in, shipped with `CONFIG_MTK_DM_VERITY_OFF=y` (no `verify` flags in fstab, no `vbmeta`), and included an unstripped `/system/bin/adbd`. Other manufacturing batches or firmware revisions may differ: always verify your own `printgpt` and back up all partitions before flashing.

---

## 1. What Works Today on Debian 13 (`7.3.4+deb13-solis`)

Debian 13 (`trixie`, `armhf`) boots directly from the normal `boot` partition (`mmcblk0p25`) with a Debian `trixie-backports` `7.3` kernel packaged as standard `.deb` archives (and can also be trial-booted non-destructively via **Option B** on the `recovery` partition, leaving Stock Android 8.1 untouched on `boot` as a safety net):

| Subsystem | Status (Rev 24) | Notes |
| :--- | :--- | :--- |
| **Debian kernel & packaging** | Working (`7.3.4+deb13-solis`) | Built from official Debian `trixie-backports` `linux-source-7.3` + 73 base patches (`0001`-`0073`) + 151 Wi-Fi/BT patches; packaged as `linux-image-<krel>`, `linux-image-solis`, `solis-boot-tools`, and `solis-system` `.deb`s with `/etc/kernel/postinst.d/zz-solis-bootimg` and signed GitHub Pages `apt` repo (`7.3.6` reference tree also supported); 0 taint, 0 warnings |
| **Rootfs & storage guard** | Working (Debian 13.8 `armhf`) | 3 GiB ext4 `/data/debian.img` on `userdata`; kernel `write_window` locks all other 35 eMMC partitions read-only |
| **Dual-band Wi-Fi (STA & AP)** | Working (`MT6625LN`) | Blob-free repo/image; runtime extraction from read-only `vendor` + `nvram`, `iw power_save`, LED indicators |
| **Bluetooth** | Working (`btmtkstp` + BlueZ 5.82) | Native HCI over shared CONSYS WMT/STP, BR/EDR discovery and Wi-Fi coexistence tested on hardware |
| **Battery, charging & thermal** | Working (`MT6357` + `BQ25601`) | Supervised charging guard (`4352 mV / 480 mA / 500 mA`), NTC thermal trips, CPUfreq (`schedutil`, 16 OPPs), `solis-battery` / `solis-charge` |
| **RTC & power button** | Working (`MT6397` + `mt6357-pwrc`) | Native persistent 32-bit RTC across battery power-off (`<= 1 s` drift), short-press LED gauge, 3 s hold reboot |
| **USB-C gadget & cold-boot hotplug** | Working (Rev 23) | VBUS-gated RNDIS (`172.16.42.1/24`, SSH) + CDC ACM console; battery cold-boot first attach and unplug/replug tested on hardware (`0` spurious IRQs while unplugged) |
| **LEDs & watchdog** | Working (`ET6034A` + `mtk-wdt`) | All 15 PWM LEDs controllable; hardware watchdog active across boot and shutdown |
| **LTE modem (`MD1`) & RAM reclaim** | Off + Rev 24 reclaim live | No physical SIM slot (Skyroam cloud-vSIM only); kept powered off; Rev 24 reclaims `+191.875 MiB` (`196,480 KiB`) of LK normal-boot padding (`914 MiB` usable RAM, `808 MiB` LowMem+HighMem stress verified on hardware) |

See [`kernel7/PORT_NOTES.md`](kernel7/PORT_NOTES.md), [`wifi7/WIFI_PORT_NOTES.md`](wifi7/WIFI_PORT_NOTES.md), and [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md) for the complete revision-by-revision engineering log, Debian packaging workflow, QEMU suites (371/371 checks), and hardware verification notes.

---

## 2. Hardware & Silicon Teardown

Verified across FCC filings (`GVQS018L`, `GVQS018`, `2A9UPS018L`), `mtkclient` probes, dumped images, and live Linux telemetry on this unit:

| Component | Identified Hardware | Evidence |
| :--- | :--- | :--- |
| **Board / Model** | `Y3919A-V1.1` / `S018` (`sr39_solis2_lite`) | Same PCB, schematic, and antennas as the **Solis X** (`GVQS018`), minus camera and with Bluetooth disabled in stock software (`GVQS018L` Cover Letter). |
| **SoC + Modem** | **MediaTek `MT6739V`** (`HW code: 0x699`, `subcode: 0x8a00`, `HW Ver: 0xcb00`, `SW Ver: 0x2`) | Quad-core Cortex-A53 running a 32-bit `armv7l` kernel (`bootopt=64S3,32S1,32S1`, `aes pmull sha1 sha2 crc32 neon vfpv4`) + integrated WorldMode LTE Cat 4 modem (`SR39_SOLIS2(LWTG_R3_6739)`). |
| **Wi-Fi / BT / GPS** | **MediaTek `MT6625LN`** | Marked on PCB in `2A9UPS018L` internal photo; dual-band 2.4 + 5 GHz 802.11a/b/g/n + BT 4.2/BLE + GPS. |
| **PMIC / Fuel Gauge** | **MediaTek `MT6357`** | PMIC AUXADC (`BATADC`, `ISENSE`, `VCDT`, `BAT_TEMP`, `TSX_TEMP`), `MT6397` RTC, `CHRDET` VBUS IRQ, `PWRHOLD` power-off. |
| **Battery Charger** | **TI `BQ25601`** (`i2c1` `0x6b`, `REG0B=0x11`) | Managed charging limits, VBUS `PG_STAT` source for Rev 23 USB peripheral hotplug. |
| **RAM + eMMC (eMCP)** | **1 GB LPDDR3 + 8 GB eMMC 5.1** (`0x1d2000000` bytes / 7.28 GiB) | This 2019 unit has an **SK Hynix `H8G4a2`** (`~991 MiB` usable on `recovery` boot; `905 MiB` + `679 MiB` zram on Stock Android). Other production batches used Kingston (2019 FCC) or Samsung `KMFN60012B` (2024 `2A9UPS018L`). |
| **Battery** | **4,700 mAh Li-Ion** (also acts as USB power bank) | Murata `NCP15XH103` NTC thermistor; 25-point OCV curve (`3.350..4.352 V`, `4243 mAh`). |
| **LEDs & Input** | **Etek `ET6034A`** (`i2c@11008000`, `1-0023`) + `mtk-kpd` | 15 individual PWM LEDs (`0..255`): `data_{red,white}`, `signal_{red,white}`, `wifi_{red,white}`, `state_red`, `state_bar0`..`state_bar7`. |
| **Stock OS & Kernel** | **Android 8.1.0** (`O11019`, security patch `2020-02-05`), **Linux `4.4.95+` `armv7l`** | `alps/full_sr39_solis2_lite/sr39_solis2_lite:8.1.0/O11019/1761749469:user/dev-keys` (recompiled Oct 29 2025 with Linaro GCC 6.3.1). |

### Storage Partition Highlights (Observed on This Unit)

| Partition | GPT Offset | Size | Filesystem / Notes |
| :--- | :--- | :--- | :--- |
| `boot` | (by name) | 24 MiB | Standard `ANDROID!` boot image (hosts active Debian `7.3.4+deb13-solis` kernel after normal-boot cutover; factory Android image + trailing MediaTek `cert1`/`cert2` records backed up in `dump/boot.img`) |
| `recovery` | (by name) | 24 MiB | Fallback / Option-B boot image slot (lets you trial-boot Debian without touching Stock Android on `boot`) |
| `lk` | (by name) | 1 MiB | MediaTek Little Kernel bootloader |
| `seccfg` | (by name) | 8 MiB | Bootloader lock state (SecCfgV4 hwtype V3) |
| `vendor` | `0x15000000` | 456 MiB | ext4, ~263 MiB free, no `verify` in fstab (supplies read-only `MT6625LN` firmware blobs at runtime) |
| `system` | `0x31800000` | 1 GiB | ext4 (4 KiB blocks), ~403 MiB free, no `verify`, no `metadata_csum` |
| `cache` | (by name) | 104 MiB | ext4, ~103 MiB free |
| `userdata` | `0x78800000` | 5.3 GiB | F2FS (`encryptable` in vendor fstab; unencrypted on this unit, ~5.2 GiB free before `debian.img`) |

*(Note: Vendor fstab also references `lk2`, `nvram`, `nvdata`, `nvcfg`, `odmdtbo`, `para`, `proinfo`, and `protect1`/`protect2`.)*

---

## 3. USB Modes Observed on This Unit

| Mode | USB VID:PID | Behavior |
| :--- | :--- | :--- |
| **Preloader (cold plug / hard reset)** | `0e8d:2000` | Appears on `/dev/ttyACM0` for ~2-3 seconds when plugged in powered-off or after a PMIC hard reset; caught by `mtkclient`. |
| **Off-mode charging (Stock)** | `0e8d:20ff` | Enumerates (`SerialNumber=0123456789ABCDEF`) with a minimal 7-byte dummy HID descriptor (`05 01 09 00 a1 01 c0`) while charging powered off. |
| **Booted Stock Android** | `0e8d:2044` | Composite gadget (`mass_storage,adb,acm`): empty Mass Storage LUN, ADB (`ff/42/01`), and CDC ACM `/dev/ttyACM0`. |
| **Mainline Linux Debian (Option B)** | `1d6b:0104` | High-speed composite gadget (`rndis_host` `172.16.42.1/24` + SSH, and `cdc_acm` `/dev/ttyACM0` console), VBUS-gated from the `BQ25601` charger. |

> **USB Power Tip:** If the battery is deeply discharged, plugging directly into a laptop USB port can trigger a brief kernel `over-current condition` warning while charging kicks in. Charge the puck for 10-15 minutes on a wall adapter (or use a powered USB hub) before flashing.

---

## 4. Step-by-Step Stock Android Root Procedure

All tooling is kept local in this workspace (pinned `mtkclient` commit reviewed: `a1e1b4d8c68e`).

### Step 1: Set up `mtkclient` in a local Python virtualenv

```bash
git clone https://github.com/bkerler/mtkclient.git
git -C mtkclient checkout a1e1b4d8c68e
python3 -m venv venv
./venv/bin/pip install pyusb pycryptodome pycryptodomex colorama pyserial
```

### Step 2: Check Preloader access, GPT layout, and target config

Start `mtkclient` first, then plug the powered-off Solis Lite into USB (or hold the Power button for ~12-15 seconds to trigger a PMIC hard reset while plugged in):

```bash
sudo ./venv/bin/python mtkclient/mtk.py printgpt | tee gpt_layout.txt
```

On this unit, Preloader reported:

```text
Target config: 0x0
    SBC enabled: False
    SLA enabled: False
    DAA enabled: False
    Root cert required: False
```

Record your exact `system` partition GPT start offset (`0x31800000` on this unit) before Step 4/5.

### Step 3: Back up factory partitions (before changing anything)

Dump the critical partitions (~22 MB/s over USB) and immediately record SHA-256 checksums:

```bash
mkdir -p dump
sudo ./venv/bin/python mtkclient/mtk.py r \
  boot,lk,lk2,seccfg,proinfo,nvram,nvdata,nvcfg,protect1,protect2,odmdtbo,recovery,vendor,system \
  dump/boot.img,dump/lk.img,dump/lk2.img,dump/seccfg.img,dump/proinfo.img,dump/nvram.img,dump/nvdata.img,dump/nvcfg.img,dump/protect1.img,dump/protect2.img,dump/odmdtbo.img,dump/recovery.img,dump/vendor.img,dump/system.img
(cd dump && sha256sum *.img > SHA256SUMS)
```

*(Note: Also consider backing up `para`, `tee1`, `tee2`, and the primary GPT via `mtk.py ro 0 0x8000 dump/gpt_head.bin`. Read-only `e2fsck -fn` on untouched `dump/system.img` and `dump/vendor.img` reports exit status 4 for benign inode-bitmap padding; do not run `e2fsck -y` on factory backups.)*

> **Security & Privacy Warning:**
> 1. Do **not** publish `dump/*.img`, `hwparam.json`, `work/adb_keys.orig`, or raw session logs: they contain device-unique identifiers (IMEI, MAC addresses, RF calibration, MEID, SOCID, eMMC CID, and factory public keys).
> 2. Once rooted with this patch, **any computer you plug this puck into via USB data gets unauthenticated `uid=0(root)` ADB with SELinux Permissive**. Do not plug the rooted puck into untrusted USB data ports (use a charge-only cable or wall brick).

### Step 4: Generate the root patches (`patch_solis.py`)

Exact edits (total **7 binary bytes + 3 property-value bytes**):
1. **Ramdisk `/init` (2 bytes, SELinux Permissive):** Parses the `newc` cpio archive directly to locate the 32-bit ARM `init` ELF (preserving every file mode, uid/gid, and symlink), then patches `security_setenforce` (vaddr `0x4e084`, offset `+8`):
   - Original Thumb-2: `04 46` (`mov r4, r0`) -> Patched: `00 24` (`movs r4, #0`)
   - Repacks `boot.img` with an updated SHA-1 header digest and explicitly zero-pads past the factory MediaTek `cert1`/`cert2` tail (`0x76c800`..`0x76d680`) so no stale signature records remain on flash (`work/boot_permissive.img`).
2. **`/system/bin/adbd` code (4 bytes, stay `uid=0` root):** `/system/bin/adbd` shipped unstripped. In `adbd_main` (vaddr `0xb660`, file offset `0x3660`), jump past the `minijail` UID/GID/capability drop to `0xb6c4`:
   - Original Thumb-2: `47 f0 ea f8` (`bl minijail_new`) -> Patched: `30 e0 00 bf` (`b 0xb6c4; nop`)
3. **`/system/bin/adbd` data (1 byte, disable RSA AUTH):** In `.data`, `auth_required` at vaddr `0xda124` (file offset `0xd1124`):
   - Original: `0x01` -> Patched: `0x00`
4. **`/system/etc/prop.default` (3 bytes in-place, exact 394-byte inode size):**
   - `ro.secure=1` -> `ro.secure=0`, `ro.adb.secure=1` -> `ro.adb.secure=0`, `ro.debuggable=0` -> `ro.debuggable=1`.

Because `/system` on this unit uses 4 KiB ext4 blocks with no `dm-verity` and no `metadata_csum`, patching only three 4 KiB blocks in-place avoids re-flashing 1 GiB and preserves all `security.selinux` extended attributes (`u:object_r:adbd_exec:s0`, `u:object_r:system_file:s0`).

Run the patcher (passing `--system-gpt-offset` if your `printgpt` differs from `0x31800000`):

```bash
./patch_solis.py --system-gpt-offset 0x31800000
```

It validates ext4 features, resolves logical-to-physical blocks via the ext4 extent table (`debugfs ex`), verifies every original byte, and writes all 4 outputs atomically with `0644` permissions:
- `work/boot_permissive.img`
- `work/sys_blk_adbd_code.bin` -> ext4 block `17509` -> eMMC offset `0x35c65000`
- `work/sys_blk_adbd_data.bin` -> ext4 block `17715` -> eMMC offset `0x35d33000`
- `work/sys_blk_prop.bin` -> ext4 block `31147` -> eMMC offset `0x391ab000`

### Step 5: Unlock bootloader & flash the root patches

Enter Preloader mode and run (use the exact `wo` offsets printed by `./patch_solis.py` for your dump):

```bash
# 1. Unlock bootloader (writes unlocked SecCfgV4 state)
sudo ./venv/bin/python mtkclient/mtk.py da seccfg unlock

# 2. Flash patched boot.img (SELinux Permissive)
sudo ./venv/bin/python mtkclient/mtk.py w boot work/boot_permissive.img

# 3. Patch the three 4 KiB blocks inside system (verify offsets from ./patch_solis.py)
sudo ./venv/bin/python mtkclient/mtk.py wo 0x35c65000 4096 work/sys_blk_adbd_code.bin
sudo ./venv/bin/python mtkclient/mtk.py wo 0x35d33000 4096 work/sys_blk_adbd_data.bin
sudo ./venv/bin/python mtkclient/mtk.py wo 0x391ab000 4096 work/sys_blk_prop.bin
```

### Step 6: Reboot out of DA mode

Running `mtk.py reset` can leave the puck halted in Download Agent mode because its internal 4,700 mAh battery stays connected. If USB does not re-enumerate as `0e8d:2044` within ~20 seconds, hold the Power button for ~12-15 seconds to force a PMIC hardware reset, then release (or press briefly to boot).

### Step 7: Open a root shell

Use the included zero-dependency Python USBDEVFS ADB client (`solis_adb.py`):

```bash
./solis_adb.py shell "id; echo SELINUX=\$(getenforce); uname -a"
```

Verified output:

```text
uid=0(root) gid=0(root) groups=0(root) context=u:r:shell:s0
SELINUX=Permissive
Linux localhost 4.4.95+ #92 SMP PREEMPT Wed Oct 29 22:55:39 CST 2025 armv7l
```

Regular-file transfer:

```bash
./solis_adb.py push local_file /data/local/tmp/remote_file
./solis_adb.py pull /data/local/tmp/remote_file local_file
```

---

## 5. Stock Android System Notes

- **RAM:** 905 MiB total (+ 679 MiB zram). Stock Android + Skyroam APKs (`com.android.systemui`, `launcher3`, `dialer`, `inputmethod.latin`, `silverhelper`, `solis20fwapp`, `SkyLogger`, audio/media/DRM/VoLTE) consume ~850 MiB at idle. Temporarily stopping Android and unloading `http_redirect`/`bwlist` frees RAM to `807 MiB` available.
- **Storage:** `/data` is a 5.3 GiB unencrypted F2FS partition (~5.2 GiB free on stock).
- **LEDs:** All 15 channels on Etek `ET6034A` (`1-0023`) respond to `0..255` brightness writes and kernel LED triggers (`timer`, `mmc0`, etc.).
- **Virtual SIM:** Exposes 3 logical slots (`persist.radio.multisim.config=tsts`, `gsm.sim.type=virtual`, `/data/simo_fs`) driven by Skyroam's proprietary cloud daemon (`osi`); there is no physical SIM tray on the device.

### Quick Stock Android Commands

```bash
# Set all 8 ring/bar LEDs to half brightness
./solis_adb.py shell "for i in 0 1 2 3 4 5 6 7; do echo 128 > /sys/class/leds/state_bar\$i/brightness; done"

# Assign flash disk activity trigger to data_white
./solis_adb.py shell "echo mmc0 > /sys/class/leds/data_white/trigger"

# Read battery status
./solis_adb.py shell "grep . /sys/class/power_supply/battery/capacity /sys/class/power_supply/battery/status /sys/class/power_supply/battery/health"

# Temporarily stop Android & Skyroam bloat (resets on reboot)
./solis_adb.py shell "stop; rmmod http_redirect bwlist 2>/dev/null; free -m"
```

---

## 6. Restoring Back to Factory Stock

Restore the backed-up `boot` and `system` partitions first, verify full readback checksums against `dump/SHA256SUMS`, and only restore `seccfg.img` (relocking the bootloader) after confirming stock `boot` + `system` match and boot cleanly:

```bash
# 1. Restore factory boot and system partitions (also restore dump/recovery.img if Option B was used)
sudo ./venv/bin/python mtkclient/mtk.py w boot dump/boot.img
sudo ./venv/bin/python mtkclient/mtk.py w system dump/system.img
# If Option B was used:
# sudo ./venv/bin/python mtkclient/mtk.py w recovery dump/recovery.img

# 2. Read back into a fresh temp dir and fail immediately on any read error or mismatch BEFORE relocking
VERIFY_DIR=$(mktemp -d) || exit 1
MANIFEST="$PWD/dump/SHA256SUMS"
# Include recovery in both commands below if Option B was used:
sudo ./venv/bin/python mtkclient/mtk.py r boot,system "$VERIFY_DIR/boot.img,$VERIFY_DIR/system.img" \
  && cmp -s dump/boot.img "$VERIFY_DIR/boot.img" \
  && cmp -s dump/system.img "$VERIFY_DIR/system.img" \
  && (cd "$VERIFY_DIR" && sha256sum -c --ignore-missing "$MANIFEST") \
  && echo "READBACK MATCHED" || { echo "MISMATCH OR READ ERROR - DO NOT RELOCK"; rm -rf "$VERIFY_DIR"; exit 1; }
rm -rf "$VERIFY_DIR"
# If Option B was used, also read back and verify recovery.img before relocking.

# 3. Only after exact match AND a confirmed stock boot, optionally restore locked seccfg
sudo ./venv/bin/python mtkclient/mtk.py w seccfg dump/seccfg.img
```

*(Note: Restoring `boot`, `system`, and `seccfg` leaves changes inside `/data` intact unless you also wipe/format `userdata`.)*

---

## 7. Debian 13 (`armhf`) Kernel Packaging & Build Deliverables (Rev 24)

### Primary Target: Debian `trixie-backports` `.deb` Packages & Signed `apt` Repo

All Debian packages build deterministically from scratch without root privileges or `dpkg-deb` via [`kernel7/deb-kernel/build-deb.sh`](kernel7/deb-kernel/build-deb.sh) (after `./kernel7/tools/bootstrap.sh`):

```bash
# Build from official Debian trixie-backports linux-source-7.3 (primary target)
./kernel7/deb-kernel/build-deb.sh --source debian-backports

# Or package the pinned mainline 7.3.6 reference tree
./kernel7/deb-kernel/build-deb.sh --source local
```

| Package (Rev 24) | Status | Contents & Role |
| :--- | :--- | :--- |
| **`linux-image-7.3.4+deb13-solis`** (`7.3.4-1~bpo13+1+solis24`) | Primary target (live on `boot` `mmcblk0p25`) | Patched official Debian `trixie-backports` `linux-source-7.3` (`zImage`, Solis DTBs, CONSYS/Wi-Fi/BT modules, `.notes` SHA-256 attestation); Rev 24 reclaim live (`935,904 kB`), `wlan0` + `btmtkstp` verified on hardware, `tainted=0` |
| **`linux-image-solis`** | Verified offline (`39/39` checks) | Metapackage depending on the latest `linux-image-<krel>` + `solis-boot-tools` so `sudo apt full-upgrade` automatically follows future kernel version bumps |
| **`solis-boot-tools`** (`1.0-solis24`) | Live on hardware (`dpkg -i`) | Depends only on Debian Essential packages (`perl-base`, `gzip`, `coreutils`); installs `/etc/kernel/postinst.d/zz-solis-bootimg`, `postrm.d` cleanup hook, LK boot packer/validator, and `solis-bootimg` CLI (stages LK-verified `/var/lib/solis/pending-boot/candidate.img` automatically; never touches raw eMMC inside `dpkg`/`apt`) |
| **`solis-system`** (`1.0-solis24`) | Live on hardware (`dpkg -i`) | All Solis Lite userspace tools (`solis-battery`, `solis-charge`, `solis-rtc`, `solis-wifi`, `solis-bt`, `solis-uplink`), systemd units, udev/networkd/modprobe rules, dynamic `/etc/update-motd.d/20-solis` banner, non-clobbering `/etc/solis/*.conf` defaults, and inactive `apt` template `/usr/share/solis-system/solis-apt.sources.example` |
| **`solis-archive-keyring`** (`1.0-solis24`) | Verified offline (`40/40` checks) | Installs the public OpenPGP archive key (`/usr/share/keyrings/solis-archive-keyring.pgp`, fingerprint `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B`) and `/etc/apt/sources.list.d/solis.sources` (`conffile`) for one-package `apt` setup and automatic future key renewals |

See [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md) for the signed GitHub Pages `apt` repository (`make-apt-repo.py` + `.github/workflows/build-deb-kernel.yml`) and one-time key/Pages setup.

### Reference Mainline `7.3.6` Boot Images & Debian 13.8 Rootfs

The pinned upstream `7.3.6` patch base and 3 GiB Debian root filesystem image build deterministically via `kernel7/tools/bootstrap.sh`, `kernel7/build.sh`, and `kernel7/debian/build.sh`:

| Deliverable | Status (Rev 24) | Artifact & Reproducible SHA-256 |
| :--- | :--- | :--- |
| **Stage 1 rescue** (`7.3.6-solis`) | Rebuilt Rev 24 (Stage 1 DTS untouched, reclaim off) | `kernel7/boot_mainline7.img` (`a9f4b0247a38132a5f35559260bc30314531b66719248842f591ef640e5b4c68`) |
| **Stage 2 rescue** (`7.3.6-solis`) | Rebuilt Rev 24 (VBUS-gated USB2, reclaim off) | `kernel7/boot_mainline7_stage2.img` (`56691c50b26dfa881107042ab807e20a60005443935a010042b1d897fdce361a`) |
| **Stage 3 Debian** (`7.3.6-solis`) | Rebuilt Rev 24 (VBUS-gated USB2, reclaim off) | `kernel7/boot_mainline7_debian.img` (`5a74ad10953a8ef3e20b974991571d535c50ad19522a646ddcf877e1481348bc`) |
| **Stage 3 Debian + Wi-Fi + BT** (`7.3.6-solis-wifi7`) | Verified on hardware (fallback slot `recovery` `mmcblk0p2`) | `kernel7/boot_mainline7_debian_wifi.img` (`8fbe02c03a9336a341e3cb46e66241eb3e7e36a4c6607b6609751096527688da`) |
| **Debian 13.8 `armhf` rootfs** (3 GiB ext4, 193 pkgs) | Tested on hardware + 371/371 QEMU checks | `kernel7/out/debian/debian.img` (`562121d8f43177e0e517c80d8c145d60325ec8ebc56d4513bb3f877fbc9afaac`) |

### Key Engineering Milestones (Rev 15 through Rev 24)
- **Clean-clone bootstrap & reproducible builds:** `kernel7/tools/bootstrap.sh` reproduces the toolchain, Alpine initramfs, and patched Linux `7.3.6` reference tree (`kernel7/patches/` `0001`-`0073` + `151` Wi-Fi/BT patches in `wifi.series`, `TREE_SHA`: `base=2049ad96…`, `wifi=5f1b4e49…`) from scratch. All 4 reference boot images build byte-for-byte identically across clean rebuilds, differing host umasks, `TZ`, and `LANG`, with zero vendor blobs, personal SSH keys, or real MAC addresses embedded.
- **CPUfreq, thermal, managed charging & RTC (Rev 16-21):** Full 16-OPP `schedutil` scaling (`403..1495 MHz`), supervised TI `BQ25601` charging guard (`4352 mV / 480 mA / 500 mA` with NTC temperature window, deadline latch, and `solis-charge`), native persistent `MT6397` 32-bit RTC (`solis-rtc`), power-button daemon (`solis-powerbtn`), off-mode charger supervisor, and atomic `solis-flash` partition/BCB promotion tooling.
- **Native Linux Bluetooth over shared CONSYS WMT/STP (Rev 22):** `btmtkstp` HCI driver + BlueZ 5.82 (`solis-bt`), sharing `MT6625LN` cleanly with `solis-wifi` under coordinated CONSYS rail reference counting and privacy-preserving runtime BT address staging.
- **VBUS-gated USB2 peripheral hotplug (Rev 23):** Solves battery cold-boot USB gadget enumeration on Solis Lite hardware (where VBUS is routed to the `BQ25601` / `MT6357` `CHRDET` rather than the MT6739 USB2 PHY analog comparator). Gates `musb` pull-up and `mtk-tphy` UTMI session directly on `bq256xx-charger` VBUS state (`0067`-`0071`), tested across pure battery cold-boot first attach (`DTM1` `forced=0x0` -> `480 Mbps` attach) and 65 s unplug/replug (`SOFTCONN=0`, `0` spurious IRQs while unplugged).
- **LK CCCI modem padding RAM reclaim (Rev 24):** Fixes ARM32 `initial_boot_params_pa` (`0072`) and adds a fail-closed, built-in `mtk-lk-ccci-reclaim` helper (`0073`, enabled in `solis_wifi.config` via `0179` with `mtk_lk_ccci_reclaim=off` kill-switch) that returns LK's `191.875 MiB` (`0xbfe0000` B) of unused normal-boot modem padding across LowMem and HighMem back to the page allocator after validating exclusive early reservation, boot-FDT ownership, SMEM `no-map` RAM, `CHECK_HEADER` v6 layout parity, MPU permissions/image extents, and per-PFN state. Verified across 17 ARM32 HighMem QEMU boots (`+196,480 KiB`, 262/262 mutants killed), as a silent no-op on Option-B `recovery`, and live on normal `boot` (`mmcblk0p25`: `reclaimed 7 ranges (196480 KiB)`, `MemTotal: 935,888 kB`, `808 MiB` word-for-word LowMem+HighMem RAM stress with `0` errors under active EMI MPU, live `wlan0` traffic, and unattended normal reboot).
- **Signed `apt` repository & Debian kernel automation (`kernel7/deb-kernel/`):** `build-deb.sh`, `mkdeb.py`, and `make-apt-repo.py` build and sign a full Debian archive (`pool/main/`, `dists/trixie/` with `InRelease` + `Release.gpg`, `solis-archive-keyring.pgp`) deployable to GitHub Pages via the opt-in `publish_pages` job in `.github/workflows/build-deb-kernel.yml`, letting the Solis Lite track new Debian `trixie-backports` kernels (`linux-image-solis`), `solis-boot-tools`, `solis-system`, and `solis-archive-keyring` with `apt` over Wi-Fi (`40/40` offline tests including ephemeral GPG signing, loopback HTTP `fetch`, and tamper rejection).
- **Default credentials & safety note:** Debian ships with default admin user `solis` (password `solis`, SSH password login restricted strictly to USB RNDIS `172.16.42.0/24`), passwordless root on USB CDC ACM `/dev/ttyACM0`, and a 600 s auto-reboot failsafe (`touch /run/stay-up` or `touch /etc/solis/disable-failsafe`).

---

## 8. Workspace Files

| Path | Tracked in Git? | Description |
| :--- | :--- | :--- |
| `README.md` | Yes | Overview, hardware teardown, root procedure, and mainline Linux summary |
| `docs/solis-lite.jpg` | Yes | EXIF-stripped photo of the Skyroam Solis Lite |
| `LICENSE` & `NOTICE` | Yes | GNU GPL-2.0-only license text (`LICENSE`) and license/provenance summary (`NOTICE`, noting dual GPL-2.0-only OR MIT on device tree files and zero vendor blobs) |
| `patch_solis.py` | Yes | Reproducible Stock Android root patcher (`boot.img` + 3 ext4 blocks in `system.img`) |
| `solis_adb.py` | Yes | Standalone zero-dependency Linux USBDEVFS ADB client (`shell`, `push`, `pull`) |
| `tools/verify-repro.sh` | Yes | Cross-umask / cross-TZ end-to-end reproducibility checker for `kernel7` + `debian` |
| `kernel7/` | Sources/patches/notes only | Mainline Linux `7.3.6` port (`PORT_NOTES.md`, `SOURCES.{sha256,urls}`, `patches/` `0001`-`0073` + `wifi.series`, `config/`, `initramfs/`, `debian/`, `deb-kernel/`, `tools/`, `SHA256SUMS`) |
| `.github/workflows/` | Yes | GitHub Actions workflow (`build-deb-kernel.yml`) for building `.deb` kernel and system packages from Debian `trixie-backports` or local `7.3.6`, and (opt-in) publishing the signed `apt` repository to GitHub Pages |
| `wifi7/` | Sources/patches/notes only | MT6739 CONSYS / MT6625LN Wi-Fi & BT port (`WIFI_PORT_NOTES.md`, `patches/` `0017`-`0179`, `firmware.pins`, `phase1/`, `phase2/`, `tools/`, `out/{MANIFEST.txt,RELEASE.txt,SHA256SUMS,boot_mainline7_wifi.sha256}`) |
| `dump/` | **No (private)** | Untouched factory partition backups (`boot`, `lk`, `seccfg`, `proinfo`, `nvram`, `odmdtbo`, `vendor`, `system`, `recovery`, `para`, `tee1`, `tee2`, `SHA256SUMS`) |
| `work/` & `ramdisk/` | **No (generated/vendor)** | Generated root-patch artifacts and unpacked vendor ramdisk |
| `mtkclient/` & `venv/` | **No (external/venv)** | Local `bkerler/mtkclient` checkout (`a1e1b4d8c68e`) and Python dependencies |
| `hwparam.json` | **No (private)** | Unit-unique `ME_ID`, `SOC_ID`, and eMMC `CID` |
| `**/logs_trial*/` | **No (private)** | Live hardware trial captures (dmesg, pstore, Wi-Fi scans; never commit) |
