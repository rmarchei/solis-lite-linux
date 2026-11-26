#!/bin/sh
# mkdisk.sh <variant>...
# Build a stand-in for the device's eMMC for the emulator tests:
# out/debian/qemu/emmc-<variant>.img, an (8 GiB, sparse) card image with the
# device's GPT - all 34 partitions with their real names, sizes and positions
# (logs_trial4: p33 "userdata" is sectors 3948544 + 11288543) - and an f2fs on
# userdata like the device's: no optional feature at all and no volume name
# (trial 5a read the real superblock: feature word 0).  It is not the same
# f2fs: this one is made by today's mkfs.f2fs, the device's by a 4.4 kernel's.
#
#   normal    userdata holds debian.img (out/debian/debian.img) and a few
#             stand-in "Android" files
#   disabled  normal + the .disable-debian flag file
#   missing   userdata without debian.img
#   corrupt   debian.img is only the first 300 MiB of the real image
#   badname   normal, but the partition is called "userdata2"
#   needsfsck normal, but the image's ext4 is marked "not clean", so that
#             e2fsck -p checks all of it instead of just looking at the flag
#   nof2fs    userdata is all zeros
#   wifioff   normal + the .disable-debian-wifi flag file (W7c)
#   wifisrc   normal + synthetic ext4 vendor (p30) and BinRegion nvram (p20) (W11/W12)
#
# The card is 8 GiB instead of 7.28 GiB because qemu's SD card model insists on
# a power of two; the partitions are where they are on the device.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=$(cd "$here/../../out/debian" && pwd)
W="$out/qemu"
h="$here/h"
mkdir -p "$W"

CARD_SECTORS=16777216
UD_START=3948544
UD_SIZE=11288543

# name:sectors of partitions 1..32, in order, starting at sector 64
PARTS="boot_para:2048 recovery:49152 para:1024 expdb:40960 frp:2048 nvcfg:16384
nvdata:65536 metadata:65536 protect1:16384 protect2:19392 seccfg:16384 sec1:4096
proinfo:6144 md1img:131072 md1dsp:32768 spmfw:2048 mcupmfw:2048 gz1:32768 gz2:32768
nvram:10240 lk:2048 lk2:2048 loader_ext1:128 loader_ext2:128 boot:49152 logo:16384
odmdtbo:32768 tee1:10240 tee2:26368 vendor:933888 system:2097152 cache:229376"

