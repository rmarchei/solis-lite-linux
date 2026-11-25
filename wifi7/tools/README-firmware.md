# Firmware staging for MT6739 CONSYS / MT6625LN (mainline, `/lib/firmware/mediatek/mt6739/`)

The kernel side requests exactly these names:

```
lib/firmware/mediatek/mt6739/WMT_SOC.cfg
lib/firmware/mediatek/mt6739/ROMv2_lm_patch_1_0_hdr.bin
lib/firmware/mediatek/mt6739/ROMv2_lm_patch_1_1_hdr.bin
lib/firmware/mediatek/mt6739/WIFI_RAM_CODE_6755
lib/firmware/mediatek/mt6739/nvram/WIFI
```

## Stock path -> firmware name

| stock | firmware name |
|---|---|
| `/vendor/firmware/WMT_SOC.cfg` | `mediatek/mt6739/WMT_SOC.cfg` |
| `/vendor/firmware/ROMv2_lm_patch_1_0_hdr.bin` | `mediatek/mt6739/ROMv2_lm_patch_1_0_hdr.bin` |
| `/vendor/firmware/ROMv2_lm_patch_1_1_hdr.bin` | `mediatek/mt6739/ROMv2_lm_patch_1_1_hdr.bin` |
| `/vendor/firmware/WIFI_RAM_CODE_6755` | `mediatek/mt6739/WIFI_RAM_CODE_6755` |
| `libcustom_nvram.so` symbol `stWifiCfgDefault` (file offset 0x1290c); runtime path `/vendor/nvdata/APCFG/APRDEB/WIFI` | `mediatek/mt6739/nvram/WIFI` |

The four firmware files are copied byte-for-byte after a sha256 check against
values pinned in `stage-firmware.sh` (from `phase1/stock/MANIFEST.sha256`).
See `phase1/01-stock-stack.md` section C (names/headers) and G.3.

## nvram/WIFI

- Raw MediaTek Wi-Fi NVRAM record in the vendor layout, **1024 bytes**. The kernel
  side accepts 1024 bytes (bare record) or 1026 bytes (record + the 2 trailing bytes
  found on the device's own `/vendor/nvdata/APCFG/APRDEB/WIFI`) and uses the first 1024.
- Bytes **4..9 are the MAC address**; country code is byte 0x0a; ext size u16 at 0xfa
  is 1024; TX power table 0x0c..0x33; flags at 0xc4/0xc5/0x106 (see E.1).
- The staged file is the **project default** (no unit MAC: bytes 4..9 are zero in the
  library copy). Per audit section E.2, the unit's own record equals this default
  byte-for-byte except bytes 4..9, so there is no per-unit Wi-Fi calibration in NVRAM
  (per-unit RF trim is believed to live in the MT6625 efuse, inferred). The MAC must come
  from DT / nvmem / the blob, see G.5. In the default record the country code (0x0a) is
  zero, so set the country explicitly (G.5).

## Privacy: opt-in unit MAC

`nvram.img` contains this unit's real MAC. The default flow never reads it. With
`--with-unit-mac IMG` the staged `nvram/WIFI` contains the MAC (never printed by
the tools). Treat the resulting directory as private; do not commit or share it.
Without `--with-unit-mac`, `extract-wifi-nvram.py --from-nvram-img` zeroes bytes 4..9.

## Commands

```sh
# default staging (project-default record) into out/firmware
sh wifi7/tools/stage-firmware.sh

# other source/dest; accept a different stock build
sh wifi7/tools/stage-firmware.sh --src DIR --dest DESTDIR [--allow-hash-mismatch]

# opt-in: include the unit MAC from the nvram partition image (private output!)
sh wifi7/tools/stage-firmware.sh --dest /path/private --with-unit-mac dump/nvram.img

# extractor alone
python3 -I wifi7/tools/extract-wifi-nvram.py --from-lib LIB -o OUT [--verify-against NVRAM_IMG]
python3 -I wifi7/tools/extract-wifi-nvram.py --from-nvram-img IMG [--with-unit-mac] -o OUT
python3 -I wifi7/tools/extract-wifi-nvram.py --check lib/firmware/mediatek/mt6739/nvram/WIFI
```

Install: copy `lib/firmware/mediatek` into the target rootfs's `/lib/firmware`.
The firmware is MediaTek/vendor property from the user's own device and is NOT
redistributable as part of this project.
