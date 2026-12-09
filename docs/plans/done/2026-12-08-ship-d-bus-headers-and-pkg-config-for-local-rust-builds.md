# Ship D-Bus headers and pkg-config for local Rust builds

**Issue:** #1833 · **Status (2026-12-09): done.** Option 1 was approved,
including the Breakage Gate. The first step 7 build (`c7cc941c`) failed
`devel-exceptions-check` on `libsystemd.pc` (§ Step 7, first build). Step 7a added that one
file, and the rebuild from `55a6bd91` passed every check, including the Axel acceptance
(§ Step 7a results). On review of #2008 the owner chose to ship systemd-libs' whole devel
split instead of `libsystemd.pc` alone. The rebuild from `6c3047fd` passed every check
(§ Step 7b). Effort S.

## Problem

`cargo build` of Axel fails on krytis at `libdbus-sys` (Axel → `keyring` →
`dbus-secret-service` → `dbus` → `libdbus-sys`). Its build script needs `pkg-config` to
find `dbus-1.pc`, and on the host:

- `pkg-config` and `pkgconf` are missing entirely.
- `/usr/include/dbus-1.0/`, `dbus-1.pc` and the `libdbus-1.so` symlink are missing.
  `libdbus-1.so.3` is present.

The issue is done when `cargo build --offline` in Axel at upstream `ee7c38f` gets past
`libdbus-sys`. That commit is present in `~/Projects/axel`.

## What the image does today (verified 2026-12-08, origin/main `fe1a9376`)

- **How devel files are kept out.** `elements/oci/krytis/runtime.bst` is a `kind: compose`
  over `stack.bst` with `exclude: [devel, debug, static-blocklist]`. Those are split
  domains each junction element defines in its `public: bst: split-rules`. A compose can
  only drop domains for all elements at once, never for one element, so "un-exclude dbus's
  devel" can't be done in `runtime.bst`. The same limit is documented in
  `docs/skills/bst.md` § Dropping junction-owned files: delete them in `image.bst`.
- **There is already a devel exception, and it is the gcc precedent.**
  `elements/oci/krytis/filesystem.bst` composes `runtime.bst` plus
  `freedesktop-sdk.bst:components/gcc.bst` and excludes only `debug`, `extra` and
  `static-blocklist`, **not** `devel`. So gcc and the devel split of gcc's whole runtime
  closure ship. That is why `/usr/include` (167 entries, including `zlib.h` and `zstd.h`),
  nine `.pc` files (`zlib.pc`, `libelf.pc`, `libzstd.pc`, …) and eight `.a` files
  (`libc.a`, `libstdc++.a`, …) are on the host today. It is also why "gcc and cc are
  present", as the issue says.
- **There are two different inventories. Keep them apart.**
  - **The in-image `/usr/manifest.json`.** `oci/krytis/manifest.bst` (`kind:
    collect_manifest`) collects from `stack.bst` only. So an element reached only through
    `filesystem.bst` is missing from it. On melog it has no `components/gcc.bst` and no
    `pkg-config.bst` module. It does have `components/libdbus.bst` and the dbus elements,
    because their runtime libraries come in through the stack.
  - **The SPDX SBOM that Grype scans.** `mise/tasks/sbom` (L61) runs `buildstream-sbom
    --deps all` over `oci/krytis/image.bst`. That graph reaches `filesystem.bst` and
    therefore gcc. `mise/tasks/vuln-scan` (L42) generates and scans that SBOM. So gcc's
    gap is in the shipped manifest only. Treat Grype as covering it unless a generated
    `krytis.spdx.json` shows otherwise.
- **The docs mis-state it.** `docs/skills/bst.md` (the `filesystem.bst` snippet, about
  line 911) says gcc "is a `build-depends` (not `depends`) since it's not shipped in the
  runtime image". gcc **is** in the shipped image (`/usr/bin/gcc`). It is missing only from
  `runtime.bst`'s output and from the in-image `/usr/manifest.json`, not from the SPDX
  SBOM.
