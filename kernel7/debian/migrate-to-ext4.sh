#!/bin/sh
# Host side of the move from loop mode (debian.img in Android's f2fs userdata)
# to direct mode (the Debian root as ext4 on the whole userdata partition,
# mmcblk0p33).  Nothing here talks to the device; the mtkclient commands are
# printed for you to run.
#
#   migrate-to-ext4.sh seal-backup BACKUP
#       After "mtk.py r userdata BACKUP" into a directory made for it: BACKUP
#       is all of userdata (5779734016 bytes) holding a single-device f2fs;
#       its SHA-256 goes to BACKUP.sha256 (never over an existing name).
#       Keep both: they are the way back (verify-restore).
#   migrate-to-ext4.sh prepare (--from-userdata BACKUP | --from-image FILE) --out DIR [--size full|keep]
#       Build a verified raw ext4 image for "mtk.py w userdata".  DIR must
#       not exist; it appears complete or not at all (renamed into place,
#       never over anything), holding userdata-ext4.img and its checksum
#       userdata-ext4.img.sha256, and is where the read-back goes
#       (userdata-readback.bin, made by the printed commands).
#         --from-userdata  a sealed backup (seal-backup, still matching,
#                          taken after a clean "systemctl poweroff" of
#                          Debian): its f2fs must carry a clean-unmount
#                          checkpoint and pass fsck.f2fs; /debian.img is
#                          extracted from it
#         --from-image     an ext4 image file, e.g. debian.img copied off the
#                          device or out/debian/debian.img for a fresh system
#       The input is never written to.  Before any tool reads a filesystem
#       it must be single-device (an f2fs naming no further devices, an ext4
#       with its own internal journal), checked again on the copy the tools
#       get (the backup's copy also against its seal) and after every tool
#       that writes the filesystem; and e2fsck, resize2fs, debugfs and the
#       f2fs tools run in sandbox.sh: a root of their own with no block
#       device, no /proc, no capability and none of this host's files but
#       the system's programs and either this script's private work
#       directory or the one image they check (as a normal user only;
#       refused as root).  The copy gets e2fsck -f (journal replayed if
#       needed), then has to pass everything
#       stage 3 checks before it boots a direct root (rootcheck.py: label,
#       size, init and its interpreter, no /.disable-debian) plus the image
#       payload of the cutover (systemd-gpt-auto-generator masked,
#       solis-grow-root).
#         --size full  (default) resize2fs here to all of userdata (1411067
#                      blocks of 4 KiB): a 5.4 GB write.  Refused if
#                      resize2fs makes it any other size (it leaves out a
#                      last block group too small for its own metadata):
#                      then use --size keep
#         --size keep  keep the filesystem size (3 GiB to write); grow it
#                      after the first direct boot with: sudo solis-grow-root
#                      (resize2fs cannot grow the mounted root on this kernel)
#   migrate-to-ext4.sh check IMAGE
#       Repeat the read-only checks on an image.
#   migrate-to-ext4.sh verify-readback DIR [READBACK]
#       After "mtk.py w userdata DIR/userdata-ext4.img" and "mtk.py r
#       userdata READBACK" (default DIR/userdata-readback.bin): the image
#       still has the digest of the one entry of its checksum file, READBACK
#       is all of userdata, and it starts with the image, byte for byte.
#   migrate-to-ext4.sh verify-restore BACKUP READBACK
#       After writing BACKUP to userdata again and reading userdata into
#       READBACK (a new file): BACKUP still matches BACKUP.sha256, and
#       READBACK is all of userdata and equal to it, byte for byte.
#   Paths mtkclient is given must not hold a comma (it splits its file
#   arguments there): such a BACKUP or DIR is refused.
#   SOLIS_MIGRATE_TOOLS=DIR: e2fsprogs from DIR rather than the system's.
#
# Cutover order (each step verified before the next one):
#   1. Flash a verified dual-mode stage-3 boot image (r25 or newer) to BOTH
#      recovery and boot via './install.sh --mode boot-only' (which verifies
#      exact readback on both slots), boot it once in loop mode, and install
#      solis-system 1.0-solis26 or newer (which masks systemd-gpt-auto-generator
#      and installs solis-grow-root + solis-bootimg). Confirm /run/solis-boot.id
#      records DEB_MODE=loop and 'solis boot status' shows a valid boot bundle.
#   2. Power Debian off cleanly ('sudo systemctl poweroff'); back up userdata
#      with mtkclient and seal it (seal-backup).
#   3. This script: prepare (verifies clean unmount, ext4 integrity, generator
#      mask, and solis-grow-root), then flash, read back, and verify-readback.
#   4. Boot: stage 3 finds ext4 'solis-debian' on userdata and mounts it
#      directly (first boot auto-grows '/' via solis-grow-root.service).
#      Way back: write the backup to userdata again and verify-restore it.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
UD_SECTORS=11288543
UD_BYTES=$((UD_SECTORS * 512))
MIN_MIB=256
LABEL=solis-debian
IMG_NAME=userdata-ext4.img
SUM_NAME=$IMG_NAME.sha256
RB_NAME=userdata-readback.bin
export LC_ALL=C

die() {
	echo "migrate-to-ext4: $*" >&2
	exit 1
}

say() {
	echo "==> $*"
}

usage() {
	sed -n '2,72p' "$0" >&2
	exit 2
}

# a single-quoted shell word, for commands printed to be pasted
q() {
	printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

# an absolute path for $1 (its directory must exist); no newlines
abspath() {
	case "$1" in
	*'
'*) die "path with a newline: refused" ;;
	esac
	d=$(dirname -- "$1")
	b=$(basename -- "$1")
	d=$(cd -- "$d" 2>/dev/null && pwd) || die "$1: no such directory"
	[ "$d" = / ] && d=
	printf '%s/%s\n' "$d" "$b"
}

# sandbox <dir|-> <ro|rw> <command> [arg...]: run it in sandbox.sh with <dir>
# (a private work directory of this script) as /work, its working directory
# (read-only or writable), or an empty /work for "-"; paths it is given are
# relative to that
HELPER=$here/../out/debian/helper-amd64
sandbox() {
	sb_d=$1
	sb_m=$2
	shift 2
	set -- -- "$@"
	[ -z "${SOLIS_MIGRATE_TOOLS:-}" ] || set -- --path "$SOLIS_MIGRATE_TOOLS" "$@"
	if [ "$sb_d" = - ]; then
		:
	elif [ "$sb_m" = rw ]; then
		set -- --work "$sb_d" "$@"
	else
		set -- --ro-work "$sb_d" "$@"
	fi
	"$here/sandbox.sh" "$@"
}

# sandbox_file <file> <command> [arg...]: the same with only <file>, a
# regular file, read-only in /work (under its own name)
sandbox_file() {
	sf_f=$1
	shift
	set -- --file "$sf_f" -- "$@"
	[ -z "${SOLIS_MIGRATE_TOOLS:-}" ] || set -- --path "$SOLIS_MIGRATE_TOOLS" "$@"
	"$here/sandbox.sh" "$@"
}

# f2fs <dir> <script> [arg...]: the shell script in the sandbox (<dir>
# writable), where "ft <tool> [arg...]" runs an f2fs tool: the system's, or
# that of the helper tree of the emulator tests (debian/qemu/helper.sh, which
# is then visible read-only) when the system has none
f2fs() {
	f_d=$1
	f_s=$2
	shift 2
	# shellcheck disable=SC2016
	f_p='h=$0
		ft() {
			if command -v "$1" > /dev/null; then
				"$@"
			elif [ -x "$h/../out/debian/helper-amd64/usr/sbin/$1" ]; then
				"$h/qemu/h" "$@"
			else
				echo "$1 not found: install f2fs-tools, or build the helper tree with debian/qemu/helper.sh" >&2
				return 127
			fi
		}
		'"$f_s"
	set -- --work "$f_d" -- sh -c "$f_p" "$here" "$@"
	[ ! -d "$HELPER" ] || set -- --ro "$here/qemu" --ro "$HELPER" "$@"
	"$here/sandbox.sh" "$@"
}

need_tools() {
	[ "$(id -u)" != 0 ] || die "run this as a normal user, not as root: the filesystem tools run in a sandbox whose root must not be this host's"
	for t in unshare pivot_root python3; do
		command -v "$t" > /dev/null 2>&1 || die "$t not found: install util-linux and python3"
	done
	sandbox - ro true 2>/dev/null || die "cannot make the sandbox (sandbox.sh: user, mount and PID namespaces): the filesystem tools must not see this host's block devices"
	# shellcheck disable=SC2016
	v=$(sandbox - ro sh -c 'for t in e2fsck resize2fs dumpe2fs debugfs python3; do command -v "$t" > /dev/null || { echo "missing $t"; exit 1; }; done; e2fsck -V 2>&1 | head -n 1') ||
		die "$v in the sandbox: install e2fsprogs (1.47 or newer) and python3"
	n=$(printf '%s\n' "$v" | sed -n 's/^e2fsck \([0-9]*\)\.\([0-9]*\).*/\1.\2/p')
	maj=${n%%.*}
	min=${n#*.}
	[ "${maj:-0}" -gt 1 ] || { [ "${maj:-0}" = 1 ] && [ "${min:-0}" -ge 47 ]; } ||
		die "e2fsprogs 1.47 or newer is needed (orphan_file, metadata_csum_seed); found $v"
}

# no comma in a path mtkclient will be given (it splits file arguments there)
mtk_path() {
	case "$1" in *,*) die "$1: a comma in a path given to mtkclient (it splits its arguments there): use another name" ;; esac
}

field() { # field <dumpe2fs -h output> <name>
	printf '%s\n' "$1" | sed -n "s/^$2: *//p"
}

hex_at() { # hex_at <file> <offset> <count>
	od -An -v -tx1 -j "$2" -N "$3" -- "$1" | tr -d ' \n'
}

le32_at() { # le32_at <file> <offset>
	h=$(od -An -tu4 --endian=little -j "$2" -N 4 -- "$1" | tr -d ' \n')
	case "$h" in '' | *[!0-9]*) return 1 ;; esac
	echo "$h"
}

