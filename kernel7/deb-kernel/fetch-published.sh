#!/bin/sh
# fetch-published.sh [--copy DIR]: the published signed APT repository (the
# URI in solis-archive-keyring's solis.sources) with its signed metadata,
# every file verified against the archive key, kept in out/published/.  A copy
# kept there is verified again (make-apt-repo.py verify) each time before it
# is used, and fetched anew if that fails: one run at a time (flock on
# out/.published.lock), the new copy verified whole before it takes the old
# one's place in one rename (exchanged, so out/published is always one whole
# verified copy).  With --copy, DIR (new) gets a copy of it made under the
# same lock and verified again, for a caller that reads several files of one
# copy.  SOLIS_PUBLISHED_FIXTURE=SRC uses that copy instead, verified the
# same way, and fetches nothing.  Prints the directory.  Used by the tests
# that upgrade the published 1.0-solis24 release (its packages pinned in
# published-1.0-solis24.sha256).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
KR=$HERE/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp
verify() {
	PYTHONDONTWRITEBYTECODE=1 python3 -I "$HERE/make-apt-repo.py" verify --repo "$1" --keyring "$KR" > /dev/null
}
copy=
case "$#:${1:-}" in
0:) ;;
2:--copy) copy=$2 ;;
*) sed -n '2,14p' "$0" >&2; exit 2 ;;
esac
if [ -n "$copy" ] && { [ -e "$copy" ] || [ -L "$copy" ]; }; then
	echo "fetch-published: $copy exists" >&2
	exit 1
fi
# give <src>: print it, or with --copy a verified copy of it
give() {
	if [ -z "$copy" ]; then
		echo "$1"
		return 0
	fi
	cp -r -- "$1" "$copy"
	verify "$copy" || { echo "fetch-published: the copy $copy does not verify" >&2; exit 1; }
	(cd "$copy" && pwd)
}
if [ -n "${SOLIS_PUBLISHED_FIXTURE:-}" ]; then
	D=$(cd "$SOLIS_PUBLISHED_FIXTURE" && pwd)
	verify "$D" || { echo "fetch-published: $D is not a verified copy of the published repository" >&2; exit 1; }
	give "$D"
	exit 0
fi
mkdir -p "$K7/out"
D=$K7/out/published
exec 9> "$K7/out/.published.lock"
flock 9
if [ -d "$D" ] && [ ! -L "$D" ] && verify "$D" 2>/dev/null; then
	give "$D"
	exit 0
fi
url=$(sed -n 's/^URIs: *//p' "$HERE/solis-archive-keyring/etc/apt/sources.list.d/solis.sources")
t=$(mktemp -d "$K7/out/.published.XXXXXX")
trap 'rm -rf "${t:?}"' EXIT
PYTHONDONTWRITEBYTECODE=1 python3 -I "$HERE/make-apt-repo.py" fetch --url "$url" --keyring "$KR" --out "$t/r" >&2
verify "$t/r" || { echo "fetch-published: the fetched copy does not verify" >&2; exit 1; }
if [ -e "$D" ] || [ -L "$D" ]; then
	python3 -I -c '
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
if libc.renameat2(-100, os.fsencode(sys.argv[1]), -100, os.fsencode(sys.argv[2]), 2) != 0:
    sys.exit("fetch-published: cannot exchange %s: %s" % (sys.argv[2], os.strerror(ctypes.get_errno())))
' "$t/r" "$D"
else
	mv -T -- "$t/r" "$D"
fi
give "$D"
