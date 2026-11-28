"""
The emulated machine for the stage 3 tests (see run.sh, mkdisk.sh, test.py).

Two channels into the guest:
  console  the PL011 the kernel logs to; under Debian a root shell (autologin)
  serial   a 16550 on PCI = ttyS0, where the rescue system keeps a root shell
           (on the device that is the internal UART)
"""
import base64
import gzip
import hashlib
import os
import re
import selectors
import socket
import struct
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "out" / "debian" / "qemu"
LOGS = OUT / "logs"
# Where the per-test copies of the card live.  SOLIS_QEMU_WORK should point at
# a tmpfs directory: QEMU's SD card model writes its image 512 bytes at a time,
# synchronously, with the whole emulated machine waiting.  On a copy-on-write or
# compressing filesystem that makes the card crawl (1 MiB/s) and freezes the
# guest for seconds at a time - long enough for the software watchdog to fire,
# which then looks like a failure of the system under test.
WORK = Path(os.environ.get("SOLIS_QEMU_WORK") or OUT)
UD_START = 3948544          # userdata: first sector, number of sectors
UD_SIZE = 11288543
UD_END = UD_START + UD_SIZE
CARD = 16777216
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b[()][A-Z0-9]|\r")


def sha_region(path, start_sector, n_sectors):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        f.seek(start_sector * 512)
        left = n_sectors * 512
        while left:
            b = f.read(min(left, 4 << 20))
            if not b:
                break
            h.update(b)
            left -= len(b)
    return h.hexdigest()


def outside_userdata(path):
    """Checksums of everything on the card that is not the userdata partition."""
    return (sha_region(path, 0, UD_START), sha_region(path, UD_END, CARD - UD_END))


def read_sectors(path, start, n):
    with open(path, "rb") as f:
        f.seek(start * 512)
        return f.read(n * 512)


def work_copy(variant, name):
    WORK.mkdir(parents=True, exist_ok=True)
    dst = WORK / f"work-{name}.img"
    if dst.exists():
        dst.unlink()
    src = variant if isinstance(variant, Path) else OUT / f"emmc-{variant}.img"
    subprocess.run(["cp", "--reflink=auto", "--sparse=always", str(src), str(dst)], check=True)
    return dst


def initrd_with(name, files):
    """The production stage 3 initramfs, byte for byte, with a second cpio
    archive appended that adds `files` ({path: text|bytes|("fifo",)|("link", tgt)|
    ("dir",)|("mode", oct_mode, text|bytes)}).  The kernel unpacks concatenated
    archives in order, so later entries add or replace files."""
    out = b""
    dirs = set()
    for n in files:
        parts = n.lstrip("/").split("/")[:-1]
        for i in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:i]))
    entries = [(d, 0o040755, b"") for d in sorted(dirs)]
    for n, t in files.items():
        n = n.lstrip("/")
        if isinstance(t, tuple) and t[0] == "fifo":
            entries.append((n, 0o010644, b""))
        elif isinstance(t, tuple) and t[0] == "link":
            entries.append((n, 0o120777, t[1].encode()))
        elif isinstance(t, tuple) and t[0] == "dir":
            entries.append((n, 0o040755, b""))
        elif isinstance(t, tuple) and t[0] == "mode":
            entries.append((n, 0o100000 | t[1], t[2].encode() if isinstance(t[2], str) else t[2]))
        else:
            entries.append((n, 0o100755, t.encode() if isinstance(t, str) else t))
    entries.append(("TRAILER!!!", 0, b""))
    for ino, (path, mode, data) in enumerate(entries, 1000):
        nm = path.encode() + b"\0"
        nlink = 2 if (mode & 0o170000) == 0o040000 else 1
        fields = (ino, mode, 0, 0, nlink, 0, len(data), 0, 0, 0, 0, len(nm), 0)
        out += ("070701" + "".join("%08X" % f for f in fields)).encode() + nm
        out += b"\0" * (-len(out) % 4) + data
        out += b"\0" * (-len(out) % 4)
    WORK.mkdir(parents=True, exist_ok=True)
    dst = WORK / f"initramfs-{name}.cpio.gz"
    dst.write_bytes((OUT.parent.parent / "initramfs_debian.cpio.gz").read_bytes() + gzip.compress(out, mtime=0))
    return dst


