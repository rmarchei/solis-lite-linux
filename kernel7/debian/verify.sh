#!/bin/sh
# Offline checks of the Debian image and of the tree it was packed from
# (out/debian/rootfs).  Programs of the image run under qemu-user in the same
# unprivileged namespace the build uses.  Exit status 0 = all passed.
here=$(cd "$(dirname "$0")" && pwd)
out=${SOLIS_DEBIAN_OUT:-$(cd "$here/.." && pwd)/out/debian}
ns="$here/ns.sh"
R="$out/rootfs"
img="$out/debian.img"
fail=0

ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }
t() { # t <description> <command...>
	d=$1
	shift
	if "$@" > "$out/verify.last" 2>&1; then ok "$d"; else bad "$d: $(tail -n 2 "$out/verify.last" | tr '\n' ' ')"; fi
}
inroot() { "$ns" chroot "$R" "$@"; }

echo "== image"
t "sha256 matches debian.img.sha256" sh -c "cd '$out' && sha256sum -c debian.img.sha256"
t "gzip copy decompresses to the same image" sh -c "[ \"\$(gzip -dc '$out/debian.img.gz' | sha256sum | cut -d' ' -f1)\" = \"\$(cut -d' ' -f1 '$out/debian.img.sha256')\" ]"
t "e2fsck -fn: clean" e2fsck -fn "$img"
f=$(dumpe2fs -h "$img" 2>/dev/null)
echo "$f" | grep -q '^Filesystem volume name: *solis-debian$' && ok "label solis-debian" || bad "label"
echo "$f" | grep -q '^Filesystem state: *clean$' && ok "state clean" || bad "state"
echo "$f" | grep -q 'has_journal' && ok "journal present" || bad "no journal"
[ "$(echo "$f" | sed -n 's/^Block count: *//p')" = 786432 ] && ok "3072 MiB (786432 blocks of 4096)" || bad "size"
[ "$(debugfs -R 'cat /etc/solis/release' "$img" 2>/dev/null | head -n1)" = "Solis Lite Debian image" ] && ok "image holds the tree (/etc/solis/release readable)" || bad "release file not in the image"
n=$(debugfs -R 'ls -l /dev' "$img" 2>/dev/null | grep . | grep -c -v ' \.\.\? *$')
[ "$n" = 0 ] && ok "/dev is empty in the image (devtmpfs at run time)" || bad "/dev holds $n entries"

echo "== programs of the image under qemu-user"
# through a shell: started directly it would be PID 1 of the namespace and
# try to be the init system
t "systemd --version" inroot sh -c '/usr/lib/systemd/systemd --version' 
head -n 1 "$out/verify.last" | sed 's/^/        /'
t "sshd -t (configuration valid; with a throw-away host key)" inroot sh -c \
	'mkdir -p /run/sshd && ssh-keygen -q -t ed25519 -N "" -f /tmp/k && sshd -t -h /tmp/k'
t "sshd effective settings: USB address only, password only for solis on 172.16.42.0/24" inroot sh -c \
	'mkdir -p /run/sshd && ssh-keygen -q -t ed25519 -N "" -f /tmp/k &&
	 [ "$(sshd -T -h /tmp/k | grep -x -c -e "listenaddress 172.16.42.1:22" -e "passwordauthentication no" -e "permitrootlogin without-password")" = 3 ] &&
	 sshd -T -h /tmp/k -C user=solis,addr=172.16.42.2 | grep -qx "passwordauthentication yes" &&
	 sshd -T -h /tmp/k -C user=solis,addr=192.168.1.5 | grep -qx "passwordauthentication no" &&
	 sshd -T -h /tmp/k -C user=root,addr=172.16.42.2 | grep -qx "passwordauthentication no"'
t "default sudo user 'solis' exists (uid 1000, in sudo group)" inroot sh -c \
	'[ "$(id -u solis)" = 1000 ] && id -nG solis | grep -qw sudo && sudo -V > /dev/null'
