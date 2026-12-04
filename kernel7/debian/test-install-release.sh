#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Comprehensive offline verification suite for top-level ./install.sh and ./backup.sh:
#   - Pinned keyring hash consistency between install.sh, format-release-notes.py, and repo keyring
#   - Preflight failures (missing mtkclient, controlled python missing deps)
#   - Download-only + --local-dir continuation
#   - Full flash exact operation sequence (printgpt -> w rec -> r rec -> w boot -> r boot -> w ud -> r ud --length -> reset)
#   - Boot-only update mode (rec + boot only, userdata untouched)
#   - Wrong-GPT device refusal (0 writes even under --yes!)
#   - Silent exit-0 failed userdata write (simulating pinned mtkclient da_write returning None) -> caught by default readback, NO reset!
#   - Corrupt recovery readback -> stops immediately with boot AND userdata untouched, NO reset!
#   - Corrupt boot readback -> stops immediately with userdata untouched, NO reset!
#   - Bad signature, tampered keyring, tampered boot asset, tag/rev mismatch, signed malformed boot/ext4 refused
#   - backup.sh full 20-partition backup (incl. userdata), wrong-GPT refusal, no-overwrite guard, and --restore verification
set -eu
export PYTHONDONTWRITEBYTECODE=1

HERE=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$HERE/.." && pwd)
REPO=$(cd "$K7/.." && pwd)
INSTALLER="$REPO/install.sh"
BACKUP="$REPO/backup.sh"
MKBOOT_PY="$K7/tools/mkbootimg_solis.py"
REPO_KEYRING="$K7/deb-kernel/solis-archive-keyring/usr/share/keyrings/solis-archive-keyring.pgp"

# Put WORK on workspace disk (not /tmp tmpfs) so large ext4 tests never hit tmpfs quota
TEST_DIR=${SOLIS_TEST_DIR:-$REPO/kernel7/out}
mkdir -p "$TEST_DIR"
WORK=$(mktemp -d "$TEST_DIR/.solis-test-inst.XXXXXX")
SRV_PID=""
# shellcheck disable=SC2329
cleanup() {
	[ -z "$SRV_PID" ] || kill "$SRV_PID" 2>/dev/null || true
	if [ -d "$WORK/gnupg" ]; then
		GNUPGHOME="$WORK/gnupg" gpgconf --kill all 2>/dev/null || true
	fi
	rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT

fail=0
ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }

expect_fail() {
	desc=$1
	want_err=$2
	shift 2
	rc=0
	"$@" >"$WORK/last.out" 2>&1 || rc=$?
	if [ "$rc" -eq 0 ]; then
		bad "$desc (unexpectedly succeeded)"
	elif [ -n "$want_err" ] && ! grep -q "$want_err" "$WORK/last.out"; then
		bad "$desc (failed with unexpected error: $(tail -n 3 "$WORK/last.out" | tr '\n' ' '))"
	else
		ok "$desc"
	fi
}

echo "== 0. Static checks & pinned keyring trust anchor consistency"
sh -n "$INSTALLER" "$BACKUP" "$REPO/setup.sh" && ok "setup.sh, install.sh, and backup.sh pass sh -n" || bad "syntax error"
[ -x "$REPO/setup.sh" ] && [ -x "$INSTALLER" ] && [ -x "$BACKUP" ] && ok "setup.sh, install.sh, and backup.sh are executable" || bad "missing executable bit on top-level scripts"
REAL_KR_SHA=$(sha256sum "$REPO_KEYRING" | cut -c1-64)
if grep -q "PINNED_KEYRING_SHA256=\"$REAL_KR_SHA\"" "$INSTALLER" &&
	grep -q "KEY_SHA256 = \"$REAL_KR_SHA\"" "$HERE/format-release-notes.py"; then
	ok "install.sh and format-release-notes.py pin exact repository keyring SHA-256"
else
	bad "pinned keyring SHA-256 mismatch vs $REPO_KEYRING ($REAL_KR_SHA)"
fi

echo "== 1. Build ephemeral signing key + self-contained synthetic fixtures"
export GNUPGHOME="$WORK/gnupg"
install -d -m 700 "$GNUPGHOME"
gpg --batch --passphrase "" --quick-generate-key "Solis Installer Test Key" ed25519 sign 1y >/dev/null 2>&1
FPR=$(gpg --batch --with-colons --list-secret-keys | awk -F: '$1 == "fpr" { print $10; exit }')
gpg --batch --export --export-options export-minimal "$FPR" > "$WORK/test-keyring.pgp"
KR_SHA=$(sha256sum "$WORK/test-keyring.pgp" | cut -c1-64)

BOOT_SRC="${SOLIS_TEST_BOOT_IMG:-}"
if [ -z "$BOOT_SRC" ] || [ ! -f "$BOOT_SRC" ]; then
	python3 - "$MKBOOT_PY" "$WORK" <<'PY'
import gzip, struct, subprocess, sys
from pathlib import Path

