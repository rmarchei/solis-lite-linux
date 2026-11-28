#!/bin/sh
# Rebuild everything deterministically:
#   - rescue kernel (7.3.6-solis) + 3 boot images (stage1, stage2, debian)
#   - Wi-Fi Debian kernel (7.3.6-solis-wifi7) + modules cpio + 4th boot image
#     (boot_mainline7_debian_wifi.img, blob-free)
# (The Debian root filesystem image is built by debian/build.sh.)
#   ./build.sh            incremental
#   ./build.sh defconfig  regenerate solis_defconfig from config/solis.fragment first
set -e
K7=$(cd "$(dirname "$0")" && pwd)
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

# image file : device tree variant : initramfs : merged-stage tag
for spec in "boot_mainline7.img::initramfs.cpio.gz:1" \
	"boot_mainline7_stage2.img:-stage2:initramfs.cpio.gz:2" \
	"boot_mainline7_debian.img:-stage2:initramfs_debian.cpio.gz:"; do
	IFS=: read -r name v rd merged <<EOF2
$spec
EOF2
	out="$K7/$name"
	python3 tools/mkbootimg_solis.py pack --zimage "$KOUT/arch/arm/boot/zImage" \
		--dtb "$DT/mt6739-skyroam-solis-lite$v.dtb" --ramdisk "out/$rd" -o "$out"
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
	WMOD_S="$K7/out/modules-wifi-staging"
	rm -rf "$WMOD" "$WMOD_S"
	make -C "$KSRC" O="$KW" $KARGS INSTALL_MOD_PATH="$WMOD" DEPMOD=true modules_install
	mkdir -p "$WMOD_S/lib/modules/$WREL"
	(
		cd "$WMOD/lib/modules/$WREL"
		find kernel -type f -name '*.ko' | LC_ALL=C sort | while read -r f; do
			install -D -m 644 "$f" "$WMOD_S/lib/modules/$WREL/$f"
		done
		for f in modules.order modules.builtin modules.builtin.modinfo; do
			[ -f "$f" ] && install -m 644 "$f" "$WMOD_S/lib/modules/$WREL/$f"
		done
	)
	"${CROSS_COMPILE}objcopy" -O binary -j .notes "$KW/vmlinux" "$KW/.notes.bin"
	install -d -m 755 "$WMOD_S/etc/solis"
	sha256sum "$KW/.notes.bin" | cut -c1-64 > "$WMOD_S/etc/solis/kernel-notes.sha256"
	printf 'debian_wifi\n' > "$WMOD_S/etc/solis/initramfs-variant"
	chmod 644 "$WMOD_S/etc/solis/kernel-notes.sha256" "$WMOD_S/etc/solis/initramfs-variant"
	[ -x "$KW/usr/gen_init_cpio" ] || make -s -C "$KSRC" O="$KW" $KARGS usr/gen_init_cpio
	(
		cd "$KW"
		sh "$KSRC/usr/gen_initramfs.sh" -o "$K7/out/modules_wifi.cpio" -u squash -g squash \
			-d "$KBUILD_BUILD_TIMESTAMP" "$WMOD_S"
	)
	gzip -9 -n -f "$K7/out/modules_wifi.cpio"
	cat "$K7/out/initramfs_debian.cpio.gz" "$K7/out/modules_wifi.cpio.gz" > "$K7/out/initramfs_debian_wifi.cpio.gz"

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
