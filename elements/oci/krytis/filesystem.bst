kind: compose

build-depends:
  - oci/krytis/manifest.bst
  - oci/krytis/runtime.bst
  - freedesktop-sdk.bst:components/gcc.bst
  # libdbus's devel split only, for local builds of libdbus-sys (#1833). The
  # compose keeps devel, which runtime.bst excludes; docs/skills/bst.md
  # § Shipping one element's devel split.
  - dev/libdbus-devel.bst
  # systemd-libs' devel split: dbus-1.pc's Requires.private names libsystemd,
  # and pkgconf fails dbus-1 without it (#1833).
  - dev/systemd-libs-devel.bst
  - dev/prompter-devel.bst

config:
  exclude:
    - debug
    - extra
    - static-blocklist
