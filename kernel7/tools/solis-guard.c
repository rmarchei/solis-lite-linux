/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * solis-guard.c - zero-dependency static ARM32 EABI helper for stage 3.
 *
 *   solis-guard inspect-root <dir>
 *       Format and eligibility check of the root mounted at <dir>, without
 *       executing anything from it.  /sbin/init, its program interpreter and
 *       os-release are looked up by the kernel's own path walk confined to
 *       that root (openat2 RESOLVE_IN_ROOT: absolute symlinks and ".." stay
 *       inside it; no magic links, no crossing into another mount) as O_PATH
 *       descriptors, and only a regular file is then opened for reading,
 *       through that very descriptor (a FIFO or a device node never is):
 *       init a regular executable 32-bit little-endian ARM EABI5 ELF (ET_EXEC
 *       or ET_DYN), its interpreter, if it names one, a regular executable ARM
 *       EABI5 ELF shared object without an interpreter of its own; for both,
 *       every PT_LOAD inside the file and no larger on disk than in memory,
 *       and the entry point in executable, file-backed code; os-release
 *       (/etc/os-release, or /usr/lib/os-release only if the first is not
 *       there to be found: missing, a symlink loop, not a directory on the
 *       way; any other failure is final) a small regular file, read here.
 *       /run, /sys, /dev and /proc must be real directories (the handover
 *       moves there).  Prints init=, interp=, os= and id= lines: printable
 *       ASCII, anything else as '?'.
 *   solis-guard measure <dir>
 *       SHA-256 over the tree at <dir> (not crossing into another mount), in
 *       the canonical form mkbootimg_solis uses for an initramfs: per entry,
 *       in path order (components compared bytewise), the relative path, a
 *       NUL, the mode (a symlink's as 0120777), uid, gid, device major and
 *       minor (device nodes only), size, as 8 hex digits each, then a regular
 *       file's content or a symlink's target.
 *   solis-guard claim <blkdev>
 *       Take and release an exclusive claim (O_EXCL) on <blkdev>.  It fails
 *       while any filesystem still holds the device, including one that was
 *       lazily unmounted and has not written its last block yet.
 *   solis-guard relock <blkdev> <force_ro_attr>
 *       Hold that claim while writing "1\n" to <force_ro_attr> and reading
 *       exactly "1\n" back through the descriptor that was checked to be the
 *       force_ro attribute of the disk <blkdev> is (a whole disk: claimed only
 *       while none of its partitions is held) or belongs to.
 *   solis-guard umount-tree <dir> <major:minor>...
 *       Unmount <dir> and every mount below it, the most deeply stacked
 *       first, up to 5 rounds.  A busy mount of a listed device ("7:*": any
 *       loop device) stops the round (it is reported, nothing is detached
 *       lazily while one is left); a busy mount of anything else is detached
 *       lazily, unless a mount of a listed device is stacked on it.
 *   solis-guard umount-dev <major:minor>
 *       Unmount every mount of that device, retried for up to 5 seconds.
 *   solis-guard remount-ro-dev <major:minor>
 *       Remount every mount of that device read-only, then check that
 *       mountinfo shows each of them read-only.
 *   Mount points come from /proc/self/mountinfo, decoded exactly (the
 *   kernel's \040 \011 \012 \134; any other backslash is refused) and passed
 *   to the kernel as they are, but only while the mount a walk to that
 *   point ends in is the very one selected (statx STATX_MNT_ID and its
 *   device): one hidden below another mount at its mount point is left
 *   alone, as is the other.  The mount table is read again after each mount
 *   removed, and umount-tree and umount-dev first make every mount private
 *   (nothing they remove takes a peer's mount with it).  Mounts left over
 *   are printed, as mountinfo shows them, on standard output.
 *
 * Built with -ffreestanding -nostdlib -static -Wall -Wextra -Werror for the
 * board; -DSOLIS_HOSTED builds it against the C library of the host (for the
 * sanitizer tests).
 * Exit codes: 0 ok, 1 refused or failed, 2 usage, 3 <blkdev> busy, 4 the
 * mount table cannot be read.
 */

#ifdef SOLIS_HOSTED
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <time.h>
#include <unistd.h>
#else
typedef unsigned char      uint8_t;
typedef unsigned short     uint16_t;
typedef unsigned int       uint32_t;
typedef int                int32_t;
typedef unsigned long long uint64_t;
typedef long long          int64_t;
typedef unsigned int       size_t;

#define SYS_read            3
#define SYS_write           4
#define SYS_close           6
#define SYS_mount           21
#define SYS_umount2         52
#define SYS__llseek         140
#define SYS_nanosleep       162
#define SYS_getdents64      217
#define SYS_exit_group      248
#define SYS_openat          322
#define SYS_fstatat64       327
#define SYS_readlinkat      332
#define SYS_openat2         437
#define SYS_statx           397

#define AT_FDCWD            (-100)
#define AT_SYMLINK_NOFOLLOW 0x100
#define AT_EMPTY_PATH       0x1000
#define O_RDONLY            0
#define O_WRONLY            1
#define O_NOCTTY            00000400
#define O_EXCL              00000200
#define O_NONBLOCK          00004000
#define O_DIRECTORY         00040000
#define O_NOFOLLOW          00100000
#define O_LARGEFILE         00400000
#define O_CLOEXEC           02000000
#define O_PATH              010000000
#define MS_RDONLY           1
#define MS_REMOUNT          32
#define MS_REC              16384
#define MS_PRIVATE          262144
#define MNT_DETACH          2
#define UMOUNT_NOFOLLOW     8

#define ENOENT              2
#define EINTR               4
#define EAGAIN              11
#define EACCES              13
#define EBUSY               16
#define EXDEV               18
#define ENOTDIR             20
#define EINVAL              22
#define ENOSYS              38
#define ELOOP               40

#define S_IFMT              00170000U
#define S_IFSOCK            0140000U
#define S_IFLNK             0120000U
#define S_IFREG             0100000U
#define S_IFBLK             0060000U
#define S_IFDIR             0040000U
#define S_IFCHR             0020000U
#define S_IFIFO             0010000U
#endif

#ifndef STATX_MNT_ID
#define STATX_MNT_ID          0x1000
#endif
#ifndef AT_STATX_DONT_SYNC
#define AT_STATX_DONT_SYNC    0x4000
#endif

#ifndef RESOLVE_NO_XDEV
#define RESOLVE_NO_XDEV       0x01
#define RESOLVE_NO_MAGICLINKS 0x02
#define RESOLVE_IN_ROOT       0x10
#endif
#define NR_openat2            437
/* A RESOLVE_IN_ROOT walk through ".." fails with EAGAIN when any rename or
 * mount anywhere raced it (fs/namei.c); the kernel expects a retry. */
#define OPENAT2_AGAIN         1000

#define PATH_MAX_LEN        4096

/* what is used of a stat, the same on the board and the host */
struct gst {
	uint64_t dev, ino, size;
	uint32_t mode, uid, gid, rmaj, rmin;
};

struct how2 {
	uint64_t flags;
	uint64_t mode;
	uint64_t resolve;
};

#ifdef SOLIS_HOSTED
static long ret(long r)
{
	return r < 0 ? -errno : r;
}

static long x_openat(long dirfd, const char *p, long flags)
{
	long r;
	do
		r = ret(openat((int)dirfd, p, (int)flags, 0));
	while (r == -EINTR);
	return r;
}

static long x_openat2(long dirfd, const char *p, struct how2 *how)
{
	long r;
	uint32_t again = 0;
	do
		r = ret(syscall(NR_openat2, dirfd, p, how, sizeof(*how)));
	while (r == -EINTR || (r == -EAGAIN && ++again < OPENAT2_AGAIN));
	return r;
}

static void fill(struct gst *g, const struct stat *s)
{
	g->dev = (uint64_t)s->st_dev;
	g->ino = (uint64_t)s->st_ino;
	g->size = (uint64_t)s->st_size;
	g->mode = (uint32_t)s->st_mode;
	g->uid = (uint32_t)s->st_uid;
	g->gid = (uint32_t)s->st_gid;
	g->rmaj = (uint32_t)major(s->st_rdev);
	g->rmin = (uint32_t)minor(s->st_rdev);
}

static long x_fstatat(long dirfd, const char *p, struct gst *g, long flags)
{
	struct stat s;
	long r;
	do
		r = ret(fstatat((int)dirfd, p, &s, (int)flags));
	while (r == -EINTR);
	if (r == 0)
		fill(g, &s);
	return r;
}

static long x_readlinkat(long dirfd, const char *p, char *buf, size_t len)
{
	long r;
	do
		r = ret(readlinkat((int)dirfd, p, buf, len));
	while (r == -EINTR);
	return r;
}

static long x_read(long fd, void *b, size_t n)
{
	long r;
	do
		r = ret(read((int)fd, b, n));
	while (r == -EINTR);
	return r;
}

static long x_write(long fd, const void *b, size_t n)
{
	long r;
	do
		r = ret(write((int)fd, b, n));
	while (r == -EINTR);
	return r;
}

static long x_seek0(long fd, uint64_t off)
{
	long r;
	do
		r = ret((long)lseek((int)fd, (off_t)off, SEEK_SET));
	while (r == -EINTR);
	return r < 0 ? r : 0;
}

static long x_getdents(long fd, void *b, size_t n)
{
	long r;
	do
		r = ret((long)getdents64((int)fd, b, n));
	while (r == -EINTR);
	return r;
}

static long x_umount2(const char *p, long flags)
{
	return ret(umount2(p, (int)flags));
}

static long x_remount_ro(const char *p)
{
	return ret(mount(NULL, p, NULL, MS_REMOUNT | MS_RDONLY, NULL));
}

static long x_make_private(void)
{
	return ret(mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL));
}

static long x_statx(const char *p, void *buf)
{
	return ret(syscall(SYS_statx, AT_FDCWD, p, AT_SYMLINK_NOFOLLOW | AT_STATX_DONT_SYNC, STATX_MNT_ID, buf));
}

static long x_close(long fd)
{
	return ret(close((int)fd));
}

static void x_msleep(uint32_t ms)
{
	struct timespec ts = { (time_t)(ms / 1000), (long)(ms % 1000) * 1000000L };
	while (nanosleep(&ts, &ts) != 0 && errno == EINTR)
		;
}
#else
static inline long sc3(long nr, long a0, long a1, long a2)
{
	register long r7 __asm__("r7") = nr;
	register long r0 __asm__("r0") = a0;
	register long r1 __asm__("r1") = a1;
	register long r2 __asm__("r2") = a2;
	__asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
	return r0;
}

static inline long sc4(long nr, long a0, long a1, long a2, long a3)
{
	register long r7 __asm__("r7") = nr;
	register long r0 __asm__("r0") = a0;
	register long r1 __asm__("r1") = a1;
	register long r2 __asm__("r2") = a2;
	register long r3 __asm__("r3") = a3;
	__asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r7) : "memory");
	return r0;
}

