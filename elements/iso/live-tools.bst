# The ISO build script and its helpers (files/live-iso/). iso/tools.bst
# carries them, so `mise run build-live-iso` runs the copy that was built.
#
# Ported from projectbluefin/dakota elements/iso/live-tools.bst
# (#1940), in sync with the commit in files/live-iso/UPSTREAM. Update path: local
# source only; mise run live-iso-drift reports what changed there.
kind: import

sources:
  - kind: local
    path: files/live-iso

config:
  target: "%{libexecdir}/dakota-live-iso"
