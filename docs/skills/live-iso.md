# Seed-and-migrate live ISO (`mise run build-live-iso`)

Load when building, changing or debugging the Krytis ISO, the public download since #1947: projectbluefin/dakota's
GNOME OS-style live installer, ported in #1940 as part of #1939. It replaced
fisherman's ISO, whose code #1947 deleted. Why:
[`docs/design/live-installer.md`](../design/live-installer.md). What fisherman's ISO taught
that still holds: § Lessons from fisherman's ISO.

## What is where

| Path | What | Upstream |
|---|---|---|
| `files/live-iso/` | `build.py` (the whole ISO build), `check-seed.py`, `extract.py`, `fix-layout.py`, `mkcpio.py`, the `initrd/` sprout hook, `installer/` (service, UI, live-session data) | projectbluefin/dakota `files/live-iso/` at the commit in `files/live-iso/UPSTREAM` (MIT, `LICENSE.dakota`) |
| `elements/iso/installer.bst` | The installer tree `build.py` lays into the seed's `/etc` and `/var`. Ships on the ISO only, never in the image | dakota `elements/iso/installer.bst` |
| `elements/iso/live-tools.bst` | `files/live-iso/` at `/usr/libexec/dakota-live-iso` | dakota `elements/iso/live-tools.bst` |
| `elements/iso/tools.bst` | The stack `build.py` runs in: python3, systemd (repart), btrfs-progs, mtools, dosfstools, dconf, bootc (`cfs`), the two above | dakota `elements/iso/tools.bst` |
| `mise/tasks/build-live-iso` | Copies the image, builds `iso/tools.bst`, runs `build.py` in `bst shell` | dakota's `just iso IMAGE ORIGIN` recipe (its `live_iso.py` script) |
| `.github/workflows/build-live-iso.yml` | Manual CI build on krytis-vps, ISO as a 1-day artifact | none |

