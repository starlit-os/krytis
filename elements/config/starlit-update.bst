# starlit-update: silently updates bootc, system Flatpak apps, firmware,
# mise-managed tools and user Flatpak apps in the background on daily
# timers (the last two from the user unit, #1909). After each Flatpak
# update the same unit removes runtimes and extensions no installed ref
# uses any more (#1910). Pinned runtimes are kept; see docs/skills/bst.md
# § Flatpak Pre-install Service Pattern. Anything that
# needs a reboot to take effect (bootc, some fwupd firmware) applies on the
# user's next natural reboot — no auto-reboot logic here. Closes #173.
#
# bootc-upgrade.sh stages at most one update per reboot: re-staging over a
# pending update trips bootc-dev/bootc#2422 and the reboot keeps the old
# image. See docs/skills/bootc-vm.md § A second staged update breaks bootc
# until the orphan is removed.
#
# Gated on ConditionACPower= (native) plus a busctl check-conditions.sh
# script for power-profile and metered-network state. NetworkManager
# (stacks/base-system.bst), UPower and power-profiles-daemon
# (stacks/desktop.bst) are declared in the stacks (#1890).
kind: manual

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'

  install-commands:
  - |
    install -Dm755 check-conditions.sh \
      "%{install-root}/usr/libexec/starlit-update/check-conditions.sh"
    install -Dm755 bootc-upgrade.sh \
      "%{install-root}/usr/libexec/starlit-update/bootc-upgrade.sh"

    install -Dm644 starlit-update.service \
      "%{install-root}%{indep-libdir}/systemd/system/starlit-update.service"
    install -Dm644 starlit-update.timer \
      "%{install-root}%{indep-libdir}/systemd/system/starlit-update.timer"
    install -Dm644 starlit-update-user.service \
      "%{install-root}%{indep-libdir}/systemd/user/starlit-update-user.service"
    install -Dm644 starlit-update-user.timer \
      "%{install-root}%{indep-libdir}/systemd/user/starlit-update-user.timer"

    install -Dm644 /dev/null \
      "%{install-root}%{indep-libdir}/systemd/system-preset/71-krytis-starlit-update.preset"
    cat > "%{install-root}%{indep-libdir}/systemd/system-preset/71-krytis-starlit-update.preset" <<'EOF'
    enable starlit-update.timer
    EOF

    install -Dm644 /dev/null \
      "%{install-root}%{indep-libdir}/systemd/user-preset/71-krytis-starlit-update.preset"
    cat > "%{install-root}%{indep-libdir}/systemd/user-preset/71-krytis-starlit-update.preset" <<'EOF'
    enable starlit-update-user.timer
    EOF

sources:
- kind: local
  path: files/starlit-update
