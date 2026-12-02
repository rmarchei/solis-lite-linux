"""
End-to-end ARM32 QEMU tests for direct on-device kernel updates
(stage-3 initramfs /etc/solis/boot-apply + Debian solis-bootimg / solis-boot-finalize.service):

  A1  Direct single-flash kernel upgrade:
        Boot 1 (normal) -> verify candidate in RAM, unlock ONLY boot via kernel
                           write_window, O_DIRECT write + read-back SHA-256 verify,
                           relock force_ro=1, reboot (recovery & para untouched)
        Boot 2 (normal) -> Debian boots on new kernel, RESULT=complete, SSH active,
                           solis-boot-finalize removes boot-apply.meta
  A1b Transition compatibility from legacy r28/r29 A/B initramfs:
        Booted in mode=recovery with run_match=yes and boot!=target -> flashes
        boot directly and reboots straight into normal mode
  A2  /.disable-debian bypass: skips update, enters rescue shell, card bit-for-bit unchanged
  A3  1-byte tampered candidate.img: rejected before unlocking eMMC, zero flash writes
  A4  Corrupt ANDROID! magic (with valid meta SHA-256): rejected before unlocking eMMC
  A5  Malformed BYTES=020480000 (octal crash guard): does NOT crash PID 1,
      records RESULT=invalid-meta, boots Debian cleanly with zero flash writes
  A6  Stale ARMED_FROM_NOTES guard: refuses to overwrite externally USB-flashed
      boot slot and finalizer removes stale boot-apply.meta
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from qemu import (CARD, HERE, OUT, UD_END, UD_SIZE, UD_START, WORK, Machine,
                  initrd_with, outside_userdata, patch_para_realistic,
                  read_sectors, sha_region, virt_dtb, work_copy)

K7 = HERE.parent.parent
REC_START, REC_SIZE = 2112, 49152
PARA_START, PARA_SIZE = 51264, 1024
BOOT_START, BOOT_SIZE = 553216, 49152


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_sectors(path, start_sector, data):
    assert len(data) % 512 == 0
    with open(path, "r+b") as f:
        f.seek(start_sector * 512)
        f.write(data)


def _sha_card_except(path, skip_ranges):
    h = hashlib.sha256()
    pos = 0
    with open(path, "rb") as f:
        for s, n in sorted(skip_ranges) + [(CARD, 0)]:
            left = (s - pos) * 512
            f.seek(pos * 512)
            while left > 0:
                b = f.read(min(left, 4 << 20))
                if not b:
                    break
                h.update(b)
                left -= len(b)
            pos = s + n
    return h.hexdigest()


def _inject_userdata(card, cand_bytes, meta_text, disable_debian=False):
    """Write pending-boot/candidate.img + boot-apply.meta into userdata ext4 of card."""
    with tempfile.TemporaryDirectory(prefix="solis-aa-", dir=str(WORK)) as td:
        td_p = Path(td)
        p33 = td_p / "p33.img"
        cand_f = td_p / "candidate.img"
        sha_f = td_p / "candidate.sha256"
        meta_f = td_p / "boot-apply.meta"
        cmeta_f = td_p / "candidate.meta"
        flag_f = td_p / "disable.flag"
        cand_f.write_bytes(cand_bytes)
        sha_f.write_text(f"{_sha(cand_bytes)}  candidate.img\n")
        meta_f.write_text(meta_text)
        cmeta_f.write_text(meta_text)
        flag_f.write_text("")

        subprocess.run(
            ["dd", f"if={card}", f"of={p33}", "bs=1M", f"skip={UD_START // 2048}",
             "iflag=fullblock", "conv=sparse", "status=none"],
            check=True,
        )
        os.truncate(p33, UD_SIZE * 512)
        bootimg_src = K7 / "deb-kernel/solis-boot-tools/usr/sbin/solis-bootimg"
        solis_src = K7 / "debian/overlay/usr/bin/solis"
        motd_src = K7 / "debian/overlay/etc/update-motd.d/20-solis"
        bconf_src = K7 / "debian/overlay/etc/solis/boot.conf"
        bfin_src = K7 / "debian/overlay/etc/systemd/system/solis-boot-finalize.service"
        cmds = [
            "mkdir /var/lib/solis",
            "mkdir /var/lib/solis/.pending-boot.qa",
            "rm /var/lib/solis/pending-boot",
            "symlink /var/lib/solis/pending-boot .pending-boot.qa",
            "rm /var/lib/solis/.pending-boot.qa/candidate.img",
            "rm /var/lib/solis/.pending-boot.qa/candidate.sha256",
            "rm /var/lib/solis/.pending-boot.qa/candidate.meta",
            "rm /var/lib/solis/boot-apply.meta",
            "rm /var/lib/solis/boot-apply.trial-ok",
            "rm /var/lib/solis/boot-apply.failed",
            f"write {cand_f} /var/lib/solis/.pending-boot.qa/candidate.img",
            f"write {sha_f} /var/lib/solis/.pending-boot.qa/candidate.sha256",
            f"write {cmeta_f} /var/lib/solis/.pending-boot.qa/candidate.meta",
            f"write {meta_f} /var/lib/solis/boot-apply.meta",
            "rm /usr/sbin/solis-bootimg",
            f"write {bootimg_src} /usr/sbin/solis-bootimg",
            "set_inode_field /usr/sbin/solis-bootimg mode 0100755",
            "rm /usr/bin/solis",
            f"write {solis_src} /usr/bin/solis",
            "set_inode_field /usr/bin/solis mode 0100755",
            "rm /etc/update-motd.d/20-solis",
            f"write {motd_src} /etc/update-motd.d/20-solis",
            "set_inode_field /etc/update-motd.d/20-solis mode 0100755",
            "rm /etc/solis/boot.conf",
            f"write {bconf_src} /etc/solis/boot.conf",
            "rm /etc/systemd/system/solis-boot-finalize.service",
            f"write {bfin_src} /etc/systemd/system/solis-boot-finalize.service",
            "rm /etc/systemd/system/ssh.service.d/10-solis-trial.conf",
            "rm /etc/systemd/system/multi-user.target.wants/solis-boot-finalize.service",
            "symlink /etc/systemd/system/multi-user.target.wants/solis-boot-finalize.service /etc/systemd/system/solis-boot-finalize.service",
        ]
        if disable_debian:
            cmds.append(f"write {flag_f} /.disable-debian")
        subprocess.run(
            ["debugfs", "-w", "-f", "-", str(p33)],
            input="\n".join(cmds) + "\n",
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        subprocess.run(
            ["dd", f"if={p33}", f"of={card}", "bs=1M", f"seek={UD_START // 2048}",
             "conv=notrunc,sparse", "status=none"],
            check=True,
        )


def _seed_direct_card(name, orig_boot, cand_bytes, meta_text, rec_bytes=None,
                      bcb_cmd=b"", disable_debian=False):
    card = work_copy("direct", name)
    patch_para_realistic(card, bcb_cmd=bcb_cmd)
    _write_sectors(card, BOOT_START, orig_boot)
    _write_sectors(card, REC_START, rec_bytes if rec_bytes is not None else orig_boot)
    _inject_userdata(card, cand_bytes, meta_text, disable_debian=disable_debian)
    return card


def _run_step_boot(card, name, dtb_mode, extra_conf="", extra_files=None, timeout=220):
    base_conf = (K7 / "initramfs/overlay-debian/etc/solis-debian.conf").read_text()
    entries = {
        "etc/solis-debian.conf": ("mode", 0o644, base_conf + "\n" + extra_conf + "\n"),
    }
    if extra_files:
        entries.update(extra_files)
    rd = initrd_with(f"aa-{name}", entries)
    m = Machine(card, f"aa-{name}", qemu_args=("-dtb", str(virt_dtb(dtb_mode))),
                serial=False, initrd=rd)
    try:
        done = m.wait_exit(timeout)
        text = m.all
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    return text, done


def _boot_debian_and_run(card, name, dtb_mode, cmd, extra_conf="", timeout=220):
    base_conf = (K7 / "initramfs/overlay-debian/etc/solis-debian.conf").read_text()
    entries = {
        "etc/solis-debian.conf": ("mode", 0o644, base_conf + "\n" + extra_conf + "\n"),
    }
    rd = initrd_with(f"aa-{name}", entries)
    m = Machine(card, f"aa-{name}", qemu_args=("-dtb", str(virt_dtb(dtb_mode))),
                serial=False, initrd=rd)
    out = ""
    ok_boot = False
    try:
        if m.expect(r"root@solis:.*#\s", timeout):
            ok_boot = True
            m.send(cmd + "; printf '\\n@@DO''NE@@\\n'\n")
            if m.expect(r"\n@@DONE@@\r?\n", 60):
                out = m.all
            m.send("systemctl poweroff\n")
            m.wait_exit(60)
        text = m.all
    finally:
        m.kill()
        rd.unlink(missing_ok=True)
    return ok_boot, out, text


def test_autoapply(check):
    print("\n== direct on-device kernel update (boot-apply)", flush=True)
    orig_boot = (K7 / "boot_mainline7_debian.img").read_bytes()
    cand_boot = (K7 / "boot_mainline7_debian_wifi.img").read_bytes()
    b_len, b_sha, b_secs = len(orig_boot), _sha(orig_boot), len(orig_boot) // 512
    c_len, c_sha, c_secs = len(cand_boot), _sha(cand_boot), len(cand_boot) // 512

    # Compute exact identity of cand_boot using mkbootimg_solis
    mkboot = K7 / "deb-kernel/solis-boot-tools/usr/lib/solis-boot/mkbootimg_solis"
    ident = subprocess.run(["perl", str(mkboot), "identity", str(K7 / "boot_mainline7_debian_wifi.img")],
                           capture_output=True, text=True, check=True).stdout
    cand_notes = re.search(r"^KERNEL_NOTES=([0-9a-f]{64})$", ident, re.M).group(1)
    cand_tree = re.search(r"^TREE_ID=([0-9a-f]{64})$", ident, re.M).group(1)
    cand_bid = re.search(r"^BOOT_BUNDLE_ID=([0-9a-f]{64})$", ident, re.M).group(1)

    meta_text = (
        f"KREL=7.3.6-solis-wifi7\n"
        f"SOLIS_REV=r30\n"
        f"PKG_VER=7.3.6-solis30\n"
        f"IMAGE=/boot/solis-boot-7.3.6-solis-wifi7.img\n"
        f"SHA256={c_sha}\n"
        f"BYTES={c_len}\n"
        f"NOTES_SHA256={cand_notes}\n"
        f"TREE_ID={cand_tree}\n"
        f"BOOT_BUNDLE_ID={cand_bid}\n"
    )

    # --- A1: Direct single-flash kernel update (Boot 1 flashes boot, Boot 2 boots new kernel) ---
    card1 = _seed_direct_card("aa-A1", orig_boot, cand_boot, meta_text)
    p0 = WORK / "work-aa-A1-p0.img"
    shutil.copyfile(card1, p0)

    t1, d1 = _run_step_boot(
        card1, "A1-b1", "normal",
        extra_conf="SOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1 Boot 1 (normal -> direct write-boot): flashed & read-back verified boot slot; recovery, para & rest of card untouched",
          d1 and "boot slot flashed & read-back verified" in t1
          and sha_region(card1, BOOT_START, c_secs) == c_sha
          and sha_region(card1, REC_START, b_secs) == b_sha
          and _sha_card_except(card1, [(BOOT_START, c_secs)]) == _sha_card_except(p0, [(BOOT_START, c_secs)]),
          t1[-400:])

    ok2, out2, t2 = _boot_debian_and_run(
        card1, "A1-b2-done", "normal",
        "systemctl is-system-running --wait >/dev/null 2>&1 || true; "
        "cat /run/solis-boot-apply.status; "
        "grep '^BOOT_APPLY=' /run/solis-boot.id; "
        "printf 'SSH_ACTIVE=%s\\n' \"$(systemctl is-active ssh.service 2>/dev/null || true)\"; "
        "if [ ! -e /var/lib/solis/boot-apply.meta ]; then echo META''_CLEARED; else ls -la /var/lib/solis/boot-apply.*; fi",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1",
    )
    check("A1 Boot 2 (normal -> Debian finalized): RESULT=complete, SSH active, and boot-apply.meta removed",
          ok2 and "RESULT=complete" in out2 and f"SHA256={c_sha}" in out2
          and "BOOT_APPLY=1" in out2 and "SSH_ACTIVE=active" in out2
          and re.search(r"^META_CLEARED$", out2, re.M) is not None,
          out2[-500:] if out2 else t2[-400:])
    card1.unlink(missing_ok=True)
    p0.unlink(missing_ok=True)

    # --- A1b: Transition compatibility when upgrading from legacy r28/r29 (booted in recovery mode) ---
    card1b = _seed_direct_card("aa-A1b", orig_boot, cand_boot, meta_text, rec_bytes=cand_boot)
    p1b = WORK / "work-aa-A1b-p0.img"
    shutil.copyfile(card1b, p1b)
    t1b, d1b = _run_step_boot(
        card1b, "A1b-rec-upgrade", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1b (r28/r29 -> r30 recovery transition): flashes boot directly when booted in recovery with run_match=yes",
          d1b and "boot slot flashed & read-back verified" in t1b
          and sha_region(card1b, BOOT_START, c_secs) == c_sha
          and _sha_card_except(card1b, [(BOOT_START, c_secs)]) == _sha_card_except(p1b, [(BOOT_START, c_secs)]),
          t1b[-400:])
    card1b.unlink(missing_ok=True)
    p1b.unlink(missing_ok=True)

    # --- A1c: Legacy r28/r29 boot-recovery BCB left in para is healed when boot==target ---
    card1c = _seed_direct_card("aa-A1c", cand_boot, cand_boot, meta_text, rec_bytes=cand_boot, bcb_cmd=b"boot-recovery")
    para_tail_1c = read_sectors(card1c, PARA_START, 1)[32:]
    t1c, d1c = _run_step_boot(
        card1c, "A1c-legacy-bcb", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1c (legacy boot-recovery BCB heal): clears leftover para BCB in recovery when boot==target",
          d1c and "legacy BCB cleared" in t1c
          and read_sectors(card1c, PARA_START, 1)[:32] == b"\x00" * 32
          and read_sectors(card1c, PARA_START, 1)[32:] == para_tail_1c
          and sha_region(card1c, BOOT_START, c_secs) == c_sha,
          t1c[-400:])
    card1c.unlink(missing_ok=True)

    # --- A2: /.disable-debian skips auto-apply cleanly with card bit-for-bit unchanged ---
    card2 = _seed_direct_card("aa-A2", orig_boot, cand_boot, meta_text, disable_debian=True)
    sha2_before = sha_region(card2, 0, CARD)
    rd2 = initrd_with("aa-A2", {})
    m2 = Machine(card2, "aa-A2", qemu_args=("-dtb", str(virt_dtb("normal"))),
                 serial=True, initrd=rd2)
    try:
        hit_rescue = bool(m2.expect(r"continuing as the rescue system", 90))
        m2.kill()
    finally:
        rd2.unlink(missing_ok=True)
    check("A2 (/.disable-debian bypass): skips boot-apply, enters rescue shell, card bit-for-bit unchanged",
          hit_rescue and sha_region(card2, 0, CARD) == sha2_before)
    card2.unlink(missing_ok=True)

    # --- A3: 1-byte tampered candidate.img rejected before unlocking eMMC ---
    bad_cand = bytearray(cand_boot)
    bad_cand[4096] ^= 0xff
    card3 = _seed_direct_card("aa-A3", orig_boot, bytes(bad_cand), meta_text)
    out_before_3 = outside_userdata(card3)
    ok3, out3, t3 = _boot_debian_and_run(
        card3, "A3-tamper", "normal",
        "cat /run/solis-boot-apply.status",
    )
    check("A3 (tampered candidate.img): rejected SHA-256 mismatch, zero writes outside userdata, boots Debian on safe old kernel",
          ok3 and outside_userdata(card3) == out_before_3
          and "RESULT=error" in out3 and "REASON=candidate-invalid" in out3,
          out3[-400:] if out3 else t3[-400:])
    card3.unlink(missing_ok=True)

    # --- A4: Corrupt ANDROID! header magic (even with matching meta SHA-256) rejected before unlocking eMMC ---
    bad_hdr = bytearray(cand_boot)
    bad_hdr[0:8] = b"NOTANDR!"
    bad_hdr_bytes = bytes(bad_hdr)
    bad_hdr_meta = re.sub(r"^SHA256=.*$", f"SHA256={_sha(bad_hdr_bytes)}", meta_text, flags=re.M)
    card4 = _seed_direct_card("aa-A4", orig_boot, bad_hdr_bytes, bad_hdr_meta)
    out_before_4 = outside_userdata(card4)
    ok4, out4, t4 = _boot_debian_and_run(
        card4, "A4-badhdr", "normal",
        "cat /run/solis-boot-apply.status",
    )
    check("A4 (corrupt ANDROID! header with matching SHA-256): rejected before unlocking eMMC, zero flash writes",
          ok4 and outside_userdata(card4) == out_before_4
          and "RESULT=error" in out4 and "REASON=candidate-invalid" in out4,
          out4[-400:] if out4 else t4[-400:])
    card4.unlink(missing_ok=True)

    # --- A4b: Invalid FDT off_dt_struct (with valid magic/totalsize/gzip/SHA-1/SHA-256) rejected ---
    bad_fdt = bytearray(cand_boot)
    ks = struct.unpack_from("<I", bad_fdt, 8)[0]
    rs = struct.unpack_from("<I", bad_fdt, 16)[0]
    pk = ((ks + 2047) // 2048) * 2048
    ko, ro = 2048, 2048 + pk
    zs, ze = struct.unpack_from("<II", bad_fdt, ko + 40)
    dtb_off = ko + (ze - zs)
    dtb_sz = struct.unpack_from(">I", bad_fdt, dtb_off + 4)[0]
    struct.pack_into(">I", bad_fdt, dtb_off + 8, dtb_sz + 64)  # out-of-bounds off_dt_struct
    hdr_sha1 = hashlib.sha1(
        bytes(bad_fdt[ko:ko + ks]) + struct.pack("<I", ks)
        + bytes(bad_fdt[ro:ro + rs]) + struct.pack("<II", rs, 0)
    ).digest()
    bad_fdt[576:596] = hdr_sha1
    bad_fdt_bytes = bytes(bad_fdt)
    bad_fdt_meta = re.sub(r"^SHA256=.*$", f"SHA256={_sha(bad_fdt_bytes)}", meta_text, flags=re.M)
    card4b = _seed_direct_card("aa-A4b", orig_boot, bad_fdt_bytes, bad_fdt_meta)
    out_before_4b = outside_userdata(card4b)
    ok4b, out4b, t4b = _boot_debian_and_run(
        card4b, "A4b-badfdt", "normal",
        "cat /run/solis-boot-apply.status",
    )
    check("A4b (invalid FDT off_dt_struct with valid SHA-1 & SHA-256): rejected before unlocking eMMC, zero flash writes",
          ok4b and outside_userdata(card4b) == out_before_4b
          and "RESULT=error" in out4b and "REASON=candidate-invalid" in out4b,
          out4b[-400:] if out4b else t4b[-400:])
    card4b.unlink(missing_ok=True)

    # --- A5: Malformed BYTES=020480000 (octal crash regression guard) ---
    bad_octal_meta = re.sub(r"^BYTES=.*$", "BYTES=020480000", meta_text, flags=re.M)
    card5 = _seed_direct_card("aa-A5", orig_boot, cand_boot, bad_octal_meta)
    out_before_5 = outside_userdata(card5)
    ok5, out5, t5 = _boot_debian_and_run(
        card5, "A5-octal", "normal",
        "cat /run/solis-boot-apply.status",
    )
    check("A5 (malformed octal BYTES=020480000): does NOT crash PID 1, records RESULT=invalid-meta, zero flash writes",
          ok5 and outside_userdata(card5) == out_before_5
          and "RESULT=invalid-meta" in out5,
          out5[-400:] if out5 else t5[-400:])
    card5.unlink(missing_ok=True)

    # --- A6a: Stale ARMED_FROM_NOTES mismatch (externally flashed different boot slot) ---
    stale_meta = meta_text + f"ARMED_FROM_NOTES={'0' * 64}\nARMED_FROM_TREE={'1' * 64}\n"
    card6 = _seed_direct_card("aa-A6", orig_boot, cand_boot, stale_meta)
    out_before_6 = outside_userdata(card6)
    ok6, out6, t6 = _boot_debian_and_run(
        card6, "A6-stale", "normal",
        "systemctl is-system-running --wait >/dev/null 2>&1 || true; "
        "cat /run/solis-boot-apply.status; "
        "if [ ! -e /var/lib/solis/boot-apply.meta ]; then echo STALE''_CLEARED; else ls -la /var/lib/solis/boot-apply.*; fi",
    )
    check("A6a (stale ARMED_FROM_NOTES): refuses to overwrite externally flashed boot slot, clears stale meta",
          ok6 and outside_userdata(card6) == out_before_6
          and "RESULT=stale" in out6 and "REASON=boot-changed-externally" in out6
          and re.search(r"^STALE_CLEARED$", out6, re.M) is not None,
          out6[-400:] if out6 else t6[-400:])
    card6.unlink(missing_ok=True)

    # --- A6b: USB rollback to EXACT SAME tag (ARMED_BOOT_TAIL mismatch disarms stale meta!) ---
    stamp1 = b"SOLIS-USB-STAMP=" + b"a" * 64 + b"\n"
    stamp1 = stamp1 + b"\x00" * (2048 - len(stamp1))
    stamp2 = b"SOLIS-USB-STAMP=" + b"b" * 64 + b"\n"
    stamp2 = stamp2 + b"\x00" * (2048 - len(stamp2))
    tail_meta = meta_text + f"ARMED_BOOT_TAIL={_sha(stamp1)}\n"
    card6b = _seed_direct_card("aa-A6b", orig_boot + stamp2, cand_boot, tail_meta)
    out_before_6b = outside_userdata(card6b)
    ok6b, out6b, t6b = _boot_debian_and_run(
        card6b, "A6b-usb-rollback-same-tag", "normal",
        "systemctl is-system-running --wait >/dev/null 2>&1 || true; "
        "cat /run/solis-boot-apply.status; "
        "if [ ! -e /var/lib/solis/boot-apply.meta ]; then echo STALE''_CLEARED; else ls -la /var/lib/solis/boot-apply.*; fi",
    )
    check("A6b (USB rollback to exact same tag via ARMED_BOOT_TAIL): refuses to re-flash failed kernel, clears stale meta",
          ok6b and outside_userdata(card6b) == out_before_6b
          and "RESULT=stale" in out6b and "REASON=boot-changed-externally" in out6b
          and re.search(r"^STALE_CLEARED$", out6b, re.M) is not None,
          out6b[-400:] if out6b else t6b[-400:])
    card6b.unlink(missing_ok=True)

    # --- A6c: USB rollback to legacy r29 (r29 one-shot boots r30 in recovery; ARMED_BOOT_TAIL stops boot flash!) ---
    card6c = _seed_direct_card("aa-A6c", orig_boot + stamp2, cand_boot, tail_meta)
    out_before_6c = outside_userdata(card6c)
    t6c, done6c = _run_step_boot(
        card6c, "A6c-r29-usb-rollback-recovery", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A6c (USB rollback to legacy r29 via recovery mode): ARMED_BOOT_TAIL refuses boot flash & returns to normal",
          done6c and outside_userdata(card6c) == out_before_6c
          and "boot slot USB stamp changed" in t6c
          and "returning from recovery to externally flashed normal boot slot" in t6c,
          t6c[-400:])
    card6c.unlink(missing_ok=True)
