# dakota-iso Reference

Load when referencing the sibling live-media project at `../dakota-iso/` — to compare the
ISO/installer pipeline krytis forked out of it, or to understand a lesson mined from it.
Krytis's own pipeline is documented in [`mise.md`](mise.md) § ISO build task and
[`krytis-live-config.md`](krytis-live-config.md); this file is only about upstream.

## What It Is

`projectbluefin/dakota-iso` builds the live installer media for the Bluefin family. As of
2026-10-14 (dakota-iso `d23d0e8`) its scope is **`dakota` and `utah`** (its `AGENTS.md:13`):
`5ddc01f` (projectbluefin/dakota-iso#228) retired `bluefin` and `bluefin-lts-hwe` and
renamed `build-iso-bluefin.yml` to `build-iso-utah.yml`. That workflow built Utah daily
until `2169e28` (2026-10-26) moved it to monthly builds from `utah:stable` (04:00 UTC on
the 8th; dakota-iso `AGENTS.md`, re-checked 2026-10-31). The
`bluefin`, `bluefin-lts-hwe`, `lts` and `stable` target directories are still in its tree,
and its `AGENTS.md` keeps the two retired ones for revival only. A `just` project:
`just container <target>` builds the live-environment image, `just iso-sd-boot <target>` assembles the
squashfs + systemd-boot ESP + hybrid ISO, and a `plain-boot-qemu-live` /
`plain-install-qemu` / `plain-boot-qemu-installed` chain drives a QEMU install gate.

Multi-target by a **file-per-value** convention: `<target>/{payload_ref,live_target,tag,
registry,live_title,live_label}`, one line each, read by the justfile. dakota-iso's
`live/Containerfile` then builds `FROM ghcr.io/${REGISTRY}/${TARGET}:${TAG}` and runs its
`live/src/configure-live.sh`. Krytis's own equivalents — `live/Containerfile` and
`live/src/configure-live-krytis.sh` — share the filenames, so always check which tree a
path in this file belongs to before acting on it.

Krytis's installer ISO was built by this project until #838/#839 ported the whole call
graph in-tree ([#519](https://github.com/starlit-os/krytis/issues/519) has the file-by-file
BOM and the exclusion list). Krytis is single-target, always composefs + systemd-boot. The
port initially kept the per-variant indirections anyway: `scripts/iso-sd-boot.sh` and
`scripts/iso-install-fisherman.sh` read `krytis/live_target`, stripped an
`-nvidia`/`-nvidia-open` suffix krytis never has, and read
`live/src/<variant>/{composefs,bootloader}` (the bootloader file never existed, so the
reader's default always won). #1247 collapsed all of it to constants and deleted
`krytis/live_target` and `live/src/krytis/composefs`, after the composefs knob turned out to
be read three different ways (§ `cat f | tr -d … || echo default` loses its default without
pipefail, below).

## Fork State — there is no fork any more

Krytis tracks `projectbluefin/dakota-iso` **directly**, the way `zirconium-hawaii` is
tracked: the local checkout's `origin` is the upstream repo, and no fork sits in the loop
(`upstream-sync.md` § An `origin` pointing at a fork makes the sync lie explains why that
matters). The `kitten-lily/dakota-iso` fork was reset to upstream and then **deleted** in
#841. Do not re-fork it to make a change here; see § Third-party repositories in
`AGENTS.md`.

That fork carried four krytis-specific commits on `main` (`a5780cf`, `ab94dcf5`,
`8ee95564`, `3d32f848`): the krytis variant, the installer rebrand, sealed-payload support
(`PAYLOAD_SEALED`/`PAYLOAD_REF`, `sealed-test-qemu`, `scripts/e2e-lib.sh`) and the
root-free LUKS install chain — **none of which exist upstream**. All of that logic now
lives in krytis's `mise/tasks/iso-*`, `scripts/` and `live/`, so nothing was lost by the
deletion. The pre-demotion git history is archived twice on the dev host, since GitHub no
longer holds it:

| Where | Contents |
|---|---|
| `../dakota-iso` branch `archive/krytis-fork-main` | `3d32f848` — fork `main` before the reset, all four commits |
| `../dakota-iso` branch `archive/krytis-sealed-payload-support` | `89bb5aa6` — pre-merge branch of the sealed-payload work |
| `../dakota-iso` branch `archive/krytis-luks-passphrase-knob` | `a03f98db` — pre-merge branch of the LUKS work |
| `~/Projects/StarlitOS/dakota-iso-krytis-fork-archive.bundle` | all three of the above, `git bundle verify`-clean ("records a complete history") |

The two feature branches are *not* ancestors of `3d32f848` — they were rewritten on merge,
so they are independent history rather than redundant copies. That is why the archive
carries all three refs and not just `main`. Restore with
`git clone dakota-iso-krytis-fork-archive.bundle` or
`git fetch ../dakota-iso-krytis-fork-archive.bundle 'refs/heads/*:refs/heads/*'`.

## Lessons Mined

### The payload mutation exists three times; only one copy is on any given path

*Source: dakota-iso's `scripts/iso-sd-boot.sh:91`, `scripts/build-live-squashfs.sh` and
`live/iso-tools/payload-prep.sh` — all three inject
`/usr/lib/bootc/install/00-defaults.toml`. Every path in this entry is dakota-iso's unless
it says krytis.*

dakota-iso's `scripts/iso-sd-boot.sh` has its own inline `buildah run … 00-defaults.toml`
injection, its `scripts/build-live-squashfs.sh` is a *separate* entry point with a
duplicate of the same logic, and its `live/iso-tools/payload-prep.sh` is a third copy for
hosts with no host-side buildah. A fix
applied to one is invisible to the other two. Before porting or trusting any payload-prep
behaviour from that repo, `grep -rln 00-defaults.toml` there and work out which copy your
entry point actually reaches. Krytis deliberately ported only `payload-prep.sh`, so it has
exactly one *payload* mutator: `live/iso-tools/payload-prep.sh`. There is no
`scripts/build-live-squashfs.sh` in krytis, and krytis's own `scripts/iso-sd-boot.sh` does
not touch `00-defaults.toml`. (`live/src/configure-live-krytis.sh` also writes that path,
but into the *live environment* image, not the payload — different image, not a fourth
copy of this logic.) See [`secure-boot.md`](secure-boot.md) § A sealed ISO payload must be
embedded byte-identically.

### `dakota/src/` was a second copy of `live/src/` — deleted 2026-09, and what actually held it

*Source: dakota-iso `50169c33` — "[architect] refactor: make live/src the single source of
the live ISO tree (#177)". **Historical.** That tree is gone upstream as of 2026-09, so a
commit "in `build-iso.sh`" can now only be `live/src/build-iso.sh`; the old "check the path,
not the filename" caveat is spent. Neither `src/` tree ever existed in krytis, which has
`live/src/build-iso.sh` and `scripts/show-screenshot.sh`.*

The audit that justified the deletion is the part worth keeping. Of the 19 files, **16 had
zero references outside documentation**; of the 8 shared with `live/src/`, **7 had silently
drifted**; and the one that had *not* drifted (`luks-unlock.py`) was the one file with a
machine-enforced byte-identity assertion in the test suite. The two trees were nominally
kept in sync by prose in `docs/build.md`. The prose kept nothing in sync. The assertion kept
exactly what it covered and nothing else.

So a duplicate you cannot delete today is held by a check that fails the build, never by a
paragraph asking contributors to remember. And the five assertions that existed only to
police the duplicate were deleted along with it — a parity check is rent you pay until the
duplicate dies, not a permanent fixture.

### `95dakota-isofile` was orphaned upstream until 2026-10-24 — tests alone never caught it

*Source: dakota-iso `53f31cfc` (tests), `5776593` (projectbluefin/dakota-iso#266, wired
in, 2026-10-24). Re-mined 2026-10-31. Krytis has no dracut module directory at all; its own
`live/Containerfile` is a different file.*

The module boots the ISO when it is a *file* on a USB partition (Ventoy / GRUB loopback):
upstream's `loopback.cfg` passes `rd.dakota.isofile=`, and the module's `inst_hook
initqueue` reads it. Upstream's Containerfile rewrite in projectbluefin/dakota-iso#37 had dropped both the
`COPY` of the module and its `--add`, so for months nothing in the initramfs read that
argument. `53f31cfc` then gave the hook 32 executed test cases **without wiring it in**, and
its commit body says why nothing noticed: "The QEMU gates boot the ISO as a block device, so
the CDLABEL check on the hook's first line short-circuits it before any of its logic runs."
`5776593` fixed it: the module is copied into both initramfs stages, added to both
`dracut --add "dmsquash-live dakota-isofile"` calls, and `tests/test_live_build_invariants.py`
now fails if either goes missing.

Two lessons carry over:

- **Testing a component's internals is not testing that the build includes it.** The fix
  was an invariant test on the *build file* (copy + `--add` present in every stage), not
  more hook tests.
- **A boot path the CI gate cannot exercise needs that kind of gate.** QEMU boots the ISO
  as a block device, so file-backed boot is invisible to it.

**Krytis status:** #519 excluded the module from the port when it was still dead
upstream, so krytis's live initramfs has no file-backed boot path of its own.
`live/src/build-iso.sh` still writes a `boot/grub/loopback.cfg` that passes
`rd.live.isofile=` (`build-iso.sh:223`); whether anything in krytis's initramfs honours
it has not been tested. Treat Ventoy/loopback boot of the krytis ISO as unsupported
until someone boots it that way. If it is ever wanted, port `95dakota-isofile` together
with upstream's build-file invariant, not just the module.

### `PAYLOAD_SEALED`, `e2e-lib.sh` and the sealed test chain are not upstream concepts

*Source: dakota-iso's `justfile` and `scripts/` — no `sealed-test-qemu` recipe, no
`PAYLOAD_SEALED` handling, no `scripts/e2e-lib.sh` there. Krytis's own
`scripts/e2e-lib.sh` is the fork's copy, kept.*

Upstream's install gate greps the installed system's serial console for
`Reached target Graphical Interface`, which a sealed (signed-UKI) system can never produce —
its cmdline is frozen, so `console=ttyS0` cannot be injected. Anything about sealed payloads,
byte-identical embedding, or the single-owner `EXIT` trap registry came from the krytis fork
and now lives in krytis. Do not expect a fix for those areas to appear upstream, and do not
file one there.

### The `--store` flag in `build-iso.sh` was dead code, ported verbatim and now removed

*Source: dakota-iso `7c9d6c6f` — "fix(live): remove dead superiso-store script and --store
flag from build-iso.sh (#171)".*

`--store`, `STORE_SFS` and the `LiveOS/store.squashfs.img` copy block were uncallable
upstream: the offline OCI store has lived *inside* the live squashfs as a VFS
containers-storage ever since the superiso-store design was abandoned. The header of the
deleted `scripts/build-offline-store.sh` records why — a separate overlay-driver store
squashfs, loop-mounted at `/var/lib/superiso-store` and registered as
`additionalimagestores`, "has an inherent VFS/overlay driver incompatibility with the
primary store" and was never fully wired into CI. So passing `--store` does not add an
offline store; it **double-embeds** the payload and produces an oversized ISO.

**krytis carried the whole thing verbatim** in `live/src/build-iso.sh` until #935: usage
strings at lines 2-3 and 80-82, option documentation at 20-22 and 38 — which named a
`superiso-store.mount` unit that never existed in krytis either, this file being the only
hit for `superiso` outside an archived plan — `STORE_SFS=""` at 48, the `--store)` case arm
at 53, and the copy block at 326-329. Nothing ever passed it: no `mise/tasks/iso-*` call
site and no `scripts/iso-sd-boot.sh` one. Krytis embedded its payload the same VFS way
(a `driver = "vfs"` store copied into the squashfs, reached through the live
`storage.conf`'s `additionalimagestores`), so it was dead here for the same reason it was
dead upstream. Since #1479 krytis embeds neither: the payload is an OCI layout grafted onto
the ISO at `/OCI` by `live/src/build-iso.sh --oci-layout` (see
[`krytis-live-config.md`](krytis-live-config.md) § fisherman requires a media-input.json
receipt and a read-only OCI layout on live media).

**How it survived the fork:** `docs/plans/done/2026-08-06-hard-fork-dakota-iso.md:358`
explicitly told the port to *keep* `--store`. A port instruction written against a
then-current upstream carries that upstream's dead code forward silently — the plan was
right on the day it was written and wrong three weeks later, and nothing in the port
re-asked whether each flag was reachable. That plan is archived and frozen, so it is not
edited; the instruction is simply superseded.

**The method half of the commit:** upstream found its own docs quoting a "~17 GB with both
offline stores" size estimate *derived* from the phantom line item, plus a component-table
row for it and an ISO layout that was no longer producible. Deleting a feature means
grepping the docs for every claim **derived** from it, not only for its name.

### Digest-pin the third-party images your build and test tasks run

*Source: dakota-iso `6cfe4f28` — "fix(justfile): pin third-party images chunkah and qemu
with sha256 digests (#170)".*

These images run with more privilege than anything else in the pipeline:
`--device /dev/kvm`, `--privileged` or `--security-opt label=disable`, and bind-mounted
disk images. A mutable `:latest` is a supply-chain hole exactly the size of an unpinned
GitHub Action. Upstream pinned `ghcr.io/tuna-os/chunkah` and `ghcr.io/qemus/qemu` to
`:<tag>@sha256:…` and added a test assertion so the pin cannot silently regress.

**krytis was exposed twice** when this was mined: `mise/tasks/boot-vm` (the
no-native-qemu fallback, run with `--pull=always`) and `mise/tasks/convert-to-qcow2` both
ran `ghcr.io/qemus/qemu:latest`. krytis's `a045d77` fixed both. They now share
`QEMU_IMAGE_REF="ghcr.io/qemus/qemu:7.50@sha256:e7f6fda5…"` (`boot-vm:17`,
`convert-to-qcow2:29`), and `--pull=always` is gone, since a digest names exactly one image.
krytis's other third-party image was already pinned the same way:
`mise/tasks/chunkify:10` holds `quay.io/coreos/chunkah:v0.7.0@sha256:8b565782…`.

**What makes a pin durable** is still the part worth carrying. Renovate cannot see either
ref: they live in bash task scripts rather than a manifest, and `.github/renovate.json5`'s
custom regex managers cover only `mise.toml` + `Containerfile.runner` (`actions/runner`)
and `.github/workflows/*.yml` (`jdx/mise`). A digest
with no update path trades a supply-chain hole for a rot hole. So each pin comes with a
`<name>-update` task and a tracking job: `mise/tasks/chunkah-update` + `track-chunkah`, and
`mise/tasks/qemu-image-update` + `track-qemu-image`, both in
`.github/workflows/track-bst-sources.yml`.

**The `FROM` lines were missed** (dakota-iso `16e6135`, projectbluefin/dakota-iso#293,
mined 2026-10-31). This section used to be headed "RESOLVED in krytis", which was only true
of the task-script images above. The live ISO's own Containerfiles still pulled by tag:
`live/Containerfile`'s `FROM debian:bookworm AS initramfs-builder` (a stage krytis really
uses, since its images have no dracut/dnf and take the Debian cross-build branch) and
`live/iso-tools/Containerfile`'s `FROM registry.fedoraproject.org/fedora-minimal:latest`.
The first puts Debian's dracut, dracut-live and xfsprogs bits inside the ISO, so a retag
upstream changed the ISO with no diff. Upstream pinned the tag+digest pair and added a test
that fails if any external `FROM` loses its digest.

Unlike the task-script refs, a `FROM` line *is* a manifest Renovate can read, so these
need no `<name>-update` task: `.github/renovate.json5` enables the `dockerfile` manager
for exactly those two files (a packageRule switches it off everywhere else), and the
repo-wide `pinDigests: true` makes Renovate's first PR pin both digests. Both are pinned
now: `live/Containerfile` is `FROM debian:trixie@sha256:…` and `live/iso-tools/Containerfile`
is `fedora-minimal:latest@sha256:…` (`git grep -n '^FROM' -- live/`, 2026-11-15). Krytis has
no test that a `FROM` keeps its digest. If one is added, `checks.yml` is where it goes.

### An emulator probe that fails to exec costs you the serial log, not just the binary

*Source: dakota-iso `8ff32cc0`, sub-fix "fix(qemu): select executable emulator for E2E".
krytis's ported copy is `mise/tasks/iso-boot-live:47-50` and
`mise/tasks/iso-boot-installed:47-50`.*

Upstream's probe selected a candidate path that existed but was not executable, so QEMU
exited **126 before creating any serial log**. The harness then greps an empty file and
reports a boot failure — a missing-tool error wearing a boot-hang costume. Upstream replaced
the probe at five sites with an explicit
`for candidate in …; do [[ -x "$candidate" ]] && { QEMU="$candidate"; break; }; done`.

krytis carries the **pre-fix text** verbatim — `QEMU=$(command -v /usr/libexec/qemu-kvm
/usr/bin/qemu-kvm /usr/bin/qemu-system-x86_64
/home/linuxbrew/.linuxbrew/bin/qemu-system-x86_64 2>/dev/null | head -1 || true)`, the
identical four-candidate list, which is what identifies it as the ported copy.

**The defect does not reproduce here, though — check before "fixing" it.** `command -v` on
an *absolute path* already requires the file to exist **and** be executable. Verified
against a mode-644 file, a mode-000 file and a dangling symlink: bash 5.2, `bash --posix`,
bash-as-`sh` and busybox `ash` all print nothing and return 1, the same verdict `[[ -x ]]`
gives. Both krytis tasks are `#!/usr/bin/env bash`, so a non-executable candidate cannot be
selected. POSIX does not *require* that check for a pathname operand, which is the likely
route to upstream's 126, but no shell reachable from this tree behaves that way. The `-x`
loop is even marginally weaker in one corner: `[[ -x /some/dir ]]` is true for a directory
while `command -v` on a directory is false, so the "fixed" form would select it and exec
would fail 126 anyway.

What transfers is the diagnostic shape: **a tool-resolution failure that happens after the
harness has committed to reading a log file is indistinguishable from a boot hang.** krytis's
other QEMU entry points sidestep it by probing a bare name — `boot-test:101`,
`enroll-test:39`, `upgrade-test:48`, `selfenroll-test:43`, `luks-boot-test:48`, `boot-vm:20`,
and the `iso-install-test:77` / `luks-install-test:69` guards — where PATH lookup filters on
the exec bit in every shell.

### `cat f | tr -d … || echo default` loses its default without pipefail

*Source: dakota-iso `ca790870` — "[architect] refactor: single source of truth for host-side
variant config (#146)"; the lesson is one paragraph of the commit body, not the refactor.*

```bash
value=$(cat "$f" 2>/dev/null | tr -d '[:space:]' || echo "$default")
```

reaches `$default` **only when `set -o pipefail` is in scope**. Otherwise the pipeline's exit
status is `tr`'s, which is 0 even when `cat` failed, the `||` never fires, and the caller
gets `""` where it expected `true` / `systemd` / a label — a boot-critical default failing
open as the empty string.

**krytis had five; one is left.** Before #1247 the five were `scripts/iso-sd-boot.sh`
(`live_target`, `composefs`, `live_label`) and `scripts/iso-install-fisherman.sh`
(`live_target`, `bootloader`), all correct only because both scripts set
`set -euo pipefail` at the top (`iso-sd-boot.sh:31`, `iso-install-fisherman.sh:18`). #1247
replaced four with constants. The survivor, `LIVE_LABEL` at `iso-sd-boot.sh:246`, now fails
loudly if it comes out empty: it is passed to `live/src/build-iso.sh --label`, whose
`${2:?--label requires a string}` aborts the build.

The hazard is that the correctness of such defaults is carried by a `set` line hundreds of
lines away, and this repo **already** crosses shell boundaries where that line does not
survive: `iso-sd-boot.sh` `export -f`s `_ns_build_squashfs` and re-enters it via `podman
unshare bash -c '_ns_build_squashfs'` (277), which is why the function re-asserts `set -euo
pipefail` on its own first line (153); `iso-install-fisherman.sh` builds a `sudo bash -c "…"`
string that re-asserts it too (117-118). Move a read like this into a helper, into that `podman
unshare` sub-invocation or into an `sh -c`, and it fails mute. Before #1247 the concrete
case was an empty `COMPOSEFS_BACKEND`: it staged the payload as an overlay store at
`usr/lib/containers/storage`, which was neither the path nor the driver the live image's
`storage.conf` then looked for (`driver = "vfs"`,
`additionalimagestores = ["/var/lib/containers/storage"]`; that file went away in #1479).

Note the asymmetry one line up: `LIVE_TITLE=$(cat … || echo 'Krytis Live')`
(`iso-sd-boot.sh:284`) has no pipe and is pipefail-independent — only the whitespace-stripped
reads are fragile. Upstream's fix made the *reader* pipefail-independent rather than trusting
every caller to have set it.

**pipefail does not save you from a blank file.** *Source: dakota-iso `fee4040` — "fix(build):
unify composefs resolution across host, container, and squashfs scripts (#176)". Mined
2026-10-14.* `|| echo "$default"` covers a **missing** file only. With pipefail in scope, an
empty or whitespace-only file still gives `cat` exit 0 and `tr` output `""`, so the caller
gets the empty string anyway. Upstream's reader now trims and then falls back when the value
is missing **or** blank (`read_variant_config` mirrors `_vc_read`), and each mode has one
authority for composefs instead of three scripts deciding it separately.

krytis had the pre-fix split until #1247. A blank `live/src/krytis/composefs` would have made
one build run half of each path:

| Reader (before #1247) | Blank file meant | Path taken |
|---|---|---|
| `scripts/iso-sd-boot.sh` (`… \| tr -d … \|\| echo "true"`) | `""` | overlay store at `usr/lib/containers/storage` (its `== "true"` tests failed) |
| `live/iso-tools/payload-prep.sh` (`${COMPOSEFS_BACKEND:-true}`, received the exported value) | `true` | VFS/squash payload (the VFS store was replaced by an OCI layout in #1479) |
| `live/src/configure-live-krytis.sh` (`images.json` `"composefs": true`, `recipe["composeFsBackend"] = True`), `scripts/iso-install-fisherman.sh` | ignored, hardcoded `true` | composefs install recipe |

Setting the file to `false` broke it the other way: the overlay store was embedded, but the
recipe and the live `storage.conf` (`driver = "vfs"`) still expected composefs. Krytis is
single-target and always composefs, so #1247 deleted the knob instead of porting upstream's
resolver. The overlay branches in `iso-sd-boot.sh` and the unsquashed branch in
`payload-prep.sh` went with it, and the file, the `COMPOSEFS_BACKEND` variable and its
exports no longer exist.

### The ISO's embedded payload and the installer's `local_imgref` are set independently

*Source: dakota-iso `bd407ff` (guard that the embedded ISO payload is the image the installer
requests, #223) and `965938f` (#241). Mined 2026-10-14.*

Upstream's Utah ISO embedded `utah:testing` while its installer recipe asked for
`utah-nvidia:testing`. Every offline install then failed with `pull failed attempt podman pull
containers-storage …`. The two names are configured in unrelated files and agreed only by
convention. Upstream now treats `<variant>/payload_ref` as the source of truth and tests the
workflow embed, `configure-live.sh`'s default and the `images.json` catalogue against it.

krytis has the same split. `local_imgref` itself is gone since #1479 (tuna-os/fisherman now
binds the install to `/etc/bootc-installer/media-input.json` instead), but the two sides are
still configured independently:

- **Embed:** `scripts/iso-sd-boot.sh:46` uses `PAYLOAD_REF`, else `krytis/payload_ref`, and
  writes it as `media-input.json`'s `image` and `targetImgref`.
- **Installer:** `live/src/configure-live-krytis.sh:238` bakes
  `KRYTIS_IMGREF=${PAYLOAD_REF:-ghcr.io/starlit-os/krytis:latest}` into `recipe.json`
  (`image`, `imgref`, `targetImgref`) and `images.json`.
- `mise run build-iso` passes one `PAYLOAD_REF` to both. `mise run iso-container-build`
  without `--payload-ref` relies on two literals happening to match, and
  `.github/workflows/build-iso.yml` hardcodes a third copy.
- **The E2E install can't catch it:** `scripts/iso-install-fisherman.sh` writes its own
  recipe, so a drifted GUI recipe never reaches it. It does compare its `PAYLOAD_REF`
  against the live session's receipt (`iso-install-fisherman.sh:49-58`) and fails on a
  mismatch; before #1479 it fell back to a `docker://` network pull instead, so an online
  E2E run passed even when the offline GUI install would fail.

**Gated since #1248.** `mise/tasks/verify-iso-payload` reads
`etc/bootc-installer/recipe.json` and `etc/bootc-installer/media-input.json` from the
ISO's squashfs and fails unless the recipe's `image`, `imgref` and `targetImgref` all equal
the receipt's `image`, and unless the recipe has no `local_imgref`. fisherman itself refuses
a recipe `image` other than the receipt's, so this is the same failure, found at build time
instead of on a user's machine. (Until #1479 the same gate matched `containers-storage:`
refs against the `names` of a VFS store entry.) `build-iso` runs it on every build. Sealed
builds also check the layout's config digest against the local image ID. Unsealed builds
pass `--names-only` (#1261), because `payload-prep.sh` re-commits the payload and the ID
can't match. `iso-install-test --secure` also runs the sealed form.

### Resolve a binary before prefixing `sudo` — `command -v` answers for the caller's PATH

*Source: dakota-iso `9c123ee` — "docs(skills): capture CI action pin dereferencing and sudo
PATH lessons (#234)". Mined 2026-10-14. The pin-dereferencing half is already covered in
[`ci-runner.md`](ci-runner.md) § SHA pinning — do it by hand; `mise lint` does not auto-pin.*

Upstream's `cosign` was installed by a setup action into `$GITHUB_PATH` and vanished under
`sudo just`, because the runner's sudoers sets `secure_path`. The general shape:
`command -v tool && sudo tool` tests one PATH and executes with another.

**Whether PATH survives depends on the host's sudoers, not on "sudo".** Checked 2026-10-14:

- **krytis host:** sudo-rs 0.2.15. Its default `env_keep` includes `PATH`
  (trifectatechfoundation/sudo-rs `src/defaults/mod.rs` at `v0.2.15`), and krytis's
  `/etc/sudoers` is `#includedir /etc/sudoers.d` with no `secure_path` in any drop-in
  (`elements/core/sudo-rs.bst`). The caller's PATH is kept, so this does **not** bite on
  krytis.
- **Fedora, Debian and Ubuntu default sudoers** set `Defaults secure_path=…`. There, a tool
  found only under `$HOME` or Linuxbrew is gone under sudo.

**Fixed in krytis for #1249.** `scripts/e2e-lib.sh` `e2e_monitor` was exposed on a non-krytis
dev host. It set `prefix=sudo` when the QEMU monitor socket was root-owned, checked
`command -v socat` on the user's PATH, then ran `$prefix socat … 2>/dev/null || true`. A
brew-only socat passed the check, failed under sudo, and the error was swallowed before the
python3 fallback could run, so `system_powerdown`/`quit` (`scripts/iso-install-fisherman.sh`)
and `screendump` (`mise/tasks/iso-verify-boot`) were silently dropped. Only `_e2e_stop`'s
SIGKILL fallback hid it.

It now resolves first and then prefixes, for both socat and the python3 fallback:
`socat=$(command -v socat)` → `$prefix "${socat}" …`. To reproduce without a
`secure_path` host, put a stub `sudo` that runs `env PATH=/usr/bin:/bin "$@"` and a
user-only stub `socat` first on `PATH`, then `chmod 555` the socket so the prefix is taken.
The old code dropped the command and the new code delivered it.

### `images.json` `flatpak_var_path` is the target's var **root**

*Source: dakota-iso `0a349a9` — "fix(iso): installed ostree systems get their Flatpaks
(#225)". Mined 2026-10-14.*

fisherman appends `lib/flatpak` to `flatpak_var_path` itself
(`filepath.Join(target, flatpakVarPath, "lib", "flatpak")` in tuna-os/fisherman
`fisherman/internal/post/post.go` `CopyFlatpaks`, checked at `b0348d98` on 2026-10-14).
Upstream's ostree variants set it to `var/lib/flatpak`, so Flatpaks were copied to
`/sysroot/var/lib/flatpak/lib/flatpak` and installed systems had none. Upstream's own
comment described the key the wrong way too.

krytis's value is correct: `state/os/default/var`, in the `images.json` heredoc in
`live/src/configure-live-krytis.sh`, which now carries a comment saying so (#1250). The
key name invites a "fix" to `…/var/lib/flatpak`, which would ship installed systems with no
Flatpaks and no error. When the key is empty, fisherman auto-detects a composefs-native
target and lands on the same `state/os/default/var/lib/flatpak`, so for krytis the
explicit value only pins what auto-detection would choose. A wrong value is the only way
to break it.

---

Copy patterns from `../dakota-iso/` and adapt — same convention as
[`dakota.md`](dakota.md) and [`zirconium-hawaii.md`](zirconium-hawaii.md): no symlinking, no
junctioning, no `DAKOTA_ISO_DIR`-style runtime dependency. krytis's ISO pipeline is
self-contained by design since #840.

### The installer must not offer XFS for a composefs image

*Source: dakota-iso `2d54023` (projectbluefin/dakota-iso#287, 2026-10-27). Mined
2026-10-31.*

`images.json` carried `"composefs": true` next to `"filesystems": ["btrfs", "xfs"]`.
fisherman refuses that pair ("composefs-backend requires fs-verity, which XFS does not
support"), so a user who picked XFS in the installer got a failed install, not a choice.
The QEMU install gates never saw it because their recipes always use btrfs. Upstream
offers btrfs only for composefs targets and added a test that fails if a composefs entry
offers xfs again.

Krytis had the same pair in `live/src/configure-live-krytis.sh`'s `images.json` heredoc
and is composefs-only, so the fix there is unconditional: `"filesystems": ["btrfs"]`. `live/Containerfile` still
installs Debian's `mkfs.xfs`/`xfs_repair` into the live environment; this change leaves
that alone, since the installer UI choice is what failed.

### Anything the ISO build fetches by URL becomes part of every installed system

*Source: dakota-iso `c1c4c6f` (projectbluefin/dakota-iso#264) and `222a5dc`
(projectbluefin/dakota-iso#257), mined 2026-10-31.*

Two downloads in `live/src/install-flatpaks.sh` worked like an unpinned action:

- **The installer bundle** came through `releases/latest/download/`, and it runs as root on
  every machine that boots the ISO. Upstream pins the release tag and both bundles'
  SHA-256 in a lock file and fails the build on a mismatch, and has bumped it twice since
(`95bab1ac` for fisherman v0.5.3, `7974f6fa` for tuna-os/fisherman#399). **Ported in
#1454 (2026-11-20):** `live/src/installer-bundle.lock`, verified by
`live/src/install-flatpaks.sh`, re-pinned by `mise run installer-bundle-update` and the
`track-installer-bundle` job. See [`krytis-live-config.md`](krytis-live-config.md) § The
installer bundle is pinned by tag and SHA-256.
- **Flathub's `.flatpakrepo`** was handed to `flatpak remote-add` by URL. Its `GPGKey=` is
  the trust root for every later Flatpak download, and `/var/lib/flatpak` is copied onto
  installed systems, so one bad response would become every installed machine's Flathub
  key. Upstream checks the descriptor into the repo. In krytis the download turned out to
  be fetched and thrown away: the source image already ships the sha256-pinned
  descriptor in `/usr/share/flatpak/remotes.d/`, and flatpak applies that one first. #1455
  now passes that file to `remote-add` and fails the build when it is missing, so no
  vendored copy is needed. See [`bst.md`](bst.md) § Flatpak: Transitive Presence and
  Flathub Config.

The test to apply to any new fetch in `live/`: if what it downloads ends up in the ISO or
on the target, pin it by digest or check it into the repo, with an update path that opens
a reviewable PR.

### 2026-11-15 pass (`16e6135..863586a`): where the lessons went

- **`echo "$LOG" | grep -q` misses matches under pipefail** (`febc6e5d`). →
  `docs/skills/mise.md` § `echo "$big" | grep -q` under pipefail can report a real match as no match.
- **`sync` before unmounting a second mount of an installed partition** (`8c9dbe75`), **an
  empty `/run` in the squashfs** (`130cceda`), and **keep a readiness wait's last error**
  (`b1903fd6`). → `docs/skills/krytis-live-config.md`, three 2026-11-15 sections at the end.
  Code fixes: #1622, #1623.
- **Deferred to #479:** the single-copy embedded store via `podman save`/`load` (`7974f6fa`)
  and the `containersStoragePath` receipt the release gate would then have to accept
  (`c816b664`). Together they would recover the roughly 1.8 GB #1479 added to the ISO.
- Not taken: the debug-SSH shadow-patch failures (krytis never reopens the installed root),
  `gh api -G` (krytis has no such call), image-ref dispatch restrictions (krytis's
  `build-iso.yml` has no free-form image input), Prow, OWNERS and merge-queue CI.

### 2026-12-08 pass (`863586a..047e769`): where the lessons went

- **A clean `FILE CORRUPTED` grep doesn't prove the btrfs fs-verity bug is absent**
  (`271902c5`, `4f2d511b`, `../dakota-iso/docs/btrfs-seed-qualification.md`). → `docs/skills/bootc-vm.md`
  § A clean `FILE CORRUPTED` grep is not a pass, and `docs/design/live-installer.md` gap 1.
- **A disc boot can attach the hybrid ISO twice** (not on Krytis; `dd1b2274`, Utah's
  `systemd-loop@.service.d/50-utah-live.conf`). → `docs/skills/live-iso.md` § Known limits.
- **Promoted from #479:** tests that run the real scripts against stubs (`bc38521`,
  `32ba49d`, `786b574`). → `docs/skills/mise.md` § Testing a script by running it against
  stubs.
- **Deferred to #479:** PCR 7 sealed in the live session needs the same shim chain as the
  installed boot (`8e6a9d88`, `dd1b2274`), the live-only PAM `nullok` override
  (`40fafc2f`), and cosign v3 ISO checksum signing (`d41e0082`, `ad361523`, `99365841`).
- Not taken: `fbx64.efi` beside shim makes shim run its fallback (`8e6a9d88`); krytis's
  `build.py` never copies it. The Utah installer medium, and the fisherman CI internals
  #1947 retires.

### 2026-12-18 pass (`047e769..f43e1d4`): where the lessons went

- **Repository-scoped secrets are readable from any branch** (`2bf350d2`). →
  `docs/skills/ci-runner.md` § R2 publish; moving krytis's secrets is #2168.
- **`systemd.mask=` on the live command line misses user units** (`711594fe`). →
  `docs/skills/live-iso.md` § The installer service; fix in #2167.
- **Promoted from #479:** PCR 7 sealed in the live session needs the same shim chain
  (`8e6a9d88`, `dd1b2274`) → `docs/skills/live-iso.md` § The signed live UKI; and a
  caller's `permissions:` cap a reusable workflow's jobs (`74bd985`) →
  `docs/skills/ci-runner.md` § R2 publish.
- **Deferred to #479:** choose a switch or rollback candidate by E2E status and
  `.created`, not tag order (`e29687cb`, `3450c900`).
- Not taken: 39 Renovate bumps, fisherman `live/` squashfs and Flatpak changes #1947
  retires, the rclone and timeout tweaks krytis already has, the LUKS E2E brightness check,
  upstream-only CI scripts, and the experimental EROFS installer.
