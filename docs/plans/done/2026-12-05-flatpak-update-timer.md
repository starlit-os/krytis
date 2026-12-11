# Replace the Bazaar daemon with the update timer

Tracked in [Krytis #1909](https://github.com/starlit-os/krytis/issues/1909). Removing unused runtimes is [#1910](https://github.com/starlit-os/krytis/issues/1910), which is out of scope here.

## Why

Every Umbriel session starts `bazaar-daemon --no-window` (`files/umbriel/config.toml` `[general].autostart`). Only noctalia's `dumbasaroc/bazaarsearch` plugin uses it, and the skel `settings.toml` enables that plugin by default (#763). No other part of the image needs the daemon.

Flatpak updates don't depend on it either. `starlit-update.service` already runs `flatpak update --system` daily. `files/bazaar/bazaar.yaml` sets `hide-auto-update-options: true`, so on a fresh account Bazaar's own auto-update stays off and can't be switched on. As a result, nothing updates `--user` Flatpaks. On melog on 2026-12-05, `flatpak remote-ls --user --updates` listed a pending update for Heroic (`com.heroicgameslauncher.hgl`, a `--user` install on its beta branch).

## Changes

| File | Change |
| --- | --- |
| `files/starlit-update/starlit-update-user.service` | Add `ExecStart=-/usr/bin/flatpak update --user --noninteractive --assumeyes` after `mise upgrade`. Update `Description=` to cover both. The leading `-` lets one step fail without blocking the other, as in the system unit. |
| `files/starlit-update/starlit-update-user.timer` | Update `Description=` only. The timer and its user preset already exist and are enabled, so existing accounts need no preset step. |
| `elements/config/starlit-update.bst` | Header comment: the user unit now also updates user Flatpaks. |
| `files/umbriel/config.toml` | Remove the `autostart` key and its comment. |
| `files/noctalia-skel/settings.toml` | `[plugins].enabled = []`. Keep the three `[[plugins.source]]` entries so the plugin is still one toggle away. |
| `mise/tasks/compositor-smoke` | Replace the autostart marker (see below). |
| `docs/skills/desktop.md` | Rework § noctalia plugins: skel enabling stays, and `bazaarsearch` becomes an opt-in example. Update the other mentions of the daemon spawn. |
| `docs/skills/bst.md` | In § Bazaar curated config, update the bullets that say krytis spawns the daemon. Keep the duplicate-daemon bullet, reframed for accounts that turned Bazaar's auto-update on under niri. |
| `elements/config/bazaar-config.bst`, `files/bazaar/bazaar.yaml`, `files/bazaar/bazaar-host-etc.service` | Comments that cite the session spawn or `starlit-update` coverage. |
| `docs/design/image-inventory.md` | `starlit-update` row: add user Flatpaks. |

Bazaar remains preinstalled as the store, with the curated page, blocklist and `bazaar-host-etc.service`.

### The compositor-smoke marker

`--shipped-config` requires the `launch requested for 'flatpak run --command=bazaar-daemon …'` line. That line proves the `[include]` overlay merged at runtime, not merely parsed. With the autostart gone, the shipped and default runs produce identical logs, so the check needs another signal.

Replace it with `-s`, which spawns a probe that asks the running compositor for a value krytis sets in an *included* fragment:

```sh
umbriel -s 'echo "smoke: layout.gap=<$(umbriel config get layout.gap 2>&1)>"'
```

`layout.gap` comes from `files/umbriel/layout.toml` (`4`; upstream `8`). A key set directly in `config.toml`, such as `general.show_cheatsheet`, would still pass with every include dropped (entrapta's review). Tested on 2026-12-05 against `localhost/krytis:latest`: `<4>` with the shipped config and `<8>` with `-c` on an empty file. Require the exact `smoke: layout.gap=<4>` in `--shipped-config` mode and `smoke: layout.gap=<8>` in default mode. The angle brackets stop `4` from matching `40`.

## Existing accounts

The skel file is copied only once, and the gsetting lives in each user's dconf. After the image update, an existing account can be in any of these states:

- **Plugin enabled:** `/bzr` keeps working only if the plugin's `busctl` call D-Bus-activates the SearchProvider. Verified cold on melog on 2026-12-05: after `flatpak kill io.github.kolunmi.Bazaar`, `busctl --user call io.github.kolunmi.Bazaar.SearchProvider /io/github/kolunmi/Bazaar/SearchProvider org.gnome.Shell.SearchProvider2 GetInitialResultSet as 1 firefox` returned 17 ids. The user journal logged `Activating service name='io.github.kolunmi.Bazaar.SearchProvider' requested by … busctl`. Repeat on adora before relying on it there.
- **Bazaar `auto-update` true, no autostart file:** Bazaar only runs updates while the app is open. The timer covers the rest, and the setting is otherwise inert.
- **Autostart file present** (`~/.config/autostart/io.github.kolunmi.Bazaar.desktop`, written under niri): that daemon keeps running alongside the timer. This is harmless, but the account no longer needs it. Delete the file.

## Check melog and adora

Run on each machine before and after the change. Melog's pre-change state is recorded here. Adora was offline on 2026-12-05, so its column is its first check, on 2026-12-10, already on an image with the change (`26.08.202612091740`).

```sh
grep -A1 '^\[plugins\]' ~/.local/state/noctalia/settings.toml
flatpak run --command=gsettings io.github.kolunmi.Bazaar get io.github.kolunmi.Bazaar auto-update
ls ~/.config/autostart/io.github.kolunmi.Bazaar.desktop
pgrep -af bazaar-daemon
flatpak remote-ls --user --updates
systemctl --user list-timers starlit-update-user.timer
```

| Check | melog (2026-12-05) | adora (2026-12-10) |
| --- | --- | --- |
| `bazaarsearch` enabled | no (`mx-control`, `tailnet`, `xwayland`) | yes (`bazaarsearch`, `tailnet`, `battery-threshold`). Cold activation returned 17 ids, so it stays. |
| Bazaar `auto-update` | `true` | `true` |
| Autostart file | absent | absent |
| `bazaar-daemon` running | yes (session spawn) | no |
| Pending `--user` updates | Heroic | none |
| `starlit-update-user.timer` | enabled, last ran 00:57 | enabled, last ran 01:40 |

Record each machine's state before changing any account setting. After the change, also confirm the two points that differ per account:

- If the autostart file is present, delete it and confirm that `pgrep -af bazaar-daemon` is empty after the next login.
- If `bazaarsearch` is enabled, run the cold-activation `busctl` call above. Keep the plugin only if it returns results.

## Result

Both machines passed on 2026-12-10, on image `26.08.202612091740` (#1911 and #1912 included). The full outputs are in #1921: [melog](https://github.com/starlit-os/krytis/issues/1921#issuecomment-7598565308) and [adora](https://github.com/starlit-os/krytis/issues/1921#issuecomment-7599979132).

- **`bazaar-daemon`:** not running after login on either machine. Neither has an autostart file.
- **`starlit-update-user.service`**, started by hand on AC power and unmetered: `Result=success` on both, with no condition skip and no error in the invocation's journal. Melog's two pending `--user` updates (OpenTubeX and GNOME Platform nightly) were applied, and `remote-ls --user --updates` was empty afterwards. Adora had none pending. On melog, `flatpak update --user` also installed a user copy of `org.gtk.Gtk3theme.adw-gtk3-dark`, as an automatic related ref of a user runtime. That's harmless, but it duplicates the pinned system copy.
- **`starlit-update.service`**, started as root: `Result=success` on both. bootc reported no new image. `flatpak uninstall --system --unused` removed melog's six unused refs and adora's seven, plus adora's GNOME Platform 49, which the Platform 51 update left unused. On both machines a re-run then listed nothing, and the pinned runtimes were still installed.

## Verify

1. `mise run build` (or `mise run remote-build` from adora). Then run `mise run compositor-smoke` and `mise run compositor-smoke --shipped-config`. Both must pass with the new markers.
2. `mise run boot-test`.
3. On each machine, on the new image after a fresh login:
   - `pgrep -af bazaar-daemon` is empty, unless an autostart file is present.
   - `systemctl --user is-enabled starlit-update-user.timer` prints `enabled` and `list-timers` shows a next run.
   - Record `flatpak remote-ls --user --updates`. Heroic on melog was pending on 2026-12-05.
   - The unit skips when on battery, in power-saver mode or on a metered connection (`ConditionACPower=`, `check-conditions.sh`). Its `-` prefix also lets a failed `flatpak` leave the unit successful. So check the specific invocation, not the unit result. Run `systemctl --user start starlit-update-user.service` on AC power, unmetered and not in power-saver mode. Then run `journalctl --user -u starlit-update-user _SYSTEMD_INVOCATION_ID=$(systemctl --user show -p InvocationID --value starlit-update-user.service)`. It must show `flatpak update` output with no error, and no `ExecCondition` skip.
   - Re-run `flatpak remote-ls --user --updates`. Anything pending before must be gone, unless the journal shows a real failure.
4. `mise run docs-links`.
5. Grep `docs/`, `files/` and open issues for stale claims: `git grep -n 'bazaar-daemon\|bazaarsearch'` and `gh issue list --state open --search 'bazaar-daemon in:body'`. #1419 (upstream duplicate-daemon report) still applies to accounts with the autostart file. Update its body to say krytis no longer spawns the daemon.
