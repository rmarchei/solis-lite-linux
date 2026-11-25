# 01: Stock Wi-Fi software stack audit (Skyroam Solis Lite, MT6739 CONSYS + MT6625LN)

Date: 2026-11-24. Scope: software, firmware and userspace side of the stock Android 8.1 / Linux 4.4.95 Wi-Fi stack.
The goal is to replace `wmt_loader` and `wmt_launcher` with in-kernel logic plus standard `request_firmware()` on
mainline Linux 7.3.6 (ARM32). Everything in this report was derived from the stock binaries in `wifi7/phase1/stock/`,
the read-only dumps and the stock logs in `kernel7/phase1/live/`. Device-unique values (MAC addresses, serials,
calibration bytes) are **redacted**. Only their location and format are given.

Notation:
- `AS/` = `wifi7/phase1/analysis-stack/` (raw artefacts, see section J).
- `ko:0x1234` = `.text` offset in a `.ko`, as printed by `objdump -dr`.
- `bin:0x1234` = virtual address in a stripped Android binary. Names come from the `.gnu_debugdata` MiniDebugInfo (`AS/minidebug/*.syms`).
- **[V]** = verified (disassembly, file contents or log). **[I]** = inferred.

---

## 0. Verdict and key findings

**An Android-free bring-up path is viable: YES.** Everything firmware-related that matters is already done in the kernel
with `request_firmware()`: the ROM patches, `WMT_SOC.cfg` and `WIFI_RAM_CODE_6755`.
The two Android helpers contribute only four things:
1. Set chip id 0x6739 and run the deferred WMT init. These are two ioctls, and the kernel already hard-codes 0x6739.
2. Set the HIF/STP mode to BTIF (one ioctl, constant argument 0x23).
3. Answer the kernel's `srh_patch` request. The answer is the list of ROM patch files, read from directory listing and file headers.
4. Optional debug and log knobs.

All four are small, deterministic and easy to do in the kernel.
The NVRAM/MAC path must be reworked, because the driver `filp_open`s an Android path.
The stock NVRAM record is the project default plus a per-unit MAC (verified), so the rework is simple.

Key findings:

1. **[V] `wmt_loader` loads no modules.** `init_module` is in `.dynsym` but has no PLT/GOT relocation.
   `wmt_drv.ko` is `insmod`ed by init (`init.wmt_drv.rc`, `on boot`).
   The loader talks to `/dev/wmtdetect` (magic `'w'`). It issues `EXT_CHIP_PWR_ON`, which fails ("combo chip is not supported"),
   then `GET_SOC_CHIP_ID` (→0x6739), `SET_CHIP_ID(0x6739)`, `MODULE_CLEANUP` and `DO_MODULE_INIT`.
   The last one runs `mtk_wcn_common_drv_init()`, which creates `/dev/stpwmt` and starts the whole WMT/STP/BTIF stack.
   The loader then sets `service.wcn.driver.ready=yes`, and that triggers init to `insmod wmt_chrdev_wifi.ko` and `wlan_drv_gen2.ko`.
   The same sequence is visible in the stock boot console (`AS/boot_timeline_evidence.txt`).
2. **[V] The SOC chip id is a compile-time constant in `wmt_drv.ko`.** `consys_soc_chipid_get` (ko:0x20cc) is `movw r0,#0x6739`.
   No hardware detection is needed to replace the loader.
3. **[V] On SOC, `wmt_launcher` does only this:**
   - waits for `service.wcn.driver.ready`, then opens `/dev/stpwmt`;
   - `SET_STP_MODE(0x23)`: BTIF, FM mode 2;
   - `SET_LAUNCHER_KILL(0)`;
   - spawns a thread doing `LPBK_POWER_CTRL(1)`. This is a no-op, because `always_pwr_on_flag`=0 (zero-initialised; no writer found);
   - sets the FW-log and dynamic-dump knobs;
   - then serves kernel commands read from `/dev/stpwmt`.
   With hifType BTIF the kernel sends only one command, `srh_patch` (`wmt_ctrl_patch_search` ko:0xee88).
   The launcher does not parse `WMT_SOC.cfg` on SOC. The `WMT.cfg` / `CFG_NAME` / `TELL_CHIPID` / UART code is combo-only.
4. **[V] `srh_patch` handling (`cmd_hdr_sch_patch` bin:0x1610):**
   - It builds the prefix `ROMv2_lm_patch`, for hw code 0x699 ("zion") or chip id 0x6739.
   - It scans the **hard-coded** `/vendor/firmware`. The `-p` argument is ignored here.
   - For each name match it reads header byte 23 and accepts the file if that byte equals the low byte of the chip FW version.
   - Patch count = `hdr[24]>>4`, sequence = `hdr[24]&0xf`, address = `{0,hdr[25],hdr[26],hdr[27]}`.
   - It passes the **bare file name** via `SET_PATCH_NUM`/`SET_PATCH_INFO`. The kernel then calls `request_firmware(name, NULL)`.
5. **[V] Both stock patches form one 2-part set.** `ROMv2_lm_patch_1_1_hdr.bin` is seq 1 (address bytes 00 00 0a f0).
   `ROMv2_lm_patch_1_0_hdr.bin` is seq 2 (address bytes 00 00 06 00), patch num 2. Both are built 20181022143423, platform "1746", HW/SW ver bytes 8a 00.
   **[I]** Both are downloaded on this unit. No stock log contains the patch lines.
6. **[V] `WMT_SOC.cfg` is loaded by the kernel itself.** `wmt_conf_read_file` (ko:0x8e78) forces the name "WMT_SOC.cfg" for SOC chip type and calls `request_firmware`.
7. **[V] `WIFI_RAM_CODE_6755` is fetched by `wlan_drv_gen2` with `request_firmware("WIFI_RAM_CODE_" + "%04x")`.**
   The chip id comes from the `of_device_id` data (0 for `mediatek,wifi`). It then falls back to the HIF register `0x180f0000 & 0xffff`, where hw code 0x699 maps to 0x6755.
   The image is a gen2 "MTKW" divided-download file with 4 sections. Its CRC32 over `file[8:]` matches (0x67ba1703), and it contains the build string "Jun 4 2021 08:36:07".
8. **[V] The stock kernel searches only `/lib/firmware{,/updates}[/4.4.95+]`.** Android's `ueventd` serves `/etc/firmware/` and `/vendor/firmware/` via the user-helper fallback (`FW_LOADER_USER_HELPER_FALLBACK=y`).
   On mainline, putting the files in `/lib/firmware/` works without code changes.
9. **[V] Wi-Fi power and mode are controlled only through `/dev/wmtWifi`** (`wmt_chrdev_wifi.ko`, `WIFI_write` ko:0x274), and only the first character counts:
   - `0` = off;
   - `1` = on (STA). `wlan0` appears via `HifAhbProbe`→`wlanProbe`;
   - `A` = AP, which creates `ap0` on a **second wiphy**;
   - `P` or `S` = P2P, which creates `p2p0`.
   The stock HAL (`libwifi-hal.so`) writes "1", "0", "STA", "AP" and "P2P".
10. **[V] The NVRAM source is the kernel file read `filp_open("/vendor/nvdata/APCFG/APRDEB/WIFI")`** (`nvram_read` ko:0x4df78). The driver reads a 1024-byte record and pushes it to the firmware as CMD 0xEF (`wlanLoadManufactureData` ko:0x3ee0).
    If the file is missing the driver still starts. It skips NVRAM, so firmware TX power defaults apply.
    The MAC then comes from efuse, or else becomes `00:08:22:` + 3 bytes of `jiffies_to_msecs()`, which changes on every boot (ko:0x2f74).
11. **[V] `dump/nvram.img` holds a recoverable Wi-Fi NVRAM record** (MTK BinRegion: data base 0x20000, record at image offset 0x2003c, 1024+2 bytes).
    It is **byte-identical to the project default** in `vendor/lib/libcustom_nvram.so` (file offset 0x1290c) **except bytes 4..9, the MAC** (redacted).
    So there is no per-unit RF calibration in NVRAM, and only the MAC must be carried over.
12. **[V] On the AP/P2P wiphy, `ap0`/`p2p0` are created only by the driver-private `/dev/wmtWifi` path.**
    The wlan0 wiphy supports STATION, ADHOC, P2P_CLIENT and P2P_GO (0x306). The second wiphy supports STATION, AP, P2P_CLIENT and P2P_GO (0x30c).
    There is no `add_virtual_intf`, so `iw ... interface add` cannot create them.
    Distro `wpa_supplicant -Dnl80211 -iwlan0` and `hostapd -Dnl80211` on `ap0` should work once the mode has been written.
13. **[V] Non-mainline kernel dependencies are concentrated in `wmt_drv.ko`:**
    - 24 MediaTek-only functions (BTIF ×9, `connectivity_export_*` ×7, conn_md ×3, AEE ×3, EMI-MPU, `rtc_gpio_enable_32k`) plus the `wmt_export_*` SDIO/platform-bridge hooks;
    - MediaTek-only data: `gConEmiPhyBase`, `gConEmiSize`, `wifi_irq`.
    `wlan_drv_gen2` adds `spm_resource_req`, `mt_ppm_sysboost_freq` (CPU boost), `kallsyms_lookup_name` (MET only), `emi_mpu_set_region_protection` and AEE.
14. **[V] Skyroam additions:**
    - the only Skyroam/ODM code inside the Wi-Fi modules is a `customer_specific_tag` proc file plus a beacon hook in `wlan_drv_gen2`. The ref audit says the same;
    - `bwlist.ko` and `http_redirect.ko` are independent netfilter modules (Skyroam authors in modinfo). They import nothing from the WMT or wlan modules;
    - `/system/bin/wifi_prov` writes the Wi-Fi MAC into the NVRAM record and backs it up to the BinRegion.

