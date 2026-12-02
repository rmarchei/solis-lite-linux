#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Build verified, reproducible ready-to-flash release images for the Skyroam
# Solis Lite (MT6739) from a set of built Solis .deb packages (build-deb.sh):
#
#   - solis-boot-<krel>-r<rev>.img          LK ANDROID! boot image (flash to recovery & boot)
#   - solis-debian-13-armhf-r<rev>.img.zst  Native ext4 rootfs labelled solis-debian (flash to userdata)
#   - solis-debs-r<rev>.tar                 Deterministic archive of the 5 matching .deb packages + SHA256SUMS
#   - solis-archive-keyring.pgp             Public OpenPGP signing key
#   - SHA256SUMS (+ optional SHA256SUMS.asc)
#   - RELEASE_META                          Machine-readable metadata for CI release notes
#
# Nothing needs sudo and nothing requires dpkg-deb on the host.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
REPO=$(cd "$K7/.." && pwd)
# shellcheck disable=SC1091
. "$HERE/pins.sh"

NS="$HERE/ns.sh"
SANDBOX="$HERE/sandbox.sh"
REPO_KEYRING="$K7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp"
REPO_KEYRING_VER="$K7/deb-kernel/solis-archive-keyring/VERSION"
REPO_SOURCES="$K7/deb-kernel/solis-archive-keyring/etc/apt/sources.list.d/solis.sources"
IMG_UUID="5011501a-17e0-4d3b-9a13-000000000013"
IMG_LABEL="solis-debian"
IMG_EPOCH=1795478400
USERDATA_MAX_MIB=5511

DEB_DIR=""
OUT_DIR=""
WANT_REV=""
SIZE_MIB=1024
BASE_OUT="$K7/out/debian"
ZSTD_LEVEL=19
ZSTD_THREADS=2
KEEP_RAW=""
OVERWRITE=0
GPG_KEY=""
GPG_KEYRING=""

usage() {
	cat >&2 <<'EOF'
Usage: build-release.sh --deb-dir DIR --out DIR [options]
  --deb-dir DIR        Directory with the 5 .deb packages + SHA256SUMS (from build-deb.sh)
  --out DIR            Output directory for release assets (must be absent or empty unless --overwrite)
  --overwrite          Replace an existing non-empty --out directory
  --rev N              Expected Solis revision (default: inferred from solis-boot-tools)
  --size-mib N         Uncompressed ext4 size in MiB, 768..5511 (default: 1024)
  --base-out DIR       Directory holding/caching stage-base.tar (default: kernel7/out/debian)
  --zstd-level N       zstd compression level 1..19 (default: 19)
  --keep-raw PATH      Also save the uncompressed ext4 image to PATH (outside SHA256SUMS)
  --gpg-key KEY        Detach-sign SHA256SUMS -> SHA256SUMS.asc (passphrase from
                       SOLIS_APT_GPG_PASSPHRASE if set)
  --gpg-keyring FILE   Keyring for gpgv self-check (default: solis-archive-keyring.pgp)
EOF
	exit 2
}

die() {
	echo "build-release: ERROR: $*" >&2
	exit 1
}

say() {
	echo "==> $*"
}

while [ $# -gt 0 ]; do
	case "$1" in
	--deb-dir)     [ $# -ge 2 ] || usage; DEB_DIR=$2; shift 2 ;;
	--out)         [ $# -ge 2 ] || usage; OUT_DIR=$2; shift 2 ;;
	--overwrite)   OVERWRITE=1; shift ;;
	--rev)         [ $# -ge 2 ] || usage; WANT_REV=$2; shift 2 ;;
	--size-mib)    [ $# -ge 2 ] || usage; SIZE_MIB=$2; shift 2 ;;
	--base-out)    [ $# -ge 2 ] || usage; BASE_OUT=$2; shift 2 ;;
	--zstd-level)  [ $# -ge 2 ] || usage; ZSTD_LEVEL=$2; shift 2 ;;
	--keep-raw)    [ $# -ge 2 ] || usage; KEEP_RAW=$2; shift 2 ;;
	--gpg-key)     [ $# -ge 2 ] || usage; GPG_KEY=$2; shift 2 ;;
	--gpg-keyring) [ $# -ge 2 ] || usage; GPG_KEYRING=$2; shift 2 ;;
	-h|--help)     usage ;;
	*)             echo "unknown option: $1" >&2; usage ;;
	esac
done

