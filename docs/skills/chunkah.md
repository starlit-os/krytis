# chunkah — composefs rechunking pipeline

Ported from dakota (`projectbluefin/dakota`) per #15. Splits the single-layer
krytis OCI image into up to 120 component-keyed layers so `bootc install
to-disk --composefs-backend` gets valid ostree splitstreams and OTA deltas
stay small.

## fakecap-restore (#29)

`files/fakecap/fakecap-restore.c` is a **host-side build tool**, not a BST
element — it is compiled ad hoc with `gcc -O2` by the `chunkify` mise task
(see below), matching dakota's own approach. It is *not* the same thing as
`freedesktop-sdk.bst:components/fakecap.bst` (an `LD_PRELOAD` shim used
during BST sandbox builds for fake capabilities) — same author lineage,
completely different purpose. Do not conflate the two when grepping for
"fakecap" in this repo.

chunkah reads `user.component` xattrs via rustix raw syscalls, bypassing
`LD_PRELOAD` — so the xattrs must be physically present on disk before
chunkah runs (coreos/chunkah#113, closed; overlay+physical-xattr is the
permanent resolution, not a future libc fallback).

fakecap-restore treats `ENOENT` (file absent in this image variant) and
`EPERM`/`ENOTSUP`/`EOPNOTSUPP` (symlinks and special files don't support
`user.*` xattrs) as expected skips, not errors — only genuine I/O errors
count toward its exit code.

## fakecap-manifest.tsv generation (#28)

`mise generate-fakecap-manifest` extracts `/usr/manifest.json` from
`localhost/krytis:latest` (must already be built via `mise load-image &&
mise lint`), then for each element name in the manifest runs
`bst artifact checkout --tar - <element>` and records every file path that
element's own artifact contributes. This is `bst`'s per-element artifact
output, not a scan of the assembled image filesystem — it walks every
element in the closure, so it is slow (one `bst artifact checkout` per
element) but attributes files exactly the way dakota's dakota-side
"rechunk" process does conceptually, without needing dakota's tooling.

`files/fakecap-manifest.tsv` should be committed (same convention as
dakota) and regenerated whenever elements meaningfully change — there is
no CI job auto-regenerating it yet (dakota's `update-filemap.yml` has no
krytis equivalent); re-run the mise task manually and commit the diff.

**When a rebase conflicts in `files/fakecap-manifest.tsv`, don't pick either side.** A
branch's "regenerate fakecap manifest" commit contains the branch's own change plus all
drift up to the day it ran, and `main` has usually regenerated the file since. Take
`main`'s file and re-apply only the rows the branch's element change accounts for. On
#1456 that was three deleted lines out of a 13,821-line regen diff (A3:
`/usr/bin/{env,kill,uptime}` no longer credited to `core/uutils-coreutils.bst`). To find
them, compare the rows for the paths the element change touches across the regen
commit's parent, the regen commit, and `origin/main`
(`git show <rev>:files/fakecap-manifest.tsv | grep -P '^/\./usr/bin/(env|kill)\t'`).
Reword the commit, because it is no longer a regeneration. A full
`mise run generate-fakecap-manifest --pull` after rebuilding the rebased tree also works,
but takes about 45 minutes.

All rows currently get `interval=monthly` — krytis doesn't yet distinguish
weekly/daily-changing components the way dakota's finer-grained interval
tagging does. This is fine for the initial port (YAGNI); revisit only if
OTA delta size becomes a problem.

