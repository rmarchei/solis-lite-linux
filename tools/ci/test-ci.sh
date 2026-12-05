#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Offline self-tests of the CI tooling.  Exit 0 = every check passed.
#   run.sh      refuses a work directory it cannot create, or that is not
#               empty, and deletes nothing then; removes only its own tmp/
#   Makefile    only YES=1 passes --yes to release.sh
#   workflows   publish-apt needs a successful publish-release when one is
#               asked for; release.sh, make gate and the workflow default
#               build from the one SOLIS_RELEASE_SOURCE of pins.env
#   privacy     privacy-scan.py names the check and <file>:<line>, never the
#               value it found
#   verify.sh   a release that fails authentication (signature, exact
#               SHA256SUMS coverage, checksums, keyring, metadata) is refused
#               before anything of it is decompressed, unpacked or run;
#               metadata and paths never become code
#   release.sh  --verify on a checkout without out/, with --no-pages, with the
#               apt repository on this, a newer or an older revision; the
#               dispatch (exact revision, or --no-pages)
#   device      device-smoke.sh --self-test
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
K7=$REPO/kernel7
KR=$K7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp
export PYTHONDONTWRITEBYTECODE=1
T=$(mktemp -d "${TMPDIR:-/tmp}/solis-ci-test.XXXXXX")
SRV=""
cleanup() {
	[ -z "$SRV" ] || kill "$SRV" 2> /dev/null || true
	if [ -d "$T/gnupg" ]; then
		GNUPGHOME="$T/gnupg" gpgconf --kill all 2> /dev/null || true
		GNUPGHOME="$T/gnupg" gpgconf --remove-socketdir 2> /dev/null || true
	fi
	rm -rf "$T"
}
trap cleanup EXIT
fails=0
ok() { echo "  ok    $*"; }
bad() {
	echo "  FAIL  $*"
	fails=$((fails + 1))
}
# expect <description> <exit status> <output substring> -- <command...>
expect() {
	d=$1 want=$2 sub=$3
	shift 4
	rc=0
	"$@" > "$T/out" 2>&1 || rc=$?
	if [ "$rc" = "$want" ] && grep -qF -- "$sub" "$T/out"; then
		ok "$d"
	else
		bad "$d: exit $rc (wanted $want), output: $(tail -n 3 "$T/out" | tr '\n' ' ')"
	fi
}

mkdir -p "$T/bin"
cat > "$T/bin/rm" << 'EOF'
#!/bin/sh
for a in "$@"; do printf '%s\n' "$a"; done >> "$RM_LOG"
exit 1
EOF
chmod 755 "$T/bin/rm"

echo "== run.sh work directory"
mkdir "$T/w1"
echo keep > "$T/w1/keep"
expect "a non-empty --work is refused" 1 "is not empty" -- "$HERE/run.sh" --work "$T/w1" packages "$T/nothing"
[ "$(ls -A "$T/w1")" = keep ] && [ "$(cat "$T/w1/keep")" = keep ] && ok "... and left as it was" || bad "a refused --work was changed"
: > "$T/wfile"
expect "a --work that is a file is refused" 1 "is not a readable directory" -- "$HERE/run.sh" --work "$T/wfile" packages "$T/nothing"
mkdir -p "$T/fake/tools/ci"
cp "$HERE/run.sh" "$T/fake/tools/ci/"
: > "$T/fake/out"
RM_LOG=$T/rm1.log
export RM_LOG
expect "out/ci that cannot be made stops run.sh" 1 "cannot create" -- env PATH="$T/bin:$PATH" "$T/fake/tools/ci/run.sh" packages "$T/nothing"
[ ! -e "$RM_LOG" ] && ok "... before any rm" || bad "run.sh ran rm after a failed setup: $(tr '\n' ' ' < "$RM_LOG")"
: > "$T/rofile"
RM_LOG=$T/rm2.log
expect "a --work that cannot be made (a file as its parent) stops run.sh" 1 "cannot create --work" -- env PATH="$T/bin:$PATH" "$HERE/run.sh" --work "$T/rofile/w" packages "$T/nothing"
[ ! -e "$RM_LOG" ] && ok "... before any rm" || bad "run.sh ran rm after a failed setup: $(tr '\n' ' ' < "$RM_LOG")"
RM_LOG=$T/rm3.log
expect "a new --work runs the tier" 1 "packages: 0 passed, 1 failed" -- env PATH="$T/bin:$PATH" "$HERE/run.sh" --work "$T/w2" packages "$T/nothing"
if grep -qx "$T/w2/tmp" "$RM_LOG" && ! grep -v -e '^-' -e "^$T/" "$RM_LOG" | grep -q .; then
	ok "... and its cleanup removes only paths below the test directory, its own tmp/ among them"
else
	bad "cleanup rm arguments: $(tr '\n' ' ' < "$RM_LOG")"
fi
mkdir -p "$T/cwd1/-workspace" "$T/cwd2/-workspace"
echo keep > "$T/cwd1/-workspace/keep"
expect "a non-empty relative --work starting with '-' is refused" 1 "is not empty" -- \
	sh -c 'cd "$1" && exec "$2" --work -workspace packages "$3"' sh "$T/cwd1" "$HERE/run.sh" "$T/nothing"
[ "$(ls -A "$T/cwd1/-workspace")" = keep ] && ok "... and left as it was" || bad "a refused --work -workspace was changed"
RM_LOG=$T/rm4.log
expect "an empty relative --work starting with '-' runs the tier" 1 "packages: 0 passed, 1 failed" -- \
	sh -c 'cd "$1" && exec env PATH="$2:$PATH" "$3" --work -workspace packages "$4"' sh "$T/cwd2" "$T/bin" "$HERE/run.sh" "$T/nothing"
