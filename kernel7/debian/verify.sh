#!/bin/sh
# shellcheck disable=SC2015,SC2016
# Offline checks of the Debian image and of the tree it was packed from
# (out/debian/rootfs).  Programs of the image run under qemu-user in the same
# unprivileged namespace the build uses.  Exit status 0 = all passed.
#
#   verify.sh                 the image of debian/build.sh
#   verify.sh --release DIR [--allow-unsigned] [--no-unpack]
#                             a release (build-release.sh --out DIR, or its
#                             downloaded assets).  Before anything of it is
#                             decompressed, unpacked or run: SHA256SUMS.asc is
#                             the archive key's signature of SHA256SUMS (only
#                             --allow-unsigned, for a local build, accepts no
#                             .asc), SHA256SUMS lists exactly the boot image,
#                             the rootfs .img.zst, the .deb archive
#                             solis-debs-r<rev>.tar and the keyring, every one
#                             matches, and no other .deb archive is there;
#                             RELEASE_META, unsigned, only adds expectations.
#                             Then the LK boot check and, unless --no-unpack,
#                             the same checks on the tree unpacked from its
#                             ext4 image.
here=$(cd "$(dirname "$0")" && pwd)
ns="$here/ns.sh"
usage() {
	sed -n '7,21p' "$0" >&2
	exit 2
}
rel=""
unsigned=0
no_unpack=0
while [ $# -gt 0 ]; do
	case "$1" in
	--release) [ $# -ge 2 ] || usage; rel=$(cd -- "$2" && pwd) || exit 2; shift 2 ;;
	--allow-unsigned) unsigned=1; shift ;;
	--no-unpack) no_unpack=1; shift ;;
	*) usage ;;
	esac
done
[ -n "$rel" ] || { [ "$unsigned" = 0 ] && [ "$no_unpack" = 0 ]; } || usage
if [ -z "$rel" ]; then
	out=${SOLIS_DEBIAN_OUT:-$(cd "$here/.." && pwd)/out/debian}
else
	out=$(mktemp -d "${TMPDIR:-/tmp}/solis-verify-release.XXXXXX") || exit 1
	trap '[ ! -e "$out/rootfs" ] || "$ns" run rm -rf --one-file-system "$out/rootfs"; rm -rf "$out"' EXIT
fi
# the checks below quote $out inside sh -c strings
case "$out" in
'' | *[!A-Za-z0-9._/+-]*) echo "verify.sh: the work directory '$out' holds characters other than A-Za-z0-9._/+-" >&2; exit 2 ;;
esac
R="$out/rootfs"
img="$out/debian.img"
fail=0

ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }
t() { # t <description> <command...>
	d=$1
	shift
	if "$@" > "$out/verify.last" 2>&1; then ok "$d"; else bad "$d: $(tail -n 2 "$out/verify.last" | tr '\n' ' ')"; fi
}
inroot() { "$ns" chroot "$R" "$@"; }
meta() { [ ! -f "$rel/RELEASE_META" ] || sed -n "s/^$1=//p" "$rel/RELEASE_META" | head -n 1; }
# refuse <reason>: a release that failed authentication; nothing of it is used
refuse() {
	echo "  FAIL  $*"
	echo "SOME CHECKS FAILED (the release was not unpacked)"
	exit 1
}
# valid <value> <ERE>: the whole value, one line without '..', matches
valid() {
	case "$1" in *..* | *"
"*) return 1 ;; esac
	printf '%s\n' "$1" | grep -Eqx -- "$2"
}

# unpack: the image's tree in $R, every entry's mode and owner as in the
# image (debugfs rdump chowns after chmod, which drops setuid and setgid)
unpack() {
	"$ns" run python3 -I - "$img" "$R" <<'PY'
import os, re, stat, subprocess, sys
img, root = sys.argv[1:3]
os.mkdir(root)
r = subprocess.run(["debugfs", "-R", f'rdump / "{root}"', img], capture_output=True, text=True)
errs = [ln for ln in r.stderr.splitlines() if ln and not ln.startswith("debugfs ")]
if r.returncode or errs:
    sys.exit("rdump: " + " / ".join(errs[:3]))
dirs = ["/" + os.path.relpath(d, root) if d != root else "/" for d, _, _ in os.walk(root)]
cmds = "".join(f'ls -l -p "{d}"\n' for d in dirs)
listing = subprocess.run(["debugfs", "-f", "-", img], input=cmds, capture_output=True, text=True, check=True).stdout
cur, seen, fixed, bad = None, 0, 0, []
for ln in listing.splitlines():
    if ln.startswith('debugfs: ls -l -p "'):
        cur = ln[len('debugfs: ls -l -p "'):-1]
        continue
    m = re.fullmatch(r"/(\d+)/([0-7]+)/(\d+)/(\d+)/(.*)/(\d*)/", ln)
    if not m or cur is None or m.group(1) == "0" or m.group(5) in ("", ".", ".."):
        continue
    mode, uid, gid = int(m.group(2), 8), int(m.group(3)), int(m.group(4))
    path = os.path.join(root, cur.lstrip("/"), m.group(5))
    seen += 1
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        bad.append(f"{path[len(root):]}: not unpacked")
        continue
    if stat.S_IFMT(st.st_mode) != stat.S_IFMT(mode) or (st.st_uid, st.st_gid) != (uid, gid):
        bad.append(f"{path[len(root):]}: {st.st_mode:o} {st.st_uid}:{st.st_gid}, image {mode:o} {uid}:{gid}")
    elif not stat.S_ISLNK(mode) and stat.S_IMODE(st.st_mode) != stat.S_IMODE(mode):
        if stat.S_IMODE(st.st_mode) | 0o7000 != stat.S_IMODE(mode) | 0o7000:
            bad.append(f"{path[len(root):]}: mode {st.st_mode:o}, image {mode:o}")
        else:
            os.chmod(path, stat.S_IMODE(mode))
            fixed += 1
print(f"{seen} entries as in the image, {fixed} setuid/setgid/sticky bits restored")
if bad or seen < 1000:
    sys.exit("\n".join(bad[:10]) or f"only {seen} entries")
PY
}

if [ -n "$rel" ]; then
	echo "== release $rel"
	keyring=$(cd "$here/.." && pwd)/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp
	[ -f "$rel/SHA256SUMS" ] || refuse "no SHA256SUMS"
	if [ -f "$rel/SHA256SUMS.asc" ]; then
		gpgv --keyring "$keyring" "$rel/SHA256SUMS.asc" "$rel/SHA256SUMS" > "$out/verify.last" 2>&1 ||
			refuse "SHA256SUMS.asc is not the archive key's signature of SHA256SUMS: $(tail -n 2 "$out/verify.last" | tr '\n' ' ')"
		ok "SHA256SUMS.asc is the archive key's signature of SHA256SUMS"
	elif [ "$unsigned" = 1 ]; then
		echo "  --    no SHA256SUMS.asc: an unsigned local build (--allow-unsigned)"
	else
		refuse "no SHA256SUMS.asc (a published release is signed; --allow-unsigned accepts a local build)"
	fi
	BOOT=""
	ZST=""
	DEBS=""
	KEYS=0
	while IFS= read -r line || [ -n "$line" ]; do
		valid "$line" '[0-9a-f]{64}  [A-Za-z0-9][A-Za-z0-9._+~-]*' || refuse "SHA256SUMS line is not '<sha256>  <plain name>': $line"
		name=${line#*  }
		case "$name" in
		solis-boot-*.img) [ -z "$BOOT" ] || refuse "SHA256SUMS lists two boot images"; BOOT=$name ;;
		solis-debian-13-armhf-r*.img.zst) [ -z "$ZST" ] || refuse "SHA256SUMS lists two rootfs images"; ZST=$name ;;
		solis-debs-r*.tar) [ -z "$DEBS" ] || refuse "SHA256SUMS lists two .deb archives"; DEBS=$name ;;
		solis-archive-keyring.pgp) KEYS=$((KEYS + 1)) ;;
		*) refuse "SHA256SUMS lists $name, which is not a release asset" ;;
		esac
	done < "$rel/SHA256SUMS"
	[ -n "$BOOT" ] && [ -n "$ZST" ] && [ -n "$DEBS" ] && [ "$KEYS" = 1 ] ||
		refuse "SHA256SUMS does not list exactly one boot image, one rootfs .img.zst, one solis-debs-r<rev>.tar and solis-archive-keyring.pgp"
	REV=${ZST#solis-debian-13-armhf-r}
	REV=${REV%.img.zst}
	valid "$REV" '[1-9][0-9]{0,5}' || refuse "$ZST does not name a revision"
	case "$BOOT" in
	solis-boot-*-r"$REV".img) ;;
	*) refuse "$BOOT is not r$REV's" ;;
	esac
	[ "$DEBS" = "solis-debs-r$REV.tar" ] || refuse "$DEBS is not r$REV's"
	for f in "$rel"/solis-debs-*.tar; do
		[ -e "$f" ] || [ -L "$f" ] || continue
		[ "${f##*/}" = "$DEBS" ] || refuse "$rel holds ${f##*/}, which SHA256SUMS does not list"
	done
	(cd "$rel" && sha256sum --strict --quiet -c SHA256SUMS) > "$out/verify.last" 2>&1 ||
		refuse "SHA256SUMS does not verify: $(tail -n 2 "$out/verify.last" | tr '\n' ' ')"
	ok "SHA256SUMS lists exactly $BOOT, $ZST, $DEBS, solis-archive-keyring.pgp, and all of them match"
	cmp -s "$rel/solis-archive-keyring.pgp" "$keyring" || refuse "solis-archive-keyring.pgp is not the repository's keyring"
	ok "solis-archive-keyring.pgp is the repository's keyring"
	for k in BOOT_IMG ROOTFS_ZST REV KREL PKG_VER ROOTFS_RAW_SHA256 SIZE_MIB; do
		v=$(meta "$k")
		[ -n "$v" ] || continue
		case "$k" in
		BOOT_IMG) [ "$v" = "$BOOT" ] ;;
		ROOTFS_ZST) [ "$v" = "$ZST" ] ;;
		REV) [ "$v" = "$REV" ] ;;
		KREL) valid "$v" '[0-9][a-z0-9.+~-]{0,63}' ;;
		PKG_VER) valid "$v" '[0-9][A-Za-z0-9.+~:-]{0,127}' ;;
		ROOTFS_RAW_SHA256) valid "$v" '[0-9a-f]{64}' ;;
		SIZE_MIB) valid "$v" '[1-9][0-9]{2,4}' ;;
		esac || refuse "RELEASE_META $k=$v does not fit this release"
	done
	t "$BOOT passes the LK checks" python3 "$here/../tools/mkbootimg_solis.py" check "$rel/$BOOT"
	if [ "$no_unpack" = 1 ]; then
		if [ "$fail" = 0 ]; then
			echo "ALL CHECKS PASSED (--no-unpack)"
			exit 0
		fi
		echo "SOME CHECKS FAILED (--no-unpack)"
		exit 1
	fi
	raw=$(meta ROOTFS_RAW_SHA256)
	if [ -n "$raw" ]; then
		t "$ZST decompresses to ROOTFS_RAW_SHA256" sh -c \
			'zstd -q -dc -- "$1" > "$2" && [ "$(sha256sum < "$2" | cut -c1-64)" = "$3" ]' sh "$rel/$ZST" "$img" "$raw"
	else
		t "$ZST decompresses (no RELEASE_META: its raw SHA-256 is not known)" sh -c 'zstd -q -dc -- "$1" > "$2"' sh "$rel/$ZST" "$img"
	fi
	if ! unpack > "$out/unpack.log" 2>&1; then
		bad "unpacking the image's tree: $(tail -n 3 "$out/unpack.log" | tr '\n' ' ')"
		exit 1
	fi
	ok "the image's tree unpacked: $(tail -n 1 "$out/unpack.log")"
	KREL=$(meta KREL)
	[ -n "$KREL" ] || KREL=$(cd "$R/boot" && ls solis-boot-*.img 2>/dev/null | sed 's/^solis-boot-//; s/\.img$//')
	valid "$KREL" '[0-9][a-z0-9.+~-]{0,63}' || { bad "the image holds no single /boot/solis-boot-<kernel release>.img"; KREL=unknown; }
	cp "$R/etc/solis/release" "$out/release.txt"
	: > "$out/authorized_keys"
	"$ns" run "$here/hash-tree.sh" "$R" > "$out/rootfs.sha256"
	inroot dpkg-query -W -f '${Package} ${Version} ${Architecture}\n' | sort > "$out/packages.manifest"
	"$ns" run find "$R" -xdev > "$out/rootfs.files"
	sz=$(meta SIZE_MIB)
	if [ -n "$sz" ]; then
		blocks=$((sz * 256))
	else
		blocks=$(dumpe2fs -h "$img" 2>/dev/null | sed -n 's/^Block count: *//p')
	fi
	want_release="Solis Lite Debian release image"
