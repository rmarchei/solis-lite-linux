#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Signed static Debian apt repository for the Skyroam Solis Lite packages.

  build         write pool/main/, dists/<suite>/ (Packages, Release, InRelease,
                Release.gpg), solis-archive-keyring.pgp and index.html from .deb
                files (either merging an existing repo via --merge, or keeping
                only the new release with monotonic Date via --date-from)
  prune-latest  republish only the single newest release from a verified
                existing repository (keeping its signed .deb files verbatim)
  verify        check the signatures, every Release hash and every pool file
  fetch         download a published repository through its signed InRelease

Python 3 stdlib plus gpg and gpgv; no dpkg or apt tools needed.
"""
import argparse
import calendar
import functools
import gzip
import hashlib
import html
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "https://rmarchei.github.io/solis-lite-linux/"
DEFAULT_EPOCH = 1795478400
ORIGIN = "Solis Lite Linux"
DESCRIPTION = "Debian packages for the Skyroam Solis Lite (MT6739)"
COMPONENT = "main"
POOL = "pool/main"
KEYRING = "solis-archive-keyring.pgp"
# OpenPGP hash ids apt (sqv) accepts for repository signatures: SHA256, SHA384, SHA512
SIG_HASHES = {"8", "9", "10"}

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
VERSION_RE = re.compile(r"^(?:[0-9]+:)?[A-Za-z0-9][A-Za-z0-9.+~-]*$")
ARCH_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
POOL_RE = re.compile(r"^pool/main/[A-Za-z0-9][A-Za-z0-9.+~_-]*\.deb$")
INDEX_RE = re.compile(r"^[a-z0-9-]+/binary-[a-z0-9-]+/Packages(?:\.gz)?$")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class RepoError(Exception):
    pass


def die(msg: str):
    raise RepoError(msg)


# ---------------------------------------------------------------------------
# Debian control data and versions
# ---------------------------------------------------------------------------
def parse_stanza(text: str, what: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    key = None
    for line in text.splitlines():
        if not line.strip():
            continue
        if line[0] in " \t":
            if key is None:
                die(f"{what}: continuation line before any field")
            fields[key] += "\n" + line
            continue
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or not key or key in fields:
            die(f"{what}: bad field line {line!r}")
        fields[key] = value.strip()
    return fields


def parse_stanzas(text: str, what: str) -> list[dict[str, str]]:
    return [parse_stanza(s, what) for s in re.split(r"\n[ \t]*\n", text) if s.strip()]


def format_stanza(fields: dict[str, str]) -> str:
    out = []
    for key, value in fields.items():
        out.append(f"{key}:{value}" if not value or value.startswith("\n") else f"{key}: {value}")
    return "\n".join(out) + "\n"


def _order(c: str) -> int:
    if c.isdigit():
        return 0
    if c.isalpha():
        return ord(c)
    if c == "~":
        return -1
    return ord(c) + 256


def _verrevcmp(a: str, b: str) -> int:
    i = j = 0
    while i < len(a) or j < len(b):
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ac = _order(a[i]) if i < len(a) else 0
            bc = _order(b[j]) if j < len(b) else 0
            if ac != bc:
                return ac - bc
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        first = 0
        while i < len(a) and a[i].isdigit() and j < len(b) and b[j].isdigit():
            if not first:
                first = ord(a[i]) - ord(b[j])
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if first:
            return first
    return 0


def _split_version(v: str) -> tuple[int, str, str]:
    epoch, _, rest = v.partition(":") if ":" in v else ("0", "", v)
    upstream, _, revision = rest.rpartition("-") if "-" in rest else (rest, "", "")
    return int(epoch), upstream, revision


def version_cmp(a: str, b: str) -> int:
    ea, ua, ra = _split_version(a)
    eb, ub, rb = _split_version(b)
    if ea != eb:
        return ea - eb
    return _verrevcmp(ua, ub) or _verrevcmp(ra, rb)


def deb_control(raw: bytes, what: str) -> str:
    if raw[:8] != b"!<arch>\n":
        die(f"{what}: not a Debian (ar) archive")
    pos = 8
    while pos + 60 <= len(raw):
        hdr = raw[pos:pos + 60]
        name = hdr[:16].decode("ascii", "replace").strip().rstrip("/")
        try:
            size = int(hdr[48:58].decode("ascii").strip())
        except ValueError:
            die(f"{what}: bad ar member header")
        payload = raw[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)
        if not name.startswith("control.tar"):
            continue
        mode = {"control.tar": "r:", "control.tar.gz": "r:gz", "control.tar.xz": "r:xz"}.get(name)
        if mode is None:
            die(f"{what}: unsupported member {name}")
        try:
            with tarfile.open(fileobj=io.BytesIO(payload), mode=mode) as tf:
                for m in tf.getmembers():
                    if m.name in ("./control", "control") and m.isfile():
                        return tf.extractfile(m).read().decode("utf-8")
        except (tarfile.TarError, EOFError, OSError, UnicodeDecodeError) as e:
            die(f"{what}: unreadable {name}: {e}")
        die(f"{what}: no control file in {name}")
    die(f"{what}: no control.tar member")


class Deb:
    def __init__(self, path: Path):
        raw = path.read_bytes()
        self.path = path
        self.fields = parse_stanza(deb_control(raw, str(path)), str(path))
        for f in ("Package", "Version", "Architecture"):
            if f not in self.fields:
                die(f"{path}: control has no {f} field")
        for f in ("Filename", "Size", "MD5sum", "SHA1", "SHA256"):
            if f in self.fields:
                die(f"{path}: control must not set {f}")
        self.package = self.fields["Package"]
        self.version = self.fields["Version"]
        self.arch = self.fields["Architecture"]
        if not NAME_RE.match(self.package):
            die(f"{path}: bad package name {self.package!r}")
        if not VERSION_RE.match(self.version):
            die(f"{path}: bad version {self.version!r}")
        if not ARCH_RE.match(self.arch):
            die(f"{path}: bad architecture {self.arch!r}")
        self.filename = f"{POOL}/{self.package}_{self.version.split(':', 1)[-1]}_{self.arch}.deb"
        self.size = len(raw)
        self.md5 = hashlib.md5(raw).hexdigest()
        self.sha256 = hashlib.sha256(raw).hexdigest()

    def stanza(self) -> str:
        fields = dict(self.fields)
        fields.update(Filename=self.filename, Size=str(self.size), MD5sum=self.md5, SHA256=self.sha256)
        return format_stanza(fields)


def deb_sort_key():
    def cmp(a: Deb, b: Deb) -> int:
        if (a.package, a.arch) != (b.package, b.arch):
            return -1 if (a.package, a.arch) < (b.package, b.arch) else 1
        return version_cmp(a.version, b.version)
    return functools.cmp_to_key(cmp)


# ---------------------------------------------------------------------------
# Release files
# ---------------------------------------------------------------------------
def release_date(epoch: int) -> str:
    t = time.gmtime(epoch)
    return (f"{DAYS[t.tm_wday]}, {t.tm_mday:02d} {MONTHS[t.tm_mon - 1]} {t.tm_year} "
            f"{t.tm_hour:02d}:{t.tm_min:02d}:{t.tm_sec:02d} UTC")


def parse_release_date(value: str, what: str) -> int:
    m = re.match(r"^[A-Z][a-z]{2}, (\d{1,2}) ([A-Z][a-z]{2}) (\d{4}) (\d{2}):(\d{2}):(\d{2}) (?:UTC|GMT|\+0000)$", value)
    if not m or m.group(2) not in MONTHS:
        die(f"{what}: bad Date {value!r}")
    day, mon, year, hh, mm, ss = m.groups()
    return calendar.timegm((int(year), MONTHS.index(mon) + 1, int(day), int(hh), int(mm), int(ss)))


def parse_sums(value: str, what: str) -> dict[str, tuple[int, str]]:
    sums = {}
    for line in value.splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 3 or not parts[1].isdigit() or not INDEX_RE.match(parts[2]) or parts[2] in sums:
            die(f"{what}: bad checksum line {line!r}")
        sums[parts[2]] = (int(parts[1]), parts[0].lower())
    return sums


def parse_release(text: str, suite: str, what: str) -> dict:
    rel = parse_stanza(text, what)
    for f in ("Suite", "Codename", "Date", "Architectures", "Components", "MD5Sum", "SHA256"):
        if f not in rel:
            die(f"{what}: no {f} field")
    if rel["Suite"] != suite or rel["Codename"] != suite:
        die(f"{what}: Suite/Codename {rel['Suite']}/{rel['Codename']}, expected {suite}")
    md5 = parse_sums(rel["MD5Sum"], what)
    sha = parse_sums(rel["SHA256"], what)
    if not sha or md5.keys() != sha.keys():
        die(f"{what}: MD5Sum and SHA256 must list the same files")
    for path in sha:
        if md5[path][0] != sha[path][0]:
            die(f"{what}: {path}: MD5Sum and SHA256 disagree on the size")
    archs = rel["Architectures"].split()
    comps = rel["Components"].split()
    if comps != [COMPONENT] or "all" not in archs:
        die(f"{what}: expected component {COMPONENT} and architecture all")
    for a in archs:
        for name in ("Packages", "Packages.gz"):
            if f"{COMPONENT}/binary-{a}/{name}" not in sha:
                die(f"{what}: does not list {COMPONENT}/binary-{a}/{name}")
    return {"date": parse_release_date(rel["Date"], what), "archs": archs, "md5": md5, "sha256": sha}


# ---------------------------------------------------------------------------
# gpg and gpgv
# ---------------------------------------------------------------------------
def run(cmd: list[str], *, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, input=stdin, capture_output=True)
    except FileNotFoundError:
        die(f"{cmd[0]} is not installed")


def gpgv(keyring: Path, args: list[str], what: str) -> bytes:
    # an empty home: no trustedkeys.kbx of the caller may vouch for a signature
    with tempfile.TemporaryDirectory() as home:
        p = run(["gpgv", "--homedir", home, "--status-fd", "2", "--keyring", str(keyring.resolve()), *args])
    err = p.stderr.decode("utf-8", "replace")
    status = [line.split()[1:] for line in err.splitlines() if line.startswith("[GNUPG:] ")]
    names = {s[0] for s in status if s}
    valid = [s for s in status if s and s[0] == "VALIDSIG"]
    bad = names & {"BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG", "NO_PUBKEY", "FAILURE"}
    if p.returncode != 0 or "GOODSIG" not in names or not valid or bad:
        die(f"{what}: signature verification failed\n{err.strip()}")
    for s in valid:
        if len(s) < 11 or s[8] not in SIG_HASHES:
            die(f"{what}: signed with a hash apt refuses (OpenPGP hash id {s[8] if len(s) > 8 else '?'})")
    return p.stdout


def _inrelease_matches_release(inrel: bytes, rel: bytes) -> bool:
    """GnuPG <=2.4.4 and >=2.4.8 differ by the single final LF before the
    clearsign armor line (RFC 4880 s7.1); accept exact match or that single LF."""
    return inrel == rel or (rel.endswith(b"\n") and inrel == rel[:-1])


class Signer:
    def __init__(self, key: str, passphrase: str | None):
        self.passphrase = passphrase or None
        p = run(["gpg", "--batch", "--with-colons", "--list-secret-keys", "--", key])
        lines = p.stdout.decode("utf-8", "replace").splitlines()
        secs = [i for i, line in enumerate(lines) if line.startswith("sec:")]
        if p.returncode != 0 or not secs:
            die(f"no secret key {key!r} in the gpg keyring")
        if len(secs) != 1:
            die(f"--gpg-key {key!r} matches {len(secs)} secret keys; give its fingerprint")
        sec = lines[secs[0]].split(":")
        if sec[1] in ("e", "r", "d", "i"):
            die(f"secret key {key!r} is expired, revoked, disabled or invalid")
        if "S" not in sec[11]:
            die(f"secret key {key!r} has no usable signing key")
        fprs = [line.split(":")[9] for line in lines[secs[0]:] if line.startswith("fpr:")]
        if not fprs:
            die(f"secret key {key!r} has no fingerprint")
        self.fpr = fprs[0]
        p = run(["gpg", "--batch", "--export", "--export-options", "export-minimal", self.fpr])
        if p.returncode != 0 or not p.stdout:
            die(f"cannot export the public key {self.fpr}\n{p.stderr.decode('utf-8', 'replace').strip()}")
        self.keyring = p.stdout

    def _gpg(self, args: list[str]) -> None:
        cmd = ["gpg", "--batch", "--no-tty", "--yes", "--local-user", self.fpr, "--digest-algo", "SHA512"]
        stdin = None
        if self.passphrase:
            cmd += ["--pinentry-mode", "loopback", "--passphrase-fd", "0"]
            stdin = self.passphrase.encode("utf-8") + b"\n"
        p = run(cmd + args, stdin=stdin)
        if p.returncode != 0:
            die(f"gpg signing failed\n{p.stderr.decode('utf-8', 'replace').strip()}")

    def sign(self, dist: Path, keyring: Path) -> None:
        release = dist / "Release"
        self._gpg(["--clearsign", "--output", str(dist / "InRelease"), str(release)])
        self._gpg(["--armor", "--detach-sign", "--output", str(dist / "Release.gpg"), str(release)])
        if not _inrelease_matches_release(gpgv(keyring, ["--output", "-", str(dist / "InRelease")], "InRelease"), release.read_bytes()):
            die("InRelease does not sign the text of Release")
        gpgv(keyring, [str(dist / "Release.gpg"), str(release)], "Release.gpg")


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------
def write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, 0o644)


def gzip_bytes(data: bytes, mtime: int) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=mtime) as gz:
        gz.write(data)
    return buf.getvalue()


def source_date_epoch() -> int:
    value = os.environ.get("SOURCE_DATE_EPOCH", "")
    if not value:
        return DEFAULT_EPOCH
    if not value.isdigit():
        die(f"SOURCE_DATE_EPOCH {value!r} is not a Unix timestamp")
    return int(value)


def index_html(debs: list[Deb], url: str, suite: str, arch: str, date: str, fpr: str | None) -> bytes:
    e = html.escape
    if fpr:
        groups = " ".join(fpr[i:i + 4] for i in range(0, len(fpr), 4))
        key = (f'<p>Signing key: <code>{e(groups)}</code> '
               f'(<a href="{KEYRING}">{KEYRING}</a>). Check this fingerprint before trusting it.</p>')
    else:
        key = "<p><strong>Unsigned local dry run: apt will refuse this repository.</strong></p>"
    rows = "\n".join(
        f'<tr><td><a href="{e(d.filename)}">{e(d.package)}</a></td><td>{e(d.version)}</td>'
        f"<td>{e(d.arch)}</td><td>{d.size}</td></tr>"
        for d in debs
    )
    kr = [d for d in debs if d.package == "solis-archive-keyring"]
    if kr:
        latest_kr = kr[-1]
        setup = (
            f"curl -fsSLo /tmp/solis-archive-keyring.deb {e(url)}{e(latest_kr.filename)}\n"
            f"sudo dpkg -i /tmp/solis-archive-keyring.deb\n"
            f"rm -f /tmp/solis-archive-keyring.deb\n"
            f"sudo apt update && sudo apt install linux-image-solis solis-system"
        )
    else:
        setup = (
            f"sudo curl -fsSLo /usr/share/keyrings/{KEYRING} {e(url)}{KEYRING}\n"
            f"sudo cp /usr/share/solis-system/solis-apt.sources.example /etc/apt/sources.list.d/solis.sources\n"
            f"sudo apt update"
        )
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(ORIGIN)} apt repository</title>
<style>body{{font-family:sans-serif;max-width:64em;margin:2em auto;padding:0 1em}}pre{{background:#eee;padding:1em;overflow-x:auto}}th,td{{padding:.2em .8em;text-align:left}}</style>
</head>
<body>
<h1>{e(ORIGIN)} apt repository</h1>
<p>{e(DESCRIPTION)}: Debian {e(suite)} {e(arch)} kernels, solis-system and solis-archive-keyring. Updated {e(date)}.</p>
{key}
<h2>Use it on the Solis Lite</h2>
<pre>{setup}</pre>
<h2>Packages</h2>
<table>
<tr><th>Package</th><th>Version</th><th>Architecture</th><th>Size</th></tr>
{rows}
</table>
</body>
</html>
"""
    return page.encode("utf-8")


def check_target(out: Path, suite: str) -> None:
    if not out.exists():
        return
    if not out.is_dir():
        die(f"--repo {out}: not a directory")
    if any(out.iterdir()) and not (out / "dists" / suite / "Release").is_file():
        die(f"--repo {out}: not empty and not an apt repository; refusing to replace it")


def cmd_build(args) -> None:
    key = args.gpg_key or None
    if args.unsigned and (key or args.require_sign):
        die("--unsigned conflicts with --gpg-key and --require-sign")
    if args.require_sign and not key:
        die("--require-sign: no signing key given (--gpg-key is missing or empty)")
    if not args.unsigned and not key:
        die("choose --gpg-key KEY to sign the repository, or --unsigned for a local dry run")
    if args.merge and args.date_from:
        die("--merge and --date-from are mutually exclusive")
    if not ARCH_RE.match(args.arch) or args.arch == "all":
        die(f"bad --arch {args.arch!r}")
    passphrase = os.environ.get(args.passphrase_env, "") if args.passphrase_env else ""
    signer = Signer(key, passphrase) if key else None

    out = args.repo.absolute()
    check_target(out, args.suite)
    epoch = source_date_epoch()

    debs: list[Deb] = []
    date_src = args.merge or args.date_from
    if date_src:
        flag = "--merge" if args.merge else "--date-from"
        if not date_src.is_dir():
            die(f"{flag} {date_src}: not a directory")
        prev = date_src / "dists" / args.suite / "Release"
        if prev.is_file():
            # apt ignores a Release older than the one it has
            epoch = max(epoch, parse_release(prev.read_text(encoding="utf-8"), args.suite, str(prev))["date"])
    if args.merge:
        debs += [Deb(p) for p in sorted((args.merge / POOL).glob("*.deb"))]
    debs += [Deb(p) for p in args.debs]

    pool: dict[str, Deb] = {}
    for d in debs:
        if d.arch not in (args.arch, "all"):
            die(f"{d.path}: architecture {d.arch} is neither {args.arch} nor all")
        old = pool.get(d.filename)
        if old is None:
            pool[d.filename] = d
        elif old.sha256 != d.sha256:
            die(f"{d.filename}: {old.path} and {d.path} differ; a changed package needs a new version")
    if not pool:
        die("no packages to publish")
    ordered = sorted(pool.values(), key=deb_sort_key())

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out.name}.new-", dir=out.parent))
    try:
        os.chmod(tmp, 0o755)
        for d in ordered:
            dst = tmp / d.filename
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(d.path, dst)
            os.chmod(dst, 0o644)
            if hashlib.sha256(dst.read_bytes()).hexdigest() != d.sha256:
                die(f"{d.path}: changed while it was copied")

        dist = tmp / "dists" / args.suite
        indices = {}
        for a in ("all", args.arch):
            # the arch index also lists Architecture: all packages
            # (No-Support-for-Architecture-all), as the Debian archive does
            data = "\n".join(d.stanza() for d in ordered if d.arch in (a, "all")).encode("utf-8")
            indices[f"{COMPONENT}/binary-{a}/Packages"] = data
            indices[f"{COMPONENT}/binary-{a}/Packages.gz"] = gzip_bytes(data, epoch)
        for rel, data in indices.items():
            write_file(dist / rel, data)

        names = sorted(indices)
        date = release_date(epoch)
        lines = [
            f"Origin: {ORIGIN}",
            f"Label: {ORIGIN}",
            f"Suite: {args.suite}",
            f"Codename: {args.suite}",
            f"Date: {date}",
            f"Architectures: all {args.arch}",
            f"Components: {COMPONENT}",
            f"Description: {DESCRIPTION}",
            "No-Support-for-Architecture-all: Packages",
            "MD5Sum:",
            *(f" {hashlib.md5(indices[n]).hexdigest()} {len(indices[n])} {n}" for n in names),
            "SHA256:",
            *(f" {hashlib.sha256(indices[n]).hexdigest()} {len(indices[n])} {n}" for n in names),
        ]
        write_file(dist / "Release", ("\n".join(lines) + "\n").encode("utf-8"))

        url = args.url.rstrip("/") + "/"
        if signer:
            write_file(tmp / KEYRING, signer.keyring)
            signer.sign(dist, tmp / KEYRING)
        write_file(tmp / "index.html", index_html(ordered, url, args.suite, args.arch, date,
                                                  signer.fpr if signer else None))

        old = None
        if out.exists():
            old = Path(tempfile.mkdtemp(prefix=f".{out.name}.old-", dir=out.parent))
            os.rename(out, old)
        os.rename(tmp, out)
        if old:
            shutil.rmtree(old)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)

    counts = {a: sum(1 for d in ordered if d.arch == a) for a in (args.arch, "all")}
    mode = f"signed by {signer.fpr}" if signer else "UNSIGNED (local dry run)"
    print(f"wrote apt repository {out}: {len(ordered)} packages "
          f"({counts[args.arch]} {args.arch}, {counts['all']} all), {mode}")


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------
def verify_repo(repo: Path, suite: str, keyring: Path | None) -> tuple[int, int]:
    """Signatures (with a keyring), every index Release lists, every pool file
    Packages lists, and nothing else in the pool: (packages, indices)."""
    dist = repo / "dists" / suite
    release = dist / "Release"
    if not release.is_file():
        die(f"{release}: missing")
    text = release.read_bytes()
    if keyring:
        for f in ("InRelease", "Release.gpg"):
            if not (dist / f).is_file():
                die(f"{dist / f}: missing")
        if not _inrelease_matches_release(gpgv(keyring, ["--output", "-", str(dist / "InRelease")], "InRelease"), text):
            die("InRelease does not sign the text of Release")
        gpgv(keyring, [str(dist / "Release.gpg"), str(release)], "Release.gpg")
    rel = parse_release(text.decode("utf-8"), suite, str(release))

    for path, (size, sha) in rel["sha256"].items():
        f = dist / path
        if not f.is_file():
            die(f"{f}: listed in Release but missing")
        data = f.read_bytes()
        if (len(data) != size or hashlib.sha256(data).hexdigest() != sha
                or hashlib.md5(data).hexdigest() != rel["md5"][path][1]):
            die(f"{f}: size or hash differs from Release")

    referenced: dict[str, str] = {}
    for a in rel["archs"]:
        base = dist / COMPONENT / f"binary-{a}"
        plain = (base / "Packages").read_bytes()
        if gzip.decompress((base / "Packages.gz").read_bytes()) != plain:
            die(f"{base}: Packages.gz and Packages differ")
        for st in parse_stanzas(plain.decode("utf-8"), str(base / "Packages")):
            fn = st.get("Filename", "")
            if not POOL_RE.match(fn) or ".." in fn:
                die(f"{base}/Packages: bad Filename {fn!r}")
            if st.get("Architecture") not in ((a,) if a == "all" else (a, "all")):
                die(f"{base}/Packages: {fn} has architecture {st.get('Architecture')}")
            f = repo / fn
            if not f.is_file():
                die(f"{f}: listed in {base}/Packages but missing")
            data = f.read_bytes()
            if (st.get("Size") != str(len(data)) or st.get("SHA256") != hashlib.sha256(data).hexdigest()
                    or st.get("MD5sum") != hashlib.md5(data).hexdigest()):
                die(f"{f}: size or hash differs from {base}/Packages")
            if referenced.setdefault(fn, st["SHA256"]) != st["SHA256"]:
                die(f"{fn}: listed with different hashes")
    on_disk = {f"{POOL}/{p.name}" for p in (repo / POOL).iterdir()} if (repo / POOL).is_dir() else set()
    if on_disk != set(referenced):
        die(f"pool and Packages disagree: {sorted(on_disk ^ set(referenced))}")
    return len(referenced), len(rel["sha256"])


