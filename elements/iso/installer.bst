# The installer and the live session's settings, as the tree that
# files/live-iso/build.py lays into the ISO's /etc and /var. It ships on
# the ISO only: nothing here is in the image, and the installer removes it
# after the install (cleanup-paths is its list).
#
# Ported from projectbluefin/dakota elements/iso/installer.bst (#1940),
# in sync with the commit in files/live-iso/UPSTREAM. Krytis changes: runtime-gnu instead of Dakota's
# core/sandbox-tools.bst for the shell, and the Noctalia and Umbriel settings
# new accounts get, for the live user (#2160). Update path: local sources
# only; mise run live-iso-drift reports what changed there
# (docs/skills/live-iso.md § Syncing with Dakota).
kind: manual

build-depends:
  - freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
  - freedesktop-sdk.bst:components/findutils.bst
  - freedesktop-sdk.bst:components/grep.bst
  - freedesktop-sdk.bst:components/glib.bst
  - freedesktop-sdk.bst:components/python3.bst
  - gnome-build-meta.bst:core-deps/dconf.bst

sources:
  - kind: local
    path: files/live-iso/installer
  # What config/noctalia-skel.bst and config/umbriel-skel.bst put in /etc/skel.
  - kind: local
    path: files/noctalia-skel
    directory: noctalia-skel
  - kind: local
    path: files/umbriel
    directory: umbriel

variables:
  tree: "%{install-root}%{datadir}/dakota-live-installer"
  strip-binaries: ""

config:
  build-commands:
    - |
      glib-compile-resources --sourcedir=ui \
        --target=org.projectbluefin.Installer.gresource ui/gresources.xml
      mkdir dconf.d
      cp data/dconf-live.ini dconf.d/live
      dconf compile dconf-user dconf.d
      python3 live-noctalia.py noctalia-skel/settings.toml >noctalia-settings.toml

  install-commands:
    - |
      etc="%{tree}/etc" var="%{tree}/var"
      install -Dm755 -t "$var/opt/dakota-installer" daemon.py cleanup.py ui/installer.py
      install -Dm644 -t "$var/opt/dakota-installer" disks.py origin.py strength.py
      install -Dm644 -t "$var/opt/dakota-installer" org.projectbluefin.Installer.gresource
      install -Dm644 -t "$etc/xdg/autostart" data/org.projectbluefin.Installer.desktop
      install -Dm644 -t "$etc/dbus-1/system.d" data/org.gnome.Installer1.conf
      install -Dm644 -t "$etc/systemd/system" data/dakota-installer.service \
        data/dakota-live-cleanup.service
      mkdir -p "$etc/systemd/system/multi-user.target.wants"
      ln -s ../dakota-installer.service ../dakota-live-cleanup.service \
        "$etc/systemd/system/multi-user.target.wants/"
      install -Dm644 data/dakota-live.tmpfiles "$etc/tmpfiles.d/dakota-live.conf"
      install -Dm644 data/accountsservice-live "$var/lib/AccountsService/users/live"

      # The live user: initial setup is already done, the tour stays closed,
      # and no secret service runs, so nothing asks a passwordless user to
      # unlock a keyring.
      home="$var/home/live"
      install -Dm644 dconf-user "$home/.config/dconf/user"
      # The installer starts with the session. This entry puts it in the
      # live user's app grid too, to open it again after "Try Bluefin".
      install -Dm644 -t "$home/.local/share/applications" data/org.projectbluefin.Installer.desktop
      echo yes >"$home/.config/gnome-initial-setup-done"
      # Krytis (#1940, #2160): the live home is this tree, not /etc/skel, so
      # what the skel gives new accounts is installed here too: Noctalia's
      # settings and palette, without the lock screen and idle suspend
      # (live-noctalia.py), the marker that keeps its "Welcome to Noctalia"
      # dialog closed, and the Umbriel config its theme is included from.
      noctalia="$home/.local/state/noctalia"
      install -Dm644 noctalia-skel/.setup-complete "$noctalia/.setup-complete"
      install -Dm644 noctalia-settings.toml "$noctalia/settings.toml"
      install -Dm644 -t "$noctalia/community-palettes" noctalia-skel/community-palettes/*.json
      install -Dm644 umbriel/skel-config.toml "$home/.config/umbriel/config.toml"
      mkdir -p "$home/.config/systemd/user"
      for unit in oo7-daemon.service oo7-portal.service gnome-keyring-daemon.service \
                  gnome-keyring-daemon.socket dbus-org.freedesktop.secrets.service; do
        ln -s /dev/null "$home/.config/systemd/user/$unit"
      done

      # What cleanup.py removes on the installed system's first boot: every
      # file and link added here, as paths on the running system, plus the
      # directories that are this tree's alone.
      (
        cd "%{tree}"
        find etc var \( -type f -o -type l \) ! -path 'var/home/live/*' -printf '/%p\n'
        echo /var/home/live
        echo /var/opt/dakota-installer
      ) >cleanup-paths.unsorted
      LC_ALL=C sort cleanup-paths.unsorted >cleanup-paths
      # An empty list would leave the installer on every installed system.
      grep -qx /etc/systemd/system/dakota-installer.service cleanup-paths
      grep -qx /etc/systemd/system/dakota-live-cleanup.service cleanup-paths
      install -Dm644 -t "$var/opt/dakota-installer" cleanup-paths
