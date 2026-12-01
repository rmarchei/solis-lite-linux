"""
Direct mode under qemu: the Debian root is the ext4 on userdata itself, no
f2fs, no debian.img, no loop device (cards: mkdisk.sh direct*, gpt*,
traploop, oldsys, f2fsdevs1, ready, readybad, readyref).  What the emulated machine is
and is not: see test.py.  Wi-Fi and Bluetooth are exercised up to the module
stage here (the emulator has no radio); their bring-up is covered by test.py
wifi/bt in loop mode and on the device.

  D1  boot, running system, lock-down of the card, no loop device, Wi-Fi,
      Bluetooth (off and configured on) and boot report without
      /mnt/userdata, solis-grow-root on a full-size root, the boot record
      (the unpacked tree stage 3 measured equal to the one computed from the
      initramfs booted, the running kernel's notes), clean reboot
  D2  write, crash: the ext4 is left with a journal to replay; a read-only
      look at it (solis-debian check: ro,noload) writes nothing at all;
      stage 3's layout classifier on crafted superblocks (external journals,
      f2fs naming further devices in either superblock included); the
      watchdog helper refuses to start when it cannot own /dev/watchdog or
      its first write fails
  D3  e2fsck -p replays the journal, files intact; userdata-backed mounts
      whose paths have a space, a tab, a newline, a backslash and a literal
      \011 are unmounted exactly in the take-down; clean poweroff; a take-down
      that cannot take the watchdog over (D3b) takes only the reduced path
      (remount read-only, sync, reboot), after which the root is clean (D3c)
  D4  refusals before anything is unlocked, card bit-for-bit unchanged:
      /.disable-debian, wrong label, block count over the partition or with a
      high word, both signatures, an external journal, an f2fs naming a
      further device (loop: before any mount), no /sbin/init, and partition
      tables that are not the board's (missing, overlapping, duplicate name,
      no name, userdata moved)
  D5  e2fsck -p refuses: relocked, rescue system; solis-debian status, check,
      attach (rolled back when it fails), repair, fsck, detach (busy, and a
      lazily unmounted root that still holds the partition); next boot;
      poweroff
  D6  migration from a loop-mode system installed before solis-system 25:
      solis-cutover-check, a backup of an uncleanly unmounted f2fs refused,
      one without the generator mask refused, dpkg -i of the new
      solis-system, then prepare, flash, read back; the same system boots
      directly (files, configuration, host key, machine-id kept); resize2fs
      refused on the mounted root, solis-grow-root grows it online
  D7  solis-flash next to an ext4 userdata: write-recovery from a fresh
      rescue boot works, and is refused while userdata is attached
  D8  nothing from the root is executed before the handover: a trap in
      /usr/bin/test and /sbin/init never fires (direct and loop), though it
      does when run by hand
  D9  systemd-gpt-auto-generator with swap and /home typed siblings and the
      root on the eMMC: run by hand, and by systemd itself on daemon-reload
      without any mask, it generates units for them (controls); booted, stage
      3's /run mask keeps it from acting even on a root without a mask of its
      own; with the image's mask as well, which systemd honours without /run
      (solis-system's symlink to its empty file, an empty file; a non-empty,
      non-executable file is skipped)
  D10 e2fsck exit 1 then 0 boots; exit 2 is refused and relocked; a second
      pass that ignores TERM is killed within the one budget, relocked
      before the boot deadline
  D11 a userdata-backed mount kept busy into the take-down (direct and loop):
      reported NOT CLEAN, no relock, no clean poweroff; the next boot is fine
  D12 the cutover gate: the published 1.0-solis24 packages, then dpkg -i of
      this build's (an upgrade: the generator mask created in /etc by
      postinst) and of a kernel package of the emulator's kernel, whose hook
      packs the candidate (variant debian_wifi) byte for byte the image the
      boot and recovery slots hold and the emulator boots in normal mode:
      solis-cutover-check says ready; refused for an empty, symlinked or
      corrupt candidate, one with another kernel's notes, another kernel
      declaring this one's notes, a third archive, a bundle with another
      variant, a base split into two gzip members inside its first header
      (D12s: the emulator's kernel stops unpacking that ramdisk there), a
      slot that does not hold it, a stale boot record, a /run or /etc
      generator override, a changed package file, a file whose md5sums
      record is missing (dpkg --verify says nothing then), a dpkg --verify
      that fails; dpkg remove, reinstall and purge keep an administrator's
      file and an administrator's own /dev/null mask; a card with no boot
      mode, another boot slot and a recovery slot that is not Solis; a
      reference image in recovery (ready)
  D13 rescue system: a mount is never made without its record; a detach
      without the record still finds and undoes the mount; a killed solis-debian
      leaves an owned hold the monitor recovers, hold and state, under an
      exclusive claim on the whole disk once its checker is done; a dead
      owner's hold while a lazily unmounted root is still in use: no relock
      until the last user is gone; an unwritable shutdown environment fails;
      attach refused near the rescue reboot deadline, its budget capped to
      what is left; a repair started with /run/stay-up keeps the deadline off
      through its lease after /run/stay-up is removed and itself killed, for
      as long as its e2fsck runs; a relock that stalls runs in a worker of its
      own while the monitor goes on servicing the watchdog; the deadline
      passed under a killed repair's lease: once its e2fsck ends, the reboot
      waits for the dead owner's relock, but only if the start of that wait
      can be recorded (D13b); a changed partition inventory or an aliased
      partition node refused

  test.py direct [D1 D5 ...]   (default: all groups; or SOLIS_DIRECT_ONLY=D1,D5)
"""
import base64
import hashlib
import os
import re
import struct
import subprocess
import tempfile
import time
from pathlib import Path

from qemu import (CARD, HERE, OUT, UD_END, UD_SIZE, UD_START, WORK, Machine, file_id, fixture_copy, fixture_group,
                  fixtures, initrd_with, outside_userdata, patch_para_realistic, read_sectors, sha_region, virt_dtb,
                  work_copy)

K7 = HERE.parent.parent
MIGRATE = HERE.parent / "migrate-to-ext4.sh"
MKBOOT = K7 / "deb-kernel/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis"
UD_BYTES = UD_SIZE * 512
FULL_BLOCKS = UD_BYTES // 4096
CONF = (K7 / "initramfs/overlay-debian/etc/solis-debian.conf").read_text()


def ramdisk_tree_id(path):
    """The canonical digest of what the kernel unpacks from a ramdisk (its own
    built-in dev, dev/console and root, then each archive in order), computed
    here independently of mkbootimg_solis and solis-guard."""
    import zlib
    raw = open(path, "rb").read()
    data = b""
    while raw:
        d = zlib.decompressobj(31)
        data += d.decompress(raw)
        raw = d.unused_data
    tree = {"dev": (0o40755, 0, 0, 0, 0, b""), "dev/console": (0o20600, 0, 0, 5, 1, b""), "root": (0o40700, 0, 0, 0, 0, b"")}
    pos = 0
    while pos < len(data):
        if data[pos] == 0:
            pos += 1
            continue
        f = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        name = data[pos + 110:pos + 109 + f[11]].decode()
        q = pos + 110 + f[11]
        q += -q % 4
        body = data[q:q + f[6]]
        pos = q + f[6]
        pos += -pos % 4
        if name == "TRAILER!!!":
            continue
        mode = f[1]
        if mode & 0o170000 == 0o120000:
            mode, body = 0o120777, body.rstrip(b"\0")
        if mode & 0o170000 in (0o040000, 0o020000, 0o060000):
            body = b""
        dev = mode & 0o170000 in (0o020000, 0o060000)
        tree[name] = (mode, f[2], f[3], f[9] if dev else 0, f[10] if dev else 0, body)
    h = hashlib.sha256()
    for n in sorted(tree, key=lambda x: x.replace("/", "\0")):
        mode, uid, gid, ma, mi, body = tree[n]
        h.update(n.encode() + b"\0" + b"".join(b"%08x" % v for v in (mode, uid, gid, ma, mi, len(body))) + body)
    return h.hexdigest()


def virt_notes_sha():
    """SHA-256 of the emulator kernel's ELF .notes, what /sys/kernel/notes shows."""
    objcopy = subprocess.run(["sh", "-c", '. "$1/env.sh" && command -v "${CROSS_COMPILE}objcopy"', "sh", str(K7)],
                             capture_output=True, text=True, check=True).stdout.strip()
    out = WORK / f"virt-notes-{os.getpid()}.bin"
    subprocess.run([objcopy, "-O", "binary", "-j", ".notes", str(K7 / "out/build-virt/vmlinux"), str(out)], check=True)
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    out.unlink()
    return sha


def conf_with(**kv):
    t = CONF
    for k, v in kv.items():
        t, n = re.subn(rf"^{k}=.*$", f"{k}={v}", t, flags=re.M)
        assert n == 1, k
    return t


def boot(check, img, logname, mode="direct", initrd=None, qemu_args=()):
    m = Machine(img, logname, initrd=initrd, qemu_args=qemu_args)
    ok = m.expect(rf"debian: handing over to \S+ \({mode} mode\)", 300) is not None
    ok = check(f"{logname}: initramfs hands over to Debian ({mode} mode)", ok) and ok
    if ok:
        ok = check(f"{logname}: root shell on the console (autologin)", m.expect(r"root@solis:~# ", 600) is not None)
    if ok:
        m.send("dmesg -n 3; bind 'set enable-bracketed-paste off' 2>/dev/null; export TERM=dumb; stty -echo\n")
        m.expect(r"root@solis:~# ", 30)
    return m, ok


def take_down(check, m, label, action, mode="direct"):
    check(f"{label}: take-down in {mode} mode",
          m.expect(rf"solis-shutdown: leaving Debian \({action}, {mode} mode\)", 300) is not None)
    check(f"{label}: Debian root unmounted", m.expect(r"solis-shutdown: Debian root unmounted", 120) is not None)
    check(f"{label}: userdata mounted nowhere, exclusive claim held while relocking",
          m.expect(r"solis-shutdown: mmcblk0p33 unmounted cleanly \(exclusive claim held while relocking\)", 60) is not None)
    check(f"{label}: force_ro back to 1 (read back)", m.expect(r"solis-shutdown: mmcblk0 force_ro=1", 30) is not None)
    if action == "poweroff":
        check(f"{label}: real poweroff (pwrc path)", m.expect(r"solis-shutdown: powering off", 30) is not None)
    check(f"{label}: machine {'powers off' if action == 'poweroff' else 'resets'}", m.wait_exit(90))
    if action == "poweroff":
        check(f"{label}: kernel reached Power down", "Power down" in m.all)
    t = m.all
    loopline = re.search(r"solis-shutdown: /dev/loop\d+ released", t)
    check(f"{label}: watchdog serviced during the take-down; {'loop device released' if mode == 'loop' else 'no loop device'}, nothing NOT CLEAN, no watchdog reset",
          "solis-shutdown: servicing the watchdog" in t and bool(loopline) == (mode == "loop")
          and "NOT CLEAN" not in t and "softdog: Initiating" not in t)


def get_userdata(card, dst):
    """userdata of the card into dst, as "mtk.py r userdata" would (sparse);
    every byte of it has to be there."""
    zero = bytes(4 << 20)
    with open(card, "rb") as fi, open(dst, "wb") as fo:
        fi.seek(UD_START * 512)
        left = UD_BYTES
        while left:
            b = fi.read(min(left, 4 << 20))
            if not b:
                raise IOError(f"{card} ends {left} bytes before the end of userdata")
            if b == zero[:len(b)]:
                fo.seek(len(b), 1)
            else:
                fo.write(b)
            left -= len(b)
        fo.truncate(UD_BYTES)


def put_userdata(card, src):
    """src onto userdata of the card, from its first sector, as "mtk.py w userdata" would."""
    size = os.path.getsize(src)
    assert size <= UD_BYTES
    done = 0
    with open(src, "rb") as fi, open(card, "r+b") as fo:
        fo.seek(UD_START * 512)
        while True:
            b = fi.read(4 << 20)
            if not b:
                break
            fo.write(b)
            done += len(b)
    assert done == size


def ext4_state(img, label):
    part = WORK / f"work-{label}-p33.img"
    get_userdata(img, part)
    h = subprocess.run(["dumpe2fs", "-h", str(part)], capture_output=True, text=True).stdout
    f = subprocess.run(["e2fsck", "-f", "-n", str(part)], capture_output=True, text=True)
    part.unlink()

    def g(k):
        x = re.search(rf"^{k}:\s*(.*)$", h, re.M)
        return x.group(1).strip() if x else ""
    return {"label": g("Filesystem volume name"), "state": g("Filesystem state"), "features": g("Filesystem features"),
            "blocks": g("Block count"), "fsck": f.returncode, "fsck_tail": (f.stdout + f.stderr)[-200:]}


def ext4_card(check, img, label, blocks=FULL_BLOCKS):
    s = ext4_state(img, label)
    check(f"{label}: on the card, userdata is a clean ext4 'solis-debian' of {blocks} blocks, no journal to replay, e2fsck -f -n passes",
          s["label"] == "solis-debian" and s["state"] == "clean" and "needs_recovery" not in s["features"]
          and s["fsck"] == 0 and s["blocks"] == str(blocks), str(s))


def rescue_report_ro(check, m, label, n=35):
    rep = m.expect(r"report: mmc: ([^\n]*)\n", 240)
    ro = re.findall(r"(mmcblk\w+)\(ro=(\d)", rep.group(1)) if rep else []
    check(f"{label}: rescue report: all {n} block devices of the card read-only", len(ro) == n and all(x == "1" for _, x in ro),
          str(ro))


PROBE = """
echo marker=$(cat /root/marker 2>/dev/null)
echo hostkey=$(ssh-keygen -l -f /etc/ssh/ssh_host_ed25519_key.pub | cut -d' ' -f2)
echo wificonf=$(sha256sum /etc/solis/wifi.conf | cut -c1-16)
echo machineid=$(cat /etc/machine-id)
"""


