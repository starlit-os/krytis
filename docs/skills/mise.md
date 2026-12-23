# mise — task runner and tool manager

Every maintenance task must be a `mise <task>` call. krytis has never carried a
`Justfile` — `just` is the sibling trees' pattern (dakota runs CI-gated `just`
recipes; see [`workflow.md`](workflow.md) § Retargeted PRs Skip CI), not this one.
**Requires mise ≥ 2026.6.10** (for `[env]` default values).

## Quick reference

```bash
mise bst build stacks/base-system.bst             # build an element
mise bst show --deps all stacks/bootc.bst         # show dep graph
mise bst source track core/bootc.bst              # track new refs
mise validate                                      # check all key element graphs resolve
mise generate-image-version                        # update include/image-version.yml from git
mise load-image                                    # bst build + oci-assemble + podman pull → localhost/krytis-input:latest
mise lint                                          # bootc container lint via Containerfile
mise chunkify                                      # rechunk into composefs-ready component layers
mise kernel-update                                 # bump linux-cachyos to latest CachyOS v3 release
mise upstream-sync                                 # sync the tracked upstream mirrors, report new commits
```

`--` is not needed. The bst task uses `#USAGE arg "<args>" var=#true` which captures all
remaining args as positionals, so flags like `--deps` and `--tar` pass through without it.

## Standard build workflow

```
mise validate --pull          # confirm element graph resolves (--push with push access)
mise load-image --pull        # BST build → podman local storage (or `mise build --pull` for the whole gate chain)
mise lint                     # bootc container lint (squash-all)
mise umbriel-config-validate  # umbriel validate on the shipped /etc/xdg config (#980)
mise cracklib-dict-check      # pwscore must reject a dictionary word in the built image (#1001)
mise portal-routing-check     # which portal backend serves each interface under Umbriel (#1027)
mise dbus-activation-check    # no two D-Bus activation files on one bus claim the same Name= (#1858)
mise sigpolicy-check          # the container signature policy hosts enforce: in force, parses, key present (#418)
mise swap-audit               # swap is zswap + swapfile, no zram, nothing overriding config/swap.bst (#510)
mise devel-exceptions-check   # build gate for D-Bus, systemd and krytis-prompter pkg-config and C probes
mise generate-fakecap-manifest --pull # regenerate files/fakecap-manifest.tsv (only when elements change; --pull fetches artifacts the build never downloaded)
mise chunkify                 # rechunk into composefs-ready component layers
mise load-image-root          # copy krytis:latest into the ROOT podman store (sudo)
mise generate-disk            # bootc install to-disk → bootable.raw
mise boot-vm                  # QEMU boot (native KVM or qemux/qemu-docker)
mise convert-to-qcow2         # raw → qcow2 for GNOME Boxes / virt-manager
mise boxes-vt --vt 5          # switch a Boxes/libvirt VM to a VT (Boxes cannot send Ctrl+Alt+F5)
mise switch-local             # bootc switch THIS machine to the local build (auto-seals if UKI-booted)
```