---

## A. Boot-time flow on stock

### A.1 Who loads what (rc files)

| step | trigger | action | evidence |
|---|---|---|---|
| 1 | `on boot` | `insmod /vendor/lib/modules/wmt_drv.ko` (by init itself, pid 1) | `vendor/etc/init/init.wmt_drv.rc`; pstore l.806-807 `[1:init][SDIO-DETECT] sdio_detect_init`, `[WMT-DETECT] wmt_detect_driver_init: driver(major 154)` at 4.67 s |
| 2 | `class_start core` (ramdisk `init.rc:648`, `on boot`) | start `wmt_loader` (root, oneshot) and `wmt_launcher -p /vendor/firmware/` (user/group system) | `vendor/etc/init/init_connectivity.rc` |
| 3 | `wmt_loader` | `/dev/wmtdetect` ioctls (B.1), then `chown shell:system /proc/driver/wmt_dbg,/wmt_aee`, then `setprop service.wcn.driver.ready yes` | bin:0xa68..0xfc0; pstore l.821-839 (5.007-5.565 s, pid 353) |
| 4 | `on property:service.wcn.driver.ready=yes` | `insmod wmt_chrdev_wifi.ko`; `insmod wlan_drv_${ro.wlan.gen}.ko` (`ro.wlan.gen=gen2`, `vendor/build.prop:145`) | `init.wlan_drv.rc` |
| 4b | same property | `insmod bt_drv.ko`; `insmod gps_drv.ko` and `setprop gps_drv.ko 1` | `init.bt_drv.rc`, `init.gps_drv.rc` |
| 4c | same property && `persist.mtk.wcn.coredump.mode=*` | `write /proc/driver/wmt_dbg "0x15 ${persist.mtk.wcn.coredump.mode}"` (value 0 from `vendor/build.prop:139`) | `init_connectivity.rc` |
| 5 | `wmt_launcher` | waits for the same property (polls every 300 ms, bin:0x1f20-0x1f52), opens `/dev/stpwmt`, `SET_STP_MODE`, … (B.2) | pstore l.849 `[419:mtk_wmtd] ... WMT HIF info added` at 5.91 s (the HIF_CONF op queued by `SET_STP_MODE`) |
| 6 | first CONSYS power-on | `polling_consys_chipid` at 7.19 s. **[I]** Most likely the FB-unblank notifier (boot animation starts at 6.19 s) scheduling an LPBK power-on through `wmt_pwr_on_off_handler`; it runs because `always_pwr_on_flag`==0 | pstore l.896; ko:0x2fddc `wmt_fb_notifier_callback`, ko:0x30124 |
| 7 | framework enables Wi-Fi | HAL `wifi_load_driver()` writes "1" to `/dev/wmtWifi` → WMT `func_on(WIFI)` | pstore l.981 `[419:mtk_wmtd] opfunc_func_on ... hifType: 0x2` at 17.89 s |
| 8 | hotspot | HAL writes "AP" → `ap0`; `hostapd` started at 19.01 s | pstore l.983 |

Notes:
- Race between steps 1 and 2: `wmt_loader` retries `open("/dev/wmtdetect")` every 300 ms (bin:0xaa8-0xb02).
- **[V]** The live `dmesg.txt` is a runtime snapshot (t=2171-2387 s). It has no boot-time WMT, patch or wlan lines, only periodic STP-PSM and thermal-query traffic (`wmt_dev_tm_temp_query` every 5 s).
  The boot evidence comes from `pstore_console-ramoops` (previous boot, console log level only, bit-flipped).

### A.2 Device nodes and permissions

| node | created by | major | ueventd perms (`vendor/ueventd.rc`) |
|---|---|---|---|
| `/dev/wmtdetect` | `wmt_drv` `init_module` (class `mtk_wcn_detect`) | 154 (`.data+8`) | 0660 system:system (l.29) |
| `/dev/stpwmt` | `mtk_wcn_common_drv_init` (ko:0x30278, class `mtk_stp_wmt`), **only after `DO_MODULE_INIT`** | 190 (`.data+0x180c`) | 0660 system:system (l.28) |
| `/dev/wmtWifi` | `wmt_chrdev_wifi` `init_module` (`mtk_wmt_wifi_chrdev`) | 153 (`WIFI_major`) | 0660 wifi:wifi (l.39) |
| `/dev/stpbt` | `bt_drv` | 192 (`BT_major`) | 0660 bluetooth:bluetooth (l.32) |
| `/dev/stpgps` | `gps_drv` | 191 (`GPS_major`) | 0660 gps:gps (l.35) |
| `/dev/btif` | in-kernel BTIF | – | 0600 system:system (l.50) |
| `/proc/driver/wmt_dbg`, `/proc/driver/wmt_aee` | `wmt_dev_dbg_setup`, `wmt_dev_proc_for_aee_setup` | – | chown shell:system by `wmt_loader` (bin:0xf22/0xf36) and by `init.mt6739.rc:837-839` |

All majors are static (`register_chrdev_region`). That matters for the port; see G.6.

### A.3 Android properties in the sequence

| property | default (file:line) | writer | reader / effect |
|---|---|---|---|
| `service.wcn.driver.ready` | `no` (`vendor/build.prop:143`) | `wmt_loader` → `yes` (bin:0xf9c) | rc triggers (wlan/bt/gps insmod, coredump write); `wmt_loader` exits early if already `yes` (bin:0xa8c); `wmt_launcher` waits for it |
| `persist.mtk.wcn.combo.chipid` | `-1` (`:140`) | `wmt_loader` → `"0x6739"` (bin:0xd3c) | loader: only valid if in its 32-entry table (bin `.rodata` 0x2f98), **which does not contain 0x6739**, so every boot takes the detection path; launcher reads it (bin:0x1ffa) |
| `persist.mtk.wcn.patch.version` | `-1` (`:141`) | `wmt_launcher` → patch build-time string (bin:0x18e2) | informational |
| `persist.mtk.wcn.coredump.mode` | `0` (`:139`) | – | rc → `/proc/driver/wmt_dbg "0x15 0"` |
| `persist.mtk.wcn.fwlog.status`, `persist.mtk.wcn.dynamic.dump` (`0`, `:142`) | – | – | `wmt_launcher` loop → `FW_DBGLOG_CTRL` / `DYNAMIC_DUMP_CTRL` |
| `service.wcn.formeta.ready` | – | `wmt_launcher` → `yes` (bin:0x28e4) | META tool only |
| `ro.wlan.gen` | `gen2` (`:145`) | – | selects `wlan_drv_gen2.ko` |
| `wlan.driver.status` | – | `libwifi-hal` → `ok` / `unloaded` | HAL bookkeeping |
| `persist.mtk.connsys.poweron.ctl` | `0` (`:144`) | – | **no consumer** in any extracted binary or module |

### A.4 What finally turns Wi-Fi on: `/dev/wmtWifi` (`wmt_chrdev_wifi.ko`)

`WIFI_write` (ko:0x274) copies at most 11 bytes and switches on `buf[0]`. Full decode: `AS/ioctl_tables.txt` §3 and `AS/dis/wmt_chrdev_wifi.WIFI_write.dis`.

| char | action | state |
|---|---|---|
| `'0'` (ko:0x390) | if powered and `wlan0` exists: p2p-mode handler(wlan0,{0,0}) tears down `ap0`/`p2p0`; then `mtk_wcn_wmt_func_off(3)` | power=0, mode=HALT |
| `'1'` (ko:0x4b0) | if off: `mtk_wcn_wmt_func_on(3)` (3 = WIFI) | power=1 (STA only, `wlan0`) |
| `'A'` | power on if needed; wait for `wlan0` (10×300 ms, ko:0x5b8); handler(wlan0,{u4Enable=1,u4Mode=1}) | mode=AP(1) → **`ap0`** |
| `'P'`, `'S'` | same, handler(wlan0,{1,0}) | mode=STA_P2P(2) → **`p2p0`** |

Accepted letters come from bitmask 0x48001 over `c-'A'` (ko:0x520-0x53c). When switching A↔P/S, `{0,0}` is sent first.
The handler is registered by `wlan_drv_gen2` (`wlanProbe`/`wlanRemove` call `register_set_p2p_mode_handler`, which `wmt_chrdev_wifi` exports).
The ref source `wlan-adaptor@75f01f5/wmt_chrdev_wifi.c:73-353` matches this exactly.

Who writes it on stock **[V]**: `vendor/lib/libwifi-hal.so`.
- `wifi_load_driver` (bin:0xd885) writes `"1"` (string at 0xd8ac) and sets `wlan.driver.status=ok`.
- `wifi_unload_driver` (bin:0xd8b9) writes `"0"`.
- `wifi_change_fw_path` (bin:0xd91d) writes `"STA"`, `"AP"` or `"P2P"` (pointer table at 0x15b14).
So STA start effectively sends `1` then `S`, which also creates `p2p0`. SoftAP sends `AP` before `hostapd` starts. **[I]** The order follows the AOSP 8.1 `WifiChip::configureChip` flow.

How the interfaces get created **[V]**:
1. `wlan_drv_gen2` `init_module` (ko:0x3899c) registers the main wiphy and a separate P2P/AP wiphy (`glP2pCreateWirelessDevice`), then `glRegisterBus`, which is `platform_driver_register(mediatek,wifi)`.
2. `HifAhbPltmProbe` calls `mtk_wcn_wmt_wlan_reg({HifAhbProbe, HifAhbRemove})`.
3. On `func_on(WIFI)`, WMT (`wmt_func_wifi_on` ko:0x1016c) calls `HifAhbProbe`, which switches on the Wi-Fi PALDO and calls `wlanProbe` (ko:0x36eec).
4. `wlanProbe` loads NVRAM, downloads firmware and does `register_netdev("wlan%d")`.
5. `p2pSetMode` uses `"p2p%d"` / `"ap%d"`.

