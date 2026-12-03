#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Reproducible Debian (.deb) kernel and boot-tools builder for the Skyroam Solis Lite.
#
# Modes:
#   ./kernel7/deb-kernel/build-deb.sh [--source local] [--rev r24] \
#       [--make-repo --gpg-key KEY | --make-repo --unsigned]
#   ./kernel7/deb-kernel/build-deb.sh --source debian-backports \
#       [--backports-suite trixie-backports] [--backports-pkg linux-source-7.3] \
#       [--backports-version VER] [--rev r24] [--make-repo ...]
#
# Outputs (in kernel7/out/deb/ by default, or --out DIR):
#   - solis-system_<rev>_armhf.deb (userspace tools, units, MOTD, boot image hooks + initramfs)
#   - solis-archive-keyring_<ver>_all.deb (version pinned in solis-archive-keyring/VERSION)
#   - linux-image-<krel>_<pkgver>_armhf.deb
#   - linux-image-solis_<pkgver>_armhf.deb
#   - SHA256SUMS
#   - (with --make-repo) repo/: the apt repository of make-apt-repo.py
#     (pool/main/, dists/trixie/, InRelease, Release.gpg, archive keyring)

set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
# shellcheck disable=SC1091
. "$K7/env.sh"
if [ -r "$HERE/pins.env" ]; then
	# shellcheck disable=SC1091
	. "$HERE/pins.env"
fi

SOURCE_MODE="local"
REV="${SOLIS_REV:-}"
OUT_DIR="$K7/out/deb"
BP_SUITE="${BACKPORTS_SUITE:-trixie-backports}"
BP_PKG=""
BP_VER="${BACKPORTS_VERSION:-}"
BP_VER_EXPLICIT=0
BP_MIRROR="https://deb.debian.org/debian"
MAKE_REPO=0
REPO_DIR=""
REPO_MERGE=""
GPG_KEY=""
UNSIGNED=0
OFFLINE=0

usage() {
	cat >&2 <<'EOF'
Usage: build-deb.sh [options]
  --source local|debian-backports   Kernel source mode (default: local)
  --rev N                           Solis revision suffix (default: SOLIS_REV in pins.env)
  --out DIR                         Output directory (default: kernel7/out/deb)
  --backports-suite SUITE           Debian suite (default: from pins.env)
  --backports-pkg PKG               Debian linux-source package (default: derived from version)
  --backports-version VER           Pin exact Debian package version, or 'latest' (default: from pins.env)
  --mirror URL                      Debian mirror URL (default: https://deb.debian.org/debian)
  --offline                         Use cached Packages.xz and .deb in kernel7/out/deb-backports/dl/
  --make-repo                       Also write the apt repository (needs --gpg-key or --unsigned)
  --repo-dir DIR                    Repository directory (default: <out>/repo)
  --repo-merge DIR                  Keep the packages of this existing repository
  --gpg-key KEY                     Sign the repository with this secret key (passphrase,
                                    if any, from SOLIS_APT_GPG_PASSPHRASE)
  --unsigned                        Write an unsigned repository (local dry run)
EOF
	exit 2
}

while [ $# -gt 0 ]; do
	case "$1" in
	--source)            SOURCE_MODE=$2; shift 2 ;;
	--rev)               REV=$2; shift 2 ;;
	--out)               OUT_DIR=$2; shift 2 ;;
	--backports-suite)   BP_SUITE=$2; shift 2 ;;
	--backports-pkg)     BP_PKG=$2; shift 2 ;;
	--backports-version) BP_VER=$2; BP_VER_EXPLICIT=1; shift 2 ;;
	--mirror)            BP_MIRROR=$2; shift 2 ;;
	--offline)           OFFLINE=1; shift ;;
	--make-repo)         MAKE_REPO=1; shift ;;
	--repo-dir)          REPO_DIR=$2; shift 2 ;;
	--repo-merge)        REPO_MERGE=$2; shift 2 ;;
	--gpg-key)           GPG_KEY=$2; shift 2 ;;
	--unsigned)          UNSIGNED=1; shift ;;
	-h|--help)           usage ;;
	*)                   echo "unknown option: $1" >&2; usage ;;
	esac
done

case "$SOURCE_MODE" in
local|debian-backports) ;;
*) echo "invalid --source: $SOURCE_MODE" >&2; exit 2 ;;
esac

# Validate REV strictly as a bounded positive decimal integer before Kbuild/packaging.
case "$REV" in
''|0*|*[!0-9]*|???????*)
	echo "invalid --rev '$REV': expected positive decimal integer (1..999999)" >&2
	exit 2
	;;
esac

if [ "$MAKE_REPO" = 1 ]; then
	if [ -n "$GPG_KEY" ] && [ "$UNSIGNED" = 1 ]; then
		echo "--gpg-key and --unsigned conflict" >&2; exit 2
	fi
	if [ -z "$GPG_KEY" ] && [ "$UNSIGNED" = 0 ]; then
		echo "--make-repo needs --gpg-key KEY (signed) or --unsigned (local dry run)" >&2; exit 2
	fi
elif [ -n "$GPG_KEY$REPO_DIR$REPO_MERGE" ] || [ "$UNSIGNED" = 1 ]; then
	echo "--gpg-key, --unsigned, --repo-dir and --repo-merge need --make-repo" >&2; exit 2
fi

