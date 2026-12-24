# Shrink GTK3 to its realistic floor

**Issue:** #641 · **Status (2026-11-15): in progress.** Done:
- step 0 (#1030), step 1 (#1031) and step 2 (#1032), all on 2026-10-01;
- step 4's libportal and gnome-desktop half (#1074) and step 5a's libdecor half (#1075), both on 2026-10-06 in #1115;
- step 5a's plymouth half (#1035), `elements/overrides/plymouth.bst`, once its PR clears the Breakage Gate;
- step 6 (#181): #1889 adopted xdg-desktop-portal-gtk4 for Access, Notification, Inhibit and Email (#1927), then removed xdg-desktop-portal-gtk from the image.

Step 3 (#1033) is deferred (decision 2026-10-15): no beta and no `main` snapshot. It waits for the first non-beta GTK4 release of Disks, or for gnome-build-meta to ship the GTK4 version, whichever comes first (§ Step 3). That keeps step 4's libcanberra half (#1034) blocked. Step 5b (#1036) is open.

GTK3 ships in the image for 15 different reasons (#641 has the full map). Three of them krytis
cannot change today: zen-browser, Proton Pass and `xdg-desktop-portal-gtk`. Native Equibop
was a fourth until #1194 replaced it with a flatpak.
Steps 0–5 remove every other one, after which GTK3 ships *only* because of those three.
Step 6 investigates replacing xdg-desktop-portal-gtk, the only one of the three that krytis
controls. It is done: #1889 replaced it with xdg-desktop-portal-gtk4, so the floor is now
zen-browser, Proton Pass and Solaar.

Solaar (#1220) joined the floor on 2026-10-14 by a Design Gate decision, not because krytis
can't change it. It has a known exit, a small carried patch, which is deliberately not taken
while the other floor apps keep GTK3 in the image. See
[Solaar: a floor consumer through GObject introspection](#solaar-a-floor-consumer-through-gobject-introspection).

Each step is independently landable as its own PR, in the order given, and each has a
sub-issue under #641. Steps 1–4 are cheap and self-contained. Step 5 is the expensive one.
Step 6 is research that ends in a Design Gate decision.

## Non-goals

- **Removing `xdg-desktop-portal-gtk` in this plan.** Step 6 (#181) finds and evaluates a
  replacement. Removal waits for the human's pick of backend (see [Why xdg-desktop-portal-gtk stays](#why-xdg-desktop-portal-gtk-stays)).
- **`gtk+-3` itself.** Leave gnome-build-meta's element alone. `-Dbroadway_backend=false` would
  drop `broadwayd` and `im-broadway.so`, but overriding `sdk/gtk+-3.bst` rebuilds 61 elements
  (measured below) for two files.
- **`desktop/adw-gtk3.bst`, `config/gtk-settings.bst`.** They theme GTK3 for the floor apps and
  stay as long as those do.
- **Anything against gnome-build-meta or freedesktop-sdk.** The upstream candidates at the end
  are proposals only (AGENTS.md § Third-party repositories).
- **Portal routing and the Secret portal.** These are real but not GTK3, and are filed
  separately: #1027 (dead `portals/niri.portal`), #1028 (no `impl.portal.Secret` backend;
  niri routes it to the absent gnome-keyring), #1029 (Umbriel routes almost everything to
  gtk or nothing). #1029 decides how much of xdp-gtk the Umbriel session depends on, so step 6
  reads it first.

## Baseline (measured 2026-09-30, `main` @ `88fba34`)

Junctions: fdsdk `freedesktop-sdk-26.08.2-0-g32c5fea7`, gnome-build-meta
`51.0-6-g5ec987b6`. Image: `localhost/krytis:latest` built the same day.

Ship set: runtime closure of `oci/krytis/stack.bst` (634 elements). Its members whose
`runtime-deps` name `gnome-build-meta.bst:sdk/gtk+-3.bst` (fdsdk's `components/gtk3.bst`
resolves to it through `elements/freedesktop-sdk.bst` `overrides:`):

| Element | GTK3-linked ELF in the image | Removed by |
|---|---|---|
| `desktop/zen-browser.bst` | `/usr/lib/zen-browser/{libxul.so,libmozgtk.so,gfxtest,updater}` | floor |
| `desktop/equibop.bst` | `/usr/lib/equibop/equibop` | floor; element removed in #1194 |
| `gnome-build-meta.bst:core-deps/xdg-desktop-portal-gtk.bst` | `/usr/libexec/xdg-desktop-portal-gtk` | floor (#181) |
| `desktop/gnome-disk-utility.bst` | `/usr/bin/gnome-disks`, `/usr/bin/gnome-disk-image-mounter` | step 3 |
| `gnome-build-meta.bst:core-deps/libhandy.bst` | `libhandy-1.so.0` | step 3 (only consumer is gnome-disks) |
| `gnome-build-meta.bst:core-deps/xdg-user-dirs-gtk.bst` | `/usr/bin/xdg-user-dirs-gtk-update` | step 2 |
| `gnome-build-meta.bst:sdk/libportal.bst` | `libportal-gtk3.so.1` (zero consumers) | step 4 |
| `gnome-build-meta.bst:core/gnome-desktop.bst` | `libgnome-desktop-3.so.21` (consumers: only its own `/usr/libexec/gnome-desktop-debug/test-*`) | step 4 |
| `gnome-build-meta.bst:core-deps/libcanberra.bst` | `libcanberra-gtk3.so`, `gtk-3.0/modules/libcanberra-gtk3-module.so`, `/usr/bin/canberra-gtk-play` | step 4 |
| `freedesktop-sdk.bst:components/libdecor.bst` | `libdecor/plugins-1/libdecor-gtk.so` | step 5a |
| `freedesktop-sdk.bst:components/plymouth.bst` | `plymouth/renderers/x11.so` | step 5a |
| `freedesktop-sdk.bst:components/gstreamer-plugins-good.bst` | `gstreamer-1.0/libgstgtk.so` | step 5b |
| `freedesktop-sdk.bst:components/gstreamer-plugins-base.bst` | none (declared edge only, `-Dexamples=disabled`) | step 5b |

GTK3 consumers the graph query does **not** show:

| File | Owner | Why the graph misses it | Handled by |
|---|---|---|---|
| `/usr/lib/proton-pass/Proton Pass` | `desktop/proton-pass.bst` | the element declares only `runtime-gnu.bst`, even though the binary needs GTK3 | step 1 |
| `gstreamer-1.0/libgstgtkwayland.so` | `components/gstreamer-plugins-bad.bst` | finds GTK3 through plugins-base's runtime edge | step 5b |

Build-only, ships nothing: `gnome-build-meta.bst:sdk/libibus.bst`,
`gnome-build-meta.bst:sdk-deps/ibus.bst` (reached only through sdl3's `build-depends`).

The mechanism behind most rows: fdsdk builds with `-Dauto_features=enabled` and
gnome-build-meta with `--auto-features=enabled`. Every GTK3 backend whose meson option
defaults to `auto` is therefore **on** whenever GTK3 is in the sandbox. That covers libportal's
`backend-gtk3`, gstreamer's `gtk3`, libdecor's `gtk` and plymouth's `gtk`. gnome-desktop's
`legacy_library` is a plain boolean that defaults to `true`.

Do not measure with `files/fakecap-manifest.tsv`: it has no rows for
`desktop/gnome-disk-utility.bst` or `core-deps/libcanberra.bst`. Use step 0's task.

## Mechanisms (verified while writing this plan)

**Overriding a gnome-build-meta element works, and a redirect costs no rebuild.** Adding
`core-deps/xdg-user-dirs-gtk.bst: freedesktop-sdk.bst:components/xdg-user-dirs.bst` under
`elements/gnome-build-meta.bst` `config.overrides:` gave these results:

- `bst show --deps run gnome-build-meta.bst:core/nautilus.bst` listed
  `freedesktop-sdk.bst:components/xdg-user-dirs.bst` in place of `xdg-user-dirs-gtk`.
- `%{full-key}` of `core/nautilus.bst` stayed `b9f00495…` (it is a `runtime-depends:` edge).
- `%{full-key}` of `sdk/gtk.bst` stayed `30eb86e1…`, so adding the override entry does not
  perturb keys elsewhere.

This is the first gnome-build-meta-namespace override in krytis. The entry belongs in
`elements/gnome-build-meta.bst`, **not** `elements/freedesktop-sdk.bst`. The old "never in
`elements/gnome-build-meta.bst`" rule in `docs/skills/bst.md` § Mirroring a junction element
to patch its *source* was about systemd-base, which is referenced through the fdsdk namespace.
This plan's PR scopes that rule and adds § Overriding a gnome-build-meta-namespace element
and § Default-`auto` meson features are *on* in both junctions.

**Disabling the option is not enough; the dependency line must go too.** Every mirror in
steps 4–5 must remove `sdk/gtk+-3.bst` / `components/gtk3.bst` from `depends:`. A mirror that
only flips the option stops *linking* GTK3 but keeps it in the runtime closure, so the image
still ships it and step 0's graph half still reports the element.

**Mirror rules already in `docs/skills/bst.md`, all of which apply:**

- Copy the body; never use a cross-junction `(@)` include (§ Mirroring a junction element to
  patch its *source*).
- Re-namespace sibling deps. Replace `buildsystems/meson.bst` /
  `(@): include/gcc-for-recc.yml` the way `desktop/gnome-disk-utility.bst` does. Drop
  `target_arch`/`channel` conditionals (§ Overriding a Single freedesktop-sdk Component
  Element, steps 2–3).
- Keep the artifact layout identical. For each mirror, check whether a `kind: filter` with an
  `overlap-whitelist` consumes it before deciding on `project_licensedir` (§ Moving an element
  between projects moves its licence tree).
- The mirror resolves its variables in *krytis's* project scope. Diff
  `mise run bst -- show --deps none --format '%{vars}'` of the upstream element against the
  mirror, and pin any `meson-global` / `conf-global` difference (the `auto_features` setting
  above is exactly such a value).

**Rebuild cascade per override** (fixpoint over build scope, i.e. `build-depends` plus their
runtime closures, excluding stacks/oci/config; from the same graph dump):

| Override | Dependents that rebuild |
|---|---|
| xdg-user-dirs-gtk (redirect) | 0 |
| libportal | 1 (`core/nautilus.bst`) |
| gnome-desktop | 2 (nautilus, xdg-desktop-portal-gnome) |
| libcanberra | 1 (gnome-disk-utility; seance too until #1868) |
| plymouth | 1 (`core/initramfs.bst`) |
| libdecor | 7 (sdl3, sdl2-compat, ffmpeg, gstreamer-libav, codecs-extra ffmpeg/libde265/libheif) |
| gstreamer-plugins-good | 1 (`core/gst-thumbnailers.bst`) |
| gstreamer-plugins-bad | 35, incl. `sdk/gtk.bst` |
| gstreamer-plugins-base | 53, incl. `sdk/gtk.bst`, libadwaita, gstreamer-plugins-rs, pipewire, niri, noctalia |
| all of steps 4–5 together | 50 distinct |
| `sdk/gtk+-3.bst` (rejected) | 61 |

No upstream artifact cache can serve krytis keys anyway (`project.conf`, x86_64_v3), so this
is a one-time rebuild into the bow cache, not a permanent cost.

## Step 0 — `mise run gtk3-audit` (measurement and ratchet) · #1030

Lands first, so every later step has a before/after and a regression guard.

`mise/tasks/gtk3-audit` (python3, like `mise/tasks/ghostty-update`):

1. **Graph half.** Run `mise run bst -- --no-colors show --deps all --format
   '%{name}|%{runtime-deps}' oci/krytis/stack.bst`, compute the runtime closure of
   `oci/krytis/stack.bst`, and report every member whose runtime deps include
   `gnome-build-meta.bst:sdk/gtk+-3.bst`.
2. **Image half.** Re-exec under `podman unshare` when not root, then
   `podman image mount ${IMAGE:-localhost/krytis:latest}`. Walk `usr/` (skip `usr/lib/debug`),
   and for each ELF (check the `\x7fELF` magic) read `DT_NEEDED` with `readelf -d`. Flag
   `libgtk-3.so.0`, `libgdk-3.so.0`, `libgailutil-3.so.0`, `libhandy-1.so.0`,
   `libcanberra-gtk3.so.0`, `libportal-gtk3.so.1` and `libgnome-desktop-3.so.*`. Unmount in a
   `finally`.
3. **Two allowlists** in the task, one for elements and one for path globs. Each row carries a
   reason and the step that removes it. The task **fails on any hit not in the allowlist**, and
   **fails on any allowlist row with no hit**. The second rule is the ratchet: a step that
   removes a consumer must delete its row, or the audit goes red.

Initial allowlist = the baseline tables above, so the task passes on `main`. Every later step
deletes its rows in the same PR.

**Verify:** passes against today's image. Delete one row and it fails, naming that row's
file. Add a bogus row and it fails as stale.

**Docs:** row in the `docs/skills/mise.md` task table. A short § in `docs/skills/bst.md`
explaining that a graph query misses undeclared DT_NEEDED consumers (Proton Pass,
plugins-bad) and that an ELF scan does not.

## Step 1 — Proton Pass declares its runtime deps · #1031

`elements/desktop/proton-pass.bst` `depends:` is only `runtime-gnu.bst`, yet `Proton Pass`
links:

```
libgtk-3.so.0 libnss3.so libnssutil3.so libsmime3.so libnspr4.so libatk-1.0.so.0
libatk-bridge-2.0.so.0 libatspi.so.0 libcups.so.2 libxkbcommon.so.0 libasound.so.2
libdbus-1.so.3 libudev.so.1 libgbm.so.1 libX11 … libxcb  (RPATH $ORIGIN → libffmpeg.so bundled)
```

It was the same set as Equibop's. #1031 copied the then-native `desktop/equibop.bst`'s
`depends:` block and its comments (that element was removed in #1194): gtk3, nss,
at-spi2-core, libxkbcommon, alsa-lib, cups, dbus, systemd, and
`extensions/mesa/mesa.bst` for `libgbm.so.1`. Then apply § Runtime deps: read the ELF, then
add back the dlopens (`docs/skills/bst.md`) to *Proton Pass's* dlopens rather than copying
Equibop's list blind.

**Why now:** Proton Pass is part of the floor either way. It would have broken silently the
day zen-browser and Equibop stopped pulling in GTK3, and #1194 removed Equibop.

**Verify:** `mise run bst -- show --deps run desktop/proton-pass.bst` lists the new deps;
`mise run build`; launch Proton Pass on a booted image. Graph half now reports
`desktop/proton-pass.bst` as a declared consumer: move its allowlist row from "undeclared" to
"floor".

**Cost:** rebuilds `desktop/proton-pass.bst` only (`kind: manual`).

## Step 2 — Drop `xdg-user-dirs-gtk` · #1032

It ships, but nothing ever runs it:

- the autostart entry is `OnlyShowIn=GNOME;LXDE;Unity;` + `X-systemd-skip=true`;
- `user-dirs-update-gtk.service` is `static`, and nothing in the image wants it;
- `~/.config/gtk-3.0/bookmarks`, which the program always creates when missing, does not
  exist on a krytis host in use since 2026-08-07.

The directories themselves come from `xdg-user-dirs.service` (fdsdk `components/xdg-user-dirs.bst`,
`WantedBy=graphical-session-pre.target`). Nautilus does not call the program; its only link
to it is gnome-build-meta's `runtime-depends:`.

**Change:** `elements/gnome-build-meta.bst` `config.overrides:` gets
`core-deps/xdg-user-dirs-gtk.bst: freedesktop-sdk.bst:components/xdg-user-dirs.bst`, with a
comment giving the reasons above. That is a redirect to the package it already depends on,
so no new element.

**Verify:** the key checks from *Mechanisms* (nautilus `%{full-key}` unchanged).
`mise run build`, then check that the image has no `/usr/bin/xdg-user-dirs-gtk-update` and no
`/etc/xdg/autostart/user-dirs-update-gtk.desktop`. `mise boot-test`, then on the VM: a fresh
user's login creates `~/.config/user-dirs.dirs` and `xdg-user-dirs.service` ran. Delete the
allowlist rows.

**Lost:** the "rename folders to the new language?" dialog after a locale change, and the
default GTK3 file-chooser bookmarks. Neither works today.

**Removal condition:** delete the override if gnome-build-meta drops the `runtime-depends:`.
If upstream renames the path, the override silently matches nothing (the same failure mode as
the systemd-base privatisation). Step 0's audit catches that: the element reappears in the
graph half.

**Docs:**

- `docs/skills/bst.md` § Overriding a gnome-build-meta-namespace element (added with this
  plan): swap the test entry for the real one and record the boot-test result.
- `docs/skills/desktop.md`: the autostart § (~line 1060) lists
  `core-deps/xdg-user-dirs-gtk.bst` as shipping an autostart entry. Remove it.

## Step 3 — gnome-disk-utility GTK4 release · #1033

No stable 51 exists: `download.gnome.org/sources/gnome-disk-utility/` has `46/` then `51/`,
and `51/` has only `51.beta` (2026-07-30), still the newest as of 2026-10-15
([gdu#505](https://gitlab.gnome.org/GNOME/gnome-disk-utility/-/work_items/505) asks whether
the GTK4 port slipped to 52). gnome-build-meta's `gnome-51` stable arm keeps 46.1 ("until
there is a release, we ship the gtk3 version").

**Trigger (decision 2026-10-15).** The beta is not shipped, and neither is a `main`
snapshot. This step starts at whichever comes first:

- **A non-beta GTK4 release upstream** (51.0, or 52.x if the port slips). Do the step as
  written below, with that release's tarball in place of the 51.beta facts. The mirror then
  runs **ahead** of the junction until gnome-build-meta catches up.
- **gnome-build-meta's stable arm ships the GTK4 version.** The mirror stays in lockstep:
  take the junction element's source and deps on that re-track, and skip § Update path's
  `gnome-downloads` provider and the `gnome-disk-utility-check` rework below. The existing
  lockstep check already covers that case.

**Tarball facts (51.beta, downloaded and inspected 2026-09-30; re-check every line against
the release tarball):**

- `gnome_downloads:gnome-disk-utility/51/gnome-disk-utility-51.beta.tar.xz`, sha256
  `f181d793f0684f399bf76d297c0e3716849c78fa67292b765dbd9ec3dfa5c800`.
- Ships `vendor/` (247 crates) and `.cargo/config.toml` with `replace-with =
  "vendored-sources"`, covering the `udisks-rs` git dependency too. No `cargo2` source should
  be needed; the first sandbox build confirms that.
- `meson.build` requires `gtk4 >= 4.15.2`, `libadwaita-1 >= 1.8.alpha` (junction: 1.10.0),
  cargo, and `blueprint-compiler >= 0.19.0` (junction: 0.22.2). It also requires `dvdread`,
  `gio-unix`, `gmodule`, `liblzma`, `libnotify`, `libsecret`, `pwquality`, `udisks2` and
  `libsystemd` (logind). `Cargo.toml`: `rust-version = "1.85"`, `edition = "2024"`; check
  fdsdk's rust meets that.
- **No** `libcanberra`, `libhandy` or `gtk+-3` dependency anywhere.
- `-Dgsd_plugin=false` stays. In 51 the notifier is GTK4 and a systemd user unit,
  `gnome-disk-utility-notify.service`, with `PartOf=gnome-session.target` and no
  `[Install]`, so it still cannot start under Umbriel. #726's decision stands.

**Change `elements/desktop/gnome-disk-utility.bst`:**

- the source (url/ref above);
- drop `core-deps/libcanberra.bst`, `core-deps/libhandy.bst` and `sdk/gtk+-3.bst`;
- add `gnome-build-meta.bst:sdk/gtk.bst` and `gnome-build-meta.bst:sdk/libadwaita.bst`;
- build-deps `gnome-build-meta.bst:sdk/blueprint-compiler.bst` and
  `freedesktop-sdk.bst:components/rust.bst`;
- reconcile against gnome-build-meta **master**'s element (its unconditional list plus the
  `nightly` arm) and the tarball's `meson.build`, per § A junction app can encode a feature you
  cannot run's "declare every `dependency()`" rule.

Also rewrite the header:

- The "Removal condition" paragraph is wrong. It implies the nightly arm is free of
  gnome-settings-daemon, but `core/gnome-settings-daemon.bst` sits in the **unconditional**
  `depends:` at `5ec987b6`.
- The libcanberra paragraph no longer applies.

**Update path** (AGENTS.md § Update path gate). Tying the source to the junction ref no longer
holds.

- `mise/tasks/tarball-update` gets a `gnome-downloads` provider. It reads
  `https://download.gnome.org/sources/<module>/cache.json` and is locked to one series, like
  `zig-series`, ordering `alpha < beta < rc < 0 < 1 …`.
- Add the row `gnome-disk-utility|elements/desktop/gnome-disk-utility.bst|gnome-downloads|gnome-disk-utility|51`,
  and `gnome-disk-utility` to the `track-tarball` matrix in
  `.github/workflows/track-bst-sources.yml`.
- Bump the series by hand with the junction's major.

**Rework `mise/tasks/gnome-disk-utility-check`:**

- **Source:** the equality check becomes "mirror version ≥ junction's pinned version". Fail
  when the junction catches up: then return to lockstep and delete the tarball-update row.
- **Deps:** `flatten_channel_block` selects the `nightly` arm instead of `stable`.
- **Ignore lists:** remove `sdk/blueprint-compiler.bst` from `UPSTREAM_IGNORES` (it is now a
  real dep) and `core-deps/libcanberra.bst` from `LOCAL_ADDITIONS`.
- The exit condition (upstream loses `core/gnome-settings-daemon.bst`) is unchanged.

**Release risk.** This app partitions, formats and resizes disks. Before merging, read the
release's NEWS and the upstream issue tracker for open data-loss or destructive-operation
bugs, starting with the ones that held the beta back (gdu#504, gdu#501, gdu#500 and gdu!267,
all open as of 2026-10-15), and note the result in the PR.

**Verify:** `mise run build`, then `mise boot-test`. On the VM:

- `gnome-disks` opens (GTK4) and lists the virtio disk;
- a partition's details render;
- `gnome-disk-image-mounter <iso>` mounts;
- `mise run gnome-disk-utility-check` passes;
- `mise run tarball-update gnome-disk-utility` is a no-op.

Delete the allowlist rows for gnome-disk-utility and libhandy, which leaves the graph with the
mirror.

**Docs:**

- `docs/skills/bst.md` § A junction app can encode a feature you cannot run: the
  46.1-specific trap (`libcanberra-gtk3` at top level) becomes history, and the check-task
  notes change from "stable arm" to "nightly arm".
- `docs/skills/mise.md`: `gnome-disk-utility-check` row.

## Step 4 — gnome-build-meta mirrors: libportal, gnome-desktop, libcanberra · #1074, #1034

Only libcanberra depends on step 3: 46.1 needs `libcanberra-gtk3` at `meson setup`. The
libportal and gnome-desktop mirrors don't, so they were split out as #1074 and shipped with
`gtk3-mirror-check`. #1034 keeps libcanberra.

All three are override-target mirrors in `elements/overrides/<name>.bst`, wired through
`elements/gnome-build-meta.bst` `config.overrides:`. The body is copied verbatim from
gnome-build-meta at the junction SHA, plus the delta:

| Mirror | Remove | Add |
|---|---|---|
| `overrides/libportal.bst` | `sdk/gtk+-3.bst` | `-Dbackend-gtk3=disabled` in `meson-local` |
| `overrides/gnome-desktop.bst` | `sdk/gtk+-3.bst` | `-Dlegacy_library=false`. Keep the `qrcodegen` `git_repo` source and the `meson subprojects packagefiles --apply` configure command verbatim. |
| `overrides/libcanberra.bst` | `sdk/gtk+-3.bst`; the `libcanberra-gtk3.so` split-rule line | `conf-local: --disable-gtk3`. `runtime-depends: core-deps/xdg-sound-theme.bst` stays. seance linked plain `libcanberra.so.0` until it left the image (#1868); check whether anything still does before mirroring rather than dropping libcanberra. |

**Drift check.** Add one table-driven `mise/tasks/gtk3-mirror-check` for all eight GTK3-strip
mirrors in steps 4–5, not eight near-identical `*-check` tasks.

- **Row:** `mirror|junction|upstream path|removed dep lines|added option tokens`.
- **Fetch:** the upstream element at the junction SHA (the gnome-build-meta ref from
  `elements/gnome-build-meta.bst`, the fdsdk ref from `elements/freedesktop-sdk.bst`).
- **Assertions:**
  1. source `url`/`ref` equal;
  2. upstream dep set minus the removed lines equals the mirror's set, normalised as in
     `gnome-disk-utility-check`;
  3. upstream `meson-local`/`conf-local` tokens plus the added tokens equal the mirror's;
  4. **exit condition:** if upstream already lacks the GTK3 dep or already sets the option,
     fail with "delete this mirror".
- Copy the three `grep`/`awk` lessons from § A junction app can encode a feature you cannot run.

**Verify:**

- `bst show` confirms each override resolves;
- the `%{vars}` diff is clean apart from the intended flag;
- `mise run build`, then `mise boot-test`. On the VM:
  - Nautilus opens and thumbnails;
  - a Flatpak or portal file chooser opens (Umbriel routes FileChooser to xdp-gnome, which
    links `libgnome-desktop-4`);
  - gnome-disks still opens.
- The image contains no `libportal-gtk3`, `libgnome-desktop-3` or `libcanberra-gtk3`.
- `mise run gtk3-mirror-check` passes. Delete the allowlist rows.

## Step 5a — freedesktop-sdk mirrors: libdecor, plymouth · #1075, #1035

**Breakage Gate (AGENTS.md), plymouth only:** plymouth is a build-dep of
`core/initramfs.bst` and draws the boot splash. Stop for human sign-off before merging.
libdecor is not on the boot path, so it was split out as #1075 and shipped without the gate.
#1035 keeps plymouth.

Both mirrors go in `elements/overrides/`, wired through `elements/freedesktop-sdk.bst`
`config.overrides:`:

| Mirror | Remove | Add |
|---|---|---|
| `overrides/libdecor.bst` | `components/gtk3.bst` | `-Dgtk=disabled`. `libdecor-cairo.so` already ships as the fallback plugin. |
| `overrides/plymouth.bst` | `components/gtk3.bst` | `-Dgtk=disabled` (upstream: "if disabled, there is no X11 support"). This only drops `renderers/x11.so`; `drm.so` and `frame-buffer.so` don't link GTK3. |

Plymouth caveats:

- Its `kind: local` source `files/plymouth/plymouthd.defaults` resolves in *krytis's* project,
  so copy that file into this repo (the same reason the old `overrides/vim.bst`, removed in #2236, copied its patch).
- Check that a cross-junction reference to its build-dep `components/_private/git-minimal.bst`
  resolves.

Add both rows to `gtk3-mirror-check`.

**Verify:**

- `mise run build`, then `mise boot-test`;
- on a VM with a display, the splash renders at boot and, if the install uses LUKS, the
  passphrase prompt too;
- `/usr/lib/x86_64-linux-gnu/plymouth/renderers/` holds `drm.so` and `frame-buffer.so` and no
  `x11.so`;
- `libdecor-gtk.so` is absent and `libdecor-cairo.so` present.

The image has no SDL3 client to smoke-test client-side decorations with, so say so in the PR
rather than claiming it.

## Step 5b — freedesktop-sdk mirrors: gstreamer-plugins-{base,good,bad} · #1036

The expensive step: a one-time rebuild of about 50 elements, including GTK4, libadwaita,
gstreamer-plugins-rs, pipewire, niri and noctalia. It also carries a recurring resync cost,
because fdsdk moves gstreamer often. Consider it the prime upstream candidate. If fdsdk
accepts the change, skip this step.

- **Shared include.** All three fdsdk elements `(@)`-include `elements/include/gstreamer-source.yml`,
  which cannot be included across the junction. Copy it once to krytis
  `include/gstreamer-source.yml`, include it from all three mirrors, and have
  `gtk3-mirror-check` diff it as well.
- **base:** drop `components/gtk3.bst` and drop the `target_arch == "i686"` conditional (recipe
  step 3). No option change is needed: nothing it installs links GTK3.
- **good:** drop `components/gtk3.bst` and add `-Dgtk3=disabled` (removes `gtksink`/`gtkglsink`).
- **bad:** add `-Dgtk3=disabled` (removes `gtkwaylandsink`). It has no declared GTK3 dep to
  drop.

**Verify:**

- `gst-inspect-1.0 gtksink` and `gst-inspect-1.0 gtkwaylandsink` fail, and
  `gst-inspect-1.0 gtk4paintablesink` (gstreamer-plugins-rs) succeeds;
- Nautilus video thumbnails still generate (`core/gst-thumbnailers.bst`);
- screencast through the portal still works (pipewire and xdp rebuilt);
- delete the allowlist rows.

## Step 6 — Evaluate xdg-desktop-portal-gtk alternatives · #181

**Outcome:** xdg-desktop-portal-gtk4, a four-interface build of upstream
(`desktop/xdg-desktop-portal-gtk4.bst`). #1927 routed Access, Notification, Inhibit and Email
to it, and the follow-up PR of #1889 removed xdg-desktop-portal-gtk and its `gtk3-audit` rows.
The text below is the evaluation as written.

Research, then a decision. Find a non-GTK3 backend for every interface xdp-gtk serves on
krytis (see [Why xdg-desktop-portal-gtk stays](#why-xdg-desktop-portal-gtk-stays)).

**What must be replaced.** xdp-gnome covers FileChooser, Print, Account, AppChooser and
DynamicLauncher; since #1029 both sessions route those to it. It covers Access only in part:
a parented request gets a GTK4 dialog, but a parentless one is delegated to `org.gnome.Shell`
(`src/access.c`, ~line 330), which fails without gnome-shell. Four gaps are left (#181 has
the source read):

- **Inhibit.** xdp-gnome's `gnome.portal` doesn't list it. xdp-gtk's `src/inhibit.c` tries
  `org.gnome.SessionManager` and falls back to `org.freedesktop.ScreenSaver`, which the
  session owns (niri did; under Umbriel it is noctalia, from source).
- **Notification.** xdp-gnome's `src/notification.c:158` talks only to `org.gtk.Notifications`
  (gnome-shell); nothing on the krytis bus owns that name. xdp-gtk uses
  `org.freedesktop.Notifications`, which noctalia owns. That is why krytis pins
  `Notification=gtk`.
- **Access, parentless requests.** For example, device or camera prompts from apps that pass
  no parent window. krytis's `umbriel-portals.conf` pins `Access=gtk`.
- **Email.** Only gtk and kde implement it. Losing it may be acceptable.

**Candidates.** Starting point: the Arch Wiki [XDG Desktop Portal § List of backends and
interfaces](https://wiki.archlinux.org/title/XDG_Desktop_Portal#List_of_backends_and_interfaces)
table (revision 884317), narrowed to Inhibit, Notification and Email. The parentless-Access
gap was found later; #181's own table adds an Access column for each candidate.

| Backend | Inhibit | Notification | Email | Notes |
|---|---|---|---|---|
| xdg-desktop-portal-xapp | yes | – | – | **links `gtk+-3.0`** (`src/meson.build`), so it is ruled out |
| xdg-desktop-portal-kde | yes | yes | yes | Qt6 + KF6 closure and Qt-styled dialogs; measure the closure with `docs/skills/bst.md` § Survey the reverse-dep set before assuming a junction library is "already there" |
| xdg-desktop-portal-dde | yes | yes | – | Qt6 + Deepin libraries; likely the same objection as KDE |
| luminous, cosmic, wlr, hyprland | – | – | – | none of the three |
| xdg-desktop-portal-gtk4 ([JohnRTitor's fork](https://github.com/JohnRTitor/xdg-desktop-portal-gtk4), which the AUR `-git` package builds) | yes | yes | yes | Rust + GTK4; also implements Access. A four-feature build (`access,email,inhibit,notification`) works. Its Notification fixes (JohnRTitor/xdg-desktop-portal-gtk4#1) were merged 2026-11-10 and released in `v1.6.0`, which satisfies #181's adoption test, so krytis would package upstream directly with no fork. (The old "none of the three" verdict described mahkoh's original FileChooser-only repository.) |
| xdg-desktop-portal-umbriel (noctalia-dev, already shipped) | not yet | not yet | – | these two would sit naturally next to its ScreenCast/Screenshot; proposing that upstream needs a go-ahead (Upstream Gate) |
| a small krytis-owned backend | bridge to `org.freedesktop.ScreenSaver` | bridge to `org.freedesktop.Notifications` | optional | new code, e.g. Rust with ashpd's backend API. This is exactly what xdp-gtk does for the two, minus GTK. |

**Work:**

1. On a booted image, run `/usr/libexec/xdg-desktop-portal --replace --verbose` under each
   session and record which backend serves each interface. That confirms or corrects the
   routing tables above.
2. Measure the KDE closure (set-difference recipe) before ruling it in or out.
3. Ask what noctalia-dev plans for xdg-desktop-portal-umbriel. Report back; open nothing
   upstream unasked.
4. If nothing fits, write a spec for a minimal krytis-owned backend: interfaces, D-Bus name,
   `.portal` file, routing for both sessions, and update path. Put it in `docs/design/`.
5. **Design Gate:** the human picks the backend. The removal itself is a follow-up PR:
   - drop `gnome-build-meta.bst:core-deps/xdg-desktop-portal-gtk.bst` from
     `stacks/desktop.bst`;
   - under **both** sessions, smoke-test Inhibit (a video player keeps the screen awake),
     Flatpak notifications, the file chooser and Print;
   - delete xdp-gtk's `gtk3-audit` rows.

## Step 7 — Floor reached

- Step 0's allowlist equals the floor:
  - **elements:** `desktop/zen-browser.bst`, `desktop/proton-pass.bst`, `desktop/solaar.bst`
    (`core-deps/xdg-desktop-portal-gtk.bst` left in #1889);
  - **files:** those apps' ELF files (Solaar has none), plus gtk+-3's own (`libgtk-3`,
    `libgailutil-3`, `immodules/*`, `printbackends/*`, `gtk-launch`, `gtk-query-*`,
    `gtk-encode-symbolic-svg`, `broadwayd`).
- `mise run build` and `mise boot-test` pass.
- Update #641's checklist.
- `git mv` this plan to `docs/plans/done/`.

## Why xdg-desktop-portal-gtk stays

Routing in the built image, and live on a krytis host (written while niri still shipped;
niri and its routing file went in #1567, so only the Umbriel rows apply now):

- **niri session:** `niri-portals.conf` (niri upstream) is `default=gnome;gtk;` and pins
  `Access=gtk` and `Notification=gtk`. `gnome.portal` implements neither `Inhibit` nor `Email`,
  so those land on gtk too.
- **umbriel session:** since #1029, krytis's `/etc/xdg/xdg-desktop-portal/umbriel-portals.conf`
  is `default=umbriel;gnome;gtk;` with `Access=gtk` and `Notification=gtk`, the same pins as
  niri. `umbriel.portal` only implements ScreenCast and Screenshot. So Umbriel's xdp-gtk
  surface equals niri's: Access, Notification, Inhibit and Email.
- **Live bus:** xdp-gtk bridges `Notification` to `org.freedesktop.Notifications` (owned by
  noctalia) and `Inhibit` to `org.freedesktop.ScreenSaver` (owned by niri). Nothing else in the
  image implements `org.freedesktop.impl.portal.Inhibit`.

Removing it needs a non-GTK3 backend for Inhibit and Notification that works under
Umbriel, plus one for parentless Access. Step 6 evaluates the options. Picking one is a
Design Gate decision.

## Solaar: a floor consumer through GObject introspection

`desktop/solaar.bst` (#1220) is there for the noctalia MX Control plugin, whose backend imports
Solaar's `logitech_receiver` and `solaar` packages. `logitech_receiver/diversion.py` runs
`gi.require_version("Gdk", "3.0")` and `from gi.repository import Gdk, GLib` at import time, and
`settings_templates` imports `diversion`. The element therefore declares
`gnome-build-meta.bst:sdk/gtk+-3.bst` and has a `floor` row in `gtk3-audit`'s `ELEMENTS`.

**The image half can't see it.** Solaar is pure Python and loads `Gdk-3.0.typelib` through
PyGObject, so no ELF in the image names `libgtk-3`/`libgdk-3` for it. The declared edge is the
only thing that puts it in the audit. Don't drop it to tidy the graph.

**Why no patch now (Design Gate on #1220, 2026-10-14).** Making the Gdk import optional saves no
bytes while zen-browser, Proton Pass and xdg-desktop-portal-gtk keep GTK3 in the image. Worse,
with GTK3 installed the patched `try` still succeeds, so Solaar keeps loading Gdk while the
audit stops counting it.

**The exit, once GTK3 is otherwise leaving.** Sized against Solaar 1.1.20 on 2026-10-14: one
file, `lib/logitech_receiver/diversion.py`, 12 lines added and 7 removed.

- Import `GLib` on its own line (no GTK). Wrap `gi.require_version("Gdk", "3.0")` and
  `from gi.repository import Gdk` in `try`, and set `Gdk = None` on `ValueError`/`ImportError`.
- Line 101: `gdisplay = Gdk.Display.get_default() if Gdk else None`. Line 102 is already
  guarded: `gkeymap = … if gdisplay else None`.
- Lines 762-765, `MODIFIERS`: replace the `Gdk.ModifierType.*_MASK` values with the ABI values
  `1 << 0` (Shift), `1 << 2` (Control), `1 << 3` (Mod1), `1 << 6` (Mod4).

After that, every remaining Gdk use goes through `gkeymap`, which the code already checks
(`if gkeymap:` at lines 789 and 1183, with a warning otherwise). The `require_version("Gdk")`
calls in `base.py`, `hidapi/udev_impl.py` and `hidapi/hidapi_impl.py` are all under
`if typing.TYPE_CHECKING:` and never run. Without Gdk, diversion rules that read modifier keys
and the `KeyPress` action log a warning and do nothing. Battery, DPI and device settings don't
use Gdk.

Two things the patch does not cover:

- **`/usr/bin/solaar` still needs GTK3.** Its entry point, `solaar/gtk.py`, imports
  `solaar.listener` (`gi.require_version("Gtk", "3.0")`) and `solaar.ui` (imports `Gtk`) at
  module level, before it even parses `solaar show`. The plugin never imports either. With GTK3
  gone, either drop the CLI from the element or accept that it fails.
- **The carry itself.** It needs a `patches/solaar/` entry, a `kind: patch` source and a row in
  `docs/design/carried-patches.md`. Rebase risk is low: `diversion.py` had 1 commit between
  1.1.18 and 1.1.20 and none on master through `e7304c4` (2026-10-14). Its Gdk import lines last
  changed in `a6f08b9` (2022-07-26, "rules: require gtk 3.0"), apart from a 2024 reformat.
  Proposing it upstream (pwr-Solaar/Solaar) is an Upstream Gate decision.

## Upstream candidates (propose only — Upstream Gate)

Each one accepted upstream deletes a krytis mirror and its `gtk3-mirror-check` row.

- **gnome-build-meta `sdk/libportal.bst`:** `-Dbackend-gtk3=disabled`, if nothing in GNOME OS
  uses `libportal-gtk3`.
- **gnome-build-meta `core/gnome-desktop.bst`:** `-Dlegacy_library=false`, if
  `libgnome-desktop-3` has no consumer left in GNOME OS.
- **freedesktop-sdk `components/gstreamer-plugins-base.bst`:** drop the dead
  `components/gtk3.bst` edge (examples are disabled, nothing links it). The `gtk3` sinks in
  good and bad are a harder sell, since Flatpak runtime users may want them.

## Sub-issues

All are parented to #641; nested worktrees go under `gh641/<n>-<slug>`.

| Step | Issue |
|---|---|
| 0 | #1030 Add GTK3 audit task |
| 1 | #1031 Declare Proton Pass dependencies |
| 2 | #1032 Drop xdg-user-dirs-gtk |
| 3 | #1033 Bump Disks to GTK4 release |
| 4 | #1074 libportal + gnome-desktop (no dependency on #1033); #1034 libcanberra (needs #1033) |
| 5a | #1075 libdecor (no gate); #1035 plymouth (Breakage Gate) |
| 5b | #1036 Strip GTK3 from GStreamer plugins |
| 6 | #181 Investigate dropping xdg-desktop-portal-gtk (body rewritten as the alternatives evaluation) |
