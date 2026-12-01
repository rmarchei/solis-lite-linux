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
  https://rmarchei.github.io/solis-lite-linux/pool/main/solis-archive-keyring_1.0-solis25_all.deb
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
| **Rootfs & storage guard** | Working | Debian 13.8 `armhf` in `/data/debian.img` on `userdata`; the other 33 GPT partitions and both hardware boot areas read-only, kernel `write_window` fencing writes to `userdata`'s sectors |
| **Native ext4 on `userdata`** | Working (live verified) | Optional direct mode: the whole 5.3 GiB `userdata` as the root (no loop device), online `solis-grow-root`, same lock-down (see section 4) |
| **Dual-band Wi-Fi & Bluetooth** | Working (`MT6625LN`) | STA & AP (`solis-wifi`), native BlueZ HCI (`btmtkstp`, `solis-bt`), shared CONSYS power management |
| **Battery, charging & thermal** | Working (`MT6357` + `BQ25601`) | Supervised charging (`4352 mV / 480 mA / 500 mA`, NTC limits, `solis-charge` / `solis-battery`), 16-OPP `schedutil` CPUfreq (`403..1495 MHz`) |
| **RTC, LEDs, button & watchdog** | Working | Persistent 32-bit `MT6397` RTC (`solis-rtc`), 15 PWM LEDs (`ET6034A`), power-button LED gauge + 3 s reboot, hardware `mtk-wdt` |
| **USB-C gadget & cold-boot hotplug** | Working | VBUS-gated RNDIS (`172.16.42.1/24`, SSH) + CDC ACM console; battery cold-boot attach and unplug/replug verified |
| **RAM reclaim (`MD1` off)** | Working (`~914 MiB`) | No physical SIM slot; `mtk-lk-ccci-reclaim` reclaims `+191.875 MiB` of LK normal-boot modem padding (`808 MiB` LowMem+HighMem stress verified) |

Default Debian credentials: user `solis` / password `solis` (passwordless `sudo` via `/etc/sudoers.d/solis`; SSH password login restricted to USB `172.16.42.0/24`), passwordless root on USB serial `/dev/ttyACM0`, and a 600 s auto-reboot failsafe (`touch /run/stay-up` or `sudo touch /etc/solis/disable-failsafe`).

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

See [`kernel7/deb-kernel/README.md`](kernel7/deb-kernel/README.md) for signing/publishing the `apt` repository (`make-apt-repo.py` and `.github/workflows/build-deb-kernel.yml`) and running its offline test suite (`./kernel7/deb-kernel/test-deb-kernel.sh`).

---

## 4. First-Time Unlock, Flashing & Restore

