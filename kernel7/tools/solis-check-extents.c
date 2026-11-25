/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * solis-check-extents.c - zero-dependency static ARM32 EABI extent verifier.
 *
 * Verifies via FS_IOC_FIEMAP that every byte of <file> from 0 to EOF is backed
 * by real, written, physically mapped extents (zero holes/gaps, zero unwritten
 * or delayed-allocation extents, zero compressed/encrypted/inline/tail extents).
 *
 * Built with the nolibc cross-compiler (-nostdlib -static) so the same tiny
 * binary runs in both the Alpine initramfs (Linux 7.3) and rooted Android 8.1
 * (Linux 4.4).
 *
 * Usage: solis-check-extents <path> [expected_bytes]
 * Exit:  0 if fully mapped, 1 on hole/bad extent/usage/IO error.
 */
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t;
#define UINT64_MAX (~0ULL)

/* Linux ARM EABI syscall numbers */
#define SYS_write       4
#define SYS_close       6
#define SYS_ioctl       54
#define SYS__llseek     140
#define SYS_exit_group  248
#define SYS_openat      322

#define AT_FDCWD        (-100)
#define O_RDONLY        0
#define O_NOFOLLOW      0100000
#define O_LARGEFILE     0400000
#define SEEK_END        2

/* Fixed Linux UAPI <linux/fiemap.h> ABI */
#define FS_IOC_FIEMAP   0xC020660BUL

#define FIEMAP_FLAG_SYNC            0x00000001U

#define FIEMAP_EXTENT_LAST          0x00000001U
#define FIEMAP_EXTENT_UNKNOWN       0x00000002U
#define FIEMAP_EXTENT_DELALLOC      0x00000004U
#define FIEMAP_EXTENT_ENCODED       0x00000008U
#define FIEMAP_EXTENT_DATA_ENCRYPTED 0x00000080U
#define FIEMAP_EXTENT_NOT_ALIGNED   0x00000100U
#define FIEMAP_EXTENT_DATA_INLINE   0x00000200U
#define FIEMAP_EXTENT_DATA_TAIL     0x00000400U
#define FIEMAP_EXTENT_UNWRITTEN     0x00000800U
#define FIEMAP_EXTENT_MERGED        0x00001000U

#define FIEMAP_DISALLOWED_FLAGS ( \
	FIEMAP_EXTENT_UNKNOWN | \
	FIEMAP_EXTENT_DELALLOC | \
	FIEMAP_EXTENT_ENCODED | \
	FIEMAP_EXTENT_DATA_ENCRYPTED | \
	FIEMAP_EXTENT_NOT_ALIGNED | \
	FIEMAP_EXTENT_DATA_INLINE | \
	FIEMAP_EXTENT_DATA_TAIL | \
	FIEMAP_EXTENT_UNWRITTEN)

struct fiemap_extent {
	uint64_t fe_logical;
	uint64_t fe_physical;
	uint64_t fe_length;
	uint64_t fe_reserved64[2];
	uint32_t fe_flags;
	uint32_t fe_reserved[3];
};

struct fiemap {
	uint64_t fm_start;
	uint64_t fm_length;
	uint32_t fm_flags;
	uint32_t fm_mapped_extents;
	uint32_t fm_extent_count;
	uint32_t fm_reserved;
};

#define BATCH_EXTENTS 256

static struct {
	struct fiemap fm;
	struct fiemap_extent ext[BATCH_EXTENTS];
} fiemap_req;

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
	if (n > 0)
		sc3(SYS_write, fd, (long)s, n);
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
			/* Avoid libgcc __aeabi_uldivmod in -nostdlib */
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

static void put_hex32(int fd, uint32_t v)
{
	static const char hex[] = "0123456789abcdef";
	char buf[11];
	buf[0] = '0';
	buf[1] = 'x';
	for (int i = 0; i < 8; i++)
		buf[2 + i] = hex[(v >> (28 - i * 4)) & 0xf];
	buf[10] = '\0';
	put_str(fd, buf);
}

