#!/bin/sh
# Build the Debian 13 (trixie) armhf root filesystem image for the Solis Lite.
#
#   ./build.sh            everything that is missing, then the image
#   ./build.sh base       only (re)build the package stage
#   ./build.sh image      only (re)build the image from the cached package stage
#
# Stage "base":  official Debian minbase tree (pinned by sha256, pins.sh)
#                + packages.txt from the same snapshot.debian.org timestamp,
#                installed by apt inside an unprivileged user namespace under
#                qemu-user (ns.sh).  Result: out/debian/stage-base.tar
# Stage "image": stage-base + overlay/ + configure.sh + optional opt-in SSH
#                public key(s), packed with mke2fs -d.  Result: out/debian/debian.img
#
# Nothing needs sudo and nothing is installed on the host.  Host requirements:
# util-linux (unshare with --map-auto), subuid/subgid range, qemu-arm-static
# registered in binfmt_misc with the F flag, e2fsprogs >= 1.47, curl, tar, gzip.
set -e
here=$(cd "$(dirname "$0")" && pwd)
. "$here/pins.sh"
# SOLIS_DEBIAN_OUT: build somewhere else (used to check that a second build
# from scratch gives the same image).  Keyed or firmware-embedded builds never
# overwrite the default publishable out/debian directory.
base_out=$(cd "$here/.." && pwd)/out/debian
if [ -n "${SOLIS_DEBIAN_OUT:-}" ]; then
	out=$SOLIS_DEBIAN_OUT
elif [ -n "${SOLIS_SSH_PUBKEYS:-}" ]; then
	out=$(cd "$here/.." && pwd)/out/debian-keyed
else
	out=$base_out
fi
mkdir -p "$out"
ns="$here/ns.sh"
R="$out/rootfs"
IMG_SIZE_MIB=${SOLIS_DEBIAN_SIZE_MIB:-3072}
export SOURCE_DATE_EPOCH=$SNAPSHOT_EPOCH
export LC_ALL=C TZ=UTC
umask 022

say() { echo "==> $*"; }

# remove a tree whose files belong to sub-uids
wipe() {
	[ -e "$1" ] || return 0
	"$ns" run rm -rf --one-file-system "$1"
}

fetch() {
	mkdir -p "$out/dl"
	f="$out/dl/trixie-armhf-rootfs.tar.gz"
	[ -s "$f" ] || curl -fL --retry 3 -o "$f" \
		"$ARTIFACTS_URL/$ARMHF_COMMIT/trixie/oci/blobs/rootfs.tar.gz"
	echo "$ARMHF_ROOTFS_SHA256  $f" | sha256sum -c -
}

stage_base() {
	fetch
	say "unpacking the Debian minbase tree"
	wipe "$R"
	mkdir -p "$R"
	"$ns" run tar -xzf "$out/dl/trixie-armhf-rootfs.tar.gz" -C "$R" --numeric-owner
	# the same snapshot the base tree was built from
	"$ns" run sh -c "cat > '$R/etc/apt/sources.list.d/debian.sources'" <<SRC
Types: deb
URIs: http://snapshot.debian.org/archive/debian/$SNAPSHOT
Suites: trixie trixie-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp
Check-Valid-Until: no

Types: deb
URIs: http://snapshot.debian.org/archive/debian-security/$SNAPSHOT
Suites: trixie-security
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp
Check-Valid-Until: no
SRC
	pk=$(grep -v '^#' "$here/packages.txt" | tr -s '\n' ' ')
	say "installing: $pk"
	"$ns" chroot "$R" sh -e -c "
		apt-get -q -o Acquire::Retries=5 -o Acquire::http::Timeout=30 update
		apt-get -q -y -o Acquire::Retries=5 -o Acquire::http::Timeout=30 dist-upgrade
		apt-get -q -y -o Acquire::Retries=5 -o Acquire::http::Timeout=30 --no-install-recommends install $pk
		apt-get clean
	"
	"$ns" chroot "$R" dpkg-query -W -f '${Package} ${Version} ${Architecture}\n' \
		| sort > "$out/packages.base.manifest"
	say "$(wc -l < "$out/packages.base.manifest") packages installed"
	say "saving the package stage"
	"$ns" run tar -cf "$out/stage-base.tar" --format=gnu --numeric-owner --one-file-system \
		--sort=name --mtime="@$SOURCE_DATE_EPOCH" --clamp-mtime -C "$R" .
	sha256sum "$out/stage-base.tar" | sed "s#$out/##" | tee "$out/stage-base.tar.sha256"
	cat "$here/pins.sh" "$here/packages.txt" | sha256sum | cut -c1-64 > "$out/stage-base.inputs"
}

. "$here/image.sh"

case "${1:-all}" in
base) stage_base ;;
image) stage_image ;;
all)
	want=$(cat "$here/pins.sh" "$here/packages.txt" | sha256sum | cut -c1-64)
	if [ ! -s "$out/stage-base.tar" ] || [ "$(cat "$out/stage-base.inputs" 2>/dev/null)" != "$want" ]; then
		if [ "$out" != "$base_out" ] && [ -s "$base_out/stage-base.tar" ] && [ "$(cat "$base_out/stage-base.inputs" 2>/dev/null)" = "$want" ]; then
			ln -sf "$base_out/stage-base.tar" "$out/stage-base.tar"
			cp "$base_out/stage-base.inputs" "$out/stage-base.inputs"
		else
			stage_base
		fi
	fi
	stage_image
	;;
*) sed -n '2,6p' "$0"; exit 2 ;;
esac
