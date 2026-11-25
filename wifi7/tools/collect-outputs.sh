#!/bin/bash
# Populate out/boot, out/modules, logs/final-warnings.txt and out/SHA256SUMS from $KOUT.
# Idempotent. Uses the host depmod when present (modules.dep etc. are generated), else DEPMOD=true.
set -eu -o pipefail
. "$(dirname "$(readlink -f "$0")")/../env.sh"
BUILDLOG=${BUILDLOG:-$W7/logs/final-build.log}
WARNOUT=${WARNOUT:-$W7/logs/final-warnings.txt}
OUT=${OUT:-$W7/out}
BOOT="$OUT/boot"; MODS="$OUT/modules"

[ -f "$KOUT/arch/arm/boot/zImage" ] || { echo "no zImage in $KOUT" >&2; exit 1; }
rm -rf "$BOOT" "$MODS"
mkdir -p "$BOOT" "$MODS"

DTBS="mt6739-skyroam-solis-lite.dtb mt6739-skyroam-solis-lite-stage2.dtb mt6739-skyroam-solis-lite-wifi.dtb"
cp "$KOUT/arch/arm/boot/zImage" "$BOOT/zImage"
for d in $DTBS; do cp "$KOUT/arch/arm/boot/dts/mediatek/$d" "$BOOT/$d"; done
cp "$KOUT/System.map" "$BOOT/System.map"
cp "$KOUT/.config" "$BOOT/config-7.3.6-solis-wifi"
cp "$KOUT/Module.symvers" "$BOOT/Module.symvers"

if command -v depmod >/dev/null 2>&1; then
	DEPMOD_BIN=$(command -v depmod); echo "depmod: host $DEPMOD_BIN"
else
	DEPMOD_BIN=true; echo "depmod: none on host, DEPMOD=true (no modules.dep)"
fi
make -C "$KSRC" O="$KOUT" modules_install INSTALL_MOD_PATH="$MODS" DEPMOD="$DEPMOD_BIN" >/dev/null
find "$MODS" -type l \( -name build -o -name source \) -delete
find "$MODS" -xtype l -delete

# ---- release string / vermagic ----------------------------------------------
REL=$(cat "$KOUT/include/config/kernel.release")
[ -d "$MODS/lib/modules/$REL" ] || { echo "modules dir lib/modules/$REL missing" >&2; ls "$MODS/lib/modules" >&2; exit 1; }
[ "$(ls "$MODS/lib/modules")" = "$REL" ] || { echo "unexpected extra dirs in lib/modules" >&2; exit 1; }
[ "$REL" = "7.3.6-solis-wifi7" ] || { echo "kernel release $REL != 7.3.6-solis-wifi7" >&2; exit 1; }
{
	echo "kernel.release: $REL"
	bad=0
	while read -r ko; do
		vm=$(python3 -I -c 'import sys,re; b=open(sys.argv[1],"rb").read(); m=re.search(rb"vermagic=([^\0]*)\0", b); print(m.group(1).decode() if m else "")' "$ko")
		echo "vermagic ${ko#$MODS/lib/modules/$REL/kernel/}: $vm"
		[ "${vm%% *}" = "$REL" ] || { echo "MISMATCH: ${ko##*/}"; bad=1; }
	done < <(find "$MODS/lib/modules/$REL/kernel" -name '*.ko' | LC_ALL=C sort)
	echo "vermagic check: $([ $bad = 0 ] && echo PASS || echo FAIL)"
} > "$OUT/RELEASE.txt"
grep -q 'vermagic check: PASS' "$OUT/RELEASE.txt" || { cat "$OUT/RELEASE.txt" >&2; exit 1; }

