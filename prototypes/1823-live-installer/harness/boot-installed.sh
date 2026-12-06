#!/bin/bash
# Boot the #1823 prototype ISO (Dakota's live ISO built from Krytis) in QEMU.
# The ISO is attached as a USB-stick-style virtio disk, read-only via snapshot,
# plus an empty 40G target disk for the install. Serial goes to serial.log,
# the monitor to mon.sock (screendump).
set -euo pipefail
cd /var/tmp/1823
# Step 6: the install's NVRAM (vars.fd from boot.sh) with Secure Boot on and
# Krytis's db certificate in MokList, as after MokManager enrollment.
# SB=off keeps Secure Boot off; MOK=no leaves MokList empty.
args=(--enroll-microsoft --sb -d SecureBootEnable)
[ "${SB:-on}" = off ] && args=(--set-false SecureBootEnable)
[ "${MOK:-yes}" = yes ] && args+=(-d MokNew -d MokAuth --add-mok 605dab50-e046-4300-abb6-3dd810dd8b23 sealed-x/usr/lib/krytis/secure-boot/krytis-db.cer)
virt-fw-vars -i vars.fd -o vars-sb.fd "${args[@]}" >/dev/null
[ -f target.raw ] || truncate -s 40G target.raw
rm -f serial.log mon.sock ser.sock
exec qemu-system-x86_64 -name krytis-gh1823-vm -machine q35,smm=on,accel=kvm -global driver=cfi.pflash01,property=secure,value=on -cpu host -smp 4 -m 6144 \
  -drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/edk2/ovmf/OVMF_CODE_4M.secboot.fd \
  -drive if=pflash,format=raw,unit=1,file=vars-sb.fd \
  -name krytis-gh1823-installed \
  -drive if=virtio,format=raw,file=target.raw \
  -device virtio-vga -display none \
  -chardev socket,id=ser0,path=ser.sock,server=on,wait=off,logfile=serial.log -serial chardev:ser0 \
  -monitor unix:mon.sock,server,nowait \
  -netdev user,id=n0 -device virtio-net-pci,netdev=n0 \
  -smbios type=11,value=io.systemd.credential:getty.ttys.serial=ttyS0 \
  -smbios type=11,value=io.systemd.credential.binary:systemd.unit-dropin.serial-getty@ttyS0.service=$(cat dropin.b64) \
  -daemonize -pidfile qemu.pid