else
	blocks=786432
	want_release="Solis Lite Debian image"
fi

echo "== image"
if [ -z "$rel" ]; then
	t "sha256 matches debian.img.sha256" sh -c "cd '$out' && sha256sum -c debian.img.sha256"
	t "gzip copy decompresses to the same image" sh -c "[ \"\$(gzip -dc '$out/debian.img.gz' | sha256sum | cut -d' ' -f1)\" = \"\$(cut -d' ' -f1 '$out/debian.img.sha256')\" ]"
fi
t "e2fsck -fn: clean" e2fsck -fn "$img"
f=$(dumpe2fs -h "$img" 2>/dev/null)
echo "$f" | grep -q '^Filesystem volume name: *solis-debian$' && ok "label solis-debian" || bad "label"
echo "$f" | grep -q '^Filesystem state: *clean$' && ok "state clean" || bad "state"
echo "$f" | grep -q 'has_journal' && ok "journal present" || bad "no journal"
[ "$(echo "$f" | sed -n 's/^Block count: *//p')" = "$blocks" ] && ok "$((blocks / 256)) MiB ($blocks blocks of 4096)" || bad "size"
[ "$(echo "$f" | sed -n 's/^Reserved GDT blocks: *//p')" -gt 0 ] 2>/dev/null && ok "reserved GDT blocks: can grow online to all of userdata (direct mode)" || bad "no reserved GDT blocks"
[ "$(debugfs -R 'cat /etc/solis/release' "$img" 2>/dev/null | head -n1)" = "$want_release" ] && ok "image holds the tree (/etc/solis/release readable)" || bad "release file not in the image"
n=$(debugfs -R 'ls -l /dev' "$img" 2>/dev/null | grep . | grep -c -v ' \.\.\? *$')
[ "$n" = 0 ] && ok "/dev is empty in the image (devtmpfs at run time)" || bad "/dev holds $n entries"
if [ -n "$rel" ]; then
	t "stage 3 boots it in direct mode (rootcheck.py, sandboxed)" "$here/sandbox.sh" --file "$img" --ro "$here" -- \
		python3 "$here/rootcheck.py" /work/debian.img
	grep -qxF "revision: r$REV" "$out/release.txt" && awk -v k="$KREL" '$1 == "kernel:" && $2 == k { f = 1 } END { exit !f }' "$out/release.txt" &&
		ok "/etc/solis/release names r$REV and $KREL" || bad "/etc/solis/release does not name r$REV and $KREL"
	t "/boot/solis-boot-$KREL.img and the staged candidate are $BOOT" sh -c \
		'cmp -- "$1" "$2/boot/solis-boot-$3.img" && cmp -- "$1" "$2/var/lib/solis/pending-boot/candidate.img"' sh "$rel/$BOOT" "$R" "$KREL"
	t "dpkg --verify: the 4 Solis packages as installed" inroot sh -c \
		'[ -z "$(dpkg --verify solis-archive-keyring solis-system "linux-image-$1" linux-image-solis)" ]' sh "$KREL"
	pv=$(meta PKG_VER)
	pv=${pv:-$(awk '$1 == "linux-image-solis" { print $2 }' "$out/packages.manifest")}
	t "solis-system 1.0-solis$REV and linux-image-solis $pv (solis$REV) installed" sh -c \
		'grep -qxF "solis-system 1.0-solis$1 armhf" "$3" && grep -qxF "linux-image-solis $2 armhf" "$3" && case "$2" in *"solis$1") ;; *) exit 1 ;; esac' \
		sh "$REV" "$pv" "$out/packages.manifest"
fi

echo "== programs of the image under qemu-user"
# through a shell: started directly it would be PID 1 of the namespace and
# try to be the init system
t "systemd --version" inroot sh -c '/usr/lib/systemd/systemd --version' 
head -n 1 "$out/verify.last" | sed 's/^/        /'
t "sshd -t (configuration valid; with a throw-away host key)" inroot sh -c \
	'mkdir -p /run/sshd && ssh-keygen -q -t ed25519 -N "" -f /tmp/k && sshd -t -h /tmp/k'
t "sshd effective settings: USB address only, password only for solis on USB endpoint 172.16.42.1" inroot sh -c \
	'mkdir -p /run/sshd && ssh-keygen -q -t ed25519 -N "" -f /tmp/k &&
	 [ "$(sshd -T -h /tmp/k | grep -x -c -e "listenaddress 172.16.42.1:22" -e "passwordauthentication no" -e "permitrootlogin without-password")" = 3 ] &&
	 sshd -T -h /tmp/k -C user=solis,addr=172.16.42.2,laddr=172.16.42.1 | grep -qx "passwordauthentication yes" &&
	 sshd -T -h /tmp/k -C user=solis,addr=172.16.42.2,laddr=192.168.1.10 | grep -qx "passwordauthentication no" &&
	 sshd -T -h /tmp/k -C user=solis,addr=192.168.1.5,laddr=192.168.1.10 | grep -qx "passwordauthentication no" &&
	 sshd -T -h /tmp/k -C user=root,addr=172.16.42.2,laddr=172.16.42.1 | grep -qx "passwordauthentication no"'
t "default sudo user 'solis' exists (uid 1000, in sudo group, NOPASSWD sudoers valid)" inroot sh -c \
	'[ "$(id -u solis)" = 1000 ] && id -nG solis | grep -qw sudo && sudo -V > /dev/null && visudo -cf /etc/sudoers.d/solis > /dev/null && sudo -l -U solis | grep -q "NOPASSWD: ALL"'
t "systemd-analyze verify: the solis units" inroot sh -c \
	'o=$(systemd-analyze verify --man=no /etc/systemd/system/solis-*.service 2>&1 | grep -v -e "Failed to connect" -e "proceeding" -e "not found" -e "^$"); [ -z "$o" ] || { echo "$o"; exit 1; }'
t "networkd configuration parses (usb0)" inroot sh -c \
	'o=$(/usr/lib/systemd/systemd-networkd --version >/dev/null 2>&1; networkctl --no-pager cat 10-usb0.network 2>&1 | grep -c DHCPServer); [ "$o" -ge 1 ]'
t "syntax of the solis scripts" inroot sh -c \
	'for f in /usr/bin/solis /usr/lib/solis/setup /usr/lib/solis/ssh-keys /usr/lib/solis/usb-gadget /usr/lib/solis/status /usr/lib/solis/wifi /usr/lib/solis/bt /usr/lib/solis/consys /usr/sbin/solis-uplink /usr/bin/solis-battery /usr/sbin/solis-charge /usr/sbin/solis-led /etc/profile.d/solis-path.sh; do sh -n $f || exit 1; done && perl -c /usr/lib/solis/powerbtn && perl -c /usr/sbin/solis-rtc && perl -c /usr/sbin/solis-grow-root'
t "solis unified CLI and GitHub SSH key import (valid key, option/cert rejection, dedup, bad username)" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/sk-test.XXXXXX)
	 trap "rm -rf \"$d\"" EXIT
	 /usr/bin/solis help | grep -q "setup"
	 ssh-keygen -q -t ed25519 -N "" -f "$d/k1"
	 pub1=$(awk "{print \$1 \" \" \$2}" "$d/k1.pub")
	 {
	   printf "command=\"/bin/sh\" %s\n" "$pub1"
	   printf "ssh-ed25519-cert-v01@openssh.com AAAAfake\n"
	   printf "%s\n" "$pub1"
	   printf "not-a-valid-key\n"
	 } > "$d/gh.keys"
	 SOLIS_GH_KEYS_URL="file://$d/gh.keys" SOLIS_SSH_AUTHKEYS="$d/ssh/authorized_keys" \
	   /usr/bin/solis ssh-keys github octocat --yes >/dev/null
	 [ "$(stat -c %a "$d/ssh")" = "700" ]
	 [ "$(stat -c %a "$d/ssh/authorized_keys")" = "600" ]
	 [ "$(wc -l < "$d/ssh/authorized_keys")" = "1" ]
	 grep -qxF "$pub1 github:octocat" "$d/ssh/authorized_keys"
	 if grep -q "command=" "$d/ssh/authorized_keys"; then exit 1; fi
	 # Re-import deduplicates cleanly
	 SOLIS_GH_KEYS_URL="file://$d/gh.keys" SOLIS_SSH_AUTHKEYS="$d/ssh/authorized_keys" \
	   /usr/bin/solis ssh-keys github octocat --yes >/dev/null
	 [ "$(wc -l < "$d/ssh/authorized_keys")" = "1" ]
	 # Invalid username rejected
	 if SOLIS_GH_KEYS_URL="file://$d/gh.keys" SOLIS_SSH_AUTHKEYS="$d/ssh/authorized_keys" \
	   /usr/bin/solis ssh-keys github "bad--user" --yes >/dev/null 2>&1; then exit 1; fi'
