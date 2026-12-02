#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Download, GPG-verify, and flash Debian 13 onto a Skyroam Solis Lite
# (S018L / MT6739). Works on Linux (Debian/Ubuntu, Fedora, Arch/Omarchy, etc.)
# and macOS (Homebrew).
#
# Safety invariants:
#   1. Trust anchor: verifies solis-archive-keyring.pgp against the pinned
#      SHA-256 baked into this script BEFORE running gpgv (empty homedir).
#   2. Device identity: ALWAYS runs read-only `mtk.py printgpt` and validates
#      the exact 34-partition S018L GPT geometry BEFORE any write (even --yes).
#   3. Sequential write + mandatory readback: writes and verifies recovery,
#      then boot, then userdata (--length exact written bytes), stopping on
#      the first mismatch so mtkclient silent exit-0 write errors can NEVER
#      reach `mtk.py reset` or report success.
set -eu

REPO_DIR=$(cd "$(dirname "$0")" && pwd)
HOST_OS=$(uname -s)

# Pinned Solis Lite OpenPGP archive keyring (fingerprint 95DC...999B)
PINNED_KEYRING_FPR="95DCCB3AF5CB12B9D0DE368EDC021A8D5129999B"
PINNED_KEYRING_SHA256="20c159b92cfdf23f8db29985c78cb49f791df73e7ce16db9533d27fe6e73a3a6"

GH_REPO="${SOLIS_RELEASE_REPO:-rmarchei/solis-lite-linux}"
TAG=""
LOCAL_DIR=""
MODE=""              # full | boot-only | download-only
OUT_DIR=""
MTK_DIR="$REPO_DIR/mtkclient"
MTK_PY=""
USE_SUDO="auto"
ASSUME_YES=0
VERIFY_FULL_USERDATA=0
INTERACTIVE_OK=1

BOOT_SLOT_BYTES=25165824        # 49152 * 512 (recovery & boot slots on S018L)
USERDATA_BYTES=5779734016       # 11288543 * 512 (mmcblk0p33 on S018L)

usage() {
	cat >&2 <<'EOF'
Usage: ./install.sh [options]

Downloads, GPG-verifies, and flashes signed Debian 13 images onto a Skyroam
Solis Lite (MT6739 / S018L). Works on Linux and macOS.

When run interactively without --mode, presents a short menu to choose:
  - Release source: latest signed GitHub Release, specific tag, or local dir
  - Install mode:   full fresh install, boot/kernel update only, or download-only

Options:
  --mode MODE              full | boot-only | download-only
  --tag TAG                Flash a specific GitHub Release tag (e.g. r26)
  --local-dir DIR          Use already-verified local release directory (offline)
  --download-only          Alias for --mode download-only
  --dir DIR                Download/work directory (default: ./out/release/<tag>)
  --mtk-dir DIR            Path to mtkclient checkout (default: ./mtkclient)
  --mtk-python PATH        Python interpreter for mtkclient (default: ./venv/bin/python or python3)
  --sudo / --no-sudo       Force or disable sudo for mtk.py (default: sudo on Linux, no sudo on macOS)
  --verify-full-userdata   Diagnostic: read back all 5.38 GiB of userdata (default reads exact written image bytes)
  --yes                    Skip confirmation prompts (S018L GPT check is NEVER skipped)
  -h, --help               Show this help
EOF
	exit 2
}

say() { printf '==> %s\n' "$*"; }
die() { printf 'install.sh: ERROR: %s\n' "$*" >&2; exit 1; }

MTK_DIR_CUSTOM=0
MTK_PY_CUSTOM=0
while [ $# -gt 0 ]; do
	case "$1" in
	--mode)                 [ $# -ge 2 ] || usage; MODE=$2; INTERACTIVE_OK=0; shift 2 ;;
	--tag)                  [ $# -ge 2 ] || usage; TAG=$2; shift 2 ;;
	--local-dir)            [ $# -ge 2 ] || usage; LOCAL_DIR=$2; shift 2 ;;
	--download-only)        MODE="download-only"; INTERACTIVE_OK=0; shift ;;
	--dir)                  [ $# -ge 2 ] || usage; OUT_DIR=$2; shift 2 ;;
	--mtk-dir)              [ $# -ge 2 ] || usage; MTK_DIR=$2; MTK_DIR_CUSTOM=1; shift 2 ;;
	--mtk-python)           [ $# -ge 2 ] || usage; MTK_PY=$2; MTK_PY_CUSTOM=1; shift 2 ;;
	--sudo)                 USE_SUDO=1; shift ;;
	--no-sudo)              USE_SUDO=0; shift ;;
	--verify-full-userdata) VERIFY_FULL_USERDATA=1; shift ;;
	--yes)                  ASSUME_YES=1; INTERACTIVE_OK=0; shift ;;
	-h|--help)              usage ;;
	*)                      printf 'install.sh: unknown option: %s\n' "$1" >&2; usage ;;
	esac
done

if [ -n "$TAG" ] && [ -n "$LOCAL_DIR" ]; then
	die "--tag and --local-dir cannot be used together"
fi

# Test hooks (only honored when explicitly set by test-install-release.sh)
API_BASE="${SOLIS_TEST_API_BASE:-https://api.github.com/repos/$GH_REPO}"
DL_BASE="${SOLIS_TEST_DL_BASE:-https://github.com/$GH_REPO/releases/download}"
KEYRING_SHA256="${SOLIS_TEST_KEYRING_SHA256:-$PINNED_KEYRING_SHA256}"
KEYRING_FPR="${SOLIS_TEST_KEYRING_FPR:-$PINNED_KEYRING_FPR}"

print_os_hints() {
	cat >&2 <<'EOF'

Install missing host tools:
  macOS (Homebrew):  brew install python3 git curl gnupg zstd libusb
  Debian / Ubuntu:   sudo apt install python3 python3-venv git curl gpgv zstd libusb-1.0-0
  Fedora:            sudo dnf install python3 git curl gnupg2 zstd libusb1
  Arch / Omarchy:    sudo pacman -S python git curl gnupg zstd libusb

Then run:  ./setup.sh
EOF
}

# Portable helpers (macOS + Linux)
for tool in python3 gpgv zstd; do
	if ! command -v "$tool" >/dev/null 2>&1; then
		printf 'install.sh: ERROR: required tool not found: %s\n' "$tool" >&2
		print_os_hints
		exit 1
	fi
done
if [ -z "$LOCAL_DIR" ] && ! command -v curl >/dev/null 2>&1; then
	printf 'install.sh: ERROR: required tool not found: curl\n' >&2
	print_os_hints
	exit 1
fi

resolve_path() {
	python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"
}

# Preserve symlinks (CRITICAL for ./venv/bin/python so Python detects pyvenv.cfg!)
abs_path() {
	python3 -c 'import os, sys; print(os.path.abspath(sys.argv[1]))' "$1"
}

