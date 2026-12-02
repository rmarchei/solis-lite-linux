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
| Debian / Ubuntu | `sudo apt install python3 python3-venv git curl gpgv zstd libusb-1.0-0` |
| Fedora | `sudo dnf install python3 git curl gnupg2 zstd libusb1` |
| Arch / Omarchy | `sudo pacman -S python git curl gnupg zstd libusb` |

Clone the repo:

```sh
git clone https://github.com/rmarchei/solis-lite-linux.git
cd solis-lite-linux
```

`./backup.sh` and `./install.sh` automatically clone pinned `mtkclient` and set up a local Python `./venv` on first run (or you can run `./setup.sh` on its own).

### 2. Back up stock Android

```sh
./backup.sh
```

When prompted for the device, put the Solis Lite in flashing mode:
1. Unplug the USB cable.
2. Hold **Power** for ~10 seconds to make sure it is completely off.
3. Plug the cable back in while holding **Power**, and release once detected.

This saves the 20 essential stock partitions (including Android `userdata` and your unit's factory calibration) to `./dump`, verifies the files, and unlocks the bootloader. Keep `./dump` somewhere safe and private if you ever want to restore Android.

### 3. Install Debian

```sh
./install.sh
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

**On Linux**, SSH over USB Ethernet (password `solis`):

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
solis setup
```

Every prompt is optional (press **Enter** to skip, or re-run `solis setup` anytime):

- Change the `solis` password and connect to Wi-Fi
- Paste an SSH public key or import keys from GitHub, and optionally enable key-only SSH over Wi-Fi (password login stays USB-only)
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

### The `solis` helper

The `solis` helper wraps day-to-day device tasks like Wi-Fi, Bluetooth, battery, charging, and SSH keys:

| Command | What it does |
| --- | --- |
| `solis status` | Battery, temperature, Wi-Fi/USB IPs, disk space, and kernel summary |
| `solis setup` | Guided setup wizard |
| `solis upgrade` | Update Debian and Solis packages (`apt update` + `full-upgrade`) |
| `solis wifi connect` | Join a Wi-Fi network (also `status`, `enable`, `disable`) |
| `solis ssh-keys add` | Paste an SSH public key (or `github <user>` to import from GitHub, `list` to inspect) |
| `solis battery` | Detailed battery, charger, thermal, and CPU frequency stats |
| `solis charge status` | Charging control (`on`, `off`, `profile usb`, `profile longevity`, `wall`) |
| `solis led` | Inspect and control all 15 LEDs (`set`, `on`, `off`, `ring`, `blink`, `breathe`, `netdev`, `test`, `auto`) |
| `solis bt status` | Bluetooth status (`enable`, `disable`) |
| `solis boot status` | Kernel updates (`status`, `select <krel>`, `apply`, `cancel`, `auto on\|off`) |
| `solis rtc` | Read or sync the hardware clock |
| `solis uplink` | Share internet from a Linux host over USB |

### Updates

Fresh installs come configured with Debian and the [Solis Lite APT repository](https://rmarchei.github.io/solis-lite-linux/):

```sh
sudo apt update && sudo apt upgrade
```

Alternatively, you can run `solis upgrade`.

Regular packages update right away. When a new kernel is installed, it is verified and armed automatically for your next `sudo reboot`: on reboot, the stage-3 initramfs verifies the staged image, opens the kernel's `write_window` strictly for the `boot` partition, flashes and read-back verifies it (~5 s), re-locks the eMMC, and boots straight into the new kernel.

You can check or change kernel update behavior anytime:

- `solis boot status`: show the running kernel, installed kernels, and any pending update
- `solis boot select <kernel>`: switch to another installed kernel on the next reboot
- `solis boot cancel`: cancel a pending kernel update before rebooting
- `solis boot auto off` (or `on`): disable or re-enable automatic kernel updates on reboot (`solis boot apply` activates a staged kernel manually)

> **Upgrading from `r26` or `r27`?** Older boot images predate the automatic initramfs updater. Flash the latest release once over USB with `./install.sh --mode boot-only` (your Debian `userdata` is left untouched); every kernel update after that applies automatically on reboot.

### Kernel rollback and USB recovery

If a kernel update ever fails to boot, you can roll back to any known-good release over USB without touching your Debian root filesystem, packages, or settings (factory partitions and the MediaTek BootROM are never modified):

```sh
./install.sh --tag <previous-tag> --mode boot-only
```

For example, `./install.sh --tag r29 --mode boot-only` flashes the `r29` kernel back onto `boot` and `recovery` in ~30 seconds, leaving `userdata` intact. To roll back between kernels already installed on a booting device, run `solis boot select <kernel>` and reboot.

## Return to stock Android

With your original backup in `./dump`, run `./backup.sh --restore` on your computer and put the Solis Lite in flashing mode when prompted:

```sh
./backup.sh --restore
```

This overwrites Debian with your backed-up Android partitions (`recovery`, `boot`, `vendor`, `system`, `userdata`), verifies each write by reading it back, and leaves factory calibration untouched. Once done, unplug USB for ~2 seconds and hold **Power** for ~3 seconds to boot Android.

## What works

| Feature | Details |
| --- | --- |
| Debian & kernel | Debian 13 Trixie (32-bit ARM) with a kernel from Debian backports; ~5.3 GiB usable on the 8 GB eMMC |
| Wi-Fi & Bluetooth | 2.4 and 5 GHz Wi-Fi (client and AP) plus Bluetooth 4.2/BLE, using firmware read directly from the device's read-only partitions |
| Battery & charging | 4,700 mAh battery with full and ~80% longevity profiles, temperature limits, and dynamic CPU frequency scaling |
| Clock & controls | Persistent hardware clock, 15 PWM LEDs, battery gauge, 3 s clean shutdown, and hardware watchdog |
| USB-C | USB Ethernet (`172.16.42.1/24`) and serial console across battery boots and replugs |
| Flash lock & RAM | While Debian is running, all internal partitions except `userdata` stay read-only (only the initramfs updater opens a single-slot write window for `boot` during an armed update); ~192 MiB of unused modem RAM reclaimed (~914 MiB usable out of 1 GB) |

## Source and further reading

- [`setup.sh`](setup.sh), [`backup.sh`](backup.sh), [`install.sh`](install.sh): host setup, Android backup/restore, and verified flashing
- [`docs/building.md`](docs/building.md): building packages and release images from source, running tests, and using the rescue shell
- [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md): kernel and `solis-system` packaging, signed APT repo, and CI workflow
- [`kernel7/PORT_NOTES.md`](kernel7/PORT_NOTES.md) & [`wifi7/WIFI_PORT_NOTES.md`](wifi7/WIFI_PORT_NOTES.md): hardware, kernel, Wi-Fi, and Bluetooth bring-up notes
- [`docs/stock-android-root.md`](docs/stock-android-root.md): optional root tools for stock Android 8.1
- [`LICENSE`](LICENSE) & [`NOTICE`](NOTICE): GPL-2.0-only license and code/firmware provenance notes
