# Source me:  . wifi7/env.sh
# Isolated build environment for the Solis Wi-Fi (MT6625LN / CONSYS) port.
W7="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export W7
K7="$(cd "$W7/.." && pwd)/kernel7"   # toolchain only; nothing else is read from there
export PATH="$K7/toolchain/host/bin:$K7/toolchain/gcc-14.2.0-nolibc/arm-linux-gnueabi/bin:$PATH"
export KSRC="$W7/src/linux-7.3.6"
export KOUT="$W7/out/build-arm"
export ARCH=arm
export CROSS_COMPILE=arm-linux-gnueabi-

export KBUILD_BUILD_TIMESTAMP="2026-11-24 00:00:00 UTC"
export KBUILD_BUILD_USER=solis
export KBUILD_BUILD_HOST=port
export KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH=1795478400
# LOCALVERSION set but empty: suppresses the "+" suffix that scripts/setlocalversion would append, so the
# release string is exactly 7.3.6-solis-wifi7 (CONFIG_LOCALVERSION from solis_wifi.config) in the development
# tree, in the from-pristine verification tree and in a tarball build alike.
export LOCALVERSION=
