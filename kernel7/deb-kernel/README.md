# Debian Kernel & System Packaging (`kernel7/deb-kernel/`)

Automates building installable Debian packages (`.deb`) for the Skyroam Solis Lite (`MT6739`):
- **`linux-image-<krel>_<ver>_armhf.deb`**: Patched kernel (`zImage`, DTBs, CONSYS/Wi-Fi/BT modules, `.notes` SHA-256 attestation) built from official Debian **`trixie-backports`** (`<ver>+deb13-solis-r<rev>`, pinned in `pins.env`, primary target, co-installable across revisions) or our pinned mainline Linux `7.3.6` reference tree.
- **`linux-image-solis_<ver>_armhf.deb`**: Metapackage depending on the latest `linux-image-<krel>` and `solis-system` (like Debian's `linux-image-armmp`), so `sudo apt full-upgrade` automatically follows future kernel version bumps.
- **`solis-system_<ver>_armhf.deb`**: Single unified system package carrying all Solis Lite userspace tools under standard Debian `/usr` paths (`/usr/bin/solis`, `/usr/lib/solis/*`, `/usr/bin/solis-battery`, `/usr/sbin/solis-*`), first-boot `solis-grow-root.service`, systemd units, udev rules, networkd profiles, non-clobbering `/etc/solis/*.conf` defaults, the `/etc/kernel/postinst.d/zz-solis-bootimg` hook, pure `perl-base` `mkbootimg_solis`, stage-3 base initramfs, and `solis-bootimg` CLI. Declares `Provides`/`Replaces`/`Conflicts: solis-boot-tools` for seamless upgrades from `1.0-solis24`/`1.0-solis25`, masks `systemd-gpt-auto-generator` cleanly in `/etc/systemd/system-generators/`, retires legacy `r24`/`r25` bring-up units (`solis-failsafe`, `solis-boot-report`, `solis-rtc-clock`), and ships `/usr/share/solis-system/solis-apt.sources.example`.
- **`solis-archive-keyring_<ver>_all.deb`**: Public OpenPGP archive signing key (`/usr/share/keyrings/solis-archive-keyring.pgp`, fingerprint `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B`, SHA-256 `20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6`) and DEB822 source `/etc/apt/sources.list.d/solis.sources` (`conffile`) for one-package `apt` setup and automatic future key renewals. Its version is pinned independently in `solis-archive-keyring/VERSION` and only bumped when the signing key or `solis.sources` changes.

The packages are published as a GPG-signed `apt` repository on GitHub Pages (see [Signed apt repository on GitHub Pages](#signed-apt-repository-on-github-pages)).

## Why a Patched Kernel Package (Not Stock `linux-image-armmp` + DKMS Only)?

Unmodified Debian `linux-image-armmp` binaries cannot boot the Solis Lite with DKMS modules alone, because core MT6739 hardware support (`clk-mt6739`, `pinctrl-mt6739`, `pwrap-mt6739`, board DTS, `mmcblk` write-window guard, `mt6357-pwrc` hardware power-off, `bq256xx` charging guard, `musb`/`tphy` VBUS gating, and `mtk-lk-ccci-reclaim`) lives inside built-in `vmlinux` subsystems (`kernel7/patches/0001`-`0073`).

This pipeline solves that cleanly in the standard Debian way:

1. **Host / CI builder (`build-deb.sh` + `mkdeb.py` + `make-apt-repo.py`):**
   - `--source local`: Packages the canonical `7.3.6-solis-wifi7` build alongside `solis-boot-tools` and `solis-system` into deterministic `.deb` archives (works on any Linux host without `dpkg-deb` or root privileges).
   - `--source debian-backports`: Queries `deb.debian.org` `trixie-backports`, verifies the latest `linux-source-7.3` `.deb` SHA-256 against Debian's `Packages.xz` index, applies any auto-gated point-release compatibility patches in `backports-compat/` (skipped automatically once Debian bumps to `7.3.6+`), applies all `kernel7/patches/series` (`0001`-`0073`) + `kernel7/patches/wifi.series` (`153` patches), cross-compiles `armhf` (`<ver>+deb13-solis-r<rev>`), and packages all four `.deb` archives (`linux-image-<krel>` by `pack-linux-image.sh`, `linux-image-solis`, `solis-system`, `solis-archive-keyring`).
   - Both modes then check the boot candidate the packages make, as the device makes it: the kernel package and `solis-boot-tools` unpacked into an empty root and `solis-bootimg build` run there; it must pass the LK checks (with the stock ODM overlay, if present) and `mkbootimg_solis identity` as the dual-mode stage 3 with variant `debian_wifi` and this kernel, and in local mode be `boot_mainline7_debian_wifi.img` byte for byte. The stage-3 base initramfs is built fresh in a directory of the run's own and is kernel-independent; in local mode the kernel is built (`kernel7/build.sh`) before anything is compared.
   - `--make-repo --gpg-key KEY` (or `--make-repo --unsigned` for a local dry run): Also writes a standard Debian archive of the five packages to `<out>/repo/` with `make-apt-repo.py`; `--repo-merge DIR` keeps the packages of an existing repository.

2. **On-device automation (`solis-boot-tools` + `solis-system`):**
   - `solis-boot-tools` depends **only** on Debian Essential packages (`perl-base`, `gzip`, `coreutils`): zero extra dependencies on the lean Solis Lite Debian image.
   - Installs `/etc/kernel/postinst.d/zz-solis-bootimg` (sorts after DKMS hooks so any out-of-tree `.ko` modules under `/lib/modules/<krel>/{updates,extra}` are automatically included), `/etc/kernel/postrm.d/zz-solis-bootimg`, `/usr/sbin/solis-bootimg`, `/usr/lib/solis-boot/mkbootimg_solis`, and the stage-3 base initramfs.
   - Whenever `apt upgrade` or `dpkg -i` installs a Solis kernel package, `zz-solis-bootimg` automatically packs `/boot/solis-boot-<krel>.img`: the base initramfs followed by a bundle (`mkbootimg_solis pack-bundle`) holding only the kernel's notes digest, the variant, `/lib/modules/<krel>` and `boot-bundle.id` (SHA-256 over the base's identity, the kernel and DTB bytes, the bundle's content and the variant). It validates every MT6739 LK invariant (header v0, load addresses, `bootopt` 32-bit field, `zImage` + appended DTB magic & `<= 512 KiB`, gzip stream integrity, `<= 24 MiB`, SHA-1 digest), verifies the ramdisk strictly (`mkbootimg_solis identity`), and stages `/var/lib/solis/pending-boot/{candidate.img,candidate.sha256,candidate.meta}` as one generation: the three are written from the image this run built and verified (never from the `--output` path another run may be writing), synced and checked in a new directory beside it, and `pending-boot` (a symlink to it) is switched over in one rename, one build at a time (`/var/lib/solis/.pending-boot.lock`, which `solis-bootimg status` takes too); a plain `pending-boot` directory left by an older `solis-bootimg` is exchanged for that symlink in one `renameat2(RENAME_EXCHANGE)` (`mkbootimg_solis swap-path`). A reader sees the previous generation or the new one, never a mix and never nothing, whatever stops a build.
   - `solis-system` ships defaults under `/usr/share/solis-system/defaults/` and only copies missing files into `/etc/solis/` (preserving user edits and `0600` on `bt.conf`), installs the dynamic `/etc/update-motd.d/20-solis` banner, and silently migrates the legacy Option-B `/etc/motd` while leaving custom `/etc/motd` files untouched. It never enables the `apt` repository by itself.
   - **Safe direct kernel updates:** Never writes to raw eMMC `boot` or `recovery` partitions inside `apt` / `dpkg`. On a booted system with `AUTO_APPLY=yes` in `/etc/solis/boot.conf` (the default), installing or selecting a different kernel arms `/var/lib/solis/boot-apply.meta` so the stage-3 initramfs (`boot-apply`) verifies the staged candidate, opens the kernel `write_window` strictly for `boot`, flashes and read-back verifies it, re-locks eMMC, and boots straight into the new kernel. Run `solis boot auto off` to keep updates staged-only, or `./install.sh --tag <previous-tag> --mode boot-only` over USB to roll back without touching `userdata`.

## Quick Usage

### Build `.deb` packages locally (using `7.3.6-solis-wifi7`)

```bash
./kernel7/deb-kernel/build-deb.sh --source local
```

### Build `.deb` packages from official Debian `trixie-backports` (pinned in `pins.env`)

```bash
./kernel7/deb-kernel/build-deb.sh --source debian-backports
```

Outputs in `kernel7/out/deb/`:
- `solis-system_1.0-solis<rev>_armhf.deb`
- `solis-archive-keyring_<pinned-ver>_all.deb` (version pinned in `solis-archive-keyring/VERSION`)
- `linux-image-<krel>_<ver>_armhf.deb`
- `linux-image-solis_<ver>_armhf.deb`
- `SHA256SUMS`
- with `--make-repo`: `repo/` (the `apt` repository below)

Add `--make-repo --unsigned` for a local dry-run repository, or `--make-repo --gpg-key FPR` to sign it (the passphrase, if any, from `SOLIS_APT_GPG_PASSPHRASE` or the gpg agent); `--repo-dir DIR` and `--repo-merge DIR` choose where it goes and which repository to extend.

### Install or upgrade on the Solis Lite

```bash
# Direct dpkg install (or apt, once the signed repository is configured):
sudo dpkg -i solis-system_*_armhf.deb linux-image-*_armhf.deb

# Inspect the automatically generated & LK-validated boot image:
sudo solis boot status

# Verify any image manually:
sudo solis boot verify /var/lib/solis/pending-boot/candidate.img
```

### Run offline verification suite

```bash
./kernel7/deb-kernel/test-deb-kernel.sh
./kernel7/deb-kernel/test-deb-kernel.sh --debs kernel7/out/deb
```

The first form needs the local kernel build (`kernel7/build.sh`) and builds the packages itself; `--debs DIR` checks the 4 packages of any `build-deb.sh` output (either `--source`) and skips what compares with the local reference images. The suite needs `gpg` and `gpgv` (it signs with an ephemeral key in its own temporary `GNUPGHOME` and serves the repository on a loopback HTTP port); `TMPDIR` chooses where it works. Set `SOLIS_OFFLINE_ONLY=1` to skip the live GitHub Pages check at the end. When run online, `fetch-published.sh` fetches the live signed repository into `out/published/`, verifies every signature and hash before every use, gives a caller that reads several of its files a private verified copy (`--copy DIR`), and supports `SOLIS_PUBLISHED_FIXTURE=DIR` for offline copies. It also runs the ramdisk verifier under Debian 13's armhf `perl-base` when `out/debian/rootfs` (`debian/build.sh`) and the `qemu-arm` binfmt handler are there.

## Signed apt repository on GitHub Pages

`make-apt-repo.py` (Python 3 stdlib plus `gpg`/`gpgv`) writes a static Debian archive:

```
index.html                                     package list and setup steps
solis-archive-keyring.pgp                      binary OpenPGP public key (apt Signed-By)
pool/main/*.deb                                latest release packages (older .debs archived in GitHub Releases)
dists/trixie/Release                           MD5Sum + SHA256 of every index
dists/trixie/InRelease                         clearsigned Release
dists/trixie/Release.gpg                       detached signature of Release
dists/trixie/main/binary-armhf/Packages{,.gz}  armhf and all packages
dists/trixie/main/binary-all/Packages{,.gz}    all packages
```

- **Deterministic:** stanzas are sorted by package, architecture, and Debian version (`dpkg` ordering); `Packages.gz` and the `Release` `Date` come from `SOURCE_DATE_EPOCH`. Only the signatures carry the signing time.
- **Latest-only Pages pool + archived GitHub Releases:** GitHub Pages publishes only the latest release's 4 `.deb` packages (`build --date-from DIR`), keeping the Pages site small (~12 MB) while preserving monotonic `Release` `Date` so `apt` never rejects an update. Every release's `.deb` packages are archived permanently in its signed GitHub Release as `solis-debs-r<rev>.tar`. `build --merge DIR` remains available when a multi-version pool is explicitly wanted, and `prune-latest` trims an existing verified multi-version repository down to its single newest release verbatim.
- **Fail-closed signing:** `build` needs either `--gpg-key KEY` or an explicit `--unsigned`. With a key, any `gpg` failure (unknown, ambiguous, expired or non-signing key, missing passphrase) aborts, and so does a self-check with `gpgv` of `InRelease` and `Release.gpg`. `--require-sign` also fails when the key argument is empty. The new tree is written next to the old one and swapped in only after everything passed, so a failure leaves an existing repository untouched.
- **apt policy:** signatures use SHA-512; `verify` and `fetch` accept only SHA-256/384/512 signatures, as `apt` 3.0 (`sqv`) on trixie does.
- `Architectures: all armhf` plus `No-Support-for-Architecture-all: Packages`, as in the Debian archive: `solis-archive-keyring` (`Architecture: all`) is listed in both indices.

```bash
# standalone use
./kernel7/deb-kernel/make-apt-repo.py build --repo DIR [--date-from OLD | --merge OLD] --gpg-key FPR --require-sign FILE.deb...
./kernel7/deb-kernel/make-apt-repo.py prune-latest --from OLD --keyring solis-archive-keyring.pgp --repo DIR --gpg-key FPR --require-sign
./kernel7/deb-kernel/make-apt-repo.py build --repo DIR --unsigned FILE.deb...
./kernel7/deb-kernel/make-apt-repo.py verify --repo DIR --keyring solis-archive-keyring.pgp
./kernel7/deb-kernel/make-apt-repo.py fetch --url https://rmarchei.github.io/solis-lite-linux/ \
    --keyring solis-archive-keyring.pgp --out OLD
./kernel7/deb-kernel/make-apt-repo.py check-upgrade --repo OLD --keyring solis-archive-keyring.pgp FILE.deb...
```

`verify` checks `InRelease` and `Release.gpg` with `gpgv`, that `InRelease` signs exactly `Release`, every `Release` size/MD5/SHA-256, `Packages.gz` against `Packages`, and every pool file against `Packages` (with no unlisted pool files). `fetch` downloads a published repository through its `InRelease` and `Release.gpg` (both verified against the given keyring, the same text), every index `Release` lists and every pool file, each against the signed hashes, keeps the signed metadata, and runs `verify` on what it wrote, so the copy can be verified again offline. A site without a repository (HTTP 404) is an error unless `--allow-empty` (only for the very first publication: an empty pool); any other error fails. `check-upgrade` verifies the published copy the same way and refuses a missing or empty one (unless `--allow-empty`), two new packages of one name and architecture, any new package that is not strictly newer than every published version of it (except a byte-identical `solis-archive-keyring` at its highest published version when at least one other package is newer), or an all-unchanged set.

### Why a Pages artifact (not a `gh-pages` branch)

The workflow deploys with the official `actions/configure-pages`, `actions/upload-pages-artifact`, and `actions/deploy-pages`. Every deployment replaces the whole site, so the publish job first fetches the live site back with `make-apt-repo.py fetch`, verified against the signing key, checks with `check-upgrade` that the new packages strictly upgrade it, and builds a fresh signed site containing only the new release's packages while keeping `Release` `Date` monotonic via `--date-from` (the workflow input `initial_publication` passes `--allow-empty` to both, for the very first deployment only; `prune_pages=true` trims an already-published multi-version site down to its single newest release without rebuilding). Older releases' `.deb` packages stay permanently archived in GitHub Releases (`solis-debs-r<rev>.tar`).

### One-time setup (repository owner)

1. **Generate the archive signing key** on a trusted machine, in a keyring used only for it:

   ```bash
   export GNUPGHOME="$(mktemp -d)"
   gpg --quick-gen-key 'Solis Lite Linux APT archive signing key' ed25519 sign 5y
   FPR=$(gpg --with-colons --list-secret-keys | awk -F: '$1 == "fpr" { print $10; exit }')
   echo "$FPR"
   gpg --armor --export-secret-keys "$FPR" > solis-apt-private.asc
   gpg --export --export-options export-minimal "$FPR" > solis-archive-keyring.pgp
   sha256sum solis-archive-keyring.pgp
   ```

   Record the fingerprint and the keyring SHA-256. Back up `solis-apt-private.asc` and the revocation certificate in `$GNUPGHOME/openpgp-revocs.d/` offline. Use `ed25519` (or `rsa4096`): `apt` on trixie verifies with `sqv`, which reads OpenPGP v4 keys; do not create a v5 or post-quantum key with GnuPG 2.5. Before the key expires, import the backup into a fresh `GNUPGHOME`, extend it with `gpg --quick-set-expire "$FPR" 5y`, and update the secret.

2. **Store it as GitHub secrets** (the passphrase only if you set one):

   ```bash
   gh secret set SOLIS_APT_GPG_PRIVATE_KEY --repo rmarchei/solis-lite-linux < solis-apt-private.asc
   gh secret set SOLIS_APT_GPG_PASSPHRASE --repo rmarchei/solis-lite-linux
   shred -u solis-apt-private.asc
   gpgconf --kill all
   rm -rf "$GNUPGHOME"
   ```

   The publish job refuses to run if `SOLIS_APT_GPG_PRIVATE_KEY` is missing or holds more than one secret key.

3. **Enable GitHub Pages with GitHub Actions as the source** (Settings -> Pages -> Build and deployment -> Source: GitHub Actions, or `gh api -X POST repos/rmarchei/solis-lite-linux/pages -f build_type=workflow`). Under Settings -> Environments -> `github-pages`, allow deployments from `main` only.

### Publish a release

Use the standard release procedure documented in [`docs/building.md`](../../docs/building.md#cutting-a-release):

```bash
# After bumping SOLIS_REV in kernel7/deb-kernel/pins.env and committing on main:
make gate
git push origin main
make release        # dry run
make release YES=1  # dispatches build-deb-kernel.yml, watches it, and verifies Release + Pages APT repo
```

`make release YES=1` runs `tools/ci/release.sh`, which dispatches `build-deb-kernel.yml` on `main` using `SOLIS_RELEASE_SOURCE` and `SOLIS_REV` from `pins.env` with `build_images=true`, `publish_release=true`, and `publish_pages=true`, watches the workflow, and verifies both the signed GitHub Release (with `verify.sh --release --no-unpack` by default, or full rootfs unpack with `FULL=1` / `--full`) and the published GitHub Pages APT repository.

`publish_pages` defaults to `false`, and the publish job runs only on `main`. It holds the only `pages: write` / `id-token: write` permissions (the workflow default stays `contents: read`) and runs one at a time. It checks the built packages against `SHA256SUMS`, imports the key into an ephemeral `0700` `GNUPGHOME`, fetches and verifies the published pool, verifies strict version upgrades via `check-upgrade`, builds the single-release repository (`--date-from`, `SOURCE_DATE_EPOCH` = commit time), signs `InRelease` and `Release.gpg`, exports `solis-archive-keyring.pgp`, verifies both signatures with `gpgv` and every `Release` and `Packages` hash, deletes the key, and deploys.

To prune an already-published multi-version GitHub Pages repository down to its single newest release without rebuilding:

```bash
gh workflow run build-deb-kernel.yml --repo rmarchei/solis-lite-linux --ref main -f prune_pages=true
```

### Ready-to-flash GitHub Releases (`build-release.sh`)

The same workflow builds reproducible, GPG-signed initial-install images from the exact `.deb` packages built in `build-deb` and publishes them as a GitHub Release (`publish_release=true`, `main` branch only; `publish-release` is the only job with `contents: write` and refuses to overwrite an existing tag or release). Normal releases publish both GitHub Pages and the GitHub Release via `make release YES=1`; for a release-only dispatch without updating Pages:

```bash
./tools/ci/release.sh --no-pages --yes
```

To build or test release images locally without root or `dpkg-deb`:

```bash
./kernel7/debian/build-release.sh --deb-dir kernel7/out/deb --out kernel7/out/release
./kernel7/debian/test-release.sh kernel7/out/deb
```

`build-release.sh` installs all four built `.deb` packages (`solis-archive-keyring`, `solis-system`, `linux-image-<krel>`, `linux-image-solis`) inside the pinned Debian 13 `armhf` rootfs, asserts that the host-packed `solis-boot-<krel>-r<rev>.img`, `/boot/solis-boot-<krel>.img`, and `/var/lib/solis/pending-boot/candidate.img` are byte-for-byte identical, runs `dpkg --audit`, `dpkg --verify`, hygiene checks (zero vendor blobs, zero SSH host keys, empty `/etc/machine-id`, `bt.conf` `0600`), packs a reproducible 1024 MiB native ext4 image (`e2fsprogs 1.47.4`), verifies it with `e2fsck -fn` and sandboxed `rootcheck.py`, compresses to `solis-debian-13-armhf-r<rev>.img.zst` with round-trip SHA-256 verification, archives the 4 `.deb` packages into a deterministic `solis-debs-r<rev>.tar` (so GitHub Releases never rewrites `~` characters in Debian package versions), and writes `SHA256SUMS` (plus `SHA256SUMS.asc` when signed with `--gpg-key` or in `publish-release`). On first boot, `solis-grow-root.service` expands `/` online to all 5.3 GiB of `userdata`.

### Automated Debian kernel tracking (`renovate.json` + `pins.env`)

`kernel7/deb-kernel/pins.env` pins the current Debian `trixie-backports` kernel version (`BACKPORTS_VERSION`; `linux-source-<major>.<minor>` is derived automatically), and `renovate.json` tracks all `trixie-backports` `linux` uploads against Debian's official `sources.debian.org` API via a custom JSON datasource (`versioning=deb`, plus `github-actions` versions). When Debian publishes a newer point release (`7.3.x`) or moves `trixie-backports` to a newer kernel series (`7.4+`), Renovate opens a PR updating `BACKPORTS_VERSION`; the workflow's read-only `pull_request` trigger (`contents: read`, no signing secrets) automatically runs `build-deb` and `build-images` to verify that all 73 base + 153 Wi-Fi/BT patches, LK checks, and rootfs checks pass cleanly before you review, merge, and run a manual `workflow_dispatch` publish with the next `rev`.

### Use it on the Solis Lite

Option A (recommended, installs the keyring package so future key renewals arrive via `apt`; copy the current `solis-archive-keyring` package URL from `https://rmarchei.github.io/solis-lite-linux/`):

```bash
KEYRING_DEB=$(curl -fsSL https://rmarchei.github.io/solis-lite-linux/ | grep -oE 'pool/main/solis-archive-keyring_[^"]+\.deb' | tail -n 1)
curl -fsSLo /tmp/solis-archive-keyring.deb "https://rmarchei.github.io/solis-lite-linux/$KEYRING_DEB"
sudo dpkg -i /tmp/solis-archive-keyring.deb
rm -f /tmp/solis-archive-keyring.deb
sha256sum /usr/share/keyrings/solis-archive-keyring.pgp    # expected: 20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6
sudo apt update
sudo apt install linux-image-solis solis-system
# Later, to pull both package updates and new Debian kernel releases:
sudo apt update && sudo apt full-upgrade
```

Option B (manual keyring + template from `solis-system`):

```bash
sudo curl -fsSLo /usr/share/keyrings/solis-archive-keyring.pgp \
    https://rmarchei.github.io/solis-lite-linux/solis-archive-keyring.pgp
sha256sum /usr/share/keyrings/solis-archive-keyring.pgp    # expected: 20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6
sudo cp /usr/share/solis-system/solis-apt.sources.example /etc/apt/sources.list.d/solis.sources
sudo apt update
sudo apt install linux-image-solis solis-system
```

The template is DEB822:

```
Types: deb
URIs: https://rmarchei.github.io/solis-lite-linux/
Suites: trixie
Components: main
Architectures: armhf
Signed-By: /usr/share/keyrings/solis-archive-keyring.pgp
```

Once `linux-image-solis` and `solis-system` are installed, `solis upgrade` (or `sudo apt update && sudo apt full-upgrade`) automatically tracks newer versions of `solis-system` and new Debian kernel releases (via `linux-image-solis` pulling the latest `linux-image-<krel>`). Installing a kernel stages `/var/lib/solis/pending-boot/candidate.img` and, with the default `AUTO_APPLY=yes` in `/etc/solis/boot.conf`, arms it so the stage-3 initramfs flashes and read-back verifies `boot` on the next reboot. Run `solis boot auto off` to keep updates staged-only, or `./install.sh --tag <previous-tag> --mode boot-only` over USB to roll back without touching `userdata`.