def cmd_verify(args) -> None:
    if bool(args.keyring) == bool(args.unsigned):
        die("give --keyring KEYRING, or --unsigned for an unsigned dry-run repository")
    n, idx = verify_repo(args.repo, args.suite, args.keyring)
    mode = "signatures good" if args.keyring else "unsigned"
    print(f"verified apt repository {args.repo}: {n} packages, {idx} indices, {mode}")


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------
def http_get(url: str, missing_ok: bool = False) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "solis-apt-repo"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404 and missing_ok:
            return None
        die(f"GET {url}: HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        die(f"GET {url}: {e}")


def cmd_fetch(args) -> None:
    """The published repository, as it is signed: InRelease, Release and
    Release.gpg (both signatures checked, the same text), every index Release
    lists and every pool file the Packages indices list, each checked against
    its hash, then all of it verified again where it was written.  A site
    with no repository (InRelease: HTTP 404) is an error unless --allow-empty
    (only for the very first publication): then an empty pool."""
    base = args.url.rstrip("/") + "/"
    if not base.startswith(("https://", "http://")):
        die(f"--url {args.url}: not an http(s) URL")
    out = args.out
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        die(f"--out {out}: must be a new or empty directory")
    # the pages CDN may still serve an index it cached before the last deploy
    fresh = f"?{time.time_ns()}"
    dist_url = f"{base}dists/{args.suite}/"
    signed = http_get(dist_url + "InRelease" + fresh, missing_ok=True)
    if signed is None:
        if not args.allow_empty:
            die(f"no repository published at {base} (InRelease: HTTP 404); "
                "--allow-empty is only for the very first publication")
        (out / POOL).mkdir(parents=True, exist_ok=True)
        print(f"no repository published at {base} yet: an empty one (--allow-empty)")
        return
    plain = http_get(dist_url + "Release" + fresh)
    detached = http_get(dist_url + "Release.gpg" + fresh)
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        (t / "InRelease").write_bytes(signed)
        (t / "Release").write_bytes(plain)
        (t / "Release.gpg").write_bytes(detached)
        text = gpgv(args.keyring, ["--output", "-", str(t / "InRelease")], f"{dist_url}InRelease")
        if not _inrelease_matches_release(text, plain):
            die(f"{dist_url}: InRelease and Release differ (a deploy in progress? fetch again)")
        gpgv(args.keyring, [str(t / "Release.gpg"), str(t / "Release")], f"{dist_url}Release.gpg")
    rel = parse_release(text.decode("utf-8"), args.suite, f"{dist_url}InRelease")

    dist = out / "dists" / args.suite
    wanted: dict[str, tuple[int, str]] = {}
    for path, (size, sha) in sorted(rel["sha256"].items()):
        data = http_get(dist_url + path + fresh)
        if (len(data) != size or hashlib.sha256(data).hexdigest() != sha
                or hashlib.md5(data).hexdigest() != rel["md5"][path][1]):
            die(f"{dist_url}{path}: size or hash differs from the signed Release")
        write_file(dist / path, data)
        if not path.endswith("/Packages"):
            continue
        for st in parse_stanzas(data.decode("utf-8"), dist_url + path):
            fn = st.get("Filename", "")
            if not POOL_RE.match(fn) or ".." in fn or not st.get("Size", "").isdigit() or "SHA256" not in st:
                die(f"{dist_url}{path}: bad entry {fn!r}")
            entry = (int(st["Size"]), st["SHA256"].lower())
            if wanted.setdefault(fn, entry) != entry:
                die(f"{fn}: listed with different hashes")
    if not wanted:
        die(f"{base}: the signed Packages list no package")

    for fn, (size, sha) in sorted(wanted.items()):
        data = http_get(base + fn)
        if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
            die(f"{base}{fn}: size or hash differs from the signed Packages")
        write_file(out / fn, data)
    write_file(dist / "InRelease", signed)
    write_file(dist / "Release", plain)
    write_file(dist / "Release.gpg", detached)
    n, _ = verify_repo(out, args.suite, args.keyring)
    print(f"fetched {n} packages from {base}, verified against {args.keyring}")


# Packages whose version is pinned independently of the Solis release revision
# and may stay byte-identical across releases when their payload has not changed.
UNCHANGED_OK_PACKAGES = frozenset({"solis-archive-keyring"})


def cmd_check_upgrade(args) -> None:
    """Every new package must be strictly newer than each version of it that is
    already published (same name and architecture): apt then upgrades to it,
    and nothing published is shadowed or replaced.  Packages in
    UNCHANGED_OK_PACKAGES (currently solis-archive-keyring) may keep their
    highest published version when the .deb is byte-for-byte identical,
    provided at least one other package in the batch is newer.  The published
    repository is verified first (a fetch --out, signatures and all); an empty
    one only with --allow-empty.  Two new packages of the same name and
    architecture are refused."""
    published: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    if args.allow_empty and args.repo.is_dir() and not (args.repo / "dists").exists() \
            and not any((args.repo / POOL).glob("*")):
        print(f"check-upgrade: {args.repo} is empty (--allow-empty): the first publication")
    else:
        verify_repo(args.repo, args.suite, args.keyring)
        pool = args.repo / POOL
        debs = sorted(pool.glob("*.deb")) if pool.is_dir() else []
        if not debs:
            die(f"{args.repo}: no published package (an empty pool needs --allow-empty)")
        for f in debs:
            d = Deb(f)
            published.setdefault((d.package, d.arch), []).append((d.version, d.filename, d.sha256))
    bad = []
    seen: dict[tuple[str, str], Path] = {}
    upgraded = 0
    unchanged: list[str] = []
    for path in args.debs:
        d = Deb(path)
        if (d.package, d.arch) in seen:
            bad.append(f"{d.package} ({d.arch}) twice: {seen[(d.package, d.arch)]} and {path}")
        seen[(d.package, d.arch)] = path
        # Also compare against arch='all' (or any arch when d.arch == 'all') so
        # an Architecture: all -> armhf package transition still enforces monotonic versions.
        old_entries: list[tuple[str, str, str, str]] = []
        for (pkg_name, pkg_arch), entries in published.items():
            if pkg_name != d.package:
                continue
            if pkg_arch == d.arch or d.arch == "all" or pkg_arch == "all":
                for ver, fn, sha in entries:
                    old_entries.append((pkg_arch, ver, fn, sha))
        matched_same = False
        pkg_bad = False
        for old_arch, old_ver, old_fn, old_sha in old_entries:
            cmp = version_cmp(d.version, old_ver)
            if cmp < 0:
                bad.append(f"{d.package} {d.version} ({d.arch}) is older than the published {old_ver} ({old_arch})")
                pkg_bad = True
            elif cmp == 0:
                if (d.package in UNCHANGED_OK_PACKAGES and d.arch == old_arch
                        and d.version == old_ver and d.filename == old_fn and d.sha256 == old_sha):
                    matched_same = True
                elif d.package in UNCHANGED_OK_PACKAGES:
                    bad.append(
                        f"{d.package} {d.version} ({d.arch}) matches published {old_ver} ({old_arch}) "
                        f"with different content (bump {d.package}/VERSION)"
                    )
                    pkg_bad = True
                else:
                    bad.append(f"{d.package} {d.version} ({d.arch}) is not newer than the published {old_ver}")
                    pkg_bad = True
        if not pkg_bad:
            if matched_same:
                unchanged.append(f"{d.package}={d.version}")
            else:
                upgraded += 1
    if published and not bad and upgraded == 0:
        bad.append("no package is newer than the published repository")
    if bad:
        die("not an upgrade of the published repository: " + "; ".join(bad))
    if unchanged:
        print(f"check-upgrade: {upgraded} newer, {len(unchanged)} unchanged ({', '.join(unchanged)})")
    else:
        print(f"check-upgrade: {len(args.debs)} packages, each newer than every published version of it")


def _solis_rev(ver: str) -> str | None:
    m = re.search(r"[+-]solis([0-9]+)$", ver)
    return m.group(1) if m else None


def cmd_prune_latest(args) -> None:
    """Republish only the single newest unified Solis release
    (solis-archive-keyring, solis-system, linux-image-solis, and the exact
    linux-image-<krel> it depends on) verbatim from a verified existing
    repository. Refuses mixed-revision pools or legacy split layouts whose
    dependencies are not satisfied by the 4 retained packages."""
    if bool(args.keyring) == bool(args.from_unsigned):
        die("give --keyring KEYRING to verify --from, or --from-unsigned for an unsigned source")
    verify_repo(args.from_repo, args.suite, args.keyring)
    pool_debs = [Deb(p) for p in sorted((args.from_repo / POOL).glob("*.deb"))]
    if not pool_debs:
        die(f"{args.from_repo}: empty pool")

    def newest_pkg(name: str) -> Deb:
        cands = [d for d in pool_debs if d.package == name and d.arch in (args.arch, "all")]
        if not cands:
            die(f"{args.from_repo}: missing package {name}")
        cands.sort(key=functools.cmp_to_key(lambda a, b: version_cmp(a.version, b.version)))
        if len(cands) >= 2 and version_cmp(cands[-1].version, cands[-2].version) == 0:
            die(f"{args.from_repo}: ambiguous newest version for {name}: {cands[-2].filename} and {cands[-1].filename}")
        return cands[-1]

    meta = newest_pkg("linux-image-solis")
    sys_pkg = newest_pkg("solis-system")
    kr_pkg = newest_pkg("solis-archive-keyring")

    dep_field = meta.fields.get("Depends", "")
    m = re.search(r"\b(linux-image-[a-z0-9.+~-]+)\s*\(\s*=\s*([^)\s]+)\s*\)", dep_field)
    if not m:
        die(f"{meta.path}: cannot parse pinned linux-image dependency from Depends: {dep_field!r}")
    ki_name, ki_ver = m.group(1), m.group(2)
    ki_matches = [d for d in pool_debs if d.package == ki_name and d.version == ki_ver and d.arch == meta.arch]
    if len(ki_matches) != 1:
        die(f"{args.from_repo}: expected 1 package matching {ki_name} (= {ki_ver}), found {len(ki_matches)}")
    ki_pkg = ki_matches[0]

    # Refuse partial/mixed-revision pools: meta, solis-system, and linux-image-<krel>
    # must share the same Solis rev. solis-archive-keyring is versioned independently
    # (only bumped when the signing key or solis.sources changes).
    revs = {p.package: _solis_rev(p.version) for p in (meta, sys_pkg, ki_pkg)}
    rev_vals = set(revs.values())
    if None in rev_vals or len(rev_vals) != 1:
        die(f"{args.from_repo}: refusing to prune mixed or non-Solis release revisions: {revs}")

    # Verify every internal Solis dependency of linux-image-solis and linux-image-<krel>
    # is satisfied by the 4 retained packages (refuses legacy split r24/r25 layouts where
    # solis-boot-tools is required but not provided by solis-system).
    retained = {p.package: p.version for p in (meta, sys_pkg, kr_pkg, ki_pkg)}
    for prov_raw in sys_pkg.fields.get("Provides", "").split(","):
        pm = re.match(r"^\s*([a-z0-9][a-z0-9+.-]+)(?:\s*\(\s*=\s*([^)\s]+)\s*\))?\s*$", prov_raw)
        if pm:
            retained.setdefault(pm.group(1), pm.group(2) or sys_pkg.version)

    for owner in (meta, ki_pkg):
        for raw_dep in owner.fields.get("Depends", "").split(","):
            raw_dep = raw_dep.strip()
            if not raw_dep:
                continue
            dm = re.match(r"^([a-z0-9][a-z0-9+.-]+)(?:\s*\(\s*(<=|>=|<<|>>|=)\s*([^)\s]+)\s*\))?$", raw_dep)
            if not dm:
                die(f"{owner.path}: unsupported dependency clause {raw_dep!r}")
            dname, dop, dver = dm.groups()
            if dname not in retained:
                die(f"{args.from_repo}: {owner.package} depends on {raw_dep!r}, which is not satisfied by the 4 retained packages")
            if dop:
                c = version_cmp(retained[dname], dver)
                ok = {"=": c == 0, ">=": c >= 0, "<=": c <= 0, ">>": c > 0, "<<": c < 0}[dop]
                if not ok:
                    die(f"{args.from_repo}: {owner.package} depends on {raw_dep!r}, but retained {dname} is {retained[dname]}")

    args.merge = None
    args.date_from = args.from_repo
    args.debs = [kr_pkg.path, sys_pkg.path, ki_pkg.path, meta.path]
    cmd_build(args)


def main() -> None:
    ap = argparse.ArgumentParser(description="Signed static Debian apt repository for Solis Lite packages")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="write the repository from .deb files")
    b.add_argument("--repo", type=Path, required=True, help="output repository directory (replaced atomically)")
    b.add_argument("--merge", type=Path, help="existing repository whose pool/main/*.deb are kept")
    b.add_argument("--date-from", type=Path, help="existing repository used only for monotonic Release Date (old .debs are dropped)")
    b.add_argument("--suite", default="trixie", help="suite and codename (default: trixie)")
    b.add_argument("--arch", default="armhf", help="binary architecture (default: armhf)")
    b.add_argument("--url", default=DEFAULT_URL, help=f"public URL shown in index.html (default: {DEFAULT_URL})")
    b.add_argument("--gpg-key", help="sign with this secret key (fingerprint); any failure is fatal")
    b.add_argument("--require-sign", action="store_true", help="fail unless --gpg-key names a key")
    b.add_argument("--unsigned", action="store_true", help="write an unsigned repository (local dry run)")
    b.add_argument("--passphrase-env", metavar="VAR", help="read the key passphrase from this variable")
    b.add_argument("debs", nargs="*", type=Path, help=".deb files to add")

    p = sub.add_parser("prune-latest", help="keep only the latest release from a verified repository")
    p.add_argument("--from", dest="from_repo", type=Path, required=True, help="verified source repository")
    p.add_argument("--repo", type=Path, required=True, help="output repository directory (replaced atomically)")
    p.add_argument("--keyring", type=Path, help="keyring to verify --from")
    p.add_argument("--from-unsigned", action="store_true", help="accept an unsigned --from repository (local dry run)")
    p.add_argument("--suite", default="trixie", help="suite and codename (default: trixie)")
    p.add_argument("--arch", default="armhf", help="binary architecture (default: armhf)")
    p.add_argument("--url", default=DEFAULT_URL, help=f"public URL shown in index.html (default: {DEFAULT_URL})")
    p.add_argument("--gpg-key", help="sign with this secret key (fingerprint); any failure is fatal")
    p.add_argument("--require-sign", action="store_true", help="fail unless --gpg-key names a key")
    p.add_argument("--unsigned", action="store_true", help="write an unsigned repository (local dry run)")
    p.add_argument("--passphrase-env", metavar="VAR", help="read the key passphrase from this variable")

    v = sub.add_parser("verify", help="check signatures, Release hashes and pool files")
    v.add_argument("--repo", type=Path, required=True)
    v.add_argument("--suite", default="trixie")
    v.add_argument("--keyring", type=Path, help="binary OpenPGP keyring the repository must be signed with")
    v.add_argument("--unsigned", action="store_true", help="check an unsigned dry-run repository")

    f = sub.add_parser("fetch", help="download a published repository verified against a keyring")
    f.add_argument("--url", required=True)
    f.add_argument("--keyring", type=Path, required=True)
    f.add_argument("--out", type=Path, required=True)
    f.add_argument("--suite", default="trixie")
    f.add_argument("--allow-empty", action="store_true",
                   help="a site with no repository yields an empty one (only for the very first publication)")

    c = sub.add_parser("check-upgrade", help="refuse .deb files that are not newer than what is published")
    c.add_argument("--repo", type=Path, required=True, help="published repository (a fetch --out)")
    c.add_argument("--keyring", type=Path, required=True, help="the archive keyring it must be signed with")
    c.add_argument("--suite", default="trixie")
    c.add_argument("--allow-empty", action="store_true",
                   help="accept an empty --repo (fetch --allow-empty: the very first publication)")
    c.add_argument("debs", nargs="+", type=Path, help=".deb files to be added")

    args = ap.parse_args()
    try:
        {"build": cmd_build, "prune-latest": cmd_prune_latest, "verify": cmd_verify,
         "fetch": cmd_fetch, "check-upgrade": cmd_check_upgrade}[args.cmd](args)
    except RepoError as e:
        sys.exit(f"make-apt-repo: error: {e}")


if __name__ == "__main__":
    main()
