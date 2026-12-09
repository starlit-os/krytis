# Seed-and-migrate live ISO (`mise run build-live-iso`)

Load when building, changing or debugging Krytis's second ISO: projectbluefin/dakota's
GNOME OS-style live installer, ported in #1940 as part of #1939. Why Krytis has two ISOs,
how this one compares with fisherman's, and when fisherman retires:
[`docs/design/live-installer.md`](../design/live-installer.md). Fisherman's ISO
(`mise run build-iso`) is documented in [`mise.md`](mise.md) § ISO build task.

## What is where

| Path | What | Upstream |
|---|---|---|
| `files/live-iso/` | `build.py` (the whole ISO build), `check-seed.py`, `extract.py`, `fix-layout.py`, `mkcpio.py`, the `initrd/` sprout hook, `installer/` (service, UI, live-session data) | projectbluefin/dakota `files/live-iso/` at `3ca251c` (MIT, `LICENSE.dakota`) |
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

To pick up upstream changes, diff a fresh projectbluefin/dakota checkout's
`files/live-iso/` and `elements/iso/` against `3ca251c`, apply, and move the `3ca251c`
references here and in the element headers. Dakota's default branch is `testing`, not
`main`: as of 2026-12-06 `main` doesn't have `files/live-iso/` at all, so diffing against
`origin/main` shows the whole tree deleted.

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
- It is the shape `build-iso.yml`'s sealed path already has: pull `:sealed`, never re-seal.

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
   The task sets `REQUIRE_SEALED_UKI=1`, which makes `build.py` fail if the image has no
   `/boot/EFI/Linux/*.efi`. Without it, a signed but unsealed image would quietly become an
   ISO that installs a kernel/initrd entry. Pass `--allow-unsealed` to build from an
   unsealed image on purpose (development only).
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

That is 4.65 GB, under fisherman's 4.84 GB sealed ISO.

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
  (at least 8 characters; it is the LUKS key, there is no recovery key), `fido2` (default:
  a key is plugged in), `fido2-pin`, `tpm2` (default false), `user-name`, `real-name`,
  `password`, `keymap`, `timezone`. Everything is checked before the disk is touched.
  `GetEncryptionOptions()` returns whether there is a TPM 2.0 and the security keys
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
  TPM switch, shown only when `GetEncryptionOptions()` finds a TPM 2.0, off by default.
- **Your Account:** full name, user name (filled in from the first word of the full name
  until the user types their own, with a guard so filling it doesn't re-trigger the
  handler), password twice. The user name rule is the service's `USER_NAME`.
- **Keyboard and Time Zone** (first): searchable lists from `localectl list-keymaps` and
  `timedatectl list-timezones`, defaulting to the live session's `vconsole.conf` and
  `/etc/localtime`.
- **Which layout each secret is typed in.** The disk's start-up prompt runs in the sealed
  initrd, whose keyboard layout is fixed at US (`docs/skills/fido2.md`, #545); the account
  password is typed at the greeter in the chosen layout (#1957). So the keyboard page
  comes first, and the live session's layout follows the page: the chosen one everywhere,
  US on the Encryption page (which says so). It's switched with
  `umbriel config set input.keyboard.layout '<xkb>'` (and `.variant`), an in-memory
  override that needs no root and writes nothing. The list offers console keymaps
  (`localectl list-keymaps`, what the service accepts), so the window maps them to XKB
  with `/usr/share/systemd/kbd-model-map`, the table systemd-firstboot and localed use
  (`de-latin1` → `de`, `uk` → `gb`, `dvorak` → `us` + `dvorak`). Raised by the Codacy AI
  Reviewer on #1983, whose suggested fix (apply the chosen layout before the passphrase)
  would have broken a non-US passphrase at boot. Making the start-up prompt itself use
  the chosen keymap is #1989 (an ESP credential or signed add-ons; deferred).
- **The disk page's header button** says Continue and is visible only on the disk page;
  the later pages have their own button. On the later pages it would start the flow over.
- **No Secure Boot switch.** Dakota's switch was about enrolling Dakota's own key. A
  sealed Krytis image always gets the shim chain and a MOK request (`_finish_sealed`), and
  the service now reports `mok_queued` for it, so the result page shows "One Secure Boot
  step is left" with the service's message, which names Krytis's MOK password.
- **The launcher** (`data/org.projectbluefin.Installer.desktop`, in `/etc/xdg/autostart`)
  has no `OnlyShowIn=GNOME;` any more; `umbriel-session.target` pulls in
  `xdg-desktop-autostart.target`, so the window opens when the live session starts.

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
Each mode is two boots, driven by `scripts/live-iso-install-test.py` over a serial root
shell (`docs/skills/bootc-vm.md` § An interactive root shell on a sealed install with no
account yet; the socket is in the 0700 work directory, disposable VMs only):

- **live:** Secure Boot off, because the live kernel isn't signed yet (#1943). The script
  drives the service with `gdbus` like the screens will (§ The installer service):
  refusals first (a non-admin caller, including a non-admin `Install` with a valid disk
  identity, after which the disk must still have no partitions; a changed disk identity;
  a short passphrase; FIDO2 with no key), then an install with an account, `keymap=de` and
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
  encrypted mode answers the initrd's passphrase prompt on the serial port.

Each run works in a new 0700 directory and touches nothing it didn't create; `--keep`, or
`--work-dir <dir>` (which puts the run in `<dir>/run.XXXXXX`), keeps the serial logs,
varstores and target disks. The passphrase and account password are generated per run
and never printed: commands that carry them go through `Serial.secret()`, which logs a
label instead (CodeQL `py/clear-text-logging-sensitive-data` on #1962). Needs KVM and
`virt-fw-vars`, no root.

## Known limits (tracked elsewhere)

- **No signed live UKI.** The live entry boots the image's kernel and initramfs unsigned,
  so the ISO boots only with Secure Boot off. #1943. The ESP is close to the 256 MiB El
  Torito cap (kernel + initramfs ≈ 249 MiB, #1823 step 3).
- **A disc boot may attach the medium twice (not verified on Krytis as of 2026-12-08).**
  The hybrid GPT is written for 512-byte sectors, so on a 2048-byte optical drive the
  kernel finds no partitions, and udev's `blkid` builtin pulls in
  `systemd-loop@<drive>.service` in the initrd, which is how `build.py`'s comment says a
  disc boot finds its partitions. After switch-root, udev replays the drive's event and
  can attach a **second** loop device carrying the same filesystems, labels and
  PARTUUIDs. `root=LABEL=dakota-live`, `live_esp()`'s `/dev/disk/by-partuuid/…` mount and
  the source list can then resolve to either device, and `release_media()` stops only
  the unit for the device it was given. Utah's hybrid ISO hit this and lets the unit run
  only in the initrd, with a `systemd-loop@.service.d/` drop-in holding
  `ConditionPathExists=|/etc/initrd-release` and
  `ConditionKernelCommandLine=|!utah.live` (dakota-iso `dd1b2274`,
  `image-installer/utah/iso/raw/src/usr/lib/systemd/system/systemd-loop@.service.d/50-utah-live.conf`;
  Krytis's marker would be `dakota.live`). To check: boot the ISO with QEMU
  `media=cdrom` and run `losetup -l` in the live session. #1945's test should boot the
  ISO both as a CD-ROM and as a USB disk, as Utah's publish gate does.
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