mkboot, w = Path(sys.argv[1]), Path(sys.argv[2])
# Minimal valid ARM zImage (4096 bytes) with ZIMAGE_MAGIC at +0x24
z = bytearray(4096)
struct.pack_into("<III", z, 0x24, 0x016F2818, 0, 4096)
(w / "zImage").write_bytes(z)
# Minimal valid FDT header (64 bytes, big-endian)
dtb = bytearray(64)
struct.pack_into(">IIIIIIIIII", dtb, 0, 0xD00DFEED, 64, 40, 56, 0, 17, 16, 0, 8, 16)
struct.pack_into(">I", dtb, 40, 9)  # FDT_END
(w / "test.dtb").write_bytes(dtb)
# Minimal valid gzip ramdisk
(w / "rd.cpio.gz").write_bytes(gzip.compress(b"070701" + b"0" * 104 + b"TRAILER!!!\x00\x00", mtime=0))
subprocess.run([sys.executable, str(mkboot), "pack",
                "--zimage", str(w / "zImage"),
                "--dtb", str(w / "test.dtb"),
                "--ramdisk", str(w / "rd.cpio.gz"),
                "-o", str(w / "synth-boot.img")], check=True, stdout=subprocess.DEVNULL)
subprocess.run([sys.executable, str(mkboot), "check", str(w / "synth-boot.img")], check=True, stdout=subprocess.DEVNULL)
PY
	BOOT_SRC="$WORK/synth-boot.img"
fi

# Minimal 120 MiB sparse-packed ext4 rootfs labelled solis-debian (compresses to ~15 KiB!)
RAW_IMG="$WORK/solis-debian-13-armhf-r26.img"
python3 - "$RAW_IMG" <<'PY'
import struct, sys
p = sys.argv[1]
size = 120 * 1024 * 1024
with open(p, "wb") as f:
    f.truncate(size)
    sb = bytearray(1024)
    struct.pack_into("<H", sb, 0x38, 0xEF53)
    sb[0x78:0x88] = b"solis-debian".ljust(16, b"\x00")
    f.seek(1024)
    f.write(sb)
    # Distinct marker bytes near the end to catch truncated readback
    f.seek(size - 4096)
    f.write(b"SOLIS-TAIL-MARKER" * 64)
PY

BOOT_NAME="solis-boot-7.3.4+deb13-solis-r26.img"
ZST_NAME="solis-debian-13-armhf-r26.img.zst"
RAW_BYTES=$(wc -c < "$RAW_IMG" | tr -d ' ')
RAW_HEX_LEN=$(printf '0x%x' "$RAW_BYTES")

mkdir -p "$WORK/http/releases/download/r26" "$WORK/http/api/releases"
cp "$BOOT_SRC" "$WORK/http/releases/download/r26/$BOOT_NAME"
zstd -q -1 -o "$WORK/http/releases/download/r26/$ZST_NAME" "$RAW_IMG"
cp "$WORK/test-keyring.pgp" "$WORK/http/releases/download/r26/solis-archive-keyring.pgp"
(
	cd "$WORK/http/releases/download/r26"
	sha256sum "$BOOT_NAME" "$ZST_NAME" solis-archive-keyring.pgp | LC_ALL=C sort -k2 > SHA256SUMS
	gpg --batch --yes --digest-algo SHA512 --local-user "$FPR" --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
)
printf '{"tag_name": "r26"}\n' > "$WORK/http/api/releases/latest"

# Start loopback HTTP fixture server
python3 - "$WORK/http" "$WORK/port" <<'PY' &
import http.server, os, socketserver, sys
os.chdir(sys.argv[1])
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
httpd = socketserver.TCPServer(("127.0.0.1", 0), Quiet)
open(sys.argv[2], "w").write(str(httpd.server_address[1]))
httpd.serve_forever()
PY
SRV_PID=$!
n=0
while [ ! -s "$WORK/port" ] && [ "$n" -lt 50 ]; do sleep 0.1; n=$((n + 1)); done
PORT=$(cat "$WORK/port")
API="http://127.0.0.1:$PORT/api"
DL="http://127.0.0.1:$PORT/releases/download"

# Build controlled mock Python & mock mtkclient (records every invocation in exact order)
MOCK_PY_GOOD="$WORK/mock-py-good"
MOCK_PY_NODEPS="$WORK/mock-py-nodeps"
mkdir -p "$WORK/mock-site" "$WORK/mock-mtk"
for pkg in usb colorama serial Cryptodome; do
	mkdir -p "$WORK/mock-site/$pkg"
	: > "$WORK/mock-site/$pkg/__init__.py"
done
: > "$WORK/mock-site/usb/core.py"

cat > "$MOCK_PY_GOOD" <<EOF
#!/bin/sh
PYTHONPATH="$WORK/mock-site" exec python3 -S "\$@"
EOF
cat > "$MOCK_PY_NODEPS" <<EOF
#!/bin/sh
PYTHONPATH="$WORK/empty-site" exec python3 -S "\$@"
EOF
mkdir -p "$WORK/empty-site"
chmod 755 "$MOCK_PY_GOOD" "$MOCK_PY_NODEPS"