gpt() { # gpt <image> <name of partition 33>
	args="-a 1"
	n=1
	pos=64
	for p in $PARTS; do
		sz=${p#*:}
		args="$args -n $n:$pos:$((pos + sz - 1)) -c $n:${p%%:*}"
		pos=$((pos + sz))
		n=$((n + 1))
	done
	[ "$pos" = "$UD_START" ] || { echo "layout error: userdata would start at $pos" >&2; exit 1; }
	args="$args -n 33:$UD_START:$((UD_START + UD_SIZE - 1)) -c 33:$2"
	args="$args -n 34:$((UD_START + UD_SIZE)):$((UD_START + UD_SIZE + 32768 - 1)) -c 34:flashinfo"
	"$h" sgdisk $args "$1" > /dev/null
}

# every partition but userdata gets recognisable, non-zero content, so that a
# write to any of them shows up in a checksum
fill() { # fill <image>
	n=1
	pos=64
	for p in $PARTS; do
		printf 'solis-test partition %s %s\n' "$n" "${p%%:*}" |
			dd of="$1" bs=512 seek="$pos" conv=notrunc status=none
		pos=$((pos + ${p#*:}))
		n=$((n + 1))
	done
	printf 'solis-test partition 34 flashinfo\n' |
		dd of="$1" bs=512 seek=$((UD_START + UD_SIZE)) conv=notrunc status=none
}

deb_id() {
	if [ -s "$out/debian.img.sha256" ]; then
		awk '{print $1}' "$out/debian.img.sha256"
	else
		stat -c '%Y:%s' "$out/debian.img"
	fi
}

p33_fresh() { # p33_fresh <variant>
	[ -s "$W/p33-$1.img" ] || return 1
	case "$1" in
	normal | disabled | wifioff | needsfsck | corrupt)
		[ -s "$W/p33-$1.deb" ] && [ "$(cat "$W/p33-$1.deb")" = "$(deb_id)" ] && return 0
		return 1
		;;
	esac
	return 0
}

userdata() { # userdata <variant>: make $W/p33-<variant>.img
	f="$W/p33-$1.img"
	rm -f "$f" "$W/p33-$1.deb"
	if [ "$1" = disabled ] || [ "$1" = wifioff ]; then
		# the normal filesystem plus a flag file (loading 3 GiB again takes minutes)
		p33_fresh normal || userdata normal
		f="$W/p33-$1.img"
		cp --reflink=auto "$W/p33-normal.img" "$f"
		rm -rf "$W/src-flag"
		mkdir -p "$W/src-flag"
		if [ "$1" = disabled ]; then
			: > "$W/src-flag/.disable-debian"
		else
			: > "$W/src-flag/.disable-debian-wifi"
		fi
		"$h" sload.f2fs -f "$W/src-flag" "$f" > "$W/sload-$1.log" 2>&1 || { tail -5 "$W/sload-$1.log"; exit 1; }
		rm -rf "$W/src-flag"
		deb_id > "$W/p33-$1.deb"
		return 0
	fi
	truncate -s $((UD_SIZE * 512)) "$f"
	[ "$1" = nof2fs ] && return 0
	src="$W/src-$1"
	rm -rf "$src"
	mkdir -p "$src/data/com.example.app" "$src/misc" "$src/local/tmp"
	echo "stand-in for Android's own files" > "$src/data/com.example.app/prefs.xml"
	head -c 1048576 /dev/urandom > "$src/misc/blob.bin"
	case "$1" in
	normal) ln "$out/debian.img" "$src/debian.img" 2>/dev/null || cp --reflink=auto "$out/debian.img" "$src/debian.img" ;;
	needsfsck)
		cp --reflink=auto "$out/debian.img" "$src/debian.img"
		debugfs -w -R "ssv state 0" "$src/debian.img" > /dev/null 2>&1
		;;
	corrupt) head -c $((300 * 1048576)) "$out/debian.img" > "$src/debian.img" ;;
	esac
	"$h" mkfs.f2fs -q "$f"
	"$h" sload.f2fs -f "$src" "$f" > "$W/sload-$1.log" 2>&1 || { tail -5 "$W/sload-$1.log"; exit 1; }
	rm -rf "$src"
	deb_id > "$W/p33-$1.deb"
}

part_start() { # part_start <name> -> start sector
	pos=64
	for p in $PARTS; do
		if [ "${p%%:*}" = "$1" ]; then echo "$pos"; return 0; fi
		pos=$((pos + ${p#*:}))
	done
	return 1
}

for v in "$@"; do
	img="$W/emmc-$v.img"
	rm -f "$img"
	truncate -s $((CARD_SECTORS * 512)) "$img"
	case "$v" in
	badname) gpt "$img" userdata2; u=normal ;;
	wifisrc) gpt "$img" userdata; u=normal ;;
	normal | disabled | wifioff | missing | corrupt | nof2fs | needsfsck) gpt "$img" userdata; u=$v ;;
	*) echo "unknown variant $v" >&2; exit 2 ;;
	esac
	fill "$img"
	if [ "$v" = wifisrc ]; then
		python3 -I "$here/mkwifisrc.py" "$W" "$h"
		dd if="$W/p20-wifisrc.img" of="$img" bs=512 seek="$(part_start nvram)" conv=notrunc status=none
		dd if="$W/p30-wifisrc.img" of="$img" bs=512 seek="$(part_start vendor)" conv=notrunc status=none
	fi
	p33_fresh "$u" || userdata "$u"
	dd if="$W/p33-$u.img" of="$img" bs=1M seek=$((UD_START / 2048)) conv=notrunc,sparse status=none
	echo "$img: $(du -h "$img" | cut -f1) on disk"
done
