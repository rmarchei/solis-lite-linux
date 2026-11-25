#!/bin/sh
# hash-tree.sh <dir>: sha256 of every regular file below <dir>, sorted by name.
# Run through ns.sh so that files only "root" may read can be read.
set -e
cd "$1"
find . -xdev -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum
