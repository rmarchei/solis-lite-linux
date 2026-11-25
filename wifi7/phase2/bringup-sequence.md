# Wi-Fi bring-up on the Solis Lite (MT6739 CONSYS) — command sequence

> **Derived from the code of branch `wifi` (tip 2b280819b, audit fixes integrated as patches 0107-0133; lines
> marked *(fix-wlan)* describe behaviour added by the Wi-Fi audit fixes 0125-0131), never run on the device.**
> Log strings are quoted from the sources; dmesg prefixes may differ slightly (`[MTK-WIFI]`, `[WMT-...]`, and the
> gen2 format `<function>:(<MODULE> <CLASS>) <text>`).

## 0. Prerequisites

- Kernel built from branch `wifi` in `out/build-arm` with `wifi7/build.sh` (it sources `wifi7/env.sh`, configures with
  `solis_defconfig solis_wifi.config` and exports `LOCALVERSION=`; without that, `setlocalversion` appends `+` and the
  release is no longer `7.3.6-solis-wifi7`, so the modules would not match the module directory below).
  Artefacts: `$W7/out/boot` (`zImage`, `mt6739-skyroam-solis-lite-wifi.dtb`, `System.map`, config) and
  `$W7/out/modules/lib/modules/7.3.6-solis-wifi7/` (`btif.ko`, `mtk_wcn_mainline.ko`, `wmt_drv.ko`,
  `wmt_chrdev_wifi.ko`, `wlan_drv_gen2.ko`, `zlib_deflate.ko`); copy the module tree to the target and run
  `depmod -a`. Boot with `mt6739-skyroam-solis-lite-wifi.dtb` (CONSYS node enabled).
- Firmware tree, staged in `$W7/out/firmware/lib/firmware` (`wifi7/tools/stage-firmware.sh`, see
  `tools/README-firmware.md`); on the target:
  ```
  /lib/firmware/mediatek/mt6739/WMT_SOC.cfg
  /lib/firmware/mediatek/mt6739/ROMv2_lm_patch_1_0_hdr.bin
  /lib/firmware/mediatek/mt6739/ROMv2_lm_patch_1_1_hdr.bin
  /lib/firmware/mediatek/mt6739/WIFI_RAM_CODE_6755
  /lib/firmware/mediatek/mt6739/nvram/WIFI          (1024 or 1026 bytes; required)
  ```
  Optional: `mediatek/mt6739/wifi.cfg`, `mediatek/mt6739/wifi_fw.cfg`.
- MAC address: preferably `local-mac-address`/`mac-address` (or an nvmem cell) in the DT `mediatek,wifi` node, or
  the unit MAC in bytes 4..9 of `nvram/WIFI`; otherwise the efuse address, else a random one per start.
- User space: `iw`, `wpa_supplicant`, `hostapd`, a DHCP client; `wireless-regdb` (signed `regulatory.db`).

## 0a. Read-only pre-check of the boot-chain state (before the first `echo 1`)

CONSYS runs from the PMIC 26 MHz buffer XO_EXTBUF2 (XO_WCN). Mainline has no clock-buffer driver and never
programs it; the port relies on the preloader having left it on (phase1/02-soc-dependencies.md §4.3, §12
item 8). Check it, and the other boot-chain assumptions, before anything touches the CONN block - with the buffer
off, the chip ID never reads 0x0699 and the first power-on fails (soc-glue-notes §8, inferred); that the chip-ID
read of an unclocked CONSYS stalls the bus instead cannot be excluded.

Use the **in-kernel pre-flight report** (67795daf9, patch 0124; launcher line 2b280819b, patch 0133). The consys
probe prints it read-only before its first write. In the pre-flight-only mode
(`mtk_wcn_mainline.preflight_only=1`) the stack then writes nothing: the consys probe stops after the report,
the BTIF probe returns -ENODEV, and every CONSYS power-on and Wi-Fi function-on is refused. `WMT_SOC.cfg` must
already be installed: `wmt_drv` reads it at module init, before the consys probe. The parameter cannot go on the
kernel command line, because this kernel uses `CONFIG_CMDLINE_FORCE=y`.

