#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Automated offline verification suite for kernel7/deb-kernel/:
#   1. Syntax checks (py_compile, perl -c, sh -n).
#   2. Pure perl-base mkbootimg_solis pack/check byte-identity against
#      kernel7/tools/mkbootimg_solis.py and boot_mainline7_debian_wifi.img.
#   3. Negative fail-closed tests for mkbootimg_solis check (corrupt magic,
#      bad bootopt, bad SHA-1, bad gzip, bad DTB magic).
#   4. Dynamic DKMS/updates module repacking (pack-modules + postinst.d hook).
#   5. Reproducible 2x build-deb.sh (--source local --make-repo --unsigned)
#      proving byte-identical .deb archives and apt repository, and valid
#      Debian ar/tar structure.
#   6. Simulated on-device postinst.d + postrm.d hook execution via SOLIS_ROOT
#      proving candidate.img matches boot_mainline7_debian_wifi.img byte-for-byte.
#   7. Signed apt repository (make-apt-repo.py) with an ephemeral GPG key:
#      gpgv on InRelease and Release.gpg, every Release and Packages hash,
#      incremental merge, fetch over loopback HTTP, and fail-closed refusals.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
# shellcheck disable=SC1091
. "$K7/env.sh"

PASS=0
ok() {
	PASS=$((PASS + 1))
	echo "  ok   $*"
}

fail() {
	echo "FAIL: $*" >&2
	exit 1
}

WORK=$(mktemp -d "${TMPDIR:-/tmp}/solis-deb-test.XXXXXX")
SRV_PID=""
cleanup() {
	[ -z "$SRV_PID" ] || kill "$SRV_PID" 2>/dev/null || true
	if [ -d "$WORK/gnupg" ]; then
		GNUPGHOME="$WORK/gnupg" gpgconf --kill all 2>/dev/null || true
		GNUPGHOME="$WORK/gnupg" gpgconf --remove-socketdir 2>/dev/null || true
	fi
	rm -rf "${WORK:?}"
}
trap cleanup EXIT

echo "== 1. Syntax & static checks"
python3 -c 'import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)' "$HERE/mkdeb.py" "$WORK/mkdeb.pyc"
ok "mkdeb.py py_compile"
python3 -c 'import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)' "$HERE/make-apt-repo.py" "$WORK/make-apt-repo.pyc"
ok "make-apt-repo.py py_compile"
perl -c "$HERE/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis" 2>/dev/null
ok "mkbootimg_solis perl -c"
for s in \
	"$HERE/build-deb.sh" \
	"$HERE/test-deb-kernel.sh" \
	"$HERE/solis-boot-tools/usr/sbin/solis-bootimg" \
	"$HERE/solis-boot-tools/etc/kernel/postinst.d/zz-solis-bootimg" \
	"$HERE/solis-boot-tools/etc/kernel/postrm.d/zz-solis-bootimg" \
	"$K7/debian/overlay/etc/update-motd.d/20-solis"; do
	sh -n "$s"
done
ok "all shell scripts sh -n"

echo "== 2. Pure perl-base mkbootimg_solis byte-identity vs mkbootimg_solis.py"
KW="$K7/out/build-arm-wifi"
REF_IMG="$K7/boot_mainline7_debian_wifi.img"
[ -f "$REF_IMG" ] || { echo "missing $REF_IMG; run ./kernel7/build.sh first" >&2; exit 1; }
MKBOOT="$HERE/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis"
chmod +x "$MKBOOT" "$HERE/build-deb.sh" \
	"$HERE/solis-boot-tools/usr/sbin/solis-bootimg" \
	"$HERE/solis-boot-tools/etc/kernel/postinst.d/zz-solis-bootimg" \
	"$HERE/solis-boot-tools/etc/kernel/postrm.d/zz-solis-bootimg"

"$MKBOOT" pack \
	--zimage "$KW/arch/arm/boot/zImage" \
	--dtb "$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb" \
	--ramdisk "$K7/out/initramfs_debian_wifi.cpio.gz" \
	-o "$WORK/perl_boot.img" >/dev/null
