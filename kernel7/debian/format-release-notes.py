#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Render GitHub Release notes from build-release.sh's RELEASE_META."""
import argparse
import re
import sys

KEY_FPR = "95DC CB3A F5CB 12B9 D0DE 368E DC02 1A8D 5129 999B"
KEY_SHA256 = "20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6"

REQUIRED = (
    "REV",
    "KREL",
    "PKG_VER",
    "DEBIAN_SNAPSHOT",
    "SIZE_MIB",
    "BOOT_IMG",
    "BOOT_BYTES",
    "BOOT_SHA256",
    "BOOT_BUNDLE_ID",
    "ROOTFS_ZST",
    "ROOTFS_ZST_BYTES",
    "ROOTFS_ZST_SHA256",
    "ROOTFS_RAW",
    "ROOTFS_RAW_BYTES",
    "ROOTFS_RAW_SHA256",
    "DEBS_TAR",
    "DEBS_TAR_BYTES",
    "DEBS_TAR_SHA256",
    "KR_DEB",
    "BT_DEB",
    "SYS_DEB",
    "KI_DEB",
    "META_DEB",
)


def human_size(n_str):
    n = int(n_str)
    if n >= 1 << 30:
        return f"{n / (1 << 30):.2f} GiB"
    if n >= 1 << 20:
        return f"{n / (1 << 20):.1f} MiB"
    if n >= 1 << 10:
        return f"{n / (1 << 10):.1f} KiB"
    return f"{n} B"


def load_meta(path):
    kv = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line or "=" not in line:
                continue
            k, v = line.split("=", 1)
            kv[k] = v
    missing = [k for k in REQUIRED if not kv.get(k)]
    if missing:
        sys.exit(f"format-release-notes: missing keys in {path}: {', '.join(missing)}")
    return kv


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--meta", required=True, help="Path to RELEASE_META")
    ap.add_argument("--tag", required=True, help="GitHub Release tag (e.g. r25)")
    ap.add_argument("--apt-url", default="https://rmarchei.github.io/solis-lite-linux/")
    args = ap.parse_args()

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", args.tag) or ".." in args.tag:
        sys.exit(f"format-release-notes: invalid tag: {args.tag!r}")

    m = load_meta(args.meta)
    boot_img = m["BOOT_IMG"]
    rootfs_zst = m["ROOTFS_ZST"]
    rootfs_raw = m["ROOTFS_RAW"]

    notes = f"""## Skyroam Solis Lite (`S018L`) Debian 13 (`trixie`, `armhf`) Release `{args.tag}`

Ready-to-flash boot image and native ext4 rootfs image (plus matching `.deb` packages) for the Skyroam Solis Lite (`MT6739`), built and verified without vendor blobs.

- **Kernel:** `{m['KREL']}` (`{m['PKG_VER']}`, boot bundle `{m['BOOT_BUNDLE_ID'][:16]}...`)
- **Debian base:** Debian 13 (`trixie`, `armhf`, snapshot `{m['DEBIAN_SNAPSHOT']}`)
- **Pre-installed packages:** `{m['KR_DEB']}`, `{m['BT_DEB']}`, `{m['SYS_DEB']}`, `{m['KI_DEB']}`, `{m['META_DEB']}`
- **APT repository:** pre-configured to [`{args.apt_url}`]({args.apt_url})

### Assets

| File | Size | SHA-256 |
| :--- | :--- | :--- |
| `{boot_img}` | {human_size(m['BOOT_BYTES'])} | `{m['BOOT_SHA256']}` |
| `{rootfs_zst}` | {human_size(m['ROOTFS_ZST_BYTES'])} | `{m['ROOTFS_ZST_SHA256']}` |
| `{rootfs_raw}` (after `zstd -d`) | {human_size(m['ROOTFS_RAW_BYTES'])} ({m['SIZE_MIB']} MiB ext4) | `{m['ROOTFS_RAW_SHA256']}` |
| `{m['DEBS_TAR']}` (all 5 `.deb`s + `SHA256SUMS`) | {human_size(m['DEBS_TAR_BYTES'])} | `{m['DEBS_TAR_SHA256']}` |

### 1. Verify Download Signatures

Verify `solis-archive-keyring.pgp` against the pinned fingerprint (`{KEY_FPR}`) and SHA-256 (`{KEY_SHA256}`), then check `SHA256SUMS.asc` and every downloaded file before decompressing or flashing:

```bash
sha256sum solis-archive-keyring.pgp
gpgv --keyring ./solis-archive-keyring.pgp SHA256SUMS.asc SHA256SUMS
sha256sum --ignore-missing -c SHA256SUMS
zstd -d {rootfs_zst}
printf '%s  %s\\n' '{m['ROOTFS_RAW_SHA256']}' '{rootfs_raw}' | sha256sum -c -
```

### 2. Fresh Install (Native ext4 on `userdata`)

Back up your factory partitions and unlock the bootloader (`mtk.py da seccfg unlock`) first; see the repository README and `docs/stock-android-root.md`. Flashing `userdata` replaces Android's `/data`.

With the device in MediaTek Preloader mode (`0e8d:2000`):

```bash
sudo ./venv/bin/python mtkclient/mtk.py w recovery {boot_img}
sudo ./venv/bin/python mtkclient/mtk.py w boot {boot_img}
sudo ./venv/bin/python mtkclient/mtk.py w userdata {rootfs_raw}
sudo ./venv/bin/python mtkclient/mtk.py reset
```

After `mtk.py reset`, unplug USB for ~2 s and hold Power ~3 s to boot (the MT6739 Download Agent does not auto-boot while USB VBUS is attached).

### 3. First Boot

Connect over USB Ethernet (`ssh solis@172.16.42.1`, password `solis`, or root serial console on `/dev/ttyACM0`), expand `/` online to use all 5.3 GiB of `userdata`, and update as needed:

```bash
sudo solis-grow-root
df -h /
sudo apt update && sudo apt full-upgrade
```

Existing Solis Lite Debian installations do not need to re-flash `userdata`; run `sudo apt update && sudo apt full-upgrade` to upgrade in place from the signed APT repository.
"""
    sys.stdout.write(notes)


if __name__ == "__main__":
    main()
