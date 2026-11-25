#!/usr/bin/env python3
"""
Host-side offline regression test for verbatim mtk_i2c_* functions in
drivers/i2c/busses/i2c-mt65xx.c.

Verifies:
  1-11. DMA buffer ownership, timeout/ACKERR/ARB_LOST fault handling, stuck
        AP_DMA fault latching, zero-length rejection, and probe abort.
  12. Clock ordering matches stock MT6739: dma enabled first (slot 0), main
      second (slot 1), so clk_bulk_disable gates main before dma.
  13. Verbatim MT6739 timing + init_hw (clock-div = 5, parent = 62.4 MHz,
      400 kHz): OFFSET_CLOCK_DIV == 0x0404 (not 0x0000), OFFSET_CONTROL ==
      0x032c (dma_sync = 1), SCL <= 400 kHz; non-set_dt_div compat still
      writes OFFSET_CLOCK_DIV == 0x0000.
  14. Verbatim mtk_i2c_parse_dt(): rejects clock-div == 0 and clock-div > 32
      when set_dt_div = 1, accepts clock-div == 5.
"""
import pathlib, re, subprocess, sys, tempfile

I2C_C = pathlib.Path(__file__).resolve().parent.parent / "src/linux-7.3.6/drivers/i2c/busses/i2c-mt65xx.c"


def extract_func(path: pathlib.Path, sig_re: str) -> str:
    txt = path.read_text()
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
    txt = path.read_text()
    m = re.search(start_re, txt, re.M)
    assert m, f"Could not find {start_re} in {path}"
    end = txt.index("};", m.start()) + 2
    return txt[m.start() : end]


decl_clks_enum = extract_decl(I2C_C, r"^enum i2c_mt65xx_clks \{")
decl_clk_ids = extract_decl(I2C_C, r"^static const char \* const i2c_mt65xx_clk_ids\[I2C_MT65XX_CLK_MAX\] = \{")
decl_mt6739_compat = extract_decl(I2C_C, r"^static const struct mtk_i2c_compatible mt6739_compat = \{")

fn_init_hw = extract_func(I2C_C, r"^static void mtk_i2c_init_hw\(struct mtk_i2c \*i2c\)")
fn_get_spec = extract_func(I2C_C, r"^static const struct i2c_spec_values \*mtk_i2c_get_spec\(unsigned int speed\)")
fn_max_step_cnt = extract_func(I2C_C, r"^static int mtk_i2c_max_step_cnt\(unsigned int target_speed\)")
fn_get_clk_div_restri = extract_func(I2C_C, r"^static int mtk_i2c_get_clk_div_restri\(struct mtk_i2c \*i2c,\s*\n\s*unsigned int sample_cnt\)")
fn_check_ac_timing = extract_func(I2C_C, r"^static int mtk_i2c_check_ac_timing\(struct mtk_i2c \*i2c,\s*\n\s*unsigned int clk_src,\s*\n\s*unsigned int check_speed,\s*\n\s*unsigned int step_cnt,\s*\n\s*unsigned int sample_cnt\)")
fn_calc_speed = extract_func(I2C_C, r"^static int mtk_i2c_calculate_speed\(struct mtk_i2c \*i2c, unsigned int clk_src,\s*\n\s*unsigned int target_speed,\s*\n\s*unsigned int \*timing_step_cnt,\s*\n\s*unsigned int \*timing_sample_cnt\)")
fn_set_speed = extract_func(I2C_C, r"^static void mtk_i2c_set_speed\(struct mtk_i2c \*i2c, unsigned int parent_clk\)")
fn_wait_dma_idle = extract_func(I2C_C, r"^static int mtk_i2c_wait_dma_idle\(struct mtk_i2c \*i2c, u32 \*dma_en_out\)")
fn_do_transfer = extract_func(I2C_C, r"^static int mtk_i2c_do_transfer\(struct mtk_i2c \*i2c, struct i2c_msg \*msgs,\s*\n\s*int num, int left_num\)")
fn_transfer = extract_func(I2C_C, r"^static int mtk_i2c_transfer\(struct i2c_adapter \*adap,\s*\n\s*struct i2c_msg msgs\[\], int num\)")
fn_irq = extract_func(I2C_C, r"^static irqreturn_t mtk_i2c_irq\(int irqno, void \*dev_id\)")
fn_parse_dt = extract_func(I2C_C, r"^static int mtk_i2c_parse_dt\(struct device_node \*np, struct mtk_i2c \*i2c\)")
fn_probe = extract_func(I2C_C, r"^static int mtk_i2c_probe\(struct platform_device \*pdev\)")

HARNESS = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef uintptr_t dma_addr_t;
typedef int irqreturn_t;
#define IRQ_HANDLED 1
#define GFP_KERNEL 0
#define HZ_PER_GHZ 1000000000UL
#define DIV_ROUND_UP(n, d) (((n) + (d) - 1) / (d))
#define GENMASK(h, l) (((~0UL) - (1UL << (l)) + 1) & (~0UL >> (sizeof(unsigned long) * 8 - 1 - (h))))
static u64 div_u64(u64 dividend, u32 divisor) { return dividend / divisor; }
static void udelay(unsigned int us) { (void)us; }