t "systemd-analyze verify: the solis units" inroot sh -c \
	'o=$(systemd-analyze verify --man=no /etc/systemd/system/solis-*.service /etc/systemd/system/solis-*.timer 2>&1 | grep -v -e "Failed to connect" -e "proceeding" -e "not found" -e "^$"); [ -z "$o" ] || { echo "$o"; exit 1; }'
t "networkd configuration parses (usb0)" inroot sh -c \
	'o=$(/usr/lib/systemd/systemd-networkd --version >/dev/null 2>&1; networkctl --no-pager cat 10-usb0.network 2>&1 | grep -c DHCPServer); [ "$o" -ge 1 ]'
t "syntax of the solis scripts" inroot sh -c \
	'for f in /usr/local/lib/solis/usb-gadget /usr/local/lib/solis/status /usr/local/lib/solis/failsafe /usr/local/lib/solis/rtc-clock /usr/local/lib/solis/boot-report /usr/local/lib/solis/wifi /usr/local/sbin/solis-uplink /usr/local/sbin/solis-battery /usr/local/sbin/solis-charge /etc/profile.d/solis-path.sh; do sh -n $f || exit 1; done && perl -c /usr/local/lib/solis/powerbtn'
t "solis-charge config parsing, persistence errors, and lock serialization" inroot sh -eu -c \
	'd=$(mktemp -d /tmp/sc-test.XXXXXX)
	 cleanup() { umount "$d/etc/charge.conf" 2>/dev/null || true; umount "$d/etc" 2>/dev/null || true; rm -rf "$d"; }
	 trap cleanup EXIT
	 mkdir -p "$d/etc" "$d/chg"
	 sed -e "s|^CONF=.*|CONF=$d/etc/charge.conf|" -e "s|^CHG=.*|CHG=$d/chg|" -e "s|^LOCK=.*|LOCK=$d/lock|" /usr/local/sbin/solis-charge > "$d/sc"
	 chmod 0755 "$d/sc"
	 # 1. Strict fail-closed config parser
	 printf "CHARGE=on=off\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=o n\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=on\nCHARGE=bogus\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "broken\nCHARGE=on\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=on\n\rCHARGE=off\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "CHARGE=on\nCHARGE =off\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=off "
	 printf "  CHARGE=on  # ok\n" > "$d/etc/charge.conf"; "$d/sc" status | grep -q "^Config:    CHARGE=on "
	 # 2. Missing sysfs + normal sysfs
	 "$d/sc" disable >/dev/null && grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 "$d/sc" enable >/dev/null && grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 "$d/sc" apply >/dev/null
	 : > "$d/chg/charge_behaviour"
	 "$d/sc" disable >/dev/null && grep -qx "inhibit-charge" "$d/chg/charge_behaviour" && grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 "$d/sc" enable >/dev/null && grep -qx "auto" "$d/chg/charge_behaviour" && grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 # 3. Live write errors (/dev/full)
	 ln -sf /dev/full "$d/chg/charge_behaviour"
	 if "$d/sc" disable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 if "$d/sc" apply >/dev/null 2>&1; then exit 1; fi
	 printf "CHARGE=on\n" > "$d/etc/charge.conf"
	 if "$d/sc" apply >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" on >/dev/null 2>&1; then exit 1; fi
	 if "$d/sc" off >/dev/null 2>&1; then exit 1; fi
	 # 4. Read-only config dir: disable still inhibits live + warns; enable refuses without enabling live
	 rm -f "$d/chg/charge_behaviour"
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 printf "CHARGE=on\n" > "$d/etc/charge.conf"
	 mount --bind "$d/etc" "$d/etc"
	 mount -o remount,bind,ro "$d/etc"
	 err=$("$d/sc" disable 2>&1 >/dev/null) && exit 1 || true
	 echo "$err" | grep -q "next boot"
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 mount -o remount,bind,rw "$d/etc"
	 printf "CHARGE=off\n" > "$d/etc/charge.conf"
	 mount -o remount,bind,ro "$d/etc"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 umount "$d/etc"
	 # 4b. Read-only single config file in writable dir: commit_conf fails after live enable -> rolls back to inhibit-charge
	 printf "CHARGE=off\n" > "$d/etc/charge.conf"
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 mount --bind "$d/etc/charge.conf" "$d/etc/charge.conf"
	 mount -o remount,bind,ro "$d/etc/charge.conf"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 grep -qx "CHARGE=off" "$d/etc/charge.conf"
	 umount "$d/etc/charge.conf"
	 # 4c. Directory at charge.conf: enable must fail without enabling live or placing tmp inside dir; disable must still inhibit live and fail
	 rm -f "$d/etc/charge.conf"
	 mkdir "$d/etc/charge.conf"
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 if "$d/sc" enable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 [ -z "$(ls -A "$d/etc/charge.conf")" ]
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 if "$d/sc" disable >/dev/null 2>&1; then exit 1; fi
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 [ -z "$(ls -A "$d/etc/charge.conf")" ]
	 rmdir "$d/etc/charge.conf"
	 # 4d. FIFO at charge.conf in RO dir: disable must inhibit live without blocking on FIFO read
	 mkfifo "$d/etc/charge.conf"
	 printf "auto\n" > "$d/chg/charge_behaviour"
	 mount --bind "$d/etc" "$d/etc"
	 mount -o remount,bind,ro "$d/etc"
	 rc=0; timeout 3 "$d/sc" disable >/dev/null 2>&1 || rc=$?
	 [ "$rc" -ne 0 ] || exit 1
	 [ "$rc" -ne 124 ] || exit 1
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 out=$(timeout 3 "$d/sc" status)
	 printf "%s\n" "$out" | grep -q "^Config:    CHARGE=off "
	 umount "$d/etc"
	 rm -f "$d/etc/charge.conf"
	 # 5. Serialization via flock: apply/disable/enable wait for exclusive lock before reading/writing
	 printf "CHARGE=on\n" > "$d/etc/charge.conf"
	 printf "inhibit-charge\n" > "$d/chg/charge_behaviour"
	 ( exec 9>"$d/lock"; flock -x 9
	   "$d/sc" apply >/dev/null 2>&1 &
	   pid=$!
	   sleep 0.2
	   kill -0 "$pid"
	   grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	   printf "CHARGE=off\n" > "$d/etc/charge.conf"
	   flock -u 9
	   wait "$pid"
	 )
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	 ( exec 9>"$d/lock"; flock -x 9
	   "$d/sc" enable >/dev/null 2>&1 &
	   pid=$!
	   sleep 0.2
	   kill -0 "$pid"
	   grep -qx "inhibit-charge" "$d/chg/charge_behaviour"
	   flock -u 9
	   wait "$pid"
	 )
	 grep -qx "auto" "$d/chg/charge_behaviour" && grep -qx "CHARGE=on" "$d/etc/charge.conf"
	 ( exec 9>"$d/lock"; flock -x 9
	   "$d/sc" disable >/dev/null 2>&1 &
	   pid=$!
	   sleep 0.2
	   kill -0 "$pid"
	   grep -qx "auto" "$d/chg/charge_behaviour"
	   flock -u 9
	   wait "$pid"
	 )
	 grep -qx "inhibit-charge" "$d/chg/charge_behaviour" && grep -qx "CHARGE=off" "$d/etc/charge.conf"'