static inline long sc5(long nr, long a0, long a1, long a2, long a3, long a4)
{
	register long r7 __asm__("r7") = nr;
	register long r0 __asm__("r0") = a0;
	register long r1 __asm__("r1") = a1;
	register long r2 __asm__("r2") = a2;
	register long r3 __asm__("r3") = a3;
	register long r4 __asm__("r4") = a4;
	__asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r7) : "memory");
	return r0;
}

/* gcc may emit calls to these even with -ffreestanding */
void *memcpy(void *d, const void *s, size_t n);
void *memset(void *d, int c, size_t n);

void *memcpy(void *d, const void *s, size_t n)
{
	uint8_t *dp = d;
	const uint8_t *sp = s;
	while (n--)
		*dp++ = *sp++;
	return d;
}

void *memset(void *d, int c, size_t n)
{
	uint8_t *dp = d;
	while (n--)
		*dp++ = (uint8_t)c;
	return d;
}

struct arm_stat64 {
	uint64_t st_dev;
	uint8_t  __pad0[4];
	uint32_t __st_ino;
	uint32_t st_mode;
	uint32_t st_nlink;
	uint32_t st_uid;
	uint32_t st_gid;
	uint64_t st_rdev;
	uint8_t  __pad3[4];
	int64_t  st_size;
	uint32_t st_blksize;
	uint64_t st_blocks;
	uint32_t st_atime;
	uint32_t st_atime_nsec;
	uint32_t st_mtime;
	uint32_t st_mtime_nsec;
	uint32_t st_ctime;
	uint32_t st_ctime_nsec;
	uint64_t st_ino;
};

_Static_assert(__builtin_offsetof(struct arm_stat64, st_mode) == 16, "stat64 st_mode offset");
_Static_assert(__builtin_offsetof(struct arm_stat64, st_rdev) == 32, "stat64 st_rdev offset");
_Static_assert(__builtin_offsetof(struct arm_stat64, st_size) == 48, "stat64 st_size offset");
_Static_assert(__builtin_offsetof(struct arm_stat64, st_ino) == 96, "stat64 st_ino offset");

/* every system call that can be interrupted is simply restarted */
static long x_openat(long dirfd, const char *p, long flags)
{
	long r;
	do
		r = sc4(SYS_openat, dirfd, (long)p, flags, 0);
	while (r == -EINTR);
	return r;
}

static long x_openat2(long dirfd, const char *p, struct how2 *how)
{
	long r;
	uint32_t again = 0;
	do
		r = sc4(SYS_openat2, dirfd, (long)p, (long)how, sizeof(*how));
	while (r == -EINTR || (r == -EAGAIN && ++again < OPENAT2_AGAIN));
	return r;
}

static long x_fstatat(long dirfd, const char *p, struct gst *g, long flags)
{
	struct arm_stat64 s;
	long r;
	do
		r = sc4(SYS_fstatat64, dirfd, (long)p, (long)&s, flags);
	while (r == -EINTR);
	if (r == 0) {
		g->dev = s.st_dev;
		g->ino = s.st_ino;
		g->size = (uint64_t)s.st_size;
		g->mode = s.st_mode;
		g->uid = s.st_uid;
		g->gid = s.st_gid;
		g->rmaj = (uint32_t)((s.st_rdev >> 8) & 0xfff) | (uint32_t)((s.st_rdev >> 32) & ~0xfffULL);
		g->rmin = (uint32_t)(s.st_rdev & 0xff) | (uint32_t)((s.st_rdev >> 12) & ~0xffULL);
	}
	return r;
}

static long x_readlinkat(long dirfd, const char *p, char *buf, size_t len)
{
	long r;
	do
		r = sc4(SYS_readlinkat, dirfd, (long)p, (long)buf, (long)len);
	while (r == -EINTR);
	return r;
}

static long x_read(long fd, void *b, size_t n)
{
	long r;
	do
		r = sc3(SYS_read, fd, (long)b, (long)n);
	while (r == -EINTR);
	return r;
}

static long x_write(long fd, const void *b, size_t n)
{
	long r;
	do
		r = sc3(SYS_write, fd, (long)b, (long)n);
	while (r == -EINTR);
	return r;
}

static long x_seek0(long fd, uint64_t off)
{
	uint64_t pos = 0;
	long r;
	do
		r = sc5(SYS__llseek, fd, (long)(off >> 32), (long)(off & 0xffffffffU), (long)&pos, 0);
	while (r == -EINTR);
	return r;
}

