kind: filter

# libdbus's devel split for local native builds on the host (#1833): the
# headers under /usr/include/dbus-1.0, dbus-arch-deps.h under
# %{libdir}/dbus-1.0/include, dbus-1.pc and the libdbus-1.so linker symlink.
# Rust's libdbus-sys (keyring -> dbus-secret-service -> dbus) finds them through
# pkg-config; stacks/dev-tools.bst ships pkgconf for that.
#
# oci/krytis/runtime.bst excludes the devel domain for every element at once, so
# this filter ships through oci/krytis/filesystem.bst instead, the same way
# freedesktop-sdk's gcc.bst does. It keeps only libdbus's devel domain and has no
# runtime-depends: the runtime library already comes from the stack, and a
# runtime dependency here would also stage the devel split of libdbus's whole
# closure. The source is the junction element, so it follows the
# freedesktop-sdk pin and needs no updater. See docs/skills/bst.md § Shipping
# one element's devel split.

build-depends:
- freedesktop-sdk.bst:components/libdbus.bst

config:
  include:
  - devel
  include-orphans: false