### A.5 Sequence diagram (stock, power-on to associated STA)

```
 time   kernel / module                         Android userspace                      /dev, firmware, files
 -----  --------------------------------------  -------------------------------------  ------------------------------------
 0.2s   BTIF, conn_md, consys plat built in
 4.67s  wmt_drv.ko init: /dev/wmtdetect  <----- init: insmod wmt_drv.ko (on boot)
 5.00s                                          wmt_loader: open /dev/wmtdetect
        EXT_CHIP_PWR_ON -> "not supported" <--- ioctl 0x80047706
        GET_SOC_CHIP_ID -> 0x6739          <--- ioctl 0x80047703
                                                setprop persist.mtk.wcn.combo.chipid 0x6739
        SET_CHIP_ID(0x6739)                <--- ioctl 0x40047701
        sdio_detect_exit                   <--- ioctl 0x80047705
        mtk_wcn_common_drv_init: /dev/stpwmt,
        mtk_wmtd, /proc/driver/wmt_*, fb notifier,
        STP_DBG genl, netlink 17          <--- ioctl 0x80047704
 5.57s                                          chown /proc/driver/wmt_*; setprop service.wcn.driver.ready yes
                                                init: insmod wmt_chrdev_wifi (/dev/wmtWifi), wlan_drv_gen2, bt_drv, gps_drv
        wlan_drv_gen2: wiphy x2, platform drv -> mtk_wcn_wmt_wlan_reg(HifAhbProbe)
 5.91s  wmt_lib_set_hif(0x23): hif=BTIF, HIF_CONF op <- wmt_launcher: open /dev/stpwmt, ioctl 0x4004a005(0x23)
                                                ioctl 0x4004a00d(0); thread: 0x4004a007(1) (no-op: flag 0)
                                                loop: poll(/dev/stpwmt, 2 s)
 ~7.2s  first CONSYS power-on (FB unblank -> LPBK) [I] or later at first func_on:
        HW power-on, BTIF/STP open
        WMT_SOC.cfg  --------------------------------------------------------------> request_firmware (ueventd: /vendor/firmware)
        patch num == 0 -> "srh_patch" --------> launcher cmd_hdr_sch_patch:
        GET_CHIP_INFO(0)/(2)              <--- chip id / FW version
                                                readdir /vendor/firmware, match "ROMv2_lm_patch*", read hdr
        SET_PATCH_NUM(2), SET_PATCH_INFO x2 <-- {1,00 00 0a f0,"ROMv2_lm_patch_1_1_hdr.bin"}, {2,00 00 06 00,"..._1_0_hdr.bin"}
        <--------------------------------------- write "ok"
        patch dwn #1, #2  ---------------------------------------------------------> request_firmware(bare names)
        WMT init scripts, coex/co-clock (from WMT_SOC.cfg)
 17.9s  func_on(WIFI) <---------------------------- HAL wifi_load_driver: write "1" to /dev/wmtWifi
        HifAhbProbe -> wlanProbe:
          NVRAM 1024 B  -----------------------------------------------------------> filp_open /vendor/nvdata/APCFG/APRDEB/WIFI
          WIFI_RAM_CODE_6755  -----------------------------------------------------> request_firmware (via ueventd)
          FW download, CMD 0xEF (NVRAM), MAC (NVRAM / efuse / 00:08:22:random)
          register_netdev(wlan0)
        p2pSetMode(1,0) -> p2p0 <------------------ HAL: write "STA" (first char 'S')
                                                wpa_supplicant -iwlan0 -Dnl80211 ... -N -ip2p0 -Dnl80211
        mtk_cfg80211_scan/connect <------------- nl80211 scan/connect (wificond + supplicant)
        cfg80211_connect_result -> associated
        (hotspot variant: write "AP" -> ap0 on phy#2, hostapd -Dnl80211; stock did this at 19.0 s)
```

---

## B. `wmt_loader` and `wmt_launcher`

Both are stripped ARM Thumb PIE binaries. Function names come from MiniDebugInfo. Annotated disassembly:
`AS/dis/wmt_loader.main.anno.txt` and `AS/dis/wmt_launcher.anno.txt` (made with `AS/scripts/annodis.py`).
Kernel handlers are in `AS/dis/wmt_drv.ko.anno.dis`. The complete cross-checked table is `AS/ioctl_tables.txt`.

### B.1 `wmt_loader` (`main` bin:0xa68): exact behaviour [V]

1. `property_get("service.wcn.driver.ready")`. If `"yes"`, log "WMT driver has been ready." and exit (bin:0xa8c-0xb92).
2. `open("/dev/wmtdetect", O_RDWR|O_NOCTTY)` with retries every 300 ms (bin:0xaa8-0xb02).
3. `property_get("persist.mtk.wcn.combo.chipid")` → `strtoul(…,16)`, then look it up in a 32-entry table (`.rodata` 0x2f98, all values hex: 6620, 6628, 6630, 6632, 6572, 6582, 6592, 8127, 6571, 6752, 6735, 321, 335, 337, 8163, 6580, 6755, 326, 6797, 279, 6757, 551, 8167, 6759, 507, 6763, 690, 6570, 713, 6775, 788, 6771).
   0x6739 is **not** in the table, so this path is never taken on this unit.
4. `ioctl(0x80047706 EXT_CHIP_PWR_ON)` (bin:0xb6a). It fails on this unit, so the external-combo branch (`EXT_CHIP_DETECT` 0x80047702, `GET_CHIP_ID` 0x80047700, `DO_SDIO_AUDOK` 0x80047708, `EXT_CHIP_PWR_OFF` 0x80047707, with up to 10 retries) is skipped.
5. `ioctl(0x80047703 GET_SOC_CHIP_ID)` → 0x6739 (bin:0xd10). `property_set(persist.mtk.wcn.combo.chipid, "0x6739")` (bin:0xd3c).
6. `ioctl(0x40047701 SET_CHIP_ID, chipid)` (bin:0xdf6). The hw-code→chip mapping after it (bin:0xdfa-0xeb0) leaves 0x6739 unchanged.
7. `ioctl(0x80047705 MODULE_CLEANUP, 0x6739)` (bin:0xec6), then `ioctl(0x80047704 DO_MODULE_INIT, 0x6739)` (bin:0xee8). `close`.
8. `chown("/proc/driver/wmt_dbg"|"wmt_aee", 2000, 1000)` (bin:0xf22/0xf36).
9. `property_set("service.wcn.driver.ready","yes")` (bin:0xf9c).

Kernel side, `wmt_detect_unlocked_ioctl` (ko:0x8c0). Case literals are at ko:0xa4c, 0xa58, 0xa68 and 0xa6c.
`SET_CHIP_ID` calls `mtk_wcn_wmt_set_chipid` and `wmt_detect_set_chip_type`. Ids other than 6620/6628/6630/6632/-1 become chip type 1 (SOC), at ko:0x860.
`DO_MODULE_INIT` calls `mtk_wcn_common_drv_init` (ko:0x30278), which does:
- `mtk_wcn_hif_sdio_drv_init`, `stp_drv_init`;
- `/dev/stpwmt` (major 190);
- `wmt_lib_init` (the `mtk_wmtd` thread; `wmt_plat_init`→`mtk_wcn_consys_hw_init`→platform driver);
- `/proc/driver/wmt_dbg` and `/proc/driver/wmt_aee`;
- `fb_register_client`, `bgw_init_socket` (raw netlink proto 17), `mtk_wcn_hif_sdio_update_cb_reg`, thermal callback.
`MODULE_CLEANUP` calls `sdio_detect_exit`. `EXT_CHIP_PWR_ON` prints "combo chip is not supported" on this unit.
No `init_module`/`finit_module` call exists, and no other property is set.

### B.2 `wmt_launcher` (`main` bin:0x1ed0) [V]

Command line from `init_connectivity.rc`: `-p /vendor/firmware/`. The getopt string is `m:d:b:c:p:n:?`.

1. Wait for `service.wcn.driver.ready=yes`, then open `/dev/stpwmt` (bin:0x1f20-0x1fc0).
2. Chip id from `persist.mtk.wcn.combo.chipid`. If that is missing: `ioctl(0x8004a016 QUERY_CHIPID)` (bin:0x2042).
3. `launcher_check_chip_type` (bin:0x379c) returns 0 for 6620/6628/6630/6632 (combo), 1 for anything else (SOC), 2 if invalid.
   For SOC: STP mode=3 (BTIF), FM mode=2 (bin:0x2098-0x20b6).
4. For SOC, branch at bin:0x22be → 0x26d6. This **skips** `TELL_CHIPID`, `fopen("/system/vendor/firmware/WMT.cfg")` (the 'm' mode key), the `g_chip_mode_info` antenna-cfg table (combo chips only: mt66xx_ant_m*.cfg), `WMT_CFG_NAME` and `PORT_NAME`.
5. `ioctl(0x4004a005 SET_STP_MODE, (baud<<8)|(fm<<4)|mode)`, which is **0x23** on SOC (bin:0x26fc).
   Kernel: `wmt_lib_set_hif` (ko:0x1cdf4) sets hifType=2 (BTIF), `stp_set_if_tx_type`, fm mode 2, then queues `WMT_OPID_HIF_CONF` (the "WMT HIF info added" line).
6. `ioctl(0x4004a00d SET_LAUNCHER_KILL, 0)` (bin:0x2708) → `wmt_lib_set_stp_wmt_last_close(0)`.
7. Thread `pwr_on_conn` (bin:0x384c): `ioctl(0x4004a007 LPBK_POWER_CTRL, 1)`, retrying up to 20× with `(…,0)` and 1 s sleeps.
   In the kernel, arg 0/1 act only if `always_pwr_on_flag` (`.bss` 0x4d930) is set (ko:0x2f158/0x2f174). It is 0 (ref: set only under `CONFIG_MTK_COMBO_COMM_APO`, which is absent; no writer found in the `.ko`), so this is a **no-op**.