sha256_file() {
	python3 - "$1" <<'PY'
import hashlib, sys
h = hashlib.sha256()
with open(sys.argv[1], "rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
        h.update(chunk)
print(h.hexdigest())
PY
}

file_size() {
	python3 -c 'import os, sys; print(os.path.getsize(sys.argv[1]))' "$1"
}

check_free_bytes() {
	python3 - "$1" "$2" "$3" <<'PY'
import os, shutil, sys
d, need, label = sys.argv[1], int(sys.argv[2]), sys.argv[3]
probe = d
while not os.path.exists(probe):
    parent = os.path.dirname(probe)
    if parent == probe:
        break
    probe = parent
free = shutil.disk_usage(probe).free
if free < need:
    sys.exit(f"insufficient free disk space on {probe}: need {need // (1<<20)} MiB for {label}, have {free // (1<<20)} MiB")
PY
}

sh_quote() {
	python3 -c 'import shlex, sys; print(" ".join(shlex.quote(a) for a in sys.argv[1:]))' "$@"
}

# Interactive options menu (when run on a TTY without explicit --mode/--yes)
if [ -z "$MODE" ]; then
	if [ "$INTERACTIVE_OK" = 1 ] && [ -t 0 ]; then
		printf '\n=== Skyroam Solis Lite Debian 13 Installer (%s) ===\n\n' "$HOST_OS"
		if [ -z "$TAG" ] && [ -z "$LOCAL_DIR" ]; then
			printf 'Release source:\n'
			printf '  1) Latest signed GitHub Release (recommended)\n'
			printf '  2) Specific release tag (e.g. r26)\n'
			printf '  3) Local directory of release files\n'
			printf 'Choose [1-3, default 1]: '
			IFS= read -r src_choice || die "aborted"
			case "$src_choice" in
			""|1) ;;
			2)
				printf 'Enter release tag (e.g. r26): '
				IFS= read -r TAG || die "aborted"
				[ -n "$TAG" ] || die "release tag cannot be empty" ;;
			3)
				printf 'Enter local release directory path: '
				IFS= read -r LOCAL_DIR || die "aborted"
				[ -d "$LOCAL_DIR" ] || die "directory not found: $LOCAL_DIR" ;;
			*) die "invalid choice: $src_choice" ;;
			esac
			printf '\n'
		fi
		printf 'Install mode:\n'
		printf '  1) Full fresh install (recommended)   - flashes recovery, boot, and Debian userdata\n'
		printf '  2) Boot / kernel update only          - flashes recovery and boot (keeps userdata)\n'
		printf '  3) Download and verify only           - verifies images without touching device\n'
		printf 'Choose [1-3, default 1]: '
		IFS= read -r mode_choice || die "aborted"
		case "$mode_choice" in
		""|1) MODE="full" ;;
		2)    MODE="boot-only" ;;
		3)    MODE="download-only" ;;
		*)    die "invalid choice: $mode_choice" ;;
		esac
		printf '\n'
	else
		MODE="full"
	fi
fi

case "$MODE" in
full|boot-only|download-only) ;;
*) die "invalid --mode '$MODE' (expected: full, boot-only, or download-only)" ;;
esac

if [ "$USE_SUDO" = "auto" ]; then
	if [ "$HOST_OS" = "Linux" ] && [ "$(id -u)" != "0" ]; then
		USE_SUDO=1
	else
		USE_SUDO=0
	fi
fi

# Validate whether a directory holds a COMPLETE checksum-verified backup (all 20 partitions incl. 5.38 GiB userdata)
backup_is_complete() {
	python3 - "$1" <<'PY' >/dev/null 2>&1
import hashlib, os, re, sys
d = sys.argv[1]
sums_p = os.path.join(d, "SHA256SUMS")
if not os.path.isfile(sums_p):
    sys.exit(1)
need = {
    "boot_para": 0x00100000, "recovery": 0x01800000, "para": 0x00080000,
    "nvcfg": 0x00800000, "nvdata": 0x02000000, "protect1": 0x00800000,
    "protect2": 0x00978000, "seccfg": 0x00800000, "proinfo": 0x00300000,
    "nvram": 0x00500000, "lk": 0x00100000, "lk2": 0x00100000,
    "boot": 0x01800000, "logo": 0x00800000, "odmdtbo": 0x01000000,
    "tee1": 0x00500000, "tee2": 0x00ce0000, "vendor": 0x1c800000,
    "system": 0x40000000, "userdata": 0x1587fbe00,
}
sums = {}
for ln in open(sums_p, "r", encoding="utf-8"):
    ln = ln.strip()
    if not ln:
        continue
    parts = ln.split(None, 1)
    if len(parts) != 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
        sys.exit(1)
    sums[parts[1]] = parts[0].lower()
for name, want_sz in need.items():
    fn = f"{name}.bin"
    fp = os.path.join(d, fn)
    if fn not in sums or not os.path.isfile(fp) or os.path.getsize(fp) != want_sz:
        sys.exit(1)
for name in need:
    fn = f"{name}.bin"
    fp = os.path.join(d, fn)
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    if h.hexdigest() != sums[fn]:
        sys.exit(1)
PY
}

fresh_backup_dir() {
	if [ ! -e "$REPO_DIR/dump" ]; then
		printf '%s\n' "$REPO_DIR/dump"
	elif [ ! -e "$REPO_DIR/dump-full" ]; then
		printf '%s\n' "$REPO_DIR/dump-full"
	else
		printf '%s/dump-%s\n' "$REPO_DIR" "$(date +%Y%m%d-%H%M%S)"
	fi
}

# Offer factory backup if doing a full fresh install interactively without a COMPLETE verified backup
BACKUP_CHECKED_DIR=""
if [ "$MODE" = "full" ] && [ "$ASSUME_YES" != 1 ] && [ -t 0 ]; then
	if backup_is_complete "$REPO_DIR/dump"; then
		BACKUP_CHECKED_DIR="$REPO_DIR/dump"
	else
		backup_dst=$(fresh_backup_dir)
		if [ -e "$REPO_DIR/dump/SHA256SUMS" ] || [ -d "$REPO_DIR/dump" ]; then
			printf 'WARNING: Existing %s/dump is INCOMPLETE or failed integrity checks (missing userdata.bin or corrupt entry).\n' "$REPO_DIR"
			printf 'Full fresh install replaces stock Android userdata (5.38 GiB).\n'
			printf 'Run ./backup.sh --dir %s first to save a complete stock backup (strongly recommended)? [Y/n]: ' "$backup_dst"
		else
			printf 'NOTE: No complete verified factory backup found at %s/dump.\n' "$REPO_DIR"
			printf 'Full fresh install replaces stock Android userdata (5.38 GiB).\n'
			printf 'Run ./backup.sh --dir %s first to save a complete stock backup (strongly recommended)? [Y/n]: ' "$backup_dst"
		fi
		IFS= read -r b_ans || die "aborted"
		case "$b_ans" in
		""|y|Y|yes|YES)
			set -- "$REPO_DIR/backup.sh" --dir "$backup_dst"
			[ "$MTK_DIR_CUSTOM" = 0 ] || set -- "$@" --mtk-dir "$MTK_DIR"
			[ "$MTK_PY_CUSTOM" = 0 ] || set -- "$@" --mtk-python "$MTK_PY"
			if [ "$USE_SUDO" = 1 ]; then set -- "$@" --sudo; else set -- "$@" --no-sudo; fi
			"$@" || die "backup did not complete"
			BACKUP_CHECKED_DIR="$backup_dst"
			printf '\nContinuing with Debian 13 installation...\n\n' ;;
		n|N|no|NO)
			printf 'Proceeding without running backup.sh.\n\n' ;;
		*) die "aborted" ;;
		esac
	fi
fi

