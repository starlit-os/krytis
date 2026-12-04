kind: stack

depends:
  - freedesktop-sdk.bst:vm/config/useradd-ostree.bst
  - freedesktop-sdk.bst:components/podman.bst
  - freedesktop-sdk.bst:components/containers-common.bst
  - freedesktop-sdk.bst:components/skopeo.bst
  - freedesktop-sdk.bst:components/systemd-ukify.bst
  - freedesktop-sdk.bst:components/sbsigntools-maybe.bst
  # efitools' sign-efi-sig-list, for the Containerfile's SEAL_SECURE_BOOT
  # stage. Vendored: fdsdk deleted its EFI element family in 26.08. See
  # elements/core/efitools.bst.
  - core/efitools.bst
  - core/bootc.bst
  - core/efibootmgr.bst
  # Shim + MOK boot chain (#1822): Fedora's Microsoft-signed shim and MokManager,
  # and mokutil, which the junction's freedesktop-sdk-extra builds.
  - core/fedora-shim.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/mokutil.bst
  - config/secure-boot-cert.bst
  - config/secure-boot-chain.bst
  - config/bootc.bst
  - config/secureboot-loader-conf.bst
  # Masks systemd-pcrlock-make-policy.service. Its NV-index policy goes stale
  # on the first firmware update and fails every measured-UKI boot (#1584).
  - config/pcrlock-policy-mask.bst
  # Masks the systemd-sysupdate timers. bootc does the updates, no sysupdate.d
  # transfers ship, and the reboot unit fails every run (#1794).
  - config/sysupdate-timer-mask.bst
  # Refuses ghcr.io/starlit-os/krytis images without the static-key signature (#418).
  - config/container-sigpolicy.bst