- **Junction elements** (`mise run bst show`, all `cached`, so no toolchain rebuild):
  - `freedesktop-sdk.bst:components/pkg-config.bst` is pkgconf. `/usr/bin/pkgconf`,
    the `pkg-config → pkgconf` symlink and `libpkgconf.so.8` are in its **runtime** domain.
    Only headers, `libpkgconf.pc`, `pkg.m4` and the `libpkgconf.so` symlink are devel.
  - `freedesktop-sdk.bst:components/libdbus.bst` is the client library. Its **devel**
    domain holds `/usr/include/dbus-1.0/**`, `%{libdir}/pkgconfig/dbus-1.pc`,
    `%{libdir}/cmake/DBus1/*`, the `libdbus-1.so` symlink and
    `%{libdir}/dbus-1.0/include` (`dbus-arch-deps.h`, which `dbus-1.pc`'s `Cflags`
    needs). `components/dbus.bst` is the daemon; it isn't needed.
  - libdbus's runtime closure beyond gcc's adds expat, libcap, libgcrypt, libgpg-error,
    lz4, zstd and `gnome-build-meta.bst:core-deps/systemd-libs.bst`.
- **Size estimate** (`bst artifact list-contents --long`, uncompressed):
  - pkgconf runtime: 0.30 MiB (`pkgconf`, `bomtool`, `pccritic`, `spdxtool`, `libpkgconf.so.8`).
  - libdbus devel alone: 22 files, 0.13 MiB.
  - libdbus devel plus its closure's devel (expat, libcap, libgcrypt, libgpg-error, lz4,
    systemd-libs): about 0.9 MiB.

  Either way it is under 1.5 MiB, against a multi-GiB image.
- **Dev container or toolbox story.** `toolbox` and `distrobox` ship
  (`stacks/base-system.bst`), and `image.bst` labels the image
  `com.github.containers.toolbox: true`. No doc, element or task describes a development
  container, and nothing builds an image with devel files. `toolbox list` on melog shows no
  containers. `docs/skills/mise.md`'s "build-tools container" is a podman image for ISO
  assembly, not a dev environment. A toolbox made from the krytis image has the same
  missing headers as the host.

## Options

### Option 1: a narrow devel exception in the host image (recommended)

1. Add `freedesktop-sdk.bst:components/pkg-config.bst` to `stacks/dev-tools.bst`. Its
   binary is in the runtime domain, so `runtime.bst`'s exclusion leaves it alone, and being
   in the stack also puts it in the in-image `/usr/manifest.json`.
2. Add `elements/dev/libdbus-devel.bst`, a `kind: filter` over
   `freedesktop-sdk.bst:components/libdbus.bst` with `include: [devel]` and no
   `runtime-depends`. List it in `filesystem.bst`'s `build-depends`, next to gcc. That
   ships only libdbus's own devel split (0.13 MiB), not the devel of its closure.
   `overrides/gvfs-daemon.bst` is the in-tree `kind: filter` precedent.

`runtime.bst` doesn't change, and nothing else's devel split ships. Variant 1b skips the
filter and lists `libdbus.bst` in `filesystem.bst` directly, exactly like gcc. That is
simpler, but it also ships the devel of seven more elements (about 0.9 MiB, including
`libsystemd.pc` and the sd-bus headers, which `libsystemd-sys` would also use). It is less
narrow than the issue asks.

### Option 2: a dev container or toolbox image

Build a second OCI image, e.g. `oci/krytis-dev/`, as a compose over `stack.bst` plus an
SDK set (gcc, pkg-config, libdbus and other devel) with `devel` *not* excluded. Publish it
next to `:latest` and document `toolbox create --image ghcr.io/starlit-os/krytis-dev`.

The cost is much larger than the problem:
- a new image in `publish.yml`, with its own cosign signing and promotion (Security Gate);
- CI minutes and registry storage for every publish;
- a second set of image gates;
- a new doc and skill.

It changes the workflow too. Axel threads run in host Rex terminals with mise-managed Rust
in `$HOME`, so every agent would have to remember `toolbox run -c krytis-dev cargo …`, and
the failure this issue reports would come back whenever one forgets.

