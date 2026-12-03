#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# sandbox.sh [--work DIR | --ro-work DIR | --file FILE...] [--ro DIR]... [--path DIR]... -- COMMAND [ARG...]
#   Run COMMAND where no block device and nothing else of this host can be
#   reached: a root of its own (tmpfs) with /usr, and /bin, /sbin and /lib*
#   as the host has them (links into usr, or read-only binds), the dynamic
#   loader's cache, an empty mount table (/etc/mtab), a /dev of null, zero,
#   full, random and urandom (each bound on its own), an empty /tmp, and
#   /work, the working directory: DIR (writable with --work, read-only with
#   --ro-work), or else a read-only tmpfs holding only each FILE, a regular
#   file of this host (not a symlink) bound read-only under its own name and
#   checked after binding to be that very file.  Each DIR of --ro and --path
#   is there read-only at its own path (--path: also first in PATH).  Every
#   mount of something of this host is nodev and nosuid; /work and /tmp are
#   noexec as well.  No /proc, /sys or /home, no network, no other process,
#   no descriptor but standard input, output and error (close_range), and no
#   capability: COMMAND runs as the namespace's root with empty bounding,
#   permitted, effective, inheritable and ambient sets and no_new_privs.  A
#   user namespace makes the caller root inside; run as root here it refuses
#   (that root would be the host's).
set -eu
usage() {
	sed -n '3,20p' "$0" >&2
	exit 2
}
nl='
'
work=
wmode=
files=
ro=
path=
while [ $# -gt 0 ]; do
	case "$1" in
	--work | --ro-work)
		[ $# -ge 2 ] && [ -z "$wmode" ] && [ -z "$files" ] || usage
		work=$(cd "$2" && pwd) || usage
		wmode=rw
		[ "$1" = --work ] || wmode=ro
		shift 2
		;;
	--file)
		[ $# -ge 2 ] && [ -z "$wmode" ] || usage
		[ -f "$2" ] && [ ! -L "$2" ] || { echo "sandbox: $2 is not a regular file" >&2; exit 1; }
		fd=$(cd "$(dirname -- "$2")" && pwd) || usage
		fb=$(basename -- "$2")
		case "$fd/$fb" in *"$nl"* | *:*) usage ;; esac
		case "$files" in *"/$fb$nl"*) echo "sandbox: two files named $fb" >&2; exit 1 ;; esac
		files="$files$(stat -c %d:%i -- "$fd/$fb"):$fd/$fb$nl"
		shift 2
		;;
	--ro | --path)
		[ $# -ge 2 ] || usage
		d=$(cd "$2" && pwd) || usage
		case "$d" in *"$nl"* | *:*) usage ;; esac
		ro="$ro$d$nl"
		[ "$1" = --ro ] || path="$path$d:"
		shift 2
		;;
	--) break ;;
	*) usage ;;
	esac
