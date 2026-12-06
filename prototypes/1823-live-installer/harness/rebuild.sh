#!/bin/bash
# Rebuild the #1823 prototype ISO, add a serial console to its live entry,
# and boot it (boot.sh). Waits for the machine to be free of heavy jobs first
# (AXEL.md § Builds and VM runs share the machine with other threads).
set -uo pipefail
cd /var/tmp/1823
P='[p]odman build --squash-all|[b]st .*build|[m]ise/tasks/(build|load-image|remote-build|build-iso|chunkify|generate-disk|boot-test|boot-vm|iso-|[a-z0-9-]+-test)|[q]emu-system.*krytis'
while pgrep -f "$P" >/dev/null; do sleep 60; done
echo "machine free at $(date +%H:%M)"
podman unshare rm -rf build rootwork out
podman run --rm --name gh1823-build -v /var/tmp/1823:/w:z -e WORK=/w/build -e ROOT_WORK=/w/rootwork \
    -e INSTALLER_TREE=/w/installer-tree -e SEED_UNUSED_WARN_ONLY=1 -e IMAGE="${IMAGE:-image}" -e REF="${REF:-ghcr.io/starlit-os/krytis:latest}" localhost/krytis:gh1823-tools \
    sh -c 'mkdir -p /var/tmp && exec python3 /w/live-iso/build.py /w/${IMAGE:-image} /w/out ${REF:-ghcr.io/starlit-os/krytis:latest}' \
    >"build-${1:-n}.log" 2>&1 || { echo "build failed"; tail -5 "build-${1:-n}.log"; exit 1; }
cp --reflink=auto out/dakota-live.iso boot.iso
export MTOOLS_SKIP_CHECK=1
mcopy -n -i boot.iso@@1048576 ::/loader/entries/dakota-live.conf entry.conf
sed -i 's/ quiet splash / console=tty0 console=ttyS0,115200 /' entry.conf
mcopy -o -i boot.iso@@1048576 entry.conf ::/loader/entries/dakota-live.conf
bash boot.sh && echo "vm started"
timeout 300 bash -c 'until grep -a -q -E " login:|emergency" serial.log 2>/dev/null; do sleep 5; done'
sleep 45
echo "--- sprout / failures:"
grep -a -E 'sprout|zram|FAILED|Read-only file system|greetd|emergency' serial.log | head -30 | cut -c1-180