t "solis-rtc capability checks (native 1968/s32, base-only s32 cap, legacy/unknown/malformed refusal)" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/sr-test.XXXXXX)
	 trap "rm -rf \"$d\"" EXIT
	 # 1. Sysfs fallback read + usage error
	 printf "1795765935\n" > "$d/since_epoch"
	 mkdir -p "$d/of-native" "$d/of-baseonly" "$d/of-legacy" "$d/of-malformed" "$d/of-emptycompat" "$d/of-generic"
	 printf "mediatek,mt6357-rtc\0" > "$d/of-native/compatible"
	 printf "\000\000\007\260" > "$d/of-native/mediatek,base-year"
	 : > "$d/of-native/skyroam,stock-s32-limit"
	 printf "mediatek,mt6357-rtc\0" > "$d/of-baseonly/compatible"
	 printf "\000\000\007\260" > "$d/of-baseonly/mediatek,base-year"
	 printf "mediatek,mt6357-rtc\0" > "$d/of-legacy/compatible"
	 printf "mediatek,mt6357-rtc\0" > "$d/of-malformed/compatible"
	 printf "\007\260" > "$d/of-malformed/mediatek,base-year"
	 : > "$d/of-emptycompat/compatible"
	 printf "mt6357-rtc\n" > "$d/mtk-name"
	 printf "arm,pl031\0arm,primecell\0" > "$d/of-generic/compatible"
	 out=$(SOLIS_RTC_DEV=/nonexistent SOLIS_RTC_SYS_EPOCH="$d/since_epoch" SOLIS_RTC_OF_NODE="$d/of-native" /usr/sbin/solis-rtc read)
	 printf "%s\n" "$out" | grep -q "^Mode:   native-mtk-s32 (writable)$"
	 printf "%s\n" "$out" | grep -q "^RTC:    2026-11-27 07:52:15 UTC (epoch 1795765935)$"
	 rc=0; /usr/sbin/solis-rtc bogus >/dev/null 2>&1 || rc=$?
	 [ "$rc" = 2 ]
	 # 2. Legacy Rev 18, malformed base-year, empty-compat+mtk-name, and totally unknown RTCs MUST refuse writes/hctosys
	 out=$(SOLIS_RTC_DEV=/nonexistent SOLIS_RTC_SYS_EPOCH="$d/since_epoch" SOLIS_RTC_OF_NODE="$d/of-legacy" /usr/sbin/solis-rtc read)
	 printf "%s\n" "$out" | grep -q "^Mode:   legacy-mtk (read-only/legacy)$"
	 if SOLIS_RTC_DEV=/dev/null SOLIS_RTC_OF_NODE="$d/of-legacy" /usr/sbin/solis-rtc sync >/dev/null 2>&1; then exit 1; fi
	 if SOLIS_RTC_DEV=/dev/null SOLIS_RTC_OF_NODE="$d/of-legacy" /usr/sbin/solis-rtc hctosys >/dev/null 2>&1; then exit 1; fi
	 if SOLIS_RTC_DEV=/dev/null SOLIS_RTC_OF_NODE="$d/of-malformed" /usr/sbin/solis-rtc sync >/dev/null 2>&1; then exit 1; fi
	 if SOLIS_RTC_DEV=/dev/null SOLIS_RTC_OF_NODE="$d/of-emptycompat" SOLIS_RTC_NAME="$d/mtk-name" /usr/sbin/solis-rtc sync >/dev/null 2>&1; then exit 1; fi
	 if SOLIS_RTC_DEV=/dev/null SOLIS_RTC_OF_NODE="$d/no-such-of" SOLIS_RTC_NAME="$d/no-such-name" /usr/sbin/solis-rtc sync >/dev/null 2>&1; then exit 1; fi
	 out=$(SOLIS_RTC_DEV=/nonexistent SOLIS_RTC_SYS_EPOCH="$d/since_epoch" SOLIS_RTC_OF_NODE="$d/no-such-of" SOLIS_RTC_NAME="$d/no-such-name" /usr/sbin/solis-rtc read)
	 printf "%s\n" "$out" | grep -q "^Mode:   unknown (read-only/legacy)$"
	 # 2b. Base-1968 without stock-s32-limit MUST still cap writes at S32_MAX (2147483647); explicit generic (arm,pl031) is writable
	 out=$(SOLIS_RTC_DEV=/nonexistent SOLIS_RTC_SYS_EPOCH="$d/since_epoch" SOLIS_RTC_OF_NODE="$d/of-baseonly" /usr/sbin/solis-rtc read)
	 printf "%s\n" "$out" | grep -q "^Mode:   native-mtk-1968-s32 (writable)$"
	 out=$(SOLIS_RTC_DEV=/nonexistent SOLIS_RTC_SYS_EPOCH="$d/since_epoch" SOLIS_RTC_OF_NODE="$d/of-generic" SOLIS_RTC_NAME="$d/no-such-name" /usr/sbin/solis-rtc read)
	 printf "%s\n" "$out" | grep -q "^Mode:   generic (writable)$"
	 perl -e '\''
	   $ENV{SOLIS_RTC_OF_NODE} = shift;
	   open my $fh, "<", "/usr/sbin/solis-rtc" or die $!;
	   local $/; my $src = <$fh>; close $fh;
	   $src =~ s/my \(\$mode, \$writable, \$max_epoch\) = detect_rtc_mode\(\);.*//s;
	   eval $src; die $@ if $@;
	   my ($m, $w, $mx) = detect_rtc_mode();
	   die "baseonly mode=$m w=$w mx=$mx" unless $m eq "native-mtk-1968-s32" && $w == 1 && $mx == 2147483647;
	 '\'' "$d/of-baseonly"'
t "solis-charge config parsing, managed/legacy/partial modes, session-only wall, and lock serialization" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/sc-test.XXXXXX)
	 cleanup() { umount "$d/etc/charge.conf" 2>/dev/null || true; umount "$d/etc" 2>/dev/null || true; rm -rf "$d"; }
	 trap cleanup EXIT
	 mkdir -p "$d/etc" "$d/chg"
	 sed -e "s|^CONF=.*|CONF=$d/etc/charge.conf|" -e "s|^CHG=.*|CHG=$d/chg|" -e "s|^LOCK=.*|LOCK=$d/lock|" /usr/sbin/solis-charge > "$d/sc"
	 chmod 0755 "$d/sc"
	 # 1. Strict fail-closed config parser (persistent currents strictly <= 480/500 mA)
	 printf "CHARGE=on=off\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=o n\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=on\nCHARGE=bogus\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "broken\nCHARGE=on\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=on\n\rCHARGE=off\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=on\nCHARGE =off\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "  CHARGE=on  # ok\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=on VREG=4208mV ICHG=480mA IINDPM=500mA "
	 printf "CHARGE=on\nCHARGE_VREG_MV=4400\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off VREG=4208mV "
	 printf "CHARGE=on\nCHARGE_ICHG_MA=500\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off VREG=4208mV "
	 printf "CHARGE=on\nCHARGE_IINDPM_MA=2000\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off VREG=4208mV "
	 printf "CHARGE=on\nCHARGE_VREG_MV=4352\nCHARGE_ICHG_MA=480\nCHARGE_IINDPM_MA=500\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=on VREG=4352mV ICHG=480mA IINDPM=500mA "
	 # 2. Missing sysfs + partial sysfs (must fail closed) + legacy 0444 (must work without writing limits) + managed 0644 + profiles + session-only wall
	 "$d/sc" disable >/dev/null && grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 "$d/sc" enable >/dev/null && grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 "$d/sc" apply >/dev/null
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 # Partial: only charge_behaviour exists without limit files -> MUST fail closed and NOT write auto!
	 if "$d/sc" on >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 # Legacy Rev 18 (0444 limits): apply MUST fail closed (inhibit-charge); manual on works without writing 0444 files
	 : > "$d/chg/constant_charge_voltage"
	 : > "$d/chg/constant_charge_current"
	 : > "$d/chg/input_current_limit"
	 chmod 0444 "$d/chg/constant_charge_voltage" "$d/chg/constant_charge_current" "$d/chg/input_current_limit"
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 "$d/sc" apply >/dev/null 2>&1 && grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 "$d/sc" on >/dev/null 2>&1 && grep -qx "auto" "$d/chg/charge_behaviour"
	 if "$d/sc" wall >/dev/null 2>&1; then exit 1; fi
	 # Managed Rev 19 (0644 limits + generation-bound wall control)
	 chmod 0644 "$d/chg/constant_charge_voltage" "$d/chg/constant_charge_current" "$d/chg/input_current_limit"
	 printf "0\n" > "$d/chg/charge_source_gen"
	 : > "$d/chg/charge_wall_gen"
	 printf "standby\n" > "$d/chg/charge_guard"
	 # wall MUST refuse when guard != ok or source_gen == 0
	 if "$d/sc" wall >/dev/null 2>&1; then exit 1; fi
	 printf "ok\n" > "$d/chg/charge_guard"
	 if "$d/sc" wall >/dev/null 2>&1; then exit 1; fi
	 printf "7\n" > "$d/chg/charge_source_gen"
	 "$d/sc" profile longevity >/dev/null && grep -qx "4208000" "$d/chg/constant_charge_voltage" && grep -qx "480000" "$d/chg/constant_charge_current" && grep -qx "500000" "$d/chg/input_current_limit"
	 "$d/sc" profile usb >/dev/null && grep -qx "4352000" "$d/chg/constant_charge_voltage" && grep -qx "480000" "$d/chg/constant_charge_current" && grep -qx "500000" "$d/chg/input_current_limit"
	 # wall is atomic generation-bound & session-only: captures source_gen FIRST and writes it to charge_wall_gen WITHOUT modifying persistent charge.conf!
	 "$d/sc" wall >/dev/null && grep -qx "7" "$d/chg/charge_wall_gen" && grep -qx "CHARGE_IINDPM_MA=500" "$d/etc/charge.conf" && grep -qx "CHARGE_ICHG_MA=480" "$d/etc/charge.conf"
	 # caller-pinned token (e.g. solis-charge wall 3) submits exact pinned token
	 "$d/sc" wall 3 >/dev/null && grep -qx "3" "$d/chg/charge_wall_gen"
	 "$d/sc" profile wall 4 >/dev/null && grep -qx "4" "$d/chg/charge_wall_gen"
	 # explicit empty, zero, leading-zero, or extra-arg pins MUST fail closed without touching charge_wall_gen
	 : > "$d/chg/charge_wall_gen"
	 if "$d/sc" wall "" >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" profile wall "" >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" wall 0 >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" wall 00 >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" wall 01 >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" profile wall 00 >/dev/null 2>&1; then exit 1; fi
	 [ ! -s "$d/chg/charge_wall_gen" ]
	 if "$d/sc" profile bogus >/dev/null 2>&1; then exit 1; fi
	 "$d/sc" disable >/dev/null && grep -qx "inhibit-charge" "$d/chg/charge_behaviour" && grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 "$d/sc" enable >/dev/null && grep -qx "auto" "$d/chg/charge_behaviour" && grep -qx "CHARGE=on" "$d/etc/charge.conf"'
