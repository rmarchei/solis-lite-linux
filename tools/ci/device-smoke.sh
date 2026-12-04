#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
#
# Read-only smoke checks of a booted Solis Lite over SSH (USB: solis@172.16.42.1),
# typically right after a reboot into a new kernel.  One SSH session runs one
# probe that only reads (/proc, /sys, /run, dpkg and systemd queries); nothing
# is written, started, stopped, flashed or rebooted, no pty is opened (so no
# login record), and the charger is judged from its driver's sysfs only (REG09
# is never probed).  With --sudo, the boot's journal and kernel log are read
# through "sudo -n" (NOPASSWD for solis), otherwise they are UNKNOWN.
#
#   device-smoke.sh [--host H] [--user U] [--port P] [--wait SECONDS]
#                   [--expect-rev N|any] [--expect-krel KREL]
#                   [--booted-after EPOCH] [--sudo] [--report FILE]
#   device-smoke.sh --self-test     (PROBE_SH: the shell running the probe)
#
# --expect-rev defaults to SOLIS_REV of kernel7/deb-kernel/pins.env; --wait
# retries SSH and waits for systemd to reach a settled state that long;
# --booted-after requires a boot after that time (date +%s before reboot).  Each
# check is PASS, FAIL or UNKNOWN (evidence missing); the report, with MAC and IP
# addresses and SSIDs masked, goes to stdout and to --report (default
# out/ci/device/smoke-<UTC time>.txt).  Exit 0 = all PASS, 1 = a FAIL,
# 3 = UNKNOWN but no FAIL.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
HOST=172.16.42.1
USER_NAME=solis
PORT=22
WAIT=0
EXPECT_REV=$(sed -n 's/^SOLIS_REV=//p' "$REPO/kernel7/deb-kernel/pins.env")
EXPECT_KREL=""
BOOTED_AFTER=""
SUDO=0
REPORT=""
SELF_TEST=0
USERDATA_WINDOW="3948544 11288543"

usage() {
	sed -n '3,23p' "$0" >&2
	exit 2
}

while [ $# -gt 0 ]; do
	case "$1" in
	--host) [ $# -ge 2 ] || usage; HOST=$2; shift 2 ;;
	--user) [ $# -ge 2 ] || usage; USER_NAME=$2; shift 2 ;;
	--port) [ $# -ge 2 ] || usage; PORT=$2; shift 2 ;;
	--wait) [ $# -ge 2 ] || usage; WAIT=$2; shift 2 ;;
	--expect-rev) [ $# -ge 2 ] || usage; EXPECT_REV=$2; shift 2 ;;
	--expect-krel) [ $# -ge 2 ] || usage; EXPECT_KREL=$2; shift 2 ;;
	--booted-after) [ $# -ge 2 ] || usage; BOOTED_AFTER=$2; shift 2 ;;
	--sudo) SUDO=1; shift ;;
	--report) [ $# -ge 2 ] || usage; REPORT=$2; shift 2 ;;
	--self-test) SELF_TEST=1; shift ;;
	*) usage ;;
	esac
done
case "$WAIT" in '' | *[!0-9]*) usage ;; esac
case "$BOOTED_AFTER" in *[!0-9]*) usage ;; esac
case "$EXPECT_REV" in any) ;; '' | 0* | *[!0-9]* | ???????*) usage ;; esac