#define I2C_M_RD               0x0001
#define I2C_M_DMA_SAFE         0x0200
#define I2C_RS_TRANSFER        (1 << 4)
#define I2C_ARB_LOST           (1 << 3)
#define I2C_HS_NACKERR         (1 << 2)
#define I2C_ACKERR             (1 << 1)
#define I2C_TRANSAC_COMP       (1 << 0)
#define I2C_TRANSAC_START      (1 << 0)
#define I2C_RS_MUL_CNFG        (1 << 15)
#define I2C_RS_MUL_TRIG        (1 << 14)
#define I2C_DCM_DISABLE        0x0000
#define I2C_IO_CONFIG_OPEN_DRAIN 0x0003
#define I2C_IO_CONFIG_PUSH_PULL  0x0000
#define I2C_SOFT_RST           0x0001
#define I2C_HANDSHAKE_RST      0x0020
#define I2C_FIFO_ADDR_CLR      0x0001
#define I2C_DELAY_LEN          0x0002
#define I2C_ST_START_CON       0x8001
#define I2C_FS_START_CON       0x1800
#define I2C_TIME_CLR_VALUE     0x0000
#define I2C_TIME_DEFAULT_VALUE 0x0003
#define I2C_WRRD_TRANAC_VALUE  0x0002
#define I2C_SCL_MIS_COMP_VALUE 0x0000
#define I2C_CHN_CLR_FLAG       0x0000
#define I2C_RELIABILITY        0x0010
#define I2C_DMAACK_ENABLE      0x0008

#define I2C_CONTROL_WRAPPER    (0x1 << 0)
#define I2C_CONTROL_RS         (0x1 << 1)
#define I2C_CONTROL_DMA_EN     (0x1 << 2)
#define I2C_CONTROL_CLK_EXT_EN (0x1 << 3)
#define I2C_CONTROL_DIR_CHANGE (0x1 << 4)
#define I2C_CONTROL_ACKERR_DET_EN (0x1 << 5)
#define I2C_CONTROL_DMAACK_EN  (0x1 << 8)
#define I2C_CONTROL_ASYNC_MODE (0x1 << 9)

#define MAX_SAMPLE_CNT_DIV     8
#define MAX_STEP_CNT_DIV       64
#define MAX_CLOCK_DIV_8BITS    256
#define MAX_CLOCK_DIV_5BITS    32
#define MAX_HS_STEP_CNT_DIV    8
#define I2C_STANDARD_MODE_BUFFER  (1000 / 3)
#define I2C_FAST_MODE_BUFFER      (300 / 3)
#define I2C_FAST_MODE_PLUS_BUFFER (20 / 3)
#define I2C_MAX_STANDARD_MODE_FREQ  100000
#define I2C_MAX_FAST_MODE_FREQ      400000
#define I2C_MAX_FAST_MODE_PLUS_FREQ 1000000
#define I2C_MAX_HIGH_SPEED_MODE_FREQ 3400000

#define I2C_DMA_CON_TX         0x0000
#define I2C_DMA_CON_RX         0x0001
#define I2C_DMA_ASYNC_MODE     0x0004
#define I2C_DMA_SKIP_CONFIG    0x0010
#define I2C_DMA_DIR_CHANGE     0x0200
#define I2C_DMA_START_EN       0x0001
#define I2C_DMA_INT_FLAG_NONE  0x0000
#define I2C_DMA_CLR_FLAG       0x0000
#define I2C_DMA_WARM_RST       0x0001
#define I2C_DMA_HARD_RST       0x0002
#define I2C_DMA_HANDSHAKE_RST  0x0004
#define DMA_TO_DEVICE          1
#define DMA_FROM_DEVICE        2
#define HZ                     100
#define THIS_MODULE            NULL
#define I2C_DRV_NAME           "i2c-mt65xx"
#define IRQF_NO_SUSPEND        0x1
#define IRQF_NO_AUTOEN         0x2
#define IRQF_TRIGGER_NONE      0x0
#define DMA_BIT_MASK(n)        (((n) == 64) ? ~0ULL : ((1ULL << (n)) - 1))

__DECL_CLKS_ENUM__
__DECL_CLK_IDS__

enum DMA_REGS_OFFSET {
    OFFSET_INT_FLAG = 0x0, OFFSET_INT_EN = 0x04, OFFSET_EN = 0x08, OFFSET_RST = 0x0c,
    OFFSET_CON = 0x18, OFFSET_TX_MEM_ADDR = 0x1c, OFFSET_RX_MEM_ADDR = 0x20,
    OFFSET_TX_LEN = 0x24, OFFSET_RX_LEN = 0x28, OFFSET_TX_4G_MODE = 0x54, OFFSET_RX_4G_MODE = 0x58,
};
enum mtk_trans_op { I2C_MASTER_WR = 1, I2C_MASTER_RD, I2C_MASTER_WRRD };
enum I2C_REGS_OFFSET {
    OFFSET_DATA_PORT, OFFSET_SLAVE_ADDR, OFFSET_INTR_MASK, OFFSET_INTR_STAT,
    OFFSET_CONTROL, OFFSET_TRANSFER_LEN, OFFSET_TRANSAC_LEN, OFFSET_DELAY_LEN,
    OFFSET_TIMING, OFFSET_START, OFFSET_EXT_CONF, OFFSET_FIFO_STAT,
    OFFSET_FIFO_THRESH, OFFSET_FIFO_ADDR_CLR, OFFSET_IO_CONFIG, OFFSET_RSV_DEBUG,
    OFFSET_HS, OFFSET_SOFTRESET, OFFSET_DCM_EN, OFFSET_MULTI_DMA,
    OFFSET_PATH_DIR, OFFSET_DEBUGSTAT, OFFSET_DEBUGCTRL, OFFSET_TRANSFER_LEN_AUX,
    OFFSET_CLOCK_DIV, OFFSET_LTIMING, OFFSET_SCL_HIGH_LOW_RATIO,
    OFFSET_HS_SCL_HIGH_LOW_RATIO, OFFSET_SCL_MIS_COMP_POINT,
    OFFSET_STA_STO_AC_TIMING, OFFSET_HS_STA_STO_AC_TIMING, OFFSET_SDA_TIMING,
    OFFSET_MAX
};

