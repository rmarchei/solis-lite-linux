#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Automated offline verification suite for kernel7/deb-kernel/:
#   1. Syntax checks (py_compile, perl -c, sh -n).
#   2. Pure perl-base mkbootimg_solis pack/check byte-identity against
#      kernel7/tools/mkbootimg_solis.py and boot_mainline7_debian_wifi.img.
#   3. Negative fail-closed tests for mkbootimg_solis check (corrupt magic,
#      bad bootopt, bad SHA-1, bad gzip, bad DTB magic), and its ramdisk
#      verification: the identities of the reference images recomputed
#      independently (boot bundle, the unpacked tree), every form of ramdisk
#      the strict reader refuses, and the same results from Debian 13's armhf
#      perl-base, gzip and coreutils (out/debian/rootfs under qemu-arm).
#   4. Dynamic DKMS/updates modules in the bundle (pack-bundle + postinst.d hook).
#   5. Reproducible 2x build-deb.sh (--source local --make-repo --unsigned)
#      proving byte-identical .deb archives and apt repository, and valid
#      Debian ar/tar structure.
#   6. Simulated on-device postinst.d + postrm.d hook execution via SOLIS_ROOT
#      proving candidate.img matches boot_mainline7_debian_wifi.img byte-for-byte.
#   7. Signed apt repository (make-apt-repo.py) with an ephemeral GPG key:
#      gpgv on InRelease and Release.gpg, every Release and Packages hash,
#      incremental merge, fetch over loopback HTTP, and fail-closed refusals,
#      and the upgrade of the published previous release (fetched and verified
#      against the archive key by fetch-published.sh) to this one.
#
#   test-deb-kernel.sh              everything, on the local 7.3.6 kernel build
#                                   (kernel7/build.sh; build-deb.sh --source local)
#   test-deb-kernel.sh --debs DIR   only what needs no local kernel build: 1, 4,
#                                   6 and 7 on the 4 packages in DIR (build-deb.sh
#                                   output of either --source)
set -eu
export PYTHONDONTWRITEBYTECODE=1

HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
# shellcheck disable=SC1091
. "$K7/env.sh"

DEBS=""
case "$#:${1:-}" in
0:) ;;
2:--debs)
	[ -d "$2" ] && [ -f "$2/SHA256SUMS" ] || { echo "--debs $2: not a build-deb.sh output directory" >&2; exit 2; }
	DEBS=$(cd "$2" && pwd)
	;;
*) sed -n '26,30p' "$0" >&2; exit 2 ;;
esac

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
	"$K7/debian/overlay/usr/bin/solis" \
	"$K7/debian/overlay/usr/lib/solis/setup" \
	"$K7/debian/overlay/usr/lib/solis/ssh-keys" \
	"$K7/debian/overlay/etc/update-motd.d/20-solis" \
	"$HERE/fetch-published.sh" \
	"$HERE/pack-linux-image.sh"; do
	sh -n "$s"
done
perl -c "$K7/debian/overlay/usr/sbin/solis-grow-root" 2>/dev/null
ok "all shell scripts sh -n, solis-grow-root perl -c"

MKBOOT="$HERE/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis"
chmod +x "$MKBOOT" "$HERE/build-deb.sh" \
	"$HERE/solis-boot-tools/usr/sbin/solis-bootimg" \
	"$HERE/solis-boot-tools/etc/kernel/postinst.d/zz-solis-bootimg" \
	"$HERE/solis-boot-tools/etc/kernel/postrm.d/zz-solis-bootimg"
KW="$K7/out/build-arm-wifi"

if [ -n "$DEBS" ]; then
	echo "== 2.-4. SKIP (--debs: they need the local kernel build)"
	(cd "$DEBS" && sha256sum --strict -c --quiet SHA256SUMS) || fail "$DEBS/SHA256SUMS does not verify"
	[ "$(find "$DEBS" -maxdepth 1 -name '*.deb' | wc -l)" = 4 ] || fail "$DEBS does not hold exactly 4 .deb packages"
	DEB1=$DEBS
else
echo "== 2. Pure perl-base mkbootimg_solis byte-identity vs mkbootimg_solis.py"
REF_IMG="$K7/boot_mainline7_debian_wifi.img"
[ -f "$REF_IMG" ] || { echo "missing $REF_IMG; run ./kernel7/build.sh first" >&2; exit 1; }

"$MKBOOT" pack \
	--zimage "$KW/arch/arm/boot/zImage" \
	--dtb "$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb" \
	--ramdisk "$K7/out/initramfs_debian_wifi.cpio.gz" \
	-o "$WORK/perl_boot.img" >/dev/null
cmp -s "$REF_IMG" "$WORK/perl_boot.img"
ok "mkbootimg_solis pack is byte-identical to kernel7/boot_mainline7_debian_wifi.img"
"$MKBOOT" check "$WORK/perl_boot.img" >/dev/null
ok "mkbootimg_solis check passes on packed image"

# pack-linux-image.sh takes only plain strings into paths, control file and
# maintainer scripts, and stops on notes or a module list it cannot make
mkdir -p "$WORK/pl/mods/kernel/drivers/x" "$WORK/pl/nomods"
printf 'a module\n' > "$WORK/pl/mods/kernel/drivers/x/x.ko"
printf 'notes\n' > "$WORK/pl/notes.bin"
: > "$WORK/pl/empty.bin"
pl() { # pl <krel> <version> <notes> <modules dir> <description>
	"$HERE/pack-linux-image.sh" "$1" "$2" "$KW/arch/arm/boot/zImage" "$KW/System.map" "$KW/.config" \
		"$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb" \
		"$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-stage2.dtb" "$3" "$4" "$5" "$WORK/pl/out.deb" 2>&1
}
for spec in "kernel release:7.3.6-x/../y|1.0|notes.bin|mods|d" "kernel release:7.3.6 x|1.0|notes.bin|mods|d" \
	"package version:7.3.6|1.0\$(id)|notes.bin|mods|d" "empty Debian revision:7.3.6|1.0-|notes.bin|mods|d" \
	"holds '..':7.3.6..test|1.0|notes.bin|mods|d" "description:7.3.6|1.0|notes.bin|mods|two
lines" "no kernel notes:7.3.6|1.0|empty.bin|mods|d" "no kernel notes:7.3.6|1.0|missing.bin|mods|d" \
	"cannot list the modules:7.3.6|1.0|notes.bin|nomods|d"; do
	want=${spec%%:*}
	a=${spec#*:}
	IFS='|' read -r k v nb md d <<EOF
$a
EOF
	[ "$d" != two ] || d="two
lines"
	rc=0
	o=$(pl "$k" "$v" "$WORK/pl/$nb" "$WORK/pl/$md" "$d") || rc=$?
	case "$rc:$o" in
	1:*"$want"*) [ ! -e "$WORK/pl/out.deb" ] || fail "pack-linux-image wrote a package for: $want" ;;
	*) fail "pack-linux-image ($want): rc=$rc: $o" ;;
	esac
done
pl 7.3.6-test 7.3.6-test1 "$WORK/pl/notes.bin" "$WORK/pl/mods" "a test kernel" > /dev/null
[ -s "$WORK/pl/out.deb" ] || fail "pack-linux-image made no package from good input"
ok "pack-linux-image.sh refuses a release or version that is not plain, a release with '..' (7.3.6..test, which solis-bootimg refuses), a version with an empty Debian revision (1.0-, which dpkg refuses), a multi-line description, missing notes and a module list it cannot make (no package written); good input packs"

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

# the reference images: what identity reports, and the boot bundle identity
# and unpacked tree computed here independently (python, the kernel's own
# built-in dev, dev/console and root first, then each archive in order)
for spec in "boot_mainline7.img rescue rescue" "boot_mainline7_stage2.img rescue rescue" \
	"boot_mainline7_debian.img dual debian" "boot_mainline7_debian_wifi.img dual debian_wifi"; do
	# shellcheck disable=SC2086
	set -- $spec
	"$MKBOOT" identity "$K7/$1" > "$WORK/$1.id"
	if ! grep -qx "LAYOUT=$2" "$WORK/$1.id" || ! grep -qx "VARIANT=$3" "$WORK/$1.id"; then
		fail "$1: identity $(tr '\n' ' ' < "$WORK/$1.id")"
	fi
	python3 -I - "$K7/$1" "$WORK/$1.id" <<'PY2'