t "solis-status single-authority fault-red (mid-FIFO arrival, active WDT health, flash lock) and powerbtn red isolation" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/led-test.XXXXXX)
	 spid=""
	 cleanup_led() { [ -n "$spid" ] && kill "$spid" 2>/dev/null || true; rm -rf "$d"; }
	 trap cleanup_led EXIT
	 mkdir -p "$d/bat" "$d/chg" "$d/leds/state_red" "$d/leds/data_white"
	 for i in 0 1 2 3 4 5 6 7; do mkdir -p "$d/leds/state_bar$i"; printf "0\n" > "$d/leds/state_bar$i/brightness"; printf "none\n" > "$d/leds/state_bar$i/trigger"; done
	 printf "0\n" > "$d/leds/state_red/brightness"; printf "none\n" > "$d/leds/state_red/trigger"
	 printf "0\n" > "$d/leds/data_white/brightness"
	 printf "LED_BATTERY_IDLE=auto\n" > "$d/power.conf"
	 # Build a test copy of status with redirected sysfs/tmpfs paths (real loop preserved!)
	 sed -e "s|^BAT=.*|BAT=$d/bat|" -e "s|^CHG=.*|CHG=$d/chg|" -e "s|^POWER_CONF=.*|POWER_CONF=$d/power.conf|" \
	     -e "s|^TELEM_CHG=.*|TELEM_CHG=$d/telem-chg|" -e "s|^TELEM_BAT=.*|TELEM_BAT=$d/telem-bat|" \
	     -e "s|^MANUAL_LOCK=.*|MANUAL_LOCK=$d/manual-lock|" \
	     -e "s|^RESTORE_REQ=.*|RESTORE_REQ=$d/restore-req|" \
	     -e "s|/sys/class/leds/|$d/leds/|g" -e "s|/run/solis-led-flash|$d/flash-lock|g" \
	     -e "s|sleep 1|sleep 0.1|g" -e "s|sleep 5|sleep 0.1|g" -e "s|sleep 2|sleep 0.1|g" \
	     /usr/lib/solis/status > "$d/status-run"
	 sed -e "s|/sys/class/leds/|$d/leds/|g" /usr/lib/solis/functions > "$d/functions"
	 sed -i "s|\\. /usr/lib/solis/functions|. $d/functions|" "$d/status-run"
	 chmod 0755 "$d/status-run"
	 wait_eq() {
	   f=$1; want=$2; n=0
	   while [ "$n" -lt 40 ]; do
	     [ "$(cat "$f" 2>/dev/null)" = "$want" ] && return 0
	     sleep 0.05; n=$((n + 1))
	   done
	   echo "timeout waiting for $f == $want (got $(cat "$f" 2>/dev/null))" >&2
	   return 1
	 }
	 # Start real status daemon with telemetry collector
	 printf "0\n" > "$d/chg/online"; printf "adc-error\n" > "$d/chg/charge_guard"; printf "Unspecified failure\n" > "$d/chg/health"
	 printf "\n" > "$d/bat/capacity"; printf "Discharging\n" > "$d/bat/status"; printf "Unknown\n" > "$d/bat/health"
	 "$d/status-run" &
	 spid=$!
	 # 1. Shared VBAT ADC failure: empty capacity + charge_guard=adc-error -> state_red=20!
	 wait_eq "$d/leds/state_red/brightness" "20"
	 # 1b. Exact kernel health strings ("Unspecified failure", "Over voltage") with guard=ok -> state_red=20!
	 printf "ok\n" > "$d/chg/charge_guard"; printf "80\n" > "$d/bat/capacity"; printf "Good\n" > "$d/chg/health"; printf "Good\n" > "$d/bat/health"
	 wait_eq "$d/leds/state_red/brightness" "0"
	 printf "Unspecified failure\n" > "$d/chg/health"
	 wait_eq "$d/leds/state_red/brightness" "20"
	 printf "Good\n" > "$d/chg/health"; printf "Over voltage\n" > "$d/bat/health"
	 wait_eq "$d/leds/state_red/brightness" "20"
	 # 1c. Active-session WDT policy: guard=ok + "Watchdog timer expire" -> red=20; guard=off + "Watchdog timer expire" -> red=0!
	 printf "Good\n" > "$d/bat/health"; printf "Watchdog timer expire\n" > "$d/chg/health"
	 wait_eq "$d/leds/state_red/brightness" "20"
	 printf "off\n" > "$d/chg/charge_guard"
	 wait_eq "$d/leds/state_red/brightness" "0"
	 # 2. Fault under flash lock (verify-error + cap=80) -> state_red=20!
	 printf "Good\n" > "$d/chg/health"; : > "$d/flash-lock"; printf "verify-error\n" > "$d/chg/charge_guard"
	 wait_eq "$d/leds/state_red/brightness" "20"
	 rm -f "$d/flash-lock"
	 # 3. Low battery (12%, discharging, healthy) under LED_BATTERY_IDLE=auto -> red blinks AND white bar0 lit!
	 printf "ok\n" > "$d/chg/charge_guard"; printf "12\n" > "$d/bat/capacity"; printf "Discharging\n" > "$d/bat/status"
	 wait_eq "$d/leds/state_red/trigger" "timer"
	 wait_eq "$d/leds/state_bar0/brightness" "6"
	 kill "$spid" 2>/dev/null || true; wait "$spid" 2>/dev/null || true; spid=""
	 # 4. Faults arriving DURING a blocked capacity FIFO read!
	 #    4a. Sampled charger health ("Watchdog timer expire" with guard=ok) MUST publish BEFORE battery FIFO blocks -> state_red=20 while FIFO is STILL blocked!
	 printf "0\n" > "$d/leds/state_red/brightness"; printf "none\n" > "$d/leds/state_red/trigger"
	 printf "ok\n" > "$d/chg/charge_guard"; printf "Watchdog timer expire\n" > "$d/chg/health"; printf "Good\n" > "$d/bat/health"
	 rm -f "$d/bat/capacity"; mkfifo "$d/bat/capacity"
	 "$d/status-run" &
	 spid=$!
	 wait_eq "$d/leds/state_red/brightness" "20"
	 kill "$spid" 2>/dev/null || true; wait "$spid" 2>/dev/null || true; spid=""
	 #    4b. Healthy start + blocked FIFO -> THEN switch guard=deadline WHILE FIFO is STILL blocked -> state_red=20!
	 printf "0\n" > "$d/leds/state_red/brightness"; printf "none\n" > "$d/leds/state_red/trigger"
	 printf "ok\n" > "$d/chg/charge_guard"; printf "Good\n" > "$d/chg/health"; printf "Good\n" > "$d/bat/health"
	 "$d/status-run" &
	 spid=$!
	 sleep 0.3
	 grep -qx "0" "$d/leds/state_red/brightness"
	 printf "deadline\n" > "$d/chg/charge_guard"
	 wait_eq "$d/leds/state_red/brightness" "20"
	 kill "$spid" 2>/dev/null || true; wait "$spid" 2>/dev/null || true; spid=""
	 rm -f "$d/bat/capacity"; printf "80\n" > "$d/bat/capacity"
	 #    4c. Single recoverable mv failure on TELEM_CHG MUST NOT cache tc_prev: next tick retries and lights state_red=20!
	 printf "0\n" > "$d/leds/state_red/brightness"; printf "none\n" > "$d/leds/state_red/trigger"
	 printf "ok\n" > "$d/chg/charge_guard"; printf "Watchdog timer expire\n" > "$d/chg/health"; printf "Good\n" > "$d/bat/health"
	 mkdir -p "$d/bin"
	 cat > "$d/bin/mv" <<MVEOF
#!/bin/sh
if [ "\$3" = "$d/telem-chg" ] && [ ! -e "$d/mv-failed-once" ]; then
  : > "$d/mv-failed-once"
  exit 1
fi
exec /usr/bin/mv "\$@"
MVEOF
	 chmod 0755 "$d/bin/mv"
	 PATH="$d/bin:$PATH" "$d/status-run" &
	 spid=$!
	 wait_eq "$d/leds/state_red/brightness" "20"
	 [ -e "$d/mv-failed-once" ]
	 kill "$spid" 2>/dev/null || true; wait "$spid" 2>/dev/null || true; spid=""
	 rm -rf "$d/bin" "$d/mv-failed-once"
	 #    4d. Combined failure (Codex R6): first TELEM_CHG mv fails WHILE $BAT/capacity is a blocked FIFO -> independent charger collector MUST still retry and assert state_red=20 while FIFO remains blocked!
	 printf "0\n" > "$d/leds/state_red/brightness"; printf "none\n" > "$d/leds/state_red/trigger"
	 printf "ok\n" > "$d/chg/charge_guard"; printf "Watchdog timer expire\n" > "$d/chg/health"; printf "Good\n" > "$d/bat/health"
	 rm -f "$d/bat/capacity"; mkfifo "$d/bat/capacity"
	 mkdir -p "$d/bin"
	 cat > "$d/bin/mv" <<MVEOF2