zero_at() { # zero_at <file> <offset> <count>: readable and all zero
	h=$(hex_at "$1" "$2" "$3")
	[ "${#h}" = $(($3 * 2)) ] || return 1
	case "$h" in *[!0]*) return 1 ;; esac
	return 0
}

# The ext4 at byte 1024 of $1 has its own journal (fs/ext4/ext4.h:
# s_feature_compat has_journal 0x4, s_journal_inum set, s_journal_dev 0,
# s_journal_uuid zero, s_feature_incompat without journal_dev 0x8).
ext4_single() { # ext4_single <file> <name>
	[ "$(hex_at "$1" 1080 2)" = 53ef ] || die "$2: no ext4 superblock"
	if ! { compat=$(le32_at "$1" 1116) && incompat=$(le32_at "$1" 1120) &&
		inum=$(le32_at "$1" 1248) && jdev=$(le32_at "$1" 1252); }; then
		die "$2: cannot read the ext4 superblock"
	fi
	[ $((incompat & 8)) = 0 ] || die "$2: an ext4 external journal device, not a filesystem"
	[ $((compat & 4)) != 0 ] || die "$2: ext4 without a journal (stage 3 uses only an ext4 with its own internal journal)"
	if [ "$inum" = 0 ] || [ "$jdev" != 0 ] || ! zero_at "$1" 1232 16; then
		die "$2: ext4 with an external journal (journal inode $inum, device $jdev): refused before any tool opens it"
	fi
}

# An f2fs that names no further devices in either superblock (devs[] at byte
# 2201 of the superblocks at 1024 and 5120, include/linux/f2fs_fs.h).
f2fs_single() { # f2fs_single <file> <name>
	[ "$(hex_at "$1" 1024 4)" = 1020f5f2 ] || die "$2 holds no f2fs"
	zero_at "$1" 3225 544 || die "$2: f2fs naming further devices in its first superblock: refused before any tool opens it"
	if [ "$(hex_at "$1" 5120 4)" = 1020f5f2 ]; then
		zero_at "$1" 7321 544 || die "$2: f2fs naming further devices in its second superblock: refused before any tool opens it"
	fi
}

regular() { # regular <file>: a regular file, not a symlink
	[ -f "$1" ] && [ ! -L "$1" ] || die "$1: not a regular file"
}

