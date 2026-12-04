#!/usr/bin/bash
# Live-environment setup for the Krytis ISO installer image.
#
# Runs inside the final Krytis container stage with:
#   --cap-add sys_admin --security-opt label=disable
#
# At this point the initramfs has already been replaced (by the Debian
# initramfs-builder stage) with a dmsquash-live capable one.  This script
# configures: live user, greetd autologin into Umbriel, and passwordless sudo.
#
# Krytis uses greetd + noctalia-greeter (not GDM).  The live session bypasses
# the greeter entirely via greetd's initial_session, logging liveuser directly
# into an Umbriel session (start-umbriel, #1566).

set -exo pipefail

# src/ is copied to /tmp/src/ by the Containerfile; this script lives there too.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── VERSION_ID ────────────────────────────────────────────────────────────────
# Ensure VERSION_ID is present — bootc tooling requires it.
if grep -q '^VERSION_ID=' /usr/lib/os-release 2>/dev/null; then
    sed -i 's/^VERSION_ID=.*/VERSION_ID=latest/' /usr/lib/os-release
else
    echo 'VERSION_ID=latest' >> /usr/lib/os-release
fi

# ── Live user ─────────────────────────────────────────────────────────────────
useradd --create-home --uid 1000 --user-group \
    --comment "Live User" liveuser || true
passwd --delete liveuser

# Debug builds only: enable SSH for remote testing.
if [[ "${DEBUG:-0}" == "1" ]]; then
    echo "liveuser:live" | chpasswd
    passwd --unlock root
    echo "root:root" | chpasswd

    # krytis ships /etc/ssh/sshd_config.d/10-krytis-auth.conf with
    # `PasswordAuthentication no` + `KbdInteractiveAuthentication no` — the image
    # is pubkey-only on purpose (sk-* keys as the second factor). Without an
    # override the chpasswd above is inert over SSH: sshd answers
    # "Authentications that can continue: publickey" and refuses the password,
    # which is exactly how a debug ISO looks like a boot failure to
    # `just plain-boot-qemu-live` — its readiness probe is a real ssh login.
    #
    # 10-krytis-auth.conf documents the sanctioned escape hatch: override it with
    # a lower-numbered drop-in. sshd_config's Include comes before any keyword and
    # first-obtained-value wins, so 05- beats 10-.
    #
    # Both keywords are required. Turning on PasswordAuthentication alone leaves
    # keyboard-interactive off, and krytis sets `UsePAM yes` — the prompt a client
    # would otherwise get comes through PAM's keyboard-interactive path.
    #
    # DEBUG-live only. This file is written into the live squashfs, never into the
    # payload image, so it cannot reach an installed system; DEBUG=0 production
    # ISOs stay pubkey-only.
    mkdir -p /etc/ssh/sshd_config.d
    cat > /etc/ssh/sshd_config.d/05-live-debug.conf <<'EOF'
# Debug live session only — overrides 10-krytis-auth.conf's pubkey-only policy
# so the E2E gate (and a human at a console) can log in as liveuser/live.
# Never present on DEBUG=0 ISOs and never part of the installed system.
PasswordAuthentication yes
KbdInteractiveAuthentication yes
EOF
    chmod 0644 /etc/ssh/sshd_config.d/05-live-debug.conf

    cat > /etc/systemd/system/show-ip.service <<'EOF'
[Unit]
Description=Show live session IP address on console
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c '\
    IP=$(ip -4 addr show scope global | grep -oP "(?<=inet )[\d.]+" | head -1); \
    echo " ssh liveuser@${IP:-<no-ip>}  (password: live)"; \
    wall "Live session ready: ssh liveuser@${IP:-<no-ip>}"'

[Install]
WantedBy=multi-user.target
EOF
    systemctl enable show-ip.service

    mkdir -p /etc/systemd/system/multi-user.target.wants
    ln -sf /usr/lib/systemd/system/sshd.service \
        /etc/systemd/system/multi-user.target.wants/sshd.service
fi

# ── Passwordless sudo ─────────────────────────────────────────────────────────
echo 'liveuser ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/liveuser
chmod 0440 /etc/sudoers.d/liveuser

# ── noctalia: skip first-run welcome popup ──────────────────────────────────────
# noctalia-shell gates its welcome/onboarding popup on the existence of
# ~/.local/state/noctalia/.setup-complete. Pre-seed it for liveuser so the
# live session boots straight to a clean desktop instead of the onboarding
# flow, mirroring how gnome-initial-setup-done is pre-seeded below for GNOME
# live images. Installed systems keep default first-run behaviour.
mkdir -p /home/liveuser/.local/state/noctalia
touch /home/liveuser/.local/state/noctalia/.setup-complete
chown -R liveuser:liveuser /home/liveuser/.local

