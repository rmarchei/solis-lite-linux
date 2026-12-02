#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# pack-linux-image.sh KREL VERSION ZIMAGE SYSTEM_MAP CONFIG DTB_WIFI DTB_STAGE2 \
#     NOTES_BIN MODULES_DIR DESCRIPTION OUT_DEB
# The linux-image-KREL package of a Solis kernel: zImage, System.map and
# config in /boot; both DTBs, the SHA-256 of the kernel's ELF .notes and the
# initramfs variant (debian_wifi) in /usr/lib/solis-kernel/KREL; the *.ko
# below MODULES_DIR/kernel and its modules.order, .builtin and
# .builtin.modinfo in /lib/modules/KREL.  Its postinst runs the
# /etc/kernel/postinst.d hooks (solis-boot-tools packs the boot image there).
# KREL, VERSION and DESCRIPTION go into paths, the control file and the
# maintainer scripts, so only plain forms of them are taken.
set -eu
[ $# = 11 ] || { sed -n '4,13p' "$0" >&2; exit 2; }
KREL=$1 PKG_VER=$2 K_ZIMAGE=$3 K_SYSMAP=$4 K_CONFIG=$5 K_DTB_WIFI=$6 K_DTB_S2=$7
K_NOTES_BIN=$8 K_MODS=$9 K_SRC_DESC=${10} KI_DEB=${11}
HERE=$(cd "$(dirname "$0")" && pwd)
die() {
	echo "pack-linux-image: $*" >&2
	exit 1
}
printf '%s\n' "$KREL" | grep -Eqx '[0-9][a-z0-9.+-]{0,63}' && [ "$(printf '%s\n' "$KREL" | wc -l)" = 1 ] ||
	die "kernel release '$KREL' is not [0-9][a-z0-9.+-]*"
case "$KREL" in *..*) die "kernel release '$KREL' holds '..' (solis-bootimg refuses it)" ;; esac
printf '%s\n' "$PKG_VER" | grep -Eqx '([0-9]+:)?[0-9][A-Za-z0-9.+~-]{0,99}' && [ "$(printf '%s\n' "$PKG_VER" | wc -l)" = 1 ] ||
	die "package version '$PKG_VER' is not a Debian version ([epoch:]upstream[-revision])"
case "$PKG_VER" in *-) die "package version '$PKG_VER' has an empty Debian revision" ;; esac
printf '%s\n' "$K_SRC_DESC" | grep -Eqx '[[:print:]]{1,200}' && [ "$(printf '%s\n' "$K_SRC_DESC" | wc -l)" = 1 ] ||
	die "the description is not one line of printable text"
[ -s "$K_NOTES_BIN" ] || die "$K_NOTES_BIN: no kernel notes"
notes=$(sha256sum < "$K_NOTES_BIN") || die "cannot hash $K_NOTES_BIN"
notes=${notes%% *}
printf '%s\n' "$notes" | grep -Eqx '[0-9a-f]{64}' || die "sha256sum gave '$notes' for $K_NOTES_BIN"
KI_PKG="linux-image-${KREL}"
STAGE=$(mktemp -d "$(dirname "$KI_DEB")/.linux-image.XXXXXX")
trap 'rm -rf "${STAGE:?}"' EXIT
KI_STAGE="$STAGE/$KI_PKG"
mkdir -p "$KI_STAGE/DEBIAN" \
	"$KI_STAGE/boot" \
	"$KI_STAGE/usr/lib/solis-kernel/$KREL" \
	"$KI_STAGE/lib/modules/$KREL"

install -m 644 "$K_ZIMAGE" "$KI_STAGE/boot/vmlinuz-$KREL"
install -m 644 "$K_SYSMAP" "$KI_STAGE/boot/System.map-$KREL"
install -m 644 "$K_CONFIG" "$KI_STAGE/boot/config-$KREL"
install -m 644 "$K_DTB_WIFI" "$KI_STAGE/usr/lib/solis-kernel/$KREL/mt6739-skyroam-solis-lite-wifi.dtb"
install -m 644 "$K_DTB_S2" "$KI_STAGE/usr/lib/solis-kernel/$KREL/mt6739-skyroam-solis-lite-stage2.dtb"
printf '%s\n' "$notes" > "$KI_STAGE/usr/lib/solis-kernel/$KREL/kernel-notes.sha256"
printf 'debian_wifi\n' > "$KI_STAGE/usr/lib/solis-kernel/$KREL/initramfs-variant"
printf '%s\n' "$PKG_VER" > "$KI_STAGE/usr/lib/solis-kernel/$KREL/pkg-ver"
chmod 644 "$KI_STAGE/usr/lib/solis-kernel/$KREL/kernel-notes.sha256" \
	"$KI_STAGE/usr/lib/solis-kernel/$KREL/initramfs-variant" \
	"$KI_STAGE/usr/lib/solis-kernel/$KREL/pkg-ver"
