kind: autotools

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-autotools.bst

depends:
- dev/libtpms.bst
- freedesktop-sdk.bst:components/gnutls.bst
- freedesktop-sdk.bst:components/json-glib.bst
- freedesktop-sdk.bst:components/libseccomp.bst
- freedesktop-sdk.bst:components/libtasn1.bst
- freedesktop-sdk.bst:components/tpm2-tss.bst

variables:
  # QEMU connects over a Unix socket. Only the upstream tests need expect and socat.
  conf-local: --enable-hardening --without-cuse --disable-tests

sources:
- kind: git_repo
  url: github:stefanberger/swtpm.git
  track: 'v*'
  ref: v0.10.2-0-g32b5a0575991a73398de9749d63cafd847008af2
