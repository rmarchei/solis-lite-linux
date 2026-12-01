# Debian 13 on the Skyroam Solis Lite (`S018L`)

<p align="center">
  <img src="docs/solis-lite.jpg" alt="Skyroam Solis Lite" width="400">
</p>

Turn a **Skyroam (SIMO) Solis Lite** travel hotspot into a standalone, battery-backed **Debian 13 (`trixie`, `armhf`)** Linux computer running a modern Debian `trixie-backports` **Linux 7.3** kernel.

- **SoC:** MediaTek `MT6739V` (quad-core Cortex-A53 up to 1.5 GHz, `armv7l`, NEON/AES/SHA1/SHA2/CRC32)
- **RAM / Storage:** 1 GB LPDDR3 (`~914 MiB` usable) + 8 GB eMMC 5.1 (`~5.3 GiB` native ext4 root)
- **Wireless:** MediaTek `MT6625LN` dual-band 2.4 + 5 GHz Wi-Fi and Bluetooth 4.2/BLE (blob-free repo; firmware is read from the device's own read-only `vendor` and `nvram` partitions)
- **Power & I/O:** 4,700 mAh Li-Ion battery, `MT6357` PMIC/RTC, TI `BQ25601` charger, 15 PWM LEDs (`ET6034A`), power button, USB-C gadget (RNDIS Ethernet `172.16.42.1/24` + CDC ACM serial console)

> **Compatibility note:** Tested on the 2019 Skyroam Solis Lite (`S018L`, FCC ID [`GVQS018L`](https://fccid.io/GVQS018L) / [`2A9UPS018L`](https://fccid.io/2A9UPS018L), unlocked MediaTek Preloader with `Target config: 0x0`). Both `./backup.sh` and `./install.sh` verify the exact 34-partition S018L GPT layout before touching flash and refuse mismatched hardware. Most kernel patches, drivers, packaging, and tests were built and audited with AI coding agents and verified on hardware.

---

## 1. Quick Start (Linux and macOS)

You need a Solis Lite (`S018L`), a **data-capable USB cable**, ~10 GB of free disk space (for your full factory backup), and a computer running **macOS** or **Linux** (Ubuntu, Debian, Fedora, Arch, Omarchy, etc.).

### Step 1: Install host prerequisites

Pick your OS:

```bash
# macOS (Homebrew)
brew install python3 git curl gnupg zstd libusb

# Debian / Ubuntu
sudo apt install python3 python3-venv git curl gpgv zstd libusb-1.0-0

# Fedora
sudo dnf install python3 git curl gnupg2 zstd libusb1

# Arch / Omarchy
sudo pacman -S python git curl gnupg zstd libusb
```

### Step 2: Clone, set up `mtkclient`, back up stock firmware, and flash Debian

```bash
git clone https://github.com/rmarchei/solis-lite-linux.git
cd solis-lite-linux

make setup      # clones pinned mtkclient and creates ./venv (one-time)
make backup     # verifies MT6739 S018L GPT, backs up 20 essential stock partitions (incl. userdata) to ./dump, unlocks bootloader
make install    # guided installer: choose release & mode (full install, boot-only update, or download-only)
```

**Entering MediaTek flashing mode (BROM / Preloader):**
When `make backup` or `make install` prints `Waiting for device`, unplug USB, hold Power for ~10 s to make sure the Solis Lite is off, then plug the USB cable in while holding Power (release once `mtkclient` detects the device).

What the installer verifies automatically before resetting the device:
- Checks `solis-archive-keyring.pgp` against its pinned SHA-256 (`20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6`, OpenPGP key fingerprint `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B`), then verifies `SHA256SUMS.asc` and every downloaded asset.
- Validates the LK `ANDROID!` boot header, DTB, ramdisk, and ext4 superblock.
- Runs read-only `mtk.py printgpt` to confirm the connected device is an MT6739 S018L with the exact ordered 34-partition GPT layout (and binds subsequent operations to that single verified USB unit) before writing a single byte.
- Writes and readback-verifies `recovery`, then `boot`, then `userdata` one by one, stopping immediately on any mismatch.

> **Keep `./dump` safe and private:** it saves the 20 essential stock partitions (including `userdata`, `boot`, `recovery`, `system`, `vendor`, `seccfg`, and per-unit NVRAM/proinfo). Never commit or share it. To return to Stock Android at any time, run `make restore`.

### Step 3: Boot and run `sudo solis setup` (Release `r26+` fresh install)

*(If you chose **Boot / kernel update only** or flashed an older release such as `r25`, follow the mode- and revision-specific instructions printed at the end of `./install.sh`; on `r25` userspace, run `sudo touch /run/stay-up` before `sudo apt update && sudo apt full-upgrade`.)*

1. **Boot the Solis Lite:** after `make install` finishes and runs `mtk.py reset`:
   - Unplug the USB cable for ~2 seconds.
   - Hold Power (~2-3 s) until the white LED ring lights up, then release.
   - Wait ~15 seconds for Debian to boot, then plug USB back in.
   - On first boot, the root filesystem automatically expands to fill all 5.3 GiB of `userdata`.

2. **Connect from your computer:**
   - **Linux (USB Ethernet, recommended):**
     ```bash
     ssh -o PubkeyAuthentication=no solis@172.16.42.1    # default password: solis (passwordless sudo)
     ```
     *(If USB Ethernet did not get `172.16.42.2/24` by DHCP, check `ip -br addr` or use the USB serial console: `screen /dev/ttyACM0 115200` and press Enter.)*
   - **macOS (built-in USB serial console, no extra drivers):**
     ```bash
     screen /dev/cu.usbmodem* 115200                     # press Enter once for a root shell
     ```
     *(macOS does not include an RNDIS USB-Ethernet driver. Use USB serial to run `solis setup`, connect Wi-Fi, import your SSH key, and enable key-only SSH over Wi-Fi so you can SSH directly over your LAN.)*

3. **Run the guided setup wizard on the Solis Lite:**
   ```bash
   sudo solis setup
   ```
   Every step is optional (press Enter to keep defaults):
   - Change the default `solis` password.
   - Connect to Wi-Fi (country code, SSID, hidden passphrase; hashed PSK stored `0600`).
   - Optionally import your SSH public keys directly from GitHub (`https://github.com/<user>.keys`, validated and shown with fingerprints before installing).
   - Optionally enable key-only SSH over Wi-Fi (password login stays restricted to USB `172.16.42.0/24` only).
   - Pick charging profile (`usb` 4.352 V full capacity vs `longevity` 4.208 V cap), power-button 3 s hold action, idle LED mode, and Bluetooth.

4. **Pull the latest updates:**
   ```bash
   sudo apt update && sudo apt full-upgrade
   ```

---

## 2. Everyday Use

### Power Button & LEDs

- **Turn on (from off):** hold Power ~2-3 s until the white LED ring lights up, then release.
- **Check battery (while running):** short press (< 1 s) animates the charge level on the 8 white LED bars.
- **Turn off cleanly (while running):** hold Power for 3 s and release as soon as the red LED starts blinking rapidly (or run `sudo poweroff`).
- **Emergency hard reset (if hung):** hold Power ~10 s (hardware PMIC reset).
- **Idle LEDs:** while plugged into USB, the white ring stays lit; while running on battery above 15%, the white ring turns off to save power (configurable via `sudo solis setup` or `/etc/solis/power.conf`). Red LED indicates low battery (blinking) or a charger/hardware fault (solid).

### The `solis` Command

All Solis Lite utilities live in one package (`solis-system`) under a single command (classic `solis-*` names remain as aliases):

| Command | Purpose |
| :--- | :--- |
| `solis status` | Battery, charger, thermal, Wi-Fi/USB IPs, disk usage, and kernel summary |
| `sudo solis setup` | Guided setup (password, Wi-Fi, GitHub SSH keys, Wi-Fi SSH, charging, LEDs, BT) |
| `sudo solis wifi connect` | Connect to a Wi-Fi network (`status`, `enable`, `disable`) |
| `sudo solis ssh-keys github <user>` | Fetch, validate, and install SSH public keys from GitHub (`list` to inspect) |
| `solis battery` | Detailed battery, charger, thermal, CPU frequency, and Wi-Fi power-save telemetry |
| `sudo solis charge status` | Charging control (`on`, `off`, `profile usb`, `profile longevity`, `wall`) |
| `solis bt status` | Bluetooth HCI / BlueZ control (`enable`, `disable`) |
| `solis boot status` | Installed kernels and staged LK boot image (`verify`, `build`) |
| `solis rtc` | Read or sync the MT6357 hardware RTC |
| `sudo solis uplink` | Route internet through a Linux USB host doing NAT on `172.16.42.0/24` |

---

## 3. Keeping Updated (Signed APT Repository)

Fresh installs come pre-configured for the signed Solis Lite APT repository at [**https://rmarchei.github.io/solis-lite-linux/**](https://rmarchei.github.io/solis-lite-linux/) (OpenPGP key fingerprint `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B`):

```bash
sudo apt update && sudo apt full-upgrade
```

- Userspace updates (`solis-system`, `solis-archive-keyring`, and all Debian 13 packages) apply immediately.
- Kernel updates (`linux-image-solis`) automatically build, LK-validate, and stage a new boot image at `/var/lib/solis/pending-boot/candidate.img` without writing raw eMMC automatically. Check `solis boot status` after upgrading; to activate a new kernel, either run `make install` -> **Boot / kernel update only** from your host, or promote on-device via the rescue shell (`solis-flash`).

<details>
<summary>Upgrading an older Solis Lite Debian install (before pre-configured APT)</summary>

Download, verify the pinned SHA-256 of the keyring package first, then install:

```bash
set -euo pipefail
curl -fsSLo /tmp/solis-archive-keyring.pgp \
  https://rmarchei.github.io/solis-lite-linux/solis-archive-keyring.pgp
printf '20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6  /tmp/solis-archive-keyring.pgp\n' | sha256sum -c -
sudo install -m 644 /tmp/solis-archive-keyring.pgp /usr/share/keyrings/solis-archive-keyring.pgp
rm -f /tmp/solis-archive-keyring.pgp
sudo cp /usr/share/solis-system/solis-apt.sources.example /etc/apt/sources.list.d/solis.sources
sudo apt update && sudo apt install linux-image-solis solis-system solis-archive-keyring
```

</details>

---

## 4. What Works

| Subsystem | Status | Notes |
| :--- | :--- | :--- |
| **Debian 13 + Linux `7.3` kernel** | Working | Patched Debian `trixie-backports` kernel (`7.3.4+deb13-solis`), 0 taint, 0 warnings, native ext4 on `userdata` (5.3 GiB auto-expanded on first boot) |
| **Storage lock-down** | Working | Only `userdata` (`mmcblk0p33`) is writable via kernel `write_window`; the other 33 eMMC partitions and hardware boot areas stay read-only |
| **Dual-band Wi-Fi & Bluetooth** | Working (`MT6625LN`) | STA & AP (`solis wifi`), native BlueZ HCI (`btmtkstp`, `solis bt`), shared CONSYS power management |
| **Battery, charging & thermal** | Working (`MT6357` + `BQ25601`) | Supervised charging (`usb` 4.352 V / `longevity` 4.208 V, NTC limits), 16-OPP `schedutil` CPUfreq (`403..1495 MHz`) |
| **RTC, LEDs, button & watchdog** | Working | Native 32-bit `MT6357` RTC, 15 PWM LEDs (`ET6034A`), power-button gauge + 3 s shutdown, hardware `mtk-wdt` |
| **USB-C gadget & hotplug** | Working | VBUS-gated RNDIS Ethernet (`172.16.42.1/24`) + CDC ACM serial console; battery cold-boot and replug verified |
| **RAM reclaim** | Working (`~914 MiB`) | No physical SIM slot; `mtk-lk-ccci-reclaim` reclaims `+191.875 MiB` of unused modem memory |

---

## 5. Building from Source & Documentation

| Document / Path | Description |
| :--- | :--- |
| [`Makefile`](Makefile), [`install.sh`](install.sh), [`backup.sh`](backup.sh) | Cross-platform (Linux & macOS) setup, full stock backup/restore, and verified installer |
| [`docs/building.md`](docs/building.md) | Building `.deb` packages and release images from source, QEMU tests, rescue shell, and USB modes |
| [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md) | Debian kernel & `solis-system` `.deb` packaging, signed APT repository, and GitHub Actions publishing |
| [`docs/stock-android-root.md`](docs/stock-android-root.md) | Optional Stock Android 8.1 rooting (`patch_solis.py`, `solis_adb.py`) and manual `mtkclient` notes |
| [`kernel7/PORT_NOTES.md`](kernel7/PORT_NOTES.md) & [`wifi7/WIFI_PORT_NOTES.md`](wifi7/WIFI_PORT_NOTES.md) | Full kernel, hardware bring-up, and Wi-Fi/BT driver forward-port engineering log |
| [`LICENSE`](LICENSE) & [`NOTICE`](NOTICE) | GNU GPL-2.0-only license and provenance summary (zero vendor blobs) |
