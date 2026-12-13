# `mise run seal-uki` passes the input's image ID, so a load over the tag
# mid-seal can't change what gets sealed (#1582). The default is what
# `mise run lint` and a hand-run build use.
ARG BASE_IMAGE=localhost/krytis-input:latest
FROM ${BASE_IMAGE} AS base

# systemd's clock epoch on the real root (#1595). After switch-root, PID 1
# resets the clock to the newest of its 2011 built-in TIME_EPOCH and the mtime
# of /usr/lib/clock-epoch whenever the RTC is more than 15 years past it. Only
# the mtime counts. BuildStream stages every file at 2011, so
# elements/core/initramfs.bst ships the file holding its epoch as text, and the
# mtime is set here. The initrd has its own copy, set in that element. boot-test
# fails if the clock is still reset. composefs keeps per-file mtimes, so this
# survives `bootc install`.
RUN e=$(cat /usr/lib/clock-epoch) && \
    case "$e" in ''|*[!0-9]*) echo "FATAL: /usr/lib/clock-epoch holds '$e', want epoch seconds (#1595)" >&2; exit 1 ;; esac && \
    touch -m -d "@$e" /usr/lib/clock-epoch && \
    [ "$(stat -c %Y /usr/lib/clock-epoch)" = "$e" ] && \
    echo "==> real-root clock epoch is $e"

RUN bootc container lint

# Uncomment to set a temporary root password for VM login during debugging.
# Remove before shipping — not for production use.
# RUN echo 'root:krytis' | chpasswd

# Conditional secure boot sealing — gated by build arg.
# mise build (unsigned) skips this; mise run seal-uki enables it.
#
# Stage 2 (sealed): prepare the FINAL rootfs contents — sign systemd-boot —
# BEFORE the composefs digest is computed (see Containerfile.seal-uki, which
# picks up from this stage as a squashed, standalone image). `bootc install
# to-disk` recomputes the digest over whatever image it installs and
# verifies it against the composefs= parameter baked into the UKI; if the
# rootfs mutates between ukify and the final image, the digests differ and
# install fails with "The UKI has the wrong composefs= parameter". This is
# the LAST stage in this file on purpose — see docs/skills/secure-boot.md
# § `bootc container ukify` must run in a throwaway stage, never the final
# image for why UKI generation moved to a separate Containerfile entirely.
FROM base AS sealed
ARG SEAL_SECURE_BOOT=false
ARG SEAL_EPOCH=
ARG SEAL_INPUTS=

# Public Microsoft UEFI CA certs (files/microsoft-uefi-certs/, committed) —
# bundled into db.auth below so third-party EFI binaries keep working.
COPY files/microsoft-uefi-certs/ /tmp/microsoft-uefi-certs/

