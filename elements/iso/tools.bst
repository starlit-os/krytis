# Everything files/live-iso/build.py runs. `mise run build-live-iso` opens it
# as a `bst shell` sandbox to build the seed-and-migrate live ISO from the
# published, already signed :sealed image (docs/skills/live-iso.md).
#
# Ported from projectbluefin/dakota elements/iso/tools.bst (#1940),
# in sync with the commit in files/live-iso/UPSTREAM. Krytis differences:
# - No iso/live.bst. Dakota can also build the ISO entirely inside
#   BuildStream from oci/bluefin.bst; Krytis builds it only from the
#   published image, because the sealed image is signed at publish with
#   keys BuildStream never sees (owner decision on #1940, 2026-12-06).
# - btrfs-progs is the image's (elements/overrides/btrfs-progs.bst), which
#   carries Dakota's --shrink patch, instead of a separate iso/btrfs-progs.bst
#   (#1944).
# - core/bootc.bst for bootc's cfs, and runtime-gnu for the shell.
kind: stack

depends:
  - freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
  - freedesktop-sdk.bst:components/python3.bst
  - freedesktop-sdk.bst:components/glib.bst
  - freedesktop-sdk.bst:components/systemd.bst
  - freedesktop-sdk.bst:components/btrfs-progs.bst
  - freedesktop-sdk.bst:components/dosfstools.bst
  - freedesktop-sdk.bst:components/mtools.bst
  # sbverify: build.py checks the signed live UKI's signature (#1943).
  - freedesktop-sdk.bst:components/sbsigntools-maybe.bst
  # ukify and the EFI stub: mise run seal-seed-live-uki and seal-live-uki assemble
  # and sign the live UKIs here, never with the payload image's own tools
  # (#1943, #1998).
  - freedesktop-sdk.bst:components/systemd-ukify.bst
  - freedesktop-sdk.bst:components/util-linux.bst
  - gnome-build-meta.bst:core-deps/dconf.bst
  - core/bootc.bst
  - iso/live-tools.bst
  - iso/installer.bst