# ---------------------------------------------------------------------------
# 1. Preflight flashing prerequisites BEFORE downloading anything
# ---------------------------------------------------------------------------
MKBOOT_CHECK="$REPO_DIR/kernel7/tools/mkbootimg_solis.py"
if [ "$MODE" != "download-only" ]; then
	[ -f "$MKBOOT_CHECK" ] || die "missing LK boot image checker: $MKBOOT_CHECK"
	if [ "$USE_SUDO" = 1 ]; then
		command -v sudo >/dev/null 2>&1 || die "sudo is required on Linux (or pass --no-sudo if udev rules are set)"
	fi
	if [ "$MTK_DIR_CUSTOM" = 0 ] && [ "$MTK_PY_CUSTOM" = 0 ] && [ -z "${SOLIS_NO_AUTO_SETUP:-}" ] && [ -x "$REPO_DIR/setup.sh" ]; then
		if [ ! -f "$MTK_DIR/mtk.py" ] || [ ! -x "$REPO_DIR/venv/bin/python" ]; then
			"$REPO_DIR/setup.sh" || die "automatic mtkclient setup failed"
		fi
	fi
	if [ -n "$MTK_PY" ]; then
		if [ ! -x "$MTK_PY" ]; then
			found=$(command -v "$MTK_PY" 2>/dev/null || true)
			[ -n "$found" ] && [ -x "$found" ] || die "--mtk-python is not executable: $MTK_PY"
			MTK_PY=$found
		fi
		MTK_PY=$(abs_path "$MTK_PY")
	elif [ -x "$REPO_DIR/venv/bin/python" ]; then
		MTK_PY=$(abs_path "$REPO_DIR/venv/bin/python")
	elif [ -x "$MTK_DIR/.venv/bin/python" ]; then
		MTK_PY=$(abs_path "$MTK_DIR/.venv/bin/python")
	else
		MTK_PY=$(abs_path "$(command -v python3)")
	fi
	if [ ! -f "$MTK_DIR/mtk.py" ]; then
		printf 'install.sh: ERROR: mtkclient not found at %s/mtk.py\n' "$MTK_DIR" >&2
		printf 'Run "./setup.sh" first to clone pinned mtkclient and create ./venv.\n' >&2
		exit 1
	fi
	MTK_DIR=$(resolve_path "$MTK_DIR")
	if ! "$MTK_PY" -c '
import usb.core, colorama, serial
try:
    import Cryptodome
except ImportError:
    import Crypto
' >/dev/null 2>&1; then
		if [ "$MTK_DIR_CUSTOM" = 0 ] && [ "$MTK_PY_CUSTOM" = 0 ] && [ -z "${SOLIS_NO_AUTO_SETUP:-}" ] && [ -x "$REPO_DIR/setup.sh" ]; then
			"$REPO_DIR/setup.sh" || die "automatic mtkclient setup failed"
			MTK_PY=$(abs_path "$REPO_DIR/venv/bin/python")
		else
			printf 'install.sh: ERROR: Python at %s is missing mtkclient dependencies.\n' "$MTK_PY" >&2
			printf 'Run "./setup.sh" to create ./venv and install mtkclient requirements.\n' >&2
			print_os_hints
			exit 1
		fi
	fi
fi

# ---------------------------------------------------------------------------
# 2. Resolve release tag / source directory
# ---------------------------------------------------------------------------
if [ -n "$LOCAL_DIR" ]; then
	LOCAL_DIR=$(resolve_path "$LOCAL_DIR")
	[ -d "$LOCAL_DIR" ] || die "--local-dir not found: $LOCAL_DIR"
	if [ -z "$OUT_DIR" ]; then
		OUT_DIR="$LOCAL_DIR"
	fi
	TAG="${TAG:-local}"
else
	if [ -z "$TAG" ]; then
		say "querying latest GitHub Release for $GH_REPO..."
		api_json=$(curl -fsSL -H "Accept: application/vnd.github+json" "$API_BASE/releases/latest") ||
			die "failed to query latest release from $API_BASE/releases/latest"
		TAG=$(printf '%s' "$api_json" | python3 -c '
import json, re, sys
d = json.load(sys.stdin)
t = d.get("tag_name", "")
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", t) or ".." in t:
    sys.exit("invalid tag_name from API: " + repr(t))
print(t)
') || die "failed to parse release tag_name"
	else
		python3 - "$TAG" <<'PY' || die "invalid --tag: $TAG"
import re, sys
t = sys.argv[1]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}", t) or ".." in t:
    sys.exit(1)
PY
	fi
	if [ -z "$OUT_DIR" ]; then
		OUT_DIR="$REPO_DIR/out/release/$TAG"
	fi
fi

case "$OUT_DIR" in
*,*) die "--dir path must not contain a comma (mtkclient splits arguments on commas): $OUT_DIR" ;;
esac
mkdir -p "$OUT_DIR"
OUT_DIR=$(resolve_path "$OUT_DIR")

# Space budget upfront (on OUT_DIR disk, NOT /tmp tmpfs!)
case "$MODE:$VERIFY_FULL_USERDATA" in
download-only:*) check_free_bytes "$OUT_DIR" 209715200 "downloaded release assets" ;;
boot-only:*)     check_free_bytes "$OUT_DIR" 157286400 "boot image + slot readback" ;;
full:1)          check_free_bytes "$OUT_DIR" 7516192768 "release images + full 5.38 GiB userdata readback" ;;
full:0)          check_free_bytes "$OUT_DIR" 2684354560 "release images + uncompressed rootfs + 1 GiB readback" ;;
esac

