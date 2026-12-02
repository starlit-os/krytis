# Shim + MOK, part 2: the shim chain on every install

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-02):** not started. Needs part 1
merged, plus the Design, Security and Breakage Gates (the boot path changes).

**Goal:** Every sealed install boots shim → Krytis-signed systemd-boot → sealed UKI. A
boot-time service installs and refreshes that chain on the ESP, migrates existing
installs, and queues the MOK. A status command reports which trust mode the machine is
in and which revocation path applies.

**Architecture:** One script, `krytis-secure-boot`, with the subcommands `update`,
`enroll` and `status`, ported from Dakota's `files/secure-boot/dakota-secure-boot`. It's
run by `krytis-secure-boot-update.service` on every boot, after
`systemd-boot-update.service`. `bootc install` is left alone: the service rewrites the
ESP on the first boot, and part 3 does the same at install time for Secure Boot-on
installs. A new VM task, `shim-boot-test`, covers the four trust states.

**Tech Stack:** POSIX shell, `mokutil`, `efibootmgr` (`core/efibootmgr.bst`, already
shipped), `sbverify`, systemd units, QEMU/OVMF with Microsoft keys.

**Spec:** #1822 body (Scope items 3, 4 and 8, Consequences) and its 2026-11-30 comment
("shim on every install", "status reports the mode"), #1364 direction comment.

## Global Constraints