# ---- ODM overlay check -------------------------------------------------------
DTBO=${DTBO:-$(cd "$W7/.." && pwd)/kernel7/phase1/stock_odmdtbo_0.dtbo}
OVL="${OVL:-$W7/logs/final-overlay-check.txt}"
orc=0
: > "$OVL"
for d in $DTBS; do
	echo "== $d" >> "$OVL"
	if "$W7/tools/check-odm-overlay.sh" "$BOOT/$d" "$DTBO" "$KOUT" >> "$OVL" 2>&1; then
		echo "RESULT $d: PASS" >> "$OVL"
	else
		echo "RESULT $d: FAIL" >> "$OVL"; orc=1
	fi
done
[ "$orc" = 0 ] || { echo "ODM overlay check failed, see $OVL" >&2; exit 1; }

# ---- warnings report -------------------------------------------------------
if [ -f "$BUILDLOG" ]; then
	python3 -I - "$WARNOUT" "$BUILDLOG" <<'PY'
import re, sys, collections
out, blog = sys.argv[1:3]
TOP = ("drivers","arch","include","kernel","lib","net","fs","scripts","sound","mm","security","tools","crypto","block","init","ipc","usr","samples")
def norm(p):
    m = re.search(r"linux-7\.3\.6/(.*)", p)
    if m: return m.group(1)
    return re.sub(r"^(\.\./)+", "", p)
entries = []   # (line, class, path, ctx_path)
ctx = ""
for l in open(blog, errors="replace"):
    l = l.rstrip("\n")
    m = re.search(r"((?:\S*/)?drivers/[\w./+-]+\.[ch])\b", l)
    if m and not re.search(r": warning: ", l): ctx = norm(m.group(1))
    if not re.search(r": warning: |[Ww]arning \(|^WARNING|: WARNING", l): continue
    m = re.search(r"\[(-W[^\]\s]+)\]", l)
    if m: c = m.group(1)
    elif re.search(r"[Ww]arning \(([\w-]+)\)", l): c = "dtc:" + re.search(r"[Ww]arning \(([\w-]+)\)", l).group(1)
    elif "modpost" in l.lower(): c = "modpost"
    else: c = "other"
    m = re.match(r"((?:\.\./|/)?[\w./+-]+?\.[A-Za-z]+):\d+", l)
    path = norm(m.group(1)) if m else ""
    if not path:
        mm = re.search(r"((?:%s)/[\w./+-]+)" % "|".join(TOP), l)
        path = mm.group(1) if mm else ""
    entries.append((l, c, path, ctx))
cls = collections.Counter(); top = collections.Counter(); outside = []
for l, c, path, cx in entries:
    cls[c] += 1
    eff = path
    note = ""
    if not path.startswith("drivers/") and cx.startswith("drivers/"):
        eff = cx; note = "   [in header, while compiling %s]" % cx
    top[eff.split("/")[0] if eff else "(none)"] += 1
    if not eff.startswith("drivers/misc/mediatek"):
        outside.append(l + note)
lines = [e[0] for e in entries]
with open(out, "w") as f:
    f.write("WARNING SUMMARY (from %s)\n" % blog)
    f.write("total warnings: %d (unique lines: %d)\n" % (len(lines), len(set(lines))))
    f.write("(a warning in a header is attributed to the .c file being compiled)\n\n")
    f.write("by class:\n")
    for k, v in sorted(cls.items(), key=lambda x: (-x[1], x[0])): f.write("  %6d  %s\n" % (v, k))
    f.write("\nby top-level directory:\n")
    for k, v in sorted(top.items(), key=lambda x: (-x[1], x[0])): f.write("  %6d  %s\n" % (v, k))
    f.write("\nwarnings NOT under drivers/misc/mediatek: %d\n" % len(outside))
    for l in outside: f.write("  " + l + "\n")
    if not outside: f.write("  (none)\n")
    f.write("\n==== ALL WARNINGS ====\n")
    for l in lines: f.write(l + "\n")
PY
else
	echo "no build log $BUILDLOG; warnings report skipped" >&2
fi

# ---- checksums -------------------------------------------------------------
( cd "$OUT" && find boot modules -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS )
echo "collected: $(wc -l < "$OUT/SHA256SUMS") files"
