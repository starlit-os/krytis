# Fedora's Microsoft-signed shim and MokManager: the first stage of the
# Secure Boot chain shim → Krytis-signed systemd-boot → sealed UKI (#1822).
#
# This shim is signed by the Microsoft UEFI CA 2011 and the Microsoft UEFI CA
# 2023, so it boots on firmware that trusts either of those in db. Factory
# firmware may carry OEM anchors as well, and some machines (Secured-core PCs)
# ship with the Microsoft third-party UEFI CA disabled; there shim won't start
# until it's enabled. Shim then trusts certificates the user enrolls as a MOK,
# which is how the Krytis db key becomes trusted without firmware Setup Mode. Shim launches grubx64.efi (and mmx64.efi) from its own directory, so
# krytis-secure-boot installs our signed systemd-boot under that name.
#
# Ported from projectbluefin/dakota elements/bluefin/fedora-shim.bst at
# 6c253ed7512c6371065354d888ecc1c98b92b792 (same RPM and checksum). The
# binaries are installed exactly as Fedora signed them: any change, including
# strip, breaks the Microsoft signature.
#
# Pin only builds Bodhi has pushed to a Fedora release
# (https://bodhi.fedoraproject.org/updates/?packages=shim). Koji garbage-collects
# untagged builds, and a pinned build that disappears leaves the build unable to
# fetch the source.
#
# Update path: PINNED in mise/tasks/update-path-check. No tarball-update provider
# fits Koji, and a shim bump is a Secure Boot change that needs its SBAT checked
# by hand. The tracking issue named there is where new shim releases and SBAT
# revocations are watched (docs/skills/secure-boot.md § SBAT and shim updates).
kind: manual

build-depends:
# bsdtar reads the RPM (cpio payload, zstd-compressed on current Fedora). It
# links libbz2 and liblzma at runtime too, and fails to start without them.
- freedesktop-sdk.bst:components/libarchive.bst
- freedesktop-sdk.bst:components/bzip2.bst
- freedesktop-sdk.bst:components/xz.bst
- freedesktop-sdk.bst:components/zstd.bst
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    bsdtar -xf shim-x64-16.1-7.x86_64.rpm
    for f in shimx64.efi mmx64.efi; do
      install -Dm644 "usr/lib/efi/shim/16.1-7/EFI/fedora/$f" \
        "%{install-root}%{indep-libdir}/krytis/secure-boot/$f"
    done
  - "%{install-extra}"

sources:
- kind: remote
  url: fedora_koji:shim/16.1/7/x86_64/shim-x64-16.1-7.x86_64.rpm
  ref: 0a119f3488e5da27ca55c1864ee8e131afa5ecf27689385ba09b805eb00dd608
# The binary RPM has no license payload. Update this with the shim version.
- kind: remote
  url: github_raw:rhboot/shim/16.1/COPYRIGHT
  ref: 15edf527919ddcb2f514ab9d16ad07ef219e4bb490e0b79560be510f0c159cc2