done
[ $# -ge 2 ] && [ "$1" = -- ] || usage
shift
[ "$(id -u)" != 0 ] || { echo "sandbox: refusing to run as root: run it as a normal user (the namespace's root must not be this host's)" >&2; exit 1; }
mp=$(mktemp -d "${TMPDIR:-/tmp}/solis-sandbox.XXXXXX")
trap 'rmdir "$mp" 2>/dev/null' EXIT
rc=0
# shellcheck disable=SC2016
unshare --user --map-root-user --mount --pid --net --ipc --uts --fork --kill-child -- /bin/sh -eu -c '
	r=$1 work=$2 wmode=$3 files=$4 ro=$5 path=$6
	shift 6
	bind() { # bind <from> <to> <options>
		mount --bind "$1" "$2"
		mount -o "remount,bind,$3" "$2"
	}
	mount -t tmpfs -o mode=755,size=16m,nodev,nosuid sandbox "$r"
	mkdir "$r/usr" "$r/dev" "$r/tmp" "$r/work" "$r/etc" "$r/old"
	bind /usr "$r/usr" ro,nodev,nosuid
	for d in bin sbin lib lib32 lib64 libx32; do
		if [ -L "/$d" ]; then
			ln -s "$(readlink "/$d")" "$r/$d"
		elif [ -d "/$d" ]; then
			mkdir "$r/$d"
			bind "/$d" "$r/$d" ro,nodev,nosuid
		fi
	done
	for f in /etc/ld.so.cache /etc/ld.so.conf; do
		[ ! -f "$f" ] || cp "$f" "$r$f"
	done
	[ ! -d /etc/ld.so.conf.d ] || cp -r /etc/ld.so.conf.d "$r/etc/"
	: > "$r/etc/mtab"
	for n in null zero full random urandom; do
		: > "$r/dev/$n"
		bind "/dev/$n" "$r/dev/$n" nosuid,noexec
	done
	mount -t tmpfs -o mode=1777,size=64m,nodev,nosuid,noexec sandbox-tmp "$r/tmp"
	if [ -n "$wmode" ]; then
		bind "$work" "$r/work" "$wmode,nodev,nosuid,noexec"
	else
		mount -t tmpfs -o mode=755,size=1m,nodev,nosuid,noexec sandbox-work "$r/work"
		printf "%s" "$files" | while IFS=: read -r id ino f; do
			b=${f##*/}
			: > "$r/work/$b"
			bind "$f" "$r/work/$b" ro,nodev,nosuid,noexec
			[ "$(stat -c "%F %d:%i" -- "$r/work/$b")" = "regular file $id:$ino" ] ||
				{ echo "sandbox: $f changed before it was bound" >&2; exit 1; }
		done
		mount -o remount,bind,ro,nodev,nosuid,noexec "$r/work"
	fi
	printf "%s" "$ro" | while IFS= read -r d; do
		mkdir -p "$r$d"
		bind "$d" "$r$d" ro,nodev,nosuid
	done
	cd "$r"
	pivot_root . old
	cd /
	python3 -IS -c "import ctypes, os, sys; libc = ctypes.CDLL(None, use_errno=True); libc.umount2(b\"/old\", 2) == 0 or sys.exit(\"sandbox: cannot detach the old root: \" + os.strerror(ctypes.get_errno()))"
	rmdir /old
	cd /work
	export PATH=${path}/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/work TMPDIR=/tmp LC_ALL=C
	exec python3 -IS -c "
import ctypes, errno, os, sys
libc = ctypes.CDLL(None, use_errno=True)
libc.syscall.restype = ctypes.c_long
libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
libc.prctl.restype = ctypes.c_int
libc.capset.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
libc.capset.restype = ctypes.c_int
def ok(r, what):
    if r != 0:
        sys.exit(\"sandbox: %s: %s\" % (what, os.strerror(ctypes.get_errno())))
ok(libc.syscall(ctypes.c_long(436), ctypes.c_uint(3), ctypes.c_uint(0xffffffff), ctypes.c_uint(0)), \"close_range\")
ok(libc.prctl(38, 1, 0, 0, 0), \"no_new_privs\")
ok(libc.prctl(47, 4, 0, 0, 0), \"clearing the ambient set\")
c = 0
while True:
    ctypes.set_errno(0)
    r = libc.prctl(23, c, 0, 0, 0)
    if r < 0:
        err = ctypes.get_errno()
        if err != errno.EINVAL or c == 0:
            sys.exit(\"sandbox: probing the bounding set (cap %d): %s\" % (c, os.strerror(err)))
        break
    ok(libc.prctl(24, c, 0, 0, 0), \"clearing the bounding set\")
    c += 1
class Head(ctypes.Structure):
    _fields_ = [(\"version\", ctypes.c_uint32), (\"pid\", ctypes.c_int)]
class Data(ctypes.Structure):
    _fields_ = [(\"effective\", ctypes.c_uint32), (\"permitted\", ctypes.c_uint32), (\"inheritable\", ctypes.c_uint32)]
ok(libc.capset(ctypes.byref(Head(0x20080522, 0)), (Data * 2)()), \"dropping the capabilities\")
os.execvp(sys.argv[1], sys.argv[1:])
" "$@"
' sandbox "$mp" "$work" "$wmode" "$files" "$ro" "$path" "$@" || rc=$?
exit "$rc"
