#!/bin/sh
# Export the canonical kernel7 base patch stack (0001-0049, v7.3.6-pristine..solis-base-r17a)
# plus wifi.series (148 Wi-Fi patches from ../wifi7/patches/ on top of solis-base-r17a)
# and SHA256SUMS + TREE_SHA deterministically.
set -eu
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"

P="$K7/patches"
W7P="$K7/../wifi7/patches"
G="git -C $KSRC"

BASE_REF=${1:-solis-base-r17a}
WIFI_REF=${2:-solis-wifi-r17a}

$G rev-parse --verify -q v7.3.6-pristine >/dev/null || { echo "missing tag v7.3.6-pristine in $KSRC" >&2; exit 1; }
$G rev-parse --verify -q "$BASE_REF" >/dev/null || { echo "missing ref $BASE_REF in $KSRC" >&2; exit 1; }
$G rev-parse --verify -q "$WIFI_REF" >/dev/null || { echo "missing ref $WIFI_REF in $KSRC" >&2; exit 1; }

mkdir -p "$P"
rm -f "$P"/0*.patch "$P/series" "$P/wifi.series" "$P/SHA256SUMS" "$P/TREE_SHA"

GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
$G -c core.abbrev=40 -c diff.algorithm=myers -c diff.context=3 -c diff.renames=false \
	format-patch -q --full-index --binary --zero-commit --no-signature -N \
	--no-stat --no-encode-email-headers --no-renames --filename-max-length=80 \
	-o "$P" "v7.3.6-pristine..$BASE_REF"

( cd "$P" && ls 0*.patch | LC_ALL=C sort > series )

# List the 143 non-base Wi-Fi patches from ../wifi7/patches/series in apply order
while IFS= read -r p; do
	case "$p" in
		0025-*|0026-*|0027-*|0028-*|0029-*|0152-*|0154-*|0156-*|0158-*|0159-*|0169-*|0170-*)
			continue ;;
	esac
	[ -f "$W7P/$p" ] || { echo "missing $W7P/$p" >&2; exit 1; }
	printf '../../wifi7/patches/%s\n' "$p"
done < "$W7P/series" > "$P/wifi.series"

cat > "$P/TREE_SHA" <<EOF
pristine $($G rev-parse 'v7.3.6-pristine^{tree}')
base     $($G rev-parse "${BASE_REF}^{tree}")
wifi     $($G rev-parse "${WIFI_REF}^{tree}")
EOF

( cd "$P" && sha256sum 0*.patch series wifi.series TREE_SHA > SHA256SUMS )
echo "exported $(wc -l < "$P/series") base patches + $(wc -l < "$P/wifi.series") wifi series entries to $P"
cat "$P/TREE_SHA"
