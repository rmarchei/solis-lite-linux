#!/bin/sh
# Host tests of migrate-to-ext4.sh: the sandbox its tools run in (no device,
# /proc or host file reachable, nothing inherited, never as root),
# publication of the image and its checksum as one new directory (never over
# anything that exists), the read-back location reserved in it and checked
# before anything is written, quoting of awkward paths and refusal of commas,
# the single-device preflight that refuses an ext4 with an external journal
# or an f2fs naming further devices before any tool opens them and again
# after each tool that changes the filesystem, the format and eligibility
# refusals of rootcheck.py (systemd's mask rules, names, debugfs output it
# does not understand), sealed backups, verify-readback and verify-restore.
# Needs out/debian/debian.img (debian/build.sh) and, for --from-userdata,
# out/debian/qemu/p33-normal.img (debian/qemu/mkdisk.sh normal).  Works in
# out/debian, with reflink or sparse copies.
set -eu
export PYTHONDONTWRITEBYTECODE=1
here=$(cd "$(dirname "$0")" && pwd)
K7=$(cd "$here/.." && pwd)
M=$here/migrate-to-ext4.sh
IMG=$K7/out/debian/debian.img
UD=$K7/out/debian/qemu/p33-normal.img
UD_BYTES=$((11288543 * 512))
[ -s "$IMG" ] || { echo "no $IMG: run debian/build.sh first" >&2; exit 1; }
W=$(mktemp -d "$K7/out/debian/test-migrate.XXXXXX")
trap 'rm -rf -- "${W:?}"' EXIT
n=0
fails=0

res() { # res <description> <condition result 0|1>
	n=$((n + 1))
	if [ "$2" = 0 ]; then
		echo "  ok    $1"
	else
		echo "  FAIL  $1"
		fails=$((fails + 1))
	fi
}

# refused <description> <stderr substring> -- migrate-to-ext4.sh args...
refused() {
	d=$1 sub=$2
	shift 3
	rc=0
	err=$("$M" "$@" 2>&1 >/dev/null) || rc=$?
	if [ "$rc" != 0 ] && case "$err" in *"$sub"*) true ;; *) false ;; esac; then
		res "$d" 0
	else
		echo "        rc=$rc: $err"
		res "$d" 1
	fi
}

fixture() { # fixture <name> [debugfs commands...]: a copy of debian.img
	f=$W/$1.img
	cp --reflink=auto --sparse=always "$IMG" "$f"
	shift
	for c in "$@"; do
		debugfs -w -R "$c" "$f" > /dev/null 2>&1
	done
	echo "$f"
}

poke() { # poke <file> <offset> <octal bytes>: overwrite bytes in place
	# shellcheck disable=SC2059
	printf "$3" | dd of="$1" bs=1 seek="$2" conv=notrunc status=none
}

bits() { # bits <file> <offset> <set mask> <clear mask>: of the 32-bit field there
	python3 -I - "$@" <<'PY'
import struct, sys
p, off, setm, clr = sys.argv[1], int(sys.argv[2]), int(sys.argv[3], 0), int(sys.argv[4], 0)
with open(p, "r+b") as f:
    f.seek(off)
    v, = struct.unpack("<I", f.read(4))
    f.seek(off)
    f.write(struct.pack("<I", (v | setm) & ~clr & 0xffffffff))
PY
}

# an init in the image whose ELF has one thing broken (elf_fixture <name> <what>)
elf_fixture() {
	f=$(fixture "$1")
	debugfs -R "dump /usr/lib/systemd/systemd $W/$1.elf" "$f" > /dev/null 2>&1
	python3 -I - "$W/$1.elf" "$2" <<'PY'
import struct, sys
p, what = sys.argv[1], sys.argv[2]
b = bytearray(open(p, "rb").read())
phoff, = struct.unpack_from("<I", b, 28)
phnum, = struct.unpack_from("<H", b, 44)
load = next(phoff + i * 32 for i in range(phnum) if struct.unpack_from("<I", b, phoff + i * 32)[0] == 1)
fsz, msz = struct.unpack_from("<II", b, load + 16)
if what == "filesz":
    struct.pack_into("<I", b, load + 16, msz + 4096)
elif what == "offset":
    struct.pack_into("<I", b, load + 4, len(b))
elif what == "entry":
    struct.pack_into("<I", b, 24, 0xfffffff0)
open(p, "wb").write(b)
PY
	debugfs -w -f - "$f" > /dev/null 2>&1 <<CMDS
rm /usr/lib/systemd/systemd
write $W/$1.elf /usr/lib/systemd/systemd
sif /usr/lib/systemd/systemd mode 0100755
CMDS
	rm -f "$W/$1.elf"
	echo "$f"
}

nothing_new() { # nothing_new <out>: no directory, no staging left
	[ ! -e "$1" ] && [ ! -L "$1" ] && ! ls -d "$(dirname "$1")"/.migrate-ext4.* > /dev/null 2>&1
}