A cheaper variant, 2b, would document `org.freedesktop.Sdk` as a Flatpak shell, since
fdsdk's own SDK has pkgconf and the dbus headers. Not verified: only
`org.freedesktop.Platform` is installed on melog. It has the same workflow cost.

### Recommendation: option 1, with the filter

- **It follows the precedent.** The image already ships a C toolchain and the devel files
  of gcc's closure through `filesystem.bst`. One more filtered element there is the same
  decision, not a new policy.
- **It is narrow.** It adds about 0.45 MiB and two elements, with no new pipeline.
- **It fixes the reported workflow where it happens**, in host shells and Axel threads.
- **pkg-config goes through the stack**, so pkgconf shows up in the in-image
  `/usr/manifest.json` as well as in the SPDX SBOM that Grype scans. gcc and the libdbus
  filter appear only in the SPDX SBOM, because it walks `image.bst --deps all`.

Option 2 would be the better fit if the image's policy became "no compilers on the host".
That would mean removing gcc as well, which is a separate decision.

## Steps (option 1)

- [x] **0. Owner decision (Design Gate and Breakage Gate):** option 1 (filter), option 1b
  (libdbus directly) or option 2. Option 1 changes OCI assembly (`filesystem.bst`'s
  inputs), so the owner's approval must cover the Breakage Gate as well as the Design Gate.
  Record both on #1833. The steps below assume option 1.
  Result (2026-12-08): the owner chose option 1 (the filter), and the approval covers the
  Breakage Gate.
- [x] **1. Add pkgconf to the stack.** In `elements/stacks/dev-tools.bst`, add
  `freedesktop-sdk.bst:components/pkg-config.bst` under a new "Local native builds (#1833)"
  heading. Its comment should say that `*-sys` crates and Meson/CMake probes need it, and
  that only the runtime domain ships. Check that it adds no overlap:
  `mise run bst show --deps run stacks/dev-tools.bst` must still load, and the build's
  `overlaps` fatal-warning is the real check.
- [x] **2. Add `elements/dev/libdbus-devel.bst`:**

  ```yaml
  kind: filter
  # libdbus's devel split (headers, dbus-1.pc, libdbus-1.so, dbus-arch-deps.h) for local
  # builds of libdbus-sys and other D-Bus clients (#1833). runtime.bst excludes the devel
  # domain image-wide, so this ships through filesystem.bst the same way gcc does. The
  # runtime library itself comes from the stack, so no runtime-depends here.
  build-depends:
  - freedesktop-sdk.bst:components/libdbus.bst
  config:
    include:
    - devel
  ```

  Check the filter twice: its graph, then the artifact it actually produces.
  - **Graph:** `mise run bst show --deps run dev/libdbus-devel.bst` shows no runtime
    closure. Also confirm that `include-orphans` is off by default. If it's on, set it
    false.
  - **Contents:** after `mise run bst build dev/libdbus-devel.bst`, which only filters a
    cached artifact, run `mise run bst artifact list-contents dev/libdbus-devel.bst`. It
    must hold exactly libdbus's devel files:
    - `usr/include/dbus-1.0/dbus/*.h`
    - `usr/lib/x86_64-linux-gnu/dbus-1.0/include/dbus/dbus-arch-deps.h`
    - `usr/lib/x86_64-linux-gnu/pkgconfig/dbus-1.pc`
    - the `usr/lib/x86_64-linux-gnu/libdbus-1.so` symlink
    - `usr/lib/x86_64-linux-gnu/cmake/DBus1/*`

    It must hold no runtime `.so.3*`, docs or license files from other domains.
  Result (2026-12-08): the element is written, with `include-orphans: false` set
  explicitly. The graph check passed: `bst show --deps run dev/libdbus-devel.bst` lists
  only the filter itself. Planned contents: the cached `libdbus.bst` artifact's files were
  matched against its `devel:` split rules, without building. That gives 22 files,
  128 KiB: the 17 headers under `usr/include/dbus-1.0/dbus/`,
  `usr/lib/x86_64-linux-gnu/dbus-1.0/include/dbus/dbus-arch-deps.h`, `pkgconfig/dbus-1.pc`,
  `cmake/DBus1/DBus1Config{,Version}.cmake` and the `libdbus-1.so -> libdbus-1.so.3`
  symlink, with no runtime `.so.3*`. Checking the built filter artifact's contents is
  left for step 7's build.
