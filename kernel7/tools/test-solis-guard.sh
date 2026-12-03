#!/bin/sh
# Host tests of solis-guard, each case run twice: the static ARM build of the
# initramfs (under the qemu-arm binfmt handler the Debian builder needs as
# well) and a build for this host with AddressSanitizer and
# UndefinedBehaviorSanitizer (any finding fails the run).  inspect-root: the
# format and eligibility checks of init and its interpreter, path resolution
# confined to the root, FIFOs and sockets refused unopened, names printed as
# one line each, os-release read through the file found; measure: the
# canonical tree digest against an independent implementation; the mount
# helpers in a user and mount namespace (mount points with spaces, tabs,
# newlines and backslashes, stacked and busy mounts); and a trap that would
# leave a mark if anything from a tree were executed.
set -eu
K7=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=SCRIPTDIR/../env.sh
. "$K7/env.sh"
A=$K7/initramfs/alpine-root
W=$(mktemp -d "${TMPDIR:-/tmp}/solis-guard-test.XXXXXX")
trap 'rm -rf "${W:?}"' EXIT
fails=0
n=0
export PYTHONDONTWRITEBYTECODE=1

"${CROSS_COMPILE}gcc" -O2 -Wall -Wextra -Werror -ffreestanding -nostdlib -static -fno-ident \
	-Wl,--build-id=none "$K7/tools/solis-guard.c" -o "$W/solis-guard"
if ! "${HOSTCC:-gcc}" -DSOLIS_HOSTED -g -O1 -Wall -Wextra -Werror -fsanitize=address,undefined \
	-fno-sanitize-recover=all -fno-omit-frame-pointer "$K7/tools/solis-guard.c" -o "$W/solis-guard-san"; then
	echo "  FAIL  cannot build solis-guard with -fsanitize=address,undefined for this host (${HOSTCC:-gcc})"
	exit 1
fi
export ASAN_OPTIONS=detect_leaks=0:abort_on_error=0:exitcode=99
export UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1:exitcode=99

# a root like Debian's: /sbin -> usr/sbin, init -> ../lib/systemd/systemd,
# /lib -> usr/lib, os-release -> ../usr/lib/os-release
tree() {
	r=$W/$1
	mkdir -p "$r/usr/sbin" "$r/usr/lib/systemd" "$r/etc" "$r/run" "$r/sys" "$r/dev" "$r/proc"
	ln -s usr/sbin "$r/sbin"
	ln -s usr/lib "$r/lib"
	ln -s ../lib/systemd/systemd "$r/usr/sbin/init"
	cp "$A/bin/busybox" "$r/usr/lib/systemd/systemd"
	cp "$A/lib/ld-musl-armhf.so.1" "$r/usr/lib/ld-musl-armhf.so.1"
	chmod 755 "$r/usr/lib/systemd/systemd" "$r/usr/lib/ld-musl-armhf.so.1"
	printf 'NAME="Test"\nPRETTY_NAME="test"\nID=test\n' > "$r/usr/lib/os-release"
	ln -s ../usr/lib/os-release "$r/etc/os-release"
	echo "$r"
}

# elf_patch <file> <what>: break one thing of the first PT_LOAD or the header
elf_patch() {
	python3 -I - "$1" "$2" <<'PY'
import struct, sys
p, what = sys.argv[1], sys.argv[2]
b = bytearray(open(p, "rb").read())
phoff, = struct.unpack_from("<I", b, 28)
phnum, = struct.unpack_from("<H", b, 44)
load = next(phoff + i * 32 for i in range(phnum) if struct.unpack_from("<I", b, phoff + i * 32)[0] == 1)
off, va, pa, fsz, msz = struct.unpack_from("<IIIII", b, load + 4)
if what == "filesz":
    struct.pack_into("<I", b, load + 16, msz + 4096)
elif what == "offset":
    struct.pack_into("<I", b, load + 4, len(b))
elif what == "entry":
    struct.pack_into("<I", b, 24, 0xfffffff0)
open(p, "wb").write(b)
PY
}

