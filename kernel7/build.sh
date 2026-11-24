#!/bin/sh
# Rebuild everything: kernel (zImage + DTBs), initramfs, boot images.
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
DT="$KOUT/arch/arm/boot/dts/mediatek"
for v in "" "-stage2"; do
	out="$K7/boot_mainline7$(echo "$v" | tr - _).img"
	python3 tools/mkbootimg_solis.py pack --zimage "$KOUT/arch/arm/boot/zImage" \
		--dtb "$DT/mt6739-skyroam-solis-lite$v.dtb" --ramdisk out/initramfs.cpio.gz -o "$out"
	python3 tools/mkbootimg_solis.py check "$out" --dtbo phase1/stock_odmdtbo_0.dtbo \
		--fdtoverlay "$KOUT/scripts/dtc/fdtoverlay" --dtc "$KOUT/scripts/dtc/dtc"
	# Keep a readable copy of what LK should end up with (packaged DTB + stock
	# ODM overlay), regenerated on every build so it can never be stale.
	m="out/merged_stage$([ -z "$v" ] && echo 1 || echo 2)"
	"$KOUT/scripts/dtc/fdtoverlay" -i "$DT/mt6739-skyroam-solis-lite$v.dtb" -o "$m.dtb" \
		phase1/stock_odmdtbo_0.dtbo
	"$KOUT/scripts/dtc/dtc" -I dtb -O dts -q -o "$m.dts" "$m.dtb"
done
sha256sum boot_mainline7.img boot_mainline7_stage2.img > SHA256SUMS
