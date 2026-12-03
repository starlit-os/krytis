# krytis-secure-boot and the boot-time unit that keeps the shim + MOK boot chain
# on the ESP (#1822, part 2; plan "shim-mok-2-esp-chain" in #1847).
#
# The chain is Fedora's shim (core/fedora-shim.bst) -> Krytis-signed
# systemd-boot installed as grubx64.efi -> sealed UKI, in A/B slots under
# \EFI\krytis\ plus the removable fallback \EFI\BOOT\. The script's header says
# how a slot switch keeps a bootable chain at every step. Fixture tests:
# mise run secure-boot-chain-test; firmware tests: mise run shim-boot-test.
kind: manual

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/python3.bst
- core/efibootmgr.bst
# sbverify checks the loader and the UKI; openssl turns the DER cert into PEM for it.
- freedesktop-sdk.bst:components/sbsigntools-maybe.bst
- freedesktop-sdk.bst:components/openssl.bst
- core/fedora-shim.bst
- config/secure-boot-cert.bst
- gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/mokutil.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - install -Dm755 krytis-secure-boot "%{install-root}%{libexecdir}/krytis-secure-boot"
  - install -d "%{install-root}%{bindir}"
  - ln -s ../libexec/krytis-secure-boot "%{install-root}%{bindir}/krytis-secure-boot"
  - install -Dm644 krytis-secure-boot-update.service "%{install-root}%{indep-libdir}/systemd/system/krytis-secure-boot-update.service"
  - install -Dm644 80-krytis-secure-boot.preset "%{install-root}%{indep-libdir}/systemd/system-preset/80-krytis-secure-boot.preset"

sources:
- kind: local
  path: files/secure-boot-chain
