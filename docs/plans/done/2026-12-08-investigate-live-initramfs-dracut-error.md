# Live initramfs dracut `shutdown` module error

Tracked in [Krytis #1806](https://github.com/starlit-os/krytis/issues/1806). **Status (2026-12-09): done.**
The owner chose to fix now and approved `--omit shutdown` with unsigned debug ISOs only
(no `seal-live-uki` or `live-shim-boot-test`). Results: § Verification results.

## Why

Every `build-iso` logs this while stage 2b of `live/Containerfile` (`initramfs-builder`) cross-builds
the live initramfs with Debian's dracut:

```
dracut-install: ERROR: installing 'poweroff'   (also 'reboot', 'halt')
dracut[E]: FAILED: /usr/lib/dracut/dracut-install … -a umount poweroff reboot halt losetup stat sleep timeout
```

The build carries on. The issue asks three things: what is actually missing, whether it matters,
and to fix it either way.

## Findings so far (2026-12-08, inspection only, no build)

All of these came from images already in local storage on melog. Nothing was rebuilt.
`localhost/krytis-live-initramfs:latest` is the stage 2b image that `mise run seal-live-uki`
tags, built 2026-12-05. `localhost/krytis-installer:latest` is a stage 3 live root.

1. **Only the three binaries are missing. The module itself is still installed.** `lsinitrd
   /tmp/initramfs.img` lists `shutdown` under "dracut modules". The initramfs has `/shutdown`,
   `umount`, `losetup`, `stat`, `sleep`, `timeout`, `systemctl`, `systemd-shutdown` and
   `hooks/shutdown/25-dm-shutdown.sh`, but no `poweroff`, `reboot` or `halt`.
2. **Why they're missing.** The stage has `systemd` 257.13-1~deb13u1 (a dependency of
   `dracut-core` via `udev`), but `systemd-sysv` isn't installed. `dpkg -l systemd-sysv` reports
   `un`. In trixie, `systemd-sysv` 257.13-1~deb13u1 ships `/usr/sbin/{halt,poweroff,reboot}` as
   symlinks to `../bin/systemctl`. It is 65 kB to download and 97 kB installed, and depends only on
   `systemd` of the same version. Debian dracut 106-6's `modules.d/99shutdown/module-setup.sh`
   runs `inst_multiple umount poweroff reboot halt losetup stat sleep timeout`. A missing name
   fails that call but doesn't stop the install. `inst "$moddir/shutdown.sh" "$prefix/shutdown"`
   and the hook directories still go in.
3. **What the half-installed module would do.** `/shutdown` ends with `$ACTION -f -n`, then
   `emergency_shell --shutdown`. With `poweroff` missing, that is "not found", followed by an
   emergency shell. The live command line carries `rd.shell` (`live/src/live-cmdline.sh`), so
   power-off would hang at a shell, the hang that upstream dakota-iso `8ff32cc0` reported
   (`docs/skills/krytis-live-config.md` § Live media want `dracut --omit shutdown`).
4. **Why it probably never runs on the ISO inspected here.** systemd-shutdown re-enters the initramfs only if
   `/run/initramfs/shutdown` exists. The only thing that would put it there is the live root's
   `dracut-shutdown.service`, which is krytis's freedesktop-sdk dracut, enabled in
   `sysinit.target.wants`. Its `ExecStop=/usr/lib/dracut/dracut-initramfs-restore` runs because
   `dmsquash-live-root.sh` calls `need_shutdown` (`/run/initramfs/.need_shutdown`). That script
   looks for an image at `/{efi,boot,boot/efi}/<machine-id>/<kver>/initrd`,
   `/lib/modules/<kver>/initrd`, `/boot/initramfs-<kver>.img`, `/boot/initr*<kver>*`,
   `/boot/initramfs-linux.img`, `/boot/initrd.img` and `/initrd.img`. In the inspected live root
   (`localhost/krytis-installer:latest`), `/boot` and `/efi` are empty and the image is at
   `/usr/lib/modules/<kver>/initramfs.img`. So on that ISO the script should print "No initramfs
   image found to restore!" and exit 1, and `/run/initramfs/shutdown` never appears. Power-off is
   then a plain systemd-shutdown. **[INFERENCE: read from the files of one image, not seen at
   runtime.]** The verification below observes it.
   This holds only for that root. Restore probes several paths. If a medium, or Ventoy or firmware,
   mounts something at `/boot` or `/efi` that holds a matching archive, restore unpacks *that*
   archive, and its own `/shutdown` (or lack of one) decides power-off. Omitting `shutdown` from
   stage 2b changes nothing for an archive that didn't come from stage 2b.