#!/bin/sh
if [ "\$3" = "$d/telem-chg" ] && [ ! -e "$d/mv-failed-once2" ]; then
  : > "$d/mv-failed-once2"
  exit 1
fi
exec /usr/bin/mv "\$@"
MVEOF2
	 chmod 0755 "$d/bin/mv"
	 PATH="$d/bin:$PATH" "$d/status-run" &
	 spid=$!
	 wait_eq "$d/leds/state_red/brightness" "20"
	 [ -e "$d/mv-failed-once2" ]
	 kill "$spid" 2>/dev/null || true; wait "$spid" 2>/dev/null || true; spid=""
	 rm -rf "$d/bin" "$d/mv-failed-once2"; rm -f "$d/bat/capacity"; printf "80\n" > "$d/bat/capacity"
	 #    4e. Manual LED mode (solis led): pauses state_bar/data_white/non-fault state_red,
	 #        STILL enforces state_red=20 on real safety faults, and restores all managed LEDs on auto!
	 printf "ok\n" > "$d/chg/charge_guard"; printf "Good\n" > "$d/chg/health"; printf "Good\n" > "$d/bat/health"
	 printf "1\n" > "$d/chg/online"; printf "Discharging\n" > "$d/bat/status"; printf "50\n" > "$d/bat/capacity"
	 "$d/status-run" &
	 spid=$!
	 wait_eq "$d/leds/state_bar0/brightness" "6"
	 wait_eq "$d/leds/state_red/brightness" "0"
	 : > "$d/manual-lock"
	 sleep 0.25
	 printf "15\n" > "$d/leds/state_bar0/brightness"; printf "9\n" > "$d/leds/state_red/brightness"
	 printf "80\n" > "$d/bat/capacity"
	 sleep 0.35
	 grep -qx "15" "$d/leds/state_bar0/brightness"
	 grep -qx "9" "$d/leds/state_red/brightness"
	 printf "hot\n" > "$d/chg/charge_guard"
	 wait_eq "$d/leds/state_red/brightness" "20"
	 # Fast set+auto between polls during a continuing fault MUST still restore state_red=20!
	 printf "20\n" > "$d/leds/state_red/max_brightness"
	 SOLIS_LED_DIR="$d/leds" SOLIS_LED_MANUAL="$d/manual-lock" SOLIS_LED_RESTORE="$d/restore-req" \
	   SOLIS_LED_POWER_CONF="$d/power.conf" /usr/sbin/solis-led set state_red 0 >/dev/null
	 SOLIS_LED_DIR="$d/leds" SOLIS_LED_MANUAL="$d/manual-lock" SOLIS_LED_RESTORE="$d/restore-req" \
	   SOLIS_LED_POWER_CONF="$d/power.conf" /usr/sbin/solis-led auto >/dev/null
	 wait_eq "$d/leds/state_red/brightness" "20"
	 wait_eq "$d/leds/state_bar0/brightness" "6"
	 wait_eq "$d/leds/state_bar6/brightness" "6"
	 printf "ok\n" > "$d/chg/charge_guard"
	 wait_eq "$d/leds/state_red/brightness" "0"
	 kill "$spid" 2>/dev/null || true; wait "$spid" 2>/dev/null || true; spid=""
	 #    4f. ET6034A icon LEDs are 7-bit (0..127): clamp even if an older kernel reports 255,
	 #        so 50% writes 64 (never 128/0x80 which turns hardware off) and 128 is rejected.
	 mkdir -p "$d/leds/signal_white" "$d/leds/signal_red"
	 printf "255\n" > "$d/leds/signal_white/max_brightness"
	 printf "127\n" > "$d/leds/signal_red/max_brightness"
	 printf "0\n" > "$d/leds/signal_white/brightness"; printf "0\n" > "$d/leds/signal_red/brightness"
	 printf "[none] timer pattern\n" > "$d/leds/signal_white/trigger"
	 printf "[none] timer pattern\n" > "$d/leds/signal_red/trigger"
	 SOLIS_LED_DIR="$d/leds" SOLIS_LED_MANUAL="$d/manual-lock" SOLIS_LED_RESTORE="$d/restore-req" \
	   SOLIS_LED_POWER_CONF="$d/power.conf" /usr/sbin/solis-led set signal 50% >/dev/null
	 grep -qx "64" "$d/leds/signal_white/brightness"
	 grep -qx "64" "$d/leds/signal_red/brightness"
	 SOLIS_LED_DIR="$d/leds" SOLIS_LED_MANUAL="$d/manual-lock" SOLIS_LED_RESTORE="$d/restore-req" \
	   SOLIS_LED_POWER_CONF="$d/power.conf" /usr/sbin/solis-led set signal_white max >/dev/null
	 grep -qx "127" "$d/leds/signal_white/brightness"
	 if SOLIS_LED_DIR="$d/leds" SOLIS_LED_MANUAL="$d/manual-lock" SOLIS_LED_RESTORE="$d/restore-req" \
	   SOLIS_LED_POWER_CONF="$d/power.conf" /usr/sbin/solis-led set signal_white 128 >/dev/null 2>&1; then
	   echo "solis-led unexpectedly accepted brightness 128 on ET6034A icon LED" >&2
	   exit 1
	 fi
	 test_out=$(SOLIS_LED_DIR="$d/leds" SOLIS_LED_MANUAL="$d/manual-lock" SOLIS_LED_RESTORE="$d/restore-req" \
	   SOLIS_LED_POWER_CONF="$d/power.conf" /usr/sbin/solis-led test 0.02)
	 printf "%s\n" "$test_out" | grep -q "signal_white   (64/127)"
	 printf "%s\n" "$test_out" | grep -q "signal_red     (64/127)"
	 printf "0\n" > "$d/chg/online"
	 # 5. powerbtn strict single-authority isolation: short-press animations (both known AND unknown capacity) MUST NEVER write state_red!
	 printf "20\n" > "$d/leds/state_red/brightness"
	 chmod 0444 "$d/leds/state_red/brightness" "$d/leds/state_red/trigger"
	 printf "100.0 0.0\n" > "$d/uptime"
	 perl -e '\''
	   $ENV{SOLIS_POWERBTN_BAT}        = shift;
	   $ENV{SOLIS_POWERBTN_CHG}        = shift;
	   $ENV{SOLIS_POWERBTN_LEDS}       = shift;
	   $ENV{SOLIS_POWERBTN_FLASH_LOCK} = shift;
	   $ENV{SOLIS_POWERBTN_UPTIME}     = shift;
	   $ENV{SOLIS_POWERBTN_KMSG}       = "/dev/null";
	   our ($pressed, $hold_deadline, $rebooting, $flash_active, @anim_steps, $anim_due, $flash_seq);
	   my $src2 = do { open my $f2, "<", "/usr/lib/solis/powerbtn" or die $!; local $/; <$f2> };
	   $src2 =~ s/my \$dev = find_pwr_dev\(\);.*?sub cancel_anim/(\$pressed, \$hold_deadline, \$rebooting, \$flash_active, \@anim_steps, \$anim_due, \$flash_seq) = (0, undef, 0, 0, (), undef, 0);\nsub cancel_anim/s;
	   $src2 =~ s/sub trigger_hold_reboot.*//s;
	   eval $src2; die $@ if $@;
	   # Intercept write_file_str to fail hard if powerbtn EVER attempts to touch state_red during short press!
	   no warnings "redefine";
	   my $orig_w = \&write_file_str;
	   *write_file_str = sub {
	     my ($p, $v) = @_;
	     die "powerbtn illegally wrote state_red ($p = $v) during short-press animation!" if $p =~ /state_red/;
	     return $orig_w->($p, $v);
	   };
	   # Unknown capacity short press (flashes outer white bars, never touches state_red)
	   $orig_w->("$ENV{SOLIS_POWERBTN_BAT}/capacity", "\n");
	   start_short_press_anim();
	   die "expected 6 white flash steps" unless scalar(@anim_steps) == 6;
	   for my $step (@anim_steps) { $step->[1]->(); }
	   # Known capacity short press (lights white bars, never touches state_red)
	   $orig_w->("$ENV{SOLIS_POWERBTN_BAT}/capacity", "50\n");
	   start_short_press_anim();
	   for my $step (@anim_steps) { $step->[1]->(); }
	 '\'' "$d/bat" "$d/chg" "$d/leds" "$d/flash-lock" "$d/uptime"
	 chmod 0644 "$d/leds/state_red/brightness" "$d/leds/state_red/trigger"
	 # 6. powerbtn hold action config parser (missing/legacy/default -> poweroff, reboot -> reboot, bogus -> poweroff)
	 printf "LED_BATTERY_IDLE=auto\n" > "$d/p-legacy.conf"
	 printf "LED_BATTERY_IDLE=auto\nPOWERBTN_HOLD_ACTION=reboot\n" > "$d/p-reboot.conf"
	 printf "POWERBTN_HOLD_ACTION=bogus\n" > "$d/p-bogus.conf"
	 perl -e '\''
	   my ($c_def, $c_leg, $c_reb, $c_bog, $c_miss) = @ARGV;
	   my $src3 = do { open my $f3, "<", "/usr/lib/solis/powerbtn" or die $!; local $/; <$f3> };
	   $src3 =~ s/sub log_msg \{.*//s;
	   eval $src3; die $@ if $@;
	   die "def" unless read_hold_action($c_def) eq "poweroff";
	   die "leg" unless read_hold_action($c_leg) eq "poweroff";
	   die "reb" unless read_hold_action($c_reb) eq "reboot";
	   die "bog" unless read_hold_action($c_bog) eq "poweroff";
	   die "miss" unless read_hold_action($c_miss) eq "poweroff";
	 '\'' "/etc/solis/power.conf" "$d/p-legacy.conf" "$d/p-reboot.conf" "$d/p-bogus.conf" "$d/nonexistent.conf"
	 grep -qx "20" "$d/leds/state_red/brightness"'
t "solis-wifi connect hardened: PSK/open, repeated SSID hex, regdb CC, fail-closed errors, and activation checks" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/sw-test.XXXXXX)
	 cleanup_sw() { chmod 0755 "$d/ro" 2>/dev/null || true; rm -rf "$d"; }
	 trap cleanup_sw EXIT
	 cp /etc/solis/wifi.conf "$d/wifi.conf"
	 mkdir -p "$d/state" "$d/wpadir" "$d/bin"
	 chmod 0750 "$d/wpadir"
	 printf "old-fault\n" > "$d/state/disabled"
	 : > "$d/wifi-disable"
	 # 1. WPA-PSK: lower-case country uppercased, hashed PSK only (no plaintext), 0600, preserves parent dir perms, --no-start does NOT clear disable markers
	 printf "supersecretpass\n" | SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpadir/wpa.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country it --ssid "Test Net" --passphrase-stdin --no-start >/dev/null
	 grep -q "^WIFI_MODE=sta" "$d/wifi.conf"
	 grep -q "^WIFI_COUNTRY=IT" "$d/wifi.conf"
	 [ "$(stat -c %a "$d/wpadir")" = "750" ]
	 [ "$(stat -c %a "$d/wpadir/wpa.conf")" = "600" ]
	 grep -qx "country=IT" "$d/wpadir/wpa.conf"
	 grep -q "psk=[0-9a-f]\{64\}" "$d/wpadir/wpa.conf"
	 if grep -q "supersecretpass" "$d/wpadir/wpa.conf"; then echo "plaintext passphrase leaked" >&2; exit 1; fi
	 [ -e "$d/state/disabled" ]
	 [ -e "$d/wifi-disable" ]
	 # 2. 32-byte repeated-character open SSID MUST hex-encode all 32 bytes (64 hex chars, no od * abbreviation!)
	 rep32="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
	 SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-open.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "$rep32" --open --no-start >/dev/null
	 grep -q "key_mgmt=NONE" "$d/wpa-open.conf"
	 grep -q "ssid=4141414141414141414141414141414141414141414141414141414141414141" "$d/wpa-open.conf"
	 [ "$(stat -c %a "$d/wpa-open.conf")" = "600" ]
	 # 3. Empty/EOF --passphrase-stdin MUST fail (never silently downgrade to open!)
	 if printf "" | SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-eof.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "ClosedNet" --passphrase-stdin --no-start >/dev/null 2>&1; then exit 1; fi
	 [ ! -e "$d/wpa-eof.conf" ]
	 if printf "\n" | SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-empty.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "ClosedNet" --passphrase-stdin --no-start >/dev/null 2>&1; then exit 1; fi
	 [ ! -e "$d/wpa-empty.conf" ]
	 # 4. Rejects bad/unassigned country codes (ZZZ and ZZ not in regulatory.db) and short WPA passphrase
	 if printf "supersecretpass\n" | SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-bad.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country ZZZ --ssid "Test" --passphrase-stdin --no-start >/dev/null 2>&1; then exit 1; fi
	 if printf "supersecretpass\n" | SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-bad.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country ZZ --ssid "Test" --passphrase-stdin --no-start >/dev/null 2>&1; then exit 1; fi
	 if printf "short\n" | SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-bad.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country DE --ssid "Test" --passphrase-stdin --no-start >/dev/null 2>&1; then exit 1; fi
	 # 5. Unmanaged wpa.conf refused without --replace (non-interactive); allowed with --replace and backed up to .bak
	 printf "ctrl_interface=/run/wpa_supplicant\nnetwork={\n\tssid=\"Custom\"\n\tkey_mgmt=NONE\n}\n" > "$d/wpa-custom.conf"
	 if SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-custom.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "NewNet" --open --no-start </dev/null >/dev/null 2>&1; then exit 1; fi
	 grep -q "Custom" "$d/wpa-custom.conf"
	 SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-custom.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "NewNet" --open --replace --no-start </dev/null >/dev/null
	 grep -q "Custom" "$d/wpa-custom.conf.bak"
	 [ "$(stat -c %a "$d/wpa-custom.conf.bak")" = "600" ]
	 # 6. Failed persistence (e.g. target conf is a directory) MUST fail nonzero and preserve prior wpa.conf
	 mkdir -p "$d/badconf-dir"
	 prev_wpa=$(cat "$d/wpa-custom.conf")
	 if SOLIS_WIFI_CONF="$d/badconf-dir" SOLIS_WIFI_WPA_CONF="$d/wpa-custom.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "Other" --open --no-start </dev/null >/dev/null 2>&1; then exit 1; fi
	 [ "$(cat "$d/wpa-custom.conf")" = "$prev_wpa" ]
	 # 7. Activation verification: skipped unit, wrong SSID, missing DHCP MUST fail nonzero; confirmed SSID+IPv4 succeeds and clears markers
	 cat > "$d/bin/sctl-skip" <<EOF
