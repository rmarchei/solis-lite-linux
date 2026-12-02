#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Static checks of the sources (tracked, or new and not ignored).  Exit 0 = passed, 1 = failed,
# 77 = could not run here (the tool is missing), as the runner counts it.
#
#   lint.sh files        the shell scripts the checks cover (*.sh and every file
#                        with a sh/ash/dash/bash shebang, tracked or not ignored)
#   lint.sh shellcheck   shellcheck -S warning; any finding beyond the counts
#                        per file and code in tools/ci/shellcheck.baseline fails
#   lint.sh sh           sh -n / bash -n of every script on this host
#   lint.sh dash         dash -n of every /bin/sh script: the host's dash, or
#                        the Debian image's under qemu-arm (out/debian/rootfs)
#   lint.sh ash          busybox sh -n of the initramfs scripts (the Alpine
#                        initramfs base's busybox, or this host's)
#   lint.sh python       every tracked Python file compiles
#   lint.sh perl         perl -c of every tracked Perl script
#   lint.sh config       JSON parses; workflows pass actionlint (or, where it
#                        is not installed, parse as YAML)
#   lint.sh shellcheck-baseline   print a new baseline from the current tree
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
cd "$REPO"
T=$(mktemp -d "${TMPDIR:-/tmp}/solis-lint.XXXXXX")
trap 'rm -rf "$T"' EXIT

tracked() { git -c core.quotePath=false ls-files -z --cached --others --exclude-standard -- "$@" | tr '\0' '\n' | LC_ALL=C sort -u; }

shebang() { head -c 128 -- "$1" 2>/dev/null | tr -d '\0\r' | head -n 1; }

shell_files() {
	tracked | while IFS= read -r f; do
		[ -f "$f" ] && [ ! -L "$f" ] || continue
		case "$f" in
		*.sh) echo "$f" ;;
		*) case "$(shebang "$f")" in '#!'*[/\ ]sh | '#!'*[/\ ]sh\ * | '#!'*[/\ ]ash | '#!'*[/\ ]dash | '#!'*[/\ ]bash | '#!'*[/\ ]bash\ *) echo "$f" ;; esac ;;
		esac
	done
}

