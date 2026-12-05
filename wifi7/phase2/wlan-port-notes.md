# wlan port notes: wlan_drv_gen2 + wmt_chrdev_wifi on Linux 7.3.6 (ARM32, GCC 14.2)

Date: 2026-11-24. Worktree `wifi7/src/wt-wlan`, branch `wifi-wlan` (base tag `wifi-import`).
Build dir `wifi7/out/build-wlan`, final log `wifi7/logs/wlan-final-build.log`.

Result: `drivers/misc/mediatek/connectivity/wlan/` builds from scratch with **0 errors and 44 warnings**
(all listed in (h)). `gen2/wlan_drv_gen2.o` and `adaptor/wmt_chrdev_wifi.o` (the composite module objects)
are produced. Nothing was run on hardware: everything below about run-time behaviour is from reading code.

**Part 2 (follow-up, sections (m)–(s) at the end):** privilege and bounds hardening with the entry-point table (m),
engineering-mode and Android-vendor Kconfig options, procfs permissions, firmware names/NVRAM policy/MAC precedence (o),
regulatory analysis and reg_notifier (p)/(q), smaller items and integration (r), refreshed run-time risks (s).
Where part 1 and part 2 disagree (firmware names in (e), interface status in (i), symbols in (k), risks in (l)),
part 2 is current.

**Part 3 (integration, sections (t)–(w)):** `wifi-wlan` is rebased onto `wifi-wmt` (`bb93d6206`); all commit SHAs in
parts 1–2 are pre-rebase, the old→new map is in (t). Combined build of the whole stack, dependency chain and warning
comparison in (v); the end-to-end `/dev/wmtWifi` paths and cross-module review in (w).

**Part 4 (Codex audit fixes, section (x) at the end; branch `fix-wlan` on `0edc2e997`):** PDMA setup/stop/quarantine,
teardown quiesce and halt-lock ownership, reset callback lifetime and the adaptor reset state machine, MTKW firmware
validation, QoS-map RCU and bounds, regulatory out-of-sync gating, TX-power provenance, builds. The entry-point table
(m), the risks (s) and the path walk (w) carry *fix-wlan* refreshes; where they and earlier parts disagree, Part 4
is current.

Legend: **[V]** verified (compiled, read in the 7.3.6 tree, or checked in the stock binary), **[I]** inferred.

---------------------------------------------------------------------------------------------------

## (a) Summary by category, with commits

