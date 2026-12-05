kind: manual

# /etc/xdg/xdg-desktop-portal/<desktop>-portals.conf: krytis's changes to
# the portal routing xdg-desktop-portal-umbriel ships upstream.
#
# xdp falls through config files per interface
# (xdp-portal-config.c::xdp_portal_config_find, 1.22.1): an interface with no
# key here, and no default= here, resolves from the upstream file in
# /usr/share.
#
# umbriel-portals.conf is not a delta. Its default=umbriel;gnome;gtk4 shadows
# upstream's default=umbriel;gtk for every interface those backends
# implement, so Umbriel gets xdp-gnome (Settings, FileChooser, …) plus pins:
# Access and Notification on gtk4 (xdg-desktop-portal-gtk4, #1889), none for
# what needs gnome-shell, Secret → oo7-portal (krytis#1029). Inhibit and Email
# reach gtk4 through default=. Nothing routes to xdp-gtk (gtk) any more.
#
# /etc/xdg rather than %{datadir}: the upstream file already owns
# /usr/share/xdg-desktop-portal/umbriel-portals.conf, and XDG_CONFIG_DIRS
# is the system-wide config tier, still overridable per user in ~/.config
# (same reasoning as config/xdg-terminals-list.bst).
#
# mise run portal-routing-check asserts the resolved routing. It fails on a
# key whose removal changes nothing, and on an Umbriel none pin once
# umbriel.portal declares that interface (drop the key then).
# See docs/skills/desktop.md § xdg-desktop-portal routing.

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    for f in *-portals.conf; do
      install -Dm644 "$f" "%{install-root}%{sysconfdir}/xdg/xdg-desktop-portal/$f"
    done
  - '%{install-extra}'

sources:
- kind: local
  path: files/xdg-desktop-portal
