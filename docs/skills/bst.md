# BuildStream Reference

Load when writing, editing, or reviewing `.bst` element files, debugging a build failure, or understanding how the OCI image is assembled.

## Running BST: Native vs Container

BST requires host system packages (`patch`, `lzip`, `bubblewrap`, `bzip2`, `xz`, `gzip`). Run natively where these are available — it's faster. On machines where they can't be installed (immutable/image-based systems, locked-down environments), use the `--container` flag:

```shell
mise validate --container
mise bst --container build elements/stacks/desktop.bst
mise load-image --container
```

The podman container fallback has no host dep requirements beyond podman itself. Without `--container` on a machine that lacks the native deps, BST fails immediately on element graph resolution with "Did not find 'patch' in PATH".

**On a machine that always needs `--container`, set it once instead of passing it on every invocation.** Add to `.mise.local.toml` (gitignored, per-developer):

```toml
[env]
BST_CONTAINER = "true"
```

The `bst`, `validate`, `load-image` and `sbom` tasks fall back to `BST_CONTAINER` only when `--container` is not passed on the command line — an explicit flag always wins. See `docs/skills/mise.md` § Propagating flags through tasks that call other tasks.

**Agent guidance:** if a BST command fails with "Did not find 'patch' in PATH" (or another missing native-dep error), don't just retry with `--container` — recognise the pattern, explain the cause, and offer to write `BST_CONTAINER = "true"` to `.mise.local.toml` as a one-time fix for that workstation (issue #54).

## Quick Reference

| Goal | Command |
|------|---------|
| Validate full element graph (no build) | `mise validate [--container]` |
| Inspect element deps | `mise bst [--container] show desktop/<name>.bst` |
| Build one element | `mise bst [--container] build desktop/<name>.bst` |
| Enter build sandbox | `mise bst [--container] shell --build desktop/<name>.bst` |
| Track a git/tarball ref | `mise bst [--container] source track desktop/<name>.bst` |
| List built element contents | `mise bst [--container] artifact list-contents desktop/<name>.bst` |
| View build log | `mise bst [--container] artifact log desktop/<name>.bst` |
| Delete cached build | `mise bst [--container] artifact delete desktop/<name>.bst` |
| Full image build | `mise build` |

**Element names are relative to `element-path: elements` (project.conf), not to the repo
root.** `mise bst build elements/desktop/presence-bridge.bst` fails with `Could not find element
… Did you mean 'desktop/presence-bridge.bst'?` — pass `desktop/presence-bridge.bst`. The element
directories are exactly `core/`, `desktop/`, `config/`, `stacks/`, `oci/`,
`overrides/`, `deps/`, `dev/`, `plugins/`. There is no per-distro top-level element
directory here — a `krytis/` one has never existed, and neither has the `components/`
or `bootstrap/` layout; those names belong to freedesktop-sdk's own tree, reachable
only through the junction prefix.

## Variables

| Variable | Expands to | Notes |
|----------|-----------|-------|
| `%{install-root}` | Staging directory | Always prefix install paths with this |
| `%{prefix}` | `/usr` | |
| `%{bindir}` | `/usr/bin` | |
| `%{libdir}` | `/usr/lib/x86_64-linux-gnu` | **Multiarch path** — not `/usr/lib`. Use for `.so` files and PAM modules |
| `%{indep-libdir}` | `/usr/lib` | Use for systemd units, presets, sysusers, tmpfiles |
| `%{datadir}` | `/usr/share` | |
| `%{sysconfdir}` | `/etc` | Avoid — prefer `/usr/lib` paths for image content |
| `%{install-extra}` | the license-file harvester from freedesktop-sdk's own `include/install-extra.yml` (that file lives in the junction, not in this repo), **not** a re-invocation of the plugin's real install step | For `cmake`/`autotools`/`make`/`makemaker`/`meson`/`pyproject`, fdsdk appends it to the plugin's default `install-commands`, so elements that keep the default or extend it with `(>):` get it for free. A plain `install-commands:` list replaces that default and the harvest with it: end such a list with `%{install-extra}`. `kind: manual` always needs it written explicitly (absent from that append list). See § Overriding `install-commands` on a buildsystem element below |
| `%{go-arch}` | `amd64`/`arm64` | Defined in project.conf per-arch |
| `%{arch}` | `x86_64`/`aarch64` | Raw architecture name |

### Per-kind defaults go in `elements:`, not `variables:` — project variables lose to plugin defaults

To change a variable for *every* element of one kind, use project.conf's top-level `elements:`
block, keyed by plugin kind:

```yaml
elements:
  meson:
    variables:
      meson-global: >-
        --buildtype=debugoptimized
        -Db_ndebug=true
        -Dwerror=false
```

Putting the same key under the top-level `variables:` block **silently does nothing** when the
plugin declares its own default. The meson plugin ships `meson-global: ''` in its
`meson.yaml`, and that beats a project-level variable — so the value composes away with no
error, no warning, and a `bst show --deps none --format '%{vars}'` that still prints the key
empty. That empty print is the tell; check it after any project-wide variable change.

freedesktop-sdk does exactly this in its own `project.conf`:

```yaml
elements:
  autotools:
    (@): include/_private/autotools-conf.yml
  meson:
    (@): include/_private/meson-conf.yml
```

### freedesktop-sdk's `include/_private/` config is not inherited across the junction

krytis gets fdsdk's *elements* through the junction, but none of its `_private` build
configuration — that whole directory lives in freedesktop-sdk's tree, not in this repo.
Concretely (#604): fdsdk sets `--buildtype=plain` for its own meson elements in its
`include/_private/meson-conf.yml`, krytis inherited nothing, and krytis's meson elements
therefore used **meson's own default buildtype — `debug`**, with `b_ndebug=false`, so `NDEBUG`
was never defined. Asserts and anything else behind `#ifndef NDEBUG` shipped, and nothing
warned about it.

What krytis *does* inherit is the compiler environment. fdsdk's `include/flags.yml` exports
`CFLAGS`/`CXXFLAGS="-O2 -pipe -g …"`, `include/runtime.yml` includes it, and krytis's
`project.conf` includes `freedesktop-sdk.bst:include/runtime.yml` on its first lines — since
the first commit (`767ec87`). So the `debug` build type never meant `-O0` here: meson puts
`CFLAGS` *after* its own build-type flags and gcc takes the last `-O` (meson 1.7.0,
`CFLAGS="-O2 -pipe -g"`, one-file project, `compile_commands.json`):

| `--buildtype` | compile line (flags only) |
|---|---|
| `debug` | `-O0 -g -O2 -pipe -g` |
| `plain` | `-O2 -pipe -g` |
| `debugoptimized` | `-O2 -g -O2 -pipe -g` |

Every one of them compiles at `-O2 -g`. #604 was an `NDEBUG` bug, not an optimisation bug.
Check it with `bst show --deps none --format '%{env}' <element>`. The key is `%{env}`:
`%{environment}` is not a format key and dies with a Python traceback ending in
`KeyError: 'environment'` — not an empty result, so do not read it as "no `CFLAGS`".

It surfaced only because noctalia compiles a red `DEBUG` pill into its bar under
`#ifndef NDEBUG`. Generalise the detection, not the fix: `strings <binary> | grep -c` for a
symbol that upstream guards behind `NDEBUG` is a cheap way to prove which build type actually
reached the image.

krytis uses `--buildtype=debugoptimized -Db_ndebug=true -Dwerror=false`:

- `b_ndebug=true` is the setting that does the work. Not `if-release`: that only fires for
  `release`/`plain` buildtypes, so it would do nothing under `debugoptimized`.
- `debugoptimized` is a no-op for `-O`/`-g` given `CFLAGS`, but it sets meson's `debug`
  option to true, and some projects read `get_option('debug')` directly — systemd's
  `src/boot/meson.build` turns on `EFI_DEBUG` from it (see
  [secure-boot.md](secure-boot.md) § The `systemd-boot@` serial banner is a debug artefact).
  `plain` would compile identically everywhere else, but switching re-keys every krytis meson
  element, so it stays unless a project's use of the option argues otherwise. The `-g` that
  `%{strip-binaries}` splits into `%{debugdir}` via `freedesktop-sdk-stripper` comes from
  `CFLAGS` too; scope it correctly, though: the **OCI image excludes the `debug` domain**
  (`elements/oci/krytis/filesystem.bst` and `runtime.bst` both `exclude: - debug`), so the
  shipped image carries no `.debug` files either way — one glibc `ld-linux` file aside. The `-g`
  is for the *artifacts*, i.e. `bst artifact checkout` and any future debuginfo work, not for
  image size. Don't verify it against the image and conclude it broke.
- `werror=false` is a consequence of `b_ndebug`, not an unrelated opinion: with `NDEBUG`
  defined, glibc's `assert()` expands to nothing, so any local that exists only to be asserted
  on becomes an unused variable and an upstream built with `-Werror` then fails. wlroots 0.20.1
  does exactly that in `render/pass.c:22`. Warnings are still printed; they just stop being
  fatal. (Not every project's `assert()` is glibc's — systemd's turns into
  `__builtin_unreachable()` under `NDEBUG`. That is one reason #1108 decided to ship systemd
  *without* it, as gnome-build-meta builds it.)

`b_ndebug=true` is not redundant with upstream's own defaults, and this is the subtle part.
noctalia's `meson.build` declares `default_options: ['b_ndebug=if-release', …]` — which reads
like the project already handles it, but `if-release` never fires under meson's default `debug`
buildtype, so asserts stayed on and its `#ifndef NDEBUG` bar pill kept shipping. A command-line
`-Db_ndebug=true` beats `default_options`; matching upstream's *spelling* would have changed
nothing.

#605 measured the change on `overrides/systemd-base.bst`, krytis's systemd-base mirror at the
time (since dropped, #483): same element, same `ninja -v` log, `-O0` lines 1752 → 0 and
`-DNDEBUG` lines 0 → 1752. The `-DNDEBUG` half is real. The `-O0` half counted lines that
*contained* `-O0`, every one of which also carried a later `-O2` from `CFLAGS` — so it
measured a flag that never took effect, and the "1752 translation units at `-O0`" reading that
came with it was wrong. `desktop/mesa-all-codecs.bst` sets `-Db_ndebug=true` in its own
`meson-local` (redundant with the global, but left in place: removing it would change the
resolved command line and force a mesa rebuild for no behavioural gain).

Count the *last* `-O` per compile line, never the presence of one; and do not compare build
logs across *different* elements — verbosity and vendored sub-builds make the counts
incomparable. Compare one element against itself, or read the resolved command with
`bst show --deps none --format '%{config}'`.

## Element Kinds

| Kind | Use case |
|------|----------|
| `manual` | Custom build/install, config-only elements, pre-built binaries |
| `meson` | C/C++ projects with Meson build system |
| `make` | Makefile projects, Rust (with cargo2 sources) |
| `autotools` | Legacy C projects |
| `cmake` | CMake projects |
| `import` | Direct file placement, no build step |
| `stack` | Dependency aggregation — **produces zero filesystem output** |
| `compose` | Layer filtering (exclude debug/devel splits) |
| `script` | OCI image assembly |
| `collect_initial_scripts` | Collect systemd presets/sysusers/tmpfiles from the dep tree |
| `filter` | Pass through only a subset of one dep's output (e.g. the arch-specific paths of a cross-compiled element) |

**Never type a layer element as `kind: stack`.** A stack builds successfully but the OCI layer is silently empty. Verify with `grep '^kind:' elements/oci/krytis/filesystem.bst` — must show `kind: compose`.

**Every kind above is a core BuildStream plugin** (`buildstream/plugins/elements/`) — none needs a `plugins:` entry in `project.conf`. That includes `filter`, which reads like an add-on but is not. Only third-party kinds (`cargo2`, `git_repo`, … from `buildstream-plugins`/`-community`) require registration.

## Source Kinds

| Kind | Use case |
|------|---------|
| `git_repo` | Most elements |
| `git_module` | A dependency vendors its own deps as git submodules (`.gitmodules`). Use this for each submodule path — `git_repo` + a manual `directory:` checks the submodule out but does **not** register it with `bst source track`, so `bst source track` silently stops updating that submodule while the parent ref keeps tracking (the update-path-gate blind spot § Update path gate options calls out for `tar`/`remote` also applies here). See zirconium-hawaii's gamescope element for the fix. |
| `tar` | Release tarballs. Use `base-dir: ""` if tarball has no wrapping dir. |
| `remote` | Single file download (not extracted). Use `directory:` to place it. |
| `local` | Files from the repo's `files/` directory |
| `cargo2` | Rust crate vendoring — always generated, never hand-written |
| `go_module` | Go module deps, one source per module, each with its own ref |
| `go_mod_vendor` | Go deps for a `git_repo` checkout, regenerated from its `go.sum` by `bst source track`. Since buildstream-plugins-community 2.5.0 (krytis pins it, but `project.conf` doesn't register it yet). See § `kind: go_mod_vendor` builds a Go program from source |
| `patch_queue` | Apply a patches directory. **Only add to an element when patches exist** — omit it when the directory would be empty. `git apply` is run on every file in the directory so any non-patch file (e.g. `.gitkeep`) causes a fatal error. |

## Command Hooks

| Syntax | Meaning |
|--------|---------|
| `(>):` | Append to the element kind's inherited command list |
| `(<):` | Prepend to the inherited command list |
| `(@):` | Include a YAML file |
| `(?):` | Conditional block (evaluates options like `arch`) |

Always end a `kind: manual` element's `install-commands` with `- "%{install-extra}"`
— that plugin kind has no default install step and no auto-append (see below), so
this is the only way it gets the license-harvest step at all.

## Overriding `install-commands` on a buildsystem element replaces the real install step

*Discovered implementing #222's `desktop/ananicy-cpp.bst` — the build/link succeeded
and `install-commands` "succeeded" while silently producing a near-empty artifact.*

`%{install-extra}` is the license-file harvester from freedesktop-sdk's own
`include/install-extra.yml` (a junction-side file, not one of ours),
not a re-invocation of a buildsystem plugin's real install step. For `cmake`,
`autotools`, `make`, `makemaker`, `meson`, and `pyproject`, fdsdk's project-wide
`elements: <kind>: config: install-commands: (>): ["%{install-extra}"]` block
appends it to the plugin's **default** list, so an element that keeps that default,
or extends it with `(>):`, gets the harvest without writing `%{install-extra}` itself
(check `desktop/nlohmann-json.bst`, `desktop/spdlog.bst`: neither has a `config:`
block, neither mentions it).

Overriding `config: install-commands:` on one of these kinds **replaces** the
plugin's own default entirely — for `cmake` that default is the `%{make-install}`
variable (`env DESTDIR="%{install-root}" cmake --build %{build-dir} --target
install`), not `%{install-extra}`. Writing `- '%{install-extra}'` where you meant
"now actually install it" is a silent no-op: the configure/build commands still run
and succeed, `install-commands` "succeeds", and the cached artifact ships whatever
partial content your own custom commands happened to produce — no compile error,
no BST warning. Only checking out the artifact (or a downstream consumer failing to
find the binary) surfaces it.

If a custom `install-commands` override needs to post-process a file the build
produces (e.g. `sed`-patching a systemd unit the plugin's own install step writes),
include the buildsystem's real install variable explicitly and run it **first**:

```yaml
config:
  install-commands:
  - |
    %{make-install}
  - |
    sed -i '...' "%{install-root}%{indep-libdir}/systemd/system/foo.service"
  - "%{install-extra}"
```

**A plain list also drops the license harvest**, so end it with `%{install-extra}`
as above. fdsdk's append lands on the default list, and a plain `install-commands:`
list replaces that already-combined list, harvest included. No warning, no failure:
the artifact just has no `/usr/share/licenses/krytis/<name>/`. Check with
`mise run bst show --deps none --format '%{config}' <element>` and look for the
`COPYING*`/`LICEN*` loop at the end of `install-commands`. zirconium-hawaii fixed the
same bug across its elements in `e5cf748` (2026-11), and this section said the
opposite until the 2026-12-08 upstream-lessons pass.

When the custom commands only post-process what the real install step wrote, prefer
`(>):`, which keeps the default install and the harvest and runs your commands after
both:

```yaml
config:
  install-commands:
    (>):
    - sed -i '...' "%{install-root}%{indep-libdir}/systemd/system/foo.service"
```

Run `mise run license-harvest-check` to reproduce the Static gates check.
It parses YAML so a comment naming `%{install-extra}` cannot mask a missing
command (#1976). A plain list or `(=):` replaces the SDK default, while
`(>):` and `(<):` preserve it. Manual elements with external sources need
the command explicitly unless listed as build-only in the task. Keep the
default safe even when sources are conditional. The check inspects each
`(?)` replacement independently of the host architecture.

The check verifies the command, not the payload. The SDK scans the source
tree, so extract packages before harvesting. A standalone binary supplies
no matching license file. When a release omits the license, pin it separately
at the same upstream tag and update both pins together. Stage archives that
install with a wildcard in their own directory so the wildcard excludes the
extra source (see `desktop/zen-browser.bst`). Check for actual files under
`/usr/share/licenses/krytis/<name>/` in the built image (#1981).

## `kind: manual` sandbox commands need `runtime-gnu.bst`, not bare `runtime-minimal.bst`

*Discovered via #674's investigation, 2026-08-31 — the fdsdk-26.08 `gcc-libs`
precondition check flagged in the `upstream-lessons` pass.*

freedesktop-sdk 26.08 slimmed `public-stacks/runtime-minimal.bst` down to
**libraries only** — `glibc`, `symlinks`, `gcc-libs`, `utf-locale`. No shell, no
coreutils. `bash`/`coreutils` moved into `public-stacks/runtime-gnu.bst`
(`runtime-minimal.bst` + `bash` + `coreutils`). On the previous fdsdk cycle
(25.08), `runtime-minimal.bst` carried a shell itself — several examples in this
file (and in shipped elements, before they were fixed) predate the split and
still show the old, now-broken shape.

**A `kind: manual` element has no other source of a shell.** Its `install-commands`
run directly against whatever `build-depends:`/`depends:` staged — if that's bare
`runtime-minimal.bst`, there is no `bash`, no `install`, nothing. Every `kind: manual`
element in this repo depends on `public-stacks/runtime-gnu.bst` (build-depends or
depends, both stage into the sandbox) for exactly this reason; verified
exhaustively across all `kind: manual` elements in #674.

**This does not apply to `kind: make`/`kind: cmake`/`kind: meson` elements** —
their `build-depends:` buildsystem stack (`buildsystem-make.bst`,
`buildsystem-cmake.bst`, `buildsystem-meson.bst`) already depends on
`runtime-gnu.bst` itself to supply its own build tooling, so `depends:
runtime-minimal.bst` alone is fine there — see freedesktop-sdk's own
`components/abseil-cpp.bst` (`buildsystem-cmake.bst` build-depend, bare `runtime-minimal.bst`
depend) and the Rust/Cargo and SVG-icon-theme
patterns later in this file, all of which correctly use `runtime-minimal.bst` in
`depends:` under a buildsystem `build-depends:`.

If you're writing a new `kind: manual` element: use `runtime-gnu.bst`. If you're
reading an older example anywhere (including elsewhere in this file) that shows
bare `runtime-minimal.bst` on a `kind: manual` element, it predates the fdsdk
26.08 split — fix it in place rather than copying it forward.

## An integration command's tools are not implied by the element that ships it

*Discovered via #1001, 2026-09-30 — `bst artifact checkout desktop/oo7.bst` printed
`cracklib-format: line 15: gzip: command not found` and then `SUCCESS Running commands`.*

`public: bst: integration-commands` run at stage time against **whatever closure is
staged** — the image compose, or the runtime closure of the element you `bst artifact
checkout` — not against the closure of the element that declares them. BuildStream runs
each one as `sh -e -c <command>` (`buildstream/element.py`, `Element.integrate`) and
judges it by exit status alone. A missing tool therefore fails loudly only when it is
called at the top level of the command. It succeeds silently when it sits in a
non-final pipeline stage, or inside a helper script that has no `set -e`.

freedesktop-sdk's `components/cracklib.bst` hits both. Its integration command runs
`create-cracklib-dict`, which is `exec cracklib-format "$@" | cracklib-packer`, and
`cracklib-format` is a `set -e`-less `/bin/sh` script whose first stage is `gzip -cdf`,
followed by `grep`/`tr`/`cut`/`sort`. The element's own runtime closure
(`mise run bst show --deps run --format '%{name}' freedesktop-sdk.bst:components/cracklib.bst`)
is `runtime-minimal.bst` + `zlib-ng` + `bootstrap/grep.bst`. No sh, no coreutils, no
gzip. `runtime-gnu.bst` supplies sh and coreutils in practice, but not gzip. So any
closure without gzip feeds `cracklib-packer` nothing, and it **writes no files at all**:

- `/usr/share/cracklib/pw_dict.{pwd,pwi}` are gone (the command `rm -f`s them first).
- libpwquality answers every password with `error loading dictionary`, so
  `pam_pwquality` (`requisite` in `system-auth`/`password-auth`,
  `elements/config/u2f-config.bst`) rejects **every** password change. #1001 predicted
  an empty dictionary that accepts everything. Reproducing it in a derived image shows
  it fails closed instead.
- `cracklib-check` prints `error loading dictionary` and **exits 0**, so it cannot be
  used as an assertion.

Before fdsdk 26.08.5, the shipped image was correct only because its full closure happened to stage gzip.
`mise run cracklib-dict-check` (the last step of `mise run build`, so `publish.yml`
runs it too) turns that into an assertion. It runs `pwscore` inside the image, which
goes through libpwquality and `pwquality.conf`'s `dictpath` the way PAM does, and it
passes only when a 14-letter dictionary word is rejected *as a dictionary word*.

**The real fix was upstream, one line:** add `bootstrap/gzip.bst` to `cracklib.bst`'s
`runtime-depends:`, next to the existing `bootstrap/grep.bst # needed for
create-cracklib-dict`. The gap dates from fdsdk !14813, which swapped `bootstrap-import.bst`
for `runtime-minimal.bst` and re-added grep but not gzip. krytis carries no
override for it: overriding `components/cracklib.bst` means mirroring an fdsdk element,
which then needs its own drift check (see `mise run gnome-disk-utility-check`), and the
gate already stops a regression from shipping. Reported upstream as
[freedesktop-sdk#2097](https://gitlab.com/freedesktop-sdk/freedesktop-sdk/-/work_items/2097)
(closed 2026-11-23). Fixed in fdsdk 26.08.5, whose `components/cracklib.bst` lists
`components/gzip.bst` in `runtime-depends`; krytis got it with the 26.08.5 bump (#1819),
which closed #1041 on 2026-12-01. `cracklib-dict-check` stays in `mise run build` as a
guard.

**Inventory of the rest** (2026-09-30, fdsdk 26.08.2). Dump `%{public}` for the whole
graph with `mise run bst show --deps all --format $'@@ELEM %{name}\n%{public}'
oci/krytis/image.bst`. The `\n` is required, because `%{public}` does not start on a new
line and without it the name is glued to the first YAML key. Then split on `@@ELEM`,
strip ANSI codes, and parse each chunk's YAML body. 25 elements carry
`integration-commands`. For every tool they call,
`command -v` plus `head -1` inside `localhost/krytis:latest` showed one of two cases.

- **ELF binaries:** `ldconfig`, `localedef`, `fc-cache`, `glib-compile-schemas`,
  `gio-querymodules`, `gtk-update-icon-cache`, `gtk-query-immodules-3.0`,
  `update-mime-database`, `update-desktop-database`, `xmlcatalog`, `trust`, `dconf`,
  `python3`.
- **The only other script:** `update-ca-trust`, which is `set -eu` with no pipelines.

`install-info`, `dot` and `hotdoc` are absent from the image; their elements (texinfo,
graphviz, hotdoc) are build-only. None of these tools appears in a non-final pipeline
stage or an `if` condition, so under `sh -e` a missing one fails the stage. cracklib is
the only silent case. Re-run the inventory after an fdsdk or gnome-build-meta junction
bump.

**When writing integration commands in a krytis element:** list every tool the command
runs in `runtime-depends:`, even ones that are "always there". Don't put a tool that
might be missing anywhere except the final stage of a pipeline. End the command with an
assertion on what it produced (`test -s <output>`), not on its exit status.

## System-wide mise tasks via BST element

**File-task directory scanning only applies to project configs.** Mise does NOT scan `/etc/mise/tasks/` automatically even if `/etc/mise/config.toml` exists. Tasks must be declared explicitly with `[tasks.*]` TOML blocks pointing to the script files, either in `/etc/mise/config.toml` or in a `/etc/mise/conf.d/*.toml` fragment. Ship both: the scripts (for execution) and the TOML (for discovery).

**A second element declaring tasks uses a `conf.d` fragment, never `config.toml`.** `config/fido2-tasks.bst` owns `/etc/mise/config.toml`; another element installing it is an overlap. mise loads `[tasks.*]` from `/etc/mise/conf.d/<name>.toml` with no `config.toml` present at all (checked 2026-10-11 with mise 2026.10.7: `MISE_SYSTEM_CONFIG_DIR=<dir>` holding only `conf.d/pb.toml`, run from a directory with no project config, lists and runs the task). One-line tasks need no script file: `desktop/presence-bridge.bst` heredocs `/etc/mise/conf.d/presence-bridge.toml` with inline `run = "presence-bridge service install"` / `uninstall` strings. Keeping service lifecycle policy in the binary means `cargo install` users and krytis's system tasks take the same path; on krytis, the command finds the packaged unit and only runs `systemctl --user enable|disable --now`.

Use quoted keys for namespace separators: `[tasks."fido2:enroll"]`.

Pattern (`elements/config/fido2-tasks.bst` + `files/fido2-tasks/config.toml`):

**BST element:**
```yaml
kind: manual

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- core/mise.bst  # runtime dep — mise must be on the image

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    for script in enroll enroll-luks status test-sudo; do
      install -Dm755 "fido2/${script}" \
        "%{install-root}%{sysconfdir}/mise/tasks/fido2/${script}"
    done
    install -Dm644 config.toml \
      "%{install-root}%{sysconfdir}/mise/config.toml"
  - '%{install-extra}'

sources:
- kind: local
  path: files/fido2-tasks
```

**`files/fido2-tasks/config.toml`:**
```toml
# Tasks must be declared here — file-task scanning only applies to project configs.

[tasks."fido2:enroll"]
run = "/etc/mise/tasks/fido2/enroll"
description = "Enroll a FIDO2 security key for sudo / login"
```

Key points:
- `depends: core/mise.bst` — scripts are useless without mise; declaring the dep makes it explicit
- Scripts must be executable (755) and have a `#MISE description="…"` header so `mise tasks` lists them
- The `local` source path must be relative to the project root (`files/fido2-tasks`, not absolute)
- Use this pattern for user-facing ops tasks shipped in the OCI image (enrollment, diagnostics, etc.)

## Prebuilt Binary Elements — Sandbox Tool Availability

`runtime-gnu.bst` provides a shell and `install` (via `bash`+`coreutils` — see §
`kind: manual` sandbox commands need `runtime-gnu.bst` above), but **not** `find`,
`grep`, `sed`, or other GNU coreutils/findutils packages — those are separate fdsdk
components (`components/grep.bst`, `components/sed.bst`, `components/findutils.bst`,
etc.), not part of `coreutils` itself. Prebuilt binary elements that use these tools
in `install-commands` will fail with `command not found` (exitcode 127).

Fix: use direct paths. BST's `kind: tar` source **strips the single top-level directory by default** (same as `tar --strip-components=1`). Files from `name_ver_arch/{binary,completions/}` land directly at the staging root. So `binary` is at `./binary`, not `./name_ver_arch/binary`.

```yaml
install-commands:
- install -Dm755 binary "%{install-root}%{bindir}/binary"
- install -Dm644 completions/tool.bash "%{install-root}%{datadir}/bash-completion/completions/tool"
- install -Dm644 completions/tool.fish "%{install-root}%{datadir}/fish/vendor_completions.d/tool.fish"
- install -Dm644 completions/tool.zsh  "%{install-root}%{datadir}/zsh/site-functions/_tool"
- "%{install-extra}"
```

Arch-neutrality: handle via `(?)` source conditionals at the source level — the install commands don't need to vary by arch once the single top-level dir is stripped.

Exception: `base-dir: ""` opts out of the strip (files extract as-is with their original directory structure). See `symbols-nerd-font.bst` for an example where the tarball already has files at root level.

Do **not** add `findutils` as a workaround — it would pull unnecessary build-time deps into a minimal element.

### gum (charmbracelet) — known-working install pattern

gum releases multi-file tarballs (`gum_VER_Linux_ARCH.tar.gz`) that contain the binary, completions, man pages, and a licence. Arch-conditional source block + direct install paths:

```yaml
kind: manual
build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
variables:
  strip-binaries: ''
sources:
- kind: tar
  (?):
  - arch == "x86_64":
      url: github_files:charmbracelet/gum/releases/download/vVER/gum_VER_Linux_x86_64.tar.gz
      ref: <sha256>
  - arch == "aarch64":
      url: github_files:charmbracelet/gum/releases/download/vVER/gum_VER_Linux_arm64.tar.gz
      ref: <sha256>
config:
  strip-commands:
  - ':'
  install-commands:
  - install -Dm755 gum "%{install-root}%{bindir}/gum"
  - install -Dm644 completions/gum.bash "%{install-root}%{datadir}/bash-completion/completions/gum"
  - install -Dm644 completions/gum.fish "%{install-root}%{datadir}/fish/vendor_completions.d/gum.fish"
  - install -Dm644 completions/gum.zsh  "%{install-root}%{datadir}/zsh/site-functions/_gum"
  - "%{install-extra}"
```

`strip-binaries: ''` suppresses BST's default strip pass — gum is a pre-compiled Go binary, stripping it produces an unusable binary.

The completion paths above are the canonical ones (§ Shell completion directories, below).
`elements/core/gum.bst` used the old paths this pattern once taught,
`%{sysconfdir}/bash_completion.d/gum` and `%{datadir}/zsh/vendor-completions/_gum`, until
#1256 moved it.

**`gum style` with flag-like arguments:** when the text argument starts with `-`, gum parses it as its own flag and errors. Use `--` to terminate flag parsing:

```bash
# ❌ fails when VAR expands to e.g. "-N"
gum style --foreground 212 "${VAR}"

# ✅
gum style --foreground 212 -- "${VAR}"
```

**`gum choose` margin flags** are per-item-type (`--header.margin`, `--item.margin`, `--cursor.margin`), not a single `--margin`. All three must be set to get consistent padding.

### Shell completion directories

*Source: zirconium-hawaii `617ff7c`, which defines one variable per shell in its own
`include/install-dirs.yml` (zirconium-hawaii's tree, not krytis's). Mined 2026-10-14.*

| Shell | Directory | File name | When it loads |
|---|---|---|---|
| bash | `%{datadir}/bash-completion/completions/` | `<cmd>` | Lazily: bash-completion 2.x sources it the first time `<cmd>` is completed |
| zsh | `%{datadir}/zsh/site-functions/` | `_<cmd>` | Upstream zsh's default `fpath` |
| fish | `%{datadir}/fish/vendor_completions.d/` | `<cmd>.fish` | fish's vendor completion path |

Two paths look right but aren't:

- `%{sysconfdir}/bash_completion.d/` is bash-completion's **eager** compatibility
  directory. Every file in it is sourced at every interactive shell start. On bootc it also
  puts image content into `/etc`, which is mutable and 3-way merged on upgrade, so a copy
  the user has edited or deleted stops receiving image updates.
- `%{datadir}/zsh/vendor-completions/` is a Debian-only `fpath` entry that Debian's zsh
  package adds. Upstream zsh doesn't search it.

**Each file name has to match its shell.** zsh autoloads only `_<cmd>`, fish loads
`<cmd>.fish` by command name, and bash-completion looks up `<cmd>`. A crossed pair installs
cleanly and never completes anything. Shared directory variables don't prevent this. As of
2026-10-14, after `617ff7c`, zirconium-hawaii's `cli/chezmoi.bst` writes its fish
completion as `_chezmoi` into the fish directory and its zsh completion as `chezmoi.fish`
into the zsh directory. Its `desktop/danksearch.bst` also swaps the fish and zsh output.

**What matters in krytis today.** bash is the only shell in the image. `files/fakecap-manifest.tsv`
(regenerated 2026-10-14) has `/usr/bin/bash` and neither `/usr/bin/zsh` nor `/usr/bin/fish`.
`stacks/base-system.bst` pulls in `freedesktop-sdk.bst:components/bash-completion.bst`. The zsh
and fish files are only used once one of those shells is added.
`grep -rnE 'install .*(bash_completion\.d|vendor-completions)' elements` finds no element on
the wrong paths since #1256 moved `core/gum.bst`, the last one. A bare
`grep -rn 'bash_completion.d' elements` also matches gum's comment explaining the move.

## Config-only Elements

Elements that generate config files inline (heredocs, symlinks, anything computed) use
`kind: manual` and suppress the default strip step. An element that only *copies* repo files
into place should be `kind: import` instead (§ File-drop config elements: `kind: import`).

```yaml
kind: manual

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

config:
  strip-commands:
  - ":"
  install-commands:
  - |
    install -Dm644 /dev/null "%{install-root}%{sysconfdir}/example/config.toml"
    cat > "%{install-root}%{sysconfdir}/example/config.toml" <<'EOF'
    ...
    EOF
  - "%{install-extra}"
```

The `strip-commands: [":"]` is required — the default strip invokes `freedesktop-sdk-stripper` which is not present in `runtime-minimal`.

**Use `install -Dm644 /dev/null "<target>"` + `cat > "<target>" <<'EOF'`, never `install
-Dm644 /dev/stdin "<target>" <<'EOF'`.** *Source: dakota `5e30bde` — "fix(elements): stop
using /dev/stdin for inline file writes".* Under BuildBarn/BuildBox **remote execution**
the build sandbox chroots into the input root, which has no `/dev/stdin` node — the
`install` invocation fails outright with `cannot stat '/dev/stdin': No such file or
directory`. Dakota hit this for real (blocked a distributed build) once remote execution
went live; the two-step form preserves the exact same parent-dir-creation and mode
behavior (`install -D`) and has no such dependency, so it costs nothing even where
remote execution isn't in play. Krytis has no `remote-execution:` block in `project.conf`
today (CAS-only — source/artifact caching, not sandbox execution) so this isn't live yet,
but the single-step form was used at 46 sites across `elements/config/*.bst`,
`core/mise.bst`, `core/pangolin-cli.bst` and others — all latent failures for the day
remote execution is turned on. #735 backported every one of them (2026-09-04), so
`elements/` is uniformly two-step today; keep it that way in new elements.

### The rewrite is not mode-transparent — writable mode first, never `-Dm440`

`install -Dm440 /dev/stdin "<target>" <<'EOF'` worked because a single `install` opens the
target writable, copies, and only *then* `fchmod`s it to 0440. Split into two steps, the
0440 is already in place when `cat >` tries to open the file, and the build sandbox does
not run as root, so DAC applies:

```
sh: line 3: /buildstream-install/etc/sudoers: Permission denied
```

That is exactly how #735 broke `core/sudo-rs.bst` (`/etc/sudoers`, the one 0440 target
among 48 install sites) and with it every `publish` run on `main` — see run
[33872670405](https://github.com/starlit-os/krytis/actions/runs/33872670405). Before
converting a site, check the mode: only modes with an owner write bit (`6xx`, `7xx`)
survive the mechanical rewrite. **And don't "fix" it by chmod'ing after the `cat` — that
is theatre.** BST's CAS stores only an executable bit per file, so every artifact file
arrives in the image as 0644 or 0755 no matter what `install -m` said; the running system
has `/etc/sudoers` at 0644 today, and always has. A genuinely stricter mode has to come
from `public.initial-script`, the same mechanism the setuid bit needs (§ Junction
override: sudo-rs).

**Until #743, no PR gate caught an element that stops building.** `Checks` is static-only,
as `checks.yml`'s own header comment states. The daily cache backstop
in `cache-warm.yml` (`41 1 * * *`) can start hours after 01:41 UTC. Until #741 its build step ended in `set +e` … `exit 0` with a
`::warning::`, so run 33872185343 reported **success** nine minutes after the #735 break
landed, then pushed the failed artifact to the shared cache for `publish` to pull and
discard. That swallow is gone: a cache-warm build failure now fails the run. Warmth is not
lost by failing, because artifacts push to bow as they build and the two reporting steps
carry `if: always()`. A red cache-warm is therefore the earliest signal that `main` does
not build; treat it as such rather than as flake.

On a PR, `build-changed.yml` now builds the elements the PR touches on `krytis-vps`; the
whole job takes about 2 minutes for a rebuilt `core/sudo-rs.bst`. The same check runs
locally as `mise run build-changed`. Re-applying
#735's `-Dm440` to `core/sudo-rs.bst` fails it with the same `Permission denied`. It does
not build reverse dependencies, skips PRs that change `project.conf`, `include/` or a
junction, and skips fork PRs (`docs/skills/ci-runner.md` § PR build gate:
`build-changed.yml` (#743)). To see what actually landed, use `mise run bst -- artifact
checkout <element> --directory /tmp/co`.

## Multi-line YAML Plain Scalars Do Not Shell-Continue

*Source: dakota `b32e6fe` — "fix(audio): unfold pcsp install command; YAML folding emptied
artifact".*

An `install-commands` list item written as a bare (non-block) YAML scalar spanning two
lines via a trailing `\` —

```yaml
install-commands:
- install -Dm644 x \
    "%{install-root}%{sysconfdir}/thing.conf"
```

— does **not** concatenate the way a shell reads a backslash line-continuation. YAML has
no line-continuation escape in a plain scalar: the literal `\` character survives and the
newline folds to a space, so the command BuildStream actually runs contains a stray `\`
token. `install`'s argument parser then silently produces an empty or missing artifact —
**no build error, nothing to grep for in the log.** Always wrap a multi-line
`install-commands`/`build-commands` entry in a `- |` block literal; never rely on a bare
backslash continuation in a plain YAML scalar.

## PAM file routing in fdsdk

When overriding PAM config files, verify which file each service actually reads — not all services use the same include target:

| Service | PAM file used | Source |
|---------|--------------|--------|
| `sudo` | `/etc/pam.d/system-auth` | fdsdk `sudo.bst`: `auth include system-auth` |
| `sshd` | `/etc/pam.d/password-auth` | fdsdk `linux-pam.bst` default |
| `greetd` | `/etc/pam.d/greetd` | `config/greetd-config.bst` (self-contained) |

**`image.bst` strips factory copies, not runtime files.** It removes `/usr/share/factory/etc/pam.d/{other,system-auth}` — the deploy-time `/etc/pam.d/system-auth` is unaffected and present at runtime. An element can override it, but `overlap-whitelist` alone is not the override: the whitelist only permits the collision, and the copy that survives is the one staged last, i.e. the one further down the dependency order. The overriding element also needs a runtime `depends:` on `freedesktop-sdk.bst:components/linux-pam.bst` — see § `overlap-whitelist` permits an overlap; staging order picks the winner.

To add a PAM module to sudo: override `system-auth`, not `password-auth`.
To add a PAM module to greetd: edit `config/greetd-config.bst` directly and add `core/pam-u2f.bst` (or the relevant module) to its `depends:`.

### pam_u2f pinverification: enrollment and PAM config must match

`pinverification` in the PAM config line (`pam_u2f.so cue pinverification`) only works if the credential was enrolled with the correct pamu2fcfg flags. The PAM config and enrollment flags are coupled:

| pamu2fcfg flag | Meaning | Credential flag in u2f_keys |
|---|---|---|
| `-N` / `--pin-verification` | Require PIN (CTAP2 clientPin) | `+pinverification` |
| `-V` / `--user-verification` | Require built-in UV (biometric) | `+userverification` |
| `-P` / `--no-user-presence` | **Allow without touch** — opposite of what you want |

**`-P` is a trap**: it means `--no-user-presence`, not pin. Using `-P` silently creates a weaker credential (no touch required) and the PIN prompt never appears.

Detect which flags to use from `fido2-token -I <device>`:
- `clientPin` in the `options:` line → use `-N`
- `uv retries:` is not `undefined` → device has biometric UV → also use `-V`

YubiKey 5 uses clientPin (PIN entered on host, not on device) → `-N` only. `-V` fails with "does not support built-in user verification" on these keys.

**`fido2-token -L` output has a trailing `:` on device paths** (e.g. `/dev/hidraw3:`). Strip it before passing to `-I`:

```bash
DEVICE=$(fido2-token -L | head -1 | tr -d ':')
fido2-token -I "$DEVICE"
```

Passing the raw `-L` output to `-I` fails silently — `$INFO` is empty, capability detection returns wrong results.

**`fido2-token -I` options format**: capabilities are on one line as a comma-separated list, not as individual `key: true` entries:

```
options: rk, up, noplat, noalwaysUv, credMgmt, authnrCfg, clientPin, largeBlobs
uv retries: undefined
```

Parse with:
```bash
INFO=$(fido2-token -I "$DEVICE" 2>/dev/null)
OPTIONS=$(echo "$INFO" | grep "^options:")
echo "$OPTIONS" | grep -qw "clientPin" && ENROLL_FLAGS+=(-N)
UV_RETRIES=$(echo "$INFO" | grep "^uv retries:" | awk '{print $NF}')
[[ "$UV_RETRIES" != "undefined" ]] && ENROLL_FLAGS+=(-V)
```

The `fido2:enroll` script detects capabilities automatically. If PAM config uses `pinverification`, enrollment must use `-N`. Users must re-enroll after changing flags; old credentials with empty flags won't prompt for PIN.

## OCI Assembly Pipeline

Krytis assembles the image through these elements under `elements/oci/krytis/`.

```
oci/krytis/stack.bst        kind: stack             (dep aggregator — zero filesystem output)
  └── depends on stacks/{base-system,bootc,codecs,desktop,dev-tools}.bst
      + core/linux-cachyos.bst + core/initramfs.bst; carries the
      ostree-convention integration-commands (/home, /opt, /usr/local symlinks)

oci/krytis/runtime.bst      kind: compose           build-depends: stack.bst
  └── exclude: devel, debug, static-blocklist; overlap-whitelist '**/*'
oci/krytis/manifest.bst     kind: collect_manifest  build-depends: stack.bst
  └── writes /usr/manifest.json

oci/krytis/filesystem.bst   kind: compose           build-depends: manifest.bst,
  └── exclude: debug, extra, static-blocklist        runtime.bst,
                                                     freedesktop-sdk.bst:components/gcc.bst,
                                                     dev/libdbus-devel.bst,
                                                     dev/systemd-libs-devel.bst

oci/krytis/init-scripts.bst kind: collect_initial_scripts
  └── build-depends: oci/krytis/stack.bst; writes /initial_scripts

oci/krytis/image-tools.bst  kind: compose           (integrated build tools)
  └── includes metadata-dump.bst and the SDK tools, without split exclusions

oci/krytis/image.bst        kind: script            (rootfs and OCI metadata)
  └── stages filesystem.bst + oci/os-release.bst at /layer, then runs the
      assembly commands below
```

Keep the tools used at `/` in `image-tools.bst` (#2068). BuildStream stages every
location of a script before integrating dependencies at `/`. A root dependency with
integration commands therefore makes the sandbox capture the whole staged
`/layer` during integration, even if the commands only touch the tools. The
compose runs those commands once per tool revision. Keep `init-scripts.bst`
directly on `image.bst` so changes to the image stack leave the tools cached.

### Dropping junction-owned files: delete them in `image.bst`

To keep files a freedesktop-sdk or gnome-build-meta element installs out of the image,
delete them in `oci/krytis/image.bst`'s commands, as for `libgstspotify.so` (#500) and the
installed test suites of gnome-desktop, fwupd and rtkit (#1866). The compose excludes
(`devel`, `debug`, `static-blocklist`) are split domains each junction defines for its own
elements, so krytis can't add a domain there without mirroring every element involved,
and a mirror only to drop files means rebuilding its reverse dependencies. Use plain
`rm`/`rm -r` without `-f`, so the build fails once upstream stops shipping the files and
the command can go. When the files could reappear under another prefix, also fail the
build on a `find` for them, as the installed-tests command does.

### Shipping one element's devel split

`runtime.bst`'s `exclude: [devel, …]` applies to every element at once, so it can't let
one element's headers through. The image already has a second path:
`oci/krytis/filesystem.bst` composes `runtime.bst` plus extra build-dependencies, and
excludes only `debug`, `extra` and `static-blocklist`. Anything listed there ships with
its devel split. The current exceptions, and nothing else (`filesystem.bst`'s
`build-depends`):

- `freedesktop-sdk.bst:components/gcc.bst` and its whole runtime closure. This is why the
  host has `gcc`, `/usr/include` (glibc, zlib, zstd, libelf, …), their `.pc` files and
  `libc.a`/`libstdc++.a`.
- `dev/libdbus-devel.bst` (#1833): libdbus's headers, `dbus-arch-deps.h`, `dbus-1.pc`
  and the `libdbus-1.so` symlink, for `cargo build` of `libdbus-sys` (Axel).
- `dev/systemd-libs-devel.bst` (#1833): systemd-libs' devel split (the sd-* and
  `libudev.h` headers, `libsystemd.pc`, `libudev.pc` and the two `.so` symlinks). Without
  `libsystemd.pc`, `dbus-1` doesn't resolve (see below).
- `dev/prompter-devel.bst` (#2215) selects headers, pkg-config files and linker
  symlinks for native krytis-prompter builds. The 36 filters in `dev/prompter/`
  stage devel files at /input. Their source domains differ. Request only devel,
  since some providers reject an explicit exclusion of the unknown extra domain.
  The script limits headers outside /usr/include to the GLib and Graphene config
  directories. A broad include glob also matches Graphene debug sources.
  Copy only symlinks for .so files to skip GLib test plugins and Cairo tracing.
  The checked-out artifact contained 1,503 files and links (11.99 MiB) at
  924e6f5c, compared with about 71 MiB for whole provider splits.

  On a junction bump, run
  `pkg-config --static --solution gtk4 gtk4-layer-shell-0 gcr-4` inside the
  candidate to inventory private dependencies too. Trace missing modules to
  the provider of each .pc file and refresh the filters and image inventory.
  GCC already supplies zlib. Use dynamic flags to compile and link the probe.

To add one, write a `kind: filter` over the junction element with `include: [devel]`,
`include-orphans: false` and **no `runtime-depends`**, and list it in `filesystem.bst`.
Listing the junction element itself, the way gcc is listed, also ships the devel split of
its whole runtime closure: about 0.9 MiB for libdbus, against 0.13 MiB for the filter.
Check two things before building:
- **The graph:** `mise run bst show --deps run <filter>` lists only the filter itself.
- **The planned contents:** match `mise run bst artifact list-contents <element>` against
  the `devel:` rules that `mise run bst show --deps none --format '%{public}' <element>`
  prints. libdbus's rules put `dbus-arch-deps.h` under `%{libdir}/dbus-1.0/include` and
  the `.so` linker symlink in devel. A missing `dbus-arch-deps.h` breaks
  `pkg-config --cflags dbus-1` users at compile time.

**Follow the `.pc` file's `Requires` and `Requires.private` chain.** pkgconf checks that
every `Requires.private` package exists even for a plain `--cflags`/`--libs`, without
`--static`, and that is what the pkg-config crate runs. fdsdk's `dbus-1.pc` has
`Requires.private: libsystemd >= 209`. With only libdbus's devel split, the first
`devel-exceptions-check` on the built image (from `c7cc941c`, #1833) failed with `Package
'libsystemd', required by 'dbus-1', not found`, even though every dbus file was present.
Ship the required package's whole devel split with a second filter, as
`dev/systemd-libs-devel.bst` does (23 files, about 0.3 MiB), not its `.pc` file alone. A
filter can't pick single files anyway, and a lone `.pc` whose headers and linker symlink
are missing makes `pkg-config --exists` succeed for a package nothing can build against:
configure-time probes then enable the feature and fail at compile or link time instead of
falling back (owner decision on #2008). `libsystemd.pc` and `libudev.pc` have no
`Requires`, so the chain ends there. Before building a new exception, read the
`.pc` file's `Requires*` lines in the artifact
(`mise run bst artifact checkout --directory <dir> <element>`).

The filter's source is the junction element, so it follows the freedesktop-sdk pin.
`update-path-check` needs no entry for it, and no updater is needed. It does need its
`docs/design/image-inventory.md` row, under `oci/krytis/filesystem.bst`. After a build,
`mise run devel-exceptions-check --image <tag>` must pass. It checks the files, runs
`pkg-config` and compiles, links and runs probes against `dbus-1`, `libsystemd`, GTK 4, gtk4-layer-shell and GCR 4.

A **tool** whose binary is in its element's runtime split, such as pkgconf
(`components/pkg-config.bst`), belongs in a stack (`stacks/dev-tools.bst`), not in
`filesystem.bst`. The stack is what `oci/krytis/manifest.bst` collects, so the tool then
appears in the in-image `/usr/manifest.json`.

The bar for a new exception is a host-side workflow that fails without it.

### `collect_initial_scripts` must build-depend on the element the image composes from

The plugin collects systemd presets, sysusers and tmpfiles from the dependency
subtree of **its own** `build-depends:`. Anything contributed by an element that
is in the OCI stack's subtree but not in that one is silently absent from
`/initial_scripts`, and `prepare-image.sh --initscripts` then applies a partial
set with no error and no missing-file diagnostic. So the dep root must be the
same element the image actually composes from, never an inner stack.

zirconium-hawaii `e823d7d` repointed its own `init-scripts.bst` from
`stacks/zirconium.bst` to `oci/zirconium/stack.bst` for exactly this reason; the
commit body calls the original "a dumb mistake that so far hasn't costed me
anything, but it definitely could cause issues down the line".

**krytis had the same mismatch until #934.** `elements/oci/krytis/init-scripts.bst`
build-depended `stacks/base-system.bst` + `stacks/bootc.bst`, while the composed
root is `oci/krytis/filesystem.bst` → `oci/krytis/runtime.bst` →
`oci/krytis/stack.bst`, and that stack also pulls `stacks/{codecs,desktop,dev-tools}.bst`,
`core/linux-cachyos.bst` and `core/initramfs.bst` (`elements/oci/krytis/stack.bst:3-10`).
Presets, sysusers and tmpfiles contributed by those five were collected by nothing.
The fix was one substitution — `build-depends: [oci/krytis/stack.bst]`.

Its sibling collector was right all along: `oci/krytis/manifest.bst`
(`kind: collect_manifest`) has build-depended on `stack.bst` since it was written,
so the SBOM covered the whole image while `/initial_scripts` covered two stacks of
it. Two collectors over the same image with different dep roots is the shape to
grep for — they should agree, and the one that disagrees is the bug.

**The class is undetectable without comparing artifacts.** The symptom is a preset
or sysuser that exists in an element and not in the image: no error, no missing-file
diagnostic, nothing in a build log, and `mise run validate` resolves the graph
without ever composing it. Checking it means diffing `/initial_scripts` between the
two dep roots, which is what #934's PR records.

### OCI script assembly order (strict)

The `image.bst` script must run steps in this order:

1. `prepare-image.sh` — sets up ostree-compatible filesystem layout, handles `/etc` → `/usr/etc` merging
2. `systemd-sysusers --root /layer` — create system users from sysusers.d
3. the factory/cleanup `rm`s — swap in `core/os-release.bst`'s `issue`, drop the `pam.d/{other,system-auth}` factory copies, `/usr/bin/chsh` and `/var/db/Makefile`
4. `glib-compile-schemas /layer/usr/share/glib-2.0/schemas`
5. `ldconfig -r /layer -f /etc/ld.so.conf.build` (see § `ldconfig -r <root>` below)
6. `FONTCONFIG_SYSROOT=/layer fc-cache -f`
7. `oci-metadata-dump --architecture "%{go-arch}" /layer` — record the modes, owners and
   xattrs the CAS will drop, plus the image architecture, in a header line the assembler
   requires

There is no `build-oci` step any more (#2078): the artifact is `/layer` itself
(`install-root: /layer`), and `load-image` assembles the OCI layer outside BuildStream
(`docs/skills/mise.md` § How `load-image` builds `krytis-input` (#2078)). The dump has to stay
**last**: anything after it that changes a mode, an owner or a capability would be
silently dropped from the image, because the CAS keeps only the executable bit.

### `ldconfig -r <root>` in the BST sandbox needs a build-only config file

`/etc/ld.so.conf.d/*.conf` entries are worthless unless `image.bst`'s `ldconfig -r /layer`
actually reads them, and the obvious invocations do not. `image.bst` carried this bug from
the day the call was added: `00_mesa.conf` and `codecs-extra.conf` were both present in the
image and both absent from `/etc/ld.so.cache`, so `config/codecs-extra-ldconfig.bst` had
never once worked. Two glibc behaviours combine (`elf/ldconfig.c`):

1. **`-r` is only "virtual" when the real `chroot()` fails.** `main()` tries
   `chroot(opt_chroot)` first and, on success, sets `opt_chroot = NULL` — every later path
   is then plain. The unprivileged BST sandbox has no `CAP_SYS_CHROOT`, so the call fails
   and `opt_chroot` stays set, meaning **every** path — including `-f` — is run through
   `chroot_canon()`. `-f /layer/etc/ld.so.conf` therefore resolves to
   `/layer/layer/etc/ld.so.conf`, misses, and `parse_conf` returns **silently**: exit 0,
   nothing on stderr, cache holding only the default trusted dirs. This is why testing the
   command in a privileged `podman run` is misleading — there `chroot()` succeeds and the
   same line works.
2. **With `opt_chroot` set, a relative `include` is fatal.** `parse_conf_include()` starts
   with `if (opt_chroot != NULL && pattern[0] != '/') error (EXIT_FAILURE, …)` →
   `need absolute file name for configuration file when using -r`. fdsdk's
   `/etc/ld.so.conf` ships `include ld.so.conf.d/*.conf`, i.e. relative — so both
   `-f /etc/ld.so.conf` and omitting `-f` (which defaults to the same file) hard-fail.

Working form — a build-only config carrying the absolute include, deleted afterwards so the
shipped `/etc/ld.so.conf` (correct for the unchrooted ldconfig on a booted system) is
untouched:

```bash
printf 'include /etc/ld.so.conf.d/*.conf\n' > /layer/etc/ld.so.conf.build
ldconfig -r /layer -f /etc/ld.so.conf.build
rm /layer/etc/ld.so.conf.build
```

The standard search paths are always added on top (`add_system_dir (SLIBDIR/LIBDIR)` runs
unconditionally after `parse_conf`), so nothing is lost by not reading the shipped file.

Verify on the built image, never on the build succeeding — failure mode 1 is invisible:

```bash
podman run --rm --entrypoint= localhost/krytis:latest \
  sh -c 'ldconfig -p | grep -c GL/default'   # must be non-zero
```

To experiment with ldconfig under the same constraints the assembly script has, use
`mise run bst shell --build oci/krytis/image.bst -- sh -c '…'` — a privileged container is
not a valid stand-in.

### Stage a dependency into the install root instead of re-installing its files

A derived element that needs everything a base element produces should stage that
element *at the install root* rather than copying files out of it by hand:

```yaml
build-depends:
  - filename: core/os-release.bst
    config:
      location: "%{install-root}"
```

Everything the base element installs is then carried into the derived artifact as
that element's own content — which removes the hand-written `install -D`/`ln -sf`
lines *and* the `overlap-whitelist` they require, because there is no second copy
to collide. zirconium-hawaii `793e241` deleted a five-path whitelist, three
`install -Dm0644` lines and two `ln -sf` lines in one refactor.

**Drift is the argument, not line count.** With the manual copy, adding a file to
the base element silently fails to reach the image: the base element builds, the
derived element installs exactly the paths it always did, nothing warns.

`elements/oci/os-release.bst` is the exact pre-refactor shape: a five-path
`overlap-whitelist` (`/etc/{os-release,system-release,issue}`,
`/usr/lib/{os-release,system-release}`), three `install -Dm0644`
copies out of `core/os-release.bst`'s output and two `ln -sf`
— with no local work left since the version stamp moved to
`scripts/oci-assemble.py` (#2065). The mechanism is already in-tree:
`oci/krytis/image.bst:10-15` stages `filesystem.bst` and `os-release.bst` at
`location: /layer`. Only this application of it is missing.

## Compose Element Structure

```yaml
kind: compose

build-depends:
  - oci/krytis/manifest.bst
  - oci/krytis/runtime.bst
  - freedesktop-sdk.bst:components/gcc.bst

config:
  exclude:
    - debug
    - extra
    - static-blocklist
```

The `exclude:` list here keeps `devel`, which `runtime.bst` strips. So `gcc.bst`, its
runtime closure's devel files and `dev/libdbus-devel.bst` **do ship in the image**
(`/usr/bin/gcc`, `/usr/include`). They are `build-depends` of this compose, not part of
`stack.bst`. That keeps them out of `runtime.bst`'s output and out of the in-image
`/usr/manifest.json`, which `manifest.bst` collects from `stack.bst`. They are still in
the SPDX SBOM that `mise run sbom` and `vuln-scan` build from `oci/krytis/image.bst
--deps all`, so Grype scans them. See § Shipping one element's devel split.

## Weak keys only bite under `--no-strict`, and krytis is strict by default

**Symptom this section used to describe:** you added an element to the aggregating
`kind: stack`, the build succeeded, and the package was missing from the final image.

**Mechanism:** in non-strict mode BST computes a *weak* cache key for a `kind: stack`
element from its direct dependency **names** only, not their content — so adding an
element to the stack does not move the key and the downstream compose is treated as a
cache hit.

**But it is not reachable here by default.** BuildStream 2's `strict` setting defaults to
**true** (`buildstream/_context.py`: `overrides.get_bool("strict", default=True)`), and
neither `project.conf` nor `mise/tasks/bst` turns it off — `mise/tasks/bst`'s
`DEFAULT_FLAGS` is `-o x86_64_v3 true --no-interactive`. You only get weak keys by asking
for them, with the **global** `--no-strict`.

**And the old fix command was never valid.** `bst build --no-cache-buildtrees` errors with
`No such option '--no-cache-buildtrees'`; `--cache-buildtrees [always|auto|never]` is a
*global* option and controls build-tree capture, not cache keys. The strictness switch is
the global `--strict` / `--no-strict`, and global options go before the subcommand — which
`mise/tasks/bst` allows because it appends `"$@"` after its own flags:

```bash
mise run bst -- --strict build oci/krytis/image.bst
```

**When to expect this:** only after an explicit `--no-strict`, or a user config setting
`projects: krytis: strict: False`. The "built fine, missing from the image" symptom seen on
`main` is far more often a *cached failed artifact being replayed* — see § A cached failed
artifact is replayed, not rebuilt.

There is also no `deps.bst` in this repo: a new element is wired in by adding it to one of
`elements/stacks/*.bst`, which `oci/krytis/stack.bst` aggregates.

## Artifact Checkouts: Always Use `/tmp`

Large artifact checkouts expand to gigabytes and tens of thousands of files. Never place them under the repo directory:

```bash
# ❌ pollutes git status, bloats the agent's file index
mise run bst -- artifact checkout desktop/<name>.bst --directory .build-out

# ✅ always use /tmp
OUTDIR=$(mktemp -d /tmp/krytis-checkout-XXXXXX)
mise run bst -- artifact checkout desktop/<name>.bst --directory "$OUTDIR"
rm -rf "$OUTDIR"   # clean up when done
```

**To list or attribute one element's own files, pass `--deps none`.** `bst artifact checkout`
defaults to `--deps run`, so without it the checkout also holds the element's whole runtime
closure (CA bundles, pcsc config and so on). Feeding that to `files/fakecap-manifest.tsv`
would credit other elements' files to yours.

**Don't pipe `mise run bst -- artifact checkout --tar -`.** The wrapper prints status lines on
stdout before BuildStream starts (`==> Updated include/image-version.yml …`, `No schema files
found: doing nothing.`), so the stream isn't a valid tar and `tar -t` stops with "This does
not look like a tar archive". Write the tar to a file name relative to the worktree, then move
it out (#1083):

```bash
mise run bst -- artifact checkout --deps none --tar out.tar <element>.bst >/dev/null
mv out.tar "$OUTDIR/" && tar -tvf "$OUTDIR/out.tar" | grep -v '^d'
```

When you check the binary for a stray library path, grep `readelf -d` for `RPATH` as well as
`RUNPATH`. A CMake install RPATH built in fdsdk's sandbox comes out as `DT_RPATH`: lpac's
`/usr/lib/x86_64-linux-gnu/lpac` did (`desktop/lpac.bst`, removed in #2128), and `grep RUNPATH` missed it. `-DCMAKE_SKIP_INSTALL_RPATH=ON`
drops it when the directory is never installed.

## `install -Dm###` modes are clamped to 644/755

BuildStream's artifact storage only tracks two regular-file modes, like a git tree object: executable (755) or not (644). `install -Dm440`, `-Dm600`, etc. in `install-commands` are accepted without error but silently clamped to `0644` by the time the file lands in the artifact/image — there's no error or warning at build time. Verify actual perms with `bst artifact checkout --tar <element> --tar out.tar && tar tvf out.tar`; a plain `bst artifact checkout --directory` may also normalize/mangle modes on non-root checkout, so prefer `--tar` when checking this specifically.

If a stricter mode is a hard requirement (not just convention), it needs a boot-time `tmpfiles.d` `z` line (`z /path 0440 root root -`) to fix it up post-checkout — same category of workaround as the `setcap`-at-boot pattern above. Before reaching for that, check whether the looser mode is actually a functional problem: e.g. sudoers.d files at 0644 (vs. the conventional 0440) still load and are honored by both GNU sudo and sudo-rs — they only refuse world-*writable* includes, not world-readable ones (confirmed against sudo-rs's own compliance test suite, `sudo/sudoers/includedir.rs`, `ignores_and_warns_about_file_with_bad_perms`). Root-owned + non-writable is enough; readability weaker than 0440 may just be a minor hardening gap, not a break — evaluate before adding boot-time complexity for it.

## Overriding a Single freedesktop-sdk Component Element

`elements/freedesktop-sdk.bst`'s `config.overrides:` map (a junction-level mechanism) lets krytis substitute one specific upstream element for a local one, project-wide — every dependency reference to that path, from any element, gets transparently redirected, without needing to touch the depending elements themselves. Two existing precedents: `components/sudo.bst: core/sudo-rs.bst` (full reimplementation) and `components/systemd.bst: gnome-build-meta.bst:core-deps/systemd.bst` (redirect to a different upstream project's already-patched version).

**When freedesktop-sdk's own element has a real bug** (not just "we want different software") and gnome-build-meta already carries an upstream patch for it but doesn't expose the *result* as a referenceable override element (gnome-build-meta's patches are applied to its own internal freedesktop-sdk checkout during its own CI, not published as a standalone element krytis's junction can point at) — the fix is a **local duplicate-with-one-change** element:

1. Copy the upstream `.bst` file verbatim into `elements/core/<name>.bst` (or wherever fits).
2. Prefix every `depends:`/`build-depends:`/`runtime-depends:` entry that referenced a sibling freedesktop-sdk element with `freedesktop-sdk.bst:` (they're no longer in that project's namespace).
3. Drop any conditionals keyed on junction-internal option variables (e.g. `target_arch`, set via `freedesktop-sdk.bst`'s own `config.options:` block) that don't apply to krytis's own build — they'll fail with `'target_arch' is undefined` since that variable doesn't exist outside the junction's option-resolution scope.
4. Add the fixed value/behavior.
5. Wire it in: `components/<name>.bst: core/<name>.bst` under `elements/freedesktop-sdk.bst`'s `overrides:`.

Verify the override actually resolves (not silently ignored) with `mise bst show freedesktop-sdk.bst:components/<name>.bst` — the dependency graph should list `core/<name>.bst`, not the upstream one, and it should show as `fetch needed`/uncached the first time.

**Concrete case: openssh's missing `sysconfdir`.** freedesktop-sdk's `components/openssh.bst` never sets `sysconfdir` (autotools defaults to `/etc`). *Every* compiled-in openssh path derives from that one variable, so `sshd_config`, `moduli` and the `ssh_host_*` keys all land directly in `/etc/` instead of `/etc/ssh/`. `sshd` still works — it looks exactly where it was built to look — so the damage is that `/etc/ssh/sshd_config` is silently ignored, `ssh-keygen -A` writes `/etc/ssh_host_*`, and anything expecting the standard layout (admins, backup tooling, config-management) is wrong. Confirm the paths are compile-time, not runtime, with `strings /usr/bin/sshd | grep -E '^/etc/(ssh/)?(sshd_config|moduli|ssh_host)'`. gnome-build-meta carries a fix in its own tree (`patches/freedesktop-sdk/0003-openssh-Use-etc-ssh-as-sysconfdir.patch`, a gnome-build-meta path, not one of ours) but does not expose the result as a referenceable element, so the local duplicate-with-one-change element above is the way to get it — `elements/core/openssh.bst`, wired in via `components/openssh.bst: core/openssh.bst` in `elements/freedesktop-sdk.bst`'s `overrides:`.

> **Retracted claim.** This fix was first committed with the story that it repaired `kex_exchange_identification: read: Connection reset by peer` "under socket activation (`sshd@.service`)". Both halves were false: the image ships **no** `sshd.socket`/`sshd@.service` (only `sshd.service` with `ExecStart=/usr/bin/sshd -D`), and that reset was QEMU SLIRP `hostfwd` reporting a **closed guest port** — the real cause was the read-only `/etc` from #396 stopping `ssh-keygen -A`. Do not use "connection reset" as evidence for a config-path bug; see docs/skills/bootc-vm.md § `kex_exchange_identification: Connection reset` means nothing is listening.
>
> Separate gap found while retracting it, **fixed in #408**: neither `sshd_config` nor `ssh_config` had an `Include` line — not even a commented one — so `/etc/ssh/{sshd_config.d,ssh_config.d}` existed but was never read. Upstream OpenSSH ships no `Include`; Fedora, Debian and Arch each patch one in, and freedesktop-sdk ships systemd's drop-in *mechanism* (the tmpfiles symlinks) without it. Both systemd drop-ins were therefore dead weight: `sshd -T` reported `authorizedkeyscommand none`, and `ssh vsock/…`/`ssh machine/…` did not resolve because the ssh-proxy `ProxyCommand` never loaded.
>
> `core/openssh.bst` now **prepends** `Include %{sysconfdir}/{sshd,ssh}_config.d/*.conf` to both files. Prepending is load-bearing: OpenSSH keeps the **first** value obtained for most keywords, and the shipped `sshd_config` sets `AuthorizedKeysFile` further down, so an appended `Include` could never be overridden by a drop-in. `ssh_config`'s own header states the same rule ("host-specific definitions should be at the beginning"), and the systemd ssh-proxy drop-in is exactly such a set of `Host` blocks. Verify with `head -5 /etc/ssh/sshd_config` and `sshd -T | grep authorizedkeyscommand`.

**Gotcha while verifying this class of fix:** `mise lint` alone (per its own `#MISE description`) assumes `mise run load-image` already ran — it just does `podman build` against the *existing* `localhost/krytis-input:latest` tag. If that tag predates your element change, `mise lint` will pass while still testing the *old* content, silently. Use `mise run build [--force]` (which chains `generate-image-version` → `load-image` → `lint` → `umbriel-config-validate` → `cracklib-dict-check`) to force a real `oci/krytis/image.bst` rebuild before trusting lint output for an element-level change — `mise bst build <element>` in isolation only proves the element itself builds, not that the full image picked it up.

### Mirroring a junction element to patch its *source*

The duplicate-with-one-change recipe above also covers the case where the upstream element is correct but the release it pins needs a patch that isn't in that release yet. The worked example was `#417`: systemd v260.2 failed `systemd-update-utmp.service` on every boot, and the fix (`b8968c49`) only landed after the tag. krytis carried an `overrides/systemd-base.bst` mirror plus a one-patch backport (#425) until gnome-build-meta's pin reached v261.3, which has the backport. Both are gone now (#483); the lessons below came from that mirror and still apply.

**Don't try to avoid copying the body with a cross-junction include.** `(@): gnome-build-meta.bst:elements/core-deps/systemd-base.bst` plus a `sources: (>):` patch entry looks like the DRY version, but an element used as an *override target* for a junction cannot include a file from that same junction — the junction's declaration would have to be resolved to load the element that the declaration points at. BuildStream documents this as circular ("files included across a junction cannot be used to inform the declaration of a junction element"), and the failure is opaque: the include is silently not composited and you get

```
overrides/systemd-base.bst [line 15 column 0]: Dictionary did not contain expected key 'kind'
```

pointing at the `(@)` line itself. Copy the body.

**Override at the freedesktop-sdk junction when the element lives in the fdsdk namespace, even if gnome-build-meta supplies it.** For systemd-base, the entry goes in `elements/freedesktop-sdk.bst`, not `elements/gnome-build-meta.bst`. (An element in gnome-build-meta's *own* namespace is the opposite case; see § Overriding a gnome-build-meta-namespace element below.) The live line is `components/_private/systemd-base.bst: gnome-build-meta.bst:core-deps/systemd-base.bst`. fdsdk 26.08 privatised the path, so an override written against the pre-bump `components/systemd-base.bst` spelling matches nothing and is silently ignored (re-check it on every junction bump, per § Auditing a fdsdk major-version bump). gnome-build-meta's own `core-deps/systemd.bst` and `core-deps/systemd-libs.bst` are `kind: filter` elements over freedesktop-sdk's systemd-base, and gnome-build-meta resolves that through *krytis's* fdsdk junction (`overrides: freedesktop-sdk.bst: freedesktop-sdk.bst`), so a single entry redirects the whole graph. Verify:

```shell
mise bst show --deps all --format '%{name}' stacks/base-system.bst | grep systemd-base
# gnome-build-meta.bst:core-deps/systemd-base.bst   ← the redirect target
# (no freedesktop-sdk.bst:components/_private/systemd-base.bst)
```

**Moving an element between projects moves its licence tree, which breaks whitelists.** `project_licensedir` is `%{licensedir}/%{project-name}` (defined in freedesktop-sdk's own `include/install-dirs.yml`, a junction-side file), so a mirror built in krytis harvests licences to `/usr/share/licenses/krytis/<name>/` instead of the upstream project's directory — gnome-build-meta's project name is `gnome`, not `gnome-build-meta`. That alone is a fatal build break whenever the mirrored element is filtered: gnome-build-meta's `core-deps/systemd.bst` and `core-deps/systemd-libs.bst` both carry the licence files and rely on an `overlap-whitelist` of `%{project_licensedir}/systemd/**`, expanded in *their* project's scope. At the moved path nothing matches, and every element that stages both filters dies with

```
/usr/share/licenses/krytis/systemd/LICENSE.GPL2: gnome-build-meta.bst:core-deps/systemd.bst is not permitted to overlap other elements …
[overlaps]: Non-whitelisted overlaps detected
```

reported against an innocent bystander (`components/polkit-base.bst` — the first element to stage both). Pin the variable in the mirror rather than chasing whitelists: `project_licensedir: "%{licensedir}/gnome"`. Keeping the artifact's layout identical to the element being mirrored is the general rule — the whole point of a mirror is that only the patched bits differ.

Note that `mise validate` and a standalone `mise bst build <element>` both pass with the licence tree at the wrong path: nothing stages two filters of the same element until the image graph is assembled, so this class of break only shows up in `mise run build`. Budget for a full image build before calling a junction mirror verified.

**A mirrored element rots silently.** It carries its own copy of upstream's `ref:` and build config, so a junction bump moves upstream while the mirror keeps building the old release — and, like `desktop/mesa-all-codecs.bst`, it is deliberately *not* in the `track-bst-sources.yml` matrix (its ref is tied to the junction, not tracked independently; running `bst source track` on it would actively break the mirror). Ship a drift check with it: `mise run gnome-disk-utility-check` fetches the junction-pinned upstream file at the SHA in `elements/gnome-build-meta.bst` and compares it against the mirror. Run it after every junction bump; there is no PR-triggered CI in this repo to run it for you.

**Patch hygiene:** patches live in `patches/<project>/`, and the file starts with a prose header naming the upstream SHA and why the backport exists (the `patch` source kind ignores everything before the first `diff`/`---` line). Confirm it applies to the pinned tag before building — much faster than discovering it in a build sandbox an hour in. **Every `kind: patch` source added or removed gets a row update in [`docs/design/carried-patches.md`](../design/carried-patches.md), in the same PR**. That file is the single list of every patch (and fork pin) krytis carries against a non-krytis-owned source, own bugfix or upstream backport alike. `mise run patch-inventory-check` fails CI when an element and the table disagree (see [`mise.md`](mise.md) § File task list for what it can and cannot see). Until #1070 the table was #483's issue body, which no diff showed and no check read, and it went stale the moment a patch landed without a matching row.

```shell
git -c advice.detachedHead=false clone -q --depth 1 --branch <pinned-tag> <upstream-url> /tmp/chk
git -C /tmp/chk apply --check "$PWD/patches/<project>/<name>.patch"
```

Delete the mirror, its patch and its check task as soon as the junction ships a release containing the fix — every one of these is a temporary hold on an upstream bug, not a permanent fork. Three things the systemd-base drop (#483) taught:

- **A mirror that replaced a cross-project redirect is dropped by restoring the redirect, not by deleting the overrides entry.** Before #425 the line was `…systemd-base.bst: gnome-build-meta.bst:core-deps/systemd-base.bst`. Deleting it outright leaves fdsdk's own `components/_private/systemd-base.bst` in the graph, and that is a different systemd build: at fdsdk 26.08.2 it was v261.2, without the fix, which would silently have reinstated #417 with no build error. At 26.08.4 it is v261.4, which has the fix but is still not gnome-build-meta's v262.1. `bst show` (above) tells the two apart in seconds.
- **Exit conditions written as version numbers go stale.** The mirror's said "v261", which was wrong (#642), and then "v262", which a stable backport made wrong. While the comment waited for v262, the mirror held systemd at v261.2 although gnome-build-meta already shipped v261.3. Neither drift check nor header could see it, because `systemd-base-check` reported the junction's version and not whether the fix was in it. Make the exit test the fix itself (grep the pinned tag's source for the patched line), and re-run it on every junction bump, not only at the version the comment names.
- **Dropping a mirror changes which `project.conf` builds the element, and the element diff cannot show it.** A mirror is a krytis element, so krytis's `elements: meson: variables: meson-global` (`--buildtype=debugoptimized -Db_ndebug=true -Dwerror=false`) applied to it. The redirect target is a gnome-build-meta element, so gnome-build-meta's applies (`--buildtype=plain --auto-features=enabled --wrap-mode=nodownload`). The two element bodies were byte-identical in `meson-local`, and still the build changed: `NDEBUG` went from defined to undefined, and systemd's `EFI_DEBUG` (`src/boot/meson.build:190`, keyed on meson's `debug` option) from on to off, which took the `systemd-boot@` serial banner with it and failed `enroll-test` on every publish until #1106. What did **not** change is `-O2 -g`: those come from fdsdk's `CFLAGS`, which both projects get through `include/runtime.yml` and which meson places after the build type's own flags (§ freedesktop-sdk's `include/_private/` config is not inherited across the junction). Confirmed from the artifact's `ninja -v` log in #1108 — the last `-O` is `-O2` on 1868 of 1869 compile lines, `-g` on all of them, `-DNDEBUG` and `-DEFI_DEBUG` on none. So before dropping a mirror, or retargeting any override across projects, diff both projects' `elements:` blocks **and** the `environment:` they include, and grep the upstream's `meson.build` for `get_option('debug')` and `NDEBUG` — those are the knobs that move. #1108 decided to keep gnome-build-meta's build as it is (systemd's `assert()` logs and aborts without `NDEBUG`, and becomes `__builtin_unreachable()` with it).

**Second worked example, mirroring the junction's *own* namespace instead of a cross-project one:** `overrides/rust-bindgen.bst` and its two patches (#498, dropped in #1222 with the fdsdk 26.08.4 bump) mirrored freedesktop-sdk's own `components/rust-bindgen.bst` (not a gnome-build-meta redirect) to drop bindgen's unused `bindgen-tests/tests/quickchecking` workspace member and regenerate its `cargo2` vendoring, eliminating a `rand` 0.8.5 CVE the same way greetd dropped `agreety` (see "Dropping an unused workspace member" below) — except the vulnerable crate lived in an upstream-owned build tool, not a krytis-owned element, so the fix had to go through the mirror-and-override mechanism instead of a direct patch. **Gotcha specific to same-namespace mirrors:** step 2 of the duplicate-with-one-change recipe (prefixing sibling `components/*.bst` refs with `freedesktop-sdk.bst:`) means a naive drift check diffs every `depends:`/`build-depends:` line as "changed" even when nothing actually drifted. A gnome-build-meta-sourced mirror escapes this for its fdsdk deps, which gnome-build-meta already writes with the full `freedesktop-sdk.bst:` prefix, but hits it for gnome-build-meta-local deps (`desktop/gnome-disk-utility.bst` prefixes those with `gnome-build-meta.bst:`). The checks strip the prefix back off before comparing: `btrfs-progs-check` (and `python3-pil-check` until the fdsdk 26.08.5 bump) with `sed 's/^- freedesktop-sdk\.bst:/- /'`, `gnome-disk-utility-check` with `sed 's/^- gnome-build-meta\.bst:/- /'`. Copy that normalization step for any future mirror.

GVfs splits one Meson build into client and daemon artifacts. To disable GOA and
OneDrive (#1865), override both `sdk-deps/gvfs.bst` and `core/gvfs-daemon.bst`.
The Meson mirror removes the two build dependencies and disables both features.
The daemon mirror drops their explicit runtime dependencies and preserves the
client split and license overlap rules. The upstream client filter follows the
Meson override automatically. Both recipes have rows in `gtk3-mirror-check`.
Retire the build mirror once upstream disables both features and removes both
build dependencies. Partial adoption is drift. The daemon filter has its own
runtime-dependency check. Compare the runtime closure at `oci/krytis/stack.bst`,
which is staged into the image.

### Overriding a gnome-build-meta-namespace element

*Source: #641, verified 2026-09-30 while planning `docs/plans/2026-09-30-gtk3-realistic-floor.md`;
shipped in #1032.*

`elements/gnome-build-meta.bst` accepts element entries under `config.overrides:` exactly
like `elements/freedesktop-sdk.bst` does. Paths in gnome-build-meta's own namespace
(`core/`, `core-deps/`, `sdk/`) are overridden there. The live entry drops
xdg-user-dirs-gtk by redirecting it to the package it wraps:

```yaml
# elements/gnome-build-meta.bst
  overrides:
    freedesktop-sdk.bst: freedesktop-sdk.bst
    core-deps/xdg-user-dirs-gtk.bst: freedesktop-sdk.bst:components/xdg-user-dirs.bst
```

What it showed, measured with `mise run bst -- show --format '%{name} %{full-key}'`:

- `--deps run gnome-build-meta.bst:core/nautilus.bst` lists
  `freedesktop-sdk.bst:components/xdg-user-dirs.bst` in place of the overridden element.
- **Redirecting a `runtime-depends:` edge costs no rebuild.** `core/nautilus.bst`'s key did
  not change (`b9f00495…` before and after), because an element's key covers its build
  scope, not its runtime-only deps.
- Adding the entry does not perturb keys elsewhere: `sdk/gtk.bst` stayed `30eb86e1…`.

Replacing a `depends:`/`build-depends:` target is different: every element whose build
scope contains it rebuilds. Before choosing a target, estimate the cascade as the fixpoint
of "any element with a changed element in its build-deps' runtime closure". Overriding
`sdk/gtk+-3.bst` rebuilds 61 image elements. Overriding fdsdk's
`components/gstreamer-plugins-base.bst` rebuilds 53, including `sdk/gtk.bst`.

### Default-`auto` meson features are *on* in both junctions

fdsdk's `meson-global` carries `-Dauto_features=enabled` and gnome-build-meta's carries
`--auto-features=enabled`. Every `feature` option left at `auto` is therefore **enabled**
whenever its dependency is present in the sandbox. That is how an element picks up a GTK3
backend nobody asked for:

- libportal's `backend-gtk3` (gnome-build-meta disables only the Qt backends);
- gstreamer's `gtk3` sinks in plugins-good and plugins-bad;
- libdecor's and plymouth's `gtk`.

plugins-bad declares no GTK3 dependency at all and still builds `gtkwaylandsink`, because
plugins-base's runtime edge stages GTK3 into its sandbox. So "which optional backends did
this element build?" has to be answered from the artifact (`readelf -d` / file list), not
from the element's `meson-local`. The same applies to a mirror: it resolves `meson-global`
in *krytis's* project scope. Compare `%{vars}` of the upstream element and the mirror
before trusting that only your flag differs.

**What the comparison turns up, and what to pin** (#1074/#1075, the libportal,
gnome-desktop and libdecor mirrors). Diff both `%{vars}` and `%{env}`
(`mise run bst -- show --deps none --format '%{vars}' <element>`, then `'%{env}'`) for the
upstream name and the mirror, **before** adding the overrides entry: once it is wired, the
upstream name resolves to the mirror and there is nothing left to compare against. Most of
the diff is noise (build-root, debug paths, gnome-build-meta's GNOME OS branding vars,
`RECC_*`). Three things are not:

- **`meson-global`**: krytis's `--buildtype=debugoptimized -Db_ndebug=true -Dwerror=false`
  vs gnome-build-meta's `--buildtype=plain --auto-features=enabled --wrap-mode=nodownload`,
  or fdsdk's `--buildtype=plain -Dauto_features=enabled -Db_pie=true
  -Ddefault_library=shared -Db_lto=true -Db_lto_threads=${LTOJOBS}`. Pin upstream's value.
  Without it, krytis's value also turns `auto` features *off*, which changes more than the
  one option you meant to flip.
- **`project_licensedir`**: `%{licensedir}/gnome` or `%{licensedir}/freedesktop-sdk`, per
  § Moving an element between projects moves its licence tree.
- **fdsdk's `LTOJOBS`, an environment variable, not a variable.** fdsdk's
  `include/_private/meson-conf.yml` defines it as `LTOJOBS: "%{max-jobs}"` in
  `environment:` (and `environment-nocache:`), and its `meson-global` expands it as
  `${LTOJOBS}` in the shell. A krytis element gets fdsdk's `meson-global` text only if you
  copy it, and never gets the environment entry. Pinning only `meson-global` leaves
  `-Db_lto_threads=` empty at `meson setup`. Copy both, with the same nocache entry so the
  cache key does not depend on the machine's job count.

After that, the only `%{vars}` difference should be your own `meson-local` flag.
`mise run gtk3-mirror-check` covers the element-file half of this on every junction bump;
the project-scope half has to be re-diffed by hand (its header says how).

**A mirror's `kind: local` source needs a krytis copy of the file** (#1035,
`overrides/plymouth.bst`). A local `path:` resolves against the root of the project that
owns the element, so fdsdk's `path: files/plymouth/plymouthd.defaults` in a krytis mirror
reads krytis's `files/plymouth/plymouthd.defaults`, not fdsdk's. Copy the file to the same
relative path; then the `sources:` block stays byte-identical to upstream's. That copy is a
second thing a junction bump can silently leave behind, so `gtk3-mirror-check` fetches
upstream's file at the junction ref and fails with `local file drift` when the two differ.
A mirror of a different kind with a local file needs the same check in its own task.
`components/_private/…` build-deps are *not* a problem: `bst show` resolves
`freedesktop-sdk.bst:components/_private/git-minimal.bst` across the junction.

**Removing a dependency can remove things upstream never declared** (#1035). fdsdk's
`plymouth.bst` lists `components/gtk3.bst` but not `libxkbcommon`, `xkeyboard-config` or
`systemd-libs`, though its `meson.build` needs all three; gtk3's runtime closure had
been supplying them. The first mirror build failed `Dependency "xkbcommon" not found`.
Before building a dep-dropping mirror, diff the runtime closures: `bst show --deps run
--format '%{name}'` on the upstream name (override line temporarily commented out) and
on the mirror, then check every `dependency()` in the project's `meson.build` that is
not behind a disabled option against what fell out. `--deps all` hides the gap,
because the missing elements still show up as somebody's build-dep. Declare the
missing ones in the mirror's `depends:` and list them in the row's added-depends column
in `gtk3-mirror-check`, so the drift check doesn't flag them.

**The mirror's own closure is not the whole blast radius: diff every element that stages
it too** (#1643). The plymouth mirror built, its ELF deps resolved and the image booted
with a splash, yet the initrd's PIN prompt rendered blank. `core/initramfs.bst` stages
plymouth as a build-dep and runs dracut, and plymouth's `plymouth-populate-initrd` copies
in `fc-match "Cantarell"`. `gnome-build-meta.bst:sdk/cantarell-fonts.bst` was in that
sandbox only through gtk3's closure. That is data, not a library, so no `dependency()` or
`readelf` check could see it. `lsinitrd` showed `label-freetype.so` and no font at all.
For each element that lists the mirrored one under `build-depends:` (`git grep -l
'<element>.bst' elements/`), compare `bst show --deps build --format '%{name}' <consumer>`
on the branch and on `origin/main`. Read every element that drops out (44 for
`core/initramfs.bst`) and ask whether the consumer's script reads anything it installs. A
dropped font, theme, keymap or config file has no link-time signal. Only a build-time
assertion on the output catches it, which is why `core/initramfs.bst` now asserts the
font is in the initramfs. Run the same diff for the remaining #641 mirrors (#1033, #1034,
#1036).

Wiring a mirror into `overrides:` also needs a row in `docs/design/image-inventory.md`
(`mise run image-inventory --write`, then describe it). #1630 went red in CI's Static gates
because that step was skipped. Running the `checks.yml` Static-gates steps locally before
pushing catches it.

A mirror also needs a `DERIVED` entry in `mise/tasks/update-path-check`, naming the upstream
element it follows and its drift-check task (`gtk3-mirror-check` for the #641 mirrors).
Without it the gate fails with `NO PATH   overrides/<name>.bst (git_repo)`. #1630 hit this
twice over: the gate landed on `main` (`0d1b820`) after the branch was cut, so it passed
locally and on the branch's first CI runs, then failed once CI tested the PR merged onto a
newer `main`. A branch that has fallen far behind can pass every local check and still go
red. Merge `origin/main` and rerun `mise run update-path-check` before asking for review.

### "What pulls library X into the image" needs the graph *and* an ELF scan

*Source: `mise/tasks/gtk3-audit` (#1030, step 0 of
`docs/plans/2026-09-30-gtk3-realistic-floor.md`).*

A graph query (the elements in the runtime closure of `oci/krytis/stack.bst` whose
`%{runtime-deps}` name the library's element) only sees *declared* edges. Against
GTK3 on 2026-09-30 it found 13 elements and missed two real consumers that the ELF scan
caught:

- **`desktop/proton-pass.bst`**: a prebuilt Electron app whose `depends:` was only
  `runtime-gnu.bst`, yet `Proton Pass` has `libgtk-3.so.0` in DT_NEEDED. It worked only
  because zen-browser and the native Equibop element (removed in #1194) happened to
  pull GTK3 in. #1031 declared its deps, so the graph half now lists it too.
- **`components/gstreamer-plugins-bad.bst`**: declares no GTK3 dependency, but builds
  `libgstgtkwayland.so` because plugins-base's runtime edge stages GTK3 into its sandbox
  (see the auto-features section above).

The scan misses something the graph sees too: an element that declares the edge but
links nothing (fdsdk's `gstreamer-plugins-base`, examples disabled) still drags the
library into the image. Use both.

**A GObject-introspection consumer has no ELF to scan.** `desktop/solaar.bst` (#1220) is
pure Python and loads `Gdk-3.0.typelib` through PyGObject (`gi.require_version("Gdk",
"3.0")` at import), so nothing in the image names `libgtk-3`/`libgdk-3` on its behalf.
For such an element, the declared `sdk/gtk+-3.bst` edge is the only thing the audit can
see: always declare the typelib's element, and grep the Python for `require_version` when
deciding.

`gtk3-audit` is the template: graph half via `./mise/tasks/bst show --deps all --format
'@@%{name}|%{runtime-deps}'`, with records keyed on the `@@` prefix because runtime deps
print as a multi-line YAML list. Image half via `podman image mount` plus batched
`readelf -d -W` (one call per 256 files; readelf prints `File:` headers only when given
several). Two allowlists fail in both directions, *unexpected* hits and *stale* rows, so
each removal PR has to delete its own row.

Rootless `podman image mount` only works inside `podman unshare`. Re-exec only the scan
there (the task sets `GTK3_AUDIT_SCAN` and parses its JSON) and keep `bst` outside, so
BuildStream never runs as namespace-root against your user-owned cache.

### Vestigial runtime depends

*Source: `mise/tasks/vestigial-deps` (#573, 2026-12-03).*

`mise run vestigial-deps [--tag] [--all]` compares each krytis element's declared
runtime `depends:` with the DT_NEEDED of the ELFs it installs, so a human reads a short
candidate list instead of 125 upstream build systems. It reuses the two halves above
(graph from `bst show`, `readelf` in `podman unshare`) and adds a third: `bst artifact
list-contents` of every element in the closure, which maps each `lib*.so*` file to the
element that ships it. Each line it prints is one of:

- **CANDIDATE**: the dep ships libraries and no ELF of the element links any of them.
  `would lose:` lists sonames the element links that only that dep reaches; declare
  those before removing it, or the image loses them (#573's `noctalia` → `sdk/gtk.bst`
  edge was the only path to `libsndfile.so.1`).
- **UNDECLARED**: a linked soname that no runtime dep reaches at all. The element
  works only because something else ships the library, usually a library that sits in
  `build-depends` only (`core/openssh.bst` and `core/pam-u2f.bst` linked libfido2,
  libpam and libcrypto with all three build-only until #573).
- **UNPROVIDED**: a linked soname that no element in the closure ships anywhere (a
  `.so` bundled inside the element itself, like zen-browser's, counts as its own). Either
  the library is missing from the image or its provider's artifact isn't cached; the
  `WARNING` line at the top lists uncached elements. None on 2026-12-03.

What the first run (2026-12-03, 37 candidates) taught about reading it:

- **Most candidates are real but deliberate.** dlopen (`desktop/proton-pass.bst`'s
  libsecret/libnotify), a subprocess (`core/bootc.bst` → util-linux, composefs, podman,
  skopeo), an interpreter (`deps/i2c-tools.bst` → perl, `deps/python3-evdev.bst` →
  python3), a driver its loader dlopens (`desktop/mesa-all-codecs.bst` → libva,
  libvdpau, opencl, vulkan-icd-loader), or a fdsdk gap the dep covers (systemd-libs for
  libfido2, § libfido2 libudev runtime dependency). Keep those, and say why in a comment on
  the line, so the next run reads against the comment.
- **Verbatim mirrors are out of scope** (`overrides/*.bst`, `desktop/mesa-all-codecs.bst`):
  their deps must match the element they copy, or the drift check fails and, for mesa,
  the remote-cache reuse goes.
- **`components/systemd.bst` ships no library.** `libsystemd.so.0` and `libudev.so.1` are
  in `components/systemd-libs.bst`; an element that links them and declares `systemd.bst`
  only reaches them through the daemon's own runtime edge. Put `systemd.bst` in
  `build-depends` when configure needs `systemd.pc`, and `systemd-libs.bst` in `depends`.
- **A fdsdk element can ship nothing itself.** `components/xz.bst` and
  `components/tomlplusplus.bst` have empty artifacts and pass their library through a
  runtime edge (`bootstrap/xz.bst`). The task looks through empty elements; a hand check
  with `list-contents` must too.
- **`list-contents` headers drop the junction prefix** (`gnome-build-meta.bst:sdk/pango.bst`
  prints as `sdk/pango.bst:`), so names that collide without it have to be listed one per
  call.
- **Vendored static libraries look like unused deps.** scx-scheds' Rust crates link libbpf
  statically, so its `components/libbpf.bst` edge only supplied libelf and zlib, which
  the binaries do link. Declare those instead (#573).

## Adding a Package

1. Create `elements/desktop/<name>.bst` (or `elements/deps/`, `elements/config/`, etc. depending on what it is — copy a similar existing element)
2. Add `desktop/<name>.bst` (or matching path) to `depends:` in the relevant `elements/stacks/*.bst` aggregator (e.g. `desktop.bst`)
3. Add a URL alias to `include/aliases.yml` if the download domain is new
4. Run `mise validate` (validates the full element graph)
5. Run `mise bst build desktop/<name>.bst` — element names are relative to `elements/`, not the repo root (see § Quick Reference)
6. Run `mise build` for a full image build
7. **Wire up an update path** — see § Element update path below
8. Run `mise run image-inventory --write` and describe the new row in [`docs/design/image-inventory.md`](../design/image-inventory.md). CI's `mise run image-inventory --check` fails until you do. The same applies when removing an element or moving it between stacks

### Adding a gnome-build-meta junction element

If the package already exists in `gnome-build-meta.bst`, no new `.bst` file is needed — reference it directly in the stack:

```yaml
- gnome-build-meta.bst:core/nautilus.bst
```

**Update path is already covered** by the `track-core-junctions` CI job, which tracks both `gnome-build-meta.bst` and `freedesktop-sdk.bst` atomically. No separate mise task or CI job needed.

**Namespace layout in gnome-build-meta:**
- `core/` — end-user GNOME apps (nautilus, gnome-text-editor, etc.)
- `core-deps/` — libraries and runtime deps (xdg-desktop-portal-gtk, libportal, etc.)
- `sdk/` — developer/toolchain elements (adwaita-fonts, blueprint-compiler, etc.)
- `gnomeos-deps/` — OS-level config (flathub-config, etc.)
- `freedesktop-sdk-extra.bst:components/` — a **nested junction**, not a directory. Since
  gnome-build-meta `eaa10b21` ("Use elements from freedesktop-sdk-extra", MR !5085, Oct 2026)
  the generic OS packages gnome-build-meta used to carry itself live in
  [freedesktop-sdk-extra](https://gitlab.com/freedesktop-sdk/freedesktop-sdk-extra): distrobox,
  toolbox, zram-generator, android-udev-rules, accountsservice, qemu, fish, nss-mdns: 50
  elements deleted in that one commit. Reference them through both junctions:
  `gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/<name>.bst`. No junction of our
  own is needed: gnome-build-meta's `freedesktop-sdk-extra.bst` overrides `freedesktop-sdk.bst`
  with gnome-build-meta's, which `elements/gnome-build-meta.bst` already overrides with ours, so
  the nested elements build against krytis's fdsdk (`mise run validate` resolves it cleanly).
  Its ref moves with gnome-build-meta's, so `track-core-junctions` still covers it.

Check presence with `bst show`, not `find`. Check each candidate path with its own
command: `bst show` stops at the first element it can't find, so one call naming both paths
fails whenever either is absent.

```shell
mise run bst show --deps none --format '%{name} %{state}' gnome-build-meta.bst:<dir>/<name>.bst
mise run bst show --deps none --format '%{name} %{state}' gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/<name>.bst
```

`Could not find element` means the current junction ref doesn't have that path. Don't use
`find .bst/staged-junctions/gnome-build-meta.bst/ -name "<name>.bst"` to answer that question:
`.bst/staged-junctions/` keeps one directory per junction ref ever staged, so `find` also
matches elements upstream has since deleted or moved. On 2026-12-08 it found eight stale
`gnomeos-deps/wl-clipboard.bst` copies, though the element had moved to
`freedesktop-sdk-extra.bst:components/` (#1961). `find` is still useful to *read* an element
once `bst show` has confirmed it, but only in the directory for the current ref. The
directory names are not the junction's cache key, so pick by time: right after the
`bst show` above, the current ref is the most recently staged directory,
`ls -td .bst/staged-junctions/gnome-build-meta.bst/*/ | head -1` (the nested
`freedesktop-sdk-extra.bst` tree sits under its own `.bst/staged-junctions/` inside that
directory, and the same rule applies there). A fresh worktree has only one directory.

### A junction bump that deletes an element surfaces in the vuln scan first

`mise run build-changed` classifies `elements/gnome-build-meta.bst` and
`elements/freedesktop-sdk.bst` as `graph-wide` and skips them ("Only publish builds this
change"). On a `track-core-junctions` PR, the first job that loads the element graph is
therefore `vuln-diff.yml`'s `mise run vuln-scan` (buildstream-sbom runs `bst show`). When
upstream deletes or moves an element krytis names, *Scan head* fails with
`Could not find element '<path>' in project referred to by junction element
'gnome-build-meta.bst'` before Grype ever runs. *Scan base* then shows as cancelled
(`fail-fast: true`), and *Diff vulnerabilities vs base* fails with "no diff to report". That is
a broken graph, not a vulnerability finding: do not read it as a security result.

Reproduce locally with `mise run validate` on the PR head. Find where an element went with
GitLab's compare API, which flags deleted files per commit:
`curl -s "https://gitlab.gnome.org/api/v4/projects/GNOME%2Fgnome-build-meta/repository/compare?from=<old-sha>&to=<new-sha>" | jq '.diffs[] | select(.deleted_file) | .old_path'`.
Don't stack the fix on the tracking PR. *Diff vulnerabilities vs base* is a required check
in ruleset "Main", which has no bypass actors, and it scans `pull_request.base.sha`. The
tracking PR's head is the broken graph, so the check fails on the tracking PR itself and on
any PR based on it. Stack 1223 (#1211 → #1222) could not merge for that reason. Branch the
fix from the tracking branch, open it against `main`, and let it carry the bot's commit.
Merging it lands the bump, and GitHub then shows the tracking PR as merged. To move an
existing stacked fix, run `gh stack unstack <N>` and `gh pr edit <pr> --base main`, then
close and reopen the PR. Re-running the old run reuses its event payload, so it scans the
old base again. The tracking bot recreates its branch from `main` on every run, and a
separate fix branch is not affected by that.

**The same failure, with `Version mismatch`, means the junction now needs a newer
BuildStream.** On #1893 (2026-12-04), *Scan head* stopped at `gnome-build-meta.bst:project.conf
[line 5 column 13]: Version mismatch … Project requires at least BuildStream 2.8, but
BuildStream 2.7 is installed`. The fix doesn't depend on the new ref, so it goes to `main`
first (§ An auto-track `ref:` bump often needs new deps — fix them on the tracking PR), and the
tracking PR keeps its cooldown. Bump `buildstream` in `pyproject.toml` and `uv.lock`
(`uv lock --upgrade-package buildstream`), and move `BST2_IMAGE` in `mise.toml` to the bst2
tag fdsdk's `.gitlab-ci.yml` pins (`DOCKER_IMAGE_ID`), so `--container` runs the same
version. To read an image tag's BuildStream version, follow its `elements/freedesktop-sdk.bst`
ref in freedesktop-sdk-docker-images to that fdsdk's `components/buildstream2.bst`. The
wheel bundles buildbox (`buildstream/subprojects/buildbox/`), so a buildbox minimum raised
by a new BuildStream (2.8.0 needs 1.3.41) comes with the lock bump. Compare
`bst show --deps all --format '%{name} %{key}'` under both versions before claiming the
bump doesn't touch the image.

### A moved element is a different recipe: check its files against the shipped image

Repointing a reference to an element's new home makes the graph load, but the new element
is somebody else's recipe and need not install the same files. gnome-build-meta's
`gnomeos-deps/zram-generator.bst` wrote `/usr/lib/systemd/zram-generator.conf` (`[zram0]`,
`ram / 2`, zstd) from its install-commands. freedesktop-sdk-extra's
`components/zram-generator.bst` builds only the generator, and zram-generator creates no
device without a config. The image built, linted and passed `boot-test` with **no swap at
all**. #1222 restored the file with a `config/zram-generator.bst` of its own. Since #510,
krytis ships no zram (zswap plus a swapfile, `config/swap.bst`; see
[`swap-tuning.md`](swap-tuning.md)), but the lesson stands for any moved element. Nothing but a file
comparison catches this. List what the committed `files/fakecap-manifest.tsv` credits to the
old element names, then test each path in the new image:

```shell
grep -P '\t(gnomeos-deps/zram-generator|core-deps/accountsservice)\.bst\t' files/fakecap-manifest.tsv \
  | cut -f1 | sed 's#^/\./#/#' \
  | podman run --rm -i localhost/krytis:latest sh -c 'while read p; do [ -e "$p" ] || [ -L "$p" ] || echo "MISSING $p"; done'
```

Expect noise from two renames that are harmless: licenses move to
`/usr/share/licenses/<new project name>/`, and debug paths are keyed on the element name.
Read everything else. The same pass found that freedesktop-sdk-extra's accountsservice
ships no headers or `.pc` file (runtime library and daemon unchanged), which matters only
to something building against the image.

At the time, `boot-test` didn't check swap, so zram had to be checked from the image. (It
checks the swap stack since #510.) `zram-generator` run inside
`podman run` exits 0 and writes nothing: it detects the container and skips silently, even
with `RUST_LOG=debug`. Give it a fake root through `ZRAM_GENERATOR_ROOT`, which needs a
`sys/module/zram` directory and a copy of `/proc/meminfo`:

```shell
podman run --rm localhost/krytis:latest sh -c 'r=$(mktemp -d) d=$(mktemp -d)
  mkdir -p $r/usr/lib/systemd $r/proc $r/sys/module/zram
  cp /usr/lib/systemd/zram-generator.conf $r/usr/lib/systemd/; cp /proc/meminfo $r/proc/
  ZRAM_GENERATOR_ROOT=$r /usr/lib/systemd/system-generators/zram-generator $d $d $d; find $d'
```

Expect `Creating unit file dev-zram0.swap (/dev/zram0 with <ram/2>MB)` and
`swap.target.wants/dev-zram0.swap`.

**Versions can go backwards too, and vuln-diff will not say so.** The new home pins its own
versions. freedesktop-sdk-extra-26.08.2 is older than gnome-build-meta's copies for five
packages, including two security releases: ppp 2.5.4 → 2.5.3 (CVE-2026-75883,
CVE-2026-85495) and libpcap 1.10.7 → 1.10.6 (seven CVEs in the BPF interpreter,
`pcap_offline_filter()` and rpcapd). Grype matches both by bare name and flagged neither:
`vuln-diff` reported "New: 0". Diff `name@version` between the two SBOMs and read each
downgrade's release notes:

```shell
v(){ jq -r '.packages[] | "\(.name)@\(.versionInfo)"' "$1" | sort -u; }
LC_ALL=C comm -3 <(v <base>/krytis.enriched.spdx.json) <(v <head>/krytis.enriched.spdx.json)
```

Use `main` merged with the branch as `<head>`, not the branch tip. A branch is cut from an
older `main`, so a tip-vs-`main` diff also lists everything `main` gained since then as
downgrades. On #1222 that was 459 rows, including bootc, composefs, tailscale and
presence-bridge going backwards, none of which the stack touches. Against
`git merge origin/main` in a throwaway worktree it was 418 rows with one real downgrade.
`buildstream-sbom` only runs `bst show`, so neither side needs a build.

This is why #1211 (the bump that brought the split) was held rather than merged, until a
freedesktop-sdk-extra *tag* carried both fixes, since gnome-build-meta pins
`freedesktop-sdk-extra-26.08*` tags. `freedesktop-sdk-extra-26.08.3` did (ppp 2.5.4, libpcap
1.11.0, and graphviz, samba and fish back at or above what krytis shipped), and
gnome-build-meta `gnome-51` `8a89846` pins it. Read the tag's own element refs, not `main`:
`curl -fsSL https://gitlab.com/freedesktop-sdk/freedesktop-sdk-extra/-/raw/<tag>/elements/components/<name>.bst | grep -m1 ref:`.

### gnome-build-meta's fdsdk `overrides:` list is mirrored by hand — diff it on every bump

`elements/gnome-build-meta.bst` overrides gnome-build-meta's `freedesktop-sdk.bst` with ours,
so gnome-build-meta's own junction `config.overrides` (`components/glib.bst: sdk/glib.bst`, …)
never applies. `elements/freedesktop-sdk.bst` carries a hand copy of that list, rewritten to
`gnome-build-meta.bst:sdk/…` targets. When gnome-build-meta adds an entry, nothing fails until a
real build stages both copies of the package together. gnome-build-meta `eaa10b21` added
`components/krb5.bst: sdk/krb5.bst`. `mise run validate` and the vuln scan both passed, and
`gnome-build-meta.bst:sdk-deps/gvfs.bst` then failed after 1h27m of building with
`[overlaps]: Non-whitelisted overlaps detected` (`/usr/bin/kinit`, `gssapi/*.h`: "order
gnome-build-meta.bst:sdk/krb5.bst above freedesktop-sdk.bst:components/krb5.bst"). Diff the list
before building any gnome-build-meta bump:

```shell
B=https://gitlab.gnome.org/GNOME/gnome-build-meta/-/raw
diff <(curl -s $B/<old-sha>/elements/freedesktop-sdk.bst | sed -n '/overrides:/,$p') \
     <(curl -s $B/<new-sha>/elements/freedesktop-sdk.bst | sed -n '/overrides:/,$p')
```

krytis's copy already differs from upstream's: it has no entry for glycin, libglycin,
xdg-desktop-portal(-base), flatpak or libical, and gtk-doc was dropped because the override was
harmful (`docs/skills/dakota.md`). So mirror new *additions* and decide removals one by one.
Don't resync the whole list.

### Survey the reverse-dep set before assuming a junction library is "already there"

A junction element is only free if something krytis already ships pulls it in. Presence in
`gnome-build-meta.bst` says nothing about presence in *our* graph. Check before you write
the `depends:` line, because a single prebuilt app can drag a multi-hour build into the image.

Worked example — `#550` (limux, closed unmerged): `grep -rn webkit elements/` was empty, and
none of the ~50 gnome-build-meta elements krytis consumes pulls `sdk/webkitgtk-6.0.bst`
transitively (its only reverse-deps there are `epiphany`, `gnome-builder`,
`gnome-initial-setup`, `evolution-data-server`, `foundry`, `yelp`,
`NetworkManager-openconnect`, `manuals`, `sdk-platform` — krytis depends on none of them).
One 19 MB prebuilt tarball would therefore have added WebKitGTK 2.52 to the image. Measured
on a 16-thread builder before the app was dropped: **1 h 30 m** of webkit compile, **13**
elements new to the graph, **+186.9 MiB** installed. Those are the standing numbers for
adding any WebKitGTK-linked app — reuse them instead of re-estimating
(`docs/plans/done/2026-08-09-add-limux-element.md`).

Recipe — set-difference the candidate's closure against the current image closure:

```bash
mise run bst show --deps all --format '%{name}' <junction>.bst:<path>.bst \
  | grep '\.bst' | LC_ALL=C sort -u > /tmp/cand.txt
mise run bst show --deps all --format '%{name}' oci/krytis/image.bst \
  | grep '\.bst' | LC_ALL=C sort -u > /tmp/image.txt
LC_ALL=C comm -23 /tmp/cand.txt /tmp/image.txt   # elements the image does not already have
```

`LC_ALL=C` on all three is load-bearing, not decoration: element names contain `-`, `/` and
`:`, and a UTF-8 collation orders `core-deps/…` and `core/…` differently from `comm`'s
byte-wise expectation. Without it `comm` prints `file 1 is not in sorted order` and then
*still emits a plausible-looking diff* — 168 bogus lines in the run that found this.

Run the image side from a checkout that does **not** yet contain your new element, or the
diff comes back empty. Per `AGENTS.md`, this measures the *graph*, not a live system — a
static answer about what an installed image contains still needs `/usr/manifest.json`.

### A junction app can encode a feature you cannot run — mirror it and flip the option

*Source: `elements/desktop/gnome-disk-utility.bst` + `mise/tasks/gnome-disk-utility-check`
(#713).*

When the survey above comes back expensive, check *why* before dropping the app or
swallowing the closure. Often the cost is one optional upstream feature that krytis can
never reach, exposed as a meson/configure option — and a local mirror with that option
flipped is both smaller and honest.

gnome-build-meta's `core/gnome-disk-utility.bst` depends on `core/gnome-settings-daemon.bst`
for `src/notify/gsd-disk-utility-notify`, the SMART-failure notifier. g-s-d drags nine more
elements in (colord, cups-pk-helper, geocode-glib, gweather-locations, libgweather,
ibus-daemon, libcanberra, xdg-sound-theme, intltool). `-Dgsd_plugin=false` in the mirror's
`meson-local`: **14 elements new to the image graph via the junction element, 7 via the
mirror.**

**Read the feature's own build files before believing the element's dependency list.** Two
things were only true after checking, and both changed the argument:

- The notifier is *not* a g-s-d plug-in module despite the name and the install path. It is
  a standalone `executable()` whose meson deps are gmodule, gtk3, libnotify and udisks2;
  `dependency('gnome-settings-daemon')` appears nowhere in the project. So g-s-d is not a
  build requirement at all — the element-level dep is upstream's own packaging choice, and a
  mirror could keep the feature *and* drop the dep.
- What actually makes it unreachable is its autostart entry:
  `/etc/xdg/autostart/org.gnome.SettingsDaemon.DiskUtilityNotify.desktop` is
  `OnlyShowIn=GNOME;`. **krytis does process XDG autostart** — Umbriel's
  `umbriel-session.target` carries `Wants=xdg-desktop-autostart.target`, so
  `systemd-xdg-autostart-generator` runs over `/etc/xdg/autostart` on every session — but
  the session sets `XDG_CURRENT_DESKTOP` to `umbriel` (#1566) and the generator honours `OnlyShowIn`, so the generated unit's
  condition never passes.

Do not reach for "it's GNOME-only, so it can't run here" as a *reason* — reach for the
mechanism. "krytis never starts `gnome-session`, so `PartOf=gnome-session.target` units stay
dead" is true for g-s-d's own services and would have been the wrong argument for this
feature, which is autostart-driven and would otherwise have run fine.

**The trap: the upstream element's dependency list is only complete *given* the dependency
you removed.** gnome-disk-utility's `meson.build` calls `dependency('libcanberra-gtk3')`
and `dependency('libnotify')` at top level, outside the `gsd_plugin` block; upstream's
element declares neither, because g-s-d supplies both transitively. Drop g-s-d without
adding them and `meson setup` fails in the sandbox. Nothing static catches this — `bst
show`, `mise run validate` and a set-difference all pass, because the missing deps are a
*staging* fact, not a graph fact. So after removing a dep from a mirrored element, re-read
the upstream build definition and declare every `dependency()`/`find_program()` the removed
element was silently covering.

Conventions for this flavour of mirror (a leaf app, as opposed to the override-target
mirrors in `elements/overrides/` — see § Mirroring a junction element to patch its *source*):

- It lives where a first-party element of its kind would (`elements/desktop/`), and the stack
  depends on it directly. No junction `overrides:` entry — nothing else references the
  upstream path. `desktop/xwayland-satellite.bst` (#499, removed with niri in #1567) was the
  other example of this shape.
- Leave `project_licensedir` alone. The pin to `%{licensedir}/gnome` is only needed when the
  mirrored element is consumed through `kind: filter` elements with an `overlap-whitelist`
  expanded in the upstream project's scope; a leaf app has no such consumer.
- Re-namespace every junction-local dependency with the junction prefix
  (`core-deps/udisks2.bst` → `gnome-build-meta.bst:core-deps/udisks2.bst`), replace
  `buildsystems/meson.bst` with `freedesktop-sdk.bst:public-stacks/buildsystem-meson.bst`,
  and drop the `(@): include/*-for-recc.yml` include and any `channel`-keyed conditional
  (krytis defines no `channel` option; flatten its `stable` arm into `depends:`).
- Ship a `mise run <name>-check` drift task and keep the element **out** of the
  `track-bst-sources.yml` matrix: the ref is tied to the junction bump, not tracked
  independently. That is the § Element update path answer for mirrors.

Three things that bit the check task itself, all worth copying:

- `grep -vxF "- foo"` fails with `invalid option -- ' '` — a pattern starting with `-` is
  parsed as an option bundle. Every literal dependency line needs `-e`.
- Flatten the `channel` conditional, don't delete it. Deleting the block drops the stable
  arm's own deps (`libhandy`, `gtk+-3`) from the comparison, so an upstream change to either
  would go unnoticed.
- Filter dependency lines as `^- .*\.bst$`. A bare `^- ` also matches `- kind: tar` from the
  `sources:` list, which then shows up as phantom drift.

Compare deps as *sorted sets*, not line-for-line: the mirror re-namespaces every entry, so
a positional diff is noise by construction.

### Meson `find_program()` calling a tool by the wrong name

Some upstream meson projects call `find_program('<tool>')` expecting a specific CLI (e.g. Dart Sass's `sass`), but freedesktop-sdk/gnome-build-meta only vendor a different implementation of that tool under a different binary name with an incompatible CLI (e.g. `sassc`, the libsass C implementation — same *purpose*, different flags and positional-arg conventions). There's no BST-level program-name remapping for this.

Fix: add a tiny `kind: manual` element that installs a shim script under the expected binary name into `%{bindir}`, translating the call into the available tool's actual CLI, and list it under the consuming element's `build-depends:` (not `depends:` — it's a build-time-only tool, not part of the runtime image).

**This only fixes a CLI-syntax mismatch, not a capability gap.** A shim can never make a substitute tool understand syntax it structurally doesn't implement — it just translates flags/positional args into a call the substitute *can* already handle. The worked example here was a `deps/sass-shim.bst` element, added with adw-gtk3 in #271 and **deleted again** in `7a49269` — it does not exist in the tree today, and `elements/deps/` now holds only `i2c-tools.bst`. It bridged `sass --no-source-map IN OUT` to `sassc IN OUT` for `desktop/adw-gtk3.bst`, which worked right up until adw-gtk3's SCSS turned out to use Dart Sass's `@use`/`@forward` module system throughout. `sassc` is built on `libsass`, which never implemented `@use`/`@forward` at all — the upstream feature request is permanently closed (`sass/libsass#2807`: "LibSass is now deprecated and we aren't expecting to add any additional features to it"). No flag translation fixes that; `sassc` silently mis-parsed every `@use` line, corrupting the compiled CSS in ways GTK's own strict CSS parser then rejected (`Theme parsing error: ...: unknown @ rule`) with real visual fallout (a `.background:backdrop` rule — the unfocused-window background — was among the casualties). The element now installs upstream's own prebuilt release tarball (built with a real Dart Sass toolchain) instead of building from source; see `elements/desktop/adw-gtk3.bst`'s header comment for the full account and `mise/tasks/tarball-update`'s TARGETS table for its update path.

Before reaching for this shim pattern, check whether the mismatch is "wrong flags/binary name" (shimmable) or "the substitute tool's implementation is missing a whole language feature the upstream build actually exercises" (not shimmable — the fix is a prebuilt-artifact source or vendoring the real tool, not a wrapper script).

Keep the shim narrowly scoped to the one call site that needs it — don't generalize it into a "compat layer" for the tool in general; that's speculative work the actual usage doesn't need.

### Porting a whole element directory verbatim from a sibling project

A directory-wide `cp` of `elements/<upstream-dir>/*.bst` into a
differently-named local directory gets every **external** reference right —
krytis, zirconium-hawaii and dakota all use identical
`freedesktop-sdk.bst:`/`gnome-build-meta.bst:`/`deps/*.bst` paths — and every
**internal same-directory** reference wrong. `cp` does not know the directory
is being renamed, so a `build-depends: - sysext/jackrabbit/lib32.bst` inside
the copied `lib32-filter.bst` still names the *upstream* directory after
landing at `sysext/gaming/lib32-filter.bst`. It is still valid YAML pointing
at a path that does not exist locally.

After any multi-file port, grep the new directory for the **old** directory
name before trusting it:

```shell
grep -rn '<upstream-dir>' elements/<local-dir>/
```

**Then resolve the graph, don't just parse it.** `mise run validate` runs
`bst show --deps all`, which resolves sources and evaluates
`fatal-warnings:` — that is the cheapest check that catches a dangling element
reference or an `unaliased-url` in a ported `cargo2` block (see § Rust / Cargo
Projects). A YAML- or reference-only audit passes clean on both. If a port adds
a new top-level target that no existing stack pulls in, add it to
`mise/tasks/validate` so the cheap check actually covers it.

## Element Update Path

Every element must have a defined update path. **`bst source track` is a no-op on `kind: tar` and `kind: remote` sources** — these source kinds don't have a tracking ref BST can follow. Without an explicit update path the element silently drifts out of the automated update loop.

| Source kind | Update mechanism |
|---|---|
| `git_repo` with `track:` glob | Add a matrix entry to the `track` job in `.github/workflows/track-bst-sources.yml` |
| `kind: tar` / `kind: remote` / `kind: zip` (archive-pinned) | Add a row to `TARGETS` in `mise/tasks/tarball-update` and the name to the `track-tarball` matrix. `bst source track` is a no-op on `zip` too. For a monorepo with per-family release tags and `.zip` assets, use the `github-release-family` provider (`desktop/noto-sans-symbols2.bst`, #1950). Write a bespoke `<name>-update` task only when the element genuinely does not fit a provider — `ghostty-update` (33 Zig deps), `falcond-update`, and `tailscale-update` (two arch-conditional tarballs plus signature verification, § Verify the vendor's own signature in a bespoke update task) are the standing examples |
| `kind: anitya` (release tarball listed on release-monitoring.org) | Add a matrix entry to the `track` job, the same as `git_repo`. `bst source track` resolves it. `anitya` must be registered in `project.conf` first; see § `kind: anitya` tracks release tarballs |

### Update path gate options

Moved here from `AGENTS.md` § Mandatory Gates (#2047), which keeps a one-line summary.

Before opening a PR that adds a new element, confirm one of:
- (a) The source is `git_repo` with a `track:` glob **and** the element is listed in the `track` matrix in `.github/workflows/track-bst-sources.yml`.
- (b) The element has a row in `TARGETS` in `mise/tasks/tarball-update` **and** is in the `track-tarball` matrix in `track-bst-sources.yml`; or, for an element no provider fits, a bespoke `<name>-update` mise task exists **and** a corresponding CI job in `track-bst-sources.yml` follows the `track-mise` pattern.
- (c) The source is `kind: anitya` (buildstream-plugins-community 2.4.0+, already pinned) **and** the element is listed in the `track` matrix, the same as (a). `bst source track` resolves an anitya source from release-monitoring.org, so no task is needed. Prerequisite: `anitya` must be added to the `plugins/buildstream-plugins-community.bst` sources list in `project.conf`; it isn't there as of 2026-10-14. The source has limits (no `base-dir`, tar only, no version-series hold); see `docs/skills/bst.md` § `kind: anitya` tracks release tarballs.



### Verify the vendor's own signature in a bespoke update task

A `ref:` sha256 proves the artifact didn't change after we pinned it. It says nothing about
whether the bytes we pinned are the ones the vendor built. If the vendor signs its releases,
the update task is the place to check that, because it is the only step that ever sees a
new artifact. `mise/tasks/tailscale-update` (#1384) is the worked example for Tailscale's
distsign scheme (tailscale/tailscale `clientupdate/distsign/distsign.go`):

- **Pin the roots in the repo, never fetch them.** `mise/lib/tailscale-distsign-roots.pem`
  carries the root public keys copied from the upstream source tree, with the commit
  they came from. A root rotation then fails the tracking job loudly, and the fix is a
  reviewed edit to that file. It is never a silent trust change. As of 2026-10-22,
  `distsign.pub` verifies against `crawshaw-root`, not `distsign-prod-root-1`, so pinning
  only the "prod" key would have failed from the first run.
- **Plain `openssl` is enough.** Tailscale's PEM blocks hold raw 32-byte ed25519 keys under
  their own labels (`ROOT PUBLIC KEY`, `SIGNING PUBLIC KEY`). Prefix the bytes with the
  SubjectPublicKeyInfo header `302a300506032b6570032100` and `openssl pkeyutl -verify
  -pubin -keyform DER -rawin` accepts them. A package `.sig` signs `BLAKE2s-256(file) ‖
  uint64_le(len(file))`, not the file itself; Python's `hashlib.blake2s` builds that
  message.
- **Know where each file lives.** The signing-key bundle is at the host root
  (`https://pkgs.tailscale.com/distsign.pub`), the packages under `/stable/`.
  `/stable/distsign.pub` is a 404, so a task that derives both from one base URL fails
  every run.
- **Fail closed and write last.** Validate the feed filename with a strict regex and build
  the URL on a fixed host, require exact sizes (64-byte signatures, 32-byte keys, a bare
  64-hex `.sha256`), verify every architecture, and only then compute the new `ref:`s from
  the same downloaded bytes and edit the element.
- **Give the initial pin positive evidence.** A scheduled run on an unchanged version
  exits before verifying anything, so the hand-written first pin would otherwise never be
  checked. `mise run tailscale-update --verify-current` verifies the pinned refs without
  editing. Run it whenever the element or the pinned roots change by hand.

### `kind: anitya` tracks release tarballs

*Source: zirconium-hawaii `a446abd`, which needs buildstream-plugins-community 2.4.0
(zirconium-hawaii `c64e802`). Mined 2026-10-14. Behaviour below is read from
`sources/anitya.py` and `sources/_utils.py` in the 2.4.0 sdist that
`elements/plugins/buildstream-plugins-community.bst` already pins.*

buildstream-plugins-community 2.4.0 adds an `anitya` source that makes `bst source track`
work on a release tarball. That closes the `kind: tar` blind spot above in-band, without a
`tarball-update` row:

- **Track.** It queries release-monitoring.org (`<api-url>versions/?project_id=<project-id>`,
  default `https://release-monitoring.org/api/v2/`) and takes `stable_versions[0]`.
- **URL.** It renders the `url:` template with Python `str.format`: `{version}`, `{major}`,
  `{minor}`, `{patch}`, `{prerelease}`, `{metadata}`. This is not BuildStream's `%{version}`,
  so the element drops its own `version:` variable. Source aliases and `(?)` arch
  conditionals still work.
- **Ref.** It downloads the file and records `ref: {version: …, sha256sum: …}`.

```yaml
sources:
- kind: anitya
  project-id: 1234          # from the project's release-monitoring.org URL
  url: github_files:owner/repo/releases/download/v{version}/repo-{version}.tar.gz
  ref:
    version: 1.2.3
    sha256sum: <sha256>
```

Four limits, all visible in the plugin source:

1. **It always strips the archive's top-level directory and has no `base-dir`.**
   `TarStager` drops the first path component and every member that has only one. A flat
   archive therefore stages nothing. That is the nerd-font failure in `a446abd`'s commit
   body. **A fix exists but is unreleased:** buildstream-plugins-community MR !499
   (`sources/_utils.py`: keep members with no directory component, skip only the root
   directory entry; "Fixes #117"). As of 2026-10-31 the newest bpc release is still 2.4.0,
   so the fix is only reachable as a patch. zirconium-hawaii `9396c06` carries it as
   `patches/buildstream-plugins-community/0001-…patch` through a `kind: patch_queue`
   source on its `plugins/buildstream-plugins-community.bst`, and with it moved
   `jetbrains-mono-nerd-font` (a flat `.tar.xz`) to `kind: anitya`; `maple-mono` stays on
   `kind: zip`. Krytis can do the same for a flat archive, or wait for the release after
   2.4.0 — check its changelog for #117 before dropping such a patch.
2. **Tar only.** `anitya.py` always stages through `TarStager`, with no zip path.
3. **No version-series hold.** `track` always takes the newest stable version. Its
   `exclude:` key filters *archive members* at stage time, not versions, which is easy to
   misread as `git_repo`'s tag `exclude:`.
4. **Track fails if the asset isn't uploaded yet.** If release-monitoring.org lists a
   version before its release asset exists, the download 404s. The failure is loud (track
   errors) rather than silent. Krytis's `tarball-update` providers can instead pick the newest
   release that actually carries the asset (§ `releases/latest` is not "the latest source
   release").

**Prerequisite: register the plugin.** `project.conf` lists the
`plugins/buildstream-plugins-community.bst` sources it loads (`cargo2`, `git_module`,
`git_repo`, `go_module`, `patch_queue`, `zip`). `anitya` isn't among them, and
`grep -rn anitya elements project.conf` finds nothing (re-checked 2026-10-31). Add it in the same PR
as the first `kind: anitya` element. Its `requests` import is already covered:
`pyproject.toml` lists `requests` for `git_repo`.

**The `track` job needs only a matrix entry**, because it runs plain `bst source track`.
Two side effects:

- The PR title's version comes from single-line `ref: <value>` lines (§ The track job's PR
  title/version comes from parsing the git-describe `ref:`). An anitya ref is a two-key
  mapping, so those PRs get the base title with no `old -> new`.
- The step's "ref format normalized" skip doesn't apply, because there is no 40-hex SHA to
  compare.

**Which krytis elements fit** (checked 2026-10-14 against each element's source block):

- **Fit:** single-top-directory release tarballs that `mise/tasks/tarball-update`'s
  `TARGETS` or a bespoke track job handles today. Examples: `desktop/cage.bst`,
  `desktop/greetd.bst`, `desktop/gtk4-layer-shell.bst`, `desktop/wlr-randr.bst`,
  `desktop/sdbus-cpp.bst`, `desktop/wlroots.bst`, `core/gum.bst` (zirconium-hawaii
  converted gum in `a446abd`), `desktop/libsodium.bst`, `desktop/libqalculate.bst`. Each
  also needs a release-monitoring.org project that lists the right version stream.
- **Don't fit:**
  - flat archives with `base-dir: ""` (`desktop/adw-gtk3.bst`, `desktop/symbols-nerd-font.bst`)
  - anything that needs a series hold (`desktop/zig-0.16.bst`, the qemu 10.x pin)
  - PyPI's hashed download paths, which can't be templated
  - the CachyOS kernel `.pkg.tar.zst`
  - the generated Zig dependency sets
- **Keep the scripts for the rest.** "Newest release that carries the asset" and series
  holds are exactly what `tarball-update` can express and anitya can't.

### `kind: go_mod_vendor` builds a Go program from source

*Source: zirconium-hawaii `5893c29` (on top of `221cb38`, bpc 2.5.0), mined 2026-11-15.*

buildstream-plugins-community 2.5.0 (`elements/plugins/buildstream-plugins-community.bst`
pins it) adds a `go_mod_vendor` source. Put it after a `git_repo` source. On
`bst source track` it reads the checkout's `go.sum` and regenerates its own
`module`/`version`/`sha256sum` ref list. When staged, it writes `vendor/` and
`vendor/modules.txt`. So a Go program becomes `git_repo` + `track:` + a `track` matrix entry
(update-path option (a)), with no `<name>-update` task to maintain. zirconium moved gum and
fzf to it, and dropped the update scripts for three of its own Go tools.

Three things to know before using it:

- **The config key is `proxy-url`, not the `url:` the plugin's docstring shows.**
  `configure()` only accepts `proxy-url` (default `https://proxy.golang.org`). zirconium
  sets it once for every element in `project.conf`'s `sources: go_mod_vendor: config:
  proxy-url: "golang-proxy:"`, with that alias in `include/aliases.yml`. Krytis has
  neither yet, and `go_mod_vendor` is missing from `project.conf`'s plugin `sources:`
  list.
- Build-depend on `components/go.bst` and `components/git.bst`.
- **It doesn't work for every module.** zirconium had it fail at fetch for chezmoi and
  write a malformed `vendor/modules.txt` for dux-shell, and kept those on their old
  sources at first. zirconium-hawaii `f73df05` later moved dux-shell over with a one-line
  `sed` workaround (deferred on #479 until krytis builds a Go program from source).

Krytis's Go programs are prebuilt release tarballs with bespoke updaters:
`elements/core/gum.bst` (`gum-update`) and `elements/core/tailscale.bst`
(`tailscale-update`). gum is the clean candidate to switch. Keep tailscale prebuilt:
`tailscale-update` checks the release against tailscale's distsign signatures with pinned
roots (`mise/lib/tailscale-distsign-roots.pem`), and a source build would lose that check
(`docs/skills/dakota.md` § Tailscale: what krytis took from dakota and where it diverges (#1384)).

### `git_repo` (dulwich) fetches can be blocked by Anubis, and abort the whole build

`buildstream-plugins-community`'s `git_repo` fetches over dulwich, not the `git` binary, and
`_git_utils.py` hands dulwich no config (its `Repo` overrides `get_config_stack()` to an
empty stack), so `http.useragent` cannot be set. VideoLAN's forges, `code.videolan.org` and
`git.videolan.org`, sit behind Anubis, which **intermittently** answers git requests with
the "Making sure you're not a bot!" HTML page. At 08:40 on 2026-10-08, `info/refs` for
`libdvdcss.git` returned `text/html` to `dulwich/…` and `git/dulwich/1.2.17` User-Agents,
and the real advertisement to `git/2.47.0`. Two hours later the same dulwich User-Agent got
the real advertisement for `libdvdcss`, `dav1d` and `nv-codec-headers`. So a check that
passes now proves nothing about the next fetch.

dulwich then raises `ValueError: Invalid info/refs format`. BuildStream reports that as a
`BUG`, not a fetch `FAILURE`, so it **does not try the next mirror or the alias URL**. The
whole session stops ("Fetch Queue: … failed 1"). On the cold-build bench (#1126) this hit
gnome's `core-deps/libdvdcss.bst` (run 37737682742). It also hit fdsdk's
`components/dav1d.bst` (run 37746632670), after fdsdk's gitlab.com mirror of `dav1d` had
failed first. The image closure has seven VideoLAN-hosted sources (`grep -rE 'url:
(git_)?videolan:'` in both junctions, 2026-10-08):

- fdsdk: `components/dav1d.bst` and `extensions/codecs-extra/libx264.bst` (`videolan:`),
  and `components/nv-codec-headers.bst` (`git_videolan:`);
- gnome: `core-deps/libdvdcss.bst`, `libdvdread.bst`, and `libbluray.bst` (with
  `libudfread`).

Production does not see it, because these sources are in bow's source cache. A build
without bow's source cache does: a fresh box, or bow losing the blobs.

What does **not** work: `file://` as a mirror. dulwich's local client fails against the
plugin with `TypeError: determine_wants() did not return a list`. What works: `git clone
--mirror` with real git, `git daemon --export-all --base-path=<dir> --listen=127.0.0.1`,
and a one-off `--config` whose `projects: <name>: mirrors:` points each alias at
`git://127.0.0.1:<port>/<alias>/`. Project names are `freedesktop-sdk` and `gnome`, not
`gnome-build-meta`. A user-config `mirrors:` list *replaces* the project's mirrors for that
project, and a `source fetch` through it leaves the source fetched for later runs on the
normal config. `bench-cold-build.yml`'s "Pre-fetch Anubis-blocked sources" step does exactly
this for all seven.

### A hung source download stalls the whole build, with no timeout

A source fetch whose TCP connection stays open while the server sends nothing never
fails: nothing in the download path sets a read timeout. The element's fetch stays
"running", every element that needs it waits, and once the rest of the graph has built,
`bst` sits idle. In cold-build bench run 37750722696 (#1126) that lasted 4h44m with the
box at 100% idle. `freedesktop-sdk.bst:components/gstreamer-plugins-rs.bst` was stuck on
one crate from gitlab.com's raw-files mirror. The job's own timeout (72h there, 24h in
cache-warm) is the only backstop.

**How to spot it:** CPU idle in `vmstat`, `bst-build.log` not written for a long time, and
an element with a `START … -fetch.` line but no closing line. `ss -tnp` shows the `bst`
process holding an ESTABLISHED socket with empty queues.

**How to clear it without losing the run:** `ss -K -tn dst "[<addr>]" dport = :443` destroys
that socket. The download then fails, BuildStream tries the next URL (here
`static.crates.io`), and the build carries on. Cancelling instead would cost the job.

### `git_repo` tracking: excluding a bad tag, and patching ahead of a vendored ref

**A `ref:` downgrade alone doesn't stick — add the bad tag to `exclude:` too.** *Source:
zirconium-hawaii `7b4bf41` — "chore: pin bootc by excluding 1.16.7".* When a `track: v*`
element's upstream ships a broken release, rolling `ref:` back to the last-good tag is not
enough: the next `bst source track` run will happily re-resolve to the excluded tag again,
since nothing told it not to. Add the bad tag to the source's `exclude:` list alongside the
downgraded `ref:`:

```yaml
- kind: git_repo
  url: github:bootc-dev/bootc.git
  track: v*
  ref: v1.16.6-0-gcf828dc1ec9eb4cac647992a2b09b3a67e5b8868
  exclude:
  - v1.16.7
```

`elements/core/bootc.bst` tracks `v*` on the same upstream project and carries only the
pre-release `exclude:` patterns (see the next section). If a future bootc point release
ships broken, add that tag to the same list as well as rolling `ref:` back.

**Patching a junction's own vendored source pin lands a point-fix immediately, without
waiting for the next full junction bump.** *Source: zirconium-hawaii `30febd5`, `5cb27df`.*
A junction like `freedesktop-sdk.bst` vendors its own internal source pins in its own tree
(e.g. freedesktop-sdk's `elements/extensions/mesa/mesa-sources.yml` and
`elements/include/ostree-source.yml` — junction-side paths, not krytis ones). If one
of those pinned versions has a known-bad regression, you don't have to wait for krytis's
own `freedesktop-sdk.bst` ref to advance past it (which drags in every other unrelated
change from the intervening period, and can be weeks out) — add a `patch_queue` entry
against the junction itself that bumps just that one internal YAML file's `ref:`, sourced
from the upstream project's own follow-up fix commit. Same `patch_queue`-on-a-junction
mechanism as § Overriding a Single freedesktop-sdk Component Element / § Junction Override
Pattern below — this is the narrower use: bumping one vendored ref inside the junction's
own source list, not swapping an entire component element. Note dakota's separate lesson
above (Patch queues on junctions destroy upstream cache reuse, in `docs/skills/dakota.md`)
about the cache-key cost of any junction-level patch — weigh that against the wait either
way. (The two specific bugs that motivated this in zirconium-hawaii — mesa 26.1.6 and
ostree v2026.3 — were already fixed at the fdsdk pin of the day, 26.08rc.2, which carried
mesa-26.1.8 and ostree v2026.4. The pin is `freedesktop-sdk-26.08.2` as of 2026-10-20, which
is strictly later, so there is still nothing to backport. Record the technique for the next
time this happens.)

### `git_repo` tracking: every tag glob needs a pre-release `exclude:` (#1342)

`bst source track` lists the remote's refs, keeps those matching `refs/(heads|tags)/<track>`
minus any matching an `exclude:` pattern, and takes `max(…, key=version_sort_key)`
(`buildstream_plugins_community/sources/_git_utils.py` `resolve_ref`). The key splits each
ref into letter and digit runs and sorts letters *below* digits, but only when they meet at
the same position. So `1.beta` loses to `1.0`. A pre-release with a suffix *after* the full
version is a different case. `v1.3.0` is a prefix of `v1.3.0-rc.1`, and Python ranks a list
below any longer list it is a prefix of. So **`v1.3.0-rc.1` beats `v1.3.0`** as well as
`v1.2.1`, and only `v1.3.1` outranks it. (This section said the opposite until 2026-11-10.
Checked against the pinned 2.5.0 `version_sort_key` with oo7's `0.8.0.beta` vs `0.8.0`.)
Once upstream tags the next release's first pre-release, an unguarded glob tracks to it,
and it stays there after the stable release ships. That is how #1323 bumped xdg-utils to
`v1.3.0-rc.1`.

- **A narrower glob doesn't help.** Patterns go through `fnmatch.translate`, where `*` spans
  `-` and `.`. `v*.*.*`, `*.*.*` and `v[0-9]*.[0-9]*.[0-9]*` all match `-rc.1`, `.pre1` and
  `-dev.20230711`.
- **Matching is case-sensitive.** `fnmatch.translate` adds no `IGNORECASE`, so `'*rc*'` does
  not catch openssh's `V_1_2_3_PRE1`.
- **Branches can't win against tags.** The key covers the full ref name, and `tags` sorts
  above `heads`, so a matching `refs/heads/v2.x` (spdlog) only matters if no tag matches.

**Convention:** every `git_repo` source that tracks tags carries `'*rc*'`, `'*alpha*'` and
`'*beta*'`, plus whatever naming its upstream has actually used. Use the dash-free forms:
freedesktop-sdk tags `26.08beta.4` and `26.08rc.2`, and Solaar `1.1.20rc3`. Extras carried as of
#1342: openssh `'*PRE*'`, `'*BETA*'`, `'*TEST*'`, `'*RC*'` (including the underscore-less
`V_1_2PRE17`); sudo-rs `'*-dev*'`; vainfo `'*pre*'`. Mesa, Solaar and ddcutil had their own
lists before this and kept them. Branch-tracking sources (`refs/heads/main`, `master`,
`gnome-51`) and single-tag pins (`efibootmgr` `18`) need none.

**oo7 follows the GNOME junction (#2091).** The former local recipe tracked
pre-releases as well as stable tags. Its independent update to 0.7.3 broke
tokenless Secret portal requests. The daemon, PAM module and portal now share
GNOME’s `core-deps/oo7.inc`. Build the three `gnome-build-meta.bst:core-deps/oo7-*.bst`
elements and `config/oo7-login-helper.bst` before running the three oo7 tests.
Each test checks out only its required artifacts. See [the portal gate](../design/secrets-service.md).

**Junction mirrors are the exception: leave their `track:` exactly as upstream wrote it,
with no added `exclude:`.** `elements/overrides/{btrfs-progs,libdecor,libportal,plymouth}.bst`
copy an fdsdk or gnome-build-meta element verbatim. They are deliberately kept out of the
track matrix and are pinned to the junction's ref;
their `track:` exists only so the copy matches upstream's element. An added `exclude:`
protects nothing there, and it fails `mise run btrfs-progs-check`, which compares the whole
source list against the junction's element. `gtk3-mirror-check`
happened not to notice. Before adding an `exclude:`, read the element
header's "Update path" line.

**Choosing patterns for a new element:** list the upstream tags, drop the ones the exclude
matches, and check that each dropped tag really is a pre-release. A loose pattern can catch
a stable tag by substring (a hypothetical `*rc*` against `v2.0-source`). Upstream's odd
non-pre-release suffixes (sudo-rs `v0.2.6-man`, rust-bindgen `v0.52.0-sp1`, uutils
`0.0.30-delete`) are a separate hazard; they only matter while they are the newest match.

```shell
git ls-remote --tags <url> | grep -v '\^{}' | cut -f2 | sed 's|refs/tags/||' | sort -V
```

**Changing `exclude:` (or `track:`) never changes a cache key.** `git_repo`'s
`get_unique_key()` is `{"ref": …, "bugfix": 1}`. For #1342, `bst show --deps all
--format '%{name} %{full-key}' oci/krytis/image.bst` gave identical keys for all 925 elements
before and after the change. That includes `freedesktop-sdk.bst`'s junction source. The proof
for this kind of PR is a `bst source track` run that resolves to the same refs as before, plus
the mirror drift checks above, not an image build. Track only elements whose update path is
tracking: on a pinned mirror, `bst source track` jumps to upstream's newest tag. On a
mirror that carries patches, that then fails when they don't apply to the new tag (the
since-dropped rust-bindgen mirror's patches didn't apply to `v0.73.2`). Tracking
rewrites `ref:` in place, so with nothing staged save the diff first (`git diff > x.patch`),
track, compare, then `git checkout -- elements && git apply x.patch`.

### One shared updater, not one script per element (#648)

`mise/tasks/tarball-update` covers ten elements through six providers today (`github-release`,
`github-release-glued`, `github-tag`, `gitlab-fdo-tag`, `pypi`, `zig-series`) — it started at
nine/four and grows by a row, not a script — because they differ
only in where the version comes from and how the URL is spelled. `--list` prints the table;
`tarball-update all` walks every entry and is the audit run — it keeps going past a failing
upstream and reports at the end, since stopping at the first would hide the state of
everything after it.

Three things that bit while writing it, both worth knowing before adding a provider:

- **Use tags, not releases, for GitHub tag archives.** `repos/<repo>/releases/latest` 404s on
  projects that tag but never publish a Release. `greetd` is the case here — a sourcehut
  project whose GitHub side is a mirror.
- **Never bump a version with a blanket `sed s|$old|$new|g`.** PyPI renamed sdists from
  hyphens to underscores under PEP 625, so substituting `2.5.0` → `2.8.0` in
  `buildstream-plugins-2.5.0.tar.gz` produced a **404 URL carrying a correct sha256** — a
  dead link that no checksum check catches and that only surfaces on a cold fetch. Rewrite
  the whole `url:` line from what the upstream API actually returned, and take PyPI's hashed
  path verbatim rather than reconstructing one. A blanket substitution also rewrites any
  other occurrence of the version string in the element.
- **Scope the "current version" `grep` to the `url:` line, never the whole element.** A
  version number in a header comment (e.g. `# wlroots 0.20.1 — ...`) matches the same regex
  as the real `url:` line, and `head -1` silently prefers whichever comes first in the file.
  When #652 hand-bumped wlroots' `url:`/`ref:` pair to 0.20.2 but left the header comment
  saying 0.20.1, the tracker read `cur=0.20.1` from the comment, decided an update was due,
  downloaded 0.20.2 again, and then failed to find a `url:` line containing "0.20.1" to
  rewrite — a hard failure, not a silent no-op, but only because the stale text happened to
  still parse as a valid version. `url_lines()` isolates `^\s*url:\s*` lines before any
  per-provider regex runs, so a stale comment can't be picked up as `cur`. Applies to any
  hand-written `<x>-update` task too, not just `tarball-update` — `falcond-update`'s
  `CURRENT_TAG` extraction does the same.

**Series-pinned elements need a constrained tracker, not the latest release.**
`desktop/zig-0.16.bst` exists because falcond is built on Zig 0.16 while
`desktop/zig.bst` follows ghostty (0.15.2 until ghostty 1.4.0 moved it to 0.17.0, #1435).
Tracking "latest Zig" would silently move it to 0.17 and break falcond, so its provider is `zig-series` with the series as the locator. Any element that is
pinned to a major/minor on purpose wants the same treatment — check *why* a version is pinned
before writing its updater.

### Auditing the whole tree for elements with no update path (#640)

The gate is per-PR, so it only catches elements as they are *added*. Nothing re-checks the
existing tree, and a `kind: tar` element with no task fails silently and permanently — the
symptom is not an error, it is the absence of update PRs, which nobody notices.
`desktop/libqalculate.bst` sat two releases stale that way and was only spotted because it
failed to build for an unrelated reason during the fdsdk 26.08 bump (#305).

**`mise run update-path-check` audits the whole tree, and `checks.yml` runs it on every PR**
(#1621). It is the bash below, made a failing check. An element with any non-local source is
covered when its path appears in `.github/workflows/track-bst-sources.yml`, or when a
`mise/tasks/*` file names its path **and** the workflow runs that task. Otherwise it needs a
`DERIVED` or `PINNED` entry in the task itself, with a reason. The bash is kept because it
shows the two halves the task checks.

```bash
# untrackable elements: a tar/remote source and no `track:` anywhere in the file
for f in $(grep -rlE '^\s*-?\s*kind:\s*(tar|remote)' elements/); do
    grep -qE '^\s*track:' "$f" || echo "$f"
done
```

Then, for each hit, grep `mise/tasks/` for the element path and
`.github/workflows/track-bst-sources.yml` for the task name.

**Match on the element path, not the task name.** Several updaters are not named after their
element and a name-based check reports them as false gaps: `core/linux-cachyos.bst` is updated
by `kernel-update`, and `desktop/zig.bst` by `ghostty-update` (which bumps Zig when ghostty's
`minimum_zig_version` moves). A naive name match over-reported 12 gaps where there were 9.

**A `track:` line is half of the path.** A `git_repo` element with `track: v*` still never
moves unless `track-bst-sources.yml` lists it in a `track` matrix group or a check task watches
it. `overrides/frei0r.bst` had the glob and no matrix entry, so it sat on v3.1.3 for eleven
weeks after upstream's v3.3.0 fixed the bug it worked around. It was dropped on 2026-11-04.
The audit for this half:

```bash
# git_repo/anitya elements with a track: glob that the workflow never names
for f in $(grep -rlE 'kind:\s*(git_repo|git_module|anitya)' elements/); do
    grep -qE '^\s*track:' "$f" || continue
    e=${f#elements/}; n=$(basename "$f" .bst)
    grep -qE "$e|\b$n\b" .github/workflows/track-bst-sources.yml || echo "$e"
done
```

On 2026-11-04 it listed eight elements. Five are junction mirrors that have their own check
task (`btrfs-progs-check`, `python3-pil-check`, `gtk3-mirror-check`, and `libdisplay-info-check`
until that hold went with niri in #1567).
`desktop/mesa-all-codecs.bst` says in its header that it follows the junction bump by hand.
`core/openssh.bst` and `dev/virt-firmware.bst` had no update path, and on 2026-11-15
they still had none. #1621 added both to the `manual-merge` track group. Their first
`bst source track` showed the cost of the gap: openssh was three releases behind
(`V_10_3_P1` against `V_10_6_P2`), and virt-firmware was on 26.7.4 against 26.10.

**That is why the audit should fail CI rather than live in a doc** (dakota `9efab9b`,
mined 2026-11-15; tracked as #1621). dakota's `scripts/test_update_sources.py` fails on
any element with a network source that isn't in one of three lists:

- **tracked**, by `bst source track`, a kernel updater or a release updater;
- **`DERIVED`**, meaning its pin must equal another component's and that owner's updater
  moves it (vte follows the gbm junction; zig follows ghostty);
- **`PINNED`**, with a written decision that blocks the move. Its rule: "A missing updater
  is not a pin reason."

Krytis's version is `mise/tasks/update-path-check`. Its `DERIVED` table holds the
junction mirrors and overrides (eight on 2026-11-29, after `overrides/libdisplay-info.bst`
went with niri in #1567; seven since the fdsdk 26.08.5 bump dropped `overrides/python3-pil.bst`). Each entry names what the element follows and, where one
exists, the check task that catches drift (`btrfs-progs-check`, `gtk3-mirror-check`,
`gnome-disk-utility-check`). `PINNED` is
empty. The task also fails on a stale entry: an element that's gone, has no network source
any more, or is now in the workflow anyway, and on a DERIVED entry whose check task doesn't
exist. **None of those check tasks runs in any workflow** (`grep -rn <task> .github/` finds
nothing): they're run by hand at a junction bump. So a DERIVED entry means "the junction
bump moves this, and someone runs its check then", not "CI watches it".

### Removing an element touches more than the element (#1194)

An element with its own update path is wired into about seven files, and only the first two
are obvious. Removing native Equibop (#1194) touched:

| What | Where |
|---|---|
| the element and its stack entry | `elements/desktop/<name>.bst`, `elements/stacks/desktop-apps.bst` |
| its updater | `mise/tasks/<name>-update`, or its `TARGETS` row in `mise/tasks/tarball-update` |
| its tracker | `.github/workflows/track-bst-sources.yml`: the `workflow_dispatch` `group` option **and** the `track-<name>` job |
| attribution | `files/fakecap-manifest.tsv`: drop every row whose element column is the element (`grep -vP '\t<element>\t'`), and check the file is still `LC_ALL=C sort -c` clean. Don't regenerate the whole TSV for a removal; see `chunkah.md` § fakecap-manifest.tsv generation |
| ratchets | `mise/tasks/gtk3-audit` `ELEMENTS`/`FILES` rows. A leftover row fails the audit as *stale* |
| aliases | `include/aliases.yml`: before dropping an alias, grep `mise/` as well as `elements/`. `github_raw` had no element user left, but `mise/lib/zig_zon.py` emits it |
| prose | every skill, design doc, live plan and element comment that names it. Re-scope the lessons to past tense; don't delete them |

`mise run docs-links` fails on a backticked `elements/…` path or `mise run <task>` that no
longer exists, in any markdown file. So cite a removed element as `desktop/<name>.bst`
(no `elements/` prefix) and its task by bare name, as the Warp (#1005) and Equibop (#1194)
write-ups do. Verified by probing a scratch `.md` on 2026-10-14: the full `elements/` path
of the deleted Equibop element and a `mise run` of its deleted task were both reported; the
bare `desktop/equibop.bst` was not.

Then grep the open issues too (`gh issue list --state open --search '<name> in:body'`).
`.claude/skills/skill-rot-audit/SKILL.md` § How rot gets in explains why.

### `releases/latest` is not "the latest source release"

An updater that reads `gh api repos/<owner>/<repo>/releases/latest --jq .tag_name` and then
downloads a fixed asset name from that tag has two ways to fail:

- **A release without the asset.** `Qalculate/libqalculate` v5.13.2 (2026-10-10) is a
  Windows-only rebuild: its assets are `qalculate-5.13.2-x64.msi` and `.zip`, with no
  `libqalculate-5.13.2.tar.gz`. From then on `libqalculate-update` 404'd on every run,
  failing `track-libqalculate` even though there was nothing to update.
- **A release published before its assets finish uploading.** A run inside that window
  404s on a file that turns up later. libqalculate's `qalculate-5.13.1-x64.zip` was
  attached about 3 h after its release was published.

**Every updater that downloads a release asset asks
`scripts/github-release-with-assets.sh` instead**, naming the exact assets it is about to
fetch, with `{tag}`/`{ver}` placeholders. It prints the newest non-draft, non-prerelease
release that carries all of them, and that release can be older than the newest one.
`--current <ver>` stops the walk at the pinned release, so an updater never moves
backwards and never fails just because newer releases lack the files.
`--strip-suffix` handles tags like libsodium's `1.0.22-RELEASE`. `--tag-prefix <prefix>` is
for monorepos that tag one release stream per package, such as notofonts/symbols
(`NotoSansSymbols2-v2.008` beside `NotoSansSymbols-v2.003`). Without it, a `{tag}.zip`
template matches the sibling family's asset too, and the updater would switch fonts the
day the sibling releases. In prefix mode, other tags are invisible: they are neither chosen
nor matched against `--current`, even at the same version number. `{ver}` is the tag minus
the prefix, and the walk pages through all releases (`per_page=100`), not just the newest
30, because siblings can crowd those out (#1950). `mise run github-release-assets-test`
covers both modes with fixture release lists. Updaters that download
the tag archive (`archive/refs/tags/<tag>.tar.gz`, which exists for every tag) do not
need it: `falcond-update`, `scx-loader-update` and `tarball-update`'s `github-tag`
provider still read `releases/latest`.

Skipping is not silent. Each skipped release goes to stderr, and under Actions it is also
appended to the step summary, as `` `Qalculate/libqalculate`: skipped release v5.13.2
(missing: libqalculate-5.13.2.tar.gz) ``. That line is the only signal when upstream
*renames* an asset: the updater then reads "up to date" forever, the #640 failure mode.
A skip that repeats across many runs means the template is stale, not that upstream is
slow. To check by hand: `gh api repos/<o>/<r>/releases/tags/<tag> -q '.assets[].name'`.

### An auto-track `ref:` bump often needs new deps — fix them on the tracking PR

**A fix pushed onto an `auto/track-*` branch only survives until the next hourly run** (cron
`13 * * * *`). `scripts/commit-tracking-update.sh` skips its push only when the branch tip *is*
its own commit (same files, same message). A hand commit on top fails that test, so the run
rebuilds the branch from main and moves the ref with `force=true`, wiping the fix. That
happened to the Zig 0.17 port on #1435 on 2026-10-31. A one-commit fix can still win the
race if it merges inside the hour, as oo7 #1408 did. Anything that needs several CI rounds
goes on a non-`auto/` branch: cherry-pick the tracker's commit plus the fixes there and open
a PR from it (#1452). Once that merges, main already carries the update, so the tracker has
nothing to push.

**When the new deps don't depend on the new ref, land them on `main` first instead.** Cherry-picking
the tracker's commit onto your own branch also bypasses its 12 h cooldown (§ Tracking cooldown),
because your PR merges the new `ref:` early. Adding `dependency()` packages before the code that
uses them is harmless (meson doesn't care about unused deps), so a PR that only adds them can merge
on its own. The next hourly run then rebuilds `auto/track-*` from that `main`, and the tracking PR's
build goes green when its cooldown ends. Used for `desktop/luciole.bst`'s `libsoup-3.0`/`libxml-2.0`
(tracker #1655, 2026-11-17).

The `track` job in `track-bst-sources.yml` runs `bst source track` and opens a PR with the new
`ref:`; it does not build anything itself. When an upstream release adds a new
`dependency()` to its `meson.build`/`CMakeLists.txt`, the bump alone fails to build. Before
`build-changed.yml` (#743) such a PR merged green and broke `mise build` on `main`: #400
(`noctalia-greeter` v1.0.0 → v1.1.0) and #401 (`noctalia` → v5.0.0-beta.7) cost three new deps
across two elements (#412). Now the PR's **Build changed elements** check goes red with
meson's `Dependency "<name>" not found`. The ruleset doesn't require that check by name, but
`CI passed` rolls it up (#1562). Tracking auto-merge requires `CI passed`, so a red build
never merges itself (§ Tracking cooldown: ready at 12h, auto-merge at 24h). Read it before
merging by hand. #1325 (noctalia-greeter v1.6.0 → v1.7.0) was
the first catch: v1.7.0 added `libjxl` + `libjxl_threads` for JPEG XL wallpapers, both
satisfied by `freedesktop-sdk.bst:components/libjxl.bst` in `depends:`. fdsdk carries many
libraries krytis has never named (`libjxl`, `highway`, `lcms`, `gflags`). Check
`elements/components/` at the junction's pinned ref before writing a new element.

**When reviewing or merging an auto-track PR on a source-built element, diff the upstream
build file, not just the ref.** One command answers it:

```bash
curl -sL https://raw.githubusercontent.com/<owner>/<repo>/<new-tag>/meson.build \
  | grep -nE "dependency\(|has_header\(|find_program\("
```

Compare that list against the element's `build-depends`/`depends`. Iterating one
`bst build` failure at a time costs ~12 minutes per round trip on a warm cache, because meson
aborts at the *first* missing dependency — reading the upstream build file finds all of them
at once. Beware the non-`dependency()` forms: noctalia-greeter v1.1.0 also gained a bare
`cc.has_header('stb/stb_image_resize2.h')` check, which no `dependency(` grep would surface.

Deps satisfied transitively do not need declaring — `libinput`, `egl`, `glesv2` and
`wayland-server` all resolve for noctalia-greeter through `desktop/wlroots.bst`,
`extensions/mesa/mesa.bst` and `components/wayland.bst`. Only genuinely new top-level
dependencies need an entry. Placement follows § C library deps and Mesa: a shared library
goes in `depends:` (BST stages `depends` at build time too, so headers and `.pc` files are
there), a genuinely header-only package goes in `build-depends:`. Verify which it is rather
than guessing — fdsdk builds `tomlplusplus` as `libtomlplusplus.so.3`, so it is a `depends:`
despite the upstream project being header-only by default.

**A bump of a library element breaks its consumers, not itself, and `build-changed` never
builds the consumers.** It deliberately skips reverse dependencies. #1332 bumped
`desktop/stb.bst` (`nothings/stb` 2c980bb → a7d4c21) green, but upstream had moved
`stb_image_resize2.h` to its own repo, `nothings/stb_image_resize`, so the header vanished from
`/usr/include/stb/`. `stb.bst` still built, since `install ./*.h` just installed fewer files. The
break surfaced on the next unrelated PR whose changed elements pulled in a rebuilt
noctalia-greeter (#1349), as meson's `stb/stb_image_resize2.h not found`. For a tracking PR on
`desktop/stb.bst`, `desktop/nlohmann-json.bst` or `desktop/md4c.bst`, build the consumers before
merging: `mise run bst --pull build desktop/<lib>.bst <consumers>`. The consumers are listed in
`docs/design/image-inventory.md`. A manual element that globs its install files hides a
removed file the same way, so diff the upstream tree's file list too
(`gh api repos/<o>/<r>/compare/<old>...<new> -q '.files[]|select(.status!="modified")'`).

**When the new deps are additive, land them on main first, then update the tracking PR's
branch.** Adding a `depends:` entry the old ref doesn't use is harmless, so it can merge
ahead of the bump in its own PR. Then the tracker's commit is the only change on its
branch, and the hourly reset (see `commit-tracking-update.sh`'s skip rule) has nothing to
wipe. The tracker doesn't re-push an unchanged update, so the PR's red **Build changed
elements** stays red. **Re-running that job doesn't help**: `build-changed.yml` checks out
`github.sha`, the merge commit from the original event, so a re-run builds against the old
main again. Click "Update branch" instead (`update_pull_request_branch`). That merge commit
is unsigned, but the next hourly run sees a tip that isn't its own and recommits the update
onto the new main, signed, with the cooldown trailers carried over. umbriel 2952bbcb (#1450, 2026-10-31) needed `libeis-1.0`;
`freedesktop-sdk.bst:components/libei.bst` went to main first.

### The track job's PR title/version comes from parsing the git-describe `ref:`

`git_repo` refs are git-describe strings — `v5.0.0-beta.6-0-g<sha40>` — and the `track`
job derives both the PR title (`… v5.0.0-beta.6 -> v5.0.0-beta.7`) and the **Version** row
of the body by string-slicing that ref. There is no separate version field to read, so the
parse has to be anchored on the describe suffix, not on what a version "looks like":

```bash
# strips "-<offset>-g<sha>"; empty for plain-SHA refs so the row is omitted
printf '%s\n' "$REF" | grep -oP '^.+(?=-\d+-g[0-9a-f]{7,40}$)' | grep -P '\d'
```

A "digits, dots and dashes" pattern (`^v?\d+[\d\.\-]+`) looks equivalent and is not — it
stops at the first letter, so every pre-release tag collapses to its base version
(`v5.0.0-beta.6` → `v5.0.0`, giving useless `v5.0.0 -> v5.0.0` titles), and it keeps the
describe offset on stable tags (`v1.15.2-0`). Both symptoms shipped in real PRs
(starlit-os/krytis#401).

Three constraints on any change here:

- **Plain-SHA refs must yield an empty version.** Branch-tracked elements with no reachable
  tag (`desktop/stb.bst`, `track: refs/heads/master`) get a bare 40-char SHA as their ref;
  matching them would print a SHA in the Version row and in the PR title.
- **Diff-marker greps must bracket the marker** (`grep '^[+].*ref:'`, not `'^+.*ref:'`).
  A bare `+` after `^` is a literal plus only in GNU BRE; uutils-style greps read it as a
  quantifier on `^` and match *every* diff line, so `NEW_REF` silently picks up the old ref
  too. GitHub runners ship GNU grep, so this only bites when reproducing the step locally.
- **A version that did not change must not be printed.** The parse can succeed and still be
  wrong: a branch-tracked element whose nearest *annotated* tag is stale describes to that
  tag forever. `desktop/oo7.bst` hit this while it tracked `refs/heads/main` (until
  2026-11-10). Every ref read `v0.6.0-alpha-<n>-g<sha>`, because upstream's `0.7.0.alpha` is a
  **lightweight** tag and `git describe` ignores those unless asked. Both sides of a bump then
  yielded the same string, so the body rendered `` `v0.6.0-alpha` → `v0.6.0-alpha` `` on every
  oo7 PR — a row asserting no change, on a PR that exists only because something changed,
  naming a version upstream is long past. The title had guarded on `OLD_VER != NEW_VER` since
  #401; the **Version** row did not. Both guard on it now, so the row appears only when it
  says something, and `Commits`/`Compare` carry the real delta either way. Tracking a tag
  glob avoids the problem entirely: the plugin names the ref after the matched tag, even a
  lightweight one, so oo7 now reads `0.7.1-0-g4251a43…`.

### Verify a track: glob only matches the intended release channel

A `track:` glob that's too loose, or that names a branch instead of a tag pattern, silently
drifts an element onto untagged/edge commits — `bst source track` succeeds either way, so
nothing flags the mistake at build time. zirconium-hawaii hit this on `linux-ogc.bst`:
`track: "ogc-*"` also matched pre-release tags from the same project, and a second source
in the same element used `track: "main"` (a branch) when it meant to follow tags. Both
were corrected to `track: "v*-ogc*"`, which matches only the intended stable-release tag
shape. When adding or reviewing a `track:` glob, check it against the upstream's actual tag
list (`git ls-remote --tags <url>`) rather than assuming the glob is selective enough, and
never point `track:` at a branch name when tag-pinned stability is the goal.

### Commit-pinned archive checksums can drift even though the commit is immutable — verify via `git clone`, don't blind-repin

A `kind: tar`/`kind: remote` source pinned to a git-forge-generated `/archive/<sha>.tar.gz`
URL (GitHub, Gitea, Codeberg) can start failing its `ref:` sha256 check even when the URL's
commit SHA has never changed and the upstream repo hasn't force-pushed anything. The forge
regenerates that tarball on every request rather than serving an immutable blob, and can
change the resulting bytes (gzip compression level/metadata, archive format version) across
a server upgrade — the commit's actual tree contents are unaffected. Hit on `falcond.bst`'s
`translate-c` zig-dep and `game-devices-udev.bst`'s source, both pinned to Codeberg commit
archives, both failing with a `ref:` mismatch against a checksum that had built cleanly for
months.

**Don't just re-run `sha256sum` on the new download and re-pin it — that only proves the
download is reproducible right now, not that its contents match what the commit SHA is
supposed to contain** (a compromised or mis-configured forge could serve different content
for the same nominal ref). Verify independently instead: clone the repo, checkout the exact
pinned commit SHA, extract the downloaded tarball, and diff the trees:

```bash
git clone <repo-url> check && cd check && git checkout <pinned-sha>
mkdir ../extracted && tar xzf <downloaded>.tar.gz -C ../extracted --strip-components=1
diff -rq . ../extracted --exclude=.git
```

Empty diff confirms it's pure archive-regeneration drift (safe to re-pin `ref:` to the new
sha256) rather than a supply-chain integrity problem (stop and investigate/escalate if the
trees don't match). This is a repin-only fix — no `track:`/update-path change needed, since
the commit SHA in the URL is unchanged.

### tar → git_repo switch when releases appear

A `kind: tar` element pinned to a commit SHA (because the upstream had no release
tags) should be switched to `kind: git_repo` with `track: v*` once the upstream
starts tagging releases. This moves the element from option B (mise task + CI job)
to option A (matrix entry only) and closes the silent-drift gap — `bst source track`
becomes a no-op on `tar`, so tarball-pinned elements without a mise task drift until
someone manually bumps them. The noctalia and noctalia-greeter elements were 99 and 5
commits behind respectively when this was discovered.

The switch is mechanical: replace the `tar` source with a `git_repo` source using
`url: github:<org>/<repo>.git`, `track: v*`, and a git-describe `ref:` (e.g.
`v1.0.0-0-g<sha>`). Add a matrix entry to the `track` job. Delete any stale mise
task if one existed. Drop the "no release tags exist" / "archive regenerates on
every push" comments — they're no longer true.

The same switch applies to a `git_repo` on a branch (`track: refs/heads/main`), as #1980 did
for umbriel, its portal and luciole: change `track:` to `v*`, add the pre-release
`exclude:` list and write the `<tag>-0-g<sha>` ref. Moving from `main` to the first tag is
usually a step *forward*; check with `gh api repos/<org>/<repo>/compare/<tag>...<pin>`
(status `behind` means the tag contains the pin). It can still carry behaviour changes that
the config gates don't parse (`desktop.md` § A bare number became a workspace name).

**The source stanza is mechanical; the dependency surface is not.** A re-pin that
jumps many commits (noctalia: 99) can change what the upstream build requires.
Before building, diff the upstream build file between old and new refs:

```shell
gh api repos/<org>/<repo>/contents/meson.build?ref=<old-sha> --jq .content | base64 -d > old.build
gh api repos/<org>/<repo>/contents/meson.build?ref=<new-sha> --jq .content | base64 -d > new.build
PAT="dependency\('[^']+'|has_header\('[^']+'|find_library\('[^']+'"
diff <(grep -oP "$PAT" old.build | sort -u) <(grep -oP "$PAT" new.build | sort -u)
```

Two failure shapes, only the first of which the textual diff catches:
- **New `dependency()` calls** — e.g. noctalia v5.0.0-beta2 added `nlohmann_json`
  and `has_header('stb/...')` checks.
- **Un-vendoring** — the call already existed at the old ref but was gated behind a
  `system_*` option with a vendored `third_party/` fallback; the new ref makes it
  unconditional. noctalia did this to `md4c` and `tomlplusplus`. Grep the old build
  file for the "new" dep name before concluding it's new — if it's there under an
  `if get_option(...)` branch, the upstream un-vendored it.

Also expect meson to report missing deps **one at a time** (it stops at the first
failure) — resolve the full list from the diff up front instead of iterating builds.

To check whether a junction already ships a component, probe directly (a miss names
the junction, a hit echoes the element):

```shell
bst show --format '%{name}' freedesktop-sdk.bst:components/<name>.bst
```

fdsdk ships `components/nlohmann-json.bst` and `components/tomlplusplus.bst`;
neither junction ships md4c or stb (in-repo `desktop/md4c.bst`, `desktop/stb.bst`).

**Finding a component does not tell you `build-depends` vs `depends`.** Don't infer
that from whether the upstream project is "usually" header-only — check what the
*junction's element* actually built:

```shell
bst artifact list-contents freedesktop-sdk.bst:components/<name>.bst | grep '\.so'
```

toml++ is header-only by upstream design, but fdsdk's `tomlplusplus.bst` builds it
as `libtomlplusplus.so.3` anyway. Classifying it as `build-depends` (like the
genuinely header-only `nlohmann-json`) builds and links fine — the `.so` is in the
sandbox at link time — and only breaks at runtime, once the image is composed:
`error while loading shared libraries: lib<name>.so.N`, because `build-depends`
never enters the final image's runtime closure. Verifying against the standalone
element's own artifact checkout will not catch this either — it has no `depends`
closure staged, so every runtime dependency looks "not found" whether or not the
graph is actually correct. The only check that reflects reality is `ldd` against
the composed `oci/krytis/filesystem.bst` checkout.

### track-mise pattern for tarball-pinned elements

The `track-mise` job in `track-bst-sources.yml` is the reference. Key steps:

1. Read the current version from the element file.
2. Run `mise run <name>-update` — the task fetches the latest release, downloads tarballs, computes SHA256, and rewrites the element in place.
3. Check `git diff` — skip the PR if nothing changed.
4. Read the new version.
5. Create or update the `auto/track-<name>` PR using `gh pr create`/`gh pr edit`.

The mise task itself must be idempotent — running it when already up to date must print "Already up to date" and exit 0 without modifying any files.

### Wiring the CI job

Add the element name to `workflow_dispatch.inputs.group.options` and add a new job alongside the existing `track-mise` / `track-linux-cachyos` jobs. Use `if: github.event.inputs.group == 'all' || github.event.inputs.group == '<name>' || github.event_name == 'schedule'` so it runs on the daily schedule and can be triggered manually.

### Verifying the CI job before merge

After adding the mise task and CI job on a feature branch, trigger the workflow on that branch to confirm the update-detection steps behave correctly before the PR merges:

```shell
gh workflow run track-bst-sources.yml --ref <branch> --field group=<name>
gh run watch <run-id> --exit-status
```

**This does not exercise the "Apply tracking cooldown" or "Create or update PR" steps.** Their `if:` guard is `steps.changes.outputs.has_changes == 'true' && github.ref == 'refs/heads/main'` — deliberately, so a feature-branch dispatch can never open a stray PR or push a stray commit. Dispatching on `--ref <branch>` will only prove the task is idempotent and that `has_changes` resolves correctly; the job shows those steps `skipped`, not failed. To verify the commit/PR mechanism itself, either run the three scripts directly against a real `auto/track-<name>` branch, `scripts/tracking-cooldown.sh` first, then `scripts/commit-tracking-update.sh` (which refuses to run without the cooldown decision) and `scripts/tracking-pr.sh` (safe — it's exactly what the scheduled job would do), or wait for the first real scheduled/merged run.

The job should either create/update a PR (if a new release exists) or print "Already up to date" and exit 0. Offer this verification step to the user when opening a PR that adds a new tracking task.

**ghostty-specific:** `ghostty-org/ghostty` does not publish GitHub releases — `releases/latest` returns 404. Use `repos/ghostty-org/ghostty/tags` (paginated) and filter for semver tags in Python rather than jq, which avoids jq version incompatibilities in the CI runner.

### Signed commits via `scripts/commit-tracking-update.sh`

Every "Create or update PR" step commits via `createCommitOnBranch` (GraphQL) through this shared script, not `git commit && git push` — `github-actions[bot]` has no settings page, so there is no way to attach a signing key to it, and GitHub auto-signs commits it creates itself via the API regardless of caller credential. See #154, #699.

Non-obvious things found building and running it:

- **`gh api graphql -f`/`-F` cannot pass JSON-typed (array/object) GraphQL variables.** Both flags always coerce to a string (or, for `-F`, a small set of scalar literals) — there is no way to hand `[FileAddition!]!` a real JSON array through them. Build the whole request body (`{query, variables: {...}}`) as JSON with `jq -n` and pipe it to `gh api graphql --input -` instead.
- **File contents reach `jq` through files (`--rawfile`, `--slurpfile`), never argv (`--arg`, `--argjson`).** Linux caps each single argument at 128 KiB (`MAX_ARG_STRLEN`, 32 pages), separately from the 4 MiB `ARG_MAX` total, and exceeding it fails `execve` with `Argument list too long` / exit 126 before `jq` runs. `elements/desktop/scx-scheds.bst` is 111 KB and its base64 is 148 KB; the v1.1.4 bump failed every scheduled run from 2026-10-15 21:23Z until this was fixed. Each addition is written as one NDJSON line and `--slurpfile` reads the file back as the array.
- **Never let the tracked branch point at its base, even for a moment: GitHub auto-closes the PR, and reopening it is a race.** The script used to reset the branch to `main` and then commit onto it. Between those two API calls the branch was 0 commits ahead, and GitHub closed the open PR (PR #705, closed and force-pushed in the same timeline event by the API caller). The old `git commit && git push --force-with-lease` flow never hit this, because the reset and the commit went out in one push.

  Reopening it afterwards is a race the script can lose two ways, and #1168 lost both, stranding a zen-browser bump from 2026-10-10 to 10-11.
  - **The close lands late.** The bot closed #1168 at 09:31:29Z, the same second the commit landed, yet the script's `gh pr list --state all` straight after still saw it open, so it never tried to reopen it.
  - **The reopen comes too late.** Once GitHub has registered the force-push on a closed PR, it refuses with `state cannot be changed. The auto/track-zen-browser branch was force-pushed or recreated` (workflow.md has the same rule for a human re-sign, #1101 → #1102). Every later run hit that, and the failed reopen ended the job under `set -e` before the caller's "open a PR if none is open" branch ran.

  A reopen fired within seconds can still win. A control run of the old script against a throwaway draft PR (#1186, 2026-10-11) logged `closed` at 11:23:49Z, `head_ref_force_pushed` at :50 and `reopened` at :52. That is why the bug was intermittent.

  The script now creates the commit on a scratch branch (`tracking-scratch/<run_id>-<attempt>/<branch>`, made from `main`), moves the tracked branch onto it with one forced ref update, and deletes the scratch branch on exit. The PR's head goes straight from the old update commit to the new one and is never 0 ahead, so nothing closes it and there is no reopen step. A PR a person closed stays closed, and the caller opens a fresh one. The scratch branch sits outside `auto/`. Ruleset "Main" targets only `~DEFAULT_BRANCH`, and the only `push:`-triggered workflow (`checks.yml`) is filtered to `main`, so creating the scratch branch triggers nothing.
- **Read a single ref with `git/ref/heads/<name>` (singular), not `git/refs/heads/<name>`.** The plural form is the namespace listing. GitHub documents that when `<name>` doesn't exist but other refs start with it, the call returns those refs as an array, so an existence check built on it can pass for a branch that isn't there. The failure actually observed is a different one, hit while building the cooldown: on a `404`, `gh api … --jq` still prints the error body to stdout. `X=$(gh api … || true)` therefore set `X` to `{"message":"Not Found",…}`, and the script tried to fetch that as a commit. Take the value only from a successful call: `X=$(gh api …) || X=""`. Writes still use the plural form (`PATCH git/refs/heads/<name>`, `POST git/refs`).

### Tracking cooldown: ready at 12h, auto-merge at 24h

Renovate holds every update for 24h after its release (`minimumReleaseAge`, see [`renovate.md`](renovate.md)) and then automerges it. The tracking jobs keep each PR a draft for 12h and let it merge itself from 24h. Both clocks start at the first run that saw that exact content, so a PR never carries content that hasn't itself been visible for 12h to a human merge, or for 24h to an automatic one (#1271). Until 2026-12-05 the draft window was 24h and nothing merged by itself.

**Why first sighting, not the release date.** A uniform clock is the only one available for every source: `bst source track` on a `git_repo`, GitHub releases, PyPI, GitLab tags, the zig index, CachyOS packages, container digests and Microsoft's dbx file. Upstream dates would need a lookup per source, and some sources don't have one that can be trusted: a lightweight tag only carries its commit's date, which can be months older than the tag.

**Mechanism.** Every job runs three scripts in order. `BRANCH` is set once per job in its job-level `env:`, so the steps can't disagree on it:

1. **`scripts/tracking-cooldown.sh "$BRANCH" <paths>`**, in the "Apply tracking cooldown" step, right after the update step. If the open PR is past `Merge-At`, it first tries to merge it (§ Auto-merge below). Otherwise it decides what the branch carries and writes the trailers to `$RUNNER_TEMP/tracking-cooldown/<branch, / → _>.env`. After a merge, that file says `TRACKING_MERGED=1` instead, and the next two scripts exit 0 without touching anything.
2. **`scripts/commit-tracking-update.sh`** commits with those trailers. It refuses to run if the file is missing, or if the file was written for different paths than the ones it was given.
3. **`scripts/tracking-pr.sh`** reads the trailers from the branch head and sets draft or ready.

The only state is the newest PR for the branch and its head commit's trailers, because the branch is recreated on every run:

```
Tracking-First-Seen: 2026-10-11T12:49:16Z
Tracking-Ready-At: 2026-10-12T00:49:16Z
Tracking-Merge-At: 2026-10-12T12:49:16Z   # First-Seen itself when exempt
Tracking-Next-Fingerprint: 3f2a…          # only while a newer update is held back
Tracking-Next-First-Seen: 2026-10-11T20:13:02Z
Tracking-Next-Ready-At: 2026-10-12T08:13:02Z
```

The cooldown script compares the newest candidate C (the working tree after the update step) with H, the update carried by the branch's open PR:

| Situation | Branch carries | First-Seen |
| --- | --- | --- |
| No PR, closed PR, or the `gh pr list` lookup failed | C | now |
| Newest PR merged | C | the merged head's `Next-First-Seen` if its `Next-Fingerprint` matches C, else now |
| The open PR already carries C | C | H's |
| C was recorded as Next ≥12h ago (it has cooled itself) | C | C's `Next-First-Seen` |
| C is newer and hasn't cooled | **H**, replayed onto current `main`, with C recorded as `Next-*` | H's |
| H no longer replays (merge conflict, or `main` already has it) | C | C's `Next-First-Seen` if recorded, else now |
| Every changed file is a first-party `.bst` | C, never held | exempt |

- **The hold has to happen before anything reads the new version.** Each job builds its title and body from the working tree: a "Read new version" step, or `git diff` in the `track` matrix. Restoring H after that would describe C on a PR that carries H.
- **The fingerprint is over content, not the diff.** It is the sha256 of a `<blob id> <path>` line for each changed file. A diff-based fingerprint (the pre-#1270 `Tracking-Fingerprint`) changes when the held PR merges, because its `-` lines become H's lines. Then the recorded Next would never match again and would lose its first sighting. The price is that a `main` edit to *other* lines of the same element also changes the fingerprint and restarts Next's clock. That errs toward more cooling.
- **H is replayed as a 3-way merge, not with `git apply`.** The script runs `git merge-tree --write-tree --merge-base=<head>^ HEAD <head>` (git ≥ 2.40), then `git restore --source=<tree> --worktree -- <paths>`. A plain `git apply` of the held diff refused any `main` edit within its 3 context lines. In the test harness, a comment edited two lines above `url:` released the hold. The merge fails only when `main` changed the update's own lines, for example a version bumped by hand. If H replays onto a `main` that changed other lines and comes out identical to C, no Next is recorded.
- **Why not one clock per PR.** #1270 restarted nothing when a newer release superseded the pending one, so the clock belonged to the PR. A release published minutes before `Ready-At` could then merge almost uncooled. The clock before that restarted on every change, so fast movers never left draft. umbriel #1203 opened 2026-10-12 and was reset to `First-Seen: 2026-10-14T17:06:01Z`. mise #1228 reset when 2026.10.10 replaced 2026.10.9.
- **How fast movers behave.** umbriel and mise reach ready and merge unattended. The first update is held, cools in 12h, and the PR goes ready. A newer release every few hours keeps restarting Next's clock, so the held update merges itself at 24h, unless someone merges it sooner or upstream pauses for 12h and the newer one replaces it first. After the merge, the next run proposes the newest candidate. If that candidate was the recorded Next, it keeps its first sighting and can be ready at once. The lag is at most one cooling cycle per merge.
- **`scripts/tracking-pr.sh <branch> <title> <body-file>`** replaces the 24 copies of the "create or edit the PR" block:
  - Before `Ready-At`, it opens the PR as a draft, or converts an existing one back to draft, with a "Cooling until …" note at the top of the body.
  - From `Ready-At` on, it marks the PR ready for review.
  - With `Next-*` trailers present, the note also says when the held-back update was first seen and when it cools.
  - A head commit with no trailers fails closed and counts as cooling.
- **Effective delay is about 12–13h to ready, plus GitHub's scheduler delay.** The schedule runs hourly (`13 * * * *`). The first run after `Ready-At` marks the PR ready, and a new release is first seen within about an hour of publication. On the schedules this replaced the gaps were 12h (`13 0,12 * * *`: 24–36h) and 24h (a daily run: 48h waits were common). Scheduled runs start late under load. On 2026-10-15 the 12:13 slot started at 16:53. A workflow-level `concurrency: group: track-bst-sources` (not cancelled) therefore keeps queued hourly runs from overlapping, since two runs would both rewrite the same branches and trailers. GitHub keeps one pending run per group and drops older pending ones. That only loses a pass the next hour repeats. Manual `workflow_dispatch` runs re-evaluate too, and they queue the same way.
- **Auto-merge.** `scripts/tracking-merge.sh <pr> <head-sha>` merges a PR once its head is past `Tracking-Merge-At` and CI is green. Added 2026-12-05 on the owner's request. That request is the Merge Gate sign-off, the same standing approval Renovate's automerge has. entrapta reviewed the design before it was implemented.
  - **It runs in `tracking-cooldown.sh`, before the hold/replace decision.** A newer candidate first seen within 12h of the held one cools before the held one's `Merge-At`. If replacement came first, a fast mover that kept doing that would never merge anything. Merging first gives the due update its chance. The successor is proposed on the next run, and it keeps its own first sighting through the merged head's `Next-*` trailers.
  - **It runs before this run edits the PR.** Every body edit is an `edited` event, which re-runs `checks.yml` and `ci-passed.yml` on the same head. `--match-head-commit` can't see that. A merge decided after an edit made in the same run could pass on checks that are about to restart. The merge reads checks that were settled by the previous run's edits, if there were any.
  - **The gate.** `CI passed` must be `pass`. A skipped rollup is not enough (Codacy, #1904). Every other check must be `pass` or `skipping`. `CI passed` (`scripts/ci-rollup.sh`) waits for every pull_request workflow on the head, `Build changed elements` included. Its build job is skipped only when the planner found no targets, and a failed plan or build fails the rollup. The wider filter adds the checks that aren't workflows here, CodeQL and Codacy. `Proof` is legitimately `skipping` on tracking PRs (#1899). The ruleset itself still requires only `Static gates` and `Diff vulnerabilities vs base`, so this gate is stricter than what a human merge needs.
  - **A refused or blocked merge doesn't fail the job.** Blockers go to the job log. A refusal is a `::warning::` (stale head, conflict, ruleset). The hold/replace decision then runs as if nothing merged, so a red held update can't block a cooled successor forever. The next hourly run retries.
  - **The PR note carries no transient state.** It shows only `Ready-At`, `Merge-At` and the opt-out, so a blocked merge never edits the PR It has one merge sentence, chosen once, so an opted-out head, or one without `Merge-At`, never also claims that it merges itself.
  - **Opted out with `TRACKING_AUTOMERGE: "false"`** in the job-level `env:`: `track-linux-cachyos` (kernel bumps need a boot test), `track-core-junctions` (a junction bump can break downstream elements) `track-microsoft-dbx` (needs `seal-uki` + `enroll-test`) and. Their PRs still go ready at 12h, and the note says they need a manual merge.
  - **Exempt first-party updates** get `Merge-At` = First-Seen, so they merge on the first run after CI passes.
  - **A head without `Merge-At`** (committed before 2026-12-05) never merges itself until a tracking run recommits it.
  - **The merge uses the tracking App token** that the cooldown step already holds. GitHub signs the merge commit it creates, which satisfies `required_signatures`.
  - **Verified on 2026-12-05.** `mise run tracking-scripts-test` covers the gate and the ordering: CI pending, missing or red, the opt-out, no `Merge-At`, a due update with a cooled Next on the same run, a refused merge, `Proof` skipped and an exempt update. The live smoke was [run 47449141121](https://github.com/starlit-os/krytis/actions/runs/47449141121), a throwaway workflow using the tracking App token with 300s/600s windows. #1903 changed a comment in `core/gum.bst`. It opened as a draft, went ready at 300s, and at the first pass after 600s merged as `035636cf` (`verification.verified: true`). Its real `Build changed elements` run had passed by then, so the pending-CI block was covered only by the harness. #1902 moved its head after the gate read it, and `gh pr merge --match-head-commit <old>` was refused with "Head branch was modified".
- **An unchanged run pushes nothing and edits nothing.** That is what makes hourly affordable. Until 2026-10-15, every run recommitted each pending branch onto the current `origin/main`. Each recommit was a `synchronize` that re-ran `build-changed.yml` (on the single VPS runner), `checks.yml` and `vuln-diff.yml`. With 5 open tracking PRs, hourly would have meant 120 of each a day. *Source of the idea: dakota `a3a32d8`, `track_bundle.py:bundle_changed()`, mined 2026-10-14: "the branch merely sitting on an older base does not count as a change".*
  - **`commit-tracking-update.sh` skips the push** when the published branch's head already changes exactly the same files, with the same content, and has the same message: headline plus cooldown trailers. It re-fetches `refs/heads/$BRANCH` first. Comparing files alone would be wrong. A held run restores the PR's own content but may just have recorded a new `Tracking-Next-*`, and skipping that push would lose Next's first sighting.
  - **Trailers must be stable for the skip to happen.** `tracking-cooldown.sh` therefore checks first-party exemption only *after* the "PR already carries this update" carry-over. Checked first, as #1271 shipped it, an exempt update wrote `First-Seen: now` on every run and was re-pushed every hour.
  - **`tracking-pr.sh` edits the PR only when its title or body changed.** The comparison ignores the run id in the body's "Generated by …/actions/runs/<id>" link, which differs on every run. Every `gh pr edit` is an `edited` event, and `checks.yml` runs on `edited`. The link therefore points at the run that last changed the PR.
  - **The cost.** An open PR is no longer re-tested against every newer `main`. A break caused by `main` moving shows up only when the update itself changes, when someone re-runs the checks, or at merge.
  - **Bundling is not adopted.** The rest of `a3a32d8` bundles all tracking updates into one PR. dakota does that because each of its PRs triggers hours of serialized image builds. Krytis PR builds are changed-element only (`build-changed.yml`), so that cost doesn't exist here. A bundle would also have to cool as one unit: with updates held until they cool, every member's newer release would wait for the whole bundle to merge.
- **Nothing closes a tracking PR whose update stops applying. Close it by hand, after the change that stopped it lands.** The table above covers only runs that have a candidate. When `bst source track` produces no diff, the "Check for changes" step sets `has_changes=false`. Both "Apply tracking cooldown" and "Create or update PR" are gated on `has_changes == 'true'`, so the open `auto/track-<name>` PR stays open with nothing left to update it. A PR that changes an element's `track:` so it resolves to the ref already pinned does exactly this. #1600 switched `desktop/oo7.bst` from `refs/heads/main` to release tags. That left #1580, a pending bump along `main`, open with no way to close itself.
  - **Timing.** Close the PR only after the replacing PR has merged. Before that, `main` still tracks the old way, so the next hourly run reopens a branch for it. The table's "closed PR" row then gives it `First-Seen: now` and a fresh 12h draft.
  - **Don't merge it instead.** It changes the same `ref:` line, so whichever lands second conflicts.
  - `gh pr close <n> --delete-branch --comment "Superseded by #<m>: …"`. #1580 was closed this way on 2026-11-11, after #1600 merged. #1980 did the same for umbriel and luciole (#1975, #1971).
- **First-party sources are exempt.** The guard is against a hijacked third-party release. A changed file skips the cooldown only when it is a `.bst` whose first `url:` is under `kitten-lily/` or `starlit-os/` (today `desktop/noctalia.bst` and `desktop/presence-bridge.bst`). Every other changed file cools, including non-element files and noctalia-dev's `umbriel`/`noctalia-greeter`. An exempt candidate is never held back. The commit carries `Tracking-Cooldown: exempt (first-party source)`.
- **Testing it:** `TRACKING_COOLDOWN_SECONDS` overrides the 43200s draft window, and `TRACKING_MERGE_AFTER_SECONDS` the 86400s merge window. The live smokes below ran with the 86400s draft window of the time.
  - **Live smoke.** On 2026-10-15, throwaway draft PR #1285 (branch `smoke/1271-cooldown`, outside `auto/`) changed only `README.md`, with a 90s window. It ran the three scripts against the real API and passed four checks:
    1. A new update opened a draft.
    2. A newer candidate left the commit, title and `First-Seen` on the first one and recorded `Next-*`.
    3. After `Ready-At` the PR went ready while the newer one was still held.
    4. Once the newer one had 90s of its own, it replaced the first, still ready, and `Next-*` was dropped.
  - **`mise run tracking-scripts-test`** (Static gates, since 2026-12-05) is the offline harness. Each case uses a bare repo as `origin`, a work clone, and a stub `gh` first on `PATH` that answers from files in the case dir. It checks the trailers each run records, whether and against which head a merge happens, the PR note, and that nothing writes after a merge. Add a case there when changing these scripts. It includes the cases first run by hand on 2026-10-15: merge carry-over of Next, a conflicting `main` edit releasing the hold, a closed PR, a failed lookup and a first-party element.
  - **No-op skip smoke.** On 2026-10-15, throwaway PRs #1288 (`README.md`) and #1289 (a comment in `desktop/presence-bridge.bst`, first-party) checked the three scripts against the real API. For each run, the PR's `headRefOid` and `updatedAt` were compared before and after. Every rerun with nothing new pushed nothing and left the PR untouched, both while holding (with `Next-*` recorded) and for the exempt element. Runs that changed something did act: a newer candidate pushed once to record `Next-*`, crossing `Ready-At` edited the note and marked the PR ready without a push, and a newer update that had cooled replaced the held one. Comparing against the message GitHub stores for an API-created commit (`headline\n\nbody`) matched exactly.

### Tracking one directory of a monorepo: `subdir:`

An element that ships one directory of a busy monorepo gets a track PR for every commit to
the rest of it. `desktop/noctalia-plugin-mx-control.bst` installs only community-plugins'
`mx-control/`, but any plugin's commit, and every catalog-bot commit after it, moved the
`ref:`. Most of its track PRs changed nothing that ships.

Give the `track` matrix entry `subdir: <dir>`. After `bst source track`, the job's "Check
for changes" step runs `scripts/tracking-subdir-changed.sh <url> <old> <new> <dir>`. It
fetches both commits' trees without blobs and compares the directory's tree id, so it
needs no API token and costs one shallow fetch. Unchanged (exit 1) skips the PR. Exit 2
means the answer is unknown (fetch failed, commit gone, directory in neither commit), and
the job opens the PR anyway, so a failed lookup never hides an update. The check needs a
single 40-hex `ref:` on each side; an element with several refs, or none, skips it and
behaves as before.

A skipped bump leaves `main` on the old ref. The next change to the directory then jumps
straight to the newest commit, which is what the element ships. An already-open track PR
is left alone. `mise run tracking-scripts-test` covers the script with a local upstream.

### A green track job does not prove patches apply

*Source: dakota `71b9fb7` (dakota PR #1740). It re-landed dakota `196e0ab` after dakota
`3cb22d8` reverted it. Mined 2026-10-14.*

`bst source track` only re-resolves each source's ref. It never runs the `kind: patch`
sources that follow a `git_repo`. Neither does `bst source fetch`: patches apply only when
the element's sources are **staged**. So the track job goes green and opens a PR for a ref
the patches may no longer apply to.

dakota merged exactly that for its OGC kernel (`196e0ab`) and reverted it about 25 minutes
later (`3cb22d8`), because the downstream patches failed to apply. It first re-landed with
`bst source fetch --deps none <element>` after tracking, as the check. That turned out to
prove nothing. dakota `9efab9b` and `10a190c` (mined 2026-11-15) replaced it with
`bst source checkout --deps none --directory <scratch> <element>` inside the same rollback
guard, and the comment says why: "Tracking a git ref does not apply subsequent patch
sources, and neither does fetching: only staging runs them." This section used to repeat
the fetch claim. Use `source checkout`, which stages, as the check.

**Krytis exposure** (re-run 2026-11-15; `grep -rlE 'kind: (patch|patch_queue)$' elements`
against the `track` matrix in `.github/workflows/track-bst-sources.yml`). Six tracked
elements carry `kind: patch` sources. Since the 2026-10-21 run, `desktop/oo7.bst` dropped
its patches and `desktop/seance.bst` joined the list (seance left the image in #1868). `overrides/vim.bst` left it in #2236:

- `core/efitools.bst`: two patches and `track: master`, so every upstream commit is a
  candidate.
- `desktop/noctalia-plugin-mx-control.bst`: four patches and `track: refs/heads/main` on
  community-plugins, where every catalog-bot commit moves the ref. The most exposed,
  though a bump now opens a PR only when `mx-control/` itself changed (§ Tracking one
  directory of a monorepo: `subdir:`).
- `desktop/ananicy-cpp.bst`
- `desktop/noctalia.bst`
- `desktop/seance.bst` (removed in #1868)

The same holds for patched elements that a task updates instead of `bst source track`:
`desktop/greetd.bst` (`tarball-update`) and `desktop/ghostty.bst` (`ghostty-update`).
`docs/design/carried-patches.md` is the inventory.

**The effective gate is `build-changed.yml`.** It builds the changed element on the
tracking PR, so a patch that no longer applies turns that check red. It is not a required
check (its header says so), though, and nothing on the PR says the red check is a patch
failure rather than a build break.

**Read the `patch` output in the failed build or checkout before rebasing anything.** `Reversed (or
previously applied) patch detected!  Assume -R? [n]` followed by `Skipping patch` means
upstream already has those hunks: the carry was upstreamed, and the fix is to delete the
patch, not refresh it. Confirm by diffing the upstream commit against the patch, then
follow `docs/design/carried-patches.md` (row out, § Historical carries in). #1360 is the
worked example: noctalia-dev/community-plugins#1073 merged, and the track bump's build
failed this way on `stop-serve-by-interpreter-path.patch`. A real conflict shows `Hunk #N
FAILED` instead.

**A patch that applies at an offset still leaves junk.** When upstream adds lines above a
hunk, `patch` reports `Hunk #1 succeeded at 318 (offset 2 lines)` and, by default, keeps
the pre-patch file as `<file>.orig` in the staged source. An install step that copies a
directory (`cp -r mx-control …`) then ships it: bumping past `b6879c1a` put `shared.luau.orig` and
`tests/shared_test.lua.orig` into `/usr/share/noctalia/plugins/mx-control/`. The build stays
green, so check `bst artifact checkout` for `*.orig`. Fix it by regenerating the patch
against the new ref (apply it there, `git diff`, keep the comment header), not by deleting
the file in the install step.

**Fix a failing track PR in its own PR, never on the `auto/` branch.** Every run that pushes
(a new candidate during the cooldown, or the newer one cooling) rebuilds the branch from
`main`, through `scripts/commit-tracking-update.sh`, with only the element path, so a commit
pushed on top is gone within the hour (the job runs at `:13`). It is worse before that: a
hand commit becomes the PR head, and `scripts/tracking-cooldown.sh` reads the held update
from `HEAD^..HEAD`. That diff has your fix but not the ref bump, and it has no
`Tracking-First-Seen` trailer. The run replays it onto `main` as the old ref minus the
dropped patch, which builds green and ships without the fix. Open a branch outside `auto/`
from `main` with the bump plus the fix, leave the bot's PR on its own commit, and close it
once the fix merges. The fix PR skips the cooldown, so don't merge it before the bot PR's
`Ready-At`. #1360 was fixed this way.

**Optional cheap pre-check (not implemented in krytis).** After the track step, run
`bst source checkout --deps none --directory <scratch> <element>` for elements that carry
`kind: patch`. If it fails, fail the job or skip the PR. Don't use `bst source fetch` for
this: it never applies the patches.

### GitHub App token for opening tracking PRs

Every job mints a token via `actions/create-github-app-token` (the `krytis-tracking-bot` App, installed only on this repo, `contents: write` + `pull-requests: write`) and uses it for the "Create or update PR" step's `GH_TOKEN` — not `secrets.GITHUB_TOKEN`. Reason: a `pull_request` event opened by a workflow authenticated as `GITHUB_TOKEN` always lands with `Checks` in `action_required`, needing a human Approve click before anything runs, regardless of PR content (#656). A GitHub App installation token doesn't get this treatment.

Only the PR-opening step uses the App token. Every other `secrets.GITHUB_TOKEN` use in this workflow (release-data lookups in `mise run <name>-update` and similar) is untouched — those don't open PRs and don't need it.

Client ID and private key: `vars.TRACKING_APP_CLIENT_ID` (a repo variable) and `TRACKING_APP_PRIVATE_KEY`, a secret in environment `tracking`, which only `main` may use (#2168, `docs/skills/ci-runner.md` § Repository-scoped means readable from any branch). Every job that mints a token declares `environment: {name: tracking, deployment: false}`. Rotating the key: generate a new one on the App's settings page, `gh secret set TRACKING_APP_PRIVATE_KEY --env tracking --repo starlit-os/krytis < new-key.pem`, then revoke the old key from the App settings page — installation tokens are minted fresh per run, so there's no in-flight token to invalidate.

`actions/create-github-app-token` deprecated its `app-id` input in v3.1.0 in favor of `client-id` (every job logged `##[warning]Input 'app-id' has been deprecated` until this was caught and fixed). The two values are different credentials, not a rename: `app-id` is the numeric App ID (e.g. `4895119`), `client-id` is the App's OAuth-style client ID (`Iv23…`-prefixed) from the same settings page. `client-id` is public — visible to anyone who can see the App's settings — so it's a repo **variable** (`vars.TRACKING_APP_CLIENT_ID`), not a secret; `private-key` is unaffected and stays a secret. Found the App's `client_id` without touching its settings page at all: `gh api /orgs/starlit-os/installations --jq '.installations[] | {app_slug, app_id, client_id}'` lists every App installed on the org, including `krytis-tracking-bot`'s — no admin UI click-through needed, and it works for any App already installed, not just ones you administer.

**`Not Found` from `create-github-app-token` means the App isn't installed on the repo.** The action fails on `GET /repos/<owner>/<repo>/installation` with `Not Found`. That request already authenticates as the App with its key and client ID, so those are fine; the App simply has no installation on that repository. Install it from the App's settings page (Install App → pick the repo) and re-run; don't rotate the key. A private App can't be checked from outside: `gh api apps/<slug>` returns 404 for it too. To list what is installed, an org owner runs `gh api /orgs/<org>/installations --jq '.installations[] | {app_slug, repository_selection}'`; for a personal account such as `kitten-lily`, use `gh api /user/installations` instead. This hit kitten-lily/presence-bridge's release App on its first run (presence-bridge's [`release.md` § The token](https://github.com/kitten-lily/presence-bridge/blob/main/docs/skills/release.md#the-token); krytis #1183).

### Temporary fork pins for tarball-pinned elements

When a `kind: tar` element needs a fix that isn't upstream yet, point the source at a fork branch's archive tarball instead of waiting on a PR merge — same `github_files:<owner>/<repo>/archive/<sha>.tar.gz` shape, just a different owner:

```yaml
# TEMPORARY FORK PIN — <fork-owner>/<repo> branch <branch-name>, carrying a
# fix for <symptom>. File upstream once confirmed fixed on real hardware,
# then revert this pin to <upstream-owner>/<repo> once merged there.
sources:
- kind: tar
  url: github_files:<fork-owner>/<repo>/archive/<full-commit-sha>.tar.gz
  ref: <sha256-of-tarball>
```

Put the "why forked / what to revert to" context **in the element's own comment**, not just the commit message — a future agent bumping this element via `git blame` or a routine update task needs to see the deviation without digging through PR history. Compute the tarball's sha256 the same way as any other tar-pinned bump: `curl -sSfL <url> -o /tmp/x.tar.gz && sha256sum /tmp/x.tar.gz`.

**Rooting the fork branch: prefer the fork's latest upstream `main` once any new dep gap is confirmed satisfiable, not reflexively the old pinned commit.** A fork branch rooted on stale main avoids upstream drift short-term, but it accumulates as a second thing to unwind later (rebase forward *and* revert the fork pin, instead of just reverting the pin). If rebasing onto latest main produces a meson/pkg-config dependency error, don't assume krytis genuinely lacks that dependency — check whether it's already available elsewhere in the dep graph (`grep -rn <pkg-name> elements/`) first. freedesktop-sdk components pulled in by a sibling stack element (e.g. `stacks/desktop.bst`) aren't automatically visible to *this* element's build sandbox; BST elements only see their own explicit `depends:`/`build-depends:`. Often the real fix is just adding the already-pinned freedesktop-sdk component to this element's own `depends:` list, not a broader krytis-wide version upgrade — cheaper than carrying the stale-base workaround forward.

**Squash trial-and-error into one clean commit before pinning.** If arriving at the fix took an abandoned or insufficient-alone intermediate attempt (e.g. a narrower mitigation that turned out not to fix the root cause on its own), don't cherry-pick/rebase the whole exploratory commit sequence into the fork branch you pin krytis to. Diff the final working tree against the fix's pre-attempt base (`git diff <before-sha> <final-sha> -- <path>`), apply that as one patch on the clean rebase target, and commit once with a message describing the actual mechanism of the final fix — not the narrative of what didn't work first. Verify the squashed tree is byte-identical to the original multi-commit tip (`git diff <old-tip> <new-branch> -- <path>` should be empty) before trusting it. Keeps the eventual upstream PR (and krytis's pin history) reviewable as "here's the fix," not "here's how we got here."

This is a stopgap, not a new steady state — track reverting to the upstream owner/commit once the fork's fix lands upstream (open the upstream issue/PR only once the fork branch is confirmed working, so the report includes verified evidence).

**Retiring the pin: don't assume a rebase check is the right test.** Before mechanically rebasing the fork branch onto the latest upstream `main`, diff upstream's own commits since the fork point against the fix's target file (`git log <fork-point>..upstream/main -- <path>`) — an unrelated upstream refactor can independently reimplement the same fix (e.g. an async-dispatch rewrite that happens to cover the exact call our fork made async), which makes the fork moot even if a literal rebase would conflict. Conversely, absence of conflict doesn't mean the fork is still needed either way — check the semantics, not just whether `git rebase` exits clean. If upstream's reimplementation drops a detail the fork fix depended on (e.g. our fork used an explicit 120s `withTimeout` for a slow polkit prompt, upstream's version left the sdbus-c++ default ~25s), note that gap in the re-pin comment instead of silently dropping it — it may resurface as a narrower version of the same bug.

Second instance, 2026-10-20: noctalia v5.3.0's `c83fb9b9c` ("wait for revealed frames before suspend") reimplemented the fork's own lockscreen fix `1047f8fd8` with the same frame-callback gate, under a different API. `git log v5.2.1..v5.3.0 -- <files the fix touches>` showed it by title before any rebase was attempted, so the fix was left off rather than conflict-resolved into upstream's version. Upstream's differs in one visible way: it plays the lock animation before suspending instead of skipping it (`docs/design/carried-patches.md` § Historical carries).

### .deb extraction in BST sandbox

`.deb` files are `ar` archives containing `control.tar.xz` and `data.tar.xz`. BST has no native `.deb` source kind. Extract manually in `build-commands`:

```yaml
build-depends:
- freedesktop-sdk.bst:components/binutils.bst  # ar
- freedesktop-sdk.bst:components/tar.bst       # tar with xz

config:
  build-commands:
  - ar x proton-pass.deb data.tar.xz
  - tar -xJf data.tar.xz

  install-commands:
  - cp -a usr/lib/proton-pass "%{install-root}%{indep-libdir}/"
  - ln -s '%{indep-libdir}/proton-pass/Proton Pass' "%{install-root}%{bindir}/proton-pass"
  - install -Dm644 usr/share/applications/proton-pass.desktop "%{install-root}%{datadir}/applications/proton-pass.desktop"
  - "%{install-extra}"
```

- `ar x` goes in `build-commands` (has `build-depends`); `cp`/`ln`/`install` go in `install-commands` (has `depends` only — `runtime-minimal` provides `cp`/`ln`/`install`).
- **`%{install-root}` subdirs do NOT pre-exist.** `cp -a usr/lib/proton-pass "%{install-root}%{indep-libdir}/"` fails because `/buildstream-install/usr/lib/` was never created. Use `cp -a usr "%{install-root}/"` to copy the whole extracted tree at once (same pattern as `linux-cachyos.bst`).
- `strip-binaries: ''` required — pre-built ELFs must not be stripped.
- Update path: `kind: remote` + mise update task + CI job (same as other tarball-pinned elements).

**Bundled Electron apps (e.g. Proton Pass):** ship the `.deb`'s bundled Electron as-is — `resourcesPath` is already correct inside `usr/lib/<app>/`. No ASAR patching needed. System Electron is only needed when stripping the bundled one.

**Version discovery (Proton apps):** `https://proton.me/download/PassDesktop/linux/x64/version.json` returns `{"Releases": [{"CategoryName": "Stable", "Version": "X.Y.Z", ...}]}`. Parse with Python: `[r for r in data['Releases'] if r['CategoryName'] == 'Stable'][0]['Version']`.

### Vendor apt/yum repos as a pinnable prebuilt-binary source (e.g. Warp)

Worked example: Warp, shipped from #315 until #1005 dropped it from the image. `desktop/warp.bst` and its `warp-update` task no longer exist; everything below is about vendor apt/yum repos in general and applies to the next `.deb` vendor as-is.

Before concluding "no pinnable binary exists, must build from source": check whether the vendor runs their own apt/yum repo, not just GitHub Releases or a client-rendered `/download` redirect page. Warp (`warpdotdev/warp`) was initially assessed as source-only because:

- GitHub Releases ship source tarballs only (`assets: []`).
- `app.warp.dev/get_warp?package=deb` returns `200` HTML with no static `Location` header — not pinnable.

Both true, but irrelevant — Warp published its own apt repo at `https://releases.warp.dev/linux/deb/dists/stable/main/binary-{amd64,arm64}/Packages`, a plain-text RFC822 Packages index with versioned `Filename`, `Size`, and `SHA256` per package, refreshed on every stable release. **Always check for a vendor-run apt/yum repo before accepting a from-source build as the only option** — search `releases.<vendor>.dev`, `apt.<vendor>.com`, `<vendor>.com/linux/{deb,rpm}`, or grep the vendor's own install docs for `add-apt-repository` / `.repo` file instructions.

- **`Filename` in a Packages/Release file is root-relative, not directory-relative.** The apt client resolves it against the repo root configured in `sources.list` (here `linux/deb/`), not against the `dists/stable/main/binary-amd64/` path the Packages file itself lives at. Warp's `Filename: ../../stable/vX.Y.stable_NN/pkg_amd64.deb` resolves to `https://releases.warp.dev/stable/vX.Y.stable_NN/pkg_amd64.deb` (two `../` cancel `linux/deb/` entirely) — **not** `.../linux/deb/dists/stable/stable/...` as naive relative-path math from the Packages file's own directory would suggest. Verify by fetching the resolved URL before hand-deriving a mise update task's URL construction.
- **`postinst` symlinks are not present in `data.tar.xz`.** Some `.deb`s (Warp's did) rely on `postinst` to create `/usr/bin/<name>` pointing at a binary installed elsewhere (e.g. `/opt/vendor/app/bin`), rather than shipping the symlink in the tarball itself. BST never runs maintainer scripts. Check `control.tar.xz`'s `postinst`/`postrm` for `ln -s` before assuming `cp -a usr "%{install-root}/"` alone gives you a working `$PATH` entry — recreate the symlink manually in `install-commands` if so, mirroring exactly what `postinst` does (source path, target path, symlink vs hardlink).
- **`ar` isn't guaranteed in ad-hoc investigation shells** — only in the BST build sandbox (`freedesktop-sdk.bst:components/binutils.bst`). If parsing a `.deb`'s ar-archive layout outside BST (e.g. to inspect `postinst` before writing the element), the `ar` format is trivial to hand-parse: `!<arch>\n` magic, then repeating 60-byte member headers (name at offset 0 len 16, size as ASCII decimal at offset 48 len 10), member data padded to an even byte boundary.

### Bundled-app tarballs with RPATH structure (e.g. Zed)

*Source: the native Zed element, `desktop/zed.bst` (#237), shipped until #1319 replaced it
with the preinstalled `dev.zed.Zed` flatpak. That element and its `zed-update` task no
longer exist (`git log --diff-filter=D -- elements/desktop/zed.bst` finds the removal). The
pattern still applies to any app that ships a self-contained tarball. For how the Flatpak
behaves instead, see `docs/skills/desktop.md` § Zed's Flatpak runs on the host, not in its
sandbox.*

Some apps ship a self-contained tarball (`app.tar.gz → app.app/`) with an internal layout that encodes RPATH. For example, Zed's `bin/zed` has `RPATH: $ORIGIN/../lib` — it expects bundled `.so` files at `../lib` relative to the binary. If you install `bin/zed` to `/usr/bin/zed`, `$ORIGIN/../lib` resolves to `/usr/lib/`, which is the **system** lib directory, not the bundled libs.

**Fix:** install the app to a private directory (`/usr/lib/<app>/`) that preserves the relative structure, then symlink the launcher:

```yaml
kind: manual

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'

  install-commands:
  - |
    install -d "%{install-root}/usr/lib/zed"
    cp -a bin libexec lib "%{install-root}/usr/lib/zed/"
    install -d "%{install-root}/usr/bin"
    ln -s /usr/lib/zed/bin/zed "%{install-root}/usr/bin/zed"
    cp -a share "%{install-root}/usr/"

sources:
- kind: tar
  (?):
  - arch == "x86_64":
      url: github_files:zed-industries/zed/releases/download/vVER/zed-linux-x86_64.tar.gz
      ref: <sha256>
  - arch == "aarch64":
      url: github_files:zed-industries/zed/releases/download/vVER/zed-linux-aarch64.tar.gz
      ref: <sha256>
```

- BST strips the single top-level dir (`zed.app/`) so `bin/`, `libexec/`, `lib/`, `share/` are at the staging root.
- `cp -a bin libexec lib` copies the entire internal app tree — preserving the `bin/→../lib` relationship.
- `cp -a share "%{install-root}/usr/"` installs icons/`.desktop` files to the standard XDG paths.
- `strip-binaries: ''` and `strip-commands: [':']` required — pre-built ELFs must not be stripped.
- Check RPATH with `readelf -d <binary> | grep RPATH` before deciding on the install layout.

### Electron self-updaters on a read-only image — pick the artifact, not a patch

*Source: the native Equibop element, `desktop/equibop.bst` (#609), shipped until #1194
replaced it with the `org.equicord.equibop` flatpak. That element and its `equibop-update`
task no longer exist (`git log --diff-filter=D -- elements/desktop/equibop.bst` finds the
removal). Everything below is about `electron-builder` apps in general and applies to the
next prebuilt Electron element as-is; `desktop/proton-pass.bst` is the live example for
`chrome-sandbox` and the runtime-deps method.*

Every `electron-builder` app that depends on `electron-updater` ships a live self-updater,
and on a bootc image every install path it knows is wrong. **Which** updater it instantiates
is decided by one file in the payload, so the artifact you choose settles the problem before
it exists. From `electron-updater/out/main.js`:

```js
_autoUpdater = new AppImageUpdater()
const identity = path.join(process.resourcesPath, "package-type")
if (!existsSync(identity)) return _autoUpdater      // ← nothing else runs
switch (readFileSync(identity).toString().trim()) {
  case "deb": _autoUpdater = new DebUpdater(); break
  case "rpm": _autoUpdater = new RpmUpdater(); break
  case "pacman": _autoUpdater = new PacmanUpdater(); break
}
```

- The **`.deb`/`.rpm` artifacts write `resources/package-type`**, selecting `DebUpdater` /
  `RpmUpdater`. Those are fully active: they poll GitHub on launch, prompt, download the
  package (~190 MB for Equibop), then fail in `doInstall` on `hasCommand("dpkg")` /
  `hasCommand("apt")` — neither exists here. The user sees this on every upstream release.
- The **portable `tar.gz` ships no `package-type`**, so it falls through to
  `AppImageUpdater`, whose `isUpdaterActive()` returns `false` when `$APPIMAGE` is unset.
  `AppUpdater.checkForUpdates()` short-circuits to `null`: no request, no prompt, nothing to
  fail. This is the Electron equivalent of `zen-browser.bst`'s `DisableAppUpdate` policy.
- **Verify at runtime, one command, no display needed:**
  `env -u WAYLAND_DISPLAY -u DISPLAY HOME=$(mktemp -d) ./<app-binary>` prints
  `APPIMAGE env is not defined, current application is not an AppImage` — that is
  electron-updater's own `isUpdaterActive()` log, and its presence *is* the proof the
  updater is off. Reading the source is not enough; check for this line. If it is missing
  and the app instead fetches `latest-linux.yml`, the updater is armed.

So **prefer the portable tarball over the `.deb` for any `electron-updater` app**, and check
`resources/package-type` in the payload before assuming otherwise. Don't reach for the
`.deb` because it looks better integrated — see the cost table below. Deleting
`resources/package-type` in `install-commands` reaches the same end state, but it is a
hand-maintained deletion that fails *silently* if a version bump drops it.

Do not assume the app guards the updater behind a setting or an env var: Equibop's
`src/main/startup.ts` (at v3.3.1, the last release krytis shipped natively) begins
`import "./updater"`, and `updater.ts` calls `autoUpdater.checkForUpdates()` at module
load. There was nothing to switch off.

**What the `.deb` actually buys you, for an app whose two artifacts are byte-identical**
(verify: compare `app.asar`, the main binary and any sidecars by size/md5 across both):

| | `.deb` | portable `tar.gz` |
|---|---|---|
| updater | armed and broken | inert by construction |
| build-deps | `binutils` (`ar`) + `tar` | none beyond `runtime-minimal` |
| relocation | payload under `/opt/<App>/`, dead on bootc — must move | strips to staging root |
| `/usr/bin` entry | `postinst` only, never in `data.tar.xz` — recreate by hand | hand-written either way |
| `.desktop` | shipped, but `Exec=/opt/…` — **unusable as-is** | absent |
| icon | shipped | absent |

The `.desktop` line is the one that decides it: rewriting `Exec=` needs `sed`, which
`runtime-minimal` does not have (§ Prebuilt Binary Elements), so you hand-author the entry
under either artifact and the `.deb`'s only remaining gift is the icon file.

**Getting the icon without the `.deb`:** take upstream's own source icon as a second
`kind: remote` source, pinned at a **commit**, not at the release tag — then version bumps
leave it alone. This is what `desktop/equibop.bst` carried:

```yaml
sources:
# directory: bundle keeps the app tree out of the staging root so the icon can
# sit beside it and `cp -a bundle/.` stays version-proof.
- kind: tar
  directory: bundle
  url: github_files:Equicord/Equibop/releases/download/vVER/equibop-VER.tar.gz
  ref: <sha256>
- kind: remote
  filename: equibop.svg
  url: github_raw:Equicord/Equibop/<commit-sha>/build/icon.svg
  ref: <sha256>
```

- `github_raw` (`https://raw.githubusercontent.com/`) was added to `include/aliases.yml`
  for exactly this. `github_files` reaches raw blobs only via a redirect — pin the real
  host. No element uses it since #1194; the alias stays because `mise/lib/zig_zon.py`
  emits it for Zig dependencies hosted there.
- Equibop's `build/icon.svg` was byte-identical to the SVG `electron-builder` generates into
  the `.deb`, so nothing was lost. Check this before assuming the source icon is equivalent.
- A commit pin can silently go stale when upstream redraws the icon. Have the update task
  compare the tag's `build/icon.svg` hash against the pinned `ref` and warn; the removed
  `equibop-update` task did this with a `curl -fsSL … | sha256sum` that only warned on
  failure.
- Upstream's `linux.desktop.entry` block in `package.json` is the authoritative source for
  the hand-written `.desktop` (it is richer than the generated one — Equibop's `.deb` entry
  lost `Categories=…;InstantMessaging;Chat;`).

**`chrome-sandbox` needs no setuid here.** It ships `0755`; upstream's `postinst` chmods it
`4755` *only* when user namespaces are unavailable. krytis re-enables
`kernel.unprivileged_userns_clone` (`files/desktop-tweaks/sysctl.d/99-userns.conf`), so
Chromium takes the namespace sandbox. Do not add setuid handling for an Electron app.

**Runtime deps: read the ELF, then add back the dlopens.** `readelf -d <app-binary>` gives
the direct set (Equibop's was gtk3, nss, at-spi2-core, libxkbcommon, alsa-lib, cups, dbus,
systemd/libudev — plus `RPATH: $ORIGIN`, which is what forces the private-directory layout
above). It will *not* show `libsecret` (`safeStorage`), `libnotify`, `pipewire`
(screen share, `@vencord/venmic`), `libXtst`/`libXss`. Cross-check against the `.deb`'s
`control` `Depends:` line even when shipping the tarball — that list is free metadata and
catches the dlopened libraries. Then check both against the bundle itself:

- `strings <app-binary> | grep -oE 'lib[A-Za-z0-9_+.-]*\.so(\.[0-9]+)*'` lists what
  Chromium can dlopen. Most of it (`libva`, `libvulkan_*`, `libGLX_nvidia`, `libunity`)
  is optional probing; declare only what backs a feature the app uses.
- `Depends:` is not proof either: Proton Pass's lists `libxtst6`, but nothing in its
  bundle references libXtst, so `desktop/proton-pass.bst` leaves it out.
- Native Node modules under `resources/app.asar.unpacked/` have their own DT_NEEDED
  (Proton Pass's `native.linux-x64-gnu.node` links `libxkbcommon.so.0`). `readelf` them too.

`libgbm.so.1` is DT_NEEDED: declare `freedesktop-sdk.bst:extensions/mesa/mesa.bst` so the
element's closure is complete, but that alone does not make it loadable. fdsdk installs
mesa under `%{libdir}/GL/default/lib`; what resolves it is the `ld.so.conf.d` entry that
`freedesktop-sdk.bst:vm/mesa-default.bst` in `stacks/desktop.bst` installs image-wide.
`desktop/proton-pass.bst` carries the comment to copy.

### A prebuilt binary's RUNPATH into `/usr/local` is dead on bootc

Same trap as `/opt` below, reached through `RUNPATH` instead of through payload paths.
`oci/krytis/stack.bst` replaces `/usr/local` with a symlink to `/var/usrlocal` (krytis's own `/usr/lib/tmpfiles.d/10-bootc.conf`, from `config/bootc.bst`, only creates the target at boot)
— runtime state, empty on every fresh boot — so a baked `RUNPATH: /usr/local/lib/<app>`
can never resolve in a krytis image. The binary builds, composes, and lints cleanly; it
fails at exec time with a missing `.so`.

Upstream installers that default to `--prefix=/usr/local` bake this in routinely. limux
(`#550`, investigated then dropped) is the worked example: both `/usr/bin/limux` and
`/usr/libexec/limux/limux-host` carried `RUNPATH: /usr/local/lib/limux` for their bundled
`libghostty.so`, and `ldd` reported `libghostty.so => not found` in the built image.

Fix pattern — private libdir plus an `ld.so.conf.d` entry, **not** a dump into the shared
`%{libdir}` (a vendored 29 MB `.so` does not belong on every binary's default search path):

```yaml
# elements/desktop/<app>.bst
- install -Dm755 lib/lib<x>.so "%{install-root}%{indep-libdir}/<app>/lib<x>.so"

# elements/config/<app>-ldconfig.bst — mirrors config/codecs-extra-ldconfig.bst
- |
  conf="%{install-root}/etc/ld.so.conf.d/<app>.conf"
  install -Dm644 /dev/null "$conf"
  cat > "$conf" <<'EOF'
  %{indep-libdir}/<app>
  EOF
```

`oci/krytis/image.bst` already runs `ldconfig -r /layer` at assembly time — via the
build-only `-f /etc/ld.so.conf.build` form, not the naive `-f /layer/etc/ld.so.conf` that
silently does nothing (§ `ldconfig -r <root>` in the BST sandbox needs a build-only config
file) — so the cache is baked into the image and nothing runs at boot. Existing instance:
`config/codecs-extra-ldconfig.bst`.

Always `readelf -d <payload> | grep -E 'RPATH|RUNPATH|NEEDED'` before writing the element —
a plausible-looking RUNPATH is not a working one.

### Never install payload content under `/opt` — it's silently discarded

`oci/krytis/stack.bst` deletes any staged `/opt` and replaces it with a symlink to `var/opt` (the traditional ostree convention: `/usr/local -> /var/usrlocal`, `/opt -> /var/opt`; krytis's own `/usr/lib/tmpfiles.d/10-bootc.conf`, from `config/bootc.bst`, only creates the targets at boot), and `/var` is runtime state, not part of the immutable composefs image — it's empty on every fresh boot. A `.bst` element that does `cp -a opt "%{install-root}/"` builds and composes cleanly, and the license-harvest step even preserves a copy of the tree under `/usr/share/licenses/krytis/<element>/opt/...` (making it look installed at a glance) — but the actual payload never reaches the booted rootfs. `/usr/bin/<app>` ends up a symlink pointing at a target under `/opt/...` that doesn't exist. This is invisible until you actually run the binary; `bst build` and `mise lint` don't catch it.

Some `.deb`s (Warp's did — see § Vendor apt/yum repos above) ship their payload under `opt/<vendor>/<app>/` because that's the Debian FHS convention for vendor-bundled apps. Don't `cp -a opt` verbatim — relocate to `%{indep-libdir}/<app>/` (`/usr/lib/<app>/`) instead, same as the Zed pattern above:

```yaml
install-commands:
- install -d "%{install-root}%{indep-libdir}/<app>"
- cp -a opt/<vendor>/<app>/. "%{install-root}%{indep-libdir}/<app>/"
- cp -a usr "%{install-root}/"   # usr/ is fine — it's part of the image
- install -d "%{install-root}%{bindir}"
- ln -s "%{indep-libdir}/<app>/<binary>" "%{install-root}%{bindir}/<app>"
```

Before relocating, verify the binary doesn't hardcode the `/opt/...` path: `readelf -d <binary> | grep -i rpath` (should be empty for a self-relative app) and `strings <binary> | grep '/opt/<vendor>'` (should be empty). If either finds hits, the app can't be relocated without patching and the safer fix is a `postinst`-style symlink under `/var/opt` accepted as ephemeral (regenerated by a systemd unit at boot) rather than assuming `%{indep-libdir}` works unconditionally.

**Diagnosing this on a live system:** `stat /opt` shows `-> var/opt`; `ls -la /opt/<vendor>/` reports "No such file or directory" even though the element is listed in `/usr/manifest.json`; the payload is recoverable for inspection via `/usr/share/licenses/krytis/<element>/opt/...` (license-harvest copy) or by re-extracting the pinned `.deb`/`.tar` directly — the live rootfs itself no longer has it.

### Content installed under `/var` never ships

*Source: dakota `45f097b` (dakota PR #1777), mined 2026-10-14.*

`oci/krytis/stack.bst` runs `rm --verbose --recursive --force /root /home /opt /mnt /srv /usr/local /var`
after every element is staged. It then recreates only the few `/var` directories it links
to. Anything an element's install step put under `/var` is deleted, along with the mode
and owner it was created with.

Build, compose and lint all stay green. The loss shows up only at runtime, when the first
writer isn't the daemon that would have created the directory itself. dakota hit this with
libvirt:

- meson installs `/var/lib/libvirt/secrets` with mode 0700.
- The stack deleted it.
- `virt-secret-init-encryption.service` then failed writing its key there, before
  `virtsecretd` could create the directory lazily.

Fix: declare the directory in the element with a tmpfiles.d `d` line in
`%{indep-libdir}/tmpfiles.d/<name>.conf`, using the mode and owner upstream's install used:

```
d /var/lib/<name> 0700 root root -
```

Krytis elements that already do this: `config/greetd-config.bst` (`/var/lib/greetd`),
`desktop/ananicy-cpp.bst` (`/var/lib/ananicy-cpp`), `desktop/falcond.bst` (`/var/lib/falcond`).

To check a new element, list its artifact. The output is tab-indented, root-relative paths:

```shell
mise run bst -- artifact list-contents <element>.bst | grep -E '^\s+var(/|$)'
```

Every hit needs a tmpfiles line, or a stated reason it can be lost.

### Relative symlinks in the image root: count the `..`s

`oci/krytis/stack.bst`'s `integration-commands` create the ostree-convention symlinks
(`/home → var/home`, `/opt → var/opt`, `/usr/local → ../var/usrlocal`, …). Only the ones
living inside `/usr` need a `..` at all, and they need **exactly one**.

`ln -s ../../var/usrlocal usr/local` looks equivalent — resolved on a live kernel it lands
on `/var/usrlocal` either way, because `/..` is `/`. It is not equivalent to anything that
resolves the path *sandboxed*: `cap_std` (and tar/OCI extractors, and `openat2`
`RESOLVE_BENEATH`) reject a traversal that steps above the root even if it steps back down
afterwards, with:

```
a path led outside of the filesystem
```

bootc **1.16.11** added a `runtime-deps` lint that walks every `$PATH` entry inside the
image root with `cap_std`, and the image's `$PATH` starts with `/usr/local/sbin`. Result:
`RUN bootc container lint` aborted the whole build (#752, publish run 33980900225) on a
symlink that had been fine since the image existed. Two aggravating factors worth knowing:

- The lint is *warning*-level, but the escape surfaces as `Err`, and an unexpected `Err`
  from any lint is fatal — severity does not protect you.
- It only reproduces with a container-shaped `$PATH`. Running the same binary against the
  same rootfs with a workstation `$PATH` (no `/usr/local/…` entries) passes.

Isolating one lint is the fast way to confirm a diagnosis without composing an image —
`--rootfs` takes any directory, and `--skip` everything else:

```shell
mise run bst -- artifact checkout core/bootc.bst --directory /tmp/bootc-co
/tmp/bootc-co/usr/bin/bootc container lint --list          # names to skip
env PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  /tmp/bootc-co/usr/bin/bootc container lint --rootfs /tmp/fixture --skip kernel --skip …
```

A fixture root of a dozen `mkdir`s and the symlinks under test is enough. Note the checked-
out binary is the *new* bootc, so this also works when the version that added the lint has
never been in a booted image.

### Rootfs symlinks: remove the path first, then `ln -sT`

*Source: dakota `1a1a7f4` (dakota PR #1661, fixing projectbluefin/dakota#1591), mined
2026-10-14. Applied to krytis in #1246.*

`ln -s <target> <dest>` creates `<dest>/<basename of target>` when `<dest>` already exists
as a directory. It neither replaces it nor fails. dakota's stack ran
`ln -s ../../var/usrlocal usr/local` while `/usr/local` existed. The image shipped
`/usr/local` as a read-only directory, with a stray `/usr/local/usrlocal` link inside it.

`/usr/local` existed because gnome-build-meta's `dnsmasq.bst` had installed its man page
there. The cause is a separate trap:

- buildstream-plugins' `make` element defaults to `make-args: PREFIX="%{prefix}"` (its
  `elements/make.yaml`).
- An element that sets its own `make-args` **replaces** that default rather than adding to
  it.
- dnsmasq's element set `make-args: BINDIR=%{sbindir}`, so dnsmasq's Makefile fell back to
  its own `PREFIX=/usr/local`.

Krytis has two `kind: make` elements that override `make-args`:

- `desktop/xdg-terminal-exec.bst` sets lowercase `prefix=` itself.
- `core/efibootmgr.bst` sets `make-args: EFIDIR=krytis sbindir=%{bindir}`. It is safe only
  because efibootmgr's `Make.defaults` (rhboot/efibootmgr tag 18) has `prefix ?= /usr`.
  That Makefile reads lowercase `prefix`, so the plugin's `PREFIX` never reached it anyway.

When overriding `make-args`, restate the prefix in whatever case the Makefile reads.

`oci/krytis/stack.bst` had the same exposure until #1246. Its `rm` covered only
`/root /home /opt /mnt /var`, and it linked `/ostree`, `/srv` and `/usr/local` with plain
`ln -s` without removing those paths first. `/usr/local` was a symlink on a running image
only because no element had installed anything there yet. It now uses dakota's guard:

```yaml
- rm -rfv /boot /run /ostree
# …
- rm --verbose --recursive --force /root /home /opt /mnt /srv /usr/local /var
# …
- ln -sT ../var/usrlocal usr/local     # and -sT for every other link
```

`ln -sT` (`--no-target-directory`) always treats `<dest>` as the link name. A leftover
directory then fails the build instead of nesting the link inside it. Use both: the `rm`
makes the normal case work, and `-T` makes a path missing from the `rm` fail loudly.

The image's `ln` is uutils (`core/uutils-coreutils.bst`), which behaves the same way.
Checked with uutils `ln` 0.8.0: plain `-s` into an existing directory exits 0 with the link
nested inside, and `-sT` exits 1 with `File exists`.

### Raw binary elements (`kind: remote` + `filename`)

For pre-built raw binaries (not tarballs) use `kind: remote`. The `filename:` key controls the staged filename — place it at the source level, *outside* the arch-conditional block, so `install-commands` can reference a stable name regardless of arch:

```yaml
sources:
- kind: remote
  filename: pangolin-cli          # stable name used in install-commands
  (?):
  - arch == "x86_64":
      url: github_files:owner/repo/releases/download/0.10.2/tool_linux_amd64
      ref: <sha256>
  - arch == "aarch64":
      url: github_files:owner/repo/releases/download/0.10.2/tool_linux_arm64
      ref: <sha256>
```

Then in `config.install-commands`: `install -Dm755 pangolin-cli "%{install-root}%{bindir}/tool"`.

**`kind: remote` vs `kind: tar`**: use `remote` when the release asset is a raw ELF (e.g. `pangolin-cli_linux_amd64`), `tar` when it's a `.tar.gz`/`.tar.xz` (e.g. gum, mise). Both are no-ops for `bst source track`; both require a mise update task and CI job.

### File capabilities (`setcap`) can't be set at build time

`setcap` in `install-commands` always fails, even under BuildStream's fakeroot sandbox:

```
unable to set CAP_SETFCAP effective capability: Operation not permitted
```

The sandbox doesn't grant `CAP_SETFCAP` regardless of build-time fakeroot/pseudo-root status — there's no build-time workaround. If a binary needs a file capability, apply it at boot instead: ship a oneshot systemd unit that runs the real `setcap` as real root, enabled via a `system-preset`. The binary providing `setcap` (`libcap.bst`) must be a runtime `depends:`, not just `build-depends:` — the setcap CLI isn't pulled into the runtime-minimal stack by anything else. Tradeoff: the capability is absent for the brief window between boot and the oneshot unit running.

**Before reaching for this, check whether the client actually uses file capabilities at all.** `core/pangolin-cli.bst` originally shipped exactly this pattern (`cap_net_admin+ep` on the pangolin binary, oneshot unit + preset) to let a non-root user bring up its tun interface. It had no effect: `pangolin up` (fosrl/cli) never checks the binary's capabilities — `cmd/up/client/client.go` unconditionally re-execs itself via `sudo sh -c "..."` whenever `os.Geteuid() != 0`, every invocation, with no flag to skip it. The setcap unit was dead weight and was reverted; see "Passwordless sudo for a client that self-elevates" below instead.

### sudo-rs Cmnd Args matching has no substring/glob support inside a single arg

`sudoers.d` `Cmnd` specs in sudo-rs are matched against the real process argv **array, element-for-element** (`sudoers/mod.rs::match_command`: `Args::Prefix(vec) => args.starts_with(vec)`, `Args::Exact(vec) => args == vec`). The only wildcard forms are a bare trailing `*` token (Prefix: match these N whole args, allow any further whole args) or a bare trailing `""` token (Exact: no further args allowed) — a glob **inside** one arg string (e.g. `"foo"*` glued onto a quoted token) is rejected at parse time with `wildcards are not allowed in command arguments`. There is no fnmatch-style substring match like GNU sudo has. Also: only `\`, `,`, `:`, `=`, `#`, and space are escapable inside a Cmnd token (`tokens.rs::SimpleCommand::escaped`) — `\"` is not, and errors with `illegal escape sequence`.

**Practical consequence:** you cannot sudoers-scope a client that self-elevates via `sudo sh -c "<dynamic string>"` to anything tighter than the whole `sh -c` invocation (`Args::Prefix(["-c"])`, i.e. `/usr/bin/sh -c *`) — there is no way to prefix-match *inside* the dynamic string argv element. A design that assumes GNU-sudo-style embedded wildcards will not parse. See below for the fix actually used for this case.

### Passwordless sudo for a client that self-elevates: elevate the outer call instead, don't try to scope the inner `sh -c`

Some prebuilt clients call `sudo` on themselves internally instead of relying on file capabilities or polkit (e.g. `pangolin up` — see above). Given the Args-matching limitation above, don't try to sudoers-scope the client's internal `sh -c "<dynamic string>"` re-exec at all. Instead check whether the client has an `if already root, skip the internal sudo` branch — `fosrl/cli`'s `cmd/up/client/client.go` does (`if os.Geteuid() == 0 { ...no sudo... } else { ...sudo sh -c... }`). If so, grant sudo on the client's own **outer**, stable CLI surface instead, and require callers to invoke it pre-elevated:

```
%pangolin ALL=(root) NOPASSWD: %{bindir}/pangolin up *
```

("up" and the bare trailing `*` are separate whitespace-tokenized args in the sudoers line → `Args::Prefix(["up"])`, a legal wildcard form.) Callers must run `sudo pangolin up ...` themselves — not bare `pangolin up`. Once euid is already 0 inside the client process, its own internal re-exec branch never triggers, so there's no nested sudo call and no dependency on the internal shell-wrapper string at all.

This also fixes invoking a self-elevating client from a **GUI app with no controlling TTY** (e.g. a noctalia plugin shelling out to `pangolin up`): the client's internal sudo call typically wires `Stdin`/`Stderr` to the parent's for interactive password entry, which cannot work headlessly. Pre-elevating via a sudoers rule on the outer invocation means that code path is never reached — the caller's own `sudo pangolin up` is what's NOPASSWD-authorized, and no password prompt occurs so no TTY is needed either.

- **Dedicated group, not `wheel`**: create an empty system group via `sysusers.d` (`g pangolin - -`, installed to `%{indep-libdir}/sysusers.d/`). Nobody is a member by default, which scopes *who* gets the rule. **On krytis, accounts are systemd-homed, and a homed user can get a supplementary group in either of two places.** `homectl update <user> --member-of=<groups>` writes the group into the user record, so it travels with the home. It **replaces** the list, so repeat the groups `homectl inspect <user>` lists (e.g. `--member-of=wheel,pangolin`). `usermod -aG <group> <user>` also works, even though the user has no `/etc/passwd` entry. It finds the user through NSS and adds the name to the group's member list in `/etc/group`. The user record stays unchanged, and the membership applies only on this host. Verified 2026-11-25 (#1775): after `usermod -aG battery_ctl lily`, the next login's `id` included `battery_ctl`, while `homectl inspect --json` `memberOf` still read `["pangolin","wheel"]`. `userdbctl user <user>`'s `Aux. Groups:` line combines both sources, so it can't tell you which one a group came from. For pangolin specifically, membership alone still doesn't help homed users: the CLI's own user lookup fails under sudo (#915, fosrl/cli#27).
- **Why this is tighter than it looks despite being a `Prefix` wildcard**: the wildcard is scoped to `pangolin up`, a small, public, versioned CLI subcommand — not `sh -c *` (arbitrary shell) and not the client's private internal string format. Renaming/removing `up` would be a documented breaking change upstream, not the kind of silent formatting drift a shell-wrapper string is prone to.
- sudoers file mode must be `0440` by convention, filename must not contain a `.` — see `install -Dm644 ... /etc/sudoers.d/zz-pangolin-cli` and the mode-clamping note above (0644 is what actually ships on this platform and is still safe/honored).

### `#includedir` ordering: last-matching-rule-wins can silently override a narrower NOPASSWD grant

sudo's `#includedir /etc/sudoers.d` (installed by `core/sudo-rs.bst`) reads files in **filename sort order**, and sudoers resolves conflicting entries by **last matching rule wins** — not most-specific-wins. `base-system.bst` depends on freedesktop-sdk's `vm/config/sudo.bst`, which installs `/etc/sudoers.d/wheel` containing `%wheel ALL=(ALL) ALL` (password required, and `ALL` matches every command). Any user who is in both `wheel` and a narrower NOPASSWD group (the pangolin case above, and the common case for a real desktop user account) will have the narrow rule silently overridden if its filename sorts *before* `"wheel"` alphabetically — e.g. `pangolin-cli` < `wheel`. `sudo -l` is misleading here: it lists every matching entry, not just the effective one, so the NOPASSWD rule appears to be present and correct even though it's dead.

**Symptom:** `sudo -n <cmd>` (or an interactive prompt appearing where NOPASSWD was expected) fails with `sudo: interactive authentication is required` (or, non-interactively, `sudo: a password is required`) despite `sudo -l` showing the NOPASSWD entry.

**Fix:** name any narrow NOPASSWD carve-out file so it sorts *after* `wheel` — e.g. `zz-pangolin-cli` instead of `pangolin-cli`. Check this any time a new sudoers.d drop-in grants a permission narrower than an existing group-wide rule; a `zz-` prefix is the cheapest way to guarantee last-match without tracking every other file that might land in `/etc/sudoers.d`.

### A root-only opt-in helper behind plain `sudo` (no sudoers carve-out)

When a privileged one-time step must record *who* asked, such as making a user
tailscaled's operator, don't scope a NOPASSWD rule the way `core/pangolin-cli.bst` has to.
Ship a root-only helper and have a system mise task call `sudo <helper>`. The ordinary
`%wheel` rule (password or FIDO2) is the authorization.
`files/tailscale/krytis-tailscale-authorize` (#1384, ported from dakota's
`dakota-tailscale-authorize` helper) shows the parts that matter:

- **Identity from `SUDO_UID`, nothing else.** sudo-rs sets it from the authenticated
  caller and ignores a caller-supplied value: on krytis (2026-10-22),
  `env SUDO_UID=4242 SUDO_USER=mallory sudo env` printed `SUDO_UID=60339`,
  `SUDO_USER=lily`. Refuse uid 0 and any arguments.
- **Resolve the name through NSS** (`pwd.getpwuid`). krytis users are systemd-homed and
  absent from `/etc/passwd`, which is what broke pangolin's pure-Go lookup (#915).
  Tailscale's own lookups fall back to `getent` (tailscale `util/osuser/user.go`), so the
  operator name resolves on its side too.
- **Serialize read, check and set under an exclusive `flock`** on a root-owned file in
  `/run`, and re-read after setting. Otherwise two concurrent setups both see "no operator"
  and the second silently overwrites the first.
- **Never replace someone else's assignment.** If the operator is set to another user,
  stop and say so.
- **Absolute paths and timeouts** on every subprocess (`/usr/bin/systemctl`,
  `/usr/bin/tailscale`). The helper runs as root with whatever `PATH` sudo leaves.
- **The user-side task must never wait silently.** The first `mise tailscale:setup` on a
  published image printed nothing while `tailscale up` sat ~50 s waiting on Tailscale's
  servers, and it was taken for a hang (2026-10-22). Driving progress off the sign-in
  URL is not enough: a machine that still has a node key in `/var/lib/tailscale`, for
  example from before a rollback, never gets one. `files/tailscale/setup` reports each
  `BackendState` change and a "still …" line every 15 s.

### Systemd service installation

**System services** need three things:

| What | Path | Notes |
|------|------|-------|
| Service file | `%{indep-libdir}/systemd/system/<name>.service` | Fix `/usr/sbin` → `/usr/bin`; remove `EnvironmentFile=/etc/default/` lines, then supply what that file defined (§ Vendor unit rewrites below) |
| Preset file | `%{indep-libdir}/systemd/system-preset/80-<name>.preset` | Content: `enable <name>.service`, or `disable <name>.service` to ship it off. Leaving the file out does **not** mean off (§ The fall-through applies to the package's other units too, not just the template) |
| Binaries | `%{bindir}` | Never `/usr/sbin` — freedesktop-sdk uses merged-usr |

#### Vendor unit rewrites: replace what the removed `EnvironmentFile` supplied, and assert the result

Deleting `EnvironmentFile=/etc/default/<name>` also deletes the variables it defined.
Tailscale's unit runs `ExecStart=… --port=${PORT} $FLAGS`, and its
`tailscaled.defaults` is what set `PORT="41641"` and `FLAGS=""`. dakota shipped the
rewrite without them for two months (dakota `4940fa6`). Put the defaults back as
`Environment=` lines right after `[Service]`. Then make the element assert its own output
(`elements/core/tailscale.bst`): count the lines that must and must not be there, and
match the exact rewritten `ExecStart`. A `sed` rewrite of someone else's file that no
longer matches would otherwise ship a unit that cannot start. `grep` is not in
`runtime-gnu`, so add `components/grep.bst` to `build-depends`. Keep the assertions before
`%{install-extra}`.

#### Daemons that program netfilter: tell them to use nftables

`/usr/bin/iptables` on krytis is the **legacy** backend: it resolves to
`xtables-legacy-multi`, and `iptables -V` prints `(legacy)` (fdsdk `components/iptables.bst`,
checked live 2026-10-22). Podman's netavark meanwhile uses nftables (`table inet netavark`).
A daemon that picks "iptables" therefore writes into the legacy tables. Those rules are
invisible to `nft list ruleset`, and the system runs two backends at once. tailscaled
does exactly that by default (`router: default choosing iptables`), so
`elements/core/tailscale.bst` sets `Environment=TS_DEBUG_FIREWALL_MODE=nftables`. dakota
doesn't, and has the same exposure. Check any new netfilter-programming daemon for an
equivalent knob. `TS_DEBUG_FIREWALL_MODE` is a debug-named variable that upstream could
rename. To check it still works, look for `router: netfilter running in nftables mode` in
`journalctl -u tailscaled` once a node is up. With 1.104.2 on krytis (2026-10-22) that line
appeared after `envknob: TS_DEBUG_FIREWALL_MODE="nftables"`, and `nft list ruleset` showed
six `ts-*` chains while `iptables-legacy-save` had none. The binary also contains the
string `TS_DEBUG_FIREWALL_MODE set, overriding firewall mode`, but that line did not
appear in the journal, so don't grep for it.

#### Optional services gated on user-supplied credentials

For services that require runtime credentials (API keys, client secrets) that must **not** be baked into the OCI image, combine `ConditionPathExists=` with `EnvironmentFile=`:

```ini
[Unit]
ConditionPathExists=/etc/tool/credentials

[Service]
EnvironmentFile=/etc/tool/credentials
ExecStart=/usr/bin/tool --id ${TOOL_CLIENT_ID} --secret ${TOOL_SECRET}
```

This makes the service a no-op (no error) if the credentials file is absent, so the binary can be shipped unconditionally and the preset can enable the service unconditionally. Users drop their credentials file and rebase to activate the service.

The credentials file lives at `/etc/tool/credentials` (not `/etc/default/`) and is **not** installed by the BST element — it is provisioned at runtime, outside the OCI image.

**User services** (session-scoped, run as the logged-in user):

| What | Path |
|------|------|
| Service file | `%{indep-libdir}/systemd/user/<name>.service` |
| Preset file | `%{indep-libdir}/systemd/user-preset/80-<name>.preset` |

Enable services via preset files. Never `systemctl enable` in install-commands.

### gnome-build-meta `kind: cargo` only installs the binary

The gnome-build-meta `kind: cargo` element kind runs `cargo install --path . --root %{prefix}`. It installs **only the compiled binary** — it does not install any other upstream files (service files, man pages, data files in `resources/`, etc.).

If an upstream Rust project ships a service file or config alongside the binary, you must install those files in a separate `config/<name>.bst` element.

**Example** (until #1567 removed it with niri): `gnome-build-meta.bst:sdk/xwayland-satellite.bst` installs `/usr/bin/xwayland-satellite` only. The upstream `resources/xwayland-satellite.service` is NOT installed. Additionally, that upstream service file hardcodes `/usr/local/bin/xwayland-satellite` — wrong for fdsdk installs. The companion `config/xwayland-satellite.bst` shipped a corrected copy pointing to `/usr/bin/xwayland-satellite`.

### udev rules elements

Install udev rules via a `kind: manual` element with a `local` source pointing to a `files/udev/` directory. Set `strip-binaries: ""` to suppress the stripper (no binaries to strip).

```yaml
kind: manual

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ""

config:
  install-commands:
  - install -Dm644 <name>.rules "%{install-root}/usr/lib/udev/rules.d/<name>.rules"

sources:
- kind: local
  path: files/udev
```

Rules go in `/usr/lib/udev/rules.d/` (not `/etc/udev/rules.d/` — the latter is for admin overrides). Wire the element into `stacks/base-system.bst`.

**Hiding composefs erofs loop devices from UDisks/Nautilus:** `core/composefs-loop-udisks-ignore.bst` installs `90-hide-composefs-loop.rules`. Matches `KERNEL=="loop*"` + `ENV{ID_FS_TYPE}=="erofs"` and sets `ENV{UDISKS_IGNORE}="1"`. The `ATTR{loop/backing_file}` glob approach is intentionally avoided — fnmatch `*` does not cross `/` separators, so `/composefs/objects/<2-char>/<hash>` paths would not match. Pattern sourced from dakota.

**Codeberg tarball sources:** Codeberg serves release tarballs at `https://codeberg.org/<user>/<repo>/archive/<tag>.tar.gz`. Add `codeberg_files: https://codeberg.org/` to `include/aliases.yml` file aliases (distinct from the `codeberg:` git alias which already exists) and use `codeberg_files:<user>/<repo>/archive/<tag>.tar.gz` in `kind: tar` sources. Update path via mise task + CI job (`track-mise` pattern) — `bst source track` is a no-op on `kind: tar`.

**Desktop performance config element pattern (`config/desktop-udev.bst`):** A single element with a `kind: local` source can install across multiple `/usr/lib/` subdirectories (udev/rules.d, modprobe.d, modules-load.d, tmpfiles.d, sysctl.d). `config/desktop-udev.bst` does it as `kind: manual`, with `install -Dm644` lines and glob loops over `files/desktop-tweaks/`. That is pure copying, so a new element of this shape should be `kind: import`, with the files directory mirroring the target layout (§ File-drop config elements: `kind: import`, below). desktop-udev itself would only need `udev/` renamed to `udev/rules.d/`. CachyOS-Settings (`github.com/CachyOS/CachyOS-Settings`) is a reference for performance udev rules: IO schedulers, audio PM, SATA link power, THP tmpfiles, amdgpu modprobe, ntsync modules-load. Omit: `30-zram.rules` (krytis ships no zram since #510, so it has nothing to act on. The old reason given here, "conflicts with `zram-generator`", was wrong. The rule turns zswap off when zram appears, which fixes zswap stacking on zram, and leaving it out is how the image came to run both: [`swap-tuning.md`](swap-tuning.md) § zswap stacked on zram), `85-iw-regulatory.rules` (needs extra service), `69-hdparm.rules` (hdparm not in fdsdk), NVIDIA rules.

### File-drop config elements: `kind: import`

*Source: zirconium-hawaii `1ecc16d`, mined 2026-10-14.*

An element whose whole job is copying repo files into place doesn't need `kind: manual`.
BuildStream's `import` element (`buildstream/plugins/elements/import.py`,
`BST_RUN_COMMANDS = False`) runs no commands, so it needs none of these:

- a build sandbox
- a `runtime-gnu.bst` build dependency
- a strip pass to suppress
- `%{install-extra}`

It copies the staged sources' `source:` subtree to `target:` in the artifact:

```yaml
kind: import

sources:
- kind: local
  path: files/<name>

config:
  source: /
  target: '%{indep-libdir}'
```

**The catch: nothing can be renamed or chmodded in the element.** `files/<name>/` has to
mirror the target layout exactly. zirconium-hawaii had to restructure for this:

- `files/bootc-config/` became `ostree/prepare-root.conf` and `tmpfiles.d/10-bootc.conf`.
- `adwaita.theme` was renamed to `index.theme`.
- Presets were split into `system-preset/` and `user-preset/`.

Everything in the directory ships, including a stray README, and everything in it is
part of the cache key, ignored files included. A host-side `python3` that imports a
module from the directory writes `__pycache__/` there and changes the key of the element
and of everything depending on it. `seal-seed-live-uki` hit this mid-run (#2004): it
built `iso/tools.bst`, then imported `files/live-iso/build.py` on the host, and its next
`bst shell iso/tools.bst` refused to start because the key it had just built no longer
existed. A task that runs Python from a `kind: local` source path exports
`PYTHONDONTWRITEBYTECODE=1`. Modes come from the repo
file's executable bit (§ `install -Dm###` modes are clamped to 644/755). `depends:` and
`runtime-depends:` still work: the import plugin forbids neither, and zirconium-hawaii's
plymouth element keeps one.

**Krytis has one `kind: import` element, `iso/live-tools.bst`** (#1940), and 45 of the
46 `elements/config/*.bst` are `kind: manual` (`git grep -l 'kind: import' -- elements`
and `git grep -c 'kind: manual' -- 'elements/config/*.bst'`, 2026-12-09).

- **Candidates:**
  - `config/bootc.bst` is the exact zirconium-hawaii case: a `kind: local` source
    (`files/bootc-config`) and seven `install -Dm644 -t` lines (`prepare-root.conf`,
    `10-bootc.conf`, five `kargs.d` tomls). Moving the files into `ostree/`, `tmpfiles.d/`
    and `bootc/kargs.d/` makes it an import with `target: '%{indep-libdir}'`.
  - `config/desktop-udev.bst`, per the pattern note above.
- **Not candidates:** elements that write files from heredocs (`config/gtk-settings.bst`),
  make symlinks (`config/networkd-mask.bst`, `config/kmscon.bst`) or compute anything. Those
  stay `kind: manual` (§ Config-only Elements).

### Vulkan ICD discovery with fdsdk mesa

fdsdk mesa installs Vulkan ICDs at `%{libdir}/GL/vulkan/icd.d/` (non-standard prefix). The Vulkan loader searches `$XDG_DATA_DIRS/vulkan/icd.d/` and `/usr/share/vulkan/icd.d/` — neither of which is the fdsdk path.

**Fix:** add `freedesktop-sdk.bst:components/compat-vulkan-link.bst` to the desktop stack. It is a `kind: stack` element with integration-commands that symlink `/usr/share/vulkan/icd.d` → the fdsdk path. Required for Zink (OpenGL-over-Vulkan), direct Vulkan apps, and Flatpak apps that use the host Vulkan driver (e.g. Steam, games, legacy GL apps via Zink).

### libfido2 libudev runtime dependency

libfido2 ≥ 1.10 has a hard `libudev` dependency that the fdsdk `components/libfido2.bst` element does **not** propagate. Any local element that `build-depends` on `libfido2` must add `components/systemd-libs.bst` to its runtime `depends:` explicitly, or the module will fail to load at runtime with a missing `libudev.so` error.

```yaml
build-depends:
- freedesktop-sdk.bst:components/libfido2.bst

depends:
- freedesktop-sdk.bst:components/libfido2.bst     # linked, so runtime too
- freedesktop-sdk.bst:components/systemd-libs.bst # libfido2 ≥1.10 hard libudev dep
```

`elements/core/openssh.bst` and `elements/core/pam-u2f.bst` both carry it. Note it is the krytis mirror that carries the dep, since `components/openssh.bst` is overridden to `core/openssh.bst`. Both also link libfido2, libpam and libcrypto themselves, so those go in `depends:` as well as `build-depends:` (they were build-only until #573; § Vestigial runtime depends).

### Common mistakes

| Mistake | Fix |
|---------|-----|
| Missing `freedesktop-sdk.bst:` junction prefix | Every dep on a fdsdk element must be fully qualified: `freedesktop-sdk.bst:components/foo.bst`. Bare names like `components/foo.bst` silently resolve against the local `elements/` directory and fail at load time with "Could not find element". |
| Autotools project tries to build man pages (`a2x is missing`) | Add `--disable-man` to `conf-local`. `a2x` (asciidoc) is not in the BST build sandbox. |
| Missing `strip-binaries: ""` | Required for non-ELF content (fonts, configs, pre-built binaries) |
| Missing dynamic libs for build tools | If a build tool (e.g. `bsdtar`) links dynamically against compression libs (bzip2, xz, zstd, lz4), each must be an explicit `build-depends` — the sandbox only contains what you declare. Symptom: `error while loading shared libraries: libbz2.so.1` at build time. |
| Using `/usr/sbin` | Always `/usr/bin` — merged-usr |
| `EnvironmentFile=/etc/default/...` | Remove from upstream service files — not used here |
| Variable in source URL | BST doesn't expand variables in `url:` fields — use an alias from `include/aliases.yml` |
| Missing `%{install-extra}` | Must be the last install-command |
| Forgot to add the element to a stack | Element builds but won't appear in the image. Wire it into one of `elements/stacks/*.bst` — `oci/krytis/stack.bst` aggregates those, and nothing else pulls a loose element in |
| Preset at `/etc/systemd/system-preset/` | Ignored at boot — must be `%{indep-libdir}/systemd/system-preset/` |
| Adding `ostree-minimal.bst` when `ostree.bst` is already in the image | Causes non-whitelisted overlaps at `oci/krytis/runtime.bst` — `ostree.bst` (pulled in by `core/bootc.bst`) is a superset; omit `ostree-minimal.bst` entirely |
| `touch /etc/machine-id` doesn't trigger first boot | `ConditionFirstBoot=yes` (used by `systemd-firstboot.service`) requires `/etc/machine-id` to contain the literal string `uninitialized\n`, not an empty file. Use `printf 'uninitialized\n' > /etc/machine-id` in the OCI stack integration-commands. |

## Unit tests needing a D-Bus session cannot run in a BST sandbox

`dbus-daemon` refuses to start in any BST sandbox, so upstream test suites that spawn a private
session bus (`dbus-run-session`) cannot be run there — not in `bst shell --build`, and not from
an element's `build-commands`. Confirmed 2026-08-17 while trying to run noctalia's
`secret_prompter` test after a fork rebase.

The error is actively misleading:

```
dbus[2389]: Could not get password database information for UID of current process:
            Looking up user ID 0: No such file or directory
dbus[2389]: Failed to start message bus: Memory allocation failure in message bus
dbus-run-session: EOF reading address from bus daemon
```

It is not memory. **The sandbox has no passwd database at all**, and `dbus-daemon` resolves its
own uid at startup before anything else. Note it fails for *root* too: `id -u` in a build sandbox
returns `0`, and even uid 0 has no `/etc/passwd` entry to find.

Routes that do not work, so nobody spends another four build cycles on them:

| Attempt | Result |
|---|---|
| Append an entry to `/etc/passwd` in `bst shell --build` | `/etc/passwd: Read-only file system` |
| Same from an element's `build-commands` | Also read-only — a build sandbox root is *not* writable, only the build dir and `/tmp` are |
| Add `components/dbus-base.bst` + `dbus-tools.bst` to get a daemon | Non-whitelisted overlaps against `libdbus.bst`/`dbus.bst`, which are already in any closure pulling `sdbus-cpp`. `dbus-run-session` is already present; the daemon was never the missing piece |
| Run as root instead of the build user | Already root; changes nothing |

`dbus-run-session` and `meson` *are* available in the sandbox, so the test **builds and starts** —
which makes this look like a real test failure in CI-style output. Read the stderr before
believing it.

**What to do instead.** Verify the parts the sandbox can prove — that it compiles, and that the
D-Bus surface is in the binary:

```shell
strings usr/bin/noctalia | grep -c org.gnome.keyring.SystemPrompter   # 1
strings usr/bin/noctalia | grep -oE 'libgcr-4\.so[0-9.]*' | sort -u   # libgcr-4.so.4
```

…then get behavioural coverage from a booted image or the live session, and for a rebase, prove
the code did not change (`docs/skills/workflow.md` § *Rebasing a carried fork branch*). A literal
string absent from the binary is not automatically a regression: `sx-aes-1` lives in
`libgcr-4.so.4`, not in noctalia, because `GcrSecretExchange` builds that header — check which
library owns a string before treating `grep -c` → `0` as a finding.

## Job Parallelism in `kind: manual`

*Corrected 2026-10-14 from dakota `1a1a7f4`/`b0c2874` and zirconium-hawaii `ea95a5a`. This
section used to say "use `$(nproc)`; do not use `${JOBS}`, `%{max-jobs}`, or `$JOBS`". The
`%{max-jobs}` ban had the wrong reason, and `$(nproc)` bypasses the CI RAM budget.*

- **`${JOBS}` is unset in a `kind: manual` sandbox.** `JOBS` comes from the `environment:`
  defaults of buildstream-plugins' `meson` and `cmake` elements; `autotools` and `make` set
  `MAKEFLAGS` instead. So `ninja -j${JOBS}` becomes `ninja -j` and exits with "invalid -j
  parameter".
- **`%{max-jobs}` is always defined.** BuildStream sets it as a protected base variable for
  every element kind (`_project.py`, `element.py` in the installed `buildstream`), so it is
  never empty.
- **The real hazard of `%{max-jobs}` is the cache key.** Written straight into a command,
  it is expanded into the command text, and the command text is part of the cache key. Only
  `environment:` entries re-listed under `environment-nocache:` stay out of it.
  - dakota hit exactly this. Its `boost.bst` ran `./b2 -j%{max-jobs}`. dakota builds at
    `max-jobs: 8` and exports at `max-jobs: 1`, so boost and everything above it, up to the
    final OCI element, got different keys at the two stages. Every publish then failed with
    `No artifacts to stage`.
  - Krytis is exposed the same way, because cache-warm and publish run different `max-jobs`
    values (`docs/skills/ci-runner.md` § `max-jobs` does NOT affect cache keys).
- **`$(nproc)` is cache-safe but ignores the budget.** The shell evaluates it, so the key
  doesn't change. But it uses every core regardless of `max-jobs`, and CI sizes
  `builders` × `max-jobs` against RAM (`docs/skills/ci-runner.md` § Build concurrency is
  `builders` x `max-jobs`).

The pattern that is both cache-safe and inside the budget is the one fdsdk uses for
`LTOJOBS` and krytis already uses in `overrides/libdecor.bst`:

```yaml
environment:
  MAXJOBS: '%{max-jobs}'
environment-nocache:
- MAXJOBS

config:
  build-commands:
  - ninja -v -j"${MAXJOBS}" -C _build      # correct
  # - ninja -v -j%{max-jobs} -C _build     # WRONG — inlines the value into the cache key
  # - ninja -v -j${JOBS} -C _build         # WRONG — ${JOBS} is unset, ninja exits "invalid -j parameter"
```

For cargo, use `cargo build … --jobs "${MAXJOBS}"`. Alternatively, set
`CARGO_BUILD_JOBS: '%{max-jobs}'` the same way (listed under `environment-nocache:`) and
leave the commands alone.

**cargo ignores `max-jobs` entirely.** It doesn't read `JOBS`, `LTOJOBS` or the plugins'
`MAKEFLAGS: -jN`, and without `--jobs` it runs one job per logical CPU.

- **No job limit.** As of 2026-10-31, eight elements (six since niri and xwayland-satellite
  were removed, #1567) call `cargo build` with no `--jobs`
  and no `CARGO_BUILD_JOBS` (`grep -rl 'cargo build' elements`;
  `grep -rn 'MAXJOBS\|CARGO_BUILD_JOBS' elements` is empty):
  - `core/sudo-rs.bst`
  - `core/uutils-coreutils.bst`
  - `desktop/greetd.bst`
  - `desktop/scx-loader.bst`
  - `desktop/scx-scheds.bst`
  - `desktop/presence-bridge.bst`
- **`$(nproc)`.** `dev/qemu.bst`
  (`make-args: -j$(nproc)`).
- **Inline `%{max-jobs}`.** None: `grep -rn 'max-jobs' elements` finds only libdecor's
  nocache `LTOJOBS`.

## Zig Projects

Zig has no lockfile BST can consume and no BST source kind understands `build.zig.zon`.
Every Zig element therefore pins the whole dependency graph as one `kind: remote` source
per tarball, staged into `zig-deps/`, and calls `zig fetch` on each in `build-commands` to
populate a `ZIG_GLOBAL_CACHE_DIR` the offline sandbox builds against. `elements/desktop/`
has two: `ghostty.bst` (large) and `falcond.bst` (small). `seance.bst`, also large, was the
third until seance left the image (#1868); the lessons below came from writing it.

**The dep list is generated, never hand-written.** `mise/lib/zig_zon.py` holds the shared
resolver; `mise/tasks/ghostty-update` supplies only the version/URL policy. It
takes `-- --regenerate` to re-resolve at the currently pinned version, which is how you test
a resolver change without bumping anything.

### Four things the resolver has to get right

Each was a real failure while writing `seance.bst` (#956), and each is silent if missed.

- **Walk the transitive closure, not just the tarball's zon files.** A fetched dep carries
  its own `build.zig.zon` and Zig fetches *that* too. ghostty.bst's `zigimg` and `uucode`
  entries come from vaxis, which is itself a downloaded tarball — they were hand-added
  because the old updater only parsed one zon. `resolve_closure()` unpacks every dep and
  re-scans breadth-first.
- **`git+https://` deps are a different URL shape and are trivially missed.** vaxis declares
  zigimg, uucode and libvaxis as `git+https://github.com/<owner>/<repo>#<sha>`, which does
  not match an `https?://` regex at all — three deps silently absent. Rewrite them to the
  forge's `/archive/<sha>.tar.gz`. Do **not** hand-place git deps under
  `$ZIG_GLOBAL_CACHE_DIR/p/<hash>`: on Zig 0.16 that entry is ignored and the dep is
  re-fetched over the network (which fails offline). `zig fetch <local-tarball>` produces an
  entry `zig build` accepts for a git dep — see `falcond.bst`'s comment, same conclusion.
- **Strip `//` comment lines before matching.** ghostty's `example/*/build.zig.zon` each
  carry a commented-out `//     .url = ".../archive/COMMIT.tar.gz"` template. Treated as a
  dep it is an immediate 404.
- **Check whether BST actually strips the source tarball.** `kind: tar`'s default
  `base-dir: '*'` only strips when exactly one top-level member matches. seance's release
  tarball also contained a `./` entry, so nothing was stripped and the project landed one
  directory down — `zig fetch` failed with `no build.zig file found, in the current
  directory or any parent directories`. Fix was an explicit `base-dir: 'seance-*'`, not a
  `cd` in every command. Symptom is identical to falcond's genuinely-nested layout, so check
  the tarball (`tar tzf … | awk -F/ '{print $1}' | sort -u`) before assuming which it is.

**A dep on a new host ships an unaliased URL, and only CI notices.** `apply_alias()` passes
a URL through unchanged when no `URL_ALIASES` prefix matches. ghostty 1.4.0 (#1435,
2026-10-28) added `xcode-frameworks` from `https://code.hexops.org/`, the tracker wrote it
into `ghostty.bst` verbatim, and `build-changed` died at "Resolving elements" with
`[unaliased-url]` (fatal in `project.conf`). The fix is three edits, kept in sync: an
alias in `include/aliases.yml` (`hexops_files`), the matching prefix in
`mise/lib/zig_zon.py`'s `URL_ALIASES`, and the one URL in the element (or rerun the
updater with `-- --regenerate`). Before merging any Zig tracker PR,
`grep -n 'url: https' elements/desktop/ghostty.bst` should print nothing.
Land the alias in its **own PR first**. `build-changed` skips the build for any diff that
touches `include/aliases.yml` (it treats that as a project-wide input), so a tracker PR
carrying both the alias and the version bump goes green without building the new version.
After the alias PR merges, merge `main` into the tracker branch. That leaves only the
element in its diff, and `build-changed` builds it.

A regenerating updater must also preserve non-dep sources: `extract_source_blocks(text,
"patch")` carries `kind: patch` entries (and the comment block above them) across a
regeneration. Without it, a ghostty bump would have silently dropped the
`allow-shlib-undefined` patch ghostty.bst carried until 1.4.0 (#1435).

### Zig 0.16 covers fdsdk 26.08's glibc; Zig 0.15 does not

`ghostty.bst` carried `allow-shlib-undefined.patch` until ghostty 1.4.0 (#1435) because Zig 0.15.2's abilists stop at
glibc 2.42 while fdsdk 26.08 ships 2.44, so `ld.lld` refuses the link against fdsdk
libraries referencing newer symbols (#305). That patch is **not** needed on
`desktop/zig-0.16.bst`:

- Zig 0.16.0's `lib/libc/glibc/abilists` lists 56 versions, max **2.43.0**.
- Every library the GTK stack exposes tops out at **`GLIBC_2.43`** — checked with `nm -D
  --with-symbol-versions` on a booted image: `libgtk-4.so.1`, `libglib-2.0.so.0` and
  `libgraphene-1.0.so.0` are 2.43; everything else (adwaita, X11, wayland, EGL, GL,
  fontconfig, freetype, harfbuzz, pango, cairo, libnotify) is ≤ 2.38.

So a Zig 0.16 element needs no workaround. ghostty 1.4.0 requires Zig 0.17.0, so
`desktop/zig.bst` moved to 0.17.0 and the patch was dropped in the same PR (#1435). The
patch no longer applied anyway: 1.4.0 rewrote the context in `src/build/GhosttyExe.zig`,
and `build-changed` failed on `Hunk #1 FAILED at 28`. If a ghostty bump fails on a carried
patch, check `minimum_zig_version` in its `build.zig.zon` before rebasing the patch,
because the version jump may be the change that retires it. Re-run the `nm -D` check after an fdsdk bump
rather than assuming it still holds.

**Do not silence the resulting `zig cannot build new glibc version 2.44.0; providing
instead 2.43.0` line with `-Dtarget=native-native-gnu.2.43`.** It is only a warning, and
naming an explicit glibc version makes the target non-native — at which point Zig uses its
own bundled libc headers and stops searching `/usr/include` at all. seance's build then
died in translate-c with `/usr/include/gtk-4.0/gdk/x11/gdkx.h:29:10: fatal error:
'X11/Xlib.h' not found`, because `x11.pc` carries no `-I` of its own and the header only
ever came from the default system include path. The warning is the correct outcome: Zig
picks the highest ABI it knows, and everything in the graph fits inside it.

To read the abilists table yourself (the format is a `u8` lib count, NUL-terminated lib
names, a `u8` version count, then 3-byte version triples):

```python
d = open("lib/libc/glibc/abilists", "rb").read()
off = 1
for _ in range(d[0]):
    off = d.index(0, off) + 1
cnt = d[off]; off += 1
print(max((d[off+3*i], d[off+3*i+1], d[off+3*i+2]) for i in range(cnt)))
```

### `oniguruma.pc` is shipped by `components/jq.bst`

There is no `oniguruma.bst` in fdsdk or gnome-build-meta, and grepping the junctions for
"oniguruma" finds nothing — but `libonig.so.5` is on a booted image all the same.
`components/jq.bst` builds it: jq vendors oniguruma as a `kind: git_module` submodule and
its autotools run installs `libonig.so*`, `usr/bin/onig-config`, the headers, **and**
`%{libdir}/pkgconfig/oniguruma.pc`.

So an element needing system oniguruma depends on `freedesktop-sdk.bst:components/jq.bst`.
seance did, until it left the image (#1868): `build.zig` linked `freetype2`, `harfbuzz` and `oniguruma` itself with
`use_pkg_config = .force`, because libghostty is consumed as a static archive built with
system integration and those libraries are therefore not embedded in it. Without the dep
the build dies late with `thread N panic: pkg-config failed for library oniguruma` — note
that Zig panics on a *missing* `.pc` even at the default `use_pkg_config = .yes`, so this
is not specific to `.force`.

Generalises: when a library exists on the image but no element seems to own it, search the
SBOM rather than the element tree — `python3 -c "…" < /usr/manifest.json` over the
`modules` list finds the real producer, including submodule-vendored ones.

### A `linuxdeploy-plugin-gtk` AppImage always runs on XWayland

Found while packaging seance (#956; seance left the image in #1868), which krytis built
from source instead of shipping upstream's AppImage. That AppImage is produced by
`linuxdeploy-plugin-gtk`, whose AppRun hook contains an unconditional
`export GDK_BACKEND=x11`. It overrides whatever the caller sets, so the AppImage always
runs on XWayland — there is no environment-variable workaround from outside it. seance's
own `build.zig` linked both `x11` and `wayland-client`; a source build ran natively on
Wayland. Verified on a live niri session (before #1567): the AppImage's window
reported `xwayland-satellite`'s pid to `niri msg --json windows`, the source build reported its own
with `app_id=com.seance.app`. Generalises to any `linuxdeploy-plugin-gtk` AppImage.

## Python Projects (`kind: pyproject`)

*Source: `desktop/solaar.bst`, `deps/python3-evdev.bst`, `deps/python3-pyudev.bst` (#1220);
`dev/virt-firmware.bst` is the older example.*

The pattern is fdsdk's own (`components/python3-psutil.bst`): `kind: pyproject`,
`build-depends: freedesktop-sdk.bst:public-stacks/buildsystem-python-setuptools.bst` (or
`-flit`/`-hatchling`/`-poetry`/`-meson`, matching the project's `[build-system]`),
`depends: freedesktop-sdk.bst:components/python3.bst`, and a `git_repo` source. The plugin
builds a wheel without build isolation and installs it under `%{install-root}`.

- **`install_requires` is not resolved.** Nothing reads it; the wheel installs whether its
  requirements exist or not, and a missing one fails at import time in the image. Declare
  what the code actually imports, not what `setup.py` lists. Solaar's list includes
  `python-xlib`, `dbus-python` and `pycairo`, which its library path never imports, and
  misses the GI typelib it does need (`gi.require_version("Gdk", "3.0")` →
  `gnome-build-meta.bst:sdk/gtk+-3.bst`). Grep for top-level `import`s and
  `require_version`, then follow the modules your consumer imports.
- **`pkg_resources` is gone since setuptools 82.** The SDK's setuptools is 83, so a
  `setup.py` that still imports it fails at build time. Patch it to `importlib.metadata` (or
  `packaging`), and check whether the project's newer releases already did. Compare parsed
  versions, not strings: zirconium-hawaii's python-xlib patch (`316723c9`) asserts
  `setuptools_version >= '30.3.0'` on two strings, and `'100.0'` sorts below that.
- **A C extension needs no extra build deps for Linux UAPI headers.** python-evdev's
  `setup.py` generates `ecodes.c` from `/usr/include/linux/input*.h`. Those come from
  `bootstrap/linux-headers.bst`, which `bootstrap/glibc.bst` carries as a runtime dep, so
  `buildsystem-python-setuptools.bst` (which includes `gcc.bst`) already stages them.
- **Delete installed files by appending, not overriding.** `config: install-commands: (>):`
  runs after the plugin's own install, so files from `setup.py` `data_files` (Solaar's
  `.desktop` and metainfo) exist to `rm`. A plain `install-commands:` list replaces the
  install; see § Overriding `install-commands` on a buildsystem element.
- **A git tag in a pure-version scheme needs an `exclude:` for pre-releases.** Solaar tags
  `1.1.20` and `1.1.20rc3` alike, so `track: '[0-9]*'` plus `exclude: ['*rc*']`. A dotted
  glob does not help: `track:` is fnmatch, `*` spans `-` and `.`, so `v*.*.*` matches
  `v1.3.0-rc.1` (xdg-utils, #1323 tracked straight to it). Any `track:` without an
  `exclude:` relies on upstream never tagging a pre-release.
- **`bst shell <element>` can't run the import test.** A Python element's runtime closure has
  no `sh` (`Staged artifacts do not provide command 'sh'`). Test imports in the loaded image:
  `podman run --rm localhost/krytis:latest python3 -c 'import …'`.

## Rust / Cargo Projects

### Strategy A: cargo2 source (live Cargo.lock)

Use when you want BST to track the exact crate graph from upstream's Cargo.lock.

```yaml
kind: make    # not kind: cargo2 — cargo2 is a source kind, not an element kind

build-depends:
- freedesktop-sdk.bst:components/rust.bst
- freedesktop-sdk.bst:public-stacks/buildsystem-make.bst
- freedesktop-sdk.bst:components/pkg-config.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  cargo-home: '%{build-root}/.cargo'

config:
  build-commands:
  - |
    export CARGO_HOME="%{cargo-home}"
    cargo build --release --locked --workspace

  install-commands:
  - install -Dm755 target/release/<binary> "%{install-root}%{bindir}/<binary>"
  - "%{install-extra}"

sources:
- kind: tar
  url: alias:owner/<name>/archive/refs/tags/v%{version}.tar.gz
  ref: <sha256>
# cargo2 block below — GENERATED, never hand-written
- kind: cargo2
  url: crates:crates
  ref:
  - kind: registry
    name: ...
```

**cargo2 sources are generated from Cargo.lock**, not written by hand. `bst source
track` does it: the cargo2 plugin sets `BST_REQUIRES_PREVIOUS_SOURCES_TRACK`, so
tracking stages every source above it (git ref already moved, `kind: patch` sources
applied) and rebuilds the `ref:` list from that tree's `Cargo.lock` in the same pass.
A new element can ship the cargo2 source with no `ref:` at all and let the first
track fill it in (`desktop/presence-bridge.bst`, #1152: the tracked list was
byte-identical to the script's output). The script is for a `Cargo.lock` outside the
element, e.g. `mise run greetd-relock` writing a lock bump before its patch exists:

```bash
python3 files/scripts/generate_cargo_sources.py /path/to/Cargo.lock
```

To update after a version bump: `mise run bst -- source track desktop/<name>.bst`.

**`url: crates:crates` is mandatory, and its absence is legal upstream.** The
cargo2 plugin defaults to `https://static.crates.io/crates/` when `url:` is
omitted, and `generate_cargo_sources.py` does not emit the line. krytis lists
`unaliased-url` under `project.conf` `fatal-warnings:`, so a cargo2 block
without it is fatal here while being perfectly valid in a sibling project (both
zirconium-hawaii Rust elements omit it). It fails at `bst show`'s **resolve**
stage, not at load — a YAML-parse or reference-only check passes clean:

```
[unaliased-url]: cargo2 source at gaming/inputplumber.bst [line 8 column 2]:
  Use of unaliased source download URL: https://static.crates.io/crates/
```

Precedents to copy: `core/bootc.bst`, `desktop/greetd.bst`.

**A git dependency in `Cargo.lock` needs `git-mirrors:` and an aliased `repo:`.**
`url: crates:crates` only aliases the registry entries. A `kind: git` entry in the `ref:`
list carries its own `repo:`, and the cargo2 plugin (buildstream-plugins-community 2.4.0,
`cargo2.py` `configure()`) marks that string as a download URL **verbatim**, before any
mapping. So `repo: https://github.com/...` is fatal `[unaliased-url]` at resolve, naming the
repo (`Use of unaliased source download URL: https://github.com/bilelmoussaoui/ashpd`),
even with `git-mirrors:` set. `git-mirrors:` matters at track time: `bst source track`
writes each git entry's `repo:` through it, so with the mapping in place the tracked ref
comes out as `repo: github:<owner>/<repo>`. Without it the tracker writes the raw URL.
Both pieces are needed:

```yaml
- kind: cargo2
  url: crates:crates
  git-mirrors:
    https://github.com/: "github:"
  ref:
  - kind: git
    repo: github:bilelmoussaoui/ashpd   # not https://github.com/...
```

The problem first shows up when an upstream switches a crate to a git pin, so a tracker PR
that was fine for weeks can start failing on it. oo7 main did this with `ashpd` (#1408,
2026-10-30): adding `git-mirrors:` alone still failed CI, and rewriting the existing
`repo:` fixed it. `core/bootc.bst` (`repo: github:bootc-dev/bcvk`) is the precedent.

### Strategy B: upstream vendored-dependencies tarball

Use when the upstream project publishes an official vendored tarball alongside each release (niri was the krytis example until #1567). Avoids the cargo2 plugin entirely and keeps the element short.

```yaml
kind: make

build-depends:
- freedesktop-sdk.bst:components/rust.bst
- freedesktop-sdk.bst:public-stacks/buildsystem-make.bst
- freedesktop-sdk.bst:components/pkg-config.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  cargo-home: '%{build-root}/.cargo'

config:
  build-commands:
  - |
    mkdir -p .cargo
    cat > .cargo/config.toml <<'EOF'
    [source.crates-io]
    replace-with = "vendored-sources"

    # Add a stanza like this for each git dep that bypasses crates.io:
    [source."git+https://github.com/Example/repo.git?rev=<sha>"]
    git = "https://github.com/Example/repo.git"
    rev = "<sha>"
    replace-with = "vendored-sources"

    [source.vendored-sources]
    directory = "vendor"
    EOF
  - |
    export CARGO_HOME="%{cargo-home}"
    export CARGO_NET_OFFLINE=true
    cargo build --release --frozen --locked

  install-commands:
  - install -Dm755 target/release/<binary> "%{install-root}%{bindir}/<binary>"
  - "%{install-extra}"

sources:
- kind: tar
  url: github_files:owner/repo/archive/refs/tags/v<ver>.tar.gz
  ref: <sha256>
- kind: tar
  url: github_files:owner/repo/releases/download/v<ver>/<name>-<ver>-vendored-dependencies.tar.xz
  base-dir: ""   # vendored tarball extracts directly to vendor/ with no wrapping dir
  ref: <sha256>
```

The vendored tarball extracts into `vendor/` inside the source directory. Check the upstream Cargo.lock for `git+` entries — each one needs its own `[source."git+..."]` stanza in `.cargo/config.toml`.

#### Git dep stanzas drift between releases (niri / Smithay)

When a project's `Cargo.lock` pins a dependency via `git+https://` (e.g. niri pinning Smithay at a specific rev), the rev appears **twice** in the BST element's `build-commands` heredoc — once in the TOML section key and once in the `rev =` value:

```toml
[source."git+https://github.com/Smithay/smithay.git?rev=<sha>"]
git = "https://github.com/Smithay/smithay.git"
rev = "<sha>"
replace-with = "vendored-sources"
```

This rev can change between upstream releases. If you bump the version manually, extract the new `Cargo.lock` from the source tarball and grep for the Smithay rev:

```bash
tar -xzf src.tar.gz --wildcards "*/Cargo.lock" -O | grep -oP '(?<=\?rev=)[^#]+'
```

Update both occurrences in the element. (niri's `niri-update` task, removed in #1567, did this automatically; a new element in this shape needs the same in its update task.)

### `buildsystem-make.bst` is required for all Rust elements — missing it silently breaks linking

Symptom: build succeeds through `cargo build` but then fails with:

```
posix_spawn failed: No such file or directory
```

Cause: `buildsystem-make.bst` provides the system linker (`ld` / `lld`) that clang invokes after compiling. If only `runtime-minimal.bst` is in `build-depends`, the sandbox has no linker binary and the spawn fails. The skeleton above already includes `buildsystem-make.bst`; this bites when you omit it while simplifying `build-depends`.

Fix: ensure `freedesktop-sdk.bst:public-stacks/buildsystem-make.bst` is in `build-depends`, not just `depends`.

### C library deps and Mesa

C libraries needed at runtime go in `depends` — BST stages `depends` items at build time too, so headers and pkgconfig files are available to the compiler. Mesa is an exception: always list it in **both** `build-depends` and `depends`:

```yaml
build-depends:
- freedesktop-sdk.bst:extensions/mesa/mesa.bst   # GL headers + pkgconfig

depends:
- freedesktop-sdk.bst:extensions/mesa/mesa.bst   # GL libraries at runtime
```

Mesa installs pkgconfig files under a non-standard path. Add to the build env explicitly:

```yaml
variables:
  mesa-gl-dir: '%{libdir}/GL/default/lib'

config:
  build-commands:
  - |
    export PKG_CONFIG_PATH="%{mesa-gl-dir}/pkgconfig:${PKG_CONFIG_PATH:-}"
    export LIBRARY_PATH="%{mesa-gl-dir}:${LIBRARY_PATH:-}"
    export LD_LIBRARY_PATH="%{mesa-gl-dir}:${LD_LIBRARY_PATH:-}"
    cargo build ...
```

**Audit candidate, not a blind swap: `components/mesa-headers.bst` instead of the full
`extensions/mesa/mesa.bst` in `build-depends`.** *Source: zirconium-hawaii `3b5af5d` —
"mesa-headers is good enough for the build, we don't need full fat mesa".* zirconium
dropped the full mesa extension from `build-depends` (keeping it only in `depends` for
runtime linking) across 7 elements that already also had `mesa-headers.bst`, cutting build
sandbox size/time with no behavior change. Krytis's `desktop/cage.bst`,
`desktop/wlroots.bst` and `desktop/noctalia-greeter.bst` all still follow the "always both"
rule above and build-depend on the full extension. Three of them (`cage`, `wlroots`,
`noctalia-greeter`) *also* build-depend on `components/mesa-headers.bst` — but as an
**addition, not a substitution**: mesa-headers is what reinstates `egl.pc`/`glesv2.pc`/
`gl.pc` at the standard `%{libdir}/pkgconfig` so wlroots can build `-Drenderers=gles2`
(`e3edc13`, for umbrielfx). Do not read those three as a completed swap. **Do not apply
the swap as a blanket change either** — the rule above exists precisely because a
header-only assumption already broke once in this file (`wlroots.bst`'s own
`libdrm.pc`/`dependency('libdrm')` comment, and the `buildsystem-make.bst` linker case just
above): some configure/build steps genuinely need real `.so`/`.pc` presence that headers
alone don't provide. Worth a per-element spot-check swapping to `mesa-headers.bst` in
`build-depends` and confirming the build still passes, not a mechanical find-and-replace.

**Runtime: mesa libs are not findable by default.** Mesa installs under `%{libdir}/GL/default/lib/` — a path the dynamic linker does not search. Two things are required in the image:

1. Add `freedesktop-sdk.bst:vm/mesa-default.bst` to the desktop stack. This installs `/etc/ld.so.conf.d/00_mesa.conf` pointing at the GL/default path.

2. Run `ldconfig` in `oci/krytis/image.bst` after all packages are staged. The `-f` target
   must be a build-only config carrying an **absolute** include, written and deleted in the
   same command — `-f /layer/etc/ld.so.conf` is a silent no-op in the sandbox (§ `ldconfig
   -r <root>` in the BST sandbox needs a build-only config file):

```yaml
- |
  printf 'include /etc/ld.so.conf.d/*.conf\n' > /layer/etc/ld.so.conf.build
  ldconfig -r /layer -f /etc/ld.so.conf.build
  rm /layer/etc/ld.so.conf.build
```

Without both, any binary linking against `libgbm`, `libEGL`, etc. fails at runtime with "cannot open shared object file". Mesa's DRI drivers and GBM backend modules have the GL/default prefix baked in at compile time, so `LIBGL_DRIVERS_PATH`/`GBM_BACKENDS_PATH` are not needed separately.

**Never install a real directory at a `GL/` extension path from a layer.** Several paths
under `%{libdir}/GL/` are symlinks into Mesa's own extension tree (e.g.
`GL/glvnd/egl_vendor.d -> ../default/glvnd/egl_vendor.d`). A layer that installs a real
directory at one of those paths shadows the symlink at OCI compose/merge time and evicts
the files behind it — dakota lost `50_mesa.json` (and with it the llvmpipe fallback) this
way by installing a vendor EGL ICD to `%{libdir}/GL/glvnd/egl_vendor.d/`. Vendor ICDs
belong in `/etc/glvnd/egl_vendor.d` instead — fdsdk's libglvnd only searches `/etc/glvnd`
and the GL extension dir, never `/usr/share/glvnd`. The same shadowing hazard applies to
any path under `GL/`: check with `ls -ld` on a composed image before choosing an install
location there.

**Cargo features for systemd integration:** Rust binaries that integrate with systemd (socket notification, session management) must include `systemd` in the feature list:

```yaml
cargo build ... --features "dbus xdp-gnome-screencast systemd"
```

niri (removed in #1567) built without `--features systemd` warned at startup and could not notify systemd of readiness.

Other Rust elements that link against C libraries need the library in both `build-depends` and `depends`:

```yaml
build-depends:
- freedesktop-sdk.bst:components/linux-pam.bst   # for the linker

depends:
- freedesktop-sdk.bst:components/linux-pam.bst   # for the runtime
```

## Kernel: CachyOS Pre-built Package

Krytis uses the CachyOS `linux-cachyos` kernel (BORE-EEVDF scheduler, x86_64_v3 optimised) sourced from the CachyOS v3 pacman repository. The package is a `.pkg.tar.zst` flat tarball; BST fetches it with `kind: remote` and extracts manually because BST2's Python 3.13 does not support zstd in `tarfile` (added in Python 3.14).

**Updating the kernel:**
```bash
mise run kernel-update    # parses cachyos-v3.db, rewrites version/pkgrel/ref in-place
mise run validate         # confirm graph still resolves
```

The `kernel-update` task downloads `cachyos-v3.db` (pacman package database), extracts `linux-cachyos*/desc`, downloads the artifact itself to checksum it, and patches `elements/core/linux-cachyos.bst` with the new version, pkgrel, and SHA256.

### CachyOS rebuilds packages in place, and its `.db` lies about the checksum

`linux-cachyos-7.2.4-3` was tracked and merged on 2026-09-12 at 09:14 (#826) with the `SHA256SUM` its `cachyos-v3.db` advertised. Twenty minutes into cache-warm run 34704347353 the fetch failed:

```
File downloaded from .../linux-cachyos-7.2.4-3-x86_64_v3.pkg.tar.zst has sha256sum
'fe432d84...', not 'a4a2ffea...'!
```

Two independent upstream behaviours combine here, and both break naive version-based tracking:

1. **Same pkgver-pkgrel, new content.** CachyOS rebuilds a package in place rather than bumping `pkgrel`. `7.2.4-3` was re-uploaded (`last-modified: Sat, 12 Sep 2026 03:04:17 GMT`) well after it was first pinned.
2. **The `.db` keeps advertising the superseded hash.** Verified against two mirrors — `cdn77.cachyos.org` and `mirror.cachyos.org` both serve `fe432d84...`, while the database still said `a4a2ffea...` hours later. The database is not a reliable source for the checksum; only the artifact is. (`mirror.cachyos.org` has since stopped serving packages; see § CachyOS removes superseded builds from its repo below.)

Consequences for `kernel-update`, both now fixed:

- It compared **version only**, so an in-place rebuild reported `Already up to date` against a pin that could no longer be fetched. It now compares the `ref` too.
- It pinned the **database's** `SHA256SUM`. It now downloads the artifact, hashes it, warns loudly when the two disagree, and pins what the mirror actually serves.

**The general rule for `kind: remote` sources: pin what the server sends, not what its index claims it will send.** Any upstream that rebuilds in place defeats a version-equality staleness check — the content hash is the only honest signal. Worth checking wherever a `*-update` task derives a ref from a metadata file rather than from the bytes it describes.

### CachyOS removes superseded builds from its repo

`repo/x86_64_v3/cachyos-v3/` is a plain pacman repo: it holds **only the newest build** of each package. When `7.3.0-3` landed (db `%BUILDDATE%` 2026-10-22 17:29Z), `7.3.0-2` and the `7.2.11-1` on `main` both started returning `404 NoSuchKey` from cdn77's `cachyos-eu` bucket. PR #1387 was committed at 18:33Z with the already-superseded `7.3.0-2` and failed its own CI build on the 404. The tracker's cooldown (12h to ready, 24h to an automatic merge) makes this the normal case for any element pinned to a fast-moving rolling repo, not an edge case: the pin usually goes stale before merge, and every pin goes stale eventually.

Superseded builds move to `https://archive.cachyos.org/archive/cachyos-v3/` **byte-identical** (both pins above hashed to their `ref`), but only *after* being superseded — the current build is not there. So neither host works alone. The fix is a BuildStream mirror on a dedicated alias (`include/aliases.yml`):

```yaml
aliases:
  cachyos_v3: https://cdn77.cachyos.org/repo/x86_64_v3/cachyos-v3/
mirrors:
- name: cachyos-archive
  aliases:
    cachyos_v3:
    - https://archive.cachyos.org/archive/cachyos-v3/
```

- **Mirrors are tried before the alias URI, and any fetch error falls through** (`Project.get_alias_uris` then `Source.__do_fetch` in BuildStream 2.7.0). A superseded pin downloads from the archive. A current pin is not in the archive yet. The archive does **not** 404 for it: it answers HTTP 200 with a 988-byte `text/html` placeholder (measured 2026-10-23, for `7.3.0-3` and for a made-up `9.9.9-1`). BuildStream downloads that page, rejects it on the sha256 (`File downloaded from … has sha256sum …, not …`), and goes on to cdn77. The `ref` never changes.
- **So the miss logs `SUCCESS`.** The HTML download really does succeed, and the checksum check that rejects it runs afterwards, outside the logged activity. A fetch log showing `SUCCESS Fetching https://archive…` immediately followed by `START Fetching https://cdn77…` is that fallthrough, not a double download. If both hosts fail, the error shown is cdn77's, because it is the last one tried.
- **The alias needed its own path prefix.** The archive's layout (`archive/cachyos-v3/`) differs from the repo's (`repo/x86_64_v3/cachyos-v3/`), and a mirror substitutes only the alias prefix, so the old host-root `cachyos:` alias could not be mirrored. Renaming it re-keys `core/linux-cachyos.bst` and its reverse deps: `DownloadableFileSource.get_unique_key` hashes the *aliased* `url`.
- **`mirror.cachyos.org` and `cdn.cachyos.org` are not fallbacks** (as of 2026-10-22): both answer a package URL with HTTP 200 and a ~1 KB "Welcome to our server" HTML page. With BuildStream that turns into a sha256 mismatch, not a 404.
- **The archive is not permanent.** On 2026-10-23 `archive/cachyos-v3/` held three kernels: `7.2.9-2` (2026-10-09), `7.2.11-1` (2026-10-18) and `7.3.0-2` (2026-10-22). That is about two weeks of history. A pin older than that is fetchable only from the bow source cache, so builds with `--pull` keep working and builds without it don't. The mirror covers the tracker's cooldown window and recent pins; it doesn't replace keeping the kernel current.

Verified 2026-10-23 with `mise run bst source fetch` on `7.2.11-1` and `7.3.0-2` (served from the archive) and `7.3.0-3` (archive placeholder rejected, then cdn77), all checksum-clean.

**Package layout:** CachyOS packages install the kernel at `/usr/lib/modules/<kver>/vmlinuz` (already bootc-compatible; no path adjustment needed).

## Multiple Plugin Junction Contexts

When a project's `project.conf` declares plugins via `junction:` AND the same plugin project is also used internally by a sub-junction (e.g. fdsdk and gnome-build-meta both load `buildstream-plugins-community`), BST emits a fatal "loaded in multiple contexts" error.

**Fix:** add a `junctions: internal:` block to `project.conf` listing the junctions that are shared:

```yaml
junctions:
  internal:
  - plugins/buildstream-plugins.bst
  - plugins/buildstream-plugins-community.bst
```

This tells BST these junctions are intentionally shared/internal so the multiple-context check is suppressed. Every project that layers on top of fdsdk + gnome-build-meta needs this block.

## gnome-build-meta's `recc` option — krytis pins it to `passthrough`

gnome-build-meta routes every compile through [recc](https://gitlab.com/BuildGrid/buildbox/recc). All three files below live in **gnome-build-meta's own tree**, not in this repo: its `include/gcc-for-recc.yml` puts `/usr/recc/bin` first on `PATH`, and `files/recc-wrapper/recc-wrapper` re-execs `recc /usr/bin/<cc>`. The `recc` project option picks the mode, and it defaults to **`remote-execution`** — each compile becomes a REAPI action submitted to buildbox-casd over the sandbox's `/tmp/casd.sock` (`sandbox: remote-apis-socket` in gnome-build-meta's `include/recc.yml`).

**krytis has no remote execution service** (`project.conf` declares artifact/source caches only; bow is CAS+AC), so casd executes each action itself and forks a FUSE stager per compile. With `scheduler.builders: 4` × `build.max-jobs: 4` on an 8-vCPU Blacksmith runner that exhausts the runner's process/thread budget partway through a big element:

```
FAILED: [code=102] .../Source/MediaInfo/Audio/File_Dat.cpp.o
[ERROR] Error while calling `Execute()` on "unix:/tmp/casd.sock": Execution failed:
  execute() threw: … "Error staging "9562…ec6a/387" into "":
  "… [buildboxcommon_fusestager.cpp:116] [system:11],
  errMsg = "error in fork()", errno : Resource temporarily unavailable""
```

That killed `gnome-build-meta.bst:core-deps/libmediainfo.bst` (526 ninja edges, a `build-depends` of `core-deps/localsearch.bst`) in both the 2026-08-28 cache-warm and the 2026-08-29 publish run. It is **not** a compiler error — `File_Dat.cpp` compiles fine, and ninja kept the surrounding edges going, which is why the ninja progress lines around it look innocent.

`remote-execution` can never pay off here anyway: recc's action digest covers the compiler binary and `RECC_REMOTE_PLATFORM_chrootRootDigest` (the whole staged dependency tree), and krytis's `x86_64_v3: true` gives it a different gcc and a different sandbox digest than upstream — so gnome-build-meta's action cache cannot hit, and nothing writes results back (`action-cache-enable-update` is set only for `recc == "upload-local-build"`). So `elements/gnome-build-meta.bst` sets:

```yaml
config:
  options:
    recc: passthrough
```

**Switching modes does not move any artifact cache key.** Every `RECC_*` variable is listed in gnome-build-meta's `environment-nocache`, so the option only changes how the compiler is invoked. Verified on `core-deps/libmediainfo.bst`: full key `ec8bd61b3823…` with and without the option, and the element rebuilt from that same key under `passthrough` in 2m51s versus 3m45s under `remote-execution`.

Keep `recc: cache-only` in reserve rather than as the default — it still does an action-cache round trip per compile, which for krytis is a guaranteed miss.

## Recovering the real build log of a FAILED element from CI

GitHub's job log only carries what BuildStream prints on failure: the **last 20 lines** of the build log. Ninja finishes its already-started edges after an edge fails, so those 20 lines are usually unrelated progress and the actual error has scrolled away. Do not try to infer the failure from them.

**The failure message itself eats those 20 lines when the failing command is long.** BuildStream ends the log with `Command '<the whole command>' failed with exitcode N`, quoted in full. A 30-line inline shell loop leaves nothing else in the window. ghostty.bst's zig build retry loop hit this on #1452 and showed only its own echo. When you can't pull the artifact, the fix that needs no credentials is to have an earlier build-command write the logic to a script (`cat > /tmp/x.sh <<'EOF'`), keep the failing command one line long (`sh /tmp/x.sh`), and have the script print its own diagnosis last.

BuildStream caches failed builds as artifacts *and* pushes them, so the full log is retrievable. Take the element's 64-hex key from the `fetch needed <key> <element>` line near the top of the run log, then pull and read that artifact ref directly:

```shell
REF=gnome/core-deps-libmediainfo/c709b90abdc7a465ac4a938876be178c1220553cfdd28cb83debdbf80fa7dcff
mise run bst --pull artifact pull "$REF"     # needs BUILDBARN_PULL_TOKEN via fnox/pass-cli
mise run bst artifact log "$REF" > /tmp/build.log
```

The artifact-ref form is `<project-name>/<element-path-with-slashes-as-dashes>/<full-key>` — `gnome` for gnome-build-meta, `freedesktop-sdk` for fdsdk, `krytis` for our own. Passing the element name instead (`bst artifact log gnome-build-meta.bst:core-deps/libmediainfo.bst`) only works when the *current* checkout resolves to the same key; a junction bump or a stale `elements/freedesktop-sdk.bst` ref will silently compute a different key and report "is not cached".

**"is not cached" from `artifact log` describes the local cache only.** `artifact log` never contacts a remote, and `mise run bst --pull artifact log …` does not change that — the `--pull` wires the remote into the config, but only `pull`/`build` use it. #1108 recorded `gnome/core-deps-systemd-base/86bc8fb7…` as "cached nowhere" on that basis; `bst --pull artifact pull --deps none <element>` then fetched the same key from bow in two seconds. Pull first, then read the log.

## Remote cache declarations in `project.conf` are project-scoped

An `artifacts:`/`source-caches:` entry in your own `project.conf` governs *your*
project's elements. An element resolved through a junction is an element of the
junctioned project and uses **that** project's cache configuration. The
mechanism is `_resolve_specs_for_project` in `buildstream/_context.py`: for each
loaded project it takes the user config's remotes (CLI > per-project override >
global) and appends *that project's own* `project.conf` remotes. The toplevel
project's list is never inherited downward. zirconium-hawaii `f833afe` removed
its `gbm.gnome.org` entries on that reasoning: a top-level declaration "will
never have any artifacts from [this project] cached" and is useful only "for the
junctions that already have it patched in".

**That is BuildStream ≤ 2.7 behaviour; 2.8.0 reverses it.** In the 2.8.0 wheel,
`_resolve_specs_for_project` walks `project.junction` upward and *prepends*
every parent project's `project.conf` remotes to the junctioned project's own
list, so a toplevel entry is now consulted for every junctioned element too. The
2.7.0 wheel has no such loop (both read 2026-10-31 with `pip download --no-deps
buildstream==<v>`). zirconium-hawaii `d459758` deleted its
patches that added a cache to fdsdk/fdsdk-extra `project.conf` for exactly this
reason ("buildstream 2.8.0 … automatically includes the host project's CAS
server configs in any junctions").

Krytis moved from 2.7.0 to 2.8.2 (`uv.lock`) on 2026-12-04, because gnome-build-meta's
`project.conf` started requiring 2.8 (#1893). The `bst artifact pull --deps none` probe
below printed the same remote list per project under both versions for all three
rows of #942's table. Krytis declares no remote in its own `project.conf`, so there is
nothing to hand down. The table still holds. It changes only when krytis adds an
entry, and then the gbm/fdsdk rows gain it. The ref-namespace filter (next paragraphs)
does not change, so a foreign cache still serves nothing for `krytis/…` refs. What 2.8
adds is the option of declaring one cache for every junction from the toplevel.
The bump also left every cache key alone: `bst show --deps all --format
'%{name} %{key}' oci/krytis/image.bst` printed all 935 keys byte-identical under
both versions.

**krytis dropped both gbm entries on measured evidence (#942).** The cheap way
to see the scoping is `bst artifact pull --deps none <element>`: its heading
prints each loaded project's remote list *with the `project.conf` line every
spec came from*, and the `pull:` lines name every remote actually queried.
Measured on 508fc30, one element per project:

| element | project | remotes queried before | after |
|---|---|---|---|
| `core/gum.bst` | krytis | gbm, projectbluefin | projectbluefin |
| `freedesktop-sdk.bst:components/expat.bst` | freedesktop-sdk | cache.freedesktop-sdk.io | unchanged |
| `gnome-build-meta.bst:sdk/glib.bst` | gnome | gbm | unchanged |

fdsdk's elements never saw krytis's gbm entry at all, and gbm's elements keep
reaching gbm afterwards — because **gnome-build-meta declares
`https://gbm.gnome.org:11003` in its own `project.conf`** (line 11/19 at the
pinned ref). That is the generalisable check: before deleting a
redundant-looking cache entry, read the junctioned project's `project.conf`. If
it declares the cache itself, your top-level copy is redundant; if it does not,
your copy is the only thing pointing its elements at that cache and deleting it
is a regression.

**A second filter decides what the scoping rule leaves open: the ref
namespace.**
Artifact refs are `<project-name>/<element-path>/<key>`
(`_compose_artifact_name` in `buildstream/element.py`), so an entry in krytis's
`project.conf` — already narrowed by the scoping rule to krytis's own elements
— can only ever hit if that remote already holds `krytis/…` refs. That is what
removed `https://cache.projectbluefin.io:11001` (#954): no junctioned project
declares it, so the scoping rule said nothing either way, but it is dakota's
cache and dakota's `project.conf` sets `name: bluefin`.

Probe a remote by ref to test this directly — it also distinguishes "holds
nothing for us" from "is down". An `ArtifactProject` carries no `project.conf`
specs (`buildstream/_artifactproject.py`), so a bare-ref pull is served by user
config alone:

```shell
# /tmp/bluefin-only.conf:
#   artifacts:
#     override-project-caches: true
#     servers:
#     - url: https://cache.projectbluefin.io:11001
BST_FLAGS_OVERRIDE="--no-interactive --config /tmp/bluefin-only.conf" \
  mise run bst artifact pull freedesktop-sdk/components-expat/<baseline-key>
```

Against projectbluefin that fdsdk ref pulled clean (`INFO Pulled artifact
48463f3d`), while `krytis/core-gum/…` and `krytis/oci-krytis-stack/…` both
reported "does not have artifact cached" — a live remote in the wrong
namespace. Take the fdsdk baseline key from `bst show -o x86_64_v3 false`;
krytis's own `x86_64_v3=true` keys match nothing public. Note the fdsdk content
such a cache does hold is still unreachable from krytis's `project.conf` twice
over: scoping sends fdsdk elements to fdsdk's own remote, and the `x86_64_v3`
key divergence would miss anyway (`ci-runner.md` § Why every freedesktop-sdk
artifact pull missed).

With both entries gone, krytis's `project.conf` declares no remote at all and a
`pull` on a krytis element contacts nothing (`Pull Queue: processed 0, skipped
1` with zero `Pulling artifact` lines). bow via user config
(`mise run bst --push`/`--pull`, `cache-warm.yml`) is the only remote that can
hold matching krytis keys.

Removing a remote cannot change build output: remote specs are not cache-key
inputs. `bst show --format '%{name} %{full-key}' oci/krytis/stack.bst` returned
all 905 keys byte-identical across both deletions (#942, #954), so no rebuild
and no image change follows from either.

**Keys compare across commits since #2065.** Before it, the image version was baked into
`core/os-release.bst`, so any commit that touched an image input moved the keys of
`core/os-release.bst`, `core/initramfs.bst` and `oci/krytis/stack.bst`, even a
comment-only `.bst` edit. Expect that noise when one side of a comparison is older.

**Splitting a stack reorders what it stages, even with the same elements.** BuildStream
sorts each element's dependencies: by dependency first, then build before runtime, then
by name. The order in the `.bst` file is ignored. Splitting `stacks/base-initramfs.bst`
out of `stacks/base-system.bst` (#2069) moved 57 of the 333 elements in
`core/initramfs.bst`'s sandbox; naming the new stack `stacks/initramfs.bst` moved 94,
because that sorts after `stacks/bootc.bst`. Order decides which element wins a file two
of them ship, so compare the built images with `mise run oci-layer-diff`, not only the
element lists.

**The apparent contradiction with `ci-runner.md` § Why every freedesktop-sdk
artifact pull missed is resolved, not open.** That entry records
`bst build -o x86_64_v3 false core/gum.bst` "against `gbm.gnome.org:11003`
alone" pulling 16 FDSDK artifacts, which looked like a top-level declaration
serving junctioned elements. It was not: those tests configured the remote
through a hand-written `--config` user-config file, and the user config's
top-level `artifacts:`/`source-caches:` list applies to **every** project, not
just the toplevel one. User config is global; `project.conf` is project-scoped.
That asymmetry is also why `mise/tasks/bst --push/--pull` and `cache-warm.yml`
can reach bow for fdsdk and gbm elements while `project.conf` never could.

## A cached failed artifact is replayed, not rebuilt — build with `--retry-failed`

A failed build is a normal artifact: BuildStream caches it under the element's ordinary cache key and pushes it to bow like a successful one. Every later run then *pulls the failure and re-reports it*, with no build attempt at all:

```
[--:--:--][c709b90a][   build:gnome-build-meta.bst:core-deps/libmediainfo.bst] START   …
[00:00:00][c709b90a][   build:gnome-build-meta.bst:core-deps/libmediainfo.bst] FAILURE Command failed
```

**`[00:00:00]` is the tell.** The printed "last 20 lines" and the timings inside them belong to the *original* build, which can be days old — the 2026-08-29 publish failure replayed a log dated `21:58:19` on 2026-08-28. Two ways to be misled: believing the failure was freshly reproduced, and concluding that a fix "did not work" when in fact it was never exercised.

Consequence: **any fix that does not move the element's cache key cannot prove itself while the poisoned entry is in the shared cache**, and single Buildbarn action-cache entries are not conveniently deletable. So `mise/tasks/load-image` and `cache-warm.yml` both pass `bst build --retry-failed`, which rebuilds elements whose cached artifact is a failed build. `bst artifact delete <ref>` only clears the *local* CAS; it does not help CI.

## BST inside a composefs root

bubblewrap + user namespaces work inside a bootc composefs-mounted root without any sysctl override. Verified by running `mise load-image --container` inside a booted Krytis VM. No `kernel.unprivileged_userns_clone` drop-in is needed.

## `overlap-whitelist` permits an overlap; staging order picks the winner

When a new element installs files to paths already owned by an upstream element (e.g. uutils-coreutils overwriting GNU coreutils bins), BST errors at assembly time unless every overlapping path appears in `overlap-whitelist`:

```yaml
public:
  bst:
    overlap-whitelist:
    - /usr/bin/[
    - /usr/bin/cat
    - /usr/bin/ls
    # ... one entry per file that overlaps
```

**Glob patterns work** in `overlap-whitelist` — `*` and `**` are both supported:
```yaml
overlap-whitelist:
  - '/usr/lib/x86_64-linux-gnu/GL/default/lib/dri/*_drv_video.so'  # all VA-API drivers
  - '**/*'  # used in oci/krytis/runtime.bst to whitelist all compose output
```

**That is all the whitelist does. It does not decide whose copy survives.** A
compose keeps whichever element stages *last*, and staging order follows
dependency order — so an element that deliberately shadows a file must take a
runtime `depends:` on the element owning the stock copy. Without that edge the
shadow wins only incidentally, and it flips the moment a junction reshuffles its
stacks: whitelist still complete, build still green, file silently reverted.

dakota `42af692` is the demonstration. fdsdk 26.08 moved GNU coreutils out of
`public-stacks/runtime-minimal.bst`; GNU coreutils then staged *after* uutils and
uutils' plain-name `/usr/bin/*` symlinks stopped shipping, with a correct
whitelist and no error. The fix was three one-line `depends:` additions —
uutils → `bootstrap/coreutils.bst`, sudo-rs → `vm/config/sudo.bst`, their
`common.bst` → `components/containers-common.bst` — each annotated "a compose
keeps whichever element stages last, so depend on it to stage first and let X
win".

krytis exposure, re-checked in this tree:

- **`elements/config/u2f-config.bst` is unpinned.** It whitelists
  `/etc/pam.d/{system-auth,password-auth}` (lines 64-68) and its only `depends:`
  is `core/pam-u2f.bst` (lines 61-62); `core/pam-u2f.bst` depends on
  `runtime-gnu.bst` + `components/systemd-libs.bst` and carries
  `components/linux-pam.bst` in **build-depends only** (lines 3-11). Nothing in
  the runtime graph puts krytis's PAM stacks after the element that installs the
  stock ones, so shipping them is ordering luck. Add
  `freedesktop-sdk.bst:components/linux-pam.bst` to `u2f-config.bst`'s `depends:`.
- **`elements/core/uutils-coreutils.bst` is safe by accident.** Its `depends:` is
  `freedesktop-sdk.bst:public-stacks/runtime-gnu.bst` alone — and runtime-gnu *is*
  `runtime-minimal` + `bash` + `coreutils` (§ `kind: manual` sandbox commands need
  `runtime-gnu.bst`), so the GNU copy is a transitive runtime dep and stages
  first. dakota's explicit `bootstrap/coreutils.bst` edge is that same guarantee
  written down, instead of inherited from a stack that upstream is free to re-cut.

Add the `depends:` in the same commit as the whitelist, with the reason in a
comment. A whitelist on its own documents that a collision is expected; it
documents nothing about who is meant to win.

**uutils-coreutils pattern** (additive, not a junction override): fdsdk has no `components/coreutils.bst` — only a bootstrap-chain `bootstrap/coreutils.bst` that cannot be overridden. uutils is added as a new `elements/core/uutils-coreutils.bst` that layers on top.

- Multicall binary installed at `/usr/bin/uutils-coreutils`.
- Two symlinks per utility: `uutils-<prog>` (always) and `<prog>` (plain-name, for replacing the GNU bin) — except **cp, mv, rm**, which stay on GNU. Ubuntu's [2026-04-22 rust-coreutils update](https://discourse.ubuntu.com/t/an-update-on-rust-coreutils/80773) counted 8 open TOCTOU issues in those three; its linked query actually counts every Canonical-reported (`reported-canonical`/`reported-canonical-2`) issue labelled cp/df/mv/rm, and three of the 8 (uutils#9750, #9704, #9749) are not races. projectbluefin/common#290 ("keep cp, mv, and rm from GNU coreutils") is dakota adopting the same rule; it closed as *completed* because dakota did it (projectbluefin/dakota#316), not because uutils fixed anything. As of 2026-10-12 all 8 are closed with their fixes in the `0.11.0` tag (checked per commit with `gh api repos/uutils/coreutils/compare/<fix>...<tag>`; the last was uutils#10014 via PR #10545), and Ubuntu 26.10 ships `rust-coreutils 0.12.0-1ubuntu2` with cp/mv/rm from uutils. uutils#14991 (cross-device directory `mv` writes through a symlink planted in the destination; opened 2026-10-01) is open. The decision is #1158.
- `overlap-whitelist` must list every plain-name symlink that collides; cp/mv/rm are excluded from symlinks AND from the whitelist.
- Build flags: `--features feat_os_unix --no-default-features` (no `--locked`; uses `cargo2` source for offline crate registry).
- Update path: `kind: git_repo` with `track:` glob → option A (no mise update task or CI override needed beyond the `track:` matrix entry in `track-bst-sources.yml`).

## `kind: local` source becomes dangling when directory is emptied

Git does not track empty directories. If the last file inside a `files/<name>/` directory is deleted, the directory itself disappears from the working tree. Any element with `- kind: local / path: files/<name>` will then fail at element resolution with:

```
Specified path 'files/<name>' does not exist
```

BST validates `kind: local` paths at resolution time (before any build), so the failure blocks the entire pipeline — not just the affected element.

**Fix:** remove the `kind: local` source block from the element when you delete the last file it referenced. Don't leave the stale source entry expecting git to preserve an empty directory.

**How it happened (#198):** `ebfb813` deleted files/pangolin-cli/pangolin-cli.service, the only file in that directory — so the directory went with it, and neither path exists today. The `kind: local` source in `core/pangolin-cli.bst` was not cleaned up, breaking all full-image builds on `main` until #198 landed.

## Auditing a fdsdk major-version bump for silently-broken element refs (#305, 2026-08-12)

`bst source track`/`bst show` only fail on the FIRST unresolvable reference — fixing errors one `mise validate` run at a time against a major fdsdk bump (25.08 → 26.08beta.3) means dozens of round-trips. Faster: extract every `freedesktop-sdk.bst:<path>.bst` reference repo-wide with `grep -rohP 'freedesktop-sdk\.bst:\K[a-zA-Z0-9_./-]+\.bst' elements/ include/ | sort -u`, then batch-check each path's existence at the target tag via the GitLab API (`.../repository/files/<url-encoded-path>/raw?ref=<tag>`, parallelized) — turns N sequential validate/fix cycles into one grep + one batch check. Applies to any junction, not just fdsdk.

**Five distinct failure shapes found this way, each needing a different fix — don't assume "moved to `_private/`" covers everything:**

1. **Moved to `components/_private/<name>.bst`.** fdsdk's own changelog names most of these ("These elements are now private: ..."), but the list is truncated in some renderings (GitLab's release page; even the raw changelog text can run past a tool's paging limit) — always fetch the full untruncated text via the GitLab releases API (`GET /projects/<id>/releases/<tag>`), not the web page. Two adjacent-looking names that changelog-search misses: `geoclue-base` (in the list) and `cryptsetup-lvm2-stage1` (NOT explicitly listed by name but moved anyway — check every reference, don't trust the announced list as exhaustive).
2. **Renamed outright.** `pyelftools.bst` → `python3-pyelftools.bst` (fdsdk's changelog says "pyelftool" singular, but the actual removed filename was "pyelftools" plural — changelog prose and actual filenames can disagree by one character; verify the literal path, not the changelog wording).
3. **Genuinely dropped, no replacement.** `unzip.bst` (info-zip 6.0/2009, 10 accumulated CVE patches — fdsdk declined to keep maintaining it) and `nlohmann-json.bst` (header-only lib, apparently just deemed out of scope). Neither renamed nor privatized — confirmed absent from the full `components/` and `components/_private/` trees. For a build-time header dependency still needed downstream (nlohmann-json), vendor it locally with the exact same source/config fdsdk carried (see `desktop/nlohmann-json.bst`, same pattern as the pre-existing `desktop/stb.bst`). For a runtime CLI convenience tool nobody else in the tree needs (unzip), just drop it and document substitutes — resurrecting abandonware upstream just dropped is going against their own signal, not "fixing" anything.

   **"Dropped" is not the same as "absent".** After fdsdk removed `unzip.bst`, `/usr/bin/unzip` kept existing in the image, because `components/libarchive.bst` installs its `bsdunzip` under that name too. It is not option-compatible with Info-ZIP: `unzip -uod <dir> <zip>` exits 1 with `-n, -o and -u are contradictory` (checked 2026-10-02 on a running krytis image; same lesson as dakota `787bf4d`). So a script that worked on Info-ZIP fails at runtime with no build-time signal. Before trusting a binary name, check what provides it now: `grep -P '^/\./usr/bin/<name>\t' files/fakecap-manifest.tsv` or `readlink -f` on a booted system.

   **A pre-release series is not one bump — re-audit at every tag.** `efitools.bst` survived `26.08beta.3` intact and was deleted in `26.08rc.1` (fdsdk commit `b39e7194`, "Remove EFI elements", taking fdsdk's `efitools-bin`, `efitools-bin-maybe`, `efitools-efi`, `include/efitools.yml` and `components/perl-slurp.bst` with it — every one of those is a freedesktop-sdk path, and that last one existed only to build efitools' man pages). Auditing once at beta.3 and treating 26.08 as "done" would have shipped a `mise run seal-uki` that cannot sign `.auth` files. Re-run the grep-and-batch-check on every re-track, not just the first.

   **Vendoring is not always mirroring.** `desktop/nlohmann-json.bst` copies fdsdk's recipe verbatim because that recipe is one `cmake` invocation. `core/efitools.bst` deliberately does not: fdsdk's element built the whole upstream `all` target — nine signed EFI images, PK/KEK/DB key material, man pages — and then deleted the EFI half again in `install-commands`, which is what dragged in `gnu-efi`, `help2man`, generated boot keys and perl `File::Slurp`, two of which no longer exist at rc.1. krytis calls exactly one binary (`sign-efi-sig-list`), so the vendored element runs `make sign-efi-sig-list` and installs that. Copy upstream's *inputs* (source ref, patches that matter); copy their *build* only when it is already minimal. Two of fdsdk's four efitools patches touch only the `%.efi` objcopy path and were dropped rather than carried as dead weight.

   Watch for headers hiding behind a "host tool" label while trimming: `sign-efi-sig-list` is an ordinary ELF binary but `#include`s `<efi.h>` for the `EFI_SIGNATURE_LIST`/`EFI_TIME` layouts it writes, so `gnu-efi` stays a build-dep even with every EFI target removed. The failure is a plain `fatal error: efi.h: No such file or directory` 47 minutes into a cold build — check the includes of what you are keeping before deciding a dependency is EFI-only.
4. **Cross-junction element swap, not a path change at all.** `gnome-build-meta.bst:core/gnome-keyring.bst` didn't move or rename — GNOME replaced it with a different project entirely (`oo7`, Rust) partway through the 26.08 cycle. Nothing in fdsdk's own changelog mentions this (it's a gnome-build-meta-side change, not fdsdk's). Found via `.../repository/commits?path=<old-path>&ref_name=master` on the gnome-build-meta project — GitLab's commits-by-path endpoint still returns history for a path that no longer exists at the target ref, and the commit titled "Replace gnome-keyring with oo7" names the replacement directly. When a `core/`-level (not `core-deps/`) element vanishes with no rename, check the *other* junction's own commit history by path before assuming it's a straightforward fdsdk-side rename.

   Knowing the replacement's *name* is not the same as adopting the junction's packaging of it. At that bump krytis took neither `gnome-build-meta.bst:core-deps/oo7-daemon.bst` nor its siblings: `main` had already vendored `desktop/oo7.bst` (built from upstream `linux-credentials/oo7` with krytis's own prompter patch) for reasons independent of this bump, so the fdsdk 26.08 branch inherits that on rebase and the swap costs nothing here. See `docs/design/secrets-service.md`.
5. **A mirrored element drifts without breaking anything (found on the 2026-08-18 rebase onto `main`).** Mirrors are hand-copies of an upstream element: `overrides/rust-bindgen.bst` mirrored fdsdk's `components/rust-bindgen.bst` until #1222, `desktop/gnome-disk-utility.bst` mirrors gnome-build-meta's `core/gnome-disk-utility.bst` (and `overrides/systemd-base.bst` mirrored gnome-build-meta's `core-deps/systemd-base.bst` until #483). Every path inside them still resolves after a bump, so the grep-and-batch-check above finds nothing and `mise run validate` passes clean; the copy just keeps building the *old* recipe. The `runtime-minimal` split is exactly the trap: upstream's own `rust-bindgen.bst` gained `bootstrap/bash.bst` + `bootstrap/coreutils.bst` in the 26.08 bump (they used to arrive implicitly via `runtime-minimal`) and the mirror inherited neither. **After any junction bump, run every drift check** (the "Element pin checks" row in [`mise.md`](mise.md)). They are the only thing that sees this class. Baseline them against `main` first: a check that already fails there (as `systemd-base-check` did for weeks, see § Mirroring a junction element to patch its *source*) means a failure on a bump branch is not automatically the bump's fault.

   The drift checks strip krytis's `freedesktop-sdk.bst:` dependency prefix before diffing against upstream, and the since-removed `rust-bindgen-check` wrote that strip as `s/freedesktop-sdk\.bst:components\///` — narrow enough that the first `bootstrap/` dependency to appear reported a false mismatch on top of the real one. Strip the junction prefix, not one path under it: `s/^- freedesktop-sdk\.bst:/- /`.

   It drifts *again*, and fast. `overrides/rust-bindgen.bst` was resynced at beta.3 to the explicit `bash`/`coreutils`/`gcc`/`rust`/`stripper` list upstream had just written, and one tag later rc.1 collapsed all five into a single `public-stacks/buildsystem-rust.bst`. Two resyncs of the same mirror inside one pre-release series. Treat the drift checks as part of the re-track ritual, alongside `mise run validate` — not as a one-off done when the bump first landed. A failing drift check can also be the exit condition arriving: at fdsdk 26.08.4, `rust-bindgen-check` failed because upstream had moved to bindgen v0.73.2, whose `rand` 0.8.8 is patched, so the right response was deleting the mirror, not resyncing it (#1222).
6. **Code that only krytis compiles, because krytis builds `x86_64_v3` (found in Phase 3 of #305, 2026-08-26).** Reference-checking and `mise run validate` cannot see this class at all — every path resolves, the graph is fine, and the failure is a compiler error hundreds of elements into a real build. krytis passes `-o x86_64_v3 true` on every `bst` invocation, so `-march=x86-64-v3` is in effect for the whole tree, and that defines `__BMI2__`, `__AVX2__`, `__FMA__` and friends. freedesktop-sdk's own CI builds baseline `x86_64` and never defines them. Any upstream `#ifdef __BMI2__` block is therefore dead code for them and live code for us — **krytis is the first consumer to compile it, and upstream's green pipeline says nothing about whether it builds.**

   The instance: abseil `20260526.0`, which fdsdk `26.08rc.1` pins, opens `absl/container/internal/raw_hash_set.h` with `#ifdef __BMI2__` / `#include <bmi2intrin.h>`. GCC refuses that header directly — `#error "Never use <bmi2intrin.h> directly; include <x86gprintrin.h> instead."`, guarded on `_X86GPRINTRIN_H_INCLUDED` — so the build dies at `[203/344]` in abseil. Fixed at the time by an `overrides/abseil-cpp.bst` mirror + a one-line patch to `<immintrin.h>`, which is the portable umbrella providing the same `_bzhi_u32`/`_bzhi_u64` the header goes on to call. Deleting the include does *not* work; the BMI2 branch is live code, not vestigial. The mirror is gone (#483): fdsdk 26.08.0 already pins `20260817.0`, which has no `bmi2intrin` anywhere in the tree. The mirror kept building `20260526.0` from the 26.08.0 junction bump (`4b88b10`, 2026-09-02) until #483, which is the silent drift item 5 describes. A drift check only helps if someone runs it.

   Two things worth internalising from it. **Check whether the defect is a window before forking.** abseil upstream had already removed the whole `__BMI2__` block (commit `09a054bc6`, 2026-06-08); the bad include exists only in the `20260526.*` series, with `20260107.*` before it and `20260817.0` after it clean. That turns "we now maintain an abseil fork" into "we carry a patch until the junction's next abseil bump", and it is the difference between a one-line patch and a three-month version jump — resist bumping the mirror to the fixed release just because one exists, since that drags unvalidated upstream change into a graph where everything links it. **And expect this class on every ISA-gated construct**, not just BMI2: when a from-source build of an upstream component fails on something that looks impossible ("surely someone would have noticed"), check whether the failing code is behind an ISA macro before assuming the pin is wrong.

   Convention: every `elements/overrides/*.bst` gets a matching `mise run <name>-check` task. A mirror without a check is a mirror that will rot silently. There are two shapes of check, and picking the wrong one makes it useless:

   - **Drift checks**, for mirrors that are meant to equal upstream apart from a patch — `btrfs-progs-check`, `gnome-disk-utility-check` (and `rust-bindgen-check` until #1222, `python3-pil-check` until the fdsdk 26.08.5 bump, `abseil-cpp-check`/`systemd-base-check` until #483). They diff the copy against the junction's version and re-apply the patches. They fail when upstream moves.
   - **Exit-condition checks**, for overrides that are *deliberately* different — `libdisplay-info-check` was the example (removed with niri in #1567), which held 0.3.0 while the junction shipped 0.4.0. Diffing that against upstream would be red forever and tell nobody anything, so it instead watches for the condition that makes the override droppable (here: a `libdisplay-info-sys` release that can consume 0.4) and fails when the block *lifts*. A red run is good news.

   A mirror keeps upstream's dependency choices even where krytis's own convention differs. The abseil mirror kept `public-stacks/runtime-minimal.bst` instead of the `runtime-gnu` that the 26.08 rename applied everywhere else, because a drift check enforces mirror fidelity and upstream uses the stripped-down runtime there.

   **A mirror that cannot be byte-faithful needs a declared divergence list, not a looser diff.** `desktop/gnome-disk-utility.bst` copies a *gnome-build-meta* element (as `overrides/systemd-base.bst` did before #483), and some of upstream's constructs simply do not resolve in krytis: the `(?) channel == …` conditional (krytis defines no `channel` project option), `(@): include/{gcc,clang}-for-recc.yml` (their remote-execution plumbing, carrying `digest-environment: RECC_REMOTE_PLATFORM_chrootRootDigest`), and `buildsystems/meson.bst` (a gbm-internal element). Each is replaced by a freedesktop-sdk equivalent or flattened to the stable arm. `gnome-disk-utility-check` therefore carries **two** lists — `LOCAL_ADDITIONS` for lines krytis adds and `UPSTREAM_IGNORES` for lines krytis deliberately drops — each commented with why. Every other dependency still has to match, so a genuine upstream change is still caught. Relaxing the comparison instead would make the check useless the way `systemd-base-check` once was: red for months, for reasons nobody could distinguish from real drift.

   **Do not delete a block with a `sed` range.** `sed '/^  (?):$/,/^      - .\*-rc\*.$/d'` looks right and is not: sed *restarts* the range. Once the first block closes it keeps scanning, hits the second `  (?):` (in systemd-base's element, an unrelated `arch in […]` conditional further down), finds no second end anchor, and deletes to EOF — 90 lines instead of 7. The upstream side of the comparison is silently truncated and the entire tail then shows up as local drift, which is a very convincing wrong answer. Use a one-shot `awk` state machine, as `gnome-disk-utility-check`'s `flatten_channel_block` does. The same hazard applies to `grep -vxF` on a short line: it drops *every* occurrence, which is why the ignore lists here hold only strings that appear exactly once.
7. **The rest of the toolchain moved too, and only a real build says so (Phase 3 of #305, 2026-08-26).** A major fdsdk bump is not just elements appearing and disappearing — it re-bases the compiler, the C library and every system library version underneath. Three of the four Phase 3 build failures were this, and none was visible to reference-checking, `mise run validate`, or any drift check:

   - **A system library crossed a version bound a vendored Rust crate refuses.** libdisplay-info 0.3.0 -> 0.4.0; niri's vendored `libdisplay-info-sys` declares `< 0.4.0` and pkg-config rejects it outright. **Do not just widen the bound.** Check first whether the `-sys` crate bindgens at build time or ships hand-written bindings: this one has per-version modules (`src/v0_1`, `v0_2`, `v0_3`) and no `v0_4`, so widening selects v0_3 bindings against a 0.4 library whose `struct di_edid_*` lost two fields — wrong offsets, no build error, garbage at runtime. Held the library back instead, which was cheap because only two elements consume it.
   - **A C++ library started requiring a newer language standard.** ICU 77.1 -> 78.3, and ICU 78's `unicode/localpointer.h` uses an `auto` non-type template parameter (C++17). Anything whose configure still selects `-std=gnu++11` now fails on merely *including* an ICU header. When fixing, put the standard in `CXX` rather than `CXXFLAGS` — autoconf appends its `-std=gnu++11` to `CXX` ahead of every `CXXFLAGS` entry, so naming the standard in `CXX` makes the probe answer "none needed" instead of relying on GCC's last-`-std`-wins ordering, and leaves fdsdk's hardening flags alone.
   - **glibc outran a bundled toolchain's ABI knowledge.** fdsdk ships glibc 2.44; Zig 0.15.2's abilists stop at 2.42, so Zig's synthesised stub libc lacks the `@GLIBC_2.43` symbols that GCC-built system libraries reference, and `ld.lld` rejects the link with `--no-allow-shlib-undefined`. This is specific to toolchains that synthesise their own libc (Zig, and anything cross-compiling) — the symbols do exist in the real glibc at load time, so `linker_allow_shlib_undefined` is a legitimate answer rather than a suppression. Field name gotcha: it is `linker_allow_shlib_undefined` on `std.Build.Step.Compile` in Zig 0.15.2, not `allow_shlib_undefined`.

   The common lesson: **before reaching for a version bump as the fix, check that a newer version exists and would actually help.** All three had a tempting "just update it" that was wrong — libqalculate's `configure.ac` sets no C++ standard on any version including master, niri v26.04 *is* the newest release and the crate has no 0.4-capable version at all, and ghostty v1.3.1 is the newest tag with a Zig floor of exactly the version that fails. Confirming that took minutes each and saved three pointless bumps.
8. **An upstream element grew a file yours already owned, and nothing notices until compose (Phase 3 of #305, 2026-08-26).** The last failure of the bump, and the only one where every element *built* successfully. fdsdk 26.08's ncurses added a `ghostty` entry to its own terminfo database, so `/usr/share/terminfo/g/ghostty` was suddenly installed by two elements and `oci/krytis/runtime.bst` refused to stage:

   ```
   /usr/share/terminfo/g/ghostty: desktop/ghostty.bst is not permitted to overlap
   other elements, order desktop/ghostty.bst above freedesktop-sdk.bst:bootstrap/ncurses.bst
   [overlaps]: Non-whitelisted overlaps detected
   ```

   `mise run validate` cannot see this — it resolves the graph, it never composes it. Neither can any drift or reference check. **It arrives last, after everything compiles**, which means a bump is not clear of this class until the image itself assembles, and fixing an earlier element can be what exposes it.

   Resolve with a one-entry `overlap-whitelist` on the element whose copy should survive **plus a runtime `depends:` from that element onto the one owning the stock copy** — the whitelist only permits the overlap, staging order decides it (see § `overlap-whitelist` permits an overlap; staging order picks the winner). `desktop/ghostty.bst`'s `depends:` (lines 30-34) carries no edge onto `freedesktop-sdk.bst:bootstrap/ncurses.bst`, so which `/usr/share/terminfo/g/ghostty` ships is still incidental here. Decide *which* should win on provenance: ghostty's terminfo is compiled from the source shipped with that exact release, ncurses carries a database snapshot that lags whatever the terminal implements, so ghostty's copy is the correct one. **Scope the whitelist from evidence, not from the error message** — `bst artifact list-contents` on both artifacts showed exactly one colliding path, since ghostty's `/usr/share/terminfo/x/xterm-ghostty` is unique to it. One line, not a glob over the terminfo tree. A glob here would silently absorb the *next* collision too, which is precisely the warning you want to keep.

## System Tool Requirements for `bst source track`

`bst source track` initialises the full BST platform at startup — including `buildbox-run`, which checks for `bwrap` unconditionally even though source tracking never runs a build sandbox. Additionally, BST resolves the complete element graph before tracking, which validates all declared tool binaries (`lzip`, `xz-utils`, `bzip2`, `gzip`, `patch`, etc.) against `PATH`.

**All the same system packages needed for a build are required for source tracking:**

```yaml
# In mise.toml
[bootstrap.packages]
"apt:bubblewrap" = "latest"
"apt:lzip" = "latest"
"apt:xz-utils" = "latest"
"apt:bzip2" = "latest"
"apt:gzip" = "latest"
"apt:patch" = "latest"
```

In CI, run `mise bootstrap --yes --update --only packages,task` (with `experimental: true` on the action) before any `bst` invocation, not just build jobs. The `--only` keeps bootstrap from installing every `[tools]` entry; see [`ci-runner.md`](ci-runner.md) § CI installs only the mise tools a job runs.

## Meson Builds That Need Mesa (prepend-mesa-env Pattern)

mesa installs under `%{libdir}/GL/default` — a non-standard prefix that `pkg-config` and the linker don't search. bst runs each meson stage (`meson setup`, `ninja`, `meson install`) in a **separate `sh -c` process**, so env exports don't persist between stages. Override the three meson stage variables directly:

```yaml
variables:
  mesa-gl-dir: '%{libdir}/GL/default/lib'
  prepend-mesa-env: |
    export PKG_CONFIG_PATH="%{mesa-gl-dir}/pkgconfig:${PKG_CONFIG_PATH:-}"; export LIBRARY_PATH="%{mesa-gl-dir}:${LIBRARY_PATH:-}"; export LD_LIBRARY_PATH="%{mesa-gl-dir}:${LD_LIBRARY_PATH:-}"
  meson: '%{prepend-mesa-env}; meson setup %{conf-root} %{build-dir} %{meson-args}'
  meson-build: '%{prepend-mesa-env}; ninja -v -j ${JOBS} -C %{build-dir}'
  meson-install: '%{prepend-mesa-env}; env DESTDIR="%{install-root}" meson install -C %{build-dir} --no-rebuild'
```

Also list `freedesktop-sdk.bst:extensions/mesa/mesa.bst` in BOTH `build-depends` and `depends`. For elements that call `dependency('gbm')` or `dependency('libdrm')`, add `freedesktop-sdk.bst:extensions/mesa/libdrm.bst` to `build-depends` as well — the `.pc` file lives in libdrm's runtime split, and without the explicit dep bst won't stage it. Without libdrm.bst, meson falls through to `subprojects/libdrm.wrap` and fails with `Automatic wrap-based subproject downloading is disabled`.

## wlroots-0.20 Constraints

- `noctalia-greeter`'s `meson.build` uses `dependency('wlroots-0.20')` — an exact pcname match. wlroots 0.21+ would require patching the greeter.
- Valid meson options in 0.20.1 (from `meson.options`): `examples`, `backends` (choices: `drm`, `libinput`, `x11`, `auto`), `xwayland`, `xcb-errors`, `renderers`, `allocators`, `session`, `color-management`, `libliftoff`. **NOT valid:** `-Dtests` (removed since 0.18), `-Dlibcap-ng` (hard dep), `-Dbackends=wayland` (wayland is not a backend choice).
- `libxkbcommon.bst` must be in `build-depends` (not just `depends`) because wlroots' meson.build has a subproject wrap fallback for it that fires if the `.pc` isn't staged.
- Use `freedesktop-sdk.bst:components/libdisplay-info.bst` in `depends` — **not** `gnome-build-meta.bst:core-deps/libdisplay-info.bst`. Both ship the same files; the gnome-build-meta copy causes a non-whitelisted overlap with the fdsdk version other elements pull.
- For `hwdata`: wlroots' DRM backend needs `hwdata.pc` at configure time, but `gnome-build-meta.bst:core-deps/hwdata.bst` overlaps `pciutils` (which ships `pci.ids` and is already in `base-system.bst`) at runtime. Fix: put `gnome-build-meta.bst:core-deps/hwdata.bst` in **`build-depends` only** — available to meson configure, not staged into the final image.
- **Xwayland needs `components/xwayland.bst` in `build-depends`, and `-Dxwayland=enabled`.** wlroots' `xwayland/meson.build` starts with `dependency('xwayland', required: get_option('xwayland'))` and `subdir_done()`s on a miss. That runs *before* the xcb checks, so the element's xcb `depends:` never mattered. Under the default `auto`, the missing `xwayland.pc` compiled Xwayland out with no warning (`WLR_HAS_XWAYLAND 0` in `wlr/config.h`). That lasted until `desktop/umbriel.bst` began `error()`ing on it (#1040). Keep the option at `enabled`, because a consumer hard-requires it. The image ships no wlroots headers, so check the library itself. `podman run --rm --entrypoint sh localhost/krytis:latest -c 'strings /usr/lib/x86_64-linux-gnu/libwlroots-0.20.so | grep -cx wlr_xwayland_create'` prints `1`; images built before #1040 print `0`. `cage` follows via wlroots' `have_xwayland` pkg-config variable (`CAGE_HAS_XWAYLAND`) and gains a lazy X socket.

## greetd: Rust Element Without Upstream Vendored Tarball

greetd does not publish a vendored-dependencies tarball. Use `kind: cargo2` as a source (not element kind) to pre-fetch the crate registry. The element kind is `manual`:

```yaml
kind: manual

build-depends:
- freedesktop-sdk.bst:components/rust.bst
...
sources:
- kind: tar
  url: github_files:kennylevinsen/greetd/archive/refs/tags/0.10.3.tar.gz
  ref: <sha256>
- kind: cargo2
  url: crates:crates
  ref:
  - kind: registry
    name: ...
```

The `kind: cargo2` source block lists every crate from `Cargo.lock`. After updating greetd, regenerate it with `python3 files/scripts/generate_cargo_sources.py /path/to/Cargo.lock`, then validate SHA lengths:

```bash
grep -E '^ *sha:' elements/desktop/greetd.bst | awk '{print length($2)}' | sort -u
# Must output: 64
```

`files/scripts/generate_cargo_sources.py` didn't actually exist in this repo until #496, despite being documented here since the greetd element was added — the doc referenced a script that was never vendored (only the sibling `dakota` fork had a project-specific version). Fixed by adding a generic one (reads `Cargo.lock` via stdlib `tomllib`, emits the `ref:` list body only — paste under an existing `kind: cargo2` source's `ref:` key, not as a whole replacement source block, since elements may carry extra keys like `url:`/`git-mirrors:`/`build-args:`).

### `cargo update -p X` does not cascade to transitively-satisfied dependencies

Bumping a direct dependency does **not** bump its own dependencies unless the new version strictly requires a newer one. Confirmed while fixing greetd's `tokio`/`bytes` CVEs (#496): `cargo update -p tokio` alone moved `tokio` 1.37.0→1.42.1 but left `bytes` at 1.6.0 — tokio's manifest only declares `bytes = "1"`, and 1.6.0 still satisfies that caret range, so cargo's conservative resolver had no reason to touch it. `bytes`' own CVE (GHSA-434x-w66g-qw3r, fixed at 1.11.1) needed its own explicit `cargo update -p bytes`. **Don't assume a vulnerable transitive dependency "comes along for the ride"** when bumping the crate that pulls it in — check the resulting `Cargo.lock` for the actual version and `-p` it directly if it didn't move.

### Never hand-write a `Cargo.lock` bump patch — resolve it with a real cargo

A `kind: patch` source that edits `Cargo.lock` by hand is a resolver decision made
without the resolver, and cargo's own constraint data is not visible in the lock
file being edited. #682 bumped greetd's `tokio` 1.42.1→1.43.1 (+ `tokio-macros`
2.4.0→2.5.0, which *is* visible — tokio's lock entry lists it) and the build broke:
tokio 1.43 also raised its unix `libc` floor to `^0.2.168`, and nothing in the old
lock says so, so the vendored 0.2.153 no longer satisfied it (#692):

```
error: failed to select a version for the requirement `libc = "^0.2.168"`
candidate versions found which didn't match: 0.2.153
location searched: directory source `.vendored-crates` (which is replacing registry `crates-io`)
required by package `tokio v1.43.1`
```

**Only a real build catches this.** `bst show` resolves the element fine (the
cargo2 refs are internally consistent), and `bst source track` regenerates the
ref list *from that same wrong `Cargo.lock`*, so it reports success too. The
failure surfaces only inside the sandbox at `cargo build --locked`.

Do the resolution with an actual cargo instead — `mise run greetd-relock --crate
tokio --version 1.43.1` (see `mise/tasks/greetd-relock`). It extracts the pinned
tarball, applies every *other* patch the element lists, runs
`cargo update -p <crate> --precise <version>` in `docker.io/library/rust:1-slim`,
writes the resulting diff as `patches/greetd/bump-<crate>-<version>.patch`, and
regenerates the cargo2 `ref:` list from the new lock. The container is not
incidental: the bst sandbox has no DNS for `index.crates.io`, and no host cargo is
declared in `mise.toml` `[tools]` (a full Rust toolchain for one maintenance task
is not worth forcing on every `mise install`).

Re-running the task with an existing `--patch` name regenerates it in place, so it
also serves as a re-verification of a carried patch against the current index. It
refuses to write if cargo resolved no change, if the tarball sha doesn't match the
element's `ref:`, or if the cargo2 `ref:` list is no longer the tail of the element
(it appends rather than splices).

### Dropping an unused workspace member to eliminate an unpatchable-semver-range CVE

When a vulnerable crate's fix is a major-version bump outside the range the workspace's `Cargo.toml` declares (`cargo update -p <crate>` can't cross it) and that crate turns out to be needed by only one, genuinely-unused workspace member — dropping the member is often cleaner and lower-risk than bumping the constraint and hoping nothing broke. Done for `rpassword` (5.0.1→7.5.0 needed, a two-major jump) via dropping `agreety` — greetd's own unused reference text-greeter binary (krytis ships `noctalia-greeter-session`, confirmed via `greetd-config.bst`'s `[default_session]`, not `agreety`) — from `[workspace] members` in a `kind: patch` source (`patches/greetd/drop-agreety-workspace-member.patch`), then regenerating `Cargo.lock`/the `cargo2` block from the now-narrower dependency graph.

**First check that the fix really is outside the range.** An advisory can list a patched version on each maintained release line, and a summary that shows only one of them makes the fix look like a major-version jump when it isn't. Read every range before deciding: `gh api /advisories/<GHSA-id> --jq '.vulnerabilities[] | "\(.vulnerable_version_range) -> \(.first_patched_version)"'`. The bindgen carry below was built on "rand's fix is 0.9.3". GHSA-cq8v-f236-94qc also lists `>= 0.7.0, < 0.8.6 -> 0.8.6`, and rand 0.8.6 had been out since 2026-04-17, four months before #498 closed. A lockfile bump inside 0.8.x would have been enough, with no workspace surgery.

Two things this doesn't automatically clean up:
- **Install-commands still reference the now-unbuilt binary** — `install -Dm755 -t ... target/release/agreety` fails outright once the crate isn't compiled; remove it from the install line.
- **Makefiles/build scripts that install docs unconditionally** — greetd's `man/Makefile` `install` target installs `agreety.1` regardless of which binaries were actually built (it's driven by `scdoc` source files, not the Cargo workspace). Dropping the crate without also dropping its man page leaves a doc page for a command that doesn't exist. Fixed with a targeted `rm -f "%{install-root}%{mandir}/man1/agreety.1"` after the `make install` step, rather than patching the Makefile itself.

**Same technique also applied to a mirrored (not krytis-owned) element.** `overrides/rust-bindgen.bst` (#498; dropped in #1222 once fdsdk 26.08.4 pinned bindgen v0.73.2 with `rand` 0.8.8) dropped freedesktop-sdk's `bindgen-tests/tests/quickchecking` workspace member the identical way — the difference was *where* the patch lived: since `components/rust-bindgen.bst` belongs to the freedesktop-sdk junction, the fix went through "Mirroring a junction element to patch its source" (above) rather than patching a krytis-owned element directly. `quickchecking` was never in the workspace's `default-members`, so — like `agreety` — it was already dead weight in the built binary; only `Cargo.lock`'s full-workspace resolution (which ignores `default-members`) pulled its `quickcheck -> rand` 0.8.5 pin into the SBOM.

greetd links libpam via `pam-sys`. Add `linux-pam.bst` to **both** `build-depends` AND `depends` — it transitively provides `linux-pam-base.bst` which supplies `libpam.so` + `libpam_misc.so`.

## `build.rs` calling `git describe` (vergen / vergen-gitcl) — `git_repo` sources DO stage a real `.git`

Don't assume a BST `git_repo`/`git_tag` source exports a bare tree with no
git metadata. It doesn't: `stage()` runs `git clone --no-checkout
--no-hardlinks <mirror> <dir>` then `git checkout --force <ref>` (see
`buildstream_plugins_community/sources/git_tag.py`), so the sandbox's source
directory is a real `.git` checkout. A `build.rs` that shells out to `git`
(e.g. `vergen-gitcl`'s `GitclBuilder::describe()`, used by
`desktop/xwayland-satellite.bst`, #499, until #1567 removed it) *can* work here — but only if `git`
itself is on `PATH` inside the sandbox, which most Rust `build-depends`
lists (`components/rust.bst`, `components/pkg-config.bst`,
`public-stacks/buildsystem-make.bst`) do not provide. Add
`freedesktop-sdk.bst:components/git.bst` to `build-depends` if the crate
graph needs it.

**`VERGEN_IDEMPOTENT=1` does not suppress the describe — don't reach for it.**
That was this section's original advice and a real sandbox build disproved it:
`xwayland-satellite -version` printed `v0.8.2-dirty`, i.e. a live
`git describe`, not the `VERGEN_IDEMPOTENT_OUTPUT` placeholder. Read from
source (vergen-gitcl 1.0.8 / vergen-lib 0.1.6), the flag does exactly three
things: sets `Emitter.idempotent` (`vergen-lib/src/emitter.rs:65`), skips
`cargo:rerun-if-changed=.git/…` (`vergen-gitcl/src/gitcl/mod.rs:574`), and
defaults **only** `VERGEN_GIT_COMMIT_DATE`/`_TIMESTAMP` (`mod.rs:840`). The
describe block (`mod.rs:676-701`) never reads it. The crate's own rustdoc
(`mod.rs:209-232`) claims otherwise and is stale — its integration test
`git_all_idempotent_output()` asserts a real describe value.

**Set `VERGEN_GIT_DESCRIBE` instead.** Any pre-set `VERGEN_*` value
short-circuits the corresponding git call (`mod.rs:681` →
`vergen-lib/src/utils.rs:29`, emitting `cargo:warning=… overidden`, sic).
Two useful values:

- `VERGEN_GIT_DESCRIBE=VERGEN_IDEMPOTENT_OUTPUT` — the sentinel a crate's own
  fallback may already special-case. `xwayland-satellite`'s
  `src/lib.rs::version()` does (`if version == "VERGEN_IDEMPOTENT_OUTPUT" {
  version = env!("CARGO_PKG_VERSION") }`), so `-version` prints the crate
  version — `0.8.3` today — with
  the element hardcoding no version string of its own. This is what
  `desktop/xwayland-satellite.bst` used.
- `VERGEN_GIT_DESCRIBE=v1.2.3` — a literal, when the crate has no fallback.
  Duplicates the version into the element; only do it if there is no sentinel
  path.

Either way `git` is still required in `build-depends`: `add_map_entries`
(`mod.rs:911-931`) runs `check_git` + `check_inside_git_worktree` *before* the
per-key short-circuits. Those failing isn't fatal — `Emitter`'s
`fail_on_error` is false by default, so the error path defaults every
requested key to the placeholder — but relying on that means relying on a
build error, so keep `components/git.bst` listed.

**Why the `-dirty` even appeared:** `describe(tags, dirty, …)` implements the
dirty check as a separate `git status --porcelain --untracked-files=no`
(`mod.rs:900`), not `git describe --dirty`. Every `kind: patch` source in the
element modifies the staged worktree, so a patched element is *always* dirty
and the suffix is unavoidable as long as the describe runs at all.

Verified in the real sandbox, not just on the host: with the sentinel set,
`mise run build` produces an image whose
`podman run --rm --entrypoint /usr/bin/xwayland-satellite localhost/krytis:latest
-version` prints `0.8.3` — the bare crate version, no `-dirty`, even though the
element carries a `kind: patch` source (re-checked 2026-09-28 at v0.8.3, #869;
first verified at v0.8.2).

## Greeter Stack: greetd display-manager Alias

`greetd.service` ships with `Alias=display-manager.service`. Installing greetd creates the `display-manager.service` symlink automatically — no manual masking of other display managers is needed.

## greetd PAM Configuration (fdsdk)

fdsdk does **not** ship `system-local-login` (an Arch Linux convention). It does ship `system-auth` via `linux-pam-base.bst`, but `image.bst` removes it from `usr/share/factory/etc/pam.d/` — so at runtime, `/etc/pam.d/system-auth` won't exist either.

Use a **self-contained PAM config** that references modules directly:

```
#%PAM-1.0
# Self-contained: fdsdk does not ship system-local-login or system-auth at
# runtime (factory copies are stripped in image.bst). Use modules directly.

auth       required     pam_nologin.so
auth       required     pam_unix.so
auth       optional     pam_gnome_keyring.so

account    required     pam_nologin.so
account    required     pam_unix.so

password   required     pam_unix.so sha512 shadow
-password  optional     pam_gnome_keyring.so use_authtok

session    required     pam_loginuid.so
session    optional     pam_keyinit.so force revoke
session    required     pam_limits.so
session    required     pam_unix.so
-session   optional     pam_systemd.so
session    required     pam_env.so
session    optional     pam_gnome_keyring.so auto_start
```

`-session optional pam_systemd.so` is critical — this registers the session with logind, which is what grants the compositor DRM/GPU device access. Without it the greeter process can start but will fail to open `/dev/dri/card*`.

**greeter user groups:** The greeter sysuser must be in both `video` and `render` groups. `render` is required for `/dev/dri/renderD*` (the render node); libseat does not handle render nodes, so the group membership is the only path:

```
u greeter - "greetd greeter user" /var/lib/greetd -
m greeter video
m greeter render
```

**greeter home directory:** `systemd-sysusers` sets the home field in the user record but does NOT create the directory. Add a `tmpfiles.d` entry to create it at boot. Without this, gnome-keyring and anything else that writes to `$HOME` will fail silently:

```
d /var/lib/greetd 0750 greeter greeter -
```

**Name the file after krytis, not after the upstream it configures.** This one is `/usr/lib/tmpfiles.d/krytis-greetd.conf`. It used to be `noctalia-greeter.conf` and also carried `d /var/lib/noctalia-greeter 0755 greeter greeter -` — then noctalia-greeter v1.1.0 started shipping its own `data/tmpfiles.d/noctalia-greeter.conf` with `d /var/lib/noctalia-greeter 0750 greeter greeter -`, and the identical install path became a non-whitelisted overlap that fails `oci/krytis/runtime.bst` at *staging*, not at build. Upstream now owns that directory; krytis declares only `/var/lib/greetd`. Colliding on an upstream-shaped filename is a latent trap for every config element here: whitelisting the overlap would have papered over a genuine mode conflict (0755 vs the tighter 0750) instead of resolving who owns the line.

## Firmware Elements

`freedesktop-sdk.bst:components/linux-firmware.bst` exists and is directly usable as a junction dep. It sources `linux-firmware.git` from kernel.org, installs the full firmware tree zstd-compressed and deduped to `/usr/lib/firmware`, and runs `make install-zst dedup` (fdsdk 26.08.6). No subsetting — ships everything.

**It compresses at zstd's default level 3.** linux-firmware's `copy-firmware.sh` (upstream linux-firmware.git, run by `install-zst`) calls `zstd` with no level. squashfs, composefs and zstd OCI layers can't recompress already-compressed files, so every image, ISO and update download pays for level 3. zstd reads its default level from `ZSTD_CLEVEL`, so `make-install: ZSTD_CLEVEL=19 make -j1 …` is the whole fix. Level 19 still writes one frame per file with the content size in the header and at most an 8 MiB window, which the kernel's single-shot firmware decompressor (`fw_decompress_zstd` in `drivers/base/firmware_loader/main.c`) needs; do **not** add `--ultra` or `--long`, which raise the window past that. dakota measured about −102 MB of `/usr/lib/firmware` and carries it as a patch on its fdsdk junction (dakota `cb75367`, `../dakota/patches/freedesktop-sdk-dakota/0004-linux-firmware-compress-at-zstd-19.patch`, refreshed for 26.08.6 in `5d9d7ff`; its `Exit:` line says to drop it once fdsdk compresses at 19 itself). krytis doesn't do this yet as of 2026-12-08: it would be an `overrides/` mirror of the element, like `overrides/plymouth.bst`, or a junction patch. The image has 7,144 `.zst` firmware files (`files/fakecap-manifest.tsv`).

**This is not visible in the fdsdk GitLab web search** (indexing gap). Confirm presence by checking the staged junction cache: `.bst/staged-junctions/freedesktop-sdk.bst/*/elements/components/linux-firmware.bst`.

`sof-firmware.bst` also exists alongside it (Intel HDA DSP audio firmware, sourced from thesofproject/sof-bin tarball releases).

Pattern (from zirconium-hawaii `stacks/base-system.bst`):
```yaml
# ── Firmware ───────────────────────────────────────────────────────
- freedesktop-sdk.bst:components/fwupd.bst
- freedesktop-sdk.bst:components/linux-firmware.bst     # full linux-firmware.git tree
- freedesktop-sdk.bst:components/sof-firmware.bst       # Intel HDA DSP — skip if AMD-only
- freedesktop-sdk.bst:components/wireless-regdb-bin.bst
```

`strip-binaries: ''` is not needed as a local override — the fdsdk element already sets it. Firmware blobs must not be stripped; the fdsdk element handles this.

## User Session: XDG_SESSION_TYPE Must Be Set Before pam_systemd.so

greetd calls `pam_open_session` before forking to exec the user's session command. The session launcher (`niri-session` when this was found) sets `XDG_SESSION_TYPE=wayland`, but that happens *after* PAM runs — too late for `pam_systemd.so` to register the session as `type=wayland` with logind.

Without `XDG_SESSION_TYPE=wayland` visible to `pam_systemd.so`:
- logind registers the session as `tty` type
- libseat asks logind for the seat; logind refuses (tty session can't own DRM)
- the Wayland compositor blocks in `libseat_open_seat()` indefinitely
- symptom: screen clears, compositor prints startup warning, then hangs forever

**Fix:** ship `/etc/environment` and place `pam_env.so readenv=1` *before* `pam_systemd.so` in the PAM session stack:

```
# /etc/environment
XDG_SESSION_TYPE=wayland
```

Only the session *type* belongs here. `XDG_CURRENT_DESKTOP` used to be set here too, to
`niri`, and leaked into Umbriel sessions; the compositor sets its own since #1566.

```
# /etc/pam.d/greetd (session phase, order matters)
session    required     pam_env.so readenv=1   ← must come before pam_systemd.so
session    required     pam_unix.so
-session   optional     pam_systemd.so         ← now sees XDG_SESSION_TYPE
```

Also ship `/usr/lib/environment.d/90-krytis-session.conf` with `XDG_SESSION_TYPE` so `systemd --user` (and any process started via it) inherits it once the user session is running.

## Flatpak: Transitive Presence and Flathub Config

`freedesktop-sdk.bst:components/flatpak.bst` is **already in the image as a transitive dependency** — do not add it explicitly:

```
stacks/desktop.bst
  → gnome-build-meta.bst:core-deps/xdg-desktop-portal-gtk.bst (or -gnome)
    → freedesktop-sdk.bst:components/xdg-desktop-portal.bst
      → (runtime-depends) freedesktop-sdk.bst:components/flatpak.bst
```

To pre-configure the Flathub remote system-wide, add to `stacks/desktop.bst`:

```yaml
- gnome-build-meta.bst:gnomeos-deps/flathub-config.bst
```

This installs the `.flatpakrepo` file to `/usr/share/flatpak/remotes.d/` — the correct location for bootc (immutable `/usr` tree, not `/etc`). The alternative `freedesktop-sdk.bst:vm/config/flathub.bst` installs to `/etc/flatpak/remotes.d/` which is less appropriate for an immutable image.

That file is also the ISO's Flathub trust root. The element is a `kind: remote` import that pins the descriptor's sha256 (`3371dd25…` as of 2026-11-02, the same digest dakota-iso and finpilot pin), so its `GPGKey=` only changes through a reviewed junction bump. **flatpak applies `remotes.d/*.flatpakrepo` by itself, and that wins over `remote-add --if-not-exists`.** When a root flatpak process (no system helper) first opens the default system repo, `_flatpak_dir_ensure_repo` adds every descriptor in `/etc/flatpak/remotes.d/` and `/usr/share/flatpak/remotes.d/` that isn't a remote yet, and records it in the repo config's `core.xa.applied-remotes`. `remote-add` loads its LOCATION first, then lists the remotes (which runs `ensure_repo`). So with the descriptor present, `--if-not-exists` returns without using LOCATION at all. Checked 2026-11-02 in `localhost/krytis:latest`: a descriptor rewritten to `Url=https://attacker.invalid/repo/` was ignored, the config showed `xa.applied-remotes=flathub;`, and `remote-add` without `--if-not-exists` failed with `Remote flathub already exists`. The shipped `localhost/krytis-installer` repo config has the same `xa.applied-remotes=flathub;`. Two consequences:

- Fisherman's ISO (deleted in #1947) used to pass `https://dl.flathub.org/repo/flathub.flatpakrepo` to `remote-add`. That was a build-time download whose content was discarded, because flatpak applies the image's own file first (#1455). Don't vendor a second copy the way dakota-iso `222a5dc` did: flatpak would ignore it.
- Once a remote is in `xa.applied-remotes`, flatpak never re-reads its descriptor. A rotated `GPGKey=` in a newer image doesn't reach a `/var/lib/flatpak` that already applied the old one. That covers installed systems, and also the live build's `--mount=type=cache` seed, which copies `repo/config` along with the objects.

## Flatpak Pre-install Service Pattern

To install system Flatpak apps, use a systemd oneshot that records each app it has handled, rather than `ConditionFirstBoot=yes`. A failed install leaves the app unrecorded, so a boot without network is retried on the next one, while `ConditionFirstBoot=yes` only ever fires once.

Key points:
- **Record per app, not once per system.** Until #1319 the unit was gated on a single marker, `ConditionPathExists=!/var/lib/flatpak/.krytis-preinstall-done`, written after the first successful run. That made `APPS` a first-boot-only list: an app added to it later never reached a system that had already finished, which is every existing install. `files/flatpak-preinstall/flatpak-preinstall.sh` now touches `/var/lib/flatpak/.krytis-preinstalled/<app-id>` per app and runs on every boot without a `Condition`, exiting at once when nothing is pending. An app the user uninstalls stays uninstalled, because its record survives. The old marker still means "Bazaar was handled", so the script records Bazaar for systems that carry it.
- An app that is already installed (the live ISO copies its Flatpaks to the target) costs nothing: `flatpak install --system --noninteractive` prints `Skipping: <ref> is already installed` and exits 0 (Flatpak 1.18.3), and the script records it.
- Running every boot is free in practice: `network-online.target` is already pulled in by `starlit-update.service`, `podman-restart.service`, `fwupd-refresh.service` and `systemd-sysupdate.service` (`systemctl list-dependencies --reverse network-online.target`, 2026-10-20).
- Order with `Wants=`/`After=network-online.target`, since the install needs Flathub. Don't order against `flatpak-system-helper.service`: it is D-Bus-activated (`/usr/share/dbus-1/system-services/org.freedesktop.Flatpak.SystemHelper.service` names it as `SystemdService=`), so the first `flatpak install --system` starts it.
- **Serialise every boot-time `flatpak --system` writer** (#1371). On an empty `/var` (fresh install, `/var` reset) the first flatpak process to touch the system installation creates `/var/lib/flatpak/repo`, and the creation is not atomic: a second process started alongside it finds the directory without `objects/` and fails `error: While opening repository /var/lib/flatpak/repo: opening repo: opendir(objects): No such file or directory`. `flatpak override` hits it too, because it opens the repo first. `flatpak-cursor-path.service` and `bazaar-host-etc.service` ran unordered and the loser left the first boot `degraded`. The chain is now `flatpak-cursor-path` → `bazaar-host-etc` → `flatpak-preinstall` (`After=`/`Before=` in the units). Reproduce without a VM by pointing two concurrent `flatpak override --user` at a fresh `FLATPAK_USER_DIR`: 7/30 parallel runs failed with that error, 0/30 serial (host Flatpak 1.18.3, 2026-10-21). A new unit that runs any `flatpak --system` command at boot must join the chain.
- The `flatpak` binary is already in the image transitively (see § above); no explicit dep needed.
- **Preinstall apps, not runtimes, or pin the runtime.** `starlit-update`'s units run `flatpak uninstall --unused` after each update (#1910). That removes any runtime or extension no installed app or runtime references, unless it is pinned (`flatpak pin`). Flatpak pins a runtime automatically when it is installed explicitly by name, so a user's own `flatpak install <runtime>` survives. An app's runtime is installed as a dependency and stays unpinned, which is correct: once no app uses it, it should go. A runtime krytis preinstalls by name for its own sake would need `flatpak pin` too. On melog on 2026-12-05 (Flatpak 1.18.4), the first `--system` pass listed six refs, about 940 MB: `GL32.default` and `codecs_extra.i386` on `25.08-extra` (Steam had moved to 26.08), `openh264` 2.5.1, `KStyle.Adwaita` 6.9, and `Wine.gecko`/`Wine.mono` `stable-25.08`. Three explicitly installed runtimes were reported as pinned and kept. Preview a run with `echo n | flatpak uninstall --system --unused`: it prints the list, and the `n` aborts at the prompt.
- The bootc-installer flatpak (`org.bootcinstaller.Installer`) lives only in the live ISO overlay — it is not part of the OCI image — so no firstboot removal service is needed. Dakota's `bluefin-remove-installer.service` exists because their image includes it; krytis's does not.
- **Bazaar is `io.github.kolunmi.Bazaar`**, a standalone flatpak app-store frontend — not GNOME Software. It is installed as a flatpak (via the preinstall service), not as a BST element.
- Bazaar's curated page and blocklist are a separate element, `elements/config/bazaar-config.bst`, not part of the preinstall service. See § Bazaar curated config and the host-etc permission below.

## Bazaar curated config and the host-etc permission

`elements/config/bazaar-config.bst` installs `files/bazaar/` as `/etc/bazaar/{bazaar,curated,blocklist}.yaml`, plus `bazaar-host-etc.service`, a boot-time oneshot that runs `flatpak override --system --filesystem=host-etc:ro io.github.kolunmi.Bazaar` (#245). What it took to get there:

- **The config paths are compiled in, not searched.** The Flathub manifest (`flathub/io.github.kolunmi.Bazaar`, `io.github.kolunmi.Bazaar.yaml`) builds with `-Dhardcoded_main_config_path=/run/host/etc/bazaar/bazaar.yaml`, and upstream (`gitlab.gnome.org/World/bazaar/docs/overview.md` § Comptime Configuration) says that without it Bazaar never reads a main config. krytis's `bazaar.yaml` points at the other two files through `curated-config-paths` and `yaml-blocklist-paths`. The manifest also compiles in `/run/host/etc/bazaar/config.yaml` (a curated config) and `blocklist.txt` (a TXT blocklist), and `bz-application.c` adds both to its lists unconditionally, so a file created at either path is loaded *as well*. Don't create them: one curated file and one YAML blocklist, both named in `bazaar.yaml`, keep a single place to look.
- **Without the override, `/run/host/etc` doesn't exist in the sandbox.** `flatpak run --command=sh io.github.kolunmi.Bazaar -c 'ls /run/host/etc'` fails with "No such file or directory". The failure is silent: no Curated tab, no log line. Upstream only shows the tab "if Bazaar is provided a non-zero amount of curated configs", so a missing tab is the one symptom.
- **`host-etc:ro` is enough.** With a `--user` override of `host-etc:ro`, `/run/host/etc/os-release` is readable and `touch /run/host/etc/probe` fails "Read-only file system" (checked 2026-10-12 against Bazaar 0.9.7).
- **Grant it with `flatpak override`, not Bluefin's tmpfiles `L` symlink.** projectbluefin/common and Aurora ship `L /var/lib/flatpak/overrides/io.github.kolunmi.Bazaar - - - - /usr/share/ublue-os/flatpak-overrides/io.github.kolunmi.Bazaar`, and upstream's overview recommends it. On krytis the link target sits in read-only `/usr`, so the override file becomes unwritable and any later `flatpak override --system io.github.kolunmi.Bazaar` fails with `EROFS`. `flatpak override` merges into a mutable keyfile in `/var`, as `files/flatpak-preinstall/flatpak-cursor-path.sh` already does for the global override (#949).
- **`flatpak override` succeeds for an app that isn't installed yet**: `flatpak override --user --filesystem=host-etc:ro com.example.NotInstalled` returns 0 and writes the file. So the unit doesn't need Bazaar installed. It is still ordered against `flatpak-cursor-path.service` and `flatpak-preinstall.service`, for the repo-creation race in § Flatpak Pre-install Service Pattern.
- **`mise run boot-test` asserts the override landed.** It reads `/var/lib/flatpak/overrides/io.github.kolunmi.Bazaar` in the booted VM and fails unless it contains `host-etc:ro`. A failed unit already fails the run; this catches the unit succeeding without the file appearing. The check doesn't depend on Bazaar being installed yet, since the override doesn't.
- **Schema: Bazaar 0.9's typed rows.** `curated.yaml` is `rows:` of `- banner:` and `- section:` items, with `appids: list:` under each section. The legacy root-level `css:` + `rows: - sections:` form is rejected by 0.9+ (projectbluefin/common/docs/skills/bazaar.md). Verified against Flathub stable 0.9.7 on 2026-10-12 (`flatpak remote-info flathub io.github.kolunmi.Bazaar`). Any string scalar also takes a `{en: …, fr: …}` language map, so `curated.yaml` uses map form for titles and subtitles.
- **Banners need no image.** `banner.light-color` and `banner.dark-color` take a colour or a CSS gradient (`gitlab.gnome.org/World/bazaar/docs/example.yaml`), so krytis needs no art, no `djxl` step and no binary asset. Bluefin's banners are JXL branding art from its own submodule.
- **Test all three files without root or a rebuild.** Inside the sandbox `/run/host` is a tmpfs the user can write, so the files can be placed at the exact path Bazaar reads. Stop the running instance with `flatpak kill io.github.kolunmi.Bazaar`, copy `files/bazaar/*.yaml` under `~/.var/app/io.github.kolunmi.Bazaar/` (the sandbox always sees that directory), then run `flatpak run --command=sh io.github.kolunmi.Bazaar -c 'mkdir -p /run/host/etc/bazaar && cp ~/.var/app/io.github.kolunmi.Bazaar/<dir>/*.yaml /run/host/etc/bazaar/ && exec bazaar'`. That exercises the real `bazaar.yaml`, including its paths to the other two files. Don't use `--extra-blocklist` for this: it appends to the TXT-blocklist list (`bz-application.c`), so it can't load a YAML blocklist. `--extra-curated-config` works for a curated file on its own.
- **Screenshots and driving the UI headlessly.** A locked host session refuses screenshots. This was done with a nested `niri -c <cfg>` before #1567 removed niri; umbriel's wlroots has no wayland backend to nest in (`desktop.md` § Smoke-testing a wlroots compositor headlessly), so use a headless umbriel instead. Bazaar exports `app.search` and `app.preferences` on D-Bus, so `gdbus call --session --dest io.github.kolunmi.Bazaar --object-path /io/github/kolunmi/Bazaar --method org.gtk.Actions.Activate search "[<'zed'>]" '{}'` checks a blocklist entry without input injection. No action opens the Curated tab. GTK's Broadway backend (`gtk4-broadwayd` is in the runtime) does accept clicks from a browser, but 0.9.7 aborts on a `broadway-output.c` assertion within seconds of the Explore carousel animating, so click Curated straight away.
- **`hide-auto-update-options: true` doesn't always hide the group.** Bazaar 0.9.7 shows "App Updates" whenever its own `auto-update` gsetting is on (`bz-preferences-dialog.blp`). The default is off, so a fresh user doesn't see it, but a user who already switched it on keeps it so they can switch it off again. Seeing the group while testing on an existing account isn't a config failure; check `flatpak run --command=gsettings io.github.kolunmi.Bazaar get io.github.kolunmi.Bazaar auto-update` first.
- **What isn't ported, and why.** Bluefin's `hooks.py` dialogs steer JetBrains/VS Code/VSCodium/Zed installs to Homebrew or `ujust`, which krytis doesn't have. Its `bazaar.service` user unit keeps `bazaar-daemon` running for auto-updates and search. krytis runs no Bazaar daemon: `starlit-update`'s system and user timers update Flatpaks, and the SearchProvider D-Bus-activates for the opt-in `bazaarsearch` plugin (#1909).
- **A second `bazaar-daemon --no-window` opens a window.** Turning on Bazaar's own automatic updates (Preferences → App Updates) asks the Background portal for autostart, which writes `~/.config/autostart/io.github.kolunmi.Bazaar.desktop` with `Exec=flatpak run --command=bazaar-daemon io.github.kolunmi.Bazaar --no-window`. Only niri had a working Background backend, so since #1567 a fresh toggle shouldn't write the file (Umbriel pins Background to `none`, #1055), but an account that toggled it under niri keeps it. systemd's XDG autostart generator turns that file into `app-io.github.kolunmi.Bazaar@autostart.service` under umbriel too. Until #1909 it raced krytis's own `autostart` spawn; it can still race a D-Bus activation from the `bazaarsearch` plugin, or a second login. The loser can't take the bus name `io.github.kolunmi.Bazaar.SearchProvider`. It logs `App already running, forwarding` and sends `Relaunch` with its own argv, `--no-window` included. The winner then runs `/app/bin/bazaar --no-window`, and the GUI prints `--no-window only works with bazaar-daemon` and opens its window (`src/bazaar-daemon.c` `forward_to_running_daemon`/`handle_relaunch`, unchanged from 0.9.7 to 0.9.9). To reproduce, `flatpak kill io.github.kolunmi.Bazaar` and run the command above twice: the first prints `staying headless`, the second starts a `/app/bin/bazaar --no-window` process. Fix an affected account by deleting the autostart file. Updates keep working, because `starlit-update`'s timers run them. Switching the toggle off and on again wrote the file back under niri. krytis can't mask the file from `/etc/xdg/autostart`, because a same-named file in `~/.config/autostart` wins. Only a daemon that ignores a forwarded `--no-window` fixes it for good, and that change belongs upstream (gitlab.gnome.org/World/bazaar). As of 2026-10-24, a search found no upstream issue for it.
- **The app lists come from `docs/design/bazaar-curated-candidates.md`.** That doc records why each Bluefin pick was kept or dropped, and its *Contract with the wiring* rules apply to every list change: each ID must pass `flatpak remote-info flathub <id>`, and no ID may also be in `blocklist.yaml`, because the blocklist wins and the tile silently never renders. A delisted, renamed or blocked ID shows no tile and logs nothing.

## Flatpak sandboxing: Discord RPC and game detection

*Source: live diagnosis 2026-08-14 — issues #591 (RPC socket path) and #595
(game detection). Read those before touching either.*

Two separate mechanisms, two separate verdicts. Do not conflate them.

**Equibop left the sandbox from #609 to #1194, then went back in.** The native
element `desktop/equibop.bst` held `discord-ipc-0` in the real `$XDG_RUNTIME_DIR`
and shared the host PID namespace, so both mechanisms below worked with no bridging
and no overrides. #1194 removed it once `desktop/presence-bridge.bst` (#1152) gave
flatpak clients host-side game detection. Equibop is now the `org.equicord.equibop`
flatpak on the Bazaar curated page, krytis ships no native Discord client, and
everything that follows applies to every client a user can install.

**`$XDG_RUNTIME_DIR/discord-ipc-N` is namespaced per app.** Inside any sandbox
that path is backed by `$XDG_RUNTIME_DIR/.flatpak/<app-id>/xdg-run/discord-ipc-N`
on the host — never by a shared location. A client's socket is host-visible, but
only under **its own** app ID, so a consumer probing the canonical path finds its
own empty slot. The `$TMPDIR`/`/tmp` fallbacks every RPC library also tries are
private per sandbox and never bridge either.

Consequences that cost real time to rediscover:

- **`--filesystem=xdg-run/discord-ipc-0` is a no-op.** flatpak can only bind a
  path that already exists on the host, and this one never does. Granting it —
  globally or per app — changes nothing. `xdg-run/app/com.discordapp.Discord`
  *does* work, because Discord's wrapper relays its socket there with `socat`.
- **A host symlink at the canonical path breaks clients that claim it.** Discord
  and Vesktop each create a real socket at `$XDG_RUNTIME_DIR/discord-ipc-0`
  inside their sandbox; a host-side object bound over it makes launch fail with
  `bwrap: Can't make symlink at …: destination exists and is not a symlink`.
  The native Equibop element was unaffected because it had no sandbox; the
  `org.equicord.equibop` flatpak runs its RPC server (`arrpc-bun`, per the
  `flathub/org.equicord.equibop` manifest) inside its sandbox, so assume it
  behaves like Vesktop (not tested). So the obvious user-tmpfiles
  `L %t/discord-ipc-0 → …` fix is not safe by itself.
- **flatpak leaves a stub at every granted `xdg-run/` path** in
  `.flatpak/<app-id>/xdg-run/`, and it outlives the host original. If something
  occupied the host path when the app started, the stub is that (a symlink, in the
  #591 experiments). If nothing did, it is an **empty regular file**. On 2026-10-09
  a system-wide override granting `xdg-run/discord-ipc-0`
  (`/var/lib/flatpak/overrides/global`, set 14:17) had left one in six apps, each
  dated to that app's next launch (14:21–14:48,
  `stat -c '%F %y %n' $XDG_RUNTIME_DIR/.flatpak/*/xdg-run/discord-ipc-0`). Clear
  them between experiments, keeping real sockets:
  `for f in $XDG_RUNTIME_DIR/.flatpak/*/xdg-run/discord-ipc-0; do [ -S "$f" ] || rm -f "$f"; done`
- **`rpc-bridge` has no entry for the Equibop flatpak.** Wine/Proton games under
  Faugus get RPC via `c:\windows\system32\discord\bridge.exe --service`, whose
  fixed search order covers the canonical path, Discord's `app/` relay and the
  Vesktop and Discord flatpaks, but not `.flatpak/org.equicord.equibop/`. While the
  native element existed its socket sat at the canonical path, which rpc-bridge
  probes first. Since #1194, a game's own RPC has no route to Equibop, and a game
  shows only if presence-bridge detects it (inferred from the search order, not
  tested live). The full order is in presence-bridge
  [`ipc.md` § Finding clients](https://github.com/kitten-lily/presence-bridge/blob/main/docs/skills/ipc.md#finding-clients).

**Game detection can never work in flatpak.** Discord matches running processes
against a known-executable list, and a flatpak app is in its own PID namespace:
`NSpid: 8712 7`, 18 visible PIDs against 485 on the host, the game's PID simply
absent. There is no override — `--share` accepts only `network` and `ipc`,
`--allow` only `devel`/`multiarch`/`bluetooth`/`canbus`/`per-app-dev-shm`.
Binding host `/proc` does not help; the namespace hides the PIDs, not the mount.

So a title with no RPC support of its own (World of Warcraft holds zero Discord
sockets) shows **no presence at all** under a flatpak Discord, and the same
combination works natively. That is expected behaviour, not a regression to
chase. The fix is a host process that detects games on the client's behalf:
[kitten-lily/presence-bridge](https://github.com/kitten-lily/presence-bridge)
(#595 option 2, `docs/design/presence-bridge.md`), which krytis installs disabled;
users opt in with `mise presence-bridge:enable`. What a host-side detector has to
know is recorded there, not here. That covers matching on argv0, the size of
Discord's detectable list, finding client sockets, and treating the socket peer as
untrusted. See presence-bridge's
[`detection.md`](https://github.com/kitten-lily/presence-bridge/blob/main/docs/skills/detection.md)
and [`ipc.md`](https://github.com/kitten-lily/presence-bridge/blob/main/docs/skills/ipc.md).

### Debugging without false negatives

One sandbox trap, which produced a wrong conclusion during the original diagnosis:

| Symptom | Reality |
|---|---|
| `strings … \| grep …` inside a sandbox returns nothing | `strings` is **not in the freedesktop runtime**; scan `/var/lib/flatpak/app/<id>/current/active/files/` from the host |

The IPC-side traps and the handshake liveness probe moved to presence-bridge's
[`ipc.md`](https://github.com/kitten-lily/presence-bridge/blob/main/docs/skills/ipc.md):
`find` missing the sockets, the runtime-appended `discord-ipc-` digit, and
intermittent handshake timeouts.

## NetworkManager Is Present and Running, Despite the networkd-Only Stack

Until #1890 (2026-12-04), krytis's own elements only configured `freedesktop-sdk.bst:vm/config/networkd.bst` + `vm/config/resolved.bst`, and nothing in `elements/` had a `depends:` on `core-deps/NetworkManager.bst`. Despite that, `NetworkManager.service` was active and enabled on a real deployed image (confirmed via `systemctl is-active NetworkManager`, `busctl list` showing `org.freedesktop.NetworkManager`, and `/usr/manifest.json` listing `core-deps/NetworkManager.bst`). A plain `grep -rl NetworkManager elements/` (or even a manual BFS over the two staged-junction trees starting from the wrong set of seed files) will wrongly conclude it isn't there — do not trust that conclusion without checking a live system.

The chain it arrived through:

```
stacks/desktop.bst
  → gnome-build-meta.bst:core/nautilus.bst
    → gnome-build-meta.bst:core-deps/localsearch.bst   (Tracker Miners successor, file-content indexing)
      → (runtime depends) gnome-build-meta.bst:core-deps/NetworkManager.bst
```

`core-deps/upower.bst` arrived the same way, through `core-deps/power-profiles-daemon.bst` and Nautilus.

**Declare what you rely on, even when it's already in the image** (#1890). This section used to conclude that elements could assume `org.freedesktop.NetworkManager` and `org.freedesktop.UPower` without a dependency. That was how krytis came to depend on Nautilus for its networking: NetworkManager is the network manager in use and noctalia's network panel drives it, yet dropping Nautilus (the Luciole trial, #1845) would have removed it silently. The same audit (2026-12-04, #1862) found flatpak and `xdg-desktop-portal` hanging off the xdp-gnome/xdp-gtk backends, bluez off pipewire, and gcr-4 (the ssh-agent `config/ssh-agent-env.bst` points at) off krytis-prompter. #1890 declared all of them where they're relied on: NetworkManager in `stacks/base-system.bst`, flatpak, `xdg-desktop-portal`, bluez and UPower in `stacks/desktop.bst`, and gcr in `config/ssh-agent-env.bst`. A D-Bus name, a unit or an exec'd binary never shows in DT_NEEDED, so `mise run vestigial-deps` can't see these edges; `config/greetd-config.bst`'s `kbd` entry is the same pattern for an exec'd binary.

**NetworkManager brings in the whole cellular stack, and krytis deletes it at compose time** (#2128). `core-deps/NetworkManager.bst` depends on fdsdk's `components/modemmanager.bst` (which pulls in libmbim, libqmi and libqrtr-glib), `core-deps/mobile-broadband-provider-info.bst` and `components/ppp.bst`. Neither machine has a WWAN modem, so `config/modem-removal.bst` removes ModemManager, `mmcli`, the mbim/qmi tools and libraries, NetworkManager's `libnm-device-plugin-wwan.so` and the carrier database through integration commands, instead of rebuilding NetworkManager with `-Dmodem_manager=false`. Because the compose runs before `oci/krytis/image.bst` applies the presets, deleting `ModemManager.service` also means its `multi-user.target.wants` link and `dbus-org.freedesktop.ModemManager1.service` alias are never created. Two things must stay: **libmm-glib** (with its typelib), because `libnm-wwan.so` links it and the Bluetooth device plugin links `libnm-wwan.so` for Bluetooth DUN (`ldd` on `libnm-device-plugin-bluetooth.so`); deleting it breaks NetworkManager's Bluetooth support. And **ppp**, which the NetworkManager ppp plugin also uses for PPPoE. Before adding a path to the element's `rm` list, check what still links the file (`ldd` or `readelf -d` over `/usr/bin`, `/usr/libexec` and NetworkManager's plugin directory on a booted image); the `rm` calls have no `-f`, so a path an update renames fails the build instead of silently surviving.

**How to check what's really on a live krytis image** (more reliable than grepping this repo): read `/usr/manifest.json` on the booted system. It's produced by `elements/oci/krytis/manifest.bst` (`kind: collect_manifest`) and lists every module in the actual build closure with its `x-cpe` product/version:

```python
import json
mods = json.load(open('/usr/manifest.json'))['modules']
names = {m['name'] for m in mods}
'core-deps/NetworkManager.bst' in names  # True
```

This is ground truth for "is X in the image" — the source-tree dependency graph is not, since transitive `depends:` chains inside `freedesktop-sdk`/`gnome-build-meta` junctions are not always obvious from krytis's own files.

**Consequence discovered 2026-09-16, now fixed by `config/networkd-mask.bst`:** because NetworkManager claims every physical interface before `systemd-networkd`'s own `.network` matching ever runs (confirmed live — `networkctl status <iface>` stays `Network File: n/a` / `(unmanaged)` even with an explicit `Unmanaged=yes` override and a full `systemd-networkd` restart), networkd never manages anything and its aggregate online state (`/run/systemd/netif/state`'s `ONLINE_STATE=`) is permanently `offline`. Two real breakages traced back to that one wrong signal: `systemd-timesyncd` never attempts a sync (registers NTP servers, then does nothing — verified with `SYSTEMD_LOG_LEVEL=debug`, on two different networks, with DNS bypassed via a literal server IP, and after a forced NetworkManager reconnect — nothing ever triggers it), and `network-online.target`'s static `Requires=systemd-networkd-wait-online.service` burns its full ~2 minute internal timeout on every single boot before failing, delaying everything else gated on that target (`starlit-update.service`, `podman-restart.service`, `flatpak-preinstall.service`, `fwupd-refresh.service`, `systemd-sysupdate.service`) even though `NetworkManager-wait-online.service` itself succeeds in ~5s. `config/networkd-mask.bst` masks `systemd-networkd.service` and `systemd-networkd-wait-online.service` (symlink to `/dev/null`, not a preset `disable` — a required-but-disabled unit is still resolvable and still blocks; only a real mask makes systemd's dependency resolution treat it as absent). The "networkd-only stack" framing in this section's title is aspirational, not current reality — NetworkManager is the only thing actually managing interfaces on a real krytis boot, and since #1890 it is declared as such.

**What `vm/config/networkd.bst` actually ships** (corrected 2026-10-14; this section and the mask's header used to say it supplies the default `.link` files' MAC/naming policy, which is false):

- **No `.link` files.** `99-default.link` comes from systemd itself: `files/fakecap-manifest.tsv` attributes it to `core-deps/systemd-base.bst`/`core-deps/systemd.bst`.
- **`20-wired.network`** (`Name=e*`, `DHCP=ipv4`) and a `networkd.preset` that reads `enable systemd-networkd.preset`. That names a unit that doesn't exist, so the preset is inert.

Sources: fdsdk's `elements/vm/config/networkd.bst` and `files/systemd-networkd/`, identical in every staged fdsdk tree under `.bst/staged-junctions/`; zirconium-hawaii `f40096e`, which dropped both `networkd.bst` and `resolved.bst` from its image.

The `.network` file is dormant only because networkd is masked. If the mask is lifted while NetworkManager is still present, it comes back as a second DHCP configuration on every `e*` interface. The mask stays either way.

## resolv.conf and /etc/hosts Are Already Covered — No network.bst Needed

dakota ships `elements/bluefin/network.bst`, doing two things: (1) a tmpfiles.d rule symlinking `/etc/resolv.conf` to systemd-resolved's stub resolver, (2) a static `/etc/hosts` with `localhost` entries. Porting this to krytis (#176) looked plausible but both are already transitively covered — verified via `grep`ping the staged fdsdk junction (`.bst/staged-junctions/freedesktop-sdk.bst/<hash>/`) and confirming live on a booted image:

1. `/etc/resolv.conf` symlink: systemd itself ships `/usr/lib/tmpfiles.d/systemd-resolve.conf` (`L! /etc/resolv.conf - - - - ../run/systemd/resolve/stub-resolv.conf`) as part of the systemd package. `files/fakecap-manifest.tsv` attributes it to `core-deps/systemd-base.bst`/`core-deps/systemd.bst`. It does not come from `freedesktop-sdk.bst:vm/config/resolved.bst`. That element (in `elements/stacks/base-system.bst`) adds only `/etc/systemd/resolved.conf` with `DNSSEC=no`, plus a `resolved.preset` that reads `enable systemd-resolved.preset`: a nonexistent unit, so the preset is inert (fdsdk `elements/vm/config/resolved.bst` and `files/systemd-resolved/`; corrected 2026-10-14). Keep that element for `DNSSEC=no` if you want that behaviour; the stub symlink doesn't depend on it. Dakota's version is redundant, not a gap-filler.
2. `/etc/hosts`: fdsdk's `components/hosts.bst` ships the identical two-line file, pulled in transitively as a runtime-minimal dep — no krytis element needed.

**Caveat — "covered" is not "unimportant".** Because the image's `nsswitch.conf` hosts line
is `mymachines resolve [!UNAVAIL=return] files myhostname dns`, no glibc program ever reads
`/etc/resolv.conf`; the trailing `dns` module is unreachable. That file is load-bearing for
exactly one class of program: statically linked binaries with no NSS, of which
`core/mise.bst` (musl static-pie) is the one shipped in the image. A missing or stale
`/etc/resolv.conf` therefore presents as "`mise` gets DNS errors, everything else on the
machine is fine." See [`mise.md`](mise.md) § The shipped `mise` is musl-static — it is the
one binary that needs `/etc/resolv.conf`.

Lesson: before porting a dakota element to krytis, check the target files against what fdsdk/gnome-build-meta already ship (staged junction tree under `.bst/staged-junctions/`, or ground-truth via `/usr/manifest.json` + reading the live file on a booted image per the NetworkManager section above) — "dakota has an element for X" does not imply "krytis needs an element for X."

## Upstream Project Renames (2026)

| Project | Old URL | Current URL |
|---|---|---|
| cage | `Hjdskes/cage` (sr.ht) | `github_files:cage-kiosk/cage` |
| wlr-randr | `sr.ht/~emersion/wlr-randr` | `freedesktop_files:emersion/wlr-randr` |
| noctalia-shell | `noctalia-dev/noctalia-shell` | `github:noctalia-dev/noctalia` (`git_repo`) |
| kmscon | `Aetf/kmscon` (personal fork) | `github:kmscon/kmscon` (`git_repo`) |
| libtsm | `Aetf/libtsm` (personal fork) | `github:kmscon/libtsm` (`git_repo`) |

Always verify the canonical URL when vendoring a source for the first time.

## fdsdk mesa doesn't expose `egl.pc` / `glesv2.pc` — `components/mesa-headers.bst` puts them back

Even with mesa built `-Degl=enabled -Dgles2=enabled`, a plain `dependency('egl')` or `dependency('glesv2')` in a consuming project's meson.build will fail to resolve, regardless of `PKG_CONFIG_PATH` pointing at mesa's `GL/default/lib/pkgconfig` (see the prepend-mesa-env pattern above). `freedesktop-sdk.bst:components/libglvnd.bst` deliberately `rm`s `egl.pc`, `gl.pc`, `glesv2.pc`, and `glesv1_cm.pc` from its own install output and builds with `-Dheaders=false`, and mesa's own `GL/default` split only ships `gbm.pc`/`libdrm*.pc`.

**But the `.pc` files are recoverable, and that is now the standing fix.** `freedesktop-sdk.bst:components/mesa-headers.bst` regenerates `egl.pc`, `glesv2.pc` and `gl.pc` (plus the EGL/GLES2/KHR headers) at the *standard* `%{libdir}/pkgconfig`, so `dependency('egl')`/`dependency('glesv2')` resolve with no `PKG_CONFIG_PATH` trickery. `libEGL.so.1`/`libGLESv2.so.2` themselves still come from `components/libglvnd.bst`, already a runtime dep of `extensions/mesa/mesa.bst`. `desktop/wlroots.bst` build-depends on it to compile `-Drenderers=gles2,vulkan` (`e3edc13`, needed by `desktop/umbriel.bst`'s umbrielfx, a GLES2-only renderer that `#include`s `<wlr/render/egl.h>`); `desktop/cage.bst` and `desktop/noctalia-greeter.bst` carry it for the same reason, since wlroots' `.pc` then lists `egl`/`glesv2` in `Requires.private`. Under `-Drenderers=auto` and without mesa-headers, gles2 was silently skipped — no error, just a missing renderer.

**It is not only a meson concern.** Zig's `linkSystemLibrary("egl", .{ .use_pkg_config = .force })` hits the same wall, and `desktop/seance.bst` was the non-meson consumer until it left the image (#1868): its `build.zig` aborted before any compilation unless `pkg-config --exists gl egl` succeeds. mesa-headers' split-rule is `devel: '/**'`, so `build-depends`-only adds nothing to the image. When the app links `-lGL`/`-lEGL` for real, also name `components/libglvnd.bst` in `depends:` — it ships the `libGL.so`/`libEGL.so` devel symlinks, and mesa-headers only *`runtime-depends`* on it, so a build-only dep's runtime deps never reach the image.

`libepoxy` (dlopen-based GL/EGL loading, no `.pc` needed at compile time) is the other way out, and it is what upstreams reach for when they write `dependency('egl', required: false)`. It is no longer the branch krytis takes: since mesa-headers landed, noctalia-greeter's optional `dependency('egl')`/`dependency('glesv2')` **succeed**, so the greeter compositor links `libEGL.so.1`/`libGLESv2.so.2` directly (both already ship via `extensions/mesa/mesa.bst` → `components/libglvnd.bst`). `desktop/noctalia-greeter.bst` still lists `components/libepoxy.bst` in `depends:`, but the epoxy fallback is not exercised — don't read that dependency as evidence the gap is unfixed.

**Check whether the code actually uses epoxy before trusting the meson fallback.** libepoxy only works for code written against `<epoxy/egl.h>`/`<epoxy/gl.h>`. It ships no `<EGL/…>` or `<GLES2/…>` headers, and it exports `epoxy_*` symbols that its own headers map to the `egl*`/`gl*` names with macros. A `dependency('epoxy')` fallback in a meson file therefore says nothing about the sources. Noctalia's UI library (vendored in-tree by `desktop/luciole.bst`, #1649) falls back from `egl` to `wayland-egl` to `epoxy` in `lib/meson.build`, yet `lib/render/gl_shared_context.cpp` includes `<EGL/eglext.h>` and calls `eglQueryString`/`eglGetProcAddress` directly. Without mesa-headers, meson setup would pass (it picks `wayland-egl.pc` and `epoxy.pc`), and the build would then fail at compile or link time. Before choosing the epoxy path, grep the sources for `#include <epoxy/` versus `#include <EGL/`.

**The same `lib/` arrives in other noctalia-dev repos through ref bumps, so expect a tracker PR to fail on it.** Upstream syncs the UI library into each consumer with `tools/sync-lib.sh`. `desktop/xdg-desktop-portal-umbriel.bst` picked it up in upstream `ed91d04` ("replace GTK by noctalia-ui lib"), and the automated ref bump (#1659) failed in `Build changed elements` because the element still had GTK's deps and none of the library's. The failure is a hard one: upstream also turned `picker` from a `feature` (`auto`) into a `boolean` defaulting to true, so a missing dependency fails meson setup instead of quietly dropping the picker. The fix is `desktop/luciole.bst`'s dependency set. Build-depends: `components/mesa-headers.bst` and `desktop/stb.bst`, because `lib/meson.build` has_header()-checks `stb/stb_image_resize2.h`. Depends: `libglvnd`, `libxkbcommon`, `freetype`, `fontconfig`, `harfbuzz`, `pango`, `glib` and `cairo`. The codec pack (librsvg, libwebp, libjxl) is only needed if the consumer sets `noctalia_ui_build_codecs` before `subdir('lib')`. When a noctalia-dev tracker PR fails, check whether the bump added a `lib/meson.build` before reading the build log.

If a new element's meson.build has a hard `dependency('egl')`/`dependency('glesv2')` requirement, reach for `mesa-headers.bst` first. Disabling the feature is the answer only when the element genuinely does not want GPU rendering — `elements/desktop/kmscon.bst` sets `-Dvideo_drm3d=disabled -Drenderer_gltex=disabled` and stays on the software DRM2D backend because a text console has no use for it, not because the `.pc` files are unobtainable.

**A justification with two reasons rots asymmetrically — and the surviving half hides it.** `elements/desktop/kmscon.bst`'s header comment used to give (a) "libglvnd strips `egl.pc`/`glesv2.pc` so `dependency('egl')`/`dependency('glesv2')` can't resolve" *and* (b) "a text console has no need for GPU-accelerated rendering anyway". `mesa-headers.bst` falsified (a) and left (b) untouched, so the settings stayed correct and nothing ever failed — which is exactly why the dead half sat there from the mesa-headers landing until #860 found it. The element now states (b) as the reason and records (a) as superseded, because deleting it outright would invite the next reader to "fix" kmscon by enabling DRM3D. **When a change falsifies one clause of a multi-clause rationale, the comment still reads as true; grep for the *claim*, not for a symptom.**

## Enabling one instance of a templated getty-replacement unit, never the bare template

Some VT console emulators (kmscon's `kmsconvt@.service`, similarly `agetty@.service`) ship an `[Install]` section with `Alias=autovt@.service` and `DefaultInstance=tty1` — enabling the bare template (`systemctl enable kmsconvt@`) makes systemd-logind spawn it in place of `getty@tty1`, i.e. VT1. If VT1 is already owned by another service (greetd, in krytis), do **not** enable the bare template. Enable only the specific instances you want, so each instance's `Conflicts=getty@%i.service` only conflicts with that VT's getty, leaving VT1 untouched.

**Do not do that with `enable kmsconvt@tty2.service` lines in a system-preset file.** `systemctl preset-all` iterates unit *files*, and a template instance is not a file, so it never acts on an instance named only in a preset file — the lines are silently inert. And once no rule matches the *bare* template, preset-all falls through to its default `enable` policy and enables `DefaultInstance=tty1`, which is precisely the VT1 preemption you were avoiding. This shipped in krytis and started kmscon on greetd's VT on every boot (#503).

Instead, enable the instances with static `.wants` symlinks in the vendor unit path, and add `disable` rules for **every** unit the package ships that carries an `[Install]` section — the bare template *and* its non-template siblings (see below):

```yaml
  install-commands:
  - |
    wants_dir="%{install-root}%{indep-libdir}/systemd/system/getty.target.wants"
    mkdir -p "${wants_dir}"
    for vt in tty2 tty3 tty4; do
        ln -s "../kmsconvt@.service" "${wants_dir}/kmsconvt@${vt}.service"
    done

    preset="%{install-root}%{indep-libdir}/systemd/system-preset/80-kmscon.preset"
    install -Dm644 /dev/null "${preset}"
    cat > "${preset}" <<'EOF'
    disable kmsconvt@.service
    disable kmscon.service
    EOF
```

`preset-all` only writes to `/etc`, so it can neither create nor remove the `%{indep-libdir}` symlinks. Two gotchas when checking the result:

- `systemctl is-enabled kmsconvt@tty2.service` reports **`static`**, not `enabled` — that is the expected label for a unit enabled from the vendor unit path. The dependency is still real; systemd ships `sysinit.target.wants/systemd-firstboot.service` the same way. Assert `systemctl show -p Wants --value getty.target` instead.
- Never `systemctl enable` the instances, in an image or by hand: that materialises the `Alias=autovt@.service` symlink, after which `autovt@ttyN.service` resolves to kmscon rather than `getty@.service` and logind spawns kmscon on any VT switch.

### The fall-through applies to the package's other units too, not just the template

Closing the hole for the bare template is not enough. `preset-all`'s default `enable` policy catches **every** unit file with an `[Install]` section that no rule matches, so a package shipping more than one installable unit needs a rule for each.

kmscon ships two: `kmsconvt@.service` (the per-VT template) and a bare `kmscon.service` — a seat daemon with `WantedBy=multi-user.target` that runs `kmscon` with no `--vt` and with upstream's `--switchvt [on]` default. #503 added a rule for the template only, so the seat daemon kept falling through and shipped enabled. It picked a VT for itself (`/dev/tty2`, colliding with `kmsconvt@tty2.service`), switched the foreground VT off tty1 at `multi-user.target`, and modeset the primary output:

```console
$ ps -eo pid,args | grep '[k]mscon'
1077 kmscon                          # kmscon.service — no --vt, switchvt on
1078 kmscon --vt=tty2 --no-switchvt  # kmsconvt@tty2
$ journalctl -b -u kmscon.service | grep Display
kmscon[1077]: NOTICE: terminal: Display [DP] with backend [drm2d] ...
```

Two symptoms, one cause: a `login:` prompt on screen between the Plymouth splash and the greeter, and — because the greeter's tty1 logind session never went **active** — `noctalia-greeter-compositor` dying on wlroots' hard-coded `WAIT_SESSION_TIMEOUT` (`10000 // ms`, `backend/backend.c:35`, no retry) on every single boot, masked only by greetd's `Restart=always` (#711, #712).

**Audit rule when vendoring any element that ships systemd units:** list every unit with an `[Install]` section, and confirm each is either named by a preset rule or genuinely wanted enabled. `grep -l '^\[Install\]' /usr/lib/systemd/system/*` against a staged tree, cross-checked with `find /etc/systemd/system -name '*<pkg>*'` after `systemctl --root=<tree> preset-all`, catches this before it boots.

### User units fall through too

The same default-`enable` policy applies to `/usr/lib/systemd/user/`. The image's preset
step (`oci/krytis/init-scripts.bst`) also presets user units globally, so a user unit with
an `[Install]` section and no `user-preset` rule ships **enabled for every user**.
Leaving the preset out does not mean "off". `desktop/presence-bridge.bst` (#1152) was meant
to ship disabled. Its first build, with no preset file, produced
`/etc/systemd/user/graphical-session.target.wants/presence-bridge.service`, and
`systemctl --global is-enabled presence-bridge.service` printed `enabled` inside
`localhost/krytis:latest`. Ship `%{indep-libdir}/systemd/user-preset/80-<name>.preset`
containing `disable <unit>`. A user's own `systemctl --user enable` writes
`~/.config/systemd/user`, which the global preset never touches, so the opt-in still works.

### Keep `NAutoVTs` aligned with the VT layout — but never set `ReserveVT=0`

krytis's console map, once every owner is accounted for:

| VT | Owner | Set by |
|---|---|---|
| 1 | greetd | `greetd-config.bst` (`vt = 1`) |
| 2–4 | kmscon | `config/kmscon.bst` `getty.target.wants` symlinks |
| 5 | first-boot wizard (first boot only) | `krytis-firstboot.service` `TTYPath=/dev/tty5` |
| 6 | reserved rescue getty | logind's `ReserveVT` default |

`NAutoVTs` defaults to **6**, so logind will spawn an on-demand getty anywhere in
VT2–6 that isn't busy. VT2–4 are busy (kmscon starts them at boot), but once the
wizard releases tty5, `Ctrl+Alt+F5` gets a plain getty on the wizard's own VT.
`config/kmscon.bst` therefore ships `logind.conf.d/10-krytis-vts.conf` with
`NAutoVTs=4`, capping the on-demand range to kmscon's.

**Do not set `ReserveVT=0` to "tidy away" VT6.** logind starts a getty on the
reserved VT *unconditionally*, skipping the `vt_is_busy()` check
(`src/login/logind-core.c`, `manager_spawn_autovt()`); that same check order is
why VT6 keeps its getty even though `6 > NAutoVTs`. `logind.conf(5)` states the
intent: the reserved VT "will be marked busy unconditionally, so that no other
subsystem will allocate it … one login getty is always" available. On krytis it is
the *only* in-band way into a box whose greeter has wedged — root is locked
(`root:!unprovisioned`) and sshd ships `disable`d by preset — and after the
first-boot change the sole account is homed-managed with an encrypted home, which
adds a failure mode (`docs/skills/pam.md`) rather than removing one. It costs
nothing while unused: the getty unit is not even loaded until someone switches to
VT6.

Verify a change here without booting:

```console
$ systemd-analyze cat-config --root=<tree> systemd/logind.conf | grep -E 'NAutoVTs|ReserveVT'
#NAutoVTs=6
#ReserveVT=6
NAutoVTs=4          # from 10-krytis-vts.conf
```

See `elements/config/kmscon.bst`.

## Commit-SHA Source Pinning (Repos Without Release Tags)

GitHub's `archive/refs/heads/<branch>.tar.gz` regenerates on every push — the sha256 changes each time. Use a full commit SHA in the URL instead:

```yaml
sources:
- kind: tar
  url: github_files:org/repo/archive/<full-40-char-sha>.tar.gz
  ref: <sha256-of-the-tarball>
```

When the upstream repo is renamed (e.g. `noctalia-shell` → `noctalia`), GitHub will redirect the old URL but the alias expander won't follow it — update the URL to use the new repo name.

To get the tarball sha256 without BST:

```bash
curl -sL https://github.com/<org>/<repo>/archive/<sha>.tar.gz | sha256sum
```

## sdbus-cpp: Required CMake Flags

sdbus-cpp will build and vendor its own copy of libsystemd by default — this conflicts with fdsdk's systemd. Always pass `-DSDBUSCPP_BUILD_LIBSYSTEMD=OFF`:

```yaml
variables:
  cmake-local: >-
    -DSDBUSCPP_BUILD_CODEGEN=OFF
    -DSDBUSCPP_BUILD_DOCS=OFF
    -DSDBUSCPP_BUILD_TESTS=OFF
    -DSDBUSCPP_BUILD_EXAMPLES=OFF
    -DSDBUSCPP_BUILD_LIBSYSTEMD=OFF   # critical — prevents bundled libsystemd conflict
    -DBUILD_SHARED_LIBS=ON
```

## Journal Persistence Drop-in

Hard resets (power cut, test failure) lose journald's in-memory write buffer when `Storage=auto` (the default). If a journal directory already exists, `auto` IS persistent — but the unflushed buffer is still lost. Shipping a drop-in forces persistence AND frequent syncs so you capture logs from failing boots:

```yaml
- |
  conf="%{install-root}%{sysconfdir}/systemd/journald.conf.d/10-persist.conf"
  install -Dm644 /dev/null "$conf"
  cat > "$conf" <<'EOF'
  [Journal]
  Storage=persistent
  SyncIntervalSec=5s
  EOF
```

Install to `%{sysconfdir}` (→ `/etc/`) not `%{indep-libdir}` (→ `/usr/lib/`) so it applies at runtime without a factory overlay.

## BST Source Provenance API Warning

During element graph resolution, BST 2 may emit:

```
Dependency "<element>.bst" from project "freedesktop-sdk" doesn't use the source provenance API
```

This is **informational only — the build is not affected.** It means an element from the `freedesktop-sdk` junction predates BST 2's source provenance API (the mechanism that records upstream URL/commit/checksum for SBOM generation). As fdsdk updates those elements over time, the warnings disappear on the next junction track. No action needed on the Krytis side.

Relevance: SBOM generation is implemented (#40, `mise run sbom`) — elements emitting this warning appear as gaps in the SBOM (no upstream source info recorded). This is a known limitation scoped to junction dependencies. See `docs/skills/sbom.md` for the generation/attach flow.

## Font Installation Pattern

Fonts are non-ELF content — always set `strip-binaries: ""` and override `strip-commands: [":"]`.

Install paths:
- TTF/OTF files → `%{install-root}%{datadir}/fonts/<family-name>/`
- Fontconfig conf → `%{install-root}%{datadir}/fontconfig/conf.avail/` (fontconfig picks it up from there; no need to symlink into `conf.d/`)

**`base-dir: ""`** is required for tarballs that have no top-level wrapping directory (files extract directly into the source directory). Example: Nerd Fonts `NerdFontsSymbolsOnly.tar.xz` extracts `SymbolsNerdFont-Regular.ttf` at the root level rather than inside `NerdFontsSymbolsOnly/`. Without `base-dir: ""`, BST expects a single wrapping directory and errors if it doesn't find one.

```yaml
sources:
- kind: tar
  url: github_files:ryanoasis/nerd-fonts/releases/download/v3.4.0/NerdFontsSymbolsOnly.tar.xz
  base-dir: ""   # no wrapping dir in this tarball
  ref: <sha256>
```

## Option Names: Underscores Only

BST option names only allow alphanumeric characters and underscores. Hyphens silently fail:

```yaml
# ❌ silently broken
options:
  my-arch:
    type: arch

# ✅ correct
options:
  my_arch:
    type: arch
```

## Fontconfig Cache Must Be Baked into the Image

Fontconfig does not auto-generate its cache on a bootc image. After installing font elements, `fc-list` returns nothing and apps can't find fonts until `fc-cache` is run manually. Fix: run `fc-cache` in `oci/krytis/image.bst`, **not** in `oci/krytis/stack.bst`'s `integration-commands` — the cache has to be built after every font element has landed in the assembled sysroot, and `FONTCONFIG_SYSROOT` is what points `fc-cache` at `/layer`:

```yaml
# elements/oci/krytis/image.bst, config.commands
- |
  # FONTCONFIG_SYSROOT makes fc-cache read /layer/etc/fonts/fonts.conf, scan
  # /layer/usr/share/fonts/, and write /layer/usr/lib/fontconfig/cache/.
  FONTCONFIG_SYSROOT=/layer fc-cache -f
```

`image.bst` build-depends on `freedesktop-sdk.bst:components/fontconfig.bst` to get the binary.

Discovered by symptom: font file present at `/usr/share/fonts/…` on booted image, but `fc-list | grep <family>` returned nothing until `sudo fc-cache -f` was run manually.

## XCursor Themes

XCursor theme tarballs strip the single top-level `<theme-name>/` directory (BST default `kind: tar` behavior), leaving `cursors/` and `index.theme` at the staging root. The original theme dir name is gone — recreate it explicitly at the install destination:

```yaml
install-commands:
- |
  install -d "%{install-root}%{datadir}/icons/<theme-name>/"
  cp -r cursors "%{install-root}%{datadir}/icons/<theme-name>/"
  install -Dm644 index.theme "%{install-root}%{datadir}/icons/<theme-name>/index.theme"
- "%{install-extra}"
```

`strip-binaries: ""` is required — cursor files are binary data and must not be stripped.

Set the active cursor theme in Umbriel's `[input.cursor]` table (`files/umbriel/input.toml`), and keep `XCURSOR_THEME`/`XCURSOR_SIZE` in `config/greetd-config.bst`'s `environment.d` in step (`desktop.md` § Cursor Theme):

```toml
[input.cursor]
theme = "<theme-name>"
size = 24
```

## SVG Icon Themes (Makefile-based)

Icon themes that install via `make install DESTDIR=... PREFIX=/usr` use `kind: make` with `buildsystem-make.bst`. SVGs are non-ELF content — set `strip-binaries: ""` and `strip-commands: [":"]`. Source via `git_repo` with a `track:` glob so `bst source track` handles updates.

```yaml
kind: make

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-make.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  strip-binaries: ""

config:
  strip-commands:
  - ":"
  build-commands: []
  install-commands:
  - 'make install DESTDIR="%{install-root}" PREFIX="%{prefix}"'
  - "%{install-extra}"

sources:
- kind: git_repo
  url: github:<owner>/<repo>.git
  track: refs/tags/*
  ref: <tag>-0-g<full-commit-sha>
```

`build-commands: []` suppresses the default `make` invocation — icon themes have nothing to compile. The Makefile's `install:` target uses `cp -R` to copy theme directories to `$(DESTDIR)$(PREFIX)/share/icons/`. Multiple theme variants (e.g. Papirus, Papirus-Dark, Papirus-Light) are installed in a single pass. Add element to the `track` matrix in `track-bst-sources.yml` — `git_repo` sources are tracked by `bst source track` directly.

## Junction override: sudo-rs replacing fdsdk sudo

`components/sudo.bst` in fdsdk can be overridden to point at `core/sudo-rs.bst`. Add to `elements/freedesktop-sdk.bst` `config.overrides`:

```yaml
components/sudo.bst: core/sudo-rs.bst
```

Key patterns (matched from `dakota/elements/bluefin/sudo-rs.bst`):

- **`kind: make`** not `kind: manual`
- **No `--locked`** on `cargo build --release`
- **No `pkg-config`** in build-depends — PAM found without it
- **Setuid — and every non-default mode — via `initial-script`** — BST's CAS stores one bit
  of mode per file (executable or not), so artifacts arrive as 0644/0755 and `install
  -Dm4755` or `-Dm440` in `install-commands` does NOT survive. Install the binary
  `-Dm755`, then set `public.initial-script` to `chmod 4755` on the assembled sysroot (see
  pattern below). Same for a read-only config file: `install -Dm440` buys nothing and, with
  the two-step `/dev/null` + `cat >` write, actively breaks the build (§ Config-only
  Elements)
- **`sudoedit` is a symlink** to `sudo` (`ln -sr ... sudo sudoedit`)
- **`overlap-whitelist`**: `/usr/bin/sudo`, `/usr/bin/sudoedit`, `/usr/lib/debug/usr/bin/sudo.debug`
- **PAM linking**: `linux-pam.bst` must appear in BOTH `build-depends` (linker) AND `depends` (runtime)
- **`vm/config/sudo.bst` stays**: installs `sudoers.d/wheel`; no change to `base-system.bst` needed
- **Must install `/etc/sudoers`**: overriding `components/sudo.bst` drops the sudoers file
  that GNU sudo's `make install` creates. sudo-rs requires it to exist (no fallback).
  Install `-Dm644` with `#includedir /etc/sudoers.d` content. Upstream ships 0440 and the
  element used to ask for it, but CAS normalizes it to 0644 on the way into the image
  (`stat /etc/sudoers` on a running krytis: `644 root:root`) — sudo-rs only rejects sudoers
  that is group/world *writable*, so 0644 is accepted. Want 0440 for real? It has to go
  through `initial-script`, and that is a Security Gate change
- **Must install `/etc/pam.d/sudo`**: same override drops fdsdk's `pam.conf`. Install with `include system-auth` (which `config/u2f-config.bst` provides via `pam_u2f` → `pam_unix` chain).
- **No visudo**: sudo-rs doesn't ship it; omit without replacement
- Upstream URL: `github:trifectatechfoundation/sudo-rs.git` (org was renamed from `memorysafety`)

Setuid pattern (applies to any element needing a setuid binary):

```yaml
public:
  initial-script:
    script: |
      #!/bin/bash
      chmod 4755 "${1}/usr/bin/sudo"
```

The `${1}` argument is the assembled sysroot path. `image.bst` runs `prepare-image.sh --initscripts /initial_scripts`, which executes these scripts in the sandbox where the real mode still exists. fakecap (`LD_PRELOAD`) only stands in for capability xattrs (`setcap`), which the sandbox can't set; a `chmod` is a real mode change and fakecap doesn't record it. Neither survives the CAS on its own: `image.bst`'s last command, `oci-metadata-dump`, writes both into `/layer/.krytis-oci-metadata.jsonl`, and `load-image`'s `scripts/oci-assemble.py` puts them back into the layer (#2078). Check a new setuid binary with `mise run oci-layer-diff` or in the booted image, not in a `bst artifact checkout`: the checkout always shows 0755.

> **Security Gate**: this overrides privilege escalation. Open as draft PR and flag for human review before merge.

## `kind: compose` Stages Build-Deps of Composed Elements

**Critical:** BST 2's `kind: compose` element stages ALL deps (`--deps all`) of the elements being composed — including transitive build-deps. This means: if any element in the composed stack has `build-depends: X`, then `X` is staged in the compose sandbox alongside runtime deps.

**Consequence for overlapping element pairs (e.g. `mesa.bst` + `mesa-extra.bst`):**

If element B has `build-depends: mesa-extra.bst`, and B is in the stack that `runtime.bst` composes, then `mesa-extra.bst` appears at compose time alongside `mesa.bst`. Both provide the full mesa tree → `fatal-warnings: overlaps` fires. No `overlap-whitelist` can resolve this because `mesa.bst` itself has no whitelist and it cannot be modified (upstream).

**Diagnosis:**
```shell
bst show --deps all oci/krytis/runtime.bst | grep mesa-extra
# If mesa-extra appears here while also being a build-dep of something else, the compose will fail
```

**Solution:** avoid `build-depends: mesa-extra.bst` entirely — use a junction override instead (see below).

## Junction Override Pattern (replacing a sub-project element)

When a junction element (e.g. `extensions/mesa/mesa.bst`) provides the wrong build variant (wrong flags), override it entirely in the junction config rather than adding a second dep that overlaps with it:

```yaml
# elements/freedesktop-sdk.bst
config:
  overrides:
    extensions/mesa/mesa.bst: desktop/my-variant.bst
```

`my-variant.bst` is a krytis-local element with identical sources, deps, and build config to the original — only the variable that differs is changed (`video_codecs: all` in the mesa case).

**Cache hit potential:** BST 2 computes artifact cache keys from the RESOLVED element state (variables, config, sources, dep cache keys) — not the raw YAML or element file path. If your local element resolves to the same configuration as the upstream element, BST reuses the remote-cached artifact without rebuilding.

**Comments: where the `#` sits decides the key.** A YAML comment (an element's header block) is not resolved state, so editing it keeps the cache key. A `#` line inside a `|` block in `build-commands`/`install-commands` is part of the command string, so editing it changes the key and rebuilds every reverse dependency. Verified 2026-10-12 on `core/uutils-coreutils.bst` with `mise run bst show --deps none --format '%{full-key}'`: a header rewrite kept `08118b75…`, a one-word change to the shell comment in `install-commands` gave `640522d5…`. To correct a stale in-script comment without a rebuild, note it in the header and change the script comment when the commands change anyway.

Requirements for cache hit:
- Sources: same refs (git SHA, tarball SHA)
- Build-deps: resolve to the same artifacts (reference fdsdk deps through the junction)
- Variables: same resolved values (hardcode arch-specific values if needed)
- Config: same install-commands

**Applied in:** `elements/desktop/mesa-all-codecs.bst` overrides `extensions/mesa/mesa.bst` with `video_codecs: all`, providing H.264/H.265 VA-API support via a single mesa replacing the all_free base. Closes #158. See `docs/skills/desktop.md` § AMD VA-API H.264 Decode.

**Limitation:** The local override element CANNOT use `(@):` to include YAML files from the sub-project — includes are resolved within the current project only. All configuration must be inlined.

## Patching a junction element, and the image's editor

**Copy the junction's own patches when you mirror an element to add one.** A `kind: patch`
path resolves in the current project and can't reach into the junction's `patches/`
directory. `overrides/vim.bst` did this from #241 to #2236, to hide `gvim.desktop` with
`NoDisplay=true`. `overrides/btrfs-progs.bst` is the live example of the pattern.

**Before you patch an element, check whether the image needs it.** The vim override carried
two patches and a tracking job for an editor that nothing in the image depended on. By
2026-12 the image shipped `gvim.desktop` but no `gvim` binary, so one of the patches hid an
entry that couldn't launch anything.

**nano is the only editor in the image (#2236)**, from `freedesktop-sdk.bst:components/nano.bst`,
with no krytis copy to maintain. Two different lookups have to find it:

- systemd's edit commands try `editor`, `nano`, `vim`, then `vi` when `$EDITOR` is unset,
  and sudo-rs tries `/usr/bin/editor`, `/usr/bin/nano`, then `/usr/bin/vi`. Neither needs
  configuration, even as root.
- git falls back to `vi` alone, so `/etc/environment` sets `EDITOR=nano`
  (`config/greetd-config.bst`).

micro was the owner's first choice, but fdsdk, fdsdk-extra and gnome-build-meta don't
package it (2026-12-23). Its release binaries are built with the Go of their release day
(v2.0.15: go1.23.12), and `go_mod_vendor` rejects its `go.mod`: the plugin only parses
`replace` lines that name the replaced version.

### fdsdk codecs-extra: linker path, not a rebuild

fdsdk's base ffmpeg (`components/ffmpeg.bst`) has H.264 decode disabled. The codecs-extra extension (`extensions/codecs-extra/ffmpeg.bst`) has it enabled, but installs to a non-standard prefix (`/usr/lib/%{gcc_triplet}/codecs-extra/lib/`). Without an explicit ldconfig entry, the dynamic linker finds only the base libavcodec (at the default search path) and `avdec_h264` is never registered.

**Do NOT try to rebuild gst-libav against codecs-extra/ffmpeg.** Rebuilding has two unsolved problems: the override element cannot use cross-junction `(@):` includes, and at runtime the linker still resolves libavcodec.so.61 to the base path (ldconfig wins over RPATH in stripped production builds).

**Correct approach**: add the codecs-extra lib path to ld.so.conf.d in a `config/` element. gst-libav discovers codecs at plugin-init time via `av_codec_iterate()`. When codecs-extra/libavcodec.so.61 loads instead of the base build, `avdec_h264` is registered without any gst-libav rebuild.

```yaml
# elements/config/codecs-extra-ldconfig.bst
kind: manual
config:
  install-commands:
  - |
    conf="%{install-root}/etc/ld.so.conf.d/codecs-extra.conf"
    install -Dm644 /dev/null "${conf}"
    cat > "${conf}" <<'EOF'
    /usr/lib/%{gcc_triplet}/codecs-extra/lib
    EOF
  - "%{install-extra}"
```

Add this element to `elements/stacks/codecs.bst`. ld.so.conf.d entries are processed before default search paths by ldconfig, so codecs-extra/libavcodec takes precedence over the base build. Applied in `elements/config/codecs-extra-ldconfig.bst`. Closes #184.

## fdsdk `stripdir-suffix` is Debug-Symbol-Only

`stripdir-suffix` in fdsdk elements (e.g. `extensions/mesa/mesa-extra.bst`) is passed to `freedesktop-sdk-stripper` — a custom ELF debug symbol stripper/organiser. It controls where per-element debug info is placed under `/usr/lib/debug/`. **It does NOT remove duplicate runtime files from BST artifacts.**

The comment "Allows file deduplication between the two extensions" refers to Flatpak RUNTIME behavior (where the extension overlay mechanism handles deduplication), not to anything BST does at build time. `mesa-extra.bst`'s artifact contains `radeonsi_drv_video.so` just like the base `mesa.bst` — both provide the full mesa tree. Including both as runtime deps in one bootc image triggers `fatal-warnings: overlaps` and fails the build.

## `mise trust` Required on New Worktrees

New worktrees created with `git worktree add` are not automatically trusted by mise. Running any `mise` task from a new worktree without first trusting will fail:

```
mise ERROR Config files in .../mise.toml are not trusted.
Trust them with `mise trust`.
```

Run `mise trust` once in the new worktree directory before any `mise validate`, `mise bst`, etc.

## `systemd-stage1` belongs in `build-depends`, not `depends`; path is FDSDK-version-specific

*Source: zirconium-hawaii `3ae47dd`, `28656b2`*

`systemd-stage1` is a build-time tool — it belongs in `build-depends`, not `depends` (runtime). Putting it in `depends` silently breaks the build because the element isn't available at build time where it's actually needed.

The path is also FDSDK-version-specific. zirconium-hawaii hit a silent break from using a `26.08beta` path when the junction was actually `25.08`. Always verify the path against the current junction ref — don't copy a path from another project or branch without confirming the version segment matches.

## lynx fails to build on FDSDK 25.08.13 — settled: does not apply to krytis

*Source: zirconium-hawaii `92b9cae` — `fix(fdSDK 25.08.13): switch from lynx to w3m`*

lynx completely fails to build on FDSDK 25.08.13 (no diagnostics, just a build failure). zirconium-hawaii switched to `w3m` as the text browser. Krytis is long past that junction — `elements/freedesktop-sdk.bst` pins `freedesktop-sdk-26.08.1` — and never hit it.

**Does not apply to krytis.** `elements/desktop/xdg-utils.bst` (krytis's only transitive consumer of lynx-style doc tooling) never invokes `xmlto`/`docbook-xml`/`docbook-xsl`/`lynx` — its `build-commands` generate stub `.txt` synopsis files directly instead of running a real text-browser doc pipeline, and its `build-depends`/`depends` list has no lynx dependency. Confirmed 2026-07-21 while auditing issue #305's migration concerns. No w3m swap needed here (contrast with zirconium-hawaii, where this issue is real).

## Don't hardcode `mesa.bst` as a runtime dep for apps

*Source: zirconium-hawaii `517ff98` — `chore: remove mesa as runtime dependency for apps`*

Convention: don't list `mesa.bst` as an explicit runtime dep for apps. Hardcoding it prevents swapping in `extensions/mesa/mesa-extra.bst` (or krytis's `desktop/mesa-all-codecs.bst` override — see `desktop.md` § AMD VA-API). Let mesa enter the runtime closure transitively via the stack instead. zirconium-hawaii removed it from app elements for this reason.

## Set both OCI annotations and labels

*Source: zirconium-hawaii `d418742` — `fix: set both annotations and labels`*

OCI images need both annotations **and** labels set — not just one or the other. Some tooling reads annotations, some reads labels; setting only one means metadata is invisible to the other set of tools. When assembling the OCI image, set the same metadata in both fields.

## Reserved EFI System Partition Directory Name: `krytis`

Any element whose build requires a distro's reserved ESP subdirectory name (efibootmgr's `EFIDIR`, and similarly for shim/grub-style bootloaders) must use `krytis` — matching `ID` in `elements/core/os-release.bst`. Example (`elements/core/efibootmgr.bst`):

```yaml
variables:
  make-args: EFIDIR=krytis sbindir=%{bindir}
```

Setting `make-args` replaces the make plugin's default `PREFIX="%{prefix}"`. That is
harmless here only because efibootmgr's Makefile reads lowercase `prefix` and defaults it
to `/usr` (§ Rootfs symlinks: remove the path first, then `ln -sT`).

efibootmgr bakes this into the binary as the default `--loader` path (`\EFI\krytis\grub.efi`, verify with `--help`). Krytis boots via UKI (see `docs/design/secure-boot-uki.md`), not grub, so this default loader path is currently unused at boot time — but keep it consistent for any future element that needs a reserved ESP dirname, so they don't disagree with each other.

## Building a headless QEMU + OVMF + virt-firmware toolchain for `mise run boot-test`/`boot-vm`

`elements/dev/{qemu,ovmf,virt-firmware}.bst` provide the host-side VM testing
tooling `mise/tasks/{boot-vm,boot-test,generate-ovmf-vars}` expect
(`qemu-system-x86_64`, secure-boot-capable OVMF firmware, `virt-fw-vars`).
Three non-obvious build issues surfaced writing them:

**Don't depend on gnome-build-meta's qemu** (`gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/qemu.bst` since gnome-build-meta `eaa10b21`; formerly `core-deps/qemu.bst`). It's GNOME's
own interactive-desktop-VM recipe — GTK+SDL+spice+virglrenderer+usbredir+
smartcard+pipewire, none of which `-nographic`/monitor-socket/user-netdev
headless testing uses. Build against freedesktop-sdk's own components
directly (`glib`, `pixman`, `libslirp`, `liburing`, `dtc`) instead of pulling
that whole GUI stack in for a CI-style testing tool.

**`dtc` (device tree compiler) is required unconditionally, not just for
ARM/FDT targets.** QEMU's meson.build checks the `dtc` subproject regardless
of `--target-list`; omitting `freedesktop-sdk.bst:components/dtc.bst` from
`depends` fails with `ERROR: Subproject dtc is buildable: NO` followed by a
git-fetch attempt against the sandbox's offline network.

**Hold QEMU to a version that predates the `qemu.qmp` PyPI build dependency.**
Some QEMU 11.x releases' configure/meson step tries to `pip install
qemu.qmp==0.0.5` at configure time for QAPI codegen tooling, which fails
outright in BST's offline sandbox (`Could not provide build dependency
'qemu.qmp==0.0.5'`) — no `python3-qemu-qmp` freedesktop-sdk component exists
to satisfy it locally. The 10.x series predates this and builds cleanly.
The `qemu-update` mise task deliberately restricts its
version-track glob to the `10.x` series for this reason — widening it will
silently reintroduce the build failure. Revisit once a freedesktop-sdk
`python3-qemu-qmp` component exists.

**`qemu-update` reads versions from GitLab tags, not the download.qemu.org index.**
The index page started answering "No Files Available for Listing" on 2026-10-31,
which turned the `track-qemu` job red after 0.2 s with nothing but `task failed`: an
empty `grep` under `set -o pipefail` aborts the task without printing anything. The
version now comes from `gitlab.com/api/v4/projects/qemu-project%2Fqemu/repository/tags`
(the `10.x` filter still applies), and the tarball is still downloaded from the `qemu:`
alias. A tag shows up before its tarball does, so the task checks the tarball with a
`HEAD` request first and exits 0 when it isn't there yet. The general lesson for shell
trackers: a pipeline that scrapes a version should test for an empty result and say
which URL gave it, rather than relying on `pipefail` to stop the task.

**QEMU's `Makefile` doesn't inherit the autotools plugin's `MAKEFLAGS`
parallelism.** The `autotools` BST plugin sets `MAKEFLAGS: -j%{max-jobs}` in
`environment:` by default, but QEMU's generated `Makefile` just wraps a
single `ninja -C build` recipe — ninja doesn't participate in GNU make's
jobserver protocol, so the build silently runs single-threaded (one `cc1`
process, ~10-20x slower than available cores). Fix: override the `make-args`
variable explicitly with `-j$(nproc)` (shell-evaluated at command-execution
time inside the sandbox, not a BST variable substitution) — check `ps aux |
grep cc1` mid-build to confirm parallelism actually kicked in rather than
trusting the default. `-j$(nproc)` is cache-safe, because the shell expands it, so it never
enters the key. But it ignores `max-jobs` and therefore the CI RAM budget.
`make-args: -j"${MAXJOBS}"` with the `environment-nocache` pattern in § Job Parallelism in
`kind: manual` respects both.

**`freedesktop-sdk.bst:components/ovmf-maybe.bst` always builds with
`-D SECURE_BOOT_ENABLE`.** Unlike Fedora's `edk2-ovmf` package, which ships
separate secboot/non-secboot `OVMF_CODE.fd` variants, freedesktop-sdk's
`ovmf.bst` has exactly one build output regardless of filename — its `opts`
variable hardcodes `SECURE_BOOT_ENABLE` unconditionally. A thin repackaging
wrapper (`kind: manual`, `build-depends: [ovmf-maybe.bst]`, no `sources:`)
can safely alias that single build under both the plain (`OVMF_CODE.fd`) and
secboot (`OVMF_CODE_4M.secboot.fd`) filenames a downstream task searches
for — whether Secure Boot is actually enrolled/enforced at runtime is
entirely determined by the vars file `virt-fw-vars` bakes, not by which
CODE.fd name you point QEMU at.

**`kind: manual` doesn't automatically wire up `freedesktop-sdk-stripper`.**
Unlike `kind: autotools`/`kind: pyproject` (which template in the standard
strip-and-integrate pipeline), a hand-written `kind: manual` element that
only repackages pre-built files (no compilation of its own) fails post-build
with `freedesktop-sdk-stripper: command not found` (exit 127) unless you
either add `components/stripper.bst` as a build-dependency or — the correct
fix when there's genuinely nothing to strip (firmware `.fd` volumes aren't
ELF binaries) — set `strip-binaries: ''` in `variables:` and
`strip-commands: [':']` in `config:` to no-op it, same pattern already used
for pre-built `.deb`/tarball apps (see § .deb extraction in BST sandbox).

## Reclaiming disk when a build hits "Insufficient storage quota"

```
Error capturing "." in ".../cas/staging/cas-tmpdir...":
  Out of space error in merklize() for path ".":
  OutOfSpaceException ... errMsg = "Insufficient storage quota"
```

**This usually is not BST's cache.** BuildStream derives its CAS quota from the
*filesystem* (`buildbox-casd --quota-low=80% --reserved=46.5G`), so a nearly-full disk
makes it refuse to stage regardless of how small its own cache is. When this first bit,
`~/.cache/buildstream` was **27 GB** while `/var` sat at 94% — pruning BST would have
achieved nothing. Check `df -h /var` before `du ~/.cache/buildstream`.

Run **`mise run clean-cache`** (`--dry-run` to look first). It reclaims the three things
that actually accumulate:

| Source | Typical | Why it accumulates |
|---|---|---|
| `/var/tmp/buildah*`, `/var/tmp/container_images_oci*` | tens of GB | Per-build scratch from interrupted `podman build` runs. Nothing reaps it; dirs three weeks old are normal. |
| `/var/tmp/krytis-boot-test.*`, `krytis-enroll-test.*`, `krytis-*.img`, `krytis-qemu-*-vars.fd` | 16 GB per orphan | `boot-test`/`enroll-test` delete their own WORKDIR from an `EXIT` trap, so a survivor means the run was SIGKILLed, the host crashed, or `--debug-keep` held it. Three orphans sat for eight days in 85 GB of `/var/tmp` on one dev box (#913). |
| Dangling (untagged) images | ~7 GB per cycle | Every `mise run build` + `mise run seal-uki` supersedes the previous `krytis:latest`/`:sealed`/`:sealed-base`, orphaning the old layers. |

**Never prune the podman volumes.** `systemd-buildbarn-storage-{cas,ac,fsac}` and
`systemd-buildbarn-asset-cache` (~70 GB) are the Buildbarn cache `mise bst --pull` and
`cache-warm.yml` depend on — pruning them is a self-inflicted cache miss for the whole
project. `clean-cache` never touches volumes or tagged images.

`clean-cache` refuses to run while any `buildah`/`bst` process is live, because
`/var/tmp/buildah*` belongs to an *in-flight* build while it exists. Deleting it
mid-build corrupts that build — the same class of mistake as removing a running
`boot-test`'s WORKDIR (docs/skills/bootc-vm.md § Reading a stalled guest without root).

### VM scratch needs two guards, not one

Build scratch is unambiguous garbage the moment its build dies. VM scratch is not, so
`clean-cache` gates it twice (#913):

- **Age.** `--min-age <hours>`, default 24. A kept install disk (`--keep`, `--save-disk`,
  `--reuse-disk`) is what the next test boots, not garbage.
- **Open in a running process.** Checked against `ps -eo args=`, because **mtime does not
  advance while a VM runs**: qemu creates the disk up front and writes only through its own
  fd. A long boot-test would otherwise look stale to any age gate. `boot-test` line 374
  records what deleting one costs — qemu survives on its open fds, orphaned, with no pidfile
  left to kill it by.

Sizes are reported as **allocated blocks, never apparent size**: `krytis-install.img` is a
64 GB sparse file that held 23 GB, so `du -sb` would have promised 41 GB of reclaim that
does not exist.

**The two guards only ever apply to paths the name list matches, and that list is the
real failure mode.** It is an explicit set of globs — not a blanket `krytis-*`, which
would also swallow `systemd-private-*` and anything a user parked in `/var/tmp` — so a
task that writes scratch under a name nobody added is simply never seen. `clean-cache`
then reports "Orphaned VM scratch: none" while the disk fills, which reads as *there is
nothing to reclaim* rather than *I am not looking there*. Hit on 2026-09-24 (#944):
`generate-disk --disk` and `boot-vm` write `.raw`, and naming one after the PR under
test (`/var/tmp/krytis-802.raw`) is the established way to hand-verify a branch — two of
those, 23 GB, survived every run for two weeks, including the run made *because* an ISO
build beside them had pushed `/var` to 96%. `krytis-luks-boot.*` was absent for the same
reason. Both patterns are now in the list; **when you add a task that creates scratch,
add its pattern in the same commit** — nothing enforces this the way the Update-path
gate enforces element tracking.

One trap when driving the task from a pipeline: its in-flight-build guard is `pgrep -f`,
which matches *arguments*, so `mise run clean-cache | grep -v buildah` makes the task refuse
to run — the grep's own argv is the "live build" it finds. Filter on something else.

### Two traps that made `clean-cache` fail exactly when it was needed

**Orphaned `buildbox-fuse` mounts block the safety guard.** A build that dies mid-stage
(including one killed by this very out-of-space error) leaves `buildbox-fuse` processes
holding `~/.cache/buildstream/cas/staging/cas-tmpdir*`. `clean-cache` sees them, decides
a build is in flight, and refuses — but they will never finish. Confirm no driver is
behind them (`pgrep -af 'bst |buildstream.*__main__'` shows only `buildbox-casd`), then
unmount rather than kill; the processes exit on their own once unmounted, and that alone
returned ~8 GB:

```shell
findmnt -rno TARGET | grep buildstream/cas/staging | xargs -r -n1 fusermount -u
rmdir ~/.cache/buildstream/cas/staging/cas-tmpdir* 2>/dev/null
```

**buildah leaves a directory you own but cannot read.** Its per-build `mnt` is mode
`d--x------` — traverse, no read — and `lily:lily`, not root, so **no sudo is needed**:

```console
$ ls -ld /var/tmp/buildah316782609/mnt
d--x------ 1 lily lily 12 /var/tmp/buildah316782609/mnt
```

Both `du` and `rm -rf` fail on it. That used to kill `clean-cache` outright: `du` exits
1, `pipefail` propagates, and `set -e` aborts *after* the assignment is traced — so the
run ended at `==> Disk before:` with **no error message and exit 1**, in the one
situation the task exists for. Fixed by measuring tolerantly and `chmod -R u+rwX`-ing
the scratch immediately before deletion (kept out of `--dry-run`, which must not
mutate). If you hit an older copy of the task, the manual equivalent is:

```shell
chmod -R u+rwX /var/tmp/buildah* /var/tmp/container_images_oci*
```

General lesson for these tasks: under `set -euo pipefail`, `VAR=$(cmd | tail -1)` aborts
the script when `cmd` fails, and because bash traces the assignment first, the failure
looks like it happened on the *next* line. Wrap size probes in `if ! VAR=$(...)`.

### What `clean-cache` deliberately cannot reclaim

Four things eat a krytis dev disk that this task will not take back, and all four are
outside `/var/tmp` where people look first. Measured on one workstation at 297 GB used:

**The root podman store** (~8 GB). `bootc install` copies every image there via
`generate-disk`, and it is invisible to rootless `podman system df` — check with
`sudo podman system df`. It holds a *tagged* `localhost/krytis:latest`, so `podman image
prune` (dangling-only) would never touch it anyway, and the task's own doctrine is that
tagged images are never pruned. `generate-disk` re-copies it on demand.

**`/sysroot/.fisherman-scratch`** (~10 GB). fisherman, the ISO's bootc installer, does its
work in a throwaway root podman store (`containers-root/`) plus an `oci-cache/` it pulls
the payload into, and a `var-tmp-override/` it bind-mounts over `/var/tmp` for room. All
write-once, all still present a month after the install with every timestamp inside the
four minutes the install took, referenced by no unit, no mount and no process. Reclaiming
it is **not just a sudo away**: bootc mounts `/sysroot` read-only, so `rm -rf` returns
EROFS on every file. `clean-cache --install-scratch` detects this and prints the remount
recipe rather than doing it — remounting the OS root rw is an operator decision:

```shell
sudo mount -o remount,rw /sysroot \
  && sudo rm -rf /sysroot/.fisherman-scratch \
  && sudo mount -o remount,ro /sysroot
```

**Anything inside `~` on a systemd-homed host.** The LUKS home image
(`/var/home/<user>.home`) is allocated at its full size — 110 GB on this machine — and
**does not shrink when you free space inside it**. `podman image prune` against the
rootless store (70 GB of `~/.local/share/containers` there) buys space *in home*, none on
the root filesystem. Only `homectl resize` hands it back. Note also that the home btrfs
is mounted `compress=zstd:1`, so `du` inside home over-reports against `df`.

**Unreferenced extents.** After the cleanup above, `btrfs filesystem df /sysroot` reported
`Data used 207.23 GiB` while a full root `du -sx /sysroot` saw 144.73 GiB — a stable ~62 GiB
that no file accounts for. Ruled out by measurement: snapshots (`btrfs subvolume list` is
empty), deleted-but-open files (`lsof +L1` clean), and sparse-file skew (the gap did not
move when 85 GB of sparse VM images were deleted). Unconfirmed cause: extent bookending on
the large always-rewritten `*.home` image, where btrfs keeps whole extents allocated while
`st_blocks` counts only the referenced bytes. If you need that space,
`btrfs filesystem defragment` on the home image is the thing to try — untested here.

## Repairing the local cache after the filesystem under it crashed

**Symptom:** every build dies in `Query cache`, before any element runs, with a casd
error that names neither the cause nor a fix:

```
FetchTree: std::system_error exception thrown at [buildboxcommon_fslocalcas.cpp:557] [system:2],
  errMsg = "Error reading: …/cas/objects/a8/20b6…", errno : No such file or directory
FindMissingBlobs: Unexpected error in RPC handling        (StatusCode.UNKNOWN)
```

Seen twice on 2026-10-16, both times after the USB enclosure holding `~/.cache/buildstream`
dropped off the bus mid-build. btrfs logged `Transaction … aborted (error -5)` and
`emergency shutdown`. After remounting, `btrfs check --readonly` found **no error**: the
filesystem was consistent, but BuildStream's own data was not.

**A second symptom: the build succeeds and `load-image` fails** (2026-10-31, the same
enclosure, behind a powered hub since then). The run builds `oci/krytis/image.bst` in
seconds and then `podman load` rejects the checkout:

```
Error: payload does not match any of the supported image formats:
 * oci-archive: loading index: EOF
```

`bst artifact checkout --tar - oci/krytis/image.bst | tar -tv` lists `index.json` and the
manifest and config blobs at **0 bytes**, next to an intact 7 GB layer. The build
interrupted by the drop had already written those objects empty, and the rebuild produced
the same digests, so casd kept the empty files. Run the task below with `--fix`, then
`bst artifact delete oci/krytis/image.bst`, and build again.

**What the aborted transaction leaves behind:**

- **CAS objects under the right name with the wrong content.** These are zero-length files
  whose data was still in delalloc when the device went, plus, once, a 7.2 GB blob cut off
  mid-write. A content-addressed store never re-hashes a name it already has, so one bad
  object poisons every artifact that shares it. The `ENOENT` above was a zero-length
  object that *did* exist.
- **Zero-length refs** in `artifacts/refs`, `source_protos` and `elementsources`. An empty
  file parses as a valid empty proto, so nothing rejects it. casd then throws on its empty
  digests, which is the `UNKNOWN` error.

**Fix:** `mise run bst-cache-repair` reports, and `--fix` moves the debris into
`/var/tmp/bst-cache-quarantine-<timestamp>`. It hash-checks every CAS object (2 min 16 s
for 724,849 objects, 28 GB, on the USB SSD), or only those written after the crash with
`--since 'YYYY-MM-DD HH:MM'` (the abort time in `journalctl -k`), and it flags empty or
unparsable refs. An *absent* object is the ordinary "not cached"
case, so BuildStream re-pulls from bow or rebuilds. The quarantine can be deleted once a
build succeeds. On 2026-10-16 the first crash left 132 bad objects, and the second left
15 objects and two empty `oci-krytis-image` refs.

**Don't repair by deleting refs whose trees have absent objects.** That was the first
attempt, and it moved 1,845 refs while the error stayed. casd's quota expiry deletes blobs
but keeps refs, so on a healthy cache hundreds of refs point at partly absent trees, and
BuildStream handles each one as a miss. The task counts them and leaves them alone.

Run `btrfs check --readonly` (as root, filesystem unmounted) before remounting, and the
task after. The first rules out filesystem damage; only the second can see the CAS's own
consistency. The task refuses to run while `buildbox-casd` or `bst` is running.

**The stale mount can refuse to unmount with no process holding it.** On 2026-10-31 the
enclosure dropped mid-build again, and `umount ~/.cache/buildstream` failed with `target is
busy` even though nothing had a cwd or fd under it and no `buildbox`/`bst` process was left.
The holder was a submount: the build's `buildbox-fuse` staging mount
(`cas/staging/cas-tmpdir*`) outlived its daemon. `findmnt -R ~/.cache/buildstream` shows it.
Detach it as the user with `fusermount3 -uz <mountpoint>`, then unmount the parent.
