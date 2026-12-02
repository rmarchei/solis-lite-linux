#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# One entry point for the checks and procedures of this repository.
#
#   tools/ci/run.sh [--work DIR] [--keep] [--strict] <tier> [args]
#
#   fast             lint (shellcheck, sh/dash/ash -n, Python, Perl, JSON and
#                    workflows), privacy and hygiene scan, patch manifests,
#                    self-tests of this tooling (test-ci.sh), installer and
#                    backup suite; nothing is built
#   replay           linux-7.3.6.tar.xz + kernel7/patches replayed against
#                    TREE_SHA (apply_patches.sh)
#   packages [DIR]   test-deb-kernel.sh --debs on built packages
#                    (default kernel7/out/deb)
#   offline          the local kernel, packages, Debian image and release
#                    image built, then every offline suite: solis-guard,
#                    deb-kernel, verify.sh on both images, migration, release
#                    reproducibility, installer on the real boot image
#   qemu [GROUP...]  the emulator suite, one step per test.py group
#                    (default: fallback rescue debian wifi bt charger flash
#                    autoapply slow direct); SOLIS_QEMU_PRUNE=1 makes each
#                    group's cards just before it and deletes them after
#   gate             pre-release gate: clean tree, offline builds, fast,
#                    replay, offline suites with the live repository checks;
#                    then the packages a release ships (--source
#                    SOLIS_RELEASE_SOURCE of pins.env, as release.sh
#                    dispatches it): their checks, their release image, the
#                    published repository accepting them, no such release yet
#   release ...      dispatch the release workflow, then verify what it
#                    published (tools/ci/release.sh --help)
#   device ...       read-only smoke checks of a booted Solis over SSH
#                    (tools/ci/device-smoke.sh --help)
#
# Every step logs to <work>/logs/<step>.log.  The work directory is a new
# out/ci/<tier>.XXXXXX, or --work DIR (new or empty); its tmp/ is removed at
# the end unless --keep.  A step that cannot run on this host reports SKIP; --strict
# (implied by gate) makes a SKIP fail the tier.  Exit 0 = no step failed.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
K7=$REPO/kernel7
WORK=""
KEEP=0
STRICT=0

usage() {
	sed -n '3,38p' "$0" >&2
	exit 2
}

while [ $# -gt 0 ]; do
	case "$1" in
	--work) [ $# -ge 2 ] || usage; WORK=$2; shift 2 ;;
	--keep) KEEP=1; shift ;;
	--strict) STRICT=1; shift ;;
	-h | --help) usage ;;
	-*) usage ;;
	*) break ;;
	esac
done
[ $# -ge 1 ] || usage
TIER=$1
shift

case "$TIER" in
release) exec "$HERE/release.sh" "$@" ;;
device) exec "$HERE/device-smoke.sh" "$@" ;;
fast | replay | packages | offline | qemu | gate) ;;
*) usage ;;
esac

die() {
	echo "run.sh: $*" >&2
	exit 1
}

