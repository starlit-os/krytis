#!/usr/bin/env python3
"""Krytis (#2160): Noctalia's settings.toml for the live session.

usage: live-noctalia.py SKEL_SETTINGS >LIVE_SETTINGS

Runs when iso/installer.bst is built. The live session gets the settings new
accounts get (files/noctalia-skel/settings.toml), except what cannot work for
the live user, who has no password:

- no lock screen, neither by idling, nor by hand, nor before a suspend;
- no idle suspend: resuming on install media is unreliable. The installer
  blocks sleep only while it writes the disk (#2166).

The screen still goes off.

An edit of the skel's text and not a second file, so the two can't drift
apart. An override in ~/.config/noctalia would lose to settings.toml, which
Noctalia reads last.
"""
from __future__ import annotations

import re
import sys
import tomllib

HEADER = re.compile(r"^\s*\[\[?\s*([^]]+?)\s*\]")
REPLACED = ("idle", "lockscreen")


def without_tables(text: str, names: tuple[str, ...]) -> str:
    """`text` without the top-level tables in `names` and their subtables."""
    kept, skip = [], False
    for line in text.splitlines(keepends=True):
        header = HEADER.match(line)
        if header:
            skip = header.group(1).split(".")[0].strip() in names
        if not skip:
            kept.append(line)
    return "".join(kept)


def live_settings(text: str) -> str:
    skel = tomllib.loads(text)
    screen_off = skel["idle"]["behavior"]["screen-off"]
    if screen_off["action"] != "screen_off" or not screen_off["enabled"]:
        raise SystemExit("live-noctalia.py: the skel's screen-off idle rule changed")
    live = without_tables(text, REPLACED).rstrip("\n") + f"""

[idle]
behavior_order = [ "screen-off" ]

    [idle.behavior.screen-off]
    action = "screen_off"
    enabled = true
    timeout = {screen_off["timeout"]}

[lockscreen]
enabled = false
"""
    # Everything else has to come through unchanged.
    expected = {key: value for key, value in skel.items() if key not in REPLACED}
    expected["idle"] = {"behavior_order": ["screen-off"],
                        "behavior": {"screen-off": {"action": "screen_off", "enabled": True,
                                                    "timeout": screen_off["timeout"]}}}
    expected["lockscreen"] = {"enabled": False}
    if tomllib.loads(live) != expected:
        raise SystemExit("live-noctalia.py: more than the idle and lock screen settings changed")
    return live


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as settings:
        sys.stdout.write(live_settings(settings.read()))