#!/bin/sh
[ "\$1" = "restart" ] && exit 0
[ "\$1" = "is-active" ] && exit 3
exit 1
EOF
	 cat > "$d/bin/sctl-ok" <<EOF
#!/bin/sh
exit 0
EOF
	 cat > "$d/bin/ip-ok" <<EOF
#!/bin/sh
if [ "\$1" = "link" ]; then exit 0; fi
echo "3: wlan0    inet 192.0.2.55/24 brd 192.0.2.255 scope global dynamic wlan0"
EOF
	 cat > "$d/bin/ip-nolease" <<EOF
#!/bin/sh
[ "\$1" = "link" ] && exit 0
exit 0
EOF
	 cat > "$d/bin/wpacli-wrong" <<EOF
#!/bin/sh
printf "wpa_state=COMPLETED\nssid=OtherNet\n"
EOF
	 cat > "$d/bin/wpacli-right" <<EOF
#!/bin/sh
printf "wpa_state=COMPLETED\nssid=LiveNet\n"
EOF
	 chmod 0755 "$d/bin/"*
	 if SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-live.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   SOLIS_WIFI_SKIP_BOOT_WAIT=1 SOLIS_WIFI_CONNECT_TIMEOUT=1 \
	   SOLIS_WIFI_SYSTEMCTL="$d/bin/sctl-skip" SOLIS_WIFI_IP="$d/bin/ip-ok" SOLIS_WIFI_WPA_CLI="$d/bin/wpacli-right" \
	   /usr/sbin/solis-wifi connect --country US --ssid "LiveNet" --open </dev/null >/dev/null 2>&1; then exit 1; fi
	 if SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-live.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   SOLIS_WIFI_SKIP_BOOT_WAIT=1 SOLIS_WIFI_CONNECT_TIMEOUT=1 \
	   SOLIS_WIFI_SYSTEMCTL="$d/bin/sctl-ok" SOLIS_WIFI_IP="$d/bin/ip-ok" SOLIS_WIFI_WPA_CLI="$d/bin/wpacli-wrong" \
	   /usr/sbin/solis-wifi connect --country US --ssid "LiveNet" --open </dev/null >/dev/null 2>&1; then exit 1; fi
	 if SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-live.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   SOLIS_WIFI_SKIP_BOOT_WAIT=1 SOLIS_WIFI_CONNECT_TIMEOUT=1 \
	   SOLIS_WIFI_SYSTEMCTL="$d/bin/sctl-ok" SOLIS_WIFI_IP="$d/bin/ip-nolease" SOLIS_WIFI_WPA_CLI="$d/bin/wpacli-right" \
	   /usr/sbin/solis-wifi connect --country US --ssid "LiveNet" --open </dev/null >/dev/null 2>&1; then exit 1; fi
	 : > "$d/state/disabled"
	 : > "$d/wifi-disable"
	 SOLIS_WIFI_CONF="$d/wifi.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-live.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   SOLIS_WIFI_SKIP_BOOT_WAIT=1 SOLIS_WIFI_CONNECT_TIMEOUT=2 \
	   SOLIS_WIFI_SYSTEMCTL="$d/bin/sctl-ok" SOLIS_WIFI_IP="$d/bin/ip-ok" SOLIS_WIFI_WPA_CLI="$d/bin/wpacli-right" \
	   /usr/sbin/solis-wifi connect --country US --ssid "LiveNet" --open </dev/null >/dev/null
	 [ ! -e "$d/state/disabled" ]
	 [ ! -e "$d/wifi-disable" ]
	 # 11. --no-start MUST leave off-switch present so 90s boot timer cannot activate Wi-Fi
	 rm -f "$d/wifi-disable"
	 SOLIS_WIFI_CONF="$d/wifi-nostart.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-nostart.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable" \
	   /usr/sbin/solis-wifi connect --country US --ssid "StagedNet" --open --no-start </dev/null >/dev/null
	 [ -e "$d/wifi-disable" ]
	 # 12. Interrupted two-file commit recovery: matching wpa_sha rolls forward, mismatched rolls back
	 cp "$d/wpa-nostart.conf" "$d/wpa-rec.conf"
	 printf "WIFI_MODE=off\nWIFI_COUNTRY=DE\n" > "$d/wifi-rec.conf"
	 printf "WIFI_MODE=sta\nWIFI_COUNTRY=US\n" > "$d/wifi-rec.conf.pending"
	 sha256sum "$d/wpa-rec.conf" | cut -c1-64 > "$d/wifi-rec.conf.pending.wpa-sha"
	 SOLIS_WIFI_CONF="$d/wifi-rec.conf" SOLIS_WIFI_WPA_CONF="$d/wpa-rec.conf" \
	   SOLIS_WIFI_STATE_DIR="$d/state" SOLIS_WIFI_SWITCH="$d/wifi-disable-rec" \
	   /usr/sbin/solis-wifi connect --country IT --ssid "NextNet" --open --no-start </dev/null >/dev/null
	 [ ! -e "$d/wifi-rec.conf.pending" ]
	 grep -q "^WIFI_COUNTRY=IT" "$d/wifi-rec.conf"'
