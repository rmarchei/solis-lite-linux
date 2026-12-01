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
	@PYTHON="$(PYTHON)" VENV="$(VENV)" MTK_DIR="$(MTK_DIR)" MTK_REPO="$(MTK_REPO)" MTK_COMMIT="$(MTK_COMMIT)" ./setup.sh

backup:
	@./backup.sh

install:
	@./install.sh

restore:
	@./backup.sh --restore

test:
	@./kernel7/debian/test-install-release.sh
