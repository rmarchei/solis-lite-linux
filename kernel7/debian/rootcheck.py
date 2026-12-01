#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
rootcheck.py IMAGE: would stage 3 boot this ext4 image as the direct-mode
root, and does it carry the image payload the cutover needs?  The image is
only read: its superblock directly, everything else with debugfs; nothing in
it is mounted or executed.  The same format and eligibility rules as
solis-guard inspect-root on the device:
  - an ext4 with its own internal journal (no journal device, no external
    journal named by device number or UUID)
  - /sbin/init resolves inside the image (symlinks, absolute ones too, and
    ".." interpreted inside it; a component followed by "/" must be a
    directory) to a regular executable 32-bit little-endian ARM EABI5 ELF;
    its program interpreter, if any, to a regular executable ELF shared
    object with no interpreter of its own; for both every PT_LOAD inside the
    file and no larger on disk than in memory, and the entry point in
    executable, file-backed code
  - os-release: /etc/os-release, or if that cannot be found (missing, a
    symlink loop, not a directory on the way) /usr/lib/os-release, is a
    regular file of at most 8192 bytes
and in addition:
  - no /.disable-debian
  - /run, /sys, /dev and /proc are real directories (the handover moves there)
  - systemd-gpt-auto-generator is masked as systemd decides it without /run
    (stage 3 adds a mask there at each boot): the first of /etc,
    /usr/local/lib and /usr/lib/systemd/system-generators where it exists
    (symlinks followed; one that cannot be found is skipped, as systemd
    skips what it cannot stat) is an empty regular file or the null device
    (a node 1:3 in the image, or /dev/null, which is the null device at run
    time) - masked - or a regular executable - active; anything else is
    skipped (solis-system 1.0-solis25 or newer masks it in /etc).  Another
    character device, which systemd would take as a mask as well, and a
    path into /dev, /run, /proc or /sys (other filesystems at run time) but
    /dev/null are refused: what they are at run time is not in the image;
    /usr/sbin/solis-grow-root exists (or /usr/local/sbin/solis-grow-root on r25)
Path components must be printable ASCII without '"' and '\\' (as debugfs is
given them); an ELF larger than 32 MiB and a symlink target longer than 4096
bytes are refused unread, and so is anything debugfs reports in a form not
understood here, wherever it is met, the generator's directories included.
Prints init= and interp= lines.  Exit 0 bootable, 1 refused (why on
stderr).
"""
import re
import struct
import subprocess
import sys

MAX_LINKS = 40
MAX_ELF = 32 << 20
MAX_LINK = 4096
MAX_OSR = 8192
RUNTIME = ("dev", "run", "proc", "sys")
GEN = "systemd-gpt-auto-generator"
GEN_DIRS = ("etc/systemd/system-generators", "usr/local/lib/systemd/system-generators",
            "usr/lib/systemd/system-generators")
NAME = re.compile(r"[ !#-\[\]-~]+")
TYPES = ("regular", "directory", "symlink", "character special", "block special", "FIFO", "socket")


class Refused(Exception):
    pass


class Missing(Refused):
    """A path the kernel's walk would not find (ENOENT, ELOOP, ENOTDIR)."""


def ext4_single(path):
    """The superblock at byte 1024: ext4, with its own internal journal."""
    with open(path, "rb") as f:
        f.seek(1024)
        sb = f.read(1024)
    if len(sb) != 1024 or struct.unpack_from("<H", sb, 0x38)[0] != 0xEF53:
        raise Refused("no ext4 superblock")
    compat, incompat = struct.unpack_from("<II", sb, 0x5C)
    juuid = sb[0xD0:0xE0]
    jinum, jdev = struct.unpack_from("<II", sb, 0xE0)
    if incompat & 0x8:
        raise Refused("an ext4 external journal device, not a filesystem")
    if not compat & 0x4:
        raise Refused("ext4 without a journal")
    if jinum == 0 or jdev != 0 or any(juuid):
        raise Refused(f"ext4 with an external journal (journal inode {jinum}, device {jdev})")