struct completion { int done; };
struct device_node { u32 dt_freq; u32 dt_div; };
struct device { struct device_node *of_node; struct device *parent; void *drvdata; };
struct platform_device { struct device dev; };
struct regulator { int d; };
struct clk { const char *name; };
struct clk_bulk_data { const char *id; struct clk *clk; };
struct i2c_algorithm { int d; };
struct i2c_adapter_quirks { int d; };
struct i2c_timings { unsigned int scl_int_delay_ns; };
struct i2c_spec_values {
    unsigned int min_low_ns, min_su_sta_ns, max_hd_dat_ns, min_su_dat_ns;
};
static const struct i2c_spec_values standard_mode_spec = {
    .min_low_ns = 4700 + I2C_STANDARD_MODE_BUFFER,
    .min_su_sta_ns = 4700 + I2C_STANDARD_MODE_BUFFER,
    .max_hd_dat_ns = 3450 - I2C_STANDARD_MODE_BUFFER,
    .min_su_dat_ns = 250 + I2C_STANDARD_MODE_BUFFER,
};
static const struct i2c_spec_values fast_mode_spec = {
    .min_low_ns = 1300 + I2C_FAST_MODE_BUFFER,
    .min_su_sta_ns = 600 + I2C_FAST_MODE_BUFFER,
    .max_hd_dat_ns = 900 - I2C_FAST_MODE_BUFFER,
    .min_su_dat_ns = 100 + I2C_FAST_MODE_BUFFER,
};
static const struct i2c_spec_values fast_mode_plus_spec = {
    .min_low_ns = 500 + I2C_FAST_MODE_PLUS_BUFFER,
    .min_su_sta_ns = 260 + I2C_FAST_MODE_PLUS_BUFFER,
    .max_hd_dat_ns = 400 - I2C_FAST_MODE_PLUS_BUFFER,
    .min_su_dat_ns = 50 + I2C_FAST_MODE_PLUS_BUFFER,
};
struct i2c_adapter {
    struct device dev;
    void *owner;
    const struct i2c_algorithm *algo;
    const struct i2c_adapter_quirks *quirks;
    unsigned long timeout;
    int retries;
    struct regulator *bus_regulator;
    char name[48];
    void *adapdata;
};
struct i2c_msg { u16 addr; u16 flags; u16 len; u8 *buf; };
struct mtk_i2c_compatible {
    const struct i2c_adapter_quirks *quirks;
    const u16 *regs;
    unsigned char pmic_i2c: 1;
    unsigned char dcm: 1;
    unsigned char auto_restart: 1;
    unsigned char aux_len_reg: 1;
    unsigned char timing_adjust: 1;
    unsigned char dma_sync: 1;
    unsigned char ltiming_adjust: 1;
    unsigned char apdma_sync: 1;
    unsigned char set_dt_div: 1;
    unsigned char max_dma_support;
};
struct mtk_i2c_ac_timing {
    u16 htiming, ltiming, hs, ext, inter_clk_div;
    u16 scl_hl_ratio, hs_scl_hl_ratio, sta_stop, hs_sta_stop, sda_timing;
};
struct mtk_i2c {
    struct i2c_adapter adap;
    struct device *dev;
    struct completion msg_complete;
    struct i2c_timings timing_info;
    u8 *base;
    u8 *pdmabase;
    struct clk_bulk_data clocks[I2C_MT65XX_CLK_MAX];
    bool have_pmic;
    bool use_push_pull;
    bool dma_fault;
    int irq;
    u16 irq_stat;
    unsigned int clk_src_div;
    unsigned int speed_hz;
    enum mtk_trans_op op;
    u16 timing_reg;
    u16 high_speed_reg;
    u16 ltiming_reg;
    unsigned char auto_restart;
    bool ignore_restart_irq;
    struct mtk_i2c_ac_timing ac_timing;
    const struct mtk_i2c_compatible *dev_comp;
};

static const struct i2c_adapter_quirks mt8183_i2c_quirks = { 0 };
static const u16 mt_i2c_regs_mt6739[OFFSET_MAX] = { 0 };
__DECL_MT6739_COMPAT__

static u32 g_dma_regs[64];
static u16 g_i2c_regs[OFFSET_MAX];
static u16 g_sim_hw_intr = I2C_TRANSAC_COMP;
static bool g_sim_fire_irq = true;
static u32 g_dma_en_after_wait = 0;
static u32 g_dma_en_after_reset = 0;
static u8 g_sim_rx_fill = 0xA5;
static int g_resets = 0, g_unmaps = 0, g_allocs = 0, g_frees = 0;
static int g_sync_irqs = 0, g_irq_en = 0, g_irq_dis = 0, g_clk_en = 0, g_clk_dis = 0;
static int g_clk_prep_en = 0, g_clk_unprep = 0, g_irq_req = 0, g_adap_added = 0;
static int g_reg_en = 0, g_reg_dis = 0, g_dma_starts = 0, g_completions = 0;
static void *g_last_mapped_wr = NULL, *g_last_mapped_rd = NULL;
static void *g_leaked_ptrs[32];
static int g_leaked_cnt = 0;
static struct mtk_i2c *g_probed_i2c = NULL;
static struct clk g_clk_dma = { "dma" }, g_clk_main = { "main" };
static const struct i2c_algorithm mtk_i2c_algorithm = { 0 };
static char g_clk_en_order[32];
static char g_clk_dis_order[32];

static irqreturn_t mtk_i2c_irq(int irqno, void *dev_id);

