#!/bin/bash
# Regenerate $W7/patches/ from scratch: git format-patch solis-base-r7..wifi, numbered from 0017
# (the 16 base patches in ../base-patches are 0001-0016), plus series, SHA256SUMS and README.md.
# Deterministic: two runs on the same branch tip give identical files. Refuses on a dirty worktree.
set -eu -o pipefail
. "$(dirname "$(readlink -f "$0")")/../env.sh"
PATCHES="$W7/patches"
G="git -C $KSRC"

[ "$($G rev-parse --abbrev-ref HEAD)" = wifi ] || { echo "main worktree is not on branch wifi" >&2; exit 1; }
if [ -n "$($G status --porcelain --untracked-files=all)" ]; then
	echo "main worktree is dirty; commit or clean first:" >&2
	$G status --short | head >&2
	exit 1
fi

N=$($G rev-list --count solis-base-r7..wifi)
[ "$N" -gt 0 ] || { echo "no commits in solis-base-r7..wifi" >&2; exit 1; }
BASEN=$(ls "$W7"/base-patches/0*.patch | wc -l)
START=$((BASEN + 1))

mkdir -p "$PATCHES"
mkdir -p "$W7/tmp/final"
find "$PATCHES" -mindepth 1 -delete
# --full-index + --binary: exact blob ids / binary data so 'git am' reproduces the tree byte for byte.
# --zero-commit, --no-signature, -N (no [PATCH n/m]): nothing that changes between runs.
# --no-stat keeps the files minimal; --no-encode-email-headers keeps subjects as UTF-8.
$G -c core.abbrev=40 format-patch -q --full-index --binary --zero-commit --no-signature -N \
	--no-stat --no-encode-email-headers --filename-max-length=80 \
	--start-number "$START" -o "$PATCHES" solis-base-r7..wifi >/dev/null
COUNT=$(ls "$PATCHES"/0*.patch | wc -l)
[ "$COUNT" -eq "$N" ] || { echo "patch count $COUNT != commits $N" >&2; exit 1; }
( cd "$PATCHES" && ls 0*.patch | LC_ALL=C sort > series )

# ---- README -----------------------------------------------------------------
python3 -I - "$KSRC" "$PATCHES" "$START" <<'PY'
import subprocess, sys, os
ksrc, pdir, start = sys.argv[1], sys.argv[2], int(sys.argv[3])
def git(*a): return subprocess.check_output(("git","-C",ksrc)+a, text=True, errors="replace").strip()
commits = git("rev-list","--reverse","solis-base-r7..wifi").split()
files = open(os.path.join(pdir,"series")).read().split()
idx = {c:i for i,c in enumerate(commits)}
subjects = git("log","--reverse","--format=%s","solis-base-r7..wifi").split("\n")
def pos(ref):          # 1-based position in the series of the commit whose subject equals the tip subject of the
                       # (pre-rebase) group ref; the rebase keeps subjects, so the groups follow from the history
    subj = git("log","-1","--format=%s",ref)
    return subjects.index(subj) + 1 if subj in subjects else 0
bounds = [("Import of the vendor sources (BTIF, build-in adapter, WMT common, Wi-Fi adaptor, Kconfig skeleton)", "wifi-import"),
          ("SoC glue (CONN power domain, MT6357 regulators, TOPRGU reset, DT)", "wifi-soc"),
          ("BTIF + WMT port", "wifi-wmt"),
          ("Wi-Fi (gen2 driver + adaptor)", "wifi-wlan")]
groups = []; prev = 0
for name, ref in bounds:
    p = pos(ref)
    if p <= prev:
        raise SystemExit("cannot place the end of group %s (subject of %s) in the series" % (name, ref))
    groups.append((name, prev+1, p, ref)); prev = p
rest = list(range(prev+1, len(commits)+1))
cfgc = git("log","--diff-filter=A","--format=%H","solis-base-r7..wifi","--","arch/arm/configs/solis_wifi.config").split()
cfgpos = idx[cfgc[0]]+1 if cfgc else 0
cfg = [i for i in rest if i == cfgpos]
fixes = [i for i in rest if i > cfgpos]
rest_before = [i for i in rest if i < cfgpos]
if rest_before: raise SystemExit('commits between the Wi-Fi group and the config commit: %r' % rest_before)
def rng(lo, hi): return "%04d-%04d" % (lo+start-1, hi+start-1) if lo != hi else "%04d" % (lo+start-1)
sizes = sorted(((os.path.getsize(os.path.join(pdir,f)), f) for f in files), key=lambda x: (-x[0], x[1]))
total = sum(s for s,_ in sizes)
o = []
o.append("# Solis Lite MT6739 CONSYS / MT6625LN Wi-Fi port - patch series\n")
o.append("Mainline Linux 7.3.6, 32-bit ARM, Skyroam Solis Lite. These %d patches (%04d-%04d) are\n`git format-patch solis-base-r7..wifi` of the integrated `wifi` branch.\n" % (len(files), start, start+len(files)-1))
o.append("## Applying\n")
o.append("They apply on top of pristine linux-7.3.6 plus the 16 base patches (0001-0016) in `../base-patches`, in this order, with `git am`:\n")
o.append("```\ntar xf linux-7.3.6.tar.xz && cd linux-7.3.6\ngit init && git add -A && git commit -m pristine\ngit am ../base-patches/0*.patch\ngit am $(sed 's|^|../patches/|' ../patches/series)\n```\n")
o.append("The patches carry full blob ids and binary data (`--full-index --binary`), so the result is tree-identical to the `wifi` branch\n(`tools/verify-from-pristine.sh` checks this). `series` lists the files in order; `SHA256SUMS` covers all files here.\n")
o.append("Build: `make solis_defconfig solis_wifi.config` (the fragment is added by the config patch), then `zImage dtbs modules`.\n")
o.append("## Breakdown\n")
o.append("| Group | Patches | Count |\n|---|---|---|")
for name, lo, hi, ref in groups:
    o.append("| %s | %s | %d |" % (name, rng(lo,hi), hi-lo+1))