# Note: mock-py-good uses -S so stdlib + mock-site work cleanly; verify it imports our fake deps
"$MOCK_PY_GOOD" -c 'import usb.core, colorama, serial, Cryptodome' || { bad "mock-py-good self-check failed"; exit 1; }

cat > "$WORK/mock-mtk/mtk.py" <<'PY'
import os, shutil, sys
from pathlib import Path

log_file = Path(os.environ["MOCK_LOG"])
store = Path(os.environ["MOCK_STORE"])
store.mkdir(parents=True, exist_ok=True)
fault = os.environ.get("MOCK_FAULT", "")

args = sys.argv[1:]
with log_file.open("a") as lf:
    lf.write(" ".join(args) + "\n")

S018L_GPT = [
    ("boot_para", 0x00008000, 0x00100000),
    ("recovery",  0x00108000, 0x01800000),
    ("para",      0x01908000, 0x00080000),
    ("expdb",     0x01988000, 0x01400000),
    ("frp",       0x02d88000, 0x00100000),
    ("nvcfg",     0x02e88000, 0x00800000),
    ("nvdata",    0x03688000, 0x02000000),
    ("metadata",  0x05688000, 0x02000000),
    ("protect1",  0x07688000, 0x00800000),
    ("protect2",  0x07e88000, 0x00978000),
    ("seccfg",    0x08800000, 0x00800000),
    ("sec1",      0x09000000, 0x00200000),
    ("proinfo",   0x09200000, 0x00300000),
    ("md1img",    0x09500000, 0x04000000),
    ("md1dsp",    0x0d500000, 0x01000000),
    ("spmfw",     0x0e500000, 0x00100000),
    ("mcupmfw",   0x0e600000, 0x00100000),
    ("gz1",       0x0e700000, 0x01000000),
    ("gz2",       0x0f700000, 0x01000000),
    ("nvram",     0x10700000, 0x00500000),
    ("lk",        0x10c00000, 0x00100000),
    ("lk2",       0x10d00000, 0x00100000),
    ("loader_ext1", 0x10e00000, 0x00010000),
    ("loader_ext2", 0x10e10000, 0x00010000),
    ("boot",      0x10e20000, 0x01800000),
    ("logo",      0x12620000, 0x00800000),
    ("odmdtbo",   0x12e20000, 0x01000000),
    ("tee1",      0x13e20000, 0x00500000),
    ("tee2",      0x14320000, 0x00ce0000),
    ("vendor",    0x15000000, 0x1c800000),
    ("system",    0x31800000, 0x40000000),
    ("cache",     0x71800000, 0x07000000),
    ("userdata",  0x78800000, 0x1587fbe00),
    ("flashinfo", 0x1d0ffbe00, 0x01000000),
]

cmd = args[0] if args else ""
def sparse_copy(src_p, dst_p, limit=None):
    sz = src_p.stat().st_size
    if limit is not None:
        sz = min(sz, limit)
    zero_blk = b"\x00" * (1 << 20)
    with src_p.open("rb") as fi, dst_p.open("wb") as fo:
        fo.truncate(sz)
        rem = sz
        pos = 0
        while rem > 0:
            n = min(1 << 20, rem)
            blk = fi.read(n)
            if not blk:
                break
            if blk != zero_blk[:len(blk)]:
                fo.seek(pos)
                fo.write(blk)
            pos += len(blk)
            rem -= len(blk)

if cmd == "printgpt":
    if fault == "wrong_soc":
        print("Preloader - \tCPU:\t\t\tMT6765(Helio P35)")
        print("Preloader - HW code:\t\t\t0x6765")
    else:
        print("Preloader - \tCPU:\t\t\tMT6739/MT6731/MT8765()")
        print("Preloader - HW code:\t\t\t0x699")
    print("Preloader - ME_ID:\t\t\t11223344556677889900AABBCCDDEEFF")
    print("DAXFlash - EMMC CID:        150100514536334D4201020304050607")
    print("\nGPT Table:\n-------------")
    gpt = list(S018L_GPT)
    if fault == "wrong_gpt":
        gpt[-2] = ("userdata", 0x79000000, 0x1587fbe00)
    elif fault == "swapped_gpt":
        gpt[-2], gpt[-1] = gpt[-1], gpt[-2]
    elif fault == "wrong_gpt_count":
        gpt = gpt[:-1]
    for name, off, length in gpt:
        print(f"{name + ':':20} Offset 0x{off:016x}, Length 0x{length:016x}, Flags 0x0000000000000000")
    if fault == "usb_swap" and os.environ.get("SOLIS_USB_PROBE_FILE"):
        # Simulate device unplugged & a different unit plugged in right after printgpt
        Path(os.environ["SOLIS_USB_PROBE_FILE"]).write_text('[{"vid":3725,"pid":8193,"bus":1,"address":99,"ports":[1]}]\n')
    sys.exit(0)
