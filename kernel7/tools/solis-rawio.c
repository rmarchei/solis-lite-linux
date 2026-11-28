/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * solis-rawio.c - zero-dependency static ARM32 EABI helper for Rev 21 (G8/G9).
 *
 * Provides strict O_DIRECT|O_SYNC|O_EXCL block I/O (never silently falling back
 * to the page cache like BusyBox dd does on EINVAL), checked fsync + BLKFLSBUF
 * flushing, pre-unlock error settling across partition + parent disk, newc cpio
 * member extraction across concatenated initramfs archives, and evdev EVIOCGKEY
 * / single-event poll()+SYN_DROPPED key monitoring with persisted state.
 *
 * Built with -ffreestanding -nostdlib -static -Wall -Wextra -Werror.
 *
 * Subcommands:
 *   solis-rawio read <blkdev> <off_bytes> <len_bytes> <out_file>
 *   solis-rawio write <in_file> <blkdev> <off_bytes> <len_bytes>
 *   solis-rawio settle <blkdev> [<parent_blkdev>]
 *   solis-rawio keyheld-fd                    (EVIOCGKEY on fd 0; prints 0|1)
 *   solis-rawio keywait-fd <ms> [drop held]   (1-event poll on fd 0; prints
 *                                              "PRESS|TIMEOUT|EOF <drop> <held>")
 *   solis-rawio cpio-last <member>            (reads newc cpio on fd 0 across
 *                                              concatenated archives; writes
 *                                              last matching <=256B file to fd 1)
 *
 * Exit codes:
 *   0  success (or PRESS for keywait-fd)
 *   1  I/O, validation, or alignment error
 *   2  usage error (or FIFO/no-EVIOCGKEY for keyheld-fd)
 *   10 TIMEOUT (keywait-fd)
 *   11 EOF / HUP / ERR on input fd (keywait-fd)
 */

typedef unsigned char      uint8_t;
typedef unsigned short     uint16_t;
typedef short              int16_t;
typedef unsigned int       uint32_t;
typedef int                int32_t;
typedef unsigned long long uint64_t;
typedef long long          int64_t;

#define UINT64_MAX (~0ULL)

/* Linux ARM32 EABI syscall numbers (arch/arm/tools/syscall.tbl) */
#define SYS_read            3
#define SYS_write           4
#define SYS_close           6
#define SYS_ioctl           54
#define SYS_fsync           118
#define SYS__llseek         140
#define SYS_poll            168
#define SYS_fstat64         197
#define SYS_exit_group      248
#define SYS_openat          322
#define SYS_clock_gettime64 403

/* ARM32 UAPI fcntl flags (arch/arm/include/uapi/asm/fcntl.h + asm-generic) */
#define AT_FDCWD            (-100)
#define O_RDONLY            0
#define O_WRONLY            1
#define O_RDWR              2
#define O_CREAT             00000100
#define O_EXCL              00000200
#define O_TRUNC             00001000
#define O_NONBLOCK          00004000
#define O_DSYNC             00010000
#define O_NOFOLLOW          00100000
#define O_DIRECT            00200000
#define O_LARGEFILE         00400000
#define __O_SYNC            04000000
#define O_SYNC              (__O_SYNC | O_DSYNC)

#define SEEK_SET            0
#define EINTR               4
#define EIO                 5
#define EAGAIN              11

#define S_IFMT              00170000U
#define S_IFIFO             0010000U
#define S_IFCHR             0020000U
#define S_IFBLK             0060000U
#define S_IFREG             0100000U

#define BLKFLSBUF           0x00001261UL
#define EVIOCGKEY_96        0x80604518UL

#define EV_SYN              0x00
#define EV_KEY              0x01
#define SYN_REPORT          0
#define SYN_DROPPED         3
#define KEY_POWER           116

#define POLLIN              0x0001
#define POLLERR             0x0008
#define POLLHUP             0x0010
#define POLLNVAL            0x0020

#define CLOCK_MONOTONIC     1

/* ARM32 EABI struct stat64 (arch/arm/include/uapi/asm/stat.h) */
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

struct pollfd {
	int32_t fd;
	int16_t events;
	int16_t revents;
};

struct timespec64 {
	int64_t tv_sec;
	int64_t tv_nsec;
};

