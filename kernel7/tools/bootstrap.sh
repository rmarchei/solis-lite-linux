#!/bin/sh
# Bootstrap a clean clone of kernel7/ without root privileges:
#   1. Download pinned upstream inputs into kernel7/dl/ and verify SOURCES.sha256
#   2. Unpack GCC 14.2 arm-linux-gnueabi toolchain into kernel7/toolchain/
#   3. Build host bc into kernel7/toolchain/host/bin/bc
#   4. Build kernel7/initramfs/alpine-root/ from pinned Alpine minirootfs + busybox-extras
#   5. Reproduce kernel7/src/linux-7.3.6 from linux-7.3.6.tar.xz + patches/ via apply_patches.sh
set -eu
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"

mkdir -p "$K7/dl" "$K7/toolchain/host/bin"

echo "==> 1. Fetching and verifying pinned inputs (SOURCES.sha256)"
while read -r name url; do
	[ -n "$name" ] || continue
	case "$name" in \#*) continue ;; esac
	dst="$K7/dl/$name"
	if [ ! -s "$dst" ]; then
		echo "    downloading $name ..."
		curl -fL --retry 3 -o "$dst.tmp" "$url"
		mv -f "$dst.tmp" "$dst"
	fi
done < "$K7/SOURCES.urls"
( cd "$K7/dl" && sha256sum -c "$K7/SOURCES.sha256" )

echo "==> 2. Unpacking arm-linux-gnueabi GCC 14.2.0 toolchain"
if [ ! -x "$K7/toolchain/gcc-14.2.0-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-gcc" ]; then
	tar -xJf "$K7/dl/x86_64-gcc-14.2.0-nolibc-arm-linux-gnueabi.tar.xz" -C "$K7/toolchain"
fi

echo "==> 3. Building host bc 7.0.3 (if missing)"
if [ ! -x "$K7/toolchain/host/bin/bc" ]; then
	bctmp=$(mktemp -d "$K7/dl/.bc.XXXXXX")
	trap 'rm -rf "$bctmp"' EXIT
	tar -xJf "$K7/dl/bc-7.0.3.tar.xz" -C "$bctmp"
	(
		cd "$bctmp/bc-7.0.3"
		# GCC 15+ defaults to C23 where true/false are keywords and break bc-7.0.3 UINT64_C(false)
		CC=${HOSTCC:-gcc} CFLAGS="${CFLAGS:-} -std=gnu17" ./configure.sh -G -O3 >/dev/null
		make -j"$(nproc)" >/dev/null
		install -m 755 bin/bc "$K7/toolchain/host/bin/bc"
	)
	rm -rf "$bctmp"
	trap - EXIT
fi

echo "==> 4. Building Alpine initramfs base tree"
"$K7/tools/make_alpine_root.sh"

echo "==> 5. Reproducing patched Linux 7.3.6 source tree"
if [ ! -d "$K7/src/linux-7.3.6" ]; then
	"$K7/tools/apply_patches.sh" "$K7/src/linux-7.3.6"
else
	echo "    $K7/src/linux-7.3.6 already exists; skipping apply_patches.sh"
fi

echo "Bootstrap complete. Next: cd kernel7 && ./build.sh defconfig && ./debian/build.sh"
