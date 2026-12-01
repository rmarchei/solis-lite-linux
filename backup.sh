#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Full stock eMMC backup, bootloader unlock, and verified restore helper for
# the Skyroam Solis Lite (S018L / MT6739). Works on Linux and macOS.
#
# Always verifies the connected device's exact 34-partition S018L GPT geometry
# via read-only `mtk.py printgpt` before dumping, unlocking, or restoring.
set -eu

REPO_DIR=$(cd "$(dirname "$0")" && pwd)
HOST_OS=$(uname -s)

OUT_DIR="$REPO_DIR/dump"
MTK_DIR="$REPO_DIR/mtkclient"
MTK_PY=""
USE_SUDO="auto"
DO_UNLOCK=1
DO_RESTORE=0
FORCE=0
ASSUME_YES=0

# Exact S018L (MT6739, 8 GB eMMC) GPT offsets and lengths in bytes
S018L_PARTS="
boot_para:0x0000000000008000:0x0000000000100000
recovery:0x0000000000108000:0x0000000001800000
para:0x0000000001908000:0x0000000000080000
nvcfg:0x0000000002e88000:0x0000000000800000
nvdata:0x0000000003688000:0x0000000002000000
protect1:0x0000000007688000:0x0000000000800000
protect2:0x0000000007e88000:0x0000000000978000
seccfg:0x0000000008800000:0x0000000000800000
proinfo:0x0000000009200000:0x0000000000300000
nvram:0x0000000010700000:0x0000000000500000
lk:0x0000000010c00000:0x0000000000100000
lk2:0x0000000010d00000:0x0000000000100000
boot:0x0000000010e20000:0x0000000001800000
logo:0x0000000012620000:0x0000000000800000
odmdtbo:0x0000000012e20000:0x0000000001000000
tee1:0x0000000013e20000:0x0000000000500000
tee2:0x0000000014320000:0x0000000000ce0000
vendor:0x0000000015000000:0x000000001c800000
system:0x0000000031800000:0x0000000040000000
userdata:0x0000000078800000:0x00000001587fbe00
"

BACKUP_LIST="boot_para recovery para nvcfg nvdata protect1 protect2 seccfg proinfo nvram lk lk2 boot logo odmdtbo tee1 tee2 vendor system userdata"
RESTORE_LIST="recovery boot vendor system userdata"

usage() {
	cat >&2 <<'EOF'
Usage: ./backup.sh [options]

Backs up all stock Skyroam Solis Lite (S018L) partitions (including userdata,
boot, recovery, system, vendor, and per-unit NVRAM) into ./dump (mode 0700),
verifies exact sizes and SHA-256 checksums, and optionally unlocks the
bootloader so Debian can be flashed.

Options:
  --dir DIR            Backup directory (default: ./dump)
  --no-unlock          Back up only; do not unlock the bootloader
  --restore            Restore verified stock backup from --dir (incl. userdata)
  --force              Allow overwriting an existing backup in --dir
  --mtk-dir DIR        Path to mtkclient checkout (default: ./mtkclient)
  --mtk-python PATH    Python interpreter for mtkclient (default: ./venv/bin/python or python3)
  --sudo / --no-sudo   Force or disable sudo for mtk.py (default: sudo on Linux, no sudo on macOS)
  --yes                Skip interactive confirmations (GPT check is NEVER skipped)
  -h, --help           Show this help
EOF
	exit 2
}

say() { printf '==> %s\n' "$*"; }
die() { printf 'backup.sh: ERROR: %s\n' "$*" >&2; exit 1; }

MTK_DIR_CUSTOM=0
MTK_PY_CUSTOM=0
while [ $# -gt 0 ]; do
	case "$1" in
	--dir)        [ $# -ge 2 ] || usage; OUT_DIR=$2; shift 2 ;;
	--no-unlock)  DO_UNLOCK=0; shift ;;
	--restore)    DO_RESTORE=1; shift ;;
	--force)      FORCE=1; shift ;;
	--mtk-dir)    [ $# -ge 2 ] || usage; MTK_DIR=$2; MTK_DIR_CUSTOM=1; shift 2 ;;
	--mtk-python) [ $# -ge 2 ] || usage; MTK_PY=$2; MTK_PY_CUSTOM=1; shift 2 ;;
	--sudo)       USE_SUDO=1; shift ;;
	--no-sudo)    USE_SUDO=0; shift ;;
	--yes)        ASSUME_YES=1; shift ;;
	-h|--help)    usage ;;
	*)            printf 'backup.sh: unknown option: %s\n' "$1" >&2; usage ;;
	esac
done

case "$OUT_DIR" in
*,*) die "--dir path must not contain a comma (mtkclient splits arguments on commas): $OUT_DIR" ;;
esac

