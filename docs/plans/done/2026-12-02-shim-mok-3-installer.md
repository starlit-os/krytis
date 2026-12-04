# Shim + MOK, part 3: install the chain and queue the MOK at install time

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-02):** not started. Needs part 2
(`krytis-secure-boot update`, `enroll`, `status`). Breakage Gate: this touches the
install path. Revised after entrapta's review of `5136120` (PR #1847).

**Goal:** A sealed install made from the live ISO boots shim on its first boot, through
an explicit firmware entry, and the Krytis MOK is queued unless the firmware already
trusts the certificate. The user sees the MokManager password, or recovery steps if
something failed, in the live session itself. A failure here never fails the install.

**Architecture:** Run every install through a krytis-owned wrapper,
`krytis-fisherman`. It runs the real fisherman with the caller's exact arguments, and
on success it calls part 2's `krytis-secure-boot update --esp <target ESP> --loader <target ESP>/EFI/systemd/systemd-bootx64.efi --disk <disk> --part <n> --boot-next`,
then `enroll --if-needed --esp <target ESP>`, and tells the user based on `enroll`'s
result word.

*Corrected 2026-12-04, before implementation:* this plan first said the installer
flatpak runs `/usr/local/bin/fisherman` with a recipe path. It doesn't. In its Flatpak,
bootc-installer copies `BOOTC_FISHERMAN_PATH` (default `/app/bin/fisherman`) to the
host and runs `pkexec <copy> -`, recipe on stdin (`fisherman_runner.py`; see
`docs/skills/krytis-live-config.md` § The GUI installer never runs
/usr/local/bin/fisherman). So the wrapper lives at
`/etc/bootc-installer/krytis-fisherman`, `krytis-installer.desktop` sets
`BOOTC_FISHERMAN_PATH=/run/host/etc/bootc-installer/krytis-fisherman`, and
`/usr/local/bin/fisherman` links to the wrapper for the SSH harness. Both the desktop
file and the link are Krytis-owned (`live/src/configure-live-krytis.sh`), so no change
to tuna-os/fisherman or bootc-installer is needed, and the Upstream Gate isn't touched.

**Tech Stack:** Bash, `python3` (JSON), `lsblk`, `findmnt`, `mount`, `efibootmgr`,
`mokutil`, `notify-send`, polkit `exec.path`.

**Spec:** #1822 Scope item 5. Where the issue says "queue the MOK from fisherman's
post-install", this plan does it from a wrapper around fisherman, for the reason above.

## Global Constraints

- **Why install time and not only part 2's boot-time service:** with Secure Boot on and
  factory keys, the firmware checks the binary it launches against its own `db`, never
  MokList. A MOK only helps once shim is running. The entry `bootc install` creates
  points at `\EFI\systemd\systemd-bootx64.efi`, which factory keys refuse. Relying on the
  firmware falling back to `\EFI\BOOT\BOOTX64.EFI` after that refusal would leave the
  first boot up to the firmware.
- **Boot entry policy, from the live session,** done by part 2's `update` on a fresh
  target: write slot `a` and `\EFI\BOOT\`, then change NVRAM last.
  - Create the `StarlitOS Krytis` entry for `\EFI\krytis\a\shimx64.efi` on the target
    disk and ESP partition.
  - Put it first in `BootOrder`.
  - Remove only the `\EFI\systemd\systemd-bootx64.efi` entry whose device path names
    the target ESP's partition GUID.
  - Set `BootNext` to the shim entry.

  Part 2's service keeps the same order on every later boot.
- **Bind to the disk fisherman actually used.** Resolve the recipe's `disk` with
  `realpath` once, before running fisherman, and use that device afterwards. After the
  install it must have exactly one direct ESP partition (`PARTTYPE`
  `c12a7328-f81f-11d2-ba4b-00a0c93ec93b`). If there are none, or more than one, skip and
  report.
- **Act only on a sealed target:** part 2's sealed check runs on the *mounted target
  ESP* (`EFI/Linux/krytis.efi` verifies against the certificate), never on the live
  session's `/boot`.
- **Exit status:** run `fisherman-real "$@"`, keeping every argument, and save its status
  immediately. The Secure Boot steps and cleanup (`trap` unmount) never change it.
- **MOK queue policy:** part 2's, unchanged. The installer always queues unless the
  certificate is trusted or a request is pending, whatever the live session's Secure Boot
  state. That gives one MokManager confirmation on the first boot.
- **Telling the user.** The bootc-installer GUI is upstream, so the wrapper can't add
  text to its final page. It sends a persistent desktop notification to the live
  session's user, with `notify-send --urgency=critical` through the user's bus via
  `systemd-run --user -M liveuser@ --wait`. What it says depends on `enroll`'s result:
  - `queued` or `pending`: `Secure Boot: on the next boot, choose "Enroll MOK" and type the password: For the honor of Grayskull`
  - `trusted`: `Secure Boot is ready: this machine already trusts StarlitOS Krytis.`
  - `skipped` (unsealed): no notification.
  - Any failure (no unique ESP, `status` failing or giving no `sealed` verdict, `update` or `enroll` failing): `Secure Boot setup didn't finish. Don't restart yet: run "sudo krytis-install-secure-boot-retry" in a terminal. If it fails again, turn Secure Boot off in your firmware settings before restarting, and run "sudo krytis-secure-boot update && sudo krytis-secure-boot enroll" once booted.`

  The recovery path has to work from the live session, because an ESP or NVRAM failure
  can stop the installed system from booting under factory Secure Boot. The wrapper
  records the resolved disk in `/run/krytis-install-target`, and
  `krytis-install-secure-boot-retry` (Task 1) reruns exactly the post-install steps
  against it. *Added 2026-12-04 (review):* if that file can't be written, the failure
  text leaves out the retry and keeps only the turn-Secure-Boot-off fallback. The same line goes to `/var/log/bootc-installer.log` (the recipe's
  `log_file`). Read the
  password from `krytis-secure-boot status --json`'s `mok_password`; don't copy it into
  the wrapper.

## Review Focus

- **The user installs to a disk other than the first one,** or one with leftover ESPs.
  Expect the wrapper to use the recipe's resolved disk and refuse to guess on zero or
  multiple ESPs. Task 1 tests.
- **An unsealed payload ISO** (`mise run build-iso` without `--sealed`). Expect no ESP
  rewrite, no NVRAM change and no MOK queued. Task 1 test, plus Task 2 Step 6.
- **The live session booted with Secure Boot off.** Expect the chain, the entry and
  `BootNext` installed, and the MOK queued. Task 2 carries the live VM's **own
  varstore** into the installed boot, so `MokNew` survives.
- **The user already enrolled the key from the ISO's "Enroll key from disk"** (part 4).
  Expect no second queue (`trust=mok`), and the installed disk to boot with Secure Boot
  on using that same varstore. Task 2 Step 5.
- **fisherman fails,** or `update` fails. Expect fisherman's status passed through and
  untouched NVRAM in the first case. In the second, expect no `enroll` call, the
  failure notification, and exit 0. Task 1 tests.

---

### Task 1: The fisherman wrapper

**Files:**
- Create: `live/src/krytis/secure-boot/krytis-fisherman` (`#!/usr/bin/bash`,
  `set -uo pipefail`), installed as `/etc/bootc-installer/krytis-fisherman`
- Create: `live/src/krytis/secure-boot/krytis-install-secure-boot-retry`, installed as
  `/usr/local/bin/krytis-install-secure-boot-retry`. It reads `/run/krytis-install-target`
  and reruns the post-install function, which lives in its own file
  (`live/src/krytis/secure-boot/krytis-post-install-secure-boot.sh`) that both scripts source. It prints the
  same notification text to the terminal.
- Create: `mise/tasks/fisherman-wrapper-test` (the repo's stub style, as
  `fido2-root-unlock-script-test`), run by `checks.yml`
- Modify: `live/src/configure-live-krytis.sh`. Keep finding the real binary in the
  flatpak app dir as today, but symlink it as `/usr/local/libexec/fisherman-real`,
  install the wrapper, link `/usr/local/bin/fisherman` to it, and add
  `--env=BOOTC_FISHERMAN_PATH=…` to `krytis-installer.desktop`. `live/Containerfile`
  already copies `live/src/` to `/tmp/src`.

**Interfaces:**
- Consumes: part 2's `krytis-secure-boot update --esp DIR --loader FILE --disk DEV --part N --boot-next`,
  `krytis-secure-boot enroll --if-needed --esp DIR` (result word on stdout) and
  `krytis-secure-boot status --json --esp DIR`. The live
  image is built from the Krytis image, so it has them.
- Produces: `krytis-fisherman [args…]`, reached as the GUI's staged copy and as
  `/usr/local/bin/fisherman`. The same CLI as fisherman, every argument and a stdin
  recipe passed through, exit status unchanged.

- [ ] **Step 1: Write the tests,** with stubs on `PATH` (`fisherman-real`, `mount`,
  `umount`, `lsblk`, `findmnt`, `krytis-secure-boot`, `systemd-run`) that record their
  calls. Cases:
  - **Success path:** extra args (`--debug /tmp/r.json`) reach `fisherman-real`
    unchanged. It exits 0, the recipe names `/dev/disk/by-id/x` resolving to
    `/dev/vdc`, and `/dev/vdc2` is the only ESP holding a verifying
    `EFI/Linux/krytis.efi`. Expect `update --esp <mnt> --loader <mnt>/EFI/systemd/systemd-bootx64.efi --disk /dev/vdc --part 2 --boot-next`,
    then `enroll --if-needed --esp <mnt>`, then (stub prints `queued`) a notification
    containing the password, `/run/krytis-install-target` = `/dev/vdc`, and exit 0.
  - `enroll` prints `trusted` → the "Secure Boot is ready" notification. It prints
    `pending` → the password notification.
  - fisherman exits 3 → no Secure Boot calls, exit 3.
  - Two ESP partitions on the disk → no `update`, failure notification, exit 0.
  - ESP without `EFI/Linux/krytis.efi` (unsealed) → no Secure Boot calls and no
    notification, exit 0.
  - `update` exits 1 → no `enroll`, the failure notification naming
    `krytis-install-secure-boot-retry`, exit 0.
  - `krytis-install-secure-boot-retry` with `/run/krytis-install-target` present and the
    stubs now succeeding → the same `update` and `enroll` calls, and the success text on
    stdout.
  - The `umount` stub fails during cleanup → exit status still fisherman's.
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement the wrapper. The recipe is `-` (stdin, the GUI: read it into
  memory only, it can hold the passphrase) or the first existing `*.json` argument (the
  SSH harness). If there's neither, just `exec fisherman-real "$@"`, which covers
  `probe --json` and `validate --json`.