```sh
modprobe mtk_wcn_mainline preflight_only=1
cat /sys/module/mtk_wcn_mainline/parameters/preflight_only   # Y
modprobe wmt_drv          # pulls in btif (stays unbound); the consys probe prints the report
dmesg | grep -e '\[CONSYS preflight\]' -e 'pre-flight'
rmmod wmt_drv btif mtk_wcn_mainline
```

The report, as the code prints it (`mtk_wcn_mainline_consys_preflight()` in `drivers/misc/mediatek/mtk_wcn_mainline.c`):

```
[CONSYS preflight] ---- begin (read only, before the first CONSYS write); pre-flight mode: nothing will be written ----
[CONSYS preflight] PMIC 0x788 DCXO_CW00 = 0x%04x: XO_EXTBUF2_MODE as [4:3] = %u, as [5:3] = %u; bit 5 (XO_EXTBUF2_EN_M) = %u
[CONSYS preflight] PMIC 0x44a = 0x%04x: RG_SRCLKEN_IN3_EN (bit 0) = %u
[CONSYS preflight] SPM 0x000 POWERON_CONFIG_EN = 0x%08x: bit 0 = %u
[CONSYS preflight] SPM 0x180 = 0x%08x, 0x184 = 0x%08x: CONN ack bit 1 = %u / %u
[CONSYS preflight] SPM 0x32c CONN_PWR_CON = 0x%08x: bits[4:0] = 0x%02x (RST_B %u, ISO %u, PWR_ON %u, PWR_ON_2ND %u, CLK_DIS %u), bits[15:8] = 0x%02x
[CONSYS preflight] TOPRGU 0x18 SWSYSRST = 0x%08x: bit 12 (CONN MCU reset) = %u
[CONSYS preflight] INFRACFG_AO 0x380 EMI remap = 0x%08x
[CONSYS preflight] INFRACFG_AO 0x228 TOPAXI_PROTECTSTA1 = 0x%08x: CONN bits 13/14 = %u/%u
[CONSYS preflight] PMIC 0x%04x = 0x%04x: %s (bit %u) = %u        (0x1a58, 0x1a5a, 0x1b1e, 0x1b24, 0x1b8a, 0x1b90)
[CONSYS preflight] regulator %s: enabled %d, %d uV               (vcn18, vcn28, vcn33_bt, vcn33_wifi)
[CONSYS preflight] ---- end ----
```

Expected values (inferred from the stock analysis, phase1/02-soc-dependencies.md; a value that differs also prints
a `[CONSYS preflight] MISMATCH: ...` warning):

| Line | Expected | MISMATCH line starts with | Action if it appears |
| :-- | :-- | :-- | :-- |
| PMIC 0x788 | `XO_EXTBUF2_MODE as [4:3] = 3` (value & 0x18 = 0x18); bit 5 recorded | `XO_WCN expected on from the preloader ...` | stop |
| PMIC 0x44a | `RG_SRCLKEN_IN3_EN (bit 0) = 1` | `RG_SRCLKEN_IN3_EN expected 1 ...` | stop |
| SPM 0x000 | `bit 0 = 1` (stock value 0x0b160001) | `SPM POWERON_CONFIG_EN bit 0 expected set ...` | stop |
| SPM 0x180/0x184 | `CONN ack bit 1 = 0 / 0` | `CONN acks expected clear before the first power-on ...` | stop (record 0x32c too) |
| INFRACFG_AO 0x380 | `0x00000000` or `0x000023bc` | `EMI remap expected 0 or 0x... for this memory-region ...` | stop |
| SPM 0x32c | `bits[4:0] = 0x12` (ISO + CLK_DIS) | `CONN_PWR_CON bits[4:0] expected 0x12 ...` | record; continue only if the acks are clear |
| INFRACFG_AO 0x228 | `CONN bits 13/14 = 1/1` | `CONN bus protect (0x228 bits 13/14) expected set ...` | record; continue only if the acks are clear |
| TOPRGU 0x18 bit 12, op-mode fields, rails | no expected value | none | record (rail state at kernel entry) |