# the digest of the one entry of checksum file $1, which must name exactly $2
# ("<sha256>  <name>" or "<sha256> *<name>"; an escaped name is refused)
manifest_digest() { # manifest_digest <file> <name>
	[ "$(wc -l < "$1")" = 1 ] || return 1
	line=$(cat -- "$1")
	d=$(printf '%s' "$line" | cut -c1-64)
	rest=$(printf '%s' "$line" | cut -c65-)
	[ "${#d}" = 64 ] || return 1
	case "$d" in *[!0-9a-f]*) return 1 ;; esac
	[ "$rest" = "  $2" ] || [ "$rest" = " *$2" ] || return 1
	echo "$d"
}

# a checksum file written next to $1, never over an existing name
seal() { # seal <file> <digest>
	t=$(mktemp -- "$1.sha256.XXXXXX")
	printf '%s  %s\n' "$2" "$(basename -- "$1")" > "$t"
	if ! ln -T -- "$t" "$1.sha256" 2>/dev/null; then
		rm -f -- "$t"
		die "$1.sha256 exists: not replacing it"
	fi
	rm -f -- "$t"
}

# $1 is a sealed userdata backup: all of userdata, matching BACKUP.sha256.
# Sets BK_SUM.
backup_sealed() { # backup_sealed <file>
	regular "$1"
	sz=$(stat -c %s -- "$1")
	[ "$sz" = "$UD_BYTES" ] || die "$1 is $sz bytes; a userdata backup is $UD_BYTES"
	[ -f "$1.sha256" ] && [ ! -L "$1.sha256" ] || die "$1.sha256 missing: seal the backup first (migrate-to-ext4.sh seal-backup)"
	BK_SUM=$(manifest_digest "$1.sha256" "$(basename -- "$1")") ||
		die "$1.sha256: not exactly one entry for $(basename -- "$1")"
	[ "$(sha256sum < "$1" | cut -c1-64)" = "$BK_SUM" ] || die "$1 does not match $1.sha256: not the backup that was sealed"
}

# Rename $1 to $2, failing if anything at all exists at $2 (renameat2
# RENAME_NOREPLACE): both files of a staged directory appear at once.
publish() { # publish <staged dir> <new name>
	python3 -I -c '
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
if libc.renameat2(-100, os.fsencode(sys.argv[1]), -100, os.fsencode(sys.argv[2]), 1) != 0:
    sys.exit("migrate-to-ext4: %s: %s" % (sys.argv[2], os.strerror(ctypes.get_errno())))
' "$1" "$2"
}

# the read-only checks of a prepared image (<dir>/<name>, the sandbox seeing
# only that file, read-only); sets CK_BLOCKS CK_BS CK_FS CK_SIZE CK_INIT
check_image() {
	img=$1/$2
	regular "$img"
	sz=$(stat -c %s -- "$img")
	[ "$sz" -gt 0 ] && [ $((sz % 512)) = 0 ] || die "$img: $sz bytes is not a whole number of sectors"
	[ "$sz" -le "$UD_BYTES" ] || die "$img: file is $sz bytes, userdata only $UD_BYTES"
	[ "$(hex_at "$img" 1080 2)" = 53ef ] || die "$img: no ext4 superblock"
	[ "$(hex_at "$img" 1024 4)" != 1020f5f2 ] || die "$img: carries an f2fs signature as well: stage 3 refuses it"
	ext4_single "$img" "$img"
	log=$(sandbox_file "$img" e2fsck -f -n "$2" 2>&1) || { printf '%s\n' "$log" | tail -n 20 >&2; die "$img: e2fsck -f -n does not pass"; }
	h=$(sandbox_file "$img" dumpe2fs -h "$2" 2>/dev/null) || die "$img: dumpe2fs cannot read the superblock"
	[ "$(field "$h" 'Filesystem volume name')" = "$LABEL" ] ||
		die "$img: label is '$(field "$h" 'Filesystem volume name')', expected '$LABEL' (stage 3 boots only that)"
	[ "$(field "$h" 'Filesystem state')" = clean ] || die "$img: filesystem state is not clean"
	bs=$(field "$h" 'Block size')
	blocks=$(field "$h" 'Block count')
	[ "$blocks" -le $((UD_BYTES / bs)) ] || die "$img: filesystem is $blocks blocks of $bs bytes, userdata only $((UD_BYTES / bs))"
	fs=$((blocks * bs))
	[ "$sz" -ge "$fs" ] || die "$img: file ($sz bytes) is shorter than its filesystem ($fs bytes)"
	[ $((fs / 1048576)) -ge "$MIN_MIB" ] || die "$img: filesystem is only $((fs / 1048576)) MiB, stage 3 needs $MIN_MIB"
	rc=$(sandbox_file "$img" python3 -I - "$2" < "$here/rootcheck.py") || die "$img: not bootable as the direct root (see above)"
	CK_INIT=$(printf '%s\n' "$rc" | tr '\n' ' ')
	CK_BLOCKS=$blocks
	CK_BS=$bs
	CK_FS=$fs
	CK_SIZE=$sz
}

