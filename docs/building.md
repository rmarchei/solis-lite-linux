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

## 2. Checks, Verification Suites & Release Procedure

`tools/ci/run.sh` runs every check and procedure of this repository in tiers; each step logs to `out/ci/<tier>.XXXXXX/logs/<step>.log` and the run ends with a summary (exit 0 = no step failed). The Makefile wraps the tiers:

| Make target | Tier | What it runs |
| :--- | :--- | :--- |
| `make check` | `fast` | shellcheck (new findings beyond `tools/ci/shellcheck.baseline`), `sh -n`, `dash -n` and initramfs `busybox sh -n`, Python and Perl syntax, JSON and workflows, the privacy and hygiene scan (`tools/ci/privacy-scan.py`: unit identifiers from `hwparam.json`, MAC addresses, IMEIs, keys, home paths, e-mail addresses, Wi-Fi passphrases, em/en dashes in docs, tracked files `.gitignore` excludes; it prints where, never what), patch manifests (`tools/ci/check-patches.sh`), the self-tests of this tooling (`tools/ci/test-ci.sh`), installer and backup suite. Nothing is built; about a minute. |
| `make replay` | `replay` | `linux-7.3.6.tar.xz` plus `kernel7/patches` replayed and checked against `TREE_SHA` |
| `make packages` | `packages` | `test-deb-kernel.sh --debs DIR` on built packages (`DEBS=`, default `kernel7/out/deb`): everything that needs no local kernel build |
| `make verify` | `offline` | local kernel, packages, Debian image and release image built; then `test-solis-guard.sh`, `test-deb-kernel.sh`, `verify.sh` on both images, `test-migrate.sh`, `test-release.sh`, and the installer suite on the real boot image |
| `make qemu` | `qemu` | the emulator suite, one step per `test.py` group (`QEMU_GROUPS="fallback direct"`, default all) |
| `make gate` | `gate` | pre-release gate: clean tree, `offline` builds, `fast`, `replay`, the offline suites with the live repository checks; then the packages a release ships (`--source SOLIS_RELEASE_SOURCE` of `pins.env`, what `make release` dispatches): their checks, their release image and `verify.sh --release` on it, the published repository accepting them, no GitHub Release for `SOLIS_REV` yet |
| `make release` | | `tools/ci/release.sh`: prints the dispatch of the release workflow for `SOLIS_REV` (`REV=` to override); only `YES=1` dispatches it, from a clean `main` equal to `origin/main`, follows the run, then verifies the published release (`--no-unpack` by default: GPG signature, SHA-256 checksums, keyring match, and LK boot check; pass `FULL=1` or `--full` to also unpack and re-run `qemu-user` rootfs checks) and that the apt repository serves exactly its revision. `tools/ci/release.sh --verify TAG` checks a published release alone (a tag `r<N>` must hold revision N; an apt repository that has moved on to a newer revision is a warning; `--no-pages` leaves the repository out; `--full` runs full rootfs unpack checks) |
| `make smoke` | | `tools/ci/device-smoke.sh`: read-only checks of a booted device over SSH (kernel and revision, Debian userspace, root on `userdata`, eMMC locked, no failed unit, no update left armed). `SMOKE_ARGS="--wait 300 --booted-after $(date +%s)"` waits for the device to come back from a reboot and proves it rebooted; `--sudo` adds the boot's journal and kernel log |

The suites also run on their own:

```bash
./kernel7/debian/test-install-release.sh                 # installer & backup (self-contained)
./kernel7/debian/build.sh image && ./kernel7/debian/verify.sh
./kernel7/debian/verify.sh --release DIR                # a published release's downloaded assets (signed; boot image, rootfs, .deb archive, keyring)
./kernel7/debian/verify.sh --release kernel7/out/release --allow-unsigned  # a local build
./kernel7/deb-kernel/test-deb-kernel.sh                  # needs the local kernel build
./kernel7/deb-kernel/test-deb-kernel.sh --debs kernel7/out/deb
./kernel7/debian/test-release.sh kernel7/out/deb         # two release builds, byte for byte
```

