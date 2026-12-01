# Debian on the Skyroam Solis Lite

<p align="center">
  <img src="docs/solis-lite.jpg" alt="Skyroam Solis Lite" width="400">
</p>

Run Debian on a Skyroam Solis Lite (`S018L`) travel hotspot in place of stock Android.

**Supported model:** 2019 Skyroam (SIMO) Solis Lite (`S018L`, FCC ID [GVQS018L](https://fccid.io/GVQS018L) or [2A9UPS018L](https://fccid.io/2A9UPS018L) on the back label). The backup and install scripts check the device and partition layout before writing anything and refuse unrecognized hardware.

Most patches, drivers, scripts, packaging, and tests were built and audited with AI coding agents and verified on Solis Lite hardware.

## Quick Start

You need a Solis Lite (`S018L`), a USB-C data cable, and a Mac or Linux computer with ~10 GB free for the backup and install files. Steps 1-3 run on your computer; steps 4-5 run on the Solis Lite.

### 1. Prepare your computer

Install the prerequisites for your OS:

| System | Command |
| --- | --- |
| macOS (Homebrew) | `brew install python3 git curl gnupg zstd libusb` |
| Debian / Ubuntu | `sudo apt install make python3 python3-venv git curl gpgv zstd libusb-1.0-0` |
| Fedora | `sudo dnf install make python3 git curl gnupg2 zstd libusb1` |
| Arch / Omarchy | `sudo pacman -S make python git curl gnupg zstd libusb` |

Clone the repo and set up `mtkclient` in a local virtual environment:

```sh
git clone https://github.com/rmarchei/solis-lite-linux.git
cd solis-lite-linux
make setup
```

### 2. Back up stock Android

```sh
make backup
```

When prompted for the device, put the Solis Lite in flashing mode:
1. Unplug the USB cable.
2. Hold **Power** for ~10 seconds to make sure it is completely off.
3. Plug the cable back in while holding **Power**, and release once detected.

This saves the 20 essential stock partitions (including Android `userdata` and your unit's factory calibration) to `./dump`, verifies the files, and unlocks the bootloader. Keep `./dump` somewhere safe and private if you ever want to restore Android.

### 3. Install Debian

```sh
make install
```

Choose the latest release and **Full fresh install** (this replaces stock Android data), put the device in flashing mode when prompted, and wait for the write and readback verification to finish.

<details>
<summary>How the installer verifies the release</summary>

The installer checks the SHA-256 of `solis-archive-keyring.pgp`, verifies the OpenPGP signature on `SHA256SUMS.asc`, validates each image before connecting, and reads back every written partition byte for byte before resetting the device.

| Signing key | Value |
| --- | --- |
| Keyring SHA-256 | `20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6` |
| OpenPGP fingerprint | `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B` |

</details>

### 4. Boot Debian and log in over USB

Unplug USB for ~2 seconds, hold **Power** for 2-3 seconds until the white ring lights up, wait ~15 seconds for Debian to boot, then plug USB back in. On first boot, the root filesystem automatically expands to use all 5.3 GiB.

**On Linux**, SSH over USB Ethernet (password `solis`, passwordless `sudo`):

```sh
ssh -o PubkeyAuthentication=no solis@172.16.42.1
```

If USB Ethernet does not come up, use the USB serial console (`screen /dev/ttyACM0 115200` and press **Enter**).

**On macOS**, use the built-in USB serial console:

```sh
screen /dev/cu.usbmodem* 115200
```

Press **Enter** for a shell (to exit `screen` later, press **Ctrl+A**, then **K**, then **Y**).

### 5. Run the setup wizard

On the Solis Lite:

```sh
sudo solis setup
```

Every prompt is optional (press **Enter** to skip, or re-run `sudo solis setup` anytime):

- Change the `solis` password and connect to Wi-Fi
- Import SSH public keys from GitHub and optionally enable key-only SSH over Wi-Fi (password login stays USB-only)
- Pick a charging profile (`usb` for full charge or `longevity` for an ~80% cap)
- Configure the 3-second Power hold action, idle battery LEDs, and Bluetooth

## Everyday use

### Power button and LEDs

| Action | How |
| --- | --- |
| Turn on | Hold Power 2-3 s until the white ring lights up |
| Check battery | Short press (< 1 s) to show charge level on the 8 white bars |
| Shut down | Hold Power 3 s and release when the red light blinks quickly (or run `sudo poweroff`) |
| Hard reset (if frozen) | Hold Power ~10 s |

On USB the white ring stays lit; on battery it turns off above 15% to save power. A blinking red light means low battery, and a steady red light means a battery or charger fault.

### The `solis` command

All device tools live in the `solis-system` package under `solis`:

| Command | What it does |
| --- | --- |
| `solis status` | Battery, temperature, Wi-Fi/USB IPs, disk space, and kernel summary |
| `sudo solis setup` | Guided setup wizard |
| `sudo solis wifi connect` | Join a Wi-Fi network (also `status`, `enable`, `disable`) |
| `sudo solis ssh-keys github <user>` | Import SSH public keys from GitHub (or `list` installed keys) |
| `solis battery` | Detailed battery, charger, thermal, and CPU frequency stats |
| `sudo solis charge status` | Charging control (`on`, `off`, `profile usb`, `profile longevity`, `wall`) |
| `solis bt status` | Bluetooth status (`enable`, `disable`) |
| `solis boot status` | Installed kernels and any staged boot image |
| `solis rtc` | Read or sync the hardware clock |
| `sudo solis uplink` | Share internet from a Linux host over USB |

### Updates

Fresh installs come configured with Debian and the [Solis Lite APT repository](https://rmarchei.github.io/solis-lite-linux/):

```sh
sudo apt update && sudo apt full-upgrade
```

Userspace packages update immediately. New kernels (`linux-image-solis`) build and stage a verified boot image instead of flashing eMMC automatically; check `solis boot status` after upgrading, then switch to the new kernel either with `make install` -> **Boot / kernel update only** from your computer (keeps your Debian data) or from the rescue shell in [docs/building.md](docs/building.md).

## Return to stock Android

With your original backup in `./dump`, run `make restore` on your computer and put the Solis Lite in flashing mode when prompted:

```sh
make restore
```

This overwrites Debian with your backed-up Android partitions (`recovery`, `boot`, `vendor`, `system`, `userdata`), verifies each write by reading it back, and leaves factory calibration untouched. Once done, unplug USB for ~2 seconds and hold **Power** for ~3 seconds to boot Android.

## What works

| Feature | Details |
| --- | --- |
| Debian & kernel | Debian 13 (`trixie`, `armhf`) with Linux 7.3 from Debian backports; native ext4 root (~5.3 GiB of the 8 GB eMMC) |
| Wi-Fi & Bluetooth | 2.4 and 5 GHz Wi-Fi (client and AP) plus Bluetooth 4.2/BLE, using firmware read directly from the device's read-only partitions |
| Battery & charging | 4,700 mAh battery with full and ~80% longevity profiles, temperature limits, and dynamic CPU frequency scaling |
| Clock & controls | Persistent hardware clock, 15 PWM LEDs, battery gauge, 3 s clean shutdown, and hardware watchdog |
| USB-C | USB Ethernet (`172.16.42.1/24`) and serial console across battery boots and replugs |
| Flash lock & RAM | All internal partitions except `userdata` stay read-only; ~192 MiB of unused modem RAM reclaimed (~914 MiB usable out of 1 GB) |

## Source and further reading

- [`Makefile`](Makefile), [`install.sh`](install.sh), [`backup.sh`](backup.sh): host setup, verified flashing, and Android backup/restore
- [`docs/building.md`](docs/building.md): building packages and release images from source, running tests, and using the rescue shell
- [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md): kernel and `solis-system` packaging, signed APT repo, and CI workflow
- [`kernel7/PORT_NOTES.md`](kernel7/PORT_NOTES.md) & [`wifi7/WIFI_PORT_NOTES.md`](wifi7/WIFI_PORT_NOTES.md): hardware, kernel, Wi-Fi, and Bluetooth bring-up notes
- [`docs/stock-android-root.md`](docs/stock-android-root.md): optional root tools for stock Android 8.1
- [`LICENSE`](LICENSE) & [`NOTICE`](NOTICE): GPL-2.0-only license and code/firmware provenance notes