t "SSH Wi-Fi policy forbids password auth on WLAN even from 172.16.42.0/24, and setup rolls back on reload failure" inroot sh -eu -c \
	'mkdir -p /run/sshd
	 d=$(mktemp -d /tmp/ssh-policy.XXXXXX)
	 trap "rm -rf \"$d\"" EXIT
	 ssh-keygen -q -t ed25519 -N "" -f "$d/host_ed25519"
	 ssh-keygen -q -t ed25519 -N "" -f "$d/u1"
	 ssh-keygen -q -t ed25519 -N "" -f "$d/u2"
	 # Test effective sshd -T policy when Wi-Fi SSH is enabled (50-solis-listen.conf commented out)
	 cp /etc/ssh/sshd_config "$d/sshd_config"
	 mkdir -p "$d/sshd_config.d"
	 cp /etc/ssh/sshd_config.d/solis.conf "$d/sshd_config.d/solis.conf"
	 printf "# ListenAddress 172.16.42.1\n" > "$d/sshd_config.d/50-solis-listen.conf"
	 sed -i "s|^Include /etc/ssh/sshd_config.d/\*.conf|Include $d/sshd_config.d/*.conf|" "$d/sshd_config"
	 printf "HostKey %s/host_ed25519\n" "$d" >> "$d/sshd_config"
	 sshd -t -f "$d/sshd_config"
	 # WLAN connection from 172.16.42.2 MUST forbid password auth!
	 out_spoof=$(sshd -T -f "$d/sshd_config" -C user=solis,host=localhost,addr=172.16.42.2,laddr=192.168.1.10,lport=22)
	 printf "%s\n" "$out_spoof" | grep -qx "passwordauthentication no"
	 printf "%s\n" "$out_spoof" | grep -qx "kbdinteractiveauthentication no"
	 # USB connection to 172.16.42.1 from 172.16.42.2 retains password auth for solis
	 out_usb=$(sshd -T -f "$d/sshd_config" -C user=solis,host=localhost,addr=172.16.42.2,laddr=172.16.42.1,lport=22)
	 printf "%s\n" "$out_usb" | grep -qx "passwordauthentication yes"
	 # solis setup step 4: failing ssh.service reload MUST roll back 50-solis-listen.conf to USB-only
	 cp /etc/ssh/sshd_config.d/50-solis-listen.conf "$d/sshd_config.d/50-solis-listen.conf"
	 cp "$d/u1.pub" "$d/authorized_keys"
	 printf "#!/bin/sh\nexec sshd -f %s/sshd_config \"\$@\"\n" "$d" > "$d/sshd-wrap"
	 printf "#!/bin/sh\nexit 1\n" > "$d/sctl-fail"
	 chmod 755 "$d/sshd-wrap" "$d/sctl-fail"
	 # Answers: 1:pw=n, 2:wifi=n, 3:sshkeys="", 4:wifissh=y, 5:chg="", 6:hold="", 6b:led="", 7:bt=n
	 printf "n\nn\n\ny\n\n\n\nn\n" | \
	   SOLIS_SETUP_TEST=1 SOLIS_SETUP_SSHD_LISTEN_CONF="$d/sshd_config.d/50-solis-listen.conf" \
	   SOLIS_SETUP_SSHD="$d/sshd-wrap" SOLIS_SETUP_SYSTEMCTL="$d/sctl-fail" \
	   SOLIS_SSH_AUTHKEYS="$d/authorized_keys" SOLIS_SETUP_WIFI_CONF="$d/w.conf" \
	   SOLIS_SETUP_POWER_CONF="$d/p.conf" SOLIS_SETUP_BT_CONF="$d/b.conf" \
	   /usr/lib/solis/setup > "$d/setup.out" 2>&1
	 grep -qx "ListenAddress 172.16.42.1" "$d/sshd_config.d/50-solis-listen.conf"
	 grep -q "ERROR: failed to reload ssh.service" "$d/setup.out"
	 # solis ssh-keys add (pasted key) + github on existing authorized_keys WITHOUT trailing newline
	 tr -d "\n" < "$d/u1.pub" > "$d/auth-nonl"
	 cat "$d/u2.pub" | SOLIS_SSH_AUTHKEYS="$d/auth-nonl" \
	   /usr/lib/solis/ssh-keys add --yes >/dev/null
	 [ "$(ssh-keygen -l -f "$d/auth-nonl" | wc -l | tr -d " ")" = "2" ]
	 ssh-keygen -q -t ed25519 -N "" -f "$d/u3"
	 SOLIS_SSH_AUTHKEYS="$d/auth-nonl" SOLIS_GH_KEYS_URL="file://$d/u3.pub" \
	   /usr/lib/solis/ssh-keys github octocat --yes >/dev/null
	 [ "$(ssh-keygen -l -f "$d/auth-nonl" | wc -l | tr -d " ")" = "3" ]'
t "solis-charge persistence errors and lock serialization" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/sc-test2.XXXXXX)
	 cleanup() { umount "$d/etc/charge.conf" 2>/dev/null || true; umount "$d/etc" 2>/dev/null || true; rm -rf "$d"; }
	 trap cleanup EXIT
	 mkdir -p "$d/etc" "$d/chg"
	 sed -e "s|^CONF=.*|CONF=$d/etc/charge.conf|" -e "s|^CHG=.*|CHG=$d/chg|" -e "s|^LOCK=.*|LOCK=$d/lock|" /usr/sbin/solis-charge > "$d/sc"
	 chmod 0755 "$d/sc"
	 : > "$d/chg/constant_charge_voltage"
	 : > "$d/chg/constant_charge_current"
	 : > "$d/chg/input_current_limit"
	 # 3. Live write errors (/dev/full)
	 ln -sf /dev/full "$d/chg/charge_behaviour"
	 if "$d/sc" disable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 if "$d/sc" apply >/dev/null 2>&1; then exit 1; fi
	 printf "CHARGE=on\n" > "$d/etc/charge.conf"
	 if "$d/sc" apply >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" on >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" off >/dev/null 2>&1; then exit 1; fi
	 # 4. Read-only config dir: disable still inhibits live + warns; enable refuses without enabling live
	 rm -f "$d/chg/charge_behaviour"
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 printf "CHARGE=on\n" > "$d/etc/charge.conf"
	 mount --bind "$d/etc" "$d/etc"
	 mount -o remount,bind,ro "$d/etc"
	 err=$("$d/sc" disable 2>&1 >/dev/null) && exit 1 || true
	 echo "$err" | grep -q "next boot"
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 mount -o remount,bind,rw "$d/etc"
	 printf "CHARGE=off\n" > "$d/etc/charge.conf"
	 mount -o remount,bind,ro "$d/etc"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 umount "$d/etc"
	 # 4b. Read-only single config file in writable dir: commit_conf fails after live enable -> rolls back to inhibit-charge
	 printf "CHARGE=off\n" > "$d/etc/charge.conf"
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 mount --bind "$d/etc/charge.conf" "$d/etc/charge.conf"
	 mount -o remount,bind,ro "$d/etc/charge.conf"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 umount "$d/etc/charge.conf"
	 # 4c. Directory at charge.conf: enable must fail without enabling live or placing tmp inside dir; disable must still inhibit live and fail
	 rm -f "$d/etc/charge.conf"
	 mkdir "$d/etc/charge.conf"
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 [ -z "$(ls -A "$d/etc/charge.conf")" ]
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 if "$d/sc" disable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 [ -z "$(ls -A "$d/etc/charge.conf")" ]
	 rmdir "$d/etc/charge.conf"
	 # 4d. FIFO at charge.conf in RO dir: disable must inhibit live without blocking on FIFO read
	 mkfifo "$d/etc/charge.conf"
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 mount --bind "$d/etc" "$d/etc"
	 mount -o remount,bind,ro "$d/etc"
	 rc=0; timeout 3 "$d/sc" disable >/dev/null 2>&1 || rc=$?
	 [ "$rc" -ne 0 ] || exit 1
	 [ "$rc" -ne 124 ] || exit 1
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 out=$(timeout 3 "$d/sc" status)
	 printf "%s\n" "$out" | grep -q "^Config:    CHARGE=off "
	 umount "$d/etc"
	 rm -f "$d/etc/charge.conf"
	 # 5. Serialization via flock: apply/disable/enable wait for exclusive lock before reading/writing
	 printf "CHARGE=on\n" > "$d/etc/charge.conf"
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 ( exec 9>"$d/lock"; flock -x 9
	   "$d/sc" apply >/dev/null 2>&1 &
	   pid=$!
	   sleep 0.2
	   kill -0 "$pid"
	   grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	   printf "CHARGE=off\n" > "$d/etc/charge.conf"
	   flock -u 9
	   wait "$pid"
	 )
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 ( exec 9>"$d/lock"; flock -x 9
	   "$d/sc" enable >/dev/null 2>&1 &
	   pid=$!
	   sleep 0.2
	   kill -0 "$pid"
	   grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	   flock -u 9
	   wait "$pid"
	 )
	 grep -qx "auto" "$d/chg/charge_behaviour" && grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 ( exec 9>"$d/lock"; flock -x 9
	   "$d/sc" disable >/dev/null 2>&1 &
	   pid=$!
	   sleep 0.2
	   kill -0 "$pid"
	   grep -qx "auto" "$d/chg/charge_behaviour"
	   flock -u 9
	   wait "$pid"
	 )
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour" && grep -qx "CHARGE=off" "$d/etc/charge.conf"'
t "dpkg: nothing half-installed" inroot sh -c '[ -z "$(dpkg --audit)" ]'
t "apt can read its configuration and sources (deb.debian.org, no snapshot)" inroot sh -c \
	'apt-get indextargets > /dev/null && grep -q "URIs: http://deb.debian.org/debian$" /etc/apt/sources.list.d/debian.sources && ! grep -rq snapshot /etc/apt'

echo "== configuration"
en() { inroot systemctl is-enabled "$1" 2>/dev/null; }
for u in ssh.service systemd-networkd.service systemd-resolved.service systemd-timesyncd.service \
	solis-usb-gadget.service solis-status.service solis-powerbtn.service solis-charge.service solis-grow-root.service \
	solis-boot-finalize.service solis-sshd-keygen.service solis-wifi.service solis-bt.service; do
	[ "$(en $u)" = enabled ] && ok "$u enabled" || bad "$u is $(en $u)"
done
for u in fstrim.timer apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer e2scrub_all.timer \
	systemd-pstore.service systemd-networkd-wait-online.service hostapd.service; do
	[ "$(en $u)" = masked ] && ok "$u masked" || bad "$u is $(en $u)"
