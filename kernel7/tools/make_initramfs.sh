#!/bin/sh
# Assemble out/initramfs.cpio.gz = Alpine armv7 minirootfs + busybox-extras
# + initramfs/overlay, all files owned by root, plus the nodes in nodes.list.
set -e
. "$(dirname "$0")/../env.sh"
S="$K7/out/initramfs-staging"
rm -rf "$S"
mkdir -p "$S"
rsync -a "$K7/initramfs/alpine-root/" "$S/"
rsync -a "$K7/initramfs/overlay/" "$S/"
# the Alpine default inittab expects openrc, ours replaced it; drop apk caches
rm -rf "$S/var/cache/apk"/* 2>/dev/null || true
[ -x "$KOUT/usr/gen_init_cpio" ] || make -s -C "$KSRC" O="$KOUT" usr/gen_init_cpio
cd "$KOUT"
# fixed mtime (-d) so that the same inputs always give the same archive
sh "$KSRC/usr/gen_initramfs.sh" -o "$K7/out/initramfs.cpio" -u "$(id -u)" -g "$(id -g)" \
	-d "$KBUILD_BUILD_TIMESTAMP" "$S" "$K7/initramfs/nodes.list"
gzip -9 -n -f "$K7/out/initramfs.cpio"
ls -la "$K7/out/initramfs.cpio.gz"
