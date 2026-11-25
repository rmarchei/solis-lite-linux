#!/usr/bin/env python3
"""
Host-side offline regression test for wifi7 PSM / WMT power-save / BTIF deep-idle
failure paths. Extracts the exact functions verbatim from:
  - drivers/misc/mediatek/connectivity/wmt/common_main/core/wmt_core.c: opfunc_pwr_sv
  - drivers/misc/mediatek/connectivity/wmt/common_main/core/wmt_lib.c:
      wmt_lib_ps_action, wmt_lib_ps_do_sleep, wmt_lib_ps_do_wakeup,
      wmt_lib_ps_do_host_awake, wmt_lib_ps_handler
  - drivers/misc/mediatek/connectivity/wmt/common_main/core/psm_core.c:
      _stp_psm_is_redundant_active_op, _stp_psm_get_state, _stp_psm_set_state,
      _stp_psm_wait_wmt_event_wq, _stp_psm_notify_stp_seq, _stp_psm_notify_stp,
      _stp_psm_notify_wmt
  - drivers/misc/mediatek/btif/common/mtk_btif.c: _btif_exit_dpidle_from_dpidle
compiles them with host gcc under a minimal mock harness, and verifies every failure
path leaves queued traffic blocked, clocks/wake_locks balanced, coredump transport awake,
abandoned sleeps recoverable without stale/zero-seq poisoning, and failed wakes retryable.
"""
import pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent / "src/linux-7.3.6/drivers/misc/mediatek"
WMT_CORE = ROOT / "connectivity/wmt/common_main/core/wmt_core.c"
WMT_LIB = ROOT / "connectivity/wmt/common_main/core/wmt_lib.c"
PSM_CORE = ROOT / "connectivity/wmt/common_main/core/psm_core.c"
STP_CORE = ROOT / "connectivity/wmt/common_main/core/stp_core.c"
MTK_BTIF = ROOT / "btif/common/mtk_btif.c"


def extract_func(path: pathlib.Path, sig_re: str) -> str:
    txt = path.read_text()
    m = re.search(sig_re + r"\s*\{", txt, re.M)
    assert m, f"Could not find {sig_re} in {path}"
    i = txt.index("{", m.start())
    depth = 0
    in_str = None
    in_line_comment = False
    in_block_comment = False
    j = i
    while j < len(txt):
        c = txt[j]
        nxt = txt[j + 1] if j + 1 < len(txt) else ""
        if in_line_comment:
            if c == "\n":
                in_line_comment = False
        elif in_block_comment:
            if c == "*" and nxt == "/":
                in_block_comment = False
                j += 1
        elif in_str:
            if c == "\\":
                j += 1
            elif c == in_str:
                in_str = None
        else:
            if c == "/" and nxt == "/":
                in_line_comment = True
                j += 1
            elif c == "/" and nxt == "*":
                in_block_comment = True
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
    raise RuntimeError(f"Unmatched brace in {path} for {sig_re}")


fn_pwr_sv = extract_func(WMT_CORE, r"^static INT32 opfunc_pwr_sv\(P_WMT_OP pWmtOp\)")
fn_ps_action = extract_func(WMT_LIB, r"^static MTK_WCN_BOOL wmt_lib_ps_action\(MTKSTP_PSM_ACTION_T action, UINT32 seq\)")
fn_ps_do_sleep = extract_func(WMT_LIB, r"^static MTK_WCN_BOOL wmt_lib_ps_do_sleep\(UINT32 seq\)")
fn_ps_do_wakeup = extract_func(WMT_LIB, r"^static MTK_WCN_BOOL wmt_lib_ps_do_wakeup\(UINT32 seq\)")
fn_ps_do_host = extract_func(WMT_LIB, r"^static MTK_WCN_BOOL wmt_lib_ps_do_host_awake\(UINT32 seq\)")
fn_ps_handler = extract_func(WMT_LIB, r"^static INT32 wmt_lib_ps_handler\(MTKSTP_PSM_ACTION_T action\)")
fn_redundant = extract_func(PSM_CORE, r"^static INT32 _stp_psm_is_redundant_active_op\(P_OSAL_OP pOp, P_OSAL_OP_Q pOpQ\)")
fn_get_state = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_get_state\(MTKSTP_PSM_T \*stp_psm\)")
fn_set_state = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_set_state\(MTKSTP_PSM_T \*stp_psm, const MTKSTP_PSM_STATE_T state\)")
fn_block_traffic = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_is_to_block_traffic\(MTKSTP_PSM_T \*stp_psm\)")
fn_hold_data = extract_func(PSM_CORE, r"^INT32\s*\n_stp_psm_hold_data\(MTKSTP_PSM_T \*stp_psm, const PUINT8 buffer, const UINT32 len, const UINT8 type\)")
fn_release_data = extract_func(PSM_CORE, r"^INT32 _stp_psm_release_data\(MTKSTP_PSM_T \*stp_psm\)")
fn_enter_hw = extract_func(PSM_CORE, r"^static INT32 _stp_psm_enter_deep_idle_hw\(VOID\)")
fn_exit_hw = extract_func(PSM_CORE, r"^static INT32 _stp_psm_exit_deep_idle_hw\(VOID\)")
fn_wake_unlock_safe = extract_func(PSM_CORE, r"^static VOID _stp_psm_wake_unlock_safe\(MTKSTP_PSM_T \*stp_psm\)")
fn_coredump_notify_pub = extract_func(PSM_CORE, r"^INT32 stp_psm_coredump_notify_publish\(MTKSTP_PSM_T \*stp_psm, UINT32 value,\s*\n\s*VOID \(\*publish_cb\)\(UINT32\)\)")
fn_coredump_notify = extract_func(PSM_CORE, r"^INT32 stp_psm_coredump_notify\(MTKSTP_PSM_T \*stp_psm, UINT32 value\)")
fn_fault_notify = extract_func(PSM_CORE, r"^INT32 stp_psm_transport_fault_notify\(MTKSTP_PSM_T \*stp_psm\)")
fn_psm_init = extract_func(PSM_CORE, r"^MTKSTP_PSM_T \*stp_psm_init\(VOID\)")
fn_psm_reset = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_reset\(MTKSTP_PSM_T \*stp_psm\)")
fn_publish_coredump = extract_func(STP_CORE, r"^static VOID stp_publish_coredump_flag\(UINT32 value\)")
fn_coredump_ctrl = extract_func(STP_CORE, r"^INT32 mtk_wcn_stp_coredump_start_ctrl\(UINT32 value\)")
fn_do_tx_timeout = extract_func(STP_CORE, r"^VOID stp_do_tx_timeout\(VOID\)")
fn_trace32_dump = extract_func(STP_CORE, r"^static VOID stp_trace32_dump\(VOID\)")
fn_parser_full = extract_func(STP_CORE, r"^static INT32 stp_parser_data_in_full_mode\(UINT32 length, UINT8 \*p_data\)")
fn_wait = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_wait_wmt_event_wq\(MTKSTP_PSM_T \*stp_psm, UINT32 req_reset_gen\)")
fn_put_act_op_wait = extract_func(WMT_LIB, r"^static INT32 wmt_lib_put_act_op_wait\(P_OSAL_OP pOp\)")
fn_notify_stp_seq = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_notify_stp_seq\(MTKSTP_PSM_T \*stp_psm, const MTKSTP_PSM_ACTION_T action, UINT32 seq\)")
fn_notify_stp = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_notify_stp\(MTKSTP_PSM_T \*stp_psm, const MTKSTP_PSM_ACTION_T action\)")
fn_notify_wmt = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_notify_wmt\(MTKSTP_PSM_T \*stp_psm, const MTKSTP_PSM_ACTION_T action\)")
fn_btif_exit = extract_func(MTK_BTIF, r"^int _btif_exit_dpidle_from_dpidle\(p_mtk_btif p_btif\)")

