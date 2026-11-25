#!/bin/sh
# Assemble a read-only eMMC Wi-Fi bring-up boot image in wifi7/out/:
#   wifi7/out/boot_mainline7_wifi.img
# Combines:
#   - wifi7/out/boot/zImage + wifi7/out/boot/mt6739-skyroam-solis-lite-wifi.dtb
#   - Stage 2 read-only rescue initramfs (all eMMC devices stay ro=1)
#   - wifi7/out/modules/lib/modules/7.3.6-solis-wifi7/
#   - wifi7/out/firmware/lib/firmware/ (private; output stays in gitignored out/)
#   - signed regulatory.db + regulatory.db.p7s
#   - optional Alpine signed iw + wpa_supplicant userspace (if cached/fetched)
# Never commits or touches git-tracked files.
set -eu
umask 0022
W7=$(cd "$(dirname "$0")/.." && pwd)
K7=$(cd "$W7/../kernel7" && pwd)
. "$W7/env.sh"

S="$W7/out/initramfs-wifi-staging"
O="$W7/out/initramfs_wifi.cpio"
IMG="$W7/out/boot_mainline7_wifi.img"
EXTRA="$W7/out/alpine-wifi-extra"

[ -f "$W7/out/boot/zImage" ] || { echo "missing wifi7/out/boot/zImage" >&2; exit 1; }
[ -f "$W7/out/boot/mt6739-skyroam-solis-lite-wifi.dtb" ] || { echo "missing wifi.dtb" >&2; exit 1; }
[ -d "$W7/out/modules/lib/modules/7.3.6-solis-wifi7" ] || { echo "missing wifi7 modules" >&2; exit 1; }
[ -f "$W7/out/firmware/lib/firmware/mediatek/mt6739/WMT_SOC.cfg" ] || { echo "missing staged firmware" >&2; exit 1; }

rm -rf "$S"
mkdir -p "$S"
rsync -a "$K7/initramfs/alpine-root/" "$S/"
rsync -a "$K7/initramfs/overlay/" "$S/"

# Include Alpine signed Wi-Fi tools (iw, wpa_supplicant, wireless-regdb) if staged
if [ -x "$EXTRA/usr/sbin/iw" ] || [ -x "$EXTRA/sbin/iw" ]; then
	rsync -a "$EXTRA/" "$S/"
fi

# Kernel modules for 7.3.6-solis-wifi7
mkdir -p "$S/lib/modules" "$S/lib/firmware"
rsync -a "$W7/out/modules/lib/modules/7.3.6-solis-wifi7" "$S/lib/modules/"

# Private device firmware (stays inside gitignored wifi7/out/)
rsync -a "$W7/out/firmware/lib/firmware/" "$S/lib/firmware/"

# Ensure signed upstream regulatory.db is present (required by CONFIG_CFG80211_REQUIRE_SIGNED_REGDB=y)
if [ ! -f "$S/lib/firmware/regulatory.db" ] || [ ! -f "$S/lib/firmware/regulatory.db.p7s" ]; then
	cp -L "$K7/out/debian/rootfs/lib/firmware/regulatory.db-upstream" "$S/lib/firmware/regulatory.db"
	cp -L "$K7/out/debian/rootfs/lib/firmware/regulatory.db.p7s-upstream" "$S/lib/firmware/regulatory.db.p7s"
fi

rm -rf "$S/var/cache/apk"/* 2>/dev/null || true

W7OUT="$W7/out/build-arm"
W7SRC="$W7/src/linux-7.3.6"
[ -x "$W7OUT/usr/gen_init_cpio" ] || make -s -C "$W7SRC" O="$W7OUT" usr/gen_init_cpio

(
	cd "$W7OUT"
	sh "$W7SRC/usr/gen_initramfs.sh" -o "$O" -u "$(id -u)" -g "$(id -g)" \
		-d "$KBUILD_BUILD_TIMESTAMP" "$S" "$K7/initramfs/nodes.list"
)
gzip -9 -n -f "$O"
ls -la "$O.gz"

python3 "$K7/tools/mkbootimg_solis.py" pack \
	--zimage "$W7/out/boot/zImage" \
	--dtb "$W7/out/boot/mt6739-skyroam-solis-lite-wifi.dtb" \
	--ramdisk "$O.gz" \
	-o "$IMG"

python3 "$K7/tools/mkbootimg_solis.py" check "$IMG" \
	--dtbo "$K7/phase1/stock_odmdtbo_0.dtbo" \
	--fdtoverlay "$W7/out/build-arm/scripts/dtc/fdtoverlay" \
	--dtc "$W7/out/build-arm/scripts/dtc/dtc"

( cd "$W7/out" && sha256sum "$(basename "$IMG")" ) | tee "$W7/out/boot_mainline7_wifi.sha256"
