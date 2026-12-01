#!/bin/sh
# shellcheck disable=SC2086
# Rebuild everything deterministically:
#   - rescue kernel (7.3.6-solis) + 3 boot images (stage1, stage2, debian)
#   - Wi-Fi Debian kernel (7.3.6-solis-wifi7) + 4th boot image
#     (boot_mainline7_debian_wifi.img, blob-free)
# (The Debian root filesystem image is built by debian/build.sh.)
#   ./build.sh            incremental
#   ./build.sh defconfig  regenerate solis_defconfig from config/solis.fragment first
set -e
K7=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=SCRIPTDIR/env.sh
. "$K7/env.sh"
cd "$K7"

if [ "${1:-}" = defconfig ] || [ ! -f "$KOUT/.config" ]; then
	tools/make_defconfig.sh
fi
make -C "$KSRC" O="$KOUT" $KARGS -j"$(nproc)" zImage dtbs
REL=$(cat "$KOUT/include/config/kernel.release")
[ "$REL" = "7.3.6-solis" ] || { echo "unexpected rescue kernel release: $REL" >&2; exit 1; }

tools/make_initramfs.sh
tools/make_initramfs.sh debian

T=$(mktemp -d "$K7/out/.build.XXXXXX")
trap 'rm -rf "${T:?}"' EXIT
MK="$K7/deb-kernel/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis"
DT="$KOUT/arch/arm/boot/dts/mediatek"
ODM="$K7/phase1/stock_odmdtbo_0.dtbo"
check_img() {
	img=$1
	kdir=$2
	if [ -f "$ODM" ]; then
		python3 tools/mkbootimg_solis.py check "$img" --dtbo "$ODM" \
			--fdtoverlay "$kdir/scripts/dtc/fdtoverlay" --dtc "$kdir/scripts/dtc/dtc"
	else
		echo "NOTE: $ODM absent: ODM overlay check skipped" >&2
		python3 tools/mkbootimg_solis.py check "$img"
	fi
}

# bundle <kernel build dir> <dtb> <variant> <out.cpio.gz> [<modules dir> <release>]:
# what stage 3 carries next to its base for one kernel (mkbootimg_solis
# pack-bundle, as solis-bootimg packs it on the device)
bundle() {
	"${CROSS_COMPILE}objcopy" -O binary -j .notes "$1/vmlinux" "$T/notes.bin"
	sha256sum "$T/notes.bin" | cut -c1-64 > "$T/notes.sha256"
	perl "$MK" pack-bundle --base out/initramfs_debian.cpio.gz --zimage "$1/arch/arm/boot/zImage" \
		--dtb "$2" --notes-sha256 "$T/notes.sha256" --variant "$3" ${5:+--modules-dir "$5" --krel "$6"} -o "$4"
}
bundle "$KOUT" "$DT/mt6739-skyroam-solis-lite-stage2.dtb" debian "$T/bundle_debian.cpio.gz"
cat out/initramfs_debian.cpio.gz "$T/bundle_debian.cpio.gz" > "$T/ramdisk_debian.cpio.gz"

# image file : device tree variant : initramfs : merged-stage tag
for spec in "boot_mainline7.img::initramfs.cpio.gz:1" \
	"boot_mainline7_stage2.img:-stage2:initramfs.cpio.gz:2" \
	"boot_mainline7_debian.img:-stage2:$T/ramdisk_debian.cpio.gz:"; do
	IFS=: read -r name v rd merged <<EOF2
$spec
EOF2
	out="$K7/$name"
	case "$rd" in /*) ;; *) rd=out/$rd ;; esac
	python3 tools/mkbootimg_solis.py pack --zimage "$KOUT/arch/arm/boot/zImage" \
		--dtb "$DT/mt6739-skyroam-solis-lite$v.dtb" --ramdisk "$rd" -o "$out"
	check_img "$out" "$KOUT"
	[ -n "$merged" ] && [ -f "$ODM" ] || continue
	m="out/merged_stage$merged"
	"$KOUT/scripts/dtc/fdtoverlay" -i "$DT/mt6739-skyroam-solis-lite$v.dtb" -o "$m.dtb" "$ODM"
	"$KOUT/scripts/dtc/dtc" -I dtb -O dts -q -o "$m.dts" "$m.dtb"
done

# --- Stage 3 + Wi-Fi kernel & 4th boot image (7.3.6-solis-wifi7, blob-free)
if [ -f "$KSRC/arch/arm/configs/solis_wifi.config" ]; then
	KW="$K7/out/build-arm-wifi"
	mkdir -p "$KW"
	make -C "$KSRC" O="$KW" $KARGS solis_defconfig solis_wifi.config
	make -C "$KSRC" O="$KW" $KARGS olddefconfig
	make -C "$KSRC" O="$KW" $KARGS -j"$(nproc)" zImage dtbs modules
	WREL=$(cat "$KW/include/config/kernel.release")
	[ "$WREL" = "7.3.6-solis-wifi7" ] || { echo "unexpected wifi kernel release: $WREL" >&2; exit 1; }
	grep -q ' write_window_store$' "$KW/System.map" || { echo "missing patch 0018 write_window_store in wifi kernel" >&2; exit 1; }

	WMOD="$K7/out/modules-wifi-raw"
	rm -rf "$WMOD"
	make -C "$KSRC" O="$KW" $KARGS INSTALL_MOD_PATH="$WMOD" DEPMOD=true modules_install
	bundle "$KW" "$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb" debian_wifi \
		"$T/bundle_wifi.cpio.gz" "$WMOD/lib/modules/$WREL" "$WREL"
	cat "$K7/out/initramfs_debian.cpio.gz" "$T/bundle_wifi.cpio.gz" > "$K7/out/initramfs_debian_wifi.cpio.gz"

	WDT="$KW/arch/arm/boot/dts/mediatek"
	WIMG="$K7/boot_mainline7_debian_wifi.img"
	python3 tools/mkbootimg_solis.py pack --zimage "$KW/arch/arm/boot/zImage" \
		--dtb "$WDT/mt6739-skyroam-solis-lite-wifi.dtb" --ramdisk "out/initramfs_debian_wifi.cpio.gz" -o "$WIMG"
	check_img "$WIMG" "$KW"
	if [ -f "$ODM" ]; then
		"$KW/scripts/dtc/fdtoverlay" -i "$WDT/mt6739-skyroam-solis-lite-wifi.dtb" -o "out/merged_wifi.dtb" "$ODM"
		"$KW/scripts/dtc/dtc" -I dtb -O dts -q -o "out/merged_wifi.dts" "out/merged_wifi.dtb"
	fi
	sha256sum boot_mainline7.img boot_mainline7_stage2.img boot_mainline7_debian.img boot_mainline7_debian_wifi.img > SHA256SUMS
else
	sha256sum boot_mainline7.img boot_mainline7_stage2.img boot_mainline7_debian.img > SHA256SUMS
fi
cat SHA256SUMS
