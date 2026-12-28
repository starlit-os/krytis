# Desktop Stack Reference

Load when working with greetd, noctalia-greeter, wlroots, Umbriel, or the mesa GPU driver configuration.

## Component Map

| Binary | Element | Notes |
|---|---|---|
| `greetd` | `desktop/greetd.bst` | Login session manager; ships the systemd unit |
| `noctalia-greeter-compositor` | `desktop/noctalia-greeter.bst` | wlroots compositor run by greetd |
| `noctalia-greeter` | `desktop/noctalia-greeter.bst` | Wayland client (UI) spawned by the compositor |
| `umbriel` | `desktop/umbriel.bst` | The user session compositor (C++/wlroots): default since #1566, the only one since niri was removed in #1567 — see below |
| `xdg-desktop-portal-umbriel` | `desktop/xdg-desktop-portal-umbriel.bst` | Screencast/Screenshot portal backend for umbriel |
| `wlroots.so` | `desktop/wlroots.bst` | Shared by umbriel, noctalia-greeter-compositor and cage |

Config (PAM, greetd.toml, sysusers, tmpfiles, systemd drop-ins): `config/greetd-config.bst`.
## The compositor: umbriel (#774/#775)

`noctalia-dev/umbriel` — wlroots-based (C++23), scrolling/dwindle/master
layouts, built by the same team as `desktop/noctalia.bst` and described
upstream as "Noctalia's compositor side". It came in additive (#774), as a
second selectable greetd session next to niri, became the default session in
#1566, and is the only session since niri was removed in #1567. See
§ Umbriel is the default session (#1566) and § niri was removed (#1567) below.

Dependency overlap with the rest of the stack is unusually high:
`desktop/wlroots.bst` is already pinned to `0.20.2`, inside umbriel's
required `wlroots-0.20 >=0.20.1,<0.21.0` range. X11 comes from wlroots:
upstream `16d50317` replaced umbriel's xwayland-satellite supervisor with
wlroots' native Xwayland and made `meson.build` `error()` unless wlroots has
`WLR_HAS_XWAYLAND=1`. That broke `main` at #1017 until `desktop/wlroots.bst`
got `-Dxwayland=enabled` (#1040, see [`bst.md`](bst.md) § wlroots-0.20
Constraints). umbriel's own scene-graph fork (`umbrielfx`, a SceneFX hard
fork) builds in-tree as a static archive via `subdir('umbrielfx')` in
`meson.build`, so there is no separate cargo-vendoring step. The one genuinely new packaging
surface was `xdg-desktop-portal-umbriel` (screencast/screenshot portal
backend) — no existing element anywhere provided this.

### umbrielfx has a hard, non-optional `dependency('egl')`/`dependency('glesv2')` — no epoxy fallback

This is the load-bearing discovery of #775, and the reason umbriel took real
investigation rather than a straight copy of `desktop/noctalia-greeter.bst`'s
pattern. `desktop/noctalia-greeter.bst`'s own compositor code can survive the same
"fdsdk mesa doesn't expose `egl.pc`/`glesv2.pc`" gap (see `bst.md`) unaided, because its
*own* `meson.build` degrades to libepoxy:

```meson
egl_dep = dependency('egl', required: false)
gles2_dep = dependency('glesv2', required: false)
if not egl_dep.found()
  egl_dep = dependency('epoxy')
endif
if not gles2_dep.found()
  gles2_dep = dependency('epoxy')
endif
```

(That fallback is no longer *exercised*: `desktop/noctalia-greeter.bst` — like
`desktop/cage.bst` — now build-depends on `components/mesa-headers.bst` since wlroots
flipped to `-Drenderers=gles2,vulkan`, so both `dependency()` calls succeed. See § wlroots
renderers below. The point here is that its source *could* have coped without it.)

`umbrielfx/meson.build` has no such fallback — `dependency('egl')`,
`dependency('gbm')`, and `dependency('glesv2')` are called directly, required
by default, with zero optionality. At the time of #775 `bst.md`'s note stopped at the gap
("fdsdk mesa doesn't expose `egl.pc`/`glesv2.pc`"), and reading only that would have
wrongly concluded umbriel can't be packaged at all — `bst.md` now carries the fix in the
same section (§ fdsdk mesa doesn't expose `egl.pc` / `glesv2.pc` — `components/mesa-headers.bst`
puts them back), so the trap is closed there too. The fix was found by cloning the pinned
`freedesktop-sdk` ref locally and grepping its own element tree (freedesktop-sdk's own
`components/mesa-headers.bst`) rather than trusting the letter of an existing doc note:
`freedesktop-sdk.bst:components/mesa-headers.bst` exists
specifically to regenerate `egl.pc`/`glesv2.pc`/`gl.pc` (standard
`%{libdir}/pkgconfig`, *not* mesa's namespaced `GL/default` split) plus the
matching `EGL/`/`GLES2/`/`GLES3/`/`KHR/` headers — `components/libglvnd.bst`
deliberately `rm`s those three `.pc` files from its own install, and
`mesa-headers.bst` is the fdsdk-provided element that puts them back. It's
normally only reached as a `build-depends` of other components (`libepoxy`,
`gstreamer-plugins-base`, `sdl2-compat`, `sdl3`, `v4l-utils`) — `build-depends`
never propagates to a downstream consumer's own sandbox, so anything that
`dependency('egl')`s directly (like umbriel) must declare it itself. The
actual runtime `libEGL.so.1`/`libGLESv2.so.2` still come from
`components/libglvnd.bst` separately (`mesa-headers.bst` ships no `.so` of
its own) — declared in `desktop/umbriel.bst`'s `depends:`.

`gbm.pc`/`libdrm.pc` are unaffected by this (mesa's own `GL/default`
namespace does ship them) — `desktop/umbriel.bst` uses the same
`extensions/mesa/mesa.bst` + `extensions/mesa/libdrm.bst` +
`prepend-mesa-env` PKG_CONFIG_PATH pattern as `desktop/wlroots.bst` and
`desktop/noctalia-greeter.bst` for those.

If a *future* wlroots-based element hits the same "hard `dependency('egl')`/
`dependency('glesv2')`, no epoxy fallback" wall, this is the fix — add
`freedesktop-sdk.bst:components/mesa-headers.bst` to `build-depends`, not a
hand-rolled `.pc` file, and not "give up, can't be packaged."

### Transitive `depends:` resolution — and where it stops

`desktop/umbriel.bst` links `libwlroots.so` directly. BuildStream stages an element's `depends:`
*and that dependency's own `depends:`, recursively* into the consuming
element's build sandbox — so `libinput` (`>=1.23`), `libseat`, `pixman`
(`>=0.43.0`), and `wayland-server` (`>=1.24`) all resolve for
`desktop/umbriel.bst` transitively through `desktop/wlroots.bst`'s own
`depends:`, with no explicit re-declaration needed (same as
`desktop/noctalia-greeter.bst`, which also depends on `wlroots.bst` and also
doesn't re-list `libinput.bst` despite its own compositor code calling
`dependency('libinput')` directly).

**This does not extend to `build-depends:`.** `extensions/mesa/libdrm.bst`
is one of `desktop/wlroots.bst`'s *build*-depends (needed only inside
wlroots's own build sandbox, for its own `libdrm.pc` lookup) — it never
propagates anywhere, so `desktop/umbriel.bst` and
`desktop/noctalia-greeter.bst` both have to re-declare it directly, even
though both also depend on `wlroots.bst`. Check *which* dependency list an
upstream `dependency()` call resolved through before assuming "it's already
in the graph somewhere" is enough — `depends:` recurses, `build-depends:`
does not.

xkbcommon and cairo/pango do **not** resolve transitively either —
`wlroots.bst` only `build-depends` on `libxkbcommon.bst` and never touches
cairo/pango at all — so `desktop/umbriel.bst` declares
`components/libxkbcommon.bst`, `components/cairo.bst`, and
`components/pango.bst` directly in its own `depends:`, matching
`desktop/noctalia-greeter.bst`'s identical direct declarations.

### Config: a vendored copy rots against a daily-tracked binary — `[include]` it instead (#980)

umbriel's own `examples/config.toml` is a complete, working default that the upstream
team explicitly designed to pair with Noctalia — it already has window rules
matching `dev.noctalia.Noctalia` and `dev.noctalia.UmbrielSharePicker`, and a
layer rule blurring every `noctalia-*` namespaced layer-shell surface
(panels, launcher, notifications, OSD). `desktop/umbriel.bst`'s own
`meson.build` already installs this file verbatim to
`<datadir>/umbriel/config.toml` (tier 3 of umbriel's 4-tier config lookup —
see `PACKAGING.md`'s "Configuration lookup" section) — no seed-service
pattern needed (config lookup gracefully falls back to it, unlike
`noctalia-greeter`'s mutable `/var` `greeter.toml`, which needs
`config/greeter-config-seed.bst`'s oneshot-unit pattern).

`config/umbriel-config.bst` ships an **overlay** one tier higher, at
`/etc/xdg/umbriel/config.toml` (`$XDG_CONFIG_DIRS`, tier 2): an `[include]`
of `/usr/share/umbriel/config.toml`, then the krytis fragments
(`input.toml`, `layout.toml`, `colors.toml`, `rules.toml`, `binds.toml`),
then its own `[general]`/`[environment]`. The split mirrors niri's old
`files/niri/*.kdl` and the port that filled it is #982, below; #980 is why the base layer is an
include rather than a copy. Fragment paths are relative and resolve against
`/etc/xdg/umbriel/`, so they only work because `umbriel-config.bst` installs
them beside `config.toml` — the element's install loop and
`config.toml`'s `files = [...]` list have to stay in step, which is what
`mise run umbriel-config-validate` now checks by name.

**This file used to be all 836 lines of upstream's example, vendored with the
two edits applied, and that is what #980 had to undo.** The reasoning at the
time was: "config lookup is first-match, not merged across tiers, so a
fragment at tier 2 would silently drop every upstream default — the full file
has to be duplicated, not diffed." The premise is true; the conclusion is
not. **Tier selection and `[include]` merging are two separate mechanisms.**
Lookup picks exactly one file, and *then* that file's `[include]` list is
expanded and deep-merged before any field is read — so a tier-2 file can pull
tier 3 in by hand and layer onto it after all.

Why it mattered: `desktop/umbriel.bst` used `track: refs/heads/main` and was
ref-bumped **daily** by `track-bst-sources.yml` (until #1980 moved it to release tags;
a release bump can rename keys just the same), while `files/umbriel/config.toml`
is a `kind: local` data file that `bst source track` cannot touch. A full copy
is therefore structurally guaranteed to drift from the binary shipped beside
it. It did, on 2026-09-16, six days after the vendor: upstream renamed
`window-cycle-width` → `window-cycle-primary-extent` (`2f2e4e3`),
`layout.width_presets` → `extent_presets` (same commit),
`layout.scrolling.default_width_fraction` → `default_extent_fraction`
(`32cc131`), and `window_rule.default_size = [w, h]` →
`default_floating_size_px = { width, height }` (`8a2c591`). Six settings in
the shipped config were dead for twelve days and nothing noticed.

The failure was quiet by design: unknown keys and unknown keybind actions are
**warnings**, not fatal. `src/config/store.h` documents that only missing
explicit paths, invalid includes, syntax errors, and DRM policy errors fail
closed — everything else keeps the compatibility fallback to defaults. So
umbriel starts, logs `[WRN] [config] … ignoring keybind`, and quietly runs
without those settings. `umbriel validate` is stricter than the loader and
treats any diagnostic as invalid, which is what makes it usable as a gate.

Merge semantics that make the overlay safe (`src/config/config_merge.cpp`,
`deepMerge`):

- Tables merge **recursively**, so `[keybinds]` keeps every upstream bind and
  only `Mod+Return` is replaced; `Mod+Return` itself merges key-by-key, so
  setting only `action` inherits upstream's `repeat`/`allow_when_inhibited`.
- Non-table values and non-table arrays are **replaced wholesale** — that is
  what `autostart = [ … ]` relies on, and it is also how a later file
  drops what an earlier one contributed (including via an empty array).
- Arrays of tables (`[[window_rule]]`, `[[layer_rule]]`, `[[workspace]]`,
  `[[input.device]]`) **accumulate** across files rather than replacing.
- A missing include **fails closed**, so a build where upstream stops
  installing its packaged default breaks loudly instead of silently dropping
  every krytis default.

The one assumption the overlay carries that `umbriel validate` cannot check:
upstream documents `[keybinds]` as *replacing* the built-in bind set, so the
overlay's bare `[keybinds]` is only safe while the included file contributes
the full set. If upstream ever drops `[keybinds]` from its example, the
merged config would have exactly one bind — and still validate.
`mise run umbriel-config-validate` asserts the base table's presence for that
reason.

Verified on the reference machine (installed binary `umbriel 0.1.0
(8929c2d88f35)`), proving the merge rather than assuming it:

| Config | Result |
|---|---|
| include sets `layout.gap = 99999`, nothing overrides | invalid, diagnostic cites the *included* file — includes are really parsed |
| include sets `99999`, main file sets `gap = 8` | `config: ok` — main file wins over its includes |
| include points at a nonexistent path | invalid, `include not found` — fails closed |
| the real overlay against `/usr/share/umbriel/config.toml` | `config: ok` |

### The niri port, and the tier-1 seed that makes it reachable (#982)

`files/umbriel/` is the TOML port of niri's `files/niri/*.kdl` (deleted with
niri in #1567; read it at any commit before that), split the same way. About
**90%** of the niri config carried across; the residue is § Capability gaps
below, the list of gaps accepted when niri was removed, deliberately left
unbound rather than approximated.

**The load-bearing half is `config/umbriel-skel.bst`, not the fragments.**
noctalia ships an Umbriel theme template
(`/usr/share/noctalia/assets/templates/umbriel/`, registered in
`builtin.toml` as `[templates.umbriel]`). It renders the palette to
`~/.config/umbriel/noctalia.toml`, and its `apply.sh` then needs
`~/.config/umbriel/config.toml` to exist to include it. Since noctalia v5.4.0
(noctalia-dev/noctalia `86ab912ea`, 2026-10-21, closing
[noctalia#4967](https://github.com/noctalia-dev/noctalia/issues/4967)) the
missing-file branch refuses instead of writing anything:

```sh
config_file="$config_dir/config.toml"          # ~/.config/umbriel/config.toml
if [ ! -f "$config_file" ]; then
    printf 'Warning: %s is missing; add the Noctalia theme include ...' ... >&2
    exit 1
fi
```

umbriel reads `/etc/xdg/umbriel/config.toml` only while the account has **no**
`~/.config/umbriel/config.toml`; lookup is first-match, and the tiers don't
merge. So without a seed, on noctalia ≥ v5.4.0, the account keeps every krytis
default but never gets noctalia's colours: `noctalia.toml` is rendered and
nothing includes it. noctalia reports a failed hook on every theme apply, in
its log and as a transient status in its settings window if that is open.
**Before v5.4.0 this was the #490 trap**: `apply.sh` created a `config.toml`
holding only the palette include, so `/etc/xdg/umbriel/` was never read again,
and every krytis default *and* upstream's packaged default (pulled in by the
tier-2 overlay) vanished silently (#982). Either way the seed is what makes
the template work. With
it present, `apply.sh` preserves every user-owned entry in the required
`[include]` list and adds its own to the optional one, which umbriel applies
*after* the required files — so precedence lands correctly with no
coordination between the two projects:

```toml
[include]
files = ["/etc/xdg/umbriel/config.toml"]

[include.optional]
files = ["noctalia.toml"]
```

(noctalia ≤ v5.1.0 wrote a single required list,
`files = ["/etc/xdg/umbriel/config.toml", "noctalia.toml"]`, relying on
last-entry-wins instead. v5.2.0 moved to the optional section and added a
`build_required()` pass that migrates the old entry out. Both shapes put the
palette after the system config: umbriel merges `include.files`, then
`include.optional.files`, then the including file itself (umbriel
`src/config/config_merge.cpp`, `expandFile`). The optional shape also skips a
missing palette silently, where a missing required include logs
`include not found`.)

**v5.4.0 doesn't repair a stub an older noctalia already wrote.** An account
that had the umbriel template enabled with no seed, under noctalia v5.1.0 to
v5.3.x, still has a tier-1 `config.toml` that shadows `/etc/xdg/umbriel/`.
Each of the three shapes it can have passes `umbriel config validate`, so
nothing flags it:

| Written by | Stub |
|---|---|
| v5.1.0 | `[include]` `files = ["noctalia.toml"]` |
| v5.1.0, then rewritten by v5.2.0+'s `build_required()` | `[include]` `files = []` and `[include.optional]` `files = ["noctalia.toml"]` |
| v5.2.0 – v5.3.x | `[include.optional]` `files = ["noctalia.toml"]` |

To check an account, run
`grep -qF /etc/xdg/umbriel/config.toml ~/.config/umbriel/config.toml || echo "no system include"`.
To fix it, make `/etc/xdg/umbriel/config.toml` the **first** entry of
`[include]` `files`, adding the table if the file has none, and keep
everything else in the file:

```toml
[include]
files = ["/etc/xdg/umbriel/config.toml"]   # or prepend it to the existing list
```

The account's own settings stay, because umbriel applies the including file
after its includes. The palette still comes last, because `[include.optional]`
is merged after `[include]`. noctalia's next theme apply moves a required
`"noctalia.toml"` entry into the optional list. Verified 2026-11-30 against
`localhost/krytis:latest` (umbriel 0.1.0, noctalia v5.6.0): each stub and its
fix passes `umbriel config validate -c`, and a probe copy of the system config
in the fixed file's `[include]` is read (its own relative includes show up in
the `--json` diagnostics).

Unlike niri's old skel seed, which copied the *same* files to both tiers, the
umbriel seed is a different file — a two-line include. Copying `/etc/xdg`'s config into
every home directory would freeze that copy per-account; an include keeps the
account tracking the image.

**`umbriel config validate` is strict enough to be a real port gate.** It
rejects all three failure classes, verified by construction against
`2c683caf4bcc`:

| deliberately broken input | diagnostic |
|---|---|
| `"Mod+Nonsense_Key" = "window-close"` | `ignoring keybind 'Mod+Nonsense_Key' (bad chord)` |
| `"Mod+Page_Down" = "no-such-action"` | `ignoring keybind 'Mod+Page_Down' (unknown action …)` |
| `[layout] not_a_key = 1` | `unknown key layout.not_a_key` |

So `config: ok` on the ported tree is a positive statement about every bind,
action name, key name and config path in it — not merely "the TOML parsed".
Validate the whole tree against the image binary without a rebuild:

```shell
podman run --rm -v "$PWD/files/umbriel:/etc/xdg/umbriel:ro,Z" \
  --entrypoint umbriel localhost/krytis:latest \
  config validate -c /etc/xdg/umbriel/config.toml
```

#### Translation notes that are not obvious from either config

- **`[environment]` cannot set `XDG_CURRENT_DESKTOP`, `XDG_SESSION_DESKTOP` or
  `XDG_SESSION_TYPE`.** umbriel owns them and refuses overrides (upstream
  `docs/user/configuration.md` § Environment). niri's `environment` block set
  all three; porting them is not merely redundant, it is rejected. umbriel
  publishes `XDG_CURRENT_DESKTOP=umbriel` itself (lower case: `setenv()` in
  `src/server/server.cpp`; `DesktopNames=Umbriel` in `umbriel.desktop` is not
  what reaches the session), which is what selects `umbriel-portals.conf`
  (xdg-desktop-portal lower-cases desktop names before the lookup, so the
  `Umbriel` used in `umbriel-portal-smoke` selects the same file): krytis's `/etc/xdg` copy (`default=umbriel;gnome;gtk4;`, #1029, #1889)
  ahead of `xdg-desktop-portal-umbriel`'s own (`default=umbriel;gtk`). The other ten
  variables port unchanged.
- **`general.autostart` entries are command *lines*, not argv.** Verified in a
  headless run of the former bazaar-daemon autostart (removed in #1909):
  `spawned 'flatpak run --command=bazaar-daemon io.github.kolunmi.Bazaar
  --no-window'`. The niri equivalent was a
  `spawn-at-startup` with separate argv tokens.
- **`[keybinds]` merges by key, so upstream's binds survive.** The port can
  override a key but cannot *remove* one: there is no unbind syntax, and an
  invalid action only logs `ignoring keybind` (verified against umbriel's
  `src/config/fields_keybinds.cpp` and `config_merge.cpp` at the pinned ref).
  To switch an upstream bind off, re-point it at a no-op (`spawn true`). Every
  upstream bind krytis has no niri counterpart for is still live — `Mod+T`,
  `Mod+P`, `Mod+F1`, `Mod+Shift+1..9`, `Mod+Alt+Left`/`Right` (previous/next tab),
  and the scratchpad move/restore pair.
  They are enumerated in `files/umbriel/binds.toml`'s header so the divergence
  is auditable.
- **Seven upstream binds are overridden.** Five mean something different under
  niri: `Mod+Space` (scratchpad → launcher), `Mod+Escape` (quit →
  shortcuts-inhibit), `Mod+F` (fullscreen → maximize), `Mod+Shift+<dir>` (move
  → focus output), and `Mod+Wheel<Up|Down>` (window focus → workspace).
  `Mod+Tab` (scratchpad-focus-next → `noctalia msg window-switcher`) has no
  niri counterpart; it was taken for the window switcher. Together these leave
  `scratchpad-toggle` and `scratchpad-focus-next` with no key; move-to and
  restore-from scratchpad remain. The seventh, bare `Mod` (launcher, fired on
  release when nothing else was pressed), has no niri counterpart and is
  re-pointed at a no-op, so `Mod+Space` is the only launcher key.
- **Upstream's packaged config enables a hot corner.** niri has
  `gestures { hot-corners { off } }`; umbriel's default config turns top-left
  into overview-open after 500 ms. `input.toml` disables it explicitly — dropping
  that stanza silently adds a gesture niri users never had.
- **Rule lists collect, scalars replace.** `[[window_rule]]` in `rules.toml`
  *adds* to upstream's set, so a rule repeating upstream's match adjusts it
  rather than replacing it (used for the steam toast inset). Anything niri did
  that upstream already ships — blur-all, Picture-in-Picture floating, the
  `noctalia-*` layer blur — is deliberately not restated.
- **`wezterm` and `kitty` window rules are not ported.** Neither binary is in
  the image; confirmed with
  `podman run --rm --entrypoint sh localhost/krytis:latest -c 'command -v kitty'`.

#### Capability gaps — no umbriel equivalent exists

These are the niri capabilities krytis gave up when niri was removed (#1567);
the owner accepted them (§ Umbriel is the default session (#1566), last
paragraph). Keys are left **unbound** rather than pointed at the nearest
similar action: a familiar key that behaves differently is worse than one that
does nothing. Close a row when umbriel grows the capability.

| niri | gap |
|---|---|
| `center-visible-columns` (`Mod+Ctrl+C`) | only `column-center`, which is niri's `center-column` (`Mod+C`) |
| `reset-window-height` (`Mod+Ctrl+R`) | secondary extent can cycle and modify, not reset |
| `screenshot-window` (`Alt+Print`) | no window capture at keybind level: umbriel has no screenshot action, and `noctalia msg` offers only `screenshot-region`, `screenshot-fullscreen [pick\|all]` and `screenshot-annotate` |
| `urgent-color` on focus-ring / border | `[colors.border]` has no urgency colour; the schema's only one is `colors.tab_bar.urgent` |
| `recent-windows` | subsystem does not exist |
| `place-within-backdrop` on `^noctalia-backdrop` | `[[layer_rule]]` matches on `namespace`, `layer` and `at_startup` and sets four blur keys, nothing positional; `colors.backdrop` is a colour, not placement |
| `draw-border-with-background false` | no equivalent |
| `animations { slowdown 2.0 }` | no global multiplier. The top-level `animation.duration_ms` (250) is only the fallback for events on non-spring curves. A spring sets its own duration and ignores `duration_ms`, and `[animation.border]` / `[animation.windows_opacity]` default to `spring:1,900` (upstream `docs/user/animation.md`). Slowing everything means re-tuning the twelve per-event tables one by one |
| `clip-to-geometry true` | not exposed independently of `corner_radius` |

`Mod+Ctrl+F` is niri's `expand-column-to-available-width`, also absent — but
upstream already binds that key to `window-toggle-maximize` and a table merge
cannot remove a bind, so it is left as upstream set it.

**Tabbed columns are no longer a gap.** Upstream `ec677ac8` (2026-10-02) added tab groups,
and its packaged config binds `Mod+W` to `column-toggle-tabbed`, which krytis inherits as
niri's `toggle-column-tabbed-display`. In a column with no groups it tabs the whole column,
as niri does (upstream `docs/user/layout.md` § Tab groups). The packaged config also binds
`Mod+Alt+Left`/`Right` to the previous/next tab. Those keys have no niri counterpart and don't
clash with krytis's `Mod+Alt+L`. niri's `tab-indicator` colours are deliberately **not** ported
(decided 2026-11-02). umbriel styles the bar through the eight `colors.tab_bar.*` keys, and
the plan is to let noctalia's Umbriel template supply them, as it does every other live colour.
As of noctalia v5.3.0 the template doesn't set `[colors.tab_bar]`, so the bar uses upstream's
default palette. Revisit only if that becomes a problem.

#### noctalia's Umbriel template: a schema mismatch, fixed by the v5.2.0 bump

noctalia **v5.1.0**'s `umbriel.toml` template emitted
`colors.border.scratchpad_focused` and `colors.border.scratchpad_unfocused`,
which umbriel accepts nowhere — its schema has only
`colors.border.{focused,outer,unfocused}`. Any account enabling the template
got a config `umbriel config validate` rejected.

**v5.2.0 fixes it**, by moving those two colours to a construct that does
exist (`window_rule[].border_color_focused` / `_unfocused` are both real
schema paths):

```toml
[[window_rule]]
match.is_scratchpad = true
border_color_focused   = "#…FF"
border_color_unfocused = "#…FF"
```

So nothing needs to be carried on the fork and nothing needs raising upstream.
Re-checked 2026-10-11 against the current pin, `v5.2.1-3-g1047f8fd…` on
`kitten-lily/noctalia` `feat/system-prompter`: `assets/templates/umbriel/umbriel.toml`
and `apply.sh` are unchanged in these respects, and in `localhost/krytis:latest`
(noctalia v5.2.1, umbriel `e4b67608c45c`) `umbriel config validate` accepts the
`[[window_rule]]` shape and still rejects `colors.border.scratchpad_focused` with
`unknown key`.

**The same release also rewrote `apply.sh`, and that matters more than the
fix.** v5.2.0 switches the generated entry from `[include]` to
`[include.optional]` and adds a `build_required()` pass that migrates
`noctalia.toml` out of the required section while preserving user-owned
includes. Re-running the A/B against v5.2.0's own script:

| | `/etc/xdg` reached? | `umbriel config validate` |
|---|---|---|
| no seed | **no** — `[include.optional] files = ["noctalia.toml"]` | **OK** |
| seeded | yes — `[include]` `/etc/xdg/…` + `[include.optional]` `noctalia.toml` | OK |

Note the top-right cell. Under v5.1.0 an unseeded account produced an
*invalid* config, because the scratchpad keys tripped the validator — the
breakage was at least loud. Under v5.2.0 it validates cleanly while silently
discarding every krytis default. **Fixing the schema bug removed the only
accidental signal that the seed was missing**, which makes
`config/umbriel-skel.bst` the sole thing standing between a user and a
silently-default session. A gate that only checks validity would not catch it;
`umbriel-config-validate` asserts the seed's *presence* for exactly this reason.
(v5.4.0 then removed the stub altogether: an unseeded account now keeps the
system config and loses only the palette, with a failed-hook warning. See
the "load-bearing half" paragraph above. The presence check still matters, because the
seed is the only way the palette reaches the session.)

**Check the version against the image, not against a log line you read
earlier.** This entry first said v5.0.1, taken from an `[app] noctalia vX`
banner in a throwaway test image two rebuilds old. `podman run --rm
--entrypoint noctalia localhost/krytis:latest --version` is the cheap answer,
and `elements/desktop/noctalia.bst`'s `ref:` is the authoritative one.


**Umbriel's routing is krytis's, not upstream's** — `xdg-desktop-portal-umbriel` ships its
own valid `umbriel-portals.conf` (`default=umbriel;gtk`) via its own `meson.build`, but
krytis's `/etc/xdg/xdg-desktop-portal/umbriel-portals.conf` (`default=umbriel;gnome;gtk;`
plus pins, #1029) shadows it for every interface those backends implement. See
§ xdg-desktop-portal routing.

**Tracking**: `noctalia-dev/umbriel` and `noctalia-dev/xdg-desktop-portal-umbriel`
tag releases `v*` separately (both first released v1.0.0 on 2026-12-08), and both
elements track `v*` with the pre-release excludes (#1980; `refs/heads/main` before that).
Because the two release on their own schedules, a portal feature that needs a new umbriel
protocol lands only once both have released it.

## Umbriel is the default session (#1566)

"Default" means three things, decided by the owner on 2026-11-09 and each with its
own mechanism. niri stayed in the image and in the greeter's picker as the rollback
until #1567 removed it (§ niri was removed (#1567) below).

- **The greeter preselects Umbriel, it doesn't pin it.** A saved session choice always
  wins. noctalia-greeter v1.7.0 resolves the initial session as `--session`, then
  `[session] default` in `greeter.toml`, then `[session] last` in `sync.toml`
  (`resolveInitialSessionName()` in `src/greeter/greeter_preferences.cpp`). The first
  two override a saved choice, so krytis uses neither. Instead,
  `config/greeter-config-seed.bst` seeds `/var/lib/noctalia-greeter/sync.toml` with
  `[session] last = "Umbriel"`. With nothing saved at all, the greeter would take
  the first session sorted by lower-cased name, which was niri until #1567. The name is matched
  ignoring case against each session's `Name=` and then its desktop id
  (`findSessionIndex()`).
- **The seed must not run over a choice the greeter hasn't migrated yet.** v1.7.0
  moved the last session out of `greeter.toml` into `sync.toml`, and it migrates
  from two legacy places, `state.toml` (the old name of `sync.toml`) and a
  `[session] last` key in `greeter.toml`. But it migrates only when `sync.toml`
  does not exist (`migrateLegacyRuntimeKeysToSync()`). A seed written next to either
  legacy file would therefore make the greeter skip the migration and replace a
  saved niri with Umbriel. `greeter-config-seed.sh` seeds `sync.toml` only when none
  of the three holds a session. `mise run greeter-config-seed-test` covers the seven
  starting states.
- **The live ISO autologins into Umbriel.** `[initial_session] command =
  "start-umbriel"`, the same launcher upstream's `umbriel.desktop` names.

What had to change around it:

- **No image-wide `XDG_CURRENT_DESKTOP` or `XDG_SESSION_DESKTOP`.**
  `config/greetd-config.bst` used to set `niri` in both `/etc/environment` and
  `environment.d/90-krytis-session.conf`. That reached Umbriel sessions: pam_env
  puts `/etc/environment` into the login environment, `start-umbriel` imports the
  whole login environment into the user manager before `umbriel.service` starts,
  and environment.d seeds the manager when it starts. The compositor sets its
  own: Umbriel `setenv()`s `umbriel` and imports it.
- **Umbriel needs `WLR_RENDERER_ALLOW_SOFTWARE=1` on machines without a GPU driver.**
  Found on the live ISO in a VM (2026-11-10). In a VM with no virgl, wlroots finds
  only llvmpipe and refuses it: `[render/egl.c:325] Software rendering detected, please use
  the WLR_RENDERER_ALLOW_SOFTWARE environment variable to proceed`, then umbriel logs
  `failed to create fx_renderer`, `umbriel.service` exits 1, and greetd shows the greeter
  instead of the live session. niri (smithay) has no such check, so it ran on llvmpipe
  silently. The variable is in `environment.d/90-krytis-session.conf`, which feeds the user
  manager that `umbriel.service` runs under. It only lets wlroots accept a software
  renderer, it never picks one, so real GPUs are unaffected. With it set, the same VM
  reached an Umbriel session with noctalia and `xdg-desktop-portal-umbriel` running.
  `compositor-smoke --shipped-config` passed on the same head, so it is no guard for this;
  `live-iso-install-test` is.
- **The noctalia skel themes Umbriel, not niri.** `files/noctalia-skel/settings.toml`
  lists the `umbriel` template instead of `niri`. `config/umbriel-skel.bst` already
  seeds the tier-1 config that template needs (#982).
- **`scripts/krytis-diag`** collects `umbriel.service` and `umbriel-session.target`.

The owner accepted the remaining Umbriel gaps against niri: no Background or
Wallpaper portal (#1055), and the keybind gaps in § Capability gaps — no umbriel
equivalent exists.

## niri was removed (#1567)

niri, its config (`/etc/niri`, the `/etc/skel/.config/niri` seed), xwayland-satellite
and the libdisplay-info 0.3.0 hold left the image together, after a release of Umbriel
as the default. What an agent may still meet:

- **Existing accounts keep `~/.config/niri/`.** Nothing reads it any more; it is
  harmless and the image doesn't delete it.
- **Accounts created before #1566 (2026-11-10) get no noctalia colours in Umbriel.**
  Their `~/.config/noctalia/settings.toml` still has the old skel's
  `builtin_ids = [ "gtk3", "gtk4", "niri" ]`, and they have no
  `~/.config/umbriel/config.toml`. Nothing fails: in noctalia v5.6.0 the `niri`
  template's `apply.sh` just keeps appending its include to the dead
  `~/.config/niri/config.kdl`. The image doesn't migrate these accounts (owner
  decision on #1809, 2026-11-30). Fix one by hand, as that user, in this order:

  ```sh
  # 1. Seed the tier-1 config first; never overwrite one that exists.
  [ -e ~/.config/umbriel/config.toml ] || install -Dm644 /etc/skel/.config/umbriel/config.toml ~/.config/umbriel/config.toml
  # 2. Then swap the template. noctalia hot-reloads settings.toml.
  sed -i '/builtin_ids/s/"niri"/"umbriel"/' ~/.config/noctalia/settings.toml
  ```

  The order matters. v5.6.0's `umbriel/apply.sh` exits 1 with a warning when
  `config.toml` is missing, so swapping first logs a failed hook on every theme apply
  until the file exists.
- **A greeter whose saved session is `niri` still lands in Umbriel.**
  noctalia-greeter v1.7.1's `loadPreferences()` (`src/greeter/greeter_surface.cpp`)
  looks the saved name up with `findSessionIndex()`; with no match it keeps its
  initial index, 0, and Umbriel is the only session left. Nothing rewrites the stale
  `sync.toml` key until the user logs in once and the greeter saves the new choice.
- **libdisplay-info is fdsdk's 0.4.0 again.** niri's vendored `libdisplay-info-sys`
  capped it below 0.4.0 (#305), so krytis carried `overrides/libdisplay-info.bst`
  at 0.3.0. wlroots was the only other consumer and builds against 0.4.0.
- **Portal routing has one desktop.** `files/xdg-desktop-portal/` ships only
  `umbriel-portals.conf`, and `portal-routing-check` only probes
  `XDG_CURRENT_DESKTOP=Umbriel`.
- **`noctalia.service` keeps its `ExecCondition`** as a harmless guard; the
  pre-#1253 `startup.kdl` spawn it was written for is gone
  (`elements/config/noctalia-service.bst` header).

## noctalia-greeter source and config

`desktop/noctalia-greeter.bst` uses `kind: git_repo` with `track: v*` against upstream
`noctalia-dev/noctalia-greeter` (releases tagged `v*`; the element's own `ref:` is the
authoritative statement of which tag is pinned). This replaced an
earlier `kind: tar` pin against a `kitten-lily/noctalia-greeter` fork commit. The switch
was made once upstream started tagging releases — `git_repo` + `track:` lets `bst source
track` follow tags automatically (option A in the update-path gate), so no mise update task
or `track-mise` CI job is needed. A matrix entry in the `track` job in
`track-bst-sources.yml` is all that's required.

**Greeter changes are carried as krytis patches, not on a fork.** The
`kitten-lily/noctalia-greeter` fork no longer exists (`git fetch` returns "repository not found",
checked 2026-11-20), so a greeter change goes in `patches/noctalia-greeter/` as a `kind: patch`
source after the `git_repo` source, with its `carried-patches.md` row. Develop it in a throwaway
clone checked out at the pinned `ref:`, and `git apply --check` it against the newest upstream
tag before opening the PR, because the next `auto/track-noctalia-greeter` bump has to apply it.
The first one is `hide-single-session-selector.patch` (#1588).

For the single-session password panel (#2033), `panelPadding` already covers both edges.
`headerTopPadding` adds space above the avatar in both `headerBlockHeight` and `headerY`.
Keep it zero when the session row is hidden. Measure with an AccountsService profile
picture and no status message. The fallback glyph has whitespace inside its 64 px box,
and a missing greetd socket adds an error row below the password entry.
At scale 1, compare the [original 24 and 16 px gaps](images/greeter-before.png)
with the [matching 16 px gaps](images/greeter-after.png).

## noctalia (shell) build dependencies

`desktop/noctalia.bst` also uses `git_repo` with `track: v*` against upstream
`noctalia-dev/noctalia`, plus krytis patches (`docs/design/carried-patches.md`). So
upstream releases arrive as ordinary `auto/track-noctalia` PRs. From 2026-08 to 2026-11 it
was instead pinned to the `kitten-lily/noctalia` fork's `feat/system-prompter` branch, for
the native `org.gnome.keyring.SystemPrompter` oo7 needs. Upstream declined that
(noctalia-dev/noctalia#4951), and #1502 replaced it with the standalone
`desktop/krytis-prompter.bst` (`docs/design/secrets-service.md` § *A standalone prompter:
krytis-prompter*). The two paragraphs below are what that fork pin taught; they apply to
any future fork pin.

**Branch tracking cannot see release tags, so a fork pin freezes the release stream too.**
`bst source track` follows the branch head, so an upstream release produces no auto-track
PR at all — between 2026-09-08 and 2026-09-25 upstream shipped v5.1.0 and nothing in the
repo could say the image was a release behind. Advancing it is manual and has three steps
that all matter: rebase `feat/system-prompter` onto the new tag, **push that tag to the
fork**, then re-pin.

**Skipping the tag push is fatal, not cosmetic — this section used to claim the
opposite.** BuildStream's `git_repo` plugin resolves the tag component of a
`git describe` ref against the *fork* remote, so a ref naming a tag the fork
lacks aborts the fetch outright (observed on the v5.2.0 bump, #982):

```
FAILURE desktop/noctalia.bst: ref refs/tags/v5.2.0 not found in remote
        https://github.com/kitten-lily/noctalia.git
```

Tags do not propagate to a fork on push, and `gh repo sync` does not carry them
either — the fork had `v5.0.1` and `v5.1.0` but not `v5.2.0`. Fix with
`git push origin refs/tags/<tag>` before re-pinning.

The older "silent, not fatal" claim described a different path: it is true only
when the ref is generated by `git describe` inside a clone that has *no*
upstream tags, where describe falls back to the newest tag the fork knows and
the ref lands as `v5.0.1-56-g<sha>` instead of `v5.1.0-2-g<sha>` — same commit,
but the ref no longer states which release the image is on. Any clone that has
run `git fetch upstream --tags` (which a rebase onto a new tag requires)
produces the correct-looking ref and the hard failure instead.

The v5.0.0-beta2 re-pin
(99 commits past the old `main` pin) changed the upstream dependency surface —
upstream un-vendored `md4c`/`tomlplusplus` from `third_party/` and added
`nlohmann_json` and stb header requirements. The v5.0.0-beta.4 re-pin (#352)
added two more required deps (`src/security/secret_store.cpp`,
`encrypted_file_store.cpp`, `calendar_credential_store.cpp` — new
credential/secret encryption features): `libsecret-1` (already shipped by
freedesktop-sdk) and `libsodium` (not shipped by either junction — added as a
new krytis-owned element, `desktop/libsodium.bst`, autotools, same
not-in-fdsdk/gnome-build-meta pattern as `md4c.bst`/`stb.bst`). See `bst.md`
§ "tar → git_repo switch" for how to diff the dependency surface before
re-pinning.

**meson aborts configure at the first missing `dependency()` call, not all of
them at once.** A version bump that adds N new deps takes N build-fix-rebuild
cycles to fully surface, not one — each fix only reveals the *next* missing
dependency (e.g. #352 hit `libsecret-1` first, and only after adding that did
`libsodium` show up as the next failure). Don't stop at the first fix and
assume the build is green; rebuild after each addition until it actually
succeeds end-to-end.

Mapping:

| Upstream requirement | Provided by | Dep kind | Why |
|---|---|---|---|
| `dependency('md4c')` | `desktop/md4c.bst` (cmake, `track: release-*`) | `depends` | shared lib, linked at runtime |
| `dependency('nlohmann_json')` | `freedesktop-sdk.bst:components/nlohmann-json.bst` | `build-depends` | genuinely header-only — no `.so` in the artifact |
| `dependency('tomlplusplus')` | `freedesktop-sdk.bst:components/tomlplusplus.bst` | `depends` | **not** header-only — fdsdk builds it as `libtomlplusplus.so.3` (`TOML_SHARED_LIB=1` in noctalia's own meson flags) |
| `has_header('stb/…')` | `desktop/stb.bst` (manual, headers → `/usr/include/stb/`) | `build-depends` | genuinely header-only — no `.so` in the artifact |
| `dependency('libwebp')` | already in closure (present since old pin) | — | — |
| `dependency('libsecret-1', version: '>=0.20')` | `freedesktop-sdk.bst:components/libsecret.bst` | `depends` | shared lib (`libsecret-1.so`), linked at runtime |
| `dependency('libsodium', version: '>=1.0.18')` | `desktop/libsodium.bst` (autotools, `kind: tar` release asset, `mise run libsodium-update`) | `depends` | shared lib (`libsodium.so.26`); not shipped by either junction, no build-system deps of its own |
| ~~`dependency('gcr-4')`~~ | ~~`gnome-build-meta.bst:sdk/gcr.bst`~~ | — | Fork-pin only (the native SystemPrompter's `GcrSecretExchange`); upstream `meson.build` has no gcr, so #1502 Phase 3 dropped it here. gcr-4 stays in the image through `desktop/krytis-prompter.bst`. **`sdk/gcr.bst` is gcr-4; `sdk/gcr-3.bst` is the legacy prompter binary and is a different thing entirely**, see `docs/skills/pam.md` |

**This mapping is part of the change, not a follow-up — including when the new
`dependency()` comes from a fork pin rather than an upstream release.** Bumping
`elements/desktop/noctalia.bst` to a branch that added `dependency('gcr-4')` to noctalia's own
`meson.build` fails at configure with `ERROR: Dependency "gcr-4" not found, tried pkgconfig`
until the element gains the matching BST dep. The source pin and the dependency list are one
edit; a fork pin does not get a pass just because the dependency is not upstream yet.

**Don't assume "meson `dependency()` on a library with an upstream header-only
design" means `build-depends`-only.** toml++ *is* header-only upstream, but fdsdk's
`components/tomlplusplus.bst` chooses to build and ship it as a shared library
anyway (likely to avoid duplicating the parser across every consumer that links
it) — check the *provider's* artifact contents, not the upstream project's usual
distribution model:

```shell
bst artifact list-contents freedesktop-sdk.bst:components/<name>.bst | grep '\.so'
```

A `build-depends`-only misclassification builds and links fine — the `.so` is
present in the sandbox at compile time — and only fails at runtime
(`error while loading shared libraries: lib<name>.so.N`) once the composed image
is assembled, because BuildStream never pulls `build-depends` into the final
image's runtime closure. **Checking an isolated element's own artifact (`bst
artifact checkout <element>`) will not catch this** — it only contains that
element's own installed files, not its `depends` closure, so `ldd` against it
reports every runtime dep as "not found" regardless of whether the graph is
correct. Verify against the actually composed rootfs instead:
`bst artifact checkout oci/krytis/filesystem.bst`, then `ldd` the binary there.

`desktop/stb.bst` notes: it has two sources, `nothings/stb` and (since stb moved
`stb_image_resize2.h` out on 2026-10-19) `nothings/stb_image_resize`, both installed
flat into `/usr/include/stb/`. Neither has **release tags**, so both use branch tracking
(`refs/heads/master` and `refs/heads/main`; the git-describe ref-format falls back
to a plain SHA when no tag is reachable). Manual-kind elements built on
`runtime-minimal` must set `strip-binaries: ""` — the default strip-commands call
`freedesktop-sdk-stripper`, which runtime-minimal doesn't ship (exit 127 at the
"Running commands" stage *after* install-commands succeed; same pattern as
`desktop/falcond.bst`).

### noctalia unit tests fail to link on debug buildtype (`-Dtests=disabled`)

noctalia's `meson_options.txt` defines `tests: feature, value: auto` ("on for
unsanitized debug builds"), and freedesktop-sdk's meson buildtype defaults to
`debug`, so `bst build desktop/noctalia.bst` builds noctalia's unit test
binaries even though we never run or ship them. As of `v5.0.0-beta.3`, one of
those targets — `input_password_mode_test` — fails at link time:

```
undefined reference to `noctalia::theme::expandFixedPalettes(...)'
undefined reference to `noctalia::theme::applyTerminalPalette(...)'
undefined reference to `relativeLuminance(Color const&)'
```

This is an upstream `meson.build` bug: the test's `sources:` list omits
`src/theme/fixed_palette.cpp`, `src/theme/contrast.cpp`, and
`src/render/core/color.cpp`, which is where those symbols are actually
defined (confirmed via `grep -rn` across the checked-out source — don't
patch noctalia's own `meson.build` sources list to fix this, since upstream
moves fast pre-1.0 and the fix would need re-verifying on every re-pin).
Instead, pass `-Dtests=disabled` in `noctalia.bst`'s `meson-local` — we don't
consume the test binaries, so disabling the whole feature is strictly safer
than chasing individual broken targets across releases.

### noctalia has a generic Hooks system — check it before patching for an event reaction

Before assuming a "react to X and run a shell command" feature needs a noctalia source patch,
check `src/hooks/` and `HookKind` in `src/config/config_types.h` first. Noctalia already ships
a generic hook mechanism: `HookKind` enumerates ~20 lifecycle/state events (started, wallpaper
changed, session locked/unlocked, wifi/bluetooth enabled/disabled, `BatteryCharging`/
`BatteryDischarging`/`BatteryPlugged`/`BatteryPercentageChanged`, `PowerProfileChanged`, ...);
each is a user-configurable shell command run via `/bin/sh -lc "<command>"`
(`src/core/process/process.cpp`), settable per-hook from **Settings -> Hooks** in the GUI
(`SettingsSection::Hooks`, empty/no-op by default) or by hand in `[hooks]` in `config.toml`
(documented, commented out, in `example.toml`). `HookManager::fire()` is called from
`Application::onUpowerStateChangedForHooks()` and similar event sites in `src/app/
application_events.cpp`.

This turned a planned noctalia fork-and-patch (#261, battery-triggered power profile switch —
new C++ controller class, settings toggle, meson tests, indefinite patch-maintenance burden)
into a krytis-side shell script plus one `kind: manual` element shipping it — zero noctalia
source changes. Discovered only after actually forking and reading `src/hooks/` and
`src/config/config_types.h` locally; the earlier investigation phase (external GitHub reads of
`upower_service.cpp`/`power_profiles_service.cpp` only) missed it entirely. **Read `src/hooks/`
before scoping any noctalia patch for an event-reaction feature** — it may already exist as a
one-line hook command instead.

**Naming trap:** `BatteryHookState::update()` (`src/hooks/battery_hook_state.cpp`) maps UPower's
`BatteryState` to hooks non-obviously: `Charging` -> `HookKind::BatteryCharging`, but `FullyCharged`
/`PendingCharge` -> `HookKind::BatteryPlugged` — **not** `Charging`/`Discharging` ->
`BatteryPlugged`/`BatteryUnplugged` as the names might suggest. `battery_plugged` only fires once
the battery reaches full charge while on AC (which can be hours after the actual plug event, or
never on hardware that idles below 100%). For "AC was just reconnected," hook `battery_charging`,
not `battery_plugged`. See `docs/design/power-profile-auto-switch.md` for the full writeup and
the one edge case this leaves uncovered (reconnecting AC while already at exactly 100%).

### Hiding the brand logo

The greeter renders a Noctalia brand logo above the login form. Upstream `v1.0.0` added
an `appearance.hide_logo` option to `greeter.toml` (commit `f9b8778c`) that skips both
the texture load in `GreeterSurface::initialize()` and the layout allocation — strictly
better than the old `no-brand-logo.patch` it replaced.

The greeter reads its config from `/var/lib/noctalia-greeter/greeter.toml`
(`packageConfPath()` → `syncedDataDirectory() / "greeter.toml"`). Since v1.7.0 that file
is declarative: the greeter never writes it, and keeps its own state (last session,
scheme, output layout) in `sync.toml` next to it. Before v1.7.0 `greeter.toml` held that
state too, and the greeter still migrates it out on first run (§ Umbriel is the default
session (#1566)). With no `greeter.toml` at all the greeter uses built-in defaults
(`hideLogo = false`), so the logo shows — an absent file does not hide it.

Seeding is done by `config/greeter-config-seed.bst` (closes #296): read-only templates at
`/usr/share/noctalia-greeter/greeter.toml` (`hide_logo = true`) and, since #1566,
`/usr/share/noctalia-greeter/sync.toml` (`[session] last = "Umbriel"`), plus a oneshot
`greeter-config-seed.service` that runs while either target is missing
(`ConditionPathExists=|!…/greeter.toml` and `|!…/sync.toml`, an OR). The script
`install -D -o greeter -g greeter`s each missing file into place and never overwrites one;
`sync.toml` additionally waits for the legacy-state check described in § Umbriel is the
default session (#1566). The unit orders `After=systemd-tmpfiles-setup.service systemd-sysusers.service`
(the `greeter` user comes from `greetd-config.bst`'s sysusers.d; the tmpfiles `d` line for
`/var/lib/noctalia-greeter` comes from upstream noctalia-greeter itself since v1.1.0) and
`Before=greetd.service` so the seed lands before the greeter's first read. Pattern notes:

- `/var` is writable runtime state in the bootc composefs layout; bootc flags non-dir
  files baked into the OCI layer's `/var`, so the file cannot be shipped there directly.
- `tmpfiles.d` is not a fit: `w` won't create the file on first boot and `f` truncates
  on **every** boot, clobbering the user's saved greeter preferences.
- A ConditionPathExists-gated oneshot, the pattern `config/flatpak-preinstall.bst` used
  until #1319 replaced its single marker with a per-app record.
- Changing the shipped default later requires a new migration: existing deployments
  already have the file, so the gate skips them by design.

### Carrying a local patch (if needed again)

If a local fix is needed before it lands upstream, add a `kind: patch` source after the
`git_repo` source, same pattern as `overrides/btrfs-progs.bst`:

```yaml
- kind: patch
  path: patches/noctalia-greeter/<name>.patch
```

- Generate the patch with standard `git diff` (`a/`/`b/` prefixes) — BST's patch source defaults
  to `strip-level: 1`, matching git's default. A `--no-prefix` diff needs `-p0` and will fail.
- Verify before committing: check out the pinned ref, `patch -p1 --dry-run <
  patches/noctalia-greeter/<name>.patch` from the repo root. Confirms both hunk context and
  strip level before `bst build` ever sees it.
- **Add or update a row in [`docs/design/carried-patches.md`](../design/carried-patches.md)
  in the same PR**. That file is the single list of every patch krytis carries against a
  non-krytis-owned source (own fix or upstream backport alike). Removing a patch (once
  upstream absorbs it, as happened with `0001-show-pam-info-cue.patch`) means deleting
  its row too. `mise run patch-inventory-check` fails the PR if either side is missing.
  The same applies to a fork pin, such as switching `url:` to a `kitten-lily/*` fork.

### Contributing back to `noctalia-dev`: no AI policy exists, but the PR template is bot-enforced

Relevant because krytis carries fork patches it may want to upstream (the inventory is
`docs/design/carried-patches.md`), and because krytis's own commits carry `Assisted-by:`
trailers per `AGENTS.md`.

**There is no AI/LLM contribution policy anywhere in `noctalia-dev`, checked 2026-09-29.**
Every path named in this subsection belongs to an upstream `noctalia-dev/*` tree, not to
krytis. Zero matches for `AI|LLM|GPT|Claude|Copilot|ChatGPT|Codex|generative|AI-generated|
AI-assisted|machine-generated|slop` across each repo's `CONTRIBUTING.md`, `README.md`,
`ARCHITECTURE.md`, `BUILDING.md`, `CREDITS.md`, `SCOPE.md`, its pull-request template, all
three issue templates, and its PR-enforcement script — in each of `noctalia`, `umbriel` and
`noctalia-greeter`, plus the `noctalia-dev/.github` org profile README. Re-run before relying
on this; it is an absence claim, and absences are exactly what rots:

```bash
for r in noctalia umbriel noctalia-greeter; do
  for f in CONTRIBUTING.md README.md SCOPE.md .github/PULL_REQUEST_TEMPLATE.md; do
    curl -sfL "https://raw.githubusercontent.com/noctalia-dev/$r/main/$f"
  done
done | grep -niE '\b(AI|LLM|Copilot|generative|AI-generated|AI-assisted)\b'
```

All three repos are **MIT**, and none has a `CODE_OF_CONDUCT`, a DCO, or a `Signed-off-by`
requirement (`gh api repos/noctalia-dev/<r>/community/profile`). So nothing obliges disclosure
of AI assistance and nothing forbids it. Krytis's `Assisted-by:` trailer is therefore safe to
carry upstream, and dropping it would be the unusual choice, not keeping it.

**What upstream does enforce is structural, and a bot acts on it.** `noctalia-dev/noctalia`'s
PR-template enforcement workflow runs its checker script on open, edit,
reopen and ready-for-review; a PR missing required structure is **commented on and converted
back to Draft** (it is never closed). Required: the `## Summary`, `## Motivation`,
`## Type of Change`, `## Testing` and `## Checklist` headings, with the Checklist wording
kept verbatim from the template, exactly one change type checked, and every Checklist box
ticked before leaving Draft. `CONTRIBUTING.md` adds: one feature/fix/refactor per PR,
Conventional Commits, `just format` with clang-format v22+, user docs under `docs/user/`
updated in the *same commit* as the code, and new user-facing strings added only to
`assets/translations/en.json`.

Their testing rule is close enough to krytis's to reuse the same judgement: unit tests only
for observable deterministic contracts, explicitly **not** for trivial forwarding, getters,
or mock-modelled visual behavior; bug fixes reproduce first and add a regression test only
where it buys durable coverage.

**None of this authorises opening the PR.** `AGENTS.md`'s Upstream Gate still applies —
`noctalia-dev` is outside `starlit-os/` and `kitten-lily/`, so publishing there needs an
explicit instruction naming that action.

**What the first core PR needed beyond the fork commit** (noctalia-dev/noctalia#4951, the
SystemPrompter, 2026-10-20). The template bot passed it on the first try. The krytis pin
branch was not submittable as-is. (The PR was then closed unmerged on 2026-11-02: noctalia's
maintainers consider anything handling secrets out of the shell's scope, "the similar category
of default apps". Weigh that before proposing another secrets- or keyring-adjacent feature
there. The packaging lessons below still hold for any core PR.)

- **A new library dependency touches seven files, not two.** Besides `meson.build` and
  `BUILDING.md`: upstream's CI package list (`ci.yml`, or the PR's own CI fails to
  configure), `nix/package.nix`, the Guix `noctalia.scm`, and the Stack table in
  `CONTRIBUTING.md` and `CREDITS.md`. `git grep -l <an existing sibling dep>` outside `src/`
  finds them all. Check the package name in each distro (nixpkgs `gcr_4`; Guix's `gcr` is
  already 4.x, with `gcr-3` as the old one).
- **A user config key needs a Settings entry and `docs/user` in the same commit.** Mirror the
  sibling key: `settings_registry.cpp` `makeEntry(SettingsSection::…)`, labels under
  `settings.schema.<section>.<key>` in `en.json`, with keys kept sorted, and the
  `docs/user/configuration/*.mdx` example block plus a bullet. Then run
  `python3 tools/i18n-check.py`.
- **Comments must not narrate rationale or history.** The fork's header comment explaining
  why gcr 4 dropped the prompter had to go. That belongs in the commit message, and
  `CONTRIBUTING.md` wants that message short too.
- **CI parity runs locally in `archlinux:latest`.** Use the package list from `ci.yml` plus
  any new dependency, then `PATH=/usr/lib/llvm22/bin:$PATH just format-check`, `just build`,
  `just test debug --print-errorlogs` and `just lint`. It took about 26 minutes cold,
  most of it the whole-tree clang-tidy. Bind-mount the worktree. `build-debug/` is ignored.
- **Submit from a separate branch**, not the pin's `feat/system-prompter`. The pin is based
  on a release tag and keeps krytis-only history. The PR branch is one commit on upstream
  `main`, and force-pushing it during review cannot move what krytis builds.

## Lid close locks, and suspends on battery — noctalia holds the logind delay inhibit

*Source: #558; on-AC lock-only and the battery-only idle suspend from #1774. noctalia read locally at the pinned ref, `c366a35ff` (v5.0.0-beta.7); the
inhibit-release path re-read on the v5.2.1 fork pin for the resume-flash fix below, and on
v5.3.0 (2026-10-20) after upstream's own fix replaced it.*

**The locker authenticates through PAM service `login`, not `greetd`** — hardcoded in
noctalia's `src/shell/lockscreen/lock_screen.cpp`, reaching krytis's `system-auth` from
`elements/config/u2f-config.bst`. So a PAM decision taken for the greeter (e.g. #585's
`pam_u2f` disable) does not apply here. Since #999 the locker answers only the first password
prompt, so with an enrolled FIDO2 key plugged in it takes the PIN rather than the password. See
`docs/skills/pam.md` § The lock screen authenticates through `login`, not `greetd`.

What a lid close does depends on the power source (§ Lid policy per power source):

| Lid event | Policy | Result |
|---|---|---|
| On battery, undocked | `HandleLidSwitch=suspend` | lock, then suspend (chain below) |
| Unplug while shut, undocked | `krytis-lid-unplug-suspend.service` | suspend on battery |
| On AC, undocked | `HandleLidSwitchExternalPower=lock` | lock, keep running |
| Docked or a second display | `HandleLidSwitchDocked=ignore` | nothing |

**`lock` needs no inhibit.** logind's `lock` action sends `Session.Lock` to every session.
noctalia subscribes to that signal (below, "Other ways into the same lock") and locks. Nothing
sleeps, so the delay inhibit and the frame gate below never come into it. Before #1774 shipped
it, a local `HandleLidSwitchExternalPower=lock` override was checked on a running image with a
physical lid close on AC: logind saw the lid, the session reported locked, and the machine stayed
up.

**Do not add swayidle/hypridle/swaylock/a `sleep.target` lock unit to get lock-on-suspend.**
noctalia already implements it, using the same delay-inhibit pattern those tools use, and a
second locker would race it. The full chain on battery:

```
lid close
  -> logind HandleLidSwitch=suspend        (config/logind-lid.bst pins this)
       -> PrepareForSleep(true) on the system bus
            -> noctalia locks, holding Inhibit("sleep", …, "delay")
                 -> inhibit released once the session is locked AND every lock surface
                    has acknowledged a frame with no pre-lock desktop capture in it
                      -> suspend proceeds
```

Where each half lives:

| Half | Owner | Evidence |
|---|---|---|
| lid event -> suspend request | logind | `elements/config/logind-lid.bst` -> `/usr/lib/systemd/logind.conf.d/20-krytis-lid.conf` |
| suspend request -> locked screen | noctalia | `LogindService::acquireSleepDelayInhibit()` = `Inhibit("sleep", "noctalia", "Lock before sleep", "delay")` (`src/dbus/logind/logind_service.cpp`); the `setPrepareForSleepCallback` lambda in `Application::initSystemBusServices()` (`src/app/application_services.cpp`) calls `LockScreen::prepareForSleep()`, and the lock screen's ready-for-sleep hook calls `Application::releaseSleepDelayInhibitIfPending()` (v5.3.0) |

The inhibit is acquired in `LogindService::setLockBeforeSuspendEnabled()`, gated on
`shouldLockBeforeSuspend()`, i.e. `[lockscreen] enabled` **and** `lock_before_suspend`. Both
default to `true` (`LockscreenConfig` in `src/config/config_types.h`), and
`files/noctalia-skel/settings.toml` overrides neither.
**Setting `[lockscreen] enabled = false` therefore also disables lock-on-suspend**, not just the
manual lock: the handler releases the inhibit immediately and lets the machine suspend unlocked.

Other ways into the same lock:

- `loginctl lock-session` — noctalia subscribes to the logind Session `Lock`/`Unlock` signals
  (`LogindService::ensureSessionLockMonitor()` in `src/dbus/logind/logind_service.cpp`), so this locks the real session from any script
  or unit. It also reports lock state back with `setSessionLockedHint()`, so `loginctl show-session`
  stays truthful.
- `noctalia msg session lock-and-suspend` — IPC action; `lockThenSuspendDetached()` suspends from
  a `LockScreen::runAfterSessionLocked()` callback (`src/shell/session/session_action_runner.cpp`). IPC
  names use hyphens, config keys underscores (`lock_and_suspend`).
- `[idle.behavior.<name>]` with `action = "lock_and_suspend"`, or `action = "suspend"` plus
  `lock_before_suspend` (defaults `true`; `action="suspend"` + `lockBeforeSuspend` normalises to
  `lock_and_suspend` in `normalizeIdleBehaviorAction()`). Time-based, not lid-based. These fire
  on AC as well, which is why the skel uses a command rule instead (§ Idle suspends on battery
  only).

### The last frame before sleep is what resume shows

**Symptom (2026-10-08, laptop panel only, undocked):** close the lid and open it again, and
the *unlocked* desktop shows for under a second before the lock screen replaces it. It
arrived with the v5.2.0 pin. Lock transitions are new in that release (`LockscreenTransition`
is absent from v5.1.0's `src/config/config_types.h`), and v5.1.0 took a desktop capture only
for the opt-in `blurred_desktop` background.

**`locked` is not the same as safe to suspend.** On s2idle the outputs keep the last frame
they presented, and they show it again on resume until the client draws a new one. Before
v5.3.0, noctalia let suspend go ahead in two places, and both fired on a frame that was
a picture of the desktop:

- The lock entry transition (`[lockscreen] transition`, default: all six effects, 1500 ms)
  starts from a screencopy taken just before the lock. Its first lock-surface frame is that
  capture, unaltered (`LockSurface` phase `Cover`), and the animation only starts after
  `ext_session_lock_v1.locked`.
- Lock-before-suspend released logind's delay inhibit in the `locked` hook. Lock-and-suspend
  waited for the first frame callback (`allSurfacesReady()`). Either way, suspend began while
  the cover was still on screen.

The journal of one lid close shows how wide the gap is. niri logged `locking session` at
42.932 and `sleep.target` was reached at 43.034, about 100 ms into a 1500 ms animation.
**niri was not at fault.** At v26.04 it confirms `locked` only after submitting a locked frame
on every active output, and while locked it draws only the lock surface over solid colour
(`Niri::redraw` and the `is_locked()` branch of output rendering, both in `src/niri.rs`). The leak is the lock *client* drawing session
content in its own lock surface.

**v5.3.0 fixes it upstream** with c83fb9b9c, for noctalia#4829. noctalia#4617 reports this
exact lid-close symptom on niri, and both issues were closed as completed on 2026-10-16. krytis
carried its own fix on the fork pin from 2026-10-08 (`1047f8fd8`) and dropped it in the v5.3.0
rebase on 2026-10-20. The two use the same gate and differ in what happens first:

- Suspend waits for `LockSurface::readyForSleep()` on every surface. A `render()` override
  requests a frame callback for the first commit made in phase `Disabled`, `EnterEndpoint` or
  `Stable`, none of which draws the capture, and the callback confirms it. Lock-before-suspend
  (`LockScreen::prepareForSleep()`) and lock-and-suspend (`runAfterSessionLocked()`) both wait
  on it.
- Upstream lets the entry transition play to its end first (1500 ms by default). krytis's fix
  skipped it for sleep locks. Upstream skips it only when the compositor reports the outputs
  powered off (`CompositorPlatform::shouldSuppressLockTransition()`, 4e21d7d93).
- If no surface acknowledges, upstream proceeds after the transition's duration plus 3 s and
  logs `lock screen did not acknowledge its revealed frame before the sleep deadline`. logind's
  `InhibitDelayMaxSec` (5 s) still caps the lock-before-suspend path, so a transition longer
  than about 5 s lets logind suspend mid-animation.

The general rule applies to any locker whose first frames reproduce session content
(screenshot fade-ins, blurred-screenshot backgrounds): **gate suspend on a presented frame
that is safe to freeze, not on the lock protocol's confirmation.**

**To suspend without waiting for the animation** (and, before v5.3.0, the workaround for the
flash): `[lockscreen] transition = []` in `~/.local/state/noctalia/settings.toml`. With no
transition, no capture is taken and the first lock frame is the real lock screen, at the cost
of the lock and unlock animations. The key is
**singular**. `transitions = []` (the C++ field name, `LockscreenConfig::transitions`) logs
`lockscreen.transitions: unknown setting` to `~/.cache/noctalia/noctalia.log` and changes
nothing. `[lockscreen] monitors = [...]` does not help either: when none of the listed
connectors is present (e.g. undocked), `LockScreen::isInteractiveOutput()` falls back to
treating every output as interactive, so the built-in panel gets the full animated lock.

### A wake click must not press a lock-screen button

*Source: #1784, seen on adora on 2026-11-25 during #1781. noctalia read at v5.6.0.*

**What went wrong.** Suspend from the lock screen's Suspend button leaves the pointer resting
on that button. Waking the laptop with a trackpad click then delivered the click to the lock
surface as a press of Suspend, 8 ms after the resume, and the laptop went straight back to
sleep. Upstream guards only lock-screen shortcut *keys* (`tryActionShortcut()`, 1 s after a
wake mark). The session buttons' `onClick` called `invoke()` unguarded.

**Reusing the key guard for clicks is not enough.** That guard starts at `markOutputsWoke()`,
which `onSystemResumed()` calls from logind's `PrepareForSleep(false)` D-Bus callback
(`src/app/application_services.cpp`). The waking input arrives over Wayland. Nothing orders
the two event sources, so the input can be dispatched before the callback and pass the guard.
The callback's info line `system resumed; rechecking…` is logged *before*
`onSystemResumed()` marks the wake, so a log ordering shows when the callback started, not
when the guard armed. One observed ordering can't settle a race.

**What krytis carries** (`patches/noctalia/ignore-wake-click-on-session-buttons.patch`,
`docs/design/carried-patches.md`): one predicate, `LockScreen::inWakeGuard()`, gates buttons
and shortcuts. It is true in any of these cases:

- **Outputs off**, as before.
- **A resume is pending**: between the two `PrepareForSleep` edges, which
  `application_services.cpp` now reports unconditionally (locked or not). If no resume edge
  arrives, the flag expires after 30 s of `CLOCK_MONOTONIC`, which doesn't advance while
  suspended.
- **Within 1 s of a wake mark**, as before.
- **Suspended time grew since the last wake mark.** This catches a sleep edge that was never
  dispatched before the freeze, e.g. with no delay inhibitor held.

**How the clocks are sampled.** `CLOCK_BOOTTIME − CLOCK_MONOTONIC` is the time spent suspended.
Read it as `mono1, boot, mono2`, and discard the sample on a clock error or when
`mono2 − mono1` exceeds 5 ms. A single `mono, boot` pair inflates the result by however long
the thread was preempted between the reads, and that can look like a suspend and swallow a
deliberate click. The detection floor is 100 ms, which is 40 times the worst valid sampling
error. Each lock takes a fresh baseline, so a suspend while unlocked never counts later.

**A discarded baseline sample must clear the baseline, not keep the old one.** The first
version kept the last valid baseline when the sample at a wake mark was discarded. Codacy's
review of #2006 caught the result: the old baseline predates the suspend that was just marked,
so the next deliberate button press or shortcut, however much later, looked like a missed
suspend and was ignored. The baseline sample (at lock and at every wake mark) now retries up
to three times. If every attempt is discarded, the baseline is cleared, which disarms suspend
detection, and the next valid sample at an input re-arms it. A disarmed fallback only loses
detection for that window. A stale one swallows a real click.

**A grown offset can't prove the input caused the wake.** It only shows that a suspend
happened since the baseline. The cost is bounded instead: every resume during a lock
re-baselines, so growth is visible only while the resume callback is still queued. Detection
then marks the wake itself, so it fires once per suspend, and at most one input plus the
following second is ignored. The decision is a pure function in `lockscreen_wake_guard.cpp`.
Its test, `tests/lockscreen_wake_guard_test.cpp`, injects the clocks (input before the
callback, a 200 ms preempted sample, a discarded resume sample followed by a deliberate input,
the lock-time retry, clock errors, the floor, the expiry). krytis builds with
`-Dtests=disabled`, so run that test by hand. It only needs `g++ -std=c++23 -I src -I .` on
the two files, not the whole meson tree. Build it with noctalia's own warning flags
(`_noctalia_cpp_args` in its `meson.build`, which include `-Wno-missing-field-initializers`).
Plain `-Wextra -Werror` fails on the designated initializers in the test.

**Testing it needs hardware.** QEMU has no s2idle or trackpad wake, so use adora with
`mise run noctalia-session-try --debug`. Ignored actions are logged at debug level, as
`ignoring lock-screen button "…"` or `ignoring lock-screen shortcut for "…"`.

### Trying a noctalia build in the running session

A VM can't test lid close, s2idle resume or a real panel, and `switch-local` costs a
reboot. `mise run noctalia-session-try [--debug]` checks out the `desktop/noctalia.bst`
artifact from the last build (`--deps none`, ~300 MB; the default `run` closure is ~3.5 GB)
to `/var/tmp/noctalia-session-try`, and points `noctalia.service` at it with a runtime
drop-in, `$XDG_RUNTIME_DIR/systemd/user/noctalia.service.d/90-session-try.conf`. Logout or
reboot removes the drop-in, because the runtime directory goes with the user manager. They do
**not** undo the settings, so always finish with `--revert`, even after a reboot.

**Restart noctalia only while the session is unlocked.** noctalia draws the lock screen, as the
`ext-session-lock-v1` client. If that client exits while the session is locked, the protocol
requires the compositor to keep the session locked, so that a crashing locker never unlocks
the machine. Nothing is left to draw the prompt or accept a password, so you can't unlock it
from that seat. On adora (2026-12-10, #2005), a `systemctl --user restart noctalia.service`
for a debug drop-in, issued over Rex while the screen was locked, left an unusable lock screen.
Only a reboot recovered it, and the reboot also dropped the runtime drop-in. The same applies
to `noctalia-session-try` and `--revert`, which both restart the service. Before restarting
remotely, wait for `LockedHint=no`. Put the check and the restart in one command, so that a lock
can only slip in during the moment between them:

```sh
id=$(loginctl show-user "$USER" -p Display --value)
[ "$(loginctl show-session "$id" -p LockedHint --value)" = no ] \
  && systemctl --user restart noctalia.service
```

While noctalia is down, nothing in the session can lock it: noctalia is what handles idle
timeouts and logind's `Lock` signal. That leaves only the moment before the restart, and
holding off every lock source for it would cost more than the reboot it prevents.

**A noctalia settings migration is one-way, and going back silently resets the shell.** A
newer noctalia migrates `~/.local/state/noctalia/settings.toml` on load and writes the new
`config_version` to disk. v5.3.0 wrote 15 over 14, and its only change for that version is
the dock monitor list. An older binary that finds a `config_version` above the newest it
knows rejects the whole file as `config.version.unsupported`
(`storedConfigVersion()` in `src/config/config_migrations.cpp`) and runs on defaults. At the
default log level nothing is logged. The only trace is a default setting where yours should
be, e.g. `[backdrop] disabled in config` on a file that says `enabled = true`. This hit the
first `--revert` on 2026-10-20: the shell came back with stock settings.

- The task now copies `settings.toml` to `/var/tmp/noctalia-session-try.settings.toml` on the
  first apply. That path survives a reboot. `--revert` stops the shell first, because the
  trial binary hot-reloads the file and would migrate a restored copy straight back. If
  `config_version` differs, it restores the copy and keeps the migrated file as
  `settings.toml.session-try-newer`.
- To repair by hand: set `config_version` back to the old value and restart
  `noctalia.service`. This is only safe when the newer version's migrations changed nothing
  else in your file, so diff against a pre-migration copy first.
- The same trap applies to `bootc rollback` to an image with an older noctalia, after a
  newer one has migrated the file. [INFERENCE from the same code path; not observed.]

Other constraints:

- It runs the new binary against the running image's libraries, so it's only valid when the
  bump changes no `dependency()`. The task refuses to start if `ldd` finds a missing library.
- No asset override is needed. noctalia checks `<exe>/../share/noctalia/assets` before its
  install path (`src/core/files/resource_paths.cpp`), and the log confirms which one it used:
  `[paths] using assets from …`, at debug level.
- `--debug` sets `NOCTALIA_LOG_LEVEL=debug`. That exposes the sleep path in
  `~/.cache/noctalia/noctalia.log`: `lock screen ready for sleep`, or the warning
  `lock screen did not acknowledge its revealed frame before the sleep deadline`.
- Apps launched from the shell survive the restart only because
  `launch_apps_as_systemd_services` is `true` (§ noctalia runs as a user service).

First used on 2026-10-20 to try v5.3.0's upstream fix for the resume flash on the laptop
before merging the bump.

### Lid policy per power source

`config/logind-lid.bst` pins three keys. Values before pinning are from the running image
(`busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager …`,
systemd 260):

| Key | Property before pinning | Pinned to | Same as default? |
|---|---|---|---|
| `HandleLidSwitch` | `"suspend"` | `suspend` | yes |
| `HandleLidSwitchExternalPower` | `""` | `lock` (was `suspend` until #1774) | **no** |
| `HandleLidSwitchDocked` | `"ignore"` | `ignore` | yes |

**`HandleLidSwitchExternalPower` reads back empty when unset.** Since systemd 256 an unset
value means *follow `HandleLidSwitch`* rather than carrying a default of its own
(`man logind.conf`: "If unset, defaults to the value of `HandleLidSwitch`"). #558 first pinned
it to `suspend`, which changed nothing. #1774 set it to `lock`, so a laptop on AC keeps running
with the lid shut. The two keys no longer move together: change `HandleLidSwitch` and the on-AC
case stays `lock`.

**Docked beats external power.** logind checks for a dock or a second display first, so a
docked laptop on AC takes `HandleLidSwitchDocked=ignore`, not `lock`. `ExternalPower` covers
only an undocked laptop on its charger. (`button_lid_switch_handle_action()` in
systemd v260 `src/login/logind-button.c`.)

**While the lid stays shut, logind re-evaluates, but `lock` fires only on the close itself.**
After a lid close logind installs a post handler, `button_recheck()`, that re-runs the lid
decision after its event-loop iterations for as long as the lid is closed. It passes
`is_edge=false`. `manager_handle_action()` (`src/login/logind-action.c`) returns early for
`HANDLE_LOCK` when `!is_edge`. The suspend path has no such check. A post handler only runs
after some other event wakes logind's loop, and what wakes it decides each case. Both were
checked on adora (#1781, 2026-11-25 to 2026-11-27):

- **Unplug AC with the lid shut and undocked.** The system service
  `krytis-lid-unplug-suspend.service` requests the configured battery sleep action (#1783).
  logind itself does not monitor `power_supply`. Before this fix adora stayed awake for
  five minutes after unplugging (#1781). A call to logind can itself wake its event loop
  and cause a lid recheck, so avoid polling it during hardware acceptance.
- **Undock, or unplug the external display, while still on AC: no lock.** The display going
  away is a DRM event, so the recheck does run. It picks `HandleLidSwitchExternalPower=lock`,
  which is ignored on a recheck, so the session stays as it was while docked, normally unlocked.
  Before #1774 this case suspended. With the skel's idle rules (§ Idle suspends on battery
  only), noctalia locks 300 s after the last input, so with the lid shut and nothing typing the
  session stays unlocked for at most 5 min. Input from an external keyboard or mouse restarts
  that timer, and an account with its own `[idle]` rules gets whatever they say. Open the lid, or lock first, before undocking a
  laptop that stays on its charger.

**A lid close within 30 s of resume is deferred, and on AC never locks.** logind holds off lid
handling for `HoldoffTimeoutSec` (30 s) after boot or resume (`logind-core.c`) and applies the
lid policy in the recheck when the hold-off ends. That recheck passes `is_edge=false`, so on
battery it still suspends, but on AC the lock is skipped as above. On adora, on AC, a close a
few seconds after resume locked nothing.

**How the unplug trigger works.** `config/lid-unplug-suspend.bst` installs the rule,
oneshot and helpers from `files/lid-unplug-suspend/`. The rule saves each Mains device's
online state in the udev database. Only a change from 1 to 0 queues the service. An add,
a missing previous value and repeated offline events leave it alone. A bare
`SYSTEMD_WANTS` on offline events can restart a finished oneshot on systemd 262
(`device_add_udev_wants()` in systemd's `src/core/device.c`). Reloading the rules on
a running machine needs an online event to seed the previous state.

On adora (systemd 262.2, 2026-12-14), AC and USB-C supply 001 both went offline,
002 stayed offline and BAT0 began discharging. Two seconds after the event
`OnExternalPower` was false. Both UCSI supplies share a controller. systemd's
`on_ac_power()` considers their online flags when either port is a sink, and assumes
external power until a battery discharges. The helper retries every half second for
up to three seconds of settling time, checking the lid, dock and power again each time.

The helper honours a blocked `handle-lid-switch` and skips non-sleep actions,
incomplete replies and sleep already in progress. It compares logind's
`HoldoffTimeoutUSec` with uptime since boot or the last post-sleep hook
(`/run/krytis-lid-resume`). During holdoff it leaves the deferred decision to logind.
For sleep actions it skips ordinary sleep blockers as the image default does.
The helper does not read local changes to `LidSwitchIgnoreInhibited`.
Run `mise run lid-unplug-suspend-test` for the isolated policy checks.

**To check the live values:**

```sh
busctl get-property org.freedesktop.login1 /org/freedesktop/login1 \
  org.freedesktop.login1.Manager \
  HandleLidSwitch HandleLidSwitchExternalPower HandleLidSwitchDocked
# expect: s "suspend" / s "lock" / s "ignore"
journalctl -b -t krytis-lid-unplug
```

A drop-in under `/etc/systemd/logind.conf.d/` overrides the image's
`/usr/lib/systemd/logind.conf.d/20-krytis-lid.conf`. If the values above are wrong after an
update, look there first. A leftover override from testing is the usual cause.

### Idle suspends on battery only

*Source: #1774. noctalia read at v5.6.0 (`a5444b9a2`).*

The skel (`files/noctalia-skel/settings.toml`) seeds three idle rules for new accounts:

| Rule | Timeout | Action | On AC | On battery |
|---|---|---|---|---|
| `lock` | 300 s | `lock` | yes | yes |
| `screen-off` | 600 s | `screen_off` | yes | yes |
| `suspend-on-battery` | 900 s | `command`: `/usr/libexec/krytis/idle-suspend-on-battery.sh` | exits | lock and suspend |

**noctalia 5.6.0 has no power-source condition on idle rules.** `IdleBehaviorConfig` holds
only `enabled`, `timeout`, `locked_timeout`, `action`, `command`, `resume_command` and
`lock_before_suspend` (`src/config/config_types.h`). A plain `lock_and_suspend` rule would
also suspend a laptop on its charger. So the third rule is a `command`, and the helper
(`config/idle-suspend-on-battery.bst`) checks the power source when the rule fires:

- It reads UPower's `OnBattery` with `busctl --system --timeout=3`. Only an exact `b true`
  suspends, through `noctalia msg session lock-and-suspend`, the same lock-then-suspend path
  as the session menu.
- `b false`, a failed or timed-out query, or any other reply exits 0 without suspending.
  Each outcome logs one line under the `krytis-idle-suspend` tag
  (`journalctl --user -t krytis-idle-suspend`).
- Nothing is cached, so plugging in or unplugging before 900 s changes the outcome.

**Write all three rules, not just the new one.** When `settings.toml` defines any
`[idle.behavior.*]`, noctalia uses only those rules. `defaultIdleBehaviors()` is applied only
when the list is empty (`config_service.cpp`), so a file that defined only
`suspend-on-battery` would lose the lock and screen-off steps. `behavior_order` sets the order
in the settings UI. Each timeout counts from the last input on its own, not from the
previous rule.

**The pre-action fade also runs before the 900 s rule.** `[idle] pre_action_fade_seconds`
defaults to 2 s and runs before every rule, including a `command` (`IdleManager::handleIdled()`).
noctalia then hides the overlay, because a `command` rule never hands off to the lock screen
(`willLockSession` is false; `initUi` in `src/app/application_ui.cpp`). By 900 s the session has
been locked since 300 s and the outputs off since 600 s, so the fade should never be seen. niri
drew only the lock surface while locked (§ The last frame before sleep is what resume shows).
On Umbriel, an off panel stayed dark through the 900 s mark on AC (adora, 2026-11-25, #1781):
the fade's overlay commit did not power the output back on. A VM has no panel power state to
watch, so recheck on hardware if Umbriel's output power handling changes.

**Existing accounts don't get the new rules.** The skel is copied only when an account is
created (§ noctalia config paths — no /etc fallback), so an update leaves an
existing `settings.toml` as it is. The image ships the helper on every install, so an existing
account can opt in. In `~/.local/state/noctalia/settings.toml`, under `[idle]`:

1. Disable or delete any rule with `action = "lock_and_suspend"` or `action = "suspend"`. It
   still fires on AC. noctalia's own `lock-and-suspend` default (900 s) is disabled unless you
   turned it on.
2. Add the `[idle.behavior.suspend-on-battery]` block from the skel, and add
   `"suspend-on-battery"` to `behavior_order`.
3. Keep your `lock` and `screen-off` rules. Add them from the skel if the file has none.

The settings window makes the same change under Power, in the idle group: a rule of kind
"Custom" with that command and a 900 s timeout. noctalia reloads the file, so a restart isn't needed. The logind drop-in needs no
opt-in. It applies on the next boot of the updated image, unless an `/etc` drop-in overrides
it (§ Lid policy per power source).

### Knobs deliberately left at their defaults

- **`InhibitDelayMaxSec` (5s)** is the ceiling on noctalia's lock window. If the lock surface is
  not up within it, logind suspends anyway — that is the "closed the lid, woke up unlocked"
  failure mode, and this is the knob to raise *if it is ever actually observed*. Not raised
  pre-emptively: that would trade a real 5s delay on every suspend for a hypothetical race.
- **`LidSwitchIgnoreInhibited` (`yes`)** skips ordinary sleep blockers. A low-level
  `handle-lid-switch` inhibitor still prevents lid handling. Delay inhibitors still
  give noctalia time to lock before sleep.

## Mesa Layout in the Image

fdsdk installs mesa to a non-standard prefix:

```
/usr/lib/x86_64-linux-gnu/GL/default/lib/        ← shared libs (libgbm, libEGL_mesa, …)
/usr/lib/x86_64-linux-gnu/GL/default/lib/dri/    ← DRI drivers (radeonsi_dri.so, …)
/usr/lib/x86_64-linux-gnu/GL/default/lib/vulkan/icd.d/  ← Vulkan ICDs (radeon_icd.x86_64.json)
```

`vm/mesa-default.bst` installs `/etc/ld.so.conf.d/00_mesa.conf` with the GL/default/lib path so
shared libraries are found by the dynamic linker. It is **not** a reduced mesa build — it depends
on the full `extensions/mesa/mesa.bst`, which includes for x86_64:

- gallium: `radeonsi`, `zink`, `llvmpipe`, `virgl`, and more
- vulkan: `amd` (radv), `intel`, `swrast`, `virtio`, and more

## wlroots Renderer Selection (0.20.x)

wlroots picks a renderer at startup based on the DRM backend's render node:

| GPU situation | Render node | Auto renderer | Notes |
|---|---|---|---|
| simpledrm (early boot / efifb) | none | **pixman** (software) | No render node → `wlr_backend_get_drm_fd` returns -1 → pixman chosen automatically |
| amdgpu / real GPU | `/dev/dri/renderD128` | GLES2 attempted, then Vulkan | Fails if neither renderer can initialise — **no pixman fallback** in this path |

pixman uses DRM dumb buffers as its allocator; works on all drivers including amdgpu.

### GLES2 with fdsdk mesa — works on amdgpu (re-verified 2026-09-10, #775)

An earlier version of this section claimed "wlroots GLES2 requires glvnd to find
`libEGL_mesa.so.0` and MESA-LOADER to find `radeonsi_dri.so`; with fdsdk's non-standard mesa
prefix this path fails." **That is wrong on the image as it ships today.** Measured on a live
krytis desktop (Navi 32 / RX 7800 XT):

- `/usr/lib/x86_64-linux-gnu/libEGL.so.1` is **libglvnd 1.5**, and it loads mesa's vendor JSON
  from `…/GL/default/share/glvnd/egl_vendor.d/` with **no** `__EGL_VENDOR_LIBRARY_DIRS` set —
  even though `/usr/share/glvnd/egl_vendor.d` (the usual default) does not exist at all.
- `/etc/ld.so.conf.d/00_mesa.conf` puts `GL/default/lib` on the linker path, and
  `/usr/lib/x86_64-linux-gnu/dri` exists, so `libEGL_mesa.so.0` and the DRI drivers both resolve.
- `eglQueryDevicesEXT` returns 2 devices; a GLES2 context on device 0 reports
  `GL_RENDERER = AMD Radeon RX 7800 XT (radeonsi, navi32, ACO, DRM 3.64)`, i.e. real hardware
  acceleration, not llvmpipe (device 1 is llvmpipe).

So the greeter's `WLR_RENDERER=pixman` pin is **not** justified by GLES2 being broken — it is
justified by the Vulkan DMA-BUF size limit documented below plus pixman being adequate for a
login screen. When a compositor genuinely needs GLES2 (umbrielfx does — see below), it works.

If a wlroots-based compositor *does* fail to bring up GLES2, measure before believing a doc:
`mise run compositor-smoke --compositor umbriel --keep-log` (see § Smoke-testing a wlroots
compositor headlessly).

### Vulkan ICD discovery: compat-vulkan-link

`freedesktop-sdk.bst:components/compat-vulkan-link.bst` (in `stacks/desktop.bst`) is a stack
element whose integration commands symlink the fdsdk ICD directories into standard Vulkan loader
search paths:

```
/usr/share/vulkan/icd.d/          → /usr/lib/x86_64-linux-gnu/GL/vulkan/icd.d/
/usr/share/vulkan/explicit_layer.d → /usr/lib/x86_64-linux-gnu/GL/vulkan/explicit_layer.d/
/usr/share/vulkan/implicit_layer.d → /usr/lib/x86_64-linux-gnu/GL/vulkan/implicit_layer.d/
```

The Vulkan loader searches `/usr/share/vulkan/icd.d/` by default, so `VK_ICD_FILENAMES` is
**not** needed after this element is present. Closes the ICD discovery gap (#94).

### wlroots renderers: `-Drenderers=gles2,vulkan`

`desktop/wlroots.bst` compiles both the Vulkan and the GLES2 renderer:
- build-depends for Vulkan: `components/vulkan-headers.bst`, `components/vulkan-icd-loader.bst`, `components/glslang.bst`
- build-depends for GLES2: `components/mesa-headers.bst` (regenerates `egl.pc`/`glesv2.pc`/`gl.pc`
  at the standard `%{libdir}/pkgconfig`, which fdsdk's mesa does not ship — `components/libglvnd.bst`
  deliberately `rm`s them). `gbm.pc` comes from mesa's `GL/default` split via `prepend-mesa-env`.
- runtime depend: `components/vulkan-icd-loader.bst` (libvulkan.so); libEGL/libGLESv2 arrive with
  `extensions/mesa/mesa.bst` → `components/libglvnd.bst`, so no extra runtime entry is needed.

Build notes:
- `pixman` is **not** a valid `-Drenderers` value in 0.20.x — allowed: `auto`, `gles2`, `vulkan`; pixman is always compiled in unconditionally.
- `gles2` was previously omitted because `egl.pc` is absent from the sandbox pkgconfig path (with
  `auto` it was silently skipped). `mesa-headers.bst` is the fix; do not re-drop `gles2`.

**Why gles2 is required at all: umbrielfx.** `desktop/umbriel.bst`'s in-tree SceneFX fork is a
GLES2-only renderer and `#include <wlr/render/egl.h>`. wlroots' `include/meson.build` adds
`render/egl.h` and `render/gles2.h` to `install_subdir`'s `exclude_files` unless the
`gles2-renderer` feature is on, so with `-Drenderers=vulkan` the header is simply not in the
sysroot and umbrielfx dies with `fatal error: wlr/render/egl.h: No such file or directory`.

**Enabling gles2 ripples to every wlroots consumer.** With the feature on, `wlroots-0.20.pc`
gains `Requires.private: … egl, gbm, glesv2 …`, and pkg-config refuses to resolve
`wlroots-0.20` *at all* when those `.pc` files are missing — even for a dynamic link. The
failure surfaces nowhere near EGL: meson's `dependency('wlroots-0.20', fallback: [...])` falls
through to the wrap and reports

```
meson.build:40:17: ERROR: Attempted to resolve subproject without subprojects directory present.
```

which happened to `desktop/cage.bst` the moment wlroots flipped. Every element that links
wlroots therefore needs `components/mesa-headers.bst` in `build-depends` plus the
`prepend-mesa-env` pattern for `gbm.pc`: today that is `desktop/cage.bst`,
`desktop/noctalia-greeter.bst` and `desktop/umbriel.bst`. Side effect on noctalia-greeter:
its `dependency('egl', required: false)` / `dependency('glesv2', required: false)` now
**succeed** instead of falling back to libepoxy, so the greeter compositor links
libEGL.so.1/libGLESv2.so.2 directly. It still renders with pixman (greetd pins the env).

### Smoke-testing a wlroots compositor headlessly — `mise run compositor-smoke`

`mise boot-test` cannot test any compositor: its VM has **no `/dev/dri` at all**, and it
deliberately masks greetd (`ExecStart=/usr/bin/true`) because the greeter free-spins frames
there and starved the boot probe into a timeout (#764). A build that breaks the renderer, the
scene graph, or config parsing still passes boot-test.

`desktop/wlroots.bst` builds `-Dbackends=libinput,drm,x11` — there is **no wayland backend**, so
a krytis wlroots compositor cannot be nested inside the running session either. The
headless backend is compiled in unconditionally (it is not one of the `backends` option
choices), which is what makes the gap coverable: headless backend + the host's real `/dev/dri`
= full renderer bring-up from the built OCI image, no VM, no root.

```shell
mise run compositor-smoke                          # umbriel (default)
mise run compositor-smoke --compositor greeter     # noctalia-greeter-compositor, as greetd runs it
mise run compositor-smoke --compositor cage        # cage
mise run compositor-smoke --compositor umbriel --keep-log
mise run compositor-smoke --compositor umbriel --shipped-config   # run the /etc/xdg config, not defaults
```

**umbriel has no config-path environment variable.** Until #980 this task launched
`env UMBRIEL_CONFIG=/dev/null /usr/bin/umbriel` and its comment claimed that isolated the run
from `files/umbriel/config.toml`. It did not: `UMBRIEL_CONFIG` appears nowhere in umbriel's
source — it is a variable in upstream's own `tests/harness/checks/*.sh`, which pass it to `-c`
— so the compositor ignored it and used its normal lookup, i.e. the shipped
`/etc/xdg/umbriel/config.toml`. The task ran with the very config it claimed to exclude for its
whole life, and still passed, because unknown keys are warnings. Isolation is `-c` pointed at an
**empty regular file**; `-c /dev/null` fails closed with `cannot inspect config file /dev/null:
not a regular file`. `--shipped-config` drops `-c` and lets the lookup find tier 2 — the runtime
counterpart to `mise run umbriel-config-validate`, which only parses.

Each variant asserts positive markers, never the absence of errors (a compositor that dies in
20 ms also logs no errors): umbriel must report `Creating umbrielfx renderer`, `GL renderer:`
and `output 'HEADLESS-1': applied mode=`; the greeter must reach `greeter output: HEADLESS-1`
and `started greeter:`; cage must create the pixman renderer and start the backend.
`--shipped-config` adds `spawned 'noctalia' on WAYLAND_DISPLAY=`.

**The greeter variant needs `WLR_LOG=info`, and it silently lost it at noctalia-greeter
v1.6.0.** Upstream's `noctalia-greeter-session` exports `WLR_LOG="${WLR_LOG:-error}"` (checked at v1.3.1, v1.5.0 and v1.6.0).
Up to v1.5.0 the compositor ignored that and hardcoded its `wlr_log_init` level. v1.6.0 reads
it (the binary now carries `unrecognized WLR_LOG=%s; using info`). From the bump (`e0541b6`)
onward, all three greeter markers vanished while the greeter came up fine and presented
frames: a false FAIL with an empty tail. The task has set `WLR_LOG=info` since #1040, which
is how it was found. `localhost/krytis:sealed` (v1.5.0) passed without it. When a marker
check fails and the tail is empty, look for a log-level default in the launch wrapper before
suspecting the compositor.

**Those umbriel markers were wrong until #980, and wrong in a way that inverted what the task
covered.** They used to be `initialized EGL`, `OpenGL ES vendor=` and `output HEADLESS-1` —
none of which umbriel emits. All three are **noctalia** log lines (`[gl]`, `[render]`,
`[wayland]` categories), from the Qt shell the shipped config autostarts bringing up *its own*
EGL context as a Wayland client. The task passed because `UMBRIEL_CONFIG` was a no-op and the
shipped config's `autostart` fired; umbrielfx — the GLES2-only scene graph that #775 added this
task to cover — was never asserted at all. Running with genuine upstream defaults exposed it
immediately: the compositor came up perfectly and all three markers were missing. Confirm a
marker belongs to the process under test before trusting it; a passing grep against a
combined stdout proves only that *something* logged it.

`--shipped-config` also has to prove the `[include]` overlay really **merged** rather than merely
parsed — a validator cannot tell those apart. The task passes `-s` a probe that asks the running
compositor `umbriel config get layout.gap` and echoes `smoke: layout.gap=<N>`. krytis sets `4` in
`files/umbriel/layout.toml`, an include fragment, over upstream's `8`, so `<4>` proves the merge
and `<8>` in default mode proves the empty-file isolation. Pick a probe key from an *included*
fragment: a key set directly in `config.toml` would pass even if every include were dropped.
Until #1909 the proof was umbriel's `launch requested for '<bazaar-daemon cmd>' (pid N)` log line
for krytis's only `autostart`. Before that the marker was `spawned 'noctalia'` (until #1253), and an
umbriel bump in late November 2026 reworded `spawned '<cmd>' on` to `launch requested for …`,
which failed `--shipped-config` with the compositor working fine. A log-line marker is
upstream log text: when one goes missing, check the binary's strings before the config.
Observed on the reference machine (Iris Xe):
`[wlr] [render/fx_renderer/fx_renderer.c:600] GL renderer: Mesa Intel(R) Iris(R) Xe Graphics (RPL-U)`.

D-Bus/pipewire/secret-store warnings are expected inside the container and harmless, as is the
flood of `Direct scan-out disabled by software cursor` under pixman (the task filters it). This
does **not** replace `mise boot-test` — no seat, no logind, no input, no real KMS — but it is
the only cheap gate that exercises a compositor at all, so run it after any change to
`desktop/wlroots.bst`, `desktop/umbriel.bst`, `desktop/cage.bst` or `desktop/noctalia-greeter.bst`.

**The Vulkan renderer cannot be used for the greeter compositor on displays wider than 2560px.**

wlroots Vulkan renderer has a DMA-BUF import size limit of **2560x2560 pixels** (AMD DCC tiling
modifier constraint). On a 3440x1440 display:

```
[ERROR] DMA-BUF is too large to import (3440x1440 > 2560x2560)
[ERROR] failed to enable output DP-1
```

The compositor silently falls back to the next connected output (DP-2 at 1920x1200), leaving
the primary monitor blank. The wlroots Vulkan renderer also self-reports as experimental:
`"The vulkan renderer is only experimental and not expected to be ready for daily use"`

**Conclusion:** use `WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1` for the greeter compositor.
Pixman uses DRM dumb buffers with no size constraint and works reliably on all outputs.

A potential workaround is `WLR_VK_NO_MODIFIERS=1` (forces linear buffers, removing the modifier
size constraint) but this is untested and pixman is adequate for a login greeter.

Do **not** set `MESA_LOADER_DRIVER_OVERRIDE=zink` in the greetd command: the greeter PAM session
inherits `/etc/environment` via `pam_env`, so GL env overrides also reach the noctalia-greeter
GTK client and cause its UI to render black (GTK Vulkan GSK renderer fails silently).

Toolkit env hints (`GSK_RENDERER`, `SDL_VIDEODRIVER`) belong only in `environment.d` (user
systemd sessions), not in `/etc/environment` (which is read by the greeter PAM session too).

### Validating the shipped Umbriel config — `mise run umbriel-config-validate`

```shell
mise run umbriel-config-validate                   # localhost/krytis:latest
mise run umbriel-config-validate --image <tag>
```

Runs upstream's own `umbriel config validate` against **both** shipped tiers inside the built
image — `/etc/xdg/umbriel/config.toml` (`config/umbriel-config.bst`) and
`/etc/skel/.config/umbriel/config.toml` (`config/umbriel-skel.bst`) — because they are
different files with different include chains, and the skel one is what accounts actually
run. Plus four assertions the validator cannot make on its own:

- `/usr/share/umbriel/config.toml` still exists at that path (the overlay's `[include]`
  target, and therefore a hard dependency of everything krytis ships).
- that file still defines a `[keybinds]` table — `binds.toml` is a *partial* overlay, so
  without a base table it silently becomes the entire bind set, and still validates.
- every fragment `config.toml` includes by relative name is installed beside it, naming the
  missing file and the element that owns it rather than emitting a generic "include not found".
- the skel seed is present at all — without it noctalia's theme template shadows
  `/etc/xdg/umbriel/` entirely for every new account (#982).

Needs **no GPU, no seat and no root** — validation only parses — so unlike `compositor-smoke`
it runs anywhere the image does, including CI.

It exists because nothing previously connected `files/umbriel/` to the binary that
reads it: `desktop/umbriel.bst` tracks release tags (`refs/heads/main` until #1980), and
`bst source track` cannot re-vendor a `kind: local` data file. Run it after any
`chore(deps): update umbriel` bump, **before merging it**: PR checks never run this gate
(`docs/skills/ci-runner.md` § PR build gate: `build-changed.yml`, blind spot 4), so #1450
merged green and the break first showed up in `publish`. A bump PR's `track-bst-sources`
branch builds locally like any other: `mise run build --pull` in its worktree.

**The subcommand moved.** `umbriel validate` became `umbriel config validate` upstream in
`f66d6a8` (2026-09-27, `feat(cli): add umbriel config schema and move validate under config`);
the bare form is gone, not aliased. The task picks the form out of `umbriel help` rather than
assuming either, so it spans pins on both sides of that commit.

**Action arguments moved from `name:arg` to words.** Upstream `e8ab5b00` (2026-10-29,
`refactor(ipc)!: replace name:arg actions with word arguments and typed IPC requests`)
turned `"spawn:seance"` into `"spawn seance"`, `"column-move-to-workspace:1"` into
`"column-move-to-workspace 1"`, `"window-modify-primary-extent:-0.1"` into
`"window-modify-primary-extent -0.1"`. No compatibility parse: `parseAction` in
`src/config/keybind_parse.cpp` looks the whole `spawn:seance` token up as an action name, finds
none, and the config fails validation. It broke the 2026-11-02 scheduled publish at
`umbriel-config-validate` after the `cd09f82` ref bump. The same rename applies to `umbriel msg`
and `[events]` command lines (`output-disable eDP-1`); `docs/user/actions.md` upstream lists
every action's argument shape.

**A bare number became a workspace name.** Upstream `4a21119a` (2026-12-07, in v1.0.0,
`feat(workspace): add global workspace identity and home outputs`) made every workspace
selector a name unless it is written `--index N`, which is position N on the monitor under the
pointer. `"column-move-to-workspace 1"` still parses, so `umbriel-config-validate` passes, but
at runtime it fails with `unknown workspace: 1`. Krytis's `Mod+Ctrl+1..9` binds went to
`--index` in #1980. The same commit made workspace IDs independent of the output, which broke
noctalia v5.6.0's per-output taskbar and dock filtering (noctalia-dev/noctalia#5693, fixed in
v5.7.0). Read an umbriel bump's `docs/user/actions.md` diff, not just the validator's result.

**`[input.focus] follows_mouse` became an enum.** Upstream `fabf40018f` (2026-11-12,
`feat(input)!: add sloppy and always follows_mouse modes`) replaced the boolean with `"off"`,
`"sloppy"` or `"always"`. The old `true` (focus the window the pointer enters through real
motion) is `"sloppy"`. `true` is not mapped: the loader logs `ignoring input.focus.follows_mouse
(expected "off", "sloppy", or "always")` and runs with the default `"off"`, and
`umbriel config validate` reports `configuration invalid` with that warning as its only
diagnostic. It reached `main` through #1628's ref bump to `70b3724`, which passed PR checks
because they never run this gate; `mise run build` caught it. A `!` in an upstream commit
subject between the old and new `ref:` is the cheap signal to read before merging an umbriel bump.

**The diagnostic locations point at the wrong file.** That run reported all 29 bad binds,
but the twelve on keys upstream's packaged default *also* binds (`Mod+Return`, bare `Mod`,
`Mod+Space`, `Mod+Tab`, the eight `XF86*` keys) came out as
`/usr/share/umbriel/config.toml:<line>`. That is the base layer's location for the key, not
`binds.toml`, where the bad value lives. The other seventeen carry no location at all. Reading
the paths literally sends you to upstream's file, which is correct. Fix `files/umbriel/*.toml`
by grepping for the old shape, not by following the line numbers.

## SSH agent: gcr-ssh-agent and `SSH_AUTH_SOCK`

Krytis has an ssh-agent and had no way for anything to find it until `config/ssh-agent-env.bst` (2026-09-24).

**Who provides the agent.** `gcr-4` (`gnome-build-meta.bst:sdk/gcr.bst`), pulled in
transitively by `desktop/noctalia.bst` for `libgcr-4.so`. It carries
`/usr/libexec/gcr-ssh-agent` plus `gcr-ssh-agent.socket` / `gcr-ssh-agent.service`
as **user** units, socket-activated on `$XDG_RUNTIME_DIR/gcr/ssh`. This is a live
example of the transitive-dependency gap AGENTS.md warns about: no `.bst` file in
this repo names `gcr-ssh-agent`, yet it is running on the booted image —

```console
$ systemctl --user list-units --all 'gcr*'
gcr-ssh-agent.service loaded active running GCR ssh-agent wrapper
gcr-ssh-agent.socket  loaded active running GCR ssh-agent wrapper
$ ls -l /run/user/$(id -u)/gcr/
srw-------  .ssh
srw-rw-rw-  ssh
```

oo7 contributes nothing here — it ships no ssh-agent crate at all
(`docs/skills/pam.md` § pam_oo7). gcr's agent is not a keyring component; it is an
independent `ssh-agent(1)` wrapper that happens to arrive in the same tarball.

**Who exports the variable.** `elements/config/ssh-agent-env.bst` →
`/usr/share/fish/vendor_conf.d/ssh-agent.fish`. Two guards, both load-bearing:

```fish
if not set -q SSH_AUTH_SOCK
    and test -S "$XDG_RUNTIME_DIR/gcr/ssh"
    set -gx SSH_AUTH_SOCK "$XDG_RUNTIME_DIR/gcr/ssh"
end
```

- `set -q` guard — an inherited `SSH_AUTH_SOCK` always beats a system default:
  `ssh -A` forwarding, a hand-started `ssh-agent`, `env -u SSH_AUTH_SOCK` workflows
  (`docs/skills/fido2.md` § signing), or a per-shell override.
- `test -S` guard — the path only exists once the systemd `--user` manager has
  the socket unit up. Absent in containers, on a tty login racing the user manager,
  and in any build without gcr-4. Exporting a dead path is strictly worse than
  exporting nothing: `ssh` then reports `Error connecting to agent` instead of
  falling through to on-disk keys.

Quoting matters for the second guard. `"$XDG_RUNTIME_DIR/gcr/ssh"` with
`XDG_RUNTIME_DIR` unset expands to the single word `/gcr/ssh`, so `test -S` gets one
argument and returns false. Unquoted, fish would expand it to *zero* words and
`test -S` would error. Verified all four paths against real fish before committing:
unset+socket → set; preset → untouched; socket missing → unset; `XDG_RUNTIME_DIR`
unset → unset.

**Fish only, deliberately.** `vendor_conf.d` is fish's package-owned config dir:
auto-loaded for every user with no write to `$XDG_CONFIG_HOME`, and a user's own
`~/.config/fish/conf.d/ssh-agent.fish` shadows it by filename. Bash and zsh get
nothing — if they ever need it, the equivalent is `/etc/profile.d/ssh-agent.sh`
with `[ -n "$SSH_AUTH_SOCK" ] || [ ! -S … ] || export …`, following
`elements/core/mise.bst`'s three-file pattern.

Load order is a non-issue here (no mise dependency), but the name still sorts after
`01-mise.fish` — see `docs/skills/mise.md` § Fish vendor_conf.d load order.

## Passing Environment Variables to the Greeter Compositor

**Do NOT use a systemd `Environment=` drop-in on `greetd.service` to pass env vars to the compositor.**

greetd constructs a clean PAM environment for the greeter child session — it does not inherit
its own systemd service environment into child processes. A drop-in that sets `WLR_RENDERER=pixman`
on greetd.service has no effect on `noctalia-greeter-compositor`. This was confirmed empirically:
the drop-in was present and the compositor still failed with the same renderer error.

**Correct approach:** prefix the command in `greetd config.toml` with `env VAR=val`:

```toml
[default_session]
command = "env WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1 noctalia-greeter-session"
user = "greeter"
```

The `env` call runs before the compositor inherits the environment, so the vars are always present
regardless of PAM env construction.

`WLR_NO_HARDWARE_CURSORS=1` is required when pixman is active — pixman has no KMS cursor plane
support and will otherwise log cursor errors and potentially crash.

## Toolkit Vulkan / Wayland Environment (#97)

### Two-layer environment strategy

Toolkit hints go in **`environment.d/`** only, never `/etc/environment`:

- `/etc/environment` is read by `pam_env.so readenv=1` in the greetd PAM stack — vars there reach the greeter GTK client. `GSK_RENDERER=vulkan` there caused the noctalia-greeter window to render black (GTK Vulkan GSK renderer failed silently).
- `/usr/lib/environment.d/90-krytis-session.conf` is read by the systemd user manager at user session start — safe for toolkit hints.

**Why not rely on the compositor's `[environment]` alone?** It is applied after the compositor starts. systemd user services launched before it (`xdg-desktop-portal`, `pipewire`, D-Bus activated services) do not inherit it. `environment.d/` is set at user manager startup, before any service starts, so it covers the full session.

`start-umbriel` also imports the login environment into the user manager, but at the same time as compositor startup, too late for early services.

### Variables in `environment.d/90-krytis-session.conf`

| Variable | Value | Effect |
|---|---|---|
| `XDG_SESSION_TYPE` | `wayland` | Also in `/etc/environment` — logind/pam_systemd critical |
| `GSK_RENDERER` | `vulkan` | GTK4 scene-kit uses Vulkan renderer (radv via compat-vulkan-link) |
| `GDK_BACKEND` | `wayland` | Forces GDK Wayland backend for GTK3 apps (GTK4 auto-detects) |
| `EGL_PLATFORM` | `wayland` | EGL platform hint for Wayland |
| `CLUTTER_BACKEND` | `wayland` | Clutter backend for GNOME apps |
| `MOZ_ENABLE_WAYLAND` | `1` | Firefox/Thunderbird native Wayland |
| `MOZ_DBUS_REMOTE` | `1` | Firefox D-Bus remote control on Wayland |
| `GTK_IM_MODULE` | `simple` | Compose sequences — see Dead Keys section; also set in `files/umbriel/config.toml`'s `[environment]` for belt-and-suspenders |
| `QT_AUTO_SCREEN_SCALE_FACTOR` | `1` | Qt HiDPI scaling |
| `QT_WAYLAND_FORCE_DPI` | `physical` | Qt DPI from physical display |
| `ELECTRON_OZONE_PLATFORM_HINT` | `auto` | Electron native Wayland via ozone |
| `_JAVA_AWT_WM_NONREPARENTING` | `1` | Java AWT apps render correctly on Wayland |
| `WLR_RENDERER_ALLOW_SOFTWARE` | `1` | Lets umbriel (wlroots) start on llvmpipe in a VM without a GPU driver; see § Umbriel is the default session (#1566) |

`XDG_CURRENT_DESKTOP` and `XDG_SESSION_DESKTOP` used to be here too, set to `niri`, and in
`/etc/environment`. #1566 dropped them, because an image-wide value is wrong for every
session but one and it reached Umbriel sessions (§ Umbriel is the default session (#1566)).
The compositor now imports its own name into the user manager before
`graphical-session.target`. The trade-off is the one the "Why not rely on the compositor's
`[environment]` alone?" paragraph above describes: a service D-Bus-activated *before*
that import sees no desktop name. xdg-desktop-portal is the one that
cares. It isn't activated that early in practice: its first callers (noctalia, apps) start
after `graphical-session.target`.

**Do not set `SDL_VIDEODRIVER=wayland`** in `environment.d` or `/etc/environment`. SDL2 apps break when this is forced: SDL2's own Wayland auto-detection (`SDL_VIDEODRIVER` unset) is more reliable than overriding it unconditionally. Setting it caused regressions in SDL2 apps that need fallback paths.

### XDG autostart runs, but `OnlyShowIn=GNOME` entries never do

*Found while scoping `desktop/gnome-disk-utility.bst` (#713).*

Both halves matter when judging whether a package's `/etc/xdg/autostart/*.desktop` will do
anything on krytis, and each is easy to get backwards:

- **Autostart is processed.** Umbriel's `umbriel-session.target` carries `Wants=xdg-desktop-autostart.target` / `Before=xdg-desktop-autostart.target`, so
  `systemd-xdg-autostart-generator` turns every `/etc/xdg/autostart` entry into a user unit
  on each session. This is not GNOME-only plumbing that krytis skipped — an entry shipped by
  any element (`sdk/at-spi2-core.bst`, `core-deps/localsearch.bst`,
  `components/xdg-user-dirs.bst` all ship one today) will be started.
- **`OnlyShowIn`/`NotShowIn` still filter.** The generator translates them into conditions on
  `XDG_CURRENT_DESKTOP`, which is `umbriel` here, set by the compositor. So a GNOME-scoped entry is
  generated and then skipped — the binary behind it is dead weight, no matter how
  desktop-agnostic the binary itself is.

Consequence for packaging: `OnlyShowIn=GNOME;` is the mechanism that makes a feature
unreachable, not "it has GNOME in the name". Check the entry, not the branding — and if a
feature you *want* ships with `OnlyShowIn=GNOME`, the fix is a session-side autostart entry
or unit of our own, not the upstream one. #726 was the worked example: GNOME Disks'
SMART-failure notifier is a desktop-agnostic binary that only its autostart scoping keeps
from running here. #726 then decided not to start it at all; see
docs/skills/desktop.md § Disk health: udisks2 exposes SMART without root.

## bootc BLS Entry Title and os-release Fields

bootc constructs the BLS (Boot Loader Specification) entry title from os-release. Key fields:

| Field | Effect |
|---|---|
| `PRETTY_NAME` | Base display name in the boot menu |
| `VERSION_ID` | Appended as `(VERSION_ID)` in the boot title |
| `IMAGE_VERSION` | If set, bootc uses this for the version segment instead of the conf filename |

**Pitfall:** If `VERSION_ID` equals the codename (e.g. `"Krytis"`) and `PRETTY_NAME` already includes that name (e.g. `"StarlitOS Krytis"`), the entry shows `StarlitOS Krytis (Krytis)` — redundant. Without `IMAGE_VERSION`, the BLS conf filename leaks into the title as a third segment.

**Fix pattern** (`elements/core/os-release.bst` writes the branch; `scripts/oci-assemble.py` stamps the full version into the finished image, #2065):
- Set `VERSION_ID` to the full image version (e.g. `25.08.202606201613`) — a real version number
- Set `IMAGE_VERSION` to the same value so bootc has an explicit version field
- Make `PRETTY_NAME` static (e.g. `"StarlitOS Krytis"`) so the codename is preserved in the human display name independent of `VERSION_ID`
- Keep the codename in `VERSION` for human-readable context (e.g. `"25.08.202606201613 (Krytis Edition)"`)

Result: boot entry shows `StarlitOS Krytis (25.08.202606201613)`.

## A release tarball's shipped `Cargo.lock` may be stale — regenerate it

*Source: zirconium-hawaii `a516e31` — `fix(iio-niri): generate cargo lock file once more`*

**krytis does not package iio-niri** — this is an imported lesson, and iio-niri lives in
zirconium-hawaii's element tree, not here. The lesson transfers to any element that builds
Rust from a release tarball rather than a `git_repo` + `cargo2` vendoring pass: the
`Cargo.lock` inside an upstream release asset is frequently out of date relative to the
sources beside it, and zirconium-hawaii has hit this on iio-niri more than once. If a cargo
build fails with dependency-resolution errors against a lock file you did not generate,
regenerate it in `build-commands` before `cargo build` instead of trusting the shipped one.

## Keybinds of note

The full set is `files/umbriel/binds.toml`, layered over upstream's packaged binds
(§ The niri port, and the tier-1 seed that makes it reachable (#982)).

| Bind | Action |
|---|---|
| `Mod+Return` | ghostty (terminal) |
| `Mod+Space` | noctalia launcher (`noctalia msg panel-toggle launcher`) |
| `Mod+Alt+L` | lock screen (`noctalia msg session lock`) |
| `Mod+E` | luciole (default file manager, #1845) |
| `XF86AudioMicMute` | toggle the default source's mute (`noctalia msg mic-mute`), usable while locked |

**Laptop mute keys come in two kinds, and each needs its own bind.** Nothing binds
`XF86AudioMicMute` unless krytis does: neither umbriel's packaged
`/usr/share/umbriel/config.toml` nor the niri config krytis ported from bound it. Until
it was added, the ThinkPad T14 Gen 4's F4 did nothing, even though the kernel sends that
keysym. noctalia's IPC has a separate `mic-mute` command next to `volume-mute`, and the
mute LED follows the source's mute state once the ALSA UCM profile is in use (§ ALSA UCM:
freedesktop-sdk ships none, so Intel SOF mics record silence). Verified 2026-11-19 by binding it live in a user
umbriel config: one press flipped `pactl get-source-mute @DEFAULT_SOURCE@` from no to yes.

The lock bind (`Mod+Alt+L`) calls noctalia's IPC rather than a separate locker: noctalia is
the lock screen (see `docs/skills/pam.md` § The lock screen authenticates through `login`, not
`greetd` — and only its first password prompt is answered).

## Packaging Firefox-derivative browser tarballs (Zen Browser, #314)

Upstream Firefox-style Linux release tarballs (`zen.linux-<arch>.tar.xz` and equivalents
for any Firefox fork) are a bare unpacked binary tree, not an installable package —
confirmed by extracting the actual archive rather than assuming:

- **No `.desktop` entry, no icon-theme install, no update-policy file are shipped.**
  All three must be hand-authored in the element (see `elements/desktop/zen-browser.bst`
  for a working example — heredocs in `install-commands`, no separate `files/` needed
  since the content is small and element-specific).
- **Icons ship only as flat PNGs** at `browser/chrome/icons/default/default{16,32,48,64,128}.png`
  — no SVG, no pre-built hicolor tree. Symlink each size into
  `/usr/share/icons/hicolor/<N>x<N>/apps/<name>.png` rather than copying — avoids
  duplicating multi-MB binaries in the image layer.
- **The launcher binary is a stripped, pre-linked ELF PIE** (`zen` in the Zen tarball,
  execs `zen-bin` alongside it) with `$ORIGIN`-relative library resolution baked in at
  Mozilla's build time — same shape as the `/usr/lib/zed` + symlink pattern the native
  Zed element used (`docs/skills/bst.md` § Bundled-app tarballs with RPATH structure).
  Install the whole extracted tree to `/usr/lib/<name>/` and symlink only the launcher
  into `/usr/bin/`; do not try to relocate individual `.so` files.
- **Must disable the bundled auto-updater.** Firefox-derivative browsers self-update by
  writing into their own install directory — which is read-only on a bootc image and
  will fail (or silently no-op in a confusing way). Set `DisableAppUpdate: true` via
  `distribution/policies.json` inside the install tree (enterprise policy mechanism,
  same one used by Firefox ESR deployments) so the browser doesn't attempt it. Updates
  instead flow through the normal mise-managed version pin.
- **Cross-checking against the distro's own binary packaging (AUR `*-bin` PKGBUILDs)
  is a fast way to confirm sha256s and discover packaging gotchas** (the `DisableAppUpdate`
  policy, the icon-symlink approach, and the `zen`-vs-`zen-bin` launcher split were all
  confirmed this way) — the actual upstream sha256sums for a given tag are reproducible
  and make good independent verification against a value computed by hand.
- **Native messaging works only because the browser is native.** The unsandboxed
  tarball spawns extension hosts itself. A Flatpak build of the same browser cannot,
  and needs `xdg-native-messaging-proxy` plus a per-app D-Bus grant and a pref:
  `docs/design/native-messaging-proxy.md` has the deferred plan and its security
  trade-off.

## Cursor Theme

Krytis uses the `Adwaita` cursor theme (size 24), set in `[input.cursor]` in `files/umbriel/input.toml`. No extra element is needed — `gnome-build-meta.bst:core/nautilus.bst` already pulls `sdk/adwaita-icon-theme.bst` transitively. Verify with `grep -r "adwaita-icon-theme" <gnome-build-meta-staged>/elements/core/nautilus.bst`.

### The compositor setting is not the whole story — XWayland and Flatpak each need their own fix

The compositor's cursor setting covers Wayland clients completely, because the compositor draws their
cursor itself. **X11 clients draw their own**, via libXcursor, which needs two separate
things to be true: the theme *name* in `XCURSOR_THEME`, and the theme *files* on its
search path. Krytis got the first right by accident and the second wrong in two places
(#949).

**A compositor's export stops at its own children.** niri set `XCURSOR_THEME`/`XCURSOR_SIZE`
from `cursor { }` for processes it spawned — verified by reading `/proc/<noctalia-pid>/environ`
on a live session (#949, before niri's removal). It did not push them into the systemd user manager or the D-Bus
activation environment:

```console
$ systemctl --user show-environment | grep -i xcursor   # before #949: nothing
```

So anything D-Bus- or systemd-activated got no theme name and fell back to libXcursor's
built-in core cursor. Fixed by adding both to `/usr/lib/environment.d/90-krytis-session.conf`
(`elements/config/greetd-config.bst`) — **which duplicates the values in
`files/umbriel/input.toml`'s `[input.cursor]`, and the two must be changed together.**

**Flatpak apps inherit the name but cannot find the theme.** Inside the sandbox:

| path | contents |
|---|---|
| `/usr/share/icons` (runtime) | `hicolor` only — the freedesktop runtime ships **no cursors** |
| `~/.icons`, `~/.local/share/icons` | empty / `hicolor`; `~` is the per-app data dir |
| `/run/host/share/icons/Adwaita/cursors` | the host's themes, bind-mounted by flatpak itself |

libXcursor searches the first three. The theme is in the fourth. Diagnosing this on a
live app is worth doing by hand, because the two halves fail differently — read
`/proc/<pid>/environ` of the *inner* process, not the `bwrap` one, whose environ is
empty:

```console
$ tr '\0' '\n' < /proc/<inner-pid>/environ | grep XCURSOR
XCURSOR_THEME=Adwaita      # inherited fine
XCURSOR_SIZE=24
                           # XCURSOR_PATH absent -> lookup fails
```

Steam is a good illustration: `steamwebhelper` *does* get an `XCURSOR_PATH` from
pressure-vessel, so the cursor is correct over part of the UI and wrong everywhere else.
Two processes, two answers, one app.

**`environment.d` cannot fix the Flatpak half — flatpak strips `XCURSOR_PATH`** from the
inherited environment while forwarding `XCURSOR_THEME`. Measured:

```console
$ XCURSOR_PATH=/usr/share/icons XCURSOR_THEME=Adwaita \
    flatpak run --command=sh com.valvesoftware.Steam -c 'echo "${XCURSOR_PATH:-<unset>} / $XCURSOR_THEME"'
<unset> / Adwaita
```

An override is the only mechanism, and `flatpak override --system` is the only safe way
to write one: `/var/lib/flatpak/overrides/global` is mutable and may already hold
operator entries, so writing the file directly — including via a tmpfiles.d `f+` line —
truncates them. `files/flatpak-preinstall/flatpak-cursor-path.sh` does the merge from a
boot-time oneshot.

**Shipping a different theme** means all three places: the theme files somewhere on the
path (`~/.local/share/icons/<Theme>` is already covered by the override), the name in
`cursor { }`, and the name in `90-krytis-session.conf`.

## Flatpak GTK apps only get noctalia's colours through an `xdg-config` grant

noctalia's `gtk3`/`gtk4` theme templates (`builtin.toml` `[templates.gtk3]`/`[templates.gtk4]`,
`/usr/share/noctalia/assets/templates/gtk/apply.sh`) write `~/.config/gtk-{3,4}.0/noctalia.css`
and append `@import url("noctalia.css");` to the `gtk.css` beside it. Native GTK apps
pick that up. Sandboxed ones didn't, and rendered stock Adwaita with the portal's system
accent (#1400):

- **GTK reads `$XDG_CONFIG_HOME/gtk-4.0/gtk.css`, and Flatpak remaps `$XDG_CONFIG_HOME`**
  to `~/.var/app/<id>/config`. That directory has no `gtk-4.0`.
- **`filesystems=host` doesn't fix it.** Loupe has `host`, sees `~/.config/gtk-4.0`
  just fine, and still renders stock colours, because nothing points GTK there.
- **Dark mode isn't the problem.** The Settings portal returns `color-scheme=1`
  inside the sandbox, and libadwaita reports `dark=True`. Only the palette is missing.

**The fix is `--filesystem=xdg-config/gtk-3.0:ro --filesystem=xdg-config/gtk-4.0:ro` on
the global override.** For an `xdg-config/<dir>` grant, flatpak also bind-mounts the host
directory onto `$XDG_CONFIG_HOME/<dir>` *inside the app's own config dir*. That
mirroring is what makes the relative `@import` resolve. Grant the directories, since the
`gtk.css` that holds the import and the `noctalia.css` it pulls in sit side by side.
`:ro` is enough: inside the sandbox, `touch` on the mirrored directory fails with "Read-only
file system". `files/flatpak-preinstall/flatpak-cursor-path.sh`
merges the grants in the same `flatpak override --system` call as `XCURSOR_PATH`. It
doesn't use a new unit, because every boot-time `flatpak --system` writer has to join
the #1371 ordering chain (`bst.md` § Flatpak Pre-install Service Pattern). It also keeps
the old unit name, because renaming an enabled unit strands its enablement on existing
installs.

**Verify with computed colours, not a screenshot.** Umbriel has no screenshot action.
Read the colours from a libadwaita probe run inside the app's sandbox (GNOME Platform
ships `python3` and PyGObject):

```sh
flatpak run --command=python3 org.gnome.Loupe -c '
import gi; gi.require_version("Gtk","4.0"); gi.require_version("Adw","1")
from gi.repository import Gtk, Adw, GLib
def act(app):
    w = Adw.ApplicationWindow(application=app); l = Gtk.Label(label="x"); l.add_css_class("accent")
    w.set_content(l); w.present()
    GLib.timeout_add(800, lambda: (print(l.get_color().to_string()), app.quit()))
a = Adw.Application(application_id="org.gnome.Loupe.Probe"); a.connect("activate", act); a.run(None)'
```

Measured 2026-10-23: the `.accent` label printed `rgb(234,154,151)`, which is the
`accent_color` `#ea9a97` from `noctalia.css`, with the grant, and the portal's stock blue
without it. A probe launched from
an environment without `DBUS_SESSION_BUS_ADDRESS` fails differently: libadwaita logs
"Settings portal not found: Cannot autolaunch D-Bus without X11 $DISPLAY" and falls back
to *light* mode. That is a broken probe, not a theming bug.

**Coverage.** libadwaita/GTK4 apps are covered. GTK3 apps should be too, because
noctalia's GTK3 CSS targets adw-gtk3, and Flatpak resolves that through the
`org.gtk.Gtk3theme.adw-gtk3{,-dark}` runtime extensions. It hasn't been probed. Electron
and other non-GTK apps ignore `gtk.css`. Qt Flatpaks can't use the `qt` template either,
since the runtimes ship no qt6ct. KDE-runtime apps would need a separate
`xdg-config/kdeglobals:ro` grant for the `kcolorscheme` template. To leave one app
unthemed, run `flatpak override --user --nofilesystem=xdg-config/gtk-4.0 <app-id>`, and
the same for `gtk-3.0`. `mise run boot-test` asserts both grants and `XCURSOR_PATH` in
`/var/lib/flatpak/overrides/global`.

## Sandboxed apps can't reach the clipboard through Xwayland without an X11 window in focus

Password managers built on Electron (Proton Pass, Bitwarden) copy with the Rust `arboard`
crate, not Electron's clipboard. On Wayland, arboard uses the `wlr`/`ext` data-control
protocols. Compositors withhold those from clients flagged as sandboxed through
`security-context-v1`, so a Flatpak build shows its "copied" toast and the clipboard keeps
its old contents. Flathub's usual fix is to grant `--socket=x11` so arboard writes the X11
clipboard instead, but that only reaches Wayland apps if the Xwayland bridge passes it
on. The bridge krytis ships doesn't do that while a Wayland window has focus (niri's
xwayland-satellite, removed in #1567, didn't either; `docs/design/proton-pass-flatpak.md`):

- **Umbriel / wlroots Xwayland:** `xwayland/selection/incoming.c` returns early when no
  Xwayland surface has focus. The primary selection isn't gated, so middle-click paste may
  still work.

So the X11-socket fix works only when the app's own window is on X11:
`flatpak override --env=XDG_SESSION_TYPE=x11 <app-id>` for Electron ≥ 38.2. This is from
reading the source on 2026-10-15, not from a run; `docs/design/proton-pass-flatpak.md` has
the citations and the test matrix. It's why native `desktop/proton-pass.bst` stays.

## Command-line clipboard tools use data-control, and only host clients get it

`wl-copy` and `wl-paste` (`gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/wl-clipboard.bst`,
in `stacks/desktop.bst` since #1961) read and set the clipboard through the `ext`/`wlr`
data-control protocols when the compositor offers them, so they work from a terminal with no
surface of their own in focus. Umbriel creates both managers (`src/server/server.cpp`) and
gives them to every unsandboxed client. A sandboxed client gets them only through a
`[[security_context_rule]]` with `allow_globals` ([umbriel's security docs](https://github.com/noctalia-dev/umbriel/blob/main/docs/user/security.md),
as of 2026-12-08). That is the same gate that breaks arboard in Flatpaks (§ above).

A clipboard tool can be tested without a session or VM against a headless Umbriel, run the
way `mise run compositor-smoke` runs it: `podman run --device /dev/dri`,
`WLR_BACKENDS=headless`, and `umbriel -c <empty file> -s <probe script>`, where the probe
writes its results to a file. Check the compositor's exit (0 or 124 from `timeout`) apart from
the probe's results, and match each result as a whole line (`grep -qx text=hi`), so an empty
paste can't pass. The #1961 plan (archived under `docs/plans/done/` once merged) has the
full command, which also checks `--list-types` and a PNG byte comparison.

## Wine games lock the pointer to their window on umbriel: set `GrabPointer=N`

World of Warcraft and Hearthstone under Faugus keep the pointer inside their window on
umbriel in windowed fullscreen; the same games under niri (removed in #1567) didn't. The game calls Windows
`ClipCursor`, Wine turns that into a `zwp_pointer_constraints_v1.confine_pointer` request,
and umbriel enforces it:

- **Wine Wayland driver:** `WAYLAND_ClipCursor` → `wayland_pointer_update_constraint`
  confines to the clip rect (`dlls/winewayland.drv/wayland_pointer.c`).
- **Wine X11 driver:** `grab_clipping_window` maps an InputOnly clip window and calls
  `XGrabPointer` with `confine_to` (`dlls/winex11.drv/mouse.c`). Xwayland's
  `xwl_cursor_confined_to` finds the toplevel that clip window covers and confines to it
  (`hw/xwayland/xwayland-screen.c`).
- **umbriel** activates any client constraint on the surface under the pointer
  (`src/input/cursor_constraint.cpp`, `updateConstraintForSurface`). The
  `confine_pointer` window rule can't switch that off: `false` only drops umbriel's own
  rule-based confinement.

Why niri didn't lock was never found. xwayland-satellite does forward the X11 path: a
`WAYLAND_DEBUG=1` satellite on a spare display, driven by a script doing Wine's clip-window
grab, sent `confine_pointer` on to niri (2026-10-24). niri 26.04 implements confinement
(`src/input/mod.rs`), so [INFERENCE] a game on the Wayland driver would be confined under
niri too.

**The fix is in the Wine prefix, not the compositor.** win32u reads `GrabPointer`, and when
it is false `process_wine_clipcursor` returns before calling the display driver
(`dlls/win32u/input.c`, read in `dlls/win32u/sysparams.c`). No confine request goes out with
either driver. The key still sits under `X11 Driver` for historical reasons:

```
HKCU\Software\Wine\AppDefaults\Wow.exe\X11 Driver          GrabPointer = "N"
HKCU\Software\Wine\AppDefaults\Hearthstone.exe\X11 Driver  GrabPointer = "N"
```

Drop `AppDefaults\<exe>\` to cover the whole prefix. A process keeps the value it read at
startup, so restart the game. Verified on 2026-10-24 on umbriel `8449975` with
Proton-CachyOS `cachyos-11.0-20261015-slr` (its `win32u.so` carries the `GrabPointer`
string): with both games on the Wayland driver the pointer leaves the window freely. The
Wine paths above are `master` on that date.

## WoW camera rotation can run away on native Wayland: reset raw input

World of Warcraft Forever under Faugus can intermittently keep turning the camera in
the direction of the last mouse movement. On 2026-11-07 the same live prefix reproduced
it under native Wine Wayland on both umbriel and niri, but not under Xwayland. Resetting
WoW's raw-input CVar stopped the observed recurrence without restarting the game:

```text
/console rawMouseEnable 0
/console rawMouseEnable 1
```

Enter the commands separately. A clean game exit normally writes the final value to
`_forever_/WTF/Config.wtf`; its absence while WoW is still running does not show that the
live command failed. This was verified with Proton-CachyOS
`cachyos-11.0-20261015-slr`, with `PROTON_ENABLE_WAYLAND=1`, `winewayland.drv` forced
on, and `winex11.drv` disabled.

The native-Wayland-only trigger is bounded but its exact cause is not yet proven. Wine
commit [`4083c839`](https://gitlab.winehq.org/wine/wine/-/commit/4083c839ea1b1de50dfaed1a97be6572c5268c19)
uses `wp_pointer_warp_v1` for `SetCursorPos` when the compositor advertises it; otherwise
Wine retains the older lock/position-hint fallback, which that commit says has subtle side
effects. As of 2026-11-07, [niri #3988](https://github.com/niri-wm/niri/issues/3988) and
[Umbriel #736](https://github.com/noctalia-dev/umbriel/issues/736) were open for adding
that protocol. Umbriel commit `e0da106` creates relative-pointer and pointer-constraint
globals in Umbriel's `src/server/server.cpp`, but no pointer-warp global. Both compositors
therefore leave this Wine version on the fallback. That matches
the compositor-independent reproduction, but no `WAYLAND_DEBUG` trace captured an event
that ran away, so treat the CVar reset as the first native-Wayland test rather than proof
of a compositor or Wine defect.

Two things that cost time:

- **Check which driver the game is really on.** A Faugus entry's launch-argument
  `PROTON_ENABLE_WAYLAND=0` overrides Faugus's global "Wayland driver" toggle, and games
  started from the Battle.net launcher inherit Battle.net's environment. Read it from the
  game itself: `tr '\0' '\n' < /proc/<pid>/environ | grep PROTON_ENABLE_WAYLAND`.
- **Editing a running prefix's registry.** Faugus runs Wine in a pressure-vessel container
  whose private `/tmp` holds the wineserver socket, so a host-side `wine reg` would start a
  second wineserver on the same prefix. Join the container's namespaces instead. This works
  as the user, without root, and reuses the running wineserver:

  ```shell
  nsenter -t "$(pgrep -x wineserver)" -U -m --preserve-credentials -- \
    env WINEPREFIX="$HOME/Faugus/battlenet/pfx" WINEDEBUG=-all \
    "$HOME/.local/share/Steam/compatibilitytools.d/Proton-CachyOS Latest/files/bin/wine" \
    reg add 'HKCU\Software\Wine\AppDefaults\Wow.exe\X11 Driver' /v GrabPointer /t REG_SZ /d N /f
  ```

## `mise lint` alone does not rebuild the image

`mise lint` just runs `bootc container lint`
against whatever `localhost/krytis-input:latest` already exists in local podman storage,
which may be stale from a previous branch/session. To actually verify a source change
landed, run `mise build` (generate-image-version + load-image + lint) or at minimum
`mise run load-image` before `mise lint`.

## xdg-desktop-portal routing

Two kinds of file, easy to confuse:

- **Backend descriptors** — `/usr/share/xdg-desktop-portal/portals/<backend>.portal`, a
  `[portal]` group with `DBusName=`, `Interfaces=` and (legacy) `UseIn=`. It says what a
  backend *can* serve; it routes nothing.
- **Routing** — `<desktop>-portals.conf` (or plain `portals.conf`) with a `[preferred]`
  group: `default=` plus optional per-interface keys
  (`org.freedesktop.impl.portal.<Iface>=<backend>;…`).

Lookup order (portals.conf(5)), highest precedence first: `~/.config/xdg-desktop-portal`,
`$XDG_CONFIG_DIRS/xdg-desktop-portal` (i.e. `/etc/xdg/xdg-desktop-portal`), then
`/usr/share/xdg-desktop-portal`. In each directory `<desktop>-portals.conf` is tried before
`portals.conf`; the desktop name is lowercased (measured: `XDG_CURRENT_DESKTOP=Umbriel` logs
`Using portal configuration file '…/umbriel-portals.conf' for desktop 'umbriel'`).

**xdp falls through config files per interface.** portals.conf(5) does not document this;
it is implementation behaviour — `src/xdp-portal-config.c::xdp_portal_config_find` in
flatpak/xdg-desktop-portal at tag `1.22.1`. Walking the loaded configs from highest
precedence down, in each one:

1. `none` for the interface (or for `default`, if the interface has no key) → stop, no backend.
2. The interface's own key names an installed backend that implements it → use that backend.
3. `default` names one → use that backend.
4. Otherwise, try the next config file.

So an override can be a one-key delta file (no `default=` needed); everything else keeps
coming from the lower file. Two traps:

- `none` anywhere in a value list means none (`portal_config_interface_prefers_none` is a
  `g_strv_contains`): `Screenshot=umbriel;none` is always none. portals.conf cannot express
  "this backend or nothing".
- A higher file's `default=` captures every interface its listed backends implement; the
  lower file is only consulted for interfaces none of them implement.

**Who ships what in krytis:**

| File | Element |
|---|---|
| `/usr/share/…/umbriel-portals.conf` | `desktop/xdg-desktop-portal-umbriel.bst` (umbriel upstream) |
| `/etc/xdg/xdg-desktop-portal/umbriel-portals.conf` | `config/xdg-desktop-portal-routing.bst` (krytis, from `files/xdg-desktop-portal/`) |
| `portals/gnome.portal` | gnome-build-meta core-deps (xdg-desktop-portal-gnome). xdg-desktop-portal-gtk and its `gtk.portal` left the image in #1889 |
| `portals/gtk4.portal` | `desktop/xdg-desktop-portal-gtk4.bst`, krytis-written: four interfaces, not upstream's file (§ A feature-limited backend needs its own `.portal`) |
| `portals/umbriel.portal` | `desktop/xdg-desktop-portal-umbriel.bst` |
| `portals/oo7-portal.portal` | `gnome-build-meta.bst:core-deps/oo7-portal.bst` |

**krytis's routing file** lives in `files/xdg-desktop-portal/`. (A second one,
`niri-portals.conf`, went with niri in #1567.) The routing value is the `.portal` file's
basename (`oo7-portal`), not its `DBusName`.

- **`umbriel-portals.conf` is a full routing file**: `default=umbriel;gnome;gtk4;` (#1029, #1889)
  shadows upstream's `default=umbriel;gtk` for everything umbriel, gnome or gtk4 implements.
  Inhibit and Email reach gtk4 through `default=`.
  Pins: `Access=gtk4` and `Notification=gtk4`, `none` for Background,
  RemoteDesktop, Clipboard and Wallpaper, and `Secret=oo7-portal` (#1028). InputCapture and
  GlobalShortcuts fall through `default=` to Umbriel's own backend. Why each pin:
  *xdp-gnome outside GNOME* below.

Measured on a probe image: with the krytis files removed, Secret resolves to none
even though `oo7-portal.portal` says `UseIn=gnome` — xdp only consults `UseIn`
when no portals.conf is loaded.

**xdp-gnome outside GNOME.** Declaring an interface in `gnome.portal` doesn't mean xdp-gnome
can serve it without gnome-shell. Read from xdp-gnome `a4f6ed6` (2026-09-19) with
`grep '"org.gnome.Shell\|"org.gnome.Mutter' src/*.c`:

| Interface | xdp-gnome needs | Under Umbriel |
|---|---|---|
| Settings, Lockdown | gsettings only | works; noctalia writes `org.gnome.desktop.interface color-scheme` itself (`src/app/application_services.cpp:134` at the `91c8c02` pin) |
| AppChooser, Usb, FileChooser, Print, Account, DynamicLauncher | no shell calls; FileChooser forwards to `org.gnome.Nautilus` (`src/filechooser.c`) | works; FileChooser is routed to Luciole first (#1845), with xdp-gnome as its fallback |
| Wallpaper | writes `org.gnome.desktop.background` | silent no-op: noctalia never reads that key (no `org.gnome.desktop.background`/`picture-uri` in the `kitten-lily/noctalia` pin `91c8c02`, checked 2026-10-12) → `none` |
| Access | own GTK4 dialog only with a resolvable parent, else `AccessDialog` on `org.gnome.Shell` (`src/access.c`) | pinned to gtk4 (xdp-gtk until #1889) |
| Notification | `org.gtk.Notifications` (`src/notification.c:158`), gnome-shell only | pinned to gtk4 (xdp-gtk until #1889); both use `org.freedesktop.Notifications`, which noctalia owns |
| Background | `org.gnome.Shell.Introspect` (`src/background.c:372`) | `none` (niri served it; lost with niri, #1567) |
| GlobalShortcuts | `org.gnome.Shell` shortcuts provider (`src/globalshortcuts.c:1201`) | works through Umbriel's own portal backend and the private `umbriel-global-shortcuts-v1` protocol (#1055); no `org.gnome.Shell` involved |
| RemoteDesktop, Clipboard | `org.gnome.Mutter.RemoteDesktop`; Clipboard rides RemoteDesktop sessions | `none` |
| InputCapture | `org.gnome.Mutter.InputCapture` | works through Umbriel's own portal backend and `umbriel-input-capture-v1`; no Mutter service involved |

Routing a shell-dependent interface to gnome doesn't make it work: the app gets a dialog or
a session that fails at call time, and can't detect that up front. `none` makes it visibly
unsupported. Supporting facts:

- **Umbriel provides no `org.gnome.Shell`/`org.gnome.Mutter` names**: none appear at the
  `679f4fb` pin (tarball grep, 2026-11-01). Its own portal backend instead declares
  InputCapture (`umbriel-input-capture-v1` plus libei) and GlobalShortcuts (private
  `umbriel-global-shortcuts-v1`, xdg-desktop-portal-umbriel `baa83d0` / umbriel `d132933`,
  both 2026-11-17), so those route directly to `umbriel`. Recheck the remaining
  shell-dependent gaps on Umbriel bumps that touch D-Bus or portal interfaces.
- **An `umbriel.portal` interface can need the compositor too, and routing can't show
  it.** GlobalShortcuts in xdg-desktop-portal-umbriel is only a bridge: it binds
  `umbriel_global_shortcuts_manager_v1` (version 1), which umbriel itself serves. On an
  umbriel pin older than `759695f6d6` ("add private Wayland bridge", 2026-11-16) the
  portal still declares GlobalShortcuts, `portal-routing-check` still passes, and every
  request fails at call time (xdg-desktop-portal-umbriel `README.md` § Global shortcuts).
  So bump `desktop/umbriel.bst` and `desktop/xdg-desktop-portal-umbriel.bst` together when
  the portal gains a compositor-backed interface, and confirm on the booted image that
  `umbriel global-shortcuts --json` answers (the subcommand arrived with the bridge).
  Approval is a physical-keyboard panel inside umbriel; per-app overrides live in
  umbriel's TOML under `[global_shortcuts."<app-id>"]`.
- **xdp-gnome starts without Mutter.** libgxdp `gxdp_wayland_init` (`df896e34`, the revision
  xdp-gnome's wrap pins) falls back to plain GTK Wayland with the warning "Compositor
  service channel missing, portal dialogs may misbehave" when
  `org.gnome.Mutter.ServiceChannel` is absent, so routing to gnome under Umbriel doesn't
  take the backend down.
- **Umbriel parents portal dialogs itself**: umbriel#214 (`936fb9c562`, centring over the
  parent, xdg-foreign) and umbriel#215 (`b24a1b4`, modal attach: shade the parent and follow
  it) are both in the `2339fc3` pin and later.
- **Nobody upstream tracks the remaining Umbriel `none` interfaces** (RemoteDesktop,
  Clipboard, Background, Wallpaper; issue/PR search of both noctalia-dev repos as of
  2026-11-17). umbriel's `SCOPE.md` leaves wallpaper to the shell. The owner accepted
  Background and Wallpaper as gaps (§ Umbriel is the default session (#1566)); #1055
  tracks the rest.
- **`mise run umbriel-portal-smoke` proves Settings works under Umbriel** (#1029). It runs
  umbriel with `WLR_BACKENDS=headless` and `--device /dev/dri` (as
  `mise run compositor-smoke` does), then xdp under `XDG_CURRENT_DESKTOP=Umbriel`, all in
  one `dbus-run-session`. `gsettings set org.gnome.desktop.interface color-scheme
  default|prefer-light|prefer-dark` reads back 0/2/1
  through `org.freedesktop.portal.Settings.ReadOne org.freedesktop.appearance color-scheme`,
  with a `SettingChanged` signal each time. Pass `XDG_RUNTIME_DIR`, `HOME` and
  `XDG_CURRENT_DESKTOP` as `podman run -e`, and push `WAYLAND_DISPLAY` with
  `dbus-update-activation-environment` once the socket exists. Backends are D-Bus-activated
  and only get the bus's environment, so variables exported inside the script are lost:
  `xdg-desktop-portal-umbriel` then exits with `XDG_RUNTIME_DIR is invalid`.
- **`mise run gtk4-portal-smoke` proves the gtk4 backend on the wire** (#1889), on every
  `desktop/xdg-desktop-portal-gtk4.bst` bump. Same container setup, then one Python/Gio
  helper fakes `org.freedesktop.Notifications`, `org.freedesktop.ScreenSaver` and an
  `org.freedesktop.Application`, and calls the impl interfaces on
  `org.freedesktop.impl.portal.desktop.gtk4` directly. Two things it has to get right: make
  every impl call over **one connection that stays open**, because the backend cancels an
  Inhibit request when its caller disconnects, so `gdbus call` one-shots cancel their own
  requests; and make the calls **asynchronously while spinning the main loop**, because
  `AddNotification` waits on the fake's `Notify` and a blocking call from the same thread
  would deadlock. A plain notification button is reported to the server under its own
  action name and comes back as portal `ActionInvoked`; an `app.`-prefixed one becomes
  `org.freedesktop.Application.ActivateAction` on the app with the prefix stripped and no
  signal. The backend's release profile is `panic = "abort"`, so the Inhibit cases also check
  that the gtk4 name keeps one owner when `org.freedesktop.ScreenSaver` is missing or drops.
  A parentless `AccessDialog` (the case xdp-gnome fails without `org.gnome.Shell`) is
  checked headlessly through `umbriel windows`: a new window must appear and the call stay
  pending, and `Request.Close` must answer `2`. Nobody can click Allow in a headless run, so
  the grant path stays a live check (#1928).
- **Live checks through the portal frontend** (#1928, the commands and outputs are in its
  2026-12-10 comment). Three things to know when you drive them from a script in a logged-in
  session:
  - **A frontend method that returns a Request needs a client that stays connected.** For
    example `FileChooser.OpenFile` and `Print.PreparePrint`. xdp closes the request when its
    caller leaves the bus. `gdbus call` gets the handle back, exits, and no dialog ever
    appears. Subscribe to `org.freedesktop.portal.Request.Response` on the handle (pass a
    `handle_token`) and keep the main loop running until it fires.
  - **A host process has no app id unless it registers one.** Call
    `org.freedesktop.host.portal.Registry.Register` first, with a matching `.desktop` file
    in `~/.local/share/applications`. Otherwise an `app.` notification button has no app for
    the gtk4 backend to send `ActivateAction` to.
  - **A real sandbox without a suitable app.** Run the same script as
    `flatpak run --filesystem=<dir>:ro --command=python3 <app-id> <dir>/script.py`, using an
    app whose runtime ships PyGObject. GNOME runtime apps such as `org.gnome.Calculator` do.
    The caller is then sandboxed with that app id, and it can own the app's bus name to
    receive `ActivateAction` at `/<app/id/as/path>`. As of 2026-12-10, no installed Flatpak
    that notifies through the portal on melog added buttons you could trigger easily. The
    only one was GNOME Boxes, on "box installed" while unfocused.

**Resolving routing headlessly** — no session, GPU, seat or root needed:

```shell
podman run --rm -e XDG_CURRENT_DESKTOP=Umbriel --entrypoint sh localhost/krytis:latest -c \
  'dbus-run-session -- sh -c "/usr/libexec/xdg-desktop-portal --verbose & \
   gdbus wait --session --timeout 60 org.freedesktop.portal.Desktop; kill \$!" 2>&1'
```

xdp logs `Using portal configuration file '<path>' for desktop '<d>'` per config loaded,
then `Using <backend>.portal for org.freedesktop.impl.portal.<Iface> (…)` for each
interface it can serve — that line *is* the routing decision. An interface with no backend
logs `Found '<x>' in configuration for …` but no `Using` line. Backends fail to activate in
the container, and that is harmless for routing, but it is not free. xdp registers the
portals one by one, and each registration activates its backend *synchronously* before the
next `Using` line is written. Each activation of a GTK backend such as xdp-gnome spawns a
process that dies with `cannot open display`. On an idle host the whole run takes ~1 s. With a build and
a QEMU guest running, it once took more than 4 s.

**End the probe on xdp's bus name, not on a clock.** xdp registers every portal in its
bus-acquired handler and requests `org.freedesktop.portal.Desktop` only after that
(`src/xdp-main.c`, xdg-desktop-portal 1.22.1). Owning the name therefore means every `Using`
line is out: `gdbus wait --session --timeout <s> org.freedesktop.portal.Desktop` returns at
that moment. The task used a fixed `timeout 4` until 2026-11-02. On a loaded host the cut-off
output showed Umbriel with `0 of 21 interface(s) served` and sixteen `MISMATCH` lines. Every
one of them was false, and re-running on the same image passed.

**`mise run portal-routing-check`** runs that resolution for `Umbriel` in one
container and compares every interface against the EXPECTED table in
`mise/tasks/portal-routing-check`. It fails on a backend change, an interface no row
classifies, any `Error loading …` warning, a desktop with no routing file loaded, an
`/etc/xdg` key whose removal changes nothing because the same file's `default=` or the
upstream `/usr/share` file already resolves it that way (`REDUNDANT`: delete the key), and
an Umbriel `none` pin for an interface `umbriel.portal` now declares (`STALE NONE`: drop
the pin; `OWN_BACKEND` in the task). A probe whose xdp never owns its name within the
60 s ceiling fails as `NOT READY`, and nothing is compared. It runs at the end of
`mise run build`. A deliberate routing change edits the EXPECTED rows in the same commit.

**Guarding a `none` pin.** A `none` pin keeps the interface at `none` whatever gets
installed, so the EXPECTED table alone stays green when the pin goes stale. Check for that
where the gap can show up. A new interface in a backend's `.portal` file is machine-readable,
which is how `STALE NONE` works. A compositor that gains a D-Bus service instead (as niri
could, before #1567) is not machine-readable, so such a pin would be a manual check on every
compositor bump.

### krytis's `default=` hides upstream's per-interface keys (Luciole's FileChooser)

Step 3 above stops the walk at the first file whose `default=` names a backend that implements the interface. Krytis's `/etc/xdg/xdg-desktop-portal/umbriel-portals.conf` sets `default=umbriel;gnome;gtk4`, so upstream's `/usr/share` file is never consulted for any interface umbriel, gnome or gtk4 implements, **including keys upstream adds later**. Upstream xdg-desktop-portal-umbriel ships `org.freedesktop.impl.portal.FileChooser=luciole;gtk` ("Luciole's chooser when it is installed", in its `data/umbriel-portals.conf` at `116e948`). Installing `desktop/luciole.bst` (#1649) alone left Open/Save under Umbriel on `gnome`. Making Luciole the default (#1845) added an explicit `FileChooser=luciole;gnome;` key to the krytis file and changed the check's row to `luciole` in the same commit. Removing that key returns FileChooser to `gnome` through `default=`, so the check's redundancy rule keeps it from going stale.

**On a xdp-umbriel bump, diff upstream's `umbriel-portals.conf`.** A new per-interface key there is silently overridden here, which `portal-routing-check` can't flag, because the resolved routing doesn't change.

### A feature-limited backend needs its own `.portal` (#1889)

Upstream xdg-desktop-portal-gtk4's `data/gtk4.portal` declares all 13 interfaces whatever
cargo features are built (checked at `v1.7.1`). krytis builds only Access, Notification,
Inhibit and Email, so with upstream's file `default=umbriel;gnome;gtk4` would route every
other interface gnome doesn't implement to a binary that doesn't export it, and xdp would only
find out at call time. `desktop/xdg-desktop-portal-gtk4.bst` overwrites the file with the
four interfaces, and first fails the build if upstream renames the D-Bus name or the binary,
since xdp only warns about a descriptor pointing at nothing. Compare the `Interfaces=` line
for equality, not as a subset: `portal-routing-check` only flags interfaces missing from its
table, so an extra one gnome already serves would slip through.

### A `.portal` file without `[portal]` is silently skipped

xdp only parses `portals/*.portal` as descriptors. One without a `[portal]` group is
skipped with nothing but a warning:
`Error loading /usr/share/xdg-desktop-portal/portals/<x>.portal: Key file does not have group "portal"`.
That is how krytis's `config/xdg-portals.bst` — `portals/niri.portal` holding a
`[preferred]` routing block — sat dead from June 2026 until #1027 deleted it. Measured:
niri's routing was identical with and without it. `portal-routing-check` now fails on that
warning.

### Experimental portals: a case-sensitive flag and a hard-coded handler

xdg-desktop-portal 23.0 (unreleased `main` as of 2026-11-20) adds *experimental* portals
(`org.freedesktop.portal.experimental.<Name>`, e.g. Credential from #1889). They have three traps
(read from flatpak/xdg-desktop-portal `3152e60`, 2026-11-20, for #1573):

- **They start only when named in `XDG_DESKTOP_PORTAL_ENABLE_EXPERIMENTAL`, and the match is
  exact.** `xdp_context_is_experimental_portal_enabled` is a `g_hash_table_contains` on the
  comma-split value (`desktop-portal/xdp-context.c`), checked against `"Credential"`.
  credentialsd's own `BUILDING.md` says `=credential`, which enables nothing and logs nothing.
  Verify with the portal's `Enabling experimental Credential portal` info line, or by
  introspecting `/org/freedesktop/portal/desktop`.
- **Not every backend is routed.** Credential has a UI backend
  (`impl.portal.experimental.Credential`, chosen through `.portal` + `portals.conf` as usual)
  *and* a new `handler` interface, whose D-Bus name is compiled in
  (`CREDENTIALSD_HANDLER_DBUS_NAME`, `desktop-portal/credential.c`). Routing can't swap the
  handler.
- **Route `experimental.*` interfaces explicitly.** No backend in krytis's `default=` list
  implements them, so the lookup falls through every file (§ above). Write the per-interface
  key.

Plan: `docs/plans/2026-11-20-credentialsd.md`.

## Camera Stack

libcamera + PipeWire + WirePlumber are wired in `stacks/desktop.bst`. Key facts:

- `freedesktop-sdk.bst:components/pipewire-daemon.bst` is built with `-Dlibcamera=enabled` inside
  `pipewire-base.bst`, so the `spa-0.2/libcamera` SPA node ships with the daemon — no separate
  "pipewire-libcamera" element exists; it is part of the daemon split-rules.
- `freedesktop-sdk.bst:vm/config/pipewire.bst` installs the user-preset enabling `pipewire.socket`
  and `pipewire-pulse.socket`; without it the daemon does not start on login.
- `wireplumber.bst` is the required session manager — pipewire-daemon alone does not route streams.
- The xdg-desktop-portal camera portal is built into `xdg-desktop-portal` base (already in stack);
  no separate portal element needed.
- **v4l2loopback** (virtual V4L2 device kernel module) is not packaged and is not tracked by
  an open issue: #86 ("Add camera support stack") shipped the libcamera/PipeWire half and
  closed 2026-06-23 without it. It is out-of-tree, and CachyOS publishes no prebuilt package
  for it: as of 2026-10-13, `cachyos-v3.db` carries prebuilt modules only for `nvidia-open`,
  `r8125` and `zfs`. Adding it means building against the matching `linux-cachyos-headers`
  package, the route #1224 plans for OpenRazer. File a fresh issue rather than reopening #86.

Diagnostic:
```bash
# Verify PipeWire is running
systemctl --user status pipewire.socket pipewire.service wireplumber.service

# List camera devices seen by libcamera
cam --list

# Check spa-0.2/libcamera plugin is present
find /usr/lib -path '*/spa-0.2/libcamera*'
```

## Checking CJK fallback

The desktop stack uses `freedesktop-sdk.bst:components/noto-cjk.bst` for
Noto Sans and Serif CJK and the regional preferences in `65-noto-cjk.conf`.
Check coverage with `fc-list :lang=ja family` and repeat for `ko`, `zh-cn`
and `zh-tw`. For a missing character, query its code point directly, e.g.
`fc-list :charset=30d8 family` for ヘ. A plain `fc-match sans-serif` can
return a Latin font even when no installed font covers the character.

## Fontconfig: fc-cache in the OCI Build

**Do NOT run `fc-cache` in `stack.bst` integration commands.**

BST integration commands in a `kind: stack` element run when the stack is staged inside a compose element (e.g., `runtime.bst`). In practice, fc-cache invoked there produces an incomplete cache — some font directories are missed. Root cause is timing/ordering of when font artifacts are fully staged vs. when integration commands fire.

**Correct approach:** run `fc-cache` in `oci/krytis/image.bst` (kind: script), after all other sysroot operations, using `FONTCONFIG_SYSROOT` to target the assembled layer:

```yaml
# In build-depends:
- freedesktop-sdk.bst:components/fontconfig.bst

# In commands (after ldconfig):
- FONTCONFIG_SYSROOT=/layer fc-cache -f
```

`FONTCONFIG_SYSROOT` makes fc-cache:
1. Read `/layer/etc/fonts/fonts.conf` (not the build host's)
2. Scan `/layer/usr/share/fonts/` and all subdirs
3. Write cache to `/layer/usr/lib/fontconfig/cache/`

Requires fontconfig ≥ 2.13.95. fdsdk ships 2.14+ so this is safe.

**Symptom of the broken approach:** fonts present at `/usr/share/fonts/{dejavu,Adwaita}/` but absent from `fc-list` and font pickers on first boot. Manual `fc-cache` on the booted image appears to fix it — but `/usr` is immutable in bootc, so fontconfig falls back to writing the user cache at `~/.cache/fontconfig/` instead.

## Fontconfig: conf.avail vs conf.d

`fontconfig` only loads conf files that are either **directly in** `/etc/fonts/conf.d/` or **symlinked there**. Files in `conf.avail/` are inert until activated.

`symbols-nerd-font.bst` installs the alias conf to both:
- `/usr/share/fontconfig/conf.avail/10-nerd-font-symbols.conf` (canonical location)
- `/etc/fonts/conf.d/10-nerd-font-symbols.conf` → symlink to the above (activates it)

**Pitfall:** Installing only to `conf.avail` means all `<alias>` rules (including the Symbols Nerd Font fallback for MonoLisaCode and all other families) are silently ignored. Nerd Font glyphs render as `?` even though the font and config are both present.

**Pattern for any new fontconfig conf in a BST element:**
```yaml
- |
    install -Dm644 my.conf \
      "%{install-root}%{datadir}/fontconfig/conf.avail/my.conf"
- |
    mkdir -p "%{install-root}%{sysconfdir}/fonts/conf.d"
    ln -s "%{datadir}/fontconfig/conf.avail/my.conf" \
      "%{install-root}%{sysconfdir}/fonts/conf.d/my.conf"
```

### Variable font families have distinct fontconfig family names

A variable-weight font (`MonoLisaCode Variable`) registers under a **different family name** from its static-weight counterparts (`MonoLisaCode`, `MonoLisaCode Bold`, etc.). Each distinct family name needs its own `<alias>` block in the Nerd Font fallback conf.

Without a separate alias for `MonoLisaCode Variable`, Nerd Font glyphs render as `?` when the terminal is configured to use the variable family — even though the alias for `MonoLisaCode` exists and the font itself is present.

Add one `<alias>` block per distinct family name:
```xml
<alias binding="same">
  <family>MonoLisaCode Variable</family>
  <prefer><family>Symbols Nerd Font Mono</family></prefer>
</alias>
```

The variable family name can be found with `fc-list | grep -i "monolisa"` on the booted image.

### Apps with a fixed symbol-family list need that family installed

Fontconfig's charset fallback finds any installed font that covers a codepoint, but some
renderers skip it for script-less symbols. Rex Rune's `rune-text` serves those only from a
fixed list: DejaVu Sans, Noto Sans, Noto Sans Symbols 2, Noto Sans Symbols, DejaVu Sans Mono
and Noto Color Emoji. U+23F5 (⏵, in Claude Code's status line) was tofu there although Adwaita
Mono covers it, because Adwaita Mono isn't on the list. krytis ships
`desktop/noto-sans-symbols2.bst` for that reason (#1950). Before blaming an app, check which
installed families cover the codepoint:

```shell
fc-list ':charset=23f5' family
```

If the covering families are all missing from the app's list, the fix is a font the app
asks for by name, not a fontconfig alias.

## Diagnostic Commands (run on the booted image)

```bash
# Check which DRM devices are present
ls -la /dev/dri/

# Greeter compositor log (all past sessions)
cat /var/log/noctalia-greeter.log

# Current greetd service status and environment
systemctl show greetd.service | grep Environment
journalctl -u greetd --boot

# Verify Vulkan ICD symlink is in place (compat-vulkan-link)
ls -la /usr/share/vulkan/icd.d/

# Check Vulkan ICD files (original fdsdk path)
find /usr/lib -name '*radeon*icd*.json' 2>/dev/null

# Verify session environment vars are set
grep -E 'GSK_RENDERER|SDL_VIDEODRIVER|MESA_LOADER' /etc/environment
```

## Dead Keys / Compose Sequences in GTK4 Apps

**Symptom:** dead key + space does not produce the character (e.g. `dead_grave` + space → nothing, or the compose sequence is ignored).

**Root cause:** GTK4 on Wayland defaults to the IBus input method module. With IBus absent, the IM module initialization fails silently and compose sequences are never processed.

**Fix:** set `GTK_IM_MODULE=simple`. krytis sets it in two places: `environment.d/90-krytis-session.conf` (`elements/config/greetd-config.bst`) for the user manager, and `files/umbriel/config.toml`'s `[environment]` for the compositor's own children. The `simple` IM module uses GDK's built-in xkbcommon compose handling, which correctly processes compose tables from `/usr/share/X11/locale/<locale>/Compose`.

```toml
[environment]
GTK_IM_MODULE = "simple"
```

**Note:** the compose table lookup uses `LANG` / `LC_CTYPE`. `en_US.UTF-8/Compose` has 258 `dead_grave` entries; `C/Compose` has 0 — so if LANG is unset, compose still won't work even with `GTK_IM_MODULE=simple`. Ensure LANG is set system-wide (e.g. via `/etc/locale.conf` or `environment.d`).

## xdg-utils / xdg-open

`xdg-utils` is not in fdsdk — no `xdg-open` binary exists in the image by default. Apps that call `xdg-open` to open URLs (e.g. ghostty clicking a link) will silently fail.

**Fix:** `elements/desktop/xdg-utils.bst` — autotools element from `freedesktop:xdg/xdg-utils.git`.

Key element overrides:
```yaml
variables:
  conf-link-args: ""  # no C code — shared/static lib flags not accepted by configure
  build-dir: ""       # out-of-tree builds not supported by xdg-utils configure
config:
  build-commands:
  - |
    cd scripts
    for xml in desc/*.xml; do
      base=$(basename "$xml" .xml)
      printf 'Name\n\n%s\n\nDescription\n' "$base" > "$base.txt"
    done
    make -j1 scripts
  install-commands:
  - make -j1 -C scripts DESTDIR="%{install-root}" install
```

**Why not `make install` at top level?** Top-level `make` builds HTML/man docs requiring `xmlto`/`xsltproc` (absent from fdsdk). Top-level `make install` also has no `install-exec` target — xdg-utils' own `scripts/Makefile.in` (upstream's source tree, not this repo's `scripts/`) is hand-written with only `install`/`uninstall`. Installing from `-C scripts` skips all doc targets; the `install` target guards absent man pages with `if [ -f $x ]`.

**Why stub `.txt` files?** `generate-help-script.awk` reads each script's `.txt` (produced by `xmlto txt desc/*.xml`) for the one-line synopsis in `--help` output. Without `.txt` files, `make scripts` fails. Stubbing them with `printf 'Name\n\n%s\n\nDescription\n' "$base"` satisfies the prerequisite — scripts are fully functional; `--help` just shows the script name as synopsis instead of the docbook description. Avoids pulling in xmlto + docbook-xml + docbook-xsl + lynx (no text browser exists in fdsdk).

xdg-utils v1.2.x uses `org.freedesktop.portal.OpenURI` (via `gdbus`) to open URLs on Wayland. Requires `glib` as runtime dep for `gdbus`.

**Tag format in repo:** `v*.*.*` (not `xdg-utils-*.*.*` as one might expect).

## Two activation files for one D-Bus name

When two packages each install a `/usr/share/dbus-1/services/*.service` file with the same `Name=`, neither package decides which one the session bus activates. The file names differ, so nothing collides at install time. `mise run dbus-activation-check`, a gate in `mise run build` since #1858, fails on it and lists every file that claims the name. `desktop/luciole.bst` (#1649) did this with `org.freedesktop.FileManager1`: Luciole's `dev.noctalia.luciole.FileManager1.service` and Nautilus's `org.freedesktop.FileManager1.service` both claimed it. The bus chose Luciole, so every "open folder" and "show in folder" request from browsers and portals opened Luciole, even though the element said Nautilus stayed the default.

The fix is to ship exactly one activation file instead of hoping for a particular order. For a krytis element, delete the losing file in its `install-commands` (`(>):`). That is how Nautilus kept the name until #1845. For a junction element, see below. That covers activation only. A process that calls `g_bus_own_name` without `DO_NOT_QUEUE` still queues for the name and takes it whenever the name has no owner. Luciole's normal windows do this, so a Luciole started by hand owns `FileManager1` while it runs if Nautilus wasn't already running. Nautilus does the same: on melog (2026-12-10, #1845), with Nautilus started first in a fresh login, `busctl --user status org.freedesktop.FileManager1` showed `Comm=nautilus`, and `ShowItems` landed in Nautilus with no Luciole started. Portal `OpenDirectory` (a Flatpak browser's "Show in Folder") reveals through FileManager1, so it follows the same owner. `xdg-open`, Mod+E and FileChooser don't use the name. krytis accepts this rather than patching Nautilus's claim out.

**Deleting a file a junction element installs, without mirroring the element.** Making Luciole the default (#1845) needed Nautilus's `org.freedesktop.FileManager1.service` gone, and `core/nautilus.bst` belongs to gnome-build-meta. A mirror would rebuild Nautilus in krytis's project scope and bring a drift check, an update-path entry and an inventory row, all for one deleted file. Instead `config/file-manager-default.bst` carries `public: bst: integration-commands: - rm "%{datadir}/dbus-1/services/org.freedesktop.FileManager1.service"` and depends on `core/nautilus.bst`. Integration commands run when `oci/krytis/runtime.bst` composes the stack, after every element is staged, and BuildStream's compose plugin drops from its output any file an integration command removed (`buildstream/plugins/elements/compose.py`, `removed_files`, BuildStream 2). Use plain `rm`, not `rm -f`, so a renamed upstream file fails the build instead of quietly shipping two activators. The dependency on the owning element keeps the command valid wherever the element is integrated, including a `bst artifact checkout` of it alone.

When switching the default file manager, verify the directory MIME default, FileManager1 cold activation and runtime ownership, and portal FileChooser independently. Portal OpenDirectory can use FileManager1 to reveal an item. A single activation file controls cold start, and either installed app can still claim the name when launched directly. The trial and rollback procedure is in [the Luciole default plan](../plans/done/2026-12-01-luciole-default-trial.md).

**The gate.** `mise run dbus-activation-check [--image <tag>]` (#1858) reads the directories the shipped bus configs search in the image. Both `session.conf` and `system.conf` under `/usr/share/dbus-1/` use only dbus-daemon's standard service dirs, and nothing under `/etc/dbus-1/` adds one. For the session bus those are `/usr/share/dbus-1/services` (required) and `/usr/local/share/dbus-1/services`; for the system bus, `/usr/share/dbus-1/system-services` (required), `/usr/local/share/dbus-1/system-services` and `/lib/dbus-1/system-services`. The optional ones are scanned when present, and names are compared across all directories of a bus. On 2026-12-08 none of the optional ones existed in the image. The gate fails when two files on the **same bus** declare one `Name=`. The same name on the session and the system bus is not a conflict. A scan that errors, or finds no `Name=` in a directory, fails rather than passing. It can't see Flatpak-exported activators (`/var/lib/flatpak/exports/share/dbus-1/services`, and the per-user one), which are runtime state, so a Flatpak can still shadow an image activator on a live system.

Who owns a name at runtime, which the gate can't see:

```shell
busctl --user status org.freedesktop.FileManager1 | grep -E '^(Comm|CommandLine)='
```

## URL scheme handlers need `desktop-file-utils` in the image (#945)

**Symptom:** `steam://…`, `discord://…` — any URL scheme, and any MIME type — resolves to nothing for GIO-based callers (browsers, xdg-desktop-portal, `gio open`), even when the claiming `.desktop` file is installed and its `MimeType=` line is correct.

```console
$ gio mime x-scheme-handler/steam
No default applications for “x-scheme-handler/steam”
```

**Cause:** `update-desktop-database` — the tool that compiles every `MimeType=` line in a directory into that directory's `mimeinfo.cache` — ships in `desktop-file-utils`, which for a long time was only ever a *build*-depend in this repo (`desktop/gnome-disk-utility.bst`). With it absent from the image, two things break at once:

1. **`/usr/share/applications/mimeinfo.cache` is never generated.** fdsdk's `components/desktop-file-utils.bst` carries the `integration-commands` entry that would create it, so if the element is not a runtime dep of a stack, the command never runs at compose time. GIO then reports zero registered applications for anything the image's own desktop files claim — today zen-browser's `http`/`https`; the native Equibop element's `discord:` was the other one until #1194 removed it.
2. **Flatpak's post-install trigger silently no-ops.** `/usr/share/flatpak/triggers/desktop-database.trigger` is guarded by `command -v update-desktop-database`, so with no binary it exits 0 having done nothing. `/var/lib/flatpak/exports/share/applications/mimeinfo.cache` is then frozen at whatever the base image shipped, and no Flatpak installed afterwards ever registers its MIME or scheme claims. A stale cache is easy to spot: its mtime is the reproducible-build epoch (`Nov 11 2011`) while the app symlinks beside it are dated months later.

**Fix:** `freedesktop-sdk.bst:components/desktop-file-utils.bst` is a runtime dep in `stacks/desktop.bst`. Do not demote it to a build-depend.

**Trap — `xdg-mime` lies about this.** xdg-utils' generic backend falls back to grepping `.desktop` files directly when no `mimeapps.list` default matches, so it answers correctly on a system where the database is entirely missing:

```console
$ xdg-mime query default x-scheme-handler/steam
com.valvesoftware.Steam.desktop     # ← correct, and completely misleading
$ gio mime x-scheme-handler/steam
No default applications for …       # ← what every real caller sees
```

Always diagnose MIME/scheme association with `gio mime`, never `xdg-mime query default`.

**Second trap — Firefox derivatives mask the breakage for `http`/`https`.** Zen Browser self-registers a per-user `userapp-Zen-*.desktop` plus a `~/.config/mimeapps.list` default on first run. An explicit `mimeapps.list` default is looked up by desktop-file ID across all XDG data dirs and needs no `mimeinfo.cache`, so web links keep working while every other scheme is dead. "Links open fine" is not evidence that the desktop database exists.

**Repairing an already-deployed system** (the image fix only affects new deployments' `/usr`; `/var/lib/flatpak` is runtime state either way): once an image carrying `desktop-file-utils` is booted, any `flatpak install`/`update` re-fires the trigger and rebuilds the exports cache. To associate a single scheme immediately without waiting, set an explicit default — `gio mime x-scheme-handler/steam com.valvesoftware.Steam.desktop` — which writes `~/.config/mimeapps.list` and bypasses the cache entirely.

## TerminalEmulator is a category, not a capability (#1005)

krytis has two jobs for a terminal. ghostty does both today, but they are wired separately, and until seance left the image (#1868) different terminals did them:

| Role | Terminal | Wired by |
|---|---|---|
| The terminal a human opens | `ghostty` (`seance` until #1868) | `Mod+Return` in `files/umbriel/binds.toml` |
| The terminal that runs a command for another program | `ghostty` | `/etc/xdg/xdg-terminals.list` (`config/xdg-terminals-list.bst`); noctalia's own discovery |

Keep them apart when adding a terminal, because **`Categories=…TerminalEmulator;` says nothing about whether an app can execute a command.** `xdg-terminal-exec` treats every entry carrying it as a candidate, and for any entry without `X-TerminalArgExec` it falls back to `-e`. Two terminals krytis has shipped declare the category and do not implement `-e`:

- **warp** (`Exec=warp-terminal %U`). It was the automatic pick until #1005 removed it, so "open in terminal" was broken for as long as warp was in the image:

  ```console
  $ xdg-terminal-exec --print-id --print-cmd -- echo hi
  dev.warp.Warp.desktop
  warp-terminal
  -e
  echo
  hi
  ```

- **seance** (`Exec=seance`, removed in #1868). `seance --help` documented only `seance` (GUI) and `seance ctl <cmd>`, which controls an instance that is already running. `seance -e echo hi` exited 0, printed nothing, opened no window and ran nothing. With warp excluded and no list shipped, the automatic pick was **seance**, not ghostty, even though ghostty sorts first alphabetically. Don't assume the fallback order is alphabetical, or that it stays the same when the set of installed entries changes.

A terminal that ignores `-e` fails silently: exit 0, no window, nothing in the journal. **Any image with more than one `TerminalEmulator` entry must ship `/etc/xdg/xdg-terminals.list` naming the command-capable one.** krytis's list pins ghostty even with ghostty the only entry left, so a later `TerminalEmulator` entry can't take over; while seance shipped it also excluded `-com.seance.app.desktop` by name. The list goes in the system config tier (`$XDG_CONFIG_DIRS`), not in `%{datadir}`: `xdg-terminal-exec` reads the data-dir copy as its lowest-priority fallback. That is why `desktop/xdg-terminal-exec.bst` moves upstream's own list to `%{docdir}` (see `docs/skills/zirconium-hawaii.md` § xdg-terminal-exec Install Quirk).

To check a candidate before trusting it, look for the `X-TerminalArg*` keys in its desktop entry, then run the command yourself. `--print-id --print-cmd` shows the argv without launching anything. A per-user `~/.config/xdg-terminals.list` overrides the system list, even for an entry the system list excludes (verified).

**noctalia uses a separate mechanism that looks like the same one.** `src/system/terminal_launch.cpp` in noctalia-dev/noctalia wraps `Terminal=true` launcher entries and `noctalia.runInTerminal()`. It never reads `xdg-terminals.list`. It tries `$TERMINAL`, then a hardcoded list (`x-terminal-emulator`, `ghostty`, `kitty`, `alacritty`, `wezterm`, `foot`, `konsole`, `gnome-terminal`, `kgx`, `ptyxis`, `xterm`), and appends `-e sh -lc <cmd>` (`--` for gnome-terminal/kgx/ptyxis). krytis has no `x-terminal-emulator`, so noctalia lands on ghostty with no configuration. To change noctalia's choice you set `$TERMINAL`, and never to a terminal that ignores `-e` (seance was one), because every `Terminal=true` app would then no-op. A `terminalCommand` key in `~/.config/noctalia/settings.json` is legacy; current noctalia reads `~/.local/state/noctalia/settings.toml`, which has no equivalent.

**Window rules.** ghostty keeps its 1/3-column rule in `files/umbriel/rules.toml`. A terminal that tiles its own panes (seance ran a niri-style pane strip) wants the layout's 0.66667 default width instead, so give it no rule.

## Locale Data

`config/locale-data.bst` (kind: script) replaces `freedesktop-sdk.bst:components/locales.bst` in `stacks/base-system.bst`. It generates only the locales Krytis needs instead of the full glibc SUPPORTED list (~400+ entries).

Current locales: `sv_SE.UTF-8` and `en_SE.UTF-8`. `en_US.UTF-8` and `C.UTF-8` are already generated by `freedesktop-sdk.bst:components/utf-locale.bst` (which is part of `runtime-minimal.bst`). Do **not** re-generate them in `locale-data.bst` — BST will raise an overlap error at compose time.

`en_SE.UTF-8` was blocked for a long time and is not any more: `en_SE` arrived in glibc 2.43, and the fdsdk 26.08 bump (#305) took the junction to glibc 2.44. Added in #159.

**Check the source locale exists before adding one.** `localedef` fails the build outright on a missing `/usr/share/i18n/locales/<name>`, and finding that out costs a full build round trip. One `ls` against a booted image, or `bst shell` into the element, answers it first.

**Verify locales with `locale -k`, never with `date`.** krytis ships uutils-coreutils, so `/usr/bin/date` is uutils, not GNU coreutils. Observed on uutils 0.8.0: it does not honour `LC_TIME` for `%A`/`%B` — it prints English day and month names under *every* locale, so testing a Swedish locale with `date +%A` "fails" identically whether the locale works or not. `elements/core/uutils-coreutils.bst` is pinned at 0.12.0 today; re-check `date +%A` against the current pin before concluding uutils still ignores `LC_TIME`, but read the compiled data either way:

```bash
# against a built artifact, no image needed
mise run bst -- artifact checkout --directory /tmp/loc --deps none config/locale-data.bst
LOCPATH=/tmp/loc/usr/lib/locale LC_ALL=en_SE.UTF-8 locale -k LC_TIME LC_MONETARY
```

What the two locales should look like — `en_SE` is English *language* with Swedish *conventions*, which is the whole point of it:

| | `day` | `mon` | `d_fmt` | `currency_symbol` | `first_weekday` |
|---|---|---|---|---|---|
| `en_SE.UTF-8` | Sunday | January | `%Y-%m-%d` | kr | 2 (Mon) |
| `sv_SE.UTF-8` | söndag | januari | `%Y-%m-%d` | kr | 2 (Mon) |
| `en_US.UTF-8` | Sunday | January | `%m/%d/%Y` | $ | 1 (Sun) |

The `locale` split is not excluded by `oci/krytis/runtime.bst` (only `devel`/`debug`/`static-blocklist` are stripped), so locale archives in `/usr/lib/locale/` land in the image.

## cava (Audio Visualizer) — not currently in stack

cava is not packaged in fdsdk or gnome-build-meta (confirmed 2026-06-26). cava is **not** a noctalia dependency (checked noctalia `meson.build` at `78e528ba` — no reference).

If noctalia adds cava as a dependency or it is otherwise needed, element notes:
- Upstream: `github:karlstav/cava.git`, bare semver tags (`1.0.0`, no `v` prefix), track glob `[0-9]*`
- Build system: autotools from git — needs `autoreconf -fiv` before `configure` (no pre-generated script in repo)
- Deps: FFTW (`fftw.bst`), PipeWire (`pipewire.bst`), ALSA (`alsa-lib.bst`); all present in fdsdk
- SDL2 and ncurses are not in fdsdk; default terminal-escape-code output works without them
- See also: #164 (sdl2-compat investigation)

## gvfs / Volume Monitor

`gnome-build-meta.bst:core/gvfs-daemon.bst` is included in `stacks/desktop.bst`. GIO discovers volume monitors as runtime D-Bus services — not build-time Nautilus deps.

Without gvfs-daemon: non-boot disks absent from Nautilus sidebar, `trash://` broken, network mounts (SMB/NFS/SFTP) unavailable.

`gvfs-daemon.bst` depends on `udisks2` — no separate udisks2 entry needed. Since #1865, `elements/gnome-build-meta.bst` maps `sdk-deps/gvfs.bst` and `core/gvfs-daemon.bst` to `overrides/gvfs.bst` and `overrides/gvfs-daemon.bst`, which build gvfs with `-Dgoa=false` and no OneDrive backend; read the dep surface from those two files.

**Order gvfsd after `gcr-ssh-agent.socket` (latent race, not yet fixed in krytis as of 2026-12-08).** gvfsd is D-Bus activated and can start before `gcr-ssh-agent.socket` has published `SSH_AUTH_SOCK` into the user manager's environment. gvfs 1.62 otherwise asks only `org.gnome.keyring` for the agent, and krytis has no gnome-keyring (oo7 replaced it, see `docs/design/secrets-service.md`), so Nautilus's first sftp mount then runs with no agent; restarting gvfsd fixes it. dakota hit this and ships a user drop-in, `gvfs-daemon.service.d/10-ssh-agent.conf`, with `Wants=gcr-ssh-agent.socket` and `After=gcr-ssh-agent.socket`, the ordering upstream gvfs adopted in its MR 360 (dakota `9d147cd`, projectbluefin/dakota#1969). krytis ships the same pieces (Nautilus, gvfs 1.62 at the same gnome-build-meta pin, gcr-4's socket via `config/ssh-agent-env.bst`) and no such drop-in. On melog on 2026-12-08 gvfsd happened to start 218 ms after the socket, with `SSH_AUTH_SOCK` set, so the race is real but hasn't bitten. Drop the drop-in once gnome-build-meta's gvfs carries MR 360.

Verify on booted image:
```bash
systemctl --user status gvfs-udisks2-volume-monitor.service
udisksctl status
gio info trash://
```

Note: glibc locale archives (`/usr/lib/locale/`) are distinct from X11 compose tables (`/usr/share/X11/locale/`). xkbcommon uses the X11 path for dead-key compose — glibc locale availability does not affect compose table lookup.

## Codec Stack

`stacks/codecs.bst` is a separate stack wired into `oci/krytis/stack.bst` alongside `stacks/desktop.bst`.
Ported from zirconium-hawaii. Key facts:

- `freedesktop-sdk.bst:extensions/codecs-extra/*` live under `extensions/`, not `components/` — these
  contain patent-encumbered codecs (H.264 via x264, HEVC via libheif, etc.).
- `extensions/platform-vaapi-intel/intel-media-driver.bst` is x86_64-only; safe because krytis
  is x86_64_v3-only. Do not add this to an aarch64 build without an arch guard.
- `gstreamer-plugins-ugly-x264.bst` and `codecs-extra/ffmpeg.bst` are the codec-extra overlays that
  extend the base gstreamer-plugins-ugly and ffmpeg with encumbered codecs.
- `gst-thumbnailers.bst` is from gnome-build-meta, not fdsdk.
- `gstreamer-plugins-base.bst` is already a transitive dep of many gnome-build-meta elements;
  adding it explicitly here is harmless and makes the stack self-documenting.

## AMD VA-API H.264 Decode — Junction Override Pattern

**Problem:** fdsdk's `extensions/mesa/mesa.bst` builds with `video_codecs: all_free` — `radeonsi_drv_video.so` has no H.264/H.265 decode support. `mesa-extra.bst` builds with `video_codecs: all` but cannot coexist with `mesa.bst` as a runtime dep (BST `fatal-warnings: overlaps` fires because both provide the full mesa library tree).

fdsdk has `platform-vaapi-intel` and `platform-vaapi-nvidia` extensions but **no `platform-vaapi-amd`** — there is no upstream fdsdk element that provides AMD VA-API hardware decode.

**Why `build-depends: mesa-extra.bst` doesn't work:**

BST 2's `kind: compose` stages ALL deps (`--deps all`) of its `build-depends`, including transitive build-deps. Any element with `build-depends: mesa-extra.bst` causes `mesa-extra.bst` to appear alongside `mesa.bst` at compose time — both providing the full mesa file tree — which triggers `fatal-warnings: overlaps`. There is no whitelist that can resolve this because `mesa.bst` itself has no `overlap-whitelist`.

**Fix — junction override in `elements/freedesktop-sdk.bst`:**

```yaml
config:
  overrides:
    extensions/mesa/mesa.bst: desktop/mesa-all-codecs.bst
```

`desktop/mesa-all-codecs.bst` is a standalone `kind: meson` element with sources and build config mirroring `mesa-extra.bst` exactly (same fdsdk deps, same meson flags, `video_codecs: all`). It replaces `mesa.bst` across the entire junction dep graph — one mesa in the image, no overlap.

Key facts:
- Since sources, deps, and meson config match `mesa-extra.bst` exactly, BST should reuse the remote-cached artifact (same resolved configuration → same cache key).
- Junction overrides replace the upstream element everywhere it appears in the dep graph: `vm/mesa-default.bst` and anything else that depends on `extensions/mesa/mesa.bst`.
- krytis is x86_64_v3-only so arch-conditional variables are hardcoded (no conditional expressions).
- Update path: tied to the `freedesktop-sdk.bst` junction ref — when the junction bumps, sync the mesa git ref and crate refs in `mesa-all-codecs.bst` to match `mesa-sources.yml` in the new fdsdk tag.

**Verification (on booted image):**
```bash
# 1. Confirm GStreamer VA-API H.264 decode element present
gst-inspect-1.0 va | grep vah264dec
# expect: vah264dec: VA-API H.264 Decoder in AMD Radeon RX 7800 XT

# 2. Generate a test H.264 file (libx264 not in image; use h264_vaapi encoder)
ffmpeg -vaapi_device /dev/dri/renderD128 \
  -f lavfi -i testsrc=duration=5:size=640x480:rate=30 \
  -vf 'format=nv12,hwupload' \
  -c:v h264_vaapi /tmp/test.mp4

# 3. Decode via VA-API and confirm no errors
gst-launch-1.0 filesrc location=/tmp/test.mp4 ! qtdemux ! h264parse ! vah264dec ! fakesink
# expect: pipeline reaches EOS, context shows AMD device, no fallback errors
```

Notes:
- `strings ... | grep VAProfileH264` is unreliable — VA-API profiles are enum integers, not string literals in the `.so`. Skip it.
- `vainfo` **is** in the image — `desktop/vainfo.bst`, in `stacks/codecs.bst` (#183). Neither
  junction ships `libva-utils`, so krytis builds it itself (`intel/libva-utils`, `kind: meson`,
  `-Dx11=false`). It used to be genuinely absent, which is why this section reaches for
  `gst-inspect-1.0 va`; that check is still sufficient, but `vainfo` now answers the
  profile/entrypoint question directly.
- `libx264` encoder not in ffmpeg build; use `h264_vaapi` to generate test clips on the device.

## Plymouth Boot Splash

Plymouth is sourced from `freedesktop-sdk.bst:components/plymouth.bst` (also exists in `gnome-build-meta.bst:core-deps/plymouth.bst` — fdsdk was chosen to stay within the existing dep graph). That name resolves to `elements/overrides/plymouth.bst`, a krytis mirror built with `-Dgtk=disabled` and without `components/gtk3.bst` (#1035). Only `renderers/x11.so` is lost; boot uses `drm.so` or `frame-buffer.so`. `mise run gtk3-mirror-check` keeps it in step with fdsdk.

**`boot-vm` on a `generate-disk` disk is not a splash test.** That disk's BLS entry
carries `console=ttyS0 console=tty1` (from `generate-disk`'s `KARGS`) before `quiet
splash`. Screendumps every second through a `boot-vm` boot (HMP `screendump`, then
`ffmpeg -i x.ppm x.png`) show the text console, then the greeter, and never the spinner.
That was measured on 2026-11-15 on the published `main` image as well as on the #1035
mirror, so it is the disk, not plymouth. The serial `console=` is the likely cause, but
nobody has tested that. To check the splash itself, boot the sealed UKI (`rw quiet splash`,
no `console=`) or use hardware.

### Three integration points

**1. Runtime binary** — `freedesktop-sdk.bst:components/plymouth.bst` in `stacks/desktop.bst`. Provides `plymouthd`, `plymouth`, and systemd units.

> **The splash-to-greeter handoff is `--retain-splash`, not ordering.** Read this before touching `plymouth-quit.service`.
>
> A previous version of this section claimed `plymouth-quit.service` has `After=display-manager.service`, and that greetd's `Alias=display-manager.service` therefore makes quit ordering automatic. That is false — fdsdk ships upstream plymouth's unit unmodified, whose only ordering is `After=rc-local.service plymouth-start.service systemd-user-sessions.service`. The `display-manager` edge is a *downstream* GDM addition in other distros. Verify with `systemctl cat plymouth-quit.service`, never from memory.
>
> The real ordering runs the other way: `greetd.service` is `After=plymouth-quit-wait.service`, so greetd is *guaranteed* not to start until the splash is already down. Measured on real hardware after #714: `plymouth-quit` finished at `18:00:37.0107`, the compositor's DRM init landed at `18:00:37.5633` — **0.55s with the display unowned**.
>
> Upstream's plain `plymouth quit` hands the framebuffer back to the text console for that window, and what shows through is machine-dependent — which is why a single-machine test is not enough here:
>
> |Machine|Underneath the splash|Observed|
> |---|---|---|
> |Desktop (AMD, DP)|empty tty1 — greetd's `Conflicts=getty@tty1.service` means no getty|black flash + cursor (`/sys/module/vt/parameters/global_cursor_default` is `1`)|
> |Laptop|EFI framebuffer leftovers|firmware BGRT logo + systemd-boot/systemd-stub version lines|
>
> `config/plymouth-theme.bst` therefore ships a drop-in making it `plymouth quit --retain-splash`, which leaves the last frame on the scanout until the compositor modesets — nothing underneath is revealed (#727). Note `vt.global_cursor_default=0` was considered and rejected: it suppresses the cursor only and does nothing for the laptop's firmware-logo reveal.
>
> **Retaining the splash means a dead greeter shows nothing at all**, so `config/greetd-config.bst` ships the other half: `OnFailure=krytis-greeter-fallback.service` on greetd, which runs `/usr/libexec/krytis/greeter-fallback.sh` and ends in `chvt 6` — forcing fbcon to repaint over the retained splash and landing on the rescue getty logind keeps on the reserved VT. Without it the box is unreachable: root is locked (`root:!unprovisioned`) and sshd ships disabled by preset.
>
> **`OnFailure=` fires on *every* entry into `failed`, not only when greetd gives up.** This is the trap that #733 fixed, and the reason the switch lives in a script rather than in `ExecStart=`. greetd is `Restart=always` with `RestartSec=1`, so an ordinary crash — the #712 class — is back within about two seconds; the first revision switched VTs unconditionally and so bounced the foreground to VT6 on every transient failure, mid-recovery, potentially dropping the user on a login console mid-password. Measured on hardware: five `systemctl kill -s KILL greetd.service` produced five `Triggering OnFailure= dependencies` and five VT switches, none of them warranted. `greeter-fallback.sh` therefore polls `systemctl is-active greetd.service` for ~5s and exits without touching the display if it recovers, short-circuiting immediately when `systemctl show -P Result greetd.service` reads `start-limit-hit` because no further restart is scheduled. `StartLimitBurst=5` permits five starts in the interval — the **sixth** trips it, so five kills land exactly on the limit without crossing it.
>
> **Do not "fix" the gap by adding `After=display-manager.service` to `plymouth-quit.service`.** greetd waits on `plymouth-quit-wait`, which runs `plymouth --wait` with `TimeoutSec=0` and blocks until plymouthd exits, which only happens when `plymouth-quit` runs — which would now be waiting on greetd. systemd sees **no cycle** (the `quit-wait → quit` link is a runtime dependency through plymouthd, not a declared edge), so it drops no edge and the boot hangs forever. GDM's own unit documents the trap: it inherits plymouth-quit's dependencies *"except for plymouth-quit-wait.service since it waits until plymouth is quit, which we do"*, takes `Conflicts=plymouth-quit.service`, quits plymouth itself, and keeps `OnFailure=plymouth-quit.service` as an escape hatch. Matching that shape would need greetd to issue the quit after its first frame, which means hooking upstream's `/usr/bin/noctalia-greeter-session` — an Upstream Gate conversation, and unnecessary now that `--retain-splash` covers the window.
>
> `mise run vt-owners-test` asserts all of this against the shipped image, including that nobody has re-added the deadlocking ordering. It runs the same `--tree` assertions on a read-only image mount inside `podman unshare`. If the mount is unavailable it exports the rootfs. Use `--keep` to force an export and retain the tree for inspection. A failed assertion or incomplete export fails the test.

**2. Initramfs** — `freedesktop-sdk.bst:components/plymouth.bst` is also a build-dep of `core/initramfs.bst`. This stages Plymouth's binary and dracut module into the BST sandbox so dracut can include it. The dracut conf (`30-bootcrew-bootc-container-build.conf`) adds `plymouth` to `add_dracutmodules`.

**3. Kernel args** — `files/bootc-config/20-plymouth.toml` ships `kargs = ["quiet", "splash"]` to `/usr/lib/bootc/kargs.d/`. bootc applies these at deploy time. `quiet` suppresses kernel log messages; `splash` activates the Plymouth splash on the kernel cmdline.

### Pitfall: Plymouth must appear in both build-depends AND depends

`core/initramfs.bst` lists Plymouth as a **build-dep** (staged into sandbox for dracut). `stacks/desktop.bst` lists Plymouth as a **runtime dep** (installed into the image for `plymouthd` and the systemd units). Listing it only in one place leaves either the initramfs splash or the post-switch-root quit service broken.

### Theme selection: same both-places pitfall applies to `/etc/plymouth/plymouthd.conf`

fdsdk's `plymouth.bst` ships `plymouthd.defaults` with `Theme=bgrt` — this renders the UEFI firmware logo (ACPI BGRT) via the `two-step` module's `UseFirmwareBackground=true`. Stock themes available (installed by the meson build regardless of which is active): `bgrt`, `spinner`, `spinfinity`, `glow`, `solar`, `fade-in`, `text`, `details`, `tribar`, `script`. Only `bgrt` touches the firmware logo — all others are pure Plymouth-rendered graphics.

`glow` was tried first (two-step module, `merge-fade` transition, off-center large watermark) but dropped as visually too heavy (pie-chart progress fill + logo-reveal animation). Settled on `spinner` instead: it's the same `two-step` module and animation frames `bgrt` itself reuses (`bgrt.plymouth`'s `ImageDir=/usr/share/plymouth/themes//spinner`), just without the firmware-background layer — lighter, and it already has a watermark slot.

**Reuse the existing watermark slot instead of inventing a theme directory.** fdsdk's `plymouth-logo.bst` (a transitive dep of `plymouth.bst`) installs `freedesktop-sdk-40.png` to `%{datadir}/plymouth/themes/spinner/watermark.png`. `config/plymouth-theme.bst` overwrites that same path with a local logo (`files/plymouth/krytis-watermark.png`) rather than copying spinner's ~70 animation frames into a new theme dir. Requires **two** `overlap-whitelist` entries on `config/plymouth-theme.bst`, not just one: `/etc/plymouth/plymouthd.conf` (upstream ships a commented-out template there) and `/usr/share/plymouth/themes/spinner/watermark.png` (upstream's own logo file).

**Positioning/sizing the watermark: the `two-step` module has no scale knob.** `spinner.plymouth`'s `[two-step]` section exposes `WatermarkHorizontalAlignment`/`WatermarkVerticalAlignment` (0.0–1.0, 0=top/left, 1=bottom/right — stock is `.5`/`.96`, i.e. bottom-center) but nothing for image scale. To move the logo and resize it:
- **Position**: overwrite `spinner.plymouth` itself too (third `overlap-whitelist` entry: `/usr/share/plymouth/themes/spinner/spinner.plymouth`). Copy the stock file's `[two-step]` section verbatim and only change the alignment value — the translated `Name[xx]=` lines are cosmetic (theme picker only) and safe to drop, but every other key must be preserved since this is a full-file replacement, not a patch.
- **Scale**: resize the source PNG itself before it ever reaches `files/plymouth/` (e.g. `ffmpeg -i in.png -vf scale=W:H out.png` — preserves the alpha channel, confirmed via `file` reporting `RGBA` on the output). There's no runtime scale parameter to lean on.

**`Dialog`/`Title` alignment shares the same 0.0–1.0 canvas as `Watermark` — nothing auto-avoids overlap.** Stock spinner keeps the LUKS unlock prompt (`Dialog*Alignment`) and title text near vertical center (`.382`) because the stock watermark sits at the bottom (`.96`). Moving the watermark up to `.4` (this repo's change, see above) put it directly on top of the `.382` dialog/title — the two-step module does no collision detection, so overlapping widgets is silent until you actually look at the rendered splash. When repositioning any one of `Watermark`/`Dialog`/`Title`/spinner `VerticalAlignment`, re-check all four against each other, not just against the stock defaults. krytis currently uses: watermark `.4`, dialog/title `.7`, spinner `.85`. First attempt used `.6`/`.75` and still needed pushing further down — leave generous margin below the watermark's actual rendered height (503x375 px at `.4` center covers roughly `.4` ± (187/screen-height)), not just a nudge off the stock value.

**Color scheme is Rosé Pine Moon** (rose-pine.dev), not ad-hoc hex picks. `two-step`'s only color keys are `Background{Start,End}Color` and `ProgressBar{Background,Foreground}Color` — no dialog/text color keys exist to theme. Current mapping: background = Moon `base` (`#232136`), progress bar bg = Moon `highlightMed` (`#44415a`), progress bar fg = Moon `iris` (`#c4a7e7`). Reuse this palette for any other Plymouth color tweaks instead of picking new values.

**dracut only packages the currently-selected theme's files into the initramfs**, not all stock themes — so `config/plymouth-theme.bst` (which drops `Theme=spinner` into `%{sysconfdir}/plymouth/plymouthd.conf`) must be a **build-dep of `core/initramfs.bst`** (theme picked up before `dracut --force` runs) **and** a **runtime dep of `stacks/desktop.bst`** (theme persists on the final rootfs for shutdown/reboot animations after switch-root). Same failure mode as the plymouth binary itself: miss one side and the initramfs splash and the post-switch-root theme diverge.

### Verification (on booted image)

```bash
# Plymouth units present
systemctl status plymouth-start.service plymouth-quit.service
# Kernel args applied by bootc
cat /proc/cmdline | grep -o 'quiet\|splash'
# dracut module was included
lsinitrd /usr/lib/modules/$(uname -r)/initramfs.img | grep plymouth
# Active theme (should read "spinner")
plymouth-set-default-theme
# Theme assets present inside the initramfs, not just the rootfs
lsinitrd /usr/lib/modules/$(uname -r)/initramfs.img | grep 'plymouth/themes/spinner'
# Watermark is the krytis logo, not the freedesktop-sdk swirl
lsinitrd /usr/lib/modules/$(uname -r)/initramfs.img --file usr/share/plymouth/themes/spinner/watermark.png > /tmp/watermark.png
# Confirm alignment override landed (should read .4, not stock .96)
lsinitrd /usr/lib/modules/$(uname -r)/initramfs.img --file usr/share/plymouth/themes/spinner/spinner.plymouth | grep WatermarkVerticalAlignment
```

---

## AccountsService / D-Bus-activated gnome-build-meta daemons

`gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/accountsservice.bst` provides the `org.freedesktop.Accounts` D-Bus interface (it was `gnome-build-meta.bst:core-deps/accountsservice.bst` until gnome-build-meta `eaa10b21` moved it into the nested `freedesktop-sdk-extra.bst` junction). noctalia-greeter queries it to load per-user avatar paths (`IconFile` property → `/var/lib/AccountsService/icons/<username>`).

Pattern for gnome-build-meta D-Bus-activated services:
- **No systemd preset** — `Type=dbus` in the service file; D-Bus activates the daemon on first call. No `system-preset` drop-in needed.
- **No config element** — upstream meson build installs `tmpfiles.d/accountsservice.conf` (creates `/var/lib/AccountsService/` and `/var/lib/AccountsService/icons/`), the D-Bus policy config, and the `.service` activation file. Nothing to patch or override.
- **No new tracking** — versioned by the `freedesktop-sdk-extra.bst` junction that `gnome-build-meta.bst` pins, so it moves with the `track-core-junctions` CI job. Do not add a matrix entry to `track-bst-sources.yml`.

Reference: `elements/stacks/desktop.bst`. Closes #182.

---

## GTK Settings and dconf System Database

### GTK4 settings.ini vs gsettings priority (critical pitfall)

GTK4 priority order (highest wins):

| Priority | Source |
|---|---|
| 4 | Application (hardcoded) |
| 3 | XSettings daemon |
| **2** | **`~/.config/gtk-4.0/settings.ini`** |
| **2** | **`/etc/gtk-4.0/settings.ini`** (loaded earlier, so `~/.config/` wins on tie) |
| **1** | **gsettings / dconf** |

`/etc/gtk-4.0/settings.ini` is priority 2 — it **overrides** per-user gsettings. A system `settings.ini` with `gtk-icon-theme-name=Papirus` means `gsettings set org.gnome.desktop.interface icon-theme 'Adwaita'` has **no effect**.

**Fix: use dconf system database instead.** System-db values sit at priority 1 alongside user-db; user-db takes precedence, so `gsettings set` correctly overrides system defaults.

### dconf system database pattern

Three files required:

**1. dconf profile** (`/etc/dconf/profile/user`):
```
user-db:user
system-db:local
```

**2. keyfile** (`/etc/dconf/db/local.d/00-defaults`):
```ini
[org/gnome/desktop/interface]
icon-theme='Papirus'
color-scheme='prefer-dark'
gtk-theme='adw-gtk3-dark'
```

**3. Compile** — run `dconf update` after all elements are staged. Place in `oci/krytis/stack.bst` integration-commands. (`fc-cache` is *not* the parallel here despite both being post-staging cache builds: it runs in `oci/krytis/image.bst` under `FONTCONFIG_SYSROOT=/layer` — see § Fontconfig: fc-cache in the OCI Build.)
```yaml
# Compile dconf system database from /etc/dconf/db/local.d/ keyfiles.
# Must run after all elements are staged so the keyfiles exist.
- dconf update
```

dconf is **not transitive** in this image — must depend on `gnome-build-meta.bst:core-deps/dconf.bst` explicitly in the config element.

### GTK3 dark mode

GTK3 has no `color-scheme` key. Dark mode requires `gtk-application-prefer-dark-theme=true` in `/etc/gtk-3.0/settings.ini`. GTK3 reads icon-theme from dconf but `settings.ini` provides a fallback:

```ini
[Settings]
gtk-icon-theme-name=Papirus
gtk-theme-name=adw-gtk3-dark
gtk-application-prefer-dark-theme=true
```

GTK3 `settings.ini` priority is the same structure as GTK4 — but since GTK3 apps rarely expose a per-user override for dark mode this is acceptable.

### Resetting per-user dconf overrides

After the system db is baked, a user can reset per-user overrides to pick up system defaults:

```bash
dconf reset /org/gnome/desktop/interface/icon-theme
dconf reset /org/gnome/desktop/interface/color-scheme
# or reset entire subtree:
dconf reset -f /org/gnome/desktop/interface/
```

Reference: `elements/config/gtk-settings.bst`, `elements/oci/krytis/stack.bst`. Closes #212.

## Performance Services (from #101)

### power-profiles-daemon

Available in `gnome-build-meta.bst:core-deps/power-profiles-daemon.bst` — one line in `stacks/desktop.bst`, zero new packaging. Provides a D-Bus API (`org.freedesktop.UPower.PowerProfiles`) for balanced/performance/power-saver switching. Works standalone without GNOME; required by falcond. Do not add tuned alongside it — they conflict via the PPD compat shim.

noctalia's power-profile UI is a genuine bidirectional D-Bus client of this — verified
live both directions (UI clicks land on `ActiveProfile`, and external `powerprofilesctl
set` calls reflect back into the UI). No krytis glue code needed there. Nothing in the
stack *itself* auto-switches on AC/battery — ppd is a pure mechanism with no policy of its
own, and noctalia's `power_profiles_service.cpp`/`power_tab.cpp` UPower integration is
read-only telemetry. #261 closed 2026-08-04 by routing the policy through noctalia's
generic `[hooks]` mechanism instead: `config/battery-power-profile-hook.bst` ships
`/usr/libexec/krytis/battery-power-profile-hook.sh`, which a user pastes into Settings ->
Hooks (`battery_charging`/`battery_discharging`). Deliberately opt-in — krytis sets no hook
command by default, so behaviour is unchanged until a user wires it up. See
`docs/design/power-profile-auto-switch.md` and § noctalia has a generic Hooks system above.

### systemd-oomd

`elements/config/oomd.bst`, pulled in by `stacks/base-system.bst`. The daemon is part of our systemd build; the element ships two files:
- `/usr/lib/systemd/system-preset/70-krytis-oomd.preset`: `enable systemd-oomd.service`.
- `/usr/lib/systemd/user/app.slice.d/10-krytis-oomd.conf`: `ManagedOOMMemoryPressure=kill`, `ManagedOOMMemoryPressureLimit=50%`, `ManagedOOMMemoryPressureDurationSec=20s` and `ManagedOOMSwap=kill` (#1752) on the **user** manager's `app.slice`.

Check it on a booted image with `oomctl`. Both "Swap Monitored CGroups" and "Memory Pressure Monitored CGroups" should list `…/user@<uid>.service/app.slice` for each logged-in user, and nothing else. `swap-audit` checks the drop-in in the image.

**An enabled oomd does nothing unless a unit opts in.** oomd only watches cgroups whose unit sets `ManagedOOMSwap=kill` or `ManagedOOMMemoryPressure=kill`. Fedora gets those from its `systemd-oomd-defaults` subpackage and Ubuntu from `debian/extra/systemd-oomd-defaults/`. Neither freedesktop-sdk nor gnome-build-meta ships an equivalent. From #219 to #1216, krytis enabled the service and armed nothing. Its `oomd.conf.d` drop-in also used an `[OOMPolicy]` section; `oomd.conf` only has `[OOM]`, and the journal says so (`Unknown section 'OOMPolicy'. Ignoring.`). Validate any oomd or unit drop-in with `systemd-analyze` before shipping it: put the file next to a copy of the unit, run `SYSTEMD_UNIT_PATH=<dir>: systemd-analyze --user verify <dir>/app.slice`, and add a bogus key as a control so you know the check can fail.

**Why `app.slice` and not `user@.service`.** oomd chooses its victim by reclaim activity (`oomd_select_by_pgscan_rate` in `src/oom/oomd-util.c`), ignores `oom_score_adj`, and kills the whole cgroup it picks. If it monitors `user@.service`, `session.slice/umbriel.service` is a candidate next to the apps. umbriel is `PartOf=umbriel-session.target`, so killing it ends the session. Ubuntu ran exactly that setting (`kill` at 50 %) and turned it off in 26.10, after a deterministic oomd trigger killed the session in 7/10 runs (ubuntu-settings 26.10.1, LP #2089800, 2026-09). `app.slice` holds what users launch: umbriel's `app-umbriel-<pid>-<n>.scope`, noctalia's launcher services and flatpak scopes. noctalia itself runs in `session.slice` as `noctalia.service` (#1253, see § noctalia runs as a user service).

A user manager may arm its own units. oomd accepts a ManagedOOM registration from a non-root peer when the cgroup's owner matches the peer's uid (`process_managed_oom_message` in `src/oom/oomd-manager.c`), and `user@<uid>.service` and everything below it are owned by that uid. The user manager also writes the `user.oomd_avoid`/`user.oomd_omit` xattrs for `ManagedOOMPreference=` (`cgroup_xattr_apply` in `src/core/cgroup.c`: "The 'user.*' xattrs can be set from a user manager"). That was confirmed on adora on 2026-10-14: a prefix drop-in `app-krytistest-.scope.d/` set `user.oomd_avoid="1"` on a transient `app-krytistest-4242.scope`. This contradicts Ubuntu's `52-oomd-relax.conf`. Whether oomd then *honours* `avoid` on a user's `app.slice` is still unobserved; `systemd.resource-control(5)` says it does when the candidate and the monitored ancestor have the same owner. krytis doesn't rely on it: noctalia left `app.slice` instead.

**The swap kill is on `app.slice`, not `-.slice` (#1752).** Ubuntu set `-.slice` to `ManagedOOMSwap=auto` in 2022, because the swap kill was killing browsers while the desktop still felt responsive (LP #1972159). Debian adopted the same default in `systemd 256~rc4-1`. #1216 armed no swap kill for that reason, and because `SwapUsedLimit=` is a percentage of total swap, whose meaning waited on #510's backend. #510 chose zswap with a half-RAM swapfile, and 2026-11-21 showed the gap (below). In systemd 262.2 the swap kill needs `MemAvailable` **and** `SwapFree` both under 10 % (`oomd-manager.c`), so it can't fire while RAM is free. On `app.slice` its candidates are only what users launch. In the #1752 matrix (`oomd-test --scenario swap`, 3 runs each), it killed the hog 0.1–2.3 s after swap reached 90 % on a slow fill, where the kernel took 10.8–12.4 s. An `.oomrule` file with `SwapUsageMax=` and `kill-by-swap` (systemd 261) did as well, but it fires on swap alone and oomd never logs its victim, so it lost the tie-break. A lower pressure limit (30 %/10 s) changed nothing: `app.slice` `full avg10` was about 0 when swap ran out.

**A pressure-only policy can miss swap running out (2026-11-21, #1752).** `melog`, still on zram-only swap, used all 15.6 GiB of it. The kernel then killed `steamwebhelper`, a QEMU VM and `zig`, all three inside `app.slice`. oomd logged nothing all afternoon. Its test is PSI `full avg10` (`oomd.conf(5)`), and `app.slice` never stayed over 50 % for 20 s. The highest system-wide `full avg10` sampled was 30.36 (`app.slice`'s own was not recorded). All three kernel lines read `kswapd0 invoked oom-killer`, not the allocating task, because MGLRU's thrashing protection made kswapd call the OOM killer itself, not a failed allocation. In `cachyos-7.3.5-2`'s `mm/vmscan.c`, `#ifdef CONFIG_CACHY` sets `lru_gen_min_ttl = 100` (jiffies, so 100 ms at `CONFIG_HZ=1000`; mainline is 0). `lru_gen_age_node()`, which only kswapd runs, calls `out_of_memory()` when no memcg's oldest generation is older than that (#1752 step 0, 2026-11-24). That path is the kernel's global OOM killer: it picks one process by `oom_badness()` and `oom_score_adj`, not a cgroup, so `steamwebhelper` (300) went first. Two facts from `systemd-oomd.service(8)` (systemd 262.2) shape any fix:
- **Only leaf cgroups are candidates**, plus any with `memory.oom.group=1`. A kill under `rex.service` takes one `terminal-…` cgroup, not every terminal.
- **systemd 261 added `oomd.conf` rulesets**, with `Action=kill-all|kill-by-pgscan|kill-by-swap`.

Count kernel OOM kills with `journalctl _TRANSPORT=kernel`, not `-k`, which reads only the current boot. The plan, with the matrix and the field evidence, is `docs/plans/done/2026-11-22-oomd-swap-exhaustion.md`.

**In the field (#1752 step 6, 2026-11-25 to 2026-12-08), the kernel OOM killer never ran on melog or adora.** melog's swap sat at 90–100 % for most of a week with 15–35 % of RAM free, and oomd held off, as the both-under-10 % rule says it should. At 2026-12-08 18:40:19, with RAM 90.5 % used and swap 100 %, oomd logged `Marked …/app.slice/rex.service/terminal-… for killing due to memory used … and swap used …`: one leaf, nothing in `session.slice`. adora never got past 21 % swap. Five things that evidence taught:
- **"Marked … for killing" is the selection, not the kill.** In systemd 262.2 the kill is a separate step after the log line (`src/oom/oomd-util.c`, about L353–L370). To show a kill happened, find the unit's or scope's exit with an `oom-kill` result in `journalctl --user` (`Failed with result 'oom-kill'`, or `systemctl --user show -p Result <unit>` while it is still loaded). A cgroup that disappears proves nothing on its own, since a normal exit removes it too. The 2026-12-08 kill could not be corroborated, because no such exit line exists and the sampler records no cgroup names.
- **A swap kill frees no tmpfs pages.** A file in `/tmp` (`tmp.mount`, half of RAM) outlives the processes that wrote it, and its swapped pages stay swapped. On melog `/tmp` held 8.4 GiB (a Cargo `target/` among it) while `Shmem` was 0.5 GiB, and across the marking `MemAvailable` rose about 1.4 GiB while global swap free rose 776 KiB. Check `/tmp`, `/dev/shm` and `Shmem` before reading a kill's effect on swap. #1986 tracks the tmpfs side.
- **Don't attribute swap from cgroup arithmetic.** `memory.swap.current` is hierarchical, so a parent's value minus its live children's isn't a byte count for anything. `cgroup.stat`'s `nr_dying_subsys_memory` counts dying cgroups but gives no bytes.
- **`oomctl`'s per-cgroup `Swap Usage` read `0B`** for a swap-monitored `app.slice` that held 15 GiB (melog) and 1.4 GiB (adora). Read the cgroup's `memory.swap.current` instead.
- **The 30 s `swap-eval` sampler can miss the RAM peak oomd acts on.** No row on 2026-12-08 showed RAM at 90 %, because oomd polls far more often. For when oomd selected a target, trust its journal line over the rows. For whether the kill completed, see the first bullet.

**Don't port Ubuntu 26.10's `OOMScoreAdjust` tiering as is.** Ubuntu lowers `user@.service` and about 39 session units to `-500` and leaves apps at `DefaultOOMScoreAdjust=100`. A child inherits `oom_score_adj` at fork, and a scope has no exec context, so it has no `OOMScoreAdjust=` to reset it. Scopes accept only `RuntimeMaxSec`, `TimeoutStopSec` and `OOMPolicy` beyond cgroup settings (`load-fragment-gperf.gperf.in`). A compositor at `-500` would therefore pass `-500` to everything it spawns into a scope: Mod+Return's seance, nautilus, noctalia, and any spawn bind a user adds. A large build in that terminal would then outlive every app systemd started at `100`. Today every session process sits at `200` (the user manager's default), so the kernel kills the largest process, and the compositor and noctalia (~200 MB) are rarely that. Tiering needs the spawner to reset the child's value first, the way niri already restores `RLIMIT_NOFILE` for its children. It was rejected for #1216 on these grounds.

**Proof run:** `mise run oomd-test [--reuse-disk <raw>]` boots the image and checks the whole path. It starts a lingering user's manager, confirms every cgroup in `oomctl`, swap- or pressure-monitored, is some user's `app.slice`, then runs a python3 hog under `MemoryHigh=128M` in `app.slice`. The hog must be killed by oomd itself: its journal line `Marked <hog> for killing due to memory pressure for <app.slice> …` must appear, and the kernel OOM killer must not run. An idle `app.slice` sibling and a `session.slice` canary must both survive. On the first passing run (2026-10-14, image `26.08.202610141308`), oomd marked the hog when `app.slice` `full` avg10 was 92.99 %, having stayed over the 50 % limit for more than 20 s. Four details that cost runs:
- **Root's `app.slice` is listed too.** The harness's root SSH session starts `user@0.service`, and every user manager registers its own `app.slice`.
- **The image has no `runuser`.** Use `setpriv --reuid= --regid= --init-groups`.
- **`tail /dev/zero` is no hog here.** The image's `tail` is uutils, which does not buffer an endless line: it sat at 1.3 MiB with zero pressure for 180 s.
- **`MemoryMax=` won't do.** It makes the kernel's memcg OOM killer act instead of oomd; `MemoryHigh=` throttling is counted as memory PSI and leaves the kill to oomd.

**Swap-exhaustion run (#1752):** `mise run oomd-test --scenario swap [--oomd current|pre1752|ruleset|pressure30] [--parts fast,slow] [--runs N]` keeps the same harness but runs hogs with no `MemoryHigh=`, so they fill RAM and the image's swapfile. `fast` is one process at 1 GiB/s; `slow` is four units at 50 MiB/s each. A `session.slice` canary sleeps 100 ms at a time and records its worst wake-up delay, since the VM has no desktop to feel. Each run appends a row to `$XDG_STATE_HOME/krytis/oomd-test/results.tsv` (`scripts/oomd-test-analyse.py --header` lists the columns): the killer, the victim, seconds from swap ≥ 90 % to the kill, the canary's worst delay, and `app.slice` `full avg10` at the kill. It fails on a kill outside `app.slice`, a lost canary or idle sibling, or no kill in 900 s. `--oomd` writes drop-ins to `/etc` before the test user's manager starts (`pre1752` turns the swap kill back off, to compare against the old config), so the matrix configs run against one installed disk: `mise run generate-disk --size 24G` once, then `--reuse-disk`. Four things this needed, from systemd 262.2's `src/oom/oomd-manager.c`:
- **`ManagedOOMSwap=kill` needs memory *and* swap past `SwapUsedLimit=`.** Both `MemAvailable` and `SwapFree` must be under 10 % of their totals (at the default 90 %). Its candidates are descendants with more than 5 % of total swap.
- **A ruleset's `SwapUsageMax=` looks at swap only**, and `Action=kill-by-swap` chooses within the unit that set `OOMRules=` (its `prefix`). User managers may report `OOMRules=` for cgroups they own, the same uid check as the other two settings.
- **oomd never names a ruleset's victim.** It logs `Rule '<name>' conditions met for cgroup <monitored>, taking action kill-by-swap`, and the selected cgroup only reaches `log_debug`. The test takes the victim from the hog unit whose `Result` is `oom-kill`.
- **The hog's pages must compress like real memory.** A `b"\x01" * n` page (fine for the pressure run) still takes a swap slot, but compresses to almost nothing, so zswap's pool would cost almost no RAM and pressure would build unlike a desktop's. The swap hogs write pages that are half `os.urandom`, half `0x01`, about 2:1, near the 2.5:1 `swap-eval` measured on `melog`.

### noctalia runs as a user service

`elements/config/noctalia-service.bst` ships `noctalia.service` (`Slice=session.slice`, `WantedBy=graphical-session.target`, enabled by a `user-preset`). The compositor doesn't start noctalia any more (`files/umbriel/config.toml`). The point is oomd: before #1253 both compositors (umbriel and niri, removed in #1567) spawned the shell into `app.slice`, so oomd could kill the panel, launcher and lock screen in one go.

What made it work, each checked against source on 2026-10-14:
- **Environment ordering.** umbriel imports `WAYLAND_DISPLAY … UMBRIEL_SOCKET` and only then starts `umbriel-session.target`, which binds `graphical-session.target` (`sessionEnvironmentCommand` in `src/server/server.cpp`). A unit `After=graphical-session.target` therefore sees `WAYLAND_DISPLAY` and `UMBRIEL_SOCKET`.
- **`XDG_SESSION_ID` is load-bearing.** noctalia finds its logind session for the `Lock`/`Unlock` signals, brightness and logout from `XDG_SESSION_ID`, else `GetSessionByPID` (`src/dbus/logind/logind_service.cpp`). `GetSessionByPID` fails for a process under `user@.service`. `start-umbriel` imports the whole login environment first (every `ENVIRON` name), so the variable reaches the unit. A new session launcher that imports only a named list would silently break `loginctl lock-session` and lid-close locking.
- **polkit.** The agent registers with `polkit_unix_session_new(XDG_SESSION_ID)`. polkitd falls back to `sd_uid_get_display` when the caller is not in a session (`polkitbackendsessionmonitor-systemd.c`), so registering from a service works.
- **Launched apps must not inherit the cgroup.** noctalia's `launch_apps_as_systemd_services` defaults to `false` upstream. With `false`, every launched app is a child of noctalia: in `session.slice` that app escapes oomd and dies whenever noctalia restarts. `/etc/skel`'s `settings.toml` sets `true`, but only for new accounts, so `desktop/noctalia.bst` carries `patches/noctalia/launch-apps-as-systemd-services-by-default.patch`, which flips the struct default. The schema loader keeps the struct default for a missing key, and an explicit `false` still wins. noctalia only honours the setting when `/proc/self/cgroup` contains `/user@<uid>.service/` (`runningUnderSystemdUserManager`), which both the old scopes and the new service satisfy.
- **`ExecCondition=/usr/bin/sh -c '! pgrep -x -U %U noctalia'`** makes the service step aside cleanly when noctalia is already running; otherwise its single-instance lock makes one of the two exit 1 ("noctalia is already running"). It was written for niri accounts created before #1253, whose copied `startup.kdl` still spawned noctalia. That case went with niri (#1567); the condition stays as a harmless guard for any user config that starts noctalia itself. umbriel accounts never had the problem: `/etc/skel/.config/umbriel/config.toml` includes the system tier rather than copying it.
- **`Restart=on-abnormal`, not `on-failure`.** It restarts after a crash or a kill, a kernel OOM kill included, but not after exit 1, which is also the duplicate-instance exit.

`mise run oomd-test` asserts the placement (`Slice=session.slice`, `UnitFileState=enabled`) for a fresh user. It has no graphical session, so the unit never starts there. Checking it in a real session: `systemctl --user status noctalia.service`, `cat /proc/$(pgrep -x noctalia)/cgroup` (should end in `session.slice/noctalia.service`), and `journalctl --user -u noctalia -g 'logind session lock monitor active'`. Running as a service also means noctalia's own log reaches the journal for the first time. Under the compositor's spawn it went nowhere visible, and that hid a skel bug from #306 until #1253: `files/noctalia-skel/settings.toml` enabled the `cava` theme template, but the image ships no cava. The template's `apply.sh` exits 1 without `~/.config/cava/config`, so every account from skel logged `hook failed with exit code 1` on each theme apply. **Only list a `builtin_ids` template whose target app the image ships.** Check with `podman run --rm localhost/krytis:latest sh -c 'command -v <app>'` and read `/usr/share/noctalia/assets/templates/<id>/apply.sh` for what it requires. Not every template has an `apply.sh`. `luciole` (in skel since the Luciole file manager shipped, #1649) is output-only: `builtin.toml` `[templates.luciole]` has just `output_path = "$XDG_CONFIG_HOME/luciole/colors.toml"` and an `undo_hook`. The template engine creates the output's parent directory (`src/theme/template_engine.cpp`, `create_directories(outputPath.parent_path())`), so it can't fail on a fresh account that has no `~/.config/luciole`. Verified on melog 2026-11-25: adding the id to a live `settings.toml` made noctalia hot-reload and write the palette within a second. A template shaped like that needs only the `command -v` check.

Testing the `ExecCondition` skip path with a transient unit needs the numeric UID. `systemd-run -p ExecCondition=…` does **not** expand specifiers, so `%U` reaches `pgrep` literally, `pgrep` errors with exit 2, `!` turns that into 0, and the unit starts: a false pass. With `$(id -u)` and noctalia running, the unit ends `inactive` with `ConditionResult=no` ("Skipped due to 'exec-condition'"), not failed. The shipped file is loaded from disk, where `%U` does expand (`pgrep -x -U 60339` in `systemctl status`). Verified on adora on 2026-10-14.

### amd-pstate EPP default

Use `tmpfiles.d` type `w` to write `balance_performance` to all cpufreq policy sysfs paths at boot:

```
w /sys/devices/system/cpu/cpufreq/policy*/energy_performance_preference - - - - balance_performance
```

Add as `files/desktop-tweaks/tmpfiles.d/amd-pstate-epp.conf`. systemd-tmpfiles expands the glob at runtime. Requires `amd-pstate-epp` driver; linux-cachyos enables `amd_pstate=active` by default.

## falcond (PikaOS gaming performance daemon)

`elements/desktop/falcond.bst`. Upstream: https://git.pika-os.com/general-packages/falcond,
pulled through its GitHub mirror https://github.com/PikaOS-Linux/falcond — git.pika-os.com's
Cloudflare 403s GitHub Actions' own hosted-runner IP range, see `docs/skills/ci-runner.md` §
`track-bst-sources.yml` per-job gotchas.

Requires Zig 0.16.0+ (`minimum_zig_version = "0.16.0"` in build.zig.zon). All three deps
(`otter_conf`, `otter_desktop`, `otter_utils`) are `git+https://git.pika-os.com/...` — all go in
`zig-deps-git/` and are placed via `place_git_dep`. See `docs/skills/packaging-zig.md` §
pika-os git deps.

`zig build` only installs the binary. Install the service file manually from
`falcond/debian/falcond.service`. Also create `/usr/share/falcond/profiles/user/` at
**build time** (`/usr/share` is read-only at runtime in bootc — `install -d`, not
tmpfiles.d), drop a tmpfiles.d fragment for `/var/lib/falcond/` + `/etc/falcond/`, and a
systemd preset to enable `falcond.service`.

`/usr/share/falcond/profiles/user/` is falcond's compiled-in `-Duser-profiles-dir`
default — documented in falcond's own upstream README under "Build Path Options", not
something you need to reverse-engineer from `strings`. (First pass at this fix guessed
`/etc/falcond/profiles` instead, by pattern-matching against sibling `/etc/falcond`
state dirs rather than checking the README or the binary's literal path strings —
`strings /usr/bin/falcond | grep -E "^/(usr|etc|var).*falcond"` gives the real compiled
defaults directly, `config.user_profiles_dir` alone is just a misleading struct-field
symbol name, not a resolved path. Always check literal path strings or the README before
trusting a symbol name.) The build element only creates the parent
`/usr/share/falcond/profiles` (system profiles dir), never the `/user` subdir — without
it, falcond's inotify watch fails silently at startup
(`warning(event_loop): inotify: cannot watch user profiles dir: error.FileNotFound` in
`journalctl -u falcond`) and `LOADED_PROFILES` stays `0` forever, even with the daemon
otherwise fully healthy and feature-detection working (DMEM cgroup GPU region correctly
found, SCX scheduler list correctly enumerated). This is exactly the kind of failure that
looks like "service is running fine" in `systemctl status` while the daemon's actual
purpose (per-game profiles) silently never fires — `systemctl status` alone is not
sufficient verification for this daemon; check `journalctl -u falcond -b` for the inotify
warning and `cat /var/lib/falcond/status` for `LOADED_PROFILES`.

Upstream ships zero default profiles in the source tarball itself (`falcond/debian/`
contains only the systemd unit) — game profiles are entirely separate, maintained at
[PikaOS-Linux/falcond-profiles](https://github.com/PikaOS-Linux/falcond-profiles) and
pulled in at package-build time by PikaOS's own packaging (per the README's "Packaging"
section). krytis vendors the full set — see "Default game profiles (#258)" below.

Runtime: requires `power-profiles-daemon` (or `tuned-ppd`). Do NOT run alongside gamemode —
they conflict. SCX scheduler binaries (`scx_lavd`, `scx_bpfland`) are optional; falcond
feature-detects them and degrades gracefully if absent. Closes #221.

### Default game profiles (#258)

Upstream falcond ships zero default profiles in its own source tree (`falcond/debian/`
has only the systemd unit). PikaOS's real profile set lives in a separate repo,
[PikaOS-Linux/falcond-profiles](https://github.com/PikaOS-Linux/falcond-profiles) — 9
root profiles (`cs2`, `cyberpunk2077`, `ffxiv`, `hades2`, `civ7`, `factorio`, `obliv`,
`x4`, `proton`), plus `handheld/`/`htpc/` device-mode variants and `system.conf`, no
GitHub Releases (commits straight to `main`).

Vendored as a single `kind: tar` source pinned to a commit SHA (not per-file — simpler
one-ref tracking, and the whole repo is a clean `usr/share/falcond/` tree with no
collisions against krytis's own `profiles/user/` override dir). Two things that bit on
the way in:

- **BST's tar source auto-strips the single leading path component.** The GitHub archive
  is `falcond-profiles-<sha>/usr/share/falcond/...`; after staging into the source's
  `directory:`, it's just `<directory>/usr/share/falcond/...` — no `falcond-profiles-<sha>/`
  prefix survives. Don't glob for it.
- **Scope any grep/sed against this element to the specific source block.** falcond.bst
  already has several unrelated `archive/<40-hex-commit-sha>.tar.gz` sources (the
  `zig-deps-git` pins) — a loose `grep -oP "archive/\K[0-9a-f]{40}"` matches the *first*
  one in the file, not necessarily the one you mean. `mise/tasks/falcond-profiles-update`
  scopes with `grep -A2 "PikaOS-Linux/falcond-profiles/archive"` first. Caught this by
  actually running the task and diffing — it silently corrupted an unrelated
  `otter_conf` source pin on the first attempt.

Update path: `mise run falcond-profiles-update` (commit-SHA based, no release tags to
compare — different shape from `falcond-update`/`scx-loader-update`) + `track-falcond-profiles`
job in `.github/workflows/track-bst-sources.yml`, same `track-mise` pattern as every other
`kind: tar`/`kind: remote` element (`bst source track` is a no-op on these — see
`docs/skills/bst.md` § Element update path).

`LOADED_PROFILES` should read `9` with default `profile_mode: none` (the root profiles;
`handheld`/`htpc` variants only load when that config key is set). It read `0` before PR
#262 (`fix/falcond-user-profiles-dir`, merged 2026-07-04) created falcond's compiled-in
`-Duser-profiles-dir` default `/usr/share/falcond/profiles/user` at build time. The
vendored tarball here superseded that PR's single hand-vendored `proton.conf` — the full
profile set already contains it.

### Verification (on booted image)

`mise boot-test` (added by #309) boots the image headless, waits for SSH, and asserts
`systemctl is-system-running` + (with `--secure`) `bootctl status`. For deeper service
checks beyond that fixed assertion set, a host already running krytis (self-hosted dev
box) or `mise run boot-vm` + manual login remains the fastest path:

```bash
# Daemons actually alive (not just "enabled")
systemctl is-active power-profiles-daemon falcond scx_loader

# ppd: real D-Bus data, not just process presence
busctl --system get-property org.freedesktop.UPower.PowerProfiles \
  /org/freedesktop/UPower/PowerProfiles org.freedesktop.UPower.PowerProfiles ActiveProfile
powerprofilesctl list   # CLI works fine (PyGObject is packaged under system python3).
# CAUTION: if you're testing from a dev shell with a mise/uv Python venv active, PATH
# puts that venv's `python3` before /usr/bin/python3, and `powerprofilesctl`'s
# `#!/usr/bin/env python3` shebang picks up the venv instead — which lacks `gi` and
# throws ModuleNotFoundError. That's a dev-shell PATH artifact, not a packaging bug.
# Verify with `env -i HOME=$HOME PATH=/usr/bin:/bin powerprofilesctl list` to rule out
# shell contamination before concluding the CLI itself is broken.

# scx_loader: real scheduler list, not stub
busctl --system get-property org.scx.Loader /org/scx/Loader org.scx.Loader SupportedSchedulers
# CurrentScheduler == "unknown" at idle is expected (on-demand loader, nothing has called
# SwitchScheduler yet) — not itself a failure signal.

# falcond: the check that actually matters — is the profiles-dir watch healthy?
journalctl -u falcond -b --no-pager | grep -i "profiles\|inotify"
# No "cannot watch user profiles dir" warning = the directory-creation bug is fixed.
# LOADED_PROFILES: 9 is expected on krytis — see "Default game profiles (#258)" above.
cat /var/lib/falcond/status
```

### Proton-catch-all matching depends on launcher process ancestry, not filename

Ground truth from upstream source (`matcher.zig`/`scanner.zig`, cloned from
`git.pika-os.com/general-packages/falcond`), verified live against real games across
four launchers (Bottles, Faugus, Heroic, Steam):

1. Exact/case-insensitive hash-map hit: process name == a `.conf` filename stem (e.g.
   `cs2.conf` matches process `cs2`). Wins immediately, no ancestry walk.
2. Proton catch-all (`proton.conf`) only fires if the process name ends in `.exe`, is
   NOT in `system.conf`'s ignore-list (Wine launcher/updater helper exes), AND walking
   up to 10 parent PIDs via `/proc/<pid>/status` `PPid:`, some ancestor's `comm`
   contains `wine`/`reaper`/`umu-run` **or** its `/proc/<pid>/cmdline` contains the
   literal substring `proton`.

This makes matching launcher-dependent, not just "is it Wine":

- **Bottles-direct** (`bottles-cli run -p ... -b ...`) — MISS. Bottles bundles its own
  runner; nothing in its cmdline says `proton`, and `bwrap` (which Bottles always
  sandboxes through) reparents the game exe as `wineserver`'s *sibling*, not its
  descendant — severing the ancestry link entirely.
- **Faugus, Heroic, Steam** — HIT. All three either run a direct wine ancestor or
  invoke a Steam Proton compat tool (`.../Proton-CachyOS.../proton waitforexitandrun`)
  whose cmdline satisfies the substring fallback, even when also sandboxed through
  `bwrap`/pressure-vessel (Faugus/Steam both are — bwrap by itself does not break
  matching, only the *absence* of a wine/proton needle in the surviving ancestry does).

Don't assume "it's Wine so falcond will catch it" — check whether the launcher's own
invocation puts one of those literal needles in cmdline/comm within 10 hops. This
applies to every profile in the vendored set, not just `proton.conf` — native-game
profiles (`cs2.conf` etc.) match on exact process name and don't need any of this, but
anything relying on the Proton fallback does.

### dmem_protect is a no-op, and `Delegate=` cannot fix it (#260)

`dmem_protect = true` in a profile is a silent no-op on krytis, and the drop-in fix that
#260 originally proposed does not exist.

The gap is real and still present. The kernel's `dmem` controller is in root
`cgroup.controllers` and accounts for actual VRAM — on an RX 7700 XT,
`/sys/fs/cgroup/dmem.capacity` reads `drm/0000:2f:00.0/vram 17163091968` and
`dmem.current` tracks live usage — but it is enabled in no `cgroup.subtree_control`
below the root: root itself carries `cpuset cpu io memory pids`, `app.slice` carries
`cpu io memory pids`. So no `dmem.min`/`dmem.low`/`dmem.max` file exists at a game's
actual scope for falcond to write into, and falcond logs nothing when its write target
is missing.

**`Delegate=dmem` is rejected by systemd, not merely undocumented.** Re-verified on the
shipped systemd 261.2 (2026-09-07; first checked on 260.2):

```
$ systemd-analyze verify ./test-dmem.service   # [Service] Delegate=pids memory cpu dmem
test-dmem.service:6: Invalid controller name 'dmem', ignoring
```

`systemd.resource-control(5)` accepts only `cpu cpuset io memory pids` plus the `bpf-*`
controllers, and states that other kernel controllers are "not covered here yet". The
shipped pid1 binary contains no `dmem` string at all. This is not version lag a fdsdk
bump would close: systemd/systemd#37079 (`DeviceMemory{Min,Low,Max}=`) is open,
`needs-rebase`, and its author marked it draft on 2026-02-27 after a maintainer objected
that the kernel side is still in flux for anything but GPUs. As of 2026-10-01 it is still
a draft with `needs-rebase`. The only movement is discussion: on 2026-09-12 a commenter
reported NVIDIA's open kernel modules now register a dmem region
(`nvidia/<pci-id>/vidmem`), and on 2026-09-14 Werkov discussed how free-text region names
could be exposed. No new code.

The only remaining path is a manual `echo +dmem > .../cgroup.subtree_control` at every
level from root down to the app scope, re-applied per login because
`user-<uid>.slice`/`user@<uid>.service` are created fresh each session — hand-rolled
surgery on files systemd manages idempotently, so it needs real testing. That testing is
possible: any amdgpu desktop exposes the controller (numbers above are from one). #260's
2026-08 comment saying no `dmem`-bearing hardware was available reflects running the
check inside a container, where the root cgroup exposes only `cpu memory pids`; do not
repeat that measurement from a container.

### dmem_protect cgroup delegation gap (#260)

`dmem_protect = true` is set on every profile in this vendored set and does nothing on
krytis. That is not a defect in the profile set — the profiles are correct, the
controller is simply not reachable at a game's cgroup scope, and `Delegate=` cannot make
it reachable. See § dmem_protect is a no-op, and `Delegate=` cannot fix it (#260) above
for the full evidence; don't propose a `Delegate=+dmem` drop-in, it is rejected at parse
time.

## ananicy-cpp (process-class nice/ionice daemon)

`elements/desktop/ananicy-cpp.bst`. Upstream:
https://gitlab.com/ananicy-cpp/ananicy-cpp — **GitLab, not GitHub**; there is no
`github.com/ananicy-cpp/ananicy-cpp` (404s). Complementary to falcond above: falcond
only acts during an active game session, ananicy-cpp is always-on general process
classification (browsers, compilers, background daemons) via nice/ionice/sched-class/
`oom_score_adj` rules. No daemon-level overlap between the two. Closes #222.

**AUR-vs-`extra` trap.** The AUR `ananicy-cpp` page (maintainer Antoine Viallon) is
stale/orphaned, still pinned at `v1.1.1`, long after the package graduated into Arch's
official `extra` repo at `1.2.0-1` (built 2026-03-27). Check
`archlinux.org/packages/extra/x86_64/ananicy-cpp/` and the packaging PKGBUILD at
`gitlab.archlinux.org/archlinux/packaging/packages/ananicy-cpp` before trusting an AUR
page's pinned version or build flags as current — this generalizes beyond ananicy-cpp:
any package that graduates from AUR into `extra`/`community` leaves its AUR page
orphaned indefinitely, it does not redirect or get marked stale automatically.

**`fmtlib.bst` vs `fmt.bst` naming trap.** fdsdk ships fmt as
`freedesktop-sdk.bst:components/fmtlib.bst` (added 25.08.0) — the component is
literally named `fmtlib.bst`, not `fmt.bst`. Grepping for `fmt.bst` and finding nothing
leads to the wrong conclusion that fmt isn't shipped at all. Real runtime `.so`
(`libfmt.so`), so it's a `depends`, not `build-depends`, same trap documented for
`tomlplusplus` elsewhere in this file.

**`desktop/spdlog.bst` and `desktop/pcre2.bst` are both absent from fdsdk entirely** —
confirmed by paginating freedesktop-sdk's own full `components/` element tree via the GitLab API rather
than trusting web search (which came up empty/unreliable for both): spdlog is missing
alphabetically between `swig.bst` and `systemd-hwdb-maybe.bst`; pcre2 is missing
between `pciutils.bst` and `pcsc-lite.bst`. Both vendored here the same way
`desktop/nlohmann-json.bst`/`desktop/stb.bst` vendor other fdsdk gaps — `find_package`-
friendly shared-lib CMake config, `USE_EXTERNAL_*=ON`/`SPDLOG_FMT_EXTERNAL=ON` passed
from `ananicy-cpp.bst` so there is exactly one fmt runtime in the image, not spdlog's
own bundled fmt fork.

**Process-detection backend is netlink, not BPF — a deliberate divergence from the
official Arch/CachyOS packaging.** ananicy-cpp supports two mutually exclusive
backends selected by `-DUSE_BPF_PROC_IMPL`. The Arch `extra` PKGBUILD uses BPF
(`-DUSE_BPF_PROC_IMPL=ON`, pulls `libbpf` via CPM, compiles a BPF C skeleton with
`clang -target bpf` against a per-arch vendored `vmlinux.h`) — substantially heavier
build graph than anything else in `desktop/`. netlink (the default when
`USE_BPF_PROC_IMPL` is simply omitted — undefined CMake cache vars are falsy) uses a
plain `NETLINK_CONNECTOR` proc socket, zero extra build deps, and is functionally
complete per upstream's own "What works" README checklist (backend-agnostic). krytis
picks netlink on purpose — boring, no libbpf/clang/CO-RE surface to maintain, no CPM
network-fetch path to audit. Recorded in the element header, same way
`desktop/scx-scheds.bst` records its version-pin rationale.

**Config paths are hardcoded, not discoverable at runtime.** `src/main.cpp` defaults
to `/etc/ananicy.d` (`ANANICY_CPP_CONFDIR` override) and `/etc/ananicy.d/ananicy.conf`
(`ANANICY_CPP_CONF` override). `src/config.cpp` **writes** a generated default
`ananicy.conf` to `ANANICY_CPP_CONF` if absent — that path must be runtime-writable.
`src/rules.cpp` only **reads** from `ANANICY_CPP_CONFDIR` (no write calls) — read-only
`/usr/share` is fine. Same split as falcond's `/usr/share` (read-only) + `/var/lib`
(writable), but via the unit's `Environment=` (patched post-install with `sed`) since
ananicy-cpp doesn't expose these as CMake `-D` options the way falcond exposes
`-Duser-profiles-dir`:
- `ANANICY_CPP_CONFDIR=/usr/share/ananicy.d` (baked-in CachyOS rules, read-only)
- `ANANICY_CPP_CONF=/var/lib/ananicy-cpp/ananicy.conf` (auto-generated on first boot,
  `tmpfiles.d` creates the state dir)

CachyOS's own `ananicy.conf` (global settings tuning) is deliberately **not**
vendored — only the process rules (`00-cgroups.cgroups`, `00-types.types`,
`00-default/`). The binary generates krytis's own default on first boot rather than
silently adopting CachyOS-specific global tuning decisions.

**Upstream's own unit already ships real systemd hardening — verify by building and
checking, don't trust a web search.** The plan that preceded this element claimed
(sourced from a web search of third-party docs, not the actual unit file) that
ananicy-cpp ships unhardened and runs as unrestricted root, matching falcond's
posture. That was wrong: `bst artifact checkout` of the actual built element shows
v1.2.0's `ananicy-cpp.service` carries a real, scoped `CapabilityBoundingSet=`
(`CAP_SYS_NICE CAP_SYS_RESOURCE CAP_DAC_READ_SEARCH CAP_SYS_ADMIN
CAP_DAC_OVERRIDE` — not full root), plus `ProtectSystem=full`, `ProtectHome=yes`,
`PrivateDevices=yes`, `NoNewPrivileges=yes`, `MemoryDenyWriteExecute=yes`, and a
`MemoryHigh=`/`MemoryMax=` cgroup limit. krytis's `install-commands` only append two
`Environment=` lines after `[Service]` (via `sed`) — they land after all of the
above, so nothing here strips or weakens it. No hardening gap to close, and no
parity claim with falcond holds either way. Corrected in the #222 vuln-exposure
check follow-up; the earlier claim is preserved as a lesson, not repeated.

**pcre2 is not a real fdsdk gap — it's shipped under `bootstrap/`, not
`components/`.** The original plan vendored `desktop/pcre2.bst` on the strength of
"absent from freedesktop-sdk's `components/`" alone. fdsdk ships pcre2 as
`freedesktop-sdk.bst:bootstrap/pcre2.bst` (autotools, JIT-enabled, with its own
`exclude: ['*-RC*']` — the same RC-exclusion trap
documented in `docs/skills/bst.md` § excluding a bad tag, discovered independently
here before finding fdsdk already does it) — pulled into literally every image via
`runtime-gnu.bst` → `bootstrap/grep.bst` (`grep -P`). A second vendored pcre2
collides at build time ("not permitted to overlap", every header/`.so`/man page) —
caught by actually building the element, not by `mise validate` (which only resolves
the graph, it doesn't stage a sandbox). **Check freedesktop-sdk's `bootstrap/` element
directory as well as its `components/` before concluding fdsdk doesn't ship something.** Depend on
the existing bootstrap element directly instead (`core/openssh.bst`'s
`bootstrap/libxcrypt.bst` dependency is the existing precedent for this).
The vulnerable `pcre2-10.47` pin this surfaced was tracked as issue #812 and fixed
upstream, never here: freedesktop-sdk 26.08.2 bumped that element to
`pcre2-10.48-0-g7978954d`, closing CVE-2026-89160/89161, and krytis inherited it with
the junction bump in PR #993. That is the *intended* resolution path for anything under
a junction — `docs/skills/dakota.md` rules out carrying a `patch_queue` on one, because
a junction-level patch invalidates every downstream element's cache key rather than
just the patched piece.

**`sed` needs an explicit `bootstrap/sed.bst` build-depend — it isn't in
`runtime-gnu.bst`.** `runtime-gnu.bst` = `runtime-minimal.bst` (glibc, symlinks,
gcc-libs, utf-locale) + `bash` + `coreutils`. `sed` is its own separate GNU package,
not part of coreutils, and nothing in this element's dependency chain happens to
pull it in transitively otherwise (unlike `grep`, which rides in via `libselinux`).
gnome-build-meta's `core-deps/systemd-base.bst` carries this same explicit
`bootstrap/sed.bst` build-depend for the same reason — check what a `sed`/`awk`/
`grep`/`diffutils` call in `install-commands` actually needs before assuming
`runtime-gnu.bst` covers it.

**Overriding `config: install-commands:` on a `kind: cmake` element replaces the
plugin's real install step — `%{install-extra}` does not restore it.**
`%{install-extra}` is not "re-run the default install commands"; it's fdsdk's
license-file harvester (`include/install-extra.yml`), auto-appended by a
project-wide `elements: cmake: config: install-commands: (>):` override *after*
whatever list an element defines — every plain `kind: cmake` element in this repo
gets it for free without ever writing `%{install-extra}` itself. The real cmake
install invocation is the `%{make-install}` variable
(`env DESTDIR="%{install-root}" cmake --build %{build-dir} --target install`).
Writing `'%{install-extra}'` as if it were that step is a silent no-op — the build
and link succeed, `install-commands` "succeeds", and the element caches a
near-empty artifact with no compile-time signal that anything is wrong; only
checking out the artifact (or the next consumer failing to find the binary) catches
it. Any `kind: cmake`/`autotools`/`meson` element that overrides `install-commands`
to inject a post-install step (patching a file the build produces, as here) must
include `%{make-install}` (or the buildsystem's equivalent) explicitly, run before
the custom step that depends on its output — and should *not* also add
`%{install-extra}` itself, since fdsdk already appends it project-wide for these
plugin kinds. `kind: manual` is the one case that genuinely needs the elements in
this file to write `'%{install-extra}'` themselves — it's absent from
`install-extra.yml`'s auto-append list.

**Two `git_repo` sources in one element, tracked together.** `ananicy-cpp.bst` carries
both the daemon source (`gitlab:ananicy-cpp/ananicy-cpp.git`, `track: v*`) and CachyOS's
rule set (`github:CachyOS/ananicy-rules.git`, `track: '*.*.*'`, real GitHub releases —
unlike `PikaOS-Linux/falcond-profiles`, no bespoke commit-SHA tracker needed). A single
`bst source track desktop/ananicy-cpp.bst` call updates both `ref:` fields in one PR —
no second mise task. Known quirk: `.github/workflows/track-bst-sources.yml`'s PR-body
step derives `UPSTREAM_SLUG` from the first line matching `url:\s+github:`, which finds
the CachyOS rules source, not the GitLab-hosted daemon — the generated PR body's
"Source"/"Compare" links describe the rules update, not the daemon update, whenever
both bump together. Cosmetic only; the actual `ref:` resolution for both sources is
correct regardless.

### Verification

`systemctl is-active ananicy-cpp` (expect `active`), unit preset-enabled by
`71-krytis-ananicy-cpp.preset`. Confirm rules actually loaded, not just "service is
running" — mirrors the falcond `LOADED_PROFILES` lesson above:
`journalctl -u ananicy-cpp -b` should show rule/type file load counts from
`/usr/share/ananicy.d`. Confirm `/var/lib/ananicy-cpp/ananicy.conf` gets
auto-generated on first start — proves the writable-state-dir `Environment=` override
took effect, not upstream's compiled-in `/etc` default.

## scx_loader (sched-ext D-Bus scheduler loader)

`elements/desktop/scx-loader.bst`. Source: https://github.com/sched-ext/scx-loader

**Repo disambiguation:** `sched-ext/scx-loader` is a *separate* repo from `sched-ext/scx` (the
full scheduler monorepo). The D-Bus loader service is also bundled inside the monorepo but the
standalone repo is the right source for an isolated package. Use `scx-loader`, not `scx`.

Provides `org.scx.Loader` on the system D-Bus. falcond calls it for per-game CPU scheduler
switching. Requires kernel sched-ext support (present in linux-cachyos). Closes #228.

Packaged as `kind: manual` + `kind: cargo2` (Rust/cargo2 strategy A — see `docs/skills/bst.md`
§ Rust / Cargo Projects). Uses `buildsystem-make.bst` in `build-depends` (linker).

Install targets from the upstream source tree:
- `services/scx_loader.service` → `%{indep-libdir}/systemd/system/`
- `services/org.scx.Loader.service` → `%{datadir}/dbus-1/system-services/`
- `configs/org.scx.Loader.conf` → `%{datadir}/dbus-1/system.d/`
- `configs/org.scx.Loader.xml` → `%{datadir}/dbus-1/interfaces/`
- `configs/org.scx.Loader.policy` → `%{datadir}/polkit-1/actions/`
- `configs/scx_loader.toml` → `%{datadir}/scx_loader/config.toml`

## scx-scheds (sched-ext scheduler binaries — #590)

`elements/desktop/scx-scheds.bst`. Source: https://github.com/sched-ext/scx — the monorepo the
scx_loader repo-disambiguation note above tells you *not* to use for the loader itself. This
element is the legitimate reason that monorepo is in the graph at all: the actual scheduler
*binaries* only exist there, never in the standalone `scx-loader` repo. It builds only 3 of the
13 upstream schedulers, not the full workspace:
`scx_lavd` (gaming/latency) and `scx_bpfland` (interactive) — the two `stacks/desktop.bst`'s own
falcond comment already names — plus `scx_cosmos`, upstream's own `default_sched`
recommendation. `cargo build -p scx_lavd -p scx_bpfland -p scx_cosmos`, not `--workspace`.

**Pinned to v1.1.2, not the newer v1.1.3.** v1.1.3's `scx_lavd` causes massive freezes on 7.2.x
kernels — krytis ships `linux-cachyos` 7.2.6 (`elements/core/linux-cachyos.bst`'s `version:`
variable; it was 7.2.2 when this was written), still on the affected line. Sibling fork
zirconium-hawaii's `gamerslop/scx-scheds.bst` hit this first
and carries the same `exclude: [v1.1.3]` on its `git_repo` source with the same comment — verify
independently before ever dropping the exclude, don't just trust that a later scx release fixed
it without re-checking against whatever kernel line krytis is on by then.

**No `default_sched`/`default_mode` is set, in `scx_loader`'s config or any falcond profile.**
This was a real decision, not an oversight (see issue #590's own framing): shipping the binaries
closes the actual reported hole — `scx_loader` had nothing to `exec` — without opting the system
into a scheduler swap by default. `busctl ... StartScheduler su scx_lavd 0` still works today;
it's just not automatic. Making any scheduler the default is a user-visible behavioral change
(AGENTS.md's Design Gate) left to a future, explicit decision.

**Toolchain, derived from actually tracing upstream's `build.rs` chain, not copied wholesale from
zirconium-hawaii's own (full-workspace) `gamerslop/scx-scheds.bst`:**
- `scx_utils`/`scx_arena`'s `build.rs` (via the `scx_cargo` crate's `ClangInfo`/`BpfBuilder`)
  shells out to `clang` directly (`clang -target bpf -c ...`) and never calls `bpftool` — vmlinux.h
  ships pre-generated inside `scx_utils`'s own `vmlinux.tar.zst`, decoded at build time with the
  pure-Rust `ruzstd` crate. `freedesktop-sdk.bst:components/bpf-maybe.bst` (bpftool + vmlinuxh) is
  therefore **not** a dependency here, unlike gnome-build-meta's `core-deps/systemd-base.bst`,
  whose bpf-framework build does need it.
- `libbpf-rs`'s default feature is `vendored-libbpf`: it compiles libbpf from a bundled source
  snapshot against the *system's* libelf/zlib (`components/elfutils.bst`, `components/zlib.bst`
  in `build-depends`, for headers). **Verified 2026-09-07 via a completed sandboxed build:**
  despite the feature name suggesting a dynamic link, `ldd` on the resulting `scx_lavd` shows no
  `libbpf.so` — only `libelf.so.1`, `libz.so.1`, `libzstd.so.1`, `libgcc_s.so.1`, `libm.so.6`,
  `libc.so.6`. libbpf is linked **statically** into each binary, not dynamically as originally
  assumed when this element was authored. `freedesktop-sdk.bst:components/libbpf.bst` is
  therefore *not* required in `depends:` for a SONAME to resolve at runtime — it is currently
  kept anyway (harmless, just an unused runtime dep) pending confirmation that no BPF-skeleton
  codepath `dlopen`s it under a flag this 3-scheduler subset doesn't exercise. Don't re-derive
  the "needs libbpf.so at runtime" assumption for a future scheduler addition without re-running
  `ldd` against the actual built binary — the crate/feature name is not a reliable signal here.
- `scx_utils` build.rs also uses the `bindgen` crate as a library (not the `bindgen` CLI tool —
  `components/rust-bindgen.bst` is unrelated here, that's for consumers who shell out to a
  `bindgen` binary). `bindgen`'s `clang-sys` dependency dlopens `libclang.so` at build-script run
  time; `freedesktop-sdk.bst:components/llvm.bst` in `build-depends` supplies it (same component
  freedesktop-sdk's `components/rust-bindgen.bst` depends on for the same reason), alongside the
  `clang` binary itself for the two points above.
- Reverse-dependency-checked against the pinned commit's full workspace `Cargo.lock` (BFS closure
  from `scx_lavd`/`scx_bpfland`/`scx_cosmos`) before trusting or dropping any of zirconium-hawaii's
  full-workspace deps: `libseccomp` is pulled in only by `scx_rustland_core` (the `scx_rustland`
  scheduler), `protobuf`/`jq` only by `scxtop`/`perfetto_protos` — none reachable from this
  element's 3-scheduler subset, so none of the three are declared here. Re-run the same closure
  check (`cargo metadata`-equivalent BFS over `Cargo.lock`'s `dependencies` arrays) before adding
  a 4th scheduler to the subset; don't assume the current dependency set still covers it.

The `kind: cargo2` source vendors crates.io tarballs for the **entire workspace** `Cargo.lock`
(what `python3 files/scripts/generate_cargo_sources.py` and `bst source track` both always
produce — there's no per-package-subset mode), even though only 3 of ~30 workspace members
actually get compiled. That's expected and matches every other cargo2 element in this repo —
the extra vendored tarballs cost fetch/disk, not build time, since `cargo build -p` only compiles
what the resolved dependency graph of the requested packages actually needs.

Update path: `kind: git_repo` + `track: v*`, `manual-merge` group in `track-bst-sources.yml`
(option (a) of AGENTS.md's update path gate — no separate mise task, unlike `scx-loader-update`,
because this source is `git_repo` not `kind: tar`).

**Verification status: built and lint-passed 2026-09-07.** `mise run build --pull` (full
`generate-image-version` → `load-image` → `lint` pipeline) completed clean: BuildStream 901/901
subtasks, 0 failed; `desktop/scx-scheds.bst`'s `cargo build --release --frozen --offline -p
scx_lavd -p scx_bpfland -p scx_cosmos` succeeded in 8m25s; `bootc container lint` passed (13
checks, 1 skipped) on both the `load-image` and `lint` stages. Confirmed in the resulting image:
`/usr/bin/scx_lavd`, `scx_bpfland`, `scx_cosmos` present, executable, valid ELF. This is the
first successful sandboxed build of this element — see the libbpf-linkage correction above,
which the build made possible to verify.

## Kernel Tuning — config/desktop-udev.bst

`config/desktop-udev.bst` installs kernel configuration files from `files/desktop-tweaks/`. It covers:

| Directory | Install path | Purpose |
|---|---|---|
| `udev/` | `/usr/lib/udev/rules.d/` | Audio PM, HPET perms, SATA link power, I/O schedulers, `cpu_dma_latency` perms |
| `modprobe.d/` | `/usr/lib/modprobe.d/` | amdgpu force-load for GCN 1.0+ |
| `modules-load.d/` | `/usr/lib/modules-load.d/` | ntsync autoload |
| `tmpfiles.d/` | `/usr/lib/tmpfiles.d/` | THP tuning (`thp.conf`, `thp-shrinker.conf`) and the amd-pstate EPP hint (`amd-pstate-epp.conf`, #220) |
| `sysctl.d/` | `/usr/lib/sysctl.d/` | Kernel parameter overrides |

**CachyOS sysctl overrides.** CachyOS ships a hardened kernel with `kernel.unprivileged_userns_clone=0`. This disables the sandbox in Flatpak apps (bubblewrap) and Chromium/Electron. `files/desktop-tweaks/sysctl.d/99-userns.conf` re-enables it. The pattern for any future CachyOS sysctl override is the same: add a `.conf` file under `files/desktop-tweaks/sysctl.d/` and it is installed automatically by the loop in `desktop-udev.bst` — except the current element installs `sysctl.d/99-userns.conf` explicitly (no glob loop yet). Add a glob loop if a second sysctl file is needed.

Reference: `elements/config/desktop-udev.bst`. Closes #224.

**Verify a udev rule's `GROUP=` reference before shipping it.** *Source: dakota `02bb985`
— "fix(image): create plugdev and nintendo_switch groups for udev rules".* A udev rule
containing `GROUP="somegroup"` for a group that doesn't exist on the image does **not**
error at rule-load time or device-plug time — the device node silently falls back to
`root:root` ownership, with no log message anywhere. fdsdk/gnome-build-meta only create
the groups their own components need; a third-party udev rule set (vendor hardware rules —
security keys, game controllers, flashing tools) referencing an app-specific group needs
that group created explicitly (a `g <name> -` line in a `sysusers.d` drop-in) alongside the
rule. Krytis's own udev rules today (`config/desktop-udev.bst`'s audio-pm rule, plus any
future addition) only reference groups fdsdk already creates, so this isn't broken now —
but check this proactively for any new vendor rule set rather than discovering it via
silent root-ownership.

## WirePlumber: PC-speaker can silently become the default audio sink after resume

*Source: dakota `a5e9152` — "fix(audio): disable PC-speaker WirePlumber sink".*

The kernel's `snd_pcsp` (PC-speaker ALSA) driver stays loaded for console beeps.
WirePlumber's default ALSA-card enumeration exposes it as a real audio sink, and after
suspend/resume it can silently become the *default* sink — producing a 37 kHz mono
fallback that sounds exactly like broken/no audio, with no error anywhere in the stack.
This is real desktop hardware behavior, not distro-specific — krytis ships
wireplumber+pipewire in `stacks/desktop.bst` the same way dakota does, so any krytis
machine with an active PC-speaker driver can hit the same post-resume glitch.

Fix is a WirePlumber ALSA monitor rule that disables the device from desktop audio policy
without unloading the kernel driver (console beeps still work):

```
# /etc/wireplumber/wireplumber.conf.d/51-disable-pcsp.conf (or main.lua.d/ depending on
# WirePlumber version — check which config format fdsdk's wireplumber.bst ships)
monitor.alsa.rules = [
  {
    matches = [
      { device.name = "alsa_card.platform-pcspkr" }
    ]
    actions = {
      update-props = {
        device.disabled = true
      }
    }
  }
]
```

Not yet ported as a krytis element — this section records the fix and the trigger
condition; port it as a small `kind: manual` config element (same shape as
`config/gtk-settings.bst`) if/when the glitch is actually observed on krytis hardware.

## ALSA UCM: freedesktop-sdk ships none, so Intel SOF mics record silence

*Found 2026-11-18 on a ThinkPad T14 Gen 4 (`sof-hda-dsp`), #1664.*

freedesktop-sdk 26.08 has `alsa-lib`, `alsa-plugins` and `sof-firmware`, but no
`alsa-ucm-conf`, so `/usr/share/alsa/ucm2` is missing. Without UCM, WirePlumber puts SOF cards
on the generic `stereo-fallback` profile. Its source opens only PCM 0 (HDA Analog, the
headset jack). The internal mic is on the DMIC PCMs (`hw:<card>,6` "DMIC" and `,7`
"DMIC16kHz"), and nothing turns on `Dmic0 Capture Switch`, so it stays off. The symptoms are
a silent default mic and a lit mic-mute LED, with no error anywhere. Turning the switch on
alone doesn't help, because the fallback source still reads the wrong PCM.

- **Diagnose:** `wpctl status` / `pactl list cards` shows the active profile as
  `output:stereo-fallback+input:stereo-fallback`. `cat /proc/asound/pcm` lists the DMIC PCMs.
- **Fix (image):** gnome-build-meta packages it as `gnomeos-deps/alsa-ucm-conf.bst`, and
  `alsa-utils` lives in its `freedesktop-sdk-extra.bst` junction. Both are in
  `stacks/base-system.bst` and follow the gnome-build-meta pin.
- **Live workaround on an image without them:** switch `Dmic0 Capture Switch` on (with
  `amixer`, or ctypes against libasound if `alsa-utils` is missing too). Then
  `pactl load-module module-alsa-source device=hw:<card>,6` and make that the default source.
  The workaround is lost at logout.

## noctalia config paths — no /etc fallback

Unlike Umbriel (`/etc/xdg/umbriel/` as a live tier-2 fallback, see
`config/umbriel-config.bst`), noctalia has **no system-wide `/etc` config path**. Verified by
inspecting the live binary (`strings /usr/bin/noctalia`) and checking `/etc/xdg/noctalia`
(absent). It only reads `$XDG_CONFIG_HOME` (default `~/.config`) for shell config, and its
mutable *state* — including `settings.toml`, the `.setup-complete` first-run marker, and
downloaded community palettes/themes — lives in `$XDG_STATE_HOME/noctalia`
(`~/.local/state/noctalia`, not `~/.config/noctalia`). This is a noctalia-specific split from
the usual XDG config/state convention — check state dir first when looking for its settings.

Because there's no live `/etc` fallback, seeding defaults for new accounts means
`/etc/skel` (`config/noctalia-skel.bst`), copied at account-creation time only —
a one-shot copy, not a synced default like Umbriel's. Existing users are unaffected; new users'
copy diverges from image updates immediately, since it's just a plain file in their homedir
after that. This applies equally to `useradd` and to the `homectl firstboot`-created
initial user (`docs/design/first-boot-setup.md`): `homectl`'s `--skel=` defaults to
`/etc/skel/` when unset, same as `useradd`'s. Verified on a real first boot
(2026-08-06), not just from the man page — the homed-created account's encrypted
home contained `.bashrc`, `.profile`, `.local/state/noctalia` and the then-shipped
`.config/niri/*.kdl` files, matching `/etc/skel` exactly.

`settings.toml` is a **partial override** — noctalia merges missing keys against its own
built-in defaults, so skel only needs to declare the keys being overridden.

Community palettes (`source = "community"` in `[theme]`) are normally fetched from network
on first use and cached under `community-palettes/`. If a community palette is set as the
default in skel, bundle its JSON there too, or first login needs network to resolve the
theme. **Filename gotcha:** noctalia names cached palette files by percent-encoding the
palette name — e.g. palette `"Rose Pine Moon"` is cached as literal filename
`Rose%20Pine%20Moon.json` (percent signs literally in the filename, not real spaces). Match
this exactly or the lookup misses.

## noctalia plugins: enabling in skel, and daemon-backed plugins like bazaarsearch

Plugins are **installed but inactive by default** — noctalia's `official` and `community`
git sources are pre-wired in `files/noctalia-skel/settings.toml` (`[[plugins.source]]`),
but nothing in either source runs until listed by fully-qualified `<author>/<plugin>` id
under `[plugins].enabled` in the same `settings.toml`. krytis enables none by default
(`enabled = [ ]`, since #1909):

```toml
[plugins]
enabled = [ "dumbasaroc/bazaarsearch" ]   # example: how a default would be added
```

Same one-shot-skel caveat as everything else in this file (see above) — existing accounts
need the key added to their own `~/.local/state/noctalia/settings.toml`, or toggled on via
Settings → Plugins, to pick up a newly-enabled default plugin. The reverse holds too: an
account seeded while a plugin was a default keeps it enabled after the default goes.

**A plugin that shells out to an external D-Bus service needs that service reachable** —
enabling the plugin only makes the *launcher provider* available. `bazaarsearch` (#763)
queries Bazaar's `org.gnome.Shell.SearchProvider2` via `busctl --user call
io.github.kolunmi.Bazaar.SearchProvider …`. Upstream's plugin docs recommend starting
`bazaar-daemon` at session start, and krytis did that from `files/umbriel/config.toml`
`autostart` until #1909. It isn't needed: Flatpak exports
`io.github.kolunmi.Bazaar.SearchProvider.service` to
`/var/lib/flatpak/exports/share/dbus-1/services/`, and the session bus activates it on the
plugin's first call. Verified on melog on 2026-12-05: after `flatpak kill
io.github.kolunmi.Bazaar`, `busctl --user call io.github.kolunmi.Bazaar.SearchProvider
/io/github/kolunmi/Bazaar/SearchProvider org.gnome.Shell.SearchProvider2
GetInitialResultSet as 1 firefox` returned 17 ids, and the user journal logged `Activating
service name='io.github.kolunmi.Bazaar.SearchProvider' requested by … busctl`. Check the same
before adding an `autostart` for any other daemon-backed plugin.

Bazaar itself is a `--system` flatpak (`files/flatpak-preinstall/flatpak-preinstall.sh`,
#66), not a BST element — nothing to add to the dependency graph for this class of plugin.
Flatpak updates don't depend on the daemon either: `starlit-update.timer` and
`starlit-update-user.timer` run `flatpak update --system` and `--user` (#1909).

### Hardware-backed plugins: read what the plugin executes, not `dependencies`

*Source: #1220 (MX Control).*

A plugin's `plugin.toml` `dependencies =` field is informational only, as mx-control's own
comment says. To find what a plugin needs from the host, read its backend: what it `spawn`s,
which interpreter, and what that imports.

MX Control (`gamaraan/mx-control`) runs `python3 backend/mxctl.py serve`, through
`backend/run` in krytis's copy (§ Carrying a patch on a noctalia plugin). Both use
the bare name `python3`, so it gets whatever is first on noctalia's `PATH`, which in
the session is `/usr/bin/python3`. `import_solaar()` imports Solaar's `logitech_receiver.{base,device,receiver,
settings_templates,base_usb}` and `solaar.configuration`. Through `settings_templates` →
`diversion`, that loads `pyudev`, `evdev`, `psutil`, `yaml`, `typing_extensions` and
`gi.require_version("Gdk", "3.0")` at import time. Solaar's `install_requires` lists more
(`python-xlib`, `dbus-python`, `pycairo`), but nothing on this path imports them. So
`desktop/solaar.bst` declares exactly the imported set, plus `sdk/gtk+-3.bst` for the
typelib (a `floor` row in `gtk3-audit`; see `docs/plans/2026-09-30-gtk3-realistic-floor.md`
§ Solaar: a floor consumer through GObject introspection).

Importable is not usable. With Solaar importable but no udev rule, `mxctl.py discover`
returned `"installed": true, "accessible": false`: every `/dev/hidraw*` is
`crw------- root root`. Solaar's `42-logitech-unify-permissions.rules` tags Logitech hidraw
(`046d` over USB, `0005:046D:*` over Bluetooth) `uaccess`, so logind gives the seat user an
ACL. `71-logitech-gdu.rules` from `desktop/game-devices-udev.bst` only covers the F310/F710
gamepads. Check with `getfacl /dev/hidrawN` (a `user:<you>:rw-` entry) after a replug.

**Run manual checks with `/usr/bin/python3`, not `python3`.** In a shell with mise
activated (any krytis checkout), `python3` is the project `.venv`'s 3.12, which can't see
the system 3.14 site-packages. There, `mxctl.py discover` reports `"installed": false,
"importError": "logitech_receiver not found"` on an image where the plugin works fine.

**`discover` and `status` answer different questions.** `discover` only scans hidraw, so
it always reports `"readonly": true` and `"settings": []`, even when everything works.
Settings come from `status`, through Solaar. While the plugin is enabled, `mxctl.py serve`
holds `$XDG_RUNTIME_DIR/omarchy-mx/mxctl.lock`, and `status` just returns serve's
`status.json` snapshot. To see what the panel sees, read that file with `jq`.

**After a receiver replug, settings can stay empty until a refresh.** Verified 2026-10-15
on a G915 TKL (Lightspeed `046d:c547`). The snapshot kept `"online": true, "settings": []`
until something else triggered a read. Likely cause, from the journal timestamps and the
code (not reproduced): serve re-reads every device when the hidraw topology changes, but the
keyboard's HID++ link only came up 23 s after its USB node did, and `load_settings()`
swallows the error. Right-click on the bar widget (its `refresh` action) re-reads. This is
a plugin bug, not carried; verifying the cause is #1292.

**The device-name filter dropped PRO-series mice.** `describe_device()` skips any device
`is_mx_name()` rejects, and its `\bg ?pro\b` token missed Solaar's "PRO X Wireless". The
mouse, and with it the only DPI setting, never reached the panel. krytis carries the fix;
see the next section. Check for this whenever `solaar show` lists a device the panel
doesn't.

**A `/dev/hidrawN` path that exists can be a different device.** The kernel reuses the
numbers, so after a receiver replug another of its interfaces can get the old receiver's
path. Solaar also closes its descriptor after a failed read or write but keeps the number,
and the next `open()` can return that number. Until 2026-12-28 MX Control only checked that
the path exists. It kept the old receiver beside the new one, both on one descriptor, and
every device showed up twice, offline and without settings. To check a handle, compare
`os.fstat(fd)` with `os.stat(path)`. One good replug proves little, since it depends on
timing and on which numbers are free: replug several times, and leave the keyboard asleep
for some of them. Its settings must come back without a refresh.

**Re-applying settings after a reconnect turned a G915's backlight off.** Since mx-control
0.2.5, serve's `reapply_saved()` writes every saved setting in `~/.config/solaar/config.yaml`
back to a device that reset or came back online, within `RESET_CHECK_SEC` (10 s). Solaar's
"LED Control" switch (`rgb_control`, or `led_control` on older lighting) is one of them.
Turned on, it hands the lighting to the host, which must then paint the zones. Only the
Solaar app does that; serve doesn't, and it skips `color`-kind settings anyway. So with
`rgb_control: true` saved, the keyboard went dark after every reconnect, and selecting a
profile in the panel brought it back because writing `onboard_profiles` returns the lighting
to the device. krytis's copy skips both switches (verified on a G915 TKL,
2026-12-18). When lighting changes after a reconnect, compare the device's saved
`config.yaml` entry with what `reapply_saved()` writes before suspecting Solaar.

**Test a patched plugin copy with `noctalia msg plugins source add`, not by editing
`settings.toml`.** noctalia keeps the config in memory and writes it back when a plugin is
disabled or enabled, so a `[[plugins.source]]` block added to
`~/.local/state/noctalia/settings.toml` by hand while noctalia runs is silently dropped and
the old copy keeps running. Instead: copy `/usr/share/noctalia/plugins/mx-control` to
`<dir>/mx-control`, apply the patch, run `noctalia msg plugins source add <name> path <dir>`
(it lands after `krytis`, so it wins), then `noctalia msg plugins disable` and `enable`
`gamaraan/mx-control`. Confirm with `pgrep -af 'mxctl.py serve'` that serve runs from
`<dir>`. `noctalia msg plugins source remove <name>` and another disable/enable undo it.

### Battery charge limit on a ThinkPad: `battery-threshold` works as is

*Source: #1775. Verified 2026-11-25 on a ThinkPad T14 Gen 4 (`thinkpad_acpi`) running
krytis 26.08.202611242106.*

Check which sysfs file a charge plugin writes, because the drivers don't share one.
`charge-mode` (`neoscaler/charge-mode`) only writes `charge_types`, which
`ideapad-laptop` creates and `thinkpad_acpi` doesn't. On a ThinkPad it shows `N/A`.
`thinkpad_acpi` creates `charge_control_{start,end}_threshold` and `charge_behaviour`
instead. Two community plugins write `charge_control_end_threshold`:
`damian-ds7/battery-threshold` and `piero-93/battery-power-management`. Read the battery's
attributes first (`ls /sys/class/power_supply/BAT0/`).

`battery-threshold`'s `setup_rules.sh` works on krytis without changes, including for a
homed user. It runs `groupadd battery_ctl` and `usermod -aG battery_ctl $USER`, then
installs `/etc/udev/rules.d/99-battery-threshold.rules`, which runs `chgrp battery_ctl` and
`chmod g+w` on the end threshold. Writes work from the next login. Before that, test with
`sg battery_ctl -c '…'`. See `docs/skills/bst.md` § Passwordless sudo for a client that
self-elevates for why `usermod -aG` works for a homed account. Three details:

- The group gets GID 1000, a regular-user GID, because the script doesn't pass `-r`.
- The rule only covers the end threshold. A driver that enforces `start <= end` rejects an
  end value below the start threshold with `EINVAL`. The start threshold is 0 here, so it
  doesn't matter, but on hardware where firmware sets start to 95 (the case in
  community-plugins#1535) it does. `battery-power-management` handles this since 1.1.0.
- The group, the membership and the rule all live in `/etc`, so they survive image updates
  through bootc's three-way `/etc` merge.

**The ThinkPad firmware keeps the threshold. The plugin doesn't need to.** At 80 %, the limit
survived a reboot with the plugin disabled (`noctalia msg plugins list` showed it
`disabled`), and the threshold's sysfs ctime matched udev's boot-time `chgrp` rather than
any write. While enabled, the plugin's `service.luau` `check_status()` only writes the
saved `threshold.txt` value back when it differs from the current one, so on this hardware
it never writes at login. Removing the bar widget doesn't disable the plugin. Its service
keeps running until the plugin itself is disabled.

### Carrying a patch on a noctalia plugin: image element + `path` source

*Source: #1220.*

A git-sourced plugin is fetched and materialized at runtime under
`~/.local/state/noctalia/plugins/`, so a patch has nowhere to go. To carry one, ship the
plugin from the image instead. `desktop/noctalia-plugin-mx-control.bst` is the pattern:
`git_repo` on `starlit-os/noctalia-plugins` (no tags, so `track: refs/heads/main`) and an
install step that copies only `<plugin>/` to `/usr/share/noctalia/plugins/`. A `[[plugins.source]] kind = "path"` named `krytis`,
listed after `community` in `files/noctalia-skel/settings.toml`, serves that directory.

**The fixes are commits in starlit-os/noctalia-plugins, not `kind: patch` files here.**
Until 2026-12-28 krytis tracked community-plugins and carried four patches. Each upstream
bump could stop them applying, and other systems couldn't use them. That repo has one
directory per plugin with the plugin's own history merged in, so an upstream update is a
`git merge` there (its README has the commands), and krytis gets it as a track PR. To
change the plugin, open a PR there. A bump counts as first-party, so it skips the track
cooldown: read the upstream changes when merging them there, since nothing here holds
them back.

Why this works, checked against the pinned noctalia ref `07c8bc7`
(`src/scripting/plugin_manager.cpp` `applyPluginSourcesToRegistry`,
`plugin_source_paths.cpp`, `plugin_id.h`):

- **Precedence.** For a duplicate id, a later `[[plugins.source]]` beats an earlier one, and
  the implicit `local` dev source (`~/.local/share/noctalia/plugins/`) beats them all. The
  path source has to come after `community`.
- **Layout.** A path source with no `catalog.toml` is scanned for `*/plugin.toml`. The
  plugin's files are read from `<location>/<id after the slash>`, so `gamaraan/mx-control`
  lives in `/usr/share/noctalia/plugins/mx-control`.
- **Read-only is fine.** Only git sources are ever exported or written. Path sources are
  "externally owned", and noctalia's update and remove do nothing to them. Plugin updates
  arrive as track PRs on the element.

Costs: every commit to the repo moves the ref, whichever plugin it is for. The track
matrix's `subdir:` keeps those from opening PRs that don't touch the plugin (`docs/skills/bst.md` § Tracking one directory of a monorepo: `subdir:`).
As with all skel changes, existing accounts don't get the source. Add it by hand with `noctalia
msg plugins source add krytis path /usr/share/noctalia/plugins`. Add the TOML block only
while noctalia isn't running: it rewrites `settings.toml` from memory on the next plugin
change and drops a block added under it.

**Proposing a plugin patch upstream** follows community-plugins' PR template, which a bot
enforces. An update to a plugin must bump its `version` in `plugin.toml`. A PR that touches
somebody else's plugin is converted to draft until that plugin's author replies. See
`docs/design/upstream-ai-policies.md` § community-plugins. Work from the
`kitten-lily/community-plugins` fork. noctalia-dev/community-plugins#1073 is the worked
example.

For mx-control, three upstream repos are involved. The plugin's home is gamaraan/noctalia-mxcontrol,
which its author syncs with community-plugins' `mx-control/` both ways (its #5 took
community-plugins#1073; its #6 took the catalog's 0.2.4 back). Its `backend/` is a
hash-checked copy of zachwilke/omarchy-mxcontrol (`UPSTREAM.md`). Since 0.2.5
(community-plugins `da3056d`) `mxctl.py` is no longer byte-identical: the plugin carries
one local change of its own, `reapply_saved()`, and `UPSTREAM.md` lists it. That change
edits serve's idle-wait line, the same line the zachwilke/omarchy-mxcontrol#16 backport
edits. Expect a merge conflict each time either side touches serve's main loop. So a Luau
fix goes to either plugin repo, but a backend fix has to merge in omarchy-mxcontrol first,
then be re-copied into the plugin, where the local change is re-applied by hand. A merged PR in gamaraan/noctalia-mxcontrol is not an
omarchy-mxcontrol merge. krytis can take a fix from any of them by merging it into
starlit-os/noctalia-plugins, but it can only drop its own copy once the fixes reach
community-plugins, since `community` would serve the plugin then (#2048).

**Testing a plugin patch on real hardware before building an image.** Copy the plugin into
the `local` dev source (`cp -a ~/.local/state/noctalia/plugins/materialized/community/<plugin>
~/.local/share/noctalia/plugins/`) and patch it there. `noctalia msg plugins list` should
show the id as `[local]`. noctalia hot-reloads a path source's Luau files when they change
(journal: `hot reload: reloaded service`), so UI patches show up at once. The plugin's
Python helper does not reload. To pick up a backend change, run `noctalia msg plugins
disable <id>` then `enable <id>`. Disable stops serve, and enable launches a fresh one from
the current copy. That needs mx-control 0.2.3 or later, which merged
noctalia-dev/community-plugins#1073 (#1313; krytis carried it as a patch until 2026-10-21).
Before 0.2.3, `onExit` ran `pkill -TERM -f '^python3 [^ ]*/mxctl\.py serve$'`, but serve's
command line starts with `/usr/bin/python3`, so the pattern matched nothing. The old serve
kept the helper lock and a fresh heartbeat, and each serve the re-enabled service launched
exited on that lock. On 2026-10-17 a serve from a deleted local copy survived three
disable/enable cycles and went away only on relogin. With a copy older than 0.2.3 running,
kill serve instead: `pkill -f 'mxctl\.py serve'`.
The service relaunches serve from the current copy once `status.json`'s `ts` is more than
90 s old (`HELPER_RESTART_SEC`; checked every 10 s). Measured: killed 17:30:43, relaunched
17:32:14. Confirm the path with `pgrep -af 'mxctl.py serve'`. The `[plugins]` log shows each
scan loading the community copy first and the local copy overriding it; the local copy is
the one that runs. **A new local copy doesn't replace the running service.** `plugins list`
shows `[local]` as soon as the copy lands, but the service that is already running keeps the
previous copy's Luau until the plugin is disabled. That first disable runs the *old* copy's
`onExit`. On 2026-10-19 the image's then-unpatched pattern left serve running after the first
disable. The journal logged `started service` only on the following enable, and every
disable after that killed serve. So run one disable/enable before testing anything in
`onExit`. mx-control's `tests/shared_test.lua` runs with plain `lua` (`/usr/bin/lua`) from
the plugin root. Delete the local copy once the image carries the patch, or it keeps
shadowing the image's copy. Kill its serve as well.

**Debugging only the backend needs no override.** The service treats any serve holding the
lock as alive, because liveness is the heartbeat and not a process match. Copy the plugin
anywhere (`/tmp`), instrument `backend/mxctl.py`, kill the running serve, and start
`/usr/bin/python3 <copy>/backend/mxctl.py serve` in a terminal straight away. The widget then
shows the copy's snapshot, and its stderr is visible. Kill it when done, and the service
relaunches its own serve after 90 s. #1292's cause was pinned this way, by logging the
`except` blocks in `load_settings()`.

**A Lightspeed receiver answers pings for an asleep device.** Solaar's `Device.ping()`
on a paired but asleep child (the G915 TKL behind `046d:c547`) raises `NoSuchDevice` in
about 3 ms. That is the receiver's own HID++ 1.0 `UNKNOWN_DEVICE` error, and it doesn't
wake the device: the lighting stayed off through about 90 pings in 3 min. `Device.ping()`
catches only `NoReceiver`, so the exception reaches the caller, and `dev.online` keeps the
`True` set at pairing. Treat `NoSuchDevice` as a definite offline. Falling back to
`dev.online` there made zachwilke/omarchy-mxcontrol#16's 2 s retry re-read the asleep
keyboard every tick (fixed in krytis's copy). Separately, `online=True` with
`_protocol=None` is normal right after a replug, before the device's HID++ link is up. The
kernel's `logitech-hidpp-device …: HID++ 4.2 device connected.` line marks when it is.

### Plugin notifications are toast-only: 6 s, no history, dropped under DND

`noctalia.notify(title, body)` and `noctalia.notifyError(title, body)` (Luau) both end in
`NotificationManager::addInternal()` with `origin = Internal`, `persistInHistory = false`,
`timeout = kDefaultNotificationTimeout` (6000 ms) and `dndPolicy = Respect`. `notifyError`
only raises the urgency to `Critical`; it changes none of the rest. So a plugin alert:

- auto-dismisses after 6 s, critical or not;
- never reaches notification history (`shouldTrackHistory()` keeps internal notifications
  only when `persistInHistory` is set);
- is discarded outright while Do Not Disturb is on (`notification_toast.cpp` erases pending
  `Respect` toasts), and with no history entry it is simply gone.

Verified against the pinned fork ref `91c8c02` (`src/scripting/luau_host.cpp` `luau_notify`,
`src/notification/notifications.h`, `notification_manager.{h,cpp}`). noctalia's own alerts
that must not be missed opt out of this with knobs the plugin API does not expose: calendar
reminders set `persistInHistory = true`, the battery warning uses `DndPolicy::ShowToast`.

For an alert whose value is lost if missed, a plugin should run
`notify-send --urgency critical …` through `noctalia.runAsync` instead (`/usr/bin/notify-send`
is in the image; `umedbazarov/crashes` does exactly this). That arrives over D-Bus as an
`External` notification, and external ones are kept in history; DND still hides the toast.
Check this before recommending a third-party plugin for anything alert-shaped.

**Plugin API range.** The pinned noctalia accepts `plugin_api` 3–32
(`kOldestSupportedPluginApiVersion`/`kCurrentPluginApiVersion` in
`src/scripting/plugin_api.h`); a catalog row above that is held back to an older release or
marked incompatible. Re-read that header after a noctalia bump rather than trusting this
number.

## Disk health: udisks2 exposes SMART without root

**Decision for #726 (2026-10-12): SMART-failure alerts are built on udisks2.** A system-side
watcher on udisks2's SMART properties (plus btrfs device stats) writes to the journal under a
fixed `MESSAGE_ID`, which covers headless/SSH use. A session-side listener on that message
sends `notify-send --urgency critical` (see § Plugin notifications are toast-only above for
why not `noctalia.notify`). Rejected: reviving `gsd-disk-utility-notify` (option 2 in #726),
and `gustav0ar/drive-health` as the alert path (below). Implementation is tracked in #726;
once it lands, this paragraph must describe what shipped, not the plan.

**udisksd already reads SMART as root and publishes it to unprivileged callers.**
`gnome-build-meta.bst:core-deps/udisks2.bst` is in the image via `core/gvfs-daemon.bst`.
NVMe drives carry `org.freedesktop.UDisks2.NVMe.Controller` on their
`/org/freedesktop/UDisks2/drives/<id>` object: properties `SmartCriticalWarning` (`as`, empty
when healthy), `SmartTemperature` (`q`, Kelvin), `SmartPowerOnHours`, `SmartUpdated`, all
`emits-change`, so a watcher can subscribe instead of polling. `SmartGetAttributes` returns
the full health log (`avail_spare`, `spare_thresh`, `percent_used`, `media_errors`,
`num_err_log_entries`, `unsafe_shutdowns`, `temp_sensors`, `wctemp`/`cctemp`, …). Verified
2026-10-12 on `26.08.202610102045` as a normal user in the active session, with no polkit
prompt:

```bash
busctl --system tree org.freedesktop.UDisks2 | grep drives/
busctl --system introspect org.freedesktop.UDisks2 /org/freedesktop/UDisks2/drives/<id> | grep Smart
busctl --system call org.freedesktop.UDisks2 /org/freedesktop/UDisks2/drives/<id> \
  org.freedesktop.UDisks2.NVMe.Controller SmartGetAttributes 'a{sv}' 0 --json=short
```

Limits seen on that machine:

- **SATA** drives get `org.freedesktop.UDisks2.Drive.Ata` (`SmartFailing`,
  `SmartNumBadSectors`, …) via libatasmart (`components/libatasmart.bst`, `/usr/bin/skdump`).
  Not observed live, because the test machine has no SATA disk.
- **USB-bridged** disks expose no SMART interface at all: the `ConnectionBus "usb"` drive
  had only `org.freedesktop.UDisks2.Drive`. That is a coverage gap for any udisks2-based
  design.
- An **inactive** session (SSH) has not been tested against the udisks2 polkit policy. The
  system-side watcher runs as root, so this only matters for ad-hoc `busctl` checks.
- `smartctl` is **not** in the image and the udisks2 path does not need it. smartmontools
  exists in `freedesktop-sdk-extra` if that changes (docs/skills/zirconium-hawaii.md).
- noctalia core has no udisks2 code (`grep -ri udisks src/` empty at `91c8c02`).

**Why not `gustav0ar/drive-health`** (community plugin v1.2.7, the only SMART plugin in either
catalog as of 2026-10-12). It is a good panel to suggest for *viewing* drive details. It is
the wrong alert path on krytis:

- It reads SMART only through `smartctl`. Without it, the plugin's own collector
  (`drive-health/scripts/collect_raw.sh` in noctalia-dev/community-plugins) emits
  `"smart":[]` and the plugin is limited to inventory, sysfs temperatures and free space.
  Its "install missing dependency" card knows pacman/apt/dnf/zypper/apk/xbps/emerge only.
- "Full SMART" mode runs `pkexec bash <user-owned plugin dir>/packaging/install-system-collector.sh`,
  which installs scripts to `/usr/local/libexec/noctalia-drive-health/` (`/var/usrlocal` on
  krytis) and a unit and timer to `/etc/systemd/system`, with the user's primary GID baked
  into the unit. That is root-owned host state outside the image, installed from a
  git-pulled plugin.
- Shipping that collector in the image instead fights the plugin: it compares the installed
  `collector_version` with its own and asks the user to reinstall whenever upstream bumps it.
- Alerts go through `noctalia.notify`/`notifyError`, so they are the 6 s, no-history,
  DND-dropped kind described above. The only lasting signal is its bar widget, if placed.
- All health logic is Luau inside the desktop session; the root unit only collects raw
  JSON (`StandardOutput=null`), so nothing reaches the journal when nobody is logged in.

## Bluefin's Bazaar curated list

Bluefin's curated Bazaar page, the candidate source for #245, is
`system_files/bluefin/etc/bazaar/curated.yaml` in **projectbluefin/common**. Don't look
for it in dakota, which doesn't configure Bazaar, or in the legacy `ublue-os/bluefin`
repo. A search of the legacy repo is how #245 first concluded that Bluefin had "no
positive list".

krytis mirrors that list as candidates in `docs/design/bazaar-curated-candidates.md`.
The last-mined common SHA sits in an HTML-comment marker in the same file. The rows that
aren't struck through are what krytis's own page ships, in `files/bazaar/curated.yaml`
(`elements/config/bazaar-config.bst`; see `docs/skills/bst.md` § Bazaar curated config
and the host-etc permission for the wiring and how to test it).
`mise run bazaar-recommends-diff` reports what has changed since that SHA, and the
`bluefin-bazaar-recommends` skill (`.claude/skills/bluefin-bazaar-recommends/`) does the
refresh. Non-obvious points:

- **The schema changed under the file.** projectbluefin/common#1155 moved from the legacy
  `css:` + `category:` + bare `appids:` layout to Bazaar 0.9's typed rows
  (`banner:` / `section:` + `appids: list:`). Bluefin's own
  [`bazaar.md` skill](https://github.com/projectbluefin/common/blob/main/docs/skills/bazaar.md) says
  older Bazaar crashes on the modern schema. krytis's `curated.yaml` has to match the
  Bazaar version that Flathub currently ships.
- **Some Bluefin picks only work because of Bluefin's install hooks.** VS Code, VSCodium,
  Zed and the JetBrains IDEs are listed, then intercepted by `bazaar.yaml` + `hooks.py`
  and redirected to Homebrew. krytis has neither, so those rows can't be copied as they
  are.
- **Krytis preinstalls Flatpaks in one place since #1947:**
  `files/flatpak-preinstall/flatpak-preinstall.sh` (Bazaar and Zed, #1319), on first boot.
  Fisherman's ISO also baked in 11 more from Bluefin's list (Papers, Loupe, Showtime, Flatseal
  and others), so a system installed from it has them and one installed from the current ISO
  doesn't.
- **flathub.org is blocked from the cloud-agent sandbox.** The Flathub API
  (`/api/v2/appstream/<id>`) works on a dev machine only. From the sandbox, get app
  summaries from the AppStream metainfo in the `github.com/flathub/<id>` packaging repo,
  or from the upstream repo it builds. Always sanity-check the name, because an upstream
  tree's first metainfo is often a vendored dependency's.

## Zed's Flatpak runs on the host, not in its sandbox

krytis ships Zed as the Flathub `dev.zed.Zed`, preinstalled by
`files/flatpak-preinstall/flatpak-preinstall.sh`. It replaced the native `desktop/zed.bst`
in #1319. Measured on a booted image on 2026-10-20 (Flatpak `v1.24.2`, commit `13dba90e`):

- **The editor escapes at startup.** `flatpak run dev.zed.Zed` starts `/app/bin/zed-wrapper`
  (ide-flatpak-wrapper), which execs `/app/bin/zed`, Zed's CLI. The CLI then re-runs
  `/var/lib/flatpak/app/dev.zed.Zed/…/files/libexec/zed-editor` on the host through
  `flatpak-spawn --host` (the `org.freedesktop.Flatpak` talk-name), as a child of
  `systemd --user`. `readlink /proc/<pid>/ns/mnt` is the same for the editor, its LSPs, its
  terminal shell and a host shell. Only `FLATPAK_XDG_*_HOME`, `LD_LIBRARY_PATH` and
  `ZED_*` cross over. Everything else comes from the host, and Zed reads PATH from a login
  shell in the project directory, just as native Zed does.
- **So toolchains behave as they did natively.** rust-analyzer used the rustup toolchain
  from a project `mise.toml`, basedpyright ran on the mise `node`, and the terminal is a host
  `/bin/bash` with the gcr `SSH_AUTH_SOCK`. FIDO2 commit signing from the Git panel worked.
  The `org.freedesktop.Sdk` runtime and `--socket=ssh-auth` are never used. The Flathub
  README documents `ZED_FLATPAK_NO_ESCAPE=1` to keep the editor sandboxed. With it set the
  runtime matters, and host tools need `host-spawn`.
- **There is no sandbox to rely on.** The escape is the default, so the editor runs
  unconfined as the user. That is the same exposure as the native binary. What changes is
  who vouches for updates (Flathub instead of krytis review) and that Zed's bundled libraries
  are no longer in the image SBOM or the image vulnerability scan.
- **`LD_LIBRARY_PATH` reaches every process Zed starts**, the terminal included. It points
  at the host path of the app's `/app/lib`. That's harmless only because the manifest's
  `libdir: /app/libflatpak` ("Work around Zed's broken sandbox escape") leaves `/app/lib`
  holding an empty `debug/` directory. The editor's own libraries load through RPATH from
  `/app/libzed`. If a future manifest puts `.so` files back in `/app/lib`, host programs run
  from Zed's terminal will load them. After bumps that look odd, check with
  `ls /var/lib/flatpak/app/dev.zed.Zed/current/active/files/lib`.
- **Settings live in `~/.var/app/dev.zed.Zed/config/zed`.** Data, extensions and the LSPs
  Zed downloads live in `~/.var/app/dev.zed.Zed/data/zed`. The Flatpak never reads native
  `~/.config/zed` (right after install, its config dir held only `themes/`). By the
  owner's decision, krytis ships no migration unit. The release note's command is
  `mkdir -p ~/.var/app/dev.zed.Zed/config && cp -a --update=none ~/.config/zed ~/.var/app/dev.zed.Zed/config/`,
  which merges into the existing directory without overwriting anything there.
- **There's no `zed` command.** `/var/lib/flatpak/exports/bin` is not on PATH in krytis's
  login shell, so neither `zed` nor `dev.zed.Zed` resolves. Use
  `flatpak run dev.zed.Zed`. That was the owner's call too: no `/usr/bin/zed` wrapper.
- **The Wayland app_id is `dev.zed.Zed`** (read with `niri msg windows`, before #1567). A
  window rule written for the native `zed` app_id has to match it too.
- **`agent refused operation?` on a Git-panel commit is not the Flatpak.** Once it showed up
  while another session was waiting on the same FIDO2 key for its PIN and touch, and the
  retry succeeded. Diagnose it as for any commit: `docs/skills/workflow.md` § `agent refused
  operation` is a missed touch window, not a broken setup.

## Apps launched from noctalia share its cgroup — one app's OOM kills the shell

By default (`launch_apps_as_systemd_services = false`) noctalia `fork`+`exec`s launcher,
dock, and taskbar launches, so every app it starts stays in noctalia's own transient
scope — `app-niri-noctalia-<pid>.scope` under niri's `spawn-at-startup` (where this was
found, before #1253 and #1567). That
scope is a single systemd unit with `OOMPolicy=stop` (the `DefaultOOMPolicy`), so:

1. Kernel OOM-kills *any* process in the scope (the app, not noctalia).
2. systemd logs `<scope>: The kernel OOM killer killed some processes in this unit`
   and, per `OOMPolicy=stop`, stops the unit — `SIGTERM` to every survivor.
3. noctalia's main loop exits only on `SIGTERM`/`SIGINT` (`s_shutdownRequested`), logs
   `closing bar surfaces for clean shutdown`, and tears down. The bar, dock, tray, and
   notification state all die with it. `spawn-at-startup` does **not** respawn it.

The scope's exit line reads `Failed with result 'oom-kill'` with the *scope's* combined
memory peak, which reads as "noctalia leaked GiBs" — it is not. Attribute the memory to
`task=` in the kernel `oom-kill:` line, and cross-check the coredump size.

Fix, shipped in `config/noctalia-skel.bst` since 2026-08-11:

```toml
[shell]
launch_apps_as_systemd_services = true
```

noctalia then launches through `systemd-run --user --slice=app.slice
--property=ExitType=cgroup --unit=app-<name>@<uuid>.service` (`src/core/process/process.cpp`,
`startSystemdService`). Each app is its own unit, so an app OOM stops only that app, and
per-app limits become possible via drop-ins in
`~/.config/systemd/user/app-<desktop-id>@.service.d/` (e.g. `MemoryMax=` for an editor
that indexes large trees). `ExitType=cgroup` is why launcher-script apps (vscode-style)
don't exit early.

**Skel only reaches new accounts** (see the section above) — existing users must add the
key to `~/.local/state/noctalia/settings.toml` themselves. noctalia picks it up live:
`[config] reloading …/settings.toml` appears in `~/.cache/noctalia/noctalia.log`.

Same trap applies to *how noctalia itself is started*: launching it from a terminal puts
it in that terminal's scope (`app-ghostty-surface-transient-<pid>.scope`), so closing the
terminal — or an OOM inside it — takes the bar with it. Restart it detached instead:

```shell
systemd-run --user --unit=noctalia --slice=app.slice --collect -p OOMPolicy=continue noctalia
```

Verification recipes:

```shell
# Which cgroup did a launched app land in? (want app-<name>@<uuid>.service, not the shell's scope)
cat /proc/$(pgrep -n <app>)/cgroup

# Reproduce the policy itself: a sibling OOM inside one scope SIGTERMs the survivors
systemd-run --user --scope --slice=app.slice -p MemoryMax=64M -p MemorySwapMax=0 \
  sh -c 'trap "echo SURVIVOR_GOT_SIGTERM; exit 0" TERM; (exec python3 -c "
b=bytearray()
while True: b.extend(b\"x\"*(4<<20))") & sleep 30'

# Check any settings.toml (unknown keys, bad values, syntax) without restarting the shell
noctalia config validate [path]
```

Incident of record (2026-08-11): `zed-editor`, launched from noctalia's launcher, was given
`/var/home/lily` as a project root — ~6.7M inodes, 4.5M of them in `~/.local/share/containers`
— blew past `fs.inotify.max_user_watches` (274125), rescan-looped
(`fs::fs_watcher: filesystem watcher lost sync for many files`, 1400 lines in 29 s), reached
18.7 GiB anon RSS, and triggered a global OOM. noctalia was SIGTERM'd by the chain above and
then segfaulted during teardown in `Calculator::~Calculator` → `__gmp_randclear`
(libqalculate/libgmp) — the still-latent upstream destructor bug from
[noctalia#3213](https://github.com/noctalia-dev/noctalia/issues/3213), which was closed by
fixing that reporter's exit trigger, not the double-clear. Any clean noctalia shutdown after
the launcher panel has been constructed can still dump a core on the way out; it is cosmetic,
but it makes `coredumpctl` blame noctalia for someone else's OOM.

## A noctalia theme template can orphan the system compositor config (#490, #982)

noctalia's compositor theme templates create the compositor's user config when it
doesn't exist yet, holding nothing but an include of the palette. Because the
compositor's config lookup is first-match, that stub then hides the system-wide
config for good: every krytis keybind, window rule and environment variable goes
silently, with no error or log line. It first hit niri (#490: `assets/templates/niri/apply.sh`
wrote a one-line `~/.config/niri/config.kdl`, fixed by seeding `/etc/skel`), and then
Umbriel (#982). The live fix is `config/umbriel-skel.bst`: § The niri port, and the
tier-1 seed that makes it reachable (#982). Any new compositor template enabled in
`files/noctalia-skel/settings.toml` needs the same check: read its `apply.sh` for a
"create if missing" branch, and seed the file it would create.
