# Debian Kernel & System Packaging (`kernel7/deb-kernel/`)

Automates building installable Debian packages (`.deb`) for the Skyroam Solis Lite (`MT6739`):
- **`linux-image-<krel>_<ver>_armhf.deb`**: Patched kernel (`zImage`, DTBs, CONSYS/Wi-Fi/BT modules, `.notes` SHA-256 attestation) built from either our pinned mainline Linux `7.3.6` tree **or** official Debian **`trixie-backports` `linux-source-7.3`**.
- **`solis-boot-tools_<ver>_armhf.deb`**: On-device `/etc/kernel/postinst.d/zz-solis-bootimg` hook, pure `perl-base` LK boot-image packer/validator, stage-3 base initramfs, and `solis-bootimg` CLI.
- **`solis-system_<ver>_all.deb`**: All Solis Lite userspace tools (`solis-battery`, `solis-charge`, `solis-rtc`, `solis-wifi`, `solis-bt`, `solis-uplink`, power button, USB gadget, failsafe, dynamic MOTD), systemd units, udev rules, networkd profiles, and non-clobbering `/etc/solis/*.conf` defaults from `kernel7/debian/overlay/`.

## Why a Patched Kernel Package (Not Stock `linux-image-armmp` + DKMS Only)?

Unmodified Debian `linux-image-armmp` binaries cannot boot the Solis Lite with DKMS modules alone, because core MT6739 hardware support (`clk-mt6739`, `pinctrl-mt6739`, `pwrap-mt6739`, board DTS, `mmcblk` write-window guard, `mt6357-pwrc` hardware power-off, `bq256xx` charging guard, `musb`/`tphy` VBUS gating, and `mtk-lk-ccci-reclaim`) lives inside built-in `vmlinux` subsystems (`kernel7/patches/0001`-`0073`).

This pipeline solves that cleanly in the standard Debian way:

1. **Host / CI builder (`build-deb.sh` + `mkdeb.py`):**
   - `--source local`: Packages the canonical `7.3.6-solis-wifi7` build alongside `solis-boot-tools` and `solis-system` into deterministic `.deb` archives (works on any Linux host without `dpkg-deb` or root privileges).
   - `--source debian-backports`: Queries `deb.debian.org` `trixie-backports`, verifies the latest `linux-source-7.3` `.deb` SHA-256 against Debian's `Packages.xz` index, applies any auto-gated point-release compatibility patches in `backports-compat/` (skipped automatically once Debian bumps to `7.3.6+`), applies all `kernel7/patches/series` (`0001`-`0073`) + `kernel7/patches/wifi.series` (`151` patches), cross-compiles `armhf`, validates the resulting LK boot image (including stock ODM overlay merge if present), and packages all three `.deb` archives.
   - `--make-repo`: Also generates `Packages` and `Packages.gz` so the output directory can be hosted directly as an `apt` repository (e.g. GitHub Pages or local HTTP server).

2. **On-device automation (`solis-boot-tools` + `solis-system`):**
   - `solis-boot-tools` depends **only** on Debian Essential packages (`perl-base`, `gzip`, `coreutils`): zero extra dependencies on the lean Solis Lite Debian image.
   - Installs `/etc/kernel/postinst.d/zz-solis-bootimg` (sorts after DKMS hooks so any out-of-tree `.ko` modules under `/lib/modules/<krel>/{updates,extra}` are automatically included), `/etc/kernel/postrm.d/zz-solis-bootimg`, `/usr/sbin/solis-bootimg`, `/usr/lib/solis-boot/mkbootimg_solis`, and the stage-3 base initramfs.
   - Whenever `apt upgrade` or `dpkg -i` installs a Solis kernel package, `zz-solis-bootimg` automatically packs `/boot/solis-boot-<krel>.img`, validates every MT6739 LK invariant (header v0, load addresses, `bootopt` 32-bit field, `zImage` + appended DTB magic & `<= 512 KiB`, gzip stream integrity, `<= 24 MiB`, SHA-1 digest), and atomically stages `/var/lib/solis/pending-boot/{candidate.img,candidate.sha256,candidate.meta}`.
   - `solis-system` ships defaults under `/usr/share/solis-system/defaults/` and only copies missing files into `/etc/solis/` (preserving user edits and `0600` on `bt.conf`), installs the dynamic `/etc/update-motd.d/20-solis` banner, and silently migrates the legacy Option-B `/etc/motd` while leaving custom `/etc/motd` files untouched.
   - **Safety-first:** Never modifies raw eMMC `boot` or `recovery` partitions inside `apt` / `dpkg`. Inspect staged images with `solis-bootimg status` and promote safely via `solis-flash` or `mtkclient`.

## Quick Usage

### Build `.deb` packages locally (using `7.3.6-solis-wifi7`)

```bash
./kernel7/deb-kernel/build-deb.sh --source local --make-repo
```

### Build `.deb` packages from official Debian `trixie-backports` (`linux-source-7.3`)

```bash
./kernel7/deb-kernel/build-deb.sh --source debian-backports --make-repo
```

Outputs in `kernel7/out/deb/`:
- `solis-boot-tools_1.0-solis24_armhf.deb`
- `solis-system_1.0-solis24_all.deb`
- `linux-image-<krel>_<ver>_armhf.deb`
- `SHA256SUMS`, `Packages`, `Packages.gz`

### Install or upgrade on the Solis Lite

```bash
# Direct dpkg install (or via apt upgrade if hosting kernel7/out/deb as an apt repo):
sudo dpkg -i solis-boot-tools_*_armhf.deb solis-system_*_all.deb linux-image-*_armhf.deb

# Inspect the automatically generated & LK-validated boot image:
sudo solis-bootimg status

# Verify any image manually:
sudo solis-bootimg verify /var/lib/solis/pending-boot/candidate.img
```

### Run offline verification suite

```bash
./kernel7/deb-kernel/test-deb-kernel.sh
```