[ -f "$T/cwd2/-workspace/logs/deb-packages.log" ] && grep -qx "$T/cwd2/-workspace/tmp" "$RM_LOG" &&
	ok "... in that directory, resolved to an absolute path" || bad "-workspace: $(ls -A "$T/cwd2/-workspace") rm: $(tr '\n' ' ' < "$RM_LOG" 2> /dev/null)"

echo "== Makefile release"
for y in "" 0 false no yes 11 "1 1"; do
	if make -s -n -C "$REPO" release YES="$y" | grep -q -- --yes; then bad "YES='$y' dispatches"; fi
done
make -s -n -C "$REPO" release YES=1 | grep -q -- '--yes' && ok "only YES=1 passes --yes (not '', 0, false, no, yes, 11, '1 1')" ||
	bad "YES=1 does not pass --yes"
for y in "" 0 false no yes 11 "1 1"; do
	if make -s -n -C "$REPO" release FULL="$y" | grep -q -- --full; then bad "FULL='$y' enables --full"; fi
done
make -s -n -C "$REPO" release FULL=1 | grep -q -- '--full' && ok "only FULL=1 passes --full (not '', 0, false, no, yes, 11, '1 1')" ||
	bad "FULL=1 does not pass --full"
make -s -n -C "$REPO" release REV=32 | grep -q -- '--rev 32' && ok "REV=32 passes --rev 32" || bad "REV is not passed"

echo "== workflows and the release source"
WF=$REPO/.github/workflows/build-deb-kernel.yml
cond=$(awk '/^  publish-apt:/ { f = 1 } f && /^    if:/ { print; exit }' "$WF")
case "$cond" in
*"inputs.publish_release != true || needs.publish-release.result == 'success'"*) ok "publish-apt needs publish-release to succeed when publish_release is asked for" ;;
*) bad "publish-apt condition: $cond" ;;
esac
case "$cond" in *skipped*) bad "publish-apt still accepts a skipped publish-release" ;; esac
src=$(sed -n 's/^SOLIS_RELEASE_SOURCE=//p' "$K7/deb-kernel/pins.env")
wsrc=$(awk '/^      source:/ { f = 1 } f && /default:/ { print $2; exit }' "$WF")
[ -n "$src" ] && [ "$wsrc" = "$src" ] && ok "the workflow's default source is SOLIS_RELEASE_SOURCE ($src)" || bad "workflow source default '$wsrc', pins.env '$src'"
grep -q 'SOLIS_RELEASE_SOURCE' "$HERE/release.sh" && grep -q -- '-f "source=$SOURCE"' "$HERE/release.sh" &&
	grep -q 'SOLIS_RELEASE_SOURCE' "$HERE/run.sh" && grep -q -- '--source "$src" --out "$WORK/release-deb"' "$HERE/run.sh" &&
	ok "release.sh dispatches and make gate builds SOLIS_RELEASE_SOURCE" || bad "release.sh and make gate do not share SOLIS_RELEASE_SOURCE"

echo "== privacy-scan.py output"
P=$T/pscan
mkdir -p "$P/tools/ci"
cp "$HERE/privacy-scan.py" "$P/tools/ci/"
printf 'mac nothing.txt 00:de:ad:be:ef:01\n' > "$P/tools/ci/privacy-allow.txt"
(
	cd "$P"
	git init -q .
	printf 'x\nmac 00:1A:2B:3C:4D:5E\n' > mac.txt
	printf 'x\nx\nbuilt in /home/alice/src\n' > home.txt
	printf 'mail bob@corp.example.org\n' > mail.txt
	printf 'imei 356938035643809\n' > imei.txt
	printf '{"meid": "AABBCCDDEEFF0011"}\n' > hwparam.json
	printf 'id aabbccddeeff0011\n' > unit.txt
	git add -A
)
rc=0
(cd "$P" && python3 -I tools/ci/privacy-scan.py) > "$T/p.out" 2>&1 || rc=$?
if [ "$rc" = 1 ] && grep -q '^FAIL mac      mac.txt:2: ' "$T/p.out" && grep -q '^FAIL home     home.txt:3: ' "$T/p.out" &&
	grep -q '^FAIL email    mail.txt:1: ' "$T/p.out" && grep -q '^FAIL imei     imei.txt:1: ' "$T/p.out" &&
	grep -q '^FAIL unit-id  unit.txt:1: ' "$T/p.out"; then
	ok "every finding is reported as <check> <file>:<line>"
else
	bad "privacy-scan.py output: $(tr '\n' ' ' < "$T/p.out")"
fi
if grep -q '^note: privacy-allow.txt:1: the mac entry for nothing.txt (with a value) matched nothing' "$T/p.out"; then
	ok "an unused allowlist entry is named by its line, not by its value"
else
	bad "unused allowlist entry note: $(grep '^note' "$T/p.out")"
fi
if grep -qi -e '1a:2b' -e '1a-2b' -e alice -e corp.example -e 356938 -e aabbccddeeff -e 'de:ad:be:ef' "$T/p.out"; then
	bad "privacy-scan.py printed a value it found"
else
	ok "no MAC address, user name, e-mail domain, IMEI, unit identifier or allowlisted value in the output"
fi

