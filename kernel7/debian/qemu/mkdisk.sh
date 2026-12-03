#!/bin/sh
# mkdisk.sh <variant>... | all   (all: every card test.py boots)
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
#   traploop  normal, but the image's /usr/bin/test and its /sbin/init are
#             scripts that print SOLIS-TRAP to stderr if anything runs them
#   oldsys    normal, but the image lacks what solis-system 1.0-solis25 adds
#             for direct mode (generator mask, solis-grow-root) and carries
#             that package in /root (the newest out/deb/solis-system_*_all.deb)
#   f2fsdevs1 normal, but the f2fs's second superblock names a further device
#   ready     the cutover gate (solis-cutover-check): oldsys's image with the
#             published 1.0-solis24 solis-system and solis-boot-tools in
#             /root/rev24 (deb-kernel/fetch-published.sh --copy, pinned by
#             deb-kernel/published-1.0-solis24.sha256), this build's and a
#             kernel package of the emulator's kernel (made by
#             deb-kernel/pack-linux-image.sh) in /root/rev25.  The boot and
#             recovery slots hold the candidate solis-bootimg makes of those
#             two packages (variant debian_wifi; its ramdisk is
#             ready-ramdisk.cpio.gz, what the test boots); spoiled and other
#             candidates in /root
#   readybad  ready, but the boot slot holds another valid Solis image and the
#             recovery slot an image that is not Solis
#   readyref  ready, but the recovery slot holds boot_mainline7_stage2.img, a
#             reference image of this release
#             (ready, readybad and readyref are always built together: with
#             ready-ramdisk.cpio.gz and split-ramdisk.cpio.gz one generation,
#             committed in fixture-d12.manifest; wifisrc and its firmware
#             files likewise in fixture-wifisrc.manifest)
# Direct mode: userdata IS the root filesystem, ext4 labelled solis-debian,
# made from debian.img by ../migrate-to-ext4.sh prepare (--size full):
#   direct            as prepared
#   directoff         + /.disable-debian
#   directlabel       labelled "other-label"
#   directbig         superblock claims 2000000 blocks (more than the partition)
#   directhigh        64-bit block count with a high word of 1
#   directdual        the f2fs magic written at byte 1024 as well
#   directnoinit      /usr/sbin/init (= /sbin/init) removed
#   directtrap        traploop's scripts in the direct root
#   directcorrupt     a file with an extent outside the filesystem, marked not
#                     clean: e2fsck -p exits 4, e2fsck -f -y repairs it
#   directfix         free block count wrong, marked not clean: e2fsck -p
#                     exits 1, then 0
#   directswap        direct, with p31 typed Linux /home and p32 Linux swap
#                     (what systemd-gpt-auto-generator would act on)
#   directswapnomask  directswap without the generator mask in the root
#   directjdev        the superblock names an external journal device
# Partition tables stage 3 refuses (userdata as in "direct"):
#   gptmissing  no p34          gptoverlap  p34 starts inside p33
#   gptdup      p32 also named userdata     gptnoname  p20 without a name
#   gptmoved    p33 starts 2048 sectors later (and ends where it did)
#
# The card is 8 GiB instead of 7.28 GiB because qemu's SD card model insists on
# a power of two; the partitions are where they are on the device.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=$(cd "$here/../../out/debian" && pwd)
W="$out/qemu"
h="$here/h"
mkdir -p "$W"
# one run at a time: the cards and the files they are made from are a set
exec 9> "$W/.mkdisk.lock"
flock 9
# scratch files of this run; finished images are put in place whole (mv)
T=$(mktemp -d "$W/.mkdisk.XXXXXX")
trap 'rm -rf "${T:?}"' EXIT

# h256 <file>: its SHA-256; stops everything if it cannot be read
h256() {
	[ -f "$1" ] && [ -r "$1" ] || { echo "mkdisk: cannot read $1" >&2; exit 1; }
	h256_v=$(sha256sum < "$1") || exit 1
	echo "${h256_v%% *}"
}

CARD_SECTORS=16777216
UD_START=3948544
UD_SIZE=11288543