# /debian.img out of a sealed raw f2fs userdata backup, into $2
extract() {
	src=$1
	dst=$2
	work=$3
	backup_sealed "$src"
	f2fs_single "$src" "$src"
	[ "$(hex_at "$src" 1080 2)" != 53ef ] || die "$src carries an ext4 signature as well: not a plain f2fs backup"
	say "working copy of the backup (the backup itself is only read)"
	cp --reflink=auto --sparse=always -- "$src" "$work/userdata.f2fs"
	[ "$(sha256sum < "$work/userdata.f2fs" | cut -c1-64)" = "$BK_SUM" ] || die "the copy of $src does not match its seal"
	f2fs_single "$work/userdata.f2fs" "the copy of $src"
	say "fsck.f2fs --dry-run -f"
	if ! f2fs "$work" 'ft fsck.f2fs --dry-run -f -t userdata.f2fs' > "$work/fsck.log" 2>&1; then
		tail -n 20 "$work/fsck.log" >&2
		die "fsck.f2fs does not pass on $src"
	fi
	! grep -q '\[Fail\]' "$work/fsck.log" || { grep '\[Fail\]' "$work/fsck.log" >&2; die "fsck.f2fs reports failures on $src"; }
	cpst=$(sed -n 's/^Info: checkpoint state = [0-9a-f]* : *//p' "$work/fsck.log" | head -n 1)
	case " $cpst " in
	*" unmount "*) ;;
	*) die "the f2fs checkpoint of $src is '$cpst', not a clean unmount: power Debian off with 'systemctl poweroff' (it unmounts userdata) and back it up again" ;;
	esac
	ino=$(sed -n 's/^|-- debian\.img <ino = \(0x[0-9a-f]*\)>.*/\1/p' "$work/fsck.log")
	[ -n "$ino" ] || die "no /debian.img in the f2fs of $src"
	say "extracting /debian.img (inode $ino; checkpoint: $cpst)"
	mkdir "$work/dump"
	# shellcheck disable=SC2016
	f2fs "$work" 'cd dump && echo Y | ft dump.f2fs -i "$1" ../userdata.f2fs' "$ino" > "$work/dump.log" 2>&1 ||
		{ tail -n 5 "$work/dump.log" >&2; die "dump.f2fs failed"; }
	[ -f "$work/dump/lost_found/debian.img" ] || die "dump.f2fs wrote no debian.img"
	rm -f -- "$work/userdata.f2fs"
	mv -- "$work/dump/lost_found/debian.img" "$dst"
}

seal_backup() {
	f=$(abspath "$1")
	mtk_path "$f"
	case "$(basename -- "$f")" in
	*\\*) die "$f: a name with a backslash: refused" ;;
	esac
	regular "$f"
	sz=$(stat -c %s -- "$f")
	[ "$sz" = "$UD_BYTES" ] || die "$f is $sz bytes, not all of userdata ($UD_BYTES): read the whole partition"
	f2fs_single "$f" "$f"
	[ "$(hex_at "$f" 1080 2)" != 53ef ] || die "$f carries an ext4 signature as well: not a plain f2fs userdata"
	[ ! -e "$f.sha256" ] && [ ! -L "$f.sha256" ] || die "$f.sha256 exists: not replacing it"
	s=$(sha256sum < "$f") || die "cannot read $f to hash it: nothing sealed"
	s=${s%% *}
	case "$s" in '' | *[!0-9a-f]*) die "sha256sum gave '$s' for $f: nothing sealed" ;; esac
	[ "${#s}" = 64 ] || die "sha256sum gave '$s' for $f: nothing sealed"
	seal "$f" "$s"
	echo "sealed: $f ($UD_BYTES bytes, sha256 $s); keep it and $f.sha256 until the cutover is done"
}