/* 32-bit ARM UAPI struct input_event (16 bytes) */
struct arm_input_event {
	uint32_t tv_sec;
	uint32_t tv_usec;
	uint16_t type;
	uint16_t code;
	int32_t  value;
};

_Static_assert(sizeof(struct arm_input_event) == 16, "input_event must be 16 bytes");
_Static_assert(__builtin_offsetof(struct arm_stat64, st_mode) == 16, "stat64 st_mode offset");
_Static_assert(__builtin_offsetof(struct arm_stat64, st_size) == 48, "stat64 st_size offset");

/* 256 KiB page-aligned static transfer buffer in .bss (strict O_DIRECT) */
#define IO_CHUNK (256U * 1024U)
static uint8_t io_buf[IO_CHUNK] __attribute__((aligned(4096)));

static inline long sc1(long nr, long a0)
{
	register long r7 __asm__("r7") = nr;
	register long r0 __asm__("r0") = a0;
	__asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory");
	return r0;
}

static inline long sc2(long nr, long a0, long a1)
{
	register long r7 __asm__("r7") = nr;
	register long r0 __asm__("r0") = a0;
	register long r1 __asm__("r1") = a1;
	__asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r7) : "memory");
	return r0;
}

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

static void put_str(int fd, const char *s)
{
	long n = 0;
	while (s[n])
		n++;
	while (n > 0) {
		long r = sc3(SYS_write, fd, (long)s, n);
		if (r <= 0) {
			if (r == -EINTR)
				continue;
			break;
		}
		s += r;
		n -= r;
	}
}

static void put_u64(int fd, uint64_t v)
{
	char buf[24];
	int i = sizeof(buf) - 1;
	buf[i] = '\0';
	if (v == 0) {
		buf[--i] = '0';
	} else {
		while (v > 0) {
			uint64_t q = 0;
			uint64_t rem = v;
			uint64_t d = 10;
			int shift = 0;
			while ((d << 1) > d && (d << 1) <= rem) {
				d <<= 1;
				shift++;
			}
			while (shift >= 0) {
				if (rem >= d) {
					rem -= d;
					q |= (1ULL << shift);
				}
				d >>= 1;
				shift--;
			}
			buf[--i] = (char)('0' + rem);
			v = q;
		}
	}
	put_str(fd, &buf[i]);
}

static void err_msg(const char *msg, long err)
{
	put_str(2, "solis-rawio: ");
	put_str(2, msg);
	if (err < 0) {
		put_str(2, " (errno=");
		put_u64(2, (uint64_t)(-err));
		put_str(2, ")");
	}
	put_str(2, "\n");
}

static int str_eq(const char *a, const char *b)
{
	while (*a && *b && *a == *b) {
		a++;
		b++;
	}
	return *a == '\0' && *b == '\0';
}

static int parse_u64(const char *s, uint64_t *out)
{
	uint64_t v = 0;
	if (!s || !*s)
		return -1;
	if (s[0] == '0' && s[1] != '\0')
		return -1;
	while (*s) {
		if (*s < '0' || *s > '9')
			return -1;
		uint64_t d = (uint64_t)(*s - '0');
		if (v > (UINT64_MAX - d) / 10)
			return -1;
		v = v * 10 + d;
		s++;
	}
	*out = v;
	return 0;
}

static int parse_bit(const char *s, int *out)
{
	if (str_eq(s, "0")) {
		*out = 0;
		return 0;
	}
	if (str_eq(s, "1")) {
		*out = 1;
		return 0;
	}
	return -1;
}

static long seek64(long fd, uint64_t off)
{
	uint64_t res = 0;
	long r = sc5(SYS__llseek, fd, (long)(off >> 32), (long)(off & 0xffffffffULL),
		     (long)&res, SEEK_SET);
	if (r < 0)
		return r;
	if (res != off)
		return -1;
	return 0;
}

static long read_exact(long fd, uint8_t *buf, uint32_t len)
{
	uint32_t done = 0;
	while (done < len) {
		long r = sc3(SYS_read, fd, (long)(buf + done), (long)(len - done));
		if (r < 0) {
			if (r == -EINTR)
				continue;
			return r;
		}
		if (r == 0)
			return -1;
		done += (uint32_t)r;
	}
	return 0;
}

