kind: compose

build-depends:
  - oci/krytis/manifest.bst
  - oci/krytis/runtime.bst
  - freedesktop-sdk.bst:components/gcc.bst
  # libdbus's devel split only, for local builds of libdbus-sys (#1833). The
  # compose keeps devel, which runtime.bst excludes; docs/skills/bst.md
  # § Shipping one element's devel split.
  - dev/libdbus-devel.bst

config:
  exclude:
    - debug
    - extra
    - static-blocklist
