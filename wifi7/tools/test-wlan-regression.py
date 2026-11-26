#!/usr/bin/env python3
"""
Host-side offline regression test for verbatim wlan_drv_gen2 fixes (Patches 0168, 0171):
  - os/linux/include/gl_kal.h: kalSnprintf -> scnprintf
  - common/dump.c: dumpMemory8IEOneLine() (992-byte NVRAM dump, zero underflow)
  - mgmt/wmm.c: wmmDumpActiveTspecs() (tight buffer, zero underflow/OOB)
  - os/linux/gl_proc.c: procInitFs(), procUninitProcFs(), procRemoveProcfs(),
    procCreateFsEntry(), cfgRemoveProcEntry(), cfgCreateProcEntry(),
    wlan_get_thermo_power() (exact PHY_MEM_TYPE kalMemFree, module-level and
    per-interface partial-init unwind + clean retry, NULL guards)
  - os/linux/gl_init.c: mtk_2ghz_channels, mtk_5ghz_channels,
    glP2pInitChannelTables(), glRegClassOf(), glRegAddRuns() — tested against
    exact packaged regulatory.db rules for DE, US, 00 (including 6 GHz rules)
    on BOTH STA and P2P channel tables, verifying 0 warnings and 0 unsupported
    6 GHz / 4.9 GHz / legacy JP channels.
"""
import pathlib, re, struct, subprocess, sys, tempfile

W7 = pathlib.Path(__file__).resolve().parent.parent
WLAN = W7 / "src/linux-7.3.6/drivers/misc/mediatek/connectivity/wlan/gen2"
GL_KAL_H = WLAN / "os/linux/include/gl_kal.h"
DUMP_C = WLAN / "common/dump.c"
WMM_C = WLAN / "mgmt/wmm.c"
GL_PROC_C = WLAN / "os/linux/gl_proc.c"
GL_INIT_C = WLAN / "os/linux/gl_init.c"
REGDB_PATH = W7 / "out/initramfs-wifi-staging/lib/firmware/regulatory.db"


def extract_func(path: pathlib.Path, sig_re: str) -> str:
    txt = path.read_text(errors="replace")
    m = re.search(sig_re + r"\s*\{", txt, re.M)
    assert m, f"Could not find {sig_re} in {path}"
    i = txt.index("{", m.start())
    depth, in_str, in_line, in_blk = 0, None, False, False
    j = i
    while j < len(txt):
        c = txt[j]
        nxt = txt[j + 1] if j + 1 < len(txt) else ""
        if in_line:
            if c == "\n":
                in_line = False
        elif in_blk:
            if c == "*" and nxt == "/":
                in_blk = False
                j += 1
        elif in_str:
            if c == "\\":
                j += 1
            elif c == in_str:
                in_str = None
        else:
            if c == "/" and nxt == "/":
                in_line = True
                j += 1
            elif c == "/" and nxt == "*":
                in_blk = True
                j += 1
            elif c in ('"', "'"):
                in_str = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return txt[m.start() : j + 1]
        j += 1
    raise RuntimeError(f"Unmatched brace in {path}")


def extract_decl(path: pathlib.Path, start_re: str) -> str:
    txt = path.read_text(errors="replace")
    m = re.search(start_re, txt, re.M)
    assert m, f"Could not find {start_re} in {path}"
    end = txt.index("};", m.start()) + 2
    return txt[m.start() : end]


def load_packaged_regdb_rules():
    """Return C initializer lines for packaged regulatory.db rules (DE, US, 00, GB, JP, CA).
    Reads the real staged regulatory.db if present; falls back to the pinned snapshot
    of the packaged Debian/upstream wireless-regdb rules so the test runs offline too."""
    if REGDB_PATH.is_file():
        b = REGDB_PATH.read_bytes()
        off = 8
        countries = {}
        while True:
            a0, a1, ptr = struct.unpack_from(">BBH", b, off)
            off += 4
            if ptr == 0:
                break
            countries[bytes([a0, a1]).decode()] = ptr * 4
        out = {}
        for cc in ("DE", "US", "00", "GB", "JP", "CA"):
            p = countries[cc]
            clen, n_rules, _dfs = struct.unpack_from(">BBB", b, p)
            roff = p + ((clen + 1) & ~1)
            rules = []
            for i in range(n_rules):
                rptr = struct.unpack_from(">H", b, roff + 2 * i)[0] * 4
                _rlen, flags, _eirp, start, end, bw = struct.unpack_from(">BBHIII", b, rptr)
                if start < 10000000:
                    rules.append((start, end, bw, flags))
            out[cc] = rules
        return out, "live staged regulatory.db"
    # Pinned snapshot of the packaged upstream regulatory.db rules (kHz, fwdb_flags)
    return {
        "DE": [
            (2400000, 2483500, 40000, 0x00),
            (5150000, 5250000, 80000, 0x12),
            (5250000, 5350000, 80000, 0x16),
            (5470000, 5725000, 160000, 0x04),
            (5725000, 5875000, 80000, 0x00),
            (5945000, 6425000, 320000, 0x02),
        ],
        "US": [
            (2400000, 2472000, 40000, 0x00),
            (5150000, 5250000, 80000, 0x10),
            (5250000, 5350000, 80000, 0x14),
            (5470000, 5730000, 160000, 0x04),
            (5730000, 5850000, 80000, 0x10),
            (5850000, 5895000, 40000, 0x1a),
            (5925000, 7125000, 320000, 0x0a),
        ],
        "00": [
            (2402000, 2472000, 40000, 0x00),
            (2457000, 2482000, 20000, 0x18),
            (2474000, 2494000, 20000, 0x09),
            (5170000, 5250000, 80000, 0x18),
            (5250000, 5330000, 80000, 0x1c),
            (5490000, 5730000, 160000, 0x0c),
            (5735000, 5835000, 80000, 0x08),
        ],
        "GB": [
            (2400000, 2483500, 40000, 0x00),
            (5150000, 5250000, 80000, 0x12),
            (5250000, 5350000, 80000, 0x16),
            (5470000, 5730000, 160000, 0x04),
            (5725000, 5850000, 80000, 0x02),
            (5925000, 6425000, 320000, 0x02),
        ],
        "JP": [
            (2402000, 2482000, 40000, 0x00),
            (2474000, 2494000, 20000, 0x01),
            (4910000, 4990000, 40000, 0x00),
            (5170000, 5250000, 80000, 0x10),
            (5250000, 5330000, 80000, 0x14),
            (5490000, 5730000, 160000, 0x04),
            (5925000, 6425000, 320000, 0x02),
        ],
        "CA": [
            (2402000, 2472000, 40000, 0x00),
            (5150000, 5250000, 80000, 0x12),
            (5250000, 5350000, 80000, 0x14),
            (5470000, 5600000, 80000, 0x04),
            (5650000, 5730000, 80000, 0x04),
            (5735000, 5835000, 80000, 0x00),
            (5925000, 7125000, 320000, 0x02),
        ],
    }, "pinned packaged regdb snapshot"


