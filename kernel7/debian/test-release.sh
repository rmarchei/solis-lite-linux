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
sed -i '1s/^./0/' "$WORK/debs-corrupt/SHA256SUMS"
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
	ok "solis-debs tarball unpacks and verifies all 5 .deb packages"
else
	bad "solis-debs tarball internal SHA256SUMS check failed"
fi

echo "== 3. Release notes rendering check"
python3 "$HERE/format-release-notes.py" --meta "$WORK/rel1/RELEASE_META" --tag r25 > "$WORK/notes.md"
if grep -q 'gpgv --keyring ./solis-archive-keyring.pgp SHA256SUMS.asc SHA256SUMS' "$WORK/notes.md" &&
	grep -q 'mtk.py w recovery solis-boot-' "$WORK/notes.md" &&
	grep -q 'mtk.py w boot solis-boot-' "$WORK/notes.md" &&
	grep -q 'mtk.py w userdata solis-debian-13-armhf-' "$WORK/notes.md" &&
	grep -q 'unplug USB for ~2 s and hold Power ~3 s' "$WORK/notes.md" &&
	grep -q 'sudo solis-grow-root' "$WORK/notes.md" &&
	python3 -c 'import sys; s=open(sys.argv[1]).read(); assert "\u2014" not in s and "\u2013" not in s' "$WORK/notes.md"; then
	ok "format-release-notes.py rendered valid Markdown with verify/flash/grow steps"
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
	ok "SHA256SUMS (boot img + .img.zst + keyring + 5 debs) is byte-for-byte reproducible"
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

[ "$fail" = 0 ] && echo "ALL RELEASE TESTS PASSED" || echo "SOME RELEASE TESTS FAILED"
exit "$fail"
