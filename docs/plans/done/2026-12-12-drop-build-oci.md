# Drop `build-oci` from `image.bst` (#2078)

Parent: #2054. Evidence: [#2068 findings](https://github.com/starlit-os/krytis/issues/2068#issuecomment-7655845080).

**Gates:** this changes OCI assembly (AGENTS.md Breakage Gate) and the path that carries the
setuid bits and file capabilities (Security Gate). The owner asked for it to be implemented
after review. The PR is opened as a draft, and merging stays with the owner.

## Why

`oci/krytis/image.bst` ends with `build-oci`, which turns `/layer` into a single 6.8 GB
uncompressed OCI layer inside the BuildStream sandbox:

- 80 s on melog, an estimated ~2m50 on krytis-vps;
- buildbox then captures a 14.5 GB output (`/layer` plus the OCI dir), about 27 s on melog
  and ~1 min on the VPS;
- every image change pays this: cache-warm, publish when it builds the top itself, and every
  local `mise run build`;
- melog's local CAS hit `OutOfSpaceException` during this capture with 55 GB free on `/var`.

## The constraint that shapes the design

The BuildStream CAS stores one mode bit per file (executable or not), no owner and no xattrs.
`bst artifact checkout --tar` emits files as 0644/0755, directories as 0755, owner 0:0, mtime
1321009871. Checked: `core/sudo-rs.bst` runs `chmod 4755` on `/usr/bin/sudo`, but its
artifact checks out as `-rwxr-xr-x` (`buildstream/storage/_casbaseddirectory.py`
`export_to_tar`).

Today the real metadata survives only because `build-oci` reads it from the live sandbox
filesystem, with `LD_PRELOAD=fakecap.so` answering `listxattr`/`getxattr` from `FAKECAP_DB`.
As of 2026-12-12, `localhost/krytis-input:latest` (from `podman unshare` + `find`/`getfattr`
over the mounted image) carries:

| Metadata | Count | Paths |
|---|---|---|
| setuid 4755 | 12 | `sudo su passwd pkexec mount umount fusermount3 unix_chkpwd chage chfn gpasswd newgrp` (all `/usr/bin`) |
| 0400 / 0600 | 5 | `/etc/{shadow,shadow-,gshadow,gshadow-}`, `/etc/.pwd.lock` |
| `security.capability` | 2 | `/usr/bin/newuidmap`, `/usr/bin/newgidmap` |
| non-root owner, non-0755 dir, hardlink, other xattr | 0 | — |

So a plain rootfs artifact would ship a broken image: no setuid `sudo`, a world-readable
`/etc/shadow`, and no caps on `newuidmap`. The metadata has to be recorded inside the sandbox
and re-applied outside it.

## Design

1. **`image.bst` writes the root filesystem, not an OCI layout.**
   - Set `variables: install-root: /layer`. `filesystem.bst` is already staged at `/layer`,
     so the artifact becomes the fixed-up tree itself, and the CAS dedups every unchanged
     file against `filesystem.bst`'s artifact instead of storing a fresh 6.8 GB tar blob.
   - Drop the `build-oci` command and the `components/oci-builder.bst` build-dependency.
   - Every other command stays as it is, in the same order (`docs/skills/bst.md` § OCI
     script assembly order).
2. **`image.bst` records the metadata the CAS drops.**
   - A new last command runs `files/oci-metadata/oci-metadata-dump.py /layer` under the same
     `LD_PRELOAD`/`FAKECAP_DB` environment.
   - It writes `/layer/.krytis-oci-metadata.tsv`, a TSV of path, type, mode, uid, gid and
     hex-encoded xattrs.
   - It lists every entry the CAS cannot represent:
     - a regular file whose mode isn't 0644/0755;
     - a directory whose mode isn't 0755;
     - any entry with a non-zero uid or gid;
     - any entry with xattrs.
   - It uses the same calls `build-oci` uses (`os.lstat`, then `os.listxattr`/`os.getxattr`
     with `follow_symlinks=False`), so fakecap answers them the same way.
   - It **fails the build** on an entry type the CAS cannot carry at all (device, FIFO,
     socket) and on a regular file with more than one link. Today there are none, and
     `build-oci` would have written hardlinks that the checkout no longer can.