# The probe, run by the device's /bin/sh.  $R (empty on the device) and the
# PATH of the self-test redirect it to a fake tree.  Every value is one line.
PROBE='
export LC_ALL=C
R=${R:-}
q() { printf "%s=%s\n" "$1" "$(printf "%s" "$2" | tr "\n\t" "\037 ")"; }
rd() { cat "$R$1" 2>/dev/null; }
q krel "$(uname -r 2>/dev/null)"
q kver "$(uname -v 2>/dev/null)"
q os "$(. "$R/etc/os-release" 2>/dev/null && echo "$ID $VERSION_ID")"
q pid1 "$(rd /proc/1/comm)"
q uptime "$(rd /proc/uptime | cut -d" " -f1)"
q now "$(date +%s)"
q root "$(awk "\$5 == \"/\" { for (i = 7; i <= NF; i++) if (\$i == \"-\") { print \$3, \$(i + 1); break } }" "$R/proc/self/mountinfo" 2>/dev/null | tail -n 1)"
q userdata "$(rd /sys/class/block/mmcblk0p33/dev) $(sed -n "s/^PARTNAME=//p" "$R/sys/class/block/mmcblk0p33/uevent" 2>/dev/null)"
q force_ro "$(rd /sys/block/mmcblk0/force_ro)"
q window "$(rd /sys/block/mmcblk0/write_window)"
q boot_fro "$(rd /sys/block/mmcblk0boot0/force_ro):$(rd /sys/block/mmcblk0boot1/force_ro)"
q part_check "$(
	bad=""; rw=""; ok=0; i=1
	while [ "$i" -le 34 ]; do
		p="mmcblk0p$i"
		r=$(cat "$R/sys/class/block/$p/ro" 2>/dev/null || true)
		if [ "$p" = mmcblk0p33 ]; then
			if [ "$r" = 0 ]; then rw="${rw:+$rw }$p"; else bad="${bad:+$bad }$p=${r:-missing}"; fi
		elif [ "$r" = 1 ]; then
			ok=$((ok + 1))
		else
			bad="${bad:+$bad }$p=${r:-missing}"
		fi
		i=$((i + 1))
	done
	for b in "$R"/sys/class/block/mmcblk0p*; do
		[ -e "$b" ] || continue
		p=${b##*/}
		idx=${p#mmcblk0p}
		case "$idx" in "" | *[!0-9]*) bad="${bad:+$bad }$p=unexpected"; continue ;; esac
		if [ "$idx" -lt 1 ] || [ "$idx" -gt 34 ]; then
			r=$(cat "$b/ro" 2>/dev/null || true)
			[ "$r" = 1 ] || bad="${bad:+$bad }$p=${r:-missing}"
		fi
	done
	printf "ok=%s rw=%s bad=%s" "$ok" "${rw:-none}" "${bad:-none}"
)"
q release "$(rd /etc/solis/release)"
q pkgs "$(dpkg-query -W -f "\${Package} \${Version} \${db:Status-Abbrev}\n" solis-system solis-archive-keyring linux-image-solis 2>/dev/null)"
q state "$(systemctl is-system-running 2>/dev/null)"
q failed "$(systemctl --failed --no-legend --plain 2>/dev/null | awk "{ print \$1 }")"
q units "$(for u in ssh solis-status solis-powerbtn solis-charge solis-usb-gadget systemd-networkd; do printf "%s:%s " "$u" "$(systemctl is-active "$u" 2>/dev/null)"; done)"
q apply "$(rd /run/solis-boot-apply.status | grep -E "^(RESULT|REASON)=")"
q bootid "$(rd /run/solis-boot.id | grep -E "^(BOOT_MODE|DEB_MODE|BOOT_APPLY)=")"
q armed "$(if [ -e "$R/var/lib/solis/boot-apply.meta" ]; then echo yes; elif [ -d "$R/var/lib/solis" ]; then echo no; fi)"
q bootimg "$(if [ "${PROBE_SUDO:-0}" = 1 ]; then sudo -n solis-bootimg status; else solis-bootimg status; fi 2>&1 | sed -n "s/^[[:space:]]*\(INTEGRITY=[^[:space:]]*\).*/\1/p")"
q charger "$(for a in online status health charge_guard; do printf "%s:%s " "$a" "$(rd /sys/class/power_supply/bq256xx-charger/$a)"; done)"
q battery "$(rd /sys/class/power_supply/battery/capacity)"
q usb0 "$(rd /sys/class/net/usb0/operstate)"
if [ "${PROBE_SUDO:-0}" = 1 ]; then
	j=$(sudo -n journalctl -b -p err --no-pager -q -o cat 2>/dev/null); q journal_rc "$?"; q journal "$j"
	k=$(sudo -n dmesg --level=emerg,alert,crit,err 2>/dev/null); q kmsg_rc "$?"; q kmsg "$k"
fi
q probe_end ok
'

# redact: IPv6 addresses (compressed, full, IPv4-mapped/embedded, or behind a
# "label:"), then every IPv4 address except valid USB link 172.16.42.<0-255>,
# then MAC addresses and SSIDs, each token on its own
redact() {
	python3 -I -c '
import re, sys
v6 = re.compile(
    r"(?<![0-9A-Za-z:.])(?:([A-Za-z][A-Za-z0-9_-]*:))??"
    r"(?=[0-9A-Fa-f:]*::|(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]|(?:[0-9A-Fa-f]{1,4}:){6}[0-9]{1,3}(?:\.[0-9]{1,3}){3})"
    r"(?:[0-9A-Fa-f:]+(?:\.[0-9]{1,3}){3}|[0-9A-Fa-f:]{2,39})(?![0-9A-Za-z:]|\.[0-9A-Za-z])"
)
v4 = re.compile(r"(?<![0-9.])[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?![0-9])")
mac = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
ssid = re.compile(r"(?i)(ssid[=: ]+)(\"[^\"]*\"|\x27[^\x27]*\x27|\S+)")
def is_usb_v4(s):
    parts = s.split(".")
    return len(parts) == 4 and parts[:3] == ["172", "16", "42"] and parts[3].isdigit() and (parts[3] == "0" or not parts[3].startswith("0")) and int(parts[3]) <= 255
for line in sys.stdin:
    line = v6.sub(lambda m: (m.group(1) or "") + "x:x::x", line)
    line = v4.sub(lambda m: m.group(0) if is_usb_v4(m.group(0)) else "x.x.x.x", line)
    line = mac.sub("xx:xx:xx:xx:xx:xx", line)
    sys.stdout.write(ssid.sub(lambda m: m.group(1) + "<ssid>", line))
'
}

