#!/bin/sh
# Assemble out/initramfs.cpio.gz = Alpine armv7 minirootfs + busybox-extras
# + initramfs/overlay, all files owned by root, plus the nodes in nodes.list.
set -e
K7=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=SCRIPTDIR/../env.sh
. "$K7/env.sh"
# Variants:
#   (none)   the rescue initramfs of stages 1 and 2: out/initramfs.cpio.gz,
#            bound to the kernel just built ($KOUT/vmlinux: its notes digest
#            and the variant "rescue" in etc/solis)
#   debian   the stage 3 base: the same plus e2fsck, losetup, solis-guard and
#            the stage 3 scripts that try to boot Debian first, the same for
#            every kernel (out/initramfs_debian.cpio.gz), carrying its own
#            identity in etc/solis/initramfs-id (mkbootimg_solis cpio-id).
#            Kernel, modules and variant come with the bundle packed next to
#            it (mkbootimg_solis pack-bundle).
# A second argument writes the archive there instead.  Everything is staged
# and compiled in a directory of this run's own.
variant=${1:-rescue}
case "$variant" in
rescue) O="$K7/out/initramfs.cpio.gz" ;;
debian) O="$K7/out/initramfs_debian.cpio.gz" ;;
*) echo "usage: $0 [debian] [OUT.cpio.gz]" >&2; exit 2 ;;
esac
if [ -n "${2:-}" ]; then
	case "$2" in
	/*.cpio.gz) ;;
	*) echo "usage: $0 [debian] [OUT.cpio.gz] (an absolute path ending in .cpio.gz)" >&2; exit 2 ;;
	esac
	O=$2
fi
mkdir -p "$K7/out"
P=$(mktemp -d "$K7/out/.initramfs-$variant.XXXXXX")
trap 'rm -rf "${P:?}"' EXIT
S=$P/root
# Normalize git-tracked modes (755/644 for files, 755 for dirs) regardless of checkout umask.
NORM='--chmod=D755,Fa+rX,Fu+w,Fgo-w'
install -d -m 755 "$S" "$P/usr"
rsync -a "$K7/initramfs/alpine-root/" "$S/"
rsync -a "$NORM" "$K7/initramfs/overlay/" "$S/"
helper() { # helper <name>: a zero-libc static ARM32 tool, into usr/local/bin
	"${CROSS_COMPILE}gcc" -O2 -Wall -Wextra -Werror -ffreestanding -nostdlib -static -fno-ident \
		-ffile-prefix-map="$K7=." -Wl,--build-id=none \
		"$K7/tools/$1.c" -o "$P/$1"
	"${CROSS_COMPILE}strip" -s "$P/$1"
	install -m 755 "$P/$1" "$S/usr/local/bin/$1"
}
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
	# FIEMAP extent verifier (rejects any 4 KiB hole or unwritten extent that
	# st_blocks*512 misses due to F2FS indirect nodes)
	helper solis-check-extents
	# a copy for debian/install-on-device.sh, put in place whole
	install -m 755 "$P/solis-check-extents" "$P/check-extents.pub"
	mv -f "$P/check-extents.pub" "$K7/out/solis-check-extents"
	# strict O_DIRECT + BLKFLSBUF + evdev helper (Rev 21 G8/G9)
	helper solis-rawio
	# root inspector (nothing from userdata is executed), boot measurement,
	# exclusive-claim relock and exact mount table helpers of stage 3
	helper solis-guard
else
	# Embed exact ELF .notes SHA-256 of the built kernel so promote-step can
	# bind the image to the actually running kernel (/sys/kernel/notes).
	[ -f "$KOUT/vmlinux" ] || { echo "$KOUT/vmlinux missing: build the rescue kernel first (kernel7/build.sh)" >&2; exit 1; }
	"${CROSS_COMPILE}objcopy" -O binary -j .notes "$KOUT/vmlinux" "$P/notes.bin"
	install -d -m 755 "$S/etc/solis"
	sha256sum "$P/notes.bin" | cut -c1-64 > "$S/etc/solis/kernel-notes.sha256"
	printf 'rescue\n' > "$S/etc/solis/initramfs-variant"
	chmod 644 "$S/etc/solis/kernel-notes.sha256" "$S/etc/solis/initramfs-variant"
fi
# Strip any group/world write bits inherited from non-022 input trees (keep sticky dirs intact).
find "$S" ! -type l ! -perm -1000 -perm /022 -exec chmod go-w {} +
# the Alpine default inittab expects openrc, ours replaced it; drop apk caches
rm -rf "$S/var/cache/apk"/* 2>/dev/null || true
"${HOSTCC:-gcc}" -O2 "$KSRC/usr/gen_init_cpio.c" -o "$P/usr/gen_init_cpio"
cd "$P"
# fixed mtime (-d) and root ownership (-u squash -g squash) so the same inputs always give the same archive
gen() {
	sh "$KSRC/usr/gen_initramfs.sh" -o "$P/out.cpio" -u squash -g squash \
		-d "$KBUILD_BUILD_TIMESTAMP" "$S" "$K7/initramfs/nodes.list"
	gzip -9 -n -f "$P/out.cpio"
}
if [ "$variant" = debian ]; then
	rm -f "$S/etc/solis/initramfs-id"
	gen
	id=$(perl "$K7/deb-kernel/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis" cpio-id "$P/out.cpio.gz")
	install -d -m 755 "$S/etc/solis"
	printf '%s\n' "$id" > "$S/etc/solis/initramfs-id"
	chmod 644 "$S/etc/solis/initramfs-id"
	gen
	[ "$(perl "$K7/deb-kernel/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis" cpio-id "$P/out.cpio.gz")" = "$id" ]
fi
[ -f "$P/out.cpio.gz" ] || gen
chmod 644 "$P/out.cpio.gz"
mv -f "$P/out.cpio.gz" "$O"
ls -la "$O"