# name:sectors of partitions 1..32, in order, starting at sector 64
PARTS="boot_para:2048 recovery:49152 para:1024 expdb:40960 frp:2048 nvcfg:16384
nvdata:65536 metadata:65536 protect1:16384 protect2:19392 seccfg:16384 sec1:4096
proinfo:6144 md1img:131072 md1dsp:32768 spmfw:2048 mcupmfw:2048 gz1:32768 gz2:32768
nvram:10240 lk:2048 lk2:2048 loader_ext1:128 loader_ext2:128 boot:49152 logo:16384
odmdtbo:32768 tee1:10240 tee2:26368 vendor:933888 system:2097152 cache:229376"

gpt() { # gpt <image> <name of partition 33> [table variant]
	args="-a 1"
	n=1
	pos=64
	for p in $PARTS; do
		sz=${p#*:}
		name=${p%%:*}
		[ "$3" = gptdup ] && [ "$n" = 32 ] && name=userdata
		args="$args -n $n:$pos:$((pos + sz - 1)) -c $n:$name"
		pos=$((pos + sz))
		n=$((n + 1))
	done
	[ "$pos" = "$UD_START" ] || { echo "layout error: userdata would start at $pos" >&2; exit 1; }
	s33=$UD_START
	[ "$3" = gptmoved ] && s33=$((UD_START + 2048))
	args="$args -n 33:$s33:$((UD_START + UD_SIZE - 1)) -c 33:$2"
	[ "$3" = gptmissing ] ||
		args="$args -n 34:$((UD_START + UD_SIZE)):$((UD_START + UD_SIZE + 32768 - 1)) -c 34:flashinfo"
	[ "$3" = directswap ] && args="$args -t 31:8302 -t 32:8200"
	# shellcheck disable=SC2086
	"$h" sgdisk $args "$1" > /dev/null
	case "$3" in
	gptoverlap) gpt_patch "$1" "first:34:$((UD_START + UD_SIZE - 100))" ;;
	gptnoname) gpt_patch "$1" noname:20 ;;
	esac
}