echo "== verify.sh --release refuses before unpacking"
mkdir -p "$T/vbin" "$T/vtmp"
for tool in zstd debugfs unshare e2fsck dumpe2fs; do
	printf '#!/bin/sh\nprintf "%%s\\n" "$0" "$@" >> "%s/exec.log"\nexit 1\n' "$T" > "$T/vbin/$tool"
	chmod 755 "$T/vbin/$tool"
done
B=solis-boot-7.3.6-solis-wifi7-r31.img
Z=solis-debian-13-armhf-r31.img.zst
A=solis-debs-r31.tar
mkrel() { # mkrel <dir>: boot image, rootfs, .deb archive and keyring of r31, listed in SHA256SUMS
	mkdir -p "$1"
	head -c 4096 /dev/urandom > "$1/$B"
	head -c 4096 /dev/urandom | zstd -q -c > "$1/$Z"
	head -c 1024 /dev/urandom > "$1/$A"
	cp "$KR" "$1/solis-archive-keyring.pgp"
	(cd "$1" && sha256sum "$B" "$Z" "$A" solis-archive-keyring.pgp > SHA256SUMS)
}
vr() { # vr <dir> [--allow-unsigned]: verify.sh --release with no real zstd, debugfs or namespaces
	rm -f "$T/exec.log"
	PATH="$T/vbin:$PATH" TMPDIR="$T/vtmp" "$K7/debian/verify.sh" --release "$@"
}
refused() { # refused <description> <output substring> -- <vr args...>
	d=$1 sub=$2
	shift 3
	expect "$d" 1 "$sub" -- vr "$@"
	if [ -e "$T/exec.log" ] || [ -e "$T/canary" ]; then
		bad "... but something of it was decompressed, unpacked or run: $(tr '\n' ' ' < "$T/exec.log" 2> /dev/null)"
	fi
	grep -q 'not unpacked' "$T/out" || bad "... without saying it was not unpacked"
}
mkrel "$T/r-plain"
refused "no SHA256SUMS.asc without --allow-unsigned" "no SHA256SUMS.asc" -- "$T/r-plain"
install -d -m 700 "$T/gnupg"
GNUPGHOME=$T/gnupg gpg --batch --quiet --pinentry-mode loopback --passphrase '' \
	--quick-gen-key 'Solis CI test key <test@example.invalid>' ed25519 sign 1d 2> /dev/null
FPR=$(GNUPGHOME=$T/gnupg gpg --batch --with-colons --list-secret-keys 2> /dev/null | awk -F: '$1 == "fpr" { print $10; exit }')
GNUPGHOME=$T/gnupg gpg --batch --export --export-options export-minimal "$FPR" > "$T/test-key.pgp"
mkrel "$T/r-other"
GNUPGHOME=$T/gnupg gpg --batch --quiet --pinentry-mode loopback --passphrase '' --local-user "$FPR" \
	--armor --detach-sign --output "$T/r-other/SHA256SUMS.asc" "$T/r-other/SHA256SUMS"
refused "a SHA256SUMS.asc of another key, even with --allow-unsigned" "not the archive key's signature" -- "$T/r-other" --allow-unsigned
mkrel "$T/r-nozst"
sed -i "/ $Z\$/d" "$T/r-nozst/SHA256SUMS"
refused "SHA256SUMS without the rootfs image" "does not list exactly one" -- "$T/r-nozst" --allow-unsigned
mkrel "$T/r-nodebs"
sed -i "/ $A\$/d" "$T/r-nodebs/SHA256SUMS"
refused "SHA256SUMS without the .deb archive" "one solis-debs-r<rev>.tar" -- "$T/r-nodebs" --allow-unsigned
mkrel "$T/r-olddebs"
head -c 1024 /dev/urandom > "$T/r-olddebs/solis-debs-r30.tar"
refused "an unlisted solis-debs-r30.tar next to the release" "solis-debs-r30.tar, which SHA256SUMS does not list" -- "$T/r-olddebs" --allow-unsigned
mkrel "$T/r-extra"
echo 'echo hi' > "$T/r-extra/run.sh"
(cd "$T/r-extra" && sha256sum run.sh >> SHA256SUMS)
refused "SHA256SUMS listing a file that is no release asset" "not a release asset" -- "$T/r-extra" --allow-unsigned
mkrel "$T/r-two"
cp "$T/r-two/$B" "$T/r-two/solis-boot-other.img"
(cd "$T/r-two" && sha256sum solis-boot-other.img >> SHA256SUMS)
refused "SHA256SUMS listing two boot images" "two boot images" -- "$T/r-two" --allow-unsigned
mkrel "$T/r-bootrev"
mv "$T/r-bootrev/$B" "$T/r-bootrev/solis-boot-7.3.6-solis-wifi7-r30.img"
(cd "$T/r-bootrev" && sha256sum solis-boot-7.3.6-solis-wifi7-r30.img "$Z" "$A" solis-archive-keyring.pgp > SHA256SUMS)
refused "a boot image whose filename names another revision" "solis-boot-7.3.6-solis-wifi7-r30.img is not r31's" -- "$T/r-bootrev" --allow-unsigned
mkrel "$T/r-tamper"
printf 'x' >> "$T/r-tamper/$Z"
refused "a rootfs image that does not match SHA256SUMS" "SHA256SUMS does not verify" -- "$T/r-tamper" --allow-unsigned
mkrel "$T/r-key"
cp "$T/test-key.pgp" "$T/r-key/solis-archive-keyring.pgp"
(cd "$T/r-key" && sha256sum "$B" "$Z" "$A" solis-archive-keyring.pgp > SHA256SUMS)
refused "a keyring that is not the repository's" "not the repository's keyring" -- "$T/r-key" --allow-unsigned
mkrel "$T/r-quote"
cp "$T/r-quote/$B" "$T/r-quote/solis-boot-x'y.img"
(cd "$T/r-quote" && sha256sum "solis-boot-x'y.img" "$Z" "$A" solis-archive-keyring.pgp > SHA256SUMS)
refused "a SHA256SUMS name with a quote" "is not '<sha256>  <plain name>'" -- "$T/r-quote" --allow-unsigned
mkrel "$T/r-meta1"
printf "ROOTFS_ZST=x';touch %s/canary;'.img.zst\n" "$T" > "$T/r-meta1/RELEASE_META"
refused "RELEASE_META naming another rootfs image (with shell code)" "RELEASE_META ROOTFS_ZST=" -- "$T/r-meta1" --allow-unsigned
mkrel "$T/r-meta2"
printf "KREL=7.3.6';touch %s/canary;'\n" "$T" > "$T/r-meta2/RELEASE_META"
refused "RELEASE_META with shell code in KREL" "RELEASE_META KREL=" -- "$T/r-meta2" --allow-unsigned
mkrel "$T/r-meta3"
printf 'ROOTFS_RAW_SHA256=$(touch %s/canary)\n' "$T" > "$T/r-meta3/RELEASE_META"
refused "RELEASE_META with shell code in ROOTFS_RAW_SHA256" "RELEASE_META ROOTFS_RAW_SHA256=" -- "$T/r-meta3" --allow-unsigned
D="$T/rel it's here"
mkrel "$D"
printf 'REV=31\nBOOT_IMG=%s\nROOTFS_ZST=%s\nROOTFS_RAW_SHA256=%064d\nKREL=7.3.6-solis-wifi7\n' "$B" "$Z" 0 > "$D/RELEASE_META"
rc=0
vr "$D" --allow-unsigned > "$T/out" 2>&1 || rc=$?
if grep -q "ok    SHA256SUMS lists exactly $B, $Z, $A, solis-archive-keyring.pgp" "$T/out" &&
	[ "$(sed -n 2,5p "$T/exec.log" 2> /dev/null | tr '\n' '|')" = "-q|-dc|--|$D/$Z|" ] && [ ! -e "$T/canary" ]; then
	ok "an authentic unsigned build in a directory with a space and a quote passes the preflight; zstd gets its path as one argument"