**`--deps none --no-integrate` are required, not optional, on the checkout
command.** `bst artifact checkout --tar -` defaults to `--deps run
--integrate`. `--deps run` merges the target element's own artifact with
every one of its *runtime* dependencies' artifacts into one tree — so
without `--deps none` you get wildly over-broad attribution (e.g.
`config/greetd-config.bst`, whose own output is ~17 small config files,
pulled in `desktop/greetd.bst`, `desktop/noctalia-greeter.bst`,
`desktop/cage.bst`, `desktop/wlr-randr.bst`, `core/pam-u2f.bst` and their
transitive closures — a 2.6GB tarball for one config element). `--integrate`
(also default-on) runs integration commands (`glib-compile-schemas`,
`update-mime-database`, `gdk-pixbuf-query-loaders --update-cache`, etc.)
against the checked-out tree, and those commands' own stdout output gets
interleaved with the tar stream on the same fd — corrupting it
(`tarfile.ReadError: bad checksum`, reproduced on `config/greetd-config.bst`
specifically, but latent for any element with runtime `depends:` and an
integration command that prints to stdout). Both flags together give the
element's true own-artifact contents, matching the docstring's claim.

**Junction-owned elements need a junction-prefixed ref, but
`/usr/manifest.json` doesn't record which junction owns them.** Element
names in the manifest are bare in-project paths (e.g. `components/curl.bst`,
`core-deps/upower.bst`) even when the element actually lives inside
`freedesktop-sdk.bst` or `gnome-build-meta.bst`. Only the `config/*`, `core/*`,
`deps/*`, `desktop/*`, `dev/*`, `oci/*` and `overrides/*` namespaces are natively krytis's
own — everything else (`components/*`, `bootstrap/*`, `core-deps/*`, `extensions/*`,
`integration/*`, `public-stacks/*`, `sdk*/*`, `gnomeos*/*`, `vm/*`) belongs to one of the
two junctions and needs the junction prefix to resolve
(`bst artifact checkout ... components/curl.bst` 404s;
`bst artifact checkout ... freedesktop-sdk.bst:components/curl.bst`
succeeds). In the committed `files/fakecap-manifest.tsv` that split is 85 krytis-owned
elements out of 584 distinct ones. `scripts/generate-fakecap-manifest.py` handles this by
trying the bare name first, then each of `JUNCTION_PREFIXES` in order (`freedesktop-sdk.bst:`,
`gnome-build-meta.bst:`, `gnome-build-meta.bst:freedesktop-sdk-extra.bst:`) before giving up.
The list is hardcoded on purpose rather than discovered. The third entry is the nested junction
gnome-build-meta `eaa10b21` introduced; without it, every element that moved there
(accountsservice, distrobox, toolbox, samba, …) is skipped. Any new junction, nested or
top-level, needs an entry here, or its elements silently drop out of the TSV.

With both fixes, a real run against `localhost/krytis:latest` (565
elements) attributed 539/565 (357043 rows); the remaining 26 are elements
with no own content under `--deps none` (e.g. `oci/krytis/stack.bst`,
`kind: stack` — pure dependency grouping with nothing of its own to check
out) plus a couple of `kind: script`-style elements — expected misses, not
a regression. The committed TSV has since grown to 367,869 rows over 584
distinct elements (fdsdk 26.08rc.1 + gnome-51, `eee241c`) — same shape, more
graph.

**A `skip` can also mean "artifact not in the local cache".** The script catches every checkout failure, prints `skip (checkout/tar failed)`, and carries on, so it cannot tell an element with no content apart from one whose artifact simply isn't on disk. It now lists every skipped element after the row count, but the task still exits 0. #1005 hit the second case. The image was built with `mise run build --pull`, and the regeneration skipped 14 elements with `No artifacts have been cached yet for that element`:

- eleven fdsdk `components/_private/*-base.bst` parents (`gcc-base`, `pipewire-base`, `util-linux-base`, `cups-base`, …)
- `overrides/systemd-base.bst` (krytis's systemd-base mirror at the time; since #483 the same parent is `gnome-build-meta.bst:core-deps/systemd-base.bst`)
- `sdk-deps/gvfs.bst`

The public elements the image actually composes from filter their files out of these parents. A build can therefore finish without ever having the parents' artifacts locally, but `/usr/manifest.json` still credits the files to the parents. The run wrote 349,958 rows and exited 0, but files present in the image were missing from it: `/usr/include/c++/16.2.0/**` had zero rows, and there were 32,300 deletions against the committed TSV. **Regenerate with `mise run generate-fakecap-manifest --pull`.** The flag passes `--pull` to every `bst artifact checkout`, so bow serves the parents a build never downloaded. Then read the skip list the task prints at the end: anything beyond the handful of `kind: stack`/`script` elements with no own content means the output is incomplete. Without bow access, change only the rows your change affects (what #1005 did: drop the removed element's rows, add the new element's row, keep the file `LC_ALL=C`-sorted).

**Known low-severity risks, worth knowing but not worth fixing:** ~4.6% of
distinct paths in `files/fakecap-manifest.tsv` are attributed to more than
one element (e.g. shared config files installed by multiple related
elements, like `pipewire-base.bst` and `pipewire.bst` both touching the
same alsa conf file). Since the TSV is sorted by `(path, element)` and
`fakecap-restore` applies xattrs row-by-row, the alphabetically-last
element for a shared path wins the `user.component` xattr — deterministic,
and the file still lands in a valid chunkah layer either way, but which
element "owns" a shared file is arbitrary rather than semantically
meaningful. Separately, the junction-prefix retry above (bare name, then
each `JUNCTION_PREFIXES` entry in order) takes the first ref that resolves
successfully with no collision guard: if a bare-name checkout ever failed
and then coincidentally resolved under the *wrong* junction prefix (an
element with the same relative path existing in both junctions), files
would be silently misattributed to the wrong owning element. This hasn't
been observed in practice — the two junctions' element namespaces are
cleanly segregated by convention (`components/*`, `core-deps/*`,
`bootstrap/*`, `integration/*`, `public-stacks/*` → freedesktop-sdk;
`gnomeos*/*`, `sdk*/*`, `vm/*`, `extensions/*` → gnome-build-meta) — but nothing in the
code enforces it. The convention is weaker since freedesktop-sdk-extra: it also uses
`components/*`, and the fdsdk prefix is tried first. At fdsdk 26.08.2 /
freedesktop-sdk-extra-26.08.2 the two `components/` trees share only `askalono.bst`,
`buildstream-sbom.bst` and the `_private/` directory, and none of those is in the image
(checked with the GitLab tree API). Re-check if the TSV attributes a `components/` file
oddly. Both risks share
the same blast radius: at most a shared/ambiguous file lands in a
suboptimal but still-valid composefs layer for OTA-delta purposes — never
a boot failure or a missing/corrupted xattr.

**Cosmetic quirk:** every path in `files/fakecap-manifest.tsv` contains a
literal `/./` segment (e.g. `/./bin`, `/./etc/UPower/UPower.conf`) instead
of a clean `/bin` — `tarfile` member names come out of the tar as
`./bin`-style relative paths, and `"/" + member.name.lstrip("/")` only
strips leading slashes, not the leading `./`. Harmless (the kernel and
`lsetxattr` resolve `/merged/./bin` and `/merged/bin` identically) and not
worth fixing for a non-functional issue — just don't be confused by it when
reading the TSV.

## chunkify task (#30)

`mise chunkify` mounts `localhost/krytis:latest` (or `--tag`) as a writable overlay,
runs `fakecap-restore` to physically set `user.component` xattrs from
`files/fakecap-manifest.tsv`, then runs the pinned `chunkah` container
against the overlay and re-tags the result back onto the same image tag —
no new tag, so the `--composefs-backend` flag `mise generate-disk` already
passes to `bootc install to-disk` needed no change.

**The rootless store is the image of record; the root store is scratch (#1688).** `mise run
build`, `seal-uki`, `push` and `generate-disk` all read the invoking user's store, but chunking
needs root (the overlay mount, chunkah's raw xattr reads). As a normal user, both paths prepare the
input with `load-image-root`. By default the task imports the result as root, then copies it
back via an OCI archive so both stores have the chunked image. Running as root uses only the
root store.

With `--drop-root-copy` as a normal user, pipe chunkah straight into rootless `podman load`
(#2096). The pin must emit an **unnamed** archive. Check this when updating chunkah because
Podman applies archive tags before printing its result. A loaded ID alone does not prove
success. A producer can exit nonzero after writing a complete archive. Keep `pipefail`,
check the full ID and layer count, compare UKI presence and verify sealed digests by ID
before replacing the source tag. Release the mount before dropping the root input. Removing
an image by ID can delete its last alias, so check both stores for remaining tags first.
`mise run chunkify-test` covers late failures, cleanup and store selection.

**A sealed image gets its digest checked on the way out.** If the result has
`/boot/EFI/Linux/krytis.efi`, the task runs `verify-composefs-digest` against it before it
returns. chunking doesn't change the digest (§ What chunked images look like), but the check
costs about a minute, and a wrong digest would otherwise only show up when someone installs.

**`publish.yml` chunks both images (#1688).** "Rechunk :latest" runs after `mise run build`, and
"Rechunk :sealed" runs after an explicit `mise run seal-uki` and before `push --sealed`. Both
pass `--drop-root-copy`. chunkah copies the source image's config, labels included. It drops the
`ostree.*` labels only because `mise/tasks/chunkify` passes `--label ostree.commit-
--label ostree.final-diffid-`, so the `org.starlit-os.krytis.seal-inputs` label that
`scripts/ensure-sealed-image.sh` checks survives and `push --sealed` doesn't seal again
(`secure-boot.md` § Sealed-image freshness is a label, not `Created`). `files/fakecap-manifest.tsv` stays hand-regenerated: a
stale manifest only grows the `chunkah/unclaimed` layer.

### Image dates and versions for `bootc status`

Both published images have every file mtime and the config's `created` fixed at the clock-epoch
(`seal-uki` and `lint` build with `--timestamp`, #1582, #2151), so `created` says nothing about the
image. `chunkify` adds the real values without touching a layer (#2150):

| Passed to chunkah | Value | Read by |
| --- | --- | --- |
| `--annotation org.opencontainers.image.created` | committer time (UTC) of the commit in `include/image-version.yml` | `bootc status` date |
| `--label org.opencontainers.image.version` | `image-version` from the same file | `bootc status` `Version:` row |
| `--label org.opencontainers.image.revision` | `git rev-parse HEAD` | people, registries |
| `--annotation org.opencontainers.image.base.name-` / `.base.digest-` | removed | podman pointed them at localhost build tags |

What this rests on, checked 2026-12-17:

- **bootc 1.17.6 reads the date from the manifest annotation first**, then the config's `created`.
  It ignores a *label* of that name, because derived images inherit their base's labels
  (`crates/lib/src/status.rs` `image_created`; the composefs backend reads the same manifest). The
  version comes from the config label `org.opencontainers.image.version`, then `version`
  (`ostree-ext` `version_for_config`). With a version, bootc prints `Version: <version> (<date>)`.
- **Don't change the config's `created` instead.** chunkah v0.7.1 uses it as the default mtime
  clamp (`resolve_created_epoch` in `src/cmd_build.rs`): every file mtime is capped at it, so a
  value that moved per commit could change layers. A label or a manifest annotation changes only
  the config or manifest digest. The layers and the composefs digest stay the same.
- **chunkah's `KEY-` syntax works for `--annotation` too**: one `parse_key_value_pairs` handles
  labels and annotations. Command-line values override the ones inherited through
  `CHUNKAH_CONFIG_STR`.
- **`podman load` then `podman push` keeps manifest annotations**, recompression included (podman
  6.2.1, tested by hand). The config's `created` is not touched.
- **The version string and the date are both UTC** (#2153). Both format the same commit's
  committer time with `TZ=UTC` and `--date=format-local:`, so bootc shows
  `Version: 26.08.202612171332 (2026-12-17 13:32:11 UTC)`. Plain `--date=format:` would use the
  zone recorded in the commit, and GitHub merge commits record the merger's (`e22cd261` is
  `+01:00`, `b050d65f` is `Z`). See [`mise.md`](mise.md) § Standard build workflow.
- **chunkify now needs a full-history checkout and `include/image-version.yml`** for the commit time.
  It fails before mounting anything if either is missing. `publish.yml`'s publish job fetches with
  `fetch-depth: 0`.

**Overlay tmpdir disk-pressure fix**, ported from dakota's `e0b5a52`
(upstream `projectbluefin/dakota`, 2026-06-13 — confirmed via `git log
HEAD..upstream/main` that this is dakota's *current* logic, not a stale
snapshot): `fakecap-restore` triggers an overlayfs copy-up for every file
it touches, and the manifest can be hundreds of thousands of entries. On
a machine where root has little free space (BTRFS loopback CI runners,
constrained dev VMs), that exhausts `/var/tmp`. The task picks whichever
of `/var/lib/containers` or `/var/tmp` reports more free space via `df
--output=avail` for the overlay's upper/work/merged dirs.

**Podman "Loaded image" parsing** handles three known output formats
(`Loaded image: <ref>`, `Loaded image(s): <ref>`, and bare 64-char sha256
for untagged archives on some podman versions) — this is copied from
dakota verbatim since it is itself a defensive workaround for
podman-version skew, not something worth re-deriving.

**What chunked images look like, and what they share.** Measured for #1688 on 2026-11-19
(chunkah v0.7.1, bootc 1.17.4):

- `chunkify` doesn't change the composefs digest, and a chunked image installs and boots with
  `--composefs-backend`, sealed or not. That makes "seal, then chunk" the order for a sealed
  image. See [`secure-boot.md`](secure-boot.md) § Chunk after sealing, not before.
- Layers follow the `user.component` groups: `linux-firmware.bst` 984 MB, `gcc-base.bst` 472 MB,
  `zen-browser.bst` 433 MB, and so on, uncompressed. Large single files (`vmlinuz`,
  `initramfs.img`, `krytis.efi`, some kernel modules) get `bigfiles/<name>` layers. chunkah puts
  the layer name in each history entry's `comment`
  (`podman image inspect <img> | jq '.[0].History[].comment'`).
- **A stale `fakecap-manifest.tsv` costs space, not correctness.** With the committed manifest,
  `fakecap-restore` set 163,989 xattrs and skipped 210,857 rows. Files no row covers land in a
  single `chunkah/unclaimed` layer, 210 MB of 7.2 GB here. Because that layer changes on every
  build, regenerating the manifest keeps it small.
- **Two independent builds shared 110 of 120 layers (86% of the uncompressed bytes).** One
  image was unsealed and built locally, the other was the published `:sealed` from CI. They
  differed only in `krytis.efi`, `initramfs.img`, `unclaimed`, systemd (sealed has the signed
  systemd-boot) and the elements that changed between the two builds. These are uncompressed
  layer digests. Whether an update skips a layer depends on how the registry copy is
  compressed and which digest bootc compares, so check it on the first chunked publish.

**Don't pass `SOURCE_DATE_EPOCH` to chunkah.** zirconium-hawaii added
`-e SOURCE_DATE_EPOCH=1320937200` to its chunkah run for reproducibility
(`99f6285`, 2026-10-10) and reverted it three days later (`2e309db`): bootc's
composefs backend took the image's timestamp from it and reported the image
as built in 2011, so uupd decided there had been no update in over a month.
krytis is composefs-only, and `mise/tasks/chunkify` sets no
`SOURCE_DATE_EPOCH` (checked 2026-10-31). Keep it that way unless the image's
creation date stops being something the update path reads.
