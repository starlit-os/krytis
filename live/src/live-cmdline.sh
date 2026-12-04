# shellcheck shell=bash
# The x86_64 live kernel command line, in one place (#1822). Sourced by
# live/src/build-iso.sh (the unsealed ISO's BLS entry and Ventoy's loopback.cfg)
# and by mise/tasks/seal-live-uki (the .cmdline frozen into the signed live UKI
# of a sealed ISO). The label comes from krytis/live_label.
#
#   root=live:LABEL=...         dmsquash-live: find the ISO by volume label (blkid-based;
#                                works on USB flash drives, optical drives, and QEMU virtio-scsi;
#                                CDLABEL= requires cdrom_id which fails with the Debian-built
#                                initramfs on GnomeOS kernels; /dev/sr0 only exists for optical
#                                drives, breaking USB flash drive boots silently with quiet)
#   rd.live.image               enable dmsquash-live mode
#   rd.live.overlay.overlayfs=1 use overlayfs (not device mapper) for the rw layer
#   enforcing=0                 disable SELinux enforcement (GNOME OS ships it)
#   console=ttyS0,115200n8      serial output on amd64 (16550/QEMU q35) — validation target
#   console=ttyAMA0,115200n8    serial output on arm64 (PL011/QEMU virt) — validation target; listed
#                                last so it wins /dev/console on hardware where both UARTs exist
#   Both consoles listed: Linux silently ignores the one that doesn't exist on the running arch.
krytis_live_cmdline() {
    local label="${1:?krytis_live_cmdline needs the ISO label}"
    printf '%s' "root=live:LABEL=${label} rd.live.image rd.live.overlay.overlayfs=1 enforcing=0 console=ttyS0,115200n8 console=ttyAMA0,115200n8 console=tty0 rd.shell rd.info loglevel=7"
}