- **One ESP layout on every sealed machine** (#1364 direction). Don't detect a mode
  before installing the chain, and don't build a shim-less layout for fully enrolled
  machines.
- ESP files, written by `update`:
  - `\EFI\krytis\shimx64.efi`, `\EFI\krytis\mmx64.efi`, `\EFI\krytis\grubx64.efi`
    (= signed systemd-boot)
  - `\EFI\BOOT\BOOTX64.EFI` (= shim), `\EFI\BOOT\mmx64.efi`, `\EFI\BOOT\grubx64.efi`
- The source of `grubx64.efi` is `/usr/lib/systemd/boot/efi/systemd-bootx64.efi` from
  the booted image, which the seal step signs. Shim launches the file name
  `grubx64.efi`.
- A firmware boot entry labelled `StarlitOS Krytis` points at
  `\EFI\krytis\shimx64.efi` and goes first in `BootOrder`. Remove any entry pointing at
  `\EFI\systemd\systemd-bootx64.efi`.
- The ESP is mounted at `/boot` (gpt-auto's `boot.automount`, or
  `config/esp-automount.bst` on LUKS roots). The os-release `ID` is `krytis`.
- Act only on sealed images: `/boot/EFI/Linux/krytis.efi` exists **and**
  `sbverify --cert <(openssl x509 -inform DER -in /usr/lib/krytis/secure-boot/krytis-db.cer) /usr/lib/systemd/boot/efi/systemd-bootx64.efi`
  passes. On an unsealed image, every subcommand exits 0 and does nothing except
  `status`, which reports `unsealed`.
- The MOK password is fixed at `For the honor of Grayskull` (owner's choice, 2026-12-02): mixed case,
  with spaces. Every UI that asks the user for it shows it exactly like that. It only
  guards the one-time MokManager confirmation, and it's shown on screen, the same as
  Dakota's. Define it once, as `MOK_PASSWORD` at the top of `krytis-secure-boot`, and
  read it from there (`krytis-secure-boot status --json` exposes it as `mok_password`
  for part 3 and the tests). MokManager reads keys with a US layout, so the docs tell
  users on other layouts to type it as if on a US keyboard. All its characters are
  letters and spaces, so the only keys that move are on AZERTY/QWERTZ-style layouts.
- `update` must be idempotent and must survive power loss: write each file as `*.new`,
  `fsync`, then rename. Never leave `BOOTX64.EFI` missing.
- `status` output keys, used by part 3 and by tests:
  `sealed`, `secure_boot`, `mode` (`mok`, `full` or `none`), `revocation`
  (`fwupd` or `dbx-append`), `chain` (`installed`, `missing` or `stale`), `mok_pending`,
  `mok_password`.
  `status --json` prints the same keys as a JSON object.

## Review Focus

- **Power loss between writing `BOOTX64.EFI` and `grubx64.efi`.** Expect the machine to
  still boot, through whichever chain is complete. Task 2: write `grubx64.efi` copies
  before the `BOOTX64.EFI` swap, and test resuming after a kill between the steps.
- **`bootctl update` running after us** (`systemd-boot-update.service`, #1328) and
  writing systemd-boot over `BOOTX64.EFI`. Expect our order to win. Task 3's unit
  ordering plus Task 5's leg that plants an older systemd-boot.
- **A machine with Secure Boot off.** Expect the chain to install anyway (one layout), no
  MOK to be queued, and `status` to report `mode=none`. Task 2 test.
- **A machine whose firmware already trusts Krytis in `db` (full enrollment).** Expect no
  MOK queued and `mode=full`, `revocation=dbx-append`. Task 5's `full` leg.
- **The user ignores MokManager or types the wrong password.** Expect the next boot to
  still reach the desktop with Secure Boot on only if the firmware already trusts shim's
  chain. Otherwise shim refuses and MokManager offers again. `enroll` must not re-queue
  while `mokutil --list-new` already lists our certificate. Task 4 test.

---

### Task 1: `krytis-secure-boot status`

**Files:**
- Create: `files/secure-boot-chain/krytis-secure-boot` (shell, `set -eu`)
- Create: `files/secure-boot-chain/tests/status.bats` (or the shell test style
  `mise/tasks` already uses; match whichever the repo has)
- Create: `elements/config/secure-boot-chain.bst` (`kind: manual`, installs to
  `/usr/libexec/krytis-secure-boot`, with a symlink at `/usr/bin/krytis-secure-boot`)

**Interfaces:**
- Consumes: `/usr/lib/krytis/secure-boot/{shimx64.efi,mmx64.efi,krytis-db.cer}` and
  `mokutil` (part 1).
- Produces: `krytis-secure-boot status [--json] [--esp DIR] [--efivars DIR]`. The two
  directory overrides exist for tests.

- [ ] **Step 1: Write the tests** against fixture trees: a fake ESP dir and a fake
  efivarfs with `SecureBoot-8be4df61-…` and `MokListRT-605dab50-…` blobs. Cases:
  - unsealed → `sealed=no`
  - SB off → `mode=none`
  - certificate in MokList → `mode=mok, revocation=fwupd`
  - certificate in `db` → `mode=full, revocation=dbx-append`
  - chain files match → `chain=installed`; `grubx64.efi` differs from `/usr` → `stale`
- [ ] **Step 2:** Run the tests. Expected: all fail (the script doesn't exist).
- [ ] **Step 3:** Implement `status`. Derive `mode` from the certificate's presence in
  `db` (`mokutil --db`, or parse the efivar) and in MokList. `full` wins if both match.
  Derive `mok_pending` from `mokutil --list-new`.
- [ ] **Step 4:** Run the tests. All pass.
- [ ] **Step 5: Commit** `feat(secure-boot): krytis-secure-boot status (#1822)`.

### Task 2: `krytis-secure-boot update`, the ESP chain and migration

**Files:**
- Modify: `files/secure-boot-chain/krytis-secure-boot`
- Create: `files/secure-boot-chain/tests/update.bats`

**Interfaces:**
- Produces: `krytis-secure-boot update [--esp DIR] [--no-bootorder]`, exit 0 when the
  chain is current. `--esp` and `--no-bootorder` are what part 3 calls against the target
  disk from the live session.

- [ ] **Step 1: Write the tests.**
  - On a fresh `bootc install` ESP layout (copy the tree from an `iso-install-test` disk
    into a fixture), it writes exactly the Global Constraints files.
  - A second run changes nothing (compare mtimes and hashes).
  - Kill it after the `grubx64.efi` writes and before the `BOOTX64.EFI` rename, then
    check `BOOTX64.EFI` is still a bootable systemd-boot. A rerun completes.
  - On an unsealed image it touches nothing.
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement it, in this order: copy the `grubx64.efi` files, then
  `mmx64.efi`, then `\EFI\krytis\shimx64.efi`, then swap `BOOTX64.EFI` atomically. Unless
  `--no-bootorder` is given, create or repair the `efibootmgr` entry and BootOrder. Leave
  `\EFI\systemd\` alone: `bootctl` owns it.
- [ ] **Step 4: fwupd.** Find where this image's fwupd UEFI capsule plugin looks for
  shim: run `fwupdtool esp-list` and `fwupdtool get-devices --plugins uefi_capsule` in a
  booted VM, and read its `fu-uefi-bootmgr` source at the shipped version. If the lookup
  uses os-release `ID`, also write `\EFI\krytis\shimx64.efi` (already there). If it uses
  `org.gnome.os`, as Dakota's copy suggests, write `\EFI\org.gnome.os\shimx64.efi` too.
  Record the finding in `docs/skills/secure-boot.md` with the fwupd version.
- [ ] **Step 5:** Run the tests. They pass.
- [ ] **Step 6: Commit** `feat(secure-boot): install and refresh the shim chain on the ESP (#1822)`.

### Task 3: `krytis-secure-boot-update.service`

**Files:**
- Create: `files/secure-boot-chain/krytis-secure-boot-update.service`
- Create: `files/secure-boot-chain/80-krytis-secure-boot.preset` (`enable krytis-secure-boot-update.service`)
- Modify: `elements/config/secure-boot-chain.bst` (install both),
  `elements/stacks/bootc.bst`, `docs/design/image-inventory.md`

**Interfaces:**
- Unit: `Type=oneshot`, `ExecStart=/usr/libexec/krytis-secure-boot update`,
  `After=systemd-boot-update.service boot.mount`, `RequiresMountsFor=/boot`,
  `ConditionPathExists=/boot/EFI/Linux/krytis.efi`, `WantedBy=multi-user.target`.
  No `Restart=`. It must never leave the system `degraded`, so a failed update logs and
  exits 0, and `status` reports `chain=stale`.

- [ ] **Step 1:** Write the unit and preset, then build the image.
- [ ] **Step 2: Verify offline** in the built image:
  `podman run --rm localhost/krytis:latest systemctl list-unit-files --state=enabled --no-legend | grep krytis-secure-boot-update`
  shows it enabled (`docs/skills/bootc-vm.md` § A systemd unit that no preset rule
  matches is enabled).
- [ ] **Step 3:** Run `mise run boot-test` on a sealed build. It passes, and the system
  isn't degraded.
- [ ] **Step 4: Commit** `feat(secure-boot): refresh the shim chain at boot (#1822)`.

### Task 4: `krytis-secure-boot enroll` and the first-boot MOK queue

**Files:**
- Modify: `files/secure-boot-chain/krytis-secure-boot`
- Create: `files/secure-boot-chain/tests/enroll.bats`
- Modify: `files/secure-boot-chain/krytis-secure-boot-update.service` (the `update`
  path calls `enroll --if-needed` last)

**Interfaces:**
- Produces: `krytis-secure-boot enroll [--if-needed]`. It queues
  `/usr/lib/krytis/secure-boot/krytis-db.cer` with `mokutil --import` and
  `MOK_PASSWORD`, fed on stdin twice. With `--if-needed` it does nothing when
  `secure_boot=disabled`, `mode` is `mok` or `full`, or `mok_pending=yes`. It prints one
  line for the journal and the MOTD saying a reboot will open MokManager and that the
  password is `For the honor of Grayskull`.

- [ ] **Step 1: Write the tests** with a stub `mokutil` on `PATH` that records its argv
  and stdin. Cases: SB off → no call; `mode=mok` → no call; `mok_pending=yes` → no call;
  `mode=none` with SB on → one `--import` call with stdin `For the honor of Grayskull\nFor the honor of Grayskull\n`
  (spaces and case preserved).
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement it. Write the user notice to `/run/motd.d/krytis-secure-boot`
  (runtime, so it disappears once enrolled).
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5: Commit** `feat(secure-boot): queue the Krytis MOK when firmware doesn't trust it (#1822)`.

### Task 5: `mise run shim-boot-test`, the four trust states

**Files:**
- Create: `mise/tasks/shim-boot-test` (reuse `scripts/e2e-lib.sh` and
  `scripts/qemu-hostfwd.sh` as `boot-test` does)
- Modify: `docs/skills/secure-boot.md` (how to run it, what each leg proves)

**Interfaces:**
- `#USAGE flag "--disk <path>" default="/var/tmp/krytis-install.img"` (a sealed install
  from `iso-install-test`) and
  `#USAGE flag "--leg <name>"` (`mok-manager|no-mok|unsigned-uki|full|all`, default `all`).
- Firmware: Secure Boot OVMF with **factory Microsoft keys** (OVMF's `.secboot` vars or
  `virt-fw-vars --enroll-redhat`/`--enroll-microsoft`, whichever the host's edk2
  provides). Always a fresh copy per leg.

- [ ] **Step 1: The `mok-manager` leg, written first.** Boot the disk copy with Secure
  Boot off, so the service installs the chain and `enroll` queues the MOK, and assert
  `status --json` over SSH shows `chain=installed, mok_pending=yes`. Then turn Secure Boot
  on (same varstore, Microsoft keys) and boot. Drive MokManager through the QEMU monitor
  with `sendkey`: Enroll MOK → Continue → Yes → password `For the honor of Grayskull`, typed with `sendkey` including
  `shift-` for capitals and `spc` for spaces → Reboot. Don't seed it
  with `virt-fw-vars --add-mok`; #1822 forbids that. Assert SSH comes up and that
  `status --json` reports `mode=mok, secure_boot=enabled`. Work out the keystroke delays
  from QEMU `screendump`s and record them in the task.
- [ ] **Step 2:** Run it against a sealed install from part 2's image. It passes.
- [ ] **Step 3: The `no-mok` control.** Microsoft keys, chain installed, no MOK. Assert
  SSH does **not** come up within 180 s, and that the same disk boots in the
  `mok-manager` leg (paired control).
- [ ] **Step 4: The `unsigned-uki` control.** MOK enrolled as in Step 1, then strip the
  UKI's signature on the disk copy (`sbattach --remove /boot/EFI/Linux/krytis.efi`).
  Assert no SSH within 180 s.
- [ ] **Step 5: The `full` leg** (the #1364 direction's extra cost). Start from a pristine
  Setup Mode varstore, enroll with `loader/keys/auto` as `selfenroll-test` does, and boot
  through shim. Assert SSH, `mode=full, revocation=dbx-append, chain=installed`, and that
  no MOK got queued.
- [ ] **Step 6:** Plant the `esp-update-test` older systemd-boot on the ESP and boot.
  Assert `BOOTX64.EFI` is shim afterwards (Review Focus: `bootctl update` order).
- [ ] **Step 7:** Run `mise run shim-boot-test --leg all`. All legs pass. Paste the
  summary into the PR.
- [ ] **Step 8: Commit** `test(secure-boot): shim-boot-test covers MOK, full and control legs (#1822)`.

### Task 6: Design and enrollment docs

**Files:**
- Modify: `docs/design/secure-boot-uki.md`:
  - decision 2 ("install-time, no shim") and its rejected alternative
  - decision 3
  - the "Rejected alternatives" table
  - § Additive enrollment investigation: make the recommendation history, and record
    the 2026-11-30 direction
- Modify: `docs/secure-boot-enrollment.md` (MOK path first, full enrollment as advanced;
  password `For the honor of Grayskull`, and the US-layout note; `krytis-secure-boot status`)
- Modify: `docs/skills/secure-boot.md`
- Modify open issue bodies that state the old model. Find them with
  `gh issue list --state open --search 'shim in:body'` and `'loader/keys in:body'` (at
  least #1060's note that `dbx-append` needs the Krytis KEK).

- [ ] **Step 1:** Rewrite decision 2 as "shim on every install", with Dakota as the
  reference and the costs #1822 lists under Consequences (Fedora vendor certificate
  trusted, Microsoft third-party CA required, PCR 7 changes, two revocation paths). Edit
  the old text where it stands rather than appending (AGENTS.md § how rot gets in).
- [ ] **Step 2:** Rewrite the enrollment guide's order. Write the MOK path as numbered
  user steps and full enrollment as "Advanced: own your machine", unchanged otherwise.
- [ ] **Step 3:** Run `mise run docs-links`. Passes.
- [ ] **Step 4: Commit** `docs(secure-boot): shim + MOK is the default boot chain (#1822)`.

## Verification for the PR

On melog: `mise run build`, `mise run seal-uki`, `mise run iso-install-test` (a sealed
install), `mise run boot-test`, `mise run shim-boot-test --leg all`,
`mise run esp-update-test`, `mise run selfenroll-test`, then `mise run docs-links`.
`selfenroll-test` and `esp-update-test` must still pass. Fix them if the new layout
breaks their assertions.
