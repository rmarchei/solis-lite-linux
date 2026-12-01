#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# One-time host setup for Skyroam Solis Lite (MT6739) flashing tools (Linux & macOS).
# Clones pinned mtkclient into ./mtkclient and installs its Python dependencies
# into an isolated ./venv. Called automatically by ./backup.sh and ./install.sh
# on first run, or can be run directly anytime.
set -eu

REPO_DIR=$(cd "$(dirname "$0")" && pwd)
PYTHON=${PYTHON:-python3}
VENV=${VENV:-"$REPO_DIR/venv"}
MTK_DIR=${MTK_DIR:-"$REPO_DIR/mtkclient"}
MTK_REPO=${MTK_REPO:-https://github.com/bkerler/mtkclient.git}
MTK_COMMIT=${MTK_COMMIT:-a1e1b4d8c68e}
HOST_OS=$(uname -s)

missing=""
for cmd in "$PYTHON" git; do
	command -v "$cmd" >/dev/null 2>&1 || missing="$missing $cmd"
done
if [ -n "$missing" ]; then
	printf 'setup.sh: ERROR: missing required host tools:%s\n\n' "$missing" >&2
	printf 'Install them first:\n' >&2
	printf '  macOS (Homebrew):  brew install python3 git curl gnupg zstd libusb\n' >&2
	printf '  Debian / Ubuntu:   sudo apt install python3 python3-venv git curl gpgv zstd libusb-1.0-0\n' >&2
	printf '  Fedora:            sudo dnf install python3 git curl gnupg2 zstd libusb1\n' >&2
	printf '  Arch / Omarchy:    sudo pacman -S python git curl gnupg zstd libusb\n' >&2
	exit 1
fi

if [ ! -d "$MTK_DIR/.git" ]; then
	printf '==> Cloning pinned mtkclient (%s) into %s...\n' "$MTK_COMMIT" "$MTK_DIR"
	git clone "$MTK_REPO" "$MTK_DIR"
	git -C "$MTK_DIR" checkout "$MTK_COMMIT"
else
	cur=$(git -C "$MTK_DIR" rev-parse --short=12 HEAD 2>/dev/null || true)
	if [ "$cur" != "$MTK_COMMIT" ]; then
		printf '==> Updating %s from %s to pinned commit %s...\n' "$MTK_DIR" "${cur:-unknown}" "$MTK_COMMIT"
		git -C "$MTK_DIR" fetch --quiet origin || true
		git -C "$MTK_DIR" checkout "$MTK_COMMIT" || {
			printf 'setup.sh: ERROR: could not check out pinned mtkclient %s in %s (dirty working tree?)\n' "$MTK_COMMIT" "$MTK_DIR" >&2
			exit 1
		}
	else
		printf '==> Using pinned %s (%s)\n' "$MTK_DIR" "$cur"
	fi
fi

if [ ! -x "$VENV/bin/python" ]; then
	printf '==> Creating Python virtual environment in %s...\n' "$VENV"
	"$PYTHON" -m venv "$VENV" || {
		printf 'setup.sh: ERROR: failed to create venv. On Debian/Ubuntu install: sudo apt install python3-venv\n' >&2
		exit 1
	}
fi

if ! "$VENV/bin/python" -c '
import usb.core, colorama, serial
try:
    import Cryptodome
except ImportError:
    import Crypto
' >/dev/null 2>&1; then
	printf '==> Installing mtkclient Python dependencies into %s...\n' "$VENV"
	"$VENV/bin/pip" install --upgrade pip >/dev/null
	"$VENV/bin/pip" install -r "$MTK_DIR/requirements.txt"
fi

"$VENV/bin/python" -c '
import usb.core, colorama, serial
try:
    import Cryptodome
except ImportError:
    import Crypto
' >/dev/null 2>&1 || {
	printf 'setup.sh: ERROR: Python USB/crypto modules failed to import in %s.\n' "$VENV" >&2
	printf 'Ensure libusb is installed (macOS: brew install libusb; Debian/Ubuntu: libusb-1.0-0; Fedora: libusb1; Arch/Omarchy: libusb).\n' >&2
	exit 1
}

if [ "$HOST_OS" = "Darwin" ]; then
	printf '==> Host tools ready (macOS; ensure Homebrew libusb is installed).\n'
else
	printf '==> Host tools ready (Linux).\n'
fi
