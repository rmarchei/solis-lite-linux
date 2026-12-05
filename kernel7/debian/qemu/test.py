#!/usr/bin/env python3
"""
End-to-end tests of the stage 3 image under qemu (see run.sh, mkdisk.sh, qemu.py).

  test.py fallback   the cases in which Debian must not be started and the
                     card must not be touched
  test.py rescue     the rescue system's side: the USB serial shell that waits
                     for the host, force_ro without a window, solis-debian
                     attach/fsck/detach next to the running monitor, a detach
                     that cannot finish, the edges of the write window, a
                     sparse image, plain "reboot"
  test.py debian     boot Debian and check it from the inside (including a
                     key-authenticated SSH login), slow shutdown, crash, the
                     refusal to start on a filesystem that was not unmounted
                     cleanly, and the way back
  test.py slow       a mount and an e2fsck that together take more than a
                     minute; a shutdown that never finishes; an e2fsck that
                     exceeds its limit; a mount that hangs for good
  test.py failsafe   boot Debian and touch nothing: it reboots itself at 600 s
  test.py direct     the same root as ext4 on the whole userdata partition, no
                     f2fs and no loop device (test_direct.py: boot, crash and
                     journal recovery, refusals, solis-debian, migration from
                     loop mode, solis-flash)
  test.py all        fallback, rescue, debian, wifi, bt, charger, flash, slow, direct
  test.py cards G..  the mkdisk.sh cards groups G boot (all groups but failsafe
                     without G)

Each run works on its own copy of out/debian/qemu/emmc-<variant>.img and leaves
its console logs in out/debian/qemu/logs/.  Set SOLIS_QEMU_WORK to a tmpfs
directory with about 1 GiB free per test running at the same time (see
qemu.py for why); without it the copies go next to the originals.  Exit status
0 = every check passed.

What this proves and what it does not: the kernel is built from the same
sources and patches as the device's, with extra drivers for the emulated
machine (virt.fragment); the initramfs and the Debian image are the very files
that go on the device.  The SoC drivers, the real eMMC (boot areas included),
Android and its own f2fs driver are not involved.  Where a test needs "Android
has mounted and cleanly unmounted its /data", the rescue system's kernel does
that by hand.
"""
import hashlib
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qemu import (CARD, UD_END, UD_SIZE, UD_START, WORK, Machine, helper, initrd_with,  # noqa: E402
                  outside_userdata, read_sectors, sha_region, work_copy)

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  ok    " if ok else "  FAIL  ") + name + (f"   [{detail}]" if detail and not ok else ""), flush=True)
    return bool(ok)


def f2fs_state(img, label):
    """userdata's checkpoint state and consistency, seen from outside with f2fs-tools."""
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


def fsck_card(img, label, want_clean=True):
    state, consistent, fails = f2fs_state(img, label)
    if want_clean:
        check(f"{label}: f2fs checkpoint says cleanly unmounted", "unmount" in state, state)
    check(f"{label}: fsck.f2fs finds no inconsistency", consistent, str(fails[:2]))


# Stand-in for "Android boots, mounts /data and shuts down properly": a plain
# read-write mount and unmount by the rescue system's kernel, done by hand.
ANDROID_STANDIN = """
. /etc/solis-debian.conf
S=$(cat /sys/class/block/$DEB_PART/start); Z=$(cat /sys/class/block/$DEB_PART/size)
(exec 9>> /run/solis-hold.lock; flock 9 && echo "$DEB_DISK $DEB_PART" > /run/solis-debian.hold)
[ "$(cat /sys/block/$DEB_DISK/write_window)" = "$S $Z" ] || echo "$S $Z" > /sys/block/$DEB_DISK/write_window
blockdev --setrw /dev/$DEB_PART; blockdev --setrw /dev/$DEB_DISK
echo 0 > /sys/block/$DEB_DISK/force_ro
mkdir -p /mnt/standin
mount -t f2fs /dev/$DEB_PART /mnt/standin && awk '$2 == "/mnt/standin" && $4 ~ /^rw(,|$)/ { f = 1 } END { exit !f }' /proc/mounts && echo mounted
%s
umount /mnt/standin && echo unmounted
echo 1 > /sys/block/$DEB_DISK/force_ro
rm -f /run/solis-debian.hold
echo "force_ro=$(cat /sys/block/$DEB_DISK/force_ro)"
"""

# Stand-in for "Android boots, mounts /data, replays its fsync log, and
# checkpoints cleanly without CP_UMOUNT_FLAG on reboot" — matching Stock
# Android 8.1 on S018L, where init fails umount(/data) with EBUSY and falls
# back to a clean CP_SYNC checkpoint (cp_status 0x44: CP_UMOUNT_FLAG=0, zero
# orphans/errors/fsck/fsync).
ANDROID_CP_SYNC = """
. /etc/solis-debian.conf
S=$(cat /sys/class/block/$DEB_PART/start); Z=$(cat /sys/class/block/$DEB_PART/size)
(exec 9>> /run/solis-hold.lock; flock 9 && echo "$DEB_DISK $DEB_PART" > /run/solis-debian.hold)
[ "$(cat /sys/block/$DEB_DISK/write_window)" = "$S $Z" ] || echo "$S $Z" > /sys/block/$DEB_DISK/write_window
blockdev --setrw /dev/$DEB_PART; blockdev --setrw /dev/$DEB_DISK
echo 0 > /sys/block/$DEB_DISK/force_ro
mkdir -p /mnt/standin
mount -t f2fs -o fastboot /dev/$DEB_PART /mnt/standin && awk '$2 == "/mnt/standin" && $4 ~ /^rw(,|$)/ { f = 1 } END { exit !f }' /proc/mounts && echo mounted
%s
sync && echo synced
"""


# Stand-in for an Android that does not get to shut down: mounted the ordinary
# way (no "fastboot"), a new file written, appended to and fsynced.  The caller
# resets the machine afterwards.
ANDROID_CRASH = """
. /etc/solis-debian.conf
S=$(cat /sys/class/block/$DEB_PART/start); Z=$(cat /sys/class/block/$DEB_PART/size)
(exec 9>> /run/solis-hold.lock; flock 9 && echo "$DEB_DISK $DEB_PART" > /run/solis-debian.hold)
[ "$(cat /sys/block/$DEB_DISK/write_window)" = "$S $Z" ] || echo "$S $Z" > /sys/block/$DEB_DISK/write_window
blockdev --setrw /dev/$DEB_PART; blockdev --setrw /dev/$DEB_DISK
echo 0 > /sys/block/$DEB_DISK/force_ro
mkdir -p /mnt/standin
mount -t f2fs /dev/$DEB_PART /mnt/standin && awk '$2 == "/mnt/standin" && $4 ~ /^rw(,|$)/ { f = 1 } END { exit !f }' /proc/mounts && echo mounted
dd if=/dev/urandom of=/mnt/standin/android-file bs=4096 count=64 conv=fsync 2>/dev/null &&
	dd if=/dev/urandom of=/mnt/standin/android-file bs=4096 count=16 oflag=append conv=notrunc,fsync 2>/dev/null && echo fsynced
echo file=$(sha256sum /mnt/standin/android-file | cut -c1-16)
"""


# --------------------------------------------------------------------- fallback
FALLBACK = {
    # variant: (expected reason, may the disk have been unlocked?)
    "disabled": (r"\.disable-debian is present", False),
    "missing": (r"no regular file debian\.img", False),
    "badname": (r"is named 'userdata2', expected 'userdata'", False),
    "nof2fs": (r"no f2fs on mmcblk0p33", False),
    "corrupt": (r"e2fsck -p exit [48]", True),
}

# the mkdisk.sh cards each group of main() boots (test.py cards <group>...)
CARDS = {
    "fallback": tuple(FALLBACK),
    "rescue": ("disabled", "normal"),
    "debian": ("normal",),
    "wifi": ("normal", "wifioff", "wifisrc"),
    "bt": ("normal", "wifisrc"),
    "charger": ("normal",),
    "flash": ("normal",),
    "autoapply": ("direct", "normal"),
    "slow": ("needsfsck", "normal"),
    "failsafe": ("normal",),
    "direct": ("direct", "directoff", "directlabel", "directbig", "directhigh", "directdual", "directnoinit",
               "directtrap", "directcorrupt", "directfix", "directjdev", "directswap", "directswapnomask",
               "gptmissing", "gptoverlap", "gptdup", "gptnoname", "gptmoved", "traploop", "oldsys", "f2fsdevs1",
               "ready", "readybad", "readyref", "normal"),
}


def test_fallback(variant):
    reason, unlocked = FALLBACK[variant]
    print(f"== fallback: {variant}", flush=True)
    img = work_copy(variant, f"fb-{variant}")
    before_out = outside_userdata(img)
    before_ud = sha_region(img, UD_START, UD_SIZE)
    m = Machine(img, f"fallback-{variant}", serial=False)
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 240)
        check(f"{variant}: Debian is not started", got is not None)
        if got:
            check(f"{variant}: for the expected reason", re.search(reason, got.group(1)), got.group(1))
        # the rescue system's rc prints its report before the monitor starts
        rep = m.expect(r"report: mmc: ([^\n]*)\n", 240)
        if check(f"{variant}: rescue report lists the eMMC", rep is not None):
            ro = re.findall(r"(mmcblk\w+)\(ro=(\d)", rep.group(1))
            check(f"{variant}: all {len(ro)} block devices of the card read-only",
                  len(ro) == 35 and all(v == "1" for _, v in ro), str([d for d, v in ro if v != "1"]))
        check(f"{variant}: rescue system comes up and services the watchdog",
              m.expect(r"monitor\[\d+\]: start #1, /dev/watchdog opened", 120) is not None)
        check(f"{variant}: USB services of the rescue system ready",
              m.expect(r"USB services ready", 240) is not None)
        text = m.all
        check(f"{variant}: never handed over to Debian", "handing over" not in text and "systemd[1]" not in text)
        check(f"{variant}: clean-up is not reported incomplete", "CLEAN-UP INCOMPLETE" not in text)
        if unlocked:
            check(f"{variant}: everything detached and locked again after the failed attempt",
                  "debian: eMMC locked:" in text)
            check(f"{variant}: the watchdog was serviced during the attempt and handed on",
                  "servicing the watchdog during the slow steps" in text)
        else:
            check(f"{variant}: the disk was never unlocked",
                  "eMMC unlocked" not in text and "writes confined" not in text)
    finally:
        m.kill()
    check(f"{variant}: nothing outside userdata changed on the card", outside_userdata(img) == before_out)
    if not unlocked:
        check(f"{variant}: userdata itself is bit-for-bit unchanged (no write at all)",
              sha_region(img, UD_START, UD_SIZE) == before_ud)
    else:
        fsck_card(img, f"fb-{variant}")


