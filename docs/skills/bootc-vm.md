# bootc VM Boot Debugging

Load when the VM fails to boot, diagnosing initramfs failures, or working on
`elements/core/initramfs.bst`.

## Composefs boot chain

```
systemd-gpt-auto-generator   ← detects GPT type 4f68bce3-e8cd-4db1-96e7-fbcaf984b709
  └── generates sysroot.mount (mounts btrfs at /sysroot; no root= karg needed)
        └── bootc-root-setup.service
              └── /usr/lib/bootc/initramfs-setup setup-root
                    └── mounts EROFS composefs image over /sysroot
                          └── initrd-switch-root.service
                                └── systemctl switch-root /sysroot
```

`bootc-root-setup.service` has `ConditionKernelCommandLine=|composefs` and (since
bootc v1.17.0) `ConditionKernelCommandLine=|composefs.digest` — it only runs when a
`composefs=<hash>` or `composefs.digest=v1-…` karg is on the kernel command line (set by
`bootc install`, or baked into a sealed UKI, which since v1.17.0 carries both).
If this service is skipped or absent, `/sysroot` stays as raw btrfs (no `/usr/`),
and `initrd-switch-root.service` fails with "no init found".

## `/etc` changes DO reach existing deployments on `bootc upgrade` — don't assume otherwise

Shipping config to `/etc` (as `config/u2f-config.bst` does for `/etc/pam.d/system-auth`) looks like it might be fresh-install-only on this backend. It isn't. Verified against bootc **v1.16.6** source (`cf828dc1`), composefs-native path:

| question | answer |
|---|---|
| Merge base | The **booted image's own `/etc`**, read by mounting its EROFS/composefs image (`bootc_composefs/finalize.rs::composefs_backend_finalize` → `pristine_etc`). Not `/usr/etc`. Not `/usr/share/factory/etc`. |
| New deployment's `/etc` | Fresh `cp -a --remove-destination <erofs>/etc/.` into `/sysroot/state/deploy/<digest>/etc` (`bootc_composefs/state.rs::initialize_state`), then local modifications re-applied at finalize. |
| Unmodified image file, new image changes it | **Gets the new content.** It is byte-identical to the base, so it never lands in `diff.modified` and the freshly copied version survives. |
| Locally modified file | Frozen at the local version — `merge_leaf` deletes the new image's copy and writes the live one back. |

Two traps that make this easy to get wrong from the outside:

- **No `/usr/etc` on a booted krytis is the expected signature of the composefs-native backend, not evidence that `/etc` merging is off.** The `etc` → `usr/etc` remap (`ostree-ext/src/tar/write.rs::remap_etc_path`) is the *ostree-backed* path only; composefs-native reads `<image>/etc` directly and has its own Rust implementation in `crates/etc-merge`.
- **`/usr/share/factory/etc` is never read by bootc** — zero hits across `crates/lib/src`, `crates/etc-merge`, `crates/tmpfiles`, `crates/sysusers`. It is purely systemd's (`tmpfiles.d` `C`/`C+`, `systemd-firstboot`). So `image.bst` stripping `/usr/share/factory/etc/pam.d/*` cannot affect the merge, and an empty factory `pam.d/` proves nothing about upgrade reach. (Only `/var` has a factory remap, in the ostree tar importer.)

The reproducible build timestamp is also a red herring: `stat_eq_ignore_mtime` compares uid/gid/mode/xattrs only, and content is compared by SHA-256 / fs-verity digest. A pristine `/etc` file still stamped `2011-11-11 12:11:11` reads as unmodified, which is what you want.

Consequences worth designing around:

- **`bootc upgrade` hard-fails** — `anyhow::bail!("Merge conflicts found in etc")` in `bootc_composefs/update.rs` — if any path is unmergeable (a file↔directory type flip between live and new `/etc`). Never turn a shipped `/etc` file into a directory, or vice versa, without a migration.
- **uid/gid/mode/xattr changes count as modification**, not just content. A user who `chmod`s a shipped `/etc` file freezes it against all future image updates.
- **A file the admin deleted from `/etc` stays deleted** even if a new image ships it again (`diff.removed` is re-applied to the new tree).
- A user who hand-edited a file you are fixing keeps their version and will **not** receive the fix. That population needs to be told, not silently assumed covered.

The merge runs at *finalize* time (shutdown, or `bootc upgrade --apply`), not at stage time — a download-only staged deployment hasn't merged yet.

## A systemd unit that no preset rule matches is enabled: check `timers.target.wants` (#1794)

`systemctl preset-all` enables every unit that has an `[Install]` section and that no preset rule matches (systemd v262.2 `src/shared/install.c` falls back to enable). A wildcard such as `disable systemd-journal-remote.*` counts as a match, so check the globs too before concluding a unit is covered. That is how the image's own `/etc/systemd/system/timers.target.wants/` came to link `systemd-sysupdate-update.timer` and `systemd-sysupdate-reboot.timer` (symlinks dated 2011-11-11, the build epoch). krytis updates through bootc and ships no `sysupdate.d` transfers, so `systemd-sysupdate-reboot.service` exited 1 with `No transfer definitions found.` every time its timer fired, and left adora `degraded` (30 failures from 2026-09-07 to 2026-11-26). It surfaced only when #1713 checked `systemctl is-system-running` on hardware.