if cfg: o.append("| Config fragment (arch/arm/configs/solis_wifi.config) | %s | %d |" % (rng(cfg[0],cfg[0]), 1))
if fixes:
    def runs(l):
        out=[]; s=p=l[0]
        for x in l[1:]:
            if x==p+1: p=x
            else: out.append((s,p)); s=p=x
        out.append((s,p)); return ", ".join(rng(a,b) for a,b in out)
    o.append("| Audit fixes (after the config commit) | %s | %d |" % (runs(fixes), len(fixes)))
else:
    o.append("| Audit fixes | - | 0 |")
o.append("\nGroup boundaries are derived from the history (the group tips of the pre-rebase integration refs, located by subject); the config patch is the commit that adds `solis_wifi.config`; everything after it is an audit fix.\n")
o.append("## Sizes\n")
o.append("Total: %d bytes (%.1f MiB) in %d patches. Largest patches (the imports):\n" % (total, total/1048576, len(files)))
for s, f in sizes[:8]:
    o.append("- %s  %d bytes (%.2f MiB)" % (f, s, s/1048576))
o.append("\n## Notes\n")
o.append("- `drivers/misc/mediatek/connectivity/wlan/gen2/include/nic_cmd_event.h` is not valid UTF-8 (a Windows-1252 byte 0x92, a curly apostrophe, in a vendor comment; the file has no NUL bytes so git treats it as text). It is carried as raw bytes in the patch; do not pass the patches through an editor or mail tool that re-encodes them. `git am` applies them unchanged.")
o.append("- Patches use `[PATCH]` without counters and `From 0000...` so that regenerating them is byte-for-byte reproducible.")
open(os.path.join(pdir,"README.md"),"w").write("\n".join(o)+"\n")
PY
# ---- AUDIT-FIX-MAP.txt: original fix-branch commit -> commit on wifi, matched by patch-id --------------------
OLDBASE=${OLDBASE:-0edc2e997}
FIXBR=${FIX_BRANCHES:-"fix-wmt fix-wlan"}
CFGC=$($G log --diff-filter=A --format=%H solis-base-r7..wifi -- arch/arm/configs/solis_wifi.config | head -1)
pid() { $G show --format= -p "$1" | $G patch-id --stable | cut -d' ' -f1; }
{
	echo "# audit fix commits on wifi (after the solis_wifi.config commit): patch number, new SHA, original SHA, source branch, subject"
	echo "# matched by git patch-id --stable; original branches are based on $OLDBASE"
	for b in $FIXBR; do $G rev-parse --verify -q "$b^{commit}" >/dev/null && echo "# source tip $b: $($G rev-parse --short=9 "$b")"; done
	echo "# note: the integrated order is the branch order, except that the commits of a later-delivered branch tail follow the earlier integrations"
	: > "$W7/tmp/final/fixsrc.txt"
	for b in $FIXBR; do
		$G rev-parse --verify -q "$b^{commit}" >/dev/null || continue
		for c in $($G rev-list --reverse "$OLDBASE..$b"); do echo "$(pid "$c") $c $b"; done >> "$W7/tmp/final/fixsrc.txt"
	done
	i=0
	for c in $($G rev-list --reverse solis-base-r7..wifi); do
		i=$((i+1))
		[ -n "$CFGC" ] || break
		$G merge-base --is-ancestor "$CFGC" "$c" && [ "$c" != "$CFGC" ] || continue
		p=$(pid "$c")
		src=$(grep "^$p " "$W7/tmp/final/fixsrc.txt" | head -1 || true)
		printf '%04d %s %s %s %s\n' $((START+i-1)) "$c" "${src:+$(echo "$src" | cut -d' ' -f2)}" "$(echo "$src" | cut -d' ' -f3)" "$($G log -1 --format=%s "$c")"
	done
} > "$PATCHES/AUDIT-FIX-MAP.txt"
( cd "$PATCHES" && find . -maxdepth 1 -type f ! -name SHA256SUMS -printf '%f\n' | LC_ALL=C sort | xargs sha256sum > SHA256SUMS )
echo "exported $COUNT patches ($START-$((START+COUNT-1))) to $PATCHES, $(du -sb "$PATCHES" | cut -f1) bytes"