#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095UL)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define dev_dbg(...) do {} while (0)
#define dev_err(...) do {} while (0)
#define dev_err_ratelimited(...) do {} while (0)
#define upper_32_bits(n) ((u32)((n) >> 16 >> 16))
static void init_completion(struct completion *c) { c->done = 0; }
static void strscpy(char *dst, const char *src, size_t sz) { strncpy(dst, src, sz - 1); dst[sz - 1] = '\0'; }
static const char *dev_name(const struct device *d) { (void)d; return "11008000.i2c"; }
static void i2c_set_adapdata(struct i2c_adapter *a, void *d) { a->adapdata = d; }
static void *i2c_get_adapdata(const struct i2c_adapter *a) { return a->adapdata; }
static void platform_set_drvdata(struct platform_device *p, void *d) { p->dev.drvdata = d; }
static void *devm_kzalloc(struct device *d, size_t sz, int gfp) {
    (void)d; (void)gfp;
    void *p = calloc(1, sz);
    g_probed_i2c = (struct mtk_i2c *)p;
    if (p && g_leaked_cnt < 32) g_leaked_ptrs[g_leaked_cnt++] = p;
    return p;
}
static void *devm_platform_get_and_ioremap_resource(struct platform_device *p, unsigned int idx, void *res) {
    (void)p; (void)res;
    return idx == 0 ? (void *)g_i2c_regs : (void *)g_dma_regs;
}
static int platform_get_irq(struct platform_device *p, unsigned int idx) { (void)p; (void)idx; return 42; }
static const void *of_device_get_match_data(const struct device *d) { (void)d; return &mt6739_compat; }
static struct regulator *devm_regulator_get_optional(struct device *d, const char *id) { (void)d; (void)id; return ERR_PTR(-ENODEV); }
static int of_property_read_u32(const struct device_node *np, const char *prop, u32 *out) {
    if (!np) return -EINVAL;
    if (strcmp(prop, "clock-frequency") == 0) { *out = np->dt_freq; return 0; }
    if (strcmp(prop, "clock-div") == 0) { *out = np->dt_div; return 0; }
    return -EINVAL;
}
static bool of_property_read_bool(const struct device_node *np, const char *prop) { (void)np; (void)prop; return false; }
static void i2c_parse_fw_timings(struct device *d, struct i2c_timings *t, bool use_defaults) {
    (void)d; (void)use_defaults; t->scl_int_delay_ns = 0;
}
static struct clk *devm_clk_get(struct device *d, const char *id) {
    (void)d;
    return strcmp(id, "dma") == 0 ? &g_clk_dma : &g_clk_main;
}
static struct clk *devm_clk_get_optional(struct device *d, const char *id) { (void)d; (void)id; return NULL; }
static unsigned long clk_get_rate(struct clk *c) { (void)c; return 62400000; }
static int dma_set_mask(struct device *d, uint64_t mask) { (void)d; (void)mask; return 0; }
static void record_clk_en(int n, struct clk_bulk_data *c) {
    g_clk_en_order[0] = '\0';
    for (int i = 0; i < n; i++) {
        if (c[i].clk) {
            if (g_clk_en_order[0]) strcat(g_clk_en_order, ",");
            strcat(g_clk_en_order, c[i].clk->name);
        }
    }
}
static void record_clk_dis(int n, struct clk_bulk_data *c) {
    g_clk_dis_order[0] = '\0';
    for (int i = n - 1; i >= 0; i--) {
        if (c[i].clk) {
            if (g_clk_dis_order[0]) strcat(g_clk_dis_order, ",");
            strcat(g_clk_dis_order, c[i].clk->name);
        }
    }
}
static int clk_bulk_prepare_enable(int n, struct clk_bulk_data *c) { record_clk_en(n, c); g_clk_prep_en++; g_clk_en++; return 0; }
static void clk_bulk_unprepare(int n, struct clk_bulk_data *c) { (void)n; (void)c; g_clk_unprep++; }
static int clk_bulk_enable(int n, struct clk_bulk_data *c) { record_clk_en(n, c); g_clk_en++; return 0; }
static void clk_bulk_disable(int n, struct clk_bulk_data *c) { record_clk_dis(n, c); g_clk_dis++; }
static int devm_request_irq(struct device *d, unsigned int irq, irqreturn_t (*fn)(int, void *), unsigned long flags, const char *name, void *dev_id) {
    (void)d; (void)irq; (void)fn; (void)flags; (void)name; (void)dev_id;
    g_irq_req++;
    return 0;
}
static int i2c_add_adapter(struct i2c_adapter *a) { (void)a; g_adap_added++; return 0; }
static void *kmalloc(size_t sz, int gfp) {
    (void)gfp;
    void *p = malloc(sz);
    if (p) {
        g_allocs++;
        if (g_leaked_cnt < 32) g_leaked_ptrs[g_leaked_cnt++] = p;
    }
    return p;
}
static void kfree(const void *p) {
    if (!p) return;
    g_frees++;
    for (int i = 0; i < g_leaked_cnt; i++) {
        if (g_leaked_ptrs[i] == p) g_leaked_ptrs[i] = NULL;
    }
    free((void *)p);
}
static void cleanup_retained_allocs(void) {
    for (int i = 0; i < g_leaked_cnt; i++) {
        free(g_leaked_ptrs[i]);
        g_leaked_ptrs[i] = NULL;
    }
    g_leaked_cnt = 0;
}
static u16 mtk_i2c_readw(struct mtk_i2c *i, enum I2C_REGS_OFFSET r) { (void)i; return g_i2c_regs[r]; }
static void mtk_i2c_writew(struct mtk_i2c *i, u16 v, enum I2C_REGS_OFFSET r) {
    (void)i;
    if (r == OFFSET_INTR_STAT) {
        g_i2c_regs[r] &= (u16)~v;
    } else {
        g_i2c_regs[r] = v;
        if (r == OFFSET_SOFTRESET && (v & I2C_SOFT_RST)) {
            g_resets++;
            g_dma_regs[OFFSET_EN / 4] = g_dma_en_after_reset;
        }
    }
}
static u32 readl(void *addr) {
    size_t off = (u8 *)addr - (u8 *)g_dma_regs;
    return g_dma_regs[off / 4];
}
static void writel(u32 v, void *addr) {
    size_t off = (u8 *)addr - (u8 *)g_dma_regs;
    g_dma_regs[off / 4] = v;
    if (off == OFFSET_EN && (v & I2C_DMA_START_EN))
        g_dma_starts++;
}
#define readw_poll_timeout(addr, val, cond, sleep_us, timeout_us) ({ (val) = 0; (void)(cond); 0; })
#define readl_poll_timeout_atomic(addr, val, cond, delay_us, timeout_us) ({ \
    int __rc = -ETIMEDOUT; \
    for (int __k = 0; __k < 5; __k++) { \
        (val) = readl(addr); \
        if (cond) { __rc = 0; break; } \
    } \
    __rc; \
})
static void reinit_completion(struct completion *c) { c->done = 0; }
static void complete(struct completion *c) { c->done = 1; g_completions++; }
static u16 i2c_8bit_addr_from_msg(const struct i2c_msg *m) { return (u16)(m->addr << 1); }
static dma_addr_t dma_map_single(struct device *d, void *p, size_t s, int dir) {
    (void)d; (void)s;
    if (dir == DMA_TO_DEVICE) g_last_mapped_wr = p;
    if (dir == DMA_FROM_DEVICE) {
        g_last_mapped_rd = p;
        if (s) memset(p, g_sim_rx_fill, s);
    }
    return (dma_addr_t)p;
}
static int dma_mapping_error(struct device *d, dma_addr_t a) { (void)d; (void)a; return 0; }
static void dma_unmap_single(struct device *d, dma_addr_t a, size_t s, int dir) { (void)d; (void)a; (void)s; (void)dir; g_unmaps++; }
static void synchronize_irq(unsigned int irq) { (void)irq; g_sync_irqs++; }
static void enable_irq(unsigned int irq) { (void)irq; g_irq_en++; }
static void disable_irq(unsigned int irq) { (void)irq; g_irq_dis++; }
static int regulator_enable(struct regulator *r) { (void)r; g_reg_en++; return 0; }
static void regulator_disable(struct regulator *r) { (void)r; g_reg_dis++; }
static void i2c_dump_register(struct mtk_i2c *i) { (void)i; }
static unsigned long wait_for_completion_timeout(struct completion *c, unsigned long t) {
    (void)t;
    struct mtk_i2c *i = (struct mtk_i2c *)((char *)c - __builtin_offsetof(struct mtk_i2c, msg_complete));
    g_dma_regs[OFFSET_EN / 4] = g_dma_en_after_wait;
    if (g_sim_fire_irq) {
        g_i2c_regs[OFFSET_INTR_STAT] = g_sim_hw_intr;
        mtk_i2c_irq(i->irq, i);
    }
    return c->done ? 10 : 0;
}