static long write_exact(long fd, const uint8_t *buf, uint32_t len)
{
	uint32_t done = 0;
	while (done < len) {
		long r = sc3(SYS_write, fd, (long)(buf + done), (long)(len - done));
		if (r < 0) {
			if (r == -EINTR)
				continue;
			return r;
		}
		if (r == 0)
			return -1;
		done += (uint32_t)r;
	}
	return 0;
}

static int check_blkdev(long fd)
{
	struct arm_stat64 st;
	long r = sc2(SYS_fstat64, fd, (long)&st);
	if (r < 0) {
		err_msg("fstat64 on device failed", r);
		return -1;
	}
	if ((st.st_mode & S_IFMT) != S_IFBLK) {
		err_msg("target is not a block device", 0);
		return -1;
	}
	return 0;
}

static int cmd_read(const char *dev, const char *off_s, const char *len_s, const char *out_path)
{
	uint64_t off = 0, len = 0, left;
	struct arm_stat64 ost;
	long dfd, ofd, r;

	if (parse_u64(off_s, &off) != 0 || parse_u64(len_s, &len) != 0 ||
	    len == 0 || (off & 511ULL) != 0 || (len & 511ULL) != 0) {
		err_msg("read requires 512-byte aligned offset and non-zero aligned length", 0);
		return 2;
	}

	/* Strict O_DIRECT: never fall back to buffered I/O. */
	dfd = sc4(SYS_openat, AT_FDCWD, (long)dev, O_RDONLY | O_DIRECT | O_LARGEFILE | O_NOFOLLOW, 0);
	if (dfd < 0) {
		err_msg("open device O_DIRECT failed", dfd);
		return 1;
	}
	if (check_blkdev(dfd) != 0) {
		sc1(SYS_close, dfd);
		return 1;
	}
	r = seek64(dfd, off);
	if (r < 0) {
		err_msg("llseek on device failed", r);
		sc1(SYS_close, dfd);
		return 1;
	}

	/* Create fresh regular output exclusively (never truncates existing files/devices). */
	ofd = sc4(SYS_openat, AT_FDCWD, (long)out_path,
		  O_WRONLY | O_CREAT | O_EXCL | O_LARGEFILE | O_NOFOLLOW, 0600);
	if (ofd < 0) {
		err_msg("create output file failed", ofd);
		sc1(SYS_close, dfd);
		return 1;
	}
	r = sc2(SYS_fstat64, ofd, (long)&ost);
	if (r < 0 || (ost.st_mode & S_IFMT) != S_IFREG) {
		err_msg("output is not a regular file", r < 0 ? r : 0);
		sc1(SYS_close, ofd);
		sc1(SYS_close, dfd);
		return 1;
	}

	left = len;
	while (left > 0) {
		uint32_t chunk = left > IO_CHUNK ? IO_CHUNK : (uint32_t)left;
		/* Single aligned direct read per chunk */
		r = sc3(SYS_read, dfd, (long)io_buf, (long)chunk);
		if (r < 0) {
			if (r == -EINTR)
				continue;
			err_msg("O_DIRECT read from device failed", r);
			sc1(SYS_close, ofd);
			sc1(SYS_close, dfd);
			return 1;
		}
		if ((uint32_t)r != chunk) {
			err_msg("short O_DIRECT read from device", 0);
			sc1(SYS_close, ofd);
			sc1(SYS_close, dfd);
			return 1;
		}
		r = write_exact(ofd, io_buf, chunk);
		if (r < 0) {
			err_msg("write to output file failed", r);
			sc1(SYS_close, ofd);
			sc1(SYS_close, dfd);
			return 1;
		}
		left -= chunk;
	}

	r = sc1(SYS_close, ofd);
	sc1(SYS_close, dfd);
	if (r < 0) {
		err_msg("close output file failed", r);
		return 1;
	}
	return 0;
}

