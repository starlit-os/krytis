#!/usr/bin/bash
# build-iso.sh <boot-files-tar> <squashfs-img> <output-iso>
# build-iso.sh --arch <arch>:<boot-tar>:<squashfs> [...] <output-iso>
#
# Creates a UEFI-bootable systemd-boot live ISO from pre-built components.
#
# Single-arch mode (backwards compatible):
#   build-iso.sh <boot-files-tar> <squashfs-img> <output-iso>
#
# Multi-arch mode:
#   build-iso.sh --arch x86_64:<boot-tar>:<squashfs> \
#                --arch aarch64:<boot-tar>:<squashfs> \
#                <output-iso>
#
# When multiple --arch flags are provided, the ISO includes per-arch kernels,
# initramfs images, squashfs rootfs images, and both EFI binaries in a single
# "fat ESP" so UEFI firmware on either architecture finds its boot binary.
#
# Options:
#   --arch <spec>       — arch:boot-tar:squashfs triplet (repeatable)
#   --title <string>    — boot-entry title (default: Krytis Live)
#   --label <string>    — ISO filesystem label (default: KRYTIS_LIVE)
#   --oci-layout <dir>  — OCI image layout to graft at /OCI, the offline install
#                         payload (scripts/iso-sd-boot.sh). Grafted, not copied:
#                         it is several GB.
#   --live-uki <file>   — sealed ISO (#1822, single-arch x86_64 only): boot through
#                         shim. <file> is the signed live UKI from
#                         `mise run seal-live-uki`; it goes to EFI/Linux/ and
#                         replaces the BLS entry and the loose kernel/initramfs on
#                         the ESP. Needs --shim-dir and --payload-config.
#   --shim-dir <dir>    — shimx64.efi, mmx64.efi, grubx64.efi (the Krytis-signed
#                         systemd-boot) and krytis-db.cer, signatures already
#                         checked by the caller (mise/tasks/build-iso).
#   --payload-config <sha256:…> — config digest of the embedded payload. The
#                         UKI's signed .krytis section must name it, and match the
#                         live root's kernel and module tree (scripts/live-uki-id.py).
#
# Secure Boot layout (--live-uki), in EFI/efi.img and on the ISO9660 root alike
# (Dakota's, projectbluefin/dakota#1934):
#     EFI/BOOT/BOOTX64.EFI      Fedora's shim, trusted by Microsoft's UEFI CA
#     EFI/BOOT/mmx64.efi        MokManager, for "Enroll key from disk"
#     EFI/BOOT/grubx64.efi      the Krytis-signed systemd-boot, which shim loads
#     EFI/Linux/krytis-live.efi the signed live UKI, found by systemd-boot itself
#     Enroll Krytis Secure Boot key.cer   the certificate MokManager enrolls
#
# Boot architecture without --live-uki (no GRUB2, no shim):
#   El Torito EFI entry → EFI/efi.img (FAT ESP image containing):
#     EFI/BOOT/BOOTX64.EFI or BOOTAA64.EFI  systemd-boot EFI binary (arch-detected)
#     loader/loader.conf        systemd-boot configuration
#     loader/entries/*.conf     boot entries (one per arch in multi-arch mode)
#     images/pxeboot/           kernel/initramfs (per-arch subdirs in multi-arch mode)
#   ISO9660 root:
#     EFI/BOOT/BOOTX64.EFI      EFI fallback path (same binary) for Proxmox OVMF / Ventoy
#     EFI/efi.img               (also referenced by El Torito)
#     images/pxeboot/*          kernel/initramfs copies for loopback ISO boot tools
#     boot/grub/loopback.cfg    metadata for Ventoy/GRUB-style loopback boot
#     LiveOS/squashfs.img       squashfs of the full Krytis live rootfs (single-arch)
#     LiveOS/squashfs-<arch>.img  per-arch squashfs (multi-arch)
#     OCI/                      offline install payload as an OCI layout, read by
#                               fisherman at /run/initramfs/live/OCI (--oci-layout)
#
# Live boot flow:
#   UEFI firmware → El Torito → FAT ESP → systemd-boot → kernel+initramfs
#   dmsquash-live: scans for LABEL=KRYTIS_LIVE → mounts ISO → squashfs → overlayfs
#
# Validation: serial console output on ttyS0 should show greetd.service starting.

