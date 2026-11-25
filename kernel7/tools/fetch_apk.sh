#!/bin/sh
# fetch_apk.sh <target-dir> <package>...
# Download Alpine packages (the version the signed index in dl/alpine-index
# names), verify each against that index with apk_verify.py, and unpack their
# files into <target-dir>.  Dependencies are not resolved: name them.
set -e
. "$(dirname "$0")/../env.sh"
MIRROR=${ALPINE_MIRROR:-https://dl-cdn.alpinelinux.org/alpine/v3.24/main/armv7}
IDX="$K7/dl/alpine-index/APKINDEX"
dest=$1
shift
mkdir -p "$dest" "$K7/dl/apk"
for pkg in "$@"; do
	ver=$(awk -v p="$pkg" 'BEGIN { RS = ""; FS = "\n" }
		{ n = ""; v = ""; for (i = 1; i <= NF; i++) { if ($i ~ /^P:/) n = substr($i, 3); if ($i ~ /^V:/) v = substr($i, 3) }
		  if (n == p) { print v; exit } }' "$IDX")
	[ -n "$ver" ] || { echo "$pkg: not in the index" >&2; exit 1; }
	f="$K7/dl/apk/$pkg-$ver.apk"
	[ -s "$f" ] || curl -fsSL --retry 3 -o "$f" "$MIRROR/$pkg-$ver.apk"
	python3 "$K7/tools/apk_verify.py" apk "$f" "$IDX" "$pkg"
	tar -xzf "$f" -C "$dest" --exclude='.PKGINFO' --exclude='.SIGN.*' \
		--exclude='.pre-*' --exclude='.post-*' --exclude='.trigger' 2>/dev/null
	echo "$pkg $ver $(sha256sum "$f" | cut -d' ' -f1)"
done
