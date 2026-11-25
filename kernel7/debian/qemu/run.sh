#!/bin/sh
# run.sh <card-image> [qemu options...]
# Boot the test kernel (out/build-virt) with the stage 3 initramfs under
# qemu-system-arm -M virt, the card image as an SD card on a PCI SDHCI
# controller (-> /dev/mmcblk0).  Console on stdio.  The machine exits instead
# of rebooting, so "reboot" in the guest ends the run.
here=$(cd "$(dirname "$0")" && pwd)
k7=$(cd "$here/../.." && pwd)
img=$1
shift
# SOLIS_SERIAL_SOCK=path: a second serial port (a 16550 on PCI -> ttyS0, where
# the rescue system keeps a root shell) connected to that unix socket
if [ -n "$SOLIS_SERIAL_SOCK" ]; then
	set -- -chardev "socket,id=ser1,path=$SOLIS_SERIAL_SOCK,server=on,wait=off" -device pci-serial,chardev=ser1 "$@"
fi
exec "$here/h" qemu-system-arm -M virt,highmem=off -cpu cortex-a15 -smp 4 -m 1024 \
	-nographic -no-reboot -rtc base=utc -nic none \
	-kernel "$k7/out/build-virt/arch/arm/boot/zImage" \
	-initrd "${SOLIS_INITRD:-$k7/out/initramfs_debian.cpio.gz}" \
	-device sdhci-pci -drive "if=none,id=card,format=raw,file=$img" -device sd-card,drive=card \
	"$@"