# ------------------------------------------------------------------ D1 D2 D3
def classifier_files():
    """Crafted first 8 KiB of a userdata partition for deb_classify, from the
    prepared direct root and from the loop-mode card's f2fs (both of its
    superblocks)."""
    with fixtures():
        with open(OUT / "p33-direct.img", "rb") as f:
            base = f.read(8192)
        with open(OUT / "p33-normal.img", "rb") as f:
            f2base = f.read(8192)
    f2 = bytes.fromhex("1020f5f2")

    def var(put=(), cut=None, src=base):
        b = bytearray(src)
        for off, val in put:
            b[off:off + len(val)] = val
        return bytes(b[:cut])

    def bits(off, setm, clr):
        v, = struct.unpack_from("<I", base, off)
        return (off, struct.pack("<I", (v | setm) & ~clr & 0xffffffff))
    files = {
        "ext4": var(),
        "f2fs": var(src=f2base),
        "f2fsdev0": var(put=[(3225, b"/dev/sdz")], src=f2base),
        "f2fsdev1": var(put=[(7321, b"/dev/sdz")], src=f2base),
        "jdev": var(put=[(1252, struct.pack("<I", 0x0801))]),
        "juuid": var(put=[(1232, b"\1")]),
        "jinum": var(put=[(1248, struct.pack("<I", 0))]),
        "jisdev": var(put=[bits(1120, 0x8, 0)]),
        "nojournal": var(put=[bits(1116, 0, 0x4)]),
        "dual": var(put=[(1024, f2)]),
        "high": var(put=[(1360, struct.pack("<I", 1))]),
        "big": var(put=[(1028, struct.pack("<I", 2000000))]),
        "zero": var(put=[(1028, struct.pack("<I", 0))]),
        "logbs": var(put=[(1048, struct.pack("<I", 7))]),
        "label": var(put=[(1144, b"other-label".ljust(16, b"\0"))]),
        "short": var(cut=1050),
        "shortsb": var(cut=1100),
        "none": bytes(8192),
    }
    return {f"t/cls_{k}.bin": ("mode", 0o644, v) for k, v in files.items()}


CLASSIFY = """
. /etc/solis/debian-lib
for f in /t/cls_*.bin; do
	n=${f##*/cls_}; n=${n%.bin}
	DEB_MODE=
	if deb_classify "$f" "$n" 5779734016 > /dev/null 2>&1; then echo "C_$n=$DEB_MODE"; else echo "C_$n=REFUSED:$(echo "$DEB_REASON" | tr ' ' _)"; fi
done
DEB_BOOT_DEADLINE=99999
if deb_wdt_start > /dev/null 2>&1; then echo WDT=started; deb_wdt_stop; else echo "WDT=refused:$(echo "$DEB_REASON" | tr ' ' _)"; fi
DEB_WDT_DEV=/dev/full
if deb_wdt_start > /dev/null 2>&1; then echo WDTFULL=started; deb_wdt_stop; else echo "WDTFULL=refused:$(echo "$DEB_REASON" | tr ' ' _)"; fi
"""


