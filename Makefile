# SPDX-License-Identifier: GPL-2.0-only
# Skyroam Solis Lite (MT6739) Linux helper targets (Linux & macOS).

PYTHON ?= python3
VENV ?= ./venv
MTK_DIR ?= ./mtkclient
MTK_REPO ?= https://github.com/bkerler/mtkclient.git
MTK_COMMIT ?= a1e1b4d8c68e

.DEFAULT_GOAL := help

ifeq ($(strip $(YES)),1)
RELEASE_YES := --yes
else
RELEASE_YES :=
endif
ifeq ($(strip $(FULL)),1)
RELEASE_FULL := --full
else
RELEASE_FULL :=
endif
.PHONY: help setup backup install restore test check replay packages verify qemu gate release smoke

help:
	@printf 'Skyroam Solis Lite Linux - Quick Commands\n\n'
	@printf '  make setup      Clone pinned mtkclient and create ./venv (one-time)\n'
	@printf '  make backup     Full stock eMMC backup (incl. userdata) + bootloader unlock\n'
	@printf '  make install    Download, GPG-verify, and flash Debian 13 (interactive options)\n'
	@printf '  make restore    Restore verified stock backup from ./dump\n\n'
	@printf 'Checks and procedures (tools/ci/run.sh; logs in out/ci/):\n'
	@printf '  make check      Lint, privacy scan, patch manifests, installer suite (no build)\n'
	@printf '  make replay     Replay kernel7/patches on linux-7.3.6.tar.xz against TREE_SHA\n'
	@printf '  make packages   Package checks on built .debs (DEBS=dir, default kernel7/out/deb)\n'
	@printf '  make verify     Build everything locally, run every offline suite\n'
	@printf '  make qemu       QEMU suite (QEMU_GROUPS="fallback direct ...", default all)\n'
	@printf '  make gate       Pre-release gate: clean tree, all of the above, live repo checks\n'
	@printf '  make release    Dispatch the release workflow (dry run; only YES=1 dispatches, REV=N, FULL=1)\n'
	@printf '  make smoke      Read-only SSH checks of a booted device (SMOKE_ARGS="--wait 300")\n\n'
	@printf 'Tip: ./install.sh --help and ./backup.sh --help show all CLI flags.\n'

setup:
	@PYTHON="$(PYTHON)" VENV="$(VENV)" MTK_DIR="$(MTK_DIR)" MTK_REPO="$(MTK_REPO)" MTK_COMMIT="$(MTK_COMMIT)" ./setup.sh

backup:
	@./backup.sh

install:
	@./install.sh

restore:
	@./backup.sh --restore

check test:
	@tools/ci/run.sh fast

replay:
	@tools/ci/run.sh replay

packages:
	@tools/ci/run.sh packages $(DEBS)

verify:
	@tools/ci/run.sh offline

qemu:
	@tools/ci/run.sh qemu $(QEMU_GROUPS)

gate:
	@tools/ci/run.sh gate

release:
	@tools/ci/release.sh $(if $(REV),--rev $(REV)) $(RELEASE_FULL) $(RELEASE_YES)

smoke:
	@tools/ci/device-smoke.sh $(SMOKE_ARGS)