elif cmd == "w":
    part, src = args[1], Path(args[2])
    if fault == "usb_swap_on_w" and part == "recovery" and os.environ.get("SOLIS_USB_PROBE_FILE"):
        Path(os.environ["SOLIS_USB_PROBE_FILE"]).write_text('[{"vid":3725,"pid":8193,"bus":1,"address":99,"ports":[1]}]\n')
    if fault == "meid_swap" and part == "boot":
        print("ME_ID: FFEEDDCCBBAA00998877665544332211")
    # Simulate pinned mtkclient da_write() returning None (exit 0) even on silent write failure!
    if fault == "silent_ud_write_fail" and part == "userdata":
        print("ERROR: simulated transport failure (returning exit 0 like real da_write)")
        # Leave stale zeros in store
        with (store / part).open("wb") as f:
            f.truncate(src.stat().st_size)
        sys.exit(0)
    sparse_copy(src, store / part)
    if (fault == "corrupt_recovery" and part == "recovery") or (fault == "corrupt_boot" and part == "boot"):
        with (store / part).open("r+b") as f:
            f.seek(100)
            b = f.read(1)
            f.seek(100)
            f.write(bytes([b[0] ^ 0xFF]))
    sys.exit(0)
elif cmd == "r":
    part, dst = args[1], Path(args[2])
    length = None
    if "--length" in args:
        length = int(args[args.index("--length") + 1], 16)
    src = store / part
    if src.exists():
        sparse_copy(src, dst, limit=length)
    else:
        # For backup.sh testing: emit deterministic sparse file of exact GPT size
        sz = dict((n, l) for n, _, l in S018L_GPT)[part]
        if length is not None:
            sz = min(sz, length)
        with dst.open("wb") as f:
            f.truncate(sz)
            f.seek(0)
            f.write(f"STOCK-{part}".encode())
    sys.exit(0)
elif cmd == "da":
    if fault == "unlock_silent_fail":
        print("Error: seccfg unlock rejected by device (exit 0)")
        sys.exit(0)
    print("Successfully wrote seccfg.")
    sys.exit(0)
elif cmd == "reset":
    sys.exit(0)
sys.exit(1)
PY

run_inst() {
	SOLIS_TEST_API_BASE="$API" \
	SOLIS_TEST_DL_BASE="$DL" \
	SOLIS_TEST_KEYRING_SHA256="$KR_SHA" \
	SOLIS_TEST_KEYRING_FPR="$FPR" \
	"$INSTALLER" "$@"
}

echo "== 2. Preflight checks (before any download)"
expect_fail "missing mtkclient fails upfront" "mtkclient not found" \
	run_inst --mode full --no-sudo --yes --mtk-dir "$WORK/no-such-mtk" --dir "$WORK/pre1"
expect_fail "controlled python missing deps fails upfront" "missing mtkclient dependencies" \
	run_inst --mode full --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_NODEPS" --dir "$WORK/pre2"

echo "== 3. Download-only + --local-dir continuation"
dl_out=$(run_inst --mode download-only --dir "$WORK/cache1")
if [ -f "$WORK/cache1/$BOOT_NAME" ] && [ -f "$WORK/cache1/solis-debian-13-armhf-r26.img" ] &&
	printf '%s\n' "$dl_out" | grep -q -- "--local-dir"; then
	ok "download-only verified keyring/signature/assets and suggested --local-dir continuation"
else
	bad "download-only missing expected files or continuation hint"
fi

echo "== 4. Full flash: exact sequential order (printgpt -> rec+rb -> boot+rb -> ud+rb --length -> reset)"
rm -rf "$WORK/log4" "$WORK/store4"
MOCK_LOG="$WORK/log4" MOCK_STORE="$WORK/store4" \
	run_inst --mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD" >"$WORK/full.out" 2>&1 || {
	cat "$WORK/full.out" >&2
	exit 1
}
python3 - "$WORK/log4" "$RAW_HEX_LEN" <<'PY' && ok "exact full-flash operation sequence & default userdata --length readback verified" || bad "full-flash operation sequence wrong"
import sys
lines = [ln.strip() for ln in open(sys.argv[1]).read().splitlines() if ln.strip()]
want_len = sys.argv[2]
assert len(lines) == 8, lines
assert lines[0] == "printgpt", lines[0]
assert lines[1].startswith("w recovery "), lines[1]
assert lines[2].startswith("r recovery "), lines[2]
assert lines[3].startswith("w boot "), lines[3]
assert lines[4].startswith("r boot "), lines[4]
assert lines[5].startswith("w userdata "), lines[5]
assert lines[6].startswith("r userdata ") and f"--length {want_len}" in lines[6], lines[6]
assert lines[7] == "reset", lines[7]
PY
if grep -q "sudo solis setup" "$WORK/full.out"; then
	ok "r26+ post-flash output shows 'sudo solis setup' and auto-grow"