# Per-run immutable staging & verification work directory (cleaned on exit)
WORK=$(mktemp -d "$OUT_DIR/.solis-run.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

fetch_into_work() { # fetch_into_work <asset_name>
	name=$1
	dst="$WORK/$name"
	if [ -n "$LOCAL_DIR" ]; then
		[ -f "$LOCAL_DIR/$name" ] || die "missing $name in $LOCAL_DIR"
		cp "$LOCAL_DIR/$name" "$dst"
		return 0
	fi
	cached="$OUT_DIR/$name"
	if [ -f "$cached" ] && [ -s "$cached" ]; then
		cp "$cached" "$dst"
		return 0
	fi
	url="$DL_BASE/$TAG/$name"
	say "downloading $name ($TAG)..."
	tmp="$WORK/.dl.$$.$name"
	curl -fL --retry 3 --progress-bar "$url" -o "$tmp" || {
		rm -f "$tmp"
		die "failed to download $url"
	}
	mv -f "$tmp" "$dst"
}

save_to_cache() { # save_to_cache <asset_name>
	[ -z "$LOCAL_DIR" ] || return 0
	name=$1
	[ -f "$WORK/$name" ] || return 0
	if [ ! -f "$OUT_DIR/$name" ] || ! cmp -s "$WORK/$name" "$OUT_DIR/$name"; then
		tmp="$OUT_DIR/.cache.$$.$name"
		cp "$WORK/$name" "$tmp"
		mv -f "$tmp" "$OUT_DIR/$name"
	fi
}

# ---------------------------------------------------------------------------
# 3. Verify trust anchor (pinned keyring SHA-256 + GPG signature on SHA256SUMS)
# ---------------------------------------------------------------------------
say "verifying OpenPGP archive keyring and signed SHA256SUMS ($TAG)..."
for meta_f in solis-archive-keyring.pgp SHA256SUMS SHA256SUMS.asc; do
	# Always refresh metadata in online mode to avoid stale cache mix-ups
	if [ -z "$LOCAL_DIR" ]; then
		tmp="$WORK/.dl.$$.$meta_f"
		curl -fsSL --retry 3 "$DL_BASE/$TAG/$meta_f" -o "$tmp" || {
			rm -f "$tmp"
			die "failed to download $DL_BASE/$TAG/$meta_f"
		}
		mv -f "$tmp" "$WORK/$meta_f"
	else
		fetch_into_work "$meta_f"
	fi
done

got_kr_sha=$(sha256_file "$WORK/solis-archive-keyring.pgp")
if [ "$got_kr_sha" != "$KEYRING_SHA256" ]; then
	die "solis-archive-keyring.pgp SHA-256 mismatch!
  got:      $got_kr_sha
  expected: $KEYRING_SHA256"
fi
printf '  ok   solis-archive-keyring.pgp matches pinned SHA-256 (%.16s...)\n' "$got_kr_sha"

gpg_home="$WORK/gpgv-home"
mkdir -p "$gpg_home"
chmod 700 "$gpg_home"
gpg_status="$WORK/gpgv.status"
if ! gpgv --homedir "$gpg_home" --status-fd 3 --keyring "$WORK/solis-archive-keyring.pgp" \
	"$WORK/SHA256SUMS.asc" "$WORK/SHA256SUMS" 3>"$gpg_status" >/dev/null 2>&1; then
	cat "$gpg_status" >&2 || true
	die "OpenPGP signature verification FAILED on SHA256SUMS.asc!"
fi
python3 - "$gpg_status" "$KEYRING_FPR" <<'PY' || die "gpgv status did not confirm a valid signature from pinned key $KEYRING_FPR"
import sys
st = open(sys.argv[1], "r", encoding="utf-8", errors="replace").read()
want_fpr = sys.argv[2].upper()
bad_tokens = ("BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG", "NO_PUBKEY", "FAILURE")
lines = [ln.split()[1:] for ln in st.splitlines() if ln.startswith("[GNUPG:] ")]
names = {ln[0] for ln in lines if ln}
if any(b in names for b in bad_tokens):
    sys.exit("bad gpgv status: " + str(names))
if "GOODSIG" not in names:
    sys.exit("missing GOODSIG")
valids = [ln for ln in lines if ln and ln[0] == "VALIDSIG"]
if not valids:
    sys.exit("missing VALIDSIG")
for v in valids:
    fprs = {tok.upper() for tok in (v[1], v[10] if len(v) > 10 else "") if tok}
    if want_fpr not in fprs:
        sys.exit(f"VALIDSIG fingerprint {fprs} != expected {want_fpr}")
PY
printf '  ok   SHA256SUMS.asc valid OpenPGP signature from %s\n' "$KEYRING_FPR"

# Parse exact boot + rootfs asset names & expected SHA-256 from signed SHA256SUMS
ASSETS=$(python3 - "$WORK/SHA256SUMS" "$TAG" <<'PY'
import re, sys

sums_path, req_tag = sys.argv[1], sys.argv[2]
safe = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
boot_re = re.compile(r"^solis-boot-[0-9].*-r([0-9]+)\.img$")
zst_re = re.compile(r"^solis-debian-13-armhf-r([0-9]+)\.img\.zst$")

entries = {}
boots = []
zsts = []
for raw in open(sums_path, "r", encoding="utf-8"):
    line = raw.strip()
    if not line:
        continue
    parts = line.split(None, 1)
    if len(parts) != 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
        sys.exit(f"malformed SHA256SUMS line: {line!r}")
    h, name = parts[0].lower(), parts[1]
    if name.startswith("*"):
        name = name[1:]
    if not safe.fullmatch(name) or "/" in name or ".." in name:
        sys.exit(f"unsafe filename in SHA256SUMS: {name!r}")
    if name in entries:
        sys.exit(f"duplicate entry in SHA256SUMS: {name!r}")
    entries[name] = h
    bm = boot_re.fullmatch(name)
    if bm:
        boots.append((name, int(bm.group(1)), h))
    zm = zst_re.fullmatch(name)
    if zm:
        zsts.append((name, int(zm.group(1)), h))

if len(boots) != 1 or len(zsts) != 1:
    sys.exit(f"expected exactly 1 boot image and 1 rootfs .img.zst in SHA256SUMS, got {boots} / {zsts}")
if boots[0][1] != zsts[0][1]:
    sys.exit(f"boot rev r{boots[0][1]} != rootfs rev r{zsts[0][1]}")
rev = boots[0][1]
m_tag = re.fullmatch(r"r([0-9]+)", req_tag)
if m_tag and int(m_tag.group(1)) != rev:
    sys.exit(f"signed manifest revision r{rev} does not match requested tag {req_tag}")

print(f"SIGNED_REV={rev}")
print(f"BOOT_NAME={boots[0][0]}")
print(f"BOOT_WANT_SHA={boots[0][2]}")
print(f"ZST_NAME={zsts[0][0]}")
print(f"ZST_WANT_SHA={zsts[0][2]}")
print(f"KR_WANT_SHA={entries.get('solis-archive-keyring.pgp', '')}")
PY
) || die "failed to parse signed SHA256SUMS"
eval "$ASSETS"

if [ -n "$KR_WANT_SHA" ] && [ "$got_kr_sha" != "$KR_WANT_SHA" ]; then
	die "solis-archive-keyring.pgp hash does not match signed SHA256SUMS"
fi

# ---------------------------------------------------------------------------
# 4. Download (or copy from --local-dir) and strictly verify every needed asset
# ---------------------------------------------------------------------------
fetch_into_work "$BOOT_NAME"
got_boot_sha=$(sha256_file "$WORK/$BOOT_NAME")
if [ "$got_boot_sha" != "$BOOT_WANT_SHA" ]; then
	if [ -z "$LOCAL_DIR" ] && [ -f "$OUT_DIR/$BOOT_NAME" ]; then
		say "cached $BOOT_NAME failed checksum; re-downloading fresh copy..."
		rm -f "$OUT_DIR/$BOOT_NAME" "$WORK/$BOOT_NAME"
		fetch_into_work "$BOOT_NAME"
		got_boot_sha=$(sha256_file "$WORK/$BOOT_NAME")
	fi
	[ "$got_boot_sha" = "$BOOT_WANT_SHA" ] || die "SHA-256 mismatch on $BOOT_NAME ($got_boot_sha != $BOOT_WANT_SHA)"
fi
printf '  ok   %s verified (sha256 %.16s...)\n' "$BOOT_NAME" "$got_boot_sha"

if [ "$MODE" != "boot-only" ]; then
	fetch_into_work "$ZST_NAME"
	got_zst_sha=$(sha256_file "$WORK/$ZST_NAME")
	if [ "$got_zst_sha" != "$ZST_WANT_SHA" ]; then
		if [ -z "$LOCAL_DIR" ] && [ -f "$OUT_DIR/$ZST_NAME" ]; then
			say "cached $ZST_NAME failed checksum; re-downloading fresh copy..."
			rm -f "$OUT_DIR/$ZST_NAME" "$WORK/$ZST_NAME"
			fetch_into_work "$ZST_NAME"
			got_zst_sha=$(sha256_file "$WORK/$ZST_NAME")
		fi
		[ "$got_zst_sha" = "$ZST_WANT_SHA" ] || die "SHA-256 mismatch on $ZST_NAME ($got_zst_sha != $ZST_WANT_SHA)"
	fi
	printf '  ok   %s verified (sha256 %.16s...)\n' "$ZST_NAME" "$got_zst_sha"
fi

# Persist verified metadata & assets cleanly to cache directory
for f in solis-archive-keyring.pgp SHA256SUMS SHA256SUMS.asc "$BOOT_NAME"; do
	save_to_cache "$f"
done
[ "$MODE" = "boot-only" ] || save_to_cache "$ZST_NAME"

# Validate boot image format & size
BOOT_BYTES=$(file_size "$WORK/$BOOT_NAME")
[ "$BOOT_BYTES" -gt 2048 ] && [ "$BOOT_BYTES" -le "$BOOT_SLOT_BYTES" ] ||
	die "$BOOT_NAME size $BOOT_BYTES outside valid 2048..$BOOT_SLOT_BYTES range"
if [ -f "$MKBOOT_CHECK" ]; then
	python3 "$MKBOOT_CHECK" check "$WORK/$BOOT_NAME" || die "$BOOT_NAME failed LK boot image validation"
	printf '  ok   %s passed LK ANDROID! header + DTB + ramdisk validation (%s bytes)\n' "$BOOT_NAME" "$BOOT_BYTES"
elif [ "$MODE" != "download-only" ]; then
	die "missing LK boot image checker: $MKBOOT_CHECK"
fi

# Validate and decompress rootfs when needed (full or download-only)
RAW_NAME="${ZST_NAME%.zst}"
RAW_PATH=""
RAW_BYTES=0
RAW_SHA=""
if [ "$MODE" != "boot-only" ]; then
	say "verifying zstd stream and decompressing $ZST_NAME..."
	zstd -q -t "$WORK/$ZST_NAME" || die "$ZST_NAME failed zstd integrity test"
	RAW_PATH="$WORK/$RAW_NAME"
	zstd -q -d -f -o "$RAW_PATH" "$WORK/$ZST_NAME" || die "failed to decompress $ZST_NAME"
	RAW_BYTES=$(file_size "$RAW_PATH")
	[ "$RAW_BYTES" -gt 104857600 ] && [ "$RAW_BYTES" -le "$USERDATA_BYTES" ] ||
		die "$RAW_NAME size $RAW_BYTES outside valid range (<= $USERDATA_BYTES bytes)"
	python3 - "$RAW_PATH" <<'PY' || die "$RAW_NAME is not a valid solis-debian ext4 image"
import struct, sys
with open(sys.argv[1], "rb") as f:
    f.seek(1024)
    sb = f.read(1024)
if len(sb) != 1024 or struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
    sys.exit("missing ext4 superblock magic 0xEF53")
label = sb[0x78:0x88].rstrip(b"\x00").decode("ascii", errors="replace")
if label != "solis-debian":
    sys.exit(f"unexpected ext4 volume label {label!r}, expected 'solis-debian'")
PY
	RAW_SHA=$(sha256_file "$RAW_PATH")
	printf '  ok   %s verified ext4 label=solis-debian (%s bytes, sha256 %.16s...)\n' "$RAW_NAME" "$RAW_BYTES" "$RAW_SHA"
fi

if [ "$MODE" = "download-only" ]; then
	# Save uncompressed verified raw image into cache dir for convenience
	tmp_raw="$OUT_DIR/.raw.$$.$RAW_NAME"
	mv -f "$RAW_PATH" "$tmp_raw"
	mv -f "$tmp_raw" "$OUT_DIR/$RAW_NAME"
	printf '\nDownload and cryptographic verification complete (release r%s) in:\n  %s\n\n' "$SIGNED_REV" "$OUT_DIR"
	printf 'To flash these exact verified files next:\n  %s\n' \
		"$(sh_quote "$REPO_DIR/install.sh" --local-dir "$OUT_DIR" --mode full)"
	exit 0
fi

# ---------------------------------------------------------------------------
# 5. Dynamic readback space check + exact ordered S018L GPT identity check
# ---------------------------------------------------------------------------
if [ "$MODE" = "full" ]; then
	if [ "$VERIFY_FULL_USERDATA" = 1 ]; then
		check_free_bytes "$WORK" "$((USERDATA_BYTES + 67108864))" "full 5.38 GiB userdata readback verification"
	else
		check_free_bytes "$WORK" "$((RAW_BYTES + 67108864))" "mandatory readback verification of $((RAW_BYTES / 1048576)) MiB rootfs"
	fi
fi

DEVICE_VERIFIED=0
VERIFIED_USB_ID=""
VERIFIED_MEID=""
VERIFIED_CID=""
VERIFIED_UNIT_HASH=""

probe_mtk_usb() {
	if [ -n "${SOLIS_USB_PROBE_FILE:-}" ]; then
		python3 - "$SOLIS_USB_PROBE_FILE" <<'PY'
import json, sys
MTK_IDS = {
    0x0E8D: {0x0003, 0x6000, 0x2000, 0x2001, 0x201D, 0x20FF, 0x3000},
    0x1004: {0x6000},
    0x22D9: {0x0006},
    0x0FCE: {0xF200, 0xD1E9, 0xD1E2, 0xD1EC, 0xD1DD},
}
devs = []
for d in json.load(open(sys.argv[1], "r", encoding="utf-8")):
    vid = int(d["vid"])
    pid = int(d["pid"])
    if pid in MTK_IDS.get(vid, ()):
        ports = ".".join(str(p) for p in (d.get("ports") or []))
        devs.append(f"{d.get('bus', 0)}:{d.get('address', 0)}:{ports}:{vid:04x}:{pid:04x}")
print("PROBE_MODE=strict")
print(f"PROBE_COUNT={len(devs)}")
if len(devs) == 1:
    print(f"PROBE_ID={devs[0]}")
PY
		return 0
	fi
	if [ -n "${MOCK_LOG:-}" ]; then
		printf 'PROBE_MODE=mock\nPROBE_COUNT=0\nPROBE_ID=\n'
		return 0
	fi
	probe_py='
import sys, usb.core
MTK_IDS = {
    0x0E8D: {0x0003, 0x6000, 0x2000, 0x2001, 0x201D, 0x20FF, 0x3000},
    0x1004: {0x6000},
    0x22D9: {0x0006},
    0x0FCE: {0xF200, 0xD1E9, 0xD1E2, 0xD1EC, 0xD1DD},
}
devs = []
for d in (usb.core.find(find_all=True) or []):
    if d.idProduct in MTK_IDS.get(d.idVendor, ()):
        ports = ".".join(str(p) for p in (getattr(d, "port_numbers", None) or ()))
        bus = getattr(d, "bus", 0) or 0
        addr = getattr(d, "address", 0) or 0
        devs.append(f"{bus}:{addr}:{ports}:{d.idVendor:04x}:{d.idProduct:04x}")
print("PROBE_MODE=strict")
print(f"PROBE_COUNT={len(devs)}")
if len(devs) == 1:
    print(f"PROBE_ID={devs[0]}")
'
	if [ "$USE_SUDO" = 1 ]; then
		sudo "$MTK_PY" -c "$probe_py"
	else
		"$MTK_PY" -c "$probe_py"
	fi
}

check_usb_target() {
	PROBE_MODE="" PROBE_COUNT=0 PROBE_ID=""
	probe_out=$(probe_mtk_usb) || { printf 'install.sh: ERROR: USB device probe failed\n' >&2; return 1; }
	eval "$probe_out"
	if [ "$PROBE_COUNT" -gt 1 ]; then
		printf 'install.sh: ERROR: found %s MediaTek USB devices attached; disconnect other MediaTek devices before continuing\n' "$PROBE_COUNT" >&2
		return 1
	fi
	if [ "$DEVICE_VERIFIED" = 1 ] && [ "$PROBE_MODE" = "strict" ]; then
		if [ "$PROBE_COUNT" -ne 1 ]; then
			printf 'install.sh: ERROR: verified Solis Lite USB device disconnected before operation; aborting\n' >&2
			return 1
		fi
		if [ -n "$VERIFIED_USB_ID" ] && [ "$PROBE_ID" != "$VERIFIED_USB_ID" ]; then
			printf 'install.sh: ERROR: connected MediaTek USB device changed (%s != %s) since identification; refusing to continue on an unverified target\n' "$PROBE_ID" "$VERIFIED_USB_ID" >&2
			return 1
		fi
	fi
	return 0
}

verify_mtk_log_identity() {
	python3 - "$1" "$MTK_DIR/.state" "$VERIFIED_MEID" "$VERIFIED_CID" <<'PY' || die "hardware identity changed mid-session; refusing to continue"
import json, os, re, sys
log_p, state_p, want_meid, want_cid = sys.argv[1:5]
text = re.sub(r"\x1b\[[0-9;]*m", "", open(log_p, "r", encoding="utf-8", errors="replace").read())

for m in re.finditer(r"HW code:\s*0x([0-9a-fA-F]+)", text):
    if int(m.group(1), 16) not in (0x699, 0x6739):
        sys.exit(f"unexpected HW code 0x{m.group(1)} mid-session")
for m in re.finditer(r"\bCPU:\s*(.+)$", text, re.M):
    cpu_val = m.group(1).strip()
    if not cpu_val.startswith("MT6739"):
        sys.exit(f"unexpected MediaTek CPU {cpu_val!r} mid-session")
for m in re.finditer(r"ME_ID:\s*([0-9a-fA-F]+)", text):
    got = m.group(1).upper()
    if want_meid and got != want_meid:
        sys.exit("device ME_ID changed mid-session (different physical unit)")
for m in re.finditer(r"EMMC CID:\s*([0-9a-fA-F]+)", text):
    got = m.group(1).upper()
    if want_cid and got != want_cid:
        sys.exit("device EMMC CID changed mid-session (different physical unit)")

if os.path.isfile(state_p):
    try:
        st = json.load(open(state_p, "r", encoding="utf-8"))
    except Exception:
        st = {}
    hw = st.get("hwcode")
    if isinstance(hw, int) and hw not in (0x699, 0x6739):
        sys.exit(f"mtkclient .state hwcode changed to {hex(hw)}")
    st_meid = st.get("meid")
    if isinstance(st_meid, str) and want_meid and st_meid.upper() != want_meid:
        sys.exit("mtkclient .state ME_ID changed mid-session")
PY
}

run_mtk() {
	check_usb_target || return 1
	last_log="$WORK/mtk_last.txt"
	rc_file="$WORK/mtk_last.rc"
	rm -f "$rc_file"
	(
		sub_rc=0
		if [ "$USE_SUDO" = 1 ]; then
			(cd "$MTK_DIR" && sudo "$MTK_PY" mtk.py "$@") || sub_rc=$?
		else
			(cd "$MTK_DIR" && "$MTK_PY" mtk.py "$@") || sub_rc=$?
		fi
		printf '%s\n' "$sub_rc" > "$rc_file"
	) 2>&1 | tee "$last_log"
	rc=$(cat "$rc_file" 2>/dev/null || echo 1)
	if [ "$DEVICE_VERIFIED" = 1 ]; then
		verify_mtk_log_identity "$last_log" || return 1
	fi
	return "$rc"
}

take_ownership() { # take_ownership <file> <mode>
	f=$1 mode=$2
	if [ "$USE_SUDO" = 1 ]; then
		sudo chown "$(id -u):$(id -g)" "$f" 2>/dev/null || true
	fi
	chmod "$mode" "$f"
}

say "identifying connected device via read-only 'mtk.py printgpt'..."
printf '  If waiting in BROM: unplug USB, hold Power ~10 s to power off, then plug USB while holding Power.\n'
gpt_out="$WORK/printgpt.txt"
run_mtk printgpt || die "mtk.py printgpt failed (check USB cable, BROM mode, and permissions)"
cp "$WORK/mtk_last.txt" "$gpt_out"
id_vars=$(python3 - "$gpt_out" "$MTK_DIR/.state" <<'PY'
import hashlib, json, os, re, sys

text = re.sub(r"\x1b\[[0-9;]*m", "", open(sys.argv[1], "r", encoding="utf-8", errors="replace").read())
state_p = sys.argv[2]

hw_ok = False
for m in re.finditer(r"HW code:\s*0x([0-9a-fA-F]+)", text):
    code = int(m.group(1), 16)
    if code not in (0x699, 0x6739):
        sys.exit(f"unexpected MediaTek HW code 0x{code:x}, expected MT6739 (0x699)")
    hw_ok = True
for m in re.finditer(r"\bCPU:\s*(.+)$", text, re.M):
    cpu_val = m.group(1).strip()
    if not cpu_val.startswith("MT6739"):
        sys.exit(f"unexpected MediaTek CPU {cpu_val!r}, expected MT6739")
    hw_ok = True

meid = ""
cid = ""
m_meid = re.search(r"ME_ID:\s*([0-9a-fA-F]+)", text)
if m_meid:
    meid = m_meid.group(1).upper()
m_cid = re.search(r"EMMC CID:\s*([0-9a-fA-F]+)", text)
if m_cid:
    cid = m_cid.group(1).upper()

if os.path.isfile(state_p):
    try:
        st = json.load(open(state_p, "r", encoding="utf-8"))
    except Exception:
        st = {}
    hw = st.get("hwcode")
    if isinstance(hw, int):
        if hw not in (0x699, 0x6739):
            sys.exit(f"mtkclient .state reports non-MT6739 hwcode {hex(hw)}")
        hw_ok = True
    if not meid and isinstance(st.get("meid"), str) and st["meid"]:
        meid = st["meid"].upper()

if not hw_ok:
    sys.exit("device did not report MT6739 hardware identity (expected HW code 0x699 or CPU MT6739)")

pat = re.compile(r"^\s*([^\s:]+):\s+Offset\s+0x([0-9a-fA-F]+),\s+Length\s+0x([0-9a-fA-F]+),", re.M)
entries = [(m.group(1), int(m.group(2), 16), int(m.group(3), 16)) for m in pat.finditer(text)]

EXPECTED_ORDER = [
    ("boot_para",   0x00008000, 0x00100000),
    ("recovery",    0x00108000, 0x01800000),
    ("para",        0x01908000, 0x00080000),
    ("expdb",       0x01988000, 0x01400000),
    ("frp",         0x02d88000, 0x00100000),
    ("nvcfg",       0x02e88000, 0x00800000),
    ("nvdata",      0x03688000, 0x02000000),
    ("metadata",    0x05688000, 0x02000000),
    ("protect1",    0x07688000, 0x00800000),
    ("protect2",    0x07e88000, 0x00978000),
    ("seccfg",      0x08800000, 0x00800000),
    ("sec1",        0x09000000, 0x00200000),
    ("proinfo",     0x09200000, 0x00300000),
    ("md1img",      0x09500000, 0x04000000),
    ("md1dsp",      0x0d500000, 0x01000000),
    ("spmfw",       0x0e500000, 0x00100000),
    ("mcupmfw",     0x0e600000, 0x00100000),
    ("gz1",         0x0e700000, 0x01000000),
    ("gz2",         0x0f700000, 0x01000000),
    ("nvram",       0x10700000, 0x00500000),
    ("lk",          0x10c00000, 0x00100000),
    ("lk2",         0x10d00000, 0x00100000),
    ("loader_ext1", 0x10e00000, 0x00010000),
    ("loader_ext2", 0x10e10000, 0x00010000),
    ("boot",        0x10e20000, 0x01800000),
    ("logo",        0x12620000, 0x00800000),
    ("odmdtbo",     0x12e20000, 0x01000000),
    ("tee1",        0x13e20000, 0x00500000),
    ("tee2",        0x14320000, 0x00ce0000),
    ("vendor",      0x15000000, 0x1c800000),
    ("system",      0x31800000, 0x40000000),
    ("cache",       0x71800000, 0x07000000),
    ("userdata",    0x78800000, 0x1587fbe00),
    ("flashinfo",   0x1d0ffbe00, 0x01000000),
]

if len(entries) != len(EXPECTED_ORDER):
    sys.exit(f"expected {len(EXPECTED_ORDER)} GPT partitions, found {len(entries)}")
for idx, (got, want) in enumerate(zip(entries, EXPECTED_ORDER), 1):
    if got != want:
        sys.exit(f"GPT partition #{idx} mismatch: got {got}, expected {want}")

unit_hash = hashlib.sha256(f"{meid}:{cid}".encode("ascii")).hexdigest() if (meid or cid) else ""
print(f"VERIFIED_MEID={meid}")
print(f"VERIFIED_CID={cid}")
print(f"VERIFIED_UNIT_HASH={unit_hash}")
PY
) || die "connected device does NOT match the exact ordered Skyroam Solis Lite (S018L) MT6739 34-partition layout; ZERO bytes written"
eval "$id_vars"

PROBE_MODE="" PROBE_COUNT=0 PROBE_ID=""
probe_out=$(probe_mtk_usb) || die "USB device probe failed after printgpt"
eval "$probe_out"
if [ "$PROBE_COUNT" -gt 1 ]; then
	die "found $PROBE_COUNT MediaTek USB devices after printgpt; ZERO bytes written"
fi
if [ "$PROBE_MODE" = "strict" ]; then
	[ "$PROBE_COUNT" -eq 1 ] || die "verified Solis Lite USB device disappeared right after printgpt; ZERO bytes written"
	VERIFIED_USB_ID="$PROBE_ID"
fi
DEVICE_VERIFIED=1
printf '  ok   verified MT6739 S018L target (exact ordered 34-partition GPT)\n'

# If an existing backup suppressed the pre-connect backup prompt, verify it belongs to THIS unit
if [ "$MODE" = "full" ] && [ "$ASSUME_YES" != 1 ] && [ -t 0 ] && [ -n "$BACKUP_CHECKED_DIR" ] && [ -n "$VERIFIED_UNIT_HASH" ]; then
	saved_uid=$(cat "$BACKUP_CHECKED_DIR/.unit-id" 2>/dev/null || true)
	if [ -z "$saved_uid" ] || [ "$saved_uid" != "$VERIFIED_UNIT_HASH" ]; then
		unit_backup_dst=$(fresh_backup_dir)
		printf '\nWARNING: Verified backup at %s does NOT match the connected Solis Lite unit ID.\n' "$BACKUP_CHECKED_DIR"
		printf 'Run ./backup.sh --dir %s first to back up THIS unit before overwriting userdata? [Y/n]: ' "$unit_backup_dst"
		IFS= read -r ub_ans || die "aborted (zero bytes written)"
		case "$ub_ans" in
		""|y|Y|yes|YES)
			set -- "$REPO_DIR/backup.sh" --dir "$unit_backup_dst" --mtk-dir "$MTK_DIR"
			[ -z "$MTK_PY" ] || set -- "$@" --mtk-python "$MTK_PY"
			if [ "$USE_SUDO" = 1 ]; then set -- "$@" --sudo; else set -- "$@" --no-sudo; fi
			"$@" || die "backup did not complete (zero bytes written)" ;;
		n|N|no|NO)
			printf 'Continuing without a matching unit backup.\n' ;;
		*) die "aborted (zero bytes written)" ;;
		esac
	fi