static long x_getdents(long fd, void *b, size_t n)
{
	long r;
	do
		r = sc3(SYS_getdents64, fd, (long)b, (long)n);
	while (r == -EINTR);
	return r;
}

static long x_umount2(const char *p, long flags)
{
	return sc3(SYS_umount2, (long)p, flags, 0);
}

static long x_remount_ro(const char *p)
{
	return sc5(SYS_mount, 0, (long)p, 0, MS_REMOUNT | MS_RDONLY, 0);
}

static long x_make_private(void)
{
	return sc5(SYS_mount, 0, (long)"/", 0, MS_REC | MS_PRIVATE, 0);
}

static long x_statx(const char *p, void *buf)
{
	return sc5(SYS_statx, AT_FDCWD, (long)p, AT_SYMLINK_NOFOLLOW | AT_STATX_DONT_SYNC, STATX_MNT_ID, (long)buf);
}

static long x_close(long fd)
{
	return sc3(SYS_close, fd, 0, 0);
}

static void x_msleep(uint32_t ms)
{
	struct { long s, ns; } ts = { (long)(ms / 1000), (long)(ms % 1000) * 1000000L };
	while (sc3(SYS_nanosleep, (long)&ts, (long)&ts, 0) == -EINTR)
		;
}
#endif

static long x_fstat(long fd, struct gst *g)
{
	return x_fstatat(fd, "", g, AT_EMPTY_PATH);
}

static size_t slen(const char *s)
{
	size_t n = 0;
	while (s[n])
		n++;
	return n;
}

static int str_eq(const char *a, const char *b)
{
	while (*a && *a == *b) {
		a++;
		b++;
	}
	return *a == *b;
}

static int mem_eq(const char *a, const char *b, size_t n)
{
	while (n--)
		if (*a++ != *b++)
			return 0;
	return 1;
}

static void put_mem(int fd, const char *s, size_t n)
{
	while (n > 0) {
		long r = x_write(fd, s, n);
		if (r <= 0)
			return;
		s += r;
		n -= (size_t)r;
	}
}

static void put_str(int fd, const char *s)
{
	put_mem(fd, s, slen(s));
}

static size_t utoa(char *b, uint32_t v)
{
	char t[12];
	size_t i = 0, n = 0;
	do {
		t[i++] = (char)('0' + v % 10);
		v /= 10;
	} while (v);
	while (i)
		b[n++] = t[--i];
	b[n] = '\0';
	return n;
}

static int fail(const char *what, const char *why)
{
	put_str(2, "solis-guard: ");
	put_str(2, what);
	put_str(2, ": ");
	put_str(2, why);
	put_str(2, "\n");
	return 1;
}

static int fail_err(const char *what, const char *why, long err)
{
	char num[12];
	utoa(num, (uint32_t)(-err));
	put_str(2, "solis-guard: ");
	put_str(2, what);
	put_str(2, ": ");
	put_str(2, why);
	put_str(2, " (errno ");
	put_str(2, num);
	put_str(2, ")\n");
	return 1;
}

static long read_at(long fd, uint64_t off, uint8_t *buf, uint32_t len)
{
	uint32_t got = 0;
	long r = x_seek0(fd, off);
	if (r < 0)
		return r;
	while (got < len) {
		r = x_read(fd, buf + got, len - got);
		if (r < 0)
			return r;
		if (r == 0)
			break;
		got += (uint32_t)r;
	}
	return (long)got;
}

/* "<n>" of a decimal major:minor argument */
static int parse_devno(const char *s, uint32_t *maj, uint32_t *min)
{
	uint32_t *cur = maj;
	int digits = 0, part = 0;
	*maj = *min = 0;
	for (; *s; s++) {
		if (*s == ':' && part == 0 && digits) {
			cur = min;
			part = 1;
			digits = 0;
			continue;
		}
		if (*s < '0' || *s > '9' || digits >= 9)
			return 0;
		*cur = *cur * 10 + (uint32_t)(*s - '0');
		digits++;
	}
	return part == 1 && digits > 0;
}

/* ------------------------------------------------------------- SHA-256 */
struct sha256 {
	uint32_t h[8];
	uint64_t len;
	uint8_t buf[64];
	uint32_t n;
};