# PK/KEK secrets are needed by the .auth enrollment-file generation below, not by
# sbsign. The bind of `base` at /target that used to be here went away with the
# inline `bootc container ukify` — that now runs in Containerfile.seal-uki.
# The two halves of .auth generation deliberately use DIFFERENT toolkits, because
# each upstream gets one of them wrong (#438):
#
#   signature LISTS -> sbsigntools `sbsiglist`.  efitools'
#     `cert-to-efi-sig-list` takes PEM, and given the DER produced below it
#     writes a well-formed but EMPTY list and exits 0. Every .auth krytis shipped
#     before #438 enrolled an allow-list containing no certificates, so a machine
#     that enrolled them turned Secure Boot on and then refused krytis's own
#     correctly signed loader. Keep every input DER; do not "simplify" by
#     dropping the openssl conversions below.
#
#   SIGNATURES -> efitools `sign-efi-sig-list`.  This half was never broken.
#     sbsigntools' `sbvarsign` writes the EFI_TIME month straight from a 0-based
#     `tm_mon`, so an August build is stamped July and a January build would be
#     stamped month 0 — not a valid EFI_TIME, and UEFI compares these timestamps
#     for authenticated-variable rollback protection. Verified against the wall
#     clock: sbvarsign 2026-07-02, sign-efi-sig-list 2026-08-02.
#     No `-g`: despite its help text it sets the variable's *vendor* GUID, not
#     the owner, and for PK/KEK/db/dbx the variable name overrides it anyway
#     (#1242). Owner GUIDs are set by `sbsiglist --owner`.
#
# The .auth files are reproducible (#1582): the same commit and keys give
# byte-identical files. Two inputs used to change on every seal:
#
#   EFI_TIME -> `-t` takes SEAL_EPOCH, which `seal-uki` resolves as the larger of
#     the commit time and files/secure-boot/efi-time-floor (mise/lib/seal-inputs.sh).
#     Commit time makes the build reproducible. It is also ordered: `main` takes
#     only GitHub merge commits, so HEAD's committer time is GitHub's clock at
#     merge and doesn't go backwards. Firmware accepts any correctly signed full
#     write whose time is later than the stored one, so a replayed older db.auth
#     or dbx.auth must never carry a later time than a newer one. The floor covers
#     the transition from the wall-clock times of images published before #1582,
#     which are later than their commit times. docs/skills/secure-boot.md has the
#     full argument.
#
#   Owner GUID -> files/secure-boot/owner-guid, bind-mounted at /run/owner-guid.
#     The random GUID changed every PK/KEK/db .auth, and dbx-check,
#     fetch-microsoft-dbx and parse-efi-auth.py all skip owner GUIDs by default,
#     so nothing relied on it. dbx.auth signs dbx.esl as it is and keeps
#     Microsoft's own owner GUIDs.
#
# `assert_esl` is the build-time gate for the empty-list failure: one X509 entry
# is 28 + 16 + len(DER) bytes, so the SignatureSize field at offset 24 is 16 for
# an empty list and 16 + len(DER) for a real one. It fails the build instead of
# the boot. `mise run enroll-test` is the runtime gate.
#
# The first check refuses a db key that is not the private key for db_crt
# (#1327). `mise run seal-uki` checks all three pairs before building; this
# repeats it for db so a hand-run `podman build --secret …` fails here too,
# instead of signing binaries that only fail at boot under enforcement.
#
# Signed with systemd-sbsign, not sbsign, so the build is reproducible (#1329).
# An Authenticode signature carries a signing time. sbsign always stamps the
# current time; systemd-sbsign takes it from SOURCE_DATE_EPOCH. We set that to
# db_crt's notBefore, so sealing the same commit with the same keys gives a
# byte-identical systemd-bootx64.efi. Not BuildStream's 2011 epoch: the kernel's
# PKCS#7 verifier rejects a signing time outside the certificate's validity, so
# a time inside it is the safe choice. Python's ssl.cert_time_to_seconds parses
# openssl's date format; the image's date is uutils, whose -d parsing of that
# format is not something to rely on. sbverify then checks the result.
#
# No `#` comments inside the RUN below — the Dockerfile parser joins
# `\`-continued lines, so a comment would swallow the command after it.
RUN --mount=type=secret,id=db_key --mount=type=secret,id=db_crt \
    --mount=type=secret,id=kek_key --mount=type=secret,id=kek_crt \
    --mount=type=secret,id=pk_key --mount=type=secret,id=pk_crt \
    --mount=type=bind,source=scripts/sbat-check.py,target=/run/sbat-check.py \
    --mount=type=bind,source=files/secure-boot/owner-guid,target=/run/owner-guid \
    if [ "$SEAL_SECURE_BOOT" = "true" ]; then \
        set -ex && \
        : "$SEAL_INPUTS" && \
        printf '%s' "$SEAL_EPOCH" | grep -Eq '^[1-9][0-9]*$' || \
            { echo "FATAL: SEAL_EPOCH='$SEAL_EPOCH' is not a positive epoch; run mise run seal-uki (#1582)" >&2; exit 1; } && \
        [ "$(openssl pkey -in /run/secrets/db_key -pubout)" = "$(openssl x509 -in /run/secrets/db_crt -pubkey -noout)" ] || \
            { echo "FATAL: db_key does not match db_crt" >&2; exit 1; } && \
        openssl x509 -in /run/secrets/db_crt -outform DER -out /tmp/db-check.der && \
        { cmp /usr/lib/krytis/secure-boot/krytis-db.cer /tmp/db-check.der || { \
            echo "FATAL: /usr/lib/krytis/secure-boot/krytis-db.cer (files/secure-boot/krytis-db.cer) is not" >&2; \
            echo "       the certificate this image is signed with. MokManager would enroll a key that" >&2; \
            echo "       verifies nothing. Regenerate it from files/boot-keys/db.crt (#1822)." >&2; \
            exit 1; }; } && \
        rm -f /tmp/db-check.der && \
        openssl x509 -in /run/secrets/kek_crt -outform DER -out /tmp/kek-check.der && \
        { cmp /usr/lib/krytis/secure-boot/krytis-kek.cer /tmp/kek-check.der || { \
            echo "FATAL: /usr/lib/krytis/secure-boot/krytis-kek.cer (files/secure-boot/krytis-kek.cer) is not" >&2; \
            echo "       the KEK this image's keys are enrolled with. krytis-secure-boot status would" >&2; \
            echo "       misreport full enrollment. Regenerate it from files/boot-keys/KEK.crt (#1822)." >&2; \
            exit 1; }; } && \
        rm -f /tmp/kek-check.der && \
        mkdir -p /var/tmp /usr/lib/bootc/install/secureboot-keys/auto && \
        SOURCE_DATE_EPOCH=$(python3 -c 'import ssl, sys; print(int(ssl.cert_time_to_seconds(sys.argv[1])))' \
            "$(openssl x509 -in /run/secrets/db_crt -noout -startdate | cut -d= -f2)") && \
        export SOURCE_DATE_EPOCH && \
        /usr/lib/systemd/systemd-sbsign sign \
            --private-key /run/secrets/db_key --certificate /run/secrets/db_crt \
            --output /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed \
            /usr/lib/systemd/boot/efi/systemd-bootx64.efi && \
        sbverify --cert /run/secrets/db_crt /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed && \
        python3 /run/sbat-check.py /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed systemd-boot && \
        mv /usr/lib/systemd/boot/efi/systemd-bootx64.efi.signed \
            /usr/lib/systemd/boot/efi/systemd-bootx64.efi && \
        GUID=$(cat /run/owner-guid) && \
        EFI_TS=$(python3 -c 'import sys, time; print(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(int(sys.argv[1]))))' "$SEAL_EPOCH") && \
        openssl x509 -in /run/secrets/pk_crt -outform DER -out /tmp/PK.der && \
        openssl x509 -in /run/secrets/kek_crt -outform DER -out /tmp/KEK.der && \
        openssl x509 -in /run/secrets/db_crt -outform DER -out /tmp/db.der && \
        assert_esl() { \
            sz=$(od -An -tu4 -j24 -N4 "$1" | tr -d ' ') && \
            [ "$sz" -gt 16 ] || { \
                echo "FATAL: $1 has SignatureSize=$sz — the signature list carries no certificate." >&2; \
                echo "       Enrolling it would turn Secure Boot on with an empty allow-list and" >&2; \
                echo "       the firmware would then refuse our own signed loader. See #438." >&2; \
                exit 1; \
            }; \
        }; \
        sbsiglist --owner "$GUID" --type x509 --output /tmp/PK.esl /tmp/PK.der && \
        sbsiglist --owner "$GUID" --type x509 --output /tmp/KEK.esl /tmp/KEK.der && \
        sbsiglist --owner "$GUID" --type x509 --output /tmp/db.esl /tmp/db.der && \
        assert_esl /tmp/PK.esl && assert_esl /tmp/KEK.esl && assert_esl /tmp/db.esl && \
        for ms in /tmp/microsoft-uefi-certs/*.der; do \
            sbsiglist --owner "$GUID" --type x509 --output /tmp/ms-entry.esl "$ms" && \
            assert_esl /tmp/ms-entry.esl && \
            cat /tmp/ms-entry.esl >> /tmp/db.esl && \
            rm /tmp/ms-entry.esl ; \
        done && \
        sign-efi-sig-list -t "$EFI_TS" -k /run/secrets/pk_key -c /run/secrets/pk_crt \
            PK /tmp/PK.esl /usr/lib/bootc/install/secureboot-keys/auto/PK.auth && \
        sign-efi-sig-list -t "$EFI_TS" -k /run/secrets/pk_key -c /run/secrets/pk_crt \
            KEK /tmp/KEK.esl /usr/lib/bootc/install/secureboot-keys/auto/KEK.auth && \
        sign-efi-sig-list -t "$EFI_TS" -k /run/secrets/kek_key -c /run/secrets/kek_crt \
            db /tmp/db.esl /usr/lib/bootc/install/secureboot-keys/auto/db.auth && \
        assert_esl /tmp/microsoft-uefi-certs/dbx.esl && \
        sign-efi-sig-list -t "$EFI_TS" -k /run/secrets/kek_key -c /run/secrets/kek_crt \
            dbx /tmp/microsoft-uefi-certs/dbx.esl \
            /usr/lib/bootc/install/secureboot-keys/auto/dbx.auth && \
        rm -f /tmp/PK.der /tmp/KEK.der /tmp/db.der /tmp/PK.esl /tmp/KEK.esl /tmp/db.esl \
    ; fi
