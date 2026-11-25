# Pinned inputs of the Debian root filesystem build (sourced by the scripts).
#
# Base trees: the official Debian "docker-debian-artifacts" root filesystems
# (debootstrap --variant=minbase output published by Debian's image
# maintainers), fetched by commit so the URL content cannot change:
#   https://raw.githubusercontent.com/debuerreotype/docker-debian-artifacts/<commit>/trixie/oci/blobs/rootfs.tar.gz
# They were built from the snapshot below; every further package comes from
# that same snapshot, so a rebuild sees exactly the same archive.
ARTIFACTS_URL=https://raw.githubusercontent.com/debuerreotype/docker-debian-artifacts
ARMHF_COMMIT=b0f3f8d58e227287884ef1a367c216e764de9de9
ARMHF_ROOTFS_SHA256=dfa0232b027632cfcd6c75af294b9fb093493d5e9bedb208e40bbda0d946291d
AMD64_COMMIT=865e49bb5782df1fa4b4c4d8d474e3583b67bfda
AMD64_ROOTFS_SHA256=133e21d3e00f3d2179ee10bc16a86f143abd8d09d42089b8b8542a3f01c80448
# snapshot.debian.org timestamp (Debian 13.8) and the matching epoch; the epoch
# is also the mtime clamp and the filesystem timestamp of the image
SNAPSHOT=20261123T000000Z
SNAPSHOT_EPOCH=1795392000