HARNESS = r"""
#include <assert.h>
#include <errno.h>
#ifndef ERESTARTSYS
#define ERESTARTSYS 512
#endif
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int32_t INT32;
typedef long LONG;
typedef uint32_t UINT32;
typedef uint16_t UINT16;
typedef uint8_t UINT8;
typedef unsigned long ULONG;
typedef size_t SIZE_T;
typedef void VOID;
typedef void *PVOID;
typedef uint8_t *PUINT8;
typedef uint32_t *PUINT32;
typedef int MTK_WCN_BOOL;
#define MTK_WCN_BOOL_FALSE 0
#define MTK_WCN_BOOL_TRUE  1

#define STP_PSM_OPERATION_SUCCESS 0
#define STP_PSM_OPERATION_FAIL    (-1)

typedef enum { ACT = 0, ACT_INACT, INACT, INACT_ACT, STP_PSM_MAX_STATE } MTKSTP_PSM_STATE_T;
typedef enum { SLEEP = 0, HOST_AWAKE, WAKEUP, EIRQ, ROLL_BACK, STP_PSM_MAX_ACTION } MTKSTP_PSM_ACTION_T;
typedef enum { COMBO_IF_UART = 0, COMBO_IF_MSDC = 1, COMBO_IF_BTIF = 2 } COMBO_IF;
typedef enum {
    STP_OPID_PSM_SLEEP = 0,
    STP_OPID_PSM_WAKEUP,
    STP_OPID_PSM_HOST_AWAKE,
    STP_OPID_PSM_EXIT,
    STP_OPID_PSM_NUM,
    STP_OPID_PSM_INALID = STP_OPID_PSM_NUM,
} ENUM_STP_OPID_T;

static const char *g_psm_state[] = {"ACT", "ACT_INACT", "INACT", "INACT_ACT"};
static const char *g_psm_action[] = {"SLEEP", "HOST_AWAKE", "WAKEUP", "EIRQ", "ROLL_BACK"};

#define STP_PSM_WMT_EVENT_SLEEP_EN          0
#define STP_PSM_WMT_EVENT_WAKEUP_EN         1
#define STP_PSM_BLOCK_DATA_EN               2
#define STP_PSM_WMT_EVENT_DISABLE_MONITOR   3
#define STP_PSM_WMT_EVENT_ROLL_BACK_EN      4
#define STP_PSM_RESET_EN                    5

#define WMT_CHIP_TYPE_SOC 1
#define STP_UART_IF_TX 0
#define STP_SDIO_IF_TX 1
#define WMT_TASK_INDX 4
#define WMTDRV_TYPE_WMT 0
#define WMT_CTRL_EVT_PARSER 1
#define WMT_CTRL_SOC_WAKEUP_CONSYS 2
#define WMT_OPID_PWR_SV 7
#define PIN_BGF_EINT 0
#define PIN_STA_EINT_EN 1
#define PIN_STA_EINT_DIS 0
#define OWN_SET 1
#define OWN_CLR 0
#define PKT_DIR_TX 0
#define CFG_WMT_DUMP_INT_STATUS 0

#define STP_OP_BUF_SIZE 16
#define STP_PSM_FIFO_SIZE 4096
#define STP_PSM_TX_SIZE 2048
#define STP_PSM_PACKET_SIZE_MAX 2000
#define RB_SIZE(prb) ((prb)->size)
#define RB_MASK(prb) (RB_SIZE(prb) - 1)
#define RB_EMPTY(prb) ((prb)->read == (prb)->write)
#define RB_COUNT(prb) ((prb)->write - (prb)->read)
#define RB_FULL(prb) (RB_COUNT(prb) >= RB_SIZE(prb))
#define RB_INIT(prb, sz) do { (prb)->read = 0; (prb)->write = 0; (prb)->size = (sz); } while (0)
#define RB_PUT(prb, val) do { if (!RB_FULL(prb)) { (prb)->queue[(prb)->write & RB_MASK(prb)] = (val); (prb)->write++; } } while (0)
#define RB_GET(prb, val) do { if (!RB_EMPTY(prb)) { (val) = (prb)->queue[(prb)->read & RB_MASK(prb)]; (prb)->read++; } else { (val) = NULL; } } while (0)

#define smp_mb() __sync_synchronize()

typedef struct { unsigned long data; } OSAL_BIT_OP_VAR;
typedef struct { int dummy; } OSAL_SLEEPABLE_LOCK;
typedef struct { int dummy; } OSAL_UNSLEEPABLE_LOCK;
typedef struct {
    UINT8 buf[STP_PSM_FIFO_SIZE];
    UINT32 head;
    UINT32 tail;
    UINT32 len;
} OSAL_FIFO;
typedef struct {
    void *pThread;
    PVOID pThreadData;
    PVOID pThreadFunc;
    char threadName[32];
} OSAL_THREAD, *P_OSAL_THREAD;
struct work_struct { int dummy; };
#define INIT_WORK(w, fn) do { (void)(w); (void)(fn); } while (0)
struct mutex { pthread_mutex_t m; };
static inline void mutex_init(struct mutex *l) { pthread_mutex_init(&l->m, NULL); }
static inline void mutex_destroy(struct mutex *l) { pthread_mutex_destroy(&l->m); }
static inline void mutex_lock(struct mutex *l) { pthread_mutex_lock(&l->m); }
static inline void mutex_unlock(struct mutex *l) { pthread_mutex_unlock(&l->m); }
typedef struct { int dummy; } spinlock_t;
static inline void spin_lock(spinlock_t *l) { (void)l; }
static inline void spin_unlock(spinlock_t *l) { (void)l; }
struct completion { int dummy; };
static inline void wait_for_completion(struct completion *c) { (void)c; }
typedef struct { int count; char name[16]; int init_flag; } OSAL_WAKE_LOCK;
typedef struct { UINT32 timeoutValue; } OSAL_EVENT;
typedef struct { UINT32 timeoutValue; struct completion comp; int signaled; } OSAL_SIGNAL, *P_OSAL_SIGNAL;
typedef struct {
    UINT32 opId;
    ULONG au4OpData[4];
} OSAL_OP_DAT, WMT_OP, *P_WMT_OP;
typedef struct {
    OSAL_OP_DAT op;
    OSAL_SIGNAL signal;
    INT32 result;
    UINT32 owner;
} OSAL_OP, *P_OSAL_OP;
typedef struct {
    UINT32 read;
    UINT32 write;
    UINT32 size;
    P_OSAL_OP queue[STP_OP_BUF_SIZE];
} OSAL_OP_Q, *P_OSAL_OP_Q;

typedef struct {
    OSAL_OP_Q rFreeOpQ;
    OSAL_OP_Q rActiveOpQ;
    OSAL_OP arQue[STP_OP_BUF_SIZE];
    UINT32 last_active_opId;
    UINT32 wait_seq;
    UINT32 pending_seq;
    UINT32 reset_gen;
    MTKSTP_PSM_STATE_T work_state;
    OSAL_BIT_OP_VAR flag;
    OSAL_SLEEPABLE_LOCK user_lock;
    OSAL_SLEEPABLE_LOCK hold_fifo_spinlock_global;
    OSAL_SLEEPABLE_LOCK stp_psm_lock;
    OSAL_FIFO hold_fifo;
    UINT8 out_buf[STP_PSM_TX_SIZE];
    OSAL_UNSLEEPABLE_LOCK wq_spinlock;
    struct mutex dpidle_lock;
    struct work_struct fault_work;
    MTK_WCN_BOOL host_in_dpidle;
    MTK_WCN_BOOL coredump_wake_held;
    MTK_WCN_BOOL coredump_block_owned;
    MTK_WCN_BOOL fault_dpidle_restored;
    MTK_WCN_BOOL fault_dpidle_restore_failed;
    OSAL_WAKE_LOCK wake_lock;
    OSAL_EVENT wait_wmt_q;
    OSAL_EVENT STPd_event;
    OSAL_THREAD PSMd;
    INT32 idle_time_to_sleep;
    INT32 (*wmt_notify)(MTKSTP_PSM_ACTION_T action);
    INT32 (*stp_tx_cb)(PUINT8 buffer, UINT32 length, UINT8 type);
    MTK_WCN_BOOL (*is_wmt_quick_ps_support)(VOID);
} MTKSTP_PSM_T;

/* STP parser / trace32 mock context for verbatim stp_parser_data_in_full_mode + stp_trace32_dump */
#define STP_TASK_INDX 5
#define INFO_TASK_INDX 6
#define MTKSTP_MAX_TASK_NUM 8
#define MTKSTP_BUFFER_SIZE 4096
#define PARSER_CORE_DUMP_NUM 60
#define CORE_DUMP_NUM 5
#define STP_DBG_FW_LOG 1
typedef enum {
    MTKSTP_SYNC = 0, MTKSTP_NAK, MTKSTP_LENGTH, MTKSTP_CHECKSUM,
    MTKSTP_DATA, MTKSTP_CRC1, MTKSTP_CRC2, MTKSTP_FW_MSG,
    MTKSTP_RESYNC1, MTKSTP_RESYNC2, MTKSTP_RESYNC3, MTKSTP_RESYNC4
} MTKSTP_PARSER_STATE;
typedef struct {
    MTKSTP_PARSER_STATE state;
    UINT8 seq;
    UINT8 ack;
    UINT8 nak;
    UINT8 type;
    UINT32 length;
    UINT16 crc;
} STP_PARSER_MOCK;
typedef struct {
    UINT8 rx_resync;
    UINT8 rx_resync_seq;
    UINT8 rxack;
    UINT8 txack;
    UINT8 txseq;
    UINT8 winspace;
    UINT32 retry_times;
} STP_SEQ_MOCK;
typedef struct { int active; } OSAL_TIMER_MOCK;
typedef struct {
    _Atomic UINT32 f_coredump;
    MTKSTP_PSM_T *psm;
    void *btm;
    int en_ready;
    int en_dbg;
    int en_rst;
    int inband_rst_set;
    int wmt_last_close;
    UINT32 assert_info_cnt;
    UINT32 rx_counter;
    UINT8 rx_buf[MTKSTP_BUFFER_SIZE];
    STP_PARSER_MOCK parser;
    STP_SEQ_MOCK sequence;
    OSAL_TIMER_MOCK tx_timer;
} STP_CORE_CTX_MOCK;
static STP_CORE_CTX_MOCK stp_core_ctx;
static MTKSTP_PARSER_STATE prev_state = MTKSTP_SYNC;
static int fgEnableNak = 0;
static int chip_reset_only = 0;
static void *g_mtkstp_dbg = NULL;
#define STP_FW_COREDUMP_FLAG(x) atomic_load(&(x).f_coredump)
#define STP_SET_FW_COREDUMP_FLAG(x, v) atomic_store(&(x).f_coredump, (v))
#define STP_PSM_CORE(x) ((x).psm)
#define STP_BTM_CORE(x) ((x).btm)
#define STP_IS_READY(x) ((x).en_ready)
#define STP_SET_READY(x, v) ((x).en_ready = (v))
#define STP_IS_ENABLE_DBG(x) ((x).en_dbg)
#define STP_IS_ENABLE_RST(x) ((x).en_rst)
#define STP_WMT_LAST_CLOSE(x) ((x).wmt_last_close)
#define STP_INFO_FUNC(...) do {} while (0)
#define STP_DBG_FUNC(...)  do {} while (0)
#define STP_WARN_FUNC(...) do {} while (0)
#define STP_ERR_FUNC(...)  do {} while (0)
#define STP_TRACE_FUNC(...) do {} while (0)
#define STP_DUMP_PACKET_HEAD(...) do {} while (0)

/* WMT_OP gate mocks for verbatim wmt_lib_put_act_op_wait */
#define WMT_OPID_HW_RST 10
#define WMT_OPID_SW_RST 11
#define WMT_OPID_GPIO_STATE 12
#define WMT_OPID_FUNC_OFF 13
#define WMT_OP_OWN_FREE 0
#define WMT_OP_OWN_QUEUED 1
#define WMT_OP_OWN_RUNNING 2
#define WMT_OP_OWN_DONE 3
#define WMT_OP_OWN_ABANDONED 4
#define WMT_STAT_RST_ON 0
typedef struct {
    OSAL_OP_Q rFreeOpQ;
    OSAL_OP_Q rActiveOpQ;
    OSAL_EVENT rWmtdWq;
    OSAL_THREAD thread;
    OSAL_BIT_OP_VAR state;
} DEV_WMT, *P_DEV_WMT;
static DEV_WMT gDevWmt;
static spinlock_t wmt_op_own_lock;
static bool wmt_rst_abandoned = false;
static bool wmt_lib_closing = false;
#define READ_ONCE(x) (x)

/* Mock counters & controls */
static int g_mock_wait_ret = 1;
static int g_mock_enter_dpidle_ret = 0;
static int g_mock_enter_dpidle_calls = 0;
static int g_mock_exit_dpidle_ret = 0;
static int g_mock_exit_dpidle_calls = 0;
static int g_mock_coredump_on_enter_dpidle = 0;
static int g_mock_coredump_on_wait = 0;
static int g_mock_coredump_after_final_read = 0;
static int g_mock_coredump_get_calls = 0;
static int g_mock_rx_thread_spawned = 0;
static pthread_t g_mock_rx_thread;
static _Atomic int g_mock_rx_flag_published = 0;
static int g_mock_reset_after_sleep_en_clear = 0;
static int g_mock_reset_on_enter_dpidle = 0;
static int g_mock_reset_on_next_wq_lock = 0;
static int g_mock_coredump_before_release_lock = 0;
static int g_mock_no_winspace_then_coredump = 0;
static int g_mock_force_flag_in_send = 0;
static int g_mock_spawn_coredump_in_send = 0;
static int g_mock_send_coredump_spawned = 0;
static pthread_t g_mock_send_coredump_thread;
static _Atomic int g_mock_send_coredump_entered = 0;
static int g_mock_tx_while_coredump_set = 0;
static int g_mock_stp_no_ps_calls = 0;
static int g_mock_stp_ctx_lock_ret = 0;
static int g_mock_resync_tx_calls = 0;
static int g_mock_resend_tx_calls = 0;
static int g_mock_transport_fault = 0;
static int g_mock_btif_diag_calls = 0;
static int g_mock_fault_in_diag = 0;
static int g_mock_close_in_diag = 0;
static int g_mock_close_in_resend = 0;
static int g_mock_close_on_ctx_unlock = 0;
static int g_mock_cpupcr_calls = 0;
static int g_mock_btm_dump_calls = 0;
static int g_mock_fault_in_resync = 0;
static int g_mock_fault_in_sleep_wait = 0;
static int g_mock_fault_in_enter_dpidle = 0;
static int g_mock_fault_after_final_read = 0;
static int g_mock_fault_thread_spawned = 0;
static pthread_t g_mock_fault_thread;
static _Atomic int g_mock_fault_published = 0;
static INT32 stp_psm_transport_fault_notify(MTKSTP_PSM_T *stp_psm);
static int g_mock_timer_start_calls = 0;
static int g_mock_timer_stop_calls = 0;
static UINT32 mtkstp_tx_timeout = 100;
#define MTKSTP_RETRY_LIMIT 10
#define MTKSTP_WINSIZE 7
#define STP_RETRY_OPTIMIZE 0
#define BTIF_DUMP_BTIF_IRQ 0
#define STP_POLL_CPUPCR_NUM 5
#define STP_POLL_CPUPCR_DELAY 10
#define INDEX_INC(idx) ((idx) = ((idx) + 1) & 0x7)
static void stp_dbg_poll_cpupcr(UINT32 n, UINT32 d, UINT32 m) { (void)n; (void)d; (void)m; g_mock_cpupcr_calls++; }
static struct mutex g_mock_stp_ctx_mtx;
static INT32 stp_ctx_lock(STP_CORE_CTX_MOCK *p) {
    (void)p;
    if (g_mock_stp_ctx_lock_ret)
        return g_mock_stp_ctx_lock_ret;
    mutex_lock(&g_mock_stp_ctx_mtx);
    return 0;
}
static INT32 stp_ctx_unlock(STP_CORE_CTX_MOCK *p) {
    (void)p;
    mutex_unlock(&g_mock_stp_ctx_mtx);
    if (g_mock_close_on_ctx_unlock) {
        g_mock_close_on_ctx_unlock = 0;
        stp_core_ctx.wmt_last_close = 1;
    }
    return 0;
}
static void stp_ctx_lock_uninterruptible(STP_CORE_CTX_MOCK *p) { (void)p; mutex_lock(&g_mock_stp_ctx_mtx); }
static void stp_ctx_unlock_uninterruptible(STP_CORE_CTX_MOCK *p) { (void)p; mutex_unlock(&g_mock_stp_ctx_mtx); }
static void osal_dump_thread_state(const char *n) { (void)n; }
static void mtk_wcn_consys_stp_btif_logger_ctrl(int f) {
    (void)f;
    g_mock_btif_diag_calls++;
    if (g_mock_fault_in_diag) {
        g_mock_fault_in_diag = 0;
        g_mock_transport_fault = 1;
    }
    if (g_mock_close_in_diag) {
        g_mock_close_in_diag = 0;
        stp_core_ctx.wmt_last_close = 1;
    }
}
static void osal_timer_stop(OSAL_TIMER_MOCK *t) { t->active = 0; g_mock_timer_stop_calls++; }
static void osal_timer_start(OSAL_TIMER_MOCK *t, UINT32 ms) { (void)ms; t->active = 1; g_mock_timer_start_calls++; }
static void stp_dump_tx_queue(UINT32 seq) { (void)seq; }
static void stp_send_tx_queue(UINT32 seq) {
    (void)seq;
    g_mock_resend_tx_calls++;
    if (g_mock_close_in_resend) {
        g_mock_close_in_resend = 0;
        stp_core_ctx.wmt_last_close = 1;
    }
}
static void stp_notify_btm_dump(void *b) { (void)b; g_mock_btm_dump_calls++; }
static void stp_psm_disable(MTKSTP_PSM_T *p) { (void)p; }
static INT32 mtk_wcn_stp_wmt_evt_err_trg_assert(void) { return 0; }
static INT32 mock_sys_if_tx(const PUINT8 buf, const UINT32 len, PUINT32 written) {
    (void)buf;
    g_mock_resync_tx_calls++;
    *written = len;
    return 0;
}
static INT32 (*sys_if_tx)(const PUINT8, const UINT32, PUINT32) = mock_sys_if_tx;
static int g_mock_reset_thread_spawned = 0;
static pthread_t g_mock_reset_thread;
static int g_mock_reset_ret = -999;
static int g_mock_rst_wq_calls = 0;
static int g_mock_dmp_wq_calls = 0;
static int g_mock_fwlog_pkts = 0;
static int g_mock_wmt_put_op_calls = 0;
static INT32 mtk_wcn_stp_coredump_start_ctrl(UINT32 value);
static inline INT32 _stp_psm_reset(MTKSTP_PSM_T *stp_psm);
static void *rx_coredump_thread(void *arg) {
    (void)arg;
    atomic_store(&g_mock_rx_flag_published, 1);
    mtk_wcn_stp_coredump_start_ctrl(1);
    return NULL;
}
static void *send_coredump_thread(void *arg) {
    (void)arg;
    atomic_store(&g_mock_send_coredump_entered, 1);
    mtk_wcn_stp_coredump_start_ctrl(1);
    return NULL;
}
static void *psm_reset_thread(void *arg) {
    g_mock_reset_ret = _stp_psm_reset((MTKSTP_PSM_T *)arg);
    return NULL;
}
static void *fault_notify_thread(void *arg) {
    g_mock_transport_fault = 1;
    atomic_store(&g_mock_fault_published, 1);
    stp_psm_transport_fault_notify((MTKSTP_PSM_T *)arg);
    return NULL;
}
static int g_mock_release_count = 0;
static int g_mock_monitor_started = 0;
static int g_mock_monitor_stopped = 0;
static int g_mock_wmt_notify_calls = 0;
static int g_mock_assert_calls = 0;
static int g_mock_tx_ret = 0;
static int g_mock_tx_calls = 0;
static int g_mock_rx_ret = 0;
static UINT8 g_mock_rx_buf[16];
static UINT32 g_mock_rx_len = 0;
static int g_mock_ctrl_wakeup_ret = 0;
static int g_mock_evt_parser_ret = 0;
static int g_mock_last_cb_action = -1;
static int g_mock_coredump = 0;
static int g_mock_stp_ready = 1;
static int g_mock_wmt_queued_ops = 0;
static OSAL_OP g_mock_wmt_op_slot;
static OSAL_OP g_mock_last_queued_op;
static MTKSTP_PSM_T *g_active_psm = NULL;
static MTKSTP_PSM_T *stp_psm = NULL;
static INT32 (*sdio_own_ctrl)(int) = NULL;

static const UINT8 WMT_SLEEP_CMD[]      = { 0x01, 0x03, 0x01, 0x00, 0x01 };
static const UINT8 WMT_SLEEP_EVT[]      = { 0x02, 0x03, 0x02, 0x00, 0x00, 0x01 };
static const UINT8 WMT_HOST_AWAKE_CMD[] = { 0x01, 0x03, 0x01, 0x00, 0x02 };
static const UINT8 WMT_HOST_AWAKE_EVT[] = { 0x02, 0x03, 0x02, 0x00, 0x00, 0x02 };
static const UINT8 WMT_WAKEUP_CMD[]     = { 0xFF };
static const UINT8 WMT_WAKEUP_EVT[]     = { 0x02, 0x03, 0x02, 0x00, 0x00, 0x03 };

#define STP_PSM_DBG_FUNC(...)  do {} while (0)
#define STP_PSM_INFO_FUNC(...) do {} while (0)
#define STP_PSM_WARN_FUNC(...) do {} while (0)
#define STP_PSM_ERR_FUNC(...)  do {} while (0)
#define STP_PSM_LOUD_FUNC(...) do {} while (0)
#define WMT_DBG_FUNC(...)      do {} while (0)
#define WMT_WARN_FUNC(...)     do {} while (0)
#define WMT_ERR_FUNC(...)      do {} while (0)
#define BTIF_WARN_FUNC(...)    do {} while (0)

typedef struct { OSAL_UNSLEEPABLE_LOCK lock; } STP_PSM_RECORD_T, STP_PSM_OPID_RECORD;
static STP_PSM_RECORD_T *g_stp_psm_dbg = NULL;
static STP_PSM_OPID_RECORD *g_stp_psm_opid_dbg = NULL;
#define STP_PSM_IDLE_TIME_SLEEP 5000
#define STP_PSM_WAIT_EVENT_TIMEOUT 6000
#define PSM_THREAD_NAME "mtk_stp_psm"
#define osal_sizeof(x) sizeof(x)
static int g_mock_malloc_count = 0;
static int g_mock_fail_malloc_at = 0;
static int g_mock_alloc_live = 0;
static int g_mock_threads_live = 0;
static int g_mock_fail_thread_create = 0;
static int g_mock_fail_thread_run = 0;
static int g_mock_monitor_live = 0;
static int g_mock_fail_init_monitor = 0;
static int g_mock_fault_cb_registered = 0;
static int g_mock_fifo_live = 0;
static int g_mock_wakelock_live = 0;
static PVOID osal_malloc(UINT32 sz) {
    g_mock_malloc_count++;
    if (g_mock_fail_malloc_at && g_mock_malloc_count == g_mock_fail_malloc_at)
        return NULL;
    void *p = calloc(1, sz);
    if (p) g_mock_alloc_live++;
    return p;
}
static VOID osal_free(const PVOID p) {
    if (p) {
        g_mock_alloc_live--;
        free((void *)p);
    }
}
static INT32 osal_fifo_init(OSAL_FIFO *f, PUINT8 b, UINT32 sz) { (void)f; (void)b; (void)sz; g_mock_fifo_live++; return 0; }
static VOID osal_fifo_deinit(OSAL_FIFO *f) { (void)f; g_mock_fifo_live--; }
static void osal_sleepable_lock_init(OSAL_SLEEPABLE_LOCK *l) { (void)l; }
static void osal_sleepable_lock_deinit(OSAL_SLEEPABLE_LOCK *l) { (void)l; }
static void osal_unsleepable_lock_init(OSAL_UNSLEEPABLE_LOCK *l) { (void)l; }
static void osal_unsleepable_lock_deinit(OSAL_UNSLEEPABLE_LOCK *l) { (void)l; }
static void osal_wake_lock_init(OSAL_WAKE_LOCK *w) { (void)w; g_mock_wakelock_live++; }
static void osal_wake_lock_deinit(OSAL_WAKE_LOCK *w) { (void)w; g_mock_wakelock_live--; }
static void osal_event_init(OSAL_EVENT *e) { (void)e; }
static INT32 osal_thread_create(P_OSAL_THREAD t) {
    if (g_mock_fail_thread_create) { t->pThread = NULL; return -1; }
    t->pThread = (void *)0x1;
    g_mock_threads_live++;
    return 0;
}
static INT32 osal_thread_run(P_OSAL_THREAD t) {
    (void)t;
    return g_mock_fail_thread_run ? -1 : 0;
}
static INT32 osal_thread_destroy(P_OSAL_THREAD t) {
    if (t && t->pThread) {
        t->pThread = NULL;
        g_mock_threads_live--;
        return 0;
    }
    return -1;
}
static INT32 _stp_psm_init_monitor(MTKSTP_PSM_T *p) {
    (void)p;
    if (g_mock_fail_init_monitor) return -1;
    g_mock_monitor_live++;
    return 0;
}
static INT32 _stp_psm_deinit_monitor(MTKSTP_PSM_T *p) {
    (void)p;
    if (g_mock_monitor_live > 0) g_mock_monitor_live--;
    return 0;
}
static INT32 _stp_psm_put_op(MTKSTP_PSM_T *p, P_OSAL_OP_Q q, P_OSAL_OP op) { (void)p; RB_PUT(q, op); return 1; }
static VOID stp_psm_set_sleep_enable(MTKSTP_PSM_T *p) { (void)p; }
static INT32 wmt_lib_ps_stp_cb(MTKSTP_PSM_ACTION_T a) { (void)a; return 0; }
static MTK_WCN_BOOL wmt_lib_is_quick_ps_support(VOID) { return MTK_WCN_BOOL_FALSE; }
static int _stp_psm_proc(void *pvData) { (void)pvData; return 0; }
static void _stp_psm_fault_work_fn(void *w) { (void)w; }
static VOID _stp_psm_fault_cb(VOID *c) { (void)c; }
static VOID wmt_plat_register_transport_fault_cb(VOID (*cb)(VOID *), VOID *ctx) { (void)cb; (void)ctx; g_mock_fault_cb_registered++; }
static void _stp_psm_dbg_dmp_in(void *d, unsigned long f, int l) {
    (void)d; (void)f; (void)l;
    /*
     * Codex Finding #1 hook: run _stp_psm_reset() immediately after the
     * SLEEP waiter clears STP_PSM_WMT_EVENT_SLEEP_EN and BEFORE it takes dpidle_lock!
     */
    if (g_mock_reset_after_sleep_en_clear && g_active_psm &&
        g_active_psm->work_state == ACT_INACT &&
        !(f & (1UL << STP_PSM_WMT_EVENT_SLEEP_EN))) {
        g_mock_reset_after_sleep_en_clear = 0;
        g_mock_reset_ret = _stp_psm_reset(g_active_psm);
    }
}
static void _stp_psm_dbg_out_printk(void *d) { (void)d; }
static INT32 _stp_psm_get_time(VOID) { return 0; }
static void mtk_wcn_wmt_dump_wmtd_backtrace(void) {}
static void stp_dbg_trigger_collect_ftrace(PUINT8 p, INT32 l) { (void)p; (void)l; }
static int osal_strlen(const PUINT8 s) { return (int)strlen((const char *)s); }
static int osal_memcmp(const PVOID a, const PVOID b, size_t n) { return memcmp(a, b, n); }
static void *osal_memcpy(PVOID dst, const PVOID src, SIZE_T n) { return memcpy(dst, src, n); }
static int osal_strncmp(const PUINT8 a, const char *b, SIZE_T n) { return strncmp((const char *)a, b, n); }
#define osal_assert(cond) do { (void)(cond); } while (0)
static void osal_buffer_dump(const UINT8 *b, const char *t, UINT32 l, UINT32 m) { (void)b; (void)t; (void)l; (void)m; }
static void *osal_memset(PVOID dst, int c, SIZE_T n) { return memset(dst, c, n); }
static void osal_sleep_ms(UINT32 ms) {
    (void)ms;
    if (g_mock_no_winspace_then_coredump == 2) {
        g_mock_no_winspace_then_coredump = 0;
        mtk_wcn_stp_coredump_start_ctrl(1);
    }
}
static void osal_fifo_reset(OSAL_FIFO *f) { f->head = f->tail = f->len = 0; }
static UINT32 osal_fifo_len(OSAL_FIFO *f) {
    UINT32 n = f->len;
    if (n > 0 && g_mock_coredump_before_release_lock) {
        g_mock_coredump_before_release_lock = 0;
        mtk_wcn_stp_coredump_start_ctrl(1);
    }
    return n;
}
static UINT32 osal_fifo_in(OSAL_FIFO *f, PUINT8 buf, UINT32 len) {
    UINT32 n = 0;
    while (n < len && f->len < STP_PSM_FIFO_SIZE) {
        f->buf[f->tail] = buf[n++];
        f->tail = (f->tail + 1) % STP_PSM_FIFO_SIZE;
        f->len++;
    }
    return n;
}
static UINT32 osal_fifo_out(OSAL_FIFO *f, PUINT8 buf, UINT32 len) {
    UINT32 n = 0;
    while (n < len && f->len > 0) {
        buf[n++] = f->buf[f->head];
        f->head = (f->head + 1) % STP_PSM_FIFO_SIZE;
        f->len--;
    }
    return n;
}
static UINT32 osal_fifo_out_peek(OSAL_FIFO *f, PUINT8 buf, UINT32 len) {
    if (len > f->len)
        return 0;
    UINT32 pos = f->head;
    for (UINT32 n = 0; n < len; n++) {
        buf[n] = f->buf[pos];
        pos = (pos + 1) % STP_PSM_FIFO_SIZE;
    }
    return len;
}
static void osal_signal_init(P_OSAL_SIGNAL s) { s->signaled = 0; }
static int osal_op_is_wait_for_signal(P_OSAL_OP op) { return op && op->signal.timeoutValue != 0; }
static void osal_op_raise_signal(P_OSAL_OP op, INT32 res) { if (op) { op->result = res; op->signal.signaled = 1; } }
static INT32 osal_wait_for_signal_timeout(P_OSAL_SIGNAL s, OSAL_THREAD *t) { (void)s; (void)t; return 1; }
static void osal_dbg_assert_aee(const void *b, const char *fmt, ...) { (void)b; (void)fmt; }
static int osal_test_bit(int bit, OSAL_BIT_OP_VAR *v) { return (v->data & (1UL << bit)) != 0; }
static void osal_set_bit(int bit, OSAL_BIT_OP_VAR *v) { v->data |= (1UL << bit); }
static void osal_clear_bit(int bit, OSAL_BIT_OP_VAR *v) { v->data &= ~(1UL << bit); }
static INT32 osal_lock_sleepable_lock(OSAL_SLEEPABLE_LOCK *l) { (void)l; return 0; }
static void osal_unlock_sleepable_lock(OSAL_SLEEPABLE_LOCK *l) { (void)l; }
static void osal_lock_unsleepable_lock(OSAL_UNSLEEPABLE_LOCK *l) {
    if (g_mock_reset_on_next_wq_lock && g_active_psm && l == &g_active_psm->wq_spinlock) {
        g_mock_reset_on_next_wq_lock = 0;
        g_mock_reset_ret = _stp_psm_reset(g_active_psm);
    }
}
static void osal_unlock_unsleepable_lock(OSAL_UNSLEEPABLE_LOCK *l) { (void)l; }
static void osal_wake_lock(OSAL_WAKE_LOCK *w) { w->count = 1; }
static void osal_wake_unlock(OSAL_WAKE_LOCK *w) { w->count = 0; }
static int osal_wake_lock_count(OSAL_WAKE_LOCK *w) { return w->count; }
static void osal_trigger_event(OSAL_EVENT *e) { (void)e; }
static INT32 _stp_psm_wait_wmt_event(PVOID p) { (void)p; return 1; }
static INT32 osal_wait_for_event_timeout(OSAL_EVENT *e, INT32 (*cond)(PVOID), PVOID p) {
    (void)e; (void)cond; (void)p;
    if (g_mock_coredump_on_wait) STP_SET_FW_COREDUMP_FLAG(stp_core_ctx, 1);
    return g_mock_wait_ret;
}
static INT32 stp_send_data_no_ps(PUINT8 buf, UINT32 len, UINT8 type) {
    (void)buf; (void)type;
    mutex_lock(&g_mock_stp_ctx_mtx);
    if (g_mock_force_flag_in_send) {
        g_mock_force_flag_in_send = 0;
        STP_SET_FW_COREDUMP_FLAG(stp_core_ctx, 1);
    }
    if (STP_FW_COREDUMP_FLAG(stp_core_ctx) != 0) {
        mutex_unlock(&g_mock_stp_ctx_mtx);
        return 0;
    }
    if (g_mock_no_winspace_then_coredump == 1) {
        g_mock_no_winspace_then_coredump = 2;
        mutex_unlock(&g_mock_stp_ctx_mtx);
        return 0;
    }
    if (g_mock_spawn_coredump_in_send && !g_mock_send_coredump_spawned) {
        g_mock_send_coredump_spawned = 1;
        assert(pthread_create(&g_mock_send_coredump_thread, NULL, send_coredump_thread, NULL) == 0);
        while (atomic_load(&g_mock_send_coredump_entered) == 0)
            sched_yield();
        for (int k = 0; k < 20; k++) sched_yield();
    }
    if (STP_FW_COREDUMP_FLAG(stp_core_ctx) != 0)
        g_mock_tx_while_coredump_set++;
    g_mock_stp_no_ps_calls++;
    g_mock_release_count++;
    mutex_unlock(&g_mock_stp_ctx_mtx);
    return (INT32)len;
}
static int stp_psm_is_quick_ps_support(void) { return 0; }
static void stp_psm_notify_wmt_sleep(MTKSTP_PSM_T *p) { (void)p; }
static void _stp_psm_start_monitor(MTKSTP_PSM_T *p) { (void)p; g_mock_monitor_started++; }
static void _stp_psm_stop_monitor(MTKSTP_PSM_T *p) { (void)p; g_mock_monitor_stopped++; }
static void _stp_psm_notify_wmt_host_awake_wq(MTKSTP_PSM_T *p) { (void)p; }
static int wmt_detect_get_chip_type(void) { return WMT_CHIP_TYPE_SOC; }
static int wmt_plat_get_comm_if_type(void) { return 0; }
static MTK_WCN_BOOL wmt_plat_transport_fault(void) {
    int val = g_mock_transport_fault;
    if (g_mock_fault_after_final_read && !g_mock_fault_thread_spawned &&
        g_mock_enter_dpidle_calls == 1 && val == 0 && g_active_psm) {
        g_mock_fault_thread_spawned = 1;
        assert(pthread_create(&g_mock_fault_thread, NULL, fault_notify_thread, g_active_psm) == 0);
        while (atomic_load(&g_mock_fault_published) == 0)
            sched_yield();
        for (int k = 0; k < 20; k++) sched_yield();
    }
    return val ? MTK_WCN_BOOL_TRUE : MTK_WCN_BOOL_FALSE;
}
static VOID wmt_plat_latch_transport_fault(const char *r) { (void)r; g_mock_transport_fault = 1; }
static int mt_combo_plt_enter_deep_idle(COMBO_IF c) {
    (void)c;
    g_mock_enter_dpidle_calls++;
    if (g_mock_coredump_on_enter_dpidle) STP_SET_FW_COREDUMP_FLAG(stp_core_ctx, 1);
    if (g_mock_fault_in_enter_dpidle) {
        g_mock_fault_in_enter_dpidle = 0;
        g_mock_transport_fault = 1;
    }
    if (g_mock_reset_on_enter_dpidle && !g_mock_reset_thread_spawned && g_active_psm) {
        g_mock_reset_thread_spawned = 1;
        assert(pthread_create(&g_mock_reset_thread, NULL, psm_reset_thread, g_active_psm) == 0);
        sched_yield();
    }
    return g_mock_enter_dpidle_ret;
}
/* Helpers for verbatim stp_parser_data_in_full_mode, stp_trace32_dump, wmt_lib_put_act_op_wait */
static void stp_change_rx_state(MTKSTP_PARSER_STATE next) { prev_state = stp_core_ctx.parser.state; stp_core_ctx.parser.state = next; }
static void stp_process_header_only_packet(void) {}
static void stp_process_packet(void) {}
static MTK_WCN_BOOL stp_check_crc(UINT8 *b, UINT32 l, UINT16 c) { (void)b; (void)l; (void)c; return MTK_WCN_BOOL_TRUE; }
static void stp_rest_ctx_state(void) {}
static void mtk_wcn_stp_ctx_save(void) {}
static LONG stp_parser_dmp_num(PUINT8 s) { (void)s; return -1; }
static void stp_dbg_dump_num(LONG n) { (void)n; }
static void stp_btm_notify_wmt_dmp_wq(void *b) { (void)b; g_mock_dmp_wq_calls++; }
static void stp_btm_notify_wmt_rst_wq(void *b) { (void)b; g_mock_rst_wq_calls++; }
static void stp_btm_stop_trigger_assert_timer(void *b) { (void)b; }
static int mtk_wcn_stp_get_wmt_trg_assert(void) { return 0; }
static void stp_dbg_log_pkt(void *d, int t, int idx, int f, int a, int b, int c, UINT32 len, PUINT8 buf) {
    (void)d; (void)t; (void)idx; (void)f; (void)a; (void)b; (void)c; (void)len; (void)buf;
    g_mock_fwlog_pkts++;
}
static MTK_WCN_BOOL wmt_lib_put_op(P_OSAL_OP_Q q, P_OSAL_OP op) {
    if (q == &gDevWmt.rActiveOpQ) {
        g_mock_wmt_put_op_calls++;
        if (op->signal.timeoutValue != 0) {
            op->result = 0;
            op->owner = WMT_OP_OWN_DONE;
        }
    }
    return MTK_WCN_BOOL_TRUE;
}
static MTK_WCN_BOOL wmt_lib_op_refs_caller_mem(P_OSAL_OP op) { (void)op; return MTK_WCN_BOOL_FALSE; }
static int mt_combo_plt_exit_deep_idle(COMBO_IF c) {
    (void)c;
    g_mock_exit_dpidle_calls++;
    return g_mock_exit_dpidle_ret;
}

static int mtk_wcn_stp_is_btif_fullset_mode(void) { return 1; }
static int mtk_wcn_stp_is_sdio_mode(void) { return 0; }
static int mtk_wcn_stp_coredump_start_get(void) {
    int val = (int)STP_FW_COREDUMP_FLAG(stp_core_ctx);
    g_mock_coredump_get_calls++;
    /*
     * Exact Codex race: trigger RX coredump announcement immediately AFTER
     * PSM's post-enter_deep_idle read returns 0 (while PSM still holds dpidle_lock).
     * Wait until RX thread publishes f_coredump=1 so the interleaving is deterministic.
     */
    if (g_mock_coredump_after_final_read && !g_mock_rx_thread_spawned &&
        g_mock_enter_dpidle_calls == 1 && val == 0) {
        g_mock_rx_thread_spawned = 1;
        assert(pthread_create(&g_mock_rx_thread, NULL, rx_coredump_thread, NULL) == 0);
        while (atomic_load(&g_mock_rx_flag_published) == 0)
            sched_yield();
        for (int k = 0; k < 20; k++) sched_yield();
    }
    return val;
}
static int mtk_wcn_stp_is_ready(void) { return g_mock_stp_ready; }
static void wmt_plat_eirq_ctrl(int p, int s) { (void)p; (void)s; }
static void mtk_wcn_stp_dbg_pkt_log(int t, int d) { (void)t; (void)d; }
static void wmt_core_rx_flush(int t) { (void)t; }
static void mtk_wcn_stp_dbg_dump_package(void) {}
static void wmt_lib_trigger_assert(int t, ULONG r) { (void)t; (void)r; g_mock_assert_calls++; }
static INT32 wmt_core_tx(const PUINT8 buf, UINT32 sz, PUINT32 written, int b) {
    (void)buf; (void)b;
    g_mock_tx_calls++;
    *written = g_mock_tx_ret ? 0 : sz;
    return g_mock_tx_ret;
}
static INT32 wmt_core_rx(PUINT8 buf, UINT32 sz, PUINT32 read_len) {
    if (g_mock_rx_ret) { *read_len = 0; return g_mock_rx_ret; }
    UINT32 n = g_mock_rx_len < sz ? g_mock_rx_len : sz;
    memcpy(buf, g_mock_rx_buf, n);
    *read_len = g_mock_rx_len;
    return 0;
}
static INT32 wmt_core_ctrl(int id, ULONG *p1, ULONG *p2) {
    (void)p1; (void)p2;
    if (id == WMT_CTRL_EVT_PARSER) return g_mock_evt_parser_ret;
    if (id == WMT_CTRL_SOC_WAKEUP_CONSYS) return g_mock_ctrl_wakeup_ret;
    return 0;
}

static P_OSAL_OP wmt_lib_get_free_op(VOID) { memset(&g_mock_wmt_op_slot, 0, sizeof(g_mock_wmt_op_slot)); return &g_mock_wmt_op_slot; }
static MTK_WCN_BOOL wmt_lib_put_act_op(P_OSAL_OP op) { g_mock_wmt_queued_ops++; g_mock_last_queued_op = *op; return MTK_WCN_BOOL_TRUE; }

static INT32 mtk_wcn_stp_psm_notify_stp(const MTKSTP_PSM_ACTION_T action);
static INT32 mtk_wcn_stp_psm_notify_stp_seq(const MTKSTP_PSM_ACTION_T action, UINT32 seq);
static UINT32 mtk_wcn_stp_psm_get_pending_seq(VOID);

/* BTIF mocks */
#define BTIF_MODE_DMA 1
typedef enum { CLK_OUT_DISABLE = 0, CLK_OUT_ENABLE = 1 } ENUM_CLOCK_CTRL;
typedef struct { int id; } DMA_INFO, *P_DMA_INFO;
typedef struct { P_DMA_INFO p_dma_info; } BTIF_DMA, *P_BTIF_DMA;
typedef struct { int id; } BTIF_INFO, *P_BTIF_INFO;
typedef struct {
    int tx_mode, rx_mode;
    P_BTIF_DMA p_tx_dma, p_rx_dma;
    P_BTIF_INFO p_btif_info;
} mtk_btif_t, *p_mtk_btif;

static int g_clk_tx_ref = 0, g_clk_rx_ref = 0, g_clk_btif_ref = 0;
static int g_fail_tx_clk = 0, g_fail_rx_clk = 0, g_fail_btif_clk = 0;

static int hal_btif_dma_clk_ctrl(P_DMA_INFO info, ENUM_CLOCK_CTRL flag) {
    if (info->id == 1) {
        if (flag == CLK_OUT_ENABLE) { if (g_fail_tx_clk) return -EIO; g_clk_tx_ref++; }
        else g_clk_tx_ref--;
    } else {
        if (flag == CLK_OUT_ENABLE) { if (g_fail_rx_clk) return -EIO; g_clk_rx_ref++; }
        else g_clk_rx_ref--;
    }
    return 0;
}
static int hal_btif_clk_ctrl(P_BTIF_INFO info, ENUM_CLOCK_CTRL flag) {
    (void)info;
    if (flag == CLK_OUT_ENABLE) { if (g_fail_btif_clk) return -EIO; g_clk_btif_ref++; }
    else g_clk_btif_ref--;
    return 0;
}

/* ==== VERBATIM EXTRACTED FUNCTIONS UNDER TEST ==== */
__FN_GET_STATE__
__FN_SET_STATE__
__FN_BLOCK_TRAFFIC__
__FN_HOLD_DATA__
__FN_RELEASE_DATA__
__FN_ENTER_HW__
__FN_EXIT_HW__
__FN_WAKE_UNLOCK_SAFE__
__FN_COREDUMP_NOTIFY_PUB__
__FN_COREDUMP_NOTIFY__
__FN_FAULT_NOTIFY__
__FN_PSM_INIT__
__FN_PSM_RESET__
__FN_PUBLISH_COREDUMP__
__FN_COREDUMP_CTRL__
__FN_DO_TX_TIMEOUT__
__FN_TRACE32_DUMP__
__FN_PARSER_FULL__
__FN_PWR_SV__
__FN_PS_ACTION__
__FN_PS_DO_SLEEP__
__FN_PS_DO_WAKEUP__
__FN_PS_DO_HOST__
__FN_PS_HANDLER__
__FN_PUT_ACT_OP_WAIT__
__FN_REDUNDANT__
__FN_WAIT__
__FN_NOTIFY_STP_SEQ__
__FN_NOTIFY_STP__
__FN_NOTIFY_WMT__
__FN_BTIF_EXIT__
/* ================================================= */

static INT32 mtk_wcn_stp_psm_notify_stp(const MTKSTP_PSM_ACTION_T action) {
    g_mock_last_cb_action = action;
    return _stp_psm_notify_stp(g_active_psm, action);
}

static INT32 mtk_wcn_stp_psm_notify_stp_seq(const MTKSTP_PSM_ACTION_T action, UINT32 seq) {
    g_mock_last_cb_action = action;
    return _stp_psm_notify_stp_seq(g_active_psm, action, seq);
}

static UINT32 mtk_wcn_stp_psm_get_pending_seq(VOID) {
    return g_active_psm ? g_active_psm->pending_seq : 0;
}

static INT32 wmt_notify_running_pwr_sv(MTKSTP_PSM_ACTION_T action) {
    g_mock_wmt_notify_calls++;
    WMT_OP op = { WMT_OPID_PWR_SV, { (ULONG)action, (ULONG)mtk_wcn_stp_psm_notify_stp, (ULONG)g_active_psm->pending_seq, 0 } };
    opfunc_pwr_sv(&op);
    if (g_mock_fault_in_sleep_wait) {
        g_mock_fault_in_sleep_wait = 0;
        g_mock_transport_fault = 1;
    }
    return 0;
}

static INT32 wmt_notify_via_ps_handler(MTKSTP_PSM_ACTION_T action) {
    g_mock_wmt_notify_calls++;
    return wmt_lib_ps_handler(action);
}

static INT32 wmt_notify_noop(MTKSTP_PSM_ACTION_T action) {
    (void)action;
    g_mock_wmt_notify_calls++;
    return 0;
}

INT32 wmt_notify_cancel_no_dump(MTKSTP_PSM_ACTION_T action) {
    (void)action;
    g_mock_wmt_notify_calls++;
    static UINT8 pkt2[4] = { 0xDE, 0xAD, 0xBE, 0xEF };
    _stp_psm_hold_data(g_active_psm, pkt2, sizeof(pkt2), WMT_TASK_INDX);
    return -ECANCELED;
}

static void reset_mocks(MTKSTP_PSM_T *p, MTKSTP_PSM_STATE_T st, int wlock) {
    memset(p, 0, sizeof(*p));
    mutex_init(&p->dpidle_lock);
    mutex_init(&g_mock_stp_ctx_mtx);
    RB_INIT(&p->rFreeOpQ, STP_OP_BUF_SIZE);
    RB_INIT(&p->rActiveOpQ, STP_OP_BUF_SIZE);
    for (int i = 0; i < STP_OP_BUF_SIZE; i++) {
        osal_signal_init(&p->arQue[i].signal);
        RB_PUT(&p->rFreeOpQ, &p->arQue[i]);
    }
    p->last_active_opId = STP_OPID_PSM_INALID;
    p->work_state = st;
    p->host_in_dpidle = (st == INACT) ? MTK_WCN_BOOL_TRUE : MTK_WCN_BOOL_FALSE;
    p->coredump_wake_held = MTK_WCN_BOOL_FALSE;
    p->coredump_block_owned = MTK_WCN_BOOL_FALSE;
    p->fault_dpidle_restored = MTK_WCN_BOOL_FALSE;
    p->fault_dpidle_restore_failed = MTK_WCN_BOOL_FALSE;
    p->wake_lock.count = wlock;
    g_active_psm = p;
    stp_psm = p;
    STP_SET_FW_COREDUMP_FLAG(stp_core_ctx, 0);
    stp_core_ctx.psm = p;
    stp_core_ctx.en_ready = 1;
    stp_core_ctx.en_dbg = 1;
    stp_core_ctx.en_rst = 1;
    stp_core_ctx.inband_rst_set = 0;
    stp_core_ctx.wmt_last_close = 0;
    stp_core_ctx.assert_info_cnt = 0;
    stp_core_ctx.rx_counter = 0;
    memset(&stp_core_ctx.parser, 0, sizeof(stp_core_ctx.parser));
    stp_core_ctx.parser.state = MTKSTP_SYNC;
    prev_state = MTKSTP_SYNC;
    chip_reset_only = 0;
    memset(&gDevWmt, 0, sizeof(gDevWmt));
    wmt_lib_closing = false;
    g_mock_wait_ret = 1;
    g_mock_enter_dpidle_ret = 0;
    g_mock_enter_dpidle_calls = 0;
    g_mock_exit_dpidle_ret = 0;
    g_mock_exit_dpidle_calls = 0;
    g_mock_coredump_on_enter_dpidle = 0;
    g_mock_coredump_on_wait = 0;
    g_mock_coredump_after_final_read = 0;
    g_mock_coredump_get_calls = 0;
    g_mock_rx_thread_spawned = 0;
    atomic_store(&g_mock_rx_flag_published, 0);
    g_mock_reset_after_sleep_en_clear = 0;
    g_mock_reset_on_enter_dpidle = 0;
    g_mock_reset_on_next_wq_lock = 0;
    g_mock_coredump_before_release_lock = 0;
    g_mock_no_winspace_then_coredump = 0;
    g_mock_force_flag_in_send = 0;
    g_mock_spawn_coredump_in_send = 0;
    g_mock_send_coredump_spawned = 0;
    atomic_store(&g_mock_send_coredump_entered, 0);
    g_mock_tx_while_coredump_set = 0;
    g_mock_stp_no_ps_calls = 0;
    g_mock_stp_ctx_lock_ret = 0;
    g_mock_resync_tx_calls = 0;
    g_mock_resend_tx_calls = 0;
    g_mock_btif_diag_calls = 0;
    g_mock_fault_in_diag = 0;
    g_mock_close_in_diag = 0;
    g_mock_close_in_resend = 0;
    g_mock_close_on_ctx_unlock = 0;
    g_mock_cpupcr_calls = 0;
    g_mock_btm_dump_calls = 0;
    g_mock_fault_in_resync = 0;
    g_mock_malloc_count = 0;
    g_mock_fail_malloc_at = 0;
    g_mock_alloc_live = 0;
    g_mock_threads_live = 0;
    g_mock_fail_thread_create = 0;
    g_mock_fail_thread_run = 0;
    g_mock_monitor_live = 0;
    g_mock_fail_init_monitor = 0;
    g_mock_fault_cb_registered = 0;
    g_mock_fifo_live = 0;
    g_mock_wakelock_live = 0;
    g_stp_psm_dbg = NULL;
    g_stp_psm_opid_dbg = NULL;
    g_mock_fault_in_sleep_wait = 0;
    g_mock_fault_in_enter_dpidle = 0;
    g_mock_fault_after_final_read = 0;
    g_mock_fault_thread_spawned = 0;
    atomic_store(&g_mock_fault_published, 0);
    g_mock_timer_start_calls = 0;
    g_mock_timer_stop_calls = 0;
    memset(&stp_core_ctx.sequence, 0, sizeof(stp_core_ctx.sequence));
    stp_core_ctx.tx_timer.active = 0;
    g_mock_reset_thread_spawned = 0;
    g_mock_reset_ret = -999;
    g_mock_rst_wq_calls = 0;
    g_mock_dmp_wq_calls = 0;
    g_mock_fwlog_pkts = 0;
    g_mock_wmt_put_op_calls = 0;
    g_mock_release_count = 0;
    g_mock_monitor_started = 0;
    g_mock_monitor_stopped = 0;
    g_mock_transport_fault = 0;
    g_mock_wmt_notify_calls = 0;
    g_mock_assert_calls = 0;
    g_mock_tx_ret = 0;
    g_mock_tx_calls = 0;
    g_mock_rx_ret = 0;
    memset(g_mock_rx_buf, 0, sizeof(g_mock_rx_buf));
    g_mock_rx_len = 0;
    g_mock_ctrl_wakeup_ret = 0;
    g_mock_evt_parser_ret = 0;
    g_mock_last_cb_action = -1;
    g_mock_coredump = 0;
    g_mock_stp_ready = 1;
    g_mock_wmt_queued_ops = 0;
    memset(&g_mock_last_queued_op, 0, sizeof(g_mock_last_queued_op));
}

int main(void) {
    MTKSTP_PSM_T p;
    INT32 r;

    /* 1. Healthy WAKEUP with exact WMT_WAKEUP_EVT succeeds and releases traffic */
    UINT8 sample_pkt[4] = { 0x11, 0x22, 0x33, 0x44 };
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_WAKEUP_EVT, sizeof(WMT_WAKEUP_EVT));
    g_mock_rx_len = sizeof(WMT_WAKEUP_EVT);
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_SUCCESS);
    assert(g_mock_last_cb_action == WAKEUP);
    assert(p.work_state == ACT);
    assert(!osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 1);
    assert(osal_fifo_len(&p.hold_fifo) == 0);
    assert(p.wake_lock.count == 1);
    printf("PASS 1: healthy WAKEUP ack -> ACT, traffic released\n");

    /* 2. Mismatched WAKEUP_EVT -> ROLL_BACK, fails, traffic stays blocked */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_WAKEUP_EVT, sizeof(WMT_WAKEUP_EVT));
    g_mock_rx_buf[5] = 0x99;
    g_mock_rx_len = sizeof(WMT_WAKEUP_EVT);
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_last_cb_action == ROLL_BACK);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 0);
    assert(osal_fifo_len(&p.hold_fifo) > 0);
    assert(p.wake_lock.count == 0);
    printf("PASS 2: invalid WAKEUP_EVT -> ROLL_BACK, fail, traffic blocked\n");

    /* 3. Mismatched HOST_AWAKE_EVT -> ROLL_BACK, fails, traffic stays blocked */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_HOST_AWAKE_EVT, sizeof(WMT_HOST_AWAKE_EVT));
    g_mock_rx_buf[5] = 0xAA;
    g_mock_rx_len = sizeof(WMT_HOST_AWAKE_EVT);
    r = _stp_psm_notify_wmt(&p, HOST_AWAKE);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_last_cb_action == ROLL_BACK);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 0);
    assert(osal_fifo_len(&p.hold_fifo) > 0);
    assert(p.wake_lock.count == 0);
    printf("PASS 3: invalid HOST_AWAKE_EVT -> ROLL_BACK, fail, traffic blocked\n");

    /* 4. SLEEP read fail (even with WMT_CTRL_EVT_PARSER returning 0) -> ROLL_BACK, fail, traffic blocked */
    reset_mocks(&p, ACT, 1);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    g_mock_rx_ret = -EIO;
    g_mock_evt_parser_ret = 0;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_last_cb_action == ROLL_BACK);
    assert(g_mock_assert_calls == 1);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 1);
    assert(p.wake_lock.count == 1);
    printf("PASS 4: SLEEP_EVT read fail -> ROLL_BACK, fail, traffic blocked\n");

    /* 5. Wait timeout (wait_ret == 0) on WAKEUP -> fail, INACT, traffic blocked, wake_lock balanced */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    p.wmt_notify = wmt_notify_noop;
    g_mock_wait_ret = 0;
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == INACT);
    assert(p.pending_seq == 0);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 0);
    assert(p.wake_lock.count == 0);
    printf("PASS 5: wait timeout (0) -> fail, INACT, traffic blocked, wake_lock balanced\n");

    /* 6. Wait interrupted (wait_ret == -ERESTARTSYS) on WAKEUP -> fail, INACT, traffic blocked */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    p.wmt_notify = wmt_notify_noop;
    g_mock_wait_ret = -ERESTARTSYS;
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == INACT);
    assert(p.pending_seq == 0);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 0);
    assert(p.wake_lock.count == 0);
    printf("PASS 6: wait interrupted (-ERESTARTSYS) -> fail, INACT, traffic blocked\n");

    /* 7. Abnormal no-event wake (wait_ret > 0, no flag) -> fail, traffic blocked */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    p.wmt_notify = wmt_notify_noop;
    g_mock_wait_ret = 10;
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == INACT);
    assert(p.pending_seq == 0);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 0);
    assert(p.wake_lock.count == 0);
    printf("PASS 7: abnormal no-event wakeup -> fail, INACT, traffic blocked\n");

    /* 8. Host enter_deep_idle fails AFTER firmware SLEEP ack -> latches transport fault, keeps traffic blocked & wake_lock held, blocks later WAKEUP */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_enter_dpidle_ret = -ETIMEDOUT;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_transport_fault == 1);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(p.wake_lock.count == 1);
    int rel_before = g_mock_release_count;
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == rel_before);
    printf("PASS 8: host enter_deep_idle fail after SLEEP ack -> transport fault latched, traffic blocked, wake_lock held\n");

    /* 9. Host exit_deep_idle fails on WAKEUP & HOST_AWAKE -> skips wmt_notify, rolls back to INACT, drops wake_lock, blocks traffic */
    for (int i = 0; i < 2; i++) {
        MTKSTP_PSM_ACTION_T act = i == 0 ? WAKEUP : HOST_AWAKE;
        reset_mocks(&p, INACT, 0);
        osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
        p.wmt_notify = wmt_notify_running_pwr_sv;
        g_mock_exit_dpidle_ret = -EIO;
        r = _stp_psm_notify_wmt(&p, act);
        assert(r == STP_PSM_OPERATION_FAIL);
        assert(g_mock_wmt_notify_calls == 0);
        assert(p.work_state == INACT);
        assert(p.pending_seq == 0);
        assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
        assert(p.wake_lock.count == 0);
    }
    printf("PASS 9: host exit_deep_idle fail on WAKEUP/HOST_AWAKE -> skips wmt_notify, INACT, traffic blocked\n");

    /* 10. BTIF _btif_exit_dpidle_from_dpidle partial clock failures unwind cleanly */
    DMA_INFO tx_di = {1}, rx_di = {2};
    BTIF_DMA tx_d = {&tx_di}, rx_d = {&rx_di};
    BTIF_INFO bi = {3};
    mtk_btif_t btif = { BTIF_MODE_DMA, BTIF_MODE_DMA, &tx_d, &rx_d, &bi };

    g_clk_tx_ref = g_clk_rx_ref = g_clk_btif_ref = 0;
    g_fail_tx_clk = 0; g_fail_rx_clk = 0; g_fail_btif_clk = 1;
    assert(_btif_exit_dpidle_from_dpidle(&btif) == -EIO);
    assert(g_clk_tx_ref == 0 && g_clk_rx_ref == 0 && g_clk_btif_ref == 0);

    g_fail_tx_clk = 0; g_fail_rx_clk = 1; g_fail_btif_clk = 0;
    assert(_btif_exit_dpidle_from_dpidle(&btif) == -EIO);
    assert(g_clk_tx_ref == 0 && g_clk_rx_ref == 0 && g_clk_btif_ref == 0);

    g_fail_tx_clk = 0; g_fail_rx_clk = 0; g_fail_btif_clk = 0;
    assert(_btif_exit_dpidle_from_dpidle(&btif) == 0);
    assert(g_clk_tx_ref == 1 && g_clk_rx_ref == 1 && g_clk_btif_ref == 1);
    printf("PASS 10: _btif_exit_dpidle_from_dpidle unwinds partial clock enables cleanly\n");

    /* 11. Coredump traffic-block preservation across cancelled SLEEP & in-flight WAKEUP (Codex Finding #2):
     *   11a: SLEEP cancelled during coredump keeps BLOCK_DATA_EN=1, DISABLE_MONITOR=1, 0 FIFO releases, transport awake.
     *   11b: Non-coredump -ECANCELED restores ACT, clears BLOCK_DATA_EN, releases held data.
     *   11c: In-flight WAKEUP completing after coredump announced keeps BLOCK_DATA_EN=1, 0 FIFO releases, wake_lock=1. */
    reset_mocks(&p, ACT, 1);
    STP_SET_FW_COREDUMP_FLAG(stp_core_ctx, 1);
    p.wmt_notify = wmt_notify_via_ps_handler;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == ACT);
    assert(p.pending_seq == 0);
    assert(g_mock_wmt_queued_ops == 0);
    assert(g_mock_enter_dpidle_calls == 0);
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_SLEEP_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(_stp_psm_is_to_block_traffic(&p) == 1);
    assert(g_mock_release_count == 0);
    assert(p.wake_lock.count == 1);
    /* Also verify when stp_psm_coredump_notify(1) already ran before cancelled SLEEP completes */
    reset_mocks(&p, ACT, 1);
    mtk_wcn_stp_coredump_start_ctrl(1);
    osal_clear_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag); /* simulate SLEEP started before notify set flag */
    p.wmt_notify = wmt_notify_via_ps_handler;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(p.coredump_wake_held == MTK_WCN_BOOL_TRUE);
    assert(g_mock_release_count == 0);
    assert(p.wake_lock.count == 1);
    /* 11b: Non-coredump -ECANCELED restores ACT, clears BLOCK_DATA_EN, and flushes FIFO */
    reset_mocks(&p, ACT, 1);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    /* simulate wmt_notify returning -ECANCELED without coredump (and queuing 2nd packet) */
    extern INT32 wmt_notify_cancel_no_dump(MTKSTP_PSM_ACTION_T a);
    p.wmt_notify = wmt_notify_cancel_no_dump;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == ACT);
    assert(!osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(g_mock_release_count == 2);
    assert(osal_fifo_len(&p.hold_fifo) == 0);
    /* 11c: In-flight WAKEUP completing after coredump announced -> keeps BLOCK_DATA_EN=1, 0 FIFO releases, wake_lock=1 */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_WAKEUP_EVT, sizeof(WMT_WAKEUP_EVT));
    g_mock_rx_len = sizeof(WMT_WAKEUP_EVT);
    g_mock_coredump_on_wait = 1; /* dump starts before WAKEUP waiter drains FIFO */
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(_stp_psm_is_to_block_traffic(&p) == 1);
    assert(g_mock_release_count == 0);
    assert(p.wake_lock.count == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    /* Also verify opfunc_pwr_sv aborts SLEEP TX if coredump starts while op was queued */
    reset_mocks(&p, ACT, 1);
    STP_SET_FW_COREDUMP_FLAG(stp_core_ctx, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_tx_calls == 0);
    assert(g_mock_enter_dpidle_calls == 0);
    assert(g_mock_last_cb_action == ROLL_BACK);
    printf("PASS 11: coredump keeps traffic blocked (0 FIFO releases) across cancelled SLEEP and in-flight WAKEUP\n");

    /* 12. SLEEP timeout -> moves ACT_INACT -> INACT, drops late SLEEP ack, subsequent WAKEUP recovers to ACT */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_noop;
    g_mock_wait_ret = 0;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    UINT32 abandoned_sleep_seq = p.wait_seq;
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == INACT);
    assert(p.pending_seq == 0);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(g_mock_monitor_stopped == 1);
    assert(g_mock_enter_dpidle_calls == 0);
    r = _stp_psm_notify_stp_seq(&p, SLEEP, abandoned_sleep_seq);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_SLEEP_EN, &p.flag));
    p.wmt_notify = wmt_notify_running_pwr_sv;
    g_mock_wait_ret = 1;
    memcpy(g_mock_rx_buf, WMT_WAKEUP_EVT, sizeof(WMT_WAKEUP_EVT));
    g_mock_rx_len = sizeof(WMT_WAKEUP_EVT);
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    assert(r == STP_PSM_OPERATION_SUCCESS);
    assert(p.work_state == ACT);
    assert(!osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(p.wait_seq > abandoned_sleep_seq);
    printf("PASS 12: SLEEP timeout moves to INACT, drops late SLEEP ack, subsequent WAKEUP recovers to ACT\n");

    /* 13. Stale sequenced completion from an abandoned op cannot complete or roll back a newer in-flight WAKEUP */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    p.wmt_notify = wmt_notify_noop;
    g_mock_wait_ret = 0;
    r = _stp_psm_notify_wmt(&p, WAKEUP);
    UINT32 old_wake_seq = p.wait_seq;
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(p.work_state == INACT);
    assert(p.pending_seq == 0);
    p.wait_seq++;
    p.pending_seq = p.wait_seq;
    p.work_state = INACT_ACT;
    assert(_stp_psm_notify_stp_seq(&p, WAKEUP, old_wake_seq) == STP_PSM_OPERATION_FAIL);
    assert(_stp_psm_notify_stp_seq(&p, ROLL_BACK, old_wake_seq) == STP_PSM_OPERATION_FAIL);
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_WAKEUP_EN, &p.flag));
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_ROLL_BACK_EN, &p.flag));
    assert(p.pending_seq == p.wait_seq);
    assert(_stp_psm_notify_stp_seq(&p, WAKEUP, p.wait_seq) == STP_PSM_OPERATION_SUCCESS);
    assert(osal_test_bit(STP_PSM_WMT_EVENT_WAKEUP_EN, &p.flag));
    assert(p.pending_seq == 0);
    assert(_stp_psm_notify_stp_seq(&p, ROLL_BACK, p.wait_seq) == STP_PSM_OPERATION_FAIL);
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_ROLL_BACK_EN, &p.flag));
    printf("PASS 13: stale sequenced completions cannot poison newer in-flight WAKEUP\n");

    /* 14. Failed wake does NOT cause _stp_psm_is_redundant_active_op to discard next WAKEUP/HOST_AWAKE */
    reset_mocks(&p, INACT, 0);
    p.last_active_opId = STP_OPID_PSM_WAKEUP;
    OSAL_OP next_wake = { .op = { .opId = STP_OPID_PSM_WAKEUP } };
    OSAL_OP next_host = { .op = { .opId = STP_OPID_PSM_HOST_AWAKE } };
    OSAL_OP next_sleep = { .op = { .opId = STP_OPID_PSM_SLEEP } };
    assert(_stp_psm_is_redundant_active_op(&next_wake, &p.rActiveOpQ) == 0);
    assert(_stp_psm_is_redundant_active_op(&next_host, &p.rActiveOpQ) == 0);
    p.rActiveOpQ.queue[0] = &next_wake;
    p.rActiveOpQ.write = 1;
    assert(_stp_psm_is_redundant_active_op(&next_wake, &p.rActiveOpQ) == 1);
    assert(_stp_psm_is_redundant_active_op(&next_host, &p.rActiveOpQ) == 1);
    assert(_stp_psm_is_redundant_active_op(&next_sleep, &p.rActiveOpQ) == 0);
    printf("PASS 14: empty-queue failed wake never suppresses retry; pending duplicate still deduplicated\n");

    /* 15a. Coredump starts AFTER valid SLEEP ack and BEFORE waiter enters deep idle -> 0 enter_deep_idle calls, BTIF awake, traffic blocked, wake_lock held */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_coredump_on_wait = 1; /* set dump flag right after SLEEP ack before waiter consumes SLEEP_EN */
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_enter_dpidle_calls == 0);
    assert(g_mock_exit_dpidle_calls == 0);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(p.wake_lock.count == 1);
    printf("PASS 15a: coredump after valid SLEEP ack skips enter_deep_idle and keeps BTIF awake\n");

    /* 15b. Coredump races DURING enter_deep_idle -> waiter immediately calls exit_deep_idle to keep BTIF awake */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_coredump_on_enter_dpidle = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_enter_dpidle_calls == 1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(p.wake_lock.count == 1);
    printf("PASS 15b: coredump racing during enter_deep_idle triggers immediate exit_deep_idle\n");

    /* 15c. Exact Codex race: RX worker announces coredump via mtk_wcn_stp_coredump_start_ctrl(1)
     * IMMEDIATELY AFTER PSM's post-enter_deep_idle flag read returns 0 (while PSM holds dpidle_lock).
     * dpidle_lock serializes PSM commit and stp_psm_coredump_notify so BTIF is immediately woken
     * back out of deep idle and wake_lock stays held! */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_coredump_after_final_read = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(g_mock_rx_thread_spawned == 1);
    assert(atomic_load(&g_mock_rx_flag_published) == 1);
    assert(pthread_join(g_mock_rx_thread, NULL) == 0);
    assert(mtk_wcn_stp_coredump_start_get() == 1);
    assert(g_mock_enter_dpidle_calls == 1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_TRUE);
    assert(p.wake_lock.count == 1);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(g_mock_monitor_stopped >= 1);
    printf("PASS 15c: concurrent coredump announced right after final flag read wakes BTIF and holds wake_lock\n");

    /* 15d. Coredump announced AFTER sleep completely finished (INACT, host_in_dpidle=TRUE, wake_lock=0):
     * wakes BTIF, holds wake_lock even across rollback wake_unlock attempts, releases cleanly on ctrl(0),
     * and latches transport fault if exit_deep_idle fails during coredump start. */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_SUCCESS);
    assert(p.work_state == INACT);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_TRUE);
    assert(p.wake_lock.count == 0);
    assert(g_mock_enter_dpidle_calls == 1 && g_mock_exit_dpidle_calls == 0);
    /* Announce dump after sleep committed */
    mtk_wcn_stp_coredump_start_ctrl(1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_TRUE);
    assert(p.wake_lock.count == 1);
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    /* Safe wake unlock during active coredump must NOT drop wake_lock */
    _stp_psm_wake_unlock_safe(&p);
    assert(p.wake_lock.count == 1);
    /* End coredump while INACT -> cleanly relaxes wake_lock */
    mtk_wcn_stp_coredump_start_ctrl(0);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_FALSE);
    assert(p.wake_lock.count == 0);
    /* If exit_deep_idle fails on coredump start -> transport fault latched */
    reset_mocks(&p, INACT, 0);
    g_mock_exit_dpidle_ret = -EIO;
    mtk_wcn_stp_coredump_start_ctrl(1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(g_mock_transport_fault == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_TRUE);
    assert(p.wake_lock.count == 1);
    printf("PASS 15d: post-sleep coredump wakes BTIF, preserves wake_lock across rollbacks, cleans up on ctrl(0), latches fault on exit fail\n");

    /* 16. Zero-tagged WMT op (seq=0) and reset-before-queue CANNOT satisfy waiter 17 */
    reset_mocks(&p, INACT_ACT, 1);
    p.wait_seq = 17;
    p.pending_seq = 17;
    /* Direct seq=0 and legacy unsequenced notify_stp both rejected */
    assert(_stp_psm_notify_stp_seq(&p, WAKEUP, 0) == STP_PSM_OPERATION_FAIL);
    assert(_stp_psm_notify_stp(&p, WAKEUP) == STP_PSM_OPERATION_FAIL);
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_WAKEUP_EN, &p.flag));
    assert(p.pending_seq == 17);
    /* Queued opfunc_pwr_sv with au4OpData[2] == 0 and valid WMT_WAKEUP_EVT dropped! */
    memcpy(g_mock_rx_buf, WMT_WAKEUP_EVT, sizeof(WMT_WAKEUP_EVT));
    g_mock_rx_len = sizeof(WMT_WAKEUP_EVT);
    WMT_OP zero_op = { WMT_OPID_PWR_SV, { (ULONG)WAKEUP, (ULONG)mtk_wcn_stp_psm_notify_stp, 0, 0 } };
    opfunc_pwr_sv(&zero_op);
    assert(!osal_test_bit(STP_PSM_WMT_EVENT_WAKEUP_EN, &p.flag));
    assert(p.pending_seq == 17);
    /* Reset clears pending_seq=0 before wmt_lib_ps_handler queues -> refuses to queue op */
    p.pending_seq = 0;
    assert(wmt_lib_ps_handler(WAKEUP) == -1);
    assert(g_mock_wmt_queued_ops == 0);
    assert(wmt_lib_ps_action(WAKEUP, 0) == MTK_WCN_BOOL_FALSE);
    assert(g_mock_wmt_queued_ops == 0);
    printf("PASS 16: zero-tagged completions and reset-raced submits are strictly rejected\n");

    /* 17. Codex Finding #1: PSM reset vs stale SLEEP ack cannot put BTIF back into deep idle!
     *   17a: Reset completes in exact gap AFTER waiter clears SLEEP_EN and BEFORE taking dpidle_lock.
     *   17b: Reset races DURING enter_deep_idle() via concurrent pthread -> blocks on dpidle_lock,
     *        then immediately exits deep idle and restores ACT + host_in_dpidle=FALSE. */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_reset_after_sleep_en_clear = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(g_mock_reset_ret == STP_PSM_OPERATION_SUCCESS);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_enter_dpidle_calls == 0);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.work_state == ACT);
    assert(osal_test_bit(STP_PSM_RESET_EN, &p.flag));
    assert(p.reset_gen == 1);

    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_reset_on_enter_dpidle = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(g_mock_reset_thread_spawned == 1);
    assert(pthread_join(g_mock_reset_thread, NULL) == 0);
    assert(g_mock_reset_ret == STP_PSM_OPERATION_SUCCESS);
    assert(g_mock_enter_dpidle_calls == 1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.work_state == ACT);
    assert(osal_test_bit(STP_PSM_RESET_EN, &p.flag));
    assert(p.reset_gen == 1);
    printf("PASS 17: PSM reset invalidates stale SLEEP ack before or during deep-idle entry (BTIF stays awake, ACT preserved)\n");

    /* 18. Codex Finding #3: Firmware INFO_TASK_INDX runtime log frame does NOT set coredump flag,
     * does NOT clear STP_IS_READY, does NOT trigger whole-chip reset (with dbg=1 OR dbg=0),
     * and allows subsequent normal WMT_OPID_FUNC_OFF through verbatim wmt_lib_put_act_op_wait().
     * Conversely, a real STP_TASK_INDX assert frame DOES activate coredump, wake BTIF, and block FUNC_OFF. */
    for (int dbg_mode = 1; dbg_mode >= 0; dbg_mode--) {
        reset_mocks(&p, ACT, 1);
        stp_core_ctx.en_dbg = dbg_mode;
        /* Full-mode STP packet: SYNC=0x80 (seq=0,ack=0), type=INFO_TASK_INDX(6)<<4=0x60, len=7 ("fwlog01"), csum, 7-byte payload, 2-byte CRC */
        UINT8 info_pkt[] = { 0x80, (UINT8)(INFO_TASK_INDX << 4), 0x07, (UINT8)((0x80 + (INFO_TASK_INDX << 4) + 7) & 0xff),
                             'f','w','l','o','g','0','1', 0x00, 0x00 };
        assert(stp_parser_data_in_full_mode(sizeof(info_pkt), info_pkt) == 0);
        assert(mtk_wcn_stp_coredump_start_get() == 0);
        assert(STP_IS_READY(stp_core_ctx) == 1);
        assert(p.coredump_wake_held == MTK_WCN_BOOL_FALSE);
        assert(chip_reset_only == 0);
        assert(g_mock_rst_wq_calls == 0);
        assert(g_mock_dmp_wq_calls == 0);
        if (dbg_mode) assert(g_mock_fwlog_pkts == 1);
        /* Subsequent normal power-off (WMT_OPID_FUNC_OFF) MUST succeed through wmt_lib_put_act_op_wait! */
        OSAL_OP func_off_op;
        memset(&func_off_op, 0, sizeof(func_off_op));
        func_off_op.op.opId = WMT_OPID_FUNC_OFF;
        func_off_op.signal.timeoutValue = 1000;
        assert(wmt_lib_put_act_op_wait(&func_off_op) == 0);
        assert(g_mock_wmt_put_op_calls == 1);
    }
    /* Real STP_TASK_INDX assert frame while host in deep idle DOES trigger coredump, wake BTIF, and block FUNC_OFF */
    reset_mocks(&p, INACT, 0);
    stp_core_ctx.en_dbg = 1;
    UINT8 assert_pkt[] = { 0x80, (UINT8)(STP_TASK_INDX << 4), 0x06, (UINT8)((0x80 + (STP_TASK_INDX << 4) + 6) & 0xff),
                           'A','S','S','E','R','T', 0x00, 0x00 };
    assert(stp_parser_data_in_full_mode(sizeof(assert_pkt), assert_pkt) == 0);
    assert(mtk_wcn_stp_coredump_start_get() == 1);
    assert(STP_IS_READY(stp_core_ctx) == 0);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_TRUE);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.wake_lock.count == 1);
    assert(g_mock_dmp_wq_calls == 1);
    OSAL_OP blocked_off_op;
    memset(&blocked_off_op, 0, sizeof(blocked_off_op));
    blocked_off_op.op.opId = WMT_OPID_FUNC_OFF;
    blocked_off_op.signal.timeoutValue = 1000;
    assert(wmt_lib_put_act_op_wait(&blocked_off_op) == -EIO);
    assert(g_mock_wmt_put_op_calls == 0);
    printf("PASS 18: INFO_TASK_INDX runtime FW logs never trigger coredump/reset and allow normal FUNC_OFF; STP_TASK_INDX assert wakes BTIF and gates FUNC_OFF\n");

    /* 19. Codex 0150 Finding #1: Reset completing in the gap between switch(_stp_psm_get_state)
     * and wq_spinlock acquisition in _stp_psm_notify_wmt() for WAKEUP, HOST_AWAKE, and SLEEP
     * MUST NOT allocate pending_seq or clobber ACT with INACT_ACT/ACT_INACT. */
    for (int k = 0; k < 3; k++) {
        MTKSTP_PSM_STATE_T init_st = (k == 2) ? ACT : INACT;
        MTKSTP_PSM_ACTION_T act = (k == 0) ? WAKEUP : ((k == 1) ? HOST_AWAKE : SLEEP);
        reset_mocks(&p, init_st, init_st == ACT ? 1 : 0);
        p.wmt_notify = wmt_notify_running_pwr_sv;
        g_mock_reset_on_next_wq_lock = 1;
        r = _stp_psm_notify_wmt(&p, act);
        assert(g_mock_reset_ret == STP_PSM_OPERATION_SUCCESS);
        assert(r == STP_PSM_OPERATION_FAIL);
        assert(p.work_state == ACT);
        assert(p.pending_seq == 0);
        assert(osal_test_bit(STP_PSM_RESET_EN, &p.flag));
        assert(g_mock_wmt_notify_calls == 0);
        assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
        assert(g_mock_exit_dpidle_calls == (init_st == INACT ? 1 : 0));
    }
    printf("PASS 19: reset racing before wq_spinlock aborts WAKEUP/HOST_AWAKE/SLEEP without clobbering ACT or pending_seq\n");

    /* 20. Codex 0150 Finding #2: Production verbatim _stp_psm_release_data() serialized under dpidle_lock:
     *   20a: Coredump announced right after outer FIFO-len check and before dpidle_lock aborts drain,
     *        submits 0 packets to stp_send_data_no_ps(), and retains the framed packet intact in hold_fifo.
     *   20b: Healthy _stp_psm_release_data() drains the queued packet cleanly. */
    reset_mocks(&p, ACT, 1);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    UINT32 held_bytes = osal_fifo_len(&p.hold_fifo);
    assert(held_bytes == sizeof(UINT8) + sizeof(UINT32) + sizeof(sample_pkt) + 2);
    g_mock_coredump_before_release_lock = 1;
    r = _stp_psm_release_data(&p);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(mtk_wcn_stp_coredump_start_get() == 1);
    assert(g_mock_stp_no_ps_calls == 0);
    assert(osal_fifo_len(&p.hold_fifo) == held_bytes);
    /* Healthy release after clearing coredump drains cleanly */
    mtk_wcn_stp_coredump_start_ctrl(0);
    r = _stp_psm_release_data(&p);
    assert(r == STP_PSM_OPERATION_SUCCESS);
    assert(g_mock_stp_no_ps_calls == 1);
    assert(osal_fifo_len(&p.hold_fifo) == 0);
    printf("PASS 20: verbatim _stp_psm_release_data() aborts cleanly on concurrent coredump without dropping or submitting packets\n");

    /* 21. Codex 0150 Finding #3: Dump-owned BLOCK_DATA_EN clears cleanly after recovery
     * (coredump_start_ctrl(1) -> _stp_psm_reset() -> coredump_start_ctrl(0)),
     * while preserving independent sleep (INACT) or transport-fault blocks. */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    mtk_wcn_stp_coredump_start_ctrl(1);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_TRUE);
    assert(p.coredump_block_owned == MTK_WCN_BOOL_TRUE);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(_stp_psm_reset(&p) == STP_PSM_OPERATION_SUCCESS);
    assert(p.work_state == ACT);
    assert(p.coredump_block_owned == MTK_WCN_BOOL_TRUE);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(p.wake_lock.count == 1);
    mtk_wcn_stp_coredump_start_ctrl(0);
    assert(mtk_wcn_stp_coredump_start_get() == 0);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_FALSE);
    assert(p.coredump_block_owned == MTK_WCN_BOOL_FALSE);
    assert(p.work_state == ACT);
    assert(!osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(_stp_psm_is_to_block_traffic(&p) == 0);
    /* Independent INACT sleep block preserved if no reset occurred */
    reset_mocks(&p, INACT, 0);
    osal_set_bit(STP_PSM_BLOCK_DATA_EN, &p.flag);
    mtk_wcn_stp_coredump_start_ctrl(1);
    mtk_wcn_stp_coredump_start_ctrl(0);
    assert(p.work_state == INACT);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(_stp_psm_is_to_block_traffic(&p) == 1);
    assert(p.wake_lock.count == 0);
    /* Transport fault block preserved even after reset + coredump end */
    reset_mocks(&p, INACT, 0);
    mtk_wcn_stp_coredump_start_ctrl(1);
    wmt_plat_latch_transport_fault("injected fault");
    assert(_stp_psm_reset(&p) == STP_PSM_OPERATION_SUCCESS);
    mtk_wcn_stp_coredump_start_ctrl(0);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(_stp_psm_is_to_block_traffic(&p) == 1);
    printf("PASS 21: coredump end clears dump-owned traffic block after reset recovery while preserving sleep/fault blocks\n");

    /* 22. Codex 0150 Finding #4: _stp_psm_reset() drains only queue-owned rActiveOpQ entries
     * and NEVER recycles an in-flight worker-owned arQue slot into rFreeOpQ. */
    reset_mocks(&p, ACT, 1);
    P_OSAL_OP worker_op = NULL, async_op = NULL, sync_op = NULL;
    RB_GET(&p.rFreeOpQ, worker_op);
    RB_GET(&p.rFreeOpQ, async_op);
    RB_GET(&p.rFreeOpQ, sync_op);
    assert(worker_op == &p.arQue[0] && async_op == &p.arQue[1] && sync_op == &p.arQue[2]);
    assert(RB_COUNT(&p.rFreeOpQ) == STP_OP_BUF_SIZE - 3);
    async_op->op.opId = STP_OPID_PSM_SLEEP;
    async_op->signal.timeoutValue = 0;
    sync_op->op.opId = STP_OPID_PSM_WAKEUP;
    sync_op->signal.timeoutValue = 1000;
    sync_op->result = 0;
    sync_op->signal.signaled = 0;
    RB_PUT(&p.rActiveOpQ, async_op);
    RB_PUT(&p.rActiveOpQ, sync_op);
    assert(_stp_psm_reset(&p) == STP_PSM_OPERATION_SUCCESS);
    assert(RB_EMPTY(&p.rActiveOpQ));
    assert(sync_op->signal.signaled == 1 && sync_op->result == STP_PSM_OPERATION_FAIL);
    assert(RB_COUNT(&p.rFreeOpQ) == STP_OP_BUF_SIZE - 2); /* 13 originally free + 1 returned async_op; worker_op and sync_op excluded */
    int seen[STP_OP_BUF_SIZE] = {0};
    for (UINT32 idx = p.rFreeOpQ.read; idx != p.rFreeOpQ.write; idx++) {
        P_OSAL_OP qop = p.rFreeOpQ.queue[idx & RB_MASK(&p.rFreeOpQ)];
        assert(qop != worker_op);
        assert(qop != sync_op);
        int slot = (int)(qop - p.arQue);
        assert(slot >= 0 && slot < STP_OP_BUF_SIZE);
        assert(seen[slot] == 0);
        seen[slot] = 1;
    }
    assert(seen[0] == 0 && seen[1] == 1 && seen[2] == 0);
    printf("PASS 22: _stp_psm_reset() drains only queued ops, signals sync waiters, and never recycles worker-owned slot\n");

    /* 23. Codex 0151 Supplement 1: FIFO entry is NEVER consumed until stp_send_data_no_ps() accepts it.
     *   23a: Transient no-winspace (ret==0) followed by coredump_start_ctrl(1) during retry sleep retains all 11 bytes.
     *   23b: Even if coredump flag is forced right before the send guard inside stp_send_data_no_ps(),
     *        0 packets are submitted and all 11 FIFO bytes are retained intact. */
    reset_mocks(&p, ACT, 1);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    UINT32 expect_bytes = osal_fifo_len(&p.hold_fifo);
    assert(expect_bytes == 11);
    g_mock_no_winspace_then_coredump = 1;
    r = _stp_psm_release_data(&p);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(mtk_wcn_stp_coredump_start_get() == 1);
    assert(g_mock_stp_no_ps_calls == 0);
    assert(osal_fifo_len(&p.hold_fifo) == expect_bytes);

    reset_mocks(&p, ACT, 1);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    g_mock_force_flag_in_send = 1;
    r = _stp_psm_release_data(&p);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(mtk_wcn_stp_coredump_start_get() == 1);
    assert(g_mock_stp_no_ps_calls == 0);
    assert(osal_fifo_len(&p.hold_fifo) == expect_bytes);
    printf("PASS 23: peek-before-consume retains 11/11 FIFO bytes on winspace/coredump rejection\n");

    /* 24. Codex 0151 Supplement 2: Concurrent mtk_wcn_stp_coredump_start_ctrl(1) racing while
     * _stp_psm_release_data() is inside stp_send_data_no_ps() blocks on dpidle_lock before publishing
     * STP_FW_COREDUMP_FLAG, so no packet is ever accepted after dump publication. */
    reset_mocks(&p, ACT, 1);
    _stp_psm_hold_data(&p, sample_pkt, sizeof(sample_pkt), WMT_TASK_INDX);
    g_mock_spawn_coredump_in_send = 1;
    r = _stp_psm_release_data(&p);
    assert(g_mock_send_coredump_spawned == 1);
    assert(pthread_join(g_mock_send_coredump_thread, NULL) == 0);
    assert(r == STP_PSM_OPERATION_SUCCESS);
    assert(mtk_wcn_stp_coredump_start_get() == 1);
    assert(g_mock_stp_no_ps_calls == 1);
    assert(g_mock_tx_while_coredump_set == 0);
    assert(osal_fifo_len(&p.hold_fifo) == 0);
    assert(p.coredump_wake_held == MTK_WCN_BOOL_TRUE);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    printf("PASS 24: coredump publication serialized under dpidle_lock -> stp_ctx_lock (0 post-flag submissions)\n");

    /* 25. Codex 0153 Finding #3: Verbatim stp_do_tx_timeout() retry worker queued BEFORE
     * coredump publication and serviced AFTER publication MUST NOT emit resync, retransmit,
     * or rearm tx_timer; lock failure must also abort cleanly; healthy retry still works. */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.tx_timer.active = 1;
    /* Coredump published before queued retry worker executes */
    mtk_wcn_stp_coredump_start_ctrl(1);
    assert(stp_core_ctx.tx_timer.active == 0);
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 0);
    assert(g_mock_resync_tx_calls == 0);
    assert(g_mock_resend_tx_calls == 0);
    assert(g_mock_timer_start_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);
    /* Lock acquisition failure also aborts without touching BTIF/transport/timer */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    g_mock_stp_ctx_lock_ret = -EINTR;
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 0);
    assert(g_mock_resync_tx_calls == 0);
    assert(g_mock_resend_tx_calls == 0);
    assert(g_mock_timer_start_calls == 0);
    /* Healthy non-coredump retry still runs BTIF diag, emits resync, resends frame, and rearms timer */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 1);
    assert(g_mock_resync_tx_calls == 1);
    assert(g_mock_resend_tx_calls == 1);
    assert(g_mock_timer_start_calls == 1);
    assert(stp_core_ctx.tx_timer.active == 1);
    printf("PASS 25: verbatim stp_do_tx_timeout() skips BTIF diag/resync/retransmit/rearm on coredump or lock failure\n");

    /* 26. Codex 0158 Finding #2: Transport fault latched with coredump CLEAR and one frame
     * outstanding -> queued verbatim stp_do_tx_timeout() MUST NOT call BTIF diag, emit resync,
     * retransmit, or rearm tx_timer, and MUST stop tx_timer. */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.tx_timer.active = 1;
    g_mock_coredump = 0;
    g_mock_transport_fault = 1;
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 0);
    assert(g_mock_resync_tx_calls == 0);
    assert(g_mock_resend_tx_calls == 0);
    assert(g_mock_timer_start_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);
    printf("PASS 26: verbatim stp_do_tx_timeout() aborts (0 diag/resync/resend/rearm) when transport fault is latched and coredump is clear\n");

    /* 27. Codex 0160 Step 2 Finding #1: Final retry (retry_times == MTKSTP_RETRY_LIMIT),
     * transport_fault arrives DURING BTIF diagnostics (after entry check) -> MUST abort before
     * resync, timer rearm, or firmware assert escalation (0 resync, 0 timer_start, 0 assert). */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.sequence.retry_times = MTKSTP_RETRY_LIMIT;
    stp_core_ctx.tx_timer.active = 1;
    g_mock_fault_in_diag = 1;
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 1);
    assert(g_mock_transport_fault == 1);
    assert(g_mock_resync_tx_calls == 0);
    assert(g_mock_resend_tx_calls == 0);
    assert(g_mock_timer_start_calls == 0);
    assert(g_mock_assert_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);
    printf("PASS 27: final retry aborts on mid-diag transport fault (0 resync, 0 timer_start, 0 fw assert)\n");

    /* 28. Codex 0160 Step 2 Finding #2: Global transport fault (coredump clear) arrives WHILE
     * waiting for valid firmware SLEEP completion -> MUST skip enter_deep_idle, keep
     * host_in_dpidle=FALSE, keep wake_lock=1, keep traffic blocked, return FAIL. */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_coredump = 0;
    g_mock_fault_in_sleep_wait = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_wmt_notify_calls == 1);
    assert(g_mock_transport_fault == 1);
    assert(g_mock_enter_dpidle_calls == 0);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.wake_lock.count == 1);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(p.work_state == INACT);
    printf("PASS 28: pending SLEEP completion skips BTIF deep-idle and holds wake_lock on global transport fault\n");

    /* 29. Codex 0163 Step 2 Blocker #1: Late transport fault racing with SLEEP deep-idle entry
     * or arriving after SLEEP releases dpidle_lock MUST never leave BTIF in deep idle!
     *   29a: Fault arrives during enter_deep_idle() -> final check under dpidle_lock immediately
     *        restores BTIF, sets host_in_dpidle=FALSE, fault_dpidle_restored=TRUE, wake_lock=1, returns FAIL.
     *   29b: Fault arrives immediately AFTER final read returns FALSE (while SLEEP holds dpidle_lock) ->
     *        concurrent stp_psm_transport_fault_notify() blocks on dpidle_lock, observes host_in_dpidle=TRUE,
     *        restores BTIF (exit=1), sets host_in_dpidle=FALSE, fault_dpidle_restored=TRUE, wake_lock=1.
     *   29c: If exit_deep_idle fails inside stp_psm_transport_fault_notify() -> returns FAIL,
     *        records fault_dpidle_restore_failed=TRUE, keeps wake_lock=1 and traffic blocked. */
    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_fault_in_enter_dpidle = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_enter_dpidle_calls == 1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.fault_dpidle_restored == MTK_WCN_BOOL_TRUE);
    assert(p.fault_dpidle_restore_failed == MTK_WCN_BOOL_FALSE);
    assert(p.wake_lock.count == 1);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(p.work_state == INACT);

    reset_mocks(&p, ACT, 1);
    p.wmt_notify = wmt_notify_running_pwr_sv;
    memcpy(g_mock_rx_buf, WMT_SLEEP_EVT, sizeof(WMT_SLEEP_EVT));
    g_mock_rx_len = sizeof(WMT_SLEEP_EVT);
    g_mock_fault_after_final_read = 1;
    r = _stp_psm_notify_wmt(&p, SLEEP);
    assert(g_mock_fault_thread_spawned == 1);
    assert(atomic_load(&g_mock_fault_published) == 1);
    assert(pthread_join(g_mock_fault_thread, NULL) == 0);
    assert(g_mock_enter_dpidle_calls == 1);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_FALSE);
    assert(p.fault_dpidle_restored == MTK_WCN_BOOL_TRUE);
    assert(p.fault_dpidle_restore_failed == MTK_WCN_BOOL_FALSE);
    assert(p.wake_lock.count == 1);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    assert(p.work_state == INACT);

    reset_mocks(&p, INACT, 0);
    g_mock_transport_fault = 1;
    g_mock_exit_dpidle_ret = -EIO;
    r = stp_psm_transport_fault_notify(&p);
    assert(r == STP_PSM_OPERATION_FAIL);
    assert(g_mock_exit_dpidle_calls == 1);
    assert(p.host_in_dpidle == MTK_WCN_BOOL_TRUE);
    assert(p.fault_dpidle_restored == MTK_WCN_BOOL_FALSE);
    assert(p.fault_dpidle_restore_failed == MTK_WCN_BOOL_TRUE);
    assert(p.wake_lock.count == 1);
    assert(osal_test_bit(STP_PSM_BLOCK_DATA_EN, &p.flag));
    assert(osal_test_bit(STP_PSM_WMT_EVENT_DISABLE_MONITOR, &p.flag));
    printf("PASS 29: late transport fault restores BTIF from deep idle across all SLEEP/notify interleavings and records restore status\n");

    /* 30. Codex 0163 Step 2 Blocker #2: STP_WMT_LAST_CLOSE set during teardown immediately aborts
     * queued stp_do_tx_timeout() with 0 BTIF diag, 0 resync, 0 resend, 0 timer rearm. */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.tx_timer.active = 1;
    stp_core_ctx.wmt_last_close = 1;
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 0);
    assert(g_mock_resync_tx_calls == 0);
    assert(g_mock_resend_tx_calls == 0);
    assert(g_mock_timer_start_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);
    printf("PASS 30: STP_WMT_LAST_CLOSE aborts queued stp_do_tx_timeout() before touching BTIF/sys_if_tx/stp_dbg\n");

    /* 31. Codex 0164 Finding #1: Retry ALREADY in progress when STP_WMT_LAST_CLOSE becomes 1:
     *   31a: WMT_LAST_CLOSE arrives during BTIF diag -> 0 resync, 0 resend, 0 timer_start, 0 assert, 0 cpupcr.
     *   31b: WMT_LAST_CLOSE arrives during resend -> 0 timer_start, 0 assert, 0 cpupcr.
     *   31c: WMT_LAST_CLOSE arrives right after stp_ctx_unlock() on final retry -> 0 btm_dump, 0 assert. */
    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.sequence.retry_times = MTKSTP_RETRY_LIMIT;
    stp_core_ctx.tx_timer.active = 1;
    g_mock_close_in_diag = 1;
    stp_do_tx_timeout();
    assert(g_mock_btif_diag_calls == 1);
    assert(g_mock_resync_tx_calls == 0);
    assert(g_mock_resend_tx_calls == 0);
    assert(g_mock_timer_start_calls == 0);
    assert(g_mock_assert_calls == 0);
    assert(g_mock_btm_dump_calls == 0);
    assert(g_mock_cpupcr_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);

    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.sequence.retry_times = MTKSTP_RETRY_LIMIT;
    stp_core_ctx.tx_timer.active = 1;
    g_mock_close_in_resend = 1;
    stp_do_tx_timeout();
    assert(g_mock_resend_tx_calls == 1);
    assert(g_mock_timer_start_calls == 0);
    assert(g_mock_assert_calls == 0);
    assert(g_mock_btm_dump_calls == 0);
    assert(g_mock_cpupcr_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);

    reset_mocks(&p, ACT, 1);
    stp_core_ctx.sequence.rxack = 0;
    stp_core_ctx.sequence.txseq = 2;
    stp_core_ctx.sequence.winspace = MTKSTP_WINSIZE - 1;
    stp_core_ctx.sequence.retry_times = MTKSTP_RETRY_LIMIT;
    stp_core_ctx.tx_timer.active = 1;
    g_mock_close_on_ctx_unlock = 1;
    stp_do_tx_timeout();
    assert(g_mock_btm_dump_calls == 0);
    assert(g_mock_assert_calls == 0);
    assert(stp_core_ctx.tx_timer.active == 0);
    printf("PASS 31: in-progress retry aborts on mid-flight STP_WMT_LAST_CLOSE before rearm/assert/cpupcr\n");

    /* 32. Codex 0164 Finding #2: Verbatim stp_psm_init() unwinds every failure point with
     * 0 live kthreads, 0 live monitors, 0 leaked allocations, 0 leaked FIFO/wake_lock, 0 registered callbacks. */
    for (int mode = 0; mode < 5; mode++) {
        reset_mocks(&p, ACT, 0);
        if (mode == 0) g_mock_fail_malloc_at = 1;       /* g_stp_psm_dbg OOM */
        if (mode == 1) g_mock_fail_malloc_at = 2;       /* g_stp_psm_opid_dbg OOM */
        if (mode == 2) g_mock_fail_thread_create = 1;   /* osal_thread_create fail */
        if (mode == 3) g_mock_fail_init_monitor = 1;    /* _stp_psm_init_monitor fail */
        if (mode == 4) g_mock_fail_thread_run = 1;      /* osal_thread_run fail */
        assert(stp_psm_init() == NULL);
        assert(g_mock_threads_live == 0);
        assert(g_mock_monitor_live == 0);
        assert(g_mock_alloc_live == 0);
        assert(g_stp_psm_dbg == NULL);
        assert(g_stp_psm_opid_dbg == NULL);
        assert(g_mock_fifo_live == 0);
        assert(g_mock_wakelock_live == 0);
        assert(g_mock_fault_cb_registered == 0);
    }
    /* Healthy stp_psm_init() succeeds with 1 thread, 1 monitor, 2 dbg allocs, 1 fault cb */
    reset_mocks(&p, ACT, 0);
    assert(stp_psm_init() == &p);
    assert(g_mock_threads_live == 1);
    assert(g_mock_monitor_live == 1);
    assert(g_mock_alloc_live == 2);
    assert(g_mock_fault_cb_registered == 1);
    osal_free(g_stp_psm_dbg); g_stp_psm_dbg = NULL;
    osal_free(g_stp_psm_opid_dbg); g_stp_psm_opid_dbg = NULL;
    printf("PASS 32: verbatim stp_psm_init() unwinds all 5 failure points cleanly (0 leaked kthreads/timers/allocs)\n");

    /* 32b. Closing wmt_lib_put_act_op_wait() cancels immediately without enqueueing to stopped mtk_wmtd */
    reset_mocks(&p, ACT, 1);
    wmt_lib_closing = true;
    OSAL_OP rst_op;
    memset(&rst_op, 0, sizeof(rst_op));
    rst_op.op.opId = WMT_OPID_HW_RST;
    rst_op.signal.timeoutValue = 1000;
    assert(wmt_lib_put_act_op_wait(&rst_op) == -EIO);
    assert(g_mock_wmt_put_op_calls == 0);
    printf("PASS 32b: wmt_lib_put_act_op_wait() rejects ops immediately when wmt_lib_closing is set\n");

    printf("ALL 36 CORE PSM/WMT/BTIF/STP CHECKS PASSED\n");
    return 0;
}
"""

