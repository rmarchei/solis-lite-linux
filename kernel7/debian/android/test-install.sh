#!/bin/sh
# Exercise install-debian.sh against a directory standing in for /data
# (SOLIS_DATA_DIR).  The shell is whatever "sh" is here, not Android's mksh, and
# the tools are the host's, not toybox - this tests the script's logic.
here=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
D=$T/data
mkdir -p "$D" "$T/bin"
fail=0
ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }
run() { SOLIS_DATA_DIR=$D PATH=$EXTRA$PATH sh "$here/install-debian.sh" "$@" > "$T/out" 2>&1; }

# a small "image": 6 MiB of data followed by 2 MiB of zeros
{ head -c 6291456 /dev/urandom; head -c 2097152 /dev/zero; } > "$T/img"
gzip -9 -n -c "$T/img" > "$T/img.gz"
sha=$(sha256sum "$T/img" | cut -d' ' -f1)
bytes=$(stat -c %s "$T/img")
kb=$((bytes / 1024))
blk=$((bytes / 512))
fake_root() { printf '#!/bin/sh\nif [ "$1" = -u ]; then echo 0; else exec /usr/bin/id "$@"; fi\n' > "$T/bin/id"; chmod +x "$T/bin/id"; }
fake_root
printf '#!/bin/sh\nexit 0\n' > "$T/bin/chown"
chmod +x "$T/bin/chown"
EXTRA=$T/bin:

run "$T/img.gz" "$sha" "$bytes" "$kb" "$blk" && [ "$(sha256sum "$D/debian.img" | cut -d' ' -f1)" = "$sha" ] && [ ! -e "$D/.debian.img.tmp" ] &&
	ok "install from .gz: verified, renamed, no staged file left" || bad "install from .gz: $(tail -n1 "$T/out")"
[ "$(stat -c %a "$D/debian.img")" = 600 ] && ok "mode 600" || bad "mode"
[ $(($(stat -c %b "$D/debian.img") * 512)) -ge "$bytes" ] && ok "installed file is fully allocated (zeros written, no holes)" || bad "installed file has holes"
run "$T/img" "$sha" "$bytes" "$kb" "$blk" && ok "install from the raw image (replacing the existing one)" || bad "raw install: $(tail -n1 "$T/out")"

before=$(sha256sum "$D/debian.img")
head -c "$bytes" /dev/urandom > "$T/other"
run "$T/other" "$sha" "$bytes" "$kb" "$blk"
[ $? != 0 ] && grep -q "sha256 of the staged file" "$T/out" && [ "$(sha256sum "$D/debian.img")" = "$before" ] && [ ! -e "$D/.debian.img.tmp" ] &&
	ok "wrong content: refused, existing image untouched, staged file removed" || bad "wrong content: $(tail -n1 "$T/out")"
head -c 4096 "$T/img" > "$T/short"
run "$T/short" "$sha" "$bytes" "$kb" "$blk"
[ $? != 0 ] && grep -q "expected $bytes" "$T/out" && [ "$(sha256sum "$D/debian.img")" = "$before" ] &&
	ok "truncated source: refused, existing image untouched" || bad "truncated source: $(tail -n1 "$T/out")"
run "$T/img.gz" "$sha" "$bytes" "$kb" "$((blk + 16))"
[ $? != 0 ] && grep -q "not fully allocated" "$T/out" && [ ! -e "$D/.debian.img.tmp" ] &&
	ok "allocation short of the expected blocks (a file with holes): refused" || bad "sparse: $(tail -n1 "$T/out")"
printf '#!/bin/sh\necho "Filesystem 1K-blocks Used Available Use%% Mounted on"\necho "/dev/x 5644268 5600000 %s 99%% /data"\n' "$((kb + 1000))" > "$T/bin/df"
chmod +x "$T/bin/df"
run "$T/img.gz" "$sha" "$bytes" "$kb" "$blk"
[ $? != 0 ] && grep -q "KiB free" "$T/out" && [ "$(sha256sum "$D/debian.img")" = "$before" ] &&
	ok "not enough free space: refused before anything is written" || bad "free space: $(tail -n1 "$T/out")"
rm -f "$T/bin/df"
printf '#!/bin/sh\nif [ "$1" = -u ]; then echo 2000; else exec /usr/bin/id "$@"; fi\n' > "$T/bin/id"
run "$T/img.gz" "$sha" "$bytes" "$kb" "$blk"
[ $? != 0 ] && grep -q "must run as root" "$T/out" && ok "not root: refused" || bad "not root: $(tail -n1 "$T/out")"
fake_root
run "$T/img.gz" "${sha}00" "$bytes" "$kb" "$blk"
[ $? != 0 ] && ok "malformed checksum argument: refused" || bad "malformed checksum accepted"
run "$T/img.gz" "$sha" "3221225472" "3145728" "6291456"
[ $? != 0 ] && [ "$(sha256sum "$D/debian.img")" = "$before" ] && ok "size arguments of the real image (3 GiB, beyond 32-bit shell arithmetic) are handled as text; mismatch refused" || bad "3 GiB arguments: $(tail -n1 "$T/out")"

[ "$fail" = 0 ] && echo "ALL INSTALLER CHECKS PASSED" || echo "SOME INSTALLER CHECKS FAILED"
exit $fail