# the canonical tree digest, written independently of solis-guard
treeid() {
	python3 -I - "$1" <<'PY'
import hashlib, os, stat, sys
root = sys.argv[1]
recs = []
for dp, dns, fns in os.walk(root):
    for n in dns + fns:
        p = os.path.join(dp, n)
        st = os.lstat(p)
        m, payload = st.st_mode, b""
        if stat.S_ISLNK(m):
            payload, m = os.fsencode(os.readlink(p)), 0o120777
        elif stat.S_ISREG(m):
            payload = open(p, "rb").read()
        dev = stat.S_ISCHR(m) or stat.S_ISBLK(m)
        rdev = (os.major(st.st_rdev), os.minor(st.st_rdev)) if dev else (0, 0)
        recs.append((os.fsencode(os.path.relpath(p, root)), m, st.st_uid, st.st_gid, *rdev, len(payload), payload))
recs.sort(key=lambda r: r[0].replace(b"/", b"\0"))
h = hashlib.sha256()
for r in recs:
    h.update(r[0] + b"\0" + b"".join(b"%08x" % v for v in r[1:7]) + r[7])
print(h.hexdigest())
PY
}

GUARDS="arm san"
guard() { # guard arm|san: the binary
	if [ "$1" = arm ]; then echo "$W/solis-guard"; else echo "$W/solis-guard-san"; fi
}

check() { # check <name> <0|1> <ok?>
	n=$((n + 1))
	if [ "$2" = 0 ]; then
		echo "  ok    $1"
	else
		echo "  FAIL  $1: $3"
		fails=$((fails + 1))
	fi
}

expect() { # expect <name> <rc> <stdout+stderr substring> -- args (run with each guard)
	name=$1 want=$2 sub=$3
	shift 4
	for k in $GUARDS; do
		rc=0
		out=$(timeout 30 "$(guard "$k")" "$@" 2>&1) || rc=$?
		if [ "$rc" = "$want" ] && case "$out" in *"$sub"*) true ;; *) false ;; esac; then
			check "[$k] $name" 0 ""
		else
			check "[$k] $name" 1 "rc=$rc: $out"
		fi
	done
}

r=$(tree good)
expect "Debian-like tree accepted: init, interpreter, os-release name and id, one line each" 0 \
	"init=/usr/lib/systemd/systemd
interp=/usr/lib/ld-musl-armhf.so.1
os=test
id=test" -- inspect-root "$r"

r=$(tree osctl)
printf 'PRETTY_NAME="two\nlines\001"\nID=x\nPRETTY_NAME="Debian \033[1m13"\n' > "$r/usr/lib/os-release"
expect "os-release text is printed as printable ASCII on one line" 0 "os=Debian ?[1m13
id=x" -- inspect-root "$r"

r=$(tree osbig)
head -c 9000 /dev/zero | tr '\0' '#' > "$r/usr/lib/os-release"
expect "an os-release larger than 8 KiB is refused" 1 "not a small regular file" -- inspect-root "$r"

# A RESOLVE_IN_ROOT walk through ".." (init -> ../lib/systemd/systemd) fails
# with EAGAIN when a rename anywhere races it, as the rescue monitor's
# heartbeat does every 2 s: the guard retries it
r=$(tree race)
: > "$W/race-a"
sh -c 'while :; do mv "$1/race-a" "$1/race-b"; mv "$1/race-b" "$1/race-a"; done' sh "$W" 2>/dev/null &
rp=$!
trap 'kill "$rp" 2>/dev/null || :; rm -rf "${W:?}"' EXIT
for k in $GUARDS; do
	f=0
	i=0
	while [ "$i" -lt 1000 ]; do
		"$(guard "$k")" inspect-root "$r" > /dev/null 2>&1 || f=$((f + 1))
		i=$((i + 1))
	done
	check "[$k] inspect-root through '..' never fails while renames race it (openat2 EAGAIN retried)" "$([ "$f" = 0 ] && echo 0 || echo 1)" "$f of 1000 failed"
done
kill "$rp"
wait "$rp" 2>/dev/null || true

