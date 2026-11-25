#!/bin/sh
# Build the test kernel for qemu -M virt: config/solis.fragment plus
# virt.fragment, same source tree and patches, separate output directory.
set -e
here=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$here/../.." && pwd)
. "$K7/env.sh"
V="$K7/out/build-virt"
mkdir -p "$V"
cat "$K7/config/solis.fragment" "$here/virt.fragment" > "$V/all.fragment"
make -s -C "$KSRC" O="$V" $KARGS KCONFIG_ALLCONFIG="$V/all.fragment" allnoconfig 2>&1 | grep -v "override: reassigning" || true
for o in ARCH_VIRT SERIAL_AMBA_PL011_CONSOLE PCI_HOST_GENERIC MMC_SDHCI_PCI USB_DUMMY_HCD SOFT_WATCHDOG SERIAL_8250_PCI; do
	grep -q "^CONFIG_$o=y" "$V/.config" || { echo "NOT APPLIED: $o"; exit 1; }
done
make -s -C "$KSRC" O="$V" $KARGS -j"$(nproc)" zImage
ls -la "$V/arch/arm/boot/zImage"