Also expected in this mode: `pre-flight mode (mtk_wcn_mainline.preflight_only=1): consys probe stops after the
report, nothing written; Wi-Fi cannot be switched on`, `pre-flight mode (mtk_wcn_mainline.preflight_only=1): BTIF
not set up` and `in-kernel launcher: pre-flight mode, FW log mode word untouched`.

If a "stop" line appears, do not do the normal load and do not write `1`. Record the values (for the clock buffer
they decide whether a clock-buffer setup has to be added to the CONSYS glue) and compare with the stock system
(§12 item 8). Otherwise unload as above and continue with §1 (normal load, without the parameter).

**Do not read the PMIC with a whole-map dump** (for example `grep` over
`/sys/kernel/debug/regmap/1000d000.pwrap/registers`): reading that file makes regmap read every register it
considers readable, one by one through the PMIC wrapper. That nothing among the MT6357 registers changes state
when read is not established (nothing in this work documents the read behaviour of every register;
phase2/soc-glue-notes.md §10 A4), and the
first trial must not depend on it. The pre-flight report reads only the registers above, each of which the stock
kernel or a mainline driver reads in normal operation. See WIFI_PORT_NOTES.md §10.2 step TA3.

## 1. Load the modules

```sh
modprobe wlan_drv_gen2      # pulls in wmt_chrdev_wifi, wmt_drv, btif, mtk_wcn_mainline, zlib_deflate
```
Dependency chain (modinfo): `wlan_drv_gen2` → `wmt_drv`, `wmt_chrdev_wifi`, `mtk_wcn_mainline`;
`wmt_chrdev_wifi` → `wmt_drv`; `wmt_drv` → `btif`, `mtk_wcn_mainline`, `zlib_deflate`; `btif` → `mtk_wcn_mainline`.

Expected:
- consys probe (from `wmt_drv` init): `[CONNADP] memory-region ... base 0x77800000 size 0x200000; CONN domain attached (off)`,
  the `[CONSYS preflight]` report again (its begin line now without "pre-flight mode: nothing will be written"),
  then `EMI remap INFRACFG_AO+0x380: old 0x00000000, vendor value 0x000023bc` (or old `0x000023bc`). Stop on
  `EMI remap: old value ... has bits outside ...` (the probe fails) or `EMI remap read back ...`.
- `in-kernel loader: chip 0x6739, WMT initialised`
- `in-kernel launcher: STP mode 0x23 set`
- adaptor: `[MTK-WIFI] WIFI_init: mtk_wmt_wifi_chrdev driver(major 153) installed` → `/dev/wmtWifi` (0600 root)
  (without an enabled `mediatek,mt6739-consys` node instead:
  `no enabled mediatek,mt6739-consys node: /dev/wmtWifi not created` and the module load fails with -ENODEV)
- gen2: wiphys `phy0` (station) and `phy1` (P2P/AP) registered at module load; no netdev yet.
- *(fix-wlan)* the PDMA bounce buffer is pre-allocated at platform probe; if that fails you see
  `PDMA: cannot allocate the 89600-byte DMA buffer, Wi-Fi start refused` (retried at `echo 1`).

## 2. Station mode (wlan0)

```sh
iw reg set DE                         # your country; without it the world domain applies
echo 1 > /dev/wmtWifi                 # CONSYS power-on, ROM patch download, wlan probe
ip link show wlan0
wpa_supplicant -B -i wlan0 -D nl80211 -c /etc/wpa_supplicant/wpa_supplicant-wlan0.conf
udhcpc -i wlan0                       # or dhcpcd/networkd
iw dev wlan0 link
```
Expected after `echo 1`:
- `[MTK-WIFI] WIFI_write: WIFI_write 1`
- WMT power-on: the CONN power-domain step prints nothing when it succeeds (only failures, see below); then the
  chip-ID poll: usually one `Read CONSYS chipId(0x00000000)` (normal on the first read, as on stock), then
  `retry(N)consys chipId(0x00000699)`, and `CONSYS-HW-REG-CTRL(0x00000001),finish`.