def d123(check):
    print("== direct D1: boot, lock-down, userspace without /mnt/userdata, clean reboot", flush=True)
    img = work_copy("direct", "d1")
    pristine = outside_userdata(img)
    blob = blob2 = tail_sha = None
    m, ok = boot(check, img, "direct-1")
    try:
        if not ok:
            return
        sh = m.sh
        rc, o = sh("systemctl is-system-running --wait", 300)
        check("D1: system state is 'running'", o.splitlines()[-1:] == ["running"], o)
        rc, o = sh("systemctl --failed --no-legend --plain | cat")
        check("D1: no failed units", rc == 0 and o == "", o)
        rc, o = sh("grep -c -e WARNING -e FAILED /run/solis-debian.log; cat /run/solis-debian.log")
        check("D1: initramfs log: no warning, no failure", o.splitlines()[:1] == ["0"], o)
        check("D1: initramfs log: ext4 'solis-debian' on the board's userdata, read-only look by solis-guard, e2fsck -p, mounted directly",
              all(s in o for s in ("ext4 'solis-debian' (direct root, internal journal), 5511 of 5511 MiB, ro=1",
                                   "found a Debian root on mmcblk0p33 and no /.disable-debian: init=/usr/lib/systemd/systemd interp=/usr/lib/arm-linux-gnueabihf/ld-linux-armhf.so.3",
                                   "e2fsck -p: ok (solis-debian: clean", "root filesystem mounted directly from mmcblk0p33",
                                   "servicing the watchdog during the slow steps", "eMMC unlocked: force_ro=0")), o)
        rc, o = sh("findmnt -n -o SOURCE,FSTYPE,OPTIONS /; df -B1 --output=size / | tail -n1; "
                   "cat /sys/block/loop*/loop/backing_file 2>/dev/null | wc -l; "
                   "findmnt -n /mnt/userdata > /dev/null && echo ud-mounted || echo ud-free; ls -A /mnt/userdata | wc -l; "
                   "findmnt -n /run/initramfs/backing > /dev/null && echo backing-mounted || echo backing-free")
        ln = o.splitlines()
        check("D1: / is ext4 on mmcblk0p33 itself (rw,noatime,errors=remount-ro); no loop device; /mnt/userdata and the backing mount unused",
              len(ln) == 6 and ln[0].startswith("/dev/mmcblk0p33 ext4 rw,noatime") and "errors=remount-ro" in ln[0]
              and ln[2:] == ["0", "ud-free", "0", "backing-free"], o)
        check("D1: the root has all of userdata (more than 5 GB)", len(ln) > 1 and ln[1].isdigit() and int(ln[1]) > 5_000_000_000, o)
        rc, o = sh("grep -e '^DEB_MODE=' -e '^DEB_LOOP=' /run/initramfs/etc/shutdown.env | tr '\\n' ' '; ls -l /run/initramfs/bin/solis-guard | cut -c1-10")
        check("D1: shutdown environment: DEB_MODE=direct, no loop device, solis-guard copied",
              o.split() == ["DEB_MODE=direct", "DEB_LOOP=", "-rwxr-xr-x"], o)

        # --- the lock-down of the card: as in loop mode
        rc, o = sh("cat /sys/block/mmcblk0/force_ro /sys/block/mmcblk0/write_window")
        check("D1: force_ro 0, write window exactly userdata", o.split("\n") == ["0", f"{UD_START} {UD_SIZE}"], o)
        rc, o = sh("for b in /sys/class/block/mmcblk0*; do [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | tr '\\n' ' '; echo; "
                   "for b in /sys/class/block/mmcblk0p*; do [ ${b##*/} = mmcblk0p33 ] || cat $b/ro; done | grep -c '^1$'")
        check("D1: only mmcblk0 and mmcblk0p33 writable, the other 33 partitions ro=1",
              o.splitlines()[0].split() == ["mmcblk0", "mmcblk0p33"] and o.splitlines()[-1] == "33", o)
        rc, o = sh("dd if=/dev/zero of=/dev/mmcblk0p2 bs=4096 count=1 conv=fsync 2>&1")
        check("D1: write to another partition refused (read-only flag)", rc != 0 and "Operation not permitted" in o, o)
        rc, o = sh("udevadm settle; blockdev --setrw /dev/mmcblk0p2; echo flag=$(cat /sys/class/block/mmcblk0p2/ro); "
                   "dd if=/dev/zero of=/dev/mmcblk0p2 bs=4096 count=1 oflag=direct 2>&1; "
                   "blockdev --setro /dev/mmcblk0p2; cat /sys/class/block/mmcblk0p2/ro", 120)
        check("D1: even with its read-only flag cleared, another partition cannot be written (write window)",
              "flag=0" in o and "Input/output error" in o and o.splitlines()[-1] == "1", o)
        rc, o = m.script(f"""
E={UD_END}; S={UD_START}
head -c 4096 /dev/urandom > /run/pat
res() {{ if [ $1 = 0 ]; then echo written; elif grep -q 'Input/output error' /run/dd.err; then echo denied; else echo "failed:$(tail -n1 /run/dd.err | tr ' ' _)"; fi; }}
d() {{ dd if=$3 of=/dev/mmcblk0 bs=$(($2 * 512)) count=1 oflag=direct,seek_bytes seek=$(($1 * 512)) conv=notrunc 2>/run/dd.err; res $?; }}
n0=$(dmesg | grep -c 'refused: outside the write window')
echo last_before=$(d $((S - 1)) 1 /run/pat)
echo straddle_start=$(d $((S - 1)) 2 /run/pat)
echo tail_inside=$(d $((E - 7)) 7 /run/pat)
echo straddle_end=$(d $((E - 7)) 8 /run/pat)
echo first_after=$(d $E 1 /run/pat)
echo refused=$(($(dmesg | grep -c 'refused: outside the write window') - n0))
echo tail=$(head -c 3584 /run/pat | sha256sum | cut -c1-64)
""", 240)
        v = dict(re.findall(r"(\w+)=(\S+)", o))
        check("D1: window edges: the 7 sectors after the ext4 can be written; before, across either end and after: refused",
              v.get("tail_inside") == "written"
              and [v.get(k) for k in ("last_before", "straddle_start", "straddle_end", "first_after")] == ["denied"] * 4
              and v.get("refused") == "4", o)
        tail_sha = v.get("tail")
        rc, o = sh("echo '0 16777216' > /sys/block/mmcblk0/write_window 2>&1; cat /sys/block/mmcblk0/write_window")
        check("D1: the write window cannot be widened", o.splitlines()[-1] == f"{UD_START} {UD_SIZE}", o)

        rc, o = sh("dd if=/dev/urandom of=/root/blob bs=1M count=24 conv=fsync status=none && sha256sum /root/blob | cut -c1-16")
        check("D1: writing to / works", rc == 0 and re.fullmatch(r"[0-9a-f]{16}", o), o)
        blob = o
        rc, o = sh("solis-grow-root")
        check("D1: solis-grow-root on the full-size root: nothing to do", rc == 0 and f"already has {FULL_BLOCKS} blocks" in o, o)

        # --- generated units, Wi-Fi, Bluetooth, boot report
        rc, o = sh("readlink /run/systemd/system-generators/systemd-gpt-auto-generator; "
                   "readlink /etc/systemd/system-generators/systemd-gpt-auto-generator; "
                   "stat -c %s /usr/share/solis-system/gpt-auto-generator.mask; "
                   "ls -d /usr/local/lib/systemd/system-generators 2>/dev/null | wc -l; "
                   "systemctl list-units --all --no-legend --plain --type=swap | wc -l")
        check("D1: systemd-gpt-auto-generator masked by stage 3 in /run (/dev/null) and by the image in /etc (solis-system's empty file), nothing below /usr/local, no swap unit",
              o.split() == ["/dev/null", "/usr/share/solis-system/gpt-auto-generator.mask", "0", "0", "0"], o)
        iid = subprocess.run(["perl", str(MKBOOT), "cpio-id", str(K7 / "out/initramfs_debian.cpio.gz")],
                             capture_output=True, text=True).stdout.strip()
        tid = ramdisk_tree_id(K7 / "out/initramfs_debian.cpio.gz")
        nsha = virt_notes_sha()
        rc, o = sh("stat -c '%a %u' /run/solis-boot.id; cat /run/solis-boot.id")
        check("D1: stage 3 recorded this boot: the unpacked tree it measured (equal to the one computed from the initramfs booted), "
              "the base identity, the running kernel's notes, direct mode, the root device",
              o.splitlines()[:1] == ["444 0"] and f"TREE_ID={tid}" in o and f"INITRAMFS_ID={iid}" in o
              and f"KERNEL_NOTES={nsha}" in o and "DEB_MODE=direct" in o
              and "ROOT_DEVICE=/dev/mmcblk0p33" in o and len(iid) == 64, o + " / " + iid + " / " + tid)
        # ExecCondition only runs once every unit condition has passed; its
        # exit 1 (skip) leaves Result=exec-condition
        rc, o = sh("for s in wifi bt; do systemd-analyze condition 'ConditionPathExists=!/mnt/userdata/.disable-debian-'$s > /dev/null 2>&1; echo UDCOND_$s=$?; done; "
                   "systemctl start solis-wifi.service solis-bt.service; "
                   "for u in solis-wifi solis-bt; do echo $u=$(systemctl show -P Result $u); done; "
                   "echo WIFI=$(dmesg | grep -c 'wifi: skipped: WIFI_MODE=off') BT=$(dmesg | grep -c 'bt: skipped: .*BT_MODE=off'); "
                   "echo FAILED=$(systemctl --failed --no-legend --plain | wc -l); "
                   "echo UDWARN=$(journalctl -b -p warning -o cat _TRANSPORT=syslog _TRANSPORT=journal _TRANSPORT=stdout | grep -c -i -e userdata -e '/mnt/'); "
                   "echo STATE=$(systemctl is-system-running)", 180)
        check("D1: Wi-Fi and Bluetooth off: the /mnt/userdata off switches simply absent, both skip on MODE=off, nothing failed, no userspace warning about userdata",
              "UDCOND_wifi=0" in o and "UDCOND_bt=0" in o
              and "solis-wifi=exec-condition" in o and "solis-bt=exec-condition" in o
              and re.search(r"WIFI=[1-9]", o) and re.search(r"BT=[1-9]", o)
              and "FAILED=0" in o and "UDWARN=0" in o and "STATE=running" in o, o)
        rc, o = m.script("""
cp -p /etc/solis/wifi.conf /run/wifi.conf.orig; cp -p /etc/solis/bt.conf /run/bt.conf.orig
sed -i 's/^WIFI_MODE=off/WIFI_MODE=sta/; s/^WIFI_COUNTRY=/WIFI_COUNTRY=DE/' /etc/solis/wifi.conf
sed -i 's/^BT_MODE=off/BT_MODE=on/' /etc/solis/bt.conf
systemctl restart solis-wifi.service solis-bt.service
echo WIFIWHY=$(dmesg | grep 'wifi: skipped' | tail -n1 | tr ' ' _)
echo BTWHY=$(dmesg | grep 'bt: skipped' | tail -n1 | tr ' ' _)
echo FAILED=$(systemctl --failed --no-legend --plain | wc -l)
cp -p /run/wifi.conf.orig /etc/solis/wifi.conf; cp -p /run/bt.conf.orig /etc/solis/bt.conf
""", 240)
        check("D1: Wi-Fi (sta, DE) and Bluetooth (on) configured: both get past every switch to the hardware stage (no modules in this boot image)",
              "brought_no_Wi-Fi_modules" in o and "brought_no_Bluetooth_modules" in o and "FAILED=0" in o, o)
        rc, o = sh("systemctl start solis-boot-report; sleep 25; dmesg | grep 'report: ' | tail -n 14 | cut -c16-260", 240)
        check("D1: boot report: running, only userdata writable, / is userdata itself (direct mode), no view or backing",
              re.search(r"report: systemd: running; failed units:\s*$", o, re.M) and "writable: mmcblk0 mmcblk0p33;" in o
              and "/ on /dev/mmcblk0p33 = userdata itself (direct mode), ext4 rw,noatime" in o
              and "report: userdata: holds the root filesystem (direct mode)" in o, o[-900:])

        m.send("dmesg -n 7; systemctl reboot\n")
        take_down(check, m, "D1 reboot", "reboot")
    finally:
        m.kill()
    check("D1: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    check("D1: on the card, the 7 sectors after the ext4 hold what was written there",
          tail_sha is not None and hashlib.sha256(read_sectors(img, UD_END - 7, 7)).hexdigest() == tail_sha)
    ext4_card(check, img, "D1")

    print("== direct D2: second boot, then a crash", flush=True)
    m, ok = boot(check, img, "direct-2")
    try:
        if ok:
            check("D2: e2fsck -p found the root clean", re.search(r"debian: e2fsck -p: ok \(solis-debian: clean", m.all) is not None)
            rc, o = m.sh("sha256sum /root/blob | cut -c1-16; systemctl is-system-running --wait", 300)
            check("D2: the file written before is intact, system running", o.split() == [blob, "running"], o)
            rc, o = m.sh("dd if=/dev/urandom of=/root/blob2 bs=1M count=8 conv=fsync status=none; sha256sum /root/blob2 | cut -c1-16; sync")
            blob2 = o.split()[0] if o else None
            m.send("dmesg -n 7; echo c > /proc/sysrq-trigger\n")
            check("D2: crash: kernel panics and resets by itself (panic=5)", m.expect(r"Kernel panic", 60) is not None and m.wait_exit(60))
    finally:
        m.kill()
    check("D2: after the crash, nothing outside userdata changed", outside_userdata(img) == pristine)
    s = ext4_state(img, "D2")
    check("D2: the ext4 is left with a journal to replay (needs_recovery)", "needs_recovery" in s["features"], str(s))

    print("== direct D2b: read-only look at the ext4 that needs recovery; classifier; watchdog ownership", flush=True)
    rd = initrd_with("d2b", {"etc/solis-debian.conf": conf_with(DEB_LABEL="not-this-label"), **classifier_files()})
    whole = sha_region(img, 0, CARD)
    m = Machine(img, "direct-2b", initrd=rd)
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 240)
        check("(D2b: stage 3 told to want another label: rescue system, nothing mounted)",
              got is not None and "expected 'not-this-label'" in got.group(1), got.group(1) if got else "")
        if check("D2b: rescue shell on ttyS0", m.rescue_shell()):
            rc, o = m.rsh("sed -i 's/^DEB_LABEL=.*/DEB_LABEL=solis-debian/' /etc/solis-debian.conf; "
                          "solis-debian check; echo rc=$?; solis-debian status", 180)
            check("D2b: solis-debian check (ro,noload,nodev,nosuid,noexec) accepts the ext4 that needs recovery; nothing unlocked",
                  "rc=0" in o and "found a Debian root" in o and "mode=none" in o and "force_ro=1" in o
                  and "layout: mmcblk0p33 holds ext4 'solis-debian', 5511 MiB (direct mode)" in o, o[-700:])
            rc, o = m.rscript(CLASSIFY, 120)
            v = dict(re.findall(r"(C_\w+|WDT|WDTFULL)=(\S+)", o))
            want = {"C_ext4": "direct", "C_f2fs": "loop",
                    "C_dual": "REFUSED:dual_carries_both_an_f2fs_and_an_ext4_signature:_refusing_to_guess",
                    "C_high": "REFUSED:ext4_on_high_claims_more_than_2^32_blocks:_bad_superblock",
                    "C_big": "REFUSED:ext4_on_big_claims_2000000_blocks_of_4096_bytes,_the_partition_holds_1411067:_bad_superblock_or_truncated_image",
                    "C_zero": "REFUSED:ext4_on_zero_claims_0_blocks_of_4096_bytes,_the_partition_holds_1411067:_bad_superblock_or_truncated_image",
                    "C_logbs": "REFUSED:ext4_on_logbs_has_a_bad_block_size_(log_7)",
                    "C_label": "REFUSED:ext4_on_label_is_labelled_'other-label',_expected_'solis-debian':_not_booting_from_it",
                    "C_short": "REFUSED:cannot_read_the_superblock_area_of_short",
                    "C_shortsb": "REFUSED:cannot_read_the_ext4_superblock_of_shortsb",
                    "C_none": "REFUSED:no_f2fs_on_none_(magic_'00000000')_and_no_ext4_(magic_'0000')",
                    "C_f2fsdev0": "REFUSED:f2fs_on_f2fsdev0_lists_further_devices_in_its_first_superblock:_only_a_single-device_f2fs_is_mounted_here",
                    "C_f2fsdev1": "REFUSED:f2fs_on_f2fsdev1_lists_further_devices_in_its_second_superblock:_only_a_single-device_f2fs_is_mounted_here",
                    "C_jisdev": "REFUSED:ext4_on_jisdev_is_an_external_journal_device,_not_a_filesystem",
                    "C_nojournal": "REFUSED:ext4_on_nojournal_has_no_journal:_only_an_ext4_with_its_own_internal_journal_is_used_here"}
            ext = {"C_jdev": r"REFUSED:ext4_on_jdev_uses_an_external_journal_\(journal_inode_\d+,_device_2049\)",
                   "C_juuid": r"REFUSED:ext4_on_juuid_uses_an_external_journal_\(journal_inode_\d+,_device_0\)",
                   "C_jinum": r"REFUSED:ext4_on_jinum_uses_an_external_journal_\(journal_inode_0,_device_0\)"}
            bad = {k: v.get(k) for k in want if v.get(k) != want[k]}
            bad.update({k: v.get(k) for k, r in ext.items() if not re.match(r, v.get(k, ""))})
            check("D2b: classifier: f2fs and ext4 each recognised; both signatures, a high block-count word, a count over the partition or of 0, "
                  "a bad block size, another label, short reads, nothing at all, an external journal (device number, UUID, no inode, a journal "
                  "device), no journal, and an f2fs naming a further device in either superblock refused", not bad, str(bad) or o)
            check("D2b: the watchdog helper refuses to start when it cannot own /dev/watchdog (the rescue monitor holds it)",
                  v.get("WDT") == "refused:could_not_take_/dev/watchdog_over_(open_and_a_first_write):_not_starting_the_slow_steps", o)
            check("D2b: ... or when its first write fails (a device that opens but cannot be written: /dev/full)",
                  v.get("WDTFULL") == "refused:could_not_take_/dev/full_over_(open_and_a_first_write):_not_starting_the_slow_steps", o)
        time.sleep(2)
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("D2b: that boot and the read-only look wrote nothing at all (card bit-for-bit unchanged, journal still to replay)",
          sha_region(img, 0, CARD) == whole and "needs_recovery" in ext4_state(img, "D2b")["features"])

    print("== direct D3: journal recovery by e2fsck -p, then poweroff", flush=True)
    m, ok = boot(check, img, "direct-3")
    try:
        if ok:
            rc, o = m.sh("cat /run/solis-debian.log")
            check("D3: e2fsck -p replayed the journal (exit 0: a replay alone is no repair); the root then mounted",
                  "recovering journal" in o and "e2fsck -p: ok" in o and "corrected errors" not in o, o[-700:])
            rc, o = m.sh("sha256sum /root/blob /root/blob2 | cut -c1-16 | tr '\\n' ' '; systemctl is-system-running --wait", 300)
            check("D3: both files intact after the recovery, system running", o.split() == [blob, blob2, "running"], o)
            w = base64.b64encode(WRAP_SPACE.encode()).decode()
            rc, o = m.sh(f"mv /run/initramfs/shutdown /run/initramfs/shutdown.real && echo {w} | base64 -d > /run/initramfs/shutdown && chmod 755 /run/initramfs/shutdown && echo wrapped")
            check("D3: (take-down wrapped to add a userdata-backed mount whose path has a space)", rc == 0 and "wrapped" in o, o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            check("D3: (the mounts with awkward names are there in the take-down)",
                  m.expect(r"solis-shutdown: TEST: mounted /oldroot/run/lit.011eral", 300) is not None)
            take_down(check, m, "D3 poweroff (mount points with a space, a tab, a newline, a backslash and a literal \\011 unmounted exactly)", "poweroff")
            check("D3: ... none of the awkward mount points left (all of them named in the take-down's own unmount)",
                  m.all.count("solis-shutdown: TEST: mounted ") == 5 and "NOT CLEAN" not in m.all)
    finally:
        m.kill()
    check("D3: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    ext4_card(check, img, "D3")

    print("== direct D3b: the take-down cannot take the watchdog over: the reduced take-down", flush=True)
    m, ok = boot(check, img, "direct-3b")
    try:
        if ok:
            w = base64.b64encode(WRAP_WDT.encode()).decode()
            rc, o = m.sh(f"mv /run/initramfs/shutdown /run/initramfs/shutdown.real && echo {w} | base64 -d > /run/initramfs/shutdown && chmod 755 /run/initramfs/shutdown && echo wrapped")
            check("D3b: (take-down wrapped to hold /dev/watchdog itself first)", rc == 0 and "wrapped" in o, o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            check("D3b: (/dev/watchdog held when the take-down starts)", m.expect(r"solis-shutdown: TEST: /dev/watchdog held", 300) is not None)
            check("D3b: no first write to the watchdog: only the reduced take-down, said so",
                  m.expect(r"solis-shutdown: NOT CLEAN: the watchdog could not be taken over \(open, a first write\): only the reduced take-down", 60) is not None)
            check("D3b: the reduced take-down: remounted read-only and synced, reboot instead of poweroff",
                  m.expect(r"take-down incomplete: synced only", 60) is not None
                  and m.expect(r"take-down incomplete: rebooting instead of powering off", 30) is not None and m.wait_exit(90))
            check("D3b: no unmount attempted, nothing called clean", "Debian root unmounted" not in m.all and "unmounted cleanly" not in m.all)
    finally:
        m.kill()
    check("D3b: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    m, ok = boot(check, img, "direct-3c")
    try:
        if ok:
            check("D3c: after the fast path, e2fsck -p finds the root clean (it was remounted read-only)",
                  re.search(r"debian: e2fsck -p: ok \(solis-debian: clean", m.all) is not None)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D3c poweroff", "poweroff")
    finally:
        m.kill()
    ext4_card(check, img, "D3c")


WRAP_SPACE = r"""#!/bin/busybox sh
bb=/bin/busybox
for n in "solis alias" "$(printf 'tab\there')" "$(printf 'new\nline')" 'back\slash' 'lit\011eral'; do
	$bb mkdir -p "/oldroot/run/$n"
	$bb mount --bind /oldroot/root "/oldroot/run/$n" &&
		echo "solis-shutdown: TEST: mounted /oldroot/run/$n" | $bb tr '\n\t' '?' > /dev/kmsg
done
exec /shutdown.real "$@"
"""

WRAP_WDT = r"""#!/bin/busybox sh
exec 9> /dev/watchdog && echo "solis-shutdown: TEST: /dev/watchdog held" > /dev/kmsg
exec /shutdown.real "$@"
"""


# ----------------------------------------------------------------------- D4
REFUSALS = {
    "directoff": r"^/\.disable-debian is present on userdata$",
    "directlabel": r"^ext4 on mmcblk0p33 is labelled 'other-label', expected 'solis-debian': not booting from it$",
    "directbig": r"^ext4 on mmcblk0p33 claims 2000000 blocks of 4096 bytes, the partition holds 1411067: bad superblock",
    "directhigh": r"^ext4 on mmcblk0p33 claims more than 2\^32 blocks: bad superblock$",
    "directdual": r"^mmcblk0p33 carries both an f2fs and an ext4 signature: refusing to guess$",
    "directnoinit": r"^the Debian root cannot be started here \(/sbin/init: missing\)$",
    "directjdev": r"^ext4 on mmcblk0p33 uses an external journal \(journal inode \d+, device 2049\): only an internal journal is used here$",
    "f2fsdevs1": r"^f2fs on mmcblk0p33 lists further devices in its second superblock: only a single-device f2fs is mounted here$",
    "gptmissing": r"^mmcblk0 has 33 partitions, expected the board's 34$",
    "gptoverlap": r"^overlapping partitions on mmcblk0 \(mmcblk0p33:mmcblk0p34\)$",
    "gptdup": r"^2 partitions are named 'userdata'$",
    "gptnoname": r"^partition mmcblk0p20 is missing, unnamed or out of bounds$",
    "gptmoved": r"^mmcblk0p33 is sectors 3950592\+11286495, expected the board's 3948544\+11288543$",
}


def d4(check):
    for v, reason in REFUSALS.items():
        print(f"== direct D4: {v}", flush=True)
        img = work_copy(v, f"d4-{v}")
        whole = sha_region(img, 0, CARD)
        m = Machine(img, f"direct-{v}", serial=False)
        try:
            got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 240)
            check(f"D4 {v}: Debian is not started", got is not None)
            if got:
                check(f"D4 {v}: for the expected reason", re.search(reason, got.group(1)), got.group(1))
            rescue_report_ro(check, m, f"D4 {v}", 34 if v == "gptmissing" else 35)
            check(f"D4 {v}: the rescue system takes the watchdog over",
                  m.expect(r"monitor\[\d+\]: start #1, /dev/watchdog opened", 120) is not None)
            t = m.all
            check(f"D4 {v}: never unlocked, never handed over",
                  "eMMC unlocked" not in t and "handing over" not in t and "systemd[1]" not in t and "CLEAN-UP INCOMPLETE" not in t)
            if v in ("directoff", "directnoinit"):
                check(f"D4 {v}: decided on a read-only (noload) mount", "read-only look at mmcblk0p33 (ext4, journal not replayed)" in t)
            if v in ("directjdev", "f2fsdevs1"):
                check(f"D4 {v}: decided on the superblocks alone: nothing mounted, not even read-only", "read-only look at" not in t)
        finally:
            m.kill()
        check(f"D4 {v}: the whole card, userdata included, is bit-for-bit unchanged", sha_region(img, 0, CARD) == whole)


# ----------------------------------------------------------------------- D5
DELAYED_RELEASE = """
mount -t ext4 -o noatime /dev/mmcblk0p33 /mnt/newroot
(cd /mnt/newroot/root && exec sleep 600) </dev/null >/dev/null 2>&1 &
echo $! > /run/holder.pid
sleep 1
umount -l /mnt/newroot
echo listed=$(grep -c mmcblk0p33 /proc/mounts)
solis-debian detach > /run/d.out 2>&1; echo detach_rc=$?
echo why=$(grep 'NOT fully detached' /run/d.out | tr ' ' _)
echo force_ro=$(cat /sys/block/mmcblk0/force_ro) hold=$(cat /run/solis-debian.hold | tr ' ' _)
kill $(cat /run/holder.pid); sleep 1
solis-debian detach > /run/d2.out 2>&1; echo detach2_rc=$?
echo force_ro2=$(cat /sys/block/mmcblk0/force_ro) any_rw=$(for b in /sys/class/block/mmcblk*; do [ -e $b/ro ] && [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | wc -w)
"""


def d5(check):
    print("== direct D5: e2fsck -p refuses; rescue; solis-debian status/check/attach/repair/fsck/detach", flush=True)
    img = work_copy("directcorrupt", "d5")
    pristine = outside_userdata(img)
    m = Machine(img, "direct-5")
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 300)
        check("D5: e2fsck -p exit 4: Debian not started", got is not None and "e2fsck -p exit 4" in got.group(1), got.group(1) if got else "")
        t = m.all
        check("D5: unlocked for e2fsck, watchdog serviced, then relocked; clean-up complete",
              "eMMC unlocked:" in t and "servicing the watchdog during the slow steps" in t
              and "debian: eMMC locked:" in t and "CLEAN-UP INCOMPLETE" not in t)
        rescue_report_ro(check, m, "D5")
        if not check("D5: rescue shell on ttyS0", m.rescue_shell()):
            return
        r = m.rsh
        rc, o = r("solis-debian status")
        check("D5: status: the reason, the layout, nothing set up, locked",
              "reason: e2fsck -p exit 4" in o and "layout: mmcblk0p33 holds ext4 'solis-debian'" in o
              and "mode=none unlocked=no" in o and "force_ro=1 write_window=" in o, o[-500:])
        rc, o = r("solis-debian check; echo rc=$?", 120)
        check("D5: check: the read-only look passes (it does not run e2fsck)", "rc=0" in o and "found a Debian root" in o, o[-300:])
        rc, o = r("solis-debian attach; echo rc=$?", 600)
        check("D5: attach stops at e2fsck -p, says so and rolls back",
              "rc=1" in o and "attach failed: e2fsck -p exit 4" in o and "rolled back; eMMC read-only again" in o
              and "mode=none unlocked=no" in o, o[-500:])
        rc, o = r("cat /sys/block/mmcblk0/force_ro /sys/class/block/mmcblk0p33/ro; ls /run/solis-debian.hold /run/solis-debian.state 2>/dev/null | wc -l; grep -c mmcblk0p33 /proc/mounts")
        check("D5: ... locked again, no hold, no state, nothing mounted", o.split() == ["1", "1", "0", "0"], o)
        rc, o = r("solis-debian repair; echo rc=$?", 900)
        check("D5: repair: unlock, e2fsck -f -y on the unmounted partition (exit 1: repaired), locked again",
              "rc=0" in o and "e2fsck exit 1" in o and "invalid extent" in o and "repaired (e2fsck exit 1); eMMC read-only again" in o, o[-500:])
        rc, o = r("for b in /sys/class/block/mmcblk0*; do [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | wc -l; "
                  "ls /run/solis-debian.hold /run/solis-debian.state 2>/dev/null | wc -l; grep -c mmcblk0p33 /proc/mounts; cat /sys/block/mmcblk0/force_ro")
        check("D5: ... everything read-only, no hold, no state, nothing mounted", o.split() == ["0", "0", "0", "1"], o)

        rc, o = r("solis-debian attach; echo rc=$?", 600)
        check("D5: attach on the repaired root succeeds", "rc=0" in o and "Debian root on /mnt/newroot (direct: ext4 on mmcblk0p33, read-write)" in o, o[-400:])
        rc, o = r("grep '^/dev/mmcblk0p33 /mnt/newroot ext4 rw,' /proc/mounts | wc -l; cat /sys/class/block/mmcblk0p33/ro /sys/class/block/mmcblk0p2/ro; "
                  "echo test > /mnt/newroot/root/written-from-rescue && sync && cat /mnt/newroot/root/written-from-rescue")
        check("D5: ... mmcblk0p33 mounted read-write on /mnt/newroot, writable, the others not", o.split() == ["1", "0", "1", "test"], o)
        time.sleep(12)
        rc, o = r("cat /sys/class/block/mmcblk0p33/ro /sys/block/mmcblk0/ro")
        check("D5: the monitor leaves the held partition writable", o.split() == ["0", "0"], o)
        rc, o = r("/usr/local/bin/solis-guard relock /dev/mmcblk0p33 /sys/block/mmcblk0/force_ro; echo rc=$?; cat /sys/block/mmcblk0/force_ro")
        check("D5: solis-guard relock refuses while the root is mounted (exclusive claim), force_ro stays 0", "rc=3" in o and o.split()[-1] == "0", o)
        rc, o = r("cd /mnt/newroot && solis-debian detach; echo rc=$?; cd /", 120)
        check("D5: detach with the root busy: reported as not detached", "rc=1" in o and "NOT fully detached" in o and "cannot unmount mmcblk0p33" in o, o[-300:])
        rc, o = r("cat /sys/block/mmcblk0/force_ro; cat /run/solis-debian.hold; grep -c ' /mnt/newroot ' /proc/mounts")
        check("D5: ... not locked over the mounted root, hold kept", o.split() == ["0", "mmcblk0", "mmcblk0p33", "1"], o)
        rc, o = r("solis-debian fsck; echo rc=$?", 900)
        check("D5: fsck on the attached root: unmounted first, then clean", "e2fsck exit 0" in o and "rc=0" in o, o[-300:])
        rc, o = r("grep -c ' /mnt/newroot ' /proc/mounts")
        check("D5: ... and not mounted afterwards", o.split() == ["0"], o)
        rc, o = m.rscript(DELAYED_RELEASE, 180)
        v = dict(re.findall(r"(\w+)=(\S+)", o))
        check("D5: a lazily unmounted, still held root: not listed any more, yet detach refuses to relock (exclusive claim), hold kept",
              v.get("listed") == "0" and v.get("detach_rc") == "1" and "still_has_a_user" in v.get("why", "")
              and v.get("force_ro") == "0" and v.get("hold") == "mmcblk0_mmcblk0p33", o)
        check("D5: ... once the last user is gone, detach relocks all 35 block devices",
              v.get("detach2_rc") == "0" and v.get("force_ro2") == "1" and v.get("any_rw") == "0", o)
        m.send("reboot\n", m.ser)
        check("D5: reboot from the rescue system", m.wait_exit(60))
    finally:
        m.kill()
    check("D5: nothing outside userdata changed by the rescue session", outside_userdata(img) == pristine)

    m, ok = boot(check, img, "direct-5b")
    try:
        if ok:
            rc, o = m.sh("cat /root/written-from-rescue; systemctl is-system-running --wait", 300)
            check("D5: the repaired root boots; the file written from the rescue system is there", o.split()[:1] == ["test"] and o.splitlines()[-1] == "running", o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D5 poweroff", "poweroff")
    finally:
        m.kill()
    check("D5: nothing outside userdata changed on the card", outside_userdata(img) == pristine)
    ext4_card(check, img, "D5")


# ----------------------------------------------------------------------- D6
def run_migrate(*args):
    return subprocess.run([str(MIGRATE), *map(str, args)], capture_output=True, text=True)


def d6(check):
    print("== direct D6: migration of a loop-mode system installed before solis-system 25", flush=True)
    img = work_copy("oldsys", "d6")
    pristine = outside_userdata(img)
    bk, out = WORK / "work-d6-backup", WORK / "work-d6-out"
    ud = bk / "userdata-f2fs.bin"
    ext, rb = out / "userdata-ext4.img", out / "userdata-readback.bin"

    def clean():
        subprocess.run(["rm", "-rf", "--", str(bk), str(out)], check=True)

    def backup():
        clean()
        bk.mkdir()
        get_userdata(img, ud)
        return run_migrate("seal-backup", ud)
    keep = {}
    try:
        m, ok = boot(check, img, "direct-6a", mode="loop")
        try:
            if ok:
                m.sh("systemctl is-system-running --wait", 300)
                rc, o = m.sh("solis-cutover-check; echo rc=$?", 120)
                check("D6: solis-cutover-check before the upgrade: not ready (no packages, no solis-grow-root; stage 3's /run mask in "
                      "effect for this boot, but nothing masked on disk)",
                      "rc=1" in o and "NOT ready for step 2" in o and "FAIL  solis-system is not installed" in o
                      and "FAIL  solis-grow-root missing" in o
                      and "FAIL  systemd-gpt-auto-generator on disk (without /run, as a direct root starts): "
                          "/usr/lib/systemd/system-generators/systemd-gpt-auto-generator is active" in o
                      and "systemd-gpt-auto-generator for this boot" not in o
                      and "ok    this boot went through the dual-mode stage 3 in loop mode" in o, o)
                rc, o = m.script("echo \"kept-$(cat /proc/sys/kernel/random/uuid)\" > /root/marker\n"
                                 "echo '# local edit kept across the migration' >> /etc/solis/wifi.conf\nsync\n" + PROBE)
                keep = dict(re.findall(r"(\w+)=(\S+)", o))
                check("D6: (loop mode: marker, a configuration edit, host key and machine-id in place)",
                      rc == 0 and all(keep.get(k) for k in ("marker", "hostkey", "wificonf", "machineid")), o)
                m.send("dmesg -n 7; echo c > /proc/sysrq-trigger\n")
                check("D6: (loop mode: crash, userdata not unmounted)", m.expect(r"Kernel panic", 60) is not None and m.wait_exit(60))
        finally:
            m.kill()
        r = backup()
        check("D6: seal-backup records the backup's SHA-256", r.returncode == 0 and (bk / "userdata-f2fs.bin.sha256").exists(), r.stderr[-300:])
        r = run_migrate("prepare", "--from-userdata", ud, "--out", out)
        check("D6: prepare refuses a userdata backup whose f2fs was not cleanly unmounted (nothing published)",
              r.returncode != 0 and "not a clean unmount" in r.stderr and not out.exists()
              and not list(WORK.glob(".migrate-ext4.*")), r.stdout[-300:] + r.stderr[-300:])

        m, ok = boot(check, img, "direct-6b", mode="loop")
        try:
            if ok:
                rc, o = m.sh("cat /root/marker; systemctl is-system-running --wait", 300)
                check("D6: loop mode boots again after the crash, marker intact", o.split() == [keep.get("marker"), "running"], o)
                rc, o = m.sh("solis-grow-root; echo rc=$?")
                check("D6: (solis-grow-root is not there yet)", "rc=127" in o, o)
                m.send("dmesg -n 7; systemctl poweroff\n")
                check("D6: loop-mode poweroff unmounts userdata cleanly",
                      m.expect(r"solis-shutdown: mmcblk0p33 unmounted cleanly", 300) is not None and m.wait_exit(90)
                      and "NOT CLEAN" not in m.all)
        finally:
            m.kill()
        backup()
        r = run_migrate("prepare", "--from-userdata", ud, "--out", out)
        check("D6: prepare refuses a clean backup of a system without solis-system 25's mask (nothing published)",
              r.returncode != 0 and "is not masked: install solis-system 1.0-solis25 or newer before the backup" in r.stderr
              and not out.exists(), r.stdout[-300:] + r.stderr[-300:])

        m, ok = boot(check, img, "direct-6c", mode="loop")
        try:
            if ok:
                m.sh("systemctl is-system-running --wait", 300)
                rc, o = m.sh("dpkg -i /root/solis-system.deb > /run/dpkg.log 2>&1; echo rc=$?; dpkg-query -W -f '${Version}' solis-system; echo; "
                             "readlink /etc/systemd/system-generators/systemd-gpt-auto-generator; "
                             "stat -c %s /usr/share/solis-system/gpt-auto-generator.mask", 300)
                check("D6: dpkg -i of the new solis-system on the old system; its postinst masks the generator in /etc "
                      "(a symlink to its empty file)",
                      "rc=0" in o and "1.0-solis25" in o and "/usr/share/solis-system/gpt-auto-generator.mask" in o
                      and o.split()[-1:] == ["0"], o)
                rc, o = m.sh("solis-cutover-check; echo rc=$?", 180)
                check("D6: solis-cutover-check after the upgrade: solis-system, solis-grow-root and the dual-mode stage 3 ok "
                      "(no solis-boot-tools and no staged candidate in this emulator card, so: not ready)",
                      "ok    solis-system 1.0-solis25 installed" in o and "ok    solis-grow-root present" in o
                      and "ok    this boot went through the dual-mode stage 3 in loop mode" in o
                      and "FAIL  solis-boot-tools is not installed" in o and "FAIL  no staged candidate" in o
                      and "NOT ready for step 2" in o and "rc=1" in o, o)
                rc, o = m.sh("solis-grow-root; echo rc=$?")
                check("D6: solis-grow-root refuses a loop-mode root (device number is not mmcblk0p33)",
                      "rc=1" in o and "not mmcblk0p33" in o and "(loop mode?)" in o, o)
                rc, o = m.sh("grep -c 'local edit kept' /etc/solis/wifi.conf")
                check("D6: the package kept the configuration edit", o.strip() == "1", o)
                m.send("dmesg -n 7; systemctl poweroff\n")
                check("D6: loop-mode poweroff unmounts userdata cleanly again",
                      m.expect(r"solis-shutdown: mmcblk0p33 unmounted cleanly", 300) is not None and m.wait_exit(90)
                      and "NOT CLEAN" not in m.all)
        finally:
            m.kill()
        backup()
        whole_ud = sha_region(ud, 0, UD_SIZE)
        r = run_migrate("prepare", "--from-userdata", ud, "--out", out, "--size", "keep")
        check("D6: prepare --from-userdata --size keep: debian.img extracted, e2fsck, rootcheck, published as one new directory",
              r.returncode == 0 and ext.exists() and (out / "userdata-ext4.img.sha256").exists() and not rb.exists()
              and "label solis-debian, 786432 blocks of 4096 bytes" in r.stdout
              and "init=/usr/lib/systemd/systemd" in r.stdout and "unmount" in r.stdout and not list(WORK.glob(".migrate-ext4.*")),
              r.stdout[-500:] + r.stderr[-300:])
        check("D6: ... the backup itself was only read", sha_region(ud, 0, UD_SIZE) == whole_ud)
        r = run_migrate("check", ext)
        check("D6: check on the prepared image", r.returncode == 0 and "fits userdata (5779734016)" in r.stdout, r.stdout + r.stderr)
        put_userdata(img, ext)
        get_userdata(img, rb)
        r = run_migrate("verify-readback", out)
        check("D6: verify-readback: all of userdata read back into the reserved place, it starts with the prepared image, byte for byte",
              r.returncode == 0 and "byte for byte" in r.stdout, r.stdout + r.stderr)
        with open(rb, "r+b") as f:
            f.seek(3 << 20)
            b = f.read(1)
            f.seek(3 << 20)
            f.write(bytes([b[0] ^ 0xff]))
        r = run_migrate("verify-readback", out)
        check("D6: verify-readback refuses a read-back that differs in one byte", r.returncode != 0 and "do not boot" in r.stderr, r.stdout + r.stderr)
        rb.unlink()

        m, ok = boot(check, img, "direct-6d")
        try:
            if ok:
                rc, o = m.sh("systemctl is-system-running --wait", 300)
                check("D6: the migrated system is running in direct mode", o.splitlines()[-1:] == ["running"], o)
                rc, o = m.script(PROBE)
                got = dict(re.findall(r"(\w+)=(\S+)", o))
                check("D6: marker, configuration edit, SSH host key and machine-id are those of the loop-mode system",
                      keep and all(got.get(k) == keep.get(k) for k in ("marker", "hostkey", "wificonf", "machineid")), f"{got} vs {keep}")
                rc, o = m.script("""
resize2fs /dev/mmcblk0p33 > /run/r.log 2>&1; echo resize2fs=$?/$(grep -c 'Device or resource busy' /run/r.log)
echo before=$(df -B1 --output=size / | tail -n1)
solis-grow-root; echo grow=$?
sync
echo after=$(df -B1 --output=size / | tail -n1)
echo blocks=$(dumpe2fs -h /dev/mmcblk0p33 2>/dev/null | sed -n 's/^Block count: *//p')
solis-grow-root; echo again=$?
""", 600)
                v = dict(re.findall(r"(\w+)=(\S+)", o))
                check("D6: resize2fs cannot grow the mounted root (the kernel refuses to open it for writing)",
                      v.get("resize2fs") == "1/1", o)
                check("D6: solis-grow-root grows the mounted root online to all of userdata, reads the result back; a second run has nothing to do",
                      v.get("grow") == "0" and int(v.get("before", "0")) < 3_300_000_000 < 5_000_000_000 < int(v.get("after", "0"))
                      and v.get("blocks") == str(FULL_BLOCKS) and f"grown from 786432 to {FULL_BLOCKS} blocks" in o
                      and f"already has {FULL_BLOCKS} blocks" in o and v.get("again") == "0", o)
                m.send("dmesg -n 7; systemctl reboot\n")
                take_down(check, m, "D6 reboot", "reboot")
        finally:
            m.kill()
        r = run_migrate("verify-restore", ud, ud)
        check("D6: verify-restore refuses the backup itself as the read-back", r.returncode != 0 and "is the backup itself" in r.stderr, r.stderr[-300:])
    finally:
        clean()
    check("D6: nothing outside userdata changed on the card through the whole migration", outside_userdata(img) == pristine)
    ext4_card(check, img, "D6")


# ---------------------------------------------------------------------- D12
GATE_NEG = r"""
C=/var/lib/solis/pending-boot/candidate.img
G=/run/systemd/system-generators/systemd-gpt-auto-generator
E=/etc/systemd/system-generators/systemd-gpt-auto-generator
cp -p $C /root/cand.save
cp -p /run/solis-boot.id /root/id.save
gate() {
	solis-cutover-check > /run/g.out 2>&1
	r=$?
	echo "$1=$r:$(grep -c '^  FAIL' /run/g.out):$(grep '^  FAIL' /run/g.out | head -n 1 | cut -c9- | tr ' ' _)"
}
: > $C; gate EMPTY
rm -f $C; ln -s /root/cand.save $C; gate SYMLINK
rm -f $C; mkfifo $C; timeout 60 solis-cutover-check > /run/g.out 2>&1; echo FIFO=$?:$(grep -c '^  FAIL' /run/g.out):$(grep '^  FAIL' /run/g.out | head -n 1 | cut -c9- | tr ' ' _)
rm -f $C; cp /root/cand-padflip.img $C; gate PADFLIP
cp /root/cand-corrupt.img $C; gate CORRUPT
cp /root/cand-notes.img $C; gate NOTES
cp /root/cand-kernel.img $C; gate KERNEL
cp /root/cand-overlay.img $C; gate OVERLAY
cp /root/cand-variant.img $C; gate VARIANT
cp /root/cand-split.img $C; gate SPLIT
cp /root/cand.save $C
sed 's/^TREE_ID=.*/TREE_ID=0000000000000000000000000000000000000000000000000000000000000000/' /root/id.save > /run/solis-boot.id
gate STALE
cp /root/id.save /run/solis-boot.id
ln -sfn /usr/lib/systemd/system-generators/systemd-gpt-auto-generator $G; gate RUNGEN
ln -sfn /dev/null $G
mv $E /root/etc-mask.save; printf '#!/bin/sh\nexit 0\n' > $E; chmod 755 $E; gate ETCGEN
rm $E; mv /root/etc-mask.save $E
printf 'x' >> /usr/lib/solis-boot/reference-images.sha256; gate DPKGV
sed -i '$ s/x$//' /usr/lib/solis-boot/reference-images.sha256
S=$(dpkg-query --control-path solis-system md5sums)
cp -p $S /root/md5s.save
grep -v ' usr/local/sbin/solis-grow-root$' /root/md5s.save > $S
dpkg --verify solis-system > /run/dv.out 2>&1; echo DVQUIET=$?:$(wc -l < /run/dv.out)
gate NOSUMGROW
cp -p /root/md5s.save $S
B=$(dpkg-query --control-path solis-boot-tools md5sums)
cp -p $B /root/md5b.save
grep -v ' usr/lib/solis-boot/reference-images.sha256$' /root/md5b.save > $B
printf 'x' >> /usr/lib/solis-boot/reference-images.sha256
dpkg --verify solis-boot-tools > /run/dv.out 2>&1; echo DVQUIET2=$?:$(wc -l < /run/dv.out)
gate NOSUMREF
sed -i '$ s/x$//' /usr/lib/solis-boot/reference-images.sha256
cp -p /root/md5b.save $B
cp -p /usr/bin/dpkg /root/dpkg.real
cat > /root/dpkg-fail <<'EOF'
#!/bin/sh
for a in "$@"; do [ "$a" = --verify ] && { echo "dpkg: error: reading package info file: Input/output error" >&2; exit 2; }; done
exec /root/dpkg.real "$@"
EOF
chmod 755 /root/dpkg-fail
mount --bind /root/dpkg-fail /usr/bin/dpkg
gate DPKGFAIL
umount /usr/bin/dpkg
gate AGAIN
"""

DPKG_CYCLE = r"""
G=/etc/systemd/system-generators/systemd-gpt-auto-generator
st() { if [ -L $G ]; then echo "link:$(readlink $G)"; elif [ -e $G ]; then echo "file:$(sha256sum < $G | cut -c1-12)"; else echo none; fi; }
dpkg -r solis-system > /run/dp1.log 2>&1; echo R_RC=$? R_GEN=$(st)
dpkg -i /root/rev25/solis-system.deb > /run/dp2.log 2>&1; echo I_RC=$? I_GEN=$(st)
rm -f $G; ln -s /dev/null $G
dpkg -r solis-system > /run/dp3.log 2>&1; echo N_RC=$? N_GEN=$(st)
dpkg -i /root/rev25/solis-system.deb > /run/dp4.log 2>&1; echo N2_RC=$? N2_GEN=$(st)
rm -f $G; printf '#!/bin/sh\nexit 0\n' > $G; chmod 755 $G
echo A_GEN=$(st)
dpkg -i /root/rev25/solis-system.deb > /run/dp5.log 2>&1; echo A2_RC=$? A2_GEN=$(st)
dpkg --purge solis-system > /run/dp6.log 2>&1; echo P_RC=$? P_GEN=$(st)
rm -f $G
dpkg -i /root/rev25/solis-system.deb > /run/dp7.log 2>&1; echo F_RC=$? F_GEN=$(st)
"""

INSTALL25 = ("dpkg -i /root/rev25/solis-boot-tools.deb /root/rev25/solis-system.deb > /run/dpkg25.log 2>&1; echo rc=$?; "
             "dpkg -i /root/rev25/linux-image.deb > /run/dpkgk.log 2>&1; echo krc=$?; "
             "cmp -s -n $(stat -c %s /var/lib/solis/pending-boot/candidate.img) /var/lib/solis/pending-boot/candidate.img /dev/mmcblk0p25 "
             "&& echo staged=boot-slot || echo staged=other; "
             "grep -e '^VARIANT=' -e '^BOOT_BUNDLE_ID=' /var/lib/solis/pending-boot/candidate.meta | tr '\\n' ' '")


def fixture_refusal():
    """A group with a replaced file, a missing row, an empty manifest or a
    duplicate row is refused; the complete committed one is taken."""
    with tempfile.TemporaryDirectory(dir=WORK) as td:
        d = Path(td)
        for n in ("a", "b"):
            (d / n).write_text(n)
        mf = d / "fixture-t.manifest"
        good = "".join(f"{n} {file_id(d / n)}\n" for n in ("a", "b"))
        mf.write_text(good)
        with fixture_group("t", d, expected=("a", "b")) as f:
            taken = sorted(f) == ["a", "b"] and f["a"] == d / "a" and f["b"] == d / "b"
        if not taken:
            return False

        def refused(text, needle):
            mf.write_text(text)
            try:
                with fixture_group("t", d, expected=("a", "b")):
                    return False
            except RuntimeError as e:
                return needle in str(e)

        if not refused("", "expected ['a', 'b']"):
            return False
        if not refused(f"a {file_id(d / 'a')}\n", "expected ['a', 'b']"):
            return False
        if not refused(f"a {file_id(d / 'a')}\na {file_id(d / 'a')}\n", "duplicate manifest entry"):
            return False
        (d / "b.new").write_text("B")
        os.replace(d / "b.new", d / "b")
        return refused(good, "b is not the file of the committed generation")


def d12(check):
    check("D12: (a fixture group with a replaced, missing, empty or duplicate manifest entry is refused, the complete committed one taken)", fixture_refusal())
    with fixture_group("d12") as fg:
        img = work_copy(fg["emmc-ready.img"], "d12")
        img_b = work_copy(fg["emmc-readybad.img"], "d12b")
        img_c = work_copy(fg["emmc-readyref.img"], "d12c")
        rd = fixture_copy(fg["ready-ramdisk.cpio.gz"], "d12")
        split = fixture_copy(fg["split-ramdisk.cpio.gz"], "d12")
    try:
        d12_run(check, img, img_b, img_c, rd, split)
    finally:
        rd.unlink(missing_ok=True)
        split.unlink(missing_ok=True)


def d12_run(check, img, img_b, img_c, rd, split):
    print("== direct D12: the cutover gate: 1.0-solis24 upgraded to this build, the packaged candidate booted from the boot slot", flush=True)
    pristine = outside_userdata(img)
    m, ok = boot(check, img, "direct-12a", mode="loop", initrd=rd, qemu_args=("-dtb", str(virt_dtb("normal"))))
    try:
        if ok:
            m.sh("touch /run/stay-up; systemctl is-system-running --wait", 300)
            rc, o = m.sh("solis-cutover-check; echo rc=$?", 180)
            check("D12: before any package: not ready (packages, solis-grow-root and a candidate missing); this boot recorded, normal mode",
                  "rc=1" in o and "FAIL  solis-boot-tools is not installed" in o and "FAIL  solis-system is not installed" in o
                  and "FAIL  solis-grow-root missing" in o and "FAIL  no staged candidate" in o
                  and "ok    this boot went through the dual-mode stage 3 in loop mode" in o
                  and "ok    booted in normal mode (from the boot slot)" in o, o)
            rc, o = m.sh("dpkg -i /root/rev24/solis-boot-tools.deb /root/rev24/solis-system.deb > /run/dpkg24.log 2>&1; echo rc=$?; "
                         "dpkg-query -W -f '${Version} ' solis-boot-tools solis-system; echo; solis-cutover-check; echo gate=$?", 600)
            check("D12: the published 1.0-solis24 packages installed: still not ready (both older than 1.0-solis25)",
                  "rc=0" in o and "1.0-solis24 1.0-solis24" in o and "gate=1" in o
                  and "FAIL  solis-boot-tools 1.0-solis24 is older than 1.0-solis25" in o
                  and "FAIL  solis-system 1.0-solis24 is older than 1.0-solis25" in o, o)
            rc, o = m.sh(INSTALL25 + "; echo; dpkg-query -W -f '${Version} ' solis-boot-tools solis-system; echo; "
                         "readlink /etc/systemd/system-generators/systemd-gpt-auto-generator", 900)
            check("D12: upgraded to this build by dpkg -i, then the kernel package: its postinst hook packs the candidate (variant "
                  "debian_wifi), byte for byte the image in the boot slot (made on the host); postinst masks the generator in /etc",
                  "rc=0" in o and "krc=0" in o and "staged=boot-slot" in o and "VARIANT=debian_wifi" in o
                  and "1.0-solis25 1.0-solis25" in o and "/usr/share/solis-system/gpt-auto-generator.mask" in o, o)
            rc, o = m.sh("solis-cutover-check; echo rc=$?", 180)
            check("D12: solis-cutover-check: ready (loop root on userdata, the measured stage 3 of this boot, normal mode, both packages "
                  "intact, the mask for this boot and on disk, solis-grow-root, the packaged candidate with the installed kernel, in the boot "
                  "slot and in recovery)",
                  "rc=0" in o and "ready: power off" in o and "FAIL" not in o and "ok    / is /dev/loop0, the image /run/initramfs/backing/debian.img on userdata" in o
                  and "is the dual-mode stage 3 this boot runs, with linux-image-" in o and "ok    the recovery slot mmcblk0p2 holds the candidate as well" in o, o)
            rc, o = m.script(GATE_NEG, 900)
            v = dict(re.findall(r"^([A-Z0-9]+)=(\S+)$", o, re.M))

            def refused(k, why):
                parts = v.get(k, "").split(":", 2)
                return len(parts) == 3 and parts[0] == "1" and why in parts[2]
            check("D12: an empty candidate is refused", refused("EMPTY", "is_0_bytes"), o)
            check("D12: a symlinked candidate is refused", refused("SYMLINK", "is_not_a_regular_file"), o)
            check("D12: a FIFO as the candidate is refused without blocking", refused("FIFO", "is_not_a_regular_file"), o)
            check("D12: a valid candidate the boot slot does not hold is refused", refused("PADFLIP", "the_boot_slot_mmcblk0p25_does_not_hold"), o)
            check("D12: a corrupt candidate is refused", refused("CORRUPT", "is_not_a_valid_LK_boot_image"), o)
            check("D12: a candidate with another kernel's notes is refused", refused("NOTES", "is_for_another_kernel_(notes"), o)
            check("D12: another kernel declaring this one's notes, same base, consistent bundle: refused by its kernel bytes",
                  refused("KERNEL", "is_not_the_one_of_linux-image-"), o)
            check("D12: a third archive after the bundle is refused (3 archives)", refused("OVERLAY", "3_archives"), o)
            check("D12: a bundle with another variant (and so a stale boot bundle identity) is refused", refused("VARIANT", "is_not_this_image's"), o)
            check("D12: a boot record of another unpacked tree (a stale boot) is refused", refused("STALE", "this_boot's_unpacked_initramfs"), o)
            check("D12: a /run override that re-enables the generator is refused", refused("RUNGEN", "for_this_boot"), o)
            check("D12: an executable generator in /etc (on disk) is refused even with stage 3's /run mask", refused("ETCGEN", "on_disk"), o)
            check("D12: a changed file of solis-boot-tools (dpkg --verify) is refused", refused("DPKGV", "dpkg_--verify"), o)
            check("D12: a base split into two gzip members (the first ending inside its first header) is refused, though it unpacks "
                  "to the candidate's tree", refused("SPLIT", "3_gzip_members_holding_2_archives"), o)
            check("D12: (dpkg --verify says nothing about a file whose md5sums record is gone, changed or not)",
                  v.get("DVQUIET") == "0:0" and v.get("DVQUIET2") == "0:0", o)
            check("D12: solis-grow-root without its md5sums record is refused",
                  refused("NOSUMGROW", "md5sums_has_no_single_record_of_/usr/local/sbin/solis-grow-root"), o)
            check("D12: a changed reference list without its md5sums record (which would let it allow any recovery image) is refused",
                  refused("NOSUMREF", "md5sums_has_no_single_record_of_/usr/lib/solis-boot/reference-images.sha256"), o)
            check("D12: a dpkg --verify that fails (I/O error, exit 2) is refused", refused("DPKGFAIL", "dpkg_--verify_solis-boot-tools_fails"), o)
            check("D12: ... and with everything restored: ready again", v.get("AGAIN", "").startswith("0:0:"), o)
            rc, o = m.script(DPKG_CYCLE, 900)
            v = dict(re.findall(r"(\w+)=(\S+)", o))
            own = "link:/usr/share/solis-system/gpt-auto-generator.mask"
            check("D12: dpkg -r solis-system removes the mask it made; dpkg -i makes it again",
                  v.get("R_RC") == "0" and v.get("R_GEN") == "none" and v.get("I_RC") == "0" and v.get("I_GEN") == own, o)
            check("D12: the administrator's own /dev/null mask put in its place survives dpkg -r and -i",
                  v.get("N_RC") == "0" and v.get("N_GEN") == "link:/dev/null" and v.get("N2_RC") == "0" and v.get("N2_GEN") == "link:/dev/null", o)
            check("D12: an administrator's file at the mask path survives dpkg -i and dpkg --purge untouched; a fresh dpkg -i masks again",
                  v.get("A_GEN", "").startswith("file:") and v.get("A2_RC") == "0" and v.get("A2_GEN") == v.get("A_GEN")
                  and v.get("P_RC") == "0" and v.get("P_GEN") == v.get("A_GEN") and v.get("F_RC") == "0" and v.get("F_GEN") == own, o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D12 poweroff", "poweroff", mode="loop")
    finally:
        m.kill()
    check("D12: nothing outside userdata changed on the card", outside_userdata(img) == pristine)

    print("== direct D12s: the emulator's kernel and the candidate's ramdisk split inside its first header", flush=True)
    m = Machine(img, "direct-12s", initrd=split)
    try:
        got = m.expect(r"Initramfs unpacking failed: junk at the end of compressed archive", 120)
        check("D12s: Linux stops unpacking it where its first gzip member ends: 'junk at the end of compressed archive'",
              got is not None, m.all[-1500:])
    finally:
        m.kill()

    print("== direct D12b: no boot mode, another image in the boot slot, a recovery slot that is not Solis", flush=True)
    img = img_b
    m, ok = boot(check, img, "direct-12b", mode="loop", initrd=rd)
    try:
        if ok:
            m.sh("touch /run/stay-up; systemctl is-system-running --wait", 300)
            rc, o = m.sh(INSTALL25 + "; echo; solis-cutover-check; echo gate=$?", 900)
            check("D12b: not ready: LK reported no boot mode, the boot slot holds another image, the recovery slot is not Solis",
                  "rc=0" in o and "krc=0" in o and "gate=1" in o and "FAIL  LK reported no boot mode" in o
                  and "FAIL  the boot slot mmcblk0p25 does not hold" in o
                  and "FAIL  the recovery slot mmcblk0p2 holds no valid Solis boot image" in o
                  and "ok    the candidate (" in o, o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D12b poweroff", "poweroff", mode="loop")
    finally:
        m.kill()

    print("== direct D12c: the recovery slot holds a reference image of this release", flush=True)
    img = img_c
    m, ok = boot(check, img, "direct-12c", mode="loop", initrd=rd, qemu_args=("-dtb", str(virt_dtb("normal"))))
    try:
        if ok:
            m.sh("touch /run/stay-up; systemctl is-system-running --wait", 300)
            rc, o = m.sh(INSTALL25 + "; echo; solis-cutover-check; echo gate=$?", 900)
            check("D12c: ready with boot_mainline7_stage2.img (rescue) in recovery: a reference image of this release, checked like the candidate",
                  "gate=0" in o and "ok    the recovery slot mmcblk0p2 holds boot_mainline7_stage2.img of this release's reference build (rescue" in o, o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D12c poweroff", "poweroff", mode="loop")
    finally:
        m.kill()


# ---------------------------------------------------------------------- D13
STATE13 = r"""
touch /run/stay-up
fro() { cat /sys/block/mmcblk0/force_ro; }
holds() { ls /run/solis-debian.hold 2>/dev/null | wc -l; }
lib() { . /etc/solis/debian-lib; DEB_LOG=/run/t13.log; DEB_DISABLE_FLAG=.not-this-flag; deb_budget_set 300; }
rm -f /run/stay-up
cp /etc/solis.conf /run/solis.conf.save
up=$(cut -d. -f1 /proc/uptime)
sed -i "s/^HARD_DEADLINE_SECS=.*/HARD_DEADLINE_SECS=$((up + 35))/" /etc/solis.conf
solis-debian attach > /run/dl.out 2>&1; echo S5RC=$?
cp /run/solis.conf.save /etc/solis.conf
echo S5WHY=$(grep -c 'too little time left' /run/dl.out) S5FRO=$(fro) S5HOLDS=$(holds)
up=$(cut -d. -f1 /proc/uptime)
sed -i "s/^HARD_DEADLINE_SECS=.*/HARD_DEADLINE_SECS=$((up + 100))/" /etc/solis.conf
solis-debian attach > /run/dl2.out 2>&1; echo S5BRC=$?
cp /run/solis.conf.save /etc/solis.conf
touch /run/stay-up
echo S5CAP=$(sed -n 's/^time budget \([0-9]*\)s: the rescue system reboots.*/\1/p' /run/dl2.out | head -n 1) S5BFRO=$(fro)

lib
if deb_part_check > /dev/null 2>&1 && deb_inspect > /dev/null 2>&1 && deb_unlock > /dev/null 2>&1; then echo S1=unlocked; else echo S1=failed; fi
echo S1HOLD=$(cut -d= -f1 /run/solis-debian.hold)
mkdir /run/solis-debian.state.new
deb_attach > /dev/null 2>&1; echo S1ATTACH=$?
echo S1WHY=$(echo "$DEB_REASON" | tr ' ' _)
echo S1MNT=$(grep -c ' /mnt/newroot ' /proc/mounts)
deb_detach > /dev/null 2>&1; echo S1DETACH=$?
echo S1FRO=$(fro) S1HOLDS=$(holds)
rmdir /run/solis-debian.state.new

lib
if deb_part_check > /dev/null 2>&1 && deb_inspect > /dev/null 2>&1 && deb_unlock > /dev/null 2>&1 && deb_attach > /dev/null 2>&1; then echo S2=attached; else echo S2=failed; fi
echo S2MNT=$(grep -c ' /mnt/newroot ' /proc/mounts)
rm -f /run/solis-debian.state
solis-debian detach > /run/d13.out 2>&1; echo S2DETACH=$?
echo S2MNT2=$(grep -c ' /mnt/newroot ' /proc/mounts) S2FRO=$(fro) S2HOLDS=$(holds)

cat > /usr/local/bin/e2fsck <<'EOF'
#!/bin/sh
echo "solis-init: debian: TEST: slow e2fsck" > /dev/kmsg
: > /run/e2fsck.started
sleep "${E2SLEEP:-20}"
/sbin/e2fsck "$@"
r=$?
: > /run/e2fsck.done
exit $r
EOF
chmod 755 /usr/local/bin/e2fsck
solis-debian repair > /run/rep.out 2>&1 &
p=$!
n=0; until grep -q '^pid=' /run/solis-debian.hold 2>/dev/null || [ $n -ge 150 ]; do sleep 0.2; n=$((n + 1)); done
echo S3TAG=$(cut -d' ' -f1 /run/solis-debian.hold | cut -d= -f2 | cut -d: -f1) S3PID=$p
sleep 3
kill -9 $p
n=0; until [ ! -e /run/solis-debian.hold ] || [ $n -ge 300 ]; do sleep 1; n=$((n + 1)); done
echo S3GONE=$([ -e /run/solis-debian.hold ] && echo no || echo yes) S3FRO=$(fro) S3RW=$(for b in /sys/class/block/mmcblk*; do [ -e $b/ro ] && [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | wc -w)
echo S3LOG=$(dmesg | grep -c 'stale hold from dead pid') S3STATE0=$(ls /run/solis-debian.state 2>/dev/null | wc -l)
solis-debian detach > /dev/null 2>&1; echo S3DETACH=$? S3STATE=$(ls /run/solis-debian.state 2>/dev/null | wc -l)

lib
if deb_part_check > /dev/null 2>&1 && deb_inspect > /dev/null 2>&1 && deb_unlock > /dev/null 2>&1 && deb_attach > /dev/null 2>&1 &&
	deb_hold_session > /dev/null 2>&1; then echo S8=attached; else echo S8=failed; fi
(cd /mnt/newroot/root && exec sleep 600) < /dev/null > /dev/null 2>&1 &
h=$!
n=0; while [ "$(readlink /proc/$h/cwd)" != /mnt/newroot/root ] && [ $n -lt 50 ]; do sleep 0.1; n=$((n + 1)); done
umount -l /mnt/newroot
echo S8MNT=$(grep -c ' /mnt/newroot ' /proc/mounts) S8ANY=$(grep -c '^/dev/mmcblk' /proc/mounts)
( exec 9>> /run/solis-hold.lock; flock 9; echo "pid=99999:start=1 mmcblk0 mmcblk0p33" > /run/hold.t && mv -f /run/hold.t /run/solis-debian.hold )
sleep 8
echo S8FRO=$(fro) S8HOLDS=$(holds) S8STATE=$(ls /run/solis-debian.state 2>/dev/null | wc -l) S8LOG=$(dmesg | grep -c 'mmcblk0 still held by something')
kill $h
wait $h 2>/dev/null
n=0; until [ ! -e /run/solis-debian.hold ] || [ $n -ge 30 ]; do sleep 1; n=$((n + 1)); done
echo S8GONE=$([ -e /run/solis-debian.hold ] && echo no || echo yes) S8FRO2=$(fro) S8STATE2=$(ls /run/solis-debian.state 2>/dev/null | wc -l) S8RW=$(for b in /sys/class/block/mmcblk*; do [ -e $b/ro ] && [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | wc -w)

touch /run/stay-up
cp /etc/solis.conf /run/solis.conf.save
up=$(cut -d. -f1 /proc/uptime)
dl=$((up + 24))
sed -i "s/^HARD_DEADLINE_SECS=.*/HARD_DEADLINE_SECS=$dl/" /etc/solis.conf
kill $(cat /run/solis-monitor.pid)
sleep 4
rm -f /run/e2fsck.started /run/e2fsck.done
E2SLEEP=50 solis-debian repair > /run/rep9.out 2>&1 &
p=$!
n=0; until [ -e /run/e2fsck.started ] || [ $n -ge 300 ]; do sleep 0.1; n=$((n + 1)); done
echo S9STARTED=$([ -e /run/e2fsck.started ] && echo yes || echo no) S9LOG=$(grep -c "lease keeps the reboot deadline off until it and all it started end" /run/rep9.out)
rm -f /run/stay-up
kill -9 $p
wait $p 2>/dev/null
n=0; while [ "$(cut -d. -f1 /proc/uptime)" -le $((dl + 6)) ] && [ $n -lt 90 ]; do sleep 1; n=$((n + 1)); done
echo S9PAST=$([ "$(cut -d. -f1 /proc/uptime)" -gt "$dl" ] && echo yes || echo no) S9PARENT=$(kill -0 $p 2>/dev/null && echo alive || echo dead) S9CHECKER=$([ -e /run/e2fsck.started ] && [ ! -e /run/e2fsck.done ] && echo running || echo gone)
. /etc/solis/functions
if stay_up; then echo S9LEASED=yes; else echo S9LEASED=no; fi
touch /run/stay-up
n=0; until [ -e /run/e2fsck.done ] || [ $n -ge 120 ]; do sleep 1; n=$((n + 1)); done
sleep 1
rm -f /run/stay-up
if stay_up; then echo S9AFTER=up; else echo S9AFTER=down; fi
touch /run/stay-up
cp /run/solis.conf.save /etc/solis.conf
kill $(cat /run/solis-monitor.pid)
n=0; until [ ! -e /run/solis-debian.hold ] || [ $n -ge 60 ]; do sleep 1; n=$((n + 1)); done
echo S9HOLDGONE=$([ -e /run/solis-debian.hold ] && echo no || echo yes) S9FRO=$(fro)
rm -f /usr/local/bin/e2fsck
solis-debian detach > /dev/null 2>&1

lib
if deb_part_check > /dev/null 2>&1 && deb_inspect > /dev/null 2>&1 && deb_unlock > /dev/null 2>&1; then echo S10=unlocked; else echo S10=failed; fi
mv /usr/local/bin/solis-guard /run/solis-guard.real
cat > /usr/local/bin/solis-guard <<'EOF'
#!/bin/sh
if [ "$1" = relock ]; then echo call >> /run/relock.calls; sleep 25; fi
exec /run/solis-guard.real "$@"
EOF
chmod 755 /usr/local/bin/solis-guard
rm -f /run/relock.calls
( exec 9>> /run/solis-hold.lock; flock 9; echo "pid=99998:start=1 mmcblk0 mmcblk0p33" > /run/hold.t && mv -f /run/hold.t /run/solis-debian.hold )
n=0; until [ -s /run/relock.calls ] || [ $n -ge 100 ]; do sleep 0.2; n=$((n + 1)); done
hb0=$(cut -d' ' -f1 /run/solis-monitor.hb)
sleep 12
hb1=$(cut -d' ' -f1 /run/solis-monitor.hb)
echo S10STALLED=$([ -s /run/relock.calls ] && echo yes || echo no) S10BEATS=$((hb1 - hb0)) S10PET=$(cut -d' ' -f4 /run/solis-monitor.hb) S10HOLDS=$(holds) S10FRO0=$(fro)
n=0; until [ ! -e /run/solis-debian.hold ] || [ $n -ge 60 ]; do sleep 1; n=$((n + 1)); done
echo S10GONE=$([ -e /run/solis-debian.hold ] && echo no || echo yes) S10FRO=$(fro) S10CALLS=$(wc -l < /run/relock.calls) S10LOG=$(dmesg | grep -c 'stale hold from dead pid 99998: relocked all mmcblk nodes') S10RW=$(for b in /sys/class/block/mmcblk*; do [ -e $b/ro ] && [ $(cat $b/ro) = 0 ] && echo ${b##*/}; done | wc -w)
mv /run/solis-guard.real /usr/local/bin/solis-guard
rm -f /run/relock.calls
: > /run/solis-stay-up.lease
rm -f /run/stay-up
. /etc/solis/functions
if stay_up; then echo S9DEAD=up; else echo S9DEAD=down; fi
touch /run/stay-up

lib
rm -rf /run/initramfs; mkdir -p /run/initramfs/etc/shutdown.env
deb_shutdown_env > /dev/null 2>&1; echo S4ENV=$?
rm -rf /run/initramfs


lib
deb_part_check > /dev/null 2>&1
DEB_INV="$DEB_INV
an entry that is not there"
deb_unlock > /dev/null 2>&1; echo S6RC=$? S6WHY=$(echo "$DEB_REASON" | tr ' ' _) S6FRO=$(fro) S6HOLDS=$(holds)
maj=$(cut -d: -f1 /sys/class/block/mmcblk0p20/dev); min=$(cut -d: -f2 /sys/class/block/mmcblk0p21/dev)
mv /dev/mmcblk0p20 /run/p20.node && mknod /dev/mmcblk0p20 b "$maj" "$min"
lib
deb_part_check > /dev/null 2>&1; echo S7RC=$? S7WHY=$(echo "$DEB_REASON" | tr ' ' _)
rm -f /dev/mmcblk0p20; mv /run/p20.node /dev/mmcblk0p20
lib
deb_part_check > /dev/null 2>&1; echo S7OK=$?
"""


DEADLINE11 = r"""
touch /run/stay-up
cat > /usr/local/bin/e2fsck <<'EOF'
#!/bin/sh
: > /run/e2fsck.started
sleep "${E2SLEEP:-20}"
/sbin/e2fsck "$@"
r=$?
: > /run/e2fsck.done
exit $r
EOF
chmod 755 /usr/local/bin/e2fsck
mv /usr/local/bin/solis-guard /run/solis-guard.real
cat > /usr/local/bin/solis-guard <<'EOF'
#!/bin/sh
[ "$1" = relock ] && sleep 12
exec /run/solis-guard.real "$@"
EOF
chmod 755 /usr/local/bin/solis-guard
up=$(cut -d. -f1 /proc/uptime)
dl=$((up + 30))
sed -i "s/^HARD_DEADLINE_SECS=.*/HARD_DEADLINE_SECS=$dl/" /etc/solis.conf
kill $(cat /run/solis-monitor.pid)
sleep 4
rm -f /run/e2fsck.started /run/e2fsck.done /run/solis-deadline-cleanup
E2SLEEP=45 solis-debian repair > /run/rep11.out 2>&1 < /dev/null &
p=$!
n=0; until [ -e /run/e2fsck.started ] || [ $n -ge 300 ]; do sleep 0.1; n=$((n + 1)); done
rm -f /run/stay-up
kill -9 $p
echo S11PID=$p S11DL=$dl S11STARTED=$([ -e /run/e2fsck.started ] && echo yes || echo no) S11HOLD=$(cut -d' ' -f1 /run/solis-debian.hold | cut -d: -f1)
"""


MARKER12 = r"""
touch /run/stay-up
mv /usr/local/bin/solis-guard /run/solis-guard.real
cat > /usr/local/bin/solis-guard <<'EOF'
#!/bin/sh
[ "$1" = relock ] && exit 4
exec /run/solis-guard.real "$@"
EOF
chmod 755 /usr/local/bin/solis-guard
mkdir /run/solis-deadline-cleanup.tmp
( exec 9>> /run/solis-hold.lock; flock 9; echo "pid=99997:start=1 mmcblk0 mmcblk0p33" > /run/hold.t && mv -f /run/hold.t /run/solis-debian.hold )
up=$(cut -d. -f1 /proc/uptime)
dl=$((up + 20))
sed -i "s/^HARD_DEADLINE_SECS=.*/HARD_DEADLINE_SECS=$dl/" /etc/solis.conf
kill $(cat /run/solis-monitor.pid)
sleep 4
rm -f /run/stay-up
echo S12DL=$dl
"""


def d13(check):
    print("== direct D13: rescue system: records, ownership of the hold, the shutdown environment, deadlines, the inventory", flush=True)
    img = work_copy("directoff", "d13")
    pristine = outside_userdata(img)
    m = Machine(img, "direct-13")
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 240)
        check("(D13: /.disable-debian: the rescue system starts)", got is not None and ".disable-debian" in got.group(1))
        if not check("D13: rescue shell on ttyS0", m.rescue_shell()):
            return
        rc, o = m.rscript(STATE13, 1500)
        v = dict(re.findall(r"(S\w+)=(\S+)", o))
        check("D13: while working on the partition, the hold names its owner (pid=...:start=...)", v.get("S1") == "unlocked" and v.get("S1HOLD") == "pid", o)
        check("D13: a mount whose record cannot be written is not made; the clean-up then relocks (its own notes may fail)",
              v.get("S1ATTACH") == "1" and "cannot_write_/run/solis-debian.state" in v.get("S1WHY", "") and v.get("S1MNT") == "0"
              and v.get("S1DETACH") == "0" and v.get("S1FRO") == "1" and v.get("S1HOLDS") == "0", o)
        check("D13: a detach without any record still finds the mounted root, unmounts it and relocks",
              v.get("S2") == "attached" and v.get("S2MNT") == "1" and v.get("S2DETACH") == "0"
              and v.get("S2MNT2") == "0" and v.get("S2FRO") == "1" and v.get("S2HOLDS") == "0", o)
        check("D13: a killed solis-debian repair: its hold names it; once its e2fsck is done the monitor relocks everything "
              "under an exclusive claim on mmcblk0 and drops the hold and the stage 3 state",
              v.get("S3TAG") == v.get("S3PID") and v.get("S3GONE") == "yes" and v.get("S3FRO") == "1" and v.get("S3RW") == "0"
              and v.get("S3LOG", "0") != "0" and v.get("S3STATE0") == "0", o)
        check("D13: ... and solis-debian detach then has nothing left to do",
              v.get("S3DETACH") == "0" and v.get("S3STATE") == "0", o)
        check("D13: a dead owner's hold while the root, lazily unmounted, is still in use (invisible in the mount table): "
              "the monitor's exclusive claim is refused, force_ro stays 0, hold and state are kept",
              v.get("S8") == "attached" and v.get("S8MNT") == "0" and v.get("S8ANY") == "0" and v.get("S8FRO") == "0"
              and v.get("S8HOLDS") == "1" and v.get("S8STATE") == "1" and v.get("S8LOG", "0") != "0", o)
        check("D13: ... once the last user is gone, the monitor relocks every node and removes hold and state",
              v.get("S8GONE") == "yes" and v.get("S8FRO2") == "1" and v.get("S8STATE2") == "0" and v.get("S8RW") == "0", o)
        check("D13: a repair started with /run/stay-up takes a lease its e2fsck inherits: with /run/stay-up removed, the repair "
              "killed (-9) and the monitor's deadline passed while that e2fsck still runs, the monitor does not reboot",
              v.get("S9STARTED") == "yes" and v.get("S9LOG", "0") != "0" and v.get("S9PAST") == "yes" and v.get("S9PARENT") == "dead"
              and v.get("S9CHECKER") == "running" and v.get("S9LEASED") == "yes", o)
        check("D13: ... once that e2fsck has ended the lease is gone (the deadline applies again); the dead parent's hold is then relocked",
              v.get("S9AFTER") == "down" and v.get("S9HOLDGONE") == "yes" and v.get("S9FRO") == "1", o)
        check("D13: a lease file nobody holds a lock on keeps nothing up", v.get("S9DEAD") == "down", o)
        check("D13: a dead owner's relock that stalls (25 s in solis-guard relock) runs in a worker of its own: the monitor's "
              "heartbeat goes on and the watchdog is serviced meanwhile; one worker, then hold removed and all read-only",
              v.get("S10") == "unlocked" and v.get("S10STALLED") == "yes" and int(v.get("S10BEATS", "0")) >= 4
              and v.get("S10PET") == "0" and v.get("S10HOLDS") == "1" and v.get("S10GONE") == "yes" and v.get("S10FRO") == "1"
              and v.get("S10CALLS") == "1" and v.get("S10LOG") == "1" and v.get("S10RW") == "0", o)
        check("D13: the shutdown environment refuses to be half made (shutdown.env cannot be written)", v.get("S4ENV") == "1", o)
        check("D13: attach refused 35 s before the rescue reboot deadline, before anything is unlocked",
              v.get("S5RC") == "1" and v.get("S5WHY") == "1" and v.get("S5FRO") == "1" and v.get("S5HOLDS") == "0", o)
        check("D13: 100 s before it, the budget is capped to what is left less 30 s for the clean-up",
              v.get("S5CAP", "").isdigit() and 55 <= int(v["S5CAP"]) <= 70 and v.get("S5BFRO") == "1", o)
        check("D13: a partition inventory that differs from the one checked: not unlocked",
              v.get("S6RC") == "1" and "changed_since_they_were_checked" in v.get("S6WHY", "") and v.get("S6FRO") == "1" and v.get("S6HOLDS") == "0", o)
        check("D13: a partition node that is another partition's device: refused; the real node accepted again",
              v.get("S7RC") == "1" and re.search(r"/dev/mmcblk0p20_is_device_\d+:\d+,_the_kernel's_mmcblk0p20_is_\d+:\d+", v.get("S7WHY", ""))
              and v.get("S7OK") == "0", o)
        m.con.buf = ""
        rc, o = m.rscript(DEADLINE11, 120)
        v = dict(re.findall(r"(S11\w*)=(\S+)", o))
        pid = v.get("S11PID", "none")
        check("D13: (a repair started with /run/stay-up, its e2fsck running; /run/stay-up removed for good, the repair killed)",
              v.get("S11STARTED") == "yes" and v.get("S11HOLD") == f"pid={pid}", o)
        g1 = m.expect(r"hard deadline \(\d+s\) reached while a dead owner's hold waits for its relock: finishing that first", 300)
        g2 = g1 and m.expect(rf"stale hold from dead pid {pid}: relocked all mmcblk nodes under an exclusive claim on mmcblk0", 150)
        g3 = g2 and m.expect(r"the dead owner's hold was relocked \(all mmcblk nodes read-only, hold and state removed\) before the deadline reboot", 60)
        g4 = g3 and m.expect(r"hard deadline \(\d+s\) reached without /run/stay-up: rebooting", 30)
        check("D13: the deadline passed while the killed repair's e2fsck held the lease; when that e2fsck ends, the monitor, "
              "its relock of the dead owner's hold still running (12 s in solis-guard relock), puts the reboot off until that "
              "relock is done (all read-only, hold and state removed), and only then reboots",
              bool(g1 and g2 and g3 and g4) and m.wait_exit(90), f"{bool(g1)} {bool(g2)} {bool(g3)} {bool(g4)}")
    finally:
        m.kill()

    m = Machine(img, "direct-13b")
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 240)
        if check("(D13b: rescue shell)", got is not None and m.rescue_shell()):
            m.con.buf = ""
            rc, o = m.rscript(MARKER12, 120)
            dl = dict(re.findall(r"(S12\w*)=(\S+)", o)).get("S12DL", "x")
            w = m.expect(rf"WARNING: hard deadline \({dl}s\) reached while a dead owner's hold waits for its relock, but its start cannot be recorded", 120)
            r = w and m.expect(rf"\[\s*(\d+)\.\d+\] solis-init: monitor\[\d+\]: hard deadline \({dl}s\) reached without /run/stay-up: rebooting", 30)
            check("D13b: the relock keeps failing and the start of its grace cannot be recorded: no grace, the reboot comes at the "
                  "deadline", bool(w and r) and int(r.group(1)) - int(dl) <= 10 and m.wait_exit(90),
                  f"{bool(w)} {r.group(0) if r else None}")
    finally:
        m.kill()
    check("D13: nothing outside userdata changed on the card", outside_userdata(img) == pristine)


# ----------------------------------------------------------------------- D7
def d7(check):
    from test_rev21 import BOOT_START, REC_SIZE, REC_START, _run_rescue_flash_boot, _section, _sha, _sha_card_except, _write_sectors
    orig_boot = (K7 / "boot_mainline7.img").read_bytes()
    good = (K7 / "boot_mainline7_stage2.img").read_bytes()
    b_sha, b_len, g_sha, g_len = _sha(orig_boot), len(orig_boot), _sha(good), len(good)

    print("== direct D7: solis-flash with an ext4 on userdata (fresh rescue boot)", flush=True)
    card = work_copy("directoff", "d7-flash")
    patch_para_realistic(card, b"")
    _write_sectors(card, BOOT_START, orig_boot)
    ud_before = sha_region(card, UD_START, UD_SIZE)
    rest_before = _sha_card_except(card, [(REC_START, REC_SIZE)])
    text, done = _run_rescue_flash_boot(check, card, "D7", f"""
m S1; $F status {g_sha} {g_len}; st $?
m S2; $F write-recovery /t/good.bin {g_sha} {g_len} {b_sha} {b_len}; st $?
""", extra_files={"t/good.bin": ("mode", 0o644, good)})
    check("D7: rescue system (/.disable-debian on the ext4) ran solis-flash to completion", done and "@@ END" in text)
    check("D7: status: locked, refused=0, nothing mounted from the ext4 userdata",
          all(x in _section(text, "S1") for x in ("FORCE_RO=1", "WRITE_WINDOW=none", "WRITE_WINDOW_REFUSED=0", "rc=0")), _section(text, "S1")[-400:])
    check("D7: write-recovery writes, reads back and relocks next to an ext4 userdata",
          all(x in _section(text, "S2") for x in (f"READBACK_SHA256={g_sha}", "RESULT=ok", "LOCKED=yes", "rc=0", "ref=0")), _section(text, "S2")[-400:])
    check("D7: on the card: recovery holds the new image", read_sectors(card, REC_START, g_len // 512) == good)
    check("D7: everything but recovery unchanged, the ext4 userdata bit for bit",
          sha_region(card, UD_START, UD_SIZE) == ud_before and _sha_card_except(card, [(REC_START, REC_SIZE)]) == rest_before)

    print("== direct D7b: solis-flash refused while userdata is attached", flush=True)
    card = work_copy("direct", "d7b-flash")
    patch_para_realistic(card, b"")
    _write_sectors(card, BOOT_START, orig_boot)
    rec_before = read_sectors(card, REC_START, REC_SIZE)
    text, done = _run_rescue_flash_boot(check, card, "D7b", f"""
sed -i 's/^DEB_LABEL=.*/DEB_LABEL=solis-debian/' /etc/solis-debian.conf
m A1; solis-debian attach > /run/a.out 2>&1; st $?
m A2; $F write-recovery /t/good.bin {g_sha} {g_len} {b_sha} {b_len}; st $?
m A3; solis-debian detach > /run/d.out 2>&1; st $?
""", extra_files={"t/good.bin": ("mode", 0o644, good),
                  "etc/solis-debian.conf": ("mode", 0o644, conf_with(DEB_LABEL="not-this-label"))})
    check("D7b: ran to completion; attach declared userdata's window", done and "@@ END" in text and "rc=0" in _section(text, "A1")
          and f"ww={UD_START}_{UD_SIZE}" in _section(text, "A1"), _section(text, "A1")[-300:])
    check("D7b: write-recovery is refused while userdata is attached (nothing declared or written)",
          "rc=1" in _section(text, "A2") and f"ww={UD_START}_{UD_SIZE}" in _section(text, "A2"), _section(text, "A2")[-500:])
    check("D7b: detach relocks afterwards", "rc=0" in _section(text, "A3") and "fro=1" in _section(text, "A3"), _section(text, "A3")[-300:])
    check("D7b: on the card: recovery untouched", read_sectors(card, REC_START, REC_SIZE) == rec_before)


# ----------------------------------------------------------------------- D8
def d8(check):
    for v, mode in (("directtrap", "direct"), ("traploop", "loop")):
        print(f"== direct D8: {v}: image code is never run before the handover", flush=True)
        img = work_copy(v, f"d8-{v}")
        m = Machine(img, f"direct-{v}")
        try:
            got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 300)
            check(f"D8 {v}: refused for its init, a script and not an ARM ELF",
                  got is not None and "cannot be started here (/sbin/init: not an ELF file)" in got.group(1),
                  got.group(1) if got else "")
            if mode == "loop":
                check(f"D8 {v}: (loop mode: refused after attach, then detached and relocked)",
                      "eMMC unlocked:" in m.all and "debian: eMMC locked:" in m.all and "CLEAN-UP INCOMPLETE" not in m.all)
            if not check(f"D8 {v}: rescue shell on ttyS0", m.rescue_shell()):
                continue
            rc, o = m.rsh("solis-debian check > /run/c.out 2>&1; echo rc=$?; cat /run/solis-debian.log /run/solis-debian.manual.log /run/c.out | grep -c SOLIS-TRAP", 180)
            check(f"D8 {v}: neither the boot nor solis-debian check ran anything from the root (no SOLIS-TRAP in any log)",
                  o.split()[-1:] == ["0"], o)
            if mode == "direct":
                rc, o = m.rsh("mkdir -p /run/ctl && mount -t ext4 -o ro,noload /dev/mmcblk0p33 /run/ctl && "
                              "chroot /run/ctl /usr/bin/test -x /sbin/init 2>&1 | grep -c SOLIS-TRAP; umount /run/ctl", 120)
                check(f"D8 {v}: control: run by hand (as the old probe did), the trap fires", o.split()[:1] == ["1"], o)
        finally:
            m.kill()


# ----------------------------------------------------------------------- D9
def d9(check):
    print("== direct D9: directswapnomask: a root without a mask of its own", flush=True)
    img = work_copy("directswapnomask", "d9-nomask")
    m, ok = boot(check, img, "direct-directswapnomask")
    try:
        if ok:
            rc, o = m.sh("rm -rf /run/gpt-control; mkdir /run/gpt-control; "
                         "/usr/lib/systemd/system-generators/systemd-gpt-auto-generator /run/gpt-control /run/gpt-control /run/gpt-control; "
                         "ls -R /run/gpt-control | grep -c -E '[.]swap$|^home[.]mount$'", 120)
            check("D9 control: run by hand, systemd-gpt-auto-generator does generate units for the swap and /home typed siblings",
                  o.split()[-1:] not in (["0"], []), o)
            rc, o = m.sh("systemctl is-system-running --wait; readlink /run/systemd/system-generators/systemd-gpt-auto-generator; "
                         "find /etc/systemd/system-generators /usr/local/lib/systemd/system-generators -name systemd-gpt-auto-generator 2>/dev/null | wc -l; "
                         "systemctl list-units --all --no-legend --plain --type=swap | wc -l; "
                         "ls /run/systemd/generator /run/systemd/generator.late 2>/dev/null | grep -c -E '[.]swap$|^home[.]mount$'", 300)
            check("D9: booted, stage 3's /run mask alone keeps it from acting: nothing generated, system running",
                  o.split() == ["running", "/dev/null", "0", "0", "0"] and "part32.swap" not in m.all, o)
            rc, o = m.sh("rm /run/systemd/system-generators/systemd-gpt-auto-generator; systemctl daemon-reload; "
                         "ls /run/systemd/generator /run/systemd/generator.late 2>/dev/null | grep -c -E '[.]swap$|^home[.]mount$'; "
                         "ln -s /dev/null /run/systemd/system-generators/systemd-gpt-auto-generator; systemctl daemon-reload", 300)
            check("D9 control: without any mask systemd itself runs it on daemon-reload (units generated); masked in /run again",
                  o.split()[:1] not in (["0"], []), o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D9 nomask poweroff", "poweroff")
    finally:
        m.kill()
    print("== direct D9: directswap (the image's mask as well)", flush=True)
    img = work_copy("directswap", "d9-mask")
    m, ok = boot(check, img, "direct-directswap")
    try:
        if ok:
            rc, o = m.sh("systemctl is-system-running --wait; systemctl list-units --all --no-legend --plain --type=swap | wc -l; "
                         "ls /run/systemd/generator /run/systemd/generator.late 2>/dev/null | grep -c -E '[.]swap$|^home[.]mount$'", 300)
            check("D9: with the mask, nothing is generated from the swap and /home typed siblings and the system is running",
                  o.split() == ["running", "0", "0"] and "part32.swap" not in m.all, o)
            rc, o = m.script("""
R=/run/systemd/system-generators/systemd-gpt-auto-generator
E=/etc/systemd/system-generators/systemd-gpt-auto-generator
gen() { systemctl daemon-reload; ls /run/systemd/generator /run/systemd/generator.late 2>/dev/null | grep -c -E '[.]swap$|^home[.]mount$'; }
rm $R
echo PKG=$(gen) LINK=$(readlink $E)
rm $E; : > $E
echo EMPTY=$(gen)
rm $E; printf 'text\\n' > $E
echo TEXT=$(gen)
rm $E; ln -s /usr/share/solis-system/gpt-auto-generator.mask $E; ln -s /dev/null $R; systemctl daemon-reload
""", 300)
            v = dict(re.findall(r"(\w+)=(\S+)", o))
            check("D9: without stage 3's /run mask, systemd honours the image's: a symlink to solis-system's empty file, or an empty file, "
                  "generates nothing; a non-empty file that is not executable is skipped (the generator acts again)",
                  v.get("PKG") == "0" and v.get("LINK") == "/usr/share/solis-system/gpt-auto-generator.mask" and v.get("EMPTY") == "0"
                  and v.get("TEXT", "0") != "0", o)
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D9 poweroff", "poweroff")
    finally:
        m.kill()


# ---------------------------------------------------------------------- D10
FSCK_EXIT2 = """#!/bin/sh
echo "solis-init: debian: TEST: e2fsck stand-in exits 2" > /dev/kmsg
exit 2
"""

FSCK_SLOW2 = """#!/bin/sh
# first run: 60 s, then "errors corrected"; second run: ignores TERM, never ends
if [ ! -e /run/test-fsck-1 ]; then
	: > /run/test-fsck-1
	echo "solis-init: debian: TEST: e2fsck run 1: 60 s, exit 1" > /dev/kmsg
	/bin/sleep 60
	exit 1
fi
echo "solis-init: debian: TEST: e2fsck run 2: ignores TERM" > /dev/kmsg
trap '' TERM
while :; do /bin/sleep 1; done
"""


def stamp(m, pattern):
    t = re.search(r"\[\s*(\d+)\.\d+\] [^\n]*" + pattern, m.all)
    return int(t.group(1)) if t else None


def d10(check):
    print("== direct D10: e2fsck -p exit 1, then 0: boots", flush=True)
    img = work_copy("directfix", "d10-fix")
    m, ok = boot(check, img, "direct-fix")
    try:
        check("D10: e2fsck -p corrected errors (exit 1), the second run passed (exit 0)",
              "debian: e2fsck -p corrected errors; checking again" in m.all and re.search(r"debian: e2fsck -p: ok", m.all) is not None)
        if ok:
            m.send("dmesg -n 7; systemctl poweroff\n")
            take_down(check, m, "D10 fix poweroff", "poweroff")
    finally:
        m.kill()
    ext4_card(check, img, "D10-fix")

    print("== direct D10b: e2fsck -p exit 2: refused, relocked", flush=True)
    img = work_copy("direct", "d10-exit2")
    whole = sha_region(img, 0, CARD)
    rd = initrd_with("d10-exit2", {"usr/local/bin/e2fsck": FSCK_EXIT2})
    m = Machine(img, "direct-exit2", serial=False, initrd=rd)
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 300)
        check("D10b: e2fsck -p exit 2 stops the boot", got is not None and got.group(1).startswith("e2fsck -p exit 2 "), got.group(1) if got else "")
        check("D10b: ... relocked, clean-up complete", "debian: eMMC locked:" in m.all and "CLEAN-UP INCOMPLETE" not in m.all)
        rescue_report_ro(check, m, "D10b")
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("D10b: the card is bit-for-bit unchanged", sha_region(img, 0, CARD) == whole)

    print("== direct D10c: a second e2fsck pass that ignores TERM: killed within the one budget", flush=True)
    img = work_copy("direct", "d10-slow")
    whole = sha_region(img, 0, CARD)
    rd = initrd_with("d10-slow", {"usr/local/bin/e2fsck": FSCK_SLOW2})
    m = Machine(img, "direct-slow2", serial=False, initrd=rd)
    try:
        got = m.expect(r"debian: NOT booting Debian: ([^\n]*)\n", 300)
        check("D10c: second run stopped at the budget's end (TERM ignored, so KILL)",
              got is not None and got.group(1).startswith("e2fsck -p exit 124 on the second run"), got.group(1) if got else "")
        t2, tf, tl = stamp(m, "TEST: e2fsck run 2"), stamp(m, "debian: FAILED: e2fsck"), stamp(m, "debian: eMMC locked:")
        check("D10c: the budget ends 30 s before the 150 s deadline, the relock lands before it",
              None not in (t2, tf, tl) and 112 <= tf <= 128 and tl < 150, f"run2 {t2}s, failed {tf}s, locked {tl}s")
        rescue_report_ro(check, m, "D10c")
        check("D10c: the rescue system takes the watchdog over", m.expect(r"monitor\[\d+\]: start #1, /dev/watchdog opened", 120) is not None)
        check("D10c: the watchdog helper never gave up and the watchdog never fired",
              "no longer servicing the watchdog" not in m.all and "softdog: Initiating" not in m.all)
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    check("D10c: the card is bit-for-bit unchanged", sha_region(img, 0, CARD) == whole)


# ---------------------------------------------------------------------- D11
WRAP = """#!/bin/busybox sh
bb=/bin/busybox
echo "solis-shutdown: TEST: keeping a userdata-backed alias busy" > /dev/kmsg
$bb mkdir -p /oldroot/run/solis-alias
$bb mount --bind {src} /oldroot/run/solis-alias
(cd /oldroot/run/solis-alias && exec $bb sleep 600) </dev/null >/dev/null 2>&1 &
$bb sleep 1
exec /shutdown.real "$@"
"""


def d11(check):
    for v, mode, src in (("direct", "direct", "/oldroot"), ("normal", "loop", "/oldroot/run/initramfs/backing")):
        print(f"== direct D11: {mode} mode: a userdata-backed mount kept busy into the take-down", flush=True)
        img = work_copy(v, f"d11-{mode}")
        pristine = outside_userdata(img)
        m, ok = boot(check, img, f"direct-busy-{mode}", mode=mode)
        try:
            if ok:
                m.sh("systemctl is-system-running --wait", 300)
                w = base64.b64encode(WRAP.replace("{src}", src).encode()).decode()
                rc, o = m.sh(f"mv /run/initramfs/shutdown /run/initramfs/shutdown.real && echo {w} | base64 -d > /run/initramfs/shutdown && chmod 755 /run/initramfs/shutdown && echo wrapped")
                check(f"D11 {mode}: (take-down wrapped to keep an alias busy)", rc == 0 and "wrapped" in o, o)
                m.send("dmesg -n 7; systemctl poweroff\n")
                check(f"D11 {mode}: the alias is busy in the take-down", m.expect(r"solis-shutdown: TEST: keeping a userdata-backed alias busy", 300) is not None)
                check(f"D11 {mode}: reported NOT CLEAN (the busy userdata mount is neither detached lazily nor overlooked)",
                      m.expect(r"solis-shutdown: NOT CLEAN: [^\n]*(userdata or a loop device still mounted on:[^\n]*/oldroot/run/solis-alias|mmcblk0p33 is still mounted)", 120) is not None)
                check(f"D11 {mode}: synced only, not relocked, rebooting instead of powering off",
                      m.expect(r"solis-shutdown: take-down incomplete: synced only", 60) is not None
                      and m.expect(r"solis-shutdown: take-down incomplete: rebooting instead of powering off", 30) is not None)
                check(f"D11 {mode}: machine resets", m.wait_exit(90))
                t = m.all.split("TEST: keeping")[-1]
                check(f"D11 {mode}: no relock and no clean poweroff reported; watchdog serviced, never fired",
                      "unmounted cleanly" not in t and "force_ro=1" not in t and "solis-shutdown: powering off" not in t and "Power down" not in t
                      and "solis-shutdown: servicing the watchdog" in m.all and "softdog: Initiating" not in m.all)
        finally:
            m.kill()
        check(f"D11 {mode}: nothing outside userdata changed", outside_userdata(img) == pristine)
        m, ok = boot(check, img, f"direct-busy-{mode}-next", mode=mode)
        try:
            if ok:
                rc, o = m.sh("systemctl is-system-running --wait", 300)
                check(f"D11 {mode}: the next boot comes up running", o.splitlines()[-1:] == ["running"], o)
                m.send("dmesg -n 7; systemctl poweroff\n")
                take_down(check, m, f"D11 {mode} next poweroff", "poweroff", mode=mode)
        finally:
            m.kill()
        if mode == "direct":
            ext4_card(check, img, f"D11-{mode}")


GROUPS = (("D4", d4), ("D8", d8), ("D7", d7), ("D10", d10), ("D1", d123), ("D5", d5),
          ("D13", d13), ("D9", d9), ("D11", d11), ("D12", d12), ("D6", d6))


def test_direct(check, only=None):
    if only is None and os.environ.get("SOLIS_DIRECT_ONLY"):
        only = {g.strip().upper() for g in os.environ["SOLIS_DIRECT_ONLY"].split(",") if g.strip()}
    known = {g for g, _ in GROUPS} | {"D2", "D3"}
    if only and not only <= known:
        raise SystemExit(f"test_direct: unknown group(s) {sorted(only - known)}; known: {sorted(known)}")
    print("\n=== direct (native ext4 on userdata) ===", flush=True)
    for name, fn in GROUPS:
        if not only or name in only or (name == "D1" and only & {"D2", "D3"}):
            fn(check)
