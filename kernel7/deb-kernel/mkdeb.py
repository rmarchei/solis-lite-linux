#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Deterministic, zero-dependency Debian binary (.deb) package builder.

Builds policy-compliant .deb archives (standard ar archive containing
debian-binary, control.tar.gz, and data.tar.xz) on any Linux host using
Python 3 stdlib alone (no dpkg-deb or root privileges required).
"""
import argparse
import gzip
import hashlib
import io
import lzma
import os
import stat
import sys
import tarfile
from pathlib import Path


def _ar_member(name: str, payload: bytes, mtime: int) -> bytes:
    hdr = (
        f"{name:<16}"
        f"{mtime:<12d}"
        f"{0:<6d}"
        f"{0:<6d}"
        f"{'100644':<8}"
        f"{len(payload):<10d}"
        "`\n"
    ).encode("ascii")
    assert len(hdr) == 60, f"bad ar header length {len(hdr)}"
    pad = b"\n" if (len(payload) & 1) else b""
    return hdr + payload + pad


def _add_path_to_tar(tf: tarfile.TarFile, root: Path, rel: Path, mtime: int) -> None:
    full = root / rel
    arcname = "./" + rel.as_posix() if rel != Path(".") else "./"
    st = os.lstat(full)
    ti = tarfile.TarInfo(name=arcname)
    ti.uid = 0
    ti.gid = 0
    ti.uname = "root"
    ti.gname = "root"
    ti.mtime = mtime
    ti.mode = stat.S_IMODE(st.st_mode)
    if stat.S_ISDIR(st.st_mode):
        ti.type = tarfile.DIRTYPE
        ti.size = 0
        tf.addfile(ti)
    elif stat.S_ISLNK(st.st_mode):
        ti.type = tarfile.SYMTYPE
        ti.linkname = os.readlink(full)
        ti.size = 0
        tf.addfile(ti)
    elif stat.S_ISREG(st.st_mode):
        ti.type = tarfile.REGTYPE
        ti.size = st.st_size
        with open(full, "rb") as fh:
            tf.addfile(ti, fh)
    else:
        sys.exit(f"unsupported file type in package tree: {full}")


def _walk_sorted(root: Path, exclude_top: set[str]) -> list[Path]:
    out = [Path(".")]
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        if rel_dir == Path("."):
            dirnames[:] = [d for d in dirnames if d not in exclude_top]
        dirnames.sort()
        filenames.sort()
        for d in dirnames:
            out.append(rel_dir / d)
        for f in filenames:
            out.append(rel_dir / f)
    return out


def _build_tar(root: Path, entries: list[Path], mtime: int, fmt=tarfile.GNU_FORMAT) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=fmt) as tf:
        for rel in entries:
            _add_path_to_tar(tf, root, rel, mtime)
    return buf.getvalue()


def _gzip_deterministic(raw: bytes, mtime: int) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=mtime) as gz:
        gz.write(raw)
    return buf.getvalue()


def build_deb(stage_dir: Path, output: Path, mtime: int, compress: str) -> None:
    debian_dir = stage_dir / "DEBIAN"
    control_path = debian_dir / "control"
    if not control_path.is_file():
        sys.exit(f"missing {control_path}")

    data_entries = _walk_sorted(stage_dir, exclude_top={"DEBIAN"})

    # Compute Installed-Size (KiB, 1024-byte blocks) and md5sums over regular files
    total_kib = 0
    md5_lines = []
    for rel in data_entries:
        if rel == Path("."):
            continue
        full = stage_dir / rel
        st = os.lstat(full)
        if stat.S_ISREG(st.st_mode):
            total_kib += (st.st_size + 1023) // 1024
            h = hashlib.md5(full.read_bytes()).hexdigest()
            md5_lines.append(f"{h}  {rel.as_posix()}\n")
        elif stat.S_ISDIR(st.st_mode):
            total_kib += 1

    # Inject Installed-Size into control if absent
    ctrl_text = control_path.read_text(encoding="utf-8")
    if not ctrl_text.endswith("\n"):
        ctrl_text += "\n"
    if not any(line.startswith("Installed-Size:") for line in ctrl_text.splitlines()):
        ctrl_text += f"Installed-Size: {total_kib}\n"

    # Build control.tar.gz in memory without mutating stage_dir
    ctrl_buf = io.BytesIO()
    with tarfile.open(fileobj=ctrl_buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        root_ti = tarfile.TarInfo(name="./")
        root_ti.type = tarfile.DIRTYPE
        root_ti.mode = 0o755
        root_ti.uid = 0
        root_ti.gid = 0
        root_ti.uname = "root"
        root_ti.gname = "root"
        root_ti.mtime = mtime
        tf.addfile(root_ti)

        ctrl_files: dict[str, tuple[int, bytes]] = {}
        for p in sorted(debian_dir.iterdir()):
            if not p.is_file():
                continue
            mode = stat.S_IMODE(os.lstat(p).st_mode)
            if p.name == "control":
                ctrl_files[p.name] = (0o644, ctrl_text.encode("utf-8"))
            else:
                ctrl_files[p.name] = (mode, p.read_bytes())
        if md5_lines and "md5sums" not in ctrl_files:
            ctrl_files["md5sums"] = (0o644, "".join(md5_lines).encode("utf-8"))

        for name in sorted(ctrl_files):
            mode, content = ctrl_files[name]
            ti = tarfile.TarInfo(name=f"./{name}")
            ti.type = tarfile.REGTYPE
            ti.mode = mode
            ti.uid = 0
            ti.gid = 0
            ti.uname = "root"
            ti.gname = "root"
            ti.mtime = mtime
            ti.size = len(content)
            tf.addfile(ti, io.BytesIO(content))

    control_tar_gz = _gzip_deterministic(ctrl_buf.getvalue(), mtime)
    data_tar = _build_tar(stage_dir, data_entries, mtime)
    if compress == "xz":
        data_member = "data.tar.xz"
        data_payload = lzma.compress(data_tar, format=lzma.FORMAT_XZ, preset=6)
    elif compress == "gz":
        data_member = "data.tar.gz"
        data_payload = _gzip_deterministic(data_tar, mtime)
    else:
        sys.exit(f"unsupported compression: {compress}")

    ar_bytes = (
        b"!<arch>\n"
        + _ar_member("debian-binary", b"2.0\n", mtime)
        + _ar_member("control.tar.gz", control_tar_gz, mtime)
        + _ar_member(data_member, data_payload, mtime)
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    tmp.write_bytes(ar_bytes)
    os.chmod(tmp, 0o644)
    os.replace(tmp, output)
    print(f"wrote {output}: {len(ar_bytes)} bytes, sha256 {hashlib.sha256(ar_bytes).hexdigest()}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Deterministic zero-dependency .deb builder")
    ap.add_argument("stage_dir", type=Path, help="Staging directory containing DEBIAN/control and files")
    ap.add_argument("output", type=Path, help="Output .deb path")
    ap.add_argument(
        "--mtime",
        type=int,
        default=int(os.environ.get("SOURCE_DATE_EPOCH", "1795478400")),
        help="Deterministic Unix timestamp (defaults to SOURCE_DATE_EPOCH)",
    )
    ap.add_argument(
        "--compress",
        choices=("xz", "gz"),
        default="xz",
        help="data.tar compression (default: xz)",
    )
    args = ap.parse_args()
    build_deb(args.stage_dir, args.output, args.mtime, args.compress)


if __name__ == "__main__":
    main()