def _fdt_add_mode(blob, mode):
    """Append /firmware/android { mode = "<mode>"; } to QEMU's -M virt DTB."""
    (magic, _total, off_struct, off_strings, off_rsv, version, last_comp, boot_cpu,
     size_strings, size_struct) = struct.unpack_from(">10I", blob, 0)
    assert magic == 0xD00DFEED and version >= 17
    st = blob[off_struct:off_struct + size_struct]
    strings = blob[off_strings:off_strings + size_strings]
    assert st[-4:] == struct.pack(">I", 9) and st[-8:-4] == struct.pack(">I", 2)
    nameoff = len(strings)
    strings += b"mode\0"
    val = mode.encode() + b"\0"
    pad = lambda b: b + b"\0" * (-len(b) % 4)
    node = (struct.pack(">I", 1) + pad(b"firmware\0") + struct.pack(">I", 1) + pad(b"android\0")
            + struct.pack(">III", 3, len(val), nameoff) + pad(val)
            + struct.pack(">I", 2) + struct.pack(">I", 2))
    st = st[:-8] + node + st[-8:]
    rsv = blob[off_rsv:off_struct]
    off_rsv2 = 40
    off_struct2 = off_rsv2 + len(rsv)
    off_strings2 = off_struct2 + len(st)
    total2 = off_strings2 + len(strings)
    hdr = struct.pack(">10I", magic, total2, off_struct2, off_strings2, off_rsv2, version, last_comp, boot_cpu,
                      len(strings), len(st))
    return hdr + rsv + st + strings


def virt_dtb(mode):
    """Dump QEMU's -M virt DTB once and return a copy carrying /firmware/android/mode."""
    WORK.mkdir(parents=True, exist_ok=True)
    base = WORK / "virt-base.dtb"
    if not base.exists():
        r = helper("qemu-system-arm", "-M", f"virt,highmem=off,dumpdtb={base}",
                   "-cpu", "cortex-a15", "-smp", "4", "-m", "1024", "-nographic", "-nic", "none")
        assert base.exists(), r.stdout + r.stderr
    dst = WORK / f"virt-{mode}.dtb"
    dst.write_bytes(_fdt_add_mode(base.read_bytes(), mode))
    return dst


def patch_para_realistic(card_path, bcb_cmd=b""):
    """Give para (sector 51264, 1024 sectors) a realistic LK layout:
    bytes 0..31 = bcb_cmd zero-padded, non-zero bytes 32..511, ENV_v1 at +0x20000,
    PICACHU magic 0xff4455ef at +0x40000."""
    ps = 51264 * 512
    with open(card_path, "r+b") as f:
        f.seek(ps)
        f.write(bcb_cmd.ljust(32, b"\0")[:32])
        f.write(b"status-field-of-the-BCB".ljust(32, b"\x11"))
        f.write(bytes((i * 37 + 13) & 0xff for i in range(448)))
        f.seek(ps + 0x20000)
        f.write(b"ENV_v1\0\0" + bytes((i * 19 + 5) & 0xff for i in range(0x7ff0)) + b"ENV_v1\0\0")
        f.seek(ps + 0x40000)
        f.write(struct.pack("<I", 0xff4455ef) + bytes((i * 29 + 7) & 0xff for i in range(60)))


def helper(*args, **kw):
    return subprocess.run([str(HERE / "h"), *args], capture_output=True, text=True, **kw)


class Channel:
    def __init__(self, fileobj, write, log):
        self.f = fileobj
        self.write = write
        self.log = log
        self.buf = ""
        self.all = ""
        self.n = 0

    def feed(self, data):
        self.log.write(data)
        self.log.flush()
        text = ANSI.sub("", data.decode("utf-8", "replace"))
        self.buf += text
        self.all += text


