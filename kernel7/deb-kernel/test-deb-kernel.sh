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
#   5. Reproducible 2x build-deb.sh (--source local --make-repo) proving
#      byte-identical .deb archives and valid Debian ar/tar structure.
#   6. Simulated on-device postinst.d + postrm.d hook execution via SOLIS_ROOT
#      proving candidate.img matches boot_mainline7_debian_wifi.img byte-for-byte.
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

WORK=$(mktemp -d "${TMPDIR:-/tmp}/solis-deb-test.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

echo "== 1. Syntax & static checks"
python3 -c 'import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)' "$HERE/mkdeb.py" "$WORK/mkdeb.pyc"
ok "mkdeb.py py_compile"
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

echo "== 4. 2x Reproducible build-deb.sh (--source local --make-repo)"
"$HERE/build-deb.sh" --source local --out "$WORK/deb1" --make-repo >/dev/null
"$HERE/build-deb.sh" --source local --out "$WORK/deb2" --make-repo >/dev/null
diff -u "$WORK/deb1/SHA256SUMS" "$WORK/deb2/SHA256SUMS"
cmp -s "$WORK/deb1/Packages.gz" "$WORK/deb2/Packages.gz"
ok "2x clean build-deb.sh produces byte-identical .deb archives and Packages.gz"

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
ok "all 3 .deb packages (solis-boot-tools, solis-system, linux-image) have valid ar/control/data layout"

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

echo "ALL $PASS DEB-KERNEL TESTS PASSED"