# the same trees as an ext4 image through debian/rootcheck.py, the host-side
# check of migrate-to-ext4.sh: it must decide as the guard does on the device
rootcheck() { # rootcheck <tree>: its verdict on an ext4 image of the tree
	mkdir -p "$1/usr/sbin"
	printf '#!/bin/sh\n' > "$1/usr/sbin/solis-grow-root"
	chmod 755 "$1/usr/sbin/solis-grow-root"
	rm -f "$W/rootcheck.img"
	mke2fs -q -F -t ext4 -d "$1" "$W/rootcheck.img" 64M
	python3 -I "$K7/debian/rootcheck.py" "$W/rootcheck.img" 2>&1
}
osr() { # osr <tree> <bytes>: a valid os-release of exactly that size
	python3 -I -c 'import sys; t = b"PRETTY_NAME=\"test\"\nID=test\n"; open(sys.argv[1], "wb").write(t + b"#" * (int(sys.argv[2]) - len(t)))' \
		"$1/usr/lib/os-release" "$2"
}
r=$(tree os8192)
osr "$r" 8192
expect "an os-release of 8192 bytes is accepted" 0 "os=test" -- inspect-root "$r"
rc=0
o=$(rootcheck "$r") || rc=$?
check "rootcheck.py accepts the same 8192-byte os-release" "$rc" "$o"
r=$(tree os8193)
osr "$r" 8193
expect "an os-release of 8193 bytes is refused" 1 "not a small regular file" -- inspect-root "$r"
case "$(rootcheck "$r")" in
*"os-release is not a regular file of at most 8192 bytes"*) check "rootcheck.py refuses the same 8193-byte os-release" 0 "" ;;
*) check "rootcheck.py refuses the same 8193-byte os-release" 1 "$(rootcheck "$r")" ;;
esac
r=$(tree osfallback)
rm "$r/etc/os-release"
ln -s ../nowhere "$r/etc/os-release"
expect "a dangling /etc/os-release falls back to /usr/lib/os-release" 0 "os=test" -- inspect-root "$r"
rc=0
o=$(rootcheck "$r") || rc=$?
check "rootcheck.py falls back the same way" "$rc" "$o"
r=$(tree osacc)
rm "$r/etc/os-release"
mkdir "$r/etc/shut"
ln -s shut/os-release "$r/etc/os-release"
chmod 000 "$r/etc/shut"
expect "an /etc/os-release that cannot be looked up (no access) is final: no fallback to /usr/lib/os-release" 1 \
	"/etc/os-release: not accessible" -- inspect-root "$r"
chmod 755 "$r/etc/shut"
# an fstat of the /etc/os-release found that fails, even with an errno a
# lookup gives for a missing file, is final (a host build without the
# sanitizers, which refuse a preload, and a shim failing that one fstat)
cat > "$W/fstat-fault.c" <<'EOF'
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int fstatat(int dirfd, const char *path, struct stat *st, int flags)
{
	static int (*real)(int, const char *, struct stat *, int);
	char p[64], t[4096];
	ssize_t n;
	const char *e = getenv("SOLIS_FSTAT_ERRNO");

	if (!real)
		real = (int (*)(int, const char *, struct stat *, int))dlsym(RTLD_NEXT, "fstatat");
	if (e && path && !*path && (flags & AT_EMPTY_PATH)) {
		snprintf(p, sizeof(p), "/proc/self/fd/%d", dirfd);
		n = readlink(p, t, sizeof(t) - 1);
		if (n > 15) {
			t[n] = '\0';
			if (strcmp(t + n - 15, "/etc/os-release") == 0) {
				errno = atoi(e);
				return -1;
			}
		}
	}
	return real(dirfd, path, st, flags);
}
EOF
if "${HOSTCC:-gcc}" -shared -fPIC -O1 -Wall -Wextra -Werror "$W/fstat-fault.c" -o "$W/fstat-fault.so" -ldl &&
	"${HOSTCC:-gcc}" -DSOLIS_HOSTED -O1 -Wall -Wextra -Werror "$K7/tools/solis-guard.c" -o "$W/solis-guard-plain"; then
	r=$(tree osfstat)
	rm "$r/etc/os-release"
	printf 'ID=etc\n' > "$r/etc/os-release"
	o=$("$W/solis-guard-plain" inspect-root "$r" 2>&1) || true
	case "$o" in *id=etc*) v=0 ;; *) v=1 ;; esac
	check "[host] (without the fault, /etc/os-release is read)" "$v" "$o"
	for e in 2 40 20; do
		rc=0
		o=$(SOLIS_FSTAT_ERRNO=$e LD_PRELOAD="$W/fstat-fault.so" "$W/solis-guard-plain" inspect-root "$r" 2>&1) || rc=$?
		v=1
		[ "$rc" = 1 ] && case "$o" in *"/etc/os-release: cannot stat what was found"*) v=0 ;; esac
		check "[host] an fstat of the /etc/os-release found failing with errno $e is final: no fallback to /usr/lib/os-release" "$v" "rc=$rc: $o"
	done
else
	check "[host] the fstat fault shim and a plain host build" 1 "cannot build them"
