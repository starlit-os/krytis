kind: filter

# systemd-libs' devel split for local native builds on the host (#1833): the
# sd-* headers under /usr/include/systemd, libudev.h, libsystemd.pc,
# libudev.pc and the libsystemd.so and libudev.so linker symlinks (23 files).
#
# It is here because fdsdk builds dbus with systemd support, so dbus-1.pc
# (dev/libdbus-devel.bst) carries `Requires.private: libsystemd >= 209`.
# pkgconf checks every Requires.private package exists, even for --cflags and
# --libs without --static, and fails with "Package 'libsystemd', required by
# 'dbus-1', not found". libdbus-sys calls the pkg-config crate exactly that
# way. Shipping the whole split rather than libsystemd.pc alone means the .pc
# files the image advertises are usable: `pkg-config --exists libsystemd`
# succeeding implies a libsystemd consumer (libsystemd-sys, a Meson probe)
# compiles and links too. Neither .pc file has a Requires, so the chain ends
# here.
#
# Same pattern as dev/libdbus-devel.bst: only the devel domain, no
# runtime-depends (the runtime libraries already come from the stack), shipped
# through oci/krytis/filesystem.bst. The source is the junction element
# (gnome-build-meta's core-deps/systemd-libs.bst, through freedesktop-sdk.bst's
# override), so it follows the pin and needs no updater. See
# docs/skills/bst.md § Shipping one element's devel split.

build-depends:
- freedesktop-sdk.bst:components/systemd-libs.bst

config:
  include:
  - devel
  # systemd's devel rule `/usr/lib/**/include/**` also matches 81 debug-source
  # headers under /usr/lib/debug/source (1.4 MB). filesystem.bst's compose
  # excludes debug as well, but dropping them here keeps the artifact to the
  # 23 devel files.
  exclude:
  - debug
  include-orphans: false
