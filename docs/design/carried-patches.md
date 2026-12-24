# Carried patches and fork pins

Status: **current as of 2026-12-08**. Every patch krytis carries against a source it
does not own, and every element built from a fork, has one row in the
[Inventory](#inventory). `mise run patch-inventory-check` fails when an element and this
file disagree, and `checks.yml` runs it on every PR. Moved here from the body of
[#483](https://github.com/starlit-os/krytis/issues/483) in #1070. #483 stays open as the
tracking issue for work that may end up as a carried patch.

The table lived in the issue body until 2026-10-11, where no PR diff showed it and no
check could read it. The 2026-10-02 refresh (#1056 item 19) found six of nine carries
missing: efitools, ananicy-cpp, ghostty, oo7, xwayland-satellite and the
`kitten-lily/noctalia` fork pin. Every removal had been recorded (#1062, #1063), but no
addition had.

## Policy

A **carry** is any change krytis makes to a source it does not own. It is one of:

- a `kind: patch` or `kind: patch_queue` source on any element, including a junction
  element or a mirror under `elements/overrides/`;
- a fork pin: a source `url:` pointing at a fork in an org krytis owns (`kitten-lily/*`,
  `starlit-os/*`) instead of the upstream repo.

The reason for the carry doesn't matter. It can be a krytis-only bugfix that was never
upstreamed, a backport of a merged upstream commit that hasn't reached a release yet, or
a feature carried on a fork while upstream reviews it.

When a change adds or removes a carry, add, edit or delete its row **in the same PR**.
The check enforces that the row exists. It can't check that the row's *Why* or
*Removal condition* is still true; that stays a review question.

A new carry also needs its upstream's row in
[`upstream-ai-policies.md`](upstream-ai-policies.md), which records whether that project
accepts AI-assisted patches at all. `mise run upstream-policy-check` fails until the row
exists.

## Inventory

The check reads the first two columns, so keep their format:

- **Element**: one backticked repo-relative path to the element, `elements/….bst`.
- **Carry**: every backticked span is one carry. It is either a patch path, exactly as
  written in the element's `path:`, or a fork pin's source URL, exactly as written in
  the element's `url:`. Don't backtick anything else in this column. Put branch names
  and dates in *Nature*.

| Element | Carry | Nature | Why | Removal condition |
|---|---|---|---|---|
| `elements/desktop/greetd.bst` | `patches/greetd/drop-agreety-workspace-member.patch`, `patches/greetd/bump-tokio-bytes-drop-agreety-deps.patch`, `patches/greetd/bump-tokio-1.43.1.patch` | Own patch (vuln remediation) | Drops `agreety` from `[workspace] members`. It is greetd's unused reference text greeter (krytis ships `noctalia-greeter-session`) and the only consumer of `rpassword` 5.0.1 (GHSA-2p6r-x3vv-xqm2). Paired with `cargo update -p bytes` (1.6.0->1.12.1, fixes GHSA-434x-w66g-qw3r) on the same element. **Correction, 2026-09-01:** the original `bump-tokio-bytes-drop-agreety-deps.patch` (#501) bumped `tokio` 1.37.0->1.42.1 to fix GHSA-rr8g-9fpq-6wmg, and it didn't. The advisory's patched range is `>=1.39.0, <1.43.1`, so 1.42.1 was still vulnerable. A fresh `mise run vuln-scan` after the 26.08rc merge caught it. `bump-tokio-1.43.1.patch` bumps `tokio` 1.42.1->1.43.1 and `tokio-macros` 2.4.0->2.5.0 (tokio 1.43.1 requires `~2.5.0`), which clears it. | Not upstreamable as a "fix": `agreety` isn't broken, krytis just doesn't use it. Permanent unless krytis starts shipping `agreety`. The patches also become redundant if greetd's own upstream Cargo.lock ever refreshes these crates. There has been no release since 0.10.3 (Jun 2024, per #496's investigation). `master` has new commits (2026-10-25), but its `Cargo.lock` still pins `tokio` 1.37.0, `bytes` 1.6.0 and `rpassword` 5.0.1 as of 2026-11-15. |
| `elements/overrides/btrfs-progs.bst` | `patches/btrfs-progs/flush-zeroing-before-discard.patch` | Own patch (mirrored element). Reported upstream on 2026-11-02 as kdave/btrfs-progs#1198. The patch itself, proposed as kdave/btrfs-progs#1199, was closed unmerged that day in favour of the maintainer's own fix, kdave/btrfs-progs#1200, which merged into `devel` on 2026-11-16 (`5e644727`), after v7.3 (2026-10-23): not in a release as of 2026-12-07, so v7.3 still needs this patch (#1944). | Since v6.16.1 (kdave/btrfs-progs `d50769a4`) `mkfs.btrfs` zeroes old signatures with buffered writes and then issues `BLKDISCARD`, which drops those writes from the page cache. A device that ignores the discard keeps the old signatures. A reinstall over an encrypted disk then kept both LUKS2 headers and failed at fisherman's remount with `unknown filesystem type 'crypto_LUKS'` (#1294). The patch adds an `fsync()` between the zeroing and the discard. Checked by `mise run live-iso-install-test`. | The junction's btrfs-progs no longer loses the zeroing to the discard (#1302). Upstream's fix, kdave/btrfs-progs#1200, discards first and then zeroes, using `BLKZEROOUT` or buffered writes plus `fsync()`. Drift-checked by `mise run btrfs-progs-check`. |
| `elements/overrides/btrfs-progs.bst` | `patches/btrfs-progs/remove-empty-block-groups-before-shrink.patch` | projectbluefin/dakota's `patches/btrfs-progs/0001-mkfs-remove-empty-block-groups-before-shrinking.patch`, carried unchanged (its header says `Upstream-Status: Pending`; not submitted upstream as of 2026-12-07). | `mkfs.btrfs --rootdir --shrink` only trims the device back to the last device extent, so the empty block groups the `--rootdir` fill allocates stay in the image: ~2.3 GiB of the live ISO's seed (#1944). The patch removes empty data and metadata block groups before the shrink. Only `files/live-iso/build.py` uses `--shrink`, through `iso/tools.bst`; `check-seed.py` fails the ISO build if the unused space comes back. | A btrfs-progs release removes empty block groups in `--shrink` itself. Drift-checked (applies on top of the flush patch) by `mise run btrfs-progs-check`. |
| `elements/overrides/plymouth.bst` | `patches/plymouth/avoid-blocking-on-terminal-input.patch` | Pre-merge backport (mirrored element). Someone else's fix, [plymouth!523](https://gitlab.freedesktop.org/plymouth/plymouth/-/merge_requests/523), open as of 2026-12-24. | plymouthd checks for terminal input and then does a blocking `read()`. When systemd takes or flushes the input in between (its terminal-size query at boot), plymouthd hangs, `plymouth-quit-wait` never ends and greetd never starts (#2142). About 1 in 50 live ISO starts in a VM with a serial port. | The pinned plymouth release contains !523 or another fix for the race. |
| `elements/core/efitools.bst` | `patches/efitools/c99.patch`, `patches/efitools/gcc15.patch` | Downstream carry of fdsdk's patches (vendored element) | fdsdk deleted its EFI element family in 26.08 (`b39e7194`). krytis vendors only `sign-efi-sig-list`, which it needs to sign the `.auth` files (sbsigntools' `sbvarsign` writes a 0-based `EFI_TIME` month). It keeps two of fdsdk's four patches: `-D_GNU_SOURCE` plus the missing `strings.h`, and the lib/asn1 typedefs vs C23 `bool` fix for GCC 15. | Upstream efitools releases with the fixes. It has been dormant since 2018 (v1.9.2 plus four commits), so in practice this is permanent while krytis signs with it. |
| `elements/desktop/ananicy-cpp.bst` | `patches/ananicy-cpp/glibc-2.42-missing-headers.patch` | Pre-release backport | GCC 16 (fdsdk's compiler) rejects v1.2.0 because it is missing `<cstring>`/`<cstdint>` includes. The patch is upstream's own fix, cherry-picked verbatim. | Upstream tags a release after v1.2.0 that contains the fix. None existed as of 2026-11-15. |
| `elements/desktop/noctalia.bst` | `patches/noctalia/launch-apps-as-systemd-services-by-default.patch` | Own patch (krytis policy, #1253) | Flips `launch_apps_as_systemd_services` to default `true`. noctalia runs in `session.slice` as `noctalia.service` (#1253), and with `false` every launched app would be its child there: out of systemd-oomd's reach and killed on every noctalia restart. The `/etc/skel` seed only reaches new accounts (`docs/skills/desktop.md` § noctalia runs as a user service). | Krytis policy: stays while noctalia runs as a service, unless upstream flips the default itself. |
| `elements/desktop/noctalia.bst` | `patches/noctalia/ignore-wake-click-on-session-buttons.patch` | Own patch (bugfix, #1784). Not proposed upstream as of 2026-12-08. | Waking a suspended laptop with a trackpad click while the pointer still rests on the lock screen's Suspend button suspended it again: the waking click was delivered as a press of that button (adora, 2026-11-25, #1781). noctalia v5.6.0 ignores only lock-screen shortcut *keys* for 1 s after a resume, and only once logind's `PrepareForSleep(false)` has been processed; Wayland input and that D-Bus signal are unordered. The patch gates buttons and shortcuts with one predicate, `LockScreen::inWakeGuard()`: outputs off, a pending resume between the two `PrepareForSleep` edges (expires after 30 s of monotonic time), 1 s after a wake mark, or `CLOCK_BOOTTIME − CLOCK_MONOTONIC` grown by more than 100 ms since the last mark (bracketed, spread-checked samples; a baseline sample is retried three times and cleared, not kept, if all are discarded). The decision is a pure function, `lockscreen_wake_guard.{h,cpp}`, with a unit test. Password entry is never guarded. | Upstream guards lock-screen pointer actions and input that arrives before the resume signal itself. On each bump, read `git log <pin>..<new tag> -- src/shell/lockscreen src/app/application_services.cpp` first (§ Historical carries, the `c83fb9b9c` lesson). v5.8.0's `1382918e3` (fprintd thermal-cutoff retry) added a `retryOnActivity()` call to `markOutputsWoke()`; the rebase keeps it after the baseline sample (#2115). Proposing it is an owner decision (Upstream Gate). |
| `elements/desktop/noctalia.bst` | `patches/noctalia/register-bluez-agent-when-bluez-appears.patch` | Verbatim from noctalia-dev/noctalia#5685 (`dc6900b37`, by Jaakkonen), which its author closed unmerged on 2026-12-07. | noctalia registered its Bluetooth pairing agent with a synchronous D-Bus call while it started. Without an adapter, systemd skips `bluetooth.service`, so the call waited out the bus's 25 s activation timeout and the bar appeared 25 s after login (#2231). The patch registers asynchronously, only once `org.bluez` has an owner, and again after a BlueZ restart. It brings its own test, which krytis doesn't build (`-Dtests=disabled`). noctalia-dev/noctalia#5354 is an earlier fix for the same bug; its call still blocks while BlueZ is on the bus. | Upstream fixes noctalia-dev/noctalia#5321, open as of 2026-12-24. On each bump, read `git log <pin>..<new tag> -- src/dbus/bluetooth/bluetooth_agent.cpp`. |
| `elements/desktop/noctalia-greeter.bst` | `patches/noctalia-greeter/hide-single-session-selector.patch` | Own patch (krytis UX, #1588) | Hides the session picker when only one session is installed, the way upstream already hides the user picker for one user (`showsSessionSelector()` = sessions > 1). With no status message, the gaps above the avatar and below the password entry match (#2033). The hidden picker reserves no panel row, takes no focus stop, and makes F3 a no-op. With two or more sessions, nothing changes. Upstream v1.7.1 has no config key for it (`greeter_config_io.cpp`). | Upstreamable. Proposing it is an owner decision after the carry has been in use for a while (Upstream Gate). Drop it if upstream adds equivalent behaviour or a hide option. Not proposed as of 2026-11-20. |
| `elements/desktop/noctalia-plugin-mx-control.bst` | `patches/noctalia-plugin-mx-control/accept-pro-device-names.patch`, `patches/noctalia-plugin-mx-control/retry-empty-settings.patch`, `patches/noctalia-plugin-mx-control/lightspeed-asleep-is-offline.patch`, `patches/noctalia-plugin-mx-control/keep-onboard-lighting.patch` | Own patches, all on the backend: three fixes proposed upstream and a pre-release backport | (1) The MX Control backend keeps a device only if `is_mx_name()` matches. Its G-series token `\bg ?pro\b` misses Solaar's names for current PRO mice ("PRO X Wireless"), so the panel never lists them and never shows DPI (#1220). The patch makes the G optional. Proposed as zachwilke/omarchy-mxcontrol#18 (issue zachwilke/omarchy-mxcontrol#17), open as of 2026-11-16. (2) After a receiver replug, a device whose HID++ link came up after serve's re-read stayed at `settings: []` (#1292). This backports zachwilke/omarchy-mxcontrol#16's `mxctl.py` hunk. That PR was open as of 2026-11-18. One line differs: since mx-control 0.2.5 (community-plugins `da3056d`) carries its own `reapply_saved()` change and caps serve's idle wait at `RESET_CHECK_SEC`, the patch keeps that cap around #16's `SETTINGS_RETRY_SEC` wait. It retries empty settings every 2 s. (3) On top of (2): a Lightspeed receiver answers an asleep device's ping with `UNKNOWN_DEVICE`. Solaar raises that as `NoSuchDevice`, and zachwilke/omarchy-mxcontrol#16 then fell back to the cached `online=True`, which re-read an asleep keyboard every tick. The patch treats `NoSuchDevice` as offline. Proposed on 2026-10-17 as suggested changes, with a test, in a review on zachwilke/omarchy-mxcontrol#16 ([review](https://github.com/zachwilke/omarchy-mxcontrol/pull/16#pullrequestreview-5558966452)). The PR took both verbatim on 2026-10-19 as `7432d3e`, and its `mxctl.py` then matched (2) plus (3) in code. (4) Since mx-control 0.2.5, `reapply_saved()` writes Solaar's saved "LED Control" switch (`rgb_control`/`led_control`) back after a reconnect. That hands the lighting to the host, which serve never paints, so a G915's backlight went off until an onboard profile was selected. The patch skips both switches. Proposed as gamaraan/noctalia-mxcontrol#10 (`2215356`, with the UPSTREAM.md checksum update), open as of 2026-12-20. The element exists for these patches: it ships the plugin from the image through the `krytis` path source in `files/noctalia-skel/settings.toml`, which outranks `community`. | All three take the same two steps. First zachwilke/omarchy-mxcontrol merges #18 and #16 (with `7432d3e`); its `main` was still `0968d77` as of 2026-11-16. Then the plugin re-copies its backend from that commit and re-applies its own `reapply_saved()` change on top, which conflicts with #16 on the same idle-wait line. The plugin's home is gamaraan/noctalia-mxcontrol, synced both ways with community-plugins' `mx-control/`, and krytis only sees what reaches community-plugins. If #16 drops `7432d3e` before merge, (3) stays. (4) goes once gamaraan/noctalia-mxcontrol#10 merges and syncs to community-plugins' `mx-control/`. Once nothing is patched, drop the element and the path source, and let `community` serve the plugin again. |

## Not carries

These look like carries but are out of scope for this file and its check:

- **First-party repos in an owned org.** `github:kitten-lily/presence-bridge.git`
  (`elements/desktop/presence-bridge.bst`) is krytis's own project
  (`docs/design/presence-bridge.md`), not a fork. `gh api repos/kitten-lily/presence-bridge --jq .fork`
  returns `false`. The check runs without network access, so it can't ask GitHub
  whether a repo is a fork. It assumes every `kitten-lily/*` or `starlit-os/*` source is
  a fork pin unless the repo is in `FIRST_PARTY` in `mise/tasks/patch-inventory-check`,
  where each entry needs a reason. An entry that no element uses fails the check.
- **Patch-less mirrors under `elements/overrides/`.** These replace a junction element
  with a krytis copy but carry no patch. Each one is a deliberate build-config
  divergence, and its own task, not this file, checks it against upstream (verified
  2026-10-11):
  - `overrides/gnome-desktop.bst`, `overrides/libdecor.bst`, `overrides/libportal.bst`,
    `overrides/plymouth.bst` (with its copy of `files/plymouth/plymouthd.defaults`):
    GTK3-free mirrors. `mise run gtk3-mirror-check` checks their drift from upstream and
    fails once upstream lets the mirror go.
  - `overrides/libdisplay-info.bst` held the 0.3.0 version for niri's vendored
    `libdisplay-info-sys`, checked by the exit-condition task `libdisplay-info-check`.
    Both were dropped with niri on 2026-11-29 (#1567); wlroots builds against the
    junction's 0.4.0.
  - `overrides/frei0r.bst` disabled SSE 4.1 on x86_64 (`-mno-sse4.1`) for
    dyne/frei0r#228/#239. It was dropped on 2026-11-04: dyne/frei0r#285 fixed the build
    in v3.3.0 (2026-08-16), and the junction's v3.6.0 builds without the flag. The
    mirror had no check task and no entry in `track-bst-sources.yml`'s `track` matrix, so
    it sat on v3.1.3 for eleven weeks after the fix shipped. A patch-less mirror needs
    one of the two, or nothing notices when it can go.
  - `overrides/python3-pil.bst` ran Pillow 13.0.0 ahead of the junction's 12.3.0 for
    GHSA-8g5g-8vmr-9782, with fdsdk's own `drop-pybind.patch` from freedesktop-sdk!35059.
    It was dropped with the fdsdk 26.08.5 bump (#1819): 26.08.5 ships 13.0.0 itself,
    built against `components/python3-bind11.bst` with no patch, and
    `python3-pil-check` failed on its exit condition as designed.
- **Fork pins outside the owned orgs.** A `url:` that names somebody else's fork looks
  the same as any upstream URL, so the check can't detect it. It still needs a row.
  Add it by hand.

## Historical carries

Worked examples of the full lifecycle this inventory tracks:

- `0001-show-pam-info-cue.patch` (under files/noctalia-greeter/) fixed the display of
  PAM_TEXT_INFO messages until upstream noctalia-greeter merged the equivalent logic in
  `26865dae`. The patch and the fork pin were then removed. See `docs/skills/pam.md`.
- `overrides/systemd-base.bst` and `update-utmp-shorten-comm.patch` backported systemd
  `b8968c49` (#417, #425). Dropped in #1062 once gnome-build-meta pinned v261.3, which
  includes the stable backport `40d1c21160`. The junction override was **retargeted** to
  `gnome-build-meta.bst:core-deps/systemd-base.bst`, not deleted. At fdsdk 26.08.2,
  deleting it fell back to fdsdk's own v261.2, which still had the bug. fdsdk 26.08.4
  ships v261.4, which has the fix, but the redirect stays: gnome-build-meta's systemd
  filters must read the systemd gnome-build-meta builds (`elements/freedesktop-sdk.bst`).
- `overrides/rust-bindgen.bst` with `drop-quickchecking-workspace-member.patch` and
  `drop-quickchecking-lockfile.patch` dropped bindgen's unbuilt `quickchecking`
  workspace member, the only path to `rand` 0.8.5 (GHSA-cq8v-f236-94qc, #498). Dropped
  with the fdsdk 26.08.4 bump (#1222): fdsdk now pins bindgen v0.73.2, whose
  `Cargo.lock` has `rand` 0.8.8. The carry's premise was wrong from the start. It said
  the fix needed rand 0.9.3, a major-version jump, but the advisory also lists 0.8.6 as
  patched, released 2026-04-17, four months before #498 closed. A lockfile bump inside
  0.8.x would have been enough.
- `overrides/abseil-cpp.bst` and `bmi2intrin-via-immintrin.patch` fixed abseil
  20260526.0's direct `<bmi2intrin.h>` include on x86_64_v3 (#305). It never had a row
  in #483's table. Dropped in #1063: since 26.08.0, fdsdk pins 20260817.0, which has no
  such include.
- Two commits on the `kitten-lily/noctalia` fork pin went in the 2026-10-20 rebase onto
  v5.3.0, both because the release shipped upstream's own version. The `fbf410e2`
  backport `07c8bc7f9` (#999) was the planned case. The lockscreen fix `1047f8fd8`, never
  proposed upstream, was not: upstream fixed the same resume flash independently in
  `c83fb9b9c` (noctalia#4829). Literally rebasing the fix would have conflicted with that
  code rather than revealing it, so read upstream's log for the carried files before
  rebasing an own fix (`docs/skills/bst.md` § Temporary fork pins for tarball-pinned
  elements, "Retiring the pin").
- The `kitten-lily/noctalia` fork pin itself (`feat/system-prompter`, 2026-08 to 2026-11)
  carried a native `org.gnome.keyring.SystemPrompter`. noctalia-dev/noctalia#4951
  proposed it upstream, and a maintainer closed it unmerged on 2026-11-02, secrets being
  out of noctalia's scope. So the carry ended by **replacement**, not by upstreaming: #1502
  shipped the standalone `desktop/krytis-prompter.bst`, then repointed
  `desktop/noctalia.bst` to upstream `track: v*` at `v5.4.1`
  (`docs/design/secrets-service.md` § A standalone prompter: krytis-prompter).
- `stop-serve-by-interpreter-path.patch` on `desktop/noctalia-plugin-mx-control.bst`
  fixed mx-control's `onExit` `pkill` pattern, anchored at `^python3` while serve runs as
  `/usr/bin/python3`, so disabling the plugin never stopped serve (#1313). Proposed as
  noctalia-dev/community-plugins#1073, merged 2026-10-20 as `b6879c1a` (mx-control
  0.2.3) with the same two hunks. Dropped after the #1360 track bump failed with
  "Reversed (or previously applied) patch detected" (`docs/skills/bst.md` § A green
  track job does not prove patches apply).
- `tooltip-all-devices.patch` on `desktop/noctalia-plugin-mx-control.bst` made the bar
  tooltip list every device's battery, not only `pickDevice()`'s (#1220). Never proposed
  upstream. noctalia-dev/community-plugins#1419, from another contributor, did the same
  on 2026-11-16 as `a5f7362` (mx-control 0.2.4), sorted lowest battery first and with the
  connection on each row. It rewrites the same `widget.luau` lines, so the patch fails
  with `Hunk #1 FAILED` there. It was dropped in the bump to that commit, not rebased:
  an unproposed feature patch can still end by upstream doing the feature its own way.
