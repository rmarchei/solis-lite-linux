#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Offline verification suite for kernel7/debian/build-release.sh and
# kernel7/debian/format-release-notes.py:
#   1. Negative fail-closed tests (corrupt SHA256SUMS, missing .deb, wrong --rev,
#      invalid --size-mib, non-empty --out without --overwrite)
#   2. Full end-to-end build with ephemeral GPG key (passphrase-protected) +
#      gpgv verification + format-release-notes.py check
#   3. Second full build -> asserts byte-for-byte reproducibility of boot img,
#      raw ext4 img, compressed .img.zst, and SHA256SUMS
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
DEB_DIR=${1:-$K7/out/deb}

[ -d "$DEB_DIR" ] && [ -f "$DEB_DIR/SHA256SUMS" ] || {
	echo "test-release: missing built .deb directory: $DEB_DIR (run kernel7/deb-kernel/build-deb.sh first)" >&2
	exit 1
}

WORK=$(mktemp -d "${TMPDIR:-/tmp}/solis-test-release.XXXXXX")
# shellcheck disable=SC2329
cleanup() {
	if [ -d "$WORK/gnupg" ]; then
		GNUPGHOME="$WORK/gnupg" gpgconf --kill all 2>/dev/null || true
	fi
	rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT

fail=0
ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }

expect_fail() {
	desc=$1
	shift
	if "$@" >"$WORK/last.out" 2>&1; then
		bad "$desc (unexpectedly succeeded)"
	else
		ok "$desc"
	fi
}

echo "== 1. Negative fail-closed tests"
cp -a "$DEB_DIR" "$WORK/debs-corrupt"
sed -i '1s/^0/1/; t; 1s/^./0/' "$WORK/debs-corrupt/SHA256SUMS"
expect_fail "corrupt SHA256SUMS refused" \
	"$HERE/build-release.sh" --deb-dir "$WORK/debs-corrupt" --out "$WORK/out-corrupt"