echo "== the sandbox (sandbox.sh)"
SB=$here/sandbox.sh
mkdir -p "$W/sbx/work" "$W/sbx/ro"
echo canary > "$W/sbx/canary"
echo ro > "$W/sbx/ro/file"
# shellcheck disable=SC2016
o=$("$SB" --work "$W/sbx/work" --ro "$W/sbx/ro" -- sh -c '
	echo "uid=$(id -u) cwd=$(pwd)"
	echo "dev=$(ls /dev | tr "\n" " ")"
	for p in /proc/self /sys/block /run /var "$1/canary"; do [ -e "$p" ] && echo "visible=$p"; done
	cat <&7 2>/dev/null && echo "inherited fd 7 readable"
	touch /work/written && echo "work writable"
	touch "$1/ro/x" 2>/dev/null && echo "ro dir writable"
	cat "$1/ro/file"' sh "$W/sbx" 2>&1 7< "$W/sbx/canary")
res "the sandbox: root inside, in /work; /dev only null full random urandom zero; no /proc, /sys, host file or inherited descriptor; /work the only writable place, a --ro directory readable" \
	"$(printf '%s\n' "$o" | grep -qx 'uid=0 cwd=/work' && printf '%s\n' "$o" | grep -qx 'dev=full null random urandom zero ' &&
		! printf '%s\n' "$o" | grep -q -e '^visible=' -e 'inherited fd' -e 'ro dir writable' &&
		printf '%s\n' "$o" | grep -qx 'work writable' && printf '%s\n' "$o" | grep -qx ro && [ -e "$W/sbx/work/written" ] && echo 0 || echo 1)"
o=$("$SB" --ro-work "$W/sbx/work" -- sh -c 'touch /work/again 2>/dev/null && echo writable; echo finished' 2>&1)
res "--ro-work: the work directory is read-only" "$( [ "$o" = finished ] && [ ! -e "$W/sbx/work/again" ] && echo 0 || echo 1)"
mkdir -p "$W/sbx/imgdir"
echo image > "$W/sbx/imgdir/one.img"
echo secret > "$W/sbx/imgdir/sibling"
cat > "$W/sbx/probe.py" <<'PY'
import os
# Scan inherited descriptors before importing ctypes: libffi on Python 3.14
# (CPython #135893) opens an internal fd on import.
fds = []
for fd in range(3, 4096):
    try:
        os.fstat(fd)
        fds.append(fd)
    except OSError:
        pass
print("fds=" + ",".join(map(str, fds)))
import ctypes, errno, sys
libc = ctypes.CDLL(None, use_errno=True)
libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
libc.prctl.restype = ctypes.c_int
libc.capget.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
libc.capget.restype = ctypes.c_int
print("work=" + ",".join(sorted(os.listdir("/work"))))
for p in ("/usr", "/work", "/tmp", "/dev/null", "/") + tuple("/work/" + n for n in os.listdir("/work")):
    f = os.statvfs(p).f_flag
    print("flags %s=%s%s%s%s" % (p, "ro" if f & 1 else "rw", ",nosuid" if f & 2 else "", ",nodev" if f & 4 else "", ",noexec" if f & 8 else ""))
class Head(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]
class Data(ctypes.Structure):
    _fields_ = [("e", ctypes.c_uint32), ("p", ctypes.c_uint32), ("i", ctypes.c_uint32)]
d = (Data * 2)()
ctypes.set_errno(0)
if libc.capget(ctypes.byref(Head(0x20080522, 0)), d) != 0:
    sys.exit("probe: capget: " + os.strerror(ctypes.get_errno()))
def count_caps(op, extra=None):
    n = 0
    c = 0
    while True:
        ctypes.set_errno(0)
        r = libc.prctl(op, c, 0, 0, 0) if extra is None else libc.prctl(op, extra, c, 0, 0)
        if r < 0:
            err = ctypes.get_errno()
            if err != errno.EINVAL or c == 0:
                sys.exit("probe: prctl(%d, cap %d): %s" % (op, c, os.strerror(err)))
            return n
        if r not in (0, 1):
            sys.exit("probe: prctl(%d, cap %d) returned %d" % (op, c, r))
        n += r
        c += 1
ctypes.set_errno(0)
nnp = libc.prctl(39, 0, 0, 0, 0)
if nnp < 0:
    sys.exit("probe: prctl(PR_GET_NO_NEW_PRIVS): " + os.strerror(ctypes.get_errno()))
print("caps=%d bounding=%d ambient=%d nnp=%d" % (sum(x.e | x.p | x.i for x in d), count_caps(23), count_caps(47, 1), nnp))
PY
has() { printf '%s\n' "$1" | grep -qxF -- "$2"; }
rc=0
o=$("$SB" --file "$W/sbx/imgdir/one.img" -- python3 -IS - < "$W/sbx/probe.py" 2>&1 9< "$W/sbx/canary") || rc=$?
v=1
[ "$rc" = 0 ] && has "$o" work=one.img && has "$o" 'flags /usr=ro,nosuid,nodev' && has "$o" 'flags /work=ro,nosuid,nodev,noexec' &&
	has "$o" 'flags /work/one.img=ro,nosuid,nodev,noexec' && has "$o" 'flags /tmp=rw,nosuid,nodev,noexec' &&
	has "$o" 'flags /dev/null=rw,nosuid,noexec' && has "$o" 'flags /=rw,nosuid,nodev' && v=0