fi
r=$(tree osdir)
rm "$r/etc/os-release"
mkdir "$r/etc/os-release"
expect "a directory as /etc/os-release is refused (no fallback: it was found)" 1 "not a small regular file" -- inspect-root "$r"
case "$(rootcheck "$r")" in
*"os-release is not a regular file"*) check "rootcheck.py refuses it as well" 0 "" ;;
*) check "rootcheck.py refuses it as well" 1 "$(rootcheck "$r")" ;;
esac

r=$(tree osfifo)
rm "$r/usr/lib/os-release"
mkfifo "$r/usr/lib/os-release"
expect "a FIFO as os-release is refused without opening it" 1 "/etc/os-release: not a small regular file" -- inspect-root "$r"

r=$(tree fifo)
rm "$r/usr/lib/systemd/systemd"
mkfifo "$r/usr/lib/systemd/systemd"
expect "a FIFO as init is refused without opening it (no hang)" 1 "/sbin/init: not a regular file" -- inspect-root "$r"

r=$(tree sock)
rm "$r/usr/lib/systemd/systemd"
python3 -I -c 'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' "$r/usr/lib/systemd/systemd"
expect "a socket as init is refused" 1 "/sbin/init: not a regular file" -- inspect-root "$r"

r=$(tree newline)
mv "$r/usr/lib/systemd/systemd" "$r/usr/lib/systemd/sys
temd"
rm "$r/usr/sbin/init"
ln -s "../lib/systemd/sys
temd" "$r/usr/sbin/init"
expect "a newline in init's name is printed as '?' (one line per field)" 0 "init=/usr/lib/systemd/sys?temd
interp=" -- inspect-root "$r"

r=$(tree script)
rm "$r/usr/lib/systemd/systemd"
printf '#!/bin/sh\ntouch %s/EXECUTED\n# padding so that the file is as long as an ELF header\n' "$W" > "$r/usr/lib/systemd/systemd"
chmod 755 "$r/usr/lib/systemd/systemd"
expect "a script as init is refused (only ELF is accepted)" 1 "not an ELF file" -- inspect-root "$r"

r=$(tree escape)
rm "$r/usr/sbin/init"
ln -s /../../../../../../bin/sh "$r/usr/sbin/init"
expect "an absolute symlink with .. cannot leave the root" 1 "/sbin/init: missing" -- inspect-root "$r"

r=$(tree climb)
rm "$r/usr/sbin/init"
ln -s ../../../../../../usr/lib/systemd/systemd "$r/usr/sbin/init"
expect "a relative symlink climbing above the root stays inside it" 0 "init=/usr/lib/systemd/systemd" -- inspect-root "$r"

r=$(tree loop)
rm "$r/usr/sbin/init"
ln -s init2 "$r/usr/sbin/init"
ln -s init "$r/usr/sbin/init2"
expect "a symlink loop is refused" 1 "too many symlinks" -- inspect-root "$r"

r=$(tree slash)
rm "$r/usr/sbin/init"
ln -s ../lib/systemd/systemd/ "$r/usr/sbin/init"
expect "a symlink ending in a slash to a regular file is refused (as the kernel does)" 1 "not a directory on the way" -- inspect-root "$r"

r=$(tree dir)
rm "$r/usr/lib/systemd/systemd"
mkdir "$r/usr/lib/systemd/systemd"
expect "a directory as init is refused" 1 "not a regular file" -- inspect-root "$r"

r=$(tree noexec)
chmod 644 "$r/usr/lib/systemd/systemd"
expect "a non-executable init is refused" 1 "/sbin/init: not executable" -- inspect-root "$r"

r=$(tree foreign)
cp /bin/true "$r/usr/lib/systemd/systemd"
expect "a host (non-ARM) ELF as init is refused" 1 "not a 32-bit little-endian ARM EABI5 ELF" -- inspect-root "$r"

r=$(tree filesz)
elf_patch "$r/usr/lib/systemd/systemd" filesz
expect "a loadable segment larger on disk than in memory is refused" 1 "larger on disk than in memory" -- inspect-root "$r"

r=$(tree offset)
elf_patch "$r/usr/lib/systemd/systemd" offset
expect "a loadable segment beyond the end of the file is refused" 1 "lies outside the file" -- inspect-root "$r"

r=$(tree entry)
elf_patch "$r/usr/lib/systemd/systemd" entry
expect "an entry point outside executable code is refused" 1 "entry point not in executable code" -- inspect-root "$r"

