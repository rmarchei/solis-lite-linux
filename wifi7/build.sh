#!/bin/bash
# Build the Solis Wi-Fi kernel (zImage, dtbs, modules) into $KOUT.
#   ./build.sh          configure if needed (solis_defconfig + solis_wifi.config), build, collect outputs
#   ./build.sh clean    remove $KOUT first (full from-scratch build)
#   ./build.sh config   only (re)configure
# Log: $W7/logs/final-build.log (overwritten); the last line is "exit status: N".
# Exits non-zero on any configure/build/collect error.
set -u -o pipefail
. "$(dirname "$(readlink -f "$0")")/env.sh"
JOBS=${JOBS:-6}
LOG="$W7/logs/final-build.log"
mode=${1:-build}
case "$mode" in build|clean|config) ;; *) echo "usage: $0 [clean|config]" >&2; exit 2;; esac
mkdir -p "$W7/logs"

run() {
	set -e
	if [ "$mode" = clean ]; then
		echo "== rm -rf $KOUT"
		rm -rf "$KOUT"
	fi
	mkdir -p "$KOUT"
	if [ "$mode" = config ] || [ "$mode" = clean ] || [ ! -f "$KOUT/.config" ] ||
	   [ "$KSRC/arch/arm/configs/solis_wifi.config" -nt "$KOUT/.config" ] ||
	   [ "$KSRC/arch/arm/configs/solis_defconfig" -nt "$KOUT/.config" ]; then
		echo "== configure: make solis_defconfig solis_wifi.config"
		make -C "$KSRC" O="$KOUT" solis_defconfig solis_wifi.config
		make -C "$KSRC" O="$KOUT" olddefconfig
	fi
	if [ "$mode" != config ]; then
		echo "== build: make -j$JOBS zImage dtbs modules"
		make -C "$KSRC" O="$KOUT" -j"$JOBS" zImage dtbs modules
	fi
}

( run ) 2>&1 | tee "$LOG"
rc=${PIPESTATUS[0]}
echo "exit status: $rc" >> "$LOG"
echo "exit status: $rc"
[ "$rc" -eq 0 ] || exit "$rc"
[ "$mode" = config ] && exit 0
"$W7/tools/collect-outputs.sh" || exit $?