fi

# ---------------------------------------------------------------------------
# 6. Show verified target & asset summary, confirm before writing
# ---------------------------------------------------------------------------
printf '\nReady to flash verified Skyroam Solis Lite release r%s (%s mode):\n' "$SIGNED_REV" "$MODE"
printf '  Target:   verified S018L (34-partition MT6739 GPT)\n'
printf '  recovery: %s (%s bytes, sha256 %.16s...)\n' "$BOOT_NAME" "$BOOT_BYTES" "$got_boot_sha"
printf '  boot:     %s (%s bytes, sha256 %.16s...)\n' "$BOOT_NAME" "$BOOT_BYTES" "$got_boot_sha"
if [ "$MODE" = "full" ]; then
	printf '  userdata: %s (%s bytes, sha256 %.16s...) [REPLACES EXISTING USERDATA]\n' "$RAW_NAME" "$RAW_BYTES" "$RAW_SHA"
	printf '  Readback: mandatory exact verification of recovery, boot, and all written userdata bytes\n'
else
	printf '  userdata: untouched (boot-only update)\n'
	printf '  Readback: mandatory exact verification of recovery and boot\n'
fi

if [ "$ASSUME_YES" != 1 ]; then
	printf '\nType "yes" to flash the verified Solis Lite: '
	IFS= read -r ans || die "aborted"
	[ "$ans" = "yes" ] || die "aborted (zero bytes written)"
