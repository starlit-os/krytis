kind: stack

# Desktop session stack.
# Provides: Umbriel compositor + greetd login manager + noctalia shell + XDG portals + oo7 secrets.
# Plug into oci/krytis/stack.bst alongside base-system and bootc.
depends:
  # ── GPU / Mesa ─────────────────────────────────────────────────────────
  # mesa-default installs /etc/ld.so.conf.d/00_mesa.conf so ldconfig
  # can find libgbm and other mesa libs at GL/default/lib at runtime.
  - freedesktop-sdk.bst:vm/mesa-default.bst

  # ── Login manager ──────────────────────────────────────────────────────
  # greetd + cage + wlr-randr + noctalia-greeter + PAM/config files.
  - config/greetd-config.bst

  # Seeds /var/lib/noctalia-greeter/greeter.toml (hide_logo = true) and
  # sync.toml (preselect Umbriel where no session is saved, #1566) once via
  # a ConditionPathExists-gated oneshot unit. /var is runtime state in the
  # bootc composefs layout, so the config cannot be baked into the image.
  # Closes #296.
  - config/greeter-config-seed.bst

  # ── Compositor ─────────────────────────────────────────────────────────
  # Umbriel is the only session since #1567 (niri removed). The greeter
  # preselects it where nothing is saved (config/greeter-config-seed.bst) and
  # the live ISO autologins into it. See docs/skills/desktop.md's Umbriel
  # section.
  - desktop/umbriel.bst
  # fdsdk 26.08.5's libseat ships seatd.service and preset-all would enable
  # it; Umbriel and greetd use logind, so it's disabled. See the element.
  - config/seatd-disable.bst

  # ── Shell ───────────────────────────────────────────────────────────────
  - desktop/noctalia.bst
  # Runs noctalia as a user service in session.slice so systemd-oomd (armed on
  # app.slice only) can never pick the shell and lock screen (#1253).
  - config/noctalia-service.bst
  # D-Bus services noctalia's panels drive directly: org.bluez (Bluetooth) and
  # org.freedesktop.UPower (battery; also idle-suspend-on-battery and the
  # power-profile hook below). Declared here (#1890); before, bluez came only
  # through pipewire and the portal backends, UPower through power-profiles-
  # daemon and Nautilus.
  - freedesktop-sdk.bst:components/bluez.bst
  - gnome-build-meta.bst:core-deps/upower.bst

  # Battery/AC power-profiles-daemon switch script for noctalia's [hooks]
  # battery_discharging / battery_charging. Opt-in -- ships the script only,
  # doesn't enable anything by default. See docs/design/power-profile-auto-switch.md.
  - config/battery-power-profile-hook.bst
  # Battery-only idle suspend helper, called by the 15-minute idle rule in
  # noctalia-skel. Exits without suspending on AC (#1774).
  - config/idle-suspend-on-battery.bst

  # ── Terminal ────────────────────────────────────────────────────────────
  - desktop/ghostty.bst

  # ── Virtual console (VT2-4) ─────────────────────────────────────────────
  # kmscon replaces fbcon with a KMS/DRM-rendered console on VT2-4, leaving
  # VT1 to greetd. config/kmscon.bst enables only the tty2/tty3/tty4 instances
  # of kmsconvt@, via static getty.target.wants symlinks (#503).
  - config/kmscon.bst

  # ── XDG portals ────────────────────────────────────────────────────────
  # The portal service itself, which the backends below plug into. Declared
  # (#1890) rather than left to xdp-gnome/xdp-gtk's runtime deps, so removing
  # a backend (#1889 drops xdp-gtk) can't take it out.
  - freedesktop-sdk.bst:components/xdg-desktop-portal.bst
  # xdp-gtk (GTK3) stays installed, unrouted, until PR 2 of #1889 removes it,
  # so rolling back the gtk4 routing is a config revert.
  - gnome-build-meta.bst:core-deps/xdg-desktop-portal-gtk.bst
  - gnome-build-meta.bst:core-deps/xdg-desktop-portal-gnome.bst
  # Access/Notification/Inhibit/Email backend, a four-interface GTK4 build
  # (#1889, #181).
  - desktop/xdg-desktop-portal-gtk4.bst
  # Umbriel's own Screencast/Screenshot portal backend -- upstream ships its
  # own umbriel-portals.conf routing (default=umbriel;gtk), which krytis's
  # /etc/xdg file below shadows (#1029).
  - desktop/xdg-desktop-portal-umbriel.bst
  # krytis's /etc/xdg routing over umbriel's file: Secret → oo7-portal
  # (#1028), Umbriel through xdp-gnome (#1029), and none pins for what
  # xdp-gnome can't serve without gnome-shell (#1029, #1055).
  - config/xdg-desktop-portal-routing.bst

  # ── Credentials ────────────────────────────────────────────────────────
  # oo7: memory-safe Secret Service daemon (org.freedesktop.secrets) + pam_oo7.so
  # + oo7-portal, the org.freedesktop.impl.portal.Secret backend (#1028).
  # Replaces gnome-keyring. D-Bus session activation via a systemd symlink.
  # pam_oo7.so is wired into greetd's PAM stack in config/greetd-config.bst.
  #
  # NOTE: sdk/gcr-3.bst is deliberately NOT pulled in. gnome-keyring depended on it
  # transitively and that is how gcr-prompter reached the image; this testbed drops
  # it on purpose. Unlock prompts go to org.gnome.keyring.SystemPrompter, served by
  # krytis-prompter below. See docs/design/secrets-service.md.
  - gnome-build-meta.bst:core-deps/oo7-daemon.bst
  - gnome-build-meta.bst:core-deps/oo7-pam.bst
  - gnome-build-meta.bst:core-deps/oo7-portal.bst
  - config/oo7-login-helper.bst
  #
  # krytis-prompter: the standalone, D-Bus-activated SystemPrompter oo7 calls for
  # every unlock prompt (#1502). Activated on demand, so it answers whether or not
  # noctalia is running.
  - desktop/krytis-prompter.bst
  #
  # ssh-agent-env: exports SSH_AUTH_SOCK=$XDG_RUNTIME_DIR/gcr/ssh for fish.
  # It depends on gcr-4 (#1890), which ships gcr-ssh-agent.socket, but nothing
  # pointed clients at that socket; oo7 has no
  # ssh-agent of its own. Guarded on the variable being unset and the socket
  # existing, so it is inert outside a live user session.
  - config/ssh-agent-env.bst
  #
  # proton-pass-keyring: PROTON_PASS_LINUX_KEYRING=dbus, so pass-cli parks its
  # local encryption key in oo7's on-disk collection instead of the kernel
  # keyring, which the kernel drops at reboot — otherwise every boot force-logs
  # the CLI out and `mise run pull-keys` needs a fresh browser login.
  - config/proton-pass-keyring.bst

  # ── User accounts ──────────────────────────────────────────────────────
  # accounts-daemon: AccountsService D-Bus daemon. noctalia-greeter queries
  # org.freedesktop.Accounts for user avatar paths (IconFile property).
  # Without it the greeter falls back to the generic person glyph. D-Bus
  # activated — no systemd preset needed. Closes #182. Lives in gnome-build-meta's
  # freedesktop-sdk-extra.bst junction since gnome-build-meta eaa10b21 (MR !5085).
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/accountsservice.bst

  # ── Files ───────────────────────────────────────────────────────────────
  - gnome-build-meta.bst:core/nautilus.bst
  # Luciole: noctalia-dev's file manager (#1649), Umbriel's default
  # (#1845). Nautilus stays installed as the fallback.
  - desktop/luciole.bst
  - config/file-manager-default.bst
  # gvfs-daemon: GIO volume monitor runtime plugins via D-Bus. Without it Nautilus
  # has no volume monitor (gvfs-udisks2-volume-monitor) so non-boot disks do not
  # appear in the sidebar, and trash:// and network mounts (SMB/NFS/SFTP) are broken.
  # gvfs-daemon depends on udisks2, so this covers both. Closes #157.
  - gnome-build-meta.bst:core/gvfs-daemon.bst

  # ── Flatpak ────────────────────────────────────────────────────────────
  # Flatpak itself: config/flatpak-preinstall.bst installs Bazaar and the
  # system apps with it. Declared (#1890); it used to arrive only as a runtime
  # dep of xdp-gnome/xdp-gtk.
  - freedesktop-sdk.bst:components/flatpak.bst
  # flathub-config adds the Flathub remote to /usr/share/flatpak/remotes.d/ so it is
  # available system-wide without a post-boot manual setup step.
  - gnome-build-meta.bst:gnomeos-deps/flathub-config.bst

  # ── X11 compatibility ──────────────────────────────────────────────────
  # xwayland.bst: the Xwayland server binary. Umbriel starts it through
  # wlroots' own Xwayland support (#1040).
  - freedesktop-sdk.bst:components/xwayland.bst

  # ── Vulkan ICD discovery ────────────────────────────────────────────────
  # fdsdk mesa installs ICDs under /usr/lib/.../GL/vulkan/icd.d/ which the
  # Vulkan loader does not search. compat-vulkan-link symlinks that path to
  # /usr/share/vulkan/icd.d/ so radv/lvp/etc. are discoverable. Required by
  # Zink (OpenGL-over-Vulkan) and any direct Vulkan app. Closes #94 partial.
  - freedesktop-sdk.bst:components/compat-vulkan-link.bst

  # ── Fonts ──────────────────────────────────────────────────────────────
  # Symbols Nerd Font: symbols-only variant providing icon glyphs used by
  # terminals (ghostty) and UI components that reference nerd font codepoints.
  - desktop/symbols-nerd-font.bst
  # Noto Color Emoji: color emoji font for broad Unicode emoji coverage.
  - freedesktop-sdk.bst:components/noto-emoji.bst
  # Noto Sans and Serif CJK with language-specific Fontconfig fallback.
  - freedesktop-sdk.bst:components/noto-cjk.bst
  # DejaVu: broad Unicode coverage fallback (Dingbats U+2700–U+27BF, geometric
  # shapes, etc.) — fills gaps in MonoLisaCode outside Nerd Font PUA ranges.
  - freedesktop-sdk.bst:components/dejavu-fonts.bst
  # Noto Sans Symbols 2: Misc Technical / Geometric Shapes / arrows fallback
  # (⏵ U+23F5 and friends) for terminal UIs. Rex Rune's fixed symbol-family
  # list names it (#1950).
  - desktop/noto-sans-symbols2.bst
  # Adwaita fonts: GNOME system UI font.
  - gnome-build-meta.bst:sdk/adwaita-fonts.bst

  # ── Icons ──────────────────────────────────────────────────────────────
  # Papirus: flat icon theme providing Papirus, Papirus-Dark, and Papirus-Light
  # variants. Closes #208.
  - desktop/papirus-icon-theme.bst
  # adw-gtk3: GTK3 theme matching libadwaita/GTK4 styling, so GTK3 apps
  # look consistent alongside GTK4/libadwaita apps.
  - desktop/adw-gtk3.bst
  # gtk-settings: sets Papirus as the system-wide GTK icon theme and
  # adw-gtk3-dark as the system-wide GTK theme via /etc/gtk-3.0/settings.ini
  # and dconf.
  - config/gtk-settings.bst

  # ── Camera ─────────────────────────────────────────────────────────────
  # libcamera: camera abstraction library (UVC, IPU3, etc.).
  # pipewire-daemon: includes spa-0.2/libcamera (built with -Dlibcamera=enabled),
  #   which is the PipeWire libcamera source node; apps access cameras via the
  #   PipeWire/WirePlumber graph and the xdg-desktop-portal camera portal.
  # wireplumber: session/policy manager — required for pipewire-daemon to route
  #   streams between sources (libcamera) and sinks (apps/portal).
  # vm/config/pipewire: installs the user-preset that enables pipewire.socket
  #   and pipewire-pulse.socket on first login.
  # Note: v4l2loopback (virtual V4L2 device kernel module) is out-of-tree and
  #   CachyOS ships no prebuilt package for it; see docs/skills/desktop.md
  #   § Camera Stack.
  - freedesktop-sdk.bst:components/libcamera.bst
  - freedesktop-sdk.bst:components/pipewire-daemon.bst
  - freedesktop-sdk.bst:components/wireplumber.bst
  - freedesktop-sdk.bst:vm/config/pipewire.bst

  # ── XDG utilities ──────────────────────────────────────────────────────
  # xdg-open: opens URLs/files via xdg-desktop-portal (org.freedesktop.portal.OpenURI).
  # Required for ghostty URL links and any app that calls xdg-open.
  - desktop/xdg-utils.bst
  # wl-clipboard: wl-copy / wl-paste, the command-line Wayland clipboard
  # (#1961). Axel's terminal composer pastes images with
  # `wl-paste --list-types` / `--type image/png`, and editors and scripts copy
  # through wl-copy. Umbriel offers ext/wlr data-control to unsandboxed
  # clients, so both work from a terminal without a focused surface. wl-copy
  # guesses MIME types with xdg-mime from desktop/xdg-utils.bst above.
  # Reused from freedesktop-sdk-extra and kept current by track-core-junctions.
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/wl-clipboard.bst
  # xdg-terminal-exec: XDG terminal execution spec — allows apps and the desktop
  # to open a terminal without hardcoding a specific emulator. Closes #171.
  - desktop/xdg-terminal-exec.bst
  # xdg-terminals.list: pins the command-executing terminal to ghostty
  # (krytis#1005).
  - config/xdg-terminals-list.bst
  # desktop-file-utils: provides update-desktop-database, which builds the
  # mimeinfo.cache that GIO reads to answer "which app handles this MIME type
  # or URL scheme". Needed in two places, both of which were broken without it
  # (#945):
  #   1. At compose time — the fdsdk element's integration-command bakes
  #      /usr/share/applications/mimeinfo.cache, without which GIO sees zero
  #      registered apps for anything the image's own desktop files claim
  #      (zen-browser's http/https).
  #   2. At runtime — /usr/share/flatpak/triggers/desktop-database.trigger is
  #      `command -v update-desktop-database`-gated, so with the binary absent
  #      it silently no-ops and no Flatpak's MIME/scheme claims (Steam's
  #      steam:, …) ever reach GIO.
  # xdg-mime/xdg-open hide the breakage: xdg-utils' generic backend greps
  # desktop files directly, so it answers correctly while every GIO-based
  # caller (browsers, portals, gio open) fails.
  - freedesktop-sdk.bst:components/desktop-file-utils.bst

  # ── Monitor control ────────────────────────────────────────────────────
  # ddcutil: reads and writes monitor settings (brightness, contrast, colour
  # temperature) via DDC/CI over I2C. Includes i2c-tools for bus access.
  # Closes #177.
  - desktop/ddcutil.bst

  # ── Mobile broadband ───────────────────────────────────────────────────
  # lpac: eSIM profile management (download/enable/disable/delete) on WWAN
  # modules, alongside ModemManager. See docs/skills/esim.md. Refs #1083.
  - desktop/lpac.bst

  # ── Boot splash ────────────────────────────────────────────────────────
  # plymouth: graphical boot splash between firmware hand-off and greetd.
  # plymouth-quit.service depends on display-manager.service; greetd ships
  # Alias=display-manager.service so the quit ordering is automatic.
  # kargs (quiet splash) are baked via config/bootc.bst kargs.d. Closes #100.
  - freedesktop-sdk.bst:components/plymouth.bst
  # plymouth-theme: pins Theme=spinner + krytis watermark (no firmware logo).
  - config/plymouth-theme.bst

  # ── Input devices ──────────────────────────────────────────────────────
  # steam-devices: Valve gaming controllers (Steam Controller, Index, Deck,
  # DualShock 4/5, Xbox, etc.) — udev rules granting user access.
  - freedesktop-sdk.bst:components/steam-devices.bst
  # game-devices-udev: broader set — Sony, Microsoft, Nintendo, 8BitDo, Razer,
  # HTC (Vive), Logitech gamepads (F310/F710 only), Thrustmaster, VKB, and
  # others. Coexists with steam-devices (no rule overlap). Closes #186.
  - desktop/game-devices-udev.bst
  # solaar: Logitech HID++ library, CLI and the udev rule tagging Logitech
  # hidraw nodes `uaccess`. Needed by the noctalia MX Control plugin (#1220).
  - desktop/solaar.bst
  # noctalia-plugin-mx-control: the MX Control plugin itself, carried with
  # backend patches so PRO-series mice show up (#1220) and settings recover
  # after a receiver replug (#1292). Served by the `krytis` path source in
  # noctalia-skel; not enabled by default.
  - desktop/noctalia-plugin-mx-control.bst

  # ── System performance tuning ──────────────────────────────────────────
  # IO schedulers, audio PM, SATA link power, THP, amdgpu modprobe, ntsync,
  # amd-pstate EPP hint. Ported from CachyOS-Settings.
  - config/desktop-udev.bst
  # power-profiles-daemon: D-Bus API for balanced/performance/power-saver switching.
  # Works standalone (no GNOME required). Required by falcond (#221). Closes #218.
  - gnome-build-meta.bst:core-deps/power-profiles-daemon.bst
  # falcond: PikaOS gaming performance daemon — per-game profiles, SCX scheduler
  # selection (scx_lavd/bpfland), AMD 3D VCache management, DMEM GPU memory protection.
  # Supersedes gamemode as a single daemon; scx_loader is a hard runtime dependency,
  # not superseded (falcond is purely a D-Bus client of org.scx.Loader, no scheduler
  # code of its own). Requires PPD at runtime. Do NOT run alongside gamemode. Closes #221.
  - desktop/falcond.bst
  # scx_loader: D-Bus on-demand loader of sched-ext CPU schedulers.
  # Provides org.scx.Loader on the system bus; required by falcond (#221)
  # for per-game scheduler switching. Requires kernel sched-ext support
  # (present in linux-cachyos). Closes #228.
  - desktop/scx-loader.bst
  # scx_lavd/scx_bpfland/scx_cosmos: the sched-ext scheduler binaries
  # scx_loader actually loads over org.scx.Loader — the loader ships with
  # nothing to exec without them. No default_sched/default_mode is set here
  # or in any falcond profile: this closes the "loader has nothing to load"
  # gap without opting the system into a scheduler swap by default — that
  # remains a deliberate follow-up decision, not an oversight. Closes #590.
  - desktop/scx-scheds.bst
  # ananicy-cpp: always-on process-class nice/ionice/sched rules (browsers, compilers,
  # background daemons). Complementary to falcond (falcond only acts during an active
  # game session) — no daemon-level overlap. Ships the CachyOS community rule set.
  # Closes #222.
  - desktop/ananicy-cpp.bst

  # ── Apps ───────────────────────────────────────────────────────────────
  # All pre-built desktop apps are grouped in desktop-apps to keep this file
  # focused on session infrastructure. Add new apps to stacks/desktop-apps.bst.
  - stacks/desktop-apps.bst

  # ── Config ─────────────────────────────────────────────────────────────
  - config/umbriel-config.bst
  # Not optional garnish: without this seed, noctalia's Umbriel theme template
  # writes a tier-1 ~/.config/umbriel/config.toml that shadows
  # config/umbriel-config.bst entirely. See that element and krytis#982.
  - config/umbriel-skel.bst
  - config/noctalia-skel.bst
  - config/noctalia-assets.bst

  # ── Flatpak pre-install ─────────────────────────────────────────────────
  # Installs krytis's system Flatpak apps (Bazaar, Zed). Each app is
  # installed at most once per system: a per-app ledger in
  # /var/lib/flatpak/.krytis-preinstalled/ lets a newly added app reach
  # existing installs while an uninstalled one stays gone (#1319).
  # The bootc-installer flatpak (org.bootcinstaller.Installer) is never
  # added to the OCI image — it only lives in the live ISO overlay — so no
  # removal service is needed. Closes #66; resolves #175 installer concern.
  - config/flatpak-preinstall.bst

  # ── Bazaar config ───────────────────────────────────────────────────────
  # Curated page, blocklist, and the boot-time `flatpak override` that gives
  # Bazaar read-only access to /etc so it can read them. Bazaar itself is the
  # --system flatpak the pre-install service above installs, not an element.
  # Closes #245.
  - config/bazaar-config.bst

  # ── Background updates ──────────────────────────────────────────────────
  # Silently updates bootc, system Flatpak, firmware, and mise tools on a
  # daily timer. Placed here (not base-system) because it covers system
  # Flatpak, which only exists once the desktop stack is present. Closes #173.
  - config/starlit-update.bst