- Patch search (first power-on after module load): `patch search: chip 0x6739, fw version 0x....`,
  `patch search: ROMv2_lm_patch_1_1_hdr.bin: seq 1/2, address 0x000af0, built ...`,
  `patch search: ROMv2_lm_patch_1_0_hdr.bin: seq 2/2, address 0x000600, built ...`.
  There is no summary line on success: `patch search: N of M patches found in mediatek/mt6739/` is printed only
  when the set is incomplete, and then the power-on fails (wmt_dev.c).
- `HifAhbProbe:(INIT INFO) HifAhbProbe()`
- `glNvramGetBlob:(INIT INFO) NVRAM record mediatek/mt6739/nvram/WIFI: 1024 bytes`
- `kalFirmwareImageMapping:(INIT INFO) FW mediatek/mt6739/WIFI_RAM_CODE_6755: request done [0]`
  (*(fix-wlan)* the MTKW container is validated right here, before the chip is started)
- `kalRetrieveNetworkAddress:(INIT INFO) MAC address from the device tree` (or `... from NVRAM`; with neither:
  `wlan_gen2: no MAC address in the device tree, NVRAM or efuse: using a random locally administered address ...`
  only if efuse is also invalid)
- `mtk_reg_notifier:(RLM INFO) cfg80211 regulatory domain DE (initiator ...)`
- `[MTK-WIFI] WIFI_write: WMT turn on WIFI success!`; `wlan0` exists.

Failures you may see:
- `no valid NVRAM record (expected /lib/firmware/mediatek/mt6739/nvram/WIFI, 1024 or 1026 bytes): Wi-Fi not started`
  → install the file (bring-up only: `modprobe wlan_drv_gen2 allow_missing_nvram=1`).
- *(fix-wlan)* `FW mediatek/mt6739/WIFI_RAM_CODE_6755: <reason>` followed by
  `FW mediatek/mt6739/WIFI_RAM_CODE_6755: invalid Wi-Fi RAM code, Wi-Fi start refused` → truncated or corrupted
  file (reasons: shorter than the header, no MTKW signature, section count, section source/destination range,
  CRC32 mismatch). Nothing was sent to the chip. Check it on the host with `tmp/wlan/fwcheck.py`.
- *(fix-wlan)* HIF/PDMA setup: `[WiFi/HIF] cannot get the "wifi-dma" clock (<err>), Wi-Fi start refused`
  (DT `clocks`/`clock-names = "wifi-dma"` of the wifi node), `PDMA: cannot map the AP-DMA channel ...`,
  `PDMA: 32-bit DMA mask refused ...`, `PDMA: DMA buffer at <addr> does not fit the 32-bit PDMA address
  registers ...`, `PDMA: channel still active after warm and hard reset, Wi-Fi start refused`; then
  `wlanProbe: wlanNetCreate failed (HIF/PDMA setup or memory, see above)` and `WMT turn on WIFI fail!`.
- *(fix-wlan)* `wlanProbe: cannot start tx_thread (<err>)` → Wi-Fi start fails cleanly.
- *(fix-wlan)* `regulatory domain XX NOT applied to the firmware (<why>): scan, connect, AP start and TX refused
  until an update succeeds` → `wlan0` comes up with carrier off; `iw scan`/connect/hostapd fail with EPERM and
  log `wlan_gen2: <operation> refused: ...`. Retry with `iw reg set XX` (any regulatory change) or `echo 0`/`echo 1`;
  success logs `regulatory domain XX applied to the firmware, operations allowed again`.
- `WIFI PALDO (vcn33_wifi) enable failed: <err>` → regulator/PMIC problem; Wi-Fi start fails cleanly.
- `HifAhbProbe: CONSYS/STP not ready, Wi-Fi not started` → the wlan module was loaded after a failed
  `echo 1`; write `1` again.
- `[MTK-WIFI] WIFI_write: WMT turn on WIFI fail!` (write returns EIO) → see the WMT lines before it
  (power-on, chip ID 0x0699, patch search).
- `CONN power-on NOT confirmed (SPM acks 0x... after 1000000 us): switching it off`, `CONN power-on failed: ...`, or
  `Maybe has a consys power on issue,(0x...)` followed by register dumps → stop and compare with the §0a values.
  `... fault latched` means the domain could not be confirmed off either; the CORE rails stay on until a confirmed
  power-off or a reboot.