[ "$v" = 0 ] || printf '        rc=%s %s\n' "$rc" "$o"
res "--file: /work holds only that file (not its sibling); every mount from this host nodev and nosuid, /work, the file and /tmp noexec too, /work read-only" "$v"
v2=1
[ "$rc" = 0 ] && has "$o" 'caps=0 bounding=0 ambient=0 nnp=1' && has "$o" fds= && v2=0
[ "$v2" = 0 ] || printf '        rc=%s %s\n' "$rc" "$o"
res "... no capability left (effective, permitted, inheritable, bounding, ambient), no_new_privs, no descriptor above 2 (fd 9 was open)" "$v2"
rc=0
o=$("$SB" --work "$W/sbx/work" -- python3 -IS - < "$W/sbx/probe.py" 2>&1) || rc=$?
v3=1
[ "$rc" = 0 ] && has "$o" 'flags /work=rw,nosuid,nodev,noexec' && v3=0
[ "$v3" = 0 ] || printf '        rc=%s %s\n' "$rc" "$o"
res "--work: writable, nodev, nosuid, noexec" "$v3"
ln -s one.img "$W/sbx/imgdir/link.img"
rc=0
o=$("$SB" --file "$W/sbx/imgdir/link.img" -- true 2>&1) || rc=$?
res "--file refuses a symlink" "$( [ "$rc" != 0 ] && case "$o" in *"not a regular file"*) echo 0 ;; *) echo 1 ;; esac)"
mkdir -p "$W/fakeid"
printf '#!/bin/sh\necho 0\n' > "$W/fakeid/id"
chmod 755 "$W/fakeid/id"
rc=0
o=$(PATH="$W/fakeid:$PATH" "$SB" --work "$W/sbx/work" -- true 2>&1) || rc=$?
res "the sandbox refuses to start as root (its root would be the host's)" "$( [ "$rc" != 0 ] && case "$o" in *"refusing to run as root"*) echo 0 ;; *) echo 1 ;; esac)"
rc=0
o=$(PATH="$W/fakeid:$PATH" "$M" prepare --from-image "$IMG" --out "$W/asroot" 2>&1) || rc=$?
res "... and so does prepare" "$( [ "$rc" != 0 ] && [ ! -e "$W/asroot" ] && case "$o" in *"not as root"*) echo 0 ;; *) echo 1 ;; esac)"

mkdir -p "$W/tools-ls" "$W/sib"
cat > "$W/tools-ls/e2fsck" <<'EOF'
#!/bin/sh
[ "$1" = -V ] && { echo "e2fsck 1.47.2 (1-Jan-2025)"; exit 0; }
echo "work holds: $(ls -A /work | tr '\n' ' ')"
exit 8
EOF
chmod 755 "$W/tools-ls/e2fsck"
cp --reflink=auto --sparse=always "$IMG" "$W/sib/image.img"
echo secret > "$W/sib/sibling-file"
rc=0
err=$(SOLIS_MIGRATE_TOOLS=$W/tools-ls "$M" check "$W/sib/image.img" 2>&1 >/dev/null) || rc=$?
v=1
[ "$rc" != 0 ] && printf '%s\n' "$err" | grep -qx 'work holds: image.img ' && v=0
[ "$v" = 0 ] || printf '        %s\n' "$err"
res "check gives its tools only the image: a file next to it is not in their /work" "$v"
rm -f "$W/sib/image.img"

echo "== prepare and publication"
out=$W/good
"$M" prepare --from-image "$IMG" --out "$out" > "$W/good.log" 2>&1
res "prepare --from-image (full size): one new directory with the image and its checksum, which verifies; no staging left" \
	"$( [ -f "$out/userdata-ext4.img" ] && [ -f "$out/userdata-ext4.img.sha256" ] &&
		[ "$(find "$out" -mindepth 1 -maxdepth 1 | wc -l)" = 2 ] && (cd "$out" && sha256sum -c --quiet userdata-ext4.img.sha256) &&
		! ls -d "$W"/.migrate-ext4.* > /dev/null 2>&1 && echo 0 || echo 1)"
res "... 1411067 blocks, label solis-debian, init and interpreter reported" \
	"$(grep -q '1411067 blocks of 4096 bytes' "$W/good.log" && grep -q 'init=/usr/lib/systemd/systemd' "$W/good.log" && echo 0 || echo 1)"
res "... the read-back goes into that new directory, its name checked free before anything is written" \
	"$(grep -qF "test ! -e '$out/userdata-readback.bin' && test ! -L '$out/userdata-readback.bin' &&" "$W/good.log" &&
		grep -qF "mtk.py r userdata '$out/userdata-readback.bin' &&" "$W/good.log" &&
		grep -qF "sha256sum -c -- userdata-ext4.img.sha256) &&" "$W/good.log" &&
		[ "$(grep -n -e 'test ! -e' -e 'sha256sum -c' -e 'mtk.py w' -e 'mtk.py r' "$W/good.log" | cut -c1-2 | tr -d ':' | tr '\n' ' ')" = \
			"$(grep -n -e 'test ! -e' -e 'sha256sum -c' -e 'mtk.py w' -e 'mtk.py r' "$W/good.log" | cut -c1-2 | tr -d ':' | sort -n | tr '\n' ' ')" ] &&
		[ "$(grep -m 1 -n 'test ! -e' "$W/good.log" | cut -d: -f1)" -lt "$(grep -m 1 -n 'mtk.py w' "$W/good.log" | cut -d: -f1)" ] &&
		echo 0 || echo 1)"