(cd "$K_MODS" && find kernel -type f -name '*.ko') > "$STAGE/ko.found" || die "cannot list the modules in $K_MODS/kernel"
LC_ALL=C sort "$STAGE/ko.found" > "$STAGE/ko.list"
[ -s "$STAGE/ko.list" ] || die "no modules in $K_MODS/kernel"
! grep -Evx 'kernel/[A-Za-z0-9._/+-]+\.ko' "$STAGE/ko.list" > /dev/null || die "a module path in $K_MODS that is not plain: $(grep -Evx 'kernel/[A-Za-z0-9._/+-]+\.ko' "$STAGE/ko.list" | head -n 1)"
while read -r f; do
	install -D -m 644 "$K_MODS/$f" "$KI_STAGE/lib/modules/$KREL/$f"
done < "$STAGE/ko.list"
for f in modules.order modules.builtin modules.builtin.modinfo; do
	[ ! -f "$K_MODS/$f" ] || install -m 644 "$K_MODS/$f" "$KI_STAGE/lib/modules/$KREL/$f"
done

SYS_DEP_LINE="Recommends: solis-boot-tools"
case "$PKG_VER" in
*+solis[0-9]*)
	solis_r=${PKG_VER##*+solis}
	case "$solis_r" in
	''|*[!0-9]*) ;;
	*) SYS_DEP_LINE="Depends: solis-system (>= 1.0-solis${solis_r})" ;;
	esac
	;;
esac

cat > "$KI_STAGE/DEBIAN/control" <<EOF
Package: $KI_PKG
Version: $PKG_VER
Architecture: armhf
Maintainer: Ruggero Marchei <ruggero.marchei@daemonzone.net>
Section: kernel
Priority: optional
Provides: linux-image
$SYS_DEP_LINE
Description: Linux $KREL kernel for Skyroam Solis Lite (MT6739)
 $K_SRC_DESC.
 Includes zImage, Solis Lite Wi-Fi/BT and Stage-2 DTBs, CONSYS/Wi-Fi/BT
 kernel modules, and kernel .notes SHA-256 attestation. Triggers
 /etc/kernel/postinst.d/ hooks automatically on install/upgrade, which pack
 the boot image with the stage-3 initramfs of solis-boot-tools.
EOF

cat > "$KI_STAGE/DEBIAN/postinst" <<EOF
#!/bin/sh
set -eu
krel="$KREL"
if [ "\${1:-}" = configure ] || [ "\${1:-}" = abort-remove ]; then
	if command -v depmod >/dev/null 2>&1; then
		depmod -a "\$krel" || true
	fi
fi
if [ "\${1:-}" = configure ]; then
	if [ -d /etc/kernel/postinst.d ]; then
		DEB_MAINT_PARAMS="\$*" run-parts --report --exit-on-error \\
			--arg="\$krel" --arg="/boot/vmlinuz-\$krel" \\
			/etc/kernel/postinst.d
	fi
fi
exit 0
EOF
chmod 755 "$KI_STAGE/DEBIAN/postinst"

cat > "$KI_STAGE/DEBIAN/prerm" <<EOF
#!/bin/sh
set -eu
krel="$KREL"
if [ "\${1:-}" = remove ] && [ "\$(uname -r 2>/dev/null || true)" != "\$krel" ]; then
	rm -f "/lib/modules/\$krel"/modules.alias "/lib/modules/\$krel"/modules.alias.bin \\
		"/lib/modules/\$krel"/modules.builtin.alias.bin "/lib/modules/\$krel"/modules.builtin.bin \\
		"/lib/modules/\$krel"/modules.dep "/lib/modules/\$krel"/modules.dep.bin \\
		"/lib/modules/\$krel"/modules.devname "/lib/modules/\$krel"/modules.softdep \\
		"/lib/modules/\$krel"/modules.symbols "/lib/modules/\$krel"/modules.symbols.bin \\
		"/lib/modules/\$krel"/modules.weakdep 2>/dev/null || true
fi
exit 0
EOF
chmod 755 "$KI_STAGE/DEBIAN/prerm"

cat > "$KI_STAGE/DEBIAN/postrm" <<EOF
#!/bin/sh
set -eu
krel="$KREL"
if [ "\${1:-}" = remove ] || [ "\${1:-}" = purge ]; then
	if [ -d /etc/kernel/postrm.d ]; then
		DEB_MAINT_PARAMS="\$*" run-parts --report \\
			--arg="\$krel" --arg="/boot/vmlinuz-\$krel" \\
			/etc/kernel/postrm.d || true
	fi
	rm -f "/lib/modules/\$krel"/modules.alias "/lib/modules/\$krel"/modules.alias.bin \\
		"/lib/modules/\$krel"/modules.builtin.alias.bin "/lib/modules/\$krel"/modules.builtin.bin \\
		"/lib/modules/\$krel"/modules.dep "/lib/modules/\$krel"/modules.dep.bin \\
		"/lib/modules/\$krel"/modules.devname "/lib/modules/\$krel"/modules.softdep \\
		"/lib/modules/\$krel"/modules.symbols "/lib/modules/\$krel"/modules.symbols.bin \\
		"/lib/modules/\$krel"/modules.weakdep 2>/dev/null || true
	rmdir "/lib/modules/\$krel" 2>/dev/null || true
fi
exit 0
EOF
chmod 755 "$KI_STAGE/DEBIAN/postrm"

python3 "$HERE/mkdeb.py" "$KI_STAGE" "$KI_DEB"
