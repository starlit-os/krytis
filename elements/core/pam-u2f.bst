kind: autotools

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-autotools.bst
- freedesktop-sdk.bst:components/libfido2.bst
- freedesktop-sdk.bst:components/linux-pam.bst
- freedesktop-sdk.bst:components/openssl.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
# Linked at runtime (libfido2.so.1, libpam.so.0, libcrypto.so.3), so `depends`
# as well as `build-depends` (#573).
- freedesktop-sdk.bst:components/libfido2.bst
- freedesktop-sdk.bst:components/linux-pam.bst
- freedesktop-sdk.bst:components/openssl.bst
# Not linked by pam_u2f: covers fdsdk's libfido2.bst, whose libfido2.so.1
# (≥1.10) links libudev.so.1 but whose runtime deps don't name systemd-libs.
- freedesktop-sdk.bst:components/systemd-libs.bst

variables:
  conf-local: --with-pam-dir=%{libdir}/security --disable-man

sources:
- kind: git_repo
  url: github:Yubico/pam-u2f.git
  track: pam_u2f-*
  exclude:
  - '*rc*'
  - '*alpha*'
  - '*beta*'
  ref: pam_u2f-1.4.0-0-g1d85db26b590c191a508d06eddc86fbff6b5009e