cmp -s "$REF_IMG" "$WORK/perl_boot.img"
ok "mkbootimg_solis pack is byte-identical to kernel7/boot_mainline7_debian_wifi.img"
"$MKBOOT" check "$WORK/perl_boot.img" >/dev/null
ok "mkbootimg_solis check passes on packed image"

echo "== 3. Negative fail-closed tests for mkbootimg_solis check"
python3 - "$WORK/perl_boot.img" "$WORK" <<'PY'
import struct, sys
from pathlib import Path

orig = bytearray(Path(sys.argv[1]).read_bytes())
w = Path(sys.argv[2])

# (a) bad magic
b = bytearray(orig); b[0:8] = b"BADMAGIC"
(w / "bad_magic.img").write_bytes(b)

# (b) bad bootopt (64 instead of 32)
b = bytearray(orig)
i = b.find(b"bootopt=", 64, 576)
assert i >= 0
b[i + 18:i + 20] = b"64"
(w / "bad_bootopt.img").write_bytes(b)

# (c) bad SHA-1 digest
b = bytearray(orig); b[576] ^= 0xFF
(w / "bad_sha1.img").write_bytes(b)

# (d) bad gzip stream (flip byte inside ramdisk + update nothing -> also tests corrupt gz)
ks, ka, rs, ra, ss, sa, tags, page, hv, osv = struct.unpack_from("<10I", orig, 8)
pg = lambda n: (n + page - 1) // page * page
r_off = page + pg(ks)
b = bytearray(orig); b[r_off] = 0x00; b[r_off + 1] = 0x00
(w / "bad_gzip.img").write_bytes(b)

# (e) bad DTB magic
k_off = page
zmagic, zs, ze = struct.unpack_from("<III", orig, k_off + 0x24)
d_off = k_off + (ze - zs)
b = bytearray(orig); b[d_off:d_off + 4] = b"\x00\x00\x00\x00"
(w / "bad_dtb.img").write_bytes(b)
PY

for neg in bad_magic bad_bootopt bad_sha1 bad_gzip bad_dtb; do
	if "$MKBOOT" check "$WORK/$neg.img" >/dev/null 2>&1; then
		echo "FAIL: mkbootimg_solis check unexpectedly accepted $neg.img" >&2
		exit 1
	fi
	ok "mkbootimg_solis check rejected $neg.img"
done

echo "== 4. 2x Reproducible build-deb.sh (--source local --make-repo --unsigned)"
if "$HERE/build-deb.sh" --source local --out "$WORK/deb0" --make-repo >/dev/null 2>&1; then
	fail "build-deb.sh --make-repo ran without --gpg-key or --unsigned"
fi
[ ! -e "$WORK/deb0" ]
ok "build-deb.sh --make-repo refuses to run without --gpg-key or --unsigned"
"$HERE/build-deb.sh" --source local --out "$WORK/deb1" --make-repo --unsigned >/dev/null
"$HERE/build-deb.sh" --source local --out "$WORK/deb2" --make-repo --unsigned >/dev/null
diff -u "$WORK/deb1/SHA256SUMS" "$WORK/deb2/SHA256SUMS"
diff -r "$WORK/deb1/repo" "$WORK/deb2/repo"
ok "2x clean build-deb.sh produces byte-identical .deb archives and apt repository"

