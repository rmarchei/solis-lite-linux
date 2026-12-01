#!/bin/sh
# Runs inside the image (chroot, as root) after overlay/ has been copied in.
set -e

# --- what the Docker base tree carries on top of "debootstrap --variant=minbase"
# (apt/dpkg speed-ups for containers, and a policy-rc.d that forbids starting
# services): a real system wants none of it
rm -f /etc/apt/apt.conf.d/docker-* /etc/dpkg/dpkg.cfg.d/docker-* /usr/sbin/policy-rc.d

# --- services
systemctl enable \
	systemd-networkd.service \
	solis-rtc-clock.service \
	solis-usb-gadget.service \
	solis-status.service \
	solis-powerbtn.service \
	solis-charge.service \
	solis-failsafe.service \
	solis-boot-report.timer \
	solis-sshd-keygen.service \
	solis-wifi.timer \
	solis-bt.timer
# (the getty on the USB serial port is started by udev when ttyGS0 appears:
# /etc/udev/rules.d/91-solis-ttygs0.rules)
# headless: no display manager will ever want graphical.target
systemctl set-default multi-user.target
# nothing to manage yet; started by udev per interface when Wi-Fi is enabled
systemctl disable wpa_supplicant.service
# bluez enables bluetooth.service; solis-bt starts it when /etc/solis/bt.conf
# says so (disabled, not masked: the D-Bus activation alias goes with it)
systemctl disable bluetooth.service
# Masked, not just disabled:
#  - periodic jobs that download or rewrite things on their own
#  - fstrim: in loop mode a discard on the root would punch holes into
#    debian.img, i.e. change block allocation on Android's filesystem
#  - wait-online: usb0 is only "online" while a host is attached
#  - systemd-pstore: would move the previous boot's kernel log out of pstore
#  - hostapd.service: AP mode is started on ap0 by solis-wifi-ap.service
systemctl mask \
	apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer \
	fstrim.timer e2scrub_all.timer e2scrub_reap.service \
	systemd-networkd-wait-online.service \
	systemd-pstore.service \
	hostapd.service
# In direct mode / is a partition of the eMMC: no mount or swap unit may ever
# be generated from the type GUIDs of Android's other partitions.  The same
# mask as solis-system's postinst makes.
mkdir -p /etc/systemd/system-generators
ln -s /usr/share/solis-system/gpt-auto-generator.mask /etc/systemd/system-generators/systemd-gpt-auto-generator

# --- Wi-Fi: upstream-signed regulatory.db (mainline 7.3.6 carries sforshee/wens
# keys, not Debian's), persistent fail-safe state directory, CLI symlink
update-alternatives --set regulatory.db /lib/firmware/regulatory.db-upstream
install -d -m 700 /var/lib/solis/wifi
ln -sf /usr/local/lib/solis/wifi /usr/local/sbin/solis-wifi

# --- Bluetooth: persistent fail-safe state directory, CLI symlink (shares
# /usr/local/lib/solis/consys and the CONSYS lock with Wi-Fi). bt.conf can
# hold this unit's address (BT_ADDRESS): root only, after the overlay copy
# made it world-readable; solis-bt refuses to read it with any other mode.
install -d -m 700 /var/lib/solis/bt
ln -sf /usr/local/lib/solis/bt /usr/local/sbin/solis-bt
chown root:root /etc/solis/bt.conf
chmod 0600 /etc/solis/bt.conf

# --- accounts: root has no password (serial autologin or opt-in SSH key).
# Default admin user 'solis' (password 'solis', member of sudo) can log in by
# password ONLY over the USB link (see /etc/ssh/sshd_config.d/solis.conf).
# Fixed salt and shadow change-day keep the built image byte-reproducible.
passwd -l root > /dev/null
if ! id -u solis > /dev/null 2>&1; then
	useradd -m -u 1000 -U -G sudo -s /bin/bash solis
fi
# shellcheck disable=SC2016
printf 'solis:%s\n' '$6$solislite$RHHBzg5vHK/E.0sSPB7V9dAQqtAn/Al1BtzIbVEiCAxEeWGMD9ANuemXMM5A.y2VYccgLMtN.LK1KQFiVTzrW/' | chpasswd -e
chage -d 20000 solis
chown root:root /etc/sudoers.d /etc/sudoers.d/solis
chmod 0750 /etc/sudoers.d
chmod 0440 /etc/sudoers.d/solis
visudo -cf /etc/sudoers.d/solis > /dev/null
rm -f /etc/passwd- /etc/shadow- /etc/group- /etc/gshadow- /etc/subuid- /etc/subgid-

# --- per-device secrets and identifiers are made on first boot, not shipped
rm -f /etc/ssh/ssh_host_*
: > /etc/machine-id
if [ -d /var/lib/dbus ]; then
	rm -f /var/lib/dbus/machine-id
	ln -s /etc/machine-id /var/lib/dbus/machine-id
fi
rm -f /var/lib/systemd/random-seed /var/lib/systemd/credential.secret

# --- no journal on disk (journald.conf.d/solis.conf says volatile; without the
# directory nothing can change its mind)
rm -rf /var/log/journal

# --- mount point of Android's userdata
mkdir -p /mnt/userdata

# --- apt: the build used a snapshot; the running system uses the live archive
cat > /etc/apt/sources.list.d/debian.sources <<'SRC'
Types: deb
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: trixie-security
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp
SRC
rm -rf /var/lib/apt/lists/*
mkdir -p /var/lib/apt/lists/partial

# --- nothing with build-time content or timestamps inside
rm -f /var/log/dpkg.log /var/log/alternatives.log /var/log/bootstrap.log \
	/var/log/apt/history.log /var/log/apt/term.log /var/log/apt/eipp.log.xz \
	/var/cache/ldconfig/aux-cache /var/cache/debconf/*-old /var/lib/dpkg/*-old \
	/var/log/faillog /var/log/lastlog /var/log/btmp /var/log/wtmp
rm -rf /var/cache/apt/archives/*.deb /var/cache/apt/*.bin /root/.cache /root/.gnupg

# --- units must at least parse
systemd-analyze verify --man=no \
	/etc/systemd/system/solis-rtc-clock.service \
	/etc/systemd/system/solis-usb-gadget.service \
	/etc/systemd/system/solis-status.service \
	/etc/systemd/system/solis-powerbtn.service \
	/etc/systemd/system/solis-charge.service \
	/etc/systemd/system/solis-failsafe.service \
	/etc/systemd/system/solis-boot-report.service \
	/etc/systemd/system/solis-boot-report.timer \
	/etc/systemd/system/solis-sshd-keygen.service \
	/etc/systemd/system/solis-wifi.service \
	/etc/systemd/system/solis-wifi.timer \
	/etc/systemd/system/solis-bt.service \
	/etc/systemd/system/solis-bt.timer \
	/etc/systemd/system/solis-wifi-ap.service 2>&1 | grep -v 'Failed to connect\|does not exist, proceeding\|Unit .* not found' || true