- *(fix-wlan)* PDMA transfer failure during operation: `PDMA TX timeout, HSTCR: ...` / `PDMA RX timeout ...`,
  `PDMA RX: channel still active, resetting`, possibly `PDMA: engine not proven idle; keeping the 89600-byte DMA
  buffer at <addr> mapped and allocated and the wifi-dma clock on (deliberate leak until a re-init proves the
  channel idle)`; then a whole-chip reset (§5). If the next start reports `channel still active after warm and
  hard reset`, the AP-DMA channel is stuck: reboot.

## 3. Access-point mode (ap0)

```sh
iw reg set DE
echo A > /dev/wmtWifi                 # powers on first if needed, then registers ap0 on phy1
ip link show ap0
hostapd -B /etc/hostapd/hostapd-ap0.conf
```
Minimal `hostapd-ap0.conf`:
```
interface=ap0
driver=nl80211
ssid=solis
country_code=DE
hw_mode=g
channel=6
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=change-me-please
```
Expected: `[MTK-WIFI] WIFI_write: WIFI_write A`, `set_p2p_mode_handler:(INIT INFO) 1 1`,
`[MTK-WIFI] WIFI_write: Set wlan mode 0 --> 1`. Under the world domain (no `iw reg set`) only channels 1–11 allow
beaconing; DFS channels never do (no radar detection). `echo S` (or `P`) switches back to station/P2P mode.

## 4. Turn Wi-Fi off and unload

```sh
killall hostapd wpa_supplicant
echo 0 > /dev/wmtWifi                 # removes ap0/p2p0, wlan0, powers CONSYS off when nothing else is on
modprobe -r wlan_drv_gen2 wmt_chrdev_wifi wmt_drv btif mtk_wcn_mainline
```
Expected: `[MTK-WIFI] WIFI_write: WMT turn off WIFI OK!`, `wlanRemove:(INIT INFO) wlanRemove ok`; WMT power-off
without `CONN power-off NOT confirmed`. While Wi-Fi is up, `modprobe -r wlan_drv_gen2` fails with
"Module wlan_drv_gen2 is in use" (the driver holds a reference on itself); turn it off with `echo 0` first.
*(fix-wlan)* Teardown waits for operations in flight instead of giving up after 3 s; if one hangs it reports
`teardown: waited <n> ms for the halt lock, owner <task>/<pid>` every 5 s (expected to clear within ~35 s) or
`teardown: main thread still running after <n> s`. Operations issued during teardown fail at once (ENETDOWN).
A function-on that races `modprobe -r` is refused with `HifAhbProbe: wlan module is unloading, Wi-Fi not started`.

## 5. Whole-chip reset (automatic)

On a firmware assert or a driver-triggered reset: `Whole chip reset start!` (gen2), WMT power-cycles CONSYS
(its HW_RST turns Wi-Fi off through `wlanRemove`), `Whole chip reset end!`, then the adaptor turns Wi-Fi on again
(`WIFI state recovering...`) and restores AP/STA mode; `wlan0` is re-created (user space must reconnect).

*(fix-wlan)* Behaviour around the reset:
- `/dev/wmtWifi` writes issued during the reset wait for it, at most 30 s, then fail with EBUSY:
  `chip reset still in progress after 30000 ms, write refused (-EBUSY)`. They no longer block forever; a signal
  interrupts the wait.
- `Whole chip reset fail!` (RESET_END_FAIL), or a reset whose Wi-Fi restart failed, leaves Wi-Fi off and says so:
  `Wi-Fi is off after a failed chip reset; write 1 to turn it on again` (or `... after a chip reset whose Wi-Fi
  restart failed ...`). `echo 1` then really powers on (it used to answer "already power on").
- Unloading `wlan_drv_gen2` while a reset is pending ends it as failed:
  `pending chip reset ended as failed (its end can no longer be handled)`; writers are released.
- The driver can trigger further resets after a completed one (it could trigger only one per module load).