import gzip, hashlib, struct, sys, zlib
b = open(sys.argv[1], "rb").read()
got = dict(l.split("=", 1) for l in open(sys.argv[2]).read().split())
ks, _, rs = struct.unpack_from("<III", b, 8)
k = b[2048:2048 + ks]
r = b[2048 + -(-ks // 2048) * 2048:][:rs]
data = b""
while r:
    d = zlib.decompressobj(31)
    data += d.decompress(r)
    r = d.unused_data
archives, cur, pos = [], [], 0
while pos < len(data):
    if data[pos] == 0:
        pos += 1
        continue
    f = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
    name = data[pos + 110:pos + 109 + f[11]].decode()
    d = pos + 110 + f[11]
    d += -d % 4
    body = data[d:d + f[6]]
    pos = d + f[6]
    pos += -pos % 4
    if name == "TRAILER!!!":
        archives.append(cur)
        cur = []
        continue
    mode = f[1]
    if mode & 0o170000 == 0o120000:
        body, mode = body.rstrip(b"\0"), 0o120777
    dev = mode & 0o170000 in (0o020000, 0o060000)
    cur.append((name, mode, f[2], f[3], f[9] if dev else 0, f[10] if dev else 0, body))
def canon(members, skip=None):
    h = hashlib.sha256()
    for m in sorted((m for m in members if m[0] != skip), key=lambda m: m[0].replace("/", "\0")):
        payload = b"" if m[1] & 0o170000 in (0o040000, 0o020000, 0o060000) else m[6]
        h.update(m[0].encode() + b"\0" + b"".join(b"%08x" % v for v in (*m[1:6], len(payload))) + payload)
    return h.hexdigest()
tree = {"dev": ("dev", 0o40755, 0, 0, 0, 0, b""), "dev/console": ("dev/console", 0o20600, 0, 0, 5, 1, b""),
        "root": ("root", 0o40700, 0, 0, 0, 0, b"")}
for a in archives:
    for m in a:
        tree[m[0]] = m
assert got["TREE_ID"] == canon(tree.values()), "tree"
assert got["INITRAMFS_ID"] == canon(archives[0], "etc/solis/initramfs-id"), "base"
assert got["KERNEL_SHA256"] == hashlib.sha256(k).hexdigest(), "kernel"
if len(archives) == 2:
    files = {m[0]: m[6] for m in archives[1]}
    var = files["etc/solis/initramfs-variant"].decode().strip()
    want = hashlib.sha256(("solis-boot-bundle 1\nbase %s\nkernel %s\nbundle %s\nvariant %s\n" % (
        got["INITRAMFS_ID"], got["KERNEL_SHA256"], canon(archives[1], "etc/solis/boot-bundle.id"), var)).encode()).hexdigest()
    assert got["BOOT_BUNDLE_ID"] == want == files["etc/solis/boot-bundle.id"].decode().strip(), "bundle"
    assert got["KERNEL_NOTES"] == files["etc/solis/kernel-notes.sha256"].decode().strip(), "notes"
PY2
done
ok "identity of the 4 reference images (rescue, rescue, debian, debian_wifi): base, boot bundle, kernel and unpacked tree recomputed independently"

# every form of ramdisk the strict reader refuses, each packed as a valid LK
# image around the real base and bundle of boot_mainline7_debian_wifi.img
cat > "$WORK/negfix.py" <<'PY2'
import gzip, os, struct, sys, zlib
b = open(sys.argv[1], "rb").read()
out = sys.argv[2]
want = sys.argv[3]
ks, _, rs = struct.unpack_from("<III", b, 8)
r = b[2048 + -(-ks // 2048) * 2048:][:rs]
parts = []
while r:
    d = zlib.decompressobj(31)
    parts.append(d.decompress(r))
    r = d.unused_data
def members(data):
    res, pos = [], 0
    while pos < len(data):
        if data[pos] == 0:
            pos += 1
            continue
        f = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        name = data[pos + 110:pos + 109 + f[11]].decode()
        d = pos + 110 + f[11]
        d += -d % 4
        body = data[d:d + f[6]]
        pos = d + f[6]
        pos += -pos % 4
        if name != "TRAILER!!!":
            res.append([name, f[1], f[2], f[3], f[4], f[9], f[10], body])
    return res
def cpio(ms, magic=b"070701", pad=b"\0", chk=0):
    o = b""
    for i, m in enumerate(ms + [["TRAILER!!!", 0, 0, 0, 1, 0, 0, b""]]):
        name, mode, uid, gid, nlink, rmaj, rmin, body = m[:8]
        ino = m[8] if len(m) > 8 else i + 1
        nm = name.encode() + b"\0"
        o += magic + b"".join(b"%08X" % v for v in (ino, mode, uid, gid, nlink, 0, len(body), 0, 0, rmaj, rmin, len(nm), chk)) + nm
        o += pad * (-len(o) % 4) + body
        o += b"\0" * (-len(o) % 4)
    return o + b"\0" * (-len(o) % 512)
gz = lambda x: gzip.compress(x, mtime=0)
def gz_flags(x, flags, extra):
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return (b"\x1f\x8b\x08" + bytes([flags]) + b"\0\0\0\0\x02\x03" + extra + c.compress(x) + c.flush()
            + struct.pack("<II", zlib.crc32(x), len(x)))
base, bundle = members(parts[0]), members(parts[1])
B, U = gz(parts[0]), gz(parts[1])
cut = 0
while cut <= 4096:
    f = [int(parts[1][cut + 6 + 8 * i:cut + 14 + 8 * i], 16) for i in range(13)]
    cut += 110 + f[11]
    cut += -cut % 4 + f[6]
    cut += -cut % 4
cases = {
    "split": lambda: gz(parts[0][:1]) + gz(parts[0][1:]) + U,
    "split2": lambda: gz(parts[0][:4]) + gz(parts[0][4:] + parts[1]),
    "members3": lambda: B + gz(parts[1][:cut]) + gz(parts[1][cut:]),
    "nulpad": lambda: B + b"\0\0\0\0" + U,
    "trailzero": lambda: B + U + b"\0" * 8,
    "oldmagic": lambda: B + U[:1] + b"\x9e" + U[2:],
    "fextra": lambda: B + gz_flags(parts[1], 4, b"\x04\0SL\0\0"),
    "fextrafirst": lambda: gz_flags(parts[0], 4, b"\x04\0SL\0\0") + U,
    "devlink": lambda: gz(cpio(base + [["dev/x", 0o020600, 0, 0, 2, 1, 3, b""]])) + U,
    "sameino": lambda: gz(cpio(base + [["dev/x1", 0o020600, 0, 0, 1, 1, 3, b"", 50000], ["dev/x2", 0o020600, 0, 0, 1, 1, 3, b"", 50000]])) + U,
    "longlink": lambda: gz(cpio(base + [["etc/long", 0o120777, 0, 0, 1, 0, 0, b"a" * 4096 + b"\0"]])) + U,
    "widemode": lambda: gz(cpio(base + [["etc/x", 0o200644 | 0o100000, 0, 0, 1, 0, 0, b"x"]])) + U,
    "third": lambda: B + U + gz(cpio([["init", 0o100755, 0, 0, 1, 0, 0, b"#!/bin/sh\n"]])),
    "overlap": lambda: B + gz(cpio(bundle + [["etc/solis/debian-lib", 0o100644, 0, 0, 1, 0, 0, b"x"]])),
    "variant": lambda: B + gz(cpio([m if m[0] != "etc/solis/initramfs-variant" else m[:7] + [b"rescue\n"] for m in bundle])),
    "module": lambda: B + gz(cpio([m if not m[0].endswith(".ko") else m[:7] + [m[7] + b"x"] for m in bundle])),
    "basechanged": lambda: gz(cpio(base + [["etc/extra", 0o100644, 0, 0, 1, 0, 0, b"x"]])) + U,
    "dup": lambda: gz(cpio(base + [base[1]])) + U,
    "dotdot": lambda: gz(cpio(base + [["etc/../init2", 0o100644, 0, 0, 1, 0, 0, b"x"]])) + U,
    "abs": lambda: gz(cpio(base + [["/init2", 0o100644, 0, 0, 1, 0, 0, b"x"]])) + U,
    "hardlink": lambda: gz(cpio(base + [["etc/x", 0o100644, 0, 0, 2, 0, 0, b"x"]])) + U,
    "fifo": lambda: gz(cpio(base + [["etc/fifo", 0o010644, 0, 0, 1, 0, 0, b""]])) + U,
    "devnode": lambda: B + gz(cpio(bundle + [["etc/solis/disk", 0o060600, 0, 0, 1, 179, 0, b""]])),
    "owner": lambda: gz(cpio(base + [["etc/x", 0o100644, 1000, 1000, 1, 0, 0, b"x"]])) + U,
    "noparent": lambda: gz(cpio(base + [["nodir/x", 0o100644, 0, 0, 1, 0, 0, b"x"]])) + U,
    "linkparent": lambda: gz(cpio(base + [["via", 0o120777, 0, 0, 1, 0, 0, b"etc\0"], ["via/x", 0o100644, 0, 0, 1, 0, 0, b"x"]])) + U,
    "big": lambda: gz(cpio(base + [["etc/big", 0o100644, 0, 0, 1, 0, 0, b"\0" * (30 << 20)], ["etc/big2", 0o100644, 0, 0, 1, 0, 0, b"\0" * (30 << 20)]])) + U,
    "garbage": lambda: B + U + b"junk",
    "crc": lambda: gz(cpio(base, magic=b"070702")) + U,
    "padding": lambda: gz(cpio(base, pad=b"\1")) + U,
}
open(out, "wb").write(cases[want]())
PY2
for spec in "split:3 gzip members holding 2 archives" "split2:archive 2 does not start where gzip member 2 does" \
	"members3:3 gzip members holding 2 archives" "nulpad:not a valid gzip stream" \
	"trailzero:zero bytes after the gzip member at byte" "oldmagic:is not a gzip member (1f 8b 08, no flags)" \
	"fextra:is not a gzip member (1f 8b 08, no flags)" "fextrafirst:does not start with a gzip member" \
	"devlink:dev/x: 2 links (Linux would hard-link it)" "sameino:dev/x2: inode 0:0:50000 of another member" \
	"longlink:a symlink target of 4097 bytes" "widemode:is wider than the 16 bits Linux keeps" \
	"third:3 archives" "overlap:etc/solis/debian-lib: archive 2 replaces what is there already" \
	"variant:variant 'rescue' is not one of debian, debian_wifi" "module:is not this image's" \
	"basechanged:etc/solis/initramfs-id" "dup:twice in one archive" \
	"dotdot:is not canonical" "abs:is not canonical" "hardlink:etc/x: 2 links (Linux would hard-link it)" \
	"fifo:type 10000 is not allowed" "devnode:a device node outside dev/ of the base" \
	"owner:owner 1000:1000, not root" "noparent:its directory nodir is not there before it" \
	"linkparent:its directory via is not there before it" "big:unpacks to more than" \
	"garbage:not a valid gzip stream" "crc:not a newc (070701) archive" "padding:non-zero padding"; do
	k=${spec%%:*}
	python3 -I "$WORK/negfix.py" "$REF_IMG" "$WORK/neg.cpio.gz" "$k"
	"$MKBOOT" pack --zimage "$KW/arch/arm/boot/zImage" \
		--dtb "$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb" \
		--ramdisk "$WORK/neg.cpio.gz" -o "$WORK/neg-$k.img" > /dev/null 2>&1 || fail "cannot pack the $k fixture"
	rc=0
	err=$("$MKBOOT" identity "$WORK/neg-$k.img" 2>&1 > /dev/null) || rc=$?
	rm -f "$WORK/neg.cpio.gz" "$WORK/neg-$k.img"
	case "$rc:$err" in
	1:*"${spec#*:}"*) ;;
	*) fail "identity of the $k ramdisk: rc=$rc: $err" ;;
	esac
done
ok "identity refuses 30 malformed ramdisks: a gzip member ending inside an archive (1 byte into the first header, or 4 bytes in), an archive in two members, zero bytes between or after members, a later member in old gzip format or with a header field Linux does not skip (first member too), a hard-linked or inode-sharing device node, a symlink target Linux skips, a mode wider than 16 bits, a third archive, a bundle overwriting the base, another variant, a changed module, a changed base, duplicate, '..' and absolute names, hard links, FIFOs, device nodes outside dev/, non-root owners, a missing or symlinked parent, over 64 MiB unpacked, trailing data, 070702 and non-zero padding"

# Debian 13's armhf perl-base, gzip and coreutils (out/debian/rootfs, run
# under the qemu-arm binfmt handler): the same identities and the same bundle
ROOTFS=$K7/out/debian/rootfs
if [ -x "$ROOTFS/usr/bin/perl" ] && [ -e /proc/sys/fs/binfmt_misc/qemu-arm ] && unshare --user --map-root-user --mount true 2>/dev/null; then
	mkdir -p "$WORK/armhf"
	cp "$MKBOOT" "$REF_IMG" "$K7/out/initramfs_debian.cpio.gz" "$KW/arch/arm/boot/zImage" \
		"$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb" "$WORK/armhf/"
	grep '^KERNEL_NOTES=' "$WORK/boot_mainline7_debian_wifi.img.id" | cut -d= -f2 > "$WORK/armhf/notes.sha256"
	cp -r "$K7/out/modules-wifi-raw/lib/modules/$(cat "$KW/include/config/kernel.release")" "$WORK/armhf/mods"
	# shellcheck disable=SC2016
	unshare --user --map-root-user --mount sh -euc '
		R=$1 A=$2 K=$3
		mount -t tmpfs t "$R/mnt"
		mkdir "$R/mnt/a"
		mount --bind "$A" "$R/mnt/a"
		chroot "$R" /bin/sh -euc "
			cd /mnt/a
			perl mkbootimg_solis identity boot_mainline7_debian_wifi.img > armhf.id
			perl mkbootimg_solis cpio-id initramfs_debian.cpio.gz > armhf.cpio-id
			mkdir swap-d
			ln -s swap-gen swap-l
			perl mkbootimg_solis swap-path swap-l swap-d
			[ -L swap-d ] && [ -d swap-l ] && echo swapped > armhf.swap
			perl mkbootimg_solis pack-bundle --base initramfs_debian.cpio.gz --zimage zImage \
				--dtb mt6739-skyroam-solis-lite-wifi.dtb --notes-sha256 notes.sha256 --variant debian_wifi \
				--modules-dir mods --krel $K -o armhf-bundle.cpio.gz
			perl -e 1 2>/dev/null
		"' sh "$ROOTFS" "$WORK/armhf" "$(cat "$KW/include/config/kernel.release")"
	cmp -s "$WORK/armhf/armhf.id" "$WORK/boot_mainline7_debian_wifi.img.id" ||
		fail "Debian armhf perl reports another identity: $(cat "$WORK/armhf/armhf.id")"
	[ "$(cat "$WORK/armhf/armhf.cpio-id")" = "$(grep '^INITRAMFS_ID=' "$WORK/armhf/armhf.id" | cut -d= -f2)" ] ||
		fail "Debian armhf perl computes another base identity"
	[ "$(cat "$WORK/armhf/armhf.swap" 2>/dev/null)" = swapped ] || fail "Debian armhf perl did not exchange a directory and a link (swap-path)"
	python3 -I - "$REF_IMG" "$K7/out/initramfs_debian.cpio.gz" "$WORK/armhf/armhf-bundle.cpio.gz" <<'PY2' || fail "the bundle packed by Debian armhf perl differs from the image's"
import struct, sys
b = open(sys.argv[1], "rb").read()
ks, _, rs = struct.unpack_from("<III", b, 8)
r = b[2048 + -(-ks // 2048) * 2048:][:rs]
assert r == open(sys.argv[2], "rb").read() + open(sys.argv[3], "rb").read()
PY2
	ok "Debian 13 armhf perl-base/gzip/coreutils: the same identity, base identity and byte-identical bundle as on this host; swap-path exchanges a directory and a link (renameat2 382)"
else
	echo "  SKIP Debian 13 armhf run (needs out/debian/rootfs from debian/build.sh, binfmt qemu-arm and user namespaces)"
fi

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
DEB1=$WORK/deb1
fi
SYS_DEB=$(basename "$DEB1"/solis-system_*_armhf.deb)
SYS_VER=${SYS_DEB#solis-system_}
SYS_VER=${SYS_VER%_armhf.deb}
KI_DEB=$(find "$DEB1" -maxdepth 1 -name 'linux-image-*_armhf.deb' ! -name 'linux-image-solis_*' -printf '%f\n')
KREL=${KI_DEB#linux-image-}
KREL=${KREL%%_*}
[ -n "$KREL" ] && [ -f "$DEB1/$KI_DEB" ] || fail "no single linux-image-<krel> package in $DEB1"
if [ -z "$DEBS" ] && [ "$KREL" != "$(cat "$KW/include/config/kernel.release")" ]; then
	fail "linux-image-$KREL is not the local kernel build $(cat "$KW/include/config/kernel.release")"
fi

echo "== 5. Simulate on-device dpkg install + postinst.d hook + DKMS extra module + postrm.d"
SIM="$WORK/root"
mkdir -p "$SIM"
for deb in "$DEB1"/*.deb; do
	(
		cd "$WORK"
		rm -rf unpack && mkdir unpack && cd unpack
		ar x "$deb"
		[ "$(cat debian-binary)" = "2.0" ]
		tar -xJf data.tar.xz -C "$SIM"
	)
done
ok "all 4 .deb packages (solis-system, solis-archive-keyring, linux-image, linux-image-solis) have valid ar/control/data layout"

# Verify linux-image-solis metapackage pins the built linux-image-<krel> and solis-system
(
	cd "$WORK"
	rm -rf unpack_meta && mkdir unpack_meta && cd unpack_meta
	ar x "$DEB1"/linux-image-solis_*_armhf.deb
	tar -xzf control.tar.gz
	grep -qx "Package: linux-image-solis" control
	grep -q "^Depends: linux-image-${KREL} (= .*), solis-system (>= ${SYS_VER})$" control
)
ok "linux-image-solis metapackage depends on exact linux-image-${KREL} version and solis-system"

# Verify solis-archive-keyring ships pinned VERSION, public-only keyring, DEB822 source, and conffiles
KR_PIN_VER=$(tr -d '\r\n' < "$HERE/solis-archive-keyring/VERSION")
(
	cd "$WORK"
	rm -rf unpack_kr && mkdir unpack_kr && cd unpack_kr
	ar x "$DEB1"/solis-archive-keyring_*_all.deb
	tar -xzf control.tar.gz
	grep -qx "Package: solis-archive-keyring" control
	grep -qx "Version: ${KR_PIN_VER}" control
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

# Verify solis-system postinst preserves user-edited configs, migrates only legacy MOTD,
# cleans retired r24/r25 failsafe/boot-report/rtc-clock enablement links and old /usr/local/sbin symlinks,
# while leaving admin-owned files in /usr/local untouched.
mkdir -p "$SIM/etc/solis" "$SIM/etc/systemd/system/sysinit.target.wants" "$SIM/etc/systemd/system/timers.target.wants" "$SIM/usr/local/sbin"
printf 'CUSTOM_WIFI=keep\n' > "$SIM/etc/solis/wifi.conf"
printf 'CUSTOM_MOTD\n' > "$SIM/etc/motd"
ln -sf /etc/systemd/system/solis-failsafe.service "$SIM/etc/systemd/system/sysinit.target.wants/solis-failsafe.service"
ln -sf /etc/systemd/system/solis-rtc-clock.service "$SIM/etc/systemd/system/sysinit.target.wants/solis-rtc-clock.service"
ln -sf /etc/systemd/system/solis-boot-report.timer "$SIM/etc/systemd/system/timers.target.wants/solis-boot-report.timer"
ln -sf /etc/systemd/system/solis-wifi.timer "$SIM/etc/systemd/system/timers.target.wants/solis-wifi.timer"
ln -sf /etc/systemd/system/solis-bt.timer "$SIM/etc/systemd/system/timers.target.wants/solis-bt.timer"
ln -sf /usr/local/lib/solis/wifi "$SIM/usr/local/sbin/solis-wifi"
ln -sf /usr/local/lib/solis/bt "$SIM/usr/local/sbin/solis-bt"
printf '#!/bin/sh\necho admin\n' > "$SIM/usr/local/sbin/my-admin-tool"
(
	cd "$WORK"
	rm -rf unpack_sys && mkdir unpack_sys && cd unpack_sys
	ar x "$DEB1/$SYS_DEB"
	tar -xzf control.tar.gz
	SOLIS_ROOT="$SIM" sh ./postinst configure 1.0-solis31
)
grep -q '^CUSTOM_WIFI=keep$' "$SIM/etc/solis/wifi.conf"
[ -f "$SIM/etc/solis/charge.conf" ]
[ "$(stat -c '%a' "$SIM/etc/solis/bt.conf")" = "600" ]
grep -q '^CUSTOM_MOTD$' "$SIM/etc/motd"
[ -L "$SIM/usr/sbin/solis-wifi" ] && [ -L "$SIM/usr/sbin/solis-bt" ]
[ ! -L "$SIM/etc/systemd/system/sysinit.target.wants/solis-failsafe.service" ]
[ ! -L "$SIM/etc/systemd/system/sysinit.target.wants/solis-rtc-clock.service" ]
[ ! -L "$SIM/etc/systemd/system/timers.target.wants/solis-boot-report.timer" ]
[ ! -L "$SIM/etc/systemd/system/timers.target.wants/solis-wifi.timer" ]
[ ! -L "$SIM/etc/systemd/system/timers.target.wants/solis-bt.timer" ]
[ "$(readlink "$SIM/etc/systemd/system/multi-user.target.wants/solis-wifi.service")" = "/etc/systemd/system/solis-wifi.service" ]
[ "$(readlink "$SIM/etc/systemd/system/multi-user.target.wants/solis-bt.service")" = "/etc/systemd/system/solis-bt.service" ]
[ ! -L "$SIM/usr/local/sbin/solis-wifi" ] && [ ! -L "$SIM/usr/local/sbin/solis-bt" ]
[ -f "$SIM/usr/local/sbin/my-admin-tool" ]
[ -L "$SIM/etc/systemd/system/multi-user.target.wants/solis-grow-root.service" ]
# Subsequent upgrade respects admin disabling solis-wifi.service
rm -f "$SIM/etc/systemd/system/multi-user.target.wants/solis-wifi.service"
(
	cd "$WORK/unpack_sys"
	SOLIS_ROOT="$SIM" sh ./postinst configure 1.0-solis32
)
[ ! -L "$SIM/etc/systemd/system/multi-user.target.wants/solis-wifi.service" ]
# Masked old timer (/dev/null symlink OR 0-byte regular file) with wants-link
# must NOT enable the new service, even when dpkg unpack removes the obsolete
# /etc/systemd/system/*.timer path before postinst.
MKMASK="$WORK/sim-masked-timer"
mkdir -p "$MKMASK/etc/systemd/system/timers.target.wants"
cp "$SIM/etc/systemd/system/solis-bt.service" "$MKMASK/etc/systemd/system/solis-bt.service"
cp "$SIM/etc/systemd/system/solis-wifi.service" "$MKMASK/etc/systemd/system/solis-wifi.service"
ln -sf /dev/null "$MKMASK/etc/systemd/system/solis-bt.timer"
: > "$MKMASK/etc/systemd/system/solis-wifi.timer"
ln -sf /etc/systemd/system/solis-bt.timer "$MKMASK/etc/systemd/system/timers.target.wants/solis-bt.timer"
ln -sf /etc/systemd/system/solis-wifi.timer "$MKMASK/etc/systemd/system/timers.target.wants/solis-wifi.timer"
(
	cd "$WORK/unpack_sys"
	SOLIS_ROOT="$MKMASK" sh ./preinst upgrade 1.0-solis31
	rm -f "$MKMASK/etc/systemd/system/solis-bt.timer" "$MKMASK/etc/systemd/system/solis-wifi.timer"
	SOLIS_ROOT="$MKMASK" sh ./postinst configure 1.0-solis31
)
[ ! -L "$MKMASK/etc/systemd/system/timers.target.wants/solis-bt.timer" ]
[ ! -L "$MKMASK/etc/systemd/system/multi-user.target.wants/solis-bt.service" ]
[ ! -e "$MKMASK/var/lib/solis/.solis-bt.timer-masked" ]
[ ! -L "$MKMASK/etc/systemd/system/timers.target.wants/solis-wifi.timer" ]
[ ! -L "$MKMASK/etc/systemd/system/multi-user.target.wants/solis-wifi.service" ]
[ ! -e "$MKMASK/var/lib/solis/.solis-wifi.timer-masked" ]
ok "solis-system postinst preserved user configs, retired old unit/timer links, migrated wifi/bt to direct services (respecting masked timers and later disable), kept admin /usr/local files"

APT_T="$SIM/usr/share/solis-system/solis-apt.sources.example"
for line in 'Types: deb' 'URIs: https://rmarchei.github.io/solis-lite-linux/' 'Suites: trixie' \
	'Components: main' 'Architectures: armhf' 'Signed-By: /usr/share/keyrings/solis-archive-keyring.pgp'; do
	grep -qxF "$line" "$APT_T" || fail "solis-apt.sources.example lacks '$line'"
done
[ "$(stat -c '%a' "$APT_T")" = 644 ]
(
	cd "$WORK"
	rm -rf unpack_sys_list && mkdir unpack_sys_list && cd unpack_sys_list
	ar x "$DEB1/$SYS_DEB"
	if tar -tJf data.tar.xz | grep -qE 'etc/apt/sources\.list\.d/|usr/share/keyrings/'; then
		fail "solis-system must not enable apt sources or install keyrings itself"
	fi
)
ok "solis-system ships the inactive DEB822 template solis-apt.sources.example and enables nothing"

# What direct mode needs from solis-system: /usr/sbin/solis-grow-root,
# /usr/bin/solis-battery, standard /usr FHS paths (nothing under /usr/local);
# the generator mask is no file of the package (dpkg never owns or replaces
# anything at the mask path).
(
	cd "$WORK"
	rm -rf unpack_payload && mkdir unpack_payload && cd unpack_payload
	ar x "$DEB1/$SYS_DEB"
	tar -xJf data.tar.xz
	tar -xzf control.tar.gz
	if tar -tJf data.tar.xz | grep -q 'system-generators'; then exit 1; fi
	if tar -tJf data.tar.xz | grep -q '\./usr/local/'; then exit 1; fi
	if tar -tJf data.tar.xz | grep -qE 'solis-failsafe|solis-cutover-check|solis-boot-report|solis-rtc-clock'; then exit 1; fi
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/bin/solis$'
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/lib/solis/setup$'
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/lib/solis/ssh-keys$'
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/sbin/solis-bootimg$'
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/sbin/solis-led$'
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/sbin/solis-grow-root$'
	tar -tvJf data.tar.xz | grep -q '^-rwxr-xr-x .* \./usr/bin/solis-battery$'
	tar -tvJf data.tar.xz | grep -q '^-rw-r--r-- .* \./etc/systemd/system/solis-grow-root\.service$'
	tar -tvJf data.tar.xz | grep -q '^drwxr-x--- .* \./etc/sudoers\.d/$'
	tar -tvJf data.tar.xz | grep -q '^-r--r----- .* \./etc/sudoers\.d/solis$'
	grep -qx "Provides: solis-boot-tools (= ${SYS_VER})" control
	grep -qx "Replaces: solis-boot-tools (<< ${SYS_VER})" control
	grep -qx "Conflicts: solis-boot-tools (<< ${SYS_VER})" control
	grep -qx '/etc/sudoers.d/solis' conffiles
	grep -qx 'solis ALL=(ALL:ALL) NOPASSWD: ALL' etc/sudoers.d/solis
	[ -x postinst ] && [ -x postrm ]
)
ok "solis-system $SYS_VER payload: unified armhf package replacing solis-boot-tools, standard /usr paths (no /usr/local), 'solis' CLI + setup + ssh-keys, no retired failsafe/cutover/boot-report/rtc-clock"

# Verify solis-led CLI against a mock 15-LED ET6034A sysfs tree
LEDT="$WORK/led-test"
mkdir -p "$LEDT/leds" "$LEDT/net/wlan0" "$LEDT/etc"
printf 'up\n' > "$LEDT/net/wlan0/operstate"
printf 'LED_BATTERY_IDLE=auto\nPOWERBTN_HOLD_ACTION=poweroff\n' > "$LEDT/etc/power.conf"
for _l in state_bar0 state_bar1 state_bar2 state_bar3 state_bar4 state_bar5 state_bar6 state_bar7 state_red; do
	mkdir -p "$LEDT/leds/$_l"
	printf '0\n' > "$LEDT/leds/$_l/brightness"
	printf '20\n' > "$LEDT/leds/$_l/max_brightness"
	printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/$_l/trigger"
	for _a in delay_on delay_off pattern repeat device_name link tx rx; do : > "$LEDT/leds/$_l/$_a"; done
done
for _l in signal_white data_white wifi_white; do
	mkdir -p "$LEDT/leds/$_l"
	printf '0\n' > "$LEDT/leds/$_l/brightness"
	# Simulate older kernels that report 255; solis-led must still clamp ET6034A icons to 127
	printf '255\n' > "$LEDT/leds/$_l/max_brightness"
	printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/$_l/trigger"
	for _a in delay_on delay_off pattern repeat device_name link tx rx; do : > "$LEDT/leds/$_l/$_a"; done
done
for _l in signal_red data_red wifi_red; do
	mkdir -p "$LEDT/leds/$_l"
	printf '0\n' > "$LEDT/leds/$_l/brightness"
	printf '127\n' > "$LEDT/leds/$_l/max_brightness"
	printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/$_l/trigger"
	for _a in delay_on delay_off pattern repeat device_name link tx rx; do : > "$LEDT/leds/$_l/$_a"; done
done
mkdir -p "$LEDT/leds/other_drv"
printf '1\n' > "$LEDT/leds/other_drv/brightness"
printf '1\n' > "$LEDT/leds/other_drv/max_brightness"
printf 'none [default-on]\n' > "$LEDT/leds/other_drv/trigger"
solis_led_run() {
	SOLIS_LED_DIR="$LEDT/leds" \
	SOLIS_LED_MANUAL="$LEDT/manual" \
	SOLIS_LED_RESTORE="$LEDT/restore" \
	SOLIS_LED_POWER_CONF="$LEDT/etc/power.conf" \
	SOLIS_LED_NET_DIR="$LEDT/net" \
	SOLIS_LED_WIFI_DISABLED="$LEDT/wifi-disabled" \
		sh "$WORK/unpack_payload/usr/sbin/solis-led" "$@"
}
solis_led_run status | grep -q '^Mode: auto '
solis_led_run triggers | grep -q 'pattern'
# Unmanaged LED does not pause solis-status manual lock, and clamps to 7-bit 127 max
solis_led_run set signal_white 100% >/dev/null
[ "$(cat "$LEDT/leds/signal_white/brightness")" = 127 ]
[ ! -e "$LEDT/manual" ]
# Managed LEDs pause solis-status and scale percentages across max=20 and 7-bit max=127
solis_led_run set all 50% >/dev/null
[ -e "$LEDT/manual" ]
[ "$(cat "$LEDT/leds/state_bar0/brightness")" = 10 ]
[ "$(cat "$LEDT/leds/wifi_white/brightness")" = 64 ]
solis_led_run set all 1% >/dev/null
[ "$(cat "$LEDT/leds/state_bar0/brightness")" = 1 ]
[ "$(cat "$LEDT/leds/wifi_white/brightness")" = 1 ]
# Ring count + aliases
solis_led_run ring 3 100% >/dev/null
[ "$(cat "$LEDT/leds/state_bar0/brightness")" = 20 ]
[ "$(cat "$LEDT/leds/state_bar2/brightness")" = 20 ]
[ "$(cat "$LEDT/leds/state_bar3/brightness")" = 0 ]
solis_led_run set bar0,bar7 dim >/dev/null
[ "$(cat "$LEDT/leds/state_bar0/brightness")" = 3 ]
[ "$(cat "$LEDT/leds/state_bar7/brightness")" = 3 ]
# Kernel triggers: blink, breathe, netdev (re-seed mock trigger list since regular files overwrite)
printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/signal_white/trigger"
solis_led_run blink signal_white 150 350 50% >/dev/null
[ "$(cat "$LEDT/leds/signal_white/trigger")" = timer ]
[ "$(cat "$LEDT/leds/signal_white/delay_on")" = 150 ]
[ "$(cat "$LEDT/leds/signal_white/delay_off")" = 350 ]
[ "$(cat "$LEDT/leds/signal_white/brightness")" = 64 ]
printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/state_bar0/trigger"
solis_led_run breathe state_bar0 1600 100% >/dev/null
[ "$(cat "$LEDT/leds/state_bar0/trigger")" = pattern ]
[ "$(cat "$LEDT/leds/state_bar0/repeat")" = -1 ]
[ "$(cat "$LEDT/leds/state_bar0/pattern")" = "0 800 20 800" ]
printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/signal_red/trigger"
solis_led_run netdev signal_red wlan0 traffic 25% >/dev/null
[ "$(cat "$LEDT/leds/signal_red/trigger")" = netdev ]
[ "$(cat "$LEDT/leds/signal_red/device_name")" = wlan0 ]
[ "$(cat "$LEDT/leds/signal_red/link")" = 1 ]
[ "$(cat "$LEDT/leds/signal_red/tx")" = 1 ]
[ "$(cat "$LEDT/leds/signal_red/rx")" = 1 ]
[ "$(cat "$LEDT/leds/signal_red/brightness")" = 32 ]
printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/signal_white/trigger"
solis_led_run heartbeat signal_white 40% >/dev/null
[ "$(cat "$LEDT/leds/signal_white/trigger")" = heartbeat ]
[ "$(cat "$LEDT/leds/signal_white/brightness")" = 51 ]
# Idle policy read/write preserves other keys in power.conf
solis_led_run idle dim >/dev/null
[ "$(solis_led_run idle)" = "LED_BATTERY_IDLE=dim" ]
grep -qx 'POWERBTN_HOLD_ACTION=poweroff' "$LEDT/etc/power.conf"
# Auto restores Solis triggers only (leaves unrelated LEDs alone), requests status restore, removes manual lock
printf 'none [default-on]\n' > "$LEDT/leds/other_drv/trigger"
solis_led_run auto >/dev/null
[ ! -e "$LEDT/manual" ]
[ -e "$LEDT/restore" ]
[ "$(cat "$LEDT/leds/other_drv/trigger")" = "none [default-on]" ]
[ "$(cat "$LEDT/leds/signal_white/brightness")" = 0 ]
[ "$(cat "$LEDT/leds/signal_red/brightness")" = 0 ]
[ "$(cat "$LEDT/leds/wifi_white/brightness")" = 64 ]
[ "$(cat "$LEDT/leds/wifi_red/brightness")" = 0 ]
# Interactive test sweep walks all 15 LEDs (icons at 64/127, never 128/0x80) and restores auto mode on exit
LED_TEST_OUT=$(solis_led_run test 0.02)
printf '%s\n' "$LED_TEST_OUT" | grep -q 'signal_white   (64/127)'
printf '%s\n' "$LED_TEST_OUT" | grep -q 'wifi_red       (64/127)'
[ ! -e "$LEDT/manual" ]
[ "$(cat "$LEDT/leds/wifi_white/brightness")" = 64 ]
# Negative fail-closed checks (rejects bad values/targets without touching LEDs)
printf '[none] timer heartbeat pattern netdev\n' > "$LEDT/leds/signal_white/trigger"
if solis_led_run set state_bar0 25 >/dev/null 2>&1; then fail "solis-led accepted brightness > max_brightness"; fi
if solis_led_run set signal_white 128 >/dev/null 2>&1; then fail "solis-led accepted 128 (> 7-bit 127 max) on ET6034A icon LED"; fi
if solis_led_run set wifi_white,bogus 50% >/dev/null 2>&1; then fail "solis-led accepted unknown LED in list"; fi
if solis_led_run set ../etc 10 >/dev/null 2>&1; then fail "solis-led accepted path traversal target"; fi
if solis_led_run set bar0, 10 >/dev/null 2>&1; then fail "solis-led accepted trailing comma target"; fi
if solis_led_run blink signal_white 0 500 >/dev/null 2>&1; then fail "solis-led accepted 0ms blink delay"; fi
if solis_led_run breathe signal_white 50 >/dev/null 2>&1; then fail "solis-led accepted <200ms breathe period"; fi
if solis_led_run netdev signal_white nonexistent0 >/dev/null 2>&1; then fail "solis-led accepted missing netdev interface"; fi
if solis_led_run trigger signal_white bogus_trig >/dev/null 2>&1; then fail "solis-led accepted unsupported trigger"; fi
[ "$(cat "$LEDT/leds/wifi_white/brightness")" = 64 ]
[ ! -e "$LEDT/manual" ]
ok "solis-led controls all 15 LEDs (groups, aliases, %, ring, blink, breathe, netdev, idle, auto/manual isolation, fail-closed validation)"

# The mask as postinst and postrm keep it, run against test roots: made in
# /etc only where nothing is, as a symlink to the package's empty file (a mask
# for systemd); removed on remove/purge only while it is that symlink, so an
# administrator's file, an own mask before install or one put in its place
# afterwards (even an equal symlink to /dev/null) stays
G=etc/systemd/system-generators/systemd-gpt-auto-generator
OWN=/usr/share/solis-system/gpt-auto-generator.mask
CTL="$WORK/unpack_payload"
[ -f "$CTL/${OWN#/}" ] && [ ! -s "$CTL/${OWN#/}" ] || fail "solis-system does not ship the empty $OWN"
mask_root() { # mask_root <name>: an empty root for the maintainer scripts
	rm -rf "${WORK:?}/mask-$1"
	mkdir -p "$WORK/mask-$1"
	echo "$WORK/mask-$1"
}
MR=$(mask_root fresh)
SOLIS_ROOT="$MR" sh "$CTL/postinst" configure
[ "$(readlink "$MR/$G")" = "$OWN" ]
SOLIS_ROOT="$MR" sh "$CTL/postrm" upgrade
[ "$(readlink "$MR/$G")" = "$OWN" ]
SOLIS_ROOT="$MR" sh "$CTL/postinst" configure 1.0-solis24
[ "$(readlink "$MR/$G")" = "$OWN" ]
SOLIS_ROOT="$MR" sh "$CTL/postrm" remove
[ ! -e "$MR/$G" ] && [ ! -L "$MR/$G" ]
SOLIS_ROOT="$MR" sh "$CTL/postrm" purge
MR=$(mask_root admin)
mkdir -p "$MR/etc/systemd/system-generators"
printf '#!/bin/sh\nexit 0\n' > "$MR/$G"
OV_SHA=$(sha256sum < "$MR/$G")
SOLIS_ROOT="$MR" sh "$CTL/postinst" configure
[ "$(sha256sum < "$MR/$G")" = "$OV_SHA" ]
SOLIS_ROOT="$MR" sh "$CTL/postrm" remove
SOLIS_ROOT="$MR" sh "$CTL/postrm" purge
[ "$(sha256sum < "$MR/$G")" = "$OV_SHA" ]
MR=$(mask_root ownmask)
mkdir -p "$MR/etc/systemd/system-generators"
ln -s /dev/null "$MR/$G"
SOLIS_ROOT="$MR" sh "$CTL/postinst" configure
SOLIS_ROOT="$MR" sh "$CTL/postrm" purge
[ "$(readlink "$MR/$G")" = /dev/null ]
MR=$(mask_root replaced)
SOLIS_ROOT="$MR" sh "$CTL/postinst" configure
[ "$(readlink "$MR/$G")" = "$OWN" ]
rm "$MR/$G"
ln -s /dev/null "$MR/$G"
SOLIS_ROOT="$MR" sh "$CTL/postrm" remove
SOLIS_ROOT="$MR" sh "$CTL/postrm" purge
[ "$(readlink "$MR/$G")" = /dev/null ]
ok "solis-system postinst masks the generator in /etc where nothing is (a symlink to its empty file), postrm removes only that; an administrator's file, own mask, or a /dev/null mask put in its place later stays"

# 50-solis-listen.conf is seeded by postinst if absent and preserved across reinstall/upgrade
SH=$(mask_root ssh-listen)
mkdir -p "$SH/usr/share/solis-system/defaults/sshd"
cp "$K7/debian/overlay/etc/ssh/sshd_config.d/50-solis-listen.conf" "$SH/usr/share/solis-system/defaults/sshd/50-solis-listen.conf"
SOLIS_ROOT="$SH" sh "$CTL/postinst" configure
grep -qx 'ListenAddress 172.16.42.1' "$SH/etc/ssh/sshd_config.d/50-solis-listen.conf"
printf '# ListenAddress 172.16.42.1  # disabled by solis setup\n' > "$SH/etc/ssh/sshd_config.d/50-solis-listen.conf"
SOLIS_ROOT="$SH" sh "$CTL/postinst" configure 1.0-solis26
! grep -qx 'ListenAddress 172.16.42.1' "$SH/etc/ssh/sshd_config.d/50-solis-listen.conf"
grep -q 'disabled by solis setup' "$SH/etc/ssh/sshd_config.d/50-solis-listen.conf"
ok "solis-system postinst seeds 50-solis-listen.conf when absent and preserves custom Wi-Fi SSH choice across upgrades"

# Debian backports resolver in build-deb.sh selects epoch-prefixed multi-series latest without host dpkg
python3 - "$HERE/make-apt-repo.py" "$WORK" <<'PY2'
import functools, importlib.machinery, importlib.util, lzma, pathlib, re, sys
loader = importlib.machinery.SourceFileLoader("make_apt_repo", sys.argv[1])
spec = importlib.util.spec_from_loader("make_apt_repo", loader)
mar = importlib.util.module_from_spec(spec)
loader.exec_module(mar)
idx = pathlib.Path(sys.argv[2]) / "Packages-mock.xz"
with lzma.open(idx, "wt", encoding="utf-8") as fh:
    fh.write(
        "Package: linux-source-7.3\nVersion: 7.3.4-1~bpo13+1\nFilename: pool/main/l/linux/linux-source-7.3.deb\nSHA256: " + "a"*64 + "\n\n"
        "Package: linux-source-7.4\nVersion: 1:7.4.1-1~bpo13+1\nFilename: pool/main/l/linux/linux-source-7.4.deb\nSHA256: " + "b"*64 + "\n\n"
    )
text = lzma.open(idx, "rt", encoding="utf-8").read()
pkg_re = re.compile(r"^linux-source-[0-9]+\.[0-9]+$")
cands = []
for stanza in text.split("\n\n"):
    kv = dict(line.split(": ", 1) for line in stanza.splitlines() if ": " in line and not line.startswith(" "))
    if pkg_re.match(kv.get("Package", "")):
        cands.append(kv)
cands.sort(key=functools.cmp_to_key(lambda a, b: mar.version_cmp(a["Version"], b["Version"])))
pick = cands[-1]
assert pick["Package"] == "linux-source-7.4" and pick["Version"] == "1:7.4.1-1~bpo13+1", pick
assert ":" not in pick["Version"].split(":", 1)[-1]
PY2
ok "backports version resolver uses pure-Python version_cmp (no host dpkg) and handles epoch-prefixed multi-series Packages.xz"

# solis-grow-root's decisions: an error of the resize or of the flush is a
# failure whatever the block count says, partial growth is exit 2, and the
# board checks and superblock rules refuse what is not the pinned userdata
perl -I"$K7/debian/overlay/usr/sbin" -e '
	use strict; use warnings;
	require "solis-grow-root";
	my %b = (cur => 786432, want => 1411067, bs => 4096);
	my @r = outcome(%b, now => 1411067, ioctl_ok => 0, ioctl_err => "EIO", sync_ok => 1, sync_err => "");
	die "ioctl error masked" unless $r[0] == 1 && $r[1] =~ /failed: EIO/ && $r[1] =~ /1411067 of 1411067/;
	@r = outcome(%b, now => 1411067, ioctl_ok => 1, ioctl_err => "", sync_ok => 0, sync_err => "sync -f / exit 1");
	die "flush error masked" unless $r[0] == 1 && $r[1] =~ /flushing/;
	@r = outcome(%b, now => 1000000, ioctl_ok => 1, ioctl_err => "", sync_ok => 1, sync_err => "");
	die "partial growth" unless $r[0] == 2;
	@r = outcome(%b, now => 1411067, ioctl_ok => 1, ioctl_err => "", sync_ok => 1, sync_err => "");
	die "full growth" unless $r[0] == 0;
	@r = outcome(%b, now => 786432, ioctl_ok => 1, ioctl_err => "", sync_ok => 1, sync_err => "");
	die "no growth" unless $r[0] == 1;
	@r = outcome(%b, now => 1411067, ioctl_ok => 1, ioctl_err => "", sync_ok => 1, sync_err => "",
		post_err => "block size 1024 and label \x27x\x27, it had 4096 and \x27solis-debian\x27");
	die "read-back error masked" unless $r[0] == 1 && $r[1] =~ /read back afterwards: block size 1024/;
	@r = outcome(%b, now => undef, ioctl_ok => 1, ioctl_err => "", sync_ok => 1, sync_err => "", post_err => "cannot read the superblock");
	die "unreadable read-back" unless $r[0] == 1 && $r[1] =~ /now has \? of 1411067/;
	die "no syncfs number for this host" unless defined syncfs_nr();
	my $sb = "\0" x 1024;
	substr($sb, 0x38, 2) = pack("v", 0xEF53); substr($sb, 0x04, 4) = pack("V", 786432);
	substr($sb, 0x18, 4) = pack("V", 2); substr($sb, 0x5C, 4) = pack("V", 4);
	substr($sb, 0xE0, 4) = pack("V", 8); substr($sb, 0x78, 12) = "solis-debian";
	my @s = sb_info($sb);
	die "good superblock" unless !defined $s[3] && $s[0] == 4096 && $s[1] == 786432 && $s[2] eq "solis-debian";
	my $x = $sb; substr($x, 0xE4, 4) = pack("V", 0x0801);
	die "external journal device number accepted" unless defined((sb_info($x))[3]);
	$x = $sb; substr($x, 0xD0, 1) = "\1";
	die "journal UUID accepted" unless defined((sb_info($x))[3]);
	$x = $sb; substr($x, 0x60, 4) = pack("V", 8);
	die "journal_dev incompat accepted" unless defined((sb_info($x))[3]);
	my %sys = ("/sys/class/block/mmcblk0p33/dev" => "179:33", "/sys/block/mmcblk0/mmcblk0p33/partition" => 33,
		"/sys/class/block/mmcblk0p33/partition" => 33, "/sys/block/mmcblk0/queue/logical_block_size" => 512,
		"/sys/class/block/mmcblk0p33/start" => 3948544, "/sys/class/block/mmcblk0p33/size" => 11288543,
		"/sys/block/mmcblk0/write_window" => "3948544 11288543", "/sys/block/mmcblk0/force_ro" => 0,
		"/sys/class/block/mmcblk0p33/ro" => 0);
	$sys{"/sys/class/block/mmcblk0p$_/uevent"} = "MAJOR=179\nPARTNAME=" . ($_ == 33 ? "userdata" : "p$_") for 1 .. 34;
	my $rdev = (179 << 8) | 33;
	my $rd = sub { my %t = @_; sub { exists $t{$_[0]} ? $t{$_[0]} : $sys{$_[0]} } };
	die "pinned board refused: " . board_check($rd->(), $rdev) if defined board_check($rd->(), $rdev);
	die "moved partition" unless (board_check($rd->("/sys/class/block/mmcblk0p33/start" => 3950592), $rdev) // "") =~ /expected the board/;
	die "wrong window" unless (board_check($rd->("/sys/block/mmcblk0/write_window" => "0 1"), $rdev) // "") =~ /write window/;
	die "second userdata" unless (board_check($rd->("/sys/class/block/mmcblk0p32/uevent" => "PARTNAME=userdata"), $rdev) // "") =~ /2 partitions/;
	die "wrong device" unless (board_check($rd->(), (179 << 8) | 34) // "") =~ /is device/;
	die "locked" unless (board_check($rd->("/sys/block/mmcblk0/force_ro" => 1), $rdev) // "") =~ /not writable/;
'
ok "solis-grow-root: resize, flush or read-back errors never reported as success, partial growth exit 2, external journals, wrong window, device, geometry or a second userdata refused"

# solis-boot-tools carries this source's stage 3 base initramfs, the copy
# build.sh put into the boot images: its members, listed from the archive,
# include the executable ARM solis-guard and the identity that matches the
# rest of the archive, and nothing bound to a kernel (no notes, no variant,
# no modules); and the list of this release's reference images
(
	cd "$WORK"
	rm -rf unpack_bt && mkdir unpack_bt && cd unpack_bt
	ar x "$DEB1"/solis-system_*_armhf.deb
	tar -xJf data.tar.xz
	[ -n "$DEBS" ] || cmp -s usr/lib/solis-boot/initramfs_debian.cpio.gz "$K7/out/initramfs_debian.cpio.gz"
	[ -n "$DEBS" ] || cmp -s usr/lib/solis-boot/reference-images.sha256 "$K7/SHA256SUMS"
	id=$("$MKBOOT" cpio-id usr/lib/solis-boot/initramfs_debian.cpio.gz)
	python3 -I - usr/lib/solis-boot/initramfs_debian.cpio.gz "$id" <<'PY2'
import gzip, struct, sys
b = gzip.decompress(open(sys.argv[1], "rb").read())
members, pos = {}, 0
while pos < len(b):
    if b[pos] == 0:
        pos += 1
        continue
    assert b[pos:pos + 6] == b"070701", pos
    f = [int(b[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
    name = b[pos + 110:pos + 109 + f[11]].decode()
    d = pos + 110 + f[11]
    d += -d % 4
    members[name] = (f[1], b[d:d + f[6]])
    pos = d + f[6]
    pos += -pos % 4
    if name == "TRAILER!!!":
        break
mode, g = members["usr/local/bin/solis-guard"]
assert mode == 0o100755 and g[:4] == b"\x7fELF" and struct.unpack_from("<H", g, 18)[0] == 40, oct(mode)
mode, i = members["etc/solis/initramfs-id"]
assert mode == 0o100644 and i == (sys.argv[2] + "\n").encode(), (i, sys.argv[2])
assert b"deb_attach_direct()" in members["etc/solis/debian-lib"][1]
assert b"solis-guard measure /" in members["init"][1] and members["init"][0] == 0o100755
for n in ("etc/solis/kernel-notes.sha256", "etc/solis/initramfs-variant", "etc/solis/boot-bundle.id"):
    assert n not in members, n
assert not any(n.startswith("lib/modules/") for n in members)
PY2
)
ok "solis-system ships a stage 3 base initramfs (solis-guard 0755 ARM ELF, initramfs-id equal to its identity, /init measuring the tree, nothing bound to a kernel)"
[ -n "$DEBS" ] || ok "solis-system's base initramfs is out/initramfs_debian.cpio.gz and its reference-images.sha256 is SHA256SUMS"

# Dynamic MOTD never shows retired FAILSAFE ARMED warning and lists everyday commands
if SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "FAILSAFE ARMED"; then
	echo "FAIL: 20-solis still printed retired FAILSAFE ARMED warning" >&2
	exit 1
fi
SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "solis setup"
SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "solis status"
SOLIS_ROOT="$SIM" "$SIM/etc/update-motd.d/20-solis" | grep -q "solis upgrade"
ok "dynamic /etc/update-motd.d/20-solis has no failsafe nag and lists solis setup + solis status"

[ ! -e "$SIM/usr/lib/solis-kernel/$KREL/modules_wifi.cpio.gz" ] || fail "the kernel package still ships a prebuilt modules archive"
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postinst.d/zz-solis-bootimg" "$KREL" "/boot/vmlinuz-$KREL" >/dev/null
CAND_REF=$WORK/cand-ref.img
cp "$SIM/var/lib/solis/pending-boot/candidate.img" "$CAND_REF"
cmp -s "$CAND_REF" "$SIM/boot/solis-boot-$KREL.img"
(cd "$SIM/var/lib/solis/pending-boot" && sha256sum -c --quiet candidate.sha256)
"$MKBOOT" check "$CAND_REF" >/dev/null
"$MKBOOT" identity "$CAND_REF" > "$WORK/cand.id"
grep -qx "LAYOUT=dual" "$WORK/cand.id" && grep -qx "VARIANT=debian_wifi" "$WORK/cand.id" && grep -qx "KERNEL_RELEASE=$KREL" "$WORK/cand.id" ||
	fail "candidate.img identity: $(tr '\n' ' ' < "$WORK/cand.id")"
grep -qx "BOOT_BUNDLE_ID=$(grep '^BOOT_BUNDLE_ID=' "$WORK/cand.id" | cut -d= -f2)" "$SIM/var/lib/solis/pending-boot/candidate.meta"
grep -qx "VARIANT=debian_wifi" "$SIM/var/lib/solis/pending-boot/candidate.meta"
ok "postinst.d hook (the packaged kernel and unified solis-system) staged a checked dual-layout candidate.img for $KREL: variant debian_wifi, the same image in /boot, its boot bundle in candidate.meta"
if [ -z "$DEBS" ]; then
	cmp -s "$REF_IMG" "$CAND_REF"
	cmp -s "$WORK/cand.id" "$WORK/boot_mainline7_debian_wifi.img.id"
	ok "candidate.img is BYTE-FOR-BYTE boot_mainline7_debian_wifi.img"
fi

# Non-Solis kernel must be skipped cleanly (exit 0)
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postinst.d/zz-solis-bootimg" "6.12.0-armmp" "/boot/vmlinuz-6.12.0-armmp" >/dev/null
[ ! -e "$SIM/boot/solis-boot-6.12.0-armmp.img" ]
ok "postinst.d hook cleanly skipped non-Solis kernel 6.12.0-armmp"

# Status CLI works cleanly and offline build did NOT create boot-apply.meta
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "offline SOLIS_ROOT build must not create boot-apply.meta"
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" status | grep -q "INTEGRITY=OK"
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" status --verbose | grep -q "SOLIS_REV=r"
ok "solis-bootimg status reports INTEGRITY=OK + SOLIS_REV and leaves boot-apply.meta absent offline"

# Live auto-apply arming, legacy r26/r27 refusal, auto on/off, cancel, select --no-apply,
# apply, clean (postrm disarm), and finalize (rollback + stale + strict completion)
BOOT_ID_MOCK="$WORK/mock-boot.id"
APPLY_ST_MOCK="$WORK/mock-apply.status"
# --help exits 0
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" --help >/dev/null 2>&1
# Legacy r26/r27 boot image (missing BOOT_APPLY=1) must NOT arm boot-apply.meta
printf 'KERNEL_NOTES=%s\nTREE_ID=%s\nBOOT_MODE=normal\nDEB_MODE=direct\n' "$(printf '0%.0s' $(seq 1 64))" "$(printf '1%.0s' $(seq 1 64))" > "$BOOT_ID_MOCK"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" build "$KREL" >/dev/null
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "legacy r26/r27 boot image must not arm boot-apply.meta"
if SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" apply >/dev/null 2>&1; then
	fail "apply must refuse when running boot image predates BOOT_APPLY=1"
fi
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" status | grep -q "predates automatic updates"

# Capable r28+ boot image (BOOT_APPLY=1, DEB_MODE=direct)
printf 'KERNEL_NOTES=%s\nTREE_ID=%s\nBOOT_MODE=normal\nDEB_MODE=direct\nBOOT_APPLY=1\n' "$(printf '0%.0s' $(seq 1 64))" "$(printf '1%.0s' $(seq 1 64))" > "$BOOT_ID_MOCK"
[ "$(SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" auto)" = "on" ]
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" build "$KREL" >/dev/null
[ -f "$SIM/var/lib/solis/boot-apply.meta" ] || fail "live build with AUTO_APPLY=yes did not arm boot-apply.meta"
grep -q "^ARMED_FROM_NOTES=" "$SIM/var/lib/solis/boot-apply.meta" || fail "boot-apply.meta missing ARMED_FROM_NOTES"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" status | grep -q "armed (will apply automatically on next reboot"
# select --no-apply must NOT arm even when AUTO_APPLY=yes
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" select "$KREL" --no-apply >/dev/null
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "select --no-apply must not arm boot-apply.meta"
# Re-arm via build, then auto off must disarm pending armed update
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" build "$KREL" >/dev/null
[ -f "$SIM/var/lib/solis/boot-apply.meta" ] || fail "build did not re-arm"
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" auto off >/dev/null
[ "$(SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" auto)" = "off" ]
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "auto off must cancel armed boot-apply.meta"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" build "$KREL" >/dev/null
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "AUTO_APPLY=no should not auto-arm boot-apply.meta"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" select "$KREL" >/dev/null
[ -f "$SIM/var/lib/solis/boot-apply.meta" ] || fail "explicit select must arm boot-apply.meta even when auto=off"
# Stale finalize clears boot-apply.meta
AM_SHA=$(sed -n 's/^SHA256=//p' "$SIM/var/lib/solis/boot-apply.meta")
printf 'RESULT=stale\nSHA256=%s\n' "$AM_SHA" > "$APPLY_ST_MOCK"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" SOLIS_BOOT_APPLY_STATUS="$APPLY_ST_MOCK" "$SIM/usr/sbin/solis-bootimg" finalize >/dev/null
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "stale finalize did not remove boot-apply.meta"
# Apply re-arms; strict completion finalize requires matching SHA + RESULT=complete + matching running kernel
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" apply >/dev/null
[ -f "$SIM/var/lib/solis/boot-apply.meta" ] || fail "apply did not re-arm boot-apply.meta"
printf 'KERNEL_NOTES=%s\nTREE_ID=%s\nBOOT_MODE=normal\nDEB_MODE=direct\nBOOT_APPLY=1\n' \
	"$(sed -n 's/^NOTES_SHA256=//p' "$SIM/var/lib/solis/boot-apply.meta")" \
	"$(sed -n 's/^TREE_ID=//p' "$SIM/var/lib/solis/boot-apply.meta")" > "$BOOT_ID_MOCK"
printf 'RESULT=complete\nSHA256=%s\n' "$AM_SHA" > "$APPLY_ST_MOCK"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" SOLIS_BOOT_APPLY_STATUS="$APPLY_ST_MOCK" "$SIM/usr/sbin/solis-bootimg" finalize >/dev/null
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "finalize did not remove completed boot-apply.meta"
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" auto on >/dev/null
ok "solis-bootimg auto-apply lifecycle (legacy refusal, --no-apply, auto off disarm, stale/completion finalize)"

# Two builds at once, of two kernels, with the same --output path, starting
# from a staging directory as an older solis-bootimg left it: each time one
# whole generation is staged, all three files of the same one of the builds
PB="$SIM/var/lib/solis/pending-boot"
K2=$KREL-b
cp "$SIM/boot/vmlinuz-$KREL" "$SIM/boot/vmlinuz-$K2"
cp -r "$SIM/usr/lib/solis-kernel/$KREL" "$SIM/usr/lib/solis-kernel/$K2"
cp -r "$SIM/lib/modules/$KREL" "$SIM/lib/modules/$K2"
rm "$PB"
mkdir "$PB"
printf 'old\n' > "$PB/candidate.img"
printf 'old\n' > "$PB/candidate.meta"
for round in 1 2 3; do
	SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" build "$KREL" --output "$WORK/race.img" > "$WORK/race-a.log" 2>&1 &
	pa=$!
	SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" build "$K2" --output "$WORK/race.img" > "$WORK/race-b.log" 2>&1 &
	pb=$!
	wait "$pa" || fail "concurrent build of $KREL failed: $(tail -n 3 "$WORK/race-a.log")"
	wait "$pb" || fail "concurrent build of $K2 failed: $(tail -n 3 "$WORK/race-b.log")"
	SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" status | grep -q "INTEGRITY=OK" ||
		fail "round $round: the staged files do not match (status)"
	[ -L "$PB" ] && [ -f "$PB/candidate.img" ] && [ ! -L "$PB/candidate.img" ] ||
		fail "round $round: pending-boot is not a link to a generation holding a regular candidate.img"
	"$MKBOOT" identity "$PB/candidate.img" > "$WORK/race.id"
	mk=$(sed -n 's/^KREL=//p' "$PB/candidate.meta")
	[ "$mk" = "$KREL" ] || [ "$mk" = "$K2" ] || fail "round $round: candidate.meta names $mk"
	if ! { grep -qx "KERNEL_RELEASE=$mk" "$WORK/race.id" &&
		grep -qx "$(grep '^BOOT_BUNDLE_ID=' "$WORK/race.id")" "$PB/candidate.meta" &&
		grep -qx "SHA256=$(sha256sum < "$PB/candidate.img" | cut -c1-64)" "$PB/candidate.meta"; }; then
		fail "round $round: candidate.img is not the image candidate.meta describes ($mk)"
	fi
	[ "$(find "$SIM/var/lib/solis" -mindepth 1 -maxdepth 1 -type d -name '.pending-boot.*' | wc -l)" = 1 ] ||
		fail "round $round: generations left over: $(ls -A "$SIM/var/lib/solis")"
done
rm -rf "${SIM:?}/boot/vmlinuz-$K2" "${SIM:?}/usr/lib/solis-kernel/$K2" "${SIM:?}/lib/modules/$K2" "$WORK/race.img"

# From a plain staging directory of an older solis-bootimg, a build that
# fails to make its link, or whose single exchange fails, leaves that
# directory and its candidate as they were and nothing of its own; then a
# build exchanges it for the link in one step
rm "$PB"
find "$SIM/var/lib/solis" -mindepth 1 -maxdepth 1 -type d -name '.pending-boot.*' -exec rm -rf {} +
mkdir "$PB"
cp "$CAND_REF" "$PB/candidate.img"
(cd "$PB" && sha256sum candidate.img > candidate.sha256)
printf 'KREL=legacy\n' > "$PB/candidate.meta"
mkdir -p "$WORK/failln"
printf '#!/bin/sh\nexit 1\n' > "$WORK/failln/ln"
# shellcheck disable=SC2016
printf '#!/bin/sh\n[ "$1" = swap-path ] && exit 1\nexec %s "$@"\n' "$SIM/usr/lib/solis-boot/mkbootimg_solis" > "$WORK/failswap"
chmod 755 "$WORK/failln/ln" "$WORK/failswap"
legacy_kept() { # legacy_kept <what>: the plain directory, whole, and nothing else of a build
	[ -d "$PB" ] && [ ! -L "$PB" ] && cmp -s "$CAND_REF" "$PB/candidate.img" &&
		(cd "$PB" && sha256sum -c --quiet candidate.sha256) && grep -qx 'KREL=legacy' "$PB/candidate.meta" &&
		[ "$(find "$SIM/var/lib/solis" -mindepth 1 -maxdepth 1 -name '.pending-boot.*' ! -name '.pending-boot.lock' | wc -l)" = 0 ] ||
		fail "$1: the legacy staging directory was not left as it was: $(ls -A "$SIM/var/lib/solis")"
}
if PATH="$WORK/failln:$PATH" SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" build "$KREL" --output "$WORK/f1.img" > "$WORK/f1.log" 2>&1; then
	fail "a build whose link could not be made succeeded"
fi
legacy_kept "link creation failing"
if SOLIS_MKBOOT="$WORK/failswap" SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" build "$KREL" --output "$WORK/f2.img" > "$WORK/f2.log" 2>&1; then
	fail "a build whose exchange failed succeeded"
fi
legacy_kept "the exchange failing"
grep -q 'cannot exchange the plain staging directory' "$WORK/f2.log" || fail "no word of the failed exchange: $(tail -n 2 "$WORK/f2.log")"
SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" build "$KREL" --output "$WORK/f3.img" > /dev/null
[ -L "$PB" ] && cmp -s "$CAND_REF" "$PB/candidate.img" && SOLIS_ROOT="$SIM" "$SIM/usr/sbin/solis-bootimg" status | grep -q "INTEGRITY=OK" &&
	[ "$(find "$SIM/var/lib/solis" -mindepth 1 -maxdepth 1 -type d -name '.pending-boot.*' | wc -l)" = 1 ] ||
	fail "the plain staging directory was not exchanged for one generation: $(ls -A "$SIM/var/lib/solis")"
rm -f "$WORK/f1.img" "$WORK/f2.img" "$WORK/f3.img"
ok "from an older plain staging directory: a build whose link cannot be made, or whose renameat2 exchange fails, leaves it and its candidate intact and nothing of its own; the next build exchanges it for one generation in one step"
ok "two solis-bootimg builds at once, of two kernels with one --output path (3 rounds, from an older plain staging directory): one whole generation staged each time, candidate.img the image its .sha256 and .meta describe, a regular file behind the pending-boot link, nothing else left"

# Simulate an out-of-tree DKMS module added to /lib/modules/<krel>/updates/dkms/
mkdir -p "$SIM/lib/modules/$KREL/updates/dkms"
printf 'FAKE_DKMS_KO_PAYLOAD' > "$SIM/lib/modules/$KREL/updates/dkms/test_dkms.ko"
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postinst.d/zz-solis-bootimg" "$KREL" "/boot/vmlinuz-$KREL" >/dev/null
"$MKBOOT" check "$SIM/var/lib/solis/pending-boot/candidate.img" >/dev/null
"$MKBOOT" identity "$SIM/var/lib/solis/pending-boot/candidate.img" > "$WORK/dkms.id"
grep -qx "VARIANT=debian_wifi" "$WORK/dkms.id" && grep -qx "KERNEL_RELEASE=$KREL" "$WORK/dkms.id"
[ "$(grep '^BOOT_BUNDLE_ID=' "$WORK/dkms.id")" != "$(grep '^BOOT_BUNDLE_ID=' "$WORK/cand.id")" ]
python3 - "$SIM/var/lib/solis/pending-boot/candidate.img" "$KREL" <<'PY2'
import gzip, struct, sys
b = open(sys.argv[1], "rb").read()
krel = sys.argv[2].encode()
ks, ka, rs, ra, ss, sa, tags, page, hv, osv = struct.unpack_from("<10I", b, 8)
pg = lambda n: (n + page - 1) // page * page
rd = b[page + pg(ks):page + pg(ks) + rs]
raw = gzip.decompress(rd)
needle = b"lib/modules/" + krel + b"/updates/dkms/test_dkms.ko"
assert needle in raw, f"missing {needle!r} in the bundle"
assert b"FAKE_DKMS_KO_PAYLOAD" in raw
PY2
ok "an updates/dkms module goes into the bundle (another boot bundle identity, still the verified debian_wifi layout)"

# postrm.d hook cleans up /boot/solis-boot-<krel>.img AND disarms/unstages removed kernel
printf 'KERNEL_NOTES=%s\nTREE_ID=%s\nBOOT_MODE=normal\nDEB_MODE=direct\nBOOT_APPLY=1\n' "$(printf '0%.0s' $(seq 1 64))" "$(printf '1%.0s' $(seq 1 64))" > "$BOOT_ID_MOCK"
SOLIS_ROOT="$SIM" SOLIS_BOOT_ID="$BOOT_ID_MOCK" "$SIM/usr/sbin/solis-bootimg" apply >/dev/null
[ -f "$SIM/var/lib/solis/boot-apply.meta" ] || fail "apply did not arm before postrm test"
SOLIS_ROOT="$SIM" "$SIM/etc/kernel/postrm.d/zz-solis-bootimg" "$KREL" "/boot/vmlinuz-$KREL" >/dev/null
[ ! -e "$SIM/boot/solis-boot-$KREL.img" ] || fail "postrm did not remove /boot image"
[ ! -e "$SIM/var/lib/solis/boot-apply.meta" ] || fail "postrm did not disarm removed kernel"
[ ! -e "$SIM/var/lib/solis/pending-boot" ] && [ ! -L "$SIM/var/lib/solis/pending-boot" ] || fail "postrm did not clear staged candidate for removed kernel"
ok "postrm.d hook cleaned up /boot/solis-boot-$KREL.img, disarmed boot-apply.meta, and cleared staged candidate"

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

if repo build --repo "$WORK/r-none" "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "make-apt-repo.py build ran without --gpg-key or --unsigned"
fi
[ ! -e "$WORK/r-none" ]
ok "make-apt-repo.py build refuses to run without --gpg-key or --unsigned"

R="$WORK/repo"
D="$R/dists/trixie"
signed --repo "$R" "$DEB1"/*.deb >/dev/null
for f in dists/trixie/main/binary-armhf/Packages dists/trixie/main/binary-armhf/Packages.gz \
	dists/trixie/main/binary-all/Packages dists/trixie/main/binary-all/Packages.gz \
	dists/trixie/Release dists/trixie/InRelease dists/trixie/Release.gpg \
	solis-archive-keyring.pgp index.html; do
	[ -f "$R/$f" ] || fail "signed repository lacks $f"
done
[ "$(find "$R/pool" -type f | wc -l)" = 4 ]
for deb in "$DEB1"/*.deb; do
	cmp -s "$deb" "$R/pool/main/$(basename "$deb")"
done
grep -q "$(printf '%s' "$FPR" | cut -c1-4) $(printf '%s' "$FPR" | cut -c5-8)" "$R/index.html"
ok "signed repository has pool/main, dists/trixie/main/binary-{armhf,all}/Packages{,.gz}, Release, InRelease, Release.gpg, keyring, index.html"

gpgv --keyring "$WORK/expected.pgp" "$D/InRelease" 2>/dev/null
gpgv --keyring "$WORK/expected.pgp" "$D/Release.gpg" "$D/Release" 2>/dev/null
gpgv --keyring "$WORK/expected.pgp" --output - "$D/InRelease" > "$WORK/inrel.txt" 2>/dev/null
python3 - "$HERE/make-apt-repo.py" "$WORK/inrel.txt" "$D/Release" <<'PY'
import runpy, sys
m = runpy.run_path(sys.argv[1])
fn = m["_inrelease_matches_release"]
ir, rel = open(sys.argv[2], "rb").read(), open(sys.argv[3], "rb").read()
assert fn(ir, rel), "InRelease plaintext differs from Release"
assert fn(rel, rel) and fn(rel[:-1], rel), "exact and single-omitted-LF must pass"
assert not fn(rel[:-2], rel), "two omitted bytes must fail"
assert not fn(b"X" + rel[1:], rel), "modified byte must fail"
PY
cmp -s "$WORK/expected.pgp" "$R/solis-archive-keyring.pgp"
grep -q -- '-----BEGIN PGP SIGNATURE-----' "$D/Release.gpg"
ok "gpgv accepts InRelease (matching Release with GnuPG single-LF interop) and Release.gpg with the independently exported keyring"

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
[ "$(grep -c '^Package:' "$D/main/binary-armhf/Packages")" = 4 ]
[ "$(grep -c '^Package:' "$D/main/binary-all/Packages")" = 1 ]
grep -qx 'Architectures: all armhf' "$D/Release"
grep -qx 'No-Support-for-Architecture-all: Packages' "$D/Release"
ok "every Release MD5Sum/SHA256/size and every Packages MD5sum/SHA256 matches (checked with md5sum/sha256sum)"

repo verify --repo "$R" --keyring "$WORK/expected.pgp" >/dev/null
UNSIGNED=$DEB1/repo
if [ -n "$DEBS" ]; then
	UNSIGNED=$WORK/r-unsigned
	repo build --unsigned --repo "$UNSIGNED" "$DEB1"/*.deb >/dev/null
fi
cmp -s "$D/Release" "$UNSIGNED/dists/trixie/Release"
diff -r "$R/pool" "$UNSIGNED/pool"
ok "make-apt-repo.py verify passes; signing leaves Release byte-identical to the unsigned dry run"

# an older kernel, two revisions of it, already published (strictly older than
# both Debian trixie-backports 7.3.x and local 7.3.6 candidates)
mkold() {
	st="$WORK/old-stage-$1"
	mkdir -p "$st/DEBIAN" "$st/boot"
	printf 'older kernel %s\n' "$1" > "$st/boot/vmlinuz-6.12.0-solis-wifi7"
	cat > "$st/DEBIAN/control" <<EOF
Package: linux-image-6.12.0-solis-wifi7
Version: 6.12.0-$1
Architecture: armhf
Maintainer: Solis test <test@example.invalid>
Section: kernel
Priority: optional
Description: older Solis Lite test kernel
 Kept in the pool across releases.
EOF
	python3 "$HERE/mkdeb.py" "$st" "$WORK/old/linux-image-6.12.0-solis-wifi7_6.12.0-$1_armhf.deb" >/dev/null
}
mkold solis10
mkold solis9
(
	SOURCE_DATE_EPOCH=$((SOURCE_DATE_EPOCH + 86400))
	signed --repo "$WORK/r-old" "$WORK"/old/*.deb >/dev/null
)
signed --repo "$WORK/r-merged" --merge "$WORK/r-old" "$DEB1"/*.deb >/dev/null
RM="$WORK/r-merged"
[ "$(find "$RM/pool/main" -name '*.deb' | wc -l)" = 6 ]
for deb in "$WORK"/old/*.deb "$DEB1"/*.deb; do
	cmp -s "$deb" "$RM/pool/main/$(basename "$deb")"
done
[ "$(grep '^Version: 6.12.0-' "$RM/dists/trixie/main/binary-armhf/Packages" | tr '\n' ' ')" = "Version: 6.12.0-solis9 Version: 6.12.0-solis10 " ]
[ "$(grep '^Date:' "$RM/dists/trixie/Release")" = "$(grep '^Date:' "$WORK/r-old/dists/trixie/Release")" ]
repo verify --repo "$RM" --keyring "$WORK/expected.pgp" >/dev/null
ok "incremental merge keeps both older kernels byte-identical, sorts versions as dpkg does, never moves Date back"

REL_SHA=$(sha "$RM/dists/trixie/Release")
signed --repo "$RM" --merge "$RM" "$DEB1"/*.deb "$WORK"/old/*.deb >/dev/null
[ "$(sha "$RM/dists/trixie/Release")" = "$REL_SHA" ]
[ "$(find "$RM/pool/main" -name '*.deb' | wc -l)" = 6 ]
ok "re-merging the same .deb files deduplicates exact filenames and leaves Release byte-identical"

CS="$WORK/conflict-stage"
mkdir -p "$CS/DEBIAN" "$CS/usr/share/doc/solis-system"
printf 'changed without a new version\n' > "$CS/usr/share/doc/solis-system/README"
printf 'Package: solis-system\nVersion: %s\nArchitecture: armhf\nMaintainer: Solis test <test@example.invalid>\nDescription: conflicting rebuild\n' "$SYS_VER" > "$CS/DEBIAN/control"
python3 "$HERE/mkdeb.py" "$CS" "$WORK/conflict/$SYS_DEB" >/dev/null
IN_SHA=$(sha "$RM/dists/trixie/InRelease")
if signed --repo "$RM" --merge "$RM" "$WORK/conflict/$SYS_DEB" >/dev/null 2>&1; then
	fail "make-apt-repo.py replaced a published package with different content under the same version"
fi
[ "$(sha "$RM/dists/trixie/InRelease")" = "$IN_SHA" ]
cmp -s "$DEB1/$SYS_DEB" "$RM/pool/main/$SYS_DEB"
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
printf 'x' >> "$WORK/t-pool/pool/main/$SYS_DEB"
if repo verify --repo "$WORK/t-pool" --keyring "$WORK/expected.pgp" >/dev/null 2>&1; then
	fail "verify accepted a tampered pool .deb"
fi
ok "tampered pool .deb is rejected (Packages hash mismatch)"

if repo build --repo "$WORK/r-nokey" --gpg-key "" --require-sign "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "--require-sign accepted an empty --gpg-key"
fi
if repo build --repo "$WORK/r-nokey" --require-sign "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "--require-sign ran without --gpg-key"
fi
if repo build --repo "$WORK/r-nokey" --gpg-key 0000000000000000000000000000000000000000 --require-sign \
	"$DEB1"/*.deb >/dev/null 2>&1; then
	fail "build signed with a key that is not in the keyring"
fi
[ ! -e "$WORK/r-nokey" ]
ok "--require-sign with a missing or unknown signing key fails closed and writes nothing"

IN_SHA=$(sha "$D/InRelease")
unset SOLIS_TEST_NO_PASSPHRASE
if repo build --repo "$R" --merge "$R" --gpg-key "$FPR" --require-sign \
	--passphrase-env SOLIS_TEST_NO_PASSPHRASE "$DEB1"/*.deb >/dev/null 2>&1; then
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
if repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-none" >/dev/null 2>&1; then
	fail "fetch accepted a site with no repository (HTTP 404) without --allow-empty"
fi
repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-empty" --allow-empty >/dev/null
[ -d "$WORK/f-empty/pool/main" ] && [ -z "$(ls -A "$WORK/f-empty/pool/main")" ]
if repo check-upgrade --repo "$WORK/f-empty" --keyring "$WORK/expected.pgp" "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "check-upgrade accepted an empty repository without --allow-empty"
fi
repo check-upgrade --repo "$WORK/f-empty" --keyring "$WORK/expected.pgp" --allow-empty "$DEB1"/*.deb >/dev/null
ok "a site with no repository (HTTP 404): fetch and check-upgrade refuse it, unless --allow-empty (the first publication)"

cp -r "$RM/." "$SITE/"
repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-pub" >/dev/null
diff -r "$RM/pool" "$WORK/f-pub/pool"
diff -r "$RM/dists" "$WORK/f-pub/dists"
repo verify --repo "$WORK/f-pub" --keyring "$WORK/expected.pgp" >/dev/null
signed --repo "$WORK/r-pub" --merge "$WORK/f-pub" "$DEB1"/*.deb >/dev/null
cmp -s "$RM/dists/trixie/Release" "$WORK/r-pub/dists/trixie/Release"
repo verify --repo "$WORK/r-pub" --keyring "$WORK/expected.pgp" >/dev/null
ok "fetch over loopback HTTP verifies InRelease, Release.gpg, every index and pool file, and keeps the signed metadata (verify passes on the copy offline); the merged republish keeps all 7 packages"

printf 'x' >> "$SITE/pool/main/linux-image-6.12.0-solis-wifi7_6.12.0-solis9_armhf.deb"
if repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-bad" >/dev/null 2>&1; then
	fail "fetch accepted a tampered published .deb"
fi
cp "$RM/pool/main/linux-image-6.12.0-solis-wifi7_6.12.0-solis9_armhf.deb" "$SITE/pool/main/"
printf '%s\n' "$SOLIS_TEST_PASSPHRASE" | GNUPGHOME="$GH" gpg --batch --quiet --pinentry-mode loopback \
	--passphrase-fd 0 --quick-gen-key 'Solis Lite other key <other@example.invalid>' ed25519 sign 1d 2>/dev/null
OTHER=$(GNUPGHOME="$GH" gpg --batch --with-colons --list-secret-keys 'other@example.invalid' 2>/dev/null | awk -F: '$1 == "fpr" { print $10; exit }')
GNUPGHOME="$GH" gpg --batch --export "$OTHER" > "$WORK/other.pgp"
if repo fetch --url "$URL" --keyring "$WORK/other.pgp" --out "$WORK/f-other" >/dev/null 2>&1; then
	fail "fetch accepted a repository signed by another key"
fi
repo fetch --url "$URL" --keyring "$WORK/expected.pgp" --out "$WORK/f-again" >/dev/null
ok "fetch fails closed on a tampered published .deb and on a repository signed by another key"

# Single-release publishing (--date-from) and prune-latest keep ONLY the newest
# release's 4 .deb files while preserving monotonic Release Date and passing verify.
if signed --repo "$WORK/r-both" --merge "$RM" --date-from "$RM" "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "build accepted --merge and --date-from together"
fi
signed --repo "$WORK/r-latest" --date-from "$RM" "$DEB1"/*.deb >/dev/null
[ "$(find "$WORK/r-latest/pool/main" -name '*.deb' | wc -l)" = 4 ]
for deb in "$DEB1"/*.deb; do
	cmp -s "$deb" "$WORK/r-latest/pool/main/$(basename "$deb")"
done
[ "$(grep '^Date:' "$WORK/r-latest/dists/trixie/Release")" = "$(grep '^Date:' "$RM/dists/trixie/Release")" ]
repo verify --repo "$WORK/r-latest" --keyring "$WORK/expected.pgp" >/dev/null

# Also test prune-latest against a multi-release pool containing old solis-system
# (all), old solis-boot-tools, old linux-image-solis, old kernels, and current deb1.
mkold_pkg() { # mkold_pkg <package> <version> <architecture> [<depends>]
	mkdir -p "$WORK/oldpkg-$1-$2/DEBIAN"
	{
		printf 'Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: Solis test <test@example.invalid>\n' "$1" "$2" "$3"
		[ -z "${4:-}" ] || printf 'Depends: %s\n' "$4"
		printf 'Description: synthetic older package\n'
	} > "$WORK/oldpkg-$1-$2/DEBIAN/control"
	python3 "$HERE/mkdeb.py" "$WORK/oldpkg-$1-$2" "$WORK/old2/${1}_${2}_${3}.deb" >/dev/null
}
mkdir -p "$WORK/old2"
mkold_pkg solis-system 1.0-solis24 all
mkold_pkg solis-boot-tools 1.0-solis24 armhf
mkold_pkg solis-archive-keyring 1.0-solis24 all
mkold_pkg linux-image-solis 6.12.0-solis10 armhf "linux-image-6.12.0-solis-wifi7 (= 6.12.0-solis10), solis-system (>= 1.0-solis24)"
signed --repo "$WORK/r-multi" --merge "$RM" "$WORK"/old2/*.deb >/dev/null
[ "$(find "$WORK/r-multi/pool/main" -name '*.deb' | wc -l)" = 10 ]
GNUPGHOME="$GH" repo prune-latest --from "$WORK/r-multi" --keyring "$WORK/expected.pgp" \
	--repo "$WORK/r-pruned" --url "https://example.invalid/solis/" \
	--gpg-key "$FPR" --require-sign --passphrase-env SOLIS_TEST_PASSPHRASE >/dev/null
[ "$(find "$WORK/r-pruned/pool/main" -name '*.deb' | wc -l)" = 4 ]
for deb in "$DEB1"/*.deb; do
	cmp -s "$deb" "$WORK/r-pruned/pool/main/$(basename "$deb")"
done
[ "$(grep '^Date:' "$WORK/r-pruned/dists/trixie/Release")" = "$(grep '^Date:' "$WORK/r-multi/dists/trixie/Release")" ]
repo verify --repo "$WORK/r-pruned" --keyring "$WORK/expected.pgp" >/dev/null
# Offline positive + negative check-upgrade & prune-latest guard tests against
# a synthetic populated older signed repository (no network required).
signed --repo "$WORK/r-old-full" "$WORK"/old/linux-image-6.12.0-solis-wifi7_6.12.0-solis10_armhf.deb "$WORK"/old2/*.deb >/dev/null
repo check-upgrade --repo "$WORK/r-old-full" --keyring "$WORK/expected.pgp" "$DEB1"/*.deb >/dev/null
if repo check-upgrade --repo "$WORK/r-old-full" --keyring "$WORK/expected.pgp" "$WORK"/old2/solis-system_1.0-solis24_all.deb >/dev/null 2>&1; then
	fail "check-upgrade accepted a republished older package"
fi

# Independent solis-archive-keyring versioning: byte-identical keyring passes
# alongside upgraded release packages, while modified same-version keyring,
# downgraded keyring, all-unchanged set, and unchanged non-keyring fail closed.
KR_DEB_PATH=$(echo "$DEB1"/solis-archive-keyring_*_all.deb)
signed --repo "$WORK/r-same-kr" \
	"$WORK"/old/linux-image-6.12.0-solis-wifi7_6.12.0-solis10_armhf.deb \
	"$WORK"/old2/solis-system_1.0-solis24_all.deb \
	"$WORK"/old2/linux-image-solis_6.12.0-solis10_armhf.deb \
	"$KR_DEB_PATH" >/dev/null
repo check-upgrade --repo "$WORK/r-same-kr" --keyring "$WORK/expected.pgp" "$DEB1"/*.deb >/dev/null
if repo check-upgrade --repo "$WORK/r-same-kr" --keyring "$WORK/expected.pgp" "$KR_DEB_PATH" >/dev/null 2>&1; then
	fail "check-upgrade accepted an unchanged solis-archive-keyring with no upgraded packages"
fi
mkdir -p "$WORK/kr-mod-stage/DEBIAN" "$WORK/kr-mod-stage/usr/share/doc/solis-archive-keyring" "$WORK/kr-mod"
printf 'modified without version bump\n' > "$WORK/kr-mod-stage/usr/share/doc/solis-archive-keyring/README"
printf 'Package: solis-archive-keyring\nVersion: %s\nArchitecture: all\nMaintainer: Solis test <test@example.invalid>\nDescription: modified keyring\n' "$KR_PIN_VER" > "$WORK/kr-mod-stage/DEBIAN/control"
python3 "$HERE/mkdeb.py" "$WORK/kr-mod-stage" "$WORK/kr-mod/solis-archive-keyring_${KR_PIN_VER}_all.deb" >/dev/null
if repo check-upgrade --repo "$WORK/r-same-kr" --keyring "$WORK/expected.pgp" \
	"$WORK/kr-mod/solis-archive-keyring_${KR_PIN_VER}_all.deb" \
	"$DEB1"/solis-system_*_armhf.deb "$DEB1"/linux-image-*_armhf.deb >/dev/null 2>&1; then
	fail "check-upgrade accepted a modified solis-archive-keyring under the same version"
fi
mkold_pkg solis-archive-keyring 9999.1 all
signed --repo "$WORK/r-newer-kr" \
	"$WORK"/old/linux-image-6.12.0-solis-wifi7_6.12.0-solis10_armhf.deb \
	"$WORK"/old2/solis-system_1.0-solis24_all.deb \
	"$WORK"/old2/linux-image-solis_6.12.0-solis10_armhf.deb \
	"$WORK"/old2/solis-archive-keyring_9999.1_all.deb >/dev/null
if repo check-upgrade --repo "$WORK/r-newer-kr" --keyring "$WORK/expected.pgp" "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "check-upgrade accepted a downgraded solis-archive-keyring"
fi
signed --repo "$WORK/r-same-sys" \
	"$WORK"/old/linux-image-6.12.0-solis-wifi7_6.12.0-solis10_armhf.deb \
	"$WORK"/old2/linux-image-solis_6.12.0-solis10_armhf.deb \
	"$DEB1"/solis-system_*_armhf.deb \
	"$KR_DEB_PATH" >/dev/null
if repo check-upgrade --repo "$WORK/r-same-sys" --keyring "$WORK/expected.pgp" "$DEB1"/*.deb >/dev/null 2>&1; then
	fail "check-upgrade accepted an unchanged solis-system package"
fi
# prune-latest succeeds when solis-archive-keyring has an independent version (!= Solis rev)
mkold_pkg solis-archive-keyring 2027.1 all
signed --repo "$WORK/r-indep-kr" --merge "$WORK/r-multi" "$WORK"/old2/solis-archive-keyring_2027.1_all.deb >/dev/null
GNUPGHOME="$GH" repo prune-latest --from "$WORK/r-indep-kr" --keyring "$WORK/expected.pgp" \
	--repo "$WORK/r-pruned-indep" --url "https://example.invalid/solis/" \
	--gpg-key "$FPR" --require-sign --passphrase-env SOLIS_TEST_PASSPHRASE >/dev/null
[ "$(find "$WORK/r-pruned-indep/pool/main" -name '*.deb' | wc -l)" = 4 ]
cmp -s "$WORK"/old2/solis-archive-keyring_2027.1_all.deb "$WORK/r-pruned-indep/pool/main/solis-archive-keyring_2027.1_all.deb"
repo verify --repo "$WORK/r-pruned-indep" --keyring "$WORK/expected.pgp" >/dev/null
rm -f "$WORK"/old2/solis-archive-keyring_9999.1_all.deb "$WORK"/old2/solis-archive-keyring_2027.1_all.deb

if GNUPGHOME="$GH" repo prune-latest --from "$WORK/r-old-full" --keyring "$WORK/expected.pgp" \
	--repo "$WORK/r-bad-mixed" --url "https://example.invalid/solis/" \
	--gpg-key "$FPR" --require-sign --passphrase-env SOLIS_TEST_PASSPHRASE >/dev/null 2>&1; then
	fail "prune-latest accepted a mixed-revision repository (solis10 kernel + solis24 system)"
fi
mkdir -p "$WORK/old-split"
mkold_pkg solis-system 1.0-solis24 all
mkold_pkg solis-boot-tools 1.0-solis24 armhf
mkold_pkg solis-archive-keyring 1.0-solis24 all
mkold_pkg linux-image-7.3.4-solis 7.3.4-solis24 armhf
mkold_pkg linux-image-solis 7.3.4-solis24 armhf "linux-image-7.3.4-solis (= 7.3.4-solis24), solis-boot-tools"
mv "$WORK"/old2/linux-image-7.3.4-solis_7.3.4-solis24_armhf.deb "$WORK"/old2/linux-image-solis_7.3.4-solis24_armhf.deb \
	"$WORK"/old2/solis-system_1.0-solis24_all.deb "$WORK"/old2/solis-boot-tools_1.0-solis24_armhf.deb \
	"$WORK"/old2/solis-archive-keyring_1.0-solis24_all.deb "$WORK/old-split/"
signed --repo "$WORK/r-old-split" "$WORK"/old-split/*.deb >/dev/null
if GNUPGHOME="$GH" repo prune-latest --from "$WORK/r-old-split" --keyring "$WORK/expected.pgp" \
	--repo "$WORK/r-bad-split" --url "https://example.invalid/solis/" \
	--gpg-key "$FPR" --require-sign --passphrase-env SOLIS_TEST_PASSPHRASE >/dev/null 2>&1; then
	fail "prune-latest accepted a legacy split repository whose linux-image-solis depends on solis-boot-tools"
fi
ok "--date-from, prune-latest (refusing mixed-rev & legacy split layouts), and offline positive/negative check-upgrade all passed"

# Live published APT repository check (skipped only if SOLIS_OFFLINE_ONLY=1):
# verifies signatures & hashes via fetch-published.sh, fixture tamper refusal,
# --date-from replacement, and check-upgrade refusals.
if [ "${SOLIS_OFFLINE_ONLY:-0}" = "1" ]; then
	echo "  SKIP live GitHub Pages APT repository check (SOLIS_OFFLINE_ONLY=1)"
	echo "ALL $PASS DEB-KERNEL TESTS PASSED"
	exit 0
fi
PUB=$("$HERE/fetch-published.sh" --copy "$WORK/pub")
[ "$PUB" = "$WORK/pub" ] || fail "fetch-published --copy gave $PUB"
PUB_FIRST=$(find "$PUB/pool/main" -maxdepth 1 -name '*.deb' | LC_ALL=C sort | head -n 1)
[ -n "$PUB_FIRST" ] || fail "fetched published repository has no .deb files"
cp -r "$PUB" "$WORK/pub-fixture"
[ "$(SOLIS_PUBLISHED_FIXTURE="$WORK/pub-fixture" "$HERE/fetch-published.sh")" = "$WORK/pub-fixture" ]
if "$HERE/fetch-published.sh" --copy "$WORK/pub" > /dev/null 2>&1; then
	fail "fetch-published --copy wrote over an existing directory"
fi
printf 'x' >> "$WORK/pub-fixture/pool/main/$(basename "$PUB_FIRST")"
if SOLIS_PUBLISHED_FIXTURE="$WORK/pub-fixture" "$HERE/fetch-published.sh" >/dev/null 2>&1; then
	fail "fetch-published accepted a tampered offline copy"
fi
ok "fetch-published.sh verifies the live signed repository, supports --copy and SOLIS_PUBLISHED_FIXTURE, and refuses tampered copies"

RU="$WORK/upgrade"
signed --repo "$RU" --date-from "$PUB" "$DEB1"/*.deb >/dev/null
repo verify --repo "$RU" --keyring "$WORK/expected.pgp" >/dev/null
[ "$(find "$RU/pool/main" -name '*.deb' | wc -l)" = 4 ]
ok "single-release replacement (--date-from live published repo) keeps only the 4 built packages and verifies cleanly"

KR=$HERE/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp
if repo check-upgrade --repo "$PUB" --keyring "$KR" "$PUB_FIRST" > /dev/null 2>&1; then
	fail "check-upgrade accepted a package that is not newer than the published one"
fi
if repo check-upgrade --repo "$PUB" --keyring "$KR" "$DEB1"/solis-system_*.deb "$WORK/conflict/$SYS_DEB" > /dev/null 2>&1; then
	fail "check-upgrade accepted two candidates of the same package"
fi
if repo check-upgrade --repo "$PUB" --keyring "$WORK/other.pgp" "$DEB1"/*.deb > /dev/null 2>&1; then
	fail "check-upgrade accepted a repository signed by another key"
fi
mkdir -p "$WORK/nopool"
if repo check-upgrade --repo "$WORK/nopool" --keyring "$KR" "$DEB1"/*.deb > /dev/null 2>&1; then
	fail "check-upgrade accepted a missing repository"
fi
cp -r "$PUB" "$WORK/pub-tampered"
rm -f "$WORK/pub-tampered/pool/main/$(basename "$PUB_FIRST")"
if repo check-upgrade --repo "$WORK/pub-tampered" --keyring "$KR" "$DEB1"/*.deb > /dev/null 2>&1; then
	fail "check-upgrade accepted a repository whose pool disagrees with its signed Packages"
fi
ok "check-upgrade (the publish job's gate): refused a republished package, two candidates of one package, another key, a missing repository, and a pool that disagrees with its signed Packages"

echo "ALL $PASS DEB-KERNEL TESTS PASSED"
