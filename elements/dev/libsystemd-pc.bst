kind: manual

# Ships /usr/lib/x86_64-linux-gnu/pkgconfig/libsystemd.pc, and nothing else
# from systemd's devel split, so `pkg-config --libs --cflags dbus-1` resolves
# (#1833).
#
# fdsdk builds dbus with systemd support, so dbus-1.pc (dev/libdbus-devel.bst)
# carries `Requires.private: libsystemd >= 209`. pkgconf checks every
# Requires.private package exists, even for --cflags and --libs without
# --static, and fails with "Package 'libsystemd', required by 'dbus-1', not
# found". libdbus-sys calls the pkg-config crate exactly that way.
# libsystemd.pc has no Requires of its own, so this one file ends the chain.
#
# The file is copied from the systemd-libs artifact (gnome-build-meta's
# core-deps/systemd-libs.bst, through freedesktop-sdk.bst's override), not
# written by hand, so it follows the junction pin.
#
# Shipping all of systemd-libs' devel split instead (19 headers, the
# libsystemd.so and libudev.so linker symlinks, libudev.pc) would be wider
# than the approved exception. Without it, the shipped libsystemd.pc names
# -lsystemd and /usr/include/systemd, which the image doesn't have. A
# libsystemd consumer such as libsystemd-sys still fails, now at compile or
# link time instead of at pkg-config. See docs/skills/bst.md
# § Shipping one element's devel split.

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/systemd-libs.bst

variables:
  strip-binaries: ''

config:
  install-commands:
  - |
    pc="%{libdir}/pkgconfig/libsystemd.pc"
    # Fail once libsystemd.pc grows a Requires: this element would then have
    # to ship more than one file, and that needs a new decision.
    if grep -q '^Requires' "$pc"; then
      echo "libsystemd.pc now has Requires; revisit dev/libsystemd-pc.bst" >&2
      exit 1
    fi
    install -Dm644 "$pc" "%{install-root}$pc"