[ -n "$DEB_DIR" ] && [ -n "$OUT_DIR" ] || usage
[ -d "$DEB_DIR" ] || die "--deb-dir does not exist: $DEB_DIR"
DEB_DIR=$(cd "$DEB_DIR" && pwd)
OUT_DIR=$(python3 -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$OUT_DIR")
[ -z "$KEEP_RAW" ] || KEEP_RAW=$(python3 -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$KEEP_RAW")
[ -z "$GPG_KEYRING" ] || GPG_KEYRING=$(python3 -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$GPG_KEYRING")
if [ -L "$OUT_DIR" ] || { [ -e "$OUT_DIR" ] && [ ! -d "$OUT_DIR" ]; }; then
	die "--out exists and is not a directory: $OUT_DIR"
fi
if [ -d "$OUT_DIR" ] && [ -n "$(ls -A "$OUT_DIR")" ] && [ "$OVERWRITE" != 1 ]; then
	die "--out directory is not empty (pass --overwrite to replace): $OUT_DIR"
fi
mkdir -p "$BASE_OUT"
BASE_OUT=$(cd "$BASE_OUT" && pwd)

case "$SIZE_MIB" in
''|*[!0-9]*) die "invalid --size-mib: $SIZE_MIB" ;;
esac
[ "$SIZE_MIB" -ge 768 ] && [ "$SIZE_MIB" -le "$USERDATA_MAX_MIB" ] ||
	die "--size-mib must be between 768 and $USERDATA_MAX_MIB (got $SIZE_MIB)"

case "$ZSTD_LEVEL" in
''|*[!0-9]*) die "invalid --zstd-level: $ZSTD_LEVEL" ;;
esac
[ "$ZSTD_LEVEL" -ge 1 ] && [ "$ZSTD_LEVEL" -le 19 ] ||
	die "--zstd-level must be between 1 and 19 (got $ZSTD_LEVEL)"

export LC_ALL=C TZ=UTC
export SOURCE_DATE_EPOCH="$IMG_EPOCH"
umask 022

# ---------------------------------------------------------------------------
# 1. Host prerequisite checks (fail fast before unpacking anything)
# ---------------------------------------------------------------------------
for cmd in ar tar rsync python3 mke2fs e2fsck dumpe2fs debugfs zstd sha256sum unshare; do
	command -v "$cmd" >/dev/null 2>&1 || die "missing host command: $cmd"
done
case "$(mke2fs -V 2>&1 | head -n1)" in
	"mke2fs 1.47.4 "*) ;;
	*) die "need e2fsprogs 1.47.4 for reproducible ext4 layout (got: $(mke2fs -V 2>&1 | head -n1))" ;;
esac
[ -r "$REPO_KEYRING" ] || die "missing repository keyring: $REPO_KEYRING"
if [ -n "$GPG_KEY" ]; then
	for cmd in gpg gpgv; do
		command -v "$cmd" >/dev/null 2>&1 || die "--gpg-key requires host command: $cmd"
	done
fi
if [ -n "$GPG_KEYRING" ]; then
	[ -r "$GPG_KEYRING" ] || die "missing --gpg-keyring: $GPG_KEYRING"
fi

# ---------------------------------------------------------------------------
# 2. Verify --deb-dir SHA256SUMS and parse all 5 .deb control files (no dpkg-deb)
# ---------------------------------------------------------------------------
say "verifying input .deb packages in $DEB_DIR"
[ -f "$DEB_DIR/SHA256SUMS" ] || die "missing $DEB_DIR/SHA256SUMS"
(cd "$DEB_DIR" && sha256sum --strict -c SHA256SUMS) >/dev/null ||
	die "SHA256SUMS verification failed in $DEB_DIR"

META=$(python3 - "$DEB_DIR" "$WANT_REV" "$REPO_KEYRING" "$REPO_KEYRING_VER" "$REPO_SOURCES" <<'PY'
import io, os, re, subprocess, sys, tarfile

deb_dir, want_rev, repo_keyring, repo_keyring_ver, repo_sources = sys.argv[1:6]

def die(msg):
    sys.stderr.write(f"build-release: ERROR: {msg}\n")
    sys.exit(1)

def read_deb_member(deb_path, prefix):
    p = subprocess.run(["ar", "t", deb_path], capture_output=True, text=True, check=True)
    names = [ln.strip() for ln in p.stdout.splitlines() if ln.strip()]
    match = [n for n in names if n.startswith(prefix)]
    if len(match) != 1:
        die(f"{os.path.basename(deb_path)}: expected one {prefix}* member, found {match}")
    data = subprocess.run(["ar", "p", deb_path, match[0]], capture_output=True, check=True).stdout
    return match[0], data

def parse_control(deb_path):
    _, raw = read_deb_member(deb_path, "control.tar")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
        for m in tf.getmembers():
            if m.name in ("./control", "control"):
                text = tf.extractfile(m).read().decode("utf-8")
                kv = {}
                for ln in text.splitlines():
                    if ": " in ln and not ln.startswith(" "):
                        k, v = ln.split(": ", 1)
                        kv[k] = v.strip()
                return kv
    die(f"{os.path.basename(deb_path)}: missing control file")

debs = sorted(f for f in os.listdir(deb_dir) if f.endswith(".deb"))
if len(debs) != 4:
    die(f"expected exactly 4 .deb packages in {deb_dir}, found {len(debs)}: {debs}")

pkgs = {}
safe_name = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]{0,127}")
for fname in debs:
    if not safe_name.fullmatch(fname) or ".." in fname:
        die(f"unsafe .deb filename: {fname!r}")
    path = os.path.join(deb_dir, fname)
    kv = parse_control(path)
    name = kv.get("Package", "")
    if not name or name in pkgs:
        die(f"invalid or duplicate Package in {fname}: {name!r}")
    pkgs[name] = (fname, kv)

