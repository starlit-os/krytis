# Everything files/live-iso/build.py runs. `mise run build-live-iso` opens it
# as a `bst shell` sandbox to build the seed-and-migrate live ISO from the
# published, already signed :sealed image (docs/skills/live-iso.md).
#
# Ported from projectbluefin/dakota elements/iso/tools.bst at 3ca251c
# (#1940). Krytis differences:
# - No iso/live.bst. Dakota can also build the ISO entirely inside
#   BuildStream from oci/bluefin.bst; Krytis builds it only from the
#   published image, because the sealed image is signed at publish with
#   keys BuildStream never sees (owner decision on #1940, 2026-12-06).
# - btrfs-progs is the image's (elements/overrides/btrfs-progs.bst, 7.1),
#   not Dakota's iso/btrfs-progs.bst (7.3 plus a --shrink patch). #1944
#   packages 7.3; until then check-seed.py only warns about unused space
#   (SEED_UNUSED_WARN_ONLY, set by the task).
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
  - freedesktop-sdk.bst:components/util-linux.bst
  - gnome-build-meta.bst:core-deps/dconf.bst
  - core/bootc.bst
  - iso/live-tools.bst
  - iso/installer.bst