r=$(tree nointerp)
rm "$r/usr/lib/ld-musl-armhf.so.1"
expect "init whose program interpreter is missing is refused" 1 "program interpreter of /sbin/init: missing" -- inspect-root "$r"

r=$(tree interp644)
chmod 644 "$r/usr/lib/ld-musl-armhf.so.1"
expect "a non-executable (mode 0644) interpreter is refused" 1 "program interpreter of /sbin/init: not executable" -- inspect-root "$r"

r=$(tree interpexe)
rm "$r/usr/lib/ld-musl-armhf.so.1"
cp "$A/bin/busybox" "$r/usr/lib/ld-musl-armhf.so.1"
expect "an interpreter that needs an interpreter itself is refused" 1 "names an interpreter of its own" -- inspect-root "$r"

r=$(tree interplink)
mkdir -p "$r/opt/x"
mv "$r/usr/lib/ld-musl-armhf.so.1" "$r/opt/x/ld.so"
ln -s /opt/x/ld.so "$r/usr/lib/ld-musl-armhf.so.1"
expect "an interpreter behind an absolute symlink resolves inside the root" 0 "interp=/opt/x/ld.so" -- inspect-root "$r"

r=$(tree interpexec)
rm "$r/usr/lib/ld-musl-armhf.so.1"
cp "$W/solis-guard" "$r/usr/lib/ld-musl-armhf.so.1"
expect "an interpreter that is an executable, not a shared object, is refused" 1 "not an ELF shared object" -- inspect-root "$r"

r=$(tree static)
cp "$W/solis-guard" "$r/usr/lib/systemd/systemd"
expect "a static ARM init needs no interpreter" 0 "interp=none" -- inspect-root "$r"

r=$(tree noosr)
rm "$r/etc/os-release" "$r/usr/lib/os-release"
expect "a root without os-release is refused" 1 "/etc/os-release: missing" -- inspect-root "$r"

r=$(tree truncated)
head -c 40 "$A/bin/busybox" > "$r/usr/lib/systemd/systemd"
expect "a truncated ELF is refused" 1 "too short for an ELF header" -- inspect-root "$r"

r=$(tree noproc)
rmdir "$r/proc"
expect "a root without /proc to hand over to is refused" 1 "proc: not a directory of the root" -- inspect-root "$r"

r=$(tree runlink)
rmdir "$r/run"
ln -s /tmp "$r/run"
expect "a root whose /run is a symlink is refused" 1 "run: not a directory of the root" -- inspect-root "$r"

# a root at a path too long for /proc to show: the names fall back to "?"
r=$(tree deep-src)
deep() { # deep <command...>: run it in the deep directory (made on first use)
	(
		cd "$W"
		mkdir -p deep
		cd deep
		i=0
		while [ "$i" -lt 18 ]; do
			c=$(printf '%0250d' "$i")
			mkdir -p "$c"
			cd -P "$c"
			i=$((i + 1))
		done
		[ -e sbin ] || (cd "$r" && tar cf - .) | tar xf -
		"$@"
	)
}
for k in $GUARDS; do
	rc=0
	out=$(deep timeout 30 "$(guard "$k")" inspect-root . 2>&1) || rc=$?
	name="a root at a path too long for /proc: names printed as '?', nothing read out of bounds"
	case "$rc:$out" in
	"0:init=?
interp=?
os=test
id=test") check "[$k] $name" 0 "" ;;
	*) check "[$k] $name" 1 "rc=$rc: $out" ;;
	esac
done

# measure against the independent digest: names sorting differently by
# component than by byte (a, a-c, a/b), a space and a newline in names, a
# FIFO, an empty file, a large file, symlinks
m=$W/mtree
mkdir -p "$m/a/b" "$m/a-c" "$m/x y" "$m/nl
x"
echo hi > "$m/a/b/f"
ln -s ../a "$m/a-c/l"
printf z > "$m/x y/e"
printf q > "$m/nl
x/f"
mkfifo "$m/fifo"
: > "$m/empty"
head -c 300000 /dev/urandom > "$m/a/big"
chmod 4750 "$m/a/b/f"
want=$(treeid "$m")
expect "measure: the canonical tree digest of an awkward tree equals the independent one" 0 "$want" -- measure "$m"
want=$(treeid "$A")
expect "measure: the digest of the Alpine root equals the independent one" 0 "$want" -- measure "$A"

: > "$W/plainfile"
expect "claim refuses something that is not a block device" 1 "not a block device" -- claim "$W/plainfile"
expect "usage error" 2 "usage" -- frobnicate
expect "a malformed device number is a usage error" 2 "usage" -- umount-dev 1:2:3