# Check gl_kal.h uses scnprintf
kal_txt = GL_KAL_H.read_text(errors="replace")
assert re.search(r"^#define\s+kalSnprintf\(buf,\s*size,\s*fmt,\s*\.\.\.\)\s+scnprintf\(buf,\s*size,\s*fmt,\s*__VA_ARGS__\)", kal_txt, re.M), \
    "gl_kal.h must define kalSnprintf via scnprintf"
print("PASS WLAN-0: gl_kal.h defines kalSnprintf via scnprintf")

# Verify wlanProbe() calls procRemoveProcfs() on both FW_CFG_PROC_FAIL and PROC_INIT_FAIL before wlanAdapterStop()
init_txt = GL_INIT_C.read_text(errors="replace")
m_unwind = re.search(r"case FW_CFG_PROC_FAIL:[\s\S]*?wlanAdapterStop\(prAdapter\);", init_txt)
assert m_unwind and "eFailReason == PROC_INIT_FAIL" in m_unwind.group(0) and "procRemoveProcfs();" in m_unwind.group(0), \
    "wlanProbe() must unwind procRemoveProcfs() on PROC_INIT_FAIL and FW_CFG_PROC_FAIL before wlanAdapterStop()"
print("PASS WLAN-0b: wlanProbe() unwinds procRemoveProcfs() on PROC_INIT_FAIL/FW_CFG_PROC_FAIL before adapter stop")

# Verify glLoadNvram() does NOT dump RegInfo / aucMacAddr to dmesg (unit MAC privacy + avoids REG_INFO_T over-read)
fn_load_nvram = extract_func(GL_INIT_C, r"^static void glLoadNvram\(IN P_GLUE_INFO_T prGlueInfo, OUT P_REG_INFO_T prRegInfo\)")
assert "DBGLOG_MEM8_IE_ONE_LINE" not in fn_load_nvram and '"RegInfo"' not in fn_load_nvram, \
    "glLoadNvram() must not dump RegInfo/aucMacAddr to dmesg"
print("PASS WLAN-0c: glLoadNvram() does not dump RegInfo/aucMacAddr to dmesg")

# Verify STA wiphy preserves WIPHY_FLAG_PS_ON_BY_DEFAULT aligned with CFG_INIT_POWER_SAVE_PROF
assert "WIPHY_FLAG_PS_ON_BY_DEFAULT" in init_txt and "CFG_INIT_POWER_SAVE_PROF != ENUM_PSP_CONTINUOUS_ACTIVE" in init_txt, \
    "gl_init.c must align WIPHY_FLAG_PS_ON_BY_DEFAULT with CFG_INIT_POWER_SAVE_PROF"
print("PASS WLAN-0d: gl_init.c aligns WIPHY_FLAG_PS_ON_BY_DEFAULT with CFG_INIT_POWER_SAVE_PROF")

