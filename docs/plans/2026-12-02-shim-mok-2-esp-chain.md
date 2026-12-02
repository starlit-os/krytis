# Shim + MOK, part 2: the shim chain on every install

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-02):** not started. Needs part 1
merged, plus the Design, Security and Breakage Gates (the boot path changes). Revised
after entrapta's review of `5136120` (PR #1847).

**Goal:** Every sealed install boots shim → Krytis-signed systemd-boot → sealed UKI. A
boot-time service installs and refreshes that chain on the ESP and migrates existing
installs. A command queues the MOK on request, and a status command reports the trust
state and which revocation path applies.

**Architecture:** One Bash script, `krytis-secure-boot`, with the subcommands `update`,
`enroll` and `status`, ported from Dakota's `files/secure-boot/dakota-secure-boot`.
`krytis-secure-boot-update.service` runs `update` on every boot, after
`systemd-boot-update.service`. It never queues a MOK. Part 3 calls `update` and `enroll`
against the target disk at install time. A new VM task, `shim-boot-test`, covers the
trust states. `esp-update-test` and `selfenroll-test` are updated for the shim layout.

**Tech Stack:** Bash, `mokutil`, `efibootmgr` (`core/efibootmgr.bst`, already shipped),
`sbverify`, systemd units, QEMU/OVMF with Microsoft keys.

**Spec:** #1822 body (Scope items 3, 4 and 8, Consequences) and its 2026-11-30 comment
("shim on every install", "status reports the mode"), #1364 direction comment.

## Global Constraints