# the mount helpers, in a user and mount namespace of their own
if ! unshare --user --map-root-user --mount true 2>/dev/null; then
	check "user and mount namespaces for the mount helper tests" 1 "unshare --user --map-root-user --mount is not allowed here"
else
	cat > "$W/mounts.sh" <<'EOF'
G=$1 B=$2 X=$3
g() { "$G" "$@"; }
cnt() { awk -v p="$1" 'index($5, p) == 1' /proc/self/mountinfo | wc -l; }
dev() { awk -v p="$1" '$5 == p { print $3 }' /proc/self/mountinfo; }
mkdir "$B/old"
mount -t tmpfs t "$B/old"
for d in "a b" "$(printf 'tab\there')" "$(printf 'nl\nline')" 'back\011slash' 'back\134x' plain; do
	mkdir "$B/old/$d"
	mount -t tmpfs t "$B/old/$d"
	mkdir "$B/old/$d/in"
	mount -t tmpfs t "$B/old/$d/in"
done
mkdir "$B/old/stack"
mount -t tmpfs t "$B/old/stack"
mount -t tmpfs t "$B/old/stack"
[ "$(cnt "$B/old")" = 15 ] || { echo "fixture: $(cnt "$B/old") mounts"; exit 1; }
g umount-tree "$B/old" || { echo "umount-tree status $?"; exit 1; }
[ "$(cnt "$B/old")" = 0 ] || { echo "umount-tree left $(cnt "$B/old") mounts"; exit 1; }
echo T1
mkdir "$B/old2"
mount -t tmpfs t "$B/old2"
mkdir "$B/old2/busy" "$B/old2/free" "$B/old2/other"
mount -t tmpfs t "$B/old2/busy"
mount -t tmpfs t "$B/old2/free"
mount -t tmpfs t "$B/old2/other"
(cd "$B/old2/busy" && exec sleep 60) &
hb=$!
(cd "$B/old2/other" && exec sleep 60) &
ho=$!
sleep 0.5
rc=0
left=$(g umount-tree "$B/old2" "$(dev "$B/old2/busy")") || rc=$?
[ "$rc" = 1 ] || { echo "busy listed device: status $rc"; exit 1; }
case "$left" in *"$B/old2/busy"*) ;; *) echo "busy mount not reported: $left"; exit 1 ;; esac
grep -q " $B/old2/other " /proc/self/mountinfo || { echo "an unlisted busy mount was detached while a listed one was stuck"; exit 1; }
echo T2
kill "$hb"
wait "$hb" 2>/dev/null || true
g umount-tree "$B/old2" "$(dev "$B/old2/busy")" || { echo "after release: status $?"; exit 1; }
[ "$(cnt "$B/old2")" = 0 ] || { echo "an unlisted busy mount was not detached lazily"; exit 1; }
kill "$ho"
echo T3
mkdir "$B/d1" "$B/d2"
mount -t tmpfs t "$B/d1"
dv=$(dev "$B/d1")
mount --bind "$B/d1" "$B/d2"
g remount-ro-dev "$dv" || { echo "remount-ro-dev status $?"; exit 1; }
if touch "$B/d2/x" 2>/dev/null; then echo "still writable after remount-ro-dev"; exit 1; fi
echo T4
g umount-dev "$dv" || { echo "umount-dev status $?"; exit 1; }
[ -z "$(awk -v d="$dv" '$3 == d' /proc/self/mountinfo)" ] || { echo "umount-dev left mounts"; exit 1; }
echo T5
mkdir "$B/m"
mount -t tmpfs t "$B/m"
mkdir "$B/m/sub"
mount -t tmpfs t "$B/m/sub"
if g measure "$B/m" 2>/dev/null; then echo "measure crossed into another mount"; exit 1; fi
echo T6
mkdir "$B/old3"
mount -t tmpfs t "$B/old3"
mkdir "$B/old3/busy"
mount -t tmpfs t "$B/old3/busy"
(cd "$B/old3/busy" && exec sleep 60) &
hw=$!
sleep 0.5
rc=0
left=$(g umount-tree "$B/old3" "$(dev "$B/old3/busy" | cut -d: -f1):*") || rc=$?
kill "$hw"
[ "$rc" = 1 ] || { echo "a busy mount of a wildcard device: status $rc"; exit 1; }
case "$left" in *"$B/old3/busy"*) ;; *) echo "wildcard busy mount not reported: $left"; exit 1 ;; esac
echo T7
mount -t tmpfs t "$X/etc/osm"
printf 'ID=elsewhere\n' > "$X/etc/osm/os-release"
rc=0
o=$(g inspect-root "$X" 2>&1) || rc=$?
umount "$X/etc/osm"
[ "$rc" = 1 ] && case "$o" in *"/etc/os-release: crosses into another mount"*) true ;; *) false ;; esac ||
	{ echo "an /etc/os-release in another mount: status $rc: $o"; exit 1; }