class Image:
    def __init__(self, path):
        self.path = path

    def debugfs(self, cmd):
        r = subprocess.run(["debugfs", "-R", cmd, self.path], capture_output=True)
        err = [ln for ln in r.stderr.decode("ascii", "replace").splitlines() if not ln.startswith("debugfs ")]
        if r.returncode != 0:
            raise Refused(f"debugfs {cmd!r} failed: {' '.join(err)[:200]}")
        return r.stdout, err

    def stat(self, rel):
        """(type, mode, size, link target or None, (major, minor) of a device
        or None) of /rel, None if missing."""
        if rel and not all(c not in (".", "..") and NAME.fullmatch(c) for c in rel.split("/")):
            raise Refused(f"a path debugfs cannot be given exactly: /{rel!r}")
        out, err = self.debugfs(f'stat "/{rel}"')
        try:
            text = out.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused(f"/{rel}: debugfs output is not UTF-8") from None
        m = re.search(r"^Inode: \d+\s+Type: (\S+(?: special)?)\s+Mode:\s+([0-7]{1,6})\s", text, re.M)
        if not m:
            if not text.strip() and any(ln.rstrip().endswith("File not found by ext2_lookup") for ln in err):
                return None
            raise Refused(f"debugfs cannot stat /{rel}: {(' '.join(err) or text)[:200]!r}")
        z = re.search(r"^User:.*\sSize: (\d+)\s*$", text, re.M)
        if m.group(1) not in TYPES or not z:
            raise Refused(f"/{rel}: debugfs reports it in a form not understood here")
        size = int(z.group(1))
        target = None
        rdev = None
        if m.group(1) in ("character special", "block special"):
            d = re.search(r"^Device major/minor number: (\d+):(\d+) ", text, re.M)
            if not d:
                raise Refused(f"/{rel}: debugfs reports its device number in a form not understood here")
            rdev = (int(d.group(1)), int(d.group(2)))
        if m.group(1) == "symlink":
            if not 0 < size <= MAX_LINK:
                raise Refused(f"/{rel}: a symlink target of {size} bytes")
            f = re.search(r'^Fast link dest: "(.*)"\s*\Z', text, re.M | re.S)
            if f:
                raw = f.group(1).encode("utf-8")
            elif "Fast link dest:" in text:
                raise Refused(f"/{rel}: debugfs reports its target in a form not understood here")
            else:
                raw, _ = self.debugfs(f'cat "/{rel}"')
            if len(raw) != size or b"\0" in raw:
                raise Refused(f"/{rel}: the symlink target read is not the {size} bytes its inode says")
            try:
                target = raw.decode("utf-8")
            except UnicodeDecodeError:
                raise Refused(f"/{rel}: symlink target is not UTF-8") from None
        return m.group(1), int(m.group(2), 8), size, target, rdev

    def read(self, rel, size):
        if size > MAX_ELF:
            raise Refused(f"/{rel}: {size} bytes, larger than any init or loader stage 3 accepts")
        b, _ = self.debugfs(f'cat "/{rel}"')
        if len(b) != size:
            raise Refused(f"/{rel}: cannot read it")
        return b

    def resolve(self, path, missing_last=False, runtime=False):
        """The root-relative path behind path (no leading slash, "" = root),
        as the kernel's walk inside a root of its own would find it; with
        missing_last, also when its last component is not there.  Missing if
        the walk fails, Refused if it cannot be followed here.  With runtime,
        the walk is that of the running system: "dev/null" for /dev/null,
        Missing for /dev/null/ or anything below it (the null device is no
        directory), Refused for anything else in /dev, /run, /proc or /sys."""
        out = []
        pend = path
        links = 0
        while True:
            pend = pend.lstrip("/")
            if not pend:
                return "/".join(out)
            c, sep, pend = pend.partition("/")
            if c == ".":
                continue
            if c == "..":
                if out:
                    out.pop()
                continue
            if runtime and not out and c in RUNTIME:
                rest = pend.lstrip("/")
                if c == "dev" and rest == "null":
                    return "dev/null"
                if c == "dev" and rest.startswith("null/"):
                    raise Missing(f"{path}: not a directory on the way (the null device)")
                raise Refused(f"{path}: leads into /{c}, another filesystem at run time")
            cand = "/".join(out + [c])
            st = self.stat(cand)
            if st is None:
                if missing_last and not pend.strip("/"):
                    return cand
                raise Missing(f"{path}: missing")
            if st[0] == "symlink":
                links += 1
                if links > MAX_LINKS:
                    raise Missing(f"{path}: too many symlinks, or a symlink loop")
                if st[3].startswith("/"):
                    out = []
                pend = st[3] + sep + pend
                continue
            if sep and st[0] != "directory":
                raise Missing(f"{path}: not a directory on the way")
            out.append(c)

    def elf(self, rel, interp):
        """Check the ELF at rel; return its interpreter path or None."""
        st = self.stat(rel)
        what = "/" + rel
        if st is None or st[0] != "regular":
            raise Refused(f"{what}: not a regular file")
        if not st[1] & 0o111:
            raise Refused(f"{what}: not executable")
        if st[2] < 52:
            raise Refused(f"{what}: too short for an ELF header")
        b = self.read(rel, st[2])
        if b[:4] != b"\x7fELF":
            raise Refused(f"{what}: not an ELF file")
        etype, mach, ver, entry, phoff = struct.unpack_from("<HHIII", b, 16)
        flags, ehsize, phentsize, phnum = struct.unpack_from("<IHHH", b, 36)
        if (b[4], b[5], b[6]) != (1, 1, 1) or ver != 1 or mach != 40 or flags & 0xFF000000 != 0x05000000 \
                or ehsize != 52 or phentsize != 32:
            raise Refused(f"{what}: not a 32-bit little-endian ARM EABI5 ELF")
        if etype not in ((3,) if interp else (2, 3)):
            raise Refused(f"{what}: " + ("not an ELF shared object" if interp else "not an executable ELF"))
        if not 0 < phnum <= 64 or phoff + phnum * 32 > len(b):
            raise Refused(f"{what}: bad program header table")
        want = None
        loads = 0
        entry_ok = False
        for i in range(phnum):
            pt, off, va, _, fsz, msz, pf = struct.unpack_from("<IIIIIII", b, phoff + i * 32)
            if pt == 1:
                if fsz > msz or off + fsz > len(b):
                    raise Refused(f"{what}: a loadable segment lies outside the file or is larger on disk than in memory")
                loads += 1
                entry_ok |= bool(pf & 1) and va <= entry < va + fsz
                continue
            if pt != 3:
                continue
            if interp:
                raise Refused(f"{what}: names an interpreter of its own")
            s = b[off:off + fsz]
            if want is not None or not 2 <= fsz <= 512 or off + fsz > len(b) \
                    or s[-1:] != b"\0" or b"\0" in s[:-1] or not s.startswith(b"/"):
                raise Refused(f"{what}: bad program interpreter")
            try:
                want = s[:-1].decode("ascii")
            except UnicodeDecodeError:
                raise Refused(f"{what}: program interpreter path is not plain ASCII") from None
        if not loads:
            raise Refused(f"{what}: no loadable segment")
        if not entry_ok:
            raise Refused(f"{what}: entry point not in executable code of a loadable segment")
        return want


