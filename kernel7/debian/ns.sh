#!/bin/sh
# Unprivileged "root": run commands inside a user namespace in which the calling
# user is uid 0 and the user's /etc/subuid range provides uids 1..65536.  Files
# created there are owned by ordinary host ids, so nothing here needs sudo, yet
# chown, chroot and the mounts a package installation wants all work.
#
#   ns.sh run   <command...>          run a host command as namespace root
#   ns.sh chroot <rootfs> <command...> chroot into <rootfs> (any architecture
#                                      the host has a binfmt_misc handler for)
#
# Inside the chroot: fresh /proc, a tmpfs /dev with the usual character devices
# bound from the host, devpts, tmpfs on /run and /tmp, and the host's
# resolv.conf (bind-mounted, so it never ends up in the tree).
set -e

usage() {
	sed -n '2,13p' "$0" >&2
	exit 2
}

[ $# -ge 2 ] || usage
mode=$1
shift

case "$mode" in
run)
	exec unshare --user --map-root-user --map-auto --mount -- "$@"
	;;
chroot)
	root=$(cd "$1" && pwd)
	shift
	[ $# -ge 1 ] || usage
	# --pid/--fork: /proc of our own pid namespace; --kill-child: nothing
	# survives the command (daemons a maintainer script may have started)
	exec unshare --user --map-root-user --map-auto --mount --pid --fork --kill-child \
		--ipc --uts -- /bin/sh -e -c '
		root=$1
		shift
		mount --make-rprivate /
		mount -t proc proc "$root/proc"
		mount -t tmpfs -o mode=755,nosuid tmpfs "$root/dev"
		for n in null zero full random urandom tty; do
			: > "$root/dev/$n"
			mount --bind "/dev/$n" "$root/dev/$n"
		done
		mkdir -p "$root/dev/pts" "$root/dev/shm"
		mount -t devpts -o newinstance,ptmxmode=0666,mode=620,gid=5 devpts "$root/dev/pts"
		ln -s pts/ptmx "$root/dev/ptmx"
		ln -s /proc/self/fd "$root/dev/fd"
		ln -s /proc/self/fd/0 "$root/dev/stdin"
		ln -s /proc/self/fd/1 "$root/dev/stdout"
		ln -s /proc/self/fd/2 "$root/dev/stderr"
		mount -t tmpfs -o mode=1777 tmpfs "$root/dev/shm"
		mount -t tmpfs -o mode=755 tmpfs "$root/run"
		mount -t tmpfs -o mode=1777 tmpfs "$root/tmp"
		if [ -e "$root/etc/resolv.conf" ] && [ ! -L "$root/etc/resolv.conf" ]; then
			mount --bind /etc/resolv.conf "$root/etc/resolv.conf"
		fi
		hostname solis-build 2>/dev/null || true
		exec chroot "$root" /usr/bin/env -i \
			PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
			HOME=/root TERM=dumb LC_ALL=C.UTF-8 DEBIAN_FRONTEND=noninteractive \
			SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-}" "$@"
	' sh "$root" "$@"
	;;
*)
	usage
	;;
esac
