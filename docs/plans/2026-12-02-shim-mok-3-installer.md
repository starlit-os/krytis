# Shim + MOK, part 3: install the chain and queue the MOK at install time

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-02):** not started. Needs part 2
(`krytis-secure-boot update --esp`, `status`). Breakage Gate: this touches the install
path.

**Goal:** A sealed install made from the live ISO has shim at `\EFI\BOOT\BOOTX64.EFI`
before its first boot, and the Krytis MOK is queued unless the firmware already trusts
the certificate. That makes the first boot work with Secure Boot on. If either step
fails, the install still succeeds and the user is told how to enroll later.

**Architecture:** Replace the live image's `/usr/local/bin/fisherman` symlink with a
krytis-owned wrapper that runs the real fisherman and then, on success, calls part 2's
`krytis-secure-boot update --esp <target ESP> --no-bootorder` and `enroll`. Krytis owns
that symlink (`live/src/configure-live-krytis.sh`), and the installer flatpak calls that
path through pkexec. So no change to tuna-os/fisherman or bootc-installer is needed, and
the Upstream Gate isn't touched.

**Tech Stack:** Bash, `jq` or `python3` (both in the live image), `lsblk`, `mount`,
`mokutil`, polkit `exec.path`.

**Spec:** #1822 Scope item 5. Where the issue says "queue the MOK from fisherman's
post-install", this plan does it from a wrapper around fisherman, for the reason above.

## Global Constraints

- **Why install time and not only part 2's first-boot service:** with Secure Boot on and
  factory keys, the firmware checks `BOOTX64.EFI` against `db`, never MokList. A freshly
  installed `BOOTX64.EFI` is systemd-boot signed by Krytis, so the firmware refuses it
  before part 2's service can ever run.
- Act only when the installed image is sealed: the target ESP has
  `EFI/Linux/krytis.efi`.
- The MOK password is part 2's `MOK_PASSWORD` (`For the honor of Grayskull`). Read it
  from `krytis-secure-boot status --json`'s `mok_password`; don't copy it into the
  wrapper. Show it in the installer's completion output.
