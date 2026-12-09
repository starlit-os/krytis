---
name: krytis-live-config
description: "Live-only overrides for krytis's Umbriel/noctalia desktop session (hotkey overlay, first-run popups). Use when editing live/src/configure-live-krytis.sh to suppress a desktop-session UI element for liveuser without changing the installed system's config."
metadata:
  type: reference
---

# krytis live session config overrides

`live/src/configure-live-krytis.sh` layers live-only tweaks on top of the
baked-in krytis image (Umbriel + greetd + noctalia-greeter). The pattern for
suppressing a first-run/onboarding UI element: write to `liveuser`'s home
(`/home/liveuser/...`), never touch the shipped system config — installed
systems must keep default behavior.

### The live session autologins into Umbriel, not niri (#1566, 2026-11-10)

greetd's `[initial_session]` runs `start-umbriel`, the same launcher upstream's
`data/umbriel.desktop` names (`Exec=start-umbriel`), so the live session and the
installed greeter's default "Umbriel" entry start the same thing. niri was
removed from the image in #1567. The claims in the live
script's comments were re-checked for Umbriel rather than renamed, and two were
wrong even for niri:

- **"niri ships no polkit agent" was the wrong reason for the passwordless rule.**
  No compositor here ships one, but noctalia registers as the session's polkit
  agent. The rule is still needed because liveuser has no password
  (`passwd --delete`), so noctalia's prompt has nothing to accept.
- **"niri does not run XDG autostart" was false.** `niri.service` and
  `umbriel-session.target` both wanted `xdg-desktop-autostart.target`. The installer
  entry is a launcher entry by choice, so it opens when the user asks.

### Live-only desktop tweaks go in liveuser's config, not /etc

**Historical lesson from niri's hotkey-overlay popup (2026-07-02; niri removed in
#1567).** The live script once shadowed niri's first-login cheat-sheet for
`liveuser` until #278 turned it off image-wide. What survives: a live-only override
belongs in `liveuser`'s XDG config (for Umbriel, tier 1 `~/.config/umbriel/`),
because editing the `/etc` tier in the live script would have to be reverted for the
installed system. And compose with the shipped config rather than hand-rolling a
separate minimal one that can drift from it. Umbriel's own cheat-sheet is off
image-wide (`show_cheatsheet = false` in `files/umbriel/config.toml`).

### noctalia welcome/onboarding popup (2026-07-02)

**What:** noctalia-shell shows a first-run welcome popup unless
`~/.local/state/noctalia/.setup-complete` already exists for the user.

