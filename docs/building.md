# Building from Source, Testing & Advanced Reference

This document covers developer builds, local verification suites, rescue shell access, and hardware USB modes for the Skyroam Solis Lite (`S018L`). For normal installation, see the top-level [`README.md`](../README.md).

## 1. Building Packages and Release Images from Scratch

Everything builds deterministically on any Linux host without root privileges or `dpkg-deb` (user namespaces + `qemu-arm` binfmt are used for the Debian rootfs chroot):

```bash
# 1. Fetch pinned ARM32 cross-toolchain, Alpine initramfs, and reference 7.3.6 source
./kernel7/tools/bootstrap.sh

# 2. Build Debian trixie-backports kernel + unified solis-system .deb packages (uses kernel7/deb-kernel/pins.env)
./kernel7/deb-kernel/build-deb.sh --source debian-backports

#    Or build from the local patched 7.3.6 tree (fast offline iteration):
./kernel7/build.sh
./kernel7/deb-kernel/build-deb.sh --source local

# 3. Build ready-to-flash boot image + 1024 MiB native ext4 Debian 13 release image
./kernel7/debian/build-release.sh --deb-dir kernel7/out/deb --out kernel7/out/release --overwrite
```

See [`kernel7/deb-kernel/README.md`](../kernel7/deb-kernel/README.md) for signing and publishing the GitHub Pages APT repository and GitHub Releases via `.github/workflows/build-deb-kernel.yml`.

## 2. Offline & QEMU Verification Suites

```bash
# Offline installer & backup tests (self-contained, works on a clean checkout)
./kernel7/debian/test-install-release.sh

# Debian rootfs image build + chroot verification (solis-wifi, powerbtn, ssh-keys, charging, RTC)
./kernel7/debian/build.sh image
./kernel7/debian/verify.sh

# Debian .deb packaging, postinst/postrm, and signed APT repo upgrade tests
./kernel7/deb-kernel/test-deb-kernel.sh

# End-to-end signed release image build & byte-for-byte reproducibility tests
./kernel7/debian/test-release.sh kernel7/out/deb
```

## 3. Rescue Shell & On-Device Kernel Promotion (`solis-flash`)

The stage-3 initramfs embedded in every Solis boot image includes an Alpine-based rescue environment over USB serial (`/dev/ttyACM0` on Linux, `/dev/cu.usbmodem*` on macOS).

- To enter the rescue shell intentionally on the next boot, run `sudo touch /.disable-debian && sync && sudo reboot` (remove `/.disable-debian` once done).
- Inside the rescue shell, `solis-debian status|check|attach|repair|fsck|detach` inspects or repairs `userdata` safely under the kernel `write_window`.
- Kernel updates installed by `solis upgrade` (`apt full-upgrade`) are armed automatically for the next reboot (`AUTO_APPLY=yes` in `/etc/solis/boot.conf`) and applied by the stage-3 initramfs (`solis-flash` trial-boot on `recovery`, then `boot` promotion with automatic watchdog rollback). To flash manually from the rescue shell instead (`AUTO_APPLY=no`), use `solis-flash` (`write-recovery`, trial boot `recovery`, then `promote-step`), or flash `boot` + `recovery` from your host using `./install.sh --mode boot-only`.

## 4. USB Modes

| Mode | USB VID:PID | Behavior |
| :--- | :--- | :--- |
| **MediaTek Preloader / BROM** | `0e8d:2000` / `0e8d:0003` | Flashing mode for `mtkclient` (~2-3 s window on cold plug or ~10 s Power reset) |
| **Off-mode charging (Stock)** | `0e8d:20ff` | Offline charging on Stock Android firmware |
| **Stock Android** | `0e8d:2044` | ADB + CDC ACM serial |
| **Debian 13 (`solis`)** | `1d6b:0104` | High-speed RNDIS Ethernet (`172.16.42.1/24`, SSH) + CDC ACM serial console |

## 5. Repository Layout

| Path | Description |
| :--- | :--- |
| `setup.sh`, `backup.sh`, `install.sh`, `Makefile` | Top-level cross-platform (Linux & macOS) host tools |
| `kernel7/deb-kernel/` | `.deb` builder (`build-deb.sh`, `mkdeb.py`), `pins.env`, signed APT repo tool (`make-apt-repo.py`), boot hooks, archive keyring, and test suite |
| `kernel7/debian/` | Debian 13 rootfs builder, `overlay/` (packaged into `solis-system`), release image builder (`build-release.sh`), verification & QEMU suites |
| `kernel7/` | Base MT6739 Linux `7.3` port (`patches/0001`-`0073` + `wifi.series`, `config/`, `initramfs/`, `tools/`, `PORT_NOTES.md`) |
| `wifi7/` | MT6739 CONSYS / MT6625LN Wi-Fi & Bluetooth driver patches and `WIFI_PORT_NOTES.md` |
| `.github/workflows/build-deb-kernel.yml` | GitHub Actions workflow for PR verification, signed GitHub Pages APT repo, and signed GitHub Releases |
| `docs/stock-android-root.md` | Optional Stock Android 8.1 rooting (`patch_solis.py`, `solis_adb.py`) |
