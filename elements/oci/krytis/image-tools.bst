kind: compose

# Integrate the build tools before image.bst stages the full rootfs at /layer.
# Keep init-scripts.bst separate. Its stack dependency changes with the image.
build-depends:
  - freedesktop-sdk.bst:components/fakecap.bst
  - freedesktop-sdk.bst:components/glib.bst
  - freedesktop-sdk.bst:components/fontconfig.bst
  - freedesktop-sdk.bst:vm/prepare-image.bst
  - oci/krytis/metadata-dump.bst

environment:
  LD_PRELOAD: /usr/libexec/fakecap/fakecap.so
  FAKECAP_DB: /fakecap

config:
  integrate: true