static int cmd_write(const char *in_path, const char *dev, const char *off_s, const char *len_s)
{
	uint64_t off = 0, len = 0, left;
	struct arm_stat64 st;
	long ifd, dfd, r;

	if (parse_u64(off_s, &off) != 0 || parse_u64(len_s, &len) != 0 ||
	    len == 0 || (off & 511ULL) != 0 || (len & 511ULL) != 0) {
		err_msg("write requires 512-byte aligned offset and non-zero aligned length", 0);
		return 2;
	}

	ifd = sc4(SYS_openat, AT_FDCWD, (long)in_path, O_RDONLY | O_LARGEFILE | O_NOFOLLOW, 0);
	if (ifd < 0) {
		err_msg("open input file failed", ifd);
		return 1;
	}
	r = sc2(SYS_fstat64, ifd, (long)&st);
	if (r < 0 || (st.st_mode & S_IFMT) != S_IFREG || (uint64_t)st.st_size != len) {
		err_msg("input is not a regular file of exact requested length", r < 0 ? r : 0);
		sc1(SYS_close, ifd);
		return 1;
	}

	/*
	 * Strict O_RDWR | O_EXCL | O_DIRECT | O_SYNC:
	 *  - O_EXCL acquires BLK_OPEN_EXCL holder ownership (fails EBUSY if mounted/claimed)
	 *  - O_DIRECT avoids page cache
	 *  - O_SYNC forces synchronous durability / flush on every chunk
	 */
	dfd = sc4(SYS_openat, AT_FDCWD, (long)dev,
		  O_RDWR | O_EXCL | O_DIRECT | O_SYNC | O_LARGEFILE | O_NOFOLLOW, 0);
	if (dfd < 0) {
		err_msg("open device O_RDWR|O_EXCL|O_DIRECT|O_SYNC failed", dfd);
		sc1(SYS_close, ifd);
		return 1;
	}
	if (check_blkdev(dfd) != 0) {
		sc1(SYS_close, dfd);
		sc1(SYS_close, ifd);
		return 1;
	}
	r = seek64(dfd, off);
	if (r < 0) {
		err_msg("llseek on device failed", r);
		sc1(SYS_close, dfd);
		sc1(SYS_close, ifd);
		return 1;
	}

	left = len;
	while (left > 0) {
		uint32_t chunk = left > IO_CHUNK ? IO_CHUNK : (uint32_t)left;
		r = read_exact(ifd, io_buf, chunk);
		if (r < 0) {
			err_msg("read from input file failed", r);
			sc1(SYS_close, dfd);
			sc1(SYS_close, ifd);
			return 1;
		}
		for (;;) {
			r = sc3(SYS_write, dfd, (long)io_buf, (long)chunk);
			if (r == -EINTR)
				continue;
			break;
		}
		if (r < 0 || (uint32_t)r != chunk) {
			err_msg("O_DIRECT|O_SYNC write to device failed", r < 0 ? r : 0);
			sc1(SYS_close, dfd);
			sc1(SYS_close, ifd);
			return 1;
		}
		left -= chunk;
	}

	/* Explicit fsync -> BLKFLSBUF -> fsync fence so any flush/invalidation error is caught. */
	r = sc1(SYS_fsync, dfd);
	if (r < 0) {
		err_msg("post-write fsync on device failed", r);
		sc1(SYS_close, dfd);
		sc1(SYS_close, ifd);
		return 1;
	}
	r = sc3(SYS_ioctl, dfd, (long)BLKFLSBUF, 0);
	if (r < 0) {
		err_msg("BLKFLSBUF on device failed", r);
		sc1(SYS_close, dfd);
		sc1(SYS_close, ifd);
		return 1;
	}
	r = sc1(SYS_fsync, dfd);
	if (r < 0) {
		err_msg("post-BLKFLSBUF fsync on device failed", r);
		sc1(SYS_close, dfd);
		sc1(SYS_close, ifd);
		return 1;
	}

	r = sc1(SYS_close, dfd);
	sc1(SYS_close, ifd);
	if (r < 0) {
		err_msg("close device failed", r);
		return 1;
	}
	return 0;
}

/*
 * Settle one block device under read-only guard:
 *  - First fsync tolerates ONLY 0 or a single stale -EIO from earlier refused writes
 *    (any other error fails immediately).
 *  - BLKFLSBUF invalidates page cache.
 *  - Second fsync MUST return 0 so any continuing I/O fault aborts before unlock.
 */