else
	bad "authentic release: exit $rc, $(grep -E 'FAIL|ok ' "$T/out" | head -n 3 | tr '\n' ' ') zstd args: $(tr '\n' '|' < "$T/exec.log" 2> /dev/null)"
fi
expect "verify.sh --allow-unsigned without --release is a usage error" 2 "--allow-unsigned" -- "$K7/debian/verify.sh" --allow-unsigned
expect "verify.sh --no-unpack without --release is a usage error" 2 "--no-unpack" -- "$K7/debian/verify.sh" --no-unpack
expect "verify.sh --release --no-unpack stops after LK check on bad boot image without unpacking" 1 "SOME CHECKS FAILED (--no-unpack)" -- vr "$D" --allow-unsigned --no-unpack
[ ! -e "$T/exec.log" ] && ok "... without calling zstd, debugfs or unshare" || bad "verify.sh --no-unpack ran: $(tr '\n' ' ' < "$T/exec.log")"
mkdir -p "$T/vbin-ok"
printf '#!/bin/sh\n[ "$2" = check ] && [ "$3" = "$EXPECT_BOOT" ]\n' > "$T/vbin-ok/python3"
chmod 755 "$T/vbin-ok/python3"
rm -f "$T/exec.log"
expect "verify.sh --release --no-unpack passes when signature/checksums/LK check pass" 0 "ALL CHECKS PASSED (--no-unpack)" -- \
	env EXPECT_BOOT="$D/$B" PATH="$T/vbin-ok:$T/vbin:$PATH" TMPDIR="$T/vtmp" "$K7/debian/verify.sh" --release "$D" --allow-unsigned --no-unpack
[ ! -e "$T/exec.log" ] && ok "... and still does not unpack" || bad "verify.sh --no-unpack ran: $(tr '\n' ' ' < "$T/exec.log")"

echo "== release.sh"
RS=$T/rs
mkdir -p "$RS/repo/tools/ci" "$RS/repo/kernel7/debian" "$RS/repo/kernel7/deb-kernel/solis-archive-keyring/usr/share/keyrings" \
	"$RS/repo/kernel7/deb-kernel/solis-archive-keyring/etc/apt/sources.list.d" "$RS/bin" "$RS/site"