- **Fix an unwanted unit like this with a mask in `/etc`** (`config/sysupdate-timer-mask.bst`, `config/starlit-update.bst` for `bootc-fetch-apply-updates.timer` (#2127), like `config/networkd-mask.bst`). A `disable` preset applied at image build would also work on unmodified installs: it drops the wants symlink from the new image's `/etc`, the old symlink is pristine image content, and bootc carries that removal onto the install (§ `/etc` changes DO reach existing deployments on `bootc upgrade`). It misses any wants symlink a machine has changed or re-created locally, because the merge keeps that. The mask covers both cases: it reaches every install through the same merge, and a wants symlink that survives points at a masked unit and pulls in nothing. Masking also covers condition-skipped vendor units such as `bootc-fetch-apply-updates.timer` (`ConditionPathExists=/run/ostree-booted`): relying on an upstream condition leaves a latent hazard if upstream adapts it for composefs and starts running `bootc upgrade --apply`.
- **A junction bump can add one.** fdsdk 26.08.5's `components/libseat.bst` started building the seatd server and installing `seatd.service` (`WantedBy=multi-user.target`, no preset; fdsdk enables it only in its own `vm/config/seatd.bst`). preset-all enabled it, it failed on the missing `seat` group, and boot-test's `is-system-running` check reported `degraded`. `krytis-boot-probe.service` failed in the same run, most likely as a knock-on of the degraded state. `config/seatd-disable.bst` uses a `disable` preset, not a mask: the mask exists to defeat wants symlinks an install has re-created locally, and no install had ever had seatd. To catch the next one before booting, list the enabled units offline and diff the list between the old and new image: `podman run --rm <image> systemctl list-unit-files --state=enabled --no-legend` works inside the container (on 2026-12-01 it listed `seatd.service enabled` among 111 units).
- **Find candidates on a live machine** with `systemctl list-unit-files --state=enabled` and look for units with nothing to do. `systemctl --failed` shows only the ones that fail. `systemd-sysupdate-update.service` exits 0 on the same empty config, so it never shows up there.
- **`boot-test` can't see a failure that comes from a timer.** The reboot timer fires at a calendar time, long after the VM has shut down. So `mise/tasks/boot-test` checks that `systemd-sysupdate-{update,reboot}.timer` (#1794) and `bootc-fetch-apply-updates.timer` (#2127) are `masked` instead of waiting for them to fail.

## `/etc` and `/var` need the `rw` karg

*Fixed in #396. Symptom set is broad — recognise it fast.*

krytis passes no `root=` karg, so `systemd-gpt-auto-generator` mounts the root
partition at `/sysroot`. It only passes `MOUNT_RW` when a bare **`rw`** is on the
kernel command line — in `gpt-auto-generator.c`, `arg_root_rw` starts at `-1` and
only `rw`/`ro` ever set it:

```c
(arg_root_rw > 0 ? MOUNT_RW : 0)
```

bootc's composefs `setup-root` then derives `/etc` and `/var` as `open_tree()`
bind clones of that mount (`crates/initramfs/src/lib.rs`, `mount_subdir` →
`bind_mount`), so **both inherit the read-only superblock**. Only the `/sysroot`
clone and the composefs `/` are read-only *deliberately*
(`set_mount_readonly()`); `/etc` and `/var` being read-only is a bug.

Nothing repairs it on the composefs path:

- `ostree-remount.service` — which does exactly this job under classic ostree —
  is `ConditionKernelCommandLine=ostree`, and the composefs backend puts
  `composefs=<digest>` on the cmdline instead. Journal: *"ostree-remount.service
  skipped, unmet condition check ConditionKernelCommandLine=ostree"*.
- `files/bootc-config/prepare-root.conf`'s `[sysroot] readonly` is read by
  `ostree-prepare-root`, which is skipped for the same reason. It is **inert**.
- `systemd-remount-fs` only ever targets `/`, which is the composefs overlay, so
  it fails with `mount: /: fsconfig() failed: overlay: No changes allowed in
  reconfigure.`

**Fix:** `kargs = ["rw"]` in `/usr/lib/bootc/kargs.d/` — see
`files/bootc-config/10-root-rw.toml`. Freedesktop SDK's own VM boot elements use
`rw quiet splash` for the same reason. As a bonus it stops gpt-auto emitting the
`50-remount-rw.conf` drop-in, which removes the `systemd-remount-fs` failure too.

**Recognising the symptom.** A read-only `/etc`+`/var` produces ~19 failed units
that look like unrelated bugs. Any of these means "check the mount flags first":

| Unit | Message |
|---|---|
| `sshd.service` | `ssh-keygen: Could not save your private key in /etc/ssh/ssh_host_*: Read-only file system` → `sshd: no hostkeys available -- exiting` → 5 restarts → `start-limit-hit` |
| `systemd-logind`, `systemd-homed`, `upower`, `accounts-daemon`, `power-profiles-daemon` | `Failed to set up special execution directory in /var/lib: Read-only file system` |
| `greetd` | `pam_systemd(greetd:session): Failed to create session: Failed to activate service 'org.freedesktop.login1': timed out` — a *downstream* effect of logind failing |
| `greeter-config-seed` | `install: Read-only file system` on `/var/lib/noctalia-greeter/greeter.toml` |
| `systemd-networkd` | `The persistent storage is on read-only filesystem` |

Confirm in one shot from inside the guest:

```bash
findmnt -A -o TARGET,SOURCE,FSTYPE,OPTIONS   # want rw on /etc and /var
```

Expected topology once fixed — note `/` and `/sysroot` stay `ro` on purpose:

```
/         composefs:<digest>                     overlay  ro
/sysroot  /dev/vda3                              btrfs    ro
/etc      /dev/vda3[/state/deploy/<hash>/etc]    btrfs    rw
/var      /dev/vda3[/state/os/default/var]       btrfs    rw
```

## `systemd-firstboot` / `systemd-homed-firstboot` block the boot once `/etc` is writable — fixed by moving them off the critical path, not by disabling them

`systemd-firstboot.service` is `ConditionPathIsReadWrite=/etc` +
`ConditionFirstBoot=yes`, ordered `Before=sysinit.target` by default, with
`StandardInput=tty` and `--prompt-root-password`. The image ships
`root:!unprovisioned` in `/etc/shadow`, which firstboot reads as "no password
set", so it prompts *"Please enter the new root password (empty to skip)"* on the
console and waits forever. `sysinit.target` never completes, so nothing after it
starts — no greetd, no sshd, no logind. `systemd-homed-firstboot.service` (the
homed equivalent, `homectl firstboot`) has the same shape one target later —
`Before=systemd-user-sessions.service`, no timeout — and ships `disable`d by
freedesktop-sdk's own preset, presumably for this exact reason.

This was latent for as long as `/etc` was read-only (the condition check failed
and the unit was silently skipped). Fixing the `rw` karg is what exposed it.

**Old fix (superseded — see `docs/design/first-boot-setup.md`):**
`kargs = ["systemd.firstboot=no"]`. This globally suppressed
`systemd-firstboot.service`'s interactive prompting (`systemd-firstboot(1)`:
"If off, systemd-firstboot.service will not interactively query the user...")
— it does **not** touch `ConditionFirstBoot=` evaluation itself, and has no
effect on `systemd-homed-firstboot.service` at all (that unit was, and would
still be, suppressed only by its own preset). It also meant krytis could never
use this tooling for real first-boot setup, since the karg silences *every*
`--prompt-*` flag on the unit, not just the root-password one.

**Current fix:** `config/systemd-firstboot.bst` ships krytis's own
`krytis-firstboot.service`, which runs both wizards in sequence on a reserved VT
(`TTYPath=/dev/tty5`, Ctrl+Alt+F5) with `Type=exec` and no `Before=` on anything
on the boot path, so an unattended boot always reaches graphical.target whether
or not anyone answers. Root stays locked — no `--prompt-root-password`.

Both upstream units are **neutralised**, not reconfigured: a drop-in gives them
`ExecStart=/usr/bin/true`. Clearing their `Before=sysinit.target` /
`Before=systemd-user-sessions.service` from a drop-in is impossible — see
§ Dependency directives cannot be reset from a drop-in, the trap that made the
first attempt at this look correct while still hanging the boot.
`systemd-homed-firstboot.service` stays `disable`d (fdsdk's preset, restated in
krytis's `72-krytis-firstboot.preset`); `systemd-firstboot.service` cannot be
disabled at all — it is `static` and pulled in by systemd's own
`sysinit.target.wants/` symlink, which is why neutralising `ExecStart` is the
only lever. See `docs/design/first-boot-setup.md` for the full rationale.

Diagnosing a stall like this: a unit stuck in `activating` before
`sysinit.target` starves the whole transaction. `systemctl list-jobs` shows
everything `waiting` and `systemctl list-units --state=activating` names the
culprit. If the culprit has `StandardInput=tty`, screendump the VGA console (see
§ Reading a stalled guest without root) to see what it is asking.

## `/etc` does NOT beat `/usr/lib` for a *config* drop-in with a different filename

Unit drop-ins and `*.conf.d` config drop-ins follow different intuitions, and the
config one is the trap. `journald.conf.d`, `logind.conf.d`, `system.conf.d` and
friends are merged in **lexicographic order of filename, across every directory
at once**. `/etc` only wins over `/usr/lib` for a file of the *same* name — a
differently-named file in `/usr/lib` that sorts later still overrides `/etc`.

krytis shipped `/etc/systemd/journald.conf.d/10-persist.conf` with
`Storage=persistent`. freedesktop-sdk ships
`/usr/lib/systemd/journald.conf.d/99-volatile-journal.conf` with
`Storage=volatile`. `10-` sorts first, `99-` is applied last and wins, so the
image ran with a **volatile journal that was wiped on every reboot** while the
repo looked like it had asked for persistence. `/var/log/journal` never existed.
Fixed by renaming ours to `zz-krytis-persist.conf` (`z` sorts after any digit).

**Never eyeball drop-in precedence — ask systemd**, which prints the files in the
order it reads them, last-wins:

```shell
systemd-analyze cat-config systemd/journald.conf | grep -nE '^#.*conf|Storage='
```

That works offline against a built image too:
`podman run --rm localhost/krytis:latest systemd-analyze cat-config systemd/journald.conf`.

The same trap applies to any `foo.conf.d` we add: pick a filename that sorts after
whatever fdsdk already ships, or use fdsdk's exact filename to mask it outright.

## Dependency directives cannot be reset from a drop-in

`ExecStart=`, `ImportCredential=` and most other list-valued unit settings are
resettable: an empty assignment in a drop-in clears the accumulated list, and a
following assignment repopulates it. **Ordering and requirement dependencies are
not.** `Before=`, `After=`, `Wants=` and `Requires=` are purely *additive* in a
drop-in — an empty assignment is silently ignored and the value from the main
unit file survives.

Verified on systemd 260 with a drop-in that resets then re-adds each one:

| Setting | Main unit file | Drop-in | Effective |
|---|---|---|---|
| `Before=` | `a.target` | `Before=` then `b.target` | `b.target a.target` — `a` survived |
| `After=` | `x.target` | `After=` then `y.target` | `y.target x.target` — `x` survived |
| `Wants=` | `w.target` | `Wants=` then `v.target` | `v.target w.target` — `w` survived |
| `ExecStart=` | upstream cmd | `ExecStart=` then `/usr/bin/true` | `/usr/bin/true` — reset worked |

Why this bites: it fails **silently, in the safe-looking direction**. A drop-in
that "moves a unit off the critical boot path" by clearing
`Before=sysinit.target` parses without warning and `systemd-analyze verify` is
clean, while the unit stays exactly as boot-blocking as before. Always check the
result, never the intent:

```shell
systemctl show -p Before -p After -p Wants -p ExecStart <unit>
```

To actually remove a dependency you must replace the unit file, mask the unit, or
neutralise it through a setting that *is* resettable. krytis takes the last route
for the two firstboot units (`ExecStart=/usr/bin/true`) because replacing the
file would collide with freedesktop-sdk's copy at the same path, and no element
ships into `/etc` to mask. See `docs/design/first-boot-setup.md`.

Related trap in the same area: a unit that prompts for input must not be
`Type=oneshot` if anything asserts boot health with
`systemctl is-system-running --wait` (as `mise boot-test` does). A oneshot's
start job stays pending until `ExecStart` returns, so an unanswered prompt keeps
the manager in `starting` forever.
`Type=exec` completes the start job as soon as the binary has been exec'd.

Any start job that never finishes stalls the wait the same way. `boot-test` bounds
its `--wait` at 300 s (`SETTLE_WAIT`) and, on timeout, prints `systemctl list-jobs`,
the failed units and the Plymouth journal, then fails (#2142). Before that bound
existed, a hang sat at `[4/5] Running health assertions` and held `heavy-lock` until
someone killed it by hand. The case that prompted it was `plymouth-quit.service`
failing: `plymouth-quit-wait.service` (`plymouth --wait`, `TimeoutSec=0`) returns
only when plymouthd exits, so it ran on with getty, `kmsconvt@` and others queued
behind it (`desktop.md` § Three integration points has the unit ordering).

**Why plymouthd didn't quit (#2142, found 2026-12-24 on the live ISO):** it sat in a
blocking `read()` on the console (`n_tty_read` in `/proc/<pid>/stack`). systemd asks the
terminal for its size (`ESC[6n`) before services that own the console, such as
`systemd-firstboot`, and takes or flushes the answer. When that fell between plymouthd's
`poll()` and its `read()`, plymouthd waited for input that was gone.
`patches/plymouth/avoid-blocking-on-terminal-input.patch` fixes it. The boot looks frozen
at "Starting systemd-firstboot.service", but only the console is: every service that
doesn't wait for `plymouth-quit-wait` runs. To look inside such a VM, don't add a second
serial port (0 hangs in 320 starts with one, about 1 in 50 without). Start a unit from an
SMBIOS credential that sends `/proc/*/stack` and the journal over the network.

## `Failed to send audit message: Invalid argument` is a libaudit rejection, not audit being broken

`systemd-update-utmp.service` failing with

```
systemd-update-utmp[572]: Failed to send audit message: Invalid argument
```

was the only failed unit on an otherwise healthy boot (#417), which is why
`mise run boot-test` used to accept `degraded` as well as `running` — and why
that assertion was worthless: `degraded` *was* the healthy state, so no future
unit failure could have changed the verdict. The message
never reaches the kernel: libaudit's `_get_commname()` rejects any `comm`
argument of 16 bytes or more (`AUDIT_COMM_LEN`, the kernel's `TASK_COMM_LEN`)
with `EINVAL` before it touches the netlink socket, and systemd through v261.2
passes the 19-byte `"systemd-update-utmp"`. It only tolerates `EPERM`, so the
unit exits 1. Upstream fix `b8968c49` shortens the literal to `"update-utmp"`.
It landed on systemd `main` on 2026-07-29, after v261 was cut, and was
backported to the stable branch as `40d1c21160` for **v261.3** (tagged
2026-09-10).

krytis carried the backport as a patched mirror of gnome-build-meta's
`core-deps/systemd-base.bst` (#425). Its exit condition was a version, and the
version went wrong twice: "v261" would have reinstated #417 (#642), and the
"v262" that replaced it was overtaken by the v261.3 backport, so the mirror held
systemd at v261.2 while gnome-build-meta already shipped v261.3. The mirror is
gone (#483). What now holds the fix is the junction override
`components/_private/systemd-base.bst: gnome-build-meta.bst:core-deps/systemd-base.bst`
in `elements/freedesktop-sdk.bst`. Deleting that line falls back to fdsdk's own
systemd-base: v261.2 at fdsdk 26.08.2, without the fix; v261.4 at 26.08.4, with it
(both checked by the grep below), but still not the v262.1 gnome-build-meta ships.
To check whether a systemd tag has the fix, grep that tag's own
`src/update-utmp/update-utmp.c` for the short literal; the version number alone
does not tell you.

With the unit fixed, `boot-test` asserts `running` and nothing else, prints the
state it observed, and lists the failed units when there are any — verified on
a secure-boot install of the patched image, which reports `system state:
running`. Keep it that way: an assertion that accepts the current breakage is
not an assertion.

**The general technique — locate the failure on the right side of the
syscall.** An audit send that reaches the kernel and is refused comes back
`EPERM` (`CAP_AUDIT_WRITE`), so calling the same libaudit function as an
*unprivileged* user separates the two cases with no VM and no root:

```python
import ctypes, ctypes.util
la = ctypes.CDLL(ctypes.util.find_library("audit"), use_errno=True)
fd = la.audit_open()
for comm in (b"systemd-update-utmp", b"systemd-update-"):   # 19 vs 15 bytes
    ctypes.set_errno(0)
    la.audit_log_user_comm_message(fd, 1127, b"", comm, None, None, None, 1)
    print(comm, ctypes.get_errno())    # 22 EINVAL (libaudit) vs 1 EPERM (kernel)
```

`EPERM` means the message got out of userspace, so the kernel audit path is
healthy and the argument is the problem. Cross-check with a raw
`NETLINK_AUDIT` `AUDIT_SYSTEM_BOOT` send (also `EPERM` unprivileged), and with
the journal: PID 1 emits `SERVICE_START` audit records in the same millisecond
the unit fails — including one for the failing unit itself.

Corollaries worth remembering: `auditd` being up is not evidence that a
userspace audit call will succeed, and it is not implicated by this failure at
all (`systemd-update-utmp.service` is already `After=auditd.service`); and this
failure is not the read-only-`/var` one fixed in #403, which logged `Failed to
write wtmp record, ignoring: Read-only file system` — note the `ignoring`.

## Known fix: dracut bootc module unit placement

The bootc dracut module places `bootc-root-setup.service`'s wants symlink at
`/initrd-root-fs.target.wants/` (initramfs root) instead of
`/usr/lib/systemd/system/initrd-root-fs.target.wants/`. systemd doesn't look at
the root level, so the service is never pulled in.

**Fix** (already applied in `elements/core/initramfs.bst`): write a dracut.conf.d
snippet before running dracut:

```bash
printf 'systemdsystemconfdir=/etc/systemd/system\nsystemdsystemunitdir=/usr/lib/systemd/system\n' \
  | tee "%{install-root}/usr/lib/dracut/dracut.conf.d/30-bootcrew-fix-bootc-module.conf" \
       "/usr/lib/dracut/dracut.conf.d/30-bootcrew-fix-bootc-module.conf"
```

This tells the bootc module where to install its systemd units.

## Inspecting the initramfs

```bash
# List all contents
lsinitrd /run/media/lily/EFI-SYSTEM/EFI/Linux/bootc_composefs-<hash>/initrd

# Read a specific file out of the initramfs
lsinitrd <initrd-path> -f usr/lib/systemd/system/bootc-root-setup.service

# Check which dracut modules are loaded
lsinitrd <initrd-path> -f usr/lib/dracut/modules.txt

# Check kernel modules are present
lsinitrd <initrd-path> | grep -E 'erofs|overlay'
```

**`lsinitrd --unpack` drops mtimes.** Every extracted file gets the current time. To read
the mtime that actually shipped, which is the whole value of `/usr/lib/clock-epoch` (see
§ systemd's clock epoch must be on the initrd and the real root), extract with
`dracut-extractinitrd`, which runs `cpio -i -m`:

```bash
dracut-extractinitrd -D out <initrd> -- usr/lib/clock-epoch
stat -c %Y out/usr/lib/clock-epoch
```

dracut 113 (fdsdk 26.08.5) removed `/usr/lib/dracut/skipcpio`, which the
`skipcpio | zstd -dc | cpio -idm` form needed. It also puts compressed kernel modules and
firmware in uncompressed cpio parts ahead of the compressed one (dracut-ng `5004ba20`), and
`dracut-extractinitrd` walks all of them. Its manpage says the interface isn't stable
across versions, so a dracut bump can break this again: `core/initramfs.bst`'s clock-epoch
assertion fails the build when it does.

## systemd's clock epoch must be on the initrd and the real root (#1595)

From **2026-11-11 05:11:11 UTC**, every krytis boot reset the clock to 2011:

```
rtc_cmos PNP0B00:00: setting system clock to 2026-11-11T06:23:21 UTC
systemd[1]: System time was further ahead than 15y after built-in epoch, clock reset to Fri 2011-11-11 11:11:11 UTC
```

**Mechanism** (systemd v262 `src/core/clock-warp.c`, `clock_apply_epoch()`). The epoch is
the newest of three values: the compiled-in `TIME_EPOCH`, the mtime of
`/usr/lib/clock-epoch`, and the mtime of `/var/lib/systemd/timesync/clock`. If the RTC is
more than `clock-valid-range-usec-max` (15 years) past the epoch, PID 1 sets the clock
**back** to the epoch.
- The BuildStream-built systemd has `TIME_EPOCH` = 2011-11-11 11:11:11, BuildStream's
  normalised timestamp. 2011 + 15 × 365.25 days lands on 2026-11-11 05:11:11 UTC.
- **PID 1 runs the check twice, and both runs can move the clock back.** It runs once in the
  initrd, then again on the real root after switch-root. `allow_backwards = !skip_setup`, and
  `early_skip_setup_check()` (`src/core/main.c`) returns false for `--switched-root`, so the
  second run counts as a fresh boot, not a re-exec. Each root needs its own
  `/usr/lib/clock-epoch`. The first fix shipped only the initrd copy, on the wrong belief
  that the second run could only move the clock forward. boot-test still logged the reset
  with source "built-in epoch".
- Real hardware is affected the same way. timesyncd's `clock` file is no help in the initrd,
  where `/var` isn't mounted. It does help on the real root once timesyncd has synced, but
  a fresh install has no such file.

**Symptom, far from the cause.** The clock stays in 2011 until timesyncd reaches NTP. On a
fresh install, `flatpak-cursor-path`, `bazaar-host-etc` and `flatpak-preinstall` all failed
with `error: GPG: Unable to export keys: GPGME: No data`, because the Flathub key looked
created in the future. The same units passed when run by hand in `podman run`, which uses
the host's clock. `boot-test` now fails on the reset line itself.
- Match the text, not `_PID=1` or `DIRECTION=`. PID 1 logs this before journald is up, so
  it arrives via kmsg (`_TRANSPORT=kernel`, `SYSLOG_IDENTIFIER=systemd`) with its
  structured fields gone.
- Match only the source-independent part. The message names its source, and when the
  epoch expires that source will be "timestamp on /usr/lib/clock-epoch", not "built-in
  epoch".

**Fix, in two places.** `%{clock-epoch}` in `core/initramfs.bst` is the single value.
- **Initrd:** the element touches the sandbox's `/usr/lib/clock-epoch` to `%{clock-epoch}`,
  `dracut --install`s it, and runs dracut with `SOURCE_DATE_EPOCH=%{clock-epoch}`. Both
  halves are needed. With `reproducible=yes`, dracut `clamp_mtimes` pulls every mtime newer
  than `SOURCE_DATE_EPOCH` down to it, and the sandbox's value is 2011, so a file touched to
  2026 would be clamped straight back. One side effect: files dracut writes during the run
  (`usr/lib/initrd-release`, for example) now clamp to this epoch instead of 2011, while
  files staged from BuildStream artifacts keep 2011. The element checks the shipped mtime
  at build time.
- **Real root:** BuildStream stages every artifact file at 2011, so no element can ship the
  mtime. The element installs `/usr/lib/clock-epoch` with the epoch as its **contents**
  (systemd reads only the mtime), and the `Containerfile`'s `base` stage runs
  `touch -d @$(cat …)` on it. That stage feeds `localhost/krytis:latest` (what `push`
  uploads and boot-test installs) and `seal-uki`. The constant keeps sealed builds
  reproducible.
- composefs keeps per-file mtimes through `bootc install`. In the deployed EROFS image,
  `dump.erofs --path=/usr/lib/os-release <image>` shows 2011-11-11 11:11:11 UTC, the
  BuildStream value, not 0.

**Raise `clock-epoch` before 2041-11-11**, and never above the build date. An epoch in the
future pushes every boot's clock forward to it.

## Btrfs disk layout (bootc composefs)

```
/                      btrfs root
├── boot/              EFI stubs, boot files
├── composefs/         EROFS images (mode 700 — root only)
│   └── <hash>         the composefs image for the active deployment
└── state/
    ├── deploy/
    │   └── <hash>/
    │       ├── etc/   writable /etc overlay for this deployment
    │       └── var/   empty bind-mount target — nothing is ever written here
    └── os/
        └── default/
            └── var/  the live /var, shared by every deployment in the stateroot
```

The full OS (`/usr/`, `/bin/`, etc.) exists only inside the composefs EROFS image.
If composefs doesn't mount, `/sysroot` has no init and switch-root fails.

**`/var` is not under `state/deploy/<hash>/`.** Only `/etc` is per-deployment;
`/var` is per-*stateroot* and mounts from `state/os/default/var` (the findmnt
topology in § `/etc` and `/var` need the `rw` karg shows both). Reading a guest's
journal out of a mounted disk image is where this bites — see
§ `journalctl -D <dir> -b`: depends on the host's journalctl.

**Modifying /etc from the host:** the overlay at
`/run/media/lily/root/state/deploy/<hash>/etc/` is writable btrfs (root-owned).
This is the live `/etc` for that deployment — changes here survive reboot.
Useful for setting a root password or unlocking accounts without rebuilding.

### Writing to the physical root from a running system: `remount,bind,rw` in a private namespace

`/sysroot` is the btrfs top-level subvolume, read-only *as a mount*
(`set_mount_readonly()`, above), while the superblock is read-write because `/etc` and
`/var` are bind clones of the same filesystem. A plain `mount -o remount,rw /sysroot`
asks to change both and fails with **`mount point is busy`** (exit 32). What works is
changing only the mount's flag:

```bash
mount -o remount,bind,rw /sysroot
```

Run it in a unit with `PrivateMounts=yes` and the writable view exists only in that
unit's mount namespace, discarded when the unit exits; the system's `/sysroot` stays `ro`
throughout. Measured on a composefs install 2026-10-15 (#1280): plain remount → EBUSY;
`remount,bind,rw` → files deleted, global `/sysroot` still `ro`, system `running`.
`files/fisherman-cleanup/` is the shipped example.

The physical root has **no `/etc` or `/usr` of its own**, and nothing but `boot`,
`composefs`, `ostree`, `state` and `var` at its top level. Anything else was left by a
tool that mistook it for the deployment or forgot to clean up. Known cases, both from
fisherman: its first-boot TPM2 staging under `/sysroot/etc` and `/sysroot/usr` (#1276,
#1280), and `/sysroot/.fisherman-scratch`, ~11G on every live-ISO install, because it
deletes the scratch path only after unmounting the target (#1282). `boot-test` fails if
either survives first boot.

**A long cleanup unit must not block boot.** A `WantedBy=multi-user.target` unit gets an
implicit `After=` from the target, so a oneshot deleting ~161k files would hold up
`multi-user.target`. Set `DefaultDependencies=no` on the unit to drop that, then
`After=multi-user.target` plus `Conflicts=`/`Before=shutdown.target`
(`krytis-fisherman-scratch-cleanup.service`). It still counts as a boot job, so
`systemctl is-system-running --wait` waits for it.

## Btrfs root compression: `rootflags=compress=zstd:1` in `kargs.d` (#1719)

`files/bootc-config/40-btrfs-compress.toml` ships `rootflags=compress=zstd:1`, so the root
mounts with transparent zstd compression. The karg lives in the image, not the installer:
bootc refuses installer-passed kargs for a sealed image (#1717), and a UKI's cmdline is
fixed at seal time anyway. What was measured on 2026-11-21 (bootc 1.17.4, systemd 262.1):

- **Two `rootflags=` merge.** gpt-auto-generator and fstab-generator both append each
  `rootflags=` with `strextend_with_separator(…, ",", …)`, so an older install's
  `rootflags=subvol=/` and this one become `subvol=/,compress=zstd:1`.
- **It pays.** `compsize` on a fresh install: 6.6G as written, 3.3G after
  `btrfs filesystem defragment -r -czstd` (5.1G compresses to 36%, 1.4G doesn't).
  Nearly all of it is `/composefs/objects`, plain file contents, so nothing upstream
  already compresses it.
- **fs-verity is unaffected.** `fsverity measure` on an object gave the same digest before
  and after recompression, and the recompressed disk passed `boot-test` with no
  `FILE CORRUPTED` lines (§ A switch-root timeout can be Btrfs data corruption). The
  zero-line grep is weak evidence on a kernel without `254e15591ee4`: see § A clean
  `FILE CORRUPTED` grep is not a pass.
- **Only new writes compress.** Neither the pinned bootc-installer nor `bootc install
  to-disk` mounts the target with `compress`, so the install payload goes down
  uncompressed. Existing machines get the karg on their next update (kargs.d is applied at
  every deployment) and converge as updates replace objects. `defragment -r -czstd` over
  the physical root (§ Writing to the physical root from a running system) recompresses the
  rest, but it unshares reflinked extents, so a machine holding a rollback deployment can
  briefly use more space, not less.
- **ext4 can't take it.** ext4 rejects `compress=`, and the root mount fails.
  `--karg-delete` can't drop it: bootc 1.17.4's composefs install
  (`bootc_composefs/boot.rs`, `setup_composefs_bls_boot`) never reads `--karg-delete`, which
  only the ostree path honours, and merges `kargs.d` after the CLI kargs, so nothing at install
  time can take a `kargs.d` karg back out. `generate-disk --filesystem ext4` instead strips it
  from the BLS entry on the ESP after the install, with mtools (no root), and refuses a sealed
  image outright, since a UKI's cmdline can't be edited. No user install is ext4: the ISO
  offers btrfs only.
- **Existing non-sealed machines get it from the upgrade path.** The same file's
  `compute_new_kargs(…, current_root, …)` diffs the booted and new images' `kargs.d` on
  upgrade and applies the difference. Sealed machines get it in the new UKI's `.cmdline`.
- **To check a machine:** `findmnt -no OPTIONS /sysroot` shows `compress=zstd:1`, and the
  boot's kernel log has `BTRFS info (device …): use zstd compression, level 1`. `boot-test`
  asserts the first whenever the booted image ships the toml.

## Boot debug techniques

### An EMPTY serial log is never an image bug — read it as "firmware never printed"

`boot-test` failing with

```
==> FAIL: SSH never came up within 240s.
    Serial log is empty — qemu produced no output at all.
```

looks identical to a broken image and is not one. Zero serial bytes means the *firmware* never printed, so nothing from the image ever executed. Do not go looking at the OS, the UKI, or composefs.

The cause that actually bit (#414) was the **machine type**: distro edk2 ships `OvmfPkgX64`, which is q35-targeted, and it is completely mute on qemu's default `pc` (i440fx). `boot-test`/`boot-vm` set `MACHINE_ARGS="q35,smm=on"` only on the `--secure` path and used to leave it empty otherwise, so plain `mise boot-test` silently never booted while `--secure` worked — which is why it went unnoticed through a whole run of secure-boot work.

**Isolate it by varying one thing.** Launch qemu with the same firmware wiring and *no disk*, changing only `-machine`:

| `-machine` | serial bytes after 25s |
|---|---|
| omitted (default `pc`) | **0** |
| `q35` | 137 — `>>Start PXE over IPv4.` |

Check the firmware pair too: `OVMF_CODE` + `OVMF_VARS` sizes must sum to the flash size, or OVMF can hang mutely. The 4M pair is `3653632 + 540672 = 4194304`. A 4M `CODE` against a 2M `VARS` is a classic silent hang.

### Test the harness itself, unprivileged, with a blank disk

`--reuse-disk` skips `generate-disk` — the only step needing root — and it accepts **any** file, not just a real installed disk. So a 2 GB file of zeros is enough to exercise everything after the install:

```bash
truncate -s 2G /tmp/empty-boot.raw
mise boot-test --reuse-disk /tmp/empty-boot.raw --debug-keep
```

A healthy harness reaches EDK2's boot manager and says so:

```
BdsDxe: failed to load Boot0002 "UEFI Misc Device" ...: Not Found
>>Start PXE over IPv4.
BdsDxe: No bootable option or device was found.
```

That output *is* the pass signal for the harness — the run still fails (a blank disk is not bootable), but firmware, serial capture, credential injection and the diagnostics chain are all proven. It is the cheapest available A/B for "is this the image or the harness?", it needs no sudo, and it separates the two in one 240s run instead of a rebuild-and-reinstall cycle.

**Use `--debug-keep`.** Without it the `EXIT` trap deletes `WORKDIR`, taking `serial.log` with it, so a failing run leaves nothing to read.

A kept WORKDIR is 16 GB and nothing reaps it on its own, so `--debug-keep` runs and
SIGKILLed runs both leave one behind — three of them accounted for 48 GB on one dev box.
`mise run clean-cache` now reaps `/var/tmp/krytis-boot-test.*` once it is older than
`--min-age` hours (default 24) *and* no running process has it open, so a post-mortem you
are still reading is safe but a forgotten one is not permanent. See docs/skills/bst.md
§ VM scratch needs two guards, not one.

**Gotcha when running a task from a worktree:** `mise` resolves tasks from the directory it starts in. Launch it with the worktree as the working directory — if the `cd` silently fails, you get the *main* checkout's task and will conclude your fix did nothing. Check the `[boot-test] $ <path>` line mise echoes: it names the script that actually ran.

### A switch-root timeout can be Btrfs data corruption, not an image failure

On 2026-10-25, default `mise run boot-test` reached
`initrd-switch-root.service` but never brought up SSH; the injected diagnostics
could not query PID 1 and printed `Transport endpoint is not connected`. The
decisive evidence was on the **host**, not in the serial log:

```
kernel: fs-verity (loop0p3, inode ...): FILE CORRUPTED! pos=...
        want_hash=sha512:... real_hash=sha512:2d23913d...
```

`2d23913d…` is the SHA-512 of one 4096-byte zero block. Several positions in
two inodes returned that same value, so the freshly installed Btrfs filesystem
contained holes/zero-filled blocks where fs-verity expected file data.
`journalctl -k --since '<before the run>' | grep fs-verity` exposed it; the
serial log only showed switch-root stopping.

Keep the image object fixed while isolating this: capture
`podman image inspect localhost/krytis:latest --format '{{.Id}}'` before and
after. The identical image (`24b41d34`, both checks) passed
`mise run boot-test --filesystem ext4`; its ext4 filesystem was created with
`-O verity`. That proves the image boots and narrows the failure to the Btrfs
install/filesystem path; it does **not** explain why Btrfs returned zeros.
Do not suppress verity or accept the timeout: verity correctly prevented
corrupted content from becoming the running OS.

**It didn't reproduce.** On 2026-10-31 the same branch, rebased on `main`, passed
default (Btrfs) `mise run boot-test` with the image ID unchanged before and after
(`e4951909`). `journalctl -k` for the run had zero `FILE CORRUPTED` lines (host
kernel `7.3.0-3-cachyos`). The 2026-10-25 host's journal had already rotated, so
the two runs can't be compared. The cause is still unknown. Treat it as
intermittent: on a recurrence, collect the host `journalctl -k` before rerunning,
and don't record a default-filesystem pass on the strength of an ext4 pass.

**It recurred on 2026-11-11** (host kernel `7.3.3-1-cachyos`, image `9c871573a4b3`).
This time the five `FILE CORRUPTED` lines were in the *guest* serial log (`vda3`), and the
host `journalctl -k` for the install had none. The boot reached SSH. The run failed for an
unrelated reason, #1595, which also failed the ext4 run on the same image. So don't assume
these errors are what failed a `boot-test`: an ext4 run with zero `FILE CORRUPTED` lines
that still fails points to something else.

### A clean `FILE CORRUPTED` grep is not a pass

*Source: dakota-iso `271902c5`, `4f2d511b` and `../dakota-iso/docs/btrfs-seed-qualification.md`
§ Lessons, mined 2026-12-08.*

The intermittent corruption above, and melog's own reports in #1881, match the btrfs
fs-verity read-path bug that Linux `254e15591ee4` fixes (first in v7.4-rc2). Zero
`FILE CORRUPTED` lines after a run do **not** show the bug is absent:

- **Read size decides whether it shows.** On an unfixed 7.3.7 kernel, `cat` and
  `dd bs=1M` logged nothing on a file where `dd bs=4k` and `sha256sum` logged ten.
  Cached pages are never re-verified either, so drop caches first.
- **The message is rate-limited**: 10 per 5 s, then `fsverity_msg: N callbacks
  suppressed`. A read right after another burst can log nothing. Wait about 6 s before
  counting, and treat every count as a lower bound.

A check that means something drops caches, reads every verity'd file in 4 KiB blocks,
waits, then counts. On an installed system, as root:

```bash
cursor=$(journalctl -k -n 0 --show-cursor | sed -n 's/^-- cursor: //p')   # before the scan
echo 3 > /proc/sys/vm/drop_caches
find /sysroot/composefs/objects -type f -exec dd of=/dev/null bs=4k status=none if={} \;
sleep 6; journalctl -k --after-cursor "$cursor" | grep -c 'FILE CORRUPTED'   # must print 0
bootc internals fsck                                                         # must be clean
```

Count from a cursor taken before the scan, not from a fixed `--since` window: reading
every object takes minutes, so errors from early in the scan would fall outside it.

`../dakota-iso/scripts/btrfs-verity-probe.sh` (with its `fsverity.py`, for images
without an `fsverity` binary) does the write-and-read half inside any booted guest, and
`../dakota-iso/scripts/btrfs-seed-verity-check.sh` runs the whole seed/sprout/migrate sequence. Its
QEMU wrapper boots the image's kernel with the root over virtio-9p and no initrd, which
needs 9p and virtio built into the kernel; check that before assuming it works with
krytis's CachyOS kernel. Never turn verity off to make a check pass.

### Reading a stalled guest without root

**Use this first.** It works under secure boot, needs no `sudo`, no
`losetup`/`mount`, no disk mutation, and no `console=` karg — so it survives the
two things that make secure-boot UKI debugging painful: an unwritable disk and a
signed, uneditable cmdline.

`systemd-debug-generator` consumes the credentials `systemd.extra-unit.<name>`
and `systemd.unit-dropin.<unit>`, and QEMU can hand credentials to the guest over
SMBIOS type 11. Credentials are **not** part of the signed cmdline, so secure
boot does not block them. So: inject a unit that dumps whatever you want to
`/dev/ttyS0`, which QEMU writes to a host file.

```bash
printf '[Unit]\nWants=krytis-probe.service\n' > dropin.conf

cat > probe.service <<'EOF'
[Unit]
Description=krytis guest probe
DefaultDependencies=no
[Service]
Type=simple
ExecStart=/bin/bash /run/credentials/krytis-probe.service/probe.sh
ImportCredential=probe.sh
StandardOutput=file:/dev/ttyS0
StandardError=file:/dev/ttyS0
EOF

b64() { base64 -w0 < "$1"; }
qemu-system-x86_64 ... \
    -serial file:serial.log \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.multi-user.target=$(b64 dropin.conf)" \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.krytis-probe.service=$(b64 probe.service)" \
    -smbios "type=11,value=io.systemd.credential.binary:probe.sh=$(b64 probe.sh)"
```

Use `io.systemd.credential.binary:` (base64) rather than `io.systemd.credential:`
so multi-line unit files survive intact.

Gotchas learned the hard way:

- **A `Wants=` drop-in on `multi-user.target` is what pulls the unit in.** An
  injected `systemd.extra-unit.*` with only `[Install] WantedBy=` is never
  enabled, so it never runs.
- **If the boot stalls before `sysinit.target`, give the probe unit
  `DefaultDependencies=no` and *no* `After=`.** Anything ordered after
  `sysinit.target`/`basic.target` (or a `Type=oneshot` that blocks them) will
  never run — which looks identical to "the injection didn't work". Use
  `Type=simple` plus a `sleep` inside the script when you want a late snapshot
  without blocking the transaction.
- `systemd.unit-dropin.multi-user.target` adding `Wants=sshd.service` is also the
  cleanest way to enable a service in a deployed image for a single boot — no
  need to mount the disk and hand-place a `multi-user.target.wants` symlink.
- **Neutralizing an already-enabled unit for one boot is `ExecStart=` reset, not
  `Conflicts=`/masking via drop-in.** `boot-test` needed `greetd.service` inert
  in its GPU-less VM (#764: the compositor free-spins with no display to pace
  against). A drop-in can't add `Conflicts=`/mask the unit — dependency-type
  directives are additive, per the `ExecStart=`-reset table above — but it CAN
  reset `ExecStart=` to a no-op (`ExecStart=` empty, then
  `ExecStart=/usr/bin/true`), the same trick `sshd-dropin.conf` already uses.
  **Also reset `Restart=` if the unit ships `Restart=always`** (greetd does,
  with `RestartSec=1`) — otherwise the no-op `ExecStart` restarts every second
  until `StartLimitBurst` trips and the unit lands in `failed` anyway, which
  is the exact "degraded" state this was trying to avoid.

Worth dumping: `systemctl list-jobs`, `systemctl list-units --state=activating`,
`systemctl --failed`, `findmnt -A`, `journalctl -b -p err`, `ss -tlnp`.

### An interactive root shell on a sealed install with no account yet

When you need to type commands rather than run one probe (#1823 checked `mokutil`,
`bootctl`, `krytis-secure-boot status` and `bootc upgrade --check` on a freshly installed
sealed disk), two credentials give a root shell on the serial port, again without
touching the signed cmdline:

```bash
printf '[Service]\nExecStart=\nExecStart=-/usr/bin/agetty --autologin root --noclear --keep-baud 115200,57600,38400,9600 %%I $TERM\n' \
    | base64 -w0 > dropin.b64
qemu-system-x86_64 ... \
    -chardev socket,id=ser0,path=ser.sock,server=on,wait=off,logfile=serial.log -serial chardev:ser0 \
    -smbios type=11,value=io.systemd.credential:getty.ttys.serial=ttyS0 \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.unit-dropin.serial-getty@ttyS0.service=$(cat dropin.b64)"
```

**Disposable test VMs only.** Anyone who can open `ser.sock` gets an unauthenticated
root shell for that boot. Keep the socket in a private scratch directory
(`install -d -m 0700 /var/tmp/<task>`), never behind `-serial tcp:` or in a shared path,
and stop the VM and delete the socket when the test is done. Never pass these
credentials to a machine anyone uses.

- `getty.ttys.serial` makes `systemd-getty-generator` start `serial-getty@ttyS0` even
  though the UKI's console is `tty0`. The drop-in turns it into a root autologin for
  that one boot; nothing is written to the disk.
- **A `home.create.<user>` credential does not give you a user on Krytis.** It's read
  by `systemd-homed-firstboot.service`, and on a fresh install `krytis-firstboot` owns
  account creation (`docs/design/first-boot-setup.md`); the login was refused. Use the
  autologin above for a test boot.
- The initrd's LUKS passphrase prompt also reaches the serial port, so an encrypted
  test disk unlocks by writing the passphrase to `ser.sock`.

### `OVMF_VARS_4M.secboot.fd` can be an empty varstore

On melog (CachyOS's edk2 package, checked 2026-12-05) `/usr/share/edk2/ovmf/` has only
`OVMF_{CODE,VARS}_4M.secboot.fd`, and the "secboot" vars file holds **no keys**:
`virt-fw-vars -i … --print` lists nothing, so the firmware is in setup mode and Secure
Boot is off. A test that wants the factory state has to build it:

```bash
# Microsoft PK/KEK/db, Secure Boot on, Krytis's cert in MokList (as after MokManager)
virt-fw-vars -i vars.fd -o vars-sb.fd --enroll-microsoft --sb \
    --add-mok 605dab50-e046-4300-abb6-3dd810dd8b23 krytis-db.cer
# the same store with Secure Boot off, for an unsigned live boot
virt-fw-vars -i vars.fd -o vars-off.fd --set-false SecureBootEnable
```

Deleting `MokNew`/`MokAuth` (`-d MokNew -d MokAuth`) in the same call keeps shim from
stopping at MokManager for a request the installer queued.

### When the injected probe unit itself fails: pull the offline journal, don't guess from `serial.log` alone

`serial.log` only has what the probe explicitly `echo`ed to `/dev/ttyS0` (see above) — if
the probe's own script exits non-zero before finishing (or its output never lands there for
an unrelated reason), `serial.log` can look like a perfectly clean boot with the failure
totally invisible, because the probe's diagnostics dump is exactly the thing that didn't
run. `--debug-keep` preserves `test.raw`; read the guest's *actual* journal from it offline
instead of re-guessing from console text:

```bash
cd "$WORKDIR"                                   # wherever --debug-keep left test.raw
sudo losetup -fP --show test.raw                # -> /dev/loopN, with /dev/loopNp1, p2, ...
lsblk /dev/loopN                                # identify the btrfs ROOT partition, not the ESP
sudo mkdir -p /mnt/krytis-probe
sudo mount -o ro /dev/loopNpX /mnt/krytis-probe  # X = the root partition number
```

The journal is **not** at a plain `/var/log/journal`, and it is **not** under
`state/deploy/<hash>/` either — per § Btrfs disk layout above, `state/deploy/<hash>/var`
is an empty bind-mount target and the live `/var` is `state/os/default/var`:

```bash
JDIR=/mnt/krytis-probe/state/os/default/var/log/journal
journalctl --directory="$JDIR" -u <unit> --no-pager -o short-precise --all
journalctl --directory="$JDIR" --no-pager -o short-precise > /tmp/guest-journal.txt
```

Whether `-b` works here depends on the host's journalctl — see § `journalctl -D <dir> -b`:
depends on the host's journalctl.

Cleanup: `sudo umount /mnt/krytis-probe && sudo losetup -d /dev/loopN`.

**An ext4 disk (`boot-test --filesystem ext4`) needs no root at all.** `debugfs` reads an
ext4 image file directly, so copy the root partition out by its sfdisk offset and `rdump`
the journal. This is how #1595 was diagnosed without a PIN prompt:

```bash
sfdisk -J test.raw            # note the "root" partition's start and size, in sectors
dd if=test.raw of=root.img bs=512 skip=<start> count=<size> conv=sparse status=none
mkdir j && debugfs -R "rdump /state/os/default/var/log/journal j" root.img
journalctl -D j/journal --no-pager -u <unit>
```

Btrfs has no equivalent read-only userspace reader in the image tools, so use the
`losetup` route above for a default (Btrfs) run.

**Two mistakes that waste a round trip, both hit in practice:**

- **`journalctl --directory=` wants the `journal/` parent, not the machine-id directory
  inside it.** `ls "$JDIR"` lists a 32-hex-char dir (systemd's normal per-machine layout)
  and journalctl discovers it on its own. Appending it produces a path that silently
  resolves to nothing useful — as does copy-pasting a path assembled from the *combined*
  output of two commands run in one shot.
- **A multi-line `sudo journalctl --directory=... \` command that gets mis-pasted (e.g.
  wrapped across a narrow terminal) can silently execute a bare `journalctl` against the
  *host's own* live journal instead** — the output looks plausible (real timestamps, real
  service names) until you notice content that cannot possibly come from the guest (e.g. a
  graphical compositor logging when the guest is serial-only headless with no GPU device at
  all). Sanity-check any journal dump by grepping for something guest-specific first (the
  deployment's kernel cmdline, a unit name only the guest's PAM/greetd config carries) before
  trusting it.

This is how #764 (`noctalia-greeter-compositor` free-spinning in `boot-test`'s
GPU-less VM, starving `krytis-boot-probe.service`'s own diagnostics into a 362s timeout) was
root-caused — the fatal `greetd: error: check_children: greeter exited without creating a
session` line, and the 8,633 repeats of the render-loop warning that explained the timing,
were both invisible on `serial.log` and only showed up in the offline journal.

### `krytis-boot-probe.service` itself can flake and fail the whole run for nothing (#787)

**Distinct from #764 above** — that was the probe being *starved* (slow, timed out).
This is the probe unit *failing outright*: `mise run boot-test` intermittently reports
`system state: degraded` with `krytis-boot-probe.service` as the sole failed unit, on an
image that is otherwise completely healthy. Reproduced repeatedly: the identical
already-installed disk (`--reuse-disk`), rerun back to back with nothing else changed,
flaked roughly half the time.

`krytis-boot-probe.service` is the harness's own inline diagnostics unit (defined in
`mise/tasks/boot-test`, not part of the image), so its own transient failure was poisoning
the verdict for the system actually under test. Fixed by filtering it out of the
failed-units list *by name* before judging pass/fail — deliberately narrower than the
blanket "degraded is fine" behavior #417 removed (a real regression there —
`systemd-update-utmp.service` failing on every boot — must still fail the run). Any *other*
failed unit still fails immediately; verified live by reproducing a genuinely different
failure (`plymouth-start.service`, disk-wear artifact from heavy `--reuse-disk` reuse
during investigation, not a real regression) and confirming it was correctly **not**
masked.

**The exact kill mechanism was never pinned down.** `probe.sh`'s original `sleep 50` (a
fixed guess before dumping diagnostics) was replaced with
`timeout 60 systemctl is-system-running --wait` on the theory that a constant sleep races
host load in both directions. That did **not** eliminate the flake — reproduced twice more
with the bounded wait in place. Investigated directly by booting the same disk under
manual control (no auto-shutdown) and SSHing in while the VM was still up: memory was
healthy (`free -h` showed 6.7Gi free of 7.7Gi) and `dmesg` had no OOM-killer entries.
**`systemd-oomd` is ruled out.** It only kills cgroups that a unit opts in with
`ManagedOOM*=kill`. Until #1216 nothing did, and since #1216 only users' `app.slice` does.
A system unit like `krytis-boot-probe.service` has never been a candidate (see
[`desktop.md`](desktop.md) § systemd-oomd). If the flake recurs, get
`journalctl -u krytis-boot-probe.service` and `dmesg` from *inside* the failing run (not a
lucky-timing rerun) before attributing a cause.

**Takeaway for any future harness-injected unit:** a diagnostics-only unit that isn't part
of the image under test must never be allowed to affect the image's own health verdict,
regardless of how well-behaved you expect it to be. Filter it out by name at the point of
judgment, don't just make it more reliable and hope.

### Screendump the console instead of guessing

A UKI's cmdline has no `console=ttyS0` (it is a desktop cmdline: `rw quiet splash
rd.luks.options=... composefs=...`), and under secure boot
you cannot edit it at the systemd-boot menu — the cmdline is baked into the signed
PE. So the serial log goes silent right after `BdsDxe: starting Boot0004 "Linux
Boot Manager"`. **That silence is expected, not a hang.**

To see the real console, add `-vga std -display none` plus a monitor socket and
ask QEMU for the framebuffer:

```
screendump /path/to/screen.ppm
```

then `magick screen.ppm screen.png`. This is how the `systemd-firstboot` root
password prompt was found. Note `socat` is not installed on the dev box — drive
the HMP monitor socket from a few lines of Python `AF_UNIX` instead.

### `journalctl -D <dir> -b`: depends on the host's journalctl

On older journalctl, `-b` filtered by *this host's* current boot ID. That never matches
anything in an external journal directory, so you got "No journal boot entry found for the
specified boot (+0)" even when the journal was full of data. **On systemd 262.1 (checked
2026-11-11) it works:** `journalctl -D <dir> -b` selected the newest boot in the guest's
journal (`182dd3a4…`), not the host's (`6ed64f41…`). If your host's journalctl gives the
error, drop `-b`, or run `--list-boots` first and pass an explicit ID:

```bash
JDIR=/mnt/guestroot/state/os/default/var/log/journal   # NOT state/deploy/<hash>/var
journalctl -D "$JDIR" --list-boots --no-pager
journalctl -D "$JDIR" --no-pager
```

The live `/var` for a running deployment is `state/os/default/var/` (shared across
deployments in the same stateroot). `state/deploy/<hash>/var/` is just an empty
bind-mount target — nothing is ever written there.

### `kex_exchange_identification: Connection reset` means nothing is listening

QEMU SLIRP `hostfwd` completes the host-side TCP handshake *before* connecting to
the guest, so when the guest port is closed the client gets an RST only after
sending its banner:

```
kex_exchange_identification: read: Connection reset by peer
```

This is **not** an sshd bug and **not** an sshd config problem — it is the
signature of "no listener in the guest". Do not go debugging sshd internals from
it. Two cheap disambiguations, both root-free:

- `info usernet` on the QEMU monitor lists the SLIRP connection table. If you see
  the guest doing NTP/mDNS from `10.0.2.15`, the guest is booted and networked and
  only that one port is closed.
- Sanity-check sshd itself in the container image, which takes seconds:
  `podman run -d -p 127.0.0.1:2401:22 --entrypoint /bin/sh <image> -c 'mkdir -p
  /var/empty /run/sshd; ssh-keygen -A; exec /usr/bin/sshd -D -e'` then ssh to it.

### Get a shell before switch-root

Add to the kernel command line (edit the loader entry on the EFI partition):

```
rd.break=switch-root
```

This triggers `breakpoint-pre-switch-root.service`, which drops a `/bin/sh` shell
on the console **without requiring any password**. At this point composefs is
already mounted at `/sysroot`.

To set a root password from this shell:

```sh
mount --bind /proc /sysroot/proc
mount --bind /dev  /sysroot/dev
mount --bind /sys  /sysroot/sys
chroot /sysroot passwd root
exit
```

### Unlock the emergency shell

When the system drops to emergency mode and sulogin refuses login ("root account
is locked"), add:

```
systemd.setenv=SYSTEMD_SULOGIN_FORCE=1
```

This bypasses the root password check in `sulogin`. Only affects the initramfs
emergency shell (sulogin), not the real system's login manager.

### Boot failure report

On initramfs failure, dracut writes a report to `/run/initramfs/rdsosreport.txt`
in the running initramfs. It contains the full journal from the failed boot.
Accessible only from a shell in the initramfs (e.g. via `rd.break` or emergency
shell).

### Graphical display vs serial console

`mise run boot-vm` muxes ttyS0, ttyS1 *and* the HMP monitor onto one stdio
chardev (`-chardev stdio,id=char0,mux=on,signal=off`, two `-serial chardev:char0`,
`-mon chardev=char0`), so the terminal shows systemd journal output, `Ctrl-A c`
toggles to the monitor and `Ctrl-A x` quits. The virtual consoles (tty1–tty9)
live on the `virtio-vga` device, *not* on serial — so a debug shell or prompt on
any tty other than ttyS0 is invisible there. Reaching it needs a graphical
backend, which a krytis host does not have (see the next § ) — fall back to HMP
`screendump`, which that muxed monitor already gives you with no extra socket.

### Emulating TPM 2.0 with QEMU

The dev stack ships `swtpm socket` and `swtpm_setup` alongside QEMU. Krytis tracks
`dev/libtpms.bst` and `dev/swtpm.bst` locally because freedesktop-sdk-extra 26.08.4
passes `--disable-hardening` to swtpm. Keep hardening enabled on updates.

For `iso-boot-live --tpm-socket`, pass the Unix control socket of a running
`swtpm socket --tpm2` process. Restart the emulator for each boot and reuse
the same state directory to preserve the guest TPM. Both tests
prefer host tools. `tpm-install-test` needs host QEMU and falls back to running
only swtpm in Fedora. `tpm-boot-test` runs the whole VM in Fedora if plain
OVMF, QEMU or the required emulator is missing. Its `--no-tpm` control skips
the emulator check. It still uses Podman to extract the UKI from the sealed image.

Set `TPM_TEST_IMAGE` to a Fedora image to exercise the container path even on
a host with swtpm. In either mode, `tpm-install-test` gives the installer private
disk and scratch paths so even a probe-only run leaves other tests' disks alone.

The probe and install are separate live boots. Pass the control socket through
`iso-e2e-test --tpm-socket` for the install too. The GUI probe runs unprivileged
and must report the TPM unusable (#1276). Fisherman validates the explicit TPM
recipe as root and needs to see a TPM there.

On Fedora 43 the legacy 2 MiB OVMF pair exposed a TPM to Linux but supplied
no EFI TPM event log. The stub did not measure the UKI. Prefer the matching
plain `OVMF_CODE_4M.qcow2` and `OVMF_VARS_4M.qcow2` files there. Both pflash
drives need `format=qcow2`. Krytis ships raw firmware instead.

In the sealed UKI test, look for `Extended PCR index 11 with 'enter-initrd'`.
Other pcrextend processes measure separators. A debug message about missing
`libcrypto.so.4` can precede a successful load of `libcrypto.so.3`. Keep kmsg
rate limiting off in this synthetic guest so the serial log captures the extension.

### `boot-vm` is headless on a krytis host — there is no window to type into

`elements/dev/qemu.bst` deliberately builds qemu with `--disable-gtk
--disable-sdl --disable-vnc --disable-spice --disable-curses`, so on krytis
itself:

```console
$ qemu-system-x86_64 -display help
Available display backend types:
none
dbus
```

`mise run boot-vm` used to pass `-display gtk` unconditionally and died with
`Parameter 'type' does not accept value 'gtk'` — it could never have worked on
this image. It now negotiates (`gtk` → `sdl` → `none`) and accepts
`--display <type>`, failing with the supported list instead of qemu's message.

**Consequence for test planning:** any verification needing *interactive* input
inside the guest — answering a VT prompt, using the greeter, typing a password —
is **not** achievable with `boot-vm` on a krytis host, and `boot-test` cannot do
it either (serial-only harness, and it boots a throwaway copy). Options:

| Need | Use |
|---|---|
| Automated boot verdict | `mise run boot-test` — copies the disk; unprivileged except `generate-disk` |
| State persisting across two boots (set up, reboot, re-check) | `mise run boot-vm` — boots the disk **in place**, no `-snapshot`, so writes survive |
| See what a VT is showing | HMP `screendump /tmp/x.ppm` (§ Screendump the console instead of guessing) |
| Send keys to a VT | HMP `sendkey ctrl-alt-f5`, then one key name per character — drops characters, so screendump after each batch |
| Genuinely interactive session | Real hardware, or rebuild `dev/qemu.bst` with `--enable-gtk` (reverses a deliberate decision — raise it first) |

Note `boot-vm`'s **fallback** path (no native qemu, `ghcr.io/qemus/qemu`) passes
`ARGUMENTS=-snapshot`, which *discards* writes. Any test relying on state
persisting across two boots silently passes for the wrong reason there.

### Interactive VM testing via GNOME Boxes

This is the way around the previous § on a krytis host: Boxes (and virt-manager)
are flatpaks shipping their *own* qemu/SPICE stack, so they are unaffected by
`dev/qemu.bst` disabling every display backend. Use them whenever a check needs
typing inside the guest — a VT prompt, the greeter, a password.

```shell
BOXES_IMG=~/.var/app/org.gnome.Boxes/data/gnome-boxes/images/krytis-vt.qcow2
mise run generate-disk --disk /var/tmp/krytis-vt.raw --size 15G   # needs sudo
mise run convert-to-qcow2 --disk /var/tmp/krytis-vt.raw --output "$BOXES_IMG"
# Boxes -> + -> Install from file -> $BOXES_IMG
```

Verified end to end (2026-08-06, image `25.08.202608061924`): reaches the noctalia
greeter on vt1, the wizard prompts on tty5, `homectl firstboot` creates the account
(`Successfully created account 'tester'.`), the account lands in `wheel`
(`uid=60253(tester) gid=60253 groups=…,997(wheel)`), a text-console login on
kmscon's tty2 decrypts the home, and `/etc/skel` is copied in full — all seven
`.config/niri/*.kdl` files the image shipped then (niri was removed in #1567) — confirming `homectl`'s `--skel=` really does default
to `/etc/skel/`. Note the uid is inside systemd-homed's **60001-60513** range, not
the conventional 1000-60000.

**Boxes cannot send `Ctrl+Alt+Fn` into the guest, and this is the trap.** The host
compositor and logind claim those combinations for host VT switching, and Boxes has
no "Send Key" menu to forward them (virt-manager does). Pressing `Ctrl+Alt+F5` in
the Boxes window switches *your* VT, not the guest's — the guest never sees it, the
wizard sits unanswered on tty5, and it looks exactly like first-boot user creation
is broken. Drive VT switches from the host side instead:

```shell
V() { flatpak run --command=virsh org.gnome.Boxes -c qemu:///session "$@"; }
V send-key <vm> --codeset linux KEY_LEFTCTRL KEY_LEFTALT KEY_F5   # the wizard
V send-key <vm> --codeset linux KEY_LEFTCTRL KEY_LEFTALT KEY_F2   # kmscon
V screenshot <vm> ~/shot.ppm && magick ~/shot.ppm ~/shot.png      # read the VT
```

`send-key` types too — one `KEY_*` per character — and proved reliable here (a
12-character password entered twice, no drops), but screenshot after each batch
rather than trusting it. Two further gotchas:

- `virsh screenshot` fails with `no surface` once the guest console blanks, and a
  keypress does not reliably wake it; switching VT forces a repaint.
- After the wizard exits there is **no getty on tty5** (`NAutoVTs=4`, see
  `docs/skills/bst.md` § Keep `NAutoVTs` aligned…), so to get a shell in the guest
  switch to kmscon on tty2-4 and log in as the account just created.

**Put the qcow2 under `$HOME`, not `/var/tmp`.** Boxes is granted
`filesystems=host`, which sounds like `/var/tmp` works — it does not. Flatpak's
`host` does **not** bind the host's `/var`, so the sandbox has its own empty
`/var/tmp` and cannot see the file at that path at all:

```console
$ flatpak run --command=sh org.gnome.Boxes -c 'ls /var/tmp'   # empty
```

Boxes' file chooser then exports the file through the **XDG document portal** as
the only way to reach it, and the VM dies before firmware with:

```
Failed to get "consistent read" lock: Input/output error
Is another process using the image [/run/user/1000/doc/…/krytis-vt.qcow2]?
```

That message is misleading — nothing else has the image. `/run/user/$UID/doc` is
`fuse.portal`, qemu locks images with `F_OFD_SETLK`, and FUSE does not implement
it, so the lock attempt returns `EIO`. Reproducible with no VM involved:

```console
$ qemu-io -c quit -f qcow2 /run/user/1000/doc/…/krytis-vt.qcow2
qemu-io: can't open device …: Failed to get "consistent read" lock: Input/output error
$ qemu-io -c quit -f qcow2 /var/tmp/krytis-vt.qcow2     # clean
```

`$HOME` *is* bound into the sandbox (that is where Boxes keeps its own nvram), so
write there in the first place — `mise run convert-to-qcow2` warns when the
output is outside `$HOME`:

```shell
mise run convert-to-qcow2 --disk /var/tmp/krytis-vt.raw \
    --output ~/.var/app/org.gnome.Boxes/data/gnome-boxes/images/krytis-vt.qcow2
```

`$HOME` and `/var/tmp` are the same btrfs, so `cp --reflink=auto` moves an
already-converted image across for free. To repoint an existing VM, edit
`<source file=…>` via the flatpak's own virsh — Boxes ships one at `/app/bin`:

```shell
V() { flatpak run --command=virsh org.gnome.Boxes -c qemu:///session "$@"; }
V dumpxml <vm> > ~/vm.xml     # NB: write to $HOME; the flatpak has its own /tmp
V define ~/vm.xml
V start <vm>
```

Two more things:

- **Firmware is fine unattended.** Boxes selected `firmware="efi"` with
  `secure-boot` on and `enrolled-keys` off — setup mode, so an unsealed image
  boots, and krytis's `secure-boot-enroll.service` only appends
  `secure-boot-enroll manual` to `loader.conf`; it enrols nothing by itself.
- **Boxes may hold an older copy** of the image depending on how it was added, so
  "the change I just rebuilt isn't there" usually means the VM still points at a
  previous file. Check `<source file=…>` before re-testing.

`virsh screenshot <vm> ~/shot.ppm` (then `magick ~/shot.ppm ~/shot.png`) reads
the display without touching the guest — **but not on a Boxes VM.** Boxes gives
its machines `<video><model type='virtio'/></video>`, and qemu's `screendump`
cannot dump a virtio-gpu surface:

```
error: internal error: unable to execute QEMU command 'screendump': no surface
```

That error is a device limitation, not a hung or blanked guest — it persists
after a wake keystroke and regardless of which VT is showing. `screenshot` is
therefore only useful for the `boot-vm`/`boot-test` VMs, which use a dumpable
model. On a Boxes VM, look at the window.

`virsh console` is not a fallback here either: routed through the Boxes flatpak
it dies with `Couldn't create lock file for device '/dev/pts/N' in path
'/var/lock/…': No such file or directory`, and `/var/lock` cannot be created
inside the sandbox. The serial pty belongs to the sandbox's devpts, so it is not
reachable from the host by path either.

#### Boxes cannot send Ctrl+Alt+F5, so the first-boot wizard is unreachable

Boxes' **Send Key** menu offers a fixed subset — Ctrl+Alt+F1/F2/F3/F6/F7/F9 —
with **no F4, F5 or F8**, and the host compositor swallows the real key press.
krytis's first-boot setup wizard runs on **tty5**
(`config/systemd-firstboot.bst`, `TTYPath=/dev/tty5`; see
`docs/design/first-boot-setup.md`), so on a fresh image the wizard is running and
waiting and there is no way in the UI to type into it.

Inject the keystroke through libvirt instead:

```shell
mise run boxes-vt --vt 5              # auto-detects the only running domain
mise run boxes-vt --vm krytis-vt --vt 5
mise run boxes-vt --list              # which domains exist / are running
```

The task prefers a host `virsh` and falls back to the one bundled in the Boxes
flatpak, so it needs no libvirt install on a krytis host. Equivalent by hand:

```shell
V send-key <vm> --codeset linux --holdtime 100 KEY_LEFTCTRL KEY_LEFTALT KEY_F5
```

`send-key` validates the keycodes before it checks domain state, so
`Requested operation is not valid: domain is not running` means the invocation
was correct and the VM simply is not up.

`convert-to-qcow2` refuses to overwrite an existing output without `--force`,
precisely because a stale qcow2 boots old content that looks current.

## `podman save` Must Use `--format oci-archive` for bootc

When transferring an image between rootless and rootful podman stores for `bootc install to-disk`, always use:

```bash
podman save --format oci-archive <image> | sudo podman load
```

The default `docker-archive` format converts OCI layer media types from `application/vnd.oci.image.layer.v1.tar+gzip` to the Docker equivalent. When bootc processes the image with `--composefs-backend`, the Docker media type causes composefs stream name resolution to return an empty string:

```
Invalid splitstream content type
```

`--format oci-archive` preserves the OCI media types and resolves this.

## `bootc switch` from a UKI-booted (sealed) system to a non-UKI image fails: "Found NonEFI config"

**Reproduced live on real hardware, 2026-09-10.** `sudo bootc switch --transport
containers-storage localhost/krytis:latest` on a machine booted from the sealed image
failed:

```
error: Switching: Composefs Switching: Performing Upgrade Operation: Setting up BLS boot: Found NonEFI config
```

**Root cause: boot-entry shape mismatch, not signing/measurement per se.**
`localhost/krytis:latest` (from `mise build`) has no UKI at all — see § `podman save`
above's neighbor, and `docs/skills/secure-boot.md`: "no signed systemd-boot and no UKI
at all (`/boot/EFI/Linux/krytis.efi` exists only in the sealed image)". It needs a
traditional kernel+initrd+options (BLS Type #1) entry. A UKI-booted system's *existing*
entries are UKI-only (Type #2, no separate mutable options line). `bootc`'s "Setting up
BLS boot" step, inspecting the current ESP layout while performing the switch, finds
that shape where it expects the traditional one, doesn't recognize it, and bails. This
is the same underlying class of problem `docs/skills/secure-boot.md`'s § *A sealed UKI's
frozen cmdline breaks every installer that expects to inject kargs* already documents for
a different symptom (#473) — anything that assumes a mutable, separately-editable BLS
entry breaks against a UKI, including switching away from one to a non-UKI image.

**Ruled out along the way:** the ESP not being mounted on the machine at the time
(`bootctl status`: "Couldn't find EFI system partition"; `boot.mount`/`boot.automount`
units `not-found`) looked like a strong candidate but isn't the cause here — confirmed
`LoaderDevicePartUUID` correctly identifies the ESP partition (`udevadm info` on the
partition matches exactly), ruling out a missing/wrong EFI variable. Why the ESP stays
unmounted was answered later, by #1328: on a LUKS root, gpt-auto-generator follows
`/run/systemd/volatile-root` to the dm-crypt mapping, finds no GPT there, and generates
no ESP mount. A plain root gets `boot.mount`. bootc mounts the ESP itself when it writes
a UKI, so this does not block `bootc switch`/`upgrade`. It did stop
`systemd-boot-update.service` from ever refreshing the loader, until
`config/esp-automount.bst` started generating the mount for LUKS roots. See
`docs/skills/secure-boot.md` § The ESP's systemd-boot is updated by systemd, not bootc.

**Fix: switch to an image with the same boot-entry shape as what's currently running.**
`mise run switch-local` automates this — detects UKI-booted via `bootctl status`'s
`Measured UKI: yes` line (derived from EFI variables set by systemd-stub at boot, unlike
checking for `/boot/EFI/Linux/*.efi` on a *candidate image*, which is what `generate-disk`
does via `podman run`) and seals first (`mise run seal-uki` →
`localhost/krytis:sealed`, itself UKI-only). A non-UKI-booted system uses `:latest`.

Two details are load-bearing (#1585):

- Capture `bootctl status` before grepping it, with its exit status tolerated. On the
  ThinkPad it prints `Measured UKI: yes` but exits 1 because some ESP files are unreadable
  without root. Under `set -o pipefail`, the direct `bootctl status | grep` pipeline
  therefore selected `:latest` despite the matching line and hit `Found NonEFI config`.
- After copying the image into the root store, inspect bootc's tracked image reference.
  Its JSON stores `image: localhost/krytis:sealed` and `transport: containers-storage`
  separately; compare the image field to the task's `IMAGE`. If it already matches,
  `bootc switch` only says `Image specification is unchanged` and stages nothing, so use
  `bootc upgrade` to resolve the updated local tag. Use `bootc switch` only when changing
  the reference.

`--reuse-sealed` is an explicit recovery/resume control, not the normal build path. Use it
only after `mise run seal-uki` already completed its composefs verification for the current
`localhost/krytis:latest` (for example, when a later root-store copy or staging step failed).
It still requires the `localhost/krytis:sealed` tag to exist, but deliberately does not
claim that an arbitrary old tag matches the current input; the operator owns that assertion.

## A second staged update breaks bootc until the orphan is removed

**Hit on real hardware, 2026-10-13, bootc 1.17.1, composefs backend, sealed UKI.**
Upstream bug [bootc-dev/bootc#2422](https://github.com/bootc-dev/bootc/issues/2422),
fixed for this trigger in v1.17.5 (see the end of this section). A comment there from
2026-10-09 reports the same trigger on bootc 1.17.1. krytis tracked it in #1232.

**Trigger:** staging an update while another one is still staged (not yet rebooted
into). On 2026-10-13, `starlit-update.service` staged `5d1be652…` at 08:40, and a
manual `sudo bootc update` staged a newer `:sealed` (`f9e6862c…`) at 10:25. The second
run's GC deleted the first deployment's `streams/oci-manifest-sha256:…` but left
`/sysroot/state/deploy/5d1be652…` in place, and a boot entry kept pointing at it.

**Symptom:** every later `bootc status`/`upgrade`/`switch` fails with:

```
error: Status: Getting composefs deployment status: … Reading image info for deployment
5d1be652…: Opening OCI image for manifest sha256:26d6bea6…: Opening stream
'oci-manifest-sha256:26d6bea6…': Opening ref 'streams/oci-manifest-sha256:26d6bea6…':
No such file or directory (os error 2)
```

The damaging case is `bootc-finalize-staged.service` at shutdown, which runs the same
status code: it failed at 10:33:49 (`journalctl -b -1 -u bootc-finalize-staged`), so
the staged boot entry was never written, and the reboot came back up on the **old**
deployment with no error on screen. Seeing an image older than the one you upgraded to
(compare `KRYTIS_COMMIT` in `/usr/lib/os-release` with what you expected) is how this
usually surfaces. Since 2026-11-04 `KRYTIS_COMMIT` names the last commit that changed
the image, not the HEAD it was built from. Compare it with `git log -1 --first-parent
<ref> -- <inputs>` (the path list is in `mise/tasks/generate-image-version`), not with
`<ref>` itself.

**Recovery:** move the orphaned state dir aside. bootc 1.17.1's composefs status
(`crates/lib/src/bootc_composefs/status.rs`) skips a boot entry whose origin file is
missing, logging "No origin file for deployment" instead of failing. The #2422
maintainer's suggested fix is the same, using `rm`:

```bash
sudo unshare -m -- sh -c 'mount -o remount,rw /sysroot && \
  mv /sysroot/state/deploy/<orphan-verity> /var/tmp/orphan-<short>'
sudo bootc status    # works again
sudo bootc upgrade   # re-stage, then reboot
```

The orphan is the deployment named in the error. **Check before you reboot:**
`systemctl is-active bootc-finalize-staged.service` must report `active`. The staged
marker lives in `/run/composefs/staged-deployment` (tmpfs), so a deployment that
failed to finalize is no longer "staged" after the reboot. Re-run `bootc upgrade` to
stage it again.

**Fixed in bootc v1.17.5** by [bootc-dev/bootc#2630](https://github.com/bootc-dev/bootc/pull/2630),
which clears the staged boot entries before writing new ones. It doesn't mention #2422,
which is still open as of 2026-12-23. Checked on 2026-12-23 in two Secure Boot VMs made from
the same sealed install, each staging two different versions with `bootc switch` and no
reboot in between:

| Running bootc | Reboot after the second staging | `bootc status` afterwards | First staged deployment |
|---|---|---|---|
| 1.17.7 | into the second image, `running`, no failed units | works | gone from `/sysroot/state/deploy` |
| 1.17.4 | back into the old image, `bootc-finalize-staged` failed | fails with the error above | still there |

So `starlit-update.service` runs `bootc upgrade` directly again. From #1230 to #1232 a
wrapper skipped the upgrade while an update was staged. A machine still *running* v1.17.4 or
older has the bug until it reboots into a newer image, and one that already broke needs the
recovery above.

## dracut files belong in the bootc element, not initramfs element

*Source: zirconium-hawaii `928fdf8` — `fix(initramfs): put dracut files into bootc element`*

Non-obvious placement rule from zirconium-hawaii: dracut files go in the `bootc.bst` element, not `initramfs.bst`. Krytis's current layout puts dracut config in `core/initramfs.bst` (the bootc dracut module fix documented above), which works for our case — but if adding additional dracut files specific to bootc behavior, place them in the bootc element to match the convention.

## Temporary root password for VM testing

The `Containerfile` has a commented line for setting a debug root password:

```dockerfile
# Uncomment to set a temporary root password for VM login during debugging.
# Remove before shipping — not for production use.
# RUN echo 'root:krytis' | chpasswd
```

After uncommenting: `mise run lint && mise run generate-disk`.

## Two install paths, two tests: `boot-test` vs `iso-install-test`

`mise run boot-test` installs with `bootc install to-disk --via-loopback` straight
from a local image. That is *not* how a user installs Krytis, and it exercises
none of the ISO machinery: no `/OCI` payload layout, no `media-input.json`
receipt, no live installer, no `recipe.json`, no `targetImgref`. `mise run iso-install-test` boots the live ISO
in QEMU and drives fisherman over SSH, which is the real path — so it is the only
test that can catch a broken payload embed, a recipe that does not match the receipt, or an imgref that
sends the installed system to the wrong upgrade stream.

| Command | Exercises |
|---|---|
| `mise run boot-test` | image → disk (`bootc install to-disk`), boot, health |
| `mise run boot-test --secure` | the same under enforcement, signed image |
| `mise run iso-install-test` | ISO → live session → fisherman → disk, boot |
| `mise run iso-install-test --secure` | as above, installed disk under enforcement |
| `mise run iso-install-test --secure --expect-fail` | enforcement refuses an unsigned install |
| `mise run luks-install-test` | ISO → fisherman → **encrypted** disk, boot, answer the passphrase; asserts the root partition carries the Discoverable Partitions GUID |
| `mise run tpm-install-test` | First boots the live ISO with swtpm and **fails** if the installer's probe would offer TPM2 enrollment (#1276; `--probe-only` stops there). Then ISO → fisherman with the GUI's former TPM default (`tpm2-luks-passphrase`) → encrypted disk, and **two** boots of the same disk against one swtpm state; reports whether fisherman's first-boot TPM2 enrollment ran and whether boot 2 unlocked without a prompt. That half reports by default; `--expect <outcome>` makes it a gate, `--reuse-disk` skips the install |
| `mise run luks-boot-test` | synthetic LUKS2 disk + real UKI — the boot half, no installer |

Two things about the ISO variants that are easy to get wrong:

**The two phases need different firmware.** The live ISO is deliberately unsigned
(#371 Design Gate: signing it would not make it bootable under stock Secure Boot
anyway, since the firmware does not trust krytis's keys until an install has
enrolled them). So phase 1 boots the ISO with **plain** OVMF and only phase 2, the
installed disk, boots with `.ovmf-vars-secure.fd` and enforcement. Running phase 1
under enforcement is a guaranteed false negative, not a stricter test. `--secure`
therefore means "enforce on the installed disk", and dropping it gives the
"a sealed payload is still a valid ordinary image" case — which is a real
acceptance criterion, not a lesser variant.

**It needs a `--debug` ISO.** sshd is disabled in the live session unless the ISO
was built with `mise run build-iso --debug`, and the install is driven over SSH.
`--debug` becomes `DEBUG=1` in `live/src/configure-live-krytis.sh`, which is what
sets `liveuser`'s password to `live`, symlinks `sshd.service` into
`multi-user.target.wants`, and writes `/etc/ssh/sshd_config.d/05-live-debug.conf`
to lift krytis's pubkey-only sshd policy for the live session only (see
docs/skills/pam.md). Without it the run dies ~2 minutes in with
`kex_exchange_identification: Connection reset by peer`, or on a readiness probe
that keeps getting `Permission denied (publickey)` — both read like a network
fault. So `iso-install-test` and `luks-install-test` pre-flight the ISO rather
than wait for that: they locate the squashfs with `scripts/iso-squashfs-offset.py`
and `unsquashfs -offset … -cat` the drop-in straight out of the image, failing in
seconds with "built without `--debug`" when it is absent.

**The QEMU/fisherman orchestration is all in-repo.** `mise/tasks/iso-e2e-test`
owns the run and numbers its four phases: `iso-boot-live` boots the ISO under
plain OVMF and waits for a serial readiness marker (`KRYTIS_LIVE_READY`) *and*
then a real SSH login; `scripts/iso-install-fisherman.sh` writes the recipe,
uploads it, and runs `fisherman` over SSH;
`iso-boot-installed` boots the resulting disk (adding `q35,smm=on` and
`-global driver=cfi.pflash01,property=secure,value=on` under `--secure`); and
`iso-verify-boot` reads the verdict off the serial log.

`iso-install-test` and `luks-install-test` run only the first half —
`iso-e2e-test --install-only`, which stops after the install and leaves
`/var/tmp/krytis-install.img` in place — and then delegate the verdict to
`boot-test --reuse-disk`, because `iso-verify-boot` waits for
`Reached target … Graphical` on serial and a sealed system can never print it
(§ A sealed image's console goes to tty0 … below). Both still check every
prerequisite — ISO present, `.ovmf-vars-secure.fd` present under `--secure`, qemu
present, the `--debug` drop-in present, `sfdisk` for the LUKS gate — *before* the
tens-of-minutes run starts, and every enrolled varstore is copied to scratch
before boot (`iso-boot-installed --ovmf-vars-override`, and `boot-test` for the
delegated verdict), so an enforcing boot never writes back to
`.ovmf-vars-secure.fd`.

## A sealed image's console goes to tty0, so an interactive prompt is invisible on serial

Cost two 16-minute gate runs while building `luks-install-test`. The gate reported
*"no LUKS passphrase prompt ever appeared"* against a system that was prompting
perfectly well.

With a VGA device present — and `-display none` still creates one — the kernel's
default console is `tty0`. A sealed UKI's cmdline is signed and cannot be edited, so
`console=ttyS0` is not in it, and the serial log therefore ends at the firmware's own
last line:

```
BdsDxe: starting Boot0002 "UEFI Misc Device" from PciRoot(0x0)/Pci(0x2,0x0)
```

which is a *healthy* boot, not a hang. It used to end two lines later, at
`systemd-boot@…` and `systemd-stub@…` — those were EFI_DEBUG output and are gone
from the shipped image; see
[`docs/skills/secure-boot.md`](secure-boot.md) § The systemd-boot@ serial banner is
a debug artefact. The prompt was written to a framebuffer nobody was reading.
**Absence of expected output on serial is not evidence of absence** — the same trap
`iso-install-test` documents for its verdict, met again one layer down.

**Fix: inject `console=ttyS0` through systemd-stub's SMBIOS cmdline-extra.** The stub
accepts additions when Secure Boot is *not* enforcing, and refuses them when it is —
which is the whole point of sealing, and means this technique and `--secure` are
mutually exclusive. `boot-test` rejects that flag combination up front rather than
running for six minutes to produce a harness artefact:

```bash
-smbios "type=11,value=io.systemd.stub.kernel-cmdline-extra=console=ttyS0"
```

plymouth stays enabled deliberately: `rd.plymouth=0` would make the prompt easier to
see and would stop testing plymouth's interaction with `systemd-ask-password`, which
is the thing that failed on hardware. The console agent prompts on `ttyS0` regardless.

### To *answer* a prompt, write to a socket chardev — not the emulated keyboard

`sendkey` over the HMP monitor reaches whatever owns tty0 (plymouth, possibly
mid-repaint), needs a QEMU key name per character, and drops characters. A socket
chardev with `logfile=` gives the same log on disk plus a writable channel to the
console the agent is actually reading:

```bash
-chardev socket,id=luksser,path=${WORKDIR}/serial.sock,server=on,wait=off,logfile=${WORKDIR}/serial.log
-serial chardev:luksser
```

**Throttle the write and hold the socket open afterwards.** A single `sendall()` then
`close()` delivered only the first 8 characters of a 14-character passphrase — the
guest echoed `********`, rejected it, and dropped to emergency mode. QEMU discards
whatever is still buffered for the guest when the client disconnects. One byte every
50 ms, then `\n`, then a 2 s sleep before closing: reliable on the first attempt. Same
class of bug as `monitor_cmd`'s deliberate sleep before `close()`.

## An in-guest probe cannot observe `is-system-running` — it is waiting on itself

Serial-console probes are injected as a unit pulled in by `multi-user.target`
(`Wants=`, via an SMBIOS `systemd.unit-dropin` credential — see `mise/tasks/upgrade-test`).
That makes the probe part of the **initial boot transaction**, and
`systemctl is-system-running` stays `starting` until that transaction drains. From
inside the probe it therefore never reads `running`:

```
===KRYTIS-UPGRADE phase=post===
state: starting                    # healthy system, impatient observer
```

`systemctl is-system-running --wait` is worse, not better: it blocks on a queue
containing its own job, so it deadlocks until something times out.

**Report from a transient unit instead.** `systemd-run --on-active=1s` creates the
job *after* the initial transaction, which is the same vantage point `boot-test`
gets by connecting over SSH once the guest is up:

```bash
cp "$0" /run/krytis-upgrade-report.sh
systemd-run --collect --unit=krytis-upgrade-report --on-active=1s \
    --property=StandardOutput=file:/dev/ttyS0 \
    --setenv=KRYTIS_REPORT=1 /bin/bash /run/krytis-upgrade-report.sh
```

Copy the script out of `/run/credentials/<unit>/` first — that mount goes away with
the unit that owns it. Bound the subsequent `--wait` with `timeout` so a genuinely
stuck boot still reports a state rather than hanging until the harness deadline.

Corollary for writing these assertions: an assertion is only as good as where it is
observed from. `boot-test` can assert `state: running` because it asks over SSH
after boot; anything asking from inside the boot has to either move its vantage
point or assert something else (`systemctl --failed` being empty is observable from
anywhere).
## Debian/Ubuntu ship no `*VARS*secboot*` — setup mode is the plain `OVMF_VARS_4M.fd`

Every QEMU task here resolves OVMF by walking a list of candidate paths, and those
paths are distro-specific. Ubuntu 24.04's `ovmf` package (2024.02-2) contains only:

```
OVMF_CODE_4M.fd   OVMF_CODE_4M.ms.fd   OVMF_CODE_4M.secboot.fd   OVMF_CODE_4M.snakeoil.fd
OVMF_VARS_4M.fd   OVMF_VARS_4M.ms.fd                             OVMF_VARS_4M.snakeoil.fd
```

Note the asymmetry: there is a **secboot CODE but no secboot VARS**. Fedora's
`OVMF_VARS_4M.secboot.fd` has no Debian equivalent — the setup-mode varstore is the
bare `OVMF_VARS_4M.fd`, paired with the secboot CODE. A candidate list written on a
Fedora or Arch box therefore finds nothing on a runner and the task dies with
"OVMF secboot vars template not found" before it does any work.

**Never paper over that by reaching for `OVMF_VARS_4M.ms.fd`.** It ships with
Microsoft's keys already enrolled, so the firmware is not in setup mode. Any test
whose premise is "watch the image enrol its own keys" silently stops testing
anything — the enrollment never happens because there is nothing to enrol into.

Verify a candidate is really pristine before trusting it:

```bash
virt-fw-vars --input /usr/share/OVMF/OVMF_VARS_4M.fd --print | grep -iE '^ *(PK|KEK|db)'
# no output = setup mode = correct for enroll-test
```

### …and its `OVMF_CODE` carries Microsoft CAs of its own

An empty varstore does not mean an empty `db` after boot: Ubuntu's
`OVMF_CODE_4M.secboot.fd` carries built-in default entries. Measured, with the same
sealed image booted under each firmware:

| krytis ships | Fedora/Arch firmware | Ubuntu firmware |
|---|---|---|
| two of Microsoft's five db CAs (before #464) | `db` 4353 — 3 certs, all ours | `db` 7348 — 5 certs |
| all five (#464 onward) | `db` 8891 — 6 certs, all ours | `db` **8891** — identical |

The two Ubuntu added were `Microsoft UEFI CA 2023` and `Microsoft Option ROM UEFI
CA 2023`, under owner GUID `77fa9abd-0359-4d32-bd60-28f4e78f784b` rather than the GUID
krytis generates — which is how you tell a firmware default from a shipped cert even
when it is the same certificate.

**Shipping all five closed that gap by accident and it is worth understanding why.**
Both of the firmware's extras are now in krytis's own `db`, and the result dedupes to
exactly ours: 8891 either way. Before #464 a CI run trusted two CAs a real machine did
not, so a negative test asserting some binary is *refused* could pass in CI for the
wrong reason. That specific hazard is gone — but do not rely on it, because the
firmware's contribution is still not ours to predict, and a different OEM ships
different defaults.

A `db` size or non-emptiness check is therefore still not evidence the image
contributed anything — a firmware can satisfy it alone. `enroll-test` asserts
`CN=Database Key` is present by name, and prints every db subject in its verdict:

```bash
virt-fw-vars --input vars.fd --extract-certs      # writes db-*.pem into CWD
openssl x509 -in db-….pem -noout -subject
```

Match that output loosely. OpenSSL renders the same subject differently across
versions *within* 3.x — `CN = Database Key` under 3.0.13 on the runners,
`CN=Database Key` under 3.5.7 on this workstation — so `grep 'CN=Database Key'`
would pass locally and fail the gate in CI. Use `CN *= *`. Display-only callers
(`scripts/parse-efi-auth.py`, `mise/tasks/fetch-microsoft-certs`) are unaffected;
only code that *matches* on a subject needs this.

### Resolve OVMF through `scripts/ovmf-paths.sh`, never inline

All six QEMU tasks used to carry their own candidate lists. They drifted, and the
drift stayed invisible until CI ran on a distro none of them covered. One resolver
now owns it (#458) — source it and call one of four functions:

```bash
. scripts/ovmf-paths.sh
OVMF_CODE=$(ovmf_code_secboot)    || exit 1   # firmware that enforces signatures
OVMF_CODE=$(ovmf_code_plain)      || exit 1   # firmware that does not
VARS=$(ovmf_vars_pristine)        || exit 1   # SETUP MODE — no PK, guest enrols its own
VARS=$(ovmf_vars_plain)           || exit 1   # non-Secure-Boot varstore
```

They are four functions rather than two with a flag because mixing up *pristine* and
*enrolled* is a silent hollow test, not a crash. `ovmf_vars_pristine` refuses a
varstore that already has a Platform Key, so the `.ms.fd` substitution cannot happen
by accident.

Two constraints to preserve when editing the lists:

- **Keep the CODE and VARS lists in the same distro order.** They are a matched pair
  whose sizes must sum to 2MB or 4MB; drawing CODE from one distro's directory and
  VARS from another's can straddle the 2M/4M split, and the symptom is a firmware
  that emits no serial output at all rather than an error (#414).
- **`.fd` before `.qcow2`.** Every caller passes `format=raw`, which silently
  misreads a qcow2; the resolver warns if only a qcow2 is available.

## Pick the SSH forward port at launch, through `scripts/qemu-hostfwd.sh`

VM tasks run side by side: two sessions each running `mise run boot-test`, or a
boot-test next to `oomd-test`. Each starts its port search at a fixed number (2299,
2322, 2342). `boot-test` used to pick its port at startup and bind it only when QEMU
launched, after `generate-disk`, about 14 minutes later. A second boot-test starting
in that window probed the same port, found it free and took it first. The first run's
QEMU then died with `Could not set up host forwarding rule 'tcp:127.0.0.1:2299-:22'`,
and its `EXIT` trap deleted a disk that had cost a sudo install (#1373).

A probe can never reserve a port, so moving it next to the launch narrows the window
but doesn't close it. The helper does both: it probes right before calling QEMU, and
relaunches on the next free port when QEMU loses the bind anyway. Wrap the QEMU
command in a function that reads `${SSH_PORT}`:

```bash
launch_qemu() { qemu-system-x86_64 … -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:${SSH_PORT}-:22" … -daemonize -pidfile "${WORKDIR}/qemu.pid"; }
. scripts/qemu-hostfwd.sh
qemu_launch_hostfwd 2299 launch_qemu   # sets SSH_PORT
```

- **It relies on `-daemonize`.** A daemonized QEMU exits non-zero, with the error on
  stderr, when the forward can't bind. Without `-daemonize` the failure shows up only
  as an SSH timeout minutes later. Only that error triggers a retry; any other launch
  failure is returned at once.
- **Match the port exactly.** The old probe, `ss -tunalp | grep -q ":${SSH_PORT}"`,
  was a substring match, so a listener on `:22990` made 2299 count as busy.
  `hostfwd_port_free` runs `ss -Htln "sport = :<port>"`, which matches the port on any
  address.
- **Retry costs nothing in WORKDIR.** QEMU unlinks a stale unix socket before binding
  its `-monitor`/serial sockets, and a successful launch overwrites the pidfile, so the
  second attempt starts clean. Verified 2026-10-21 by having the launch function grab
  its own port before the first QEMU start: QEMU failed on 2299, the helper relaunched
  it on 2300, and `ss` showed QEMU holding 2300.
- `tpm-install-test` uses only `hostfwd_port_free`: it already probes right before
  each launch, and a relaunch would also have to restart its swtpm.

## Guest-side probes run uutils coreutils: write them for it, or use python3

A command sent into a booted krytis guest over SSH runs the image's coreutils, which is
uutils (`core/uutils-coreutils.bst`), not GNU. GNU-only flags fail there even though the same
line works on a GNU dev host. #1646's `homed-discard-test` lost a run to
`df -m --output=avail /var/home`: the guest's `df` printed
`error: unexpected argument '-m' found`, the free-space value came back empty, and the check
compared an empty string. `stat`, `sync`, `sha256sum`, `mktemp`, `seq` and `dd` are also
uutils on the image.

For numbers a test depends on, use the guest's `python3` (the image ships it) instead of
parsing coreutils output:

```sh
ROOT "python3 -c 'import os; s = os.statvfs(\"/var/home\"); print(s.f_bavail * s.f_frsize >> 20)'"
```

A larger guest probe can be copied in as a whole script: `ROOT 'cat > /run/x && chmod +x /run/x' < local-script`.
`homed-discard-test` does this with `mise/tasks/homed-image-check`, so the same extent-tree
reader runs on the host and in the guest.