prepare() {
	from=''
	kind=''
	out=''
	size=full
	while [ $# -gt 0 ]; do
		case "$1" in
		--from-userdata | --from-image)
			[ -z "$kind" ] || die "give one of --from-userdata and --from-image"
			[ $# -ge 2 ] || usage
			kind=${1#--from-}
			from=$2
			shift 2
			;;
		--out) [ $# -ge 2 ] || usage; out=$2; shift 2 ;;
		--size) [ $# -ge 2 ] || usage; size=$2; shift 2 ;;
		*) usage ;;
		esac
	done
	[ -n "$kind" ] && [ -n "$out" ] || usage
	case "$size" in full | keep) ;; *) die "--size is full or keep" ;; esac
	from=$(abspath "$from")
	out=$(abspath "$out")
	mtk_path "$out"
	regular "$from"
	[ ! -e "$out" ] && [ ! -L "$out" ] || die "$out exists: not replacing it"
	need_tools
	work=$(mktemp -d "$(dirname -- "$out")/.migrate-ext4.XXXXXX")
	trap 'rm -rf -- "${work:?}"' EXIT
	trap 'exit 130' INT TERM
	mkdir "$work/pub"
	tmp=$work/pub/$IMG_NAME
	if [ "$kind" = userdata ]; then
		extract "$from" "$tmp" "$work"
	else
		ext4_single "$from" "$from"
		say "copying $from"
		cp --reflink=auto --sparse=always -- "$from" "$tmp"
	fi
	ext4_single "$tmp" "the root image"
	say "e2fsck -f -y (replays the journal of an unclean shutdown)"
	rc=0
	sandbox "$work" rw e2fsck -f -y "pub/$IMG_NAME" > "$work/e2fsck.log" 2>&1 || rc=$?
	[ "$rc" -le 1 ] || { tail -n 20 "$work/e2fsck.log" >&2; die "e2fsck -f -y exit $rc"; }
	[ "$rc" = 0 ] || say "e2fsck corrected something (exit 1); the checks below must pass on top"
	ext4_single "$tmp" "the root image after e2fsck"
	h=$(sandbox "$work" ro dumpe2fs -h "pub/$IMG_NAME" 2>/dev/null) || die "dumpe2fs cannot read the root image"
	bs=$(field "$h" 'Block size')
	[ "$(field "$h" 'Block count')" -le $((UD_BYTES / bs)) ] ||
		die "the root filesystem is larger than userdata ($UD_BYTES bytes): shrink it first (resize2fs)"
	if [ "$size" = full ]; then
		nb=$((UD_BYTES / bs))
		say "resize2fs to $nb blocks of $bs bytes (all of userdata)"
		truncate -s $((nb * bs)) -- "$tmp"
		sandbox "$work" rw resize2fs "pub/$IMG_NAME" "$nb" > "$work/resize.log" 2>&1 || { cat "$work/resize.log" >&2; die "resize2fs failed"; }
		ext4_single "$tmp" "the root image after resize2fs"
		rc=0
		sandbox "$work" rw e2fsck -f -y "pub/$IMG_NAME" > "$work/e2fsck2.log" 2>&1 || rc=$?
		[ "$rc" -le 1 ] || { tail -n 20 "$work/e2fsck2.log" >&2; die "e2fsck -f -y after resize2fs exit $rc"; }
		ext4_single "$tmp" "the root image after the second e2fsck"
		h=$(sandbox "$work" ro dumpe2fs -h "pub/$IMG_NAME" 2>/dev/null) || die "dumpe2fs cannot read the root image after resize2fs"
		got=$(field "$h" 'Block count')
		[ "$got" = "$nb" ] ||
			die "resize2fs made the filesystem $got blocks, not the $nb of all of userdata (it leaves out a last block group too small for its own metadata): use --size keep"
	fi
	say "checks"
	check_image "$work/pub" "$IMG_NAME"
	(cd "$work/pub" && sha256sum -- "$IMG_NAME") > "$work/pub/$SUM_NAME"
	publish "$work/pub" "$out" || die "cannot publish $out (does it exist now?): nothing published"
	(cd "$out" && sha256sum -c --quiet -- "$SUM_NAME") || die "$out/$IMG_NAME does not match its checksum after publishing"
	say "ready: $out"
	echo "    $IMG_NAME: label $LABEL, $CK_BLOCKS blocks of $CK_BS bytes = $CK_FS bytes (userdata: $UD_BYTES), file $CK_SIZE bytes"
	echo "    $CK_INIT"
	echo "    sha256 $(cut -c1-64 "$out/$SUM_NAME")"
	img=$out/$IMG_NAME
	rb=$out/$RB_NAME
	cat <<EOF
