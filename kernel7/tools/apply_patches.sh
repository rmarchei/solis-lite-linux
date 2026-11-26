#!/bin/sh
# Reproduce the unified kernel7 + wifi7 Linux 7.3.6 source tree from pristine
# linux-7.3.6.tar.xz using kernel7/patches/series and kernel7/patches/wifi.series,
# and verify the resulting tree hashes against kernel7/patches/TREE_SHA.
#
#   ./tools/apply_patches.sh [target_dir]
set -eu
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"

DEST=${1:-$K7/src/linux-7.3.6}
TB="$K7/dl/linux-7.3.6.tar.xz"
P="$K7/patches"

[ -f "$TB" ] || { echo "missing tarball: $TB" >&2; exit 1; }
[ ! -e "$DEST" ] || { echo "destination already exists: $DEST" >&2; exit 1; }

( cd "$P" && sha256sum -c --quiet SHA256SUMS )

parent=$(dirname "$DEST")
mkdir -p "$parent"
tmp=$(mktemp -d "$parent/.unpack.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

tar -xJf "$TB" -C "$tmp"
mv "$tmp/linux-7.3.6" "$DEST"

G="git -C $DEST"
$G init -q -b solis-mt6739
$G config user.name "solis-port"
$G config user.email "solis-port@localhost"
$G add -A
GIT_AUTHOR_DATE="2026-01-01T00:00:00Z" GIT_COMMITTER_DATE="2026-01-01T00:00:00Z" \
	$G commit -q -m "Linux 7.3.6 pristine"
$G tag v7.3.6-pristine

want_pristine=$(awk '$1=="pristine"{print $2}' "$P/TREE_SHA")
want_base=$(awk '$1=="base"{print $2}' "$P/TREE_SHA")
want_wifi=$(awk '$1=="wifi"{print $2}' "$P/TREE_SHA")

got=$($G rev-parse 'HEAD^{tree}')
[ "$got" = "$want_pristine" ] || { echo "pristine tree mismatch: $got != $want_pristine" >&2; exit 1; }

while IFS= read -r p; do
	$G am -q --3way "$P/$p"
done < "$P/series"
$G tag solis-base-r16c
got=$($G rev-parse 'HEAD^{tree}')
[ "$got" = "$want_base" ] || { echo "base tree mismatch: $got != $want_base" >&2; exit 1; }

while IFS= read -r rel; do
	$G am -q --3way "$P/$rel"
done < "$P/wifi.series"
$G tag solis-wifi-r16c
got=$($G rev-parse 'HEAD^{tree}')
[ "$got" = "$want_wifi" ] || { echo "wifi tree mismatch: $got != $want_wifi" >&2; exit 1; }

echo "OK: reproduced $DEST (base=$want_base, wifi=$want_wifi)"
