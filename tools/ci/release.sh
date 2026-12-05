#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Release procedure: dispatch .github/workflows/build-deb-kernel.yml for a
# release, follow the run, then verify what it published.
#
#   release.sh [--rev N] [--tag TAG] [--prerelease] [--no-pages] [--full] [--yes]
#   release.sh --verify TAG [--no-pages] [--full]
#
# The dispatch needs a clean main that is exactly origin/main, a logged-in gh,
# and no GitHub Release TAG yet (default r<rev>; rev defaults to SOLIS_REV in
# kernel7/deb-kernel/pins.env).  Without --yes it only prints the dispatch.
# It builds from SOLIS_RELEASE_SOURCE of pins.env (what make gate checks) and
# publishes the signed GitHub Release and, unless --no-pages, the apt
# repository on GitHub Pages; then it verifies both, and the repository must
# serve exactly this revision.  --verify downloads a release's assets and runs
# debian/verify.sh --release --no-unpack on them (signature, checksums, keyring
# match, and LK boot image check; pass --full to also decompress and unpack the
# ext4 rootfs under qemu-user, as CI already did before publishing); a tag r<N>
# must hold revision N.  Then it fetches the apt repository anew: it must verify
# against the archive key and serve this revision or, for an older release, a
# newer one (a warning); --no-pages leaves the repository out.  After a dispatch
# the release must hold --rev.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
K7=$REPO/kernel7
WF=build-deb-kernel.yml
REV=$(sed -n 's/^SOLIS_REV=//p' "$K7/deb-kernel/pins.env")
SOURCE=$(sed -n 's/^SOLIS_RELEASE_SOURCE=//p' "$K7/deb-kernel/pins.env")
TAG=""
PRERELEASE=false
PAGES=true
FULL=0
YES=0
VERIFY=""

usage() {
	sed -n '3,23p' "$0" >&2
	exit 2
}

while [ $# -gt 0 ]; do
	case "$1" in
	--rev) [ $# -ge 2 ] || usage; REV=$2; shift 2 ;;
	--tag) [ $# -ge 2 ] || usage; TAG=$2; shift 2 ;;
	--prerelease) PRERELEASE=true; shift ;;
	--no-pages) PAGES=false; shift ;;
	--full) FULL=1; shift ;;
	--yes) YES=1; shift ;;
	--verify) [ $# -ge 2 ] || usage; VERIFY=$2; shift 2 ;;
	*) usage ;;
	esac
done
case "$REV" in '' | 0* | *[!0-9]* | ???????*) echo "invalid --rev $REV" >&2; exit 2 ;; esac
TAG=${TAG:-r$REV}
if [ -z "$VERIFY" ]; then
	case "$TAG" in
	r*[!0-9]*) ;;
	r[0-9]*)
		[ "$TAG" = "r$REV" ] || { echo "release: canonical tag '$TAG' does not match --rev $REV" >&2; exit 2; }
		;;
	esac
fi

die() {
	echo "release: $*" >&2
	exit 1
}

command -v gh > /dev/null || die "gh is not installed"
gh auth status > /dev/null 2>&1 || die "gh is not logged in (gh auth login)"

