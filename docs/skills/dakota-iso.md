# dakota-iso Reference

Load when referencing the sibling live-media project at `../dakota-iso/` — to understand
a lesson mined from it. Krytis's first ISO (fisherman's) was forked out of it and retired in
#1947. The ISO Krytis builds now comes from projectbluefin/dakota:
[`live-iso.md`](live-iso.md). This file is only about upstream.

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
registry,live_title,live_label}`, one line each, read by the justfile. Every path in this
file is dakota-iso's unless it says krytis.

Krytis's ISO was built by this project until #838/#839 ported the call graph in-tree
([#519](https://github.com/starlit-os/krytis/issues/519) has the file-by-file BOM). #1947
deleted that port in 2026-12.

## Fork State — there is no fork any more

Krytis tracks `projectbluefin/dakota-iso` **directly**, the way `zirconium-hawaii` is
tracked: the local checkout's `origin` is the upstream repo, and no fork sits in the loop
(`upstream-sync.md` § An `origin` pointing at a fork makes the sync lie explains why that
matters). The `kitten-lily/dakota-iso` fork was reset to upstream and then **deleted** in
#841. Do not re-fork it to make a change here; see § Third-party repositories in
`AGENTS.md`.

That fork carried four krytis-specific commits on `main` (`a5780cf`, `ab94dcf5`,
`8ee95564`, `3d32f848`): the krytis variant, the installer rebrand, sealed-payload support
(`PAYLOAD_SEALED`/`PAYLOAD_REF`, `sealed-test-qemu`) and the
root-free LUKS install chain — **none of which exist upstream**. That logic
moved into krytis and went away with fisherman's ISO in #1947. The pre-demotion git history is archived twice on the dev host, since GitHub no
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

### `dakota/src/` was a second copy of `live/src/` — deleted 2026-09, and what actually held it

*Source: dakota-iso `50169c33` — "[architect] refactor: make live/src the single source of
the live ISO tree (#177)". **Historical.** That tree is gone upstream as of 2026-09, so a
commit "in `build-iso.sh`" can now only be `live/src/build-iso.sh`; the old "check the path,
not the filename" caveat is spent.*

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
in, 2026-10-24). Re-mined 2026-10-31.*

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

**Krytis status:** the seed ISO has no file-backed boot path. Its hook looks for the
`dakota-live` filesystem on a disk or DVD drive, and nobody has tested Ventoy or a GRUB
loopback. Treat both as unsupported.

### Sealed payloads are not an upstream concept

Upstream's install gate greps the installed system's serial console for
`Reached target Graphical Interface`, which a sealed (signed-UKI) system can never produce,
because its command line is frozen. Sealed payloads and their test chain came from the
krytis fork. Do not expect a fix for those areas to appear upstream, and do not file one
there.

### A port carries upstream's dead code with it

*Source: dakota-iso `7c9d6c6f` — "fix(live): remove dead superiso-store script and --store
flag from build-iso.sh (#171)".*

Nothing upstream could call `--store` any more, and passing it would have embedded the
payload twice. Krytis carried the flag, its option text and its copy block verbatim until
#935, because `docs/plans/done/2026-08-06-hard-fork-dakota-iso.md:358` told the port to keep
it. The instruction was right the day it was written and wrong three weeks later. When
porting, ask of each flag whether anything reaches it.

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

**`FROM` lines need it too** (dakota-iso `16e6135`, projectbluefin/dakota-iso#293, mined
2026-10-31). The section above was once headed "RESOLVED in krytis" while the ISO's own
Containerfiles still pulled `debian:bookworm` and `fedora-minimal:latest` by tag, so a retag
upstream changed the ISO with no diff. Those files went with #1947. A `FROM` line is a
manifest Renovate can read: a new Containerfile with an external base needs the `dockerfile`
manager enabled for it in `.github/renovate.json5`, not a `<name>-update` task.

### An emulator probe that fails to exec costs you the serial log, not just the binary

*Source: dakota-iso `8ff32cc0`, sub-fix "fix(qemu): select executable emulator for E2E".*

Upstream's probe selected a candidate path that existed but was not executable, so QEMU
exited **126 before creating any serial log**. The harness then greps an empty file and
reports a boot failure: a missing-tool error wearing a boot-hang costume. **A tool-resolution
failure that happens after the harness has committed to reading a log file is
indistinguishable from a boot hang.** krytis's QEMU tasks probe a bare name with `command -v`
before they start, where PATH lookup filters on the exec bit. (`command -v` on an absolute
path checks it too, in bash and busybox `ash`.)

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

The hazard is that such a default is only correct because of a `set` line that may be
hundreds of lines away. Move the read into a helper, an `sh -c` or a `podman unshare bash -c`,
and it fails mute. krytis had five of these, all in the scripts #1947 deleted. Make the
*reader* independent of pipefail, as upstream did, rather than trusting every caller.

**pipefail does not save you from a blank file.** *Source: dakota-iso `fee4040` — "fix(build):
unify composefs resolution across host, container, and squashfs scripts (#176)". Mined
2026-10-14.* `|| echo "$default"` covers a **missing** file only. With pipefail in scope, an
empty or whitespace-only file still gives `cat` exit 0 and `tr` output `""`, so the caller
gets the empty string anyway. Upstream's reader now trims and then falls back when the value
is missing **or** blank (`read_variant_config` mirrors `_vc_read`), and each mode has one
authority for composefs instead of three scripts deciding it separately.

krytis had the pre-fix split until #1247: a blank file made one build run half of each path,
because three scripts read the value in three ways. If only one value is ever valid, delete
the knob, as #1247 did.

### What the ISO embeds and what the installer asks for can drift apart

*Source: dakota-iso `bd407ff` (guard that the embedded ISO payload is the image the installer
requests, #223) and `965938f` (#241). Mined 2026-10-14.*

Upstream's Utah ISO embedded `utah:testing` while its installer recipe asked for
`utah-nvidia:testing`, so every offline install failed. The two names lived in unrelated
files. An install test that writes its own recipe can't catch it. Krytis's seed ISO has one
value: `build.py` takes the origin as an argument and the installed system records it.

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

**Fixed in krytis for #1249.** The ISO tests' QEMU monitor helper (deleted in #1947) was
exposed on a non-krytis dev host. It set `prefix=sudo` when the QEMU monitor socket was root-owned, checked
`command -v socat` on the user's PATH, then ran `$prefix socat … 2>/dev/null || true`. A
brew-only socat passed the check, failed under sudo, and the error was swallowed before the
python3 fallback could run, so the commands were silently dropped.

Resolve first and then prefix: `socat=$(command -v socat)` → `$prefix "${socat}" …`. To reproduce without a
`secure_path` host, put a stub `sudo` that runs `env PATH=/usr/bin:/bin "$@"` and a
user-only stub `socat` first on `PATH`, then `chmod 555` the socket so the prefix is taken.
The old code dropped the command and the new code delivered it.

---

Copy patterns from `../dakota-iso/` and adapt — same convention as
[`dakota.md`](dakota.md) and [`zirconium-hawaii.md`](zirconium-hawaii.md): no symlinking, no
junctioning, no runtime dependency on the checkout.

### Anything the ISO build fetches by URL becomes part of every installed system

*Source: dakota-iso `c1c4c6f` (projectbluefin/dakota-iso#264) and `222a5dc`
(projectbluefin/dakota-iso#257), mined 2026-10-31.*

Two downloads of the old ISO build worked like an unpinned action. The installer bundle came
through `releases/latest/download/` and ran as root on every machine that booted the ISO; an
upstream release changed its contract overnight and no ISO built after it could install
(#1479, pinned in #1454). Flathub's `.flatpakrepo` was handed to `flatpak remote-add` by URL,
and its `GPGKey=` is the trust root for every later Flatpak download (#1455; see
[`bst.md`](bst.md) § Flatpak: Transitive Presence and Flathub Config).

The test for any new fetch in an ISO build: if what it downloads ends up in the ISO or on the
target, pin it by digest or check it into the repo, with an update path that opens a
reviewable PR. When an install breaks and nothing in krytis changed, compare the fetched
versions with the last good build first.

### 2026-11-15 pass (`16e6135..863586a`): where the lessons went

- **`echo "$LOG" | grep -q` misses matches under pipefail** (`febc6e5d`). →
  `docs/skills/mise.md` § `echo "$big" | grep -q` under pipefail can report a real match as no match.
- **`sync` before unmounting a second mount of an installed partition** (`8c9dbe75`), **an
  empty `/run` in the squashfs** (`130cceda`), and **keep a readiness wait's last error**
  (`b1903fd6`). → `docs/skills/live-iso.md` § Lessons from fisherman's ISO.
  Code fixes: #1622, #1623.
- **Deferred to #479:** the single-copy embedded store via `podman save`/`load` (`7974f6fa`)
  and the `containersStoragePath` receipt the release gate would then have to accept
  (`c816b664`). Together they would recover the roughly 1.8 GB #1479 added to the ISO.
- Not taken: the debug-SSH shadow-patch failures (krytis never reopens the installed root),
  `gh api -G` (krytis has no such call), image-ref dispatch restrictions, Prow, OWNERS and merge-queue CI.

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