# ssh_reason <stderr file>: why ssh failed, without host names or addresses
ssh_reason() {
	for r in "Connection refused" "Connection timed out" "Operation timed out" "No route to host" \
		"Network is unreachable" "Could not resolve hostname" "Permission denied" \
		"Host key verification failed" "REMOTE HOST IDENTIFICATION HAS CHANGED" "Connection closed" \
		"Connection reset"; do
		if grep -qF "$r" "$1" 2> /dev/null; then
			echo "$r"
			return 0
		fi
	done
	echo "ssh failed (run ssh -v by hand for details)"
}

get() { sed -n "s/^$1=//p" "$OUT" | tr '\037' '\n'; }

NPASS=0
NFAIL=0
NUNK=0
res() { # res PASS|FAIL|UNKNOWN <check> [detail]
	case $1 in
	PASS) NPASS=$((NPASS + 1)) ;;
	FAIL) NFAIL=$((NFAIL + 1)) ;;
	*) NUNK=$((NUNK + 1)) ;;
	esac
	printf '%-8s %s%s\n' "$1" "$2" "${3:+   [$3]}"
}
info() { printf '%-8s %s\n' INFO "$*"; }

evaluate() {
	if [ "$(get probe_end)" != ok ]; then
		res FAIL "probe completed" "the probe output is cut short"
		return
	fi
	krel=$(get krel)
	if [ -z "$krel" ]; then
		res UNKNOWN "kernel release"
	elif [ -n "$EXPECT_KREL" ]; then
		[ "$krel" = "$EXPECT_KREL" ] && res PASS "kernel release $krel" || res FAIL "kernel release $krel" "expected $EXPECT_KREL"
	else
		case "$krel" in 7.*-solis*) res PASS "kernel release $krel is a Solis kernel" ;; *) res FAIL "kernel release $krel" "not a Solis kernel (7.x-solis*)" ;; esac
	fi
	os=$(get os)
	case "$os" in
	"debian 13") res PASS "Debian 13 userspace" ;;
	"") res UNKNOWN "Debian 13 userspace" "no /etc/os-release" ;;
	*) res FAIL "Debian 13 userspace" "os-release: $os" ;;
	esac
	pid1=$(get pid1)
	case "$pid1" in
	systemd) res PASS "PID 1 is systemd" ;;
	"") res UNKNOWN "PID 1 is systemd" ;;
	*) res FAIL "PID 1 is systemd" "PID 1 is $pid1" ;;
	esac
	rootdev=$(get root | cut -d' ' -f1)
	rootfs=$(get root | cut -s -d' ' -f2)
	uddev=$(get userdata | cut -d' ' -f1)
	udname=$(get userdata | cut -s -d' ' -f2)
	if [ -z "$rootdev" ] || [ -z "$uddev" ]; then
		res UNKNOWN "root is the ext4 on userdata (direct mode)" "root ${rootdev:-?} ${rootfs:-?}, userdata ${uddev:-?}"
	elif [ "$rootdev" = "$uddev" ] && [ "$rootfs" = ext4 ] && [ "$udname" = userdata ]; then
		res PASS "root is the ext4 on userdata (direct mode, $rootdev)"
	else
		res FAIL "root is the ext4 on userdata (direct mode)" "root $rootdev $rootfs, mmcblk0p33 $uddev $udname"
	fi
	fro=$(get force_ro)
	win=$(get window)
	bfro=$(get boot_fro)
	pchk=$(get part_check)
	if [ -z "$fro" ] || [ -z "$win" ]; then
		res UNKNOWN "eMMC locked except userdata"
	elif [ "$fro" = 0 ] && [ "$win" = "$USERDATA_WINDOW" ] && [ "$bfro" = "1:1" ] && [ "$pchk" = "ok=33 rw=mmcblk0p33 bad=none" ]; then
		res PASS "eMMC locked except userdata (force_ro=0, write_window=userdata, boot0/1=ro, 33/33 other parts ro, rw=mmcblk0p33)"
	else
		res FAIL "eMMC locked except userdata" "force_ro=$fro write_window=$win boot0/1=$bfro $pchk"
	fi
	up=$(get uptime)
	now=$(get now)
	if [ -n "$BOOTED_AFTER" ]; then
		if [ -z "$up" ] || [ -z "$now" ]; then
			res UNKNOWN "booted after $BOOTED_AFTER"
		else
			boot=$(awk -v n="$now" -v u="$up" 'BEGIN { printf "%d", n - u }')
			[ "$boot" -gt "$BOOTED_AFTER" ] && res PASS "booted after $BOOTED_AFTER (boot at $boot)" ||
				res FAIL "booted after $BOOTED_AFTER" "booted at $boot: no reboot since"
		fi
	fi
	[ -n "$up" ] && info "uptime ${up%.*} s"
	if [ "$EXPECT_REV" != any ]; then
		kver=$(get kver)
		kr=$(printf '%s\n' "$kver" | sed -n 's/.* Solis r\([0-9][0-9]*\).*/\1/p')
		case "$kr" in
		"") res UNKNOWN "kernel is r$EXPECT_REV" "uname -v names no Solis revision: $kver" ;;
		"$EXPECT_REV") res PASS "kernel is r$EXPECT_REV" ;;
		*) res FAIL "kernel is r$EXPECT_REV" "running r$kr" ;;
		esac
		sv=$(get pkgs | awk '$1 == "solis-system" { print $2, $3 }')
		case "$sv" in
		"") res UNKNOWN "solis-system 1.0-solis$EXPECT_REV installed" ;;
		"1.0-solis$EXPECT_REV ii") res PASS "solis-system 1.0-solis$EXPECT_REV installed" ;;
		*) res FAIL "solis-system 1.0-solis$EXPECT_REV installed" "dpkg: $sv" ;;
		esac
	fi
	get pkgs | sed 's/^/INFO     package /'
	state=$(get state)
	failed=$(get failed | tr '\n' ' ')
	case "$state" in
	running) res PASS "systemd: running, no failed unit" ;;
	degraded) res FAIL "systemd: running, no failed unit" "degraded: $failed" ;;
	"") res UNKNOWN "systemd: running, no failed unit" ;;
	*) res UNKNOWN "systemd: running, no failed unit" "state $state${failed:+, failed: $failed}" ;;
	esac
	units=$(get units)
	if [ -z "$units" ]; then
		res UNKNOWN "core units active"
	else
		down=$(printf '%s\n' "$units" | tr ' ' '\n' | grep . | grep -v ':active$' | tr '\n' ' ')
		[ -z "$down" ] && res PASS "core units active (ssh, solis-status, solis-powerbtn, solis-charge, solis-usb-gadget, systemd-networkd)" ||
			res FAIL "core units active" "$down"
	fi
	usb0=$(get usb0)
	case "$usb0" in up) res PASS "usb0 up" ;; "") res UNKNOWN "usb0 up" ;; *) res FAIL "usb0 up" "operstate $usb0" ;; esac
	armed=$(get armed)
	apply=$(get apply | tr '\n' ' ')
	case "$armed" in
	no) res PASS "no kernel update left armed${apply:+ (last apply: $apply)}" ;;
	yes) res FAIL "no kernel update left armed" "boot-apply.meta present${apply:+, last apply: $apply}" ;;
	*) res UNKNOWN "no kernel update left armed" ;;
	esac
	bi=$(get bootimg | tr '\n' ' ')
	case "$bi" in
	*INTEGRITY=OK*) res PASS "solis-bootimg status: INTEGRITY=OK" ;;
	*INTEGRITY=*) res FAIL "solis-bootimg status: INTEGRITY=OK" "$bi" ;;
	*) res UNKNOWN "solis-bootimg status: INTEGRITY=OK" ;;
	esac
	chg=$(get charger)
	case "$chg" in
	*"health: "* | *"online: "* | "") res UNKNOWN "charger driver evidence" "${chg:-no bq256xx-charger in sysfs}" ;;
	*) info "charger (driver sysfs; REG09 deliberately not probed): $chg battery $(get battery)%" ;;
	esac
	if [ "$SUDO" = 1 ]; then
		for k in journal kmsg; do
			if [ "$(get "${k}_rc")" != 0 ]; then
				res UNKNOWN "$k errors of this boot" "sudo -n failed"
			else
				n=$(get "$k" | grep -c .)
				info "$k errors of this boot: $n"
				[ "$n" = 0 ] || get "$k" | grep . | tail -n 10 | sed 's/^/INFO       | /'
			fi
		done
	else
		res UNKNOWN "journal and kernel log errors" "not read (--sudo reads them)"
	fi
}

