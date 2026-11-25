#!/usr/bin/env python3
"""
sshkeys.py [--strict] FILE...

Turn OpenSSH public key files into authorized_keys lines (stdout) and say what
was done with each file (stderr).

Only ordinary public keys can log in to the image: its sshd trusts no
certificate authority, so a line holding an OpenSSH *certificate*
(...-cert-v01@openssh.com) would never match.  Such a file is

  --strict   an error (used for keys the builder was told to install), or
  otherwise  replaced by the plain public key it certifies - the same key pair,
             so nobody else gains access.  Note that an ssh client whose
             identity file has the certificate in its .pub offers only the
             certificate; the plain key is offered by ssh-agent, or when the
             client is pointed at a .pub that holds the plain key.

Exit status 1 if a file could not be used.
"""
import base64
import hashlib
import struct
import sys

PLAIN = {
    "ssh-ed25519": ("pk",),
    "ssh-rsa": ("e", "n"),
    "ecdsa-sha2-nistp256": ("curve", "q"),
    "ecdsa-sha2-nistp384": ("curve", "q"),
    "ecdsa-sha2-nistp521": ("curve", "q"),
    "sk-ssh-ed25519@openssh.com": ("pk", "application"),
    "sk-ecdsa-sha2-nistp256@openssh.com": ("curve", "q", "application"),
}
CERT_SUFFIX = "-cert-v01@openssh.com"


def strings(blob, n):
    """The first n length-prefixed strings of an SSH wire blob."""
    out, off = [], 0
    for _ in range(n):
        (ln,) = struct.unpack_from(">I", blob, off)
        off += 4
        if off + ln > len(blob):
            raise ValueError("truncated key blob")
        out.append(blob[off:off + ln])
        off += ln
    return out


def pack(parts):
    return b"".join(struct.pack(">I", len(p)) + p for p in parts)


def cert_base_type(ktype):
    """ssh-ed25519-cert-v01@openssh.com -> ssh-ed25519, sk-...@openssh.com kept."""
    base = ktype[:-len(CERT_SUFFIX)]
    return base + "@openssh.com" if base.startswith("sk-") else base


def fingerprint(blob):
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def convert(line, strict):
    """Returns (authorized_keys line, note) or raises ValueError."""
    fields = line.split()
    if len(fields) < 2:
        raise ValueError("not a public key line")
    ktype, b64 = fields[0], fields[1]
    comment = " ".join(fields[2:])
    blob = base64.b64decode(b64, validate=True)
    (inner,) = strings(blob, 1)
    if inner.decode("ascii", "replace") != ktype:
        raise ValueError("key type and key data disagree")
    if ktype in PLAIN:
        strings(blob, 1 + len(PLAIN[ktype]))        # must at least parse
        return f"{ktype} {b64}{' ' + comment if comment else ''}", f"{ktype} {fingerprint(blob)}"
    if ktype.endswith(CERT_SUFFIX):
        base = cert_base_type(ktype)
        if base not in PLAIN:
            raise ValueError(f"certificate of an unsupported key type ({ktype})")
        if strict:
            raise ValueError(f"is an OpenSSH certificate ({ktype}), not a public key; "
                             "name the plain public key instead")
        # certificate layout: type, nonce, then the public key fields
        parts = strings(blob, 2 + len(PLAIN[base]))[2:]
        plain = pack([base.encode()] + parts)
        note = (f"certificate ({ktype}) replaced by the public key it certifies: {base} {fingerprint(plain)} "
                "(usable through ssh-agent or a plain .pub; a client offering only the certificate is refused)")
        return f"{base} {base64.b64encode(plain).decode()}{' ' + comment if comment else ''}", note
    raise ValueError(f"unsupported key type {ktype}")


def main():
    args = sys.argv[1:]
    strict = "--strict" in args
    files = [a for a in args if a != "--strict"]
    bad = 0
    seen = set()
    for path in files:
        try:
            lines = [l.strip() for l in open(path) if l.strip() and not l.startswith("#")]
            if not lines:
                raise ValueError("empty")
            for line in lines:
                out, note = convert(line, strict)
                key = out.split()[1]
                if key in seen:
                    continue
                seen.add(key)
                print(out)
                print(f"  {path}: {note}", file=sys.stderr)
        except (OSError, ValueError, struct.error) as e:
            print(f"  {path}: NOT USED: {e}", file=sys.stderr)
            bad = 1
    sys.exit(bad)


if __name__ == "__main__":
    main()
