#!/system/bin/sh
# install-debian.sh <source> <sha256> <bytes> <kbytes> <512-byte blocks>
#
# Runs under rooted stock Android (mksh + toybox).  Installs the Debian image as
# /data/debian.img without ever leaving a half-written or wrong file under that
# name:
#   1. check free space on /data;
#   2. write the image to /data/.debian.img.tmp - from <source>, which is the
#      image itself or its .gz - with every block allocated;
#   3. verify the staged file: exact size, fully allocated, sha256;
#   4. only then rename it to /data/debian.img (same filesystem: atomic) and sync.
# On any failure the staged file is removed and an existing /data/debian.img is
# left exactly as it was.
#
# <bytes>, <kbytes> and <blocks> all describe the uncompressed image; the caller
# computes them because this shell's arithmetic is 32-bit and the image is 3 GiB.
# The byte count is only ever compared as a string here.
SRC=$1
WANT_SHA=$2
WANT_BYTES=$3
WANT_KB=$4
WANT_BLOCKS=$5
EXTENTS_CHECK=${6:-}
DATA=${SOLIS_DATA_DIR:-/data}
TMP=$DATA/.debian.img.tmp
DST=$DATA/debian.img
STATUS_FILE=${SOLIS_INSTALL_STATUS:-/data/local/tmp/install-debian.status}
# room left on /data for Android after the image is in place
MARGIN_KB=262144

say() { echo "install-debian: $*"; }
write_status() {
	printf '%s\n' "$*" > "$STATUS_FILE" || return 1
	sync
}
fail() {
	echo "install-debian: FAILED: $*" >&2
	write_status "FAILED $*" || true
	rm -f "$TMP"
	exit 1
}

[ $# -eq 5 ] || [ $# -eq 6 ] || { echo "usage: install-debian.sh <image|image.gz> <sha256> <bytes> <kbytes> <512-byte blocks> [extents-checker]" >&2; exit 2; }
write_status "RUNNING $WANT_SHA $WANT_BYTES" || fail "cannot write status file $STATUS_FILE"
case "$WANT_SHA" in
*[!0-9a-f]* | '') fail "'$WANT_SHA' is not a sha256" ;;
esac
[ ${#WANT_SHA} = 64 ] || fail "'$WANT_SHA' is not a sha256"
for n in "$WANT_BYTES" "$WANT_KB" "$WANT_BLOCKS"; do
	case "$n" in
	*[!0-9]* | '') fail "'$n' is not a number" ;;
	esac
done
[ "$(id -u)" = 0 ] || fail "must run as root"
[ -f "$SRC" ] || fail "no such file: $SRC"
[ -d "$DATA" ] || fail "no $DATA"

# 1. free space (df -k: Filesystem 1K-blocks Used Available Use% Mounted-on).
# A staged file left over from an earlier attempt does not count as used.
rm -f "$TMP"
sync
set -- $(df -k "$DATA" | tail -n 1)
avail_kb=$4
case "$avail_kb" in
*[!0-9]* | '') fail "cannot read the free space of $DATA ('$avail_kb')" ;;
esac
[ "$avail_kb" -ge $((WANT_KB + MARGIN_KB)) ] ||
	fail "$DATA has $avail_kb KiB free, the image needs $WANT_KB KiB plus $MARGIN_KB KiB to spare"
say "$DATA: $avail_kb KiB free, image $WANT_KB KiB"

# 2. stage.  Writing through a pipe or cat stores every block, zeros included:
# the file must not have holes (stage 3 refuses a sparse image).
say "staging image to $TMP ..."
case "$SRC" in
*.gz)
	if command -v gzip > /dev/null 2>&1; then
		gzip -dc "$SRC" > "$TMP" || fail "gzip -dc $SRC"
	elif command -v zcat > /dev/null 2>&1; then
		zcat "$SRC" > "$TMP" || fail "zcat $SRC"
	else
		fail "no gzip or zcat here: push the uncompressed image instead"
	fi
	;;
*)
	cat "$SRC" > "$TMP" || fail "copying $SRC"
	;;
esac
say "syncing staged file ..."
sync

# 3. verify what is on the filesystem now
size=$(stat -c %s "$TMP") || fail "stat $TMP"
[ "$size" = "$WANT_BYTES" ] || fail "staged file is $size bytes, expected $WANT_BYTES"
blocks=$(stat -c %b "$TMP")
bsize=$(stat -c %B "$TMP")
case "$blocks$bsize" in
*[!0-9]* | '') fail "cannot read the allocation of $TMP" ;;
esac
[ "$bsize" = 512 ] || fail "unexpected block unit $bsize from stat"
[ "$blocks" -ge "$WANT_BLOCKS" ] ||
	fail "staged file is not fully allocated ($blocks of $WANT_BLOCKS blocks): it has holes"
if [ -n "$EXTENTS_CHECK" ]; then
	[ -x "$EXTENTS_CHECK" ] || fail "extent checker $EXTENTS_CHECK is not executable"
	say "verifying full extent coverage (FIEMAP) ..."
	ext_out=$("$EXTENTS_CHECK" "$TMP" "$WANT_BYTES" 2>&1) || fail "extent check failed: $ext_out"
	say "extents: $ext_out"
fi
say "computing sha256 of staged file ..."
set -- $(sha256sum "$TMP")
[ "$1" = "$WANT_SHA" ] || fail "sha256 of the staged file is $1, expected $WANT_SHA"
say "staged file verified: $size bytes, $blocks blocks allocated, sha256 ok"

# 4. take over
chown 0:0 "$TMP" && chmod 600 "$TMP" || fail "chown/chmod"
mv -f "$TMP" "$DST" || fail "rename to $DST"
sync
say "verifying final $DST sha256 ..."
set -- $(sha256sum "$DST")
[ "$1" = "$WANT_SHA" ] || { write_status "FAILED post-rename digest mismatch" || true; echo "install-debian: FAILED: $DST does not verify after the rename" >&2; exit 1; }
write_status "OK $WANT_SHA $size" || { echo "install-debian: FAILED: cannot write durable status file $STATUS_FILE" >&2; exit 1; }
say "OK: $DST installed ($size bytes, sha256 $WANT_SHA)"
