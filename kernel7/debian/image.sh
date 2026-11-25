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

stage_image() {
	[ -s "$out/stage-base.tar" ] || { echo "no package stage: run ./build.sh base" >&2; exit 1; }
	say "unpacking the package stage"
	wipe "$R"
	mkdir -p "$R"
	"$ns" run tar -xf "$out/stage-base.tar" -C "$R" --numeric-owner

	say "overlay and configuration"
	# files of the invoking user appear as root's inside the namespace
	"$ns" run cp -a "$here/overlay/." "$R/"
	"$ns" run cp "$here/configure.sh" "$R/root/.solis-configure.sh"
	"$ns" chroot "$R" sh -e /root/.solis-configure.sh
	"$ns" run rm -f "$R/root/.solis-configure.sh"
	# systemd-resolved's stub; could not be set while the builder's own
	# resolv.conf was bind-mounted over the file
	"$ns" run ln -sfn ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"

	# SSH keys: kept out of the tracked tree, a copy stays in out/debian/
	if ! ssh_keys > "$out/authorized_keys" 2> "$out/authorized_keys.log"; then
		cat "$out/authorized_keys.log" >&2
		echo "SSH key selection failed" >&2
		exit 1
	fi
	cat "$out/authorized_keys.log"
	# belt and braces: nothing but ordinary public keys may end up in the image
	if grep -v -E '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]+( .*)?$' "$out/authorized_keys" | grep -q .; then
		echo "out/debian/authorized_keys holds something that is not an ordinary public key" >&2
		exit 1
	fi
	nkeys=$(grep -c . "$out/authorized_keys" || true)
	[ "$nkeys" != 0 ] || say "NOTE: no SSH keys embedded (use 'ssh solis@172.16.42.1' over USB, password 'solis', or /dev/ttyACM0)"
	"$ns" run install -d -m 700 "$R/root/.ssh"
	"$ns" run install -m 600 "$out/authorized_keys" "$R/root/.ssh/authorized_keys"
	"$ns" run install -d -m 700 -o 1000 -g 1000 "$R/home/solis/.ssh"
	"$ns" run install -m 600 -o 1000 -g 1000 "$out/authorized_keys" "$R/home/solis/.ssh/authorized_keys"
	say "$nkeys SSH public key(s) installed for solis and root"

	printf 'Solis Lite Debian image\nsnapshot: %s\npackages: %s\n' "$SNAPSHOT" \
		"$(grep -v '^#' "$here/packages.txt" | tr -s '\n' ' ')" > "$out/release.txt"
	"$ns" run install -m 644 "$out/release.txt" "$R/etc/solis/release"

	"$ns" chroot "$R" dpkg-query -W -f '${Package} ${Version} ${Architecture}\n' \
		| sort > "$out/packages.manifest"

	# every timestamp newer than the snapshot is the build's own: clamp it
	"$ns" run find "$R" -xdev -newermt "@$SOURCE_DATE_EPOCH" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +

	say "manifest"
	"$ns" run find "$R" -xdev -printf '%y %m %U %G %s %P -> %l\n' | sort -k6 > "$out/rootfs.files"
	"$ns" run "$here/hash-tree.sh" "$R" > "$out/rootfs.sha256"
	sha256sum "$out/rootfs.files" "$out/rootfs.sha256" | sed "s#$out/##" > "$out/rootfs.manifest.sha256"

	say "ext4 image, $IMG_SIZE_MIB MiB"
	rm -f "$out/debian.img"
	# lazy_*_init=0: the kernel must not find anything left to zero on first
	# mount (that would become write-zeroes requests on the loop device).
	E2FSPROGS_FAKE_TIME=$SOURCE_DATE_EPOCH "$ns" run mke2fs -q -F -t ext4 \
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
