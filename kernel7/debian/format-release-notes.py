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
    ap.add_argument("--tag", required=True, help="GitHub Release tag (e.g. r26)")
    ap.add_argument("--apt-url", default="https://rmarchei.github.io/solis-lite-linux/")
    args = ap.parse_args()

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", args.tag) or ".." in args.tag:
        sys.exit(f"format-release-notes: invalid tag: {args.tag!r}")

    m = load_meta(args.meta)
    boot_img = m["BOOT_IMG"]
    rootfs_zst = m["ROOTFS_ZST"]
    rootfs_raw = m["ROOTFS_RAW"]
    raw_hex_len = hex(int(m["ROOTFS_RAW_BYTES"]))
    boot_img_re = re.escape(boot_img)
    rootfs_zst_re = re.escape(rootfs_zst)

    notes = f"""## Skyroam Solis Lite (`S018L`) Debian 13 (`trixie`, `armhf`) Release `{args.tag}`

Ready-to-flash boot image and native ext4 rootfs image (plus matching `.deb` packages) for the Skyroam Solis Lite (`MT6739`), built and verified without vendor blobs.

- **Kernel:** `{m['KREL']}` (`{m['PKG_VER']}`, boot bundle `{m['BOOT_BUNDLE_ID'][:16]}...`)
- **Debian base:** Debian 13 (`trixie`, `armhf`, snapshot `{m['DEBIAN_SNAPSHOT']}`)
- **Pre-installed packages:** `{m['KR_DEB']}`, `{m['SYS_DEB']}`, `{m['KI_DEB']}`, `{m['META_DEB']}`
- **APT repository:** pre-configured to [`{args.apt_url}`]({args.apt_url})

### Assets

| File | Size | SHA-256 |
| :--- | :--- | :--- |
| `{boot_img}` | {human_size(m['BOOT_BYTES'])} | `{m['BOOT_SHA256']}` |
| `{rootfs_zst}` | {human_size(m['ROOTFS_ZST_BYTES'])} | `{m['ROOTFS_ZST_SHA256']}` |
| `{rootfs_raw}` (after `zstd -d`) | {human_size(m['ROOTFS_RAW_BYTES'])} ({m['SIZE_MIB']} MiB ext4) | `{m['ROOTFS_RAW_SHA256']}` |
| `{m['DEBS_TAR']}` (all 4 `.deb`s + `SHA256SUMS`) | {human_size(m['DEBS_TAR_BYTES'])} | `{m['DEBS_TAR_SHA256']}` |

### 1. Recommended Install (Linux and macOS)

The repository installer verifies the pinned OpenPGP keyring, checks signatures and SHA-256 hashes, verifies the connected device's exact S018L GPT geometry before writing anything, and performs mandatory readback verification on every written partition:

```bash
git clone https://github.com/rmarchei/solis-lite-linux.git
cd solis-lite-linux
./backup.sh                         # one-time: sets up mtkclient + full stock backup + unlock
./install.sh --tag {args.tag}       # guided install (full, boot-only, or download-only)
```

### 2. First Boot and Updates

After `mtk.py reset`, unplug USB for ~2 s, hold Power ~2-3 s until the white LED ring lights up, wait ~15 s, and plug USB back in. The root filesystem automatically expands to all 5.3 GiB on first boot.

- **Linux:** `ssh -o PubkeyAuthentication=no solis@172.16.42.1` (password `solis`) or USB serial `screen /dev/ttyACM0 115200`
- **macOS:** USB serial `screen /dev/cu.usbmodem* 115200` (press Enter once)
- **Guided setup (inside Solis Lite):** `solis setup` (change password, connect Wi-Fi, paste an SSH key or import from GitHub, enable key-only Wi-Fi SSH, choose charging profile & LEDs)
- **Power button:** short press = battery gauge on the 8 white LEDs; hold 3 s = clean shutdown (release when red LED blinks); hold ~10 s = hardware reset.

Existing direct-mode installations subscribed to the signed Solis APT repository do not need to re-flash `userdata`: run `sudo apt update && sudo apt full-upgrade` (or `solis upgrade`) and `sudo reboot`. On `r30+` direct-mode systems, the stage-3 initramfs verifies the new kernel image in RAM, writes it directly to `boot` with read-back verification, and reboots into the new kernel (~15 s; use `solis boot status` or `solis boot auto off` to inspect or change this). Devices upgrading from `r28` or `r29` automatically complete one transitional boot through `recovery` on their first update to `r30+`; devices still on `r26`/`r27` or legacy loop-root installs should flash `./install.sh --tag {args.tag} --mode boot-only` once (or migrate to direct mode). To roll back a kernel over USB without losing `userdata`, run `./install.sh --tag <previous-tag> --mode boot-only`.

<details>
<summary>Manual offline verification and flashing fallback</summary>

1. Verify the pinned keyring (OpenPGP fingerprint `{KEY_FPR}`, file SHA-256 `{KEY_SHA256}`) and signed manifest first (works on Linux and macOS; stops on any error):

```bash
set -euo pipefail
SHA256=(sha256sum); command -v sha256sum >/dev/null 2>&1 || SHA256=(shasum -a 256)
printf '%s  solis-archive-keyring.pgp\\n' '{KEY_SHA256}' | "${{SHA256[@]}}" -c -
gpgv --keyring ./solis-archive-keyring.pgp SHA256SUMS.asc SHA256SUMS
grep -E '  ({boot_img_re}|{rootfs_zst_re}|solis-archive-keyring\\.pgp)$' SHA256SUMS > SHA256SUMS.flash
test "$(wc -l < SHA256SUMS.flash | tr -d ' ')" = 3
"${{SHA256[@]}}" -c SHA256SUMS.flash
zstd -d -f {rootfs_zst}
printf '%s  %s\\n' '{m['ROOTFS_RAW_SHA256']}' '{rootfs_raw}' | "${{SHA256[@]}}" -c -
```

2. Flash the verified directory using `./install.sh --local-dir .` (recommended: enforces exact ordered 34-partition MT6739 S018L identity, single-device USB binding, sequential writes, and mandatory readback before reset):

```bash
./install.sh --local-dir . --mode full
```

Or run the raw `mtkclient` sequence (one statement per line under `set -euo pipefail` so any GPT mismatch or write/readback failure stops before the next write or reset):

```bash
set -euo pipefail
MTK=(sudo ./venv/bin/python mtkclient/mtk.py)   # drop sudo on macOS
gpt=$("${{MTK[@]}}" printgpt)
printf '%s\\n' "$gpt" | grep -q 'recovery:.*Offset 0x0000000000108000, Length 0x0000000001800000'
printf '%s\\n' "$gpt" | grep -q 'boot:.*Offset 0x0000000010e20000, Length 0x0000000001800000'
printf '%s\\n' "$gpt" | grep -q 'userdata:.*Offset 0x0000000078800000, Length 0x00000001587fbe00'
test "$(printf '%s\\n' "$gpt" | grep -c 'Offset 0x')" = 34
"${{MTK[@]}}" w recovery {boot_img}
"${{MTK[@]}}" r recovery rb_rec.img
cmp -n {m['BOOT_BYTES']} {boot_img} rb_rec.img
rm -f rb_rec.img
"${{MTK[@]}}" w boot {boot_img}
"${{MTK[@]}}" r boot rb_boot.img
cmp -n {m['BOOT_BYTES']} {boot_img} rb_boot.img
rm -f rb_boot.img
"${{MTK[@]}}" w userdata {rootfs_raw}
"${{MTK[@]}}" r userdata rb_ud.img --length {raw_hex_len}
cmp {rootfs_raw} rb_ud.img
rm -f rb_ud.img
"${{MTK[@]}}" reset
```

</details>
"""
    sys.stdout.write(notes)


if __name__ == "__main__":
    main()
