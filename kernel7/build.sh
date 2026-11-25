#!/bin/sh
# Rebuild everything: kernel (zImage + DTBs), both initramfs variants, the three
# boot images.  (The Debian root filesystem image is built by debian/build.sh.)
#   ./build.sh            incremental
#   ./build.sh defconfig  regenerate solis_defconfig from config/solis.fragment first
set -e
. "$(dirname "$0")/env.sh"
cd "$K7"
if [ "$1" = defconfig ] || [ ! -f "$KOUT/.config" ]; then
	tools/make_defconfig.sh
fi
make -C "$KSRC" O="$KOUT" -j"$(nproc)" zImage dtbs
tools/make_initramfs.sh
tools/make_initramfs.sh debian
DT="$KOUT/arch/arm/boot/dts/mediatek"
# image file : device tree variant : initramfs
#   stage 1  no eMMC at all, rescue system
#   stage 2  eMMC (read-only), pinctrl, PMIC, RTC; rescue system
#   stage 3  the stage 2 hardware; tries to boot Debian from userdata first and
#            falls back to the rescue system (initramfs/overlay-debian)
for spec in "boot_mainline7.img::initramfs.cpio.gz:1" \
	"boot_mainline7_stage2.img:-stage2:initramfs.cpio.gz:2" \
	"boot_mainline7_debian.img:-stage2:initramfs_debian.cpio.gz:"; do
	IFS=: read -r name v rd merged <<EOF2
$spec
EOF2
	out="$K7/$name"
	python3 tools/mkbootimg_solis.py pack --zimage "$KOUT/arch/arm/boot/zImage" \
		--dtb "$DT/mt6739-skyroam-solis-lite$v.dtb" --ramdisk "out/$rd" -o "$out"
	python3 tools/mkbootimg_solis.py check "$out" --dtbo phase1/stock_odmdtbo_0.dtbo \
		--fdtoverlay "$KOUT/scripts/dtc/fdtoverlay" --dtc "$KOUT/scripts/dtc/dtc"
	[ -n "$merged" ] || continue
	# Keep a readable copy of what LK should end up with (packaged DTB + stock
	# ODM overlay), regenerated on every build so it can never be stale.
	m="out/merged_stage$merged"
	"$KOUT/scripts/dtc/fdtoverlay" -i "$DT/mt6739-skyroam-solis-lite$v.dtb" -o "$m.dtb" \
		phase1/stock_odmdtbo_0.dtbo
	"$KOUT/scripts/dtc/dtc" -I dtb -O dts -q -o "$m.dts" "$m.dtb"
done
sha256sum boot_mainline7.img boot_mainline7_stage2.img boot_mainline7_debian.img > SHA256SUMS