8. Signal handlers: SIGTERM → `ioctl(0x4004a00d, 1)` (bin:0x394c), so the kernel blocks STP TX ("launcher may be killed"). SIGHUP only logs.
9. Main loop (bin:0x2b28-0x2d1e):
   - `persist.mtk.wcn.fwlog.status`: if not "yes", `ioctl(0x8004a01d FW_DBGLOG_CTRL, 0)` (bin:0x2baa; dmesg 17.28 s shows this call from pid `wmt_launcher`); otherwise a `dump_fwemi_log` thread;
   - `persist.mtk.wcn.dynamic.dump` → `ioctl(0x8004a01e, str)` (bin:0x2c6c);
   - `poll(/dev/stpwmt, POLLIN, 2000 ms)`; `read` a command; dispatch over `g_cmd_hdr_table` (`.data` 0x8430: `baud_*`, `open_stp`, `close_stp`, `rst_stp`, `srh_patch`); `write` the reply "ok" / "resp_%d" / "cmd not found".
10. Kernel → launcher commands for BTIF. `wmt_ctrl_ul_cmd` (ko:0xed50) is called by:
    - `wmt_ctrl_patch_search` (ko:0xee88, `"srh_patch"`);
    - `wmt_ctrl_stp_open`/`close` (ko:0xf074/0xf1fc), but only when hifType==0 (UART); with BTIF they call `mtk_wcn_stp_open_btif` directly;
    - `wmt_ctrl_host_baudrate_set` (UART).
    **So on this device the launcher's only runtime duty is `srh_patch`.**
    `mtk_wcn_soc_sw_init` sends it only if the patch number is still 0 (ko:0x1ad80-0x1adb4), which in practice means the first power-on.
    The patch info stays in kernel memory across power cycles and chip resets.

`srh_patch` handler `cmd_hdr_sch_patch` (bin:0x1610). Disassembly: `AS/dis/wmt_launcher.cmd_hdr_sch_patch.txt`. The same algorithm exists in BPI-R2 `stp_uart_launcher.c:640-720`.
1. `ioctl(0x8004a00c GET_CHIP_INFO, 0)` → chip/hw code. The switch maps hw codes (0x279 everest, 0x321/335/337 denali, 0x326 jade, 0x551 olympus, 0x633 rushmore, 0x690 bianco, **0x699 zion**, 0x713 cannon, 0x788 sylvia) and chip ids (…, **0x6739** at bin:0x1cb4) to a ROM prefix.
   For MT6739 it is `"ROMv2_lm"` + `"_patch"` = **`ROMv2_lm_patch`** (bin:0x1bfa/0x17c4-0x17de). Others: `ROMv1`, `ROMv2`, `ROMv3`, `ROMv4`, `ROMv4_be`, or `mt%04x`.
2. `fw_version = ioctl(0x8004a00c, 2)`. The kernel maps arg 2 to `wmt_lib_get_icinfo(3)` = WMTCHIN_FWVER (ko:0x2eeb8).
3. `opendir("/vendor/firmware")`. The path is hard-coded (bin:0x182e); it overwrites the `-p` value.
4. For each entry whose name starts with the prefix:
   - `open`; read 16 bytes (build time) → `persist.mtk.wcn.patch.version`;
   - `lseek(22)`; read bytes 22 and 23 as `ver=(b22<<8)|b23`;
   - **accept if `(ver ^ fw_version) & 0xff == 0`** (bin:0x19a0);
   - read 4 bytes at offset 24: `num=b24>>4` → `ioctl(0x4004a00e SET_PATCH_NUM, num)` (first match only); `seq=b24&0xf`;
   - `ioctl(0x4004a00f SET_PATCH_INFO, &{u32 seq; u8 addr[4]={0,b25,b26,b27}; char name[256]=d_name})`. The name is the **bare file name**.
5. Kernel: `SET_PATCH_NUM` accepts 1..10 (ko:0x2f6bc). `SET_PATCH_INFO` copies a 264-byte struct and requires 1≤seq≤num; after the last one it calls `wmt_lib_set_patch_info` (ko:0x2f750-0x2f888).

The launcher never pushes firmware bytes. The kernel loads them itself (section C).

### B.3 Minimal actions the kernel must perform without the two programs

| # | stock source | in-kernel replacement | status |
|---|---|---|---|
| 1 | loader `SET_CHIP_ID` + `DO_MODULE_INIT` | at `wmt_drv` init (or consys probe): `mtk_wcn_wmt_set_chipid(0x6739)`, `wmt_detect_set_chip_type(0x6739)`, then `mtk_wcn_common_drv_init()`. Drop `sdio_detect`, `/dev/wmtdetect` and the ext-chip ioctls (combo only). | trivial glue; the chip id is already a constant (ko:0x20cc) |
| 2 | launcher `SET_STP_MODE(0x23)` | call `wmt_lib_set_hif(0x23)` (and let the HIF_CONF op run) once, before the first `func_on` | trivial |
| 3 | launcher `SET_LAUNCHER_KILL(0)` | `wmt_lib_set_stp_wmt_last_close(0)`, or rely on the zero-initialised default | trivial |
| 4 | launcher `srh_patch` | replace `wmt_ctrl_patch_search` with an in-kernel search: `firmware_request_nowarn("ROMv2_lm_patch_1_%d_hdr.bin")` for d=0..9 (or a fixed list); parse the 28-byte header; check `hdr[23] == (wmt_lib_get_icinfo(WMTCHIN_FWVER) & 0xff)`; fill `pAtchNum`/`pPatchInfo[seq-1]`; call `wmt_lib_set_patch_num/info`. | **must be coded**, ~100 lines |
| 5 | launcher FW-log / dynamic-dump ioctls; rc coredump write | keep kernel defaults (FW log off, coredump mode 0) | nothing / optional |
| 6 | `service.wcn.driver.ready` → insmod ordering | module dependencies (`wlan_drv_gen2` depends on `wmt_drv`, `wmt_chrdev_wifi`), or built-in initcall order, with #1 done inside `wmt_drv`'s init | nothing |
| 7 | HAL "1"/"STA"/"AP" writes | keep `/dev/wmtWifi` (shell or OpenRC script), or add an autostart module parameter | see G.4 |

---

## C. Firmware loading in the stock modules

### C.1 APIs and call sites [V]

| module | file | API | call site | name source |
|---|---|---|---|---|
| wmt_drv | ROM patches | `request_firmware(&fw, name, NULL)`, retried forever on `-EAGAIN` | `wmt_dev_patch_get` ko:0x2ff14 (`request_firmware` at 0x2ff88), called by `wmt_ctrl_get_patch` ko:0xddb0 (WMT ctrl id 7). Order: `mtk_wcn_soc_patch_dwn` (local fn at ko:0x1a1f8) gets ctrl 26 `GET_PATCH_INFO(seq)`, then 7 `GET_PATCH`, download, then 6 `FREE_PATCH`. | bare name from `SET_PATCH_INFO` (launcher `d_name`). Fallback "def patch name" (`SET_PATCH_NAME`/`wmt_lib_def_patch_name`) is unused on SOC |
| wmt_drv | `WMT_SOC.cfg` | `wmt_dev_patch_get` → `request_firmware` | `wmt_conf_read_file` ko:0x8e78. For chip type 1 the name buffer is cleared and `strncat("WMT_SOC.cfg")` (ko:0x8ebc-0x8ee0, literal at ko:0x9318) | constant |
| wmt_drv | crystal trimming | `wmt_dev_patch_get` | `wmt_ctrl_crystal_triming_get` ko:0xdcf4 | not used on SOC (MT6630 path) **[I]** |
| wmt_drv | existence check | `request_firmware`/`release_firmware` | `wmt_dev_is_file_exist` ko:0x30954 (literal "mt66xx_patch_hdr.bin") | combo |
| wlan_drv_gen2 | Wi-Fi RAM code | `request_firmware(&fw, name, &pdev->dev)`, retried on `-EAGAIN` | `kalFirmwareImageMapping` ko:0x39120 (`request_firmware` at 0x39238) | `"WIFI_RAM_CODE_"` (ko:0x392f4) + `glGetChipInfo` (ko:0x5c108): `"%04x"` for chip ∈ {6570,6571,6580,6735,6752,6755,7623,8127,8163,8167}, else `"SOC"` |
| wlan_drv_gen2 | NVRAM | `filp_open` + `__vfs_read` | `nvram_read` (local, ko:0x4df78) via `kalCfgDataRead[16]` (ko:0x4e16c/0x4e1a0); write `kalCfgDataWrite16` (ko:0x4e1d0) | `/vendor/nvdata/APCFG/APRDEB/WIFI` |
| wlan_drv_gen2 | `wifi.cfg` | `kalReadToFile` (filp_open) | `wlanProbe` (literals at ko:0x37ecc/0x37ee0/0x37ee8) | `/data/misc/wifi.cfg`, `/data/misc/wifi/wifi.cfg`, `/etc/firmware/wifi.cfg` |
| wlan_drv_gen2 | `wifi_fw.cfg` | filp_open | `wlanFwFileCfg` | `/etc/firmware/`, `/vendor/firmware/`, `/data/misc/wifi/wifi_fw.cfg` |