# ── oo7: unlock the live session's login keyring ──────────────────────────────
# Without this the live session pops an "Unlock Keyring" dialog (#911).
#
# The chain: greetd's initial_session below is an autologin, so no password is
# ever collected and `session optional pam_oo7.so auto_start` (see
# elements/config/greetd-config.bst) has nothing to stash. oo7-daemon then finds
# no secret from any of its three sources and logs
#   "Created default 'Login' collection (locked)".
# noctalia is both a secret-service *client* (it opens a session ~25 s into the
# session) and the owner of org.gnome.keyring.SystemPrompter, so its own access
# to that locked collection raises its own unlock prompt. #585 does not save us
# here — that bug makes locked *items* read back as absent, while the collection
# unlock request still prompts.
#
# oo7-daemon.service ships `ImportCredential=oo7.keyring-encryption-password`
# upstream and reads $CREDENTIALS_DIRECTORY/oo7.keyring-encryption-password when
# the login helper socket yields nothing (server/src/main.rs
# read_secret_from_credentials_directory). Supplying it via SetCredential makes
# the daemon create the collection UNLOCKED, so nothing ever prompts.
#
# The passphrase is deliberately a constant: the live session's keyring exists
# only in tmpfs for the length of one boot, holds nothing the user typed, and is
# destroyed at poweroff. This drop-in is written into the live squashfs only —
# it cannot reach an installed system, which keeps the PAM unlock path.
install -d /etc/systemd/user/oo7-daemon.service.d
cat > /etc/systemd/user/oo7-daemon.service.d/20-live-keyring-unlock.conf <<'EOF'
# Live ISO only — see live/src/configure-live-krytis.sh (krytis#911).
# Autologin collects no password, so oo7 has no secret to unlock with and the
# login collection would stay locked, making noctalia's first secret access
# raise an unlock prompt.
[Service]
SetCredential=oo7.keyring-encryption-password:live
EOF

# ── Passwordless polkit for the live user ─────────────────────────────────────
# The bootc-installer flatpak needs polkit authorization to run `bootc install`.
# The compositor is not where a polkit agent would come from: Umbriel ships
# none. noctalia does (it registers as the session's agent,
# docs/skills/desktop.md § noctalia runs as a user service), but its prompt
# asks for liveuser's password and liveuser has none (`passwd --delete` above),
# so there is nothing to type. Before noctalia's agent, polkit fell back to the
# text agent (pkttyagent), which fails with no controlling terminal:
#   Error creating textual authentication agent: Error opening current
#   controlling terminal for the process ('/dev/tty'): No such device or address
# Grant liveuser every polkit action without authentication so no prompt is
# needed. Live-session only — installed systems never include this rule.
mkdir -p /etc/polkit-1/rules.d
cat > /etc/polkit-1/rules.d/49-live-nopasswd.rules <<'EOF'
// Live ISO: liveuser may perform any polkit action without authentication.
polkit.addRule(function(action, subject) {
    if (subject.user === "liveuser") {
        return polkit.Result.YES;
    }
});
EOF

# ── Keep the installer's TPM2 enrollment off (#1276) ──────────────────────────
# bootc-installer turns its TPM2 switch ON by default whenever fisherman's probe
# says a TPM 2.0 is usable, which makes the recipe tpm2-luks-passphrase. krytis
# keeps TPM-bound unlock off until #368 designs it, and the installer has no
# recipe option for that. The probe runs as liveuser and decides from two paths
# (fisherman internal/probe/tpm.go):
#   1. reads /sys/class/tpm/tpm0/tpm_version_major ("2" → usable)
#   2. else stats /dev/tpmrm0 (exists → usable)
# Make (1) root-only and remove the (2) node, and the probe reports
# present/not-usable, the same answer a TPM 1.2 machine gets: the installer
# hides the TPM row and the switch stays off.
# Live session only, like everything in this script: the installed system keeps
# its TPM untouched. tpm-install-test's live-probe check asserts this.
cat > /etc/udev/rules.d/90-krytis-live-hide-tpm.rules <<'EOF'
# Live ISO only (krytis#1276): hide the TPM from the installer's unprivileged
# probe so it doesn't default to tpm2-luks-passphrase. See configure-live-krytis.sh.
ACTION=="add", SUBSYSTEM=="tpm", RUN+="/usr/bin/chmod 0400 /sys%p/tpm_version_major"
ACTION=="add", SUBSYSTEM=="tpmrm", RUN+="/usr/bin/rm -f /dev/%k"
EOF