static const uint32_t K256[64] = {
	0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
	0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
	0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
	0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
	0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
	0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
	0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
	0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

static uint32_t ror(uint32_t x, int n)
{
	return (x >> n) | (x << (32 - n));
}

static void sha_block(struct sha256 *s, const uint8_t *p)
{
	uint32_t w[64], a, b, c, d, e, f, g, h, t1, t2;
	int i;
	for (i = 0; i < 16; i++)
		w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
	for (i = 16; i < 64; i++)
		w[i] = (ror(w[i - 2], 17) ^ ror(w[i - 2], 19) ^ (w[i - 2] >> 10)) + w[i - 7] +
		       (ror(w[i - 15], 7) ^ ror(w[i - 15], 18) ^ (w[i - 15] >> 3)) + w[i - 16];
	a = s->h[0]; b = s->h[1]; c = s->h[2]; d = s->h[3];
	e = s->h[4]; f = s->h[5]; g = s->h[6]; h = s->h[7];
	for (i = 0; i < 64; i++) {
		t1 = h + (ror(e, 6) ^ ror(e, 11) ^ ror(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i];
		t2 = (ror(a, 2) ^ ror(a, 13) ^ ror(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
		h = g; g = f; f = e; e = d + t1;
		d = c; c = b; b = a; a = t1 + t2;
	}
	s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d;
	s->h[4] += e; s->h[5] += f; s->h[6] += g; s->h[7] += h;
}

static void sha_init(struct sha256 *s)
{
	static const uint32_t iv[8] = {
		0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
	};
	int i;
	for (i = 0; i < 8; i++)
		s->h[i] = iv[i];
	s->len = 0;
	s->n = 0;
}

static void sha_update(struct sha256 *s, const void *data, uint32_t len)
{
	const uint8_t *p = data;
	s->len += len;
	while (len) {
		uint32_t k = 64 - s->n;
		if (k > len)
			k = len;
		memcpy(s->buf + s->n, p, k);
		s->n += k;
		p += k;
		len -= k;
		if (s->n == 64) {
			sha_block(s, s->buf);
			s->n = 0;
		}
	}
}

static void sha_hex(struct sha256 *s, char out[65])
{
	static const char hx[] = "0123456789abcdef";
	uint64_t bits = s->len * 8;
	uint8_t pad = 0x80, z = 0, l[8];
	int i;
	sha_update(s, &pad, 1);
	while (s->n != 56)
		sha_update(s, &z, 1);
	for (i = 0; i < 8; i++)
		l[i] = (uint8_t)(bits >> (56 - 8 * i));
	sha_update(s, l, 8);
	for (i = 0; i < 32; i++) {
		uint8_t b = (uint8_t)(s->h[i / 4] >> (24 - 8 * (i % 4)));
		out[2 * i] = hx[b >> 4];
		out[2 * i + 1] = hx[b & 15];
	}
	out[64] = '\0';
}

/* ------------------------------------------------------------- inspect-root */
static const char *walk_err(long err)
{
	switch (-err) {
	case ENOENT:
		return "missing";
	case ELOOP:
		return "too many symlinks, or a symlink loop";
	case ENOTDIR:
		return "not a directory on the way";
	case EXDEV:
		return "crosses into another mount";
	case EACCES:
		return "not accessible";
	case ENOSYS:
		return "this kernel has no openat2";
	case EAGAIN:
		return "renames or mounts elsewhere kept racing the walk (retried)";
	default:
		return "cannot be looked up";
	}
}

static char fdlink[32];

/* "/proc/self/fd/<fd>" */
static const char *fd_path(long fd)
{
	size_t n;
	memcpy(fdlink, "/proc/self/fd/", 14);
	n = 14 + utoa(fdlink + 14, (uint32_t)fd);
	fdlink[n] = '\0';
	return fdlink;
}

/*
 * Look path up inside the root rootfd as the kernel would after switching to
 * it, as an O_PATH descriptor (nothing is opened for I/O), and fstat it.  On
 * failure *missing is 1 only if the lookup itself found nothing there
 * (ENOENT, ELOOP, ENOTDIR), never for an fstat error or anything else.
 */
static long find_in_root(long rootfd, const char *path, struct gst *st, const char **why, int *missing)
{
	struct how2 how;
	long fd;

	*missing = 0;
	how.flags = O_PATH | O_CLOEXEC;
	how.mode = 0;
	how.resolve = RESOLVE_IN_ROOT | RESOLVE_NO_MAGICLINKS | RESOLVE_NO_XDEV;
	fd = x_openat2(rootfd, path, &how);
	if (fd < 0) {
		*why = walk_err(fd);
		*missing = fd == -ENOENT || fd == -ELOOP || fd == -ENOTDIR;
		return -1;
	}
	if (x_fstat(fd, st) < 0) {
		x_close(fd);
		*why = "cannot stat what was found";
		return -1;
	}
	return fd;
}

/*
 * The regular file found as pfd (st: its fstat), opened for reading through
 * that descriptor: the same inode, whatever happened to its path since.
 */
static long open_found(long pfd, const struct gst *st, const char **why)
{
	struct gst st2;
	long fd;

	if ((st->mode & S_IFMT) != S_IFREG) {
		*why = "not a regular file";
		return -1;
	}
	fd = x_openat(AT_FDCWD, fd_path(pfd), O_RDONLY | O_NONBLOCK | O_NOCTTY | O_LARGEFILE | O_CLOEXEC);
	if (fd < 0) {
		*why = "cannot be opened";
		return -1;
	}
	if (x_fstat(fd, &st2) < 0 || st2.dev != st->dev || st2.ino != st->ino || (st2.mode & S_IFMT) != S_IFREG) {
		x_close(fd);
		*why = "changed while it was opened";
		return -1;
	}
	return fd;
}

/* rootname: where the root is, as /proc shows it; out: a found file's path
 * relative to it (from the leading '/'), printable ASCII ('?' otherwise) */
static char rootname[PATH_MAX_LEN];
static char fdname[PATH_MAX_LEN];

static long proc_fd_path(long fd, char *out)
{
	long r = x_readlinkat(AT_FDCWD, fd_path(fd), out, PATH_MAX_LEN);
	if (r <= 0 || r >= PATH_MAX_LEN)
		return -1;
	out[r] = '\0';
	return r;
}

static void rel_name(long rootfd, long fd, char *out, size_t outsz)
{
	long rl, fl, i, start = -1;
	size_t n = 0;

	rl = proc_fd_path(rootfd, rootname);
	fl = proc_fd_path(fd, fdname);
	if (rl > 0 && fl > 0) {
		if (rl == 1 && rootname[0] == '/')
			start = 0;
		else if (fl > rl && fdname[rl] == '/' && mem_eq(fdname, rootname, (size_t)rl))
			start = rl;
	}
	if (start < 0) {
		out[0] = '?';
		out[1] = '\0';
		return;
	}
	for (i = start; i < fl && n + 1 < outsz; i++) {
		char c = fdname[i];
		out[n++] = (c > ' ' && c < 0x7f) ? c : '?';
	}
	out[n] = '\0';
}

static uint16_t le16(const uint8_t *p)
{
	return (uint16_t)(p[0] | (p[1] << 8));
}

static uint32_t le32(const uint8_t *p)
{
	return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

#define ET_EXEC     2
#define ET_DYN      3
#define EM_ARM      40
#define PT_LOAD     1
#define PT_INTERP   3
#define PF_X        1
#define EABI_MASK   0xff000000U
#define EABI_VER5   0x05000000U

static uint8_t ehdr[52];
static uint8_t phdrs[64 * 32];
static char interp[512];

/*
 * The opened file fd (st: its fstat) is a regular executable 32-bit
 * little-endian ARM EABI5 ELF the kernel would load: init (ET_EXEC or ET_DYN,
 * may name an interpreter) or, with is_interp, an interpreter (ET_DYN, names
 * none).  The interpreter's path is left in interp ("" if there is none).
 */
static int check_elf(long fd, const struct gst *st, int is_interp, const char **why)
{
	uint32_t phoff, phnum, i, loads = 0, interps = 0, entry;
	uint64_t size;
	uint16_t type;
	int entry_ok = 0;

	interp[0] = '\0';
	if ((st->mode & S_IFMT) != S_IFREG) {
		*why = "not a regular file";
		return 1;
	}
	if ((st->mode & 0111) == 0) {
		*why = "not executable";
		return 1;
	}
	if (st->size < sizeof(ehdr)) {
		*why = "too short for an ELF header";
		return 1;
	}
	size = st->size;
	if (read_at(fd, 0, ehdr, sizeof(ehdr)) != (long)sizeof(ehdr)) {
		*why = "cannot read the ELF header";
		return 1;
	}
	if (ehdr[0] != 0x7f || ehdr[1] != 'E' || ehdr[2] != 'L' || ehdr[3] != 'F') {
		*why = "not an ELF file";
		return 1;
	}
	if (ehdr[4] != 1 || ehdr[5] != 1 || ehdr[6] != 1 || le32(ehdr + 20) != 1 ||
	    le16(ehdr + 18) != EM_ARM || (le32(ehdr + 36) & EABI_MASK) != EABI_VER5 ||
	    le16(ehdr + 40) != 52 || le16(ehdr + 42) != 32) {
		*why = "not a 32-bit little-endian ARM EABI5 ELF";
		return 1;
	}
	type = le16(ehdr + 16);
	if (is_interp ? type != ET_DYN : (type != ET_EXEC && type != ET_DYN)) {
		*why = is_interp ? "not an ELF shared object" : "not an executable ELF";
		return 1;
	}
	entry = le32(ehdr + 24);
	phoff = le32(ehdr + 28);
	phnum = le16(ehdr + 44);
	if (phnum == 0 || phnum > 64 || (uint64_t)phoff + (uint64_t)phnum * 32 > size) {
		*why = "bad program header table";
		return 1;
	}
	if (read_at(fd, phoff, phdrs, phnum * 32) != (long)(phnum * 32)) {
		*why = "cannot read the program headers";
		return 1;
	}
	for (i = 0; i < phnum; i++) {
		const uint8_t *ph = phdrs + i * 32;
		uint32_t pt = le32(ph), off = le32(ph + 4), va = le32(ph + 8);
		uint32_t fsz = le32(ph + 16), msz = le32(ph + 20), fl = le32(ph + 24), k;

		if (pt == PT_LOAD) {
			if (fsz > msz || (uint64_t)off + fsz > size) {
				*why = "a loadable segment lies outside the file or is larger on disk than in memory";
				return 1;
			}
			loads++;
			if ((fl & PF_X) && entry >= va && (uint64_t)entry < (uint64_t)va + fsz)
				entry_ok = 1;
			continue;
		}
		if (pt != PT_INTERP)
			continue;
		if (is_interp) {
			*why = "names an interpreter of its own";
			return 1;
		}
		if (++interps > 1 || fsz < 2 || fsz > sizeof(interp) || (uint64_t)off + fsz > size ||
		    read_at(fd, off, (uint8_t *)interp, fsz) != (long)fsz) {
			interp[0] = '\0';
			*why = "bad program interpreter entry";
			return 1;
		}
		for (k = 0; k + 1 < fsz; k++)
			if (interp[k] == '\0')
				break;
		if (k + 1 != fsz || interp[fsz - 1] != '\0' || interp[0] != '/') {
			interp[0] = '\0';
			*why = "bad program interpreter path";
			return 1;
		}
	}
	if (loads == 0) {
		interp[0] = '\0';
		*why = "no loadable segment";
		return 1;
	}
	if (!entry_ok) {
		interp[0] = '\0';
		*why = "entry point not in executable code of a loadable segment";
		return 1;
	}
	return 0;
}

#define OSR_MAX 8192
static uint8_t osr[OSR_MAX + 1];
static char os_pretty[81];
static char os_id[33];

/* the value of KEY= in the os-release text, unquoted, printable ASCII only */
static void osr_value(uint32_t len, const char *key, char *out, size_t outsz)
{
	size_t kl = slen(key), n = 0;
	uint32_t i = 0;

	out[0] = '\0';
	while (i < len) {
		uint32_t e = i;
		while (e < len && osr[e] != '\n')
			e++;
		if (e - i > kl && mem_eq((const char *)osr + i, key, kl) && osr[i + kl] == '=') {
			uint32_t v = i + kl + 1, w = e;
			if (w > v + 1 && (osr[v] == '"' || osr[v] == '\'') && osr[w - 1] == osr[v]) {
				v++;
				w--;
			}
			n = 0;
			for (; v < w && n + 1 < outsz; v++)
				out[n++] = (osr[v] >= ' ' && osr[v] < 0x7f && osr[v] != '\\') ? (char)osr[v] : '?';
			out[n] = '\0';
		}
		i = e + 1;
	}
}

static char init_rel[PATH_MAX_LEN];
static char interp_rel[PATH_MAX_LEN];
static char interp_req[sizeof(interp)];

/* an O_PATH lookup of a handover directory: it has to be a real directory */
static int handover_dir(long rootfd, const char *name)
{
	struct gst st;
	long fd = x_openat(rootfd, name, O_PATH | O_NOFOLLOW | O_CLOEXEC);
	int ok = fd >= 0 && x_fstat(fd, &st) == 0 && (st.mode & S_IFMT) == S_IFDIR;
	if (fd >= 0)
		x_close(fd);
	return ok;
}

/* inspect one ELF of the root: found, regular, opened through what was found */
static int inspect_elf(long rootfd, const char *path, int is_interp, const char *what, char *rel, size_t relsz)
{
	const char *why = "";
	struct gst st;
	long pfd, fd;
	int rc, missing;

	pfd = find_in_root(rootfd, path, &st, &why, &missing);
	if (pfd < 0)
		return fail(what, why);
	if ((st.mode & S_IFMT) == S_IFREG && (st.mode & 0111) == 0) {
		x_close(pfd);
		return fail(what, "not executable");
	}
	fd = open_found(pfd, &st, &why);
	if (fd < 0) {
		x_close(pfd);
		return fail(what, why);
	}
	rc = check_elf(fd, &st, is_interp, &why);
	if (rc == 0)
		rel_name(rootfd, fd, rel, relsz);
	x_close(fd);
	x_close(pfd);
	return rc ? fail(what, why) : 0;
}

static int cmd_inspect(const char *dir)
{
	static const char *const handover[] = { "run", "sys", "dev", "proc" };
	const char *why = "";
	struct gst st;
	long rootfd, pfd, fd, r;
	uint32_t i;
	int missing;

	rootfd = x_openat(AT_FDCWD, dir, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
	if (rootfd < 0)
		return fail_err(dir, "cannot open the root", rootfd);
	for (i = 0; i < sizeof(handover) / sizeof(handover[0]); i++)
		if (!handover_dir(rootfd, handover[i]))
			return fail(handover[i], "not a directory of the root (the handover moves it there)");

	if (inspect_elf(rootfd, "/sbin/init", 0, "/sbin/init", init_rel, sizeof(init_rel)))
		return 1;
	memcpy(interp_req, interp, sizeof(interp));
	interp_rel[0] = '\0';
	if (interp_req[0] &&
	    inspect_elf(rootfd, interp_req, 1, "program interpreter of /sbin/init", interp_rel, sizeof(interp_rel)))
		return 1;

	/* /usr/lib/os-release only where /etc/os-release is not there to be
	 * found (missing, a symlink loop, not a directory on the way), as
	 * rootcheck.py decides on the host; any other failure stops here */
	pfd = find_in_root(rootfd, "/etc/os-release", &st, &why, &missing);
	if (pfd < 0 && missing)
		pfd = find_in_root(rootfd, "/usr/lib/os-release", &st, &why, &missing);
	if (pfd < 0)
		return fail("/etc/os-release", why);
	if ((st.mode & S_IFMT) != S_IFREG || st.size > OSR_MAX)
		return fail("/etc/os-release", "not a small regular file");
	fd = open_found(pfd, &st, &why);
	if (fd < 0)
		return fail("/etc/os-release", why);
	r = read_at(fd, 0, osr, OSR_MAX + 1);
	x_close(fd);
	x_close(pfd);
	if (r < 0 || (uint64_t)r != st.size)
		return fail("/etc/os-release", "cannot read it");
	osr_value((uint32_t)r, "PRETTY_NAME", os_pretty, sizeof(os_pretty));
	osr_value((uint32_t)r, "ID", os_id, sizeof(os_id));

	put_str(1, "init=");
	put_str(1, init_rel);
	put_str(1, "\ninterp=");
	put_str(1, interp_rel[0] ? interp_rel : "none");
	put_str(1, "\nos=");
	put_str(1, os_pretty[0] ? os_pretty : "?");
	put_str(1, "\nid=");
	put_str(1, os_id[0] ? os_id : "?");
	put_str(1, "\n");
	x_close(rootfd);
	return 0;
}

/* ------------------------------------------------------------- measure */
#define ARENA_MAX  (512 * 1024)
#define NAMES_MAX  32768
#define DEPTH_MAX  48

static char arena[ARENA_MAX];
static uint32_t arena_used;
static uint32_t names[NAMES_MAX];
static uint32_t nnames;
static uint8_t dents[16384];
static uint8_t fbuf[65536];
static char mpath[PATH_MAX_LEN];
static uint64_t mroot_dev;
static struct sha256 msha;
static const char *merr;

static int name_lt(const char *a, const char *b)
{
	while (*a && *a == *b) {
		a++;
		b++;
	}
	return (uint8_t)*a < (uint8_t)*b;
}

static void hex8(char *o, uint32_t v)
{
	static const char hx[] = "0123456789abcdef";
	int i;
	for (i = 7; i >= 0; i--) {
		o[i] = hx[v & 15];
		v >>= 4;
	}
}

static void m_record(size_t plen, uint32_t mode, const struct gst *st, uint32_t size)
{
	char f[48];
	uint32_t dev = (st->mode & S_IFMT) == S_IFCHR || (st->mode & S_IFMT) == S_IFBLK;
	sha_update(&msha, mpath, (uint32_t)plen);
	sha_update(&msha, "", 1);
	hex8(f, mode);
	hex8(f + 8, st->uid);
	hex8(f + 16, st->gid);
	hex8(f + 24, dev ? st->rmaj : 0);
	hex8(f + 32, dev ? st->rmin : 0);
	hex8(f + 40, size);
	sha_update(&msha, f, 48);
}

static int m_walk(long dirfd, size_t plen, int depth)
{
	uint32_t first = nnames, last, i, j;
	uint32_t mark = arena_used;
	long r;

	if (depth > DEPTH_MAX) {
		merr = "nested too deeply";
		return 1;
	}
	for (;;) {
		long off = 0;
		r = x_getdents(dirfd, dents, sizeof(dents));
		if (r < 0) {
			merr = "cannot read a directory";
			return 1;
		}
		if (r == 0)
			break;
		while (off < r) {
			uint16_t reclen = (uint16_t)(dents[off + 16] | (dents[off + 17] << 8));
			const char *nm = (const char *)dents + off + 19;
			size_t nl = slen(nm);
			off += reclen;
			if (str_eq(nm, ".") || str_eq(nm, ".."))
				continue;
			if (nnames >= NAMES_MAX || arena_used + nl + 1 > ARENA_MAX) {
				merr = "too many entries";
				return 1;
			}
			names[nnames++] = arena_used;
			memcpy(arena + arena_used, nm, nl + 1);
			arena_used += (uint32_t)nl + 1;
		}
	}
	last = nnames;
	for (i = first + 1; i < last; i++) {
		uint32_t v = names[i];
		for (j = i; j > first && name_lt(arena + v, arena + names[j - 1]); j--)
			names[j] = names[j - 1];
		names[j] = v;
	}
	for (i = first; i < last; i++) {
		const char *nm = arena + names[i];
		size_t nl = slen(nm), p2 = plen ? plen + 1 + nl : nl;
		struct gst st, st2;
		uint32_t t;

		if (p2 >= PATH_MAX_LEN) {
			merr = "path too long";
			return 1;
		}
		if (plen)
			mpath[plen] = '/';
		memcpy(mpath + (plen ? plen + 1 : 0), nm, nl);
		mpath[p2] = '\0';
		if (x_fstatat(dirfd, nm, &st, AT_SYMLINK_NOFOLLOW) < 0) {
			merr = "cannot stat an entry";
			return 1;
		}
		if (st.dev != mroot_dev) {
			merr = "crosses into another mount";
			return 1;
		}
		t = st.mode & S_IFMT;
		if (t == S_IFREG) {
			uint64_t left = st.size;
			long fd;
			if (st.size > 0xffffffffULL) {
				merr = "a file of 4 GiB or more";
				return 1;
			}
			fd = x_openat(dirfd, nm, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY | O_LARGEFILE | O_CLOEXEC);
			if (fd < 0 || x_fstat(fd, &st2) < 0 || st2.ino != st.ino || st2.dev != st.dev ||
			    st2.size != st.size || (st2.mode & S_IFMT) != S_IFREG) {
				if (fd >= 0)
					x_close(fd);
				merr = "a file changed or cannot be read";
				return 1;
			}
			m_record(p2, st.mode, &st, (uint32_t)st.size);
			while (left) {
				uint32_t want = left > sizeof(fbuf) ? sizeof(fbuf) : (uint32_t)left;
				r = x_read(fd, fbuf, want);
				if (r <= 0) {
					x_close(fd);
					merr = "a file changed or cannot be read";
					return 1;
				}
				sha_update(&msha, fbuf, (uint32_t)r);
				left -= (uint64_t)r;
			}
			r = x_read(fd, fbuf, 1);
			x_close(fd);
			if (r != 0) {
				merr = "a file grew while it was read";
				return 1;
			}
		} else if (t == S_IFLNK) {
			r = x_readlinkat(dirfd, nm, (char *)fbuf, PATH_MAX_LEN);
			if (r < 0 || r >= PATH_MAX_LEN || (uint64_t)r != st.size) {
				merr = "cannot read a symlink";
				return 1;
			}
			m_record(p2, S_IFLNK | 0777, &st, (uint32_t)r);
			sha_update(&msha, fbuf, (uint32_t)r);
		} else {
			m_record(p2, st.mode, &st, 0);
		}
		if (t == S_IFDIR) {
			long fd = x_openat(dirfd, nm, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
			int rc;
			if (fd < 0 || x_fstat(fd, &st2) < 0 || st2.ino != st.ino || st2.dev != st.dev) {
				if (fd >= 0)
					x_close(fd);
				merr = "a directory changed or cannot be opened";
				return 1;
			}
			rc = m_walk(fd, p2, depth + 1);
			x_close(fd);
			if (rc)
				return rc;
			mpath[p2] = '\0';
		}
	}
	nnames = first;
	arena_used = mark;
	return 0;
}

static int cmd_measure(const char *dir)
{
	struct gst st;
	char hex[65];
	long fd = x_openat(AT_FDCWD, dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);

	if (fd < 0)
		return fail_err(dir, "cannot open", fd);
	if (x_fstat(fd, &st) < 0)
		return fail(dir, "cannot stat");
	mroot_dev = st.dev;
	nnames = 0;
	arena_used = 0;
	merr = "";
	sha_init(&msha);
	if (m_walk(fd, 0, 0) != 0) {
		x_close(fd);
		return fail(mpath[0] ? mpath : dir, merr);
	}
	x_close(fd);
	sha_hex(&msha, hex);
	put_str(1, hex);
	put_str(1, "\n");
	return 0;
}

/* ------------------------------------------------------------- claim, relock */
static int claim_open(const char *dev, long *fd_out, struct gst *st)
{
	long fd = x_openat(AT_FDCWD, dev, O_RDONLY | O_EXCL | O_NOFOLLOW | O_LARGEFILE | O_CLOEXEC);
	if (fd == -EBUSY) {
		fail(dev, "busy: something still holds it (exclusive claim refused)");
		return 3;
	}
	if (fd < 0)
		return fail_err(dev, "cannot open", fd);
	if (x_fstat(fd, st) < 0 || (st->mode & S_IFMT) != S_IFBLK) {
		x_close(fd);
		return fail(dev, "not a block device");
	}
	*fd_out = fd;
	return 0;
}

/* /sys/dev/block/<major>:<minor>[/..]/<leaf> */
static char sysattr[80];

static void sys_dev_attr(const struct gst *st, int up, const char *leaf)
{
	size_t n;
	memcpy(sysattr, "/sys/dev/block/", 15);
	n = 15 + utoa(sysattr + 15, st->rmaj);
	sysattr[n++] = ':';
	n += utoa(sysattr + n, st->rmin);
	if (up) {
		memcpy(sysattr + n, "/..", 3);
		n += 3;
	}
	sysattr[n++] = '/';
	memcpy(sysattr + n, leaf, slen(leaf) + 1);
}

static int cmd_relock(const char *dev, const char *attr)
{
	struct gst st, a1, a2;
	char rb[16];
	long cfd, afd, dfd, pfd, r;
	int rc = claim_open(dev, &cfd, &st);

	if (rc)
		return rc;
	/* a partition's attribute is its disk's; a disk's is its own */
	sys_dev_attr(&st, 0, "partition");
	pfd = x_openat(AT_FDCWD, sysattr, O_PATH | O_CLOEXEC);
	if (pfd >= 0)
		x_close(pfd);
	sys_dev_attr(&st, pfd >= 0, "force_ro");

	afd = x_openat(AT_FDCWD, attr, O_WRONLY | O_CLOEXEC);
	if (afd < 0) {
		x_close(cfd);
		return fail_err(attr, "cannot open", afd);
	}
	dfd = x_openat(AT_FDCWD, sysattr, O_RDONLY | O_CLOEXEC);
	if (dfd < 0 || x_fstat(afd, &a1) < 0 || x_fstat(dfd, &a2) < 0 ||
	    a1.dev != a2.dev || a1.ino != a2.ino) {
		if (dfd >= 0)
			x_close(dfd);
		x_close(afd);
		x_close(cfd);
		return fail(attr, "is not the force_ro attribute of the disk that holds the claimed device");
	}
	r = x_write(afd, "1\n", 2);
	x_close(afd);
	if (r != 2) {
		x_close(dfd);
		x_close(cfd);
		return fail_err(attr, "cannot write 1", r < 0 ? r : -5);
	}
	r = read_at(dfd, 0, (uint8_t *)rb, sizeof(rb));
	x_close(dfd);
	x_close(cfd);
	if (r != 2 || rb[0] != '1' || rb[1] != '\n')
		return fail(attr, "does not read back exactly \"1\\n\"");
	return 0;
}

/* ------------------------------------------------------------- mounts */
#define MI_MAX     (256 * 1024)
#define MOUNTS_MAX 1024

struct mnt {
	uint32_t id, parent, maj, min;
	uint32_t raw;      /* offset of the escaped mount point in mi */
	uint32_t rawlen;
	uint32_t path;     /* offset of the decoded mount point in mpaths */
	uint32_t depth;
	int sel, ro;
};

static char mi[MI_MAX + 1];
static char mpaths[MI_MAX + 1];
static struct mnt mt[MOUNTS_MAX];
static uint32_t nmt;

static int dec_field(const char *s, uint32_t len, char *out, uint32_t *outlen)
{
	uint32_t i = 0, n = 0;
	while (i < len) {
		char c = s[i];
		if (c == '\\') {
			uint32_t v;
			if (len - i < 4 || s[i + 1] < '0' || s[i + 1] > '3' || s[i + 2] < '0' || s[i + 2] > '7' ||
			    s[i + 3] < '0' || s[i + 3] > '7')
				return 0;
			v = (uint32_t)(s[i + 1] - '0') * 64 + (uint32_t)(s[i + 2] - '0') * 8 + (uint32_t)(s[i + 3] - '0');
			if (v != ' ' && v != '\t' && v != '\n' && v != '\\')
				return 0;
			out[n++] = (char)v;
			i += 4;
			continue;
		}
		out[n++] = c;
		i++;
	}
	out[n] = '\0';
	*outlen = n;
	return n > 0 && out[0] == '/';
}

static int num_field(const char *s, uint32_t len, uint32_t *v)
{
	uint32_t i;
	*v = 0;
	if (len == 0 || len > 9)
		return 0;
	for (i = 0; i < len; i++) {
		if (s[i] < '0' || s[i] > '9')
			return 0;
		*v = *v * 10 + (uint32_t)(s[i] - '0');
	}
	return 1;
}

/* read and parse /proc/self/mountinfo; 0 ok */
static int load_mounts(void)
{
	long fd = x_openat(AT_FDCWD, "/proc/self/mountinfo", O_RDONLY | O_CLOEXEC);
	uint32_t len = 0, pos = 0, pused = 0;
	long r;

	nmt = 0;
	if (fd < 0)
		return fail("/proc/self/mountinfo", "cannot open");
	for (;;) {
		if (len >= MI_MAX) {
			x_close(fd);
			return fail("/proc/self/mountinfo", "too large");
		}
		r = x_read(fd, mi + len, MI_MAX - len);
		if (r < 0) {
			x_close(fd);
			return fail("/proc/self/mountinfo", "cannot read");
		}
		if (r == 0)
			break;
		len += (uint32_t)r;
	}
	x_close(fd);
	mi[len] = '\0';
	if (len == 0 || mi[len - 1] != '\n')
		return fail("/proc/self/mountinfo", "empty or cut short");
	while (pos < len) {
		uint32_t e = pos, f[6], fl[6], k = 0, i, colon = 0, plen;
		struct mnt *m;
		while (mi[e] != '\n')
			e++;
		i = pos;
		while (k < 6 && i < e) {
			f[k] = i;
			while (i < e && mi[i] != ' ')
				i++;
			fl[k] = i - f[k];
			k++;
			i++;
		}
		if (k < 6 || nmt >= MOUNTS_MAX)
			return fail("/proc/self/mountinfo", "a line that cannot be parsed, or too many mounts");
		m = &mt[nmt];
		while (colon < fl[2] && mi[f[2] + colon] != ':')
			colon++;
		if (!num_field(mi + f[0], fl[0], &m->id) || !num_field(mi + f[1], fl[1], &m->parent) ||
		    colon == fl[2] || !num_field(mi + f[2], colon, &m->maj) ||
		    !num_field(mi + f[2] + colon + 1, fl[2] - colon - 1, &m->min) ||
		    !dec_field(mi + f[4], fl[4], mpaths + pused, &plen))
			return fail("/proc/self/mountinfo", "a mount point that cannot be decoded exactly");
		m->raw = f[4];
		m->rawlen = fl[4];
		m->path = pused;
		pused += plen + 1;
		m->depth = 0;
		m->sel = 0;
		m->ro = fl[5] >= 2 && mi[f[5]] == 'r' && mi[f[5] + 1] == 'o' && (fl[5] == 2 || mi[f[5] + 2] == ',');
		nmt++;
		pos = e + 1;
	}
	return 0;
}

/* a path equal to prefix, or below it */
static int below(const char *path, const char *prefix)
{
	size_t n = slen(prefix);
	if (n == 1 && prefix[0] == '/')
		return 1;
	return mem_eq(path, prefix, n) && (path[n] == '\0' || path[n] == '/');
}

/* depth of each selected mount: how many selected mounts it is stacked on */
static void sel_depths(void)
{
	uint32_t i, j, hops;
	for (i = 0; i < nmt; i++) {
		uint32_t p = mt[i].parent;
		mt[i].depth = 0;
		if (!mt[i].sel)
			continue;
		for (hops = 0; hops < nmt; hops++) {
			for (j = 0; j < nmt; j++)
				if (mt[j].id == p && mt[j].sel)
					break;
			if (j == nmt || mt[j].id == mt[i].id)
				break;
			mt[i].depth++;
			p = mt[j].parent;
		}
	}
}

/* mount IDs: those tried in this round, and those that stayed */
static uint32_t tried_id[MOUNTS_MAX], ntried, busy_id[MOUNTS_MAX], nbusy;

static int in_ids(const uint32_t *ids, uint32_t n, uint32_t id)
{
	uint32_t i;
	for (i = 0; i < n; i++)
		if (ids[i] == id)
			return 1;
	return 0;
}

static void add_id(uint32_t *ids, uint32_t *n, uint32_t id)
{
	if (*n < MOUNTS_MAX && !in_ids(ids, *n, id))
		ids[(*n)++] = id;
}

/* index of the selected mount with the highest depth not yet tried (and,
 * with only_busy, one that stayed), or -1 */
static long next_deepest(int only_busy)
{
	uint32_t i;
	long best = -1;
	if (ntried >= MOUNTS_MAX)
		return -1;
	for (i = 0; i < nmt; i++)
		if (mt[i].sel && !in_ids(tried_id, ntried, mt[i].id) && (!only_busy || in_ids(busy_id, nbusy, mt[i].id)) &&
		    (best < 0 || mt[i].depth > mt[best].depth))
			best = (long)i;
	return best;
}

static uint64_t sx[32];

/* a walk to m's mount point ends in m itself, as mountinfo shows it: not in
 * another mount stacked on it there, nor in one that replaced it */
static int visible(const struct mnt *m)
{
	uint32_t mask, dmaj, dmin;
	uint64_t id;
	memset(sx, 0, sizeof(sx));
	if (x_statx(mpaths + m->path, sx) < 0)
		return 0;
	memcpy(&mask, (uint8_t *)sx, 4);
	memcpy(&dmaj, (uint8_t *)sx + 136, 4);
	memcpy(&dmin, (uint8_t *)sx + 140, 4);
	memcpy(&id, (uint8_t *)sx + 144, 8);
	return (mask & STATX_MNT_ID) && id == m->id && dmaj == m->maj && dmin == m->min;
}

static void print_left(void)
{
	uint32_t i;
	int any = 0;
	for (i = 0; i < nmt; i++) {
		if (!mt[i].sel)
			continue;
		if (any)
			put_str(1, " ");
		put_mem(1, mi + mt[i].raw, mt[i].rawlen);
		any = 1;
	}
	if (any)
		put_str(1, "\n");
}

static int select_dev(uint32_t maj, uint32_t min)
{
	uint32_t i;
	int n = 0;
	for (i = 0; i < nmt; i++) {
		mt[i].sel = mt[i].maj == maj && mt[i].min == min;
		n += mt[i].sel;
	}
	sel_depths();
	return n;
}

static int select_tree(const char *prefix)
{
	uint32_t i;
	int n = 0;
	for (i = 0; i < nmt; i++) {
		mt[i].sel = below(mpaths + mt[i].path, prefix);
		n += mt[i].sel;
	}
	sel_depths();
	return n;
}

#define ANY_MINOR 0xffffffffU
static uint32_t bmaj[16], bmin[16], nbacked;

static int backed(const struct mnt *m)
{
	uint32_t i;
	for (i = 0; i < nbacked; i++)
		if (m->maj == bmaj[i] && (bmin[i] == ANY_MINOR || m->min == bmin[i]))
			return 1;
	return 0;
}

/* a mount of a listed device is stacked on mt[k], however deep (a lazy
 * detach of mt[k] would take it along) */
static int backed_above(uint32_t k)
{
	uint32_t i, j, hops, p;
	for (i = 0; i < nmt; i++) {
		if (i == k || !backed(&mt[i]))
			continue;
		p = mt[i].parent;
		for (hops = 0; hops < nmt; hops++) {
			if (p == mt[k].id)
				return 1;
			for (j = 0; j < nmt && mt[j].id != p; j++)
				;
			if (j == nmt || mt[j].parent == mt[j].id)
				break;
			p = mt[j].parent;
		}
	}
	return 0;
}

static int cmd_umount_tree(const char *prefix)
{
	uint32_t round;
	int stuck;
	long k;

	if (prefix[0] != '/')
		return 2;
	if (x_make_private() < 0)
		return fail("/", "cannot make the mounts private");
	for (round = 0; round < 5; round++) {
		if (load_mounts())
			return 4;
		if (!select_tree(prefix))
			return 0;
		stuck = 0;
		ntried = 0;
		nbusy = 0;
		while ((k = next_deepest(0)) >= 0) {
			struct mnt *m = &mt[k];
			add_id(tried_id, &ntried, m->id);
			if (visible(m) && x_umount2(mpaths + m->path, UMOUNT_NOFOLLOW) == 0) {
				if (load_mounts())
					return 4;
				if (!select_tree(prefix))
					return 0;
				continue;
			}
			add_id(busy_id, &nbusy, m->id);
			if (backed(m) && !str_eq(mpaths + m->path, prefix))
				stuck = 1;
		}
		ntried = 0;
		while (!stuck && (k = next_deepest(1)) >= 0) {
			struct mnt *m = &mt[k];
			add_id(tried_id, &ntried, m->id);
			if (backed(m) || backed_above((uint32_t)k) || !visible(m))
				continue;
			if (x_umount2(mpaths + m->path, MNT_DETACH | UMOUNT_NOFOLLOW) == 0) {
				if (load_mounts())
					return 4;
				if (!select_tree(prefix))
					return 0;
			}
		}
		if (load_mounts())
			return 4;
		if (!select_tree(prefix))
			return 0;
		x_msleep(1000);
	}
	if (load_mounts())
		return 4;
	if (!select_tree(prefix))
		return 0;
	print_left();
	return 1;
}

static int cmd_umount_dev(uint32_t maj, uint32_t min)
{
	uint32_t round;
	long k;

	if (x_make_private() < 0)
		return fail("/", "cannot make the mounts private");
	for (round = 0; round < 25; round++) {
		if (load_mounts())
			return 4;
		if (!select_dev(maj, min))
			return 0;
		ntried = 0;
		while ((k = next_deepest(0)) >= 0) {
			add_id(tried_id, &ntried, mt[k].id);
			if (visible(&mt[k]) && x_umount2(mpaths + mt[k].path, UMOUNT_NOFOLLOW) == 0) {
				if (load_mounts())
					return 4;
				if (!select_dev(maj, min))
					return 0;
			}
		}
		x_msleep(200);
	}
	if (load_mounts())
		return 4;
	if (!select_dev(maj, min))
		return 0;
	print_left();
	return 1;
}

static int cmd_remount_ro_dev(uint32_t maj, uint32_t min)
{
	uint32_t i;
	int bad = 0;

	if (load_mounts())
		return 4;
	select_dev(maj, min);
	for (i = 0; i < nmt; i++)
		if (mt[i].sel && (!visible(&mt[i]) || x_remount_ro(mpaths + mt[i].path) < 0))
			bad = 1;
	if (load_mounts())
		return 4;
	select_dev(maj, min);
	for (i = 0; i < nmt; i++)
		if (mt[i].sel && !mt[i].ro)
			bad = 1;
	return bad;
}

static void usage(void)
{
	put_str(2, "usage: solis-guard inspect-root <dir> | measure <dir> | claim <blkdev> |"
		   " relock <blkdev> <force_ro_attr> | umount-tree <dir> <major:minor>... |"
		   " umount-dev <major:minor> | remount-ro-dev <major:minor>\n");
}

int solis_main(int argc, char **argv);
int solis_main(int argc, char **argv)
{
	struct gst st;
	uint32_t maj, min;
	long fd;
	int rc, i;

	if (argc == 3 && str_eq(argv[1], "inspect-root"))
		return cmd_inspect(argv[2]);
	if (argc == 3 && str_eq(argv[1], "measure"))
		return cmd_measure(argv[2]);
	if (argc == 3 && str_eq(argv[1], "claim")) {
		rc = claim_open(argv[2], &fd, &st);
		if (rc == 0)
			x_close(fd);
		return rc;
	}
	if (argc == 4 && str_eq(argv[1], "relock"))
		return cmd_relock(argv[2], argv[3]);
	if (argc >= 3 && argc <= 3 + 16 && str_eq(argv[1], "umount-tree") && argv[2][0] == '/') {
		nbacked = 0;
		for (i = 3; i < argc; i++) {
			size_t l = slen(argv[i]);
			if (l > 2 && argv[i][l - 1] == '*' && argv[i][l - 2] == ':') {
				argv[i][l - 1] = '0';
				if (!parse_devno(argv[i], &bmaj[nbacked], &bmin[nbacked]))
					goto bad;
				bmin[nbacked] = ANY_MINOR;
			} else if (!parse_devno(argv[i], &bmaj[nbacked], &bmin[nbacked])) {
				goto bad;
			}
			nbacked++;
		}
		return cmd_umount_tree(argv[2]);
	}
	if (argc == 3 && str_eq(argv[1], "umount-dev") && parse_devno(argv[2], &maj, &min))
		return cmd_umount_dev(maj, min);
	if (argc == 3 && str_eq(argv[1], "remount-ro-dev") && parse_devno(argv[2], &maj, &min))
		return cmd_remount_ro_dev(maj, min);
bad:
	usage();
	return 2;
}

#ifdef SOLIS_HOSTED
int main(int argc, char **argv)
{
	return solis_main(argc, argv);
}
#else
__attribute__((naked, used)) void _start(void)
{
	__asm__ volatile(
		"ldr r0, [sp]\n"
		"add r1, sp, #4\n"
		"bic sp, sp, #7\n"
		"bl solis_main\n"
		"mov r7, #248\n"
		"svc #0\n"
	);
}
#endif
