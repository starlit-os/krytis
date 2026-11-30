kind: manual

# Seeds /etc/skel/.config/umbriel/config.toml -- copied into new accounts'
# home dirs by useradd --create-home and by homectl firstboot's --skel default
# (both default to /etc/skel; confirmed SKEL=/etc/skel in the shipped
# /etc/default/useradd, from freedesktop-sdk.bst:vm/config/useradd-ostree.bst).
# Same source directory as config/umbriel-config.bst, which keeps shipping
# /etc/xdg/umbriel/ as the system-wide tier-2 config -- no content is
# duplicated, both elements read from files/umbriel/.
#
# This element exists for the same reason the old niri skel seed did
# (krytis#982, the Umbriel case of #490). noctalia's Umbriel theme
# template -- /usr/share/noctalia/assets/templates/umbriel/, registered in
# builtin.toml as [templates.umbriel], active when theme.templates.builtin_ids
# contains "umbriel" -- renders the live palette to
# ~/.config/umbriel/noctalia.toml and then runs apply.sh, which needs
# ~/.config/umbriel/config.toml to exist so it can include that palette.
#
# Since noctalia v5.4.0 (noctalia-dev/noctalia 86ab912ea, 2026-10-21) a
# missing config.toml makes apply.sh print a warning and exit 1; it writes
# nothing. Without this seed the account keeps reaching
# /etc/xdg/umbriel/config.toml, but the palette is never included, and noctalia
# reports a failed hook on every theme apply. Before v5.4.0, apply.sh instead
# CREATED a config.toml holding only the palette include. Umbriel's lookup is
# first-match and does NOT merge across tiers, so that stub hid
# /etc/xdg/umbriel/config.toml for good -- every krytis default (autostart,
# keybinds, window rules, input) and upstream's packaged /usr/share default
# went silently. That is the bug this element was written for.
#
# With the seed present, apply.sh preserves every user-owned entry in the
# required include.files and adds its own to include.optional.files, which
# umbriel applies AFTER the required list -- so the precedence comes out right
# with no coordination between the two projects -- system config first, live
# palette overriding it. Additive, not destructive. (noctalia <= v5.1.0
# appended to the required list instead and relied on last-entry-wins; v5.2.0
# moved to the optional section and migrates the old entry out. Both orders
# are correct for krytis.)
#
# mise/tasks/umbriel-config-validate asserts this file's PRESENCE, not just the
# validity of whatever is there: an unseeded account validates cleanly. Under
# v5.2.0-v5.3.x it validated while losing every krytis default; since v5.4.0 it
# validates while losing only the palette.
#
# NOTE this is a DIFFERENT file from the tier-2 config (the niri pair, removed
# in #1567, seeded identical content at both tiers). A copy of /etc/xdg's config.toml
# would work too, but it would freeze that copy in every existing home
# directory; an include keeps the account tracking the image.

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    install -Dm644 skel-config.toml \
      "%{install-root}%{sysconfdir}/skel/.config/umbriel/config.toml"
  - '%{install-extra}'

sources:
- kind: local
  path: files/umbriel