- A failure here doesn't fail the install. Fisherman's exit status stays the wrapper's
  exit status, and the Secure Boot step logs to `/var/log/bootc-installer.log` (the
  recipe's `log_file`).
- `mokutil --import` writes `MokNew` into the running machine's NVRAM. The live session
  runs on the target machine, so that is the right place.
- Don't set BootOrder from the live session (`--no-bootorder`). Part 2's service fixes it
  on the first boot. `bootc install` already made an entry for `\EFI\systemd\`, and on
  the first boot shim at `\EFI\BOOT\` covers firmware that only falls back to the
  removable path.

## Review Focus

- **The user installs to a disk other than the first one.** Expect the wrapper to find
  the ESP on the recipe's `disk`, not on whatever is mounted at `/boot` in the live
  session. Task 1 test with the ESP on partition 2 of `/dev/vdc`.
- **An unsealed payload ISO** (`mise run build-iso` without `--sealed`). Expect no ESP
  rewrite and no MOK queued. Task 1 test.
- **The live session booted with Secure Boot off, and the firmware will be switched on
  later.** Expect the chain installed anyway (one layout) and the MOK still queued.
  `mokutil --import` works with Secure Boot off, and MokManager acts on the next shim
  boot. Task 2 asserts `MokNew` exists in the varstore after an SB-off install.
- **The user already enrolled the key from the ISO's "Enroll key from disk"** (part 4).
  Expect no second queue: `enroll --if-needed` sees `mode=mok`. Task 2, second run.
- **fisherman fails.** Expect the wrapper to touch nothing and pass fisherman's exit
  code through. Task 1 test with a stub fisherman exiting 3.

---

### Task 1: The fisherman wrapper

**Files:**
- Create: `live/src/krytis-fisherman-wrapper` (bash)
- Create: `live/src/tests/fisherman-wrapper.bats` (or the repo's existing shell-test
  style)
- Modify: `live/src/configure-live-krytis.sh`. Keep finding the real binary in the
  flatpak app dir as today, but symlink it as `/usr/local/libexec/fisherman-real` and
  install the wrapper as `/usr/local/bin/fisherman`. The polkit `exec.path` annotation
  stays `/usr/local/bin/fisherman`.
- Modify: `live/Containerfile` if it doesn't already copy `live/src/*` into the build
  context.

**Interfaces:**
- Consumes: `krytis-secure-boot update --esp DIR --no-bootorder`,
  `krytis-secure-boot enroll --if-needed`, `krytis-secure-boot status --json` (part 2).
  The live image is built from the Krytis image, so it has them.
- Produces: `/usr/local/bin/fisherman <recipe.json> [args…]`. The same CLI as fisherman,
  with the exit status passed through.

- [ ] **Step 1: Write the tests,** with stubs on `PATH` (`fisherman-real`, `mount`,
  `umount`, `lsblk`, `krytis-secure-boot`) that record their calls. Cases:
  - fisherman exits 0, the recipe names `/dev/vdc`, and its ESP is `/dev/vdc2`
    (`lsblk -no PARTTYPE` = `c12a7328-f81f-11d2-ba4b-00a0c93ec93b`) holding
    `EFI/Linux/krytis.efi` → `update --esp <mnt> --no-bootorder`, then
    `enroll --if-needed`, both called, and the exit is 0
  - fisherman exits 3 → no Secure Boot calls, exit 3
  - ESP without `EFI/Linux/krytis.efi` → no Secure Boot calls, exit 0
  - `update` fails → `enroll` isn't called, one line is logged, exit 0
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement the wrapper. Read `disk` from the recipe with
  `python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["disk"])'`, mount the
  ESP partition at a `mktemp -d`, and always unmount on exit (`trap`). When the MOK is
  queued, print `Secure Boot: on the next boot, choose "Enroll MOK" and type the password: For the honor of Grayskull`
  to stdout, which the installer log shows.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5: Commit** `feat(live): install the shim chain and queue the MOK after fisherman (#1822)`.

### Task 2: End-to-end checks in the ISO install tests

**Files:**
- Modify: `mise/tasks/iso-install-test` (or `scripts/iso-install-fisherman.sh`, which
  already runs `sudo /usr/local/bin/fisherman /tmp/krytis-recipe.json`)
- Modify: `docs/skills/krytis-live-config.md` (the wrapper, and why it's at install time)

- [ ] **Step 1: Write the assertions** that run after a sealed install
  (`mise run build-iso --sealed`, then `iso-install-test`). Mount the target ESP from the
  live VM and check `EFI/BOOT/BOOTX64.EFI` is byte-identical to
  `/usr/lib/krytis/secure-boot/shimx64.efi`, and that `EFI/BOOT/grubx64.efi` verifies
  with `sbverify --cert` against `krytis-db.cer`. Also check `mokutil --list-new` lists
  the Krytis certificate's fingerprint.
- [ ] **Step 2:** Run them against an ISO built before Task 1. They fail on
  `BOOTX64.EFI`.
- [ ] **Step 3:** Rebuild the ISO with Task 1 and run them. They pass.
- [ ] **Step 4:** Boot the installed disk with `mise run shim-boot-test --leg mok-manager`
  (part 2), skipping its Secure Boot-off preparation boot because the MOK is already
  queued. It reaches SSH with `mode=mok`. This is the #1822 requirement "one MokManager
  confirmation after install".
- [ ] **Step 5:** Run an unsealed ISO install. `BOOTX64.EFI` is systemd-boot and no MOK
  is queued.
- [ ] **Step 6: Commit** `test(live): assert the shim chain and queued MOK after install (#1822)`.

## Verification for the PR

On melog: `mise run build-iso --sealed`, then `mise run iso-install-test`,
`mise run shim-boot-test --leg mok-manager --disk <installed disk>` and
`mise run boot-test`. Then the unsealed `mise run build-iso`, `mise run iso-install-test`
and `mise run boot-test`. Finally `mise run docs-links`.