cp "$HERE/release.sh" "$RS/repo/tools/ci/"
cp "$K7/deb-kernel/make-apt-repo.py" "$RS/repo/kernel7/deb-kernel/"
sed 's/^SOLIS_REV=.*/SOLIS_REV=31/' "$K7/deb-kernel/pins.env" > "$RS/repo/kernel7/deb-kernel/pins.env"
cp "$T/test-key.pgp" "$RS/repo/kernel7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s/verify.log"\n' "$RS" > "$RS/repo/kernel7/debian/verify.sh"
cat > "$RS/bin/gh" << EOF
#!/bin/sh
case "\$1 \$2" in
"auth status") exit 0 ;;
"release download") mkdir -p "\$5"; : > "\$5/solis-debian-13-armhf-r\${GH_ASSET_REV:-\${3#r}}.img.zst"; exit 0 ;;
"release view") exit 1 ;;
"workflow run") printf '%s\n' "\$*" >> "$RS/dispatch.log"; exit 0 ;;
"run list") echo 42 ;;
"run view") echo https://example.invalid/run/42 ;;
"run watch") exit 0 ;;
*) exit 1 ;;
esac
EOF
chmod 755 "$RS/bin/gh" "$RS/repo/kernel7/debian/verify.sh"
for n in 30 31 32; do
	mkdir -p "$RS/stage$n/DEBIAN"
	printf 'Package: solis-system\nVersion: 1.0-solis%s\nArchitecture: armhf\nMaintainer: Solis test <test@example.invalid>\nDescription: test\n' "$n" > "$RS/stage$n/DEBIAN/control"
	python3 "$K7/deb-kernel/mkdeb.py" "$RS/stage$n" "$RS/debs$n/solis-system_1.0-solis${n}_armhf.deb" > /dev/null
	GNUPGHOME=$T/gnupg python3 "$K7/deb-kernel/make-apt-repo.py" build --repo "$RS/r$n" --gpg-key "$FPR" --require-sign \
		"$RS/debs$n/solis-system_1.0-solis${n}_armhf.deb" > /dev/null
done
python3 -I -u -m http.server --bind 127.0.0.1 --directory "$RS/site" 0 > "$RS/http.log" 2>&1 &
SRV=$!
PORT=""
i=0
while [ -z "$PORT" ] && [ $i -lt 100 ]; do
	sleep 0.1
	PORT=$(sed -n 's/^Serving HTTP on 127\.0\.0\.1 port \([0-9][0-9]*\) .*/\1/p' "$RS/http.log")
	i=$((i + 1))
done
[ -n "$PORT" ] || bad "the loopback HTTP server did not start"
printf 'Types: deb\nURIs: http://127.0.0.1:%s/\nSuites: trixie\n' "$PORT" > "$RS/repo/kernel7/deb-kernel/solis-archive-keyring/etc/apt/sources.list.d/solis.sources"
site() { # site <rev>: the apt repository served is that of solis-system 1.0-solis<rev>
	find "$RS/site" -mindepth 1 -delete
	cp -R "$RS/r$1/." "$RS/site/"
}
rel() { env PATH="$RS/bin:$PATH" "$RS/repo/tools/ci/release.sh" "$@"; }
site 31
expect "--verify on a checkout without out/ (repository on this revision)" 0 "ok: release r31 and the apt repository (solis-system 1.0-solis31) verify" -- rel --verify r31
if [ -d "$RS/repo/out/ci" ] && grep -q -- "--release $RS/repo/out/ci/release-r31.*--no-unpack" "$RS/verify.log" 2> /dev/null &&
	! grep -q -- '--allow-unsigned' "$RS/verify.log"; then
	ok "... ran verify.sh --release --no-unpack on the downloaded assets, without --allow-unsigned"
else
	bad "verify.sh calls: $(cat "$RS/verify.log" 2> /dev/null)"
fi
: > "$RS/verify.log"
expect "--verify --full runs full verify.sh --release without --no-unpack" 0 "release r31 (r31) verifies" -- rel --verify r31 --no-pages --full
if grep -q -- "--release $RS/repo/out/ci/release-r31" "$RS/verify.log" 2> /dev/null &&
	! grep -q -- '--no-unpack' "$RS/verify.log" && ! grep -q -- '--allow-unsigned' "$RS/verify.log"; then
	ok "... --full omitted --no-unpack"
else
	bad "verify.sh --full calls: $(cat "$RS/verify.log" 2> /dev/null)"
fi
site 32
expect "--verify of an older release: the repository has moved on (a warning)" 0 "warning: the apt repository has moved on to r32" -- rel --verify r31
site 30
expect "--verify of a release the repository does not serve yet" 1 "does not serve r31 (it serves r30)" -- rel --verify r31
export GH_ASSET_REV=30
site 31
expect "--verify r31 of assets that hold r30" 1 "release r31 holds r30, not r31" -- rel --verify r31
expect "--verify r31 --no-pages of assets that hold r30" 1 "release r31 holds r30, not r31" -- rel --verify r31 --no-pages
expect "--verify of a tag that is not r<N> checks no revision against it" 0 "release v31-test (r30) verifies" -- rel --verify v31-test --no-pages
unset GH_ASSET_REV
(
	cd "$RS/repo"
	printf 'out/\n' > .gitignore
	git init -q -b main .
	git add -A
	git -c user.name=t -c user.email=t@example.invalid commit -q -m tree
	git init -q --bare "$RS/origin.git"
	git remote add origin "$RS/origin.git"
	git push -q origin main 2> /dev/null
)
expect "a dispatch without --yes is a dry run" 0 "dry run: pass --yes to dispatch it" -- rel
[ ! -e "$RS/dispatch.log" ] && ok "... and dispatches nothing" || bad "a dry run dispatched: $(cat "$RS/dispatch.log")"
expect "a dispatch with mismatched canonical tag is refused" 2 "does not match --rev" -- rel --rev 31 --tag r32 --yes
expect "a dispatch with leading-zero canonical tag is refused" 2 "does not match --rev" -- rel --rev 31 --tag r031 --yes
expect "--verify rejects a leading-zero canonical tag" 1 "invalid canonical release tag" -- rel --verify r031 --no-pages
expect "--verify checks 4+-digit canonical tags against assets" 1 "release r10000 holds r30, not r10000" -- env GH_ASSET_REV=30 PATH="$RS/bin:$PATH" "$RS/repo/tools/ci/release.sh" --verify r10000 --no-pages
[ ! -e "$RS/dispatch.log" ] && ok "... and none of those dispatched" || bad "refused dispatch ran gh: $(cat "$RS/dispatch.log")"
site 31
expect "a dispatch verifies the release and the repository serving exactly its revision" 0 "ok: release r31 and the apt repository" -- rel --yes
grep -q "source=$src" "$RS/dispatch.log" && grep -q 'publish_pages=true' "$RS/dispatch.log" &&
	ok "... dispatched source=$src with publish_pages=true" || bad "dispatch: $(cat "$RS/dispatch.log")"