- **One ESP layout on every sealed machine** (#1364 direction). Don't detect a mode
  before installing the chain, and don't build a shim-less layout for fully enrolled
  machines.
- ESP files, written by `update`. Each directory is one **chain set**:
  - `\EFI\krytis\{shimx64.efi, mmx64.efi, grubx64.efi}`
  - `\EFI\BOOT\{BOOTX64.EFI (= shim), mmx64.efi, grubx64.efi}`
- The source of `grubx64.efi` is the signed systemd-boot (`--loader`; by default
  `/usr/lib/systemd/boot/efi/systemd-bootx64.efi`, which the seal step signs). Shim launches the file
  name `grubx64.efi`. Shim and MokManager always come from the same part 1 package; never
  mix versions across or within a set.
- **Who owns what on the ESP** (systemd v262 `src/bootctl/bootctl-install.c`):
  `bootctl update` refreshes `\EFI\systemd\systemd-bootx64.efi`. It skips an existing
  `\EFI\BOOT\BOOTX64.EFI` it identifies as another loader (shim), but it enumerates
  sibling `.efi` files in `\EFI\BOOT\` and will refresh `\EFI\BOOT\grubx64.efi`, because
  that file identifies as systemd-boot. That refresh is harmless: it comes from the same
  `/usr` file, already signed. `update` owns both chain sets and runs after it, so the
  signed copies are what end up there.
- **Boot entries and BootOrder:** a firmware entry labelled `StarlitOS Krytis` points at
  `\EFI\krytis\shimx64.efi` on the ESP's own disk and partition (`efibootmgr --disk
  --part`) and goes first in `BootOrder`. Remove any entry pointing at
  `\EFI\systemd\systemd-bootx64.efi`. Part 3 also sets `BootNext` to the shim entry for
  the first boot. NVRAM is changed **last**, after both chain sets are complete.
- The ESP is mounted at `/boot` (gpt-auto's `boot.automount`, or
  `config/esp-automount.bst` on LUKS roots). The os-release `ID` is `krytis`.
- **Sealed check on the ESP being changed,** not on the running system's `/boot`: the
  target ESP has `EFI/Linux/krytis.efi`, and both it and the source `grubx64.efi` verify
  with `sbverify --cert <PEM>` against `krytis-db.cer`. Convert the DER to a temporary PEM
  first; the script is Bash, but keep it free of process substitution so it reads the
  same in tests. On an unsealed target, `update` and `enroll` exit 0 and do nothing, and
  `status` reports `sealed=no`.
- **Error contract:** `update` and `enroll` exit non-zero on any failure. Only the systemd
  unit swallows it (`ExecStart=-…`), so part 3 sees the real error and skips `enroll`
  when `update` failed.
- **MOK queue policy:**
  - `enroll --if-needed` queues the certificate unless it's already trusted (in MokList,
    or in firmware `db`) or a request is already pending (`mokutil --list-new`). The
    Secure Boot state doesn't matter: `mokutil --import` works with Secure Boot off, and
    MokManager acts on the next shim boot.
  - The installer (part 3) calls it. The boot-time service never does, so existing
    installs are migrated to the shim chain without any MokManager prompt.
  - Someone on an existing install who wants Secure Boot later runs
    `krytis-secure-boot enroll` by hand, which the enrollment guide documents.
  - If MOK is pending and the user leaves Secure Boot off, shim still launches
    MokManager on the next boot. Task 5 confirms this on a VM, and the docs say so.
- The MOK password is fixed at `For the honor of Grayskull` (owner's choice,
  2026-12-02): mixed case, with spaces, 26 characters. That's well within mokutil's limit
  for certificate import; the 16-character limit upstream is only for toggling shim
  validation. Every UI that asks the user for it shows it exactly like that. It only
  guards the one-time MokManager confirmation, and it's shown on screen, the same as
  Dakota's. Define it once, as `MOK_PASSWORD` at the top of `krytis-secure-boot`, and
  read it from there (`krytis-secure-boot status --json` exposes it as `mok_password`
  for part 3 and the tests). MokManager reads keys with a US layout, so the docs tell
  users on other layouts to type it as if on a US keyboard.
- **Update procedure,** which must be idempotent and leave one complete chain bootable
  at every moment:
  1. Write every new file as `*.new` in both sets.
  2. Verify each `*.new` (hash against the source, and `sbverify` for `grubx64.efi`).
  3. `fsync` each file, then `sync -f` the ESP filesystem.
  4. Replace `\EFI\krytis\` completely: children first, then shim, then `sync -f`.
  5. Then do the same for `\EFI\BOOT\`.
  6. Change NVRAM last.

  Per-file rename is atomic while the filesystem runs, but it isn't a crash-durable
  transaction across a set of FAT files. The ordering is what guarantees one complete set
  at any instant.
- `status` output keys, used by part 3 and by tests:
  - `sealed`
  - `secure_boot` (`enabled` or `disabled`, whether the firmware enforces)
  - `trust` (`mok`, `db` or `none`, where the Krytis certificate is trusted; `db` wins
    when both)
  - `krytis_kek` (`yes` or `no`, whether the Krytis KEK is in firmware `KEK`)
  - `mode` (`full` when `trust=db` and `krytis_kek=yes`, `mok` when `trust=mok`,
    otherwise `none`)
  - `revocation` (`dbx-append` only when `krytis_kek=yes`, otherwise `fwupd`)
  - `chain` (`installed`, `missing` or `stale`)
  - `booted_via_shim` (`yes` or `no`, from shim's runtime variables, so tests can tell
    "files present" from "actually launched")
  - `mok_pending`
  - `mok_password`

  `status --json` prints the same keys as a JSON object.

## Review Focus

- **Power loss in the middle of an update on an ESP that is *already* on shim.** Expect
  the other set to stay complete and bootable. Task 2 kills the update at each phase,
  both on a fresh ESP and on an already-migrated one.
- **`bootctl update` running before or after us.** Expect shim to stay byte-identical,
  `\EFI\systemd\` to update, and both sets to end up with the signed copies. Task 6
  changes `esp-update-test` to assert exactly that.
- **A fully enrolled machine** (Krytis key in `db`, Krytis KEK present). Expect no MOK
  queued, `mode=full`, `revocation=dbx-append`, and a boot that really went through shim.
  The `full` leg in Task 5 and `selfenroll-test` in Task 6.
- **A machine with the Krytis certificate in `db` but an OEM KEK.** Expect `trust=db`,
  `krytis_kek=no`, `revocation=fwupd`. Task 1 fixture case.
- **The user cancels MokManager or types the wrong password.** Expect no partial
  enrollment, MokManager to offer again on the next boot while the request is still
  pending, and no second queue from `enroll --if-needed`. Task 5's `cancel` leg, run on a
  VM, records what actually happens.

---

### Task 1: `krytis-secure-boot status`

**Files:**
- Create: `files/secure-boot-chain/krytis-secure-boot` (`#!/usr/bin/bash`, `set -euo pipefail`)
- Create: `files/secure-boot-chain/tests/status.bats` (or the shell test style already in
  `mise/tasks`; match whichever the repo has)
- Create: `elements/config/secure-boot-chain.bst` (`kind: manual`, installs to
  `/usr/libexec/krytis-secure-boot`, with a symlink at `/usr/bin/krytis-secure-boot`)

**Interfaces:**
- Consumes: `/usr/lib/krytis/secure-boot/{shimx64.efi,mmx64.efi,krytis-db.cer}` and
  `mokutil` (part 1).
- Produces: `krytis-secure-boot status [--json] [--esp DIR] [--efivars DIR]`. The two
  directory overrides exist for tests and for part 3.

- [ ] **Step 1: Write the tests** against fixture trees: a fake ESP dir and a fake
  efivarfs with `SecureBoot-8be4df61-…`, `db-d719b2cb-…`, `KEK-8be4df61-…` and
  `MokListRT-605dab50-…` blobs. Cases:
  - unsealed ESP → `sealed=no`
  - SB off → `secure_boot=disabled`, and trust is still reported
  - certificate in MokList → `trust=mok, mode=mok, revocation=fwupd`
  - certificate in `db` and Krytis KEK → `mode=full, revocation=dbx-append`
  - certificate in `db` with an OEM KEK only → `trust=db, krytis_kek=no, mode=none, revocation=fwupd`
  - chain files match → `chain=installed`; `grubx64.efi` differs from the source → `stale`
- [ ] **Step 2:** Run the tests. Expected: all fail (the script doesn't exist).
- [ ] **Step 3:** Implement `status`. Parse the signature lists from efivars (or use
  `mokutil --db`, `--kek` and `--list-enrolled`), matching on the certificate's SHA-256.
  Derive `booted_via_shim` from `MokListRT` and shim's `SbatLevelRT` being present at
  runtime.
- [ ] **Step 4:** Run the tests. All pass.
- [ ] **Step 5: Commit** `feat(secure-boot): krytis-secure-boot status (#1822)`.

### Task 2: `krytis-secure-boot update`, the ESP chain and migration

**Files:**
- Modify: `files/secure-boot-chain/krytis-secure-boot`
- Create: `files/secure-boot-chain/tests/update.bats`

**Interfaces:**
- Produces: `krytis-secure-boot update [--esp DIR] [--loader FILE] [--disk DEV --part N] [--boot-next]`,
  exit 0 when both sets are current and non-zero on any failure.
  - `--loader` is the signed systemd-boot to install as `grubx64.efi`. The default is
    `/usr/lib/systemd/boot/efi/systemd-bootx64.efi`. From the live session, part 3 passes
    the target ESP's `EFI/systemd/systemd-bootx64.efi`, which `bootctl install` copied
    from the sealed image (the target's composefs deployment isn't a plain `/usr` to read).
  - Without `--disk`/`--part`, the ESP's disk and partition come from
    `findmnt`/`lsblk` on `--esp`.
  - `--boot-next` sets `BootNext` to the shim entry. Part 3 uses it.

- [ ] **Step 1: Write the tests.**
  - On a fresh `bootc install` ESP layout (copy the tree from an `iso-install-test` disk
    into a fixture), it writes exactly the Global Constraints files.
  - A second run changes nothing (compare mtimes and hashes).
  - Interruption at each phase of the update procedure (`*.new` written, `\EFI\krytis\`
    done, halfway through `\EFI\BOOT\`), on both a fresh ESP and an already-migrated ESP
    with an older shim. After each kill, at least one set is complete and consistent
    (shim, mm and grub from the same versions), and a rerun completes.
  - A failure partway (an unwritable `\EFI\BOOT\` in the fixture) exits non-zero.
  - An unsealed target is left untouched.
  - The efibootmgr calls (stubbed) come after every file operation, and they name the
    ESP's disk and partition.
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement the Global Constraints update procedure. Leave `\EFI\systemd\`
  alone: `bootctl` owns it.
- [ ] **Step 4: fwupd.** Find where this image's fwupd UEFI capsule plugin looks for
  shim: run `fwupdtool esp-list` and `fwupdtool get-devices --plugins uefi_capsule` in a
  booted VM, and read its `fu-uefi-bootmgr` source at the shipped version. If the lookup
  uses os-release `ID`, `\EFI\krytis\shimx64.efi` already covers it. If it uses
  `org.gnome.os`, as Dakota's copy suggests, add `\EFI\org.gnome.os\shimx64.efi` as a
  third, shim-only file, written in phase 4. Record the finding in
  `docs/skills/secure-boot.md` with the fwupd version.
- [ ] **Step 5:** Run the tests. They pass.
- [ ] **Step 6: Commit** `feat(secure-boot): install and refresh the shim chain on the ESP (#1822)`.

### Task 3: `krytis-secure-boot-update.service`

**Files:**
- Create: `files/secure-boot-chain/krytis-secure-boot-update.service`
- Create: `files/secure-boot-chain/80-krytis-secure-boot.preset` (`enable krytis-secure-boot-update.service`)
- Modify: `elements/config/secure-boot-chain.bst` (install both),
  `elements/stacks/bootc.bst`, `docs/design/image-inventory.md`

**Interfaces:**
- Unit: `Type=oneshot`, `ExecStart=-/usr/libexec/krytis-secure-boot update` (the `-`
  is the only place a failure is swallowed),
  `After=systemd-boot-update.service boot.mount`, `RequiresMountsFor=/boot`,
  `ConditionPathExists=/boot/EFI/Linux/krytis.efi`, `WantedBy=multi-user.target`.
  No `Restart=`, and no `enroll`. It must never leave the system `degraded`. A failed
  update shows up as `chain=stale` or `missing` in `status`.

- [ ] **Step 1:** Write the unit and preset, then build the image.
- [ ] **Step 2: Verify offline** in the built image:
  `podman run --rm localhost/krytis:latest systemctl list-unit-files --state=enabled --no-legend | grep krytis-secure-boot-update`
  shows it enabled (`docs/skills/bootc-vm.md` § A systemd unit that no preset rule
  matches is enabled).
- [ ] **Step 3:** Run `mise run boot-test` on a sealed build. It passes, the system isn't
  degraded, and `status --json` over SSH shows `chain=installed`.
- [ ] **Step 4: Commit** `feat(secure-boot): refresh the shim chain at boot (#1822)`.

### Task 4: `krytis-secure-boot enroll`

**Files:**
- Modify: `files/secure-boot-chain/krytis-secure-boot`
- Create: `files/secure-boot-chain/tests/enroll.bats`

**Interfaces:**
- Produces: `krytis-secure-boot enroll [--if-needed]`. It
  queues `/usr/lib/krytis/secure-boot/krytis-db.cer` with `mokutil --import`
  and `MOK_PASSWORD`, fed on stdin twice. With `--if-needed` it applies the Global
  Constraints queue policy, so the Secure Boot state doesn't matter. It exits non-zero if
  `mokutil` fails. On success, it prints one line saying a reboot will open MokManager,
  with the password `For the honor of Grayskull`. On an installed system it also writes
  that line to `/run/motd.d/krytis-secure-boot`.

- [ ] **Step 1: Write the tests** with a stub `mokutil` on `PATH` that records its argv
  and stdin. Cases:
  - `trust=mok` → no call
  - `trust=db` → no call
  - `mok_pending=yes` → no call
  - `trust=none` with SB off → one `--import` call
  - `trust=none` with SB on → one `--import` call with stdin
    `For the honor of Grayskull\nFor the honor of Grayskull\n` (spaces and case kept)
  - `mokutil` exits 1 → `enroll` exits non-zero
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5: Commit** `feat(secure-boot): krytis-secure-boot enroll (#1822)`.

### Task 5: `mise run shim-boot-test`, the trust states

**Files:**
- Create: `mise/tasks/shim-boot-test` (reuse `scripts/e2e-lib.sh` and
  `scripts/qemu-hostfwd.sh` as `boot-test` does)
- Modify: `scripts/e2e-lib.sh` (add a MokManager `sendkey` helper that part 4 also uses)
- Modify: `docs/skills/secure-boot.md` (how to run it, what each leg proves)

**Interfaces:**
- `#USAGE flag "--disk <path>" default="/var/tmp/krytis-install.img"` (a sealed install
  from `iso-install-test`)
- `#USAGE flag "--leg <name>"` (`mok-manager|cancel|no-mok|unsigned-uki|full|all`, default `all`)
- `#USAGE flag "--vars <path>"`: start from this OVMF varstore instead of a fresh
  Microsoft-keys copy. Part 3 uses it to carry the live VM's own varstore, with `MokNew`
  or an already enrolled MOK, into the installed boot.
- Firmware: Secure Boot OVMF with **factory Microsoft keys** (OVMF's `.secboot` vars or
  `virt-fw-vars --enroll-microsoft`, whichever the host's edk2 provides). It's a fresh copy
  per leg unless `--vars` is given. The real pinned `mokutil` and shim/MokManager from
  part 1 are used throughout, never seeded with `virt-fw-vars --add-mok`.
- **Negative verdicts need evidence of the rejection,** not just an SSH timeout. Capture
  the serial console (OVMF mirrors ConOut to serial) and grep for shim's
  `Verification failed` / systemd-boot's `Security Violation`. If this OVMF build doesn't
  mirror the console, take a QEMU `screendump` and OCR it with `tesseract` in a
  container. Record which method works.

- [ ] **Step 1: The `mok-manager` leg, written first.**
  1. Boot the disk copy with Secure Boot off, so the service installs the chain.
  2. Over SSH, run `krytis-secure-boot enroll` and assert `status --json` shows
     `chain=installed, mok_pending=yes, booted_via_shim=yes`.
  3. Reboot with Secure Boot still off. Assert MokManager opens anyway (the queue policy's
     claim), using the rejection-evidence method.
  4. Complete it with the MokManager helper: Enroll MOK → Continue → Yes → the password
     typed with `sendkey`, `shift-` for capitals and `spc` for spaces → Reboot.
  5. Turn Secure Boot on (same varstore) and boot. Assert SSH comes up and that `status`
     reports `trust=mok, mode=mok, secure_boot=enabled, booted_via_shim=yes`.

  Work out the keystroke delays from `screendump`s and record them in the helper.
- [ ] **Step 2:** Run it against a sealed install from this part's image. It passes.
- [ ] **Step 3: The `cancel` leg.** Queue as in Step 1, cancel at MokManager's first
  screen, and boot on. Record exactly what MokManager and shim do next (whether the
  request survives one more boot), assert no MOK was enrolled, and assert that
  `enroll --if-needed` doesn't queue twice while the request is pending. Write the
  observed behaviour into `docs/secure-boot-enrollment.md` in Task 7.
- [ ] **Step 4: The `no-mok` control.** Microsoft keys, chain installed, no MOK. Assert
  shim's rejection on the console and no SSH within 180 s, and that the same disk boots
  in the `mok-manager` leg (paired control).
- [ ] **Step 5: The `unsigned-uki` control.** MOK enrolled as in Step 1, then strip the
  UKI's signature on the disk copy (`sbattach --remove /boot/EFI/Linux/krytis.efi`).
  Assert systemd-boot's rejection on the console and no SSH within 180 s.
- [ ] **Step 6: The `full` leg** (the #1364 direction's extra cost). Start from a pristine
  Setup Mode varstore, enroll with `loader/keys/auto` as `selfenroll-test` does, and boot
  through shim. Assert SSH and `mode=full, revocation=dbx-append, chain=installed,
  booted_via_shim=yes`, and that no MOK got queued.
- [ ] **Step 7:** Run `mise run shim-boot-test --leg all`. All legs pass. Paste the
  summary into the PR.
- [ ] **Step 8: Commit** `test(secure-boot): shim-boot-test covers MOK, cancel, full and control legs (#1822)`.

### Task 6: Update `esp-update-test` and `selfenroll-test` for the shim layout

**Files:**
- Modify: `mise/tasks/esp-update-test`, `mise/tasks/selfenroll-test`
- Modify: `docs/skills/secure-boot.md` (the two owners on the ESP, from the Global
  Constraints)

- [ ] **Step 1: `esp-update-test`.** It plants an older systemd-boot at the fallback path
  and currently expects systemd-boot there afterwards. Change the setup to a shim-layout
  ESP with an older systemd-boot at `\EFI\systemd\` and in both `grubx64.efi` files. Then
  assert all three:
  - `BOOTX64.EFI` and `\EFI\krytis\shimx64.efi` are byte-identical to part 1's shim
    before and after.
  - `\EFI\systemd\systemd-bootx64.efi` is updated by `systemd-boot-update.service`.
  - Both `grubx64.efi` files end up as the signed copy from `/usr`, after
    `krytis-secure-boot-update.service`.
- [ ] **Step 2: `selfenroll-test`.** Run it against a disk already on the shim layout.
  Keep the `loader/keys/auto` menu entry and its entry ID as they are. Additionally
  assert that the first enforcing boot launched shim (`booted_via_shim=yes`), not only
  that the files exist.
- [ ] **Step 3:** Run both against a sealed install. They pass.
- [ ] **Step 4: Commit** `test(secure-boot): esp-update-test and selfenroll-test on the shim layout (#1822)`.

### Task 7: Design and enrollment docs

**Files:**
- Modify: `docs/design/secure-boot-uki.md`:
  - decision 2 ("install-time, no shim") and its rejected alternative
  - decision 3
  - the "Rejected alternatives" table
  - § Additive enrollment investigation: make the recommendation history, and record
    the 2026-11-30 direction
- Modify: `docs/secure-boot-enrollment.md`:
  - MOK path first, full enrollment as advanced
  - the password and the US-layout note
  - `krytis-secure-boot enroll` for existing installs
  - Task 5's observed cancel behaviour
  - `krytis-secure-boot status`
- Modify: `docs/skills/secure-boot.md`
- Modify open issue bodies that state the old model. Find them with
  `gh issue list --state open --search 'shim in:body'` and `'loader/keys in:body'` (at
  least #1060's note that `dbx-append` needs the Krytis KEK).

- [ ] **Step 1:** Rewrite decision 2 as "shim on every install", with Dakota as the
  reference and the costs #1822 lists under Consequences:
  - Fedora's vendor certificate becomes trusted.
  - The Microsoft third-party CA is required.
  - PCR 7 changes.
  - There are two revocation paths: shim enforces SBAT and MokListX, while firmware
    enforces `dbx` against shim itself. Describe those separately.

  Edit the old text where it stands rather than appending (AGENTS.md § how rot gets in).
- [ ] **Step 2:** Rewrite the enrollment guide's order. Write the MOK path as numbered
  user steps and full enrollment as "Advanced: own your machine", unchanged otherwise.
- [ ] **Step 3:** Run `mise run docs-links`. Passes.
- [ ] **Step 4: Commit** `docs(secure-boot): shim + MOK is the default boot chain (#1822)`.

## Verification for the PR

On melog, in this order:

1. `mise run build`, `mise run seal-uki`, then `mise run iso-install-test` for a sealed
   install.
2. `mise run boot-test`, then `mise run shim-boot-test --leg all`.
3. The updated `mise run esp-update-test` and `mise run selfenroll-test`.
4. `mise run docs-links`.
