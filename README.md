# Running Debian 13 on a Skyroam Solis Lite (`S018L`)

<p align="center">
  <img src="docs/solis-lite.jpg" alt="Skyroam Solis Lite" width="400">
</p>

I had an old 2019 **Skyroam (now SIMO) Solis Lite** sitting in a drawer and didn't know what to do with it, so I unlocked it and ported **Debian 13 (`trixie`, `armhf`)** with a modern **Debian `trixie-backports` Linux `7.3` kernel (`7.3.4+deb13-solis`)** to it.

Originally a cloud-vSIM 4G travel hotspot and 4,700 mAh power bank (FCC ID [`GVQS018L`](https://fccid.io/GVQS018L) / [`2A9UPS018L`](https://fccid.io/2A9UPS018L), Android 8.1 on Linux `4.4.95+`), the puck is a handy battery-backed Linux computer:

- **SoC:** MediaTek `MT6739V` (quad-core Cortex-A53 up to 1.5 GHz, `armv7l`, NEON/AES/SHA1/SHA2/CRC32)
- **RAM / Flash:** 1 GB LPDDR3 (`~914 MiB` usable on normal `boot`; `~991 MiB` on `recovery`) + 8 GB eMMC 5.1 (`~5.3 GiB` `userdata`)
- **Wireless:** MediaTek `MT6625LN` dual-band 2.4 + 5 GHz Wi-Fi + Bluetooth 4.2/BLE (blob-free repo; firmware loaded from on-device read-only `vendor` + `nvram`)
- **Power & I/O:** 4,700 mAh Li-Ion, `MT6357` PMIC/RTC/AUXADC, TI `BQ25601` charger, 15 PWM LEDs (`ET6034A`), power button, USB-C gadget (RNDIS Ethernet `172.16.42.1/24` + CDC ACM console)

> **Note:** Most of the kernel patches, driver forward-ports, packaging scripts, and test suites here were written and audited with AI coding agents and verified on real hardware. Tested on a 2019 unit (`Target config: 0x0`, `SBC`/`SLA`/`DAA` disabled, no `dm-verity`); always verify `printgpt` and back up all factory partitions before flashing.

---

## 1. Signed APT Repository (Debian 13 `armhf`)

Prebuilt, GPG-signed `.deb` packages (`linux-image-solis`, `linux-image-7.3.4+deb13-solis`, `solis-boot-tools`, `solis-system`, `solis-archive-keyring`) are hosted on GitHub Pages:

**APT repository & package index:** [**https://rmarchei.github.io/solis-lite-linux/**](https://rmarchei.github.io/solis-lite-linux/)

Enable it on the Solis Lite:

```bash
curl -fsSLo /tmp/solis-archive-keyring.deb \
  https://rmarchei.github.io/solis-lite-linux/pool/main/solis-archive-keyring_1.0-solis24_all.deb
sudo dpkg -i /tmp/solis-archive-keyring.deb
rm -f /tmp/solis-archive-keyring.deb

sudo apt update
sudo apt install linux-image-solis solis-system
```

Verify the installed signing key if you want to double-check before trusting it:
- **Fingerprint:** `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B`
- **`/usr/share/keyrings/solis-archive-keyring.pgp` SHA-256:** `20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6`

After setup, `sudo apt update && sudo apt full-upgrade` pulls updates for `solis-system`, `solis-boot-tools`, `solis-archive-keyring`, and new Debian kernel releases (`linux-image-solis`). Installing a kernel runs `/etc/kernel/postinst.d/zz-solis-bootimg` automatically to pack, LK-validate, and stage `/var/lib/solis/pending-boot/candidate.img` (it never touches raw eMMC partitions automatically; check with `sudo solis-bootimg status`).

---

## 2. What Works Today

| Subsystem | Status | Notes |
| :--- | :--- | :--- |
| **Debian 13 + `7.3.4+deb13-solis`** | Working on `boot` (`mmcblk0p25`) | Patched Debian `trixie-backports` `linux-source-7.3` (73 base + 151 Wi-Fi/BT patches), 0 taint, 0 warnings; Option-B `recovery` trial boot also supported |
| **Rootfs & storage guard** | Working | Debian 13.8 `armhf` in `/data/debian.img` on `userdata`; kernel `write_window` locks all other 35 eMMC partitions read-only |
| **Dual-band Wi-Fi & Bluetooth** | Working (`MT6625LN`) | STA & AP (`solis-wifi`), native BlueZ HCI (`btmtkstp`, `solis-bt`), shared CONSYS power management |
| **Battery, charging & thermal** | Working (`MT6357` + `BQ25601`) | Supervised charging (`4352 mV / 480 mA / 500 mA`, NTC limits, `solis-charge` / `solis-battery`), 16-OPP `schedutil` CPUfreq (`403..1495 MHz`) |
| **RTC, LEDs, button & watchdog** | Working | Persistent 32-bit `MT6397` RTC (`solis-rtc`), 15 PWM LEDs (`ET6034A`), power-button LED gauge + 3 s reboot, hardware `mtk-wdt` |
| **USB-C gadget & cold-boot hotplug** | Working | VBUS-gated RNDIS (`172.16.42.1/24`, SSH) + CDC ACM console; battery cold-boot attach and unplug/replug verified |
| **RAM reclaim (`MD1` off)** | Working (`~914 MiB`) | No physical SIM slot; `mtk-lk-ccci-reclaim` reclaims `+191.875 MiB` of LK normal-boot modem padding (`808 MiB` LowMem+HighMem stress verified) |

Default Debian credentials: user `solis` / password `solis` (SSH password login restricted to USB `172.16.42.0/24`), passwordless root on USB serial `/dev/ttyACM0`, and a 600 s auto-reboot failsafe (`touch /run/stay-up` or `sudo touch /etc/solis/disable-failsafe`).

---

## 3. Building From Scratch

Everything builds deterministically on any Linux host without root privileges or `dpkg-deb`:

```bash
# 1. Fetch pinned ARM32 cross-toolchain, Alpine initramfs, and reference 7.3.6 source
./kernel7/tools/bootstrap.sh

# 2. Build Debian trixie-backports kernel + system .deb packages (primary target)
./kernel7/deb-kernel/build-deb.sh --source debian-backports

# 3. Optional: build the 3 GiB Debian 13.8 rootfs image and reference 7.3.6 boot images
./kernel7/debian/build.sh
./kernel7/build.sh
```

See [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md) for signing/publishing the `apt` repository (`make-apt-repo.py` and `.github/workflows/build-deb-kernel.yml`) and running the 40-check offline test suite (`./kernel7/deb-kernel/test-deb-kernel.sh`).

---

## 4. First-Time Unlock, Flashing & Restore

1. **Back up factory partitions first** via `mtkclient` (hold Power ~12-15 s or cold-plug USB to hit MediaTek Preloader `0e8d:2000`; never publish `dump/`).
2. **Unlock bootloader:** `sudo ./venv/bin/python mtkclient/mtk.py da seccfg unlock`
3. **Install `/data/debian.img`** onto `userdata` (via `kernel7/debian/install-on-device.sh` on rooted Stock Android, or directly on `userdata`).
4. **Flash boot image:** start safely on `recovery` (`mtk.py w recovery ...`, Option B leaves Stock Android on `boot`), then promote to `boot` (`mtk.py w boot ...`) with readback SHA-256 verification once confirmed.

Full step-by-step `mtkclient` backup, Stock Android 8.1 rooting (`patch_solis.py`, `solis_adb.py`), and factory restore commands are in [`docs/stock-android-root.md`](docs/stock-android-root.md).

### USB Modes

| Mode | USB VID:PID | Behavior |
| :--- | :--- | :--- |
| **Preloader** | `0e8d:2000` | `/dev/ttyACM0` for ~2-3 s on cold plug or PMIC reset (`mtkclient`) |
| **Off-mode charging (Stock)** | `0e8d:20ff` | Charging powered off on stock firmware |
| **Stock Android** | `0e8d:2044` | ADB + CDC ACM (`/dev/ttyACM0`) |
| **Debian (`7.3.4+deb13-solis`)** | `1d6b:0104` | High-speed RNDIS (`172.16.42.1/24`, SSH) + CDC ACM console |

---

## 5. Repository Layout

| Path | Description |
| :--- | :--- |
| `kernel7/deb-kernel/` | `.deb` builder (`build-deb.sh`, `mkdeb.py`), signed `apt` repo tool (`make-apt-repo.py`), `solis-boot-tools`, `solis-archive-keyring`, and offline test suite |
| `.github/workflows/build-deb-kernel.yml` | Manual GitHub Actions workflow to build `.deb` packages and publish the signed `apt` repo to GitHub Pages |
| `kernel7/` | Base MT6739 Linux `7.3` port (`patches/0001`-`0073` + `wifi.series`, `config/`, `initramfs/`, `debian/`, `tools/`, `PORT_NOTES.md`) |
| `wifi7/` | MT6739 CONSYS / MT6625LN Wi-Fi & Bluetooth driver patches (`0017`-`0179`) and `WIFI_PORT_NOTES.md` |
| `docs/stock-android-root.md` | Detailed `mtkclient` backup, Stock Android 8.1 root (`patch_solis.py`, `solis_adb.py`), and factory restore steps |
| `LICENSE` & `NOTICE` | GNU GPL-2.0-only license (`LICENSE`) and license/provenance summary (`NOTICE`, zero vendor blobs) |