site 32
expect "after a dispatch, a repository on another revision fails" 1 "does not serve r31 (it serves r32)" -- rel --yes
site 31
export GH_ASSET_REV=30
expect "after a dispatch of --rev 31, a release holding r30 fails" 1 "release r31 holds r30, not r31" -- rel --yes
expect "... also with --tag, which does not name the revision" 1 "release custom-31 holds r30, not r31" -- rel --tag custom-31 --yes
unset GH_ASSET_REV
kill "$SRV" 2> /dev/null || true
wait "$SRV" 2> /dev/null || true
SRV=""
expect "--verify --no-pages leaves the repository out" 0 "the apt repository was not checked (--no-pages)" -- rel --verify r31 --no-pages
: > "$RS/dispatch.log"
: > "$RS/verify.log"
expect "a --no-pages dispatch verifies the release and leaves the repository out" 0 "not checked (--no-pages)" -- rel --no-pages --yes
grep -q 'publish_pages=false' "$RS/dispatch.log" && ok "... dispatched with publish_pages=false" || bad "dispatch: $(cat "$RS/dispatch.log")"
grep -q -- '--no-unpack' "$RS/verify.log" && ok "... default dispatch used --no-unpack" || bad "dispatch verify: $(cat "$RS/verify.log")"
: > "$RS/verify.log"
expect "a --full dispatch omits --no-unpack" 0 "not checked (--no-pages)" -- rel --no-pages --full --yes
! grep -q -- '--no-unpack' "$RS/verify.log" && ok "... --full dispatch ran full verify.sh --release" || bad "full dispatch verify: $(cat "$RS/verify.log")"

echo "== device-smoke.sh"
mkdir -p "$T/ssh1" "$T/ssh2"
printf '#!/bin/sh\necho "debug1: Connecting to secret-box.lan [192.168.77.5] port 22" >&2\necho "ssh: connect to host secret-box.lan port 22: Connection refused" >&2\nexit 255\n' > "$T/ssh1/ssh"
printf '#!/bin/sh\nfor a; do last=$a; done\n[ "$last" = true ] && exit 0\ncase "$*" in *" -O exit "*) exit 0 ;; esac\necho "Connection closed by 192.168.77.5 port 22 (secret-box.lan)" >&2\nexit 255\n' > "$T/ssh2/ssh"
chmod 755 "$T/ssh1/ssh" "$T/ssh2/ssh"
expect "an unreachable device: the reason, not the host" 1 "cannot reach the device over SSH: Connection refused" -- \
	env PATH="$T/ssh1:$PATH" "$HERE/device-smoke.sh" --host secret-box.lan --report "$T/smoke1.txt"
grep -q -e secret-box -e '192\.168' "$T/out" && bad "... but the host or its address was printed" || ok "... no host name or address printed"
expect "a failed probe: the reason, not the host" 1 "the probe failed: Connection closed" -- \
	env PATH="$T/ssh2:$PATH" "$HERE/device-smoke.sh" --host secret-box.lan --report "$T/smoke2.txt"
if grep -q -e secret-box -e '192\.168' "$T/out" "$T/smoke2.txt"; then
	bad "... but the host or its address reached the output or the report"
else
	ok "... no host name or address in the output or the report ($(sed -n 1p "$T/smoke2.txt" | cut -d' ' -f4-5))"
fi
expect "a hostname beginning with 172.16.42. is masked in the report header" 1 "the probe failed: Connection closed" -- \
	env PATH="$T/ssh2:$PATH" "$HERE/device-smoke.sh" --host 172.16.42.box.lan --report "$T/smoke3.txt"
if grep -q 'box\.lan' "$T/out" "$T/smoke3.txt" || ! grep -q 'solis@<host>' "$T/smoke3.txt"; then
	bad "... hostname 172.16.42.box.lan leaked into report header: $(sed -n 1p "$T/smoke3.txt")"
else
	ok "... 172.16.42.box.lan was masked to <host>"
fi
if "$HERE/device-smoke.sh" --self-test > "$T/out" 2>&1; then
	ok "device-smoke.sh --self-test ($(grep -c '^ok' "$T/out") cases)"
else
	bad "device-smoke.sh --self-test: $(grep '^FAIL' "$T/out" | head -n 3 | tr '\n' ' ')"
fi
mkdir -p "$T/ssh3" "$T/ssh4" "$T/ssh5"
printf '#!/bin/sh\nexit 0\n' > "$T/ssh3/sleep"
printf '#!/bin/sh\necho unexpected-timeout-call >&2\nexit 99\n' > "$T/ssh4/timeout"
cat > "$T/ssh3/ssh" <<'EOF'
#!/bin/sh
for a; do last=$a; done
case "$*" in *" -O exit "*) exit 0 ;; esac
[ "$last" = true ] && exit 0
case "$last" in
*"systemctl is-system-running"*)
	n=$(cat "$STATE_FILE" 2>/dev/null || echo 0)
	n=$((n + 1))
	echo "$n" > "$STATE_FILE"
	case "$n" in
	1) echo unknown ;;
	2) echo "" ;;
	3) echo initializing ;;
	4) echo starting ;;
	*) echo "${FINAL_STATE:-running}" ;;
	esac
	exit 0
	;;