echo T11
mkdir "$B/hide"
mount -t tmpfs t "$B/hide"
lo=$(dev "$B/hide")
: > "$B/hide/under"
mount -t tmpfs t "$B/hide"
rc=0
g remount-ro-dev "$lo" > /dev/null || rc=$?
[ "$rc" = 1 ] || { echo "remount-ro-dev of a mount hidden below another: status $rc"; exit 1; }
touch "$B/hide/top" 2>/dev/null || { echo "the other mount on top was made read-only"; exit 1; }
[ "$(awk -v p="$B/hide" -v d="$lo" '$5 == p && $3 == d { print substr($6, 1, 2) }' /proc/self/mountinfo)" = rw ] ||
	{ echo "the hidden mount was changed"; exit 1; }
echo T8
rc=0
left=$(g umount-dev "$lo") || rc=$?
[ "$rc" = 1 ] || { echo "umount-dev of a mount hidden below another: status $rc"; exit 1; }
[ "$(cnt "$B/hide")" = 2 ] || { echo "umount-dev took the other mount on top away"; exit 1; }
umount "$B/hide"
[ -e "$B/hide/under" ] || { echo "fixture: the hidden mount is not the one below"; exit 1; }
g umount-dev "$lo" || { echo "umount-dev once visible: status $?"; exit 1; }
[ "$(cnt "$B/hide")" = 0 ] || { echo "umount-dev left the mount once it was visible"; exit 1; }
echo T9
mkdir "$B/lz"
mount -t tmpfs t "$B/lz"
(cd "$B/lz" && exec sleep 60) &
hx=$!
sleep 0.5
mount -t tmpfs t "$B/lz"
top=$(awk -v p="$B/lz" '$5 == p { d = $3 } END { print d }' /proc/self/mountinfo)
(cd "$B/lz" && exec sleep 60) &
hy=$!
sleep 0.5
rc=0
g umount-tree "$B/lz" "$top" > /dev/null || rc=$?
[ "$rc" = 1 ] && [ "$(cnt "$B/lz")" = 2 ] ||
	{ echo "a busy mount below a busy mount of a listed device was detached lazily (status $rc, $(cnt "$B/lz") left)"; exit 1; }
kill "$hx" "$hy"
wait "$hx" "$hy" 2>/dev/null || true
g umount-tree "$B/lz" "$top" || { echo "after release: status $?"; exit 1; }
echo T10
EOF
	cat > "$W/mounts-xdev.sh" <<'EOF'
G=$1 B=$2 X=$3
g() { "$G" "$@"; }
mkdir "$B/m"
mount -t tmpfs t "$B/m"
mkdir "$B/m/sub"
mount -t tmpfs t "$B/m/sub"
if g measure "$B/m" 2>/dev/null; then echo "measure crossed into another mount"; exit 1; fi
echo T6
mount -t tmpfs t "$X/etc/osm"
printf 'ID=elsewhere\n' > "$X/etc/osm/os-release"
rc=0
o=$(g inspect-root "$X" 2>&1) || rc=$?
umount "$X/etc/osm"
[ "$rc" = 1 ] && case "$o" in *"/etc/os-release: crosses into another mount"*) true ;; *) false ;; esac ||
	{ echo "an /etc/os-release in another mount: status $rc: $o"; exit 1; }
echo T11
EOF
	cat > "$W/probe-mntid.c" <<'EOF'