static int settle_one(const char *dev, int use_excl)
{
	long flags = O_RDONLY | O_LARGEFILE | O_NOFOLLOW | (use_excl ? O_EXCL : 0);
	long dfd, r;

	dfd = sc4(SYS_openat, AT_FDCWD, (long)dev, flags, 0);
	if (dfd < 0) {
		err_msg("settle open device failed", dfd);
		return 1;
	}
	if (check_blkdev(dfd) != 0) {
		sc1(SYS_close, dfd);
		return 1;
	}
	r = sc1(SYS_fsync, dfd);
	if (r < 0) {
		if (r == -EIO) {
			err_msg("settle absorbed stale EIO before unlock", r);
		} else {
			err_msg("settle initial fsync returned unexpected error", r);
			sc1(SYS_close, dfd);
			return 1;
		}
	}
	r = sc3(SYS_ioctl, dfd, (long)BLKFLSBUF, 0);
	if (r < 0) {
		err_msg("settle BLKFLSBUF failed", r);
		sc1(SYS_close, dfd);
		return 1;
	}
	r = sc1(SYS_fsync, dfd);
	if (r < 0) {
		err_msg("settle clean-check fsync failed", r);
		sc1(SYS_close, dfd);
		return 1;
	}
	sc1(SYS_close, dfd);
	return 0;
}

static int cmd_settle(const char *dev, const char *parent_dev)
{
	/* Settle partition exclusively first, then optional whole-disk parent alias. */
	if (settle_one(dev, 1) != 0)
		return 1;
	if (parent_dev && parent_dev[0] != '\0' && !str_eq(dev, parent_dev)) {
		if (settle_one(parent_dev, 0) != 0)
			return 1;
	}
	return 0;
}

static int query_key_power_fd0(int *held_out)
{
	uint8_t bits[96];
	int i;
	long r;

	for (i = 0; i < (int)sizeof(bits); i++)
		bits[i] = 0;
	r = sc3(SYS_ioctl, 0, (long)EVIOCGKEY_96, (long)bits);
	if (r < 0)
		return (int)r;
	*held_out = (bits[KEY_POWER / 8] & (1U << (KEY_POWER % 8))) ? 1 : 0;
	return 0;
}

static int cmd_keyheld_fd(void)
{
	struct arm_stat64 st;
	int held = 0;
	long r;

	r = sc2(SYS_fstat64, 0, (long)&st);
	if (r < 0)
		return 1;
	if ((st.st_mode & S_IFMT) == S_IFIFO)
		return 2;
	r = query_key_power_fd0(&held);
	if (r < 0)
		return 1;
	put_str(1, held ? "1\n" : "0\n");
	return 0;
}

static int mono_ms(uint64_t *ms_out)
{
	struct timespec64 ts;
	long r = sc2(SYS_clock_gettime64, CLOCK_MONOTONIC, (long)&ts);
	if (r < 0 || ts.tv_sec < 0 || ts.tv_nsec < 0)
		return -1;
	uint32_t ns = (uint32_t)ts.tv_nsec;
	uint32_t ms = 0;
	while (ns >= 100000000U) {
		ns -= 100000000U;
		ms += 100U;
	}
	while (ns >= 10000000U) {
		ns -= 10000000U;
		ms += 10U;
	}
	while (ns >= 1000000U) {
		ns -= 1000000U;
		ms += 1U;
	}
	*ms_out = (uint64_t)ts.tv_sec * 1000ULL + ms;
	return 0;
}

static void emit_key_state(const char *tag, int dropping, int held)
{
	put_str(1, tag);
	put_str(1, dropping ? " 1 " : " 0 ");
	put_str(1, held ? "1\n" : "0\n");
}

/*
 * Wait up to wait_ms on fd 0 reading ONE 16-byte input_event per read() so
 * trailing events are never batch-discarded.  Preserves SYN_DROPPED resync
 * mode and tracked KEY_POWER level across invocations via [drop_in held_in]
 * and emits "<TAG> <drop_out> <held_out>".
 */
