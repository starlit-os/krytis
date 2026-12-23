# FIDO2 Skills

## One key, four enrollments — know which consumer you are talking to

A single security key has to be enrolled separately for each consumer, because each uses its own relying-party ID and its own credential store. Enrolling one does nothing for the others:

| Consumer | Enrolled by | rp_id / origin | Stored in |
|---|---|---|---|
| LUKS boot unlock | `mise fido2:enroll-luks` → `systemd-cryptenroll --fido2-device=auto` | `io.systemd.cryptsetup` | LUKS2 header token slot |
| sudo / polkit / non-homed login | `mise fido2:enroll` → `pamu2fcfg` | `pam://$(hostname)` | `~/.config/Yubico/u2f_keys` |
| git commit / tag signing | `mise fido2:enroll-signing` → `ssh-keygen -t ed25519-sk -O resident` | `ssh:Signing` | token resident slot + `~/.ssh/id_ed25519_sk_rk_Signing{,.pub}` |
| remote host SSH login (e.g. a VPS) | `ssh-keygen -t ed25519-sk -O resident` (manual, no mise task) | `ssh:<HostName>` | token resident slot + `~/.ssh/id_ed25519_sk_rk_<HostName>{,.pub}` |

**Row 2 reaches polkit only because of a drop-in.** polkit ≥ 127 runs its PAM conversation inside a systemd sandbox that hides `/dev/hidraw*` and `/var/home` from `pam_u2f`, so the enrolled key is unreachable at a polkit prompt (and therefore for `run0`, `pkexec` and GUI privilege prompts) and the stack silently falls through to a password. `elements/config/polkit-agent-sandbox.bst` relaxes exactly those two options (#871) — see `docs/skills/pam.md` § polkit's sandboxed PAM helper. `sudo` never went through that helper and was unaffected.

**A fifth row — systemd-homed login (`homectl update <user> --fido2-device=auto`, rp_id `io.systemd.home`) — existed from #411 and was retired by #759/#532.** systemd-homed always tries an enrolled login credential first and prompts for its PIN before ever checking the key is plugged in (the PIN requirement comes from static enrollment metadata, checked before any libfido2 device enumeration — see `docs/skills/pam.md` § #759/#532), and a successful FIDO2-only homed login skips `pam_unix` entirely, leaving the login keyring's `PAM_AUTHTOK` unset and the collection locked. `mise fido2:enroll` no longer creates this credential and actively removes any it finds on a homed user's record. **A homed user's login is password-only now, full stop** — pam_u2f still ca…

`mise fido2:enroll` detects a homed user only to decide whether to run the cleanup step above; both homed and classic users get the same single pam_u2f enrollment afterward. `mise fido2:enroll-signing` (#678) covers the signing row — see below. Unlike the other two image-side tasks, it is a **repo dev task** (`mise/tasks/fido2/enroll-signing`, run from a krytis checkout on a contributor's own machine), not image content: it writes to the invoking user's own global git config, which has no meaning on a deployed OS image the way LUKS/pam_u2f enrollment does. Detection is auth-free — `homectl list` maps to the `ListHomes` D-Bus method, which has no polkit action, so it never prompts:

```bash
homectl list --json=short 2>/dev/null | jq -e --arg u "$1" 'any(.[]; .name == $u)' >/dev/null
```

`homectl list`'s JSON keys come from `table_new("name", "uid", "gid", "state", "realname", "home", "shell")` in `homectl.c:list_homes` — `.name`, not `.userName`. `homectl inspect --json=short <user>` dumps one record at top level, so the stale-credential count for the cleanup check is `(.fido2HmacCredential // []) | length`.

Why homed login and pam_u2f were architecturally split in the first place, even though krytis no longer uses the homed side: homed derives the home area's LUKS/fscrypt passphrase from the token's `hmac-secret` output, so only homed can consume that credential — and the pam_u2f authfile lives inside the home it would have to unlock. See `docs/skills/pam.md` § systemd-homed users.

**`homectl update --fido2-device=` needs no admin auth for your own account** (`org.freedesktop.home1.update-home-by-owner` is `allow_active=yes`). A non-empty value *does* imply `--and-change-password` (prompts for the account password before the key PIN and touch, since it re-keys the LUKS/fscrypt slots) and **replaces** any existing enrollment: `parse_fido2_device_field()` drops `fido2HmacCredential`/`fido2HmacSalt` first regardless of the value given, then only re-adds them if the value is non-empty. That drop-first behavior is also the **removal** syntax — `--fido2-device=` with nothing after the `=` drops the credential and adds nothing back, and since `arg_fido2_device` ends up empty, `and_change_password` is never set, so removal prompts for nothing at all. This is what the enroll script's cleanup step relies on.

**Do not tell users to run `ykman` — it is not in the image.** Set a PIN with `fido2-token -S <device>` (libfido2, which is present).

## Signing git commits with the same key — a third consumer

`mise fido2:enroll-signing` (#678, `mise/tasks/fido2/enroll-signing`) does everything below in one idempotent run: generates the credential if it doesn't already exist locally, points global git config at it, and appends it to `~/.ssh/allowed_signers`. It's a repo dev task, not image content — see the table note above. Read on for what it does and why, needed when troubleshooting the task itself or setting this up somewhere the task doesn't reach.

Git's SSH signing backend (`gpg.format = ssh`) drives an `ed25519-sk` key directly, so every commit carries a hardware-backed signature gated on a physical touch. Enroll it as its own credential — the pam_u2f and LUKS credentials answer to different rp_ids and are not reachable from `ssh-keygen`.

```bash
ssh-keygen -t ed25519-sk -O resident -O application=ssh:Signing \
  -C ssh:Signing -N "" -f ~/.ssh/id_ed25519_sk_rk_Signing
```

Workstation naming convention: the file `id_ed25519_sk_rk_<Name>` pairs with `-O application=ssh:<Name>`. `-O resident` stores the credential in a token slot, so `ssh-keygen -K` re-derives the pair on any other machine — check free slots with `fido2-token -I <dev> | grep 'remaining rk'`. `-N ""` is correct rather than lazy: the `_sk_` private file holds only a credential handle, no secret material.

Omit `-O verify-required` unless you want a PIN prompt on *every* signature. Touch-only still means one tap per commit, and `git rebase -i` re-signs every rewritten commit — an 8-commit rebase is 8 taps.

```bash
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519_sk_rk_Signing   # handle file, NOT .pub
git config --global gpg.ssh.allowedSignersFile ~/.ssh/allowed_signers
git config --global commit.gpgsign true
git config --global tag.gpgsign true
```

`~/.ssh/allowed_signers` takes comma-separated principals on a single key line:

```
me@example.com,20535390+kitten-lily@users.noreply.github.com namespaces="git" sk-ssh-ed25519@openssh.com AAAA…
```

`git verify-commit` only exercises whichever email you happened to commit with, so prove the rest resolve against the same signature instead of assuming:

```bash
ssh-keygen -Y find-principals -f ~/.ssh/allowed_signers -s <sigfile>
```

### An agent cannot type the FIDO2 PIN for you

`ssh-keygen -O resident` prompts for the token PIN, and on krytis that prompt cannot be delegated: nothing points `SSH_ASKPASS` at anything usable. The image does contain one askpass binary — `/usr/libexec/gcr4-ssh-askpass`, pulled in with gcr-4 by `desktop/noctalia.bst` — but it is not on `PATH`, nothing in the tree exports `SSH_ASKPASS`, and `ssh-keygen` will not find it on its own. There is no GUI dialog to pop, so an agent driving the command over a PTY just holds the prompt open until it times out. Enrollment is a human-at-the-terminal step — script around it, not through it. This is the same constraint that makes `mise fido2:enroll` and `fido2:enroll-luks` interactive by design.

**The human can type it into the agent's PTY, though.** When the harness forwards console
input to a command the agent runs with a PTY, the agent can run `ssh-keygen -O resident`
itself and the human types the PIN and touches the key in that console. That is how
`ssh:BenchOnecomL` was generated on 2026-10-07 (#1126). Without a PTY, or without forwarded
input, it is back to the human running the command at their own terminal.

### Point `user.signingkey` at the handle file, not the `.pub` — gcr's agent cannot sign

The desktop session's agent is gcr's — `/usr/libexec/gcr-ssh-agent` with its own `gcr-ssh-agent.socket`, from gcr-4 (`sdk/gcr.bst`, reaching the image transitively via `desktop/noctalia.bst`), listening on `/run/user/1000/gcr/ssh`. It is **not** gnome-keyring's; this entry said so when first written (#677, 2026-09-01) and was already wrong then — gnome-keyring left the image with #594's oo7 swap two weeks earlier, and the `gcr/ssh` path names its real owner. The behaviour below is gcr's and is unaffected. It auto-loads new `~/.ssh` sk keys with no `ssh-add` — a freshly generated `ssh:Signing` shows up in `ssh-add -l` straight away. **Do not trust that listing.** gcr advertises `sk-ssh-ed25519` keys it cannot actually use: signing through it succeeds sometimes and then fails, instantly and without touching the token, with

```
Couldn't sign message (signer): agent refused operation?
fatal: failed to write commit object
```

Tell them apart by timing. A genuine hardware signature takes seconds of wall time because it is waiting for your finger; a refusal returns in ~0.2s and the key never blinks.

The fix is to name the private handle file, dropping the `.pub`. `ssh-keygen -Y sign` then performs the FIDO2 assertion itself via libfido2 and never consults the agent. Nothing is lost by doing so: the `_sk_` file holds only a credential handle, so it is not a secret, and this is the configuration to use from the start rather than after the first mysterious failure. Confirm the direct path independently of git with:

```bash
env -u SSH_AUTH_SOCK ssh-keygen -Y sign -n git -f ~/.ssh/id_ed25519_sk_rk_Signing <file>
```

For getting GitHub to render such a commit as **Verified**, see `docs/skills/workflow.md` § Getting a Commit Signature to Show "Verified" on GitHub.

## Remote host SSH login with a resident key — same convention, different failure modes

Same mechanism as the signing row, pointed at a new host instead of git: generate with
the same command, naming the credential after the host instead of `Signing`
(`-O application=ssh:<HostName> -C ssh:<HostName> -f ~/.ssh/id_ed25519_sk_rk_<HostName>`),
then append the `.pub` to the remote's `~/.ssh/authorized_keys` over the box's existing
access (password, or another key) before touching auth config. No git wiring — this
credential authenticates `ssh`/`sshd`, it never signs anything.

### Provider order forms reject `sk-ssh-ed25519` keys — bootstrap over the provider's own login

one.com's VPS order form refused the `ssh:BenchOnecomL` public key with "invalid SSH
format" (2026-10-07, #1126). The key itself is fine: OpenSSH made it, and `cryptography`
50.0.2's `load_ssh_public_key` parses it. But a validator that only knows the classic types
rejects `sk-ssh-ed25519@openssh.com`. paramiko 5.0.0, for one, raises `UnknownKeyType`.
Expect any provider form or API to do the same.

Get in with whatever the provider does accept, add the sk key over that, then close the
bootstrap route. one.com's Debian 13 image gave a non-root user, `administrator`, with a
password and `NOPASSWD: ALL` sudo. Root SSH was key-only (`PermitRootLogin
without-password`), so a correct root password was refused. What worked, in order:

1. **Password login as `administrator`, without typing the password.** Use
   `SSH_ASKPASS=<script> SSH_ASKPASS_REQUIRE=force setsid -w ssh -o
   PubkeyAuthentication=no -o PreferredAuthentications=password …`, where the script runs
   `pass-cli item view … --field Password`. The script must inherit the caller's
   environment; see the warning below.
2. **`sudo` appends the sk `.pub` to `/root/.ssh/authorized_keys`.** The `runner-vps:*`
   tasks log in as root. Pass the key as an argument, since it is public.
3. **A root login with the sk key in a PTY**, touching the key.
4. **Password SSH off.** Fix the cloud-init drop-in (§ Disabling root password SSH on a
   cloud-init VPS), and add `ssh_pwauth: false` in `/etc/cloud/cloud.cfg.d/` so cloud-init
   does not turn it back on. Then check that a password attempt gets
   `Permission denied (publickey)` and a fresh sk login still works. The password stays in
   the vault for the provider's web console.

If the provider takes only a key and sets no password, give it a temporary plain
`ed25519` key instead, and delete it from `authorized_keys` once the sk login works.

**Never run `pass-cli` with a scrubbed environment**: no `env -i`, and no askpass helper
launched with a cleared env. Without `PROTON_PASS_LINUX_KEYRING=dbus` it falls back to the
kernel keyring, finds no local key, and **force-logs-out the live session**. That happened
here on 2026-10-07: one `env -i` test of the askpass script cost a `pass-cli login`
(docs/skills/mise.md § On a dev host: the local key dies at reboot unless you ask for D-Bus).
Test a helper by running it as is and printing only the output's length.

### An agent driving plain `ssh` over a non-PTY shell gets a misleading error, not a touch prompt

The enrollment-time constraint above ("an agent cannot type the PIN") applies to every
`ssh`/`ssh-keygen` invocation against a resident sk key, not just `-O resident`
generation — including ordinary login. Run `ssh -i id_ed25519_sk_rk_<Name> ...` from a
plain subprocess with no controlling tty and it does not hang waiting for touch the way
a real terminal would; it fails fast with
`sign_and_send_pubkey: signing failed for ED25519-SK "...": incorrect passphrase supplied
to decrypt private key` — a confusing message for a key generated with `-N ""` (no
passphrase to get wrong). Route the command through an actual PTY instead (this repo's
harness: `hub start` with `pty: true`) so libfido2's touch/PIN prompt has somewhere to
go, then have the human touch the key while the process is `running`.

### gcr's ssh-agent intercepts authentication too, not just signing

`docs/skills/fido2.md`'s signing section documents gcr auto-advertising sk keys it
can't actually sign with. The same interception happens for authentication: a plain
`ssh -i id_ed25519_sk_rk_<Name> host` can route through `/run/user/1000/gcr/ssh` via
`SSH_AUTH_SOCK` and fail with `agent refused operation`. Fix is the same shape as the
signing fix — bypass the agent on the `ssh` invocation itself with
`-o IdentityAgent=none` (or `env -u SSH_AUTH_SOCK`), not just on `ssh-keygen -Y sign`.

### A touch-only credential can still spuriously prompt for PIN mid-authentication

Observed setting up `id_ed25519_sk_rk_KrytisBuild` (2026-09-11): a credential generated
*without* `-O verify-required` (touch-only, matching the signing convention) still
occasionally showed `Enter PIN for ED25519-SK key ...` during `ssh` authentication,
not just `Confirm user presence`. Root cause unconfirmed, but it correlated with the
touch arriving late relative to the first challenge — retrying the same `ssh` command
with the toucher already poised consistently skipped the PIN prompt and went straight
to `Confirm user presence` → `User presence confirmed`. Don't feed a PIN into an
unexpected prompt like this; cancel and retry with faster touch instead.

A slow touch has a hard limit on the server side as well. sshd drops a login that has not
finished within `LoginGraceTime` (120 s by default), and the client prints only `Connection
closed by <host> port 22` after `User presence confirmed`. It happened twice on 2026-10-08
(#1126), once with an agent-run command sitting at the PIN prompt for 180 s. Retry with the
key at hand; nothing on the server needs changing.

### Disabling root password SSH on a cloud-init VPS: the `sshd_config.d` drop-in wins, silently

Debian/Ubuntu cloud images ship `/etc/cloud/cloud.cfg.d/*-ssh.cfg` with `ssh_pwauth: 1`,
which cloud-init renders into `/etc/ssh/sshd_config.d/50-cloud-init.conf` containing
`PasswordAuthentication yes`. `sshd_config`'s `Include /etc/ssh/sshd_config.d/*.conf`
line sits near the *top* of the file, and sshd keeps the *first* value it sees for each
keyword — so that drop-in's `yes` silently wins over a `PasswordAuthentication no`
declared later in the same main file. `sshd -T | grep passwordauth` reporting `yes`
despite the main config plainly saying `no` is the tell; grepping only the main file for
the setting you expect is not enough on a cloud-init box. Fix both ends, not just one:

```bash
# 1. The live drop-in, so it takes effect now:
sed -i 's/^PasswordAuthentication yes/PasswordAuthentication no/' \
  /etc/ssh/sshd_config.d/50-cloud-init.conf
# 2. The source, so a future cloud-init run doesn't regenerate the permissive drop-in:
sed -i 's/^ssh_pwauth: 1/ssh_pwauth: 0/' /etc/cloud/cloud.cfg.d/99-ssh.cfg
sshd -t && systemctl restart ssh
```

Also tighten `PermitRootLogin yes` to `PermitRootLogin prohibit-password` in the main
`sshd_config` while in there — `sshd -T` normalizes and reports it back as
`permitrootlogin without-password`, same setting. Verify from an angle that doesn't trust
the config file at all: after restarting, confirm a *fresh* key-based session still
works, then confirm a password attempt (`ssh -o PreferredAuthentications=password`)
gets `Permission denied (publickey)` — the server not even offering `password` as a method
is the proof the drop-in fix landed, not just the file edit.

### A dead `hidraw` node produces the same symptoms as the gcr-agent problem — check device ACL first

Found while building `fido2:enroll-signing` (#678): the same `Couldn't sign message (signer): agent refused operation?` above, and a bare `ssh-keygen -Y sign` hitting `device not found`, can also come from the token's `/dev/hidraw*` node losing its session ACL — seen after a replug, where the new node briefly enumerates as `crw-------  root root` (no `+`, no per-user ACL) instead of the expected `crw-rw----+`. `fido2-token -L` goes silent (no devices listed) in this state, which is the tell — a real agent-refusal failure still lists the device fine, since that failure happens after device discovery. Check `fido2-token -L` and `ls -la /dev/hidraw*` *before* concluding it's the agent: a confounded diagnosis here wastes real touches chasing the wrong fix. Once the ACL is back (replug is usually enough), re-test with the handle file before touching this doc's guidance — a `.pub`-vs-handle comparison run *during* the ACL-less window is not evidence about the agent at all.

### A listed device can still be CTAP2-dead — check `caps`, not just presence

Third variant of the same symptom pair, hit 2026-09-03 while signing a commit. `git commit` failed with `Couldn't sign message (signer): agent refused operation?`, and the direct route failed differently:

```
$ env -u SSH_AUTH_SOCK ssh-keygen -Y sign -n git -f ~/.ssh/id_ed25519_sk_rk_Signing <file>
Confirm user presence for key ED25519-SK SHA256:E132hz…
Couldn't sign message: device not found
```

`device not found` **while the token is plugged in and `fido2-token -L` lists it** — so neither the gcr-agent explanation nor the dead-ACL one above fits. The tell is one line further in:

```bash
fido2-token -I /dev/hidraw2 | grep caps
caps: 0x01 (wink, nocbor, msg)     # broken: CTAP2 not advertised → U2F only
caps: 0x05 (wink, cbor, msg)       # healthy, after a replug
```

`nocbor` means the device is speaking U2F/CTAP1 only. An `ed25519-sk` credential is FIDO2/CTAP2-only, so `ssh-keygen` enumerates the device, finds nothing that can serve the credential, and reports `device not found` — indistinguishable from an absent key unless you look at `caps`. A physical replug restored `cbor` on the same `/dev/hidraw2` node (same vendor/product, so this is a device-state fault, not the wrong key).

Diagnostic order that separates all three, cheapest first, before spending touches:

1. `fido2-token -L` silent → dead `hidraw` ACL (previous section).
2. Listed but `caps` shows `nocbor` → CTAP2-dead; replug.
3. Listed with `cbor`, and only the *agent* path fails → gcr-agent problem; use `env -u SSH_AUTH_SOCK`.

**`Couldn't sign message: invalid format?` is the same fault class, not a key-file
problem.** Seen 2026-11-18 on OpenSSH 10.3p1 (which appends `?` to these messages):
`env -u SSH_AUTH_SOCK git commit` printed `Confirm user presence for key ED25519-SK …` and
then `invalid format?` twice, with a `device not found?` between them, all with the YubiKey
(`1050:0402`) attached. `user.signingkey` pointed at the intact resident-key handle file, so
the handle was not the cause. `fido2-token -L` listed nothing at that point, which is step
1 above. A physical replug gave a fresh `hidraw` node with the `user:<you>:rw-` ACL and `caps: 0x05 (wink, cbor, msg)`,
and the next commit signed on the first touch. So treat `invalid format?` as one more
spelling of "the token isn't answering": run the checks above and replug. Don't
regenerate or re-download the handle file.

### Retiring a per-host key: unauthorize it first, then delete the credential

Order matters, because deleting the resident credential first leaves its public key
authorized on hosts you can no longer prove you cleaned. Done this way for `ssh:BenchOnecomL`
on 2026-10-13 (#1145):

1. On every host that took it, drop the line whose key blob matches the `.pub`
   (`grep -vF "$(awk '{print $2}' <key>.pub)"`), over a login with a *different* key.
2. `fido2-token -L -k ssh:<HostName> /dev/hidrawN` lists the credentials under that
   application, by ID (PIN prompt). It is usually one.
3. `fido2-token -D -i <credential ID> /dev/hidrawN` (PIN prompt again). An agent can run
   both in a PTY, and the human types the PIN in that console (§ An agent cannot type the
   FIDO2 PIN for you).
4. Delete the local handle and `.pub` (`~/.ssh/id_ed25519_sk_rk_<HostName>*`), then the
   host's `known_hosts` entries (`ssh-keygen -R <address>`).

## System tasks elevate themselves

The image's root-only system tasks (`fido2:enroll-luks`, `tpm:status`,
`tpm:enroll-luks`, `tpm:wipe-luks`) are run as the desktop user and re-exec
their own script with `sudo -- "$0" "$@"` when `$EUID` isn't 0. Don't tell users
to type `sudo mise <task>`: that runs mise itself as root, which reads
`/etc/mise/config.toml` with root's state and installs root's whole tool set
before the task starts, and then fails in ways unrelated to the task (found
on adora during #368's hardware check, 2026-12-17). Elevating inside the
script skips mise entirely on the root side, because the script path is
executed directly.

## enroll-luks task: fresh bootc installs have no /etc/crypttab

A freshly installed bootc system with encrypted root has **no `/etc/crypttab`**. The encrypted block device is configured via the bootloader/initrd, not crypttab. The task must fall back to a `blkid` scan when crypttab is absent or yields nothing:

```bash
blkid -t TYPE=crypto_LUKS -o device 2>/dev/null | sort
```

`/etc/crypttab` is a secondary source — only present after the user or installer populates it explicitly. Don't rely on it as the sole discovery path.

## enroll-luks task: /etc/crypttab may use UUID= syntax

When `/etc/crypttab` does exist, field 2 may be `UUID=<uuid>` rather than a raw device path. `cryptsetup isLuks UUID=xxx` fails silently. Resolve before use:

```bash
if [[ "$DEVICE" =~ ^UUID= ]]; then
  DEVICE="/dev/disk/by-uuid/${DEVICE#UUID=}"
fi
```

## LUKS header enrollment alone does not enable FIDO2 unlock at boot

> **CORRECTION (2026-08-08, measured on hardware): none of this applies to krytis's
> ROOT volume.** `rd.luks.options=` is consumed by `systemd-cryptsetup-generator`, which
> owns `/etc/crypttab`-style entries. Our root is discovered by
> `systemd-gpt-auto-generator`, which builds its own option string and **never reads that
> karg**. Read § `gpt-auto-generator` owns the root's crypt options below before acting
> on anything in this section. What follows is correct for *non-root* volumes, which do
> go through `systemd-cryptsetup-generator`.

`systemd-cryptenroll --fido2-device=auto` only writes a token slot into the LUKS2 header. It does **not** make the initrd try FIDO2 at boot. The initrd's `systemd-cryptsetup-generator` needs `rd.luks.options=fido2-device=auto` on the kernel cmdline — without it, boot falls back to passphrase prompt even though the token slot exists and `mise fido2:status` shows it enrolled.

**Bake this in at build time**, don't try to set it per-host at runtime. Ship it as `/usr/lib/bootc/kargs.d/*.toml` (see `files/bootc-config/30-fido2-luks.toml`, installed by `elements/config/bootc.bst`):

```toml
kargs = ["rd.luks.options=fido2-device=auto"]
```

This is safe to apply unconditionally to every build — it's a no-op for any LUKS volume without a `systemd-fido2` token enrolled (they fall straight through to their existing unlock method, e.g. passphrase or swap with no auth). No UUID-scoping needed. Applies automatically to every deployment, including future `bootc upgrade`s, with zero per-host or per-enrollment action required.

**Decision rule:** before reaching for a per-host runtime persistence mechanism, check whether the karg is actually host-independent. `fido2-device=auto` doesn't encode a specific credential — it's a generic "try FIDO2 if a token is enrolled" hint, safe on every machine whether or not a key is ever enrolled there. That makes it build-time (`kargs.d`) material, not runtime material, even though FIDO2 enrollment itself is a per-host action. Don't conflate "the feature is configured per-host" with "the karg must be set per-host" — they're independent. Getting this wrong here cost a full build+push cycle on a runtime approach that was never going to work.

### `bootc loader-entries` does not work on this project's composefs-native backend

Tried first, doesn't work here — kept as a documented dead end so it isn't retried. `bootc loader-entries set-options-for-source --source <name> --options "<kargs>"` is the general mechanism for *runtime*, per-host karg persistence across deployments (tracks kargs per-source via `x-options-source-<name>` BLS keys, used for things like TuneD). It fails on this image with `error: OSTree storage not initialized`, even on ostree >= 2026.1 (rules out the version requirement documented in `bootc-loader-entries-set-options-for-source(8)`).

Root cause: `bootc upgrade`/`bootc status` work fine and use their own code path for this backend. `loader-entries` is a separate code path that expects a classic ostree Sysroot deployment-tracking object (`/ostree/deploy/<stateroot>/deploy/<checksum>.0`), which this project's composefs-native layout (`state/deploy/<hash>/{etc,var}`, `composefs/<hash>` — see `bootc-vm.md`) doesn't populate, even though a plain content-addressed blob repo exists at `/sysroot/ostree`.

Confirmed the BLS entries themselves are real, editable Type #1 text files at `<ESP>/loader/entries/*.conf` with a normal `options=` line — this is not a UKI/Type #2 boot setup. `loader-entries` failing is specific to how it locates/tracks deployments internally, not a fact about the boot chain itself. **Known limitation:** since composefs-native writes a fresh BLS entry per deployment on each `bootc upgrade`, any *runtime* per-host karg (via direct `options=` edit or a future working `loader-entries` fix) would not carry forward automatically — reinforces why kargs.d (baked into the image, applied at every deployment) is the right mechanism for anything that should persist across upgrades.

## The karg is not enough either — `libfido2.so.1` has to be IN the initrd (#473)

Three things must line up for a boot-time FIDO2 unlock, and the third went missing
for months without any symptom:

1. a `systemd-fido2` token slot in the LUKS2 header (`mise fido2:enroll-luks`)
2. `rd.luks.options=fido2-device=auto` on the cmdline (baked, see above)
3. **`libfido2.so.1` inside the initrd**

`systemd-cryptsetup` reaches FIDO2 by `dlopen`, and **dracut cannot see a `dlopen`**,
so the library was simply omitted from every initrd we ever built. It is present in
the rootfs, which is what makes this so easy to miss: `ls /usr/lib/*/libfido2*` in the
running system says yes, and the initrd — the only place that matters for unlocking
root — says no.

Fixed by naming it in `install_items` in `elements/core/initramfs.bst`, with a
build-time assertion so it cannot silently vanish again. Its ELF dependencies
(`libcbor`, `libcrypto`, `libudev`, `libz`) resolve automatically; only the `dlopen`ed
entry point needs naming. Identical mechanism and identical fix to #466's
`libtss2-tcti-device.so.0` — see `docs/design/secure-boot-testing.md` § G-8 for the
audit of the whole `dlopen` set, including why systemd's `.note.dlopen` metadata finds
this one but *not* #466's.

**Why nothing broke visibly.** Unlike the TPM case, this one is not fatal:
`src/cryptsetup/cryptsetup.c:1584` returns `EAGAIN` with *"Automatic FIDO2 metadata
discovery was not possible … falling back to traditional unlocking"*, and on error the
FIDO2 arguments are cleared so the attempt loop continues to a passphrase (2736-2739).
So the only consequence was that a documented, shipped feature could not work, and
every unlock quietly used the passphrase instead. Worth knowing when diagnosing "my
key is enrolled but it always asks for the passphrase" — check the initrd before the
token.

```bash
# What the initrd actually contains, from a sealed image:
cid=$(podman create localhost/krytis:sealed true)
podman cp "$cid":/boot/EFI/Linux/krytis.efi /var/tmp/uki.efi && podman rm "$cid"
objcopy -O binary --only-section=.initrd /var/tmp/uki.efi /var/tmp/i.zstd

# .initrd is early-microcode cpio PLUS the real zstd archive, concatenated. Piping
# it straight to zstdcat silently decompresses only the microcode segment — 6 files
# instead of 7881 — and grepping that reports every library as missing. Seek to the
# zstd magic (28 b5 2f fd) first:
python3 -c 'd=open("/var/tmp/i.zstd","rb").read(); o=d.index(bytes([0x28,0xB5,0x2F,0xFD])); open("/var/tmp/main.zstd","wb").write(d[o:])'
zstdcat /var/tmp/main.zstd 2>/dev/null | cpio -t 2>/dev/null | grep -E 'libfido2|libtss2-tcti-device'
```

Keep the explicit output file and work on the `/var/tmp` copy, never on the UKI on the
ESP. `objcopy` without an output file rewrites its input in place, even with
`--dump-section`, and on a signed UKI that strips the signature. The next boot of that
entry then fails with `Unsupported`. See `docs/skills/secure-boot.md` § Never point
`objcopy` at a UKI without an output file.

## `gpt-auto-generator` owns the root's crypt options, and only ever adds TPM2

**This is why FIDO2 unlock of krytis's root has never worked, and it is not a missing
file.** `rd.luks.options=` is parsed by `systemd-cryptsetup-generator`, which builds units
from `/etc/crypttab`-style input. krytis's root is not in anyone's crypttab: the sealed
UKI's cmdline carries no `rd.luks.uuid=`, and `hostonly=no` means the initrd has no
`/etc/crypttab` (see `docs/skills/secure-boot.md`). So the root's unit is created by
**`systemd-gpt-auto-generator`** instead — the device even names itself
`/dev/gpt-auto-root-luks` in the journal.

That generator constructs the option string itself, from `src/gpt-auto-generator/gpt-auto-generator.c`:

```c
r = efi_measured_os(LOG_WARNING);
if (r > 0) {
        /* Enable TPM2 based unlocking automatically, if we have a TPM. See #30176. */
        if (!strextend_with_separator(&options, ",", "tpm2-device=auto"))
                return log_oom();
}
```

`tpm2-device=auto` when the OS was measured, `read-only` when not RW, and **nothing
else**. It never reads `rd.luks.options=`. So on a measured UKI the root's unit asks for
TPM2 and only TPM2, which is exactly what the hardware journal shows:

```
systemd-cryptsetup[401]: No valid TPM2 token data found.
```

`rd.luks.options=fido2-device=auto` — baked by `files/bootc-config/30-fido2-luks.toml` —
has therefore been **decorative on the root volume** since it was introduced. It is not
wrong for other volumes; it simply never reaches this one.

### Why this works on Fedora and CachyOS but not here

It is not the UKI. It is the absence of **per-host** volume identity, which a generic
signed image cannot have.

`rd.luks.options=` is read by `systemd-cryptsetup-generator`, and grepping where it lands
(`arg_default_options` in `cryptsetup-generator.c`) shows it reaches a unit through exactly
two doors:

- `add_crypttab_devices()` — an `/etc/crypttab` entry, present in the initrd
- `add_proc_cmdline_devices()` — a volume declared by `rd.luks.uuid=` on the cmdline

Ordinary distros walk through one of those doors as a side effect of installation. Fedora's
installer writes `/etc/crypttab` and `rd.luks.uuid=` into the boot entry, and dracut's
default `hostonly=yes` copies that crypttab into the initrd. Arch-family setups pass
`rd.luks.uuid=`/`rd.luks.name=` for the `sd-encrypt` hook. Either way the generator that
*reads the option* is the one that *creates the root's unit*, so FIDO2 applies — and the
retry-capable manual `fido2-cid=` path becomes available too.

krytis walks through neither, by design:

- `hostonly=no` (`elements/core/initramfs.bst`) — the initrd is generic and reproducible,
  so it carries no crypttab
- the sealed UKI's baked cmdline is identical on every machine, so it cannot carry a
  per-host UUID. Verified against the artifact:
  `rw quiet splash rd.luks.options=fido2-device=auto composefs=<digest>` — no `root=`,
  no `rd.luks.uuid=`

With neither, the only thing that can find the volume is `systemd-gpt-auto-generator`,
which builds its own option string. **Same karg, two generators, only one reads it.** A
hostonly krytis UKI with a crypttab would behave exactly like Fedora; that is the thing
being traded away for a signed, reproducible, identical-for-everyone image.

The upstream-blessed way back is a **signed UKI addon** carrying per-host `rd.luks.uuid=`
(`.cmdline` addon; sd-stub loads addons signed by a key in `db` — see
`Containerfile.uki-addon` in travier/fedora-atomic-desktops-sealed). It is not free: the
installing machine would need a signing key, which conflicts with #371's decision that the
installer ships unsigned and keys live in CI. SMBIOS `kernel-cmdline-extra` is a VM-only
trick (`mise/tasks/luks-boot-test` uses it) and cannot help on hardware under enforcement.

**Tracked in #545**, which watches
[travier#13](https://github.com/travier/fedora-atomic-desktops-sealed/issues/13) and
[bootc#1780](https://github.com/bootc-dev/bootc/pull/1780). Note the asymmetry recorded
there: addons could fix the *initrd* keymap cleanly, because a fixed set of
`vconsole.keymap=` addons can be signed in CI. #531's first-boot fix cannot reach it, since
that writes `/etc/vconsole.conf` on the installed system, after the sealed initrd was
frozen. #1989 fixed the prompt's keymap without addons, with a file on the ESP
(`docs/skills/live-iso.md` § The start-up prompt's keyboard layout). But addons can only fix this FIDO2 case if per-host signing is solved, since a
per-install UUID cannot be pre-signed.

### Consequences for the three obvious fixes

1. **TPM2 instead of FIDO2.** The one mechanism gpt-auto enables unprompted. `No valid
   TPM2 token data found` means it is already *trying*, so enrolling a TPM2 token
   (`systemd-cryptenroll --tpm2-device=auto`) plausibly just works with no image change.
   Read `docs/design/secure-boot-testing.md` on PCR choice first — PCR 15's file-system
   identity is empty on a composefs root (#368), so it is weaker than it looks.
2. **A drop-in on the generated unit.** `systemd-cryptsetup@root.service` is
   generator-created, so anything targeting it must be forced into the initrd with
   `install_items+=`; a drop-in that only exists in the build root is invisible to dracut.
   That plumbing was proven to work during #253's second attempt — the plumbing
   succeeded, only its ordering theory failed. **This is the route krytis took, but NOT
   by overriding `ExecStart` to append `fido2-device=auto` — that breaks every machine
   without an enrolled key. See the FATAL-without-a-token section below for the shape
   that works.**
3. **Generate an `/etc/crypttab` at install time** so `systemd-cryptsetup-generator` owns
   the volume, which also unlocks the retry-capable manual `fido2-cid=` path. Conflicts
   with `hostonly=no` and needs installer support, so it is the most invasive.

**Whatever is tried, verify against the journal rather than the karg.** `/proc/cmdline`
showing `rd.luks.options=fido2-device=auto` proves nothing about the root — the unit's
actual `Options=` is what matters, and the honest check is whether the boot log mentions
FIDO2 at all.

## `fido2-device=auto` is FATAL without an enrolled token — never put it in a shared option string

**Measured 2026-08-08 by `mise run luks-boot-test`, which caught this before it shipped
(#543 fixed by #544).** Route 2 above was implemented as an `ExecStart` override adding
`fido2-device=auto` to the root's options. On a volume with no `systemd-fido2` token in
its header, that turns a working passphrase prompt into instant emergency mode.

The asymmetry with TPM2 is deliberate upstream, and it is the whole trap:

| token | no token in header | source |
|---|---|---|
| TPM2 | `-EAGAIN` → falls through to passphrase | `cryptsetup.c`: *"Mangle error code: let's make any form of TPM2 failure non-fatal."* |
| FIDO2 | **`-ENXIO`** → hard exit, no fallback | `cryptsetup-fido2.c`: `find_fido2_auto_data()` → `"No valid FIDO2 token data found."` |

So `tpm2-device=auto` is safe to ship to every machine — which is exactly why gpt-auto
adds it unprompted — and `fido2-device=auto` is not. A fresh krytis install has no
enrolled key, so shipping it in the root's options breaks the default case.

### The shape that works: add a unit, do not override the generated one

`elements/config/fido2-root-unlock.bst` ships the wrapper and these unit files:

- `krytis-fido2-root-unlock.service` — attempts FIDO2 *before* the generated unit, with
  an `ExecStart=-` prefix so failure is ignored. Since #1058 its `ExecStart` is the
  wrapper `/usr/libexec/krytis-fido2-root-unlock`, which can also ask for a security-key
  PIN (see § A PIN-requiring credential: the wrapper asks for the PIN itself). Nested
  bounds hold it (`token-timeout=10s`, `timeout=20s` per attach, `TimeoutSec=210` — see
  the `timeout=` section below, which is what set them), because anything stalling here
  delays the passphrase prompt that follows.
- `50-krytis-fido2-root.conf` — a drop-in carrying `Wants=`,
  `ConditionPathExists=!/dev/mapper/root` and `InaccessiblePaths=`. The last setting
  hides only the FIDO2 plugin from the generated root service. The dedicated attempt
  still sees it. Keep the path in sync with the plugin in the initramfs.

**Two PIN prompts can come from different units (#1946).** With a PIN-enrolled disk
and no key, the wrapper used to ask for “Security key PIN”. After skipping that
prompt, the generated service asked for “Please enter LUKS2 token PIN”. In
[systemd 262.2](https://github.com/systemd/systemd/blob/v262.2/src/cryptsetup/cryptsetup.c#L2598-L2616),
the generic LUKS2 probe can try every plugin before it asks for a passphrase.
Hiding the FIDO2 plugin from that service alone stopped the second prompt on the
same disk. The generated command and its TPM options stay intact.

Three non-obvious details, each of which was a bug in an earlier draft:

1. **`Before=` does not start anything.** It only orders. `Wants=` in the drop-in is what
   pulls the attempt in, riding on whatever activates the root unlock.
2. **The condition is required, not cosmetic.** Without it the generated unit runs a
   second `attach` against a name already in use, failing the boot *after* a successful
   unlock.
3. **Do not copy `BindsTo=` from gpt-auto.** It exists to tear the unlock down with the
   device; on a one-shot pre-attempt it is only a way to stall ahead of the prompt.

Verified both arms with real systemd before building, using a throwaway systemd
container with a stub unit in `/run/systemd/system` (note: `/run/systemd/generator` is
wiped on `daemon-reload`, so a hand-placed unit there vanishes):

| arm | attempt runs | attempt wins | generated unit runs |
|---|---|---|---|
| no enrolled token | yes | no | **yes** — passphrase prompt, unchanged |
| token unlocks | yes | yes | **no** — skipped by the condition |

Run `mise run luks-boot-test` against a passphrase-only root and
`mise run luks-boot-test --fido2-absent` against a synthetic PIN-required token.
Both must reach the disk passphrase. The second test rejects either PIN prompt
even if it later times out into a passphrase.

### The pre-attempt MUST be `headless=yes`, or it prompts and stalls the boot

`systemd-cryptsetup attach … fido2-device=auto` is not a FIDO2-only operation. When the
token path comes up empty it falls through to **asking for a passphrase itself**. In a
pre-attempt unit that is a boot stall, not a fallback, and with plymouth up it is an
*invisible* one. Measured on 2026-08-08 with the journal forwarded to console:

```
[ 3.442] systemd-cryptsetup[291]: Set cipher aes ... /dev/gpt-auto-root-luks
[ 3.452] Started systemd-ask-password-plymouth.service   <- the pre-attempt prompting
[63.497] krytis-fido2-root-unlock.service: start operation timed out
```

The gate still passed — the real prompt appeared after the unit was killed — so **a green
`luks-boot-test` does not prove the attempt behaved**. Read the timings.

`headless=yes` makes password and PIN querying return `-ENOPKG` immediately, so the unit
can only ever succeed via the token and never competes for the password agent. On its own
that means a credential enrolled **with** a client PIN can't unlock at boot. That was the
state until #1058; the next section is how the PIN gets in without dropping `headless=yes`.

### A PIN-requiring credential: the wrapper asks for the PIN itself (#1058)

`mise fido2:enroll-luks` runs a bare `systemd-cryptenroll --fido2-device=auto`, and
`--fido2-with-client-pin` defaults to `yes`, so a key that advertises `clientPin` gets a
credential that needs the PIN. Decided 2026-11-10 (#1058, Security Gate): **keep the PIN**,
rather than enrolling touch-only, which would make the key alone enough to unlock the disk.

`/usr/libexec/krytis-fido2-root-unlock` (`files/fido2-root-unlock/`) does it in two steps,
read from systemd v262.2's `src/cryptsetup/cryptsetup.c`:

1. **Attach headless with no `$PIN`,** exactly as before. A touch-only token unlocks, and a
   volume with no FIDO2 token fails fast. `mise run luks-boot-test`'s passphrase-only root
   is unchanged.
2. **Check for a device before asking for a PIN.** Only the error `PIN querying disabled
   via 'headless' option. Use the '$PIN' environment variable.` leads here. Give udev
   up to ten one-second waits to report a hidraw device with `ID_FIDO_TOKEN=1`.
   Without one, leave the unlock to the passphrase unit. Recheck before a second PIN
   prompt without waiting again. This tests presence only. A different FIDO key can
   also satisfy the check, and cryptsetup still verifies the enrolled credential.
   Ask for the PIN with `systemd-ask-password` (60 s, plymouth agent), and attach
   headless again with `PIN=` set. The plugin path
   (`crypt_activate_by_token_pin_ask_password()`) reads `$PIN` through
   `acquire_pins_from_env_variable()` *before* its headless check, so `headless=yes` and a
   PIN work together. Entering `-` or letting the prompt time out means "use the
   passphrase"; a wrong PIN fails with the same message, so it re-prompts. That's two tries
   at most, because authenticators block PIN entry after three wrong PINs until re-plugged.

An empty answer cannot select the fallback through plymouth. In systemd v262.2,
`ask_password_plymouth()` parses an empty reply into an empty string vector and returns
`-ECANCELED`; `systemd-tty-ask-password-agent --plymouth` then logs that error without
calling `send_passwords()`, so the requesting `systemd-ask-password` remains pending.
Hardware exposed this on 2026-11-11: Enter dismissed and recreated the prompt instead of
returning to the disk passphrase. The explicit `-` sentinel crosses the agent protocol and
cannot collide with a valid FIDO2 PIN, whose minimum length is four characters. The
corrected hardware run logged `Passphrase fallback selected` and started the generated
passphrase unit in the same second; the disk then unlocked normally.

What the headless message tells us:

- On the #1946 installer test (systemd 262.2), a PIN-enrolled disk prompted for a PIN
  even after detaching the YubiKey from QEMU. The message alone cannot prove a device
  is present. See [systemd #43342](https://github.com/systemd/systemd/issues/43342)
  for a related case. A volume without a FIDO2 enrollment still skips discovery.
- For a supervised retest use direct USB passthrough (`usb-host`) for the specific key.
  With QEMU 7.2's `u2f-passthru`, the installer listed a compatible key but enrollment
  stalled before the key blinked. Direct USB worked for enrollment and PIN-and-touch
  unlock. Detach the device before rebooting to check passphrase fallback.
- The wrapper runs systemd-cryptsetup with `SYSTEMD_LOG_TARGET=console`, so the message
  reaches its pipe, and it echoes everything to the journal.
- **The other code path is a trap.** `acquire_fido2_key()` in `src/shared/cryptsetup-fido2.c`,
  used when token plugins are off (any `tpm2-measure-*` option, or a manual `fido2-cid=`),
  refuses *before* reading `$PIN` when headless and the token requires PIN, UP **or** UV:
  `Local verification is required to unlock this volume, but the 'headless' parameter was
  set.` That would break touch-only unlock as well. The wrapper relies on the plugin path,
  which is why it must never gain a measure option (`use_token_plugins()` in
  `cryptsetup.c`).

`mise run fido2-root-unlock-script-test` checks the wrapper's decisions against stubbed
binaries: when it prompts, how often, and when it gives up. That systemd prints the
message and that plymouth shows the prompt can only be shown by a VM or hardware run (T4
step 7 with a PIN-set key).

### `timeout=` must be shorter than `TimeoutSec=`, or the prompt is orphaned (#547)

The pre-attempt carries **three** nested bounds, and their order matters:

| bound | what it limits |
|---|---|
| `token-timeout=10s` | systemd's wait-for-token udev monitor — enrolled token, key not plugged in |
| `timeout=20s` | systemd-cryptsetup's **own** deadline for the presence wait |
| `TimeoutSec=210` | systemd's backstop for a stall anywhere else; 30 before #1058, raised to cover the wrapper's PIN tries (30 + 10 for discovery + 2 × (60 + 20) = 200 s) |

Without `timeout=`, `arg_timeout` is `USEC_INFINITY`, so systemd-cryptsetup waits for the
touch forever and `TimeoutSec` **SIGTERMs** it. Reported from hardware: the plymouth
message *"Please confirm presence on security token to unlock."* then stays on screen
underneath the passphrase prompt, and touching the key does nothing.

The cause is a cleanup handler that only runs on a normal return
(`src/shared/libfido2-util.c`):

```c
_cleanup_(plymouth_end_interaction) bool plymouth_displayed = false;
```

A killed process never unwinds. Giving systemd-cryptsetup a deadline of its own makes it
return normally, so the interaction ends and the fallback prompt appears alone.

**The key keeps blinking regardless, and that part is upstream.** systemd never cancels the
CTAP2 assertion — `fido_dev_cancel` is not in its dlopen symbol table at all, only
`fido_dev_close` — so the authenticator holds its user-presence request until its own
internal timeout. Closing the fd looks identical to the key whether the exit was clean or
a SIGTERM, so do not expect a unit option to stop the blink; it needs a patch to
`libfido2-util.c`.

Verify an option string is actually accepted before trusting it — an unrecognised crypttab
option only *warns*:

```console
$ systemd-cryptsetup attach probe /tmp/img '' 'fido2-device=auto,bogus-option=1'
Encountered unknown /etc/crypttab option 'bogus-option=1', ignoring.
```

Run that as a positive control alongside the real string; silence on the real one is only
meaningful once you have seen the bogus one complain.

### No prior art: peer projects do TPM2, not FIDO2

Checked `travier/fedora-atomic-desktops-sealed` and krytis's fork of it in full (every
text file in both trees, 2026-08-08). **Zero** occurrences of `fido2`, `crypttab`,
`rd.luks`, or `gpt-auto`. Their encrypted root is `Encrypt=key-file` via `repart.d/`, and
the only unlock guidance is one README line:

```console
systemd-cryptenroll --tpm2-device=/dev/tpmrm0 --tpm2-pcrs=7:sha256 /dev/nvme0n1p2
```

So the absence of a working FIDO2 example elsewhere is not an oversight to copy from — it
is the same asymmetry from the other side. TPM2 needs no unit, no drop-in and no
`install_items` entry precisely because gpt-auto enables it natively and upstream makes
its failures non-fatal. Note also `--tpm2-pcrs=7:sha256` — policy PCR only, deliberately
not PCR 11, so enrollment survives image updates. Relevant to #368.

## ~~FIDO2 boot unlock race: LUKS2-token-plugin path has no retry~~ — DISPROVEN on hardware

> **CORRECTION (2026-08-08).** The upstream code reading below is accurate and worth
> keeping. The *diagnosis* — that krytis's root fails to unlock because the key loses a
> udev enumeration race — is **wrong**, and was measured wrong on a Lenovo ThinkPad
> (#535, #250):
>
> ```
> [ 2.021042] hid-generic 0003:1050:0402.0001: hiddev96,hidraw0 … [Yubico YubiKey FIDO]
> [ 2.605844] Starting systemd-cryptsetup@root.service …        <- 584 ms LATER
> [ 2.625046] systemd-cryptsetup[401]: No valid TPM2 token data found.
> ```
>
> The key was enumerated and had a `hidraw` node **584 ms before** cryptsetup started, so
> there was no race to lose. And the only token systemd looked for was **TPM2** — FIDO2
> was never attempted, because the root's unit never carried a FIDO2 option. See
> § `gpt-auto-generator` owns the root's crypt options.
>
> Two fix attempts were spent on this theory (#253), both boot-tested on initrds that
> also lacked `libfido2` and the token plugin, so their "no change" results were
> uninformative twice over. **Do not spend a third on timing without first measuring
> `hidraw` versus the cryptsetup start in `journalctl -o short-monotonic`.**

`rd.luks.options=fido2-device=auto` alone isn't sufficient in practice — even with the karg and an enrolled token both present and correct, unlock can still silently fall back to passphrase if the security key isn't enumerated by udev yet. Verified against upstream systemd `src/cryptsetup/cryptsetup.c` source directly (not guessed):

- systemd's FIDO2 unlock *does* have a retry/wait mechanism (`make_security_device_monitor`/`run_security_device_monitor`, default `token-timeout=30s` watching for a udev `security-device` tag). But it only fires on the **legacy manual crypttab path** (`acquire_fido2_key`/`acquire_fido2_key_auto`), used when `fido2-cid=` is set explicitly.
- `systemd-cryptenroll --fido2-device=auto` (what `mise fido2:enroll-luks` uses) writes a **LUKS2 JSON token** instead. At boot, `determine_token_type()` auto-detects `TOKEN_FIDO2` from the header and (since `use_token_plugins()` is true by default) unlock goes through `attach_luks2_by_fido2_via_plugin()` — one single libfido2 scan via the dlopen'd `libcryptsetup-token-systemd-fido2.so` plugin, no wait.
- On a failed scan (`-ENOENT`/`-ENXIO`/`-ENOTUNIQ`, device not enumerated yet), `verb_attach()`'s `tries` loop does `arg_fido2_device_auto = false; continue` — **permanently disabling FIDO2 for the rest of that boot's unlock attempts**, falling straight to passphrase.

So the LUKS2-token-plugin enrollment style (the one `systemd-cryptenroll` produces) gets exactly one instantaneous shot per boot. This is a genuine upstream systemd limitation, not a config bug — don't re-derive this by reading crypttab(5)/systemd-cryptsetup(8) man pages alone, they don't document the plugin-vs-manual-path split. Full narrative in issue #250.

**Fix attempt 1 (rejected, confirmed no effect on real hardware):** `rd.driver.pre=xhci_pci,xhci_hcd,ehci_pci,ehci_hcd,usbhid,hid_generic` — theory was that forcing USB/HID modules to load synchronously and early would shrink the enumeration window ahead of cryptsetup's single scan. Boot-tested: karg was confirmed present on `/proc/cmdline`, zero change in boot behavior. Root cause of the failure: `elements/core/initramfs.bst` builds with `hostonly=no` (generic initrd) — dracut already includes and autoloads essentially the full USB/HID driver set via udev coldplug at initrd start regardless of `rd.driver.pre=`. Module *load* timing was never the bottleneck; only USB device negotiation + `fido_id` udev-rule *execution* timing was. Don't retry this direction — driver preloading has no lever on this race in a generic (non-hostonly) initrd.

**Fix attempt 2 (rejected, confirmed no effect on real hardware):** a `systemd-cryptsetup@root.service.d/50-wait-for-udev-settle.conf` drop-in (`.d/` on the generator-created unit) with `After=`/`Wants=systemd-udev-settle.service`, delaying the unit's single FIDO2 scan until udev's event queue has drained — so the scan runs after `fido_id` has tagged the key, not racing it. Verified this time (unlike attempt 1) that the drop-in, the `systemd-udev-settle.service` unit, and `udevadm` were all actually present in the built initrd (`lsinitrd`) before boot-testing — still no change in boot behavior on real hardware.

Because `systemd-cryptsetup@root.service` is generator-created (not a static unit shipped by any package), a drop-in `.d/` directory for it isn't picked up by dracut's normal module-based file inclusion — it must be forced into the initrd explicitly via `install_items+=` in a dracut.conf.d snippet (e.g. in `elements/core/initramfs.bst`). A drop-in placed only in the build root's `%{indep-libdir}/systemd/system/` is invisible to the initrd unless something tells dracut to copy it. (This plumbing mechanism worked as designed and is a reusable pattern for future generator-unit drop-ins — the *ordering theory*, not the plumbing, is what failed.)

**Why attempt 2 likely failed:** `udevadm settle` only blocks until udev's *currently known* event queue is empty — it does not wait for events that haven't been submitted to the kernel/udevd yet. If USB device negotiation itself (electrical/protocol handshake before any uevent fires) takes longer than the queue-drain check, `systemd-udev-settle.service` can return successfully before the security key's `add` uevent — let alone `fido_id`'s tagging — has even happened. This is exactly why upstream systemd's own docs discourage relying on `-settle` for this class of problem (see the unit's own `[Unit]` comment: "This service can dynamically be pulled-in by legacy services which cannot reliably cope with dynamic device configurations, and wrongfully expect a populated /dev during bootup"). Both attempts targeted *software* timing (driver load, event-queue drain); neither addresses genuine hardware-level USB negotiation latency, which needs either a real wait-with-timeout loop (not a one-shot settle check) or a working retry path.

Considered and rejected: writing a per-host `fido2-cid=` into `/etc/crypttab` to force the legacy retry-capable path. Doesn't work here — root's LUKS unlock is driven entirely by `rd.luks.*` kernel cmdline options (`cryptsetup-generator.c` parsing), not `/etc/crypttab` (root's crypttab entry can't exist pre-unlock; see the "fresh bootc installs have no /etc/crypttab" section above, which is about post-boot volumes, not root). A per-host `fido2-cid=` would need per-host runtime karg persistence, which hits the same `bootc loader-entries` dead end documented above (`error: OSTree storage not initialized`) — this project's composefs-native backend has no working mechanism for that at all, build-time-only kargs are the only thing that works.

**State as of 2026-07-02:** two fix attempts tried and rejected on real hardware (neither's code is in the tree — both branches were deleted after failing boot-test). Per systematic-debugging practice, 2 failures isn't yet the 3-strikes architecture-question threshold, but both share a pattern: they treat this as a *software scheduling* problem when the evidence increasingly points to genuine *hardware enumeration latency* that no boot-ordering trick shrinks. Before a third attempt, consider: (a) actually measuring, via a custom debug initrd hook, how long after `fido_id` tags the device the `security-device` udev tag becomes visible, vs. how long a real wait-with-polling-timeout would need to reliably win; (b) whether the manual `fido2-cid=` + explicit keyfile path (which does get the real 30s retry) could work despite the crypttab/kargs.d limitations above via some other karg-injection point not yet explored; (c) whether this is simply not winnable within `systemd-cryptsetup`'s generator-unit model and needs a custom dracut module implementing its own poll-with-timeout before invoking cryptsetup, rather than reusing systemd's existing (structurally single-shot) codepath. Full narrative in issue #250.

## systemd-cryptenroll and FIDO2 PIN

`systemd-cryptenroll --fido2-device=auto` prompts for the existing LUKS passphrase, then for a FIDO2 PIN if the key requires user verification. The key blink prompt appears after the PIN prompt, not before. Telling users "touch when it blinks" is correct but the PIN step may precede it on UV-required keys.