set -euo pipefail

# shellcheck source=live/src/live-cmdline.sh
source "$(dirname "${BASH_SOURCE[0]}")/live-cmdline.sh"

ARCH_SPECS=()
LABEL=""
OCI_LAYOUT=""
LIVE_UKI=""
SHIM_DIR=""
PAYLOAD_CONFIG=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --arch)  ARCH_SPECS+=("${2:?--arch requires arch:boot-tar:squashfs}"); shift 2 ;;
        --title) LIVE_TITLE="${2:?--title requires a string}"; shift 2 ;;
        --label) LABEL="${2:?--label requires a string}"; shift 2 ;;
        --oci-layout) OCI_LAYOUT="${2:?--oci-layout requires a directory}"; shift 2 ;;
        --live-uki) LIVE_UKI="${2:?--live-uki requires a file}"; shift 2 ;;
        --shim-dir) SHIM_DIR="${2:?--shim-dir requires a directory}"; shift 2 ;;
        --payload-config) PAYLOAD_CONFIG="${2:?--payload-config requires a digest}"; shift 2 ;;
        *)       break ;;
    esac
done

LIVE_TITLE="${LIVE_TITLE:-Krytis Live}"
LABEL="${LABEL:-KRYTIS_LIVE}"
MULTI_ARCH=false

# The certificate's name on the media, as Dakota's ISO names it: what the user
# looks for in MokManager's "Enroll key from disk" file browser.
CERT_NAME="Enroll Krytis Secure Boot key.cer"
SHIM_FILES=(shimx64.efi mmx64.efi grubx64.efi krytis-db.cer)
if [[ -n "${LIVE_UKI}${SHIM_DIR}${PAYLOAD_CONFIG}" ]]; then
    [[ -n "${LIVE_UKI}" && -n "${SHIM_DIR}" && -n "${PAYLOAD_CONFIG}" ]] || {
        echo "ERROR: --live-uki, --shim-dir and --payload-config go together" >&2; exit 1; }
    [[ -f "${LIVE_UKI}" ]] || { echo "ERROR: --live-uki ${LIVE_UKI} not found" >&2; exit 1; }
    for f in "${SHIM_FILES[@]}"; do
        [[ -f "${SHIM_DIR}/${f}" ]] || { echo "ERROR: --shim-dir has no ${f}" >&2; exit 1; }
    done
fi

# xorriso and implantisomd5 have no freedesktop-sdk component, so on immutable
# hosts (e.g. Krytis) they are routed through the iso-tools container. Override
# with a `podman run ... xorriso` command via the XORRISO env var; defaults to
# the host binary for dakota/bluefin CI. The rest of the ESP toolchain (mtools,
# dosfstools, truncate, tar) runs on the host either way.
XORRISO="${XORRISO:-xorriso}"
IMPLANTISOMD5="${IMPLANTISOMD5:-implantisomd5}"

