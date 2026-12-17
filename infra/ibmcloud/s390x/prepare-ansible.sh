#!/usr/bin/env bash
# Copyright 2026 The Kubernetes Authors.
# SPDX-License-Identifier: Apache-2.0
# Prepare a pinned HA playbook checkout without connecting to hosts.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
base=265bdf50241ecd71dd8fa07d4a8bd683571a03e9
tree=4aad3929a1f5713ff38091e8efe5ab20df1f0628
dest=${1:?Supply a new absolute directory for the Ansible checkout}
if [[ $dest != /* || -e $dest || -L $dest ]]; then
    echo 'A new, absolute destination is required.' >&2
    exit 1
fi
git clone --quiet --no-checkout --branch latest-updates --single-branch \
    https://github.com/sudharshanibm/k8s-ansible.git "$dest"
git -C "$dest" merge-base --is-ancestor "$base" origin/latest-updates
git -C "$dest" checkout --quiet --detach "$base"
git -C "$dest" remote remove origin
git -C "$dest" apply --index --check "$root/ha.patch"
git -C "$dest" apply --index "$root/ha.patch"
if [[ $(git -C "$dest" write-tree) != "$tree" ]]; then
    echo 'The HA source tree does not match the pinned revision.' >&2
    exit 1
fi
git -C "$dest" diff --exit-code
printf 'Verified HA playbook tree %s\n' "$tree"
