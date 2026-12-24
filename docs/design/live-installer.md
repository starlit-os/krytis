# Live Installer: Dakota's Seed-and-Migrate vs Fisherman

Status: **done.** Seed-and-migrate is the published ISO since 2026-12-24, and #1947 deleted
fisherman's. Decided as option B (owner, 2026-12-06): port seed-and-migrate as a second
ISO, keep fisherman's published until the new one met the retirement criteria below,
then retire fisherman. The rest of this document describes fisherman's side as it was then. Tracked in #1939. Investigation in #1823 (2026-12-05); this document records
what it found and why.

## Question

Should Krytis replace fisherman (the `tuna-os/bootc-installer` flatpak and its
backend, driven by krytis's `live` directory) with the GNOME OS-style live installer that
projectbluefin/dakota merged in projectbluefin/dakota#1934, run both, or stop?

## The two designs

**Fisherman (until #1947).** Its ISO build made a second operating system for
the live session: a Fedora/Debian-based root with a
Debian-built dracut `dmsquash-live` initramfs, packed into a squashfs. The ISO also
carried the payload as a read-only OCI layout with a `media-input.json` receipt
(#1479). The bootc-installer flatpak collected the choices into `recipe.json`, and
fisherman runs `bootc install to-filesystem` from that layout. Krytis glue:
the live session's configuration (with the TPM hidden, #1276), the shim chain and MOK after
install (#1822), the `fisherman-cleanup.bst` units (plain-text LUKS passphrase #1280, ~11 GB
scratch #1282; removed with the rest in #1947) and its ISO tasks. The user restarts into the installed system.

**Dakota's seed-and-migrate (projectbluefin/dakota `files/live-iso/`, `elements/iso/`).**
The ISO is a `systemd-repart --el-torito` hybrid image: an ESP (≤ 256 MiB, the El Torito
limit) and a read-only btrfs **seed** that already holds the image as a composefs
deployment. The live session is the image itself, booted with its own kernel and
initramfs plus a small hook (`sprout`) that adds zram as the seed's writable device.
To install, the service partitions the target, runs `btrfs device add`, then removes
zram and the seed: btrfs moves the data while the session keeps running. It enables
fs-verity, checks the repository, writes the boot entry, and the account is created
while the data moves. **No restart into an installer, and no second OS.** Upstream
status as of 2026-12-06: merged 2026-11-30; Dakota publishes this ISO nightly
(projectbluefin/dakota#1964) and makes its ISOs from the dakota repository
(projectbluefin/dakota-iso#493, open only for its author to close).

## What the prototype showed (#1823 steps 3–7)

Built with projectbluefin/dakota's `files/live-iso/build.py` in a container of the Krytis image (the image already
has bootc's `cfs`, btrfs-progs, systemd-repart, mtools, GTK4/libadwaita), from
`ghcr.io/starlit-os/krytis:latest` and from the published `:sealed` digest:

| Step | Result |
|---|---|
| Live boot under Umbriel/greetd | Works after three fixes: zram's compressor modules (CachyOS builds them as modules), greetd `[initial_session]` instead of GDM autologin, live masks for Krytis's first-boot units |
| Unencrypted install | 2 min 45 s; the session survives the move; the target boots without the medium |
| Account (owner chose a GTK app, step 5) | `homectl create` with krytis-firstboot's settings, after `btrfs device add`; the installed system boots to noctalia-greeter with the account, no VT wizard |
| Sealed finish (step 6) | Seed from `:sealed`; the finish places the image's signed UKI as bootc does and runs `krytis-secure-boot update`/`enroll`. Boots shim → systemd-boot → UKI under Secure Boot; `bootc upgrade --check` reports no changes |
| Encryption (step 7) | User passphrase as the LUKS key, FIDO2 enrolled at install when a key is present, TPM opt-in. Passphrase unlock verified under Secure Boot; FIDO2 unlock not yet tested on hardware |

Step 6 decisions (owner, 2026-12-05): the live session gets a **signed live UKI** with
a slimmer initramfs (no NVIDIA GSP firmware, about 110 of the 232 MB), signed at
publish like fisherman's was; the installer keeps its **copy of bootc's
boot setup** behind a VM test while bootc is asked for a command that does it (#1934).

## Comparison

| | Fisherman | Seed-and-migrate (prototype) |
|---|---|---|
| Restart after installing | Yes: boot the live ISO, install, then restart into the installed system | No: the live session becomes the installed system; the next restart is an ordinary one |
| Live session | A second OS (Fedora/Debian container + Debian dracut) | The Krytis image itself |
| Install time (VM, 40 GB virtio) | Not measured in #1823 | 2 m 45 s plain, 3.5 min sealed, 4.5 min encrypted |
| ISO size | 4.84 GB (`krytis-live-sealed.iso`, published 2026-11-01) | 4.65 GB at seed zstd level 3 since #1944, which removed about 2.3 GiB of empty seed block groups (6.8 GB before; Dakota's is 5.09 GB); [`live-iso.md`](../skills/live-iso.md) § Seed compression vs ISO size |
| Payload integrity | OCI layout + `media-input.json`, embedded byte-identically (#371) | Composefs repository in the seed; fs-verity on every object at install, `cfs --require-verity fsck`; the build checks the UKI's signed digest against the seed |
| Secure Boot | Signed live UKI via shim (#1822), chain + MOK after install | Same chain after install (reuses `krytis-secure-boot`); the live session needs the signed live UKI (decision B) |
| Encryption | Passphrase; TPM hidden by a udev rule (#1276); FIDO2 enrollment planned, not built (`docs/plans/done/2026-08-06-fido2-installer-enrollment.md`) | Passphrase, FIDO2 at install, TPM opt-in |
| Account | `krytis-firstboot` on a VT after the restart | GTK app in the session, while the data moves |
| Disk safety | bootc-installer's disk list; fisherman recipe validation | The service lists disks itself, re-checks name, disk sequence, serial and size before erasing, refuses the live medium, and only root or `wheel` may call it |
| Tests | `iso-install-test`, `iso-e2e-test`, `luks-install-test`, `tpm-install-test`, `fisherman-wrapper-test`, `verify-iso-payload` (local; no CI workflow runs them) | `live-iso-install-test` (#1945, local; plain and encrypted, installed boot with Secure Boot enforcing) |
| What Krytis maintains | The `live` directory (its Containerfile, `build-iso.sh` and `configure-live-krytis.sh` alone are 1,172 lines), `fisherman-cleanup.bst`, the ISO tasks; installer and backend are upstream releases (`installer-bundle-update`) | A port of Dakota's `files/live-iso/` + `elements/iso/` with Krytis patches (zram deps, greetd, masks, account app, sealed finish, encryption, GDBus instead of dbus-python), the signed live UKI, and new tests |
| Upstream direction | Dakota no longer builds its ISOs with it (projectbluefin/dakota-iso#493) | Dakota's production path, nightly |

## Known gaps before a port could ship

1. **Kernel: btrfs fs-verity false positives.** Our kernel lacks `254e15591ee4`
   (#1881). The prototype saw no `FILE CORRUPTED` reports, but that proves little: the
   bug only shows on 4 KiB reads of uncached data, and the kernel rate-limits the message
   (`docs/skills/bootc-vm.md` § A clean `FILE CORRUPTED` grep is not a pass). dakota-iso's
   QEMU check found strict fs-verity failing at every stage of the seed flow (written,
   seed, sprout, migrated, target alone) on a 7.3.7 kernel without the fix, while every
   read still returned correct data (`../dakota-iso/docs/btrfs-seed-qualification.md`,
   2026-12-02). A compressed seed with fs-verity is the case the bug hits. Wait for the
   fix, or ship the seed uncompressed for verity'd files, before relying on it, and don't
   turn verity off to pass.
2. **btrfs-progs 7.3** with Dakota's `--shrink` patch for the seed build. Done in
   #1944: the image's override builds 7.3 with the patch, `check-seed.py` fails again
   on unused space, and the ISO went from 6.8 to 4.65 GB.
3. **Installer service on GDBus.** Krytis has no `dbus-python`; the prototype drove
   the service's methods directly. Done in #1941: the service and client use GDBus, the
   service creates the account and applies the step 7 encryption options
   ([`docs/skills/live-iso.md`](../skills/live-iso.md) § The installer service).
4. **Installer screens:** passphrase, security key, TPM, the account page, keymap and
   timezone. Done in #1942 ([`live-iso.md`](../skills/live-iso.md) § The installer
   screens), including the launcher under Umbriel.
5. **Signed live UKI** with a slim initramfs (decision B). Done in #1943: signed at
   publish next to fisherman's live UKI, 146.6 MB, ESP 152 MiB
   ([`live-iso.md`](../skills/live-iso.md) § The signed live UKI). The ISO build itself is
   settled (owner, 2026-12-06, #1940): BuildStream builds the tools and installer tree
   (`elements/iso/`), and `mise run build-live-iso` runs `build.py` in `bst shell` against
   the published `:sealed` image ([`docs/skills/live-iso.md`](../skills/live-iso.md)).
6. **Tests:** an ISO install test equivalent to fisherman's, including the
   sealed finish (decision C's guard) and FIDO2 unlock on hardware.
7. **Noctalia's first-run dialog** in the live session (closed by `iso/installer.bst`
   since #1940), and the polkit rule replaced by the service creating the account itself
   (#1941).

## Options

- **A. Replace fisherman.** Port seed-and-migrate, close the gaps above, then retire
  fisherman's code and cleanup units. One live system (the image), no restart,
  and Krytis follows Dakota's maintained path instead of one Dakota left. Costs the
  most work up front (gaps 1–7) and drops fisherman's tested ISO path.
- **B. Run both for a while.** Port seed-and-migrate as a second ISO; keep fisherman as
  the published ISO until the new one meets the retirement criteria below, then retire it.
  The same work as A plus maintaining two ISO builds during the overlap.
- **C. Stop.** Keep fisherman; finish its FIDO2 enrollment plan. Least work now, but
  fisherman's main downstream has moved away, and the restart and second OS stay.

**Chosen: B, ending in A** (the recommendation, accepted 2026-12-06). The prototype answered every Krytis-specific
question (greetd, account, sealed UKI, encryption) with a working install, and the
remaining gaps are known and bounded. Keeping fisherman published until the new ISO
meets the criteria below avoids a period with no tested installer.

**Retirement criteria** (#1947 retires fisherman when all hold, with the owner's go):

1. The new ISO's install test (#1945) passes for a plain and a passphrase-encrypted
   install of the sealed image, each booting with Secure Boot enforcing and reporting
   `bootType: Uki`, no change from `bootc upgrade --check` and no failed units. These
   are the cases fisherman's `iso-install-test` and `luks-install-test` covered.
2. Our kernel carries the btrfs fs-verity fix (#1881, gap 1).

**Both held on 2026-12-23**, with the owner's go: #1881 is closed, and `live-iso-install-test`
passed plain (42/42) and encrypted (44/44) with the published `:sealed` image
(`sha256:4beafeed…`, tested in #2228). The public download switched on 2026-12-24, and then
fisherman's code went (#1947). The cleanup units stay in the image longer, for systems
installed from the old ISO.

FIDO2 unlock on hardware (#1946) and TPM aren't retirement criteria: fisherman offers
neither today, so the new ISO already covers more than it.

## Follow-ups

Under #1939:

| Issue | Work |
|---|---|
| #1940 | Port the live ISO build (elements, task, Krytis patches) |
| #1941 | Installer service on GDBus, creating the account itself |
| #1942 | Installer screens: encryption, account, keymap, timezone |
| #1943 | Signed slim live UKI |
| #1944 | btrfs-progs 7.3 with Dakota's `--shrink` patch, for the ISO build |
| #1945 | ISO install test (also the guard for the copied bootc boot setup) |
| #1946 | FIDO2 enrollment and unlock on hardware |
| #1947 | Retire fisherman's ISO and its code |
| #1934 | Ask bootc for a boot-setup command for existing deployments |
| #1881 | btrfs fs-verity kernel fix; gates making the new ISO the default |