__FN_INIT_HW__
__FN_GET_SPEC__
__FN_MAX_STEP_CNT__
__FN_GET_CLK_DIV_RESTRI__
__FN_CHECK_AC_TIMING__
__FN_CALC_SPEED__
__FN_SET_SPEED__
__FN_WAIT_DMA_IDLE__
__FN_DO_TRANSFER__
__FN_TRANSFER__
__FN_IRQ__
__FN_PARSE_DT__
__FN_PROBE__

static void setup(struct mtk_i2c *i2c, struct mtk_i2c_compatible *comp, struct device *dev, struct regulator *reg) {
    cleanup_retained_allocs();
    memset(i2c, 0, sizeof(*i2c));
    *comp = mt6739_compat;
    memset(g_dma_regs, 0, sizeof(g_dma_regs));
    memset(g_i2c_regs, 0, sizeof(g_i2c_regs));
    g_clk_prep_en = g_clk_unprep = g_irq_req = g_adap_added = 0;
    g_probed_i2c = NULL;
    g_clk_en_order[0] = g_clk_dis_order[0] = '\0';
    i2c->dev = dev;
    i2c->base = (u8 *)g_i2c_regs;
    i2c->pdmabase = (u8 *)g_dma_regs;
    i2c->dev_comp = comp;
    i2c->irq = 85;
    i2c->clk_src_div = 5;
    i2c->speed_hz = 400000;
    i2c->adap.timeout = 200;
    i2c->adap.bus_regulator = reg;
    i2c->adap.adapdata = i2c;
    i2c->clocks[I2C_MT65XX_CLK_DMA].id = "dma";
    i2c->clocks[I2C_MT65XX_CLK_DMA].clk = &g_clk_dma;
    i2c->clocks[I2C_MT65XX_CLK_MAIN].id = "main";
    i2c->clocks[I2C_MT65XX_CLK_MAIN].clk = &g_clk_main;
    g_resets = g_unmaps = g_allocs = g_frees = 0;
    g_sync_irqs = g_irq_en = g_irq_dis = g_clk_en = g_clk_dis = 0;
    g_reg_en = g_reg_dis = g_dma_starts = g_completions = 0;
    g_last_mapped_wr = g_last_mapped_rd = NULL;
    g_sim_rx_fill = 0xA5;
}

