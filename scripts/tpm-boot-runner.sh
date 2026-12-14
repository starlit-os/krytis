#!/usr/bin/env bash
# Run from the test workdir on the host or in the fallback container.
set -euo pipefail
. "$1/ovmf-paths.sh"
. "$1/swtpm-test.sh"
trap stop_swtpm EXIT
# Fedora 43's legacy 2 MiB OVMF boots with a TPM but no EFI TPM event log.
# Select the matching 4 MiB pair together and tell QEMU its actual format.
FW=/usr/share/edk2/ovmf
if [[ -f "$FW/OVMF_CODE_4M.qcow2" && -f "$FW/OVMF_VARS_4M.qcow2" ]]; then
    CODE="$FW/OVMF_CODE_4M.qcow2"
    VARS="$FW/OVMF_VARS_4M.qcow2"
    FORMAT=qcow2
else
    CODE=$(ovmf_code_plain)
    VARS=$(ovmf_vars_plain)
    FORMAT=raw
fi
cp "$VARS" vars.fd

TPM_ARGS=()
if [[ "${WITH_TPM}" == yes ]]; then
    start_local_swtpm "$PWD" boot
    TPM_ARGS=(-chardev "socket,id=chrtpm,path=$PWD/swtpm.sock"
              -tpmdev "emulator,id=tpm0,chardev=chrtpm"
              -device "tpm-tis,tpmdev=tpm0")
fi

# Keep the pcrextend success line on serial. Debug traffic can exhaust
# devkmsg's rate limit, and concurrent status output can split a line.
EXTRA='io.systemd.stub.kernel-cmdline-extra=console=ttyS0 printk.devkmsg=on loglevel=7 ignore_loglevel systemd.log_level=debug systemd.log_target=kmsg systemd.show_status=0'

# -no-reboot turns FailureAction=reboot-force into a clean QEMU exit instead of a
# loop, which is the difference between a test and a hang.
timeout 150 qemu-system-x86_64 \
    -enable-kvm -m 2048 -cpu host -smp 2 -machine q35 \
    -drive "if=pflash,format=${FORMAT},readonly=on,file=${CODE}" \
    -drive "if=pflash,format=${FORMAT},file=vars.fd" \
    -drive "file=esp.img,format=raw,if=virtio" \
    "${TPM_ARGS[@]}" \
    -smbios "type=11,value=${EXTRA}" \
    -display none -no-reboot \
    -serial file:serial.log