self_test() {
	ST=$(mktemp -d "${TMPDIR:-/tmp}/solis-smoke-test.XXXXXX")
	trap 'rm -rf "$ST"' EXIT
	fails=0
	mk() { # mk <dir>: a healthy fake device
		r=$1
		mkdir -p "$r/proc/1" "$r/proc/self" "$r/sys/class/block" \
			"$r/sys/block/mmcblk0" "$r/sys/block/mmcblk0boot0" "$r/sys/block/mmcblk0boot1" "$r/etc/solis" \
			"$r/run" "$r/var/lib/solis" "$r/sys/class/power_supply/bq256xx-charger" "$r/sys/class/power_supply/battery" \
			"$r/sys/class/net/usb0" "$r/bin"
		echo systemd > "$r/proc/1/comm"
		echo "120.50 300.00" > "$r/proc/uptime"
		echo "25 1 179:33 / / rw,relatime shared:1 - ext4 /dev/root rw" > "$r/proc/self/mountinfo"
		mi=1
		while [ "$mi" -le 34 ]; do
			mkdir -p "$r/sys/class/block/mmcblk0p$mi"
			if [ "$mi" = 33 ]; then
				echo 0 > "$r/sys/class/block/mmcblk0p$mi/ro"
			else
				echo 1 > "$r/sys/class/block/mmcblk0p$mi/ro"
			fi
			mi=$((mi + 1))
		done
		echo "179:33" > "$r/sys/class/block/mmcblk0p33/dev"
		printf 'MAJOR=179\nPARTNAME=userdata\n' > "$r/sys/class/block/mmcblk0p33/uevent"
		echo 0 > "$r/sys/block/mmcblk0/force_ro"
		echo "$USERDATA_WINDOW" > "$r/sys/block/mmcblk0/write_window"
		echo 1 > "$r/sys/block/mmcblk0boot0/force_ro"
		echo 1 > "$r/sys/block/mmcblk0boot1/force_ro"
		printf 'ID=debian\nVERSION_ID="13"\n' > "$r/etc/os-release"
		echo "Solis Lite Debian release image" > "$r/etc/solis/release"
		printf 'RESULT=complete\n' > "$r/run/solis-boot-apply.status"
		printf 'BOOT_MODE=normal\nDEB_MODE=direct\nBOOT_APPLY=1\n' > "$r/run/solis-boot.id"
		for a in online:1 status:Charging health:Good charge_guard:ok; do echo "${a#*:}" > "$r/sys/class/power_supply/bq256xx-charger/${a%%:*}"; done
		echo 80 > "$r/sys/class/power_supply/battery/capacity"
		echo up > "$r/sys/class/net/usb0/operstate"
		cat > "$r/bin/uname" <<-EOF
		#!/bin/sh
		case "\$1" in -r) cat "\$R/krel" ;; -v) echo "#1 Solis r\$(cat "\$R/rev") SMP PREEMPT" ;; esac
		EOF
		echo 7.3.6-solis-wifi7 > "$r/krel"
		echo "$EXPECT_REV_T" > "$r/rev"
		echo "$EXPECT_REV_T" > "$r/sysrev"
		cat > "$r/bin/dpkg-query" <<-EOF
		#!/bin/sh
		echo "solis-system 1.0-solis\$(cat "\$R/sysrev") ii "
		EOF
		cat > "$r/bin/systemctl" <<-EOF
		#!/bin/sh
		case "\$1" in
		is-system-running) cat "\$R/state" ;;
		--failed) [ "\$(cat "\$R/state")" = running ] || echo "solis-wifi.service loaded failed failed x" ;;
		is-active) echo active ;;
		esac
		EOF
		echo running > "$r/state"
		cat > "$r/bin/solis-bootimg" <<-EOF
		#!/bin/sh
		printf 'Staged boot candidate:\n  Kernel:      7.3.6-solis-wifi7 (r31)\n  Status:      up to date (matches running kernel)\n  INTEGRITY=%s\n' "\$(cat "\$R/integrity")"
		EOF
		echo OK > "$r/integrity"
		cat > "$r/bin/sudo" <<-EOF
		#!/bin/sh
		echo "sudo must not run without --sudo" >&2
		exit 1
		EOF
		chmod 755 "$r/bin/"*
	}
	run_case() { # run_case <name> <want exit> <dir> <the one FAIL's check, or -> [options]
		name=$1 want=$2 dir=$3 why=$4
		shift 4
		rc=0
		R=$dir PATH="$dir/bin:$PATH" ${PROBE_SH:-sh} -c "$PROBE" > "$ST/$name.probe" 2> "$ST/$name.err" || rc=$?
		[ "$rc" = 0 ] || { echo "FAIL self-test $name: the probe exited $rc: $(cat "$ST/$name.err")"; fails=$((fails + 1)); return; }
		rc=0
		(
			OUT=$ST/$name.probe
			while [ $# -gt 0 ]; do
				case "$1" in
				--booted-after) BOOTED_AFTER=$2; shift 2 ;;
				--expect-krel) EXPECT_KREL=$2; shift 2 ;;
				--expect-rev) EXPECT_REV=$2; shift 2 ;;
				esac
			done
			evaluate > "$ST/$name.report"
			[ "$NFAIL" = 0 ] || exit 1
			[ "$NUNK" = 0 ] || exit 3
		) || rc=$?
		fl=$(grep '^FAIL ' "$ST/$name.report")
		if [ "$rc" = "$want" ] && { { [ "$why" = - ] && [ -z "$fl" ]; } ||
			{ [ "$(printf '%s\n' "$fl" | grep -c .)" = 1 ] && printf '%s\n' "$fl" | grep -qF -- "$why"; }; }; then
			echo "ok    self-test $name (exit $rc${fl:+: $fl})"
		else
			echo "FAIL  self-test $name: exit $rc, wanted $want and FAIL only for '$why'"
			sed 's/^/      | /' "$ST/$name.report"
			fails=$((fails + 1))
		fi
	}
	EXPECT_REV_T=$EXPECT_REV
	[ "$EXPECT_REV_T" != any ] || EXPECT_REV_T=31
	EXPECT_REV=$EXPECT_REV_T
	SUDO=1
	mk "$ST/good"
	SUDO=0
	run_case unknown-logs 3 "$ST/good" -
	SUDO=1
	PROBE_SUDO=0
	mk "$ST/g2"
	printf '#!/bin/sh\nshift\ncase "$1" in journalctl) echo "wlan0: SSID=HomeNet 00:11:22:33:44:55 x";; dmesg) : ;; *) exec "$@" ;; esac\n' > "$ST/g2/bin/sudo"
	chmod 755 "$ST/g2/bin/sudo"
	export PROBE_SUDO=1
	run_case healthy 0 "$ST/g2" -
	if ! grep -q 'HomeNet' "$ST/healthy.report" || redact < "$ST/healthy.report" | grep -q '00:11:22\|HomeNet'; then
		echo "FAIL  self-test redact: the journal line is missing, or a MAC address or SSID survived masking"
		fails=$((fails + 1))
	else
		echo "ok    self-test redact (MAC address and SSID masked)"
	fi
	got=$(printf '%s\n' "peer 172.16.42.2 via 192.168.1.5/24 gw 10.0.0.1 dns 172.16.42.1, fe80::1%wlan0 2001:db8::42/64 \
2a01:4f8:1c1c:abcd::1 ::1 2001:0db8:0000:0000:0000:ff00:0042:8329 at 21:12:25 std::vector ssid 'Cafe Net' 00-11-22-33-44-55" | redact)
	want="peer 172.16.42.2 via x.x.x.x/24 gw x.x.x.x dns 172.16.42.1, x:x::x%wlan0 x:x::x/64 \
x:x::x x:x::x x:x::x at 21:12:25 std::vector ssid <ssid> xx:xx:xx:xx:xx:xx"
	if [ "$got" = "$want" ]; then
		echo "ok    self-test redact (each IPv4 but 172.16.42.x, compressed and full IPv6, times and C++ names kept)"
	else
		echo "FAIL  self-test redact: $got"
		fails=$((fails + 1))
	fi
	got=$(printf '%s\n' "full 2001:db8:11:22:33:44:55:66 peer:2001:db8::17. addr=fe80::7 dead:beef::1 mapped ::ffff:192.0.2.1 nat64 64:ff9b::192.0.2.33. mac 0a:1b:2c:3d:4e:5f" | redact)
	want="full x:x::x peer:x:x::x. addr=x:x::x x:x::x mapped x:x::x nat64 x:x::x. mac xx:xx:xx:xx:xx:xx"
	if [ "$got" = "$want" ]; then
		echo "ok    self-test redact (full IPv6, trailing period, IPv4-mapped IPv6, label:IPv6)"
	else
		echo "FAIL  self-test redact: $got"
		fails=$((fails + 1))
	fi
	printf 'ssh: connect to host box.lan port 22: Connection refused\n' > "$ST/ssh.err"
	printf 'ssh: Could not resolve hostname 10.9.8.7: Name or service not known\n' > "$ST/ssh2.err"
	printf 'Warning: Permanently added fe80::1%%usb0\nsomething odd at box.lan\n' > "$ST/ssh3.err"
	if [ "$(ssh_reason "$ST/ssh.err")" = "Connection refused" ] && [ "$(ssh_reason "$ST/ssh2.err")" = "Could not resolve hostname" ] &&
		[ "$(ssh_reason "$ST/ssh3.err")" = "ssh failed (run ssh -v by hand for details)" ]; then
		echo "ok    self-test ssh_reason (only a known reason, never a host or address)"
	else
		echo "FAIL  self-test ssh_reason: $(ssh_reason "$ST/ssh.err") / $(ssh_reason "$ST/ssh2.err") / $(ssh_reason "$ST/ssh3.err")"
		fails=$((fails + 1))
	fi
	if grep -q "printf '  INTEGRITY=%s" "$REPO/kernel7/deb-kernel/solis-boot-tools/usr/sbin/solis-bootimg"; then
		echo "ok    self-test: the solis-bootimg stub prints INTEGRITY= indented as solis-bootimg status does"
	else
		echo "FAIL  self-test: solis-bootimg status no longer prints '  INTEGRITY=': update the probe and its stub"
		fails=$((fails + 1))
	fi
	export PROBE_SUDO=0
	SUDO=0
	cp -R "$ST/g2" "$ST/stock"
	echo 4.4.146 > "$ST/stock/krel"
	run_case stock-kernel 1 "$ST/stock" "kernel release 4.4.146"
	cp -R "$ST/g2" "$ST/oldrev"
	echo $((EXPECT_REV_T - 1)) > "$ST/oldrev/rev"
	run_case old-kernel-revision 1 "$ST/oldrev" "kernel is r"
	cp -R "$ST/g2" "$ST/oldsys"
	echo $((EXPECT_REV_T - 1)) > "$ST/oldsys/sysrev"
	run_case old-solis-system 1 "$ST/oldsys" "solis-system 1.0-solis"
	cp -R "$ST/g2" "$ST/degraded"
	echo degraded > "$ST/degraded/state"
	run_case degraded 1 "$ST/degraded" "systemd: running"
	cp -R "$ST/g2" "$ST/loop"
	echo "25 1 7:0 / / rw - ext4 /dev/loop0 rw" > "$ST/loop/proc/self/mountinfo"
	run_case root-not-userdata 1 "$ST/loop" "root is the ext4 on userdata"
	cp -R "$ST/g2" "$ST/alias"
	echo "25 1 179:34 / / rw - ext4 /dev/root rw" > "$ST/alias/proc/self/mountinfo"
	run_case root-alias-other-partition 1 "$ST/alias" "root is the ext4 on userdata"
	cp -R "$ST/g2" "$ST/widewin"
	echo "0 16777216" > "$ST/widewin/sys/block/mmcblk0/write_window"
	run_case emmc-wide-window 1 "$ST/widewin" "eMMC locked"
	cp -R "$ST/g2" "$ST/boot0rw"
	echo 0 > "$ST/boot0rw/sys/block/mmcblk0boot0/force_ro"
	run_case emmc-boot0-unlocked 1 "$ST/boot0rw" "eMMC locked"
	cp -R "$ST/g2" "$ST/partrw"
	echo 0 > "$ST/partrw/sys/class/block/mmcblk0p25/ro"
	run_case emmc-other-part-rw 1 "$ST/partrw" "eMMC locked"
	cp -R "$ST/g2" "$ST/partmiss"
	rm -f "$ST/partmiss/sys/class/block/mmcblk0p25/ro"
	run_case emmc-missing-part-ro 1 "$ST/partmiss" "eMMC locked"
	cp -R "$ST/g2" "$ST/partbad"
	echo nope > "$ST/partbad/sys/class/block/mmcblk0p25/ro"
	run_case emmc-malformed-part-ro 1 "$ST/partbad" "eMMC locked"
	cp -R "$ST/g2" "$ST/armed"
	: > "$ST/armed/var/lib/solis/boot-apply.meta"
	run_case update-still-armed 1 "$ST/armed" "left armed"
	cp -R "$ST/g2" "$ST/norestart"
	run_case not-rebooted 1 "$ST/norestart" "booted after" --booted-after 99999999999
	cp -R "$ST/g2" "$ST/nosys"
	rm -rf "$ST/nosys/sys/class/block" "$ST/nosys/sys/block"
	run_case no-sysfs-evidence 3 "$ST/nosys" -
	cp -R "$ST/g2" "$ST/nocharger"
	rm -rf "$ST/nocharger/sys/class/power_supply/bq256xx-charger"
	run_case no-charger-evidence 3 "$ST/nocharger" -
	cp -R "$ST/g2" "$ST/integrity"
	echo MISMATCH > "$ST/integrity/integrity"
	run_case boot-candidate-mismatch 1 "$ST/integrity" "INTEGRITY=OK"
	cp -R "$ST/g2" "$ST/krel"
	run_case wrong-expected-krel 1 "$ST/krel" "expected 7.3.6-solis-wifi7-r99" --expect-krel 7.3.6-solis-wifi7-r99
	[ "$fails" = 0 ] && echo "self-test passed" || echo "self-test: $fails failed"
	[ "$fails" = 0 ]
}

