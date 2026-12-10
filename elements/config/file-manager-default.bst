kind: manual

# Luciole as Umbriel's default file manager, adopted after the #1845 trial
# (docs/plans/done/2026-12-01-luciole-default-trial.md). Everything that makes
# Luciole the default landed in one commit, together with desktop/luciole.bst
# (FileManager1 activation file kept), files/xdg-desktop-portal/
# umbriel-portals.conf (FileChooser=luciole;gnome), files/umbriel/binds.toml
# (Mod+E) and mise/tasks/portal-routing-check. Revert that commit to return
# to Nautilus.
#
# 1. /usr/share/applications/umbriel-mimeapps.list: inode/directory →
#    Luciole, then Nautilus. Desktop-scoped, so only XDG_CURRENT_DESKTOP=Umbriel
#    reads it, and a user's ~/.config/mimeapps.list or an admin's /etc/xdg file
#    still takes precedence (MIME Apps spec lookup order).
#
# 2. Nautilus's org.freedesktop.FileManager1 activation file is deleted at
#    compose time. Luciole's dev.noctalia.luciole.FileManager1.service claims
#    the same name, and with two activation files for one name the bus picks
#    either (docs/skills/desktop.md § Two activation files for one D-Bus name).
#    Only that file goes: org.gnome.Nautilus.service and Nautilus's desktop
#    entry stay, so Nautilus keeps working, and a running Nautilus still
#    requests FileManager1 at runtime. Started before anything activates
#    Luciole, it takes the name, and reveals (ShowItems, portal OpenDirectory)
#    land in Nautilus while it runs. #1845 accepted that.
#
#    An integration command rather than a mirror of gnome-build-meta's
#    core/nautilus.bst: the mirror would rebuild Nautilus in krytis's project
#    scope and need its own drift check, update-path entry and inventory row
#    for a one-file deletion. Integration commands run when
#    oci/krytis/runtime.bst composes the stack, after every element is staged,
#    and the compose drops files an integration command removes. Plain `rm`,
#    not `rm -f`: if gnome-build-meta renames the file, the build fails here
#    instead of quietly shipping two activators again. Nautilus is a
#    dependency so the file is staged wherever this element is integrated.

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- gnome-build-meta.bst:core/nautilus.bst
- desktop/luciole.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - install -Dm644 umbriel-mimeapps.list "%{install-root}%{datadir}/applications/umbriel-mimeapps.list"
  - '%{install-extra}'

public:
  bst:
    integration-commands:
    - rm "%{datadir}/dbus-1/services/org.freedesktop.FileManager1.service"

sources:
- kind: local
  path: files/file-manager
