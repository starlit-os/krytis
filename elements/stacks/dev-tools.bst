kind: stack

# Self-build tooling — BST and its runtime requirements.
# Wired into the image so Krytis can build itself from within a running system.
depends:
  # ── Task runner ────────────────────────────────────────────────────────
  - core/mise.bst

  # ── BST sandbox & fetch requirements ───────────────────────────────────
  - freedesktop-sdk.bst:components/bubblewrap.bst
  - freedesktop-sdk.bst:components/fuse-overlayfs.bst
  - freedesktop-sdk.bst:components/lzip.bst
  - freedesktop-sdk.bst:components/patch.bst
  # ostree-minimal omitted: core/bootc.bst already brings in the full
  # freedesktop-sdk.bst:components/ostree.bst, which is a superset; adding
  # ostree-minimal causes non-whitelisted overlaps at oci/krytis/runtime.bst.

  # ── ISO build (mise run build-iso → scripts/iso-sd-boot.sh) ────────────
  # Host-side tools for squashfs assembly and the systemd-boot ESP image.
  # podman + skopeo are already pulled by stacks/bootc.bst — listing them
  # here would trip the `overlaps` fatal-warning. buildah and xorriso have
  # no freedesktop-sdk component; those steps run through a podman build-
  # tools container instead (see docs/skills/mise.md § ISO build task).
  - freedesktop-sdk.bst:components/squashfs-tools.bst
  - freedesktop-sdk.bst:components/mtools.bst
  - freedesktop-sdk.bst:components/dosfstools.bst
  - freedesktop-sdk.bst:components/rsync.bst

  # ── VM boot testing (mise run boot-vm / boot-test / generate-ovmf-vars) ─
  # Headless native QEMU + secure-boot-capable OVMF + virt-fw-vars for
  # #375's automated boot pass/fail and secure boot enrollment testing.
  # See docs/skills/secure-boot.md and elements/dev/qemu.bst's header for
  # why this isn't gnome-build-meta's GTK-enabled qemu recipe.
  - dev/qemu.bst
  - dev/ovmf.bst
  - dev/swtpm.bst
  - dev/virt-firmware.bst

  # ── Local native builds (#1833) ────────────────────────────────────────
  # pkgconf, as pkg-config: `*-sys` crates (libdbus-sys) and Meson/CMake
  # probes look headers and libraries up through it. Only its runtime split
  # (the binaries and libpkgconf.so.8) ships; runtime.bst drops its devel.
  # The headers it finds come in through oci/krytis/filesystem.bst: gcc's
  # closure and dev/libdbus-devel.bst. See docs/skills/bst.md § Shipping one
  # element's devel split.
  - freedesktop-sdk.bst:components/pkg-config.bst