fi

# ---------------------------------------------------------------------------
# 7. Sequential write + mandatory readback verification (stop on first error)
# ---------------------------------------------------------------------------
verify_prefix() { # verify_prefix <expected_file> <readback_file> <expected_bytes> <min_readback_bytes> <label>
	python3 - "$1" "$2" "$3" "$4" "$5" <<'PY'
import hashlib, os, sys
exp_path, rb_path, exp_len, min_rb, label = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
if not os.path.isfile(rb_path):
    sys.exit(f"{label}: readback file was not created ({rb_path})")
rb_sz = os.path.getsize(rb_path)
if rb_sz < min_rb:
    sys.exit(f"{label}: readback truncated ({rb_sz} bytes < expected {min_rb} bytes)")
h1, h2 = hashlib.sha256(), hashlib.sha256()
rem = exp_len
with open(exp_path, "rb") as f1, open(rb_path, "rb") as f2:
    while rem > 0:
        n = min(1 << 20, rem)
        b1, b2 = f1.read(n), f2.read(n)
        if len(b1) != n or len(b2) != n:
            sys.exit(f"{label}: unexpected EOF during byte comparison")
        if b1 != b2:
            sys.exit(f"{label}: readback bytes DO NOT MATCH flashed image!")
        h1.update(b1)
        h2.update(b2)
        rem -= n
assert h1.hexdigest() == h2.hexdigest()
print(f"  ok   {label} readback verified byte-for-byte ({exp_len} bytes, sha256 {h1.hexdigest()[:16]}...)")
PY
}