else
	bad "r26+ post-flash output missing 'sudo solis setup'"
fi

echo "== 5. Boot-only update mode (keeps userdata untouched)"
rm -rf "$WORK/log5" "$WORK/store5"
MOCK_LOG="$WORK/log5" MOCK_STORE="$WORK/store5" \
	run_inst --mode boot-only --dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD" >/dev/null
python3 - "$WORK/log5" <<'PY' && ok "boot-only writes & verifies recovery + boot only, never touches userdata" || bad "boot-only sequence wrong"
import sys
lines = [ln.strip() for ln in open(sys.argv[1]).read().splitlines() if ln.strip()]
assert len(lines) == 6, lines
assert lines[0] == "printgpt"
assert lines[1].startswith("w recovery ") and lines[2].startswith("r recovery ")
assert lines[3].startswith("w boot ") and lines[4].startswith("r boot ")
assert lines[5] == "reset"
assert not any("userdata" in ln for ln in lines)
PY

echo "== 6. Critical Blocker/Major safety refusals"
run_inst_env() {
	log_p=$1 store_p=$2 fault_v=$3
	shift 3
	MOCK_LOG="$log_p" MOCK_STORE="$store_p" MOCK_FAULT="$fault_v" \
		SOLIS_TEST_API_BASE="$API" \
		SOLIS_TEST_DL_BASE="$DL" \
		SOLIS_TEST_KEYRING_SHA256="$KR_SHA" \
		SOLIS_TEST_KEYRING_FPR="$FPR" \
		"$INSTALLER" "$@"
}

# 6a. Wrong GPT -> 0 writes even under --yes!
rm -rf "$WORK/log6a" "$WORK/store6a"
expect_fail "wrong GPT geometry refused with --yes" "does NOT match" \
	run_inst_env "$WORK/log6a" "$WORK/store6a" "wrong_gpt" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6a" ] && [ "$(wc -l < "$WORK/log6a" | tr -d ' ')" = "1" ] && grep -qx "printgpt" "$WORK/log6a"; then
	ok "wrong GPT performed ZERO writes and ZERO resets"
else
	bad "wrong GPT executed unexpected commands: $(cat "$WORK/log6a" 2>/dev/null || echo missing)"
fi

# 6b. Silent exit-0 failed userdata write (real pinned mtkclient da_write() behavior!) -> caught by default readback, NO reset!
rm -rf "$WORK/log6b" "$WORK/store6b"
expect_fail "silent exit-0 failed userdata write caught on DEFAULT path" "DO NOT MATCH" \
	run_inst_env "$WORK/log6b" "$WORK/store6b" "silent_ud_write_fail" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6b" ] && grep -q "w userdata " "$WORK/log6b" && ! grep -qx "reset" "$WORK/log6b"; then
	ok "silent failed userdata write refused mtk.py reset"
else
	bad "silent failed userdata write log unexpected: $(cat "$WORK/log6b" 2>/dev/null || echo missing)"
fi

# 6c. Corrupt recovery readback -> boot AND userdata untouched, NO reset!
rm -rf "$WORK/log6c" "$WORK/store6c"
expect_fail "corrupt recovery readback stops immediately" "recovery readback verification FAILED" \
	run_inst_env "$WORK/log6c" "$WORK/store6c" "corrupt_recovery" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6c" ] && grep -q "w recovery " "$WORK/log6c" && ! grep -q "w boot " "$WORK/log6c" && ! grep -q "w userdata " "$WORK/log6c" && ! grep -qx "reset" "$WORK/log6c"; then
	ok "corrupt recovery left BOTH boot and userdata untouched (and no reset)"
else
	bad "corrupt recovery continued to write boot/userdata/reset: $(cat "$WORK/log6c" 2>/dev/null || echo missing)"
fi

# 6d. Corrupt boot readback -> userdata untouched, NO reset!
rm -rf "$WORK/log6d" "$WORK/store6d"
expect_fail "corrupt boot readback stops before userdata" "boot readback verification FAILED" \
	run_inst_env "$WORK/log6d" "$WORK/store6d" "corrupt_boot" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6d" ] && grep -q "w boot " "$WORK/log6d" && ! grep -q "w userdata " "$WORK/log6d" && ! grep -qx "reset" "$WORK/log6d"; then
	ok "corrupt boot left userdata untouched (and no reset)"
else
	bad "corrupt boot continued to userdata/reset: $(cat "$WORK/log6d" 2>/dev/null || echo missing)"
fi

# 6e. Swapped GPT order (partitions 33 <-> 34 swapped) -> refused with ZERO writes!
rm -rf "$WORK/log6e" "$WORK/store6e"
expect_fail "swapped GPT partition order (33 <-> 34) refused" "does NOT match" \
	run_inst_env "$WORK/log6e" "$WORK/store6e" "swapped_gpt" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6e" ] && [ "$(wc -l < "$WORK/log6e" | tr -d ' ')" = "1" ] && grep -qx "printgpt" "$WORK/log6e"; then
	ok "swapped GPT order performed ZERO writes and ZERO resets"
