"""
Rev 22 QEMU test suite: native Linux Bluetooth (solis-bt and the CONSYS helpers it shares with
solis-wifi), groups B1-B7.  Aligned to Rev 22 Round 2 as integrated in the tree on 2026-11-28: the
kernel's Bluetooth state is mtk_wcn_mainline's bt_state, modules are removed with rmmod one at a
time, /etc/solis/bt.conf is 0600, an unconfirmed off latches until `solis-bt reconcile`.

  test_bt(check)         every group; `check` is test.py's check(name, ok, detail="")
  wiring in test.py:     if what in ("bt", "all"):
                             from test_bt import test_bt
                             test_bt(check)

What runs where (five boots, about ten minutes):
  boot bt-1      card "normal"                    B1 packaging, B2 timer and skip, B3a/B3b off switches,
                                                  B4 pre-seeded stamp, B7 shutdown
  boot bt-off    "normal" + .disable-debian-bt    B3c Android-side switch, B7
  boot bt-crash1 "normal", fake btmtkstp.ko       B5 hang in the load, sysrq-c
  boot bt-crash2 the same card                    B5 next boot disables by itself at 10 s, lock time-out, B7
  boot bt-src    "wifisrc" + nvdata/BinRegion     B6 address staging, leaks, lock, rail accounting, unload, B7

The cards are work copies; this module adds what it needs to them itself (a flag file on userdata
with sload.f2fs, an ext4 nvdata with a vendor-default BT_Addr, a BT_Addr entry in the nvram
BinRegion), so mkdisk.sh needs no new variant.  Needs emmc-normal.img, emmc-wifisrc.img and
wifisrc.pins / wifisrc.default.rec from `mkdisk.sh normal wifisrc`, built from the image under test.

The emulated machine has no CONSYS and its kernel no Bluetooth, so, as in the Wi-Fi suite, modprobe,
rmmod and depmod are stand-ins, the regulators and the CONN domain are files (SOLIS_CONSYS_* /
SOLIS_WIFI_* hooks), and all addresses are synthetic, locally administered ones.  Not reachable
here: everything in `solis-bt up` after the load (it needs /sys/module/mtk_wcn_mainline, a
registered hci device and btmgmt talking to the kernel); that part is first run by the live
verifier, live_verify_r22.py.

Environment
  SOLIS_BT_DRAFTS=DIR   draft mode (not needed once the image is built from the integrated tree): the image
                        under test does not contain Rev 22 yet.  The files of
                        DIR (scratch/rev22_bt/debian_bt: solis-bt, consys, bt.conf, the two units,
                        modprobe.d/solis-bt.conf, solis-wifi.diff) are put into the Debian root by a
                        test-only hook appended to the stage 3 initramfs, with a stand-in btmgmt.
                        The checks that need the bluez package are then listed as "skip", not run.
  SOLIS_BT_ONLY=B1,B6   only the boots that hold these groups
"""
import base64
import hashlib
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from qemu import (HERE, OUT, UD_SIZE, UD_START, WORK, Machine, fixture_group, helper, initrd_with,
                  outside_userdata, work_copy)

K7 = HERE.parent.parent

# Synthetic addresses only (locally administered, unicast: 02:...; "SOL" in the middle).
CONF_ADDR = "02:53:4f:4c:22:01"          # BT_ADDRESS in bt.conf
BIN_ADDR = "02:53:4f:4c:22:02"           # the nvram BinRegion copy: usable
NVD_ADDR = "00:00:46:66:22:01"           # the nvdata file: the vendor-default class, as on the unit
BAD_ADDRS = (("00:00:46:12:34:01", "(vendor-default)"), ("03:53:4f:4c:22:01", "(group)"),
             ("00:00:00:00:00:00", "(zero)"), ("02:53:4f:4c:22", "not of the form"))
BIN_OFF = 0x800                          # offset of the BT_Addr record in the BinRegion data area


def _rec(addr, size):
    return bytes.fromhex(addr.replace(":", "")) + bytes((i * 7 + 3) & 0xff for i in range(size - 6))


CONF_REC = bytes.fromhex(CONF_ADDR.replace(":", "")) + bytes(58)     # what solis-bt builds from BT_ADDRESS
BIN_REC = _rec(BIN_ADDR, 66)                                         # 64-byte record + 2-byte trailer
BASE = "mtk_wcn_mainline btif wmt_drv"                                # the CONSYS base modules, as /proc/modules lists them
WL = BASE + " wmt_chrdev_wifi wlan_drv_gen2"                           # ... with the Wi-Fi leaves
NVD_REC = _rec(NVD_ADDR, 66)

# The synthetic firmware set of mkwifisrc.py (W9 embeds the same bytes).
FW_BLOBS = {
    "WMT_SOC.cfg": b"# synthetic WMT_SOC.cfg for QEMU W11\nco_clock_flag=0\n",
    "ROMv2_lm_patch_1_0_hdr.bin": b"SOLIS_TEST_PATCH_1_0" + bytes(range(64)),
    "ROMv2_lm_patch_1_1_hdr.bin": b"SOLIS_TEST_PATCH_1_1" + bytes(range(64, 128)),
    "WIFI_RAM_CODE_6755": b"SOLIS_TEST_WIFI_RAM_CODE" + bytes(range(128, 256)),
}


def _b64(data):
    return base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode()


def _leak_pattern(*addrs):
    """grep -i -E pattern: each address forwards and byte-reversed, with any of ':', '-', ',', ' ' or nothing between."""
    alts = []
    for a in addrs:
        o = a.split(":")
        for seq in (o, o[::-1]):
            alts.append("[:, -]*".join(seq))
    return "|".join(alts)


def _kv(text):
    """KEY=value tokens of a guest answer (values without spaces) -> dict; the last one wins."""
    return dict(re.findall(r"\b([A-Z][A-Z0-9_]*)=(\S*)", text))