- [x] **3. Wire it into `elements/oci/krytis/filesystem.bst`** `build-depends`, after
  gcc, with a one-line comment pointing at #1833 and the new skill section.
- [x] **4. Inventory and gates.** `mise run image-inventory --write`, then fill in the
  description cell of the new `dev/libdbus-devel.bst` row. No updater is needed: the
  filter has no source of its own and follows the junction pin, so `update-path-check`
  needs no change. `mise run patch-inventory-check` should be unaffected (no patch).
  Result (2026-12-08): `image-inventory --check` passed (121 rows; the new row is under
  `oci/krytis/filesystem.bst`). `update-path-check` passed with no change.
- [x] **5. Compile probe** (keep it standalone, not in the build gate chain). Add
  `mise run devel-exceptions-check [--image]`, which runs in the image with
  `podman run --rm --entrypoint bash "$IMAGE"`, like `swap-audit`. It must:
  - check `pkg-config --modversion dbus-1` and `pkg-config --cflags --libs dbus-1`;
  - check that these exist in the image:
    - `/usr/include/dbus-1.0/dbus/dbus.h`
    - `/usr/lib/x86_64-linux-gnu/dbus-1.0/include/dbus/dbus-arch-deps.h`
    - `/usr/lib/x86_64-linux-gnu/pkgconfig/dbus-1.pc`
    - the `/usr/lib/x86_64-linux-gnu/libdbus-1.so` linker symlink (`test -L`, and that it
      resolves);
  - build a 5-line C program that calls `dbus_get_version()`, with the source before the
    libraries:
    `cc $(pkg-config --cflags dbus-1) probe.c -o probe $(pkg-config --libs dbus-1)`.
    With `-Wl,--as-needed`, a source placed after `-ldbus-1` can link without really
    resolving the symbol;
  - **run `./probe` and require exit 0** and a printed version, not just a successful
    compile.
  Result (2026-12-08): `mise/tasks/devel-exceptions-check`. `bash -n` and shellcheck 0.11.0
  are clean. It has not run against an image yet (step 7).
- [x] **6. Docs and skills (same commit as steps 1–3):**
  - `docs/skills/bst.md` § OCI Assembly Pipeline: correct the gcc sentence. gcc ships in
    the image through `filesystem.bst`. It is outside `runtime.bst` and the in-image
    `/usr/manifest.json` (which `manifest.bst` collects from `stack.bst`), but inside the
    SPDX SBOM that `mise run sbom` and `vuln-scan` build from `image.bst --deps all`. Add a
    short subsection, "Shipping one element's devel split", covering:
    - that `runtime.bst` can't un-exclude per element;
    - the filter-into-`filesystem.bst` pattern, and checking the filter's artifact
      contents as well as its graph;
    - that a runtime-domain tool (pkgconf) belongs in a stack instead, so it also appears
      in `/usr/manifest.json`;
    - the list of current exceptions (gcc's closure, libdbus).
  - `docs/SKILL.md`: a Task → Skill row, "Ship headers or `.pc` files for local builds (a
    devel exception)" → that section.
  - Grep `docs/` and the open issues for "devel" claims that become false, such as "no
    headers on the host" (`gh issue list --state open --search 'devel in:body'`).
