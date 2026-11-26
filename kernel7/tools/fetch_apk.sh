#!/bin/sh
# fetch_apk.sh <target-dir> <package>...
# Download pinned Alpine v3.24/main/armv7 packages listed in tools/apk.lock,
# verify each archive against its pinned SHA-256 checksum, and unpack under
# umask 022 without copying archive owner/permissions.
set -eu
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"
MIRROR=${ALPINE_MIRROR:-https://dl-cdn.alpinelinux.org/alpine/v3.24/main/armv7}
LOCK="$K7/tools/apk.lock"
dest=$1
shift
mkdir -p "$dest" "$K7/dl/apk"
for pkg in "$@"; do
	line=$(awk -v p="$pkg" '$1 == p && $1 !~ /^#/ { print $2, $3; exit }' "$LOCK")
	ver=${line%% *}
	want=${line#* }
	[ -n "$ver" ] && [ "${#want}" -eq 64 ] || { echo "$pkg: invalid or missing pin in $LOCK" >&2; exit 1; }
	f="$K7/dl/apk/$pkg-$ver.apk"
	if [ ! -s "$f" ]; then
		curl -fsSL --retry 3 -o "$f.tmp" "$MIRROR/$pkg-$ver.apk"
		mv -f "$f.tmp" "$f"
	fi
	printf '%s  %s\n' "$want" "$f" | sha256sum -c - > /dev/null
	( umask 022; tar --warning=no-unknown-keyword -xzf "$f" -C "$dest" \
		--no-same-owner --no-same-permissions \
		--exclude='.PKGINFO' --exclude='.SIGN.*' \
		--exclude='.pre-*' --exclude='.post-*' --exclude='.trigger' )
	echo "$pkg $ver $want"
done
