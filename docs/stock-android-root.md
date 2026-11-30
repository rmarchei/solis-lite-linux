# Stock Android 8.1 Unlock, Root & Factory Restore Notes

Detailed notes for unlocking, rooting, and restoring the factory Android 8.1.0 firmware (`alps/full_sr39_solis2_lite`, Linux `4.4.95+`) on a 2019 Skyroam Solis Lite (`S018L`).

> **Disclaimer:** Observed on a 2019 unit running Oct 2025 stock firmware (`Target config: 0x0`, `SBC`/`SLA`/`DAA` all `False`, `CONFIG_MTK_DM_VERITY_OFF=y`, unstripped `/system/bin/adbd`). Always verify your own `printgpt` and back up all partitions before flashing.

## 1. Set Up `mtkclient`

Pinned commit reviewed: `a1e1b4d8c68e`.

```bash
git clone https://github.com/bkerler/mtkclient.git
git -C mtkclient checkout a1e1b4d8c68e
python3 -m venv venv
./venv/bin/pip install pyusb pycryptodome pycryptodomex colorama pyserial
```

## 2. Check Preloader Access & GPT Layout

Start `mtkclient` first, then plug the powered-off Solis Lite into USB (or hold Power for ~12-15 s to force a PMIC hard reset while plugged in):

```bash
sudo ./venv/bin/python mtkclient/mtk.py printgpt | tee gpt_layout.txt
```

Record your `system` partition GPT start offset (`0x31800000` on this unit).

## 3. Back Up Factory Partitions (Required First)

```bash
mkdir -p dump
sudo ./venv/bin/python mtkclient/mtk.py r \
  boot,lk,lk2,seccfg,proinfo,nvram,nvdata,nvcfg,protect1,protect2,odmdtbo,recovery,vendor,system,para,tee1,tee2 \
  dump/boot.img,dump/lk.img,dump/lk2.img,dump/seccfg.img,dump/proinfo.img,dump/nvram.img,dump/nvdata.img,dump/nvcfg.img,dump/protect1.img,dump/protect2.img,dump/odmdtbo.img,dump/recovery.img,dump/vendor.img,dump/system.img,dump/para.img,dump/tee1.img,dump/tee2.img
sudo ./venv/bin/python mtkclient/mtk.py ro 0 0x8000 dump/gpt_head.bin
(cd dump && sha256sum *.img *.bin > SHA256SUMS)
```

> **Privacy Warning:** Never publish `dump/`, `hwparam.json`, `work/adb_keys.orig`, or raw session logs (they contain unit-unique IMEI, MACs, RF calibration, MEID, SOCID, and eMMC CID). Do not run `e2fsck -y` on factory backups.

## 4. Root Stock Android (`patch_solis.py`)

Only needed if you want root ADB on Stock Android (e.g. to stage `/data/debian.img` via Option B). Exact edits (7 binary bytes + 3 property bytes):

1. **Ramdisk `/init` (2 bytes, SELinux Permissive):** In `security_setenforce` (vaddr `0x4e084`, +8): `04 46` (`mov r4, r0`) -> `00 24` (`movs r4, #0`); repacks `boot.img` with updated SHA-1 and zeroes trailing `cert1`/`cert2` (`0x76c800`..`0x76d680`).
2. **`/system/bin/adbd` code (4 bytes, stay `uid=0`):** In `adbd_main` (vaddr `0xb660`, offset `0x3660`), jump past `minijail` drop to `0xb6c4`: `47 f0 ea f8` -> `30 e0 00 bf`.
3. **`/system/bin/adbd` data (1 byte, disable RSA AUTH):** `auth_required` at vaddr `0xda124` (offset `0xd1124`): `0x01` -> `0x00`.
4. **`/system/etc/prop.default` (3 bytes in-place):** `ro.secure=0`, `ro.adb.secure=0`, `ro.debuggable=1`.

Generate and flash (use the exact `wo` offsets printed by `./patch_solis.py`):

```bash
./patch_solis.py --system-gpt-offset 0x31800000

sudo ./venv/bin/python mtkclient/mtk.py da seccfg unlock
sudo ./venv/bin/python mtkclient/mtk.py w boot work/boot_permissive.img
sudo ./venv/bin/python mtkclient/mtk.py wo 0x35c65000 4096 work/sys_blk_adbd_code.bin
sudo ./venv/bin/python mtkclient/mtk.py wo 0x35d33000 4096 work/sys_blk_adbd_data.bin
sudo ./venv/bin/python mtkclient/mtk.py wo 0x391ab000 4096 work/sys_blk_prop.bin
```

> **Security Warning:** A rooted Stock Android image grants unauthenticated `uid=0` ADB with SELinux Permissive over any USB data port.

Reboot out of DA mode (if `mtk.py reset` halts in DA mode, unplug USB ~2 s, hold Power ~3 s or ~12-15 s for PMIC reset), then connect via `./solis_adb.py`:

```bash
./solis_adb.py shell "id; echo SELINUX=\$(getenforce); uname -a"
./solis_adb.py push local_file /data/local/tmp/remote_file
./solis_adb.py pull /data/local/tmp/remote_file local_file
```

## 5. Restoring Back to Factory Stock

Restore `boot`, `system` (and `recovery` if modified), verify exact readback against `dump/SHA256SUMS`, and only relock `seccfg` after confirming a clean stock boot:

```bash
sudo ./venv/bin/python mtkclient/mtk.py w boot dump/boot.img
sudo ./venv/bin/python mtkclient/mtk.py w recovery dump/recovery.img
sudo ./venv/bin/python mtkclient/mtk.py w system dump/system.img

VERIFY_DIR=$(mktemp -d) || exit 1
MANIFEST="$PWD/dump/SHA256SUMS"
sudo ./venv/bin/python mtkclient/mtk.py r boot,recovery,system \
  "$VERIFY_DIR/boot.img,$VERIFY_DIR/recovery.img,$VERIFY_DIR/system.img" \
  && cmp -s dump/boot.img "$VERIFY_DIR/boot.img" \
  && cmp -s dump/recovery.img "$VERIFY_DIR/recovery.img" \
  && cmp -s dump/system.img "$VERIFY_DIR/system.img" \
  && (cd "$VERIFY_DIR" && sha256sum -c --ignore-missing "$MANIFEST") \
  && echo "READBACK MATCHED" || { echo "MISMATCH OR READ ERROR - DO NOT RELOCK"; rm -rf "$VERIFY_DIR"; exit 1; }
rm -rf "$VERIFY_DIR"

# Only after exact readback match AND a confirmed stock Android boot:
sudo ./venv/bin/python mtkclient/mtk.py w seccfg dump/seccfg.img
```