def _line(text, tag):
    """The rest of the line that starts with `tag` ('' if there is none)."""
    m = re.search(r"^" + re.escape(tag) + r"[ =]?(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


# ------------------------------------------------------------------ cards and initramfs

def _gpt(card):
    """{partition name: (first sector, sectors)} from the card's GPT."""
    with open(card, "rb") as f:
        f.seek(512)
        hdr = f.read(92)
        assert hdr[:8] == b"EFI PART", "no GPT on the card"
        lba, n, sz = struct.unpack_from("<QII", hdr, 72)
        f.seek(lba * 512)
        raw = f.read(n * sz)
    parts = {}
    for i in range(n):
        e = raw[i * sz:(i + 1) * sz]
        if e[:16] != bytes(16):
            first, last = struct.unpack_from("<QQ", e, 32)
            parts[e[56:128].decode("utf-16le").rstrip("\0")] = (first, last - first + 1)
    return parts


def _flag_card(name, flag):
    """A copy of the normal card with an empty file `flag` in the root of userdata, put there from
    outside (sload.f2fs), as Android would have done."""
    card = work_copy("normal", name)
    part = WORK / f"work-{name}-p33.img"
    src = WORK / f"work-{name}-flag"
    shutil.rmtree(src, ignore_errors=True)
    src.mkdir(parents=True)
    (src / flag).write_bytes(b"")
    try:
        subprocess.run(["dd", f"if={card}", f"of={part}", "bs=1M", f"skip={UD_START // 2048}",
                        "iflag=fullblock", "conv=sparse", "status=none"], check=True)
        os.truncate(part, UD_SIZE * 512)
        r = helper("sload.f2fs", "-f", str(src), str(part))
        assert r.returncode == 0, (r.stdout + r.stderr)[-400:]
        subprocess.run(["dd", f"if={part}", f"of={card}", "bs=1M", f"seek={UD_START // 2048}",
                        "conv=notrunc,sparse", "status=none"], check=True)
    finally:
        part.unlink(missing_ok=True)
        shutil.rmtree(src, ignore_errors=True)
    return card


def _bt_src_card(name, src="wifisrc"):
    """The wifisrc card plus the two places the unit's Bluetooth record lives in: an ext4 nvdata
    with /APCFG/APRDEB/BT_Addr (66 bytes, vendor-default class) and a second entry in the nvram
    BinRegion (66 bytes, usable; non-zero bytes after the path's NUL, as in a factory table)."""
    card = work_copy(src, name)
    parts = _gpt(card)
    nvd, nvr = parts["nvdata"], parts["nvram"]
    with tempfile.TemporaryDirectory(prefix="solis-bt-nvdata-") as td:
        root = Path(td) / "root"
        (root / "APCFG" / "APRDEB").mkdir(parents=True)
        (root / "APCFG" / "APRDEB" / "BT_Addr").write_bytes(NVD_REC)
        img = Path(td) / "nvdata.img"
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-d", str(root), str(img), "8M"], check=True)
        fs = img.read_bytes()
    assert len(fs) <= nvd[1] * 512
    path = b"/vendor/nvdata/APCFG/APRDEB/BT_Addr"
    with open(card, "r+b") as f:
        f.seek(nvd[0] * 512)
        f.write(fs)
        base = nvr[0] * 512
        f.seek(base)
        table = bytearray(f.read(4096))
        end = struct.unpack_from("<I", table, 0)[0]
        assert 52 < end <= 4096 - 140 and (end - 52) % 140 == 0, f"unexpected BinRegion table end {end}"
        ent = bytearray(140)
        struct.pack_into("<II", ent, 16, BIN_OFF, len(BIN_REC))
        ent[24:24 + len(path)] = path
        pad = (b"STALE_BINREGION_TAIL_PADDING_" * 4)[:116 - len(path) - 1]
        ent[24 + len(path) + 1:24 + len(path) + 1 + len(pad)] = pad
        table[end:end + 140] = ent
        struct.pack_into("<I", table, 0, end + 140)
        f.seek(base)
        f.write(table)
        f.seek(base + 0x20000 + BIN_OFF)
        f.write(BIN_REC)
    return card


_DRAFT_HOOK = r"""

# TEST ONLY (test_bt.py, draft mode): put the Rev 22 Bluetooth drafts into the mounted Debian
# root before the handover, once.  Never part of a boot image.
deb_modules_export() {
	deb_modules_export_real
	if [ -d /t/btdraft/root ] && [ ! -e "$DEB_ROOT_MNT/var/lib/solis/.btdraft" ]; then
		if cp -a /t/btdraft/root/. "$DEB_ROOT_MNT/" && chmod 700 "$DEB_ROOT_MNT/var/lib/solis/bt" &&
			: > "$DEB_ROOT_MNT/var/lib/solis/.btdraft"; then
			dlog "TEST: Rev 22 Bluetooth drafts installed in the Debian root"
		else
			dlog "TEST: installing the Rev 22 Bluetooth drafts FAILED"
		fi
	fi
	return 0
}
"""


def _draft_files(drafts):
    """Draft mode: the initramfs entries that install the drafts (see _DRAFT_HOOK)."""
    d = Path(drafts)
    ov = K7 / "debian" / "overlay"
    with tempfile.TemporaryDirectory(prefix="solis-bt-draft-") as td:
        w = Path(td) / "kernel7" / "debian" / "overlay" / "usr" / "local" / "lib" / "solis"
        w.mkdir(parents=True)
        shutil.copy(ov / "usr/lib/solis/wifi", w / "wifi")
        # the diff also carries solis-wifi.service; once the tree is integrated it no longer applies and
        # the tree's own (already patched) files are what the image needs
        u = Path(td) / "kernel7" / "debian" / "overlay" / "etc" / "systemd" / "system"
        u.mkdir(parents=True)
        shutil.copy(ov / "etc/systemd/system/solis-wifi.service", u / "solis-wifi.service")
        r_ = subprocess.run(["patch", "-p1", "-s", "-N", "-r", "-", "-i", str(d / "solis-wifi.diff")], cwd=td,
                            capture_output=True, text=True)
        if r_.returncode != 0:
            print("  note  draft mode: solis-wifi.diff does not apply to the tree (already integrated?): using the tree's files", flush=True)
            shutil.copy(ov / "usr/lib/solis/wifi", w / "wifi")
            shutil.copy(ov / "etc/systemd/system/solis-wifi.service", u / "solis-wifi.service")
        wifi = (w / "wifi").read_bytes()
        wifi_unit = (u / "solis-wifi.service").read_bytes()
    lib = (K7 / "initramfs" / "overlay-debian" / "etc" / "solis" / "debian-lib").read_text()
    assert lib.count("\ndeb_modules_export() {") == 1, "debian-lib changed: the draft hook does not fit"
    lib = lib.replace("\ndeb_modules_export() {", "\ndeb_modules_export_real() {") + _DRAFT_HOOK
    r = "t/btdraft/root/"
    return {
        "etc/solis/debian-lib": ("mode", 0o644, lib),
        r + "usr/lib/solis/bt": (d / "solis-bt").read_bytes(),
        r + "usr/lib/solis/consys": (d / "consys").read_bytes(),
        r + "usr/lib/solis/wifi": wifi,
        r + "etc/systemd/system/solis-wifi.service": ("mode", 0o644, wifi_unit),
        r + "usr/sbin/solis-bt": ("link", "/usr/lib/solis/bt"),
        r + "usr/local/sbin/btmgmt": "#!/bin/sh\n# TEST stand-in (test_bt.py draft mode): this image has no bluez\nexit 0\n",
        r + "etc/solis/bt.conf": ("mode", 0o600, (d / "bt.conf").read_bytes()),      # as configure.sh leaves it
        r + "etc/modprobe.d/solis-bt.conf": ("mode", 0o644, (d / "modprobe.d" / "solis-bt.conf").read_bytes()),
        r + "etc/systemd/system/solis-bt.service": ("mode", 0o644, (d / "solis-bt.service").read_bytes()),
        r + "etc/systemd/system/multi-user.target.wants/solis-bt.service": ("link", "/etc/systemd/system/solis-bt.service"),
        r + "etc/tmpfiles.d/solis.conf": ("mode", 0o644, (ov / "etc/tmpfiles.d/solis.conf").read_text()
                                          + "d /var/lib/solis/bt 0700 root root -\n"),
        r + "var/lib/solis/bt": ("dir",),
    }


class _Env:
    """One run: the check function, draft mode, the kernel release of the emulated machine."""

    def __init__(self, check):
        self.check = check
        self.drafts = os.environ.get("SOLIS_BT_DRAFTS") or None
        self.rel = (OUT.parent.parent / "build-virt" / "include" / "config" / "kernel.release").read_text().strip()
        self.ko = {m: f"lib/modules/{self.rel}/kernel/drivers/misc/mediatek/connectivity/{p}"
                   for m, p in (("bt", "bt/btmtkstp.ko"), ("wifi", "wlan/gen2/wlan_drv_gen2.ko"))}
        self.draft_files = _draft_files(self.drafts) if self.drafts else {}

    def initrd(self, name, modules=()):
        """The stage 3 initramfs for a boot: production as it is, or with fake modules / the draft hook appended."""
        files = dict(self.draft_files)
        files.update({self.ko[m]: "fake-ko\n" for m in modules})
        return initrd_with(name, files) if files else None

    def skip(self, name, why):
        print(f"  skip  {name}   [{why}]", flush=True)

    def boot(self, img, logname, initrd=None, timeout=600):
        m = Machine(img, logname, initrd=initrd)
        ok = m.expect(r"debian: handing over to", 300) is not None
        ok = self.check(f"{logname}: initramfs hands over to Debian", ok) and ok
        if ok:
            ok = self.check(f"{logname}: root shell on the console (autologin)",
                            m.expect(r"root@solis:~# ", timeout) is not None)
        if ok:
            m.send("dmesg -n 3; bind 'set enable-bracketed-paste off' 2>/dev/null; export TERM=dumb; stty -echo\n")
            m.expect(r"root@solis:~# ", 30)
            if self.drafts:
                ok = self.check(f"{logname}: draft mode: the Rev 22 drafts are in the Debian root",
                                "FAILED" not in m.all.split("TEST: ")[-1] and m.sh("test -x /usr/lib/solis/bt")[0] == 0)
        return m, ok

    def shutdown(self, m, label, img, pristine):
        """B7: the take-down, and the card afterwards."""
        check = self.check
        m.send("dmesg -n 7; systemctl reboot\n")
        check(f"B7 {label}: Debian root unmounted", m.expect(r"solis-shutdown: Debian root unmounted", 300) is not None)
        check(f"B7 {label}: loop device released (backing file gone)", m.expect(r"solis-shutdown: /dev/loop0 released", 60) is not None)
        check(f"B7 {label}: userdata unmounted (synchronously)", m.expect(r"solis-shutdown: mmcblk0p33 unmounted cleanly", 60) is not None)
        check(f"B7 {label}: force_ro back to 1", m.expect(r"solis-shutdown: mmcblk0 force_ro=1", 30) is not None)
        check(f"B7 {label}: machine resets", m.wait_exit(90))
        check(f"B7 {label}: the watchdog was serviced during the take-down", "solis-shutdown: servicing the watchdog" in m.all)
        check(f"B7 {label}: no NOT CLEAN step, the watchdog did not have to step in",
              "NOT CLEAN" not in m.all and "softdog: Initiating" not in m.all)
        m.kill()
        check(f"B7 {label}: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
        state, consistent, fails = _f2fs_state(img, label.replace(" ", "-"))
        check(f"B7 {label}: f2fs checkpoint says cleanly unmounted (CP_UMOUNT_FLAG)", "unmount" in state, state)
        check(f"B7 {label}: fsck.f2fs finds no inconsistency", consistent, str(fails[:2]))


def _f2fs_state(img, label):
    """userdata's checkpoint state and consistency, seen from outside with f2fs-tools (as test.py)."""
    part = WORK / f"work-{label}-p33.img"
    subprocess.run(["dd", f"if={img}", f"of={part}", "bs=1M", f"skip={UD_START // 2048}",
                    "iflag=fullblock", "conv=sparse", "status=none"], check=True)
    os.truncate(part, UD_SIZE * 512)
    d = helper("dump.f2fs", str(part))
    cp = re.search(r"checkpoint state\s*=\s*\w+\s*:\s*([^\n]*)", d.stdout)
    f = helper("fsck.f2fs", "-f", "--dry-run", str(part))
    fails = re.findall(r"\[FSCK\][^\n]*\[Fail\][^\n]*", f.stdout)
    part.unlink()
    return (cp.group(1) if cp else "?"), (f.returncode == 0 and not fails and "[FSCK]" in f.stdout), fails


# ------------------------------------------------------------------ guest side helpers

# /run/standin/lib.sh: sourced by every test script of a boot, and by the stand-ins.
_LIB = r"""
S=/run/standin
F=/run/solis-wifi/firmware/mediatek/mt6739
export SOLIS_CONSYS_REG_ROOT=/run/qemu-reg SOLIS_WIFI_REG_ROOT=/run/qemu-reg
export SOLIS_CONSYS_GENPD_SUMMARY=/run/qemu-genpd SOLIS_WIFI_GENPD_SUMMARY=/run/qemu-genpd
export SOLIS_CONSYS_BT_STATE=$S/bt_state
rails() { # rails <vcn18> <vcn28> <vcn33_bt> <vcn33_wifi> <on|off>: the four regulators and the CONN domain
	i=0
	for nv in "vcn18 $1" "vcn28 $2" "vcn33_bt $3" "vcn33_wifi $4"; do
		i=$((i + 1)); mkdir -p /run/qemu-reg/regulator.$i
		echo "${nv% *}" > /run/qemu-reg/regulator.$i/name; echo "${nv#* }" > /run/qemu-reg/regulator.$i/num_users
	done
	if [ "$5" = on ]; then printf 'conn                            on                              0\n' > /run/qemu-genpd
	else printf 'conn                            off-0                           0\n' > /run/qemu-genpd; fi
}
mark() { MK="TEST-MARK-$(cat /proc/sys/kernel/random/uuid)"; echo "$MK" > /dev/kmsg; }
ksince() { dmesg | awk -v m="$MK" 'f; index($0, m) { f = 1 }'; }
btconf() { # btconf <mode> <address>: root-owned and 0600, or solis-bt does not read it
	printf 'BT_MODE=%s\nBT_ADDRESS=%s\nBT_PREFLIGHT=never\nBT_SETTLE_SECS=1\nBT_UNLOAD_STACK=no\n' "$1" "$2" > /etc/solis/bt.conf
	chown 0:0 /etc/solis/bt.conf; chmod 600 /etc/solis/bt.conf
}
ustart() { # start a unit, print how it ended
	systemctl start "$1" > /dev/null 2>&1
	echo "RES=$(systemctl show -P Result "$1") ACT=$(systemctl show -P ActiveState "$1") COND=$(systemctl show -P ConditionResult "$1")"
}
state() { # stamp, marker, the address record in its two RAM places, the user records, the Wi-Fi firmware
	echo "ATT=$([ -e /var/lib/solis/bt/attempt ] && echo yes || echo no) DIS=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no) REC=$([ -e /run/solis-bt/BT_Addr ] && echo yes || echo no) BTUSER=$(cat /run/solis-consys/users/bt 2>/dev/null || echo none) WIFIUSER=$(cat /run/solis-consys/users/wifi 2>/dev/null || echo none) TREE=$([ -e $F/nvram/BT_Addr ] && echo yes || echo no) FWOK=$([ -s $F/WMT_SOC.cfg ] && [ -s $F/nvram/WIFI ] && echo yes || echo no)"
}
# The kernel's Bluetooth function state, /sys/module/mtk_wcn_mainline/parameters/bt_state, as a file:
# btstate off | turning_on | on | turning_off | unknown ("btstate -": no file).  consys reads it only while
# mtk_wcn_mainline is in the module list, so a scenario sets both.
btstate() { if [ "$1" = - ]; then rm -f $S/bt_state; else echo "$1" > $S/bt_state; fi; }
# mods <module>...: the loaded modules as the scripts see them, a file bound over /proc/modules ("mods -": the
# real, empty one again).  The rmmod stand-in takes a module out of it.
mods() {
	while grep -q ' /proc/modules ' /proc/self/mountinfo; do umount /proc/modules || break; done
	[ "$1" = - ] && return 0
	: > $S/proc-modules
	for mm in "$@"; do echo "$mm 16384 0 - Live 0x00000000" >> $S/proc-modules; done
	mount --bind $S/proc-modules /proc/modules
}
calls() { wc -l < $S/calls 2>/dev/null || echo 0; }
"""

# The stand-in for modprobe.  Rev 22 only LOADS with modprobe: every removal is an rmmod of one module, so a
# "modprobe -r" is a violation, logged and refused.  Every call goes to /run/standin/calls; what a load does is in
# /run/standin/modprobe.mode (fail | ok | sleep:<seconds>).  At a load of btmtkstp it first records what solis-bt
# has prepared by then.
_MODPROBE = r"""#!/bin/sh
# TEST stand-in (test_bt.py): the emulated machine has no CONSYS
S=/run/standin
echo "$(cut -d' ' -f1 /proc/uptime) modprobe $*" >> $S/calls
mode=$(cat $S/modprobe.mode 2>/dev/null)
R=/run/solis-bt/BT_Addr
F=/run/solis-wifi/firmware/mediatek/mt6739/nvram/BT_Addr
case " $* " in
*" -r "*)
	echo "<1>TEST: VIOLATION: modprobe -r called: $*" > /dev/kmsg
	exit 1 ;;
*" btmtkstp "*)
	{
		echo "SNAP_REC_MODE=$(stat -c %a $R 2>/dev/null || echo none)"
		echo "SNAP_REC_SIZE=$(stat -c %s $R 2>/dev/null || echo none)"
		echo "SNAP_REC_SHA=$( [ -e $R ] && sha256sum < $R | cut -c1-64 || echo none)"
		echo "SNAP_DIR_MODE=$(stat -c %a /run/solis-bt 2>/dev/null || echo none)"
		echo "SNAP_FW_MODE=$(stat -c %a $F 2>/dev/null || echo none)"
		echo "SNAP_FW_SAME=$(cmp -s $R $F 2>/dev/null && echo yes || echo no)"
		echo "SNAP_BT_USER=$(cat /run/solis-consys/users/bt 2>/dev/null || echo none)"
		echo "SNAP_STAMP=$(sed -n 's/^phase=\([a-z]*\).*/\1/p' /var/lib/solis/bt/attempt 2>/dev/null)"
		echo "SNAP_LOCK=$(flock -n /run/solis-consys.lock true 2>/dev/null && echo free || echo held)"
		echo "SNAP_FWPATH=$(cat /sys/module/firmware_class/parameters/path)"
	} > $S/modprobe.snap
	case "$mode" in
	sleep:*) echo "<1>TEST: modprobe btmtkstp sleeping" > /dev/kmsg; sleep "${mode#sleep:}"; exit 1 ;;
	ok) exit 0 ;;
	*) exit 1 ;;
	esac ;;
esac
[ "$mode" = ok ] && exit 0
exit 1
"""

# The stand-in for rmmod: exactly one module, which leaves the module list.  For btmtkstp it also prints the
# driver's exit line and leaves the kernel's bt_state as /run/standin/rmmod.mode says:
#   ok (default)   "unloaded; BT function off confirmed", bt_state off
#   never-on       "unloaded; BT function was never switched on", bt_state off
#   not-confirmed  "unloaded; BT function state unknown: NOT confirmed off", bt_state unknown
#   silent         no line at all, bt_state off
#   state-unknown  the "off confirmed" line, but bt_state unknown
#   stuck          the module stays loaded
_RMMOD = r"""#!/bin/sh
# TEST stand-in (test_bt.py): the emulated machine has no CONSYS
S=/run/standin
echo "$(cut -d' ' -f1 /proc/uptime) rmmod $*" >> $S/calls
[ $# = 1 ] || exit 1
mode=$(cat $S/rmmod.mode 2>/dev/null)
[ "$mode" = stuck ] && exit 1
if [ -e $S/proc-modules ]; then			# in place: the file is bound over /proc/modules
	grep -v "^$1 " $S/proc-modules > $S/proc-modules.new
	cat $S/proc-modules.new > $S/proc-modules
fi
[ "$1" = btmtkstp ] || exit 0
st=off
case "$mode" in
never-on) echo "<6>btmtkstp: unloaded; BT function was never switched on" > /dev/kmsg ;;
not-confirmed) echo "<3>btmtkstp: unloaded; BT function state unknown: NOT confirmed off" > /dev/kmsg; st=unknown ;;
silent) ;;
state-unknown) echo "<6>btmtkstp: unloaded; BT function off confirmed" > /dev/kmsg; st=unknown ;;
*) echo "<6>btmtkstp: unloaded; BT function off confirmed" > /dev/kmsg ;;
esac
[ -e $S/bt_state ] && echo $st > $S/bt_state
exit 0
"""

# The stand-in for timeout plays the Wi-Fi driver: after "printf 0 > /dev/wmtWifi" it sets the
# rails the test asked for and logs the line solis-wifi waits for.
_TIMEOUT = r"""#!/bin/sh
# TEST stand-in (test_bt.py)
/usr/bin/timeout "$@"; rc=$?
case "$*" in *'/dev/wmtWifi'*)
	. /run/standin/lib.sh
	rails $(cat $S/wifi-off.rails)
	echo "<6>TEST [WMT-WIFI] WMT turn off WIFI OK!" > /dev/kmsg ;;
esac
exit $rc
"""

_DEBUGFS = r"""#!/bin/sh
# TEST stand-in (test_bt.py): the nvdata copy of the record cannot be read
case "$*" in *APRDEB/BT_Addr*) exit 1 ;; esac
exec /usr/sbin/debugfs "$@"
"""

# how many lines solis-bt has written to the kernel log: tells "the unit's check ran" from "stopped at a Condition"
_NBT = "nbt() { dmesg | grep -c 'solis-debian: bt: '; }; "


def _install(m, extra=""):
    """Library, stand-ins and hardware hooks for both units; -> what the guest answered.  Two scripts,
    because a script travels as one console line.  From here on the units are started by the test alone."""
    rc, o1a = m.script("mkdir -p /run/standin\n"
                       f"echo {_b64(_LIB)} | base64 -d > /run/standin/lib.sh\n"
                       "systemctl stop solis-wifi.service solis-bt.service 2>/dev/null || true\n"
                       "echo PART1A=done\n")
    rc, o1b = m.script(f"echo {_b64(_MODPROBE)} | base64 -d > /usr/local/sbin/modprobe\n"
                       "echo PART1=done\n")
    o1 = o1a + "\n" + o1b
    rc, o2 = m.script(f"echo {_b64(_RMMOD)} | base64 -d > /usr/local/sbin/rmmod\n"
                      "printf '#!/bin/sh\\nexit 0\\n' > /usr/local/sbin/depmod\n"
                      "chmod +x /usr/local/sbin/modprobe /usr/local/sbin/rmmod /usr/local/sbin/depmod\n"
                      ". /run/standin/lib.sh\n"
                      ": > $S/calls; echo fail > $S/modprobe.mode; echo ok > $S/rmmod.mode\n"
                      "for u in solis-bt solis-wifi; do\n"
                      "\tmkdir -p /run/systemd/system/$u.service.d\n"
                      "\tprintf '[Service]\\nEnvironment=SOLIS_CONSYS_REG_ROOT=/run/qemu-reg SOLIS_WIFI_REG_ROOT=/run/qemu-reg\\n"
                      "Environment=SOLIS_CONSYS_GENPD_SUMMARY=/run/qemu-genpd SOLIS_WIFI_GENPD_SUMMARY=/run/qemu-genpd\\n"
                      "Environment=SOLIS_CONSYS_BT_STATE=/run/standin/bt_state\\n' > /run/systemd/system/$u.service.d/qemu-hw.conf\n"
                      "done\n"
                      "systemctl daemon-reload\n" + extra + "echo SETUP=done\n")
    return o1 + "\n" + o2


# ------------------------------------------------------------------ boot 1: B1-B4

def _boot_main(env):
    check, draft = env.check, bool(env.drafts)
    print("== bt: B1-B4 (packaging, timer and skip, off switches, pre-seeded stamp), B7", flush=True)
    img = work_copy("normal", "bt1")
    pristine = outside_userdata(img)
    m, ok = env.boot(img, "bt-1", initrd=env.initrd("bt1"))
    try:
        if not ok:
            return
        sh = m.sh
        rc, o = sh("echo STATE=$(systemctl is-system-running --wait); echo UP=$(cut -d. -f1 /proc/uptime); "
                   "echo DEFDEP=$(systemctl show -P DefaultDependencies solis-bt.service); "
                   "echo AFTER_MU=$(systemctl show -P After solis-bt.service | tr ' ' '\\n' | grep -c -x multi-user.target)", 300)
        k = _kv(o)
        up_s = int(k["UP"]) if k.get("UP", "").isdigit() else 999
        check("B1: system reaches running cleanly and solis-bt.service runs post-boot after multi-user.target",
              k.get("STATE") == "running" and up_s < 120
              and k.get("DEFDEP") == "no" and k.get("AFTER_MU") == "1", o)

        if draft:
            env.skip("B1: bluez installed (bluetoothd, btmgmt)", "draft mode: this image has no bluez; btmgmt is a stand-in")
            env.skip("B1: bluetooth.service disabled, not masked", "draft mode: this image has no bluez")
        else:
            rc, o = sh("dpkg-query -W -f '${Package}=${db:Status-Abbrev}\\n' bluez 2>&1; "
                       "echo BTD=$(dpkg -L bluez 2>/dev/null | grep -E '/bluetoothd$' | head -n1); "
                       "echo BTMGMT=$(command -v btmgmt)")
            k = _kv(o)
            check("B1: bluez installed (bluetoothd, btmgmt)",
                  o.split("\n")[0].strip() == "bluez=ii"
                  and k.get("BTD", "").endswith("/bluetoothd")
                  and k.get("BTMGMT", "").endswith("/btmgmt"), o)
            rc, o = sh("echo EN=$(systemctl is-enabled bluetooth.service 2>/dev/null); "
                       "echo LOAD=$(systemctl show -P LoadState bluetooth.service); "
                       "echo ALIAS=$([ -e /etc/systemd/system/dbus-org.bluez.service ] && echo yes || echo no); "
                       "echo ACT=$(systemctl is-active bluetooth.service)")
            k = _kv(o)
            check("B1: bluetooth.service disabled, not masked (loaded, no D-Bus activation alias, not running)",
                  k.get("EN") == "disabled" and k.get("LOAD") == "loaded" and k.get("ALIAS") == "no" and k.get("ACT") == "inactive", o)

        rc, o = sh("systemctl is-enabled solis-bt.service 2>/dev/null || true; test ! -e /etc/systemd/system/solis-bt.timer && echo NO_TIMER=1")
        check("B1: solis-bt.service enabled and solis-bt.timer absent", o.splitlines() == ["enabled", "NO_TIMER=1"], o)
        rc, o = sh("systemd-analyze verify --man=no /etc/systemd/system/solis-bt.service 2>&1 "
                   "| grep -v -e 'Failed to connect' -e 'proceeding' -e 'not found' -e '^$' || true")
        check("B1: systemd-analyze verify clean for solis-bt.service", o == "", o)
        rc, o = sh("U=/etc/systemd/system/solis-bt.service; "
                   "echo CONDS=$(grep -c -x -e 'ConditionKernelCommandLine=!solis.nobt' -e 'ConditionPathExists=!/etc/solis/bt-disable' "
                   "-e 'ConditionPathExists=!/mnt/userdata/.disable-debian-bt' -e 'ConditionPathExists=!/var/lib/solis/bt/disabled' $U); "
                   "echo AFTER=$(systemctl show -P After solis-bt.service | tr ' ' '\\n' | grep -c -x solis-wifi.service); "
                   "echo AFTER_MU=$(systemctl show -P After solis-bt.service | tr ' ' '\\n' | grep -c -x multi-user.target); "
                   "echo DEFDEP=$(systemctl show -P DefaultDependencies solis-bt.service); "
                   "echo TYPE=$(systemctl show -P Type solis-bt.service) RAE=$(systemctl show -P RemainAfterExit solis-bt.service); "
                   "echo TSTART=$(sed -n 's/^TimeoutStartSec=//p' $U) TSTOP=$(sed -n 's/^TimeoutStopSec=//p' $U)")
        k = _kv(o)
        check("B1: unit has the four off switches, runs post-boot after multi-user and solis-wifi, oneshot that stays active",
              k.get("CONDS") == "4" and k.get("AFTER") == "1" and k.get("AFTER_MU") == "1"
              and k.get("DEFDEP") == "no" and k.get("TYPE") == "oneshot" and k.get("RAE") == "yes", o)
        check("B1: unit time-outs cover the scripts' own budgets (TimeoutStartSec >= 1260, TimeoutStopSec >= 240)",
              k.get("TSTART", "").isdigit() and int(k["TSTART"]) >= 1260 and k.get("TSTOP", "").isdigit() and int(k["TSTOP"]) >= 240, o)
        rc, o = sh("echo FILE=$(grep -c -x 'blacklist btmtkstp' /etc/modprobe.d/solis-bt.conf); "
                   "echo EFF=$(modprobe --showconfig 2>/dev/null | grep -c -x 'blacklist btmtkstp')")
        check("B1: /etc/modprobe.d/solis-bt.conf blacklists btmtkstp (file and effective configuration)",
              "FILE=1" in o and "EFF=1" in o, o)
        rc, o = sh("( BT_MODE=unset BT_ADDRESS=unset; . /etc/solis/bt.conf; echo \"CONF=$BT_MODE|$BT_ADDRESS|\" )")
        check("B1: bt.conf defaults to BT_MODE=off with an empty BT_ADDRESS", "CONF=off||" in o, o)
        rc, o = sh("echo DIR=$(stat -c '%a:%U:%G' /var/lib/solis/bt) N=$(ls -A /var/lib/solis/bt | wc -l); "
                   "echo CLI=$(readlink /usr/sbin/solis-bt); "
                   "sh -n /usr/lib/solis/bt && sh -n /usr/lib/solis/consys && echo SYNTAX=ok; "
                   "echo TMPF=$(grep -c '^d /var/lib/solis/bt 0700 root root' /etc/tmpfiles.d/solis.conf)")
        check("B1: /var/lib/solis/bt is 0700 root, empty, kept by tmpfiles; solis-bt CLI and consys in place",
              "DIR=700:root:root N=0" in o and "CLI=/usr/lib/solis/bt" in o and "SYNTAX=ok" in o and "TMPF=1" in o, o)
        rc, o = sh("echo MODE=$(stat -c '%a:%U:%G' /etc/solis/bt.conf)")
        check("B1: /etc/solis/bt.conf is 0600 root:root (it is where BT_ADDRESS goes)", "MODE=600:root:root" in o, o)
        # Is the Debian image on this card the one the tree builds now?  A note, not a check: the cards are
        # made by mkdisk.sh and are not rebuilt when debian.img is.
        ov = K7 / "debian" / "overlay"
        tree = {}
        for sub in ("usr/lib/solis", "usr/bin", "usr/sbin", "etc/systemd/system"):
            for f in sorted((ov / sub).glob("*")):
                if f.is_file() and not f.is_symlink():
                    tree["/" + str(f.relative_to(ov))] = hashlib.sha256(f.read_bytes()).hexdigest()
        if draft:
            tree.pop("/usr/lib/solis/wifi", None)         # replaced by the patched draft
        rc, o = sh("sha256sum " + " ".join(tree) + " 2>/dev/null", 120)
        got = {b: a for a, b in re.findall(r"^([0-9a-f]{64})\s+(\S+)$", o, re.M)}
        diff = sorted(p_ for p_, h in tree.items() if got.get(p_) != h)
        if diff:
            print(f"  note  the Debian image on this card is not the one the tree builds now: {len(diff)} of {len(tree)} overlay files "
                  f"differ ({', '.join(d.rsplit('/', 1)[1] for d in diff[:6])}{', ...' if len(diff) > 6 else ''}); "
                  "rebuild the cards (mkdisk.sh normal wifisrc) before trusting this run", flush=True)

        # B2: post-boot service starts after multi-user.target + solis-wifi; with BT_MODE=off it skips cleanly
        rc, o = sh("n=0; while [ $n -lt 60 ]; do "
                   "sa=$(systemctl is-active solis-bt.service 2>/dev/null); "
                   "res=$(systemctl show -P Result solis-bt.service 2>/dev/null); "
                   "[ \"$sa\" != activating ] && [ \"$res\" = exec-condition ] && break; "
                   "sleep 1; n=$((n + 1)); done; "
                   "echo ACTIVE=$(systemctl show -P ActiveState solis-bt.service) RESULT=$(systemctl show -P Result solis-bt.service); "
                   "echo FAILED=$(systemctl --failed --no-legend --plain | wc -l) STATE=$(systemctl is-system-running); "
                   "echo MODS=$(grep -c -E '^(btmtkstp|bluetooth|rfcomm|bnep|wmt_drv|btif|mtk_wcn_mainline|wlan_drv_gen2|wmt_chrdev_wifi) ' /proc/modules); "
                   "echo RUNDIR=$([ -e /run/solis-bt ] && echo yes || echo no) LOCK=$([ -e /run/solis-consys.lock ] && echo yes || echo no) "
                   "USERS=$([ -e /run/solis-consys/users ] && echo yes || echo no) ASK=$(ls -A /run/solis-consys 2>/dev/null | wc -l) BTD=$(pgrep -c bluetoothd); "
                   "echo STATEDIR=$(ls -A /var/lib/solis/bt | wc -l); "
                   "echo FWPATH=[$(cat /sys/module/firmware_class/parameters/path)]; "
                   "dmesg | grep 'bt: skipped' | tail -n1", 240)
        k = _kv(o)
        t = re.search(r"\[\s*(\d+)\.\d+\] solis-debian: bt: skipped: BT_MODE=off", o)
        check("B2: solis-bt.service starts after boot and skips cleanly for BT_MODE=off",
              t is not None and k.get("ACTIVE") == "inactive" and k.get("RESULT") == "exec-condition", o)
        check("B2: 0 failed units, system running, 0 Bluetooth/CONSYS modules, no bluetoothd",
              k.get("FAILED") == "0" and k.get("STATE") == "running" and k.get("MODS") == "0" and k.get("BTD") == "0", o)
        # (the check takes the CONSYS lock and runs bounded module checks in /run/solis-consys,
        # so the lock file and an empty /run/solis-consys dir may exist, with no users or leftovers)
        check("B2: nothing touched: no /run/solis-bt (no BT_Addr), no CONSYS user record, no stamp, firmware path empty",
              k.get("RUNDIR") == "no" and k.get("USERS") == "no" and k.get("ASK") == "0" and k.get("STATEDIR") == "0" and k.get("FWPATH") == "[]", o)

        st = ("echo ATT=$([ -e /var/lib/solis/bt/attempt ] && echo yes || echo no) DIS=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no) "
              "REC=$([ -e /run/solis-bt/BT_Addr ] && echo yes || echo no); ")
        rc, o = sh("solis-bt up > /dev/null 2>&1; echo UP_RC=$?; " + st
                   + "echo \"WHY=$(dmesg | grep 'bt: FAILED:' | tail -n 1)\"; solis-bt enable > /dev/null", 120)
        k = _kv(o)
        check("B2: `solis-bt up` by hand goes through the same gate: refused for BT_MODE=off, no stamp, no disabled marker",
              k.get("UP_RC") == "2" and k.get("ATT") == "no" and k.get("DIS") == "no" and k.get("REC") == "no"
              and "bt: FAILED: not starting: BT_MODE=off" in o, o)
        rc, o = sh(_NBT + "chmod 644 /etc/solis/bt.conf; n0=$(nbt); systemctl start solis-bt.service; "
                   "echo RES=$(systemctl show -P Result solis-bt.service) RAN=$(( $(nbt) - n0 )); "
                   "echo \"SKIP=$(dmesg | grep 'bt: skipped:' | tail -n 1)\"; "
                   "echo \"CONF=$(solis-bt status 2>/dev/null | grep '^configuration:')\"; "
                   "solis-bt up > /dev/null 2>&1; echo UP_RC=$?; " + st
                   + "chmod 600 /etc/solis/bt.conf; echo MODE=$(stat -c %a /etc/solis/bt.conf); "
                   "echo \"AFTER=$(solis-bt status 2>/dev/null | grep -c '^configuration:')\"", 120)
        k = _kv(o)
        why = "/etc/solis/bt.conf must be mode 0600, owner and group root (is uid/gid/mode 0 0 644); not read"
        check("B1: a bt.conf that is not 0600 is not read: the unit is skipped, solis-bt up refuses, status says why",
              k.get("RES") == "exec-condition" and k.get("RAN") == "1" and why in _line(o, "SKIP") and why in _line(o, "CONF")
              and k.get("UP_RC") == "2" and k.get("ATT") == "no" and k.get("DIS") == "no" and k.get("MODE") == "600"
              and _line(o, "AFTER") == "0", o)

        # B3a: /etc/solis/bt-disable; B3b: the kernel command line
        # (ConditionResult alone does not show it: systemd 257 also reports "no" when the unit's own
        # ExecCondition skipped it.  What tells the two apart is whether solis-bt's check ran at all.)
        rc, o = sh(_NBT + "n0=$(nbt); systemctl start solis-bt.service; n1=$(nbt); "
                   "touch /etc/solis/bt-disable; systemctl start solis-bt.service; n2=$(nbt); "
                   "echo WITH=$(systemctl show -P ConditionResult solis-bt.service); rm -f /etc/solis/bt-disable; "
                   "systemctl start solis-bt.service; n3=$(nbt); echo RAN=$((n1 - n0)),$((n2 - n1)),$((n3 - n2))")
        check("B3a: /etc/solis/bt-disable stops the unit at its conditions: solis-bt's check does not run (it runs before and after)",
              "WITH=no" in o and "RAN=1,0,1" in o, o)
        rc, o = sh("grep -qx 'ConditionKernelCommandLine=!solis.nobt' /etc/systemd/system/solis-bt.service && echo HAS_COND; "
                   "SYSTEMD_PROC_CMDLINE=\"$(cat /proc/cmdline) solis.nobt\" systemd-analyze condition 'ConditionKernelCommandLine=!solis.nobt' >/dev/null 2>&1; echo WITH=$?; "
                   "systemd-analyze condition 'ConditionKernelCommandLine=!solis.nobt' >/dev/null 2>&1; echo WITHOUT=$?")
        check("B3b: ConditionKernelCommandLine=!solis.nobt blocks when present and passes when absent",
              "HAS_COND" in o and "WITH=1" in o and "WITHOUT=0" in o, o)

        # B4: an attempt stamp left by an earlier boot becomes a durable "disabled"; modprobe is never run
        rc, o = m.script("""
printf '#!/bin/sh\\necho "$*" >> /run/standin-modprobe.calls\\nexit 0\\n' > /usr/local/sbin/modprobe
chmod +x /usr/local/sbin/modprobe
printf 'phase=up boot=0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d uptime=151 kernel=k mode=mgmt\\n' > /var/lib/solis/bt/attempt
sync
systemctl reset-failed solis-bt.service 2>/dev/null || true
systemctl start solis-bt.service || true
echo RES=$(systemctl show -P Result solis-bt.service)
echo DIS_EXISTS=$([ -f /var/lib/solis/bt/disabled ] && echo yes || echo no) DIS_MODE=$(stat -c %a /var/lib/solis/bt/disabled 2>/dev/null)
echo "DIS_TXT=$(cat /var/lib/solis/bt/disabled 2>/dev/null)"
echo ATT_EXISTS=$([ -e /var/lib/solis/bt/attempt ] && echo yes || echo no)
n=$(dmesg | grep -c 'solis-debian: bt: ')
systemctl reset-failed solis-bt.service 2>/dev/null || true
systemctl start solis-bt.service || true
echo NEXT_COND=$(systemctl show -P ConditionResult solis-bt.service) NEXT_RAN=$(( $(dmesg | grep -c 'solis-debian: bt: ') - n ))
solis-bt enable > /dev/null
echo AFTER_EN=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no)
printf 'phase=down boot=0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d uptime=300 kernel=k mode=on\\n' > /var/lib/solis/bt/attempt
systemctl reset-failed solis-bt.service 2>/dev/null || true
systemctl start solis-bt.service || true
echo "DOWN_TXT=$(cat /var/lib/solis/bt/disabled 2>/dev/null)"
solis-bt disable > /dev/null 2>&1
echo SWITCH=$([ -e /etc/solis/bt-disable ] && echo yes || echo no)
solis-bt enable > /dev/null
echo END_DIS=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no) END_SW=$([ -e /etc/solis/bt-disable ] && echo yes || echo no) END_ATT=$([ -e /var/lib/solis/bt/attempt ] && echo yes || echo no)
echo CALLED=$([ -e /run/standin-modprobe.calls ] && echo yes || echo no)
echo FAILED=$(systemctl --failed --no-legend --plain | wc -l)
rm -f /usr/local/sbin/modprobe
""")
        k = _kv(o)
        check("B4: pre-seeded attempt stamp becomes a durable disabled marker; the unit is skipped, then blocked by its condition",
              k.get("RES") == "exec-condition" and k.get("DIS_EXISTS") == "yes" and k.get("ATT_EXISTS") == "no"
              and "the up step of an earlier run never finished" in _line(o, "DIS_TXT") and k.get("NEXT_COND") == "no"
              and k.get("NEXT_RAN") == "0" and k.get("FAILED") == "0", o)
        check("B4: a stamp of the down step is treated the same way", "the down step of an earlier run never finished" in _line(o, "DOWN_TXT"), o)
        check("B4: modprobe was never invoked", k.get("CALLED") == "no", o)
        check("B4: solis-bt enable clears the disabled marker and /etc/solis/bt-disable (set by solis-bt disable)",
              k.get("AFTER_EN") == "no" and k.get("SWITCH") == "yes" and k.get("END_DIS") == "no" and k.get("END_SW") == "no"
              and k.get("END_ATT") == "no", o)
        env.shutdown(m, "bt-1", img, pristine)
    finally:
        m.kill()


# ------------------------------------------------------------------ boot 2: B3c

def _boot_flag(env):
    check = env.check
    print("== bt: B3c (Android-side /mnt/userdata/.disable-debian-bt), B7", flush=True)
    img = _flag_card("btoff", ".disable-debian-bt")
    pristine = outside_userdata(img)
    m, ok = env.boot(img, "bt-off", initrd=env.initrd("btoff"))
    try:
        if not ok:
            return
        rc, o = m.sh(_NBT + "echo FLAG=$(ls -a /mnt/userdata | grep -c -x '.disable-debian-bt') "
                     "OTHER=$([ -e /etc/solis/bt-disable ] || [ -e /var/lib/solis/bt/disabled ] && echo yes || echo no) "
                     "VIEW=$(findmnt -n -o OPTIONS /mnt/userdata | tr ',' '\\n' | grep -c -x ro); "
                     "n0=$(nbt); systemctl start solis-bt.service; n1=$(nbt); "
                     "echo COND=$(systemctl show -P ConditionResult solis-bt.service); "
                     # the control: the same start once the flag is gone (userdata is changed on purpose, as fstab describes)
                     "mount -o remount,bind,rw /mnt/userdata && rm -f /mnt/userdata/.disable-debian-bt && sync && "
                     "mount -o remount,bind,ro /mnt/userdata; "
                     "echo GONE=$([ -e /mnt/userdata/.disable-debian-bt ] && echo no || echo yes); "
                     "systemctl start solis-bt.service; n2=$(nbt); echo RAN=$((n1 - n0)),$((n2 - n1))")
        check("B3c: /mnt/userdata/.disable-debian-bt (read-only view, no other switch set) stops the unit at its conditions; "
              "with the flag removed solis-bt's check runs",
              "FLAG=1 OTHER=no VIEW=1" in o and "COND=no" in o and "GONE=yes" in o and "RAN=0,1" in o, o)
        rc, o = m.sh("while [ $(cut -d. -f1 /proc/uptime) -lt 40 ]; do sleep 1; done; "
                     "echo FAILED=$(systemctl --failed --no-legend --plain | wc -l) STATE=$(systemctl is-system-running)", 120)
        check("B3c: 0 failed units, system running", "FAILED=0" in o and "STATE=running" in o, o)
        env.shutdown(m, "bt-off", img, pristine)
    finally:
        m.kill()


# ------------------------------------------------------------------ boots 3 and 4: B5

def _boot_crash(env):
    check = env.check
    print("== bt: B5 (crash during the load -> the next boot disables Bluetooth by itself), B7", flush=True)
    img = work_copy("normal", "btcrash")
    pristine = outside_userdata(img)
    rd = env.initrd("btcrash", modules=("bt",))
    with fixture_group("wifisrc") as fg:
        pins = fg["wifisrc.pins"].read_bytes()
        default_rec = fg["wifisrc.default.rec"].read_bytes()
    blobs = dict(FW_BLOBS)
    blobs["nvram/WIFI"] = default_rec
    fw = ["install -d -m 755 /usr/local/lib/firmware/mediatek/mt6739/nvram"]
    fw += [f"echo {_b64(d)} | base64 -d > /usr/local/lib/firmware/mediatek/mt6739/{n}" for n, d in blobs.items()]
    fw.append(f"echo {_b64(pins)} | base64 -d > /etc/solis/wifi-firmware.pins")
    m, ok = env.boot(img, "bt-crash1", initrd=rd)
    try:
        if ok:
            rc, o = m.sh("grep -c -e WARNING -e FAILED /run/solis-debian.log; grep 'kernel modules for' /run/solis-debian.log; "
                         f"find /run/solis-modules/lib/modules/{env.rel} -name btmtkstp.ko | wc -l")
            check("B5: stage 3 handed the fake btmtkstp.ko over in /run/solis-modules (no warning in its log)",
                  o.splitlines()[:1] == ["0"] and "handed over in /run/solis-modules (1 modules)" in o
                  and o.splitlines()[-1:] == ["1"], o)
            # Bluetooth only: Wi-Fi stays off (WIFI_MODE=off), but its firmware set is what the shared tree is built from
            o = _install(m)
            rc, ofw = m.script("\n".join(fw) + "\necho FW=done\n")
            rc, o2 = m.script(r"""
. /run/standin/lib.sh
rails 0 0 0 0 off
printf 'WIFI_MODE=off\nWIFI_COUNTRY=\nWIFI_FIRMWARE=embedded\nWIFI_NVRAM=default\nWIFI_PREFLIGHT=never\n' > /etc/solis/wifi.conf
btconf mgmt ''
cat > /usr/local/sbin/modprobe <<'EOF'
#!/bin/sh
echo "<1>TEST: modprobe hangs $*" > /dev/kmsg
echo "$*" >> /var/lib/solis/bt/modprobe.calls
sync
sleep 3600
EOF
sync
systemctl start --no-block solis-bt.service
echo STARTED=yes
""")
            o += "\n" + ofw + "\n" + o2
            check("B5: the hanging stand-in for the btmtkstp load is reached",
                  "SETUP=done" in o and "FW=done" in o and "STARTED=yes" in o and m.expect(r"TEST: modprobe hangs [^\n]*btmtkstp", 120) is not None, o)
            rc, o = m.sh("sync; cat /var/lib/solis/bt/attempt; echo USER=$(cat /run/solis-consys/users/bt 2>/dev/null)")
            check("B5: the attempt stamp is on disk with phase=up before the crash, and Bluetooth is recorded as a CONSYS user",
                  "phase=up " in o and f"kernel={env.rel}" in o and "mode=mgmt" in o and "USER=on" in o, o)
            m.send("echo 1 > /proc/sys/kernel/sysrq; echo c > /proc/sysrq-trigger\n")
            check("B5: guest crashes via sysrq-c (panic reboot)",
                  m.expect(r"Kernel panic|sysrq: Trigger a crash", 60) is not None and m.wait_exit(90))
    finally:
        m.kill()

    m2, ok2 = env.boot(img, "bt-crash2", initrd=rd)
    try:
        if ok2:
            rc, o = m2.sh("systemctl is-system-running --wait", 300)
            check("B5: the next boot after the crash reaches running", o.splitlines()[-1:] == ["running"], o)
            rc, o = m2.sh("cat /var/lib/solis/bt/modprobe.calls 2>/dev/null | wc -l")
            calls_before = o.splitlines()[0].strip() if o else "?"
            check("B5: prior crashed attempt recorded exactly one modprobe call", calls_before == "1", o)
            rc, o = m2.sh("n=0; while [ $n -lt 60 ]; do "
                          "sa=$(systemctl is-active solis-bt.service 2>/dev/null); "
                          "res=$(systemctl show -P Result solis-bt.service 2>/dev/null); "
                          "[ \"$sa\" != activating ] && [ \"$res\" = exec-condition ] && break; "
                          "sleep 1; n=$((n + 1)); done; "
                          "echo RES=$(systemctl show -P Result solis-bt.service) ACT=$(systemctl show -P ActiveState solis-bt.service); "
                          "echo \"DIS=$(cat /var/lib/solis/bt/disabled 2>/dev/null)\"; "
                          "echo ATT=$([ -e /var/lib/solis/bt/attempt ] && echo yes || echo no) "
                          "CALLS=$(cat /var/lib/solis/bt/modprobe.calls 2>/dev/null | wc -l) "
                          "STATE=$(systemctl is-system-running) FAILED=$(systemctl --failed --no-legend --plain | wc -l); "
                          "dmesg | grep 'bt: DISABLED:' | tail -n1", 240)
            k = _kv(o)
            t = re.search(r"\[\s*(\d+)\.\d+\] solis-debian: bt: DISABLED: the up step of an earlier run never finished", o)
            check("B5: the post-boot service start disables Bluetooth (durable marker, stamp gone, unit skipped)",
                  t is not None and k.get("RES") == "exec-condition" and k.get("ATT") == "no"
                  and "the up step of an earlier run never finished" in _line(o, "DIS"), o)
            check("B5: modprobe is not called again, 0 failed units, system running",
                  k.get("CALLS") == calls_before and k.get("STATE") == "running" and k.get("FAILED") == "0", o)
            rc, o = m2.sh(_NBT + "n0=$(nbt); systemctl start solis-bt.service; "
                          "echo COND=$(systemctl show -P ConditionResult solis-bt.service) RAN=$(( $(nbt) - n0 )) "
                          "CALLS=$(cat /var/lib/solis/bt/modprobe.calls | wc -l)")
            check("B5: a later start is stopped at the unit's conditions by the disabled marker (solis-bt does not run), still no modprobe",
                  "COND=no" in o and "RAN=0" in o and f"CALLS={calls_before}" in o, o)
            # A take-down that cannot get the CONSYS lock gives up after 40 s and leaves state untouched
            rc, o = m2.script("""
flock /run/solis-consys.lock sleep 55 &
sleep 1
t0=$(cut -d. -f1 /proc/uptime)
solis-bt down > /dev/null 2>&1; echo DOWN_RC=$?
echo WAITED=$(( $(cut -d. -f1 /proc/uptime) - t0 ))
echo MSG=$(dmesg | grep -c 'bt: FAILED: CONSYS lock not taken within 40 s (Bluetooth left as it is)')
echo ATT=$([ -e /var/lib/solis/bt/attempt ] && echo yes || echo no) DIS=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no)
""", timeout=120)
            k = _kv(o)
            check("B6: solis-bt down gives up after 40 s when another holder keeps /run/solis-consys.lock (exit 1, nothing changed)",
                  k.get("DOWN_RC") == "1" and k.get("WAITED", "").isdigit() and 38 <= int(k["WAITED"]) <= 52 and k.get("MSG") == "1"
                  and k.get("ATT") == "no" and k.get("DIS") == "yes", o)
            env.shutdown(m2, "bt-crash", img, pristine)
    finally:
        m2.kill()


# ------------------------------------------------------------------ boot 5: B6

def _boot_src(env):
    check = env.check
    print("== bt: B6 (address staging, leaks, CONSYS lock, rail accounting, shared unload), B7", flush=True)
    with fixture_group("wifisrc") as fg:
        img = _bt_src_card("btsrc", fg["emmc-wifisrc.img"])
        pins = fg["wifisrc.pins"].read_bytes()
    pristine = outside_userdata(img)
    m, ok = env.boot(img, "bt-src", initrd=env.initrd("btsrc", modules=("bt", "wifi")))
    try:
        if not ok:
            return
        o = _install(m, f"echo {_b64(pins)} | base64 -d > /etc/solis/wifi-firmware.pins\n" + r"""
printf 'WIFI_MODE=sta\nWIFI_COUNTRY=DE\nWIFI_FIRMWARE=device\nWIFI_NVRAM=unit\nWIFI_PREFLIGHT=never\nWIFI_SETTLE_SECS=1\nWIFI_UNLOAD=no\n' > /etc/solis/wifi.conf
btconf mgmt ''
""")
        check("B6: test fixtures installed", "PART1=done" in o and "SETUP=done" in o, o)

        # no rail or CONN evidence at all: refused before anything is loaded, sticky
        rc, o = m.script(r"""
. /run/standin/lib.sh
rm -rf /run/qemu-reg /run/qemu-genpd
mark; ustart solis-bt.service; state
echo "DISTXT=$(cat /var/lib/solis/bt/disabled 2>/dev/null)"
echo CALLS=$(calls)
solis-bt enable > /dev/null
""", timeout=180)
        k = _kv(o)
        check("B6: without readable rail/CONN evidence the bring-up is refused and disabled before any load",
              k.get("RES") == "exit-code" and k.get("DIS") == "yes" and k.get("ATT") == "no" and k.get("CALLS") == "0"
              and "CONN domain or VCN rails not as expected before bring-up" in o and "unreadable" in _line(o, "DISTXT"), o)

        def attempt(addr, pre="", post=""):
            return m.script(r"""
. /run/standin/lib.sh
rails 0 0 0 0 off; echo fail > $S/modprobe.mode; rm -f $S/modprobe.snap
__PRE__
btconf mgmt '__ADDR__'
mark; ustart solis-bt.service; state
cat $S/modprobe.snap 2>/dev/null
ksince | grep -o 'bt: address record from.*' | sed 's/^/KMSG /'
ksince | grep -o 'bt: before:.*' | sed 's/^/KMSG /'
ksince | grep -o 'bt: FAILED:.*' | sed 's/^/KMSG /'
btconf mgmt ''
__POST__
""".replace("__ADDR__", addr).replace("__PRE__", pre).replace("__POST__", post), timeout=180)

        # A1: BT_ADDRESS in bt.conf
        rc, o = attempt(CONF_ADDR)
        k = _kv(o)
        check("B6: BT_ADDRESS from bt.conf is staged as a 64-byte record, 0600 in a 0700 directory in /run, and copied 0600 into the firmware tree",
              "KMSG bt: address record from bt.conf: usable (never shown)" in o and k.get("SNAP_REC_MODE") == "600"
              and k.get("SNAP_REC_SIZE") == "64" and k.get("SNAP_DIR_MODE") == "700" and k.get("SNAP_FW_MODE") == "600"
              and k.get("SNAP_FW_SAME") == "yes" and k.get("SNAP_REC_SHA") == hashlib.sha256(CONF_REC).hexdigest(), o)
        check("B6: at the load the stamp is on disk, Bluetooth is a recorded CONSYS user, the lock is held, firmware_class.path is the shared tree",
              k.get("SNAP_STAMP") == "up" and k.get("SNAP_BT_USER") == "on" and k.get("SNAP_LOCK") == "held"
              and k.get("SNAP_FWPATH") == "/run/solis-wifi/firmware"
              and "KMSG bt: before: vcn18=0 vcn28=0 vcn33_bt=0 vcn33_wifi=0 conn=off (no user)" in o, o)
        check("B6: a failed load rolls back cleanly: user record and stamp removed, not disabled",
              "KMSG bt: FAILED: modprobe btmtkstp failed; rolling back" in o and k.get("RES") == "exit-code"
              and k.get("ATT") == "no" and k.get("DIS") == "no" and k.get("BTUSER") == "none", o)
        check("B6: a failed load retires the address record from both RAM places (/run/solis-bt and the firmware tree); the Wi-Fi firmware stays",
              k.get("REC") == "no" and k.get("TREE") == "no" and k.get("FWOK") == "yes", o)

        # A2: the nvdata file holds a vendor default: nothing is staged, and that is not an error
        rc, o = attempt("")
        k = _kv(o)
        check("B6: a vendor-default record in nvdata is rejected: nothing staged in /run or in the tree, the load still goes ahead (unconfigured controller)",
              "KMSG bt: address record from nvdata: vendor-default (never shown)" in o and k.get("SNAP_REC_MODE") == "none"
              and k.get("SNAP_FW_MODE") == "none" and k.get("SNAP_STAMP") == "up" and k.get("TREE") == "no"
              and "KMSG bt: FAILED: modprobe btmtkstp failed" in o and k.get("DIS") == "no", o)

        # A3: nvdata unreadable: the BinRegion copy (66 bytes, usable) is taken as it is
        rc, o = attempt("", pre=f"echo {_b64(_DEBUGFS)} | base64 -d > /usr/local/sbin/debugfs; chmod +x /usr/local/sbin/debugfs",
                        post="rm -f /usr/local/sbin/debugfs")
        k = _kv(o)
        check("B6: with nvdata unreadable the 66-byte record of the nvram BinRegion is staged 0600 (and the reason nvdata failed is logged)",
              re.search(r"KMSG bt: address record from nvram BinRegion \(nvdata: (?:no|cannot inspect) /APCFG/APRDEB/BT_Addr on [^\n]*\): usable \(never shown\)", o) is not None
              and k.get("SNAP_REC_MODE") == "600" and k.get("SNAP_REC_SIZE") == "66" and k.get("SNAP_FW_MODE") == "600"
              and k.get("SNAP_FW_SAME") == "yes" and k.get("SNAP_REC_SHA") == hashlib.sha256(BIN_REC).hexdigest()
              and k.get("REC") == "no" and k.get("TREE") == "no", o)

        # A4: a BT_ADDRESS that is not a usable public address stops the unit before anything is loaded
        rc, o = m.script(". /run/standin/lib.sh\nrails 0 0 0 0 off\nc0=$(calls)\n" + "".join(
            f"btconf mgmt '{a}'; mark; echo \"A4_{i} $(ustart solis-bt.service) $(state) WHY=$(ksince | grep -o 'bt: skipped:.*')\"\n"
            for i, (a, _) in enumerate(BAD_ADDRS)) + "btconf mgmt ''\necho NEWCALLS=$(( $(calls) - c0 ))\n", timeout=180)
        good = all("RES=exec-condition" in _line(o, f"A4_{i}") and why in _line(o, f"A4_{i}") and "ATT=no DIS=no REC=no" in _line(o, f"A4_{i}")
                   and "TREE=no" in _line(o, f"A4_{i}") for i, (_, why) in enumerate(BAD_ADDRS))
        check("B6: BT_ADDRESS of the vendor-default, group, zero or malformed kind is refused at the condition step (no stamp, no load, nothing staged)",
              good and "NEWCALLS=0" in o, o)

        # leaks: none of the addresses used so far, in any spelling, in the kernel log, the journal, the status output or on disk
        pat = _leak_pattern(CONF_ADDR, BIN_ADDR, NVD_ADDR, *[a for a, _ in BAD_ADDRS if a.count(":") == 5 and a.strip("0:")])
        rc, o = m.script(r"""
. /run/standin/lib.sh
P='__PAT__'
echo CANARY=$(echo 'x 02-53-4F-4C-22-01 y' | grep -i -c -E "$P")
echo LEAK_DMESG=$(dmesg | grep -i -c -E "$P") DMESG_LINES=$(dmesg | grep -c 'solis-debian: bt:')
journalctl -b --no-pager > /run/standin/journal 2>/dev/null
echo LEAK_JOURNAL=$(grep -i -c -E "$P" /run/standin/journal) JOURNAL_LINES=$(grep -c 'solis-debian: bt:' /run/standin/journal)
{ solis-bt status; systemctl --no-pager -l status solis-bt.service; } > /run/standin/status 2>&1
echo LEAK_STATUS=$(grep -i -c -E "$P" /run/standin/status) STATUS_LINE=$(grep -c '^address record in RAM: no (never shown)$' /run/standin/status)
echo LEAK_DISK=$(grep -r -i -l -E "$P" /etc /var 2>/dev/null | wc -l)
echo LEAK_RUN=$(grep -r -i -l -E "$P" /run/solis-bt /run/solis-consys /run/solis-wifi /run/systemd 2>/dev/null | wc -l)
rm -f /run/standin/journal /run/standin/status
""".replace("__PAT__", pat), timeout=180)
        k = _kv(o)
        check("B6: zero address leaks in dmesg, the journal and the status output (the search itself is shown to work)",
              k.get("CANARY") == "1" and k.get("LEAK_DMESG") == "0" and k.get("LEAK_JOURNAL") == "0" and k.get("LEAK_STATUS") == "0"
              and int(k.get("DMESG_LINES") or 0) > 10 and int(k.get("JOURNAL_LINES") or 0) > 10 and k.get("STATUS_LINE") == "1", o)
        check("B6: no address left on disk (/etc, /var) or as text in /run once BT_ADDRESS is removed again",
              k.get("LEAK_DISK") == "0" and k.get("LEAK_RUN") == "0", o)

        # the lock: solis-wifi waits while solis-bt holds it; solis-bt's own solis-wifi children run under it
        rc, o = m.script(r"""
. /run/standin/lib.sh
rails 0 0 0 0 off; echo sleep:8 > $S/modprobe.mode
mark; systemctl start --no-block solis-bt.service
n=0; while [ $n -lt 300 ] && ! ksince | grep -q 'TEST: modprobe btmtkstp sleeping'; do sleep 0.2; n=$((n + 1)); done
echo REACHED=$(ksince | grep -c 'TEST: modprobe btmtkstp sleeping')
echo THIRD=$(flock -n /run/solis-consys.lock true 2>/dev/null && echo free || echo held)
t0=$(cut -d' ' -f1 /proc/uptime)
out=$(solis-wifi firmware 2>&1); echo "FW_RC=$? FW_OUT=$out"
echo WAITED=$(awk -v a=$t0 -v b=$(cut -d' ' -f1 /proc/uptime) 'BEGIN { printf "%d", (b - a) * 10 }')
ksince | grep -o -E 'bt: bring-up|wifi: firmware \(|TEST: modprobe btmtkstp sleeping|bt: FAILED: modprobe' | sed 's/^/SEQ /'
sleep 2; state
echo AFTER=$(flock -n /run/solis-consys.lock true 2>/dev/null && echo free || echo held)
echo fail > $S/modprobe.mode
""", timeout=240)
        k = _kv(o)
        seq = re.findall(r"^SEQ (.*)$", o, re.M)
        check("B6: while solis-bt holds /run/solis-consys.lock nobody else gets it, and solis-wifi firmware waits for the release",
              k.get("REACHED") == "1" and k.get("THIRD") == "held" and k.get("FW_RC") == "0" and "ok: /run/solis-wifi/firmware" in o
              and int(k.get("WAITED") or 0) >= 50 and seq[-2:] == ["bt: FAILED: modprobe", "wifi: firmware ("] and k.get("AFTER") == "free", o)
        check("B6: solis-bt's own calls of solis-wifi (firmware, in check and in up) run under its lock without a deadlock",
              seq == ["wifi: firmware (", "bt: bring-up", "wifi: firmware (", "TEST: modprobe btmtkstp sleeping",
                      "bt: FAILED: modprobe", "wifi: firmware ("], str(seq))

        # rail accounting as solis-bt status reports it: nobody, Bluetooth only, Wi-Fi + Bluetooth.  Bluetooth counts
        # by the kernel's bt_state, and that only while mtk_wcn_mainline is loaded.
        rc, o = m.script(r"""
. /run/standin/lib.sh
st() { solis-bt status 2>/dev/null | grep -E '^(kernel Bluetooth function state|unconfirmed off this boot|CONSYS users|rails):' | tr '\n' '|'; echo; }
rm -rf /run/solis-consys/users; btstate -; mods -
rails 0 0 0 0 off; echo "R1 $(st)"
rails 0 0 0 1 off; echo "R1N $(st)"
rails 0 0 0 0 on;  echo "R1C $(st)"
btstate on; rails 1 0 2 0 on; echo "R0 $(st)"
mods __BASE__ btmtkstp
echo "R2 $(st)"
rails 1 0 2 1 on;  echo "R2N $(st)"
rails 1 0 2 0 off; echo "R2C $(st)"
mkdir -p /run/solis-consys/users; echo on > /run/solis-consys/users/wifi
rails 1 0 2 1 on;  echo "R3 $(st)"
rails 1 0 2 0 on;  echo "R3N $(st)"
rails 1 1 2 1 on;  echo "R3V $(st)"
btstate off
rails 1 0 1 1 on;  echo "R4 $(st)"
for w in turning_on turning_off unknown; do btstate $w; echo "R6_$w $(st)"; done
btstate -; echo "R7 $(st)"
btstate off; echo unconfirmed > /run/solis-consys/users/bt
echo "R5 $(st)"
rm -rf /run/solis-consys/users; btstate -; mods -
""".replace("__BASE__", BASE), timeout=300)

        def s4(state, unconf, users, rails):
            return f"kernel Bluetooth function state: {state}|unconfirmed off this boot: {unconf}|CONSYS users: {users}|rails: {rails}|"
        check("B6: accounting 'none': no user, all four rails 0, conn off-; one vote left or conn on is a mismatch",
              _line(o, "R1") == s4("absent", "", "", "vcn18=0 vcn28=0 vcn33_bt=0 vcn33_wifi=0 conn=off (no user)")
              and "conn=off? (no user)" in _line(o, "R1N") and "conn=off? (no user)" in _line(o, "R1C"), o)
        check("B6: bt_state only counts while mtk_wcn_mainline is in /proc/modules (a state file saying on, no module: absent, no user)",
              _line(o, "R0").startswith("kernel Bluetooth function state: absent|unconfirmed off this boot: |CONSYS users: |")
              and "conn=off? (no user)" in _line(o, "R0"), o)
        check("B6: accounting 'bt only' (bt_state on): conn on, vcn18/vcn33_bt held, vcn33_wifi 0; a Wi-Fi vote or conn off is a mismatch",
              _line(o, "R2") == s4("on", "", "bt", "vcn18=1 vcn28=0 vcn33_bt=2 vcn33_wifi=0 conn=on (users: bt)")
              and "conn=on? (users: bt)" in _line(o, "R2N") and "conn=on? (users: bt)" in _line(o, "R2C"), o)
        check("B6: accounting 'wifi + bt': vcn33_wifi held as well; without it, or with vcn28 in use, a mismatch",
              _line(o, "R3") == s4("on", "", "wifi bt", "vcn18=1 vcn28=0 vcn33_bt=2 vcn33_wifi=1 conn=on (users: wifi bt)")
              and "conn=on? (users: wifi bt)" in _line(o, "R3N") and "conn=on? (users: wifi bt)" in _line(o, "R3V"), o)
        check("B6: bt_state off: Wi-Fi alone.  turning_on, turning_off, unknown and an unreadable state all keep Bluetooth a user",
              _line(o, "R4") == s4("off", "", "wifi", "vcn18=1 vcn28=0 vcn33_bt=1 vcn33_wifi=1 conn=on (users: wifi)")
              and all(_line(o, f"R6_{w}").startswith(f"kernel Bluetooth function state: {w}|") and "|CONSYS users: wifi bt|" in _line(o, f"R6_{w}")
                      for w in ("turning_on", "turning_off", "unknown"))
              and _line(o, "R7").startswith("kernel Bluetooth function state: unreadable|") and "|CONSYS users: wifi bt|" in _line(o, "R7"), o)
        check("B6: an unconfirmed off keeps Bluetooth a user although bt_state is off, and status names it",
              _line(o, "R5").startswith("kernel Bluetooth function state: off|unconfirmed off this boot: bt|CONSYS users: wifi bt|"), o)

        # what the accounting does at the two services' entry points
        rc, o = m.script(r"""
. /run/standin/lib.sh
echo fail > $S/modprobe.mode
wst() { echo "DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no) ATT=$([ -e /var/lib/solis/wifi/attempt ] && echo yes || echo no) WIFIUSER=$(cat /run/solis-consys/users/wifi 2>/dev/null || echo none)"; }
btstate on; mods __BASE__ btmtkstp; rails 1 0 2 0 on
mark; echo "WA $(ustart solis-wifi.service) $(wst) FAILED=$(ksince | grep -c 'wifi: FAILED: modprobe wlan_drv_gen2 failed')"
rails 0 0 0 0 off
mark; echo "WB $(ustart solis-wifi.service) $(wst) TXT=$(cat /var/lib/solis/wifi/disabled 2>/dev/null)"
solis-wifi enable > /dev/null
btstate unknown; mods __BASE__; rails 1 0 2 0 on
mark; echo "WC $(ustart solis-wifi.service) $(wst) WHY=$(ksince | grep -o 'wifi: skipped: .*' | head -n 1)"
btstate off; mods __WL__
mkdir -p /run/solis-consys/users; echo on > /run/solis-consys/users/wifi; rails 1 0 1 1 on
mark; echo "BC $(ustart solis-bt.service) $(state) BEFORE=$(ksince | grep -o 'bt: before:.*')"
rails 0 0 0 0 off
mark; echo "BD $(ustart solis-bt.service) $(state) TXT=$(cat /var/lib/solis/bt/disabled 2>/dev/null)"
solis-bt enable > /dev/null; rm -rf /run/solis-consys/users; btstate -; mods -
""".replace("__BASE__", BASE).replace("__WL__", WL), timeout=300)
        wa, wb, wc, bc, bd = (_line(o, t) for t in ("WA", "WB", "WC", "BC", "BD"))
        check("B6: with Bluetooth on (rails 1/0/2/0) solis-wifi's pre-check passes; its failed load rolls back without a disable",
              "RES=exit-code" in wa and "DIS=no ATT=no WIFIUSER=none" in wa and "FAILED=1" in wa, o)
        check("B6: with Bluetooth on but the rails off solis-wifi refuses and disables, naming the other user",
              "DIS=yes" in wb and "not as expected before bring-up (other CONSYS users: bt;" in wb, o)
        check("B6: with bt_state unknown solis-wifi does not start (skipped, not disabled): the CONSYS state is not known",
              "RES=exec-condition" in wc and "DIS=no ATT=no" in wc and "the kernel Bluetooth function state is unknown" in wc, o)
        check("B6: with Wi-Fi up (rails 1/0/1/1) solis-bt's pre-check passes; its rollback leaves Wi-Fi's user record alone",
              "BEFORE=bt: before: vcn18=1 vcn28=0 vcn33_bt=1 vcn33_wifi=1 conn=on (users: wifi)" in bc
              and "ATT=no DIS=no REC=no BTUSER=none WIFIUSER=on" in bc, o)
        check("B6: with Wi-Fi recorded as up but the rails off solis-bt refuses and disables, naming the other user",
              "DIS=yes" in bd and "not as expected before bring-up (other CONSYS users: wifi;" in bd and "WIFIUSER=on" in bd, o)

        # WIFI_UNLOAD=yes: the Wi-Fi leaves go one at a time with rmmod; the CONSYS base only when nothing can be on
        rc, o = m.script(f"echo {_b64(_TIMEOUT)} | base64 -d > /usr/local/sbin/timeout; chmod +x /usr/local/sbin/timeout\n" + r"""
. /run/standin/lib.sh
mknod /dev/wmtWifi c 1 3
sed -i 's/^WIFI_UNLOAD=no/WIFI_UNLOAD=yes/' /etc/solis/wifi.conf
echo ok > $S/modprobe.mode; echo ok > $S/rmmod.mode
wdown() { # wdown <rails before> <rails after the radio is off>
	mkdir -p /run/solis-consys/users; echo on > /run/solis-consys/users/wifi
	rails $1; echo "$2" > $S/wifi-off.rails; : > $S/calls
	mark; solis-wifi down > /dev/null 2>&1; rc=$?
	echo "RC=$rc KEPT=$(ksince | grep -c 'wifi: CONSYS base modules kept: ') GONE=$(ksince | grep -c 'wifi: CONSYS base modules unloaded') DOWN=$(ksince | grep -c 'wifi: down$') RMMOD=$(sed -n 's/^[0-9.]* rmmod //p' $S/calls | tr '\n' ',') MODPROBE=$(grep -c ' modprobe ' $S/calls) DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no) WIFIUSER=$(cat /run/solis-consys/users/wifi 2>/dev/null || echo none) LEFT=$(awk '{ print $1 }' /proc/modules | tr '\n' ',') WHY=$(ksince | sed -n 's/.*wifi: CONSYS base modules kept: //p' | head -n 1)"
}
btstate on; mods __WL__ btmtkstp
echo "U1 $(wdown '1 0 2 1 on' '1 0 2 0 on')"
btstate off; mods __WL__ btmtkstp
echo "U2 $(wdown '1 0 1 1 on' '0 0 0 0 off')"
btstate unknown; mods __WL__
echo "U5 $(wdown '1 0 2 1 on' '1 0 2 0 on')"
btstate off; mods __WL__
echo "U3 $(wdown '1 0 1 1 on' '0 0 0 0 off')"
btstate on; mods __WL__ btmtkstp
echo "U4 $(wdown '1 0 2 1 on' '0 0 0 0 off')"
solis-wifi enable > /dev/null; btstate -; mods -; rm -rf /run/solis-consys/users
sed -i 's/^WIFI_UNLOAD=yes/WIFI_UNLOAD=no/' /etc/solis/wifi.conf
""".replace("__WL__", WL), timeout=400)
        u1, u2, u3, u4, u5 = (_line(o, t) for t in ("U1", "U2", "U3", "U4", "U5"))
        leaves = "RC=0 KEPT=1 GONE=0 DOWN=1 RMMOD=wlan_drv_gen2,wmt_chrdev_wifi, MODPROBE=0 DIS=no WIFIUSER=none LEFT=mtk_wcn_mainline,btif,wmt_drv,"
        check("B6: WIFI_UNLOAD=yes with Bluetooth on: rmmod of wlan_drv_gen2 and wmt_chrdev_wifi only, the CONSYS base is kept (btmtkstp is loaded)",
              leaves + "btmtkstp, " in u1 and "WHY=btmtkstp is loaded" in u1, o)
        check("B6: WIFI_UNLOAD=yes with btmtkstp loaded but bt_state off (unconfigured controller): base kept as well",
              leaves + "btmtkstp, " in u2 and "WHY=btmtkstp is loaded" in u2, o)
        check("B6: WIFI_UNLOAD=yes with btmtkstp gone but bt_state unknown: base kept (nothing proves Bluetooth off)",
              leaves + " " in u5 and "WHY=Bluetooth function state is unknown" in u5, o)
        check("B6: WIFI_UNLOAD=yes without Bluetooth (bt_state off): leaves, then wmt_drv, btif, mtk_wcn_mainline, each by its own rmmod; nothing left",
              "RC=0 KEPT=0 GONE=1 DOWN=1 RMMOD=wlan_drv_gen2,wmt_chrdev_wifi,wmt_drv,btif,mtk_wcn_mainline, MODPROBE=0 DIS=no WIFIUSER=none LEFT= " in u3, o)
        check("B6: Wi-Fi off while Bluetooth is on but the rails are all off: unconfirmed, disabled, nothing unloaded",
              "RC=1 KEPT=0 GONE=0 DOWN=0 RMMOD= MODPROBE=0 DIS=yes WIFIUSER=unconfirmed" in u4, o)

        # solis-bt down: nothing loaded, leftovers, a clean down, the two good exit lines, a module that will not go
        down_lib = r"""
. /run/standin/lib.sh
btdown() { mark; solis-bt down > /dev/null 2>&1; echo "RC=$? $(state) DOWNLINE=$(ksince | grep -c 'bt: down (') UNCONF=$(ksince | grep -c 'an earlier Bluetooth off is unconfirmed') RMMOD=$(sed -n 's/^[0-9.]* rmmod //p' $S/calls | tr '\n' ',') MODPROBE=$(grep -c ' modprobe ' $S/calls)"; }
up_state() { mkdir -p /run/solis-consys/users; echo on > /run/solis-consys/users/bt; btstate on; mods __BASE__ btmtkstp; : > $S/calls; }
""".replace("__BASE__", BASE)
        rc, o = m.script(down_lib + r"""
stage() { # an address record in both RAM places, as a bring-up leaves it
	install -d -m 700 /run/solis-bt; head -c 64 /dev/zero | tr '\0' 'S' > /run/solis-bt/BT_Addr; chmod 600 /run/solis-bt/BT_Addr
	SOLIS_BT_STAGING=1 solis-wifi firmware > /dev/null 2>&1
	echo "STAGED=$([ -e /run/solis-bt/BT_Addr ] && [ -e $F/nvram/BT_Addr ] && echo yes || echo no)"
}
rails 0 0 0 0 off; rm -rf /run/solis-consys/users; btstate -; mods -; : > $S/calls
echo "D0 $(btdown)"
stage; echo "D0S $(btdown)"
echo ok > $S/rmmod.mode; up_state; stage
echo "D1 $(btdown) STATE=$(cat $S/bt_state)"; mods -
echo never-on > $S/rmmod.mode; up_state; btstate off
echo "D1N $(btdown)"; mods -
echo stuck > $S/rmmod.mode; up_state
echo "D6 $(btdown) SEEN=$(grep -c '^btmtkstp ' /proc/modules)"
solis-bt enable > /dev/null 2>&1; rm -rf /run/solis-consys/users; btstate -; mods -; echo ok > $S/rmmod.mode
""", timeout=400)
        d0, d0s, d1, d1n, d6 = (_line(o, t) for t in ("D0", "D0S", "D1", "D1N", "D6"))
        check("B6: solis-bt down with nothing loaded does nothing (no stamp, no rmmod, no modprobe)",
              "RC=0 ATT=no DIS=no" in d0 and "DOWNLINE=0" in d0 and "RMMOD= MODPROBE=0" in d0, o)
        check("B6: solis-bt down while already down retires a left-over address record from both RAM places; the Wi-Fi firmware stays",
              o.count("STAGED=yes") == 2 and "RC=0 ATT=no DIS=no REC=no" in d0s and "TREE=no FWOK=yes" in d0s, o)
        check("B6: a clean down: rmmod btmtkstp alone, 'unloaded; BT function off confirmed', bt_state off, user record released",
              "RC=0 ATT=no DIS=no REC=no BTUSER=none" in d1 and "DOWNLINE=1" in d1 and "RMMOD=btmtkstp, MODPROBE=0" in d1 and "STATE=off" in d1, o)
        check("B6: a clean down retires the address record from both RAM places; the Wi-Fi firmware stays", "TREE=no FWOK=yes" in d1 and "REC=no" in d1, o)
        check("B6: 'unloaded; BT function was never switched on' is a confirmed off as well",
              "RC=0 ATT=no DIS=no REC=no BTUSER=none" in d1n and "DOWNLINE=1" in d1n, o)
        check("B6: a btmtkstp that is still in /proc/modules after its rmmod is an unconfirmed off (exit 1, disabled, latch)",
              "RC=1 ATT=no DIS=yes" in d6 and "BTUSER=unconfirmed" in d6 and "DOWNLINE=0" in d6 and "SEEN=1" in d6, o)

        # an unconfirmed off: the latch survives solis-bt enable, blocks the unit and the CLI, and only
        # solis-bt reconcile clears it, and only once bt_state is off and the rails are off
        rc, o = m.script(down_lib + r"""
rec() { out=$(solis-bt reconcile 2>&1); echo "RC=$? BTUSER=$(cat /run/solis-consys/users/bt 2>/dev/null || echo none) OUT=$out"; }
rails 0 0 0 0 off; echo fail > $S/modprobe.mode
echo not-confirmed > $S/rmmod.mode; up_state
echo "D2 $(btdown) STATE=$(cat $S/bt_state)"
echo "D2TXT $(cat /var/lib/solis/bt/disabled 2>/dev/null)"
echo "D2ST $(solis-bt status 2>/dev/null | grep -E '^(kernel Bluetooth function state|unconfirmed off this boot|CONSYS users):' | tr '\n' '|')"
echo "D3 $(btdown)"
echo "L1 DIS_BEFORE=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no) OUT=$(solis-bt enable 2>&1 | tr '\n' ' ') DIS=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no) BTUSER=$(cat /run/solis-consys/users/bt 2>/dev/null)"
: > $S/calls
mark; echo "L2 $(ustart solis-bt.service) $(state) WHY=$(ksince | grep -o 'bt: skipped: .*' | head -n 1)"
mark; solis-bt up > /dev/null 2>&1; echo "L3 RC=$? $(state) CALLS=$(calls) WHY=$(ksince | grep -o 'bt: FAILED: .*' | head -n 1)"
echo "L4 $(rec)"
btstate off; rails 1 0 2 0 on; echo "L5 $(rec)"
rails 0 0 0 0 off; echo "L6 $(rec)"
mark; echo "L7 $(ustart solis-bt.service) $(state) FAILED=$(ksince | grep -c 'bt: FAILED: modprobe btmtkstp failed')"
echo silent > $S/rmmod.mode; up_state
echo "D4 $(btdown)"; btstate off; solis-bt reconcile > /dev/null 2>&1; solis-bt enable > /dev/null 2>&1
echo state-unknown > $S/rmmod.mode; up_state
echo "D5 $(btdown) STATE=$(cat $S/bt_state)"; btstate off; solis-bt reconcile > /dev/null 2>&1; solis-bt enable > /dev/null 2>&1
echo "END BTUSER=$(cat /run/solis-consys/users/bt 2>/dev/null || echo none) DIS=$([ -e /var/lib/solis/bt/disabled ] && echo yes || echo no)"
rm -rf /run/solis-consys/users; btstate -; mods -; echo ok > $S/rmmod.mode
echo MODPROBE_R=$(dmesg | grep -c 'TEST: VIOLATION: modprobe -r')
rm -f /usr/local/sbin/modprobe /usr/local/sbin/rmmod /usr/local/sbin/depmod /usr/local/sbin/timeout /dev/wmtWifi
echo FAILED_UNITS=$(systemctl --failed --no-legend --plain | awk '{print $1}' | tr '\n' ',')
""", timeout=500)
        d2, d3, d4, d5 = (_line(o, t) for t in ("D2", "D3", "D4", "D5"))
        l1, l2, l3, l4, l5, l6, l7 = (_line(o, f"L{n}") for n in range(1, 8))
        check("B6: 'unloaded; BT function state unknown: NOT confirmed off' is an unconfirmed off: exit 1, disabled, Bluetooth stays a CONSYS user",
              "RC=1 ATT=no DIS=yes" in d2 and "BTUSER=unconfirmed" in d2 and "DOWNLINE=0" in d2 and "STATE=unknown" in d2
              and "Bluetooth off unconfirmed during down" in _line(o, "D2TXT")
              and _line(o, "D2ST") == "kernel Bluetooth function state: unknown|unconfirmed off this boot: bt|CONSYS users: bt|", o)
        check("B6: after an unconfirmed off a second down changes nothing and says the record stays until reboot or reconcile",
              "RC=1" in d3 and "BTUSER=unconfirmed" in d3 and "UNCONF=1" in d3, o)
        check("B6: the unconfirmed latch survives solis-bt enable (the durable marker goes, the record stays, enable says so)",
              "DIS_BEFORE=yes" in l1 and "blocked this boot: unconfirmed off of bt (reboot, or solis-bt reconcile)" in l1
              and "DIS=no BTUSER=unconfirmed" in l1, o)
        check("B6: while latched the unit is skipped and `solis-bt up` refuses, both naming the latch; nothing is loaded",
              "RES=exec-condition" in l2 and "ATT=no DIS=no" in l2 and "bt: skipped: unconfirmed off of bt this boot" in l2
              and "RC=2" in l3 and "ATT=no DIS=no" in l3 and "CALLS=0" in l3 and "bt: FAILED: not starting: unconfirmed off of bt this boot" in l3, o)
        check("B6: solis-bt reconcile refuses while bt_state is unknown, and while the rails still show Bluetooth",
              "RC=1 BTUSER=unconfirmed" in l4 and "no: the kernel Bluetooth state is unknown; only a reboot clears it" in l4
              and "RC=1 BTUSER=unconfirmed" in l5 and "no: CONN/rails do not show Bluetooth off" in l5, o)
        check("B6: with bt_state off and the rails off solis-bt reconcile clears the latch, and the unit starts again",
              "RC=0 BTUSER=none" in l6 and "ok: Bluetooth off confirmed; solis-bt enable allows it again" in l6
              and "RES=exit-code" in l7 and "FAILED=1" in l7 and "DIS=no" in l7, o)
        check("B6: an unload that logs nothing at all (neither confirmation nor failure) is unconfirmed as well",
              "RC=1 ATT=no DIS=yes" in d4 and "BTUSER=unconfirmed" in d4 and "DOWNLINE=0" in d4, o)
        check("B6: the confirmation line without bt_state off is unconfirmed too; both latches were cleared by reconcile afterwards",
              "RC=1 ATT=no DIS=yes" in d5 and "BTUSER=unconfirmed" in d5 and "STATE=unknown" in d5 and "END BTUSER=none DIS=no" in o, o)
        check("B6: `modprobe -r` was never called in this boot (every removal was an rmmod of one module)", "MODPROBE_R=0" in o, o)
        env.shutdown(m, "bt-src", img, pristine)
    finally:
        m.kill()


# ------------------------------------------------------------------ entry point

BOOTS = (
    ({"B1", "B2", "B3", "B4"}, _boot_main),
    ({"B3"}, _boot_flag),
    ({"B5"}, _boot_crash),
    ({"B6"}, _boot_src),
)


def test_bt(check, only=None):
    """Run the Bluetooth groups.  only: e.g. {"B1", "B6"} (default: $SOLIS_BT_ONLY, else everything);
    B7 is checked at the end of every boot that runs."""
    env = _Env(check)
    if only is None and os.environ.get("SOLIS_BT_ONLY"):
        only = {g.strip().upper() for g in os.environ["SOLIS_BT_ONLY"].split(",") if g.strip()}
    print("\n=== bt (Rev 22)" + (f", DRAFT MODE: drafts from {env.drafts}" if env.drafts else "") + " ===", flush=True)
    for groups, fn in BOOTS:
        if only is None or groups & set(only):
            fn(env)
    for f in WORK.glob(f"initramfs-bt*-{os.getpid()}.cpio.gz"):
        f.unlink(missing_ok=True)
