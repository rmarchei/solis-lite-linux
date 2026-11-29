#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Minimal zero-dependency USB ADB client for the rooted Skyroam Solis Lite (0e8d:2044).
Talks directly to /dev/bus/usb via Linux usbdevfs ioctls (no android-tools required).

Usage:
  ./solis_adb.py [--serial SERIAL] shell "id; uname -a"
  ./solis_adb.py [--serial SERIAL] push local_file /data/local/tmp/remote_file [mode_octal]
  ./solis_adb.py [--serial SERIAL] pull /data/local/tmp/remote_file local_file

Environment:
  SOLIS_ADB_SERIAL   Optional USB serial number to disambiguate multiple devices.
"""
import ctypes
import fcntl
import glob
import os
import stat
import struct
import sys
import tempfile

SYNC_DATA_MAX = 65536  # AOSP ADB sync protocol maximum DATA chunk size

# Linux usbdevfs ioctl numbers (valid on 64-bit Linux hosts)
if ctypes.sizeof(ctypes.c_void_p) != 8:
    raise RuntimeError("solis_adb.py hardcodes 64-bit Linux usbdevfs ioctl numbers")

USBDEVFS_CLAIMINTERFACE = 0x8004550F
USBDEVFS_RELEASEINTERFACE = 0x80045510
USBDEVFS_CLEAR_HALT = 0x80045515
USBDEVFS_BULK = 0xC0185502

VID = "0e8d"
PIDS = {"2044", "2005", "2010", "201c", "2008", "201d"}

# ADB shell_v2 packet IDs
SHELL_V2_STDIN = 0
SHELL_V2_STDOUT = 1
SHELL_V2_STDERR = 2
SHELL_V2_EXIT = 3


class BulkTransfer(ctypes.Structure):
    _fields_ = [
        ("ep", ctypes.c_uint),
        ("len", ctypes.c_uint),
        ("timeout", ctypes.c_uint),
        ("data", ctypes.c_void_p),
    ]


class SolisADB:
    def __init__(self, timeout_ms=None, serial=None):
        if timeout_ms is None:
            env_ms = os.environ.get("SOLIS_ADB_TIMEOUT_MS")
            timeout_ms = int(env_ms) if env_ms else 30000
        self.timeout_ms = timeout_ms
        self.serial = serial or os.environ.get("SOLIS_ADB_SERIAL")
        (
            self.dev_path,
            self.iface_num,
            self.ep_out,
            self.ep_out_maxpkt,
            self.ep_in,
            self.device_serial,
        ) = self._find_device()
        self.fd = os.open(self.dev_path, os.O_RDWR)
        self.iface_buf = struct.pack("I", self.iface_num)
        self._claimed = False
        try:
            fcntl.ioctl(self.fd, USBDEVFS_CLAIMINTERFACE, self.iface_buf)
            self._claimed = True
            for ep in (self.ep_out, self.ep_in):
                try:
                    fcntl.ioctl(self.fd, USBDEVFS_CLEAR_HALT, struct.pack("I", ep))
                except OSError:
                    pass
            self.maxdata = 4096
            self.proto_version = 0x01000000
            self.features = set()
            self._connect()
        except BaseException:
            self.close()
            raise

    def _find_device(self):
        matches = []
        for d in sorted(glob.glob("/sys/bus/usb/devices/*")):
            try:
                vid = open(f"{d}/idVendor").read().strip()
                pid = open(f"{d}/idProduct").read().strip()
            except OSError:
                continue
            if vid != VID or pid not in PIDS:
                continue
            try:
                dev_serial = open(f"{d}/serial").read().strip()
            except OSError:
                dev_serial = ""
            if self.serial and dev_serial != self.serial:
                continue
            bus = int(open(f"{d}/busnum").read().strip())
            dev = int(open(f"{d}/devnum").read().strip())
            for iface_dir in sorted(glob.glob(f"{d}:*")):
                try:
                    cls = open(f"{iface_dir}/bInterfaceClass").read().strip()
                    sub = open(f"{iface_dir}/bInterfaceSubClass").read().strip()
                    pro = open(f"{iface_dir}/bInterfaceProtocol").read().strip()
                except OSError:
                    continue
                if (cls, sub, pro) != ("ff", "42", "01"):
                    continue
                iface_num = int(open(f"{iface_dir}/bInterfaceNumber").read().strip(), 16)
                ep_in = ep_out = None
                ep_out_maxpkt = 512
                for ep in os.listdir(iface_dir):
                    if not ep.startswith("ep_"):
                        continue
                    try:
                        attr = int(open(f"{iface_dir}/{ep}/bmAttributes").read().strip(), 16)
                        if (attr & 0x03) != 2:  # Must be Bulk transfer type
                            continue
                        addr = int(open(f"{iface_dir}/{ep}/bEndpointAddress").read().strip(), 16)
                        maxpkt = int(open(f"{iface_dir}/{ep}/wMaxPacketSize").read().strip(), 16) & 0x7FF
                    except OSError:
                        continue
                    if addr & 0x80:
                        ep_in = addr
                    else:
                        ep_out = addr
                        ep_out_maxpkt = maxpkt or 512
                if ep_in is not None and ep_out is not None:
                    matches.append(
                        (f"/dev/bus/usb/{bus:03d}/{dev:03d}", iface_num, ep_out, ep_out_maxpkt, ep_in, dev_serial)
                    )
        if not matches:
            hint = f" with serial={self.serial!r}" if self.serial else ""
            raise RuntimeError(f"No Skyroam/MediaTek ADB USB interface found{hint} (0e8d:2044 etc.)")
        if len(matches) > 1:
            desc = ", ".join(f"{m[0]} (serial={m[5]!r})" for m in matches)
            raise RuntimeError(f"Multiple MediaTek ADB interfaces found ({desc}); specify --serial or SOLIS_ADB_SERIAL")
        return matches[0]

    def close(self):
        if getattr(self, "fd", None) is None:
            return
        if getattr(self, "_claimed", False):
            try:
                fcntl.ioctl(self.fd, USBDEVFS_RELEASEINTERFACE, self.iface_buf)
            except OSError:
                pass
            self._claimed = False
        try:
            os.close(self.fd)
        finally:
            self.fd = None

    def _usb_write(self, data: bytes):
        buf = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
        bt = BulkTransfer(self.ep_out, len(data), self.timeout_ms, ctypes.addressof(buf))
        written = fcntl.ioctl(self.fd, USBDEVFS_BULK, bt)
        if written != len(data):
            raise RuntimeError(f"Short USB bulk write: wrote {written} of {len(data)} bytes")
        # AOSP USB protocol: send ZLP when a non-empty payload is an exact multiple of wMaxPacketSize
        if len(data) > 0 and (len(data) % self.ep_out_maxpkt) == 0:
            zlp = BulkTransfer(self.ep_out, 0, self.timeout_ms, ctypes.addressof(buf))
            fcntl.ioctl(self.fd, USBDEVFS_BULK, zlp)

    def _usb_read(self, n: int) -> bytes:
        buf = ctypes.create_string_buffer(n)
        bt = BulkTransfer(self.ep_in, n, self.timeout_ms, ctypes.addressof(buf))
        r = fcntl.ioctl(self.fd, USBDEVFS_BULK, bt)
        return buf.raw[:r]

    def _send(self, cmd: bytes, a0: int, a1: int, data: bytes = b""):
        if len(data) > self.maxdata and cmd != b"CNXN":
            raise RuntimeError(f"ADB payload {len(data)} exceeds negotiated maxdata {self.maxdata}")
        ci = struct.unpack("<I", cmd)[0]
        crc = sum(data) & 0xFFFFFFFF if self.proto_version < 0x01000001 else 0
        hdr = struct.pack("<6I", ci, a0, a1, len(data), crc, ci ^ 0xFFFFFFFF)
        self._usb_write(hdr)
        if data:
            self._usb_write(data)

    def _recv(self):
        hdr = self._usb_read(24)
        if len(hdr) != 24:
            raise RuntimeError(f"Short ADB header ({len(hdr)} bytes): {hdr!r}")
        ci, a0, a1, dlen, crc, magic = struct.unpack("<6I", hdr)
        if magic != ((ci ^ 0xFFFFFFFF) & 0xFFFFFFFF):
            raise RuntimeError(f"Corrupt ADB header magic: cmd=0x{ci:08x} magic=0x{magic:08x}")
        if dlen > max(self.maxdata, 256 * 1024):
            raise RuntimeError(f"ADB payload length {dlen} exceeds limit {self.maxdata}")
        data = bytearray()
        while len(data) < dlen:
            chunk = self._usb_read(min(dlen - len(data), 16384))
            if not chunk:
                raise RuntimeError(f"Unexpected EOF during ADB payload read ({len(data)}/{dlen} bytes)")
            data.extend(chunk)
        if self.proto_version < 0x01000001 and (sum(data) & 0xFFFFFFFF) != crc:
            raise RuntimeError(f"ADB payload checksum mismatch: expected 0x{crc:08x}, got 0x{sum(data) & 0xFFFFFFFF:08x}")
        return struct.pack("<I", ci), a0, a1, bytes(data)

    def _connect(self):
        self._send(b"CNXN", 0x01000000, 256 * 1024, b"host::features=shell_v2,stat_v2,cmd\x00")
        for _ in range(10):
            cmd, a0, a1, data = self._recv()
            if cmd == b"CNXN":
                self.proto_version = min(a0, 0x01000000)
                self.maxdata = min(a1, 256 * 1024)
                banner = data.rstrip(b"\x00").decode("utf-8", errors="replace")
                for part in banner.split(";"):
                    if part.startswith("features="):
                        self.features.update(part[len("features="):].split(","))
                return data
            if cmd == b"AUTH":
                raise RuntimeError("Device requested ADB AUTH (not patched / unauthenticated)")
        raise RuntimeError("Timed out waiting for ADB CNXN")

    def _recv_stream(self, local_id: int):
        while True:
            cmd, a0, a1, data = self._recv()
            if a1 != local_id:
                continue
            return cmd, a0, a1, data

    def shell(self, command: str) -> tuple[bytes, bytes, int]:
        local_id = 1
        use_v2 = "shell_v2" in self.features
        service = f"shell,v2,raw:{command}\x00" if use_v2 else f"shell:{command}\x00"
        self._send(b"OPEN", local_id, 0, service.encode("utf-8"))
        out = bytearray()
        err = bytearray()
        remote_id = None
        exit_code = 0
        v2_buf = bytearray()
        saw_exit = False
        while True:
            cmd, a0, a1, data = self._recv_stream(local_id)
            if cmd == b"OKAY":
                remote_id = a0
            elif cmd == b"WRTE":
                remote_id = a0
                self._send(b"OKAY", local_id, remote_id)
                if use_v2:
                    v2_buf.extend(data)
                    while len(v2_buf) >= 5:
                        pkt_id = v2_buf[0]
                        pkt_len = struct.unpack("<I", v2_buf[1:5])[0]
                        if len(v2_buf) < 5 + pkt_len:
                            break
                        payload = bytes(v2_buf[5 : 5 + pkt_len])
                        del v2_buf[: 5 + pkt_len]
                        if pkt_id == SHELL_V2_STDOUT:
                            out.extend(payload)
                        elif pkt_id == SHELL_V2_STDERR:
                            err.extend(payload)
                        elif pkt_id == SHELL_V2_EXIT and pkt_len >= 1:
                            exit_code = payload[0]
                            saw_exit = True
                else:
                    out.extend(data)
            elif cmd == b"CLSE":
                if remote_id is None:
                    remote_id = a0
                self._send(b"CLSE", local_id, remote_id)
                break
        if use_v2 and not saw_exit:
            raise RuntimeError("ADB shell_v2 stream closed without an exit-status packet")
        return bytes(out), bytes(err), exit_code

    def _open_sync(self):
        local_id = 2
        self._send(b"OPEN", local_id, 0, b"sync:\x00")
        cmd, a0, a1, _ = self._recv_stream(local_id)
        if cmd != b"OKAY":
            raise RuntimeError(f"Failed to open sync: {cmd!r}")
        return local_id, a0

    def _sync_write(self, local_id, remote_id, payload: bytes):
        for i in range(0, len(payload), self.maxdata):
            chunk = payload[i : i + self.maxdata]
            self._send(b"WRTE", local_id, remote_id, chunk)
            while True:
                cmd, a0, a1, data = self._recv_stream(local_id)
                if cmd == b"OKAY":
                    break
                if cmd == b"WRTE":
                    self._send(b"OKAY", local_id, remote_id)
                    if data.startswith(b"FAIL"):
                        raise RuntimeError(f"Remote sync FAIL during write: {data!r}")
                    raise RuntimeError(f"Unexpected remote sync WRTE during write: {data!r}")
                if cmd == b"CLSE":
                    self._send(b"CLSE", local_id, remote_id)
                    raise RuntimeError("Sync stream closed unexpectedly during write")

    def _sync_read_stream(self, local_id, remote_id):
        while True:
            cmd, a0, a1, data = self._recv_stream(local_id)
            if cmd == b"WRTE":
                self._send(b"OKAY", local_id, remote_id)
                yield data
            elif cmd == b"CLSE":
                self._send(b"CLSE", local_id, remote_id)
                break

    def push(self, local_path: str, remote_path: str, mode: int = 0o755):
        # Open and validate local source BEFORE starting any remote sync operation
        st = os.stat(local_path)
        if not stat.S_ISREG(st.st_mode):
            raise RuntimeError(f"push only supports regular files: {local_path!r}")
        mtime = int(st.st_mtime)
        with open(local_path, "rb") as f:
            local_id, remote_id = self._open_sync()
            spec = f"{remote_path},{stat.S_IFREG | mode}".encode("utf-8")
            self._sync_write(local_id, remote_id, b"SEND" + struct.pack("<I", len(spec)) + spec)
            while True:
                blk = f.read(65536)
                if not blk:
                    break
                self._sync_write(local_id, remote_id, b"DATA" + struct.pack("<I", len(blk)) + blk)
            self._sync_write(local_id, remote_id, b"DONE" + struct.pack("<I", mtime))

            # Accumulate full sync status response across potentially split WRTE packets
            reply = bytearray()
            for chunk in self._sync_read_stream(local_id, remote_id):
                reply.extend(chunk)
                if len(reply) >= 8:
                    tag = bytes(reply[:4])
                    n = struct.unpack("<I", reply[4:8])[0]
                    if tag == b"OKAY":
                        if n != 0 or len(reply) != 8:
                            raise RuntimeError(f"Malformed sync OKAY reply: {bytes(reply)!r}")
                        self._send(b"CLSE", local_id, remote_id)
                        return
                    if tag == b"FAIL":
                        if len(reply) >= 8 + n:
                            msg = bytes(reply[8 : 8 + n]).decode("utf-8", errors="replace")
                            self._send(b"CLSE", local_id, remote_id)
                            raise RuntimeError(f"Sync SEND failed: {msg}")
                    else:
                        self._send(b"CLSE", local_id, remote_id)
                        raise RuntimeError(f"Unexpected sync SEND reply tag: {bytes(reply)!r}")
            raise RuntimeError(f"Sync stream closed before final OKAY status (received {bytes(reply)!r})")

    def pull(self, remote_path: str, local_path: str):
        local_id, remote_id = self._open_sync()
        rp = remote_path.encode("utf-8")
        self._sync_write(local_id, remote_id, b"RECV" + struct.pack("<I", len(rp)) + rp)

        dest_dir = os.path.dirname(os.path.abspath(local_path)) or "."
        tmp_fd, tmp_path = tempfile.mkstemp(dir=dest_dir, prefix=f".{os.path.basename(local_path)}.tmp.")
        buf = bytearray()
        done = False
        try:
            with os.fdopen(tmp_fd, "wb") as out:
                for chunk in self._sync_read_stream(local_id, remote_id):
                    buf.extend(chunk)
                    while len(buf) >= 8:
                        tag = bytes(buf[:4])
                        n = struct.unpack("<I", buf[4:8])[0]
                        if tag == b"DONE":
                            if len(buf) != 8:
                                raise RuntimeError(f"Trailing bytes after sync DONE: {len(buf) - 8}")
                            done = True
                            self._send(b"CLSE", local_id, remote_id)
                            break
                        if tag == b"FAIL":
                            if n > SYNC_DATA_MAX:
                                raise RuntimeError(f"Sync FAIL length {n} exceeds limit {SYNC_DATA_MAX}")
                            if len(buf) < 8 + n:
                                break
                            msg = bytes(buf[8 : 8 + n]).decode("utf-8", errors="replace")
                            raise RuntimeError(f"Sync RECV failed: {msg}")
                        if tag == b"DATA":
                            if n > SYNC_DATA_MAX:
                                raise RuntimeError(f"Sync DATA length {n} exceeds limit {SYNC_DATA_MAX}")
                            if len(buf) < 8 + n:
                                break
                            out.write(buf[8 : 8 + n])
                            del buf[: 8 + n]
                        else:
                            raise RuntimeError(f"Unexpected sync tag: {tag!r}")
                    if done:
                        break
            if not done:
                raise RuntimeError(
                    f"Truncated sync RECV transfer: stream closed before DONE ({len(buf)} unparsed trailing bytes)"
                )
            os.replace(tmp_path, local_path)
        except BaseException:
            try:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass
            raise


def main():
    args = sys.argv[1:]
    serial = None
    timeout_ms = None
    while len(args) >= 2 and args[0] in ("--serial", "--timeout"):
        if args[0] == "--serial":
            serial = args[1]
            args = args[2:]
        elif args[0] == "--timeout":
            timeout_ms = int(float(args[1]) * 1000)
            args = args[2:]
    if not args:
        print(__doc__)
        sys.exit(1)

    adb = SolisADB(timeout_ms=timeout_ms, serial=serial)
    try:
        sub = args[0]
        if sub == "shell":
            cmd = " ".join(args[1:]) if len(args) > 1 else "id"
            out, err, rc = adb.shell(cmd)
            if out:
                sys.stdout.buffer.write(out)
                sys.stdout.buffer.flush()
            if err:
                sys.stderr.buffer.write(err)
                sys.stderr.buffer.flush()
            sys.exit(rc)
        elif sub == "push" and len(args) >= 3:
            mode = int(args[3], 8) if len(args) >= 4 else 0o755
            adb.push(args[1], args[2], mode)
            print(f"Pushed {args[1]} -> {args[2]}")
        elif sub == "pull" and len(args) >= 3:
            adb.pull(args[1], args[2])
            print(f"Pulled {args[1]} -> {args[2]}")
        else:
            print(__doc__)
            sys.exit(1)
    finally:
        adb.close()


if __name__ == "__main__":
    main()
