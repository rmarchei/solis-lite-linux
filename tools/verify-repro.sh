#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Verify cross-umask, cross-TZ, cross-locale byte reproducibility of all
# published kernel7 boot images and Debian 13.8 armhf rootfs image.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
K7="$ROOT/kernel7"

tmp=$(mktemp -d /tmp/solis-repro-verify.XXXXXX)
cleanup() {
	if [ -d "$tmp/debian-077" ]; then
		"$K7/debian/ns.sh" run rm -rf --one-file-system "$tmp/debian-077" 2>/dev/null || true
	fi
	rm -rf "$tmp"
}
trap cleanup EXIT

echo "==> 1. Verifying patch manifests"
( cd "$K7/patches" && sha256sum -c --quiet SHA256SUMS )
( cd "$ROOT/wifi7/patches" && sha256sum -c --quiet SHA256SUMS )

echo "==> 2. Building kernel7 under umask 022 (UTC, C)"
( umask 022; LC_ALL=C TZ=UTC sh "$K7/build.sh" >/dev/null )
cp "$K7/SHA256SUMS" "$tmp/sums-022.txt"

echo "==> 3. Rebuilding kernel7 under umask 000 (Asia/Tokyo, de_DE.UTF-8)"
( umask 000; LANG=de_DE.UTF-8 TZ=Asia/Tokyo sh "$K7/build.sh" >/dev/null )
diff -u "$tmp/sums-022.txt" "$K7/SHA256SUMS"

echo "==> 4. Rebuilding kernel7 under umask 077 (America/New_York)"
( umask 077; TZ=America/New_York sh "$K7/build.sh" >/dev/null )
diff -u "$tmp/sums-022.txt" "$K7/SHA256SUMS"

echo "==> 5. Checking boot images for host path leaks"
for img in "$K7"/boot_mainline7*.img; do
	! grep -a -q '/home/' "$img" || { echo "HOST PATH LEAK in $img" >&2; exit 1; }
done

if [ -s "$K7/out/debian/stage-base.tar" ]; then
	echo "==> 6. Verifying Debian image cross-umask reproducibility (022 vs 077)"
	d_out="$tmp/debian-077"
	( umask 077; LANG=de_DE.UTF-8 TZ=Asia/Tokyo SOLIS_DEBIAN_OUT="$d_out" sh "$K7/debian/build.sh" all >/dev/null )
	cmp -s "$K7/out/debian/debian.img" "$d_out/debian.img"
	cmp -s "$K7/out/debian/debian.img.gz" "$d_out/debian.img.gz"
	"$K7/debian/ns.sh" run rm -rf --one-file-system "$d_out"
fi

echo "REPRODUCIBILITY CHECK PASSED:"
cat "$K7/SHA256SUMS"
[ ! -f "$K7/out/debian/debian.img.sha256" ] || cat "$K7/out/debian/debian.img.sha256"