fn_dump_ie = extract_func(DUMP_C, r"^VOID dumpMemory8IEOneLine\(IN PUINT_8 aucBSSID, IN PUINT_8 pucStartAddr, IN UINT_32 u4Length\)")
fn_wmm_dump = extract_func(WMM_C, r"^UINT_32 wmmDumpActiveTspecs\(P_ADAPTER_T prAdapter, PUINT_8 pucBuffer, UINT_16 u2BufferLen\)")
fn_thermo_power = extract_func(GL_PROC_C, r"^INT32 wlan_get_thermo_power\(void\)")
fn_proc_init = extract_func(GL_PROC_C, r"^INT_32 procInitFs\(VOID\)")
fn_proc_uninit = extract_func(GL_PROC_C, r"^INT_32 procUninitProcFs\(VOID\)")
fn_proc_remove = extract_func(GL_PROC_C, r"^INT_32 procRemoveProcfs\(VOID\)")
fn_proc_create = extract_func(GL_PROC_C, r"^INT_32 procCreateFsEntry\(P_GLUE_INFO_T prGlueInfo\)")
fn_cfg_remove = extract_func(GL_PROC_C, r"^INT_32 cfgRemoveProcEntry\(void\)")
fn_cfg_create = extract_func(GL_PROC_C, r"^INT_32 cfgCreateProcEntry\(P_GLUE_INFO_T prGlueInfo\)")
decl_2g = extract_decl(GL_INIT_C, r"^static struct ieee80211_channel mtk_2ghz_channels\[\] = \{")
decl_5g = extract_decl(GL_INIT_C, r"^static struct ieee80211_channel mtk_5ghz_channels\[\] = \{")
fn_p2p_init_chs = extract_func(GL_INIT_C, r"^VOID glP2pInitChannelTables\(VOID\)")
fn_reg_class = extract_func(GL_INIT_C, r"^static UINT_8 glRegClassOf\(ENUM_BAND_T eBand, UINT_8 ucCh\)")
fn_reg_add_runs = extract_func(GL_INIT_C, r"^static UINT_8 glRegAddRuns\(const struct ieee80211_channel \*prChs, UINT_32 u4Num, ENUM_BAND_T eBand,\s*\n\s*BOOLEAN fgPassiveOnly, P_DOMAIN_INFO_ENTRY prDomain, UINT_8 ucUsed\)")

regdb_rules, regdb_src = load_packaged_regdb_rules()
regdb_c = []
for cc, rules in regdb_rules.items():
    items = ", ".join(f"{{ {s}, {e}, {bw}, {fl:#x} }}" for s, e, bw, fl in rules)
    regdb_c.append(f"static const struct reg_rule g_rules_{cc}[] = {{ {items} }};")
REGDB_DECLS = "\n".join(regdb_c)