Wi-Fi chip id for the RAM-code name (`glSetHifInfo` ko:0x5be78):
- The `of_device_id` table (`.rodata` 0x6204) has `mediatek,wifi` → data 0 and `mediatek,mt7623-wifi` → 0x7623. The live DT uses `mediatek,wifi` (`kernel7/phase1/live_fdt.dts:2759`).
- With data 0 the driver reads `ioread32(HifRegBaseAddr = ioremap(0x180f0000, 0x5c)) & 0xffff` and maps 0x321/335/337→0x6735, 0x633→0x6570, **0x326/0x551/0x690/0x699→0x6755** (ko:0x5c000-0x5c07c).
  **[I]** On MT6739 this register reads 0x0699, which gives `WIFI_RAM_CODE_6755`, the only RAM code shipped (`vendor_filelist.txt`).

Search path:
- **[V]** The stock kernel `fw_path[]` is only `/lib/firmware/updates/4.4.95+`, `/lib/firmware/updates`, `/lib/firmware/4.4.95+` and `/lib/firmware` (strings in `stock_Image`).
- `CONFIG_FW_LOADER_USER_HELPER(_FALLBACK)=y` (`stock_kernel.config`). The stock `ueventd` serves `/etc/firmware/` and `/vendor/firmware/` (strings in `ramdisk/init`, `ramdisk/sbin/ueventd`). The ueventd fallback is visibly active in pstore l.856 ("ueventd: firmware: could not find firmware for rgx.fw.signed…").
- On mainline, plain files in `/lib/firmware/` are found by the direct loader.

### C.2 Header decodes [V]

Full output: `AS/fw_headers.txt`, from `AS/scripts/decode_fw.py`.

`ROMv2_lm_patch_1_{0,1}_hdr.bin`: 28-byte header `{char date[16]; char plat[4]; u16 hw; u16 sw; u8 info[4]}`, then the patch body. There is no checksum field.

| field | `_1_0` (179 919 B) | `_1_1` (319 752 B) |
|---|---|---|
| 0x00 build time | `20181022143423a\n` | `20181022143423a\n` |
| 0x10 platform | `1746` | `1746` |
| 0x14 hw ver bytes | `8a 00` | `8a 00` |
| 0x16 sw ver bytes | `8a 00` (launcher compares b[23]=0x00 with the low byte of chip FW ver) | same |
| 0x18 info | `22 00 06 00`: num 2, **seq 2**, addr {00,00,06,00} | `21 00 0a f0`: num 2, **seq 1**, addr {00,00,0a,f0} |
| payload | 0x1c.., contains GPS ROM-patch symbol strings (`Patch_GPS_Reroute_*`) | 0x1c.. |