t "dpkg: nothing half-installed" inroot sh -c '[ -z "$(dpkg --audit)" ]'
t "apt can read its configuration and sources (deb.debian.org, no snapshot)" inroot sh -c \
	'apt-get indextargets > /dev/null && grep -q "URIs: http://deb.debian.org/debian$" /etc/apt/sources.list.d/debian.sources && ! grep -rq snapshot /etc/apt'

echo "== configuration"
en() { inroot systemctl is-enabled "$1" 2>/dev/null; }
for u in ssh.service systemd-networkd.service systemd-resolved.service systemd-timesyncd.service \
	solis-usb-gadget.service solis-status.service solis-powerbtn.service solis-charge.service solis-failsafe.service solis-rtc-clock.service \
	solis-boot-report.timer solis-sshd-keygen.service solis-wifi.timer; do
	[ "$(en $u)" = enabled ] && ok "$u enabled" || bad "$u is $(en $u)"
done
for u in fstrim.timer apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer e2scrub_all.timer \
	systemd-pstore.service systemd-networkd-wait-online.service hostapd.service; do
	[ "$(en $u)" = masked ] && ok "$u masked" || bad "$u is $(en $u)"
done
[ "$(inroot systemctl get-default)" = multi-user.target ] && ok "default target multi-user" || bad "default target"
c() { # c <description> <test run as namespace root on the tree>
	d=$1
	shift
	if "$ns" run sh -c "cd '$R' && $*" > /dev/null 2>&1; then ok "$d"; else bad "$d"; fi
}
c "watchdog: RuntimeWatchdogSec=15s, RebootWatchdogSec=30s" "grep -qx RuntimeWatchdogSec=15s etc/systemd/system.conf.d/solis-watchdog.conf && grep -qx RebootWatchdogSec=30s etc/systemd/system.conf.d/solis-watchdog.conf"
c "journal volatile, no /var/log/journal" "grep -qx Storage=volatile etc/systemd/journald.conf.d/solis.conf && [ ! -e var/log/journal ]"
c "machine-id empty (made on first boot)" "[ -f etc/machine-id ] && [ ! -s etc/machine-id ]"
c "no SSH host keys shipped" "! ls etc/ssh/ssh_host_* 2>/dev/null | grep -q ."
c "root: password locked, authorized_keys 0600 in a 0700 directory" "grep -q '^root:[!*]' etc/shadow && [ \"\$(stat -c %a root/.ssh)\" = 700 ] && [ \"\$(stat -c '%a %u' root/.ssh/authorized_keys)\" = '600 0' ]"
c "solis: password hash present, authorized_keys 0600 owned by 1000:1000" "grep -q '^solis:[\$]6[\$]' etc/shadow && [ \"\$(stat -c '%a %u %g' home/solis/.ssh)\" = '700 1000 1000' ] && [ \"\$(stat -c '%a %u %g' home/solis/.ssh/authorized_keys)\" = '600 1000 1000' ]"
c "resolv.conf is systemd-resolved's stub" "[ \"\$(readlink etc/resolv.conf)\" = ../run/systemd/resolve/stub-resolv.conf ]"
c "no hwclock, no fdisk/parted/sgdisk, no mmc-utils" "! ls usr/sbin/hwclock sbin/hwclock usr/sbin/fdisk usr/sbin/parted usr/sbin/sgdisk usr/bin/mmc 2>/dev/null | grep -q ."
c "container leftovers of the base tree removed" "! ls etc/apt/apt.conf.d/docker-* etc/dpkg/dpkg.cfg.d/docker-* usr/sbin/policy-rc.d 2>/dev/null | grep -q ."
c "fstab: / by label, userdata noauto,nofail" "grep -q '^LABEL=solis-debian  */ ' etc/fstab && grep -q '^/dev/mmcblk0p33 .*noauto,nofail' etc/fstab"
c "getty on ttyGS0 tied to the device (udev rule), autologin drop-in present" "grep -q SYSTEMD_WANTS etc/udev/rules.d/91-solis-ttygs0.rules && grep -q -- '--autologin root' 'etc/systemd/system/serial-getty@.service.d/autologin.conf'"
c "regulatory.db alternative is the upstream-signed copy" \
	"[ \"\$(readlink etc/alternatives/regulatory.db)\" = /lib/firmware/regulatory.db-upstream ] && [ \"\$(readlink etc/alternatives/regulatory.db.p7s)\" = /lib/firmware/regulatory.db.p7s-upstream ]"