# Static check: production STP, BTM, MT6739, BTIF, OSAL, and teardown paths enforce transport fault & safe join order
fn_send_no_ps = extract_func(STP_CORE, r"^INT32 stp_send_data_no_ps\(PUINT8 buffer, UINT32 length, UINT8 type\)")
assert "STP_FW_COREDUMP_FLAG(stp_core_ctx) != 0" in fn_send_no_ps, "Missing coredump guard in stp_send_data_no_ps"
assert "wmt_plat_transport_fault()" in fn_send_no_ps, "Missing transport_fault guard in stp_send_data_no_ps"
fn_send_ack = extract_func(STP_CORE, r"^static VOID stp_send_ack\(UINT8 txAck, UINT8 nak\)")
assert "wmt_plat_transport_fault()" in fn_send_ack, "Missing transport_fault guard in stp_send_ack"
fn_btif_send = extract_func(MTK_BTIF, r"^int _btif_send_data\(p_mtk_btif p_btif,\s*\n\s*const unsigned char \*p_buf, unsigned int buf_len\)")
assert "mtk_wcn_mainline_transport_fault()" in fn_btif_send, "Missing transport_fault guard in _btif_send_data"
fn_btif_dump = extract_func(MTK_BTIF, r"^int btif_dump_reg\(p_mtk_btif p_btif, ENUM_BTIF_REG_ID flag\)")
assert "mtk_wcn_mainline_transport_fault()" in fn_btif_dump, "Missing transport_fault guard in btif_dump_reg"
fn_btif_enter = extract_func(MTK_BTIF, r"^int _btif_enter_dpidle\(p_mtk_btif p_btif\)")
assert "mtk_wcn_mainline_transport_fault()" in fn_btif_enter, "Missing transport_fault guard in _btif_enter_dpidle"
fn_btif_enter_on = extract_func(MTK_BTIF, r"^int _btif_enter_dpidle_from_on\(p_mtk_btif p_btif\)")
assert "mtk_wcn_mainline_transport_fault()" in fn_btif_enter_on, "Missing transport_fault guard in _btif_enter_dpidle_from_on"
STP_BTIF = ROOT / "connectivity/wmt/common_main/linux/stp_btif.c"
fn_stp_btif_tx = extract_func(STP_BTIF, r"^INT32 mtk_wcn_consys_stp_btif_tx\(const PUINT8 pBuf, const UINT32 len, PUINT32 written_len\)")
assert "wmt_plat_transport_fault()" in fn_stp_btif_tx, "Missing transport_fault guard in mtk_wcn_consys_stp_btif_tx"
fn_stp_btif_log = extract_func(STP_BTIF, r"^INT32 mtk_wcn_consys_stp_btif_logger_ctrl\(ENUM_BTIF_DBG_ID flag\)")
assert "wmt_plat_transport_fault()" in fn_stp_btif_log, "Missing transport_fault guard in mtk_wcn_consys_stp_btif_logger_ctrl"
BTM_CORE = ROOT / "connectivity/wmt/common_main/core/btm_core.c"
fn_btm_assert = extract_func(BTM_CORE, r"^static inline INT32 _stp_btm_do_fw_assert\(MTKSTP_BTM_T \*stp_btm\)")
assert "wmt_plat_transport_fault()" in fn_btm_assert, "Missing transport_fault guard in _stp_btm_do_fw_assert"
MT6739_C = ROOT / "connectivity/wmt/common_main/platform/mt6739.c"
fn_mt6739_assert = extract_func(MT6739_C, r"^static VOID force_trigger_assert_debug_pin\(VOID\)")
assert "mtk_wcn_mainline_transport_fault()" in fn_mt6739_assert, "Missing transport_fault guard in force_trigger_assert_debug_pin"
OSAL_C = ROOT / "connectivity/wmt/common_main/linux/osal.c"
fn_osal_stop = extract_func(OSAL_C, r"^INT32 osal_thread_stop\(P_OSAL_THREAD pThread\)")
assert "pThread->pThread = NULL;" in fn_osal_stop and "/* pThread->pThread = NULL; */" not in fn_osal_stop, "osal_thread_stop must clear pThread->pThread"