Every Krytis change in Dakota's files is marked with a `Krytis (#1823)` or `Krytis (#1940)`
comment, so `grep -rn 'Krytis (' files/live-iso` lists the carried delta. The internal
`dakota-*` names (unit names, the `dakota-live` filesystem label, `/usr/libexec/dakota-live-iso`,
`dakota-sealed-uki`) are kept on purpose: the label is read by the sprout hook, the live loader
entry and the installer, and keeping them makes upstream changes apply cleanly. The
user-visible strings in `build.py`, the installer's screens and its launcher say Krytis
(#1942).

**The unsigned boot folder's name (#2253).** An ISO without a live UKI has its kernel in
`EFI/Linux/bootc_composefs-<digest>/`, and an unsealed install keeps that folder. The digest
is the SHA-256 of `vmlinuz` followed by `initrd`, as bootc names it since 1.17.7
(bootc-dev/bootc#2769). Dakota still uses the 128-character image ID, which makes the kernel
path 163 characters long, and HP G10 firmware hangs on that (bootc-dev/bootc#2585). Keep the
short name when porting a Dakota change to that line. `daemon.py` finds the folder by its
prefix, so it doesn't care what follows.

## Syncing with Dakota

`files/live-iso/UPSTREAM` holds the projectbluefin/dakota commit both paths are in sync
with. `mise run live-iso-drift` lists the commits on Dakota's `testing` that touched
`files/live-iso/` or `elements/iso/` since then, and `live-iso-drift.yml` runs it every
Monday and keeps one issue open while there are any (#2161). Go through them commit by
commit, port or turn down each one, record what was turned down below, and move the commit
in `UPSTREAM`. Dakota's default branch is `testing`, not `main`: as of 2026-12-06 `main`
doesn't have `files/live-iso/` at all, so diffing against `origin/main` shows the whole
tree deleted.

**Turned down in the sync to `e7f3fb6` (2026-12-23, #2161).** A later upstream commit that
builds on one of these needs the same answer:

| Dakota | Why Krytis doesn't have it |
|---|---|
| `6ab1de7` `hold_nvidia_back()` | It keeps an NVIDIA image quiet until the first update moves the machine to the non-NVIDIA one. Krytis has one image, so `configure_target()` never switches |
| `c8aa37b` hand-over cover, `CreateTransientDisplay`, GDM timed login (`0d1d08d`) | No GDM and no hand-over (§ Known limits) |
| `c8aa37b` QR code, `0d1d08d` unlock choice and `luksAddKey` | Krytis's LUKS key is the passphrase; there is no recovery key to show (§ The installer service) |
| `c8aa37b` `icon.py` | Picks one of Bluefin's dinosaurs |
| `0d1d08d` `rootflags=x-systemd.device-timeout=infinity` | The image's own `50-root-device-timeout.toml` karg has it, inside the signed UKI |
| `0d1d08d` `polkit-live.rules`, `sudoers-live` | They make the live user root without a prompt. The installer doesn't need it, and the owner decided against it (2026-12-23) |
| `ac18d90` basic graphics entry | It is a second Type 1 entry with `nomodeset`. The published ISO boots the signed live UKI, whose command line is frozen, so it would only reach unsigned test ISOs |
| `ac18d90` GNOME lock and power dconf keys | Noctalia locks and suspends, not GNOME (§ The installer screens) |
| `ac18d90` strength bar | The pages show the policy's reason as text. `strength.py` itself is ported |

## Why the ISO is built outside BuildStream, from the published image

Owner decision on #1940 (2026-12-06): BuildStream builds the tools and the installer tree,
and the ISO itself is assembled by the mise task from a published image. Dakota can also
build the ISO entirely in BuildStream (`elements/iso/live.bst`, from `oci/bluefin.bst`).
Krytis has no `iso/live.bst`, because:

- The sealed image's UKI is signed in `publish.yml` with keys BuildStream never sees, and
  `build.py` fails unless that UKI's signed `composefs.digest` names the seed's boot image.
  An ISO built from an unsealed BuildStream artifact would carry a different image than
  the one users update to.
- `cfs` writes through `O_TMPFILE`, so the seed build needs about one image size of space
  where it runs. In a BuildStream sandbox that is the sandbox's tmpfs (Dakota notes this);
  in `bst shell` the task mounts work directories from disk instead.
- The ISO build pulls `:sealed` and never re-seals, so it needs no signing key.

## How the task runs `build.py`

1. `skopeo copy --preserve-digests --remove-signatures <image> oci:<work>/image:<origin>`.
   `--preserve-digests` because the installed system records the manifest digest, which
   has to be the registry's. `--remove-signatures` because an `oci:` layout can't hold the
   cosign attachments that `registries.d`'s `use-sigstore-attachments` makes skopeo carry
   along. Without it the copy dies with `Pushing signatures for OCI images is not
   supported` (seen on melog 2026-12-06). The source is still checked as it is read, so
   which policy is used matters. The task never uses the machine's own
   `/etc/containers/policy.json`, because a runner with a permissive one would accept an
   unsigned `ghcr.io/starlit-os/krytis` image. It passes `skopeo --policy` with
   `files/container-sigpolicy/policy.json`, the policy the image itself enforces, pointed at
   the checkout's `cosign.pub`. It also passes `--registries.d` with
   `files/container-sigpolicy/krytis.yaml`, without which skopeo finds no cosign signatures.
   Checked 2026-12-06: with a different key in the policy, the copy fails with `Source image
   rejected: cryptographic signature verification failed` before any layer is fetched.
2. `mise run bst build iso/tools.bst` (`--pull` passes through for bow).
3. `mise run bst shell --mount <work>/image /image --mount <work>/build /build --mount
   <work>/out /out iso/tools.bst -- -- unshare --map-root-user env WORK=/build
   ROOT_WORK=/build TMPDIR=/build … python3 /usr/libexec/dakota-live-iso/build.py /image /out
   <origin>`. The sandbox root is read-only, so everything `build.py` writes is one of those
   mounts. `ROOT_WORK` and `TMPDIR` go to disk too, or the seed tree lands in the sandbox's
   RAM.
   **`bst shell` runs as the calling user, not root** (`id` in it prints `uid=1000` on
   melog), and `mkfs.btrfs --rootdir` records each file's owner. #1940's first ISOs were
   built that way, and on the installed system 1031 of 1044 entries in `/etc`, `/etc/shadow`
   and `/etc/sudoers` included, belonged to uid 1000 (found by the #1941 VM test,
   2026-12-06). `unshare --map-root-user` inside the sandbox makes the build root, as it is
   in Dakota's BuildStream sandbox, and `build.py` now refuses to run as anyone else. The
   first `--` is mise's and the second bst's; with one, bst reads the command's own options
   (`-c`, `--map-root-user`) as its own.
   **When root runs `bst`** (krytis-vps, the bst2 container), the sandbox is already uid 0,
   without capabilities, and `unshare` fails with `write failed /proc/self/uid_map: Operation
   not permitted`. The task skips it there. `build-uid` in the element doesn't help: `bst
   shell` always takes the caller's uid. Reproduce with `BST_CONTAINER=true mise run build-live-iso`.
   **Two builds are never byte-identical**, so don't compare checksums across builds: btrfs
   lays out the compressed data differently, and composefs writes its `oci-manifest-…` stream
   differently each time. Every other file, owner and mode matched between a user's build, a
   repeat of it and a root build (2026-12-24). The ESP was identical.
   The task sets `REQUIRE_SEALED_UKI=1`, which makes `build.py` fail if the image has no
   `/boot/EFI/Linux/*.efi`. Without it, a signed but unsealed image would quietly become an
   ISO that installs a kernel/initrd entry. Pass `--allow-unsealed` to build from an
   unsealed image on purpose (development only).
   **Testing the live session from a local, unsealed build** (#510, 2026-12-24) hits two
   limits. `containers-storage:` fails with `Instructed to preserve digests`, so export first
   (`podman save --format oci-dir -o <dir> <tag>`) and pass `--image oci:<dir>`. The boot
   files then needed a 264 MiB ESP, over `ESP_MAX_MB`, because an unsealed image's separate
   initrd is 234 MiB. Raising the constant locally, uncommitted, is fine for a QEMU disk
   boot. `live-iso-install-test` covers the live session and the install, then fails its
   three Secure Boot checks, because the firmware refuses the unsigned installed disk.
4. `dakota-live.iso`/`.json` become `<output-dir>/krytis-live-seed.iso`/`.json`, moved
   under a lock (`<output-dir>/.build-live-iso.lock`) so two runs don't interleave. The old
   `.json` is deleted first and the new one moved last, so an interrupted run leaves an ISO
   with no `.json`, never an ISO beside another build's `.json`.

Each run gets its own work directory, `<output-dir>/live-iso-work.XXXXXX` (`mktemp`), so two
runs in one checkout don't delete each other's scratch, and a later run doesn't delete a
directory kept with `--keep-work`. The directory must be inside the checkout:
`mise run bst --container` mounts only the checkout (as `/src`), and the task translates the
paths for that case. It holds about three image sizes while the build runs and is removed
at the end unless `--keep-work`. A run killed with SIGKILL leaves its directory behind;
delete any `live-iso-work.*` that no running build owns.

No root, loop devices or mounts: `build.py` makes the filesystems with `mkfs.btrfs
--rootdir`, `mkfs.vfat`/`mcopy` and `systemd-repart --el-torito` on plain files.

## Seed compression vs ISO size

Measured on melog, 2026-12-06, from `ghcr.io/starlit-os/krytis:sealed`
(`sha256:09189824…`), btrfs-progs 7.1:

| `--zstd-level` | ISO | Data in the seed | Unused in the seed | `build.py` time |
|---|---|---|---|---|
| 3 (default) | 6,817,858,048 B (6.35 GiB) | 4,023,570,432 B | 2,407 MiB | 130 s |
| 15 (mkfs.btrfs's maximum) | 6,515,868,160 B (6.07 GiB) | 3,811,524,608 B | 2,322 MiB | 479 s |

Level 15 saves 4.4 % for almost four times the build time, so the default stays 3. The
bigger lever was the ~2.3 GiB of empty block groups that `--shrink` left in the seed.
Since #1944 the image's btrfs-progs override is 7.3 with projectbluefin/dakota's
empty-block-group patch (`patches/btrfs-progs/remove-empty-block-groups-before-shrink.patch`),
and `check-seed.py` fails the build again if the unused space comes back. It reads the
block groups (`btrfs inspect-internal dump-tree -t block-group`): any empty data block
group fails, and the 2 GiB limit no longer counts the second copy of DUP metadata, which
is most of a tight seed's `total_bytes - bytes_used` (256 of 344 MiB here) and would
otherwise fail a seed with more metadata (Codacy on #1968). `check-seed.py --self-test`
runs the rules on made-up listings. Measured on
melog, 2026-12-07, from the published `:sealed` image at level 3:

| btrfs-progs | ISO | Seed | Data in the seed |
|---|---|---|---|
| 7.1 (before #1944) | 6,817,858,048 B (6.35 GiB) | ~6.3 GiB | 4,023,570,432 B |
| 7.3 + shrink patch | 4,653,597,184 B (4.33 GiB) | 4,384,096,256 B | 4,023,050,240 B |

That is 4.65 GB. Fisherman's sealed ISO was 4.84 GB.

## The signed live UKI (`mise run seal-seed-live-uki`, #1943)

With Secure Boot on, the ISO boots shim → Krytis-signed systemd-boot → a signed live
UKI (owner decisions on #1823 step 6 and #1943). The
sealed image's own UKI can't boot the live session: its command line is frozen and has
no `root=LABEL=dakota-live`, no `dakota.live` and no live hook.

- **What's in it:** the sealed image's kernel; `iso/live-initramfs.bst`, which is
  `core/initramfs.bst`'s dracut configuration rebuilt without the NVIDIA and nouveau
  drivers (122.7 MiB against the image's 231.8 MiB on 2026-12-08, most of the difference
  being GSP firmware; the GPU driver loads from the live root after switch-root);
  Dakota's `live.cpio` hook, with the image's `systemd-loop@.service` for a start from a
  DVD drive, as a second initrd; and the live command line, with the boot
  image ID read from the sealed UKI's own signed `.cmdline`. Hook and command line come
  from `build.py`'s `live_hook()` and `live_options()` through
  `files/live-iso/live-uki-parts.py`, so the signed and unsigned live boots can't
  drift. The UKI is 146.6 MB, and the ISO's ESP 152 MiB of the 256 MiB El Torito cap.
- **Bound to the exact kernel:** the element records the SHA-256 of the `vmlinuz` it was
  built against (`vmlinuz-<uname>.sha256`), and the signing task refuses an image whose
  kernel has another hash, even with the same version string. The task resolves the
  image to its immutable ID once and uses that for every podman step.
- **The payload image's code never runs:** it only supplies files (`podman cp`: kernel,
  zram modules, `systemd-dissect`, kargs, `os-release`, the sealed UKI, whose `.uname` gives the kernel
  version). `ukify`, the EFI stub and `systemd-sbsign` all come from `bst shell
  iso/tools.bst`, built from the checkout, which assembles and signs the UKI with the key
  (Codacy on #1997). `build.py` also refuses a UKI whose signed `.krytis` section names
  another config digest than the input layout's (the original one: `fix-layout.py` may
  rewrite the config). The work directory is a 0700 `mktemp` inside `--output-dir`, which must be in the
  checkout so `bst shell` can mount it in container mode.
- **`--attach` refuses a foreign signature:** it only publishes a UKI signed with the
  certificate the image itself carries (`krytis-db.cer`), so a test key can't reach the
  registry and `--live-uki auto` never picks a UKI the ISO build would reject.
- **Where it's signed:** `publish.yml`, after the sealed digest is signed and before
  `:sealed` moves, attached to the `:sealed` manifest as an `application/vnd.starlit.krytis.seed-live-uki.v1`
  referrer annotated with the image's config digest. The live initramfs is named for its
  kernel (`initramfs-<uname>.img`), and the task refuses an image with another kernel.
- **How the ISO gets it:** `mise run build-live-iso --live-uki auto` (the default) looks
  the referrer up for the input image's manifest and config digest; a file path uses
  that file; `none`, or no referrer (with a warning), builds the unsigned live entry,
  which needs Secure Boot off. `require` fails instead; publish runs use it. With a UKI, `build.py` checks that its `.cmdline` names
  the seed's boot image, lays out shim as `BOOTX64.EFI`, the image's signed
  systemd-boot as `grubx64.efi`, MokManager, and the UKI as `EFI/Linux/krytis-live.efi`,
  which systemd-boot lists by itself. `build.py` refuses a UKI that `sbverify` doesn't
  accept against the image's `krytis-db.cer`. It also puts `Enroll Krytis Secure Boot
  key.cer` on the ESP: on a machine with only
  Microsoft's keys shim can't verify systemd-boot and opens MokManager, whose "Enroll key
  from disk" finds it. The installer deletes the UKI and that file from the target ESP.
  `--live-uki auto` falls back to the unsigned entry only when the referrer lookup
  succeeds and finds none; a missing `oras`, an auth or registry error stops the build.
  Several referrers for one image (a re-seal) pick the newest
  `org.opencontainers.image.created`, the digest breaking ties.
- **Testing without the real key:** `mise run seal-seed-live-uki --key-dir <dir>` signs
  with a throwaway `db.key`/`db.crt`, `mise run build-live-iso --live-uki <efi>
  --live-uki-cert <dir>/db.crt` accepts that signature, and `mise run live-iso-install-test
  --live-secure-boot --extra-mok <dir>/db.cer` boots the live ISO with Secure Boot on,
  Microsoft's keys, and both Krytis's and the throwaway certificate in MokList.
  The installer then finds Krytis's certificate already trusted and queues no MOK
  request (`krytis-secure-boot enroll --if-needed` says `trusted`), so the test checks
  for no `MokNew` in that mode and for exactly Krytis's certificate otherwise.
- **The live boot chain has to match the installed one, because PCR 7 is sealed in the
  live session.** With Secure Boot on, the installer binds the TPM slot to PCR 7 while
  running from the ISO (`daemon.py`, `--tpm2-pcrs=7`). shim extends PCR 7 with its own
  SBAT and MOK state, so a live medium that booted a different shim, or skipped shim,
  seals a value the installed boot never reproduces, and the first installed boot asks
  for the passphrase. Utah hit exactly this when its live medium booted systemd-boot
  without shim (projectbluefin/dakota-iso `8e6a9d88`, `dd1b2274`). Krytis holds by
  construction: `build.py` takes shim, MokManager and the signed systemd-boot from the
  payload image's `/usr/lib/krytis/secure-boot`, the same files the image installs.
  Keep it that way. A shim or loader from anywhere else, such as a newer download or a
  cached copy, breaks the seal silently. With Secure Boot off, the live session
  binds no PCRs and leaves sealing to `dakota-tpm-reseal.service` on the installed
  system.

## The installer service (`files/live-iso/installer/daemon.py`)

Dakota's service (`org.gnome.Installer1` on the system bus, `dakota-installer.service`) with
Krytis changes from #1941:

- **GDBus, not dbus-python.** Krytis doesn't ship dbus-python, so both the service and the
  GTK client (`ui/installer.py`) use `gi.repository.Gio`. The interface is in `INTERFACE`;
  method and signal names are Dakota's. Errors keep their D-Bus names
  (`org.projectbluefin.Installer.Refused`, `org.freedesktop.DBus.Error.AccessDenied`), and
  the client strips them with `Gio.DBusError.strip_remote_error`.
- **Who may call it:** root, or a `wheel` member whose **own** logind session is active and
  not remote. Dakota checked only that the user had an active session somewhere. The
  caller's PID comes from `GetConnectionCredentials`; when `GetSessionByPID` finds no session
  (an app the compositor started as a user service), the user's display session is checked
  instead, but not while the user has any remote session: that fallback can't tell who
  started the process, and the same user over SSH could start a user service (Codacy AI
  Reviewer on #1955). Verified in the VM: `nobody` is refused, and `live` calling from a
  `systemd-run --uid=live` service, outside any session, is let in.
- **`Install(device, ident, options)` options:** `encrypt` (default true), `passphrase`
  (it is the LUKS key, there is no recovery key), `fido2` (default:
  a key is plugged in), `fido2-pin`, `tpm2` (default false), `user-name`, `real-name`,
  `password`, `keymap`, `timezone`. Everything is checked before the disk is touched.
  The passphrase and the account password have to pass the image's password policy
  (`strength.py`, libpwquality with `/etc/security/pwquality.conf`: 8 characters, not a
  dictionary word). `homectl create` applies the same policy, but only after the disk is
  erased, so before #2161 a weak password cost the user the account page's work and the
  first boot asked again on the VT. The screens call the same module, so they never pass
  what the service refuses.
  `GetEncryptionOptions()` returns whether TPM enrollment is available and the security keys
  plugged in, for the encryption page (§ The installer screens).
- **The account** is created with `homectl create` and krytis-firstboot's settings
  (`--member-of=wheel --disk-size=35% …`), right after the target disk joins the filesystem
  and the zram device leaves it, while the seed's data is still moving. `--disk-size=35%`
  is of the free space then; on zram plus the seed it would be a tiny home (#1823 step 5).
  The password reaches homectl as `NEWPASSWORD` in its environment, never on the command
  line. Then `/var/lib/krytis/firstboot-done` stops krytis-firstboot from asking again.
  Without `user-name`, or when `homectl create` fails, no marker is written and the
  installed system's first boot asks on the VT as before; a failure doesn't stop the
  install.
- **Keymap and time zone** are written with `systemd-firstboot --force --keymap=…
  --timezone=…` at the end of the install, so they land in the `/etc` the installed system
  keeps: `KEYMAP=` and `XKBLAYOUT=` in `/etc/vconsole.conf`, and `/etc/localtime`. They are
  checked against `localectl list-keymaps` and `timedatectl list-timezones` first.
  `localectl set-keymap` and `timedatectl set-timezone` don't work from the service: in the
  VM test timedated answered "Access denied" to it and localed wrote nothing. This is what
  krytis-firstboot does too. That reaches the graphical side as well (#1957): with no
  layout in Krytis's Umbriel config, Umbriel uses localed's `X11Layout`
  (`src/input/system_keymap.cpp` in noctalia-dev/umbriel), which localed reads from
  `XKBLAYOUT` in `vconsole.conf`; and with no `[keyboard]` in `greeter.toml`,
  noctalia-greeter's compositor reads `XKBLAYOUT` from `/etc/vconsole.conf` itself. Both
  hold for a keymap chosen in krytis-firstboot. `live-iso-install-test` checks both on
  the installed system: `localectl status` shows `X11 Layout: de`; a headless Umbriel
  (`WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1`, its own `XDG_RUNTIME_DIR`, under
  `timeout`) logs `using the systemd-localed keymap: layout='de'` at its default level;
  and the greeter logs `keyboard: loaded system XKB config from /etc/vconsole.conf (…
  layout=de …)`. That greeter line only appears at `WLR_LOG=info` (the compositor's
  default is errors only), so the test restarts greetd once with it added to the
  greeter's command line, checks the restart, and reads the journal from a cursor taken
  before it, for up to 60 s. Don't add a layout to
  `greeter.toml` or `files/umbriel/input.toml`: it would override the user's choice.
- **The disk is checked again just before the wipe, then named by instance:**
  `check_disk()` compares the kernel's disk sequence number (`/sys/block/<name>/diskseq`,
  the first field of `ident`) and re-runs `disks.choose()`. It returns
  `/dev/disk/by-diskseq/<seq>`, and `wipefs`, `systemd-repart` and `sfdisk` get that link,
  never `/dev/sdb`. The partitions are `<seq>-part1` and `<seq>-part2` from then on, through
  the FIDO2 enrollment, `cryptsetup attach`, `btrfs device add` and the ESP writes. A kernel name is reused by the next disk plugged in; the by-diskseq
  link names one attached instance and disappears with it, so a disk swapped in between
  two commands makes the next one fail instead of erasing the replacement (entrapta's
  review of #1941).
- **Security keys: exactly one.** `systemd-cryptenroll --fido2-device=auto` fails with
  more than one key plugged in, and it runs after the disk is erased. `Install` refuses
  FIDO2 enrollment unless exactly one key is present and passes that key's path
  explicitly.
- **A disk that held a system before is released before it is erased** (#2165,
  ported from projectbluefin/dakota `0d1d08d`, after the `3ca251c` port base). The live
  session activates what it finds on a used disk: LVM volume groups, RAID arrays, LUKS
  mappings, and the file manager mounts what the user opens. Any of these keeps the kernel
  holding the old partitions, so `systemd-repart` fails, and an erase done first only
  leaves an empty disk that still can't be partitioned. `release_disk()` in `daemon.py`
  runs `disks.release_steps()`:
  1. Unmount every filesystem before touching any device, deepest mount point first,
     since one partition can be mounted inside another.
  2. Take the devices down top-down: swapoff, `vgchange --activate n`, `cryptsetup
     close`, `mdadm --stop`. A group or array with members on other disks is stopped as a
     whole.
  3. If a step fails, `end_users()` ends the processes that hold the disk (a working
     directory, an open file or the device itself; SIGTERM, then SIGKILL), logs `ended
     <name> (<pid>)`, and retries the step. The user has already confirmed the erase.
     Processes are found by device number through `/proc`, which is the same in every
     mount namespace, so a sandboxed app is found too, and the filesystems come from
     `/proc/self/mountinfo`, so the live root is never named.
  4. Wipe the signatures inside each partition before the disk's own. They outlive the
     partition table, so a new partition starting where an old one did is taken for a
     physical volume or RAID member again.

  `live-iso-install-test` builds that disk before the real install (`USED_DISK`: a
  mounted ext4, a mounted RAID 1, LVM on LUKS with a mounted volume and active swap, and
  plain LVM, with two programs holding it), then checks the holders were ended and
  nothing of it is left.
- **The install blocks sleep and shutdown while it runs** (#2166, from Dakota
  `ac18d90`). On battery `config/logind-lid.bst` suspends on lid close, in the live
  session as on an installed system. `_install()` holds `systemd-inhibit
  --what=sleep:shutdown:handle-lid-switch:handle-suspend-key:handle-hibernate-key
  --mode=block … sleep infinity` (`block_sleep()`) for the whole install, success or
  failure, and ends it after. The daemon holds the lock, not the user session, because
  the install outlives the session that started it; if the daemon dies, systemd ends the
  `sleep` with it and the lock goes too. `live-iso-install-test` checks `systemd-inhibit
  --list` for the `Krytis installer` lock mid-install and for its absence after.
- **The installed system's kargs are the live command line, filtered.** `daemon.py`
  copies `/proc/cmdline` minus a deny-list (`initrd=`, `systemd.mask=`, `root=`, …), so
  any karg a live boot entry adds reaches the installed system unless it's listed there.
  Dakota added a "basic graphics" entry with `nomodeset` (`ac18d90`) and had to add
  `nomodeset` to its filter, or the installed system boots without its GPU driver. Port
  the entry and the filter line together.
- **`LIVE_MASKS` masks system units only.** `build.py` turns the list into
  `systemd.mask=` arguments on the live command line, which `systemd-debug-generator`
  applies to PID 1 only; it isn't installed as a user generator. The live user's own
  manager still starts `starlit-update-user.timer` (`config/starlit-update.bst`: `mise
  upgrade`, `flatpak update --user`) and the user instance of `podman-auto-update.timer`.
  Both are `OnCalendar=daily`, so they only fire in a live session that crosses
  midnight. A user unit has to be masked in the live home instead, as
  `elements/iso/installer.bst` does for the keyring units (`/dev/null` links under
  `.config/systemd/user`). Check which manager runs a new updater or first-boot job
  before relying on `LIVE_MASKS` (projectbluefin/dakota-iso `711594fe` hit the same
  split with a user-level Homebrew preinstall). Fix: #2167.

To drive it without the UI (tests, debugging), as root in the live session of a
disposable test VM. The passphrase and password are command-line arguments here, visible
in `ps` and the shell history, so use throwaway test values, never real ones:

```bash
C='gdbus call --system -d org.gnome.Installer1 -o /org/gnome/Installer -m org.gnome.Installer1.'
${C}GetDisks
${C}Install vda '<ident from GetDisks>' "{'encrypt': <true>, 'passphrase': <'…'>, 'fido2': <false>,
  'user-name': <'ada'>, 'real-name': <'Ada Lovelace'>, 'password': <'…'>, 'keymap': <'de'>,
  'timezone': <'Europe/Stockholm'>}"
${C}GetStatus
```

A root shell on the live ISO's serial port needs no change to the kernel command line:
the two SMBIOS credentials in [`bootc-vm.md`](bootc-vm.md) § An interactive root shell on
a sealed install with no account yet work on the live session too.

## The installer screens (`files/live-iso/installer/ui/installer.py`)

Dakota's GTK4/libadwaita window, with Krytis's pages between the disk and the install
(#1942): welcome → disk (with the encryption switch) → **Keyboard and Time Zone** →
**Encryption** (only when it is on) → **Your Account** ("Install") → "Erase and Install" →
progress → result. Each page checks its own fields and keeps its button off with the reason shown;
the service checks everything again before it erases anything.

- **Encryption:** the passphrase twice; a security key switch, enabled only when exactly
  one key is plugged in (with a button to look again), and its PIN row once it is on; a
  TPM switch, off by default. It requires TPM 2.0 and a deployment UKI with
  `.pcrsig` and a `.pcrpkey` matching the shipped pin. The ISO builder records
  the deployment key and signature in the seed because the live stub sees a different UKI.
  With Secure Boot on, repart binds PCR 7 and signed 11 immediately. With it
  off, the temporary slot has **no PCR binding** until Secure Boot is enabled
  and `dakota-tpm-reseal.service` succeeds. The late service needs this temporary
  slot because the final policy only unlocks in the initrd. Verify the resulting
  token with `mise tpm:status`. See `docs/skills/secure-boot.md` § TPM root unlock (#368).
- **Your Account:** full name, user name (filled in from the first word of the full name
  until the user types their own, with a guard so filling it doesn't re-trigger the
  handler), password twice. The user name rule is the service's `USER_NAME`.
- **Keyboard and Time Zone** (first): searchable lists from `localectl list-keymaps` and
  `timedatectl list-timezones`, defaulting to the live session's `vconsole.conf` and
  `/etc/localtime`.
- **Which layout each secret is typed in.** The account password is typed at the greeter
  in the chosen layout (#1957), and the passphrase at the disk's start-up prompt in the
  layout the service put on the ESP (#1989, § The start-up prompt's keyboard layout). So
  the keyboard page comes first, and the live session's layout follows it. The exception
  is a keymap missing from `kbd-model-map` (`cz`, `pt`, `neo`): its prompt stays US, so the
  Encryption page is US too and says so. `prompt_follows()` in the window and
  `_prompt_keymap()` in the service hold the same rule; change them together. If the
  prompt's layout changes after a passphrase was typed, the page clears it. It's switched with
  `umbriel config set input.keyboard.layout '<xkb>'` (and `.variant`), an in-memory
  override that needs no root and writes nothing. The list offers console keymaps
  (`localectl list-keymaps`, what the service accepts), so the window maps them to XKB
  with `/usr/share/systemd/kbd-model-map`, the table systemd-firstboot and localed use
  (`de-latin1` → `de`, `uk` → `gb`, `dvorak` → `us` + `dvorak`). Raised by the Codacy AI
  Reviewer on #1983, whose suggested fix (apply the chosen layout before the passphrase)
  would have broken a non-US passphrase at boot, since the prompt was always US then.
- **A failed start keeps what was typed** (#2161). Preparing the disk can fail and be tried
  again. The pages and `Install`'s options are dropped only once the service says
  `installing`, so the user picks a disk again and pages through. Don't clear them when
  `Install` returns: it returns before the disk is touched.
- **The apps notice** (#2161). The service starts `flatpak preinstall` as the transient
  unit `dakota-flatpak-preinstall` when the install is finished, and the last page says the
  apps are coming. The window asks systemd, not the service, because "Keep Using Krytis"
  stops the service. Closing the page keeps the process alive without a window
  (`hold()`) until the unit ends, to send the notification.
- **The window's Wayland app ID is the program name**, `installer.py` for a script, not the
  `application_id`. `GLib.set_prgname()` sets it to `org.projectbluefin.Installer`, the
  desktop entry's name; without a match the window has no icon and notifications have no
  app.
- **The disk page's header button** says Continue and is visible only on the disk page;
  the later pages have their own button. On the later pages it would start the flow over.
- **No Secure Boot switch.** Dakota's switch was about enrolling Dakota's own key. A
  sealed Krytis image always gets the shim chain and a MOK request (`_finish_sealed`), and
  the service now reports `mok_queued` for it, so the result page shows "One Secure Boot
  step is left" with the service's message, which names Krytis's MOK password.
- **The launcher** (`data/org.projectbluefin.Installer.desktop`, in `/etc/xdg/autostart`)
  has no `OnlyShowIn=GNOME;` any more; `umbriel-session.target` pulls in
  `xdg-desktop-autostart.target`, so the window opens when the live session starts.

**The live user's settings are the skel's, minus the lock screen** (#2160). The live home
is `iso/installer.bst`'s own tree, not `/etc/skel`, so anything a skel element gives new
accounts has to be installed there too. It takes the same source files as
`config/noctalia-skel.bst` and `config/umbriel-skel.bst`:

- **Noctalia's settings and palette.** The installer window follows the theme with no code
  of its own: Noctalia's `gtk4` template writes `~/.config/gtk-4.0/noctalia.css`, which
  libadwaita loads through `gtk.css`.
  GTK reads that file once, at start, and the window starts together with Noctalia, so
  `wait_for_theme()` holds the window until the file is there (at most 5 s).
- **Umbriel's `~/.config/umbriel/config.toml`.** Without it Noctalia's `umbriel` template
  exits 1 on every theme apply (`config/umbriel-skel.bst` has the history).

`live-noctalia.py` edits `settings.toml` when the element is built, because the live user
has no password: `[lockscreen] enabled = false`, and only the screen-off idle rule. Turning
off the idle lock alone isn't enough, since `Mod+Alt+L`, the session menu and a suspend
lock too. An override file in `~/.config/noctalia` wouldn't work, because
`~/.local/state/noctalia/settings.toml` is read last and wins. The script fails the build
if anything else in the file would change. `cleanup-paths` lists `/var/home/live` as a
whole, so nothing new has to be added to it.

**Driving the window in a VM.** QEMU's `sendkey` doesn't reach the window under Umbriel
(Tab moves no focus), and the test VM has no absolute pointer. AT-SPI does work: the live
image has `gi`'s `Atspi` (there is no `pyatspi`), and the window's widgets are reachable by
their visible names as the `live` user (`systemd-run --uid=live --pipe` with
`XDG_RUNTIME_DIR=/run/user/900` and `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/900/bus`).
`Atspi.Action.do_action` presses buttons and selects list rows, and
`Atspi.EditableText.set_text_contents` fills `AdwEntryRow` and `AdwPasswordEntryRow`
fields; their `changed` handlers run. QEMU's `screendump` gives the screenshots. That is how
#1942 was clicked through, from the welcome page to "Krytis Is Installed".

## The install test (`mise run live-iso-install-test`)

`mise run heavy-lock -- mise run live-iso-install-test` installs from
`output/krytis-live-seed.iso` in QEMU and boots the result. It's the gate in
the retirement criteria in `docs/design/live-installer.md`, and the guard for the installer's
copy of bootc's boot setup (#1934): `--mode plain`, `encrypted` or `both` (the default).
`--media dvd` attaches the ISO as a SATA DVD drive instead of a disk (§ Known limits).
For a PCR-signed payload, `--mode tpm` adds three installed boots after the
initial install and boot. It keeps swtpm state across QEMU processes, verifies
unattended unlock, adds a hash to db to force passphrase recovery, re-enrolls,
boots unattended again and checks TPM removal. The default `both` skips this
test. With a local Podman seal, first export to an OCI layout with
`skopeo copy containers-storage:localhost/krytis:sealed oci:output/fixture:sealed`.
Use `--image oci:output/fixture:sealed` for `build-live-iso`. The conversion
can change the layer representation and must finish before the ISO task
requires skopeo to preserve digests. Keep the matching JSON sidecar with the
ISO. TPM mode checks the installed manifest and verity digest against it because
a test-key build differs from the published update channel.

For interactive enrollment and removal, wait for the full serial prompt and
give the guest time to switch terminal modes before sending the passphrase.
Sending it on the first match of “passphrase for” can leave cryptsetup waiting
at an empty prompt until the test times out.

The first two boots are driven by `scripts/live-iso-install-test.py` over a serial root
shell (`docs/skills/bootc-vm.md` § An interactive root shell on a sealed install with no
account yet; the socket is in the 0700 work directory, disposable VMs only):

- **live:** Secure Boot off by default. Use `--live-secure-boot` for a signed live UKI. The
  script first checks the desktop (#2160: Noctalia's GTK theme and Umbriel palette are
  there, the session refuses to lock, the window has the theme's colours) and saves a screenshot, `live-desktop-<mode>.ppm`,
  which `--keep` keeps. It then
  drives the service with `gdbus` like the screens will (§ The installer service):
  refusals first (a non-admin caller, including a non-admin `Install` with a valid disk
  identity, after which the disk must still have no partitions; a changed disk identity;
  a short passphrase; a weak account password; FIDO2 with no key), then an install with an account, `keymap=de` and
  `timezone=Europe/Stockholm`. It reads Krytis's db certificate from the live root, which
  is the same image the disk gets, and checks that the installer's MOK request
  (the `MokNew` variable, one X.509 signature list) holds exactly that certificate.
- **installed:** the target disk alone, on the live boot's varstore (so the firmware entry
  `krytis-secure-boot update` wrote is there), plus Microsoft's keys, Secure Boot on and
  Krytis's certificate in MokList; the queued `MokNew` is deleted, and the installed
  system must report no MOK request left. That is the state after
  MokManager enrollment. Checks: `mokutil --sb-state`, `krytis-secure-boot status`
  (through shim, trusted by MOK, sealed), `bootc status` (`bootType: Uki`, the sealed
  image), `bootc upgrade --check` (`No changes in`), `systemctl --failed` empty, the
  account and keymap kept, the live user and installer gone, `/etc` owned by root. The
  encrypted mode answers the initrd's passphrase prompt with QEMU key presses, at the
  positions a German keyboard has. The passphrase contains `y` and `z`, so a US prompt
  doesn't unlock (#1989). On an image without `krytis-initrd-keymap` it types US.
  It does so twice, because Plymouth has two prompts with different sources for the layout.
  A serial console makes Plymouth show text, which uses the console's keymap (`KEYMAP`).
  Then a boot without a serial port, with the root shell on a USB serial adapter (OVMF
  would use a virtio console as its own, and so would the system), shows the
  graphical prompt real machines have, which uses `XKBLAYOUT`. `prompt-graphical-*.ppm`
  is its screenshot.

Each run works in a new 0700 directory and touches nothing it didn't create; `--keep`, or
`--work-dir <dir>` (which puts the run in `<dir>/run.XXXXXX`), keeps the serial logs,
varstores and target disks.

**`--save-disk <path>`** (one mode at a time) keeps the installed disk after a pass, for the
tests that need one: `upgrade-test`, `selfenroll-test` and `esp-update-test`. An encrypted
disk gets its passphrase beside it in `<path>.passphrase` (mode 0600), which
`esp-update-test` reads. The disk has been started already, so it can't show a first boot.
`selfenroll-test` is still valid on it: what it needs new is the firmware's variables.

**A used LUKS disk** (#1294): just before the install the test puts a LUKS2 container on the
target, runs the image's `mkfs.btrfs` on it and fails if the LUKS signature survives
(`old_luks_erased()`). See § A reinstall over an encrypted disk kept the old LUKS headers.

The passphrase and account password are generated per run
and never printed: commands that carry them go through `Serial.secret()`, which logs a
label instead (CodeQL `py/clear-text-logging-sensitive-data` on #1962). Needs KVM and
`virt-fw-vars`, no root.

## The start-up prompt's keyboard layout (#1989)

The initrd is sealed in the signed UKI and the same on every machine, so the layout has to
come from outside it:

1. The service writes the `KEYMAP=` and `XKB*=` lines of the new `/etc/vconsole.conf` to
   `loader/credentials/krytis.vconsole.cred` on the ESP (`_prompt_keymap()`).
2. systemd-stub copies `loader/credentials/*.cred` into the initrd, at
   `/.extra/global_credentials/`.
3. `krytis-initrd-keymap.service` (`elements/config/initrd-keymap.bst`) turns it into the
   initrd's `/etc/vconsole.conf` before `systemd-vconsole-setup` and Plymouth start.

- **Not systemd's `vconsole.keymap` credential.** It sets the console only. Plymouth draws
  the prompt and reads its layout from `/etc/vconsole.conf` alone.
- **Plain text, checked by the script.** The ESP isn't signed, so anyone who can write to it
  can change the layout; the script passes only five keys with harmless values
  (`mise run initrd-keymap-script-test`). An encrypted credential would tie the layout to
  the TPM: after a cleared TPM the prompt would be US, just when the passphrase is needed.
- **Set at install time.** Changing the keymap later doesn't change the prompt. To do that,
  edit the file on the ESP. Deleting it makes the prompt US.
- Systems installed before this, or with the older ISO, have no such file: US, as before.
- systemd-stub measures the file into PCR 12. The disk's TPM policy uses PCR 7 and 11, so
  the layout doesn't affect TPM unlock.

## Known limits (tracked elsewhere)

- **The signed live UKI depends on publish.** Without a `seed-live-uki` referrer (an image
  published before #1943, or a local build) the ISO falls back to the unsigned live
  entry, which boots only with Secure Boot off (§ The signed live UKI).
- **A start from a DVD drive needs files the image's initramfs lacks (#1947).** The hybrid
  GPT is written for 512-byte sectors, so on a 2048-byte optical drive (how VM apps such
  as GNOME Boxes attach an ISO) the kernel finds no partitions. udev's `99-systemd.rules`
  then starts `systemd-loop@<drive>.service`, which attaches a loop device that has them.
  dracut puts that rule in every initramfs, but the unit and `systemd-dissect` only with
  its `systemd-import` module. Without them the start waits for
  `/dev/disk/by-label/dakota-live` and ends in the emergency shell, while the same ISO
  starts from a USB stick. `build.py`'s `live_hook()` copies both from the image into
  `live.cpio`, so the signed and unsigned live starts have them. A signed live UKI from
  before that change still fails: publish a new one. `--media dvd` in the install test
  covers it.
- **The disc stays attached once after switch-root.** Utah's hybrid ISO got a second loop
  device there (dakota-iso `dd1b2274`) and needed a `systemd-loop@.service.d/` drop-in.
  Krytis doesn't (systemd 262, 2026-12-23): one loop device in the live session, and the
  disc can be ejected after the install. `--media dvd` checks both.
- **No hand-over to account setup.** Dakota's installer calls `HandOver()` once the data is
  moving, which ends the live session so GDM's initial setup creates the account. Krytis
  has no GDM, and the service creates the account itself (§ The installer service), so
  `daemon.py` refuses `HandOver()` and the UI never calls it.
- **The live account must not survive a failed cleanup.** `live` has an empty password and
  is in `wheel`, and it reaches the installed system's `/etc/passwd` through the seed.
  Dakota's `cleanup.py` removed its pending marker even when `userdel` failed, so the
  account stayed forever. On Krytis it returns early and keeps the marker, script and unit,
  and the next boot tries again (`Krytis (#1940)`, Codacy AI Reviewer on #1953). What it
  checks is that the account is gone, not `userdel`'s exit status: `userdel --remove live`
  removes the account and then exits 12 ("/home/live not owned by live"), because the
  seed's `/var/home/live` belongs to root. Judged by the exit status, the first boot showed
  a failed unit and only the second finished (#1941 VM test). The same goes for the other
  paths: the script removes everything else first, and its own directory, its unit and
  the marker only once that worked, so any failure is retried on the next boot.

## A reinstall over an encrypted disk kept the old LUKS headers

*Found 2026-10-16 with fisherman's ISO ([krytis#1294](https://github.com/starlit-os/krytis/issues/1294)).
The bug is in btrfs-progs, so it would hit any installer.*

**What:** an unencrypted install onto a disk that held an encrypted krytis install wrote the
whole OS, then a mount without `-t btrfs` died with `unknown filesystem type 'crypto_LUKS'`.
The partition held a working btrfs *and* both untouched LUKS2 headers (`0x0`, `0x4000`), and
`blkid -p` reported only `crypto_LUKS`, without calling the result ambivalent.

**Cause:** since btrfs-progs v6.16.1 (kdave/btrfs-progs `d50769a4`) `btrfs_prepare_device()`
zeroes the first and last 2 MiB with a **buffered** `pwrite` and *then* issues `BLKDISCARD`.
The kernel's discard ioctl drops the block device's page cache over the range
(`truncate_bdev_range()`) without writing it back, so the zeroes never reach the disk. QEMU
virtio-blk advertises discard, and its default `discard=ignore` drops the request, so the old
bytes stay. On hardware it depends on what the drive returns after TRIM [INFERENCE, not
tested].

**Two traps when reproducing it:**
- **A file image or loop device can't reproduce it.** `mkfs.btrfs` on a regular file issues no
  `BLKDISCARD`, and a loop device turns the discard into a hole punch [INFERENCE, not tested].
  It has to be a block device that accepts the discard and ignores it: a VM's `/dev/vda`, or
  `qemu-nbd -c /dev/nbd0 -f raw --cache=none --discard=ignore disk.img` on the host (root,
  `modprobe nbd`), which needs no VM.
- **The first guess, a LUKS2 secondary header out of mkfs's reach, was wrong.** Both headers
  sit far inside the 2 MiB. Read the disk back (`wipefs -n`) before reasoning about offsets.

**Fix:** `elements/overrides/btrfs-progs.bst` carries
`patches/btrfs-progs/flush-zeroing-before-discard.patch`, an `fsync()` between the zeroing and
the discard. `mise run live-iso-install-test` checks it (§ The install test). Upstream
tracking: #1302. Upstream's own fix, kdave/btrfs-progs#1200, merged into `devel` on
2026-11-16, after v7.3, and was in no release as of 2026-12-07 (#1944).

**Remove when:** the junction's btrfs-progs no longer loses the zeroing to the discard.
`mise run btrfs-progs-check` fails once the patch stops applying. kdave/btrfs-progs#1200
doesn't flush before the discard; it discards first and then zeroes. **State a carry's exit
condition as the effect upstream must have (the zeroes reach the disk), not as our fix's
shape.** Read literally, "persists the zeroing before the discard" would have kept the carry
after upstream fixed the bug.

## Lessons from fisherman's ISO

Fisherman's ISO (2026-08 to 2026-12, deleted in #1947) was a second operating system in a
squashfs that ran `bootc install` through the bootc-installer Flatpak. Its files are in the
history before that PR. What still holds:

- **Live-only settings go in the live user's home, never in the shipped system config.** An
  installed system keeps the defaults, and nothing has to be reverted.
- **An autologin session leaves oo7's keyring locked** (#911, 2026-09-22). No password is
  typed, so `pam_oo7` has nothing to pass on, and Noctalia, itself a secret-service client,
  raises an *Unlock Keyring* dialog about 25 s in. The seed ISO masks the keyring units for
  the live user (`elements/iso/installer.bst`). The old ISO gave oo7 a constant secret
  instead, with `SetCredential=oo7.keyring-encryption-password:live` in a drop-in for
  `oo7-daemon.service`. Check with `busctl --user get-property org.freedesktop.secrets
  /org/freedesktop/secrets/collection/login org.freedesktop.Secret.Collection Locked`.
- **Sync before you unmount a disk something else mounted** (dakota-iso `8c9dbe75`, #1622).
  A lazy unmount elsewhere keeps the superblock alive, so your `umount` doesn't force
  writeback, and a VM that is killed next loses the edit.
- **A readiness wait keeps its last error and reports the time it really took** (dakota-iso
  `b1903fd6`, #1622). "SSH not ready" without the reason hides refused, reset and rejected
  logins alike, and counting only the sleeps turned a real 240 s into "90 s".
- **A test through one entry point says nothing about the other** (#1822). The SSH-driven
  install passed while the window's path was broken, because the window started a different
  copy of the program. Drive the interface the user has (§ The installer screens, AT-SPI).
- **A VM that is told to `quit` can't show a shutdown hang** (#1806). Let the guest power
  itself off and wait for QEMU to exit.
- **An encrypted root is found by its partition type.** A sealed UKI gets no `rd.luks.*`
  argument from the installer ([`secure-boot.md`](secure-boot.md) § A sealed UKI's frozen
  cmdline breaks every installer that expects to inject kargs).