int main(void) {
    struct mtk_i2c i2c;
    struct mtk_i2c_compatible comp;
    struct device dev;
    struct regulator reg;
    struct device_node np = { .dt_freq = 400000, .dt_div = 5 };
    int rc;

    /* 1. Healthy RD with I2C_M_DMA_SAFE */
    setup(&i2c, &comp, &dev, &reg);
    u8 caller_rx[2] = { 0x11, 0x22 };
    struct i2c_msg rd_msg = { .addr = 0x23, .flags = I2C_M_RD | I2C_M_DMA_SAFE, .len = 2, .buf = caller_rx };
    g_sim_fire_irq = true; g_sim_hw_intr = I2C_TRANSAC_COMP; g_dma_en_after_wait = 0;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(rc == 1 && !i2c.dma_fault);
    assert(g_last_mapped_rd != caller_rx);
    assert(caller_rx[0] == 0xA5 && caller_rx[1] == 0xA5);
    assert(g_resets == 0 && g_unmaps == 1 && g_allocs == 1 && g_frees == 1);
    assert(g_clk_en == 1 && g_clk_dis == 1 && g_irq_en == 1 && g_irq_dis == 1 && g_reg_en == 1 && g_reg_dis == 1);
    printf("PASS I2C-1: healthy I2C_M_DMA_SAFE RD uses adapter buffer, copies back, balances clk/irq\n");

    /* 2. Timeout + reset clears EN=0 */
    setup(&i2c, &comp, &dev, &reg);
    caller_rx[0] = 0x11; caller_rx[1] = 0x22;
    g_sim_fire_irq = false; g_dma_en_after_wait = 1; g_dma_en_after_reset = 0;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(rc == -ETIMEDOUT && !i2c.dma_fault);
    assert(caller_rx[0] == 0x11 && caller_rx[1] == 0x22);
    assert(g_resets == 1 && g_unmaps == 1 && g_allocs == 1 && g_frees == 1);
    assert(g_clk_en == 1 && g_clk_dis == 1 && g_irq_en == 1 && g_irq_dis == 1);
    printf("PASS I2C-2: timeout + reset idle -> rc=-ETIMEDOUT, resets=1, unmaps=1, frees=1, copyback=0\n");

    /* 3. Stuck AP_DMA across two consecutive transfers */
    setup(&i2c, &comp, &dev, &reg);
    u8 *caller_wr = malloc(2);
    caller_wr[0] = 0x01; caller_wr[1] = 0x3f;
    struct i2c_msg wr_msg = { .addr = 0x23, .flags = I2C_M_DMA_SAFE, .len = 2, .buf = caller_wr };
    g_sim_fire_irq = false; g_dma_en_after_wait = 1; g_dma_en_after_reset = 1;
    rc = mtk_i2c_transfer(&i2c.adap, &wr_msg, 1);
    assert(rc == -ETIMEDOUT && i2c.dma_fault);
    assert(g_last_mapped_wr != caller_wr);
    free(caller_wr);
    assert(g_resets == 1 && g_dma_starts == 1 && g_unmaps == 0 && g_allocs == 1 && g_frees == 0);
    assert(g_irq_en == 1 && g_irq_dis == 1);
    assert(g_clk_en == 1 && g_clk_dis == 0 && g_reg_en == 1 && g_reg_dis == 0);
    u8 retry_buf[2] = { 0x01, 0x3f };
    wr_msg.buf = retry_buf;
    rc = mtk_i2c_transfer(&i2c.adap, &wr_msg, 1);
    assert(rc == -EIO && i2c.dma_fault);
    assert(g_dma_starts == 1 && g_clk_en == 1 && g_irq_en == 1);
    printf("PASS I2C-3: stuck AP_DMA latches fault, retains adapter DMA buffer/clocks, rejects retries\n");

    /* 4. ARB_LOST | COMP */
    setup(&i2c, &comp, &dev, &reg);
    caller_rx[0] = 0x33; caller_rx[1] = 0x44;
    g_sim_fire_irq = true; g_sim_hw_intr = I2C_ARB_LOST | I2C_TRANSAC_COMP; g_dma_en_after_wait = 0; g_dma_en_after_reset = 0;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(rc == -EAGAIN && !i2c.dma_fault && caller_rx[0] == 0x33 && caller_rx[1] == 0x44);
    assert(g_resets == 1 && g_unmaps == 1 && g_allocs == 1 && g_frees == 1);
    printf("PASS I2C-4: ARB_LOST|COMP -> rc=-EAGAIN, resets=1, unmaps=1, copyback=0\n");

    /* 5. Isolated I2C_ARB_LOST via verbatim mtk_i2c_irq() */
    setup(&i2c, &comp, &dev, &reg);
    caller_rx[0] = 0x55; caller_rx[1] = 0x66;
    g_sim_fire_irq = true; g_sim_hw_intr = I2C_ARB_LOST; g_dma_en_after_wait = 0; g_dma_en_after_reset = 0;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(g_completions == 1);
    assert(rc == -EAGAIN && !i2c.dma_fault && caller_rx[0] == 0x55 && caller_rx[1] == 0x66);
    assert(g_i2c_regs[OFFSET_INTR_MASK] == 0 && g_resets == 1 && g_unmaps == 1 && g_frees == 1);
    printf("PASS I2C-5: isolated ARB_LOST wakes waiter in mtk_i2c_irq() -> rc=-EAGAIN, copyback=0\n");

    /* 6. ACKERR | COMP */
    setup(&i2c, &comp, &dev, &reg);
    caller_rx[0] = 0x77; caller_rx[1] = 0x88;
    g_sim_fire_irq = true; g_sim_hw_intr = I2C_ACKERR | I2C_TRANSAC_COMP; g_dma_en_after_wait = 0; g_dma_en_after_reset = 0;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(rc == -ENXIO && !i2c.dma_fault && caller_rx[0] == 0x77 && caller_rx[1] == 0x88);
    assert(g_resets == 1 && g_unmaps == 1 && g_frees == 1);
    printf("PASS I2C-6: ACKERR|COMP -> rc=-ENXIO, resets=1, unmaps=1, copyback=0\n");

    /* 7. Normal COMP + EN stuck=1 after reset */
    setup(&i2c, &comp, &dev, &reg);
    caller_rx[0] = 0x99; caller_rx[1] = 0xAA;
    g_sim_fire_irq = true; g_sim_hw_intr = I2C_TRANSAC_COMP; g_dma_en_after_wait = 1; g_dma_en_after_reset = 1;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(rc == -EIO && i2c.dma_fault && caller_rx[0] == 0x99 && caller_rx[1] == 0xAA);
    assert(g_resets == 1 && g_unmaps == 0 && g_frees == 0 && g_clk_dis == 0 && g_irq_dis == 1);
    printf("PASS I2C-7: normal COMP + EN stuck=1 -> rc=-EIO, latches fault, preserves buffer/clocks\n");

    /* 8. Combined WRRD */
    setup(&i2c, &comp, &dev, &reg);
    u8 wrrd_tx[2] = { 0x02, 0x00 }, wrrd_rx[2] = { 0xCC, 0xDD };
    struct i2c_msg wrrd[2] = {
        { .addr = 0x23, .flags = I2C_M_DMA_SAFE, .len = 2, .buf = wrrd_tx },
        { .addr = 0x23, .flags = I2C_M_RD | I2C_M_DMA_SAFE, .len = 2, .buf = wrrd_rx },
    };
    g_sim_fire_irq = true; g_sim_hw_intr = I2C_TRANSAC_COMP; g_dma_en_after_wait = 0; g_dma_en_after_reset = 0;
    rc = mtk_i2c_transfer(&i2c.adap, wrrd, 2);
    assert(rc == 2 && !i2c.dma_fault);
    assert(g_last_mapped_wr != wrrd_tx && g_last_mapped_rd != wrrd_rx);
    assert(wrrd_rx[0] == 0xA5 && wrrd_rx[1] == 0xA5 && g_unmaps == 2 && g_allocs == 2 && g_frees == 2);
    setup(&i2c, &comp, &dev, &reg);
    wrrd_rx[0] = 0xEE; wrrd_rx[1] = 0xFF;
    g_sim_fire_irq = false; g_dma_en_after_wait = 1; g_dma_en_after_reset = 1;
    rc = mtk_i2c_transfer(&i2c.adap, wrrd, 2);
    assert(rc == -ETIMEDOUT && i2c.dma_fault);
    assert(g_last_mapped_wr != wrrd_tx && g_last_mapped_rd != wrrd_rx);
    assert(wrrd_rx[0] == 0xEE && wrrd_rx[1] == 0xFF && g_unmaps == 0 && g_allocs == 2 && g_frees == 0);
    printf("PASS I2C-8: combined WRRD uses adapter-owned TX+RX buffers and retains both on stuck DMA\n");

    /* 9. Zero-length transfer rejected */
    setup(&i2c, &comp, &dev, &reg);
    struct i2c_msg zero_rd = { .addr = 0x23, .flags = I2C_M_RD, .len = 0, .buf = caller_rx };
    rc = mtk_i2c_transfer(&i2c.adap, &zero_rd, 1);
    assert(rc == -EOPNOTSUPP && !i2c.dma_fault && g_dma_starts == 0 && g_allocs == 0);
    assert(g_clk_en == 1 && g_clk_dis == 1 && g_irq_en == 1 && g_irq_dis == 1 && g_reg_en == 1 && g_reg_dis == 1);
    setup(&i2c, &comp, &dev, &reg);
    struct i2c_msg zero_wrrd[2] = {
        { .addr = 0x23, .flags = 0, .len = 1, .buf = wrrd_tx },
        { .addr = 0x23, .flags = I2C_M_RD, .len = 0, .buf = wrrd_rx },
    };
    rc = mtk_i2c_transfer(&i2c.adap, zero_wrrd, 2);
    assert(rc == -EOPNOTSUPP && !i2c.dma_fault && g_dma_starts == 0 && g_allocs == 0);
    printf("PASS I2C-9: zero-length RD/WRRD rejected with -EOPNOTSUPP\n");

    /* 10. Verbatim mtk_i2c_probe() */
    setup(&i2c, &comp, &dev, &reg);
    struct platform_device pdev;
    memset(&pdev, 0, sizeof(pdev));
    pdev.dev.of_node = &np;
    g_dma_en_after_reset = 1;
    rc = mtk_i2c_probe(&pdev);
    assert(rc == -EIO && g_probed_i2c != NULL && g_probed_i2c->dma_fault);
    assert(g_resets == 1 && g_clk_prep_en == 1 && g_clk_dis == 0 && g_clk_unprep == 0);
    assert(g_irq_req == 0 && g_adap_added == 0 && g_dma_starts == 0);
    setup(&i2c, &comp, &dev, &reg);
    memset(&pdev, 0, sizeof(pdev));
    pdev.dev.of_node = &np;
    g_dma_en_after_reset = 0;
    rc = mtk_i2c_probe(&pdev);
    assert(rc == 0 && g_probed_i2c != NULL && !g_probed_i2c->dma_fault);
    assert(g_resets == 1 && g_clk_prep_en == 1 && g_clk_dis == 1 && g_clk_unprep == 0);
    assert(g_irq_req == 1 && g_adap_added == 1 && g_dma_starts == 0);
    printf("PASS I2C-10: verbatim mtk_i2c_probe() aborts on stuck AP_DMA and succeeds when idle\n");

    /* 11. Pre-transfer stuck AP_DMA */
    setup(&i2c, &comp, &dev, &reg);
    g_dma_regs[OFFSET_EN / 4] = 1;
    g_dma_en_after_reset = 1;
    rc = mtk_i2c_transfer(&i2c.adap, &rd_msg, 1);
    assert(rc == -EIO && i2c.dma_fault && g_resets == 1 && g_dma_starts == 0 && g_allocs == 0);
    assert(g_clk_en == 1 && g_clk_dis == 0 && g_reg_en == 1 && g_reg_dis == 0 && g_irq_dis == 1);
    printf("PASS I2C-11: pre-transfer stuck AP_DMA latches fault with 0 DMA starts and 0 allocs\n");

    /* 12. Clock ordering matches stock MT6739: enable dma -> main, disable main -> dma */
    assert(I2C_MT65XX_CLK_DMA == 0 && I2C_MT65XX_CLK_MAIN == 1);
    assert(strcmp(i2c_mt65xx_clk_ids[0], "dma") == 0 && strcmp(i2c_mt65xx_clk_ids[1], "main") == 0);
    setup(&i2c, &comp, &dev, &reg);
    memset(&pdev, 0, sizeof(pdev));
    pdev.dev.of_node = &np;
    g_dma_en_after_reset = 0;
    rc = mtk_i2c_probe(&pdev);
    assert(rc == 0);
    assert(strcmp(g_clk_en_order, "dma,main") == 0);
    assert(strcmp(g_clk_dis_order, "main,dma") == 0);
    printf("PASS I2C-12: clock bulk order is enable(dma,main) / disable(main,dma)\n");

    /* 13. Verbatim MT6739 CLOCK_DIV = 0x0404, CONTROL = 0x032c (dma_sync=1), SCL <= 400 kHz,
     * and non-set_dt_div compat still writes CLOCK_DIV = 0x0000 */
    assert(g_i2c_regs[OFFSET_CLOCK_DIV] == 0x0404);
    assert(g_i2c_regs[OFFSET_CONTROL] == 0x032c);
    {
        unsigned int high_cnt = g_i2c_regs[OFFSET_TIMING] & 0x3f;
        unsigned int low_cnt = g_i2c_regs[OFFSET_LTIMING] & 0x3f;
        unsigned int real_clk = 62400000 / ((g_i2c_regs[OFFSET_CLOCK_DIV] & 0x1f) + 1);
        unsigned int scl_hz = real_clk / ((high_cnt + 1) + (low_cnt + 1));
        assert(real_clk == 12480000);
        assert(scl_hz <= 400000 && scl_hz >= 350000);
        printf("PASS I2C-13a: MT6739 CLOCK_DIV=0x%04x CONTROL=0x%04x TIMING=0x%04x LTIMING=0x%04x (%u Hz)\n",
               g_i2c_regs[OFFSET_CLOCK_DIV], g_i2c_regs[OFFSET_CONTROL],
               g_i2c_regs[OFFSET_TIMING], g_i2c_regs[OFFSET_LTIMING], scl_hz);
    }
    setup(&i2c, &comp, &dev, &reg);
    comp.set_dt_div = 0;
    comp.dma_sync = 0;
    mtk_i2c_set_speed(&i2c, 62400000);
    mtk_i2c_init_hw(&i2c);
    assert(g_i2c_regs[OFFSET_CLOCK_DIV] == 0x0000);
    assert(g_i2c_regs[OFFSET_CONTROL] == 0x002c);
    printf("PASS I2C-13b: non-set_dt_div compat preserves CLOCK_DIV=0x0000 CONTROL=0x002c\n");

    /* 14. Verbatim mtk_i2c_parse_dt() clock-div validation */
    setup(&i2c, &comp, &dev, &reg);
    struct device_node bad0 = { .dt_freq = 400000, .dt_div = 0 };
    struct device_node bad33 = { .dt_freq = 400000, .dt_div = 33 };
    struct device_node ok32 = { .dt_freq = 400000, .dt_div = 32 };
    assert(mtk_i2c_parse_dt(&bad0, &i2c) == -EINVAL);
    assert(mtk_i2c_parse_dt(&bad33, &i2c) == -EINVAL);
    assert(mtk_i2c_parse_dt(&ok32, &i2c) == 0 && i2c.clk_src_div == 32);
    assert(mtk_i2c_parse_dt(&np, &i2c) == 0 && i2c.clk_src_div == 5);
    printf("PASS I2C-14: mtk_i2c_parse_dt() validates clock-div bounds for set_dt_div\n");

    cleanup_retained_allocs();
    printf("ALL 14 I2C-MT65XX REGRESSION CHECKS PASSED\n");
    return 0;
}
"""

code = (
    HARNESS.replace("__DECL_CLKS_ENUM__", decl_clks_enum)
    .replace("__DECL_CLK_IDS__", decl_clk_ids)
    .replace("__DECL_MT6739_COMPAT__", decl_mt6739_compat)
    .replace("__FN_INIT_HW__", fn_init_hw)
    .replace("__FN_GET_SPEC__", fn_get_spec)
    .replace("__FN_MAX_STEP_CNT__", fn_max_step_cnt)
    .replace("__FN_GET_CLK_DIV_RESTRI__", fn_get_clk_div_restri)
    .replace("__FN_CHECK_AC_TIMING__", fn_check_ac_timing)
    .replace("__FN_CALC_SPEED__", fn_calc_speed)
    .replace("__FN_SET_SPEED__", fn_set_speed)
    .replace("__FN_WAIT_DMA_IDLE__", fn_wait_dma_idle)
    .replace("__FN_DO_TRANSFER__", fn_do_transfer)
    .replace("__FN_TRANSFER__", fn_transfer)
    .replace("__FN_IRQ__", fn_irq)
    .replace("__FN_PARSE_DT__", fn_parse_dt)
    .replace("__FN_PROBE__", fn_probe)
)
with tempfile.TemporaryDirectory() as td:
    src = pathlib.Path(td) / "i2c_reg.c"
    exe = pathlib.Path(td) / "i2c_reg"
    src.write_text(code)
    subprocess.run(["gcc", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-parameter", "-o", str(exe), str(src)], check=True)
    res = subprocess.run([str(exe)], text=True, capture_output=True)
    print(res.stdout, end="")
    if res.stderr:
        print(res.stderr, file=sys.stderr, end="")
    sys.exit(res.returncode)
