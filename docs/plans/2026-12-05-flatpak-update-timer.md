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

Replace it with `-s`, which spawns a command that asks the running compositor for a value only krytis sets:

```sh
umbriel -s 'echo "smoke: show_cheatsheet=$(umbriel config get general.show_cheatsheet 2>&1)"'
```

Tested on 2026-12-05 against `localhost/krytis:latest`: it prints `false` with the shipped config and `true` with `-c` on an empty file. Require `smoke: show_cheatsheet=false` in `--shipped-config` mode and `smoke: show_cheatsheet=true` in default mode. The default-mode check also proves the empty-file isolation still works.

## Existing accounts

The skel file is copied only once, and the gsetting lives in each user's dconf. After the image update, an existing account can be in any of these states:

- **Plugin enabled:** `/bzr` still works. Flatpak exports `io.github.kolunmi.Bazaar.SearchProvider.service`, and on melog `busctl --user list` shows `io.github.kolunmi.Bazaar` as activatable. Verify cold activation in step 3 below.
- **Bazaar `auto-update` true, no autostart file:** Bazaar only runs updates while the app is open. The timer covers the rest, and the setting is otherwise inert.
- **Autostart file present** (`~/.config/autostart/io.github.kolunmi.Bazaar.desktop`, written under niri): that daemon keeps running alongside the timer. This is harmless, but the account no longer needs it. Delete the file.

## Check melog and adora

Run on each machine before and after the change. Melog's pre-change state is recorded here. Adora was offline on 2026-12-05.

```sh
grep -A1 '^\[plugins\]' ~/.local/state/noctalia/settings.toml
flatpak run --command=gsettings io.github.kolunmi.Bazaar get io.github.kolunmi.Bazaar auto-update
ls ~/.config/autostart/io.github.kolunmi.Bazaar.desktop
pgrep -af bazaar-daemon
flatpak remote-ls --user --updates
systemctl --user list-timers starlit-update-user.timer
```

| Check | melog (2026-12-05) | adora |
| --- | --- | --- |
| `bazaarsearch` enabled | no (`mx-control`, `tailnet`, `xwayland`) | pending |
| Bazaar `auto-update` | `true` | pending |
| Autostart file | absent | pending |
| `bazaar-daemon` running | yes (session spawn) | pending |
| Pending `--user` updates | Heroic | pending |
| `starlit-update-user.timer` | enabled, last ran 00:57 | pending |

After the change, also confirm the two points that differ per account:

- If the autostart file is present, delete it and confirm that `pgrep -af bazaar-daemon` is empty after the next login.
- If `bazaarsearch` is enabled, decide whether to keep it on that machine. Step 3 shows whether it still works without the spawn.

## Verify

1. `mise run build` (or `mise run remote-build` from adora). Then run `mise run compositor-smoke` and `mise run compositor-smoke --shipped-config`. Both must pass with the new markers.
2. `mise run boot-test`.
3. On melog, on the new image after a fresh login: `pgrep -af bazaar-daemon` is empty. Run `systemctl --user start starlit-update-user.service`, then `journalctl --user -u starlit-update-user -n 30`. The log should show Heroic updating, and `flatpak remote-ls --user --updates` should then be empty. To check cold activation, temporarily enable `bazaarsearch`, run `flatpak kill io.github.kolunmi.Bazaar`, and run `/bzr firefox`. Results mean D-Bus activation backs the plugin. No results means a user who opts in must add the autostart back themselves. Record which one happened in `docs/skills/desktop.md`.
4. `mise run docs-links`.
5. Grep `docs/`, `files/` and open issues for stale claims: `git grep -n 'bazaar-daemon\|bazaarsearch'` and `gh issue list --state open --search 'bazaar-daemon in:body'`. #1419 (upstream duplicate-daemon report) still applies to accounts with the autostart file. Update its body to say krytis no longer spawns the daemon.
