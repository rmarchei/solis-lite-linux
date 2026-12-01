# SPDX-License-Identifier: GPL-2.0-only
# Skyroam Solis Lite (MT6739) Linux helper targets (Linux & macOS).

PYTHON ?= python3
VENV ?= ./venv
MTK_DIR ?= ./mtkclient
MTK_REPO ?= https://github.com/bkerler/mtkclient.git
MTK_COMMIT ?= a1e1b4d8c68e

.DEFAULT_GOAL := help
.PHONY: help setup backup install restore test

help:
	@printf 'Skyroam Solis Lite Linux - Quick Commands\n\n'
	@printf '  make setup      Clone pinned mtkclient and create ./venv (one-time)\n'
	@printf '  make backup     Full stock eMMC backup (incl. userdata) + bootloader unlock\n'
	@printf '  make install    Download, GPG-verify, and flash Debian 13 (interactive options)\n'
	@printf '  make restore    Restore verified stock backup from ./dump\n'
	@printf '  make test       Run offline installer and backup verification tests\n\n'
	@printf 'Tip: ./install.sh --help and ./backup.sh --help show all CLI flags.\n'

setup:
	@set -eu; \
	OS=$$(uname -s); \
	missing=""; \
	for cmd in $(PYTHON) git curl gpgv zstd; do \
		command -v "$$cmd" >/dev/null 2>&1 || missing="$$missing $$cmd"; \
	done; \
	if [ -n "$$missing" ]; then \
		printf 'Missing required host tools:%s\n\n' "$$missing" >&2; \
		printf 'Install them first:\n' >&2; \
		printf '  macOS (Homebrew):  brew install python3 git curl gnupg zstd libusb\n' >&2; \
		printf '  Debian / Ubuntu:   sudo apt install python3 python3-venv git curl gpgv zstd libusb-1.0-0\n' >&2; \
		printf '  Fedora:            sudo dnf install python3 git curl gnupg2 zstd libusb1\n' >&2; \
		printf '  Arch / Omarchy:    sudo pacman -S python git curl gnupg zstd libusb\n' >&2; \
		exit 1; \
	fi; \
	if [ ! -d "$(MTK_DIR)/.git" ]; then \
		printf '== Cloning pinned mtkclient (%s) into %s...\n' "$(MTK_COMMIT)" "$(MTK_DIR)"; \
		git clone "$(MTK_REPO)" "$(MTK_DIR)"; \
		git -C "$(MTK_DIR)" checkout "$(MTK_COMMIT)"; \
	else \
		cur=$$(git -C "$(MTK_DIR)" rev-parse --short=12 HEAD 2>/dev/null || true); \
		if [ "$$cur" != "$(MTK_COMMIT)" ]; then \
			printf '== Updating %s from %s to pinned commit %s...\n' "$(MTK_DIR)" "$${cur:-unknown}" "$(MTK_COMMIT)"; \
			git -C "$(MTK_DIR)" fetch --quiet origin || true; \
			git -C "$(MTK_DIR)" checkout "$(MTK_COMMIT)" || { \
				printf 'ERROR: could not check out pinned mtkclient %s in %s (dirty working tree?)\n' "$(MTK_COMMIT)" "$(MTK_DIR)" >&2; \
				exit 1; \
			}; \
		else \
			printf '== Using pinned %s (%s)\n' "$(MTK_DIR)" "$$cur"; \
		fi; \
	fi; \
	if [ ! -x "$(VENV)/bin/python" ]; then \
		printf '== Creating Python virtual environment in %s...\n' "$(VENV)"; \
		$(PYTHON) -m venv "$(VENV)" || { \
			printf 'Failed to create venv. On Debian/Ubuntu install: sudo apt install python3-venv\n' >&2; \
			exit 1; \
		}; \
	fi; \
	printf '== Installing mtkclient Python dependencies into %s...\n' "$(VENV)"; \
	"$(VENV)/bin/pip" install --upgrade pip >/dev/null; \
	"$(VENV)/bin/pip" install -r "$(MTK_DIR)/requirements.txt"; \
	"$(VENV)/bin/python" -c 'import usb.core, colorama, serial; import Cryptodome' || \
		"$(VENV)/bin/python" -c 'import usb.core, colorama, serial; import Crypto' || { \
		printf 'ERROR: Python USB/crypto modules failed to import in %s.\n' "$(VENV)" >&2; \
		printf 'Ensure libusb is installed (macOS: brew install libusb; Debian/Ubuntu: libusb-1.0-0; Arch/Omarchy: libusb; Fedora: libusb1).\n' >&2; \
		exit 1; \
	}; \
	if [ "$$OS" = "Darwin" ]; then \
		printf '\nSetup complete (macOS). Note: Homebrew libusb must be installed (brew install libusb).\n'; \
	else \
		printf '\nSetup complete (Linux).\n'; \
	fi; \
	printf 'Next step: make backup   (backs up stock firmware + unlocks bootloader)\n'

backup:
	@./backup.sh

install:
	@./install.sh

restore:
	@./backup.sh --restore

test:
	@./kernel7/debian/test-install-release.sh