# ----------------------------------------------------------------------- rescue
def test_rescue():
    print("== rescue: the rescue system's tools on a card that holds a good image", flush=True)
    img = work_copy("disabled", "rescue")
    pristine = outside_userdata(img)
    edge_before = read_sectors(img, UD_END - 8, 16)
    pat1 = None
    m = Machine(img, "rescue")
    try:
        check("rescue system starts (the disable flag is set)", m.expect(r"NOT booting Debian: \.disable-debian", 240) is not None)
        check("USB services ready", m.expect(r"USB services ready", 300) is not None)
        if not check("root shell on ttyS0", m.rescue_shell()):
            return
        r = m.rsh
        rc, o = r("solis-debian status")
        check("solis-debian status gives the reason and the lock state",
              "reason: .disable-debian is present" in o and "force_ro=1 write_window=none" in o, o[-300:])

        # --- the USB serial shell says nothing until the host asks
        # "USB services ready" is the gadget side.  The emulated machine's own
        # host controller creates /dev/ttyACM0 about 0.2 s later, so wait for
        # the node (up to 10 s): on an idle build host this step used to start
        # before it existed and then failed with an empty device name.
        rc, o = m.rscript("""
for i in $(seq 50); do A=$(ls /dev/ttyACM* 2>/dev/null | head -n1); [ -n "$A" ] && break; sleep 0.2; done
stty -F $A raw -echo 115200
echo before=$(timeout 5 cat $A | wc -c)
{ sleep 1; printf '\\r'; sleep 8; printf 'echo via-acm-$((6*7))\\r'; sleep 4; } > $A &
out=$(timeout 16 cat $A | tr -d '\\r')
wait
echo result=$(echo "$out" | grep -a -c 'via-acm-42') banner=$(echo "$out" | grep -a -c 'Skyroam Solis Lite')
""")
        check("USB serial shell: silent until the host sends a byte, then banner and shell",
              re.search(r"before=0\b", o) and re.search(r"result=[1-9]", o) and re.search(r"banner=[1-9]", o), o)

        # --- nothing unlocks the eMMC without a write window
        rc, o = r("echo 0 > /sys/block/mmcblk0/force_ro; echo rc=$?; cat /sys/block/mmcblk0/force_ro; dmesg | grep -c 'force_ro stays set'")
        check("force_ro cannot be cleared before a write window exists",
              "rc=1" in o and o.split()[-2:] == ["1", "1"], o)

        # --- strict deb_f2fs_clean() evidence matrix (run while force_ro=1 and write_window=none)
        rc, o = m.rscript("""
. /etc/solis/debian-lib
mount -t f2fs -o ro,norecovery /dev/mmcblk0p33 /mnt/userdata || exit 99
t_case() {
    local name=$1 mode=$2 body=$3
    (
        DEB_F2FS_CLEAN=$mode
        dmesg() { eval "$body"; }
        deb_f2fs_clean "probe-unit-42" >/dev/null 2>&1
    )
    echo "$name=$?"
}
t_case fail_dmesg checkpoint 'return 1'
t_case no_marker checkpoint 'printf "F2FS-fs (mmcblk0p33): drop all fsynced data\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
t_case no_checkonly checkpoint 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
t_case pos_pending checkpoint 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): f2fs_recover_fsync_data: recovery fsync data, check_only: 1\\nF2FS-fs (mmcblk0p33): drop all fsynced data\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
t_case drop_before_check checkpoint 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): drop all fsynced data\\nF2FS-fs (mmcblk0p33): f2fs_recover_fsync_data: recovery fsync data, check_only: 1\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
t_case early_mounted checkpoint 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\nF2FS-fs (mmcblk0p33): f2fs_recover_fsync_data: recovery fsync data, check_only: 1\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
t_case dup_mounted checkpoint 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): f2fs_recover_fsync_data: recovery fsync data, check_only: 1\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 2\\n"'
t_case ok_clean checkpoint 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): f2fs_recover_fsync_data: recovery fsync data, check_only: 1\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
t_case ok_umount umount 'printf "probe-unit-42\\nF2FS-fs (mmcblk0p33): f2fs_recover_fsync_data: recovery fsync data, check_only: 1\\nF2FS-fs (mmcblk0p33): Mounted with checkpoint version = 1\\n"'
echo "force_ro=$(cat /sys/block/mmcblk0/force_ro) ww=$(cat /sys/block/mmcblk0/write_window)"
umount /mnt/userdata
""", 120)
        v2 = dict(re.findall(r"(\w+)=(\S+)", o))
        check("deb_f2fs_clean rejects failed dmesg, missing marker, missing check_only, pending fsync (any order), early/duplicate Mounted; accepts clean sequence under checkpoint and umount (force_ro=1, write_window=none)",
              v2.get("fail_dmesg") == "1" and v2.get("no_marker") == "1" and v2.get("no_checkonly") == "1"
              and v2.get("pos_pending") == "1" and v2.get("drop_before_check") == "1"
              and v2.get("early_mounted") == "1" and v2.get("dup_mounted") == "1"
              and v2.get("ok_clean") == "0" and v2.get("ok_umount") == "0"
              and v2.get("force_ro") == "1" and v2.get("ww") == "none", o)

        # --- attach next to the running monitor
        r("sed -i 's/^DEB_DISABLE_FLAG=.*/DEB_DISABLE_FLAG=.not-used-in-this-test/' /etc/solis-debian.conf")
        rc, o = r("solis-debian attach", 300)
        check("solis-debian attach succeeds", rc == 0 and "Debian root on /mnt/newroot" in o, o[-300:])
        rc, o = r("cat /run/solis-debian.hold; cat /sys/class/block/mmcblk0p33/ro /sys/class/block/mmcblk0p2/ro; [ -e /mnt/newroot/etc/os-release ] && echo image-mounted")
        check("partition held: marker written, p33 writable, others not, image mounted",
              o.split() == ["mmcblk0", "mmcblk0p33", "0", "1", "image-mounted"], o)
        time.sleep(12)          # several monitor loops
        rc, o = r("cat /sys/class/block/mmcblk0p33/ro /sys/block/mmcblk0/ro; dmesg | grep -c 'set /dev/mmcblk0'; "
                  "echo test > /mnt/newroot/root/written-from-rescue && sync && cat /mnt/newroot/root/written-from-rescue")
        check("the monitor leaves the held partition writable (and still guards the rest)",
              o.split() == ["0", "0", "0", "test"], o)

        # --- a detach that cannot finish keeps its state and does not lock
        rc, o = r("cd /mnt/newroot && solis-debian detach; echo rc=$?; cd /", 120)
        check("detach with the image busy: reported as not detached", "rc=1" in o and "NOT fully detached" in o, o[-300:])
        rc, o = r("cat /sys/block/mmcblk0/force_ro; cat /run/solis-debian.hold; grep -c . /run/solis-debian.state; grep -c ' /mnt/userdata ' /proc/mounts")
        check("... the eMMC is not locked over the mounted filesystem, marker and state are kept",
              o.split()[:3] == ["0", "mmcblk0", "mmcblk0p33"] and o.split()[-1] == "1", o)

        # --- fsck only on an unmounted image
        rc, o = r("solis-debian fsck", 600)
        check("solis-debian fsck: unmounts the image first, e2fsck -f -y clean",
              rc == 0 and "e2fsck exit 0" in o and "Pass 5" in o, o[-200:])
        rc, o = r("grep -c ' /mnt/newroot ' /proc/mounts")
        check("... and the image is not mounted afterwards", o == "0", o)

        rc, o = r("solis-debian detach", 120)
        check("solis-debian detach succeeds", rc == 0 and "detached; eMMC read-only again" in o, o[-300:])
        rc, o = r("for b in /sys/class/block/mmcblk0*; do [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | wc -l; "
                  "ls /run/solis-debian.hold /run/solis-debian.state 2>/dev/null | wc -l; grep -c -e ' /mnt/userdata ' -e ' /mnt/newroot ' /proc/mounts; "
                  "ls /sys/fs/f2fs/ 2>/dev/null | grep -c mmcblk0p33")
        check("after detach: everything read-only, marker and state gone, nothing mounted, f2fs gone",
              o.split() == ["0", "0", "0", "0"], o)

        # --- the write window from the rescue side (it stays declared until
        # reboot).  f2fs uses whole 4 KiB blocks and the partition has an odd
        # number of sectors: its last 7 sectors belong to nobody and can be
        # written.  Through the partition node the page cache works in 512-byte
        # blocks, so that write is one request ending exactly at the window's
        # last sector.  The direct writes through the whole-disk node are 4 KiB
        # each (busybox dd aligns only buffers of a page or more).
        rc, o = m.rscript(f"""
E={UD_END}; S={UD_START}; Z={UD_SIZE}
(exec 9>> /run/solis-hold.lock; flock 9 && echo "mmcblk0 mmcblk0p33" > /run/solis-debian.hold)
blockdev --setrw /dev/mmcblk0p33; blockdev --setrw /dev/mmcblk0
echo 0 > /sys/block/mmcblk0/force_ro
head -c 3584 /dev/urandom > /run/pat1; head -c 4096 /dev/urandom > /run/pat2
res() {{ if [ $1 = 0 ]; then echo written; elif grep -q -i 'i/o error' /run/dd.err; then echo denied; else echo "failed:$(tail -n1 /run/dd.err | tr ' ' _)"; fi; }}
d() {{ dd if=/run/pat2 of=/dev/mmcblk0 bs=4096 count=1 oflag=direct,seek_bytes seek=$(($1 * 512)) conv=notrunc 2>/run/dd.err; res $?; }}
dd if=/run/pat1 of=/dev/mmcblk0p33 bs=512 seek=$((Z - 7)) count=7 conv=fsync,notrunc 2>/run/dd.err; echo inside_tail=$(res $?)
echo straddle_end=$(d $((E - 7)))
echo first_after=$(d $E)
echo straddle_start=$(d $((S - 4)))
echo last_before=$(d $((S - 8)))
echo refused=$(dmesg | grep -c 'refused: outside the write window')
# dirtied while unlocked, still in the page cache (the device is held open, so
# closing it does not write it out) when the lock comes back:
exec 3<> /dev/mmcblk0p33
dd if=/run/pat2 of=/dev/mmcblk0p33 bs=512 seek=$((Z - 7)) count=7 conv=notrunc 2>/dev/null
echo 1 > /sys/block/mmcblk0/force_ro
sync
exec 3>&-
echo after_relock=$(dmesg | grep -c 'refused: the disk is read-only')
echo force_ro=$(cat /sys/block/mmcblk0/force_ro)
rm -f /run/solis-debian.hold
echo pat1=$(sha256sum /run/pat1 | cut -c1-64)
""", 300)
        v = dict(re.findall(r"(\w+)=(\S+)", o))
        check("write window: a write that ends exactly at its last sector goes through",
              v.get("inside_tail") == "written", o)
        check("write window: 4 KiB across its end, at the first sector after it, across its start, just before it - all refused",
              [v.get(k) for k in ("straddle_end", "first_after", "straddle_start", "last_before")] == ["denied"] * 4
              and int(v.get("refused", 0)) >= 4, o)
        check("data still in the page cache when force_ro is set again is refused at dispatch",
              int(v.get("after_relock", 0)) >= 1 and v.get("force_ro") == "1", o)
        pat1 = v.get("pat1")

        # --- a single 4 KiB hole in a zero-filled region of a valid 3072 MiB image
        # (st_blocks*512 still exceeds st_size due to F2FS indirect nodes, so only FIEMAP catches it)
        rc, o = m.rscript(ANDROID_STANDIN % (
            "truncate -s $((786428 * 4096)) /mnt/standin/debian.img && "
            "dd if=/dev/zero of=/mnt/standin/debian.img bs=4096 seek=786429 count=3 conv=notrunc status=none && "
            "sync && set -- $(stat -c '%s %b %B' /mnt/standin/debian.img) && "
            "echo hole4k_sz=$1 hole4k_alloc=$(($2 * $3))"
        ), 300)
        v3 = dict(re.findall(r"(hole4k_\w+)=(\d+)", o))
        check("(by hand: single 4 KiB hole created inside a zero-filled region of debian.img; st_blocks*512 still >= st_size)",
              "mounted" in o and "unmounted" in o and "force_ro=1" in o
              and v3.get("hole4k_sz") == str(3072 * 1048576)
              and int(v3.get("hole4k_alloc", 0)) >= int(v3.get("hole4k_sz", 1)), o)
        rc, o = r("solis-debian check; echo rc=$?", 120)
        check("a single 4 KiB hole is rejected by the FIEMAP extent check (even though st_blocks*512 >= st_size)",
              "rc=1" in o and "hole at byte 3221209088" in o, o[-400:])

        # --- a sparse image (64 MiB trailing hole) is refused before anything is unlocked
        rc, o = m.rscript(ANDROID_STANDIN % "truncate -s $((3072 * 1048576 + 67108864)) /mnt/standin/debian.img && echo grown", 300)
        check("(by hand: image file extended by a 64 MiB hole)", "mounted" in o and "grown" in o and "unmounted" in o and "force_ro=1" in o, o)
        rc, o = r("solis-debian check; echo rc=$?", 120)
        check("a sparse image is rejected by the read-only look", "rc=1" in o and "sparse or incomplete" in o, o[-300:])

        # --- plain "reboot"
        t0 = time.time()
        m.send("reboot\n", m.ser)
        ok = m.wait_exit(60)
        check("plain 'reboot' in the rescue system restarts the machine at once", ok and time.time() - t0 < 30,
              f"{time.time() - t0:.0f}s")
        check("... without going through init's kill-everything shutdown", "Sent SIGTERM" not in m.all and "reboot: Restarting system" in m.all)
    finally:
        m.kill()
    check("rescue session: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    edge = read_sectors(img, UD_END - 8, 16)
    check("on the card: the 7 sectors at the end of the window hold the allowed write, not the one made under the lock; "
          "the sectors on either side are untouched",
          pat1 is not None and hashlib.sha256(edge[512:4096]).hexdigest() == pat1
          and edge[:512] == edge_before[:512] and edge[4096:] == edge_before[4096:])
    fsck_card(img, "rescue")

    # --- automatic boot failure with a busy backing mount: rc must honor /run/solis-debian.hold
    # so rescue can finish detaching and write a clean F2FS unmount checkpoint before relocking
    print("== rescue: automatic boot failure with busy backing mount -> rescue -> detach -> relock", flush=True)
    img2 = work_copy("normal", "busyfallback")
    pristine2 = outside_userdata(img2)
    busy_losetup = """#!/bin/sh
if [ ! -e /run/test-busy-fired ]; then
	: > /run/test-busy-fired
	(cd /mnt/userdata && exec /bin/sleep 600) </dev/null >/dev/null 2>&1 &
	p=$!
	echo "$p" > /run/test-busy.pid
	n=20
	while [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" != /mnt/userdata ] && [ "$n" -gt 0 ]; do /bin/sleep 0.1; n=$((n - 1)); done
	echo "solis-init: debian: TEST: holding /mnt/userdata busy (pid $p) and failing losetup" > /dev/kmsg
	exit 1
fi
exec /sbin/losetup "$@"
"""
    rd2 = initrd_with("busyfallback", {"usr/local/bin/losetup": busy_losetup})
    m2 = Machine(img2, "busyfallback", serial=True, initrd=rd2)
    try:
        check("busy fallback: automatic deb_boot hits CLEAN-UP INCOMPLETE and enters rescue",
              m2.expect(r"CLEAN-UP INCOMPLETE", 240) is not None
              and m2.expect(r"USB services ready", 240) is not None)
        check("busy fallback: root shell on ttyS0", m2.expect(r"solis:~# ", 60, m2.ser) is not None)
        m2.send("dmesg -n 3; stty -echo\n", m2.ser)
        m2.expect(r"solis:~# ", 30, m2.ser)
        rc, o = m2.rsh(
            "echo hold=$(cat /run/solis-debian.hold 2>/dev/null | tr ' ' _); "
            "echo force_ro=$(cat /sys/block/mmcblk0/force_ro); "
            "echo rw=$(for b in /sys/class/block/mmcblk0*; do [ \"$(cat $b/ro)\" = 0 ] && echo ${b##*/}; done | tr '\\n' ','); "
            "echo mnt=$(grep -c ' /mnt/userdata f2fs rw,' /proc/mounts)"
        )
        check("busy fallback: rc and monitor kept mmcblk0 and mmcblk0p33 writable (and all other 33 partitions ro=1); the hold is stage 3's (pid 1)",
              re.search(r"hold=pid=1:start=\d+_mmcblk0_mmcblk0p33\b", o) and "force_ro=0" in o
              and "rw=mmcblk0,mmcblk0p33," in o and "mnt=1" in o, o)
        rc, o = m2.rsh(
            "p=$(cat /run/test-busy.pid 2>/dev/null); kill \"$p\" 2>/dev/null; "
            "n=20; while kill -0 \"$p\" 2>/dev/null && [ \"$n\" -gt 0 ]; do sleep 0.1; n=$((n - 1)); done; "
            "solis-debian detach; echo detach_rc=$?; "
            "echo force_ro=$(cat /sys/block/mmcblk0/force_ro); "
            "echo any_rw=$(for b in /sys/class/block/mmcblk*; do [ -e $b/ro ] && [ \"$(cat $b/ro)\" = 0 ] && echo ${b##*/}; done | wc -w); "
            "echo hold_exists=$([ -e /run/solis-debian.hold ] && echo yes || echo no)"
        , 120)
        check("busy fallback: after releasing holder, solis-debian detach cleanly unmounts and relocks all 35 mmcblk*",
              "detach_rc=0" in o and "force_ro=1" in o and "any_rw=0" in o and "hold_exists=no" in o, o)
        m2.send("reboot\n", m2.ser)
        m2.wait_exit(60)
    finally:
        m2.kill()
        rd2.unlink(missing_ok=True)
    check("busy fallback: nothing outside userdata changed on the card", outside_userdata(img2) == pristine2)
    fsck_card(img2, "busyfallback")


# ----------------------------------------------------------------------- debian
def boot_debian(img, logname, timeout=600, initrd=None):
    m = Machine(img, logname, initrd=initrd)
    ok = m.expect(r"debian: handing over to", 300) is not None
    ok = check(f"{logname}: initramfs hands over to Debian", ok) and ok
    if ok:
        ok = check(f"{logname}: root shell on the console (autologin)",
                   m.expect(r"root@solis:~# ", timeout) is not None)
    if ok:
        # quiet console, plain prompt
        m.send("dmesg -n 3; bind 'set enable-bracketed-paste off' 2>/dev/null; export TERM=dumb; stty -echo\n")
        m.expect(r"root@solis:~# ", 30)
    return m, ok


def shutdown_checks(m, label):
    check(f"{label}: Debian root unmounted", m.expect(r"solis-shutdown: Debian root unmounted", 300) is not None)
    check(f"{label}: loop device released (backing file gone)", m.expect(r"solis-shutdown: /dev/loop0 released", 60) is not None)
    check(f"{label}: userdata unmounted (synchronously)", m.expect(r"solis-shutdown: mmcblk0p33 unmounted cleanly", 60) is not None)
    check(f"{label}: force_ro back to 1", m.expect(r"solis-shutdown: mmcblk0 force_ro=1", 30) is not None)
    check(f"{label}: machine resets", m.wait_exit(90))
    check(f"{label}: the watchdog was serviced during the take-down", "solis-shutdown: servicing the watchdog" in m.all)
    check(f"{label}: no NOT CLEAN step, the watchdog did not have to step in",
          "NOT CLEAN" not in m.all and "softdog: Initiating" not in m.all)


def test_debian():
    print("== debian: first boot", flush=True)
    img = work_copy("normal", "debian")
    pristine = outside_userdata(img)
    blob = tail_sha = None
    m, ok = boot_debian(img, "debian-1")
    try:
        if not ok:
            return
        sh = m.sh
        rc, o = sh("systemctl is-system-running --wait", 300)
        check("system state is 'running'", o.splitlines()[-1:] == ["running"], o)
        rc, o = sh("systemctl --failed --no-legend --plain | cat")
        check("no failed units", o == "", o)
        rc, o = sh("grep -c -e WARNING -e FAILED /run/solis-debian.log; cat /run/solis-debian.log")
        check("initramfs log: no warning, no failure", o.splitlines()[0] == "0", o)
        check("initramfs log: Android's checkpoint was clean, image fully allocated",
              "clean unmount yes" in o and "fully allocated" in o, o)
        check("initramfs log: the watchdog was serviced during the slow steps", "servicing the watchdog" in o, o)

        # --- the lock-down of the card
        rc, o = sh("cat /sys/block/mmcblk0/force_ro /sys/block/mmcblk0/write_window")
        check("force_ro is 0 and the write window is exactly userdata",
              o.split("\n") == ["0", f"{UD_START} {UD_SIZE}"], o)
        rc, o = sh("for b in /sys/class/block/mmcblk0*; do [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | tr '\\n' ' '")
        check("only mmcblk0 (whole-disk node) and mmcblk0p33 are not read-only", o.split() == ["mmcblk0", "mmcblk0p33"], o)
        rc, o = sh("findmnt -n -o OPTIONS /mnt/userdata; findmnt -n -o TARGET,OPTIONS /run/initramfs/backing | cut -c1-40; stat -c %a /run/initramfs")
        check("/mnt/userdata is a read-only view; the read-write mount is parked below /run/initramfs (mode 700)",
              o.splitlines()[0].startswith("ro,") and "/run/initramfs/backing rw," in o and o.split()[-1] == "700", o)
        rc, o = sh("touch /mnt/userdata/x 2>&1; ls /mnt/userdata | tr '\\n' ' '")
        check("cannot create a file on /mnt/userdata", "Read-only file system" in o and " x " not in f" {o} ", o)
        check("Android's files are visible there", "debian.img" in o and "data" in o, o)
        rc, o = sh("dd if=/dev/zero of=/dev/mmcblk0p2 bs=4096 count=1 conv=fsync 2>&1")
        check("write to another partition is refused (read-only flag)",
              "Operation not permitted" in o and "0 bytes copied" in o, o)
        rc, o = sh("dd if=/dev/zero of=/dev/mmcblk0 bs=512 seek=64 count=8 oflag=direct 2>&1; "
                   "dmesg | grep -c 'refused: outside the write window'")
        check("direct write through the whole-disk node outside userdata is refused by the driver",
              "Input/output error" in o and "0 bytes copied" in o and o.splitlines()[-1] != "0", o)
        rc, o = sh("dd if=/dev/zero of=/dev/mmcblk0 bs=512 seek=64 count=8 conv=fsync 2>&1")
        check("buffered write through the whole-disk node fails at fsync", "fsync failed" in o and "Input/output error" in o, o)
        # (udev first: the writes above made it send change events, and the
        # image's rule answers each of those by setting the flag again)
        rc, o = sh("udevadm settle; blockdev --setrw /dev/mmcblk0p2; echo flag=$(cat /sys/class/block/mmcblk0p2/ro); "
                   "dd if=/dev/zero of=/dev/mmcblk0p2 bs=4096 count=1 oflag=direct 2>&1; "
                   "blockdev --setro /dev/mmcblk0p2; cat /sys/class/block/mmcblk0p2/ro", 120)
        check("even with its read-only flag cleared, another partition cannot be written (write window)",
              "flag=0" in o and "Input/output error" in o and "0 bytes copied" in o and o.splitlines()[-1] == "1", o)
        rc, o = sh("blockdev --setrw /dev/mmcblk0p3; echo flag=$(cat /sys/class/block/mmcblk0p3/ro); "
                   "udevadm trigger --action=change /sys/class/block/mmcblk0p3; udevadm settle; cat /sys/class/block/mmcblk0p3/ro", 120)
        check("a read-only flag that was cleared comes back with the next udev change event",
              "flag=0" in o and o.split()[-1:] == ["1"], o)
        # the exact edges, one request each (direct I/O, coreutils dd).  The last
        # 7 sectors of the partition are beyond f2fs's last block; the first
        # sector is rewritten with what it already holds.
        rc, o = m.script(f"""
E={UD_END}; S={UD_START}
head -c 4096 /dev/urandom > /run/pat
res() {{ if [ $1 = 0 ]; then echo written; elif grep -q 'Input/output error' /run/dd.err; then echo denied; else echo "failed:$(tail -n1 /run/dd.err | tr ' ' _)"; fi; }}
d() {{ dd if=$3 of=/dev/mmcblk0 bs=$(($2 * 512)) count=1 oflag=direct,seek_bytes seek=$(($1 * 512)) conv=notrunc 2>/run/dd.err; res $?; }}
n0=$(dmesg | grep -c 'refused: outside the write window')
dd if=/dev/mmcblk0 of=/run/first bs=512 count=1 iflag=direct,skip_bytes skip=$((S * 512)) 2>/dev/null
echo first_inside=$(d $S 1 /run/first)
echo last_before=$(d $((S - 1)) 1 /run/pat)
echo straddle_start=$(d $((S - 1)) 2 /run/pat)
echo tail_inside=$(d $((E - 7)) 7 /run/pat)
echo straddle_end=$(d $((E - 7)) 8 /run/pat)
echo straddle_end1=$(d $((E - 1)) 2 /run/pat)
echo first_after=$(d $E 1 /run/pat)
echo refused=$(($(dmesg | grep -c 'refused: outside the write window') - n0))
echo tail=$(head -c 3584 /run/pat | sha256sum | cut -c1-64)
""", 240)
        v = dict(re.findall(r"(\w+)=(\S+)", o))
        check("window edges: its first sector and the 7 sectors up to its last one can be written",
              v.get("first_inside") == "written" and v.get("tail_inside") == "written", o)
        check("window edges: the sector before it, 2 sectors across its start, 8 and 2 sectors across its end, the sector after it - each refused",
              [v.get(k) for k in ("last_before", "straddle_start", "straddle_end", "straddle_end1", "first_after")] == ["denied"] * 5
              and v.get("refused") == "5", o)
        tail_sha = v.get("tail")
        rc, o = sh("echo '0 16777216' > /sys/block/mmcblk0/write_window 2>&1; cat /sys/block/mmcblk0/write_window")
        check("the write window cannot be widened", o.splitlines()[-1] == f"{UD_START} {UD_SIZE}", o)
        rc, o = sh("blkdiscard -f /dev/mmcblk0p34 2>&1 | tail -n1; blkdiscard -f -o 0 -l 4096 /dev/mmcblk0 2>&1 | tail -n1")
        check("discards outside userdata are refused", len(o.splitlines()) == 2 and all("failed" in l or "not permitted" in l or "rror" in l for l in o.splitlines()), o)

        # --- the root filesystem and the loop device
        rc, o = sh("findmnt -n -o SOURCE,FSTYPE,OPTIONS /; cat /sys/block/loop0/loop/backing_file /sys/block/loop0/loop/dio /sys/block/loop0/queue/discard_max_bytes | tr '\\n' ' '")
        check("/ is ext4 on loop0 = the parked mount's debian.img, direct I/O, discards off",
              "/dev/loop0 ext4 rw,noatime" in o and o.splitlines()[-1].split() == ["/run/initramfs/backing/debian.img", "1", "0"], o)
        rc, o = sh("dd if=/dev/urandom of=/root/blob bs=1M count=24 conv=fsync status=none && sha256sum /root/blob | cut -c1-16; fstrim -v / 2>&1 | tail -n1")
        check("writing to / works", rc == 0 and re.match(r"[0-9a-f]{16}", o), o)
        check("fstrim on / is not possible", "not supported" in o or "discard operation" in o, o)
        blob = o.splitlines()[0]
        rc, o = sh("stat -c '%s %b' /run/initramfs/backing/debian.img")
        check("the image on userdata is still fully allocated after writing to /",
              len(o.split()) == 2 and int(o.split()[1]) * 512 >= int(o.split()[0]), o)
        # What "discard_max_bytes 0" is relied on for, shown on a second loop
        # device over a scratch file.  With it, a zero-out request (BLKZEROOUT)
        # ends up as ordinary writes of zeros - the file keeps its blocks and
        # none of its extents becomes "unwritten", the mark fallocate() leaves
        # on ext4 - and a discard is refused.  Without it the same two requests
        # reach fallocate().
        rc, o = m.script("""
cd /root
blocks() { stat -c %b scratch; }
unwritten() { filefrag -v scratch | grep -c unwritten; }
mk() { dd if=/dev/urandom of=scratch bs=1M count=24 conv=fsync status=none; L=$(losetup --direct-io=on --find --show scratch); }
# Run control BEFORE writing discard_max_bytes=0 (max_user_discard_sectors
# persists across losetup -d on the same loopN minor).
mk
b0=$(blocks); blkdiscard -z -o 0 -l 8388608 $L; z=$?; sync; u=$(unwritten)
blkdiscard -o 8388608 -l 8388608 $L; d=$?; sync; b2=$(blocks)
losetup -d $L; rm -f scratch
echo control: zeroout_rc=$z discard_rc=$d blocks=$b0/$b2 unwritten=$u
mk; echo 0 > /sys/block/${L##*/}/queue/discard_max_bytes
b0=$(blocks); blkdiscard -z -o 0 -l 8388608 $L; z=$?; sync; b1=$(blocks); u=$(unwritten)
blkdiscard -o 8388608 -l 8388608 $L 2>/dev/null; d=$?; sync; b2=$(blocks)
zero=$(head -c 8388608 $L | tr -d '\\0' | wc -c)
losetup -d $L; rm -f scratch
echo guarded: zeroout_rc=$z discard_rc=$d blocks=$b0/$b1/$b2 unwritten=$u nonzero_after_zeroout=$zero
""", 400)
        g = re.search(r"guarded: zeroout_rc=(\d+) discard_rc=(\d+) blocks=(\d+)/(\d+)/(\d+) unwritten=(\d+) nonzero_after_zeroout=(\d+)", o)
        u = re.search(r"control: zeroout_rc=(\d+) discard_rc=(\d+) blocks=(\d+)/(\d+) unwritten=(\d+)", o)
        check("loop with discard_max_bytes 0: zero-out is done by writing zeros (no fallocate), the backing file keeps every block, discard is refused",
              g and g.group(1) == "0" and g.group(2) != "0" and g.group(3) == g.group(4) == g.group(5)
              and g.group(6) == "0" and g.group(7) == "0", o)
        check("(control, without it: zero-out goes through fallocate, discard punches a hole)",
              u and u.group(1) == "0" and u.group(2) == "0" and int(u.group(4)) < int(u.group(3)) and int(u.group(5)) > 0, o)

        # --- watchdog, time, journal, periodic jobs
        rc, o = sh("cat /sys/class/watchdog/watchdog0/state /sys/class/watchdog/watchdog0/timeout; systemctl show -P RuntimeWatchdogUSec -P RebootWatchdogUSec")
        check("systemd holds the watchdog: active, 15 s, reboot watchdog 30 s", o.split() == ["active", "15", "15s", "30s"], o)
        rc, o = sh("ls -d /var/log/journal 2>&1 | tail -n1; journalctl --header | grep -c 'File path: /run/log/journal'; journalctl --header | grep -c 'File path: /var'")
        check("journal is volatile (only in /run)", "No such file" in o and o.splitlines()[1] != "0" and o.splitlines()[2] == "0", o)
        rc, o = sh("for u in fstrim.timer apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer e2scrub_all.timer systemd-pstore.service systemd-networkd-wait-online.service; do systemctl is-enabled $u; done | sort -u | tr '\\n' ' '")
        check("periodic writers and pstore mover are masked", o.split() == ["masked"], o)
        rc, o = sh("systemctl get-default; cat /etc/machine-id | wc -c; ls /etc/ssh/ssh_host_*_key | wc -l; sshd -t && echo sshd-config-ok")
        check("multi-user default, machine-id and SSH host keys generated on first boot, sshd config valid",
              o.split() == ["multi-user.target", "33", "3", "sshd-config-ok"], o)
        rc, o = sh("zcat /proc/config.gz | grep -c '^CONFIG_RTC_SYSTOHC=y'; solis-rtc read; solis-rtc sync; mkdir -p /run/of-leg && printf 'mediatek,mt6357-rtc\\0' > /run/of-leg/compatible && (SOLIS_RTC_OF_NODE=/run/of-leg solis-rtc sync >/dev/null 2>&1 && echo LEG_ALLOW || echo LEG_REFUSED); rm -rf /run/of-leg")
        check("kernel has CONFIG_RTC_SYSTOHC=y, solis-rtc read/sync works on /dev/rtc0, and legacy MT6357 sync is refused",
              o.splitlines()[0] == "1" and "RTC:" in o and "RTC synced to" in o and "LEG_REFUSED" in o, o)

        # --- USB gadget, network, ssh: the emulated machine's own host
        # controller (dummy_hcd) is plugged into its own gadget
        rc, o = sh("cat /sys/class/udc/*/state; ip -4 -o addr show dev usb0 | awk '{print $4}'; ss -ltnH | awk '{print $4}' | grep ':22$'")
        check("gadget configured, usb0 172.16.42.1/24, sshd listening on 172.16.42.1:22 only",
              o.split() == ["configured", "172.16.42.1/24", "172.16.42.1:22"], o)
        rc, o = sh("systemctl is-active serial-getty@ttyGS0 ssh systemd-networkd solis-status solis-grow-root | tr '\\n' ' '")
        check("ttyGS0 getty, sshd, networkd, status and grow-root services active", o.split() == ["active"] * 5, o)
        rc, o = m.script("""
A=$(ls /dev/ttyACM* | head -n1)
stty -F $A raw -echo 115200
echo before=$(timeout 4 cat $A | wc -c)
{ sleep 1; printf '\\r'; sleep 10; printf 'echo via-acm-$((6*7))\\r'; sleep 5; } > $A &
out=$(timeout 20 cat $A | tr -d '\\r')
wait
echo result=$(echo "$out" | grep -a -c 'via-acm-42') prompt=$(echo "$out" | grep -a -c 'root@solis')
""", 120)
        check("USB serial: silent until Enter, then a root shell without a password",
              re.search(r"before=0\b", o) and re.search(r"result=[1-9]", o) and re.search(r"prompt=[1-9]", o), o)
        rc, o = sh("H=$(ls /sys/class/net | grep -v -e '^lo$' -e '^usb0$' | head -n1); echo $H; ip netns add host && ip link set $H netns host && "
                   "ip netns exec host ip link set $H up && sleep 3 && "
                   "ip netns exec host chroot /run/initramfs /bin/busybox udhcpc -i $H -n -q -f -t 8 -s /bin/true 2>&1 | grep -i 'lease of'", 180)
        check("the host side of the link gets 172.16.42.2 from the DHCP server", "lease of 172.16.42.2 obtained" in o, o)
        rc, o = sh("H=$(ip netns exec host ls /sys/class/net | grep -v '^lo$'); ip netns exec host ip addr add 172.16.42.2/24 dev $H; "
                   "ip netns exec host ip link set $H up; sleep 2; ip netns exec host ping -c 3 -W 2 172.16.42.1 | grep -c 'bytes from'; "
                   "ip netns exec host ip route | grep -c default", 120)
        check("from the host side: ping answers; no default route is pushed to the host", o.split() == ["3", "0"], o)

        # Real logins over the USB link:
        #  - unauthorized key and root password are refused
        #  - default 'solis' password login works on 172.16.42.0/24 and sudo reaches root
        #  - non-USB addresses still have PasswordAuthentication disabled
        #  - key-authenticated root login works with a throw-away keypair
        rc, o = m.script("""
S="ip netns exec host ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20"
SP="ip netns exec host ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=no -o ConnectTimeout=20"
rm -f /run/tk /run/tk.pub /run/other /run/other.pub /run/askpass
ssh-keygen -q -t ed25519 -N '' -f /run/tk; ssh-keygen -q -t ed25519 -N '' -f /run/other
printf '#!/bin/sh\\necho solis\\n' > /run/askpass && chmod 700 /run/askpass
echo shipped_certs=$(grep -c -- '-cert-v01@' /root/.ssh/authorized_keys) shipped_keys=$(( $(grep -c . /root/.ssh/authorized_keys || true) + $(grep -c . /home/solis/.ssh/authorized_keys || true) ))
echo unknown_key=$($S -i /run/other root@172.16.42.1 'echo IN' 2>&1 | grep -c -e '^IN$')
echo root_password=$(SSH_ASKPASS=/run/askpass SSH_ASKPASS_REQUIRE=force $SP -o PubkeyAuthentication=no -o PreferredAuthentications=password root@172.16.42.1 'echo IN' 2>&1 | grep -c -e '^IN$')
echo solis_login=$(SSH_ASKPASS=/run/askpass SSH_ASKPASS_REQUIRE=force $SP -o PubkeyAuthentication=no -o PreferredAuthentications=password solis@172.16.42.1 'u=$(id -u); r=$(printf "solis\\n" | sudo -S id -u 2>/dev/null); echo SOLIS-$u-$r' 2>&1 | grep -e '^SOLIS-')
echo nonusb_pw=$(sshd -T -C user=solis,addr=192.168.1.5 | grep -x -c 'passwordauthentication no')
cat /run/tk.pub >> /root/.ssh/authorized_keys
echo login=$($S -i /run/tk root@172.16.42.1 'echo IN-$(id -u)-$(hostname)' 2>&1 | grep -e '^IN-')
echo accepted=$(journalctl -b -o cat -u ssh | grep -c 'Accepted publickey for root from 172.16.42.2')
""", 300)
        v = dict(re.findall(r"(\w+)=(\S*)", o))
        check("SSH: a key that is not authorized and root password logins are refused",
              v.get("unknown_key") == "0" and v.get("root_password") == "0", o)
        check("SSH: default 'solis' password login works over USB (172.16.42.0/24) with sudo, and non-USB password auth is off",
              v.get("solis_login") == "SOLIS-1000-0" and v.get("nonusb_pw") == "1", o)
        check("SSH: key-authenticated root login over the USB network works (throw-away key)",
              v.get("login") == "IN-0-solis" and v.get("accepted", "0") != "0", o)
        check("SSH: no personal keys or certificates embedded by default",
              v.get("shipped_certs") == "0" and v.get("shipped_keys") == "0", o)
        rc, o = sh("su - solis -c 'echo IW=$(command -v iw); echo SOLIS=$(command -v solis); echo BAT=$(command -v solis-battery); echo CHG=$(command -v solis-charge); echo RTC=$(command -v solis-rtc); solis-battery | head -n1; solis-charge status | head -n1; ping -c 1 -W 2 127.0.0.1 >/dev/null 2>&1 && echo PING=ok || echo PING=fail'")
        check("non-root 'solis' login shell has /usr/sbin/iw, solis, solis-battery, solis-charge, solis-rtc in PATH and unprivileged ping works",
              "IW=/usr/sbin/iw" in o and "SOLIS=/usr/bin/solis" in o and "BAT=/usr/bin/solis-battery" in o and "CHG=/usr/sbin/solis-charge" in o and "RTC=/usr/sbin/solis-rtc" in o and "Battery: not present" in o and "Config:    CHARGE=on VREG=4352mV ICHG=480mA IINDPM=500mA" in o and "PING=ok" in o, o)

        # --- retired failsafe/boot-report units must not exist
        rc, o = sh("test ! -e /etc/systemd/system/solis-failsafe.service && test ! -e /etc/systemd/system/solis-boot-report.timer && echo RETIRED_OK")
        check("retired failsafe and boot-report units are absent", "RETIRED_OK" in o, o)

        # --- orderly reboot whose take-down is made to last 45 s: longer than
        # the 30 s the watchdog is set to at that point
        m.send("echo DEB_TEST_DELAY=45 >> /run/initramfs/etc/shutdown.env; dmesg -n 7; systemctl reboot\n")
        check("shutdown: (take-down delayed by 45 s for the test)", m.expect(r"solis-shutdown: test delay 45s", 300) is not None)
        shutdown_checks(m, "slow shutdown")
    finally:
        m.kill()
    check("after the session: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    check("on the card: the window's last 7 sectors hold what was written there",
          tail_sha is not None and hashlib.sha256(read_sectors(img, UD_END - 7, 7)).hexdigest() == tail_sha)
    fsck_card(img, "debian-1")

    print("== debian: second boot, then a crash", flush=True)
    m, ok = boot_debian(img, "debian-2")
    try:
        if ok:
            check("second boot: e2fsck found the image clean", re.search(r"debian: e2fsck -p: ok \(solis-debian: clean", m.all) is not None)
            rc, o = m.sh("sha256sum /root/blob | cut -c1-16; systemctl is-system-running --wait", 300)
            check("second boot: the file written before is intact, system running", o.split() == [blob, "running"], o)
            rc, o = m.sh("ls /etc/ssh/ssh_host_ed25519_key.pub | wc -l")
            check("second boot: host keys were kept, not regenerated", o.split()[0] == "1", o)
            rc, o = m.sh("dd if=/dev/urandom of=/root/blob2 bs=1M count=8 status=none; sync; echo written")
            m.send("dmesg -n 7; echo c > /proc/sysrq-trigger\n")
            check("crash: kernel panics and resets by itself (panic=5)",
                  m.expect(r"Kernel panic", 60) is not None and m.wait_exit(60))
    finally:
        m.kill()
    check("after the crash: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    state, consistent, _ = f2fs_state(img, "debian-2")
    check("after the crash: f2fs is consistent, at a checkpoint without the umount flag", consistent and "unmount" not in state, state)

    print("== debian: third boot - umount policy refusal, pending fsync refusal under default checkpoint, and remount,ro recovery", flush=True)
    # Build a small overlay initrd with DEB_F2FS_CLEAN=umount so we still verify
    # strict umount refusal while default production config uses checkpoint.
    conf_src = (os.path.dirname(os.path.abspath(__file__)) + "/../../initramfs/overlay-debian/etc/solis-debian.conf")
    with open(conf_src) as f:
        umount_conf = re.sub(r"^DEB_F2FS_CLEAN=.*$", "DEB_F2FS_CLEAN=umount", f.read(), flags=re.M)
    umount_rd = initrd_with("umount", {"etc/solis-debian.conf": umount_conf})

    whole = sha_region(img, 0, CARD)
    m = Machine(img, "debian-3", initrd=umount_rd)
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 300)
        check("with DEB_F2FS_CLEAN=umount stage 3 still refuses a userdata without CP_UMOUNT_FLAG",
              got is not None and "was not unmounted cleanly by Android" in got.group(1) and "setprop sys.powerctl reboot,recovery" in got.group(1),
              got.group(1) if got else "")
        check("... and logs the checkpoint flags it saw", re.search(r"f2fs checkpoint flags 0x\w+: clean unmount no", m.all) is not None)
        check("... the disk was never unlocked", "eMMC unlocked" not in m.all and "writes confined" not in m.all)
        if check("rescue system up, shell on ttyS0", m.rescue_shell()):
            rc, o = m.rsh("solis-debian check; echo rc=$?", 120)
            check("solis-debian check refuses under umount policy as well", "rc=1" in o and "not unmounted cleanly" in o, o[-300:])
            # Under the default checkpoint policy the same consistent fastboot
            # checkpoint (zero fsync data to roll forward) is accepted.
            rc, o = m.rsh("sed -i 's/^DEB_F2FS_CLEAN=.*/DEB_F2FS_CLEAN=checkpoint/' /etc/solis-debian.conf; solis-debian check; echo rc=$?", 120)
            check("with DEB_F2FS_CLEAN=checkpoint the same clean checkpoint is accepted (nothing to roll forward)",
                  "rc=0" in o and "fsync data to roll forward: no" in o, o[-300:])
        time.sleep(2)
        m.kill()
        check("the refused boot and both looks wrote nothing to the card at all", sha_region(img, 0, CARD) == whole)

        # An Android that goes down hard: /data mounted the ordinary way, a
        # file written and fsynced, reset without unmounting.
        m = Machine(img, "debian-3b", initrd=umount_rd)
        m.expect(r"NOT booting Debian", 300)
        android = None
        if check("(rescue system again, to stand in for an Android that crashes)", m.rescue_shell()):
            rc, o = m.rscript(ANDROID_CRASH, 300)
            v = dict(re.findall(r"(\w+)=(\S+)", o))
            android = v.get("file")
            check("(stand-in: mounted read-write, a file written and fsynced)", "mounted" in o and "fsynced" in o and android, o)
            m.send("echo b > /proc/sysrq-trigger\n", m.ser)
            check("(reset without unmounting)", m.wait_exit(60))
        m.kill()
        umount_rd.unlink(missing_ok=True)

        # Now run the UNMODIFIED production initramfs (default DEB_F2FS_CLEAN=checkpoint):
        # pending Android fsync data must STILL be strictly refused with 0 bytes written.
        whole = sha_region(img, 0, CARD)
        m = Machine(img, "debian-3c")
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 300)
        check("default DEB_F2FS_CLEAN=checkpoint refuses a userdata with fsync data not yet rolled forward",
              got is not None and "holds fsync data Android has not rolled forward yet" in got.group(1)
              and "setprop sys.powerctl reboot,recovery" in got.group(1), got.group(1) if got else "")
        check("... having seen it in the read-only look without unlocking",
              re.search(r"clean unmount no, .*fsync data to roll forward: yes", m.all) is not None
              and "eMMC unlocked" not in m.all)
        if check("rescue system up, shell on ttyS0 (2)", m.rescue_shell()):
            rc, o = m.rsh("solis-debian check; echo rc=$?", 120)
            check("... and solis-debian check refuses under default checkpoint policy too", "rc=1" in o and "holds fsync data" in o, o[-300:])
        time.sleep(2)
        m.kill()
        check("that refused boot wrote nothing to the card either", sha_region(img, 0, CARD) == whole)

        # What Stock Android 8.1 actually does next on S018L: mount /data
        # (rolling its fsync log forward), then fail umount(/data) with EBUSY
        # and leave a clean CP_SYNC checkpoint on reboot (CP_UMOUNT_FLAG=0,
        # zero orphans/errors/fsck/fsync).
        m = Machine(img, "debian-3d")
        m.expect(r"NOT booting Debian", 300)
        if check("(rescue system again, to stand in for Android replaying fsync and leaving a clean CP_SYNC checkpoint)", m.rescue_shell()):
            rc, o = m.rscript(ANDROID_CP_SYNC % "echo file=$(sha256sum /mnt/standin/android-file | cut -c1-16)", 300)
            v = dict(re.findall(r"(\w+)=(\S+)", o))
            check("(stand-in for Android: mounted rw, rolled fsync forward, clean CP_SYNC)",
                  "mounted" in o and "synced" in o, o)
            check("(its mount rolled the fsynced file forward intact)", android is not None and v.get("file") == android, o)
            m.send("echo b > /proc/sysrq-trigger\n", m.ser)
            check("stand-in Android reboot after clean CP_SYNC", m.wait_exit(60))
    finally:
        m.kill()

    state, consistent, _ = f2fs_state(img, "debian-3d")
    check("after Android CP_SYNC reboot: f2fs is consistent without CP_UMOUNT_FLAG (like S018L cp_status=0x44)",
          consistent and "unmount" not in state, state)

    print("== debian: fourth boot on Android's CP_SYNC checkpoint (default DEB_F2FS_CLEAN=checkpoint), then poweroff", flush=True)
    m, ok = boot_debian(img, "debian-4")
    try:
        if ok:
            check("fourth boot: accepted clean non-umount checkpoint with zero fsync data",
                  re.search(r"f2fs checkpoint flags 0x\w+: clean unmount no, orphans no, error no, fsck wanted no; fsync data to roll forward: no", m.all) is not None)
            check("fourth boot: e2fsck -p passed (journal replayed if needed)",
                  re.search(r"debian: e2fsck -p: ok", m.all) is not None)
            check("fourth boot: f2fs had nothing left to roll forward",
                  "start to recover dnode" not in m.all)
            rc, o = m.sh("sha256sum /root/blob | cut -c1-16; ls -la /root/blob2 | wc -l; systemctl is-system-running --wait", 300)
            check("fourth boot: files intact, system running", o.split() == [blob, "1", "running"], o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            check("exitrd initiates real poweroff", m.expect(r"solis-shutdown: powering off", 300) is not None)
            check("machine powers off", m.wait_exit(90))
            check("kernel reached Power down", "Power down" in m.all)
            check("take-down was clean", "NOT CLEAN" not in m.all and "mmcblk0p33 unmounted cleanly" in m.all and "mmcblk0 force_ro=1" in m.all)
    finally:
        m.kill()
    check("at the end: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    fsck_card(img, "debian-4")


# ------------------------------------------------------------------------- slow
# Slow steps cannot be had by slowing the emulated card down: QEMU's SD card
# model is synchronous, so a throttled card stops the whole machine, the process
# that services the watchdog included (tried; the software watchdog fired).
# Instead the production initramfs gets stand-ins appended that wait and then
# run the real command (qemu.initrd_with).  The scripts under test are unchanged.
def slow_mount(seconds):
    return f"""#!/bin/sh
# test stand-in: the read-write mount of userdata takes {seconds} s
case "$*" in
*norecovery*) ;;
*"-t f2fs"*)
	echo "solis-init: debian: TEST: this mount is delayed by {seconds}s" > /dev/kmsg
	/bin/sleep {seconds}
	;;
esac
exec /bin/mount "$@"
"""


def slow_e2fsck(seconds):
    return f"""#!/bin/sh
# test stand-in: the first e2fsck takes {seconds} s longer
if [ ! -e /run/test-e2fsck-delayed ]; then
	: > /run/test-e2fsck-delayed
	echo "solis-init: debian: TEST: e2fsck delayed by {seconds}s" > /dev/kmsg
	/bin/sleep {seconds}
fi
exec /sbin/e2fsck "$@"
"""


def stamp(m, pattern):
    """Kernel timestamp (whole seconds) of the first console line matching pattern."""
    t = re.search(r"\[\s*(\d+)\.\d+\] [^\n]*" + pattern, m.all)
    return int(t.group(1)) if t else None


def test_slow():
    print("== slow: read-write mount delayed by 20 s, e2fsck (a full check) by 45 s", flush=True)
    img = work_copy("needsfsck", "slow")
    pristine = outside_userdata(img)
    rd = initrd_with("slow", {"usr/local/bin/mount": slow_mount(20), "usr/local/bin/e2fsck": slow_e2fsck(45)})
    m, ok = boot_debian(img, "slow", initrd=rd)
    try:
        t0, t1 = stamp(m, "servicing the watchdog during the slow steps"), stamp(m, "debian: handing over to")
        took = t1 - t0 if t0 is not None and t1 is not None else -1
        print(f"    unlock, mount, e2fsck, mount: {took}s (uptime {t0}s to {t1}s)", flush=True)
        check("the steps between the read-only look and the handover took more than twice the 31 s watchdog period",
              took > 62 and "TEST: this mount is delayed" in m.all and "TEST: e2fsck delayed" in m.all, f"{took}s")
        check("e2fsck -p repaired the image, the second run confirmed it",
              "e2fsck -p corrected errors; checking again" in m.all and re.search(r"debian: e2fsck -p: ok", m.all) is not None)
        check("the watchdog was serviced all the while and did not fire",
              "servicing the watchdog during the slow steps" in m.all and "softdog: Initiating" not in m.all)
        if ok:
            rc, o = m.sh("systemctl is-system-running --wait", 600)
            check("slow: system running; systemd took the watchdog over",
                  o.splitlines()[-1:] == ["running"] and "Using hardware watchdog" in m.all, o)
            print("== slow: a shutdown that never finishes", flush=True)
            m.send("echo DEB_TEST_DELAY=400 >> /run/initramfs/etc/shutdown.env; dmesg -n 7; systemctl reboot\n")
            check("shutdown: (take-down made to hang for the test)", m.expect(r"solis-shutdown: test delay 400s", 600) is not None)
            check("the shutdown helper gives up after its 90 s",
                  m.expect(r"solis-shutdown: still not done after 90s: no longer servicing the watchdog", 200) is not None)
            check("and the watchdog then ends it", m.expect(r"softdog: Initiating system reboot", 120) is not None and m.wait_exit(60))
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("slow run: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    fsck_card(img, "slow", want_clean=False)

    print("== slow: an e2fsck that does not finish within its 100 s", flush=True)
    img = work_copy("normal", "slow2")
    pristine = outside_userdata(img)
    rd = initrd_with("slow2", {"usr/local/bin/e2fsck": slow_e2fsck(300)})
    m = Machine(img, "slow2", serial=False, initrd=rd)
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 400)
        t0, t1 = stamp(m, "TEST: e2fsck delayed"), stamp(m, "debian: FAILED: e2fsck")
        took = t1 - t0 if t0 is not None and t1 is not None else -1
        check("e2fsck is stopped at its 100 s limit and Debian is not started",
              got is not None and re.search(r"e2fsck -p exit (124|143)", got.group(1)) and 98 <= took <= 115,
              f"{took}s: {got.group(1) if got else ''}")
        check("... image detached, userdata unmounted, eMMC locked again, clean-up complete",
              "debian: eMMC locked:" in m.all and "CLEAN-UP INCOMPLETE" not in m.all)
        check("... the watchdog did not fire in those 100 s", "softdog: Initiating" not in m.all)
        check("... and the rescue system takes the watchdog over",
              m.expect(r"monitor\[\d+\]: start #1, /dev/watchdog opened", 120) is not None)
        check("slow2: USB services of the rescue system ready", m.expect(r"USB services ready", 240) is not None)
        rep = re.search(r"report: mmc: ([^\n]*)\n", m.all)
        ro = re.findall(r"(mmcblk\w+)\(ro=(\d)", rep.group(1)) if rep else []
        check("slow2: all 35 block devices of the card read-only again", len(ro) == 35 and all(v == "1" for _, v in ro))
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("slow2: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    fsck_card(img, "slow2")

    print("== slow: a mount that hangs for good", flush=True)
    img = work_copy("normal", "slow3")
    whole = sha_region(img, 0, CARD)
    rd = initrd_with("slow3", {"usr/local/bin/mount": slow_mount(900)})
    m = Machine(img, "slow3", serial=False, initrd=rd)
    try:
        got = m.expect(r"\[\s*(\d+)\.\d+\] solis-init: debian: 150s of uptime and still not handed over: no longer servicing the watchdog", 400)
        check("the helper stops servicing the watchdog at 150 s of uptime", got is not None and 150 <= int(got.group(1)) <= 156,
              got.group(1) if got else "")
        fire = m.expect(r"\[\s*(\d+)\.\d+\] softdog: Initiating system reboot", 90)
        check("one watchdog period later the machine is reset",
              fire is not None and got is not None and 25 <= int(fire.group(1)) - int(got.group(1)) <= 34 and m.wait_exit(60),
              fire.group(1) if fire else "")
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("slow3: the card is bit-for-bit unchanged (unlocked, but nothing had been mounted)", sha_region(img, 0, CARD) == whole)


# --------------------------------------------------------------------- failsafe
def test_failsafe():
    print("== failsafe: nobody logs in", flush=True)
    img = work_copy("normal", "failsafe")
    pristine = outside_userdata(img)
    m = Machine(img, "failsafe")
    try:
        check("Debian comes up", m.expect(r"failsafe: ARMED", 600) is not None)
        t = m.expect(r"\[\s*(\d+)\.\d+\] solis-debian: failsafe: 600s reached without /run/stay-up: rebooting", 900)
        check("failsafe fires at 600 s", t is not None and 600 <= int(t.group(1)) <= 640, t.group(1) if t else "")
        shutdown_checks(m, "failsafe")
    finally:
        m.kill()
    check("failsafe run: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    fsck_card(img, "failsafe")


# ------------------------------------------------------------------------- wifi
def test_wifi():
    import base64 as _b64
    from pathlib import Path as _Path
    from qemu import OUT as _QOUT, fixture_group as _fixture_group

    rel_path = _QOUT.parent.parent / "build-virt" / "include" / "config" / "kernel.release"
    virt_rel = rel_path.read_text().strip()
    ko_rel = f"lib/modules/{virt_rel}/kernel/drivers/misc/mediatek/connectivity/wlan/gen2/wlan_drv_gen2.ko"

    print("== wifi: W1-W8, W13, W14a (packaging, regdb, post-boot service/skip, off switches, pre-seeded stamp)", flush=True)
    img = work_copy("normal", "wifi1")
    pristine = outside_userdata(img)
    m, ok = boot_debian(img, "wifi-1")
    try:
        if not ok:
            return
        sh = m.sh
        # W4: boot reaches 'running' cleanly and solis-wifi.service is a non-blocking post-boot unit
        rc, o = sh("echo STATE=$(systemctl is-system-running --wait); echo UP=$(cut -d. -f1 /proc/uptime); "
                   "echo DEFDEP=$(systemctl show -P DefaultDependencies solis-wifi.service); "
                   "echo AFTER=$(systemctl show -P After solis-wifi.service)", 300)
        kv = dict(line.split("=", 1) for line in o.splitlines() if "=" in line)
        up_s = int(kv["UP"]) if kv.get("UP", "").isdigit() else 999
        check("W4: system reaches running cleanly and solis-wifi.service runs post-boot after multi-user.target",
              kv.get("STATE") == "running" and up_s < 90
              and kv.get("DEFDEP") == "no" and "multi-user.target" in kv.get("AFTER", "").split(), o)

        # W1: packages installed
        rc, o = sh("dpkg-query -W -f '${Package}=${db:Status-Abbrev}\\n' iw wpasupplicant wireless-regdb hostapd rfkill kmod | sort")
        want_pkgs = ["hostapd=ii", "iw=ii", "kmod=ii", "rfkill=ii", "wireless-regdb=ii", "wpasupplicant=ii"]
        check("W1: all 6 Wi-Fi packages installed", rc == 0 and [l.strip() for l in o.splitlines()] == want_pkgs, o)

        # W2: regdb alternative
        rc, o = sh("readlink -f /lib/firmware/regulatory.db /lib/firmware/regulatory.db.p7s")
        rl = o.splitlines()
        check("W2: regulatory.db and .p7s point to upstream-signed copies",
              len(rl) == 2 and rl[0].endswith("/regulatory.db-upstream") and rl[1].endswith("/regulatory.db.p7s-upstream"), o)

        # W3: units enabled/static/masked + systemd-analyze verify
        rc, o = sh("for u in solis-wifi.service hostapd.service solis-wifi-ap.service; do systemctl is-enabled $u 2>/dev/null || true; done; test ! -e /etc/systemd/system/solis-wifi.timer && echo NO_TIMER=1")
        check("W3a: unit enable states (service enabled, no timer, hostapd masked, ap static)",
              o.splitlines() == ["enabled", "masked", "static", "NO_TIMER=1"], o)
        rc, o = sh("systemd-analyze verify --man=no /etc/systemd/system/solis-wifi*.service 2>&1 | grep -v -e 'Failed to connect' -e 'proceeding' -e 'not found' -e '^$' || true")
        check("W3b: systemd-analyze verify clean for solis-wifi units", o == "", o)

        # W13: default image is blob-free
        rc, o = sh("find / -xdev -path '*mediatek/mt6739*'; grep -c '^wifi firmware: none$' /etc/solis/release")
        check("W13: default image has no mediatek/mt6739 files and release says 'wifi firmware: none'",
              o.splitlines() == ["1"], o)

        # W5: post-boot service start -> clean skip under default WIFI_MODE=off
        rc, o = sh("n=0; while [ $n -lt 60 ]; do "
                   "sa=$(systemctl is-active solis-wifi.service 2>/dev/null); "
                   "res=$(systemctl show -P Result solis-wifi.service 2>/dev/null); "
                   "[ \"$sa\" != activating ] && [ \"$res\" = exec-condition ] && break; "
                   "sleep 1; n=$((n + 1)); done; "
                   "systemctl show -P ActiveState -P Result solis-wifi.service; "
                   "echo FAILED=$(systemctl --failed --no-legend --plain | wc -l); "
                   "echo STATE=$(systemctl is-system-running); "
                   "echo MODS=$(wc -l < /proc/modules); "
                   "echo FWPATH=$(cat /sys/module/firmware_class/parameters/path); "
                   "echo STATEDIR=$(ls -A /var/lib/solis/wifi | tr '\\n' ' '); "
                   "dmesg | grep 'wifi: skipped' | tail -n1", 150)
        check("W5: post-boot service skips cleanly (WIFI_MODE=off, 0 failed, 0 mods, empty path, no stamp)",
              "inactive" in o and "exec-condition" in o and "FAILED=0" in o and "STATE=running" in o
              and "MODS=0" in o and "FWPATH=" in o and "STATEDIR=" in o and "skipped: WIFI_MODE=off" in o, o)

        # W6: skip reasons in order (no modules for virt kernel; debugfs fails on non-ext4 vendor)
        rc, o = sh("sed -i 's/^WIFI_MODE=off/WIFI_MODE=sta/; s/^WIFI_COUNTRY=/WIFI_COUNTRY=DE/' /etc/solis/wifi.conf; "
                   "systemctl restart solis-wifi.service; "
                   "echo LOG=$(dmesg | grep 'wifi: skipped' | tail -n1); "
                   "echo FW=$(solis-wifi firmware 2>&1); echo FWRC=$?; "
                   "echo FAILED=$(systemctl --failed --no-legend --plain | wc -l)")
        check("W6: skip reason is missing modules; solis-wifi firmware rejects non-ext4 p30; 0 failed units",
              f"this boot image brought no Wi-Fi modules for {virt_rel}" in o
              and "cannot read /firmware/WMT_SOC.cfg from /dev/mmcblk0p30" in o and "FAILED=0" in o, o)

        # W7a: /etc/solis/wifi-disable off switch
        rc, o = sh("touch /etc/solis/wifi-disable; systemctl start solis-wifi.service; "
                   "systemctl show -P ConditionResult solis-wifi.service; rm -f /etc/solis/wifi-disable")
        check("W7a: /etc/solis/wifi-disable causes ConditionResult=no", o.splitlines() == ["no"], o)

        # W7b: kernel command line condition solis.nowifi
        rc, o = sh("grep -qx 'ConditionKernelCommandLine=!solis.nowifi' /etc/systemd/system/solis-wifi.service && echo HAS_COND; "
                   "SYSTEMD_PROC_CMDLINE=\"$(cat /proc/cmdline) solis.nowifi\" systemd-analyze condition 'ConditionKernelCommandLine=!solis.nowifi' >/dev/null 2>&1; echo WITH=$?; "
                   "systemd-analyze condition 'ConditionKernelCommandLine=!solis.nowifi' >/dev/null 2>&1; echo WITHOUT=$?")
        check("W7b: ConditionKernelCommandLine=!solis.nowifi blocks when present and passes when absent",
              "HAS_COND" in o and "WITH=1" in o and "WITHOUT=0" in o, o)

        # W8: pre-seeded attempt stamp -> sticky disabled, stand-in modprobe never called, enable clears it
        rc, o = m.script("""
cat > /usr/local/sbin/modprobe <<'EOF'
#!/bin/sh
echo "$*" >> /run/standin-modprobe.calls
exit 0
EOF
chmod +x /usr/local/sbin/modprobe
printf 'phase=up boot=0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d uptime=95 kernel=k mode=sta\\n' > /var/lib/solis/wifi/attempt
sync
systemctl start solis-wifi.service || true
echo RES=$(systemctl show -P Result solis-wifi.service)
echo DIS_EXISTS=$([ -f /var/lib/solis/wifi/disabled ] && echo yes || echo no)
echo DIS_TXT=$(cat /var/lib/solis/wifi/disabled 2>/dev/null)
echo ATT_EXISTS=$([ -e /var/lib/solis/wifi/attempt ] && echo yes || echo no)
echo CALLED=$([ -e /run/standin-modprobe.calls ] && echo yes || echo no)
systemctl start solis-wifi.service || true
echo NEXT_COND=$(systemctl show -P ConditionResult solis-wifi.service)
solis-wifi enable >/dev/null
echo AFTER_EN=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no)
rm -f /usr/local/sbin/modprobe
""")
        check("W8: pre-seeded attempt stamp converts to disabled, modprobe not called, enable clears it",
              "RES=exec-condition" in o and "DIS_EXISTS=yes" in o and "the up step of an earlier run never finished" in o
              and "ATT_EXISTS=no" in o and "CALLED=no" in o and "NEXT_COND=no" in o and "AFTER_EN=no" in o, o)

        m.send("dmesg -n 7; systemctl reboot\n")
        shutdown_checks(m, "wifi W14a")
    finally:
        m.kill()
    check("wifi W14a: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    fsck_card(img, "wifi1")

    print("== wifi: W7c (Android-side /mnt/userdata/.disable-debian-wifi)", flush=True)
    img_off = work_copy("wifioff", "wifioff")
    pristine_off = outside_userdata(img_off)
    m, ok = boot_debian(img_off, "wifi-off")
    try:
        if ok:
            rc, o = m.sh("ls -a /mnt/userdata/.disable-debian-wifi && systemctl start solis-wifi.service; "
                         "systemctl show -P ConditionResult solis-wifi.service")
            check("W7c: /mnt/userdata/.disable-debian-wifi causes ConditionResult=no",
                  ".disable-debian-wifi" in o and o.splitlines()[-1] == "no", o)
            m.send("dmesg -n 7; systemctl reboot\n")
            shutdown_checks(m, "wifi W7c")
    finally:
        m.kill()
    check("wifi W7c: nothing outside userdata changed on the card", outside_userdata(img_off) == pristine_off)
    fsck_card(img_off, "wifioff")

    print("== wifi: W9 + W10 (module handover + real crash during bring-up -> auto-disabled)", flush=True)
    img_cr = work_copy("normal", "wificrash")
    pristine_cr = outside_userdata(img_cr)
    rd = initrd_with("wifistamp", {ko_rel: "fake-ko\n"})
    m, ok = boot_debian(img_cr, "wifi-crash1", initrd=rd)
    try:
        if ok:
            # W10: module handover check
            rc, o = m.sh("grep -c -e WARNING -e FAILED /run/solis-debian.log; "
                         "grep 'kernel modules for' /run/solis-debian.log; "
                         "ls /run/solis-modules/lib/modules/")
            check("W10: stage 3 initramfs handed over fake module tree cleanly (0 warnings)",
                  o.splitlines()[0] == "0"
                  and f"kernel modules for {virt_rel} handed over in /run/solis-modules (1 modules)" in o
                  and virt_rel in o.splitlines()[-1:], o)

            # W9: configure embedded dummy firmware + hanging modprobe stand-in, trigger sysrq crash
            with _fixture_group("wifisrc") as fg:
                pins_txt = fg["wifisrc.pins"].read_text()
                def_b64 = _b64.b64encode(fg["wifisrc.default.rec"].read_bytes()).decode()
            # Write exact blobs matching wifisrc.pins via base64 from host so no python3 needed in guest
            blobs_b64 = {
                "WMT_SOC.cfg": _b64.b64encode(b"# synthetic WMT_SOC.cfg for QEMU W11\nco_clock_flag=0\n").decode(),
                "ROMv2_lm_patch_1_0_hdr.bin": _b64.b64encode(b"SOLIS_TEST_PATCH_1_0" + bytes(range(64))).decode(),
                "ROMv2_lm_patch_1_1_hdr.bin": _b64.b64encode(b"SOLIS_TEST_PATCH_1_1" + bytes(range(64, 128))).decode(),
                "WIFI_RAM_CODE_6755": _b64.b64encode(b"SOLIS_TEST_WIFI_RAM_CODE" + bytes(range(128, 256))).decode(),
                "nvram/WIFI": def_b64,
            }
            setup_lines = ["install -d -m 755 /usr/local/lib/firmware/mediatek/mt6739/nvram"]
            for fn, b64s in blobs_b64.items():
                setup_lines.append(f"echo '{b64s}' | base64 -d > '/usr/local/lib/firmware/mediatek/mt6739/{fn}'")
            setup_lines.append(f"echo '{_b64.b64encode(pins_txt.encode()).decode()}' | base64 -d > /etc/solis/wifi-firmware.pins")
            setup_lines.append("""mkdir -p /run/qemu-reg/regulator.1 /run/qemu-reg/regulator.2 /run/qemu-reg/regulator.3 /run/qemu-reg/regulator.4 /run/systemd/system/solis-wifi.service.d
echo vcn18 > /run/qemu-reg/regulator.1/name; echo 0 > /run/qemu-reg/regulator.1/num_users
echo vcn28 > /run/qemu-reg/regulator.2/name; echo 0 > /run/qemu-reg/regulator.2/num_users
echo vcn33_bt > /run/qemu-reg/regulator.3/name; echo 0 > /run/qemu-reg/regulator.3/num_users
echo vcn33_wifi > /run/qemu-reg/regulator.4/name; echo 0 > /run/qemu-reg/regulator.4/num_users
printf 'conn                            off-0                           0\\n' > /run/qemu-genpd
cat > /run/systemd/system/solis-wifi.service.d/qemu-hw.conf <<'EOF'
[Service]
Environment=SOLIS_WIFI_REG_ROOT=/run/qemu-reg
Environment=SOLIS_WIFI_GENPD_SUMMARY=/run/qemu-genpd
EOF
systemctl daemon-reload
systemctl stop solis-wifi.service solis-bt.service 2>/dev/null || true
cat > /etc/solis/wifi.conf <<'EOF'
WIFI_MODE=sta
WIFI_COUNTRY=DE
WIFI_FIRMWARE=embedded
WIFI_NVRAM=default
WIFI_PREFLIGHT=never
WIFI_SETTLE_SECS=1
WIFI_UNLOAD=no
EOF
cat > /usr/local/sbin/depmod <<'EOF'
#!/bin/sh
exit 0
EOF
cat > /usr/local/sbin/modprobe <<'EOF'
#!/bin/sh
echo "<1>TEST: modprobe hangs $*" > /dev/kmsg
echo "$*" >> /var/lib/solis/wifi/modprobe.calls
sync
sleep 3600
EOF
chmod +x /usr/local/sbin/depmod /usr/local/sbin/modprobe
sync
systemctl start --no-block solis-wifi.service
echo STARTED""")
            rc, o = m.script("\n".join(setup_lines))
            check("W9a: hanging modprobe stand-in reached during bring-up",
                  m.expect(r"TEST: modprobe hangs", 120) is not None)
            rc, o = m.sh("sync; cat /var/lib/solis/wifi/attempt")
            check("W9b: persistent attempt stamp on disk with phase=up before crash",
                  "phase=up " in o and f"kernel={virt_rel}" in o, o)
            m.send("echo 1 > /proc/sys/kernel/sysrq; echo c > /proc/sysrq-trigger\n")
            check("W9c: guest crashes via sysrq-c (panic reboot)",
                  m.expect(r"Kernel panic|sysrq: Trigger a crash", 60) is not None and m.wait_exit(90))
    finally:
        m.kill()

    # The sync before sysrq-c wrote a clean CP_SYNC f2fs checkpoint (zero orphans/fsync),
    # so stage 3 accepts it directly and boots Debian, where check() auto-disables Wi-Fi.
    m2, ok2 = boot_debian(img_cr, "wifi-crash2", initrd=rd)
    try:
        if ok2:
            rc, o = m2.sh("systemctl is-system-running --wait", 300)
            check("W9f: next boot after crash reaches running", o.splitlines()[-1:] == ["running"], o)
            rc, o = m2.sh("cat /var/lib/solis/wifi/modprobe.calls 2>/dev/null | wc -l")
            calls_before = o.strip()
            rc, o = m2.sh("n=0; while [ $n -lt 60 ]; do "
                          "sa=$(systemctl is-active solis-wifi.service 2>/dev/null); "
                          "res=$(systemctl show -P Result solis-wifi.service 2>/dev/null); "
                          "[ \"$sa\" != activating ] && [ \"$res\" = exec-condition ] && break; "
                          "sleep 1; n=$((n + 1)); done; "
                          "echo RES=$(systemctl show -P Result solis-wifi.service); "
                          "echo DIS=$(cat /var/lib/solis/wifi/disabled 2>/dev/null); "
                          "echo ATT=$([ -e /var/lib/solis/wifi/attempt ] && echo yes || echo no); "
                          "echo CALLS=$(cat /var/lib/solis/wifi/modprobe.calls 2>/dev/null | wc -l); "
                          "echo STATE=$(systemctl is-system-running); "
                          "echo FAILED=$(systemctl --failed --no-legend --plain | wc -l); "
                          "dmesg | grep 'wifi: DISABLED:' | tail -n1; "
                          "systemctl start solis-wifi.service || true; "
                          "echo NEXT_COND=$(systemctl show -P ConditionResult solis-wifi.service)", 150)
            check("W9g: post-crash boot service auto-disables Wi-Fi, does NOT re-call modprobe, 0 failed units",
                  "RES=exec-condition" in o and "the up step of an earlier run never finished" in o
                  and "ATT=no" in o and f"CALLS={calls_before}" in o and "STATE=running" in o
                  and "FAILED=0" in o and "wifi: DISABLED:" in o and "NEXT_COND=no" in o, o)
            m2.send("dmesg -n 7; systemctl reboot\n")
            shutdown_checks(m2, "wifi W9")
    finally:
        m2.kill()
    check("wifi W9: nothing outside userdata changed on the card", outside_userdata(img_cr) == pristine_cr)
    fsck_card(img_cr, "wificrash")

    print("== wifi: W11 + W12 + W14b (runtime firmware from fake vendor/nvram, MAC privacy, firmware_class.path)", flush=True)
    with _fixture_group("wifisrc") as fg:
        img_src = work_copy(fg["emmc-wifisrc.img"], "wifisrc")
        pins_b64 = _b64.b64encode(fg["wifisrc.pins"].read_bytes()).decode()
        unit_b64 = _b64.b64encode(fg["wifisrc.unit.rec"].read_bytes()).decode()
    pristine_src = outside_userdata(img_src)
    m, ok = boot_debian(img_src, "wifi-src", initrd=rd)
    try:
        if ok:
            rc, o = m.script(f"""
systemctl stop solis-wifi.service solis-bt.service 2>/dev/null || true
echo '{pins_b64}' | base64 -d > /etc/solis/wifi-firmware.pins
echo '{unit_b64}' | base64 -d > /run/expected.unit.rec
cat > /etc/solis/wifi.conf <<'EOF'
WIFI_MODE=sta
WIFI_COUNTRY=DE
WIFI_FIRMWARE=device
WIFI_NVRAM=unit
WIFI_PREFLIGHT=never
WIFI_SETTLE_SECS=1
WIFI_UNLOAD=no
EOF
echo FWOUT=$(solis-wifi firmware 2>&1); echo FWRC=$?
echo MODE=$(stat -c %a /run/solis-wifi/firmware/mediatek/mt6739/nvram/WIFI 2>/dev/null)
cmp -s /run/solis-wifi/firmware/mediatek/mt6739/nvram/WIFI /run/expected.unit.rec && echo CMP=ok || echo CMP=diff
echo MAC_DMESG=$(dmesg | grep -i -c -E '02:53:4f:4c:49:57|02-53-4f-4c-49-57|02534f4c4957|02, *53, *4f, *4c, *49, *57|02 53 4f 4c 49 57' || true)
echo MAC_JRNL=$(journalctl -b | grep -i -c -E '02:53:4f:4c:49:57|02-53-4f-4c-49-57|02534f4c4957|02, *53, *4f, *4c, *49, *57|02 53 4f 4c 49 57' || true)
echo MAC_DISK=$(grep -r -i -E '02:53:4f:4c:49:57|02-53-4f-4c-49-57|02534f4c4957|02, *53, *4f, *4c, *49, *57|02 53 4f 4c 49 57' /etc /var 2>/dev/null | wc -l)
rm -f /run/expected.unit.rec
""")
            check("W11a: runtime firmware extracted from fake vendor+nvram (with nonzero BinRegion tail padding), mode 600, byte-exact unit record, zero MAC leaks",
                  "FWRC=0" in o and "ok: /run/solis-wifi/firmware" in o and "MODE=600" in o and "CMP=ok" in o
                  and "MAC_DMESG=0" in o and "MAC_JRNL=0" in o and "MAC_DISK=0" in o, o)

            # W11b negative test: embedded default differs outside bytes 4..9 -> refused, and staging tree cleaned up (previous firmware untouched)
            rc, o = m.script(f"""
install -d -m 755 /usr/local/lib/firmware/mediatek/mt6739/nvram
cp /run/solis-wifi/firmware/mediatek/mt6739/WMT_SOC.cfg /usr/local/lib/firmware/mediatek/mt6739/
cp /run/solis-wifi/firmware/mediatek/mt6739/ROMv2_lm_patch_1_0_hdr.bin /usr/local/lib/firmware/mediatek/mt6739/
cp /run/solis-wifi/firmware/mediatek/mt6739/ROMv2_lm_patch_1_1_hdr.bin /usr/local/lib/firmware/mediatek/mt6739/
cp /run/solis-wifi/firmware/mediatek/mt6739/WIFI_RAM_CODE_6755 /usr/local/lib/firmware/mediatek/mt6739/
cp /run/solis-wifi/firmware/mediatek/mt6739/nvram/WIFI /usr/local/lib/firmware/mediatek/mt6739/nvram/WIFI
printf '\\377' | dd of=/usr/local/lib/firmware/mediatek/mt6739/nvram/WIFI bs=1 seek=20 count=1 conv=notrunc 2>/dev/null
rm -rf /run/solis-wifi/firmware /run/solis-wifi/firmware.staging.*
sed -i 's/^WIFI_FIRMWARE=device/WIFI_FIRMWARE=embedded/' /etc/solis/wifi.conf
solis-wifi firmware 2>&1; echo NEGRC=$?
echo PUBLISHED=$([ -e /run/solis-wifi/firmware ] && echo yes || echo no)
echo STAGING=$(ls -d /run/solis-wifi/firmware.staging.* 2>/dev/null | wc -l)
sed -i 's/^WIFI_FIRMWARE=embedded/WIFI_FIRMWARE=device/' /etc/solis/wifi.conf
rm -rf /usr/local/lib/firmware
""")
            check("W11b: negative check refuses unit NVRAM differing outside MAC bytes 4..9 and leaves nothing published",
                  "NEGRC=1" in o and "differs from the project default outside the MAC" in o
                  and "PUBLISHED=no" in o and "STAGING=0" in o, o)

            # W12a: conn_rails_off rejects absent/busy rails, accepts 4x num_users=0 + conn off-0; firmware_class.path set cleanly
            rc, o = m.script("""
cat > /usr/local/sbin/depmod <<'EOF'
#!/bin/sh
exit 0
EOF
cat > /usr/local/sbin/modprobe <<'EOF'
#!/bin/sh
exit 1
EOF
chmod +x /usr/local/sbin/depmod /usr/local/sbin/modprobe
# Without rail/genpd hardware evidence, up() must refuse and disable!
systemctl start solis-wifi.service || true
echo NOHW_DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no)
solis-wifi enable >/dev/null

# Provide 4 named rails (num_users=0) + conn off-0 via service env drop-in
mkdir -p /run/qemu-reg/regulator.1 /run/qemu-reg/regulator.2 /run/qemu-reg/regulator.3 /run/qemu-reg/regulator.4 /run/systemd/system/solis-wifi.service.d
echo vcn18 > /run/qemu-reg/regulator.1/name; echo 0 > /run/qemu-reg/regulator.1/num_users
echo vcn28 > /run/qemu-reg/regulator.2/name; echo 0 > /run/qemu-reg/regulator.2/num_users
echo vcn33_bt > /run/qemu-reg/regulator.3/name; echo 0 > /run/qemu-reg/regulator.3/num_users
echo vcn33_wifi > /run/qemu-reg/regulator.4/name; echo 1 > /run/qemu-reg/regulator.4/num_users
printf 'conn                            off-0                           0\\n' > /run/qemu-genpd
cat > /run/systemd/system/solis-wifi.service.d/qemu-hw.conf <<'EOF'
[Service]
Environment=SOLIS_WIFI_REG_ROOT=/run/qemu-reg
Environment=SOLIS_WIFI_GENPD_SUMMARY=/run/qemu-genpd
EOF
systemctl daemon-reload
# Non-zero num_users=1 on vcn33_wifi must also be rejected!
systemctl start solis-wifi.service || true
echo BUSY_DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no)
solis-wifi enable >/dev/null
echo 0 > /run/qemu-reg/regulator.4/num_users

systemctl start solis-wifi.service || true
echo ACTIVE=$(systemctl show -P ActiveState solis-wifi.service)
echo FWPATH_HEX=$(od -An -tx1 /sys/module/firmware_class/parameters/path | tr -d ' \\n')
echo FWPATH_TXT=$(cat /sys/module/firmware_class/parameters/path)
echo ATT=$([ -e /var/lib/solis/wifi/attempt ] && echo yes || echo no)
echo DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no)
echo LAST=$(dmesg | grep 'wifi: FAILED:' | tail -n1)
""")
            check("W12a: conn_rails_off enforces 4x num_users=0 + conn off-; firmware_class.path set cleanly; clean failure removes stamp",
                  "NOHW_DIS=yes" in o and "BUSY_DIS=yes" in o and "ACTIVE=failed" in o
                  and "FWPATH_TXT=/run/solis-wifi/firmware" in o and "0a0a" not in o
                  and "ATT=no" in o and "DIS=no" in o and "FAILED: modprobe wlan_drv_gen2 failed" in o, o)

            # W12b: strict preflight gate (missing preflight_only=Y + validator unit tests on complete vs truncated/error reports,
            # with the EMI MPU section as the kernel prints it with emi_mpu=2 and with emi_mpu=0)
            rc, o = m.script("""
cat > /usr/local/sbin/modprobe <<'EOF'
#!/bin/sh
exit 0
EOF
chmod +x /usr/local/sbin/modprobe
sed -i 's/^WIFI_PREFLIGHT=never/WIFI_PREFLIGHT=always/' /etc/solis/wifi.conf
systemctl start solis-wifi.service || true
echo PFOK=$([ -e /var/lib/solis/wifi/preflight-ok ] && echo yes || echo no)
echo DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no)
echo DISTXT=$(cat /var/lib/solis/wifi/disabled 2>/dev/null)
solis-wifi enable >/dev/null
sed -i 's/^WIFI_PREFLIGHT=always/WIFI_PREFLIGHT=never/' /etc/solis/wifi.conf
# preflight_run validates its whole capture (not only the lines it keeps in preflight.log) with the shared
# consys_report_ok and the emi_mpu it read before the unload
echo PFCALL=$(grep -cF 'pf_raw=$(kmsg_since "$pf_mark")' /usr/lib/solis/wifi),$(grep -cF 'consys_report_ok "$pf_raw" "$pf_emi"' /usr/lib/solis/wifi)
# consys_report_ok inside Debian's ARM sh/grep on a complete silicon report vs bad mutations; pf <report> <emi_mpu>
# gives the kernel's emi_mpu parameter through the SOLIS_CONSYS_EMI_MPU hook ("-": none, a kernel without the EMI MPU code)
sh -c '
  SOLIS_CONSYS_EMI_MPU=/run/pf.emi_mpu
  . /usr/lib/solis/consys
  pf() {
    if [ "$2" = - ]; then rm -f /run/pf.emi_mpu; else echo "$2" > /run/pf.emi_mpu; fi
    consys_report_ok "$(cat "$1")" "$(consys_emi_mode)" && echo pass || echo fail
  }
  cat > /run/pf.good <<PFEOF
[    2.981056] mtk_wmt 18070000.consys: [CONSYS preflight] ---- begin (read only, before the first CONSYS write); pre-flight mode: nothing will be written ----
[    2.981076] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x788 DCXO_CW00 = 0x4e1d: XO_EXTBUF2_MODE as [4:3] = 3, as [5:3] = 3; bit 5 (XO_EXTBUF2_EN_M) = 0
[    2.981094] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x44a = 0x0000: RG_SRCLKEN_IN3_EN (bit 0) = 0
[    2.981107] mtk_wmt 18070000.consys: [CONSYS preflight] SPM 0x000 POWERON_CONFIG_EN = 0x00000001: bit 0 = 1
[    2.981121] mtk_wmt 18070000.consys: [CONSYS preflight] SPM 0x180 = 0x30005f4c, 0x184 = 0x30005f4c: CONN ack bit 1 = 0 / 0
[    2.981137] mtk_wmt 18070000.consys: [CONSYS preflight] SPM 0x32c CONN_PWR_CON = 0x00000032: bits[4:0] = 0x12 (RST_B 0, ISO 1, PWR_ON 0, PWR_ON_2ND 0, CLK_DIS 1), bits[15:8] = 0x00
[    2.981157] mtk_wmt 18070000.consys: [CONSYS preflight] TOPRGU 0x18 SWSYSRST = 0x00008000: bit 12 (CONN MCU reset) = 0
[    2.981171] mtk_wmt 18070000.consys: [CONSYS preflight] INFRACFG_AO 0x380 EMI remap = 0x00000000
[    2.981184] mtk_wmt 18070000.consys: [CONSYS preflight] INFRACFG_AO 0x228 TOPAXI_PROTECTSTA1 = 0xfe1f99b8: CONN bits 13/14 = 0/0
[    2.981225] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x1a58 = 0x0000: LDO_VCN18_CON0.EN (bit 0) = 0
[    2.981266] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x1a5a = 0x0001: LDO_VCN18_OP_EN.SW_OP_EN (bit 0) = 1
[    2.981307] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x1b1e = 0x0001: LDO_VCN33_OP_EN.HW0_OP_EN (bit 1) = 0
[    2.981347] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x1b24 = 0x0000: LDO_VCN33_OP_CFG.HW0_OP_CFG (bit 1) = 0
[    2.981387] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x1b8a = 0x0001: LDO_VCN28_OP_EN.HW0_OP_EN (bit 1) = 0
[    2.981427] mtk_wmt 18070000.consys: [CONSYS preflight] PMIC 0x1b90 = 0x0000: LDO_VCN28_OP_CFG.HW0_OP_CFG (bit 1) = 0
[    2.981471] mtk_wmt 18070000.consys: [CONSYS preflight] regulator vcn18: enabled 0, 1800000 uV
[    2.981512] mtk_wmt 18070000.consys: [CONSYS preflight] regulator vcn28: enabled 0, 2800000 uV
[    2.981575] mtk_wmt 18070000.consys: [CONSYS preflight] regulator vcn33_bt: enabled 0, 3300000 uV
[    2.981636] mtk_wmt 18070000.consys: [CONSYS preflight] regulator vcn33_wifi: enabled 0, 3300000 uV
[    2.981671] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU: emi_mpu=2; ATF SMC enabled; DRAM 0x40000000-0x7fffffff
[    2.981684] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU +0x004: no set yet (read only right before a set)
[    2.983902] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R00 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.983925] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R01 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.983948] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R02 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.983971] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R03 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.983994] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R04 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.984017] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R05 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.984040] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R06 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.984063] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R07 SA 0x00002660 EA 0x00002660 APC 0x0096db64 0x66600000-0x6660ffff D0-7 44555554
[    2.984086] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R08 SA 0x00002200 EA 0x00002325 APC 0x0096db64 0x62000000-0x6325ffff D0-7 44555554
[    2.984109] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R09 SA 0x00002480 EA 0x000025c8 APC 0x0096db44 0x64800000-0x65c8ffff D0-7 40555554
[    2.984132] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R10 SA 0x000023c0 EA 0x00002400 APC 0x0016db64 0x63c00000-0x6400ffff D0-7 44555550
[    2.984155] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R11 SA 0x00002900 EA 0x0000296f APC 0x0096db64 0x69000000-0x696fffff D0-7 44555554
[    2.984178] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R12 SA 0x00002970 EA 0x000029c4 APC 0x0016db44 0x69700000-0x69c4ffff D0-7 40555550
[    2.984201] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R13 SA 0x000025c9 EA 0x00002650 APC 0x0016db44 0x65c90000-0x6650ffff D0-7 40555550
[    2.984224] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R14 SA 0x00002900 EA 0x000029c4 APC 0x0016db44 0x69000000-0x69c4ffff D0-7 40555550
[    2.984247] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R15 SA 0x00002660 EA 0x00002660 APC 0x0016db44 0x66600000-0x6660ffff D0-7 40555550
[    2.984270] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R16 SA 0x00002652 EA 0x00002652 APC 0x0016db44 0x66520000-0x6652ffff D0-7 40555550
[    2.984293] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R17 SA 0x00002654 EA 0x00002656 APC 0x0016db44 0x66540000-0x6656ffff D0-7 40555550
[    2.984316] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R18 SA 0x00002200 EA 0x000031ff APC 0x00ba8b60 0x62000000-0x71ffffff D0-7 04550565
[    2.984339] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R19 SA 0x00003600 EA 0x000036bf APC 0x0016db40 0x76000000-0x76bfffff D0-7 00555550
[    2.984362] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R20 SA 0x00003200 EA 0x0000320f APC 0x0016db40 0x72000000-0x720fffff D0-7 00555550
[    2.984385] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R21 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.984408] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R22 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.984431] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU R23 SA 0x00000000 EA 0x00000000 APC 0x00000000 empty
[    2.984454] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU table plausible; consys 0x000000, foreign 0x000000, D2 open outside the window 0x000000
[    2.984477] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU plan R22 0x77880000-0x779fffff word 0x00b6da28 at the wmt probe: empty, would be programmed and read back (dry run, pre-flight mode writes nothing)
[    2.984500] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU plan R21 0x77800000-0x7787ffff word 0x00b6da2d at the wmt probe after R22: empty, would be programmed and read back (dry run, pre-flight mode writes nothing)
[    2.984523] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU plan R23 0x40000000-0x7fffffff word 0x00000140 at the wmt probe after R22 and R21, and at every CONN power-up: empty, would be programmed and read back (dry run, pre-flight mode writes nothing)
[    2.984546] mtk_wmt 18070000.consys: [CONSYS preflight] CEN_EMI violation status (read, not cleared): MPUS 0x00000000 MPUT 0x00000000 MPUT_2ND 0x00000000: no violation latched
[    2.984569] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU violations 0, spurious 0, not cleared 0; IRQ not requested; last MPUS 0x00000000 MPUT 0x00000000 MPUT_2ND 0x00000000
[    2.984603] mtk_wmt 18070000.consys: [CONSYS preflight] ---- end ----
PFEOF
  echo PF_GOOD=$(pf /run/pf.good 2)
  grep -v "SPM 0x180" /run/pf.good > /run/pf.no180
  echo PF_NO180=$(pf /run/pf.no180 2)
  grep -v "PMIC 0x1a58" /run/pf.good > /run/pf.nopmic
  echo PF_NOPMIC=$(pf /run/pf.nopmic 2)
  sed "s/enabled 0, 1800000 uV/enabled -5, -5 uV/" /run/pf.good > /run/pf.neg
  echo PF_NEG=$(pf /run/pf.neg 2)
  sed "s/EMI MPU table plausible; .*/EMI MPU table not read (-19)/" /run/pf.good > /run/pf.eminotread
  echo PF_EMINOTREAD=$(pf /run/pf.eminotread 2)
  sed -e "s/CEN_EMI violation status (read, not cleared): .*/CEN_EMI: not mapped, violation status not read/" -e "/EMI MPU violations 0, /d" /run/pf.good > /run/pf.cenemi
  echo PF_CENEMI=$(pf /run/pf.cenemi 2)
  { cat /run/pf.good; echo "[    2.984650] mtk_wmt 18070000.consys: [CONSYS preflight] MISMATCH: EMI MPU regions 0x000008 expected outside the CONSYS window, or equal to the CONSYS words: nothing can be programmed"; } > /run/pf.emimis
  echo PF_EMIMIS=$(pf /run/pf.emimis 2)
  sed -e "s/EMI MPU: emi_mpu=2; /EMI MPU: emi_mpu=0; /" -e "/EMI MPU R[0-9][0-9] SA /d" -e "/EMI MPU plan R/d" -e "s/EMI MPU table plausible; .*/EMI MPU table skipped: emi_mpu=0 issues no SMC on its own (emi_mpu_state reads it on request)/" /run/pf.good > /run/pf.mode0
  echo PF_MODE0=$(pf /run/pf.mode0 0)
  sed -e "s/EMI MPU: emi_mpu=2; /EMI MPU: emi_mpu=1; /" -e "/EMI MPU plan R23 /s/: empty, would be programmed and read back/: not programmed with this emi_mpu/" /run/pf.good > /run/pf.mode1
  echo PF_MODE1=$(pf /run/pf.mode1 1) PF_MODEMIS=$(pf /run/pf.good 1)
  Q=$(printf "\\047")
  sed -e "s/EMI MPU R21 SA .*/EMI MPU R21 SA 0x00003780 EA 0x00000000 APC 0x00000000 0x77800000-0x4000ffff D0-7 00000000 consys interrupted/" -e "s/EMI MPU R22 SA .*/EMI MPU R22 SA 0x00003788 EA 0x0000379f APC 0x00b6da28 0x77880000-0x779fffff D0-7 05055555 consys/" -e "s/; consys 0x000000,/; consys 0x400000,/" -e "s/D2 open outside the window 0x000000\\$/&, consys interrupted 0x200000/" -e "/EMI MPU plan R22 /s/: empty, would be programmed and read back/: already set, would be set again and read back/" -e "/EMI MPU plan R21 /s/: empty, would be programmed and read back/: half of this driver${Q}s bounds with APC 0, would be re-armed and read back/" /run/pf.good > /run/pf.intr21
  echo PF_INTR21=$(pf /run/pf.intr21 2)
  grep -v -e "EMI MPU" -e "CEN_EMI" /run/pf.good > /run/pf.old
  echo PF_OLD=$(pf /run/pf.old -) PF_NOEMI=$(pf /run/pf.old 2) PF_NOEMI0=$(pf /run/pf.old 0)
  echo PF_EMINOPARAM=$(pf /run/pf.good -) PF_EMIUNK=$(pf /run/pf.good 7)
  grep -v "EMI MPU R06 " /run/pf.good > /run/pf.nor06
  echo PF_NOR06=$(pf /run/pf.nor06 2)
  sed "/EMI MPU: emi_mpu=2; /p" /run/pf.good > /run/pf.duphdr
  sed "/EMI MPU: emi_mpu=2; /{p;s/emi_mpu=2;/emi_mpu=0;/;}" /run/pf.good > /run/pf.twohdr
  echo PF_DUPHDR=$(pf /run/pf.duphdr 2) PF_TWOHDR=$(pf /run/pf.twohdr 2)
  sed "/EMI MPU plan R23 /s/: empty, would be programmed and read back/: REFUSED, D2 open outside the CONSYS window/" /run/pf.good > /run/pf.refused
  echo PF_REFUSED=$(pf /run/pf.refused 2) REFUSED_MISMATCH=$(grep -c REFUSED /run/pf.refused),$(grep -c MISMATCH /run/pf.refused)
  grep -vF "[CONSYS preflight] ---- begin" /run/pf.refused > /run/pf.nobeginrefused
  grep -vF "[CONSYS preflight] ---- begin" /run/pf.nor06 > /run/pf.nobeginnor06
  echo PF_NOBEGIN_REFUSED=$(pf /run/pf.nobeginrefused 2) PF_NOBEGIN_NOR06=$(pf /run/pf.nobeginnor06 2)
  grep -vF "[CONSYS preflight] ---- end ----" /run/pf.good > /run/pf.noend
  sed "s/; pre-flight mode: nothing will be written ----/ ----/" /run/pf.good > /run/pf.nlform
  { grep -F "regulator vcn18" /run/pf.good; cat /run/pf.good; } > /run/pf.orphan
  { cat /run/pf.good; grep -F "regulator vcn18" /run/pf.good; } > /run/pf.trailer
  echo PF_NOEND=$(pf /run/pf.noend 2) PF_NLFORM=$(pf /run/pf.nlform 2) PF_ORPHAN=$(pf /run/pf.orphan 2) PF_TRAILER=$(pf /run/pf.trailer 2)
  R=$(grep -F "EMI MPU plan R23 " /run/pf.refused)
  awk -v r="$R" "/---- end ----/ { print r } { print }" /run/pf.old > /run/pf.nonerefused
  awk -v r="$R" "/---- end ----/ { print r } { print }" /run/pf.mode0 > /run/pf.m0refused
  echo PF_NONE_REFUSED=$(pf /run/pf.nonerefused -) PF_M0_REFUSED=$(pf /run/pf.m0refused 0)
  awk -v r="$(grep -F "EMI MPU R06 " /run/pf.good)" "/---- end ----/ { print r } { print }" /run/pf.old > /run/pf.nonerow
  awk -v r="$(grep -F "EMI MPU plan R23 " /run/pf.good)" "/---- end ----/ { print r } { print }" /run/pf.mode0 > /run/pf.m0plan
  sed "s/EMI MPU table plausible; .*/EMI MPU table skipped: emi_mpu=0 issues no SMC on its own (emi_mpu_state reads it on request)/" /run/pf.good > /run/pf.m2skip
  echo PF_NONE_ROW=$(pf /run/pf.nonerow -) PF_M0_PLAN=$(pf /run/pf.m0plan 0) PF_M2_SKIP=$(pf /run/pf.m2skip 2)
  grep -vF "EMI MPU violations " /run/pf.good > /run/pf.noviol2
  grep -vF "EMI MPU violations " /run/pf.mode1 > /run/pf.noviol1
  echo PF_NOVIOL=$(pf /run/pf.noviol2 2),$(pf /run/pf.noviol1 1)
  { cat /run/pf.good; grep -F "EMI MPU plan R23 " /run/pf.refused | sed "s/.CONSYS preflight. //"; } > /run/pf.barerefused
  grep -F "[CONSYS preflight]" /run/pf.barerefused > /run/pf.barefiltered
  echo PF_BARE_REFUSED=$(pf /run/pf.barerefused 2) PF_BARE_FILTERED=$(pf /run/pf.barefiltered 2)
  c=
  for t in "EMI MPU +0x004" "EMI MPU table " "EMI MPU plan R22 " "EMI MPU plan R21 " "EMI MPU plan R23 " "CEN_EMI"; do
    grep -vF "$t" /run/pf.good > /run/pf.cut
    c="$c$(pf /run/pf.cut 2),"
  done
  grep -vF "EMI MPU table skipped" /run/pf.mode0 > /run/pf.cut
  echo PF_CUT=$c$(pf /run/pf.cut 0)
  rm -f /run/pf.emi_mpu /run/pf.no180 /run/pf.nopmic /run/pf.neg /run/pf.eminotread /run/pf.cenemi /run/pf.emimis /run/pf.mode0 /run/pf.mode1 /run/pf.intr21 /run/pf.old /run/pf.nor06 /run/pf.duphdr /run/pf.twohdr /run/pf.refused /run/pf.cut \\
    /run/pf.nobeginrefused /run/pf.nobeginnor06 /run/pf.noend /run/pf.nlform /run/pf.orphan /run/pf.trailer /run/pf.nonerefused \\
    /run/pf.m0refused /run/pf.nonerow /run/pf.m0plan /run/pf.m2skip /run/pf.noviol2 /run/pf.noviol1 \\
    /run/pf.barerefused /run/pf.barefiltered
'
""")
            check("W12b: preflight gate refuses missing preflight_only=Y; preflight_run's validator (consys_report_ok, with emi_mpu through its hook) "
                  "accepts the complete silicon report for emi_mpu=2, 1 and 0, one with an interrupted region 21, and an older kernel's report "
                  "without EMI MPU section and parameter, "
                  "and rejects missing/negative rows, EMI not-read lines, an EMI MISMATCH, a missing R06 row, a missing EMI MPU section with the "
                  "parameter, an EMI MPU section without it, an unknown mode, a duplicated, second or mode-mismatched header, a REFUSED plan "
                  "without MISMATCH, and each missing +0x004, verdict, plan, CEN_EMI or (emi_mpu=0) table-skipped line; rejects a report "
                  "without its begin marker (with a REFUSED plan, with R06 missing), without its end marker or with the normal-load begin, "
                  "a report line before the begin or after the end, a REFUSED plan without the header of modes 1 and 2 (no EMI MPU code, "
                  "emi_mpu=0), a row without EMI MPU code, a plan with emi_mpu=0, the table-skipped line with emi_mpu=2, a missing "
                  "violation counter line with emi_mpu=2 and 1, and a capture with a REFUSED plan line that lost its prefix (which the "
                  "lines kept in preflight.log alone would pass)",
                  "PFOK=no" in o and "DIS=yes" in o and "preflight_only parameter is not Y" in o and "PFCALL=1,1" in o
                  and "PF_BARE_REFUSED=fail" in o and "PF_BARE_FILTERED=pass" in o
                  and "PF_GOOD=pass" in o and "PF_NO180=fail" in o and "PF_NOPMIC=fail" in o and "PF_NEG=fail" in o
                  and "PF_EMINOTREAD=fail" in o and "PF_CENEMI=fail" in o and "PF_EMIMIS=fail" in o and "PF_MODE0=pass" in o
                  and "PF_MODE1=pass" in o and "PF_INTR21=pass" in o and "PF_MODEMIS=fail" in o and "PF_OLD=pass" in o and "PF_NOEMI=fail" in o
                  and "PF_NOEMI0=fail" in o and "PF_EMINOPARAM=fail" in o and "PF_EMIUNK=fail" in o and "PF_NOR06=fail" in o
                  and "PF_DUPHDR=fail" in o and "PF_TWOHDR=fail" in o and "PF_REFUSED=fail" in o and "REFUSED_MISMATCH=1,0" in o
                  and "PF_CUT=fail,fail,fail,fail,fail,fail,fail" in o
                  and "PF_NOBEGIN_REFUSED=fail" in o and "PF_NOBEGIN_NOR06=fail" in o and "PF_NOEND=fail" in o and "PF_NLFORM=fail" in o
                  and "PF_ORPHAN=fail" in o and "PF_TRAILER=fail" in o and "PF_NONE_REFUSED=fail" in o and "PF_M0_REFUSED=fail" in o
                  and "PF_NONE_ROW=fail" in o and "PF_M0_PLAN=fail" in o and "PF_M2_SKIP=fail" in o and "PF_NOVIOL=fail,fail" in o, o)

            # W12c: unconfirmed power-off during down() sets durable disabled and exits non-zero
            rc, o = m.script("""
mknod /dev/wmtWifi c 1 3
SOLIS_WIFI_REG_ROOT=/run/qemu-reg SOLIS_WIFI_GENPD_SUMMARY=/run/qemu-genpd solis-wifi down >/dev/null 2>&1; echo DOWNRC=$?
echo DIS=$([ -e /var/lib/solis/wifi/disabled ] && echo yes || echo no)
echo DISTXT=$(cat /var/lib/solis/wifi/disabled 2>/dev/null)
rm -f /dev/wmtWifi /usr/local/sbin/depmod /usr/local/sbin/modprobe
rm -rf /run/systemd/system/solis-wifi.service.d /run/qemu-reg /run/qemu-genpd
systemctl daemon-reload
solis-wifi enable >/dev/null
""")
            check("W12c: unconfirmed power-off during down() returns non-zero and writes durable disabled marker",
                  "DOWNRC=1" in o and "DIS=yes" in o and "power-off unconfirmed during down" in o, o)

            # W12d: up()'s normal-load rules, taken from the installed scripts (BAD on the kernel log, then the shared
            # report check that solis-wifi up and solis-bt up run after the load), in Debian's sh, on normal-load
            # EMI MPU reports built from W12b's /run/pf.good; nl_verdict <log> <emi_mpu> as pf in W12b
            rc, o = m.script("""
eval "$(grep '^BAD=' /usr/lib/solis/wifi)"
echo RULES_SET=$([ -n "$BAD" ] && echo yes || echo no)
echo NLCALLS=$(grep -cF 'consys_load_report_ok "$kl" "$emi" "$wmt"' /usr/lib/solis/wifi),$(grep -cF 'consys_load_report_ok "$kl" "$emi" "$wmt"' /usr/lib/solis/bt)
# the WMT binding is recorded right before the load that would print the report
echo WMTCALLS=$(grep -A1 -F 'wmt=$(consys_wmt_bound)' /usr/lib/solis/wifi | grep -cF '$M wlan_drv_gen2'),$(grep -A1 -F 'wmt=$(consys_wmt_bound)' /usr/lib/solis/bt | grep -cF 'modprobe -d "$MODROOT" btmtkstp')
# the driver's link to the device is not looked at: neither its path nor its former hook is in the shared file
echo WMTLINK=$(grep -c -e 'drivers/mtk_wmt' -e 'CONSYS_WMT_DEV' /usr/lib/solis/consys)
SOLIS_CONSYS_EMI_MPU=/run/nl.emi_mpu
SOLIS_CONSYS_WMT_DEV=/run/nl.wmt/drv/18070000.consys
SOLIS_CONSYS_WMT_PROBE_MODE=/run/nl.wmt/dev/wmt_probe_mode
. /usr/lib/solis/consys
# nl_verdict <log> <emi_mpu> [<WMT bound before the load>, default no]
nl_verdict() {
	if [ "$2" = - ]; then rm -f /run/nl.emi_mpu; else echo "$2" > /run/nl.emi_mpu; fi
	if grep -E -e "$BAD" "$1" | grep -qv 'solis-debian: wifi:'; then echo bad
	elif consys_load_report_ok "$(cat "$1")" "$(consys_emi_mode)" "${3:-no}"; then echo pass
	else echo reject; fi
}
sed -e 's/; pre-flight mode: nothing will be written ----/ ----/' -e 's/ (dry run, pre-flight mode writes nothing)//' /run/pf.good > /run/nl.rep
{
cat <<'EOF'
[    2.712410] mtk_wcn_mainline: EMI MPU: DRAM 0x40000000-0x7fffffff merged from 1 range(s) of 1 memory node(s); orig_dram_info agrees
[    2.712433] mtk_wcn_mainline: EMI MPU: ATF SMC enabled (MT6739, SMCCC conduit SMC); emi_mpu=2
[    2.712502] mtk_emi_mpu 10219000.memory-controller: EMI MPU violation IRQ 64
[    2.843117] MTK-BTIF: Tx vFIFO: 8192-byte coherent DMA buffer at 0x7e5f0000
[    2.843162] MTK-BTIF: Rx vFIFO: 8192-byte coherent DMA buffer at 0x7e5f2000
EOF
sed 's/; IRQ not requested; /; IRQ 64; /' /run/nl.rep
cat <<'EOF'
[    2.984702] mtk_wcn_mainline: EMI MPU region 22 0x77880000-0x779fffff word 0x00b6da28 programmed and read back (ATF 0)
[    2.984721] mtk_wcn_mainline: EMI MPU region 21 0x77800000-0x7787ffff word 0x00b6da2d programmed and read back (ATF 0)
[    2.984741] mtk_wcn_mainline: EMI MPU region 23 0x40000000-0x7fffffff word 0x00000140 (D2 forbidden) programmed and read back (ATF 0)
EOF
} > /run/nl.m2
sed -e 's/emi_mpu=2/emi_mpu=1/' -e '/plan R23 /s/: empty, would be programmed and read back/: not programmed with this emi_mpu/' -e '/EMI MPU region 23 /d' /run/nl.m2 > /run/nl.m1
{
cat <<'EOF'
[    2.712410] mtk_wcn_mainline: EMI MPU: DRAM 0x40000000-0x7fffffff merged from 1 range(s) of 1 memory node(s); orig_dram_info agrees
[    2.712433] mtk_wcn_mainline: EMI MPU: ATF SMC enabled (MT6739, SMCCC conduit SMC); emi_mpu=0
[    2.843117] MTK-BTIF: Tx vFIFO: 8192-byte coherent DMA buffer at 0x7e5f0000
[    2.843162] MTK-BTIF: Rx vFIFO: 8192-byte coherent DMA buffer at 0x7e5f2000
EOF
sed -e 's/EMI MPU: emi_mpu=2; /EMI MPU: emi_mpu=0; /' -e '/EMI MPU R[0-9][0-9] SA /d' -e '/EMI MPU plan R/d' -e 's/EMI MPU table plausible; .*/EMI MPU table skipped: emi_mpu=0 issues no SMC on its own (emi_mpu_state reads it on request)/' /run/nl.rep
echo '[    2.984702] mtk_wcn_mainline: EMI MPU not programmed (emi_mpu=0): the CONSYS memory is not fenced'
} > /run/nl.m0
sed -e 's/CEN_EMI violation status (read, not cleared): .*/CEN_EMI: not mapped, violation status skipped (emi_mpu=0)/' -e '/EMI MPU violations 0, /d' /run/nl.m0 > /run/nl.m0nocen
sed 's/EMI MPU table plausible; .*/EMI MPU table not read (-19)/' /run/nl.m2 > /run/nl.notread
sed -e 's/CEN_EMI violation status (read, not cleared): .*/CEN_EMI: not mapped, violation status not read/' -e '/EMI MPU violations 0, /d' /run/nl.m2 > /run/nl.cenemi
{ cat /run/nl.m2; echo '[    2.984650] mtk_wmt 18070000.consys: [CONSYS preflight] MISMATCH: EMI MPU regions 0x000008 expected outside the CONSYS window, or equal to the CONSYS words: nothing can be programmed'; } > /run/nl.mis
grep -v -e 'EMI MPU' -e 'CEN_EMI' /run/nl.m2 > /run/nl.old
grep -vF '[CONSYS preflight]' /run/nl.m2 > /run/nl.none
cat /run/pf.good /run/nl.m2 > /run/nl.afterpf
grep -v 'EMI MPU R06 ' /run/nl.m2 > /run/nl.nor06
sed '/EMI MPU: emi_mpu=2; /p' /run/nl.m2 > /run/nl.duphdr
sed '/EMI MPU: emi_mpu=2; /{p;s/emi_mpu=2;/emi_mpu=0;/;}' /run/nl.m2 > /run/nl.twohdr
sed '/EMI MPU plan R23/s/: empty, would be programmed and read back/: REFUSED, D2 open outside the CONSYS window/' /run/nl.m2 > /run/nl.refused
# healthy states other than an empty table: regions 21 to 23 kept from an earlier emi_mpu=2 load or boot (loaded again
# with 2, or with 1, which withdraws region 23), the relaxed state, the stock fence in region 23; a region outside the
# window that leaves D2 open is a note with emi_mpu=1 and a refusal with 2
sed -e 's/EMI MPU R21 SA .*/EMI MPU R21 SA 0x00003780 EA 0x00003787 APC 0x00b6da2d 0x77800000-0x7787ffff D0-7 55055555 consys/' \\
	-e 's/EMI MPU R22 SA .*/EMI MPU R22 SA 0x00003788 EA 0x0000379f APC 0x00b6da28 0x77880000-0x779fffff D0-7 05055555 consys/' \\
	-e 's/EMI MPU R23 SA .*/EMI MPU R23 SA 0x00000000 EA 0x00003fff APC 0x00000140 0x40000000-0x7fffffff D0-7 00500000 consys/' \\
	-e 's/; consys 0x000000,/; consys 0xe00000,/' -e '/plan R2[12] /s/: empty, would be programmed and read back/: already set, would be set again and read back/' \\
	-e '/plan R23 /s/: empty, would be programmed and read back/: already set, would be read back/' -e '/EMI MPU region 23 /d' /run/nl.m2 > /run/nl.kept2
{ sed -e 's/emi_mpu=2/emi_mpu=1/' -e "/plan R23 /s/: already set, would be read back/: this driver's words, would be withdrawn/" /run/nl.kept2
echo '[    2.984790] mtk_wcn_mainline: EMI MPU region 23 withdrawn at the wmt probe (emi_mpu=1)'; } > /run/nl.kept1
sed -e 's/EMI MPU R21 SA .*/EMI MPU R21 SA 0x00003780 EA 0x00003787 APC 0x00000000 0x77800000-0x7787ffff D0-7 00000000 consys relaxed/' \\
	-e 's/EMI MPU R22 SA .*/EMI MPU R22 SA 0x00003788 EA 0x0000379f APC 0x00000000 0x77880000-0x779fffff D0-7 00000000 consys relaxed/' \\
	-e 's/EMI MPU R23 SA .*/EMI MPU R23 SA 0x00000000 EA 0x00003fff APC 0x00000000 0x40000000-0x7fffffff D0-7 00000000 consys relaxed/' \\
	-e 's/D2 open outside the window 0x000000$/&, consys relaxed 0xe00000/' \\
	-e "/plan R2[123] /s/: empty, would be programmed and read back/: this driver's bounds with APC 0, would be re-armed and read back/" /run/nl.m2 > /run/nl.relaxed2
sed -e 's/EMI MPU R23 SA .*/EMI MPU R23 SA 0x00000000 EA 0x00003fff APC 0x00ba8b68 0x40000000-0x7fffffff D0-7 05550565 stock fence/' \\
	-e '/plan R23 /s/: empty, would be programmed and read back/: holds the stock fence, kept/' -e '/EMI MPU region 23 /d' /run/nl.m2 > /run/nl.stock2
D2ROW='s/EMI MPU R05 SA .*/EMI MPU R05 SA 0x00000000 EA 0x000000ff APC 0x00000001 0x40000000-0x40ffffff D0-7 10000000 D2-open/'
D2VERDICT='s/D2 open outside the window 0x000000$/D2 open outside the window 0x000020/'
sed -e "$D2ROW" -e "$D2VERDICT" /run/nl.m1 | awk '{ print } index($0, "---- end ----") {
	print "[    2.984650] mtk_wmt 18070000.consys: [CONSYS preflight] EMI MPU regions 0x000020 outside the CONSYS window do not forbid D2 (CONSYS)" }' > /run/nl.d2note1
{ sed -e "$D2ROW" -e "$D2VERDICT" -e '/plan R23 /s/: empty, would be programmed and read back/: REFUSED, D2 open outside the CONSYS window/' -e '/EMI MPU region 23 /d' /run/nl.m2 |
	awk '{ print } index($0, "---- end ----") { print "[    2.984650] mtk_wmt 18070000.consys: [CONSYS preflight] MISMATCH: EMI MPU regions 0x000020 outside the CONSYS window expected to forbid D2 (CONSYS): they override region 23, the fence and every CONN power-up are refused" }'
echo '[    2.984810] mtk_wcn_mainline: EMI MPU regions 0x000020 leave D2 (CONSYS) open outside the CONSYS window: region 23 cannot fence it'
echo '[    2.984830] mtk_wmt 18070000.consys: EMI MPU region 23 fence not set at probe (-17): CONN power-ups will be refused'; } > /run/nl.d2refused2
sed -e 's/EMI MPU R21 SA .*/EMI MPU R21 SA 0x00000000 EA 0x00003787 APC 0x00000000 0x40000000-0x7787ffff D0-7 00000000 consys interrupted/' \\
	-e 's/EMI MPU R22 SA .*/EMI MPU R22 SA 0x00003788 EA 0x0000379f APC 0x00b6da28 0x77880000-0x779fffff D0-7 05055555 consys/' \\
	-e 's/; consys 0x000000,/; consys 0x400000,/' -e 's/D2 open outside the window 0x000000$/&, consys interrupted 0x200000/' \\
	-e '/plan R22 /s/: empty, would be programmed and read back/: already set, would be set again and read back/' \\
	-e "/plan R21 /s/: empty, would be programmed and read back/: half of this driver's bounds with APC 0, would be re-armed and read back/" /run/nl.m2 > /run/nl.intr21
echo NL_MODE2=$(nl_verdict /run/nl.m2 2) NL_MODE1=$(nl_verdict /run/nl.m1 1) NL_INTR21=$(nl_verdict /run/nl.intr21 2)
echo NL_KEPT2=$(nl_verdict /run/nl.kept2 2) NL_KEPT1=$(nl_verdict /run/nl.kept1 1) NL_RELAXED2=$(nl_verdict /run/nl.relaxed2 2) NL_STOCK2=$(nl_verdict /run/nl.stock2 2)
echo NL_D2NOTE1=$(nl_verdict /run/nl.d2note1 1) NL_D2REFUSED2=$(nl_verdict /run/nl.d2refused2 2)
echo NL_MODE0=$(nl_verdict /run/nl.m0 0)
echo NL_MODE0_NOCEN=$(nl_verdict /run/nl.m0nocen 0)
echo NL_OLD=$(nl_verdict /run/nl.old -) NL_NOEMI=$(nl_verdict /run/nl.old 2)
echo NL_NOREPORT=$(nl_verdict /run/nl.none 2 yes) NL_AFTERPF=$(nl_verdict /run/nl.afterpf 2)
echo NL_NOTREAD=$(nl_verdict /run/nl.notread 2)
echo NL_CENEMI=$(nl_verdict /run/nl.cenemi 2)
echo NL_MISMATCH=$(nl_verdict /run/nl.mis 2)
echo NL_NOR06=$(nl_verdict /run/nl.nor06 2)
echo NL_DUPHDR=$(nl_verdict /run/nl.duphdr 2) NL_TWOHDR=$(nl_verdict /run/nl.twohdr 2) NL_MODEMIS=$(nl_verdict /run/nl.m2 1)
echo NL_REFUSED=$(nl_verdict /run/nl.refused 2)
# no report: only with WMT bound before the load and no report line at all; report lines only within begin-to-end pairs
# (and the MISMATCH lines and the D2 note after an end); no EMI MPU line where the mode has none, no REFUSED plan
echo NL_NOREPORT_UNBOUND=$(nl_verdict /run/nl.none 2 no) NL_NOREPORT_UNKNOWN=$(nl_verdict /run/nl.none 2 unknown)
# WMT counts as bound only after a completed normal probe: the device attribute wmt_probe_mode, which exists only
# once probe() returned 0, reading "normal". The driver's link to the device is there during a pending or deferred
# probe and proves nothing, with the EMI MPU parameter or without it (emi_mpu "-", as before the shim is loaded); a
# pre-flight probe does not count either. wmt_case <emi_mpu>: consys_wmt_bound, and its verdict on a log without report
wmt_case() {
	if [ "$1" = - ]; then rm -f /run/nl.emi_mpu; else echo "$1" > /run/nl.emi_mpu; fi
	wb=$(consys_wmt_bound)
	echo "$wb:$(nl_verdict /run/nl.none "$1" "$wb")"
}
mkdir -p /run/nl.wmt/drv /run/nl.wmt/dev
ln -s ../dev /run/nl.wmt/drv/18070000.consys
WP=$(wmt_case 2),$(wmt_case -)
echo preflight > /run/nl.wmt/dev/wmt_probe_mode
WP=$WP,$(wmt_case 2)
echo normal > /run/nl.wmt/dev/wmt_probe_mode
echo WMT_PROBE=$WP,$(wmt_case 2)
rm -rf /run/nl.wmt
{ cat /run/nl.none; grep -F 'plan R23' /run/nl.refused; } > /run/nl.orphan
{ cat /run/pf.good /run/nl.none; } > /run/nl.pfonly
echo NL_NOREPORT_ORPHAN=$(nl_verdict /run/nl.orphan 2 yes) NL_PFONLY=$(nl_verdict /run/nl.pfonly 2 yes)
grep -vF '[CONSYS preflight] ---- begin' /run/nl.refused > /run/nl.nobeginrefused
grep -vF '[CONSYS preflight] ---- begin' /run/nl.nor06 > /run/nl.nobeginnor06
echo NL_NOBEGIN_REFUSED=$(nl_verdict /run/nl.nobeginrefused 2 no),$(nl_verdict /run/nl.nobeginrefused 2 yes)
echo NL_NOBEGIN_NOR06=$(nl_verdict /run/nl.nobeginnor06 2 no),$(nl_verdict /run/nl.nobeginnor06 2 yes)
awk '!d && index($0, "---- end ----") { d = 1; next } { print }' /run/nl.afterpf > /run/nl.pfnoend
awk '{ print } index($0, "---- end ----") { print }' /run/nl.m2 > /run/nl.endend
{ cat /run/nl.m2; grep -F 'regulator vcn18' /run/nl.m2; } > /run/nl.trailer
{ cat /run/nl.m2; grep -F 'plan R22' /run/nl.m2 | sed 's/.CONSYS preflight. //'; } > /run/nl.bare
echo NL_PFNOEND=$(nl_verdict /run/nl.pfnoend 2) NL_ENDEND=$(nl_verdict /run/nl.endend 2) NL_TRAILER=$(nl_verdict /run/nl.trailer 2) NL_BARE=$(nl_verdict /run/nl.bare 2)
R=$(grep -F 'plan R23' /run/nl.refused)
awk -v r="$R" '/---- end ----/ { print r } { print }' /run/nl.old > /run/nl.nonerefused
awk -v r="$R" '/---- end ----/ { print r } { print }' /run/nl.m0 > /run/nl.m0refused
echo NL_NONE_REFUSED=$(nl_verdict /run/nl.nonerefused -) NL_M0_REFUSED=$(nl_verdict /run/nl.m0refused 0)
grep -vF 'EMI MPU violations ' /run/nl.m2 > /run/nl.noviol2
grep -vF 'EMI MPU violations ' /run/nl.m1 > /run/nl.noviol1
echo NL_NOVIOL=$(nl_verdict /run/nl.noviol2 2),$(nl_verdict /run/nl.noviol1 1)
rm -f /run/pf.good /run/nl.emi_mpu /run/nl.rep /run/nl.m2 /run/nl.m1 /run/nl.m0 /run/nl.m0nocen /run/nl.notread /run/nl.cenemi /run/nl.mis \\
	/run/nl.old /run/nl.none /run/nl.afterpf /run/nl.nor06 /run/nl.duphdr /run/nl.twohdr /run/nl.refused \\
	/run/nl.kept2 /run/nl.kept1 /run/nl.relaxed2 /run/nl.stock2 /run/nl.d2note1 /run/nl.d2refused2 /run/nl.intr21 \\
	/run/nl.orphan /run/nl.pfonly /run/nl.nobeginrefused /run/nl.nobeginnor06 /run/nl.pfnoend /run/nl.endend /run/nl.trailer \\
	/run/nl.bare /run/nl.nonerefused /run/nl.m0refused /run/nl.noviol2 /run/nl.noviol1
""", shell="sh")
            check("W12d: the normal-load report check that solis-wifi up and solis-bt up share passes the emi_mpu=2, 1 and 0 reports, "
                  "regions 21 to 23 kept from an earlier emi_mpu=2 load (loaded with 2 or 1), the relaxed state, an interrupted region 21, a stock region 23, an "
                  "emi_mpu=1 report noting a region that leaves D2 open, an older kernel's report without EMI MPU section and parameter, "
                  "a log without report when WMT was bound before the load, and one after a pre-flight report; rejects the not-read lines, a "
                  "missing EMI MPU section or R06 row, a duplicated, second or mode-mismatched header and a REFUSED plan without "
                  "MISMATCH; BAD rejects an EMI MISMATCH and the emi_mpu=2 refusal of a region that leaves D2 open; rejects a log "
                  "without report when WMT was not (or not positively) bound, or with a report line (an orphan plan, a pre-flight "
                  "report alone), a report without its begin marker (with a REFUSED plan, with R06 missing; WMT bound or not), a "
                  "pre-flight report without its end before the normal one, a second end, a report line after the end, an EMI MPU "
                  "report line without its prefix, a REFUSED plan without the header of modes 1 and 2 (no EMI MPU code, emi_mpu=0), "
                  "and a missing violation counter line with emi_mpu=2 and 1; WMT counts as bound, and a log without report passes, "
                  "only with wmt_probe_mode reading normal: not with the driver link alone (with the emi_mpu parameter or without "
                  "it), not with preflight; the shared file does not look at the driver link",
                  "RULES_SET=yes" in o and "NLCALLS=1,1" in o and "WMTCALLS=1,1" in o and "WMTLINK=0" in o
                  and "WMT_PROBE=no:reject,no:reject,no:reject,yes:pass" in o
                  and "NL_MODE2=pass" in o and "NL_MODE1=pass" in o and "NL_INTR21=pass" in o and "NL_MODE0=pass" in o
                  and "NL_KEPT2=pass" in o and "NL_KEPT1=pass" in o and "NL_RELAXED2=pass" in o and "NL_STOCK2=pass" in o
                  and "NL_D2NOTE1=pass" in o and "NL_D2REFUSED2=bad" in o
                  and "NL_MODE0_NOCEN=pass" in o and "NL_OLD=pass" in o and "NL_NOEMI=reject" in o
                  and "NL_NOREPORT=pass" in o and "NL_AFTERPF=pass" in o and "NL_NOTREAD=reject" in o and "NL_CENEMI=reject" in o
                  and "NL_MISMATCH=bad" in o and "NL_NOR06=reject" in o and "NL_DUPHDR=reject" in o and "NL_TWOHDR=reject" in o and "NL_MODEMIS=reject" in o
                  and "NL_REFUSED=reject" in o and "NL_NOREPORT_UNBOUND=reject" in o and "NL_NOREPORT_UNKNOWN=reject" in o
                  and "NL_NOREPORT_ORPHAN=reject" in o and "NL_PFONLY=reject" in o and "NL_NOBEGIN_REFUSED=reject,reject" in o
                  and "NL_NOBEGIN_NOR06=reject,reject" in o and "NL_PFNOEND=reject" in o and "NL_ENDEND=reject" in o
                  and "NL_TRAILER=reject" in o and "NL_BARE=reject" in o and "NL_NONE_REFUSED=reject" in o and "NL_M0_REFUSED=reject" in o
                  and "NL_NOVIOL=reject,reject" in o, o)

            m.send("dmesg -n 7; systemctl reboot\n")
            shutdown_checks(m, "wifi W14b")
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("wifi W11/W12: nothing outside userdata (including p20/p30!) changed on the card", outside_userdata(img_src) == pristine_src)
    fsck_card(img_src, "wifisrc")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what == "cards":
        groups = sys.argv[2:] or [g for g in CARDS if g != "failsafe"]
        print(" ".join(sorted({c for g in groups for c in CARDS[g]})))
        return
    if what in ("fallback", "all"):
        for v in (sys.argv[2:] or FALLBACK):
            test_fallback(v)
    if what in ("rescue", "all"):
        test_rescue()
    if what in ("debian", "all"):
        test_debian()
    if what in ("wifi", "all"):
        test_wifi()
    if what in ("bt", "all"):
        from test_bt import test_bt
        test_bt(check)
    if what in ("charger", "all"):
        from test_rev21 import test_charger
        test_charger(check)
    if what in ("flash", "all"):
        from test_rev21 import test_flash
        test_flash(check)
    if what in ("autoapply", "all"):
        from test_autoapply import test_autoapply
        test_autoapply(check)
    if what in ("slow", "all"):
        test_slow()
    if what in ("direct", "all"):
        from test_direct import test_direct
        test_direct(check, set(a.upper() for a in sys.argv[2:]) if what == "direct" and sys.argv[2:] else None)
    if what == "failsafe":
        test_failsafe()
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)} of {len(results)} checks passed" + ("" if not bad else ", FAILED: " + "; ".join(r[0] for r in bad)))
    sys.exit(1 if bad or not results else 0)


if __name__ == "__main__":
    main()
