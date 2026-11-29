# Hacking the Skyroam Solis Lite (`S018L`) — Root Shell Without Opening the Case

<p align="center">
  <img src="docs/solis-lite.jpg" alt="Skyroam Solis Lite running mainline Linux 7.3.6 Debian" width="420">
</p>

Complete lab notes, hardware findings, and reproducible tooling for unlocking a **Skyroam Solis Lite** 4G LTE virtual-SIM puck (`model S018L` / `sr39_solis2_lite`, FCC ID [`GVQS018L`](https://fccid.io/GVQS018L), later re-filed by SIMO Holdings Inc. as [`2A9UPS018L`](https://fccid.io/2A9UPS018L)) and getting a persistent, passwordless **`uid=0(root)`** ADB shell with **SELinux Permissive** over USB — **no case opening, no soldering, no UART/KCOL0 testpoints**.

> **TL;DR (observed on this 2019 unit & Oct 2025 firmware build):** On this unit, the `MT6739V` Preloader reported **`Target config: 0x0` (`SBC`, `SLA`, `DAA` all `False`)**, exposed MediaTek Preloader (`0e8d:2000`) for ~2–3 seconds on cold USB plug-in, shipped with **`CONFIG_MTK_DM_VERITY_OFF=y`** (no `verify` flags in fstab, no `vbmeta`), and included an **unstripped** `/system/bin/adbd`. Patching **7 binary bytes** (2 in ramdisk `/init`, 5 in `/system/bin/adbd`) **+ 3 property-value bytes** (`/system/etc/prop.default`) — written as a patched `boot` image plus three 4 KiB ext4 blocks — yielded permanent root ADB on a battery-backed quad-core ARMv7 puck with 1 GB RAM, 5.2 GB free flash, and 15 controllable I2C LEDs. *(Other manufacturing batches or newer firmware revisions may differ — verify your own `printgpt` and dumps before flashing.)*

---

## 1. Hardware & Silicon Teardown

Verified across FCC filings (`GVQS018L`, `GVQS018`, `2A9UPS018L`), `mtkclient` hardware probes, dumped images, and the live rooted Linux kernel on this unit:

| Component | Identified Hardware | Evidence |
| :--- | :--- | :--- |
| **Board / Model** | `Y3919A-V1.1` / `S018` (`sr39_solis2_lite`) | Same PCB, schematic, and antennas as the **Solis X** (`GVQS018`), minus camera and with Bluetooth disabled in software (`GVQS018L` Cover Letter). |
| **SoC + Modem** | **MediaTek `MT6739V`** (`HW code: 0x699`, `subcode: 0x8a00`, `HW Ver: 0xcb00`, `SW Ver: 0x2`) | Quad-core Cortex-A53 running a 32-bit `armv7l` kernel (`bootopt=64S3,32S1,32S1`, `aes pmull sha1 sha2 crc32 neon vfpv4`) + integrated WorldMode LTE Cat 4 modem (`SR39_SOLIS2(LWTG_R3_6739)`). |
| **Wi-Fi / BT / GPS** | **MediaTek `MT6625LN`** | Marked on PCB in `2A9UPS018L` internal photo; dual-band 2.4 + 5 GHz 802.11a/b/g/n + BT 4.2/BLE + GPS. Live kernel modules loaded: `wmt_drv`, `wmt_chrdev_wifi`, `wlan_drv_gen2`, `bt_drv`, `gps_drv`. |
| **PMIC / Fuel Gauge** | **MediaTek `MT6357`** | Device tree (`mediatek,mt6357_gauge`) + `/sys/class/power_supply/battery/*`. |
| **RAM + eMMC (eMCP)** | **1 GB LPDDR3 + 8 GB eMMC 5.1** (`0x1d2000000` bytes / 7.28 GiB) | This 2019 unit has an **SK Hynix `H8G4a2`** (`905 MiB` visible to Linux + `679 MiB` zram). Other production batches used Kingston (2019 FCC) or Samsung `KMFN60012B` (2024 `2A9UPS018L`). |
| **Battery** | **4,700 mAh Li-Ion** (also acts as USB power bank) | Live telemetry via `/sys/class/power_supply/battery/`. |
| **LEDs & Input** | **Etek `ET6034A`** (`i2c@11008000`, `1-0023`) + `mtk-kpd` | 15 individual PWM LEDs (`0..255`): `data_{red,white}`, `signal_{red,white}`, `wifi_{red,white}`, `state_red`, `state_bar0`..`state_bar7`. Button input on `/dev/input/event1`. |
| **OS & Kernel** | **Android 8.1.0** (`O11019`, security patch `2020-02-05`), **Linux `4.4.95+` `armv7l`** | `alps/full_sr39_solis2_lite/sr39_solis2_lite:8.1.0/O11019/1761749469:user/dev-keys` (recompiled Oct 29 2025 with Linaro GCC 6.3.1). |

### Storage Partition Highlights (Observed on This Unit)

| Partition | GPT Offset | Size | Filesystem / Notes |
| :--- | :--- | :--- | :--- |
| `boot` | (by name) | 24 MiB | Standard `ANDROID!` boot image + trailing MediaTek `cert1` (`0x76c800`) / `cert2` (`0x76d0b0`) records |
| `lk` | (by name) | 1 MiB | MediaTek Little Kernel bootloader |
| `seccfg` | (by name) | 8 MiB | Bootloader lock state (SecCfgV4 hwtype V3) |
| `vendor` | `0x15000000` | 456 MiB | ext4, ~263 MiB free, no `verify` in fstab |
| `system` | `0x31800000` | 1 GiB | ext4 (4 KiB blocks), ~403 MiB free, no `verify`, no `metadata_csum` |
| `cache` | — | 104 MiB | ext4, ~103 MiB free |
| `userdata` | `0x78800000` | 5.3 GiB | F2FS (`encryptable` in vendor fstab; mounted unencrypted on this unit, ~5.2 GiB free) |

*(Note: Vendor fstab also references `lk2`, `recovery`, `nvdata`, `nvcfg`, and `protect1`/`protect2` outside the 8-partition quick backup below.)*

---

## 2. USB Modes Observed on This Unit

| Mode | USB VID:PID | Behavior |
| :--- | :--- | :--- |
| **Preloader (cold plug / hard reset)** | `0e8d:2000` | Appears on `/dev/ttyACM0` for **~2–3 seconds** when plugged in powered-off or after a PMIC hard reset; caught by `mtkclient`. |
| **Off-mode charging** | `0e8d:20ff` | Enumerates (`SerialNumber=0123456789ABCDEF`) with a minimal 7-byte dummy HID descriptor (`05 01 09 00 a1 01 c0`) while charging powered off. |
| **Booted Android OS** | `0e8d:2044` | Composite gadget (`mass_storage,adb,acm`): empty Mass Storage LUN (`File-Stor Gadget 0404`), **ADB (`ff/42/01`)** (stock requires RSA key matching pre-baked `/system/etc/adb_keys`), and CDC ACM `/dev/ttyACM0` (factory AT daemon replying `SIMO AT COMMAND RESULT:INVALID COMMAND!`). |

> **USB Power Tip:** If the battery is deeply discharged, plugging directly into a laptop USB port can trigger a brief kernel `over-current condition` warning while charging kicks in. Charge the puck for 10–15 minutes on a wall adapter (or use a powered USB hub) before flashing.

---

## 3. Why Not OpenWrt / postmarketOS Out of the Box?

- **Stock `4.4.95+` kernel is EOL** (security patch level `2020-02-05`).
- **`MT6739` CCCI LTE modem** has no mainline Linux driver, while **`MT6625LN` Wi-Fi** is now forward-ported to mainline `7.3.6` in [`wifi7/`](wifi7/WIFI_PORT_NOTES.md) and integrated into our reproducible **Debian 13.8 `armhf`** image in [`kernel7/`](kernel7/PORT_NOTES.md).
- **Practical options:**
  1. **Keep stock `4.4.95+` kernel + stop Android/Skyroam bloat + Alpine `armv7` userspace** (retains stock LTE modem, BT/GPS, battery gauge; keep on USB-only or an isolated LAN/IoT VLAN).
  2. **Boot mainline Linux `7.3.6` + persistent Debian 13.8 `armhf` + dual-band Wi-Fi (STA & AP)** via Option B (`recovery` partition, leaving Stock Android intact on `boot` — see Section 8, [`kernel7/PORT_NOTES.md`](kernel7/PORT_NOTES.md), and [`wifi7/WIFI_PORT_NOTES.md`](wifi7/WIFI_PORT_NOTES.md)).

---

## 4. Step-by-Step Root Procedure

All tooling is kept local in this workspace (pinned `mtkclient` commit reviewed: `a1e1b4d8c68e`).

### Step 1: Set up `mtkclient` in a local Python virtualenv

```bash
git clone https://github.com/bkerler/mtkclient.git
git -C mtkclient checkout a1e1b4d8c68e
python3 -m venv venv
./venv/bin/pip install pyusb pycryptodome pycryptodomex colorama pyserial
chmod -R go-w venv
```

*(Keep restrictive permissions on `venv/` and `work/` — never run a world-writable virtualenv under `sudo`.)*

### Step 2: Check Preloader access, GPT layout, and target config

Start `mtkclient` first, then plug the powered-off Solis Lite into USB (or hold the Power button for ~12–15 seconds to trigger a PMIC hard reset while plugged in):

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

### Step 3: Back up factory partitions (before changing anything!)

Dump the critical partitions (~22 MB/s over USB) and immediately record SHA-256 checksums:

```bash
mkdir -p dump
sudo ./venv/bin/python mtkclient/mtk.py r \
  boot,lk,lk2,seccfg,proinfo,nvram,nvdata,nvcfg,protect1,protect2,odmdtbo,recovery,vendor,system \
  dump/boot.img,dump/lk.img,dump/lk2.img,dump/seccfg.img,dump/proinfo.img,dump/nvram.img,dump/nvdata.img,dump/nvcfg.img,dump/protect1.img,dump/protect2.img,dump/odmdtbo.img,dump/recovery.img,dump/vendor.img,dump/system.img
(cd dump && sha256sum *.img > SHA256SUMS)
```

*(Note: Our initial session dumped `boot`, `lk`, `seccfg`, `proinfo`, `nvram`, `odmdtbo`, `vendor`, and `system`. For an even more complete backup before heavy experimentation, include `lk2`, `recovery`, `nvdata`, `nvcfg`, `protect1`, `protect2`, and the primary GPT via `mtk.py ro 0 0x8000 dump/gpt_head.bin`. Also note: read-only `e2fsck -fn` on untouched `dump/system.img` and `dump/vendor.img` reports exit status 4 for benign inode-bitmap padding; do **not** run `e2fsck -y` on your factory backups.)*

> **Security & Privacy Warning:**
> 1. Do **not** publish `dump/*.img`, `hwparam.json`, `work/adb_keys.orig`, or raw session logs — they contain device-unique identifiers (IMEI, MAC addresses, RF calibration, MEID, SOCID, eMMC CID, and factory public keys).
> 2. Once rooted with this patch, **any computer you plug this puck into via USB data gets unauthenticated `uid=0(root)` ADB with SELinux Permissive**. Do not plug the rooted puck into untrusted USB data ports (use a charge-only cable or wall brick).

### Step 4: Generate the patches (`patch_solis.py`)

Exact edits (total **7 binary bytes + 3 property-value bytes**):
1. **Ramdisk `/init` (2 bytes — SELinux Permissive):** Parses the `newc` cpio archive directly to locate the 32-bit ARM `init` ELF (preserving every file mode, uid/gid, and symlink), then patches `security_setenforce` (vaddr `0x4e084`, offset `+8`):
   - Original Thumb-2: `04 46` (`mov r4, r0`) → Patched: `00 24` (`movs r4, #0`)
   - Repacks `boot.img` with an updated SHA-1 header digest and explicitly **zero-pads past the factory MediaTek `cert1`/`cert2` tail (`0x76c800`..`0x76d680`)** so no stale signature records remain on flash (`work/boot_permissive.img`).
2. **`/system/bin/adbd` code (4 bytes — stay `uid=0` root):** `/system/bin/adbd` shipped **unstripped**. In `adbd_main` (vaddr `0xb660`, file offset `0x3660`), jump past the `minijail` UID/GID/capability drop to `0xb6c4`:
   - Original Thumb-2: `47 f0 ea f8` (`bl minijail_new`) → Patched: `30 e0 00 bf` (`b 0xb6c4; nop`)
3. **`/system/bin/adbd` data (1 byte — disable RSA AUTH):** In `.data`, `auth_required` at vaddr `0xda124` (file offset `0xd1124`):
   - Original: `0x01` → Patched: `0x00`
4. **`/system/etc/prop.default` (3 bytes in-place, exact 394-byte inode size):**
   - `ro.secure=1` → `ro.secure=0`, `ro.adb.secure=1` → `ro.adb.secure=0`, `ro.debuggable=0` → `ro.debuggable=1`.

Because `/system` on this unit uses 4 KiB ext4 blocks with no `dm-verity` and no `metadata_csum`, patching only the three 4 KiB blocks in-place avoids re-flashing 1 GiB and preserves all `security.selinux` extended attributes (`u:object_r:adbd_exec:s0`, `u:object_r:system_file:s0`).

Run the patcher (passing `--system-gpt-offset` if your `printgpt` differs from `0x31800000`):

```bash
./patch_solis.py --system-gpt-offset 0x31800000
```

It validates ext4 features, resolves logical-to-physical blocks via the ext4 extent table (`debugfs ex`), verifies every original byte, and writes all 4 outputs atomically with `0644` permissions. On this firmware build:
- `work/boot_permissive.img`
- `work/sys_blk_adbd_code.bin` → ext4 block `17509` → eMMC offset `0x35c65000`
- `work/sys_blk_adbd_data.bin` → ext4 block `17715` → eMMC offset `0x35d33000`
- `work/sys_blk_prop.bin` → ext4 block `31147` → eMMC offset `0x391ab000`

### Step 5: Unlock bootloader & flash the patches

Enter Preloader mode and run (use the exact `wo` offsets printed by `./patch_solis.py` for your dump!):

```bash
# 1. Unlock bootloader (writes unlocked SecCfgV4 state)
sudo ./venv/bin/python mtkclient/mtk.py da seccfg unlock

# 2. Flash patched boot.img (SELinux Permissive)
sudo ./venv/bin/python mtkclient/mtk.py w boot work/boot_permissive.img

# 3. Patch the three 4 KiB blocks inside system (verify offsets from ./patch_solis.py!)
sudo ./venv/bin/python mtkclient/mtk.py wo 0x35c65000 4096 work/sys_blk_adbd_code.bin
sudo ./venv/bin/python mtkclient/mtk.py wo 0x35d33000 4096 work/sys_blk_adbd_data.bin
sudo ./venv/bin/python mtkclient/mtk.py wo 0x391ab000 4096 work/sys_blk_prop.bin
```

### Step 6: Reboot out of DA mode

Running `mtk.py reset` can leave the puck halted in Download Agent mode because its internal 4,700 mAh battery stays connected. If USB does not re-enumerate as `0e8d:2044` within ~20 seconds:
- **Hold the Power button for ~12–15 seconds** to force a PMIC hardware reset, then release (or press briefly to boot).

### Step 7: Open a root shell

Use the included zero-dependency Python USBDEVFS ADB client (`solis_adb.py` — supports `shell_v2` exit codes, atomic `pull`, strict `push` verification, and `--serial`):

```bash
./solis_adb.py shell "id; echo SELINUX=\$(getenforce); uname -a"
```

Verified output:

```text
uid=0(root) gid=0(root) groups=0(root) context=u:r:shell:s0
SELINUX=Permissive
Linux localhost 4.4.95+ #92 SMP PREEMPT Wed Oct 29 22:55:39 CST 2025 armv7l
```

Regular-file transfer (not recursive directories):

```bash
./solis_adb.py push local_file /data/local/tmp/remote_file
./solis_adb.py pull /data/local/tmp/remote_file local_file
```

---

## 5. Live System Findings (Observed vs. Tested)

- **RAM (tested):** 905 MiB total (+ 679 MiB zram). Stock Android + Skyroam APKs (`com.android.systemui`, `launcher3`, `dialer`, `inputmethod.latin`, `silverhelper`, `solis20fwapp`, `SkyLogger`, audio/media/DRM/VoLTE) consume ~850 MiB at idle. Temporarily stopping Android + unnecessary native daemons and unloading `http_redirect`/`bwlist` freed RAM to **`807 MiB` available** (`797 MiB` strictly free) and noticeably increased net battery charge current (`135` → `464`).
- **Storage (observed):** `/data` is mounted as a **5.3 GiB unencrypted F2FS** partition with **5.2 GiB free** on this unit.
- **LEDs (tested):** All 15 channels on Etek `ET6034A` (`1-0023`) respond to `0..255` brightness writes and kernel LED triggers (`timer`, `mmc0`, `battery-charging-blink-full-solid`, etc.).
- **Buttons (observed):** `mtk-kpd` on `/dev/input/event1` (`KEY_POWER`, `KEY_VOLUMEUP`, Aux/Reset).
- **Networking & Radios (observed, not all end-to-end tested):**
  - `ap0` is up at `192.168.43.1/24` (`hostapd` + `dnsmasq`), and `wlan0` exists concurrently (AP+STA forwarding not yet tested).
  - `/dev/tun` is present (`CONFIG_TUN=y`).
  - Bluetooth (`/dev/stpbt`) and GPS (`/dev/stpgps`) kernel drivers load (pairing/location fix not tested).
  - Virtual SIM exposes 3 logical slots (`persist.radio.multisim.config=tsts`, `gsm.sim.type=virtual`, `/data/simo_fs`) — logical states only, not evidence of physical BYO-SIM operation.

---

## 6. Ideas & Starter Commands for Repurposing

### Control the 15 LEDs & kernel triggers

```bash
# Set all 8 ring/bar LEDs to half brightness
./solis_adb.py shell "for i in 0 1 2 3 4 5 6 7; do echo 128 > /sys/class/leds/state_bar\$i/brightness; done"

# Assign flash disk activity trigger to data_white (zero CPU)
./solis_adb.py shell "echo mmc0 > /sys/class/leds/data_white/trigger"

# Read battery status
./solis_adb.py shell "grep . /sys/class/power_supply/battery/capacity /sys/class/power_supply/battery/status /sys/class/power_supply/battery/health"
```

### Temporarily stop Android & Skyroam bloat (resets on reboot)

```bash
./solis_adb.py shell "stop; rmmod http_redirect bwlist 2>/dev/null; free -m"
```

### Enable USB RNDIS Ethernet gadget (host/device IP & routing still need manual setup)

```bash
./solis_adb.py shell "setprop sys.usb.config rndis,adb"
```

### Alpine Linux `armv7` chroot in `/data`

Push a compressed Alpine `armv7` minirootfs tarball with `./solis_adb.py push`, extract it inside `/data/alpine/` preserving ownership/permissions/symlinks (`tar -xpf`), add users/daemons to GID `3003` (`CONFIG_ANDROID_PARANOID_NETWORK=y`), bind-mount `/proc`, `/sys`, `/dev`, `/dev/pts`, and `chroot` in.

---

## 7. Restoring Back to Factory Stock

Restore the backed-up `boot` and `system` partitions first, **verify full readback checksums against `dump/SHA256SUMS`**, and only restore `seccfg.img` (relocking the bootloader) **after** confirming stock `boot` + `system` match and boot cleanly:

```bash
# 1. Restore factory boot and system partitions (also restore dump/recovery.img if Option B was used)
sudo ./venv/bin/python mtkclient/mtk.py w boot dump/boot.img
sudo ./venv/bin/python mtkclient/mtk.py w system dump/system.img
# If Option B was used:
# sudo ./venv/bin/python mtkclient/mtk.py w recovery dump/recovery.img

# 2. Read back into a fresh temp dir and fail immediately on any read error or mismatch BEFORE relocking!
VERIFY_DIR=$(mktemp -d) || exit 1
MANIFEST="$PWD/dump/SHA256SUMS"
# Include recovery in both commands below if Option B was used:
sudo ./venv/bin/python mtkclient/mtk.py r boot,system "$VERIFY_DIR/boot.img,$VERIFY_DIR/system.img" \
  && cmp -s dump/boot.img "$VERIFY_DIR/boot.img" \
  && cmp -s dump/system.img "$VERIFY_DIR/system.img" \
  && (cd "$VERIFY_DIR" && sha256sum -c --ignore-missing "$MANIFEST") \
  && echo "READBACK MATCHED" || { echo "MISMATCH OR READ ERROR - DO NOT RELOCK"; rm -rf "$VERIFY_DIR"; exit 1; }
rm -rf "$VERIFY_DIR"
# If Option B was used, you MUST also read back and `cmp -s` + `sha256sum -c` recovery.img before relocking!

# 3. Only after exact match AND a confirmed stock boot, optionally restore locked seccfg
sudo ./venv/bin/python mtkclient/mtk.py w seccfg dump/seccfg.img
```

*(Note: Restoring `boot`, `system`, and `seccfg` leaves any changes you made inside `/data` intact unless you also wipe/format `userdata`.)*

---

## 8. Mainline Linux `7.3.6` + Persistent Debian 13.8 `armhf` + Dual-Band Wi-Fi + Battery/Charger Telemetry (Verified Live!)

In addition to rooting stock Android `4.4.95+`, we built and **live-verified a reproducible 32-bit ARM mainline Linux `7.3.6` port** with **persistent Debian 13.8 `armhf`**, **dual-band 2.4 + 5 GHz Wi-Fi (STA + AP)**, and **read-only battery/charger/VBUS/NTC telemetry (`MT6357` AUXADC + `TI BQ25601` + `solis-battery`)** via Option B (flashed to the `recovery` partition, leaving rooted stock Android untouched on `boot` and booting Debian from `/data/debian.img` under a hardware eMMC write-window guard):

| Deliverable | Status (Rev 15) | Artifact & Reproducible SHA-256 |
| :--- | :--- | :--- |
| **Stage 1 rescue** (`7.3.6-solis`) | Verified live (Trial #3); rebuilt Rev 15 | `kernel7/boot_mainline7.img` — `dd435f46f220bb18dc21780ea9fdb4d1a9776b493af4c2a734fb35c9a198d51e` |
| **Stage 2 rescue** (`7.3.6-solis`) | Verified live (Trial #4); rebuilt Rev 15 | `kernel7/boot_mainline7_stage2.img` — `396870a7433e0bd134160aec1aaa40dbb1a253b28c02f6510f324b5c2430fd48` |
| **Stage 3 Debian** (`7.3.6-solis`) | Verified live (Trial #5b); rebuilt Rev 15 | `kernel7/boot_mainline7_debian.img` — `32c386ec35319b11837d1a6167d2ec036a4e56e4209db22bc179aaae1740023b` |
| **Stage 3 Debian + Wi-Fi** (`7.3.6-solis-wifi7`) | **Verified live (Rev 15: battery/charger/VBUS/NTC + STA + `iw power_save` + LEDs)** | `kernel7/boot_mainline7_debian_wifi.img` — `389816219c1ab28f35f3ddbd1ae4b2cfb0a5995e706c1e7ac85b6f214f3fc8d6` |
| **Debian 13.8 `armhf` rootfs** (3 GiB ext4, 187 pkgs) | **Verified live (Rev 15)** + 98/98 QEMU `debian` + 73/73 QEMU `wifi` tests | `kernel7/out/debian/debian.img` — `2fda12ed72ba9eed6646c2ab68fa21a9c8394f6f393c083f4cb30aec5ab3d12b` |

### Highlights (Rev 15)
- **Clean-clone bootstrap & 100% reproducible builds:**
  - `kernel7/tools/bootstrap.sh` (`kernel7/SOURCES.{sha256,urls}`, `kernel7/tools/{apk.lock,fetch_apk.sh,make_alpine_root.sh,apply_patches.sh}`) reproduces the entire toolchain, Alpine initramfs, and patched Linux `7.3.6` tree (`TREE_SHA`: `base=4e7ebb2f…`, `wifi=5f52a05f…`) from scratch without root privileges, and `tools/verify-repro.sh` validates cross-umask/TZ byte-for-byte reproducibility.
  - `kernel7/patches/` (`0001`–`0035`: MT6739 I2C stock parity `0025`, CPU/WDT telemetry `0026`, CONN pmdomain/reset/DTS `0027`–`0031`, and Rev 15 battery/charger telemetry `0032`–`0035`) + `kernel7/patches/wifi.series` (`145` Wi-Fi patches from `wifi7/patches/`, including Patch `0172` MAC redaction and Patch `0173` cfg80211 `WIPHY_FLAG_PS_ON_BY_DEFAULT` alignment).
  - All 4 boot images (`kernel7/build.sh`) and `debian.img` (`kernel7/debian/build.sh`) are **byte-identical across differing host umasks (`000`, `022`, `077`), `TZ`, and `LANG`** (`CONFIG_PAHOLE_VERSION=0`, `LOCALVERSION=`, `gen_initramfs.sh -u squash -g squash`, pinned `mke2fs.conf`, and `0` `/home/…` leaks).
- **Read-only Battery, Charger, VBUS & Thermal Telemetry (Rev 15, live-verified):**
  - `MT6357` PMIC AUXADC (`0032`) uses atomic hardware per-bit `_SET`/`_CLR` request aliases (`0x1110`/`0x1112`, `0x1116`/`0x1118`) with `no_reset = true`, fixed channel addresses (`BATADC`, `ISENSE`, `VCDT`, `BAT_TEMP`, `TSX_TEMP`), and fractional scaling.
  - `TI BQ25601` charger at I2C1 `0x6b` (`0033`) runs under `skyroam,read-only` (regmap `.writeable_reg` rejects all writes; `REGCACHE_NONE`; all sysfs attributes `0444`; `REG0B=0x11` part verification; TI `0x0f` = `4.352 V` decoding) — leaving LK's autonomous charger state untouched (`0` I2C writes verified via before/after `i2cdump`).
  - `generic-adc-battery` + `simple-battery` (`0034`–`0035`, stock `bat_gm30` 25-pt OCV curve, `3.350..4.352 V`, `4243 mAh`, charging IR-drop compensation, non-shutdown `45 °C` `hot` thermal trip on Murata NCP15XH103 NTC, `voltage-divider` VBUS on `VCDT`) + `solis-battery` CLI and `boot-report` power line.
  - **Live Rev 15 silicon verification:** `7.3.6-solis-wifi7` booted cleanly (`tainted=0`, `0` warnings, `0` failed units, `0` `Could not stop the ADC` errors), reporting `Battery: Full, 100%, 4.240 V, 30.3 °C, Good (3.350..4.352 V, 4243 mAh)`, `Charger (bq25601): online=1, Full, vreg=4.208 V, ichg=2040 mA, iindpm=600 mA, vindpm=4.600 V`, `VBUS: 5.002 V`, `thermal_zone0` (`battery-thermal`) `30.3 °C` (`hot:45000`), and untouched BQ25601 registers (`05 1b a2 22 58 9f 67 4c 7c 80 80 11`).
- **Blob-free, key-free, MAC-free Wi-Fi & Debian QoL:**
  - Kernel modules (`6` `.ko` files for `7.3.6-solis-wifi7`) travel in a concatenated initramfs cpio inside `boot_mainline7_debian_wifi.img` and hand over to `/run/solis-modules`, keeping `debian.img` kernel-independent.
  - Zero MediaTek firmware blobs, zero personal SSH keys, and zero globally administered MAC addresses are embedded in `debian.img` or any boot image. At run time, `solis-wifi` extracts the 4 pinned vendor blobs + unit NVRAM/MAC from `vendor` (`mmcblk0p30`, read-only `debugfs`) and `nvram` (`mmcblk0p20`) into RAM (`/run/solis-wifi/firmware`, mode `0600`) with `0` MAC leaks in `dmesg`/`journalctl`.
  - Ships `WIFI_MODE=off` by default; supports off switches (`/etc/solis/wifi-disable`, `/data/.disable-debian-wifi`, `solis.nowifi`), crash-auto-disable attempt stamp, `WIFI_POWER_SAVE=auto|on|off` + `wifi_white`/`wifi_red` LED status hooks, unprivileged ICMP `ping` (`net.ipv4.ping_group_range`), and `/usr/local/sbin` + `/usr/sbin` in non-root login `$PATH`.
  - **Live Rev 15 Wi-Fi & QoL verification:** `solis-wifi.service` connected STA cleanly (`wifi_white=64`, `wifi_red=0`), Patch `0173` aligned initial `iw dev wlan0 get power_save` to `Power save: on` and transitioned immediately to `CAM (0)` on the very first `iw dev wlan0 set power_save off` (and back to `FAST PS (2)` on `on`), and non-root `solis` ran `iw`, `solis-battery`, and `ping 1.1.1.1` without `sudo`.
- **Default credentials & safety note:** Debian ships with default admin user `solis` (password `solis`, SSH password login restricted strictly to USB RNDIS `172.16.42.0/24`), passwordless root on USB CDC ACM `/dev/ttyACM0`, and a 600 s auto-reboot failsafe back to Android (`touch /run/stay-up` or `touch /etc/solis/disable-failsafe`). The rescue initramfs runs telnetd/httpd on USB `172.16.42.1`.
- See [`kernel7/PORT_NOTES.md`](kernel7/PORT_NOTES.md) and [`wifi7/WIFI_PORT_NOTES.md`](wifi7/WIFI_PORT_NOTES.md) for complete technical notes, rebuild commands, and hardware trial logs.

---

## 9. Workspace Files

| Path | Tracked in Git? | Description |
| :--- | :--- | :--- |
| `README.md` | Yes | This write-up, deliverable hashes, and command reference |
| `docs/solis-lite.jpg` | Yes | EXIF-stripped photo of the Skyroam Solis Lite puck |
| `LICENSE` | Yes | Repository license (MIT for tooling/scripts, GPL-2.0 for kernel patches) |
| `patch_solis.py` | Yes | Reproducible binary patcher (`boot.img` + 3 ext4 blocks in `system.img`) |
| `solis_adb.py` | Yes | Standalone zero-dependency Linux USBDEVFS ADB client (`shell`, `push`, `pull`) |
| `tools/verify-repro.sh` | Yes | Cross-umask / cross-TZ end-to-end reproducibility checker for `kernel7` + `debian` |
| `kernel7/` | Sources/patches/notes only | Unified mainline Linux `7.3.6` port (`PORT_NOTES.md`, `SOURCES.{sha256,urls}`, `patches/` `0001`–`0035` + `wifi.series`, `config/`, `initramfs/`, `debian/`, `tools/` incl. `bootstrap.sh`, `build.sh`, `SHA256SUMS`) |
| `wifi7/` | Sources/patches/notes only | MT6739 CONSYS / MT6625LN Wi-Fi port (`WIFI_PORT_NOTES.md`, `patches/` `0017`–`0173`, `firmware.pins`, `phase1/`, `phase2/`, `tools/`, `out/{MANIFEST,RELEASE,SHA256SUMS}`) |
| `dump/` | **No (private)** | Untouched factory partition backups (`boot`, `lk`, `seccfg`, `proinfo`, `nvram`, `odmdtbo`, `vendor`, `system`, `recovery`, `para`, `tee1`, `tee2`, `SHA256SUMS`) |
| `work/` & `ramdisk/` | **No (generated/vendor)** | Generated root-patch artifacts and unpacked vendor ramdisk |
| `mtkclient/` & `venv/` | **No (external/venv)** | Local `bkerler/mtkclient` checkout (`a1e1b4d8c68e`) and Python dependencies |
| `hwparam.json` | **No (private)** | Unit-unique `ME_ID`, `SOC_ID`, and eMMC `CID` |
| `**/logs_trial*/` | **No (private)** | Live hardware trial captures (dmesg, pstore, Wi-Fi scans — never commit) |