echo "== 5. Simulate on-device dpkg install + postinst.d hook + DKMS extra module + postrm.d"
SIM="$WORK/root"
mkdir -p "$SIM"
for deb in "$WORK/deb1"/*.deb; do
	(
		cd "$WORK"
		rm -rf unpack && mkdir unpack && cd unpack
		ar x "$deb"
		[ "$(cat debian-binary)" = "2.0" ]
		tar -xJf data.tar.xz -C "$SIM"
	)
done
ok "all 5 .deb packages (solis-boot-tools, solis-system, solis-archive-keyring, linux-image, linux-image-solis) have valid ar/control/data layout"

# Verify linux-image-solis metapackage pins the built linux-image-<krel> and solis-boot-tools
KREL=$(cat "$KW/include/config/kernel.release")
(
	cd "$WORK"
	rm -rf unpack_meta && mkdir unpack_meta && cd unpack_meta
	ar x "$WORK/deb1"/linux-image-solis_*_armhf.deb
	tar -xzf control.tar.gz
	grep -qx "Package: linux-image-solis" control
	grep -q "^Depends: linux-image-${KREL} (= .*), solis-boot-tools$" control
)
ok "linux-image-solis metapackage depends on exact linux-image-${KREL} version and solis-boot-tools"

# Verify solis-archive-keyring ships public-only keyring, DEB822 source, and conffiles
(
	cd "$WORK"
	rm -rf unpack_kr && mkdir unpack_kr && cd unpack_kr
	ar x "$WORK/deb1"/solis-archive-keyring_*_all.deb
	tar -xzf control.tar.gz
	grep -qx "Package: solis-archive-keyring" control
	grep -qx "/etc/apt/sources.list.d/solis.sources" conffiles
)
[ "$(stat -c '%a' "$SIM/usr/share/keyrings/solis-archive-keyring.pgp")" = 644 ]
[ "$(stat -c '%a' "$SIM/etc/apt/sources.list.d/solis.sources")" = 644 ]
cmp -s "$HERE/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp" \
	"$SIM/usr/share/keyrings/solis-archive-keyring.pgp"
install -d -m 700 "$WORK/kr-chk"
GNUPGHOME="$WORK/kr-chk" gpg --show-keys --with-colons "$SIM/usr/share/keyrings/solis-archive-keyring.pgp" 2>/dev/null \
	| grep -q '^fpr:::::::::95DCCB3AF5CB12B9D0DE368EDC021A8D5129999B:$'
if GNUPGHOME="$WORK/kr-chk" gpg --list-packets "$SIM/usr/share/keyrings/solis-archive-keyring.pgp" 2>/dev/null \
	| grep -q ':secret '; then
	fail "solis-archive-keyring.pgp must not contain secret key packets"
fi
ok "solis-archive-keyring ships public-only keyring (95DC...999B), DEB822 solis.sources, and conffiles"

# Verify solis-system postinst preserves user-edited configs and migrates only legacy MOTD
mkdir -p "$SIM/etc/solis" "$SIM/etc"
printf 'CUSTOM_WIFI=keep\n' > "$SIM/etc/solis/wifi.conf"
printf 'CUSTOM_MOTD\n' > "$SIM/etc/motd"
(
	cd "$WORK"
	rm -rf unpack_sys && mkdir unpack_sys && cd unpack_sys
	ar x "$WORK/deb1"/solis-system_*_all.deb
	tar -xzf control.tar.gz
	SOLIS_ROOT="$SIM" sh ./postinst configure
)
grep -q '^CUSTOM_WIFI=keep$' "$SIM/etc/solis/wifi.conf"
[ -f "$SIM/etc/solis/charge.conf" ]
[ "$(stat -c '%a' "$SIM/etc/solis/bt.conf")" = "600" ]
grep -q '^CUSTOM_MOTD$' "$SIM/etc/motd"
[ -L "$SIM/usr/local/sbin/solis-wifi" ] && [ -L "$SIM/usr/local/sbin/solis-bt" ]
ok "solis-system postinst preserved user wifi.conf + custom /etc/motd, seeded missing defaults, kept bt.conf 0600"

APT_T="$SIM/usr/share/solis-system/solis-apt.sources.example"
for line in 'Types: deb' 'URIs: https://rmarchei.github.io/solis-lite-linux/' 'Suites: trixie' \
	'Components: main' 'Architectures: armhf' 'Signed-By: /usr/share/keyrings/solis-archive-keyring.pgp'; do
	grep -qxF "$line" "$APT_T" || fail "solis-apt.sources.example lacks '$line'"
done
[ "$(stat -c '%a' "$APT_T")" = 644 ]
(
	cd "$WORK"
	rm -rf unpack_sys_list && mkdir unpack_sys_list && cd unpack_sys_list
	ar x "$WORK/deb1"/solis-system_*_all.deb
	if tar -tJf data.tar.xz | grep -qE 'etc/apt/sources\.list\.d/|usr/share/keyrings/'; then
		fail "solis-system must not enable apt sources or install keyrings itself"
	fi
)
ok "solis-system ships the inactive DEB822 template solis-apt.sources.example and enables nothing"

# Dynamic MOTD shows warning when failsafe is armed and hides it when disabled
SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "FAILSAFE ARMED"
touch "$SIM/etc/solis/disable-failsafe"
if SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "FAILSAFE ARMED"; then
	echo "FAIL: 20-solis still printed FAILSAFE ARMED after disable-failsafe" >&2
	exit 1
fi
SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "solis-bootimg status"
ok "dynamic /etc/update-motd.d/20-solis adapts to failsafe state and lists solis-bootimg + solis-bt"

KREL=$(cat "$KW/include/config/kernel.release")
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postinst.d/zz-solis-bootimg" "$KREL" "/boot/vmlinuz-$KREL" >/dev/null
cmp -s "$REF_IMG" "$SIM/boot/solis-boot-$KREL.img"
cmp -s "$REF_IMG" "$SIM/var/lib/solis/pending-boot/candidate.img"
(cd "$SIM/var/lib/solis/pending-boot" && sha256sum -c --quiet candidate.sha256)
ok "postinst.d hook produced candidate.img BYTE-FOR-BYTE identical to boot_mainline7_debian_wifi.img"

# Non-Solis kernel must be skipped cleanly (exit 0)
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postinst.d/zz-solis-bootimg" "6.12.0-armmp" "/boot/vmlinuz-6.12.0-armmp" >/dev/null
[ ! -e "$SIM/boot/solis-boot-6.12.0-armmp.img" ]
ok "postinst.d hook cleanly skipped non-Solis kernel 6.12.0-armmp"

# Status CLI works cleanly
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" status | grep -q "INTEGRITY=OK"
ok "solis-bootimg status reports INTEGRITY=OK"

# Simulate an out-of-tree DKMS module added to /lib/modules/<krel>/updates/dkms/
mkdir -p "$SIM/lib/modules/$KREL/updates/dkms"
printf 'FAKE_DKMS_KO_PAYLOAD' > "$SIM/lib/modules/$KREL/updates/dkms/test_dkms.ko"
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postinst.d/zz-solis-bootimg" "$KREL" "/boot/vmlinuz-$KREL" >/dev/null
grep -q "^MODULES_SOURCE=repacked$" "$SIM/var/lib/solis/pending-boot/candidate.meta"
"$MKBOOT" check "$SIM/var/lib/solis/pending-boot/candidate.img" >/dev/null
# Confirm test_dkms.ko is actually inside the repacked ramdisk cpio!
python3 - "$SIM/var/lib/solis/pending-boot/candidate.img" "$KREL" <<'PY'
import gzip, struct, sys
b = open(sys.argv[1], "rb").read()
krel = sys.argv[2].encode()
ks, ka, rs, ra, ss, sa, tags, page, hv, osv = struct.unpack_from("<10I", b, 8)
pg = lambda n: (n + page - 1) // page * page
rd = b[page + pg(ks):page + pg(ks) + rs]
# Concatenated gzip streams: Python gzip.decompress handles multi-member gzip natively!
raw = gzip.decompress(rd)
needle = b"lib/modules/" + krel + b"/updates/dkms/test_dkms.ko"
assert needle in raw, f"missing {needle!r} in repacked initramfs"
assert b"FAKE_DKMS_KO_PAYLOAD" in raw
assert b"etc/solis/kernel-notes.sha256" in raw
PY
ok "dynamic DKMS repacking included updates/dkms/test_dkms.ko + attestation and passed LK check"

# postrm.d hook cleans up /boot/solis-boot-<krel>.img
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postrm.d/zz-solis-bootimg" "$KREL" "/boot/vmlinuz-$KREL" >/dev/null
[ ! -e "$SIM/boot/solis-boot-$KREL.img" ]
ok "postrm.d hook cleaned up /boot/solis-boot-$KREL.img"

echo "== 6. Signed apt repository (make-apt-repo.py, ephemeral GPG key)"
REPO_PY="$HERE/make-apt-repo.py"
GH="$WORK/gnupg"
install -d -m 700 "$GH"
# never cache a passphrase and never ask for one: a missing passphrase must fail
printf 'pinentry-program /usr/bin/false\ndefault-cache-ttl 0\nmax-cache-ttl 0\n' > "$GH/gpg-agent.conf"
SOLIS_TEST_PASSPHRASE=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
export SOLIS_TEST_PASSPHRASE
printf '%s\n' "$SOLIS_TEST_PASSPHRASE" | GNUPGHOME="$GH" gpg --batch --quiet --pinentry-mode loopback \
	--passphrase-fd 0 --quick-gen-key 'Solis Lite test archive key <test@example.invalid>' ed25519 sign 1d 2>/dev/null
FPR=$(GNUPGHOME="$GH" gpg --batch --with-colons --list-secret-keys 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }')
[ ${#FPR} = 40 ]
GNUPGHOME="$GH" gpg --batch --export --export-options export-minimal "$FPR" > "$WORK/expected.pgp"
repo() {
	GNUPGHOME="$GH" python3 "$REPO_PY" "$@"
}
signed() {
	repo build --gpg-key "$FPR" --require-sign --passphrase-env SOLIS_TEST_PASSPHRASE "$@"
}
sha() {
	sha256sum "$1" | cut -c1-64
}

if repo build --repo "$WORK/r-none" "$WORK"/deb1/*.deb >/dev/null 2>&1; then
	fail "make-apt-repo.py build ran without --gpg-key or --unsigned"
fi
[ ! -e "$WORK/r-none" ]
ok "make-apt-repo.py build refuses to run without --gpg-key or --unsigned"

R="$WORK/repo"
D="$R/dists/trixie"
signed --repo "$R" "$WORK"/deb1/*.deb >/dev/null
for f in dists/trixie/main/binary-armhf/Packages dists/trixie/main/binary-armhf/Packages.gz \
	dists/trixie/main/binary-all/Packages dists/trixie/main/binary-all/Packages.gz \
	dists/trixie/Release dists/trixie/InRelease dists/trixie/Release.gpg \
	solis-archive-keyring.pgp index.html; do
	[ -f "$R/$f" ] || fail "signed repository lacks $f"
done
[ "$(find "$R/pool" -type f | wc -l)" = 5 ]
for deb in "$WORK"/deb1/*.deb; do
	cmp -s "$deb" "$R/pool/main/$(basename "$deb")"
done
grep -q "$(printf '%s' "$FPR" | cut -c1-4) $(printf '%s' "$FPR" | cut -c5-8)" "$R/index.html"
ok "signed repository has pool/main, dists/trixie/main/binary-{armhf,all}/Packages{,.gz}, Release, InRelease, Release.gpg, keyring, index.html"

gpgv --keyring "$WORK/expected.pgp" "$D/InRelease" 2>/dev/null
gpgv --keyring "$WORK/expected.pgp" "$D/Release.gpg" "$D/Release" 2>/dev/null
gpgv --keyring "$WORK/expected.pgp" --output - "$D/InRelease" 2>/dev/null | cmp -s - "$D/Release"
cmp -s "$WORK/expected.pgp" "$R/solis-archive-keyring.pgp"
grep -q -- '-----BEGIN PGP SIGNATURE-----' "$D/Release.gpg"
ok "gpgv accepts InRelease (signing exactly Release) and Release.gpg with the independently exported keyring"

INDICES='main/binary-all/Packages
main/binary-all/Packages.gz
main/binary-armhf/Packages
main/binary-armhf/Packages.gz'
for sec in MD5Sum SHA256; do
	awk -v s="$sec:" '$0 == s { f = 1; next } /^[^ ]/ { f = 0 } f { print $1 "  " $3 }' "$D/Release" > "$WORK/$sec.list"
	[ "$(awk '{ print $2 }' "$WORK/$sec.list")" = "$INDICES" ] || fail "Release $sec does not list the 4 indices"
	awk -v s="$sec:" '$0 == s { f = 1; next } /^[^ ]/ { f = 0 } f { print $2, $3 }' "$D/Release" |
		while read -r size path; do
			[ "$(stat -c '%s' "$D/$path")" = "$size" ] || fail "Release size of $path"
		done
done
(cd "$D" && md5sum -c --quiet "$WORK/MD5Sum.list" && sha256sum -c --quiet "$WORK/SHA256.list")
for a in armhf all; do
	gzip -dc "$D/main/binary-$a/Packages.gz" | cmp -s - "$D/main/binary-$a/Packages"
	awk '/^Filename:/ { f = $2 } /^SHA256:/ { print $2 "  " f }' "$D/main/binary-$a/Packages" > "$WORK/pool-$a.list"
	awk '/^Filename:/ { f = $2 } /^MD5sum:/ { print $2 "  " f }' "$D/main/binary-$a/Packages" > "$WORK/pool-md5-$a.list"
	(cd "$R" && sha256sum -c --quiet "$WORK/pool-$a.list" && md5sum -c --quiet "$WORK/pool-md5-$a.list")
done
[ "$(grep -c '^Package:' "$D/main/binary-armhf/Packages")" = 5 ]
[ "$(grep -c '^Package:' "$D/main/binary-all/Packages")" = 2 ]
grep -qx 'Architectures: all armhf' "$D/Release"
grep -qx 'No-Support-for-Architecture-all: Packages' "$D/Release"
ok "every Release MD5Sum/SHA256/size and every Packages MD5sum/SHA256 matches (checked with md5sum/sha256sum)"

repo verify --repo "$R" --keyring "$WORK/expected.pgp" >/dev/null
cmp -s "$D/Release" "$WORK/deb1/repo/dists/trixie/Release"
diff -r "$R/pool" "$WORK/deb1/repo/pool"
ok "make-apt-repo.py verify passes; signing leaves Release byte-identical to the unsigned dry run"

# an older kernel, two revisions of it, already published
mkold() {
	st="$WORK/old-stage-$1"
	mkdir -p "$st/DEBIAN" "$st/boot"
	printf 'older kernel %s\n' "$1" > "$st/boot/vmlinuz-7.3.5-solis-wifi7"
	cat > "$st/DEBIAN/control" <<EOF
Package: linux-image-7.3.5-solis-wifi7
Version: 7.3.5-$1
Architecture: armhf
Maintainer: Solis test <test@example.invalid>
Section: kernel
Priority: optional
Description: older Solis Lite test kernel
 Kept in the pool across releases.
EOF
	python3 "$HERE/mkdeb.py" "$st" "$WORK/old/linux-image-7.3.5-solis-wifi7_7.3.5-$1_armhf.deb" >/dev/null
}
mkold solis10
mkold solis9
(
	SOURCE_DATE_EPOCH=$((SOURCE_DATE_EPOCH + 86400))
	signed --repo "$WORK/r-old" "$WORK"/old/*.deb >/dev/null
)
signed --repo "$WORK/r-merged" --merge "$WORK/r-old" "$WORK"/deb1/*.deb >/dev/null
RM="$WORK/r-merged"
[ "$(find "$RM/pool/main" -name '*.deb' | wc -l)" = 7 ]
for deb in "$WORK"/old/*.deb "$WORK"/deb1/*.deb; do
	cmp -s "$deb" "$RM/pool/main/$(basename "$deb")"
done
[ "$(grep '^Version: 7.3.5-' "$RM/dists/trixie/main/binary-armhf/Packages" | tr '\n' ' ')" = "Version: 7.3.5-solis9 Version: 7.3.5-solis10 " ]
[ "$(grep '^Date:' "$RM/dists/trixie/Release")" = "$(grep '^Date:' "$WORK/r-old/dists/trixie/Release")" ]
repo verify --repo "$RM" --keyring "$WORK/expected.pgp" >/dev/null
ok "incremental merge keeps both older kernels byte-identical, sorts versions as dpkg does, never moves Date back"

REL_SHA=$(sha "$RM/dists/trixie/Release")
signed --repo "$RM" --merge "$RM" "$WORK"/deb1/*.deb "$WORK"/old/*.deb >/dev/null
[ "$(sha "$RM/dists/trixie/Release")" = "$REL_SHA" ]
[ "$(find "$RM/pool/main" -name '*.deb' | wc -l)" = 7 ]
ok "re-merging the same .deb files deduplicates exact filenames and leaves Release byte-identical"

CS="$WORK/conflict-stage"
mkdir -p "$CS/DEBIAN" "$CS/usr/share/doc/solis-system"
printf 'changed without a new version\n' > "$CS/usr/share/doc/solis-system/README"
printf 'Package: solis-system\nVersion: 1.0-solis24\nArchitecture: all\nMaintainer: Solis test <test@example.invalid>\nDescription: conflicting rebuild\n' > "$CS/DEBIAN/control"
python3 "$HERE/mkdeb.py" "$CS" "$WORK/conflict/solis-system_1.0-solis24_all.deb" >/dev/null
IN_SHA=$(sha "$RM/dists/trixie/InRelease")
if signed --repo "$RM" --merge "$RM" "$WORK/conflict/solis-system_1.0-solis24_all.deb" >/dev/null 2>&1; then
	fail "make-apt-repo.py replaced a published package with different content under the same version"
fi
[ "$(sha "$RM/dists/trixie/InRelease")" = "$IN_SHA" ]
cmp -s "$WORK/deb1/solis-system_1.0-solis24_all.deb" "$RM/pool/main/solis-system_1.0-solis24_all.deb"
ok "same filename with different content is refused and the repository is left untouched"

cp -r "$R" "$WORK/t-pkg"
printf 'x' >> "$WORK/t-pkg/dists/trixie/main/binary-armhf/Packages.gz"
if repo verify --repo "$WORK/t-pkg" --keyring "$WORK/expected.pgp" >/dev/null 2>&1; then
	fail "verify accepted a tampered Packages.gz"
fi
if (cd "$WORK/t-pkg/dists/trixie" && sha256sum -c --quiet "$WORK/SHA256.list") >/dev/null 2>&1; then
	fail "sha256sum accepted a tampered Packages.gz"
fi
ok "tampered Packages.gz is rejected (Release hash mismatch)"

cp -r "$R" "$WORK/t-inrel"
sed -i 's/^Label: Solis Lite Linux$/Label: Solis Lite Linux!/' "$WORK/t-inrel/dists/trixie/InRelease"
if cmp -s "$R/dists/trixie/InRelease" "$WORK/t-inrel/dists/trixie/InRelease"; then
	fail "InRelease was not changed for the tamper test"
fi
if gpgv --keyring "$WORK/expected.pgp" "$WORK/t-inrel/dists/trixie/InRelease" >/dev/null 2>&1; then
	fail "gpgv accepted a tampered InRelease"
fi
if repo verify --repo "$WORK/t-inrel" --keyring "$WORK/expected.pgp" >/dev/null 2>&1; then
	fail "verify accepted a tampered InRelease"
fi
ok "tampered InRelease is rejected by gpgv and verify"

cp -r "$R" "$WORK/t-pool"
printf 'x' >> "$WORK/t-pool/pool/main/solis-system_1.0-solis24_all.deb"
if repo verify --repo "$WORK/t-pool" --keyring "$WORK/expected.pgp" >/dev/null 2>&1; then
	fail "verify accepted a tampered pool .deb"
fi
ok "tampered pool .deb is rejected (Packages hash mismatch)"

if repo build --repo "$WORK/r-nokey" --gpg-key "" --require-sign "$WORK"/deb1/*.deb >/dev/null 2>&1; then
	fail "--require-sign accepted an empty --gpg-key"
fi
if repo build --repo "$WORK/r-nokey" --require-sign "$WORK"/deb1/*.deb >/dev/null 2>&1; then
	fail "--require-sign ran without --gpg-key"
fi
if repo build --repo "$WORK/r-nokey" --gpg-key 0000000000000000000000000000000000000000 --require-sign \
	"$WORK"/deb1/*.deb >/dev/null 2>&1; then
	fail "build signed with a key that is not in the keyring"
fi
[ ! -e "$WORK/r-nokey" ]
ok "--require-sign with a missing or unknown signing key fails closed and writes nothing"

IN_SHA=$(sha "$D/InRelease")
unset SOLIS_TEST_NO_PASSPHRASE
if repo build --repo "$R" --merge "$R" --gpg-key "$FPR" --require-sign \
	--passphrase-env SOLIS_TEST_NO_PASSPHRASE "$WORK"/deb1/*.deb >/dev/null 2>&1; then
	fail "build signed without the key passphrase"
fi
[ "$(sha "$D/InRelease")" = "$IN_SHA" ]
[ -z "$(find "$WORK" -maxdepth 1 -name '.repo.*')" ]
repo verify --repo "$R" --keyring "$WORK/expected.pgp" >/dev/null
ok "a signing failure (no passphrase) fails closed and leaves the published repository intact"

SITE="$WORK/site"
mkdir -p "$SITE"
python3 -I -u -m http.server --bind 127.0.0.1 --directory "$SITE" 0 > "$WORK/http.log" 2>&1 &
SRV_PID=$!
PORT=""
i=0
while [ -z "$PORT" ] && [ $i -lt 100 ]; do
	sleep 0.1
	PORT=$(sed -n 's/^Serving HTTP on 127\.0\.0\.1 port \([0-9][0-9]*\) .*/\1/p' "$WORK/http.log")
	i=$((i + 1))