# Change partition entries in both GPTs where sgdisk would refuse to (an
# overlap, an empty name), with valid CRCs, so that only the kernel's
# partition list and stage 3 see the difference.
gpt_patch() { # gpt_patch <image> first:<n>:<lba>|noname:<n>...
	python3 -I - "$@" <<'PY'
import struct, sys, zlib
img, ops = sys.argv[1], sys.argv[2:]
with open(img, "r+b") as f:
    def read(lba, n):
        f.seek(lba * 512)
        return bytearray(f.read(n))
    primary = read(1, 512)
    assert primary[:8] == b"EFI PART"
    for lba in (1, struct.unpack_from("<Q", primary, 32)[0]):
        hd = read(lba, 512)
        assert hd[:8] == b"EFI PART"
        hsz, = struct.unpack_from("<I", hd, 12)
        elba, = struct.unpack_from("<Q", hd, 72)
        n, esz = struct.unpack_from("<II", hd, 80)
        ents = read(elba, n * esz)
        for op in ops:
            k, i, *v = op.split(":")
            e = (int(i) - 1) * esz
            if k == "first":
                struct.pack_into("<Q", ents, e + 32, int(v[0]))
            elif k == "noname":
                ents[e + 56:e + 128] = bytes(72)
        struct.pack_into("<I", hd, 88, zlib.crc32(ents) & 0xffffffff)
        struct.pack_into("<I", hd, 16, 0)
        struct.pack_into("<I", hd, 16, zlib.crc32(bytes(hd[:hsz])) & 0xffffffff)
        f.seek(elba * 512)
        f.write(ents)
        f.seek(lba * 512)
        f.write(hd)
PY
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

# newest <dir> <package>: the package file of the highest version in dir
newest() {
	for nw_g in "$1/$2"_*.deb; do
		[ -e "$nw_g" ] || continue
		nw_v=${nw_g##*/}
		nw_v=${nw_v#"$2"_}
		printf '%s %s\n' "${nw_v%_*}" "$nw_g"
	done | sort -V | tail -n 1 | cut -d' ' -f2-
}

sysdeb() { # the newest built solis-system package
	newest "$out/../deb" solis-system
}

K7=$(cd "$here/../.." && pwd)
VIRT=$K7/out/build-virt
WIFI_DTB=$K7/out/build-arm-wifi/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb
STAGE2_DTB=$K7/out/build-arm-wifi/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-stage2.dtb
# the inputs of the cutover-gate cards: the published 1.0-solis24 packages
# (pinned), this build's, the emulator's kernel, the rescue kernel (another
# kernel's candidate), the reference image for the recovery slot, and what
# makes candidates
gate_inputs() {
	syn_dir=$T/rev24-debs
	mkdir -p "$syn_dir"
	sys24="$syn_dir/solis-system_1.0-solis24_all.deb"
	bt24="$syn_dir/solis-boot-tools_1.0-solis24_armhf.deb"
	if [ ! -s "$sys24" ] || [ ! -s "$bt24" ]; then
		r24_src=""
		for cand_pub in "${SOLIS_PUBLISHED_FIXTURE:-}" "$K7/out/published"; do
			[ -n "$cand_pub" ] && [ -d "$cand_pub/pool/main" ] || continue
			if (cd "$cand_pub/pool/main" && sha256sum --strict --quiet -c "$K7/deb-kernel/published-1.0-solis24.sha256" 2>/dev/null); then
				r24_src="$cand_pub/pool/main"
				break
			fi
		done
		if [ -n "$r24_src" ]; then
			cp "$r24_src/solis-system_1.0-solis24_all.deb" "$sys24"
			cp "$r24_src/solis-boot-tools_1.0-solis24_armhf.deb" "$bt24"
		else
			# Synthesize minimal 1.0-solis24 two-package split (all + armhf) so D12
			# stays self-contained after old releases are pruned from GitHub Pages.
			rm -rf "$T/syn24"
			mkdir -p "$T/syn24/sys/DEBIAN" "$T/syn24/bt/DEBIAN"
			cat > "$T/syn24/sys/DEBIAN/control" <<'EOF'
Package: solis-system
Version: 1.0-solis24
Architecture: all
Maintainer: Solis test <test@example.invalid>
Description: Legacy 1.0-solis24 solis-system fixture
EOF
			cat > "$T/syn24/bt/DEBIAN/control" <<'EOF'
Package: solis-boot-tools
Version: 1.0-solis24
Architecture: armhf
Maintainer: Solis test <test@example.invalid>
Description: Legacy 1.0-solis24 solis-boot-tools fixture
EOF
			python3 "$K7/deb-kernel/mkdeb.py" "$T/syn24/sys" "$sys24" >/dev/null
			python3 "$K7/deb-kernel/mkdeb.py" "$T/syn24/bt" "$bt24" >/dev/null
		fi
	fi
	for gi in "$sys24" "$bt24" \
		"$(sysdeb)" "$VIRT/arch/arm/boot/zImage" "$VIRT/vmlinux" \
		"$VIRT/System.map" "$VIRT/.config" "$VIRT/include/config/kernel.release" "$K7/out/build-arm/arch/arm/boot/zImage" \
		"$WIFI_DTB" "$STAGE2_DTB" "$K7/boot_mainline7_stage2.img" \
		"$K7/deb-kernel/pack-linux-image.sh" "$K7/deb-kernel/mkdeb.py"; do
		[ -s "$gi" ] || { echo "gate cards need $gi" >&2; exit 1; }
		echo "$gi"
	done
}

# what a cached userdata image was made from: the Debian image (its content,
# hashed now), the scripts that make and check fixtures, and the packages and
# boot images some of them carry
cache_id() { # cache_id <variant>
	h256 "$out/debian.img"
	for ci_f in "$here/mkdisk.sh" "$here/../migrate-to-ext4.sh" "$here/../sandbox.sh" "$here/../rootcheck.py"; do
		h256 "$ci_f"
	done
	case "$1" in
	oldsys)
		ci_deb=$(sysdeb)
		[ -n "$ci_deb" ] || { echo "oldsys needs out/deb/solis-system_*_armhf.deb" >&2; exit 1; }
		h256 "$ci_deb"
		;;
	ready)
		gate_inputs > "$T/gate-inputs"
		while read -r gi; do h256 "$gi"; done < "$T/gate-inputs"
		;;
	esac
}

# The candidate boot images of the gate cards, into $W: a kernel package of
# the emulator's kernel (deb-kernel/pack-linux-image.sh, with a stand-in
# module) and this build's solis-boot-tools unpacked into a root, and the
# candidate solis-bootimg makes there (cand.img; its ramdisk
# ready-ramdisk.cpio.gz); then copies of it with another command line (valid,
# different bytes), a byte flipped in the padding after the ramdisk (valid,
# different) or in the ramdisk (corrupt); candidates with another kernel's
# notes, or another kernel declaring this one's notes, both otherwise
# consistent; a third archive after the bundle; a bundle with another
# variant; the base split into two gzip members, the first ending one byte
# into its first header (split-ramdisk.cpio.gz: Linux stops unpacking there,
# though all of it unpacks to what cand.img's does); and an image whose
# ramdisk is not Solis.
candidates() {
	cn_d=$T/cand
	cn_rel=$(cat "$VIRT/include/config/kernel.release")
	mkdir -p "$cn_d/mods/kernel/drivers/solis-test" "$cn_d/root"
	# shellcheck disable=SC2016
	cn_objcopy=$(sh -c 'K7=$1; . "$1/env.sh" && command -v "${CROSS_COMPILE}objcopy"' sh "$K7") ||
		{ echo "no ${CROSS_COMPILE:-cross} objcopy (kernel7/tools/bootstrap.sh)" >&2; exit 1; }
	"$cn_objcopy" -O binary -j .notes "$VIRT/vmlinux" "$cn_d/notes.bin"
	printf 'a stand-in module\n' > "$cn_d/mods/kernel/drivers/solis-test/solis-test.ko"
	printf 'kernel/drivers/solis-test/solis-test.ko\n' > "$cn_d/mods/modules.order"
	"$K7/deb-kernel/pack-linux-image.sh" "$cn_rel" "$cn_rel-qemu25" "$VIRT/arch/arm/boot/zImage" "$VIRT/System.map" \
		"$VIRT/.config" "$WIFI_DTB" "$STAGE2_DTB" "$cn_d/notes.bin" "$cn_d/mods" \
		"the emulator's kernel, packaged as a Solis kernel for the cutover gate tests" "$cn_d/linux-image-test.deb" > /dev/null
	for cn_deb in "$(sysdeb)" "$cn_d/linux-image-test.deb"; do
		rm -rf "$cn_d/x"
		mkdir "$cn_d/x"
		(cd "$cn_d/x" && ar x "$cn_deb" && tar -xJf data.tar.xz -C "$cn_d/root")
	done
	SOLIS_ROOT="$cn_d/root" TMPDIR="$cn_d" "$cn_d/root/usr/sbin/solis-bootimg" build "$cn_rel" --no-stage --output "$cn_d/cand.img" > /dev/null
	cn_mkb=$cn_d/root/usr/lib/solis-boot/mkbootimg_solis
	cn_base=$cn_d/root/usr/lib/solis-boot/initramfs_debian.cpio.gz
	pk() { # pk <out> <zimage> <ramdisk> [cmdline]
		perl "$cn_mkb" pack --zimage "$2" --dtb "$WIFI_DTB" --ramdisk "$3" ${4:+--cmdline "$4"} -o "$1" > /dev/null
	}
	bun() { # bun <out> <zimage> <notes.sha256>: a consistent bundle for that kernel
		perl "$cn_mkb" pack-bundle --base "$cn_base" --zimage "$2" --dtb "$WIFI_DTB" --notes-sha256 "$3" \
			--variant debian_wifi --modules-dir "$cn_d/root/lib/modules/$cn_rel" --krel "$cn_rel" -o "$1"
	}
	python3 -I - "$cn_d" <<'PY2'
import gzip, struct, sys, zlib
c = sys.argv[1]
b = open(c + "/cand.img", "rb").read()
ks, _, rs = struct.unpack_from("<III", b, 8)
page = 2048
r = page + -(-ks // page) * page
open(c + "/ready-ramdisk.cpio.gz", "wb").write(b[r:r + rs])
assert rs % page, "no padding after the ramdisk"
p = bytearray(b)
p[r + rs] ^= 0xff
open(c + "/cand-padflip.img", "wb").write(p)
k = bytearray(b)
k[r + 4096] ^= 0xff
open(c + "/cand-corrupt.img", "wb").write(k)
rd = b[r:r + rs]
d = zlib.decompressobj(31)
d.decompress(rd)
base_gz, bundle_gz = rd[:len(rd) - len(d.unused_data)], d.unused_data
def entries(data):
    res, pos = [], 0
    while pos < len(data):
        if data[pos] == 0:
            pos += 1
            continue
        f = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        name = data[pos + 110:pos + 109 + f[11]].decode()
        q = pos + 110 + f[11]
        q += -q % 4
        res.append([name, f[1], data[q:q + f[6]]])
        pos = q + f[6]
        pos += -pos % 4
    return res
def newc(es):
    o = b""
    for i, (name, mode, body) in enumerate(es, 1):
        nm = name.encode() + b"\0"
        o += ("070701" + "".join("%08X" % v for v in (i if name != "TRAILER!!!" else 0, mode, 0, 0,
                                                       2 if mode & 0o170000 == 0o040000 else 1, 0, len(body), 0, 0, 0, 0, len(nm), 0))).encode() + nm
        o += b"\0" * (-len(o) % 4) + body
        o += b"\0" * (-len(o) % 4)
    return gzip.compress(o + b"\0" * (-len(o) % 512), mtime=0)
bundle = entries(gzip.decompress(bundle_gz))
var = [[n, m, b"debian\n" if n == "etc/solis/initramfs-variant" else body] for n, m, body in bundle]
open(c + "/rd-variant.cpio.gz", "wb").write(base_gz + newc(var))
third = newc([["init", 0o100755, b"#!/bin/sh\necho not stage 3\n"], ["TRAILER!!!", 0, b""]])
open(c + "/rd-overlay.cpio.gz", "wb").write(rd + third)
plain = newc([["init", 0o100755, b"not solis\n"], ["TRAILER!!!", 0, b""]])
open(c + "/plain.cpio.gz", "wb").write(plain)
base = gzip.decompress(base_gz)
open(c + "/split-ramdisk.cpio.gz", "wb").write(gzip.compress(base[:1], mtime=0) + gzip.compress(base[1:], mtime=0) + bundle_gz)
PY2
	pk "$cn_d/cand-other.img" "$VIRT/arch/arm/boot/zImage" "$cn_d/ready-ramdisk.cpio.gz" "bootopt=64S3,32S1,32S1 buildvariant=user solis.test=other"
	printf '%064d\n' 0 > "$cn_d/zero.sha256"
	bun "$cn_d/b-notes.cpio.gz" "$VIRT/arch/arm/boot/zImage" "$cn_d/zero.sha256"
	cat "$cn_base" "$cn_d/b-notes.cpio.gz" > "$cn_d/rd-notes.cpio.gz"
	pk "$cn_d/cand-notes.img" "$VIRT/arch/arm/boot/zImage" "$cn_d/rd-notes.cpio.gz"
	bun "$cn_d/b-kernel.cpio.gz" "$K7/out/build-arm/arch/arm/boot/zImage" "$cn_d/root/usr/lib/solis-kernel/$cn_rel/kernel-notes.sha256"
	cat "$cn_base" "$cn_d/b-kernel.cpio.gz" > "$cn_d/rd-kernel.cpio.gz"
	pk "$cn_d/cand-kernel.img" "$K7/out/build-arm/arch/arm/boot/zImage" "$cn_d/rd-kernel.cpio.gz"
	pk "$cn_d/cand-overlay.img" "$VIRT/arch/arm/boot/zImage" "$cn_d/rd-overlay.cpio.gz"
	pk "$cn_d/cand-variant.img" "$VIRT/arch/arm/boot/zImage" "$cn_d/rd-variant.cpio.gz"
	pk "$cn_d/cand-split.img" "$VIRT/arch/arm/boot/zImage" "$cn_d/split-ramdisk.cpio.gz"
	pk "$cn_d/nonsolis.img" "$VIRT/arch/arm/boot/zImage" "$cn_d/plain.cpio.gz"
	for cn_f in cand.img cand-other.img cand-padflip.img cand-corrupt.img cand-notes.img cand-kernel.img cand-overlay.img \
		cand-variant.img cand-split.img nonsolis.img ready-ramdisk.cpio.gz split-ramdisk.cpio.gz linux-image-test.deb; do
		mv -f "$cn_d/$cn_f" "$W/$cn_f"
	done
}

p33_fresh() { # p33_fresh <variant>
	[ -s "$W/p33-$1.img" ] || return 1
	case "$1" in
	missing | nof2fs) return 0 ;;
	esac
	[ -s "$W/p33-$1.deb" ] && [ "$(cat "$W/p33-$1.deb")" = "$(cache_id "$1")" ]
}

# a script that, run as anything, says so on stderr (stage 3 sends a probe's
# stderr to its log)
trap_script() { # trap_script <file>
	cat > "$1" <<'TRAP'
#!/bin/sh
echo "SOLIS-TRAP: image code executed: $0 $*" >&2
exit 0
TRAP
	chmod 755 "$1"
}

# the trap installed in an ext4 image: /usr/bin/test and /sbin/init
plant_trap() { # plant_trap <image>
	trap_script "$T/trap.sh"
	debugfs -w -f - "$1" > /dev/null 2>&1 <<CMDS
rm /usr/bin/test
write $T/trap.sh /usr/bin/test
sif /usr/bin/test mode 0100755
write $T/trap.sh /trap-init
sif /trap-init mode 0100755
rm /usr/sbin/init
symlink /usr/sbin/init /trap-init
CMDS
	rm -f "$T/trap.sh"
}

# put $T/p33-<variant>.img in place, with what it was made from
p33_publish() { # p33_publish <variant>
	cache_id "$1" > "$T/p33-$1.deb"
	mv -f "$T/p33-$1.img" "$W/p33-$1.img"
	mv -f "$T/p33-$1.deb" "$W/p33-$1.deb"
}

userdata() { # userdata <variant>: make $W/p33-<variant>.img
	f="$T/p33-$1.img"
	rm -f "$W/p33-$1.deb"
	case "$1" in
	direct)
		"$here/../migrate-to-ext4.sh" prepare --from-image "$out/debian.img" --out "$T/p33-direct.pub" --size full \
			> "$T/migrate-$1.log" 2>&1 || { tail -5 "$T/migrate-$1.log"; exit 1; }
		mv "$T/p33-direct.pub/userdata-ext4.img" "$f"
		rm -rf "$T/p33-direct.pub"
		p33_publish "$1"
		return 0
		;;
	direct?*)
		p33_fresh direct || userdata direct
		f="$T/p33-$1.img"
		cp --reflink=auto --sparse=always "$W/p33-direct.img" "$f"
		case "$1" in
		directoff)
			: > "$T/empty.flag"
			debugfs -w -R "write $T/empty.flag .disable-debian" "$f" > /dev/null 2>&1
			rm -f "$T/empty.flag"
			;;
		directlabel) tune2fs -L other-label "$f" > /dev/null ;;
		directbig) printf '\200\204\036\000' | dd of="$f" bs=1 seek=1028 conv=notrunc status=none ;;
		directhigh) printf '\001\000\000\000' | dd of="$f" bs=1 seek=1360 conv=notrunc status=none ;;
		directdual) printf '\020\040\365\362' | dd of="$f" bs=1 seek=1024 conv=notrunc status=none ;;
		directnoinit) debugfs -w -R "rm /usr/sbin/init" "$f" > /dev/null 2>&1 ;;
		directtrap) plant_trap "$f" ;;
		directcorrupt)
			head -c 8192 /dev/urandom > "$T/corrupt.bin"
			debugfs -w -R "write $T/corrupt.bin solis-test-file" "$f" > /dev/null 2>&1
			debugfs -w -R "set_inode_field /solis-test-file block[5] 0x00f00000" "$f" > /dev/null 2>&1
			debugfs -w -R "ssv state 0" "$f" > /dev/null 2>&1
			rm -f "$T/corrupt.bin"
			;;
		directfix)
			debugfs -w -R "ssv free_blocks_count 12345" "$f" > /dev/null 2>&1
			debugfs -w -R "ssv state 0" "$f" > /dev/null 2>&1
			;;
		directswap) ;;
		directswapnomask)
			debugfs -w -f - "$f" > /dev/null 2>&1 <<CMDS
