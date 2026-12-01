"""
Rev 21 QEMU test suites (Round 2 hardened, independent cards per negative test):
  - test_charger(): G8 offline charger mode (Q-G8-1/2/3 + Codex G8-1..G8-9)
  - test_flash():   G9 maintenance flasher (Q-G9-1/2/3/4 + Codex G9-1..G9-16)
"""
import hashlib
import os
import re
import struct
import subprocess
import time
from pathlib import Path

from qemu import (CARD, HERE, OUT, WORK, Machine, helper, initrd_with,
                  patch_para_realistic, read_sectors, sha_region, virt_dtb,
                  work_copy)

K7 = HERE.parent.parent
REC_START, REC_SIZE = 2112, 49152
PARA_START, PARA_SIZE = 51264, 1024
BOOT_START, BOOT_SIZE = 553216, 49152


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_sectors(path, start_sector, data):
    assert len(data) % 512 == 0
    with open(path, "r+b") as f:
        f.seek(start_sector * 512)
        f.write(data)


def _sha_card_except(path, skip_ranges):
    """SHA-256 of the entire card omitting sorted (start_sector, n_sectors) ranges."""
    h = hashlib.sha256()
    pos = 0
    with open(path, "rb") as f:
        for s, n in sorted(skip_ranges) + [(CARD, 0)]:
            left = (s - pos) * 512
            f.seek(pos * 512)
            while left > 0:
                b = f.read(min(left, 4 << 20))
                if not b:
                    break
                h.update(b)
                left -= len(b)
            pos = s + n
    return h.hexdigest()


