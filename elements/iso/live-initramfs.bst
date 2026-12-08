# The seed-and-migrate live ISO's initramfs (#1943): the image's own initramfs
# (core/initramfs.bst), rebuilt without the NVIDIA and nouveau drivers. Their
# firmware (the GSP images) is about half of the image's ~232 MB initramfs, and
# the signed live UKI has to fit the 256 MiB El Torito ESP next to shim,
# MokManager and systemd-boot (docs/skills/live-iso.md § The signed live UKI).
# The live session gets its GPU driver from the live root after switch-root;
# until then it has the firmware framebuffer (owner, 2026-12-09).
#
# ISO-only: nothing in the image depends on it. `mise run seal-seed-live-uki`
# puts it in the signed live UKI together with the published image's kernel and
# Dakota's live.cpio hook (files/live-iso/initrd/).
#
# It reuses core/initramfs.bst's dracut configuration, staged from that
# element's artifact, so the two can't drift: same modules, same dlopen'ed
# libraries, same clock epoch. Update path: none of its own; it follows
# core/initramfs.bst and the kernel.
kind: script

build-depends:
  - freedesktop-sdk.bst:components/fakecap.bst
  - freedesktop-sdk.bst:vm/prepare-image.bst
  - stacks/base-system.bst
  - stacks/bootc.bst
  - core/os-release.bst
  - core/linux-cachyos.bst
  - freedesktop-sdk.bst:components/plymouth.bst
  - config/plymouth-theme.bst
  - gnome-build-meta.bst:sdk/cantarell-fonts.bst
  # Its /usr/lib/dracut/dracut.conf.d/ files are the configuration used here.
  - core/initramfs.bst

variables:
  uuidnamespace: 042dab3d-c024-448b-a70e-927daef22a59
  # core/initramfs.bst's clock epoch (#1595); keep the two equal.
  clock-epoch: '1794355200'

environment:
  LD_PRELOAD: /usr/libexec/fakecap/fakecap.so
  FAKECAP_DB: /fakecap

config:
  commands:
    - mkdir -p /fakecap /tmp /var/tmp

    - |
      prepare-image.sh --noroot --noboot \
                       --seed "%{uuidnamespace}" >/dev/null

    - echo '%{libdir}' >/etc/ld.so.conf

    - |
      KVER=$(find /usr/lib/modules -maxdepth 1 -mindepth 1 -type d | head -1 | xargs basename)
      ls /usr/lib/dracut/dracut.conf.d/30-bootcrew-bootc-container-build.conf >/dev/null
      # Only in this sandbox: the GPU drivers whose firmware doesn't fit.
      printf 'omit_drivers+=" nvidia nvidia_drm nvidia_modeset nvidia_uvm nvidia_peermem nouveau "\n' \
        > /usr/lib/dracut/dracut.conf.d/90-krytis-live-no-nvidia.conf
      echo %{clock-epoch} > /usr/lib/clock-epoch
      touch -m -d "@%{clock-epoch}" /usr/lib/clock-epoch
      mkdir -p "%{install-root}%{indep-libdir}/krytis-live"
      # The kernel version is in the name, so the signing step can check that the
      # image it seals has the same kernel.
      SOURCE_DATE_EPOCH=%{clock-epoch} dracut --force \
        --install /usr/lib/clock-epoch \
        "%{install-root}%{indep-libdir}/krytis-live/initramfs-${KVER}.img" "${KVER}"
      # The exact kernel build, not just its version string: the signing step
      # refuses an image whose vmlinuz has another hash (Codacy on #1997).
      sha256sum "/usr/lib/modules/${KVER}/vmlinuz" | cut -d' ' -f1 \
        > "%{install-root}%{indep-libdir}/krytis-live/vmlinuz-${KVER}.sha256"

    - |
      KVER=$(find /usr/lib/modules -maxdepth 1 -mindepth 1 -type d | head -1 | xargs basename)
      IMG="%{install-root}%{indep-libdir}/krytis-live/initramfs-${KVER}.img"
      CONTENTS=$(lsinitrd "${IMG}")
      if printf '%s\n' "${CONTENTS}" | grep -E '/(nvidia|nouveau)[^/]*\.ko|lib/firmware/nvidia/'; then
        echo "ERROR: the live initramfs still carries NVIDIA drivers or firmware (lines above)." >&2
        exit 1
      fi
      for want in 'bootc-root-setup\.service' 'usr/bin/btrfs' 'plymouth'; do
        printf '%s\n' "${CONTENTS}" | grep -q "${want}" || {
          echo "ERROR: ${want} is missing from the live initramfs; the live boot needs it." >&2
          exit 1
        }
      done
      FULL="/usr/lib/modules/${KVER}/initramfs.img"
      echo "==> live initramfs: $(stat -c %s "${IMG}") bytes (the image's: $(stat -c %s "${FULL}"))"