is_bash() { case "$(shebang "$1")" in *bash*) return 0 ;; esac; return 1; }
is_initramfs() { case "$1" in kernel7/initramfs/*) return 0 ;; esac; return 1; }

shell_files > "$T/all"

shellcheck_report() {
	: > "$T/report"
	while IFS= read -r f; do
		case "$(shebang "$f")" in '#!'*) set -- ;; *) set -- --shell=sh ;; esac
		shellcheck -S warning -f gcc "$@" -- "$f" >> "$T/report" 2>&1 || true
	done < "$T/all"
	sed -n 's/^\(.*\):[0-9]*:[0-9]*: [a-z]*: .* \[\(SC[0-9]*\)\]$/\1 \2/p' "$T/report" | LC_ALL=C sort | uniq -c |
		awk '{ print $1, $2, $3 }'
}

case "${1:-}" in
files)
	cat "$T/all"
	;;
shellcheck-baseline)
	command -v shellcheck > /dev/null || { echo "shellcheck is not installed" >&2; exit 77; }
	shellcheck_report
	;;
shellcheck)
	command -v shellcheck > /dev/null || { echo "SKIP shellcheck is not installed"; exit 77; }
	shellcheck --version | sed -n 's/^version: /shellcheck /p'
	shellcheck_report > "$T/now"
	fail=0
	while read -r n f code; do
		allowed=$(awk -v f="$f" -v c="$code" '$2 == f && $3 == c { print $1 }' "$HERE/shellcheck.baseline")
		if [ "$n" -gt "${allowed:-0}" ]; then
			echo "FAIL $f: $n x $code (baseline ${allowed:-0})"
			grep -F -- "$f:" "$T/report" | grep -F "[$code]" | sed 's/^/    /'
			fail=1
		fi
	done < "$T/now"
	while read -r n f code; do
		now=$(awk -v f="$f" -v c="$code" '$2 == f && $3 == c { print $1 }' "$T/now")
		[ "${now:-0}" -ge "$n" ] || echo "note: $f $code is down to ${now:-0} (baseline $n): lower it in tools/ci/shellcheck.baseline"
	done < "$HERE/shellcheck.baseline"
	echo "$(wc -l < "$T/all") scripts, $(awk '{ s += $1 } END { print s + 0 }' "$T/now") known findings"
	exit $fail
	;;
sh)
	fail=0
	while IFS= read -r f; do
		if is_bash "$f"; then sh='bash'; else sh='sh'; fi
		"$sh" -n "$f" 2> "$T/err" || { echo "FAIL $sh -n $f: $(cat "$T/err")"; fail=1; }
	done < "$T/all"
	echo "$(wc -l < "$T/all") scripts"
	exit $fail
	;;
dash)
	ROOTFS=$REPO/kernel7/out/debian/rootfs
	if command -v dash > /dev/null; then
		set -- dash
	elif [ -x "$ROOTFS/usr/bin/dash" ] && command -v qemu-arm-static > /dev/null; then
		set -- qemu-arm-static -L "$ROOTFS" "$ROOTFS/usr/bin/dash"
	else
		echo "SKIP no dash: neither on this host nor in kernel7/out/debian/rootfs with qemu-arm-static"
		exit 77
	fi
	echo "dash: $*"
	fail=0
	n=0
	while IFS= read -r f; do
		! is_bash "$f" && ! is_initramfs "$f" || continue
		n=$((n + 1))
		"$@" -n "$f" 2> "$T/err" || { echo "FAIL dash -n $f: $(cat "$T/err")"; fail=1; }
	done < "$T/all"
	echo "$n /bin/sh scripts"
	exit $fail
	;;
ash)
	A=$REPO/kernel7/initramfs/alpine-root
	if [ -x "$A/bin/busybox" ] && command -v qemu-arm-static > /dev/null; then
		set -- qemu-arm-static -L "$A" "$A/bin/busybox" sh
	elif command -v busybox > /dev/null; then
		set -- busybox sh
	else
		echo "SKIP no busybox: neither the initramfs's (kernel7/initramfs/alpine-root, qemu-arm-static) nor this host's"
		exit 77
	fi
	echo "busybox: $*"
	fail=0
	n=0
	while IFS= read -r f; do
		is_initramfs "$f" || continue
		n=$((n + 1))
		"$@" -n "$f" 2> "$T/err" || { echo "FAIL busybox sh -n $f: $(cat "$T/err")"; fail=1; }
	done < "$T/all"
	echo "$n initramfs scripts"
	exit $fail
	;;
python)
	tracked | while IFS= read -r f; do
		[ -f "$f" ] || continue
		case "$f" in
		*.py) echo "$f" ;;
		*) case "$(shebang "$f")" in '#!'*python*) echo "$f" ;; esac ;;
		esac
	done > "$T/py"
	python3 -I - "$T/py" <<'PY'
import sys
paths = open(sys.argv[1]).read().split("\n")[:-1]
bad = 0
for p in paths:
    try:
        compile(open(p, "rb").read(), p, "exec", dont_inherit=True)
    except SyntaxError as e:
        print(f"FAIL {p}:{e.lineno}: {e.msg}")
        bad = 1
print(f"{len(paths)} Python files")
sys.exit(bad)
PY
	;;
perl)
	fail=0
	n=0
	tracked | while IFS= read -r f; do
		[ -f "$f" ] || continue
		case "$(shebang "$f")" in '#!'*perl*) echo "$f" ;; esac
	done > "$T/pl"
	while IFS= read -r f; do
		n=$((n + 1))
		perl -c "$f" > "$T/err" 2>&1 || { echo "FAIL perl -c $f: $(tail -n 3 "$T/err" | tr '\n' ' ')"; fail=1; }
	done < "$T/pl"
	echo "$n Perl scripts"
	exit $fail
	;;
config)
	fail=0
	for f in $(tracked '*.json'); do
		python3 -I -m json.tool "$f" > /dev/null 2> "$T/err" || { echo "FAIL $f: $(cat "$T/err")"; fail=1; }
	done
	wf=$(tracked '.github/workflows/*.yml' '.github/actions/*/action.yml')
	if command -v actionlint > /dev/null; then
		# shellcheck disable=SC2086
		actionlint $wf || fail=1
		echo "actionlint: $(echo "$wf" | wc -l) files"
	elif command -v ruby > /dev/null; then
		for f in $wf; do
			ruby -ryaml -e 'YAML.safe_load(File.read(ARGV[0]), aliases: true)' "$f" 2> "$T/err" ||
				{ echo "FAIL $f: $(head -n 2 "$T/err" | tr '\n' ' ')"; fail=1; }
		done
		echo "actionlint is not installed: $(echo "$wf" | wc -l) workflow files only parsed as YAML (CI runs actionlint)"
	else
		echo "SKIP no actionlint and no YAML parser for the workflows"
		exit 77
	fi
	exit $fail
	;;
*)
	sed -n '3,20p' "$0" >&2
	exit 2
	;;
esac