Next, from the mtkclient checkout's directory (device in Preloader/BROM,
Debian powered off); each step runs only if the one before succeeded, and
boot only after verify-readback printed ok:
    test ! -e $(q "$rb") && test ! -L $(q "$rb") &&
    (cd $(q "$out") && sha256sum -c -- $SUM_NAME) &&
    sudo ./venv/bin/python mtkclient/mtk.py w userdata $(q "$img") &&
    sudo ./venv/bin/python mtkclient/mtk.py r userdata $(q "$rb") &&
    $(q "$here/migrate-to-ext4.sh") verify-readback $(q "$out")
EOF
	[ "$size" = full ] || echo "After the first direct boot, grow it to all of userdata:  sudo solis-grow-root"
}

verify_readback() {
	dir=$(abspath "$1")
	img=$dir/$IMG_NAME
	sums=$dir/$SUM_NAME
	rb=$(abspath "${2:-$dir/$RB_NAME}")
	regular "$img"
	regular "$sums"
	regular "$rb"
	[ "$(stat -c %d:%i -- "$img")" != "$(stat -c %d:%i -- "$rb")" ] || die "$rb is the image itself, not a read-back"
	n=$(stat -c %s -- "$img")
	[ "$n" -gt 0 ] && [ "$n" -le "$UD_BYTES" ] && [ $((n % 512)) = 0 ] ||
		die "$img is $n bytes: not an image of at most all of userdata in whole sectors"
	m=$(stat -c %s -- "$rb")
	[ "$m" = "$UD_BYTES" ] || die "$rb is $m bytes, not all of userdata ($UD_BYTES): read the whole partition back"
	want=$(manifest_digest "$sums" "$IMG_NAME") || die "$sums: not exactly one entry for $IMG_NAME"
	a=$(sha256sum < "$img" | cut -c1-64)
	[ "$a" = "$want" ] || die "$img no longer matches $sums"
	b=$(head -c "$n" < "$rb" | sha256sum | cut -c1-64)
	[ "$a" = "$b" ] || die "the first $n bytes of $rb ($b) differ from $img ($a): do not boot, write it again"
	echo "ok: userdata starts with $img, byte for byte ($n bytes, sha256 $a)"
}

verify_restore() {
	bk=$(abspath "$1")
	rb=$(abspath "$2")
	backup_sealed "$bk"
	regular "$rb"
	[ "$(stat -c %d:%i -- "$bk")" != "$(stat -c %d:%i -- "$rb")" ] || die "$rb is the backup itself, not a read-back"
	m=$(stat -c %s -- "$rb")
	[ "$m" = "$UD_BYTES" ] || die "$rb is $m bytes, not all of userdata ($UD_BYTES): read the whole partition back"
	b=$(sha256sum < "$rb" | cut -c1-64)
	[ "$b" = "$BK_SUM" ] || die "$rb ($b) differs from the backup $bk ($BK_SUM): userdata is NOT restored, write it again"
	echo "ok: userdata is the backup again, byte for byte ($UD_BYTES bytes, sha256 $BK_SUM)"
}

case "${1:-}" in
seal-backup)
	[ $# = 2 ] || usage
	seal_backup "$2"
	;;
prepare)
	shift
	prepare "$@"
	;;
check)
	[ $# = 2 ] || usage
	need_tools
	ci=$(abspath "$2")
	check_image "$(dirname -- "$ci")" "$(basename -- "$ci")"
	echo "ok: $LABEL, $CK_BLOCKS blocks of $CK_BS bytes = $CK_FS bytes, fits userdata ($UD_BYTES); $CK_INIT"
	;;
verify-readback)
	[ $# = 2 ] || [ $# = 3 ] || usage
	verify_readback "$2" "${3:-}"
	;;
verify-restore)
	[ $# = 3 ] || usage
	verify_restore "$2" "$3"
	;;
*) usage ;;
esac