if [ -n "$WORK" ]; then
	case "$WORK" in /*) ;; *) WORK=./$WORK ;; esac
	if [ -e "$WORK" ] || [ -L "$WORK" ]; then
		[ -d "$WORK" ] && [ ! -L "$WORK" ] && [ -r "$WORK" ] || die "--work $WORK is not a readable directory"
		WORK=$(cd -- "$WORK" && pwd -P) || die "cannot enter --work $WORK"
		entries=$(find "$WORK" -mindepth 1 -maxdepth 1 -print -quit) || die "cannot list --work $WORK"
		[ -z "$entries" ] || die "--work $WORK is not empty"
	else
		mkdir -p -- "$WORK" || die "cannot create --work $WORK"
		WORK=$(cd -- "$WORK" && pwd -P) || die "cannot enter --work $WORK"
	fi
else
	mkdir -p "$REPO/out/ci" || die "cannot create $REPO/out/ci"
	WORK=$(mktemp -d "$REPO/out/ci/$TIER.XXXXXX") || die "cannot create a work directory in $REPO/out/ci"
fi
case "$WORK" in /?*) ;; *) die "the work directory '$WORK' is not an absolute path below /" ;; esac
mkdir -- "$WORK/logs" "$WORK/tmp" || die "cannot create $WORK/logs and $WORK/tmp"
: > "$WORK/results" || die "cannot write $WORK/results"
export TMPDIR="$WORK/tmp" SOLIS_TEST_DIR="$WORK/tmp" PYTHONDONTWRITEBYTECODE=1
cleanup() {
	[ "$KEEP" = 1 ] || [ -z "$WORK" ] || [ "$WORK" = / ] || [ ! -d "$WORK/tmp" ] || rm -rf -- "$WORK/tmp"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

gha() { [ "${GITHUB_ACTIONS:-}" = true ]; }

# step <name> <command...>: run it, its output to logs/<name>.log
step() {
	name=$1
	shift
	log=$WORK/logs/$name.log
	start=$(date +%s)
	gha && echo "::group::$name"
	rc=0
	if gha; then
		{ "$@" < /dev/null 2>&1 || echo "rc=$?" > "$WORK/rc"; } | tee "$log"
		[ ! -f "$WORK/rc" ] || { rc=$(sed -n 's/^rc=//p' "$WORK/rc"); rm -f "$WORK/rc"; }
	else
		printf '%-24s ' "$name"
		"$@" < /dev/null > "$log" 2>&1 || rc=$?
	fi
	secs=$(($(date +%s) - start))
	gha && echo "::endgroup::"
	gha && printf '%-24s ' "$name"
	case $rc in
	0) echo "ok     ${secs}s" ;;
	77) echo "SKIP   ${secs}s  $(grep -m 1 'SKIP' "$log" | sed 's/^ *SKIP *//')" ;;
	*)
		echo "FAIL   ${secs}s  (exit $rc, $log)"
		gha && echo "::error title=$name::step $name failed (exit $rc)"
		gha || tail -n 20 "$log" | sed 's/^/        | /'
		;;
	esac
	echo "$rc $name $secs" >> "$WORK/results"
	return "$rc"
}

# must step <name> <command...>: a step the rest of the tier needs
must() {
	"$@" && return 0
	summary
	exit 1
}

summary() {
	n=$(grep -c . "$WORK/results")
	nf=$(awk '$1 != 0 && $1 != 77' "$WORK/results" | wc -l)
	ns=$(awk '$1 == 77' "$WORK/results" | wc -l)
	echo
	echo "$TIER: $((n - nf - ns)) passed, $nf failed, $ns skipped of $n steps (logs: $WORK/logs)"
	[ "$nf" = 0 ] || echo "  failed:  $(awk '$1 != 0 && $1 != 77 { printf "%s ", $2 }' "$WORK/results")"
	[ "$ns" = 0 ] || echo "  skipped: $(awk '$1 == 77 { printf "%s ", $2 }' "$WORK/results")"
	if [ "$nf" != 0 ] || { [ "$STRICT" = 1 ] && [ "$ns" != 0 ]; }; then
		return 1
	fi
	return 0
}

# fetch_source <name>: a pinned input of SOURCES.urls in kernel7/dl, verified
fetch_source() {
	url=$(awk -v n="$1" '$1 == n { print $2 }' "$K7/SOURCES.urls")
	[ -n "$url" ] || { echo "$1 is not in SOURCES.urls"; return 1; }
	mkdir -p "$K7/dl"
	if [ ! -s "$K7/dl/$1" ]; then
		curl -fL --retry 3 -o "$K7/dl/$1.tmp" "$url" && mv -f "$K7/dl/$1.tmp" "$K7/dl/$1" || return 1
	fi
	(cd "$K7/dl" && grep "  $1\$" "$K7/SOURCES.sha256" | sha256sum --strict -c -)
}

