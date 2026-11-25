#!/bin/sh
# Build out/debian/helper-amd64: a native Debian trixie tree (same pinned
# snapshot as the target) holding the tools the host lacks for the offline
# tests: qemu-system-arm, f2fs-tools, gdisk.  Entered with ../ns.sh chroot;
# nothing is installed on the host and nothing needs sudo.
set -e
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../pins.sh"
out="$here/../../out/debian"
H="$out/helper-amd64"
if [ -x "$H/usr/bin/qemu-system-arm" ] && [ -x "$H/usr/sbin/mkfs.f2fs" ]; then
	echo "helper already built: $H"
	exit 0
fi
echo "$AMD64_ROOTFS_SHA256  $out/dl/trixie-amd64-rootfs.tar.gz" | sha256sum -c -
mkdir -p "$H"
"$here/../ns.sh" run tar -xzf "$out/dl/trixie-amd64-rootfs.tar.gz" -C "$H" --numeric-owner
"$here/../ns.sh" run sh -c "cat > '$H/etc/apt/sources.list.d/debian.sources'" <<SRC
Types: deb
URIs: http://snapshot.debian.org/archive/debian/$SNAPSHOT
Suites: trixie trixie-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp
Check-Valid-Until: no
SRC
"$here/../ns.sh" chroot "$H" sh -e -c '
	apt-get -q update
	apt-get -q -y --no-install-recommends install qemu-system-arm f2fs-tools gdisk e2fsprogs
	apt-get clean
'
echo "helper ready: $H"