CI: `.github/workflows/checks.yml` runs `fast`, actionlint and `replay` on every push and pull request. `build-deb-kernel.yml` builds the packages (the revision defaults to `SOLIS_REV` in `kernel7/deb-kernel/pins.env`), runs `test-deb-kernel.sh --debs` on them, and checks the release image it builds with `verify.sh --release`. `heavy-checks.yml` runs the QEMU suite, `test-solis-guard.sh`, `test-migrate.sh` and `test-release.sh` on demand (`workflow_dispatch`).

### Cutting a Release

Every published release (signed GitHub Release images + signed GitHub Pages APT repository) follows this sequence on `main`:

1. **Bump the release revision:** Increment `SOLIS_REV` in `kernel7/deb-kernel/pins.env` (and update `BACKPORTS_VERSION` if targeting a newer Debian `trixie-backports` kernel). Leave `kernel7/deb-kernel/solis-archive-keyring/VERSION` unchanged unless the signing key or `solis.sources` changed.
2. **Commit on `main`:** Commit the bump locally with a DCO sign-off (`git commit -s`) so the working tree is clean.
3. **Run the pre-release gate locally:**
   ```bash
   make gate
   ```
   This verifies a clean tree, builds local and `SOLIS_RELEASE_SOURCE` (`debian-backports`) packages and release images, runs `fast`, `replay`, all offline and live APT suites, confirms the live GitHub Pages repo accepts the upgrade, and verifies no `r<SOLIS_REV>` GitHub Release exists yet. When boot, initramfs, rootfs, Wi-Fi/BT, LED, or systemd behavior changed, also run `make qemu`.
4. **Push `main`:**
   ```bash
   git push origin main
   ```
   `make release` refuses to dispatch unless local `main` is clean and equal to `origin/main`.
5. **Dry-run, dispatch, and verify the published release:**
   ```bash
   make release        # dry run: prints the exact gh workflow run command
   make release YES=1  # dispatches build-deb-kernel.yml, watches it, and verifies both GitHub Release and Pages APT repo
   ```
   After the workflow succeeds, `tools/ci/release.sh` automatically downloads the published `r<SOLIS_REV>` assets, runs `kernel7/debian/verify.sh --release --no-unpack` (requiring a valid archive-key signature on `SHA256SUMS.asc`, exact revision match, `solis-debs-r<rev>.tar`, SHA-256 match for every asset, keyring match, and LK boot image check; pass `FULL=1` / `--full` to also unpack and re-run the `qemu-user` rootfs suite that CI already ran), and fetches the live GitHub Pages APT repository to confirm it serves `solis-system 1.0-solis<rev>`. To re-verify a published tag later from a compatible checkout, run `./tools/ci/release.sh --verify r<rev>` (add `--full` for a full rootfs unpack).
6. **Hardware smoke test (optional, recommended):** Record the host timestamp before rebooting the Solis Lite after `solis upgrade` (or flashing with `./install.sh`), wait for the old SSH session to drop during reboot, then run:
   ```bash
   T=$(date +%s)
   # reboot the Solis Lite now, then wait for the new boot:
   make smoke SMOKE_ARGS="--wait 300 --booted-after $T --sudo"
   ```

## 3. Rescue Shell & On-Device Kernel Promotion (`solis-flash`)

The stage-3 initramfs embedded in every Solis boot image includes an Alpine-based rescue environment over USB serial (`/dev/ttyACM0` on Linux, `/dev/cu.usbmodem*` on macOS).

- To enter the rescue shell intentionally on the next boot, run `sudo touch /.disable-debian && sync && sudo reboot` (remove `/.disable-debian` once done).
- Inside the rescue shell, `solis-debian status|check|attach|repair|fsck|detach` inspects or repairs `userdata` safely under the kernel `write_window`.
- Kernel updates installed by `solis upgrade` (`apt full-upgrade`) are armed automatically for the next reboot (`AUTO_APPLY=yes` in `/etc/solis/boot.conf`) and flashed directly to `boot` by the stage-3 initramfs under the kernel's `write_window` guard (with read-back SHA-256 verification). To roll back or recover over USB without touching `userdata`, run `./install.sh --tag <previous-tag> --mode boot-only`.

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