`WIFI_RAM_CODE_6755` (448 480 B): gen2 `FIRMWARE_DIVIDED_DOWNLOAD_T`.
- Header: signature `MTKW`; u4CRC=0x67ba1703, which equals `zlib.crc32(file[8:])` (this is the driver's check, `wlan_lib.c` `wlanAdapterStart`); 4 entries; reserved 0x008d010b.
- Sections: (off 0x50, len 0x2790 → 0x0006a000), (0x27e0, 0x43e0 → 0x0209f800), (0x6bc0, 0x51ef0 → 0xf0003800), (0x58ab0, 0x14d30 → 0xf0056c00). They end exactly at the end of the file.
- Embedded string "Build Time: Date:Jun  4 2021 Time:08:36:07" at 0x6aac0.

`WMT_SOC.cfg` (83 B, CRLF): `coex_wmt_ant_mode=1`, `wmt_gps_lna_pin=0`, `wmt_gps_lna_enable=0`, `co_clock_flag=1`.
- The kernel parses it (`wmt_conf_parse_pair`, key table includes all four plus about 60 others; strings in `AS/strings/wmt_drv.ko.strings` l.1198-1301).
- Key meanings, **[I]** from MTK naming and the consuming code:
  - `coex_wmt_ant_mode` = BT/Wi-Fi antenna configuration sent in the coex init command (`wmt_stp_init_coex`). 1 = shared single antenna.
  - `wmt_gps_lna_pin` / `wmt_gps_lna_enable` = external GPS LNA control pin and enable (exported via `mtk_wmt_get_gps_lna_pin_num` to `gps_drv`). 0/0 = none.
  - `co_clock_flag` = the 26 MHz clock is shared with the PMIC (co-TSX/TCXO) rather than a dedicated crystal. It drives the "co-clock enabled" branch and `osc_type_table` in `mtk_wcn_soc_sw_init` (`AS/dis/wmt_drv.mtk_wcn_soc_sw_init.dis`).

### C.3 Which ROM patch this unit uses

- **[V]** Neither the live dmesg (runtime snapshot) nor the pstore console (console log level only) contains any `[Patch]BuiltTime…`, "patch dwn" or launcher lines.
- **[I]** By the launcher algorithm, both files match the prefix and carry identical version bytes, so they are either both accepted or both rejected.
  Wi-Fi works on stock, so the chip FW-version low byte must be 0x00, and both are loaded: seq 1 `ROMv2_lm_patch_1_1_hdr.bin`, then seq 2 `ROMv2_lm_patch_1_0_hdr.bin`.
- The 03-reference audit notes that the BPI-R2 (MT7623) ROMv2 patches carry the same hw/sw bytes and ids 0x22/0x21, so this is the same CONSYS ROMv2 generation.

---

## D. Module identity and dependencies

Raw output: `AS/deps/*.deps.txt` and `AS/deps/SUMMARY.txt`, from `AS/scripts/deps.py`.
Providers were checked against `kernel7/phase1/stock_kallsyms.txt`. "mainline" = `EXPORT_SYMBOL*` present in `kernel7/src/linux-7.3.6` (index in `AS/sym/mainline_7.3.6_exports.txt`).

| module | modinfo (verbatim highlights) | identity strings | exports / used by |
|---|---|---|---|
| `wmt_drv.ko` (624 548 B) | `parmtype=gWmtDetectMajor:uint`, 2× `license=GPL`, `description=MediaTek MT6620 HIF SDIO Driver`, authors "Zhiguo.Niu & Chaozhong.Liang @ MBJ/WCNSE/SS1", "MediaTek Inc WCN_SE_CS3", 12 `sdio:` aliases (combo chips), `depends=` (none), `vermagic=4.4.95+ SMP preempt mod_unload modversions ARMv7 p2v8` | build path `/home/release/auto_build/MT6739/user/src/alps/out/target/product/sr39_solis2_lite/obj/ETC/wmt_drv.ko_intermediates/LINKED/common_main/...`; `MTK_WMT_DATE` "2013/01/20"; GCC "Linaro GCC 6.3-2017.05" | 78 exports. Used: by `wlan_drv_gen2` 10 (`mtk_wcn_wmt_wlan_reg/unreg`, `_msgcb_reg/unreg`, `_set_wifi_ver`, `_assert_timeout`, `mtk_wcn_set_connsys_power_off_flag`, `mtk_wcn_stp_coredump_start_get`, `mtk_wcn_consys_hw_wifi_paldo_ctrl`, `wmt_lib_get_fwinfor_from_emi`); by `wmt_chrdev_wifi` 2 (`mtk_wcn_wmt_func_on/off`); by `bt_drv` and `gps_drv` 13 each (STP data API, func on/off, ic info, psm, LNA pin, co-clock) |
| `wmt_chrdev_wifi.ko` (11 568 B) | `parmtype=WIFI_major:uint`, `license=Dual BSD/GPL`, `depends=wmt_drv` | 100 % match with `wlan-adaptor@75f01f5` (03-ref) | 3 exports (`register_set_p2p_mode_handler`, `wifi_reset_start`, `wifi_reset_end`), all used by `wlan_drv_gen2` |
| `wlan_drv_gen2.ko` (1 201 848 B) | `license=GPL`, `description=NIC_DESC`, `author=NIC_AUTHOR` (unexpanded macros), `depends=wmt_drv,wmt_chrdev_wifi` | driver version string "11_70_20170324_1_TC10" (printed as `DriVer:%s`); build path `.../wlan_drv_gen2.ko_intermediates/LINKED/{common,mgmt,nic,os/linux/hif/ahb}` | 0 exports |
| `bt_drv.ko` | `parmtype=BT_major:uint`, Dual BSD/GPL, `depends=wmt_drv` | `/dev/stpbt` | – |
| `gps_drv.ko` | `parmtype=GPS_major:uint`, GPL, `depends=wmt_drv` | `/dev/stpgps`; imports MTK `freqhopping_config` | 2 exports |

Undefined-symbol summary (counts):

| module | undef | from stock modules | from kernel | of which not exported by mainline 7.3.6 | MediaTek-pattern names |
|---|---|---|---|---|---|
| wmt_drv | 224 | 0 | 212 (+12 data symbols, absent from kallsyms because `KALLSYMS_ALL` is off) | 55 | 28 |
| wmt_chrdev_wifi | 23 | 2 | 18 (+3 data) | 3 (`__class_create`, `__memzero`, `printk`): API churn only | 0 |
| wlan_drv_gen2 | 216 | 13 | 194 (+9 data) | 46 | 10 |
| bt_drv / gps_drv | 47 / 44 | 13 / 13 | 32 / 29 | 9 / 8 | 0 (+`freqhopping_config` in gps) |

Non-mainline (MediaTek / Android-vendor) kernel APIs, flagged:
- **wmt_drv**:
  - BTIF: `mtk_wcn_btif_{open,close,write,rx_cb_register,wakeup_consys,dpidle_ctrl,loopback_ctrl,dbg_ctrl,parser_wmt_evt}`;
  - `connectivity_export_{pmic_read_interface,pmic_config_interface,pmic_set_register_value,clk_buf_ctrl,mmc_io_rw_direct,show_stack,dump_thread_state}`;
  - conn_md: `mtk_conn_md_bridge_{reg,unreg,send_msg}`;
  - AEE: `aee_kernel_warning_api`, `aee_kernel_dal_api`, `aed_combo_exception_api`;
  - `emi_mpu_set_region_protection`, `rtc_gpio_enable_32k`;
  - `wmt_export_platform_bridge_{register,unregister}`, `wmt_export_mtk_wcn_cmb_sdio_disable_eirq`, `wmt_export_mtk_wcn_sdio_irq_flag_set`;
  - data: `gConEmiPhyBase`, `gConEmiSize`, `wifi_irq`, `mtk_wcn_cmb_sdio_pm_cb/_data`;
  - Android/old APIs: `wakeup_source_prepare/drop/add/remove`, `do_gettimeofday`, `init_timer_key`, `of_get_named_gpio_flags`, `__genl_register_family` (family "STP_DBG"), `fb_register_client` (still exported in mainline).
- **wlan_drv_gen2**:
  - `aee_kernel_warning_api`, `connectivity_export_show_stack`, `connectivity_export_tracing_record_cmdline`, `emi_mpu_set_region_protection` (in `HifPdmaInit`), `gConEmiPhyBase`;
  - `spm_resource_req`, `mt_ppm_sysboost_freq` (`kalBoostCpu`), `set_logtoomuch_enable`;
  - `kallsyms_lookup_name` (MET profiling only), `sched_setscheduler`;
  - `__vfs_read`/`__vfs_write`/`vfs_read`/`vfs_write` (NVRAM, cfg files);
  - old cfg80211 / net APIs: `cfg80211_connect_result`, `cfg80211_roamed_bss`, `__ieee80211_get_channel`, `netif_rx_ni`, and others.
- No `mt_boot`/`get_boot_mode`, `nvram` kernel API or `early_suspend` imports in the three Wi-Fi modules **[V]**. The FB notifier is the only screen-state hook.

Skyroam/SIMO-specific modifications **[V]**:
- `wlan_drv_gen2` has `customer_specific_tag_{open,read,write,release}` (`/proc/net/wlan/customer_specific_tag`, write ≤512 bytes, then `bss_set_customer_specific_tag`) and `bss_{set,get}_customer_specific_tag`. The stored value is consumed by `bssUpdateBeaconContent`.
  The 03-ref audit found these 6 functions absent from MediaTek's source.
- **[I]** It alters AP beacon content for Skyroam's hotspot.
- No other unusual strings or hooks, and nothing imported by or from `bwlist.ko`/`http_redirect.ko`. Those two use only netfilter, procfs and `filp_open`, and `bwlist` exports just `hex_printout`.

---

## E. Wi-Fi NVRAM, calibration and MAC address

### E.1 How the driver gets NVRAM [V]

- Path: `/vendor/nvdata/APCFG/APRDEB/WIFI`, read by `filp_open` in the kernel (ko:0x4df78), 2 bytes at a time (`kalCfgDataRead16`) or in bulk (`kalCfgDataRead`). There is no ioctl or WMT call, and `WIFI_CUSTOM` is never read by the driver.
- `nvram_daemon` only makes sure the file exists. `NVRAM_WIFI` (bin:0x1e08) runs `NVM_GetFileDesc` on the WIFI and WIFI_CUSTOM LIDs; libnvram restores them from the BinRegion or from the defaults.
  It also reads 0xc5 (`ucSupport5GBand`) and 0x106 (`ucEnable5GBand`) to set `ro.wlan.mtk.wifi.5g`.
- Load at probe (`glLoadNvram` inlined into `wlanProbe` ko:0x373ac-0x375f8):
  - offset 0 readable → `fgNvramAvailable`;
  - MAC = offsets 4..9; country = 0x0a;
  - `rTxPwr` 0x0c..0x33; `aucEFUSE` override 0x34..0xc3;
  - `ucTxPwrValid`/`ucSupport5GBand` 0xc4/0xc5; band-edge 0xc6..0xc9; reg-channel map 0xca/0xcb (+ subbands 0xcc.. if map==2);
  - 0xfc/0xfe; bw20 0x104/0x105; `ucEnable5GBand` 0x106; RSSI compensation 0x108..0x10b; 200 bytes at 0x10c; 1 byte at 0x1d4.
- `wlanLoadManufactureData` (ko:0x3ee0):
  - requires, via `kalGetConfigurationVersion` (ko:0x3c0c4), the own versions at offsets 0 and 0x100 to be non-zero and the peer versions at offsets 2 and 0x102 to be ≤0x200 (ko:0x3f88-0x3fb4); otherwise it returns 0xc0000001, and the caller (`wlanAdapterStart` ko:0x552c) ignores that;
  - if the u16 at 0xfa is ≥1024, it reads 1024 bytes and sends them to the firmware as **CMD 0xEF** (ko:0x4058);
  - then applies TX power (`nicUpdateTxPower`), band edge and domain.
- MAC (`kalRetrieveNetworkAddress` ko:0x3af40): a host override (`wifi.cfg` key `MacAddr`, parsed in `wlanCfgApply` ko:0x81cc) wins; else the NVRAM copy cached at probe; else the NVRAM is re-read.
  `wlanUpdateNetworkAddress` (ko:0x2e84): if there is no address, or it is all-zero or broadcast → efuse MAC if valid ("Using embedded MAC address"), else **`00:08:22` + 3 bytes of `jiffies_to_msecs()`** (ko:0x2f74-0x2fa0). That address is different on every boot.
- Country: NVRAM 0x0a. It can be overridden by `wifi.cfg` `Country`, `/proc/net/wlan/country` (`procCountryWrite`), the vendor nl80211 command or the private `DRIVER COUNTRY`. **No cfg80211 `reg_notifier`** is registered.
- Missing NVRAM: the driver still starts, without the NVRAM push. TX power and band limits come from firmware defaults (plus efuse), country is the driver default, and the MAC follows the efuse/random rule above.

### E.2 What `dump/nvram.img` contains [V]

Output: `AS/nvram_layout.txt`, from `AS/scripts/nvram_layout.py`. No values are printed.

- MTK BinRegion layout:
  - header u32 0x00 = table end (0x5584), u32 0x04 = data size (0x6b6eb), 51 + 28 entries;
  - 156 table entries of 0x8c bytes from 0x34 (`{…, u32 off @+0x10, u32 size @+0x14, char path[116] @+0x18}`);
  - **data base 0x20000**.
  The base is proven: the FG record holds, at +20, the fuel-gauge `car_tune_value` that the stock console prints ("nvram_car_tune_value : N"; value not reproduced here).
- `/vendor/nvdata/APCFG/APRDEB/WIFI`: data offset 0x3c → image offset **0x2003c**, 0x402 bytes = 1024-byte record + 2 trailer bytes (every entry has size+2).
  Versions: Part1Own 0x010d, Part2Own 0x0001, ext size 1024. `ucTxPwrValid`=1, 5G supported and enabled. Country = 0.
  MAC at record+4 (image 0x20040), 6 bytes: unicast, globally administered, not the MTK 00:08:22 OUI. **Value redacted.**
- **The 1024-byte record equals the project default in `vendor/lib/libcustom_nvram.so` @0x1290c byte-for-byte, except 0x4-0x9 (the MAC).**
  So there is no per-unit Wi-Fi calibration in NVRAM. **[I]** Per-unit RF trim lives in the MT6625 A-die efuse, which the firmware applies itself.
- `WIFI_CUSTOM`: 6 bytes (4+2) at 0x20000. `BT_Addr` (BT MAC, redacted) at 0x2043e.
- A second copy of the name table is at 0x440000, and `FileOp_BackupToBinRegion_All` status markers are at 0x4c0000-0x4e0000.
- `proinfo.img` contains no copy of the Wi-Fi MAC (compared byte-wise, no match).
- MAC provenance **[I]**: `system/bin/wifi_prov` (Skyroam) reads the WIFI record via `NVM_GetFileDesc`, writes it back ("write wifi addr:%02x…") and calls `FileOp_BackupToBinRegion_All`. This is inferred from imports and strings only.

### E.3 What a mainline port needs

See G.5. In short: ship a 1024-byte NVRAM blob, which is the project default and not device-unique, and inject the per-unit MAC.
The MAC can come from DT `local-mac-address`/`mac-address`, an nvmem cell, or a one-time extract from the `nvram` partition (BinRegion offset 0x20040).
Never run without a MAC source, because the random 00:08:22 MAC changes on every boot.

---

## F. Userspace interface beyond nl80211

| interface | provider | used by (stock) | needed on Alpine/Debian? |
|---|---|---|---|
| `/dev/wmtWifi` write `0/1/A/P/S` | wmt_chrdev_wifi | libwifi-hal | **yes** (power and mode), unless replaced by autostart |
| `/dev/stpwmt` ioctls + read/write command channel | wmt_drv | wmt_launcher; `stp_dump3` (raw ioctl 10/11 at bin:0x20bc/0x1fbc, coredump); `wmt_loopback`; `wmt_concurrency` | no, after G.2 |
| `/dev/wmtdetect` | wmt_drv | wmt_loader | no |
| genl family `STP_DBG` | wmt_drv `stp_dbg_nl_init` | stp_dump3 (FW log and coredump) | optional |
| raw netlink proto 17 | wmt_drv `bgw_init_socket` | BGW desense daemon (not present) | no (17 is unused in mainline) |
| `/proc/driver/wmt_dbg`, `/proc/driver/wmt_aee` | wmt_drv | init (coredump mode), debugging | optional |
| `/proc/net/wlan/{dbgLevel,TxDoneCfg,autoPerfCfg,country,customer_specific_tag,wlanThermo,cmdDebug,setCAM,cfg}`; MET `met_ctrl`/`met_port` | wlan_drv_gen2 (`procInitFs`, `procCreateFsEntry`, `cfgCreateProcEntry`, `kalMetInitProcfs`) | debug; country; Skyroam tag | `country` is useful (G.5); the rest are optional |
| WEXT handlers and private ioctls (`priv_set_int(s)`, `priv_get_struct`, …; `SIOCDEVPRIVATE+1` "DRIVER" commands via `priv_support_driver_cmd`); `mtk_p2p_wext_*` | wlan_drv_gen2 (`wlanDoIOCTL`, `p2pDoIOCTL`) | Android framework (`DRIVER` commands from the vendor supplicant), iwpriv | no |
| nl80211 testmode (`mtk_cfg80211_testmode_*`, `mtk_p2p_cfg80211_testmode_*` incl. hotspot block/config) and vendor commands (gscan/hotlist, llstats, roaming, RSSI monitor, keep-alive, set band/country) | wlan_drv_gen2 | Android Wi-Fi HAL, MTK hostapd HIDL | no |
| `ampc0` char dev / BOW netdev (`glRegisterAmpc`, `kalInitBowDevice`) | wlan_drv_gen2 | BT-over-Wi-Fi (high speed) | no |
| `inetaddr` notifier | wlan_drv_gen2 `netdev_event` | ARP/IP offload | transparent |

Vendor `wpa_supplicant` / `hostapd`:
- `hw/init.connectivity.rc`:
  ```
  /vendor/bin/hw/wpa_supplicant -iwlan0 -Dnl80211 -c/data/misc/wifi/wpa_supplicant.conf -I/vendor/etc/wifi/wpa_supplicant_overlay.conf -N
      -ip2p0 -Dnl80211 -c/data/misc/wifi/p2p_supplicant.conf -e/data/misc/wifi/entropy.bin -I/vendor/etc/wifi/p2p_supplicant_overlay.conf
      -O/data/misc/wifi/sockets -g@android:wpa_wlan0
  ```
  Socket `wpa_wlan0`, disabled and started by the framework.
- Configs:
  - `wpa_supplicant.conf`: `ctrl_interface=wlan0`, `update_config=1`, WPS device strings, `p2p_no_group_iface=1`, `driver_param=use_p2p_group_interface=1`, `hs20=1`;
  - `wpa_supplicant_overlay.conf`: `p2p_disabled=1`, `wowlan_triggers=disconnect`;
  - `p2p_supplicant_overlay.conf`: `p2p_search_delay=50`, `bss_expiration_scan_count=1`.
- `hostapd.android.rc`: `hostapd -e /data/misc/wifi/entropy.bin /data/misc/wifi/hostapd.conf` (generated by the framework, `wifi.tethering.interface=ap0`, `system/build.prop:70`).

Conclusion **[V]/[I]**:
- Stock distro `wpa_supplicant -Dnl80211 -i wlan0` (STA) and `hostapd -Dnl80211` (`interface=ap0`) should be sufficient. The driver implements cfg80211 scan/connect/disconnect/keys/PMKSA on `wlan0`, and start_ap/stop_ap/change_beacon/stations on the P2P wiphy. The stock userspace itself uses `-Dnl80211`.
- What is vendor-specific:
  1. Power and mode must be set through `/dev/wmtWifi` first. `ap0`/`p2p0` cannot be created via nl80211, because neither wiphy has `add_virtual_intf`, and AP mode exists only on the second wiphy.
  2. The Android "DRIVER" private commands, testmode and vendor commands are not needed.
  3. Regulatory: the driver has no `reg_notifier`, so `iw reg set` does not reach the firmware. Set the country via NVRAM, `wifi.cfg`, `/proc/net/wlan/country`, or add a notifier in the port.

---

## G. Design proposal: Android-free path (mainline 7.3.6)

### G.1 Replace `wmt_loader`

- In the ported `wmt_drv`, at module init or in the `mediatek,mt6739-consys` probe, call:
  `mtk_wcn_wmt_set_chipid(0x6739); wmt_detect_set_chip_type(0x6739); mtk_wcn_common_drv_init();`.
  This is exactly what ioctls 0x40047701 + 0x80047704 do.
- Chip id source: the existing constant in `consys_soc_chipid_get()`, or the DT compatible. Hardware probing is not required.
- Drop `/dev/wmtdetect`, `sdio_detect` and the ext-chip / SDIO-autok ioctls (combo only). Drop the `/proc/driver/wmt_*` chown (Android permissions).
- The property gate becomes module dependency order (`wlan_drv_gen2` → `wmt_chrdev_wifi` → `wmt_drv`), or initcall order if built in.
- Stock support: the logic exists. **Must code:** about 10 lines of glue.

### G.2 Replace `wmt_launcher`

1. `SET_STP_MODE`: call `wmt_lib_set_hif(0x23)` from init. If it is called before `wmt_lib_init` completes, make sure the `WMT_OPID_HIF_CONF` op still runs. **Must code** (trivial).
2. `srh_patch`: replace the body of `wmt_ctrl_patch_search()`. Do not send the uevent-style `wmt_ctrl_ul_cmd`. Instead:
   - prefix table: 0x6739 → `ROMv2_lm_patch`. Keep the launcher's full table if other SoCs matter;
   - `fwver = wmt_lib_get_icinfo(WMTCHIN_FWVER)`;
   - for d=0..9: `firmware_request_nowarn(&fw, "<prefix>_1_%d_hdr.bin", dev)`. If found and `fw->size>28` and `fw->data[23]==(fwver&0xff)`: `num=data[24]>>4`, `seq=data[24]&0xf`, `addr={0,data[25..27]}`;
   - fill `pPatchInfo[seq-1]` and `pAtchNum`, then `wmt_lib_set_patch_num()` / `wmt_lib_set_patch_info()`;
   - return 0, so `mtk_wcn_soc_sw_init` proceeds to `mtk_wcn_soc_patch_dwn` unchanged.
   A simpler and fully deterministic alternative is a fixed table for this board (two entries, from C.2), selectable by a module parameter.
   **Must code** (~100 lines). Everything downstream (download, address command, `request_firmware`) is stock.
3. `WMT_SOC.cfg`: no launcher involvement. `wmt_conf_read_file` already requests it. Stock support: **yes**.
4. Long-running duties: none needed. Whole-chip reset re-download reuses the patch info already held in kernel memory.
   FW-log and dynamic-dump stay at kernel defaults. Coredump mode 0 is the default (`/proc/driver/wmt_dbg "0x15 0"` on stock).
   Optional: keep the `STP_DBG` genl family for a future `stp_dump`-like tool.
5. `LPBK_POWER_CTRL` / FB notifier: drop the FB notifier, or keep it inert. CONSYS then powers on at the first `func_on(WIFI)`, which is triggered from userspace after the rootfs is mounted, so `request_firmware` works without an initramfs copy.

### G.3 Firmware files under `/lib/firmware`

Option 1 (zero code change, recommended for the first bring-up): flat names exactly as requested by the stock code.
```
/lib/firmware/WMT_SOC.cfg
/lib/firmware/ROMv2_lm_patch_1_0_hdr.bin
/lib/firmware/ROMv2_lm_patch_1_1_hdr.bin
/lib/firmware/WIFI_RAM_CODE_6755
```
Option 2 (cleaner): one prefix macro `"mediatek/mt6739/"` applied in `wmt_dev_patch_get`, `wmt_conf_read_file`, the new patch search and `kalFirmwareImageMapping`. Add the NVRAM blob (G.5) and an optional `wifi.cfg` in the same directory.

Port notes:
- `wmt_dev_patch_get` and `kalFirmwareImageMapping` loop forever on `-EAGAIN`. Bound them.
- Pass a real `struct device` instead of `NULL`.
- Keep `CONFIG_FW_LOADER_USER_HELPER_FALLBACK=n`, so that probing absent patch names does not block for 60 s each.
- `WMT_SOC.cfg` has CRLF line endings and works as-is on stock. Keep the parser tolerant.

### G.4 Switching Wi-Fi on

- Keep `/dev/wmtWifi`. Stock code works unchanged. Distro glue, for example an OpenRC script or ifupdown `pre-up`:
  - STA: `printf 1 > /dev/wmtWifi`, wait for `wlan0`, start `wpa_supplicant -Dnl80211 -iwlan0`;
  - AP: `printf 1 > /dev/wmtWifi; printf A > /dev/wmtWifi`, wait for `ap0`, start `hostapd -Dnl80211` with `interface=ap0`;
  - off: `printf 0 > /dev/wmtWifi`.
  devtmpfs creates the node (root-owned). Static major 153 can stay, or switch to `alloc_chrdev_region`.
- Optional additions (must code): module parameter `wifi_autostart=1` calling `mtk_wcn_wmt_func_on(WMTDRV_TYPE_WIFI)` after init, so `wlan0` exists at boot; an rfkill device mapping to func on/off; later, `add_virtual_intf`/`del_virtual_intf` on the P2P wiphy mapped to the existing p2p-mode handler, so `iw` and hostapd can create `ap0` themselves.

### G.5 NVRAM and MAC

- Replace `nvram_read`/`nvram_write` (`filp_open` + `__vfs_read`; not possible as-is on mainline) with a blob loaded once at probe:
  `request_firmware("mediatek/mt6739/wifi_nvram.bin")`, 1024 bytes, cached in `prGlueInfo`. `kalCfgDataRead[16]` reads from the cache. `kalCfgDataWrite16` / `wlanoidSetNvramWrite` become cache-only.
  The blob is the project default (`libcustom_nvram.so` @0x1290c, 1024 B, not device-unique) or the unit's own record. **Must code.**
- MAC precedence (must code):
  1. DT `local-mac-address`/`mac-address` or an nvmem cell on the `mediatek,wifi` node (`of_get_mac_address`);
  2. bytes 4..9 of the blob, if non-zero, unicast and not all-FF;
  3. efuse ("embedded"), which is stock behaviour.
  Never use the random 00:08:22 fallback silently: warn loudly or refuse to register the netdev.
  Ship a one-time extraction tool that parses the BinRegion of the eMMC `nvram` partition (table at 0x34, stride 0x8c, data base 0x20000, WIFI entry at data offset 0x3c, MAC at +4) and writes either the blob or a DT overlay `local-mac-address`.
  **[I]** `ip link set wlan0 address …` may also work (`eth_mac_addr`/`kalUpdateMACAddress` exist), but the firmware-side address is set at adapter start.
- TX power and regulatory: with the default blob, the stock-tuned TX table and the 5 GHz flags are pushed via CMD 0xEF, as on stock.
  Set the country explicitly through the blob byte 0x0a, `/proc/net/wlan/country` or `wifi.cfg`, or add a `reg_notifier` that calls `wlanoidSetCountryCode`.
- `wifi.cfg` / `wifi_fw.cfg` paths (`/data/misc/…`, `/etc/firmware/…`): convert them to optional `request_firmware` files, or leave them. Absent files are harmless.

### G.6 Other port notes from this audit

- Static majors 154, 190, 191, 192 and 153: switch to dynamic allocation. devtmpfs creates the nodes.
- Drop: `kalBoostCpu` (`spm_resource_req`, `mt_ppm_sysboost_freq`), MET (`kallsyms_lookup_name`), AEE calls (→ `WARN`), BGW netlink 17, the Skyroam `customer_specific_tag` (hostapd `vendor_elements` can do the same if needed), and WEXT/private ioctls.
- Keep `register_set_p2p_mode_handler` / `wifi_reset_start/end` (chrdev ↔ wlan) and the WMT msgcb (whole-chip reset).

---

## H. Verified vs inferred

| # | statement | status | evidence |
|---|---|---|---|
| 1 | `wmt_loader` ioctl sequence and arguments; no module loading; properties set | **V** | bin:0xa68-0xfc0; no `init_module` relocation; pstore l.821-839 |
| 2 | kernel handlers for all `/dev/wmtdetect` ioctls | **V** | ko:0x8c0-0xa6c |
| 3 | SOC chip id 0x6739 hard-coded in the kernel | **V** | ko:0x20cc |
| 4 | launcher SOC path: `SET_STP_MODE(0x23)`, `LAUNCHER_KILL(0)`, LPBK thread, log knobs, command loop | **V** | bin addresses in B.2 + kernel cases (`AS/ioctl_tables.txt`) |
| 5 | `always_pwr_on_flag`=0, so launcher LPBK power-on is a no-op | **V** (default 0, no store found) / **I** (no runtime writer) | ko:0x2f158; `.bss` 0x4d930; ref `wmt_dev.c:126-128` |
| 6 | only `srh_patch` is sent to the launcher with BTIF | **V** | ko:0xf074 (hifType check), ko:0xee88 |
| 7 | patch selection algorithm and struct layout (264 B) | **V** | bin:0x1610-0x1cde; ko:0x2f6bc-0x2f888; BPI-R2 source |
| 8 | both ROM patches downloaded on this unit (1_1 then 1_0) | **I** | header bytes identical; no log line |
| 9 | `WMT_SOC.cfg` requested by the kernel for SOC | **V** | ko:0x8ebc-0x8f4c |
| 10 | Wi-Fi RAM code name built from `"WIFI_RAM_CODE_"` + `"%04x"` | **V** | ko:0x391dc-0x39238, ko:0x5c108 |
| 11 | MT6739 HIF register yields 0x699, giving `_6755` | **I** | mapping at ko:0x5c070; only `_6755` shipped; Wi-Fi works on stock; consys chip-id poll expects 0x699 (ko:0x2640, 02-soc report) |
| 12 | stock kernel fw search path and ueventd fallback dirs | **V** | `stock_Image`, `stock_kernel.config`, `ramdisk/init` strings, pstore l.856 |
| 13 | firmware header decodes, WIFI CRC | **V** | `AS/fw_headers.txt` |
| 14 | meaning of the `WMT_SOC.cfg` keys | **I** | names + consuming code |
| 15 | `/dev/wmtWifi` command semantics; HAL writes 1/0/STA/AP/P2P | **V** | ko:0x274-0x7b0; libwifi-hal bin:0xd6c1-0xd9e8, table 0x15b14 |
| 16 | STA start sends "1" then "STA" (creates p2p0) | **I** | AOSP 8.1 HAL flow; strings present |
| 17 | wiphy interface modes 0x306 / 0x30c; no `add_virtual_intf` | **V** | ko:0x38aa4, ko:0x52fac; symbol list |
| 18 | NVRAM path, read API, offsets, CMD 0xEF push, missing-NVRAM behaviour, random-MAC fallback | **V** | ko addresses in E.1 |
| 19 | `nvram.img` layout; WIFI record = default except MAC | **V** | `AS/nvram_layout.txt` |
| 20 | per-unit RF calibration is in efuse, not NVRAM | **I** | consequence of #19 |
| 21 | `wifi_prov` provisions the MAC into NVRAM | **I** | imports/strings only |
| 22 | first CONSYS power-on at ~7.2 s triggered by FB unblank | **I** | timing + `wmt_fb_notifier_callback` / ref source |
| 23 | Skyroam additions limited to `customer_specific_tag`; bwlist/http_redirect independent | **V** (symbols) / **I** (purpose) | `AS/deps/*`, 03-ref |
| 24 | dependency lists and non-mainline flags | **V** | `AS/deps/*` |
| 25 | `stp_dump3` uses raw ioctl 10/11 on `/dev/stpwmt` | **V** | `AS/dis/stp_dump3.anno.txt` bin:0x1fbc/0x20bc/0x2a06 |

---

## I. Open questions

1. What is the chip FW/ROM version (`wmt_lib_get_icinfo(WMTCHIN_FWVER)`) on this unit? This confirms patch acceptance (low byte must be 0x00). Print it on the first mainline boot.
2. Does the MT6625 efuse hold a valid MAC ("Using embedded MAC address")? This decides how dangerous a missing NVRAM is.
3. Does the HIF register at 0x180f0000 (low 16 bits) read 0x0699 on MT6739? Supporting evidence:
   - `polling_consys_chipid` (ko:0x2640) expects 0x699 at MCU 0x18070008;
   - `02-soc-dependencies.md` §32/§473 reaches the same conclusion;
   - the stock pstore line 896 shows one poll read of 0x00000000 during power-on.
   Not yet observed live. Alternatively add a `mediatek,mt6739-wifi` compatible with data 0x6755.
4. Does the firmware's built-in TX-power default differ from the project NVRAM table? Is the CMD 0xEF NVRAM push needed for regulatory-correct power, or only for 5 GHz enable and band edge? The recommendation is to always push it.
5. Which regulatory domain applies with country=0 in NVRAM? Is `procCountryWrite` sufficient, or is a `reg_notifier` needed for distro tools?
6. Is there any runtime writer of `always_pwr_on_flag` (for example via `/proc/driver/wmt_dbg`)? None was found statically.
7. The nvdata partition was not dumped. Assumed: the live `/vendor/nvdata/APCFG/APRDEB/WIFI` equals the BinRegion copy, which is the restore source.
8. Order and timing of the stock wlan `insmod` relative to the launcher's `SET_STP_MODE`: not visible in the logs. It matters only if the port lets `func_on` race the HIF setup.
9. Firmware redistribution terms for `ROMv2_*`, `WIFI_RAM_CODE_6755` and the NVRAM default (MediaTek proprietary). Keep them device-local.

---

## J. Artefacts (`wifi7/phase1/analysis-stack/`)

| path | content |
|---|---|
| `scripts/annodis.py` | capstone Thumb/ARM annotator for stripped Android binaries (PLT veneers, literals, strings) |
| `scripts/ko_anno.py` | adds string/symbol names to `objdump -dr` literal-pool relocations of `.ko` files |
| `scripts/ioctl_tree.py` | decodes GCC compare-tree `switch(cmd)` in a `.ko` function |
| `scripts/minidebug.py` | extracts `.gnu_debugdata` (xz) symbol tables |
| `scripts/decode_fw.py` | firmware header decoder → `fw_headers.txt` |
| `scripts/deps.py` | symbol provider and mainline-export report → `deps/` |
| `scripts/nvram_layout.py` | BinRegion parser, values redacted → `nvram_layout.txt` |
| `ioctl_tables.txt` | all ioctls and commands with userspace call site and kernel handler |
| `boot_timeline_evidence.txt` | relevant pstore console lines + decoded ioctl numbers |
| `fw_headers.txt`, `nvram_layout.txt` | decoded headers; NVRAM structure (no values) |
| `deps/*.deps.txt`, `deps/SUMMARY.txt` | exports and imports by provider, mainline and MTK flags |
| `dis/*.ko.dis`, `dis/*.ko.anno.dis` | full module disassembly (raw / annotated) |
| `dis/wmt_drv.WMT_unlocked_ioctl.{dis,cases.txt}`, `dis/wmt_drv.mtk_wcn_soc_sw_init.dis`, `dis/wmt_chrdev_wifi.WIFI_write.dis`, `dis/wlan.kalFirmwareImageMapping.dis` | key kernel functions |
| `dis/wmt_loader.main.anno.txt`, `dis/wmt_launcher.anno.txt`, `dis/wmt_launcher.cmd_hdr_sch_patch.txt`, `dis/libwifi-hal.driverctl.anno.txt`, `dis/stp_dump3.anno.txt` | annotated userspace |
| `minidebug/*.syms` (+ `.dbg`) | recovered local symbol tables of userspace binaries |
| `sym/*`, `strings/*` | nm, readelf, section headers, strings of the modules and binaries; `sym/mainline_7.3.6_exports.txt` |
| `venv/` | local Python venv (capstone, pyelftools) |
