# Add wl-clipboard to the desktop stack

Tracked in [Krytis #1961](https://github.com/starlit-os/krytis/issues/1961).

## Why

The image has no `wl-copy` or `wl-paste`. Tools that shell out to them break. Axel's
terminal composer pastes images through `wl-paste --list-types` and
`wl-paste --no-newline --type image/png`, and scripts and editors copy with `wl-copy`. The
owner's mise config installs `cargo:wl-clipboard-rs-tools` as a stopgap. That needs a Rust
toolchain and covers only one account.

## Reuse the junction's element, don't add one

gnome-build-meta's nested `freedesktop-sdk-extra.bst` junction already ships it at the
release the issue asks for. Checked 2026-12-08 on `origin/main` `fe1a9376`:

```console
$ mise run bst show --deps none --format '%{name} %{state} %{key}' \
    gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/wl-clipboard.bst
gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/wl-clipboard.bst fetch needed ef161c3d
```

The element as staged for this checkout
(`.bst/staged-junctions/gnome-build-meta.bst/65e6d757…/.bst/staged-junctions/freedesktop-sdk-extra.bst/543ab00f…/elements/components/wl-clipboard.bst`):

- `kind: meson`
- build-depends: `buildsystem-meson`, `wayland-protocols`
- depends: `runtime-minimal`, `wayland`
- source: `git_repo` `github:bugaevc/wl-clipboard.git`, `track: 'v*'`,
  `ref: v2.3.0-0-g67a7b937895bceec1ae5ccebb10216f63f70ca1b`

Upstream's latest release is [v2.3.0](https://github.com/bugaevc/wl-clipboard/releases/tag/v2.3.0)
(2026-03-22). The tag resolves to commit `67a7b937895bceec1ae5ccebb10216f63f70ca1b`, which
matches the junction's `ref:`. 2.3.0 adds `ext-data-control-v1` support.

`gnome-build-meta.bst:gnomeos-deps/wl-clipboard.bst` **no longer exists**. `bst show` fails
with `Could not find element 'gnomeos-deps/wl-clipboard.bst'`. The bst.md recipe
`find .bst/staged-junctions/gnome-build-meta.bst/ -name "<name>.bst"` still finds it, because
`.bst/staged-junctions/` keeps every older gnome-build-meta checkout under its own hash. Eight
stale copies matched here. See the skill update below.

### Update path gate: not applicable (junction-derived)

No krytis element is added, so none of options (a), (b) or (c) applies, and no row goes into
the `track` matrix, `track-tarball` or `TARGETS`. The version moves with gnome-build-meta's
ref, and the `track-core-junctions` job in `.github/workflows/track-bst-sources.yml` already
tracks that (bst.md § Adding a gnome-build-meta junction element).
`mise run update-path-check` scans only tracked `.bst` files, recursively under `elements/`,
so it has nothing new to check.

### Image inventory: no row

`docs/design/image-inventory.md` lists only krytis elements, and the generator never follows
a dependency that contains `:`. Run `mise run image-inventory --check` anyway, to confirm the
generated section doesn't change.

### Fallback, only if the junction element turns out unusable

If the build or a check shows the junction's element is unusable (for example, missing
completions that someone actually needs), add `elements/desktop/wl-clipboard.bst` instead.
Use update path **(a)**: copy the junction's `git_repo` source with `track: 'v*'` and the
same `exclude:` list. Add `{element: desktop/wl-clipboard.bst, branch: auto/track-wl-clipboard}`
to the `track` job's matrix, following the existing entries' shape, and add an image-inventory
row. That is not the plan. It is written down here so nobody has to rediscover it.

## Changes

| File | Change |
| --- | --- |
| `elements/stacks/desktop.bst` | Add the junction element in the `── XDG utilities ──` block, after `desktop/xdg-utils.bst`. Comment below. |
| `docs/skills/bst.md` | § Adding a gnome-build-meta junction element: fix the "Check presence" line (see Skill update). |
| `docs/skills/desktop.md` | Short entry about wl-clipboard on Umbriel: why it works from a host terminal without focus (data-control), and that sandboxed clients don't get it. |
| `docs/plans/…` | This plan, moved to `done/` in the same PR. |

Stack entry sketch:

```yaml
  # wl-clipboard: wl-copy / wl-paste, the command-line Wayland clipboard
  # (#1961). Axel's terminal composer pastes images with
  # `wl-paste --list-types` / `--type image/png`, and editors and scripts copy
  # through wl-copy. Umbriel offers ext/wlr data-control to unsandboxed
  # clients, so both work from a terminal without a focused surface. wl-copy
  # guesses MIME types with xdg-mime, which desktop/xdg-utils.bst above
  # already ships. Reused from freedesktop-sdk-extra and kept current by
  # track-core-junctions.
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/wl-clipboard.bst
```

`xdg-utils` is already in the stack (`desktop/xdg-utils.bst`), so the optional `xdg-mime`
type guessing works with no extra element.

Man pages and the bash, zsh and fish completions follow the junction element's meson
defaults. Check what actually lands with the `podman run` listing below. Don't add build deps
to get more of them.

## Steps

- [x] `git fetch origin` and confirm the worktree is on current `origin/main`
      (`git rev-list --count HEAD..origin/main` prints 0). Re-run the `bst show` above in case
      a gnome-build-meta bump moved the element.
- [x] Edit `elements/stacks/desktop.bst` as sketched.
- [x] `mise run validate`. Passed 2026-12-08, along with `image-inventory --check` (no new row), `update-path-check`
      and `docs-links`. Build and boot steps below were left for a scheduled heavy run.
- [x] Toolchain preflight: `mise run toolchain-cache-check --pull` (run by the coordinator before the build, 2026-12-08: passed, 67/67 toolchain elements in the local cache). If it fails, stop and
      ask (Toolchain Gate). Don't start a build that would compile the toolchain.
- [x] Full build (no separate element build: the image build covers it with `--pull`).
      Check the load first (memory note "check load before heavy runs"). Tag the image inside
      the lock (AXEL.md § Builds and VM runs share the machine): tagged inside the lock (AXEL.md § Builds and VM runs share the machine):
      `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1961'`
      (or `mise run remote-build --tag localhost/krytis:gh1961` from the laptop). This also
      runs `lint` and the image gates.
- [x] Boot test in a Rex pane (AXEL.md § Root steps run in a Rex pane), queued behind other
      heavy jobs (run by the coordinator, 2026-12-08: PASSED 5/5, log
      `/var/tmp/gh1961-boot-test.log`, see Results):
      `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1961`.
      The owner enters the PIN and touches the key. Judge the run by `==> boot-test PASSED`.
- [x] Agent-run acceptance checks (next section; results below). The owner's session checks
      are still open.
- [x] Static gates: `mise run image-inventory --check`, `mise run update-path-check`,
      `mise run docs-links`.
- [x] Skill updates (bst.md, desktop.md), committed **with** the stack change, not after it.
- [x] Size impact for the PR body (below).
- [x] `git mv docs/plans/2026-12-08-add-wl-clipboard-wl-copy-wl-paste-to-the-desktop-stack.md docs/plans/done/`
      in the same PR.
- [ ] Open the PR (`Closes #1961`) and watch it until it's green. After merge, tell the owner
      they can drop `cargo:wl-clipboard-rs-tools` from their mise config.

## Verification

`boot-test` runs a VM with no `/dev/dri` and greetd masked, so it can't test anything that
needs a compositor (`mise/tasks/compositor-smoke` header). Split the acceptance checks by who
can run them.

### An agent can run these (no VM, no root)

1. **`--version` on the built image.** `set -e` makes the command fail if either binary
   fails. The man page and completion listing is informational and runs separately, so it
   can't decide the result.

   ```shell
   podman run --rm --entrypoint sh localhost/krytis:gh1961 -c \
     'set -e; wl-copy --version; wl-paste --version' \
     && echo "PASS: versions" || echo "FAIL: versions"
   podman run --rm --entrypoint sh localhost/krytis:gh1961 -c \
     'ls /usr/share/man/man1/wl-*.1* /usr/share/bash-completion/completions/wl-* /usr/share/fish/vendor_completions.d/wl-* 2>&1 || true'
   ```

