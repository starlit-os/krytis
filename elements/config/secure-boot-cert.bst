# The public half of the Krytis Secure Boot db key, as DER, for the shim + MOK
# chain (#1822): MokManager's "Enroll key from disk", `mokutil --import`, and
# krytis-secure-boot status all read it from here.
#
# It's public, so committing it changes no trust (owner decision, 2026-12-02).
# What keeps it honest is the sealed stage in Containerfile: it refuses to seal
# unless this file is byte-identical to the certificate the image is signed with.
# After a key rotation (#447), regenerate it with
#   openssl x509 -in files/boot-keys/db.crt -outform DER -out files/secure-boot/krytis-db.cer
# and the seal tells you if you forgot.
kind: manual

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - install -Dm644 krytis-db.cer "%{install-root}%{indep-libdir}/krytis/secure-boot/krytis-db.cer"
  - |
    if test -f tpm2-pcr-public.pem; then
      install -Dm644 tpm2-pcr-public.pem "%{install-root}%{indep-libdir}/krytis/secure-boot/tpm2-pcr-public.pem"
    fi
  # The public Krytis KEK, so krytis-secure-boot status can tell full enrollment
  # (Krytis KEK in firmware: dbx-append works) from a machine that only trusts
  # the db key. Checked against the signing KEK at seal, like the db one.
  - install -Dm644 krytis-kek.cer "%{install-root}%{indep-libdir}/krytis/secure-boot/krytis-kek.cer"
  # Microsoft's two KEK certificates (mise run fetch-microsoft-certs), matched
  # against firmware KEK to say whether Microsoft-signed dbx updates (fwupd/LVFS)
  # can apply. Never enrolled.
  - |
    for cert in microsoft-kek/*.der; do
      install -Dm644 "$cert" "%{install-root}%{indep-libdir}/krytis/secure-boot/microsoft-kek/$(basename "$cert")"
    done

sources:
- kind: local
  path: files/secure-boot
- kind: local
  path: files/microsoft-kek-certs
  directory: microsoft-kek