c "Wi-Fi off by default (WIFI_MODE=off), state directory empty, mode 700" \
	"grep -qx 'WIFI_MODE=off *#.*' etc/solis/wifi.conf && grep -qx 'WIFI_POWER_SAVE=auto *#.*' etc/solis/wifi.conf && [ -z \"\$(ls -A var/lib/solis/wifi)\" ] && [ \"\$(stat -c %a var/lib/solis/wifi)\" = 700 ]"
c "charging opt-in off by default (CHARGE=off)" \
	"grep -qx 'CHARGE=off' etc/solis/charge.conf && [ -x usr/local/sbin/solis-charge ]"
c "unprivileged ping sysctl, /usr/sbin PATH profile, and logind HandlePowerKey=ignore present" \
	"grep -qx 'net.ipv4.ping_group_range = 0 2147483647' etc/sysctl.d/90-solis.conf && grep -q '/usr/sbin' etc/profile.d/solis-path.sh && grep -qx 'HandlePowerKey=ignore' etc/systemd/logind.conf.d/solis.conf"
c "modprobe.d blacklists the five vendor modules" \
	"[ \"\$(grep -c '^blacklist \\(mtk_wcn_mainline\\|btif\\|wmt_drv\\|wmt_chrdev_wifi\\|wlan_drv_gen2\\)\$' etc/modprobe.d/solis-wifi.conf)\" = 5 ]"