*)
	echo "probe" >> "$STATE_FILE.calls"
	printf 'probe_end=ok\n'
	exit 0
	;;
esac
EOF
cat > "$T/ssh4/ssh" <<'EOF'
#!/bin/sh
for a; do last=$a; done
case "$*" in *" -O exit "*) exit 0 ;; esac
[ "$last" = true ] && exit 0
case "$last" in
*"systemctl is-system-running"*)
	n=$(cat "$STATE_FILE" 2>/dev/null || echo 0)
	n=$((n + 1))
	echo "$n" > "$STATE_FILE"
	"$REAL_SLEEP" 8 &
	echo "$!" > "$STATE_FILE.bgpid"
	wait
	;;
*)
	echo "probe" >> "$STATE_FILE.calls"
	printf 'probe_end=ok\n'
	exit 0
	;;
esac
EOF
cat > "$T/ssh5/ssh" <<'EOF'
#!/bin/sh
for a; do last=$a; done
case "$*" in *" -O exit "*) exit 0 ;; esac
if [ "$last" = true ]; then
	echo attempt >> "$STATE_FILE.attempts"
	printf 'pass:' > /dev/tty
	IFS= read -r ans < /dev/tty || exit 130
	printf '%s\n' "$ans" > "$STATE_FILE"
	exit 0
fi
case "$last" in
*"systemctl is-system-running"*)
	echo running
	exit 0
	;;
*)
	echo "probe" >> "$STATE_FILE.calls"
	printf 'probe_end=ok\n'
	exit 0
	;;
esac
EOF
chmod 755 "$T/ssh3/ssh" "$T/ssh3/sleep" "$T/ssh4/ssh" "$T/ssh4/timeout" "$T/ssh5/ssh"
rm -f "$T/s3" "$T/s3.calls"
STATE_FILE="$T/s3" FINAL_STATE=running PATH="$T/ssh3:$PATH" "$HERE/device-smoke.sh" --wait 10 --report "$T/smoke4.txt" > /dev/null 2>&1 || true
if [ "$(cat "$T/s3" 2>/dev/null || true)" = 5 ] && [ "$(grep -c '^probe$' "$T/s3.calls" 2>/dev/null || true)" = 1 ]; then
	ok "device-smoke.sh --wait retries unknown/empty/initializing/starting before probing"
else
	bad "device-smoke.sh --wait poll count=$(cat "$T/s3" 2>/dev/null || true) probes=$(grep -c '^probe$' "$T/s3.calls" 2>/dev/null || true)"
fi
rm -f "$T/s4" "$T/s4.calls"
echo 4 > "$T/s4"
STATE_FILE="$T/s4" FINAL_STATE=degraded PATH="$T/ssh3:$PATH" "$HERE/device-smoke.sh" --wait 10 --report "$T/smoke5.txt" > /dev/null 2>&1 || true
if [ "$(cat "$T/s4" 2>/dev/null || true)" = 5 ] && [ "$(grep -c '^probe$' "$T/s4.calls" 2>/dev/null || true)" = 1 ]; then
	ok "device-smoke.sh --wait stops polling immediately on degraded state"
else
	bad "device-smoke.sh --wait degraded poll count=$(cat "$T/s4" 2>/dev/null || true) probes=$(grep -c '^probe$' "$T/s4.calls" 2>/dev/null || true)"
fi
REAL_SLEEP=$(command -v sleep)
rm -f "$T/s5" "$T/s5.calls" "$T/s5.bgpid"
t0=$(date +%s)
STATE_FILE="$T/s5" REAL_SLEEP="$REAL_SLEEP" PATH="$T/ssh4:$PATH" "$HERE/device-smoke.sh" --wait 2 --report "$T/smoke6.txt" > /dev/null 2>&1 || true
dt=$(($(date +%s) - t0))
bgpid=$(cat "$T/s5.bgpid" 2>/dev/null || true)
[ -n "$bgpid" ] && kill "$bgpid" 2> /dev/null || true
if [ "$dt" -lt 6 ] && [ "$(cat "$T/s5" 2>/dev/null || true)" = 1 ] && [ "$(grep -c '^probe$' "$T/s5.calls" 2>/dev/null || true)" = 1 ]; then
	ok "device-smoke.sh --wait bounds a hung systemctl poll with surviving child stdout (${dt}s)"
else
	bad "device-smoke.sh --wait hung poll dt=${dt}s count=$(cat "$T/s5" 2>/dev/null || true) probes=$(grep -c '^probe$' "$T/s5.calls" 2>/dev/null || true)"
fi
rm -f "$T/s6" "$T/s6.calls" "$T/s6.attempts"
python3 -I - "$T/ssh5" "$T/s6" "$HERE/device-smoke.sh" "$T/smoke7.txt" <<'PY'
import fcntl, os, pty, select, subprocess, sys, termios, time
master, slave = pty.openpty()
def attach():
    os.setsid()
    fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