# Static check (Patch 0164/0165): teardown uses timer_shutdown_sync, guards BTM assert on WMT_LAST_CLOSE,
# joins BTM/PSM workers and cancels fault_work BEFORE clearing sys_if_tx or freeing stp_dbg/locks,
# and unwinds partial STP/BTM/WMT initialization cleanly.
fn_osal_shutdown = extract_func(OSAL_C, r"^INT32 osal_timer_shutdown_sync\(P_OSAL_TIMER pTimer\)")
assert "timer_shutdown_sync(timer);" in fn_osal_shutdown, "osal_timer_shutdown_sync must call timer_shutdown_sync"
fn_stp_stop = extract_func(STP_CORE, r"^VOID mtk_wcn_stp_stop_workers\(VOID\)")
assert fn_stp_stop.index("STP_SET_WMT_LAST_CLOSE(stp_core_ctx, 1)") < fn_stp_stop.index("osal_timer_shutdown_sync(&stp_core_ctx.tx_timer)"), "must set WMT_LAST_CLOSE before shutting down tx_timer"
assert fn_stp_stop.index("osal_timer_shutdown_sync(&stp_core_ctx.tx_timer)") < fn_stp_stop.index("stp_btm_deinit("), "must shut down tx_timer before stp_btm_deinit"
assert fn_stp_stop.index("stp_btm_deinit(") < fn_stp_stop.index("STP_SET_BTM_CORE(stp_core_ctx, NULL)"), "must clear BTM_CORE after stp_btm_deinit"
assert fn_stp_stop.index("stp_psm_deinit(") < fn_stp_stop.index("STP_SET_PSM_CORE(stp_core_ctx, NULL)"), "must clear PSM_CORE after stp_psm_deinit"
assert fn_stp_stop.rindex("osal_timer_shutdown_sync(&stp_core_ctx.tx_timer)") > fn_stp_stop.index("stp_psm_deinit("), "must shut down tx_timer after workers join"
fn_btm_deinit = extract_func(BTM_CORE, r"^INT32 stp_btm_deinit\(MTKSTP_BTM_T \*stp_btm\)")
assert fn_btm_deinit.index("osal_timer_shutdown_sync(&stp_btm->trigger_assert_timer)") < fn_btm_deinit.index("osal_thread_destroy(&stp_btm->BTMd)"), "must shut down trigger_assert_timer before joining BTMd"
assert fn_btm_deinit.rindex("osal_timer_shutdown_sync(&stp_btm->trigger_assert_timer)") > fn_btm_deinit.index("osal_thread_destroy(&stp_btm->BTMd)"), "must shut down trigger_assert_timer after joining BTMd"
assert "mtk_wcn_stp_get_wmt_last_close()" in fn_btm_assert, "_stp_btm_do_fw_assert must check WMT_LAST_CLOSE"
fn_btm_init = extract_func(BTM_CORE, r"^MTKSTP_BTM_T \*stp_btm_init\(VOID\)")
assert "osal_thread_destroy(&stp_btm->BTMd)" in fn_btm_init and "osal_timer_shutdown_sync(&stp_btm->trigger_assert_timer)" in fn_btm_init, "stp_btm_init must unwind thread and timer on error"
fn_stp_init = extract_func(STP_CORE, r"^INT32 mtk_wcn_stp_init\(const mtkstp_callback \* const cb_func\)")
assert "mtk_wcn_stp_deinit();" in fn_stp_init, "mtk_wcn_stp_init ERROR path must call mtk_wcn_stp_deinit()"
WMT_DEV_C = ROOT / "connectivity/wmt/common_main/linux/wmt_dev.c"
fn_wmt_init = extract_func(WMT_DEV_C, r"^static INT32 WMT_init\(VOID\)")
assert "ret = stp_drv_init();" in fn_wmt_init and "goto err_sdio;" in fn_wmt_init, "WMT_init must check stp_drv_init() return value and unwind"
fn_psm_deinit_mon = extract_func(PSM_CORE, r"^static inline INT32 _stp_psm_deinit_monitor\(MTKSTP_PSM_T \*stp_psm\)")
assert "osal_timer_shutdown_sync(&stp_psm->psm_timer)" in fn_psm_deinit_mon, "_stp_psm_deinit_monitor must use timer_shutdown_sync"
fn_stp_deinit = extract_func(STP_CORE, r"^INT32 mtk_wcn_stp_deinit\(VOID\)")
assert fn_stp_deinit.index("mtk_wcn_stp_stop_workers()") < fn_stp_deinit.index("sys_if_tx = NULL"), "must stop workers before clearing sys_if_tx"
assert fn_stp_deinit.index("mtk_wcn_stp_stop_workers()") < fn_stp_deinit.index("stp_dbg_deinit("), "must stop workers before stp_dbg_deinit"
fn_wmt_deinit = extract_func(WMT_LIB, r"^INT32 wmt_lib_deinit\(VOID\)")
assert fn_wmt_deinit.index("mutex_lock(&pDevWmt->rActiveOpQ.sLock.lock);") < fn_wmt_deinit.index("WRITE_ONCE(wmt_lib_closing, true);"), "must lock rActiveOpQ.sLock before setting wmt_lib_closing"
assert fn_wmt_deinit.index("mtk_wcn_stp_set_wmt_last_close(1);") < fn_wmt_deinit.index("osal_thread_stop(pThraed);"), "must set WMT_LAST_CLOSE before stopping wmtd"
assert fn_wmt_deinit.index("osal_thread_stop(pThraed);") < fn_wmt_deinit.index("mtk_wcn_stp_stop_workers();"), "must stop wmtd before stp_stop_workers"
assert fn_wmt_deinit.index("mtk_wcn_stp_stop_workers();") < fn_wmt_deinit.index("iRet = wmt_plat_deinit();"), "must stop STP workers before wmt_plat_deinit"
fn_wmtd_thread = extract_func(WMT_LIB, r"^static INT32 wmtd_thread\(void \*pvData\)")
assert "wmt_lib_state_init();" in fn_wmtd_thread, "wmtd_thread must drain/cancel queued ops via wmt_lib_state_init() before exiting"
fn_psm_deinit = extract_func(PSM_CORE, r"^INT32 stp_psm_deinit\(MTKSTP_PSM_T \*stp_psm\)")
assert fn_psm_deinit.index("wmt_plat_unregister_transport_fault_cb(") < fn_psm_deinit.index("cancel_work_sync(&stp_psm->fault_work)"), "must unregister fault cb before cancel_work_sync"
assert fn_psm_deinit.index("cancel_work_sync(&stp_psm->fault_work)") < fn_psm_deinit.index("osal_thread_destroy(&stp_psm->PSMd)"), "must flush fault_work before joining PSMd"
assert fn_psm_deinit.index("osal_thread_destroy(&stp_psm->PSMd)") < fn_psm_deinit.index("osal_free(g_stp_psm_dbg)"), "must join PSMd before freeing g_stp_psm_dbg"
assert fn_psm_deinit.index("osal_thread_destroy(&stp_psm->PSMd)") < fn_psm_deinit.index("mutex_destroy(&stp_psm->dpidle_lock)"), "must join PSMd before destroying dpidle_lock"
assert fn_psm_deinit.rindex("_stp_psm_deinit_monitor(stp_psm)") > fn_psm_deinit.index("osal_thread_destroy(&stp_psm->PSMd)"), "must stop monitor timer again after joining PSMd"
STP_DBG_C = ROOT / "connectivity/wmt/common_main/linux/stp_dbg.c"
fn_dbg_deinit = extract_func(STP_DBG_C, r"^INT32 stp_dbg_deinit\(MTKSTP_DBG_T \*stp_dbg\)")
assert "g_core_dump = NULL;" in fn_dbg_deinit and "g_stp_dbg_cpupcr = NULL;" in fn_dbg_deinit and "g_stp_dbg_dmaregs = NULL;" in fn_dbg_deinit, "stp_dbg_deinit must null global pointers"
MAINLINE_C = ROOT / "mtk_wcn_mainline.c"
fn_latch_fault = extract_func(MAINLINE_C, r"^void mtk_wcn_mainline_latch_transport_fault\(const char \*reason\)")
assert "transport_fault_cb(transport_fault_cb_ctx)" in fn_latch_fault, "latch_transport_fault must notify registered callback"

