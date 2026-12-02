#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Release procedure: dispatch .github/workflows/build-deb-kernel.yml for a
# release, follow the run, then verify what it published.
#
#   release.sh [--rev N] [--tag TAG] [--prerelease] [--no-pages] [--yes]
#   release.sh --verify TAG
#
# The dispatch needs a clean main that is exactly origin/main, a logged-in gh,
# and no GitHub Release TAG yet (default r<rev>; rev defaults to SOLIS_REV in
# kernel7/deb-kernel/pins.env).  Without --yes it only prints the dispatch.
# It publishes the signed GitHub Release and, unless --no-pages, the apt
# repository on GitHub Pages.  --verify downloads the release's assets and
# runs debian/verify.sh --release on them (checksums, signature, boot image,
# the image's tree, as this tree expects it: run it from the commit the release
# was built from), then fetches the apt repository anew and checks that it
# verifies against the archive key and serves solis-system of that revision.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
K7=$REPO/kernel7
WF=build-deb-kernel.yml
REV=$(sed -n 's/^SOLIS_REV=//p' "$K7/deb-kernel/pins.env")
TAG=""
PRERELEASE=false
PAGES=true
YES=0
VERIFY=""

usage() {
	sed -n '3,18p' "$0" >&2
	exit 2
}

while [ $# -gt 0 ]; do
	case "$1" in
	--rev) [ $# -ge 2 ] || usage; REV=$2; shift 2 ;;
	--tag) [ $# -ge 2 ] || usage; TAG=$2; shift 2 ;;
	--prerelease) PRERELEASE=true; shift ;;
	--no-pages) PAGES=false; shift ;;
	--yes) YES=1; shift ;;
	--verify) [ $# -ge 2 ] || usage; VERIFY=$2; shift 2 ;;
	*) usage ;;
	esac
done
case "$REV" in [1-9] | [1-9][0-9] | [1-9][0-9][0-9]) ;; *) echo "invalid --rev $REV" >&2; exit 2 ;; esac
TAG=${TAG:-r$REV}

die() {
	echo "release: $*" >&2
	exit 1
}

command -v gh > /dev/null || die "gh is not installed"
gh auth status > /dev/null 2>&1 || die "gh is not logged in (gh auth login)"

verify() {
	W=$(mktemp -d "$REPO/out/ci/release-$1.XXXXXX")
	echo "== downloading the assets of $1 into $W"
	gh release download "$1" -D "$W/assets" || die "cannot download release $1"
	echo "== debian/verify.sh --release"
	TMPDIR=$W "$K7/debian/verify.sh" --release "$W/assets" || die "the published release $1 does not verify"
	echo "== the published apt repository"
	rev=""
	for z in "$W"/assets/solis-debian-13-armhf-r*.img.zst; do
		rev=${z##*/solis-debian-13-armhf-r}
		rev=${rev%.img.zst}
	done
	url=$(sed -n 's/^URIs: *//p' "$K7/deb-kernel/solis-archive-keyring/etc/apt/sources.list.d/solis.sources")
	python3 -I "$K7/deb-kernel/make-apt-repo.py" fetch --url "$url" --out "$W/published" \
		--keyring "$K7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp" ||
		die "the published repository does not verify"
	[ -f "$W/published/pool/main/solis-system_1.0-solis${rev}_armhf.deb" ] ||
		die "the published repository does not serve solis-system 1.0-solis$rev: $(cd "$W/published/pool/main" && echo *)"
	echo "ok: release $1 and the apt repository (solis-system 1.0-solis$rev) verify"
	rm -rf "$W"
}

if [ -n "$VERIFY" ]; then
	verify "$VERIFY"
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

set -- gh workflow run "$WF" --ref main -f source=debian-backports -f "rev=$REV" -f "release_tag=$TAG" \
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
verify "$TAG"