if [ "$SELF_TEST" = 1 ]; then
	self_test
	exit $?
fi

[ -n "$REPORT" ] || REPORT=$REPO/out/ci/device/smoke-$(date -u +%Y%m%dT%H%M%SZ).txt
mkdir -p "$(dirname "$REPORT")"
CTL=$(mktemp -d "${TMPDIR:-/tmp}/solis-smoke.XXXXXX")
OUT=$CTL/probe
sshc() {
	ssh -T -p "$PORT" -o ControlMaster=auto -o ControlPath="$CTL/c" -o ControlPersist=60 \
		-o ConnectTimeout=5 -o ServerAliveInterval=5 "$USER_NAME@$HOST" "$@"
}
run_bounded() {
	rb_sec=$1
	shift
	python3 -I -c '
import subprocess, sys
sec = float(sys.argv[1])
try:
    p = subprocess.Popen(sys.argv[2:])
except OSError as exc:
    sys.stderr.write(f"{sys.argv[2]}: {exc.strerror or exc}\n")
    sys.exit(127)
try:
    rc = p.wait(timeout=sec)
except subprocess.TimeoutExpired:
    p.terminate()
    try:
        p.wait(timeout=1)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    sys.exit(124)
except KeyboardInterrupt:
    p.terminate()
    try:
        p.wait(timeout=1)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    sys.exit(130)
sys.exit(128 - rc if rc < 0 else rc)
' "$rb_sec" "$@"
}
sshc_wait() {
	sw_rem=$1
	shift
	sw_ct=$sw_rem
	[ "$sw_ct" -le 5 ] || sw_ct=5
	run_bounded "$sw_rem" ssh -T -p "$PORT" -o ControlMaster=auto -o ControlPath="$CTL/c" -o ControlPersist=60 \
		-o "ConnectTimeout=$sw_ct" -o ServerAliveInterval=5 "$USER_NAME@$HOST" "$@"
}
trap 'ssh -o ControlPath="$CTL/c" -O exit "$USER_NAME@$HOST" > /dev/null 2>&1; rm -rf "$CTL"' EXIT

