#!/bin/bash
# Prove that pristine 7.3.6 tarball + base-patches + patches/series reproduces the `wifi` tree and builds.
# Everything happens under $W7/tmp/verify; summary in $W7/logs/verify-summary.txt, build log in verify-build.log.
set -u -o pipefail
. "$(dirname "$(readlink -f "$0")")/../env.sh"
TARBALL="$(cd "$W7/.." && pwd)/kernel7/dl/linux-7.3.6.tar.xz"
WANT_SHA=8183d475a76a0faffa92d6cd500af421f589dfd0300a0f1060bb875e11d45723
V="$W7/tmp/verify"
SUM="$W7/logs/verify-summary.txt"
BLOG="$W7/logs/verify-build.log"
MAINREPO="$W7/src/linux-7.3.6"
mkdir -p "$W7/logs" "$V"
: > "$SUM"
say() { echo "$*" | tee -a "$SUM"; }
fail() { say "FAIL: $*"; exit 1; }

say "verify-from-pristine $(date -u +%Y-%m-%dT%H:%M:%SZ)"
say "main repo wifi tip: $(git -C "$MAINREPO" rev-parse wifi)"

# (a) tarball
got=$(sha256sum "$TARBALL" | cut -d' ' -f1)
[ "$got" = "$WANT_SHA" ] || fail "tarball sha256 $got != $WANT_SHA"
say "tarball sha256 ok: $got"
case "$V" in "$W7"/tmp/verify) ;; *) fail "unsafe scratch path $V";; esac
rm -rf "$V/src" "$V/build"
mkdir -p "$V/src"
tar -C "$V/src" --strip-components=1 -xf "$TARBALL" || fail "tar extract"

# (b) git init + commit pristine + git am
cd "$V/src"
export GIT_CONFIG_NOSYSTEM=1
git init -q . && git config user.name verify && git config user.email verify@localhost \
	&& git config commit.gpgsign false && git config core.autocrlf false
# plain add: honours .gitignore, as the pristine tag was imported (the tarball contains the ignored Documentation/.renames.txt)
git add -A && git commit -q -m "pristine linux-7.3.6" || fail "commit pristine"
PRISTINE_TREE=$(git rev-parse 'HEAD^{tree}')
say "pristine tree (tarball): $PRISTINE_TREE"
say "pristine tree (v7.3.6-pristine tag): $(git -C "$MAINREPO" rev-parse 'v7.3.6-pristine^{tree}')"
ls "$W7"/base-patches/[0-9][0-9][0-9][0-9]-*.patch | LC_ALL=C sort > "$V/base.list"
say "base patches: $(wc -l < "$V/base.list") (base-patches/SHA256SUMS sha256 $(sha256sum "$W7/base-patches/SHA256SUMS" | cut -c1-16))"
xargs -a "$V/base.list" git am -q --no-gpg-sign > "$V/am-base.log" 2>&1 || { cat "$V/am-base.log"; fail "git am base patches"; }
BASE_TREE=$(git rev-parse 'HEAD^{tree}')
nser=$(grep -c . "$W7/patches/series")
( cd "$W7/patches" && cat series ) | while read -r f; do echo "$W7/patches/$f"; done > "$V/series.abs"
xargs -a "$V/series.abs" git am -q --no-gpg-sign > "$V/am-wifi.log" 2>&1 || { tail -20 "$V/am-wifi.log"; fail "git am wifi series"; }
FINAL_TREE=$(git rev-parse 'HEAD^{tree}')
say "applied $nser patches from patches/series"
WANT_BASE=$(git -C "$MAINREPO" rev-parse 'solis-base-r7^{tree}')
WANT_WIFI=$(git -C "$MAINREPO" rev-parse 'wifi^{tree}')
say "tree after base patches : $BASE_TREE"
say "solis-base-r7^{tree}       : $WANT_BASE"
say "tree after full series  : $FINAL_TREE"
say "wifi^{tree}             : $WANT_WIFI"
RC=0
[ "$BASE_TREE" = "$WANT_BASE" ] && say "base tree: IDENTICAL" || { say "base tree: DIFFERENT"; RC=1; }
[ "$FINAL_TREE" = "$WANT_WIFI" ] && say "wifi tree: IDENTICAL" || { say "wifi tree: DIFFERENT"; RC=1; }
[ "$RC" -eq 0 ] || { say "trees differ, not building"; exit 1; }