class Machine:
    def __init__(self, image, logname, qemu_args=(), serial=True, initrd=None):
        LOGS.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        self.sockpath = None
        if initrd:
            env["SOLIS_INITRD"] = str(initrd)
        if serial:
            self.sockpath = f"/tmp/solis-qemu-{os.getpid()}-{logname}.sock"
            if os.path.exists(self.sockpath):
                os.unlink(self.sockpath)
            env["SOLIS_SERIAL_SOCK"] = self.sockpath
        self.p = subprocess.Popen([str(HERE / "run.sh"), str(image), *qemu_args], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        os.set_blocking(self.p.stdout.fileno(), False)
        self.sel = selectors.DefaultSelector()
        self.con = Channel(self.p.stdout, self._con_write, open(LOGS / f"{logname}.log", "wb"))
        self.sel.register(self.p.stdout, selectors.EVENT_READ, self.con)
        self.ser = None
        if serial:
            s = socket.socket(socket.AF_UNIX)
            for _ in range(100):
                try:
                    s.connect(self.sockpath)
                    break
                except OSError:
                    time.sleep(0.1)
            s.setblocking(False)
            self.sock = s
            self.ser = Channel(s, self._ser_write, open(LOGS / f"{logname}.serial.log", "wb"))
            self.sel.register(s, selectors.EVENT_READ, self.ser)

    def _con_write(self, b):
        self.p.stdin.write(b)
        self.p.stdin.flush()

    def _ser_write(self, b):
        self.sock.sendall(b)

    @property
    def all(self):
        return self.con.all

    def _pump(self, wait):
        got = False
        for key, _ in self.sel.select(wait):
            ch = key.data
            try:
                data = ch.f.read() if ch is self.con else ch.f.recv(65536)
            except (BlockingIOError, ConnectionResetError):
                continue
            if data:
                ch.feed(data)
                got = True
            elif ch is self.ser:
                self.sel.unregister(ch.f)
        return got

    def expect(self, pattern, timeout, ch=None):
        """Wait for a regex in what a channel printed since its last match."""
        ch = ch or self.con
        rx = re.compile(pattern, re.S)
        end = time.time() + timeout
        while True:
            m = rx.search(ch.buf)
            if m:
                ch.buf = ch.buf[m.end():]
                return m
            if time.time() > end:
                return None
            if not self._pump(1.0) and self.p.poll() is not None:
                self._pump(0.1)
                m = rx.search(ch.buf)
                if m:
                    ch.buf = ch.buf[m.end():]
                return m

    def send(self, text, ch=None):
        (ch or self.con).write(text.encode())

    def sh(self, cmd, timeout=90, ch=None):
        """Run a command in a guest root shell; returns (exit status, output)."""
        ch = ch or self.con
        ch.n += 1
        b, e = f"@@B{ch.n}@@", f"@@E{ch.n}@@"
        # the markers are assembled by the shell so that the echo of the typed
        # line cannot be mistaken for them
        self.send(f"echo '@@'B{ch.n}'@@'; {cmd}; echo '@@'E{ch.n}'@@'$?\n", ch)
        m = self.expect(re.escape(b) + r"\n(.*?)" + re.escape(e) + r"(\d+)", timeout, ch)
        if not m:
            return (-1, "<no answer>")
        return (int(m.group(2)), m.group(1).strip())

    def script(self, text, timeout=120, ch=None, shell="bash"):
        """Run a multi-line script in the guest (non-interactive, so no
        job-control chatter); returns (exit status, output)."""
        b = base64.b64encode(text.encode()).decode()
        return self.sh(f"echo {b} | base64 -d > /run/t.sh; {shell} /run/t.sh 2>/dev/null", timeout, ch)

    # the rescue system's shell on ttyS0
    def rescue_shell(self, timeout=240):
        """Wait until the rescue system's shell on ttyS0 answers."""
        end = time.time() + timeout
        while time.time() < end:
            self.send("\n", self.ser)
            if self.expect(r"solis:.*# ", 5, self.ser):
                self.send("stty -echo; export PS1='rescue# '\n", self.ser)
                self.expect(r"rescue# ", 10, self.ser)
                return True
        return False

    def rsh(self, cmd, timeout=90):
        return self.sh(cmd, timeout, self.ser)

    def rscript(self, text, timeout=180):
        return self.script(text, timeout, self.ser, shell="sh")

    def wait_exit(self, timeout):
        end = time.time() + timeout
        while self.p.poll() is None and time.time() < end:
            self._pump(1.0)
        self._pump(0.2)
        return self.p.poll() is not None

    def kill(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.p.kill()
        self._pump(0.2)
        self.con.log.close()
        if self.ser:
            self.ser.log.close()
            self.sock.close()
        if self.sockpath and os.path.exists(self.sockpath):
            os.unlink(self.sockpath)