| # | commit | category | what |
|---|---|---|---|
| 1 | `8acfeea47` | Kbuild (shared) | `connectivity/Makefile` replaced by the 3-line in-tree wiring (identical to the WMT worker's commit) |
| 2 | `585d4e006` | Kbuild | `wlan/Makefile`; adaptor/gen2 Makefiles converted to plain Kbuild; stock feature macros (see (b)) |
| 3 | `fefe7b931` | TEMP(wmt-header) | `osal.h`/`osal_typedef.h` without `<linux/wakelock.h>` (see (g)) |
| 4 | `33a3c552d` | TEMP(wmt-header) | add `mtk_wcn_cmb_stub.h` next to `wmt_exp.h` (see (g)) |
| 5 | `e13958db2` | compat header | `os/linux/include/gl_mainline_compat.h`: AEE, wakelocks, log throttle, debug exports, SPM, PPM, EMI MPU, fb notifier (see (f)) |
| 6 | `cbd1fb0f5` | build fixes | byte-exact `strncpy` replacement, `<linux/stddef.h>`, `MODULE_SUPPORTED_DEVICE`, void-return, AKM macro clash, `CFG_WMT_LTE_COEX_HANDLING=0` |
| 7 | `a3c05b617` | cfg80211 testmode | testmode optional (`#ifdef CONFIG_NL80211_TESTMODE`, no `#error`); AGPS events need testmode |
| 8 | `5762bd72b` | timers/time | `timer_setup`/`timer_container_of`/`timer_delete_sync`; `ktime_get_boottime_ts64`; `ktime_get_real_ts64`; `<linux/sched/clock.h>` |
| 9 | `3ddadf4dc` | kthreads | `sched_setscheduler()` -> `gl_compat_sched_setscheduler()` (exported `sched_setattr_nocheck`, exact priority kept) |
| 10 | `bd0cf28f9` | cfg80211 | `IEEE80211_BAND_*` -> `NL80211_BAND_*` |
| 11 | `e3fedb65c` | cfg80211 ops | STA + P2P op prototypes: wdev/link_id key & station ops, ROC/mgmt_tx cookies, frame registrations, sched-scan reqid, AP/txpower/radio_idx, TDLS link_id, iftype on change_iface |
| 12 | `1dab2fdee` | cfg80211 events | `cfg80211_scan_info`, `cfg80211_roamed()`, `new_sta/del_sta(wdev)`, zeroed `station_info` |
| 13 | `4961da07e` | cfg80211 vendor | `VENDOR_CMD_RAW_DATA` policy on all 24 vendor commands; liberal nested parsing |
| 14 | `da428c86a` | netdev | `ndo_select_queue`, `netdev_tx_t`, `ndo_siocdevprivate`, `eth_hw_addr_set`, `last_rx`, `netif_rx_ni` |
| 15 | `afe1c34e2` | wext | wlan0 standard handler table (rIwStdHandler); p2p0 gets the driver's own handler table |
| 16 | `e8f017066` | proc | `struct proc_ops` (+ `default_llseek` for 4.4 seekability) |
| 17 | `56973b035` | request_firmware / NVRAM | NVRAM record via `request_firmware("WIFI")`, cached; writes gated |
| 18 | `0a36164f9` | request_firmware / debug gating | `wifi.cfg`, `wifi_fw.cfg` via the firmware loader; kernel file I/O behind `CFG_WLAN_ANDROID_DEBUG_IO`; MET kallsyms dropped |
| 19 | `4d474ac22` | HIF/platform | platform `.remove` returns void; `access_ok()` |
| 20 | `0bc2f0c10` | adaptor | `class_create()` |
| 21 | `55fe47eb8` | netdev | duplicate xmit prototypes in `tdls.h` |
| 22 | `b3b3040e8` | warnings | `-Wno-missing-prototypes -Wno-missing-declarations` for gen2 only; adaptor gets prototypes |
| 23 | `ac24bc605` | stock-only code | `qmDetectRxInvalidEAPOL()` reconstructed from the stock binary (see (j)) |
| 24 | `7fe0c3778` | security | one-line bounds fixes for 12 inherited user-reachable overflows/over-reads (see (i)) |
| 25 | `b9a9957a9` | hardening | CAP_NET_ADMIN at the single entry of every private wext ioctl (wlan0, p2p0) and driver command; p2p0 tables reduced to stock reach |
| 26 | `190d825b5` | hardening / Kconfig | `wlan/Kconfig` (ENG_MODE, ANDROID_VENDOR); engineering OIDs refused at OID dispatch; MCR window and sw-ctrl bounds; /dev/ampc0 only in ENG_MODE |
| 27 | `be0665f05` | hardening | procfs root:root 0600/0400, no Android uid/gid |
| 28 | `71f873a9e` | hardening / Kconfig | vendor commands/events behind ANDROID_VENDOR; none on the P2P wiphy; payload validation; two gscan commands removed |
| 29 | `e356f84d5` | hardening | crashing TDLS test commands removed; TDLS unit tests ENG-only; P2P_MODE/MIRACAST fail cleanly |
| 30 | `18d10fe11` | firmware/NVRAM | `mediatek/mt6739/` names; NVRAM 1024/1026 bytes required, `allow_missing_nvram` |
| 31 | `144a76aef` | MAC | DT > NVRAM > efuse > random; no own MAC in default-level logs |
| 32 | `c86146ac8` | regulatory | follow cfg80211's domain: no CUSTOM_REG, own P2P channel tables, firmware plan from cfg80211 flags, reg_notifier |
| 33 | `62a3b01cb` | security (air) | bounds/logic fixes for frames from the air (TSM overflow, reassoc wrap, DHCP over-read, PMF reset, ...) |
| 34 | `592561e80` | dead code | firmware-open (`set_fs`) and TC10 `/efs` MAC helpers removed (cannot build on 7.3) |
| 35 | `91d482b80` | compat shims | EMI MPU states its assumption; SPM/CPU boost silent |
| 36 | `8b7b183b7` | regulatory | wext `SIOCSIWPRIV` country → regulatory hint |

`git diff --name-only wifi-import..wifi-wlan` touches only `drivers/misc/mediatek/connectivity/Makefile`,
`drivers/misc/mediatek/connectivity/wlan/**` and the three TEMP(wmt-header) files
(`wmt/common_main/include/mtk_wcn_cmb_stub.h`, `wmt/common_main/linux/include/osal.h`, `.../osal_typedef.h`).

No LINUX_VERSION_CODE ladders were added; the ones in touched functions were collapsed to their >= 4.4 branch.

---------------------------------------------------------------------------------------------------

## (b) Feature macros vs the stock module

Derived from the vendor gen2 `Makefile` (the `Android.mk` passes nothing besides the kernel env) and
`kernel7/phase1/stock_kernel.config`, then checked against the symbols of the stock `wlan_drv_gen2.ko`.

| macro (gen2) | value | source | stock binary evidence [V] |
|---|---|---|---|
| `LINUX`, `MT6628` | defined | vendor Makefile | MT6628 code paths (`glGetChipInfo`, divided FW download) present |
| `_HIF_SDIO` | 1 | vendor Makefile (quirk, kept: selects HAL macros in `hal.h`) | - |
| `DBG` | 0 | vendor Makefile | no `allocatedMemSize` |
| `CFG_SUPPORT_WIFI_FW_LOG_UI` | 1 | vendor Makefile | `wlanoidSetWifiLogLevel`, `wlanDbg*LogLevel*` present |
| `CFG_SUPPORT_AGPS_ASSIST` | 1 | vendor Makefile | `kalIndicateAgpsNotify`, `scanReportScanResultToAgps` present |
| `CFG_SUPPORT_TSF_USING_BOOTTIME` | 1 | vendor Makefile | `kalGetBootTime` present |
| `CFG_P2P_LEGACY_COEX_REVISE` | 1 | vendor Makefile | - |
| `ARP_MONITER_ENABLE` | 1 | vendor Makefile | `qmDetectArpNoResponse`, `qmResetArpDetect` present |
| `FW_CFG_SUPPORT`, `ENABLED_IN_ENGUSERDEBUG` | defined | vendor `FW_CUSTOMIZATION = y` (no `$(MTK_PROJECT)/fw_config.c` for MT6739) | `wlanFwFileCfg`, `wlanFwCfgParse`, `getFwCfgItem*`, `wlanCfgApply` present |
| `WLAN_USER_LOAD` | defined | `TARGET_BUILD_VARIANT=user` (stock `ro.build.type=user`) | - |
| `CFG_SUPPORT_MET_PROFILING` | 1 | vendor Makefile hard-codes `MTK_MET_PROFILING_SUPPORT = yes` | `kalMetInitProcfs`, `kalMetProfilingStart/Finish` present |
| `CFG_SUPPORT_WAPI` | 0 | `CONFIG_MTK_WAPI_SUPPORT` unset | no `wapi*` functions; `wapi.o` not built |
| `CFG_SUPPORT_MCC` | 1 | `CONFIG_MTK_WIFI_MCC_SUPPORT=y` | (inline in `cnm.c`) |
| `CFG_SUPPORT_XLOG` | 0 | no `CONFIG_HAVE_XLOG_FEATURE` | - |
| `CFG_SUPPORT_AEE` | 1 | `CONFIG_MTK_AEE_FEATURE=y` | imports `aee_kernel_warning_api` (shimmed, (f)) |
| `CFG_SUPPORT_HOTSPOT_2_0`, `CFG_HS20_DEBUG`, `CFG_ENABLE_GTK_FRAME_FILTER` | 0 | `CONFIG_MTK_PASSPOINT_R2_SUPPORT` unset | no `hs20*` functions (none in mine either) |
| `CFG_TC1_FEATURE`, `CFG_TC10_FEATURE` | 0 | TC1/TC10 unset | no `readMac`, `wlanProcessInfoFile`, `TC1_FAC_NAME` |
| `CFG_SRAM_SIZE_OPTION` | 2 | `CONFIG_MACH_MT6739=y` | [I] not checked by constant |
| `CFG_WMT_LTE_COEX_HANDLING` | 0 | not defined in the vendor gen2 build (only by the abstract `stp_exp.h`), was 0 by `#if` rules | - |
| `MTK_WCN_WMT_STP_EXP_SYMBOL_ABSTRACT` | **not** defined | as in the vendor gen2 Makefile; gen2 has its own copies of the WMT enums | imports are the plain `mtk_wcn_wmt_*` names |
| `CFG_WLAN_ANDROID_DEBUG_IO` | 0 | new, port switch (kernel file writes + Android debug hooks) | - |

Adaptor: `WMT_IDC_SUPPORT=1` (`CONFIG_MTK_CONN_LTE_IDC_SUPPORT=y`), `MTK_WCN_WMT_STP_EXP_SYMBOL_ABSTRACT`,
`CREATE_NODE_DYNAMIC=1` (vendor adaptor Makefile).

Internal `config.h` switches that matter (unchanged): `CFG_ENABLE_WIFI_DIRECT=1`, `CFG_ENABLE_WIFI_DIRECT_CFG_80211=1`,
`CFG_SUPPORT_TDLS=1` (+ `TDLS_CFG_CMD_TEST=1`), `CFG_ENABLE_BT_OVER_WIFI=1`, `CFG_SUPPORT_802_11W=1`,
`CFG_SUPPORT_802_11R=1`, `CFG_SUPPORT_OKC=1`, `CFG_SUPPORT_WFD=1`, `CFG_SUPPORT_GSCN=0`, `CFG_SUPPORT_CFG_FILE=1`,
`CFG_SUPPORT_NVRAM=1`, `CFG_MULTI_SSID_SCAN=1`, `CFG_SUPPORT_MULTITHREAD=0`, `CFG_CHIP_RESET_SUPPORT=1`.

Kernel-config differences that change the feature set (not mine to change):
- **`CONFIG_NL80211_TESTMODE`**: stock `=y`, our config unset. The testmode handlers and the AGPS events are therefore
  not built (16 stock functions, see (j)). The port builds both ways (checked with `=y` in the build dir).
  To get stock parity, enable `CONFIG_NL80211_TESTMODE=y` in the Wi-Fi config fragment.
- `CONFIG_CFG80211_WEXT`: stock unset, ours `=y`. Irrelevant for these netdevs because `dev->wireless_handlers` wins in
  `get_handler()` (see (c) wext).
- `CONFIG_ANDROID`: does not exist in 7.3; it only gated the wakelock macros, which are now unconditional (shimmed).

---------------------------------------------------------------------------------------------------

## (c) Decision log (task 3 items)

### cfg80211 ops prototypes and locking
- **Key ops** (`add/get/del_key`, `set_default_mgmt_key`) take `(wdev, link_id)`; `set_default_key` gains `link_id`.
  `link_id` is -1 here and ignored. The bodies never used the netdev. [V]
- **Station ops** (`get/add/change/del_station`) take the wdev; the netdev is `wdev->netdev` (used for the glue pointer
  and the AIS/P2P distinction). TDLS peer parameters moved to `station_parameters.link_sta_params`
  (supported rates, HT/VHT caps); the internal TDLS test commands use the same fields. [V]
- **change_virtual_intf** lost `flags`. The STA variant now writes `ndev->ieee80211_ptr->iftype = type` on success:
  7.3 `cfg80211_change_iface()` WARNs if the driver does not (the P2P variant already did). Only reachable for
  STATION<->ADHOC (other types return -EINVAL as before). [V]
- **remain_on_channel / mgmt_tx**: the cookie is now generated by cfg80211 (`cfg80211_assign_cookie`) and passed in,
  already returned to userspace. The vendor code generated its own from `u8Cookie` and carried it through the FSM
  messages to `cfg80211_ready_on_channel()/_remain_on_channel_expired()/_mgmt_tx_status()`; it now carries the passed
  cookie, so the notifications match. `rx_addr` (ROC) is ignored. [V]
- **mgmt_frame_register -> update_mgmt_frame_registrations**: filter bits (probe-req, action) derived from
  `upd->interface_stypes`; same resulting filter, still applied by the main thread. [V]
- **sched scan**: `WIPHY_FLAG_SUPPORTS_SCHED_SCAN` -> `max_sched_scan_reqs = 1`; `reqid` stored at start, passed to
  `cfg80211_sched_scan_results()/_stopped()`. `scan_plans[0].interval` (seconds) is passed to firmware as before. [V]
- **AP ops**: `change_beacon(cfg80211_ap_update)`, `stop_ap(link_id)`, `set_bitrate_mask(link_id)`,
  `set_monitor_channel(dev)`, `set/get_tx_power(radio_idx[, link_id])`, `set_wiphy_params(radio_idx)`. [V]
- **TDLS**: `tdls_mgmt` gains `link_id`; `tdls_oper` unchanged; flags `SUPPORTS_TDLS|TDLS_EXTERNAL_SETUP` unchanged.
- **Locking** [V, from net/wireless 7.3.6]: every nl80211 op runs with the wiphy mutex held (and RTNL only for a few).
  The ops call `kalIoctl()`, which waits for the driver's tx_thread; nothing on the tx_thread/OID path takes the wiphy
  lock or RTNL (`rtnl_lock` appears only in a compiled-out PERSIST_NETDEV branch). The P2P ROC and mgmt_tx ops block for
  up to 2 s waiting for the firmware (they held RTNL for that in 4.4). Notifications used from driver threads
  (`connect_done`, `roamed`, `disconnected`, `scan_done`, `sched_scan_results`, `new/del_sta`, `ready_on_channel`,
  `remain_on_channel_expired`, `mgmt_tx_status`, `rx_mgmt`, `ft_event`, `michael_mic_failure`,
  `pmksa_candidate_notify`, `tdls_oper_request`, vendor events) are all asynchronous/spinlock-only in 7.3.
  The one that takes the wiphy lock, `cfg80211_sched_scan_stopped()`, is only called from the vendor's delayed work
  (`sched_workq`), never from inside an op; `wlanRemove()` flushes that work without holding the wiphy lock. [V]
- **netdev/wdev registration**: `register_netdev()`/`unregister_netdev()` are called from probe/remove (WMT thread)
  and from the `/dev/wmtWifi` mode switch, never under the wiphy lock; the 7.3 notifier takes the wiphy lock itself
  (`NETDEV_REGISTER/UNREGISTER` paths), so plain `register_netdev()` stays valid. **Unchanged vendor bug**:
  `PRIV_CMD_P2P_MODE` (iwpriv on wlan0) calls `set_p2p_mode_handler()` -> `register_netdev()` while the wext core
  holds RTNL -> self-deadlock (same in 4.4; Android used `/dev/wmtWifi`). [V]

### wiphy_register() — see (d).

### nl80211 vendor commands
All 24 entries (20 STA table entries of which 14 are compiled, 4 P2P) get `.policy = VENDOR_CMD_RAW_DATA`: the handlers
parse `NL80211_ATTR_VENDOR_DATA` themselves (several treat `data - NLA_HDRLEN` as the enclosing attribute), so raw
pass-through is the only policy that keeps their input identical to 4.4. `nla_parse_nested()` ->
`nla_parse_nested_deprecated(..., NULL)` (the old liberal parser). [V]
Compiled vendor commands (all Android Wi-Fi-HAL oriented; candidates to compile out on plain Linux):

| wiphy | OUI / subcmd | handler | stock binary |
|---|---|---|---|
| STA+P2P | Google `WIFI_SUBCMD_GET_CHANNEL_LIST` | `mtk_cfg80211_vendor_get_channel_list` | yes |
| STA+P2P | Google `WIFI_SUBCMD_SET_COUNTRY_CODE` | `..._set_country_code` | yes |
| STA+P2P | Google `WIFI_SUBCMD_GET_ROAMING_CAPABILITIES` | `..._get_roaming_capabilities` | yes |
| STA+P2P | Google `WIFI_SUBCMD_CONFIG_ROAMING` | `..._config_roaming` | yes |
| STA | Google `WIFI_SUBCMD_ENABLE_ROAMING` | `..._enable_roaming` | yes |
| STA | Google `GSCAN_SUBCMD_SET_SIGNIFICANT_CHANGE_CONFIG` | `..._set_significant_change` | **no** (snapshot delta: outside `CFG_SUPPORT_GSCN` in this source, absent from stock) |
| STA | Google `GSCAN_SUBCMD_SET_HOTLIST` | `..._set_hotlist` | **no** (same) |
| STA | Google `RTT_SUBCMD_GETCAPABILITY` | `..._get_rtt_capabilities` | yes |
| STA | Google `LSTATS_SUBCMD_GET_INFO` | `..._llstats_get_info` | yes |
| STA | Google `WIFI_SUBCMD_SET_RSSI_MONITOR` | `..._set_rssi_monitoring` | yes |
| STA | Google `WIFI_OFFLOAD_START/STOP_MKEEP_ALIVE` | `..._packet_keep_alive_start/stop` | yes |
| STA | QCA `QCA_NL80211_VENDOR_SUBCMD_SETBAND` | `..._set_band` | yes |
| STA | QCA `QCA_NL80211_VENDOR_SUBCMD_ROAMING` | `..._set_roaming_policy` | yes |

(GSCAN get-capabilities/set-config/scan-config/enable/full-results/get-results are under `CFG_SUPPORT_GSCN=0`, not built,
also absent in stock.) Vendor events (8 Google gscan/RTT/RSSI events) are registered unchanged.

### Station info, rate info, survey, scan results, scan completion, connect/roam/disconnect
- `sinfo->filled` is a u64 bitmask; the >= 4.4 branch already used `BIT(NL80211_STA_INFO_*)` (all < 32). Rate only via
  `txrate.legacy` (100 kb/s units), as before. No survey op. [V]
- `kalP2PGOStationUpdate()`: the `struct station_info` was uninitialised except 3 fields. 7.3 interprets all `filled`
  bits and `cfg80211_sinfo_release_content()` kfree()s `pertid`/link pointers afterwards -> zeroed now. [V]
- scan results: `cfg80211_inform_bss_frame()`/`cfg80211_inform_bss()` inlines unchanged in shape; `boottime_ns` stays 0
  as in 4.4, the vendor overwrites the beacon TSF with boottime (µs) under `CFG_SUPPORT_TSF_USING_BOOTTIME`. 7.3 drops
  BSS entries whose DS-param channel is disabled; the firmware only scans enabled channels. [V]/[I]
- scan completion: `cfg80211_scan_done(req, &info{.aborted})` via `kalCfg80211ScanDone()`; exactly-once kept (request
  pointer cleared under `SPIN_LOCK_NET_DEV`); the ndo_stop abort runs before cfg80211's NETDEV_DOWN check. As in stock,
  `abort_scan` completes through the normal SCAN_COMPLETE event, i.e. `aborted = false`. [V]
- connect: `cfg80211_connect_result()` still exists (inline over `cfg80211_connect_done()`), BSS looked up by cfg80211;
  the vendor makes sure the BSS exists first (inform from its own BSS descriptor if missing/older than 5 s). If the
  lookup still fails 7.3 WARNs and does not mark the wdev connected (same as 4.4). [V]
- roam: `cfg80211_roamed_bss()` -> `cfg80211_roamed(dev, &{.links[0].bss = bss, IEs})`, bss reference handed over. [V]
- disconnect: `cfg80211_disconnected(..., locally_generated, ...)` unchanged (>= 4.4 branch). [V]
- **Kept vendor refcount leaks** on the connect path (`cfg80211_get_bss()` results never put; `bss_others` loop) —
  unchanged behaviour, noted in (l).
- `wdev->current_bss` (connect guard) -> `wdev->connected`. [V]
- `cfg80211_rx_mgmt()` is still passed `GFP_KERNEL` as its `flags` argument (vendor quirk, also in 4.4); no
  `NL80211_RXMGMT_FLAG_*` bit is set by that value in 7.3 either, so userspace sees the same meaning. [V]

### Wireless extensions
- 7.3 `wext-core.c`: `get_handler()` uses `wiphy->wext` (CFG80211_WEXT) but **`dev->wireless_handlers` overrides it**,
  private-args lookups use `dev->wireless_handlers` only, and there is **no ndo_do_ioctl fallback** any more. [V]
- wlan0: in 4.4 `wext_handler_def` had no standard handlers and all standard wext ioctls reached
  `wext_support_ioctl()` through the ndo_do_ioctl fallback. Now `rIwStdHandler` lists exactly the commands
  `wext_support_ioctl()` implements: non-GET-pointer commands go through `wext_std_ioctl()` (recovers the core's
  `struct iwreq` and calls `wext_support_ioctl()` unchanged); `SIOCGIWRANGE/SCAN/ESSID/ENCODE/GENIE` return data through
  the core's `extra` buffer. Private table unchanged. [V compile; semantics I]
- p2p0: no table in the vendor code (commented out), everything went through `p2pDoIOCTL()`. Now the driver's own
  `mtk_p2p_wext_handler_def` is installed (its handlers expect the core's extra buffer; `p2pDoIOCTL()` passed the iwreq
  union or NULL to several of them). [V compile; semantics I]
- Differences: core emits standard wireless events after successful SETs; core length checks run first; permission
  check unchanged (SET = CAP_NET_ADMIN, GET = none).
- `SIOCDEVPRIVATE+1` ("DRIVER" commands): `.ndo_do_ioctl` -> `.ndo_siocdevprivate` wrappers on wlan0 and p2p0. [V]

### netdev
`eth_hw_addr_set()` for dev_addr (also `kalUpdateMACAddress()`, no NETDEV_CHANGEADDR, as before);
`ndo_select_queue(dev, skb, sb_dev)`; `netdev_tx_t`; `alloc_netdev_mq(..., NET_NAME_PREDICTABLE, ...)` was already
there; `netif_rx()` replaces `netif_rx_ni()` (any context, runs softirqs on BH enable); `last_rx` dropped; no
`needs_free_netdev` (driver calls `free_netdev()` itself after unregister, unchanged); 4 TX queues, vendor
802.1d->queue map; `NETIF_F_HW_CSUM` (wlan0) / `NETIF_F_IP_CSUM` (p2p0) fixed features, as in 4.4; no NAPI. [V]

### Time, timers, kthreads, misc kernel APIs
- `do_gettimeofday` -> `ktime_get_real_ts64` (sec + µs into the VoE test packet, same units); `get_monotonic_boottime`
  -> `ktime_get_boottime_ts64` (µs, same). Nothing time-related is sent to the firmware. [V]
- Timer: `timer_setup`/`timer_container_of`, `timer_delete_sync` (same return semantics). [V]
- `sched_setscheduler()` (unexported) -> `gl_compat_sched_setscheduler()` using `sched_setattr_nocheck()` with the
  same policy/priority/nice; only on the RT path (`RTPri` in wifi.cfg, default 0). Direct `static_prio` writes kept. [V]
- `access_ok(type, ...)` -> `access_ok(...)`; `class_create(owner, name)` -> `class_create(name)`;
  `platform_driver.remove` returns void; `file_operations` -> `proc_ops` (+ `default_llseek`, because proc_ops without
  `proc_lseek` are non-seekable in 7.3); `strncpy` removed from the kernel -> byte-exact `gl_compat_strncpy()`;
  `MODULE_SUPPORTED_DEVICE` removed; `kallsyms_lookup_name` unexported (MET markers dropped). [V]
- OF/IRQ/DMA/ioremap in the AHB HIF build unchanged: hard-coded `ioremap()` windows, `dma_map_single()`,
  36-bit `dma_set_mask()`, `devm_clk_get("wifi-dma")`, IRQ from the `mediatek,wifi` node with the raw flags cell. [V]
- Packed/firmware-shared structures: not touched. [V]

### Added traps found while porting
1. vendor-command policy requirement (WARN + wiphy registration failure) — handled.
2. stack-garbage `station_info` now freed by cfg80211 — handled.
3. proc entries silently non-seekable — handled.
4. ndo_do_ioctl no longer called (also for wext fallback) — handled ((c) wext).
5. `strncpy()` gone and one use feeds the firmware (chip-config buffer) — byte-exact replacement.
6. `CONFIG_ANDROID` gone: would have silently disabled all wakelocks — wakelocks made unconditional.
7. `<linux/fb.h>` pulls `linux/acpi.h`, whose `ACPI_STATE_D0` breaks a vendor enum; FB_EVENT_BLANK gone — shimmed.
8. `cfg80211_change_iface()` iftype contract — handled.
9. GCC 14 `-Wenum-int-mismatch` duplicates of the xmit prototypes in `tdls.h` — fixed.

---------------------------------------------------------------------------------------------------

## (d) wiphy_register() walk-through (net/wireless/core.c, 7.3.6)

Both wiphys are allocated with `wiphy_new()` and registered at **module init** (`initWlan` -> `createWirelessDevice`,
`glP2pCreateWirelessDevice`), before any hardware is touched; no parent device (`set_wiphy_dev` is not called).

`wiphy_new_nm()` sanity WARNs:
| check | STA ops (`mtk_wlan_ops`) | P2P ops (`mtk_p2p_ops`) |
|---|---|---|
| add_key needs del_key + set_default_key | ok | ok |
| auth needs assoc/deauth/disassoc | no auth (assoc alone is allowed) | no auth |
| connect needs disconnect | ok | ok |
| join_ibss needs leave_ibss | ok | ok |
| add_station needs del_station | ok | ok (TDLS add/change + del) |
| start_ap needs stop_ap | - | ok |
| suspend needs resume | ok | - |
| sched_scan_start needs stop | ok | - |
| remain_on_channel needs cancel | ok | ok |

`wiphy_register()` checks, in order:
| check | STA wiphy | P2P wiphy |
|---|---|---|
| wowlan GTK flags / empty wowlan (CONFIG_PM=y) | `DISCONNECT|ANY` -> ok | same -> ok |
| TDLS channel switch feature w/o ops | feature not set -> ok | ok |
| PD/NAN/NAN_DATA/WDS ifmodes | none | none |
| pmsr_capa | none | none |
| self-managed reg + custom flags | `REGULATORY_CUSTOM_REG` only -> ok | same |
| coalesce | none | none |
| ap_sme_capa needs HAVE_AP_SME | - | `ap_sme_capa=1` + `WIPHY_FLAG_HAVE_AP_SME` -> ok |
| addresses / perm_addr | none | none |
| max_acl_mac_addrs | 0 | 0 |
| bss_select_support | 0 | 0 |
| 4WAY_HANDSHAKE_STA_1X ext feature | not set | not set |
| update_connect_params w/o FW_ROAM | op not set (FW_ROAM is set anyway) | ok |
| ifmodes sanity | `STATION|ADHOC|P2P_CLIENT|P2P_GO` (0x306) | `STATION|AP|P2P_CLIENT|P2P_GO` (0x30c) |
| iface combinations | 1 combo: max_if 2, 2 channels, limits {STATION x1}, {P2P_CLIENT|P2P_GO x1}; no overlap, types ⊆ ifmodes, sum 2 >= 2 -> ok | same combo -> ok |
| cipher suites (no duplicates) | WEP40, WEP104, TKIP, CCMP, AES_CMAC, NO_GROUP_ADDR -> ok | same table -> ok |
| bands: n_channels, n_bitrates, no 6 GHz HT, <= 32 rates, freq_offset | 2.4 GHz 14 ch / 12 rates; 5 GHz 39 ch / 8 rates; HT caps; ok | same (shared `mtk_band_*` structs) |
| iftype_data | none | none |
| have_band | yes | yes |
| **vendor commands need policy + doit** | **failed before the port** (no policy) -> fixed with `VENDOR_CMD_RAW_DATA` | same (4 commands) |
| wowlan patterns | none | none |
| max_num_akm_suites | 0 -> defaulted | 0 -> defaulted |
| n_radio | 0 | 0 |

Other settings: STA `flags = SUPPORTS_FW_ROAM | HAS_REMAIN_ON_CHANNEL | SUPPORTS_TDLS | TDLS_EXTERNAL_SETUP`,
`max_sched_scan_reqs = 1` (replaces the removed `WIPHY_FLAG_SUPPORTS_SCHED_SCAN`), `max_scan_ssids = 10+1`,
`max_scan_ie_len = 512`, `max_sched_scan_ssids = 7`, `max_match_sets = 16`, `max_sched_scan_ie_len = 512`,
`max_remain_on_channel_duration = 500`, `signal_type = MBM`, `mgmt_stypes` table, `wext = &wext_handler_def`
(CFG80211_WEXT). P2P: `HAS_REMAIN_ON_CHANNEL | HAVE_AP_SME | TDLS flags`, `max_scan_ssids = 1`,
`max_scan_ie_len = 512`. Regulatory flags already used `wiphy->regulatory_flags` (no old `WIPHY_FLAG_*` reg bits).

Notes / risks: both wiphys share the same `ieee80211_supported_band`/channel arrays (as in stock), so regulatory
processing of one modifies the other's channel flags; the 5 GHz table contains channels 200-216 at 6000-6080 MHz
(vendor table, regdb will keep them disabled); `wlanUpdateChannelTable()` rewrites channel flags after registration
without the wiphy lock (as in stock). [V]

---------------------------------------------------------------------------------------------------

## (e) Firmware, configuration and NVRAM files

> Part 2: names are now `mediatek/mt6739/...` and a missing/invalid NVRAM record stops the Wi-Fi start unless
> `allow_missing_nvram=1`; the MAC fallback changed. See (o). The table below describes part 1.

All requests use the firmware loader with the platform device (`HifInfo->Dev`); put the files in `/lib/firmware/`.

| file (request name) | API | call site | vendor source (stock) | missing -> |
|---|---|---|---|---|
| `WIFI_RAM_CODE_6755` (`"WIFI_RAM_CODE_" + glGetChipInfo()`) | `request_firmware()` (unchanged vendor code, retried on -EAGAIN) | `kalFirmwareImageMapping()` (gl_kal.c) from `wlanProbe` / `nic_pwr_mgt.c` | same name, `request_firmware` | probe fails (-EIO) |
| `WIFI` (NVRAM record) | `request_firmware()`, once per adapter, cached until `wlanNetDestroy()` | `glNvramGetBlob()`/`glNvramReadBlob()` (platform.c) via `kalCfgDataRead16/kalCfgDataRead` (glLoadNvram, `kalRetrieveNetworkAddress`, `wlanLoadManufactureData` path, NVRAM-read OID) | `filp_open("/vendor/nvdata/APCFG/APRDEB/WIFI")` per access | see below |
| `wifi.cfg` | `firmware_request_nowarn()` | `wlanProbe` (gl_init.c) -> `kalRequestCfgFile()` | `/data/misc/wifi.cfg`, `/data/misc/wifi/wifi.cfg`, `/etc/firmware/wifi.cfg` (in that order) | silently skipped (stock: absent) |
| `wifi_fw.cfg` | `firmware_request_nowarn()` | `wlanFwFileCfg()` (fwcfg.c) -> `kalRequestCfgFile()` | `/etc/firmware/`, `/vendor/firmware/`, `/data/misc/wifi/wifi_fw.cfg` | silently skipped (stock: absent) |

**NVRAM layout** (unchanged, the raw NVRAM file): 1024-byte `WIFI_CFG_PARAM_STRUCT` (`include/CFG_Wifi_File.h`),
little endian; a 1026-byte copy with the Android 2-byte trailer also works. Offsets used (per 01-stock-stack.md §E.1):
u2Part1OwnVersion 0x00 / PeerVersion 0x02, MAC 0x04..0x09, country 0x0a, rTxPwr 0x0c..0x33, aucEFUSE 0x34..0xc3,
ucTxPwrValid/ucSupport5GBand 0xc4/0xc5, band edge 0xc6..0xc9, reg channel map 0xca/0xcb (+subbands from 0xcc),
ext size u16 0xfa (>= 1024 -> whole record sent to firmware as CMD 0xEF), u2Part2OwnVersion 0x100 / Peer 0x102,
bw20 0x104/0x105, ucEnable5GBand 0x106, RSSI compensation 0x108..0x10b. Reads beyond the image are short reads.
The stock unit's record equals the project default (`libcustom_nvram.so` @0x1290c) except the MAC (01-stock-stack §E.2).

**Missing NVRAM** (stock behaviour for a missing file, kept, now announced): one `pr_warn` ("NVRAM blob "WIFI" not
found ..."), `fgNvramAvailable = FALSE`, no CMD 0xEF, firmware/efuse TX power and band defaults, driver default
country, an "NVRAM WARNING: Err = 0x01" pseudo-BSS in scan results, MAC from efuse if valid, else
`00:08:22` + 3 bytes of uptime (an extra `pr_warn` now says so; it changes every boot). Not implemented here (platform
glue decision): DT `local-mac-address`/nvmem MAC precedence as proposed in 01-stock-stack §G.5. **FLAG**: ship the
`WIFI` blob with the unit's MAC or the MAC will be random per boot.

**NVRAM writes** (`kalCfgDataWrite16`, used by the NVRAM-write OID/iwpriv): kernel file writes, compiled out by default
(`CFG_WLAN_ANDROID_DEBUG_IO=0`): they fail (return FALSE) with a one-time warning; the cached image is not modified.

**Kernel-side file I/O accounting** (grep `filp_open|kernel_read|kernel_write|vfs_read|vfs_write|set_fs` in wlan/):
| hit | built by default? |
|---|---|
| `gl_kal.c` `kalFileOpen/Read/Write`, `kalWriteToFile`, `kalReadToFile` (filp_open, kernel_read/write) | no: `#if CFG_WLAN_ANDROID_DEBUG_IO` (default 0 -> stubs that refuse) |
| `platform.c` `nvram_write()` (filp_open, kernel_write) | no: `#if CFG_WLAN_ANDROID_DEBUG_IO` |
| `gl_kal.c` `kalFirmwareImageMapping` alternative (filp_open, set_fs) | no: `#if !OPEN_FIRMWARE_BY_REQUEST` (=1), vendor dead code |
| `gl_init.c` `readMac()`/`hasFile()` (filp_open, __vfs_read) | no: `CFG_TC10_FEATURE=0`, vendor dead code |
| comments mentioning the old calls (platform.c, gl_kal.c) | - |
Callers that end in the refusing stubs by default: the "get_mem" memory dump to `/sdcard/dump_*.hex`
(`nic_cmd_event.c`, OID completes anyway) and TC10-only code (not built).

**Other Android-only debug paths gated/dropped**: MET systrace markers (`kallsyms_lookup_name("tracing_mark_write")`,
not exported) compiled out; MET procfs knobs kept (they only set fields).

---------------------------------------------------------------------------------------------------

## (f) Compat shims (`gen2/os/linux/include/gl_mainline_compat.h`)

| shim | stock service | mainline behaviour | hardware-affecting? | call sites |
|---|---|---|---|---|
| `aee_kernel_exception/warning/reminding` -> `gl_compat_aee()` | mt-plat AEE crash DB (`aee_kernel_warning_api`) | `pr_warn` with module/message/file:line | no | via `kalSendAee*`: `wlanAdapterStart` (FW ready / RAM code fail), `nicpmSetDriverOwn`, `wlanImageSectionDownloadStatus` (EID/SeqNum), `nicRxProcessEventPacket` (FW flushed too much), `aisFsmRunEventScanDoneTimeOut`, `scnSendScanReq*` (bad scan type/channel) |
| `struct wake_lock`, `wake_lock_init/destroy/lock/timeout/unlock/active` | Android wakelock API (wakeup_source inside) | registered `wakeup_source` (`wakeup_source_register/unregister`, `__pm_stay_awake/__pm_wakeup_event/__pm_relax`), timeout in jiffies as before; no-ops with `CONFIG_PM_SLEEP=n` | power policy only | `KAL_WAKE_LOCK_*`: `rAhbIsrWakeLock` (ISR, 100 ms timeout), `rTxThreadWakeLock`, `rTimeoutWakeLock`, `rApWakeLock` (hotspot), cnm timer `rWakeLock` |
| `set_logtoomuch_enable()` | MTK printk flood detector | no-op | no | `wlanDbgSetLogLevelImpl` |
| `connectivity_export_show_stack()` | BSP adapter -> `show_stack()` | `sched_show_task()` | no | `kalShowStackEachTask` |
| `connectivity_export_tracing_record_cmdline()` | BSP adapter | no-op (only used by the compiled-out MET markers) | no | `KERNEL_event_trace_printk` |
| `spm_resource_req(5, 0x1f/0)` | MTK SPM: keep SoC out of deep idle/SODI | `pr_warn_once`, returns false | **yes** (no SPM idle on mainline MT6739) | `kalBoostCpu` (plat/mt6739) from `kalPerMonHandler/kalPerMonStop` |
| `mt_ppm_sysboost_freq(BOOST_BY_WIFI, 23400000/0)` | MTK PPM CPU frequency floor | `pr_warn_once` | **yes** (perf; a cpufreq QoS request would be the equivalent) | `kalBoostCpu` |
| `emi_mpu_set_region_protection()` + `SET_ACCESS_PERMISSON` etc. | EMI MPU region 21 via ATF SMC 0x82000209 (AP forbidden on first 512 KiB of CONSYS memory, APC 0x00b6da2d) | `pr_warn_once`, returns -ENODEV; permission word still computed identically. With patches 0184-0195: imported from `mtk_wcn_mainline`, which sets region 21 at the wmt probe when `emi_mpu` is 1 or 2 and, for this call, only verifies that it holds these words (the default 0 returns 0 without an SMC); a failed verification refuses the Wi-Fi start (WIFI_PORT_NOTES §3.8) | **yes** (protection only; see 02-soc §3) | `HifPdmaInit` (hif/ahb/mt6739) |
| `extern phys_addr_t gConEmiPhyBase` | BSP reserved-mem hook | must be exported by the WMT side | - | `HifPdmaInit` log + MPU call |
| `fb_register_client/unregister`, `FB_EVENT_BLANK`, `FB_BLANK_*`, `struct fb_event` | fb notifier blank events (screen on/off policy) | registration is a no-op (pr_info), callback never runs = "screen always on" | no | `kalFbNotifierReg/UnReg` (initWlan/exitWlan), `wlan_fb_notifier_callback` |
| `gl_compat_sched_setscheduler()` | `sched_setscheduler()` (unexported) | `sched_setattr_nocheck()` with same policy/prio, nice kept | no | `kalChangeSchedParams`; `wfdAdjustThread` (compiled out) |
| `gl_compat_strncpy()` | `strncpy()` (removed) | byte-exact copy + zero pad | data to FW (chip config) | `kalStrnCpy`: wlan.cfg parser (`wlanCfgGet/Set/Parse*`), gl_proc.c country, gl_wext.c name, gl_wext_priv.c (`SET_CHIP` -> chip config cmd, text buffers) |
| `CFG_WLAN_ANDROID_DEBUG_IO` | - | port switch, default 0 | - | (e) |

WMT/adaptor services (not shims, real imports, (g)/(k)): `mtk_wcn_consys_hw_wifi_paldo_ctrl` (VCN33_WIFI HW mode at
probe/remove — **essential**), `mtk_wcn_wmt_wlan_reg/unreg`, `mtk_wcn_wmt_msgcb_reg/unreg`, `mtk_wcn_wmt_assert_timeout`,
`mtk_wcn_stp_coredump_start_get`, `mtk_wcn_set_connsys_power_off_flag`, `mtk_wcn_wmt_set_wifi_ver`,
`wmt_lib_get_fwinfor_from_emi`, `gConEmiPhyBase`.

---------------------------------------------------------------------------------------------------

## (g) TEMP(wmt-header) commits and what the Wi-Fi side needs from WMT

TEMP commits (to be dropped at integration; the WMT port must provide equivalents):
1. `fefe7b931` **TEMP(wmt-header): osal: build without the Android <linux/wakelock.h>** —
   `osal_typedef.h` includes `<linux/wakelock.h>` (gone) and `osal.h` embeds `struct wake_lock` when
   `CONFIG_PM_WAKELOCKS` is unset. Changed to `<linux/pm_wakeup.h>` and an embedded `struct wakeup_source`.
   Reason: `wmt_exp.h` (adaptor, gen2 `gl_rst.h`) includes `osal.h`; Wi-Fi code does not use `OSAL_WAKE_LOCK`.
2. `33a3c552d` **TEMP(wmt-header): add mtk_wcn_cmb_stub.h for wmt_exp.h/wmt_plat.h** — `wmt_exp.h`/`wmt_plat.h`
   include `<mtk_wcn_cmb_stub.h>` (a BSP mt-plat header, not in the tree). Copied from the MT6739 4.4.146 kernel plus
   `typedef enum CMB_STUB_AIF_X CMB_STUB_AIF_X;` and `..._CTRL` (the O1 headers use typedef names).

What the Wi-Fi side needs from the WMT headers:
- `wmt_exp.h` (both modules): `MTK_WCN_WMT_WLAN_CB_INFO` (+ `wmt_wlan_probe_cb/remove_cb/bus_cnt_get_cb/bus_cnt_clr_cb`
  typedefs), `mtk_wcn_wmt_wlan_reg(P_MTK_WCN_WMT_WLAN_CB_INFO)`, `mtk_wcn_wmt_wlan_unreg(VOID)`, `MTK_WCN_BOOL`,
  basic OSAL types (`INT32/UINT32/PUINT8/VOID/...` from `osal_typedef.h`).
- adaptor only (abstract API, `MTK_WCN_WMT_STP_EXP_SYMBOL_ABSTRACT`, `WMT_IDC_SUPPORT=1`): `ENUM_WMTDRV_TYPE_T`
  (`WMTDRV_TYPE_WIFI = 3`), `MTK_WCN_BOOL mtk_wcn_wmt_func_on(ENUM_WMTDRV_TYPE_T)`, `..._func_off(...)`,
  `MTK_WCN_BOOL_FALSE`.
- gen2 uses its **own** copies of `ENUM_WMTDRV_TYPE_T` / `ENUM_WMTMSG_TYPE_T` (gl_typedef.h) and `ENUM_STP_TX_IF_TYPE`
  (typedef.h). Its `ENUM_WMTDRV_TYPE_T` differs from the WMT one after `WMTDRV_TYPE_WMT` (WMT has `ANT = 5` inserted),
  as in the vendor sources; only `WIFI = 3` and the message types are exchanged, which match. Keep the WMT values.

Exports gen2/adaptor need from wmt_drv (all confirmed as `EXPORT_SYMBOL` in `wmt/` in this worktree):
| symbol | prototype as used | defined in |
|---|---|---|
| `mtk_wcn_wmt_func_on` / `_off` | `MTK_WCN_BOOL f(ENUM_WMTDRV_TYPE_T)` | wmt/common_main/core/wmt_exp.c |
| `mtk_wcn_wmt_wlan_reg` / `_unreg` | `INT32 f(P_MTK_WCN_WMT_WLAN_CB_INFO)` / `INT32 f(VOID)` | wmt_exp.c |
| `mtk_wcn_wmt_msgcb_reg` / `_unreg` | `INT32 f(ENUM_WMTDRV_TYPE_T, PF_WMT_CB)` / `INT32 f(ENUM_WMTDRV_TYPE_T)` | wmt_exp.c |
| `mtk_wcn_wmt_assert_timeout` | `MTK_WCN_BOOL f(ENUM_WMTDRV_TYPE_T, UINT32 reason, INT32 timeout)` | wmt_exp.c |
| `mtk_wcn_set_connsys_power_off_flag` | `MTK_WCN_BOOL f(MTK_WCN_BOOL)` | wmt_exp.c |
| `mtk_wcn_wmt_set_wifi_ver` | `VOID f(UINT32)` | wmt_exp.c |
| `wmt_lib_get_fwinfor_from_emi` | `PUINT8 f(UINT8 section, UINT32 offset, PUINT8 buf, UINT32 len)` | wmt/common_main/core/wmt_lib.c |
| `mtk_wcn_stp_coredump_start_get` | `MTK_WCN_BOOL f(VOID)` (gen2 declares `BOOLEAN`, ABI-compatible return in r0) | wmt/common_main/core/stp_core.c |
| `mtk_wcn_consys_hw_wifi_paldo_ctrl` | `INT32 f(UINT32 enable)` | wmt/common_main/platform/mtk_wcn_consys_hw.c |
| **`gConEmiPhyBase`** | `phys_addr_t` (32-bit here) | in this worktree **only** `connectivity/common/connectivity_build_in_adapter.c` (BSP adapter, not built by the new connectivity Makefile). Per `phase2/wmt-port-notes.md` (a), the WMT port exports it from its shim module `mtk_wcn_mainline.ko` (reserved-memory lookup at init), so wlan_drv_gen2 will depend on that module too. |

Merge notes (from reading `phase2/wmt-port-notes.md`, not from building against wt-wmt):
- Drop both TEMP commits; the WMT port has its own `osal.h`/`osal_typedef.h` changes and moves
  `mtk_wcn_cmb_stub.h` to `drivers/misc/mediatek/include/`. Then both wlan Makefiles need
  `-I$(srctree)/drivers/misc/mediatek/include` added (one line each); nothing in wlan includes
  `connectivity_build_in_adapter.h` any more (plat_priv.c uses gl_mainline_compat.h).
- The WMT notes ask wlan to build with `-DMTK_WCN_WMT_STP_EXP_SYMBOL_ABSTRACT -DWMT_IDC_SUPPORT=1`. The adaptor
  already does. **gen2 cannot**: it defines its own `ENUM_WMTDRV_TYPE_T`/`ENUM_WMTMSG_TYPE_T`/`ENUM_STP_TX_IF_TYPE`,
  which collide with the abstract `wmt_exp.h`/`stp_exp.h` definitions (redefinition errors), and the vendor gen2
  Makefile did not define it either. ABI is unaffected: gen2 only uses the non-abstract `wmt_exp.h` part.
- `CFG_WMT_LTE_COEX_HANDLING`: gen2 uses 0 (what the vendor gen2 build saw), wmt_drv uses 1. It only changes the tail
  of `ENUM_PIN_ID` and one prototype in `wmt_plat.h`; gen2 and the adaptor use none of them (checked with grep), so the
  value has no effect on generated code and can be set to 1 at merge if you prefer identical header views.
- The WMT shim also exports `spm_resource_req`, `mt_ppm_sysboost_freq`, `emi_mpu_set_region_protection`,
  `connectivity_export_show_stack/_tracing_record_cmdline`. gen2 does not import them: its static-inline shims in
  `gl_mainline_compat.h` take precedence and warn instead of pretending success (the WMT shim returns success/0 for
  SPM and EMI MPU). Keep only one behaviour at merge if you want (recommendation: keep gen2 independent).
  With patches 0184-0195 gen2 imports `emi_mpu_set_region_protection` from the shim (extern prototype in
  `gl_mainline_compat.h`); the others stay local.

---------------------------------------------------------------------------------------------------

## (h) Remaining warnings (clean rebuild, `logs/wlan-final-build.log`): 44

> Part 2: still exactly these 44 (same classes, files and counts) in all three configurations; only line numbers
> moved (e.g. gl_init.c -Waddress now at :2404/:2416/:2541/:2555/:3641). No warning comes from new code.

Flags: gen2 only: `-Wno-missing-prototypes -Wno-missing-declarations` (102 and 98 instances; non-static vendor
functions without prototypes; fixing means touching ~100 vendor functions). No other suppression.

| class | count | where | assessment |
|---|---|---|---|
| `-Waddress` | 16 | gl_init.c (5), gl_p2p_init.c (4), gl_cfg80211.c (2), platform.c, stats.c, que_mgt.c, p2p_func.c, gl_bow.c | vendor NULL checks of array/member addresses (always true/false); harmless |
| `-Wcast-function-type` | 11 | saa_fsm.c (6), scan_fsm.c, privacy.c, sec_fsm.c, wlan_bow.c, gl_rst.c | vendor callback casts (timer/tx-done/WMT msg callback returning `void *`); work with the ARM AAPCS; would trip CFI (off) |
| `-Wimplicit-fallthrough` | 8 | tdls.c (2), wlan_lib.c (1), 5 reported at printk.h:511 (a DBGLOG ending a case, e.g. `wlanoidSetAcpiDevicePowerState`, `mtk_p2p_cfg80211_change_iface`) | vendor switch fallthroughs |
| `-Wempty-body` | 6 | ahb.c (2), ahb_pdma.c, wlan_p2p.c, gl_p2p_init.c, gl_wext_priv.c | `if (x) DEBUG_MACRO;` with empty macro |
| `-Wmisleading-indentation` | 1 | gl_bow.c:900 (was :897 in part 1) | **vendor bug kept**: BoW TX stops its subqueue on every packet (missing braces) |
| `-Wenum-conversion` | 1 | p2p_fsm.c:1793 | vendor passes `OP_MODE_P2P_DEVICE` (3) where `BSS_TYPE_P2P_DEVICE` (3) is meant: same value, behaviour correct |
| `-Wunused-but-set-parameter` | 1 | wlan_bow.c:2971 | vendor |

---------------------------------------------------------------------------------------------------

## (i) User-visible interfaces and security observations

> Part 2: capability gates, engineering-mode option, proc permissions, vendor/P2P/TDLS fixes and the over-the-air
> audit are in (m)/(n); the "Recommendations" below have been implemented except where (m) lists items as open.

Method: one read-only audit pass over every interface below (subagent; it followed calls into `common/wlan_oid.c`,
`mgmt/swcr.c`, `nic/nic_cmd_event.c` and `mgmt/wmm.c`), then I re-read every item that is marked **fixed** or **[V]**
myself. **[I]** = reported by the audit and plausible from the code, but not re-traced by me. Line numbers are those of
`wifi-wlan` before commit `7fe0c3778`. Apart from the p2p0 handler table (see 5), every finding is an inherited vendor
bug that was just as reachable in 4.4.

Live configuration that matters here: `FW_CFG_SUPPORT`, `CFG_SUPPORT_THERMO_THROTTLING`, `CFG_SUPPORT_SET_CAM_BY_PROC`,
`CFG_SUPPORT_PRIV_MCR_RW`, `CFG_SUPPORT_SWCR`, BOW, Wi-Fi Direct and WFD are on. `CFG_SUPPORT_GSCN`, `CFG_SUPPORT_NCHO`,
WAPI, P2P_ECSA and HS20 are off. Testmode exists only with `CONFIG_NL80211_TESTMODE` (off in the target config). The
P2P wiphy is registered at module init, even with P2P off.

**Fixed in commit `7fe0c3778`** (one-line bounds checks, no change for well-formed input; each tagged `port (bounds fix)`):

| where | bug | reach |
|---|---|---|
| `gl_wext_priv.c` `_priv_get_string` (`IOCTL_GET_STRING`) | `copy_from_user(extra, ptr, user_u16_len)` into the 512-byte buffer the wext core allocates for GET ioctls: heap overflow up to 64 KiB **[V]** | any user (odd ioctl number, no capability check) |
| `gl_wext_priv.c` `priv_set_ndis`/`priv_get_ndis` | `inNdisOidlength` never bounded by `aucOidBuf[4096]`. RF-test query echoes the length, so `copy_to_user` leaks `.bss`; async replies write past it **[V]** (the async half is **[I]**) | any user via `GET_STRUCT`/`PRIV_CMD_OID` |
| `gl_wext_priv.c` `PRIV_CMD_GET_CH_LIST` | `NumOfChannel` ints copied out, only `j` written in AP mode: stack leak **[V]** | any user |
| `gl_proc.c` `cfgWrite`/`cfgRead` | a 32-char key in `aucCfgQueryKey[32]` has no NUL; `cfgRead` runs `strlen`/`memcpy` over it into a stack struct **[V]**. Keys are now at most 31 chars | uid 2000 / gid 1010 |
| `gl_proc.c` `procCountryRead` | ignores `count` (overruns the reader's own buffer) **[V]** | any reader |
| `gl_proc.c` `procTxDoneCfgWrite`, `procSetCamCfgWrite` | uninitialised `aucModule` printed with `%s` when `sscanf` fails **[V]** | uid 2000 / gid 1010 |
| `gl_bow.c` `mt6620_ampc_read` | up to the kfifo depth copied into `aucBuffer[64]` on the stack: stack overflow with event data **[V]** | whoever can open `/dev/ampc0` |
| `gl_p2p_cfg80211.c` testmode `sigma_pre_cmd` | `memcpy(&rParams, data, len)` into an 8-byte stack struct **[V]** | CAP_NET_ADMIN + testmode |
| `wlan_oid.c` `wlanoidSendNeighborRequest` | allocation size truncated to `UINT_8`, copy not: heap overflow **[V]** | CAP_NET_ADMIN + testmode, AIS connected |
| `gl_vendor.c` `set_significant_change`/`set_hotlist` | netlink `num_ap` indexes `ap[16]` unchecked **[V]** | CAP_NET_ADMIN |
| `gl_vendor.c` `keep_alive_start` | copies `u2IpPktLen` bytes from an `IP_PKT` attribute of any length. This over-reads the skb, and the data goes to firmware and out over the air **[V]** | CAP_NET_ADMIN |
| `gl_p2p.c` `mtk_p2p_wext_set_key` | `key_len` copied into a 100-byte stack buffer. The 7.3 core checks `key_len`, but the handler re-reads user memory, so it is reachable through a double-fetch race. In 4.4 it was reachable directly **[V]** | CAP_NET_ADMIN |

### Interfaces

| interface | permissions | open findings (not fixed: need more than a one-liner or a policy decision) |
|---|---|---|
| **`/proc/net/wlan/`** (`dbgLevel`, `TxDoneCfg`, `autoPerfCfg`, `setCAM`, `cfg`), `/proc/net/wlan0/` | dir 0555; listed files 0664, owned 2000:1010 (`proc_set_user`); `country`, `wlanThermo` 0664 root; `cmdDebug` 0444; `met_ctrl`/`met_port` mode 0, so 0444 root | uid 2000 and gid 1010 are Android `shell`/`wifi`. **On a plain Linux userland they may belong to any account: check the target's passwd/group.** `cfgRead` prints the firmware reply with `%s` (stack over-read if firmware fills 272 bytes without a NUL, low **[I]**). `procfile_read` sizes `msg_info[128]` with max instead of min (latent: `availSize` is at most 1 **[I]**). `aucProcBuf` is shared without a lock (no memory effect found). `dbgLevel` lets uid 2000 enable LOUD logging, which turns on debug dumps that over-read. `kalMet*WriteProcfs` stores an uninitialised int when `sscanf` fails (root, low). |
| **wlan0 wext private ioctls** (`SIOCIWFIRSTPRIV`+0..15) | the 7.3 core requires CAP_NET_ADMIN for even (SET) numbers. **Odd numbers need nothing:** `GET_INT`, `GET_STRUCT`, `SET_STRUCT_FOR_EM` (+11), `GET_INTS`, `GET_STRING`. The `capable()` test for `SET_STRUCT_FOR_EM` in `priv_support_ioctl` is dead code (the handler table is registered, in 4.4 too) | **High: `SET_STRUCT_FOR_EM` is a set ioctl on an odd number**, so any user reaches `_priv_set_struct`: `PRIV_CMD_OID` gives every set-OID (MCR write, EEPROM write, sw-ctrl, test mode, log level), plus `PRIV_CMD_SW_CTRL`, WSC IE and TX-power back-off **[V]**. **MCR**: offset masked to 0..0xFFFC, but `HIF_DRV_BASE` is mapped with length 0x5c (one page), so read/write lands up to 60 KiB past the mapping (`wlan_oid.c` `HAL_MCR_RD`/`HAL_MCR_WR`; the masking is **[V]**, the mapping size is **[I]**). Read is unprivileged through `GET_STRUCT`. Offsets of 64 KiB and above go to firmware as `CMD_ID_ACCESS_REG` with any chip address. **sw-ctrl**: id `0x10010003` writes `arBssInfo[u4Data>>16]` (index up to 65535, **[V]**); `0x9F00xxxx` (swcr test-PS) indexes `arBssInfo[ucOpt0]` up to 255 and can dereference a NULL `prStaRec` **[I]**. Results can be read back through `GET_INT`/`GET_STRUCT`. `_priv_set_struct` `kalMemCmp(aucOidBuf, pcExtra, len)` reads up to 4 KiB of stack past the 16-byte `iwr->u` (result only logged, low). `wmmDumpActiveTspecs` ("dumpts") miscounts the remaining length: about 40 bytes of overflow with 8 active TSPECs (needs an AP that accepts them, **[V]**). `_priv_set_ints` copies bytes, not ints. That hides a negative-index write in `acTxPwrLimit2G[setting[1]-1]`, so fixing the copy alone would make it live (CAP_NET_ADMIN, low). `_priv_set_string`: a 4096-byte input has no NUL (CAP_NET_ADMIN, low **[I]**). |
| **Android DRIVER commands** (`SIOCDEVPRIVATE+1` through `.ndo_siocdevprivate`, wlan0 and p2p0) | **no capability check** (as in 4.4 via `ndo_do_ioctl`) | Any user can change Miracast, TSPEC, CH_ENV, … state. `MIRACAST` before P2P is launched writes through a NULL `prP2pFsmInfo` (oops, unprivileged DoS **[I]**). `CH_ENV_GET`'s `snprintf` loop ignores `nleft` and can write about 700 bytes into the 520-byte `priv_cmd` (inside the kmalloc-1024 slack today, low **[I]**). The `%s` print of a non-terminated `priv_cmd->buf` is bounded by the trailing `total_len` field (1..512 always contains a zero byte), so it cannot read past the allocation **[V]**. `PRIV_CMD_P2P_MODE` re-registers p2p0 from inside the ioctl, which already holds RTNL → deadlock (see (c)). |
| **TDLS test commands** (iwpriv `set_str_cmd` → `TdlsexCmd`) | CAP_NET_ADMIN (even number) | Some TDLS test sub-commands call the cfg80211 TDLS helpers with `(void *)0x1` as the netdev/wdev: oops when used (CAP_NET_ADMIN, DoS) **[V]**. |
| **nl80211 vendor commands** (24 on wlan0's wiphy, 4 on the P2P wiphy) | `GENL_UNS_ADMIN_PERM` (CAP_NET_ADMIN in the netns); `VENDOR_CMD_RAW_DATA` means `data` may be NULL with length 0, as in 4.4 | **Type confusion on the P2P wiphy**: `get_channel_list`, `set_country_code`, `get_roaming_capabilities` and `config_roaming` take `(P_GLUE_INFO_T) wiphy_priv` whenever iftype is not AP. On the P2P wiphy (`P2P_CLIENT`/`P2P_GO`) that private area holds only a 4-byte pointer, so kalIoctl works on heap past the wiphy allocation **[V]**. The fix is to select by wiphy identity, or to drop `mtk_p2p_vendor_ops` (decision). Missing `data_len` checks: `enable_roaming` dereferences NULL `data`; small 4–8 byte over-reads in `get_channel_list`, `set_country_code`, `keep_alive_stop`, `set_band` and `set_roaming_policy`; `wlanoidConfigRoaming` walks past its buffer **[I]**. `set_significant_change`/`set_hotlist` still walk raw TLVs past `data_len` (the write is fixed). These two are absent from the stock binary. |
| **nl80211 testmode** (only with `CONFIG_NL80211_TESTMODE`) | CAP_NET_ADMIN | sw_cmd reaches `wlanoidSetSwCtrlWrite` (the sw-ctrl writes above). Many sub-commands lack `len >= sizeof` checks (small skb over-reads; `STR_CMD` passes `len - sizeof(*prParams)`, which can go negative). P2P sub-commands dereference NULL `prP2pFsmInfo` before P2P is launched. NOA/WFD settings read `sizeof(struct)` bytes regardless of `len` (the WFD bytes go into WFD IEs, an over-the-air leak, medium-low). All **[I]**. |
| **p2p0 wext** (standard + `IOC_P2P_*` private) | **new in the port:** 4.4 dispatched a subset through `p2pDoIOCTL`; 7.3 has no `ndo_do_ioctl` fallback, so the driver's own `mtk_p2p_wext_handler_def` is installed. Even numbers need CAP_NET_ADMIN (4.4's core applied the same SET check). Odd numbers need nothing: `IOC_P2P_DISCOVERY_RESULTS`, `GET_STRUCT`, `GET_REQ_DEVICE_INFO`, `SIOCGIWSCAN`, `SIOCGIWPOWER` | `IOC_P2P_DISCOVERY_RESULTS` has get_args NONE, so `extra` is the 16-byte `iwr->u`, but the handler writes up to `extra+4096`. Latent: the device count is never incremented (no caller of `scanSendDeviceDiscoverEvent`). 4.4 passed the same 16-byte union **[I]**. `mtk_p2p_wext_set_struct` has the same out-of-bounds `kalMemCmp` debug compare (low). The `GET_STRUCT` sub-commands, `REQ_DEVICE_INFO`, `wsc_ie` and `password_ready` were checked and are bounded. |
| **wlan0 standard wext** | SET: CAP_NET_ADMIN (core). GET: unprivileged except `SIOCGIWENCODE*` | GETs checked and bounded (`SIOCGIWSCAN` by `pcEnd`; ENCODE/GENIE return no data in the port). `wext_set_encode_ext` copies only `sizeof(iw_encode_ext)`, so the key bytes are read past it (keys set via wext are garbage; out-of-bounds read, CAP_NET_ADMIN, low **[I]**). |
| **`/dev/ampc0`** (BoW PAL char device, major 226) | no `device_create`, so there is no node unless userspace makes one; the driver does no permission check | read overflow fixed. `.owner` is commented out (use-after-free on `rmmod` with an open fd, root). `poll` returns `-EFAULT` as a mask. `write` is bounded at 64 bytes. |
| **`/dev/wmtWifi`** (adaptor, static major 153) | `device_create`, so devtmpfs default 0600 root:root | `WIFI_write` copies at most 11 bytes into a zeroed `local[12]`: OK **[V]**. `sema_init(&wr_mtx)` runs after `cdev_add`/`device_create` (small init race, low). |
| debugfs | none (the driver creates no debugfs entries) | — |

### Recommendations (not done; they change policy, so the decision is yours)

1. **Capability checks** (one commit, each a single line): `CAP_NET_ADMIN` in all `priv_*` wext wrappers (at least
   `SET_STRUCT_FOR_EM`, `GET_STRUCT`, `GET_INT`, `GET_INTS` and `GET_STRING`) and in `priv_support_driver_cmd`. This
   closes the unprivileged MCR, sw-ctrl and OID paths. Android's wifi HAL and the MTK tools run as root or with
   CAP_NET_ADMIN, so nothing legitimate should be affected.
2. Bound the MCR offset by `HIF_DRV_LENGTH` (both directions) and the sw-ctrl/swcr `arBssInfo` indexes by
   `NETWORK_TYPE_INDEX_NUM`.
3. P2P vendor commands: pick the glue pointer by wiphy identity, or drop `mtk_p2p_vendor_ops`.
4. Make the `/proc/net/wlan` owner configurable, or drop `proc_set_user(2000, 1010)` on non-Android systems.
5. Keep `CONFIG_NL80211_TESTMODE` off (it is off in the target config).

### qmDetectRxInvalidEAPOL (task 7)

See (j). Summary: it implements the FragAttacks CVE-2020-26139 mitigation in AP/GO mode. EAPOL frames that the driver
would forward to another station are dropped while the sender's TX key is not installed. It was missing from the
public source, so a gen2 build without it would relay EAPOL frames from associated-but-unkeyed stations to other
clients. It is reconstructed (`ac24bc605`).

---------------------------------------------------------------------------------------------------

## (j) nm comparison with the stock modules

Method: `readelf -sW` FUNC symbols (suffixes `.constprop/.isra/.part/.cold` stripped) of the stock `.ko` vs the linked
port objects. wlan_drv_gen2: stock 1681, port 1715. wmt_chrdev_wifi: stock 8, port 10.

**In stock, missing in the port (28):**
| functions | reason |
|---|---|
| `customer_specific_tag_open/read/write/release`, `bss_get/set_customer_specific_tag` (6) | Skyroam `/proc/net/wlan/customer_specific_tag` add-on, no source (not reconstructed; see 01-stock-stack §A/§F) |
| `mtk_cfg80211_testmode_cmd`, `_get_link_detection`, `_get_scan_done`, `_get_sta_statistics`, `_set_packet_filter`, `_set_poorlink_param`, `_sw_cmd`, `mtk_p2p_cfg80211_testmode_cmd`, `_get_best_channel`, `_hotspot_block_cmd`, `_hotspot_config_cmd`, `_p2p_sigma_cmd`, `_p2p_sigma_pre_cmd`, `_sw_cmd`, `_wfd_update_cmd` (16) | `CONFIG_NL80211_TESTMODE` unset in our kernel config (they build with it set) |
| `kalFileOpen/Read/Write/Close` (4) | kernel file I/O gated by `CFG_WLAN_ANDROID_DEBUG_IO=0` |
| `mtk_cfg80211_mgmt_frame_register`, `mtk_p2p_cfg80211_mgmt_frame_register` (2) | renamed `..._update_mgmt_frame_registrations` (API change) |
| `p2pDoIOCTL` (1) | inlined into the new `p2pDoSiocDevPrivate` wrapper |
| (`qmDetectRxInvalidEAPOL` — now present: reconstructed, commit `ac24bc605`) | |

`wlanoidConfigRoaming` (the other stock-only function in 03-reference) is present (import cherry-pick).

**In the port, absent from stock (63):** 
- port additions (16): `gl_compat_aee`, `glNvramReadBlob`, `glNvramRelease`, `kalRequestCfgFile`,
  `mtk_cfg80211_update_mgmt_frame_registrations`, `mtk_p2p_cfg80211_update_mgmt_frame_registrations`,
  `wlanDoSiocDevPrivate`, `p2pDoSiocDevPrivate`, `wext_std_ioctl`, `wext_std_get_{range,scan,essid,encode,genie}`,
  `cfg80211_connect_bss`, `priv_to_wiphy`/`wiphy_priv` (kernel inlines emitted out of line);
- snapshot deltas (2): `mtk_cfg80211_vendor_set_significant_change`, `mtk_cfg80211_vendor_set_hotlist` are outside
  `CFG_SUPPORT_GSCN` in this source but absent from the stock binary (stock source had them disabled) — they register
  2 extra Android gscan vendor commands; candidates to drop;
- the rest (45) are `static` vendor functions that GCC 6.3 inlined and GCC 14 emits out of line (e.g. `rlmFill*IE`,
  `wmm*`, `saa*`, `wext_get_*`, `_priv_get/set_*`, `wlanNetDestroy`, `initWlan/exitWlan`, `strtok_r`,
  `cnmTimerSetTimer`), plus `rlmFreeMeasurementResources`/`scanIsValidSSID` (global in source, folded in stock).
- wmt_chrdev_wifi: `WIFI_init`/`WIFI_exit` (static init/exit, `init_module`/`cleanup_module` aliases in stock).

### qmDetectRxInvalidEAPOL (task 7)
Stock call site: `qmHandleRxPackets` .text 0x30184, right after the AP intra-BSS forwarding decision; body at 0x2e23c.
Decoded: returns TRUE if `u2PacketLen > 14`, `pvHeader != NULL`, the sender STA record's BSS is active and in
`OP_MODE_ACCESS_POINT` (GO/hotspot), ethertype == 0x888E (EAPOL), `eDst` is `FORWARD` or `HOST_WITH_FORWARD` (the
frame would be relayed to other stations) and the sender's `fgIsTxKeyReady != 1`. The caller then sets `eDst = NULL`,
returns the RFB and logs "(QM INFO) drop EAPOL packet not in sec mode"; the function itself logs
"(QM TRACE) QM: eDst:%d TxKeyReady:%d fgDrop:%d". All 11 field offsets were checked against this build.
**Assessment: security-relevant for AP/GO mode only** — it is the mitigation for "AP forwards EAPOL frames from an
unauthenticated sender to other clients" (FragAttacks, CVE-2020-26139 class): without it an associated-but-unkeyed
client can have EAPOL-ethertype frames relayed by the hotspot to other clients (DoS / helper for client-side attacks).
No effect in STA mode. Because the decoding is complete and the layout matches, it was reconstructed (≈30 lines,
commit `ac24bc605`, one deviation: NULL STA record -> no drop instead of a NULL dereference).

---------------------------------------------------------------------------------------------------

## (k) Undefined symbols of the linked objects (task 8)

> Part 2: 198 for gen2 in the default configuration, see (r).

`nm -u` on `gen2/wlan_drv_gen2.o` (195) and `adaptor/wmt_chrdev_wifi.o` (23); kernel exports checked in
`wifi7/out/build-arm/Module.symvers` (baseline 7.3.6 build).

(a) exported by the kernel: wlan_drv_gen2 **180**, wmt_chrdev_wifi **20** — all present in Module.symvers
(GPL-only ones used: `cfg80211_vendor_cmd_reply`, `clk_*`, `firmware_request_nowarn`, `irq_of_parse_and_map`,
`ktime_get_with_offset`, `of_property_read_variable_u32_array`, `__platform_driver_register`,
`platform_driver_unregister`, `sched_clock`, `sched_setattr_nocheck`, `sched_show_task`, `class_create/destroy`,
`device_create/destroy`; both modules are GPL-compatible). Not exported in 7.3.6 and therefore removed from the code:
`kallsyms_lookup_name`, `sched_setscheduler`, `dma_supported` (not used), `show_stack`, `tracing_record_cmdline`,
`netif_rx_ni`/`do_gettimeofday`/`__vfs_read`/`__vfs_write`/`set_fs` (gone).
Full list: see `wifi7/tmp/wlan/wlan_drv_gen2.class`, `wmt_chrdev_wifi.class`.

(b) expected from wmt_drv / the adaptor:
- wmt_drv (EXPORT_SYMBOL confirmed in `wmt/`): `mtk_wcn_consys_hw_wifi_paldo_ctrl`, `mtk_wcn_set_connsys_power_off_flag`,
  `mtk_wcn_stp_coredump_start_get`, `mtk_wcn_wmt_assert_timeout`, `mtk_wcn_wmt_msgcb_reg`, `mtk_wcn_wmt_msgcb_unreg`,
  `mtk_wcn_wmt_set_wifi_ver`, `mtk_wcn_wmt_wlan_reg`, `mtk_wcn_wmt_wlan_unreg`, `wmt_lib_get_fwinfor_from_emi`,
  `mtk_wcn_wmt_func_on`, `mtk_wcn_wmt_func_off`.
- `gConEmiPhyBase`: in this worktree EXPORT_SYMBOL only in `connectivity/common/connectivity_build_in_adapter.c`
  (BSP build-in adapter, not wired into the build); the WMT port exports it from `mtk_wcn_mainline.ko`
  (`phase2/wmt-port-notes.md`).
- wmt_chrdev_wifi (this branch, EXPORT_SYMBOL in `wlan/adaptor/wmt_chrdev_wifi.c`): `register_set_p2p_mode_handler`,
  `wifi_reset_start`, `wifi_reset_end`.
- `__this_module`: generated by modpost.

(c) unresolved: **none** (with `gConEmiPhyBase` coming from the WMT side's `mtk_wcn_mainline.ko`).

---------------------------------------------------------------------------------------------------

## (l) Open questions and most likely run-time problems

> Part 2: the five questions were decided (capability checks: done; testmode: off; vendor commands: option, default
> off; MAC precedence: done; names: done). Refreshed risk list in (s).

Most likely to be wrong at run time (ordered):
1. **gConEmiPhyBase / CONSYS memory**: comes from the WMT shim (reserved-memory lookup); must be correct, and the AP
   must not touch the first 512 KiB (EMI MPU region 21 is not programmed; with patches 0184-0195 it is, at the wmt probe, when `emi_mpu`
   is 1 or 2, WIFI_PORT_NOTES §3.8). Coordination item with the WMT port.
2. **wext standard handlers on wlan0** (new mapping): GET commands through the core's extra buffer were written from
   reading the code only; `iwconfig`/`iwlist` behaviour may differ in details (lengths, events). nl80211 users are not
   affected.
3. **cfg80211 BSS lookup at connect**: if the vendor's "inform BSS on the fly" fails, 7.3 WARNs and keeps the wdev
   disconnected while the firmware is connected (same as 4.4, but nl80211 userspace in 7.3 is stricter).
4. **change_iface iftype**: now updated by the STA driver as 7.3 requires; IBSS itself is not supported by the vendor
   (`CFG_SUPPORT_ADHOC=0`).
5. **Locking**: P2P ROC/mgmt_tx block for up to 2 s holding the wiphy lock (other nl80211 commands and cfg80211's own
   wiphy work wait meanwhile). `PRIV_CMD_P2P_MODE` via iwpriv self-deadlocks on RTNL (vendor bug, unchanged).
6. **rmmod with Wi-Fi up**: `exitWlan()` unregisters the wiphys before the netdevs; `wiphy_unregister()` waits for the
   interfaces to close (same in 4.4). Turn Wi-Fi off (`/dev/wmtWifi` "0") before unloading.
7. **IRQ trigger**: the raw `interrupts` flags cell is passed to `request_irq()`; needs the mainline DT to describe the
   wifi interrupt with the same 3-cell GIC encoding through the sysirq inverter (02-soc §1/§11).
8. **wakelocks**: wakeup sources are registered with `wakeup_source_register(NULL, ...)` (process context only) — fine
   with `CONFIG_PM_SLEEP=n` (no-ops); with PM_SLEEP they become real.
9. **NVRAM blob naming**: "WIFI" in the firmware root is generic; rename to e.g. `mediatek/mt6739/wifi_nvram.bin`
   with the platform-glue step if preferred (one macro, `WIFI_NVRAM_FW_NAME`).
10. Kept vendor behaviours worth a decision: BSS refcount leaks on connect; `cfg80211_rx_mgmt(..., GFP_KERNEL)` flags;
    BoW subqueue stop bug; unbounded `-EAGAIN` retry loop in `kalFirmwareImageMapping()`.

Open questions for you:
- Enable `CONFIG_NL80211_TESTMODE=y` for stock parity (testmode commands + AGPS events)? (recommend: no for plain Linux,
  only needed by the Android HAL/MTK tools; the code builds either way.)
- Compile out the Android-only vendor commands (table in (c)) and the two gscan commands that are absent from stock?
  (recommend: drop the two absent-from-stock ones at least.)
- Add `capable(CAP_NET_ADMIN)` to the SIOCDEVPRIVATE "DRIVER" command path and to the odd-numbered private wext
  commands, which include `SET_STRUCT_FOR_EM`, an unprivileged MCR/OID/sw-ctrl *write* path (see (i))? Also bound the
  MCR offset and sw-ctrl indexes, and fix or drop the P2P-wiphy vendor commands?
  (recommend: yes, as a separate, clearly marked hardening commit. The one-line bounds fixes are already in `7fe0c3778`.)
- MAC address source (DT/nvmem precedence) belongs to the platform-glue step.

Verified vs assumed: compile/link facts, symbol lists, kernel API semantics quoted from the 7.3.6 tree, stock-binary
decoding and struct offsets are verified. All run-time behaviour (firmware interaction, wext semantics, locking under
load, regulatory interplay) is inferred from code reading; nothing was executed.

---------------------------------------------------------------------------------------------------
---------------------------------------------------------------------------------------------------

# Part 2 — follow-up: hardening, NVRAM/MAC/firmware names, regulatory (commits 25–36)

Builds (same HEAD `8b7b183b7`), all from the `wlan/` directory only:

| configuration | log | errors | warnings |
|---|---|---|---|
| default (`ENG_MODE=n`, `ANDROID_VENDOR=n`, `NL80211_TESTMODE=n`), clean | `logs/wlan-final-build.log` | 0 | 44 (the same 44 as in (h); none from new code) |
| `ENG_MODE=y ANDROID_VENDOR=y` | `logs/wlan-build-options.log` | 0 | 44 (same set) |
| `NL80211_TESTMODE=y` with both options =y, then with both =n | `logs/wlan-build-testmode.log` | 0 | 44 / 44 |

The two new Kconfig symbols are not sourced by `drivers/misc/mediatek/Kconfig` yet, so the "=y" builds pass
`CONFIG_MTK_COMBO_WIFI_ENG_MODE=y CONFIG_MTK_COMBO_WIFI_ANDROID_VENDOR=y` on the make command line; gen2/Makefile maps
them to `-DCFG_WLAN_ENG_MODE=1` / `-DCFG_WLAN_ANDROID_VENDOR=1` (code uses only those macros, defaults 0 in
`gl_mainline_compat.h`). The Kconfig file itself was parsed and resolved with a scratch top-level Kconfig
(`KBUILD_KCONFIG`, O= under `tmp/wlan/kc`): both symbols appear, default n, depend on `MTK_COMBO_WIFI`.
The test configs were restored afterwards (`.config` identical to the saved one).

## (m) A. User-space and over-the-air entry points, and their gates

"core" = the 7.3.6 wext/nl80211 code before the driver is called.

*Refreshed for `fix-wlan` (Part 4):* every row that reaches the adapter (1, 2, 3, 5–10, 12, xmit) now also fails
during teardown and while Wi-Fi is off with −ENETDOWN / `WLAN_STATUS_ADAPTER_NOT_READY` (quiesce gate
`GLUE_QUIESCE_RETURN*`, `kalIsHalted()` in `kalIoctl()`, see (x) BLOCKER 6), and scan/connect/AP-start/off-channel
TX/data TX are refused with −EPERM / `WLAN_STATUS_NOT_ACCEPTED` while the regulatory domain is not confirmed in the
firmware (`glRegRefuse()`, see (x) regulatory).

| # | entry point | reaches | gate, default config | gate, options on |
|---|---|---|---|---|
| 1 | wext standard SET on wlan0 (`SIOCSIW*`: FREQ, MODE, AP, MLME, SCAN, ESSID, RATE, RTS, TXPOW, ENCODE, POWER, GENIE, AUTH, ENCODEEXT, PMKSA, PRIV="COUNTRY xx") | core → `rIwStdHandler` → `wext_std_ioctl()` → `wext_support_ioctl()` | core: CAP_NET_ADMIN (`wext_permission_check`, even numbers). `SIOCSIWPRIV` country → `regulatory_hint()` | same |
| 2 | wext standard GET on wlan0 (NAME, FREQ, MODE, AP, RATE, RTS, FRAG, TXPOW, POWER in `iwr`; RANGE, SCAN, ESSID, GENIE into the core's buffer; ENCODE returns no data) | `wext_std_ioctl()` / `wext_std_get_*()` | **none** (as every wext driver); `SIOCGIWENCODE` CAP_NET_ADMIN (core) | same |
| 3 | `SIOCGIWSTATS`, `/proc/net/wireless` | core → `wext_get_wireless_stats()` (wlan0); p2p0 has none (−EOPNOTSUPP) | none | same |
| 4 | `SIOCGIWPRIV` | core answers from `rIwPrivTable` / `rP2PIwPrivTable` | none (static table) | same |
| 5 | wext private on wlan0, `SIOCIWFIRSTPRIV+0..15` | core → **`wext_priv_gate()`** → `rIwPrivHandlerImpl` | **CAP_NET_ADMIN** (all numbers). Engineering OIDs → −EOPNOTSUPP; TDLS unit-test sub-commands ignored; `PRIV_CMD_P2P_MODE` −EOPNOTSUPP | CAP_NET_ADMIN; engineering OIDs allowed, bounded |
| 6 | wext standard on p2p0: `SIOCSIWAUTH`, `SIOCSIWENCODEEXT`, `SIOCSIWMLME` (SET), `SIOCGIWSCAN` (GET) | core → `rP2PIwStandardHandler` | SET: CAP_NET_ADMIN (core). GIWSCAN: none (P2P device list, never filled: latent) | same |
| 7 | wext private on p2p0 (`IOC_P2P_*` except SET_INT) | core → **`mtk_p2p_wext_priv_gate()`** | **CAP_NET_ADMIN** | same |
| 8 | `SIOCDEVPRIVATE+1` "driver" commands, wlan0 and p2p0 (MIRACAST, CH_ENV_GET, ADD_TS/DELETE_TS) | `.ndo_siocdevprivate` → **`wlanDoSiocDevPrivate()` / `p2pDoSiocDevPrivate()`** → `priv_support_driver_cmd()` | **CAP_NET_ADMIN**; MIRACAST fails before P2P is up | same |
| 9 | nl80211 standard commands (both wiphys' `cfg80211_ops`) | `mtk_cfg80211_*`, `mtk_p2p_cfg80211_*` | nl80211's own flags (set/connect/scan/AP/key ops: `GENL_UNS_ADMIN_PERM`; dumps/gets unprivileged as for every driver); *fix-wlan:* quiesce gate in every op except suspend/resume; regulatory gate in scan, sched_scan_start, connect, assoc, join_ibss, remain_on_channel, mgmt_tx and the P2P scan/connect/start_ap/ROC/mgmt_tx/join_ibss, TDLS mgmt | same |
| 10 | nl80211 vendor commands | `gl_vendor.c` | **not registered** | station wiphy only; CAP_NET_ADMIN; payload validated |
| 11 | nl80211 vendor events | `mtk_cfg80211_vendor_event_*` | **not registered**; emitters return −EOPNOTSUPP before cfg80211 | station wiphy |
| 12 | nl80211 testmode | `mtk_cfg80211_testmode_cmd`, `mtk_p2p_cfg80211_testmode_cmd` | **not compiled** (`CONFIG_NL80211_TESTMODE=n`) | if testmode is enabled: CAP_NET_ADMIN; sw_cmd → −EOPNOTSUPP without ENG_MODE |
| 13 | regulatory changes | cfg80211 → `mtk_reg_notifier()` | kernel-internal (see (q)); *fix-wlan:* a failed push latches "out of sync" (see (x)) | same |
| 14 | `/proc/net/wlan/{dbgLevel,TxDoneCfg,autoPerfCfg,country,wlanThermo,setCAM,cfg}`, `/proc/net/wlan0/met_{ctrl,port}` | `gl_proc.c`, `gl_kal.c` | **root:root 0600** | same |
| 15 | `/proc/net/wlan/cmdDebug` | `procCmdDebug()` | **root 0400** | same |
| 16 | `/dev/wmtWifi` (adaptor, static major 153) | `WIFI_write()`: power on/off, P2P/AP mode switch | devtmpfs default 0600 root; *fix-wlan:* waits for a pending chip reset interruptibly ≤ 30 s, then −EBUSY | same |
| 17 | `/dev/ampc0` (BoW PAL, major 226) | `gl_bow.c` | **not registered** | registered (note: 226 is DRM's major, registration fails when DRM is loaded) |
| 18 | `misc` device `AHB_SLAVE_HIF` | `ahb.c` | not registered (`CONF_HIF_DEV_MISC` = 0), platform driver instead | same |
| 19 | module parameter `allow_missing_nvram` | `platform.c` | 0444, load time only | same |
| 20 | firmware files (`mediatek/mt6739/…`) | `request_firmware()` / `firmware_request_nowarn()` | root-owned files; *fix-wlan:* `WIFI_RAM_CODE_6755` container validated before use (`wlanFwContainerCheck`) | same |
| 21 | frames from the network/LAN (after decryption): DHCP snooping, ARP monitor, TDLS 0x890d data frames, EAPOL | `nic_rx.c`, `que_mgt.c`, `tdls.c` | **always reachable** | same |
| 22 | frames from the air: mgmt (auth/assoc/beacon/probe), action (RM, WNM, WMM/TSPEC, QoS map, SA query, CSA, BA), P2P/WSC/WFD IEs | `mgmt/*.c`, `nic_rx.c` | **always reachable** | same |
| 23 | firmware events (semi-trusted) | `nic_rx.c`, `nic_cmd_event.c` | — | — |

**Unprivileged local user, default config:** rows 2, 3, 4, 6 (`SIOCGIWSCAN`) and nl80211 get/dump commands (row 9).
They return driver state into buffers sized by the core (or into `iwr` itself); the GET handlers were re-checked
(wext_std_get_range/scan/essid/genie/encode bound their output by the core's buffer, scan events by `pcEnd`; rates come
from a bitmap). Nothing else is reachable without CAP_NET_ADMIN or root.

**Engineering-mode operations** (`MTK_COMBO_WIFI_ENG_MODE`, `apfnEngModeOid` in `wlan_lib.c`):
MCR read/write, EEPROM/efuse read/write, NVRAM-record read/write, sw-ctrl read/write, RF test mode set/abort/auto
test (set and query), firmware memory dump; plus TDLS unit-test commands and `/dev/ampc0`. Refused at the OID dispatch
level by `wlanEngModeRefused()` in `kalIoctl()` (before queueing), `wlanSetInformation()`/`wlanQueryInformation()`
(where every OID runs) and the OID tunnels `priv_set_ndis()`/`priv_get_ndis()` (−EOPNOTSUPP). Errno seen by user
space: −EOPNOTSUPP on the OID tunnels and private sub-commands built on them (PRIV_CMD_ACCESS_MCR, SW_CTRL, TEST_MODE,
TEST_CMD, DUMP_MEM); paths that call `kalIoctl()` directly report their usual error for a failed OID (testmode sw_cmd:
−EFAULT-style failure) — the operation is refused in every case. Not classified as engineering (kept, CAP_NET_ADMIN):
TX-power back-off (`PRIV_CMD_SET_TX_POWER`, SAR use), chip-config (only used internally with fixed strings by
MIRACAST), FW log level, `/proc/net/wlan/cfg` (firmware config items; root).
With the option on: MCR host-path offsets limited to the mapped window — `glSetHifInfo()` maps
`ioremap(HIF_DRV_BASE=0x180F0000, HIF_DRV_LENGTH=0x5c)` (`hif/ahb/ahb.c`, `hif.h`), so offset+4 ≤ 0x5c (stock:
< 64 KiB); offsets ≥ 64 KiB are forwarded to the firmware (`CMD_ID_ACCESS_REG`, chip address space, firmware decides).
sw-ctrl: `0x10010003` index ≤ NETWORK_TYPE_INDEX_NUM; swcr category 0/1/test-PS indexes bounded by TC_NUM,
NUM_OF_PER_STA_TX_QUEUES, NUM_OF_PER_TYPE_TX_QUEUES, NETWORK_TYPE_INDEX_NUM; no NULL STA record dereference.
(`SWCTRL_QM_DBG_CNT` is under `QM_DEBUG_COUNTER` = 0, not compiled.)

**Local paths re-checked in the default configuration** (copy_from_user/copy_to_user/nla_data sites with a user length
or index): wlan0 private handlers (`_priv_set/get_int(s)`, `_priv_set/get_struct`, `_priv_set/get_string` — fixed in
`7fe0c3778`, now CAP-gated), `priv_support_driver_cmd()` (fixed length struct, 520 bytes, NUL-bounded), the p2p0
private handlers (bounded copies, CAP-gated), `wext_support_ioctl()` SET cases (CAP-gated; the GET cases with
copy_to_user are no longer reachable — those commands go to `wext_std_get_*()`), `wext_set_country()` (fixed 10 bytes),
`procCountryWrite`/`cfgWrite`/`procDbgLevelWrite`/`procTxDoneCfgWrite`/`procAutoPerfCfgWrite`/`procSetCamCfgWrite`/
`procfile_write`/MET writes (bounded to `aucProcBuf`/`aucCfgBuf`, root only), `WIFI_write` (11 bytes). Not reachable by
default: vendor handlers (validated when on), testmode, `/dev/ampc0` read/write (fixed in `7fe0c3778`).
Remaining low items from (i) that are still reachable with CAP_NET_ADMIN: `wext_set_encode_ext` key over-read,
`_priv_set_string` 4096-byte input without NUL, `CH_ENV_GET` slack overrun, `wmmDumpActiveTspecs` miscount, debug
`kalMemCmp` over-reads, `_priv_set_ints` latent negative index.

**Frames from the air / network** (audit subagent report, every fixed item re-read by me; commit `62a3b01cb`):

| fixed | where | issue |
|---|---|---|
| yes | `rlm.c` TSM request | Triggered-reporting sub-element copied with its own length (≤255) into a 6-byte field of a 128-byte `cnmMemAlloc()` block; walk started 12 bytes late |
| yes | `wmm.c` `wmmStartTsmMeasurement` | 4-bit TID indexes 8-entry tables |
| yes | `assoc.c` (AP/GO) | reassoc request with 4..9 body bytes → IE length wraps to ~64 KiB, heap over-read copied to user space (`cfg80211_new_sta` assoc IEs); also covers `rlmProcessAssocReq`/`mqmProcessAssocReq` (not reached on failure) |
| yes | `que_mgt.c` DHCP snooping | UDP length trusted, `udpLength-248` wraps: over-read past the frame, triggerable by any LAN host |
| yes | `rlm.c`/`ais_fsm.c` neighbor report | length wrap, no per-element bound |
| yes | `wmm.c` ADDTS-RSP / WMM DELTS | length wrap for short frames |
| yes | `scan.c` | beacon-report collection on short frames (stale bytes into an over-the-air report); 802.11k country IE `ucLength<3` |
| yes | `assoc.c` → `kalUpdateReAssocRspInfo` | resp IEs to cfg80211 included 24 bytes past the frame |
| yes | `que_mgt.c` BA | ADDBA/DELBA TID (4 bits) indexes 8-entry table (`qmAddRxBaEntry`/`qmDelRxBaEntry` now bound it) |
| yes | `rlm.c` beacon request | SSID sub-element length > 32 passed to firmware |
| yes | `rsn.c` PMF | category read from HIF header byte: unprotected robust actions accepted, public/HT actions dropped |
| yes | `nic_rx.c` PMF | **whole-chip reset (`GL_RESET_TRIGGER`, core dump) for every dropped unprotected mgmt frame**: one spoofed frame reset the chip. Now just dropped (deviation from stock, deliberate) |
| yes | `rlm.c` CSA | any channel number (0/200/255) applied to AIS BSS; now only complete elements with a legal channel |
| yes | `wnm.c` BTM | candidate buffer leaked per request |
| yes (`07e2c3c08`) | `qosmap.c` | QoS map freed in place while a reader could hold it: RCU publish + `kfree_rcu`; element bounded by the frame and validated (re-checked in Part 4: all current readers are in tx_thread, so the race needed a reader elsewhere) |
| no | `tdls.c` `MTKTdlsStaAdd` | one kzalloc per new source address of every P2P RX frame, never freed (memory/CPU DoS from a GO) |
| no | `tdls.c` `TdlsexRxFrameHandle` | StaRec allocated per TDLS setup source, never freed (StaRec table exhaustion); +~280-byte over-read (minor) |
| no | `que_mgt.c` `qmInsertNoNeedWaitPkt` | one vmalloc per ARP/ICMP/DHCP/DNS frame in a BA session, no cap, leaked on DELBA (vmalloc exhaustion) |
| no | `privacy.c` `secCheckClassError` | data from the AP being joined accepted before association |
| no | `scan.c` `scanAddToBssDesc` | spoofed beacon with the connected BSSID can recycle the connected BssDesc (stale `prTargetBssDesc`) |
| yes (`07e2c3c08`) | `que_mgt.c` `mqmProcessAssocRsp` | QoS map leak on repeated IEs (replacement frees the old map) |
| no | possible | BA window > 255 frames wraps `ucNumIndPacket` (skb leak); beacon-report entry per BSSID during an RM measurement (memory DoS); FT IE pointer into a returned RFB (latent) |
| — | firmware semi-trusted | PMKID event length `u2PacketLen-8` wrap; header-length check only for DATA; NoA count not clamped; `ucStaRecIdx` from the HIF header unchecked in one path |
| — | EAPOL / FragAttacks | `qmDetectRxInvalidEAPOL` reproduces stock exactly (drops HOST_WITH_FORWARD too, 0x88C7 not covered, keyed STAs still forwarded). No host-side port control (`secRxPortControlCheck` returns TRUE, AUTHORIZED flag ignored); defragmentation and A-MSDU handling are in firmware, so CVE-2020-24588/26146/26147/26145/26144 and the plaintext-on-keyed-link class depend on the firmware only |

The unfixed items are not one/two-line changes (allocation lifetime, locking, policy) and are listed for a later
decision; they are inherited from stock.

## (n) A. Other hardening changes

- `/proc/net/wlan/*`: final modes, all root:root (no `proc_set_user()` to 2000/1010 any more):
  `dbgLevel` 0600 (sets driver log levels), `TxDoneCfg` 0600, `autoPerfCfg` 0600 (CPU boost knobs), `country` 0600
  (write = regulatory hint), `wlanThermo` 0600, `setCAM` 0600 (power save), `cfg` 0600 (firmware config items;
  read queries firmware state), `cmdDebug` 0400 (TX resource and command queue internals). `/proc/net/wlan0/met_ctrl`,
  `met_port` 0600. No entry stays world-readable: every one is either writable or exposes internal state.
- TDLS test commands with `(void *)0x1`: `TDLS_CMD_TEST_PEER_ADD/PEER_UPDATE` removed (compiled out); the other
  `TDLS_CMD_TEST_*` unit-test commands need ENG_MODE.
- `PRIV_CMD_P2P_MODE` returns −EOPNOTSUPP (was a self-deadlock on RTNL); mode switching only via `/dev/wmtWifi`.
- MIRACAST driver command fails cleanly before P2P is launched.
- Character devices: `/dev/wmtWifi` is needed (power and mode switching) and stays; `/dev/ampc0` (Bluetooth 3.0+HS
  AMP PAL for Android's Bluetooth stack; not needed for STA/AP with nl80211) only with ENG_MODE.
- Vendor commands: the P2P wiphy registers none (fixes the `wiphy_priv` type confusion); the station handlers no
  longer pick the glue pointer by iftype. The two gscan commands absent from stock are under `CFG_SUPPORT_GSCN` (0).
- Dead legacy file access (commit `592561e80`), per hit:

  | hit | guard | status |
  |---|---|---|
  | `gl_kal.c` `kalFirmwareOpen/Close/Load/Size` + second `kalFirmwareImageMapping/Unmapping` (filp_open, set_fs(get_ds()), __vfs_read) | `#if !OPEN_FIRMWARE_BY_REQUEST` (macro hard-wired to 1) | **deleted** (set_fs/get_ds/__vfs_read do not exist in 7.3) |
  | `gl_init.c` `readMac()/hasFile()/khex2num()/khwaddr_aton()` and two callers (filp_open, __vfs_read) | `#if CFG_TC10_FEATURE` (0) | **deleted** (__vfs_read does not exist) |
  | `gl_kal.c` `kalFileOpen/Read/Write`, `kalWriteToFile`, `kalReadToFile` (filp_open, kernel_read/kernel_write) | `#if CFG_WLAN_ANDROID_DEBUG_IO` (0) | kept; compiles on 7.3 (verified with DEBUG_IO=1 in part 1) |
  | `platform.c` `nvram_write()` (filp_open, kernel_write) | `#if CFG_WLAN_ANDROID_DEBUG_IO` (0) | kept, as above |

  `grep filp_open|set_fs|get_fs|__vfs_read|__vfs_write|kernel_read|kernel_write` now only hits the two kept groups.

## (o) B. Firmware names, NVRAM policy, MAC address

**Names** (`WLAN_FW_NAME_PREFIX` = `"mediatek/mt6739/"` in `gl_mainline_compat.h`; every request passes the HIF
platform device `&HifAhbPDev->dev`, set by `glSetHifInfo()` before the first request):
`mediatek/mt6739/WIFI_RAM_CODE_6755` (prefix + `CFG_FW_FILENAME "_"` + `glGetChipInfo()`; name buffer 32→64 bytes),
`mediatek/mt6739/nvram/WIFI`, `mediatek/mt6739/wifi.cfg` and `mediatek/mt6739/wifi_fw.cfg` (optional, nowarn).
Matches the staged tree `out/firmware/lib/firmware/mediatek/mt6739/`.

**NVRAM record** (`platform.c`): accepted sizes 1024 (bare `WIFI_CFG_PARAM_STRUCT`, `BUILD_BUG_ON` checks the struct
size) and 1026 (device nvdata file); only the first 1024 bytes are served. Other sizes: error
`NVRAM record mediatek/mt6739/nvram/WIFI has N bytes, expected 1024 or 1026`. Missing or rejected record:
`glNvramStartAllowed()` (called in `wlanProbe()` right after `glLoadNvram()`) fails the Wi-Fi start with −ENOENT and
`no valid NVRAM record (expected /lib/firmware/mediatek/mt6739/nvram/WIFI, 1024 or 1026 bytes): Wi-Fi not started
(module parameter allow_missing_nvram=1 starts it with firmware defaults, for bring-up only)`. With
`allow_missing_nvram=1` (bool, 0444) the vendor behaviour is restored and a warning is printed on every start.
The staged default record has TX power valid (0xc4=1), 5 GHz enabled, country 0x0000, channel-list map 0.

**MAC address** — where the vendor code obtains and applies it:
- `wlanAdapterStart()` → `wlanQueryPermanentAddress()` (`common/wlan_lib.c:3148`, copy at :3213): firmware reports the
  efuse address (`aucPermanentAddress`, `aucMacAddress`); `fgIsEmbbededMacAddrValid` from NIC capability (:3308).
- `wlanUpdateNetworkAddress()` (`common/wlan_lib.c:2677`) asks `kalRetrieveNetworkAddress()` (`os/linux/gl_kal.c:2412`);
  if that fails it keeps the efuse address or (now) uses a random one; otherwise it sends the chosen address to the
  firmware with `CMD_ID_BASIC_CONFIG` (:2730).
- `nicCmdEventQueryAddress()` (`nic/nic_cmd_event.c:451`) takes the address the firmware echoes back (`rMyMacAddr`)
  and derives everything from it: `aucMacAddress`, `aucDeviceAddress`/`aucInterfaceAddress` (byte 0 ^ locally
  administered bit, P2P/BoW BSS own address), AIS BSS own address; `kalUpdateMACAddress()` (:505 →
  `gl_kal.c:310`) updates wlan0's `dev_addr`.
- `wlanProbe()` (`os/linux/gl_init.c:3053-3063`) queries the current address (`wlanoidQueryCurrentAddr`) and sets
  wlan0 `dev_addr` and `perm_addr`; `glRegisterP2P()` (`os/linux/gl_p2p.c:930`) gives p2p0/ap0 `rMyMacAddr` with the
  locally administered bit flipped; the BoW netdev (`gl_bow.c:957`) uses `aucDeviceAddress`.
So wlan0, p2p0/ap0 and BoW all derive from the one address the firmware was given, as on stock, and the address
cfg80211 sees (wdev/netdev address of wlan0) is the one sent to the firmware.

Precedence as implemented (`kalRetrieveNetworkAddress()` / `wlanUpdateNetworkAddress()`):
(1) `of_get_mac_address()` on the HIF platform device's `mediatek,wifi` node (mac-address, local-mac-address, nvmem
cell "mac-address"); the address is also stored in `rRegInfo.aucMacAddr` so the vendor's NVRAM sanity check
("NVRAM WARNING" pseudo-BSS) sees it; (2) NVRAM bytes 4..9 if `is_valid_ether_addr()` (stock: any non-zero);
(3) efuse (unchanged); (4) `eth_random_addr()` + warning. The 00:08:22 + uptime fallback is gone. The source is logged
at INFO ("MAC address from the device tree"/"…NVRAM"), never the address.
Own MAC / NVRAM contents in default-level logs: the probe "MAC address:" line and the NVRAM-read OID trace moved to
TRACE, the scan-done INFO line no longer prints the address. Remaining INFO/WARN lines print peer addresses
(AP/clients), the NVRAM 5G flags and country code (configuration, not contents), and the eng-only `dumpBss`.

## (p) C. Regulatory — analysis (stock behaviour, file:line in `wifi-import`)

- Wiphys: `prWiphy->regulatory_flags = REGULATORY_CUSTOM_REG` (station `os/linux/gl_init.c:1135`, P2P
  `os/linux/gl_p2p.c:710`), no `wiphy_apply_custom_regulatory()`, no `reg_notifier`, no `regulatory_hint()`.
  Both wiphys share `mtk_2ghz_channels` (ch 1–14, flags 0, max_power 30) and `mtk_5ghz_channels` (34–216, flags 0).
- cfg80211 7.3.6 (`net/wireless/reg.c`): `ignore_reg_update()` skips `NL80211_REGDOM_SET_BY_CORE` for
  `REGULATORY_CUSTOM_REG` wiphys, so the world domain is never applied to them; user (`iw reg set`), driver and
  country-IE hints are applied (`handle_channel()` starts from `orig_flags`). The wiphy is not self-managed.
- Driver/firmware for country 0: `wlanAdapterStart()` takes the country from NVRAM (`common/wlan_lib.c`, step 5:
  0x0000), `rlmDomainGetDomainInfo()` (`mgmt/rlm_domain.c:764`) finds no group for 0 → default index 20
  (`REG_DOMAIN_DEF_IDX`, the `#else` entry since `CONFIG_MTK_TC1_FEATURE` is unset): **2.4 GHz 1–13, 5 GHz 36–48,
  52–64 (DFS), 100–144 (DFS), 149–165**. `rlmDomainSendDomainInfoCmd()` sends it (no DFS flag on the wire), the passive
  table for country 0 is the empty default (`arSupportedRegDomains_Passive[0]`), so the firmware scans **actively**
  everywhere. TX power: NVRAM table (valid) + band-edge values; the per-country power-limit table
  (`CFG_SUPPORT_PWR_LIMIT_COUNTRY`) has no entry for 0.
- `wlanUpdateChannelTable()` (`os/linux/gl_init.c:1701`) then rewrote `flags` and `orig_flags` of the shared tables:
  everything disabled, then the 30 channels above enabled, **no NO_IR, no RADAR**.
- Result on stock with the staged NVRAM: cfg80211 advertised 1–13 and 36–165 without restrictions (hostapd could start
  an AP on ch 12/13 or on DFS channels without radar detection), the firmware probed actively on all of them, and
  `iw reg set` only changed cfg80211's view (no notifier), with `wlanUpdateChannelTable()` able to re-enable channels
  the core had disabled on the next driver country change.

## (q) C. Regulatory — implemented (commit `c86146ac8`, plus `8b7b183b7`)

- No `REGULATORY_CUSTOM_REG` on either wiphy (`gl_init.c:1243`, `gl_p2p.c:743`): the core's current domain applies
  (world at boot, then user/driver/country-IE hints; beacon hints as usual). The P2P wiphy has its own channel
  tables (`glP2pInitChannelTables()`, `gl_init.c:229`): `wiphy_register()` copies `flags` to `orig_flags`, so with
  shared tables the P2P wiphy (registered second) would have frozen the station wiphy's already regulated flags.
- `wlanUpdateChannelTable()` no longer touches cfg80211's flags (`gl_init.c:1813`; stock body kept under `#if 0`).
- Firmware plan from the station wiphy's flags (`glRegBuildDomains()`, `gl_init.c:1957`): allowed = not DISABLED;
  passive = allowed with NO_IR or RADAR; run-length encoded (2.4 GHz step 1, ch 14 separate; 5 GHz step 4; runs
  split by RADAR, which sets `fgDfs`) into `DOMAIN_INFO_ENTRY` (≤ `MAX_SUBBAND_NUM` = 6 runs each; excess runs dropped
  with a one-time warning, i.e. the plan can only shrink). By my count from typical regdb rules (not run) world,
  EU, US and JP need 5 runs, CA 6 (120–128 excluded).
  `rlm_domain.c` uses it when `REG_INFO_T.fgDomainFromCfg80211` is set (channel domain :791, passive domain :1069).
- Country code: the core's alpha2 (A–Z only; "00", "97"–"99" → 0) selects the vendor TX power limit table.
- Pushed (a) at adapter start (`glRegApplyCfg80211Domain()` from `wlanAdapterStart()` step 6, `wlan_lib.c:3920`, so
  the firmware never receives the permissive default), (b) again when the card is ready (`glRegSync()`, takes RTNL,
  `gl_init.c:3079`), (c) on every change (`mtk_reg_notifier()`, `gl_init.c:2018`, called by cfg80211 under RTNL after
  it updated the flags; it calls the new OID `wlanoidSetRegDomain()` via `kalIoctl()`; skipped while Wi-Fi is off
  or halted, the next start picks the domain up).
- All driver-side country setters go through the core now: `/proc/net/wlan/country`, wext `SIOCSIWPRIV "COUNTRY xx"`,
  the Android `set_country_code` vendor command → `regulatory_hint()`; the NVRAM (or `wifi.cfg` `country=`) country,
  if it is a real alpha2, is offered as `regulatory_hint()` at start. The staged NVRAM (0x0000) offers nothing, so the
  device stays on the world domain until user space sets one.
- Never more than the core: the cfg80211 flags are the core's; the firmware plan is a subset of them (passive where
  the core says NO_IR/radar); AP/GO start is validated by cfg80211 (`cfg80211_reg_can_beacon`), and the wiphy has no
  radar-detection capability (no `radar_detect_widths` in its interface combinations), so cfg80211 refuses beaconing
  on DFS channels.
- Not derived from cfg80211 (limitations): TX power — the firmware uses the NVRAM table, band-edge limits and the
  vendor per-country limit table, not the regulatory EIRP (`chan->max_reg_power`); beacon hints that lift NO_IR do not
  call the notifier, so the firmware stays passive there (more restrictive). [I] The firmware's interpretation of the
  domain and passive-scan commands is inferred from the driver code (vendor naming and the stock tables), not tested.
- How to set the country: `iw reg set XX` (or the distribution's `/etc/conf.d/wireless-regdom` / CRDA equivalent);
  check with `iw reg get` and `cat /proc/net/wlan/country` (root).

## (r) D. Smaller items, Kconfig, integration

- Compat shims stay local to gen2. EMI MPU region 21: one-time **pr_info** stating the assumption (not programmed; the
  boot chain leaves the range open, `phase1/02-soc-dependencies.md` §3); `spm_resource_req()` and
  `mt_ppm_sysboost_freq()` are silent no-ops. With patches 0184-0195, when `emi_mpu` is 1 or 2, the shim sets region 21
  at the wmt probe and this call verifies it through the shim export (WIFI_PORT_NOTES §3.8).
- Wext table reachability (stock `CONFIG_CFG80211_WEXT` was **not set**, `kernel7/phase1/stock_kernel.config:1082`;
  ours is `=y`):

  | interface | stock 4.4 | port 7.3.6 |
  |---|---|---|
  | wlan0 standard | `dev->wireless_handlers = &wext_handler_def` with 0 standard handlers → every standard ioctl fell back to `ndo_do_ioctl` = `wlanDoIOCTL()` → `wext_support_ioctl()` | same table plus `rIwStdHandler`, listing exactly the commands `wext_support_ioctl()` handles; same functions reached |
  | wlan0 private | `wext_handler_def` private table (core path) | same table, every slot through `wext_priv_gate()` |
  | p2p0 standard | no `wireless_handlers` (commented out), no `wiphy->wext` (CFG80211_WEXT off) → `p2pDoIOCTL()`: ENCODEEXT, MLME, GIWPRIV, GIWSCAN, SIWAUTH (GIWSTATS with RSSI_QUERY, off) | `mtk_p2p_wext_handler_def` with exactly those (SIOCSIWESSID/POWER/GIWPOWER/TXPOW removed from the table) |
  | p2p0 private | `p2pDoIOCTL()`: IOC_P2P_* except SET_INT, extra = `&iwr->u` | same set through `mtk_p2p_wext_priv_gate()`; extra is the core's copy (the handlers cast it to their structs, i.e. this is the path they were written for) |

  With `CONFIG_CFG80211_WEXT=y`, 7.3.6 `get_handler()` takes `dev->wireless_handlers` over `wiphy->wext` for every
  ioctl, so cfg80211's own wext compatibility handlers are never used on wlan0 or p2p0 (the station wiphy's
  `wiphy->wext` also points to `wext_handler_def`). `SIOCGIWSTATS` and `SIOCGIWPRIV` are answered by the core from the
  driver's `get_wireless_stats`/private tables. Standard wext on wlan0 therefore behaves as on stock.
- Kconfig: new `drivers/misc/mediatek/connectivity/wlan/Kconfig`; integration adds one line to
  `drivers/misc/mediatek/Kconfig`, after `config MTK_COMBO_WIFI` (inside its menu):

  ```
  source "drivers/misc/mediatek/connectivity/wlan/Kconfig"
  ```

  Config fragment:

  ```
  CONFIG_MTK_COMBO_WIFI=m
  # CONFIG_MTK_COMBO_WIFI_ENG_MODE is not set
  # CONFIG_MTK_COMBO_WIFI_ANDROID_VENDOR is not set
  # CONFIG_NL80211_TESTMODE is not set
  ```
- Undefined symbols (default config): gen2 **198** (was 195): new `regulatory_hint`, `of_get_mac_address`,
  `rtnl_lock`, `rtnl_unlock`, `param_ops_bool`, `_ctype`; gone `__cfg80211_alloc_event_skb`,
  `__cfg80211_send_event_skb` (vendor events off), `proc_set_user`. All kernel ones are in Module.symvers; the WMT/adaptor
  set is unchanged; unresolved: none. Adaptor: unchanged (23).
- nm vs stock (default config): 1710 functions (stock 1681, part 1: 1716). Gone since part 1:
  `mtk_cfg80211_vendor_set_hotlist`/`_set_significant_change` (now gscan-only, as stock), the TDLS test functions
  `TdlsCmdTest*`/`TdlsTest*` (PEER_ADD/UPDATE removed; the rest is dead without ENG_MODE and dropped by the compiler —
  stock had them). New: `wext_priv_gate`, `mtk_p2p_wext_priv_gate`, `wlanIsEngModeOid`, `wlanEngModeRefused`,
  `glNvramStartAllowed`, `glRegAddRuns`, `glRegBuildDomains`, `glRegApplyCfg80211Domain`, `glRegSync`,
  `mtk_reg_notifier`, `glP2pInitChannelTables`, `wlanoidSetRegDomain`. Still in stock only: customer_specific_tag (6),
  testmode (16, config), `kalFile*` (4, DEBUG_IO), renamed frame_register (2), `p2pDoIOCTL` (inlined), TDLS test (as above).

## (s) Most likely to be wrong at run time (refreshed)

1. **gConEmiPhyBase / CONSYS memory** from the WMT shim; region 21 not programmed (assumption stated at run time;
   programmed at the wmt probe with patches 0184-0195 when `emi_mpu` is 1 or 2, WIFI_PORT_NOTES §3.8).
2. **NVRAM required**: a missing or wrongly sized `mediatek/mt6739/nvram/WIFI` now stops Wi-Fi (intended); bring-up
   needs the staged file or `allow_missing_nvram=1`.
3. **Regulatory**: the device starts on the world domain (staged NVRAM country 0): 2.4 GHz 12–13 and all of 5 GHz
   passive/no-IR until `iw reg set XX`. The firmware's handling of the derived domain/passive commands is inferred.
   A domain needing more than 6 ranges loses its highest ranges.
4. **MAC address**: without DT `mac-address`/nvmem and with the zeroed staged NVRAM, the efuse address is used if
   valid, else a random one per start; the "NVRAM WARNING" pseudo-BSS appears in scans when efuse is invalid and no
   DT address exists (vendor behaviour).
5. wext standard handlers on wlan0 and the p2p0 table (new dispatch, semantics read from code only).
6. cfg80211 BSS lookup at connect, P2P ROC/mgmt_tx holding the wiphy lock up to 2 s, `rmmod` with Wi-Fi up, IRQ flags
   cell, wakeup sources — unchanged from (l).
7. PMF: the chip-reset-on-unprotected-frame removal and the category fix change behaviour on PMF links (intended).
8. Remote DoS classes still open (see (m)): TDLS/BA allocation growth, pre-association data acceptance (the QoS-map
   race is fixed in Part 4).
9. *(Part 4)* PDMA bounce buffer: one extra 89 600-byte (order-5) allocation at module load and a memcpy per
   transfer; an AP-DMA channel that never stops is quarantined (Wi-Fi off until a re-init proves it idle).
10. *(Part 4)* Regulatory gate: if the firmware path drops domain commands without a bus error the gate cannot see
   it; conversely any transient push failure stops scan/connect/AP/TX until the next regulatory change or Wi-Fi
   restart (by design).

---------------------------------------------------------------------------------------------------
---------------------------------------------------------------------------------------------------

# Part 3 — integration with the WMT branch (commits 34–40 on top of `wifi-wmt`)

## (t) Rebase

`wifi-wlan` was rebuilt non-interactively: detached HEAD at `wifi-wmt` (`bb93d6206`), cherry-pick of the 33 real
commits in their original order, `git checkout -B wifi-wlan`. Dropped: `8acfeea47` (connectivity/Makefile, identical
to `wifi-wmt`'s first commit `13e4cb1c8`) and both TEMP(wmt-header) commits `fefe7b931`, `33a3c552d`. No conflicts
(`wifi-wmt` does not touch `wlan/`). Old tip `8b7b183b7`. `git merge-base --is-ancestor wifi-wmt wifi-wlan` holds;
`git diff --name-only wifi-wmt..wifi-wlan` = `wlan/**` + the one-line `drivers/misc/mediatek/Kconfig` change.

SHA map, old → new (numbering of (a) without the three dropped commits):
585d4e006→782267dba, e13958db2→0b9890576, cbd1fb0f5→0c0e86785, a3c05b617→cef79d9bd, 5762bd72b→d317522a3,
3ddadf4dc→cf4416c85, bd0cf28f9→04a3fc464, e3fedb65c→d91fcab43, 1dab2fdee→dd80a297e, 4961da07e→e287d9303,
da428c86a→ebdbe46c5, afe1c34e2→cab23e64f, e8f017066→490f5adf5, 56973b035→877413e92, 0a36164f9→1e4d5e0aa,
4d474ac22→93703f951, 0bc2f0c10→b4e189bd8, 55fe47eb8→67f90afb0, b3b3040e8→977021035, ac24bc605→fca994493,
7fe0c3778→434603a0b, b9a9957a9→98da0e129, 190d825b5→05f15d623, be0665f05→7b59533f8, 71f873a9e→f85a54581,
e356f84d5→917b187a0, 18d10fe11→562720c42, 144a76aef→1d0b310e6, c86146ac8→b2411cd37, 62a3b01cb→9db5a06bd,
592561e80→ed0dcd14d, 91d482b80→e73869848, 8b7b183b7→cbfe73965.

New commits (integration step):
| # | commit | what |
|---|---|---|
| 34 | `e72733c94` | `drivers/misc/mediatek/Kconfig`: `source "drivers/misc/mediatek/connectivity/wlan/Kconfig"` (one line) |
| 35 | `26502876d` | both wlan Makefiles: `-I drivers/misc/mediatek/include`, `-I drivers/misc/mediatek/connectivity/common` (replaces the TEMP headers) |
| 36 | `3b6c829f0` | HIF probe: vcn33_wifi vote result honoured, vote released after a failed probe, probe refused unless STP is up |
| 37 | `259ad2313` | adaptor: no `/dev/wmtWifi` without an enabled `mediatek,mt6739-consys` node; `sema_init()` before the device appears |
| 38 | `bebdeddfa` | adaptor: `MODULE_DESCRIPTION` (the only modpost warning of the first full build) |
| 39 | `b903f5bd2` | gen2: module reference while Wi-Fi is up (no rmmod with Wi-Fi up); `initWlan()` failure removes the wiphys and procfs root |
| 40 | `e645687b7` | gen2: reset works flushed/cancelled at module unload |

**No `integration:` commit was needed on the WMT/shim side.**

## (u) What changed to fit the real WMT side

- Headers: only the two include paths. gen2 still does not include `mtk_wcn_mainline.h` (nor
  `connectivity_build_in_adapter.h`; only the unbuilt mt6755/mt6763 plat files do), so its local static-inline shims in
  `gl_mainline_compat.h` (`spm_resource_req`, `mt_ppm_sysboost_freq`, `emi_mpu_set_region_protection` with the
  region-21 pr_info (an extern prototype of the shim export with patches 0184-0195), `connectivity_export_show_stack`, `connectivity_export_tracing_record_cmdline`, aee/wakelock/fb
  shims) never meet the shim module's exported definitions of the same names: no symbol is defined twice (static
  inline creates none), the signatures are identical to the shim's prototypes anyway, and `SPM_RESOURCE_*` values
  agree. None conflicts, so none was removed. `gConEmiPhyBase` is imported with the shim's type (`phys_addr_t`);
  `gConEmiSize` is not used by wlan.
- Imported WMT functions re-checked against the real definitions (wlan prototype vs WMT):
  `mtk_wcn_consys_hw_wifi_paldo_ctrl` INT32(UINT32) = INT32(UINT32), **now a vote that can fail** → handled (commit 36);
  `mtk_wcn_wmt_wlan_reg` INT32, can now run the probe (gWifiProbed) → result logged; `mtk_wcn_wmt_msgcb_reg/unreg`,
  `mtk_wcn_wmt_assert_timeout`, `mtk_wcn_set_connsys_power_off_flag`, `mtk_wcn_wmt_set_wifi_ver` unchanged;
  `wmt_lib_get_fwinfor_from_emi` PUINT8 vs UINT8* (same ABI); `mtk_wcn_stp_coredump_start_get` declared BOOLEAN by
  gen2 vs INT32 in WMT (vendor mismatch, as stock; only compared with 0); adaptor `mtk_wcn_wmt_func_on/off`
  MTK_WCN_BOOL (int) unchanged. New import: `mtk_wcn_stp_is_ready` (exported by wmt_drv).
- Config: `config/wifi-wlan.fragment` (ENG_MODE, ANDROID_VENDOR, NL80211_TESTMODE not set, commented). The combined
  `.config` = the WMT worker's `out/build-wmt/.config` plus `MTK_COMBO_WIFI=m` (and the `WIRELESS_EXT`/`WEXT_PRIV` it
  selects); the two wlan symbols now come from the sourced `wlan/Kconfig`.

## (v) Combined build

`logs/combined-build.log`: `make -C $KSRC O=$KOUT -j6 zImage dtbs modules`, objects under drivers/misc/mediatek
deleted first, HEAD `e645687b7`: **exit 0, 0 errors, 130 warnings, modpost clean** (no WARNING/ERROR line;
`KBUILD_MODPOST_WARN` unset, so every undefined symbol of the five modules is resolved). The first full build of
this tree/config (at `259ad2313`, every kernel object compiled, zImage and the three Solis DTBs
`mt6739-skyroam-solis-lite{,-stage2,-wifi}.dtb` built) was also exit 0 / 0 errors / 130 warnings; its only modpost
line was the adaptor's missing `MODULE_DESCRIPTION`, fixed in `bebdeddfa`.

Warnings: the 130 are, as a multiset of (file, message) with line numbers removed, **exactly** the union of the WMT
branch's 86 (`logs/wmt-final-build.log`) and this branch's 44 (part 2): no warning added or lost by the combination
or by commits 34–40. (Several are reported at `include/linux/printk.h:511` / `workqueue.h:803` but come from
drivers/misc/mediatek sources.)

Module dependency chain (`.modinfo depends=`):
```
mtk_wcn_mainline: (none)
btif:             mtk_wcn_mainline
wmt_drv:          btif, mtk_wcn_mainline, zlib_deflate
wmt_chrdev_wifi:  wmt_drv
wlan_drv_gen2:    wmt_drv, wmt_chrdev_wifi, mtk_wcn_mainline
```
As expected: wlan_drv_gen2 takes `gConEmiPhyBase` from the shim, the WMT API from wmt_drv and the p2p-mode/reset
hooks from the adaptor; `modprobe wlan_drv_gen2` loads the whole stack in a valid order.

`logs/combined-build-all-options.log`: all five switches on (`MTK_COMBO_LEGACY_UAPI`, `MTK_COMBO_DEBUG_PROC`,
`MTK_COMBO_WIFI_ENG_MODE`, `MTK_COMBO_WIFI_ANDROID_VENDOR`, `NL80211_TESTMODE`), O= `tmp/wlan/build-allopt` (a copy of
the default build dir, then scripts/config + olddefconfig; Kbuild rebuilt every object depending on the changed
symbols, incl. cfg80211 and vmlinux): **exit 0, 0 errors, modpost clean**; the 69 warnings of the rebuilt objects are
all in the default set (none new). `out/build-wlan` stays in the default configuration.

## (w) End-to-end paths (read from the code; nothing run)

Paths: A = `wlan/adaptor/wmt_chrdev_wifi.c`, H = `wlan/gen2/os/linux/hif/ahb/ahb.c`, I = `wlan/gen2/os/linux/gl_init.c`,
WE = `wmt/common_main/core/wmt_exp.c`, WC = `.../core/wmt_core.c`, WF = `.../core/wmt_func.c`,
WL = `.../core/wmt_lib.c`, WT = `.../core/wmt_ctrl.c`, CH = `.../platform/mtk_wcn_consys_hw.c`, S = `.../core/wmt_ic_soc.c`.

*Refreshed for `fix-wlan` (Part 4): A/H/I/K line numbers are at `d7cc713d4` (K = `wlan/gen2/os/linux/gl_kal.c`,
R = `wlan/gen2/os/linux/gl_rst.c`, P = `wlan/gen2/os/linux/hif/ahb/mt6739/ahb_pdma.c`); the WMT references
(WE/WC/WF/WL/WT/CH/S) are unchanged at `0edc2e997` and may move with `fix-wmt`.*

**`printf 1 > /dev/wmtWifi`**
| step | file:line | can fail | user sees |
|---|---|---|---|
| `WIFI_write` → `wifi_lock_idle()`: `wifi_mtx` (interruptible), and only while no chip reset is pending | A:386 → A:178 | reset pending > 30 s; signal | -EBUSY ("chip reset still in progress after 30000 ms ..."); -ERESTARTSYS |
| already on? | A:435 | — | returns count |
| `mtk_wcn_wmt_func_on(WIFI)` → `mtk_wcn_wmt_func_ctrl` queues the op for mtk_wmtd and waits ≤ MAX_FUNC_ON_TIME (~18.5 s) | A:441 → WE:157 → WE:85 | no free op / timeout / WMT not initialised (prevented: adaptor refuses to load without the consys node) | "WMT turn on WIFI fail!", -EIO |
| `opfunc_func_on` → `opfunc_pwr_on` (chip off) | WC:1159 → WC:1051 | | |
| `WMT_CTRL_HW_PWR_ON` → `wmt_ctrl_hw_pwr_on` → consys power-on (`mtk_wcn_consys_hw_pwr_on` → `reg_ctrl(1)`): rails, CONN domain, chip ID 0x0699, reset release; any failure is undone (WMT port). **Before this step, the read-only 26 MHz buffer checks of bringup-sequence.md §0a.** | WC:1073 → WT:355 → CH:702 → CH:423 | regulator/PMIC/domain/chip-ID failure → `WMT_CTRL_HW_PWR_ON fail` (note: the vendor retry condition `retry-- == 0` never retries) | -EIO; rails and domain off again |
| `wmt_core_stp_init` (BTIF open, STP), then `mtk_wcn_soc_sw_init`: patch search + download, calibration with its own WIFI_PALDO vote | WC:695, S:1036 (patch :1147/:1177, PALDO :1290/:1306) | STP/patch failure → `opfunc_pwr_off` and retry once, then -2 | -EIO, chip off |
| `wmt_func_wifi_on` → `mtk_wcn_wlan_probe` = `HifAhbProbe` | WF:677 → H:1281 | no wlan driver registered → `gWifiProbed = 1`, -2 | -EIO; chip powered off |
| `HifAhbProbe`: STP-ready check, **module reference (`try_module_get`, refused while the module is going)**, vcn33_wifi vote | H:1295, H:1309, H:1343 | module unloading; vote fails | "HifAhbProbe: wlan module is unloading ..."; -EIO, nothing left enabled by wlan |
| `wlanProbe`: `glBusInit`, `wlanNetCreate` → **`glSetHifInfo` (ioremaps, "wifi-dma" clock once per binding, `HifPdmaInit`: AP-DMA ioremap, 32-bit mask, bounce buffer, channel proven idle, then DMA enabled)**, IRQ | I:2984, I:2994 → I:2346 → H:340 → P:270, I:3008 | any HIF/PDMA prerequisite (now an error, was ignored) | "[WiFi/HIF] ... Wi-Fi start refused" / "PDMA: ... Wi-Fi start refused", "wlanProbe: wlanNetCreate failed (HIF/PDMA setup or memory, see above)"; `HifAhbProbe` releases vote and module reference |
| `wifi.cfg` (optional), `glLoadNvram` + `glNvramStartAllowed` | I:3040, I:3085/3087 | missing/invalid NVRAM → -ENOENT | "no valid NVRAM record (...)" |
| firmware: `kalFirmwareImageMapping` (request_firmware + **`wlanFwContainerCheck`**), `wlanAdapterStart` (check again, FW download over the PDMA bounce buffer, efuse address, MAC selection, `glRegApplyCfg80211Domain`) | I:3103 → K:133/K:195, I:3109; wlan_lib.c:400 | malformed/truncated container (nothing sent); download/ready timeout; PDMA timeout/quarantine | "FW mediatek/mt6739/WIFI_RAM_CODE_6755: <reason>", "... invalid Wi-Fi RAM code, Wi-Fi start refused"; CPUPCR/HIF dump |
| tx_thread (**IS_ERR-checked**), `kalSetHalted(FALSE)` (entries open), ready flag, MAC to wlan0, **`glRegSync` (under rtnl; outcome sets the regulatory gate)**, NVRAM country hint | I:3163, I:3184, I:3236, I:3248, I:3249 | thread creation; push failure | "wlanProbe: cannot start tx_thread"; "regulatory domain XX NOT applied to the firmware ..." (Wi-Fi stays up, gated) |
| `wlanNetRegister` (wlan0), procfs, FW-cfg proc, P2P sub-module, `register_set_p2p_mode_handler` | I:3319, I:3331, I:3366, I:3368 | registration/proc failure → quiesce, drain, stop thread, adapter stop, unregister (new unwind) | "Cannot register the net_device ..." / "init procfs failed" / "fw cfg proc failed" |
| success: WMT sets WIFI FUNC_ON; adaptor `powered = 1` | WC:1261, A:444 | | "WMT turn on WIFI success!", wlan0 exists |

Wiphys (`phy` station + P2P) are registered at module load (`initWlan`: `createWirelessDevice` I:3743,
`glP2pCreateWirelessDevice` I:3745, reset callback `glResetInit` I:3762 → R:97), not at power-on.

**`printf 0`**: `WIFI_write` (A:399) → `pf_set_p2p_mode(off)` (A:415, `set_p2p_mode_handler` I:2697: kalIoctl +
`p2pNetUnregister`, RTNL) → `mtk_wcn_wmt_func_off` (A:426 → WE:140) → `opfunc_func_off` (WC:1304) →
`wmt_func_wifi_off` (WF:712) → `HifAhbRemove` (H:1394) → `wlanRemove` (I:3516): IRQ freed, **quiesce flag
(I:3606), `glQuiesceEntries` (I:3623), halt lock with real ownership (`kalHaltLockDrain` I:3625 → K:4288), tx_thread
stopped (`glStopMainThread` I:3646)**, `glResetHif` (clock on, idle proof), `wlanAdapterStop` (I:3684), unlock
(I:3698, owned), wlan0 unregistered (I:3701), destroyed (I:3704); then the vote and the module reference are dropped
(H:1433) → WMT powers the chip off if no other function is on (`opfunc_pwr_off` WC:1116). Failure: func_off FALSE →
"WMT turn off WIFI fail!", -EIO, `powered` stays 1.

**`printf A`**: if off, the `1` path first (A:452); then wait up to 10 × 300 ms for wlan0 (A:467/472), leave STA/P2P
mode if set, `pf_set_p2p_mode(enable=1, mode=1)` (A:509) → `set_p2p_mode_handler` → `wlanoidSetP2pMode` (kalIoctl)
+ `p2pNetRegister` → `ap0` on the P2P wiphy. Failure: "Set wlan mode fail", -EIO, Wi-Fi stays on in the previous
mode. `hostapd` start is refused (-EPERM) while the regulatory gate is closed.

**Whole-chip reset while Wi-Fi is up** (firmware assert, `glResetTrigger` → `mtk_wcn_wmt_assert_timeout`, PDMA
fault, or STP error): `wmt_lib_cmb_rst` (WL:1752) sets `WMT_STAT_RST_ON`, disables STP (:1786), sends RESET_START
(:1789) → `glResetCallback` (R:165) → `fgIsResetting` (HIF I/O now fails fast) + `wifi_reset_start` (A:203:
`wifi_mtx` taken briefly, state RESETTING, p2p/ap off, mutex released), wakes the blocked op (:1795), runs
`wmt_lib_hw_rst` (→ `opfunc_hw_rst` WC:1941 → Wi-Fi func_off → `HifAhbRemove` → `wlanRemove` as above, :2000–2012,
then the CONSYS power cycle) and `wmt_lib_sw_rst`, up to 10 retries, then RESET_END or END_FAIL (:1829) →
`glResetQueueWork(rst_work)` (R:191/200, refused after `glResetUninit`) → `wifi_reset_end` (A:250 via R:229): on
success `func_on(WIFI)` again (full `1` path) and the previous AP/STA mode restored; on END_FAIL, or if the restart
fails, `powered = 0` with "Wi-Fi is off after ...; write 1 to turn it on again"; state back to IDLE, writers woken.
Writers arriving meanwhile wait ≤ 30 s, then -EBUSY.

**(a) DT without an enabled consys node**: wmt_drv's init returns 0 without initialising WMT (wmt_detect.c:453);
`wmt_chrdev_wifi` refuses to load (-ENODEV, "no enabled mediatek,mt6739-consys node: /dev/wmtWifi not created"), so
no device node exists, and `wlan_drv_gen2` cannot load (it imports from the adaptor). Module-order case "write `1`
before wlan_drv_gen2 is loaded": func_on fails (-EIO), chip powered off; a later load of wlan_drv_gen2 makes WMT call
the probe directly (`gWifiProbed`, WE:516) — refused by the STP-ready check instead of touching the power-gated block;
write `1` again.
**(b) gConEmiPhyBase/gConEmiSize**: set in the consys probe (shim, from `memory-region`) during `wmt_drv` init; wlan
reads `gConEmiPhyBase` only in `HifPdmaInit` (P:270; log + EMI MPU pr_info; region 21 verified through the shim with
patches 0184-0195 when `emi_mpu` is 1 or 2) during `wlanProbe`, after a successful
CONSYS power-on. Ordering holds (unchanged).
**(c) Unload**: dependency order is enforced by modprobe/rmmod (wlan_drv_gen2 → wmt_chrdev_wifi → wmt_drv → btif →
mtk_wcn_mainline). With Wi-Fi up, `rmmod wlan_drv_gen2` fails "in use"; a func-on racing rmmod is refused by
`try_module_get`. With Wi-Fi off, `exitWlan()` → `glResetUninit()` (I:3791 → R:122: unregister the WMT callback
[contract], block re-arming, cancel both works, `wifi_reset_abort()` ends a pending reset as failed), destroys both
wiphys, `glUnregisterBus` (I:3796) → platform remove → `mtk_wcn_wmt_wlan_unreg`, `HifPdmaRelease` (bounce buffer
freed unless quarantined). `WIFI_exit` also calls `wifi_reset_abort()` (A:609).
**(d) Locks** (order observed): adaptor `wifi_mtx` → [wait for mtk_wmtd op] → (mtk_wmtd: wlan probe/remove → RTNL /
wiphy mutexes in `glQuiesceEntries` and netdev (un)registration; then the halt lock); adaptor `wifi_mtx` → RTNL
(p2p/ap register); nl80211 ops: (RTNL) → wiphy mutex → kalIoctl (halt lock) → tx_thread (which takes neither RTNL,
wiphy mutex, `wifi_mtx` nor the halt lock); regulatory notifier: RTNL (+wiphy) → kalIoctl; reset: btm thread →
`wifi_mtx` (RESET_START, released before the reset proceeds) → RTNL. `wlanRemove` takes RTNL/wiphy only *before*
the halt lock and never holds the halt lock across netdev unregistration, so the kalIoctl-under-RTNL owners cannot
invert with it. WMT `psm_lock`/op-queue locks are taken inside WMT only. Bounded waits: a reset arriving while a
write waits for its func_on op still waits for that op (~18.5 s max) before RESET_START proceeds; `kalIoctl` callers
≤ 30 s; `wlanRemove` drains owners (≤ ~35 s) and the main thread (bounded HIF transfers) with progress messages.

Open (not contained, listed):
- If Wi-Fi func_on failed for lack of a wlan driver while BT/another function keeps CONSYS on, the deferred probe
  passes the STP check and Wi-Fi comes up while WMT believes it is off (stock; only Wi-Fi is used on this board).
- WMT side (not changed, for the WMT owner): `opfunc_pwr_on`'s retry condition never retries; `osal_assert` only
  logs; op recycled on waiter timeout and HW_RST's 2 s timeout vs Wi-Fi func_off (see (x) "Needed from WMT").
- While the regulatory gate is closed, an existing STA association or running AP/GO is not torn down, and firmware
  background scans are not gated.
- PDMA: idle is judged by the EN bit only; a quarantined channel keeps Wi-Fi off until a re-init proves it idle.
- Over-the-air items from (m) stay open by decision (QoS map now fixed); `qmDetectRxInvalidEAPOL` stays as in stock
  by decision.
- Closed by Part 4: RESET_START + unload stranding the adaptor lock; `powered = 1` after END_FAIL; the QoS-map race.

---------------------------------------------------------------------------------------------------
---------------------------------------------------------------------------------------------------

# Part 4 — Codex audit fixes (branch `fix-wlan` on `0edc2e997`, Wi-Fi half only)

Six commits plus one follow-up (`51e16c387`, bounded firmware retry; tip `51e16c387`), only
`drivers/misc/mediatek/connectivity/wlan/**` touched (`git diff --name-only 0edc2e997..fix-wlan`).
File:line references in this part are at `d7cc713d4` unless marked otherwise; the follow-up only shifts `gl_kal.c`
lines after ~:178 by +16 (e.g. the container check :195 → :211, `kalIsHalted` gate :1676 → :1692,
`kalHaltLockDrain` :4288 → :4304).

## (x) Codex audit fixes: finding → commit → verification → remaining risk

| finding | verdict | commit | how verified (argument) | remaining risk |
|---|---|---|---|---|
| BLOCKER 3 — PDMA starts on a bad address / outlives its mapping | **confirmed** (all six points: clock lookup only logged, `fgDmaEnable` before ioremap/mask checks, clock-enable error at TRACE, DMA started after `dma_mapping_error` (RX/TX), stop = INT mask only then clock off + unmap under a possibly active engine, 36-bit mask with SRC2/DST2 = 0). Extra: RX into on-stack `aucBuffer` (wlan_lib.c `nicRxWaitResponse` callers) was `dma_map_single`d; `glResetHif()` touched the channel with its clock gated; `devm_clk_get()` per Wi-Fi on; `HifPdmaRegDump()` inverted ioremap test | `abd5afd59` | Every prerequisite is checked in `HifPdmaInit()` (ahb_pdma.c:270) before `DmaOps`/`fgDmaEnable` are set (last two statements); `glSetHifInfo()` (ahb.c:340) returns the error and `wlanNetCreate()` fails. The engine only sees one bounce buffer (ahb_pdma.c:204, mapped once, `(u64)pa+size-1 ≤ DMA_BIT_MASK(32)` else refused), so no per-transfer mapping exists and caller memory is never a DMA target. `HifAhbDmaXfer()` (ahb.c:840) checks size and clock before `DmaConfig/DmaStart`; after INT/timeout it masks, acks, polls EN, runs `HifPdmaReset()` (ahb_pdma.c:729: warm RST=1 + 1000 µs poll, hard RST=2 + 1 ms + RST=0 + 100 µs poll) and gates the clock / syncs the buffer back only when EN reads 0; otherwise `HifPdmaQuarantine()` (ahb_pdma.c:381) keeps the clock reference and the mapping/allocation, `WlanDmaFatalErr` fails every later transfer and register access, chip reset is triggered; the next `HifPdmaInit()` re-proves idle before reuse. Callers re-checked: the only users of Config/Start/Stop/Reset/ClockCtrl are `HifAhbDmaXfer`, `glResetHif` (now clock-on around the proof) and `HifPdmaInit`; `HifDmaISR` (AckIntr) is `CONF_HIF_DMA_INT=0`; unmap only in `HifPdmaBufGet` error path and `HifPdmaRelease` (unbind, skipped if quarantined). | EN is the only idle indicator (the vendor's `PollStart`; `DEBUG_STATUS` semantics unknown). Transfers are serialised by having one HIF owner context at a time (probe / tx_thread / remove), as in stock (`AP_DMA_HIF_LOCK` is a no-op). Cost: a memcpy per data-port transfer (≤ 89 600 B, typically a few KB) and an extra order-5 allocation at platform probe. A channel that stays active after a chip reset keeps Wi-Fi off until reboot. |
| BLOCKER 6 — `wlanRemove` ignores the halt-lock timeout, unlocks unconditionally; `kthread_run` unchecked | **confirmed** (gl_init.c:3438/3516 at 0edc2e997; kalHaltLock returns -ETIME; the owner is a `kalIoctl()` waiting ≤ 30 s which later dumps `prAdapter` queues; the extra `up()` lets two owners in; chip reset runs the same code via WMT HW_RST → func_off) | `5cceeaa39` | Quiesce flag `kalIsHalted()` checked before the halt lock in `kalIoctl()` (gl_kal.c:1676) and at the top of every cfg80211 op of both wiphys (except suspend/resume, already trylock+check, must return 0), vendor commands, TDLS ops, wext funnels, private gates, SIOCDEVPRIVATE, set_rx_mode and xmit. `glQuiesceEntries()` (gl_init.c:2906) then waits for entries that passed the check just before the flag (synchronize_net, rtnl, both wiphy mutexes) — before taking the halt lock, because a kalIoctl caller can own the halt lock while holding rtnl/wiphy. `kalHaltLockDrain()` (gl_kal.c:4288) waits in slices and never proceeds without the lock; `kalHaltUnlock()` refuses non-owners (WARN_ON_ONCE). Policy: callers are the WMT worker (func-off, chip reset; a /dev/wmtWifi writer or the reset thread waits for it) and probe unwinding; rmmod cannot reach `wlanRemove` with Wi-Fi up (module reference). Owners: `kalIoctl` (completed by tx_thread — answer, 2 s OID timeout, 300 ms in reset — or its own 30 s timeout) and three short sections. tx_thread takes no WMT op, rtnl, wiphy mutex or adaptor lock (blocking points: bounded HIF transfers; the only WMT call in mgmt/ais_fsm.c is `#if 0`). So no owner needs anything the callers hold → waiting terminates (~35 s worst case) and cannot deadlock. Pairs checked: kalIoctl, multicast work (+ unchecked allocation fixed), suspend/resume, fb notifier, wlanRemove, probe unwind. Threads: tx_thread (+ rx_thread under MULTITHREAD) IS_ERR-checked → THREAD_START_FAIL unwinds with `wlanAdapterStop`; NET_REGISTER/PROC_INIT failures now quiesce/drain/stop and unregister the inet notifiers; the FW_CFG proc failure got an unwind at all. | If an owner really hangs (kernel bug), teardown waits (and says so every 5 s) — by design. WMT's own op timeouts (func-off 12 s, HW_RST 2 s) are shorter than the worst-case drain; see "needed from WMT". The loopback thread (`CONF_HIF_LOOPBACK_AUTO`) is dead code that would not even compile; untouched. |
| IMPORTANT — reset callback registered before INIT_WORK; `/dev/wmtWifi` hang across RESET_START..END | **confirmed** (gl_rst.c:78/82; adaptor held `wr_mtx` from RESET_START to RESET_END; unload during a reset — HW_RST drops wlan's module ref — strands it; `powered` stays 1 after END_FAIL) | `f0f4b124d` | INIT_WORK then register (gl_rst.c:97); callback has the PF_WMT_CB prototype, no cast (warning gone). `glResetUninit()` (gl_rst.c:122): unregister (WMT contract) → `fgResetUninit` under `rst_lock` so `glResetQueueWork()` can no longer arm either work → `cancel_work_sync` both → `wifi_reset_abort()`. Adaptor: `wifi_mtx` (never held across a reset) + `wifi_rst_state` IDLE/RESETTING; writers `wifi_lock_idle()` (A:178) wait interruptibly ≤ 30 s, then -EBUSY with a message; `wifi_reset_end()` and `wifi_reset_abort()` (A:349, called from glResetUninit and WIFI_exit) return to IDLE and wake writers; failed reset / failed restart / abandoned reset → `powered = 0`, mode HALT. `HifAhbProbe()` takes its module reference with `try_module_get()` first, so a func-on racing rmmod is refused. `fgResetTriggered` is cleared at RESET_END/END_FAIL. | Correctness of the teardown depends on the WMT contract (below). A RESET_START never followed by RESET_END while wlan stays loaded keeps writers at -EBUSY (no hang). RESET_START still waits for an in-flight writer (bounded by that writer's WMT op timeout), as in stock. |
| IMPORTANT — MTKW container not validated (wlan_lib.c:406) | **confirmed** (header read without size check; CRC length `size-8` wraps; count/offset/length trusted; non-MTKW or CRC-mismatch files downloaded raw) | `6e98c0389` | `wlanFwContainerCheck()` (wlan_lib.c:2541): header ≥ 16 B, signature, 1 ≤ n ≤ 32 and table fits, per section length ≠ 0, source after the table and inside the file (no wrapping addition), destination `len-1 ≤ 0xffffffff-dest` (the 32-bit `INIT_CMD_DOWNLOAD_BUF.u4Address` advanced per packet), then CRC32(file[8..]). Run in `kalFirmwareImageMapping()` (gl_kal.c:195) with the file name, before the probe touches the chip, and again in `wlanAdapterStart()` / `nicpmSetAcpiPowerD0()` before step 1; raw fallback removed. Host replica `tmp/wlan/fwcheck.py`: the staged `out/firmware/.../WIFI_RAM_CODE_6755` passes (4 sections: 0x50+0x2790→0x0006a000, 0x27e0+0x43e0→0x0209f800, 0x6bc0+0x51ef0→0xf0003800, 0x58ab0+0x14d30→0xf0056c00; CRC 0x67ba1703); 18 malformed variants rejected (`--selftest`, output in `tmp/wlan/fwcheck.out`). | The destination check cannot know the ROM loader's accepted address map (not documented); only the command's 32-bit range is enforced. The 32-section cap is generous (the image has 4). |
| IMPORTANT — QoS map UAF and IE bounds (qosmap.c:139, :210) | **race: not reachable in the current call graph, fixed anyway; bounds: confirmed** — every reader (`getUpFromDscp` ← `kalQoSFrameClassifierAndPacketInfo` ← `nicTxFillMsduInfo` ← `wlanEnqueueTxPacket` / `nicRxProcessForwardPkt`) and writer (action frame, assoc response, `cnmStaRecFree`) runs in tx_thread (or after it stopped); the TX path is per-packet code where nothing enforces that. Confirmed: element read with no check against `u2PacketLen`, odd length accepted, any byte used as UP (TID index downstream), assoc-response path leaked the old map and had a missing break | `07e2c3c08` | `qosMapSet` is `__rcu`; readers `rcu_read_lock()+rcu_dereference()` (valid in any context including BH-disabled xmit); writers `qosMapSetReplace()` (qosmap.c:94): `xchg()` publish (fully ordered, no writer lock) + `kfree_rcu()`; kzalloc with a flexible array. `qosParseQosMapSet()` (qosmap.c:180) gets the bytes available to the end of the buffer (frame length for the action frame, IE remainder for the assoc response) and checks header/length fit, 16..58 and even, DSCP 0..63/255, UP 0..7, ranges l ≤ h ≤ 63 or both 255. | None known for the map itself; standard-violating elements stock accepted are now ignored (priority falls back to IP precedence). |
| IMPORTANT — regulatory update failure not gated (gl_init.c:1914, :2014) | **confirmed** (failure only logged; `wlanoidSetRegDomain` returned success right after queueing three commands, ignoring allocation/queue failures; card-not-ready skipped silently) | `d7cc713d4` | Senders return status; `rlmDomainSendCmdOid()` (rlm_domain.c:977) makes only the last command an OID, completed by `rlmDomainCmdDoneOid()` after it reached the HIF (FIFO behind the other two) with no bus error, or failed by timeout/send failure. `glRegSync()` (gl_init.c:2074) runs under rtnl for the whole push (ordered outcomes) and sets `ucRegSync` OK/FAILED via `glRegSetSync()`; PENDING until the first confirmed push of an instance. `glRegRefuse()` (gl_init.c:2014) gates cfg80211 scan/sched_scan/connect/assoc/IBSS/ROC/mgmt_tx, P2P scan/connect/start_ap/ROC/mgmt_tx/IBSS, TDLS mgmt, P2P wext discovery/connect (-EPERM), the scan/connect OIDs in `kalIoctl()` (wext, private ioctls), xmit (drop); carrier off on wlan0/p2p. Retry: next notifier, next adapter start. | "Reached the firmware" means handed to the HIF without a bus error: the firmware does not acknowledge `CMD_ID_SET_DOMAIN_INFO`/`SET_COUNTRY_POWER_LIMIT` in this protocol use (fgNeedResp FALSE, as stock); asking for a response would need hardware testing. Existing links (STA association, running AP/GO) are not torn down while out of sync, and the firmware's own background/roaming scans are not gated. |
| Follow-up — unbounded `-EAGAIN` retry of the Wi-Fi RAM code request (`kalFirmwareImageMapping`) | **confirmed** (vendor `do request_firmware() while (-EAGAIN)`, no bound, no delay, inside the WMT worker's function-on) | `51e16c387` | At most 10 tries (`WLAN_FW_EAGAIN_RETRIES`, as wmt_drv's `WMT_FW_EAGAIN_RETRIES`) with 100 ms between them (`WLAN_FW_EAGAIN_DELAY_MS`, the vendor's delay of the same loop in wmt_dev.c), each retry logged; then "FW mediatek/mt6739/WIFI_RAM_CODE_6755: request failed [<err>] after <n> tries, missing Wi-Fi RAM code, Wi-Fi start refused" (gl_kal.c ~:180-200). Other loader sites checked: NVRAM `glNvramGetBlob()` (platform.c, one `request_firmware()`), wifi.cfg / wifi_fw.cfg `kalRequestCfgFile()` (gl_kal.c, one `firmware_request_nowarn()`): no retry loop. Default rebuild (wlan from scratch): `logs/fix-wlan-build2.log`, 0 errors, the same 42 warnings, modpost clean. | Worst case adds ~0.9 s of retries to a failing start. |
| Documentation — `phase2/bringup-sequence.md` | done | (not in git) | Line 9 names branch `wifi` and `out/build-arm`; artefacts `$W7/out/boot`, `$W7/out/modules`, firmware `$W7/out/firmware`; new §0a with the read-only DCXO_CW00 (0x788, bits [4:3] = 0b11) / RG_SRCLKEN_IN3_EN (0x44a bit 0 = 1) checks via the pwrap regmap before the first CONN access; new messages, reset-failure behaviour and bounded writer waits marked *(fix-wlan)*. | §4.3 gives `XO_EXTBUF2_MODE` as bits [4:3], §12 as [5:3]: the doc asks for the whole value. |

### Where correctness depends on the WMT callback contract

Contract (provided by the WMT worker): `mtk_wcn_wmt_msgcb_unreg()` returns only when no invocation of the callback is
in progress and none can start; callbacks run in process context without WMT spinlocks.
- `glResetUninit()` cancels `rst_work`/`rst_trigger_work` and calls `wifi_reset_abort()` right after the unregister;
  only the contract guarantees that no `glResetCallback()` is still running (it could otherwise re-arm `rst_work`
  after the cancel, or call `wifi_reset_start()` after the abort, from module text that is about to go away).
  (`glResetQueueWork()` + `fgResetUninit` additionally stop arming from a late caller, but cannot stop one already
  inside the callback.)
- `glResetCallback()` → `wifi_reset_start()` takes the adaptor's `wifi_mtx` (sleeps): needs process context and no
  WMT spinlock held.
- The adaptor's RESETTING state ends normally only through RESET_END/END_FAIL. `wmt_lib_cmb_rst()` at `0edc2e997`
  sends one of them after every RESET_START (`wmt_cdev_rstmsg_snd` cannot fail); if fix-wmt changes that, writers
  get -EBUSY until wlan is unloaded (no hang).

### Needed from WMT beyond the stated contract (described, not changed)

1. Op waiter timeout vs a running op: `wmt_lib_put_act_op()` (WL at 0edc2e997, ~:1160-1185) puts the op back on
   the free queue when the waiter times out (`bCleanup`), while mtk_wmtd may still be executing it — e.g. a Wi-Fi
   func-off whose `wlanRemove()` waits for an OID owner, or HW_RST (2 s timeout) running wifi func_off. The op must not
   be recycled while it executes (wait for completion, or let mtk_wmtd free it).
2. HW_RST timeout `MAX_GPIO_CTRL_TIME` (2 s) is shorter than a Wi-Fi func_off can take (`wlanRemove` drain, worst
   case ~35 s; typically < 1 s because HIF I/O fails fast while resetting). A timeout makes `wmt_lib_cmb_rst()` queue
   another HW_RST behind the first (up to 10).
3. `wmt_cdev_rstmsg_snd()` reads `fDrvRst[i]` twice (check, call) — the unregister race the contract closes.
4. Keep "every RESET_START is followed by RESET_END or RESET_END_FAIL" (see above).

### /dev/wmtWifi: a writer queued behind another writer

A writer queued behind another writer (not behind a reset) waits in `mutex_lock_interruptible(&wifi_mtx)` with no
time limit of its own. Its wait is as long as what the first writer does while holding `wifi_mtx`.
The WMT operations the first writer can be inside are all bounded:
- **`mtk_wcn_wmt_func_on(WIFI)`** (`1`; `S`/`P`/`A` when off; the restart in `wifi_reset_end()`), in three steps:
  1. `wmt_lib_get_free_op()` does not block.
  2. `DISABLE_PSM_MONITOR()` takes `psm_lock` (`mutex_lock_killable`). The other holders keep it only across one
     bounded operation each: another WMT API caller inside its own op wait, or `wmt_lib_notify_stp_sleep()`. It then
     wakes STP: `_stp_psm_do_wakeup()` makes at most 10 tries × `_stp_psm_do_wait()` (`POLL_WAIT_TIME` 2000 ms),
     i.e. ≤ ~20 s, behind `user_lock`, which has the same bound.
  3. `wmt_lib_put_act_op()` makes one `osal_wait_for_signal_timeout()` of `MAX_FUNC_ON_TIME`
     = 5500 + 2×2000 + 3×2000 + 3000 = 18 500 ms. `timeoutExtension` is 0 for ops from `wmt_lib_get_free_op()`, so the
     wait is not extended.
- **`mtk_wcn_wmt_func_off(WIFI)`** (`0`): the same path; the op wait is `MAX_FUNC_OFF_TIME` = 4 × (2000 + 1000)
  = 12 000 ms.
- So each WMT operation is bounded: ≤ ~38.5 s for func_on and ≤ ~32 s for func_off, plus the `psm_lock` wait. That
  wait is bounded only transitively, through the other holders' own bounds; no unbounded holder was found.
- A bounded *wait* does not mean the operation has ended: on timeout WMT returns while mtk_wmtd may still be running
  it. This is item 1 of "Needed from WMT".

Not WMT, but also inside `wifi_mtx`:
- `pf_set_p2p_mode` → `set_p2p_mode_handler`:
  - `kalIoctl` is bounded: ≤ 4 s for the halt lock, then ≤ 30 s for completion.
  - `p2pNetRegister` / `p2pNetUnregister` call `register_netdev` / `unregister_netdev`.
  - These wait for rtnl.
  - `unregister_netdevice` waits for all netdev references with no limit of its own (`netdev_wait_allrefs_any`, warns
    every 10 s), as for any netdev driver.
- The `dev_get_by_name()` wait loop is ≤ 10 × 300 ms.

So the second writer's wait is bounded transitively for every WMT operation; the only wait with no limit of its own
is the kernel's netdev-reference wait in P2P/AP interface removal. No code change was made: making the writer's mutex
wait time-limited would change behaviour (-EBUSY while another writer is legitimately slow).

### TX-power provenance (what sets the radiated power)

References at the `fix-wlan` tip; nothing here was changed by the audit fixes except that the country table
command now has a checked result.
1. **NVRAM per-rate power table** — `glLoadNvram()` copies `WIFI_CFG_PARAM_STRUCT.rTxPwr` (NVRAM file offset 0x0c..,
   platform.c:315) into `REG_INFO_T.rTxPwr` (gl_init.c:717) and `ucTxPwrValid` (0xc4, gl_init.c:722).
   `wlanLoadManufactureData()` sends it with `nicUpdateTxPower()` → `CMD_ID_SET_TX_PWR` (wlan_lib.c:3907 →
   nic.c:2136) when `ucTxPwrValid != 0` (NVRAM version 0x0001 forces valid). Per-channel/mode back-off
   `arRlmMitigatedPwrByChByMode` (gl_init.c:781/788) → `CMD_ID_SET_TX_PWR_OFFSET` (wlan_lib.c:3911 → nic.c:2160)
   with `CFG_SUPPORT_TX_POWER_BACK_OFF=1`. With an extended NVRAM (`u2SizeOfNvram ≥ EXTEND_NVRAM_SIZE`) the whole
   NVRAM image also goes to the firmware (`CMD_ID_SET_NVRAM_SETTINGS`, wlan_lib.c:3888), which may read its own
   power fields from it.
2. **Band-edge limits** — 2.4 GHz: NVRAM `fg2G4BandEdgePwrUsed`, `cBandEdgeMaxPwrCCK/OFDM20/OFDM40`
   (gl_init.c:741/747) → `CMD_ID_SET_EDGE_TXPWR_LIMIT` (wlan_lib.c:4015) with `cBandEdgeCert = getBandEdgeCert()`
   (wlan_lib.c:3808: KCC if the first 2.4 GHz run of the channel plan is 1..13, else FCC — with the cfg80211-derived
   plan an ETSI 1..13 domain is classified "KCC", as stock did for its own 1..13 group). 5 GHz: `aucEFUSE[10..12]`
   of the NVRAM (gl_init.c:736) → `CMD_ID_SET_5G_EDGE_TXPWR_LIMIT` (wlan_lib.c:4040). Sent once per adapter start,
   not re-sent on a regulatory change.
3. **Vendor per-country limit table, selected by alpha2** (`CFG_SUPPORT_PWR_LIMIT_COUNTRY=1`) — cfg80211's alpha2
   (`aucRegAlpha2`, from `mtk_reg_notifier`) → `glRegCountryCode()` (gl_init.c:1989; "00", "98", "99" etc. →
   `COUNTRY_CODE_NULL`) → `rConnSettings.u2CountryCode` → `rlmDomainSendPwrLimitCmd()`:
   `rlmDomainPwrLimitDefaultTableDecision()` (rlm_domain.c:1839) picks the `g_rRlmPowerLimitDefault[]` entry
   (include/mgmt/rlm_txpwr_init.h:47, per-sub-band limits for ch 1–14 / 36–48 / 52–64 / 100–144 / 149–165, values in
   0.5 dBm [inferred from the vendor convention; 63 = 31.5 dBm = no limit]) or the `{0,0}` default (:986);
   `rlmDomainBuildCmdByDefaultTable()`/`ByConfigTable()` (rlm_domain.c:1851/1854; per-channel overrides from
   `g_rRlmPowerLimitConfiguration[]`, rlm_txpwr_init.h:992) fill `CMD_ID_SET_COUNTRY_POWER_LIMIT` (rlm_domain.c:1936).
   For the world domain or an unlisted country the command carries country 0 and no channel entries (rlm_domain.c:1849):
   no country limit is applied. Sent at adapter start and on every successful regulatory push.
4. **Firmware defaults** — whatever the RAM code derives from efuse calibration and the items above; not visible to
   the driver.
5. **What cfg80211's power limits influence: nothing.** The channel plan is built from the channel *flags* only
   (`glRegAddRuns()`, gl_init.c:1925/1936: DISABLED/NO_IR/RADAR); `max_power`, `max_reg_power`, `max_antenna_gain`
   and the regdb EIRP rules are never read or sent. The station wiphy has no `set_tx_power`/`get_tx_power` op; the
   P2P one returns -EINVAL ("not implemented yet", gl_p2p_cfg80211.c:534); wext `SIOCSIWTXPOW` only switches
   disconnect/power state (gl_wext.c `wext_set_txpow`). The only user-settable power path is the private
   `PRIV_CMD_SET_TX_POWER` ("set_txpower", CAP_NET_ADMIN) → `wlanoidSetTxPower` (gl_wext_priv.c:2879/2934,
   wlan_oid.c:9115). The regulatory core's limits therefore matter only through the alpha2 (vendor table, 3.) and
   the allowed/passive channel sets.

### Builds

- Default (`solis_defconfig solis_wifi.config`, `out/build-wlan`, -j6, all wlan objects deleted first, rest
  incremental, full `make` incl. zImage/dtbs/modules/modpost): `logs/fix-wlan-build.log` — 0 errors, 42 warnings,
  all in wlan files; the multiset equals the previous 44 minus the gl_rst.c cast warning (fixed) and the ahb_pdma.c
  empty-body warning (its code was replaced); no new warning; modpost clean.
- Options (`MTK_COMBO_WIFI_ENG_MODE`, `MTK_COMBO_WIFI_ANDROID_VENDOR`, `NL80211_TESTMODE` = y; copy of the default
  build dir in `tmp/wlan/build-allopt`, wlan objects deleted first, cfg80211 rebuilt for TESTMODE):
  `logs/fix-wlan-build-options.log` — 0 errors, 42 warnings, all in wlan files; identical to the wlan part of the
  phase-3 options build (`tmp/wlan/w.allopt`) minus the same two; the vendor, testmode and engineering-mode code
  with the new gates compiles without new warnings; modpost clean.
