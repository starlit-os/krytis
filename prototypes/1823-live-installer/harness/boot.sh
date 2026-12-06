#!/bin/bash
# Boot the #1823 prototype ISO (Dakota's live ISO built from Krytis) in QEMU.
# The ISO is attached as a USB-stick-style virtio disk, read-only via snapshot,
# plus an empty 40G target disk for the install. Serial goes to serial.log,
# the monitor to mon.sock (screendump).
set -euo pipefail
cd /var/tmp/1823
# Step 6: Microsoft keys enrolled, Secure Boot off for the unsigned live kernel.
[ -n "${KEEP_VARS:-}" ] || virt-fw-vars -i /usr/share/edk2/ovmf/OVMF_VARS_4M.secboot.fd -o vars.fd --set-false SecureBootEnable >/dev/null 2>&1
[ -f target.raw ] || truncate -s 40G target.raw
rm -f serial.log mon.sock ser.sock
exec qemu-system-x86_64 -name krytis-gh1823-live -machine q35,smm=on,accel=kvm -global driver=cfi.pflash01,property=secure,value=on -cpu host -smp 4 -m 6144 \
  -drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/edk2/ovmf/OVMF_CODE_4M.secboot.fd \
  -drive if=pflash,format=raw,unit=1,file=vars.fd \
  -drive if=virtio,format=raw,file=boot.iso,snapshot=on \
  -drive if=virtio,format=raw,file=target.raw \
  -device virtio-vga -display none \
  -chardev socket,id=ser0,path=ser.sock,server=on,wait=off,logfile=serial.log -serial chardev:ser0 \
  -monitor unix:mon.sock,server,nowait \
  -netdev user,id=n0 -device virtio-net-pci,netdev=n0 \
  -daemonize -pidfile qemu.pid