# Step 7a: recovery (write -> readback -> verify BEFORE touching boot!)
say "[1/$([ "$MODE" = full ] && echo 3 || echo 2)] writing recovery slot ($BOOT_NAME)..."
run_mtk w recovery "$WORK/$BOOT_NAME" || die "mtk.py w recovery failed (boot and userdata were NOT touched)"
rb_rec="$WORK/rb_recovery.img"
: > "$rb_rec" && chmod 600 "$rb_rec"
say "verifying recovery slot readback..."
run_mtk r recovery "$rb_rec" || die "mtk.py r recovery failed (boot and userdata were NOT touched)"
take_ownership "$rb_rec" 600
verify_prefix "$WORK/$BOOT_NAME" "$rb_rec" "$BOOT_BYTES" "$BOOT_BYTES" "recovery" ||
	die "recovery readback verification FAILED (boot and userdata were NOT touched; refusing to continue)"
rm -f "$rb_rec"

# Step 7b: boot (write -> readback -> verify BEFORE touching userdata!)
# Append a fresh 2048-byte random USB-flash stamp immediately after the
# canonical Android boot image (ignored by LK, read by boot-apply) so USB
# rollbacks even to the exact same release tag automatically disarm any stale
# boot-apply.meta on userdata.
say "[2/$([ "$MODE" = full ] && echo 3 || echo 2)] writing boot slot ($BOOT_NAME)..."
[ $((BOOT_BYTES + 2048)) -le "$BOOT_SLOT_BYTES" ] ||
	die "boot image ($BOOT_BYTES bytes) leaves no 2048-byte tail page for USB rollback stamp (slot is $BOOT_SLOT_BYTES bytes)"