wait_sleep() {
	now_s=$(date +%s)
	rem=$((deadline - now_s))
	[ "$rem" -gt 1 ] || return 1
	ws=1
	[ "$rem" -le 5 ] || ws=5
	sleep "$ws"
}

deadline=$(($(date +%s) + WAIT))
tried=0
while :; do
	if [ "$WAIT" -gt 0 ]; then
		rem=$((deadline - $(date +%s)))
		if [ "$rem" -le 0 ]; then
			if [ "$tried" = 0 ]; then
				rem=1
			else
				echo "cannot reach the device over SSH: $(ssh_reason "$CTL/err")" >&2
				exit 1
			fi
		fi
		tried=1
		sshc_wait "$rem" true 2> "$CTL/err"
		rc=$?
		[ "$rc" = 0 ] && break
		[ "$rc" = 130 ] && exit 130
		[ "$rc" = 124 ] && [ ! -s "$CTL/err" ] && echo "Operation timed out" > "$CTL/err"
	else
		sshc true 2> "$CTL/err"
		rc=$?
		[ "$rc" = 0 ] && break
		[ "$rc" = 130 ] && exit 130
	fi
	if ! wait_sleep; then
		echo "cannot reach the device over SSH: $(ssh_reason "$CTL/err")" >&2
		exit 1
	fi