**Why:** confirmed via upstream noctalia state-file convention (not
guessable from the krytis repo alone — see
[krytis#236](https://github.com/starlit-os/krytis/issues/236#issuecomment-4862419237)).

**Fix:** pre-seed the marker for `liveuser`, mirroring how
`gnome-initial-setup-done` is pre-seeded for GNOME-based live images upstream —
`projectbluefin/dakota-iso`'s own `live/src/configure-live.sh` and
`dakota/src/configure-live.sh`. Both are upstream-only paths: neither exists in
this tree, whose equivalent is `live/src/configure-live-krytis.sh`.

```bash
mkdir -p /home/liveuser/.local/state/noctalia
touch /home/liveuser/.local/state/noctalia/.setup-complete
chown -R liveuser:liveuser /home/liveuser/.local
```

### "Unlock Keyring" dialog in the live session (2026-09-22)

**What:** the live ISO pops an *Unlock Keyring* dialog at the desktop. Found on a
metal test, reproduced in QEMU ([krytis#911](https://github.com/starlit-os/krytis/issues/911)).

**Why:** greetd's `initial_session` is an autologin, so no password is ever
collected and `session optional pam_oo7.so auto_start`
(`elements/config/greetd-config.bst`) has nothing to stash. `oo7-daemon` finds a
secret from none of its three sources and logs:

```
INFO oo7_daemon::service: No default collection found, creating 'Login' keyring
INFO oo7_daemon::service: Created default 'Login' collection (locked)
```

noctalia is both a secret-service **client** (it opens sessions `s0`/`s1` about
25 s into the session) and the owner of `org.gnome.keyring.SystemPrompter`, so
its own access to the locked collection raises its own prompt. #585 does not
mask this: that bug makes locked *items* read back as absent, while a
collection **unlock** request still prompts.

**Fix:** hand oo7 the secret as a systemd credential, live-squashfs only.
`oo7-daemon.service` already carries `ImportCredential=oo7.keyring-encryption-password`
upstream, and `read_secret_from_credentials_directory()` (oo7's own
`server/src/main.rs`, not this tree) reads
`$CREDENTIALS_DIRECTORY/oo7.keyring-encryption-password` whenever the
login-helper socket yields nothing — so a drop-in is enough:

```bash
install -d /etc/systemd/user/oo7-daemon.service.d
cat > /etc/systemd/user/oo7-daemon.service.d/20-live-keyring-unlock.conf <<'EOF'
[Service]
SetCredential=oo7.keyring-encryption-password:live
EOF
```

The daemon then logs `Created default 'Login' collection (unlocked)` and
`Locked` reads `b false`. A constant passphrase is correct here: the live
keyring lives in tmpfs for one boot, holds nothing the user typed, and dies at
poweroff. The drop-in is written by `live/src/configure-live-krytis.sh`, so it
cannot reach an installed system — installed systems keep the PAM unlock path.

**Debugging handle** (live VM, over the DEBUG ISO's ssh):

```bash
busctl --user get-property org.freedesktop.secrets \
  /org/freedesktop/secrets/collection/login org.freedesktop.Secret.Collection Locked
busctl --user list | grep -i prompt   # noctalia owns org.gnome.keyring.SystemPrompter
journalctl --user -u oo7-daemon
```

### Sealed (UKI) payloads must be embedded byte-identically (2026-08-01)

**What:** krytis's `mise run build-iso --sealed` embeds `ghcr.io/starlit-os/krytis:sealed`,
whose UKI has a `composefs=<sha512>` digest baked into its frozen kernel cmdline at seal
time. `bootc install` recomputes that digest over the image it installs and aborts with
"The UKI has the wrong composefs= parameter" on any mismatch.

**Why it bites here:** `live/iso-tools/payload-prep.sh` mutates every payload it embeds —
`00-defaults.toml`, a vfs `/etc/containers/storage.conf`, and two `buildah commit --squash`
round trips whose only observable effect can be a `/tmp` + `/var/tmp` mtime bump. All
three invalidate the digest. Harmless for unsealed payloads (no digest to invalidate),
which is why it went unnoticed until krytis became the first sealed payload.

**Fix:** `PAYLOAD_SEALED=1` makes `scripts/iso-sd-boot.sh` skip payload prep entirely, and
`live/iso-tools/payload-prep.sh` honours the same flag, so the embedded payload keeps the
image's config and uncompressed layers unchanged (since #1479 the layers are gzipped into
an OCI layout, which leaves the config digest and diff_ids alone). `PAYLOAD_REF` moves
`media-input.json`'s image/targetImgref and recipe.json's imgref/targetImgref/image
together — moving only one breaks either the install (fisherman refuses a recipe `image`
that is not the receipt's) or the first `bootc upgrade` (targetImgref points at
the unsigned image, which the enrolled firmware then refuses).

**Aside, unrelated to sealing:** on the *unsealed* path that `/etc/containers/storage.conf`
injection goes into the payload, so every system installed from an unsealed ISO carries it
and has its podman pinned to the vfs driver. Inherited from upstream dakota-iso and
probably not intended; not changed during the port, which deliberately left unsealed
behaviour byte-identical. It outlived its reason in #1479: the live session no longer
reads a vfs store at all, so the injection now only affects the installed system.

### The sealed ISO boots through shim (#1822, 2026-12-05)

A sealed ISO boots with Secure Boot on and factory keys: shim → Krytis-signed
systemd-boot → a signed live UKI. The unsealed ISO keeps its plain systemd-boot
layout byte for byte. The user-facing steps are in
`docs/secure-boot-enrollment.md` § Booting the live ISO with Secure Boot on.

**The layout,** identical in `EFI/efi.img` (El Torito) and on the ISO9660 root
(`live/src/build-iso.sh --live-uki/--shim-dir/--payload-config`):

| Path | What |
|---|---|
| `EFI/BOOT/BOOTX64.EFI` | Fedora's shim, `/usr/lib/krytis/secure-boot/shimx64.efi` from the payload |
| `EFI/BOOT/mmx64.efi` | MokManager, from the payload |
| `EFI/BOOT/grubx64.efi` | the payload's Krytis-signed `systemd-bootx64.efi` (the live root's copy is Debian's, unsigned) |
| `EFI/Linux/krytis-live.efi` | the signed live UKI: kernel, live initramfs, the frozen live cmdline (`live/src/live-cmdline.sh`), and a signed `.krytis` identity section |
| `Enroll Krytis Secure Boot key.cer` | `krytis-db.cer`, what MokManager's "Enroll key from disk" picks |

`loader/loader.conf` says `default krytis-live.efi`; there's no BLS entry and no
loose kernel on the ESP. Firmware reads only the FAT image, so "Enroll key from
disk" lists one volume, `ESP`; the ISO-root copy serves tools that copy files to
FAT.

**Where the UKI comes from (decision D1).** It is signed once, at publish:
`publish.yml` runs `mise run seal-live-uki --attach` after cosign signs the
sealed digest and before `:sealed` moves, and attaches the UKI as an OCI referrer
(`application/vnd.starlit.krytis.live-uki.v1`). `build-iso --sealed` finds it
through the payload's `RepoDigests` (`scripts/iso-secure-boot-files.sh`), so ISO
assembly needs no key. A local `seal-uki` image has no referrer: use
`mise run build-iso --sealed --seal-live-uki` (signs one here, keys from
`pull-keys`), or `--payload-image` with a published digest. There's no fallback to
an unsigned live boot.

**What's checked.** `iso-secure-boot-files.sh` sbverifies `grubx64.efi` and the
UKI inside the payload image before the squashfs step. `build-iso.sh` refuses a
UKI whose `.krytis` section doesn't name the embedded payload's config digest and
the live root's kernel and module tree (`scripts/live-uki-id.py`; the live root
is built from unsigned `:latest`, whose module tree matches `:sealed`'s apart from
`initramfs.img`). `verify-iso-payload` checks both EFI locations on the finished
ISO. The boot legs are `mise run live-shim-boot-test`
(`docs/skills/secure-boot.md` § Booting the sealed ISO with Secure Boot on).

**Ventoy has no Secure Boot path.** It boots `boot/grub/loopback.cfg`, which loads
`images/pxeboot/vmlinuz` and `initrd.img` directly; those stay on the ISO root
for it, unsigned, and are only usable with Secure Boot off.

**x86_64 only.** The multi-arch mode refuses `--live-uki`; aarch64 keeps plain
systemd-boot with Secure Boot off.

### DEBUG ISOs need an sshd drop-in — krytis is pubkey-only (2026-08-01)

**What:** `mise run build-iso --debug` produced an ISO whose live session
refused every password login, so `mise run iso-install-test` timed out
waiting for SSH and looked like a boot failure. The guest was fine the whole
time:

```
$ ssh -o PreferredAuthentications=none liveuser@127.0.0.1 -p 2224
Remote protocol version 2.0, remote software version OpenSSH_10.3
Authentications that can continue: publickey
Permission denied (publickey).
```

**Why:** the krytis image ships `/etc/ssh/sshd_config.d/10-krytis-auth.conf`
with both `PasswordAuthentication no` and `KbdInteractiveAuthentication no` —
deliberately pubkey-only, with sk-* keys as the second factor. The DEBUG block's
`echo "liveuser:live" | chpasswd` sets a password that sshd will never accept, and
`iso-install-test`'s readiness probe is a real ssh login, not a port check.
This is krytis-specific: dakota/bluefin/stable/lts ship no such drop-in, which is
why debug ISOs for those variants always worked.

**Fix:** the hardened config names its own escape hatch — override it with a
lower-numbered drop-in. `Include /etc/ssh/sshd_config.d/*.conf` sits at the top of
`sshd_config` and sshd takes the *first* value obtained for a keyword, so `05-`
wins over `10-`. `configure-live-krytis.sh`'s DEBUG block now writes:

```
/etc/ssh/sshd_config.d/05-live-debug.conf
  PasswordAuthentication yes
  KbdInteractiveAuthentication yes
```

Both keywords are required: krytis sets `UsePAM yes`, so with
`KbdInteractiveAuthentication no` the PAM-driven prompt stays disabled even after
`PasswordAuthentication yes`.

The file goes into the live squashfs, never into the payload image, so it cannot
reach an installed system — and `DEBUG=0` production ISOs never get it at all.
Verify with `mise run iso-container-build --debug` then
`podman run --rm --entrypoint="" localhost/krytis-installer:latest cat
/etc/ssh/sshd_config.d/05-live-debug.conf` (and confirm it is absent at
`debug=0`).

### ISO build pipeline now native in krytis (2026-09-14)

**What:** the whole ISO build lives in this repo. It used to require a sibling
`kitten-lily/dakota-iso` checkout and shell out to `just` via `DAKOTA_ISO_DIR`; the build
moved in-tree in #838, the test path in #839, and #840 removed the last references — no
task resolves `DAKOTA_ISO_DIR` any more, and `just` is not even a `[tools]` entry in
`mise.toml`.

**Structure:**

```
live/
  Containerfile              # 3-stage build (ref → Debian initramfs-builder → final)
  iso-tools/
    Containerfile            # Fedora-based: xorriso, mtools, buildah, skopeo, isomd5sum
    payload-prep.sh          # injects bootc install defaults; passes sealed payloads through
  src/
    configure-live-krytis.sh # live-env setup: liveuser, greetd autologin, polkit, installer
    install-flatpaks.sh      # bootc-installer flatpak + Flathub reconcile
    flatpaks                 # Flathub app IDs to pre-install
    build-iso.sh             # xorriso/mtools ESP assembly; --oci-layout grafts the payload at /OCI
    krytis/
      images/
        krytis-logo.png      # tour image for the installer UI
    etc/bootc-installer/
      recipe.json            # shared template; configure-live-krytis.sh overwrites with krytis branding
krytis/
  payload_ref                # ghcr.io/starlit-os/krytis:latest
  live_title                 # Krytis Live
  live_label                 # KRYTIS_LIVE
  tag                        # latest
  registry                   # starlit-os
scripts/
  iso-sd-boot.sh             # OCI layout + media-input.json + squashfs + ISO assembly driver
  iso-oci-layout.py          # reads and digest-checks the ISO's /OCI layout (verify-iso-payload)
mise/tasks/
  iso-container-build        # builds localhost/krytis-installer from live/Containerfile
  build-iso                  # end-to-end: iso-tools → live container → squashfs → ISO
  verify-iso-payload         # asserts the finished ISO embeds the expected image and the receipt/recipe bind to it
```

**The live installer container is the caller's job:** `scripts/iso-sd-boot.sh` does not
build `localhost/krytis-installer` — it must already exist before the script is invoked.
`build-iso` builds it with an inline `podman build` (after building the `iso-tools`
image) and only then calls `iso-sd-boot.sh`; `iso-container-build` builds the same
container independently for iteration.

**payload-prep.sh is in-tree** at `live/iso-tools/payload-prep.sh`. The gate is the
`ISO_TOOLS_IMAGE` env var, not a buildah probe: when it is set `iso-sd-boot.sh`
bind-mounts the script into that container (`-v …/payload-prep.sh:/payload-prep.sh:ro`,
`STORAGE_DRIVER=vfs`) so the whole `buildah from → copy → commit` sequence survives in
one `podman run`; unset, it runs on the host, which then needs buildah + skopeo +
python3 itself. `build-iso` always sets it (defaulting to `localhost/iso-tools:latest`,
which it builds first), so the host path only happens when `iso-sd-boot.sh` is
driven by hand. Sealed payloads (`PAYLOAD_SEALED=1`) skip it entirely — see
`docs/skills/secure-boot.md` § A sealed ISO payload must be embedded
byte-identically.

### ISO test path now native in krytis (2026-09-14)

**What:** `mise run iso-install-test` and `mise run luks-install-test` previously
delegated to `just sealed-test-qemu krytis` in a sibling `kitten-lily/dakota-iso`
checkout. That delegation is removed (issue #839). The full test path is now native
mise tasks in this repo.

**9-item BOM ported** (8 survive; `scripts/fisherman-install.sh` was deleted once
tuna-os/fisherman#219 landed — see the installer-source note below):

| File | Purpose |
|---|---|
| `scripts/e2e-lib.sh` | Shared QEMU E2E library (ssh auth, monitor, teardown, port check) |
| `scripts/show-screenshot.sh` | Display PPM screendump inline (Kitty/iTerm2) |
| `scripts/iso-install-fisherman.sh` | Drives fisherman over SSH: builds recipe.json, uploads, patches BLS |
| `mise/tasks/iso-boot-live` | Phase 1: boot live ISO with plain OVMF, wait for SSH |
| `mise/tasks/iso-boot-installed` | Phase 3: boot installed disk (optionally under secboot enforcement) |
| `mise/tasks/iso-verify-boot` | Phase 4: grep serial log; `--expect-fail` inverts verdict |
| `mise/tasks/iso-e2e-test` | Orchestrator: phases 0-4 (or 0-2 with `--install-only`) |
| `mise/tasks/iso-install-test` | Top-level gate: calls `iso-e2e-test --install-only`, then `boot-test` |

**Composefs-only simplification:** upstream dakota-iso's `plain-install-qemu.sh` had two
branches, composefs (then a VFS store) and ostree/bootcDirect. Krytis is always composefs, so only the
composefs branch was ported into `scripts/iso-install-fisherman.sh`, which therefore takes
just `<target> <ssh_port> <monitor_live_socket>` — no `<fisher_repo>` argument, because
there is no go binary to build. #1247 finished the job on the build side: the
`live/src/krytis/composefs` and `krytis/live_target` files and every branch they selected
are gone, and composefs plus the systemd-boot bootloader are constants.

**INSTALL_ONLY=1 pattern for sealed systems:** sealed UKIs have frozen cmdlines, so
`console=ttyS0` cannot be injected — `iso-verify-boot`'s serial grep can never match.
Instead, `iso-e2e-test --install-only` is called (phases 0-2 only) and `boot-test`
provides the verdict via SMBIOS credentials, which work on sealed systems because
systemd reads them from firmware tables, not kernel args.

**argc-fallback pattern:** tasks called by other tasks (not via `mise run`) need both
`#USAGE` annotations (for `mise run`) and a `while case "$1"` argv parser (for direct
invocation). Every new task in this BOM implements both. See `docs/skills/mise.md`
§ Propagating flags through tasks that call other tasks.

**Disk handover between phases 2 and 3:** `iso-install-fisherman.sh` asks the live VM
to power down at the end of install, but an early exit can leave it still holding the
disk. `iso-e2e-test` calls `e2e_qemu_stop` explicitly between phases 2 and 3 so the
disk is always released before the installed VM tries to open it.

**Scratch paths:** the QEMU phases use `/tmp/krytis-qemu-live.sock`,
`/tmp/krytis-qemu-live-serial.log`, `/tmp/krytis-qemu-installed.sock`,
`/tmp/krytis-qemu-installed-serial.log`, `/var/tmp/krytis-qemu-live-vars.fd`,
`/var/tmp/krytis-qemu-installed-vars.fd`, `/var/tmp/krytis-install.img` (the install
target) and `/var/tmp/krytis-scratch.img` (the live VM's `/var/tmp`). The old
delegation's `/tmp/dakota-sealed-qemu-*` and `/var/tmp/dakota-sealed-install.img` names
are gone — a VM left behind by one of those is invisible to `iso-e2e-test`'s phase-0
teardown, which only knows the krytis sockets.

### The payload ref must not name a registry (2026-09-14)

**What:** `mise run build-iso` tags the local build into the published ref
(`podman tag localhost/krytis:latest ghcr.io/starlit-os/krytis:latest`) because
`scripts/iso-sd-boot.sh` exports the offline payload with `podman save
"${PAYLOAD_REF}"`, and `recipe.json` must carry the published name as
`targetImgref`. When `live/Containerfile` also built its stages `FROM
ghcr.io/${REGISTRY}/${TARGET}:${TAG}`, `podman build` **pulled that ref from the
registry** — 3.4 GiB, on a ref that was already in local storage, under the
default `--pull=missing`. The completed pull re-points the tag at the published
digest, so the live environment and the embedded offline payload both silently
become the registry's image instead of the one the checkout just built. Nothing
in the output says so; the ISO simply installs the wrong image.

**Why:** podman ≥ 5.7 (reproduced on 6.1.0 / buildah 1.42) re-resolves a
registry-named base image in a **multistage** build against the registry even
when it exists locally and the policy is `missing` —
[containers/podman#27197](https://github.com/containers/podman/issues/27197),
[containers/podman#27779](https://github.com/containers/podman/issues/27779),
[containers/podman#28038](https://github.com/containers/podman/issues/28038). Single-stage builds
with the same ref resolve locally, which is why this never showed up in
`mise run lint`.

**Fix:** `live/Containerfile` takes `ARG SOURCE_IMAGE` (default
`ghcr.io/${REGISTRY}/${TARGET}:${TAG}`) and every krytis-based stage builds
`FROM ${SOURCE_IMAGE}`. `build-iso` passes `SOURCE_IMAGE=${LOCAL_IMAGE}`
(`localhost/krytis:latest`, or `:sealed` / the `:iso-payload` alias);
`iso-container-build` defaults to `localhost/krytis:<tag>` when it exists and
accepts `--source-image`. A `localhost/` ref has no registry to consult, so the
bug cannot fire and the `ghcr.io/...` tag survives untouched for `podman save`.
`PAYLOAD_REF` still carries the published name — build source and payload
identity are now separate knobs.

**Reproducing it:** any multistage Containerfile whose base is a locally tagged
registry ref shows it; `--pull=never` also avoids it but then blocks the
legitimate `debian:bookworm` fetch in stage 2b.

```console
$ podman build --pull=missing live/     # base already local
[1/4] STEP 1/1: FROM ghcr.io/starlit-os/krytis:latest AS ref
Trying to pull ghcr.io/starlit-os/krytis:latest...
```

### krytis's own dracut must not build the live initramfs (2026-09-14)

**What:** `live/Containerfile` stage 2a builds the initramfs *natively* when the
source image can do it, and falls back to the Debian cross-build stage (2b)
otherwise. Its condition was `command -v dracut || command -v dnf ||
command -v rpm`. krytis ships `/usr/sbin/dracut` from freedesktop-sdk, and on
`localhost/krytis:sealed` that dracut's `--list-modules` *does* report
`dmsquash-live` — so a sealed ISO took the native path, produced a 221 MiB
initramfs, and the live ISO hung with the serial console silent after
`Run /init as init process` until `iso-boot-live` timed out. No dracut error, no
panic: just nothing. The unsigned image escaped only by accident — its dracut
cannot list `dmsquash-live`, so the condition fell through to stage 2b.

**Why:** freedesktop-sdk's dracut has no working `dracut-live`/udev/`cdrom_id`
chain for a live CD. Stage 2b (Debian `dracut` + `dracut-live`, cross-built
against krytis's kernel modules) is the path every ISO that has ever booted was
built with.

**Fix:** gate stage 2a on an RPM package manager (`dnf`/`rpm`) — the Fedora /
bluefin case it exists for — not on `dracut` being on `PATH`. A freedesktop
image always takes stage 2b now.

**Related:** `build-iso --sealed` must build the live ENVIRONMENT from the
unsigned `localhost/krytis:latest`, not from `localhost/krytis:sealed`. Sealing
concerns the payload: the live squashfs itself isn't sealed (#371), and a sealed
rootfs carries a UKI plus a frozen cmdline describing an *installed* system. A
sealed ISO's Secure Boot path is the signed live UKI that boots that squashfs
(§ The sealed ISO boots through shim).
Before `SOURCE_IMAGE` existed this held by accident: the Containerfile's
`TAG=latest` ref made podman pull the published `:latest` for the live stages
while the payload came from the local `:sealed`. `build-iso` now sets
`LIVE_SOURCE_IMAGE` explicitly, falling back to the payload image only when
there is no local `:latest` (the `--payload-image` release-validation case).

**Symptom → cause table for a live ISO that never reaches SSH:**

| Serial console shows | Cause |
|---|---|
| Nothing after `Run /init as init process` | Native-dracut initramfs (stage 2a took the wrong branch) |
| dracut messages, then `dracut-initqueue timeout` | Squashfs/label mismatch — check `LiveOS/squashfs.img` and `krytis/live_label` |
| `Permission denied (publickey)` in the harness | ISO built without `--debug` |

### Live media want `dracut --omit shutdown` (2026-09-24, upstream dakota-iso `8ff32cc0`; fixed #1806)

**What:** the dracut `shutdown` module is the return to the initramfs at poweroff/reboot.
systemd-shutdown pivots into `/run/initramfs` and runs its `/shutdown` script whenever that
script exists. Upstream added `--omit "shutdown"` to its Debian cross-build because, on a
read-only live root, the return hangs instead of powering off. Its comment says the flag
"applies to every ISO, not only test builds". It is a production-media fix that a CI gate
happened to surface, not a CI workaround. krytis's stage 2b (`initramfs-builder` in
`live/Containerfile`) now passes the same flag (#1806). Stage 2a, the native path for RPM-based
images that krytis never takes, does not.

**Before #1806 the module was half-installed.** Every `build-iso` logged
`dracut-install: ERROR: installing 'poweroff'` (also `reboot`, `halt`) and `dracut[E]: FAILED`,
and carried on. On 2026-12-08, `lsinitrd` of a stage 2b initramfs (Debian dracut 106-6) still
listed `shutdown` among the dracut modules. It had `/shutdown`, `umount`, `losetup`, `stat`,
`sleep`, `timeout` and the hook directories, but no `poweroff`, `reboot` or `halt`. The stage
gets Debian's `systemd` through `dracut-core` → `udev`, but not `systemd-sysv`, the package
that ships those three as symlinks to `systemctl`. `99shutdown/module-setup.sh` installs them
with one `inst_multiple`. A missing name fails that call, but the rest of the install continues.
`/shutdown` ends in `$ACTION -f -n` and then `emergency_shell`. With `poweroff` missing and
`rd.shell` on the live command line (`live/src/live-cmdline.sh`), the return to the initramfs
would have ended at an emergency shell.

**Whether that path ran depends on the host side.** systemd-shutdown re-enters the initramfs
only if `/run/initramfs/shutdown` exists. On the live root that file could come only from
freedesktop-sdk dracut's `dracut-shutdown.service` (enabled in `sysinit.target.wants`). Its
`ExecStop=dracut-initramfs-restore` runs because Debian's `dmsquash-live-root.sh` calls
`need_shutdown`. Restore probes, in order:
`/{efi,boot,boot/efi}/<machine-id>/<kver>/initrd`, `/lib/modules/<kver>/initrd`,
`/boot/initramfs-<kver>.img`, `/boot/initr*<kver>*`, `/boot/initramfs-linux.img`,
`/boot/initrd.img` and `/initrd.img`. The live root's initramfs is at
`/usr/lib/modules/<kver>/initramfs.img`, and in the image inspected on 2026-12-08, `/boot` and
`/efi` were empty. On that ISO restore finds nothing and exits 1, and
`dracut-shutdown-onfailure.service` removes any `/run/initramfs/shutdown`. The #1806
before/after check confirmed it (2026-12-09, two debug ISOs from one base image): on both,
`/boot` and `/efi` were empty, restore exited 1, no `/run/initramfs/shutdown` appeared, and a
guest `systemctl reboot` and `systemctl poweroff` both finished cleanly (`reboot: Power down`
after 16 s and 19 s). So the half-installed module never ran on that ISO. The fix removes the
build error and the latent hang, not an observed one. On a boot where something mounted at
`/boot` or `/efi` holds a matching archive, restore unpacks *that* archive instead, and its own
`/shutdown` decides power-off. `--omit shutdown` in stage 2b does nothing for an archive that
didn't come from stage 2b.

**How to check a live session** (no root needed; liveuser's polkit rule allows the stop):
`systemctl stop dracut-shutdown.service` runs the same restore that shutdown would. Then
`systemctl show -p ExecStop dracut-shutdown.service` shows its exit status, and
`ls -a /run/initramfs` shows whether a `shutdown` script appeared. Stopping the unit uses up
this boot's restore: it doesn't run again at shutdown. So judge power-off on a fresh boot
where the unit is left alone, as the #1806 check did (inspect on boot 1, `systemctl reboot`,
then `systemctl poweroff` on boot 2 and read `dracut-shutdown.service` in the serial log).

**krytis's E2E gate can't see a shutdown hang.** It powers the live VM down through the QEMU
monitor and then quits it: `scripts/iso-install-fisherman.sh`, `system_powerdown`, `sleep 5`,
`quit`. The `quit` kills QEMU whether or not the guest finished shutting down. To see a hang,
let the guest power itself off and wait for QEMU to exit on its own.

**Not the same thing as the stage 2a comment** about fc44 images. That comment is about
*native* dracut failing at **build** time because its shutdown module can't find the
poweroff/reboot/halt symlinks in a container. It's a build-time symptom, on a path krytis never
takes. It is plausibly why the omit wasn't added to the cross-build sooner: the word
"shutdown" was already in the file, attached to a different problem.

**Goes away with `live/`.** The seed-and-migrate ISO (#1939, `mise run build-live-iso`) boots
the image's own initramfs plus `live.cpio` and never runs Debian dracut. #1947 deletes this
stage.

### `iso9660` vs `isofs`, `--filesystems` vs `--add-drivers` (2026-09-24, upstream dakota-iso `8ff32cc0`)

**What:** two things that read as interchangeable and are not.

- `--filesystems "iso9660 squashfs"` is dracut's **filesystem set** — it controls which
  mount helpers and filesystem modules get installed into the initramfs.
- `isofs` is a **driver name**. On kernels that build ISO 9660 support as `isofs` rather
  than `iso9660`, asking for `iso9660` alone installs nothing at all.

After roughly ten CI iterations on "dropped to the dracut shell" / "could not mount the live
image", upstream converged on `--filesystems "iso9660 squashfs" --add-drivers "squashfs
overlay loop iso9660 isofs sr_mod cdrom" --force-drivers "isofs"` on **both** the native and
the cross-build path, plus `instmods loop iso9660 isofs squashfs overlay` in its dracut
module. `--force-drivers` — not `--add-drivers` — is what loads `isofs` during initramfs
startup rather than leaving it to late module discovery.

**krytis exposure:** `live/Containerfile:109` passes `--add-drivers "squashfs overlay loop
iso9660 sr_mod cdrom"`: `iso9660` but no `isofs`, no `--force-drivers`, and no
`--filesystems` on either stage 2a (70-72) or stage 2b (107-110).

**This records a fragile line; it is not an instruction to change it blind.** krytis ISOs
boot, so its kernel currently exposes the module under the name dracut is being asked for
and discovery is fast enough. The exposure is a kernel-config change renaming it — krytis
ships a prebuilt CachyOS kernel (`elements/core/linux-cachyos.bst`), whose config is not
krytis's to freeze. The failure would present as exactly the mute drop to the dracut shell
in the symptom table above, with the `--add-drivers` line still reading as correct. If that
ever appears, check the module name in the reference image's
`/usr/lib/modules/<kver>/modules.builtin` and `modules.dep` before touching anything else.

### The installer flatpak carries fisherman — pull it from tuna-os (2026-09-19)

**What:** `live/src/install-flatpaks.sh` downloads `org.bootcinstaller.Installer.flatpak`
from GitHub Releases, and `configure-live-krytis.sh` then symlinks the `fisherman` binary
out of the installed app dir to `/usr/local/libexec/fisherman-real`, which Krytis's wrapper
runs (§ The GUI installer never runs /usr/local/bin/fisherman). That one asset is therefore
both the GUI installer **and** the install backend: the bundle's age decides which
fisherman bugs the ISO ships.

**Why it mattered:** the script pulled from `projectbluefin/bootc-installer` with
`tuna-os/tuna-installer` as a fallback. Development moved back to the tuna-os org and
**both of those repos are archived** — newest bundles 2026-08-01 and 2026-05-08. So when
`tuna-os/fisherman#219` fixed the unbootable encrypted-sealed install on 2026-09-19, an
ISO built the same day still carried the bug, with nothing in the build log to say so.

**Fix:** `INSTALLER_REPO="tuna-os/bootc-installer"`, and **no fallback** — both former
fallbacks are archived, and quietly installing a months-old bundle is worse than a hard
curl failure. That repo cuts a release per merge (`v2026.09.19-cee9ba29`), so
`releases/latest/download/` moved daily. Since #1454 the script no longer follows it (next
section).

**How to check what a bundle actually contains** — the flatpak is an ostree bundle, so
the binary is two commands away:

```bash
ostree init --repo=repo --mode=archive-z2
flatpak build-import-bundle repo org.bootcinstaller.Installer.flatpak
ostree --repo=repo checkout -U app/org.bootcinstaller.Installer/x86_64/master co
strings -a co/files/bin/fisherman | grep -c 'type=%s, name="root"'   # 1 = has #219
```

**Related:** `scripts/fisherman-install.sh` is gone with the same change. It wrapped
fisherman to finish a hostname write that used to fail on composefs sysroots; upstream's
`post.WriteHostname` now resolves the deploy `etc` from the BLS entry's `composefs=<hash>`
and writes `state/deploy/<hash>/etc/hostname` directly — confirmed in the install log.
Its only other action patched Universal Blue's `rechunker-group-fix.service`, which
krytis has never shipped, and which had been printing "deployment etc/ not found" on
every run instead of patching anything.

### The installer bundle is pinned by tag and SHA-256 (#1454, 2026-11-20)

**What:** `live/src/installer-bundle.lock` names one tuna-os/bootc-installer release
(`tag=`) and the SHA-256 of **both** bundles (stable and Devel). `install-flatpaks.sh`
downloads `releases/download/<tag>/<file>` for the channel it builds and fails the ISO build
when the bytes don't match, or when the lock lacks the tag or that bundle's hash. Ported
from projectbluefin/dakota-iso `c1c4c6f`.

**Why:** the bundle runs as root on every machine that boots the ISO, and it *is* the install
backend (fisherman). Following `releases/latest/` meant an upstream release could change
installs with no krytis commit at all. #1479 is the precedent: bootc-installer
`v2026.10.31-23e47c51` made the media receipt mandatory overnight, and every ISO built after
it failed to install.

**How to re-pin:** `mise run installer-bundle-update [<tag>]` (default: what `releases/latest`
redirects to). It refuses moving names (`latest`, `latest-dev`, …) and rewrites the lock with
both hashes. The `track-installer-bundle` job in `track-bst-sources.yml` runs it on the
tracking schedule and opens an `auto/track-installer-bundle` PR with the tracking cooldown (§ Tracking cooldown: ready at 12h, auto-merge at 24h in `bst.md`). That
PR needs an ISO install test before merge, because the bump changes fisherman, so the job opts
out of tracking auto-merge (`TRACKING_AUTOMERGE: "false"`).

**Holding a pin.** A `hold=<reason>` line in the lock makes the no-argument run (the
tracking job) exit without touching anything. An explicit tag still re-pins, and its
rewrite drops the hold. `install-flatpaks.sh` reads only `tag=` and the bundle keys, so the
line is inert at build time. First used for #1717: every release from
`v2026.11.06-4e299562` breaks sealed installs, so the lock holds at `v2026.11.02-48dd84a4`
until #1718 is fixed upstream.

**Which fisherman a bundle carries.** bootc-installer vendors fisherman as a git submodule
(`fisherman`, branch `prod`), and the release tag's suffix is the installer commit. So
`gh api "repos/tuna-os/bootc-installer/contents/fisherman?ref=<commit>" -q .sha` gives the
exact fisherman commit, and `git merge-base --is-ancestor` against a fisherman fix or
regression shows which releases have it. Confirm on the shipped bytes with the
extract-and-`strings` recipe above. That's how #1717 was bisected without an ISO build per
candidate: one sealed `iso-install-test --secure` confirmed the result at the end.

**Gotchas:**

- **The Devel channel uses the same tag.** `INSTALLER_CHANNEL=dev` installs the Devel bundle
  *from the pinned release*, not from the rolling `latest-dev` pre-release. Upstream attaches
  both bundles to every release.
- **`live/Containerfile` `COPY`s the lock** before the `RUN --mount=type=bind,source=src` that
  runs `install-flatpaks.sh`. A bind mount's content isn't part of the layer cache key, so
  without the `COPY` a re-pin could reuse the old cached layer.

### fisherman requires a media-input.json receipt and a read-only OCI layout on live media (#1479, 2026-11-02)

**What:** every krytis ISO stopped installing. fisherman exited before touching the disk:

```
fatal: required local source is absent or unreadable; refusing installation: live media requires /etc/bootc-installer/media-input.json
```

**Why:** as of 2026-11-02, tuna-os/fisherman
[`eecb1106`](https://github.com/tuna-os/fisherman/commit/eecb1106)
([tuna-os/fisherman#393](https://github.com/tuna-os/fisherman/pull/393), merged
2026-10-31, first shipped in bootc-installer release `v2026.10.31-23e47c51`) makes
`/etc/bootc-installer/media-input.json` mandatory whenever the host carries the
`/etc/bootc-installer/live-iso-mode` marker, which `configure-live-krytis.sh` writes. krytis
had no receipt: its payload was a VFS containers-storage in the squashfs, found through a
`containers-storage:` `local_imgref`. Nothing in krytis changed. `live/src/install-flatpaks.sh`
downloads bootc-installer from `releases/latest/download/` unpinned (§ The installer
flatpak carries fisherman), and that bundle carries fisherman, so the next ISO build picked
up the new contract with no announcement and no krytis commit to bisect to.

**The contract** (tuna-os/fisherman README § Embedded live media,
`cmd/fisherman/host_recipe.go` `resolveMediaInput`,
`internal/install/bound_media_linux.go` `PreflightBoundOCIMediaInput`, as of 2026-11-02):

- The receipt is MediaInput v1: `schemaVersion` 1, `kind`, `image`,
  `platformManifestDigest`, `indexDigest`, `configDigest`, `ociLayoutPath`,
  `targetImgref`, `platform`, `catalogVersion`, `qualificationID`. `platform` must be
  `linux/amd64`.
- The layout directory and every blob must sit on a **read-only filesystem** (`statfs`
  `ST_RDONLY`), with no symlinks, and every blob's digest and size are checked. The live
  root is an overlay with a writable upper layer, so a layout inside the squashfs fails
  this check. krytis grafts the layout onto the ISO 9660 tree at `/OCI`
  (`live/src/build-iso.sh --oci-layout`); dmsquash-live mounts the ISO read-only at
  `/run/initramfs/live`, so `ociLayoutPath` is `/run/initramfs/live/OCI`. tuna-os/tacklebox
  does the same (`internal/purefs/offlinemedia.go`).
- The recipe is bound to the receipt. Its `image` must be empty, the receipt's `image`, or
  exactly `oci:<ociLayoutPath>`; its `targetImgref`, if set, must equal the receipt's.
  fisherman then runs bootc with `--source-imgref oci:<ociLayoutPath>` and
  `--target-imgref <receipt targetImgref>`. With a receipt it does no offline-store
  discovery at all, so `local_imgref`, `containers-storage:` refs and a live
  `storage.conf` have nothing to do.

**What krytis does now:**

- `scripts/iso-sd-boot.sh` converts the payload's oci-archive with `skopeo copy
  --dest-compress --dest-compress-format gzip oci-archive:… oci:<layout>:<ref>` and writes
  `media-input.json` into the squashfs root with `kind` `krytis-live`, `image` =
  `targetImgref` = `PAYLOAD_REF`, and the manifest and config digests read from the layout.
- `configure-live-krytis.sh` writes `recipe.json` with `imgref` = `targetImgref` = `image`
  = `PAYLOAD_REF` (bare, no `containers-storage:` prefix) and no `local_imgref`; the
  template `live/src/etc/bootc-installer/recipe.json` dropped the key too. The VFS
  `storage.conf` block is gone; the `live-iso-mode` marker stays.
- gzip because `podman save` emits uncompressed layers. Recompressing changes the layer
  digests but not the config digest (the image ID) or the diff_ids, so a sealed UKI's
  composefs digest still matches. Measured 2026-11-02 with
  `mise run iso-install-test --secure` on an ISO built around
  `26.08.202611011748-sealed`:
  - fisherman logged `Offline: using embedded media image /run/initramfs/live/OCI`;
  - bootc ran with `--source-imgref oci:/run/initramfs/live/OCI --target-imgref
    ghcr.io/starlit-os/krytis:sealed`;
  - the installed disk passed `boot-test --secure` under enforcement.

  The cost is ISO size, about 1.8 GB more, because the opaque layer no longer
  deduplicates against the live root (`mise.md` § The offline payload is an OCI layout
  on the ISO, bound by `media-input.json` (#1479)).
- `scripts/iso-install-fisherman.sh` (the E2E install) reads the live session's
  `media-input.json` `image`, fails if it differs from `PAYLOAD_REF`, and puts that bare ref
  in its recipe. The old `podman image exists` check and its silent `docker://` network
  fallback are gone: with the marker present there is no network path to fall back to.
- `mise run verify-iso-payload` (run by every `build-iso`) reads `media-input.json` and
  `recipe.json` from the squashfs and the `/OCI` layout from the ISO
  (`scripts/iso-oci-layout.py`, which checks every blob's digest and size). It asserts:
  sealed builds, layout config digest == `podman inspect .Id`; always, receipt
  `schemaVersion`/`platform`/`ociLayoutPath` and both digests match the layout, receipt
  `targetImgref` == `image`, recipe `image`/`imgref`/`targetImgref` == receipt `image`, and
  no `local_imgref`. `--names-only` skips only the ID check.

**Lesson:** an unpinned `latest` download is a dependency on upstream's contract, not just
its code. When an ISO install fails with a fisherman refusal and nothing in krytis
changed, compare the bootc-installer release the build fetched against the last good one
first.

### The GUI installer never runs /usr/local/bin/fisherman (#1822, 2026-12-04)

**What:** bootc-installer in its Flatpak copies `BOOTC_FISHERMAN_PATH` (default: its own
`/app/bin/fisherman`) to `$XDG_CACHE_HOME/bootc-installer/fisherman` on the host, checks
the host sees the same bytes, and runs `pkexec <that copy> -` with the recipe **on stdin**
(tuna-os/fisherman#276, so no file ever holds the disk passphrase or the user password).
`probe --json` and `validate --json` run from the same copy, unprivileged. Only a
non-Flatpak caller, and our SSH harness (`scripts/iso-install-fisherman.sh`, recipe as a
file path), reach `/usr/local/bin/fisherman`. Read from the bundle's
`bootc_installer/utils/fisherman_runner.py`.

**Consequence:** anything that must run around a GUI install can't be a wrapper at
`/usr/local/bin/fisherman` alone, and can't look for a `.json` argument. Part 3 of #1822
(the shim chain and MOK at install time) ships `krytis-fisherman` at
`/etc/bootc-installer/krytis-fisherman`, links `/usr/local/bin/fisherman` to it, and
`krytis-installer.desktop` passes
`--env=BOOTC_FISHERMAN_PATH=/run/host/etc/bootc-installer/krytis-fisherman`. The sandbox
sees host `/etc` at `/run/host/etc` (the bundle has `filesystems=host`, plus the `/etc:ro`
override), the same way the recipe already reaches it. The wrapper reads a stdin recipe
into memory only, takes `disk` from it, pipes it to `/usr/local/libexec/fisherman-real`
unchanged, and passes anything without a recipe (`probe`, `validate`) straight through.
`mise run fisherman-wrapper-test` covers both callers.

**A test through SSH alone would have passed with the GUI path broken:** the harness
calls `/usr/local/bin/fisherman` with a file, which is the one path the GUI never takes.
`mise run iso-e2e-test` doesn't help: it drives the same SSH harness, not the GUI. Run
`FISHERMAN_VIA_INSTALLER=1 mise run iso-install-test …` instead. It makes
`scripts/iso-install-fisherman.sh` run `scripts/iso-install-via-installer.py` inside the
installer Flatpak, which calls the bundle's own `fisherman_runner.stage_on_host()` and
`build_argv()` with the recipe on stdin. Only the clicking is skipped. It then saves a
QEMU `screendump` of the live session as `/var/tmp/krytis-install-screen.ppm`.

What that run showed (2026-12-04):

- The sandbox lists `/run/host/etc/bootc-installer/` (`krytis-fisherman`, `recipe.json`)
  through `filesystems=host`. `flatpak run` also prints `Not sharing "/etc" with sandbox:
  Path "/etc" is reserved by Flatpak`: that's the bundle's `/etc:ro` override being
  ignored, and it doesn't affect `/run/host/etc`.
- The sandbox's `/tmp` is its own. A file the harness copies to the VM's `/tmp` isn't
  there inside `flatpak run`, so the driver goes in the live user's home.
- `flatpak run` over SSH needs `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS` pointing
  at the autologin session's `/run/user/<uid>`, or `flatpak-spawn --host` has no session
  bus.
- The live session shows krytis-fisherman's `notify-send --urgency=critical` as a
  persistent card, so the MOK password is on screen after a GUI install.

### The installer's TPM2 default is turned off by hiding the TPM from its probe (2026-10-15)

**What:** bootc-installer defaults its TPM2 switch **on** wherever fisherman's probe calls
a TPM 2.0 usable (`bootc_installer/defaults/encryption.py`: `tpm2_switch.set_active(has_tpm2)`),
which makes the recipe `tpm2-luks-passphrase` ([krytis#1276](https://github.com/starlit-os/krytis/issues/1276)).
krytis keeps TPM-bound unlock off until #368, and the installer has **no recipe or
environment option** to change the default. The only override, `BOOTC_INSTALLER_FAKE_TPM`,
forces the TPM *on*.

**Fix:** `configure-live-krytis.sh` writes a live-only udev rule,
`90-krytis-live-hide-tpm.rules`, that hides the TPM from the probe. The probe runs as
`liveuser` through `flatpak-spawn --host` (`fisherman_runner.probe_argv`) and decides from
two paths, both read without root (fisherman `internal/probe/tpm.go`):

| Probe step | Rule | Result |
|---|---|---|
| `os.ReadFile(/sys/class/tpm/tpm0/tpm_version_major)` | `chmod 0400` the attribute on `add` | `EACCES`, falls through |
| `os.Stat(/dev/tpmrm0)` | `rm -f /dev/%k` on `tpmrm` `add` | absent, falls through |
| `os.Stat(/sys/class/tpm/tpm0)` | untouched | `present: true, usable: false` |

That is the answer a TPM 1.2 machine gets: the GUI hides the row and the switch stays
off. The kernel still has the TPM; only the live user's view changes. The installed
system is untouched.

**Rejected alternatives:**
- **`initcall_blacklist=` on the live kernel cmdline.** `tpm`, `tpm_tis_core`, `tpm_tis` and
  `tpm_crb` are all built in, and CRB's init function (`crb_acpi_driver_init`) isn't even
  in kallsyms, so it can't be named reliably. Skipping core `tpm_init` would leave the
  drivers registering against a class that doesn't exist, on the boot path.
- **Rewriting the recipe in a fisherman wrapper.** The GUI would then promise TPM unlock
  that never happens.

**Check:** `mise run tpm-install-test --probe-only` boots the ISO with swtpm and fails
unless the kernel sees the TPM and the probe reports it unusable.

**Remove when:** #368 designs TPM-bound unlock, or bootc-installer gains a recipe option
for the default.

### A reinstall over an encrypted disk kept the old LUKS headers (2026-10-16)

**What:** an unencrypted ISO install onto a disk that held an encrypted krytis install
wrote the whole OS, then died at fisherman's remount after retagging: `mount: unknown
filesystem type 'crypto_LUKS'` ([krytis#1294](https://github.com/starlit-os/krytis/issues/1294)).
`/dev/vda2` held a working btrfs *and* both untouched LUKS2 headers (`0x0`, `0x4000`), and
`blkid -p` reported only `crypto_LUKS`, without calling the result ambivalent. fisherman's first
mount names `-t btrfs` and works. The remount passes no type, so it goes by blkid.

**Cause:** btrfs-progs, not fisherman. Since v6.16.1 (kdave/btrfs-progs `d50769a4`)
`btrfs_prepare_device()` zeroes the first and last 2 MiB with a **buffered** `pwrite` and
*then* issues `BLKDISCARD`. The kernel's discard ioctl truncates the block device's page
cache over the range (`truncate_bdev_range()`) without writing it back, so the zeroes
never reach the disk. QEMU virtio-blk advertises discard, and its default
`discard=ignore` drops the request, so the old bytes stay. `btrfs_wipe_existing_sb()`
would not have caught it: it looks up `SBMAGIC` without ever running a probe. fisherman
runs no `wipefs`, and `sfdisk --wipe=always` only clears whole-disk signatures, not
signatures inside a partition.

**Two traps when reproducing it:**
- **A file image or loop device can't reproduce it.** `mkfs.btrfs` on a regular file issues
  no `BLKDISCARD`, so the zeroes survive and the result looks clean. A loop device turns the
  discard into a hole punch, so it reads back as zeroes too [INFERENCE, not tested]. It has
  to be a block device that accepts the discard and ignores it. The live VM's `/dev/vda`
  works. So does
  `qemu-nbd -c /dev/nbd0 -f raw --cache=none --discard=ignore disk.img` on the host (root,
  `modprobe nbd`). That needs no VM, so it is the quick way to test an unpatched and a
  patched `mkfs.btrfs` built from an upstream checkout. The nbd device advertises discard,
  so mkfs prints "Performing full device TRIM", and the bug reproduces the same way: LUKS
  magic at `0x0`, `blkid -p` says `crypto_LUKS`. It was used on 2026-11-02 to verify the
  upstream PR against btrfs-progs `devel`, building in a privileged Fedora container
  because the host has no autotools.
- **The issue's first guess was a LUKS2 secondary header out of mkfs's reach.** That was
  wrong: both headers sit far inside the 2 MiB mkfs means to zero. Read the disk back
  (`dd … iflag=direct`, `wipefs -n`) before reasoning about offsets.

**Fix:** a krytis carry, `elements/overrides/btrfs-progs.bst` plus
`patches/btrfs-progs/flush-zeroing-before-discard.patch`, which adds an `fsync()` between
the zeroing and the discard. The image's `mkfs.btrfs` is the one every install uses. The
GUI starts fisherman with `flatpak-spawn --host pkexec` (bootc-installer's
`fisherman_runner.py`), and the installer flatpak bundles no mkfs. `mise run mkfs-reformat-test`
boots the live ISO and runs `luksFormat` followed by fisherman's own `mkfs.btrfs -f -L root`
on the VM disk. It fails while the LUKS signature survives. Upstream tracking: #1302,
reported as kdave/btrfs-progs#1198. The carried patch went up as kdave/btrfs-progs#1199,
which the maintainer closed unmerged on 2026-11-02 in favour of their own fix,
kdave/btrfs-progs#1200, merged into `devel` on 2026-11-16, after v7.3: not in a release as of
2026-12-07, so the v7.3 override still carries the patch (#1944). On hardware, whether the
bug shows depends on what the drive returns after TRIM [INFERENCE, not tested].

**Remove when:** the junction's btrfs-progs no longer loses the zeroing to the discard.
`mise run btrfs-progs-check` fails once the patch stops applying, and kdave/btrfs-progs#1200
rewrites the lines the patch touches. Judge the upstream code by what it does, not by
whether it matches our patch. kdave/btrfs-progs#1200 doesn't flush before the discard, as
the carry does. It moves the discard ahead of the zeroing, zeroes with `BLKZEROOUT`, and
falls back to buffered writes plus `fsync()`. This entry's first exit condition, "persists
the zeroing before the discard", described the carry's mechanism. Read literally, that
condition would have kept the carry after upstream fixed the bug. **State a carry's exit
condition as the effect upstream must have (the zeroes reach the disk), not as our fix's
shape.** Verify it with `mise run mkfs-reformat-test` before you drop the carry.

### The post-install BLS patch needs a `sync` before its ESP unmount (2026-11-15, upstream dakota-iso `8c9dbe75`)

`scripts/iso-install-fisherman.sh` mounts the installed ESP after fisherman, runs `sed` on
the BLS entries, and unmounts only in its EXIT trap, with no `sync` anywhere. Upstream lost
exactly such an edit: its files booted empty. fisherman unmounts its own mounts lazily
(`umount -Rl`), so a second mount of the same partition shares the superblock that's still
alive, and that mount's `umount` doesn't force writeback. Upstream's case was the installed
root, which krytis no longer reopens. Krytis's ESP edit is the same shape, with nothing
after it to flush: the harness ends with `system_powerdown`, `sleep 5`, `quit`, and `quit`
doesn't wait for the guest (see § Live media want `dracut --omit shutdown`). No failure
has been seen; the symptom would be an installed boot with no serial console. Rule: any
write the live session makes to the installed disk ends with `sync` before the unmount.
#1622 added that `sync` at the end of the remote BLS-patch script.

### Keep empty `/run` and `/tmp` in the live squashfs (2026-11-15, upstream dakota-iso `130cceda`)

Debian dracut's shell init (`99base/init.sh`) moves `/run` across switch-root only when the
new root has a `/run` directory. Otherwise it parks it at `/dev/.initramfs`, and
`/run/initramfs/live` disappears, along with the payload fisherman reads from
`/run/initramfs/live/OCI`. Upstream hit this on both variants on 2026-11-07 and changed its
`mksquashfs` excludes from `-e run -e tmp` to `-e "run/*" -e "tmp/*"`, keeping the empty
directories.

**Krytis had the old excludes but wasn't hit, because its live initrd runs systemd, not
that shell init** (#1623, checked 2026-11-15 on a fresh `mise run build-iso --debug`).
`unsquashfs -lls` on that ISO showed no `/run` or `/tmp` at the top of the live root. Yet
in the booted live session, `findmnt /run/initramfs/live` showed `/dev/sr0` there, with
`OCI` inside. The boot journal shows why: `dracut-pre-pivot.service` and
`initrd-switch-root.service`, so the initrd is systemd's, and systemd's switch-root
creates `/run` in the new root itself. The overlay's upper layer (`/run/overlayfs/run`)
had a `run` directory stamped during the initrd phase. `live/Containerfile`'s
`initramfs-builder` stage installs Debian `dracut` and never asks for `systemd`, so this
is incidental: if that package set stopped pulling systemd in, krytis would fall to the
shell init and lose the payload path with no other symptom.

So #1623 ported the fix anyway. `scripts/iso-sd-boot.sh` creates `run` and `tmp` in the
squashfs root and excludes only their contents. `mise/tasks/verify-iso-payload`, which
every `build-iso` runs, now fails when the ISO's squashfs lacks either directory; it
rejected the pre-fix ISO with `the ISO's squashfs has no /run directory`.

### A readiness wait should keep its last error and report the time it really took (2026-11-15, upstream dakota-iso `b1903fd6`)

`mise/tasks/iso-boot-live` runs `$SSH_PROBE true 2>/dev/null` in its wait loops, so a
failed wait says only "SSH not ready". The reason (refused, reset, auth rejected, timeout)
is gone. The message's "after 90 s" also counts only the `sleep 3` per try. With
`ConnectTimeout=5` on each probe, the real worst case is about 240 s. Upstream keeps the
last attempt's stderr and prints the measured elapsed time. Since #1622, `iso-boot-live`
writes every probe's stderr to a temp file (registered with `e2e_cleanup_add`), and both
failure paths go through `ssh_wait_failed`. That prints the measured elapsed seconds, the
last probe's error and the serial log.

