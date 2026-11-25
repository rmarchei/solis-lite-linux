#!/bin/sh
# Stage the MT6739 CONSYS / MT6625LN firmware tree for /lib/firmware/mediatek/mt6739/.
# Usage: stage-firmware.sh [--src DIR] [--dest DIR] [--with-unit-mac NVRAM_IMG]
#                          [--allow-hash-mismatch]
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
W7=$(dirname "$HERE")
SRC=$W7/phase1/stock/vendor
DEST=$W7/out/firmware
UNIT_IMG=
ALLOW_MISMATCH=0

# sha256 of the stock build (phase1/stock/MANIFEST.sha256)
SHA_WMT_SOC=f4b112fd042dd1025017e35998e25ec0befeb05cfe424f38bf27e3222299ce0d
SHA_PATCH_0=f5915b6915b977f15a9ebdab6aebc053c3829338c0028a02f0b7ebffceeccbc7
SHA_PATCH_1=6b758cb33f673920dbefda797cb7582565e48f6b9bbfcd3dfd00b3334e8fc708
SHA_RAMCODE=10eefb33e21bcdc8c621a97b51c3980b9c74ddde3c96d6a9a7fea7b0f7727bd3

die() { echo "stage-firmware: error: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case $1 in
        --src) [ $# -ge 2 ] || die "--src needs an argument"; SRC=$2; shift 2 ;;
        --dest) [ $# -ge 2 ] || die "--dest needs an argument"; DEST=$2; shift 2 ;;
        --with-unit-mac) [ $# -ge 2 ] || die "--with-unit-mac needs an nvram image"; UNIT_IMG=$2; shift 2 ;;
        --allow-hash-mismatch) ALLOW_MISMATCH=1; shift ;;
        -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done

command -v sha256sum >/dev/null 2>&1 || die "sha256sum not found"
command -v python3 >/dev/null 2>&1 || die "python3 not found"
SRC=$(cd "$SRC" 2>/dev/null && pwd) || die "source dir not found"

# 1. verify inputs
check() { # file expected-sha
    [ -f "$1" ] || die "missing input: $1"
    got=$(sha256sum "$1" | cut -d' ' -f1)
    if [ "$got" != "$2" ]; then
        if [ "$ALLOW_MISMATCH" -eq 1 ]; then
            echo "warning: hash mismatch for $1 (allowed)" >&2
        else
            die "hash mismatch for $1: this is not the pinned stock build (use --allow-hash-mismatch to override)"
        fi
    fi
}
check "$SRC/firmware/WMT_SOC.cfg" $SHA_WMT_SOC
check "$SRC/firmware/ROMv2_lm_patch_1_0_hdr.bin" $SHA_PATCH_0
check "$SRC/firmware/ROMv2_lm_patch_1_1_hdr.bin" $SHA_PATCH_1
check "$SRC/firmware/WIFI_RAM_CODE_6755" $SHA_RAMCODE
[ -f "$SRC/lib/libcustom_nvram.so" ] || die "missing input: $SRC/lib/libcustom_nvram.so"
if [ -n "$UNIT_IMG" ]; then [ -f "$UNIT_IMG" ] || die "nvram image not found: $UNIT_IMG"; fi

# 2. copy
FW=$DEST/lib/firmware/mediatek/mt6739
mkdir -p "$FW/nvram"
for f in WMT_SOC.cfg ROMv2_lm_patch_1_0_hdr.bin ROMv2_lm_patch_1_1_hdr.bin WIFI_RAM_CODE_6755; do
    rm -f "$FW/$f"
    cp "$SRC/firmware/$f" "$FW/$f"
    chmod 0644 "$FW/$f"
done

# 3. NVRAM record
if [ -n "$UNIT_IMG" ]; then
    python3 -I "$HERE/extract-wifi-nvram.py" --from-nvram-img "$UNIT_IMG" --with-unit-mac \
        --verify-against "$SRC/lib/libcustom_nvram.so" --force -o "$FW/nvram/WIFI" || die "nvram extraction failed"
    UNITMSG="nvram/WIFI contains THIS UNIT's Wi-Fi MAC address. Do not share it."
else
    python3 -I "$HERE/extract-wifi-nvram.py" --from-lib "$SRC/lib/libcustom_nvram.so" \
        --force -o "$FW/nvram/WIFI" || die "nvram extraction failed"
    UNITMSG="nvram/WIFI is the project default record (bytes 4..9, the MAC, are zero)."
fi
python3 -I "$HERE/extract-wifi-nvram.py" --check "$FW/nvram/WIFI" 2>/dev/null || die "nvram/WIFI failed check"

# 4. README.txt
cat > "$DEST/README.txt" <<EOF
MT6739 CONSYS / MT6625LN firmware for mainline Linux (Skyroam Solis Lite)
=========================================================================

Files under lib/firmware/mediatek/mt6739/ (stock path -> name):
  WMT_SOC.cfg                  /vendor/firmware/WMT_SOC.cfg
                               WMT configuration (CRLF text), read by the WMT driver.
  ROMv2_lm_patch_1_0_hdr.bin   /vendor/firmware/ROMv2_lm_patch_1_0_hdr.bin
  ROMv2_lm_patch_1_1_hdr.bin   /vendor/firmware/ROMv2_lm_patch_1_1_hdr.bin
                               CONSYS ROM patches (28-byte header + body); _1_1 is
                               downloaded first (seq 1), then _1_0 (seq 2).
  WIFI_RAM_CODE_6755           /vendor/firmware/WIFI_RAM_CODE_6755
                               Wi-Fi firmware RAM code (MTKW container).
  nvram/WIFI                   libcustom_nvram.so (/vendor/lib), symbol stWifiCfgDefault
                               (stock runtime path: /vendor/nvdata/APCFG/APRDEB/WIFI).
                               1024-byte Wi-Fi NVRAM record; MAC is bytes 4..9.
                               The kernel side accepts 1024 or 1026 bytes (uses first 1024).
  $UNITMSG

LEGAL: these are MediaTek / vendor firmware files taken from the user's own
device (factory dump). They are NOT redistributable as part of this project.
Do not commit them or publish this directory.

INSTALL: copy lib/firmware/mediatek into the target root filesystem's
/lib/firmware, e.g.  cp -a lib/firmware/mediatek /mnt/rootfs/lib/firmware/

Integrity: SHA256SUMS lists every file under lib/firmware
(verify with: sha256sum -c SHA256SUMS, run in this directory).
EOF
chmod 0644 "$DEST/README.txt"

# 5. SHA256SUMS (fixed order)
(
    cd "$DEST"
    sha256sum \
        lib/firmware/mediatek/mt6739/ROMv2_lm_patch_1_0_hdr.bin \
        lib/firmware/mediatek/mt6739/ROMv2_lm_patch_1_1_hdr.bin \
        lib/firmware/mediatek/mt6739/WIFI_RAM_CODE_6755 \
        lib/firmware/mediatek/mt6739/WMT_SOC.cfg \
        lib/firmware/mediatek/mt6739/nvram/WIFI > SHA256SUMS
    chmod 0644 SHA256SUMS
)
echo "staged firmware in $DEST" >&2