static int cmd_keywait_fd(const char *ms_s, const char *drop_s, const char *held_s)
{
	uint64_t wait_ms = 0, now_ms = 0, end_ms = 0;
	struct arm_stat64 st;
	struct arm_input_event ev;
	int is_fifo = 0;
	int dropping = 0;
	int held = 0;
	long r;

	if (parse_u64(ms_s, &wait_ms) != 0 || wait_ms > 60000ULL)
		return 2;
	if (drop_s && parse_bit(drop_s, &dropping) != 0)
		return 2;
	if (held_s && parse_bit(held_s, &held) != 0)
		return 2;
	r = sc2(SYS_fstat64, 0, (long)&st);
	if (r < 0)
		return 11;
	is_fifo = ((st.st_mode & S_IFMT) == S_IFIFO);
	if (mono_ms(&now_ms) != 0)
		return 1;
	end_ms = now_ms + wait_ms;

	for (;;) {
		struct pollfd pfd;
		uint64_t rem = 0;

		if (mono_ms(&now_ms) != 0)
			return 1;
		if (now_ms >= end_ms) {
			emit_key_state("TIMEOUT", dropping, held);
			return 10;
		}
		rem = end_ms - now_ms;
		if (rem > 60000ULL)
			rem = 60000ULL;

		pfd.fd = 0;
		pfd.events = POLLIN;
		pfd.revents = 0;
		r = sc3(SYS_poll, (long)&pfd, 1, (long)rem);
		if (r < 0) {
			if (r == -EINTR)
				continue;
			emit_key_state("EOF", dropping, held);
			return 11;
		}
		if (r == 0) {
			emit_key_state("TIMEOUT", dropping, held);
			return 10;
		}
		if ((pfd.revents & (POLLERR | POLLNVAL)) ||
		    ((pfd.revents & POLLHUP) && !(pfd.revents & POLLIN))) {
			emit_key_state("EOF", dropping, held);
			return 11;
		}
		if (!(pfd.revents & POLLIN))
			continue;

		r = sc3(SYS_read, 0, (long)&ev, (long)sizeof(ev));
		if (r < 0) {
			if (r == -EINTR || r == -EAGAIN)
				continue;
			emit_key_state("EOF", dropping, held);
			return 11;
		}
		if (r == 0) {
			emit_key_state("EOF", dropping, held);
			return 11;
		}
		if (r != (long)sizeof(ev)) {
			/* Partial event on a FIFO/stream: keep reading remaining bytes of this event */
			uint32_t got = (uint32_t)r;
			if (read_exact(0, ((uint8_t *)&ev) + got, (uint32_t)sizeof(ev) - got) < 0) {
				emit_key_state("EOF", dropping, held);
				return 11;
			}
		}

		if (ev.type == EV_SYN && ev.code == SYN_DROPPED) {
			dropping = 1;
			continue;
		}
		if (dropping) {
			if (ev.type == EV_SYN && ev.code == SYN_REPORT) {
				if (!is_fifo) {
					int cur_held = 0;
					if (query_key_power_fd0(&cur_held) < 0) {
						/* Stay in discard mode on ioctl failure. */
						emit_key_state("EOF", 1, held);
						return 11;
					}
					dropping = 0;
					if (!held && cur_held) {
						held = 1;
						emit_key_state("PRESS", 0, 1);
						return 0;
					}
					held = cur_held;
				} else {
					dropping = 0;
				}
			}
			continue;
		}
		if (ev.type == EV_KEY && ev.code == KEY_POWER) {
			if (ev.value == 1) {
				held = 1;
				emit_key_state("PRESS", 0, 1);
				return 0;
			}
			if (ev.value == 0) {
				held = 0;
			}
		}
	}
}

/* Parse 8 ASCII hex digits into a uint32_t. */
static int parse_hex8(const uint8_t *p, uint32_t *out)
{
	uint32_t v = 0;
	int i;
	for (i = 0; i < 8; i++) {
		uint8_t c = p[i];
		uint32_t d;
		if (c >= '0' && c <= '9')
			d = (uint32_t)(c - '0');
		else if (c >= 'a' && c <= 'f')
			d = (uint32_t)(c - 'a' + 10);
		else if (c >= 'A' && c <= 'F')
			d = (uint32_t)(c - 'A' + 10);
		else
			return -1;
		v = (v << 4) | d;
	}
	*out = v;
	return 0;
}

static int skip_stdin(uint64_t n)
{
	while (n > 0) {
		uint32_t chunk = n > IO_CHUNK ? IO_CHUNK : (uint32_t)n;
		if (read_exact(0, io_buf, chunk) < 0)
			return -1;
		n -= chunk;
	}
	return 0;
}