cp -a "$DEB_DIR" "$WORK/debs-missing"
rm -f "$WORK/debs-missing"/solis-system_*.deb
(cd "$WORK/debs-missing" && sha256sum ./*.deb | sed 's| \./| |' | LC_ALL=C sort > SHA256SUMS)
expect_fail "missing .deb refused" \
	"$HERE/build-release.sh" --deb-dir "$WORK/debs-missing" --out "$WORK/out-missing"

expect_fail "mismatched --rev refused" \
	"$HERE/build-release.sh" --deb-dir "$DEB_DIR" --out "$WORK/out-rev" --rev 999

expect_fail "--size-mib below minimum refused" \
	"$HERE/build-release.sh" --deb-dir "$DEB_DIR" --out "$WORK/out-small" --size-mib 512

expect_fail "--size-mib above userdata refused" \
	"$HERE/build-release.sh" --deb-dir "$DEB_DIR" --out "$WORK/out-big" --size-mib 5512

mkdir -p "$WORK/out-nonempty"
: > "$WORK/out-nonempty/stale"
expect_fail "non-empty --out without --overwrite refused" \
	"$HERE/build-release.sh" --deb-dir "$DEB_DIR" --out "$WORK/out-nonempty"

echo "== 2. Ephemeral GPG key + full signed build #1"
export GNUPGHOME="$WORK/gnupg"
install -d -m 700 "$GNUPGHOME"
gpg --batch --passphrase "test-passphrase" --quick-generate-key \
	"Solis Test Release Key" ed25519 sign 1y >/dev/null 2>&1
FPR=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1 == "fpr" { print $10; exit }')
gpg --batch --export --export-options export-minimal "$FPR" > "$WORK/test-keyring.pgp"

SOLIS_APT_GPG_PASSPHRASE="test-passphrase" \
	"$HERE/build-release.sh" \
	--deb-dir "$DEB_DIR" \
	--out "$WORK/rel1" \
	--zstd-level 3 \
	--keep-raw "$WORK/raw1.img" \
	--gpg-key "$FPR" \
	--gpg-keyring "$WORK/test-keyring.pgp"

if gpgv --keyring "$WORK/test-keyring.pgp" "$WORK/rel1/SHA256SUMS.asc" "$WORK/rel1/SHA256SUMS" >/dev/null 2>&1; then
	ok "SHA256SUMS.asc verifies with gpgv"
else
	bad "SHA256SUMS.asc failed gpgv verification"
fi

if (cd "$WORK/rel1" && sha256sum --strict -c SHA256SUMS >/dev/null 2>&1); then
	ok "SHA256SUMS verifies all 4 release assets"
else
	bad "SHA256SUMS failed strict check"
fi

if [ "$(wc -l < "$WORK/rel1/SHA256SUMS")" = 4 ]; then
	ok "SHA256SUMS lists exactly 4 assets (boot + rootfs.zst + debs.tar + keyring)"
else
	bad "unexpected SHA256SUMS line count: $(wc -l < "$WORK/rel1/SHA256SUMS")"
fi

if ! grep -q '~' "$WORK/rel1/SHA256SUMS"; then
	ok "no tilde characters in GitHub Release asset filenames"
else
	bad "tilde character found in SHA256SUMS asset names"
fi

mkdir -p "$WORK/debs-untar"
tar -xf "$WORK/rel1"/solis-debs-r*.tar -C "$WORK/debs-untar"
if (cd "$WORK/debs-untar" && sha256sum --strict -c SHA256SUMS >/dev/null 2>&1); then
	ok "solis-debs tarball unpacks and verifies all 4 .deb packages"
else
	bad "solis-debs tarball internal SHA256SUMS check failed"
fi

echo "== 3. Release notes rendering check"
python3 "$HERE/format-release-notes.py" --meta "$WORK/rel1/RELEASE_META" --tag r26 > "$WORK/notes.md"
if grep -q './install.sh --tag r26' "$WORK/notes.md" &&
	grep -q '^\./backup\.sh ' "$WORK/notes.md" &&
	grep -q 'gpgv --keyring ./solis-archive-keyring.pgp SHA256SUMS.asc SHA256SUMS' "$WORK/notes.md" &&
	grep -q 'cmp -n ' "$WORK/notes.md" &&
	grep -q ' --length 0x' "$WORK/notes.md" &&
	grep -q '`solis setup`' "$WORK/notes.md" &&
	! grep -q -- '--ignore-missing' "$WORK/notes.md" &&
	python3 -c 'import sys; s=open(sys.argv[1]).read(); assert "\u2014" not in s and "\u2013" not in s' "$WORK/notes.md"; then
	ok "format-release-notes.py rendered valid Markdown with installer, fail-fast manual fallback, and solis setup"
else
	bad "format-release-notes.py output missing expected sections"
fi

echo "== 4. Full build #2 (reproducibility + --overwrite check)"
mkdir -p "$WORK/rel2"
: > "$WORK/rel2/stale-file"
"$HERE/build-release.sh" \
	--deb-dir "$DEB_DIR" \
	--out "$WORK/rel2" \
	--overwrite \
	--zstd-level 3 \
	--keep-raw "$WORK/raw2.img"

if [ ! -e "$WORK/rel2/stale-file" ]; then
	ok "--overwrite removed stale files cleanly"
else
	bad "--overwrite left stale file behind"
fi

if cmp -s "$WORK/raw1.img" "$WORK/raw2.img"; then
	ok "uncompressed ext4 rootfs image is byte-for-byte reproducible"
else
	bad "uncompressed ext4 rootfs image differed between runs"
fi

if cmp -s "$WORK/rel1/SHA256SUMS" "$WORK/rel2/SHA256SUMS"; then
	ok "SHA256SUMS (boot img + .img.zst + keyring + 4 debs tarball) is byte-for-byte reproducible"
else
	bad "SHA256SUMS differed between runs"
	diff -u "$WORK/rel1/SHA256SUMS" "$WORK/rel2/SHA256SUMS" || true
fi

if cmp -s "$WORK/rel1/RELEASE_META" "$WORK/rel2/RELEASE_META"; then
	ok "RELEASE_META is byte-for-byte reproducible"
else
	bad "RELEASE_META differed between runs"
	diff -u "$WORK/rel1/RELEASE_META" "$WORK/rel2/RELEASE_META" || true
fi

# Relative --out path (as documented in docs/building.md) must work identically
ABS_DEB_DIR=$(cd "$DEB_DIR" && pwd)
(
	cd "$WORK"
	"$HERE/build-release.sh" \
		--deb-dir "$ABS_DEB_DIR" \
		--out "./rel-relative" \
		--overwrite \
		--zstd-level 3
) >/dev/null
if cmp -s "$WORK/rel1/SHA256SUMS" "$WORK/rel-relative/SHA256SUMS"; then
	ok "build-release.sh handles relative --out path identically"
else
	bad "build-release.sh relative --out differed from absolute --out"
fi

# Rendered manual fallback block must abort BEFORE any write on bad GPT,
# and abort BEFORE boot/userdata/reset on a failed or silent-exit-0 write!
python3 "$HERE/format-release-notes.py" --meta "$WORK/rel1/RELEASE_META" --tag "r26" > "$WORK/notes.md"
python3 - "$WORK/notes.md" "$WORK/manual-flash.sh" <<'PY'
import re, sys
text = open(sys.argv[1], "r", encoding="utf-8").read()
blocks = re.findall(r"```bash\n(.*?)```", text, re.S)
flash_blocks = [b for b in blocks if "w recovery" in b and "reset" in b]
assert len(flash_blocks) == 1, f"expected 1 manual flash block, found {len(flash_blocks)}"
open(sys.argv[2], "w", encoding="utf-8").write(flash_blocks[0])
PY
mkdir -p "$WORK/man-test"
cp "$WORK/rel1"/solis-boot-*.img "$WORK/man-test/"
cp "$WORK/raw1.img" "$WORK/man-test/$(basename "$(ls "$WORK/rel1"/solis-debian-*.img.zst)" .zst)"
cat > "$WORK/man-test/stub-mtk" <<'SH'
#!/bin/sh
echo "$*" >> "$MAN_LOG"
case "$1" in
printgpt)
	if [ "$MAN_FAULT" = "bad_gpt" ]; then
		echo "other_part: Offset 0x0000000000008000, Length 0x0000000000100000, Flags 0x0"
		exit 0
	fi
	for i in $(seq 1 31); do
		printf 'part%02d: Offset 0x%016x, Length 0x0000000000100000, Flags 0x0\n' "$i" $((i * 0x100000))
	done
	echo "recovery: Offset 0x0000000000108000, Length 0x0000000001800000, Flags 0x0"
	echo "boot: Offset 0x0000000010e20000, Length 0x0000000001800000, Flags 0x0"
	echo "userdata: Offset 0x0000000078800000, Length 0x00000001587fbe00, Flags 0x0"
	exit 0 ;;
w)
	# Simulate pinned mtkclient returning exit 0 on failed write
	exit 0 ;;
r)
	# Return all-zeros readback (mismatches written image!)
	dd if=/dev/zero of="$3" bs=1024 count=4 2>/dev/null
	exit 0 ;;
reset)
	exit 0 ;;
esac
SH
chmod 755 "$WORK/man-test/stub-mtk"
sed 's|^MTK=.*|MTK=("$WORK/man-test/stub-mtk")|' "$WORK/manual-flash.sh" > "$WORK/man-test/run.sh"

# Test A: unrecognized GPT -> non-zero exit, ZERO writes, ZERO reset
rm -f "$WORK/man-a.log"
rc=0
(cd "$WORK/man-test" && WORK="$WORK" MAN_LOG="$WORK/man-a.log" MAN_FAULT="bad_gpt" bash ./run.sh >/dev/null 2>&1) || rc=$?
if [ "$rc" -ne 0 ] && [ -f "$WORK/man-a.log" ] && ! grep -q '^w ' "$WORK/man-a.log" && ! grep -q '^reset' "$WORK/man-a.log"; then
	ok "rendered manual fallback aborts on unrecognized GPT with ZERO writes and ZERO reset"
else
	bad "rendered manual fallback failed bad-GPT test (rc=$rc log=$(cat "$WORK/man-a.log" 2>/dev/null || true))"
fi

# Test B: valid GPT + silent exit-0 failed recovery write -> cmp catches mismatch, ZERO w boot, ZERO w userdata, ZERO reset
rm -f "$WORK/man-b.log"
rc=0
(cd "$WORK/man-test" && WORK="$WORK" MAN_LOG="$WORK/man-b.log" MAN_FAULT="silent_fail" bash ./run.sh >/dev/null 2>&1) || rc=$?
if [ "$rc" -ne 0 ] && [ -f "$WORK/man-b.log" ] && grep -q '^w recovery ' "$WORK/man-b.log" &&
	! grep -q '^w boot ' "$WORK/man-b.log" && ! grep -q '^w userdata ' "$WORK/man-b.log" && ! grep -q '^reset' "$WORK/man-b.log"; then
	ok "rendered manual fallback catches silent exit-0 failed recovery write and aborts BEFORE boot/userdata/reset"
else
	bad "rendered manual fallback failed write-error test (rc=$rc log=$(cat "$WORK/man-b.log" 2>/dev/null || true))"
fi

[ "$fail" = 0 ] && echo "ALL RELEASE TESTS PASSED" || echo "SOME RELEASE TESTS FAILED"
exit "$fail"