if [[ ${#ARCH_SPECS[@]} -gt 0 ]]; then
    # Multi-arch mode: remaining arg is output ISO
    MULTI_ARCH=true
    [[ -z "${LIVE_UKI}" ]] || { echo "ERROR: --live-uki is x86_64 single-arch only" >&2; exit 1; }
    OUTPUT_ISO="${1:?Usage: build-iso.sh --arch <arch>:<boot-tar>:<squashfs> [...] <output-iso>}"
    echo ">>> Multi-arch mode: ${#ARCH_SPECS[@]} architecture(s)"
else
    # Single-arch mode (backwards compatible)
    BOOT_TAR="${1:?Usage: build-iso.sh <boot-files-tar> <squashfs-img> <output-iso>}"
    SQUASHFS_SRC="${2:?Usage: build-iso.sh <boot-files-tar> <squashfs-img> <output-iso>}"
    OUTPUT_ISO="${3:?Usage: build-iso.sh <boot-files-tar> <squashfs-img> <output-iso>}"
fi

WORK=$(mktemp -d "${TMPDIR:-/tmp}/iso-build.XXXXXX")
# shellcheck disable=SC2064  # WORK is set above; expanding now is intentional
trap "chmod -R u+rwX '${WORK}' 2>/dev/null; rm -rf '${WORK}'" EXIT

ISO_ROOT="${WORK}/iso-root"
ESP_STAGING="${WORK}/esp-staging"

mkdir -p "${ISO_ROOT}/EFI" "${ISO_ROOT}/LiveOS"
mkdir -p \
    "${ESP_STAGING}/EFI/BOOT" \
    "${ESP_STAGING}/loader/entries" \
    "${ESP_STAGING}/images/pxeboot"

# Map of arch → serial console device for kernel cmdline
declare -A SERIAL_CONSOLE
SERIAL_CONSOLE[x86_64]="ttyS0"
SERIAL_CONSOLE[aarch64]="ttyAMA0"

# EFI binary filename per arch (UEFI spec well-known paths)
declare -A EFI_BINARY_NAME
EFI_BINARY_NAME[x86_64]="BOOTX64.EFI"
EFI_BINARY_NAME[aarch64]="BOOTAA64.EFI"

# systemd-boot source binary name per arch
declare -A SYSTEMD_BOOT_SRC
SYSTEMD_BOOT_SRC[x86_64]="systemd-bootx64.efi"
SYSTEMD_BOOT_SRC[aarch64]="systemd-bootaa64.efi"

# ── Helper: process one architecture's boot files ───────────────────────────
# Sets: VMLINUZ, INITRD, BOOT_EFI_SRC, BOOT_EFI_DEST for the given arch
process_arch_boot_files() {
    local arch="$1"
    local boot_tar="$2"
    local boot_dir="${WORK}/boot-files-${arch}"

    mkdir -p "${boot_dir}"
    echo ">>> [${arch}] Extracting boot files..."
    tar -xf "${boot_tar}" -C "${boot_dir}" --no-same-owner

    local kernel
    # shellcheck disable=SC2012  # kernel version dirs have no special chars; ls|sort -V is correct
    kernel=$(ls "${boot_dir}/usr/lib/modules" | sort -V | tail -1)
    echo ">>> [${arch}] Kernel: ${kernel}"

    VMLINUZ="${boot_dir}/usr/lib/modules/${kernel}/vmlinuz"
    INITRD="${boot_dir}/usr/lib/modules/${kernel}/initramfs.img"

    # Detect EFI binary
    local efi_src_name="${SYSTEMD_BOOT_SRC[${arch}]}"
    local efi_dest_name="${EFI_BINARY_NAME[${arch}]}"
    BOOT_EFI_SRC="${boot_dir}/usr/lib/systemd/boot/efi/${efi_src_name}"
    BOOT_EFI_DEST="EFI/BOOT/${efi_dest_name}"

    if [[ ! -f "${BOOT_EFI_SRC}" ]]; then
        # Fallback: try all candidates (handles cross-arch boot tar naming)
        BOOT_EFI_SRC=""
        for _candidate in \
            "systemd-bootaa64.efi:EFI/BOOT/BOOTAA64.EFI" \
            "systemd-bootx64.efi:EFI/BOOT/BOOTX64.EFI"; do
            local _src="${boot_dir}/usr/lib/systemd/boot/efi/${_candidate%%:*}"
            local _dest="${_candidate##*:}"
            if [[ -f "${_src}" ]]; then
                BOOT_EFI_SRC="${_src}"
                BOOT_EFI_DEST="${_dest}"
                break
            fi
        done
    fi

    [[ -n "${BOOT_EFI_SRC}" ]] || { echo "ERROR: [${arch}] no systemd-boot EFI binary found"; exit 1; }
    for f in "${VMLINUZ}" "${INITRD}" "${BOOT_EFI_SRC}"; do
        [[ -f "${f}" ]] || { echo "ERROR: [${arch}] missing ${f}"; exit 1; }
    done

    echo ">>> [${arch}] Kernel:    $(du -sh "${VMLINUZ}" | cut -f1)"
    echo ">>> [${arch}] Initramfs: $(du -sh "${INITRD}" | cut -f1)"
    echo ">>> [${arch}] EFI:       ${BOOT_EFI_SRC} → ${BOOT_EFI_DEST}"
}

# Track total ESP size across architectures
ESP_TOTAL_MB=36  # base headroom for loader config and FAT metadata

if [[ "${MULTI_ARCH}" == "true" ]]; then
    # ── Multi-arch mode ─────────────────────────────────────────────────────
    FIRST_ARCH=""
    for spec in "${ARCH_SPECS[@]}"; do
        IFS=':' read -r arch boot_tar squashfs_src <<< "${spec}"
        [[ -n "${arch}" && -n "${boot_tar}" && -n "${squashfs_src}" ]] || \
            { echo "ERROR: --arch requires arch:boot-tar:squashfs (got: ${spec})"; exit 1; }

        [[ -z "${FIRST_ARCH}" ]] && FIRST_ARCH="${arch}"

        process_arch_boot_files "${arch}" "${boot_tar}"

        # Per-arch kernel/initrd in ESP
        mkdir -p "${ESP_STAGING}/images/pxeboot/${arch}"
        cp "${VMLINUZ}" "${ESP_STAGING}/images/pxeboot/${arch}/vmlinuz"
        cp "${INITRD}"  "${ESP_STAGING}/images/pxeboot/${arch}/initrd.img"

        # EFI binary — both can coexist in EFI/BOOT/
        cp "${BOOT_EFI_SRC}" "${ESP_STAGING}/${BOOT_EFI_DEST}"

        # Per-arch BLS entry with rd.live.squashimg pointing to the correct squashfs
        local_console="${SERIAL_CONSOLE[${arch}]:-ttyS0}"
        cat > "${ESP_STAGING}/loader/entries/krytis-live-${arch}.conf" << EOF
title   ${LIVE_TITLE} (${arch})
linux   /images/pxeboot/${arch}/vmlinuz
initrd  /images/pxeboot/${arch}/initrd.img
options root=live:LABEL=${LABEL} rd.live.image rd.live.overlay.overlayfs=1 rd.live.squashimg=squashfs-${arch}.img enforcing=0 console=${local_console},115200n8 console=tty0 rd.shell rd.info loglevel=7
EOF

        # Per-arch squashfs
        echo ">>> [${arch}] Copying squashfs..."
        cp "${squashfs_src}" "${ISO_ROOT}/LiveOS/squashfs-${arch}.img"
        echo ">>> [${arch}] Squashfs: $(du -sh "${ISO_ROOT}/LiveOS/squashfs-${arch}.img" | cut -f1)"

        # ISO-root fallback boot files (per-arch subdirs)
        mkdir -p "${ISO_ROOT}/EFI/BOOT" "${ISO_ROOT}/images/pxeboot/${arch}"
        cp "${BOOT_EFI_SRC}" "${ISO_ROOT}/${BOOT_EFI_DEST}"
        cp "${VMLINUZ}" "${ISO_ROOT}/images/pxeboot/${arch}/vmlinuz"
        cp "${INITRD}"  "${ISO_ROOT}/images/pxeboot/${arch}/initrd.img"

        # Accumulate ESP size
        initrd_mb=$(du -m "${INITRD}" | cut -f1)
        vmlinuz_mb=$(du -m "${VMLINUZ}" | cut -f1)
        ESP_TOTAL_MB=$(( ESP_TOTAL_MB + initrd_mb + vmlinuz_mb + 1 ))
    done

    # loader.conf defaults to the first architecture listed
    cat > "${ESP_STAGING}/loader/loader.conf" << EOF
timeout 5
default krytis-live-${FIRST_ARCH}.conf
EOF

    # Loopback config for Ventoy — one entry per arch
    mkdir -p "${ISO_ROOT}/boot/grub"
    {
        for spec in "${ARCH_SPECS[@]}"; do
            IFS=':' read -r arch _bt _sf <<< "${spec}"
            local_console="${SERIAL_CONSOLE[${arch}]:-ttyS0}"
            cat << EOF
menuentry "${LIVE_TITLE} (${arch})" {
    linux /images/pxeboot/${arch}/vmlinuz root=live:LABEL=${LABEL} rd.live.image rd.live.overlay.overlayfs=1 rd.live.squashimg=squashfs-${arch}.img enforcing=0 console=${local_console},115200n8 console=tty0 rd.shell rd.info loglevel=7 rd.live.isofile=\${iso_path}
    initrd /images/pxeboot/${arch}/initrd.img
}
EOF
        done
    } > "${ISO_ROOT}/boot/grub/loopback.cfg"

else
    # ── Single-arch mode (backwards compatible) ─────────────────────────────
    BOOT_DIR="${WORK}/boot-files"
    mkdir -p "${BOOT_DIR}"
    echo ">>> Extracting boot files..."
    tar -xf "${BOOT_TAR}" -C "${BOOT_DIR}" --no-same-owner

    # shellcheck disable=SC2012  # kernel version dirs have no special chars; ls|sort -V is correct
    kernel=$(ls "${BOOT_DIR}/usr/lib/modules" | sort -V | tail -1)
    echo ">>> Kernel: ${kernel}"

    VMLINUZ="${BOOT_DIR}/usr/lib/modules/${kernel}/vmlinuz"
    INITRD="${BOOT_DIR}/usr/lib/modules/${kernel}/initramfs.img"

    BOOT_EFI_SRC=""
    BOOT_EFI_DEST=""
    for _candidate in \
        "systemd-bootaa64.efi:EFI/BOOT/BOOTAA64.EFI" \
        "systemd-bootx64.efi:EFI/BOOT/BOOTX64.EFI"; do
        _src="${BOOT_DIR}/usr/lib/systemd/boot/efi/${_candidate%%:*}"
        _dest="${_candidate##*:}"
        if [[ -f "${_src}" ]]; then
            BOOT_EFI_SRC="${_src}"
            BOOT_EFI_DEST="${_dest}"
            break
        fi
    done
    [[ -n "${BOOT_EFI_SRC}" ]] || { echo "ERROR: no systemd-boot EFI binary found in boot-files tar"; exit 1; }

    for f in "${VMLINUZ}" "${INITRD}" "${BOOT_EFI_SRC}"; do
        [[ -f "${f}" ]] || { echo "ERROR: missing ${f}"; exit 1; }
    done
    echo ">>> Kernel:   $(du -sh "${VMLINUZ}"  | cut -f1)"
    echo ">>> Initramfs: $(du -sh "${INITRD}"   | cut -f1)"

    # The kernel command line, with what each option does: live/src/live-cmdline.sh.
    LIVE_CMDLINE=$(krytis_live_cmdline "${LABEL}")

    if [[ -n "${LIVE_UKI}" ]]; then
        [[ "${BOOT_EFI_DEST}" == "EFI/BOOT/BOOTX64.EFI" ]] || {
            echo "ERROR: --live-uki is x86_64 only, and this boot tar is ${BOOT_EFI_DEST}" >&2; exit 1; }
        # The UKI was signed at publish for one payload. Its kernel has to load
        # this live root's modules, so refuse it unless its signed .krytis section
        # names this payload and this exact kernel and module tree.
        echo ">>> Checking the live UKI was built for this payload and live root..."
        python3 "$(dirname "${BASH_SOURCE[0]}")/../../scripts/live-uki-id.py" check \
            "${LIVE_UKI}" "${BOOT_DIR}/usr/lib/modules/${kernel}" --payload-config "${PAYLOAD_CONFIG}"
        # dmsquash-live finds the ISO by the label frozen into the signed
        # .cmdline, so a UKI sealed for another --label would never find its root.
        uki_cmdline=$(python3 "$(dirname "${BASH_SOURCE[0]}")/../../scripts/live-uki-id.py" section "${LIVE_UKI}" .cmdline)
        case " ${uki_cmdline} " in
            *" root=live:LABEL=${LABEL} "*) ;;
            *) echo "ERROR: the live UKI's .cmdline has no root=live:LABEL=${LABEL}: ${uki_cmdline}" >&2; exit 1 ;;
        esac
        echo ">>> EFI:      shim → Krytis-signed systemd-boot → EFI/Linux/krytis-live.efi"
        for tree in "${ESP_STAGING}" "${ISO_ROOT}"; do
            mkdir -p "${tree}/EFI/BOOT" "${tree}/EFI/Linux"
            cp "${SHIM_DIR}/shimx64.efi" "${tree}/EFI/BOOT/BOOTX64.EFI"
            cp "${SHIM_DIR}/mmx64.efi"   "${tree}/EFI/BOOT/mmx64.efi"
            cp "${SHIM_DIR}/grubx64.efi" "${tree}/EFI/BOOT/grubx64.efi"
            cp "${LIVE_UKI}"             "${tree}/EFI/Linux/krytis-live.efi"
            cp "${SHIM_DIR}/krytis-db.cer" "${tree}/${CERT_NAME}"
        done
        # systemd-boot lists EFI/Linux/*.efi by itself (Type #2 entries).
        cat > "${ESP_STAGING}/loader/loader.conf" << 'EOF'
timeout 5
default krytis-live.efi
EOF
        echo ">>> EFI fallback: the shim chain added to ISO root"
    else
        echo ">>> EFI:      ${BOOT_EFI_SRC} → ${BOOT_EFI_DEST}"
        cp "${BOOT_EFI_SRC}" "${ESP_STAGING}/${BOOT_EFI_DEST}"
        cp "${VMLINUZ}" "${ESP_STAGING}/images/pxeboot/vmlinuz"
        cp "${INITRD}"  "${ESP_STAGING}/images/pxeboot/initrd.img"

        cat > "${ESP_STAGING}/loader/loader.conf" << 'EOF'
timeout 5
default krytis-live.conf
EOF

        cat > "${ESP_STAGING}/loader/entries/krytis-live.conf" << EOF
title   ${LIVE_TITLE}
linux   /images/pxeboot/vmlinuz
initrd  /images/pxeboot/initrd.img
options ${LIVE_CMDLINE}
EOF

        # EFI fallback path on the ISO9660 root
        mkdir -p "${ISO_ROOT}/EFI/BOOT"
        cp "${BOOT_EFI_SRC}" "${ISO_ROOT}/${BOOT_EFI_DEST}"
        echo ">>> EFI fallback: ${BOOT_EFI_DEST} added to ISO root"
    fi

    # ISO-root kernel/initramfs and loopback metadata. Kept on a sealed ISO too:
    # Ventoy's loopback boot can't go through shim, so it stays a Secure Boot
    # off path (docs/skills/krytis-live-config.md).
    mkdir -p "${ISO_ROOT}/images/pxeboot" "${ISO_ROOT}/boot/grub"
    cp "${VMLINUZ}" "${ISO_ROOT}/images/pxeboot/vmlinuz"
    cp "${INITRD}"  "${ISO_ROOT}/images/pxeboot/initrd.img"
    cat > "${ISO_ROOT}/boot/grub/loopback.cfg" << EOF
menuentry "${LIVE_TITLE}" {
    linux /images/pxeboot/vmlinuz ${LIVE_CMDLINE} rd.live.isofile=\${iso_path}
    initrd /images/pxeboot/initrd.img
}
EOF
    echo ">>> Loopback boot metadata added to ISO root"

    echo ">>> Copying squashfs..."
    cp "${SQUASHFS_SRC}" "${ISO_ROOT}/LiveOS/squashfs.img"
    echo ">>> Squashfs: $(du -sh "${ISO_ROOT}/LiveOS/squashfs.img" | cut -f1)"

    if [[ -n "${LIVE_UKI}" ]]; then
        # du -m rounds up per file; +1 per file covers the FAT cluster slack.
        ESP_TOTAL_MB=32
        for f in "${LIVE_UKI}" "${SHIM_DIR}"/{shimx64.efi,mmx64.efi,grubx64.efi,krytis-db.cer}; do
            ESP_TOTAL_MB=$(( ESP_TOTAL_MB + $(du -m "${f}" | cut -f1) + 1 ))
        done
    else
        INITRD_MB=$(du -m "${INITRD}"  | cut -f1)
        VMLINUZ_MB=$(du -m "${VMLINUZ}" | cut -f1)
        ESP_TOTAL_MB=$(( INITRD_MB + VMLINUZ_MB + 4 + 32 ))
    fi
fi

# ── Create the FAT ESP image ────────────────────────────────────────────────
ESP_IMG="${ISO_ROOT}/EFI/efi.img"

echo ">>> Creating ${ESP_TOTAL_MB} MiB FAT ESP image..."
truncate -s "${ESP_TOTAL_MB}M" "${ESP_IMG}"
mkfs.fat -F 32 -n "ESP" "${ESP_IMG}"

# Populate the FAT image using mtools — no loop mount required, works
# in unprivileged/restricted containers.
# MTOOLS_SKIP_CHECK=1 suppresses geometry-mismatch warnings on raw images.
export MTOOLS_SKIP_CHECK=1

# Create directory structure in the FAT image.
# mmd fails silently if a directory already exists, so create the deepest
# paths first and let parent creation be implicit where mtools supports it.
# The sealed ESP has no BLS entry and no loose kernel: leave those directories
# out, so MokManager's "Enroll key from disk" file list is EFI/, loader/ and the
# certificate.
if [[ -n "${LIVE_UKI}" ]]; then
    mmd -i "${ESP_IMG}" ::/EFI ::/EFI/BOOT ::/loader
else
    mmd -i "${ESP_IMG}" ::/EFI ::/EFI/BOOT ::/loader ::/loader/entries ::/images ::/images/pxeboot
fi

if [[ "${MULTI_ARCH}" == "true" ]]; then
    for spec in "${ARCH_SPECS[@]}"; do
        IFS=':' read -r arch _bt _sf <<< "${spec}"
        mmd -i "${ESP_IMG}" "::/images/pxeboot/${arch}"
        mcopy -i "${ESP_IMG}" "${ESP_STAGING}/images/pxeboot/${arch}/vmlinuz" "::/images/pxeboot/${arch}/vmlinuz"
        mcopy -i "${ESP_IMG}" "${ESP_STAGING}/images/pxeboot/${arch}/initrd.img" "::/images/pxeboot/${arch}/initrd.img"
        mcopy -i "${ESP_IMG}" "${ESP_STAGING}/loader/entries/krytis-live-${arch}.conf" "::/loader/entries/krytis-live-${arch}.conf"

        local_efi_dest="EFI/BOOT/${EFI_BINARY_NAME[${arch}]}"
        mcopy -i "${ESP_IMG}" "${ESP_STAGING}/${local_efi_dest}" "::/${local_efi_dest}"
    done
elif [[ -n "${LIVE_UKI}" ]]; then
    mmd -i "${ESP_IMG}" ::/EFI/Linux
    for f in BOOTX64.EFI mmx64.efi grubx64.efi; do
        mcopy -i "${ESP_IMG}" "${ESP_STAGING}/EFI/BOOT/${f}" "::/EFI/BOOT/${f}"
    done
    mcopy -i "${ESP_IMG}" "${ESP_STAGING}/EFI/Linux/krytis-live.efi" "::/EFI/Linux/krytis-live.efi"
    mcopy -i "${ESP_IMG}" "${ESP_STAGING}/${CERT_NAME}" "::/${CERT_NAME}"
else
    mcopy -i "${ESP_IMG}" "${ESP_STAGING}/${BOOT_EFI_DEST}" "::/${BOOT_EFI_DEST}"
    mcopy -i "${ESP_IMG}" "${ESP_STAGING}/images/pxeboot/vmlinuz" "::/images/pxeboot/vmlinuz"
    mcopy -i "${ESP_IMG}" "${ESP_STAGING}/images/pxeboot/initrd.img" "::/images/pxeboot/initrd.img"
    mcopy -i "${ESP_IMG}" "${ESP_STAGING}/loader/entries/krytis-live.conf" "::/loader/entries/krytis-live.conf"
fi
mcopy -i "${ESP_IMG}" "${ESP_STAGING}/loader/loader.conf" "::/loader/loader.conf"

# ── Assemble the ISO with xorriso ────────────────────────────────────────────
echo ">>> Assembling ISO..."
# xorriso -as mkisofs mode:
#   -iso-level 3   required for files >2 GiB (squashfs is ~4.5 GiB)
#   -r             Rock Ridge extensions (Linux long filenames / permissions)
#   -J --joliet-long  Joliet extensions (Windows compatibility; also how
#                  verify-iso-payload reads the OCI layout's 64-char blob names)
#   --efi-boot EFI/efi.img   El Torito EFI boot entry (platform 0xef)
#   -efi-boot-part           expose the EFI image as a GPT partition
#   --efi-boot-image         finalize the EFI boot partition record
#   -graft-points /OCI=<dir>  the payload layout, added in place (--oci-layout)
# This is the approach used since the repo's first working ISO (commit 7ab0901).
# It produces:
#   - A protective MBR (type 0xEE) so UEFI firmware immediately switches to GPT
#   - A GPT entry covering the ESP image — old firmware (2022 Acer, Dell pre-2023)
#     scans for this and auto-discovers the USB as a bootable EFI device
#   - An El Torito EFI catalog entry for optical/VM/newer-firmware boot
#   - fdisk reports "Disklabel type: gpt" — confirming the protective MBR
#
# Why NOT native mode with part_like_isohybrid / partition_entry=gpt_basdat:
#   That approach creates a hybrid MBR (not protective), so fdisk reports "dos".
#   Old UEFI firmware sees a "dos" disk, skips GPT, finds no EFI entries in the
#   MBR partition table, and does not show the USB in the boot menu.
#   (See issues #15, https://github.com/projectbluefin/dakota-iso/issues/15)
GRAFTS=()
if [[ -n "${OCI_LAYOUT}" ]]; then
    [[ -f "${OCI_LAYOUT}/index.json" ]] || { echo "ERROR: ${OCI_LAYOUT} is not an OCI layout (no index.json)" >&2; exit 1; }
    GRAFTS=(-graft-points "/=${ISO_ROOT}" "/OCI=${OCI_LAYOUT}")
else
    GRAFTS=("${ISO_ROOT}")
fi
# shellcheck disable=SC2086  # XORRISO may be a multi-word `podman run ...` command
${XORRISO} -as mkisofs \
    -iso-level 3 \
    -r \
    -J --joliet-long \
    -V "${LABEL}" \
    --efi-boot EFI/efi.img \
    -efi-boot-part \
    --efi-boot-image \
    -o "${OUTPUT_ISO}" \
    "${GRAFTS[@]}"

# shellcheck disable=SC2086
${IMPLANTISOMD5} "${OUTPUT_ISO}" 2>/dev/null || true

# ── Verify protective MBR + GPT layout ───────────────────────────────────────
# Expected: "System area summary: MBR protective-msdos-label cyl-align-off GPT"
# fdisk on the ISO should report "Disklabel type: gpt" (not "dos").
# "dos" means a hybrid MBR was created instead of a protective one — old
# firmware will not see the GPT and may not discover the USB as bootable.
echo ">>> Partition layout:"
# shellcheck disable=SC2086
${XORRISO} -indev "${OUTPUT_ISO}" -report_system_area plain 2>/dev/null | \
    grep -E '^(System area|ISO image size|MBR|GPT|Partition)' || true
# shellcheck disable=SC2086
${XORRISO} -indev "${OUTPUT_ISO}" -report_system_area plain 2>/dev/null | \
    grep 'System area summary' | grep -q 'protective' && \
    echo ">>> Protective MBR + GPT: OK" || \
    echo ">>> WARNING: protective MBR not found — USB may not boot on older firmware"

echo ">>> Done: ${OUTPUT_ISO} ($(du -sh "${OUTPUT_ISO}" | cut -f1))"