**Pass `--push` if you have push access, else `--pull`, on every `bst`/`validate`/
`load-image`/`build` invocation where credentials resolve.** No flag means *no remote
cache at all for krytis's own elements* (§ `--push`/`--pull` — opt-in bow Buildbarn
cache below), so every element the local CAS is missing gets rebuilt from source even
though bow already has it — which is the normal state in a fresh worktree, since a
worktree shares `~/.cache/buildstream` but any element whose cache key moved since the
last local build is a miss. Credentials resolve automatically when `fnox` is configured
(or `BUILDBARN_PUSH_TOKEN`/`BUILDBARN_PULL_TOKEN` is exported). When they don't, or when
bow can't be reached (#1113, § `--push`/`--pull` below), the task fails fast rather than
silently building uncached, so there is no downside to trying the flag first. Observed
2026-09-28 (#869): a flagless
`mise run bst -- build desktop/xwayland-satellite.bst` (an element since removed, #1567) in a new worktree spent 9 min
pulling freedesktop-sdk bootstrap artifacts alone before reaching the element. If the flag
fails with fnox's `Proton Pass: … This operation requires an authenticated client`, the
fix is `pass-cli login`, then retry with the flag — never drop it to get past the error.

**`--pull` is the default, not an option to remember.** The flag lives in the commands above
for that reason: a bare `mise run build` copied from AGENTS.md's Verification gate or from
another skill's prose builds without bow. Seen 2026-11-16 (#1630): a flagless
`mise run build` spent over 25 min compiling freedesktop-sdk and GNOME components
(`components/_private/vala-bootstrap.bst`, `sdk/cairo.bst` among them) before anyone
noticed that no `Pulling artifact … <- https://bst-cache.werewolf-stonecat.ts.net:7981`
line had appeared. Restarted with `--pull`, the first 55 pulls in the log came from bow. When a
build log shows pulls only from `cache.freedesktop-sdk.io` and never from bow, the flag
is missing.

**Check free disk on the podman/CAS filesystem before starting — `mise run build` can burn
the whole BST build and then die in `lint`.** Each build leaves an ~8 GB untagged
`localhost/krytis-input` layer set behind in podman storage, so they accumulate fast. The
failure looks like a podman bug, not a disk problem:

```
Checks passed: 14                                  ← bootc container lint itself passed
Error: committing container for step … writing blob "sha256:…": unpacking failed
exhausting input failed (error: write …/containers/storage/overlay-layers/tmp/…:
  no space left on device)
```

`podman image prune -f` clears the dangling layers (freed 33 GB on 2026-09-28, #869), then
re-run `mise run build --pull --force` — every BST artifact is already cached, so only
`load-image`/`lint`/`umbriel-config-validate`/`cracklib-dict-check`/`portal-routing-check`/`dbus-activation-check`/`sigpolicy-check`/`swap-audit`/`devel-exceptions-check`
actually re-run.

**Check the right filesystem.** On a Fedora-derived host `$HOME` is typically its own
btrfs subvolume: both `~/.local/share/containers/storage` and `~/.cache/buildstream` (no CAS
quota unless your BuildStream config or `BST_CACHE_QUOTA` sets one) live there, and `df -h /var` can report hundreds of
GB free while the one that matters is at 100%. Use the paths, not the mountpoint you
assume:

```bash
df -h ~/.local/share/containers/storage ~/.cache/buildstream
```

**Stop and ask before letting a build rebuild the toolchain.** If a build is about to
build freedesktop-sdk's toolchain — anything under `freedesktop-sdk.bst:bootstrap/`
(`bootstrap/build/gcc-stage1.bst`, `gcc-stage2.bst`, `bootstrap/gcc.bst`, …) or
`components/llvm.bst` / `components/rust.bst` — **stop it and ask the user before
continuing.** krytis never changes those elements, and the junction ref moves rarely, so
their artifacts are normally cached locally or in bow. A toolchain build almost always
means the cache is not where the build expects it, not that the toolchain needs
rebuilding. Letting it run costs hours, and on a shared machine it also starves every
other build.

Seen 2026-10-02: a `mise run build --pull` started compiling
`bootstrap/build/gcc-stage2.bst` from scratch, with 242 of 917 elements missing locally,
including `components/rust.bst` and `components/llvm.bst`. The local BuildStream cache
the build normally runs against was not available, so `~/.cache/buildstream` was nearly
empty and everything looked like a miss. Nothing in the build output says "your cache is
gone"; it just starts building gcc.

Likely causes, in order, and what to check:

1. **The local cache is missing or empty.** `du -sh ~/.cache/buildstream/cas` shows how
   much is actually there; a few hundred MB where there are normally tens of GB means the
   cache this machine usually builds against isn't in place. Where that cache lives is
   machine-specific, so ask the user rather than guessing.
2. **No remote cache.** The build was started without `--pull`/`--push`, or the token did
   not resolve, or bow (`bst-cache.werewolf-stonecat.ts.net`) is unreachable. With `--pull`/`--push` the
   last two now stop the task before bst starts (#1113). Without either flag, check the
   build's `Initializing remote caches` line and the `artifacts:` block of the generated
   `--config` file.
3. **The toolchain was never warmed.** Before #1077, `cache-warm.yml` and `mise run
   warm-cache` built `oci/krytis/image.bst` with bst's default dynamic plan. That plan
   fetches a build dependency only when something has to compile. On a warm `main`
   nothing does, so `rust`/`llvm`/`bootstrap/*` were never pulled, built or pushed,
   while the run still reported success and `Cached elements: 685`. The first branch
   that changed a Rust element (#1028, 2026-10-02) found all three missing from local,
   bow and `cache.freedesktop-sdk.io`. **A fast warm on `main` is not evidence that
   a branch can compile.** Both now pass `--deps all`, and cache-warm's job summary
   lists every uncached element (docs/skills/ci-runner.md § Reading a cache-warm run: the
   cache report).
4. **The junction ref, `project.conf` or `include/` changed** in the branch or on `main`.
   This one is a real cache miss; the user still decides whether to spend the hours now.
   The daily cache-warm builds `main` only, so a junction-bump branch never gets its
   toolchain warmed by waiting. Once the user approves, dispatch it on the branch:
   `gh workflow run cache-warm.yml --ref <branch>`, then approve the run in the Actions
   UI: a branch run gets the push token only through environment `cache-push-branch`,
   which waits for the owner (docs/skills/ci-runner.md § Repository-scoped means readable
   from any branch). A bare `gh workflow run cache-warm.yml`
   warms `main` again and leaves the branch's toolchain missing. On 2026-10-31 the
   26.08.2 → 26.08.4 bump (#1211/#1222) found 65 of 67 toolchain artifacts unpullable.
   The user may prefer to build it locally instead: for the 26.08.5 bump (#1819,
   2026-11-30) the owner chose `mise run build --push` on melog ("melog is faster than
   the VPS"). That full cold build took about 5h30m and left the toolchain in bow, so the
   PR's CI and the publish build pulled it.

**Building a cold toolchain locally: drop freedesktop-sdk's cache, then check what CI
needs.** Two things the 26.08.5 build on melog hit:

- **`cache.freedesktop-sdk.io` can stall and then kill the build.** freedesktop-sdk's
  `project.conf` recommends it, so it is asked before the upstream URL for every source
  and artifact bow doesn't hold. With `x86_64_v3` its artifacts mostly don't match, and
  where its index does hit, the blob download can hang for five minutes until gRPC
  status 4. That turns a fetch failure fatal (`ci-runner.md` § Freedesktop SDK remote
  cache errors). Drop it for the run with `override-project-caches: true` under both
  `artifacts:` and `source-caches:`, as `bench-cold-build.yml` does. Without
  `--config`, `mise/tasks/bst` layers its bow overlay over the user's default config
  (`scripts/bst-merge-user-config.py`, which reads `$XDG_CONFIG_HOME/buildstream2.conf`
  first). So scope the override to one run by pointing `XDG_CONFIG_HOME` at a scratch
  directory holding that `buildstream2.conf`, plus symlinks to everything else in
  `~/.config` so mise and fnox still find theirs. bst then prints `layered over
  <dir>/buildstream2.conf`, and the log shows no `cache.freedesktop-sdk.io` line. Don't
  edit the user's own config for this. It is shared with every other build on the
  machine.
- **A local image build doesn't push every toolchain element CI checks.** Afterwards,
  the PR's `Build changed elements` still failed its toolchain gate on
  `freedesktop-sdk.bst:bootstrap/build/rsync.bst (not in index)`. The image build never
  needed that element, so it was neither in the local cache nor in bow. After a local cold
  build, run `mise run toolchain-cache-check --push`, and build whatever it lists with
  `mise run bst --push build <element>`. `--repair` can't help
  there: it restores index entries from the local cache, and the artifact isn't local.

How to spot it:

- **Before starting**, run `mise run toolchain-cache-check --pull`. For every toolchain
  element in the build closure (67 on 2026-10-03) it accepts the local cache, and
  otherwise asks bow whether a pull would actually succeed: the index entry, then in
  storage the Artifact proto, every Directory and file of its `files` tree, its
  metadata and logs (`scripts/bow-artifact-check.py`, no file data downloaded). It
  fails, listing them, on any that cannot be pulled. It does **not** use `bst artifact
  show`: that only asks the index, and bow's index outlived evicted llvm and rust data
  on 2026-10-03 (#1094). It fails differently when bow can't be queried at all (token,
  network), because that is not evidence the toolchain is missing. Four workers share the two
  channels (#2095). Consume results in input order and stop reporting at the first
  RPC failure. Close both channels before joining the pool to cancel outstanding
  reads on failure. Repair depends on exit 1 and
  the exact detail `not in index`. A stale index with missing storage must stay
  distinct. Run `mise run bow-artifact-test` to exercise this offline. `publish.yml` runs it as its first
  build-related step (#1077). The plan the build prints only reflects the local cache:
  `waiting`/`fetch needed` toolchain lines are a reason to run the check, not proof.
  **A passing check does not carry over to the next command.** It shows the missing
  artifacts *could* be pulled, and only a build run with `--pull`/`--push` actually pulls
  them. On 2026-10-08 the check passed (61 local, 6 pullable), and the flagless
  `mise run bst build desktop/noctalia.bst` that followed spent 50 min compiling
  `bootstrap-build-gcc-stage2` and `bootstrap-gcc` before it was stopped.
- **While it runs**, a line like
  `[build:freedesktop-sdk.bst:bootstrap/build/gcc-stage2.bst] START` in the build log
  means the remote did not have it either. That is the point to stop and ask.

#### A strong-key index entry evicted while the weak one survives: --push can't heal it

As of 2026-11-21 (BuildStream 2.7.0), `buildstream/_artifactcache.py` calls
`_push_artifact_proto()` from `push()` and sends both the strong and weak URNs in
one `FetchBlob` request. A hit on either URN skips the index push. On that date
bow had evicted the strong entry for `freedesktop-sdk.bst:bootstrap/build/stripper.bst`
while its weak entry survived. BuildStream logged “already has artifact … cached”
while the toolchain check reported “not in index”.

Run `mise run toolchain-cache-check --push --repair` from a machine whose local
cache holds the artifact for the current key. Repair checks bow even for local
hits, runs `bst artifact push` for candidates, then registers the strong URN
only after confirming that bow storage holds the matching local Artifact proto.
It rechecks those artifacts for pullability.

`cache-warm.yml` runs that repair after every build (#2013), and so does
`mise run warm-cache --push` for the default `oci/krytis/image.bst` target. Its
`--deps all` build leaves the whole toolchain in the local cache, which is what
repair needs. Before that, cache-warm run 48273250356 passed on 2026-12-09 while
its push of `bootstrap/symlinks.bst` was skipped as “already has artifact
bbd9ac44 cached”, and the publish after it failed its Toolchain cache gate on
`bootstrap/symlinks.bst (not in index)`. A passing cache-warm therefore means bow
can serve the toolchain, not only that the build pushed what it built.

When you stop a build, make sure its sandbox stops too. Killing only the `bst` client
can leave `buildbox-run`/`bwrap` compiling under `systemd --user` with nobody to collect
the result. Find them with `ps -eo pid,ppid,etimes,args | grep buildbox`; a `buildbox-*`
process whose parent is `systemd --user` is an orphan.

- `include/image-version.yml` is **gitignored** — generated at build time, never committed.
  `bst` and `validate` tasks declare `depends=["generate-image-version"]` so it's always
  regenerated automatically. `mise bootstrap` also generates it for fresh clones.
  Manual `mise generate-image-version` is only needed if you want to regenerate without building.
- **The version is stamped at OCI assembly, not in the graph** (#2065). `core/os-release.bst`
  writes only the branch (`26.08`), which is also what the initrd's `initrd-release` shows.
  `scripts/oci-assemble.py` turns that into the full `VERSION`/`VERSION_ID` in the finished
  image's `/usr/lib/os-release` and appends `IMAGE_VERSION` and `KRYTIS_COMMIT`, before
  `lint`, `seal-uki` or ukify read it. Don't use the version in an element: it moves with
  every image commit, and in `core/os-release.bst` it rebuilt the initrd and everything above
  it each time. Consequences: an artifact checked out with `bst` has no version, and the
  image's version is that of the `load-image` run that assembled it.
- **The image version is stamped in UTC** (#2153). `generate-image-version` formats the stamp
  commit's committer time with `TZ=UTC git log --date=format-local:%Y%m%d%H%M`. Plain
  `--date=format:` uses the zone recorded in the commit, and a GitHub merge commit records the
  zone of whoever merged: web-UI merges here are `+01:00`, automation is `Z`. With mixed zones, a
  later merge could stamp a lower version: `2cb36a48` (05:46 UTC, merged at `+01:00`) stamped
  `…0646` and the later `c5c8bd6a` (05:51 UTC) `…0551`. Format any commit time you compare or
  sort the same way, as `chunkify` does for the `org.opencontainers.image.created` annotation.
- `lint` must be run after `load-image` — not automatically re-triggered. **`mise lint` on
  its own is not a build and will happily pass against a stale image.** It runs the
  Containerfile against whatever `localhost/krytis-input:latest` currently is, so on a branch
  whose elements have never been loaded it validates the *previous* branch's image and reports
  success. Observed while testing an element swap: `lint` passed while the image still
  contained the elements the branch had removed. Use `mise run build`
  (`generate-image-version` → `load-image` → `lint` → `umbriel-config-validate` →
  `cracklib-dict-check` → `portal-routing-check` → `dbus-activation-check` → `sigpolicy-check` → `swap-audit` → `devel-exceptions-check`), and confirm
  the change by inspecting image *contents* — `podman run --rm localhost/krytis:latest ...`,
  or `/usr/manifest.json` for element-level presence — never by the lint exit code alone.
- **`localhost/krytis:latest` and `localhost/krytis-input:latest` are shared across
  every worktree.** A build in another worktree can replace either tag after your
  `mise run build` passes, so a later content smoke or `boot-test` may exercise that
  other image. On 2026-10-25 a build tagged the expected image as `5b677ceb`; after
  `boot-test`, the rootless tag was `8793c763` and contained main's old
  presence-bridge binary and mise tasks. Re-running `mise run build --pull --force`
  restored the branch image as `24b41d34`. Inspect changed contents immediately after
  the build, then capture its ID with `podman image inspect` before a long-running
  check and assert the tag still has that ID after it.
  `boot-test` copies whichever object the tag names when `generate-disk` starts; its
  pass does not prove the tag still names that image afterward.
  **The race also fits inside one `mise run build`.** `load-image` tags
  `krytis-input:latest`, and the Containerfile step that follows reads it back by name. On
  2026-11-17 (#1649), another worktree's `load-image` landed between those two steps. The
  branch's input image (`1f4c1835`, with `/usr/bin/luciole`) was left untagged, the branch
  build produced `localhost/krytis:latest` from the other input (`4bb5252e`, no Luciole),
  and lint plus all four image gates passed against it. A clean `mise run build` exit
  doesn't prove its gates saw your elements. Assert one changed file is in the image
  (`podman run --rm --entrypoint /usr/bin/test localhost/krytis:latest -e <path>`) before
  trusting the gates or starting `boot-test`.
- **`mise lint` rewrites the whole image once.** Keep clock restoration,
  `bootc container lint`, the Microsoft cert copy and conditional signing in
  the same `sealed` stage (#2098). With Podman 6.2.1 / Buildah 1.46.0,
  `--squash-all` committed the full image twice when a separate `base` stage
  ran the first two steps, even with signing disabled. When profiling, time
  the gap after lint as well as the final COMMIT. Dropping the squash flag
  leaves multiple layers. For a signed build, `seal-uki` targets this stage
  by name and passes its squashed result to `Containerfile.seal-uki`.
- **`mise lint` needs real free disk, not just CPU time — a "no space left on
  device" failure here is a storage problem, not a broken Containerfile.**
  `--squash-all` writes a full rewritten copy of the image into podman's graphroot
  (`~/.local/share/containers/storage/overlay-layers/` for the default rootless
  store) before the old one is dropped, so peak usage during the build is close to
  **2×** the image size, not 1×. Observed live: `mise run lint` failed with
  `Error: committing container for step {...}: exhausting input failed (error:
  write .../overlay-layers/tmp/temp-dir-.../0-addition: no space left on device)`
  on a host whose home partition (where the rootless podman store lives) had
  dropped to 7.5G free against a ~16G podman image store (`podman system df`).
  Before debugging the build itself, check `df -h` on the podman graphroot
  (`podman info --format '{{.Store.GraphRoot}}'`) and `podman system df` — the fix
  is usually `podman image prune`/freeing host disk, not an element or
  Containerfile change.
- `generate-disk` requires `sudo` (bootc loopback install needs root).
- **Three stores, two hops.** `load-image` puts the BST artifact into the *rootless* podman
  store; `load-image-root` copies from there into the *rootful* one. They are separate stores,
  and `bootc install` runs as root, so it only ever sees the second. `generate-disk` still
  calls `load-image-root` itself — the split exists so the copy can be redone on its own,
  rather than sitting through a 30G disk install to refresh the root store.
  It skips when both stores already hold the same image ID; `--force` copies anyway.
- `boot-vm` requires `qemu-system-x86_64` + `edk2-ovmf`, or falls back to `docker.io/qemux/qemu-docker`.
- `.ovmf-vars.fd` (writable UEFI state) and `bootable.raw` are `.gitignore`d.
- `VM_RAM` and `VM_CPUS` are overrideable via `mise.toml [env]` or shell export.

### How `load-image` builds `krytis-input` (#2078)

`oci/krytis/image.bst`'s artifact is the fixed-up root filesystem, not an OCI layout
(`install-root: /layer`). `load-image` hands
`bst artifact checkout --tar - oci/krytis/image.bst` to `scripts/oci-load.sh load … -- <command>`,
which runs it piped into `scripts/oci-assemble.py` to write an OCI image layout into a
private `mktemp -d` directory
(about 6.8 GB, under whichever of `/var/tmp`, `$XDG_RUNTIME_DIR` and `$TMPDIR` has most
room; it checks first and fails with the space it needs). It then runs
`podman pull oci:<dir>` and moves `localhost/krytis-input:latest` only after all of that
succeeded. A failure anywhere leaves the previous image, the previous state file and no
temporary tag or directory.

`oci-load.sh` runs the checkout itself instead of reading a pipe, because a tar stream cut
off between members reads as a normal end of archive: `tarfile` raises nothing, and only
the checkout's exit status shows the artifact was incomplete. Inside the loader, `pipefail`
stops on that status before the tag moves. It also writes the new state to a `mktemp` file
before moving the tag, serializes loads into one tag on a per-tag lock in
`$XDG_RUNTIME_DIR` (shared by every worktree), and puts the tag back if the final rename
fails and the tag still holds its own image. It runs and hashes one private copy of the
assembler and of the version stamp, so the recorded hashes always match what produced the image. `mise run oci-assemble-test` covers each of those failures.

Two things this replaces `build-oci` for, and why each matters:

- **Metadata the CAS cannot store.** The BuildStream CAS keeps one mode bit per file, so
  the checkout has every file at 0644/0755, every directory at 0755, everything 0:0 and no
  xattrs. `image.bst`'s last command, `oci-metadata-dump` (element
  `oci/krytis/metadata-dump.bst`), runs inside the sandbox under fakecap and writes
  `/layer/.krytis-oci-metadata.jsonl`: the setuid bits, `/etc/shadow`'s 0400 and
  `newuidmap`'s `security.capability`. The assembler requires that file as the artifact's
  first member, re-applies it, drops it from the layer, and fails if any listed path is
  missing or has another type. The dump itself fails on device nodes, FIFOs, sockets and
  hardlinks, which the CAS cannot carry at all.
- **A reproducible image ID.** The config is written with `created` = 2011-11-11 11:11:11
  (BuildStream's fixed timestamp, which `build-oci` also used) and canonical JSON, so the
  same artifact and version stamp always give the same image ID. `podman import` would not: it stamps the
  current time into the config and podman 6.2.1 has no option to fix it.

`mise run oci-layer-diff <old> <new>` compares two images entry by entry (type, mode,
owner, size, mtime, link target, every xattr's bytes, content sha256), plus `getcap -r`
and the config. `mise run oci-assemble-test` covers the dump, the assembler and the
atomic load against fixture tars.

### Skipping the load when the artifact is unchanged

`load-image` records `<bst-full-key> <sha256 of scripts/oci-assemble.py> <podman-image-id>
<sha256 of include/image-version.yml>` in `.load-image-state` (gitignored) after every successful load. Before the checkout, it
recomputes `oci/krytis/image.bst`'s full cache key
(`bst show --deps none --format '%{full-key}'`) and skips the load if the key, the
assembler's hash and the stamp's hash match the recorded ones *and* `podman image inspect
localhost/krytis-input:latest` still resolves to the recorded image ID. The assembler's
hash is there because the BuildStream key no longer covers how the layer is assembled: a
change to `scripts/oci-assemble.py` alone must reload, and it is also in
`generate-image-version`'s `IMAGE_INPUTS` so it moves the image version. The ID check (not just tag presence)
is the safety net — it catches `podman rmi`, manual re-tagging, or a
different image loaded over that tag between runs. Pass the task's own
`--force` flag to bypass this check and always reload — `mise build --force`
forwards it through too (`build` calls `load-image` as a raw subprocess, and
`usage_force` propagates via the same env-var-inheritance mechanism as
`--container`/`--push`/`--pull`, verified in the "`usage_container` is
inherited by child processes" section below).

This is safe because BST's cache key is a pure function of an element's
sources and every build dependency's own key — `bst artifact checkout` for a
given key always extracts byte-identical tar content from CAS. A new image commit
moves the stamp and so reloads, even when the key is unchanged (#2065).

The task also declares `#MISE sources=[...]`/`outputs=[".load-image-state"]`,
so `mise load-image` (run directly, not through the `build` task's raw
`./mise/tasks/load-image` call — mise's own dependency-tree files-changed
check only applies when a task is invoked through `mise run`/`mise <task>`)
skips even the `bst show` cache-key check when no tracked source changed —
`stat()` calls only, no container startup. Two things worth knowing if you
touch this list:
- **`include/image-version.yml` is deliberately excluded.** It's rewritten
  unconditionally by `generate-image-version` on every build (mtime always
  bumps) even though its content is a pure function of git history (the last
  commit that changed the image inputs) — including
  it would make the freshness check never hit. `.git/HEAD` and
  `.git/refs/heads/**` are tracked instead: they're the actual signal (any
  commit, amend, or rebase updates one of them) without the churn.
- The source globs must cover every local BST source an element in
  `image.bst`'s dependency closure reads — `kind: local`/`kind: patch`
  entries only ever point into `elements/**`, `files/**`, or `patches/**` in
  this repo, so those three plus `project.conf` and `include/{aliases,variables}.yml`
  are a complete superset. `scripts/` is deliberately excluded — it's
  downstream tooling (fakecap manifest generation), not a build input.

**`--force` is two independent layers, and the task-level one alone is
often a no-op.** `mise`'s own `sources`/`outputs` freshness check runs
*before* the script is even invoked — if nothing tracked changed, mise
prints `sources up-to-date, skipping` and the script (and its
`#USAGE flag "--force"`) never runs, silently swallowing a bare
`mise run load-image --force`. To force past **both** the mise-level
freshness gate and the task's own bst-key/podman-ID check, use mise's
native `-f`/`--force` (positioned *before* the task name, since that's
`mise run`'s own flag) together with the task's `--force` (positioned
*after*, since that's forwarded to the task's usage parser):
`mise run --force load-image --force`. Verified live — a bare
`mise run load-image --force` printed `sources up-to-date, skipping` and
exited in <1s with no reload; `mise run --force load-image --force`
reached the real checkout-and-load path.

### `console=` karg ordering matters for interactive services

With multiple `console=` kernel arguments, all consoles receive output, but `/dev/console` (used for interactive input by services like `systemd-firstboot`) maps to the **last** one listed. To keep serial output for native QEMU debugging while making firstboot interactive on VGA/noVNC, put `console=ttyS0` first and `console=tty1` last:

```
--karg console=ttyS0 --karg console=tty1
```

Reversing the order (tty1 first, ttyS0 last) breaks interactive firstboot on the VGA display.

**No longer relevant to first-boot setup.** krytis's wizard
(`krytis-firstboot.service`) prompts on a dedicated VT — `TTYPath=/dev/tty5`, not
`/dev/console` — so `console=` ordering has no bearing on it, and the
`systemd.firstboot=no` karg that used to suppress the upstream unit is gone
(upstream's `systemd-firstboot.service` is neutralised instead). The rule above
still applies to any *other* service that reads `/dev/console` interactively. UKI
images also reject install-time `--karg` outright. See
docs/skills/bootc-vm.md § `systemd-firstboot` / `systemd-homed-firstboot` block
the boot once `/etc` is writable.

### `git push` fails with "gh: not found" after a `gh` version bump

`~/.gitconfig`'s `credential.https://github.com.helper` can hardcode an *absolute* path to
a specific mise-installed `gh` version (e.g. `.../gh/2.95.0/.../gh`). mise only keeps the
`latest` version on disk after an upgrade — the old version dir is pruned, so the
credential helper points at a binary that no longer exists, and any `git push`/`fetch`
over HTTPS fails with `gh: not found` (not an auth error, easy to misdiagnose as one).

**Recurred 2026-09-24** on the 2.100.0 → 2.101.0 bump, with a different error string —
`gh auth git-credential get: line 1: …/gh: No such file or directory`, then
`fatal: could not read Username for 'https://github.com'` — because git routes the
helper through a shell. Same cause, so match on the *path*, not the message:
`git config --global --get-regexp credential` and check the version dir still exists.

`gh auth setup-git` fixes it for exactly one upgrade cycle: it re-writes another
version-pinned absolute path, so the next bump breaks it again. Point the helper at
mise's version-stable shim instead (it is a symlink to `/usr/bin/mise`, which resolves
the current `gh` at call time):

```bash
for host in https://github.com https://gist.github.com; do
  git config --global --unset-all "credential.$host.helper"
  git config --global --add "credential.$host.helper" ""        # reset earlier helpers
  git config --global --add "credential.$host.helper" \
    "!$HOME/.local/share/mise/shims/gh auth git-credential"
done
```

The empty-string first value is what `gh auth setup-git` writes too — it clears any
helper configured earlier in the chain — so keep both lines per host, in that order.

This isn't a krytis-specific bug, but the project's `mise`-managed `gh` makes it
something any contributor pushing from this repo can hit after their next `mise` upgrade.

## Parallel builds on one machine share `localhost/krytis:latest`

Every build on a machine writes the same tag. `load-image` loads into
`localhost/krytis:latest`, and the gates that `mise run build` runs afterwards read that
tag, as do `load-image-root`, `generate-disk` and `boot-test` by default. Two worktrees
building at once on the same machine (two agent threads on melog, or an agent and the
human) therefore overwrite each other's image without any warning. The other image is left
untagged (`<none>`). Nothing fails, so a later `boot-test` or `switch-local` can quietly
test or deploy the other branch.

Seen on melog on 2026-12-05: #1910's `mise run build` passed every gate. Then a #1865 build
in another thread finished and re-tagged `latest`, and `latest` no longer had #1910's
`starlit-update` change. `.load-image-state` doesn't protect against this. Its image-ID
check only stops a *skipped* load from trusting a replaced image, and it can't stop a
replacement that happens after your load.

To keep your own image:

1. **Tag it as soon as `build` finishes,** with a tag of its own such as
   `podman tag localhost/krytis:latest localhost/krytis:gh<issue>`.
2. **Check that the tag points at your build.** The build log's first line is
   `==> Updated include/image-version.yml: <version> @ <sha>`. Compare that version with
   the image's own:
   `podman run --rm --entrypoint sh localhost/krytis:gh<issue> -c 'grep IMAGE_VERSION /usr/lib/os-release'`.
   Also grep the image for one line your change adds.
3. **Use the tag for every later step:** `mise run boot-test --image localhost/krytis:gh<issue>`,
   and `load-image-root --image localhost/krytis:gh<issue>`.
4. **If `latest` was already replaced,** find your image among the untagged ones by version
   and tag it:

   ```shell
   for id in $(podman images --filter dangling=true --format '{{.ID}}'); do
     echo "$id $(podman run --rm --entrypoint sh "$id" -c 'grep IMAGE_VERSION /usr/lib/os-release')"
   done
   ```
5. **When you're done, remove only your own tag:**
   `podman untag localhost/krytis:gh<issue> localhost/krytis:gh<issue>`, or
   `podman rmi localhost/krytis:gh<issue>`. Both remove just that name, and `rmi` deletes the
   image only when no other name points at it. **Never run `podman untag` with just the image.**
   `podman untag localhost/krytis:gh<issue>` reads its argument as the image, not as the tag to
   remove, and with no tag given it strips *every* name from that image (podman-untag(1)). On
   melog (2026-12-11, #1845), that removed `localhost/krytis:latest` along with `gh1845`,
   because no build had replaced `latest` since, so it still pointed at the same image.
   `podman events --filter type=image` showed both `untag` events in the same second.
   If that happens, tag the image ID back, but only while `latest` is still missing, so that
   you can't move the tag off a newer build that loaded in the meantime. Run it under the lock,
   so no build can load between the check and the tag:
   `mise run heavy-lock -- sh -c 'podman image exists localhost/krytis:latest || podman tag <id> localhost/krytis:latest'`.

The gates inside `mise run build` read `latest` again for each gate. A replacement at any
point from your `podman load` to your last gate can make one or more of them check the
other image, and nothing in the log shows it. Two ways to rule that out:

- **Serialise heavy jobs** so that no other build can load while yours runs. Under Axel, run
  every build under the machine-wide lock, with the tag inside the same locked command
  (`AXEL.md` § Builds and VM runs share the machine with other threads):
  `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh<issue>'`.
  The gates run inside `mise run build`, so the lock covers them all, and the tag names the
  image they checked. Later steps take the tag, which nothing else writes.
- **Re-run the gates against your own tag** whenever a build ran without the lock, or another
  build's `Successfully tagged localhost/krytis:latest` came anywhere between your load and
  your last gate. Nothing else writes your tag, so it can't change under you. The gates take
  it directly: `lint --tag` and `portal-routing-check --tag`, and `--image` on
  `umbriel-config-validate`, `cracklib-dict-check`, `dbus-activation-check`, `sigpolicy-check` and `swap-audit`.
  #1910's gates overlapped a #1865 build by about two minutes, and all six passed when
  re-run against `localhost/krytis:gh1910`.

## Building on melog: `mise run remote-build`

On the laptop (`adora`), build on the desktop (`melog`) instead:

```
git push -u origin <branch>      # melog builds from origin, not from this checkout
mise run remote-build --tag localhost/krytis:gh<issue>   # build + gates on melog, ship back, tag
mise run boot-test --image localhost/krytis:gh<issue>    # boot-test locally, with the laptop's FIDO2 key
```

`--tag` tags the loaded image by ID while the laptop's lock is still held, so another build
can't replace `latest` first. Don't wrap `remote-build` in `heavy-lock`: it refuses to build
under it, because two machines doing that to each other would deadlock
(`docs/skills/heavy-lock.md` § `remote-build` and the lock).
The build is shipped by a tag of its own, `localhost/krytis:rb-<sha12>-<laptop>-<pid>-<random>`, unique to the run, which melog sets
while its lock is still held. So a later build on melog can't replace it before the copy
(#1930). Here the loaded image is tagged `--image` (default `localhost/krytis:latest`) by ID,
and the `rb-` tag is dropped on both machines once the copy checks out.
`--build-only` leaves the image on melog at `localhost/krytis:latest`, with no `rb-` tag.
`--ship-only --image <tag>` copies an image that melog already has, for example to retry a
failed transfer. `--push` builds with `--push`.
`--ref <rev>` builds a commit other than `HEAD`.

**Configuration.** `KRYTIS_REMOTE_HOST` (the build host's Rex label or address) is required
and has no default: the build host is one operator's machine, so its name stays out of the
repo (#1689). Put it in the **parent directory's** `.mise.local.toml`, the directory that
holds both `krytis/` and `krytis.worktrees/`:

```toml
# ~/Projects/StarlitOS/.mise.local.toml
[env]
KRYTIS_REMOTE_HOST = "https://<rex-host>"   # Rex label or address
```

mise loads `.mise.local.toml` from every parent directory, so that one file reaches the
main checkout and every worktree. A `.mise.local.toml` inside `krytis/` doesn't reach the
worktrees, which are siblings of the checkout, not children of it. That's the trap that
made the `runner-vps` tasks unrunnable (`ci-runner.md` § The PAT never lives on the VPS).
Check the placement from a worktree: `mise config ls` lists
`…/StarlitOS/.mise.local.toml`, and `mise env | grep KRYTIS_REMOTE_HOST` shows the value
(verified 2026-11-19 and 2026-11-20). Unlike `RUNNER_VPS_HOST`, the task has **no fnox
fallback**. A tailnet name isn't a secret, and the parent-directory file already covers
every worktree, which is the gap fnox closed for the VPS. If the variable is unset or empty,
the task exits 1 before running `rex` or `git`, and prints the snippet above.

Each design choice exists for a reason:

- **Rex, not ssh.** `melog` refuses port 22, even on its tailnet address. Its Rex server
  sits behind its own tailnet node, `rex-melog`, on 443, so `rex -S <url>` reaches it with
  tailnet identity and nothing else to set up. The image comes back through
  `rex forward open <block>`. melog runs a one-shot `python3 -I` HTTP server on loopback
  that streams `podman save | zstd`, and the laptop runs `curl | zstd -d | podman load`.
  No host has `socat`, `nc` or `ncat` (checked 2026-11-19), so Python is the listener.
  `forward open` prints `http://localhost:<port>`, not `127.0.0.1`.
- **Boot-test stays local.** melog's `sudo` goes through `pam_u2f`
  (`/etc/pam.d/system-auth`), so `generate-disk` there would need a key touch at the desktop.
  Shipping the ~7 GB image back lets the laptop's key answer it, as in § Agents can run the
  sudo steps: use a pty. After the load the task checks the image ID: see the bullet
  below on how it's checked (#1705).
  Measured 2026-11-19: the 7 GB image took 176 s to copy, and the IDs matched.
- **A dedicated worktree on melog.** The build runs in
  `~/Projects/StarlitOS/krytis.worktrees/remote-build`, checked out detached at the SHA. The
  only command run against melog's own `krytis` checkout is `git fetch`, because that checkout
  may hold the user's own work. `git clean -fd` (no `-x`) keeps ignored state such as
  `.load-image-state` and `.venv`.
- **One build at a time, on both ends.** melog serialises on `/var/tmp/krytis-heavy.lock`,
  the lock `mise run heavy-lock` takes for local builds and VM runs (`AXEL.md` § Builds and
  VM runs share the machine with other threads). The laptop holds its own copy of the lock
  from the wait below through `podman load` and `--tag` (or, for `--ship-only`, a
  `heavy-lock` around the task already holds it). It also waits for jobs that
  didn't take the lock: a `pgrep` for `podman build --squash-all` and the heavy tasks
  listed in `AXEL.md`. The laptop does the same `pgrep` wait before `podman load` retags
  `localhost/krytis:latest`. QEMU counts only with `krytis` on its command line. Every krytis
  VM task names a krytis disk, socket or work dir, so long-lived VMs that aren't krytis jobs,
  such as materia's `bluefin-pilot-*` guests, can't stall the wait, or the shared lock held
  during it (#1920). The lock file is opened read-only, so one created by another user still
  queues the build instead of failing it. Both locked sections run as a child under
  `heavy_lock_run` (`scripts/heavy-lock-lib.sh`, the same code as `heavy-lock`; remote-build
  sends its text to melog), so stopping either side keeps its lock until the whole build or
  load has exited.
- **Disk preflights fail before the build, not after it.** melog needs 25 GB free under
  `$HOME`, and the laptop's rootless podman store needs `KRYTIS_REMOTE_LOCAL_FREE_GB`
  (default 12). The laptop check runs first, so a 20-minute remote build never ends in
  a load with nowhere to write. Reclaim space with `podman image prune -f`: each build
  leaves the previous `krytis:latest` dangling.
- **The build is visible and survives the laptop.** Each build gets a tab labelled
  `build <sha>` in melog's `krytis-build` Rex session, and its log goes to
  `~/.cache/krytis-remote-build/<sha>.log` there. A failed build's tab stays open. The
  local task polls in `rex wait --for 10m` slices and reads the result from
  `rex block call … process` (`.last_exit.exit_code`). `rex wait` exits with the child's
  status, so its exit code alone can't tell a timeout from a build that exited 1.
- **The copy retries, the build doesn't (#1689).** On 2026-11-19 a built and gated image
  was lost to a flaky network: `zstd` reported `Read error (39) : premature end` and
  `podman load` reported `unexpected EOF`, and the task exited 125. The copy now gets up to
  3 attempts. Each attempt starts its own server block and `forward open`, and tears both
  down whether it succeeded or not. The server can't be reused: after a dropped stream its
  `podman save | zstd` child is left blocked on a pipe nobody reads. Things that aren't obvious, all checked on 2026-11-20 by
  closing the forward mid-copy:
  - **curl doesn't notice the drop.** The server sends no `Content-Length`, so a closed
    connection is a normal EOF to curl. Only `zstd -d` (truncated frame) and `podman load`
    catch it, which is why the pipeline runs under `pipefail` and the attempt fails if any
    stage fails. `--speed-limit 1024 --speed-time 300` catches a tunnel that stays open but
    stops moving data, the `git push`-style hang. It's set loose on purpose: the measured
    runs don't show how long `podman save` takes to send its first bytes.
  - **The server checks the image, and reports its ID, before it binds (#1705).** It runs
    `podman image inspect` on `--image` and prints `serving <image> id <ID> on port <N>`.
    Otherwise it prints `remote-build-server: no image …` and exits, and the task stops
    after that one attempt: a retry can't make the image exist. Without this check
    `podman save` would fail on the host, but `zstd -c` would still emit a valid empty
    frame. The only local error would then be `podman load`'s "payload does not match any
    of the supported image formats". The server-reported ID is what the loaded image is
    checked against, for `--ship-only` too, which before had no ID check at all. After a
    build, the task also compares it with the ID the build logged. The served tag is the
    build's own `rb-` tag, so a mismatch now means someone retagged that by hand; the task
    stops rather than ship the wrong image. Before #1930 it served `localhost/krytis:latest`,
    and any later build on melog failed the copy this way. The server block's tail goes into a separate log and
    is printed whole after the local errors, so a long forward error can't push it out of
    view.
  - **Each attempt's server block gets a unique label** (`ship <sha> #<pid>.<n>`). A Ctrl-C
    that lands after `rex run` creates the block, but before the task stores the block's
    ID, is still cleaned up: teardown finds the block by its label. INT exits 130 and TERM
    exits 143.
  - **Close only your own forwards.** The forward's ID is its tunnel block's `block_id` in
    `rex forward ls --json`, and its `.connect` is `127.0.0.1:<server port>`. The task
    matches on that port. It reads the port as soon as the forward is up, because a
    successful server exits and its block can be gone by teardown. It closes the forward
    before it kills the `forward open` client. `rex forward close --orphaned` would close every orphan in the
    shared `krytis-build` session, including another run's.
  - **Closing the server block takes its `podman save | zstd` child with it.** After the
    mid-copy drop, only the next attempt's `podman save` was running on the host.
  - **`set -e` is off inside `ship_attempt`, because it's called from `if`.** Every step
    sets `rc` explicitly, and one unconditional `ship_teardown` runs before `return`. An
    early `return 1` would skip teardown, and the EXIT trap doesn't run between attempts.
  - After 3 failures the image is still on the host under its `rb-` tag. The task prints the
    retry: `mise run remote-build --ship-only --image localhost/krytis:rb-<…> --tag
    localhost/krytis:latest`, then `podman untag localhost/krytis:rb-<…> localhost/krytis:rb-<…>`
    on both machines. Name the tag twice: `podman untag <name>` alone removes every tag of
    the image, `latest` included. The first real run hit that on melog.

## File tasks

All tasks are **file tasks** — standalone executable scripts in `mise/tasks/`. Each file becomes a `mise <name>` command.

```
mise/tasks/
├── bst                      # mise bst [args...]
├── validate                 # mise validate
├── generate-image-version   # mise generate-image-version
├── load-image               # mise load-image
├── lint                     # mise lint
├── generate-disk            # mise generate-disk
├── boot-vm                  # mise boot-vm
├── kernel-update            # mise kernel-update
├── mise-update              # mise mise-update
└── upstream-sync            # mise upstream-sync
```

Subdirectory nesting uses `:` as separator: `mise/tasks/buildbarn/status` →
`mise buildbarn:status`, `mise/tasks/fido2/enroll-signing` → `mise fido2:enroll-signing`.

### Creating a new task

1. Create `mise/tasks/<name>` with a shebang and `#MISE`/`#USAGE` metadata header.
2. `chmod +x mise/tasks/<name>`.
3. `usage lint mise/tasks/<name>` — auto-generates `--help` and catches spec errors.
4. `mise <name> --help` to confirm.
5. Update this skill if the pattern is non-obvious.

Template:
```bash
#!/usr/bin/env bash
#MISE description="What this task does"
#MISE depends=["other-task"]             # optional prerequisite tasks
#USAGE arg "<name>" help="Required positional"
#USAGE arg "[name]" help="Optional positional"
#USAGE arg "<files>" var=#true help="Variadic (zero or more)"
#USAGE flag "--dry-run" help="Boolean flag"
#USAGE flag "--region <region>" default="us-east-1" help="Value flag"

set -euo pipefail
# Parsed values: $usage_<name> (hyphens → underscores); raw args still in $@
DRY_RUN="${usage_dry_run:-false}"
```

`#USAGE` lines are KDL, not shell: `\$` inside a `help="…"` string is an invalid
escape. mise then only *warns* ("invalid usage spec") and runs the task with no
parsed flags, so the first `${usage_<flag>}` under `set -u` fails as an unbound
variable. Write `$` bare, or leave it out.

**Running the script without mise ignores its flags.** mise parses `#USAGE` and sets
`usage_<flag>`; the script never reads `$@` for them. So `bash mise/tasks/<task> --flag`
silently drops `--flag` and runs the task's default path. A task whose default is the
expensive or destructive path is the dangerous case: for example, `bash mise/tasks/remote-build
--build-only` would start a real remote build and copy the image back. To run a task outside
mise, such as a fault-injected copy in a scratch directory, pass the flags as environment
variables instead:

```shell
usage_ship_only=true usage_image=docker.io/library/alpine:3.22 bash /tmp/remote-build-injected
```

A boolean flag is `true` when set. A value flag gets its value as given. An unset flag stays
unset, so `${usage_<flag>:-default}` in the script supplies its default. #1704 and #1706
verified their failure paths this way (`docs/plans/done/2026-11-20-harden-remote-build.md`).

### Calling other tasks

Use `#MISE depends=["other-task"]` to declare a prerequisite task (no args). mise runs it
before the script body.

Call `./mise/tasks/<name>` directly when a script needs to invoke another task inline —
as part of a pipeline, multiple times with different args, or alongside other work.
The env vars from `mise.toml` are already injected when running as a mise task.

```bash
# Prerequisite with no args — use depends
#MISE depends=["generate-image-version"]

# Multiple calls or pipeline — use direct script call
./mise/tasks/bst show --deps all stacks/base-system.bst
./mise/tasks/bst show --deps none --format '%{full-key}' oci/krytis/image.bst | cut -c1-12
```

Never use `mise <other-task>` from inside a task script when the caller has flags to forward —
it spawns a nested mise process, which re-parses flags from its own argv and ignores the
ambient `usage_*`. Eight tasks do nest `mise run` (`bootstrap` → `generate-image-version`,
`seal-uki` → `pull-keys`, `scx-loader-update` → `bst source track`, `oo7-prompter-test`,
`oo7-login-race-test`, `oo7-portal-test`, `noctalia-session-try` and `krytis-prompter-test`
→ `bst artifact checkout`; counted 2026-11-03 with `grep -nE '^\s*(if !?\s*)?mise run \S'
mise/tasks/*`, which also matches two `Usage:` docstrings); every one of them passes a
complete literal argument list and has nothing to forward, which is the only shape this is
safe in.
Verified concretely why (`build` → `load-image` was the test case):

- **Flag inheritance silently breaks.** `usage_*` env vars *do* propagate through a
  raw `./mise/tasks/<name>` subprocess call (confirmed: an outer task's
  `usage_force=true` reaches an inner raw-called script's `${usage_force}`
  with zero extra code — this is what makes the `CONTAINER`/`PUSH`/`PULL`/`FORCE`
  forwarding pattern below work at all). A **nested `mise run <name>`** call does
  **not** inherit them — mise re-parses the nested task's flags strictly from its
  own argv, ignoring any ambient `usage_*` in the environment. Switching a caller
  to nested `mise run load-image` without also explicitly re-passing every flag
  on that command line (`mise run load-image ${CONTAINER:-} ${PUSH:-} ${PULL:-} ${FORCE:-}`)
  would silently drop `--container`/`--push`/`--pull`/`--force` — no error, just
  wrong behavior (e.g. quietly falling back to native BST without `--container`).
- **Previously-inert `#MISE depends=[...]` would start firing.** `bst`'s own
  `#MISE depends=["generate-image-version"]` currently has **no effect** through
  `validate`/`load-image`/`build`'s raw call chains — mise only honors `depends`
  when it dispatches the task itself. This is why `./mise/tasks/load-image`,
  run standalone (the documented primary entry point) in a fresh worktree with
  no prior `generate-image-version` run, used to fail with `Could not find
  file at /src/include/image-version.yml`: depends never ran. **Fixed with a
  targeted patch, not nesting** — `load-image` now raw-calls
  `./mise/tasks/generate-image-version` itself, mirroring how `build` already
  did. The general pattern (raw calls never honor a callee's `depends`) is
  still true project-wide; nesting would fix it structurally but is a bigger,
  riskier change than patching the one entry point that actually needed it.
- **~200–250ms fixed overhead per nested call** (measured: `mise run
  generate-image-version` cold and warm both landed at ~245ms — trust check +
  env/tool resolution re-run from scratch for the child process).
- **Unlocks the `sources`/`outputs` freshness pre-check for the nested task**
  (verified: a `mise run` that nests `mise run load-image` correctly hit
  `sources up-to-date, skipping` in ~0.2s, identical to a top-level call) — this
  is the upside, and the reason to *consider* nesting despite the above.
- **Doesn't compose with the parent invocation's own mise flags.** `-j`,
  `--dry-run`, `--raw`, `--output` etc. passed to the outer `mise run` do not
  propagate to a nested `mise run` call unless re-passed explicitly — a
  `mise run --dry-run build` would still execute the nested `load-image` call
  for real.

Net: nesting is not a drop-in swap. It requires explicitly re-forwarding every
flag as literal args (turning the currently-inert-for-`load-image` positional
forwarding into load-bearing code) and accepting that dormant `depends` lists
wake up. Prefer the raw-call pattern unless a task genuinely needs another
task's `sources`/`outputs` freshness check or its `depends` graph honored.

**`build`'s own explicit `generate-image-version` call was later found redundant and dropped.**
Once `load-image` gained its own raw-call to `generate-image-version` (the fix described
above), `build`'s pre-existing explicit call became dead weight: `build` always calls
`load-image` immediately next with nothing in between, so `load-image`'s internal call
regenerates the exact same `include/image-version.yml` content a second time in the same
invocation. `mise/tasks/build` no longer calls `generate-image-version` directly — it relies
on `load-image` to do it, exactly as `load-image` relies on nothing else. This is safe
specifically *because* the two calls are back-to-back raw script calls with no git-state
change possible between them; it would not be safe to drop if anything between the two calls
could change `git log -1`/`git rev-parse HEAD`'s output.

### Supported `#MISE` metadata fields

| Field | Example |
|---|---|
| `description` | `"Build the OCI image"` |
| `alias` | `"b"` |
| `depends` | `["lint", "test"]` |
| `sources` | `["Cargo.toml", "src/**/*.rs"]` |
| `outputs` | `["target/debug/bin"]` |
| `env` | `{RUST_BACKTRACE = "1"}` |
| `dir` | `"{{cwd}}"` (default is `{{config_root}}`) |

## Working directory

Tasks run from `{{config_root}}` (the directory containing `mise.toml`) by default.
Use **relative paths** in task scripts — no need for `$MISE_PROJECT_ROOT`.

```bash
# Good — relative path, works because dir defaults to config_root
cat > include/image-version.yml <<EOF ...

# Avoid — $MISE_PROJECT_ROOT is not documented as stable
cat > "${MISE_PROJECT_ROOT}/include/image-version.yml" <<EOF ...
```

## Tool declarations

Tools managed by mise go in `mise.toml`. System tools (podman, git, qemu) are **not** managed here. Run `mise install` to install declared tools.

**Every tool is pinned to an exact version** (#24). `"latest"` is invisible to Renovate's `mise` manager — it extracts the literal string and has nothing to compare against — so an unpinned tool silently drops out of the update loop, which is the same trap `kind: tar` sources hit in `bst.md` § Element update path.

```toml
[tools]
usage = "6.11.0"       # not "latest"
python = "3.12.14"     # capped below 3.13 by a packageRule, see below
```

`python` is the one pin with a ceiling: `pyproject.toml`'s `requires-python` is `">=3.12"` and BST 2.5.x is validated against it, so the Renovate rule for it caps at `allowedVersions: "<3.13"` (#25). Crossing the minor boundary is a human decision, not a patch bump.

`pass-cli` has no entry in the mise registry, so its `[tools]` key names the backend outright: `"github:protonpass/pass-cli"`, not a `[tool_alias]` short name. Renovate's `mise` manager reads the backend from that key and then owns the pin like any other tool, lockfile refresh included. Renovate ignores `[tool_alias]`, so an aliased short name falls through to a `custom.regex` manager that never touches `mise.lock`. See [`renovate.md`](renovate.md) § The `mise` manager.

### `mise run` scrubs `PATH` down to declared tools — undeclared task deps fail silently

A task script that shells out to a binary not listed in `[tools]` only works by
accident, on a host that happens to have it on the system `PATH` outside mise.
`mise run <task>` computes the task's `PATH` from `mise.toml`'s `[tools]` plus
the base system `PATH` — it does **not** inherit ad hoc additions from the
invoking shell, and it discards them even when explicitly re-exported
(`export PATH="$extra:$PATH"; mise run <task>` still fails to see `$extra`).
A `mise install <tool>` that leaves the tool unregistered in `[tools]`
(mise's own warning: `installed but not currently active`) is invisible to
`mise run` for the same reason. Found via `mise/tasks/sbom` calling bare `jq`
(#41's `vuln-scan` pipeline) with no `[tools]` entry for it — worked on a box
with `jq` preinstalled, failed with `jq: command not found` on a clean mise
bootstrap. Fix is always the same: `mise use <tool>@<version>` to add it to
`[tools]` (then `mise run mise-lock`), not a workaround in the calling shell.

### `mise.lock`

Committed, and it must stay in step with `mise.toml`:

```bash
mise run mise-lock            # write/refresh it
mise run mise-lock --check    # fail if the *committed* lockfile is behind
```

Eight things worth knowing:

- **Don't count on mise leaving the lockfile alone, or on it creating one you'd commit.** `[settings] lockfile = true` makes mise maintain one, and on mise `2026.10.3` `mise install` also *creates* one where none exists. Checked 2026-10-09 in [kitten-lily/presence-bridge#9](https://github.com/kitten-lily/presence-bridge/pull/9): `mise trust`, `mise ls` and `mise exec` didn't create it. What an implicit file records depends on what that install resolved: all 7 platforms on a first install, none for a tool already installed. In that repo it also pinned `usage` to its old `aqua:` backend, which made mise warn on every command until `mise backends switch usage`. Write the committed file with `mise run mise-lock`.
- **The lockfile records a checksum, download URL, and API URL per platform.** That makes installs reproducible and lets them skip the release APIs, so CI does not need a `GITHUB_TOKEN` just to resolve tools. `mise lock --platform` only records the platforms you name; `linux-x64` is the default here because that is all krytis builds on.
- **Any mise command that resolves tools rewrites `mise.lock` in passing.** Change a pin and merely run `mise run <anything>` and the lockfile is already updated on disk — which means a `git status` can come back dirty from a command you thought was read-only, and a task that tries to detect drift by copying `mise.lock` before running `mise lock` always sees "no change". `--check` therefore diffs against **`HEAD`**: the working tree self-heals, the committed file does not. Not against the index either: plain `git diff -- mise.lock` passed once the refreshed lock was merely staged with the committed copy still stale (reproduced 2026-10-09 by committing a lock missing one `repository_ids` line, then staging `mise lock`'s refresh).
- **Renovate's native `mise` manager refreshes it automatically, reliably enough to auto-merge on.** Bumping a `[tools]` pin updates `mise.toml` and `mise.lock` in the same bot commit, and CI's `mise install --locked` (`checks.yml`, via `jdx/mise-action`) hard-fails — `"<tool>@<version> is not in the lockfile"`, exit 1 — on any drift between the two, so a bad refresh cannot silently merge. Zero failures across native-manager PRs since 2026-08; that's why (#25 superseded) mise deps now inherit the repo's default `automerge: true` for digest/patch/minor. That holds only for pins the native manager extracts. `pass-cli` used to sit behind a `[tool_alias]` and a `custom.regex` manager, whose lock refresh ran `mise lock protonpass/pass-cli` and became a silent no-op (exit 0, no change) from the 2.4.2 bump on; the 2.4.2, 2.5.0 and 2.5.1 (#1391) bumps all needed a manual `mise run mise-lock` push. Its key now names the `github:` backend, which puts it on the native path (see [`renovate.md`](renovate.md) § The `mise` manager).
- **Renaming a `[tools]` key leaves its old lock entry behind.** When `pass-cli = "2.5.0"` became `"github:protonpass/pass-cli" = "2.5.0"`, `mise run mise-lock` wrote a new `[[tools."github:protonpass/pass-cli"]]` block and kept `[[tools.pass-cli]]` beside it. Plain `mise lock` prunes stale *versions* of a tool it still knows ("Pruned 1 stale version entry … pass-cli@2.5.0" on #1391), not entries for a tool name that left `mise.toml`. Delete the orphaned block by hand, then rerun `mise run mise-lock` and confirm the file doesn't change.
- **The resolved checksum/URL depends on which `mise` binary writes the lock, not just the pinned version.** aqua-registry data ships inside the `mise` binary itself, and different `mise` releases can prefer a different build variant for the exact same tool version — e.g. `bat`/`usage`/`uv` flipped from `musl` to `gnu` artifacts between mise `2026.7.16` and `2026.9.0` with no dependency bump involved (#702, CI run 33605345953). A relock done on a stale local `mise` can be internally consistent and still fail `checks.yml`'s CI gate, which runs the mise every `jdx/mise-action` step pins. If `--check` fails in CI but passes locally, update local `mise` first (`mise self-update`, or a standalone binary from [github.com/jdx/mise/releases/latest](https://github.com/jdx/mise/releases/latest) if the system package blocks self-update) and relock again — don't assume the CI failure is wrong.
- **`checks.yml` runs `mise run mise-lock --check` on every PR** (`Check mise.lock is in sync` step) — a general drift gate, not Renovate-specific. Any PR, human or bot, that lands `mise.toml` without a matching `mise.lock` refresh fails CI.
- **A `lockfile_version` field was added upstream; an existing file silently stays on the old, unversioned format ("version 0") until someone migrates it deliberately.** Plain `mise lock` (what `mise run mise-lock` runs) only refreshes checksums/URLs for the currently locked versions — it does not add the field even when the installed `mise` binary supports it, specifically to avoid surprise drift on every ordinary relock. Migration is the explicit one-time `mise lock --upgrade --platform linux-x64`; krytis ran it in `da879e5` (2026-09-09) to reach `lockfile_version = 1` plus a per-tool `specifiers = [...]` array (the requested version strings, distinct from the resolved `version`). The bump to `2` then arrived inside Renovate's relock `75a6267` (2026-09-21) with no other field changes, and the bump to `3` was a manual `--upgrade` (2026-10-06). `mise/tasks/mise-lock` still invokes plain `mise lock` with no `--upgrade`, so each future revision needs the same deliberate migration. The upgrade can also surface previously-missing metadata mise now knows how to record, e.g. `provenance = "cosign"` appearing on an `aqua` tool's platform block that had none before, from re-resolving that entry — not a real config change. Verify a `--upgrade` relock the same way as any other: confirm every `version =` and checksum/URL is byte-identical, only the new fields are additions.
- **mise announces when the committed revision is too old for metadata it wants to record.** mise `2026.10.2` printed ``mise WARN forge repository IDs require lockfile revision 3; omitting them from revision 2. Run `mise lock --upgrade` to record them`` on every command until the file was migrated. Revision 3 adds `repository_ids = { repository = "<n>" }` to the platform block of each `packslip:` tool (`fnox`, `usage`) — the forge's numeric repository ID (`gh api repos/jdx/fnox --jq .id` → `1078762196`), next to the existing `signer = "sigstore-oidc:…"`. The migration diff was exactly those two lines plus the version bump; nothing else moved. Revision 3 needs a mise that reads it, so a developer on an older local `mise` should `mise self-update` first.
- **mise `2026.10.5` stops writing `repository_ids` again, still at revision 3.** Renovate's bump of the CI mise from `2026.10.3` to `2026.10.5` (#1166, 2026-10-10) failed `Check mise.lock is in sync` on exactly the two `repository_ids` lines going away, for `fnox` and `usage`. Checked in a clean environment: `2026.10.3` relocks with no diff, `2026.10.5` reproduces CI's diff byte for byte (blob `3d4b3fa`), and `2026.10.3` adds the lines back to a lock `2026.10.5` wrote. So once such a bump merges, `mise run mise-lock --check` fails on any machine whose local mise is older, the image's `/usr/bin/mise` included, until that mise is updated. Same in kitten-lily/presence-bridge#17.
- **Relocking with a specific mise needs it run by path, in a clean environment.** In a shell where mise is activated, `mise` is a shell function (`type mise`), so putting another binary first on `PATH` changes nothing. Download the release (`gh release download v<version> -R jdx/mise -p 'mise-v<version>-linux-x64.tar.gz'`) and run `env -i HOME=$HOME PATH=<dir>/mise/bin:/usr/bin:/bin GITHUB_TOKEN=$(gh auth token) <dir>/mise/bin/mise run mise-lock`. The token keeps the GitHub-backed lookups out of the anonymous rate limit.
- **mise `2026.10.23`–`2026.10.24` write `repository_ids` again, and Renovate's relock follows Renovate's own mise, not the CI pin.** Renovate's bump of the CI mise to `2026.10.23`, then `2026.10.24` (#1429, 2026-10-31), failed `Check mise.lock is in sync` on the two `repository_ids` lines coming *back* for `fnox` and `usage` — the reverse of the `2026.10.5` drop above. At the same time Renovate's own tool bumps (#1434 fnox, #1426 usage, #1430 oras) failed the same gate the other way: their bot-written `mise.lock` carried what Renovate's (newer) mise records — `repository_ids`, and `checksum_source = "mise-versions"` on `oras` — which the older pinned CI mise strips again. So whenever the CI mise pin lags Renovate's, *every* native-manager `[tools]` PR goes red on this gate, and the "reliable enough to auto-merge" claim above holds only while the two mises agree. Order of repair: land the CI mise bump first with its lock fixed, then rebase the tool PRs, and only hand-fix whichever still fail.
- **A red `--check` prints the exact fix, so a relock doesn't need mise at all.** The task dumps `git diff HEAD -- mise.lock` from the CI runner's mise. Apply those lines by hand to the PR branch and confirm with `git diff` that the `index <old>..<new>` blob hashes match the ones in the CI log; matching hashes mean the committed file is byte-identical to what CI's mise wrote, so the next run passes. Useful where the right mise version can't be run locally (an agent sandbox that won't execute a downloaded binary, say). Used for #1429, 2026-10-31.

## System-wide config: `/etc/mise/conf.d/*.toml`

mise reads a system-wide config tree at `MISE_SYSTEM_CONFIG_DIR` (default `/etc/mise`), same
shape as the user tree at `~/.config/mise/`: `config.toml` plus a `conf.d/*.toml` fragment
directory loaded alphabetically. It is the **lowest**-precedence layer — project and user
config both override it — so it's safe for image-wide defaults a user can freely shadow.
Confirmed against https://mise.jdx.dev/configuration.html; no local testing needed since
the doc explicitly diagrams `/etc/mise/conf.d/*.toml` as a first-class layer.

`config/mise-aliases.bst` ships `/etc/mise/conf.d/aliases.toml` with a curated
`[tool_alias]` block (`fish`, `micro`, `tealdeer`, …) so users get short names for
aqua/github/pipx-backed tools without needing the full backend path. Closes #153.

## The shipped `mise` is musl-static — it is the one binary that needs `/etc/resolv.conf`

`core/mise.bst` vendors upstream's **`linux-x64-musl`** prebuilt (`file /usr/bin/mise` →
`static-pie linked`). That choice is deliberate — it avoids glibc version skew across
image upgrades — but it has a consequence that only shows up as a networking bug:

**A static musl binary does not use glibc NSS.** It never loads `nss-resolve`, never
consults `/etc/nsswitch.conf`, and never talks to systemd-resolved over D-Bus. It parses
`/etc/resolv.conf` itself and speaks DNS on the wire.

Everything else on the image takes the other path. The image's hosts line is:

```
hosts:  mymachines resolve [!UNAVAIL=return] files myhostname dns
```

`resolve` (nss-resolve → systemd-resolved) comes first, and `[!UNAVAIL=return]` means the
`dns` module at the end is effectively dead code — glibc programs never fall through to it,
so **no glibc program on krytis ever reads `/etc/resolv.conf`**.

Net effect: `/etc/resolv.conf` can be missing, empty, or stale and the system looks
completely healthy — browser, `curl`, `git`, `getent`, `ping` all resolve fine — while
`mise` alone fails:

```
mise ERROR client error (Connect)
mise ERROR dns error
mise ERROR failed to lookup address information: Try again
```

(`EAI_AGAIN` out of musl's resolver, after a ~10 s retry stall.)

### Diagnosis

```bash
ls -l /etc/resolv.conf                    # expect: symlink → ../run/systemd/resolve/stub-resolv.conf
getent ahostsv4 mise-versions.jdx.dev     # glibc/NSS path — succeeds even when resolv.conf is broken
resolvectl status | head                  # resolv.conf mode: stub
```

If `getent` works and `mise` does not, it is `/etc/resolv.conf`, not the network.

### Fix

```bash
sudo ln -sfn ../run/systemd/resolve/stub-resolv.conf /etc/resolv.conf
```

Relative target, matching the tmpfiles rule exactly. Takes effect immediately — no restart.

### Why it can be missing in the first place

The image ships **no** `/etc/resolv.conf` (verified with `podman unshare podman image mount
localhost/krytis:latest` — the path does not exist in the layer). The symlink is created at
every boot by `systemd-tmpfiles --boot --create` from systemd's own
`/usr/lib/tmpfiles.d/systemd-resolve.conf`:

```
L! /etc/resolv.conf - - - - ../run/systemd/resolve/stub-resolv.conf
```

`L` creates the symlink only when the path does not already exist — it will **not** replace
a regular file someone (a VPN client, `resolvconf`, a manual edit) dropped there. And since
`/etc` is a writable per-deployment overlay in a bootc image, such a file survives every
upgrade. So there are two distinct failure shapes:

- **Path absent** → tmpfiles should have recreated it at boot. It didn't, so check
  `systemctl status systemd-tmpfiles-setup.service` and whether something removes it
  post-boot.
- **Path present but a stale regular file** → tmpfiles will never fix it; the `L` rule is a
  no-op against an existing path. Delete it and let the next boot recreate the symlink, or
  apply the `ln -sfn` above.

### Reproducing without breaking your machine

```bash
unshare -rm sh -c 'mount --bind /dev/null /etc/resolv.conf; mise ls-remote node'
# → mise ERROR dns error … while getent in the same namespace still resolves

printf 'nameserver 127.0.0.53\n' > /tmp/rc
unshare -rm sh -c 'mount --bind /tmp/rc /etc/resolv.conf; mise ls-remote node'
# → node versions print normally
```

### The general rule — and the full static inventory

This applies to **every** statically linked binary in the image, not just mise. When one
tool reports DNS failure and nothing else does, check whether it is static before looking
at the network at all.

Regenerate the inventory against a built image:

```bash
podman unshare sh -c '
m=$(podman image mount localhost/krytis:latest)
find "$m/usr/bin" "$m/usr/sbin" "$m/usr/libexec" -maxdepth 3 -type f -perm -u+x -print0 \
  | xargs -0 file -N | grep -E "ELF .*(statically linked|static-pie)" | sed "s|^$m/||"
podman image unmount localhost/krytis:latest >/dev/null'
```

As of `25.08.202608091250` that is six binaries, only two of which do DNS:

| Binary | Toolchain | Resolver | DNS-exposed? |
|---|---|---|---|
| `mise` | musl static-pie | musl `getaddrinfo` | **yes** |
| `pangolin` | Go 1.25.0, `CGO_ENABLED=0` | pure-Go resolver | **yes** |
| `gum` | Go 1.25.1, `CGO_ENABLED=0` | pure-Go (unused) | no networking |
| `catatonit` | static C | — | no |
| `ldconfig` | glibc, static-pie by design | — | no |
| `sln` | glibc, static-pie by design | — | no |

Note the second row: **switching mise to upstream's glibc build would not close this
class of bug.** Go binaries built `CGO_ENABLED=0` use the pure-Go resolver, which reads
`/etc/resolv.conf` for exactly the same reason musl does, and there is no "gnu variant" of
a Go release to switch to. `/etc/resolv.conf` has to be correct regardless.

### Probing the Go side: `pangolin`

Go's resolver **prints the nameserver it queried** in the error, which makes it a better
diagnostic than mise's opaque `dns error`. `pangolin login <hostname>` reaches the network
before it needs any credentials, so it works as a probe with no account. Sandbox `HOME` so
it cannot touch real config:

```bash
H=$(mktemp -d)
HOME=$H XDG_CONFIG_HOME=$H/.config XDG_DATA_HOME=$H/.local/share \
  timeout 20 pangolin login example.com </dev/null
```

Read the nameserver in the output, not the failure itself — the command always fails
(example.com is not a Pangolin server), the question is *how far it got*:

| Output | Meaning |
|---|---|
| `failed to unmarshal response: invalid character '<'` | **healthy** — DNS, TCP and TLS all succeeded; it got HTML back |
| `lookup … on 127.0.0.53:53: no such host` | healthy resolver, hostname genuinely does not exist (expected for a `.invalid` probe) |
| `lookup … on [::1]:53: … connection refused` | **broken** — `/etc/resolv.conf` is missing or unreadable, so Go fell back to localhost and nothing is listening |

That last row is the same underlying fault as mise's `dns error`, just legible. The
`[::1]`/`127.0.0.1` fallback is what both resolvers do with no usable nameserver;
systemd-resolved binds `127.0.0.53` and `127.0.0.54`, never plain localhost.

### If it goes missing again: naming the deleter

Confirmed on real hardware: **`systemd-tmpfiles` does recreate the symlink.** After
`sudo rm /etc/resolv.conf`, this brings it straight back:

```bash
sudo systemd-tmpfiles --boot --create /usr/lib/tmpfiles.d/systemd-resolve.conf
```

So the boot-time path is healthy, and a machine found *without* `/etc/resolv.conf` had it
deleted **after** boot. That narrows the hunt to a running process.

**`pangolin` is not the culprit — do not re-run this investigation.** It looks like the
obvious suspect: it is a tunnel client, it embeds `github.com/fosrl/olm@v1.8.2/dns/`, it
has a `reset-dns` subcommand ("Force-clear stale DNS overrides"), and `strings` on the
binary shows `FileDNSConfigurator.backupResolvConf`, `writeResolvConf`, `RestoreDNS`,
`CleanupStaleResolvconfDNS` and the literal
`# Original file backed up to /etc/resolv.conf.olm.backup`. Reading the module source
clears it:

- No `os.Remove` anywhere in `dns/` targets `/etc/resolv.conf`. The three in
  `platform/file.go` (lines 78, 102, 239) remove `resolvConfBackupPath`
  (`/etc/resolv.conf.olm.backup`); the four in `platform/network_manager.go` remove NM's
  own conf.d drop-in. Restore is `copyFile(backup, resolvConfPath)` — a write, never an
  unlink.
- On krytis `DetectDNSManager` returns `SystemdResolvedManager` (the stub file names
  systemd-resolved, and resolved is running), selecting the D-Bus/`resolvectl`
  configurator. `FileDNSConfigurator` is never constructed, so the file is not touched.

Worth knowing anyway: `FileDNSConfigurator` uses `os.WriteFile(resolvConfPath, …)`, which
**follows the symlink**. On a distro where that configurator *is* selected, it would
overwrite `/run/systemd/resolve/stub-resolv.conf` rather than replace `/etc/resolv.conf`.
That is a `/run` tmpfs file, so a reboot clears it. Not our failure mode, but the reason
to check *which* configurator is active before blaming a tunnel client.

Since the cause is still unidentified, arm a trap rather than guess — `auditd` is active
and enabled in the image:

```bash
sudo auditctl -w /etc/resolv.conf -p wa -k resolvconf-watch   # until reboot
sudo ausearch -k resolvconf-watch -i                          # after it recurs
```

Persist it across reboots by dropping the same rule in `/etc/audit/rules.d/`. `ausearch -i`
resolves the syscall and names the executable, which is the one thing source-reading
cannot give you.

Related: [`bst.md`](bst.md) § resolv.conf and /etc/hosts Are Already Covered — No
network.bst Needed.

## User-overrideable environment defaults

Use `[env]` with `{ default = "..." }` in `mise.toml`. Mise applies the fallback only when the variable is **unset or empty** in the calling environment; existing non-empty values are preserved.

```toml
[env]
BST2_IMAGE = { default = "registry.gitlab.com/.../bst2:pinned-sha" }
BST_MEMORY_LIMIT = { default = "16g" }
```

Override from the shell before calling mise:
```bash
BST_MEMORY_LIMIT=8g mise bst build stacks/base-system.bst
```

In a mise-activated shell `hook-env` already injects these defaults, so overriding requires a clean environment (e.g. `env -u BST_MEMORY_LIMIT mise bst ...`) or a parent mise config file that sets the variable first.

Truly optional flags with no meaningful default (e.g. `BST_FLAGS`, `BST_FLAGS_OVERRIDE`) stay as shell expansion in the script: `${BST_FLAGS:-}`.

## The `bst` task

Wraps the pinned `bst2` container image. Override points:

| Variable | Source | Effect |
|---|---|---|
| `BST2_IMAGE` | `mise.toml [env]` default | The bst2 container image |
| `BST_MEMORY_LIMIT` | `mise.toml [env]` default | Container memory cap |
| `BST_FLAGS` | Shell only | Appended to default flags |
| `BST_FLAGS_OVERRIDE` | Shell only | Replaces all flags |
| `BST_CONTAINER` | `.mise.local.toml [env]` (per-developer) | `true` defaults every `bst`/`validate`/`load-image`/`sbom` call to `--container` |

Default flags applied: `-o x86_64_v3 true --no-interactive`

```bash
mise bst build stacks/base-system.bst
BST_FLAGS="--config /src/buildstream-ci.conf" mise bst build stacks/base-system.bst
```

### `--push`/`--pull` — opt-in bow Buildbarn cache

`bst`, `validate`, `load-image`, and `build` all accept `--push` and `--pull` (mutually
exclusive). Neither flag → the junctions' own caches only (freedesktop-sdk's and
gnome-build-meta's, from *their* `project.conf`s), and so no remote cache at all for
krytis's own elements: krytis's `project.conf` declares none since #942/#954, and bow
is never declared there either — see `docs/skills/bst.md` § Remote cache declarations
in `project.conf` are project-scoped and `docs/skills/ci-runner.md`. With
one of the flags, the task resolves a bow JWT (`BUILDBARN_PUSH_TOKEN`/`BUILDBARN_PULL_TOKEN`
env var first, else `fnox get` — see `fnox.toml`'s `BUILDBARN_PUSH_TOKEN`/`BUILDBARN_PULL_TOKEN`
entries, sourced from the Krytis vault's "Buildbarn" item), writes a temp
`buildstream.conf` wiring `https://bst-cache.werewolf-stonecat.ts.net:7981`/`:7982` (index/storage,
`quadlet/buildbarn/certs/bow-server.crt` for TLS), and passes it via `bst --config`,
layered over `~/.config/buildstream.conf` (read, never written; § BST CAS quota) on the
host, and never mounting a persistent secret into the ephemeral `--container` build.
`--push` also serves reads (a push-capable connection satisfies pulls too), so prefer
it when you have push access; `--pull` is the read-only fallback.

bow is reachable **only over the tailnet**: the cache is a Tailscale Service
(`svc:bst-cache`, materia issue #163), so the machine running bst must be a tailnet node
with MagicDNS, or `bst-cache.werewolf-stonecat.ts.net` does not resolve. krytis-runner is
joined by materia (host-side MagicDNS via systemd-resolved); a workstation needs the
Tailscale client logged in to the same tailnet. A hosted runner (`publish.yml` on
Blacksmith) joins per job with `tailscale/github-action` through workload identity
federation: an ephemeral `tag:ci` node, no stored Tailscale secret, client ID and audience
in the `TS_OAUTH_CLIENT_ID`/`TS_AUDIENCE` repo variables, and a credential that accepts
only `repo:starlit-os/krytis:environment:publish`. **A job that names a GitHub environment
sends `repo:<owner>/<repo>:environment:<name>` as its OIDC subject instead of the
`ref:refs/heads/…` form**, so adding `environment:` to a job breaks every OIDC trust that
matches on the ref. #2053's first publish failed at "Join tailnet" with `token exchange
failed with status 403` for exactly this reason (2026-12-12). Work out a job's subject from
its YAML: `environment: <name>` gives the environment form, otherwise the ref form. The
repository uses GitHub's default subject template;
`gh api repos/starlit-os/krytis/actions/oidc/customization/sub` shows that template, not
the claim a particular job receives. Any new hosted-runner job that pulls from
bow needs the same "Join tailnet" step before its first cache use. The old public name
`bst-cache.ririi.dev` no longer serves the cache.

**An unreachable bow fails the task; BuildStream alone would only warn (#1113).** When a
remote can't be initialised, bst logs `WARNING Failed to initialize remote
https://bst-cache.werewolf-stonecat.ts.net:7982: UNAVAILABLE …` and carries on without it. Every artifact
missing locally is then built from source, toolchain included. That happened on
2026-10-06: bow was briefly down when a `build --pull` started, and nothing failed until
someone saw `bootstrap/build/gcc-stage2.bst` compiling. So with either flag, the task
first runs `scripts/bow-artifact-check.py --probe` with the resolved token:

- one Remote Asset `FetchBlob` on the index (`NOT_FOUND` is a healthy answer) and one
  empty `FindMissingBlobs` on storage run concurrently with 20 s deadlines (#2101).
  Both must pass. Check the index result first so a double failure keeps the same
  endpoint and retry decision. Each attempt creates fresh channels to avoid
  inheriting reconnect backoff;
- `UNAVAILABLE`/`DEADLINE_EXCEEDED` get up to 4 attempts, 15 s apart; any other error, such as
  `UNAUTHENTICATED` for a bad token, fails at once;
- the probe runs where bst will run: `uv run` natively, the bst2 image under
  `--container`.

If it fails, the task exits before bst starts and says to retry or drop the flag. It can't
see bow dropping in the seconds between the probe and bst's own remote initialisation.

```bash
mise bst --container --pull show --deps all stacks/base-system.bst
mise validate --container --push
mise build --container --pull
```

**Cleanup is trap-based, not `exec`-based.** Unlike the plain `--container` path (which
`exec`s straight into `podman run`/`uv run bst` for clean signal passthrough), the
`--push`/`--pull` path deliberately avoids `exec` for the final invocation — `exec`
replaces the process image, which would skip the `trap ... EXIT` cleanup of the temp
token/config files entirely. The trap captures `$?` as its first statement and
explicitly re-`exit`s with it; a naive `trap 'rm -f ...' EXIT` would silently overwrite
the real exit code with whatever the cleanup commands' own last exit status happens to
be (bash trap gotcha — a `[ -n "$VAR" ] && rm -f "$VAR"` that no-ops because `$VAR` is
empty exits 1, and that 1 becomes the script's reported exit code unless captured and
re-asserted explicitly).

## Bootstrap packages (`mise bootstrap`)

System packages required for builds and source tracking live in `[bootstrap.packages]` in `mise.toml`. This makes them available for both local dev setup and CI:

```toml
[bootstrap.packages]
"apt:bubblewrap" = "latest"
"apt:lzip" = "latest"
"apt:xz-utils" = "latest"
"apt:bzip2" = "latest"
"apt:gzip" = "latest"
"apt:patch" = "latest"
```

Run locally:

```bash
mise settings experimental=true   # required once before first invocation
mise bootstrap                     # installs packages and tools, then runs the bootstrap task
```

**How the bootstrap task fits in:** `mise bootstrap` (the built-in) runs `[bootstrap.packages]` → installs tools → then calls the `bootstrap` task as a post-hook. The task does two things: sets `experimental=true` for subsequent mise invocations, and regenerates `include/image-version.yml` (gitignored, so a fresh clone has none). **Never call `mise bootstrap` from inside the `bootstrap` task** — the built-in calls the task, so calling the built-in from the task creates infinite recursion (issue #87).

### Package manager support

`[bootstrap.packages]` supports both `apt:` (Debian/Ubuntu) and `dnf:` (Fedora) prefixes — mise selects the right one for the current system. Note that Fedora package names differ from apt: `apt:xz-utils` → `dnf:xz`.

On image-based systems (running Krytis), these packages are baked into `stacks/dev-tools.bst` so `mise run bootstrap` is not needed — use `mise bst --container` if the native sandbox still fails.

In CI with `jdx/mise-action`, **any job that calls `mise run` (or `mise bootstrap`) needs `experimental: true`** when the project `mise.toml` uses any experimental feature — including `[bootstrap.packages]` *and* `[deps.uv] auto = true`. Omitting it causes:

```
mise ERROR  deps is experimental. Enable it with `mise settings experimental=true`
```

Add to every job that invokes mise tasks:

```yaml
env:                                  # workflow level
  MISE_TASK_RUN_AUTO_INSTALL: "false"
...
- uses: jdx/mise-action@... # v5.4.0
  with:
    experimental: true
    install_args: python uv           # only the [tools] this job runs
- run: mise bootstrap --yes --update --only packages,task
```

`install_args`, the `MISE_TASK_RUN_AUTO_INSTALL` switch and `--only packages,task` belong
together: without the switch or the `--only`, mise installs every `[tools]` entry anyway. See
[`ci-runner.md`](ci-runner.md) § CI installs only the mise tools a job runs.

### In CI, always pass `--update`

**`mise bootstrap` does not refresh package-manager metadata on its own.** The apt
backend goes straight to `sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y --
<pkgs>`, so the candidate versions come from whatever package lists the runner image was
baked with. When the archive publishes a security update and drops the superseded `.deb`
from the pool, that stale index points at a file that no longer exists and every job
dies at *Install system dependencies*:

```
Err:2 http://us.archive.ubuntu.com/ubuntu noble-security/main amd64 bubblewrap amd64 0.9.0-1ubuntu0.2
  404  Not Found
E: Failed to fetch .../bubblewrap_0.9.0-1ubuntu0.2_amd64.deb  404  Not Found
```

That is issue #900: Ubuntu published `bubblewrap 0.9.0-1ubuntu0.3` on 2026-09-17 and
both publish runs the following morning failed, 25–34 s in, before any build work
started. Nothing in the repo changed — the runner image simply aged past the archive.

`--update` ("Refresh package manager metadata and update configured repos") runs
`apt-get update` first (`apk: --update-cache`, `dnf` metadata refresh). Every
`mise bootstrap` call in `.github/workflows/` carries it. (`vuln-diff.yml`'s old *Re-sync
dependencies for base commit* step was the one exception, a second bootstrap in the same
job. Since #1157 each scan is its own job with one bootstrap.)

Self-hosted runners are not affected — `Containerfile.runner` runs
`apt-get update && apt-get install` at image build time, and `mise bootstrap` finds the
packages already present. This failure mode is specific to hosted (Blacksmith/GitHub)
images, which are rebuilt on their own cadence.

To reproduce the stale-index class of failure locally without waiting for an archive
rotation, pin `/etc/apt/sources.list.d/ubuntu.sources` at a
`https://snapshot.ubuntu.com/ubuntu/<YYYYMMDD>T000000Z` URI, `apt-get update`, then
repoint the file at the live archive *without* updating again. `mise bootstrap --yes`
then fails on the stale candidates; `mise bootstrap --yes --update` installs the current
versions.

## `jdx/mise-action` and `mise_toml`

Without the `mise_toml:` input the action reads the project's `mise.toml` directly — this is the preferred mode. Only use `mise_toml:` when you genuinely need to override config for a specific job.

**When `mise_toml:` is set, it completely overwrites the project's `mise.toml`.** Any tools or settings in the project file are invisible to that job unless also listed in the inline block. This is why bootstrap packages belong in the project's `mise.toml` rather than being duplicated per-workflow.

**Always pass `version:`.** Without it the action installs mise only when the runner has none — on a persistent runner it keeps whatever version is already there, forever, and reports success either way. Every step in this repo pins it; [`ci-runner.md`](ci-runner.md) § Pin the mise version, not just the action has the CI failure that caused and the Renovate wiring that moves all 31 pins together.

## Propagating flags through tasks that call other tasks

When a task (e.g. `validate`) calls another task script directly (`./mise/tasks/bst`), mise does not parse the child's `#USAGE` annotations — it just runs the script. Flags must be forwarded explicitly as positional args.

**Pattern — caller:**
```bash
#USAGE flag "--container" help="Use the bst2 podman container instead of native BST"
CONTAINER=${usage_container:+--container}
./mise/tasks/bst ${CONTAINER:-} show --deps all stacks/base-system.bst
```

**Pattern — callee (`mise/tasks/bst`):**
```bash
#USAGE flag "--container" help="..."
CONTAINER="${usage_container:-false}"
# Consume --container if passed as a literal first arg from a parent task.
# Do NOT guard on "$CONTAINER" != "true" — see the env-inheritance note below.
if [ "${1:-}" = "--container" ]; then
    CONTAINER=true
    shift
fi
```

The unquoted `${CONTAINER:-}` in the caller expands to nothing when empty, so no spurious empty-string arg is passed.

### `BST_CONTAINER` env var as a workstation-wide default

Systems without native BST host deps (`patch`, `lzip`, `bubblewrap`, etc.) need `--container` on every invocation. Rather than typing the flag every time, a developer can set it once in `.mise.local.toml` (gitignored):

```toml
[env]
BST_CONTAINER = "true"
```

Unlike `BST2_IMAGE`/`BST_MEMORY_LIMIT`, this is **not** declared in the project `mise.toml [env]` block — it's purely a per-developer override with no meaningful project-wide default (same category as `BST_FLAGS`). Each of `bst`, `validate`, `load-image`, and `sbom` checks it independently, after the explicit `--container` flag computation, so a literal flag always takes precedence:

```bash
CONTAINER=${usage_container:+--container}
if [ -z "$CONTAINER" ] && [ "${BST_CONTAINER:-false}" = "true" ]; then
    CONTAINER=--container
fi
```

Each task re-checks `BST_CONTAINER` rather than relying purely on env-var inheritance through the `validate`/`load-image` → `bst` call chain, so the fallback is self-documenting at every layer and doesn't depend on assumptions about which env vars mise exports to child processes.

## `usage_container` is inherited by child processes

When mise runs a task it sets `usage_*` env vars for that task's parsed flags. These vars are **inherited by every child process** the task spawns — including direct script invocations like `./mise/tasks/bst`.

This means when `validate --container` calls `./mise/tasks/bst --container show ...`, the bst script sees **both** `usage_container=true` (inherited) **and** `--container` as `$1`. If the shift is guarded by `[ "$CONTAINER" != "true" ]`, the guard fires false and the shift is skipped — `--container` stays in `$@` and is passed through to BST, which rejects it with "No such option".

**Fix:** always shift unconditionally when `$1 = "--container"`. Mise already strips the flag from `$@` for the direct-call case (`mise bst --container`), so a double-shift cannot happen.

## A `usage_*` fallback chain silently clobbers an inherited env var

The argc-fallback idiom `VAR="${CLI_VAR:-${usage_var:-}}"` is correct only for
values that arrive as flags. If the same name is also an **env-var interface**,
the chain assigns `""` when no flag was passed and the task then re-exports that
empty value to its own children — destroying the inherited value.

This bit `mise run luks-install-test` in #843: it set `LUKS_PASSPHRASE` in
`iso-e2e-test`'s environment, `iso-e2e-test` resolved
`LUKS_PASSPHRASE="${CLI_LUKS_PASSPHRASE:-${usage_luks_passphrase:-}}"` → `""`
(the parent's var is `usage_passphrase`, a different name, so the `usage_*`
fallback never matched), and then exported that empty string to
`scripts/iso-install-fisherman.sh`. The recipe got
`"encryption": {"type": "none"}`, fisherman installed an unencrypted root and
exited 0, and the gate failed several minutes later at "partition 2 is not a
LUKS container" — pointing at the installer instead of the harness.

**Fix, both halves:** put the env var last in the chain so an inherited value
survives, *and* have the caller pass the flag explicitly.

```bash
# callee
LUKS_PASSPHRASE="${CLI_LUKS_PASSPHRASE:-${usage_luks_passphrase:-${LUKS_PASSPHRASE:-}}}"
# caller
LUKS_PASSPHRASE="${PASSPHRASE}" ./mise/tasks/iso-e2e-test --luks-passphrase "${PASSPHRASE}" …
```

**Smell to grep for:** a task that both re-exports a variable to a child process
and resolves it through a `usage_*` chain. Any env-var interface documented in a
script header (`LUKS_PASSPHRASE`, `PAYLOAD_REF`, `OVMF_VARS_SECURE`) needs the
three-level chain, not the two-level one.

## An inherited `usage_*` makes the child think a flag was passed

The mirror image of the section above. Where that one loses a value, this one
**invents** one: the parent's `usage_*` vars reach the child unchanged, so a
child whose argc-fallback is `CLI_X:-${usage_x:-}` behaves as if `--x` had been
typed on its own command line — even though the caller deliberately did not
forward it.

`mise run iso-install-test --secure --expect-fail` was unrunnable for exactly
this reason. `iso-install-test` runs the install through
`iso-e2e-test --install-only` and keeps the verdict for `boot-test`, so it
passes neither `--secure` nor `--expect-fail` down. But `usage_expect_fail=true`
was in the environment, `iso-e2e-test` read it, and the run died in 0.2 s on
that task's own sanity guard:

```
ERROR: --expect-fail is incompatible with --install-only — this mode produces no boot verdict to invert
```

The guard is right; the input was fabricated by inheritance. Nothing had booted,
so the failure looks like a bad invocation rather than a harness bug — which is
why the T3 negative gate sat documented-but-never-green in
`docs/design/secure-boot-testing.md`.

**Fix:** strip the ambient copies at the call site, and pass everything the
child needs explicitly.

```bash
env -u usage_secure -u usage_expect_fail \
    "${REPO_ROOT}/mise/tasks/iso-e2e-test" --iso "${ISO}" --install-only
```

**Smell to grep for:** a task that spawns another task **sharing a flag name**
with it. Same name + boolean semantics = the child cannot tell "inherited" from
"asked for", because there is no `--no-x` to override with. `iso-install-test`,
`luks-install-test`, `boot-test` and `iso-e2e-test` all share `--iso`,
`--secure`, `--expect-fail` and `--payload-ref` in some combination; value flags
survive because the caller passes them explicitly and CLI wins, booleans do not.

## New worktrees require `mise trust`

`mise` treats each new worktree directory as untrusted. Any `mise run` command fails immediately with:

```
mise ERROR Config files in .../mise.toml are not trusted. Trust them with `mise trust`.
```

**Fix:** run `mise trust` once in the worktree root before any `mise run` invocation.

The same applies to every **gitignored** artifact a gate depends on: a worktree
starts without them even though the primary checkout has had them for months.
The secure-boot gates need two, and neither is obtainable from the branch:

```bash
cp -a "$(git worktree list | head -1 | awk '{print $1}')/files/boot-keys/." files/boot-keys/   # .gitignore:39 — normally `mise run pull-keys` (needs fnox)
mise run generate-ovmf-vars                             # .gitignore:19 — rebuilds .ovmf-vars-secure.fd, ~2 s
```

Resolve the primary checkout with `git worktree list | head -1` (its first row is always
the main worktree) rather than counting `../`: an issue-backed worktree sits two levels
under the base (`<base>/<cc-type>/gh<n>-<slug>`), so a hardcoded `../../krytis/…` lands
inside `krytis.worktrees/` and silently copies nothing.

Copy the keys rather than re-pulling them when the primary checkout already has
them: `pull-keys` needs an unlocked Proton Pass, and `generate-ovmf-vars` is
cheap and self-verifying — it ends by comparing its db against
`localhost/krytis:sealed`'s own `db.auth` and prints both sizes (8891 bytes when
they agree). A varstore copied from another checkout gets no such check.

## Pushing the image to ghcr.io

`mise push` tags `localhost/krytis:latest` (produced by `mise lint`) to `ghcr.io/starlit-os/krytis:<version>` and `:latest`, then pushes both. Run `mise build` first.

```bash
mise push                                       # push to default registry
mise push --registry ghcr.io/my-fork/krytis    # override target
```

### GitHub token auth for podman login

`GITHUB_TOKEN` is the canonical source — mise injects it automatically via `hook-env` when OAuth is configured (see [mise.jdx.dev/dev-tools/github-tokens.html](https://mise.jdx.dev/dev-tools/github-tokens.html)), and CI (GitHub Actions) also sets it. Fall back to `gh auth token` for local dev where mise OAuth is not configured:

```bash
TOKEN="${GITHUB_TOKEN:-$(gh auth token)}"
GH_USER=$(gh api user --jq .login 2>/dev/null || echo "token")
echo "$TOKEN" | podman login ghcr.io --username "$GH_USER" --password-stdin
```

The `|| echo "token"` fallback matters in CI where `gh` may not be authenticated — ghcr.io accepts any non-empty username alongside a valid PAT/GITHUB_TOKEN.

**`gh auth token` lacks `write:packages` by default.** Pushing a 4 GB image only to receive a permissions error mid-transfer is expensive. Verify the scope before pushing, skipping the check only when `GITHUB_TOKEN` is already in the environment (CI path — that token is known-good):

```bash
if [[ -z "${GITHUB_TOKEN:-}" ]]; then
  SCOPES=$(gh auth status 2>&1 | grep 'Token scopes:' || true)
  if [[ "$SCOPES" != *"write:packages"* ]]; then
    echo "ERROR: gh token is missing write:packages scope." >&2
    echo "Run: gh auth refresh -s write:packages" >&2
    exit 1
  fi
fi
```

### File task list

`mise tasks` is the source of truth for *what you can run* — run it. This section
groups them by purpose, because a hand-maintained copy of the tree rots: the list
that lived here named 16 tasks while `mise/tasks/` held 53.

**25 of the 135 tasks are hidden and do not appear in `mise tasks`** — see § Hidden
tasks below for the list and `mise tasks --hidden` to see them. Count from the
**tree**, not the CLI: `find mise/tasks -type f | wc -l` and
`grep -rl 'hide=true' mise/tasks | wc -l`. `mise tasks --hidden | wc -l` over-reports
because it also lists the running user's own `~/.config/mise` tasks — which is how
this line claimed 100/75 while the tree held 96/71 on the very commit that wrote it
(`e0d42c2`).

| Group | Tasks |
|---|---|
| Build pipeline | `bst` `validate` `build` `load-image` `lint` `push` `clean-cache` (`generate-image-version`, hidden); `bst-cache-repair [--fix] [--since <time>]` — find and quarantine local-cache entries a filesystem crash left corrupt (hash-mismatched or zero-length CAS objects, empty refs), for builds that die in `Query cache` with a casd `FetchTree`/`FindMissingBlobs` error (see [`bst.md`](bst.md) § Repairing the local cache after the filesystem under it crashed); `warm-cache [--pull\|--push] [element]` — `bst build --deps all --retry-failed` of `oci/krytis/image.bst` (or one element) into the cache only: no podman load, so `localhost/krytis:latest` is left alone. `--deps all` warms the whole build closure, toolchain included, not just what the target needs to assemble (#1077). Use it to refill an evicted cache or pre-build before several worktrees build at once; `toolchain-cache-check [--pull\|--push]` — fail, listing them, if any freedesktop-sdk toolchain artifact (`bootstrap/*`, `llvm`, `rust`) is neither in the local cache nor fully pullable from bow (index **and** storage, via `scripts/bow-artifact-check.py`); `publish.yml` runs it before building (#1077, #1094, see § Standard build workflow); `bow-cache-check [--max-builds <n>] [target]` — count the elements `build --pull` would compile because neither the local cache nor bow holds them, and fail above `--max-builds` (default 100); `publish.yml` runs it after the toolchain gate (see [`ci-runner.md`](ci-runner.md) § Publish refuses a cold bow cache); `cracklib-dict-check` — assert `pwscore` rejects a dictionary word in the built image, run by `build`, because fdsdk's cracklib integration command exits 0 with no dictionary when gzip is not staged (#1001, see [`bst.md`](bst.md) § An integration command's tools are not implied by the element that ships it) |
| PR build gate | `build-changed [--base <ref>] [--dry-run] [--container]`: build only the elements changed since the merge base with `--base` (default `origin/main`), with `files/`/`patches/` edits mapped to the elements that source them. It pulls everything else from bow, refuses to start if the toolchain can't be pulled, and skips the build when `project.conf`, `include/` or a junction changed. `build-changed.yml` runs it on every same-repo PR on `krytis-vps` (see [`ci-runner.md`](ci-runner.md) § PR build gate: `build-changed.yml` (#743)) |
| Disk & VM | `load-image-root` `generate-disk` `boot-vm` `boot-test` `build-iso` `convert-to-qcow2` `boxes-vt` |
| Desktop / session | `compositor-smoke` — run a shipped wlroots compositor headlessly out of the built image and assert it initialised; `boot-test` covers none of them (see [`desktop.md`](desktop.md) § Smoke-testing a wlroots compositor headlessly); `umbriel-config-validate` — run upstream's `umbriel config validate` on both shipped Umbriel config tiers (`/etc/xdg/umbriel/` and `/etc/skel/.config/umbriel/`) inside the image, the only gate tying those files to the daily-bumped `desktop/umbriel.bst` ref (#980, #982, see [`desktop.md`](desktop.md) § Validating the shipped Umbriel config); `portal-routing-check [--tag]` — resolve xdg-desktop-portal routing headlessly under `niri` and `Umbriel` and compare every interface's backend against the table in the task, run by `build`; it also fails on an unparsable `.portal` file, on a krytis `/etc/xdg` routing key whose removal changes nothing, and on an Umbriel `none` pin for an interface `umbriel.portal` now declares (#1027, #1028, #1029, see [`desktop.md`](desktop.md) § xdg-desktop-portal routing); `dbus-activation-check [--image]` — fail when two D-Bus activation files on one bus (every standard service dir present in the image) declare the same `Name=`, naming every file behind it, run by `build` (#1858, see [`desktop.md`](desktop.md) § Two activation files for one D-Bus name); `umbriel-portal-smoke [--image]` — run umbriel headlessly with xdg-desktop-portal and assert that Settings (color-scheme) reaches apps through xdp-gnome without gnome-shell, both the value and the `SettingChanged` signal (#1029); `gtk4-portal-smoke [--image]` — drive xdg-desktop-portal-gtk4's Access/Notification/Inhibit/Email impl interfaces headlessly against fake notification, ScreenSaver and app services: notification buttons both ways, Inhibit with ScreenSaver missing or lost, Email with no mailto handler, a parentless Access dialog that opens and answers `Close`; run it on every gtk4 bump (#1889, see [`desktop.md`](desktop.md) § xdg-desktop-portal routing); `vt-owners-test` `oo7-prompter-test` `oo7-login-race-test` — image/artifact assertions about VT ownership and the oo7 daemon; `oo7-portal-test [--artifact] [--keep]` — drive oo7-portal's `RetrieveSecret` on a private bus across two daemon restarts and fail if an app's token ever changes or a locked Login gets a new one; run it on every oo7 re-pin (#1028, see `docs/design/secrets-service.md` § Secret portal (oo7-portal) — shipping since #1028); `krytis-prompter-test [--artifact] [--keep]` — check `desktop/krytis-prompter.bst`'s install layout, then start the built binary through its own D-Bus activation file on a private bus and drive it with gcr's real client, asserting reply-before-`PromptReady`, `sx-aes-1`, `PromptDone` and idle exit; needs a graphical session, run it on every krytis-prompter re-pin (#1502, see `docs/design/secrets-service.md` § A standalone prompter: krytis-prompter) |
| Secure boot | `generate-keys` `pull-keys` `generate-ovmf-vars` `seal-uki [--no-cache]` (`--no-cache` builds both seal phases without podman's layer cache) `seal-repro-test [--keep]` — seals twice with `--no-cache` under one heavy lock and asserts the signed outputs (`krytis.efi`, `systemd-bootx64.efi`, the four `.auth` files and the composefs dumpfile of `:sealed-base`) are byte-identical (#1582; two full seals, so it takes a long time; it puts the `:sealed` and `:sealed-base` tags back on their earlier images when it ends; `--keep` keeps the work directory on success; in CI on the publish runner, run `gh workflow run publish.yml --ref main -f repro_test=true`, which builds, pulls the keys and runs it, and publishes nothing: see [`ci-runner.md`](ci-runner.md) § Checking seal reproducibility in CI: `repro_test` (#1582)) `ensure-sealed-image-test` — `scripts/ensure-sealed-image.sh`'s label-based freshness rule and the seal's pinning to image IDs, against busybox fixtures in a private podman store, no keys or root (Static gates; see [`secure-boot.md`](secure-boot.md) § Sealed-image freshness is a label, not `Created`) (`fetch-microsoft-certs`, `fetch-microsoft-dbx`, `assert-vault-access`, all hidden); `dbx-check` — is an EFI binary revoked by a dbx (Authenticode hash or signer cert), for T4 step 6 (see [`secure-boot.md`](secure-boot.md) § Proving a revocation is enforced) |
| Boot & install gates | `iso-boot-live` `iso-boot-installed` `iso-verify-boot` `iso-e2e-test` `iso-install-test` `luks-install-test` `tpm-install-test` `mkfs-reformat-test` `enroll-test` `selfenroll-test` `tpm-boot-test` `luks-boot-test` `upgrade-test` `esp-update-test` `verify-iso-payload` `verify-composefs-digest` — see § Status for what each asserts; `homed-ssh-fallback-test [--reuse-disk <raw>]` — boot the image, create a homed user, and assert a pubkey-only SSH login reaches a mounted home through `systemd-home-fallback-shell` (see [`pam.md`](pam.md) § Two consequences of key-only SSH, #422); `homed-discard-test [--reuse-disk <raw>] [--cycles <n>]` — boot the image, put a default-discard control home and a wizard-flags home through the same log-in/churn/log-out cycles, and assert the control strands btrfs space while `--luks-offline-discard=no` keeps the fix home flat (see [`pam.md`](pam.md) § Offline discard strands btrfs extents, #1646); `oomd-test [--reuse-disk <raw>]` — boot the image, start a lingering user's manager, and assert systemd-oomd monitors only users' `app.slice` cgroups, kills a `MemoryHigh=`-throttled hog there, leaves an idle `app.slice` sibling and a `session.slice` canary alive, and that `noctalia.service` is enabled in `session.slice` (#1216, #1253; see [`desktop.md`](desktop.md) § systemd-oomd); `passwd-keyring-test [--reuse-disk <raw>]` — boot the image, give a lingering user an oo7 login keyring holding one item, run `/usr/bin/passwd` on a pty, and assert pam_oo7 ran and the item reads back with the new password and not the old one, with a negative control on the stock include-only stack (#1620, see [`pam.md`](pam.md) § #782) |
| Supply chain | `sbom` `vuln-scan` `sign` `promote`; `publish-check [--sealed] [--version <v>]` — is there anything new to publish? `publish=false` only when `:<version>` is pushed and `:latest` (and with `--sealed`, `:sealed`) points at it; `publish.yml`'s `check` job (see [`ci-runner.md`](ci-runner.md) § *`max-jobs` does NOT affect cache keys*); `cosign-generate-keys` — one-time, human-run: create the static cosign key hosts enforce in Proton Pass and write `cosign.pub`, refusing if either exists (see [`signing.md`](signing.md) § Static-key signature (#418)); `sigpolicy-check` — build gate: the image's container signature policy is the one in force, loads in its own skopeo, and names a present key equal to `cosign.pub`; `sigpolicy-test [--upgrade-from <ref>] [--size <n>]` — boot the image (or upgrade into it from a pre-policy one) and assert `bootc switch` refuses a keyless-only krytis digest and accepts a static-signed one (see [`signing.md`](signing.md) § Host enforcement (#418)); `vuln-gate` — read/set the `NEW_VULN_FAIL_ON` repository variable that arms `vuln-diff.yml`'s blocking gate (see [`sbom.md`](sbom.md) § CI: standalone vulnerability-report/diff workflows) |
| composefs / chunkah | `chunkify` `generate-fakecap-manifest` |
| Infrastructure | `bootstrap` `runner/*` `buildbarn/*` `runner-vps/*` (the always-on Debian CI VPS runner, #794; `RUNNER_VPS_NO_DEFAULT_LABELS=true` registers a box without the default labels); `bench-window open\|close\|status` and `bench-compare <run>...` — the cold-build benchmark's window and comparison (see [`ci-runner.md`](ci-runner.md) § Cold-build benchmark: `bench-cold-build.yml` (#1126)) |
| Docs & upstreams | `docs-links` `upstream-sync` `bazaar-recommends-diff` — diff Bluefin's Bazaar curated list against `docs/design/bazaar-curated-candidates.md` (see [`desktop.md`](desktop.md) § Bluefin's Bazaar curated list); `upstream-policy-check` — fail if an upstream krytis carries a patch against or cites an open issue/PR in has no row in [`docs/design/upstream-ai-policies.md`](../design/upstream-ai-policies.md), or a row is held by nothing (needs `gh`; not in `checks.yml`; see below) |
| Repo hygiene | `prune-worktrees` — remove worktrees/branches whose PR is merged (see [`workflow.md`](workflow.md)); `large-blob-check` — fail if any tracked file exceeds 5 MiB, allowlist in the task itself (`checks.yml` runs it on every PR; see below); `patch-inventory-check` — fail if a `kind: patch` source or owned-org fork pin has no row in [`docs/design/carried-patches.md`](../design/carried-patches.md), or a row names a carry that is gone (`checks.yml`, every PR; see below); `image-inventory [--write] [--check]` — regenerate or check the list of krytis elements in the image in [`docs/design/image-inventory.md`](../design/image-inventory.md), keeping hand-written descriptions; `--check` fails on drift or an empty description (`checks.yml`, every PR); `ref-status [--ref <rev>] [--text-file <path>] [--no-issues] [--all]` — report-only: closed krytis `#N` next to open-status wording, and other projects' issue/PR status claims flagged undated, stale or closed, across `docs/`, `elements/`, `mise/tasks/` and open issue bodies. A manual step of the `skill-rot-audit` skill, not a gate: it needs `gh` auth and exits 0 whatever it finds (see below); `labels-sync [--check]` — create/update the `effort:*` and `tracking` issue labels defined in the task; `--check` lists open issues without exactly one effort label (see [`github-projects.md`](github-projects.md) § Effort labels) |
| Dependency updates | `renovate-check` — validate/explain/dry-run `.github/renovate.json5` (see [`renovate.md`](renovate.md)); `mise-lock` — refresh/verify `mise.lock`; `mise-pin-check` — assert every `jdx/mise-action` step pins a Renovate-tracked mise version (see [`ci-runner.md`](ci-runner.md) § Pin the mise version, not just the action) |
| Element updates | one `<name>-update` per tracked element, all hidden — see § Element update tasks |
| Element pin checks | `gnome-disk-utility-check` `btrfs-progs-check` — assert a forked override still matches the freedesktop-sdk / gnome-build-meta element it was copied from; `gtk3-mirror-check` — compare the feature-removal mirrors with their pinned junction recipes, including GTK3 variants (#641) and the GVfs GOA/OneDrive build and daemon filter (#1865). It compares local sources and flags mirrors that can be retired (see [`bst.md`](bst.md) § Default-`auto` meson features are *on* in both junctions); `greetd-relock` — regenerate greetd's `Cargo.lock` bump patch; `gtk3-audit [--tag]` — graph + ELF scan of what still pulls GTK3 in, against a ratcheting allowlist that each #641 step trims (see [`bst.md`](bst.md) § "What pulls library X into the image" needs the graph *and* an ELF scan); `vestigial-deps [--tag] [--all]` — declared runtime `depends:` of krytis elements that none of their ELFs link, and linked libraries no dep reaches (see [`bst.md`](bst.md) § Vestigial runtime depends) |
| Dev host | `switch-local` — `bootc switch` this machine to the local build; `homed-image-check [--max-overhead <pct>] [--json] [image...]` — report how much of the root btrfs each `/var/home/*.home` really occupies versus what it references (compsize's numbers, from the extent tree; re-runs itself under sudo), exit 1 above 10% (see [`pam.md`](pam.md) § Offline discard strands btrfs extents); `noctalia-session-try [--debug] [--revert]` — run the last-built noctalia in the current session through a runtime drop-in, no reboot (see [`desktop.md`](desktop.md) § Trying a noctalia build in the running session); `fido2:enroll-signing` — enroll a FIDO2 resident key for commit signing (see [`fido2.md`](fido2.md)); `swap-eval snapshot\|sample\|summary\|arm\|pressure` — measure this host's swap stack and memory pressure, and switch it at runtime between the four arms of #510 (see [`docs/plans/2026-10-13-zram-vs-zswap-evaluation.md`](../plans/2026-10-13-zram-vs-zswap-evaluation.md)); `swap-eval-sampler:install [--interval <s>]\|uninstall\|status` — run `swap-eval sample` as an enabled user unit on every login, so no boot goes unsampled (see § A task that installs a user unit runs a copy, not the checkout) |

`generate-keys` ensures secure boot keys exist (pull from Proton Pass or generate).
`push` tags and pushes to `ghcr.io/starlit-os/krytis`. `push --sealed` is CI-only: it refuses unless `GITHUB_ACTIONS=true`, because only `publish.yml` may publish a sealed image (an old signed `.auth` can be replayed over a newer enrollment, and a local push can race an in-flight CI run and move `:sealed` backwards; #1582, see [`secure-boot.md`](secure-boot.md) § Microsoft's dbx has to be re-signed with our KEK). Seal locally with `seal-uki` for tests and `build-iso --sealed`. `docs-links` resolves five
classes of reference across the tree — `docs/*.md` paths, markdown links,
backticked repo-relative paths, backticked `mise run <task>` names, and
`<path>.md § <anchor>` section citations — run it before any PR that touches
docs (see `docs/skills/workflow.md` § *Where Plan and Design Docs Go*).

**`docs-links` scans `git grep --untracked`, not just committed content — this
was a real bug, not a defensive choice made up front.** A brand-new doc written
with `write`/`edit` but not yet `git add`ed used to be invisible to the plain
`git grep` the task ran: `mise run docs-links` reported "passed" locally on
`docs/plans/done/2026-09-16-r2-iso-hosting.md` (#867/#868, since archived; it
lived at `docs/plans/` when this happened) while the file sat
untracked, then CI failed on the exact same content once it was committed and
checked out fresh — the two broken forward-references (`docs/design/…`,
`docs/plans/done/…`, both legitimately "planned but unwritten" per
`docs/.links-ignore`'s own category for this) were never checked at all until
CI ran on a tree where the file was tracked. `--untracked` (honors
`.gitignore` by default, so build output/`.venv`/etc. still don't leak in)
closes that local/CI parity gap for good — but the operational lesson still
matters: `mise run docs-links` on a just-written file is only a meaningful
check once it does; running the *task* right after `write` is no longer a
false negative, but running some *other* stale tool/script that shells out to
plain `git grep` on your own would be. See #867/#868's PR thread for the full
trace of the false-positive-then-CI-failure.

The task-name check had the same gap the other way round until #1126: it listed tasks
with plain `git ls-files`, so a new, untracked task cited by a new doc failed locally
("unknown mise task") while CI passed it. It now lists untracked files as well
(`git ls-files --cached --others --exclude-standard`). Any new list a check builds from
the tree needs the same treatment as its scans.

**`large-blob-check` scans the tree, not the diff — the diff-scoped version of this
gate would not have caught what motivated it.** A 46 MiB Proton Pass CLI binary sat
tracked at the repo root as `pc.tar.gz` for two months (#1004): added by an accidental
`git add` in `e3b241c` (#452), named like an archive, referenced by nothing, and
uncovered by `.gitignore` — no pattern narrow enough to be safe would have matched an
arbitrary filename. A diff-scoped check only ever sees the commit that introduces a
blob, so anything that lands before the gate exists, or survives a rebase/branch split,
becomes permanently invisible. Checking `git ls-tree` re-asserts the invariant on every
run instead, which means a pre-existing offender has to be removed or consciously
allowlisted.

The allowlist lives in the task file itself, as `path <TAB> reason` — currently one
entry, `files/fakecap-manifest.tsv` (35.5 MiB, committed on purpose; see
[`../design/composefs-chunkah.md`](../design/composefs-chunkah.md) § The
fakecap-manifest.tsv). An entry whose path is no longer tracked **fails the gate** the
same as an oversized file: a stale exemption would otherwise silently excuse a future
file re-added at that path. `--max-bytes` and `--ref` override the 5 MiB ceiling and
the revision checked, which is also how to see the failure for yourself —
`mise run large-blob-check --ref e3b241c` still reports the original offender.

**`patch-inventory-check` uses the same tree-not-diff design, for the same reason.**
The carried-patch table spent its first months as #483's issue body. Every PR that
*removed* a carry updated it, because whoever deletes a patch goes looking for its row.
No PR that *added* one did, because the diff never showed the table. By 2026-10-02 six of
nine carries were missing (#1070). The check parses every `elements/**/*.bst` and
`include/**/*.yml` (an `(@)` include can splice `sources:` into any element) as YAML.
It walks the whole document, so a patch inside a `(?)` conditional or on a junction
element counts too. It compares both directions: carry without a row is `MISSING`, row
without a carry is `STALE`. It cannot judge whether a row's *Why* or *Removal condition*
is still true; that stays a review question, and for mirrors the `<name>-check` drift
tasks cover it.

**A `kitten-lily/*` URL is not automatically a fork.** `desktop/presence-bridge.bst`
builds `github:kitten-lily/presence-bridge.git`, which is krytis's own project
(`gh api repos/kitten-lily/presence-bridge --jq .fork` → `false`), in the same org as
the `kitten-lily/noctalia` fork pin. The check runs without network access, so it can't
ask GitHub. It treats every source URL that resolves (through `include/aliases.yml`) to a
`kitten-lily/*` or `starlit-os/*` repo as a fork pin needing a row, unless the repo is in
the task's `FIRST_PARTY` dict with a reason. The default is deliberately "fork". The
inverse, a list of known forks, would pass a new fork pin nobody remembered to list,
which is the #483 failure again. A new first-party repo instead fails once, loudly,
until somebody classifies it. As with `large-blob-check`'s allowlist, a `FIRST_PARTY`
entry no source uses any more fails the gate. A fork in an org krytis doesn't own looks
like any upstream URL, so the check can't see it; such pins still need a hand-written
row.

**`upstream-policy-check` imports `ref-status` instead of copying its reference
parser.** Loading the extension-less task with `importlib.machinery.SourceFileLoader`
gives it ref-status's `tree_sources`/`extract`/`github_states` unchanged, so the two
tasks can never disagree about what an `owner/repo#N` is, and GraphQL's rename
following comes for free: `containers/podman#27779` lands on the
`github.com/podman-container-tools/podman` row with no alias table. Two consequences.
The policy doc is excluded from its own scan, or every row would justify itself
through the citations in its Details section. And `--no-issues` turns off the STALE
row check, because about a quarter of the upstreams (umbriel, Flathub,
rust-lang/rust) are cited only in open krytis issue bodies. It needs network and
`gh` auth, so unlike `patch-inventory-check` it is not a `checks.yml` gate: run it
when adding a carry or citing a new upstream issue.

**`ref-status` is a lead generator, so precision mattered more than recall — the first
draft drowned its own signal.** Run against the tree just before #1069 (the doc-rot fix
for the #1056 triage), the literal rule from #1071 — a closed krytis `#N` with *open,
until, pending, …* on its line or the next — produced 74 krytis findings, almost all
wrong. The narrowing that brought it to 8, each one a fix for a measured false-positive
class:

- **Bare `until #N` is history, not a condition.** "krytis had the same mismatch until
  #934" was the single biggest class. `until`/`once`/`when` only count in the future
  form with the reference as subject (`until #N lands`, `once #N ships`).
- **The next line only counts inside the reference's own sentence and paragraph.** In a
  live plan, an `**Issue:**` line followed by a `**Blocked by:**` line pinned "Blocked
  by" on the issue above it; in `signing.md`, a sentence ending "…closing" a bare
  number, followed by "As of … it is open", pinned the next sentence's claim on it.
  `**Field:**` lines and list items start a new statement.
- **Wording goes to the nearest reference, within 60 characters.** Tables and long
  wrapped lines put several `#N` near one *open*.
- **"open" needs a status sense.** `open-ended`, `an open PR`, `to open a terminal` and
  `can't open file` all matched `\bopen\b`.
- **Closure wording in the sentence wins** (`closed`, `merged`, `fixed`, `closes`, but
  not `not yet released` / `never merged`), and ticked `- [x]` items and "was still …"
  are narrated history.
- **A birth date is not an as-of date.** "open since 2026-02-04" says when the item was
  filed, not when anyone last checked it, so it neither dates the claim nor makes later
  activity "stale". "No activity since <date>" *is* an as-of date.

What is left still includes true-but-deliberate text: an issue body specifying this very
check, or a live plan whose "Blocked by" lists closed issues (the plan probably wants
archiving, which is a lead too). That is the point of reporting instead of failing.

API shape, both non-obvious:

- **GitHub: one GraphQL query per 100 references, across repositories.** Each query is a
  set of `repository(owner:, name:)` aliases, each holding `issueOrPullRequest(number:)`
  aliases. A full run (≈520 unique references, 6 of them GitLab) costs 6 queries and 6
  rate-limit points, not 500+ REST calls. A missing number or repository comes back as a
  `null` node plus an `errors` array, and `gh api graphql` **exits 1** while still
  printing the partial `data` — parse stdout regardless and treat only "no `data`" as
  fatal. GraphQL follows renamed and transferred repositories:
  `containers/container-libs` answers as `podman-container-tools/container-libs`, and the
  report shows "now <nameWithOwner>" so a stale citation is visible too.
- **GitLab: anonymous REST, one call per unique reference.** `gitlab.gnome.org` serves
  public issues and MRs without a token, and a `/-/work_items/<n>` URL (what GNOME's
  GitLab now links) resolves through the ordinary `/projects/<path>/issues/<n>` endpoint.
  Text-form `group/project#N` is ambiguous between GitHub and GitLab, so the task only
  sends it to GitLab when the same project path appears in a GitLab URL somewhere in the
  scan; `name#N` shorthands are resolved only when exactly one `owner/name` in the scan
  has that name, and are otherwise listed, never guessed.

**Bare `#N` is always krytis.** An upstream number written bare in a sentence about
systemd or mise resolves against krytis: it lands in "resolved to nothing" when krytis has
no such number, and is misread when it does. Write `owner/repo#N` for anything that is
not krytis.

`--ref <rev>` reads the tree through `git ls-tree`/`git cat-file --batch`, so
`mise run ref-status --ref <merge>^1 --no-issues` shows what a fix should have caught
before it landed. `--text-file <path>` scans one file as an issue body: rebuild an old
body from `repository { issue(number: N) { userContentEdits { nodes { editedAt diff } } } }`
(each `diff` is the **full body** at that edit, newest first) to check an issue's history.

### Hidden tasks

A task carrying `#MISE hide=true` in its header is **omitted from `mise tasks`** but
otherwise completely normal: `mise run <name>` works, `#MISE depends=[…]` on it still
fires, and CI calls it by the same name. It is a listing filter, nothing more —
verified on mise 2026.9.1 (`mise tasks` omits it, `mise tasks --hidden` lists it,
`mise run` executes it). Deleting the line un-hides it.

This exists because `mise/tasks/` had grown to 87 tasks, 25 of which no human types
(#587). Hiding was chosen over the namespace rename the issue originally proposed
precisely because it renames nothing: `track-bst-sources.yml`'s hardcoded
`run: mise run <name>-update` lines and every doc that names a task stay correct, and
it needs no AGENTS.md rename approval.

```bash
mise tasks --hidden          # every repo task (plus any of your own global ones)
mise tasks                   # only the ones worth scanning
```

Hidden today:

| Task | Callers |
|---|---|
| every `<name>-update` task | one `track-bst-sources.yml` job each |
| `generate-image-version` | `load-image` (raw call), `bst`/`validate`/`sbom`/`vuln-scan` via `depends`, `bootstrap`, `cache-warm.yml` |
| `assert-vault-access` | `publish.yml`, right after `pass-cli login` |
| `fetch-microsoft-certs` / `fetch-microsoft-dbx` | the secure-boot key flow; `generate-ovmf-vars` prints the command when a cert dir is empty; `track-bst-sources.yml`'s `microsoft-dbx` group runs `fetch-microsoft-dbx` on schedule |

The tradeoff is discoverability: someone debugging a tracking failure who does not
already know `kernel-update` exists will not find it in `mise tasks`. That is why the
names stay listed above and why `--hidden` is documented here rather than left to be
rediscovered.

Do **not** hide a task merely because another task calls it. `bst` `validate` `build`
`load-image` `load-image-root` `lint` `sbom` `sign` `generate-disk` `chunkify`
`pull-keys` `mise-lock` are all called internally *and* run directly by humans, so they
stay visible. `load-image-root` in particular was split out of `generate-disk` in #588
specifically to be run standalone.

## Agents can run the sudo steps: use a pty

`generate-disk`, and every task that calls it (`boot-test`, `homed-ssh-fallback-test`,
`oomd-test` and others without `--reuse-disk`), runs `sudo`. `sudo -n true` fails with
"interactive authentication is required", but that does **not** mean an agent is blocked
or has to hand the command to the human. Run the task in a **pty** (the agent's `pty`
option, not a pipe). sudo then prompts in the session for the FIDO2 PIN and a touch,
and the human answers there. Seen 2026-10-14 (#1216): `generate-disk` ran end to end
this way. Earlier sessions concluded "no sudo available" from the `sudo -n` failure
and fell back to stale `--reuse-disk` images.

The pty has to be in the foreground. A `boot-test` started as a **backgrounded** pty job
(the agent's `async` option) died at once with `sudo: A terminal is required to
authenticate` on 2026-10-20 (#1319). The same command run synchronously in a pty prompted
for the PIN and passed. Give it a long timeout instead: a `boot-test` that installs Flatpaks
at first boot ran for about 10 minutes.

**Keep prompts in the conversation tab.** A harness pty can be invisible to the
owner. Use a visible Rex split beside the conversation, including for retries.
Under Axel, follow [AXEL.md](../../AXEL.md) to identify the stream block in the
owner's tab. A worker with no visible tab uses the coordinator's anchor.
Allow two task panes across all workers when possible. Put the first to the
right of the conversation and the second below the first. When both are in
use, wait for a free slot before opening another pane or taking the lock.

**Wait for Enter only for a step that needs sudo.** Start builds, ordinary signing
and unprivileged VM runs immediately. Finish any unprivileged preparation first.
For a fresh boot test, the disk install needs sudo, so wait before taking its lock.

```bash
rex split -s <session-id> -b <stream-block-id> --split=right --ratio 45 \
  --label "boot-test #<issue> ready" -c <worktree> --keep-open --focus=false --json -- \
  bash -c '
    read -rp "Press Enter when ready for the FIDO2 PIN and key touch. " || exit 1
    exec mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh<issue>
  '
```

Replace the placeholders before running. Tell the owner the host and pane label.
If the job queues, say so. The owner enters the PIN only when prompted in Rex.
Never ask for a credential in chat, pass it through `rex send`, or capture the
terminal while the prompt is active.
After the prompt has cleared, an agent can monitor and prove the result without handling
input:

```bash
rex block call -s <session-id> -b <block-id> process
rex capture -s <session-id> -b <block-id> --trim --unwrap
```

`process.last_exit` is the command result; `rex wait` also returns the command's nonzero
exit status, so a failed wait is not necessarily a Rex failure. Keep the pane open until
the output is captured, then close it. Verified 2026-11-04 with `boot-test`: the private
tool pty could authenticate but the user could not reach its second FIDO2 PIN prompt; the
same task in a Rex pane accepted input normally.

Run the root step once, then iterate unprivileged: `generate-disk --disk /var/tmp/<name>.raw`
followed by `--reuse-disk /var/tmp/<name>.raw` on each test. Each test copies the disk or
boots it without installing, so one install serves `boot-test` and `oomd-test` alike.

Commit signing does **not** need any of this. `env -u SSH_AUTH_SOCK git commit` asks for a
key touch only, never a PIN, so it runs from the agent's ordinary shell with no pty and no
Rex tab. The human only has to be at the key when it blinks (see [`workflow.md`](workflow.md)
§ `agent refused operation` is a missed touch window, not a broken setup). Opening a visible
tab just to commit is wasted ceremony; the maintainer confirmed this 2026-11-10.

## `boot-test` provisions the guest with systemd credentials, not disk edits

`mise boot-test` needs three things inside the guest that the shipped image does
not provide: sshd enabled (it is `disable sshd.service` by preset), an authorized
key for root, and useful output when the boot fails. All three are injected as
**systemd credentials over SMBIOS type 11**, so nothing on the installed disk is
modified and `boot-test` needs no root beyond `generate-disk` itself.

```bash
-smbios "type=11,value=io.systemd.credential.binary:<name>=$(base64 -w0 < file)"
```

`systemd-debug-generator` materialises two credential families as real units at
boot: `systemd.extra-unit.<name>` (a whole unit file) and
`systemd.unit-dropin.<unit>` (a drop-in). So:

| Credential | Effect |
|---|---|
| `systemd.unit-dropin.multi-user.target` → `Wants=sshd.service …` | enables sshd for one boot; replaces mounting the disk to hand-place a `multi-user.target.wants` symlink |
| `systemd.unit-dropin.sshd.service` → `ExecStart=` reset + `-o "AuthorizedKeysFile ${CREDENTIALS_DIRECTORY}/…"` | points sshd at the ephemeral key; same idiom `systemd-ssh-generator` uses for its own template |
| `systemd.extra-unit.krytis-boot-probe.service` + `probe.sh` | dumps guest state to `/dev/ttyS0` → `serial.log`, so failures print something actionable |

Use `io.systemd.credential.binary:` (base64), not `io.systemd.credential:`, so
multi-line unit files survive. Credentials are **not** part of the signed kernel
cmdline, so all of this works unchanged under `--secure`.

Two rules learned the hard way — see docs/skills/bootc-vm.md § Reading a stalled
guest without root for the full write-up:

- A `Wants=` drop-in on `multi-user.target` is what pulls an injected unit in. An
  `extra-unit` with only `[Install] WantedBy=` is never enabled, so it never runs.
- The diagnostics unit uses `DefaultDependencies=no` and **no** `After=`. Anything
  ordered after `sysinit.target`/`basic.target` never runs when the boot stalls
  before them — which is exactly when you need the dump.

### `socat` is not available — drive the QEMU monitor from python3

`boot-test` used `socat` for `system_powerdown` on the HMP monitor socket. `socat`
is not in `[bootstrap.packages]` and is not installed on the dev workstation, so
that path silently no-opped (`|| true`) and every run ended in `kill -9`. Bash
cannot open a unix socket, so use a short inline `python3` heredoc — python3 is
already a declared mise tool.

### SSH wait budget must cover firmware, not just the OS

OVMF spends a variable, sometimes multi-tens-of-seconds spell probing
`Boot0002 "UEFI Misc Device"` before reaching `Boot0004 "Linux Boot Manager"`.
Disabling the virtio-net option ROM (`romfile=`) does **not** eliminate it. A
healthy guest answers SSH ~15s after the kernel starts, so the budget is 240s to
absorb the firmware delay; the poll loop exits on first success, so a fast boot is
not slowed down.

## Element update tasks

Update tasks live in `mise/tasks/<name>-update`. Each task:
1. Fetches the latest version from the upstream source
2. Downloads the new artifact, computes SHA256
3. Patches the element file in-place with `sed -i`
4. Prints a summary; exits 0 (already up-to-date) or leaves the diff for CI to detect

The CI job in `track-bst-sources.yml` calls the task, checks `git diff`, and opens/updates a PR if anything changed.

**A new update task must carry `#MISE hide=true` in its header** (#587) — these are
CI-only, one job each, and 21 of them at the top of `mise tasks` is what buried the
commands humans actually run. Hiding does not affect `mise run <name>-update`; see
§ Hidden tasks. Put the line directly under `#MISE description=…`; in a Python task
(`ghostty-update`) it goes right after the shebang, before the module docstring.

### GitHub sources (`gh api`)

Use `gh api repos/<owner>/<repo>/releases/latest --jq '.tag_name'`. Requires `GH_TOKEN` in the CI environment (`env: GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}`).

```bash
LATEST_TAG=$(gh api "repos/${REPO}/releases/latest" --jq '.tag_name')
```

### Codeberg sources (`curl + jq`)

Codeberg has no `gh`-compatible CLI. Use the Gitea-compatible REST API with `curl + jq`:

```bash
API="https://codeberg.org/api/v1/repos/<owner>/<repo>/releases?limit=1"
LATEST_TAG=$(curl -sf --retry 3 --retry-delay 10 "$API" | jq -r '.[0].tag_name')
```

No auth token needed for public repos. Do **not** add `GH_TOKEN` to the CI step env — it only applies to `gh` CLI calls. The CI job for a Codeberg element omits the `env: GH_TOKEN:` block entirely.

Tarball URL pattern: `https://codeberg.org/<owner>/<repo>/archive/<tag>.tar.gz`. Use the `codeberg_files:` alias in the element (see `docs/skills/bst.md` § udev rules elements).

### SHA extraction pattern

```bash
curl -sSfL --retry 3 --retry-delay 10 "$URL" -o "$TMPDIR/src.tar.gz"
NEW_SHA=$(sha256sum "$TMPDIR/src.tar.gz" | awk '{print $1}')
CURRENT_SHA=$(grep 'ref:' "$ELEMENT" | awk '{print $2}')
sed -i "s|ref: ${CURRENT_SHA}|ref: ${NEW_SHA}|" "$ELEMENT"
```

Use `mktemp -d` + `trap 'rm -rf "$TMPDIR"' EXIT` for the temp directory.

### Every `curl` carries `-f --retry 3 --retry-delay 10`

Every `curl` in `mise/tasks/` passes `-f` and `--retry 3 --retry-delay 10` (#825). Without
retries, one transient upstream blip fails the whole scheduled tracker job: the
2026-09-11 `track-game-devices-udev` failure was a Codeberg API `504 Gateway Time-out`
that returned `200` when retried seconds later. `--retry` only retries transient
failures (timeout, HTTP 408/429/500/502/503/504), so a 404 still fails on the first
attempt; the worst case adds 30s of sleep, and no `track-bst-sources.yml` job sets
`timeout-minutes`, so the 360-minute default applies.

**`--retry` requires `-f` on any `curl` whose output goes to stdout.** Without `-f`, curl
treats an error response as a normal body and writes it to stdout, then writes each
retry's body after it. curl 8.21 against a server that returns 504, 504, then 200:

```
curl -sSL  --retry 3 … | cat   → "gateway\ngateway\nok\n"   exit 0
curl -sSfL --retry 3 … | cat   → "ok\n"                     exit 0
```

`-o <file>` truncates the file before each retry, so it only collects the final
attempt, but without `-f` a persistent error still exits 0 and the task hashes the
error page as though it were the tarball. With `-f`, it exits 22.

Where a fetch failure should only produce a warning, catch it explicitly with
`var=$(curl -f … | sha256sum …) || var="unfetchable"` (under `set -o pipefail`, so curl's
exit status reaches the `||`). Dropping `-f` for this corrupts stdout on retry. No task
does this today; the last one was `equibop-update`'s icon-drift probe, removed with the
native Equibop element in #1194.

Python trackers don't get this from curl, so they reimplement it. `mise/lib/zig_zon.py`'s
`download()` is used by `ghostty-update` for the source tarball and every
dep in the transitive Zig closure, 30+ fetches per run. It retries the same transient set
(HTTP 408/429/500/502/503/504, or a timeout), 3 times with a 10s delay, and reopens the
destination `"wb"` on each attempt (#1023). A new Python tracker needs the same policy;
a bare `urllib.request.urlopen` fails the whole run on a single blip.

### Container images a task runs are dependencies too

A `podman run` inside a mise task is an external dependency with no manifest, so
neither Renovate nor `bst source track` can see it — `.github/renovate.json5`'s
custom managers read `mise.toml`, `Containerfile.runner` and the workflow YAML,
never `mise/tasks/*`. An unpinned tag there is the same exposure as an unpinned
`uses:`, and worse when the container is privileged: `boot-vm`'s fallback runs
`--privileged --device /dev/kvm` with the disk image bind-mounted.

The convention is the same as for elements — pin `<image>:<tag>@sha256:…`, add a
`<name>-update` task, wire a `track-<name>` job. Two are pinned this way today:
`chunkify`'s `CHUNKAH_REF` (`chunkah-update`) and the `QEMU_IMAGE_REF` shared by
`boot-vm` and `convert-to-qcow2` (`qemu-image-update`, #936).

**One ref in two files needs a drift guard, not two sed calls.** `qemu-image-update`
reads the pin from every file it owns and aborts if they disagree, rather than
rewriting whichever it read first. Without that, a hand-edit to one file leaves the
other on a stale digest and the next automated bump silently cements the split —
the same class of failure `track-bst-sources.yml`'s staged `git diff --cached`
check exists to catch for deletions.

**Digest-pinned means `--pull=always` is dead weight.** A digest names exactly one
image; if it is in local storage, re-fetching cannot produce anything different.
`boot-vm` carried the flag from its unpinned days and no longer does.

## Don't edit a bash task while it runs

bash reads a script as it executes it, not all at once. An edit that inserts or deletes
bytes *before* the line the shell has reached shifts everything after it, and the run
then executes a fragment of some other line. Saving a one-line comment change to
`mise/tasks/boot-test` partway through a run, during #510, put the rest of that run at
risk. It was reverted to the exact original bytes while the task was blocked in a
child (`generate-disk`), and the run passed. Wait for the run to finish, or edit a
copy. Tasks that `exec` another file aren't affected; the file being executed is.

## Never add loose shell scripts

All development workflows must be `mise run` tasks. No standalone scripts outside `mise/tasks/`.

## Secret retrieval via fnox (Proton Pass)

Secrets that must never enter the repo (e.g. signing keys) are retrieved with [`fnox`](https://fnox.jdx.dev) (a standalone binary by jdx/mise, separate from the `mise` CLI itself) wrapping the Proton Pass CLI (`pass-cli`).

- `fnox.toml` at the repo root maps logical secret names to `pass://`-style vault references (`{ provider = "protonpass", value = "<item>/<field>" }`). It is committed — it contains only references, never secret values.
- One-time setup on a dev machine: `pass-cli login` (browser-based). After that, `fnox get SECRET_NAME` resolves the reference and prints the value to stdout.
- Tasks that consume secrets (e.g. `mise/tasks/pull-keys`, #311) loop over the `fnox.toml` secret names, redirect `fnox get` output to the destination file, and validate the result (`openssl x509 -noout`, `openssl rsa -check`) — a fnox misconfiguration or an empty vault field fails loudly instead of writing a garbage key file. Validating each file alone is not enough for key/cert pairs: `pull-keys` also checks that each `.key` is the private key for its `.crt`, through `require_key_pairs` in `mise/lib/boot-keys.sh` (see [`secure-boot.md`](secure-boot.md) § A key and a cert can each be valid and still not be a pair — check them together).
- **`fnox.toml` sets top-level `env = false`, so the `fnox activate` shell hook injects nothing.** Consume a secret with `fnox get NAME` in the task that needs it — env var first, then `fnox get`, as `mise/tasks/bst` does for the bow tokens. Never opt a `protonpass` secret back in with a per-secret `env = true` to save a task that call: it puts a `pass-cli` process back on every prompt inside the checkout, the setup behind #987. See § *Switching the backend under a live session*.
- Retrieved secrets land in a gitignored path (e.g. `files/boot-keys/`), never committed.
- `pass-cli` has no aqua/asdf mise backend, so it's declared in `[tools]` under its backend-qualified name, `"github:protonpass/pass-cli"`, pinned to an exact version and never `latest` (see § `mise which X` for why the exact version matters), in the project `mise.toml`. That's the same dev-host-tooling pattern as `oras` and `grype`. The binary on PATH is still `pass-cli`; only the mise tool name and its install directory (`installs/github-protonpass-pass-cli/`) carry the backend. A global `pass-cli = "latest"` with a personal `[tool_alias]` resolves as a *separate* tool, and inside the checkout the project pin still comes first on PATH (`mise bin-paths` lists the project config's tools ahead of global ones). `fnox` is pinned there too; it was globally-installed-only until #448, so CI failed with `fnox: command not found` on its first sealed publish. `mise install` then provisions both automatically; no manual download step. Read the current pins out of `mise.toml` rather than from here — Renovate moves them.

### In CI: a PAT, and a separate grant per vault

CI cannot do a browser login, so it authenticates with a Proton Pass personal access token (`pass-cli login --pat "$PROTON_PASS_PAT"`, format `pst_<token>::<key>`). Two traps, both of which cost a full publish run:

1. **Creating a token does not grant it vault access.** `pass-cli login --pat` reports `Successfully logged in as personal access token: <name>` and then every lookup fails with fnox's generic `Could not find vault <name>` / "Check your Proton Pass configuration" — 20 minutes later, after the unsigned image has already been built and pushed. Grant it once, from an interactive session:

   ```bash
   pass-cli personal-access-token access grant \
     --personal-access-token-name <token-name> \
     --vault-name <vault> --role viewer      # viewer is enough; CI only reads
   ```

   `mise run assert-vault-access` now checks this immediately after login, so the failure names its own remedy instead of surfacing as a vault-not-found deep inside `pull-keys`.

   A grant that already exists fails with `Could not perform operation. Reason: NotAllowed`,
   which says nothing about the cause (2026-12-12, on `Krytis-CI`, which already had Viewer
   access to `Krytis`). Check with `pass-cli personal-access-token access list-access
   --personal-access-token-name <token-name>` before suspecting permissions. A token's value
   is shown only once, at `create`. If nobody kept it, create a new token under a new name
   rather than re-granting the old one. Since #2053 the value goes into the `publish`
   environment's secret (`gh secret set PROTON_PASS_PAT --env publish`), not a repository
   secret.

2. **Pin the version, and check subcommands against the pinned asset.** `pass-cli test` existed in 2.2.3 and was gone by 2.2.4; a CI step calling it died while the same command worked locally. See the PATH-shadowing entry at the end of this file.

### On a dev host: the local key dies at reboot unless you ask for D-Bus

`pass-cli` encrypts its local state (`~/.local/share/proton-pass-cli/.session/` —
`pass-cli.db`, `user_keys.enc`, `passphrases.enc`, `session.json`) with a *local key* that
it keeps in a system keyring. On Linux it picks the backend itself, and the default is the
**kernel keyutils** keyring — the binary's own log line says so: `Linux keyring: using
kernel keyutils (cleared on reboot)`. The encrypted data is on disk; the key is in RAM.
So every boot produces:

```console
$ pass-cli info
Error: Local encryption key not found but local data exists. Forcing logout for security.
Executing force logout
Run 'pass-cli login' to authenticate again.
```

— and a browser `pass-cli login` before `mise run pull-keys` or `mise run bst --pull` will
work again. This is not a krytis bug, a `pam_oo7` failure, or a corrupt database.

Fix is one environment variable, read at startup (`PROTON_PASS_LINUX_KEYRING`, valid values
`dbus` and `kernel`; anything else falls back to `kernel` with a warning). `dbus` selects the
Secret Service (`Linux keyring: using zbus secret service (persistent)`), which on krytis is
`oo7-daemon` writing `~/.local/share/keyrings/v1/login.keyring`.

**The image sets it** — `elements/config/proton-pass-keyring.bst`, wired into
`elements/stacks/desktop.bst` beside `config/ssh-agent-env.bst`. It ships two drop-ins
because they cover disjoint process trees:

| File | Reaches |
|---|---|
| `/usr/lib/environment.d/50-proton-pass-cli.conf` | the systemd user manager, so umbriel and everything it spawns |
| `/etc/profile.d/50-proton-pass-cli.sh` | login shells the user manager never touches — ssh, tty |

`environment.d` is read once at user-manager startup, so a change needs a re-login;
`systemctl --user set-environment PROTON_PASS_LINUX_KEYRING=dbus` bridges the running
session. A file of the **same name** in `~/.config/environment.d/` masks the `/usr/lib` one
outright (drop-in masking, as with `journald.conf.d` — see `config/greetd-config.bst`), so a
chezmoi-managed dotfile stays authoritative and portable to non-krytis machines. The
`profile.d` snippet only sets the variable when it is unset, so an explicit
`PROTON_PASS_LINUX_KEYRING=kernel` still wins.

Verified 2026-09-28 on pass-cli 2.4.1: the credential appears under
`secret-tool search --all service ProtonPassCLI` with username
`cli-local-key:<fingerprint>@ProtonPassCLI`, the `login.keyring` file is rewritten, and
repeated `pass-cli` invocations stop force-logging-out. The fingerprint is deterministic —
the same `cli-local-key:<fingerprint>@ProtonPassCLI` name appears whether the credential
lives in keyutils or in the Secret Service — so the session survives a reboot as long as
its *store* does. **Read that property as a hazard, not a reassurance:** the name being
identical across backends while the secret behind it is not is exactly what lets the two
stores hold conflicting keys under one lookup, silently. See
§ *Switching the backend under a live session*.

Three things this depends on, all worth knowing before debugging a repeat offender:

- **The `login` collection must be unlocked when `pass-cli` runs**, or it fails with
  `Linux keyring: D-Bus secret service is unavailable or locked`. krytis unlocks it at login
  through the greetd PAM stack — see [`pam.md`](pam.md). Over ssh into a krytis box the
  collection is locked, and that error is the *intended* outcome: see the next point.
- **Do not mix backends.** A single invocation under the other backend leaves the local
  state encrypted under a key the running one cannot read. *Which* symptom you get depends
  on when the split happened: across a reboot `pass-cli` notices the key is gone and
  force-logs-out, saying so plainly; flip the variable under a session that already exists
  and it never mentions a key at all — it dies decrypting its own database. See
  § *Switching the backend under a live session* below, and in particular do **not** run
  the `pass-cli logout --force` that error suggests. This is why both drop-ins are
  unconditional rather than probing for a reachable Secret Service: one backend everywhere
  beats a fallback that silently forks the local state.
- **CI is untouched, and must stay that way.** Neither drop-in exists on a GitHub-hosted
  runner or on the Debian build VPS (`files/runner-vps/provision.sh`), so `publish.yml`'s
  `pass-cli login --pat` keeps the ephemeral keyutils default. Do not move the variable into
  `mise.toml` `[env]`, which *would* reach both.

### Switching the backend under a live session

Changing `PROTON_PASS_LINUX_KEYRING` while a session created under the *other* backend is
still on disk fails in a way that looks nothing like the reboot case above, and is much
easier to misdiagnose. Hit on the workstation 2026-09-28 while building #982:

```console
Error: fnox::provider::cli_failed
  × Proton Pass: command failed:
  │ ERROR CORE sqlcipher_page_cipher: hmac check failed for pgno=1
  │ ERROR CORE sqlite3Codec: error decrypting page 1 data: 1
  │ Failed to open encrypted database: file is not a database. The encryption key
  │ may not match or the database may be corrupted. Try running
  │ 'pass-cli logout --force' to reset local state.
ERROR: fnox get BUILDBARN_PUSH_TOKEN failed. Set BUILDBARN_PUSH_TOKEN directly or fix fnox/pass-cli auth.
```

The encrypted state is intact. Its key is simply in the keyring you just stopped using.

- **There is no force-logout, and no mention of a missing key.** Unlike the reboot path,
  `pass-cli` neither detects this nor self-recovers — it reports a decrypt failure, which
  reads as disk corruption.
- **`pass-cli logout --force` does not fix it, and neither does a fresh shell.** Both were
  tried on 2026-09-28 and both failed: `logout --force` printed
  `Successfully performed force logout`, and the very next `pass-cli login` — in a new
  shell carrying the new value — died with the identical hmac error. `logout --force`
  clears the *session* but leaves `~/.local/share/proton-pass-cli/.session/pass-cli.db`
  on disk **and** leaves the local key in both keyrings, so the next run re-reads the same
  mismatched pair. Recovery has to clear all three, which is what actually worked:

  ```shell
  bash                                    # NOT fish — see "What env = false does not cover" below
  export PROTON_PASS_LINUX_KEYRING=dbus
  tar czf ~/pass-cli-broken-state.tar.gz -C ~/.local/share proton-pass-cli   # reversible
  rm -rf ~/.local/share/proton-pass-cli/.session
  secret-tool clear service ProtonPassCLI
  keyctl purge user "keyring:cli-local-key:<fingerprint>@ProtonPassCLI"
  pass-cli info                           # MUST say: requires an authenticated client
  pass-cli login
  ```

  Two details the first two attempts at this got wrong. The whole sequence must run in a
  shell with **no fnox prompt hook resolving secrets**, or the reset is undone between commands. And
  `rm -rf` the `.session` directory rather than just `pass-cli.db` — leaving the directory
  with a stale `.last_update_check` is harmless, but deleting only the db while a key
  survives in either keyring reproduces the same mismatch on the next run.
- **It is not bow-only.** Every entry in `fnox.toml`'s `[secrets]` resolves through the one
  `protonpass` provider — the six Secure Boot key/cert secrets and `RUNNER_VPS_USER`/`_IP`
  as well as the two Buildbarn tokens — so `mise run pull-keys`, `mise run generate-keys`
  and anything reaching the CI VPS are as dead as `--push`/`--pull` while this lasts.
- **`pass-cli info` is the cheap discriminator.** Once a new-backend session exists, `info`
  prints a live session (`Username`, `Email`, `Session has lock: no`) in the new shell
  while `fnox get` is still failing in the old one. That asymmetry is the tell, and it also
  separates this case from the reboot one — there, `info` is what surfaces the force-logout.

**Prove the fork before deleting anything — it takes two commands.** The key is stored
under the *same* name in both backends, so presence alone tells you nothing; compare the
material:

```shell
secret-tool search --all service ProtonPassCLI     # note the `secret = …` value
k=$(keyctl search @s user "keyring:cli-local-key:<fingerprint>@ProtonPassCLI")
keyctl pipe "$k" | sha256sum                       # differs from sha256 of the above
```

Two different secrets under one lookup name is the forked state, and it is why the error
says "the encryption key may not match" rather than naming a keyring problem. Observed
2026-09-28 with both entries present simultaneously, created seconds apart.

**`fnox` is not just noise here — it is a second, independent cause.** It resolves every
`[secrets]` entry *concurrently*, so on krytis one invocation is ten `pass-cli` processes
at once. Against a **cleared or logged-out** state that is ten simultaneous first-time
initialisations, and they do not agree: one process writes `pass-cli.db` while another
stores the local key, leaving a db the stored key cannot open. Measured 2026-09-28 on a
freshly cleared state, single backend, no mixing involved:

| Invocation | Result |
|---|---|
| 10 × `pass-cli info` in parallel, no session | db created, 1 key stored, **db unreadable** — `hmac check failed` |
| 3 × `pass-cli info` serially, no session | `requires an authenticated client` every time, state coherent |
| 10 × `pass-cli info` in parallel, **session established** | healthy — session intact, nothing leaked to keyutils |

The third row is the qualifier that makes the rest make sense: **only first-time
initialisation loses the race.** An established session survives concurrency fine, which is
why fish worked for months and only became unusable once a logged-out state had to be
recovered.

**Before `fnox.toml` set `env = false`, recovering from a logged-out state inside fish was
impossible, not merely awkward.** `fnox activate fish` hooks **every prompt**, and `PWD` on
top of it:

```fish
function __fnox_env_eval --on-event fish_prompt
function __fnox_cd_hook --on-variable PWD
```

and the hook resolves every secret whose `env` mode allows shell injection — on krytis, then, all ten.
Each Enter keypress re-ran the ten-way resolution and re-broke the database before the next
command executed. You could not type `pass-cli login` without first running the thing that
corrupted it; the login then failed with the same `hmac check failed`.

**`fnox.toml` now sets top-level `env = false`, so the hook makes no `pass-cli` calls at
all** (#987's krytis-side mitigation, 2026-10-13). fnox filters on the env mode *before*
resolving, not just before exporting — `resolve_batch_with_context` in fnox v1.38.1
`src/daemon.rs` does it on both the direct and the daemon path — and `fnox get NAME`
ignores the mode entirely. Measured 2026-10-13 on fnox 1.38.1 with a logging `pass-cli`
shim first on `PATH`:

| Invocation, from the checkout | `pass-cli` calls before | after |
|---|---|---|
| `fnox --no-daemon hook-env -s fish` | 10 | 0 |
| `fnox hook-env -s fish` (fresh daemon) | 10 | 0 |
| `fnox --no-daemon get BUILDBARN_PULL_TOKEN` | — | 1 (`item view pass://Krytis/Buildbarn/pull-token`) |

It also stops the hook exporting the six UEFI keys and both bow tokens into every
interactive shell in the checkout.

**What `env = false` does not cover:**

- **A checkout whose branch predates it.** The hook reads whichever `fnox.toml` it finds
  walking up from `$PWD`, so a fish prompt inside an old worktree runs the ten-way
  resolution again. That is why the recovery recipes above and below still say `bash`: it
  carries no hook whatever `fnox.toml` is in scope.
- **The race itself.** Anything that resolves several `protonpass` secrets at once still
  loses it against a logged-out state: `fnox export --all`, `fnox exec` with secrets opted
  back in, two tasks calling `fnox get` in parallel. The in-repo callers are serial —
  `pull-keys` and `generate-keys` loop, `scripts/runner-vps-host.sh` makes two sequential
  calls.

**Log in from `bash`** — the only thing that reliably worked on 2026-09-28, and still the
safe choice when you cannot be sure which `fnox.toml` a fish prompt is reading:

```shell
bash
export PROTON_PASS_LINUX_KEYRING=dbus   # bash inherits neither fish conf.d nor, on an
                                        # undeployed host, the image drop-ins
pass-cli login
pass-cli info                           # Username / Email / "Session has lock: no"
```

Once `info` reports a session, fish is safe again — go back to it. The race is tracked for
upstream filing in #987; the fix belongs in `fnox` (serialise, or batch one `pass-cli` call
per resolution) or in `pass-cli` (lock first-time init), and neither repo is ours.

Note the asymmetry when it does break: under `kernel` the next run finds no key at all,
force-logs-out and self-heals; under `dbus` the mismatched key persists in the collection,
so it stays broken until the db and the key are both cleared. The persistent backend that
fixes the reboot problem is also the one that cannot recover from this on its own.

One more artefact of the concurrency: among the ten traces one usually differs
(`Command is not logout there is no session`), from whichever process lost the race to a
partially-written database. Read one trace, not ten; the odd one out is not a separate bug.

**A stale shell keeps failing after the fix, and will lie to you about why.**
`environment.d` only reaches processes the systemd user manager starts, and the
`fish/conf.d` copy only new fish shells, so a long-lived shell still carries the old value
and keeps reproducing the error against a perfectly good session. Timestamps do not
separate the two causes: a failing `fnox` call can precede the new session directory's
mtime by seconds and fit a tidy "race" story that is simply wrong. The environment of the
*calling* shell is what distinguishes them — check `echo $PROTON_PASS_LINUX_KEYRING` in
the shell that failed.

**On a host that has not yet booted an image carrying `config/proton-pass-keyring.bst`,
the two image drop-ins do not exist at all** — `/usr/lib/environment.d/50-proton-pass-cli.conf`
and `/etc/profile.d/50-proton-pass-cli.sh` are simply absent, so only the chezmoi
`fish/conf.d` copy is in play. That leaves every non-fish context on the kernel default:
bash, anything the systemd user manager started before `~/.config/environment.d` existed,
and any coding-agent shell. Mixing is then the *normal* state, not an accident — `fnox get`
from fish writes the key to the Secret Service while the same call from bash writes it to
keyutils. Bridge the running session until the image is deployed:

```shell
systemctl --user set-environment PROTON_PASS_LINUX_KEYRING=dbus
```

Verify with `systemctl --user show-environment | grep PROTON_PASS` — an empty result means
the user manager never imported `~/.config/environment.d`, which needs a re-login.

### Testing secret-consuming tasks without a live vault

`mise run` reorders `PATH` so mise-installed tool shims take precedence over any prefix you export (e.g. `PATH=/mock/bin:$PATH mise run generate-keys` still resolves `fnox` from the mise install dir). To mock a secret backend for task testing, shadow the binary at its mise install path instead:

```bash
FNOX_BIN=$(mise where fnox)/fnox          # or ~/.local/share/mise/installs/fnox/latest/fnox
cp "$FNOX_BIN" /tmp/fnox-real-backup       # back up first
cp /path/to/mock-fnox "$FNOX_BIN"
# ... run tests ...
cp /tmp/fnox-real-backup "$FNOX_BIN"      # restore
```

`openssl rsa -check -noout` prints "RSA key ok" to **stdout** on success — pipe validation probes through `>/dev/null 2>&1` (not just `2>/dev/null`) or the task output gets polluted with per-key confirmation lines.

`fnox get <SECRET> --non-interactive` is the correct vault-probe for scripted checks — it fails cleanly without prompting when `pass-cli` is logged out or its local store is broken, instead of hanging on a browser-auth flow. Use it for any "is the vault reachable?" gate before deciding whether to pull keys or generate fresh ones (see `mise/tasks/generate-keys`, #31).

### Testing a script by running it against stubs

*Source: dakota-iso `bc38521`, `32ba49d`, `786b574`; deferred on #479 in the 2026-10-14
pass and promoted 2026-12-08, once `fisherman-wrapper-test` (2026-12-04) and
`tracking-scripts-test` (2026-12-05) made krytis a project with such harnesses.*

Both tasks run the **real** script with stubs first on `PATH` and record what the script
asked of them. dakota-iso's Python harnesses do the same and add three rules worth
following in the next one:

- **Rewrite every absolute path into the sandbox, and guard the rewrite.** The harness
  copies the script into a sandbox root, rewrites the absolute paths it uses, and a guard
  test fails when the script gains an absolute path the rewrite doesn't cover. Without
  the guard, a new path quietly reaches the real host while the suite stays green.
- **A stub that is written to must read all of its stdin.** A stub `ssh` (or `sshpass`)
  that exits without reading lets `printf … | ssh …` die of SIGPIPE, and under
  `set -o pipefail` the script fails for a reason the real tool never causes. End such
  stubs with `cat >/dev/null`, or save it as `fisherman-wrapper-test`'s
  `fisherman-real` stub does (`cat >"$STUB_DIR/stdin"`).
- **Copy the files the script sources** into the sandbox too (dakota-iso `786b574` had to
  add `variant-config.sh` to three suites at once).

`usage lint` cannot parse plain bash task files without `#USAGE` annotations (it expects a KDL spec) — this is expected and not a lint failure; it applies equally to every existing task that has no `#USAGE` block (e.g. `symbols-nerd-font-update`).

## BST CAS quota

BST's local CAS has an internal storage quota separate from OS disk space. Hitting it produces:

```
OutOfSpaceException: Insufficient storage quota
```

`mise bst` sets **no quota of its own** since #1507. A run is capped by the user's own
BuildStream config, or not at all (BuildStream's default: no quota, 5% of the disk kept
free). Cap one run explicitly with:

```bash
BST_CACHE_QUOTA=60G mise load-image --container
```

What used to happen, and why it changed (#1507, observed 2026-11-03 on a 477 GB dedicated
cache):

- **`bst --config FILE` replaces the default user config; it does not merge.** BuildStream
  2.7 (`_context.py`, `Context.load()`) looks for `$XDG_CONFIG_HOME/buildstream2.conf`, then
  `buildstream.conf`, *only* when no `--config` is given. The task's `--pull`/`--push`
  config carried `quota: 50G`, so one pull-only command passed `--quota-high=50G` to casd,
  which evicted down to the 80% low watermark: the CAS went from 96 GB to 64 GB and the
  next build started compiling the toolchain.
- **`~/.config/buildstream/user.conf` is never read.** The native path used to append its
  quota there, so flagless runs had no cap at all, and the same machine got different
  caps depending on the flag. The container path wrote the same unread file inside the
  container.

Now the task writes a `--config` only when the run needs settings of its own (bow, or an
explicit `BST_CACHE_QUOTA`). On the native path `scripts/bst-merge-user-config.py` layers
that file over the user's default config, so `--pull` keeps the user's quota,
`scheduler:` and `cachedir`; the bow config's `build: max-jobs: 4` is only a fallback.
The container path doesn't see the host's `~/.config` at all, so its only settings are
the generated ones. CI sets the quota explicitly where it matters: `publish.yml` keeps
the old 50G on the hosted runner, and `build-changed.yml` sets 200G on the VPS.

A full fdsdk bootstrap from a cold cache needs ~50G. When the disk itself is low, check
`df -h /var` first. The error comes from that 5% reserve, not from the size of the
cache: on a 930G `/var`, casd refuses to commit once less than ~46.5G is free. That is
`bst.md` § Reclaiming disk when a build hits "Insufficient storage quota". Free space
with `mise run clean-cache` (`--dry-run` first), **not** `podman system prune --all`.
`--all` removes every image no container is using, tagged ones included, so it would
also delete `localhost/krytis:latest` and `:sealed`.

### Run `clean-cache` between full verification rounds

A full verification round leaves about 40G behind. A round here means `build`,
`boot-test`, `seal-uki`, `build-iso --debug`, `iso-boot-live` and `iso-install-test`.
What it leaves:

- the superseded `krytis:latest`, `:sealed` and `:sealed-base` images, now untagged, at
  ~7G each
- the `build-iso` intermediates
- `output/krytis-live.iso`, ~7G
- `/var/tmp/krytis-install.img`, up to its 64G sparse size

The 46.5G reserve sits on top of all that. On a 930G `/var` that was 92% full at the
start, one round was all that fit. The **second** round's `build` then failed in
`oci/krytis/image.bst` with `Insufficient storage quota`, after the gates had passed
on the first (2026-11-10, stack 1581). Before starting another round:

```bash
mise run clean-cache --min-age 0   # dangling images, build scratch, VM scratch no running qemu holds
rm -f output/krytis-live.iso       # clean-cache doesn't touch output/; build-iso writes a new one
df -h /var                         # want well over 46.5G + ~40G free
```

In `/var/tmp`, clean-cache counts every `krytis-*` directory, plus every `krytis-*` file
ending in `.img`, `.raw`, `.qcow2`, `.fd` or `.ppm`, as test scratch. It used to match a
list of names, which covered 3 of the ~20 work-dir prefixes tasks create. On 2026-12-05
five `krytis-shim-boot.*` dirs from `shim-boot-test --keep` runs held ~35G of exclusive
extents that no run reported. A new task's `mktemp -d /var/tmp/krytis-<name>.XXXXXX` work
dir is now covered automatically. `krytis-heavy.lock` is a file without one of those
extensions, so it's never matched. Cleaning up after your own runs stays your job,
though: clean-cache's 24-hour age gate means it's a safety net, not a substitute.

clean-cache also removes `.raw`/`.qcow2` files at the root of the main checkout and of
every `git worktree`. `generate-disk` and `boot-vm` leave `bootable.raw` there, and older
tasks left `bootable.qcow2`. They are gitignored, so `git status` never shows them. On
2026-11-15 the main checkout held a three-month-old 8.9G `bootable.raw` and an 8.1G
`bootable.qcow2` while `/var` was at 98%, and clean-cache, which only searched `/var/tmp`
then, reported 67MB to reclaim. Tracked files are never touched. The same age gate
applies, and a disk counts as in use, and is skipped, when any of these holds:
- its absolute path is in a process's cmdline;
- a process holds it open, or it backs a loop device;
- a process whose cwd is the disk's directory runs `generate-disk`, `boot-vm` or qemu, or
  names the file.

The last check exists because `boot-vm` passes qemu a relative `file=bootable.raw`, and
`generate-disk` copies the image for minutes before `bootc install` attaches the loop
device. Size these files with `du`, not `ls`. They are sparse, so `ls` shows the 30G
apparent size. `generate-disk` now creates them with `truncate -s`. It used `fallocate`
until 2026-11-15, which reserved all 30G before the install started.

`--min-age 0` is needed because the default `24` skips VM scratch that is only minutes
old, which is exactly what the previous round left. The open-in-a-running-process guard
still protects a VM that is still up. Stop any `iso-boot-live` VM first: `e2e_monitor
<sock> quit` from `scripts/e2e-lib.sh`. clean-cache also refuses to run while a
`buildah` or `bst` process is live. A verify script that was interrupted mid-`build-iso`
can leave its `buildah from oci-archive:…` running. Check with `pgrep -af buildah` and
end that process first.

## Fish vendor_conf.d load order

Fish loads files in `vendor_conf.d` (and `conf.d`) **alphabetically**. Tools that depend on mise being activated must come after mise's own activation script.

The mise fish integration installs as `vendor_conf.d/mise.fish`. Any conf file that needs mise on `$PATH` must sort **after** `mise.fish` alphabetically. Use a numeric prefix to guarantee order:

```
vendor_conf.d/01-mise.fish   ← mise activation
vendor_conf.d/some-tool.fish ← loads after, mise already active
```

`elements/core/mise.bst` installs mise's fish integration to `vendor_conf.d/01-mise.fish` so any tool conf sorting after `01-` sees a fully initialised mise environment.

Other krytis-owned files in that directory: `ssh-agent.fish`
(`elements/config/ssh-agent-env.bst`, exports `SSH_AUTH_SOCK` — see
`docs/skills/desktop.md` § SSH agent). It needs no ordering guarantee, so it
carries no numeric prefix.

**Known limitation:** fish [fish-shell/fish-shell#8553](https://github.com/fish-shell/fish-shell/issues/8553) — `vendor_conf.d` load order is not guaranteed to be stable across all fish versions. The numeric prefix is a best-effort workaround; the issue is still open as of 2026-10-11, so there is no complete fix yet.

## ISO build task (`mise run build-iso`)

This section is fisherman's ISO. The second, seed-and-migrate ISO (`mise run build-live-iso`, #1939) has its own skill file: [`live-iso.md`](live-iso.md).

`mise/tasks/build-iso` builds the ISO entirely from this repo — no sibling checkout and no `just` recipes. The pipeline was ported from dakota-iso, which is a `just` project (`just container <target>`, `just iso-sd-boot <target>` — see [`dakota-iso.md`](dakota-iso.md)); krytis has no `Justfile`. It runs three steps in order:

1. **`live/iso-tools/Containerfile` → `localhost/iso-tools:latest`** — the Fedora-based toolchain container for the binaries freedesktop-sdk has no component for (see § Tool sourcing below).
2. **`live/Containerfile` → `localhost/krytis-installer`** — the live environment image (initramfs rebuild, `liveuser`, flatpaks, `configure-live-krytis.sh`, `recipe.json`). `mise run iso-container-build` builds exactly this, standalone, for iterating on the live env without a full ISO assembly; `build-iso` issues the same `podman build` itself so it can pass the payload ref it has just resolved.
3. **`scripts/iso-sd-boot.sh`** — the assembly engine. Exports the payload image to an oci-archive, preps it (`live/iso-tools/payload-prep.sh`, skipped entirely when sealed), converts it to a gzip OCI layout (`<target>-payload-layout`), writes the `media-input.json` receipt into the live rootfs, writes `<target>-rootfs.sfs` + `<target>-boot-files.tar`, then hands all three to `live/src/build-iso.sh`, which builds the systemd-boot ESP image (mtools/dosfstools) and the hybrid ISO (`xorriso -as mkisofs`, `implantisomd5`), grafting the layout at `/OCI`.

Flags are resolved by the task and handed to `iso-sd-boot.sh` as environment (`TARGET`, `OUTPUT_DIR`, `WORKDIR`, `DEBUG`, `INSTALLER_CHANNEL`, `COMPRESSION`, `PAYLOAD_SEALED`, `PAYLOAD_REF`, `ISO_TOOLS_IMAGE`):

| Flag | Effect |
|---|---|
| `--output-dir <dir>` | ISO plus intermediates; default `output/`. Made absolute before the script sees it — the script runs with its own cwd. |
| `--workdir <dir>` | Squashfs root staging; defaults to `--output-dir`. XFS or BTRFS recommended: the script prints a `findmnt` hint otherwise, and the overlay shortcut for the squashfs root only runs on xfs/ext4 (else `cp -a`). |
| `--compression fast\|release` | `fast` = zstd level 3, 128K blocks; `release` = level 15, 1M blocks. |
| `--debug` | `DEBUG=1` — sshd enabled in the live session. Not for production, but the install tests need it (see [`krytis-live-config.md`](krytis-live-config.md) § DEBUG ISOs need an sshd drop-in). |
| `--sealed` | Embed the signed-UKI image as the offline payload: the payload ref becomes `ghcr.io/starlit-os/krytis:sealed` (so `recipe.json`'s `targetImgref` follows the sealed stream — pointing it at `:latest` would make the first `bootc upgrade` replace the signed boot chain, #371), `PAYLOAD_SEALED=1` makes the embed byte-identical, and the output is renamed `krytis-live-sealed.iso`. `./scripts/ensure-sealed-image.sh` runs first. The live *environment* stays unsigned either way — sealing concerns the payload only. |
| `--payload-image <ref>` | `--sealed` only (errors out otherwise): embed an already-built image as-is instead of `localhost/krytis:sealed`, never re-sealing it. Use the published ref for release validation, where local bits wearing the published name would prove nothing. |

Artifacts land in `OUTPUT_DIR`: `output/krytis-live.iso`, or `output/krytis-live-sealed.iso` for `--sealed` (`iso-sd-boot.sh` always writes `${TARGET}-live.iso`; the task renames afterwards). The intermediates — `krytis-rootfs.sfs`, `krytis-boot-files.tar`, `krytis-payload*.oci.tar`, `krytis-payload-layout/` — are cleaned up by the script's EXIT trap. Every build ends by running `mise/tasks/verify-iso-payload`. It checks every blob of the ISO's `/OCI` layout against its digest and size (`scripts/iso-oci-layout.py`), that the squashfs's `media-input.json` receipt pins that layout, and that the baked installer `recipe.json`'s `image`/`imgref`/`targetImgref` equal the receipt's `image` with no `local_imgref` (#1248, #1479; `dakota-iso.md` § The ISO's embedded payload and the installer's `local_imgref` are set independently). A sealed build also asserts that the layout's config digest is the expected image ID. An unsealed build runs it with `--names-only`, because `payload-prep.sh` re-commits an unsealed payload, so its ID can never match (#1261).

### The payload is resolved by tag — a missing local tag embeds a stale image silently

`iso-sd-boot.sh` takes the payload ref from `PAYLOAD_REF`, or from `<target>/payload_ref` (`krytis/payload_ref` = `ghcr.io/starlit-os/krytis:latest`) when that is unset, and runs `podman save --format oci-archive` on that **exact** ref. It knows nothing about `localhost/krytis:latest`, so without a matching local tag the save either fails outright or, worse, silently picks up a stale `ghcr.io/starlit-os/krytis:latest` left over from an earlier `mise push`/`podman pull` and embeds an old image with no error at all.

`build-iso` therefore gates on `podman image exists` (failing fast with "run `mise build`" / "`mise run seal-uki`" in the message) and re-tags on every run, so the ISO always embeds what this checkout most recently produced:

```bash
podman tag localhost/krytis:latest "$(cat krytis/payload_ref)"        # default
podman tag localhost/krytis:sealed ghcr.io/starlit-os/krytis:sealed   # --sealed
```

Two consequences worth knowing:

- The live environment is built `FROM` a **`localhost/`** ref (`SOURCE_IMAGE`), not from the payload ref, because a multistage `podman build` re-pulls a registry-named base image even when it is already in local storage (containers/podman#27197) — which would silently undo the tag above and build both the live env and the payload from the registry. See `live/Containerfile`'s `SOURCE_IMAGE` note.
- `iso-sd-boot.sh` runs `podman rmi` on the payload ref once it has exported the oci-archive, to reclaim ~7 GB before the squashfs step. With `--payload-image <published-ref>` the source and the tag are the same object, so `build-iso` aliases it to `localhost/krytis:iso-payload` for the build and restores the tag afterwards — otherwise the build would delete exactly what `verify-iso-payload` needs to compare against.

### Tool sourcing — designed to run on Krytis itself

Krytis is immutable with no package manager, so the build runs with only the tools baked into the image (dev-tools stack) or managed by mise — **plus one container**:

| Tool | Source |
|---|---|
| `podman`, `skopeo` | `stacks/bootc.bst` (already in image) |
| `mksquashfs`, `mtools`, `mkfs.fat`, `rsync` | `stacks/dev-tools.bst` (fdsdk components: squashfs-tools, mtools, dosfstools, rsync) |
| `buildah`, `xorriso`, `implantisomd5` | **iso-tools container** (`live/iso-tools/Containerfile`) |

Those last three have **no freedesktop-sdk component**, so `build-iso` builds the Fedora-based `iso-tools` container and passes `ISO_TOOLS_IMAGE` (default `localhost/iso-tools:latest`; override the tag with `ISO_TOOLS_IMAGE=… mise run build-iso`). `iso-sd-boot.sh` then routes only those steps through `podman run`:

- **Payload prep** (multi-step `buildah from→copy→commit`) runs as one `podman run` of `live/iso-tools/payload-prep.sh` — a single invocation, or the buildah working container would not survive between commands.
- **ISO assembly** passes `XORRISO`/`IMPLANTISOMD5` as `podman run …` command overrides to `live/src/build-iso.sh`; mtools/dosfstools/tar/truncate still run on the host. `OUTPUT_DIR` is bind-mounted at the same path inside the container so `TMPDIR` and the output ISO path resolve identically on both sides.

With `ISO_TOOLS_IMAGE` unset, `iso-sd-boot.sh` falls back to plain host binaries — the path for a mutable, rootful host. `mise run build-iso` cannot select it: its `${ISO_TOOLS_IMAGE:-localhost/iso-tools:latest}` default also applies to an empty export, so the host-binary path means invoking the script directly (recipe at the end of § Status).

### Rootless gotchas (verified building on Krytis itself)

Krytis runs **rootless** podman. Three things this breaks compared with a rootful CI host, all handled in `scripts/iso-sd-boot.sh` and `live/iso-tools/payload-prep.sh` — keep them when touching either:

1. **Don't bind-mount the host's container storage into the tools container.** Rootless storage lives under `$HOME`, not `/var/lib/containers/storage`, and the nested userns can't take the storage lock (`storage.lock: permission denied`). Instead `iso-sd-boot.sh` does `podman save --format oci-archive` of the payload on the host first, and payload-prep reads it with `buildah from oci-archive:` — transport-clean, works rootless and rootful.
2. **Force `STORAGE_DRIVER=vfs` for the payload-prep container.** The container rootfs is on overlayfs; buildah's default overlay driver can't stack on overlayfs without fuse-overlayfs (`'overlay' is not supported over overlayfs`). vfs has no such constraint (costs disk, ~2× the payload).
3. **The squashfs assembly's overlay mount falls back to `cp -a`** when rootless overlay isn't available — slower but works; no action needed.

### Variant config gotcha

`live/Containerfile`'s default source image is `ghcr.io/${REGISTRY}/${TARGET}:${TAG}` — it prepends `ghcr.io/` itself. So `krytis/registry` is the **org only** (`starlit-os`). A `ghcr.io/`-prefixed value produces the malformed `ghcr.io/ghcr.io/...` ref and the payload export fails with "image not known".

**Kernel cmdline label must match the volume label.** The volume label comes from `build-iso.sh`'s `--label` (`KRYTIS_LIVE`, read from `krytis/live_label`) and every boot entry interpolates the same `${LABEL}`. It used to be a hardcoded literal in the boot entries (`root=live:LABEL=DAKOTA_LIVE`, inherited from the upstream pipeline this was ported from) while the volume label came from the flag: the mismatch made dmsquash-live search for a non-existent label and **hang to a black screen** — no error, in QEMU/Boxes and on bare metal. If you add a variant, set `live_label` and confirm the boot entries reference it. The krytis cmdline also carries `console=tty0` (so boot renders on a display, not just serial) and `rd.shell rd.info loglevel=7` (verbose + emergency shell on initramfs failure instead of a silent hang).

### The offline payload is an OCI layout on the ISO, bound by `media-input.json` (#1479)

`iso-sd-boot.sh`'s `_ns_build_squashfs` converts the prepped payload archive to an OCI image layout with `skopeo copy --dest-compress --dest-compress-format gzip oci-archive:… oci:<OUTPUT_DIR>/krytis-payload-layout:<ref>`, run inside `localhost/krytis-installer` so the host needs no skopeo. `live/src/build-iso.sh --oci-layout` grafts that directory onto the ISO 9660 tree at `/OCI` (`xorriso -graft-points`, no copy). The layout is **not** in the squashfs: tuna-os/fisherman only accepts a layout on a read-only filesystem, and the live root is an overlay with a writable upper layer. dmsquash-live mounts the ISO itself read-only at `/run/initramfs/live`, so the live system sees the layout at `/run/initramfs/live/OCI`. The same script writes `/etc/bootc-installer/media-input.json` into the squashfs root, naming that path and pinning the layout's manifest and config digests. The full contract is in [`krytis-live-config.md`](krytis-live-config.md) § fisherman requires a media-input.json receipt and a read-only OCI layout on live media.

gzip because `podman save` writes uncompressed layers. Recompressing changes the layer digests but not the diff_ids or the config, so the image ID, and a sealed UKI's composefs digest, are unchanged; `verify-iso-payload` checks the config digest.

**The OCI layout costs about 1.8 GB of ISO size.** Measured 2026-11-02 with `--compression fast`: the sealed ISO built around `26.08.202611011748-sealed` came out at 7.3G, with a 3.9G squashfs and a 3.24 GiB gzip layer. A pre-#1479 sealed ISO built the same day around `26.08.202610111750-sealed` came out at 5.5G. The payload versions differ, so the figure is approximate. The cause is deduplication: the live root is built from the same OS as the payload, and `mksquashfs` stores identical files once. A VFS store kept the payload's files as files, so most of them deduplicated against the live root for free. An OCI layer is one opaque gzip blob, so nothing does. fisherman accepts only a layout, so this cost comes with the contract. Recompressing the layer with zstd might win some of it back, but that hasn't been measured or install-tested.

Until #1479 the payload was a **vfs** `containers-storage` (`driver = "vfs"`, `/var/lib/containers/storage`) inside the squashfs, staged in a `CS_STAGING` bind mount, reached through a live `/etc/containers/storage.conf` with a separate `graphroot` (`storage-live`, to dodge a containers/storage read-only-lock trap, containers/podman#9852) and `additionalimagestores`, and found by a `containers-storage:` `local_imgref` in `recipe.json`. tuna-os/fisherman eecb1106 (tuna-os/fisherman#393) made a receipt mandatory on live media, and with a receipt fisherman does no offline-store discovery at all, so the store, the live `storage.conf` and the lock trap are gone. Before that, until #1247, there was also an overlay-driver branch chosen by a `live/src/<variant>/composefs` file (`dakota-iso.md` § `cat f | tr -d … || echo default` loses its default without pipefail).

What still encodes the old layout: `live/iso-tools/payload-prep.sh` injects a vfs `storage.conf` into **unsealed** payloads. That file no longer serves the live session; it only reaches the installed unsealed system (see [`krytis-live-config.md`](krytis-live-config.md) § Sealed (UKI) payloads must be embedded byte-identically, the aside).

The vfs store also made `bootc update` on an installed system print `User-selected graph driver "overlay" overwritten by graph driver "vfs" from database` (non-fatal). Whether an install from the OCI layout still prints it has not been checked yet.

### Status

`mise run build-iso --debug` produces `output/krytis-live.iso` (~4 GB, volume label `KRYTIS_LIVE`, protective MBR + GPT) on rootless Krytis. Boot and install testing is in-repo too — the image ships headless QEMU and secure-boot-capable OVMF (`dev/qemu.bst`, `dev/ovmf.bst`, both via `stacks/dev-tools.bst`):

| Task | What it does |
|---|---|
| `iso-boot-live` | Boots a live ISO in QEMU and waits for SSH |
| `iso-boot-installed` | Boots the fisherman-installed disk (phase 3 of an e2e run) |
| `iso-verify-boot` | Asserts the installed system reaches `Graphical Interface` on the serial console (phase 4) |
| `iso-e2e-test` | Orchestrates the three above; internal helper — `--install-only` stops after the install |
| `iso-install-test` | Full ISO → fisherman → disk install, then the boot verdict via `boot-test` (`--secure`, `--expect-fail` for the negative secure-boot test) |
| `luks-install-test` | Same, installing to an encrypted root and answering the passphrase prompt (#473) |
| `tpm-install-test` | Boots the live ISO with swtpm and fails if the installer's probe would offer TPM2 (#1276; `--probe-only` stops there), then installs with the GUI's former TPM default (`tpm2-luks-passphrase`), boots the same disk twice and reports what fisherman's first-boot TPM2 enrollment did. `--expect <outcome>` makes that half a gate; `--reuse-disk <img>` reboots a kept install |
| `mkfs-reformat-test` | Boots the live ISO, `luksFormat`s the VM disk, runs fisherman's `mkfs.btrfs -f -L root` on it, and fails if the LUKS signature survives, i.e. if `blkid` or a plain `mount` still sees `crypto_LUKS` (#1294). Takes about a minute. Exit 2 means the VM disk didn't take the discard path, so the run proved nothing |
| `esp-update-test` | Takes the encrypted disk `luks-install-test --keep` leaves, puts an older systemd-boot (from `--old-image`) on a copy's ESP, boots it once with `boot-test --reuse-disk --in-place --luks-passphrase`, and fails unless both loader paths are back to the image's own binary. This is the gate for `config/esp-automount.bst` (#1328; see [`secure-boot.md`](secure-boot.md) § The ESP's systemd-boot is updated by systemd, not bootc). About a minute |

Their scratch paths are fixed rather than temp-dir'd, so a failed run leaves them for inspection: `/var/tmp/krytis-install.img` (install target), `/var/tmp/krytis-scratch.img` (the live VM's `/var/tmp`), `/tmp/krytis-qemu-{live,installed}.sock` (HMP monitors), `/tmp/krytis-qemu-{live,installed}-serial.log`, and `/var/tmp/krytis-qemu-{live,installed}-vars.fd` (writable OVMF varstores).

**`iso-boot-live` reuses `/var/tmp/krytis-install.img` if it exists**: it only creates the disk when the file is absent. A disk left there by an earlier run is installed over, not replaced. That once hid a real bug: after an encrypted install, an unencrypted `iso-install-test` on the same file failed inside fisherman with `remounting root partition after retagging: … unknown filesystem type 'crypto_LUKS'` (#1282, #1294). The cause was btrfs-progs' `mkfs.btrfs` losing its signature-wiping zeroes to its own discard, and the fix is carried in `elements/overrides/btrfs-progs.bst`; see [`krytis-live-config.md`](krytis-live-config.md) § A reinstall over an encrypted disk kept the old LUKS headers. Reuse still means a run doesn't start from a blank disk, so before a run that matters, move any disk you want to keep off that path (`tpm-install-test --keep` moves its disk to `/var/tmp/krytis-tpm-install-kept.img`).

For a one-off build on a **mutable** dev host instead, install the tools directly (e.g. CachyOS: `sudo pacman -S --needed mtools xorriso squashfs-tools isomd5sum buildah`) and drive the assembly script yourself — `mise run build-iso` always sets `ISO_TOOLS_IMAGE`, so the host-binary path is only reachable by calling the script:

```bash
mise run iso-container-build                                   # localhost/krytis-installer
podman tag localhost/krytis:latest "$(cat krytis/payload_ref)" # what iso-sd-boot.sh saves
TARGET=krytis OUTPUT_DIR=output bash scripts/iso-sd-boot.sh    # ISO_TOOLS_IMAGE unset
```

## `mise which X` and whatever `X` resolves to on your PATH can be different binaries

A CI step calling `pass-cli test` failed with `unrecognized subcommand 'test'` after I
had read that subcommand straight out of `pass-cli --help` on this machine. Both
statements were true at once:

```
$ pass-cli --version                 # what answered on PATH
Proton Pass CLI 2.2.3 (38ff599)      #   -> has `test`
$ mise which pass-cli
~/.local/share/mise/installs/pass-cli/2.2.4/pass-cli
$ curl -sL "$(locked url from mise.lock)" -o pc && ./pc --version
Proton Pass CLI 2.2.4 (84323b8)      #   -> login/logout/info, NO `test`
```

`mise.toml` pinned 2.2.4 at the time and `mise.lock` names the exact asset, so **CI got 2.2.4 while a
stray 2.2.3 answered locally**. Upstream had removed the subcommand between those
releases. Nothing in the local session hinted at the mismatch: the help output was
perfectly valid, just for the wrong version.

**Rule: verify a tool's CLI surface against the pinned artifact, not against whatever
answers in your shell.** For a locked tool that is one command:

```bash
URL=$(grep -A6 '\[tools.<name>."platforms.linux-x64"\]' mise.lock | grep -oP '^url = "\K[^"]+')
curl -sSfL "$URL" -o /tmp/probe && chmod +x /tmp/probe && /tmp/probe --help
```

`mise which` is necessary but not sufficient — it tells you what mise *would* run, not
what your PATH does. When a CI step depends on a subcommand or flag existing, prefer a
call the tool cannot plausibly drop (or none at all: a command that already exits
non-zero on failure needs no separate probe).

## `/usr/bin/date` here is uutils, not GNU — and uutils is more permissive

Sibling trap to the PATH-shadowing entry above, and a nastier one: the command name
is identical, the binary is a *different implementation*, and the local one accepts
input the CI one rejects. This workstation runs CachyOS, which ships
[uutils coreutils](https://github.com/uutils/coreutils) as `/usr/bin/date`:

```
$ date --version
date (uutils coreutils) 0.8.0     # runners: date (GNU coreutils) 9.7
```

`scripts/ensure-sealed-image.sh` fed `podman inspect --format '{{.Created}}'` — Go's
`time.String()` rendering — straight into `date -d`. Both halves of the divergence:

```bash
$ date -d '2026-08-02 16:21:14.125718274 +0000 UTC' +%s    # uutils, locally
1785687674
$ podman run --rm debian:stable-slim \
    date -d '2026-08-02 16:21:14.125718274 +0000 UTC' +%s  # GNU, as in CI
date: invalid date '2026-08-02 16:21:14.125718274 +0000 UTC'
```

That trailing ` UTC` after a numeric offset is what GNU refuses. Publish run
30754171738 died on it 20 minutes in, having passed every local test — because
**no amount of testing on this machine can see the bug.** krytis's own image also
ships uutils (`date (uutils coreutils) 0.9.0`), so even `podman run` against the
product reproduces the permissive behaviour; you need a genuinely GNU userland
(`debian:stable-slim` is the cheapest) to test what CI does.

Two rules:

1. **Never parse a Go template rendering.** `podman inspect --format json` marshals
   `time.Time` as RFC3339Nano regardless of podman version, and every date
   implementation agrees on it. Prefer `--format json` piped to `python3` over
   `--format '{{.Field}}'` piped to a text tool, for any machine-consumed value.
2. **When a shell builtin-ish coreutils tool does input parsing, assume the two
   implementations disagree.** `date -d`, and anything else accepting free-form
   input, must be validated against GNU before it reaches CI.

Same family, third variant: the podman **storage driver** differs too. Locally it is
native kernel overlayfs (`overlay` on btrfs); on the runners rootless podman falls
back to **fuse-overlayfs**, which does not implement `O_TMPFILE` — breaking
`bootc container ukify` in CI only. See `docs/skills/secure-boot.md` § ukify's temp
repo needs a `/var/tmp` that supports `O_TMPFILE`. Check with:

```bash
podman info --format '{{.Store.GraphDriverName}}'
```

## A task that installs a user unit runs a copy, not the checkout

`mise run swap-eval-sampler:install` (#510) writes `krytis-swap-eval-sample.service` to
`~/.config/systemd/user/`, enabled for `default.target`. It replaced asking people to run
`swap-eval sample --detach` after every boot. That instruction went unfollowed for weeks
at a time on both machines, and a boot nobody remembered to sample left no data at all.
Two details are easy to get wrong when writing a task like this:

- **`ExecStart=` must not point into the checkout.** Agents run tasks from worktrees
  under `krytis.worktrees/`, and `mise run prune-worktrees` deletes them after merge. A
  unit whose `ExecStart=` names `$(readlink -f "$0")` keeps working until the next login
  after the prune, then fails, and only `journalctl --user` shows it. The install task
  copies the script to `~/.local/share/krytis/swap-eval/` and the unit runs that copy.
  `swap-eval-sampler:status` compares the copy with the checkout and says when to
  re-run `install`.
- **Guard against a second writer.** `sample` appends to one log per boot, so an
  installed unit plus a leftover `sample --detach` transient unit interleave rows and
  `summary` counts their hours twice. `install` stops the transient unit. `sample`
  refuses to start while the installed unit is active, unless `SWAP_EVAL_UNIT=1` is set,
  which only the unit's own `Environment=` sets.

A user unit runs from the first login of each boot, not from boot itself, unless
`loginctl enable-linger` is on. For desktop measurements, that is the window that
matters.

## `awk … /proc/[0-9]*/status` dies when a process exits mid-read

A glob over `/proc/<pid>/` is a snapshot. Any process that exits before awk reaches its
file, including the short-lived children of the task's own command substitutions, leaves
a path that cannot be opened. gawk (`/usr/bin/awk` on krytis) treats an unopenable
command-line file as **fatal**: it prints `fatal: cannot open file`, exits 2 and never
runs `END`. `2>/dev/null` hides the message but not the exit. Under `set -euo pipefail`,
the `$(…)` that runs it then kills the whole task.

The race is timing-dependent. `swap-eval sample` (#510) passed in the foreground and
then died on its first row when run as a `systemd-run --user` unit. Skip such files
explicitly:

```bash
gawk 'BEGINFILE { if (ERRNO != "") nextfile } … END { … }' /proc/[0-9]*/status
```

`BEGINFILE` is gawk-only, so call `gawk` by name. Appending `|| true` is not a fix,
because the missing `END` output is lost either way.

## `echo "$big" | grep -q` under pipefail can report a real match as no match

`grep -q` exits as soon as it finds a match. If `echo` is still writing, its next write
gets SIGPIPE, so the pipeline's status is 141 under `set -o pipefail`, and `if` takes the
"no match" branch. It only happens when the text is bigger than the pipe buffer and the
match comes early, so a test passes on short logs and then times out on a long one.
dakota-iso's installed-system test (`febc6e5d`, mined 2026-11-15) reported a boot timeout on
a system that had booted.

`mise/tasks/iso-verify-boot` had the pattern four times on its serial log, which
`scripts/iso-install-fisherman.sh`'s `rd.info systemd.journald.forward_to_console=yes`
makes large; #1622 switched it to here-strings. Reproduced locally with a 2 MB log and the
match on line 1: `echo "$LOG" | grep -q` missed 20 times out of 20 under pipefail, and
`grep -q … <<<"$LOG"` missed none. `mise/tasks/docs-links` was next in line. Its § check piped
each target's anchor list through `grep -qF`, and `bst.md`'s list was ~63 KB against a
64 KiB pipe buffer, so it now uses a bash `[[ … == *"$key"* ]]` test. Use a here-string,
or grep the file directly:

```bash
if grep -qE 'login:' <<<"$LOG"; then …      # no writer process to kill
if grep -qE 'login:' "$SERIAL"; then …      # better, when the text is in a file
```

The same goes for `cmd | grep -q` whenever `cmd` can produce more than a pipe buffer
(64 KiB on Linux) of output.