- [x] **7. Verify** (a heavy job: take `heavy-lock`, check load first, and tag the image):
  - First run `mise run toolchain-cache-check --pull`. It confirms that fdsdk's toolchain
    is cached, so the build won't compile it (Toolchain Gate). If it fails, stop and ask.
  - `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1833'`,
    or `mise run remote-build --tag localhost/krytis:gh1833` from a laptop. All gates must
    pass, and no `overlaps` warning may appear.
  - `mise run devel-exceptions-check --image localhost/krytis:gh1833`. The tagged image
    must have the header, `dbus-arch-deps.h`, `dbus-1.pc` and the `libdbus-1.so` linker
    symlink, and the compiled probe must run.
  - `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1833` (root, in a
    Rex pane under Axel)
  - Size: `podman image inspect --format '{{.Size}}'` for `gh1833` against the
    `origin/main` image. Expect a delta under 1 MiB.
  - Acceptance, after the owner upgrades a machine: in `~/Projects/axel` at `ee7c38f`, in
    a scratch worktree, run
    `CARGO_TARGET_DIR=$(mktemp -d /var/tmp/gh1833-target.XXXXXX) cargo build --offline`.
    A fresh target directory means a cached `libdbus-sys` build script result can't hide
    the result. It must get past `libdbus-sys`. Paste the tail on #1833, then delete the
    target directory.

  Result: the first build failed `devel-exceptions-check` (§ Step 7, first build). The
  rebuild passed every check (§ Step 7a results).
- [x] **8. PR.** Body says `Closes #1833`, lists the size delta and the gate results, and
  notes the Design Gate decision. Watch CI and Codacy to green (3-round cap). The owner
  merges.
- [x] **9. Archive:** `git mv` this plan into `docs/plans/done/` in the same PR.

## If the owner picks option 2 instead

Replace steps 1–5 with:
- an `oci/krytis-dev/` image (compose over `stack.bst` + gcc + pkg-config + libdbus, with
  `devel` kept);
- `publish.yml` and `sign`/`promote` changes (Security Gate);
- a new decision doc under `docs/design/` (e.g. `dev-container`);
- a `docs/skills/` entry for `toolbox create --image …`;
- an Axel `AXEL.md` note telling agents to build Rust inside it.

Effort grows to M or L.

## Step 7, first build (2026-12-08)

The coordinator built `localhost/krytis:gh1833` from `c7cc941c`, and every build gate
passed. `mise run devel-exceptions-check` failed:
- All four dbus files were present, and `pkg-config --modversion dbus-1` reported 1.16.4.
- `pkg-config --cflags dbus-1` and `pkg-config --libs dbus-1` failed: `Package
  'libsystemd', required by 'dbus-1', not found`.