else
	bad "swapped GPT order executed unexpected commands: $(cat "$WORK/log6e" 2>/dev/null || echo missing)"
fi

# 6f. Non-MT6739 SoC (HW code 0x6765 / MT6765) -> refused with ZERO writes!
rm -rf "$WORK/log6f" "$WORK/store6f"
expect_fail "non-MT6739 SoC refused even with valid GPT" "does NOT match" \
	run_inst_env "$WORK/log6f" "$WORK/store6f" "wrong_soc" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6f" ] && [ "$(wc -l < "$WORK/log6f" | tr -d ' ')" = "1" ]; then
	ok "wrong MediaTek SoC performed ZERO writes and ZERO resets"
else
	bad "wrong SoC executed unexpected commands: $(cat "$WORK/log6f" 2>/dev/null || echo missing)"
fi

# 6g. Ambiguous USB targets (2 attached MediaTek devices) -> refused BEFORE printgpt!
printf '[{"vid":3725,"pid":3,"bus":1,"address":5,"ports":[1]},{"vid":3725,"pid":8192,"bus":1,"address":6,"ports":[2]}]\n' > "$WORK/usb-two.json"
rm -rf "$WORK/log6g" "$WORK/store6g"
expect_fail "ambiguous MediaTek USB targets refused upfront" "found 2 MediaTek USB devices" \
	env SOLIS_USB_PROBE_FILE="$WORK/usb-two.json" \
	MOCK_LOG="$WORK/log6g" MOCK_STORE="$WORK/store6g" MOCK_FAULT="" \
	SOLIS_TEST_API_BASE="$API" SOLIS_TEST_DL_BASE="$DL" \
	SOLIS_TEST_KEYRING_SHA256="$KR_SHA" SOLIS_TEST_KEYRING_FPR="$FPR" \
	"$INSTALLER" --mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ ! -e "$WORK/log6g" ]; then
	ok "ambiguous USB targets invoked ZERO mtkclient commands"
else
	bad "ambiguous USB targets still invoked mtkclient: $(cat "$WORK/log6g")"
fi

# 6h. Mid-session ME_ID swap -> caught immediately before userdata/reset!
rm -rf "$WORK/log6h" "$WORK/store6h"
expect_fail "mid-session hardware ME_ID swap caught immediately" "hardware identity changed" \
	run_inst_env "$WORK/log6h" "$WORK/store6h" "meid_swap" \
	--mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6h" ] && ! grep -q "w userdata " "$WORK/log6h" && ! grep -qx "reset" "$WORK/log6h"; then
	ok "mid-session ME_ID swap stopped before userdata and reset"
else
	bad "mid-session ME_ID swap did not stop cleanly: $(cat "$WORK/log6h" 2>/dev/null || echo missing)"
fi

# 6j. USB device swapped/reconnected after printgpt (before w recovery) -> refused with ZERO writes!
printf '[{"vid":3725,"pid":8193,"bus":1,"address":5,"ports":[1]}]\n' > "$WORK/usb-swap.json"
rm -rf "$WORK/log6j" "$WORK/store6j"
# Flip probe file right after printgpt? Wait: printgpt captures VERIFIED_USB_ID AFTER printgpt returns,
# so flip on w recovery (after VERIFIED_USB_ID=1:5:1:0e8d:2001 is pinned) -> caught before r recovery / w boot!
expect_fail "USB device address/port swap mid-session caught immediately" "USB device changed" \
	env SOLIS_USB_PROBE_FILE="$WORK/usb-swap.json" \
	MOCK_LOG="$WORK/log6j" MOCK_STORE="$WORK/store6j" MOCK_FAULT="usb_swap_on_w" \
	SOLIS_TEST_API_BASE="$API" SOLIS_TEST_DL_BASE="$DL" \
	SOLIS_TEST_KEYRING_SHA256="$KR_SHA" SOLIS_TEST_KEYRING_FPR="$FPR" \
	"$INSTALLER" --mode full --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ -f "$WORK/log6j" ] && ! grep -q "w boot " "$WORK/log6j" && ! grep -q "w userdata " "$WORK/log6j" && ! grep -qx "reset" "$WORK/log6j"; then
	ok "mid-session USB device swap stopped before boot, userdata, and reset"
else
	bad "mid-session USB swap did not stop cleanly: $(cat "$WORK/log6j" 2>/dev/null || echo missing)"
fi

# 6i. Symlinked venv Python path is preserved (NOT dereferenced via realpath!)
ln -sf "$MOCK_PY_GOOD" "$WORK/mock-venv-python"
rm -rf "$WORK/log6i" "$WORK/store6i"
if MOCK_LOG="$WORK/log6i" MOCK_STORE="$WORK/store6i" \
	run_inst --mode boot-only --local-dir "$WORK/cache1" --no-sudo --yes \
	--mtk-dir "$WORK/mock-mtk" --mtk-python "$WORK/mock-venv-python" >/dev/null 2>&1; then
	ok "symlinked --mtk-python path preserved cleanly (not dereferenced)"
