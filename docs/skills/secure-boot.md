# Secure Boot Skills

## Signed UKI PCR changes do not affect FIDO2 or passphrase LUKS unlock

TPM PCR measurements (PCR 4 = boot manager, PCR 7 = secure boot policy, PCR 11 = UKI sections) are only consumed by **TPM-bound unseal operations**. These two independent unlock paths ignore them entirely:

- **FIDO2** — LUKS2-token-plugin path (`attach_luks2_by_fido2_via_plugin()`, see `docs/skills/fido2.md`): challenge-response with the security key. No TPM involvement at any point.
- **Passphrase** — plain KDF against the LUKS header. Cryptographically independent of PCR state.

## TPM root unlock (#368)

On a PCR-signed installation, run the following system tasks as your own user; each
elevates itself (`docs/skills/fido2.md` § System tasks elevate themselves). Keep a working
recovery passphrase. A TPM slot unlocks independently of a FIDO2 slot, even if both
are present. A combined two-factor slot is separate work (#1991).

**While the TPM policy holds, the TPM slot wins, even with the security key plugged
in.** `krytis-fido2-root-unlock.service` runs first, but its headless
`systemd-cryptsetup attach … fido2-device=auto,headless=yes` goes through the
libcryptsetup token plugins, and the initrd carries
`libcryptsetup-token-systemd-tpm2.so`. On adora (2026-12-17, image
`26.08.202612170646`, Secure Boot on, PIN-protected key plugged in) that first
attach unlocked root with no PIN prompt and no output. The unit finished in about
4 s, and `systemd-cryptsetup@root.service` was skipped on
`ConditionPathExists=!/dev/mapper/root`. The journal doesn't name the keyslot;
the missing "PIN querying disabled" line, which the previous FIDO2-only boot
logged, is the evidence. So with a valid TPM slot, FIDO2 is only asked after a
PCR 7 or PCR 11 mismatch, and the "FIDO2 first" ordering doesn't apply.

**Force a mismatch by turning Secure Boot off for one boot.** PCR 7 changes, and
turning it back on restores it without re-enrolling. Measured on adora the same day:

- Key plugged in: `TPM policy does not match current system state`, then the FIDO2
  PIN and touch unlock root (about 22 s into the boot).
- Key unplugged: the FIDO2 unit gives up with `No FIDO device detected`, then
  `systemd-cryptsetup@root.service` tries the TPM2 token a second time before the
  passphrase prompt. A failed TPM2 unseal costs about 7 s on that ThinkPad, so the
  prompt appears about 26 s into the boot.
- Secure Boot back on: the next boot unlocked through the TPM again.

A PCR 11 mismatch can't be forced the same way: every published UKI carries a
valid `.pcrsig` for its own PCR 11, and Secure Boot rejects an edited command line.

- `mise tpm:status` reads the active root mapping, PCRs and TPM token metadata.
- `mise tpm:enroll-luks` asks for the passphrase and replaces TPM slots during
  enrollment. It requires Secure Boot and the running UKI's signed policy. No TPM PIN
  is required. After a firmware, db, MOK or dbx change (including fwupd updates)
  changes PCR 7, boot with the passphrase and repeat enrollment. Do the same when
  rotating the PCR key. Keep the passphrase even after a successful reboot.
- `mise tpm:wipe-luks` checks the passphrase before removing all TPM slots.
  Neither operation selects a device by scanning for the first LUKS header.

Use `systemd-analyze condition --quiet ConditionSecurity=uefi-secureboot` for
the same check as the reseal service. Seeking past the EFI attributes with
`od -j4` can fail on efivarfs even when the variable is readable.

PCR 7 binds the Secure Boot state. Signed PCR 11 authorizes the deployment UKI at
`enter-initrd` only. Later phases and non-root volumes are outside this policy.
An update signed by the same PCR key can unlock without re-enrollment when PCR 7
is unchanged. **There is no rollback protection.** An older trusted UKI with a
valid signature under the enrolled key can also unlock. Never sign a live UKI
with this key. Both live sealing tasks reject a `.pcrsig`.

### Enabling release signing

The release pin is `files/secure-boot/tpm2-pcr-public.pem`. The publish job
uses `pull-keys` to read `PCR_KEY` from the **PCR Signing Key** note in the
Krytis vault and cleans up the private key with the UEFI keys. An unsigned
payload cannot enroll. Existing slots are unchanged.

`mise run provision-pcr-key` is for first provisioning only. It refuses an
existing pin, local key or vault note. It generates an RSA-3072 key on tmpfs,
creates the note over stdin and verifies the public half through fnox before
writing the pin. Proton Pass CLI 2.8.1 takes new field values in process
arguments, so use the note template as for cosign. If the note was created
but lookup failed, recover the public key from that note after fixing access.
Do not generate another pair. Use `mise run generate-pcr-key` only for local
test fixtures, in a separate checkout with disposable UEFI keys.

The verifier hashes the PKCS#1 DER public key for systemd’s `pkfp` field.
The default SubjectPublicKeyInfo encoding produces a different fingerprint.
Use RSA PKCS#1 v1.5 verification with SHA-256 over the decoded `pol` bytes.
The signed message is itself a digest, but using `Prehashed` here would skip
the hash performed by systemd-measure when signing.
The seal label includes the public pin. Phase two checks the key against the
image and only mounts the private key for the signing step.

Run `mise run pcr-policy-test` for a disposable signature and reproducibility
check. Run `mise run heavy-lock -- mise run live-iso-install-test --mode tpm`
with a sealed test ISO and swtpm to exercise a second unattended boot, a firmware
db change, recovery by passphrase, re-enrollment and another unattended boot.
Use disposable release and PCR keys for that image.

## Under a UKI, the LUKS regression risk is what got frozen at seal time, not PCRs

With a UKI the kernel cmdline **and the initrd** are frozen inside the signed PE — `bootc kargs` and post-install `kargs.d` edits have no effect. Both halves of FIDO2 LUKS unlock are therefore seal-time decisions:

- **Non-root volumes** ride the cmdline: `rd.luks.options=fido2-device=auto` (`files/bootc-config/30-fido2-luks.toml`) is resolved into `.cmdline` at seal time by `bootc container ukify`'s `get_kargs_in_root()`.
- **The root volume ignores that karg entirely.** `systemd-gpt-auto-generator` creates the root's unit and builds its own option string — measured on hardware with the karg present on `/proc/cmdline` and no FIDO2 attempt in the log (#250). Root unlock comes from `elements/config/fido2-root-unlock.bst`'s `krytis-fido2-root-unlock.service` + `50-krytis-fido2-root.conf`, which `elements/core/initramfs.bst` names in `install_items+=` so they reach the **initrd** — and the initrd is frozen in the same signed PE. See `docs/skills/fido2.md` § `gpt-auto-generator` owns the root's crypt options, and only ever adds TPM2.

So a sealed build that drops either one regresses silently to a passphrase prompt, and neither can be repaired on the installed system. Verify both on every sealed build:

```bash
ukify inspect /boot/EFI/Linux/krytis.efi    # or: objdump -s -j .cmdline <uki>
lsinitrd /boot/EFI/Linux/krytis.efi | grep -e libfido2 -e krytis-fido2-root-unlock
```

…then confirm on real hardware: enroll via `mise fido2:enroll-luks`, reboot, expect key-touch unlock with no passphrase prompt.

## Don't cargo-cult travier's `systemd-tpm2-*` masks or `ukify --measure`

travier's `fedora-atomic-desktops-sealed` `uki.sh` uses `ukify --measure` and masks `systemd-tpm2-setup-early.service`, `systemd-tpm2-setup.service`, `systemd-pcrphase.service`, `systemd-pcrproduct.service`. Both are workload-specific, not defaults:

- The stub measures the UKI. `ukify --measure` reports predicted values.
  Signing with `--pcr-private-key` embeds the policy signature. Specify
  `--phases=enter-initrd` explicitly to avoid signing later phases too.
- The masks work around specific hardware TPM hangs across a large Fedora Atomic fleet. Masking four units "just in case" — with no observed failures — is debt a future TPM feature has to unmask and debug.

**Escalation rule:** only mask if sealed-boot verification or real hardware shows a `systemd-tpm2-*`/`systemd-pcr*` unit failing or hanging (`systemctl --failed`, `journalctl -b -p err`). Then mask the unit that failed, not travier's whole list, and record the finding in the TPM-LUKS issue (#368).

## `systemd-pcrlock-make-policy.service` is masked: its NV index goes stale on the first firmware update (#1584)

The escalation rule above has fired once. systemd's preset enables `systemd-pcrlock-make-policy.service`, and it runs on every boot whose UKI systemd-stub measured (`ConditionSecurity=measured-uki`), which means any real machine with a TPM. Its first run allocates a TPM2 NV index and writes `/var/lib/systemd/pcrlock.json`. Each later run must satisfy the policy already in that NV index before it may rewrite it. The automatic access PIN doesn't help, because it is sealed under a policy bound to the same NV index (`man systemd-pcrlock`, `make-policy`). After a firmware update changes PCR 0, or a firmware setting changes PCR 1, the stored policy can never be satisfied again. The unit then fails on every boot with `Esys_PolicyOR() … ErrorCode (0x000001c4)` / `None of the alternative values for PCR 0 encoded in policy match the current TPM state`, and the system is `degraded`.

On adora that state dated from 2026-08-07 and failed every boot from 2026-08-19 until the mask. The signed PCR 11 policy does not depend on pcrlock. There are no `sysupdate.d` transfers, so `systemd-sysupdate-notify-pcrlock.socket` never asks for a recompute. `config/pcrlock-policy-mask.bst` masks only `make-policy`, from `/etc` like `config/networkd-mask.bst`, so bootc's `/etc` merge carries it to installed machines. The other `systemd-pcrlock-*.service` units only write `.pcrlock` files into `/var/lib/pcrlock.d` and succeed. `systemd-pcrphase*` and `systemd-tpm2-setup*` are untouched.

- **Existing machines keep the stale NV index and `pcrlock.json`.** They're harmless while nothing reads them. `systemd-pcrlock remove-policy`, run as root, deallocates the index and deletes the file. The man page doesn't say whether it works when the stored policy can no longer be satisfied. It does: on adora (2026-11-27) it printed `Removed NV index 0x19df8d0` and `Removed policy file '/var/lib/systemd/pcrlock.json'.` and exited 0.
- **No VM gate sees this unit.** `boot-test` has no TPM, so the condition is false and the unit is skipped. `tpm-boot-test` stops in the initrd, while `make-policy` runs after switch-root. A fresh swtpm also succeeds on the first run, because the failure needs a PCR 0/1 change after that run. Verify on hardware with `systemctl is-enabled systemd-pcrlock-make-policy.service` (expect `masked`) and `systemctl is-system-running`.
- **Hardware result (#1713, 2026-11-27):** adora, an existing install, on image `26.08.202611262004`. `make-policy` is `masked`, and `/etc/systemd/system/systemd-pcrlock-make-policy.service` links to `/dev/null`, so bootc's `/etc` merge carried the mask. The boot's journal has no entries for the unit. The six other `systemd-pcrlock-*.service` units are `active`/`success`, and `systemctl is-system-running` is `running` with no failed units. The first attempt, on image `26.08.202611251856`, was still `degraded`, from an unrelated failure: `systemd-sysupdate-reboot.service`, masked since #1794 (`docs/skills/bootc-vm.md` § A systemd unit that no preset rule matches is enabled). `remove-policy` then freed adora's stale NV index and its 2026-08-07 `pcrlock.json` (bullet above). There was no `/boot/efi/loader/credentials/` before or after, so no pcrlock credential on the ESP was left behind.
- **For #368:** a TPM-bound LUKS design that wants pcrlock must also cover firmware updates: re-run `make-policy` (or `lock-firmware-code`) *before* the reboot that changes PCR 0, or set a `--recovery-pin`. Otherwise it hits this failure and the volume won't unlock.

## `sbsign` ships as `sbsigntools-maybe.bst`, not `sbsigntools.bst`

Freedesktop SDK has no public `elements/components/sbsigntools.bst`. The real name is `sbsigntools-maybe.bst` — a `kind: stack` that conditionally depends on `components/_private/sbsigntools.bst` only when `target_arch` is in `["x86_64", "i686", "aarch64", "riscv64"]`. The `-maybe` suffix is a recurring freedesktop-sdk naming convention for arch-gated stacks over a `_private/` implementation element — grep `elements/components/*-maybe.bst` upstream before assuming a bare package name is the dependable path. krytis targets x86_64, so `sbsigntools-maybe.bst` resolves correctly.

## Sign with `systemd-sbsign` and a pinned `SOURCE_DATE_EPOCH`, not `sbsign` (#1329)

An Authenticode signature carries a signing time. sbsigntools' `sbsign` always stamps the
current time and has no option to change it, so sealing the same commit twice with the same
keys gave two different `systemd-bootx64.efi` files and two different UKIs. Nobody could
rebuild a published `:sealed` image and get the same signed binaries back. systemd's
`/usr/lib/systemd/systemd-sbsign` (in the image via `core-deps/systemd-base.bst`) takes the
time from `SOURCE_DATE_EPOCH` instead (`asn1_timestamp()` in systemd v262
`src/sbsign/sbsign.c`). Both signing steps now use it: the systemd-boot `RUN` in
`Containerfile` and `bootc container ukify … --signtool systemd-sbsign` in
`Containerfile.seal-uki`.

- **The epoch is `db_crt`'s notBefore, not BuildStream's 2011 epoch.** The kernel's PKCS#7
  verifier rejects a signing time outside the certificate's validity window. That limit is
  on the kernel side (modules, kexec), not the firmware, but a time inside the window is
  safe in both places. Dakota made the same choice (projectbluefin/dakota@e59afbe).
- **The date is parsed with Python's `ssl.cert_time_to_seconds`, not `date -d`.** The
  image's `/usr/bin/date` comes from `core/uutils-coreutils.bst`, and its `-d` parsing of
  openssl's `Nov 10 10:00:00 2026 GMT` format is not GNU's. `python3` is in the image
  because ukify needs it.
- **ukify needs `--sign-kernel` with this signtool.** With no `--sign-kernel` or
  `--no-sign-kernel`, ukify asks the signtool whether the embedded kernel is already signed,
  and `SystemdSbSign.verify()` raises `NotImplementedError` (systemd v262
  `src/ukify/ukify.py`). sbsign's answer for krytis's unsigned vmlinuz was "sign it", so
  `--sign-kernel` keeps the old behaviour.
- **The variable has to reach systemd-sbsign through two layers.** `bootc container ukify`
  runs `ukify` with an inherited environment (bootc v1.17.4 `crates/lib/src/ukify.rs`, no
  `env_clear`), and ukify runs systemd-sbsign with its own. So an `export` in the `RUN` is
  enough.
- **`systemd-sbsign` can't verify, so `sbverify --cert` follows each signing.** sbsigntools
  stays in the image for `sbverify` and `sbsiglist` anyway.
- **Krytis gains reproducibility, not smaller updates.** Dakota's motivation was layer
  churn: a re-signed kernel forced a new kernel-modules layer on every update. A sealed
  krytis image was published as one squashed layer, so that didn't apply here. Since #1688
  publish chunks the sealed image (§ Chunk after sealing, not before), so a re-signed UKI or
  systemd-boot now costs only its own layer. The check is to seal the same commit twice and compare the
  `sha256sum` of `/usr/lib/systemd/boot/efi/systemd-bootx64.efi` and
  `/boot/EFI/Linux/krytis.efi` in the two images. The UKI only matches when its unsigned
  inputs match too. `mise run seal-repro-test` does that comparison (#1582).

## `files/boot-keys/` filenames are case-sensitive: `PK`/`KEK` upper, `db` lower

`mise/tasks/generate-keys` and `mise/tasks/pull-keys` both write `PK.key`/`PK.crt`, `KEK.key`/`KEK.crt`, `db.key`/`db.crt` — mixed case, not a uniform convention. Any task or Containerfile step that reads these files (e.g. `mise/tasks/seal-uki`'s `--secret src=` paths) must match this exact casing or silently miss the file on case-sensitive filesystems.

## A key and a cert can each be valid and still not be a pair — check them together

`openssl rsa -check` on the `.key` and `openssl x509 -noout` on the `.crt` both pass when the two
come from different key pairs, for example a Proton Pass item where one field was rotated and
the other wasn't. `sbsign` then signs without complaint, and the image fails only at boot under
enforcement, because the signatures don't verify against the `db.crt` baked into `db.auth`.
The only check that catches this compares public keys:

```bash
[ "$(openssl pkey -in db.key -pubout)" = "$(openssl x509 -in db.crt -pubkey -noout)" ]
```

`mise/lib/boot-keys.sh` holds it (`pair_matches`, plus `require_key_pairs <dir>` for all of
PK/KEK/db). Every path that hands keys to a signer runs it (#1327):

- `mise/tasks/pull-keys`, after the vault round-trip.
- `mise/tasks/seal-uki`, before building. Keys already on disk skip `pull-keys`, so a stale
  `.crt` left from an earlier key set would otherwise get through.
- The `SEAL_SECURE_BOOT` `RUN` in `Containerfile`, for `db` only, so a hand-run
  `podman build --secret …` that bypasses the mise tasks still fails before `sbsign`.
- `mise/tasks/generate-keys` classifies a mismatched on-disk pair as `partial` and refuses
  to continue.

A new task or workflow that signs with these keys should source the lib rather than
re-validating each file on its own. Prior art: dakota's `files/boot-keys/sign.sh` runs the
same comparison before every signing (projectbluefin/dakota#1781).

## `bootc container ukify` needs a separate rootfs, not the active build layer

`bootc container ukify --rootfs /` (the default) fails with `Computing composefs digest: Cannot operate on active root filesystem; mount separate target instead` when run in a single-stage `RUN` step. This is a deliberate guard in bootc (confirmed on v1.16.6) — composefs digest computation refuses to hash the currently-building, mutable overlay layer. `--allow-missing-verity` does **not** bypass this; the guard is unrelated to fs-verity support.

`Containerfile.seal-uki` uses a completed stage as the mount source.
Both stages below start from the same squashed phase 1 image ID (abridged).

```dockerfile
FROM ${SEALED_BASE} AS sealed-base
FROM ${SEALED_BASE} AS uki-builder
RUN --mount=type=bind,from=sealed-base,target=/target \
    bootc container ukify --rootfs /target -- --output /out/krytis.efi ...
```

A self bind-mount from the stage being built fails with `no stage or image found with that name`. Keep this boundary in phase 2. Phase 1 (`Containerfile`) needs only one stage because it never runs ukify (#2098).

Two more issues surface only after the rootfs fix, both worth checking on any future bootc/ukify version bump:

- **`bootc container ukify` needs `/var/tmp` to exist.** bootc images intentionally ship `/var` empty (populated by `systemd-tmpfiles` at boot, not baked into the image), so ukify's temp composefs repo creation fails with `Creating new temp composefs repo: No such file or directory` unless the `RUN` step does `mkdir -p /var/tmp` first.
- **The systemd-boot binary to sign is at `/usr/lib/systemd/boot/efi/systemd-bootx64.efi`, not `/boot/EFI/systemd/systemd-bootx64.efi`.** The latter path only exists on a target system after `bootctl install`/`bootc install` has populated the ESP — it's never present inside the container image itself. Sign the source path (the signer writes a distinct `--output` file, so sign to `.signed` and `mv` over the original) so the pre-signed binary is what gets installed later.

Verified end-to-end on real keys: `objcopy -O binary --only-section=.cmdline` on the resulting UKI showed `quiet splash rd.luks.options=fido2-device=auto composefs=<64-char digest>`, and `sbverify --cert db.crt` passed for both the UKI and the signed systemd-boot binary.

## `bootc container ukify`'s composefs digest needs `O_TMPFILE` — fails on some nested/WSL2 podman setups

`bootc container ukify --rootfs /target` can fail with:

```
error: Building UKI: Computing composefs digest: Reading container root: Reading container root:
Ensuring object from file descriptor: Ensuring object from reader: Creating object tmpfile:
Opening temp file in objects directory: Operation not supported (os error 95)
```

This is `composefs-rs` trying to `open(O_TMPFILE)` in its temp objects directory and getting
`ENOTSUP` — confirmed unrelated to `--allow-missing-verity`, `BUILDAH_ISOLATION=chroot` (tried,
no effect), or anything in the `SEAL_SECURE_BOOT` Containerfile stage itself. Reproduced on a
WSL2 host running podman with the `overlay` graph driver on an ext4-backed virtual disk — the
nested container's overlay upper dir apparently doesn't support `O_TMPFILE` in this stack, even
though the host ext4 filesystem does. Not reproduced on bare-metal Linux CI runners.

**Workaround for verifying `.auth`/signing logic changes without a working `ukify` step:** the
`.auth` generation commands don't depend on `ukify` at all — test them directly against a built
`localhost/krytis:latest` (which has `sbsiglist` from `sbsigntools-maybe.bst` and
`sign-efi-sig-list` from `core/efitools.bst`, both via `elements/stacks/bootc.bst`) with real
test keys. This mirrors the Containerfile exactly, which is the point — a recipe that uses
different tools than the build is not a test of the build:

```bash
podman run --rm -i -e SEAL_EPOCH \
    -v "$(pwd)/files/boot-keys:/keys:ro" \
    -v "$(pwd)/files/microsoft-uefi-certs:/ms-certs:ro" \
    -v "$(pwd)/files/secure-boot/owner-guid:/run/owner-guid:ro" \
    -v "$(pwd)/files/secure-boot/efi-time-floor:/run/efi-time-floor:ro" \
    localhost/krytis:latest bash -s <<'SCRIPT'
set -ex
mkdir -p /work/auto && cd /work
GUID=$(cat /run/owner-guid)
EFI_TS=$(python3 -c 'import sys, time; print(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(int(sys.argv[1]))))' "${SEAL_EPOCH:-$(cat /run/efi-time-floor)}")
openssl x509 -in /keys/PK.crt -outform DER -out PK.der
openssl x509 -in /keys/KEK.crt -outform DER -out KEK.der
openssl x509 -in /keys/db.crt -outform DER -out db.der
sbsiglist --owner "$GUID" --type x509 --output PK.esl PK.der
sbsiglist --owner "$GUID" --type x509 --output KEK.esl KEK.der
sbsiglist --owner "$GUID" --type x509 --output db.esl db.der
for ms in /ms-certs/*.der; do
    sbsiglist --owner "$GUID" --type x509 --output ms.esl "$ms" && cat ms.esl >> db.esl && rm ms.esl
done
sign-efi-sig-list -t "$EFI_TS" -k /keys/PK.key -c /keys/PK.crt PK PK.esl auto/PK.auth
sign-efi-sig-list -t "$EFI_TS" -k /keys/PK.key -c /keys/PK.crt KEK KEK.esl auto/KEK.auth
sign-efi-sig-list -t "$EFI_TS" -k /keys/KEK.key -c /keys/KEK.crt db db.esl auto/db.auth
SCRIPT
```

The owner GUID is the fixed one in `files/secure-boot/owner-guid`, and `-t` pins the
`EFI_TIME` to `SEAL_EPOCH` (#1582): a random GUID or the wall clock would change every `.auth`
on each seal. `seal-uki` resolves `SEAL_EPOCH` as `max(committer time of HEAD,
files/secure-boot/efi-time-floor)` through `mise/lib/seal-inputs.sh`; set it yourself only to
test (CI refuses an override). The recipe above takes `SEAL_EPOCH` from the environment
and falls back to the floor file, so it needs no edit when the floor is raised.

Sanity-check the result from the host with `scripts/parse-efi-auth.py auto/db.auth`, which walks
the file and reports every entry's certificate subject (add `--owners` for each entry's owner GUID), exiting non-zero on an empty list. Do
**not** reach for `sig-list-to-certs`: it was never reliable here (see the correction below) and
`core/efitools.bst` does not ship it.

Verified this way when the recipe was written: `PK.auth`/`KEK.auth`/`db.auth` all generate
without error, and the pre-signing `db.esl` carried exactly 3 X509 entries — krytis's own db
cert plus the 2 bundled Microsoft CAs — confirming the Microsoft-cert-bundling
loop concatenates into the same `db.esl` correctly. Run the same recipe today and the count
is **6**: `files/microsoft-uefi-certs/` has held all five Microsoft db CAs since #464. The
recipe covers PK/KEK/db only; `dbx.auth` goes through the same `sign-efi-sig-list` call in the
Containerfile, which also runs an `assert_esl` gate the recipe above predates. This does
**not** substitute for a full
`mise run seal-uki` + `sbverify` + firmware-enrollment run (still required before considering
the Containerfile change fully verified), but it does isolate "is my new shell logic correct"
from "does `ukify` work in this environment" when the two would otherwise be conflated by one
failing `RUN` step.

> **Correction (#438).** This section used to end: *"`sig-list-to-certs`'s own extracted `.der`
> files come out 0 bytes in this efitools version — a tool quirk, not a bug in the `.esl`; the
> header count printed to stderr is the reliable signal, not the output file sizes."*
>
> That was wrong, and it dismissed the exact evidence of a real defect. The `.der` files were
> 0 bytes because the signature lists genuinely **contained no certificates**:
> `cert-to-efi-sig-list` wants **PEM**, the Containerfile feeds it **DER**, and on wrong-format
> input it writes a well-formed empty list and exits 0. Every `.auth` krytis shipped enrolled an
> empty allow-list, so a machine that enrolled them turned Secure Boot on and then refused
> krytis's own signed loader. The three `X509 Header` blocks were three *empty* lists.
>
> **Reading rule this earns:** a count of structural headers is not evidence that the structures
> have contents. When a tool reports "N entries" and the extracted payloads are empty, believe the
> payloads. Byte sizes are the cheap check — an `EFI_SIGNATURE_LIST` holding one X509 cert is
> `28 + 16 + len(DER)` bytes, so anything near 44 is empty by construction.
>
> See § Every shipped `.auth` enrolled an empty allow-list — `cert-to-efi-sig-list` wants PEM
> below and #438 for the full root cause and the `sbsiglist`/`sbvarsign` fix.

## `bootc container ukify` must run in a throwaway stage, never the final image

`bootc install to-disk` recomputes the composefs digest over **whatever image it is installing** and verifies it against every composefs parameter baked into the UKI's `.cmdline` section — `composefs=` alone before bootc v1.17.0, `composefs.digest=v1-…` plus `composefs=` since (§ Verifying the baked digest below). If they disagree, install fails late with:

```
error: Installing to disk: Setting up composefs boot: Setting up UKI boot:
  Writing krytis.efi to ESP: The UKI has the wrong composefs= parameter
  (is 'sha512:<uki-baked>', should be sha512:<install-time>)
```

**A three-stage Containerfile (`sealed` → `uki` where `uki` runs `ukify` against a bind-mount of `sealed`, and `uki` itself becomes the final image) is NOT sufficient** — this looked correct (all rootfs mutations happen before ukify runs, ukify's own output goes only to `/boot/`, which is excluded from the composefs payload) but still produced a digest mismatch every time. The real cause is subtler than stage ordering:

`bootc container ukify`'s digest computation internally creates its own scratch composefs repo via `tempfile::tempdir_in("/var/tmp")` (see bootc's `crates/lib/src/bootc_composefs/digest.rs`) — a real directory create-then-delete in **the calling container's own `/var/tmp`**, which bumps that directory's mtime as a side effect of merely running the tool, separate from whatever `--rootfs` path it's hashing. If `ukify` runs inside the stage that becomes the final image, that mtime bump gets baked into the pushed image's own `/var/tmp` — but the digest was computed by reading `/target` (a bind-mount of `sealed`, a *different*, unperturbed reference), which never saw that bump. The final image and the digest baked into its own UKI permanently disagree.

**Confirmed by direct comparison, not just inference:** built the same content two ways — (a) `ukify --rootfs /target` running live, inside a build stage that becomes the final image, vs. (b) `podman mount` on the *already-committed* image (no rebuild, just a plain OCI-derived view) — and diffed the `--write-dumpfile-to` manifests. Every line matched except two: the mtimes of `/tmp` and `/var/tmp`. That is the entire discrepancy, and it reproduces regardless of how carefully the Containerfile's stage *ordering* is arranged, because the mutation is a side effect of running `ukify` itself, not of anything the Containerfile explicitly writes.

Keep `uki-builder` disposable. The final stage in `Containerfile.seal-uki` starts from `${SEALED_BASE}` again and copies only the signed UKI from the builder into `/boot/EFI/Linux/`. This keeps the builder’s scratch directory changes out of the installed root. `mise run seal-uki` independently recomputes the digest on the committed image and checks it against the baked value.

### ukify's temp repo needs a `/var/tmp` that supports `O_TMPFILE`

`bootc container ukify` computes the digest by ingesting the whole rootfs into a
throwaway composefs repository, created with `tempfile::tempdir_in("/var/tmp")` —
**hardcoded, so `TMPDIR` is ignored** (bootc `crates/lib/src/bootc_composefs/digest.rs:28`;
objects land in `/var/tmp/.tmp<rand>/repo/objects`). Objects are ingested with
`O_TMPFILE`, which **fuse-overlayfs does not implement**:

```
Computing composefs digest: ... Creating object tmpfile:
  Opening temp file in objects directory: Operation not supported (os error 95)
```

This is invisible on a workstation whose podman uses native kernel overlayfs, and
fatal on a runner where rootless podman falls back to fuse-overlayfs — check with
`podman info --format '{{.Store.GraphDriverName}}'`. `mise/tasks/seal-uki` therefore
bind-mounts a host directory over `/var/tmp` for the ukify build (`podman build -v`),
and asserts `O_TMPFILE` works there before starting.

**Disk, not tmpfs.** The object store is a full copy of the rootfs — 6.5 GB measured
for krytis — so a tmpfs mount trades a build failure for an OOM. The scratch dir is
created under `/var/tmp` (on-disk on both CachyOS and the runners) rather than `/tmp`,
which is tmpfs on some hosts.

Upstream fixed this and krytis already carries the fix: composefs-rs `5a227a0` falls back
to a named tmpfile on `ENOTSUP` ([composefs-rs#368](https://github.com/composefs/composefs-rs/pull/368),
merged 2026-07-29; [bootc#2340](https://github.com/bootc-dev/bootc/issues/2340) closed
2026-08-04), `5a227a0` is an ancestor of composefs-rs `v0.9.2`, and the bootc `v1.17.0` that
`elements/core/bootc.bst` pins still builds against exactly that `v0.9.2`. The `/var/tmp` bind-mount stays anyway —
see the correction below: #528 showed the failure is not purely an "does this filesystem
support `O_TMPFILE`" question, so the bind-mount is now an unconditional invariant rather
than a workaround waiting to be dropped.

> **Correction/extension (#528).** *"This is invisible on a workstation whose podman
> uses native kernel overlayfs"* is not the whole picture. `bootc container
> compute-composefs-digest` — the same primitive, invoked standalone by
> `mise/tasks/verify-composefs-digest` rather than as part of `ukify` — hit the
> identical `Operation not supported (os error 95)` on this project's own workstation
> (podman 5.4.2, confirmed native `overlay` driver, not fuse-overlayfs) when run
> against a locally-built `localhost/krytis:sealed` carrying **bootc 1.16.6**, in the
> same session where it succeeded against the currently published
> `ghcr.io/starlit-os/krytis:sealed`, which happens to carry **bootc 1.16.7** — same
> host, same overlay driver, different result, isolated by bisecting on `bootc
> --version` inside each image. So the O_TMPFILE gap is not purely a
> fuse-overlayfs-vs-native-overlayfs question; it also depends on which bootc build
> `${IMAGE}` itself carries, in a way that isn't pinned or asserted anywhere. The only
> reliable invariant is the fix already applied to `ukify`'s own phase: **always**
> bind-mount a host directory pre-verified for `O_TMPFILE` over `/var/tmp` for any
> container that runs `bootc container ukify` or `bootc container
> compute-composefs-digest`, never trust the container's own default `/var/tmp`
> regardless of how the host's graph driver looks from the outside.
> `mise/tasks/verify-composefs-digest` does this the same way `mise/tasks/seal-uki`
> does for its own `UKI_TMP`: `mktemp -d -p /var/tmp`, assert `O_TMPFILE` there, then
> `-v <dir>:/var/tmp` on the `podman run` that executes the digest computation.

## `--composefs-backend` requires a single layer, but squashing breaks the UKI digest — reconcile with a two-phase build

Two independent, contradictory requirements collide in a sealed build:

1. **`bootc install --composefs-backend` failed on the unsquashed multi-layer `podman build` output.** That image failed during `bootc install to-disk` with `Pulling image into composefs repository: Unexpected EOF in splitstream`, matching dakota#841 ("Multi-layer output breaks composefs xattr injection", `docs/design/composefs-chunkah.md`). Removing `--squash-all` (the fix from the previous section, on its own) gave a correct digest but an image that wouldn't install. **This is not a general single-layer rule.** chunkah's 120-layer output installs and boots with `--composefs-backend` on bootc 1.17.4, sealed or not (#1688, 2026-11-19; § Chunk after sealing, not before).
2. **Squashing (`--squash-all`) breaks the digest** (previous section): it rewrites/normalizes file metadata — confirmed specifically to be `/tmp` and `/var/tmp` mtimes — across the whole image at commit time. If squashing happens *after* `ukify` bakes the digest, the pushed image's own metadata diverges from what's baked in its UKI, and install fails with "The UKI has the wrong composefs= parameter" — regardless of the throwaway-stage fix.

A raw multi-layer build won't install, and squashing after baking breaks the digest, so the resolution is to **squash before baking**: produce a stable, already-squashed single-layer reference first, compute the UKI digest against *that* (not the pre-squash multi-layer build), then squash the final combined result too. Verified this reconciles both constraints simultaneously: the resulting image has exactly 1 layer *and* the baked digest matches a `podman mount`-based post-commit recompute.

This needs **two separate `podman build` invocations** — a single Containerfile can't squash one intermediate stage while leaving others alone; `--squash-all` always applies to the whole build's result:

```bash
# Phase 1: build + squash just the rootfs-prep stage into a stable reference
podman build --squash-all --target sealed -t localhost/krytis:sealed-base \
    --timestamp "$SEAL_TIMESTAMP" --label "org.starlit-os.krytis.seal-inputs=$SEAL_INPUTS" \
    --build-arg BASE_IMAGE="$SOURCE_ID" \
    --secret id=db_key,src=... [...] -f Containerfile .

# Phase 2 (separate Containerfile.seal-uki): compute the UKI against
# sealed-base (throwaway uki-builder stage, per the previous section), then
# build the real final image FROM sealed-base + cp the .efi in, and squash
# THIS too
podman build --squash-all -t localhost/krytis:sealed \
    --timestamp "$SEAL_TIMESTAMP" --label "org.starlit-os.krytis.seal-inputs=$SEAL_INPUTS" \
    --build-arg SEALED_BASE="$BASE_ID" \
    --secret id=db_key,src=... -f Containerfile.seal-uki .
```

`mise/tasks/seal-uki` implements this as its `[1/3]`/`[2/3]` steps (`[3/3]` is the digest verification below). `localhost/krytis:sealed-base` is a legitimate, kept intermediate artifact (not cleaned up) — it's the stable reference the digest was computed against, and rebuilding it before phase 2 would risk a fresh, non-matching squash pass.

**`:sealed` is tagged last.** Phase 2 builds with `--iidfile` and no `-t`; the clock-epoch assertion and `[3/3]` `verify-composefs-digest` run against the image ID, and only then does `seal-uki` run `podman tag "$SEALED_ID" localhost/krytis:sealed`. A failed check therefore leaves `:sealed` on the previous image. Tagging it first would leave an unverified image there with a fresh seal-inputs label, which `scripts/ensure-sealed-image.sh` would treat as fresh. `:sealed-base` is still tagged by phase 1: phase 2 is pinned to its ID, and nothing trusts the tag.

**Both phases are pinned to image IDs (#1582).** `seal-uki` reads `SOURCE_ID` from `localhost/krytis-input:latest` before phase 1 and passes it as `BASE_IMAGE` (`Containerfile`'s first `FROM`), and passes phase 1's ID (from `--iidfile`) as `SEALED_BASE` to phase 2. A `load-image` or another seal that retags either tag mid-seal can't change what gets sealed. The `ARG` defaults keep `mise run lint` and a hand-run build as they were. `Containerfile.seal-uki`'s bind mount reads a `sealed-base` stage (`FROM ${SEALED_BASE} AS sealed-base`, no instructions) instead of `--mount=type=bind,from=${SEALED_BASE}`: buildah in podman 6.2.1 panics (nil pointer dereference in `getCreatedBy`) on an `ARG` inside `--mount=…,from=`, even with the default value. `mise run ensure-sealed-image-test` checks that both `FROM`s follow the argument; the digest check in `[3/3]` covers the mount.

**`--timestamp` makes the digest independent of when the seal ran (#1582).** It rewrites every mtime in the squashed layer, inherited files included, and sets `Created`. The value is the epoch in the input image's `/usr/lib/clock-epoch` (`seal_timestamp` in `mise/lib/seal-inputs.sh`, 1794355200 today), not BuildStream's 1321009871. `Containerfile`'s `sealed` stage sets that file's mtime to its content, because systemd resets the clock at boot to the newest of its built-in epoch and that mtime (#1595). Rewriting every mtime to the same value keeps that mtime; 1321009871 would bring #1595 back on every sealed image. The value is fixed for a given input, so it no longer depends on when the seal ran. Inputs
that change it (the image, the keys, `SEAL_EPOCH`) still change the output, and so does
anything else not pinned here, which is why `mise run seal-repro-test` seals twice and
compares the outputs instead of assuming it. Both phases take the same value, so phase 2's rewrite leaves sealed-base's files as they were when the digest was computed. After phase 2, `seal-uki` fails if `/usr/lib/clock-epoch`'s mtime in `:sealed` differs from its content.

Measured by hand, not by `mise run seal-repro-test` (#1582): `seal-repro-test` seals twice with `--timestamp` and asserts the outputs are identical, but the comparison below, of a seal without `--timestamp` against one with it, was a manual diff of the two kept `base.dump` files (`:sealed-base`'s composefs dumpfile). Both dumps have 237504 entries and differ in mtime only (every other field is equal). Inherited BuildStream files **did** change: without `--timestamp` 237483 entries carried 1321009871, and with it all 237504 carry 1794355200. That is the point of the rewrite, but it means the layer is not the old one with only the seal's own files fixed. Without `--timestamp`, 20 paths had an mtime different from the rest, all written when the seal ran: `/tmp`, `/tmp/microsoft-uefi-certs` and the seven files in it (the Microsoft certificates, which are `COPY files/microsoft-uefi-certs/` from the checkout, so their mtime was the time of the checkout), `/usr/lib/bootc/install`, its `secureboot-keys` and `auto` directories and the four `.auth` files, `/usr/lib/systemd/boot/efi` and the signed `systemd-bootx64.efi`, and `/var` and `/var/tmp`. Those are what made two seals differ, in `krytis.efi` too, because the UKI bakes the digest. The twenty-first path, `/usr/lib/clock-epoch`, was already at 1794355200 in both runs, because `Containerfile` sets it (#1595).

`mise/tasks/lint`'s unsigned build still uses a single `--squash-all` pass with no phase split — that's fine there because the unsigned image has no baked digest to invalidate in the first place. Since #2151 it takes the same `--timestamp` (`seal_timestamp`) and builds `FROM` the input's ID, for layer reuse rather than a digest: chunkah clamps file mtimes to the config's `created`, so a wall-clock build gave the files the `Containerfile` writes new mtimes, and new chunked layers, on every build. The real date `bootc status` shows comes from a manifest annotation `chunkify` sets (`chunkah.md` § Image dates and versions for `bootc status`).

### Chunk after sealing, not before

Both `seal-uki` phases end in `--squash-all`, so chunking before sealing gets flattened again.
Chunk the finished `:sealed` image instead, which is what `publish.yml`'s "Rechunk :sealed" step
does (#1688). `mise run chunkify` doesn't change the composefs
digest, so the UKI's baked digest stays valid. Measured for #1688 on 2026-11-19 (bootc
1.17.4, chunkah v0.7.1):

- **Unsealed image:** `bootc container compute-composefs-digest --write-dumpfile-to` before
  and after `chunkify` gave the same v1 and v2 digests. The two dumpfiles matched byte for
  byte across 241,173 entries. None of the `user.component` xattrs that `fakecap-restore`
  writes survive into chunkah's output, so they never reach the digest.
- **Sealed image:** the published `ghcr.io/starlit-os/krytis:sealed` (1 layer) chunked into 120
  layers. `mise run verify-composefs-digest` passed on both, with the same `b9aa9d9f…` v1 and
  `11fdca6a…` v2 digests. `mise run boot-test --image <chunked sealed>` passed too: the
  install re-checks the UKI digest, writes the UKI to the ESP and boots through it. Secure
  Boot was off in that run, because `--secure` needs the keys from `pull-keys`. The digest
  checks don't depend on it.

### Verifying the baked digest against an already-published image, no rebuild, no root

#528 asked for exactly this check, and `mise/tasks/verify-composefs-digest` is it: after the
two-phase
build, confirm the digests baked into the UKI's `.cmdline` still match the committed
image, without rebuilding (a rebuild can produce a *different* correct digest and prove
nothing — see the empirical procedure above). The by-hand procedure below is what the task
automates:

```bash
# 1. Extract the baked digests — no ukify/objcopy needed, .cmdline is a plain string
#    inside the PE, and its own format (128 lowercase hex chars, SHA-512) is specific
#    enough that a raw byte-scan of the extracted UKI is safe:
CID=$(podman create ghcr.io/starlit-os/krytis:sealed true)
podman cp "${CID}:/boot/EFI/Linux/krytis.efi" /tmp/krytis.efi
podman rm -f "${CID}"
grep -aoE 'composefs\.digest=v1-sha512-12:[0-9a-f]{128}' /tmp/krytis.efi   # V1
grep -aoE 'composefs=[0-9a-f]{128}' /tmp/krytis.efi                        # V2

# 2. Recompute each against the COMMITTED image, in its own EROFS format —
#    bootc container compute-composefs-digest is the lower-level primitive
#    `bootc container ukify` calls internally (hidden from --help). Run it from inside
#    the image itself (which already carries a matching bootc) against a read-only view
#    of that same image. Add -v <dir>:/var/tmp if O_TMPFILE fails (§ ukify's temp repo):
for v in v1 v2; do
    podman run --rm \
        --mount type=image,src=ghcr.io/starlit-os/krytis:sealed,target=/target,rw=false \
        ghcr.io/starlit-os/krytis:sealed \
        bootc container compute-composefs-digest --erofs-version "$v" /target
done
```

The V1 recompute must equal the `composefs.digest=` hex and the V2 recompute the
`composefs=` hex. The single-karg form of this procedure matched byte-for-byte on the
2026-08-09 published image (bootc 1.16.x).

**bootc v1.17.0 bakes two digests, and the recompute defaults to the other one.** Before
v1.17.0, ukify wrote only `composefs=<hex>` (V2 EROFS) and `compute-composefs-digest` took
no format flag. Since v1.17.0 (bootc `ba10fb16fc`, `ef027c5b3f`) ukify writes
`composefs.digest=v1-sha512-12:<hex>` (V1 EROFS, what a v1.17 initramfs boots) followed by
`composefs=<hex>` as a fallback for v1.16 stagers, and `compute-composefs-digest` gained
`--erofs-version` with a **default of `v1`**. The old check — grep `composefs=`, recompute
with no flag — therefore compares a V2 digest to a V1 one and fails on every correct image:
publish runs 37607427447 and 37950298256 (2026-10-07, 2026-10-09) died in `seal-uki`'s
`[3/3]` with "composefs digest mismatch (#528)" right after the bootc bump in `8c73fde`.
Each karg must be paired with its own `--erofs-version`, and both checked:
`bootc install` (`reconcile_uki_candidates` in bootc `crates/lib/src/bootc_composefs/boot.rs`)
rejects the UKI unless every candidate on its cmdline names a boot image it can find.
`grep -c composefs.digest` on `usr/lib/bootc/initramfs-setup` inside the initramfs is a
quick way to confirm the initramfs was regenerated with a V1-capable bootc, which the
bootc ukify man page requires for the default dual-karg output.

Against an image carrying bootc 1.16.x, use only the `composefs=` grep and drop
`--erofs-version` (the flag does not exist there; V2 was the only format). The task itself
requires both kargs, so it rejects a UKI built by a pre-1.17 ukify.

**The 1.16 → 1.17 upgrade, observed on hardware (2026-10-11): it booted straight on V1.**
bootc `ef027c5b3f` says a 1.16 stager "create[s] only V2 images and state", so a
dual-karg UKI's first boot should select the V2 fallback, and only the next
upgrade (staged by the 1.17 client) moves to V1. On a real krytis machine this did not happen.
`sudo bootc update` ran under the 2026-10-06 `:sealed` (bootc 1.16.14, cmdline
`composefs=5525aedb…` only) and staged the first dual-karg `:sealed`. bootc 1.16.14's
`bootc-finalize-staged` finalized it. The first boot after that came up on the **V1** digest:

- `findmnt -no SOURCE /` → `composefs:c57e17fa…`, `verity=require`. That is the
  `composefs.digest=v1-sha512-12:` hex from `/proc/cmdline`.
- `bootc status` shows `Verity: c57e17fa…`, and the state directory is
  `/sysroot/state/deploy/c57e17fa…`. No directory exists for the cmdline's V2 digest.

The journal (`journalctl -b -1 | grep -iE 'bootc|composefs'`) does not show which step produced
the V1 EROFS image, so the mechanism is unexplained. The outcome is still valid,
because both kargs name the same image and `bootc install` accepts either. Practical
consequence: a field upgrade from 1.16 exercises the V1 boot path immediately, and the
V2 fallback went unused in this test. Don't read "booted on V1" after a 1.16-staged upgrade as a sign
that the client was already 1.17. Check the previous boot's cmdline instead.

`--mount type=image` (podman core since ~2.2, unrelated to the `--mount=type=bind,from=`
Containerfile directive used elsewhere in this doc) is the load-bearing choice over the
`podman mount`/`podman unshare` pairing used in the
original by-hand procedure: on this project's rootless podman (5.4.2, `overlay` graph
driver), `podman image mount` only makes its merged directory visible **inside** the
`podman unshare` mount namespace that created it — a sibling `podman run` outside that
namespace sees an empty directory at the same host path. `--mount type=image` sidesteps
the whole namespace question: podman resolves and mounts the source image for the target
container directly, no separate `unshare`/`mount`/`umount` lifecycle to get wrong, and it
is still a genuine read-only OCI-derived view of the committed image, not a rebuild.

`mise/tasks/verify-composefs-digest` (#528) automates exactly these two steps and is
now `mise/tasks/seal-uki`'s `[3/3]` phase — reach for the by-hand version above only
when debugging the task itself or checking an image outside the seal-uki flow (e.g.
a pulled `ghcr.io/starlit-os/krytis:sealed`).




## Sealed images push under `:sealed` tags, never `:latest`

`mise run push --sealed` (CI only: `publish.yml` is the one publisher, #1582) tags `localhost/krytis:sealed` as `${REGISTRY}:${VERSION}-sealed` and `${REGISTRY}:sealed` — distinct from the unsigned `${REGISTRY}:${VERSION}` / `${REGISTRY}:latest` tags the default (non-`--sealed`) push produces. With `--version-only`, which is how `publish.yml` runs it, only the version tag is pushed, and `mise run promote --sealed` moves `:sealed` once the cosign signature verifies (`docs/skills/signing.md` § Promotion gates on the image signature (#1458)).

A sealed/UKI image is installed differently from an unsigned one, but **not** via a flag the installer has to know about: bootc **auto-detects** the UKI in the image and switches to the composefs backend itself — *"Whenever the container image has a UKI, bootc automatically selects the composefs backend during installation"* — so the installer only ever supplies `--composefs-backend` and `--bootloader systemd`. There is **no `--boot=uki` flag**; earlier revisions of this section claimed one, copied from a Fedora doc reference that has since been debunked. Verified against the authoritative `bootc install to-filesystem` man page, whose complete flag set is `--source-imgref`, `--target-imgref`, `--bootloader {grub,grub-cc,systemd,none}`, `--composefs-backend`, `--allow-missing-verity`, `--uki-addon`, plus the disk/selinux/karg flags.

The consequence for tagging is unchanged, and it is the point of this section: silently reusing `:latest` for the sealed variant would hand anyone pulling `:latest` an image whose boot chain only verifies against enrolled keys, when they expected the ordinary one. Keep the tag suffix whenever adding new push variants — and note the same discipline now extends to the ISO (`mise run build-iso --sealed` embeds `…/krytis:sealed` and writes `krytis-live-sealed.iso`, never overwriting the unsigned artifact's name).

## Sealed-image freshness is a label, not `Created`

`mise run push --sealed` (which refuses unless it runs in `publish.yml`, #1582; see § Microsoft's dbx has to be re-signed with our KEK, the `EFI_TIME` ordering bullet) and `mise run build-iso --sealed` call `scripts/ensure-sealed-image.sh`, which re-runs `seal-uki` unless `localhost/krytis:sealed` was sealed from the current inputs. Since #1582 it decides that with the `org.starlit-os.krytis.seal-inputs` label. `seal-uki` puts that label on `:sealed-base` and `:sealed`: the sha256 of a canonical list of everything that changes the seal's output, computed by `seal_inputs` in `mise/lib/seal-inputs.sh`:

- the image ID of `localhost/krytis-input:latest` (what phase 1 builds `FROM`; `load-image` tags it)
- the resolved `SEAL_EPOCH` and the `--timestamp` value
- the sha256 of `files/boot-keys/{PK,KEK,db}.crt` (the certificates stand for the keys; private keys are never hashed), `Containerfile`, `Containerfile.seal-uki`, `mise/tasks/seal-uki`, `files/secure-boot/owner-guid`, `files/secure-boot/efi-time-floor` and every file in `files/microsoft-uefi-certs/`

`seal-uki` also passes the label value to both builds as `--build-arg SEAL_INPUTS`, and the signing `RUN`s reference it: the keys and certs come in through `--mount=type=secret`, which buildah's layer cache key ignores, so without the arg a rotation with no new commit would reuse the cached signing layer with the old signatures under a label that claims the new certificates.

The script computes the same value now, with the same function, and re-seals when the label is missing (a seal from before #1582) or differs. So rotating a certificate, a new commit (a new `SEAL_EPOCH`), a new floor or an edited `Containerfile.seal-uki` re-seal too, which the old rule missed. A missing certificate is listed as missing, so a check run before `pull-keys` re-seals rather than failing. `seal-uki` refuses `SEAL_EPOCH` from the environment in CI, so the script resolves the epoch in a subshell and never passes it on. `chunkify` keeps the label (chunkah copies the source config, and `mise/tasks/chunkify` removes only the `ostree.commit` and `ostree.final-diffid` labels), so `publish.yml`'s seal → chunkify → `push --sealed` doesn't seal again. In CI (`GITHUB_ACTIONS=true`) the script never seals: a missing `:sealed` or a mismatched label is an error, because the workflow's seal step has already run and sealing again would push an unchunked image. `mise run ensure-sealed-image-test` covers each case.

**Why not `Created`.** Until #1582 the script compared `.Created` of `:sealed` and `:latest`, because `--squash-all` drops `.Parent` and `.History`, so a squashed image has no queryable link back to its `krytis-input`. But `--timestamp` sets `Created` to the seal timestamp (2026-11-11 for today's input, 2011 if it were BuildStream's epoch), so every sealed image would have looked older than `:latest` and been sealed again, and in `publish.yml` the push would have shipped a fresh single-layer seal instead of the chunked, verified one. The old rule also missed every input but the image itself: rotating `files/boot-keys/` didn't re-seal. And it parsed `Created` through `date`, which broke CI once (`docs/skills/mise.md` § `/usr/bin/date` here is uutils, not GNU).

## A negative test must assert the *rejection*, not just the absence of a boot

`boot-test --expect-fail` originally concluded "secure boot rejected it" from
"SSH never answered". That passes for the wrong reason on any image that fails to
boot for an unrelated cause — a missing UKI, a bad initramfs, a broken kargs
change — so it could never distinguish enforcement from breakage.

Both the loader and the firmware announce a signature rejection on the serial
console, so assert on that instead. Verified by booting a correctly-signed disk
with **one byte flipped inside the UKI**:

```
../src/boot/boot.c:2820@call_image_start: Error loading EFI binary \EFI\Linux\bootc\...efi: Access denied
BdsDxe: failed to start Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x3,0x0): Access Denied
BdsDxe: No bootable option or device was found.
```

The first line is systemd-boot refusing to chain a UKI whose Authenticode
signature no longer verifies; the second is EDK2's BDS. An **unsigned bootloader**
is refused by BDS the same way, one stage earlier. `boot-test` greps for
`[Aa]ccess [Dd]enied|Security Violation` and reports **INCONCLUSIVE** (exit 1)
when SSH is down but no such line appears — a silent disk proves nothing.

Contrast the two ways to produce a negative case:

| Method | Isolates the signature? |
|---|---|
| Flip one byte inside the signed UKI on the ESP | **Yes** — the signature is the only variable, so a rejection can only be a signature rejection |
| Install a different, unsigned image (`krytis:latest`) | No — an unsigned bootloader *should* be refused, but any other boot failure in that image looks identical |

The byte flip needs no root: the ESP is FAT, so `mtools` can read and rewrite the
UKI in place inside the raw disk image at the partition offset.

```bash
export MTOOLS_SKIP_CHECK=1
OFF=2097152   # ESP starts at sector 4096
UKI="::/EFI/Linux/bootc/bootc_composefs-<digest>.efi"
mcopy -n -i "disk.raw@@${OFF}" "$UKI" /tmp/uki.efi
python3 -c "import pathlib;p=pathlib.Path('/tmp/uki.efi');d=bytearray(p.read_bytes());d[len(d)//2]^=0xFF;p.write_bytes(d)"
mcopy -o -i "disk.raw@@${OFF}" /tmp/uki.efi "$UKI"
```

Combine with `--reuse-disk` to run the whole negative test unprivileged. Budget
~8 minutes: the firmware retries every boot entry, including a PXE attempt, before
giving up.

### `--secure` picks the tag; booting `:latest` under enforcement is the negative test

`--secure` verifies signatures, and only `mise run seal-uki`'s
`localhost/krytis:sealed` is signed — `localhost/krytis:latest` from `mise build`
has no signed systemd-boot and no UKI at all (`/boot/EFI/Linux/krytis.efi` exists
only in the sealed image). `boot-test` therefore resolves `--image` from the
mode: `:sealed` under `--secure`, `:latest` otherwise, and `:latest` again under
`--secure --expect-fail`, whose whole purpose is to watch the firmware refuse the
unsigned build. Name `--image` explicitly only to override that.

The default is computed in the script, not in the `#USAGE` annotation: a
`default=` there is indistinguishable from the user typing the same value, so
`usage_image` could not tell "unset" from "explicitly `:latest`".

Boot the wrong tag under enforcement — which is what happened before the default
existed (#417/#425) — and the firmware refuses the disk before systemd-boot
prints anything. The entire log is:

```
BdsDxe: failed to load Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x3,0x0):
        Access Denied -- rejected probably by Secure Boot
>>Start PXE over IPv4.  PXE-E16: No valid offer received.
BdsDxe: No bootable option or device was found.
```

Note `failed to **load**` and the absence of any `../src/boot/boot.c` line: this
is one stage earlier than the UKI rejection above — BDS refusing the bootloader
itself. Read that shape as "wrong tag", not as a regression in the change under
test. `boot-test` now also refuses up front, before the privileged install, when
an explicitly named image has no UKI or does not exist locally.

Five deliberate combinations, only the first four positive:

| Command | Asserts |
|---|---|
| `mise run boot-test` | the image boots and is healthy — the right check for anything that isn't about the boot chain |
| `mise run seal-uki && mise run boot-test --secure` | the *signed* image boots under enforcement, against a varstore `generate-ovmf-vars` pre-enrolled with the same certificates `db.auth` carries |
| `mise run seal-uki && mise run enroll-test` | the image's **own** `.auth` files enrol into a setup-mode firmware and the loader still verifies afterwards — a different question, and the one #438 answered wrongly for months |
| `mise run selfenroll-test` | the same, on a **real installed disk** rather than a synthetic ESP — ESP layout, UKI, composefs and first-boot units included — ending in a healthy system with `Secure Boot: enabled (user)` |
| `mise run boot-test --secure --expect-fail` | secure boot rejects the unsigned image |

The second and third are not substitutes. `boot-test --secure` boots keys that
virt-fw-vars already placed, so it never touches `loader/keys/auto`; `enroll-test`
makes the firmware do the enrolling from the image's own files. An image can pass
one and fail the other — that is exactly what #438 was.

Note that a systemd rebuild changes systemd-boot and systemd-stub, so any
element change touching systemd invalidates an existing `:sealed` image — rerun
`mise run seal-uki` rather than booting the stale one.

## Never point `objcopy` at a UKI without an output file — it strips the signature in place

`objcopy` with only an input file rewrites that file in place. That's true even for
`--dump-section`, which looks like a read. On a signed UKI the rewrite re-lays out the
PE and drops the Authenticode certificate table, but leaves the Security Directory
entry (`objdump -p` → `Entry 4`) pointing at it, past the new end of file. Run against
the live UKI on the ESP, it silently breaks that deployment. That happened on adora
(2026-11-10): `sudo objcopy --dump-section .initrd=/var/tmp/x.img
/boot/EFI/Linux/bootc/bootc_composefs-<id>.efi`, run while debugging #1574, and the
next boot of that entry failed.

**Symptom.** systemd-boot reports the firmware's `LoadImage` status, and it's
**`Unsupported`, not `Access denied`**. It reads the same with Secure Boot on and off,
because the firmware's PE loader rejects the malformed header before any signature
check runs:

```
../src/boot/boot.c:3024@call_image_start: Error loading EFI binary \EFI\Linux\bootc\bootc_composefs-<id>.efi: Unsupported
```

(`boot.c:3024` is systemd v261.4. Contrast § A negative test must assert the
*rejection*, where a bad signature on an intact file gives `Access denied`.)

**Diagnose.** The file is shorter than the header claims. Checking that the sections
fit isn't enough; check the certificate table:

```bash
f=/boot/EFI/Linux/bootc/bootc_composefs-<id>.efi
stat -c %s "$f"                       # actual size
objdump -p "$f" | grep '^Entry 4'     # offset + size of the cert table; must be <= actual size
sbverify --list "$f"                  # broken: "checksum areas are greater than image size" / "No signature table present"
```

Reproduced on a copy of a sealed `krytis.efi`: before, `254073928` bytes, signed; after
`objcopy --dump-section .initrd=dump.img`, `254066688` bytes with the same `Entry 4`
and the `sbverify` output above. bootc's own UKI write is atomic and fsynced
(`cap-std-ext` `atomic_replace_with`), so a short UKI on the ESP points at something
that touched the file afterwards. Check the journal for root commands that named it
(`journalctl -g 'bootc_composefs'`) before suspecting bootc, fsck or the ESP size.

**Recover.** The ESP copy is the image's `/boot/EFI/Linux/krytis.efi`, unchanged. First
confirm the local image is the one that deployment came from: its `.Digest` must equal
the digest `bootc status` lists for that deployment, because the UKI's frozen cmdline
carries that image's composefs digest. Then copy it back:

```bash
sudo sh -c '
  m=$(podman image mount localhost/krytis:sealed)
  dst=/boot/EFI/Linux/bootc/bootc_composefs-<id>.efi
  cp "$m/boot/EFI/Linux/krytis.efi" "$dst.tmp" && sync && mv "$dst.tmp" "$dst" && sync
  podman image unmount localhost/krytis:sealed
  sbverify --list "$dst" | head -2'
```

If the digest doesn't match, don't copy. Re-run `bootc switch` to that image so bootc
writes a UKI and an entry that agree. Don't use `cmp` against the image's file to decide
anything either: objcopy rewrites the headers, so the two differ from byte 3 even when
they started out identical.

**Safe form.** Always give an explicit output file, and preferably work on a copy taken
out of the image rather than the ESP. That's what `docs/skills/fido2.md`'s initrd recipe
does:

```bash
objcopy -O binary --only-section=.initrd "$UKI" /var/tmp/initrd.img   # $UKI untouched
```

## A sealed ISO payload must be embedded byte-identically, and its ref must move too

`mise run build-iso --sealed` embeds `localhost/krytis:sealed` as the live ISO's
offline install payload. Two non-obvious requirements, both of which otherwise
produce late, confusing failures:

**1. Byte identity (of the content).** The payload injector — `live/iso-tools/payload-prep.sh`, in this
repo — writes `/usr/lib/bootc/install/00-defaults.toml` (a `root-mount-spec`) into every
payload, adds a vfs `/etc/containers/storage.conf` (left over from the pre-#1479 VFS embed), and
re-commits the result twice with `buildah commit --squash` (the second pass only to
relabel `ostree.final-diffid` on the squashed layer). The krytis *image* ships neither
file — the live environment's own `00-defaults.toml` comes from `live/src/configure-live-krytis.sh`
and is a separate thing — and each `buildah run`/`commit` round trip can bump `/tmp` and
`/var/tmp` mtimes, the same, and only, discrepancy that broke the UKI digest before
(§ `bootc container ukify` must run in a throwaway stage). Any of the three invalidates
the `composefs=` digest baked into the UKI's frozen cmdline, and `bootc install` then
aborts with `The UKI has the wrong composefs= parameter (is 'sha512:X', should be
sha512:Y')`. `PAYLOAD_SEALED=1` makes the pipeline pass the payload through untouched.
"Untouched" means the config and the uncompressed layers (diff_ids): since #1479 the
oci-archive → OCI layout step gzips the layers, which changes the layer *blob* digests
but not the config digest (the image ID) or the rootfs the composefs digest is computed
over. Skipping only the `00-defaults.toml` injection — which is what issue #371 originally
scoped — is **not** enough.

`PAYLOAD_SEALED=1` is honoured twice over, because both halves of the pipeline live here:
`scripts/iso-sd-boot.sh` skips the prep step entirely, and `payload-prep.sh` — which
`iso-sd-boot.sh` otherwise runs on the host, or inside the `ISO_TOOLS_IMAGE` container on
a krytis host with no buildah — still passes the archive through untouched if it is
invoked directly. Squashfs assembly is `iso-sd-boot.sh`'s own inline
`_ns_build_squashfs`; there is exactly one copy of the injection in this repo. (Upstream
dakota-iso carried a duplicate in a second entry point, `scripts/build-live-squashfs.sh`,
that krytis never reached and deliberately did not port — do not go looking for it here.)

**2. `targetImgref`, not just the embedded content.** `live/src/configure-live-krytis.sh` bakes
one ref into three `recipe.json` fields: `imgref`, `targetImgref`, `image`, and
`scripts/iso-sd-boot.sh` writes the same ref as `image` and `targetImgref` of
`/etc/bootc-installer/media-input.json`. Change only the embedded *content* and the install succeeds while
`targetImgref` still points at `…/krytis:latest`. The first `bootc upgrade` on the
freshly sealed system then pulls the **unsigned** image and installs its unsigned UKI,
and the enrolled firmware refuses to boot it. (bootc writes only the UKI. The loader on
the ESP is a separate story, see § The ESP's systemd-boot is updated by systemd, not
bootc.) Change only
`payload_ref` and the recipe's `image` no longer equals the receipt's, so fisherman
refuses the install immediately (#1479). `PAYLOAD_REF` moves both together; `build-iso --sealed`
sets it to `ghcr.io/starlit-os/krytis:sealed`. Verify on an installed system with
`bootc status --json | jq '.spec.image.image'`.

`iso-sd-boot.sh` ignores env vars it does not know, so an engine that had drifted from its
caller would silently produce a *broken* sealed ISO instead of failing. That is now
structural rather than policed: caller (`mise/tasks/build-iso`) and engine
(`scripts/iso-sd-boot.sh`, `live/iso-tools/payload-prep.sh`) are versioned together in one
repo. `build-iso` still refuses up front, before the expensive build, when the image it is
asked to embed does not exist locally — the same "fail before the expensive step, not
during it" discipline as `boot-test`'s UKI presence check.

### Assert the embed on the finished ISO, not inside the pipeline

Once the sealed path is a pass-through, content identity is true *by construction*, so
asserting it inside `scripts/iso-sd-boot.sh` would be tautological.
`mise run verify-iso-payload` reads the **finished ISO** instead, which is the only
place that proves the whole chain (`podman save` → oci-archive → `skopeo copy` → gzip OCI
layout → ISO `/OCI`) preserved the image. It also catches the "wrong tag embedded"
class of bug that already bit once (#417/#425). `build-iso --sealed` runs it
automatically.

The invariant is image-ID equality:

- the layout's manifest names a config blob whose digest is exactly
  `podman inspect <tag> --format '{{.Id}}'` (with a `sha256:` prefix);
  `scripts/iso-oci-layout.py` reads it from the ISO and hashes every blob against its
  descriptor on the way. Before #1479 the same ID was read from a VFS store's
  `vfs-images/images.json`;
- `skopeo copy --dest-compress-format gzip` into the layout rewrites layer blobs but
  carries the config over unchanged, so the config digest survives it. Measured
  2026-11-02: the layout built from `ghcr.io/starlit-os/krytis:26.08.202611011748-sealed`
  has config `sha256:e5a813e4211b…`, the image's `podman inspect .Id`. The install from
  it passed `iso-install-test --secure`, so bootc's own digest check agreed;
- `podman save --format oci-archive` round-trips both the config digest and the
  layer diff_id unchanged for krytis's images (they are already OCI-format, so no
  manifest conversion happens). Checked against `:sealed`: ID `0b00a10aad1a…`,
  diff_id `e2ae30e0f0ac…`, identical before and after the archive round trip.

Config-digest equality covers the diff_ids, so it pins the uncompressed rootfs the
composefs digest is computed over — and it needs no privileged mount and no composefs
digest recomputation.
The authoritative digest check is `bootc install` itself, which recomputes and
names both digests in its error; the QEMU install test is therefore the end-to-end
digest proof, and this gate is the cheap regression net in front of it.

Reading the receipt and recipe out of the ISO needs neither root nor a 5GB extract: walk the
ISO 9660 directory records to find `LiveOS/squashfs.img`'s extent, then
`unsquashfs -offset <lba*2048> -cat <iso> <path>`. The `/OCI` layout sits on the ISO
tree itself, so `scripts/iso-oci-layout.py` reads it from the Joliet directory records
the same way. File data in an ISO is
contiguous — including across the multi-extent records `-iso-level 3` uses for
files over 4GB — so the first record's extent is the start of the squashfs. Assert
the `hsqs` magic at the computed offset so a layout change fails loudly instead of
as a confusing unsquashfs error. `xorriso` is not on the krytis host at all — `build-iso`
routes it and `implantisomd5` through this repo's own `live/iso-tools/` container via
`ISO_TOOLS_IMAGE` — so an `-osirrox` extract would be both slower and less portable here.

## A sealed system's boot cannot be judged from the serial console

`console=ttyS0` is a kernel argument, and a UKI's kernel arguments are frozen
inside the signed PE — injecting one is exactly what sealing prevents. So every
harness that decides "did it boot?" by grepping the guest's serial log for
`Reached target Graphical Interface` is structurally unable to pass a sealed
system. Krytis's own phase-4 verdict does precisely that: `mise/tasks/iso-verify-boot`
polls the installed guest's serial log for `Reached target …Graphical` / `Multi-User` /
`login:` (with `--expect-fail` inverting it into a grep for the firmware's rejection
line), and `scripts/iso-install-fisherman.sh` patches `console=tty0 console=ttyS0` into
the BLS type-1 entries to make that output exist at all — a path a sealed system does not
boot through. Pointed at a sealed install it reported a five-minute timeout for a system
that was in fact completely healthy.

What a *successful* enforced sealed boot looks like on serial — all of it:

```
BdsDxe: loading Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x2,0x0)
BdsDxe: starting Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x2,0x0)
```

Read it as evidence, not silence. `BdsDxe: starting` (rather than
`failed to load … Access Denied`) means the firmware loaded the signed
systemd-boot against the enrolled db and entered it — `starting` is printed only
after `LoadImage` succeeded, and a refused image gets
`BdsDxe: failed to load …: Access Denied -- rejected probably by Secure Boot` in
its place. That is now the *last* thing a sealed boot says on serial: the
`systemd-boot@…` and `systemd-stub@…` banners that used to follow it were
`#ifdef EFI_DEBUG` output and are gone from the shipped image (§ The
`systemd-boot@` serial banner is a debug artefact), so there is no longer even a
chain-load acknowledgement to look for. Everything the kernel prints goes to
tty0. **"Nothing after `BdsDxe: starting`" means "we cannot see the boot", never
"the boot failed."**

The verdict has to come from a channel that needs no kernel argument.
`mise run boot-test --reuse-disk <disk> --secure` is that channel and is why
`mise run iso-install-test` stops `iso-e2e-test` at `--install-only` and takes the
verdict itself instead of using phase 4: boot-test provisions sshd, an authorized
key and a diagnostics probe as **SMBIOS type-11 systemd credentials**, which
systemd consumes with no cmdline involvement, then asserts health over SSH. The
same mechanism is what makes the negative test honest — the firmware's own
rejection line *does* reach serial, so `--expect-fail` asserts on that and reports
INCONCLUSIVE for a merely silent disk.

Corollary for any future sealed-boot tooling: prefer SMBIOS credentials over
kargs for anything a test needs to inject. Kargs are a signing-time decision;
credentials are a runtime one.

**A probe that reports over `/dev/ttyS0` must open it when it writes (#1570,
2026-11-20).** A probe unit with `StandardOutput=file:/dev/ttyS0` opens the port
when the unit starts. If `serial-getty@ttyS0.service` starts afterwards, agetty
`vhangup()`s the tty, every later write through that fd is silently lost, and the run
looks like a boot that never reported. `selfenroll-test` hit this on a
`generate-disk`-installed sealed disk under OVMF. The serial log showed the probe
`Started`, then agetty's `(ttyS0)` banner, then a clean power-off, with no markers in
between. That machine had a systemd console and a getty on serial although the
cmdline carries no `console=`, which contradicts "the kernel logs to tty0 only" above
for this platform. So don't assume the port is free. The probe script does
`exec >/dev/ttyS0 2>&1` right before printing. It also waits with
`systemctl is-system-running --wait` rather than sampling once after a fixed sleep,
because a fresh first boot is still `starting` at 50 s.

## The `systemd-boot@` serial banner is a debug artefact

Every harness here used to identify "the loader ran" by the line
`systemd-boot@0x101300000 260.2`, and the UKI's chain-load by `systemd-stub@…`.
Neither is a boot signal: both are `notify_debugger()` in systemd's
`src/boot/util.c`, whose entire body sits inside `#ifdef EFI_DEBUG`:

```c
__attribute__((noinline)) void notify_debugger(const char *identity, volatile bool wait) {
#ifdef EFI_DEBUG
        printf("%s@%p %s\n", identity, __executable_start, GIT_VERSION);
```

`src/boot/meson.build:190` (v261.3) defines it as
`if get_option('mode') == 'developer' and get_option('debug')`: systemd's `mode`
option defaults to `developer`, and meson derives its built-in `debug` option from
the build type — `debugoptimized` → true, `plain` → false. So whether that line
exists is a property of **the build configuration of the element that compiles
systemd**, not of the image's boot chain. The current build log confirms it: meson's
summary prints `build mode : developer` and `buildtype : plain`, and none of the 57
`src/boot/` compile lines carries `-DEFI_DEBUG` (#1108). The same `#ifdef` also
switches the EFI allocator's `assert_se` on and off, so this is not only a logging
question.

Which `project.conf` supplies that configuration depends on who owns the element.
krytis carried its own mirror at `elements/overrides/systemd-base.bst` — a krytis
element, so krytis's `project.conf` applied, and its
`elements: meson: variables: meson-global` is `--buildtype=debugoptimized`. On
2026-10-01 that mirror was dropped for gnome-build-meta's
`core-deps/systemd-base.bst` (systemd v261.2 + our patch → v261.3, `e629ce7`). That
element is a junction element, so gnome-build-meta's `project.conf` took over —
`meson-global: --buildtype=plain`. The two element bodies are byte-identical in
`meson-local`; only the project that owns them changed. The banner vanished from the
shipped image, and with it every grep keyed on it: `mise run enroll-test`'s
second-boot assertion went red on the next published image and stayed red, reporting
INCONCLUSIVE against an image that was enrolling and booting exactly as designed.

**The release-stable channel is the firmware's own lines:**

```
BdsDxe: loading Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x3,0x0)
BdsDxe: starting Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x3,0x0)
Reboot Into Firmware Interface …        <- the loader's menu: it ran, not just started
```

`BdsDxe: starting` is printed only after `LoadImage` succeeded, i.e. after the
Authenticode check: an image the firmware refuses gets `BdsDxe: failed to load …:
Access Denied -- rejected probably by Secure Boot` in its place. That is measured,
not inferred — A/B on one OVMF build, one ESP, one varstore, the only variable being
whether the loader was signed — and it is why `mise run enroll-test` now gates on the
firmware's line *plus* the loader's own menu instead of on a banner. systemd-boot
draws that menu whenever it executes, and with no entries and no `loader.conf` on the
ESP the only thing it can show is the built-in `Reboot Into Firmware Interface`.

Two things to carry forward:

- **Never gate on a line a debug build prints.** One grep in the source settles it;
  this one was `#ifdef EFI_DEBUG`. A line that appears in every log you have ever
  looked at can still be conditional on a build option nobody re-reads.
- **A meson element's `meson-global` comes from the project that owns it.**
  Retargeting an override or swapping a junction re-points it — `--buildtype`,
  `b_ndebug`, and every project option that reads `get_option('debug')` — without
  touching a line of the element. Here that moved exactly two things, `EFI_DEBUG`
  and `NDEBUG`. Not `-O` and not `-g`: those come from fdsdk's `CFLAGS`, which all
  three projects include and which meson places after its own build-type flags (see
  [bst.md](bst.md) § freedesktop-sdk's `include/_private/` config is not inherited
  across the junction). When a build changes owner, diff the two `project.conf`s'
  `elements:` blocks *and* the `environment:` they include, as well as the two
  elements.

## Every shipped `.auth` enrolled an empty allow-list — `cert-to-efi-sig-list` wants PEM

Root-caused in #438 (found via #371). Boot a freshly installed sealed system against
a firmware
whose varstore is in **setup mode** (a blank OVMF varstore — i.e. a machine that
has never had keys) and systemd-boot does what #309 designed it to do:

```
BdsDxe: starting Boot0002 "UEFI Misc Device" …
Enrolling secure boot keys from directory: \loader\keys\auto
Custom Secure Boot keys successfully enrolled, rebooting the system now!
BdsDxe: failed to load Boot0002 "UEFI Misc Device" …: Access Denied -- rejected probably by Secure Boot
```

It enrolls krytis's own PK/KEK/db and then the firmware refuses krytis's own
signed bootloader. Reproduced on both the non-SMM and the proper
`OVMF_CODE_4M.secboot.fd` + `smm=on` + pflash-`secure=on` configuration, so it is
not the varstore-protection mistake it first looks like.

**Root cause: the `.auth` files contain no certificates at all.** `Containerfile`
converts each PEM cert to DER and feeds the DER to `cert-to-efi-sig-list`, but that
tool takes **PEM** (its own usage line says so). Given DER it finds no certificate,
writes a well-formed *empty* `EFI_SIGNATURE_LIST`, and **exits 0**;
`sign-efi-sig-list` then signs the empty payload perfectly validly. The firmware
accepts the writes, leaves setup mode, enables Secure Boot — with an empty
allow-list, so nothing verifies, including our own correctly signed loader.
`sbverify --cert db.crt` passes on both `systemd-bootx64.efi` and `krytis.efi`; the
boot chain's signing was never the problem.

Same DER input to both tools, in the image:

```
cert-to-efi-sig-list db.der out.esl   ->   44 bytes   # ListSize 0x2c, SigSize 0x10, no cert
sbsiglist --owner "$GUID" --type x509 --output out.esl db.der
                                      -> 1255 bytes   # 28 + 16 + 1211
```

**Size is the cheap tell.** One X509 cert in a signature list is `28 + 16 + len(DER)`
bytes. Anything near 44 is empty by construction. Post-enrollment varstores:

| varstore | PK | KEK | db |
|---|---|---|---|
| `.ovmf-vars-secure.fd` before this fix (virt-fw-vars, krytis's cert only) | 1254 | 1263 | 1255 |
| enrolled from the shipped `.auth` files | 44 | 44 | **132** (three empty lists) |
| enrolled from `sbsiglist` output, when db held krytis + two MS CAs | 1254 | 1263 | **4353** |
| **current** — krytis + all five Microsoft db CAs (#464) | 1254 | 1263 | **8891** |

Two consequences beyond the boot failure. #309's "db.auth includes Microsoft's
well-known CA certs" was never actually met (the loop concatenated three *empty*
lists) — it is now. And `boot-test --secure` had been verifying against a **narrower
db than any real machine gets**: `generate-ovmf-vars` baked krytis's cert alone
(1255 bytes) while an enrolling machine ends up with 4353. It proved strictly less
than it appeared to, which is part of why this went unnoticed.

`generate-ovmf-vars` now adds `files/microsoft-uefi-certs/*.der` in the same order
the Containerfile does, so the test varstore and the shipped `db.auth` hold the same
certificates. It also refuses to finish when they disagree — it extracts `db.auth`
from `localhost/krytis:sealed` and compares payload sizes, so "what we test" cannot
silently drift from "what we ship" again:

```
==> OVMF vars: .ovmf-vars-secure.fd (db: 8891 bytes)
==> Matches localhost/krytis:sealed's db.auth (8891 bytes)
```

Both sides glob `files/microsoft-uefi-certs/*.der`, so changing that set moves the
number in both places at once — it went 4353 → 8891 when #464 added the three
Microsoft CAs we had been omitting, with no code change on either side.

Widening db does not weaken the negative test — verified rather than assumed, since
a bigger allow-list could plausibly have made a rejection stop happening. An
unsigned `systemd-bootx64.efi` (mtools-copied over the ESP's signed one) is still
refused with `Access Denied` against the 4353-byte db. The Microsoft CAs authorise
Microsoft-signed binaries, not ours.

**Fix (landed): use each toolkit for the half it gets right.** The signature *lists*
come from sbsigntools' `sbsiglist`, which takes DER natively and cannot silently
produce an empty list. The *signatures* stay with efitools' `sign-efi-sig-list`,
which was never the broken half — and must stay, because sbsigntools' `sbvarsign`
writes the `EFI_TIME` month straight from a 0-based `tm_mon`:

```
sbvarsign          -> 2026-07-02 11:10:15     # built on 2026-08-02
sign-efi-sig-list  -> 2026-08-02 11:10:46     # same moment, correct
```

An August build stamped July is survivable; a **January** build would be stamped
month 0, which is not a valid `EFI_TIME`, and UEFI compares these timestamps for
authenticated-variable rollback protection — so a key rotation could be refused by
the firmware for reasons that look nothing like a date bug. Swapping both halves to
sbsigntools (the obvious "use one toolkit" cleanup) reintroduces this. Don't.

Feeding PEM to efitools also produces a correct list (verified — identical
4353-byte ESL), but it inverts every conversion in that `RUN` block and keeps a tool
that silently no-ops on wrong-format input.

### efitools is krytis-vendored since fdsdk 26.08 (#305)

The paragraph above says `sign-efi-sig-list` "must stay". freedesktop-sdk disagreed:
commit `b39e7194` ("Remove EFI elements", 2026-08-17, first shipped in
`freedesktop-sdk-26.08rc.1`) deleted, from **its own tree**, `components/efitools.bst`,
`efitools-bin.bst`,
`efitools-bin-maybe.bst`, `efitools-efi.bst` and `include/efitools.yml` outright — no
rename, no replacement, they just dropped it from their own
`vm/boot/efi-secure/deps.bst`. `components/perl-slurp.bst` went with it.

krytis carries it now: **`elements/core/efitools.bst`**, pinned to the same
`v1.9.2-4-gb988d20a` ref fdsdk used, wired into `stacks/bootc.bst` where the junction
element used to be. Nothing about the Containerfile changed.

Two things to know if you touch it:

- **Only `sign-efi-sig-list` is built and shipped.** fdsdk's element built the whole
  `all` target — nine signed EFI images, PK/KEK/DB key material, man pages — then
  deleted the EFI half again on install. That is what dragged in `gnu-efi`,
  `help2man`, generated boot keys and perl `File::Slurp`. krytis builds the single
  binary it calls. `cert-to-efi-sig-list` and friends are deliberately absent; the
  empty-signature-list footgun documented above cannot be re-introduced by someone
  reaching for a tool that happens to be on the image.
- **`gnu-efi` is still a build-dep**, which is not obvious: `sign-efi-sig-list.c`
  includes `<efi.h>` for the `EFI_SIGNATURE_LIST` and `EFI_TIME` layouts it writes.
  Without it the compile dies at `fatal error: efi.h: No such file or directory`,
  even though nothing here produces an EFI image.

Verified after vendoring, on the built artifact — the month is the whole point:

```
$ sign-efi-sig-list -c t.crt -k t.key PK empty.esl out.auth   # 2026-08-25 14:57:44
$ od -An -tu1 -N16 out.auth
 234   7   8  25  14  57  44   0   0   0   0   0   0   0   0   0
   └─year 2026─┘  └8┘ └25┘                                        # month 8, not 7
```

If upstream efitools ever goes away too, the exit is not `sbvarsign` — it is patching
`sbvarsign`'s `tm_mon` off-by-one, or moving `.auth` generation to `virt-fw-vars`,
which krytis already trusts for OVMF varstores but does not ship in the image.

Two gates now stand behind this, because a silent empty list is exactly the kind of
thing that ships:

- **Build time.** `assert_esl` in `Containerfile` reads the `SignatureSize` field at
  offset 24 of each list and fails the build when it is 16 (no certificate). Also
  `scripts/parse-efi-auth.py <file.auth>` walks any `.auth` and reports every
  entry's certificate subject, exiting non-zero on an empty one.
- **Runtime.** `mise run enroll-test` boots the mechanism in isolation (below) and
  asserts the firmware trusts the loader *after* enrolling the image's own keys.
  8 seconds. This is the gate #309 never had.

### Test enrollment and shim verification at each boot stage (#1364)

Use a pristine OVMF varstore for enrollment, then reuse the enrolled copy with
an unsigned loader to show that the firmware enforces the new db. Compare the
enrolled KEK, db and dbx payloads against the input lists using
`virt-fw-vars --output-json`. A nonempty variable can still be missing entries.

For a shim experiment, put the test certificate in MokList via
`virt-fw-vars --add-mok` and keep it out of the firmware db. Use two controls.
Boot without the MOK to check shim's rejection of the loader. Then restore
the MOK and remove only the UKI signature to check rejection at the second
image load. An ESP-only boot reaching dracut demonstrates that the UKI ran.
The installed-root and MokManager flows need their own tests.

### `secure-boot-enroll manual` works — but not on the first boot after install

An earlier revision of this section claimed `manual` "does not prevent it". That was
wrong. Measured in isolation, varying only the ESP's `loader.conf`:

| `loader.conf` | auto-enrolls in a VM? |
|---|---|
| `secure-boot-enroll manual` + `timeout 0` | no |
| `secure-boot-enroll manual` + `timeout 5` | no |
| `secure-boot-enroll off` | no |
| **no `loader.conf` at all** | **yes** |

So the setting is honoured; the problem is *when* krytis has it.
`elements/config/secureboot-loader-conf.bst` appends the line from a first-boot
oneshot, which by definition runs **after** systemd-boot has already decided. The
very first boot of a fresh install therefore sees no setting and falls back to
systemd-boot's default `secure-boot-enroll=if-safe` — which auto-enrols inside a VM
(recognised as "safe") and does nothing on real hardware. From the second boot on,
`manual` governs.

**Decision (#444, option 3): accept and document — not going to be fixed.**
Consequence for real hardware: none — `if-safe` never auto-enrols there, so the
user still gets the intended manual prompt, on the first boot exactly as on every
later one. Consequence in a VM: a fresh install silently enrols krytis's own keys
on the first boot and comes up enforcing — this is what makes
`mise run selfenroll-test` pass without a manual key-selection step, and is
treated as convenient test behaviour, not a defect to chase.

Two other directions were weighed and rejected. A systemd compile-time default for
`secure-boot-enroll` was the cleanest candidate if it existed, but it would still
be a build-time workaround for the same "value not on the ESP at handoff" gap, not
a real fix, and was never confirmed to exist in the shipped systemd version.
Writing `loader.conf` at install time needed a bootc install-time hook, which did
not exist when #444 was decided. Either would have required nontrivial new plumbing to
change a state that already matches the design intent on the only surface that ships
to users — real hardware.

**Superseded by the install-time hook (#1570, 2026-11-20).** bootc v1.17.4 (pinned on
`main` since `f6e1e19`) has bootc-dev/bootc `cbd34248` ("sd-boot: Pick `loader.conf` from
the image", bootc#2558). It copies `/usr/lib/bootc/install/systemd-boot/loader.conf` from the
image onto the ESP as `loader/loader.conf` right after `bootctl install`, replacing bootctl's
template (`install_systemd_boot()`, `crates/lib/src/bootloader.rs`). krytis now ships that
file from `config/secureboot-loader-conf.bst` with `secure-boot-enroll manual`, so
**`manual` is in force on the first boot of every new install**: hardware and VMs both show
an "Enroll Secure Boot keys: auto" entry, and neither enrols until someone picks it. The
oneshot stays for machines installed before the change, since bootc writes loader.conf only
at install time. The #444 decision above describes installs from before this change.

- **It reaches the ISO path too.** For composefs installs fisherman runs
  `podman run --privileged <payload> bootc install to-filesystem`
  (tuna-os/fisherman `fisherman/internal/install/bootc.go`), so it's the payload image's own
  bootc that copies the file.
- **The file replaces bootctl's template wholesale,** so it carries the template's two
  commented lines (`#timeout 3`, `#console-mode keep`). It sets **no `timeout`**, which keeps
  the hidden menu every install has had. bootc ≤ 1.17.3's fallback `timeout 5` in
  `write_systemd_uki_config()` only fired when no `loader.conf` existed, and `bootctl install`'s
  `install_loader_config()` always wrote one first (systemd v262 `src/bootctl/bootctl-install.c`).
  A `timeout` change would therefore be a separate, visible UX decision.
- **`mise run selfenroll-test` no longer relies on if-safe auto-enrolment.** It reads
  `loader/loader.conf` out of the installed disk's ESP with mtools at the partition offset
  (`mtype -i disk@@<offset>`, no root needed). It then boots a control first boot that must
  *not* enrol. Finally it boots with `LoaderEntryOneShot=secure-boot-keys-auto` written into a
  pristine varstore (`virt-fw-vars --set-json`, systemd-boot vendor GUID
  `4a67b082-0a4c-41cf-b6c7-440b29bb8c4f`, UTF-16LE plus NUL, attr 7). That boot must enrol and come
  up enforcing. `secure-boot-keys-<dir>` is the id systemd-boot gives each `loader/keys/<dir>`
  (`secure_boot_discover_keys()` in `src/boot/boot.c`). A one-shot entry stands in for the
  user's menu pick without any keystroke timing.
- **Verified 2026-11-20 on a `generate-disk --image localhost/krytis:sealed` disk**
  (`selfenroll-test --disk …` and `enroll-test`, both PASS). The ISO path couldn't be run
  that day: every sealed ISO install fails on an installer karg (#1717). `generate-disk`
  runs the same `bootc install` → `install_systemd_boot()` copy without kargs, so the
  loader.conf behaviour is the same.

**Testing trap this creates.** `boot-test` always boots a *copy* and never mutates
the source disk, so an install disk stays a first-boot disk no matter how many times
you test with it — every probe re-runs the `if-safe` path. If you read
`/boot/loader/loader.conf` from inside such a guest you will see
`secure-boot-enroll manual` and conclude it was in force during that boot. It was
not: the oneshot wrote it seconds earlier, long after the firmware handed off.

**Why no existing test caught it:** `mise run boot-test --secure` pre-enrolls the
varstore with virt-fw-vars, which bypasses `loader/keys/auto` completely. Nothing
in the repo had ever put a freshly installed disk in front of a *blank* varstore
until an ISO install did. Any future work on enrollment must test the
setup-mode-first-boot path explicitly; a passing `boot-test --secure` says nothing
about it.

**Test enrollment in isolation — no bootc, no ISO, no UKI.** `mise run enroll-test`
does this; the shape is worth knowing because it is how any future enrollment
question should be asked. A full install to reach one firmware decision is a
15-minute round trip, but the whole mechanism is an ESP with a signed loader and
three files, so build exactly that and boot it against a pristine varstore. QEMU's
VVFAT (`fat:rw:<dir>`) builds the filesystem from a directory, so no image, no
partitioning and no root are involved:

```bash
mkdir -p esp/EFI/BOOT esp/loader/keys/auto
cp systemd-bootx64.efi esp/EFI/BOOT/BOOTX64.EFI      # from the sealed image
cp {PK,KEK,db}.auth   esp/loader/keys/auto/
cp /usr/share/edk2/ovmf/OVMF_VARS_4M.secboot.fd vars.fd   # pristine = setup mode
qemu-system-x86_64 -enable-kvm -m 1024 -machine q35,smm=on \
  -global driver=cfi.pflash01,property=secure,value=on \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/ovmf/OVMF_CODE_4M.secboot.fd \
  -drive if=pflash,format=raw,file=vars.fd \
  -drive file=fat:rw:esp,format=raw,if=virtio \
  -display none -serial file:serial.log -daemonize -pidfile qemu.pid
```

8 seconds later the verdict is in `serial.log`, and it is unambiguous: a second
`BdsDxe: starting` after the enrollment reboot means the firmware loaded the signed
loader again — now with Secure Boot enforcing — and entered it; `failed to load …
Access Denied` means it refused it; and a single `BdsDxe: starting` with no
rejection at all is INCONCLUSIVE, because that first boot happened in setup mode and
enforced nothing. The loader's own menu, drawn immediately after the second one,
is what shows it ran rather than merely started, and it is now the only thing the
loader itself says — `mise run enroll-test` gates on exactly those two lines (§ The
`systemd-boot@` serial banner is a debug artefact). Then dump what actually landed
with `virt-fw-vars --input vars.fd --print` and check the db size against the table
above. Vary one input at a time — this is how #438 was isolated to the `.auth`
files rather than the disk, the installer, or the firmware configuration.

**Booting a sealed disk with enforcement genuinely off.** Not a workaround for the
bug any more — it is the only way to express "a machine that will never enrol",
because a setup-mode VM now *correctly* enrols krytis's keys on first boot and comes
up enforcing (and "keys enrolled, Secure Boot off" is not a state OVMF can
represent: it derives Secure Boot from PK presence, and `virt-fw-vars` has no
disable switch). So remove the enrollment trigger from the *copy* you boot, never
from the payload. The ESP is FAT, so this needs no root (same mtools technique as
the UKI byte-flip test above):

```bash
export MTOOLS_SKIP_CHECK=1
# ESP offset: first GPT partition entry's starting LBA × 512
OFF=$(python3 -c 'f=open("disk.raw","rb");f.seek(1024+32);print(int.from_bytes(f.read(8),"little")*512)')
mdeltree -i "disk.raw@@${OFF}" ::/loader/keys
```

With the trigger gone the same disk boots to `running` with `bootctl status`
reporting `Secure Boot: disabled (setup)` — which is how #371 demonstrated that a
sealed payload is still a valid non-secure-boot image.

For the opposite case — the fixed keys enrolling for real — no fixture surgery is
needed at all. Install from the sealed ISO, boot the disk against a pristine
`OVMF_VARS_4M.secboot.fd` with `smm=on`, and the whole chain runs itself:

```
BdsDxe: starting Boot0002 …            <- setup mode, nothing enforced yet
Enrolling secure boot keys from directory: \loader\keys\auto
Custom Secure Boot keys successfully enrolled, rebooting the system now!
BdsDxe: starting Boot0002 …            <- now enforcing, and it still starts
```

The `systemd-boot@…` and `systemd-stub@…` lines that used to follow each of those
are gone — they were EFI_DEBUG output, not part of a release build (§ The
`systemd-boot@` serial banner is a debug artefact) — so what the boot chain did is
read in-guest instead:

In-guest afterwards: `is-system-running` → `running`, `bootctl status` →
`Secure Boot: enabled (user)`, no failed units, `bootc status` booted image
`ghcr.io/starlit-os/krytis:sealed`. That is the acceptance criterion #438 was filed
for, on the real artifact rather than the isolated ESP.

## Microsoft's dbx has to be re-signed with our KEK — and unioned with ours


krytis enrols Microsoft's revocation list, but not Microsoft's copy of it. Their
published dbx is already an `EFI_VARIABLE_AUTHENTICATION_2` **signed by
Microsoft's KEK** — and krytis enrols only its own KEK plus Microsoft's *db* CAs.
Firmware accepts a `dbx` update only when a KEK it trusts signed it, so shipping
their file unchanged would produce an update every krytis machine rejects.


`mise run fetch-microsoft-dbx` therefore keeps the *payload* and discards their
signature. Both halves are committed, because both are used and they are not
interchangeable:


| File | What it is | Consumed by |
|---|---|---|
| `dbx.bin` | the upstream artifact verbatim, Microsoft-KEK-signed | `generate-ovmf-vars --set-dbx` (virt-fw-vars reads the `EFI_TIME` header; a bare ESL makes it fail with `month must be in 1..12`) |
| `dbx.esl` | the union of that payload, the previously committed list, and `files/dbx-extra-revocations/*.der` | `sign-efi-sig-list dbx …` in the Containerfile, re-signed with krytis's KEK |

`dbx.esl` legitimately revokes **more** than `dbx.bin` — it is not extracted from it.
That is deliberate; see below.


Source note: the list lived at `uefi.org/revocationlistfile` for years (those URLs now
403), moved to `github.com/microsoft/secureboot_objects` in 2024, and moved *again*
inside that repo in 2026-09 — `PostSignedObjects/DBX/amd64/DBXUpdate.bin` 404s. The
tree now carries `SignedByKEK2011/` (a `dbx_x64_Legacy` cumulative list plus one file
per later addition) and `SignedByKEK2023/dbx_x64.efiauth2` (a single cumulative list,
exactly Legacy + those increments). The task fetches the KEK2023 one because it is the
superset; which KEK signed it does not matter to us, since the signature is discarded
and the payload re-signed. Upstream's `PostSignedObjects/Readme.md` still documents the
pre-move layout, so read the tree, not the docs, when this breaks again.

**An upstream refresh can revoke *less*, and a binary diff will not tell you.** That
move did not only relocate the file, it pruned it: 443 hashes in what #446 committed,
289 in the new Legacy list, 297 in the union of every dbx artifact Microsoft now
publishes. Every list is plain SHA256 (`SignatureSize` 48) — no SVN or SHA384 list
hiding the difference. Taking upstream verbatim would have un-revoked 154 hashes: the
#446 staleness hazard running backwards.

So `fetch-microsoft-dbx` merges rather than replaces (#755):

- `dbx.esl` = committed entries, in their existing order, plus upstream entries not
  already present. Regression is impossible by construction; the task re-parses what it
  is about to write and aborts if any committed digest is missing.
- Append-only ordering means an unchanged upstream reproduces the file byte for byte —
  the task is a no-op, not a reshuffle — and a real update reads as an append.
- It prints `upstream no longer publishes N of the M committed revocation(s)` whenever
  upstream shrinks, so a prune is visible in the job log instead of buried in a blob.
- A signature list type it cannot merge (SVN, SHA384) is fatal, never silently dropped:
  `Microsoft has changed the dbx format … update the task deliberately`.


**`dbx` entries are hashes, not certificates.** A revocation is 16 bytes of owner GUID
plus a 32-byte SHA-256 digest, so `SignatureSize` is 48 and there is nothing for
openssl to parse. Any tooling that assumes X509 will report a `dbx` as corrupt —
`scripts/parse-efi-auth.py` handles both. Note which mode you want: the default treats
its argument as an `.auth` and reports per list (`dbx.bin` → `291 revoked sha256 image
hash(es)`), while `--count-esl` reads a bare signature list and prints a total entry
count (`dbx.esl` → `447` = 445 hashes + the 2 local x509 revocations). Pointing the
default mode at a bare `.esl` reports `would enrol nothing` — that is the wrong mode,
not a corrupt file. The CI job uses `--count-esl` for the PR title.
The build-time `assert_esl` check happens to
work unchanged, since 48 > 16.


**systemd-boot does enrol `dbx` from `loader/keys/auto`** — verified, not assumed, and
the reason `enroll-test` now asserts it. A missing `dbx` fails nothing on its own; the
machine just quietly trusts every binary Microsoft has revoked, which is why the
assertion exists rather than a printed line someone might skim past.


**#757 tightened that assertion from a byte-count floor to a byte-exact match.**
`>=100 bytes` is "non-empty", not "complete": the #755 union-split regression this
guard exists to catch — dropping 154 of 445 hashes — still leaves ~14KB, two orders of
magnitude past the floor. `sign-efi-sig-list` wraps its input ESL as the payload
verbatim (no re-sort, no dedupe), so the enrolled `dbx` blob is provably byte-identical
to `files/microsoft-uefi-certs/dbx.esl` when nothing has gone wrong — `enroll-test` now
asserts exactly that (23304 bytes, 447 entries as of #755). That also catches drift no
other check would: a bad merge, a hand-edited `dbx.esl`, or a Containerfile change that
signs the wrong file. `generate-ovmf-vars`'s upstream-`dbx.bin`-fallback warning was
hardened the same way — it now runs `--count-esl` on both files and prints the live
delta instead of a number hardcoded at #502 (`2` certificates) that had silently gone
two orders of magnitude stale by the time #755 shrank `dbx.bin` by another 154 hashes.


Staleness is the live hazard: Microsoft adds revocations on their own schedule.
`track-bst-sources.yml`'s `track-microsoft-dbx` job refreshes the pair and opens a PR
titled with the delta. Re-run `mise run seal-uki && mise run enroll-test` before
merging one — the digest changes, so the sealed image must be rebuilt anyway.

### Proving a revocation is enforced needs a binary `db` would otherwise trust (#534)

`mise run dbx-check <binary>` computes the PE Authenticode SHA-256 and reports whether a
dbx revokes the image, by hash or by an X509 entry matching a certificate in its PKCS#7
signature. `--dbx` takes the committed `.esl`, a signed `.auth`, or the firmware's live
efivar (4-byte attribute prefix). The digest reproduces `pesign --hash` exactly: Ubuntu
`shim-signed` 1.58's `724de684…` and `dbffd70a…`, recorded in #534 from pesign. It avoids
pesign's own trap of printing the digest glued to the input path with no separator.

Three things that are not obvious when sourcing a T4 step-6 candidate:

- **Current distro media is never revoked**, by construction: distros do not ship
  binaries firmware refuses. Ubuntu's `shimx64.efi.signed.previous` is the tempting
  one and is not in dbx.
- **Microsoft's `dbx_info_msft_latest.json`** (`microsoft/secureboot_objects`,
  `PreSignedObjects/DBX/`) maps every revoked hash to company, filename and often a
  source ("found in CentOS-7-x86_64-DVD-1511.iso"). Start from that, not from guessing
  pre-BootHole media. It surfaced CentOS 7.2's shim, still on
  `vault.centos.org/7.2.1511/os/x86_64/EFI/BOOT/BOOTX64.EFI`, revoked by hash and signed
  `MS Windows UEFI Driver Publisher` → `MS Corporation UEFI CA 2011`, the chain step 5
  showed loading.
- **"Revoked" alone does not make a valid candidate.** A bionic-era
  `grubx64.efi.signed` reports `REVOKED by signer cert … Canonical Ltd. Secure Boot
  Signing` (the #502 entry), but the firmware would refuse it anyway, since Canonical's
  CA was never in `db`. Only shim enforces those two X509 entries. A step-6 pass needs a
  binary whose issuer *is* in `db`, so the refusal can only come from dbx.

The CentOS hash is in every dbx krytis has shipped, from the first committed
`dbx.esl` (2026-08-02, 443 hashes, no X509) onward. So a refusal proves the firmware
*enforces* dbx; it does not prove the enrolled dbx is *current*. `enroll-test`'s
byte-exact match (#757) covers currency. This matters on the #535 ThinkPad: its live dbx
efivar, minus the 4-byte attribute prefix, was byte-identical to that first `dbx.esl`
when checked on 2026-10-01. Enrollment is one-shot, so neither #502's two certificate
revocations nor #755's union reached it that way. `mise run dbx-append` (below) brought it
to 445 hashes + 2 X509 on 2026-10-14.

### Updating an enrolled machine's dbx is a KEK-signed append (#1060)

`loader/keys/auto` is read only in Setup Mode (G-4 in `docs/design/secure-boot-testing.md`).
fwupd cannot help either: LVFS dbx updates are signed by Microsoft's KEK, which enrollment
replaced, and fwupd reports `UEFI dbx` with `Update Error: No vendor ID set`. What does
work is the write fwupd makes, signed with our own KEK. The runbook is
`docs/secure-boot-enrollment.md` § Updating `dbx` on an already-enrolled machine. These
are the non-obvious parts, found while building `mise/tasks/dbx-append`. Each "measured"
result is from the #535 ThinkPad (`21HES06C1G`, UEFI N3QET52W 1.52) on 2026-10-14:

- **What gates the write is User Mode, not enforcement.** The firmware checks the KEK
  signature whenever PK is enrolled (`SetupMode=0`), whatever `SecureBoot` reads.
  Measured with the machine at `SecureBoot=0 SetupMode=0`: a delta signed by a throwaway
  key was refused with `EACCES` (the kernel's mapping of `EFI_SECURITY_VIOLATION`), and
  dbx stayed byte-identical. The KEK-signed `.auth` was accepted. Applying with
  enforcement off and turning it on afterwards keeps the dbx change and the
  boot-under-enforcement check as separate steps.
- **`sign-efi-sig-list -a` writes an all-zero `EFI_TIME` unless `-t` is given**
  (`/* for append update timestamp should be zero */` in efitools' `sign-efi-sig-list.c`).
  The UEFI spec (§8.2 `SetVariable()`) skips the newer-timestamp check for
  `APPEND_WRITE`. Instead, `dbx-append` passes `-t "2010-03-06 19:17:21"`, which is the
  `EFI_TIME` of Microsoft's own appends (`files/microsoft-uefi-certs/dbx.bin`) and so the
  shape every OEM firmware already accepts from Windows Update. Measured: accepted, even
  though the enrollment `.auth` (signed with the 2026 build time) set a later timestamp.
- **A full write can be replayed, so the sealed `.auth` times must be ordered (#1582).**
  Since #1582 every sealed `.auth` carries `EFI_TIME` = `max(committer time of HEAD,
  files/secure-boot/efi-time-floor)` (`resolve_seal_epoch` in `mise/lib/seal-inputs.sh`).
  Why that is safe, step by step:
  - In User Mode a full (non-append) write needs a strictly later `EFI_TIME` than the
    stored one (UEFI §8.2). So an older KEK-signed `db.auth` or `dbx.auth` whose time is
    later than the stored one's can be written again by anyone who has the file. Nothing
    else about the old file needs to be valid beyond its signature. A replayed `dbx.auth`
    rolls back revocations, which is the damaging case.
  - Commit time on `main` doesn't go backwards. `main` takes only GitHub merge commits, so
    `HEAD`'s committer time is GitHub's clock at the merge, and the ruleset "Main"
    requires PRs and has no bypass actors (checked 2026-12-12 with
    `gh api repos/starlit-os/krytis/rulesets/18107161`), so nobody can push a commit with an earlier
    time. A branch's `HEAD` or a re-run of an old commit has no such guarantee.
  - Only the tip of `main` publishes, and the `krytis-publish` concurrency group
    serializes runs. So published times don't go backwards either. Two guards make that
    true. In CI the gate job from #2053 (`docs/skills/signing.md`) refuses anything but the
    tip. `mise run push --sealed` refuses outright unless `GITHUB_ACTIONS=true`, and in CI
    it also requires `GITHUB_REF=refs/heads/main`, `HEAD` equal to `GITHUB_SHA` and
    unmodified tracked seal inputs. It checks all of this before anything is sealed or
    pushed, and the error names #1582. Only `publish.yml`
    publishes sealed images. An earlier local guard (a clean tree at `origin/main`'s tip,
    re-checked before each push) could not close one race: a CI run passes its gate at
    commit A and is still building when a local push publishes the newer commit B, and the
    CI run then promotes A, moving `:sealed` and its `EFI_TIME` backwards. So the local path
    is disabled instead of narrowed. Seal locally with `mise run seal-uki` for tests and
    `build-iso --sealed`, which push nothing. The `repro_test` dispatch uses its own
    concurrency group (`krytis-publish-repro`) because it publishes nothing.
  - `efi-time-floor` covers the transition. Images published before #1582 were signed
    with the wall clock of the seal, which is later than their commit time. The floor
    has to be at least as late as the newest such time, so that a commit-time-stamped image
    isn't older than one already out. The rotation rule below keeps it so. Equal times can't replay over each other: the write needs
    a strictly later time.
  - `dbx-append` is unaffected because it uses the 2010 `APPEND` time above, which the
    firmware doesn't compare.
  - **The rotation rule.** When a rotation or a manual signing needs a time that must beat
    everything published, use `max(wall clock, EFI_TIME_FLOOR, newest published
    EFI_TIME) + 1`, and the same change must raise `files/secure-boot/efi-time-floor` to
    the time it used. Otherwise a later seal from an older commit stamps a time below the
    one you published.
- **`-g` sets the variable's *vendor* GUID, not the signature owner**, whatever its help
  text says (`str_to_guid(argv[2], &vendor_guid)`). For `PK`/`KEK`/`db`/`dbx` the variable
  name overrides it right after option parsing, so it has no effect. Signing all four with
  and without `-g` at a fixed `-t` gives byte-identical `.auth` files, while a
  non-special name does change. The Containerfile stopped passing it in #1242. Owner GUIDs
  come from the ESL (`sbsiglist --owner`).
- **Signing is deterministic.** efitools signs with no authenticated attributes, so there
  is no signing time, and the timestamp is fixed. The same delta signed twice gave the
  same sha256. A re-signed `.auth` is identical, not merely equivalent.
- **The `.auth`'s `CertData` is a bare PKCS#7 `SignedData`, with no `ContentInfo`
  around it.** `openssl pkcs7`/`smime` refuse it with `wrong tag`. Wrap it in
  `SEQUENCE { OID 1.2.840.113549.1.7.2, [0] EXPLICIT <SignedData> }` first. Then
  `openssl smime -verify -binary -noverify -inform DER -content <bundle>` checks it, where
  the bundle is `"dbx"` in UTF-16LE (no NUL) ‖ the `d719b2cb-…` GUID ‖ `u32 attributes
  (0x67)` ‖ `EFI_TIME` ‖ payload. `dbx-append` runs this check before every write.
- **efivarfs turns each `write()` into one `SetVariable()`**, so the 4-byte attribute
  prefix and the whole `.auth` must go in a single write, on an fd opened without
  `O_TRUNC`. `cat`/`tee` may split it. **Don't use `dd` on krytis either:**
  `/usr/bin/dd` is uutils (0.12.0), which seeks the output even at offset 0. efivarfs
  files cannot seek, so `dd bs=<size> count=1 conv=notrunc` dies with
  `failed to seek in output file: Illegal seek` before writing anything. That is a local
  error that looks like a refusal, and it would make a reject-test "pass" with the
  firmware never asked. `dbx-append` does a single `os.write()` as root and separates a
  failed `write()`, which is the firmware's answer, from any other failure. The `dbx` file
  is `chattr +i` by default, and the task restores that afterwards.
- **fwupd's `dbxtool -a` is a thin wrapper around the same write** (attributes `0x67`,
  verified in `plugins/uefi-dbx/fu-dbxtool.c`). Its two guards are an already-applied
  check and a scan of the ESP for binaries the update would revoke. It needs `-f` when
  it can't find a mounted ESP, which turns both guards off. That was the case on every
  LUKS install until #1328 (§ The ESP's systemd-boot is updated by systemd, not bootc).
  Whether fwupdtool now runs without `-f` through the `/boot` automount hasn't been
  checked.
  `dbx-append apply` re-implements both. The ESP scan reads `EFI/` with `mcopy` straight
  off the partition named by `LoaderDevicePartUUID`, so the ESP is never mounted, and it
  refuses if any `.efi` there would be *newly* revoked.
- **The append carries the delta, not the whole `dbx.esl`.** The spec says firmware drops
  `EFI_SIGNATURE_DATA` already present on an append. Measured: re-sending the same
  4-entry `.auth` with `--force` was accepted and left dbx byte-identical, so this firmware
  dedupes. Sending the delta still bounds the cost on firmware that does not: ~2 KB
  instead of doubling `dbx` with all 447 entries. The price is that a delta `.auth` is
  specific to the dbx it was diffed against. `sign --against` takes a copied efivar, since
  the dbx and KEK efivars are world-readable.
- **An updated machine's dbx is entry-equal to `dbx.esl`, not byte-equal.** The firmware
  stores each appended signature list as is, after the existing ones, and merges nothing.
  The ThinkPad's lists are SHA256×443, SHA256×2, X509, X509: 23332 bytes of payload
  against `dbx.esl`'s 23304, with the difference being the extra list header. The
  original 21292 bytes are an unchanged prefix. `enroll-test`'s byte-exact match holds
  only for a fresh enrollment. Compare an updated machine by entries (`dbx-check
  --dbx <efivar>` counts, or `dbx-append sign` reporting nothing to append), not by
  `cmp`.
- **Append only adds entries.** Removing a bad entry needs a full replacement with a newer
  timestamp, or clearing keys and re-enrolling. Re-enrolling writes the `dbx.auth` in the
  ESP's `loader/keys/auto/`, which is the one the machine was *installed* with, because
  `bootc upgrade` never rewrites it. #447 decided against OS-side replacement writes
  (`docs/secure-boot-enrollment.md` § The keys never rotate (#447)), so clearing keys
  and re-enrolling is the only way.

## The ESP's systemd-boot is updated by systemd, not bootc

Measured for #1328 on 2026-11-02. bootc v1.17.3 never writes `EFI/systemd/` or
`EFI/BOOT/`. `install_systemd_boot()` (`bootctl install`) runs only at install time.
`bootc upgrade` / `switch` → `do_upgrade()` → `setup_composefs_uki_boot(Upgrade)` writes
the UKI to `EFI/Linux/bootc/`, the addons and `loader/entries`, nothing else.

The loader is refreshed by systemd's own **`systemd-boot-update.service`** (enabled by
`90-systemd.preset`), which runs `bootctl --variables=no --graceful update` early on
every boot. After an upgrade, that is the *next* boot, running the new deployment's
bootctl against the new `/usr/lib/systemd/boot/efi/systemd-bootx64.efi`, the binary
the Containerfile signed. Measured with `mise run upgrade-test --keep` on a
`generate-disk` install (plain btrfs, no LUKS), switching from
`26.08.202610111750-sealed` (systemd-boot 261.3) to `26.08.202611011748-sealed` (262.1).
Both `EFI/systemd/systemd-bootx64.efi` and `EFI/BOOT/BOOTX64.EFI` went from 261.3 to
262.1, byte-identical to the new image's signed binary, and the firmware accepted it
under enforcement. The old loader was kept as `EFI/systemd/systemd-boot-fallbackx64.efi`,
which is v262 bootctl's update rotation (`src/bootctl/bootctl-install.c`). That fallback
file shows the boot-time unit did the copy, not bootc.

Two limits apply even when it works:

- **The update is version-gated.** `version_check()` skips a loader whose version in
  place is equal or newer, and `--graceful` turns the skip into exit 0. A same-version
  re-sign never reaches an installed machine. That's acceptable because #447 decided
  krytis's keys never rotate, so a re-sign never has to propagate. The gate also stops a
  rollback from downgrading the loader. Since #1822 the ESP has a second owner, below.
- **It only acts when `/EFI/systemd/` is non-empty.** That holds for bootc installs.

**On a LUKS root it never ran, until `config/esp-automount.bst`.** The unit logged
`Couldn't find EFI system partition, skipping.` and exited 0, so nothing flagged it. On
`adora` (ThinkPad, FIDO2 LUKS, image `26.08.202611011748`) the firmware still boots
systemd-boot **260.2** from `\EFI\BOOT\BOOTX64.EFI` (`bootctl status`) while the image
ships 262.1. Nothing mounts the ESP there: `boot.automount` is `not-found`. The cause,
read from source (a root-run `SYSTEMD_LOG_LEVEL=debug
/usr/lib/systemd/system-generators/systemd-gpt-auto-generator` would show it directly
and has not been run):

1. bootc's initramfs (`crates/initramfs/src/lib.rs`) symlinks
   `/run/systemd/volatile-root` to the device under `/sysroot`. On LUKS that is
   `/dev/block/253:0`, the dm-crypt mapping (`readlink` on `adora`).
2. systemd v262's `blockdev_get_root()` (`src/shared/blockdev-util.c`) takes
   `volatile-root` **as is**. Only its other branch (`get_block_device_harder`) traces
   dm-crypt to the backing partition.
3. `systemd-gpt-auto-generator`'s `enumerate_partitions()` dissects the dm device. It has
   no GPT, so it returns `-ENOPKG` silently, and no ESP mount is generated.

On a plain root, `volatile-root` names the partition, the generator finds the disk's
GPT, and `boot.mount` ("EFI System Partition Automount") appears in the boot log.

**The fix is `config/esp-automount.bst` (#1328):** a generator,
`/usr/lib/systemd/system-generators/krytis-esp-automount-generator`, that writes the
units gpt-auto would have written: `boot.mount` and `boot.automount`, same options
(`fmask=0177,dmask=0077,…,noexec,nosymfollow`), same 120 s idle timeout, same fsck
dependency, same choice of `/boot` and then `/efi`. It targets the partition named by
`LoaderDevicePartUUID`, and it does this only when `volatile-root` is a device-mapper
device. Plain roots keep gpt-auto's own units. Its units go to the normal generator
directory and gpt-auto's to the late one, so if systemd ever fixes
`blockdev_get_root()` the two overlap harmlessly. It's the generator and not a drop-in
for `systemd-boot-update.service` so that everything else looking for `/boot`
(`bootctl status`, fwupd) sees the same ESP on LUKS as on plain installs. That those
tools then behave is expected but not measured.

Measured 2026-11-02 with **`mise run esp-update-test`**, the regression gate:
- A sealed image carrying the generator, installed through the ISO to an encrypted root
  (`mise run luks-install-test --keep`), booted with `Set up automount boot.automount`
  and `Mounted boot.mount - EFI System Partition Automount` in its boot log.
- With systemd-boot 261.3 planted on both loader paths of a copy of that disk, one boot
  brought both back to the image's 262.1, byte-identical to the image's binary.

The gate runs without Secure Boot, because `boot-test` can only answer the LUKS prompt
by injecting `console=ttyS0` through systemd-stub, which the stub refuses under
enforcement. It boots with `boot-test --reuse-disk --in-place`. Without `--in-place`,
`boot-test` boots a reflinked copy, and the update lands on a disk the gate never reads.
The first version of this gate fell into exactly that and reported a false FAIL.

Anything else that has to rewrite the loader, or check it, must still find the ESP
from `LoaderDevicePartUUID` itself and not rely on `/boot` or `/efi` being mounted.
`dbx-append`'s ESP scan already reads the ESP with mtools that way.

**Two owners on the ESP since #1822** (systemd v262 `src/bootctl/bootctl-install.c`).
`bootctl update` refreshes `\EFI\systemd\systemd-bootx64.efi`. It skips an existing
`\EFI\BOOT\BOOTX64.EFI` it identifies as another loader (shim), but it enumerates sibling
`.efi` files in `\EFI\BOOT\` and refreshes `\EFI\BOOT\grubx64.efi`, which identifies as
systemd-boot; that's harmless, the content is the same signed file. Then
`krytis-secure-boot-update.service` (`After=systemd-boot-update.service`) puts shim at
`\EFI\BOOT\BOOTX64.EFI`, keeps the A/B slots `\EFI\krytis\{a,b}\` and the
`StarlitOS Krytis` boot entries, and never touches `\EFI\systemd\`.
`mise run esp-update-test` checks both owners after one boot.

**How `update` keeps a bootable entry through a failure.** Two rules, both covered by
`mise run secure-boot-chain-test`:
- It creates the new `StarlitOS Krytis` and `(previous)` entries before deleting the old
  ones. An `efibootmgr -c` that fails then leaves the old entries in place, so the
  firmware still has a path to a loader.
- If `BootCurrent` is this ESP's `StarlitOS Krytis (previous)` entry, the user picked the
  older slot at the firmware menu, most likely because the newer one doesn't boot.
  `update` keeps that running slot as `(previous)` and rewrites the other one. Choosing
  the slot from the `StarlitOS Krytis` entry alone would overwrite the one slot known to
  boot.

## SBAT and shim updates (#1822)

*Shipped with #1822 part 1, 2026-12-02. Shim is in the image but not yet on the ESP.*

**What carries SBAT.** Checked with `pefile` on the built image (2026-12-01/02):

| Binary | Records |
|---|---|
| `shimx64.efi`, `mmx64.efi` (Fedora 16.1-7) | `shim,4`, `shim.rh,3`, `shim.redhat,3`, `shim.fedora,3` |
| `systemd-bootx64.efi` | `systemd-boot,1`, `systemd-boot.gnome-os,1` (systemd 262.2) |
| `linuxx64.efi.stub` (so every UKI) | `systemd-stub,1`, `systemd-stub.gnome-os,1` |

The systemd records come from gnome-build-meta's systemd build, not from krytis. A
systemd or gnome-build-meta bump could drop or change them. `scripts/sbat-check.py` runs
in both seal steps (`Containerfile` on the signed systemd-boot, `Containerfile.seal-uki`
on the UKI). Following shim 16.1's parser (rhboot/shim `sbat.c`), it fails the seal
unless:
- the first record is the `sbat,1` header
- every record has six non-empty fields (shim rejects an empty field in any column)
- every generation is ASCII digits fitting a UINT16
- the component record is present
- the vendor record is present. That one is Krytis's own packaging rule, not a shim
  requirement.

It can't tell whether a generation is still at or above the `SbatLevel` a given machine
enforces. That's revocation policy, which shim applies at boot.

**Who enforces what.** Shim applies its SBAT policy (`SbatLevel`, rhboot/shim
`SbatLevel_Variable.txt`) to what it loads. Firmware applies `dbx` to shim itself. An
SBAT revocation of `systemd-boot` or `systemd-stub` generation 1 would need a systemd
built with a higher generation, which only gnome-build-meta can provide. A revocation of
`shim` generation 4 needs a newer Fedora shim.

**How a shim bump is noticed.** `core/fedora-shim.bst` pins a Koji RPM by SHA-256. No
`tarball-update` provider fits Koji, and a shim bump changes what Secure Boot trusts, so
the element is `PINNED` in `mise/tasks/update-path-check`, and #1850 is where Bodhi
releases and SBAT revocations are watched. Pin only Bodhi-pushed builds: Koji
garbage-collects untagged ones.

**The public db certificate lives in the repo** (`files/secure-boot/krytis-db.cer`,
installed by `config/secure-boot-cert.bst`; owner decision, 2026-12-02). The sealed stage
`cmp`s it against the signing certificate, so a rotation (#447) that forgets to
regenerate it fails the seal rather than shipping a certificate MokManager would enroll
uselessly. `Containerfile.seal-uki` gets its own `db_key`/`db_crt` secrets, so it also
`sbverify`s the UKI against the image's `krytis-db.cer`: a phase-2 run given a different
key than phase 1 fails there too (checked 2026-12-04 by sealing with a throwaway key:
the first `sbverify` passed, the second failed the build).

## The shim chain on a real install, and MokManager in a VM (#1822)

*Found implementing #1822 part 2, 2026-12-02/03, shim 16.1-7, edk2 `OVMF_CODE_4M.secboot.fd`.*

- **bootc doesn't name the UKI after the image.** A composefs install puts it at
  `EFI/Linux/bootc/bootc_composefs-<digest>.efi`; `/boot/EFI/Linux/krytis.efi` exists only
  inside the sealed image. A `ConditionPathExists=` on the image's name never matches, and
  the unit is skipped without a word on the console. `krytis-secure-boot` treats a target
  as sealed when every UKI under `EFI/Linux/` verifies, and its unit uses
  `ConditionDirectoryNotEmpty=/boot/EFI/Linux`.
- **`/boot` is an automount, so `findmnt --target /boot` names `systemd-1`.** List the
  mountpoint's sources (`findmnt -nr -o SOURCE --mountpoint /boot`) after touching the
  directory, and take the `/dev/` one.
- **MokManager deletes `MokNew` from NVRAM the moment it starts** (`check_mok_request` in
  `MokManager.c`), keeping it only in memory. A MokManager session that ends without
  enrolling loses the request; only `MokAuth` is left, and the menu then offers
  "Reset MOK" instead of "Enroll MOK". After the default 10-second countdown runs out,
  MokManager continues the boot unenrolled. So `krytis-secure-boot enroll` runs
  `mokutil --timeout -1` after `--import`, as Dakota's `dakota-secure-boot` does:
  `draw_countdown()` returns at once for a negative timeout, and MokManager waits on its
  menu.
- **MokManager draws to the serial console too** (OVMF puts the serial terminal in ConOut
  and ConIn), so `scripts/mokmanager.py` reads its screens as text. The password box
  (`get_password` → `console_print_box_at`) doesn't come through as text.
- **Answering MokManager in a VM resets the guest.** After a keypress (serial or the
  emulated keyboard, with or without VGA, at every timing tried), the next screen starts
  to draw and the guest requests a clean reset: QEMU `-d cpu_reset` logs a second CPU reset
  and no triple fault, and `-no-reboot` exits. One early run got through to the
  confirmation and couldn't be reproduced. Release OVMF writes nothing to the 0x402 debug
  port, so the cause is open. `mise run shim-boot-test` therefore proves only that a queued
  request reaches MokManager (`mok-prompt`), seeds the MOK with `virt-fw-vars --add-mok`
  for the rest, and leaves the real enrollment to `--leg manual-mok`, for a person. A
  person answering through VNC got through Enroll MOK → password → Reboot without a reset
  (2026-12-03, `manual-mok: PASS`), so the reset is tied to how the automated driver
  sends keys, not to MokManager under QEMU as such.
- **`manual-mok` shows MokManager in a browser tab, not a QEMU window.** melog's QEMU is
  built with only the `none` and `dbus` displays and no VNC server, so the leg runs the
  same QEMU command inside the pinned `qemus/qemu` image with `-vnc …,websocket=5700` and
  serves that image's noVNC on port 6080. QEMU's websocket server answers only on `/` and
  returns 404 for any other path, while noVNC asks for `/websockify` by default. Without
  `path=` (empty) in the `vnc.html` URL, noVNC sits in a connecting/reconnecting loop and
  never reaches the VM. Check with `curl -i` and the four websocket upgrade headers against
  `http://127.0.0.1:5700/` (101) and `/websockify` (404).
- **A missing MOK is visible on serial:** shim prints `Verification failed: (0x1A)
  Security Violation` after the countdown. That's the rejection evidence the negative
  legs look for.
- **`mokutil --list-new` prints nothing when no request is queued.** The image's mokutil
  has a "%s is empty" string, but with no `MokNew` variable at all it printed an empty
  line (2026-12-04, an unsealed install in the live VM). Grepping for "MokNew is empty"
  therefore fails on exactly the case it means to pass. Use `krytis-secure-boot status`'s
  `mok_pending` for "nothing queued", as `scripts/iso-assert-secure-boot-install.sh`
  does.
- **`esp-update-test --old-image` must be a signed tag.** The host's `policy.json` requires
  a signature for `ghcr.io/starlit-os/krytis`, and tags from before image signing
  (`26.08.202610111750-sealed`, `26.08.202611011748-sealed`) fail `podman pull` with "A
  signature was required, but no signature exists". The default is
  `26.08.202611090934-sealed` (systemd-boot 262.1, checked 2026-12-03), which pulls and is
  older than 262.2. When the image's systemd-boot moves past it, pick a newer signed tag
  whose `#### LoaderInfo` is still older than the image's.

## The sealed ISO's live UKI and what it must match (#1822)

*Found implementing #1822 part 4, 2026-12-04.*

- **The live UKI is signed at publish, not at ISO assembly.** `mise run seal-live-uki
  --attach` (publish.yml, after cosign signs the sealed digest, before `:sealed` moves)
  attaches `krytis-live.efi` as an OCI referrer of type
  `application/vnd.starlit.krytis.live-uki.v1`, so `build-iso` never needs the db key.
- **The db key never goes into the payload image's container (#1998).** Until #1998,
  `seal-live-uki` ran `ukify --secureboot-private-key` inside the image it was signing
  for, with the boot-keys directory mounted, so a compromised build input could read the
  production key at publish. Now the image only hands over files (`podman cp` of the
  sealed UKI, `vmlinuz`, `os-release`; the kernel version is the sealed UKI's `.uname`)
  and runs two keyless steps: `live/Containerfile`'s dracut stage and
  `live-uki-id.py compute`/`check` over its module tree. `ukify`, the EFI stub,
  `systemd-sbsign`, `sbverify` and `sbat-check.py` run in `bst shell iso/tools.bst`,
  the same split as `seal-seed-live-uki` (#1997). The key copy lives in a 0700
  `mktemp` under the checkout's `output/` (container-mode `bst shell` only mounts the
  checkout) and is deleted right after signing. Any new task that signs with the db
  key follows this pattern: never `podman run <image-being-signed>` with a key mounted.
- **Files from the image are data, but a symlink is a pointer.** `podman cp` copies a
  symlink as a symlink. One named `vmlinuz` or `initramfs.img` pointing at
  `keys/db.key` resolves inside the `bst shell` mount, and `ukify` would embed the
  private key in the published UKI (Codacy on #2007). Both live UKI tasks therefore call
  `require_plain_files` (`mise/lib/boot-keys.sh`) on the sealed UKI before the host
  parses its `.uname`, and on all of `${WORK}` after the last copy out of
  the image, including the dracut stage's output, and before the key copy exists. A new
  signing task that copies image files next to a key does the same.
- **Resolve the payload to its image ID once, and give every tag a per-run name.**
  `seal-live-uki` used to `podman create`, `podman tag` and `inspect` the `--image`
  name separately and tag it as a fixed `localhost/krytis:live-uki-source`, so a tag
  moved mid-run (or a second run) could pair one image's kernel with another's
  identity (Codacy on #2007). Both tasks now keep `IMAGE_REF` for messages and use the
  ID everywhere else; `seal-live-uki`'s source tag, initramfs image and container carry
  the work directory's random suffix and are removed on exit.
- **A PE section name is at most 8 bytes.** `.krytisid` (9) can't exist; the identity
  section is `.krytis`. Check any new `ukify --section` name's length.
- **Identify the payload by its config digest, not its manifest digest.** The image ID
  (`podman image inspect --format '{{.Id}}'`, = the manifest's `config.digest`) survives
  `push` and `build-iso`'s gzip re-layout; the manifest digest changes with compression.
- **Leave `initramfs.img` out of the module-tree digest.** The live container overwrites
  `/usr/lib/modules/<uname>/initramfs.img` with its Debian dracut one, so it never
  matches the payload's. Everything else under the module tree hashes the same in
  `:latest`, `:sealed` and the live container (checked 2026-12-04, 6610 files), which is
  what lets an ISO whose live root comes from unsigned `:latest` boot a UKI built from
  `:sealed`. `scripts/live-uki-id.py` computes and checks it.
- **`ukify --sign-kernel` embeds a signed copy of the kernel,** so `.linux` never equals
  the squashfs's `vmlinuz`; the section records the unsigned original's SHA-256.
- **The live cmdline lives in `live/src/live-cmdline.sh`** and is shared by the unsealed
  BLS entry, Ventoy's `loopback.cfg` and the signed UKI's frozen `.cmdline`. Change it
  there, and a sealed ISO only picks it up from the next publish.
- **The ISO's `grubx64.efi` must come from the payload, not the live root.** The live
  container's `systemd-bootx64.efi` is Debian's, unsigned; only the sealed image's copy
  is Krytis-signed (`sbverify` on `:latest`, `:sealed` and `krytis-installer`,
  2026-12-04). `scripts/iso-secure-boot-files.sh` takes shim, mm, the certificate and
  systemd-boot from the payload image and checks them there, before the ~20-minute
  squashfs step.
- **`build-iso --sealed` finds the live UKI through the payload's `RepoDigests`.** A
  pulled image records the manifest digest it was pushed as, and that's where publish
  hung the referrer (`oras discover --artifact-type
  application/vnd.starlit.krytis.live-uki.v1`, filtered by the
  `dev.starlit.krytis.live-uki.payload-config` annotation). A local `seal-uki` image
  has no `RepoDigests`, so it needs `--seal-live-uki`. A `:sealed` published before
  this shipped has no referrer either: `build-iso.yml`'s sealed run fails until the
  next publish attaches one.
- **The host needs no `objcopy` to read a UKI.** `scripts/live-uki-id.py section <uki>
  <name>` reads a PE section directly; `verify-iso-payload` reads both EFI locations
  without root through `scripts/iso-efi-layout.py` (Joliet reader + mtools), and runs
  `sbverify` inside the payload image against the payload's own certificate.

### Booting the sealed ISO with Secure Boot on (`mise run live-shim-boot-test`)

*Found 2026-12-05, shim 16.1-7, edk2 `OVMF_CODE_4M.secboot.fd`, factory Microsoft keys.*

- **Shim's refusal waits for a key.** With no MOK, shim draws an `ERROR` box
  ("Verification failed: (0x1A) Security Violation") with an OK button and stops there.
  Only after ENTER does it print "Failed to load image: Security Policy Violation" and
  start MokManager. A test that waits for MokManager without pressing OK times out.
- **With nothing queued, MokManager opens on a 10 s countdown,** and the countdown
  ("Booting in N seconds") is the only text of it that reaches the serial log. If it runs
  out, MokManager continues the boot and shim refuses again, so a user who ignores it
  just gets the same screens on every boot, and nothing is enrolled.
- **"Enroll key from disk" lists one volume, `ESP`:** the El Torito image
  (`EFI/efi.img`, `mkfs.fat -n ESP` in `live/src/build-iso.sh`). Firmware can't read
  ISO9660, so the certificate on the ISO root is only for tools that copy the files to
  FAT. Enrolling it needs no password (unlike a queued `mokutil --import`).
- **MokManager's first keypress still resets an automated guest,** here SPACE in the
  countdown (part 2's quirk, § The shim chain on a real install). The enrollment is
  proven by `--leg manual-from-disk` (a person through noVNC; PASS 2026-12-05), and the
  automated legs stop at the countdown.
- **The live session's serial marker is `login:`.** systemd prints unit names on the
  serial console, so "Reached target Graphical Interface" never appears, and the live
  image has no `KRYTIS_LIVE_READY` (that marker is Dakota's; `iso-boot-live` still greps
  for it). The kernel's "Secure boot enabled" line says what it booted under.
- **The ISO-root copy is tested as a FAT disk** holding those files, given
  `bootindex=0` ahead of the CD; OVMF's `BdsDxe: starting …` line on serial shows
  which device booted.

## A sealed UKI's frozen cmdline breaks every installer that expects to inject kargs

A UKI measures and signs its kernel cmdline *inside* the image. Nothing at install time
can add to it — no `rd.luks.uuid=`, no `rd.luks.name=`, no `root=`. That is the point of
a UKI, and it quietly invalidates the standard way installers configure an encrypted
root.

This shipped as an unbootable LUKS install (#473): plymouth splash, no passphrase
prompt, ~90 s on `dev-gpt-auto-root.device`, then emergency mode — unreachable, because
bootc images ship root locked and `sulogin` refuses. The splash is what made it look
like a prompt problem; it was a *device* timeout.

The chain, and why each link is load-bearing:

1. `hostonly=no` means no `/etc/crypttab` in the initrd, so nothing enumerates volumes.
2. The cmdline is frozen, so `rd.luks.uuid=`/`rd.luks.name=` cannot be supplied either.
3. dracut's catch-all rule that unlocks *any* LUKS device is gated behind `rd.auto=1`
   (`70crypt/parse-crypt.sh`: `elif getargbool 0 rd.auto`), which krytis does not set.
4. That leaves `systemd-gpt-auto-generator` as the only mechanism — and it only
   recognises a root partition carrying the **discoverable** GUID
   `4f68bce3-e8cd-4db1-96e7-fbcaf984b709`, not the generic `0fc63daf-…`.

Historically fisherman typed the encrypted root generically and relied on injecting
`rd.luks.name=<UUID>=root` into BLS entries, which a UKI install never receives. Its own
retag to the discoverable GUID existed but was gated `&& !hasEncryption` — behind a LUKS
mapping the raw partition is not what is mounted, so the post-install unmount/rewrite/
remount could not run there at all.

**Fixed upstream 2026-09-19 in [tuna-os/fisherman#219](https://github.com/tuna-os/fisherman/pull/219)**
(merged in PR #224, released as v0.4.0): the type is written when the partition table is
created, which covers both layouts, and it is architecture-aware — the old constant was
x86-64 only, so an aarch64 install would have been tagged with a GUID the generator
ignores there. krytis proposed the same partition-time approach first, as two copies of one
branch: [tuna-os/fisherman#72](https://github.com/tuna-os/fisherman/pull/72), closed
2026-08-06, and [projectbluefin/fisherman#19](https://github.com/projectbluefin/fisherman/pull/19),
which stayed open until 2026-09-24 because its base repo had been archived in the meantime —
see `docs/skills/workflow.md` § Archiving an upstream freezes its PRs. Both are superseded.

### The encrypted-root GUID fix, and where it actually comes from

The merge is necessary but not sufficient: krytis never builds fisherman: it gets the
binary out of the bootc-installer flatpak (`configure-live-krytis.sh` symlinks it out of
the app dir), and that flatpak builds fisherman from a git submodule. So the fix reaches
krytis only when three things line up:

1. fisherman `dev` carries it — merged 2026-09-19 02:38Z;
2. `tuna-os/bootc-installer` bumps its `fisherman` submodule past that commit — the
   release krytis installs pins `982282b` (2026-09-19 07:39Z);
3. `live/src/install-flatpaks.sh` downloads from *that* repo.

Step 3 was the real blocker. The script pointed at `projectbluefin/bootc-installer` with
`tuna-os/tuna-installer` as fallback, and **both are archived** — development moved back
to the tuna-os org. Their newest bundles are 2026-08-01 and 2026-05-08, so an ISO built
the day after the upstream fix landed still shipped the bug. Extracting both bundles
shows it directly:

```bash
ostree init --repo=repo --mode=archive-z2
flatpak build-import-bundle repo org.bootcinstaller.Installer.flatpak
ostree --repo=repo checkout -U app/org.bootcinstaller.Installer/x86_64/master co
strings -a co/files/bin/fisherman | grep -c 'type=%s, name="root"'
# archived projectbluefin bundle → 0  (only the old literal type=linux)
# tuna-os bundle                 → 1  (arch-aware, written at partition time)
```

**Generalise: when an upstream fix "lands", check the delivery vehicle, not just the
merge.** A green upstream PR says nothing about which binary our ISO embeds.

Process note, because the sequence is confusing in the history: #72 was opened
uninvited, closed, then reopened on request. Publishing to a repository this project
does not own needs an explicit instruction — AGENTS.md § Third-party repositories.

**Operator fix for a machine installed before the fix shipped** — metadata only, data
untouched. New installs from an ISO built after 2026-09-19 do not need it:

```bash
sudo sfdisk --part-type /dev/nvme0n1 3 4f68bce3-e8cd-4db1-96e7-fbcaf984b709
```

`mise run luks-boot-test` guards it, and its `--generic-guid` arm checks that a generic
GUID gets no prompt, so a pass cannot be luck. Since #2169 that arm waits for a root that
never appears instead of timing out (next section).

**The general rule:** when an installer configures anything by writing kernel arguments,
a sealed UKI does not receive that configuration. Prefer mechanisms that live on disk
and are discoverable — partition GUIDs, LUKS2 tokens, credentials — over anything that
has to reach the kernel through a bootloader entry.

### The same 90 s timeout catches a slow passphrase, too (#2169)

The device job on the root gives up after the default 90 s whatever the reason the
volume isn't open yet, and emergency mode on a locked root has no way back. projectbluefin/dakota
`0d1d08d` hit it with a person who simply took longer than that to type a passphrase or a
recovery key, and now boots every encrypted install with
`rootflags=x-systemd.device-timeout=infinity`.

Krytis had the same bug until #2169. Measured 2026-12-18 on the published sealed image (`mise run
luks-boot-test --keep`, then the kept disk re-booted with a timestamped serial console):
the prompt appears at 3.5 s, `dev-gpt-auto-root.device: Job … start timed out` at 93 s,
emergency mode at 98 s, and `sulogin` refuses because root is locked. Adding
`rootflags=x-systemd.device-timeout=infinity` kept the prompt up past 240 s with no
timeout. It merges with the UKI's `rootflags=compress=zstd:1`, because
`systemd-gpt-auto-generator` appends every `rootflags=` with a comma. The FIDO2 attempt can
run up to `TimeoutSec=210` (`files/fido2-root-unlock/krytis-fido2-root-unlock.service`)
before the passphrase fallback, so it hits this too.

**Fixed by `files/bootc-config/50-root-device-timeout.toml`** (#2169), a kargs.d toml
that `bootc container ukify` bakes into the sealed UKI, so every install path gets it: the
live ISO's command line (and so the installer's copy of it), `bootc install` and the
sealed UKI. The fix is not in the installer. `luks-boot-test` now leaves the prompt
unanswered past 90 s and fails on a timeout or emergency mode after it. It had passed the
failing run, because it checked only that the prompt appeared. Its log can also lack
systemd's own status lines: `Entering emergency mode`, from dracut's emergency hook, was
the only signal in that run.