HARNESS = r"""
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void VOID;
typedef bool BOOLEAN;
typedef uint8_t UINT_8;
typedef uint16_t UINT_16;
typedef uint32_t UINT_32;
typedef int32_t INT_32;
typedef int32_t INT32;
typedef UINT_8 *PUINT_8;
#define IN
#define TRUE true
#define FALSE false
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define ASSERT(x) assert(x)

/* Strictly enforces kernel vsnprintf size <= INT_MAX invariant (lib/vsprintf.c:2876) */
static int g_vsnprintf_warnings = 0;
static int test_scnprintf(void *buf, size_t size, const char *fmt, ...) {
    if (size > (size_t)INT_MAX) {
        g_vsnprintf_warnings++;
        return 0;
    }
    if (size == 0)
        return 0;
    char clean_fmt[256];
    const char *p = fmt;
    char *q = clean_fmt;
    bool has_pm = false;
    while (*p && (size_t)(q - clean_fmt) < sizeof(clean_fmt) - 20) {
        if (p[0] == '%' && p[1] == 'p' && p[2] == 'M') {
            memcpy(q, "00:11:22:33:44:55", 17);
            q += 17;
            p += 3;
            has_pm = true;
        } else {
            *q++ = *p++;
        }
    }
    *q = '\0';
    va_list ap;
    va_start(ap, fmt);
    if (has_pm)
        (void)va_arg(ap, void *);
    int n = vsnprintf((char *)buf, size, clean_fmt, ap);
    va_end(ap);
    if (n < 0)
        return 0;
    if ((size_t)n >= size)
        return (int)(size - 1);
    return n;
}
#define kalSnprintf(buf, size, fmt, ...) test_scnprintf(buf, size, fmt, __VA_ARGS__)
#define kalMemZero(p, s) memset(p, 0, s)

/* --- dumpMemory8IEOneLine mocks --- */
#define BUF_MSG_LENGTH 1024
#define CFG_IE_BUFFER_SIZE 1024
static char g_last_log[2048];
static void log_capture(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_last_log, sizeof(g_last_log), fmt, ap);
    va_end(ap);
}
#define LOG_FUNC(...) log_capture(__VA_ARGS__)

/* --- wmmDumpActiveTspecs + thermo mocks --- */
#define WMM_TSPEC_ID_NUM 8
enum { QOS_TS_INACTIVE = 0, QOS_TS_ACTIVE = 1 };
struct TSPEC_INFO {
    int eState;
    int eAC;
    int eDir;
    int fgUapsd;
    UINT_16 u2MediumTime;
    UINT_32 u4PhyRate;
};
struct WMM_INFO { struct TSPEC_INFO arTsInfo[WMM_TSPEC_ID_NUM]; };
struct WIFI_VAR { struct WMM_INFO rWmmInfo; };
typedef struct ADAPTER {
    struct WIFI_VAR rWifiVar;
    UINT_32 u4AirDelayTotal;
} ADAPTER_T, *P_ADAPTER_T;
struct coex_buf { UINT_8 buffer[8]; UINT_32 availSize; };
static struct coex_buf gCoexBuf1;

static int g_dbglog_wmm_calls = 0;
#define DBGLOG(mod, lvl, ...) do { \
    if (strcmp(#mod, "WMM") == 0) g_dbglog_wmm_calls++; \
} while (0)

/* --- gl_proc mocks --- */
#define PHY_MEM_TYPE 0
#define VIR_MEM_TYPE 1
#define CFG_SUPPORT_SET_CAM_BY_PROC 1
#define CFG_SUPPORT_THERMO_THROTTLING 1
#define PROC_ROOT_NAME "wlan0"
#define PROC_DBG_LEVEL_NAME "dbgLevel"
#define PROC_NEED_TX_DONE "TxDoneCfg"
#define PROC_AUTO_PERF_CFG "autoPerfCfg"
#define PROC_COUNTRY "country"
#define PROC_WLAN_THERMO "wlanThermo"
#define PROC_CMD_DEBUG_NAME "cmdDbg"
#define PROC_SET_CAM "setCAM"
#define PROC_CFG_NAME "cfg"

struct proc_dir_entry { char name[32]; bool live; };
struct net_ns { struct proc_dir_entry *proc_net; };
static struct proc_dir_entry g_proc_net_root = { "net", true };
static struct net_ns init_net = { &g_proc_net_root };
struct proc_ops { int dummy; };
static const struct proc_ops dbglevel_ops, proc_txdone_ops, auto_perf_ops, country_ops;
static const struct proc_ops proc_fops, proc_CmdDebug_ops, proc_set_cam_ops, cfg_ops;

typedef struct _PROC_CFG_ENTRY {
    struct proc_dir_entry *prEntryDbgLevel;
    struct proc_dir_entry *prEntryTxDoneCfg;
    struct proc_dir_entry *prEntryAutoPerCfg;
    struct proc_dir_entry *prEntryCountry;
    struct proc_dir_entry *prEntryWlanThermo;
    struct proc_dir_entry *prEntryCmdDbg;
    struct proc_dir_entry *prEntrySetCAM;
    struct proc_dir_entry *prEntryCfg;
} PROC_CFG_ENTRY, *P_PROC_CFG_ENTRY;

typedef struct _GLUE_INFO_T {
    struct proc_dir_entry *pProcRoot;
    P_ADAPTER_T prAdapter;
} GLUE_INFO_T, *P_GLUE_INFO_T;
static P_PROC_CFG_ENTRY gprProcCfgEntry = NULL;
static struct proc_dir_entry *gprProcRoot = NULL;
static P_GLUE_INFO_T g_prGlueInfo_proc = NULL;
static P_GLUE_INFO_T gprGlueInfo = NULL;

static int g_mem_alloc_fail = 0;
static int g_mem_live = 0;
static int g_mem_bad_free = 0;
static int g_proc_create_call = 0;
static int g_proc_create_fail_at = -1;
static struct proc_dir_entry g_proc_pool[32];
static int g_proc_live_count = 0;
static int g_proc_root_live = 0;

static void *kalMemAlloc(UINT_32 sz, int eMemType) {
    assert(eMemType == PHY_MEM_TYPE);
    if (g_mem_alloc_fail)
        return NULL;
    void *p = malloc(sz);
    if (p) g_mem_live++;
    return p;
}
static void kalMemFree(void *p, int eMemType, UINT_32 sz) {
    (void)sz;
    if (eMemType != PHY_MEM_TYPE) {
        g_mem_bad_free++;
        return;
    }
    if (p) {
        g_mem_live--;
        free(p);
    }
}
static struct proc_dir_entry *proc_mkdir(const char *name, struct proc_dir_entry *parent) {
    assert(parent != NULL);
    g_proc_root_live++;
    static struct proc_dir_entry root;
    strncpy(root.name, name, sizeof(root.name) - 1);
    root.live = true;
    return &root;
}
static struct proc_dir_entry *proc_create(const char *name, int mode, struct proc_dir_entry *parent, const struct proc_ops *ops) {
    (void)mode; (void)ops;
    assert(parent != NULL);
    g_proc_create_call++;
    if (g_proc_create_fail_at == g_proc_create_call)
        return NULL;
    /* Reject duplicate active procfs entries just like kernel proc_register() */
    for (int i = 0; i < 32; i++)
        if (g_proc_pool[i].live && strcmp(g_proc_pool[i].name, name) == 0)
            assert(0 && "duplicate proc_create on leftover entry!");
    for (int i = 0; i < 32; i++) {
        if (!g_proc_pool[i].live) {
            strncpy(g_proc_pool[i].name, name, sizeof(g_proc_pool[i].name) - 1);
            g_proc_pool[i].live = true;
            g_proc_live_count++;
            return &g_proc_pool[i];
        }
    }
    assert(0 && "proc pool exhausted");
    return NULL;
}
static void remove_proc_entry(const char *name, struct proc_dir_entry *parent) {
    assert(parent != NULL);
    for (int i = 0; i < 32; i++) {
        if (g_proc_pool[i].live && strcmp(g_proc_pool[i].name, name) == 0) {
            g_proc_pool[i].live = false;
            g_proc_live_count--;
            return;
        }
    }
    assert(0 && "remove_proc_entry on non-existent entry");
}
static void remove_proc_subtree(const char *name, struct proc_dir_entry *parent) {
    (void)name;
    assert(parent != NULL);
    assert(g_proc_root_live == 1);
    g_proc_root_live--;
}
static bool proc_entry_exists(const char *name) {
    for (int i = 0; i < 32; i++)
        if (g_proc_pool[i].live && strcmp(g_proc_pool[i].name, name) == 0)
            return true;
    return false;
}

/* --- glRegAddRuns + P2P table mocks --- */
#define MAX_SUBBAND_NUM 6
#define NL80211_BAND_2GHZ 0
#define NL80211_BAND_5GHZ 1
#define IEEE80211_CHAN_DISABLED (1 << 0)
#define IEEE80211_CHAN_NO_IR    (1 << 1)
#define IEEE80211_CHAN_RADAR    (1 << 2)
#define CHNL_SPAN_5  5
#define CHNL_SPAN_20 20
typedef enum { BAND_NULL = 0, BAND_2G4 = 1, BAND_5G = 2 } ENUM_BAND_T;
struct ieee80211_channel {
    int band;
    int center_freq;
    int hw_value;
    unsigned int flags;
    int max_antenna_gain;
    int max_power;
};
typedef struct {
    UINT_8 ucRegClass;
    UINT_8 ucBand;
    UINT_8 ucChannelSpan;
    UINT_8 ucFirstChannelNum;
    UINT_8 ucNumChannels;
    BOOLEAN fgDfs;
} DOMAIN_SUBBAND_INFO, *P_DOMAIN_SUBBAND_INFO;
typedef struct {
    DOMAIN_SUBBAND_INFO rSubBand[MAX_SUBBAND_NUM];
} DOMAIN_INFO_ENTRY, *P_DOMAIN_INFO_ENTRY;

static int g_reg_warns = 0;
#define pr_warn_once(...) do { g_reg_warns++; } while (0)

#define CHAN2G(_channel, _freq, _flags) { \
    .band = NL80211_BAND_2GHZ, .center_freq = (_freq), \
    .hw_value = (_channel), .flags = (_flags), .max_antenna_gain = 0, .max_power = 30, \
}
#define CHAN5G(_channel, _flags) { \
    .band = NL80211_BAND_5GHZ, \
    .center_freq = (((_channel >= 182) && (_channel <= 196)) ? (4000 + 5 * (_channel)) : (5000 + 5 * (_channel))), \
    .hw_value = (_channel), .flags = (_flags), .max_antenna_gain = 0, .max_power = 30, \
}

__DECL_2G__
__DECL_5G__
static struct ieee80211_channel mtk_p2p_2ghz_channels[ARRAY_SIZE(mtk_2ghz_channels)];
static struct ieee80211_channel mtk_p2p_5ghz_channels[ARRAY_SIZE(mtk_5ghz_channels)];

__FN_P2P_INIT_CHS__
__FN_DUMP_IE__
__FN_WMM_DUMP__
__FN_THERMO_POWER__
__FN_PROC_UNINIT__
__FN_PROC_INIT__
__FN_PROC_REMOVE__
__FN_PROC_CREATE__
__FN_CFG_REMOVE__
__FN_CFG_CREATE__
__FN_REG_CLASS__
__FN_REG_ADD_RUNS__

/* Packaged regulatory.db rule engine */
struct reg_rule { uint32_t start_khz, end_khz, max_bw_khz, flags; };
#define FWDB_FLAG_DFS     (1U << 2)
#define FWDB_FLAG_NO_IR   (1U << 3)
#define FWDB_FLAG_AUTO_BW (1U << 4)
__REGDB_DECLS__

static void apply_regdb(struct ieee80211_channel *chs, size_t n, const struct reg_rule *rules, size_t nr) {
    for (size_t i = 0; i < n; i++) {
        uint32_t f = (uint32_t)chs[i].center_freq * 1000U;
        uint32_t lo = f - 10000U, hi = f + 10000U;
        bool ok = false;
        unsigned int cflags = 0;
        for (size_t r = 0; r < nr; r++) {
            if (lo >= rules[r].start_khz && hi <= rules[r].end_khz && rules[r].max_bw_khz >= 20000U) {
                ok = true;
                if (rules[r].flags & FWDB_FLAG_DFS) cflags |= IEEE80211_CHAN_RADAR | IEEE80211_CHAN_NO_IR;
                if (rules[r].flags & FWDB_FLAG_NO_IR) cflags |= IEEE80211_CHAN_NO_IR;
                break;
            }
        }
        chs[i].flags = ok ? cflags : IEEE80211_CHAN_DISABLED;
    }
}

static void check_country(const char *cc, const struct reg_rule *rules, size_t nr,
                          struct ieee80211_channel *c2g, size_t n2g,
                          struct ieee80211_channel *c5g, size_t n5g,
                          UINT_8 *out_act, UINT_8 *out_pas) {
    DOMAIN_INFO_ENTRY dom_act, dom_pas;
    apply_regdb(c2g, n2g, rules, nr);
    apply_regdb(c5g, n5g, rules, nr);
    memset(&dom_act, 0, sizeof(dom_act));
    memset(&dom_pas, 0, sizeof(dom_pas));
    g_reg_warns = 0;
    UINT_8 u = glRegAddRuns(c2g, n2g, BAND_2G4, FALSE, &dom_act, 0);
    u = glRegAddRuns(c5g, n5g, BAND_5G, FALSE, &dom_act, u);
    UINT_8 up = glRegAddRuns(c2g, n2g, BAND_2G4, TRUE, &dom_pas, 0);
    up = glRegAddRuns(c5g, n5g, BAND_5G, TRUE, &dom_pas, up);
    assert(g_reg_warns == 0);
    assert(u >= 1 && u <= MAX_SUBBAND_NUM);
    assert(up <= MAX_SUBBAND_NUM);
    *out_act = u;
    *out_pas = up;
    (void)cc;
}

static void reset_proc_sim(void) {
    memset(g_proc_pool, 0, sizeof(g_proc_pool));
    g_proc_live_count = 0;
    g_proc_root_live = 0;
    g_mem_alloc_fail = 0;
    g_mem_live = 0;
    g_mem_bad_free = 0;
    g_proc_create_call = 0;
    g_proc_create_fail_at = -1;
    gprProcCfgEntry = NULL;
    gprProcRoot = NULL;
    g_prGlueInfo_proc = NULL;
    gprGlueInfo = NULL;
}

int main(void) {
    /* 1. dumpMemory8IEOneLine on exact 992-byte NVRAM dump */
    UINT_8 bssid[6] = { 0, 1, 2, 3, 4, 5 };
    UINT_8 nvram[992];
    for (size_t i = 0; i < sizeof(nvram); i++) nvram[i] = (UINT_8)i;
    g_vsnprintf_warnings = 0;
    g_last_log[0] = '\0';
    dumpMemory8IEOneLine(bssid, nvram, sizeof(nvram));
    assert(g_vsnprintf_warnings == 0);
    size_t len = strlen(g_last_log);
    assert(len > 100 && len <= BUF_MSG_LENGTH);
    assert(len >= 2 && g_last_log[len - 2] == ']' && g_last_log[len - 1] == '\n');
    dumpMemory8IEOneLine(bssid, nvram, 0);
    assert(g_vsnprintf_warnings == 0 && strstr(g_last_log, "Len:0:[]\n") != NULL);
    dumpMemory8IEOneLine(bssid, nvram, 3);
    assert(g_vsnprintf_warnings == 0 && strstr(g_last_log, "Len:3:[00,01,02,]\n") != NULL);
    printf("PASS WLAN-1: dumpMemory8IEOneLine handles 992-byte NVRAM with 0 vsnprintf warnings\n");

    /* 2. wmmDumpActiveTspecs tight buffer + NULL logging path */
    ADAPTER_T ad;
    memset(&ad, 0, sizeof(ad));
    for (int t = 0; t < WMM_TSPEC_ID_NUM; t++) {
        ad.rWifiVar.rWmmInfo.arTsInfo[t].eState = QOS_TS_ACTIVE;
        ad.rWifiVar.rWmmInfo.arTsInfo[t].eAC = t % 4;
        ad.rWifiVar.rWmmInfo.arTsInfo[t].u2MediumTime = (UINT_16)(100 + t);
        ad.rWifiVar.rWmmInfo.arTsInfo[t].u4PhyRate = 54000000;
    }
    UINT_8 wmm_buf[96];
    memset(wmm_buf, 0xCC, sizeof(wmm_buf));
    g_vsnprintf_warnings = 0;
    g_dbglog_wmm_calls = 0;
    UINT_32 written = wmmDumpActiveTspecs(&ad, wmm_buf, 80);
    assert(g_vsnprintf_warnings == 0 && written < 80 && wmm_buf[written] == '\0');
    for (size_t k = 80; k < sizeof(wmm_buf); k++)
        assert(wmm_buf[k] == 0xCC);
    assert(g_dbglog_wmm_calls == 0);
    written = wmmDumpActiveTspecs(&ad, NULL, 0);
    assert(written == 0 && g_dbglog_wmm_calls == WMM_TSPEC_ID_NUM);
    printf("PASS WLAN-2: wmmDumpActiveTspecs handles tight buffer with 0 underflow/OOB\n");

    /* 3. gl_proc happy lifecycle */
    reset_proc_sim();
    GLUE_INFO_T glue = { .pProcRoot = NULL, .prAdapter = &ad };
    assert(procInitFs() == 0);
    assert(gprProcRoot != NULL && gprProcCfgEntry != NULL && g_mem_live == 1 && g_proc_live_count == 4);
    assert(procCreateFsEntry(&glue) == 0);
    assert(cfgCreateProcEntry(&glue) == 0);
    assert(g_proc_live_count == 8);
    assert(wlan_get_thermo_power() == 0);
    assert(cfgRemoveProcEntry() == 0);
    assert(procRemoveProcfs() == 0);
    assert(g_proc_live_count == 4);
    assert(wlan_get_thermo_power() == -ENODEV);
    assert(procUninitProcFs() == 0);
    assert(g_mem_bad_free == 0 && g_mem_live == 0 && g_proc_live_count == 0 && g_proc_root_live == 0);
    assert(gprProcRoot == NULL && gprProcCfgEntry == NULL && gprGlueInfo == NULL && g_prGlueInfo_proc == NULL);
    printf("PASS WLAN-3: gl_proc full lifecycle frees PHY_MEM_TYPE cleanly with 0 leaks\n");

    /* 4. gl_proc module-level failure unwind */
    reset_proc_sim();
    g_mem_alloc_fail = 1;
    assert(procInitFs() == -ENOMEM && g_mem_bad_free == 0 && g_mem_live == 0 && g_proc_root_live == 0);
    assert(procCreateFsEntry(&glue) == -ENOENT && cfgCreateProcEntry(&glue) == -ENOENT);
    assert(procRemoveProcfs() == 0 && cfgRemoveProcEntry() == 0 && procUninitProcFs() == 0);
    for (int fail_at = 1; fail_at <= 4; fail_at++) {
        reset_proc_sim();
        g_proc_create_fail_at = fail_at;
        assert(procInitFs() == -1);
        assert(g_mem_bad_free == 0 && g_mem_live == 0 && g_proc_live_count == 0 && g_proc_root_live == 0);
        assert(gprProcRoot == NULL && gprProcCfgEntry == NULL);
    }
    printf("PASS WLAN-4: gl_proc module-level partial-init failures unwind cleanly\n");

    /* 5. Per-interface procCreateFsEntry() partial failure (fail at wlanThermo, cmdDbg, setCAM)
     *    + cfgCreateProcEntry() failure -> 0 leftover entries, cleared pointers, safe thermo handler,
     *    and clean successful retry on second power-on! */
    for (int iface_fail = 1; iface_fail <= 3; iface_fail++) {
        reset_proc_sim();
        assert(procInitFs() == 0 && g_proc_live_count == 4);
        g_proc_create_call = 0;
        g_proc_create_fail_at = iface_fail;
        glue.pProcRoot = NULL;
        assert(procCreateFsEntry(&glue) == -1);
        /* Every partially created per-interface entry MUST be removed and pointers cleared */
        assert(g_proc_live_count == 4);
        assert(!proc_entry_exists(PROC_WLAN_THERMO));
        assert(!proc_entry_exists(PROC_CMD_DEBUG_NAME));
        assert(!proc_entry_exists(PROC_SET_CAM));
        assert(g_prGlueInfo_proc == NULL && glue.pProcRoot == NULL);
        assert(wlan_get_thermo_power() == -ENODEV);
        /* Idempotent second procRemoveProcfs() (as in wlanProbe PROC_INIT_FAIL) */
        assert(procRemoveProcfs() == 0 && g_proc_live_count == 4);
        /* Second power-on retry succeeds cleanly without duplicate-entry collision */
        g_proc_create_call = 0;
        g_proc_create_fail_at = -1;
        assert(procCreateFsEntry(&glue) == 0 && g_proc_live_count == 7);
        assert(cfgCreateProcEntry(&glue) == 0 && g_proc_live_count == 8);
        assert(wlan_get_thermo_power() == 0);
        assert(cfgRemoveProcEntry() == 0 && procRemoveProcfs() == 0 && procUninitProcFs() == 0);
        assert(g_mem_bad_free == 0 && g_mem_live == 0 && g_proc_live_count == 0 && g_proc_root_live == 0);
    }
    /* cfgCreateProcEntry() failure unwinds gprGlueInfo/pProcRoot and retries cleanly */
    reset_proc_sim();
    assert(procInitFs() == 0 && procCreateFsEntry(&glue) == 0 && g_proc_live_count == 7);
    g_proc_create_call = 0;
    g_proc_create_fail_at = 1;
    assert(cfgCreateProcEntry(&glue) == -1);
    assert(gprGlueInfo == NULL && glue.pProcRoot == NULL && !proc_entry_exists(PROC_CFG_NAME));
    assert(procRemoveProcfs() == 0 && g_proc_live_count == 4 && g_prGlueInfo_proc == NULL);
    g_proc_create_call = 0;
    g_proc_create_fail_at = -1;
    assert(procCreateFsEntry(&glue) == 0 && cfgCreateProcEntry(&glue) == 0 && g_proc_live_count == 8);
    assert(cfgRemoveProcEntry() == 0 && procRemoveProcfs() == 0 && procUninitProcFs() == 0);
    assert(g_mem_bad_free == 0 && g_mem_live == 0 && g_proc_live_count == 0);
    printf("PASS WLAN-5: per-interface procCreateFsEntry/cfgCreateProcEntry partial failures unwind cleanly and retry succeeds\n");

    /* 6. STA + P2P 5 GHz channel table sanity: no 6 GHz (200..216), no 4.9 GHz (184..196), no legacy JP (34..46) */
    glP2pInitChannelTables();
    assert(ARRAY_SIZE(mtk_5ghz_channels) == ARRAY_SIZE(mtk_p2p_5ghz_channels));
    for (size_t i = 0; i < ARRAY_SIZE(mtk_5ghz_channels); i++) {
        int ch = mtk_5ghz_channels[i].hw_value;
        int freq = mtk_5ghz_channels[i].center_freq;
        assert(ch >= 36 && ch <= 173 && freq >= 5180 && freq <= 5865);
        assert(ch != 34 && ch != 38 && ch != 42 && ch != 46);
        assert(mtk_p2p_5ghz_channels[i].hw_value == ch && mtk_p2p_5ghz_channels[i].center_freq == freq);
    }
    printf("PASS WLAN-6: STA and P2P 5 GHz tables match (%zu channels, 36..173 only, 0 unsupported 6 GHz/4.9 GHz/legacy entries)\n",
           ARRAY_SIZE(mtk_5ghz_channels));

    /* 7. Packaged regulatory.db rules (DE, US, 00, GB, JP, CA — including 6 GHz rules) through production glRegAddRuns()
     *    on BOTH STA and P2P tables -> 0 warnings on every country! */
    UINT_8 act, pas;
    check_country("DE", g_rules_DE, ARRAY_SIZE(g_rules_DE), mtk_2ghz_channels, ARRAY_SIZE(mtk_2ghz_channels), mtk_5ghz_channels, ARRAY_SIZE(mtk_5ghz_channels), &act, &pas);
    printf("PASS WLAN-7a: STA DE packaged regdb -> active=%u passive=%u warnings=0\n", act, pas);
    check_country("DE", g_rules_DE, ARRAY_SIZE(g_rules_DE), mtk_p2p_2ghz_channels, ARRAY_SIZE(mtk_p2p_2ghz_channels), mtk_p2p_5ghz_channels, ARRAY_SIZE(mtk_p2p_5ghz_channels), &act, &pas);
    check_country("US", g_rules_US, ARRAY_SIZE(g_rules_US), mtk_2ghz_channels, ARRAY_SIZE(mtk_2ghz_channels), mtk_5ghz_channels, ARRAY_SIZE(mtk_5ghz_channels), &act, &pas);
    printf("PASS WLAN-7b: STA US packaged regdb -> active=%u passive=%u warnings=0\n", act, pas);
    check_country("US", g_rules_US, ARRAY_SIZE(g_rules_US), mtk_p2p_2ghz_channels, ARRAY_SIZE(mtk_p2p_2ghz_channels), mtk_p2p_5ghz_channels, ARRAY_SIZE(mtk_p2p_5ghz_channels), &act, &pas);
    check_country("00", g_rules_00, ARRAY_SIZE(g_rules_00), mtk_2ghz_channels, ARRAY_SIZE(mtk_2ghz_channels), mtk_5ghz_channels, ARRAY_SIZE(mtk_5ghz_channels), &act, &pas);
    printf("PASS WLAN-7c: STA 00 packaged regdb -> active=%u passive=%u warnings=0\n", act, pas);
    check_country("GB", g_rules_GB, ARRAY_SIZE(g_rules_GB), mtk_2ghz_channels, ARRAY_SIZE(mtk_2ghz_channels), mtk_5ghz_channels, ARRAY_SIZE(mtk_5ghz_channels), &act, &pas);
    check_country("JP", g_rules_JP, ARRAY_SIZE(g_rules_JP), mtk_2ghz_channels, ARRAY_SIZE(mtk_2ghz_channels), mtk_5ghz_channels, ARRAY_SIZE(mtk_5ghz_channels), &act, &pas);
    check_country("CA", g_rules_CA, ARRAY_SIZE(g_rules_CA), mtk_2ghz_channels, ARRAY_SIZE(mtk_2ghz_channels), mtk_5ghz_channels, ARRAY_SIZE(mtk_5ghz_channels), &act, &pas);
    printf("PASS WLAN-7d: P2P DE/US + STA GB/JP/CA packaged regdb -> 0 warnings\n");

    printf("ALL 11 WLAN_DRV_GEN2 REGRESSION CHECKS PASSED (regdb source: __REGDB_SRC__)\n");
    return 0;
}
"""