2. **Round trip, image types and data-control against a headless Umbriel.** This runs the
   same way `compositor-smoke` does: `--device /dev/dri`, `WLR_BACKENDS=headless`, no root.
   AXEL.md counts short runs like this as light. `-s` makes Umbriel spawn the probe script as
   its client. The probe writes its results to a file. The outer shell then checks two
   things separately:
   - **The compositor.** `timeout` ending Umbriel (124) or a clean exit (0) is expected.
     Any other status fails the run and prints the log tail.
   - **The probe.** Each result must match a whole line exactly: `text=hi`,
     `type=image/png`, `png=match` (from `cmp -s`) and `done`. An empty `text=` or a missing
     line fails.

   ```shell
   podman run --rm --device /dev/dri --entrypoint sh localhost/krytis:gh1961 -c '
     export XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless; mkdir -p "$XDG_RUNTIME_DIR"
     : >/tmp/u.toml
     png=$(find /usr/share/icons /usr/share/pixmaps -name "*.png" -size +1k 2>/dev/null | head -1)
     [ -n "$png" ] || { echo "FAIL: no PNG in the image to copy"; exit 1; }
     cat >/tmp/probe.sh <<EOF
   #!/bin/sh
   exec >/tmp/probe.out 2>&1
   printf hi | wl-copy || echo "error=wl-copy text"
   sleep 1
   echo "text=\$(wl-paste --no-newline)"
   wl-copy --type image/png <"$png" || echo "error=wl-copy png"
   sleep 1
   wl-paste --list-types | sed "s/^/type=/"
   if wl-paste --no-newline --type image/png | cmp -s - "$png"; then echo png=match; else echo png=differ; fi
   echo done
   EOF
     chmod +x /tmp/probe.sh
     timeout 15 umbriel -c /tmp/u.toml -s /tmp/probe.sh >/tmp/umbriel.log 2>&1
     rc=$?
     case $rc in
       0|124) echo "compositor: ok (exit $rc)" ;;
       *) echo "FAIL: umbriel exited $rc"; tail -20 /tmp/umbriel.log; exit 1 ;;
     esac
     [ -f /tmp/probe.out ] || { echo "FAIL: probe never ran"; tail -20 /tmp/umbriel.log; exit 1; }
     sed "s/^/probe: /" /tmp/probe.out
     fail=0
     for want in text=hi type=image/png png=match done; do
       grep -qx "$want" /tmp/probe.out || { echo "FAIL: missing \"$want\""; fail=1; }
     done
     [ "$fail" = 0 ] && echo "PASS: clipboard round trip" || exit 1'
   ```

   With no client focused, a pass proves the data-control path, which is what a terminal tool
   uses.

### The owner checks these (real session, `bootc switch` to the PR image)

- `wl-copy --version && wl-paste --version` in the booted PR image (the issue's first
  acceptance box). Both must print `2.3.0`.
- `printf hi | wl-copy && wl-paste` in Ghostty under Umbriel.
- Copy a screenshot or image from a browser, then run `wl-paste --list-types` and check that
  it lists `image/png`.
- Axel's composer pastes an image with the mise stopgap removed from `PATH`.

The headless check covers the same code paths. These are the issue's literal acceptance
boxes, so they stay with the owner (memory note "visual checks: owner is truth").

### Size impact

```shell
podman run --rm --entrypoint sh localhost/krytis:gh1961 -c 'du -ch /usr/bin/wl-copy /usr/bin/wl-paste | tail -1'
podman image inspect --format '{{.Size}}' localhost/krytis:gh1961   # compare with a main build, if one is tagged
```

Expect around 100 KB. Quote the `du` figure in the PR. An image-size delta between two builds
picks up unrelated drift, so treat it as a rough figure only.

### Results, 2026-12-08

The coordinator ran the build (`localhost/krytis:gh1961`, image ID `7e5d11d44d52`, every
gate passed, log `/var/tmp/gh1961-build.log`). `mise run toolchain-cache-check --pull` passed
first (67/67 in the local cache), and the build ran under `heavy-lock`. The checks below ran
against that tag. The owner's session checks above are still open, for before merge.