typedef unsigned int u32;
typedef unsigned long long u64;
static u64 sx[32];
static inline long sc5(long n, long a, long b, long c, long d, long e) {
	register long r7 __asm__("r7") = n, r0 __asm__("r0") = a, r1 __asm__("r1") = b,
		      r2 __asm__("r2") = c, r3 __asm__("r3") = d, r4 __asm__("r4") = e;
	__asm__ volatile("svc 0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2), "r"(r3), "r"(r4) : "memory");
	return r0;
}
void _start(void) {
	u32 mask = 0;
	u64 id = 0;
	long r = sc5(397, -100, (long)"/", 0x100 | 0x4000, 0x1000, (long)sx);
	long rc = 1;
	if (r == 0) {
		mask = (u32)(sx[0] & 0xffffffffULL);
		id = sx[18];
		rc = ((mask & 0x1000) && id != 0) ? 0 : 42;
	}
	sc5(248, rc, 0, 0, 0, 0);
}
EOF
	"${CROSS_COMPILE}gcc" -O2 -Wall -Wextra -Werror -ffreestanding -nostdlib -static -fno-ident \
		-Wl,--build-id=none "$W/probe-mntid.c" -o "$W/probe-mntid"
	arm_mntid=0
	probe_rc=0
	"$W/probe-mntid" || probe_rc=$?
	case "$probe_rc" in
	0) arm_mntid=1 ;;
	42) arm_mntid=0 ;;
	*)
		check "[arm] statx stx_mnt_id capability probe" 1 "unexpected probe exit $probe_rc"
		arm_mntid=-1
		;;
	esac
	skipped=0
	for k in $GUARDS; do
		if [ "$k" = arm ] && [ "$arm_mntid" -lt 0 ]; then
			continue
		fi
		B=$W/mnt-$k
		mkdir -p "$B"
		rc=0
		X=$(tree "xdev-$k")
		rm "$X/etc/os-release"
		mkdir "$X/etc/osm"
		ln -s osm/os-release "$X/etc/os-release"
		if [ "$k" = arm ] && [ "$arm_mntid" = 0 ]; then
			echo "  SKIP  [arm] 9 statx stx_mnt_id mount helper tests (host qemu-arm drops stx_mnt_id; requires qemu-user >= 11.0; [san] verifies all 11 natively)"
			skipped=$((skipped + 9))
			out=$(unshare --user --map-root-user --mount sh -eu "$W/mounts-xdev.sh" "$(guard "$k")" "$B" "$X" 2>&1) || rc=$?
			for t in "T6:measure refuses to cross into another mount" \
				"T11:an /etc/os-release in another mount is final (crosses into another mount): no fallback to /usr/lib/os-release"; do
				case "$out" in
				*"${t%%:*}"*) check "[$k] ${t#*:}" 0 "" ;;
				*) check "[$k] ${t#*:}" 1 "rc=$rc: $out" ;;
				esac
			done
			continue
		fi
		out=$(unshare --user --map-root-user --mount sh -eu "$W/mounts.sh" "$(guard "$k")" "$B" "$X" 2>&1) || rc=$?
		for t in "T1:unmounts a tree below a mount point with spaces, tabs, newlines, backslashes, stacked mounts" \
			"T2:a busy mount of a listed device is reported; nothing is detached lazily meanwhile" \
			"T3:once released all goes; an unlisted busy mount is detached lazily" \
			"T4:remount-ro-dev makes every mount of the device read-only" \
			"T5:umount-dev removes every mount of the device" \
			"T6:measure refuses to cross into another mount" \
			"T7:a listed device given as major:* (any loop device) counts for every minor" \
			"T8:remount-ro-dev refuses a mount hidden below another one (of another device) and changes neither" \
			"T9:umount-dev leaves a hidden mount and the one on top alone, and removes it once it is visible" \
			"T10:umount-tree never lazily detaches a mount with a busy mount of a listed device stacked on it" \
			"T11:an /etc/os-release in another mount is final (crosses into another mount): no fallback to /usr/lib/os-release"; do
			case "$out" in
			*"${t%%:*}"*) check "[$k] ${t#*:}" 0 "" ;;
			*) check "[$k] ${t#*:}" 1 "rc=$rc: $out" ;;
			esac
		done
	done
fi

n=$((n + 1))
if [ -e "$W/EXECUTED" ]; then
	echo "  FAIL  something from a tested root was executed"
	fails=$((fails + 1))
else
	echo "  ok    nothing from any tested root was executed"
fi
if [ "${skipped:-0}" = 0 ]; then
	echo "$((n - fails)) of $n solis-guard checks passed (each case on the ARM build and the ASan/UBSan host build)"
else
	echo "$((n - fails)) of $n solis-guard checks passed ($skipped [arm] statx stx_mnt_id mount checks skipped under qemu-user < 11.0; [san] verified all 11 natively)"
fi
[ "$fails" = 0 ]