/*
 * Walk concatenated SVR4 newc (070701) cpio archives on stdin past all
 * TRAILER!!! boundaries and emit the LAST matching regular file (<=256 B).
 */
static int cmd_cpio_last(const char *want)
{
	uint8_t hdr[110];
	uint8_t name_buf[512];
	uint8_t found_buf[256];
	uint32_t found_len = 0;
	int found = 0;

	for (;;) {
		uint8_t first = 0;
		long r;

		/* Skip NUL padding between concatenated cpio archives. */
		do {
			r = sc3(SYS_read, 0, (long)&first, 1);
			if (r < 0) {
				if (r == -EINTR)
					continue;
				return 1;
			}
			if (r == 0)
				goto done;
		} while (first == 0);

		hdr[0] = first;
		if (read_exact(0, hdr + 1, 109) < 0)
			return 1;
		if (hdr[0] != '0' || hdr[1] != '7' || hdr[2] != '0' ||
		    hdr[3] != '7' || hdr[4] != '0' || (hdr[5] != '1' && hdr[5] != '2'))
			return 1;

		uint32_t mode = 0, filesize = 0, namesize = 0;
		if (parse_hex8(hdr + 14, &mode) != 0 ||
		    parse_hex8(hdr + 54, &filesize) != 0 ||
		    parse_hex8(hdr + 94, &namesize) != 0)
			return 1;
		if (namesize == 0 || namesize > 4096)
			return 1;

		uint32_t name_pad = (4U - ((110U + namesize) & 3U)) & 3U;
		uint32_t data_pad = (4U - (filesize & 3U)) & 3U;
		int name_match = 0;

		if (namesize < sizeof(name_buf)) {
			if (read_exact(0, name_buf, namesize) < 0)
				return 1;
			name_buf[namesize - 1] = '\0';
			const char *nm = (const char *)name_buf;
			if (nm[0] == '.' && nm[1] == '/')
				nm += 2;
			if (nm[0] == '/')
				nm += 1;
			if (str_eq(nm, want))
				name_match = 1;
		} else {
			if (skip_stdin(namesize) != 0)
				return 1;
		}
		if (name_pad && skip_stdin(name_pad) != 0)
			return 1;

		if (name_match) {
			if ((mode & S_IFMT) == S_IFREG && filesize <= sizeof(found_buf)) {
				if (filesize > 0 && read_exact(0, found_buf, filesize) < 0)
					return 1;
				found_len = filesize;
				found = 1;
			} else {
				/* A later non-regular or oversized override invalidates any earlier match. */
				found = 0;
				found_len = 0;
				if (skip_stdin(filesize) != 0)
					return 1;
			}
		} else {
			if (skip_stdin(filesize) != 0)
				return 1;
		}
		if (data_pad && skip_stdin(data_pad) != 0)
			return 1;
	}

done:
	if (!found)
		return 1;
	if (found_len > 0 && write_exact(1, found_buf, found_len) < 0)
		return 1;
	return 0;
}

int solis_main(int argc, char **argv)
{
	if (argc < 2) {
		put_str(2, "usage: solis-rawio <read|write|settle|keyheld-fd|keywait-fd|cpio-last> ...\n");
		return 2;
	}
	if (str_eq(argv[1], "read") && argc == 6)
		return cmd_read(argv[2], argv[3], argv[4], argv[5]);
	if (str_eq(argv[1], "write") && argc == 6)
		return cmd_write(argv[2], argv[3], argv[4], argv[5]);
	if (str_eq(argv[1], "settle") && (argc == 3 || argc == 4))
		return cmd_settle(argv[2], argc == 4 ? argv[3] : 0);
	if (str_eq(argv[1], "keyheld-fd") && argc == 2)
		return cmd_keyheld_fd();
	if (str_eq(argv[1], "keywait-fd") && argc == 3)
		return cmd_keywait_fd(argv[2], 0, 0);
	if (str_eq(argv[1], "keywait-fd") && argc == 5)
		return cmd_keywait_fd(argv[2], argv[3], argv[4]);
	if (str_eq(argv[1], "cpio-last") && argc == 3)
		return cmd_cpio_last(argv[2]);
	put_str(2, "usage: solis-rawio <read|write|settle|keyheld-fd|keywait-fd|cpio-last> ...\n");
	return 2;
}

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