code = (
    HARNESS.replace("__FN_GET_STATE__", fn_get_state)
    .replace("__FN_SET_STATE__", fn_set_state)
    .replace("__FN_BLOCK_TRAFFIC__", fn_block_traffic)
    .replace("__FN_HOLD_DATA__", fn_hold_data)
    .replace("__FN_RELEASE_DATA__", fn_release_data)
    .replace("__FN_ENTER_HW__", fn_enter_hw)
    .replace("__FN_EXIT_HW__", fn_exit_hw)
    .replace("__FN_WAKE_UNLOCK_SAFE__", fn_wake_unlock_safe)
    .replace("__FN_COREDUMP_NOTIFY_PUB__", fn_coredump_notify_pub)
    .replace("__FN_COREDUMP_NOTIFY__", fn_coredump_notify)
    .replace("__FN_FAULT_NOTIFY__", fn_fault_notify)
    .replace("__FN_PSM_INIT__", fn_psm_init)
    .replace("__FN_PSM_RESET__", fn_psm_reset)
    .replace("__FN_PUBLISH_COREDUMP__", fn_publish_coredump)
    .replace("__FN_COREDUMP_CTRL__", fn_coredump_ctrl)
    .replace("__FN_DO_TX_TIMEOUT__", fn_do_tx_timeout)
    .replace("__FN_TRACE32_DUMP__", fn_trace32_dump)
    .replace("__FN_PARSER_FULL__", fn_parser_full)
    .replace("__FN_PWR_SV__", fn_pwr_sv)
    .replace("__FN_PS_ACTION__", fn_ps_action)
    .replace("__FN_PS_DO_SLEEP__", fn_ps_do_sleep)
    .replace("__FN_PS_DO_WAKEUP__", fn_ps_do_wakeup)
    .replace("__FN_PS_DO_HOST__", fn_ps_do_host)
    .replace("__FN_PS_HANDLER__", fn_ps_handler)
    .replace("__FN_PUT_ACT_OP_WAIT__", fn_put_act_op_wait)
    .replace("__FN_REDUNDANT__", fn_redundant)
    .replace("__FN_WAIT__", fn_wait)
    .replace("__FN_NOTIFY_STP_SEQ__", fn_notify_stp_seq)
    .replace("__FN_NOTIFY_STP__", fn_notify_stp)
    .replace("__FN_NOTIFY_WMT__", fn_notify_wmt)
    .replace("__FN_BTIF_EXIT__", fn_btif_exit)
)