done
# When --wait is set, also wait for systemd to reach a settled state
# (e.g. post-boot oneshot units like solis-wifi.service finishing after sshd).
while :; do
	rem=$((deadline - $(date +%s)))
	[ "$rem" -gt 0 ] || break
	: > "$CTL/sys_state"
	sshc_wait "$rem" 'command -v systemctl >/dev/null 2>&1 || { echo no-systemd; exit 0; }; systemctl is-system-running 2>/dev/null; true' > "$CTL/sys_state" 2> "$CTL/err"
	rc=$?
	[ "$rc" = 130 ] && exit 130
	if [ "$rc" = 0 ]; then
		sys_state=$(cat "$CTL/sys_state")
		case "$sys_state" in
		running | degraded | maintenance | stopping | offline | no-systemd) break ;;
		esac
	fi
	wait_sleep || break
done
if ! printf '%s\n' "$PROBE" | sshc "PROBE_SUDO=$SUDO sh -s" > "$OUT" 2> "$CTL/err"; then
	echo "the probe failed: $(ssh_reason "$CTL/err")" >&2
fi
{
	shown="<host>"
	case "$HOST" in
	172.16.42.[0-9] | 172.16.42.[1-9][0-9] | 172.16.42.1[0-9][0-9] | 172.16.42.2[0-4][0-9] | 172.16.42.25[0-5])
		shown=$HOST ;;
	esac
	echo "Solis smoke check of $USER_NAME@$shown at $(date -u +%Y-%m-%dT%H:%M:%SZ) (tree $(git -C "$REPO" rev-parse --short HEAD 2>/dev/null), expect r$EXPECT_REV)"
	evaluate
	echo "$NPASS PASS, $NFAIL FAIL, $NUNK UNKNOWN"
} | redact | tee "$REPORT"
NFAIL=$(sed -n 's/^[0-9]* PASS, \([0-9]*\) FAIL, [0-9]* UNKNOWN$/\1/p' "$REPORT")
NUNK=$(sed -n 's/^[0-9]* PASS, [0-9]* FAIL, \([0-9]*\) UNKNOWN$/\1/p' "$REPORT")
echo "report: $REPORT"
[ "${NFAIL:-1}" = 0 ] || exit 1
[ "${NUNK:-1}" = 0 ] || exit 3
exit 0
