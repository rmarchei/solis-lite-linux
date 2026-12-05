# Solis Lite MT6739 CONSYS / MT6625LN Wi-Fi & BT port - patch series

> **Current series note (Rev 24):** `series` now contains **180 patches (`0017`-`0196`)** on top of the original standalone `wifi7` base (`0174`-`0179` add quiet EMI/TX logging, 802.11w MFP, RCU STP callbacks, native `btmtkstp` Bluetooth HCI, and `CONFIG_MTK_LK_CCCI_RECLAIM=y` in `solis_wifi.config`). `0180`-`0183` quiet the `wlan_gen2` TX backpressure, RX bubble and normal scan/assoc logs, fix the ExtCap IE length, skip WEXT and cfg80211 events on unregistered netdevs and propagate P2P registration failures. `0184`-`0195` reserve the CONSYS memory in every board tree (stage 1, stage 2 and Wi-Fi), read the EMI MPU region table through ATF, program regions 21 and 22 unlocked at the wmt probe (a failure fails the probe), verify region 21 at the Wi-Fi start (a mismatch refuses it) and withdraw them in two steps at unload and reboot, add a region 23 fence of CONSYS off the rest of DRAM, report EMI MPU violations through a central EMI node in the Wi-Fi device tree, and log the PDMA bounce buffer and BTIF vFIFO addresses at allocation; the fencing is off by default (`mtk_wcn_mainline.emi_mpu=0`). Patch `0196` exposes the completed WMT probe mode so Wi-Fi and Bluetooth can recognize an existing normal probe. For the unified Rev 24 Linux 7.3.6 kernel tree, use `kernel7/tools/apply_patches.sh` (which applies `kernel7/patches/series` `0001`-`0074` + `168` non-duplicate entries in `kernel7/patches/wifi.series`). The historical breakdown below documents the initial `0017`-`0173` Wi-Fi export.

Mainline Linux 7.3.6, 32-bit ARM, Skyroam Solis Lite. These 157 patches (0017-0173) are
`git format-patch solis-base-r7..wifi` of the integrated `wifi` branch.

## Applying

They apply on top of pristine linux-7.3.6 plus the 16 base patches (0001-0016) in `../base-patches`, in this order, with `git am`:

```
tar xf linux-7.3.6.tar.xz && cd linux-7.3.6
git init && git add -A && git commit -m pristine
git am ../base-patches/0*.patch
git am $(sed 's|^|../patches/|' ../patches/series)
```

The patches carry full blob ids and binary data (`--full-index --binary`), so the result is tree-identical to the `wifi` branch
(`tools/verify-from-pristine.sh` checks this). `series` lists the files in order; `SHA256SUMS` covers all files here.

Build: `make solis_defconfig solis_wifi.config` (the fragment is added by the config patch), then `zImage dtbs modules`.

## Breakdown

| Group | Patches | Count |
|---|---|---|
| Import of the vendor sources (BTIF, build-in adapter, WMT common, Wi-Fi adaptor, Kconfig skeleton) | 0017-0024 | 8 |
| SoC glue (CONN power domain, MT6357 regulators, TOPRGU reset, DT) | 0025-0029 | 5 |
| BTIF + WMT port | 0030-0065 | 36 |
| Wi-Fi (gen2 driver + adaptor) | 0066-0105 | 40 |
| Config fragment (arch/arm/configs/solis_wifi.config) | 0106 | 1 |
| Audit fixes (after the config commit) | 0107-0173 | 67 |

Group boundaries are derived from the history (the group tips of the pre-rebase integration refs, located by subject); the config patch is the commit that adds `solis_wifi.config`; everything after it is an audit fix.

## Sizes

Total: 9894890 bytes (9.4 MiB) in 157 patches. Largest patches (the imports):

- 0022-misc-mediatek-import-wlan-gen2-driver-alps-mp-o1.mp1.patch  5866672 bytes (5.59 MiB)
- 0019-misc-mediatek-import-WMT-common-driver-alps-mp-o1.mp1.patch  1893223 bytes (1.81 MiB)
- 0017-misc-mediatek-import-BTIF-driver-from-the-MT6739-4.4.146-BSP.patch  278139 bytes (0.27 MiB)
- 0125-wlan-ahb-PDMA-fail-setup-errors-never-start-on-a-bad-address-prove-t.patch  87311 bytes (0.08 MiB)
- 0032-misc-mediatek-add-mtk_wcn_mainline-shim-for-BSP-only-kernel-services.patch  76080 bytes (0.07 MiB)
- 0073-wlan-gen2-cfg80211-convert-the-STA-and-P2P-ops-to-the-7.3-prototypes.patch  57624 bytes (0.05 MiB)
- 0126-wlan-teardown-quiesce-entries-own-the-halt-lock-check-thread-creatio.patch  53355 bytes (0.05 MiB)
- 0048-wmt-consys-balanced-regulator-votes-abort-and-undo-a-failed-power-on.patch  43545 bytes (0.04 MiB)

## Notes

- `drivers/misc/mediatek/connectivity/wlan/gen2/include/nic_cmd_event.h` is not valid UTF-8 (a Windows-1252 byte 0x92, a curly apostrophe, in a vendor comment; the file has no NUL bytes so git treats it as text). It is carried as raw bytes in the patch; do not pass the patches through an editor or mail tool that re-encodes them. `git am` applies them unchanged.
- Patches use `[PATCH]` without counters and `From 0000...` so that regenerating them is byte-for-byte reproducible.