rm /etc/systemd/system-generators/systemd-gpt-auto-generator
CMDS
			;;
		directjdev) printf '\001\010\000\000' | dd of="$f" bs=1 seek=1252 conv=notrunc status=none ;;
		*) echo "unknown variant $1" >&2; exit 2 ;;
		esac
		p33_publish "$1"
		return 0
		;;
	esac
	if [ "$1" = f2fsdevs1 ]; then
		p33_fresh normal || userdata normal
		f="$T/p33-$1.img"
		cp --reflink=auto --sparse=always "$W/p33-normal.img" "$f"
		printf '/dev/sdz' | dd of="$f" bs=1 seek=7321 conv=notrunc status=none
		p33_publish "$1"
		return 0
	fi
	if [ "$1" = disabled ] || [ "$1" = wifioff ]; then
		# the normal filesystem plus a flag file (loading 3 GiB again takes minutes)
		p33_fresh normal || userdata normal
		f="$T/p33-$1.img"
		cp --reflink=auto "$W/p33-normal.img" "$f"
		mkdir -p "$T/src-flag"
		if [ "$1" = disabled ]; then
			: > "$T/src-flag/.disable-debian"
		else
			: > "$T/src-flag/.disable-debian-wifi"
		fi
		"$h" sload.f2fs -f "$T/src-flag" "$f" > "$T/sload-$1.log" 2>&1 || { tail -5 "$T/sload-$1.log"; exit 1; }
		rm -rf "$T/src-flag"
		p33_publish "$1"
		return 0
	fi
	truncate -s $((UD_SIZE * 512)) "$f"
	if [ "$1" = nof2fs ]; then
		mv -f "$f" "$W/p33-$1.img"
		return 0
	fi
	src="$T/src-$1"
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
	traploop)
		cp --reflink=auto "$out/debian.img" "$src/debian.img"
		plant_trap "$src/debian.img"
		;;
	oldsys)
		pkg=$(sysdeb)
		[ -n "$pkg" ] || { echo "oldsys needs out/deb/solis-system_*_armhf.deb (deb-kernel/build-deb.sh)" >&2; exit 1; }
		cp --reflink=auto "$out/debian.img" "$src/debian.img"
		debugfs -w -f - "$src/debian.img" > /dev/null 2>&1 <<CMDS
