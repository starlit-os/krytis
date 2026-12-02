# Shim + MOK, part 4: the live ISO boots with Secure Boot on

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-02):** not started. Needs part 1
(shim, `mmx64.efi`, the certificate). Its full test needs part 3. Design and Security
Gates: decision D1 below changes where a signing key is used.

**Goal:** On x86_64, a sealed live ISO boots with Secure Boot on and factory Microsoft
keys. The first boot opens MokManager, where the user picks "Enroll key from disk" and
the Krytis certificate on the ISO. Later boots reach the live session through shim →
Krytis-signed systemd-boot → a signed live UKI.

**Architecture:** The ISO ESP gets Dakota's layout (projectbluefin/dakota#1934,
`files/live-iso/build.py`): shim as `EFI/BOOT/BOOTX64.EFI`, plus `mmx64.efi`, the
Krytis-signed systemd-boot as `EFI/BOOT/grubx64.efi`, and the DER certificate at the ESP
root. The live kernel, live initramfs and command line become one signed UKI in
`EFI/Linux/`, which systemd-boot finds by itself and verifies through shim. Signing
happens in a keyed step (D1). ISO assembly itself stays keyless.

**Tech Stack:** `ukify` (in the image), `systemd-sbsign`, `oras` (already in
`publish.yml`'s mise tools), `live/src/build-iso.sh`, `scripts/iso-sd-boot.sh`,
QEMU/OVMF with Microsoft keys.

**Spec:** #1822 Scope items 6 and 8 ("The ISO booting with Secure Boot on").

## Decision D1: where the live UKI is signed (Design + Security Gate)

ISO builds need no signing key today, by design (#862, `build-iso.yml` header): a sealed
ISO embeds the already-signed `:sealed` image as it is. A live UKI has to be signed with
the db key, and its contents (the live initramfs from `live/Containerfile`'s Debian
dracut stage, and the live command line) only exist once the live container is built.

- **Recommended:** a keyed job in `publish.yml`, after `:sealed` is published, runs
  `mise run seal-live-uki`. That builds the live container from `:sealed`, runs ukify on
  its kernel, initramfs and the live command line, signs the result with the db key
  (Proton Pass, the same step that seals the image), and pushes it with
  `oras push ghcr.io/starlit-os/krytis-live-uki:<image-version>`.
  `build-iso --sealed` pulls the tag matching the payload's version and stays keyless.
  #862 holds, and the key is used in only one workflow.
- **Rejected:** giving `build-iso.yml` the `PROTON_PASS_PAT` for sealed ISOs. Simpler,
  but it reverses #862 and puts the key in a second workflow.
- **Rejected:** signing only the kernel and keeping an unsigned initramfs (systemd-boot
  plus the shim protocol verify the kernel only). The initramfs and command line would
  stay modifiable, and #1822 prefers a UKI.

The gate review confirms D1 before Task 1 starts. The tasks below assume the recommended
option.

## Global Constraints

- x86_64 only. The aarch64 ISO path stays as it is: no shim, Secure Boot off.
- ISO ESP files:
  - `EFI/BOOT/BOOTX64.EFI` (= `/usr/lib/krytis/secure-boot/shimx64.efi`)
  - `EFI/BOOT/mmx64.efi`
  - `EFI/BOOT/grubx64.efi` (= the payload image's signed
    `/usr/lib/systemd/boot/efi/systemd-bootx64.efi`; `sbverify` against `krytis-db.cer`
    before copying)
  - `EFI/Linux/krytis-live.efi` (the signed live UKI)
  - `Enroll Krytis Secure Boot key.cer` at the ESP root (Dakota's naming)
- The live command line moves into the UKI unchanged: today's `options` line from
  `build-iso.sh` with `LABEL=` set from `krytis/live_label` (`KRYTIS_LIVE`). A frozen
  command line means the label can't vary per build. `seal-live-uki` reads it from the
  same file.
- The unsealed ISO keeps today's layout byte for byte: systemd-boot as `BOOTX64.EFI` and
  the separate kernel and initrd BLS entry. `build-iso.sh` only switches layout when it's
  handed a live UKI.
- The Ventoy `boot/grub/loopback.cfg` path stays and isn't Secure Boot capable. Say so
  in `docs/skills/krytis-live-config.md`.
- The ESP size estimate (`ESP_TOTAL_MB`) must count the UKI, shim and mm.

## Review Focus

- **A live UKI from a different build than the payload** (the tag drifts, or a manual
  rebuild). Expect `build-iso --sealed` to refuse, not to ship a live session whose
  kernel doesn't match the installer payload. Task 2 asserts the UKI's
  `.osrel` `IMAGE_VERSION` equals the payload's.
- **A machine without Microsoft's third-party CA** (Secured-core). Expect the ISO not to
  boot with Secure Boot on (shim isn't trusted), and the docs to say to enable "Allow
  Microsoft third-party UEFI CA" or turn Secure Boot off. Task 4 doc line. Nothing can
  be tested here without hardware.
- **Booting with Secure Boot off.** Expect shim to chain without MokManager and the live
  session to come up. Task 3's `--secure-boot off` leg.
- **The user picks the wrong file in "Enroll key from disk",** or cancels. Expect a
  reboot to open MokManager again, with no partial state. Task 3 checks MokManager
  reappears after a cancel.
- **An unsigned or tampered live UKI.** Expect systemd-boot to refuse it with the MOK
  enrolled. Task 3's `unsigned-uki` control.

---

### Task 1: `mise run seal-live-uki` and the publish job

**Files:**
- Create: `mise/tasks/seal-live-uki`
- Modify: `.github/workflows/publish.yml` (a step after the sealed image is published,
  inside the job that already authenticates to Proton Pass)
- Modify: `docs/design/secure-boot-uki.md` (record D1 as decided)

**Interfaces:**
- Consumes: `localhost/krytis:sealed` or a ref given with `--image <ref>`, and the db key
  from `files/boot-keys/` (`mise run pull-keys`).
- Produces: `output/krytis-live.efi`, plus with `--push` the OCI artifact
  `ghcr.io/starlit-os/krytis-live-uki:<IMAGE_VERSION>` (media type
  `application/vnd.starlit.krytis.live-uki.v1+efi`, a single layer).
- `#USAGE flag "--image <ref>" default="localhost/krytis:sealed"`, `#USAGE flag "--push"`.

- [ ] **Step 1: Write the check first,** in the task: after signing, run
  `sbverify --cert files/boot-keys/db.crt output/krytis-live.efi`, check `.sbat` exists
  (part 1's assertion), and check `.cmdline` contains `root=live:LABEL=KRYTIS_LIVE`.
- [ ] **Step 2:** Implement it. Build the live container with
  `SOURCE_IMAGE=<image>` (the same build `iso-container-build` does), take its kernel and
  `initramfs.img` as `iso-sd-boot.sh` already extracts them, then
  `ukify build --linux … --initrd … --cmdline @file --os-release @<image>/usr/lib/os-release --secureboot-private-key … --secureboot-certificate … --signtool systemd-sbsign --sign-kernel`,
  with `SOURCE_DATE_EPOCH` pinned as `Containerfile.seal-uki` does.
- [ ] **Step 3:** Run `mise run seal-live-uki` on melog. The checks from Step 1 pass.
- [ ] **Step 4:** Add the publish step, which runs only when the sealed image was
  published.
- [ ] **Step 5: Commit** `feat(secure-boot): sign a live UKI at publish (#1822)`.

### Task 2: The ISO ESP layout

**Files:**
- Modify: `live/src/build-iso.sh` (new `--live-uki <file>` and `--shim-dir <dir>`
  options; switch to the Global Constraints layout when both are given)
- Modify: `scripts/iso-sd-boot.sh` and `mise/tasks/build-iso` (with `--sealed`, fetch the
  UKI with `oras pull` for the payload's version, check `.osrel` `IMAGE_VERSION` against
  the payload's, and pass both options)
- Modify: `mise/tasks/verify-iso-payload` (or whichever task inspects the finished ISO):
  assert the layout

**Interfaces:**
- Consumes: Task 1's artifact. Shim, mm and the certificate come from part 1's paths in
  the payload image.

- [ ] **Step 1: Write the ISO assertions first.** List the ISO's `EFI/efi.img` with
  `mdir` and check the five Global Constraints files are there. Check `BOOTX64.EFI` is
  byte-identical to shim, and that `grubx64.efi` and `krytis-live.efi` verify against
  the certificate. On the unsealed ISO, check `BOOTX64.EFI` is systemd-boot and there is
  no `EFI/Linux`.
- [ ] **Step 2:** Run them against today's sealed ISO. They fail.
- [ ] **Step 3:** Implement the layout and the version check.
- [ ] **Step 4:** Run `mise run build-iso --sealed` and `mise run build-iso`, then the
  assertions. Both pass.
- [ ] **Step 5: Commit** `feat(live): shim + signed live UKI on the sealed ISO (#1822)`.

### Task 3: Boot the ISO with Secure Boot on

**Files:**
- Modify: `mise/tasks/iso-boot-live`: add `#USAGE flag "--secure-boot <mode>"` with
  `off` (default, today's behaviour) or `microsoft` (factory Microsoft-keys varstore,
  fresh copy), and `#USAGE flag "--enroll-from-disk"`
- Modify: `docs/skills/secure-boot.md` (the keystroke sequence and what each leg proves)

- [ ] **Step 1: Write the `--enroll-from-disk` flow.** Boot with `--secure-boot microsoft`.
  Shim refuses `grubx64.efi` and opens MokManager. Drive it through the QEMU monitor with
  `sendkey`: "Enroll key from disk" → the ESP volume → `Enroll Krytis Secure Boot key.cer`
  → Continue → Yes → Reboot. Work out the delays from `screendump`s, as part 2's
  `shim-boot-test` does, and share the helper with it (`scripts/e2e-lib.sh`).
- [ ] **Step 2:** Run it. SSH into the live VM comes up, and `mokutil --sb-state` reports
  `SecureBoot enabled`.
- [ ] **Step 3: Control without enrolling.** Run `--secure-boot microsoft` without
  `--enroll-from-disk`. Expect no SSH within 180 s, and a `screendump` showing MokManager.
- [ ] **Step 4: `unsigned-uki` control.** Strip the live UKI's signature in a copy of the
  ISO's ESP image (`sbattach --remove`), with the MOK enrolled. Expect no SSH within
  180 s.
- [ ] **Step 5:** Run `--secure-boot off`. The live session comes up as it does today.
- [ ] **Step 6: Install from the Secure Boot-on live session** with part 3's wrapper, then
  boot the installed disk with the same varstore. It reaches the desktop with no second
  MokManager prompt (the MOK is already enrolled). This is the end-to-end target #1822
  describes.
- [ ] **Step 7: Commit** `test(live): boot the sealed ISO with Secure Boot on (#1822)`.

### Task 4: User docs

**Files:**
- Modify: `docs/secure-boot-enrollment.md` (booting the ISO with Secure Boot on: the
  MokManager screens, "Enroll key from disk", the certificate file name, the third-party
  CA note for Secured-core PCs)
- Modify: `docs/skills/krytis-live-config.md` (layout, D1, Ventoy has no Secure Boot)

- [ ] **Step 1:** Write both, quoting the screen titles exactly as Task 3's `screendump`s
  show them.
- [ ] **Step 2:** Run `mise run docs-links`. Passes.
- [ ] **Step 3: Commit** `docs(live): booting the ISO with Secure Boot on (#1822)`.

## Verification for the PR

On melog: `mise run seal-live-uki`, `mise run build-iso --sealed`, `mise run build-iso`,
the ISO layout assertions, `mise run iso-boot-live --secure-boot microsoft --enroll-from-disk`,
both controls, `mise run iso-install-test` from that session followed by
`mise run boot-test` on the result, and `mise run docs-links`. Also one `publish.yml`
dispatch with sealed publishing on, to show the artifact gets pushed.
