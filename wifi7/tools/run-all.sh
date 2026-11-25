#!/bin/bash
# Full pipeline: build.sh clean -> export-patches.sh -> verify-from-pristine.sh (stop at the first failure),
# then write out/MANIFEST.txt. Run integrate-fixes.sh first if fix branches are to be picked.
set -eu -o pipefail
. "$(dirname "$(readlink -f "$0")")/../env.sh"
G="git -C $KSRC"
cd "$W7"
if [ -z "${MANIFEST_ONLY:-}" ]; then   # MANIFEST_ONLY=1 re-writes only the manifest
echo "### build.sh clean";           ./build.sh clean
echo "### export-patches.sh";        tools/export-patches.sh
echo "### verify-from-pristine.sh";  tools/verify-from-pristine.sh

fi

M="$W7/out/MANIFEST.txt"
{
	echo "wifi tip:              $($G rev-parse wifi)"
	echo "wifi tree:             $($G rev-parse 'wifi^{tree}')"
	echo "solis-base-r7 tree:    $($G rev-parse 'solis-base-r7^{tree}')"
	echo "base snapshot:"
	sed 's/^/  /' "$W7/base-patches/SNAPSHOT.txt" | grep -E 'source_|^  *files:|^  *copied' | grep -v copied_utc
	echo "patch count:           $(wc -l < "$W7/patches/series")"
	python3 -I - "$KSRC" "$W7/patches/README.md" <<'PY'
import subprocess, sys, re
ksrc, readme = sys.argv[1:3]
commits = subprocess.check_output(["git","-C",ksrc,"rev-list","--reverse","solis-base-r7..wifi"], text=True).split()
print("integrated groups (patch range, count, tip commit):")
for l in open(readme):
    m = re.match(r"\| (.*) \| (\d{4})(?:-(\d{4}))? \| (\d+) \|", l)
    if m:
        hi = int(m.group(3) or m.group(2)); print("  %-60s %s-%s  %3s  %s" % (m.group(1)[:60], m.group(2), m.group(3) or m.group(2), m.group(4), commits[hi-17]))
    elif re.match(r"\| Audit fixes.*\| - \| 0 \|", l):
        print("  Audit fixes: 0")
PY
	echo "fix branch source tips (live branches): fix-wmt $(git -C "$KSRC" rev-parse --short=9 fix-wmt)  fix-wlan $(git -C "$KSRC" rev-parse --short=9 fix-wlan)"
	echo "  note: the integrated order is not the branch order for the last two WMT commits (they follow the 7 Wi-Fi fixes)"
	echo "audit fix map (patches/AUDIT-FIX-MAP.txt; no, new SHA, old SHA, branch, subject):"
	grep -v '^#' "$W7/patches/AUDIT-FIX-MAP.txt" | sed 's/^/  /'
	echo "patches/AUDIT-FIX-MAP.txt sha256: $(sha256sum "$W7/patches/AUDIT-FIX-MAP.txt" | cut -d' ' -f1)"
	echo "out/firmware/SHA256SUMS sha256:   $(sha256sum "$W7/out/firmware/SHA256SUMS" | cut -d' ' -f1)"
	echo "patches/SHA256SUMS sha256:       $(sha256sum "$W7/patches/SHA256SUMS" | cut -d' ' -f1)"
	echo "base-patches/SHA256SUMS sha256:  $(sha256sum "$W7/base-patches/SHA256SUMS" | cut -d' ' -f1)"
	echo "kernel release:        $(cat "$KOUT/include/config/kernel.release")"
	echo "toolchain:             $(arm-linux-gnueabi-gcc --version | head -1)"
	echo "warnings (total):      $(sed -n 's/^total warnings: \([0-9]*\).*/\1/p' "$W7/logs/final-warnings.txt")"
	echo "verification verdict:  $(grep '^RESULT:' "$W7/logs/verify-summary.txt")"
	echo "overlay check:"
	grep '^RESULT' "$W7/logs/final-overlay-check.txt" | sed 's/^/  /'
	echo "out/boot sha256:"
	( cd "$W7/out" && find boot -type f | LC_ALL=C sort | xargs sha256sum | sed 's/^/  /' )
	echo "modules (.ko) sha256:"
	( cd "$W7/out" && find modules -name '*.ko' | LC_ALL=C sort | xargs sha256sum | sed 's/^/  /' )
	echo "---"
	echo "generated: $(date -u +%Y-%m-%dT%H:%M:%SZ) (excluded from comparisons)"
} > "$M"
echo "wrote $M"