res "... check passes on the image" "$("$M" check "$out/userdata-ext4.img" > /dev/null 2>&1 && echo 0 || echo 1)"

mke2fs -q -F -t ext4 -b 4096 -I 1024 -i 4096 -L solis-debian "$W/denseino.img" 64M
refused "--size full refuses what resize2fs makes smaller than all of userdata (a last block group too small for its inode table)" \
	"resize2fs made the filesystem 1409024 blocks, not the 1411067 of all of userdata" -- prepare --from-image "$W/denseino.img" --out "$W/dense"
res "... nothing published" "$(nothing_new "$W/dense" && echo 0 || echo 1)"
rm -f "$W/denseino.img"

sum=$(sha256sum < "$out/userdata-ext4.img")
refused "an existing output directory is not replaced" "exists: not replacing it" -- prepare --from-image "$IMG" --out "$out"
res "... and is left as it was" "$( [ "$(sha256sum < "$out/userdata-ext4.img")" = "$sum" ] && [ "$(find "$out" -mindepth 1 -maxdepth 1 | wc -l)" = 2 ] && echo 0 || echo 1)"
mkdir "$W/emptydir"
refused "an existing empty directory at the output name is refused" "emptydir exists" -- prepare --from-image "$IMG" --out "$W/emptydir"
: > "$W/afile"
refused "an existing file at the output name is refused" "afile exists" -- prepare --from-image "$IMG" --out "$W/afile"
ln -s nowhere "$W/dangling"
refused "a dangling symlink at the output name is refused" "dangling exists" -- prepare --from-image "$IMG" --out "$W/dangling"
ln -s "$W/emptydir" "$W/dirlink"
refused "a symlink to a directory at the output name is refused (nothing is linked into it)" "dirlink exists" -- prepare --from-image "$IMG" --out "$W/dirlink"
cp --reflink=auto "$IMG" "$W/backup.bin"
bsum=$(sha256sum < "$W/backup.bin")
ln "$W/backup.bin" "$W/hardlink"
refused "a hard link of the input at the output name is refused" "hardlink exists" -- prepare --from-image "$W/backup.bin" --out "$W/hardlink"
res "... every input and existing name left as it was" \
	"$( [ "$(sha256sum < "$W/backup.bin")" = "$bsum" ] && [ -z "$(ls -A "$W/emptydir")" ] && [ ! -s "$W/afile" ] && echo 0 || echo 1)"

mkdir -p "$W/-dash dir"
odd="$W/-dash dir/-it's ok"
(cd "$W" && "$M" prepare --from-image "$IMG" --out "-dash dir/-it's ok" --size keep > "$W/odd.log" 2>&1)
res "a path with spaces, a quote and leading dashes works (--size keep: 786432 blocks)" \
	"$( [ -f "$odd/userdata-ext4.img" ] && [ -f "$odd/userdata-ext4.img.sha256" ] && grep -q '786432 blocks of 4096 bytes' "$W/odd.log" && echo 0 || echo 1)"
res "... and the printed commands quote it" \
	"$(grep -qF "mtk.py w userdata '$W/-dash dir/-it'\\''s ok/userdata-ext4.img' &&" "$W/odd.log" && echo 0 || echo 1)"
refused "an output path with a comma is refused (mtkclient splits file arguments there)" "a comma in a path given to mtkclient" -- prepare --from-image "$IMG" --out "$W/a,b"
res "... nothing published" "$(nothing_new "$W/a,b" && echo 0 || echo 1)"

echo "== single-device preflight: refused before any tool opens the filesystem"
f=$(fixture jdev)
poke "$f" 1252 '\001\010\000\000'
refused "an ext4 naming a journal device number" "external journal (journal inode" -- prepare --from-image "$f" --out "$W/j1"
f=$(fixture juuid)
poke "$f" 1232 '\001'
refused "an ext4 naming a journal UUID" "refused before any tool opens it" -- prepare --from-image "$f" --out "$W/j2"
f=$(fixture jinum)
poke "$f" 1248 '\000\000\000\000'
refused "an ext4 without a journal inode" "external journal (journal inode 0" -- prepare --from-image "$f" --out "$W/j3"
f=$(fixture jisdev)
bits "$f" 1120 0x8 0
refused "an ext4 external journal device itself" "external journal device, not a filesystem" -- prepare --from-image "$f" --out "$W/j4"
f=$(fixture nojournal)
bits "$f" 1116 0 0x4
refused "an ext4 without a journal" "without a journal" -- prepare --from-image "$f" --out "$W/j5"
refused "check refuses an external journal too" "external journal" -- check "$W/jdev.img"
res "... nothing published by any of them" "$(for i in 1 2 3 4 5; do nothing_new "$W/j$i" || exit 1; done && echo 0 || echo 1)"