if [ "$USE_SUDO" = "auto" ]; then
	if [ "$HOST_OS" = "Linux" ] && [ "$(id -u)" != "0" ]; then
		USE_SUDO=1
	else
		USE_SUDO=0
	fi
fi

command -v python3 >/dev/null 2>&1 || die "python3 is required"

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

check_free_bytes() { # check_free_bytes <dir> <min_bytes> <label>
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

# Auto-bootstrap pinned mtkclient + ./venv on first run when using default paths
if [ "$MTK_DIR_CUSTOM" = 0 ] && [ "$MTK_PY_CUSTOM" = 0 ] && [ -z "${SOLIS_NO_AUTO_SETUP:-}" ] && [ -x "$REPO_DIR/setup.sh" ]; then
	if [ ! -f "$MTK_DIR/mtk.py" ] || [ ! -x "$REPO_DIR/venv/bin/python" ]; then
		"$REPO_DIR/setup.sh" || die "automatic mtkclient setup failed"
	fi
fi

# Resolve mtkclient + Python upfront (preserve venv symlink via abs_path!)
if [ -n "$MTK_PY" ]; then
	if [ ! -x "$MTK_PY" ]; then
		found=$(command -v "$MTK_PY" 2>/dev/null || true)
		[ -n "$found" ] && [ -x "$found" ] || die "--mtk-python not executable: $MTK_PY"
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

[ -f "$MTK_DIR/mtk.py" ] || die "mtkclient not found at $MTK_DIR/mtk.py (run './setup.sh' first)"
MTK_DIR=$(resolve_path "$MTK_DIR")
if [ "$USE_SUDO" = 1 ]; then
	command -v sudo >/dev/null 2>&1 || die "sudo is required on Linux (or pass --no-sudo if udev rules are configured)"
fi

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
		die "mtkclient Python dependencies missing in $MTK_PY (run './setup.sh' first)"
	fi
fi

DEVICE_VERIFIED=0
VERIFIED_USB_ID=""
VERIFIED_MEID=""
VERIFIED_CID=""
VERIFIED_UNIT_HASH=""

probe_mtk_usb() {
	# Probe attached MediaTek USB targets matching mtkclient's exact usb_ids.py VID/PID table.
	# Supports SOLIS_USB_PROBE_FILE (JSON array) for offline tests.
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
print(f"PROBE_MODE=strict")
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
	probe_out=$(probe_mtk_usb) || { printf 'backup.sh: ERROR: USB device probe failed\n' >&2; return 1; }
	eval "$probe_out"
	if [ "$PROBE_COUNT" -gt 1 ]; then
		printf 'backup.sh: ERROR: found %s MediaTek USB devices attached; disconnect other MediaTek devices before continuing\n' "$PROBE_COUNT" >&2
		return 1
	fi
	if [ "$DEVICE_VERIFIED" = 1 ] && [ "$PROBE_MODE" = "strict" ]; then
		if [ "$PROBE_COUNT" -ne 1 ]; then
			printf 'backup.sh: ERROR: verified Solis Lite USB device disconnected before operation; aborting\n' >&2
			return 1
		fi
		if [ -n "$VERIFIED_USB_ID" ] && [ "$PROBE_ID" != "$VERIFIED_USB_ID" ]; then
			printf 'backup.sh: ERROR: connected MediaTek USB device changed (%s != %s) since identification; refusing to continue on an unverified target\n' "$PROBE_ID" "$VERIFIED_USB_ID" >&2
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

WORK=$(mktemp -d "${TMPDIR:-/tmp}/solis-backup.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

verify_s018l_gpt() {
	say "identifying connected device via read-only 'mtk.py printgpt'..."
	printf '  If waiting in BROM: unplug USB, hold Power ~10 s to power off, then plug USB while holding Power.\n'
	gpt_out="$WORK/printgpt.txt"
	run_mtk printgpt || die "mtk.py printgpt failed"
	cp "$WORK/mtk_last.txt" "$gpt_out"
	id_vars=$(python3 - "$gpt_out" "$MTK_DIR/.state" <<'PY'
import hashlib, json, os, re, sys

text = re.sub(r"\x1b\[[0-9;]*m", "", open(sys.argv[1], "r", encoding="utf-8", errors="replace").read())
state_p = sys.argv[2]

# 1. Positive MT6739 hardware identity check (printgpt output or DA .state)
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

# 2. Exact ordered 34-partition S018L GPT validation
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
	) || die "connected device does NOT match the exact ordered Skyroam Solis Lite (S018L) MT6739 34-partition layout; refusing to proceed"
	eval "$id_vars"
	# Bind subsequent operations to the exact USB topology seen right after printgpt
	PROBE_MODE="" PROBE_COUNT=0 PROBE_ID=""
	probe_out=$(probe_mtk_usb) || die "USB device probe failed after printgpt"
	eval "$probe_out"
	if [ "$PROBE_COUNT" -gt 1 ]; then
		die "found $PROBE_COUNT MediaTek USB devices after printgpt; refusing to continue"
	fi
	if [ "$PROBE_MODE" = "strict" ]; then
		[ "$PROBE_COUNT" -eq 1 ] || die "verified Solis Lite USB device disappeared right after printgpt; refusing to continue"
		VERIFIED_USB_ID="$PROBE_ID"
	fi
	DEVICE_VERIFIED=1
	printf '  ok   verified MT6739 S018L target (exact ordered 34-partition GPT)\n'
}

expected_part_len() {
	python3 - "$1" <<'PY'
import sys
sizes = {
    "boot_para": 0x00100000, "recovery": 0x01800000, "para": 0x00080000,
    "nvcfg": 0x00800000, "nvdata": 0x02000000, "protect1": 0x00800000,
    "protect2": 0x00978000, "seccfg": 0x00800000, "proinfo": 0x00300000,
    "nvram": 0x00500000, "lk": 0x00100000, "lk2": 0x00100000,
    "boot": 0x01800000, "logo": 0x00800000, "odmdtbo": 0x01000000,
    "tee1": 0x00500000, "tee2": 0x00ce0000, "vendor": 0x1c800000,
    "system": 0x40000000, "userdata": 0x1587fbe00,
}
print(sizes[sys.argv[1]])
PY
}

if [ "$DO_RESTORE" = 1 ]; then
	OUT_DIR=$(resolve_path "$OUT_DIR")
	[ -f "$OUT_DIR/SHA256SUMS" ] || die "missing $OUT_DIR/SHA256SUMS (cannot restore without verified backup)"
	RESTORE_TMP=$(mktemp -d "$OUT_DIR/.solis-restore.XXXXXX")
	trap 'rm -rf "$WORK" "$RESTORE_TMP"' EXIT
	check_free_bytes "$RESTORE_TMP" 6000000000 "restore readback verification of userdata"
	say "verifying backup integrity and exact partition sizes in $OUT_DIR..."
	python3 - "$OUT_DIR" "$RESTORE_LIST seccfg" <<'PY' || die "backup checksum/size verification failed; refusing to restore (zero bytes written)"
import hashlib, os, sys
d = sys.argv[1]
need = sys.argv[2].split()
sizes = {
    "recovery": 0x01800000, "boot": 0x01800000, "seccfg": 0x00800000,
    "vendor": 0x1c800000, "system": 0x40000000, "userdata": 0x1587fbe00,
}
sums = {}
for line in open(os.path.join(d, "SHA256SUMS"), "r", encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    h, fn = line.split(None, 1)
    sums[fn] = h.lower()
for p in need:
    fn = f"{p}.bin"
    if fn not in sums:
        sys.exit(f"missing {fn} in SHA256SUMS")
    fp = os.path.join(d, fn)
    if not os.path.isfile(fp):
        sys.exit(f"missing backup file {fp}")
    got_sz = os.path.getsize(fp)
    if got_sz != sizes[p]:
        sys.exit(f"size mismatch on {fn}: got {got_sz} bytes, expected exact S018L {p} size {sizes[p]} bytes")
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    if h.hexdigest() != sums[fn]:
        sys.exit(f"SHA-256 mismatch on {fn}")
print("  ok   all restore partition images verified (exact sizes and SHA-256)")
PY
	verify_s018l_gpt
	if [ -f "$OUT_DIR/.unit-id" ] && [ -n "$VERIFIED_UNIT_HASH" ]; then
		saved_uid=$(cat "$OUT_DIR/.unit-id" 2>/dev/null || true)
		if [ -n "$saved_uid" ] && [ "$saved_uid" != "$VERIFIED_UNIT_HASH" ]; then
			die "backup at $OUT_DIR was taken from a DIFFERENT Solis Lite unit (unit ID mismatch); refusing to restore"
		fi
	fi
	printf '\nAbout to restore stock Android partitions from %s:\n' "$OUT_DIR"
	printf '  Partitions: %s\n' "$RESTORE_LIST"
	printf '  (Per-unit NVRAM/proinfo are left untouched. After restore you can re-lock seccfg.)\n'
	if [ "$ASSUME_YES" != 1 ]; then
		printf 'Type "yes" to restore stock Android onto the connected S018L: '
		IFS= read -r ans || die "aborted"
		[ "$ans" = "yes" ] || die "aborted"
	fi
	for part in $RESTORE_LIST; do
		src="$OUT_DIR/${part}.bin"
		want_sz=$(file_size "$src")
		want_sha=$(sha256_file "$src")
		rb="$RESTORE_TMP/rb_${part}.bin"
		say "restoring $part ($want_sz bytes)..."
		run_mtk w "$part" "$src"
		say "verifying readback of $part..."
		: > "$rb" && chmod 600 "$rb"
		run_mtk r "$part" "$rb"
		[ -f "$rb" ] || die "readback of $part produced no file"
		take_ownership "$rb" 600
		got_sz=$(file_size "$rb")
		[ "$got_sz" = "$want_sz" ] || die "readback size mismatch on $part ($got_sz != $want_sz)"
		got_sha=$(sha256_file "$rb")
		[ "$got_sha" = "$want_sha" ] || die "readback SHA-256 mismatch on $part ($got_sha != $want_sha)"
		rm -f "$rb"
		printf '  ok   %s verified byte-for-byte\n' "$part"
	done
	printf '\nAll stock partitions restored and verified.\n'
	printf 'Optional: to relock the bootloader, run: %s mtk.py da seccfg lock\n' "$MTK_PY"
	say "resetting device..."
	run_mtk reset
	printf 'Restore complete! Unplug USB for ~2 s, then hold Power ~3 s to boot stock Android.\n'
	exit 0
fi

# --- Backup path ---
if [ -f "$OUT_DIR/SHA256SUMS" ] && [ "$FORCE" != 1 ]; then
	die "a verified backup already exists at $OUT_DIR/SHA256SUMS (refusing to overwrite; pass --force to replace)"
fi

check_free_bytes "$OUT_DIR" 8053063680 "full stock eMMC backup (incl. 5.38 GiB userdata)"
verify_s018l_gpt

printf '\nAbout to back up ALL stock partitions (including 5.38 GiB userdata) into:\n'
printf '  %s (mode 0700 - private; contains per-unit NVRAM/IMEI/MACs, NEVER commit or share)\n' "$OUT_DIR"
if [ "$DO_UNLOCK" = 1 ]; then
	printf '  After the backup is checksum-verified, the bootloader will be unlocked (seccfg unlock).\n'
fi
if [ "$ASSUME_YES" != 1 ]; then
	printf 'Type "yes" to start the backup: '
	IFS= read -r ans || die "aborted"
	[ "$ans" = "yes" ] || die "aborted"
fi

umask 077
mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"
OUT_DIR=$(resolve_path "$OUT_DIR")

tmp_sums="$WORK/SHA256SUMS"
: > "$tmp_sums"

for part in $BACKUP_LIST; do
	dst="$OUT_DIR/${part}.bin"
	want_sz=$(expected_part_len "$part")
	say "backing up $part ($((want_sz / 1048576)) MiB)..."
	rm -f "$dst"
	: > "$dst" && chmod 600 "$dst"
	run_mtk r "$part" "$dst"
	[ -f "$dst" ] || die "mtk.py r $part produced no file"
	take_ownership "$dst" 600
	got_sz=$(file_size "$dst")
	[ "$got_sz" = "$want_sz" ] || die "$part dump size mismatch: got $got_sz bytes, expected $want_sz bytes"
	h=$(sha256_file "$dst")
	printf '%s  %s.bin\n' "$h" "$part" >> "$tmp_sums"
	printf '  ok   %s.bin (%s bytes, sha256 %.16s...)\n' "$part" "$got_sz" "$h"
done

chmod 600 "$tmp_sums"
mv -f "$tmp_sums" "$OUT_DIR/SHA256SUMS"
if [ -n "$VERIFIED_UNIT_HASH" ]; then
	printf '%s\n' "$VERIFIED_UNIT_HASH" > "$WORK/unit-id"
	chmod 600 "$WORK/unit-id"
	mv -f "$WORK/unit-id" "$OUT_DIR/.unit-id"
fi
printf '\nBackup complete and verified: %s/SHA256SUMS (%s partitions incl. userdata)\n' "$OUT_DIR" "$(wc -l < "$OUT_DIR/SHA256SUMS" | tr -d ' ')"
printf 'KEEP THIS DIRECTORY SAFE AND PRIVATE (never share or commit it).\n'

if [ "$DO_UNLOCK" = 1 ]; then
	say "unlocking bootloader (mtk.py da seccfg unlock)..."
	unlock_out="$WORK/unlock.txt"
	run_mtk da seccfg unlock || die "mtk.py da seccfg unlock failed"
	cp "$WORK/mtk_last.txt" "$unlock_out"
	if grep -q "Successfully wrote seccfg" "$unlock_out"; then
		printf '  ok   bootloader unlocked (seccfg written)\n'
	elif grep -qi "already unlocked" "$unlock_out"; then
		printf '  ok   bootloader reports already unlocked\n'
	else
		die "mtk.py da seccfg unlock did not confirm unlock (refusing to claim success)"
	fi
fi

printf '\nNext step: ./install.sh\n'