boot_flash_img="$WORK/boot-stamped.img"
boot_flash_bytes=$((BOOT_BYTES + 2048))
python3 - "$WORK/$BOOT_NAME" "$boot_flash_img" <<'PY' || die "failed to prepare stamped boot image"
import os, sys
src, dst = sys.argv[1], sys.argv[2]
with open(src, "rb") as fi, open(dst, "wb") as fo:
    while True:
        buf = fi.read(1 << 20)
        if not buf:
            break
        fo.write(buf)
    stamp = ("SOLIS-USB-STAMP=" + os.urandom(32).hex() + "\n").encode("ascii")
    fo.write(stamp + b"\x00" * (2048 - len(stamp)))
PY
run_mtk w boot "$boot_flash_img" || { rm -f "$WORK/boot-stamped.img"; die "mtk.py w boot failed (recovery is verified good; userdata was NOT touched)"; }
rb_boot="$WORK/rb_boot.img"
: > "$rb_boot" && chmod 600 "$rb_boot"
say "verifying boot slot readback..."
run_mtk r boot "$rb_boot" || { rm -f "$WORK/boot-stamped.img" "$rb_boot"; die "mtk.py r boot failed (recovery is verified good; userdata was NOT touched)"; }
take_ownership "$rb_boot" 600
verify_prefix "$boot_flash_img" "$rb_boot" "$boot_flash_bytes" "$boot_flash_bytes" "boot" || {
	rm -f "$WORK/boot-stamped.img" "$rb_boot"
	die "boot readback verification FAILED (recovery is verified good; userdata was NOT touched; refusing to continue)"
}
rm -f "$rb_boot" "$WORK/boot-stamped.img"

# Step 7c: userdata (full mode only: write -> mandatory exact readback -> verify BEFORE reset!)
if [ "$MODE" = "full" ]; then
	say "[3/3] writing userdata ($RAW_NAME, $((RAW_BYTES / 1048576)) MiB)..."
	run_mtk w userdata "$RAW_PATH" || die "mtk.py w userdata failed (recovery and boot are verified; refusing to reset)"
	rb_ud="$WORK/rb_userdata.img"
	: > "$rb_ud" && chmod 600 "$rb_ud"
	if [ "$VERIFY_FULL_USERDATA" = 1 ]; then
		say "verifying full userdata partition readback (5.38 GiB)..."
		run_mtk r userdata "$rb_ud" || die "mtk.py r userdata failed (refusing to reset)"
		take_ownership "$rb_ud" 600
		verify_prefix "$RAW_PATH" "$rb_ud" "$RAW_BYTES" "$USERDATA_BYTES" "userdata (full partition)" ||
			die "userdata readback verification FAILED (refusing to reset)"
	else
		len_hex=$(printf '0x%x' "$RAW_BYTES")
		say "verifying written userdata bytes via readback (--length $len_hex, $((RAW_BYTES / 1048576)) MiB)..."
		run_mtk r userdata "$rb_ud" --length "$len_hex" || die "mtk.py r userdata --length $len_hex failed (refusing to reset)"
		take_ownership "$rb_ud" 600
		verify_prefix "$RAW_PATH" "$rb_ud" "$RAW_BYTES" "$RAW_BYTES" "userdata (written image)" ||
			die "userdata readback verification FAILED (refusing to reset)"
	fi
	rm -f "$rb_ud"
fi

say "all written partitions verified byte-for-byte; resetting device out of BROM..."
run_mtk reset

# ---------------------------------------------------------------------------
# 8. Mode-, revision-, and OS-accurate post-flash instructions
# ---------------------------------------------------------------------------
printf '\n================================================================\n'
printf 'Flash complete and verified! (Release r%s, %s mode)\n' "$SIGNED_REV" "$MODE"
printf '================================================================\n\n'
printf '1. Boot the Solis Lite:\n'
printf '   - Unplug the USB cable for ~2 seconds.\n'
printf '   - Hold Power (~2-3 s) until the white LED ring lights up, then release.\n'
printf '   - Wait ~15 seconds for Debian to boot, then plug USB back in.\n\n'

printf '2. Connect from your computer:\n'
if [ "$HOST_OS" = "Darwin" ]; then
	printf '   - macOS USB serial console (built-in driver, no password):\n'
	printf '       screen /dev/cu.usbmodem* 115200   # press Enter once\n\n'
else
	printf '   - Linux USB Ethernet:\n'
	printf '       ssh -o PubkeyAuthentication=no solis@172.16.42.1\n'
	printf '   - Fallback USB serial console (root shell, no password):\n'
	printf '       screen /dev/ttyACM0 115200        # press Enter once\n\n'
fi

if [ "$MODE" = "boot-only" ]; then
	printf '3. Boot / kernel update complete (existing userdata was preserved):\n'
	printf '   - Confirm the running kernel:  uname -r\n'
	printf '   - If upgrading from an older release (e.g. r25), cancel any legacy timer if present\n'
	printf '     (sudo touch /run/stay-up) and update userspace packages to match:\n'
	printf '       sudo apt update && sudo apt full-upgrade\n'
elif [ "$SIGNED_REV" -ge 27 ]; then
	printf '3. First-time setup (inside the Solis Lite):\n'
	printf '   - Root filesystem automatically expands to all 5.3 GiB on first boot (verify: df -h /).\n'
	printf '   - Run the guided setup wizard (password, Wi-Fi, SSH keys, Wi-Fi SSH, charging, LEDs):\n'
	printf '       solis setup\n'
	printf '   - Pull future updates anytime:\n'
	printf '       solis upgrade\n\n'
	printf 'Power button:\n'
	printf '   - Short press (< 1 s): animated battery gauge on the 8 white LEDs\n'
	printf '   - Hold 3 s:            clean shutdown (release when red LED blinks)\n'
	printf '   - Hold ~10 s:          hardware emergency reset\n'
elif [ "$SIGNED_REV" -ge 26 ]; then
	printf '3. First-time setup (inside the Solis Lite):\n'
	printf '   - Root filesystem automatically expands to all 5.3 GiB on first boot (verify: df -h /).\n'
	printf '   - Run the guided setup wizard (password, Wi-Fi, GitHub SSH keys, Wi-Fi SSH, charging, LEDs):\n'
	printf '       sudo solis setup\n'
	printf '   - Pull future updates anytime:\n'
	printf '       sudo apt update && sudo apt full-upgrade\n\n'
	printf 'Power button:\n'
	printf '   - Short press (< 1 s): animated battery gauge on the 8 white LEDs\n'
	printf '   - Hold 3 s:            clean shutdown (release when red LED blinks)\n'
	printf '   - Hold ~10 s:          hardware emergency reset\n'
else
	printf '3. First-time setup (legacy r%s release):\n' "$SIGNED_REV"
	printf '   - Cancel the 600 s bring-up reboot timer first:\n'
	printf '       sudo touch /run/stay-up && sudo touch /etc/solis/disable-failsafe\n'
	printf '   - Expand root filesystem to 5.3 GiB:\n'
	printf '       sudo solis-grow-root\n'
	printf '   - Configure Wi-Fi or USB host uplink, then upgrade to the latest release:\n'
	printf '       sudo apt update && sudo apt full-upgrade\n'
	printf '   - Power off cleanly via SSH/serial with: sudo systemctl poweroff\n'
fi