**Expected answer to "does it matter?"** Probably not at runtime for the fisherman ISO as built
today, because restore can't find an archive in that live root. The pre-change observation in
Verification step 1 is what settles it. It's still a latent hang. If restore ever found the stage 2b
archive itself (say, a dracut change to the search list), power-off on live media would end in an
emergency shell.

## Does #1939 / #1947 make this moot?

**It will once fisherman is retired. It doesn't yet.**

- The seed-and-migrate ISO (#1939, `mise run build-live-iso`) doesn't use `live/Containerfile`. It
  boots the image's own `/usr/lib/modules/*/initramfs.img` plus a `live.cpio` hook
  (`files/live-iso/build.py`). Debian dracut isn't involved, so this error doesn't exist on that
  path. The slim signed live UKI for it (#1943, open) is planned from the image's initramfs, not
  from stage 2b.
- #1947 deletes `live/` once the retirement criteria in `docs/design/live-installer.md` hold. #1945
  is closed. #1881 (the btrfs fs-verity kernel fix) and #1943 are still open as of 2026-12-08.
- Until then, fisherman's ISO is the published one, and stage 2b feeds **two** shipped artifacts:
  the initramfs in `build-iso`'s live root (and the Ventoy `images/pxeboot/initrd.img`), and the
  initramfs inside the signed live UKI. `mise run seal-live-uki` runs
  `podman build --target initramfs-builder`, and `publish.yml` runs `seal-live-uki --attach` on every
  sealed publish. The path that matters is therefore stage 2b, for both the unsigned and the
  sealed fisherman ISO. Stage 2a is a Fedora/bluefin path that krytis never takes.

Decision 1 below decides whether to fix this now or close it into #1947.

## Fix (recommended): `--omit shutdown` in stage 2b

Use this rather than adding `systemd-sysv`:

- It matches upstream dakota-iso `8ff32cc0`, which added `--omit "shutdown"` to its Debian
  cross-build "for every ISO" because returning to the initramfs on a read-only live root hangs.
- A live medium gains nothing from the return to the initramfs. systemd-shutdown attempts to detach
  the loop and DM devices and unmount the overlay itself.
- With `systemd-sysv` added instead, `/shutdown` would work in principle. It would also make the
  initramfs round-trip a real code path, one that has never been tested on live media.

### Files and edits

| File | Edit |
|---|---|
| `live/Containerfile` stage 2b | Add `--omit "shutdown"` to the `dracut` call, with a comment: why (#1806, dakota-iso `8ff32cc0`), and that the module would otherwise go in half-installed because `systemd-sysv` isn't in the stage |
| `live/Containerfile` stage 2a comment (the "fc44 … shutdown module cannot find poweroff/reboot/halt" line) | Leave the code alone. Optionally note that stage 2b omits the module. |
| `docs/skills/krytis-live-config.md` § Live media want `dracut --omit shutdown` | Rewrite "krytis exposure" and "Latent rather than observed" with the findings above: the module was half-installed, the `/shutdown` → missing `poweroff` → `rd.shell` emergency shell chain, and why the restore never fires. Then the fix and its verification. Drop the hard-coded `live/Containerfile` line numbers (107-110, 70-72), which drift. Cite the stage by name. Add one line saying this applies only to fisherman's ISO and goes away with `live/` (#1947). |

No element, task or `Containerfile*` of the image changes. `live/Containerfile` is a
`Containerfile*`, though, so the "changes nothing on the image" exemption doesn't apply
mechanically. The PR body should say why `mise run build`/`boot-test` aren't needed (the
krytis image is untouched) and what verified the change instead (below).

## Verification

Heavy jobs: build the ISO from a pinned base image. Run nothing else. **No `mise run build`, no
`boot-test`.** Check `pgrep` and the lock first (AXEL.md), and run each step in a Rex pane under
`heavy-lock`. `iso-boot-live` needs root for `/dev/kvm`.

The PR answers whether the old error mattered at runtime, so the before/after comparison is
required. Both ISOs must come from the **same base image**. Before anything else, tag the base
(`podman tag localhost/krytis:latest localhost/krytis:gh1806-base`, inside the locked command) and
record its image ID and `IMAGE_VERSION`.

The runtime checks are the same for both ISOs. Over SSH (liveuser/`live`, port 2224):

- (a) Restore outcome. Record whether `/run/initramfs/.need_shutdown` and
  `/run/initramfs/shutdown` exist, what `/boot` and `/efi` hold, and, after shutdown, what the
  serial log shows for `dracut-shutdown.service` / `dracut-initramfs-restore` ("No initramfs image
  found to restore!", or an unpack).
- (b) Natural power-off: guest-initiated, not a QEMU `quit`. Send `system_powerdown` on the
  monitor (an ACPI power-button press, which logind turns into a power-off). Pass if QEMU exits by
  itself within 90 s and the serial log ends in `reboot: Power down`. Fail on `emergency`,
  `poweroff failed`, or a hang that `e2e_qemu_stop` has to kill.
- (c) Natural reboot: boot again and run `systemctl reboot` in the guest. Pass on
  `reboot: Restarting system` followed by a new boot banner. If polkit refuses liveuser, run it in
  the owner's Rex pane.

- [x] **Step 1, the baseline (old guest).** Use an existing debug fisherman ISO only if its
      provenance is known: the commit it was built from and the base image ID, matching
      `gh1806-base`. (The ISOs in `output/` on melog as of 2026-12-08 are seed-and-migrate
      `krytis-live-seed.iso`, which doesn't qualify.) Otherwise, run
      `mise run build-iso --debug` from `origin/main` against `gh1806-base`. Record the ISO's
      checksum and the build log's dracut lines. Run (a)–(c) and save the serial logs. Also record
      the baseline module list from that same build:
      `lsinitrd` of the stage 2b image (or of `images/pxeboot/initrd.img` on the ISO). Use this
      baseline for the comparison, not the 2026-12-05 count in Findings 1.
- [x] **Step 2, the patched stage.** (Covered by Step 3's ISO build: the same stage, same base, and `lsinitrd` of its installer image.) Run
      `mise run heavy-lock -- podman build --target initramfs-builder --build-arg TARGET=krytis --build-arg SOURCE_IMAGE=localhost/krytis:gh1806-base -t localhost/krytis-live-initramfs:gh1806 live/`.
      The log must have no `dracut-install: ERROR` and no `dracut[E]: FAILED`. The `lsinitrd`
      module list must equal Step 1's list minus `shutdown`, and `/shutdown` must be absent.
- [x] **Step 3, the patched ISO.** On the branch, run `mise run build-iso --debug` against
      `gh1806-base`, then the locked `iso-boot-live` script (AXEL.md § `iso-boot-live` the same way).
      Run (a)–(c) and save the serial logs.
- [x] **Step 4, compare.** Put a before/after table in the PR: restore outcome, power-off result
      and time, and reboot result. If the baseline already powered off and rebooted cleanly, the
      PR says the old error didn't matter at runtime on this ISO, and that the change removes the
      build error and the latent hang. If the baseline hung, the PR says the error did matter.
- [ ] **The sealed path** (not run: the owner approved the unsigned test only) (`seal-live-uki` → `live-shim-boot-test`) uses the same stage and needs the
      signing keys (`pull-keys`). See Decision 3.

## Steps

- [x] Owner: Decisions 1–3.
- [x] Edit `live/Containerfile` stage 2b.
- [x] Update `docs/skills/krytis-live-config.md` in the same commit.
- [x] `mise run docs-links`
- [x] Verification steps 1–4 (baseline first), each heavy step under `heavy-lock`. Paste the serial-log excerpts into the PR.
- [x] Open the PR. The body says why image gates don't apply and links the evidence. `Closes #1806`.
- [x] `git mv docs/plans/2026-12-08-investigate-live-initramfs-dracut-error.md docs/plans/done/` in the same PR, after the evidence is recorded.
- [ ] Cleanup report: the `localhost/krytis-live-initramfs:gh1806` and `localhost/krytis:gh1806-base` tags, both ISOs (baseline and patched),
      `/var/tmp/krytis-install.img`, `/var/tmp/krytis-scratch.img` and
      `/var/tmp/krytis-qemu-live-vars.fd` if this run created them, with `du` sizes. Offer to delete them.

## Verification results (2026-12-09, melog)

- **Base image:** one image for both ISOs, `localhost/krytis:gh1806-base` = image ID
  `680369b37296`, `IMAGE_VERSION="26.08.202612091015"`, built from `6c3047fd` (#2008's
  head, gated and boot-tested). It changes nothing under `live/` against `fe1a9376`.
- **ISOs:** `mise run build-iso --debug` under `heavy-lock`. Baseline from a detached
  `fe1a9376` worktree, patched from `c66657e4`. SHA-256 `b8a988b9…` (baseline) and
  `d203afdb…` (patched).
- **Build log:** the baseline has the four lines (`dracut-install: ERROR: installing
  'poweroff'`, `'reboot'`, `'halt'`, `dracut[E]: FAILED: … umount poweroff reboot halt losetup
  stat sleep timeout`). The patched build has none.
- **Module list** (`lsinitrd --mod` of each installer image's initramfs): the baseline has 34
  modules, the patched one 33. `diff` is exactly `< shutdown`. `/shutdown` is in the baseline
  only, and neither has `poweroff`, `reboot` or `halt`.
- **Runtime** (`iso-boot-live`, SSH as liveuser):

  | | baseline (`fe1a9376`) | patched (`c66657e4`) |
  |---|---|---|
  | `/boot`, `/efi` | empty, not mounted | empty, not mounted |
  | `/run/initramfs` before | `.need_shutdown live livedev log squashfs` | same |
  | restore (stop `dracut-shutdown`) | `status=1`, no `shutdown` appears | same |
  | guest `systemctl reboot` | `reboot: Restarting system`, second boot, SSH back | same |
  | guest `systemctl poweroff` | QEMU exited by itself after 16 s, `reboot: Power down` | after 19 s, same |
  | emergency shell / `failed!` in serial | none | none |

**Conclusion.** The old error didn't matter at runtime on this ISO: restore found no archive,
so systemd-shutdown never re-entered the initramfs. The change removes the build error and the
latent hang that a restored stage 2b archive would have hit.

## Risks

- **The live boot path changes.** Omitting a module changes the initramfs that both the live ISO
  and the signed live UKI boot. `shutdown` runs nothing at boot, since it only installs `/shutdown`
  and hook directories, so the boot risk is low. Step 1's module-list diff checks that nothing
  else dropped out with it.
- **Finding 4 doesn't hold on some boot.** If restore finds and unpacks the stage 2b archive,
  `--omit shutdown` is the fix: that archive has no `/shutdown`, so systemd-shutdown doesn't
  re-enter it. If restore finds a *different* archive (one under a mounted `/boot` or `/efi`), this
  change does nothing for it. Record that in the skill as a known gap rather than claiming
  power-off is fixed for every medium.
- **Wasted effort.** #1947 deletes this file. The edit is one line, and the cost is the verification
  runs.

## Decisions for the owner

1. **Fix now, or fold into #1947?** Recommended: fix now. Fisherman's ISO is still the published
   one, and every sealed publish builds the signed live UKI from this stage. The alternative is
   to record the findings in `krytis-live-config.md` only (a docs-only PR, no heavy jobs) and
   close #1806 as superseded by #1947. That leaves the build-log error and the latent hang until
   `live/` is deleted.
2. **Breakage Gate.** This changes the live media's initramfs (a boot path) and the input to the
   signed live UKI. Approve `--omit shutdown`, rather than adding `systemd-sysv`.
3. **How much to verify.** The before/after pair of unsigned debug ISOs is required to answer the
   issue's runtime question: two `build-iso --debug` runs and two live boots. Is that enough, given
   that the sealed UKI's initramfs comes from the same stage? Or should `seal-live-uki` (local
   keys) + `live-shim-boot-test` also run before merge?