env = os.environ.copy()
env["PATH"] = sys.argv[1] + ":" + env.get("PATH", "")
env["STATE_FILE"] = sys.argv[2]
p = subprocess.Popen(
    [sys.argv[3], "--wait", "5", "--report", sys.argv[4]],
    stdin=slave, stdout=slave, stderr=slave,
    preexec_fn=attach, close_fds=True, env=env,
)
os.close(slave)
sent = False
buf = b""
end = time.monotonic() + 8.0
while time.monotonic() < end:
    r, _, _ = select.select([master], [], [], 0.1)
    if r:
        try:
            chunk = os.read(master, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        if not sent and b"pass:" in buf:
            os.write(master, b"ok-tty\n")
            sent = True
    elif p.poll() is not None:
        break
os.close(master)
if p.poll() is None:
    p.kill()
p.wait()
PY
if [ "$(cat "$T/s6" 2>/dev/null || true)" = ok-tty ] && [ "$(grep -c '^probe$' "$T/s6.calls" 2>/dev/null || true)" = 1 ]; then
	ok "device-smoke.sh --wait preserves foreground TTY reads for interactive SSH prompts"
else
	bad "device-smoke.sh --wait TTY auth=$(cat "$T/s6" 2>/dev/null || true) probes=$(grep -c '^probe$' "$T/s6.calls" 2>/dev/null || true)"
fi
rm -f "$T/s7" "$T/s7.calls" "$T/s7.attempts"
pty_rc=$(python3 -I - "$T/ssh5" "$T/s7" "$HERE/device-smoke.sh" "$T/smoke8.txt" <<'PY'
import fcntl, os, pty, select, subprocess, sys, termios, time
master, slave = pty.openpty()
def attach():
    os.setsid()
    fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
env = os.environ.copy()
env["PATH"] = sys.argv[1] + ":" + env.get("PATH", "")
env["STATE_FILE"] = sys.argv[2]
p = subprocess.Popen(
    [sys.argv[3], "--wait", "5", "--report", sys.argv[4]],
    stdin=slave, stdout=slave, stderr=slave,
    preexec_fn=attach, close_fds=True, env=env,
)
os.close(slave)
sent = False
buf = b""
end = time.monotonic() + 8.0
while time.monotonic() < end:
    r, _, _ = select.select([master], [], [], 0.1)
    if r:
        try:
            chunk = os.read(master, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        if not sent and b"pass:" in buf:
            os.write(master, b"\x03")
            sent = True
    elif p.poll() is not None:
        break
os.close(master)
if p.poll() is None:
    p.kill()
rc = p.wait()
print(128 - rc if rc < 0 else rc)
PY
)
if [ "$pty_rc" = 130 ] && [ "$(grep -c '^attempt$' "$T/s7.attempts" 2>/dev/null || true)" = 1 ] && [ ! -s "$T/s7.calls" ]; then
	ok "device-smoke.sh --wait propagates Ctrl-C without retrying interactive SSH"
else
	bad "device-smoke.sh --wait Ctrl-C rc=$pty_rc attempts=$(grep -c '^attempt$' "$T/s7.attempts" 2>/dev/null || true) calls=$(cat "$T/s7.calls" 2>/dev/null || true)"
fi
mkdir -p "$T/ssh6"
REAL_DATE=$(command -v date)
cat > "$T/ssh6/date" <<'EOF'
#!/bin/sh
if [ "${1:-}" = +%s ]; then
	cat "$CLOCK_FILE"
	exit 0
fi
exec "$REAL_DATE" "$@"
EOF
cat > "$T/ssh6/sleep" <<'EOF'
#!/bin/sh
now=$(cat "$CLOCK_FILE")
echo $((now + ${1:-1})) > "$CLOCK_FILE"
EOF
cat > "$T/ssh6/ssh" <<'EOF'
#!/bin/sh
case "$*" in
*"-O exit"*) exit 0 ;;
*"is-system-running"*)
	echo running
	exit 0
	;;
*" true")
	echo "attempt" >> "$STATE_FILE.attempts"
	now=$(cat "$CLOCK_FILE")
	if [ "$now" -lt 1001 ]; then
		echo "ssh: connect to host example port 22: Connection refused" >&2
		exit 255
	fi
	exit 0
	;;
*)
	echo "probe" >> "$STATE_FILE.calls"
	printf 'probe_end=ok\n'
	exit 0
	;;
esac
EOF
chmod 755 "$T/ssh6/date" "$T/ssh6/sleep" "$T/ssh6/ssh"
rm -f "$T/s8.attempts" "$T/s8.calls" "$T/smoke9.txt"
echo 1000 > "$T/clk6"
REAL_DATE="$REAL_DATE" CLOCK_FILE="$T/clk6" STATE_FILE="$T/s8" PATH="$T/ssh6:$PATH" "$HERE/device-smoke.sh" --wait 5 --report "$T/smoke9.txt" > /dev/null 2>&1 || true
if [ -s "$T/smoke9.txt" ] \
	&& [ "$(grep -c '^attempt$' "$T/s8.attempts" 2>/dev/null || true)" = 2 ] \
	&& [ "$(grep -c '^probe$' "$T/s8.calls" 2>/dev/null || true)" = 1 ] \
	&& [ "$(cat "$T/clk6")" -lt 1005 ]; then
	ok "device-smoke.sh --wait 5 retries after an immediate SSH refusal within budget"
else
	bad "device-smoke.sh --wait 5 retry attempts=$(grep -c '^attempt$' "$T/s8.attempts" 2>/dev/null || true) probes=$(grep -c '^probe$' "$T/s8.calls" 2>/dev/null || true) clk=$(cat "$T/clk6" 2>/dev/null || true)"
fi

[ "$fails" = 0 ] && echo "ALL CI TOOLING CHECKS PASSED" || echo "$fails CI TOOLING CHECKS FAILED"
[ "$fails" = 0 ]