required = ("solis-archive-keyring", "solis-system", "linux-image-solis")
for req in required:
    if req not in pkgs:
        die(f"missing required package: {req}")

ki_names = [n for n in pkgs if n not in required]
if len(ki_names) != 1 or not ki_names[0].startswith("linux-image-"):
    die(f"expected exactly one linux-image-<krel> package, found {ki_names}")
ki_pkg = ki_names[0]
krel = ki_pkg[len("linux-image-"):]
if not re.fullmatch(r"[0-9][a-z0-9.+-]{0,63}", krel) or ".." in krel:
    die(f"invalid kernel release in package name: {ki_pkg}")

sys_ver = pkgs["solis-system"][1].get("Version", "")
m = re.fullmatch(r"1\.0-solis([0-9]+)", sys_ver)
if not m:
    die(f"unexpected solis-system Version: {sys_ver!r}")
rev = m.group(1)
if want_rev and want_rev != rev:
    die(f"--rev {want_rev} does not match solis-system version {sys_ver}")

with open(repo_keyring_ver, encoding="utf-8") as fh:
    want_kr_ver = fh.read().strip()
if not re.fullmatch(r"[0-9][A-Za-z0-9.+~-]{0,63}", want_kr_ver) or ".." in want_kr_ver or want_kr_ver.endswith("-"):
    die(f"invalid version in {repo_keyring_ver}: {want_kr_ver!r}")

kr_ver = pkgs["solis-archive-keyring"][1].get("Version", "")
if kr_ver != want_kr_ver:
    die(f"solis-archive-keyring Version {kr_ver!r} does not match pinned {want_kr_ver!r} ({repo_keyring_ver})")

ki_ver = pkgs[ki_pkg][1].get("Version", "")
meta_ver = pkgs["linux-image-solis"][1].get("Version", "")
if ki_ver != meta_ver:
    die(f"{ki_pkg} Version {ki_ver!r} != linux-image-solis Version {meta_ver!r}")
if not re.search(rf"solis{re.escape(rev)}$", ki_ver):
    die(f"{ki_pkg} Version {ki_ver!r} does not end with solis{rev}")

meta_dep = pkgs["linux-image-solis"][1].get("Depends", "")
want_dep = f"{ki_pkg} (= {ki_ver})"
if want_dep not in meta_dep:
    die(f"linux-image-solis Depends {meta_dep!r} does not require {want_dep!r}")

# Verify embedded archive keyring and APT source in solis-archive-keyring match repo files
kr_path = os.path.join(deb_dir, pkgs["solis-archive-keyring"][0])
_, data_raw = read_deb_member(kr_path, "data.tar")
want_key = open(repo_keyring, "rb").read()
want_sources = open(repo_sources, "rb").read()
got_key = None
got_sources = None
with tarfile.open(fileobj=io.BytesIO(data_raw), mode="r:*") as tf:
    for m in tf.getmembers():
        norm = m.name.lstrip("./")
        if norm == "usr/share/keyrings/solis-archive-keyring.pgp":
            got_key = tf.extractfile(m).read()
        elif norm == "etc/apt/sources.list.d/solis.sources":
            got_sources = tf.extractfile(m).read()
if got_key != want_key:
    die("solis-archive-keyring .deb keyring bytes do not match repository keyring")
if got_sources != want_sources:
    die("solis-archive-keyring .deb solis.sources bytes do not match repository solis.sources")

print(f"REV={rev}")
print(f"KREL={krel}")
print(f"PKG_VER={ki_ver}")
print(f"KR_DEB={pkgs['solis-archive-keyring'][0]}")
print(f"SYS_DEB={pkgs['solis-system'][0]}")
print(f"KI_DEB={pkgs[ki_pkg][0]}")
print(f"META_DEB={pkgs['linux-image-solis'][0]}")
PY
)
eval "$META"

case "$KREL" in
*-r"$REV") BOOT_NAME="solis-boot-${KREL}.img" ;;
*)         BOOT_NAME="solis-boot-${KREL}-r${REV}.img" ;;
esac
RAW_NAME="solis-debian-13-armhf-r${REV}.img"
ZST_NAME="${RAW_NAME}.zst"

say "release target: r${REV}, kernel ${KREL} (${PKG_VER}), ext4 ${SIZE_MIB} MiB"

# ---------------------------------------------------------------------------
# 3. Ensure pinned stage-base.tar exists and matches pins.sh + packages.txt
# ---------------------------------------------------------------------------
WANT_BASE=$(cat "$HERE/pins.sh" "$HERE/packages.txt" | sha256sum | cut -c1-64)
if [ ! -s "$BASE_OUT/stage-base.tar" ] || [ "$(cat "$BASE_OUT/stage-base.inputs" 2>/dev/null || true)" != "$WANT_BASE" ]; then
	say "building missing/stale Debian stage-base.tar in $BASE_OUT"
	SOLIS_DEBIAN_OUT="$BASE_OUT" "$HERE/build.sh" base