code = (
    HARNESS.replace("__DECL_2G__", decl_2g)
    .replace("__DECL_5G__", decl_5g)
    .replace("__FN_P2P_INIT_CHS__", fn_p2p_init_chs)
    .replace("__FN_DUMP_IE__", fn_dump_ie)
    .replace("__FN_WMM_DUMP__", fn_wmm_dump)
    .replace("__FN_THERMO_POWER__", fn_thermo_power)
    .replace("__FN_PROC_UNINIT__", fn_proc_uninit)
    .replace("__FN_PROC_INIT__", fn_proc_init)
    .replace("__FN_PROC_REMOVE__", fn_proc_remove)
    .replace("__FN_PROC_CREATE__", fn_proc_create)
    .replace("__FN_CFG_REMOVE__", fn_cfg_remove)
    .replace("__FN_CFG_CREATE__", fn_cfg_create)
    .replace("__FN_REG_CLASS__", fn_reg_class)
    .replace("__FN_REG_ADD_RUNS__", fn_reg_add_runs)
    .replace("__REGDB_DECLS__", REGDB_DECLS)
    .replace("__REGDB_SRC__", regdb_src)
)

with tempfile.TemporaryDirectory() as td:
    src = pathlib.Path(td) / "wlan_reg.c"
    exe = pathlib.Path(td) / "wlan_reg"
    src.write_text(code)
    subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-parameter", "-o", str(exe), str(src)], check=True)
    res = subprocess.run([str(exe)], text=True, capture_output=True)
    print(res.stdout, end="")
    if res.stderr:
        print(res.stderr, file=sys.stderr, end="")
    sys.exit(res.returncode)