# verify <tag> <pages: exact|newer-ok|skip> [<revision the assets must be>]
verify() {
	case "$1" in '' | -* | *[!A-Za-z0-9._+-]*) die "invalid release tag '$1'" ;; esac
	mkdir -p "$REPO/out/ci" || die "cannot create $REPO/out/ci"
	W=$(mktemp -d "$REPO/out/ci/release-$1.XXXXXX") || die "cannot create a work directory in $REPO/out/ci"
	echo "== downloading the assets of $1 into $W"
	gh release download "$1" -D "$W/assets" || die "cannot download release $1"
	if [ "$FULL" = 1 ]; then
		echo "== debian/verify.sh --release"
		TMPDIR=$W "$K7/debian/verify.sh" --release "$W/assets" || die "the published release $1 does not verify"
	else
		echo "== debian/verify.sh --release --no-unpack"
		TMPDIR=$W "$K7/debian/verify.sh" --release "$W/assets" --no-unpack || die "the published release $1 does not verify"
	fi
	rev=""
	for z in "$W"/assets/solis-debian-13-armhf-r*.img.zst; do
		[ -z "$rev" ] || die "$1 has two rootfs images"
		rev=${z##*/solis-debian-13-armhf-r}
		rev=${rev%.img.zst}
	done
	case "$rev" in '' | *[!0-9]*) die "$1 has no solis-debian-13-armhf-r<rev>.img.zst" ;; esac
	[ -z "${3:-}" ] || [ "$rev" = "$3" ] || die "release $1 holds r$rev, not r$3"
	if [ "$2" = skip ]; then
		echo "ok: release $1 (r$rev) verifies; the apt repository was not checked (--no-pages)"
		rm -rf "$W"
		return 0
	fi
	echo "== the published apt repository"
	url=$(sed -n 's/^URIs: *//p' "$K7/deb-kernel/solis-archive-keyring/etc/apt/sources.list.d/solis.sources")
	python3 -I "$K7/deb-kernel/make-apt-repo.py" fetch --url "$url" --out "$W/published" \
		--keyring "$K7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp" ||
		die "the published repository does not verify"
	newest=$(find "$W/published/pool/main" -maxdepth 1 -name 'solis-system_1.0-solis*_armhf.deb' |
		sed -n 's|.*/solis-system_1\.0-solis\([0-9]*\)_armhf\.deb$|\1|p' | sort -n | tail -n 1)
	if [ -f "$W/published/pool/main/solis-system_1.0-solis${rev}_armhf.deb" ] && { [ "$2" != exact ] || [ "$newest" = "$rev" ]; }; then
		echo "ok: release $1 and the apt repository (solis-system 1.0-solis$rev) verify"
	elif [ "$2" = newer-ok ] && [ -n "$newest" ] && [ "$newest" -gt "$rev" ]; then
		echo "warning: the apt repository has moved on to r$newest and no longer serves r$rev (an older release)"
		echo "ok: release $1 verifies; the apt repository verifies and serves r$newest"
	else
		die "the published repository does not serve r$rev${newest:+ (it serves r$newest)}"
	fi
	rm -rf "$W"
}

if [ -n "$VERIFY" ]; then
	case "$VERIFY" in
	r*[!0-9]*) want="" ;;
	r[0-9]*)
		case "${VERIFY#r}" in
		0* | ???????*) die "invalid canonical release tag '$VERIFY'" ;;
		*) want=${VERIFY#r} ;;
		esac
		;;
	*) want="" ;;
	esac
	if [ "$PAGES" = true ]; then verify "$VERIFY" newer-ok "$want"; else verify "$VERIFY" skip "$want"; fi
	exit 0
fi

cd "$REPO"
branch=$(git symbolic-ref --short -q HEAD || true)
[ "$branch" = main ] || die "not on main (on ${branch:-a detached HEAD})"
[ -z "$(git status --porcelain)" ] || die "the working tree is not clean"
head=$(git rev-parse HEAD)
remote=$(git ls-remote origin refs/heads/main | cut -f1)
[ "$head" = "$remote" ] || die "HEAD $head is not origin/main ${remote:-?}: push first"
if gh release view "$TAG" > /dev/null 2>&1; then
	die "GitHub Release $TAG exists already: bump SOLIS_REV in kernel7/deb-kernel/pins.env or pass another --tag"
fi

set -- gh workflow run "$WF" --ref main -f "source=$SOURCE" -f "rev=$REV" -f "release_tag=$TAG" \
	-f build_images=true -f publish_release=true -f "publish_pages=$PAGES" -f "prerelease=$PRERELEASE"
echo "release $TAG (rev $REV) of $(git log -1 --format='%h %s')"
echo "  $*"
if [ "$YES" != 1 ]; then
	echo "dry run: pass --yes to dispatch it"
	exit 0
fi
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
"$@"
run=""
i=0
while [ -z "$run" ] && [ $i -lt 30 ]; do
	sleep 5
	run=$(gh run list --workflow "$WF" --branch main --event workflow_dispatch --limit 10 \
		--json databaseId,headSha,createdAt \
		--jq ".[] | select(.headSha == \"$head\" and .createdAt >= \"$since\") | .databaseId" | head -n 1)
	i=$((i + 1))
done
[ -n "$run" ] || die "the dispatched run did not show up: gh run list --workflow $WF"
echo "run $run: $(gh run view "$run" --json url --jq .url)"
gh run watch "$run" --exit-status || die "run $run failed"
if [ "$PAGES" = true ]; then verify "$TAG" exact "$REV"; else verify "$TAG" skip "$REV"; fi