# tools of our own in the sandbox (SOLIS_MIGRATE_TOOLS): the real ones, then
# a change no real tool makes
mkdir -p "$W/tools-jdev" "$W/tools-jdev2"
cat > "$W/tools-jdev/e2fsck" <<'EOF'
#!/bin/sh
for r in /usr/sbin/e2fsck /sbin/e2fsck /usr/bin/e2fsck; do [ -x "$r" ] && break; done
"$r" "$@"
rc=$?
case " $* " in
*" -y "*) for a; do l=$a; done; printf '\001\010\000\000' | dd of="$l" bs=1 seek=1252 conv=notrunc status=none ;;
esac
exit "$rc"
EOF
cat > "$W/tools-jdev2/resize2fs" <<'EOF'
#!/bin/sh
for r in /usr/sbin/resize2fs /sbin/resize2fs /usr/bin/resize2fs; do [ -x "$r" ] && break; done
"$r" "$@"
rc=$?
printf '\001\010\000\000' | dd of="$1" bs=1 seek=1252 conv=notrunc status=none
exit "$rc"
EOF
chmod 755 "$W/tools-jdev/e2fsck" "$W/tools-jdev2/resize2fs"
rc=0
err=$(SOLIS_MIGRATE_TOOLS=$W/tools-jdev "$M" prepare --from-image "$IMG" --out "$W/j6" 2>&1 >/dev/null) || rc=$?
res "an external journal that appears with e2fsck is refused before any further tool (and nothing published)" \
	"$( [ "$rc" != 0 ] && nothing_new "$W/j6" && case "$err" in *"the root image after e2fsck: ext4 with an external journal"*) echo 0 ;; *) echo 1 ;; esac)"
rc=0
err=$(SOLIS_MIGRATE_TOOLS=$W/tools-jdev2 "$M" prepare --from-image "$IMG" --out "$W/j7" 2>&1 >/dev/null) || rc=$?
res "... and one that appears with resize2fs" \
	"$( [ "$rc" != 0 ] && nothing_new "$W/j7" && case "$err" in *"after resize2fs: ext4 with an external journal"*) echo 0 ;; *) echo 1 ;; esac)"

echo "== refusals of roots stage 3 would not boot, or without the image payload of the cutover"
G=systemd-gpt-auto-generator
f=$(fixture nomask "rm /etc/systemd/system-generators/$G" "rm /usr/local/lib/systemd/system-generators/$G")
refused "no generator mask" "is not masked" -- prepare --from-image "$f" --out "$W/r1"
res "... nothing published" "$(nothing_new "$W/r1" && echo 0 || echo 1)"
f=$(fixture override "rm /etc/systemd/system-generators/$G" "mkdir /etc/systemd/system-generators" \
	"symlink /etc/systemd/system-generators/$G /usr/lib/systemd/system-generators/$G")
refused "an /etc override of the mask" "keeps the generator active" -- prepare --from-image "$f" --out "$W/r2"
f=$(fixture nogrow "rm /usr/sbin/solis-grow-root" "rm /usr/local/sbin/solis-grow-root")
refused "no solis-grow-root" "solis-grow-root is missing" -- prepare --from-image "$f" --out "$W/r3"
: > "$W/empty"
f=$(fixture disabled "write $W/empty .disable-debian")
refused "/.disable-debian present" ".disable-debian is present" -- prepare --from-image "$f" --out "$W/r4"
f=$(fixture noinit "rm /usr/sbin/init")
refused "no /sbin/init" "/sbin/init: missing" -- prepare --from-image "$f" --out "$W/r5"
printf '#!/bin/sh\n# a script long enough to be read as an ELF header if it were one\n' > "$W/script"
f=$(fixture scriptinit "rm /usr/lib/systemd/systemd" "write $W/script /usr/lib/systemd/systemd" "sif /usr/lib/systemd/systemd mode 0100755")
refused "a script as init" "not an ELF file" -- prepare --from-image "$f" --out "$W/r6"
f=$(fixture label)
tune2fs -L other-label "$f" > /dev/null
refused "another label" "expected 'solis-debian'" -- prepare --from-image "$f" --out "$W/r7"
f=$(fixture interp644 "sif /usr/lib/arm-linux-gnueabihf/ld-linux-armhf.so.3 mode 0100644")
refused "a mode-0644 program interpreter" "ld-linux-armhf.so.3: not executable" -- prepare --from-image "$f" --out "$W/r8"
f=$(elf_fixture filesz filesz)
refused "an init with a segment larger on disk than in memory" "larger on disk than in memory" -- prepare --from-image "$f" --out "$W/r9"
f=$(elf_fixture offset offset)
refused "an init with a segment beyond the end of the file" "lies outside the file" -- prepare --from-image "$f" --out "$W/r10"
f=$(elf_fixture entry entry)
refused "an init whose entry point is not in executable code" "entry point not in executable code" -- prepare --from-image "$f" --out "$W/r11"
f=$(fixture slash "rm /usr/sbin/init" "symlink /usr/sbin/init ../lib/systemd/systemd/")
refused "init behind a symlink ending in a slash (a regular file is no directory)" "not a directory on the way" -- prepare --from-image "$f" --out "$W/r12"
f=$(fixture noproc "rmdir /proc")
refused "a root without /proc to hand over to" "/proc is not a directory" -- prepare --from-image "$f" --out "$W/r13"
truncate -s $((33 << 20)) "$W/huge"
f=$(fixture huge "rm /usr/lib/systemd/systemd" "write $W/huge /usr/lib/systemd/systemd" "sif /usr/lib/systemd/systemd mode 0100755")
refused "an init larger than 32 MiB is refused unread" "larger than any init" -- prepare --from-image "$f" --out "$W/r14"
res "... nothing published by any refusal" \
	"$(for i in 2 3 4 5 6 7 8 9 10 11 12 13 14; do nothing_new "$W/r$i" || exit 1; done && echo 0 || echo 1)"
