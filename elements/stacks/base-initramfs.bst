kind: stack

# Everything stacks/base-system.bst ships that core/initramfs.bst also stages
# before running dracut. An element listed here rebuilds the initramfs whenever
# it changes, so one that can't affect the initrd (a user tool, a prebuilt
# binary that updates weekly) belongs in base-system.bst instead (#2069).
#
# Moving an entry OUT of this list needs a before/after comparison of the built
# initramfs, file by file. dracut omits a dlopen'ed library without failing, and
# #466, #473 and #476 were each found only on real hardware.
#
# The name matters too. BuildStream breaks ordering ties by name, so this one
# keeps the stack ahead of stacks/bootc.bst, where base-system.bst was staged.
depends:
  # ── Runtime base ────────────────────────────────────────────────────
  - freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
  - freedesktop-sdk.bst:vm/base-filesystem.bst
  - freedesktop-sdk.bst:components/util-linux-full.bst
  - config/locale-data.bst

  # ── Init / service manager ──────────────────────────────────────────
  - freedesktop-sdk.bst:components/systemd.bst
  - freedesktop-sdk.bst:components/dbus.bst
  - freedesktop-sdk.bst:components/polkit.bst

  # ── User / auth ────────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/shadow.bst
  - freedesktop-sdk.bst:components/sudo.bst
  - freedesktop-sdk.bst:vm/config/sudo.bst
  - freedesktop-sdk.bst:vm/config/systemd-homed-firstboot.bst
  - config/systemd-firstboot.bst
  # Assigns a subuid/subgid range to every local login account at boot —
  # neither systemd-sysusers nor systemd-homed do this the way `useradd`
  # does, so rootless podman fails for a homed user without it. See
  # docs/skills/pam.md and docs/skills/ci-runner.md.
  - config/subuid-provision.bst

  # ── Networking ─────────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/iproute2.bst
  - freedesktop-sdk.bst:components/iputils.bst
  - freedesktop-sdk.bst:components/openssh.bst
  - freedesktop-sdk.bst:components/openssh-systemd.bst
  # Key-only SSH auth, as a drop-in. Requires core/openssh.bst's `Include`
  # (via the freedesktop-sdk.bst overrides: map) to be read at all — see #408.
  - config/ssh-auth-policy.bst
  - freedesktop-sdk.bst:components/wpa-supplicant.bst
  # Declared here because it used to arrive only through config/tailscale-setup.bst,
  # which the initramfs no longer stages (#2069).
  - freedesktop-sdk.bst:components/python3.bst

  # ── Network config ─────────────────────────────────────────────────
  - freedesktop-sdk.bst:vm/config/networkd.bst
  - freedesktop-sdk.bst:vm/config/resolved.bst
  # NetworkManager is krytis's network manager: noctalia's network panel
  # drives it over D-Bus (org.freedesktop.NetworkManager). Declared here
  # (#1890); until then it arrived only through Nautilus -> localsearch, so
  # dropping Nautilus would have dropped networking.
  - gnome-build-meta.bst:core-deps/NetworkManager.bst
  # No cellular modems (#2128): deletes ModemManager, the modem libraries and
  # NetworkManager's WWAN plugin that NetworkManager brings in.
  - config/modem-removal.bst
  # NetworkManager (see docs/skills/bst.md § NetworkManager Is Present and
  # Running) owns every physical interface
  # before systemd-networkd's own matching runs, leaving networkd's
  # aggregate online state permanently wrong. Masks systemd-networkd.service
  # and systemd-networkd-wait-online.service — see config/networkd-mask.bst
  # for the full rationale (breaks systemd-timesyncd and adds ~2min to every
  # boot via network-online.target otherwise).
  - config/networkd-mask.bst

  # ── Storage / filesystem ───────────────────────────────────────────
  - freedesktop-sdk.bst:components/lvm2.bst
  - freedesktop-sdk.bst:components/dracut.bst
  - freedesktop-sdk.bst:components/btrfs-progs.bst
  - freedesktop-sdk.bst:components/xfsprogs.bst
  - freedesktop-sdk.bst:components/erofs-utils.bst
  - freedesktop-sdk.bst:components/dosfstools.bst
  # composefs loop device filter: hides erofs loop mounts from UDisks/Nautilus.
  - core/composefs-loop-udisks-ignore.bst

  # ── Security / TPM / FIDO2 ─────────────────────────────────────────
  - freedesktop-sdk.bst:components/tpm2-tss.bst
  - freedesktop-sdk.bst:components/tpm2-tools.bst
  - freedesktop-sdk.bst:components/tpm2-pkcs11.bst
  - freedesktop-sdk.bst:components/libfido2.bst
  - freedesktop-sdk.bst:components/ccid.bst
  - freedesktop-sdk.bst:components/pcsc-lite.bst
  # pam_u2f.so module + PAM config wiring password-auth for sudo/login/screensaver.
  # Depends on #69 (core/pam-u2f.bst) — ensure that PR merges before this one.
  - config/u2f-config.bst
  # Drop-in letting pam_u2f see /dev/hidraw* and the per-user authfile from
  # inside polkit 127's sandboxed, socket-activated PAM helper — without it
  # FIDO2 can never succeed at a polkit prompt (#871, upstream polkit#633).
  - config/polkit-agent-sandbox.bst

  # ── Firmware ───────────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/fwupd.bst
  - freedesktop-sdk.bst:components/linux-firmware.bst
  - freedesktop-sdk.bst:components/sof-firmware.bst
  - freedesktop-sdk.bst:components/wireless-regdb-bin.bst

  # ── Audio (ALSA) ───────────────────────────────────────────────────
  # UCM profiles (/usr/share/alsa/ucm2). freedesktop-sdk ships none. Without them,
  # WirePlumber puts Intel SOF cards (sof-hda-dsp) on the stereo-fallback
  # profile, which opens only PCM 0 (headset jack). The internal DMIC PCM stays
  # unused and `Dmic0 Capture Switch` stays off: silent mic, lit mute LED (#1664).
  - gnome-build-meta.bst:gnomeos-deps/alsa-ucm-conf.bst
  # amixer / alsactl / alsaucm, plus alsactl's udev + systemd restore hooks,
  # so mixer state persists across reboots.
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/alsa-utils.bst

  # ── Hardware info ──────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/pciutils.bst
  - freedesktop-sdk.bst:components/usbutils.bst
  - freedesktop-sdk.bst:components/dmidecode.bst

  # ── Dev tooling ───────────────────────────────────────────
  - freedesktop-sdk.bst:components/git.bst
  # Drop-in making the ROOT volume try FIDO2. Must be here rather than in
  # base-system: core/initramfs.bst build-depends on this stack and names the file in
  # install_items+=, so dracut can only see it if this stack provides it.
  - config/fido2-root-unlock.bst
  # The initrd reads it from here (#1989).
  - config/initrd-keymap.bst
  # Deletes the plain-text LUKS passphrase the installer's TPM2 staging leaves on
  # the physical root (#1280). Skipped on machines without the file.
  - config/fisherman-cleanup.bst
  # ESP automount for LUKS roots, which systemd-gpt-auto-generator skips, so
  # systemd-boot-update.service can update the boot loader there too (#1328).
  - config/esp-automount.bst

  # ── Core utilities ─────────────────────────────────────────────────
  - core/uutils-coreutils.bst
  - freedesktop-sdk.bst:components/procps.bst
  - freedesktop-sdk.bst:components/tzdata.bst
  - freedesktop-sdk.bst:components/findutils.bst
  - freedesktop-sdk.bst:components/diffutils.bst
  - freedesktop-sdk.bst:components/sed.bst
  - freedesktop-sdk.bst:components/less.bst
  - freedesktop-sdk.bst:components/which.bst
  # Info-ZIP unzip dropped upstream in fdsdk 26.08 ("Drop info-zip's unzip") —
  # not renamed, genuinely removed (info-zip unzip 6.0/2009 carried 10
  # accumulated CVE patches in fdsdk's own tree; upstream declined to keep
  # maintaining it). Not re-vendored here for the same reason.
  #
  # /usr/bin/unzip still exists: it is libarchive's bsdunzip under that name
  # (components/libarchive.bst ships both), and it is NOT option-compatible.
  # Info-ZIP idioms like `unzip -uod <dir> <zip>` fail with "-n, -o and -u are
  # contradictory" (checked 2026-10-02 on 26.08.202609282027; dakota 787bf4d).
  # Nothing in krytis shells out to unzip. Revisit if a concrete Info-ZIP need
  # surfaces (issue #305).
  - freedesktop-sdk.bst:components/rsync.bst
  - freedesktop-sdk.bst:components/jq.bst
  - freedesktop-sdk.bst:components/wget2.bst
  # The image's only editor (#2236). config/greetd-config.bst sets EDITOR to it.
  - freedesktop-sdk.bst:components/nano.bst

  # ── Shell ──────────────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/bash-config.bst
  - freedesktop-sdk.bst:components/bash-completion.bst

  # ── Man pages ──────────────────────────────────────────────────────
  - freedesktop-sdk.bst:components/man-db.bst
  - freedesktop-sdk.bst:components/man-pages.bst

  # ── System config ──────────────────────────────────────────────────
  - freedesktop-sdk.bst:vm/config/journald.bst
  - freedesktop-sdk.bst:components/hosts.bst
  # logind-lid: pins HandleLidSwitch* so the lid policy (battery: lock then
  # suspend; AC: lock only, keep running; docked: ignore) is a declared
  # property of the image, not an inherited systemd default. Sits in
  # base-system, not desktop: lid policy applies at the greeter and on the
  # console too, where no session exists to lock. #558, #1774.
  - config/logind-lid.bst
  - config/lid-unplug-suspend.bst

  # ── Container / toolbox (from gnome-build-meta) ────────────────────
  # distrobox, toolbox and android-udev-rules moved out of gnome-build-meta's own
  # tree into its freedesktop-sdk-extra.bst junction (gnome-build-meta eaa10b21,
  # MR !5085); reached through that nested junction. zram-generator moved with
  # them and is deliberately not listed: krytis swaps through zswap and a
  # swapfile (config/swap.bst, #510).
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/distrobox.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/toolbox.bst
  - gnome-build-meta.bst:gnomeos-deps/ld-config.bst
  - gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/android-udev-rules.bst
  - gnome-build-meta.bst:gnomeos-deps/hidraw-udev.bst
  - gnome-build-meta.bst:gnomeos-deps/udev-hide-usr.bst
  # gnomeos/reload-sysext.bst (systemd unit auto-reloading sysext
  # extensions on boot) was removed from gnome-build-meta's tree at some
  # point between gnome-50 and master — no rename/replacement found;
  # krytis doesn't yet ship its own sysext extensions to reload (only
  # base-system.bst referenced this, wholesale from gnome-build-meta's own
  # boilerplate). Dropped rather than re-vendored. Revisit if krytis's own
  # sysext work (see feat/gamerslop-sysext) needs this reload trigger —
  # check whether systemd v261 (fdsdk 26.08) handles it natively first.

  # ── Memory / OOM protection ────────────────────────────────────────
  # swap: zswap (set by karg, not left to the kernel default) in front of a
  # half-RAM swapfile at /var/swap, replacing zram-generator (#510). zram with
  # zswap stacked in front of it filled up and OOM-killed on melog; see
  # docs/skills/swap-tuning.md.
  - config/swap.bst
  # oomd: enables systemd-oomd.service and arms a memory-pressure kill and a swap
  # kill on each user's app.slice, so a runaway app is killed before the kernel
  # OOM killer runs. Never the session (session.slice) (#219, #1216, #1752).
  - config/oomd.bst
