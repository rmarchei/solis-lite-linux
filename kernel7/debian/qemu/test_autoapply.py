"""
End-to-end ARM32 QEMU tests for automatic on-device A/B kernel updates
(stage-3 initramfs /etc/solis/boot-apply + unmodified /etc/solis/solis-flash
+ Debian solis-bootimg / solis-boot-finalize.service):

  A1  Full 6-boot automatic A/B upgrade:
        Boot 1 (normal)   -> write-recovery + next_boot=recovery
        Boot 2 (recovery) -> REAL Debian trial boot + solis-boot-finalize writes
                             boot-apply.trial-ok & arms next_boot=recovery
        Boot 3 (recovery) -> S0 bcb-set (boot still orig)
        Boot 4 (recovery) -> S1 write-boot (boot==C, BCB=set)
        Boot 5 (recovery) -> S2 bcb-clear (BCB=0, boot==rec==C)
        Boot 6 (normal)   -> Debian boot with RESULT=complete & boot-apply.meta removed
  A2  Bad-kernel automatic rollback (trial boot failed before trial-ok ->
      normal sees rec==C && boot!=C && BCB==clear -> refuses retry with zero
      flash writes, boots Debian on old kernel, records boot-apply.failed & warns)
  A3  Mid-write-boot power-loss recovery during S1 (corrupted boot + BCB==set ->
      recovery auto-recovers S1 write-boot + S2 bcb-clear)
  A4  Safety refusals: /.disable-debian skips auto-apply bit-for-bit unchanged;
      1-byte tampered candidate.img rejected before touching flash
  A5  Malformed BYTES=020480000 (octal crash guard): does NOT crash PID 1,
      records RESULT=invalid-meta, boots Debian cleanly with zero flash writes
  A6  Torn BCB self-healing in normal mode (torn-clear after S2, torn-set after S0)
  A7  Stale ARMED_FROM_NOTES guard: refuses to overwrite externally flashed boot slot
      and finalizer removes stale boot-apply.meta
"""
import hashlib
import os
import re
import shutil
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
        sshtrial_src = K7 / "debian/overlay/etc/systemd/system/ssh.service.d/10-solis-trial.conf"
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
            "mkdir /etc/systemd/system/ssh.service.d",
            "rm /etc/systemd/system/ssh.service.d/10-solis-trial.conf",
            f"write {sshtrial_src} /etc/systemd/system/ssh.service.d/10-solis-trial.conf",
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
    print("\n== automatic on-device A/B kernel update (boot-apply + solis-flash)", flush=True)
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
        f"SOLIS_REV=r28\n"
        f"PKG_VER=7.3.6-solis28\n"
        f"IMAGE=/boot/solis-boot-7.3.6-solis-wifi7.img\n"
        f"SHA256={c_sha}\n"
        f"BYTES={c_len}\n"
        f"NOTES_SHA256={cand_notes}\n"
        f"TREE_ID={cand_tree}\n"
        f"BOOT_BUNDLE_ID={cand_bid}\n"
    )

    # --- A1: Full 6-boot happy-path automatic A/B kernel upgrade with REAL Debian trial gate ---
    card1 = _seed_direct_card("aa-A1", orig_boot, cand_boot, meta_text)
    p0 = WORK / "work-aa-A1-p0.img"
    shutil.copyfile(card1, p0)
    para_tail_0 = read_sectors(card1, PARA_START, 1)[32:]
    env_pic_0 = (read_sectors(card1, PARA_START + 256, 64), read_sectors(card1, PARA_START + 512, 1))

    # Boot 1: normal mode -> writes recovery + arms /run/sim-next-boot -> halts
    t1, d1 = _run_step_boot(
        card1, "A1-b1", "normal",
        extra_conf="SOLIS_BOOT_APPLY_NEXT_BOOT=/run/sim-next-boot\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1 Boot 1 (normal -> write-recovery): wrote verified candidate to recovery, armed next_boot=recovery, boot & para untouched",
          d1 and "recovery verified & next_boot=recovery armed" in t1
          and sha_region(card1, REC_START, c_secs) == c_sha
          and sha_region(card1, BOOT_START, b_secs) == b_sha
          and read_sectors(card1, PARA_START, 1)[:32] == b"\x00" * 32
          and _sha_card_except(card1, [(REC_START, c_secs)]) == _sha_card_except(p0, [(REC_START, c_secs)]),
          t1[-400:])

    # Save snapshot right after Boot 1 (before trial-ok) for A2 (bad-kernel rollback test!)
    card2 = WORK / "work-aa-A2.img"
    shutil.copyfile(card1, card2)

    # Boot 2: recovery mode -> REAL Debian trial boot (NO promotion yet! SSH held by 10-solis-trial.conf; solis-boot-finalize writes trial-ok & arms next_boot=recovery)
    ok2_trial, out2_trial, t2_trial = _boot_debian_and_run(
        card1, "A1-b2-trial", "recovery",
        "cat /run/solis-boot-apply.status; "
        "grep '^BOOT_APPLY=' /run/solis-boot.id; "
        "printf 'SSH_ACTIVE=%s\\n' \"$(systemctl is-active ssh.service 2>/dev/null || true)\"; "
        "cat /var/lib/solis/boot-apply.trial-ok; "
        "printf 'NEXT_BOOT=%s\\n' \"$(cat /run/sim-next-boot 2>/dev/null)\"",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NEXT_BOOT=/run/sim-next-boot\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1 Boot 2 (recovery -> real Debian trial): boots full Debian with SSH held, writes boot-apply.trial-ok & arms next_boot=recovery, boot & para untouched",
          ok2_trial and "RESULT=trial-booting" in out2_trial
          and "BOOT_APPLY=1" in out2_trial
          and "SSH_ACTIVE=inactive" in out2_trial
          and f"SHA256={c_sha}" in out2_trial
          and "NEXT_BOOT=recovery" in out2_trial
          and sha_region(card1, BOOT_START, b_secs) == b_sha
          and read_sectors(card1, PARA_START, 1)[:32] == b"\x00" * 32,
          out2_trial[-500:] if out2_trial else t2_trial[-400:])

    # Boot 3: recovery mode (trial-ok present!) -> S0 bcb-set
    t3, d3 = _run_step_boot(
        card1, "A1-b3-s0", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1 Boot 3 (recovery S0 -> bcb-set): set BCB=boot-recovery after Debian trial confirmation, boot still orig, ENV/PICACHU untouched",
          d3 and "promote-step verified" in t3
          and read_sectors(card1, PARA_START, 1)[:32] == b"boot-recovery" + b"\x00" * 19
          and read_sectors(card1, PARA_START, 1)[32:] == para_tail_0
          and (read_sectors(card1, PARA_START + 256, 64), read_sectors(card1, PARA_START + 512, 1)) == env_pic_0
          and sha_region(card1, BOOT_START, b_secs) == b_sha,
          t3[-400:])

    # Save snapshot right after Boot 3 for A3 (mid-write-boot power-loss recovery test!)
    card3 = WORK / "work-aa-A3.img"
    shutil.copyfile(card1, card3)

    # Boot 4: recovery mode -> S1 write-boot
    t4, d4 = _run_step_boot(
        card1, "A1-b4-s1", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1 Boot 4 (recovery S1 -> write-boot): promoted verified candidate to boot, BCB still set",
          d4 and "promote-step verified" in t4
          and sha_region(card1, BOOT_START, c_secs) == c_sha
          and sha_region(card1, REC_START, c_secs) == c_sha
          and read_sectors(card1, PARA_START, 1)[:32] == b"boot-recovery" + b"\x00" * 19,
          t4[-400:])

    # Boot 5: recovery mode -> S2 bcb-clear
    t5, d5 = _run_step_boot(
        card1, "A1-b5-s2", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A1 Boot 5 (recovery S2 -> bcb-clear): cleared BCB to 32 zero bytes, boot==rec==candidate",
          d5 and "promote-step verified" in t5
          and read_sectors(card1, PARA_START, 1)[:32] == b"\x00" * 32
          and read_sectors(card1, PARA_START, 1)[32:] == para_tail_0
          and sha_region(card1, BOOT_START, c_secs) == c_sha
          and sha_region(card1, REC_START, c_secs) == c_sha,
          t5[-400:])

    # Boot 6: normal mode -> RESULT=complete + SSH active + solis-boot-finalize REMOVES boot-apply.meta & boot-apply.trial-ok!
    ok6, out6, t6 = _boot_debian_and_run(
        card1, "A1-b6-done", "normal",
        "cat /run/solis-boot-apply.status; "
        "printf 'SSH_ACTIVE=%s\\n' \"$(systemctl is-active ssh.service 2>/dev/null || true)\"; "
        "if [ ! -e /var/lib/solis/boot-apply.meta ] && [ ! -e /var/lib/solis/boot-apply.trial-ok ]; then echo MARKERS_CLEARED; else ls -la /var/lib/solis/boot-apply.*; fi",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1",
    )
    check("A1 Boot 6 (normal S3 -> Debian finalized): RESULT=complete, SSH active, and boot-apply.meta + trial-ok removed",
          ok6 and "RESULT=complete" in out6 and f"SHA256={c_sha}" in out6 and "SSH_ACTIVE=active" in out6 and "MARKERS_CLEARED" in out6,
          out6[-500:] if out6 else t6[-400:])
    card1.unlink(missing_ok=True)
    p0.unlink(missing_ok=True)

    # --- A2: Bad-kernel automatic rollback (NO infinite loop!) ---
    out_before_a2 = outside_userdata(card2)
    ok2, out2, t2_rb = _boot_debian_and_run(
        card2, "A2-rollback", "normal",
        "cat /run/solis-boot-apply.status; "
        "ls -la /var/lib/solis/boot-apply.* 2>&1; "
        "solis boot status; "
        "/etc/update-motd.d/20-solis",
    )
    check("A2 (bad-kernel rollback): refuses retry with zero flash writes, boots Debian on old kernel, records boot-apply.failed & warns",
          ok2 and outside_userdata(card2) == out_before_a2
          and "RESULT=rollback" in out2
          and "boot-apply.failed" in out2
          and "ROLLED BACK" in out2
          and "failed trial boot and rolled back" in out2,
          out2[-600:] if out2 else t2_rb[-400:])
    card2.unlink(missing_ok=True)

    # --- A3: Power-loss mid-write-boot recovery during S1 ---
    _write_sectors(card3, BOOT_START, b"\xaa" * 65536)
    t3a, d3a = _run_step_boot(
        card3, "A3-s1", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    t3b, d3b = _run_step_boot(
        card3, "A3-s2", "recovery",
        extra_conf="SOLIS_BOOT_APPLY_TEST_RUN_MATCH=1\nSOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A3 (mid-write-boot power loss): recovery auto-recovers corrupted boot slot (S1) and clears BCB (S2)",
          d3a and d3b
          and sha_region(card3, BOOT_START, c_secs) == c_sha
          and sha_region(card3, REC_START, c_secs) == c_sha
          and read_sectors(card3, PARA_START, 1)[:32] == b"\x00" * 32
          and (read_sectors(card3, PARA_START + 256, 64), read_sectors(card3, PARA_START + 512, 1)) == env_pic_0,
          t3a[-300:] + "\n" + t3b[-300:])
    card3.unlink(missing_ok=True)

    # --- A4a: /.disable-debian skips auto-apply cleanly with card bit-for-bit unchanged ---
    card4a = _seed_direct_card("aa-A4a", orig_boot, cand_boot, meta_text, disable_debian=True)
    sha4a_before = sha_region(card4a, 0, CARD)
    rd4a = initrd_with("aa-A4a", {})
    m4a = Machine(card4a, "aa-A4a", qemu_args=("-dtb", str(virt_dtb("normal"))),
                  serial=True, initrd=rd4a)
    try:
        hit_rescue = bool(m4a.expect(r"continuing as the rescue system", 90))
        m4a.kill()
    finally:
        rd4a.unlink(missing_ok=True)
    check("A4a (/.disable-debian bypass): skips boot-apply, enters rescue shell, card bit-for-bit unchanged",
          hit_rescue and sha_region(card4a, 0, CARD) == sha4a_before)
    card4a.unlink(missing_ok=True)

    # --- A4b: Tampered candidate.img rejected before touching flash ---
    bad_cand = bytearray(cand_boot)
    bad_cand[4096] ^= 0xff
    card4b = _seed_direct_card("aa-A4b", orig_boot, bytes(bad_cand), meta_text)
    out_before_4b = outside_userdata(card4b)
    ok4b, out4b, t4b = _boot_debian_and_run(
        card4b, "A4b-tamper", "normal",
        "cat /run/solis-boot-apply.status",
    )
    check("A4b (tampered candidate.img): rejected SHA-256 mismatch, zero writes outside userdata, boots Debian on safe old kernel",
          ok4b and outside_userdata(card4b) == out_before_4b
          and "RESULT=error" in out4b and "REASON=candidate-sha-mismatch" in out4b,
          out4b[-400:] if out4b else t4b[-400:])
    card4b.unlink(missing_ok=True)

    # --- A5: Malformed BYTES=020480000 (octal crash regression guard, Claude M3) ---
    bad_octal_meta = re.sub(r"^BYTES=.*$", "BYTES=020480000", meta_text, flags=re.M)
    card5 = _seed_direct_card("aa-A5", orig_boot, cand_boot, bad_octal_meta)
    out_before_5 = outside_userdata(card5)
    ok5, out5, t5_oct = _boot_debian_and_run(
        card5, "A5-octal", "normal",
        "cat /run/solis-boot-apply.status",
    )
    check("A5 (malformed octal BYTES=020480000): does NOT crash PID 1, records RESULT=invalid-meta, zero flash writes",
          ok5 and outside_userdata(card5) == out_before_5
          and "RESULT=invalid-meta" in out5,
          out5[-400:] if out5 else t5_oct[-400:])
    card5.unlink(missing_ok=True)

    # --- A6a: Torn BCB (torn-clear after S2 with boot==C) self-heals in normal mode ---
    torn_clear = b"\x00\x00\x00\x00-recovery"
    card6a = _seed_direct_card("aa-A6a", cand_boot, cand_boot, meta_text, rec_bytes=cand_boot, bcb_cmd=torn_clear)
    t6a, d6a = _run_step_boot(
        card6a, "A6a-torn-clear", "normal",
        extra_conf="SOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A6a (torn-clear BCB self-heal): clears torn BCB in normal mode, boot & ENV/PICACHU intact",
          d6a and "torn BCB cleared" in t6a
          and read_sectors(card6a, PARA_START, 1)[:32] == b"\x00" * 32
          and read_sectors(card6a, PARA_START, 1)[32:] == para_tail_0
          and (read_sectors(card6a, PARA_START + 256, 64), read_sectors(card6a, PARA_START + 512, 1)) == env_pic_0
          and sha_region(card6a, BOOT_START, c_secs) == c_sha,
          t6a[-400:])
    card6a.unlink(missing_ok=True)

    # --- A6b: Torn BCB (torn-set after S0 with boot==orig) self-heals in normal mode ---
    torn_set = b"boot-r"
    card6b = _seed_direct_card("aa-A6b", orig_boot, cand_boot, meta_text, rec_bytes=cand_boot, bcb_cmd=torn_set)
    t6b, d6b = _run_step_boot(
        card6b, "A6b-torn-set", "normal",
        extra_conf="SOLIS_BOOT_APPLY_NO_REBOOT=1",
    )
    check("A6b (torn-set BCB self-heal): clears torn BCB against untouched orig boot slot",
          d6b and "torn BCB cleared" in t6b
          and read_sectors(card6b, PARA_START, 1)[:32] == b"\x00" * 32
          and read_sectors(card6b, PARA_START, 1)[32:] == para_tail_0
          and sha_region(card6b, BOOT_START, b_secs) == b_sha,
          t6b[-400:])
    card6b.unlink(missing_ok=True)

    # --- A7: Stale ARMED_FROM_NOTES mismatch (externally flashed different boot slot) ---
    stale_meta = meta_text + f"ARMED_FROM_NOTES={'0' * 64}\nARMED_FROM_TREE={'1' * 64}\n"
    card7 = _seed_direct_card("aa-A7", orig_boot, cand_boot, stale_meta)
    out_before_7 = outside_userdata(card7)
    ok7, out7, t7 = _boot_debian_and_run(
        card7, "A7-stale", "normal",
        "cat /run/solis-boot-apply.status; "
        "if [ ! -e /var/lib/solis/boot-apply.meta ]; then echo STALE_CLEARED; else ls -la /var/lib/solis/boot-apply.*; fi",
    )
    check("A7 (stale ARMED_FROM_NOTES): refuses to overwrite externally flashed boot slot, clears stale meta",
          ok7 and outside_userdata(card7) == out_before_7
          and "RESULT=stale" in out7 and "REASON=boot-changed-externally" in out7 and "STALE_CLEARED" in out7,
          out7[-400:] if out7 else t7[-400:])
    card7.unlink(missing_ok=True)
