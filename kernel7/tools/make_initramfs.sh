#!/bin/sh
# Assemble out/initramfs.cpio.gz = Alpine armv7 minirootfs + busybox-extras
# + initramfs/overlay, all files owned by root, plus the nodes in nodes.list.
set -e
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"
# Variants:
#   (none)   the rescue initramfs of stages 1 and 2: out/initramfs.cpio.gz
#   debian   the same plus e2fsck, losetup and the stage 3 scripts that try to
#            boot Debian first: out/initramfs_debian.cpio.gz
variant=${1:-rescue}
case "$variant" in
rescue) S="$K7/out/initramfs-staging"; O="$K7/out/initramfs.cpio" ;;
debian) S="$K7/out/initramfs-staging-debian"; O="$K7/out/initramfs_debian.cpio" ;;
*) echo "usage: $0 [debian]" >&2; exit 2 ;;
esac
# Normalize git-tracked modes (755/644 for files, 755 for dirs) regardless of checkout umask.
NORM='--chmod=D755,Fa+rX,Fu+w,Fgo-w'
rm -rf "$S"
install -d -m 755 "$S"
rsync -a "$K7/initramfs/alpine-root/" "$S/"
rsync -a "$NORM" "$K7/initramfs/overlay/" "$S/"
if [ "$variant" = debian ]; then
	# Alpine e2fsprogs + losetup and their libraries, fetched and verified
	# against the signed package index by tools/fetch_apk.sh (the downloads
	# are cached in dl/apk).  Only e2fsck is wanted from e2fsprogs: nothing in
	# this image should be able to make a filesystem.
	X="$K7/out/alpine-debian-extra"
	if [ ! -x "$X/sbin/e2fsck" ] || [ ! -x "$X/sbin/losetup" ]; then
		"$K7/tools/fetch_apk.sh" "$X" e2fsprogs e2fsprogs-libs libcom_err libblkid \
			libeconf libgcc libuuid losetup libsmartcols
	fi
	rsync -a --exclude=/sbin/mke2fs --exclude='/sbin/mkfs.ext*' --exclude=/etc/mke2fs.conf \
		--exclude=/etc/e2scrub.conf --exclude=/usr/bin/econftool \
		"$X/" "$S/"
	rsync -a "$NORM" "$K7/initramfs/overlay-debian/" "$S/"
	install -d -m 755 "$S/usr/local/bin" "$S/mnt/userdata" "$S/mnt/newroot"
	# Zero-libc static ARM32 FIEMAP extent verifier (rejects any 4 KiB hole or
	# unwritten extent that st_blocks*512 misses due to F2FS indirect nodes).
	"${CROSS_COMPILE}gcc" -O2 -Wall -Wextra -Werror -ffreestanding -nostdlib -static -fno-ident \
		-ffile-prefix-map="$K7=." -Wl,--build-id=none \
		"$K7/tools/solis-check-extents.c" -o "$K7/out/solis-check-extents"
	"${CROSS_COMPILE}strip" -s "$K7/out/solis-check-extents"
	install -m 755 "$K7/out/solis-check-extents" "$S/usr/local/bin/solis-check-extents"
	# Zero-libc static ARM32 strict O_DIRECT + BLKFLSBUF + evdev helper (Rev 21 G8/G9).
	"${CROSS_COMPILE}gcc" -O2 -Wall -Wextra -Werror -ffreestanding -nostdlib -static -fno-ident \
		-ffile-prefix-map="$K7=." -Wl,--build-id=none \
		"$K7/tools/solis-rawio.c" -o "$K7/out/solis-rawio"
	"${CROSS_COMPILE}strip" -s "$K7/out/solis-rawio"
	install -m 755 "$K7/out/solis-rawio" "$S/usr/local/bin/solis-rawio"
fi
# Embed exact ELF .notes SHA-256 of the built kernel so promote-step can bind
# the candidate boot image to the actually running kernel (/sys/kernel/notes).
if [ -f "$KOUT/vmlinux" ]; then
	"${CROSS_COMPILE}objcopy" -O binary -j .notes "$KOUT/vmlinux" "$KOUT/.notes.bin"
	install -d -m 755 "$S/etc/solis"
	sha256sum "$KOUT/.notes.bin" | cut -c1-64 > "$S/etc/solis/kernel-notes.sha256"
	printf '%s\n' "$variant" > "$S/etc/solis/initramfs-variant"
	chmod 644 "$S/etc/solis/kernel-notes.sha256" "$S/etc/solis/initramfs-variant"
fi
# Strip any group/world write bits inherited from non-022 input trees (keep sticky dirs intact).
find "$S" ! -type l ! -perm -1000 -perm /022 -exec chmod go-w {} +
# the Alpine default inittab expects openrc, ours replaced it; drop apk caches
rm -rf "$S/var/cache/apk"/* 2>/dev/null || true
if [ ! -x "$KOUT/usr/gen_init_cpio" ]; then
	mkdir -p "$KOUT/usr"
	if [ -f "$KOUT/.config" ]; then
		make -s -C "$KSRC" O="$KOUT" $KARGS usr/gen_init_cpio
	else
		"${HOSTCC:-gcc}" -O2 "$KSRC/usr/gen_init_cpio.c" -o "$KOUT/usr/gen_init_cpio"
	fi
fi
cd "$KOUT"
# fixed mtime (-d) and root ownership (-u squash -g squash) so the same inputs always give the same archive
sh "$KSRC/usr/gen_initramfs.sh" -o "$O" -u squash -g squash \
	-d "$KBUILD_BUILD_TIMESTAMP" "$S" "$K7/initramfs/nodes.list"
gzip -9 -n -f "$O"
ls -la "$O.gz"