# ── Disable systemd-firstboot in the live session ─────────────────────────────
# The Krytis image enables systemd-firstboot.service (see
# elements/config/systemd-firstboot.bst). On the live ISO the overlay root has
# no /etc/machine-id, so ConditionFirstBoot fires and the service prompts
# interactively for locale/timezone/hostname/root password — unwanted noise in
# a live session that already has an autologin liveuser. Mask the service so the
# live boot goes straight to greetd; installed systems (post bootc install) keep
# firstboot from the baked-in preset.
ln -sf /dev/null /etc/systemd/system/systemd-firstboot.service

# ── greetd autologin ──────────────────────────────────────────────────────────
# Override /etc/greetd/config.toml (installed by greetd-config.bst) to add
# initial_session so greetd auto-logs liveuser into Umbriel without invoking
# noctalia-greeter.
#
# WLR_RENDERER=pixman / WLR_NO_HARDWARE_CURSORS=1 are not needed for the
# Umbriel session itself — those env vars are required by cage (the greeter
# compositor), not by Umbriel, which picks its own renderer (GLES2 via
# umbrielfx; desktop/wlroots.bst builds -Drenderers=gles2,vulkan for it).
#
# start-umbriel is installed by desktop/umbriel.bst at /usr/bin/start-umbriel;
# it is what upstream's data/umbriel.desktop runs (Exec=start-umbriel), so the
# autologin starts the same session the greeter's "Umbriel" entry does.
cat > /etc/greetd/config.toml <<'EOF'
[terminal]
vt = 1

[default_session]
command = "env WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1 noctalia-greeter-session"
user = "greeter"

[initial_session]
command = "start-umbriel"
user = "liveuser"
EOF

# ── bootc install defaults ────────────────────────────────────────────────────
# Set root mount label for bootc install to-disk from the live session.
mkdir -p /usr/lib/bootc/install
printf '[install]\nroot-mount-spec = "LABEL=root"\n' \
    > /usr/lib/bootc/install/00-defaults.toml

# ── tuna-installer (bootc-installer flatpak) configuration ────────────────────
# Krytis embeds the bootc-installer flatpak (org.bootcinstaller.Installer). It
# reads /etc/bootc-installer/{recipe,images}.json for branding + the offline
# image source, and shells out to fisherman via pkexec to run the install.
INSTALLER_APP_ID="org.bootcinstaller.Installer"
[[ "${INSTALLER_CHANNEL:-stable}" == "dev" ]] && INSTALLER_APP_ID="org.bootcinstaller.Installer.Devel"

# Krytis is a single composefs image (no nvidia split). The payload is embedded
# on the ISO as an OCI layout, and scripts/iso-sd-boot.sh writes
# /etc/bootc-installer/media-input.json naming it (#1479). fisherman binds the
# install to that receipt: recipe.json's `image` must equal the receipt's
# `image`, and its `targetImgref` the receipt's `targetImgref`. Both come from
# PAYLOAD_REF.
# PAYLOAD_REF (build-arg) overrides the default when the ISO embeds a non-default
# payload — e.g. krytis's `mise run build-iso --sealed`, which embeds
# ghcr.io/starlit-os/krytis:sealed. iso-sd-boot.sh gets the same ref, so the
# receipt and this recipe agree; verify-iso-payload checks that they do.
# targetImgref matters just as much as imgref: it is what `bootc upgrade` follows
# after install, so a sealed install pointing at :latest would replace its own
# signed boot chain on the first upgrade.
KRYTIS_IMGREF="${PAYLOAD_REF:-ghcr.io/starlit-os/krytis:latest}"

mkdir -p /etc/bootc-installer /usr/share/bootc-installer/images
# Krytis-specific tour image so recipe.json's tour slides resolve.
[[ -f "$SCRIPT_DIR/krytis/images/krytis-logo.png" ]] && \
    install -Dm644 "$SCRIPT_DIR/krytis/images/krytis-logo.png" \
        /usr/share/bootc-installer/images/krytis-logo.png