f=$(fixture emptymask "rm /etc/systemd/system-generators/$G" "write $W/empty /etc/systemd/system-generators/$G")
res "an empty file as the mask passes (systemd masks with an empty file)" "$("$M" check "$f" > /dev/null 2>&1 && echo 0 || echo 1)"
f=$(fixture nullmask "rm /etc/systemd/system-generators/$G" "symlink /etc/systemd/system-generators/$G /dev/null")
res "a symlink to /dev/null as the mask passes" "$("$M" check "$f" > /dev/null 2>&1 && echo 0 || echo 1)"
printf 'not a generator\n' > "$W/text"
f=$(fixture textmask "rm /etc/systemd/system-generators/$G" "write $W/text /etc/systemd/system-generators/$G")
refused "a non-empty, non-executable file in /etc is skipped by systemd: the generator of /usr/lib runs" "is not masked" -- check "$f"
f=$(fixture dangling "rm /etc/systemd/system-generators/$G" "symlink /etc/systemd/system-generators/$G /nowhere")
refused "a dangling symlink in /etc is skipped by systemd too" "is not masked" -- check "$f"
f=$(fixture ctlmask "rm /etc/systemd/system-generators/$G" "symlink /etc/systemd/system-generators/$G $(printf '/usr/lib/x\001y')")
refused "a mask behind a name debugfs cannot be given is refused, not skipped" "a path debugfs cannot be given exactly" -- check "$f"
f=$(fixture zeromask "rm /etc/systemd/system-generators/$G" "symlink /etc/systemd/system-generators/$G /dev/zero")
refused "a mask into /dev other than /dev/null is refused (what it is at run time is not in the image)" "leads into /dev" -- check "$f"
f=$(fixture nullslash "rm /etc/systemd/system-generators/$G" "rm /usr/local/lib/systemd/system-generators/$G" \
	"symlink /etc/systemd/system-generators/$G /dev/null/")
refused "a mask to /dev/null/ (no directory, so systemd skips it) above the executable generator of /usr/lib is refused" "is not masked" -- check "$f"
f=$(fixture runmask "rm /etc/systemd/system-generators/$G" "symlink /etc/systemd/system-generators/$G /run/mask")
refused "a mask into /run is refused as well" "leads into /run" -- check "$f"
devmask() { # devmask <name> <major> <minor>: the mask in /etc a device node of that number
	dm_f=$(fixture "$1" "rm /etc/systemd/system-generators/$G")
	printf 'cd /etc/systemd/system-generators\nmknod %s c %s %s\n' "$G" "$2" "$3" | debugfs -w -f - "$dm_f" > /dev/null 2>&1
	echo "$dm_f"
}
f=$(devmask nodemask 1 5)
refused "a character device other than the null device as the mask is refused" "a character device 1:5, not the null device" -- check "$f"
f=$(devmask nullnode 1 3)
res "the null device itself (1:3) as the mask passes" "$("$M" check "$f" > /dev/null 2>&1 && echo 0 || echo 1)"
python3 -I -c 'import sys; t = b"PRETTY_NAME=\"t\"\nID=t\n"; open(sys.argv[1], "wb").write(t + b"#" * (8192 - len(t)))' "$W/osr8192"
python3 -I -c 'import sys; t = b"PRETTY_NAME=\"t\"\nID=t\n"; open(sys.argv[1], "wb").write(t + b"#" * (8193 - len(t)))' "$W/osr8193"
f=$(fixture osr8192 "rm /usr/lib/os-release" "write $W/osr8192 /usr/lib/os-release")
res "an os-release of 8192 bytes passes (the guard's limit)" "$("$M" check "$f" > /dev/null 2>&1 && echo 0 || echo 1)"
f=$(fixture osr8193 "rm /usr/lib/os-release" "write $W/osr8193 /usr/lib/os-release")
refused "an os-release of 8193 bytes is refused, as the guard refuses it" "os-release is not a regular file of at most 8192 bytes" -- check "$f"
f=$(fixture osrctl "rm /etc/os-release" "symlink /etc/os-release $(printf '/usr/lib/os\001release')")
refused "an /etc/os-release behind a name debugfs cannot be given is refused, not passed over for /usr/lib/os-release" "a path debugfs cannot be given exactly" -- check "$f"
f=$(fixture newline "rm /usr/sbin/init" "symlink /usr/sbin/init ../lib/systemd/sys
temd")
refused "an init behind a name with a newline is refused" "a path debugfs cannot be given exactly" -- check "$f"
mkdir -p "$W/tools-nosize" "$W/tools-biglink"
cat > "$W/tools-nosize/debugfs" <<'EOF'
#!/bin/sh
for r in /usr/sbin/debugfs /sbin/debugfs /usr/bin/debugfs; do [ -x "$r" ] && break; done
if [ "$2" = 'stat "/proc"' ]; then "$r" "$@" | sed 's/Size: [0-9]*//'; else exec "$r" "$@"; fi
EOF
cat > "$W/tools-biglink/debugfs" <<'EOF'
#!/bin/sh
for r in /usr/sbin/debugfs /sbin/debugfs /usr/bin/debugfs; do [ -x "$r" ] && break; done
case "$2" in
'stat "/sbin"') "$r" "$@" | sed 's/Size: [0-9]*$/Size: 5000/' ;;
'cat "/sbin"') echo "a symlink target was read" >&2; exit 1 ;;
*) exec "$r" "$@" ;;
esac
EOF
chmod 755 "$W/tools-nosize/debugfs" "$W/tools-biglink/debugfs"
rc=0
err=$(SOLIS_MIGRATE_TOOLS=$W/tools-nosize "$M" check "$W/emptymask.img" 2>&1 >/dev/null) || rc=$?
res "debugfs output without a size is refused cleanly (no traceback)" \
	"$( [ "$rc" != 0 ] && case "$err" in *Traceback*) echo 1 ;; *"/proc: debugfs reports it in a form not understood here"*) echo 0 ;; *) echo 1 ;; esac)"