- [ ] **Step 4:** Run the tests. They pass.
- [ ] **Step 5: Commit** `feat(live): install the shim chain and queue the MOK after fisherman (#1822)`.

### Task 2: End-to-end checks in the ISO install tests

**Files:**
- Modify: `scripts/iso-install-fisherman.sh` (it already runs
  `sudo /usr/local/bin/fisherman /tmp/krytis-recipe.json`)
- Modify: `mise/tasks/iso-install-test`: add `#USAGE flag "--keep-vars <path>"` to copy
  the live VM's writable varstore (`iso-boot-live`'s `--ovmf-vars-scratch`) out after
  the install, and `#USAGE flag "--shim-boot"` to boot the installed disk with part 2's
  `shim-boot-test --vars <that file>` instead of plain `boot-test`
- Modify: `docs/skills/krytis-live-config.md` (the wrapper, and why it's at install
  time)

- [ ] **Step 1: Write the assertions** that run in the live VM after a sealed install
  (`mise run build-iso --sealed`, then `iso-install-test`):
  - The target ESP's `EFI/BOOT/BOOTX64.EFI` and `EFI/krytis/a/shimx64.efi` are
    byte-identical to `/usr/lib/krytis/secure-boot/shimx64.efi`.
  - Both `grubx64.efi` files verify against `krytis-db.cer`.
  - `efibootmgr` shows the `StarlitOS Krytis` entry first with `BootNext` set to it, and
    no `\EFI\systemd\` entry for that disk.
  - `mokutil --list-new` lists the Krytis certificate's fingerprint.
  - `busctl --user` (or a `dbus-monitor` started before the install) saw the success
    notification with the password.
- [ ] **Step 2:** Run them against an ISO built before Task 1. They fail on `BOOTX64.EFI`.
- [ ] **Step 3:** Rebuild the ISO with Task 1 and run them. They pass.
- [ ] **Step 4: Install with Secure Boot off and boot on the live VM's own varstore.**
  Run `iso-install-test --keep-vars /var/tmp/krytis-live-vars.fd --shim-boot`, where
  `--shim-boot` runs `shim-boot-test --leg installed-pending --vars <that file>`. The
  installed disk boots through `BootNext` to shim, MokManager opens, and it's completed
  with the password. With Secure Boot then turned on, it reaches SSH with `mode=mok`.
  This is #1822's "one MokManager confirmation after install".
- [ ] **Step 5: Install from a Secure Boot-on live session** in which the key was already
  enrolled from the ISO (part 4's `--enroll-from-disk`). `enroll` prints `trusted`, no
  MOK is queued, and the installed disk boots straight to SSH on the same varstore with
  `mode=mok` and no MokManager (`shim-boot-test --leg installed-enrolled --vars …`).
- [ ] **Step 6:** Run an unsealed ISO install. `BOOTX64.EFI` is systemd-boot, nothing was
  queued, NVRAM is untouched, and there's no notification.
- [ ] **Step 7: The graphical path once, for success and for failure.** *Corrected
  2026-12-04:* `iso-e2e-test` drives the SSH harness, not the GUI. Run
  `FISHERMAN_VIA_INSTALLER=1 mise run iso-install-test …`, which reaches fisherman
  through the installer Flatpak's own staging and pkexec code, and read the QEMU
  `screendump` it saves after the install. Confirm the password notification is visible in the live session. Then inject
  a failure: before a second GUI install, write `fail` to `/run/krytis-sb-test` in the
  live VM (part 2's hook), so `update` fails. Check the recovery notification is visible,
  run `krytis-install-secure-boot-retry` over SSH after clearing the hook, and confirm the
  target then has the chain. Note whether the installer's final page also shows the
  wrapper's stdout, and record it in `krytis-live-config.md`.
- [ ] **Step 8: Commit** `test(live): assert the shim entry, chain and queued MOK after install (#1822)`.

## Verification for the PR

On melog, in this order:

1. `mise run build-iso --sealed`.
2. `mise run iso-install-test --keep-vars … --shim-boot`, with Secure Boot off.
3. Step 5's Secure Boot-on install (once part 4 has landed).
4. `mise run iso-e2e-test`.
5. The unsealed `mise run build-iso`, then `mise run iso-install-test` and
   `mise run boot-test`.
6. `mise run docs-links`.
