#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Patch manifest checks, without unpacking any kernel tree:
#   - kernel7/patches, wifi7/patches and wifi7/base-patches: SHA256SUMS verify
#     and list every patch file, every patch is in its series exactly once,
#     every series entry exists
#   - kernel7/patches/series is the sorted base stack (as export_patches.sh
#     writes it), wifi.series is what export_patches.sh derives from
#     wifi7/patches/series, and every entry resolves to a file
#   - TREE_SHA holds the pristine, base and wifi tree ids
# The replay itself (apply_patches.sh against TREE_SHA) is the "replay" tier.
set -eu
REPO=$(cd "$(dirname "$0")/../.." && pwd)
K7=$REPO/kernel7
fail=0
ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }

manifest() { # manifest <dir> <series file> <sums file>
	d=$1
	if (cd "$d" && sha256sum --strict -c --quiet "$3") > /dev/null 2>&1; then
		ok "$d/$3 verifies"
	else
		bad "$d/$3 does not verify"
	fi
	missing=$(cd "$d" && for f in 0*.patch; do grep -q "  $f\$" "$3" || echo "$f"; done)
	[ -z "$missing" ] && ok "$d/$3 lists every patch" || bad "$d/$3 lacks: $missing"
	dup=$(sort "$d/$2" | uniq -d)
	[ -z "$dup" ] && ok "$d/$2 has no duplicate entry" || bad "$d/$2 lists twice: $dup"
	absent=$(while IFS= read -r p; do [ -f "$d/$p" ] || echo "$p"; done < "$d/$2")
	[ -z "$absent" ] && ok "every $d/$2 entry exists" || bad "$d/$2 names missing files: $absent"
	orphans=$(cd "$d" && for f in 0*.patch; do grep -qxF "$f" "$2" || echo "$f"; done)
	[ -z "$orphans" ] && ok "every patch in $d is in $2" || bad "patches in $d not in $2: $orphans"
}

cd "$REPO"
manifest kernel7/patches series SHA256SUMS
for f in series wifi.series TREE_SHA; do
	grep -q "  $f\$" kernel7/patches/SHA256SUMS && ok "kernel7/patches/SHA256SUMS covers $f" || bad "kernel7/patches/SHA256SUMS does not cover $f"
done
(cd kernel7/patches && ls 0*.patch | LC_ALL=C sort) | cmp -s - kernel7/patches/series &&
	ok "kernel7/patches/series is the sorted base stack" || bad "kernel7/patches/series is not the sorted list of 0*.patch"
manifest wifi7/patches series SHA256SUMS
(cd wifi7/base-patches && sha256sum --strict -c --quiet SHA256SUMS) > /dev/null 2>&1 &&
	ok "wifi7/base-patches/SHA256SUMS verifies" || bad "wifi7/base-patches/SHA256SUMS does not verify"

if "$K7/tools/export_patches.sh" --wifi-series > "${TMPDIR:-/tmp}/wifi.series.$$" 2>&1 &&
	cmp -s "${TMPDIR:-/tmp}/wifi.series.$$" kernel7/patches/wifi.series; then
	ok "kernel7/patches/wifi.series is what export_patches.sh derives from wifi7/patches/series"
else
	bad "kernel7/patches/wifi.series differs from export_patches.sh --wifi-series: $(diff "${TMPDIR:-/tmp}/wifi.series.$$" kernel7/patches/wifi.series | head -n 4 | tr '\n' ' ')"
fi
rm -f "${TMPDIR:-/tmp}/wifi.series.$$"
absent=$(while IFS= read -r p; do [ -f "kernel7/patches/$p" ] || echo "$p"; done < kernel7/patches/wifi.series)
[ -z "$absent" ] && ok "every wifi.series entry resolves" || bad "wifi.series names missing files: $absent"

if awk '$1 ~ /^(pristine|base|wifi)$/ && $2 ~ /^[0-9a-f]{40}$/ { n++ } END { exit !(n == 3 && NR == 3) }' kernel7/patches/TREE_SHA; then
	ok "TREE_SHA holds the pristine, base and wifi tree ids"
else
	bad "TREE_SHA is not three '<pristine|base|wifi> <40 hex>' lines"
fi

exit $fail