rm /etc/systemd/system-generators/systemd-gpt-auto-generator
rm /usr/sbin/solis-grow-root
rm /usr/local/sbin/solis-grow-root
cd /root
write $pkg solis-system.deb
CMDS
		;;
	ready)
		gate_inputs > "$T/gate-inputs"
		{ read -r g_sys24; read -r g_bt24; read -r g_sys_cur; } < "$T/gate-inputs"
		candidates
		cp --reflink=auto "$out/debian.img" "$src/debian.img"
		debugfs -w -f - "$src/debian.img" > /dev/null 2>&1 <<CMDS
rm /etc/systemd/system-generators/systemd-gpt-auto-generator
rm /usr/sbin/solis-grow-root
rm /usr/local/sbin/solis-grow-root
mkdir /root/rev24
mkdir /root/rev26
write $g_sys24 /root/rev24/solis-system.deb
write $g_bt24 /root/rev24/solis-boot-tools.deb
write $g_sys_cur /root/rev26/solis-system.deb
write $W/linux-image-test.deb /root/rev26/linux-image.deb
write $W/cand-other.img /root/cand-other.img
write $W/cand-padflip.img /root/cand-padflip.img
write $W/cand-corrupt.img /root/cand-corrupt.img
write $W/cand-notes.img /root/cand-notes.img
write $W/cand-kernel.img /root/cand-kernel.img
write $W/cand-overlay.img /root/cand-overlay.img
write $W/cand-variant.img /root/cand-variant.img
write $W/cand-split.img /root/cand-split.img
CMDS
		;;
	esac
	"$h" mkfs.f2fs -q "$f"
	"$h" sload.f2fs -f "$src" "$f" > "$T/sload-$1.log" 2>&1 || { tail -5 "$T/sload-$1.log"; exit 1; }
	rm -rf "$src"
	p33_publish "$1"
}

