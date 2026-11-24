#!/usr/bin/env python3
"""
Verify Alpine artefacts without apk-tools.

  apk_verify.py index <APKINDEX.tar.gz> <keys-dir>      RSA signature of the index
  apk_verify.py apk   <file.apk> <APKINDEX> <pkgname>   control hash from the index +
                                                        data hash from the control segment
An .apk / APKINDEX.tar.gz is a concatenation of gzip members:
[signature] [control] [data].  The index signature covers the bytes after the
signature member; an apk's "C:" checksum is the SHA-1 of its control member and
.PKGINFO's datahash is the SHA-256 of its data member.
"""
import base64
import hashlib
import io
import subprocess
import sys
import tarfile
import tempfile
import zlib
from pathlib import Path


def members(buf):
    """Split a byte string into its concatenated gzip members."""
    out = []
    off = 0
    while off < len(buf):
        d = zlib.decompressobj(31)
        d.decompress(buf[off:])
        used = len(buf) - off - len(d.unused_data)
        out.append(buf[off:off + used])
        off += used
    return out


def tar_first(gz):
    raw = zlib.decompress(gz, 31)
    # signature/control members are tar streams without end-of-archive blocks
    tf = tarfile.open(fileobj=io.BytesIO(raw + b"\0" * 1024))
    m = tf.next()
    return m.name, tf.extractfile(m).read(), tf


def main():
    mode = sys.argv[1]
    if mode == "index":
        buf = Path(sys.argv[2]).read_bytes()
        mem = members(buf)
        name, sig, _ = tar_first(mem[0])
        keyname = name.split(".SIGN.RSA", 1)[1].split(".", 1)[1]
        digest = "sha256" if name.startswith(".SIGN.RSA256.") else "sha1"
        key = Path(sys.argv[3]) / keyname
        rest = buf[len(mem[0]):]
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "sig").write_bytes(sig)
            (Path(t) / "data").write_bytes(rest)
            r = subprocess.run(["openssl", "dgst", f"-{digest}", "-verify", str(key), "-signature",
                                f"{t}/sig", f"{t}/data"], capture_output=True, text=True)
        print(f"index signature ({name}, key {keyname}): {r.stdout.strip() or r.stderr.strip()}")
        sys.exit(0 if r.returncode == 0 else 1)
    if mode == "apk":
        buf = Path(sys.argv[2]).read_bytes()
        mem = members(buf)
        assert len(mem) == 3, f"expected 3 gzip members, got {len(mem)}"
        want = None
        for blk in Path(sys.argv[3]).read_text(errors="replace").split("\n\n"):
            d = dict(l.split(":", 1) for l in blk.split("\n") if ":" in l)
            if d.get("P") == sys.argv[4]:
                want = d["C"]
        got = "Q1" + base64.b64encode(hashlib.sha1(mem[1]).digest()).decode()
        ok1 = got == want
        _, pkginfo, _ = tar_first(mem[1])
        datahash = [l.split("=", 1)[1].strip() for l in pkginfo.decode().split("\n") if l.startswith("datahash")][0]
        ok2 = hashlib.sha256(mem[2]).hexdigest() == datahash
        print(f"control checksum {'OK' if ok1 else 'MISMATCH'} ({got}); data sha256 {'OK' if ok2 else 'MISMATCH'}")
        sys.exit(0 if ok1 and ok2 else 1)


if __name__ == "__main__":
    main()
