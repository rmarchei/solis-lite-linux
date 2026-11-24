# Source me:  . kernel7/env.sh
# Self-contained build environment for the Solis Lite mainline port.
K7="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export K7
export PATH="$K7/toolchain/host/bin:$K7/toolchain/gcc-14.2.0-nolibc/arm-linux-gnueabi/bin:$K7/toolchain/gcc-14.2.0-nolibc/aarch64-linux/bin:$PATH"
export KSRC="$K7/src/linux-7.3.6"
export KOUT="$K7/out/build-arm"
export ARCH=arm
export CROSS_COMPILE=arm-linux-gnueabi-

# Reproducible builds: fixed timestamp and builder identity (this also keeps the
# local user and host name out of the kernel banner).
export KBUILD_BUILD_TIMESTAMP="2026-11-24 00:00:00 UTC"
export KBUILD_BUILD_USER=solis
export KBUILD_BUILD_HOST=port
export KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH=1795478400