part_start() { # part_start <name> -> start sector
	pos=64
	for p in $PARTS; do
		if [ "${p%%:*}" = "$1" ]; then echo "$pos"; return 0; fi
		pos=$((pos + ${p#*:}))
	done
	return 1
}

# Fixture groups: the cards of a group and the files the tests use with them
# are one generation.  A run that touches a group removes its manifest
# first, builds all of it (asking for one card of the gate trio builds all
# three), and writes the manifest (each file's device, inode, size and mtime)
# only once every file is in place; qemu.py takes nothing of a group that
# does not match it.
if [ "$*" = all ]; then
	cards=$(python3 -B "$here/test.py" cards) && [ -n "$cards" ] || { echo "mkdisk: test.py cards failed" >&2; exit 1; }
	# shellcheck disable=SC2086
	set -- $cards
fi
case " $* " in
*" ready "* | *" readybad "* | *" readyref "*)
	for gv in ready readybad readyref; do
		case " $* " in *" $gv "*) ;; *) set -- "$@" "$gv" ;; esac
	done
	;;
esac
group_files() { # group_files <group>
	case "$1" in
	d12) echo emmc-ready.img emmc-readybad.img emmc-readyref.img ready-ramdisk.cpio.gz split-ramdisk.cpio.gz ;;
	wifisrc) echo emmc-wifisrc.img wifisrc.pins wifisrc.default.rec wifisrc.unit.rec ;;
	esac
}
groups=
case " $* " in *" ready "*) groups="$groups d12" ;; esac
case " $* " in *" wifisrc "*) groups="$groups wifisrc" ;; esac
for g in $groups; do
	rm -f "$W/fixture-$g.manifest"