1. **Back up factory partitions first** via `mtkclient` (hold Power ~12-15 s or cold-plug USB to hit MediaTek Preloader `0e8d:2000`; never publish `dump/`).
2. **Unlock bootloader:** `sudo ./venv/bin/python mtkclient/mtk.py da seccfg unlock`
3. **Flash Debian (recommended: prebuilt GitHub Releases, native ext4 on `userdata`):** download `solis-boot-*.img`, `solis-debian-13-armhf-*.img.zst`, `solis-archive-keyring.pgp`, `SHA256SUMS`, and `SHA256SUMS.asc` from [GitHub Releases](https://github.com/rmarchei/solis-lite-linux/releases), verify the signature and checksums against the pinned keyring SHA-256 above, decompress (`zstd -d`), and flash both boot slots plus `userdata` (replaces Android's `/data`, no Stock Android rooting required):
   ```bash
   gpgv --keyring ./solis-archive-keyring.pgp SHA256SUMS.asc SHA256SUMS
   sha256sum --ignore-missing -c SHA256SUMS
   zstd -d solis-debian-13-armhf-r25.img.zst

   sudo ./venv/bin/python mtkclient/mtk.py w recovery solis-boot-7.3.4+deb13-solis-r25.img
   sudo ./venv/bin/python mtkclient/mtk.py w boot solis-boot-7.3.4+deb13-solis-r25.img
   sudo ./venv/bin/python mtkclient/mtk.py w userdata solis-debian-13-armhf-r25.img
   sudo ./venv/bin/python mtkclient/mtk.py reset
   ```
   On first boot, connect via `ssh solis@172.16.42.1` (password `solis`) and run `sudo solis-grow-root` to expand `/` online from 1 GiB to all 5.3 GiB of `userdata`. The signed APT repository is already pre-configured, so `sudo apt update && sudo apt full-upgrade` works immediately.
4. **Alternative (Option B trial boot keeping Stock Android on `boot`):** install `/data/debian.img` onto `userdata` via `kernel7/debian/install-on-device.sh` on rooted Stock Android, flash a boot image to `recovery` (`mtk.py w recovery ...`), and promote to `boot` (`mtk.py w boot ...`) with readback SHA-256 verification once confirmed.

> **Note on exiting `mtkclient`:** `mtk.py reset` sends a Download Agent shutdown while USB VBUS stays supplied (`Disconnect usb cable to power off`), so the board does not auto-boot out of DA mode. Unplug USB for ~2 s and hold Power ~3 s (or hold Power ~12-15 s for a PMIC reset) to boot normally. Once Debian is running, `sudo systemctl reboot` reboots unattended via the hardware watchdog.

Full step-by-step `mtkclient` backup, Stock Android 8.1 rooting (`patch_solis.py`, `solis_adb.py`), and factory restore commands are in [`docs/stock-android-root.md`](docs/stock-android-root.md).

### Optional: Native ext4 on `userdata`

The stage-3 initramfs boots either layout of `userdata` (`mmcblk0p33`): Android's f2fs holding `/data/debian.img` through a loop device (loop mode), or an ext4 labelled `solis-debian` that fills the partition (direct mode: all 5.3 GiB, no loop device, no f2fs clean-unmount requirement). Both modes get the same lock-down: the board's partition table checked (34 partitions, `userdata` at its fixed sectors), the 33 other partitions read-only and the kernel `write_window` set to `userdata`; only a single-device f2fs and an ext4 with its own internal journal are mounted or checked. Migrating keeps the installed system (packages, `/etc/solis/*.conf`, SSH host keys, keyring). Direct mode, the migration, the cutover check, online `solis-grow-root`, live Wi-Fi/APT, and clean `solis-shutdown` relocking are verified on hardware (and in QEMU). Android's own `/data` is gone afterwards: restore the step 2 backup before ever booting Stock Android again. The `recovery` slot must hold a Solis image (never Stock Android); one without the dual-mode initramfs only starts its rescue system on an ext4 `userdata`, without writing to it.

1. **Boot the dual-mode initramfs first, still on `debian.img`:** `sudo apt full-upgrade` to `solis-boot-tools` and `solis-system` `1.0-solis25` or newer, `sudo solis-bootimg build "$(uname -r)"`, promote the staged image to `boot` (from the rescue shell with `solis-flash`: `write-recovery`, a trial boot from `recovery`, `promote-step`; or `mtk.py w boot` with a read-back) and boot it in normal mode. Go on only once `sudo solis-cutover-check` prints `ready` (`--help` lists what it checks: the staged candidate is a fully verified dual-mode image with the installed kernel package's kernel, and the very initramfs this boot unpacked as stage 3 measured it before anything ran; the `boot` slot holds exactly it; `recovery` holds it as well or a reference image of this release; every package file it relies on matches its own `md5sums` record (`dpkg --verify` alone is silent about a file whose record is missing); the generator mask in effect for this boot and on disk; `solis-grow-root`).
2. **Back up `userdata` into a new directory and seal it:** `sudo systemctl poweroff` on the device (it unmounts `userdata` cleanly), then:
   ```bash
   mkdir userdata-backup &&
     sudo ./venv/bin/python mtkclient/mtk.py r userdata userdata-backup/userdata-f2fs.bin &&
     ./kernel7/debian/migrate-to-ext4.sh seal-backup userdata-backup/userdata-f2fs.bin
   ```
3. **Prepare, flash and read back the ext4:** `./kernel7/debian/migrate-to-ext4.sh prepare --from-userdata userdata-backup/userdata-f2fs.bin --out userdata-ext4` (as a normal user: its filesystem tools run in `kernel7/debian/sandbox.sh`, with no block device, no `/proc`, no capability and none of your files but its own work directory or the one image they check), then run the commands it prints: they check that the read-back name is free and `userdata-ext4/userdata-ext4.img` against its checksum, write it, read `userdata` back into the new `userdata-ext4/userdata-readback.bin` and run `verify-readback`, each step only if the one before succeeded. `prepare` creates only the new directory `userdata-ext4` (complete or not at all) and refuses an unsealed or not cleanly unmounted backup, any filesystem naming another device (checked again after each tool that changes it), a path with a comma (mtkclient splits its arguments there), and a root that stage 3 would not boot or that lacks the image part of step 1 (the generator mask, `solis-grow-root`).
4. **Boot only after `verify-readback` printed `ok`:** exit `mtkclient` (`mtk.py reset`, then unplug USB ~2 s and hold Power ~3 s). Stage 3 finds the ext4 and mounts it directly (`(direct mode)` in `/run/solis-debian.log`). `prepare` grows the filesystem to the whole partition by default (and refuses if `resize2fs` would leave a last block group out); with `--size keep` (3 GiB to write instead of 5.4 GB) grow it after this first boot with `sudo solis-grow-root` (`resize2fs` cannot grow the mounted root: this kernel refuses writes to a mounted block device).

To go back, make the capture directory, check the sealed backup right before writing it, write it and check what `userdata` then holds:
```bash
mkdir userdata-restore &&
  (cd userdata-backup && sha256sum -c -- userdata-f2fs.bin.sha256) &&
  sudo ./venv/bin/python mtkclient/mtk.py w userdata userdata-backup/userdata-f2fs.bin &&
  sudo ./venv/bin/python mtkclient/mtk.py r userdata userdata-restore/userdata.bin &&
  ./kernel7/debian/migrate-to-ext4.sh verify-restore userdata-backup/userdata-f2fs.bin userdata-restore/userdata.bin
```
`--from-image out/debian/debian.img` prepares a fresh system instead. In direct mode `touch /.disable-debian` keeps Debian from starting; make it reach the disk before the reboot (`sync`, or any clean reboot): a flag that is only in the journal of an unclean stop is missed by stage 3's first, read-only look, so `e2fsck -p` replays the journal first and only the second look, on the mounted root, keeps Debian from starting. The rescue shell's `solis-debian check|attach|repair|fsck|detach` work in both modes (`touch /run/stay-up` first for a long `repair`, which then keeps the reboot deadline off until it and its `e2fsck` have ended, even if it is killed: without it they only get what is left before the rescue system's 600 s reboot).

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
| `.github/workflows/build-deb-kernel.yml` | Manual GitHub Actions workflow to build `.deb` packages, publish the signed `apt` repo to GitHub Pages, and publish GPG-signed ready-to-flash GitHub Releases |
| `kernel7/` | Base MT6739 Linux `7.3` port (`patches/0001`-`0073` + `wifi.series`, `config/`, `initramfs/`, `debian/`, `tools/`, `PORT_NOTES.md`) |
| `wifi7/` | MT6739 CONSYS / MT6625LN Wi-Fi & Bluetooth driver patches (`0017`-`0179`) and `WIFI_PORT_NOTES.md` |
| `docs/stock-android-root.md` | Detailed `mtkclient` backup, Stock Android 8.1 root (`patch_solis.py`, `solis_adb.py`), and factory restore steps |
| `LICENSE` & `NOTICE` | GNU GPL-2.0-only license (`LICENSE`) and license/provenance summary (`NOTICE`, zero vendor blobs) |
