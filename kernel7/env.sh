# Source me:  K7=/path/to/kernel7 . "$K7/env.sh"   (or ". kernel7/env.sh" in bash)
# Self-contained reproducible build environment for the Solis Lite mainline port.
if [ -z "${K7:-}" ]; then
	if [ -n "${BASH_SOURCE:-}" ]; then
		K7="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
	else
		echo "set K7 to the kernel7 directory before sourcing env.sh" >&2
		return 1 2>/dev/null || exit 1
	fi
fi
export K7
umask 022
export LC_ALL=C TZ=UTC
export PATH="$K7/toolchain/host/bin:$K7/toolchain/gcc-14.2.0-nolibc/arm-linux-gnueabi/bin:$K7/toolchain/gcc-14.2.0-nolibc/aarch64-linux/bin:$PATH"
export KSRC="$K7/src/linux-7.3.6"
export KOUT="$K7/out/build-arm"
export ARCH=arm
export CROSS_COMPILE=arm-linux-gnueabi-

# Reproducible builds: fixed timestamp, builder identity, and empty LOCALVERSION
# (prevents setlocalversion from appending "+" in a git checkout).
export KBUILD_BUILD_TIMESTAMP="2026-11-24 00:00:00 UTC"
export KBUILD_BUILD_USER=solis
export KBUILD_BUILD_HOST=port
export KBUILD_BUILD_VERSION=1
export SOURCE_DATE_EPOCH=1795478400
export LOCALVERSION=

# Hide host-only tools (pahole/rustc/bindgen) that Kconfig probes and IKCONFIG embeds.
export KARGS="PAHOLE=/nonexistent/pahole RUSTC=/nonexistent/rustc BINDGEN=/nonexistent/bindgen"