done

for v in "$@"; do
	img="$T/emmc-$v.img"
	truncate -s $((CARD_SECTORS * 512)) "$img"
	case "$v" in
	badname) gpt "$img" userdata2; u=normal ;;
	wifisrc) gpt "$img" userdata; u=normal ;;
	normal | disabled | wifioff | missing | corrupt | nof2fs | needsfsck | traploop | oldsys | f2fsdevs1 | ready)
		gpt "$img" userdata; u=$v ;;
	readybad | readyref) gpt "$img" userdata; u=ready ;;
	direct | directoff | directlabel | directbig | directhigh | directdual | directnoinit | directtrap | \
		directcorrupt | directfix | directjdev) gpt "$img" userdata; u=$v ;;
	directswap) gpt "$img" userdata directswap; u=direct ;;
	directswapnomask) gpt "$img" userdata directswap; u=$v ;;
	gptmissing | gptoverlap | gptdup | gptnoname | gptmoved) gpt "$img" userdata "$v"; u=direct ;;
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
	case "$v" in
	ready)
		dd if="$W/cand.img" of="$img" bs=512 seek="$(part_start boot)" conv=notrunc status=none
		dd if="$W/cand.img" of="$img" bs=512 seek="$(part_start recovery)" conv=notrunc status=none
		;;
	readybad)
		dd if="$W/cand-other.img" of="$img" bs=512 seek="$(part_start boot)" conv=notrunc status=none
		dd if="$W/nonsolis.img" of="$img" bs=512 seek="$(part_start recovery)" conv=notrunc status=none
		;;
	readyref)
		dd if="$W/cand.img" of="$img" bs=512 seek="$(part_start boot)" conv=notrunc status=none
		dd if="$K7/boot_mainline7_stage2.img" of="$img" bs=512 seek="$(part_start recovery)" conv=notrunc status=none
		;;
	esac
	mv -f "$img" "$W/emmc-$v.img"
	img=$W/emmc-$v.img
	echo "$img: $(du -h "$img" | cut -f1) on disk"
done

for g in $groups; do
	for f in $(group_files "$g"); do
		id=$(python3 -I -c 'import os,sys; s=os.stat(sys.argv[1]); print(f"{s.st_dev}:{s.st_ino}:{s.st_size}:{s.st_mtime_ns//10**9}.{s.st_mtime_ns%10**9:09d}")' "$W/$f") ||
			{ echo "mkdisk: $W/$f missing: group $g not committed" >&2; exit 1; }
		echo "$f $id"
	done > "$T/fixture-$g.manifest"
	mv -f "$T/fixture-$g.manifest" "$W/fixture-$g.manifest"
done
