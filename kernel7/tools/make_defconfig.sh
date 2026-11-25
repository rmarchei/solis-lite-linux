#!/bin/sh
# Regenerate arch/arm/configs/solis_defconfig from config/solis.fragment
# (allnoconfig + fragment), then report any fragment option that did not stick.
set -e
K7=$(cd "$(dirname "$0")/.." && pwd)
. "$K7/env.sh"
mkdir -p "$KOUT"
make -s -C "$KSRC" O="$KOUT" $KARGS KCONFIG_ALLCONFIG="$K7/config/solis.fragment" allnoconfig
make -s -C "$KSRC" O="$KOUT" $KARGS savedefconfig
cp "$KOUT/defconfig" "$KSRC/arch/arm/configs/solis_defconfig"
missing=0
while IFS= read -r line; do
	case "$line" in
	CONFIG_*=n) opt=${line%%=*}; grep -q "^$opt=" "$KOUT/.config" && { echo "STILL SET: $line"; missing=1; } ;;
	CONFIG_*) grep -qxF "$line" "$KOUT/.config" || { echo "NOT APPLIED: $line"; missing=1; } ;;
	esac
done < "$K7/config/solis.fragment"
# Audit of dropped defaults.  Build the same fragment on top of alldefconfig and
# list every option that is y there but not in the real configuration.  Each of
# those must have been reviewed: it is either named in the fragment or listed in
# config/solis.defaults-off.  Anything else is reported.
ALLDEF="$K7/out/cfg-alldef"
mkdir -p "$ALLDEF"
make -s -C "$KSRC" O="$ALLDEF" $KARGS KCONFIG_ALLCONFIG="$K7/config/solis.fragment" alldefconfig
ys() { grep -E '^CONFIG_[A-Za-z0-9_]*=y$' "$1" | sed 's/^CONFIG_//; s/=y$//' | sort; }
ys "$ALLDEF/.config" > "$K7/out/.alldef.y"
ys "$KOUT/.config" > "$K7/out/.real.y"
comm -23 "$K7/out/.alldef.y" "$K7/out/.real.y" > "$K7/out/lost_defaults.txt"
grep -v '^#' "$K7/config/solis.defaults-off" | sed '/^$/d' | sort > "$K7/out/.allowed.off"
for sym in $(comm -23 "$K7/out/lost_defaults.txt" "$K7/out/.allowed.off"); do
	echo "DROPPED DEFAULT NOT REVIEWED: CONFIG_$sym"
	missing=1
done
echo "dropped defaults: $(wc -l < "$K7/out/lost_defaults.txt") (all reviewed unless reported above)"
echo "solis_defconfig written ($(wc -l < "$KSRC/arch/arm/configs/solis_defconfig") lines), mismatches: $missing"