bootstrapped() {
	[ -x "$K7/toolchain/gcc-14.2.0-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-gcc" ] &&
		[ -x "$K7/toolchain/host/bin/bc" ] && [ -x "$K7/initramfs/alpine-root/bin/busybox" ] &&
		[ -d "$K7/src/linux-7.3.6" ]
}

clean_tree() {
	git -C "$REPO" symbolic-ref -q HEAD > /dev/null || { echo "HEAD is detached"; return 1; }
	st=$(git -C "$REPO" status --porcelain --untracked-files=normal)
	[ -z "$st" ] || { echo "the working tree is not clean:"; echo "$st"; return 1; }
	echo "clean at $(git -C "$REPO" rev-parse --short HEAD) on $(git -C "$REPO" symbolic-ref --short HEAD)"
}

replay() {
	fetch_source linux-7.3.6.tar.xz || return 1
	GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=gc.auto GIT_CONFIG_VALUE_0=0 GIT_CONFIG_KEY_1=maintenance.auto GIT_CONFIG_VALUE_1=false \
		"$K7/tools/apply_patches.sh" "$TMPDIR/replay/linux-7.3.6" || return 1
	rm -rf "$TMPDIR/replay"
}

# published_accepts <deb dir>: the live signed repository, fetched anew,
# verifies and accepts these packages as an upgrade (the publish job's gate)
published_accepts() {
	kr=$K7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp
	url=$(sed -n 's/^URIs: *//p' "$K7/deb-kernel/solis-archive-keyring/etc/apt/sources.list.d/solis.sources")
	rm -rf "$TMPDIR/published"
	python3 -I "$K7/deb-kernel/make-apt-repo.py" fetch --url "$url" --keyring "$kr" --out "$TMPDIR/published" || return 1
	python3 -I "$K7/deb-kernel/make-apt-repo.py" check-upgrade --repo "$TMPDIR/published" --keyring "$kr" "$1"/*.deb
}

# release_tag_free <rev>: no GitHub Release r<rev> yet
release_tag_free() {
	command -v gh > /dev/null && gh auth status > /dev/null 2>&1 || { echo "SKIP gh is not installed or not logged in"; return 77; }
	if gh release view "r$1" > /dev/null 2>&1; then
		echo "GitHub Release r$1 exists already: bump SOLIS_REV in kernel7/deb-kernel/pins.env"
		return 1
	fi
	echo "no GitHub Release r$1 yet"
}

# solis_guard: test-solis-guard.sh in /var/tmp: its unix socket paths must
# stay under 108 bytes, and /tmp may be a small tmpfs
solis_guard() {
	TMPDIR=/var/tmp "$K7/tools/test-solis-guard.sh"
}

fast() {
	step lint-shellcheck "$HERE/lint.sh" shellcheck
	step lint-sh "$HERE/lint.sh" sh
	step lint-dash "$HERE/lint.sh" dash
	step lint-ash "$HERE/lint.sh" ash
	step lint-python "$HERE/lint.sh" python
	step lint-perl "$HERE/lint.sh" perl
	step lint-config "$HERE/lint.sh" config
	step privacy python3 -I "$HERE/privacy-scan.py"
	step patches "$HERE/check-patches.sh"
	step ci-selftest "$HERE/test-ci.sh"
	step installer "$K7/debian/test-install-release.sh"
}

offline_builds() {
	if ! bootstrapped; then
		must step bootstrap "$K7/tools/bootstrap.sh"
	fi
	must step kernel "$K7/build.sh"
	must step debs "$K7/deb-kernel/build-deb.sh" --source local --out "$WORK/deb"
	must step debian-image "$K7/debian/build.sh"
	must step release-image "$K7/debian/build-release.sh" --deb-dir "$WORK/deb" --out "$WORK/release"
}

# offline_suites <online 0|1>
offline_suites() {
	if [ "$1" = 1 ]; then off=0; else off=1; fi
	step solis-guard solis_guard
	step deb-kernel env SOLIS_OFFLINE_ONLY=$off "$K7/deb-kernel/test-deb-kernel.sh"
	step verify-debian-image "$K7/debian/verify.sh"
	step verify-release-image "$K7/debian/verify.sh" --release "$WORK/release" --allow-unsigned
	step migrate "$K7/debian/test-migrate.sh"
	step release-repro "$K7/debian/test-release.sh" "$WORK/deb"
	boot=$(sed -n 's/^BOOT_IMG=//p' "$WORK/release/RELEASE_META")
	step installer-release env SOLIS_TEST_BOOT_IMG="$WORK/release/$boot" "$K7/debian/test-install-release.sh"
}

echo "$TIER: $(git -C "$REPO" rev-parse --short HEAD 2>/dev/null)$(git -C "$REPO" diff --quiet HEAD 2>/dev/null || echo ' (modified)'), work $WORK"
case "$TIER" in
fast)
	fast
	;;
replay)
	step replay replay
	;;
packages)
	debs=${1:-$K7/out/deb}
	step deb-packages env SOLIS_OFFLINE_ONLY=1 "$K7/deb-kernel/test-deb-kernel.sh" --debs "$debs"
	;;
offline)
	offline_builds
	offline_suites 0
	;;
qemu)
	[ $# -gt 0 ] || set -- fallback rescue debian wifi bt charger flash autoapply slow direct
	if ! bootstrapped; then
		must step bootstrap "$K7/tools/bootstrap.sh"
	fi
	must step kernel "$K7/build.sh"
	must step debs "$K7/deb-kernel/build-deb.sh" --source local
	must step debian-image "$K7/debian/build.sh"
	must step qemu-helper "$K7/debian/qemu/helper.sh"
	must step qemu-kernel "$K7/debian/qemu/build-kernel.sh"
	mkdir -p "$TMPDIR/qemu"
	cards() { python3 -B "$K7/debian/qemu/test.py" cards "$@"; }
	if [ "${SOLIS_QEMU_PRUNE:-0}" != 1 ]; then
		# shellcheck disable=SC2046
		must step qemu-cards "$K7/debian/qemu/mkdisk.sh" $(cards "$@")
	fi
	for g in "$@"; do
		if [ "${SOLIS_QEMU_PRUNE:-0}" = 1 ]; then
			# shellcheck disable=SC2046
			step "qemu-cards-$g" "$K7/debian/qemu/mkdisk.sh" $(cards "$g") || continue
		fi
		step "qemu-$g" env SOLIS_QEMU_WORK="$TMPDIR/qemu" python3 -B "$K7/debian/qemu/test.py" "$g"
		if [ "${SOLIS_QEMU_PRUNE:-0}" = 1 ]; then
			for c in $(cards "$g"); do
				rm -f "$K7/out/debian/qemu/emmc-$c.img"
			done
		fi
	done
	;;
gate)
	STRICT=1
	must step clean-tree clean_tree
	offline_builds
	fast
	step replay replay
	offline_suites 1
	rev=$(sed -n 's/^SOLIS_REV=//p' "$K7/deb-kernel/pins.env")
	src=$(sed -n 's/^SOLIS_RELEASE_SOURCE=//p' "$K7/deb-kernel/pins.env")
	must step release-debs "$K7/deb-kernel/build-deb.sh" --source "$src" --out "$WORK/release-deb"
	step release-packages env SOLIS_OFFLINE_ONLY=1 "$K7/deb-kernel/test-deb-kernel.sh" --debs "$WORK/release-deb"
	if step release-candidate "$K7/debian/build-release.sh" --deb-dir "$WORK/release-deb" --out "$WORK/release-candidate"; then
		step verify-release-candidate "$K7/debian/verify.sh" --release "$WORK/release-candidate" --allow-unsigned
	fi
	step published-accepts published_accepts "$WORK/release-deb"
	step release-tag-free release_tag_free "$rev"
	;;
esac
summary