done
[ "$(inroot systemctl get-default)" = multi-user.target ] && ok "default target multi-user" || bad "default target"
c() { # c <description> <test run as namespace root on the tree>
	d=$1
	shift
	if "$ns" run sh -c 'cd "$1" && eval "$2"' sh "$R" "$*" > /dev/null 2>&1; then ok "$d"; else bad "$d"; fi
}
c "watchdog: RuntimeWatchdogSec=15s, RebootWatchdogSec=30s" "grep -qx RuntimeWatchdogSec=15s etc/systemd/system.conf.d/solis-watchdog.conf && grep -qx RebootWatchdogSec=30s etc/systemd/system.conf.d/solis-watchdog.conf"
c "journal volatile, no /var/log/journal" "grep -qx Storage=volatile etc/systemd/journald.conf.d/solis.conf && [ ! -e var/log/journal ]"
c "machine-id empty (made on first boot)" "[ -f etc/machine-id ] && [ ! -s etc/machine-id ]"
c "no SSH host keys shipped" "! ls etc/ssh/ssh_host_* 2>/dev/null | grep -q ."
c "root: password locked, authorized_keys 0600 in a 0700 directory" "grep -q '^root:[!*]' etc/shadow && [ \"\$(stat -c %a root/.ssh)\" = 700 ] && [ \"\$(stat -c '%a %u' root/.ssh/authorized_keys)\" = '600 0' ]"
c "solis: password hash present, authorized_keys 0600 owned by 1000:1000, sudoers.d/solis 0440 root" "grep -q '^solis:[\$]6[\$]' etc/shadow && [ \"\$(stat -c '%a %u %g' home/solis/.ssh)\" = '700 1000 1000' ] && [ \"\$(stat -c '%a %u %g' home/solis/.ssh/authorized_keys)\" = '600 1000 1000' ] && [ \"\$(stat -c '%a %u %g' etc/sudoers.d)\" = '750 0 0' ] && [ \"\$(stat -c '%a %u %g' etc/sudoers.d/solis)\" = '440 0 0' ]"
c "resolv.conf is systemd-resolved's stub" "[ \"\$(readlink etc/resolv.conf)\" = ../run/systemd/resolve/stub-resolv.conf ]"
c "no hwclock, no fdisk/parted/sgdisk, no mmc-utils" "! ls usr/sbin/hwclock sbin/hwclock usr/sbin/fdisk usr/sbin/parted usr/sbin/sgdisk usr/bin/mmc 2>/dev/null | grep -q ."
c "container leftovers of the base tree removed" "! ls etc/apt/apt.conf.d/docker-* etc/dpkg/dpkg.cfg.d/docker-* usr/sbin/policy-rc.d 2>/dev/null | grep -q ."
c "fstab: / by label, userdata noauto,nofail" "grep -q '^LABEL=solis-debian  */ ' etc/fstab && grep -q '^/dev/mmcblk0p33 .*noauto,nofail' etc/fstab"
c "direct mode: systemd-gpt-auto-generator masked in /etc (as solis-system's postinst does: a symlink to its empty file), nothing below /usr/local, /mnt/userdata an empty mount point, /usr/sbin/solis-grow-root" "[ \"\$(readlink etc/systemd/system-generators/systemd-gpt-auto-generator)\" = /usr/share/solis-system/gpt-auto-generator.mask ] && [ -f usr/share/solis-system/gpt-auto-generator.mask ] && [ ! -s usr/share/solis-system/gpt-auto-generator.mask ] && [ ! -e var/lib/solis/gpt-auto-generator.masked ] && [ ! -e usr/local/lib/systemd/system-generators ] && [ ! -e usr/local/lib/solis ] && [ -d mnt/userdata ] && [ -z \"\$(ls -A mnt/userdata)\" ] && [ -x usr/sbin/solis-grow-root ]"
c "retired bring-up units absent (no failsafe, boot-report, rtc-clock, cutover-check)" "[ ! -e etc/systemd/system/solis-failsafe.service ] && [ ! -e etc/systemd/system/solis-boot-report.timer ] && [ ! -e etc/systemd/system/solis-rtc-clock.service ] && [ ! -e usr/sbin/solis-cutover-check ] && [ ! -e usr/local/sbin/solis-cutover-check ]"
c "getty on ttyGS0 tied to the device (udev rule), autologin drop-in present" "grep -q SYSTEMD_WANTS etc/udev/rules.d/91-solis-ttygs0.rules && grep -q -- '--autologin root' 'etc/systemd/system/serial-getty@.service.d/autologin.conf'"
c "regulatory.db alternative is the upstream-signed copy" \
	"[ \"\$(readlink etc/alternatives/regulatory.db)\" = /lib/firmware/regulatory.db-upstream ] && [ \"\$(readlink etc/alternatives/regulatory.db.p7s)\" = /lib/firmware/regulatory.db.p7s-upstream ]"
c "Wi-Fi off by default (WIFI_MODE=off), direct post-boot service (no timer), state directory empty, mode 700" \
	"grep -qx 'WIFI_MODE=off *#.*' etc/solis/wifi.conf && grep -qx 'WIFI_POWER_SAVE=auto *#.*' etc/solis/wifi.conf && [ ! -e etc/systemd/system/solis-wifi.timer ] && grep -qx 'DefaultDependencies=no' etc/systemd/system/solis-wifi.service && grep -q '^After=.*multi-user\.target' etc/systemd/system/solis-wifi.service && [ -z \"\$(ls -A var/lib/solis/wifi)\" ] && [ \"\$(stat -c %a var/lib/solis/wifi)\" = 700 ]"
c "no trial-boot SSH hold drop-in shipped" "[ ! -e etc/systemd/system/ssh.service.d/10-solis-trial.conf ]"
c "supervised charging default (CHARGE=on, 4352mV/480mA/500mA), idle LED + poweroff hold policy, auto-apply boot default, and /usr CLI paths" \
	"grep -qx 'CHARGE=on' etc/solis/charge.conf && grep -qx 'CHARGE_VREG_MV=4352' etc/solis/charge.conf && grep -qx 'CHARGE_ICHG_MA=480' etc/solis/charge.conf && grep -qx 'CHARGE_IINDPM_MA=500' etc/solis/charge.conf && grep -qx 'LED_BATTERY_IDLE=auto' etc/solis/power.conf && grep -qx 'POWERBTN_HOLD_ACTION=poweroff' etc/solis/power.conf && grep -qx 'AUTO_APPLY=yes' etc/solis/boot.conf && [ -x usr/bin/solis-battery ] && [ -x usr/sbin/solis-charge ] && [ -x usr/sbin/solis-led ] && [ -x usr/sbin/solis-rtc ]"
c "unprivileged ping sysctl, /usr/sbin PATH profile, and logind HandlePowerKey=ignore present" \
	"grep -qx 'net.ipv4.ping_group_range = 0 2147483647' etc/sysctl.d/90-solis.conf && grep -q '/usr/sbin' etc/profile.d/solis-path.sh && grep -qx 'HandlePowerKey=ignore' etc/systemd/logind.conf.d/solis.conf"
c "Bluetooth off by default (BT_MODE=off), direct post-boot service (no timer), bt.conf 0600 root, state directory empty, mode 700" \
	"grep -qx 'BT_MODE=off *#.*' etc/solis/bt.conf && [ ! -e etc/systemd/system/solis-bt.timer ] && grep -qx 'DefaultDependencies=no' etc/systemd/system/solis-bt.service && grep -q '^After=.*multi-user\.target.*solis-wifi\.service' etc/systemd/system/solis-bt.service && [ \"\$(stat -c '%a %u %g' etc/solis/bt.conf)\" = '600 0 0' ] && [ -z \"\$(ls -A var/lib/solis/bt)\" ] && [ \"\$(stat -c %a var/lib/solis/bt)\" = 700 ]"
c "bluetooth.service disabled, btmtkstp blacklisted, no Bluetooth address record outside RAM" \
	"[ \"\$(readlink etc/systemd/system/dbus-org.bluez.service 2>/dev/null)\" = '' ] && ! ls etc/systemd/system/*.wants/bluetooth.service 2>/dev/null | grep -q . && grep -qx 'blacklist btmtkstp' etc/modprobe.d/solis-bt.conf && ! find . -xdev -path '*nvram/BT_Addr' | grep -q ."
c "modprobe.d blacklists the five vendor modules" \
	"[ \"\$(grep -c '^blacklist \\(mtk_wcn_mainline\\|btif\\|wmt_drv\\|wmt_chrdev_wifi\\|wlan_drv_gen2\\)\$' etc/modprobe.d/solis-wifi.conf)\" = 5 ]"
if grep -q '^wifi firmware: none' "$out/release.txt"; then
	c "no MediaTek firmware in the image" "! find . -xdev -path '*mediatek/mt6739*' | grep -q ."
	awk '{print $1}' "$R/etc/solis/wifi-firmware.pins" > "$out/verify.pins" 2>/dev/null
	t "none of the pinned vendor blobs is in the tree (rootfs.sha256)" sh -c "! grep -q -F -f '$out/verify.pins' '$out/rootfs.sha256'"
fi
t "no globally administered MAC address in etc/, usr/lib/solis/, usr/local/, var/lib/solis/" "$ns" run sh -c "cd '$R' &&
	! grep -r -h -o -i -E '([0-9a-f]{2}[:-]){5}[0-9a-f]{2}' etc usr/lib/solis usr/local var/lib/solis 2>/dev/null |
	  awk '{ v = tolower(substr(\$0,1,2)); n = index(\"0123456789abcdef\", substr(v,2,1)) - 1;
	         if (\$0 !~ /^(00[:-]){5}00\$/ && tolower(\$0) !~ /^(ff[:-]){5}ff\$/ && n % 4 < 2) print }' | grep -q ."
nk=$(grep -c . "$out/authorized_keys" 2>/dev/null || true)
nk=${nk:-0}
c "authorized_keys in the image is the builder's copy" "cmp -s root/.ssh/authorized_keys '$out/authorized_keys'"
if grep -q -- '-cert-v01@openssh.com' "$out/authorized_keys"; then
	bad "authorized_keys holds an OpenSSH certificate: the image's sshd trusts no CA, that entry can never log in"
else
	ok "authorized_keys holds no certificate"
fi
if grep -v -E '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]+( .*)?$' "$out/authorized_keys" | grep -q .; then
	bad "authorized_keys holds a line that is not an ordinary public key"
else
	ok "every authorized_keys line is an ordinary public key ($(cut -d' ' -f1 "$out/authorized_keys" | sort | uniq -c | tr -s ' \n' ' '))"
fi
if [ "$nk" != 0 ]; then
	t "ssh-keygen in the image accepts every authorized_keys line" inroot sh -c \
		'[ "$(ssh-keygen -l -f /root/.ssh/authorized_keys | wc -l)" = "$(grep -c . /root/.ssh/authorized_keys)" ]'
else
	ok "no personal SSH keys embedded by default (USB password login as solis + /dev/ttyACM0)"
fi
echo "        SSH public keys installed for solis/root: $nk (not printed)"
if [ -n "$rel" ]; then z=$rel/$ZST; else z=$out/debian.img.gz; fi
echo "        packages: $(wc -l < "$out/packages.manifest"), tree: $(wc -l < "$out/rootfs.files") entries, $(du -sh "$z" | cut -f1) compressed"

rm -f "$out/verify.last" "$out/verify.pins"
[ "$fail" = 0 ] && echo "ALL CHECKS PASSED" || echo "SOME CHECKS FAILED"
exit $fail