**Root cause.** fdsdk builds dbus with systemd support, and the built image's `dbus-1.pc`
carries `Requires.private: libsystemd >= 209`. pkgconf checks that every
`Requires.private` package exists even without `--static`. The pkg-config crate that
`libdbus-sys` uses runs `pkg-config --libs --cflags dbus-1`, so the issue's acceptance
would have failed the same way.
- `libsystemd.pc` comes from `freedesktop-sdk.bst:components/systemd-libs.bst`, which
  `elements/freedesktop-sdk.bst` overrides to `gnome-build-meta.bst:core-deps/systemd-libs.bst`
  (a filter of gnome-build-meta's systemd build). krytis has no systemd element of its own.
- Its devel domain is 23 files: 19 headers (`systemd/sd-*.h`, `libudev.h`), the
  `libsystemd.so` and `libudev.so` linker symlinks, `libsystemd.pc` and `libudev.pc`.
  `runtime.bst` excludes all of them.
- `libsystemd.pc` (systemd 262) has `Libs: -L${libdir} -lsystemd` and `Cflags:
  -I${includedir}`, and **no `Requires` or `Requires.private`**. So the chain ends there:
  dbus-1 → libsystemd → nothing.

**Options considered:**
- (a) A filter over systemd-libs with `include: [devel]`. That ships all 23 files, about
  0.3 MiB. It is systemd's devel split, which is wider than the approved "dbus devel split
  + pkgconf". Not taken.
- (a') A filter that picks only `libsystemd.pc`. Not possible: a `kind: filter` selects
  split domains, never single files, and systemd-libs' `.pc` shares the devel domain with
  the headers.
- (b) A hand-written or patched `.pc`: either a krytis copy of `libsystemd.pc`, or a
  `dbus-1.pc` without the `Requires.private`. A hand copy drifts from the junction pin,
  and replacing an fdsdk-owned file means an overlap in the compose. Not taken.
- **(c) Chosen: `elements/dev/libsystemd-pc.bst`.** It is a `kind: manual` element that
  build-depends on systemd-libs and installs exactly `%{libdir}/pkgconfig/libsystemd.pc`
  (560 bytes), copied from the artifact, so it follows the pin. It has no runtime-depends.
  `bst show --deps run` lists only the element, and every build dependency is cached. Its
  install fails if `libsystemd.pc` ever gains a `Requires`, because more files would then
  need a new decision. It is listed in `filesystem.bst` after the libdbus filter.

**Scope.** This adds one file, needed only to resolve `dbus-1.pc`. It stays within the
approved "dbus devel split + pkgconf" and doesn't ship systemd's devel split. The
trade-off is that the image now has a `libsystemd.pc` whose `-lsystemd` and
`/usr/include/systemd` headers aren't present. A libsystemd consumer (`libsystemd-sys`)
still fails, now at compile or link time instead of at pkg-config. The element header and
`docs/skills/bst.md` say so.

**Checked without a rebuild:**
- `localhost/krytis:gh1833` with systemd-libs' `libsystemd.pc` bind-mounted:
  `pkg-config --libs --cflags dbus-1` gives `-I/usr/include/dbus-1.0
  -I/usr/lib/x86_64-linux-gnu/dbus-1.0/include -ldbus-1`. A probe built as
  `cc p.c -o p $(pkg-config --libs --cflags dbus-1)` printed `libdbus 1.16.4`.
- The updated `mise run devel-exceptions-check`, run against a throwaway one-layer image
  (`gh1833` plus that file, removed afterwards), **PASSED**. Against `gh1833` itself it
  fails on `libsystemd.pc` and on `pkg-config`, as it should.
- The probe now runs exactly the crate's call, `pkg-config --libs --cflags dbus-1` (no
  `--static`), checks `libsystemd.pc`, and puts the source before the flags.

- [x] **7a. Rebuild** (coordinator) from the branch head, then re-run step 7 in full:
  `devel-exceptions-check`, `boot-test`, size, the filter's and `libsystemd-pc`'s built
  contents, and the Axel acceptance.

## Step 7a results (2026-12-08 to 2026-12-09, melog)

- **Toolchain:** `mise run toolchain-cache-check --pull` passed (67/67 in the local cache)
  before the build.
- **Build:** `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag … gh1833'`.
  `localhost/krytis:gh1833` is image ID `2dd837054d41`, `IMAGE_VERSION="26.08.202612082120"`
  (`/var/tmp/gh1833-build.log`). Every gate passed: `Lint passed`,
  `umbriel-config-validate`, `cracklib-dict-check`, `portal-routing-check`,
  `sigpolicy-check` and `swap-audit`. The log has no `overlaps` warning.
- **Image commit:** `podman run --rm localhost/krytis:gh1833 grep KRYTIS_COMMIT
  /usr/lib/os-release` gives `55a6bd912801a972baa033e542223d5aa83b2367`, the last commit
  that changes image inputs. The commit after it only records these results and archives
  this plan.
- **Built contents** (`mise run bst artifact list-contents --long`):
  - `dev/libdbus-devel.bst` holds exactly the 22 planned files: the 17 headers under
    `usr/include/dbus-1.0/dbus/`, `dbus-1.0/include/dbus/dbus-arch-deps.h`,
    `pkgconfig/dbus-1.pc`, `cmake/DBus1/DBus1Config{,Version}.cmake` and the
    `libdbus-1.so -> libdbus-1.so.3` symlink. No runtime `.so.3*`.
  - `dev/libsystemd-pc.bst` holds only `usr/lib/x86_64-linux-gnu/pkgconfig/libsystemd.pc`
    (560 bytes).
- **`mise run devel-exceptions-check --image localhost/krytis:gh1833` passed.**
  `pkg-config --libs --cflags dbus-1` gives `-I/usr/include/dbus-1.0
  -I/usr/lib/x86_64-linux-gnu/dbus-1.0/include -ldbus-1`. The probe compiled, linked and
  ran, printing libdbus 1.16.4.
- **Boot:** `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1833`
  **PASSED** 5/5 on 2026-12-09 (`/var/tmp/gh1833-boot-test.log`).
- **Size:** `localhost/krytis:gh1784` was built from the same `origin/main` base
  (`fe1a9376`) without this change. Compared with it file by file (`find /usr /etc -printf
  '%s %p'` in both images), `gh1833` adds **52 files, 522,213 bytes (0.50 MiB)**: the
  libdbus devel files, pkgconf (`pkgconf`, the `pkg-config` link, `bomtool`, `pccritic`,
  `spdxtool`, `libpkgconf.so.8`, docs, man pages, licenses) and `libsystemd.pc`. It removes
  none. `/usr/manifest.json` grows by 327 bytes for pkgconf's entry. The only other
  changed file, `/usr/bin/noctalia`, is #1784's change in `gh1784`. `podman image inspect`
  sizes (6,888,708,552 against 6,888,149,961 bytes) agree.
- **Axel acceptance: passed.** The image has no Rust toolchain, so the build ran in a
  rootless `podman run` of `localhost/krytis:gh1833` with `--network=none`, under
  `heavy-lock` and `nice -n 10`. Mounts:
  - the host's Rust 1.99.1 toolchain (`~/.rustup/toolchains/1.99.1-x86_64-unknown-linux-gnu`,
    the version Axel's `rust-toolchain.toml` pins), read-only;
  - a scratch `git worktree` of `~/Projects/axel` at `ee7c38f`, read-only;
  - a fresh `CARGO_HOME`, filled on the host by `cargo fetch --locked`. That also keeps
    the host's `~/.cargo/config.toml` out, which sets a `PKG_CONFIG` wrapper;
  - a fresh `CARGO_TARGET_DIR` (`mktemp -d`).

  `cargo build --offline --locked -j 8` compiled 269 crates and finished
  (cargo's `Finished` line for the dev profile says 46.02 s, exit 0). `libdbus-sys` 0.2.7's build script
  emitted `cargo:rustc-link-search=native=/usr/lib/x86_64-linux-gnu` and
  `cargo:rustc-link-lib=dbus-1`. The linked `axel` binary ran in the image
  (`axel 0.3.0`, `libdbus-1.so.3 => /usr/lib/x86_64-linux-gnu/libdbus-1.so.3`).
  Logs: `/var/tmp/gh1833-cargo-build.log`. The worktree, registry and target dirs were
  removed afterwards.
- **Negative control:** the same container setup on `localhost/krytis:gh1784` (same base,
  without this change), with `cargo build --offline --locked -p libdbus-sys`, fails at
  `libdbus-sys`'s build script: `pkg_config failed: Could not run … pkg-config --libs
  --cflags dbus-1 'dbus-1 >= 1.6'`, `The pkg-config command could not be found`, exit 101
  (`/var/tmp/gh1833-cargo-control.log`). That is the issue's original failure.

## Step 7b: systemd-libs' whole devel split (2026-12-09)

Codacy's review of #2008 pointed out that a lone `libsystemd.pc` makes `pkg-config --exists
libsystemd` succeed for a package nothing can compile or link against, so configure-time
probes that enable optional systemd support would fail instead of falling back. The owner
chose option (a) from § Step 7, first build: ship all of systemd-libs' devel split.

- `elements/dev/libsystemd-pc.bst` is gone. `elements/dev/systemd-libs-devel.bst` is a
  `kind: filter` over `freedesktop-sdk.bst:components/systemd-libs.bst` with
  `include: [devel]`, `exclude: [debug]`, `include-orphans: false` and no runtime-depends,
  listed in `filesystem.bst` in its place.
- `exclude: [debug]` is needed: systemd's devel rule `/usr/lib/**/include/**` also matches 81
  debug-source headers under `/usr/lib/debug/source` (1,374,355 bytes). The compose's own
  `debug` exclude would drop them too, but the filter's artifact is now exactly the 23 files.
- `bst show --deps run dev/systemd-libs-devel.bst` lists only the filter. Its built artifact
  holds the 19 headers, the `libsystemd.so -> libsystemd.so.0` and `libudev.so ->
  libudev.so.1` symlinks, `libsystemd.pc` (560 bytes) and `libudev.pc` (558 bytes): 286,343
  bytes in all, about 0.27 MiB more than step 7a. Neither `.pc` has a `Requires`.
- `devel-exceptions-check` now also checks `sd-bus.h`, `libudev.h`, `libudev.pc`, the two new
  symlinks and `pkg-config --libs --cflags` for `libsystemd` and `libudev`, and compiles,
  links and runs a probe calling `sd_bus_error_is_set()`.
- **Checked before the rebuild:** a throwaway image (`gh1833` plus the filter's checked-out
  artifact, removed afterwards) **PASSED** the updated check. `gh1833` itself fails on
  exactly the new checks.

- [x] **7b. Rebuild** from the branch head and re-run `devel-exceptions-check`, `boot-test`
  and the size comparison.

**Step 7b results (2026-12-09, melog):**
- **Build:** `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag … gh1833 &&
  mise run devel-exceptions-check --image localhost/krytis:gh1833'`
  (`/var/tmp/gh1833-7b-build.log`). Every gate passed: `Lint passed`,
  `umbriel-config-validate`, `cracklib-dict-check`, `portal-routing-check`,
  `sigpolicy-check` and `swap-audit`. The image's `KRYTIS_COMMIT` is `6c3047fd`.
- **`devel-exceptions-check` passed**, including `pkg-config --libs --cflags` for
  `libsystemd` (`-lsystemd`) and `libudev` (`-ludev`) and the libsystemd probe.
- **Boot:** `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1833`
  **PASSED** 5/5 (`/var/tmp/gh1833-7b-boot-test.log`).
- **Size:** compared file by file with `localhost/krytis:gh1784`, `gh1833` adds **74 files,
  788,765 bytes (0.75 MiB)** and removes none: step 7a's 52 files, minus nothing, plus
  the 22 systemd-libs devel files that step 7a didn't ship. Other changed files:
  `/usr/manifest.json` (+327 bytes), `/etc/ld.so.cache` (+256 bytes, the two new `.so`
  links) and `/usr/bin/noctalia` (#1784's change in `gh1784`). Still under the plan's 1 MiB.
- The Axel acceptance wasn't re-run: dbus-1 resolves the same way, and the files step 7b
  adds don't change what `libdbus-sys` links.

## Risks

- **pkg-config's arrival changes other builds.** Some `*-sys` crates and Meson/CMake
  projects now find `pkg-config` and try it before falling back to a vendored build. A crate
  whose `.pc` isn't shipped still falls back as before. A crate that finds a `.pc` from
  gcc's closure (zlib, zstd, libelf) now links the system copy. That is the intended
  behaviour, but say so in the PR.
- **Filter semantics.** If `kind: filter` turns out to pass the parent's runtime
  dependencies through, to need `include-orphans: false`, or to carry files outside the
  devel domain, the step 2 graph and contents checks catch it. The filter remains the
  right mechanism, so fix its config rather than falling back to 1b.
- **Headers can drift from the library.** Both come from the same fdsdk junction pin and
  the same `libdbus.bst`, so they move together.
- **The exception list grows.** Each future request ("ship X-devel") is one filter line.
  The skill section should say the bar: a host-side workflow that fails without it.

## Decisions needed (owner)

1. Option 1 (filter, recommended), 1b (libdbus directly) or 2. Because option 1 changes
   OCI assembly, the approval must also cover the Breakage Gate.
2. The compile probe stays a standalone task (recommended). Wiring it into `mise run
   build`'s gate chain would also mean updating AGENTS.md § Verification.