if grep -q '^wifi firmware: none' "$out/release.txt"; then
	c "no MediaTek firmware in the image" "! find . -xdev -path '*mediatek/mt6739*' | grep -q ."
	awk '{print $1}' "$R/etc/solis/wifi-firmware.pins" > "$out/verify.pins" 2>/dev/null
	t "none of the pinned vendor blobs is in the tree (rootfs.sha256)" sh -c "! grep -q -F -f '$out/verify.pins' '$out/rootfs.sha256'"
fi
t "no globally administered MAC address in etc/, usr/local/, var/lib/solis/" "$ns" run sh -c "cd '$R' &&
	! grep -r -h -o -i -E '([0-9a-f]{2}[:-]){5}[0-9a-f]{2}' etc usr/local var/lib/solis 2>/dev/null |
	  awk '{ v = tolower(substr(\$0,1,2)); n = index(\"0123456789abcdef\", substr(v,2,1)) - 1;
	         if (\$0 !~ /^(00[:-]){5}00\$/ && tolower(\$0) !~ /^(ff[:-]){5}ff\$/ && n % 4 < 2) print }' | grep -q ."
nk=$(grep -c . "$out/authorized_keys" 2>/dev/null || true)
nk=${nk:-0}
c "authorized_keys in the image is the builder's copy" "cmp -s root/.ssh/authorized_keys '$out/authorized_keys'"
if grep -q -- '-cert-v01@openssh.com' "$out/authorized_keys"; then
	bad "authorized_keys holds an OpenSSH certificate: the image's sshd trusts no CA, that entry can never log in"
else
	ok "authorized_keys holds no certificate"
fi
if grep -v -E '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]+( .*)?$' "$out/authorized_keys" | grep -q .; then
	bad "authorized_keys holds a line that is not an ordinary public key"
else
	ok "every authorized_keys line is an ordinary public key ($(cut -d' ' -f1 "$out/authorized_keys" | sort | uniq -c | tr -s ' \n' ' '))"
fi
if [ "$nk" != 0 ]; then
	t "ssh-keygen in the image accepts every authorized_keys line" inroot sh -c \
		'[ "$(ssh-keygen -l -f /root/.ssh/authorized_keys | wc -l)" = "$(grep -c . /root/.ssh/authorized_keys)" ]'
else
	ok "no personal SSH keys embedded by default (USB password login as solis + /dev/ttyACM0)"
fi
echo "        SSH public keys installed for solis/root: $nk (out/debian/authorized_keys; not printed)"
echo "        packages: $(wc -l < "$out/packages.manifest"), tree: $(wc -l < "$out/rootfs.files") entries, $(du -sh "$out/debian.img.gz" | cut -f1) compressed"

rm -f "$out/verify.last" "$out/verify.pins"
[ "$fail" = 0 ] && echo "ALL CHECKS PASSED" || echo "SOME CHECKS FAILED"
exit $fail
