# Track Umbriel and Luciole releases

Tracked in [Krytis #1980](https://github.com/starlit-os/krytis/issues/1980). **Status (2026-12-09): done**, except the owner's graphical check on real hardware after merge. Supersedes the auto-track PRs [#1975](https://github.com/starlit-os/krytis/pull/1975) (umbriel) and [#1971](https://github.com/starlit-os/krytis/pull/1971) (luciole).

## Why

Three noctalia-dev elements track `refs/heads/main`, because upstream had no releases when they were added. All three released on 2026-12-08. This plan moves them to `track: v*` with the standard pre-release `exclude:` list (`docs/skills/bst.md` § `git_repo` tracking: every tag glob needs a pre-release `exclude:`), the way `desktop/noctalia.bst` and `desktop/noctalia-greeter.bst` already work.

## Research (2026-12-08, origin/main `fe1a9376`)

### Pins against releases

All three releases are **ahead of** the current pin. The current pin is an ancestor of the release in each case, so nothing the image has today is dropped. Checked with `gh api repos/noctalia-dev/<repo>/compare/<release>...<pin>` (status `behind`, `ahead_by` 0) and the reverse (status `ahead`, `behind_by` 0).

| Element | Current pin | Release (annotated tag → commit) | Release adds | Open auto PR bumps to |
|---|---|---|---|---|
| `desktop/umbriel.bst` | `1ddd3095` | v1.0.0 → `7bf60c5823f2bde80ea5878352dd399c1addbd62` | 37 commits, 2026-12-06 to 12-08 | #1975: `0577328b`, which is v1.0.0's parent. The release commit only changes `VERSION` (`0.1.0` → `1.0.0`). |
| `desktop/xdg-desktop-portal-umbriel.bst` | `62bb0456` | v1.0.0 → `605ae52badf5895c9c7d9fc577fb152f2aed5896` | 2 commits: `73960515` builds the meson version from the new `VERSION` file, `605ae52b` bumps it to 1.0.0 | No open PR. `main` is the release commit, so the next scheduled track run will open one along `main`. |
| `desktop/luciole.bst` | `v1.0.0-42-gae974b98` | v1.1.0 → `cee9d89f85be28be2a7439f300edaccf13da9454` | 17 commits (MTP/AFC transfers, trash, archive drag, UI lib resync, i18n) | #1971: `0d0ab74d`, which is v1.1.0's parent. The release commit only changes `VERSION`. |

Both auto PRs passed `Build changed elements` on trees that differ from the releases only in `VERSION`. That is good evidence that the umbriel and luciole release trees build. The portal's two commits change only its version metadata.

After the releases, upstream `main` has 5 more umbriel commits (docs, flake.lock, and `391da163` "preserve shortcut approval during cosmetic reloads", #1043) and 1 more luciole commit (`9af35206`, hover background). With `track: v*`, those wait for the next release. They are not in the image today, so nothing regresses.

### What krytis relies on

- **Patches.** `patches/` has none for umbriel, the portal or luciole.
- **Build dependencies.** No new `dependency()` calls in any of the three. Umbriel's `meson.build` diff only adds two source files and switches the dinit service from `configure_file` to `install_data`. Luciole's `meson.build` is unchanged. The portal now reads its version with `version: files('VERSION')`, which needs meson ≥ 1.1. Upstream already requires `meson_version: '>=1.3'`.
- **Session launch.** `data/start-umbriel.in` (+79 −12) changes only the dinit branch. Krytis uses the systemd user-manager path (`config/greetd-config.bst`, `config/noctalia-service.bst`), which is unchanged.
- **Portal routing.** Neither repo's `.portal` file or `umbriel-portals.conf` changed between pin and release. Umbriel's protocol XMLs (`umbriel-global-shortcuts-v1`, `-input-capture-v1` and others) change only their copyright line. `portal-routing-check` should give the same answer.
- **Config keys.** The `src/config/fields_*.cpp` changes add keys (`drop_zone_actions`, `home_output`, `persistent`, `order`, `hover_raise_delay_ms`, `tiled_edge_resize`, `windowed_fullscreen`, `cross_output_switch`, `backdrop`…). Every field name the diff removes is re-added elsewhere in the same diff. `files/umbriel/*.toml` has no `[[workspace]]` rules, so the new "named workspaces must use `home_output`" error doesn't apply. `umbriel-config-validate` is still the gate.

### Two behaviour changes the gates don't catch

Both come from umbriel `4a21119a` "feat(workspace): add global workspace identity and home outputs" (#1026, 2026-12-07). It is in v1.0.0 **and** in #1975, so it is not specific to the release. Moving off `main` doesn't avoid it.

1. **A bare number is now a workspace name, not a position.** noctalia-dev/umbriel's [workspace selectors guide](https://github.com/noctalia-dev/umbriel/blob/v1.0.0/docs/user/workspaces-switching.md#workspace-selectors) at v1.0.0: `<name>` picks "the named workspace with that name, on whichever monitor it is". `--index <1-64>` picks "that position on the monitor under the pointer", and `--index <1-64> --output <name>` picks "that position on the given monitor". "A bare number is always a name… `workspace-switch 2` there fails with `unknown workspace: 2` unless a workspace is named `2`." `files/umbriel/binds.toml:212-220` binds `Mod+Ctrl+1..9` to `"column-move-to-workspace N"`. Those binds still parse, so `umbriel config validate` passes, but each press fails at runtime. Upstream's own `examples/config.toml` (which is `/usr/share/umbriel/config.toml`, included first) moved `Mod+1..9` and `Mod+Shift+1..9` to `--index N` in the same commit. Only krytis's own binds need the fix.
2. **Workspace IDs no longer start with the output name.** noctalia v5.6.0 (krytis's pin) filters windows per output by matching `workspaceId` against an `"<output>:"` prefix ([`umbriel_workspace_backend.cpp#L161-L182`](https://github.com/noctalia-dev/noctalia/blob/v5.6.0/src/compositors/umbriel/umbriel_workspace_backend.cpp#L161-L182), `workspaceWindows()`). At v1.0.0, workspace IDs are global (`ws-1`) and carry no output prefix, so every window fails the filter whenever an output name is given. noctalia-dev/noctalia#5693 (`f94e13f0`, 2026-12-07) says the rework broke "both taskbar modes and the dock with Active Monitor Only enabled". It filters on the IPC `output` field instead. The fix is in **noctalia v5.7.0** (released 2026-12-08 13:36Z: `compare f94e13f0...v5.7.0` is `ahead`). No `auto/track-noctalia` PR is open yet; the next scheduled run should open one. Krytis's noctalia carries `patches/noctalia/launch-apps-as-systemd-services-by-default.patch`, so that bump needs its own patch-apply check (`docs/skills/bst.md` § A green track job does not prove patches apply). **Owner decision 1** below covers this.

### Text that assumes branch tracking

From `grep -rn 'refs/heads/main'` plus a search for "tracks main", "bumped daily" and "no tags" near umbriel, luciole and the portal. `.github/workflows/track-bst-sources.yml` and `mise/tasks/update-path-check` need **no change**. The `track` matrix rows (lines 948-959) key on element path, and `update-path-check` only needs a `track:` and a matrix row.

| Location | Says | Action |
|---|---|---|
| `elements/desktop/umbriel.bst:84-87` | "no tags/releases yet… same branch-tracking pattern as desktop/stb.bst" | Rewrite |
| `elements/desktop/xdg-desktop-portal-umbriel.bst:47-52` | "no tags/releases yet… same as desktop/umbriel.bst and desktop/stb.bst" | Rewrite |
| `elements/desktop/luciole.bst:6-8` | "no tags or releases (checked 2026-11-17)… Move to `track: v*`" | Rewrite |
| `docs/skills/desktop.md:480-485` | "Tracking caveat: … neither has tags/releases" | Rewrite |
| `docs/skills/desktop.md:162-163` | "`desktop/umbriel.bst` uses `track: refs/heads/main` and is ref-bumped daily" | Past tense, with the date it changed |
| `docs/skills/desktop.md:1468-1469` | same claim, in § umbriel-config-validate | Rewrite: a release can still change the schema |
| `files/umbriel/config.toml:10-11` | "tracks refs/heads/main and is ref-bumped daily" | Past tense (#980 history) |
| `mise/tasks/umbriel-config-validate:6-7` | same | Rewrite: tracks release tags |
| `mise/tasks/portal-routing-check:9` | "tracks main and ships umbriel-portals.conf" | "tracks release tags and ships…" |
| `elements/config/umbriel-config.bst:23` | "kept tracking refs/heads/main daily" (history of #980) | Leave as is: it is already past tense and correct for 2026-09 |
| `docs/skills/bst.md:2219`, `:2452`, `elements/desktop/oo7.bst:83`, `docs/skills/pam.md:642` | oo7's 2026-11-10 switch | Leave as is. Optionally cite #1980 next to #1600 at `:2452` (step 6) |

## Changes

### 1. Element sources

Hand-write the refs from the tag commits above in the git-describe form that `bst source track` produces for a tag glob (`<tag>-0-g<sha40>`). The `exclude:` list is the convention from `bst.md` § every tag glob needs a pre-release `exclude:`. None of the three upstreams has used other pre-release names so far (umbriel: `v1.0.0`; portal: `v1.0.0`; luciole: `v1.0.0`, `v1.1.0`).

`elements/desktop/umbriel.bst`:

```yaml
sources:
- kind: git_repo
  url: github:noctalia-dev/umbriel.git
  track: v*
  exclude:
  - '*rc*'
  - '*alpha*'
  - '*beta*'
  ref: v1.0.0-0-g7bf60c5823f2bde80ea5878352dd399c1addbd62
```

`elements/desktop/xdg-desktop-portal-umbriel.bst`:

```yaml
sources:
- kind: git_repo
  url: github:noctalia-dev/xdg-desktop-portal-umbriel.git
  track: v*
  exclude:
  - '*rc*'
  - '*alpha*'
  - '*beta*'
  ref: v1.0.0-0-g605ae52badf5895c9c7d9fc577fb152f2aed5896
```

`elements/desktop/luciole.bst`:

```yaml
sources:
- kind: git_repo
  url: github:noctalia-dev/luciole.git
  track: v*
  exclude:
  - '*rc*'
  - '*alpha*'
  - '*beta*'
  ref: v1.1.0-0-gcee9d89f85be28be2a7439f300edaccf13da9454
```

### 2. Element header comments

Follow `noctalia-greeter.bst`: the `ref:` says which release is pinned, and the comment doesn't repeat it.

`umbriel.bst`, replace lines 84-87 ("Update-path gate: … first tagged release."):

```
# Update-path gate: upstream noctalia-dev/umbriel tags releases v* (first:
# v1.0.0, 2026-12-08). kind: git_repo, track: v* with the standard
# pre-release excludes, the same as desktop/noctalia.bst; the ref: below is
# the pinned release. It tracked refs/heads/main from #775 until #1980.
```

`xdg-desktop-portal-umbriel.bst`, replace lines 47-52:

```
# Update-path gate: upstream noctalia-dev/xdg-desktop-portal-umbriel tags
# releases v* separately from noctalia-dev/umbriel (first: v1.0.0,
# 2026-12-08). kind: git_repo, track: v*, the same as desktop/umbriel.bst.
# It tracked refs/heads/main from #775 until #1980.
```

Also in this file, lines 4-6 ("this pin and desktop/umbriel.bst's must both include it"). The claim is still true, but it now means both *releases*. Add a short clause: "Both pins are now releases; a portal release that needs a newer compositor protocol than the pinned umbriel release has to wait for it (or the reverse)."

`luciole.bst`, replace lines 6-8:

```
# Update-path gate: upstream noctalia-dev/luciole tags releases v* (v1.0.0
# 2026-12-03, v1.1.0 2026-12-08). kind: git_repo, track: v*, the same as
# desktop/umbriel.bst. It tracked refs/heads/main from #1649 until #1980.
```

The rest of `luciole.bst` keeps its "as of b40c963" and "at ref 6bf677c" notes. They record when each fact was checked, not the pin.

### 3. Umbriel keybinds (needed by the v1.0.0 selector change)

`files/umbriel/binds.toml:211-220`:

```toml
# niri: Mod+Ctrl+N move-column-to-workspace N. `--index N` is position N on
# the monitor under the pointer (noctalia-dev/umbriel's "Workspace
# selectors" user guide). Since umbriel 4a21119a (v1.0.0) a bare `N` names a
# workspace called "N" and fails with `unknown workspace` unless one exists
# (#1980).
"Mod+Ctrl+1" = "column-move-to-workspace --index 1"
…
"Mod+Ctrl+9" = "column-move-to-workspace --index 9"
```

`files/umbriel/binds.toml:25-26`: change the header's syntax example from `"column-move-to-workspace 1"` to `"column-move-to-workspace --index 1"`.

Before editing, grep the tree again for any other bare-number selector. The action names are spelled out in full, so a match can't come from a substring:

```sh
grep -rnE '"(workspace-switch|(column|window)-move-to-workspace(-silent)?|workspace-swap|workspace-move-to-output [^ "]+|workspace-return-home) [0-9]+[ "]' \
  files/umbriel mise elements docs/skills
```

Run on 2026-12-08, it matched `files/umbriel/binds.toml:212-220` (the nine binds) and `:26` (the header example). It also matched `docs/skills/desktop.md:1484`, which is history of the `name:arg` → words rename (`e8ab5b00`). Leave that line, because it is correct for its date. The new paragraph in step 4 carries the `--index` form.

### 4. Docs and task headers (same PR)

- `docs/skills/desktop.md:480-485` (§ Umbriel, "Tracking caveat"): replace the paragraph with: both repos tag releases v* separately since 2026-12-08, and both elements track `v*` (#1980). Note that a portal feature that needs a new umbriel protocol lands only when both have released.
- `docs/skills/desktop.md:162-163`: "used `track: refs/heads/main` and was ref-bumped **daily** (until #1980 moved it to release tags)". The argument still holds, because a release bump can rename keys too.
- `docs/skills/desktop.md:1468-1470`: "`desktop/umbriel.bst` tracks release tags (`refs/heads/main` until #1980), and `bst source track` cannot re-vendor a `kind: local` data file." Keep "run it after any `chore(deps): update umbriel` bump".
- `docs/skills/desktop.md`, after the "Action arguments moved from `name:arg` to words" paragraph (~line 1490), add a new learning paragraph:
  > **A bare number became a workspace name.** Upstream `4a21119a` (2026-12-07, in v1.0.0, `feat(workspace): add global workspace identity and home outputs`) made every workspace selector a name unless it is written `--index N`, which is position N on the monitor under the pointer. `"column-move-to-workspace 1"` still parses, so `umbriel-config-validate` passes, but at runtime it fails with `unknown workspace: 1`. Krytis's `Mod+Ctrl+1..9` binds went to `--index` in #1980. The same commit made workspace IDs independent of the output, which broke noctalia v5.6.0's per-output taskbar and dock filtering (noctalia-dev/noctalia#5693, fixed in v5.7.0). Read an umbriel bump's `docs/user/actions.md` diff, not just the validator's result.
- `files/umbriel/config.toml:10-11`: "desktop/umbriel.bst tracked refs/heads/main then (release tags since #1980) and was ref-bumped daily…". Keep the rest of the #980 history.
- `mise/tasks/umbriel-config-validate:6-7`: "desktop/umbriel.bst follows upstream release tags (refs/heads/main until #1980) through .github/workflows/track-bst-sources.yml." Header comment only, no logic change.
- `mise/tasks/portal-routing-check:9`: "desktop/xdg-desktop-portal-umbriel.bst tracks upstream release tags and ships…".
- `docs/design/image-inventory.md`: no change. The rows don't name a version or track mode.

### 5. Ratchet: deferred

Not in this PR (entrapta's review). Numeric workspace names are valid upstream (`workspace-switch 4 --create` is a documented example), so a check that rejects every bare number would reject valid config. If one is added later, it should only cover krytis's own positional binds, for example that each `Mod+Ctrl+1..9` bind in `files/umbriel/binds.toml` uses `--index`. The step 4 paragraph in `desktop.md` records the trap meanwhile.

### 6. Skill learning (`docs/skills/bst.md`)

In § Tracking cooldown, the "Nothing closes a tracking PR…" bullet (`:2452`): after the #1600/#1580 example, add "#1980 did the same for umbriel and luciole (#1975, #1971)". In § tar → git_repo switch when releases appear: add one sentence that the same switch applies to a `git_repo` on a branch. Moving from `main` to the first tag is usually a step *forward* (check with `gh api …/compare/<tag>...<pin>`). It can still carry behaviour changes that the config gates don't parse (see `desktop.md` § the new paragraph).

## Verification

Order matters: cheap checks first, and the image build last. melog had 15/15 GB swap in use and a load average of ~15 on 2026-12-08. Before `mise run build`, check `free -g` and other threads' VMs, and prefer a quiet window or `mise run remote-build` from the laptop. Every heavy step runs under `mise run heavy-lock` (`AXEL.md` § Builds and VM runs share the machine with other threads). The image gets its own tag, `localhost/krytis:gh1980`, inside the same locked command as the build, so a queued job can't overwrite `latest` before the tag is taken.

- [x] **Refs resolve.** `mise run bst show --deps none --format '%{name} %{key}' desktop/umbriel.bst desktop/xdg-desktop-portal-umbriel.bst desktop/luciole.bst`. Expect three new keys (baseline on origin/main: `9a63ad68`, `5dde3bd3`, `43e2f040`).
- [x] **Track resolves to the hand-written refs, in a throwaway checkout.** Don't track in this worktree. `bst source track` rewrites `ref:` in place, and restoring by resetting `elements/` and reapplying a whole-tree patch risks the branch's other edits. Instead:
  ```sh
  git worktree add --detach /var/tmp/krytis-gh1980-track HEAD   # this branch's committed state
  cd /var/tmp/krytis-gh1980-track
  mise run bst source track desktop/umbriel.bst desktop/xdg-desktop-portal-umbriel.bst desktop/luciole.bst
  git diff --exit-code -- elements/desktop/umbriel.bst elements/desktop/xdg-desktop-portal-umbriel.bst elements/desktop/luciole.bst
  cd - && git worktree remove --force /var/tmp/krytis-gh1980-track
  ```
  An empty diff (exit 0) means the glob resolves to exactly the refs from step 1. If upstream has tagged since, the diff shows the newer tag: update step 1 or note it. This is the first `bst source track` run for this issue; none was run during planning. If the throwaway checkout isn't available, restore only the three element files tracked (`git restore -- <those three paths>`), never all of `elements/`.
- [x] `mise run update-path-check` passes.
- [x] `mise run docs-links` passes.
- [x] `mise run build-changed --dry-run` lists the three elements, `config/umbriel-config.bst` and `config/umbriel-skel.bst` (through `files/umbriel/`), and nothing unexpected.
- [x] `mise run toolchain-cache-check --pull` passes (Toolchain Gate: the build must not start compiling freedesktop-sdk's toolchain).
- [x] **Build and tag under the lock:**
  ```sh
  mise run heavy-lock -- sh -c \
    'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1980'
  ```
  `build` also runs `lint`, `umbriel-config-validate`, `cracklib-dict-check`, `portal-routing-check`, `sigpolicy-check` and `swap-audit`. Record the `umbriel-config-validate` and `portal-routing-check` results in the PR body. Routing should be unchanged: the Umbriel portal for ScreenCast/Screenshot/InputCapture/GlobalShortcuts, and `luciole;gnome` for FileChooser.
- [x] **Headless smokes against the tag:** `mise run compositor-smoke --compositor umbriel --shipped-config --image localhost/krytis:gh1980` and `mise run umbriel-portal-smoke --image localhost/krytis:gh1980`. They show that v1.0.0 starts with krytis's merged config and that the portal path still works.
- [x] **Boot test in a Rex pane, under the lock:** `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1980`. It is a root step, so it can't run in the agent's shell (`AXEL.md` § Root steps run in a Rex pane, not in the agent's shell). Tell the owner first so the PIN/touch prompt is expected, and say if the pane is queued on the lock.
- [ ] **Graphical check by the owner** (pending: the owner checks on real hardware after merge, decided 2026-12-09) (logs don't prove a UI). Use two outputs if possible (two QEMU displays, or real hardware with two monitors), because the noctalia regression only shows when windows are filtered per output.
  - At the greeter, Umbriel is preselected and logs in.
  - `Mod+Ctrl+2` moves the focused column to position 2 on the monitor under the pointer. `Mod+2` and `Mod+Shift+2` (upstream defaults) still work.
  - Luciole opens from the dock and as the FileChooser.
  - **noctalia taskbar, both modes** (all outputs, and current output only): each bar lists the windows on its own output. Move a window to the other output and check that both bars update.
  - **Dock with Active Monitor Only on:** it shows only the windows on the active monitor, and the list follows focus between outputs.
  - Expected result: these pass only with noctalia ≥ v5.7.0 (decision 1). With v5.6.0, the per-output views come up empty. With a single output, only the unfiltered taskbar mode can be checked, so say so in the PR body.
  - Record the results in the PR body.
- [x] Image version, in the booted VM: `umbriel --version` reports 1.0.0. `/usr/share/umbriel/config.toml` has `--index` binds.

## Verification results (2026-12-09, melog)

Decision 1 went the (b) way without waiting: the build used this branch with #1987
(noctalia v5.6.0 → v5.7.0, ref-only) merged in, in a throwaway checkout (`837974e1`), so
the image is what `main` holds once both PRs land.

- **Refs:** `bst show` gives new keys `a07bf3d5` (umbriel), `9e568548` (portal) and `aa78d909`
  (luciole). In a throwaway checkout, `bst source track` on the three elements left
  `git diff --exit-code` empty: the glob resolves to exactly the hand-written refs.
- `update-path-check` and `docs-links` passed. `build-changed --dry-run` listed exactly the
  three elements, `config/umbriel-config.bst` and `config/umbriel-skel.bst`.
  `toolchain-cache-check --pull`: 67/67 in the local cache.
- **Build** (`localhost/krytis:gh1980`, `KRYTIS_COMMIT=837974e1`): every gate passed: lint,
  `umbriel-config-validate`, `cracklib-dict-check`, `portal-routing-check` (routing files
  `/etc/xdg/xdg-desktop-portal/umbriel-portals.conf` and the umbriel portal's own),
  `dbus-activation-check`, `sigpolicy-check` and `swap-audit`.
- **Smokes:** `compositor-smoke --compositor umbriel --shipped-config` PASSED and
  `umbriel-portal-smoke` PASSED.
- **Versions in the image:** `umbriel 1.0.0 (v1.0.0)`, `noctalia v5.7.0`.
  `/etc/xdg/umbriel/binds.toml` has the nine `column-move-to-workspace --index N` binds
  (plus the header example), and `/usr/share/umbriel/config.toml` has upstream's nine
  `workspace-switch --index` binds.
- **Boot:** `boot-test --image localhost/krytis:gh1980` PASSED 5/5.
- **Graphical check:** the owner checks on real hardware after merge (decided 2026-12-09).

## Rollout

- [x] Branch `1980-track-umbriel-and-luciole-releases` in this worktree. Steps 1-4 and 6 (step 5 is deferred), one commit per logical change, signed. Commit messages follow `AGENTS.md` § Commit format.
- [x] PR body (#2015): the research table above, the two behaviour changes, verification evidence, and "Supersedes #1975 and #1971; they will be closed by hand after this merges" (`bst.md` § Nothing closes a tracking PR…).
- [x] **#1975 must not merge on its own.** (Done: #1975 was closed before its window; its successor #1984 was closed on 2026-12-09 before 19:13Z, and #1987 merged before #2015.) It would land umbriel ≥ `4a21119a` without the binds fix, and with noctalia v5.6.0. The Umbriel bump has to stay behind both the `--index` binds and a compatible noctalia pin (≥ v5.7.0). The owner settles this through **decision 3**, before #1975's merge window opens (see below for when that is and what holds it).
- [x] #1971 (luciole) (not needed: the owner had it closed with #1984 and #1985 on 2026-12-09) has no demonstrated workspace blocker. It may merge on its own schedule. If it does, rebase this PR onto it. Only the `track:`/`ref:` lines of `luciole.bst` conflict, and this PR's values win.
- [x] Close the superseded PRs (done before merge instead, on the owner's call: #1984, #1985 and #1971 were closed on 2026-12-09, and none reopened before #2015 merged) with `gh pr close <n> --delete-branch --comment "Superseded by #<this PR>: desktop/<x>.bst now tracks v* release tags."`. That covers #1975 (unless decision 3 already closed it), #1971 (if still open), and any `auto/track-xdg-desktop-portal-umbriel` PR opened in the meantime. Close them only after the merge, otherwise the hourly run reopens them.
- [x] (Done 2026-12-09: the schedule hadn't fired since 00:42Z, so `track-bst-sources` was dispatched by hand on `main`, runs 48304325038 and 48304336308; the umbriel, portal and luciole jobs succeeded and no `auto/track-*` branch for them exists.) After merge, the next scheduled `track-bst-sources` run should leave all three elements unchanged (`has_changes=false`). Check that no new `auto/track-{umbriel,xdg-desktop-portal-umbriel,luciole}` branch appears.
- [x] Archive (#2015): `git mv docs/plans/2026-12-08-track-umbriel-and-luciole-releases.md docs/plans/done/` in the same PR, after the verification boxes above are ticked with their evidence.

## Risks

- **Downgrade relative to the current pin: none.** Every release contains its element's current pin. The only commits left out are the ones upstream made after the release (5 umbriel, 1 luciole, 0 portal), and the image doesn't have them today.
- **Downgrade relative to #1975/#1971: none in content.** Each PR is the release's parent, and the release adds only a `VERSION` bump.
- **The umbriel jump is large (37 commits, 300+ files).** Layout, overview, workspace and input changes ship together. The gates cover config parsing, portal routing and boot. Day-to-day behaviour is the owner's graphical check.
- **noctalia v5.6.0 + umbriel v1.0.0 breaks the taskbar and the "active monitor only" dock**, whichever path lands umbriel ≥ `4a21119a`. See decision 1.
- **Slower upstream fixes.** Release tracking waits for upstream to tag. Umbriel's post-release `391da163` (shortcut approval survives cosmetic reloads) is an example. If a later main-only fix matters, the fallback is a `kind: patch` carry (`docs/design/carried-patches.md`), not a return to branch tracking.
- **The portal and compositor release separately.** A future portal release could need an umbriel protocol change that isn't released yet. The build would still pass, because the portal doesn't link umbriel. The feature would fail at runtime. The `desktop.md` note in step 4 records this.

## Decisions for the owner

1. **noctalia v5.7.0 sequencing.** (a) Bump `desktop/noctalia.bst` to v5.7.0 in this PR, with a patch-apply check (`bst source checkout`) and the same build/boot. (b) Merge noctalia's own tracking PR first, once the next run opens it, and hold this PR until then. (c) Accept a broken taskbar/dock filter until noctalia catches up. Recommendation: **(b)**, falling back to (a) if the tracking PR doesn't open by the time this PR is verified. It keeps the noctalia patch review in its usual PR.
2. **Ratchet: deferred** (step 5). Nothing to decide now. A later check should cover only krytis's positional binds.
3. **How to keep #1975 from merging itself.** Decide before its window opens.
   - **When it opens.** #1975's head carries `Tracking-Merge-At: 2026-12-09T13:17:15Z` (`Tracking-Ready-At: 2026-12-09T01:17:15Z`). That time only makes it *eligible*. `scripts/tracking-cooldown.sh` calls `scripts/tracking-merge.sh` on the first scheduled run (`cron: '13 * * * *'`) that reaches the cooldown step with the PR open, `Merge-At` passed, and `TRACKING_AUTOMERGE` not `false`. `tracking-merge.sh` then merges if "CI passed" passes and every other check passed or was skipped. The first such run is **2026-12-09 14:13Z**. #1971's equivalents are `13:14:23Z` and the same 14:13Z run.
   - **Draft doesn't hold.** `scripts/tracking-pr.sh:123-125` runs `gh pr ready` again on every run once `Tracking-Ready-At` has passed. The merge gate doesn't look at draft state anyway.
   - **No per-PR hold exists.** The scripts read no label, review state or comment. The only documented switch is the job-level env `TRACKING_AUTOMERGE: "false"` in `.github/workflows/track-bst-sources.yml` (read at `tracking-cooldown.sh:163`; used today by `track-linux-cachyos` and three other jobs). On the shared `track` matrix job it would turn auto-merge off for *every* git_repo element in that matrix, and it needs its own PR to `main`.
   - **Options.** (a) **Close #1975** before 14:13Z on 2026-12-09. The next run treats it as "closed PR" and opens a fresh one with `First-Seen: now`, so it is ready 12h later and eligible to merge 24h later. Repeat if this PR still hasn't landed. (b) **Hold explicitly through the workflow.** Add `TRACKING_AUTOMERGE: "false"` to the `track` job in its own PR, with an issue to revert it, and accept that every git_repo tracking PR then needs a manual merge. Recommendation: **(a)**. It is local to #1975, and #1975 is superseded anyway. Leave #1971 alone.