with tempfile.TemporaryDirectory() as td:
    src = pathlib.Path(td) / "psm_reg.c"
    exe = pathlib.Path(td) / "psm_reg"
    src.write_text(code)
    subprocess.run(["gcc", "-pthread", "-Wall", "-Wextra", "-Werror", "-Wno-pointer-sign", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-const-variable", "-Wno-unused-but-set-variable", "-o", str(exe), str(src)], check=True)
    res = subprocess.run([str(exe)], text=True, capture_output=True)
    print(res.stdout, end="")
    if res.stderr:
        print(res.stderr, file=sys.stderr, end="")
    if res.returncode != 0:
        sys.exit(res.returncode)

    # Second verbatim compilation unit (Patch 0166):
    # - Real production _osal_fifo_init, _osal_fifo_deinit, osal_fifo_init, osal_fifo_deinit + stp_psm_init
    # - Real production mtk_wcn_stp_wmt_trg_assert, _stp_btm_do_fw_assert, _stp_btm_dump_type, _stp_btm_handler
    fn_osal_fifo_init_int = extract_func(OSAL_C, r"^INT32 _osal_fifo_init\(OSAL_FIFO \*pFifo, PUINT8 buf, UINT32 size\)")
    fn_osal_fifo_deinit_int = extract_func(OSAL_C, r"^INT32 _osal_fifo_deinit\(OSAL_FIFO \*pFifo\)")
    fn_osal_fifo_init_pub = extract_func(OSAL_C, r"^INT32 osal_fifo_init\(P_OSAL_FIFO pFifo, UINT8 \*buffer, UINT32 size\)")
    fn_osal_fifo_deinit_pub = extract_func(OSAL_C, r"^VOID osal_fifo_deinit\(P_OSAL_FIFO pFifo\)")
    fn_stp_trg_assert = extract_func(STP_CORE, r"^INT32 mtk_wcn_stp_wmt_trg_assert\(VOID\)")
    fn_btm_dump_type = extract_func(BTM_CORE, r"^static inline INT32 _stp_btm_dump_type\(MTKSTP_BTM_T \*stp_btm, ENUM_STP_BTM_OPID_T opid\)")
    fn_btm_handler = extract_func(BTM_CORE, r"^static INT32 _stp_btm_handler\(MTKSTP_BTM_T \*stp_btm, P_STP_BTM_OP pStpOp\)")
    fn_wmt_put_op = extract_func(WMT_LIB, r"^static MTK_WCN_BOOL wmt_lib_put_op\(P_OSAL_OP_Q pOpQ, P_OSAL_OP pOp\)")
    fn_wmt_get_op = extract_func(WMT_LIB, r"^static P_OSAL_OP wmt_lib_get_op\(P_OSAL_OP_Q pOpQ\)")
    fn_wmt_state_init = extract_func(WMT_LIB, r"^VOID wmt_lib_state_init\(VOID\)")

    HARNESS2 = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int32_t INT32;
typedef uint32_t UINT32;
typedef uint8_t UINT8;
typedef int8_t INT8;
typedef char *PINT8;
typedef uint8_t *PUINT8;
typedef void VOID;
typedef void *PVOID;
typedef size_t SIZE_T;
typedef int MTK_WCN_BOOL;
#define MTK_WCN_BOOL_FALSE 0
#define MTK_WCN_BOOL_TRUE  1
#define GFP_ATOMIC 0
#define pr_err(...) do {} while (0)
#define STP_INFO_FUNC(...) do {} while (0)
#define STP_WARN_FUNC(...) do {} while (0)
#define STP_ERR_FUNC(...)  do {} while (0)
#define STP_BTM_DBG_FUNC(...)  do {} while (0)
#define STP_BTM_INFO_FUNC(...) do {} while (0)
#define STP_BTM_WARN_FUNC(...) do {} while (0)
#define STP_BTM_ERR_FUNC(...)  do {} while (0)
#define STP_PSM_DBG_FUNC(...)  do {} while (0)
#define STP_PSM_ERR_FUNC(...)  do {} while (0)
#define osal_sizeof(x) sizeof(x)
static inline bool is_power_of_2(UINT32 n) { return n != 0 && (n & (n - 1)) == 0; }

/* Kernel allocator & kfifo mocks with exact leak/NULL-deref assertions */
struct kfifo {
    void *data;
    UINT32 size;
    int allocated;
};
static int g_kzalloc_fail = 0;
static int g_kfifo_alloc_fail = 0;
static int g_kmalloc_live = 0;
static int g_kfifo_buf_live = 0;
static void *kzalloc(size_t sz, int gfp) {
    (void)gfp;
    if (g_kzalloc_fail) return NULL;
    void *p = calloc(1, sz);
    if (p) g_kmalloc_live++;
    return p;
}
static void kfree(void *p) {
    if (p) {
        g_kmalloc_live--;
        free(p);
    }
}
static int kfifo_alloc(struct kfifo *f, UINT32 sz, int gfp) {
    (void)gfp;
    assert(f != NULL); /* proves NULL kzalloc is never passed to kfifo_alloc! */
    if (g_kfifo_alloc_fail) return -ENOMEM;
    f->data = calloc(1, sz);
    assert(f->data != NULL);
    f->size = sz;
    f->allocated = 1;
    g_kfifo_buf_live++;
    return 0;
}
static int kfifo_init(struct kfifo *f, void *buf, UINT32 sz) {
    assert(f != NULL);
    f->data = buf;
    f->size = sz;
    f->allocated = 0;
    return 0;
}
static void kfifo_free(struct kfifo *f) {
    assert(f != NULL);
    assert(f->allocated); /* proves kfifo_free is never called on caller-supplied external storage! */
    if (f->allocated && f->data) {
        free(f->data);
        f->data = NULL;
        f->allocated = 0;
        g_kfifo_buf_live--;
    }
}

typedef struct _OSAL_FIFO_ OSAL_FIFO, *P_OSAL_FIFO;
struct _OSAL_FIFO_ {
    PVOID pFifoBody;
    bool owns_buf;
    INT32 (*FifoInit)(OSAL_FIFO *, PUINT8, UINT32);
    INT32 (*FifoDeInit)(OSAL_FIFO *);
    INT32 (*FifoSz)(OSAL_FIFO *);
    INT32 (*FifoAvailSz)(OSAL_FIFO *);
    INT32 (*FifoLen)(OSAL_FIFO *);
    INT32 (*FifoIsEmpty)(OSAL_FIFO *);
    INT32 (*FifoIsFull)(OSAL_FIFO *);
    UINT32 (*FifoDataIn)(OSAL_FIFO *, const PVOID, UINT32);
    UINT32 (*FifoDataOut)(OSAL_FIFO *, PVOID, UINT32);
    UINT32 (*FifoDataOutPeek)(OSAL_FIFO *, PVOID, UINT32);
    INT32 (*FifoReset)(OSAL_FIFO *);
};
static INT32 _osal_fifo_size(OSAL_FIFO *p) { (void)p; return 0; }
static INT32 _osal_fifo_avail_size(OSAL_FIFO *p) { (void)p; return 0; }
static INT32 _osal_fifo_len(OSAL_FIFO *p) { (void)p; return 0; }
static INT32 _osal_fifo_is_empty(OSAL_FIFO *p) { (void)p; return 1; }
static INT32 _osal_fifo_is_full(OSAL_FIFO *p) { (void)p; return 0; }
static UINT32 _osal_fifo_data_in(OSAL_FIFO *p, const PVOID b, UINT32 s) { (void)p; (void)b; (void)s; return 0; }
static UINT32 _osal_fifo_data_out(OSAL_FIFO *p, PVOID b, UINT32 s) { (void)p; (void)b; (void)s; return 0; }
static UINT32 _osal_fifo_data_out_peek(OSAL_FIFO *p, PVOID b, UINT32 s) { (void)p; (void)b; (void)s; return 0; }
static INT32 _osal_fifo_reset(OSAL_FIFO *p) { (void)p; return 0; }
static VOID osal_fifo_deinit(P_OSAL_FIFO pFifo);

/* Minimal mocks for verbatim stp_psm_init() */
typedef enum { ACT = 0 } MTKSTP_PSM_STATE_T;
typedef enum { SLEEP = 0 } MTKSTP_PSM_ACTION_T;
#define STP_OP_BUF_SIZE 4
#define STP_OPID_PSM_INALID 4
#define STP_PSM_FIFO_SIZE 8192
#define STP_PSM_IDLE_TIME_SLEEP 5000
#define STP_PSM_WAIT_EVENT_TIMEOUT 6000
#define PSM_THREAD_NAME "mtk_stp_psm"
typedef struct { unsigned long data; } OSAL_BIT_OP_VAR;
typedef struct { pthread_mutex_t lock; } OSAL_SLEEPABLE_LOCK;
typedef struct { int d; } OSAL_UNSLEEPABLE_LOCK;
typedef struct { UINT32 timeoutValue; } OSAL_EVENT;
typedef struct { int count; char name[16]; int init_flag; } OSAL_WAKE_LOCK;
struct mutex { int d; };
struct work_struct { int d; };
struct completion { int d; };
typedef struct { pthread_mutex_t m; } spinlock_t;
static inline void spin_lock(spinlock_t *l) { pthread_mutex_lock(&l->m); }
static inline void spin_unlock(spinlock_t *l) { pthread_mutex_unlock(&l->m); }
typedef struct { void *pThread; PVOID pThreadData; PVOID pThreadFunc; char threadName[32]; } OSAL_THREAD, *P_OSAL_THREAD;
typedef struct {
    UINT32 timeoutValue;
    struct completion comp;
    pthread_mutex_t mtx;
    pthread_cond_t cv;
    int signaled;
} OSAL_SIGNAL, *P_OSAL_SIGNAL;
typedef struct { UINT32 opId; unsigned long au4OpData[4]; } OSAL_OP_DAT, STP_BTM_OP, *P_STP_BTM_OP;
typedef struct { OSAL_OP_DAT op; OSAL_SIGNAL signal; INT32 result; UINT32 owner; } OSAL_OP, *P_OSAL_OP;
#define WMT_OP_BUF_SIZE 8
typedef struct {
    OSAL_SLEEPABLE_LOCK sLock;
    UINT32 read, write, size;
    P_OSAL_OP queue[WMT_OP_BUF_SIZE];
} OSAL_OP_Q, *P_OSAL_OP_Q;
#define RB_SIZE(q) ((q)->size)
#define RB_MASK(q) (RB_SIZE(q) - 1)
#define RB_EMPTY(q) ((q)->read == (q)->write)
#define RB_COUNT(q) ((q)->write - (q)->read)
#define RB_FULL(q) (RB_COUNT(q) >= RB_SIZE(q))
#define RB_INIT(q, sz) do { (q)->read = 0; (q)->write = 0; (q)->size = (sz); } while (0)
#define RB_PUT(q, v) do { if (!RB_FULL(q)) { (q)->queue[(q)->write & RB_MASK(q)] = (v); (q)->write++; } } while (0)
#define RB_GET(q, v) do { if (!RB_EMPTY(q)) { (v) = (q)->queue[(q)->read & RB_MASK(q)]; (q)->read++; } else { (v) = NULL; } } while (0)
#define INIT_WORK(w, fn) do { (void)(w); (void)(fn); } while (0)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define WMT_DBG_FUNC(...) do {} while (0)
#define WMT_WARN_FUNC(...) do {} while (0)
#define WMT_ERR_FUNC(...) do {} while (0)
#define osal_assert(x) do { (void)(x); } while (0)
#define osal_opq_dump(n, q) do { (void)(n); (void)(q); } while (0)
#define WMT_OPID_HW_RST 10
#define WMT_OPID_SW_RST 11
#define WMT_OPID_GPIO_STATE 12
#define WMT_OP_OWN_FREE 0
#define WMT_OP_OWN_QUEUED 1
#define WMT_OP_OWN_RUNNING 2
#define WMT_OP_OWN_DONE 3
#define WMT_OP_OWN_ABANDONED 4
#define WMT_STAT_RST_ON 0
typedef struct {
    OSAL_OP_Q rFreeOpQ;
    OSAL_OP_Q rActiveOpQ;
    OSAL_EVENT rWmtdWq;
    OSAL_THREAD thread;
    OSAL_BIT_OP_VAR state;
} DEV_WMT, *P_DEV_WMT;
static DEV_WMT gDevWmt;
static spinlock_t wmt_op_own_lock = { PTHREAD_MUTEX_INITIALIZER };
static bool wmt_rst_abandoned = false;
static bool wmt_lib_closing = false;
static int g_close_before_put_lock = 0;
static int g_wmt_wait_calls = 0;
static _Atomic int g_waiter_in_wait = 0;
static int g_waiter_rc = -999;
static inline void wait_for_completion(struct completion *c) { (void)c; }
static int osal_test_bit(int bit, OSAL_BIT_OP_VAR *v) { return (v->data & (1UL << bit)) != 0; }
static int osal_op_is_wait_for_signal(P_OSAL_OP op) { return op && op->signal.timeoutValue != 0; }
static MTK_WCN_BOOL wmt_lib_op_refs_caller_mem(P_OSAL_OP op) { (void)op; return MTK_WCN_BOOL_FALSE; }
static void osal_trigger_event(OSAL_EVENT *e) { (void)e; }
static INT32 osal_lock_sleepable_lock(OSAL_SLEEPABLE_LOCK *l) {
    if (g_close_before_put_lock && l == &gDevWmt.rActiveOpQ.sLock) {
        g_close_before_put_lock = 0;
        pthread_mutex_lock(&gDevWmt.rActiveOpQ.sLock.lock);
        WRITE_ONCE(wmt_lib_closing, true);
        pthread_mutex_unlock(&gDevWmt.rActiveOpQ.sLock.lock);
    }
    pthread_mutex_lock(&l->lock);
    return 0;
}
static INT32 osal_unlock_sleepable_lock(OSAL_SLEEPABLE_LOCK *l) {
    pthread_mutex_unlock(&l->lock);
    return 0;
}
static VOID osal_raise_signal(P_OSAL_SIGNAL s) {
    pthread_mutex_lock(&s->mtx);
    s->signaled = 1;
    pthread_cond_broadcast(&s->cv);
    pthread_mutex_unlock(&s->mtx);
}
static INT32 osal_wait_for_signal_timeout(P_OSAL_SIGNAL s, OSAL_THREAD *t) {
    (void)t;
    g_wmt_wait_calls++;
    pthread_mutex_lock(&s->mtx);
    atomic_store(&g_waiter_in_wait, 1);
    while (!s->signaled)
        pthread_cond_wait(&s->cv, &s->mtx);
    pthread_mutex_unlock(&s->mtx);
    return 1;
}
typedef struct { OSAL_UNSLEEPABLE_LOCK lock; } STP_PSM_RECORD_T, STP_PSM_OPID_RECORD;
static STP_PSM_RECORD_T *g_stp_psm_dbg = NULL;
static STP_PSM_OPID_RECORD *g_stp_psm_opid_dbg = NULL;
typedef struct {
    MTKSTP_PSM_STATE_T work_state;
    INT32 (*wmt_notify)(MTKSTP_PSM_ACTION_T);
    MTK_WCN_BOOL (*is_wmt_quick_ps_support)(VOID);
    INT32 idle_time_to_sleep;
    OSAL_BIT_OP_VAR flag;
    PVOID stp_tx_cb;
    OSAL_FIFO hold_fifo;
    OSAL_SLEEPABLE_LOCK user_lock, hold_fifo_spinlock_global, stp_psm_lock;
    OSAL_UNSLEEPABLE_LOCK wq_spinlock;
    struct mutex dpidle_lock;
    struct work_struct fault_work;
    MTK_WCN_BOOL host_in_dpidle, coredump_wake_held, coredump_block_owned;
    MTK_WCN_BOOL fault_dpidle_restored, fault_dpidle_restore_failed;
    OSAL_WAKE_LOCK wake_lock;
    OSAL_EVENT STPd_event, wait_wmt_q;
    OSAL_OP_Q rFreeOpQ, rActiveOpQ;
    OSAL_OP arQue[STP_OP_BUF_SIZE];
    UINT32 last_active_opId, wait_seq, pending_seq, reset_gen;
    OSAL_THREAD PSMd;
} MTKSTP_PSM_T;
static MTKSTP_PSM_T g_psm_inst;
static MTKSTP_PSM_T *stp_psm = &g_psm_inst;
static int g_psm_threads = 0;
static INT32 wmt_lib_ps_stp_cb(MTKSTP_PSM_ACTION_T a) { (void)a; return 0; }
static MTK_WCN_BOOL wmt_lib_is_quick_ps_support(VOID) { return MTK_WCN_BOOL_FALSE; }
static VOID stp_psm_set_sleep_enable(MTKSTP_PSM_T *p) { (void)p; }
static VOID osal_fifo_reset(P_OSAL_FIFO f) { (void)f; }
static VOID osal_sleepable_lock_init(OSAL_SLEEPABLE_LOCK *l) { pthread_mutex_init(&l->lock, NULL); }
static VOID osal_sleepable_lock_deinit(OSAL_SLEEPABLE_LOCK *l) { pthread_mutex_destroy(&l->lock); }
static VOID osal_unsleepable_lock_init(OSAL_UNSLEEPABLE_LOCK *l) { (void)l; }
static VOID osal_unsleepable_lock_deinit(OSAL_UNSLEEPABLE_LOCK *l) { (void)l; }
static VOID mutex_init(struct mutex *m) { (void)m; }
static VOID mutex_destroy(struct mutex *m) { (void)m; }
static VOID osal_wake_lock_init(OSAL_WAKE_LOCK *w) { (void)w; }
static VOID osal_wake_lock_deinit(OSAL_WAKE_LOCK *w) { (void)w; }
static VOID osal_event_init(OSAL_EVENT *e) { (void)e; }
static VOID osal_signal_init(OSAL_SIGNAL *s) {
    pthread_mutex_init(&s->mtx, NULL);
    pthread_cond_init(&s->cv, NULL);
    s->signaled = 0;
}
static INT32 _stp_psm_put_op(MTKSTP_PSM_T *p, P_OSAL_OP_Q q, P_OSAL_OP op) { (void)p; (void)q; (void)op; return 1; }
static PVOID osal_malloc(UINT32 sz) { return calloc(1, sz); }
static VOID osal_free(const PVOID p) { free((void *)p); }
static VOID *osal_memset(PVOID d, int c, SIZE_T n) { return memset(d, c, n); }
static VOID *osal_memcpy(PVOID d, const PVOID s, SIZE_T n) { return memcpy(d, s, n); }
static int osal_strlen(const char *s) { return (int)strlen(s); }
static int _stp_psm_proc(void *d) { (void)d; return 0; }
static INT32 osal_thread_create(P_OSAL_THREAD t) { t->pThread = (void *)1; g_psm_threads++; return 0; }
static INT32 osal_thread_run(P_OSAL_THREAD t) { (void)t; return 0; }
static INT32 osal_thread_destroy(P_OSAL_THREAD t) { if (t->pThread) { t->pThread = NULL; g_psm_threads--; } return 0; }
static INT32 _stp_psm_init_monitor(MTKSTP_PSM_T *p) { (void)p; return 0; }
static INT32 _stp_psm_deinit_monitor(MTKSTP_PSM_T *p) { (void)p; return 0; }
static void _stp_psm_fault_work_fn(void *w) { (void)w; }
static VOID _stp_psm_fault_cb(VOID *c) { (void)c; }
static VOID wmt_plat_register_transport_fault_cb(VOID (*cb)(VOID *), VOID *ctx) { (void)cb; (void)ctx; }

/* Minimal mocks for verbatim BTM + mtk_wcn_stp_wmt_trg_assert() */
typedef enum {
    STP_OPID_BTM_RETRY = 0,
    STP_OPID_BTM_RST,
    STP_OPID_BTM_DBG_DUMP,
    STP_OPID_BTM_DUMP_TIMEOUT,
    STP_OPID_BTM_ASSERT_TIMEOUT,
    STP_OPID_BTM_EXIT
} ENUM_STP_BTM_OPID_T;
#define STP_BTM_OPERATION_SUCCESS 0
#define STP_BTM_OPERATION_FAIL    (-1)
#define BTM_RST_OP 0
#define BTM_TRIGGER_STP_ASSERT_OP 1
#define STP_FORCE_TRG_ASSERT_DEBUG_PIN 1
#define BTIF_RXD_BE_BLOCKED_DETECT 0
#define CFG_WMT_LTE_COEX_HANDLING 0
#define CORE_DUMP_DOING 1
typedef struct {
    OSAL_THREAD BTMd;
    MTK_WCN_BOOL (*wmt_notify)(int op);
} MTKSTP_BTM_T;
static MTKSTP_BTM_T g_btm_inst;
static struct {
    UINT32 f_wmt_last_close;
    int en_rst;
    MTKSTP_BTM_T *btm;
} stp_core_ctx;
#define STP_WMT_LAST_CLOSE(x) ((x).f_wmt_last_close)
#define STP_IS_ENABLE_RST(x)  ((x).en_rst)
#define STP_BTM_CORE(x)       ((x).btm)

static int g_transport_fault = 0;
static int g_coredump = 0;
static int g_hw_assert_calls = 0;
static int g_assert_timer_starts = 0;
static int g_rst_wq_calls = 0;
static int g_btm_put_act_calls = 0;
static int g_wmt_rst_cb_calls = 0;
static int g_close_mid_assert = 0;
static int g_force_assert_ret = 0;
static OSAL_OP g_btm_op_slot;

static UINT32 mtk_wcn_stp_get_wmt_last_close(VOID) { return stp_core_ctx.f_wmt_last_close; }
static MTK_WCN_BOOL wmt_plat_transport_fault(VOID) { return g_transport_fault ? MTK_WCN_BOOL_TRUE : MTK_WCN_BOOL_FALSE; }
static int mtk_wcn_stp_coredump_start_get(VOID) { return g_coredump; }
static int mtk_wcn_stp_is_sdio_mode(VOID) { return 0; }
static int mtk_wcn_stp_is_btif_fullset_mode(VOID) { return 1; }
static INT32 wmt_plat_force_trigger_assert(int t) {
    (void)t;
    g_hw_assert_calls++;
    if (g_close_mid_assert) {
        g_close_mid_assert = 0;
        stp_core_ctx.f_wmt_last_close = 1;
    }
    return g_force_assert_ret;
}
static INT32 stp_btm_start_trigger_assert_timer(MTKSTP_BTM_T *b) { (void)b; g_assert_timer_starts++; return 0; }
static P_OSAL_OP _stp_btm_get_free_op(MTKSTP_BTM_T *b) { (void)b; memset(&g_btm_op_slot, 0, sizeof(g_btm_op_slot)); return &g_btm_op_slot; }
static INT32 _stp_btm_put_act_op(MTKSTP_BTM_T *b, P_OSAL_OP op) { (void)b; (void)op; g_btm_put_act_calls++; return 1; }
static VOID stp_do_tx_timeout(VOID) {}
static VOID set_user_nice(void *t, int n) { (void)t; (void)n; }
static INT32 mtk_wcn_stp_coredump_flag_get(VOID) { return 1; }
static VOID stp_dbg_core_dump(INT32 s) { (void)s; }
static VOID stp_dbg_set_coredump_timer_state(int s) { (void)s; }
static VOID stp_dbg_dump_send_retry_handler(PINT8 b, INT32 l) { (void)b; (void)l; }
static VOID stp_dbg_poll_cpupcr(UINT32 a, UINT32 b, UINT32 c) { (void)a; (void)b; (void)c; }
static VOID stp_dbg_core_dump_flush(int a, MTK_WCN_BOOL b) { (void)a; (void)b; }
static INT32 mtk_wcn_stp_coredump_timeout_handle(VOID) { return 0; }
static INT32 mtk_wcn_stp_assert_timeout_handle(VOID) { return 0; }
static MTK_WCN_BOOL mock_wmt_notify(int op) {
    if (op == BTM_RST_OP) g_wmt_rst_cb_calls++;
    return MTK_WCN_BOOL_TRUE;
}

/* ==== VERBATIM PRODUCTION FUNCTIONS UNDER TEST ==== */
__FN_OSAL_FIFO_INIT_INT__
__FN_OSAL_FIFO_DEINIT_INT__
__FN_OSAL_FIFO_INIT_PUB__
__FN_OSAL_FIFO_DEINIT_PUB__
__FN_PSM_INIT__
__FN_BTM_DUMP_TYPE__
static INT32 stp_btm_notify_wmt_rst_wq(MTKSTP_BTM_T *b) {
    g_rst_wq_calls++;
    return _stp_btm_dump_type(b, STP_OPID_BTM_RST);
}
__FN_BTM_ASSERT__
static INT32 stp_notify_btm_do_fw_assert(MTKSTP_BTM_T *b) {
    return _stp_btm_do_fw_assert(b);
}
__FN_STP_TRG_ASSERT__
__FN_BTM_HANDLER__
__FN_WMT_PUT_OP__
__FN_WMT_GET_OP__
__FN_WMT_STATE_INIT__
__FN_WMT_PUT_ACT_OP_WAIT__
/* ================================================== */

static void *wmt_waiter_thread(void *arg) {
    g_waiter_rc = wmt_lib_put_act_op_wait((P_OSAL_OP)arg);
    return NULL;
}

int main(void) {
    /* 33a: kzalloc(struct kfifo) OOM -> osal_fifo_init returns -1, stp_psm_init returns NULL, 0 NULL derefs/leaks/threads */
    memset(&g_psm_inst, 0, sizeof(g_psm_inst));
    g_kzalloc_fail = 1; g_kfifo_alloc_fail = 0; g_kmalloc_live = 0; g_kfifo_buf_live = 0; g_psm_threads = 0;
    assert(stp_psm_init() == NULL);
    assert(g_psm_inst.hold_fifo.pFifoBody == NULL);
    assert(g_kmalloc_live == 0 && g_kfifo_buf_live == 0 && g_psm_threads == 0);

    /* 33b: kfifo_alloc(8 KiB) OOM -> kfree(fifo), osal_fifo_init returns -1 (NOT 0!), stp_psm_init returns NULL, 0 leaks/threads */
    memset(&g_psm_inst, 0, sizeof(g_psm_inst));
    g_kzalloc_fail = 0; g_kfifo_alloc_fail = 1;
    assert(stp_psm_init() == NULL);
    assert(g_psm_inst.hold_fifo.pFifoBody == NULL);
    assert(g_kmalloc_live == 0 && g_kfifo_buf_live == 0 && g_psm_threads == 0);

    /* 33c: non-power-of-2 external buffer -> kfree(fifo), returns -1, pFifoBody == NULL */
    OSAL_FIFO f;
    UINT8 ext[12];
    memset(&f, 0, sizeof(f));
    g_kzalloc_fail = 0; g_kfifo_alloc_fail = 0;
    assert(osal_fifo_init(&f, ext, 12) == -1);
    assert(f.pFifoBody == NULL && g_kmalloc_live == 0 && g_kfifo_buf_live == 0);

    /* 33d: healthy init -> re-init clears old cleanly -> deinit nulls pFifoBody -> second deinit is safe no-op */
    assert(osal_fifo_init(&f, NULL, 1024) == 0);
    assert(f.pFifoBody != NULL && g_kmalloc_live == 1 && g_kfifo_buf_live == 1);
    assert(osal_fifo_init(&f, NULL, 2048) == 0);
    assert(f.pFifoBody != NULL && g_kmalloc_live == 1 && g_kfifo_buf_live == 1);
    osal_fifo_deinit(&f);
    assert(f.pFifoBody == NULL && g_kmalloc_live == 0 && g_kfifo_buf_live == 0);
    osal_fifo_deinit(&f);
    assert(f.pFifoBody == NULL && g_kmalloc_live == 0 && g_kfifo_buf_live == 0);
    /* 33e: external power-of-2 buffer never calls kfifo_free() on caller storage */
    UINT8 ext16[16];
    assert(osal_fifo_init(&f, ext16, 16) == 0);
    assert(f.pFifoBody != NULL && f.owns_buf == false && g_kmalloc_live == 1 && g_kfifo_buf_live == 0);
    osal_fifo_deinit(&f);
    assert(f.pFifoBody == NULL && g_kmalloc_live == 0 && g_kfifo_buf_live == 0);
    printf("PASS 33: verbatim osal_fifo_init/deinit + stp_psm_init reject kzalloc/kfifo_alloc OOM cleanly and preserve external buffers\n");

    /* 34a: Closing transport cancels mtk_wcn_stp_wmt_trg_assert() without HW assert, timer, or chip reset fallback */
    g_btm_inst.wmt_notify = mock_wmt_notify;
    stp_core_ctx.btm = &g_btm_inst;
    stp_core_ctx.en_rst = 1;
    stp_core_ctx.f_wmt_last_close = 1;
    g_transport_fault = 0; g_coredump = 0;
    g_hw_assert_calls = g_assert_timer_starts = g_rst_wq_calls = g_btm_put_act_calls = g_wmt_rst_cb_calls = 0;
    assert(mtk_wcn_stp_wmt_trg_assert() == 0);
    assert(g_hw_assert_calls == 0 && g_assert_timer_starts == 0 && g_rst_wq_calls == 0 && g_btm_put_act_calls == 0);

    /* 34b: Close arrives MID-ASSERT (after entry check, force_trigger_assert returns -1) -> 0 timer, 0 reset fallback! */
    stp_core_ctx.f_wmt_last_close = 0;
    g_close_mid_assert = 1; g_force_assert_ret = -1;
    assert(mtk_wcn_stp_wmt_trg_assert() == 0);
    assert(g_hw_assert_calls == 1 && g_assert_timer_starts == 0 && g_rst_wq_calls == 0 && g_btm_put_act_calls == 0);

    /* 34c: Transport fault latched -> cancelled cleanly with 0 HW assert, 0 timer, 0 reset fallback */
    stp_core_ctx.f_wmt_last_close = 0; g_transport_fault = 1; g_hw_assert_calls = 0;
    assert(mtk_wcn_stp_wmt_trg_assert() == 0);
    assert(g_hw_assert_calls == 0 && g_assert_timer_starts == 0 && g_rst_wq_calls == 0);

    /* 34d: Pre-queued STP_OPID_BTM_RST discarded by _stp_btm_handler() once closing; _stp_btm_dump_type rejects new RST */
    g_transport_fault = 0; stp_core_ctx.f_wmt_last_close = 1;
    assert(_stp_btm_dump_type(&g_btm_inst, STP_OPID_BTM_RST) == STP_BTM_OPERATION_FAIL);
    assert(g_btm_put_act_calls == 0);
    STP_BTM_OP rst_op = { .opId = STP_OPID_BTM_RST };
    assert(_stp_btm_handler(&g_btm_inst, &rst_op) == 0);
    assert(g_wmt_rst_cb_calls == 0);
    STP_BTM_OP exit_op = { .opId = STP_OPID_BTM_EXIT };
    assert(_stp_btm_handler(&g_btm_inst, &exit_op) == 0);
    printf("PASS 34: verbatim mtk_wcn_stp_wmt_trg_assert + BTM assert/reset/handler cancel cleanly during close/fault (0 reset fallback, 0 timers)\n");

    /* 35a: Codex 0166 Blocker — submitter passes outer wmt_lib_closing check, closure races BEFORE
     * wmt_lib_put_op() takes rActiveOpQ.sLock -> serialized rejection under sLock: -EIO, 0 waits,
     * owner=FREE, op returned to rFreeOpQ (never abandoned or timed out!). */
    memset(&gDevWmt, 0, sizeof(gDevWmt));
    osal_sleepable_lock_init(&gDevWmt.rFreeOpQ.sLock);
    osal_sleepable_lock_init(&gDevWmt.rActiveOpQ.sLock);
    RB_INIT(&gDevWmt.rFreeOpQ, WMT_OP_BUF_SIZE);
    RB_INIT(&gDevWmt.rActiveOpQ, WMT_OP_BUF_SIZE);
    wmt_lib_closing = false;
    g_wmt_wait_calls = 0;
    OSAL_OP cross_op;
    memset(&cross_op, 0, sizeof(cross_op));
    cross_op.op.opId = WMT_OPID_HW_RST;
    cross_op.signal.timeoutValue = 90000;
    g_close_before_put_lock = 1;
    assert(wmt_lib_put_act_op_wait(&cross_op) == -EIO);
    assert(g_wmt_wait_calls == 0);
    assert(cross_op.owner == WMT_OP_OWN_FREE);
    assert(RB_EMPTY(&gDevWmt.rActiveOpQ));
    assert(RB_COUNT(&gDevWmt.rFreeOpQ) == 1);

    /* 35b: Already-queued sync waiter + async op drained by verbatim wmt_lib_state_init() on mtk_wmtd
     * exit (real pthread) -> waiter wakes immediately with -EIO (no timeout, not abandoned), both ops recycled. */
    memset(&gDevWmt, 0, sizeof(gDevWmt));
    osal_sleepable_lock_init(&gDevWmt.rFreeOpQ.sLock);
    osal_sleepable_lock_init(&gDevWmt.rActiveOpQ.sLock);
    RB_INIT(&gDevWmt.rFreeOpQ, WMT_OP_BUF_SIZE);
    RB_INIT(&gDevWmt.rActiveOpQ, WMT_OP_BUF_SIZE);
    wmt_lib_closing = false;
    g_wmt_wait_calls = 0;
    atomic_store(&g_waiter_in_wait, 0);
    g_waiter_rc = -999;
    OSAL_OP sync_op, async_op;
    memset(&sync_op, 0, sizeof(sync_op));
    memset(&async_op, 0, sizeof(async_op));
    sync_op.op.opId = WMT_OPID_HW_RST;
    sync_op.signal.timeoutValue = 90000;
    async_op.op.opId = WMT_OPID_GPIO_STATE;
    async_op.signal.timeoutValue = 0;
    assert(wmt_lib_put_op(&gDevWmt.rActiveOpQ, &async_op) == MTK_WCN_BOOL_TRUE);
    pthread_t wt;
    assert(pthread_create(&wt, NULL, wmt_waiter_thread, &sync_op) == 0);
    while (atomic_load(&g_waiter_in_wait) == 0)
        ;
    /* Teardown serializes closure under rActiveOpQ.sLock, then mtk_wmtd exits via wmt_lib_state_init() */
    pthread_mutex_lock(&gDevWmt.rActiveOpQ.sLock.lock);
    WRITE_ONCE(wmt_lib_closing, true);
    pthread_mutex_unlock(&gDevWmt.rActiveOpQ.sLock.lock);
    wmt_lib_state_init();
    assert(pthread_join(wt, NULL) == 0);
    assert(g_wmt_wait_calls == 1);
    assert(g_waiter_rc == -EIO);
    assert(sync_op.owner == WMT_OP_OWN_FREE);
    assert(RB_EMPTY(&gDevWmt.rActiveOpQ));
    assert(RB_COUNT(&gDevWmt.rFreeOpQ) == 2);
    printf("PASS 35: serialized rActiveOpQ closure rejects crossing submitters and wmt_lib_state_init() immediately wakes queued sync waiters & recycles async ops\n");
    printf("ALL 39 PSM/WMT/BTIF/STP/FIFO REGRESSION CHECKS PASSED\n");
    return 0;
}
"""
    code2 = (
        HARNESS2.replace("__FN_OSAL_FIFO_INIT_INT__", fn_osal_fifo_init_int)
        .replace("__FN_OSAL_FIFO_DEINIT_INT__", fn_osal_fifo_deinit_int)
        .replace("__FN_OSAL_FIFO_INIT_PUB__", fn_osal_fifo_init_pub)
        .replace("__FN_OSAL_FIFO_DEINIT_PUB__", fn_osal_fifo_deinit_pub)
        .replace("__FN_PSM_INIT__", fn_psm_init)
        .replace("__FN_BTM_DUMP_TYPE__", fn_btm_dump_type)
        .replace("__FN_BTM_ASSERT__", fn_btm_assert)
        .replace("__FN_STP_TRG_ASSERT__", fn_stp_trg_assert)
        .replace("__FN_BTM_HANDLER__", fn_btm_handler)
        .replace("__FN_WMT_PUT_OP__", fn_wmt_put_op)
        .replace("__FN_WMT_GET_OP__", fn_wmt_get_op)
        .replace("__FN_WMT_STATE_INIT__", fn_wmt_state_init)
        .replace("__FN_WMT_PUT_ACT_OP_WAIT__", fn_put_act_op_wait)
    )
    src2 = pathlib.Path(td) / "fifo_btm_reg.c"
    exe2 = pathlib.Path(td) / "fifo_btm_reg"
    src2.write_text(code2)
    subprocess.run(["gcc", "-pthread", "-Wall", "-Wextra", "-Werror", "-Wno-pointer-sign", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-but-set-variable", "-o", str(exe2), str(src2)], check=True)
    res2 = subprocess.run([str(exe2)], text=True, capture_output=True)
    print(res2.stdout, end="")
    if res2.stderr:
        print(res2.stderr, file=sys.stderr, end="")
    sys.exit(res2.returncode)
