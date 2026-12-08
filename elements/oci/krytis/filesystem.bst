kind: compose

build-depends:
  - oci/krytis/manifest.bst
  - oci/krytis/runtime.bst
  - freedesktop-sdk.bst:components/gcc.bst
  # libdbus's devel split only, for local builds of libdbus-sys (#1833). The
  # compose keeps devel, which runtime.bst excludes; docs/skills/bst.md
  # § Shipping one element's devel split.
  - dev/libdbus-devel.bst
  # libsystemd.pc alone: dbus-1.pc's Requires.private names it, and pkgconf
  # fails dbus-1 without it (#1833).
  - dev/libsystemd-pc.bst

config:
  exclude:
    - debug
    - extra
    - static-blocklist