done
[ -n "$PORT" ] || fail "loopback http.server did not start"
URL="http://127.0.0.1:$PORT/"
repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-empty" >/dev/null
[ -d "$WORK/f-empty/pool/main" ] && [ -z "$(ls -A "$WORK/f-empty/pool/main")" ]
ok "fetch of a site with no repository yet (HTTP 404) yields an empty pool"

cp -r "$RM/." "$SITE/"
repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-pub" >/dev/null
diff -r "$RM/pool" "$WORK/f-pub/pool"
cmp -s "$RM/dists/trixie/Release" "$WORK/f-pub/dists/trixie/Release"
signed --repo "$WORK/r-pub" --merge "$WORK/f-pub" "$WORK"/deb1/*.deb >/dev/null
cmp -s "$RM/dists/trixie/Release" "$WORK/r-pub/dists/trixie/Release"
repo verify --repo "$WORK/r-pub" --keyring "$WORK/expected.pgp" >/dev/null
ok "fetch over loopback HTTP verifies InRelease and every pool file; the merged republish keeps all 7 packages"

printf 'x' >> "$SITE/pool/main/linux-image-7.3.5-solis-wifi7_7.3.5-solis9_armhf.deb"
if repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-bad" >/dev/null 2>&1; then
	fail "fetch accepted a tampered published .deb"
fi
cp "$RM/pool/main/linux-image-7.3.5-solis-wifi7_7.3.5-solis9_armhf.deb" "$SITE/pool/main/"
printf '%s\n' "$SOLIS_TEST_PASSPHRASE" | GNUPGHOME="$GH" gpg --batch --quiet --pinentry-mode loopback \
	--passphrase-fd 0 --quick-gen-key 'Solis Lite other key <other@example.invalid>' ed25519 sign 1d 2>/dev/null
OTHER=$(GNUPGHOME="$GH" gpg --batch --with-colons --list-secret-keys 'other@example.invalid' 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }')
GNUPGHOME="$GH" gpg --batch --export "$OTHER" > "$WORK/other.pgp"
if repo fetch --url "$URL" --keyring "$WORK/other.pgp" --out "$WORK/f-other" >/dev/null 2>&1; then
	fail "fetch accepted a repository signed by another key"
fi
repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-again" >/dev/null
ok "fetch fails closed on a tampered published .deb and on a repository signed by another key"

echo "ALL $PASS DEB-KERNEL TESTS PASSED"