fi
if [ -f "$BASE_OUT/stage-base.tar.sha256" ]; then
	(cd "$BASE_OUT" && sha256sum -c --quiet stage-base.tar.sha256) ||
		die "$BASE_OUT/stage-base.tar failed stage-base.tar.sha256 check"
fi

# ---------------------------------------------------------------------------
# 4. Create isolated working directory (cleaned on exit)
# ---------------------------------------------------------------------------
WORK_PARENT=$(dirname "$OUT_DIR")
mkdir -p "$WORK_PARENT"
WORK=$(mktemp -d "$WORK_PARENT/.solis-release.XXXXXX")
R="$WORK/rootfs"
STAGE="$WORK/stage"
cleanup() {
	if [ -d "$R" ]; then
		"$NS" run rm -rf --one-file-system "$R" 2>/dev/null || rm -rf "$R" 2>/dev/null || true
	fi
	rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT
mkdir -p "$R" "$STAGE"

# ---------------------------------------------------------------------------
# 5. Independently build & LK-verify the boot image on the host from the .debs
# ---------------------------------------------------------------------------
say "building & verifying $BOOT_NAME from $SYS_DEB + $KI_DEB"
BR="$WORK/boot-root"
mkdir -p "$BR"
for deb in "$SYS_DEB" "$KI_DEB"; do
	rm -rf "$WORK/unpack"
	mkdir -p "$WORK/unpack"
	(
		cd "$WORK/unpack"
		ar x "$DEB_DIR/$deb"
		data_tar=$(ls data.tar.*)
		tar -xf "$data_tar" -C "$BR"
	)
done
SOLIS_ROOT="$BR" TMPDIR="$WORK" "$BR/usr/sbin/solis-bootimg" build "$KREL" --no-stage \
	--output "$WORK/$BOOT_NAME" >/dev/null
MKBOOT="$BR/usr/lib/solis-boot/mkbootimg_solis"
BOOT_ID=$("$MKBOOT" identity "$WORK/$BOOT_NAME")
KID=$("$MKBOOT" kernel-id --zimage "$BR/boot/vmlinuz-$KREL" \
	--dtb "$BR/usr/lib/solis-kernel/$KREL/mt6739-skyroam-solis-lite-wifi.dtb")
NOTES=$(tr -d ' \n\r' < "$BR/usr/lib/solis-kernel/$KREL/kernel-notes.sha256")
BASE_ID=$("$MKBOOT" cpio-id "$BR/usr/lib/solis-boot/initramfs_debian.cpio.gz")
for want in LAYOUT=dual VARIANT=debian_wifi "KERNEL_RELEASE=$KREL" \
	"KERNEL_SHA256=$KID" "KERNEL_NOTES=$NOTES" "INITRAMFS_ID=$BASE_ID"; do
	printf '%s\n' "$BOOT_ID" | grep -qx "$want" ||
		die "$BOOT_NAME failed identity check (missing $want)"
done
BOOT_BUNDLE_ID=$(printf '%s\n' "$BOOT_ID" | sed -n 's/^BOOT_BUNDLE_ID=//p')
BOOT_TREE_ID=$(printf '%s\n' "$BOOT_ID" | sed -n 's/^TREE_ID=//p')
python3 "$K7/tools/mkbootimg_solis.py" check "$WORK/$BOOT_NAME" >/dev/null
BOOT_SHA256=$(sha256sum "$WORK/$BOOT_NAME" | cut -c1-64)
BOOT_BYTES=$(wc -c < "$WORK/$BOOT_NAME" | tr -d ' ')
echo "  ok   $BOOT_NAME ($BOOT_BYTES B, sha256 $BOOT_SHA256, bundle $BOOT_BUNDLE_ID)"

# ---------------------------------------------------------------------------
# 6. Build Debian 13 armhf rootfs with overlay + configure + all 5 .debs
# ---------------------------------------------------------------------------
say "unpacking Debian stage-base.tar"
"$NS" run tar -xf "$BASE_OUT/stage-base.tar" -C "$R" --numeric-owner

say "applying overlay and configure.sh"
"$NS" run rsync -rlp --chmod=D755,Fa+rX,Fu+w,Fgo-w "$HERE/overlay/" "$R/"
"$NS" run install -m 644 "$REPO/wifi7/firmware.pins" "$R/etc/solis/wifi-firmware.pins"
"$NS" run cp "$HERE/configure.sh" "$R/root/.solis-configure.sh"
"$NS" chroot "$R" sh -e /root/.solis-configure.sh
"$NS" run rm -f "$R/root/.solis-configure.sh"

say "installing the 4 Solis .deb packages inside the ARM32 chroot"
"$NS" run mkdir -p "$R/root/.solis-debs"
for deb in "$KR_DEB" "$SYS_DEB" "$KI_DEB" "$META_DEB"; do
	"$NS" run cp "$DEB_DIR/$deb" "$R/root/.solis-debs/$deb"
done
# Install keyring & unified solis-system first so zz-solis-bootimg hook is ready
# before linux-image-<krel> postinst triggers it.
"$NS" chroot "$R" dpkg -i \
	"/root/.solis-debs/$KR_DEB" \
	"/root/.solis-debs/$SYS_DEB"
"$NS" chroot "$R" dpkg -i \
	"/root/.solis-debs/$KI_DEB" \
	"/root/.solis-debs/$META_DEB"
"$NS" chroot "$R" apt-mark auto "linux-image-$KREL" >/dev/null
"$NS" run rm -rf "$R/root/.solis-debs"

# Normalize the random mktemp suffix of pending-boot's staging generation for
# byte-for-byte reproducibility while keeping the exact atomic symlink layout.
# shellcheck disable=SC2016
"$NS" run sh -eu -c '
	pb="$1/var/lib/solis/pending-boot"
	sp="$1/var/lib/solis"
	[ -L "$pb" ] || { echo "expected symlink $pb" >&2; exit 1; }
	tgt=$(readlink "$pb")
	[ -d "$sp/$tgt" ] || { echo "missing target $sp/$tgt" >&2; exit 1; }
	if [ "$tgt" != ".pending-boot.init" ]; then
		mv -T "$sp/$tgt" "$sp/.pending-boot.init"
		ln -sfn ".pending-boot.init" "$pb"
	fi
	rm -f "$sp/.pending-boot.lock"
	(cd "$pb" && sha256sum -c --quiet candidate.sha256)
' sh "$R"

# Cross-check: host-built boot image MUST match both chroot-built copies byte-for-byte!
say "cross-checking host-built vs chroot-built boot images"
cmp -s "$WORK/$BOOT_NAME" "$R/boot/solis-boot-$KREL.img" ||
	die "chroot /boot/solis-boot-$KREL.img differs from host-built $BOOT_NAME"
cmp -s "$WORK/$BOOT_NAME" "$R/var/lib/solis/pending-boot/candidate.img" ||
	die "chroot /var/lib/solis/pending-boot/candidate.img differs from host-built $BOOT_NAME"
echo "  ok   host-built, /boot/solis-boot-$KREL.img, and /var/lib/solis/pending-boot/candidate.img are byte-identical"

# Clean build-time dpkg/cache leftovers and finalize runtime config
# shellcheck disable=SC2016
"$NS" run sh -eu -c '
	R=$1
	ln -sfn ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"
	rm -f "$R/var/log/dpkg.log" "$R/var/log/alternatives.log" "$R/var/log/bootstrap.log" \
		"$R/var/log/apt/history.log" "$R/var/log/apt/term.log" "$R/var/log/apt/eipp.log.xz" \
		"$R/var/cache/ldconfig/aux-cache" "$R/var/cache/debconf"/*-old "$R/var/lib/dpkg"/*-old \
		"$R/var/log/faillog" "$R/var/log/lastlog" "$R/var/log/btmp" "$R/var/log/wtmp"
	rm -rf "$R/var/cache/apt/archives"/*.deb "$R/var/cache/apt"/*.bin "$R/root/.cache" "$R/root/.gnupg"
	install -d -m 700 "$R/root/.ssh"
	: > "$R/root/.ssh/authorized_keys"
	chmod 600 "$R/root/.ssh/authorized_keys"
	install -d -m 700 -o 1000 -g 1000 "$R/home/solis/.ssh"
	: > "$R/home/solis/.ssh/authorized_keys"
	chown 1000:1000 "$R/home/solis/.ssh/authorized_keys"
	chmod 600 "$R/home/solis/.ssh/authorized_keys"
' sh "$R"

printf 'Solis Lite Debian release image\nrevision: r%s\nkernel: %s (%s)\nsnapshot: %s\nwifi firmware: none\n' \
	"$REV" "$KREL" "$PKG_VER" "$SNAPSHOT" > "$WORK/release.txt"
"$NS" run install -m 644 "$WORK/release.txt" "$R/etc/solis/release"

# ---------------------------------------------------------------------------
# 7. Fail-closed verification of the rootfs tree before packing ext4
# ---------------------------------------------------------------------------
say "verifying installed packages, configs, and hygiene inside chroot"
# shellcheck disable=SC2016
"$NS" chroot "$R" sh -eu -c '
	krel=$1
	[ -z "$(dpkg --audit)" ] || { echo "dpkg --audit not empty" >&2; exit 1; }
	v=$(dpkg --verify solis-archive-keyring solis-system "linux-image-$krel" linux-image-solis)
	[ -z "$v" ] || { echo "dpkg --verify reported mismatches:" >&2; echo "$v" >&2; exit 1; }
	apt-mark showauto "linux-image-$krel" | grep -qx "linux-image-$krel" || { echo "linux-image-$krel not marked auto-installed" >&2; exit 1; }
	solis help >/dev/null
	solis boot verify /var/lib/solis/pending-boot/candidate.img >/dev/null
	visudo -cf /etc/sudoers.d/solis >/dev/null
	sudo -l -U solis | grep -q "NOPASSWD: ALL" || { echo "solis lacks passwordless sudo" >&2; exit 1; }
	perl -c /usr/sbin/solis-grow-root >/dev/null 2>&1
	[ ! -e /etc/systemd/system/solis-failsafe.service ] || { echo "retired solis-failsafe.service still present" >&2; exit 1; }
	[ ! -e /etc/systemd/system/solis-boot-report.timer ] || { echo "retired solis-boot-report.timer still present" >&2; exit 1; }
	[ ! -e /usr/local/sbin/solis-cutover-check ] && [ ! -e /usr/sbin/solis-cutover-check ] || { echo "retired solis-cutover-check still present" >&2; exit 1; }
	apt-get indextargets >/dev/null
	grep -qx "URIs: http://deb.debian.org/debian" /etc/apt/sources.list.d/debian.sources || { echo "missing deb.debian.org in debian.sources" >&2; exit 1; }
	grep -qx "URIs: https://rmarchei.github.io/solis-lite-linux/" /etc/apt/sources.list.d/solis.sources || { echo "missing solis apt repo in solis.sources" >&2; exit 1; }
	! grep -rq snapshot /etc/apt || { echo "snapshot.debian.org still in /etc/apt" >&2; exit 1; }
	# apt-get indextargets regenerates pkgcache.bin with current timestamps
	rm -rf /var/cache/apt/*.bin
' sh "$KREL"

cmp -s "$R/usr/share/keyrings/solis-archive-keyring.pgp" "$REPO_KEYRING" ||
	die "installed solis-archive-keyring.pgp does not match repository keyring"

# shellcheck disable=SC2016
"$NS" run sh -eu -c '
	cd "$1"
	[ -f etc/motd ] && [ ! -s etc/motd ] || { echo "etc/motd not cleared to empty" >&2; exit 1; }
	[ -f etc/machine-id ] && [ ! -s etc/machine-id ] || { echo "etc/machine-id not empty" >&2; exit 1; }
	! ls etc/ssh/ssh_host_* 2>/dev/null | grep -q . || { echo "SSH host keys shipped" >&2; exit 1; }
	[ ! -s root/.ssh/authorized_keys ] && [ ! -s home/solis/.ssh/authorized_keys ] ||
		{ echo "personal SSH keys present in release image" >&2; exit 1; }
	[ "$(stat -c "%a %u %g" etc/solis/bt.conf)" = "600 0 0" ] || { echo "bt.conf bad mode/owner" >&2; exit 1; }
	[ "$(stat -c "%a %u %g" etc/sudoers.d)" = "750 0 0" ] || { echo "sudoers.d bad mode/owner" >&2; exit 1; }
	[ "$(stat -c "%a %u %g" etc/sudoers.d/solis)" = "440 0 0" ] || { echo "sudoers.d/solis bad mode/owner" >&2; exit 1; }
	[ -z "$(ls -A var/lib/solis/wifi)" ] && [ -z "$(ls -A var/lib/solis/bt)" ] ||
		{ echo "wifi/bt state dirs not empty" >&2; exit 1; }
	auto_eff=$(sed -n "s/^[[:space:]]*AUTO_APPLY=\([^[:space:]#]*\).*/\1/p" etc/solis/boot.conf | tail -n 1)
	[ "$auto_eff" = "yes" ] || { echo "etc/solis/boot.conf effective AUTO_APPLY=$auto_eff, expected yes" >&2; exit 1; }
	for mf in var/lib/solis/boot-apply.meta var/lib/solis/boot-apply.trial-ok var/lib/solis/boot-apply.failed; do
		if [ -e "$mf" ] || [ -L "$mf" ]; then
			echo "boot-apply state entry $mf leaked into fresh release image" >&2
			exit 1
		fi
	done
	! find . -xdev -path "*mediatek/mt6739*" | grep -q . || { echo "vendor firmware found in image" >&2; exit 1; }
	[ "$(readlink etc/systemd/system-generators/systemd-gpt-auto-generator)" = /usr/share/solis-system/gpt-auto-generator.mask ] ||
		{ echo "systemd-gpt-auto-generator mask missing" >&2; exit 1; }
	[ -f usr/share/solis-system/gpt-auto-generator.mask ] && [ ! -s usr/share/solis-system/gpt-auto-generator.mask ] ||
		{ echo "gpt-auto-generator.mask missing or non-empty" >&2; exit 1; }
	[ -x usr/sbin/solis-grow-root ] || { echo "solis-grow-root missing" >&2; exit 1; }
	[ -x usr/bin/solis-battery ] || { echo "solis-battery missing" >&2; exit 1; }
	[ ! -e usr/local/lib/solis ] && [ ! -e usr/local/sbin/solis-wifi ] || { echo "legacy /usr/local solis files present" >&2; exit 1; }
' sh "$R"

# Double-check none of the pinned vendor blob SHA-256s appear anywhere in the tree
"$NS" run "$HERE/hash-tree.sh" "$R" > "$WORK/rootfs.sha256"
awk '{print $1}' "$REPO/wifi7/firmware.pins" > "$WORK/vendor.pins"
if grep -q -F -f "$WORK/vendor.pins" "$WORK/rootfs.sha256"; then
	die "pinned vendor firmware blob hash detected in rootfs tree"
fi

# Clamp mtimes for deterministic ext4 layout and refuse xattrs
"$NS" run find "$R" -xdev -newermt "@$IMG_EPOCH" -exec touch -h -d "@$IMG_EPOCH" {} +
if command -v getfattr >/dev/null 2>&1 &&
	"$NS" run getfattr -R -h -m - --absolute-names "$R" 2>/dev/null | grep -q .; then
	die "staging tree carries extended attributes"
fi

# ---------------------------------------------------------------------------
# 8. Pack ext4 image and verify with e2fsck, dumpe2fs, and sandboxed rootcheck.py
# ---------------------------------------------------------------------------
say "packing ext4 image ($RAW_NAME, ${SIZE_MIB} MiB)"
MKE2FS_CONFIG="$HERE/mke2fs.conf" E2FSPROGS_FAKE_TIME="$IMG_EPOCH" \
	"$NS" run mke2fs -q -F -t ext4 \
	-L "$IMG_LABEL" -U "$IMG_UUID" -m 1 \
	-E "hash_seed=$IMG_UUID,lazy_itable_init=0,lazy_journal_init=0,nodiscard,root_owner=0:0" \
	-d "$R" "$WORK/$RAW_NAME" "${SIZE_MIB}M"

say "verifying ext4 filesystem and direct-mode bootability (sandboxed rootcheck.py)"
e2fsck -fn "$WORK/$RAW_NAME"
DUMP=$(dumpe2fs -h "$WORK/$RAW_NAME" 2>/dev/null)
printf '%s\n' "$DUMP" | grep -q '^Filesystem volume name: *solis-debian$' || die "ext4 label mismatch"
printf '%s\n' "$DUMP" | grep -q '^Filesystem state: *clean$' || die "ext4 state not clean"
printf '%s\n' "$DUMP" | grep -q 'has_journal' || die "ext4 missing journal"
WANT_BLOCKS=$((SIZE_MIB * 256))
GOT_BLOCKS=$(printf '%s\n' "$DUMP" | sed -n 's/^Block count: *//p')
[ "$GOT_BLOCKS" = "$WANT_BLOCKS" ] || die "ext4 block count $GOT_BLOCKS != $WANT_BLOCKS"
RES_GDT=$(printf '%s\n' "$DUMP" | sed -n 's/^Reserved GDT blocks: *//p')
[ -n "$RES_GDT" ] && [ "$RES_GDT" -gt 0 ] || die "ext4 has no Reserved GDT blocks (cannot grow online)"
DEV_N=$(debugfs -R 'ls -l /dev' "$WORK/$RAW_NAME" 2>/dev/null | grep . | grep -c -v ' \.\.\? *$' || true)
[ "$DEV_N" = 0 ] || die "/dev in ext4 image is not empty ($DEV_N entries)"

"$SANDBOX" --file "$WORK/$RAW_NAME" --ro "$HERE" -- \
	python3 "$HERE/rootcheck.py" "/work/$RAW_NAME"

RAW_SHA256=$(sha256sum "$WORK/$RAW_NAME" | cut -c1-64)
RAW_BYTES=$(wc -c < "$WORK/$RAW_NAME" | tr -d ' ')
echo "  ok   $RAW_NAME ($RAW_BYTES B, $GOT_BLOCKS blocks, $RES_GDT reserved GDT, sha256 $RAW_SHA256)"

# ---------------------------------------------------------------------------
# 9. Compress with zstd and verify round-trip byte equality
# ---------------------------------------------------------------------------
say "compressing $RAW_NAME -> $ZST_NAME (zstd -$ZSTD_LEVEL -T$ZSTD_THREADS)"
zstd -q -f "-$ZSTD_LEVEL" "-T$ZSTD_THREADS" -o "$STAGE/$ZST_NAME" "$WORK/$RAW_NAME"
zstd -q -t "$STAGE/$ZST_NAME"
ROUNDTRIP=$(zstd -dc "$STAGE/$ZST_NAME" | sha256sum | cut -c1-64)
[ "$ROUNDTRIP" = "$RAW_SHA256" ] || die "zstd round-trip SHA-256 mismatch ($ROUNDTRIP != $RAW_SHA256)"
ZST_SHA256=$(sha256sum "$STAGE/$ZST_NAME" | cut -c1-64)
ZST_BYTES=$(wc -c < "$STAGE/$ZST_NAME" | tr -d ' ')
echo "  ok   $ZST_NAME ($ZST_BYTES B, sha256 $ZST_SHA256)"

# ---------------------------------------------------------------------------
# 10. Assemble release staging directory, SHA256SUMS, optional GPG signature
# ---------------------------------------------------------------------------
install -m 644 "$WORK/$BOOT_NAME" "$STAGE/$BOOT_NAME"
install -m 644 "$REPO_KEYRING" "$STAGE/solis-archive-keyring.pgp"

# Bundle the 4 .deb packages + their SHA256SUMS into a deterministic tarball so
# GitHub Releases never mangles Debian '~' version characters in asset names.
DEBS_TAR="solis-debs-r${REV}.tar"
DEBS_STAGE="$WORK/debs-stage"
mkdir -p "$DEBS_STAGE"
for deb in "$KR_DEB" "$SYS_DEB" "$KI_DEB" "$META_DEB"; do
	install -m 644 "$DEB_DIR/$deb" "$DEBS_STAGE/$deb"
done
(
	cd "$DEBS_STAGE"
	sha256sum ./*.deb | sed 's| \./| |' | LC_ALL=C sort -k2 > SHA256SUMS
	sha256sum --strict -c SHA256SUMS >/dev/null
)
tar --format=gnu --sort=name --mtime="@$IMG_EPOCH" --owner=0 --group=0 --numeric-owner \
	-cf "$STAGE/$DEBS_TAR" -C "$DEBS_STAGE" \
	SHA256SUMS "$KR_DEB" "$SYS_DEB" "$KI_DEB" "$META_DEB"
DEBS_TAR_SHA256=$(sha256sum "$STAGE/$DEBS_TAR" | cut -c1-64)
DEBS_TAR_BYTES=$(wc -c < "$STAGE/$DEBS_TAR" | tr -d ' ')

(
	cd "$STAGE"
	sha256sum \
		"$BOOT_NAME" \
		"$ZST_NAME" \
		"$DEBS_TAR" \
		solis-archive-keyring.pgp \
		| LC_ALL=C sort -k2 > SHA256SUMS
	sha256sum --strict -c SHA256SUMS >/dev/null
)

if [ -n "$GPG_KEY" ]; then
	say "signing SHA256SUMS -> SHA256SUMS.asc with key $GPG_KEY"
	VERIFY_RING=${GPG_KEYRING:-$STAGE/solis-archive-keyring.pgp}
	if [ -n "${SOLIS_APT_GPG_PASSPHRASE:-}" ]; then
		printf '%s' "$SOLIS_APT_GPG_PASSPHRASE" | \
			gpg --batch --yes --pinentry-mode loopback --passphrase-fd 0 \
				--digest-algo SHA512 --local-user "$GPG_KEY" \
				--armor --detach-sign --output "$STAGE/SHA256SUMS.asc" "$STAGE/SHA256SUMS"
	else
		gpg --batch --yes --digest-algo SHA512 --local-user "$GPG_KEY" \
			--armor --detach-sign --output "$STAGE/SHA256SUMS.asc" "$STAGE/SHA256SUMS"
	fi
	gpgv --keyring "$VERIFY_RING" "$STAGE/SHA256SUMS.asc" "$STAGE/SHA256SUMS"
fi

cat > "$STAGE/RELEASE_META" <<EOF
REV=$REV
KREL=$KREL
PKG_VER=$PKG_VER
DEBIAN_SNAPSHOT=$SNAPSHOT
SIZE_MIB=$SIZE_MIB
BOOT_IMG=$BOOT_NAME
BOOT_BYTES=$BOOT_BYTES
BOOT_SHA256=$BOOT_SHA256
BOOT_BUNDLE_ID=$BOOT_BUNDLE_ID
BOOT_TREE_ID=$BOOT_TREE_ID
ROOTFS_ZST=$ZST_NAME
ROOTFS_ZST_BYTES=$ZST_BYTES
ROOTFS_ZST_SHA256=$ZST_SHA256
ROOTFS_RAW=$RAW_NAME
ROOTFS_RAW_BYTES=$RAW_BYTES
ROOTFS_RAW_SHA256=$RAW_SHA256
DEBS_TAR=$DEBS_TAR
DEBS_TAR_BYTES=$DEBS_TAR_BYTES
DEBS_TAR_SHA256=$DEBS_TAR_SHA256
KR_DEB=$KR_DEB
SYS_DEB=$SYS_DEB
KI_DEB=$KI_DEB
META_DEB=$META_DEB
EOF

if [ -d "$OUT_DIR" ]; then
	if [ -n "$(ls -A "$OUT_DIR")" ]; then
		[ "$OVERWRITE" = 1 ] || die "--out became non-empty: $OUT_DIR"
		rm -rf -- "${OUT_DIR:?}"
	else
		rmdir "$OUT_DIR"
	fi
fi
mv -T "$STAGE" "$OUT_DIR"

if [ -n "$KEEP_RAW" ]; then
	mkdir -p "$(dirname "$KEEP_RAW")"
	mv -f "$WORK/$RAW_NAME" "$KEEP_RAW"
	echo "  ok   saved uncompressed ext4 image to $KEEP_RAW"
fi

say "release assets ready in $OUT_DIR:"
cat "$OUT_DIR/SHA256SUMS"
