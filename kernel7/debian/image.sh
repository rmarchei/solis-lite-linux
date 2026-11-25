# Stage "image" of build.sh (sourced): package stage + overlay -> debian.img

# Fixed identity of the filesystem, so that the same tree gives the same image.
IMG_UUID=5011501a-17e0-4d3b-9a13-000000000013
IMG_LABEL=solis-debian

# Optional SSH public keys (opt-in only; never scrapes ~/.ssh automatically so
# personal keys are never embedded in built images unless explicitly requested).
#   SOLIS_SSH_PUBKEYS="file file ..."   install exactly these ordinary public
#                                       keys for solis and root (certificates
#                                       are rejected).
#   unset or empty                      embed no SSH keys (use USB password
#                                       login as 'solis' or /dev/ttyACM0).
ssh_keys() {
	if [ -n "${SOLIS_SSH_PUBKEYS:-}" ]; then
		python3 "$here/sshkeys.py" --strict $SOLIS_SSH_PUBKEYS
	fi
}

# Wi-Fi firmware: NEVER in the default image (MediaTek files from the user's own
# device, not redistributable; the default image stays blob-free and its hash
# publishable).  Opt-in, for private images only:
#   SOLIS_WIFI_FIRMWARE_EMBED=1  SOLIS_DEBIAN_OUT=<private dir>
#   SOLIS_WIFI_FIRMWARE=<dir>    as written by wifi7/tools/stage-firmware.sh --dest
#                                (default wifi7/out/firmware, git-ignored)
# A record with a MAC address (stage-firmware.sh --with-unit-mac) is refused:
# the unit's MAC is read at run time from its own nvram partition.
wifi_firmware() {
	if [ "${SOLIS_WIFI_FIRMWARE_EMBED:-0}" != 1 ]; then WIFI_FW_STATE=none; return 0; fi
	d=${SOLIS_WIFI_FIRMWARE:-$here/../../wifi7/out/firmware}
	fw=$d/lib/firmware/mediatek/mt6739
	[ -n "${SOLIS_DEBIAN_OUT:-}" ] || { echo "embedding Wi-Fi firmware: set SOLIS_DEBIAN_OUT to a private directory" >&2; exit 1; }
	[ "$out" != "$base_out" ] || { echo "embedding Wi-Fi firmware: SOLIS_DEBIAN_OUT must not be the default $base_out" >&2; exit 1; }
	if git --no-optional-locks -C "$here" rev-parse --is-inside-work-tree > /dev/null 2>&1 &&
		! git --no-optional-locks -C "$here" check-ignore -q "$d" 2>/dev/null; then
		case "$(cd "$d" && pwd)/" in "$(git --no-optional-locks -C "$here" rev-parse --show-toplevel)"/*)
			echo "$d is inside the repository and not git-ignored" >&2; exit 1 ;; esac
	fi
	( cd "$d" && sha256sum -c --quiet SHA256SUMS ) || { echo "$d: SHA256SUMS does not verify" >&2; exit 1; }
	while read -r h f; do
		[ "$f" = libcustom_nvram.so ] && continue
		[ "$(sha256sum < "$fw/$f" | cut -d' ' -f1)" = "$h" ] || { echo "$f is not the pinned build" >&2; exit 1; }
	done < "$here/../../wifi7/firmware.pins"
	[ "$(od -An -tx1 -j4 -N6 "$fw/nvram/WIFI" | tr -d ' \n')" = 000000000000 ] ||
		{ echo "nvram/WIFI carries a MAC address: never embedded (use the default record)" >&2; exit 1; }
	for f in WMT_SOC.cfg ROMv2_lm_patch_1_0_hdr.bin ROMv2_lm_patch_1_1_hdr.bin WIFI_RAM_CODE_6755 nvram/WIFI; do
		"$ns" run install -D -m 644 "$fw/$f" "$R/usr/local/lib/firmware/mediatek/mt6739/$f"
	done
	( cd "$fw" && sha256sum WMT_SOC.cfg ROMv2_lm_patch_1_0_hdr.bin ROMv2_lm_patch_1_1_hdr.bin WIFI_RAM_CODE_6755 nvram/WIFI ) \
		> "$out/wifi-firmware.manifest"
	WIFI_FW_STATE="embedded (MediaTek, NOT redistributable)"
	say "Wi-Fi firmware EMBEDDED: this image is private (not the reference hash)"
}

stage_image() {
	base_tar="$out/stage-base.tar"
	if [ ! -s "$base_tar" ] && [ "$out" != "$base_out" ] && [ -s "$base_out/stage-base.tar" ]; then
		base_tar="$base_out/stage-base.tar"
	fi
	[ -s "$base_tar" ] || { echo "no package stage: run ./build.sh base" >&2; exit 1; }
	say "unpacking the package stage"
	wipe "$R"
	mkdir -p "$R"
	"$ns" run tar -xf "$base_tar" -C "$R" --numeric-owner

	say "overlay and configuration"
	# canonical 755/644 modes, owner root, no xattrs, whatever the checkout umask was
	"$ns" run rsync -rlp --chmod=D755,Fa+rX,Fu+w,Fgo-w "$here/overlay/" "$R/"
	"$ns" run install -m 644 "$here/../../wifi7/firmware.pins" "$R/etc/solis/wifi-firmware.pins"
	"$ns" run cp "$here/configure.sh" "$R/root/.solis-configure.sh"
	"$ns" chroot "$R" sh -e /root/.solis-configure.sh
	"$ns" run rm -f "$R/root/.solis-configure.sh"
	# systemd-resolved's stub; could not be set while the builder's own
	# resolv.conf was bind-mounted over the file
	"$ns" run ln -sfn ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"

	wifi_firmware

	# SSH keys: kept out of the tracked tree, a copy stays in out/debian*/
	if ! ssh_keys > "$out/authorized_keys" 2> "$out/authorized_keys.log"; then
		cat "$out/authorized_keys.log" >&2
		echo "SSH key selection failed" >&2
		exit 1
	fi
	cat "$out/authorized_keys.log"
	# belt and braces: nothing but ordinary public keys may end up in the image
	if grep -v -E '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]+( .*)?$' "$out/authorized_keys" | grep -q .; then
		echo "$out/authorized_keys holds something that is not an ordinary public key" >&2
		exit 1
	fi
	nkeys=$(grep -c . "$out/authorized_keys" || true)
	if [ "$nkeys" = 0 ]; then
		say "NOTE: no SSH keys embedded (use 'ssh solis@172.16.42.1' over USB, password 'solis', or /dev/ttyACM0)"
	else
		say "NOTE: $nkeys SSH public key(s) embedded; this image is private (not the reference hash)"
	fi
	"$ns" run install -d -m 700 "$R/root/.ssh"
	"$ns" run install -m 600 "$out/authorized_keys" "$R/root/.ssh/authorized_keys"
	"$ns" run install -d -m 700 -o 1000 -g 1000 "$R/home/solis/.ssh"
	"$ns" run install -m 600 -o 1000 -g 1000 "$out/authorized_keys" "$R/home/solis/.ssh/authorized_keys"
	say "$nkeys SSH public key(s) installed for solis and root"

	printf 'Solis Lite Debian image\nsnapshot: %s\npackages: %s\nwifi firmware: %s\n' "$SNAPSHOT" \
		"$(grep -v '^#' "$here/packages.txt" | tr -s '\n' ' ')" "$WIFI_FW_STATE" > "$out/release.txt"
	"$ns" run install -m 644 "$out/release.txt" "$R/etc/solis/release"

	"$ns" chroot "$R" dpkg-query -W -f '${Package} ${Version} ${Architecture}\n' \
		| sort > "$out/packages.manifest"

	# every timestamp newer than the snapshot is the build's own: clamp it
	"$ns" run find "$R" -xdev -newermt "@$SOURCE_DATE_EPOCH" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +

	say "manifest"
	"$ns" run find "$R" -xdev \( -type f -printf '%y %m %U %G %s %P -> %l\n' \) -o \
		-printf '%y %m %U %G 0 %P -> %l\n' | sort -k6 > "$out/rootfs.files"
	"$ns" run "$here/hash-tree.sh" "$R" > "$out/rootfs.sha256"
	sha256sum "$out/rootfs.files" "$out/rootfs.sha256" | sed "s#$out/##" > "$out/rootfs.manifest.sha256"

	say "ext4 image, $IMG_SIZE_MIB MiB"
	case "$(mke2fs -V 2>&1 | head -n1)" in
		"mke2fs 1.47.4 "*) ;;
		*) echo "need e2fsprogs 1.47.4 for reproducible ext4 layout (got: $(mke2fs -V 2>&1 | head -n1))" >&2; exit 1 ;;
	esac
	if command -v getfattr > /dev/null 2>&1 &&
		"$ns" run getfattr -R -h -m - --absolute-names "$R" 2>/dev/null | grep -q .; then
		echo "staging tree carries extended attributes: refusing to pack them" >&2
		exit 1
	fi
	rm -f "$out/debian.img"
	# lazy_*_init=0: the kernel must not find anything left to zero on first
	# mount (that would become write-zeroes requests on the loop device).
	MKE2FS_CONFIG="$here/mke2fs.conf" E2FSPROGS_FAKE_TIME=$SOURCE_DATE_EPOCH "$ns" run mke2fs -q -F -t ext4 \
		-L "$IMG_LABEL" -U "$IMG_UUID" -m 1 \
		-E "hash_seed=$IMG_UUID,lazy_itable_init=0,lazy_journal_init=0,nodiscard,root_owner=0:0" \
		-d "$R" "$out/debian.img" "${IMG_SIZE_MIB}M"
	e2fsck -fn "$out/debian.img"
	sha256sum "$out/debian.img" | sed "s#$out/##" | tee "$out/debian.img.sha256"
	say "compressed copy for transfer"
	gzip -9 -n -c "$out/debian.img" > "$out/debian.img.gz"
	sha256sum "$out/debian.img.gz" | sed "s#$out/##" | tee "$out/debian.img.gz.sha256"
	ls -la "$out/debian.img" "$out/debian.img.gz"
}
