# Shim + MOK, part 1: shim, mokutil and the public db certificate

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-02):** not started. Blocked on the
Design and Security Gates (#1822 comment of 2026-11-30). Part 1 of 4; parts 2–4 depend
on it. Revised after entrapta's review of `5136120` (PR #1847).

**Goal:** Ship Fedora's Microsoft-signed shim, MokManager, `mokutil` and Krytis's public
db certificate in the image, and fail the seal if the signed boot binaries lack SBAT.
Nothing on the ESP changes yet.

**Architecture:** Three new BST elements in `stacks/bootc.bst`. They only add files under
`/usr`, so this part is safe to merge on its own. The seal step in `Containerfile` gains
two assertions: the committed certificate equals the signing certificate, and both signed
binaries carry `.sbat`.

**Tech Stack:** BuildStream 2 (`kind: manual`, `kind: autotools`), `rpm2cpio`/`cpio`
from the Koji RPM, `Containerfile` seal stage, `python3-pefile` (already in the image).

**Spec:** #1822 (body + 2026-11-30 comment), #1364 (2026-11-30 direction comment),
`docs/design/secure-boot-uki.md` § Additive enrollment investigation (#1364).

## Global Constraints

- Shim is Fedora `shim-x64` **16.1-7**, signed by Microsoft UEFI CA 2011 + 2023, taken
  from Koji and pinned by SHA-256. Port `elements/bluefin/fedora-shim.bst` from
  projectbluefin/dakota; record the Dakota commit the URL and checksum came from in the
  element header.
- `mokutil` comes from the junction: `gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/mokutil.bst`
  (0.7.2 on 2026-12-02), as Dakota's `secure-boot-tools.bst` uses it. No krytis element is
  needed; it's listed in `stacks/bootc.bst` and follows the junction (found while
  implementing, 2026-12-02).
- Install paths, used by parts 2–4 unchanged:
  `/usr/lib/krytis/secure-boot/shimx64.efi`, `/usr/lib/krytis/secure-boot/mmx64.efi`,
  `/usr/lib/krytis/secure-boot/krytis-db.cer` (DER), `/usr/bin/mokutil`.
- The certificate is public. Committing it changes no trust; the seal assertion is what
  keeps it honest. Approved by the owner on 2026-12-02 (Security Gate).
- No ESP change in this part. `bootc install` still writes systemd-boot to `BOOTX64.EFI`.
- Every new element needs an update path (AGENTS.md § Update path gate) and an
  `image-inventory.md` row.

## Review Focus

- **The committed `.cer` drifts from the key CI signs with** (key rotation, #447). Expect
  the seal to fail, not to ship a certificate MokManager would enroll uselessly. Task 3's
  assertion pins it.
- **A future systemd or gnome-build-meta bump drops `.sbat` from systemd-boot or the
  stub** (both carry it today: `systemd-boot.gnome-os,1,…,262.2`). Expect the seal to fail
  before shim refuses to boot it. Task 3's assertion pins it.
- **A Koji URL that disappears or changes content.** Expect `bst source fetch` to fail on
  the checksum, not to build something else. Task 1's pinned `sha256`.
- **An unsealed build** (`mise run build`, no keys). Expect it to still build and ship
  shim and the certificate. Task 3's assertions run only inside `SEAL_SECURE_BOOT=true`.
- **Shim's own SBAT generation older than the firmware's revocation level.** Out of scope
  for a build check. Task 4 makes sure shim bumps get noticed.

---

### Task 1: `elements/core/fedora-shim.bst`

**Files:**
- Create: `elements/core/fedora-shim.bst`
- Modify: `elements/stacks/bootc.bst` (add after `core/efibootmgr.bst`)
- Modify: `docs/design/image-inventory.md` (`mise run image-inventory --write`, then fill
  in the description)

**Interfaces:**
- Produces: `/usr/lib/krytis/secure-boot/shimx64.efi` and `/usr/lib/krytis/secure-boot/mmx64.efi`,
  byte-identical to the RPM's `/boot/efi/EFI/fedora/{shimx64.efi,mmx64.efi}`.

- [ ] **Step 1:** Port Dakota's element. Keep its `kind: remote` (or `tar`) Koji source
  and the SHA-256 for 16.1-7, and change only the install destination to
  `%{indep-libdir}/krytis/secure-boot/`. Don't run `strip` on the EFI binaries
  (`strip-binaries: ''`): stripping breaks the Microsoft signature.
- [ ] **Step 2:** Choose the update path. *(Done 2026-12-02: `PINNED` in
  `update-path-check`, watched in #1850; the `fedora_koji` alias was added to
  `include/aliases.yml`.)* Koji RPMs aren't `git_repo` tags, so use option
  (b): a row in `TARGETS` in `mise/tasks/tarball-update` if a provider fits the Koji
  layout, or else a `fedora-shim-update` task plus a `track-mise` job. If neither fits in
  this PR, add a `PINNED` entry in `mise/tasks/update-path-check` naming Task 4's tracking
  issue. That is the only accepted pin reason here.
- [ ] **Step 3: Verify the signature survived.** Run
  `mise run bst build core/fedora-shim.bst`, check the artifact out, and run
  `sbverify --list shimx64.efi`. Expected: two signatures, issuers
  `Microsoft Corporation UEFI CA 2011` and `Microsoft UEFI CA 2023`. Also confirm
  `python3 -c 'import pefile; …'` lists a `.sbat` section in `shimx64.efi`.
- [ ] **Step 4:** Run `mise run update-path-check` and `mise run image-inventory --check`.
  Both pass.
- [ ] **Step 5: Commit** `feat(secure-boot): ship Fedora shim 16.1-7 (#1822)`.

### Task 2: mokutil (from the junction)

**Superseded while implementing (2026-12-02):** gnome-build-meta's freedesktop-sdk-extra
already builds mokutil, so this task became one line in `stacks/bootc.bst`. The steps
below are kept as the record of what was planned.

**Files:**
- Create: `elements/core/mokutil.bst`
- Modify: `elements/stacks/bootc.bst`, `docs/design/image-inventory.md`,
  `.github/workflows/track-bst-sources.yml` (`track` matrix)

**Interfaces:**
- Produces: `/usr/bin/mokutil`, used by part 2 (`status`, `enroll`) and part 3 (installer
  wrapper). Needs `--import`, `--list-enrolled`, `--list-new`, `--sb-state`, `--db`.

- [ ] **Step 1:** Write the element from Dakota's `secure-boot-tools.bst` mokutil part:
  `kind: autotools`, `git_repo` on `lcp/mokutil` with `track:` on release tags and the
  pre-release `exclude:` set the repo uses (`docs/skills/bst.md` § Choosing patterns).
  Depend on fdsdk's `efivar` and `openssl` (check that the junction has `efivar`; if it
  doesn't, port Dakota's too, as a separate element in this task). Add it to the `track`
  matrix.
- [ ] **Step 2: Verify.** Build it, then run
  `podman run --rm localhost/krytis:latest mokutil --version` after a `mise run build`.
  Expected: the tagged version, exit 0.
- [ ] **Step 3:** Run `mise run update-path-check` and `mise run image-inventory --check`.
  Both pass.
- [ ] **Step 4: Commit** `feat(secure-boot): build mokutil (#1822)`.

### Task 3: Public certificate and the seal assertions

**Files:**
- Create: `files/secure-boot/krytis-db.cer` (DER of the current production `db_crt`)
- Create: `elements/config/secure-boot-cert.bst` (`kind: manual`, `kind: local` source,
  installs to `/usr/lib/krytis/secure-boot/krytis-db.cer`)
- Modify: `Containerfile` (`sealed` stage, inside the `SEAL_SECURE_BOOT=true` branch)
- Modify: `elements/stacks/bootc.bst`, `docs/design/image-inventory.md`

**Interfaces:**
- Consumes: `/run/secrets/db_crt` (existing secret mount).
- Produces: `/usr/lib/krytis/secure-boot/krytis-db.cer`, guaranteed equal to the signing
  certificate in every `:sealed` image.

- [ ] **Step 1:** Export the certificate with
  `openssl x509 -in files/boot-keys/db.crt -outform DER -out files/secure-boot/krytis-db.cer`
  (keys from `mise run pull-keys`). Record its SHA-256 fingerprint in the commit message.
- [ ] **Step 2: Write the failing assertion first.** In the sealed stage, after the
  `db_key`/`db_crt` match check, add:
  `openssl x509 -in /run/secrets/db_crt -outform DER -out /tmp/db-check.der && cmp /usr/lib/krytis/secure-boot/krytis-db.cer /tmp/db-check.der`.
  Use a temporary file, not process substitution: `RUN` runs under `/bin/sh`. Before the
  element exists, `mise run seal-uki` must fail with `No such file`.
- [ ] **Step 3:** Add the element to `stacks/bootc.bst`, rebuild, and run
  `mise run seal-uki`. The `cmp` passes.
- [ ] **Step 4: SBAT assertion.** After `sbverify` on the signed systemd-boot, check its
  `.sbat` section in `/usr/lib/systemd/boot/efi/systemd-bootx64.efi` with a
  `python3 -c` over `pefile`, which the image ships. Section presence is only the
  structural part. Also parse the CSV records and require all of:
  - the `sbat,1,` header record
  - a `systemd-boot,<gen>,…` record
  - a `systemd-boot.<vendor>,…` record, with integer generations

  Add the same check on `/out/krytis.efi` in `Containerfile.seal-uki`'s `uki-builder`
  stage, requiring `systemd-stub` records instead. Make each failure message say shim's
  SBAT policy would refuse the binary.
- [ ] **Step 5: Prove both assertions bite.** On a scratch branch, flip one byte of
  `krytis-db.cer`, run `mise run seal-uki` and expect the `cmp` failure. Revert. For SBAT,
  run the same `pefile` check against the unsigned `linuxx64.efi.stub` with `.sbat`
  renamed (`objcopy --rename-section .sbat=.xbat`) and expect the failure message. Note
  both runs in the PR.
- [ ] **Step 6: Commit** `feat(secure-boot): ship the public db cert and assert SBAT at seal (#1822)`.

### Task 4: SBAT story, shim tracking, and the doc rewrite for this part

**Files:**
- Modify: `docs/secure-boot-enrollment.md` (the "There is no SBAT story" passage)
- Modify: `docs/skills/secure-boot.md` (new section: SBAT and shim updates)
- Create: GitHub issue "Track Fedora shim updates" (≤ 5 words, one `effort:` label and
  one status comment, per AGENTS.md)

- [ ] **Step 1:** Replace "There is no SBAT story" with what's true after Task 3:
  - The shipped SBAT records. Quote both `.sbat` sections from the built image.
  - Who enforces what: **shim** applies its SBAT policy (`SbatLevel`, rhboot/shim
    `SbatLevel_Variable.txt`) to the binaries it loads (systemd-boot, and the UKI through
    the shim protocol). **Firmware** applies `dbx`, which covers shim itself, and SBAT
    plays no part there.
  - The seal fails without the records.
- [ ] **Step 2:** In `secure-boot.md`, record how a shim bump is noticed: Task 1's update
  path, or the tracking issue if that path is a `PINNED` entry. Also record what an SBAT
  revocation of `systemd-boot`/`systemd-stub` generation 1 would mean (both binaries need
  a rebuilt systemd with a higher generation; it comes from gnome-build-meta).
- [ ] **Step 3:** Run `mise run docs-links`. Passes.
- [ ] **Step 4: Commit** `docs(secure-boot): SBAT and shim update path (#1822)`.

## Verification for the PR

`mise run build` and `mise run seal-uki` (on melog), then `mise run boot-test` (nothing
on the boot path changes, so it must pass unchanged). Also `mise run update-path-check`,
`mise run image-inventory --check` and `mise run docs-links`.