def generator(img):
    """What systemd (conf_files_list: masks first, then regular executables)
    makes of the generator in the image's own directories: ("masked" or
    "active", the directory), or ("absent", None).  A path the walk does not
    find is skipped, as systemd skips what it cannot stat; one that cannot be
    followed here is refused; /dev/null is the null device at run time (/dev
    is a devtmpfs then)."""
    for d in GEN_DIRS:
        try:
            rel = img.resolve(f"/{d}/{GEN}", missing_last=True, runtime=True)
        except Missing:
            continue
        if rel == "dev/null":
            return "masked", d
        st = img.stat(rel)
        if st is None:
            continue
        typ, mode, size, _, rdev = st
        if typ == "character special":
            if rdev != (1, 3):
                raise Refused(f"/{d}/{GEN}: a character device {rdev[0]}:{rdev[1]}, not the null device")
            return "masked", d
        if typ == "regular" and size == 0:
            return "masked", d
        if typ == "regular" and mode & 0o111:
            return "active", d
    return "absent", None


def check(path):
    ext4_single(path)
    img = Image(path)
    if img.stat("") is None:
        raise Refused("debugfs cannot read the image")
    for d in ("run", "sys", "dev", "proc"):
        st = img.stat(d)
        if st is None or st[0] != "directory":
            raise Refused(f"/{d} is not a directory (the handover moves it there)")
    init = img.resolve("/sbin/init")
    if not init:
        raise Refused("/sbin/init resolves to the root directory")
    want = img.elf(init, False)
    interp = "none"
    if want:
        ip = img.resolve(want)
        if not ip:
            raise Refused("program interpreter of /sbin/init resolves to the root directory")
        img.elf(ip, True)
        interp = "/" + ip
    try:
        osr = img.resolve("/etc/os-release")
    except Missing:
        osr = img.resolve("/usr/lib/os-release")
    st = img.stat(osr)
    if st is None or st[0] != "regular" or st[2] > MAX_OSR:
        raise Refused(f"os-release is not a regular file of at most {MAX_OSR} bytes")
    if img.stat(".disable-debian") is not None:
        raise Refused("/.disable-debian is present: stage 3 would start the rescue system")
    state, where = generator(img)
    if state == "active" and where == GEN_DIRS[-1]:
        raise Refused(f"{GEN} is not masked: install solis-system 1.0-solis25 or newer before the backup")
    if state == "active":
        raise Refused(f"/{where}/{GEN} keeps the generator active (neither empty nor /dev/null)")
    st = img.stat("usr/sbin/solis-grow-root")
    if st is None:
        # Backward compatibility with r25 images that packaged under /usr/local/sbin
        st = img.stat("usr/local/sbin/solis-grow-root")
    if st is None or st[0] != "regular" or not st[1] & 0o111:
        raise Refused("/usr/sbin/solis-grow-root is missing: install solis-system 1.0-solis25 or newer")
    return "/" + init, interp


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        init, interp = check(sys.argv[1])
    except (Refused, OSError) as e:
        print(f"rootcheck: {e}", file=sys.stderr)
        return 1
    print(f"init={init}\ninterp={interp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