| Check | Result |
| --- | --- |
| `KRYTIS_COMMIT` | `55041604303b16367416345f7d8fe548e14182d4` in `/usr/lib/os-release` (`IMAGE_VERSION=26.08.202612081925`), matching the build log's stamp line. Branch HEAD is `175c4f70`, a plan-only commit. `generate-image-version` stamps the last commit that touches the image inputs, and `git log -1 --first-parent HEAD -- elements files patches project.conf include Containerfile Containerfile.seal-uki pyproject.toml uv.lock` gives `55041604`, so the image matches HEAD's content. |
| `--version` assert | PASS. Both print `wl-clipboard 2.3.0`. |
| Shipped extras (informational) | Man pages `wl-clipboard.1`, `wl-copy.1`, `wl-paste.1`. Bash, fish and zsh completions for both. `xdg-mime` at `/usr/sbin/xdg-mime`. |
| Headless Umbriel probe | PASS. `compositor: ok (exit 124)`. The probe printed `text=hi`, `type=image/png`, `png=match` and `done` (PNG: `/usr/share/icons/hicolor/1024x1024/apps/com.mitchellh.ghostty.png`). It ran about 15 s without the heavy lock, as a short compositor-smoke-style run. The lock was held by the boot-test. |
| Negative control | The same probe against `localhost/krytis:gh1950` (no wl-clipboard) failed as it should: `wl-copy: command not found`, an empty `text=`, then `FAIL: missing "text=hi"`, `"type=image/png"` and `"png=match"`, and exit 1. So the exact-line asserts catch an empty paste. |
| Boot-test | PASSED, 5/5: `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1961` on 2026-12-08 (log `/var/tmp/gh1961-boot-test.log`). It installed image `7e5d11d44d52…` onto a btrfs root and booted it headless. System state `running`, and every health assertion passed (Bazaar and Flatpak overrides, tailscaled and seatd disabled, sysupdate timers masked, no clock reset, no installer leftovers, `compress=zstd:1`, zswap with hibernation off, first-boot wizard at its keymap prompt). |
| Size impact | 171,268 B of binaries, man pages and completions, plus 35,148 B of licence files: about 206 KB in total. Image `Size`: gh1961 6,888,356,809 B and gh1950 6,888,825,289 B. Both are `origin/main` plus their own change, so the difference (468,480 B) should equal gh1950's addition (675,951 B) minus this one (206,416 B), which is 469,535 B. That matches to within about 1 KB, consistent with roughly 206 KB for wl-clipboard. No pure-main image was available locally, and pulling the published one (~7 GB) was skipped under memory pressure. |

## Skill update (same commit)

`docs/skills/bst.md` § Adding a gnome-build-meta junction element, "Check presence":
replace the bare `find .bst/staged-junctions/…` with the authoritative check, and say why:

> Check presence with `mise run bst show --deps none gnome-build-meta.bst:<path>` (or
> `…:freedesktop-sdk-extra.bst:components/<name>.bst`). `.bst/staged-junctions/` keeps one
> directory per junction ref ever staged, so a `find` there also matches elements upstream
> has since deleted or moved: on 2026-12-08 it found eight stale
> `gnomeos-deps/wl-clipboard.bst` copies, though the element had moved to
> `freedesktop-sdk-extra.bst:components/` (#1961). `find` still helps to *read* an element.
> Use the hash directory `bst show` staged most recently, or the one under this worktree's
> own `.bst/`.

`docs/skills/desktop.md`: a short note (in or next to § Sandboxed apps can't reach the
clipboard…) saying that host CLI clients such as `wl-copy`/`wl-paste` get Umbriel's
`ext_data_control_manager_v1` and `zwlr_data_control_manager_v1`, and sandboxed clients get
them only through `[[security_context_rule]]` ([umbriel's security docs](https://github.com/noctalia-dev/umbriel/blob/main/docs/user/security.md),
as of 2026-12-08). Include the headless round-trip recipe above as the way to test clipboard tools
without a session.

## Risks

- **A gnome-build-meta bump drops or moves the element.** This element sat in `gnomeos-deps/`
  until gnome-build-meta `eaa10b21` moved it. A future move breaks `bst show` on the tracking
  PR (bst.md § A junction bump that deletes an element surfaces in the vuln scan first). The
  fix is to repoint the stack line. This is the usual cost of junction reuse, and the other
  `freedesktop-sdk-extra.bst:` entries carry it too.
- **`runtime-minimal` versus `runtime-gnu`.** The issue's sketch asked for `runtime-gnu`.
  The junction element depends on `runtime-minimal`, which is enough for a C binary. The image
  ships `runtime-gnu` anyway.
- **Cold build.** x86_64_v3 changes the cache key, so no remote cache serves the element and
  krytis builds it itself. It's a small meson build with a shallow GitHub fetch, so the risk
  is low.

## Open questions and Human Decision gates

- **Design Gate (light):** a new user-visible CLI in the desktop stack. The issue already asks
  for it in this stack, and the owner filed it, so no decision is pending. Mention it in the PR
  anyway.
- Should wl-clipboard go in `stacks/desktop.bst` or `stacks/dev-tools.bst`? The plan follows
  the issue (desktop), because the tools need a Wayland session. No decision is needed unless
  the owner prefers otherwise.
- **Merge Gate:** as always.