3. **`load-image` builds `krytis-input` outside BuildStream, deterministically.**
   - **Why not `podman import`:** it stamps the current time into the image config, and
     podman 6.2.1 has no option to fix it. Importing the same tar twice gives the same layer
     digest but different image IDs (entrapta's review on melog: `6f8a8032…` vs `2c87c438…`).
   - **`scripts/oci-assemble.py` writes an OCI image layout itself.** It reads
     `bst artifact checkout --tar - oci/krytis/image.bst` on stdin and writes a layout
     directory.
     - **The manifest comes first or the run fails.** It requires `./.krytis-oci-metadata.tsv`
       as the first non-directory member (`export_to_tar` sorts each directory and recurses
       depth-first, so a dot-named root file always comes first). It reads the manifest and
       doesn't pass it on.
     - It rewrites mode, uid and gid, and adds `SCHILY.xattr.*` PAX headers for every listed
       path. Values are raw bytes carried through `surrogateescape`, the same encoding
       `build-oci` uses.
     - It fails if any manifest path never appears in the stream, or if its type differs.
     - It writes the uncompressed layer blob and hashes it on the way.
     - The config fields match what `build-oci` writes: `created` from `SOURCE_DATE_EPOCH` (1321009871), and a history entry with no timestamp; `architecture`, `os`, the `Labels`
       (`containers.bootc=1`, `com.github.containers.toolbox=true`,
       `org.opencontainers.image.source`, `org.opencontainers.image.url`); and history
       comment `Import Krytis layer`.
     - The config, manifest and `index.json` are canonical JSON (`sort_keys`, compact
       separators).
   - **Proved with a fixture** (2026-12-12): one hand-built layout copied into rootless
     storage twice, 2 s apart, gave the same image ID `9e2e9327…` both times.
     - The copies were made with `skopeo copy oci:<dir> containers-storage:…` and with
       `podman pull oci:<dir>`.
     - `Created` was `2011-11-11 11:11:11`, the file kept mode 4755, and `getcap` showed the
       real `newuidmap` capability blob (20 bytes containing NULs) as `cap_setuid=ep`.
     - `load-image` uses `podman pull oci:<dir>`, so no new tool is needed on CI.
   - **The layout directory is temporary.** It goes under whichever of `/var/tmp` and
     `${XDG_RUNTIME_DIR}` has more free space, with an `EXIT` trap to remove it. It holds
     6.8 GB, the same as the OCI dir `build-oci` writes inside the sandbox today.
   - **Failure is atomic.** It pulls the layout, tags the image `localhost/krytis-input:load-$$`,
     and moves `localhost/krytis-input:latest` to it with `podman tag` only after every step
     has succeeded. Then it removes the temporary tag and writes `.load-image-state`. A
     failure anywhere leaves the previous `latest` tag and state file untouched.
   - **Cache invalidation covers the host side.** The BuildStream key no longer covers how
     the image is assembled, so:
     - `.load-image-state` records the `image.bst` key **and** the sha256 of
       `scripts/oci-assemble.py`; a change to either reloads;
     - `scripts/oci-assemble.py` is added to load-image's `#MISE sources`;
     - it is also added to `IMAGE_INPUTS` in `mise/tasks/generate-image-version`, so a change
       to it moves the image version.
4. **Nothing downstream changes.** `lint`, the image gates, `seal-uki`, `chunkify`, `push` and
   publish all start from `krytis-input` or `krytis:latest`. Grepping `krytis-input` and
   `artifact checkout` across `mise/`, `scripts/` and `.github/` finds no other consumer of
   the `image.bst` artifact as an OCI layout.

### Alternatives considered

- **Re-apply the metadata in the Containerfile** (`RUN chmod/setcap` in the `base` stage).
  Rejected: anything that uses `krytis-input` without going through the Containerfile would
  silently get an image without setuid or caps. Putting it in the import keeps `krytis-input`
  identical to today's.
- **`podman import`.** Rejected after review: it puts the current time into the config, so
  the image ID changes on every load, and podman 6.2.1 has no option to fix the timestamp.
  The cost of the chosen path is a 6.8 GB temporary layout directory.
- **Keep `build-oci` but make it cheaper.** It hashes and copies every file in Python. That's
  freedesktop-sdk code, and it would still need the 14.5 GB capture.

## Steps

- [x] 1. `files/oci-metadata/oci-metadata-dump.py`, with a unit test on a temp tree:
  - chmod 4755, 0400 and 0700 entries;
  - a fake `security.capability` set through a stub getxattr;
  - a FIFO and a hardlink, which must make it fail.
- [x] 2. `scripts/oci-assemble.py`, with unit tests:
  - a manifest-first stream applies mode, owner and xattrs;
  - a **binary xattr round trip**: a value with NUL and non-UTF-8 bytes survives dump, then
    manifest, then PAX header, then storage, byte for byte;
  - it fails when the manifest isn't first, when a listed path is missing, and when a type
    doesn't match;
  - two runs on the same input give byte-identical layouts (same config, manifest and layer
    digests);
  - the manifest file is absent from the layer.
- [x] 3. `image.bst`: set `install-root: /layer`, drop `build-oci` and `oci-builder.bst`, and
  add the dump command. `load-image`: switch to the assemble pipeline, with the temporary
  ref and promote-on-success, and the new state contents. Add the assembler to
  `#MISE sources` and to `IMAGE_INPUTS`.
- [x] 4. **load-image behaviour tests**, as `mise run load-image-test` (fixture-sized, no full
  build):
  - changing only `scripts/oci-assemble.py` triggers a reload;
  - an unchanged key and assembler hash skips;
  - a manifest mismatch late in the stream exits non-zero, leaves `latest` and
    `.load-image-state` as they were, and leaves no temporary tag or layout directory behind.
- [x] 5. **Equivalence check.** This is the acceptance gate, run under `heavy-lock` on melog.
  - Build `origin/main`'s `krytis-input` and this branch's, with the **same pinned
    `include/image-version.yml`**, so `oci/os-release` is identical.
  - Add `scripts/oci-layer-diff.py`, which compares two images' layers member by member:
    path, type, mode, uid, gid, size, mtime, link target, xattrs and content sha256.
  - It must report only the PAX `freedesktopsdk.checksum.sha256` header, which `build-oci`
    adds and the assembler doesn't. It also asserts that `.krytis-oci-metadata.tsv` is absent
    from **both** layers.
  - Wrap it as `mise run oci-layer-diff <old> <new>`, so a human can repeat it.
  - Compare the complete `getcap -r` output of both mounted images. It must be identical.
  - Compare the image configs (`podman inspect`): labels, architecture, os, created,
    history, Env and Cmd.
- [x] 6. Gates:
  - `mise run build` (lint and all image gates);
  - `mise run boot-test`;
  - in the booted VM: `sudo -n true` fails with a password prompt rather than "must be owned
    by uid 0 and have the setuid bit set", `getcap /usr/bin/newuidmap` shows
    `cap_setuid=ep`, and `stat -c %a /etc/shadow` shows `400`;
  - `mise run seal-uki` and `mise run chunkify` succeed on the new image.
- [x] 7. Reproducibility:
  - two `load-image --force` runs of the same commit must give the same image ID;
  - two `seal-uki` runs must give the same sealed-image digest **and** the same UKI digest. Coordinate with the #1582 thread,
    which is working on sealed-UKI reproducibility right now: the layer digest changes once
    with this PR, while the rootfs content stays the same.
- [x] 8. Measure on melog: `image.bst` build time and output size before and after, and
  `load-image`'s checkout+import time against checkout+load. Report the cache-warm
  saving in the PR.
- [x] 9. Docs:
  - `docs/skills/bst.md`: rewrite § OCI script assembly order (no step 7; the metadata
    dump is last) and correct the setuid pattern note, which says the chmod is "recorded in
    `/fakecap`". It isn't: fakecap answers only xattr calls, and the mode survives through
    the dump manifest.
  - `docs/skills/mise.md` § load-image: describe the import pipeline.
  - Grep `docs/` and open issues for `build-oci` and `podman load` and fix any stale claims.
  - Run `mise run docs-links`.
- [x] 10. Move this plan to `docs/plans/done/` in the same PR.

## Results (melog, 2026-12-12/13)

Deviations from the steps above, then the evidence.

- **Names.** The manifest is `.krytis-oci-metadata.jsonl` (JSON lines, so paths and binary
  values need no escaping), not `.tsv`. Steps 1, 2 and 4 live in one task,
  `mise run oci-assemble-test` (14 tests), not a separate `load-image-test`.
- **Step 1 dependency.** `oci/krytis/metadata-dump.bst` needs
  `public-stacks/runtime-gnu.bst` as a build-dependency: the first build failed with "Staged
  artifacts do not provide command 'sh'".
- **Step 5, layer diff.** `oci-layer-diff` compares the mounted root filesystems, not tar
  headers, so the PAX checksum header never shows up. The first run found exactly one
  difference: `build-oci` writes its history entry with no `created`. The assembler now
  matches that. The second run: **237,757 / 237,757 entries identical** (content sha256,
  mode, owner, mtime, link target, xattrs), the same 2 capabilities in `getcap -r`, and
  identical configs. Both images were built from 874ba827 with the same pinned
  `image-version.yml`. Neither contains the manifest.
- **Step 6, in-VM checks.** These became a permanent `boot-test` assertion instead of one-off
  commands: the setuid bits on `sudo su passwd pkexec mount fusermount3 unix_chkpwd`, no
  group or world access to `/etc/shadow` and `/etc/gshadow`, and the `newuidmap` and
  `newgidmap` capabilities. `boot-test` on `localhost/krytis:gh2078`: **PASSED** (system
  state `running`, the new check reported all metadata present). `mise run build --pull`
  passed every gate (lint 17 checks, `umbriel-config-validate`, `cracklib-dict-check`,
  `portal-routing-check`, `dbus-activation-check`, `sigpolicy-check`, `swap-audit`).
  `seal-uki` built and verified both baked composefs digests. `chunkify` produced 120
  layers.
- **Step 7.** Two branch loads gave the same image ID (`2decc7c0…` twice before the history
  fix). Two-seal UKI reproducibility can't be tested until #1582 lands: two seals differ on
  `main` as well. What this PR could change is the composefs digest the UKI pins.
  `bootc container compute-composefs-digest` gives **the same digest**, `3cf3b8e6…`, for
  `main`'s `krytis-input` (built by `build-oci`) and this branch's.
- **Step 8, timings on melog** (warm cache, same host):

  | | Before (`build-oci`) | After |
  |---|---|---|
  | `image.bst` build | 2m08 (Running commands 1m54) | 35 s (Running commands 21 s) |
  | buildbox capture of the commands' output | 14.5 GB | 7.4 GB, mostly unchanged files the CAS already holds |
  | `load-image` checkout + load | 29 s | 54 s with a warm page cache, 94–108 s cold |

  A local `mise run build` breaks even or comes out slightly slower: about 93 s saved in
  the build, 25–79 s added to the load. cache-warm doesn't load, so it keeps the whole
  saving, an estimated ~3 min per image change on krytis-vps (from #2068's 2.1× ratio for
  this phase). publish builds and loads, so it lands in between.

## Risks

- **Rootless storage and `security.capability`.** The fixture showed that
  `podman pull oci:` stores the real capability blob and mode 4755 in rootless storage.
  Step 5 checks the full image.
- **Disk.** The layout directory needs ~6.8 GB free while `load-image` runs. melog's
  `/var` is at 95% (2026-12-12). The task checks free space before it starts and fails
  with the number it needs.
- **`load-image` gets slower.** The checkout now walks ~237k CAS objects instead of one
  6.8 GB blob, plus writing the layer to a temporary directory. Step 8 measures it. If the local load gets slower
  than the build saves, the PR says so, with numbers. Cache-warm still saves the whole
  `build-oci` cost, because it doesn't load.
- **A future element adds metadata the manifest doesn't cover** (a device node, a hardlink).
  The dump fails the build instead of shipping it wrongly.