static int parse_u64(const char *s, uint64_t *out)
{
	uint64_t v = 0;
	if (!s || !*s)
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

int solis_main(int argc, char **argv)
{
	long fd, ret;
	uint64_t file_size = 0;
	uint64_t want_size = 0;
	int have_want = 0;
	uint64_t pos = 0;
	uint64_t total_extents = 0;

	if (argc < 2 || argc > 3) {
		put_str(2, "usage: solis-check-extents <file> [expected_bytes]\n");
		return 2;
	}
	if (argc == 3) {
		if (parse_u64(argv[2], &want_size) != 0) {
			put_str(2, "solis-check-extents: invalid expected_bytes\n");
			return 2;
		}
		have_want = 1;
	}

	fd = sc4(SYS_openat, AT_FDCWD, (long)argv[1], O_RDONLY | O_LARGEFILE | O_NOFOLLOW, 0);
	if (fd < 0) {
		put_str(2, "solis-check-extents: open failed (err=");
		put_u64(2, (uint64_t)(-fd));
		put_str(2, ")\n");
		return 1;
	}

	ret = sc5(SYS__llseek, fd, 0, 0, (long)&file_size, SEEK_END);
	if (ret < 0) {
		put_str(2, "solis-check-extents: llseek failed (err=");
		put_u64(2, (uint64_t)(-ret));
		put_str(2, ")\n");
		sc3(SYS_close, fd, 0, 0);
		return 1;
	}

	if (file_size == 0 || (file_size & 4095ULL) != 0) {
		put_str(2, "solis-check-extents: invalid file size ");
		put_u64(2, file_size);
		put_str(2, " (must be non-zero multiple of 4096)\n");
		sc3(SYS_close, fd, 0, 0);
		return 1;
	}
	if (have_want && file_size != want_size) {
		put_str(2, "solis-check-extents: size ");
		put_u64(2, file_size);
		put_str(2, " != expected ");
		put_u64(2, want_size);
		put_str(2, "\n");
		sc3(SYS_close, fd, 0, 0);
		return 1;
	}

	while (pos < file_size) {
		uint32_t i;
		fiemap_req.fm.fm_start = pos;
		fiemap_req.fm.fm_length = file_size - pos;
		fiemap_req.fm.fm_flags = FIEMAP_FLAG_SYNC;
		fiemap_req.fm.fm_mapped_extents = 0;
		fiemap_req.fm.fm_extent_count = BATCH_EXTENTS;
		fiemap_req.fm.fm_reserved = 0;

		ret = sc3(SYS_ioctl, fd, (long)FS_IOC_FIEMAP, (long)&fiemap_req);
		if (ret < 0) {
			put_str(2, "solis-check-extents: FS_IOC_FIEMAP failed at ");
			put_u64(2, pos);
			put_str(2, " (err=");
			put_u64(2, (uint64_t)(-ret));
			put_str(2, ")\n");
			sc3(SYS_close, fd, 0, 0);
			return 1;
		}
		if (fiemap_req.fm.fm_mapped_extents == 0) {
			put_str(2, "solis-check-extents: hole from byte ");
			put_u64(2, pos);
			put_str(2, " to EOF (");
			put_u64(2, file_size);
			put_str(2, ")\n");
			sc3(SYS_close, fd, 0, 0);
			return 1;
		}

		for (i = 0; i < fiemap_req.fm.fm_mapped_extents; i++) {
			const struct fiemap_extent *e = &fiemap_req.ext[i];
			uint64_t end;

			if (e->fe_logical > pos) {
				put_str(2, "solis-check-extents: hole at byte ");
				put_u64(2, pos);
				put_str(2, " (len ");
				put_u64(2, e->fe_logical - pos);
				put_str(2, ")\n");
				sc3(SYS_close, fd, 0, 0);
				return 1;
			}
			if (e->fe_length == 0 || e->fe_physical == 0) {
				put_str(2, "solis-check-extents: unmapped extent at byte ");
				put_u64(2, e->fe_logical);
				put_str(2, "\n");
				sc3(SYS_close, fd, 0, 0);
				return 1;
			}
			if (e->fe_flags & FIEMAP_DISALLOWED_FLAGS) {
				put_str(2, "solis-check-extents: disallowed extent flags ");
				put_hex32(2, e->fe_flags);
				put_str(2, " at byte ");
				put_u64(2, e->fe_logical);
				put_str(2, "\n");
				sc3(SYS_close, fd, 0, 0);
				return 1;
			}
			if (e->fe_logical > UINT64_MAX - e->fe_length) {
				put_str(2, "solis-check-extents: extent overflow\n");
				sc3(SYS_close, fd, 0, 0);
				return 1;
			}
			end = e->fe_logical + e->fe_length;
			if (end <= pos) {
				put_str(2, "solis-check-extents: non-advancing extent at byte ");
				put_u64(2, pos);
				put_str(2, "\n");
				sc3(SYS_close, fd, 0, 0);
				return 1;
			}
			pos = end;
			total_extents++;
			if (pos >= file_size)
				break;
		}
	}

	sc3(SYS_close, fd, 0, 0);
	put_str(1, "ok: ");
	put_u64(1, total_extents);
	put_str(1, " extents, ");
	put_u64(1, file_size);
	put_str(1, " bytes fully mapped\n");
	return 0;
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
