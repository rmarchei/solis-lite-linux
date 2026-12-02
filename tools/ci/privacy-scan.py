#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Privacy and hygiene scan of the tracked files and of the new ones git does not
ignore (or, with --staged, of what the index would commit).  Exit 0 = clean,
1 = findings.  No matched value is ever printed (the output may end up in CI
logs), only the check and where: <file>:<line>.

  ignored     a tracked file that .gitignore's safety nets exclude
  key         a private key block
  unit-id     a value of hwparam.json (the unit's own identifiers), when that
              file is present
  mac         a globally administered MAC address (locally administered,
              all-zero and broadcast addresses are fine)
  imei        a 15-digit number with a valid Luhn check digit and a TAC prefix
  home        a home directory path of a host user (/home/<user>, /Users/<user>)
  email       an address whose domain is not on the allowlist
  wifi        a Wi-Fi passphrase in clear (psk="...", wpa_passphrase=...)
  dash        an em or en dash in a user-facing document
  size        a file over 1 MiB

Exceptions live in privacy-allow.txt next to this script: "<check> <path glob>
[<value>]" per line; without a value the whole file is exempt from that check.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

MAC = re.compile(rb"(?<![0-9A-Fa-f:-])[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4}(?![0-9A-Fa-f:-])")
NUM15 = re.compile(rb"(?<![0-9])[0-9]{15}(?![0-9])")
TAC = ("01", "30", "31", "33", "35", "44", "45", "49", "50", "51", "52", "53", "54", "86", "91", "98", "99")
KEY = re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
HOME = re.compile(rb"(?:/home|/Users)/([A-Za-z0-9._-]+)|[A-Za-z]:\\\\?Users\\\\?([A-Za-z0-9._ -]+)")
EMAIL = re.compile(rb"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})(?![A-Za-z0-9.-])")
NOT_DOMAINS = (".service", ".timer", ".socket", ".target", ".mount", ".path", ".device")
WIFI = re.compile(rb"""(?:^|\s)(?:psk="([^"\n]{8,63})"|wpa_passphrase=(\S{8,63}))""", re.M)
DASH = re.compile("[\u2013\u2014]")
DOCS = ("*.md", "kernel7/debian/format-release-notes.py", "Makefile")
NOT_DOCS = ("kernel7/PORT_NOTES.md", "wifi7/*")
MAX_SIZE = 1 << 20


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, check=True).stdout


def load_allow():
    rules = []
    with open(os.path.join(HERE, "privacy-allow.txt"), encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) not in (2, 3):
                sys.exit(f"privacy-allow.txt:{n}: expected '<check> <path glob> [<value>]'")
            rules.append((parts[0], parts[1], parts[2].lower() if len(parts) == 3 else None, n))
    return rules


def unit_ids():
    path = os.path.join(REPO, "hwparam.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    ids = {}
    for k, v in (data.items() if isinstance(data, dict) else []):
        s = str(v).strip().lower()
        if len(s) >= 8 and k != "hwcode":
            ids[k] = s.encode()
    return ids


def luhn(s):
    total = 0
    for i, c in enumerate(reversed(s)):
        d = int(c)
        if i % 2:
            d *= 2
            d -= 9 if d > 9 else 0
        total += d
    return total % 10 == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--staged", action="store_true", help="scan the staged versions of the staged files")
    args = ap.parse_args()

    allow = load_allow()
    used = set()

    def allowed(check, path, value=None):
        for i, (c, glob, v, _) in enumerate(allow):
            if c == check and fnmatch.fnmatchcase(path, glob) and (v is None or (value is not None and v == value.lower())):
                used.add(i)
                return True
        return False

    if args.staged:
        paths = [p.decode() for p in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\0") if p]
    else:
        paths = sorted({p.decode() for p in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0") if p})

    findings = []

    def find(check, path, what, line=0):
        findings.append((check, path, line, what))

    def at(data, pos):
        return data.count(b"\n", 0, pos) + 1

    ignored = [p.decode() for p in git("ls-files", "-z", "-ci", "--exclude-standard").split(b"\0") if p]
    for p in ignored:
        if not allowed("ignored", p):
            find("ignored", p, "tracked although .gitignore excludes it")

    ids = unit_ids()
    for path in paths:
        if args.staged:
            data = git("show", f":{path}")
        else:
            full = os.path.join(REPO, path)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            with open(full, "rb") as f:
                data = f.read()
        if len(data) > MAX_SIZE and not allowed("size", path):
            find("size", path, f"{len(data)} bytes")
        if b"\0" in data[:8192]:
            continue
        low = data.lower()
        m = KEY.search(data)
        if m and not allowed("key", path):
            find("key", path, "private key block", at(data, m.start()))
        for name, value in (ids or {}).items():
            i = low.find(value)
            if i >= 0 and not allowed("unit-id", path):
                find("unit-id", path, f"the unit's {name} (hwparam.json)", at(data, i))
        for m in MAC.finditer(data):
            v = m.group(0).decode().lower().replace("-", ":")
            if v in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff") or int(v[1], 16) & 2:
                continue
            if not allowed("mac", path, v):
                find("mac", path, "globally administered MAC address", at(data, m.start()))
        for m in NUM15.finditer(data):
            s = m.group(0).decode()
            if s[:2] in TAC and luhn(s) and not allowed("imei", path, s):
                find("imei", path, "IMEI-like number", at(data, m.start()))
        for m in HOME.finditer(data):
            user = (m.group(1) or m.group(2) or b"").decode(errors="replace")
            if user in ("solis", "root") or allowed("home", path, user):
                continue
            find("home", path, "home directory of a host user", at(data, m.start()))
        for m in EMAIL.finditer(data):
            domain = m.group(1).decode().lower()
            if domain.endswith(NOT_DOMAINS) or allowed("email", path, domain):
                continue
            find("email", path, "e-mail address outside the allowed domains", at(data, m.start()))
        for m in WIFI.finditer(data):
            if not allowed("wifi", path, (m.group(1) or m.group(2)).decode(errors="replace")):
                find("wifi", path, "Wi-Fi passphrase in clear", at(data, m.start()))
        if any(fnmatch.fnmatchcase(path, g) for g in DOCS) and not any(fnmatch.fnmatchcase(path, g) for g in NOT_DOCS):
            for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                if DASH.search(line) and not allowed("dash", path):
                    find("dash", path, "em/en dash", n)

    for check, path, line, what in sorted(set(findings)):
        print(f"FAIL {check:8} {path}{':%d' % line if line else ''}: {what}")
    for i, (c, glob, v, n) in enumerate(allow):
        if i not in used and not args.staged:
            print(f"note: privacy-allow.txt:{n}: the {c} entry for {glob}{' (with a value)' if v else ''} matched nothing: remove it")
    scope = "staged files" if args.staged else "files (tracked, or new and not ignored)"
    print(f"{len(paths)} {scope}; unit identifiers: " + ("checked" if ids else "SKIP (no hwparam.json)"))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
