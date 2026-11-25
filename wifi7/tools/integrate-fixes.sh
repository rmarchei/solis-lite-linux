#!/bin/bash
# Incrementally cherry-pick the fix branches (default: fix-wmt fix-wlan; commits OLDBASE..<branch>) onto `wifi`
# in the main worktree. Commits whose patch-id is already on wifi are skipped ("already integrated").
# Refuses on a dirty tree, and if an already-integrated commit comes after a not-yet-integrated one in branch
# order (history rewritten). On a conflict: cherry-pick --abort and wifi is reset to where it was before the run.
set -eu -o pipefail
. "$(dirname "$(readlink -f "$0")")/../env.sh"
OLDBASE=${OLDBASE:-0edc2e997}
BASE=solis-base-r7
G="git -C $KSRC"
BRANCHES=("$@"); [ ${#BRANCHES[@]} -gt 0 ] || BRANCHES=(fix-wmt fix-wlan)
T="$W7/tmp/final"; mkdir -p "$T"

[ "$($G rev-parse --abbrev-ref HEAD)" = wifi ] || { echo "main worktree not on wifi" >&2; exit 1; }
[ -z "$($G status --porcelain --untracked-files=all)" ] || { echo "main worktree is dirty" >&2; exit 1; }
START=$($G rev-parse HEAD)

pid() { $G show --format= -p "$1" | $G patch-id --stable | cut -d' ' -f1; }
wifipids() { $G rev-list $BASE..wifi | while read -r c; do pid "$c"; done | sort; }
wifipids > "$T/wifi-pids.txt"

# classify everything before changing anything
declare -A TODO
for b in "${BRANCHES[@]}"; do
	$G rev-parse --verify -q "$b^{commit}" >/dev/null || { echo "no such branch $b" >&2; exit 1; }
	seen_new=0; list=""
	for c in $($G rev-list --reverse "$OLDBASE..$b"); do
		if grep -qx "$(pid "$c")" "$T/wifi-pids.txt"; then
			[ $seen_new = 0 ] || { echo "$b: already-integrated commit $c comes after a not-yet-integrated one; history was rewritten, refusing" >&2; exit 1; }
		else
			seen_new=1; list="$list $c"
		fi
	done
	TODO[$b]=$list
done

for b in "${BRANCHES[@]}"; do
	echo "== $b"
	for c in $($G rev-list --reverse "$OLDBASE..$b"); do
		case " ${TODO[$b]} " in *" $c "*) ;; *) echo "   already integrated: $($G rev-parse --short=12 "$c")  $($G log -1 --format=%s "$c")";; esac
	done
	for c in ${TODO[$b]}; do
		if ! $G cherry-pick "$c" >/dev/null 2>"$T/cp.err"; then
			cat "$T/cp.err" >&2
			echo "CONFLICT picking $c ($($G log -1 --format=%s "$c")) from $b; aborting, resetting wifi to $START" >&2
			$G cherry-pick --abort || true
			$G reset -q --hard "$START"
			exit 1
		fi
		n=$($G rev-parse HEAD)
		[ "$(pid "$c")" = "$(pid "$n")" ] || { echo "patch-id differs for $c -> $n" >&2; exit 1; }
		echo "   picked: $($G rev-parse --short=12 "$c") -> $($G rev-parse --short=12 "$n")  $($G log -1 --format=%s "$n")"
	done
done

# verification: each branch commit has exactly one counterpart on wifi
wifipids > "$T/wifi-pids.txt"
rc=0
for b in "${BRANCHES[@]}"; do
	for c in $($G rev-list --reverse "$OLDBASE..$b"); do
		k=$(grep -cx "$(pid "$c")" "$T/wifi-pids.txt" || true)
		[ "$k" = 1 ] || { echo "VERIFY: $b $c has $k counterparts on wifi" >&2; rc=1; }
	done
	echo "   $b: $($G rev-list --count "$OLDBASE..$b") commits, each with exactly one patch-id counterpart on wifi: $([ $rc = 0 ] && echo yes || echo NO)"
done
[ $rc = 0 ] || exit 1
echo "wifi: $START -> $($G rev-parse HEAD)"
