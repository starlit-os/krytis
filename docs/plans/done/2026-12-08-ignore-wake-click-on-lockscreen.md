# Ignore the wake click on the lock screen

Tracked in [Krytis #1784](https://github.com/starlit-os/krytis/issues/1784). Found during #1781 step 11 on adora.

**Status (2026-12-09): done, apart from the adora acceptance.** Option B was decided by the owner on 2026-12-08 (Decisions). Steps 0 and 2–13 and 15–16 are done. Step 14, the hardware acceptance on adora, is the owner's and moved to [#2005](https://github.com/starlit-os/krytis/issues/2005). Step 1 (optional) was not run. entrapta reviewed this plan on 2026-12-08.

## Why

Clicking the trackpad to wake a suspended laptop can suspend it again. On adora on 2026-11-25 (image `26.08.202611251856`, noctalia v5.6.0, Umbriel), the laptop resumed at 22:44:37.078, and noctalia logged `[session] suspend requested` at 22:44:37.086. The pointer was still over the lock screen's Suspend button, so the click that woke the laptop was also delivered as a press of that button.

noctalia already guards the keyboard path against this, but not the pointer path.

## What the pinned code does (read at v5.6.0, `a5444b9a2c`)

`elements/desktop/noctalia.bst` pins upstream `noctalia-dev/noctalia` at `v5.6.0-0-ga5444b9a2c…` with `track: v*`. It carries one patch, `patches/noctalia/launch-apps-as-systemd-services-by-default.patch` (#1253). The `kitten-lily/noctalia` fork pin was retired in #1502.

- **The clock.** `bootTimeMillis()` reads `CLOCK_BOOTTIME`, and `kWakeShortcutGuardMillis = 1000` ([lock_screen.cpp#L38-L50](https://github.com/noctalia-dev/noctalia/blob/v5.6.0/src/shell/lockscreen/lock_screen.cpp#L38-L50)).
- **Keyboard path, guarded.** `LockScreen::tryActionShortcut()` (lock_screen.cpp 581–605) ignores a matched lock-screen shortcut, logging at debug level, in either of two cases:
  - `m_compositorPlatform->shouldSuppressLockTransition()` is true (outputs off, or a power-off is pending)
  - `bootTimeMillis() < m_wokeAtMillis + kWakeShortcutGuardMillis`

  `markOutputsWoke()` sets `m_wokeAtMillis`. It is called from `onSystemResumed()` (line 642) and from `onOutputPowerChanged()` when the outputs come back on (line 683). The guard dates from upstream `4434dd28c` (2026-10-23).
- **Pointer path, not guarded.** `LockSurface::rebuildSessionButtons()` (lock_surface.cpp 1865–1870) builds each button with `.onClick = [this, cfg] { if (m_sessionActions != nullptr) m_sessionActions->invoke(cfg); }`. `LockSurface` has no pointer back to `LockScreen`. It gets its callbacks through setters that `LockScreen` calls when it creates a surface (`setOnLogin`, … at lock_screen.cpp 1326–1331).
- **Nothing orders resume against the click.** `onSystemResumed()` runs from the logind `PrepareForSleep(false)` D-Bus callback, and only while the lock screen is active ([application_services.cpp#L1262-L1280](https://github.com/noctalia-dev/noctalia/blob/v5.6.0/src/app/application_services.cpp#L1262-L1280)). The waking click arrives over Wayland from Umbriel.
  - If the click is dispatched before that callback, `m_wokeAtMillis` still holds the previous wake. Today's guard, and any guard built only on it, lets the click through.
  - Within the callback, the info line `system resumed; rechecking night light…` is logged *before* `onSystemResumed()` marks the wake. So a log ordering shows when the callback started, not when the mark was set.
  - Either order is possible on any given wake. One observed ordering can't rule out the other.

**Upstream since the pin.** Upstream released v5.7.0. Between v5.6.0 and `origin/main` (`2ca58992f`, 2026-12-08), `src/shell/lockscreen` has four commits: `5904a357f`, `20288ac10`, `e8061a1a6` and `b32f18bed`. None of them touches `tryActionShortcut` or the session-button `onClick`; both are byte-identical on main. A quick search of noctalia-dev/noctalia issues and PRs for a wake-click fix found nothing on 2026-12-08.

## Carry: a patch file, not a fork pin

Carry it as `patches/noctalia/ignore-wake-click-on-session-buttons.patch`, a second `kind: patch` source on `desktop/noctalia.bst`.

- **This is the current convention for this element.** `desktop/noctalia.bst` tracks upstream `v*` tags and already carries `launch-apps-as-systemd-services-by-default.patch` this way. The fork pin went in #1502.
- **A fork pin would freeze the release stream.** A branch pin can't see release tags, so `auto/track-noctalia` PRs would stop. Each bump would then need a manual rebase plus a tag push to the fork (`docs/skills/desktop.md` § noctalia (shell) build dependencies). A patch file rides every track PR.
- **The issue says "on the `kitten-lily/noctalia` fork".** That wording predates the convention above. A fork branch is only needed for an upstream PR (Decisions § 3).

## The change: two options

Both options route the session-button click through `LockScreen`, using the same predicate as the shortcuts. Password entry and other lock-screen input are never guarded; only `invoke()` of a session action is skipped. They differ in **what the shared predicate checks**, and that predicate is shared with the keyboard shortcuts. So Option B is a timing change to an existing upstream behaviour.

### Common to both: route the click through the shared guard

```diff
--- a/src/shell/lockscreen/lock_surface.h
+++ b/src/shell/lockscreen/lock_surface.h
+  /// Returns true when a session-button click must be ignored (wake input).
+  void setSessionActionGate(std::function<bool()> gate) { m_sessionActionGate = std::move(gate); }
@@
+  std::function<bool()> m_sessionActionGate;

--- a/src/shell/lockscreen/lock_surface.cpp
+++ b/src/shell/lockscreen/lock_surface.cpp
@@ LockSurface::rebuildSessionButtons()
         .onClick =
             [this, cfg] {
+              // A click that wakes the screen must only wake it (same guard as the shortcuts).
+              if (m_sessionActionGate && m_sessionActionGate()) {
+                kLog.debug("ignoring lock-screen button \"{}\": outputs waking", cfg.action);
+                return;
+              }
               if (m_sessionActions != nullptr) {
                 m_sessionActions->invoke(cfg);
               }
             },

--- a/src/shell/lockscreen/lock_screen.cpp
+++ b/src/shell/lockscreen/lock_screen.cpp
@@ (surface creation, next to setOnLogin, ~line 1328)
   surface->setOnLogin([this] { tryAuthenticate(); });
+  surface->setSessionActionGate([this] { return inWakeGuard(); });
@@ bool LockScreen::tryActionShortcut(std::uint32_t sym, std::uint32_t modifiers) {
-  const bool outputsOff = m_compositorPlatform != nullptr && m_compositorPlatform->shouldSuppressLockTransition();
-  if (outputsOff || (m_wokeAtMillis > 0 && bootTimeMillis() < m_wokeAtMillis + kWakeShortcutGuardMillis)) {
+  if (inWakeGuard()) {
```

### Option A: clicks get today's guard, no timing change

`inWakeGuard()` is exactly today's condition (outputs off, or within 1 s of `m_wokeAtMillis`), moved into one method:

- Keyboard shortcuts behave exactly as now.
- It's a small patch (about 25 lines, all in `src/shell/lockscreen`).
- **It doesn't close the race.** A click dispatched before the logind resume callback still presses the button, and so does a key, as today. The adora report may be exactly that case.

### Option B: the shared guard also covers input that arrives before the resume callback

`inWakeGuard()` gains two signals. The decision moves into a pure function that a unit test can drive.

**1. Resume pending (primary).** A new `LockScreen::onSleepEdge(bool sleeping)` is called **unconditionally** at both edges of the logind callback in `application_services.cpp`. On the sleep edge it is called before the `m_skipLockOnNextSleep` early return; on the resume edge, before the `isActive()` check.

- **Sleep edge:** set `m_resumePending = true` and record `m_sleepEdgeMonoMillis` (`CLOCK_MONOTONIC`).
- **Resume edge:** clear the flag. `onSystemResumed()` then marks the wake as before.
- **Guard:** while the flag is set, any session action is wake input. The session hasn't processed the resume yet, so this is the "input arrived before the logind callback" case, decided by state rather than by timing.
- **Expiry:** if no resume edge arrives, the flag expires after 30 s of *monotonic* time since the sleep edge, with a warning. Monotonic time doesn't advance while suspended, so a long sleep can't expire it, and a lost signal can't block session actions for good.
- **To verify:** logind sends `PrepareForSleep(false)` after a failed or aborted sleep too. Check this against systemd's `src/login/` before relying on it; the expiry covers it either way.

**2. Suspend detected from the clocks (fallback).** This covers the case where the sleep edge was never dispatched before the freeze. That can happen when noctalia holds no delay inhibitor; with lock-before-suspend off, logind can freeze the session before noctalia reads `PrepareForSleep(true)`.

How the clocks are sampled:

- `CLOCK_BOOTTIME − CLOCK_MONOTONIC` is the total time spent suspended since boot. It only grows across a suspend.
- Each sample brackets the boottime read with two monotonic reads: `mono1`, `boot`, `mono2`. If any `clock_gettime` fails, the sample is discarded. It is also discarded when the spread `mono2 − mono1` exceeds `kMaxSampleSpreadMillis` (5 ms), which is the case where a scheduling pause between the reads would inflate the apparent suspend time. A valid sample is `boot − (mono1 + mono2) / 2`, so its error is at most spread / 2 ≤ 2.5 ms.
- The baseline (`m_suspendedAtBaseline`) is sampled at `lock()` and at every `markOutputsWoke()`. A discarded sample **keeps the last valid baseline**. With no valid baseline yet, clock detection is off and the guard falls back to the other signals.
- At input, a discarded sample means "no clock evidence". The click goes through unless another signal guards it. A delayed sample can therefore never swallow a deliberate click.
- **Detection floor: 100 ms** (`kSuspendDetectMillis`). The offset must exceed the baseline by more than this to count as a suspend. That is 40 times the worst valid sampling error. A suspend shorter than 100 ms goes undetected, which costs nothing: any real s2idle cycle is far longer (adora's was 4 s or more).

**What the clock offset can and can't tell.** A grown offset measures accumulated suspend time. On its own it can't say whether *this* input caused the wake. The design bounds that in three ways:

- **When it fires.** Only while no wake has been marked since the baseline. Every resume during a lock calls `onSystemResumed()`, which re-baselines. So growth stays visible only while the resume callback is still queued (the race), or if the callback was lost.
- **Fires once per suspend.** Detection calls `markOutputsWoke()`, which re-baselines.
- **Bounded cost.** Detection opens the normal 1 s window from that input. At worst, the first session action after a resume, plus anything in the next second, is ignored, once per suspend. Since the resume callback normally lands within milliseconds, that first input is in practice the wake input.

The decision function, sketched (`src/shell/lockscreen/lockscreen_wake_guard.{h,cpp}`, beside the existing `lockscreen_session_actions`):

```cpp
struct ClockReads {            // injected; production reads clock_gettime
  std::function<bool(clockid_t, std::int64_t&)> read;   // millis; false on error
};
std::optional<std::int64_t> sampleSuspendedMillis(const ClockReads& c) {
  std::int64_t m1 = 0, b = 0, m2 = 0;
  if (!c.read(CLOCK_MONOTONIC, m1) || !c.read(CLOCK_BOOTTIME, b) || !c.read(CLOCK_MONOTONIC, m2)) return std::nullopt;
  if (m2 < m1 || m2 - m1 > kMaxSampleSpreadMillis) return std::nullopt;   // delayed or bad sample
  return b - (m1 + m2) / 2;
}
struct WakeGuardState { bool outputsOff; bool resumePending; std::int64_t sleepEdgeMono;
                        std::optional<std::int64_t> baseline; std::int64_t wokeAtBoot; };
enum class WakeGuard { Allow, Guard, GuardAndMarkWoke, ExpirePending };
WakeGuard decideWakeGuard(const WakeGuardState&, std::int64_t nowMono, std::int64_t nowBoot,
                          std::optional<std::int64_t> suspendedNow);
```

`LockScreen::inWakeGuard()` gathers the state, samples once, calls `decideWakeGuard()`, and applies the result. `GuardAndMarkWoke` calls `markOutputsWoke()`; `ExpirePending` clears the flag and logs a warning. Option B adds two hunks outside `src/shell/lockscreen` (the `application_services.cpp` edge calls and the `meson.build` source and test entries), so the carry is more exposed to drift on bumps.

### Regression checks (Option B)

Add a new `tests/lockscreen_wake_guard_test.cpp`, registered next to `lockscreen_session_actions` in `meson.build` (the test list at ~line 1302). The clocks are injected, so no sleeping is involved. Cases:

| # | Case | Expected |
| --- | --- | --- |
| 1 | Sleep edge seen, input before the resume callback | `Guard` |
| 2 | Same, then resume callback, input 1001 ms after the wake | `Allow` |
| 3 | Sleep edge missed, baseline offset 0, input samples offset 4000 | `GuardAndMarkWoke`; a second input 1.1 s later → `Allow` |
| 4 | **Delayed sample at input:** `mono2 − mono1 = 200 ms`, boottime read inflated accordingly | sample discarded → `Allow` (the deliberate click goes through) |
| 5 | Delayed sample when re-baselining | baseline keeps the last valid value; a later valid sample with no suspend → `Allow` |
| 6 | `clock_gettime` error on any of the three reads | sample discarded; no clock detection |
| 7 | Offset grew by 50 ms (below the floor) | `Allow` |
| 8 | Resume pending, 30 s of monotonic time since the sleep edge, no resume | `ExpirePending`, then `Allow` |
| 9 | Outputs off | `Guard` (unchanged behaviour) |

krytis builds noctalia with `-Dtests=disabled`, so these run in the scratch clone (`meson setup -Dtests=enabled`, `meson test lockscreen_wake_guard`) under `heavy-lock`, not in the image build. The same test is what an upstream PR would carry.

## Steps

- [x] **0. Owner decision (blocking).** **Option B**, debug-level logging, no upstream PR (2026-12-08).
- [ ] **1. (Optional, not run) Diagnostic only: adora's log from the original wake.** Look at 2026-11-25 22:44:37 (`journalctl --user --since '2026-11-25 22:44:30' --until '2026-11-25 22:44:40'`, or `~/.cache/noctalia/noctalia.log` if not rotated). Record whether `system resumed; rechecking…` appears and where it falls relative to `[session] suspend requested`. This is context for the decision, not a gate. The line is logged before `onSystemResumed()` marks the wake, and one ordering can't settle a race.
- [x] **2. Write the patch in a scratch clone.** Clone `noctalia-dev/noctalia` into `/var/tmp/<branch>-noctalia` at the pinned ref (`git describe` = `v5.6.0`). Apply the existing `launch-apps…` patch first, then implement the chosen option, plus the test file for B. Export with `git diff` into `patches/noctalia/ignore-wake-click-on-session-buttons.patch`, with a short header paragraph covering what, why, and "krytis-only carry; upstream is the owner's call".
- [x] **3. (Option B) Run the regression test.** In the scratch clone: `mise run heavy-lock -- sh -c 'meson setup build -Dtests=enabled -Djemalloc=disabled && meson test -C build lockscreen_wake_guard'`. Check the load first.

  Result (2026-12-08): the test needs only the pure module, not the meson tree (whose test targets link all of `noctalia_core`). It was built under `heavy-lock` and `nice -n 10` with `g++ 16.2 -std=c++23 -Wall -Wextra -Wno-missing-field-initializers -Wpedantic -Wconversion -Wsign-conversion -Wshadow -Werror -I src -I . tests/lockscreen_wake_guard_test.cpp src/shell/lockscreen/lockscreen_wake_guard.cpp`, which are noctalia's own warning flags plus `-Werror`. It compiled warning-free, and all cases passed (exit 0). Mutation check: with the bracket and spread check removed from `sampleSuspendedMillis()` (a single `mono, boot` pair), the test fails at case 4 (`check failed: !delayed.has_value()`). The integration hunks (`lock_screen.cpp`, `lock_surface.cpp`, `application_services.cpp`) are compiled only by the element build (step 11).
- [x] **4. Check that the patch applies.** It must apply on the pin after the existing patch, in element order. Also run `git apply --check` against `v5.7.0` and upstream `main`, so the next `auto/track-noctalia` bump still applies it (`docs/skills/bst.md` § A green track job does not prove patches apply). Then remove the scratch clone.

  Result (2026-12-08): `git apply --check` passes on v5.6.0 (`a5444b9a2`), v5.7.0 (`e0a437411`) and main (`2ca58992f`), both alone and after `launch-apps-as-systemd-services-by-default.patch`. `patch -p1 --dry-run` applies on all three with line offsets only and no fuzz.
- [x] **5. Element.** Append to `elements/desktop/noctalia.bst` `sources:` after the existing patch:

  ```yaml
  # Lock-screen session buttons ignore the click that wakes the machine, the way
  # upstream already ignores lock-screen shortcuts right after a resume. Without
  # it, waking a laptop by clicking with the pointer still over Suspend suspends
  # it again (#1784). Carried: docs/design/carried-patches.md.
  - kind: patch
    path: patches/noctalia/ignore-wake-click-on-session-buttons.patch
  ```
- [x] **6. `docs/design/carried-patches.md`.** Add a row for `elements/desktop/noctalia.bst` with Carry `` `patches/noctalia/ignore-wake-click-on-session-buttons.patch` ``.
  - **Nature:** own patch (bugfix, #1784), not proposed upstream as of <date>; say which option.
  - **Why:** the wake click on Suspend re-suspends, and the existing guard covers keys only. For B, add that the logind resume callback can run after the click.
  - **Removal condition:** upstream guards lock-screen pointer actions itself (check `git log <pin>..<new tag> -- src/shell/lockscreen` on each bump, per § Historical carries' `c83fb9b9c` lesson), or the owner proposes it and it merges.
  - Bump the "Status: current as of" date.
- [x] **7. `docs/design/upstream-ai-policies.md`.** The noctalia row exists, so `upstream-policy-check` already passes. Update its carries cell to name both patches.
- [x] **8. Skill entry** (same PR, before commit). Add `### A wake click must not press a lock-screen button` under `docs/skills/desktop.md` § Lid close locks, and suspends on battery. Cover:
  - The wake input reaches the lock surface.
  - logind's resume callback and Wayland input are unordered.
  - The `system resumed` log line comes before the wake mark.
  - For B: the bracketed clock sampling and why one offset can't prove causation.
- [x] **9. Static checks (light):** `mise run patch-inventory-check`, `mise run upstream-policy-check`, `mise run docs-links`.

  Result (2026-12-08): `patch-inventory-check` and `docs-links` pass. `upstream-policy-check` fails, but with the same five problems as `origin/main` (MISSING rows for xdg-desktop-portal-umbriel and dakota-iso; STALE rows for xwayland-satellite, gnome-build-meta and xdg-desktop-portal-gtk4). None of them is the noctalia row.
- [x] **10. Toolchain cache check, before the first build:** `mise run toolchain-cache-check --pull`. If it lists toolchain artifacts that can't be pulled, stop and ask (Toolchain Gate).

  Result (2026-12-08): `toolchain-cache-check passed: all 67 are in the local cache` (head of `/var/tmp/gh1784-build.log`).
- [x] **11. Element build (heavy):** `mise run heavy-lock -- mise run bst --pull build desktop/noctalia.bst`. This proves the patch stages and compiles. Check the load first (swap, other threads' VMs) and say why the run is needed.

  Result (2026-12-08): covered by step 12's image build rather than a separate run. In it, both `kind: patch` sources applied with `/usr/bin/patch -p1` (`SUCCESS Applying local patch: patches/noctalia/ignore-wake-click-on-session-buttons.patch`), and `build:desktop/noctalia.bst` (cache key `cbea6dac`) finished `SUCCESS` after 17:55. So the integration hunks in `lock_screen.cpp`, `lock_surface.cpp` and `application_services.cpp` compile.
- [x] **12. Tagged image build (heavy, one locked command):** `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1784'`. From the laptop, `mise run remote-build --tag localhost/krytis:gh1784` instead (it takes the lock itself; don't wrap it). Check `IMAGE_VERSION` against the build log.

  Result (2026-12-08, melog): `localhost/krytis:gh1784`, image ID `1f1202fae1e7`, `IMAGE_VERSION="26.08.202612082040"`. Every gate passed: `Lint passed`, `umbriel-config-validate`, `cracklib-dict-check`, `portal-routing-check`, `sigpolicy-check` and `swap-audit` (`/var/tmp/gh1784-build.log`). The image's `KRYTIS_COMMIT` (`podman run --rm localhost/krytis:gh1784 grep KRYTIS_COMMIT /usr/lib/os-release`) is `45d7d4b6871bb5df25a7826ed7723b53511181be`, the last commit that changes image inputs; later commits on the branch touch only this plan.

  Size: compared file by file with `localhost/krytis:gh1833`, built from the same `origin/main` base (`fe1a9376`) without this change, the only changed file in `/usr` besides `/usr/manifest.json` is `/usr/bin/noctalia`, 33,451,368 → 33,460,568 bytes (+9,200 bytes). No files are added or removed.
- [x] **13. Boot gate (heavy, root, Rex pane per `AXEL.md`):** split a pane with `--focus=false` running `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1784`, teed to `/var/tmp/1784-ignore-wake-click-on-lockscreen-boot-test.log`. The owner enters the PIN and touches the key. Close the pane after a clean pass.

  Result (2026-12-09): `boot-test --image localhost/krytis:gh1784` **PASSED** 5/5 (`/var/tmp/gh1784-boot-test.log`): system state `running`, every health assertion passed, and the first-boot wizard reached its keymap prompt.
- [ ] **14. Acceptance on adora (owner, hardware).** See the procedure below, and record the results in this plan.

  Moved (2026-12-09) to [#2005](https://github.com/starlit-os/krytis/issues/2005), "Verify wake click on adora" (`effort:XS`), blocked by this PR's merge and a published image on adora. Its body carries steps 2–6 of the procedure below, with a debug-log drop-in in place of `noctalia-session-try --debug` for a published image. The results go on that issue, because this plan is archived with the PR.
- [x] **15. PR** with `Closes #1784`. The body gives the evidence from steps 3–14 and says upstream was not proposed (Upstream Gate).

  Before it (2026-12-09), the carry was re-checked against noctalia v5.7.0 (`e0a4374110`), the ref the open bot bump #1987 moves to. After `launch-apps-as-systemd-services-by-default.patch`, `patch -p1 --dry-run` applies this patch with line offsets only and no fuzz, and `git apply --check` passes. Note for #1987: the existing launch-apps patch applies on v5.7.0 only with `Hunk #1 succeeded at 1366 with fuzz 2 (offset -7 lines)` (`git apply --check` refuses it). The hunk still lands on `bool launchAppsAsSystemdServices = false;` in `src/config/config_types.h`.
- [x] **16. Archive:** `git mv docs/plans/2026-12-08-ignore-wake-click-on-lockscreen.md docs/plans/done/` in the same PR, once the acceptance results are recorded. Archived with the acceptance moved to #2005 instead of recorded here.

## Verification

| Check | Who / where | What it proves |
| --- | --- | --- |
| `lockscreen_wake_guard` test, cases 1–9 (B) | agent, scratch clone, heavy-lock | input-before-callback is guarded; delayed or failed samples never swallow a click |
| `git apply --check` on v5.6.0 (after the existing patch), v5.7.0, main | agent | the carry survives the next track bump |
| `patch-inventory-check`, `upstream-policy-check`, `docs-links` | agent | inventory and docs |
| `toolchain-cache-check --pull`, then `bst build desktop/noctalia.bst` | agent, heavy-lock | the patch stages and compiles without a toolchain rebuild |
| `mise run build` + tag `gh1784` | agent, heavy-lock or `remote-build` | Mandatory Gate |
| `boot-test --image localhost/krytis:gh1784` | agent + owner PIN, Rex pane, heavy-lock | Mandatory Gate: the image boots |
| Acceptance steps 2–7 below | **owner on adora** | the fix and its regressions |

**What a VM can't show.** `boot-test` is serial-only. `boot-vm` can't deliver interactive pointer input on a krytis host (`docs/skills/bootc-vm.md` § Interactive VM testing). QEMU has no s2idle or trackpad wake to reproduce the race. An HMP `screendump` could show that the lock screen still renders its buttons, but that proves nothing about the guard.

**Adora procedure** (no image switch needed):

1. Build `desktop/noctalia.bst` on adora (`mise run toolchain-cache-check --pull`, then `mise run bst --pull build desktop/noctalia.bst` from the branch worktree). Then run `mise run noctalia-session-try --debug`. The patch changes no `dependency()`, so session-try is valid (`docs/skills/desktop.md` § Trying a noctalia build in the running session).
2. **Wake click ignored.** Lock, press Suspend on the lock screen, and wait for sleep. Wake by clicking the trackpad without moving the pointer. Expected: the laptop stays awake on the lock screen, and `noctalia.log` shows `ignoring lock-screen button "…"`. Repeat with a tap-to-click wake (the original report involved libinput's late tap processing). Repeat a few times; the race doesn't show on every wake.
3. **Deliberate click still works.** Wake, wait more than 1 s, then click Suspend on purpose. It suspends.
4. **Keyboard shortcut, wake key.** Suspend from the lock screen, then wake with the lock screen's suspend shortcut key. Expected: it only wakes, and the log shows `ignoring lock-screen shortcut`. This is unchanged in A and newly covered before the callback in B.
5. **Keyboard shortcut, deliberate.** More than 1 s after a wake, press the lock screen's suspend shortcut. It suspends.
6. **Password entry right after wake.** Wake, and immediately type the password (or the FIDO2 PIN) and press Enter. The unlock works, and no keystroke is lost to the guard.
7. **Finish** with `mise run noctalia-session-try --revert`. Always do this, even after a reboot, because of the settings-migration trap.

Record the results for steps 2–6 here before archiving. (2026-12-09: the results go on #2005 instead, because the plan is archived with the PR.)

## Risks

- **A deliberate action in the first second after waking is ignored.** This is the same trade-off upstream made for keys. It only ever affects session actions, never the password field.
- **Option A leaves the race open.** A click that beats the resume callback still suspends.
- **Option B changes shared timing.** Keyboard shortcuts are now also ignored while a resume is pending, and in the clock fallback case the 1 s window starts at the first input after the resume instead of at the callback.
  - A wrong `m_resumePending` could block session actions. This is bounded by the 30 s monotonic expiry and by the resume edge clearing it unconditionally.
  - The `application_services.cpp` hunk makes the carry more exposed to drift.
- **Clock sampling (B).** Covered by the bracketed reads, sample rejection, the kept baseline and tests 4–6. The remaining limit is the one stated above: the offset can't prove causation, and the cost is bounded to one input plus 1 s per suspend.
- **Upstream may fix it differently.** An `auto/track-noctalia` bump then fails with "Reversed (or previously applied)" or "Hunk FAILED". Read upstream's log for `src/shell/lockscreen` before rebasing, and drop the patch if upstream's version covers it.

## Decisions for the owner

**In plain terms.** Clicks on the lock screen's buttons need the same "ignore input right after waking" rule that keys already have. The question is whether to also fix a timing hole in that rule, which keys share.

- **Option A** (no timing change):
  - **Keyboard shortcuts:** unchanged.
  - **Clicks:** ignored for 1 s after noctalia *hears* about the resume.
  - **Risk:** if the click is handled before noctalia hears about the resume (a few milliseconds, and possibly what happened on adora), the laptop still suspends again. Small patch, low drift.
- **Option B** (timing change to the shared guard):
  - **Keyboard shortcuts and clicks:** both ignored from the moment the system goes to sleep until 1 s after the resume is processed. A clock-based fallback catches a missed sleep signal.
  - **Risk:** more code in a shared path. A bug there could ignore a deliberate key or click; this is bounded by a 30 s expiry and covered by unit tests. The carry also touches a second file outside the lock screen.

1. **Option A or B.** Required before implementation (step 0). My recommendation is B: A doesn't fix the case the report most likely hit. Step 1's log is context only.
2. **Log level for an ignored click.** Debug (recommended) matches upstream's shortcut path, so the acceptance needs `--debug`. Info would make it visible in normal logs but diverges from upstream style.
3. **Upstream (Upstream Gate).** Whether and when to propose this to noctalia-dev/noctalia, and whether to keep an upstream-shaped branch with the unit test on `kitten-lily/noctalia` for it. noctalia's PR template is bot-enforced (`docs/skills/desktop.md` § Contributing back to `noctalia-dev`).
