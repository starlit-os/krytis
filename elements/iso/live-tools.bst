# The ISO build script and its helpers (files/live-iso/). iso/tools.bst
# carries them, so `mise run build-live-iso` runs the copy that was built.
#
# Ported from projectbluefin/dakota elements/iso/live-tools.bst at 3ca251c
# (#1940). Update path: local source only, nothing to track.
kind: import

sources:
  - kind: local
    path: files/live-iso

config:
  target: "%{libexecdir}/dakota-live-iso"
