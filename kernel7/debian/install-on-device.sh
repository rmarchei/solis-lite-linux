#!/bin/sh
# install-on-device.sh [--raw]
# Push out/debian/debian.img to the device and install it as /data/debian.img
# with android/install-debian.sh (staged, verified, renamed).  The device has
# to be running the rooted stock Android, reachable through ../../solis_adb.py.
#   --raw   push the 3 GiB image itself instead of the .gz (if Android has no gzip)
#
# NOT RUN BY ITS AUTHOR: written while the device was off limits.  The part
# that runs on the device (android/install-debian.sh) was tested against a
# directory standing in for /data; this wrapper was not.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=${SOLIS_DEBIAN_OUT:-$(cd "$here/.." && pwd)/out/debian}
adb=${SOLIS_ADB:-$(cd "$here/../.." && pwd)/solis_adb.py}
img=$out/debian.img
sha=$(cut -d' ' -f1 "$out/debian.img.sha256")
bytes=$(stat -c %s "$img")
[ $((bytes % 4096)) = 0 ] || { echo "odd image size $bytes" >&2; exit 1; }
if [ "$1" = --raw ]; then
	src=$img
	remote=/data/local/tmp/debian.img
else
	src=$out/debian.img.gz
	remote=/data/local/tmp/debian.img.gz
fi
echo "image $img: $bytes bytes, sha256 $sha"
ext_bin=$(cd "$here/.." && pwd)/out/solis-check-extents
[ -x "$ext_bin" ] || { echo "missing $ext_bin: run kernel7/build.sh first" >&2; exit 1; }
"$adb" --timeout 120 push "$here/android/install-debian.sh" /data/local/tmp/install-debian.sh 755
"$adb" --timeout 120 push "$ext_bin" /data/local/tmp/solis-check-extents 755
"$adb" --timeout 600 push "$src" "$remote" 644
"$adb" --timeout 900 shell "sh /data/local/tmp/install-debian.sh $remote $sha $bytes $((bytes / 1024)) $((bytes / 512)) /data/local/tmp/solis-check-extents"
status=$("$adb" --timeout 60 shell "cat /data/local/tmp/install-debian.status 2>/dev/null" | tr -d '\r')
[ "$status" = "OK $sha $bytes" ] || { echo "install-on-device: durable status did not confirm OK ('$status')" >&2; exit 1; }
final_sha=$("$adb" --timeout 600 shell "sha256sum /data/debian.img" | awk '{print $1}' | tr -d '\r')
[ "$final_sha" = "$sha" ] || { echo "install-on-device: post-rename sha256 mismatch ('$final_sha' != '$sha')" >&2; exit 1; }
"$adb" --timeout 60 shell "rm -f $remote /data/local/tmp/install-debian.sh /data/local/tmp/solis-check-extents /data/local/tmp/install-debian.status"
echo "Verified /data/debian.img on device: $bytes bytes, sha256 $final_sha"
echo
echo "To start it: put boot_mainline7_debian.img into the recovery partition as before, then"
echo "  $adb shell 'setprop sys.powerctl reboot,recovery'"
echo "(that reboot goes through Android's init, which unmounts /data; stage 3 refuses a /data that was not unmounted cleanly)"