def _make_boot_variants(good_bytes):
    """Derive invalid Android boot image variants from a real built boot image."""
    # 1. bootopt third field = 64
    b64 = bytearray(good_bytes)
    idx = b64[64:576].find(b"bootopt=")
    assert idx >= 0
    b64[64 + idx + 18:64 + idx + 20] = b"64"

    # 2. bootopt= placed at offset 490 (outside LK's 0..489 scanner)
    b490 = bytearray(good_bytes)
    cmd = b"x" * 490 + b"bootopt=64S3,32N2,32N2"
    b490[64:576] = cmd.ljust(512, b"\0")[:512]

    # 3. bootopt= placed at offset 489 (last valid LK offset)
    b489 = bytearray(good_bytes)
    cmd489 = b"x" * 489 + b"bootopt=64S3,32N2,32N2"
    b489[64:576] = cmd489.ljust(512, b"\0")[:512]

    # 4. MediaTek mkimage magic on kernel
    bmk = bytearray(good_bytes)
    bmk[2048:2052] = struct.pack("<I", 0x58881688)

    # 5. Corrupt ramdisk gzip payload (valid 1f8b header, broken CRC -> gzip -t fails)
    bgz = bytearray(good_bytes)
    ks = struct.unpack_from("<I", bgz, 8)[0]
    rs = struct.unpack_from("<I", bgz, 16)[0]
    ro = 2048 + ((ks + 2047) // 2048) * 2048
    bgz[ro + rs - 1] ^= 0xff
    # Recompute Android v0 header SHA-1 so ONLY gzip -t rejects it!
    h = hashlib.sha1()
    h.update(bgz[2048:2048 + ks])
    h.update(struct.pack("<I", ks))
    h.update(bgz[ro:ro + rs])
    h.update(struct.pack("<I", rs))
    h.update(struct.pack("<I", 0))
    bgz[576:596] = h.digest()

    return {
        "bad_bootopt64": bytes(b64),
        "bad_bootopt490": bytes(b490),
        "ok_bootopt489": bytes(b489),
        "bad_mkimg": bytes(bmk),
        "bad_gzip": bytes(bgz),
    }


def _charger_fixtures(charger=True, volt="3900000", vbus_scale=None, vbus_raw="360"):
    c = "fix/sys/class/power_supply/bq256xx-charger"
    b = "fix/sys/class/power_supply/battery"
    l = "fix/sys/class/leds"
    f = lambda t: ("mode", 0o644, t + "\n")
    e = {}
    if charger:
        for n, v in (("input_current_limit", "0"), ("constant_charge_current", "0"),
                     ("constant_charge_voltage", "0"), ("charge_behaviour", "inhibit-charge"),
                     ("online", "1"), ("status", "Charging"), ("charge_guard", "ok"),
                     ("health", "Good")):
            e[f"{c}/{n}"] = f(v)
    for n, v in (("capacity", "50"), ("voltage_now", volt), ("status", "Charging"), ("health", "Good")):
        e[f"{b}/{n}"] = f(v)
    for led in [f"state_bar{i}" for i in range(8)] + ["state_red"]:
        for a in ("brightness", "trigger", "delay_on", "delay_off"):
            e[f"{l}/{led}/{a}"] = f("-")
    if vbus_scale is not None:
        e["fix/sys/bus/iio/devices/iio:device0/name"] = f("vbus-voltage")
        e["fix/sys/bus/iio/devices/iio:device0/in_voltage0_raw"] = f(vbus_raw)
        e["fix/sys/bus/iio/devices/iio:device0/in_voltage0_scale"] = f(vbus_scale)
    e["fix/sys/class/input/event0/device/name"] = f("mtk-pmic-keys")
    e["fix/dev/input/event0"] = ("fifo",)
    e["fix/dev/watchdog"] = ("link", "/dev/watchdog")
    return e


_CHG_CONF = """
CHG_SYSFS_ROOT=/fix/sys
CHG_DEV_ROOT=/fix/dev
CHG_TICK=1
%s
if [ -x /t/drv.sh ] && [ ! -e /run/drv ] && [ "$(tr -d '\\0' < /proc/device-tree/firmware/android/mode 2>/dev/null)" = charger ]; then
\t: > /run/drv
\t/t/drv.sh > /dev/console 2>&1 &
fi
"""

_CHG_DRV = """#!/bin/sh
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
C=/fix/sys/class/power_supply/bq256xx-charger
B=/fix/sys/class/power_supply/battery
L=/fix/sys/class/leds
m() { echo; echo "@@ $*"; }
ring() {
\tr=
\tfor i in 0 1 2 3 4 5 6 7; do
\t\tr="$r$(cut -c1 $L/state_bar$i/trigger)$(cat $L/state_bar$i/brightness) "
\tdone
\techo "ring=$r red=$(cat $L/state_red/trigger)/$(cat $L/state_red/brightness)/$(cat $L/state_red/delay_on)/$(cat $L/state_red/delay_off)"
}
key() { printf '\\0\\0\\0\\0\\0\\0\\0\\0\\001\\0\\164\\0'"$1"'\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0' 1<> /fix/dev/input/event0; }
held() { n=0; for f in /proc/$1/fd/*; do [ "$(readlink "$f" 2>/dev/null)" = "$2" ] && n=$((n + 1)); done; echo $n; }
others() { n=0; for p in /proc/[0-9]*; do [ "${p#/proc/}" = 1 ] && continue; [ "$(held "${p#/proc/}" "$1")" = 0 ] || n=$((n + 1)); done; echo $n; }
emmc() { echo "emmc fro=$(cat /sys/block/mmcblk0/force_ro) ww=$(cat /sys/block/mmcblk0/write_window) mounted=$(grep -c mmcblk /proc/mounts) parts=$(ls -d /sys/block/mmcblk0/mmcblk0p* | wc -l)"; }
"""


def _section(text, tag):
    i = text.find(f"@@ {tag}\n")
    if i < 0:
        return ""
    j = text.find("\n@@ ", i + 1)
    return text[i:j] if j > 0 else text[i:]


def _run_charger_boot(check, name, drv, conf_extra="", extra=None, timeout=220, **fx):
    dt = virt_dtb("charger")
    card = work_copy("normal", f"chg-{name}")
    before = _sha_card_except(card, [])
    base_conf = (K7 / "initramfs/overlay-debian/etc/solis-debian.conf").read_text()
    entries = {
        "etc/solis-debian.conf": ("mode", 0o644, base_conf + "\n" + (_CHG_CONF % conf_extra)),
        "t/drv.sh": _CHG_DRV + drv,
    }
    entries.update(_charger_fixtures(**fx))
    entries.update(extra or {})
    rd = initrd_with(f"chg-{name}", entries)
    m = Machine(card, f"chg-{name}", qemu_args=("-dtb", str(dt)), serial=False, initrd=rd)
    try:
        done = m.wait_exit(timeout)
        text = m.all
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check(f"{name}: card bit-identical afterwards", _sha_card_except(card, []) == before)
    card.unlink(missing_ok=True)
    check(f"{name}: Debian boot never attempted", "solis-init: debian:" not in text and "debian: stage 3" not in text)
    return text, done


def test_charger(check):
    print("\n=== charger (Rev 21 G8) ===")

    # C1: full charger soak past 31 s watchdog period, reprobe drift recovery (G8-3), LEDs, fd hygiene, 3-sample unplug -> poweroff
    text, done = _run_charger_boot(check, "C1", """
sleep 6
m C1a; ring; echo "beh=$(cat $C/charge_behaviour) lim=$(cat $C/input_current_limit)/$(cat $C/constant_charge_current)/$(cat $C/constant_charge_voltage)"
echo "wdt=$(cat /sys/class/watchdog/watchdog0/state) pid1_wdt=$(held 1 /dev/watchdog) pid1_key=$(held 1 /fix/dev/input/event0) others_wdt=$(others /dev/watchdog) pid1=$(tr '\\0' ' ' < /proc/1/cmdline)"; emmc
echo inhibit-charge > $C/charge_behaviour
sleep 3
m C1_reprobe; echo "after_drift_beh=$(cat $C/charge_behaviour)"
sleep 38
m C1b; echo "up=$(cut -d. -f1 /proc/uptime) zombies=$(grep -l '^State:.Z' /proc/[0-9]*/status 2>/dev/null | wc -l)"; emmc
echo 0 > $C/online
sleep 1.2
m C1c; echo "early_unplug beh=$(cat $C/charge_behaviour)"
""")
    c1a, c1r, c1b, c1c = _section(text, "C1a"), _section(text, "C1_reprobe"), _section(text, "C1b"), _section(text, "C1c")
    check("C1: charger entered from /init, 34-part eMMC SAFE",
          "solis-init: charger: charger mode (tick 1s" in text
          and "eMMC (entry): mmcblk0 force_ro=1 write_window=none parts=34 (SAFE)" in text
          and "ASSERTION FAILED" not in text)
    check("C1a: usb profile enabled, ring 50% charging, red off",
          "beh=auto lim=500000/480000/4352000" in c1a
          and "ring=n6 n6 n6 t12 n0 n0 n0 n0  red=none/0" in c1a, c1a[-300:])
    check("C1a: PID 1 solely holds /dev/watchdog and key fd; softdog active",
          bool(re.search(r"wdt=active pid1_wdt=1 pid1_key=[12] others_wdt=0 pid1=/bin/sh /init", c1a)), c1a[-300:])
    check("C1 (G8-3): between-tick charge_behaviour drift/reprobe detected and re-enabled",
          "after_drift_beh=auto" in c1r and "behaviour drifted" in text, c1r[-200:])
    check("C1b: survived >31 s watchdog period, 0 zombies, eMMC locked",
          "zombies=0" in c1b and "emmc fro=1 ww=none mounted=0 parts=34" in c1b
          and "softdog: Initiating" not in text, c1b[-200:])
    check("C1c: still charging before debounce elapsed", "beh=auto" in c1c, c1c[-120:])
    check("C1: debounced unplug -> inhibit, exit eMMC logged, real power-off",
          done and "charger unplugged" in text and "eMMC (exit): mmcblk0 force_ro=1 write_window=none parts=34 (SAFE)" in text
          and "reboot: Power down" in text, text[-500:])

    # C2a: key at 3.5 V denied + active fault NOT clobbered by denied key (G8-3) + repeated denied keys cannot block unplug (G8-6)
    text, done = _run_charger_boot(check, "C2a", """
sleep 5
key '\\001'; sleep 1.2
m C2a; ring
sleep 3
echo hot > $C/charge_guard
sleep 2
key '\\001'; sleep 0.6
m C2a_flt; ring
echo ok > $C/charge_guard
sleep 2
echo 0 > $C/online
sleep 0.5; key '\\001'
sleep 3.5; key '\\001'
""", volt="3500000")
    check("C2a: key at 3.5 V denied (red 100/100)", "below 3600000: staying in charger mode" in text and "red=timer/20/100/100" in _section(text, "C2a"))
    check("C2a (G8-3): denied key press does NOT overwrite active charge_guard=hot solid red fault",
          "red=none/20" in _section(text, "C2a_flt"), _section(text, "C2a_flt")[-200:])
    check("C2a: repeated denied key presses do NOT indefinitely block unplug poweroff (G8-6)", done and "reboot: Power down" in text, text[-400:])

    # C2b: key at 3.7 V restarts cleanly
    text, done = _run_charger_boot(check, "C2b", """
sleep 5
key '\\001'
""", volt="3700000")
    check("C2b: key at 3.7 V restarts cleanly", done and "battery at 3700000 uV (>= 3600000): restarting" in text and "reboot: Restarting system" in text, text[-400:])

    # C3a: G8-1 missing/unreadable charger handler MUST be terminal
    text, done = _run_charger_boot(check, "C3a", "sleep 2\n",
                                   extra={"etc/solis/charger": ("link", "/nonexistent")})
    check("C3a (G8-1): unreadable /etc/solis/charger is terminal",
          done and "FATAL: /etc/solis/charger missing or unreadable" in text
          and ("reboot: Power down" in text or "reboot: Restarting system" in text), text[-500:])

    # C3b: G8-1 returning charger_main (exit 0) MUST be terminal
    text, done = _run_charger_boot(check, "C3b", "sleep 2\n",
                                   extra={"etc/solis/charger": "charger_main() { return 0; }\n"})
    check("C3b (G8-1): returning charger_main (rc=0) is terminal",
          done and "FATAL: charger handler exited unexpectedly (rc=0)" in text
          and ("reboot: Power down" in text or "reboot: Restarting system" in text), text[-500:])

    # C3c: Q-G8-3 dry-run TERM kills PID 1 -> kernel panic -> 5 s restart
    text, done = _run_charger_boot(check, "C3c", """
sleep 5
kill -TERM 1
""", conf_extra="CHG_DRY_RUN=1")
    check("C3c (Q-G8-3): PID 1 exit -> Attempted to kill init -> Rebooting in 5 seconds",
          done and "Attempted to kill init" in text and "Rebooting in 5 seconds" in text, text[-400:])

    # C4a: G8-2 debug hatch opens ONLY when eMMC SAFE, and solis-flash + solis-debian (attach AND check!) refuse in charger mode
    text, done = _run_charger_boot(check, "C4a", """
n=0; while [ $n -lt 60 ] && ! dmesg | grep -q 'debug hatch: USB services ready'; do sleep 1; n=$((n + 1)); done
m C4a
echo "ttyGS0=$([ -c /dev/ttyGS0 ] && echo yes) telnet=$(netstat -ltn 2>/dev/null | grep -c ':23 ') rw=$(for b in /sys/class/block/mmcblk0*; do [ "$(cat "$b/ro")" = 0 ] && echo x; done | wc -l) beh=$(cat $C/charge_behaviour)"
/etc/solis/solis-flash bcb-set --dry-run 0000000000000000000000000000000000000000000000000000000000000000 512 0000000000000000000000000000000000000000000000000000000000000000 512; echo "FLASH_RC=$?"
/usr/local/bin/solis-debian attach; echo "DEBIAN_ATT_RC=$?"
/usr/local/bin/solis-debian check; echo "DEBIAN_CHK_RC=$?"
echo 0 > $C/online
""", extra={"etc/solis/charger-debug": ("mode", 0o644, "")}, timeout=260)
    c4a = _section(text, "C4a")
    check("C4a (G8-2): debug hatch up with all eMMC RO, solis-flash + solis-debian attach & check ALL refuse in charger mode",
          done and "ttyGS0=yes telnet=1 rw=0 beh=auto" in c4a
          and "FLASH_RC=1" in c4a and "forbidden in charger mode" in c4a
          and "DEBIAN_ATT_RC=1" in c4a and "DEBIAN_CHK_RC=1" in c4a
          and "reboot: Power down" in text, c4a[-500:])

    # C4b: G8-2 pre-existing write_window -> eMMC UNSAFE -> debug hatch strictly WITHHELD
    text, done = _run_charger_boot(
        check, "C4b", """
sleep 5
m C4b; echo "ttyGS0=$([ -c /dev/ttyGS0 ] && echo yes || echo no)"
echo 0 > $C/online
""",
        conf_extra="echo '51264 1' > /sys/block/mmcblk0/write_window 2>/dev/null",
        extra={"etc/solis/charger-debug": ("mode", 0o644, "")})
    check("C4b (G8-2): pre-existing write_window -> ASSERTION FAILED and debug hatch WITHHELD",
          done and "ASSERTION FAILED" in text and "withheld while eMMC status is 'unsafe'" in text
          and "ttyGS0=no" in _section(text, "C4b") and "USB services ready" not in text, text[-500:])

    # C5: G8-3 / G8-6 missing charger + invalid VBUS scales ('.', '1.2.3') stay unknown, then valid low VBUS powers off
    text, done = _run_charger_boot(check, "C5", """
sleep 6
m C5a; ring
echo "1.2.3" > /fix/sys/bus/iio/devices/iio:device0/in_voltage0_scale
sleep 5
m C5b; echo "still_up_after_bad_scales=yes"
echo "1.0" > /fix/sys/bus/iio/devices/iio:device0/in_voltage0_scale
""", conf_extra="CHG_WAIT_SECS=2", charger=False, vbus_scale=".", vbus_raw="360")
    check("C5 (G8-3/G8-6): missing charger -> red solid; invalid VBUS scales do NOT false-poweroff; valid low VBUS powers off",
          done and "red=none/20" in _section(text, "C5a")
          and "still_up_after_bad_scales=yes" in _section(text, "C5b")
          and "reboot: Power down" in text, text[-500:])


def _run_rescue_flash_boot(check, card, name, body, dtb_mode=None, extra_files=None, timeout=260,
                           kill_on=None, kill_delay=0.0, kill_when_sector=None):
    head = (
        "#!/bin/sh\nexport PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n"
        "F=/etc/solis/solis-flash; D=/sys/block/mmcblk0\n"
        "m() { echo; echo \"@@ $*\"; }\n"
        "st() { echo \"rc=$1 ww=$(cat $D/write_window | tr ' ' _) fro=$(cat $D/force_ro) "
        "ref=$(cat $D/write_window_refused) hold=$([ -e /run/solis-debian.hold ] && echo yes || echo no) "
        "tmp=$(ls -d /run/solis-flash.* 2>/dev/null | grep -v '\\.log$' | grep -v '\\.step\\.d$' | wc -l)\"; }\n"
        "n=0; while [ $n -lt 80 ] && { [ ! -d $D/mmcblk0p34 ] || [ ! -r /run/solis-monitor.hb ]; }; do sleep 0.2; n=$((n + 1)); done\n"
    )
    tail = "\nm END\nsync\n/sbin/reboot -f\n"
    inittab = (K7 / "initramfs/overlay/etc/inittab").read_text() + "\n::once:/t/auto.sh > /dev/console 2>&1\n"
    base_conf = (K7 / "initramfs/overlay-debian/etc/solis-debian.conf").read_text() + "\nDEB_IMAGE=.r21-force-rescue\n"
    entries = {
        "etc/inittab": ("mode", 0o644, inittab),
        "etc/solis-debian.conf": ("mode", 0o644, base_conf),
        "t/auto.sh": head + body + tail,
    }
    if extra_files:
        entries.update(extra_files)
    rd = initrd_with(f"fl-{name}", entries)
    qargs = ("-dtb", str(virt_dtb(dtb_mode))) if dtb_mode else ()
    m = Machine(card, f"fl-{name}", qemu_args=qargs, serial=False, initrd=rd)
    triggered = False
    try:
        if kill_on:
            triggered = bool(m.expect(re.escape(kill_on), timeout))
            if triggered and kill_when_sector is not None:
                sec, want_prefix = kill_when_sector
                deadline = time.monotonic() + 30.0
                while time.monotonic() < deadline:
                    m._pump(0.02)
                    if read_sectors(card, sec, 1)[:len(want_prefix)] == want_prefix:
                        break
                    if m.p.poll() is not None:
                        break
            elif triggered and kill_delay > 0:
                time.sleep(kill_delay)
            m.p.kill()
            m.p.wait()
            m._pump(0.2)
            done = False
        else:
            done = m.wait_exit(timeout)
        text = m.all
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    if kill_on:
        return text, triggered
    return text, done


def _seed_card(name, boot_bytes=None, rec_bytes=None, bcb_cmd=b""):
    """Create a fresh, independently initialized card image."""
    c = work_copy("normal", name)
    patch_para_realistic(c, bcb_cmd)
    if boot_bytes is not None:
        _write_sectors(c, BOOT_START, boot_bytes)
    if rec_bytes is not None:
        _write_sectors(c, REC_START, rec_bytes)
    return c


def test_flash(check):
    print("\n=== flash (Rev 21 G9) ===")
    # Distinct valid boot images: stage1 as initial "original boot" (analogous to Stock boot),
    # stage2 as candidate recovery/promotion target!
    orig_boot = (K7 / "boot_mainline7.img").read_bytes()
    b_sha, b_len = _sha(orig_boot), len(orig_boot)
    good = (K7 / "boot_mainline7_stage2.img").read_bytes()
    g_sha, g_len = _sha(good), len(good)
    g_secs = g_len // 512
    ident = subprocess.run(["perl", str(K7 / "deb-kernel/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis"),
                            "identity", str(K7 / "boot_mainline7_stage2.img")],
                           capture_output=True, text=True, check=True).stdout
    base_notes_sha = re.search(r"^KERNEL_NOTES=([0-9a-f]{64})$", ident, re.M).group(1)
    wrong_notes_sha = "0" * 64
    v = _make_boot_variants(good)
    img_files = {
        "t/good.bin": ("mode", 0o644, good),
        "t/bad_bootopt64.bin": ("mode", 0o644, v["bad_bootopt64"]),
        "t/bad_bootopt490.bin": ("mode", 0o644, v["bad_bootopt490"]),
        "t/ok_bootopt489.bin": ("mode", 0o644, v["ok_bootopt489"]),
        "t/bad_mkimg.bin": ("mode", 0o644, v["bad_mkimg"]),
        "t/bad_gzip.bin": ("mode", 0o644, v["bad_gzip"]),
    }

    # --- F1: status, G9-2 default_ro_main=Y, G9-10 image checks (+gzip -t), G9-3 return-boot pin,
    #         write-recovery tightened window + D4 skip + --force, exact card padding untouched ---
    card1 = _seed_card("fl-F1", boot_bytes=orig_boot)
    p0_f1 = WORK / "fl-F1-p0.img"
    subprocess.run(["cp", "--sparse=always", str(card1), str(p0_f1)], check=True)
    text, done = _run_rescue_flash_boot(check, card1, "F1", f"""
m A1; $F status {g_sha} {g_len}; st $?
m A2; $F verify-img /t/bad_bootopt64.bin {_sha(v['bad_bootopt64'])} {len(v['bad_bootopt64'])}; st $?
m A3; $F verify-img /t/bad_bootopt490.bin {_sha(v['bad_bootopt490'])} {len(v['bad_bootopt490'])}; st $?
m A4; $F verify-img /t/ok_bootopt489.bin {_sha(v['ok_bootopt489'])} {len(v['ok_bootopt489'])}; st $?
m A5; $F verify-img /t/bad_mkimg.bin {_sha(v['bad_mkimg'])} {len(v['bad_mkimg'])}; st $?
m A5g; $F verify-img /t/bad_gzip.bin {_sha(v['bad_gzip'])} {len(v['bad_gzip'])}; st $?
m A6; $F bcb-set {g_sha} {g_len} {b_sha} {b_len}; st $?
m A6b; $F write-recovery /t/good.bin {g_sha} {g_len} {'f'*64} {b_len}; st $?
m A7; $F write-recovery --dry-run /t/good.bin {g_sha} {g_len} {b_sha} {b_len}; st $?
m A8; $F write-recovery /t/good.bin {g_sha} {g_len} {b_sha} {b_len}; st $?
m A9; $F write-recovery /t/good.bin {g_sha} {g_len} {b_sha} {b_len}; st $?
m A10; $F write-recovery --force /t/good.bin {g_sha} {g_len} {b_sha} {b_len}; st $?
""", extra_files=img_files)
    check("F1: rescue ran to completion", done and "@@ END" in text)
    check("F1 A1 (G9-2/G9-16): status shows DEFAULT_RO_MAIN=Y, locked, refused=0, BCB clear, STATE=not-ready",
          all(x in _section(text, "A1") for x in ("DEFAULT_RO_MAIN=Y", "FORCE_RO=1", "WRITE_WINDOW=none", "WRITE_WINDOW_REFUSED=0", "BCB=clear", "STATE=not-ready", "rc=0")), _section(text, "A1")[-300:])
    check("F1 A2/A3/A4/A5/A5g (G9-10): bootopt64, offset 490, mkimg, bad gzip CRC refused; offset 489 accepted",
          "rc=1" in _section(text, "A2") and "rc=1" in _section(text, "A3") and "rc=0" in _section(text, "A4")
          and "rc=1" in _section(text, "A5") and "rc=1" in _section(text, "A5g"))
    check("F1 A6 (G9-3): bcb-set refuses invalid recovery; write-recovery refuses mismatched return boot pin",
          "rc=1 ww=none fro=1" in _section(text, "A6") and "rc=1 ww=none fro=1" in _section(text, "A6b"))
    check("F1 A7 (G9-5/G9-16): write-recovery --dry-run declares exact image sector window & defers settle",
          f"WINDOW={REC_START} {g_secs}" in _section(text, "A7") and "PRE_UNLOCK_SETTLE=deferred-dry-run" in _section(text, "A7") and "rc=0 ww=none fro=1" in _section(text, "A7"))
    check("F1 A8: write-recovery O_DIRECT|O_SYNC writes & verifies recovery, refused=0",
          all(x in _section(text, "A8") for x in ("RECOVERY_BEFORE=differ", f"READBACK_SHA256={g_sha}", "RESULT=ok", "LOCKED=yes", "rc=0", "ref=0")), _section(text, "A8")[-400:])
    check("F1 A9 (D4): second write-recovery skips identical verified image (ACTION=none)",
          "RECOVERY_BEFORE=match" in _section(text, "A9") and "ACTION=none" in _section(text, "A9") and "rc=0" in _section(text, "A9"))
    check("F1 A10 (T-G9-2): write-recovery --force rewrites & verifies",
          "RECOVERY_BEFORE=match" in _section(text, "A10") and f"READBACK_SHA256={g_sha}" in _section(text, "A10") and "RESULT=ok" in _section(text, "A10"))
    check("F1 card: recovery holds exact image and EVERY byte outside exact image (incl. recovery tail padding!) untouched",
          read_sectors(card1, REC_START, g_secs) == good
          and _sha_card_except(card1, [(REC_START, g_secs)]) == _sha_card_except(p0_f1, [(REC_START, g_secs)]))
    card1.unlink(missing_ok=True)
    p0_f1.unlink(missing_ok=True)

    # --- F2: G9-3 bcb-set/bcb-clear pinned return/dest + G9-5 monotonic refused + G9-6 real write AFTER stale refused dd! ---
    card2 = _seed_card("fl-F2", boot_bytes=orig_boot, rec_bytes=good)
    text, done = _run_rescue_flash_boot(check, card2, "F2", f"""
m B1; $F bcb-set {g_sha} {g_len} {b_sha} {b_len}; st $?
m B2; $F bcb-clear {'e'*64} {b_len}; st $?
m B3
P=mmcblk0p3
r0=$(cat $D/write_window_refused)
head -c 512 /dev/zero > /run/z512
echo "mmcblk0 $P" > /run/solis-debian.hold
blockdev --setrw /dev/$P; blockdev --setrw /dev/mmcblk0
echo 0 > $D/force_ro
dd if=/run/z512 of=/dev/$P bs=512 count=1 oflag=direct conv=notrunc 2>/dev/null; ddrc=$?
sync
r1=$(cat $D/write_window_refused)
echo 1 > $D/force_ro; blockdev --setro /dev/$P; rm -f /run/solis-debian.hold
echo "ddrc=$ddrc r0=$r0 r1=$r1"
st 0
m B4; $F bcb-clear {b_sha} {b_len}; st $?
""")
    check("F2 B1 (G9-3): bcb-set succeeds with pinned recovery + pinned return boot, prints ENV/PICACHU digests",
          all(x in _section(text, "B1") for x in ("RESULT=ok", "LOCKED=yes", "ENV_SHA256=", "PICACHU_SHA256=", "rc=0")), _section(text, "B1")[-400:])
    check("F2 B2 (G9-3): bcb-clear refuses mismatched boot pin",
          "RESULT=refused" in _section(text, "B2") and "rc=1" in _section(text, "B2"))
    check("F2 B3 (G9-5): misaligned dd bs=512 exits 0 while monotonic write_window_refused increments",
          "ddrc=0 r0=0 r1=1" in _section(text, "B3"), _section(text, "B3")[-250:])
    check("F2 B4 (G9-6): REAL bcb-clear succeeds cleanly after stale refused write (pre-unlock settle absorbed EIO, refused delta=0)",
          all(x in _section(text, "B4") for x in ("ACTION=bcb-clear", "RESULT=ok", "LOCKED=yes", "rc=0", "ref=1")), _section(text, "B4")[-400:])
    card2.unlink(missing_ok=True)

    # --- F3: S1 killed mid-write (with EQUAL-LENGTH positive proof of partial boot write:
    #         early sector written == good, late sector still == pre-cut original!) -> S1 retry -> S2 -> S3 ---
    card3 = _seed_card("fl-F3", boot_bytes=orig_boot, rec_bytes=good, bcb_cmd=b"boot-recovery")
    p0_f3 = WORK / "fl-F3-p0.img"
    subprocess.run(["cp", "--sparse=always", str(card3), str(p0_f3)], check=True)
    boot_before = read_sectors(p0_f3, BOOT_START, g_secs)
    assert len(boot_before) == len(good) and boot_before[:512] != good[:512] and boot_before[-4096:] != good[-4096:]
    # Kill the exact instant the first chunk commits sector 0 of boot to good[:512] -> guaranteed partial write!
    text, triggered = _run_rescue_flash_boot(
        check, card3, "F3a-kill", f"m E1; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?\n",
        dtb_mode="recovery", kill_on="solis-init: flash: eMMC unlocked",
        kill_when_sector=(BOOT_START, good[:512]))
    boot_after_kill = read_sectors(card3, BOOT_START, g_secs)
    check("F3a: S1 killed mid-write positively tore boot (early sector=new, tail=pre-cut orig, BCB set, recovery intact)",
          triggered and "STATE=S1" in text
          and len(boot_after_kill) == len(boot_before) == len(good)
          and boot_after_kill[:512] == good[:512] and boot_after_kill[:512] != boot_before[:512]
          and boot_after_kill[-4096:] == boot_before[-4096:] and boot_after_kill[-4096:] != good[-4096:]
          and read_sectors(card3, PARA_START, 1)[:13] == b"boot-recovery"
          and read_sectors(card3, REC_START, g_secs) == good,
          f"triggered={triggered} head_new={boot_after_kill[:512]==good[:512]} tail_orig={boot_after_kill[-4096:]==boot_before[-4096:]}")

    text, done = _run_rescue_flash_boot(
        check, card3, "F3b-retry", f"m F1; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?\n",
        dtb_mode="recovery")
    check("F3b: S1 retry completes O_DIRECT|O_SYNC boot write with refused=0",
          done and all(x in _section(text, "F1") for x in ("STATE=S1", "ACTION=write-boot", f"READBACK_SHA256={g_sha}", "RESULT=ok", "LOCKED=yes", "ref=0")), _section(text, "F1")[-400:])

    pref4k_sha = _sha(good[:4096])
    text, done = _run_rescue_flash_boot(check, card3, "F3c-s2", f"""
m G0; $F promote-step {pref4k_sha} 4096; st $?
m G0n; $F promote-step --running-notes {wrong_notes_sha} {g_sha} {g_len}; st $?
m G1; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?
m G2; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?
""", dtb_mode="recovery")
    check("F3c G0 (G9-4): prefix-only digest (4096 B) CANNOT clear BCB in S2",
          "RESULT=refused" in _section(text, "G0") and "rc=1 ww=none" in _section(text, "G0"))
    check("F3c G0n (G9-10): mismatched --running-notes REFUSES promotion",
          "RESULT=refused" in _section(text, "G0n") and "running-notes" in _section(text, "G0n") and "rc=1 ww=none" in _section(text, "G0n"))
    check("F3c G1 (G9-4/G9-10): full verified boot + matching notes clears BCB in S2",
          all(x in _section(text, "G1") for x in ("STATE=S2", f"CANDIDATE_NOTES_SHA256={base_notes_sha}", "ACTION=bcb-clear", "RESULT=ok", "LOCKED=yes", "rc=0")), _section(text, "G1")[-400:])
    check("F3c G2: S3 reports complete with ACTION=none",
          "STATE=S3" in _section(text, "G2") and "ACTION=none" in _section(text, "G2") and "rc=0" in _section(text, "G2"))
    # Strict byte-exact check of ENTIRE card outside exact boot image + BCB sector 0 (verifies boot tail padding untouched too!)
    check("F3 final card: boot & recovery hold exact image, BCB clear, ALL unused tail padding & rest of card bit-identical",
          read_sectors(card3, BOOT_START, g_secs) == good
          and read_sectors(card3, REC_START, g_secs) == good
          and read_sectors(card3, PARA_START, 1)[:32] == bytes(32)
          and read_sectors(card3, PARA_START, 1)[32:] == read_sectors(p0_f3, PARA_START, 1)[32:]
          and _sha_card_except(card3, [(PARA_START, 1), (BOOT_START, g_secs)]) == _sha_card_except(p0_f3, [(PARA_START, 1), (BOOT_START, g_secs)]))
    card3.unlink(missing_ok=True)
    p0_f3.unlink(missing_ok=True)

    # --- F4: Independent cards for torn-set, torn-clear (BOTH directions, G9-12!), and foreign preservation ---
    card4a = _seed_card("fl-F4-tornset", boot_bytes=good, rec_bytes=good, bcb_cmd=b"boot-r")
    text, done = _run_rescue_flash_boot(check, card4a, "F4-tornset", f"""
m T0; $F status {g_sha} {g_len}; st $?
m T1; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?
""", dtb_mode="recovery")
    check("F4a (G9-12): torn-set ('boot-r') classified and converged as S2 -> bcb-clear",
          done and "BCB=torn-set" in _section(text, "T0") and "STATE=S2" in _section(text, "T1")
          and "ACTION=bcb-clear" in _section(text, "T1") and "RESULT=ok" in _section(text, "T1"), _section(text, "T1")[-300:])
    card4a.unlink(missing_ok=True)

    card4b = _seed_card("fl-F4-tornclear", boot_bytes=good, rec_bytes=good, bcb_cmd=b"\x00\x00\x00\x00-recovery")
    text, done = _run_rescue_flash_boot(check, card4b, "F4-tornclear", f"""
m T0; $F status {g_sha} {g_len}; st $?
m T1; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?
""", dtb_mode="recovery")
    check("F4b (G9-12): torn-clear ('\\0\\0\\0\\0-recovery') classified and converged as S2 -> bcb-clear",
          done and "BCB=torn-clear" in _section(text, "T0") and "STATE=S2" in _section(text, "T1")
          and "ACTION=bcb-clear" in _section(text, "T1") and "RESULT=ok" in _section(text, "T1"), _section(text, "T1")[-300:])
    card4b.unlink(missing_ok=True)

    card4c = _seed_card("fl-F4-foreign", boot_bytes=good, rec_bytes=good, bcb_cmd=b"bootonce-bootloader")
    text, done = _run_rescue_flash_boot(check, card4c, "F4-foreign", f"""
m X0; $F bcb-set {g_sha} {g_len} {g_sha} {g_len}; st $?
m X1; $F bcb-clear {g_sha} {g_len}; st $?
m X2; $F promote-step --running-notes {base_notes_sha} {g_sha} {g_len}; st $?
""", dtb_mode="recovery")
    check("F4c (G9-3/G9-12): foreign BCB preserved (bcb-set, bcb-clear, promote-step ALL refuse)",
          done and all("RESULT=refused" in _section(text, t) and "foreign" in _section(text, t) for t in ("X0", "X1", "X2"))
          and read_sectors(card4c, PARA_START, 1)[:19] == b"bootonce-bootloader")
    card4c.unlink(missing_ok=True)

    # --- F5: Independent cards for geometry swap + alias mount + flock + dead-PID starttime auto-relock + TERM relock ---
    card5a = _seed_card("fl-F5-swap", boot_bytes=orig_boot, rec_bytes=good)
    r = helper("sgdisk", "-c", "2:boot", "-c", "25:recovery", str(card5a))
    assert r.returncode == 0, r.stdout + r.stderr
    text, done = _run_rescue_flash_boot(check, card5a, "F5-swap", f"m S0; $F bcb-set {g_sha} {g_len} {b_sha} {b_len}; st $?\n")
    check("F5a (G9-2): swapped same-sized boot/recovery labels refused by geometry check",
          done and "RESULT=refused" in _section(text, "S0") and "starts at sector" in _section(text, "S0") and "ww=none" in _section(text, "S0"))
    card5a.unlink(missing_ok=True)

    card5b = _seed_card("fl-F5-sec", boot_bytes=orig_boot, rec_bytes=good)
    text, done = _run_rescue_flash_boot(check, card5b, "F5-sec", f"""
m M1
mknod /dev/alias_ud b 179 33 2>/dev/null || ln -s /dev/mmcblk0p33 /dev/alias_ud
mkdir -p /mnt/alias && mount -t f2fs -o ro,norecovery /dev/alias_ud /mnt/alias && $F bcb-set {g_sha} {g_len} {b_sha} {b_len}; st $?
umount /mnt/alias
m M2
( exec 8>> /run/solis-maint.lock; flock 8; sleep 4 ) &
sleep 0.5
$F bcb-set --dry-run {g_sha} {g_len} {b_sha} {b_len}; st $?
wait
m M3
echo "pid=99999:start=1 mmcblk0 mmcblk0p2" > /run/solis-debian.hold
echo "{REC_START} {g_secs}" > $D/write_window
blockdev --setrw /dev/mmcblk0p2; blockdev --setrw /dev/mmcblk0
echo 0 > $D/force_ro
sleep 4
echo "after_dead_pid fro=$(cat $D/force_ro) ro2=$(cat /sys/class/block/mmcblk0p2/ro) hold=$([ -e /run/solis-debian.hold ] && echo yes || echo no)"
st 0
m M4
( $F write-recovery --force /t/good.bin {g_sha} {g_len} {b_sha} {b_len} > /run/wr.out 2>&1; echo "tool_rc=$?" >> /run/wr.out ) &
n=0; while [ $n -lt 100 ] && ! dmesg | grep -q 'flash: eMMC unlocked'; do sleep 0.1; n=$((n + 1)); done
echo "unlocked fro=$(cat $D/force_ro) hold=$(cat /run/solis-debian.hold 2>/dev/null | tr ' ' _)"
for p in $(pgrep -f 'solis-flash write-recovery'); do kill -TERM "$p"; done
sleep 3
grep -E 'LOCKED|relocking|tool_rc|RESULT' /run/wr.out
st 0
""", extra_files=img_files)
    check("F5 M1 (G9-7): eMMC mount via /dev/alias_ud caught by mountinfo major:minor",
          "RESULT=refused" in _section(text, "M1") and "by device number" in _section(text, "M1"))
    check("F5 M2 (G9-7): concurrent flock holds /run/solis-maint.lock -> refused",
          "RESULT=refused" in _section(text, "M2") and "holds /run/solis-maint.lock" in _section(text, "M2"))
    check("F5 M3 (G9-7): dead-PID+starttime stale hold auto-relocked by monitor (all nodes RO)",
          "after_dead_pid fro=1 ro2=1 hold=no" in _section(text, "M3"), _section(text, "M3")[-300:])
    m4 = _section(text, "M4")
    check("F5 M4 (G9-8): TERM while unlocked relocks eMMC, clears own hold and temp dir",
          "unlocked fro=0 hold=pid=" in m4 and "LOCKED=yes" in m4 and "tool_rc=130" in m4
          and "fro=1" in m4.splitlines()[-1] and "hold=no tmp=0" in m4.splitlines()[-1], m4[-500:])
    card5b.unlink(missing_ok=True)
