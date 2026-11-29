kind: manual
# Runs the noctalia shell as a systemd user service in session.slice (#1253).
#
# Why: config/oomd.bst arms systemd-oomd's memory-pressure kill on each user's
# app.slice. The compositor used to start noctalia itself, which put it in
# app.slice (app-umbriel-<pid>-<n>.scope; niri's was
# app-niri-noctalia-<pid>.scope), so oomd could kill the panel, launcher and
# lock screen together. session.slice is never an oomd candidate.
# files/umbriel/config.toml no longer starts it.
#
# Ordering: umbriel imports its session environment into the user manager
# before graphical-session.target is reached: it imports WAYLAND_DISPLAY ...
# UMBRIEL_SOCKET and only then starts umbriel-session.target, which binds
# graphical-session.target (sessionEnvironmentCommand, src/server/server.cpp).
# start-umbriel imports the whole login environment first, XDG_SESSION_ID
# included. noctalia needs that: outside a login-session
# scope, GetSessionByPID fails, and XDG_SESSION_ID is its only way to find the
# logind session for the Lock/Unlock signals (src/dbus/logind/logind_service.cpp).
# polkit accepts the agent from outside a session through sd_uid_get_display.
#
# ExecCondition: kept as a harmless guard. It was added for accounts created
# before #1253, whose own copy of ~/.config/niri/startup.kdl still spawned
# noctalia; that reason went with niri (#1567). It still covers any user
# config that starts noctalia itself (a hand-edited ~/.config/umbriel
# autostart, say): when that instance is already running, the condition skips
# this unit cleanly instead of failing on noctalia's single-instance lock
# ("noctalia is already running", exit 1).
#
# Restart=on-abnormal: restart after a crash or a kill (a kernel OOM kill
# included), but not after exit 1, which is also the duplicate-instance exit.
#
# KillMode stays control-group: since desktop/noctalia.bst's patch,
# launched apps go to their own app-<id>@<uuid>.service units in app.slice, so
# the only children left in this cgroup are noctalia's helpers and hooks.
build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'

  install-commands:
  - |
    install -Dm644 /dev/null \
      "%{install-root}%{indep-libdir}/systemd/user/noctalia.service"
    cat > "%{install-root}%{indep-libdir}/systemd/user/noctalia.service" <<'EOF'
    [Unit]
    Description=Noctalia desktop shell
    Documentation=https://github.com/noctalia-dev/noctalia
    PartOf=graphical-session.target
    After=graphical-session.target
    Requisite=graphical-session.target

    [Service]
    Slice=session.slice
    ExecCondition=/usr/bin/sh -c '! pgrep -x -U %U noctalia'
    ExecStart=/usr/bin/noctalia
    Restart=on-abnormal

    [Install]
    WantedBy=graphical-session.target
    EOF
  - |
    install -Dm644 /dev/null \
      "%{install-root}%{indep-libdir}/systemd/user-preset/80-noctalia.preset"
    cat > "%{install-root}%{indep-libdir}/systemd/user-preset/80-noctalia.preset" <<'EOF'
    enable noctalia.service
    EOF