mkdir -p "$OUT_DIR" "$K7/out"
WORK=$(mktemp -d "$K7/out/.deb-build.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

# ---------------------------------------------------------------------------
# 1. Build kernel (either reuse/build local 7.3.6 or fetch Debian backports)
# ---------------------------------------------------------------------------
if [ "$SOURCE_MODE" = "local" ]; then
	KW="$K7/out/build-arm-wifi"
	KREL=$(cat "$KW/include/config/kernel.release" 2>/dev/null || true)
	if [ ! -f "$KW/arch/arm/boot/zImage" ] || [ ! -f "$KW/vmlinux" ] || [ -z "$KREL" ] ||
		[ ! -d "$K7/out/modules-wifi-raw/lib/modules/$KREL" ] || [ ! -f "$K7/out/initramfs_debian.cpio.gz" ] ||
		[ ! -f "$K7/boot_mainline7_debian_wifi.img" ]; then
		echo "== Local Wi-Fi kernel build artifacts missing; running kernel7/build.sh..."
		"$K7/build.sh"
	fi
	KREL=$(cat "$KW/include/config/kernel.release")
	KVER_BASE=$(printf '%s' "$KREL" | sed 's/-.*//')
	PKG_VER="${KVER_BASE}-solis${REV}"
	K_ZIMAGE="$KW/arch/arm/boot/zImage"
	K_SYSMAP="$KW/System.map"
	K_CONFIG="$KW/.config"
	K_DTB_WIFI="$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb"
	K_DTB_S2="$KW/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-stage2.dtb"
	K_MOD_RAW="$K7/out/modules-wifi-raw"
	K_NOTES_BIN="$WORK/notes.bin"
	"${CROSS_COMPILE}objcopy" -O binary -j .notes "$KW/vmlinux" "$K_NOTES_BIN"
	K_SRC_DESC="Mainline Linux $KVER_BASE + Solis Lite Rev $REV patch stack"
else
	# Fetch and verify official Debian backports linux-source package
	BP_CACHE="$K7/out/deb-backports"
	mkdir -p "$BP_CACHE/dl"
	PKG_IDX="$BP_CACHE/dl/Packages-$BP_SUITE.xz"
	if [ "$OFFLINE" = 0 ]; then
		echo "== Fetching Debian $BP_SUITE package index from $BP_MIRROR..."
		curl -fsSL "$BP_MIRROR/dists/$BP_SUITE/main/binary-all/Packages.xz" -o "$PKG_IDX"
	else
		[ -f "$PKG_IDX" ] || { echo "offline mode: missing $PKG_IDX" >&2; exit 1; }
	fi

	# Resolve package name and version cleanly (supports pinned, latest-in-series,
	# suite-wide latest, and epoch-prefixed Debian versions).
	if [ "$BP_VER" = "latest" ]; then
		BP_VER=""
	fi
	if [ -z "$BP_PKG" ] && [ -n "$BP_VER" ]; then
		ver_no_epoch=${BP_VER#*:}
		series=$(printf '%s\n' "$ver_no_epoch" | sed -nE 's/^([0-9]+\.[0-9]+).*/\1/p')
		[ -n "$series" ] || { echo "cannot derive linux-source-<major>.<minor> from '$BP_VER'" >&2; exit 1; }
		BP_PKG="linux-source-${series}"
	fi
	if [ -z "$BP_PKG" ] && [ "$BP_VER_EXPLICIT" = 0 ]; then
		echo "missing BACKPORTS_VERSION in pins.env and no --backports-pkg/--backports-version given" >&2
		exit 1
	fi

	META=$(python3 - "$PKG_IDX" "$BP_PKG" "$BP_VER" "$HERE/make-apt-repo.py" <<'PY'
import functools, importlib.machinery, importlib.util, lzma, re, sys

idx_path, want_pkg, want_ver, repo_py = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
loader = importlib.machinery.SourceFileLoader("make_apt_repo", repo_py)
spec = importlib.util.spec_from_loader("make_apt_repo", loader)
mar = importlib.util.module_from_spec(spec)
loader.exec_module(mar)

text = lzma.open(idx_path, "rt", encoding="utf-8", errors="replace").read()
pkg_re = re.compile(r"^linux-source-[0-9]+\.[0-9]+$")
cands = []
for stanza in text.split("\n\n"):
    kv = {}
    for line in stanza.splitlines():
        if ": " in line and not line.startswith(" "):
            k, v = line.split(": ", 1)
            kv[k] = v.strip()
    pkg = kv.get("Package", "")
    if want_pkg:
        if pkg != want_pkg:
            continue
    else:
        if not pkg_re.match(pkg):
            continue
    if want_ver and kv.get("Version") != want_ver:
        continue
    cands.append(kv)

if not cands:
    sys.exit(f"package {want_pkg or 'linux-source-*'} (version={want_ver or 'latest'}) not found in index")

cands.sort(key=functools.cmp_to_key(lambda a, b: mar.version_cmp(a["Version"], b["Version"])))
pick = cands[-1]
print(pick["Package"], pick["Version"], pick["Filename"], pick["SHA256"])
PY
	)
	IFS=' ' read -r BP_PKG DEB_VER DEB_REL_PATH DEB_SHA256 <<EOF
$META
EOF
	DEB_FILE="$BP_CACHE/dl/$(basename "$DEB_REL_PATH")"
	echo "== Selected Debian source package: $BP_PKG $DEB_VER"
	if [ ! -f "$DEB_FILE" ] || [ "$(sha256sum "$DEB_FILE" | cut -c1-64)" != "$DEB_SHA256" ]; then
		[ "$OFFLINE" = 0 ] || { echo "offline mode: missing or bad checksum on $DEB_FILE" >&2; exit 1; }
		echo "== Downloading $BP_MIRROR/$DEB_REL_PATH..."
		curl -fsSL "$BP_MIRROR/$DEB_REL_PATH" -o "$DEB_FILE.tmp"
		got=$(sha256sum "$DEB_FILE.tmp" | cut -c1-64)
		[ "$got" = "$DEB_SHA256" ] || { echo "SHA256 mismatch: $got != $DEB_SHA256" >&2; exit 1; }
		mv -f "$DEB_FILE.tmp" "$DEB_FILE"
	fi
	echo "  ok   verified $DEB_FILE ($DEB_SHA256)"

	BP_SRC="$WORK/bp-src"
	BP_OUT="$WORK/bp-build"
	mkdir -p "$BP_SRC" "$BP_OUT"
	echo "== Extracting Debian linux-source tarball from $(basename "$DEB_FILE")..."
	(
		cd "$WORK"
		ar x "$DEB_FILE"
		data_tar=$(ls data.tar.*)
		mkdir -p "$WORK/extract"
		tar -xf "$data_tar" -C "$WORK/extract"
		src_xz=$(find "$WORK/extract/usr/src" -maxdepth 1 -name 'linux-source-*.tar.xz' | head -n 1)
		[ -n "$src_xz" ] || { echo "no linux-source-*.tar.xz inside $DEB_FILE" >&2; exit 1; }
		tar -xJf "$src_xz" --strip-components=1 -C "$BP_SRC"
	)
	[ -f "$BP_SRC/Makefile" ] || { echo "failed to extract kernel Makefile into $BP_SRC" >&2; exit 1; }

	echo "== Applying Solis Lite base (series) and Wi-Fi/BT (wifi.series) patches onto Debian $DEB_VER..."
	G="git -C $BP_SRC"
	$G init -q -b solis-deb-bp
	$G config user.name "solis-port"
	$G config user.email "solis-port@localhost"
	# Debian linux-source-*.tar.xz appends "/*" to .gitignore (for Debian's
	# Salsa packaging repo); force-add so git tracks the pristine tree.
	$G add -f -A
	GIT_AUTHOR_DATE="2026-01-01T00:00:00Z" GIT_COMMITTER_DATE="2026-01-01T00:00:00Z" \
		$G commit -q -m "Debian $BP_PKG $DEB_VER pristine"
	# If Debian linux-source-7.3 is earlier than 7.3.5 (e.g. 7.3.4-1~bpo13+1),
	# apply the upstream 7.3.5+ generic-adc-battery gpiod error check so
	# canonical patch 0034 applies cleanly without fuzzy hunks.
	if [ -f "$BP_SRC/drivers/power/supply/generic-adc-battery.c" ] && \
	   ! grep -q 'IS_ERR(adc_bat->charge_finished)' "$BP_SRC/drivers/power/supply/generic-adc-battery.c"; then
		echo "  info applying pre-7.3.5 upstream compat patch (generic-adc-battery gpiod check)"
		$G am -q "$HERE/backports-compat/0001-power-supply-generic-adc-battery-check-gpiod-err.patch"
	fi
	if [ ! -f "$BP_SRC/include/net/bluetooth/hci_h4.h" ]; then
		echo "  info applying pre-7.3.6 upstream compat patch (Bluetooth h4_recv_skb helper)"
		$G am -q "$HERE/backports-compat/0002-bluetooth-add-h4-recv-skb-helper.patch"
	fi
	while IFS= read -r p; do
		$G am -q --3way "$K7/patches/$p"
	done < "$K7/patches/series"
	while IFS= read -r rel; do
		$G am -q --3way "$K7/patches/$rel"
	done < "$K7/patches/wifi.series"
	echo "  ok   all $(wc -l < "$K7/patches/series") base + $(wc -l < "$K7/patches/wifi.series") Wi-Fi/BT patches applied cleanly!"

	echo "== Building Debian backports Solis Wi-Fi kernel ($DEB_VER)..."
	# shellcheck disable=SC2086
	make -C "$BP_SRC" O="$BP_OUT" $KARGS solis_defconfig solis_wifi.config
	# Tag Debian backports build with Solis revision so each release kernel
	# is co-installable (/boot/solis-boot-7.3.4+deb13-solis-r28.img) and
	# unambiguous in uname -r / solis boot status.
	"$BP_SRC/scripts/config" --file "$BP_OUT/.config" \
		--set-str CONFIG_LOCALVERSION "+deb13-solis-r${REV}"
	# shellcheck disable=SC2086
	make -C "$BP_SRC" O="$BP_OUT" $KARGS olddefconfig
	# Stamp deterministic Solis revision into uname -v (KBUILD_BUILD_VERSION;
	# Kbuild prepends '#' automatically -> '#1 Solis r28').
	# shellcheck disable=SC2086
	make -C "$BP_SRC" O="$BP_OUT" $KARGS KBUILD_BUILD_VERSION="1 Solis r${REV}" -j"$(nproc)" zImage dtbs modules
	KREL=$(cat "$BP_OUT/include/config/kernel.release")
	grep -q ' write_window_store$' "$BP_OUT/System.map" || { echo "missing write_window_store" >&2; exit 1; }
	grep -q ' mtk_lk_ccci_reclaim_init$' "$BP_OUT/System.map" || { echo "missing mtk_lk_ccci_reclaim_init" >&2; exit 1; }

	K_MOD_RAW="$WORK/bp-mod-raw"
	# shellcheck disable=SC2086
	make -C "$BP_SRC" O="$BP_OUT" $KARGS INSTALL_MOD_PATH="$K_MOD_RAW" DEPMOD=true modules_install
	K_NOTES_BIN="$WORK/notes.bin"
	"${CROSS_COMPILE}objcopy" -O binary -j .notes "$BP_OUT/vmlinux" "$K_NOTES_BIN"

	PKG_VER="${DEB_VER}+solis${REV}"
	K_ZIMAGE="$BP_OUT/arch/arm/boot/zImage"
	K_SYSMAP="$BP_OUT/System.map"
	K_CONFIG="$BP_OUT/.config"
	K_DTB_WIFI="$BP_OUT/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-wifi.dtb"
	K_DTB_S2="$BP_OUT/arch/arm/boot/dts/mediatek/mt6739-skyroam-solis-lite-stage2.dtb"
	K_SRC_DESC="Debian $BP_SUITE $BP_PKG ($DEB_VER) + Solis Lite Rev $REV patch stack"
fi

# The stage-3 base initramfs of solis-boot-tools: built here from the current
# source (it is the same for every kernel), never taken from out/ because it
# exists.  The boot images build.sh made carry out/'s copy: packaging another
# one would ship a candidate that is not what was built and tested.
echo "== Building the stage-3 base initramfs..."
BASE_INITRD="$WORK/initramfs_debian.cpio.gz"
"$K7/tools/make_initramfs.sh" debian "$BASE_INITRD" > /dev/null
if [ "$SOURCE_MODE" = "local" ] && ! cmp -s "$BASE_INITRD" "$K7/out/initramfs_debian.cpio.gz"; then
	echo "out/initramfs_debian.cpio.gz is not the stage-3 initramfs of this source: run kernel7/build.sh first" >&2
	exit 1
fi

# ---------------------------------------------------------------------------
# 2. Package unified solis-system_<ver>_armhf.deb
#    (all Solis userspace tools, unified 'solis' CLI, systemd units, MOTD,
#     stage-3 base initramfs, solis-bootimg, and kernel postinst/postrm hooks;
#     replaces legacy separate solis-boot-tools cleanly on upgrade)
# ---------------------------------------------------------------------------
SYS_VER="1.0-solis${REV}"
SYS_STAGE="$WORK/solis-system"
OV="$K7/debian/overlay"
mkdir -p "$SYS_STAGE/DEBIAN" \
	"$SYS_STAGE/usr/share/solis-system/defaults" \
	"$SYS_STAGE/usr/lib/solis-boot" \
	"$SYS_STAGE/usr/sbin" \
	"$SYS_STAGE/etc/kernel/postinst.d" \
	"$SYS_STAGE/etc/kernel/postrm.d"

install -m 755 "$HERE/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis" \
	"$SYS_STAGE/usr/lib/solis-boot/mkbootimg_solis"
install -m 644 "$BASE_INITRD" \
	"$SYS_STAGE/usr/lib/solis-boot/initramfs_debian.cpio.gz"
install -m 644 "$K7/SHA256SUMS" "$SYS_STAGE/usr/lib/solis-boot/reference-images.sha256"
install -m 755 "$HERE/solis-boot-tools/usr/sbin/solis-bootimg" \
	"$SYS_STAGE/usr/sbin/solis-bootimg"
install -m 755 "$HERE/solis-boot-tools/etc/kernel/postinst.d/zz-solis-bootimg" \
	"$SYS_STAGE/etc/kernel/postinst.d/zz-solis-bootimg"
install -m 755 "$HERE/solis-boot-tools/etc/kernel/postrm.d/zz-solis-bootimg" \
	"$SYS_STAGE/etc/kernel/postrm.d/zz-solis-bootimg"

(
	cd "$OV"
	find . -type f | LC_ALL=C sort | while read -r rel; do
		rel=${rel#./}
		case "$rel" in
		etc/fstab | etc/hostname | etc/hosts | etc/locale.conf | etc/motd)
			continue
			;;
		etc/solis/*.conf)
			base=$(basename "$rel")
			mode=644
			[ "$base" = "bt.conf" ] && mode=600
			install -D -m "$mode" "$OV/$rel" "$SYS_STAGE/usr/share/solis-system/defaults/$base"
			;;
		etc/ssh/sshd_config.d/50-solis-listen.conf)
			install -D -m 644 "$OV/$rel" "$SYS_STAGE/usr/share/solis-system/defaults/sshd/50-solis-listen.conf"
			;;
		etc/sudoers.d/solis)
			install -d -m 750 "$SYS_STAGE/etc/sudoers.d"
			install -m 440 "$OV/$rel" "$SYS_STAGE/$rel"
			;;
		*)
			mode=644
			[ -x "$OV/$rel" ] && mode=755
			install -D -m "$mode" "$OV/$rel" "$SYS_STAGE/$rel"
			;;
		esac
	done
)

install -m 644 "$HERE/solis-system/usr/share/solis-system/solis-apt.sources.example" \
	"$SYS_STAGE/usr/share/solis-system/solis-apt.sources.example"

ln -sf /usr/lib/solis/wifi "$SYS_STAGE/usr/sbin/solis-wifi"
ln -sf /usr/lib/solis/bt "$SYS_STAGE/usr/sbin/solis-bt"

cat > "$SYS_STAGE/DEBIAN/conffiles" <<'EOF'
/etc/sudoers.d/solis
EOF

cat > "$SYS_STAGE/DEBIAN/control" <<EOF
Package: solis-system
Version: $SYS_VER
Architecture: armhf
Maintainer: Ruggero Marchei <ruggero.marchei@daemonzone.net>
Section: admin
Priority: optional
Depends: systemd, udev, coreutils, perl-base, gzip
Provides: solis-boot-tools (= $SYS_VER)
Replaces: solis-boot-tools (<< $SYS_VER)
Conflicts: solis-boot-tools (<< $SYS_VER)
Description: Skyroam Solis Lite userspace tools, boot hooks, systemd units, and configs
 Single unified system package for the Skyroam Solis Lite (MT6739):
 provides the 'solis' CLI (setup, status, wifi, bt, battery, charge, led,
 rtc, ssh-keys, boot, uplink, grow-root), LK boot image tools and kernel hooks
 (solis-bootimg, mkbootimg_solis, stage-3 initramfs), hardware systemd
 units, udev rules, networkd profiles, and modprobe rules. Preserves
 user-edited /etc/solis/*.conf files and custom /etc/motd banners across
 upgrades.
EOF

cat > "$SYS_STAGE/DEBIAN/preinst" <<'EOF'
#!/bin/sh
set -eu
R=${SOLIS_ROOT:-}
TRIAL_DROPIN="$R/etc/systemd/system/ssh.service.d/10-solis-trial.conf"
TRIAL_BAK="$R/var/lib/solis/.10-solis-trial.conf.solis-preserve"
R29_TRIAL_SHA="9e382accdca157a2757b42710a24b0282e5ce3dc82905d413509f835b18b35f9"
if [ "${1:-}" = upgrade ] && [ -f "$TRIAL_DROPIN" ] && [ ! -L "$TRIAL_DROPIN" ]; then
	if [ "$(sha256sum "$TRIAL_DROPIN" 2>/dev/null | cut -c1-64)" != "$R29_TRIAL_SHA" ]; then
		install -d -m 755 "$R/var/lib/solis"
		cp -p "$TRIAL_DROPIN" "$TRIAL_BAK"
	fi
fi
# Capture masked legacy radio timers before dpkg unpack removes obsolete
# non-conffile /etc/systemd/system/solis-{wifi,bt}.timer paths.  Systemd
# treats both a /dev/null symlink and a zero-length unit file as masked.
if [ "${1:-}" = upgrade ]; then
	for u in solis-wifi solis-bt; do
		tm="$R/etc/systemd/system/${u}.timer"
		if { [ -L "$tm" ] && [ "$(readlink "$tm")" = /dev/null ]; } || { [ -f "$tm" ] && [ ! -s "$tm" ]; }; then
			install -d -m 755 "$R/var/lib/solis"
			: > "$R/var/lib/solis/.${u}.timer-masked"
		fi
	done
fi
exit 0
EOF
chmod 755 "$SYS_STAGE/DEBIAN/preinst"

cat > "$SYS_STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -eu
R=${SOLIS_ROOT:-}
LEGACY_MOTD_SHA="3933fb05c6e62a6e77f21e58ea4a970b88849fd04b9154be5f535ad99484f210"
if [ "${1:-}" = configure ]; then
	install -d -m 755 "$R/etc/solis"
	install -d -m 700 "$R/var/lib/solis/wifi" "$R/var/lib/solis/bt"
	for tmpl in "$R/usr/share/solis-system/defaults"/*.conf; do
		[ -f "$tmpl" ] || continue
		base=$(basename "$tmpl")
		dst="$R/etc/solis/$base"
		if [ ! -e "$dst" ]; then
			mode=644
			[ "$base" = "bt.conf" ] && mode=600
			install -m "$mode" "$tmpl" "$dst"
		fi
	done
	if [ -f "$R/etc/solis/bt.conf" ]; then
		chmod 600 "$R/etc/solis/bt.conf"
	fi
	# Seed USB-only SSH listener drop-in only if absent, preserving user Wi-Fi SSH choice across upgrades
	ssh_listen="$R/etc/ssh/sshd_config.d/50-solis-listen.conf"
	if [ ! -e "$ssh_listen" ] && [ -f "$R/usr/share/solis-system/defaults/sshd/50-solis-listen.conf" ]; then
		install -d -m 755 "$R/etc/ssh/sshd_config.d"
		install -m 644 "$R/usr/share/solis-system/defaults/sshd/50-solis-listen.conf" "$ssh_listen"
	fi
	# Direct mode: / is an eMMC partition, and no unit may be generated from
	# the type GUIDs of Android's partitions.  Masked in /etc unless something
	# is there already (an administrator's file is left alone), by a symlink
	# to this package's empty file: that target marks the mask as this
	# package's, for postrm.
	gen=$R/etc/systemd/system-generators/systemd-gpt-auto-generator
	if [ ! -e "$gen" ] && [ ! -L "$gen" ]; then
		install -d -m 755 "$R/etc/systemd/system-generators"
		ln -s /usr/share/solis-system/gpt-auto-generator.mask "$gen"
	fi
	# Retire legacy bring-up units removed in solis26+ and r29 trial SSH hold drop-in
	for want in \
		"$R/etc/systemd/system/sysinit.target.wants/solis-failsafe.service" \
		"$R/etc/systemd/system/sysinit.target.wants/solis-rtc-clock.service" \
		"$R/etc/systemd/system/timers.target.wants/solis-boot-report.timer"; do
		[ -L "$want" ] && rm -f "$want"
	done
	trial_dropin="$R/etc/systemd/system/ssh.service.d/10-solis-trial.conf"
	trial_bak="$R/var/lib/solis/.10-solis-trial.conf.solis-preserve"
	if [ -f "$trial_bak" ]; then
		install -d -m 755 "$R/etc/systemd/system/ssh.service.d"
		mv -f "$trial_bak" "$trial_dropin"
	elif [ -f "$trial_dropin" ] &&
	     [ "$(sha256sum "$trial_dropin" 2>/dev/null | cut -c1-64)" = "9e382accdca157a2757b42710a24b0282e5ce3dc82905d413509f835b18b35f9" ]; then
		rm -f "$trial_dropin"
		rmdir "$R/etc/systemd/system/ssh.service.d" 2>/dev/null || true
	fi
	# Remove obsolete package-created /usr/local/sbin symlinks only if they
	# still point to the retired /usr/local/lib/solis targets.
	for cmd in wifi bt; do
		old="$R/usr/local/sbin/solis-$cmd"
		if [ -L "$old" ] && [ "$(readlink "$old")" = "/usr/local/lib/solis/$cmd" ]; then
			rm -f "$old"
		fi
	done
	# Ensure first-boot rootfs auto-expansion and boot-finalize units are enabled unless masked
	for u in solis-grow-root.service solis-boot-finalize.service; do
		uw="$R/etc/systemd/system/multi-user.target.wants/$u"
		if [ -f "$R/etc/systemd/system/$u" ] && [ ! -e "$uw" ] && [ ! -L "$uw" ]; then
			install -d -m 755 "$R/etc/systemd/system/multi-user.target.wants"
			ln -s "/etc/systemd/system/$u" "$uw"
		fi
	done
	# Migrate solis-wifi / solis-bt from retired timers to direct post-boot services:
	# create the replacement service link BEFORE removing the old timer link so an
	# interrupted upgrade never loses enablement, and do not enable if the old timer
	# was masked (/dev/null) or if an admin later disabled the service.
	for u in solis-wifi solis-bt; do
		tw="$R/etc/systemd/system/timers.target.wants/${u}.timer"
		sw="$R/etc/systemd/system/multi-user.target.wants/${u}.service"
		tm="$R/etc/systemd/system/${u}.timer"
		tm_mark="$R/var/lib/solis/.${u}.timer-masked"
		had_timer=0
		timer_masked=0
		[ -L "$tw" ] && had_timer=1
		if [ -f "$tm_mark" ] || { [ -L "$tm" ] && [ "$(readlink "$tm")" = /dev/null ]; } || { [ -f "$tm" ] && [ ! -s "$tm" ]; }; then
			timer_masked=1
		fi
		if [ -f "$R/etc/systemd/system/${u}.service" ] && [ ! -e "$sw" ] && [ ! -L "$sw" ]; then
			if { [ "$had_timer" = 1 ] && [ "$timer_masked" = 0 ]; } || [ -z "${2:-}" ]; then
				install -d -m 755 "$R/etc/systemd/system/multi-user.target.wants"
				ln -s "/etc/systemd/system/${u}.service" "$sw"
			fi
		fi
		if [ "$had_timer" = 1 ]; then
			rm -f "$tw"
		fi
		rm -f "$tm_mark"
	done
	if [ -f "$R/etc/motd" ]; then
		cur_sha=$(sha256sum "$R/etc/motd" | cut -c1-64)
		if [ "$cur_sha" = "$LEGACY_MOTD_SHA" ]; then
			: > "$R/etc/motd"
		fi
	fi
	if [ -z "$R" ] && [ -d /run/systemd/system ]; then
		if command -v systemctl >/dev/null 2>&1; then
			for old_u in solis-failsafe.service solis-boot-report.timer solis-boot-report.service solis-rtc-clock.service solis-wifi.timer solis-bt.timer; do
				systemctl stop "$old_u" >/dev/null 2>&1 || true
			done
			systemctl daemon-reload || true
			if systemctl is-active --quiet solis-powerbtn.service 2>/dev/null; then
				systemctl restart solis-powerbtn.service || true
			fi
			if systemctl is-active --quiet solis-status.service 2>/dev/null; then
				systemctl restart solis-status.service || true
			fi
			if systemctl is-active --quiet ssh.service 2>/dev/null && command -v sshd >/dev/null 2>&1 && sshd -t >/dev/null 2>&1; then
				systemctl reload ssh.service || true
			fi
		fi
		if command -v udevadm >/dev/null 2>&1; then
			udevadm control --reload || true
		fi
		# If solis-system was upgraded alone (no unbuilt newer Solis kernel waiting
		# in the same dpkg transaction) and the stage-3 base initramfs changed,
		# rebuild the staged or running kernel boot image so initramfs updates ship too.
		if [ -r /run/solis-boot.id ] && [ -x /usr/sbin/solis-bootimg ] &&
		   [ -r /usr/lib/solis-boot/initramfs_debian.cpio.gz ]; then
			newest_unbuilt=0
			for kd in /usr/lib/solis-kernel/*; do
				[ -d "$kd" ] || continue
				kk=$(basename "$kd")
				[ -f "/boot/solis-boot-$kk.img" ] || newest_unbuilt=1
			done
			if [ "$newest_unbuilt" = 0 ]; then
				cur_bi_sha=$(sha256sum /usr/lib/solis-boot/initramfs_debian.cpio.gz 2>/dev/null | cut -c1-64 || true)
				stg_bi_sha=$(sed -n 's/^BASE_INITRD_SHA256=//p' /var/lib/solis/pending-boot/candidate.meta 2>/dev/null | head -n 1 || true)
				stg_krel=$(sed -n 's/^KREL=//p' /var/lib/solis/pending-boot/candidate.meta 2>/dev/null | head -n 1 || true)
				run_krel=$(uname -r 2>/dev/null || true)
				target_krel=""
				if [ -n "$stg_krel" ] && [ -d "/usr/lib/solis-kernel/$stg_krel" ]; then
					target_krel=$stg_krel
				elif [ -n "$run_krel" ] && [ -d "/usr/lib/solis-kernel/$run_krel" ]; then
					target_krel=$run_krel
				fi
				if [ -n "$target_krel" ] && [ -n "$cur_bi_sha" ] && [ "$cur_bi_sha" != "$stg_bi_sha" ]; then
					/usr/sbin/solis-bootimg build "$target_krel" || true
				fi
			fi
		fi
	fi
fi
exit 0
EOF
chmod 755 "$SYS_STAGE/DEBIAN/postinst"

cat > "$SYS_STAGE/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -eu
R=${SOLIS_ROOT:-}
gen=$R/etc/systemd/system-generators/systemd-gpt-auto-generator
case "${1:-}" in
abort-upgrade)
	trial_bak="$R/var/lib/solis/.10-solis-trial.conf.solis-preserve"
	if [ -f "$trial_bak" ]; then
		install -d -m 755 "$R/etc/systemd/system/ssh.service.d"
		mv -f "$trial_bak" "$R/etc/systemd/system/ssh.service.d/10-solis-trial.conf"
	fi
	rm -f "$R/var/lib/solis/.solis-wifi.timer-masked" "$R/var/lib/solis/.solis-bt.timer-masked"
	;;
remove | purge)
	if [ -L "$gen" ] && [ "$(readlink "$gen")" = /usr/share/solis-system/gpt-auto-generator.mask ]; then
		rm -f "$gen"
		rmdir "$R/etc/systemd/system-generators" 2>/dev/null || true
	fi
	;;
esac
exit 0
EOF
chmod 755 "$SYS_STAGE/DEBIAN/postrm"

SYS_DEB="$OUT_DIR/solis-system_${SYS_VER}_armhf.deb"
rm -f "$OUT_DIR"/solis-boot-tools_*.deb "$OUT_DIR"/solis-system_*.deb \
	"$OUT_DIR"/solis-archive-keyring_*.deb "$OUT_DIR"/linux-image-*.deb
python3 "$HERE/mkdeb.py" "$SYS_STAGE" "$SYS_DEB"

# ---------------------------------------------------------------------------
# 2c. Package solis-archive-keyring_<ver>_all.deb (APT signing key + source)
# ---------------------------------------------------------------------------
KR_STAGE="$WORK/solis-archive-keyring"
KR_SRC="$HERE/solis-archive-keyring"
KR_VER_FILE="$KR_SRC/VERSION"
if [ ! -f "$KR_VER_FILE" ]; then
	echo "missing keyring version file: $KR_VER_FILE" >&2
	exit 1
fi
if [ "$(awk 'END { print NR }' "$KR_VER_FILE")" != 1 ]; then
	echo "invalid multi-line or empty version in $KR_VER_FILE" >&2
	exit 1
fi
IFS= read -r KR_VER < "$KR_VER_FILE" || true
KR_VER=$(printf '%s' "$KR_VER" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
if ! printf '%s\n' "$KR_VER" | grep -qE '^[0-9][A-Za-z0-9.+~-]{0,63}$' ||
	printf '%s\n' "$KR_VER" | grep -q '\.\.' ||
	printf '%s\n' "$KR_VER" | grep -q -- '-$'; then
	echo "invalid version in $KR_VER_FILE: '$KR_VER'" >&2
	exit 1
fi
mkdir -p "$KR_STAGE/DEBIAN" \
	"$KR_STAGE/usr/share/keyrings" \
	"$KR_STAGE/etc/apt/sources.list.d"

install -m 644 "$KR_SRC/usr/share/keyrings/solis-archive-keyring.pgp" \
	"$KR_STAGE/usr/share/keyrings/solis-archive-keyring.pgp"
install -m 644 "$KR_SRC/etc/apt/sources.list.d/solis.sources" \
	"$KR_STAGE/etc/apt/sources.list.d/solis.sources"

cat > "$KR_STAGE/DEBIAN/conffiles" <<'EOF'
/etc/apt/sources.list.d/solis.sources
EOF

cat > "$KR_STAGE/DEBIAN/control" <<EOF
Package: solis-archive-keyring
Version: $KR_VER
Architecture: all
Maintainer: Ruggero Marchei <ruggero.marchei@daemonzone.net>
Section: misc
Priority: optional
Recommends: solis-system
Description: OpenPGP archive key and APT source for Skyroam Solis Lite Linux
 Installs the public OpenPGP archive signing key at
 /usr/share/keyrings/solis-archive-keyring.pgp and enables the signed
 Solis Lite APT repository at /etc/apt/sources.list.d/solis.sources so
 'apt update' and 'apt full-upgrade' track Solis Lite kernel and system
 packages automatically (including future archive key renewals).
EOF

KR_DEB="$OUT_DIR/solis-archive-keyring_${KR_VER}_all.deb"
python3 "$HERE/mkdeb.py" "$KR_STAGE" "$KR_DEB"

# ---------------------------------------------------------------------------
# 3. Package linux-image-<krel>_<pkgver>_armhf.deb
# ---------------------------------------------------------------------------
KI_PKG="linux-image-${KREL}"
PKG_VER_FN=${PKG_VER#*:}
KI_DEB="$OUT_DIR/${KI_PKG}_${PKG_VER_FN}_armhf.deb"
"$HERE/pack-linux-image.sh" "$KREL" "$PKG_VER" "$K_ZIMAGE" "$K_SYSMAP" "$K_CONFIG" "$K_DTB_WIFI" "$K_DTB_S2" \
	"$K_NOTES_BIN" "$K_MOD_RAW/lib/modules/$KREL" "$K_SRC_DESC" "$KI_DEB"

# ---------------------------------------------------------------------------
# 3b. Package linux-image-solis_<pkgver>_armhf.deb (kernel metapackage)
# ---------------------------------------------------------------------------
META_STAGE="$WORK/linux-image-solis"
mkdir -p "$META_STAGE/DEBIAN" "$META_STAGE/usr/share/doc/linux-image-solis"

cat > "$META_STAGE/usr/share/doc/linux-image-solis/README.Debian" <<EOF
linux-image-solis is a metapackage that depends on the latest Skyroam Solis Lite
kernel package ($KI_PKG $PKG_VER) and solis-system, so 'apt full-upgrade'
automatically pulls new kernel releases when published to the Solis apt archive.
EOF
chmod 644 "$META_STAGE/usr/share/doc/linux-image-solis/README.Debian"

cat > "$META_STAGE/DEBIAN/control" <<EOF
Package: linux-image-solis
Version: $PKG_VER
Architecture: armhf
Maintainer: Ruggero Marchei <ruggero.marchei@daemonzone.net>
Section: kernel
Priority: optional
Depends: $KI_PKG (= $PKG_VER), solis-system (>= $SYS_VER)
Description: Linux kernel metapackage for Skyroam Solis Lite (MT6739)
 This metapackage depends on the latest Solis Lite Linux kernel image
 ($KI_PKG) and solis-system, allowing 'apt full-upgrade' to track
 new kernel releases automatically.
EOF

META_DEB="$OUT_DIR/linux-image-solis_${PKG_VER_FN}_armhf.deb"
python3 "$HERE/mkdeb.py" "$META_STAGE" "$META_DEB"

# ---------------------------------------------------------------------------
# 3c. The boot candidate these packages make, as the device makes it: the
#     kernel package and solis-system unpacked into an empty root and
#     solis-bootimg build run there.  It must pass the LK checks (with the
#     stock ODM overlay, if there is one) and the full ramdisk verification:
#     the dual-mode stage 3 with variant debian_wifi and this kernel.  In
#     local mode it must be boot_mainline7_debian_wifi.img, byte for byte.
# ---------------------------------------------------------------------------
echo "== Checking the boot candidate of these packages..."
CR="$WORK/candidate-root"
for deb in "$SYS_DEB" "$KI_DEB"; do
	rm -rf "$WORK/unpack"
	mkdir -p "$WORK/unpack" "$CR"
	(cd "$WORK/unpack" && ar x "$deb" && tar -xJf data.tar.xz -C "$CR")
done
SOLIS_ROOT="$CR" TMPDIR="$WORK" "$CR/usr/sbin/solis-bootimg" build "$KREL" --no-stage \
	--output "$WORK/candidate.img" > /dev/null
ID=$("$CR/usr/lib/solis-boot/mkbootimg_solis" identity "$WORK/candidate.img")
KID=$("$CR/usr/lib/solis-boot/mkbootimg_solis" kernel-id --zimage "$CR/boot/vmlinuz-$KREL" \
	--dtb "$CR/usr/lib/solis-kernel/$KREL/mt6739-skyroam-solis-lite-wifi.dtb")
NOTES=$(sha256sum "$K_NOTES_BIN" | cut -c1-64)
for want in LAYOUT=dual VARIANT=debian_wifi "KERNEL_RELEASE=$KREL" "KERNEL_SHA256=$KID" "KERNEL_NOTES=$NOTES" \
	"INITRAMFS_ID=$("$CR/usr/lib/solis-boot/mkbootimg_solis" cpio-id "$CR/usr/lib/solis-boot/initramfs_debian.cpio.gz")"; do
	printf '%s\n' "$ID" | grep -qx "$want" || { echo "the boot candidate is not $want:" >&2; echo "$ID" >&2; exit 1; }
done
ODM="$K7/phase1/stock_odmdtbo_0.dtbo"
if [ "$SOURCE_MODE" = local ]; then KB=$KW; else KB=$BP_OUT; fi
if [ -f "$ODM" ]; then
	python3 "$K7/tools/mkbootimg_solis.py" check "$WORK/candidate.img" --dtbo "$ODM" \
		--fdtoverlay "$KB/scripts/dtc/fdtoverlay" --dtc "$KB/scripts/dtc/dtc" > /dev/null
else
	python3 "$K7/tools/mkbootimg_solis.py" check "$WORK/candidate.img" > /dev/null
fi
if [ "$SOURCE_MODE" = local ] && ! cmp -s "$WORK/candidate.img" "$K7/boot_mainline7_debian_wifi.img"; then
	echo "the packages make a boot candidate other than boot_mainline7_debian_wifi.img: run kernel7/build.sh first" >&2
	exit 1
fi
echo "  ok   $(printf '%s\n' "$ID" | grep -e '^VARIANT=' -e '^BOOT_BUNDLE_ID=' | tr '\n' ' ')"

# ---------------------------------------------------------------------------
# 4. Write SHA256SUMS and the optional apt repository
# ---------------------------------------------------------------------------
(
	cd "$OUT_DIR"
	sha256sum "$(basename "$SYS_DEB")" "$(basename "$KR_DEB")" "$(basename "$KI_DEB")" "$(basename "$META_DEB")" \
		| LC_ALL=C sort > SHA256SUMS
)

if [ "$MAKE_REPO" = 1 ]; then
	set -- build --repo "${REPO_DIR:-$OUT_DIR/repo}"
	[ -z "$REPO_MERGE" ] || set -- "$@" --merge "$REPO_MERGE"
	if [ "$UNSIGNED" = 1 ]; then
		set -- "$@" --unsigned
	else
		set -- "$@" --gpg-key "$GPG_KEY" --require-sign --passphrase-env SOLIS_APT_GPG_PASSPHRASE
	fi
	python3 "$HERE/make-apt-repo.py" "$@" "$SYS_DEB" "$KR_DEB" "$KI_DEB" "$META_DEB"
fi

echo "== Built Debian packages in $OUT_DIR:"
cat "$OUT_DIR/SHA256SUMS"
