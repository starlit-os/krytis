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
entry and the installer, and keeping them makes upstream changes apply cleanly. Only
user-visible strings in `build.py` say Krytis; the installer's screens still say Bluefin
until #1942 replaces them.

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
   <work>/out /out iso/tools.bst -- env WORK=/build ROOT_WORK=/build TMPDIR=/build …
   python3 /usr/libexec/dakota-live-iso/build.py /image /out <origin>`. The sandbox root is
   read-only, so everything `build.py` writes is one of those mounts. `ROOT_WORK` and
   `TMPDIR` go to disk too, or the seed tree lands in the sandbox's RAM.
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
bigger lever is the ~2.3 GiB of empty block groups that btrfs-progs 7.1's `--shrink`
leaves in the seed. Dakota's 7.3 patch removes them (#1944), which should bring the ISO to
about 4.4 GB at level 3, under fisherman's 4.84 GB. Measure again once #1944 lands.

## Known limits (tracked elsewhere)

- **btrfs-progs 7.1.** `tools.bst` uses the image's btrfs-progs
  (`elements/overrides/btrfs-progs.bst`). Dakota's `iso/btrfs-progs.bst` is 7.3 plus a
  `--shrink` patch; without it the seed keeps ~2.3 GiB of empty block groups, over
  `check-seed.py`'s 2 GiB limit, and the build isn't byte-reproducible. The task sets
  `SEED_UNUSED_WARN_ONLY=1` so `check-seed.py` warns instead of failing. #1944 packages 7.3;
  drop the variable then.
- **No signed live UKI.** The live entry boots the image's kernel and initramfs unsigned,
  so the ISO boots only with Secure Boot off. #1943. The ESP is close to the 256 MiB El
  Torito cap (kernel + initramfs ≈ 249 MiB, #1823 step 3).
- **The installer service needs dbus-python,** which Krytis doesn't ship, so `daemon.py`
  dies on `import dbus` in the live session. #1941 moves it to GDBus and creates the account
  in the service; until then the install can only be driven the way the #1823 prototype
  did (`_prepare()`/`_move()` with a stand-in `dbus` module, branch
  `proto/1823-live-installer`, `prototypes/1823-live-installer/harness/`).
- **No hand-over to account setup.** Dakota's installer calls `HandOver()` once the data is
  moving, which ends the live session so GDM's initial setup creates the account. Krytis
  has no GDM: ending the session would leave greetd with no account and no installer
  window to show the result. `daemon.py` refuses `HandOver()` and the UI never calls it
  (`Krytis (#1940)` comments) until #1941 creates the account in the service.
- **The live account must not survive a failed cleanup.** `live` has an empty password and
  is in `wheel`, and it reaches the installed system's `/etc/passwd` through the seed.
  Dakota's `cleanup.py` removed its pending marker even when `userdel` failed, so the
  account stayed forever. On Krytis it returns early and keeps the marker, script and unit,
  and the next boot tries again (`Krytis (#1940)`, Codacy AI Reviewer on #1953).
- **Encryption is still Dakota's** (TPM plus a generated recovery key). The passphrase,
  FIDO2 and opt-in TPM options from #1823 step 7 come with #1941.
- **No install test.** #1945.
