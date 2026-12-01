# Debian Kernel & System Packaging (`kernel7/deb-kernel/`)

Automates building installable Debian packages (`.deb`) for the Skyroam Solis Lite (`MT6739`):
- **`linux-image-<krel>_<ver>_armhf.deb`**: Patched kernel (`zImage`, DTBs, CONSYS/Wi-Fi/BT modules, `.notes` SHA-256 attestation) built from official Debian **`trixie-backports` `linux-source-7.3`** (`<ver>+deb13-solis`, primary target) or our pinned mainline Linux `7.3.6` reference tree.
- **`linux-image-solis_<ver>_armhf.deb`**: Metapackage depending on the latest `linux-image-<krel>` and `solis-boot-tools` (like Debian's `linux-image-armmp`), so `sudo apt full-upgrade` automatically follows future kernel version bumps.
- **`solis-boot-tools_<ver>_armhf.deb`**: On-device `/etc/kernel/postinst.d/zz-solis-bootimg` hook, pure `perl-base` LK boot-image packer/validator and strict initramfs verifier (`mkbootimg_solis identity`), the stage-3 base initramfs (the same for every kernel; boots the root from `debian.img` on f2fs `userdata` or from a native ext4 `userdata`), the list of this release's reference boot images (`reference-images.sha256`), and `solis-bootimg` CLI.
- **`solis-system_<ver>_all.deb`**: All Solis Lite userspace tools (`solis-battery`, `solis-charge`, `solis-rtc`, `solis-wifi`, `solis-bt`, `solis-uplink`, `solis-grow-root`, `solis-cutover-check`, power button, USB gadget, failsafe, dynamic MOTD), systemd units, udev rules, networkd profiles, non-clobbering `/etc/solis/*.conf` defaults from `kernel7/debian/overlay/`, a `postinst` that masks `systemd-gpt-auto-generator` in `/etc/systemd/system-generators/` only where nothing is there yet (with a native ext4 `userdata` the root is an eMMC partition) by a symlink to the package's empty `/usr/share/solis-system/gpt-auto-generator.mask` (systemd masks with an empty file; the target marks the mask as the package's, so `postrm` removes only that symlink and never an administrator's file or own mask, even a later `/dev/null` symlink in its place), and the inactive `apt` template `/usr/share/solis-system/solis-apt.sources.example`.
- **`solis-archive-keyring_<ver>_all.deb`**: Public OpenPGP archive signing key (`/usr/share/keyrings/solis-archive-keyring.pgp`, fingerprint `95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B`, SHA-256 `20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6`) and DEB822 source `/etc/apt/sources.list.d/solis.sources` (`conffile`) for one-package `apt` setup and automatic future key renewals.

The packages are published as a GPG-signed `apt` repository on GitHub Pages (see [Signed apt repository on GitHub Pages](#signed-apt-repository-on-github-pages)).

## Why a Patched Kernel Package (Not Stock `linux-image-armmp` + DKMS Only)?

Unmodified Debian `linux-image-armmp` binaries cannot boot the Solis Lite with DKMS modules alone, because core MT6739 hardware support (`clk-mt6739`, `pinctrl-mt6739`, `pwrap-mt6739`, board DTS, `mmcblk` write-window guard, `mt6357-pwrc` hardware power-off, `bq256xx` charging guard, `musb`/`tphy` VBUS gating, and `mtk-lk-ccci-reclaim`) lives inside built-in `vmlinux` subsystems (`kernel7/patches/0001`-`0073`).

This pipeline solves that cleanly in the standard Debian way:

1. **Host / CI builder (`build-deb.sh` + `mkdeb.py` + `make-apt-repo.py`):**
   - `--source local`: Packages the canonical `7.3.6-solis-wifi7` build alongside `solis-boot-tools` and `solis-system` into deterministic `.deb` archives (works on any Linux host without `dpkg-deb` or root privileges).
   - `--source debian-backports`: Queries `deb.debian.org` `trixie-backports`, verifies the latest `linux-source-7.3` `.deb` SHA-256 against Debian's `Packages.xz` index, applies any auto-gated point-release compatibility patches in `backports-compat/` (skipped automatically once Debian bumps to `7.3.6+`), applies all `kernel7/patches/series` (`0001`-`0073`) + `kernel7/patches/wifi.series` (`151` patches), cross-compiles `armhf` (`<ver>+deb13-solis`), and packages all five `.deb` archives (`linux-image-<krel>` by `pack-linux-image.sh`, `linux-image-solis`, `solis-boot-tools`, `solis-system`, `solis-archive-keyring`).
   - Both modes then check the boot candidate the packages make, as the device makes it: the kernel package and `solis-boot-tools` unpacked into an empty root and `solis-bootimg build` run there; it must pass the LK checks (with the stock ODM overlay, if present) and `mkbootimg_solis identity` as the dual-mode stage 3 with variant `debian_wifi` and this kernel, and in local mode be `boot_mainline7_debian_wifi.img` byte for byte. The stage-3 base initramfs is built fresh in a directory of the run's own and is kernel-independent; in local mode the kernel is built (`kernel7/build.sh`) before anything is compared.
   - `--make-repo --gpg-key KEY` (or `--make-repo --unsigned` for a local dry run): Also writes a standard Debian archive of the five packages to `<out>/repo/` with `make-apt-repo.py`; `--repo-merge DIR` keeps the packages of an existing repository.

2. **On-device automation (`solis-boot-tools` + `solis-system`):**
   - `solis-boot-tools` depends **only** on Debian Essential packages (`perl-base`, `gzip`, `coreutils`): zero extra dependencies on the lean Solis Lite Debian image.
   - Installs `/etc/kernel/postinst.d/zz-solis-bootimg` (sorts after DKMS hooks so any out-of-tree `.ko` modules under `/lib/modules/<krel>/{updates,extra}` are automatically included), `/etc/kernel/postrm.d/zz-solis-bootimg`, `/usr/sbin/solis-bootimg`, `/usr/lib/solis-boot/mkbootimg_solis`, and the stage-3 base initramfs.
   - Whenever `apt upgrade` or `dpkg -i` installs a Solis kernel package, `zz-solis-bootimg` automatically packs `/boot/solis-boot-<krel>.img`: the base initramfs followed by a bundle (`mkbootimg_solis pack-bundle`) holding only the kernel's notes digest, the variant, `/lib/modules/<krel>` and `boot-bundle.id` (SHA-256 over the base's identity, the kernel and DTB bytes, the bundle's content and the variant). It validates every MT6739 LK invariant (header v0, load addresses, `bootopt` 32-bit field, `zImage` + appended DTB magic & `<= 512 KiB`, gzip stream integrity, `<= 24 MiB`, SHA-1 digest), verifies the ramdisk strictly (`mkbootimg_solis identity`), and stages `/var/lib/solis/pending-boot/{candidate.img,candidate.sha256,candidate.meta}` as one generation: the three are written from the image this run built and verified (never from the `--output` path another run may be writing), synced and checked in a new directory beside it, and `pending-boot` (a symlink to it) is switched over in one rename, one build at a time (`/var/lib/solis/.pending-boot.lock`, which `solis-bootimg status` takes too); a plain `pending-boot` directory left by an older `solis-bootimg` is exchanged for that symlink in one `renameat2(RENAME_EXCHANGE)` (`mkbootimg_solis swap-path`). A reader sees the previous generation or the new one, never a mix and never nothing, whatever stops a build.
   - `solis-system` ships defaults under `/usr/share/solis-system/defaults/` and only copies missing files into `/etc/solis/` (preserving user edits and `0600` on `bt.conf`), installs the dynamic `/etc/update-motd.d/20-solis` banner, and silently migrates the legacy Option-B `/etc/motd` while leaving custom `/etc/motd` files untouched. It never enables the `apt` repository by itself.
   - **Safety-first:** Never modifies raw eMMC `boot` or `recovery` partitions inside `apt` / `dpkg`. Inspect staged images with `solis-bootimg status` and promote safely via `solis-flash` or `mtkclient`.

## Quick Usage

### Build `.deb` packages locally (using `7.3.6-solis-wifi7`)

```bash
./kernel7/deb-kernel/build-deb.sh --source local
```

### Build `.deb` packages from official Debian `trixie-backports` (`linux-source-7.3`)

```bash
./kernel7/deb-kernel/build-deb.sh --source debian-backports
```

Outputs in `kernel7/out/deb/`:
- `solis-boot-tools_1.0-solis25_armhf.deb`
- `solis-system_1.0-solis25_all.deb`
- `solis-archive-keyring_1.0-solis25_all.deb`
- `linux-image-<krel>_<ver>_armhf.deb`
- `linux-image-solis_<ver>_armhf.deb`
- `SHA256SUMS`
- with `--make-repo`: `repo/` (the `apt` repository below)

Add `--make-repo --unsigned` for a local dry-run repository, or `--make-repo --gpg-key FPR` to sign it (the passphrase, if any, from `SOLIS_APT_GPG_PASSPHRASE` or the gpg agent); `--repo-dir DIR` and `--repo-merge DIR` choose where it goes and which repository to extend.

### Install or upgrade on the Solis Lite

```bash
# Direct dpkg install (or apt, once the signed repository is configured):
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

The suite needs `gpg` and `gpgv` (it signs with an ephemeral key in its own temporary `GNUPGHOME` and serves the repository on a loopback HTTP port); `TMPDIR` chooses where it works. Its upgrade check merges the published previous release, `1.0-solis24`, whose five packages are pinned by name and SHA-256 in `published-1.0-solis24.sha256`: `fetch-published.sh` keeps the published repository with its signed metadata in `out/published/`, verifies a kept copy again before every use (and fetches it anew if that fails, so the first run needs network; one run at a time, the new copy taking the old one's place in one exchange once verified), gives a caller that reads several of its files a private verified copy (`--copy DIR`), and with `SOLIS_PUBLISHED_FIXTURE=DIR` uses an offline copy, verified the same way. It also runs the ramdisk verifier under Debian 13's armhf `perl-base` when `out/debian/rootfs` (`debian/build.sh`) and the `qemu-arm` binfmt handler are there.

## Signed apt repository on GitHub Pages

`make-apt-repo.py` (Python 3 stdlib plus `gpg`/`gpgv`) writes a static Debian archive:

```
index.html                                     package list and setup steps
solis-archive-keyring.pgp                      binary OpenPGP public key (apt Signed-By)
pool/main/*.deb                                every package ever published
dists/trixie/Release                           MD5Sum + SHA256 of every index
dists/trixie/InRelease                         clearsigned Release
dists/trixie/Release.gpg                       detached signature of Release
dists/trixie/main/binary-armhf/Packages{,.gz}  armhf and all packages
dists/trixie/main/binary-all/Packages{,.gz}    all packages
```

- **Deterministic:** stanzas are sorted by package, architecture, and Debian version (`dpkg` ordering); `Packages.gz` and the `Release` `Date` come from `SOURCE_DATE_EPOCH`. Only the signatures carry the signing time.
- **Incremental:** `build --merge DIR` keeps every `pool/main/*.deb` of `DIR`, so older kernels stay installable. Pool file names are derived from the package control data; an identical file is stored once, and a file with the same name but different bytes is refused (a changed package needs a new version, for example a new `--rev`). `Date` never moves backwards, because `apt` ignores a `Release` older than the one it already has.
- **Fail-closed signing:** `build` needs either `--gpg-key KEY` or an explicit `--unsigned`. With a key, any `gpg` failure (unknown, ambiguous, expired or non-signing key, missing passphrase) aborts, and so does a self-check with `gpgv` of `InRelease` and `Release.gpg`. `--require-sign` also fails when the key argument is empty. The new tree is written next to the old one and swapped in only after everything passed, so a failure leaves an existing repository untouched.
- **apt policy:** signatures use SHA-512; `verify` and `fetch` accept only SHA-256/384/512 signatures, as `apt` 3.0 (`sqv`) on trixie does.
- `Architectures: all armhf` plus `No-Support-for-Architecture-all: Packages`, as in the Debian archive: `solis-system` (`Architecture: all`) is listed in both indices.

```bash
# standalone use
./kernel7/deb-kernel/make-apt-repo.py build --repo DIR [--merge OLD] --gpg-key FPR --require-sign FILE.deb...
./kernel7/deb-kernel/make-apt-repo.py build --repo DIR --unsigned FILE.deb...
./kernel7/deb-kernel/make-apt-repo.py verify --repo DIR --keyring solis-archive-keyring.pgp
./kernel7/deb-kernel/make-apt-repo.py fetch --url https://rmarchei.github.io/solis-lite-linux/ \
    --keyring solis-archive-keyring.pgp --out OLD
./kernel7/deb-kernel/make-apt-repo.py check-upgrade --repo OLD --keyring solis-archive-keyring.pgp FILE.deb...
```

`verify` checks `InRelease` and `Release.gpg` with `gpgv`, that `InRelease` signs exactly `Release`, every `Release` size/MD5/SHA-256, `Packages.gz` against `Packages`, and every pool file against `Packages` (with no unlisted pool files). `fetch` downloads a published repository through its `InRelease` and `Release.gpg` (both verified against the given keyring, the same text), every index `Release` lists and every pool file, each against the signed hashes, keeps the signed metadata, and runs `verify` on what it wrote, so the copy can be verified again offline. A site without a repository (HTTP 404) is an error unless `--allow-empty` (only for the very first publication: an empty pool); any other error fails. `check-upgrade` verifies the published copy the same way and refuses a missing or empty one (unless `--allow-empty`), two new packages of one name and architecture, and any new package that is not strictly newer than every published version of it.

### Why a Pages artifact (not a `gh-pages` branch)

The workflow deploys with the official `actions/configure-pages`, `actions/upload-pages-artifact`, and `actions/deploy-pages`. Every deployment replaces the whole site, so the publish job first fetches the live site back with `make-apt-repo.py fetch`, verified against the signing key, checks with `check-upgrade` that the new packages upgrade it, and merges them into it (the workflow input `initial_publication` passes `--allow-empty` to both, for the very first deployment only). A `gh-pages` branch would keep every kernel `.deb` in git history forever (and needs `contents: write`); here the site itself is the only copy of the pool, and nothing reaches it without passing the signed index. If the live site cannot be read, the job fails instead of deploying a pool without the older packages. Pages sites are limited to 1 GB, about 100 packages of the size of a kernel (10 MB).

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

```bash
gh workflow run build-deb-kernel.yml --repo rmarchei/solis-lite-linux --ref main \
    -f source=debian-backports -f rev=25 -f publish_pages=true
gh run watch --repo rmarchei/solis-lite-linux
```

`publish_pages` defaults to `false`, and the publish job runs only on `main`. It holds the only `pages: write` / `id-token: write` permissions (the workflow default stays `contents: read`) and runs one at a time. It checks the built packages against `SHA256SUMS`, imports the key into an ephemeral `0700` `GNUPGHOME`, fetches and verifies the published pool, merges the new packages (`SOURCE_DATE_EPOCH` = commit time), signs `InRelease` and `Release.gpg`, exports `solis-archive-keyring.pgp`, verifies both signatures with `gpgv` and every `Release` and `Packages` hash, deletes the key, and deploys.

### Ready-to-flash GitHub Releases (`build-release.sh`)

The same workflow can also build reproducible, GPG-signed initial-install images from the exact `.deb` packages built in `build-deb` and publish them as a GitHub Release (`publish_release=true`, `main` branch only; `publish-release` is the only job with `contents: write` and refuses to overwrite an existing tag or release):

```bash
# Publish both the GitHub Pages apt repo and a signed GitHub Release from one build:
gh workflow run build-deb-kernel.yml --repo rmarchei/solis-lite-linux --ref main \
    -f source=debian-backports -f rev=26 -f publish_pages=true -f publish_release=true

# Or publish only a signed GitHub Release (e.g. for an already-published rev):
gh workflow run build-deb-kernel.yml --repo rmarchei/solis-lite-linux --ref main \
    -f source=debian-backports -f rev=25 -f publish_pages=false -f publish_release=true
```

To build or test release images locally without root or `dpkg-deb`:

```bash
./kernel7/debian/build-release.sh --deb-dir kernel7/out/deb --out kernel7/out/release
./kernel7/debian/test-release.sh kernel7/out/deb
```

`build-release.sh` installs all five built `.deb` packages (`solis-archive-keyring`, `solis-boot-tools`, `solis-system`, `linux-image-<krel>`, `linux-image-solis`) inside the pinned Debian 13 `armhf` rootfs, asserts that the host-packed `solis-boot-<krel>-r<rev>.img`, `/boot/solis-boot-<krel>.img`, and `/var/lib/solis/pending-boot/candidate.img` are byte-for-byte identical, runs `dpkg --audit`, `dpkg --verify`, hygiene checks (zero vendor blobs, zero SSH host keys, empty `/etc/machine-id`, `bt.conf` `0600`), packs a reproducible 1024 MiB native ext4 image (`e2fsprogs 1.47.4`), verifies it with `e2fsck -fn` and sandboxed `rootcheck.py`, compresses to `solis-debian-13-armhf-r<rev>.img.zst` with round-trip SHA-256 verification, archives the 5 `.deb` packages into a deterministic `solis-debs-r<rev>.tar` (so GitHub Releases never rewrites `~` characters in Debian package versions), and writes `SHA256SUMS` (plus `SHA256SUMS.asc` when signed with `--gpg-key` or in `publish-release`). On first boot, `sudo solis-grow-root` expands `/` online to all 5.3 GiB of `userdata`.

### Automated Debian kernel tracking (`renovate.json` + `pins.env`)

`kernel7/deb-kernel/pins.env` pins the current Debian `trixie-backports` kernel source (`BACKPORTS_PKG`, `BACKPORTS_VERSION`), and `renovate.json` tracks it against Debian's official `sources.debian.org` API via a custom JSON datasource (`versioning=deb`, plus `github-actions` versions). When Debian publishes a newer `linux-source-7.3` point release, Renovate opens a PR updating `BACKPORTS_VERSION`; the workflow's read-only `pull_request` trigger (`contents: read`, no signing secrets) automatically runs `build-deb` and `build-images` to verify that all 73 base + 151 Wi-Fi/BT patches, LK checks, and rootfs checks pass cleanly before you review, merge, and run a manual `workflow_dispatch` publish with the next `rev`.

### Use it on the Solis Lite

Option A (recommended, installs the keyring package so future key renewals arrive via `apt`):

```bash
curl -fsSLo /tmp/solis-archive-keyring.deb \
    https://rmarchei.github.io/solis-lite-linux/pool/main/solis-archive-keyring_1.0-solis25_all.deb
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

Once `linux-image-solis` and `solis-system` are installed, `sudo apt full-upgrade` automatically tracks newer versions of `solis-boot-tools`, `solis-system`, and new Debian kernel releases (via `linux-image-solis` pulling the latest `linux-image-<krel>`). Older kernels stay in the pool. As with `dpkg -i`, installing a kernel only stages `/var/lib/solis/pending-boot/candidate.img`; promote it with `solis-flash` or `mtkclient`.