# images.json: single Krytis entry.
#
# flatpak_var_path is the target's writable /var ROOT, not a flatpak directory:
# fisherman appends lib/flatpak itself (tuna-os/fisherman
# fisherman/internal/post/post.go CopyFlatpaks, at b0348d98:
# filepath.Join(target, flatpakVarPath, "lib", "flatpak")). Do not "fix" it to
# state/os/default/var/lib/flatpak — dakota-iso shipped that shape (0a349a9)
# and its installed systems got no Flatpaks, with no error. An empty value
# would auto-detect composefs-native and land on the same path; the explicit
# value just pins it. See docs/skills/dakota-iso.md § `images.json`
# `flatpak_var_path` is the target's var **root**.
#
# filesystems is btrfs only. composefs needs fs-verity and XFS has none, so
# fisherman refuses composefs on XFS ("composefs-backend requires fs-verity,
# which XFS does not support") and an XFS pick failed at install time
# (dakota-iso 2d54023). See docs/skills/dakota-iso.md § The installer must not
# offer XFS for a composefs image.
cat > /etc/bootc-installer/images.json << IMGEOF
{
  "default_image": "${KRYTIS_IMGREF}",
  "fallback_flatpaks": [],
  "images": [
    {
      "name": "StarlitOS Krytis",
      "imgref": "${KRYTIS_IMGREF}",
      "desc": "StarlitOS Krytis",
      "bootloader": "systemd",
      "filesystem": "btrfs",
      "composefs": true,
      "needs_user_creation": true,
      "flatpak_var_path": "state/os/default/var",
      "filesystems": ["btrfs"]
    }
  ]
}
IMGEOF

# recipe.json: start from the shared template, override branding + image refs.
# No `local_imgref` and no `containers-storage:` source: on live media fisherman
# installs from the receipt's OCI layout and refuses an `image` that is neither
# the receipt's `image` nor `oci:<ociLayoutPath>` (tuna-os/fisherman
# cmd/fisherman/host_recipe.go resolveMediaInput). tuna-os/tacklebox writes its
# composefs recipes the same way (internal/purefs/offlinemedia.go).
python3 - << PYEOF
import json
with open("$SCRIPT_DIR/etc/bootc-installer/recipe.json") as f:
    recipe = json.load(f)
recipe["distro_name"] = "StarlitOS Krytis"
recipe["welcome_title"] = "Welcome to StarlitOS Krytis"
recipe["imgref"] = "${KRYTIS_IMGREF}"
recipe["targetImgref"] = "${KRYTIS_IMGREF}"
recipe["image"] = "${KRYTIS_IMGREF}"
recipe["bootloader"] = "systemd"
recipe["composeFsBackend"] = True
recipe["filesystem"] = "btrfs"
# Override the tour block — the shared template ships Bluefin/Dakota-branded
# copy. Image paths point to krytis-logo.png, installed from
# live/src/krytis/images/krytis-logo.png.
recipe["tour"] = {
    "welcome": {
        "image": "/run/host/usr/share/bootc-installer/images/krytis-logo.png",
        "title": "Welcome to StarlitOS Krytis",
        "description": "An experimental Wayland desktop built from source with BuildStream and bootc. Thanks for trying it out!"
    },
    "features": {
        "image": "/run/host/usr/share/bootc-installer/images/krytis-logo.png",
        "title": "What's the plan?",
        "description": "Explore the Umbriel desktop, test apps and workflows, and file issues. We iterate and improve."
    },
    "community": {
        "image": "/run/host/usr/share/bootc-installer/images/krytis-logo.png",
        "title": "Where are the docs?",
        "description": "Docs and source at github.com/starlit-os/krytis. Jump in and help shape it."
    },
    "developer": {
        "image": "/run/host/usr/share/bootc-installer/images/krytis-logo.png",
        "title": "Updates",
        "description": "Updates come as new OCI images. If something breaks, file an issue."
    },
    "completed": {
        "image": "/run/host/usr/share/bootc-installer/images/krytis-logo.png",
        "title": "Join the Rebellion",
        "description": "When this finishes, reboot into Krytis. Welcome to StarlitOS!"
    }
}
with open("/etc/bootc-installer/recipe.json", "w") as f:
    json.dump(recipe, f, indent=2)
    f.write("\n")
PYEOF

# Live-ISO mode for the installer. Since tuna-os/fisherman eecb1106 this marker
# also makes /etc/bootc-installer/media-input.json mandatory; iso-sd-boot.sh
# writes it (#1479).
touch /etc/bootc-installer/live-iso-mode