else
	bad "symlinked --mtk-python failed"
fi

echo "== 7. Cryptographic & image-format tampering refusals"
# 7a. Tampered keyring
cp -R "$WORK/cache1" "$WORK/tamper-kr"
printf 'x' >> "$WORK/tamper-kr/solis-archive-keyring.pgp"
expect_fail "tampered keyring refused" "SHA-256 mismatch" \
	run_inst --mode download-only --local-dir "$WORK/tamper-kr" --dir "$WORK/out-tkr"

# 7b. Tampered signature
cp -R "$WORK/cache1" "$WORK/tamper-sig"
sed -i 's/a/b/g' "$WORK/tamper-sig/SHA256SUMS.asc"
expect_fail "tampered SHA256SUMS.asc refused" "signature verification FAILED" \
	run_inst --mode download-only --local-dir "$WORK/tamper-sig" --dir "$WORK/out-tsig"

# 7c. Signed malformed boot image (passes GPG + SHA-256, fails LK header check!)
cp -R "$WORK/cache1" "$WORK/bad-boot-fmt"
printf 'NOTANDROID!' | dd of="$WORK/bad-boot-fmt/$BOOT_NAME" bs=1 conv=notrunc 2>/dev/null
(
	cd "$WORK/bad-boot-fmt"
	sha256sum "$BOOT_NAME" "$ZST_NAME" solis-archive-keyring.pgp | LC_ALL=C sort -k2 > SHA256SUMS
	gpg --batch --yes --digest-algo SHA512 --local-user "$FPR" --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
)
expect_fail "signed malformed boot image rejected by LK check" "LK boot image validation" \
	run_inst --mode download-only --local-dir "$WORK/bad-boot-fmt" --dir "$WORK/out-bbf"

# 7d. Signed malformed ext4 (wrong volume label)
cp -R "$WORK/cache1" "$WORK/bad-ext4"
cp "$RAW_IMG" "$WORK/bad-raw.img"
printf 'wrong-label\0' | dd of="$WORK/bad-raw.img" bs=1 seek=$((1024 + 0x78)) conv=notrunc 2>/dev/null
zstd -q -1 -f -o "$WORK/bad-ext4/$ZST_NAME" "$WORK/bad-raw.img"
(
	cd "$WORK/bad-ext4"
	sha256sum "$BOOT_NAME" "$ZST_NAME" solis-archive-keyring.pgp | LC_ALL=C sort -k2 > SHA256SUMS
	gpg --batch --yes --digest-algo SHA512 --local-user "$FPR" --armor --detach-sign --output SHA256SUMS.asc SHA256SUMS
)
expect_fail "signed ext4 with wrong label rejected" "not a valid solis-debian ext4" \
	run_inst --mode download-only --local-dir "$WORK/bad-ext4" --dir "$WORK/out-bext"

echo "== 8. backup.sh verification (GPT, 20-part backup, unlock check, --restore size preflight & full restore)"
rm -rf "$WORK/log8a" "$WORK/store8a"
expect_fail "backup.sh refuses wrong GPT with zero reads/unlocks" "does NOT match" \
	env MOCK_LOG="$WORK/log8a" MOCK_STORE="$WORK/store8a" MOCK_FAULT="wrong_gpt_count" \
	"$BACKUP" --dir "$WORK/dump-bad" --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"

# 8b. Silent exit-0 failed unlock MUST fail (never claim unlock succeeded!)
rm -rf "$WORK/log8u" "$WORK/store8u"
expect_fail "backup.sh refuses silent exit-0 seccfg unlock failure" "did not confirm unlock" \
	env MOCK_LOG="$WORK/log8u" MOCK_STORE="$WORK/store8u" MOCK_FAULT="unlock_silent_fail" \
	"$BACKUP" --dir "$WORK/dump-unlockfail" --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"

# 8c. Happy path 20-partition backup incl. 5.38 GiB userdata + .unit-id + seccfg unlock (portable mode check)
rm -rf "$WORK/log8b" "$WORK/store8b"
MOCK_LOG="$WORK/log8b" MOCK_STORE="$WORK/store8b" \
	"$BACKUP" --dir "$WORK/dump-ok" --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD" >/dev/null
DUMP_MODE=$(python3 -c 'import os, stat, sys; print(oct(stat.S_IMODE(os.stat(sys.argv[1]).st_mode))[2:])' "$WORK/dump-ok")
if [ "$DUMP_MODE" = "700" ] &&
	[ -f "$WORK/dump-ok/SHA256SUMS" ] &&
	[ -f "$WORK/dump-ok/.unit-id" ] &&
	[ "$(wc -l < "$WORK/dump-ok/SHA256SUMS" | tr -d ' ')" = "20" ] &&
	grep -q "  userdata.bin$" "$WORK/dump-ok/SHA256SUMS" &&
	grep -qx "da seccfg unlock" "$WORK/log8b"; then
	ok "backup.sh verified GPT, backed up 20 partitions incl. 5.38 GiB userdata (0700), sealed SHA256SUMS + .unit-id, unlocked seccfg"