rc=0
err=$(SOLIS_MIGRATE_TOOLS=$W/tools-biglink "$M" check "$W/emptymask.img" 2>&1 >/dev/null) || rc=$?
res "a symlink target longer than 4096 bytes is refused before it is read" \
	"$( [ "$rc" != 0 ] && case "$err" in *"was read"* | *Traceback*) echo 1 ;; *"/sbin: a symlink target of 5000 bytes"*) echo 0 ;; *) echo 1 ;; esac)"
f=$(fixture dual)
poke "$f" 1024 '\020\040\365\362'
refused "check refuses an image with an f2fs signature next to the ext4 one" "f2fs signature as well" -- check "$f"

echo "== verify-readback"
rb="$W/read back.bin"
truncate -s "$UD_BYTES" "$rb"
dd if="$out/userdata-ext4.img" of="$rb" bs=4M conv=notrunc,sparse status=none
res "a full-size read-back starting with the image passes" "$("$M" verify-readback "$out" "$rb" > /dev/null 2>&1 && echo 0 || echo 1)"
ln "$rb" "$out/userdata-readback.bin"
res "... from the default place in the directory too" "$("$M" verify-readback "$out" > /dev/null 2>&1 && echo 0 || echo 1)"
rm -f "$out/userdata-readback.bin"
head -c "$(stat -c %s "$out/userdata-ext4.img")" "$rb" > "$W/short.bin"
refused "a read-back of only the image's length is refused (not all of userdata)" "not all of userdata" -- verify-readback "$out" "$W/short.bin"
ln -s "$rb" "$W/rblink"
refused "a read-back that is a symlink is refused" "rblink: not a regular file" -- verify-readback "$out" "$W/rblink"
refused "the image itself as the read-back is refused" "is the image itself" -- verify-readback "$out" "$out/userdata-ext4.img"
printf 'X' | dd of="$rb" bs=1 seek=$((3 << 20)) conv=notrunc status=none
refused "a read-back that differs in one byte is refused" "do not boot" -- verify-readback "$out" "$rb"
cp -a "$out" "$W/twolines"
line=$(cat "$W/twolines/userdata-ext4.img.sha256")
printf '%s\n%s\n' "$line" "$line" > "$W/twolines/userdata-ext4.img.sha256"
refused "a checksum file with more than the one entry is refused" "not exactly one entry" -- verify-readback "$W/twolines" "$rb"
cp -a "$out" "$W/othername"
sed -i 's/  userdata-ext4.img$/  other.img/' "$W/othername/userdata-ext4.img.sha256"
refused "a checksum entry for another file is refused" "not exactly one entry" -- verify-readback "$W/othername" "$rb"
cp -a "$out" "$W/changed"
printf 'X' | dd of="$W/changed/userdata-ext4.img" bs=1 seek=$((5 << 20)) conv=notrunc status=none
refused "an image changed after prepare is refused" "no longer matches" -- verify-readback "$W/changed" "$rb"

