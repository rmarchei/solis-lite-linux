#!/bin/sh
# Build the reproducible Alpine 3.24.4 armv7 base initramfs tree in
# initramfs/alpine-root/ from dl/alpine-minirootfs-3.24.4-armv7.tar.gz + busybox-extras.
set -eu
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"

DEST=${1:-$K7/initramfs/alpine-root}
TB="$K7/dl/alpine-minirootfs-3.24.4-armv7.tar.gz"
[ -f "$TB" ] || { echo "missing $TB (run tools/bootstrap.sh first)" >&2; exit 1; }
( cd "$K7/dl" && grep 'alpine-minirootfs-3.24.4-armv7.tar.gz' "$K7/SOURCES.sha256" | sha256sum -c - )

rm -rf "$DEST"
install -d -m 755 "$DEST"
( umask 022; tar -xzf "$TB" -C "$DEST" --no-same-owner --no-same-permissions )
"$K7/tools/fetch_apk.sh" "$DEST" busybox-extras
echo "built $DEST"