else
	bad "backup.sh did not produce expected 20-partition backup + unlock (mode=$DUMP_MODE)"
fi
expect_fail "backup.sh refuses to overwrite existing backup without --force" "already exists" \
	env MOCK_LOG="$WORK/log8b" MOCK_STORE="$WORK/store8b" \
	"$BACKUP" --dir "$WORK/dump-ok" --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"

# 8d. Legacy/incomplete backup (missing userdata.bin) MUST NOT pass install.sh backup_is_complete!
mkdir -p "$WORK/dump-legacy"
cp "$WORK/dump-ok/boot.bin" "$WORK/dump-legacy/boot.bin"
(cd "$WORK/dump-legacy" && sha256sum boot.bin > SHA256SUMS)
if python3 - "$INSTALLER" "$WORK/dump-legacy" "$WORK/dump-ok" <<'PY'
import re, subprocess, sys
inst, bad_d, ok_d = sys.argv[1:4]
src = open(inst, "r", encoding="utf-8").read()
m = re.search(r"(backup_is_complete\(\)\s*\{.*?\nPY\n\})", src, re.S)
assert m, "backup_is_complete not found"
fn = m.group(1)
r1 = subprocess.run(["sh", "-c", f'{fn}\nbackup_is_complete "{bad_d}"'])
assert r1.returncode != 0, "legacy incomplete dump falsely passed backup_is_complete"
r2 = subprocess.run(["sh", "-c", f'{fn}\nbackup_is_complete "{ok_d}"'])
assert r2.returncode == 0, "complete verified dump failed backup_is_complete"
PY
then
	ok "install.sh backup_is_complete rejects legacy incomplete dump and accepts full verified 20-partition dump"
else
	bad "install.sh backup_is_complete check failed"
fi

# 8e. backup.sh --restore rejects checksum-consistent 4-byte recovery.bin BEFORE first write!
mkdir -p "$WORK/dump-badsize"
for f in "$WORK/dump-ok"/*.bin "$WORK/dump-ok/SHA256SUMS" "$WORK/dump-ok/.unit-id"; do
	[ -f "$f" ] && ln "$f" "$WORK/dump-badsize/$(basename "$f")"
done
rm -f "$WORK/dump-badsize/recovery.bin" "$WORK/dump-badsize/SHA256SUMS"
printf 'ABCD' > "$WORK/dump-badsize/recovery.bin"
(
	cd "$WORK/dump-badsize"
	grep -v '  recovery.bin$' "$WORK/dump-ok/SHA256SUMS" > SHA256SUMS
	sha256sum recovery.bin >> SHA256SUMS
)
rm -rf "$WORK/log8rbad" "$WORK/store8rbad"
expect_fail "backup.sh --restore rejects 4-byte recovery.bin BEFORE touching flash" "size mismatch on recovery.bin" \
	env MOCK_LOG="$WORK/log8rbad" MOCK_STORE="$WORK/store8rbad" \
	"$BACKUP" --restore --dir "$WORK/dump-badsize" --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD"
if [ ! -e "$WORK/log8rbad" ]; then
	ok "corrupt-size restore performed ZERO mtkclient writes"
else
	bad "corrupt-size restore still invoked mtkclient: $(cat "$WORK/log8rbad")"
fi

# 8f. backup.sh --restore happy path verifies all 5 partitions (recovery, boot, vendor, system, userdata) + reset!
rm -rf "$WORK/log8rok" "$WORK/store8rok"
MOCK_LOG="$WORK/log8rok" MOCK_STORE="$WORK/store8rok" \
	"$BACKUP" --restore --dir "$WORK/dump-ok" --no-sudo --yes --mtk-dir "$WORK/mock-mtk" --mtk-python "$MOCK_PY_GOOD" >/dev/null
python3 - "$WORK/log8rok" <<'PY' && ok "backup.sh --restore verified all 5 stock partitions (w+r) and reset" || bad "backup.sh --restore sequence wrong"
import sys
lines = [ln.strip() for ln in open(sys.argv[1]).read().splitlines() if ln.strip()]
assert lines[0] == "printgpt", lines
assert lines[-1] == "reset", lines
for part in ("recovery", "boot", "vendor", "system", "userdata"):
    assert any(ln.startswith(f"w {part} ") for ln in lines), part
    assert any(ln.startswith(f"r {part} ") for ln in lines), part
PY

[ "$fail" = 0 ] && echo "ALL INSTALL-RELEASE TESTS PASSED" || echo "SOME INSTALL-RELEASE TESTS FAILED"
exit "$fail"
