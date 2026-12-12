kind: manual

# Build-time tool for oci/krytis/image.bst, never part of the image: it is
# staged at / beside the tools, not into /layer. See
# files/oci-metadata/oci-metadata-dump.py and #2078: it records the modes,
# owners and xattrs (setuid bits, /etc/shadow's 0400, newuidmap's file
# capability) that the BuildStream CAS cannot store, so load-image can put them
# back when it assembles the OCI layer.

sources:
- kind: local
  path: files/oci-metadata

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

depends:
- freedesktop-sdk.bst:components/python3.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - install -Dm755 oci-metadata-dump.py "%{install-root}%{libexecdir}/krytis/oci-metadata-dump"
  - '%{install-extra}'
