# Shim + MOK, part 4: the live ISO boots with Secure Boot on

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Issue:** #1822 (parent #1364) · **Status (2026-12-05):** Tasks 1–4 done on melog; left: a
`publish.yml` run that attaches the live UKI, then `--payload-image` on it. Was (2026-12-02): not started. Needs part 1
(shim, `mmx64.efi`, the certificate). Its full test needs part 3. Design and Security
Gates: decision D1 below changes where a signing key is used (approved 2026-12-02). Revised after entrapta's
review of `5136120` (PR #1847).

**Goal:** On x86_64, a sealed live ISO boots with Secure Boot on and factory Microsoft
keys. The first boot opens MokManager, where the user picks "Enroll key from disk" and
the Krytis certificate on the ISO. Later boots reach the live session through shim →
Krytis-signed systemd-boot → a signed live UKI.

**Architecture:**
- **The ISO's ESP** gets Dakota's layout (projectbluefin/dakota#1934,
  `files/live-iso/build.py`): shim as `EFI/BOOT/BOOTX64.EFI`, plus `mmx64.efi`, the
  Krytis-signed systemd-boot as `EFI/BOOT/grubx64.efi`, and the DER certificate at the ESP
  root.
- **The live boot files:** the live kernel, live initramfs and command line become one
  signed UKI in `EFI/Linux/`, which systemd-boot finds by itself and verifies through
  shim.
- **Signing** happens once, in `publish.yml` (D1). The signed UKI is attached to the
  exact sealed image manifest as an OCI referrer, and ISO assembly finds it by the
  payload's digest, so assembly stays keyless.

**Tech Stack:** `ukify` (in the image), `systemd-sbsign`, `oras` (already in
`publish.yml`'s mise tools; `oras attach` / `oras discover`), `live/src/build-iso.sh`,
`scripts/iso-sd-boot.sh`, QEMU/OVMF with Microsoft keys.

**Spec:** #1822 Scope items 6 and 8 ("The ISO booting with Secure Boot on").

## Decision D1: where the live UKI is signed (Design + Security Gate)

ISO builds need no signing key today, by design (#862, `build-iso.yml` header): a sealed
ISO embeds the already-signed `:sealed` image as it is. A live UKI has to be signed with
the db key, and its contents (the live initramfs from `live/Containerfile`'s Debian
dracut stage, and the live command line) only exist once the live container is built.

- **Recommended (entrapta concurs):** a keyed step in `publish.yml`, in the job that
  already authenticates to Proton Pass, runs `mise run seal-live-uki --image <sealed@digest>`
  and attaches the verified UKI to that manifest:
  `oras attach --artifact-type application/vnd.starlit.krytis.live-uki.v1 <ref>@<digest> krytis-live.efi`.
  The workflow already pushes OCI referrers, so this follows an existing pattern. The
  referrer is pushed **before** the `:sealed` tag is promoted to that digest. That way no
  `:sealed` exists without its live UKI. `build-iso --sealed` resolves the payload to a
  digest once and finds the UKI with `oras discover`. The image version is in the
  artifact's annotations for diagnostics only, because two rebuilds can share a version.
- **Rejected:** giving `build-iso.yml` the `PROTON_PASS_PAT` for sealed ISOs. Simpler,
  but it reverses #862 and puts the key in a second workflow.
- **Rejected:** a tag such as `krytis-live-uki:<IMAGE_VERSION>`. It can be ambiguous
  across rebuilds, and the referrer gives one lookup key.
- **Rejected:** signing only the kernel and keeping an unsigned initramfs (systemd-boot
  plus the shim protocol verify the kernel only). The initramfs and command line would
  stay modifiable, and #1822 prefers a UKI.

**A local, unpublished sealed image** (`localhost/krytis:sealed` from
`mise run seal-uki`) has no referrer. `build-iso --sealed` then fails with a message
naming two ways out: `mise run build-iso --sealed --seal-live-uki`, which runs
`seal-live-uki` locally with keys from `mise run pull-keys` and uses that output, or
`--payload-image` naming a published digest. It never falls back to an unsigned live
boot on a sealed ISO.

**D1 approved by the owner on 2026-12-02** (the recommended option).

## Global Constraints

- x86_64 only. The aarch64 ISO path stays as it is: no shim, Secure Boot off.
- **Both EFI fallback locations** the builder writes today, `EFI/efi.img` (El Torito) and
  the ISO9660 root's `EFI/BOOT/`, get the same Secure Boot layout:
  - `EFI/BOOT/BOOTX64.EFI` (= `/usr/lib/krytis/secure-boot/shimx64.efi`)
  - `EFI/BOOT/mmx64.efi`
  - `EFI/BOOT/grubx64.efi` (= the payload image's signed
    `/usr/lib/systemd/boot/efi/systemd-bootx64.efi`; `sbverify` against `krytis-db.cer`
    before copying)
  - `EFI/Linux/krytis-live.efi` (the signed live UKI)
  - `Enroll Krytis Secure Boot key.cer` at the root (Dakota's naming)
- **The UKI must match the ISO's live filesystem.** ISO assembly rebuilds the live
  container from the same payload digest, so check rather than assume. `ukify
  --sign-kernel` embeds a *signed copy* of the kernel in `.linux` (systemd v262
  `src/ukify/ukify.py`), so `.linux` can't be compared with the squashfs's `vmlinuz`.
  Instead:
  - `seal-live-uki` computes, from the unsigned inputs, the original `vmlinuz` SHA-256
    and a **module-tree digest**: the SHA-256 over the sorted
    `sha256sum` lines of every file under `/usr/lib/modules/<uname>/`, with paths
    relative to that directory, **except the top-level `initramfs.img`**: the live
    container replaces it with its own Debian-built initramfs, so it never matches the
    payload's (`scripts/live-uki-id.py`).
  - It embeds both, with the payload's **config digest** (its image ID, which survives
    push and `build-iso`'s gzip re-layout, unlike the manifest digest), as a custom UKI
    section (`ukify --section .krytis:@file`, a small key=value text; PE section names
    are limited to 8 bytes, so the `.krytisid` first written here can't exist). That section is inside
    the signed image, so it's authenticated by the UKI signature, unlike the OCI
    annotations, which are only for diagnostics.
  - `build-iso` verifies the UKI signature first, then reads `.krytis`, recomputes both
    hashes from the squashfs it just built, compares them along with `.uname`, and refuses
    on any mismatch, naming the differing value.
- The live command line moves into the UKI unchanged: today's `options` line from
  `build-iso.sh` with `LABEL=` set from `krytis/live_label` (`KRYTIS_LIVE`). A frozen
  command line means the label can't vary per build. `seal-live-uki` reads it from the
  same file.
- The unsealed ISO keeps today's layout byte for byte. `build-iso.sh` only switches
  layout when it's handed a live UKI.
- The Ventoy `boot/grub/loopback.cfg` path stays and isn't Secure Boot capable. Say so
  in `docs/skills/krytis-live-config.md`.
- The ESP size estimate (`ESP_TOTAL_MB`) must count the UKI, shim and mm.
- **Negative boot verdicts need evidence of the rejection** (shim's
  `Verification failed` / systemd-boot's `Security Violation` on the serial console, or
  OCR of a `screendump`). Use the same method and helper as part 2's `shim-boot-test`.

## Review Focus

- **A live UKI from a different build than the payload,** or a live container rebuild
  whose module tree differs. Expect `build-iso --sealed` to refuse. Task 2 checks the
  signed `.krytis` section (payload config digest, `vmlinuz` hash, module-tree digest)
  against the squashfs.
- **A machine without Microsoft's third-party CA** (Secured-core). Expect the ISO not to
  boot with Secure Boot on (shim isn't trusted), and the docs to say to enable "Allow
  Microsoft third-party UEFI CA" or turn Secure Boot off. Task 4 doc line. Nothing can
  be tested here without hardware.
- **Booting with Secure Boot off.** Expect shim to chain without MokManager and the live
  session to come up. Task 3's `--secure-boot off` leg.
- **The user cancels MokManager,** or picks the wrong file in "Enroll key from disk".
  Expect a reboot to open MokManager again with nothing enrolled. Task 3 runs this on a
  VM and records what happens.
- **An unsigned or tampered live UKI.** Expect systemd-boot to refuse it with the MOK
  enrolled. Task 3's `unsigned-uki` control, with the rejection on the console.

---

### Task 1: `mise run seal-live-uki` and the publish step

**Files:**
- Create: `mise/tasks/seal-live-uki`
- Modify: `.github/workflows/publish.yml` (a step between pushing the sealed manifest
  and promoting `:sealed`, inside the job that already authenticates to Proton Pass)
- Modify: `docs/design/secure-boot-uki.md` (record D1 as decided)

**Interfaces:**
- Consumes: a sealed image given as `--image <ref>` (`localhost/krytis:sealed` by
  default), and the db key from `files/boot-keys/` (`mise run pull-keys`).
- Produces: `output/krytis-live.efi`, carrying a signed `.krytis` section
  (`payload_config`, `uname`, `vmlinuz_sha256`, `modules_sha256`), and
  `output/krytis-live.json` with the same values plus the image version, for annotations
  and logs. With `--attach`, it adds an OCI referrer
  on `<ref>@<digest>` with artifact type `application/vnd.starlit.krytis.live-uki.v1`
  carrying those annotations.
- `#USAGE flag "--image <ref>" default="localhost/krytis:sealed"`, `#USAGE flag "--attach"`.

- [x] **Step 1: Write the checks first,** inside the task. After signing, check:
  - `sbverify --cert files/boot-keys/db.crt output/krytis-live.efi` passes.
  - `.sbat` exists with the `systemd-stub` record (part 1's check).
  - `.cmdline` contains `root=live:LABEL=KRYTIS_LIVE`.
  - `.krytis` exists, and its `vmlinuz_sha256` and `modules_sha256` equal values
    recomputed from the live container's unsigned kernel and module tree.
- [x] **Step 2:** Implement it.
  1. Resolve `--image` to a digest once.
  2. Build the live container from `<ref>@<digest>` (the same build
     `iso-container-build` does), and take its kernel and `initramfs.img` as
     `iso-sd-boot.sh` extracts them.
  3. Compute the `.krytis` values from the unsigned inputs, then run
     `ukify build --linux … --initrd … --cmdline @file --os-release @<root>/usr/lib/os-release --section .krytis:@krytis.txt --secureboot-private-key … --secureboot-certificate … --signtool systemd-sbsign --sign-kernel`,
     with `SOURCE_DATE_EPOCH` pinned as `Containerfile.seal-uki` does.
- [x] **Step 3:** Run `mise run seal-live-uki` on melog. The Step 1 checks pass.
- [x] **Step 4:** Add the publish step. Confirm the order in the workflow: push the
  sealed manifest by digest, attach the UKI, then promote `:sealed`. If the workflow tags
  as it pushes today, split those operations in this task.
- [ ] **Step 5: Commit** `feat(secure-boot): sign a live UKI at publish and attach it to the sealed digest (#1822)`.

### Task 2: The ISO ESP layout

**Files:**
- Modify: `live/src/build-iso.sh` (new `--live-uki <file>` and `--shim-dir <dir>`
  options; the identity comes from the UKI's signed `.krytis`, not from a side file. Switch both EFI locations to the Global Constraints layout
  when they're given, and refuse on any mismatch)
- Modify: `scripts/iso-sd-boot.sh` and `mise/tasks/build-iso`:
  - With `--sealed`, resolve the payload to a digest and `oras discover` its live-UKI
    referrer, then `oras pull` it.
  - Add `--seal-live-uki` for local, unpublished images (D1).
- Modify: `mise/tasks/verify-iso-payload` (or whichever task inspects the finished ISO):
  assert the layout in both locations

**Interfaces:**
- Consumes: Task 1's artifact and its JSON. Shim, mm and the certificate come from
  part 1's paths in the payload image.

- [x] **Step 1: Write the ISO assertions first.** For both `EFI/efi.img` (`mdir`) and
  the ISO9660 root (`xorriso -osirrox`):
  - The five Global Constraints files are present.
  - `BOOTX64.EFI` is byte-identical to shim.
  - `grubx64.efi` and `krytis-live.efi` verify against the certificate.

  On the unsealed ISO: `BOOTX64.EFI` is systemd-boot and there's no `EFI/Linux`, in both
  locations.
- [ ] **Step 2:** Run them against today's sealed ISO. They fail. *(No sealed ISO was on
  melog on 2026-12-04; the assertions were run against `build-iso.sh` output instead:
  the sealed test ISO passed and the unsealed one matched origin/main's byte for byte
  in loader config, entry, `BOOTX64.EFI` and `loopback.cfg`.)*
- [x] **Step 3:** Implement the layout, the digest lookup and the `.krytis` check.
- [x] **Step 4: Mismatch tests.** Hand `build-iso.sh` a UKI built from a live container
  with one module file changed. It refuses, naming both module-tree digests. Hand it a UKI
  whose `.krytis` was edited after signing. It refuses on the signature, before reading
  the section.
- [ ] **Step 5:** *(Partly, 2026-12-05: `--sealed --seal-live-uki` built and verified twice,
  with and without `--debug`; a full unsealed `mise run build-iso` wasn't rerun, its
  `build-iso.sh` output matched origin/main's instead; `--payload-image` waits for the
  first publish that attaches a live UKI.)* Run `mise run build-iso --sealed --payload-image <published digest>`,
  `mise run build-iso --sealed --seal-live-uki` (local image) and `mise run build-iso`,
  then the assertions. All pass.
- [ ] **Step 6: Commit** `feat(live): shim + signed live UKI on the sealed ISO (#1822)`.

### Task 3: Boot the ISO with Secure Boot on

> **As run (2026-12-05).** The legs live in a new `mise run live-shim-boot-test`
> (unprivileged; modelled on part 2's `shim-boot-test`) instead of flags on
> `iso-boot-live`, because MokManager can't be driven automatically: its first keypress
> resets the guest (part 2's quirk). `iso-boot-live` got `--ovmf-vars-template` and
> `iso-install-test` `--live-secure-boot` for Step 6. Results on
> `krytis-live-sealed.iso` (payload `87f3e98d…`): `off`, `mok`, `iso-root`, `no-mok`,
> `cancel`, `unsigned-uki` PASS; `manual-from-disk` (a person through noVNC) PASS, twice.
> Step 6: `mise run build-iso --sealed --seal-live-uki --debug`, then
> `mise run iso-install-test --live-secure-boot` (payload `08a3141f…`): the installer
> reported "trusted already (trust=mok): nothing queued", and the installed disk booted on
> the live VM's varstore through shim with no MokManager (`installed-enrolled: PASS`).

**Files:**
- Modify: `mise/tasks/iso-boot-live`:
  - `#USAGE flag "--secure-boot <mode>"`: `off` (default, today's behaviour) or
    `microsoft` (factory Microsoft-keys varstore, fresh copy)
  - `#USAGE flag "--enroll-from-disk"`
  - `#USAGE flag "--fallback <loc>"`: `eltorito` (default) or `iso-root`, to boot the
    ISO9660 root copy
- Modify: `docs/skills/secure-boot.md` (the keystroke sequence and what each leg proves)

- [x] **Step 1: Write the `--enroll-from-disk` flow.**
  1. Boot with `--secure-boot microsoft`. Shim refuses `grubx64.efi` and opens
     MokManager.
  2. Drive MokManager with part 2's helper in `scripts/e2e-lib.sh`: "Enroll key from
     disk" → the ESP volume → `Enroll Krytis Secure Boot key.cer` → Continue → Yes →
     Reboot.
- [x] **Step 2:** Run it. SSH into the live VM comes up, and `mokutil --sb-state` reports
  `SecureBoot enabled`. Repeat with `--fallback iso-root`.
- [x] **Step 3: Cancel.** Run `--secure-boot microsoft`, cancel at MokManager's first
  screen, and reboot. Assert nothing is enrolled, and that MokManager opens again
  (shim's rejection is on the console, and there's no SSH within 180 s). Record what each
  screen showed in `docs/secure-boot-enrollment.md` (Task 4).
- [x] **Step 4: `unsigned-uki` control.** Strip the live UKI's signature in a copy of the
  ISO's ESP image (`sbattach --remove`), with the MOK enrolled. Assert systemd-boot's
  rejection on the console and no SSH within 180 s.
- [x] **Step 5:** Run `--secure-boot off`. The live session comes up as it does today.
- [x] **Step 6: Install from the Secure Boot-on live session** with part 3's wrapper.
  Boot the installed disk on that same varstore (part 3's `iso-install-test --keep-vars …
  --shim-boot`). It reaches SSH with `mode=mok` and no second MokManager prompt. This is
  the end-to-end target #1822 describes.
- [x] **Step 7: Commit** `test(live): boot the sealed ISO with Secure Boot on (#1822)`.

### Task 4: User docs

**Files:**
- Modify: `docs/secure-boot-enrollment.md`:
  - booting the ISO with Secure Boot on
  - the MokManager screens and "Enroll key from disk"
  - the certificate file name
  - what cancelling does, as Task 3 observed it
  - the third-party CA note for Secured-core PCs
- Modify: `docs/skills/krytis-live-config.md`:
  - the layout in both EFI locations
  - D1 and the local `--seal-live-uki` path
  - Ventoy has no Secure Boot

- [x] **Step 1:** Write both, quoting the screen titles exactly as Task 3's `screendump`s
  show them. *(No `screendump`s: MokManager's text mostly doesn't reach the serial log.
  The owner checked every title on screenshots of a second `manual-from-disk` run,
  2026-12-05; that found screen 2's title (`Shim UEFI key management`), the SHA-1
  fingerprint, and an empty `images/` on the sealed ESP, all fixed.)*
- [x] **Step 2:** Run `mise run docs-links`. Passes.
- [ ] **Step 3: Commit** `docs(live): booting the ISO with Secure Boot on (#1822)`.

## Verification for the PR

On melog, in this order:

1. `mise run seal-live-uki`.
2. All three `build-iso` variants from Task 2 Step 5, then the ISO layout assertions.
3. `mise run iso-boot-live --secure-boot microsoft --enroll-from-disk`, with both
   `--fallback` values.
4. The cancel and `unsigned-uki` legs.
5. `mise run iso-install-test --keep-vars … --shim-boot` from that session.
6. `mise run docs-links`.

Also run one `publish.yml` dispatch with sealed publishing on. It must show the referrer
attached before `:sealed` moves.