echo "== sealed backups, --from-userdata, verify-restore"
if [ -s "$UD" ]; then
	mkdir "$W/bk"
	cp --reflink=auto --sparse=always "$UD" "$W/bk/userdata-readback.bin"
	usum=$(sha256sum < "$W/bk/userdata-readback.bin")
	refused "an unsealed backup is refused" "seal the backup first" -- prepare --from-userdata "$W/bk/userdata-readback.bin" --out "$W/fromud"
	"$M" seal-backup "$W/bk/userdata-readback.bin" > /dev/null
	res "seal-backup records the backup's SHA-256 next to it" \
		"$(cd "$W/bk" && sha256sum -c --quiet userdata-readback.bin.sha256 && echo 0 || echo 1)"
	refused "a second seal is refused (never over an existing name)" "exists: not replacing it" -- seal-backup "$W/bk/userdata-readback.bin"
	mkdir -p "$W/badsha" "$W/bk4"
	printf '#!/bin/sh\nprintf "%%064d  -\\n" 0\nexit 1\n' > "$W/badsha/sha256sum"
	chmod 755 "$W/badsha/sha256sum"
	cp --reflink=auto --sparse=always "$UD" "$W/bk4/ud.bin"
	rc=0
	err=$(PATH="$W/badsha:$PATH" "$M" seal-backup "$W/bk4/ud.bin" 2>&1) || rc=$?
	res "seal-backup with a hash command that fails (after printing a digest): nothing sealed, no sidecar" \
		"$( [ "$rc" != 0 ] && [ ! -e "$W/bk4/ud.bin.sha256" ] && ! ls "$W/bk4"/ud.bin.sha256.* > /dev/null 2>&1 &&
			case "$err" in *"nothing sealed"*) echo 0 ;; *) echo 1 ;; esac)"
	rm -f "$W/bk4/ud.bin"
	"$M" prepare --from-userdata "$W/bk/userdata-readback.bin" --out "$W/fromud" > "$W/fromud.log" 2>&1
	res "a sealed backup named like the default read-back: extracted and prepared, its read-back goes elsewhere" \
		"$( [ -f "$W/fromud/userdata-ext4.img" ] && grep -q 'checkpoint: .*unmount' "$W/fromud.log" &&
			grep -qF "mtk.py r userdata '$W/fromud/userdata-readback.bin'" "$W/fromud.log" && echo 0 || echo 1)"
	res "... the backup is only read" "$( [ "$(sha256sum < "$W/bk/userdata-readback.bin")" = "$usum" ] && echo 0 || echo 1)"
	cp --reflink=auto --sparse=always "$W/bk/userdata-readback.bin" "$W/bk/restored.bin"
	res "verify-restore: a read-back equal to the sealed backup passes" \
		"$("$M" verify-restore "$W/bk/userdata-readback.bin" "$W/bk/restored.bin" > /dev/null 2>&1 && echo 0 || echo 1)"
	refused "verify-restore: the backup itself as the read-back is refused" "is the backup itself" -- verify-restore "$W/bk/userdata-readback.bin" "$W/bk/userdata-readback.bin"
	printf 'X' | dd of="$W/bk/restored.bin" bs=1 seek=$((7 << 20)) conv=notrunc status=none
	refused "verify-restore: a read-back that differs is refused" "NOT restored" -- verify-restore "$W/bk/userdata-readback.bin" "$W/bk/restored.bin"
	head -c 1048576 "$W/bk/userdata-readback.bin" > "$W/bk/shortrb.bin"
	refused "verify-restore: a short read-back is refused" "not all of userdata" -- verify-restore "$W/bk/userdata-readback.bin" "$W/bk/shortrb.bin"
	mkdir "$W/bk2"
	cp --reflink=auto --sparse=always "$UD" "$W/bk2/ud.bin"
	"$M" seal-backup "$W/bk2/ud.bin" > /dev/null
	printf 'X' | dd of="$W/bk2/ud.bin" bs=1 seek=$((9 << 20)) conv=notrunc status=none
	refused "a sealed backup changed afterwards is refused" "not the backup that was sealed" -- prepare --from-userdata "$W/bk2/ud.bin" --out "$W/r20"
	mkdir "$W/md"
	cp --reflink=auto --sparse=always "$UD" "$W/md/sb0.bin"
	poke "$W/md/sb0.bin" 3225 '/dev/sdz'
	refused "an f2fs naming a further device in its first superblock: seal-backup refuses it" "first superblock: refused before any tool opens it" -- seal-backup "$W/md/sb0.bin"
	cp --reflink=auto --sparse=always "$UD" "$W/md/sb1.bin"
	poke "$W/md/sb1.bin" 7321 '/dev/sdz'
	refused "an f2fs naming a further device in its second superblock: seal-backup refuses it" "second superblock: refused before any tool opens it" -- seal-backup "$W/md/sb1.bin"
	refused "a backup that is not userdata-sized is refused" "a userdata backup is" -- prepare --from-userdata "$IMG" --out "$W/r21"
	mkdir "$W/bk,3"
	cp --reflink=auto --sparse=always "$UD" "$W/bk,3/ud.bin"
	refused "seal-backup refuses a backup path with a comma (mtkclient would split it when writing it back)" "a comma in a path given to mtkclient" -- seal-backup "$W/bk,3/ud.bin"
fi

echo "$((n - fails)) of $n migrate-to-ext4.sh checks passed"
[ "$fails" = 0 ]