# (d) full from-scratch build
export KSRC="$V/src" KOUT="$V/build"
mkdir -p "$KOUT"
( set -e
  make -C "$KSRC" O="$KOUT" solis_defconfig solis_wifi.config
  make -C "$KSRC" O="$KOUT" olddefconfig
  make -C "$KSRC" O="$KOUT" -j${JOBS:-6} zImage dtbs modules
) 2>&1 | tee "$BLOG" > /dev/null
brc=${PIPESTATUS[0]}
echo "exit status: $brc" >> "$BLOG"

# (e) report
cnt() { grep -cE "$2" "$1" || true; }
WRE=': warning: |[Ww]arning \(|^WARNING|: WARNING'
ERE=': error:|\*\*\* |^make.*Error [0-9]'
say ""
say "from-pristine build exit status: $brc"
say "errors:   verify=$(cnt "$BLOG" "$ERE")  final=$(cnt "$W7/logs/final-build.log" "$ERE")"
say "warnings: verify=$(cnt "$BLOG" "$WRE")  final=$(cnt "$W7/logs/final-build.log" "$WRE")"
if diff -q <(sed 1,5d "$KOUT/.config") <(sed 1,5d "$W7/out/boot/config-7.3.6-solis-wifi") >/dev/null; then
	say ".config: identical to out/boot/config-7.3.6-solis-wifi"; else say ".config: DIFFERS from out/boot"; fi
[ "$brc" -eq 0 ] || { say "BUILD FAILED"; exit 1; }

same=0; differ=0
cmp_one() {   # label built-file reference-file
	if [ ! -f "$3" ]; then say "  MISSING ref  $1"; differ=$((differ+1)); return; fi
	a=$(sha256sum "$2" | cut -d' ' -f1); b=$(sha256sum "$3" | cut -d' ' -f1)
	if [ "$a" = "$b" ]; then same=$((same+1)); say "  identical  $1  $a"
	else differ=$((differ+1)); say "  DIFFERENT  $1  verify=$a out=$b"; fi
}
say ""
say "binary comparison (verify build vs $W7/out):"
cmp_one zImage "$KOUT/arch/arm/boot/zImage" "$W7/out/boot/zImage"
for d in mt6739-skyroam-solis-lite mt6739-skyroam-solis-lite-stage2 mt6739-skyroam-solis-lite-wifi; do
	cmp_one "$d.dtb" "$KOUT/arch/arm/boot/dts/mediatek/$d.dtb" "$W7/out/boot/$d.dtb"
done
cmp_one System.map "$KOUT/System.map" "$W7/out/boot/System.map"
cmp_one Module.symvers "$KOUT/Module.symvers" "$W7/out/boot/Module.symvers"
modroot=$(ls -d "$W7"/out/modules/lib/modules/*/kernel | head -1)
( cd "$KOUT" && find . -name '*.ko' | LC_ALL=C sort ) > "$V/ko.list"
while read -r ko; do
	rel=${ko#./}
	cmp_one "$rel" "$KOUT/$rel" "$modroot/$rel"
done < "$V/ko.list"
nko=$(wc -l < "$V/ko.list")
say ""
say "modules built: $nko"
say ""
say "ODM overlay check on the verification build:"
orc=0
for d in mt6739-skyroam-solis-lite mt6739-skyroam-solis-lite-stage2 mt6739-skyroam-solis-lite-wifi; do
	if "$W7/tools/check-odm-overlay.sh" "$KOUT/arch/arm/boot/dts/mediatek/$d.dtb" "$(cd "$W7/.." && pwd)/kernel7/phase1/stock_odmdtbo_0.dtbo" "$KOUT" > "$V/overlay-$d.txt" 2>&1; then
		say "  PASS  $d"; else say "  FAIL  $d"; orc=1; fi
done
say "release: $(cat "$KOUT/include/config/kernel.release")"
say "byte-identical: $same, different/missing: $differ"
[ "$orc" -eq 0 ] || { say "RESULT: overlay check failed"; exit 5; }
if [ "$differ" -ne 0 ]; then say "RESULT: trees identical, build OK, but $differ binaries differ (see above)"; exit 4; fi
say "RESULT: trees identical, build OK, all binaries byte-identical"