# fisherman backend, through krytis-fisherman (#1822, part 3): it runs the real
# fisherman with the caller's arguments, then installs the shim chain on the
# target and queues the Krytis MOK. The Flatpak does not export fisherman to the
# host, so the real one is linked from the app dir as fisherman-real.
#
# The GUI never runs /usr/local/bin/fisherman: in its Flatpak it stages a copy
# of BOOTC_FISHERMAN_PATH on the host and runs that through pkexec, recipe on
# stdin. krytis-installer.desktop below points BOOTC_FISHERMAN_PATH at the
# wrapper as the sandbox sees host /etc (/run/host/etc). /usr/local/bin/fisherman
# links to the same wrapper for root callers (scripts/iso-install-fisherman.sh).
INSTALLER_APP_DIR=$(find /var/lib/flatpak/app/${INSTALLER_APP_ID} -name fisherman -type f 2>/dev/null | head -1 | xargs dirname 2>/dev/null || true)
if [ -n "$INSTALLER_APP_DIR" ]; then
    # /usr/local is a symlink to ../../var/usrlocal on freedesktop-sdk images, so
    # `mkdir -p /usr/local/bin` errors on the symlinked path. Resolve to the
    # canonical dir first; /usr/local/bin/fisherman still reaches it at runtime.
    USR_LOCAL="$(readlink -f /usr/local)"
    mkdir -p "${USR_LOCAL}/bin" "${USR_LOCAL}/libexec"
    ln -sf "${INSTALLER_APP_DIR}/fisherman" "${USR_LOCAL}/libexec/fisherman-real"
    install -Dm755 "$SCRIPT_DIR/krytis/secure-boot/krytis-fisherman" /etc/bootc-installer/krytis-fisherman
    install -Dm644 "$SCRIPT_DIR/krytis/secure-boot/krytis-post-install-secure-boot.sh" \
        "${USR_LOCAL}/libexec/krytis-post-install-secure-boot.sh"
    install -Dm755 "$SCRIPT_DIR/krytis/secure-boot/krytis-install-secure-boot-retry" \
        "${USR_LOCAL}/bin/krytis-install-secure-boot-retry"
    ln -sf /etc/bootc-installer/krytis-fisherman "${USR_LOCAL}/bin/fisherman"
fi

# Installer polkit policy: allow_active=yes so an active session installs without
# a prompt. (The broad liveuser rule above already covers it; this is the
# upstream-expected policy file, also covering the exec.path annotation.)
mkdir -p /usr/share/polkit-1/actions
cat > /usr/share/polkit-1/actions/org.bootcinstaller.Installer.policy << 'POLICYEOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC
  "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
  "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <action id="org.tunaos.Installer.install">
    <description>Install an operating system to disk</description>
    <message>Authentication is required to install an operating system</message>
    <icon_name>drive-harddisk</icon_name>
    <defaults>
      <allow_any>no</allow_any>
      <allow_inactive>no</allow_inactive>
      <allow_active>yes</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/local/bin/fisherman</annotate>
    <annotate key="org.freedesktop.policykit.exec.allow_gui">true</annotate>
  </action>
</policyconfig>
POLICYEOF

# Launchable desktop entry, deliberately not an autostart one: the session does
# run XDG autostart (umbriel-session.target Wants=xdg-desktop-autostart.target),
# but the installer should open when the user asks, from the launcher. The
# recipe is passed via the Flatpak sandbox host path.
mkdir -p /usr/share/applications
cat > /usr/share/applications/krytis-installer.desktop << DTEOF
[Desktop Entry]
Name=Install StarlitOS Krytis
Comment=Install StarlitOS Krytis to your computer
Exec=flatpak run --env=BOOTC_CUSTOM_RECIPE=/run/host/etc/bootc-installer/recipe.json --env=BOOTC_FISHERMAN_PATH=/run/host/etc/bootc-installer/krytis-fisherman ${INSTALLER_APP_ID}
Icon=drive-harddisk
Terminal=false
Type=Application
Categories=System;
DTEOF

# ── Install-time scratch space ────────────────────────────────────────────────
# The offline install unpacks the multi-GB payload and skopeo writes large blobs
# to /var/tmp. The live overlay puts /var on a small RAM overlay, so expand
# /var/tmp and /run to a large share of RAM or the install hits ENOSPC.
cat > /usr/lib/systemd/system/var-tmp.mount << 'UNITEOF'
[Unit]
Description=Large tmpfs for /var/tmp in the live environment

[Mount]
What=tmpfs
Where=/var/tmp
Type=tmpfs
Options=size=80%,nr_inodes=1m

[Install]
WantedBy=local-fs.target
UNITEOF
systemctl enable var-tmp.mount || true

cat > /usr/lib/systemd/system/live-run-expand.service << 'UNITEOF'
[Unit]
Description=Expand /run tmpfs for large offline installs
DefaultDependencies=no
After=systemd-remount-fs.service
Before=basic.target

[Service]
Type=oneshot
ExecStart=/bin/mount -o remount,size=70% /run
RemainAfterExit=yes

[Install]
WantedBy=sysinit.target
UNITEOF
systemctl enable live-run-expand.service || true

# fisherman bind-mounts /var/fisherman-tmp to /var/tmp; pre-create it.
mkdir -p /var/fisherman-tmp

# Never suspend mid-install.
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target || true
