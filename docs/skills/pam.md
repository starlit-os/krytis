# PAM & Keyring Skills

## Who answers `org.gnome.keyring.SystemPrompter`: krytis-prompter, after noctalia's fork prompter

**Today:** `desktop/krytis-prompter.bst` is the image's only SystemPrompter (#1502). It is
D-Bus-activated: `/usr/share/dbus-1/services/org.gnome.keyring.SystemPrompter.service`
hands off to `krytis-prompter.service`, which nothing starts at login. So there is no
startup race, and a prompt still works while noctalia is stopped or restarting.
`desktop/noctalia.bst` builds upstream `noctalia-dev/noctalia` at `v*` tags. Design:
`docs/design/secrets-service.md` § *A standalone prompter: krytis-prompter*.

**Before (2026-08-12 to 2026-11-04):** noctalia served the name itself, from the
`kitten-lily/noctalia` fork's `feat/system-prompter` branch. It went in as an interim step
over the *then*-shipping gnome-keyring backend (PR #574) and shipped for real alongside the
oo7 cutover in #594 (2026-08-15). It was proposed upstream as noctalia-dev/noctalia#4951
and closed unmerged on 2026-11-02, secrets being out of noctalia's scope. #1502 Phase 2
shipped krytis-prompter beside it, and Phase 3 dropped the fork and the
`secret_prompter = true` skel key. Lessons from that period that still apply:

**`git_repo` sources can pin `track:` to a branch name, not just a tag glob.**
BuildStream doesn't care whether the `track:` value resolves to a tag or a branch ref, and
`bst source track` follows whatever it names. A branch pin follows the head instead of `v*`
release tags, so it never offers a release (`docs/skills/desktop.md` § noctalia (shell)
build dependencies). This element had used the same playbook before, for
`fix/wifi-persist-polkit-async`, dropped once upstream shipped the equivalent fix
independently: pin, test, drop once upstreamed or superseded.

**gcr-3 and gcr-4 coexist without conflict — but gcr-3 is no longer in the image.** They
have different sonames (`libgcr-base-3.so`/`libgcr-3.so` vs `libgcr-4.so`) and different
D-Bus surfaces, so adding `sdk/gcr.bst` (gcr-4) beside gnome-keyring's transitive
`sdk/gcr-3.bst` broke nothing. **That arrangement lasted one commit.** The next commit in
#594 swapped gnome-keyring for oo7 in `stacks/desktop.bst`, taking gcr-3 out of the image,
and with it the `gcr-prompter` binary and its D-Bus activation file. gcr-4 is still in the
image, now through `desktop/krytis-prompter.bst`: `/usr/libexec/gcr-ssh-agent` and
`/usr/libexec/gcr4-ssh-askpass` are present (`files/fakecap-manifest.tsv`), and
`gcr-prompter` is not.

**Nothing else answers the name, so its one provider has to work.** If krytis-prompter is
missing, fails to start, or exits early, nothing answers `org.gnome.keyring.SystemPrompter`.
Per § *No prompter on the bus means libsecret callers hang* below, that is an indefinite hang
in every libsecret caller, not a degraded mode. `mise run krytis-prompter-test` gates every
krytis-prompter re-pin for this reason. A prompter must also not grab the name from
gnome-shell or a live `gcr-prompter`. noctalia's threw if `requestName()` failed, and
krytis-prompter claims with `DO_NOT_QUEUE` and exits.

**A setting seeded through `/etc/skel` reaches new accounts only.** `secret_prompter = true`
was the first skel key where that mattered. An upgraded machine shipped the prompter and the
skel default, and still had nothing owning the name, because its
`~/.local/state/noctalia/settings.toml` predated the key (observed: `busctl --user list`
showed no `org.gnome.keyring.*` owner while noctalia ran, with no warning anywhere). The fix
then was to add the key per account; noctalia's config watcher picked it up within ~4 s.
Removing it in Phase 3 needed no migration: upstream noctalia has no such key, and at
`v5.4.1` an unknown key in a known section only logs `unknown setting`
(`src/config/config_validate.cpp:237`). A leftover `secret_prompter = true` is inert.

## systemd-homed users: FIDO2 login belonged to homed, not pam_u2f — until #759/#532 retired it

Two independent things broke FIDO2 login for `systemd-homed`-managed users. Both were fixed in #409; keep them straight, because fixing only the first looks plausible and achieves nothing.

**1. `pam_u2f` structurally cannot serve homed *login*.**

In per-user mode (no `authfile=`) pam_u2f builds the path from the passwd entry — `resolve_authfile_path()` in `pam-u2f.c` does `dir = user->pw_dir` + `.config/Yubico/u2f_keys` — and `open()`s it during `pam_sm_authenticate` (`util.c:get_devices_from_authfile`). A homed user's home is an **unmounted encrypted image** at that moment: systemd's `home_activate()` (`src/home/homework.c`) only mounts it *after* `user_record_authenticate()` succeeds. So the `open()` returns `ENOENT` and pam_u2f returns **`PAM_AUTHINFO_UNAVAIL`** (not `PAM_USER_UNKNOWN` — that code is only used when the file parsed fine but held no line for this user). Upstream states the general case outright in pam-u2f's `README.adoc`: an authfile in an encrypted home makes login impossible.

Moving the authfile to a root-owned absolute path *would* make the `open()` succeed (`authfile=/etc/security/u2f_mappings/%u` + `expand`, no `openasuser` → read as root; note `expand` substitutes only `%u` and `%%`, there is no `%h`). **Do not do it.** For homed, the token's `hmac-secret` output *is* the key material that decrypts the home — `fido2_use_token()` in `src/home/homework-fido2.c` derives the LUKS/fscrypt passphrase from it. A `sufficient` pam_u2f success would end the auth stack before `pam_systemd_home` ever ran, landing the user in a session with no home mounted. FIDO2 for homed login is homed's job, via `homectl update <user> --fido2-device=auto` (rp_id `io.systemd.home`).

**Was stale, corrected by #784:** this paragraph used to read "pam_u2f is still right for a homed user's sudo/polkit: by then the home is mounted, so the per-user authfile is readable." True but irrelevant, and not what determines whether pam_u2f actually runs — see the dedicated #784 section below. Authfile *reachability* was never the blocker; module *reachability* was. `mise fido2:enroll` enrolls only this per-user authfile for homed users now (see below) — it used to also enroll a homed login credential, retired by #759/#532.

**Retired by #759/#532 (see the dedicated section below).** homed's own FIDO2 login credential is what this subsection describes, and it worked exactly as designed — but "as designed" turned out to mean *always* trying that credential first, with no way to check the key is present before prompting for its PIN, and no way to let a successful FIDO2-only login also populate `PAM_AUTHTOK` for the keyring. Both are structural to how `pam_systemd_home`/`homework-fido2.c` work, not bugs in this wiring. krytis's answer is to stop enrolling this credential at all: `mise fido2:enroll` no longer creates it and actively removes any it finds, so homed login is password-only and pam_u2f keeps covering that user's sudo/polkit exactly as this section still describes. The mechanics above remain correct background for *why* pam_u2f can never take over login duty either — read them as history, not as the current login story.

**2. `/etc/pam.d/greetd` had no `pam_systemd_home.so` at all.**

Because greetd's stack is self-contained (it does not `include system-auth`), homed users got no `pam_systemd_home` there at all. tty `login` worked the whole time because it `include`s `system-auth`, which did carry the module. **Any new self-contained PAM service in this repo must carry `pam_systemd_home.so` in all four phases.**

**The failure mode is silent, not a denial — this is the part that is easy to get wrong.** The intuition "a homed user has no `/etc/shadow` entry, so `pam_unix` denies" is false here: `/etc/nsswitch.conf` has `shadow: files systemd`, so nss_systemd serves the record's privileged `hashedPassword` to root and `pam_unix` authenticates the user perfectly well. The greeter login *succeeds*, homed is never asked to activate anything, and the session comes up with the home unmounted. Confirmed on real hardware — with the home inactive, NSS rewrites the record:

```
$ getent passwd fido2test
fido2test:x:60097:60097:fido2test:/:/usr/bin/systemd-home-fallback-shell
$ userdbctl user fido2test | grep Shell
      Shell: /usr/bin/systemd-home-fallback-shell (fallback)
$ homectl list          # the record's real shell, for contrast
NAME       ... STATE    ... SHELL
fido2test  ... inactive ... /bin/bash
```

Home reported as `/`, shell swapped for the fallback. So the symptom to look for is **"logs in but `$HOME` is wrong / nothing persists"**, not "cannot log in" — and a smoke test that only checks *whether* login succeeds will pass on a completely broken configuration. Always assert the home is actually mounted (`mount | grep <user>`, or `getent passwd <user>` showing the real home and shell).

This is also the concrete instance of the hazard that rules out a central pam_u2f authfile for homed login (see above): a `sufficient` module succeeding before `pam_systemd_home` produces exactly this state.

**Use upstream's jump spec, not `sufficient`.** `pam_systemd_home` returns `PAM_USER_UNKNOWN` for classic `/etc/passwd` users — *not* `PAM_IGNORE` (`acquire_user_record` → `goto user_unknown`, also for `BUS_ERROR_NO_SUCH_HOME` and for homed not running). With plain `sufficient`, genuine homed auth failures also fall through and get silently retried against `pam_unix`. `pam_systemd_home(8)`'s EXAMPLE is what both `system-auth`/`password-auth` and `greetd` now use:

```
-auth      [success=done authtok_err=bad perm_denied=bad maxtries=bad default=ignore] pam_systemd_home.so
```

`account`/`password` keep `-… sufficient`, and `session` keeps `-session optional` (that one takes a reference on the home so homed does not deactivate it mid-session — omit it and the home disappears under the running session).

**Why a bracket control field, and not `sufficient`, for any module that can report "unavailable".** `auth sufficient pam_X.so` followed by `auth required pam_deny.so` collapses two distinct outcomes into one. `sufficient` treats every non-success as "ignore and continue", so `PAM_AUTHINFO_UNAVAIL` — "this authenticator is not usable right now" — reaches the application indistinguishable from a real `PAM_AUTH_ERR` once `pam_deny.so` closes the stack. dakota paid for this with fprintd (`ddc37d7`, its issue #674): a reader present but no prints enrolled returns `PAM_AUTHINFO_UNAVAIL`, GDM saw a generic failure instead of `ServiceUnavailable`, and GNOME Shell — which suppresses retries only for *unavailable* services — restarted `gdm-fingerprint` every few seconds, interrupting password entry at the greeter and lock screen. The fix is a control field that terminates the stack on that one result, so it survives as the return value:

```
auth  [success=done default=ignore authinfo_unavail=done]  pam_fprintd.so
```

A no-match still falls through to `pam_deny.so` and is rejected as before. Accepted tradeoff upstream: pam_fprintd reports its 30 s verification timeout as `PAM_AUTHINFO_UNAVAIL` too, so an enrolled user who idles past it gets a silent stop rather than a restart loop (`timeout=` is the knob).

**krytis has the identical shape — and must not copy the identical fix.** `elements/config/u2f-config.bst:83` and `:109` are `auth sufficient pam_u2f.so cue pinverification`, with `auth required pam_deny.so` closing both stacks (`:86`, `:112`); `authinfo_unavail` appears nowhere in the repo. Here the swallow is load-bearing. `pam_u2f` returns `PAM_AUTHINFO_UNAVAIL` whenever the per-user authfile cannot be opened — for a homed user on console login the home is still unmounted (§ *pam_u2f structurally cannot serve homed login* above; `u2f-config.bst:19-31` documents exactly this), and for *any* user with no key enrolled the file simply does not exist. `sufficient` ignoring that is what lets the stack fall through to `pam_systemd_home.so` and `pam_unix.so`. Adding `authinfo_unavail=done` would end the auth phase with `PAM_AUTHINFO_UNAVAIL` on every homed console login and on every `sudo` by an unenrolled account. What krytis forfeits by keeping `sufficient` is only the ability to tell a caller "no token present" apart from "wrong credential" — relevant if a krytis agent ever grows fprintd-style retry behaviour, not a reason to touch the stack now.

**Override mechanics, same commit: a separate element, never a junction patch.** dakota shipped the replacement `/etc/pam.d/fingerprint-auth` as its own `kind: manual` element that `depends` on `freedesktop-sdk.bst:components/linux-pam.bst` and whitelists the overlap, rather than patching the file through the junction — because the stock PAM file is a *source* of `linux-pam.bst`, so touching it there invalidates that element's cache key and cascades a rebuild of the whole runtime. Staging after the stock file wins the compose overlap deterministically. krytis already builds `u2f-config.bst` exactly this way (`depends: core/pam-u2f.bst`, `overlap-whitelist: /etc/pam.d/{system-auth,password-auth}` — `files/fakecap-manifest.tsv:551-552` shows both `components/linux-pam.bst` and `config/u2f-config.bst` claiming `/etc/pam.d/system-auth`); the rebuild-cascade reason is the part that was undocumented.

**Verifying a PAM stack edit without root or a reboot.** Extract the heredoc from the `.bst` element, drop it into `/etc/pam.d/` inside a `podman run` of the built image, and drive real `pam_authenticate()`/`pam_acct_mgmt()` calls with a `ctypes` conversation function. Always include a **negative control** — corrupt one token in the jump spec (`authtok_err=bogus`) and confirm the run flips to `PAM_SERVICE_ERR (3)`; without it a "Success" proves nothing, since libpam happily ignores plenty of mistakes. Two ctypes gotchas: set `libc.calloc`/`libc.strdup` `restype` to `c_void_p` (the default `c_int` truncates the pointer and segfaults), and remember `strings` defaults to a 4-char minimum, so libpam's short action tokens `ok`/`bad`/`die` only show up under `strings -n 2`.

**Test against a LIVE homed, not just an absent one.** A plain `podman run` has no homed at all, so `pam_systemd_home` takes the *no-bus* path — `acquire_user_record` never reaches homed and returns `PAM_USER_UNKNOWN` early. That is a different code path from the one a real krytis box exercises, where homed **is** running (freedesktop-sdk's `vm/config/systemd-homed-firstboot.bst`, pulled in by `elements/stacks/base-system.bst`; krytis's own `elements/config/systemd-firstboot.bst` only drops a `10-krytis.conf` override on top of it) and returns `BUS_ERROR_NO_SUCH_HOME` for a non-homed user. Both end at `PAM_USER_UNKNOWN`, so `default=ignore` covers both — but proving the second one needs homed actually on the bus. You do not need PID-1 systemd, a VM, LUKS, a loop device, or a security key for that; a rootless container is enough:

```bash
mkdir -p /run/dbus /var/lib/systemd/home
dbus-daemon --system --fork --nopidfile
/usr/lib/systemd/systemd-userdbd &
/usr/lib/systemd/systemd-homed &
busctl --system status org.freedesktop.home1        # expect PID/Comm=systemd-homed
busctl --system call org.freedesktop.home1 /org/freedesktop/home1 \
  org.freedesktop.home1.Manager ListHomes           # expect: a(susussso) 0
```

`--cap-add=all` is needed; `Failed to allocate memory pressure watch` and the `Unknown group "netdev"` dbus warning are both benign in a container.

**`homectl` has a PID-1 guard that `busctl` does not.** Inside that container `homectl list` fails with `System has not been booted with systemd as init system (PID 1). Can't operate.` even though homed is live on the bus — which is why the liveness check above uses `busctl`. Krytis always boots systemd so `homectl` is fine in production, and `mise fido2:enroll`'s `is_homed_user()` degrades in the safe direction if it ever isn't (detection fails → classic path → you get the pam_u2f credential and notice the missing homed one). Do not "fix" this by switching detection to `busctl` parsing; the guard is not reachable on a real deployment.

**Also drive `sudo` and `login`, not just `system-auth` directly** — they `include` it, and an ordering mistake can show up only through the wrapper. One caveat: a `sudo` probe run as root returns `Success` for *any* password because `pam_rootok.so` is first, so that row proves nothing; test `sudo` as an unprivileged user, or rely on the `system-auth` row it includes.

**Known gap, not a regression — but NOT moot for homed login, contrary to what this section used to say (see #782).** `pam_systemd_home` sets `PAM_AUTHTOK` for downstream modules *only if a password was actually used*. A FIDO2-only homed login therefore left `pam_gnome_keyring`/`pam_oo7` with no token and the keyring locked — the same shape as the pam_oo7 problem below, tracked in #129. #759/#532 close the FIDO2-specific case by retiring the homed FIDO2 login credential entirely, so a homed login is always a password login and `PAM_AUTHTOK` is always set on the pam handle. That much was verified against `pam_systemd_home.c` source. What #759/#532 did **not** fix, and what this file previously claimed it did: `pam_oo7.so`'s own `auth`-phase line *still* never ran for a homed user, because `-auth [success=done …] pam_systemd_home.so` terminated the whole auth phase on success regardless of *why* it succeeded — password or FIDO2 makes no difference to that jump. #782 fixed that separately by moving greetd's jump to `success=1`; see the dedicated section below for the mechanics. The general pam_oo7-needs-a-password gap tracked in #129 still applies to anything else that can authenticate without one.

## #759/#532 — retired the homed FIDO2 login credential; homed login is password-only

**Decision applied 2026-09-07.** Two issues turned out to be the same root cause: #759 (systemd-homed prompts for a FIDO2 PIN before checking the key is even plugged in, both at the greeter and for `sudo`) and #532 (a FIDO2-only homed login leaves the login keyring locked because `pam_unix` never runs to populate `PAM_AUTHTOK`). Both trace to the same thing — a homed user having a FIDO2 *login* credential enrolled at all (`homectl update <user> --fido2-device=auto`, added by #411). Fixing either symptom without removing the credential just trades one bad UX for the other.

**Root cause, source-verified against systemd 261.2** (`src/home/homework-fido2.c:fido2_use_token()`):

```c
if (salt->client_pin > 0) {
        if (strv_isempty(secret->token_pin))
                return -ENOANO;      // returns BEFORE any libfido2 call
        flags |= FIDO2ENROLL_PIN;
}
...
r = fido2_use_hmac_hash(NULL, "io.systemd.home", ...);   // device enumeration happens in here
```

The `-ENOANO` short-circuit fires off enrollment metadata alone — no USB/HID enumeration happens until *after* a PIN has been collected via the pam conversation. Reproduced live (`lily`, homed, `fido2HmacCredential` enrolled, `fido2-token -L` empty):

```
$ sudo -k -v
[sudo] Please confirm presence on security token of user lily.
[sudo: authenticate] Security token PIN: ****
[sudo error] Security token of user lily not inserted.
[sudo: authenticate] Try again with password:
```

There is no `pam_systemd_home(8)` option to change this, and it is not unique to homed — [systemd/systemd#32615](https://github.com/systemd/systemd/issues/32615) is the same ask against `systemd-cryptsetup`. Poettering answered on 2024-05-02 that it is "not as easy as it might sound" (USB enumeration timing at boot), and it has had no activity since; it is still open, as of 2026-10-15. `pam_u2f`, by contrast, checks device presence (`fido_dev_info_manifest`) before ever prompting for a PIN (`util.c:do_authentication()`) — confirmed empirically too, it never triggered a prompt with no device present.

**Fix: stop enrolling the homed login credential; remove any that already exist.** `files/fido2-tasks/fido2/enroll` no longer runs `homectl update --fido2-device=auto` at all. Instead, if it finds an existing `fido2HmacCredential` on the user's home record (left over from before this decision, or hand-enrolled against the grain), it removes it with `homectl update "$USER" --fido2-device=` — an empty value is homed's remove syntax (`parse_fido2_device_field()` unconditionally calls `drop_from_identity("fido2HmacCredential", "fido2HmacSalt")`, then only re-adds if the value is non-empty). Removal needs **no** account password — unlike enrollment, it does not re-key the LUKS/fscrypt slots (`and_change_password` is only set when `arg_fido2_device` ends up non-empty), so this is safe for a script to do unprompted. Verified live: `homectl update lily --fido2-device=` returned immediately with no prompt, `fido2HmacCredential` was gone from the JSON record afterward, and a follow-up `sudo -k -v` went straight to `Password:` with no PIN/presence detour at all.

**Consequence, accepted deliberately:** systemd-homed users lose "touch key to log in" at the greeter entirely — login is password-only. This is not a new restriction in practice: `config/greetd-config.bst`'s `pam_u2f` line has been commented out since #585 anyway (a different keyring-lock hazard), so the greeter has been password-only for everyone already. What changes is that a homed user's login can no longer even *attempt* FIDO2 and hit the PIN-before-presence detour. `sudo`/polkit are unaffected either way — that FIDO2 factor comes from `pam_u2f` on `system-auth`, a completely separate credential that already does device-presence checking correctly.

**`docs/skills/fido2.md`'s enrollment table drops the homed-login row** accordingly — see that file. No PAM-stack change was needed for any of this: `pam_systemd_home`'s jump line in `greetd`/`system-auth` is unchanged, because the fix is entirely at the enrollment layer (never create the credential that made it try FIDO2 at all).

**Update, #784:** "`sudo`/polkit are unaffected either way" above is true only in the narrow
sense that #759/#532 didn't make anything worse for them — it does not mean pam_u2f actually
worked for sudo/polkit before this decision either. That was a separate, pre-existing bug
(module ordering, not the FIDO2-login-credential issue this section is about) — see the
dedicated #784 section below.

## #782 — pam_oo7's auth phase was still unreachable on homed success, even password-only

**Found 2026-09-09, on a live homed login.** #759/#532 made homed login password-only, and
`docs/skills/pam.md` (this file) claimed that made the pam_oo7-needs-a-password gap "moot" for
homed users. It didn't check the actual `Locked` property. It was still `b true` for the whole
session:

```
busctl --user get-property org.freedesktop.secrets \
  /org/freedesktop/secrets/collection/login org.freedesktop.Secret.Collection Locked
b true
```

Audit trail for the login showed why: `op=PAM:authentication grantors=pam_systemd_home` —
`pam_unix` and `pam_oo7` are absent from the grantor list. The greetd auth stack read, at
that point (the relevant lines only — `auth required pam_nologin.so` sits above them):

```
-auth  [success=done authtok_err=bad perm_denied=bad maxtries=bad default=ignore] pam_systemd_home.so
auth   required   pam_unix.so
auth   optional   pam_oo7.so
```

`success=done` terminates the **entire** auth phase immediately on any homed success —
password or FIDO2 makes no difference to that jump, so retiring the FIDO2 credential in
#759/#532 never touched this. `pam_unix.so` and `pam_oo7.so`'s auth line simply never execute
for a homed user.

**Why that breaks the unlock even though `PAM_AUTHTOK` gets set.** Source-verified against
`systemd/src/home/pam_systemd_home.c:acquire_home()`: on a successful password login it does
call `sym_pam_set_item(pamh, PAM_AUTHTOK, *secret->password)`, so the token really is on the
pam handle. But oo7's session-phase module (`session optional pam_oo7.so auto_start`) does not
read `PAM_AUTHTOK` live — per the existing note below (§ pam_oo7: null PAM_AUTHTOK does not
unlock, and `pam/src/lib.rs`), `pam_sm_open_session` looks for a stash that `pam_sm_authenticate`
creates for the transient login helper. If the auth-phase module never runs, there is nothing to
stash, and `auto_start` only starts the daemon — it can't unlock with a token it never receives.

**Fix: `success=1`, not `success=done`.** PAM's numeric skip action skips exactly N modules
that follow, then continues the stack — unlike `done`, which ends the phase outright. With
`pam_unix.so` as the only module between `pam_systemd_home.so` and `pam_oo7.so`, `success=1`
skips just that one (same as `done` did — a homed user's password is already verified by
homed, and nss_systemd would let `pam_unix` pass too via the privileged hash, so re-running it
is redundant at best) and falls through naturally to `pam_oo7.so`, which is the last real line
in the stack anyway. Net effect: `pam_unix.so` still never runs for a homed login (unchanged
behavior), and `pam_oo7.so` now does (the fix).

**Scope note: the password stack has the identical shape and was deliberately left alone
here.** `-password sufficient pam_systemd_home.so` also short-circuits past
`-password optional pam_oo7.so` on a homed password change (`sufficient` ≈
`[success=done new_authtok_reqd=done default=ignore]`) — so a homed user who changes their
password via `homectl`/`passwd` would have their login keyring silently left encrypted under
the *old* password, re-locking it on every subsequent login. Same mechanism, different
trigger (password change, not login), not verified live, and not part of #782's fix.

**The `passwd` route was worse than that: it never reached pam_oo7 at all, homed or not**
(dakota `05cc23e`, mined 2026-11-15; fixed in #1620). That `-password optional pam_oo7.so`
line lived only in greetd's own stack (`elements/config/greetd-config.bst`). `/usr/bin/passwd`
uses `/etc/pam.d/passwd`, and fdsdk's `components/shadow.bst` ships shadow-utils' stock
file: three `include system-auth` lines (checked with `cat /etc/pam.d/passwd` on a live
krytis, 2026-11-15). Appending a pam_oo7 line after that include doesn't work. Under
`include`, system-auth's `password sufficient pam_unix.so` (`elements/config/u2f-config.bst`)
ends the **whole** stack on success, so the appended line never runs. A password change then
leaves the login keyring sealed with the old password, and it stays locked at every later
login.

`elements/config/u2f-config.bst` now ships `/etc/pam.d/passwd` with
`password substack system-auth` and then `-password optional pam_oo7.so`. `substack` keeps
that early return inside system-auth, so the pam_oo7 line runs and sends PAM_OLDAUTHTOK and
PAM_AUTHTOK (both set by pam_unix) to the user's running oo7-daemon. It also contains a
homed user's `pam_systemd_home` success, which covers the `passwd` half of the paragraph
above. `homectl passwd` doesn't go through PAM, so that half stays open. Dakota passes
`use_authtok` to pam_oo7 there. Krytis doesn't, matching greetd's password line (see the
comment beside it). auth and account stay `include`, because nothing follows them.

**`mise run passwd-keyring-test` proves it end to end** (passed 2026-11-15):

1. A lingering user's manager runs `oo7-daemon --login` with the old password on stdin, and
   `secret-tool store` writes one item.
2. `/usr/bin/passwd` runs on a pty.
3. The test requires pam_oo7's own `PAM_UPDATE_AUTHTOK phase` journal line, the daemon's
   `Successfully changed password for 1 collection(s)`, and the item to read back through a
   fresh daemon given the new password but not the old one.
4. A negative control restores the include-only stack and requires that pam_oo7 never ran
   and the keyring stayed on the previous password.

Three things cost runs, and they apply to any oo7 test:

- **The daemon writes the keyring only once it holds an item, and under `keyrings/v1/`.**
  `oo7-daemon --login` on a fresh account creates the login collection in memory ("Creating
  new keyring", "Dispatching 0 items"). `~/.local/share/keyrings/v1/login.keyring` appears
  only after something is stored. It isn't gnome-keyring's `keyrings/login.keyring`.
- **A lingering user manager starts the real `oo7-daemon.service`, and a second daemon breaks
  the PAM socket.** While the test's daemon held `org.freedesktop.secrets`, the unit failed
  with `NameTaken` and restarted on failure. Each attempt binds `/run/user/<uid>/oo7-pam.sock`
  *before* it claims the bus name, so it replaced the live daemon's socket with one nobody
  listened on. pam_oo7 then logged `Failed to connect to daemon socket: Connection refused`,
  and `passwd` still succeeded. Stop the unit and `systemctl --user mask --runtime` it
  first. On a real system only one daemon runs, so this is a test hazard, not a shipped bug.
- **A daemon given the wrong password stays up with the collection locked.** "The unit is
  still active" passed for both the new and the old password. Only reading an item back
  tells them apart.

## #784 — pam_u2f was unreachable for sudo/polkit too, via the same `success=done` short-circuit

**Found 2026-09-09, right after #782, on the same live system.** A homed user's `sudo su` went
straight to a password prompt with **no FIDO2 attempt at all**, despite a key enrolled
(`mise fido2:status` showed `lily: 1 key(s)` under pam_u2f). `docs/skills/pam.md` (this file,
line 79 as it read before this section) claimed pam_u2f "is still right for a homed user's
sudo/polkit: by then the home is mounted, so the per-user authfile is readable." Never
checked live.

Journal correlated exactly with the `sudo` attempt:
```
systemd-homed: lily: changing state active → authenticating-for-acquire
systemd-homework: Discovered used LUKS device /dev/mapper/home-lily, and validated password.
systemd-homework: Successfully re-activated LUKS device.
systemd-homed: Home lily is signed exclusively by our key, accepting.
```
`pam_systemd_home` was doing full homed/LUKS verification on every `sudo` call —
`pam_u2f` never got a turn.

**Root cause: same `success=done` short-circuit as #782, different file
(`elements/config/u2f-config.bst`'s `system-auth`/`password-auth`), different mechanism.**
`pam_systemd_home` ran *first*, ahead of `pam_u2f.so`:
```
-auth  [success=done authtok_err=bad perm_denied=bad maxtries=bad default=ignore] pam_systemd_home.so
auth   sufficient   pam_u2f.so cue pinverification
```
For a homed user it always succeeds via password (no homed FIDO2 login credential exists
post-#759/#532), and `success=done` ends the whole auth phase immediately — `pam_u2f.so`, the
very next line, never runs. Unlike #782, there was nothing to skip *past* to reach it —
`pam_u2f.so` was already the immediately-following module, so a numeric `success=N` skip
would not help here. The fix is a **reorder**, not a skip-count change.

**Fix: `pam_u2f.so` now runs before `pam_systemd_home.so`.**
```
auth   sufficient   pam_u2f.so cue pinverification
-auth  [success=done authtok_err=bad perm_denied=bad maxtries=bad default=ignore] pam_systemd_home.so
```
Safe on all three paths this stack serves, verified against each:

- **sudo/polkit** (home already mounted): `pam_u2f` now actually gets a chance and can succeed
  alone on a key touch — the intended UX, previously impossible for any homed user.
- **console `login`** (home not yet mounted): per § *pam_u2f structurally cannot serve homed
  login* above, `pam_u2f`'s per-user authfile lives inside the still-unmounted home, so
  `open()` fails with `ENOENT` → `PAM_AUTHINFO_UNAVAIL` regardless of stack position. It falls
  through to `pam_systemd_home` exactly as before. `pam_u2f` also checks device presence
  (`fido_dev_info_manifest`) before ever prompting for a PIN, so reordering does not
  reintroduce the PIN-before-presence detour #759/#532 removed.
- **classic (non-homed) users**: `pam_systemd_home` returns `PAM_USER_UNKNOWN` →
  `default=ignore` → falls through to `pam_unix` exactly as before; `pam_u2f` running first
  changes nothing for them since it already ran before `pam_systemd_home` in relative terms —
  the only line that moved is `pam_systemd_home`'s.

**Why `system-auth` keeps `success=done` while `greetd` moved to `success=1` (#782).** The two
stacks now differ deliberately. `greetd` needs the phase to *continue* after a homed success so
`pam_oo7.so` gets its auth turn; `system-auth`/`password-auth` have no pam_oo7 line at all, and
everything after `pam_systemd_home.so` there (`pam_unix.so`, `pam_deny.so`) is exactly what a
successful homed auth should skip. Do not "harmonise" the two jump specs — see #782 above for
what `success=1` is buying, and note that its skip count is tied to `pam_unix.so` being the one
module between homed and oo7.

**Not covered by this fix: `greetd`.** No reorder was applied there because `pam_u2f` is
commented out entirely (#585, unrelated keyring-lock hazard) — nothing to reorder. If #585 is
ever resolved and pam_u2f re-enabled at the greeter, the unmounted-home fail-closed behavior
should make its position moot (same reasoning as the console-`login` bullet above), but verify
live before assuming — and mind #782's `success=1`: re-inserting `pam_u2f.so` *between*
`pam_systemd_home.so` and `pam_unix.so` would silently change which module the skip count
lands on, letting `pam_unix.so` run on homed success instead of being skipped.

## pam_oo7: null PAM_AUTHTOK does not unlock

`pam_oo7.so` called from `pam_sm_authenticate` with a null `PAM_AUTHTOK` (i.e. no password collected) does **not** unlock the Login collection. Null ≠ empty string — pam_oo7 treats null as "no credentials provided" and skips unlock entirely.

**FIDO2 impact:** `pam_u2f sufficient` short-circuits the PAM auth stack. If pam_u2f succeeds, pam_oo7's `auth` phase never runs. Reordering pam_oo7 before pam_u2f doesn't help — pam_oo7 auth runs but still receives null PAM_AUTHTOK (pam_u2f does not set it).

Result: on FIDO2 login, the oo7 Login collection stays locked all session.

## oo7 `default` alias on a locked collection

**A locked Login still answers `ReadAlias default`.** This section used to say the opposite
(aliases only load for an unlocked collection), and blamed that for Ghostty crashing at
session start on FIDO2 login. Measured at oo7 `bf367dca` by `mise run oo7-portal-test` T2
(2026-10-02): a Login keyring **discovered on disk** and left locked (daemon started with no
login secret) is set up as `Setting up collection 'login' (alias: default).`, and
`ReadAlias default` returns `/org/freedesktop/secrets/collection/login` while `Locked` is
`true`. The source agrees: `server/src/service/mod.rs::load_keyring` (linux-credentials/oo7)
assigns `default` to the `login` keyring before it tries to unlock it. The created-locked case
resolves the same way (data point under § oo7's collection path, below).

What a locked Login does hide is its **items**: `SearchItems` returns them in the locked list,
which libsecret reads as "no such secret" (#585, `docs/design/secrets-service.md` § New
blocker found while testing: a locked oo7 collection is invisible, not prompt-worthy). That,
not a missing alias, is the better explanation for the Ghostty instability.

### Revalidated 2026-08-12 against upstream `main` + Fedora's F45 rollout — still open, not a regression

Re-checked this against current `linux-credentials/oo7` `main` (post-0.7.0-alpha) while cross-referencing Fedora's [F45 "oo7 Secrets Service Provider" change](https://fedoraproject.org/wiki/Changes/oo7_Secrets_Service_Provider) (system-wide default for F45, FESCo-approved). The mechanics above are **not stale**:

- `pam/src/lib.rs::get_auth_token_internal` still returns `Err(PAM_SYSTEM_ERR)` on a null `PAM_AUTHTOK` pointer; `pam_sm_authenticate` still treats that as "nothing to stash" and returns `PAM_SUCCESS` without stashing, so `pam_sm_open_session` finds no stashed password and skips the unlock send entirely. Same behavior, verified against source, not inferred from the bug report.
- This is genuinely unresolved upstream, not just untriaged: [oo7#506](https://github.com/linux-credentials/oo7/issues/506) is a maintainer discussion on passwordless/FIDO2 keyring unlock, still active as of 2026-08-02. Maintainer's stance is to wait on `credentiald` and a systemd PR to mature before deciding a direction — there is no near-term fix in flight. **Still open as of 2026-10-11.** On 2026-09-14 AdrianVovk (not a listed oo7 maintainer) wrote that upstream is building display-manager and systemd-homed support to make this work via oo7's existing systemd-credential support, and advised against adding any new unlock method meanwhile. On 2026-10-07 a commenter proposed a FIDO2 `hmac-secret` path; nothing has been merged.
- **Not a regression vs. gnome-keyring** — the "Known gap, not a regression" note above already covers this: gnome-keyring has the identical gap on FIDO2-only login, since neither module gets a password to unlock with. Switching to oo7 does not make this worse; it also does not fix it.

**New gap found via oo7#506** (2026-08-03 comment, not previously documented here): the *unlocked* Login collection can re-lock with **no explicit `Lock()` call** if `oo7-daemon.service` restarts mid-session — the one-shot PAM helper's memfd doesn't survive the restart, and there is no FD-store/credential-based resume yet. Reporter's trigger was a package update restarting the daemon without ending the session. Lower risk for krytis specifically since bootc updates are reboot-driven rather than live in-place restarts, but still applies to `systemctl --user restart oo7-daemon` or a crash-restart mid-session. oo7 shipped in #594 and #84 is closed, so this is a live property of the image, not a hypothetical — it is still not covered by a boot-test scenario.

**Three corrections, carried into the #594 cutover** (upstream `pam/README.md`, read 2026-08-12; written while #84 was still open, kept because each one is still the live answer):
- ~~The PAM socket is `$XDG_RUNTIME_DIR/oo7/pam.sock` (`OO7_PAM_SOCKET`-configurable) — not `oo7-pam.sock` as ArchWiki has it.~~ **Wrong — corrected 2026-08-12.** ArchWiki was right. The socket is `/run/user/<uid>/oo7-pam.sock`, still `OO7_PAM_SOCKET`-configurable. Verified three ways: read from source on **both** the 0.6.0 tag (`server/src/pam_listener/mod.rs:59`, `pam/src/socket.rs:195`) and current `main` (`server/src/pam_listener/mod.rs:100`, `pam/src/socket.rs:273`) — both sides hardcode the same `format!("/run/user/{uid}/oo7-pam.sock")` default — and observed at runtime on a built krytis image: `INFO oo7_daemon::pam_listener: PAM listener started on /run/user/1000/oo7-pam.sock`. The daemon and the PAM module agree, which is what actually matters; the earlier note would have sent a debugger to a path that never exists.
- Upstream's own `password` stack example is `password optional pam_oo7.so`, with **no `use_authtok`**. This was the correction to make: the gnome-keyring line it replaced was `-password optional pam_gnome_keyring.so use_authtok`, and `config/greetd-config.bst` now ships `-password optional pam_oo7.so` with no `use_authtok` and a comment saying why (pam_oo7's password-stack path captures old+new tokens itself; `use_authtok` would only constrain where it may read from).
- oo7 ships no ssh-agent component at all (repo layout: cargo-credential, cli, client, git-credential, pam, portal, server, kwallet — no ssh_agent crate). This was never "a different SSH_AUTH_SOCK path to switch to", and after the cutover the agent is still gcr's — `/usr/libexec/gcr-ssh-agent` from gcr-4 (`sdk/gcr.bst`), reached transitively via `desktop/noctalia.bst`, listening on `/run/user/<uid>/gcr/ssh`. See `docs/skills/fido2.md` § Point `user.signingkey` at the handle file.

**`oo7-daemon` startup capability behaviour — the scary warning is the normal case.** On a
real user session the daemon logs
`WARN oo7_daemon::capability: No process capabilities, insecure memory might get used`
and carries on. That is expected and not a failure: `server/src/capability.rs`
`drop_unnecessary_capabilities()` branches on how many capabilities the process holds, and a
plain user session holds none → `CapabilityState::None` → warn and return `Ok`. The daemon
only wanted `CAP_IPC_LOCK` so it could `mlockall()` secrets out of swap.

The trap is the middle case. With a *partial* capability set that lacks `IPC_LOCK` — exactly
what `podman run` as root gives you (~11 caps, no `IPC_LOCK`) — the ≥10-caps heuristic picks
`CapabilityState::Full`, and `set_capabilities()` then fails trying to raise `IPC_LOCK` into
the permitted set:

```
ERROR oo7_daemon: Capability error Operation not permitted (os error 1)
Error: Capability(Os { code: 1, kind: PermissionDenied, ... })
```

So `podman run --rm <image> /usr/libexec/oo7-daemon` "proves" the daemon is broken when it is
fine. Reproduce daemon behaviour with `--user 1000` (zero caps, matching a real session), or
grant `--cap-add IPC_LOCK`. Verified on a built krytis image: as uid 1000 the daemon starts,
creates a locked `Login` collection, and owns `org.freedesktop.secrets`.

**No prompter on the bus means libsecret callers hang, not fail — confirmed on krytis, with
oo7.** Previously this was inferred from pop-os/cosmic-epoch#3453 (COSMIC, gnome-keyring).
Reproduced directly: with `oo7-daemon` running and nothing owning
`org.gnome.keyring.SystemPrompter`, `secret-tool store` against the locked `Login` collection
blocked until killed at 25s and printed nothing. oo7 logged only `Client :N connected` and,
on the timeout, `disconnected`. A bus trace shows what it was waiting on:

```
org.gnome.keyring.SystemPrompter · org.gnome.keyring.internal.Prompter · BeginPrompting
/org/gnome/keyring/Prompter      · /org/gnome/keyring/Prompt/p   (oo7's Callback object)
```

So oo7's `GNOMEPrompterProxy` really does drive the GCR prompter protocol, and a missing
prompter is not a degraded mode — it is an indefinite hang in every caller, with no error
anyone would think to file. Worth remembering when triaging "the keyring is stuck": check
`busctl --user list | grep SystemPrompter` before anything else.

### 2026-09-08 investigation: "keyring won't unlock" — cause missed, corrected 2026-09-10

> **CORRECTION (2026-09-10).** The eliminations below are sound and worth keeping. The
> **headline is wrong.** The locked login collection was never explained by the
> `podman-restart.service` subuid noise — that is a real but entirely separate bug with no
> connection to the keyring. The actual cause is the `oo7-daemon-login` handoff race in
> § *Login auto-unlock is lost to a race between `oo7-daemon.service` and `pam_oo7`'s login
> helper* below, which has broken auto-unlock on **every fresh-boot login since 2026-08-14**.
>
> Why it was missed: ruling out a mid-session daemon restart (correctly) left exactly one
> hypothesis standing — *it was never unlocked in the first place* — and that hypothesis was
> never tested. The single log line that settles it is the daemon-side
> `oo7_daemon::pam_listener: Received unlock request for user:`, and the investigation only
> ever read the **pam-side** `Successfully sent secret to oo7 daemon`, which is emitted
> unconditionally and is false on the helper path. Checking a success claim against the
> receiver's own log, not the sender's, is the habit that would have caught it.

Investigated a live-system report of `gh auth status` intermittently seeing the login
collection as locked. Journal evidence from a fresh boot (`journalctl -b`), ruling things in
and out:

- **`oo7-daemon.service` did not restart mid-session** (`systemctl --user status` showed a
  single PID since login, `Invocation` ID unchanged) — the documented oo7#506 "unlocked
  collection re-locks with no explicit `Lock()` call on daemon restart" gap above does **not**
  apply to this instance.
- **No residual homed FIDO2 login credential** — `mise fido2:status` reported `lily: none`
  under "systemd-homed login credentials", confirming #759/#532's retirement (see below) is
  correctly applied on this account. Ruled out as a cause.
- **The greeter's first `pam_systemd_home` "failure" in the log is not a failure** — it is
  greetd's normal `create_session` handshake (auth attempted with no credential yet, homed
  replies "None of the supplied plaintext passwords unlock…", greetd relays the `Password:`
  prompt, the real password arrives via `post_auth_data` and succeeds a second later). Do not
  mistake this pair of lines for an authentication regression.
- **Real bug found, unrelated to the keyring:** at every login, `podman[…]: cannot find
  UID/GID for user lily: no subuid ranges found for user "lily" in /etc/subuid` — logged by
  the user's own `podman-restart.service`/`podman-auto-update.service` (started automatically
  at session start). The identical line repeats for `greeter` moments later when the greeter
  session tears down. Same root cause as `docs/skills/ci-runner.md` § Rootless podman
  subuid/subgid, except this fires unconditionally on **every boot for every account**, not
  just when a contributor happens to run `mise run runner/build`/`renovate-check`. Neither
  `lily` nor the `greeter` service account had a `/etc/subuid`/`/etc/subgid` entry on this
  system — systemd-sysusers/homed account creation does not assign one the way classic
  `useradd` does. **Fixed image-side in #780** (`elements/config/subuid-provision.bst`,
  `krytis-subuid-provision.service`) — see the dedicated entry below for what that fix
  covers and the UID-range gap in it that #852 closed.
- **Separate, noisy-but-likely-harmless bug found in passing:** every `sudo` invocation spins
  up a full `user@0.service` (root's own systemd user manager) that tries to start
  `oo7-daemon.service` for root and crash-loops it 5× in under a second — `Capability error
  Operation not permitted (os error 1)` — before hitting `start-limit-hit`. Root has no
  practical use for a Secret Service, so this is journal noise on every `sudo` call rather
  than a functional break, but it points at `oo7-daemon`'s systemd unit not handling uid 0
  cleanly. Not investigated further.

## `krytis-subuid-provision.service` excluded every systemd-homed account — the exact population it was built for (#852)

**Found 2026-09-15**, re-reading `files/subuid-provision/subuid-provision.sh` (added in #780
/ commit `9bb344b`, see the investigation above) while diagnosing an unrelated SSH wedge
(#848). The service's own commit message says it exists because a homed user hit "no subuid
ranges found" — but the script only ever provisioned accounts inside `UID_MIN..UID_MAX` from
`/etc/login.defs`, which krytis never overrides from the shadow-utils stock default:
`UID_MIN=1000`, `UID_MAX=60000`. systemd-homed's own reserved "regular home user" range —
visible via `userdbctl`'s boundary markers ("begin/end systemd-homed users") — starts at
**UID 60001**, one past that ceiling. So the range check silently skipped every homed
account, every boot, since the feature merged: the fix never actually fixed the case it was
written for.

**Fix:** a second branch for UIDs at or above 60001, gated on `userdbctl user <name>
--output=json` reporting `"disposition": "regular"` — the same field that distinguishes a
real homed identity from an NSS-only pass-through account (system services, `DynamicUser=yes`
units report no disposition at all here, so they fall through unassigned same as before).
Needs its own subuid anchor too: reusing the classic formula's `sub_uid_min=100000` base with
a ~60000 UID offset overflows `SUB_UID_MAX` almost immediately
(`(60001-1000)*65536 ≈ 3.9 billion` against a 600 million ceiling) — anchor on systemd's
separately-reserved "container users" range floor instead (524288, also visible via
`userdbctl`'s boundary markers), which has over a billion UIDs of headroom for the ~500-UID
homed range.

**Why not just extend `UID_MAX`:** the systemd-homed range (60001-60513) isn't contiguous
with the classic range and isn't guaranteed to stay a fixed width — querying `userdbctl` for
the property that actually means "this is a human login account" is correct regardless of
where systemd places the numeric boundary, rather than re-encoding a second hardcoded range
and hoping it never drifts.

**Verified** by dry-running the selection+arithmetic against this workstation's real
`getent passwd`/`userdbctl` output (a systemd-homed account, UID 60339) and against synthetic
passwd lines covering a classic account, a homed-range UID with no userdb record, and a
system account — each selected/excluded exactly as expected, with the homed account's
computed range matching the anchor formula by hand.

## Login auto-unlock is lost to a race between `oo7-daemon.service` and `pam_oo7`'s login helper

**Symptom.** After an ordinary password login the `login` collection is locked for the entire
session. Every libsecret caller is told the secret does not exist rather than being offered an
unlock (krytis#585 — there is no oo7#585; this cited the wrong tracker until #860), so `gh` fails with `HTTP 401`, `flatpak` logs `Unable to unlock default
keyring`, and nothing in the journal reads as an error — `pam_oo7` reports success.

**Confirmed on hardware 2026-09-10** against oo7 pinned at `da576e43`. The window is ~38 ms:

|Time (`journalctl -b`)|Event|
|---|---|
|`17.021573`|user manager, just spawned by `pam_systemd.so`, starts `oo7-daemon.service` (`WantedBy=default.target`)|
|`17.022609`|`pam_oo7.so auto_start` — the **next module in the same stack** — connects `/run/user/1000/oo7-pam.sock`|
|`17.022621`|`Socket not found, starting login helper`|
|`17.022960`|`oo7-daemon-login` forked|
|`17.023235`|`Successfully sent secret to oo7 daemon for user: lily` — **false**|
|~`17.060`|daemon's one-shot connect to the helper's socket fails, silently|
|`17.060742`|daemon binds `oo7-pam.sock` — 38 ms after `pam_oo7` gave up|
|`17.062261`|`Setting up collection 'login'` — locked, and stays locked|

**At the reproducing pin (`da576e43`), neither side retried, and the failure was silent on
both.**

- `pam/src/socket.rs`: `Err(e) if auto_start && e.kind() == NotFound => { start_login_helper(…)?; return Ok(()) }`. Fire-and-forget — it then reports success to PAM whether or not anything ever collects the secret.
- Before upstream `b54f8e7`, `server/src/main.rs` ran
  `read_secret_from_login_helper()` **once**, inside `inner_main` ahead of `Service::run`.
  Its failure arm was `Err(_) => return None` — no log, no retry. Absence of
  `Connected to login helper at …` in the daemon's log was the only trace.
- `server/src/login.rs`: the helper binds `/run/user/<uid>/oo7-daemon-login.sock` and polls for `HELPER_TIMEOUT_SECS = 120`, then logs `Timed out after 120s, no daemon connected` and exits 0. **That log never reaches the journal** — the helper is `execv`'d from greetd's PAM child with stderr discarded, so the process leaves no trace at all. Do not conclude from a silent journal that the helper never ran.

At that pin, the secret was handed to a helper the daemon had already stopped looking for.

**This was not intermittent, it only looked that way.** `Socket not found, starting login
helper` appeared on every fresh-boot login from 2026-08-14 until krytis shipped the downstream
fix on 2026-09-10. On the same machine the daemon logged
`pam_listener: Received unlock request for user: lily` exactly twice across four weeks of boots
— both times on re-logins into a boot where `user@1000` still lingered, so `oo7-pam.sock`
already existed and `pam_oo7` took the direct path (`Connected to daemon socket`, no helper, no
race). **Same-boot re-logins worked; first login after a boot did not.**

Builds before 2026-08-14 had a fallback that worked: `Socket not found, attempting to start
daemon` → poll → `Connected to daemon socket` ~100 ms later. Upstream replaced that
start-and-wait with the fire-and-forget helper; that is the regression.

**Triage in one command** — check the *receiver's* log, never `pam_oo7`'s success claim:

```shell
busctl --user get-property org.freedesktop.secrets \
  /org/freedesktop/secrets/collection/login \
  org.freedesktop.Secret.Collection Locked          # b true  => never unlocked
journalctl --user -b -u oo7-daemon.service | grep pam_listener
```

`PAM listener started on …` alone means no secret ever arrived. A working login also shows
`Received unlock request for user:` and `Unlocked collection:`.

**Do not "fix" this by restarting the daemon.** `systemctl --user restart oo7-daemon` cannot
help: there is no secret left anywhere to pick up, and per oo7#506 a restart drops unlocked
state anyway. Mid-session recovery is the interactive prompter only.

Ordering `pam_oo7` **before** `pam_systemd` is not a fix either: `/run/user/<uid>` does not
exist until logind registers the session, so the helper would have nowhere to bind.

### The fix upstream ships, plus krytis's ordering guard (#806)

Two halves remain deliberately independent, because either can regress on its own:

- **Upstream `b54f8e7`** — linux-credentials/oo7#615, merged 2026-10-24 — replaces the
  daemon's single connect with a bounded 500 ms async retry (`connect_to_login_helper`) and
  logs the give-up at debug instead of swallowing it. The `recvmsg` also runs asynchronously
  through `UnixStream::async_io`, and two unit tests cover a helper binding 150 ms late and
  the no-helper timeout. Krytis first pins this commit without its former downstream patch
  on 2026-10-25.
- **`oo7-daemon.service.d/10-krytis-login-helper-wait.conf`**, installed by
  `elements/desktop/oo7.bst` — an `ExecStartPre` that waits up to 500 ms for
  `%t/oo7-daemon-login.sock`. Ordering at the unit level, so a future retry regression cannot
  silently restore the race.

500 ms is an order of magnitude more than the observed 38 ms skew. The two budgets stack only
when no helper is coming at all — a manual `systemctl --user restart oo7-daemon` pays up to 1 s
before the bus name appears. Nothing blocks on that unit, and the login path pays neither,
because the helper binds within tens of milliseconds.

### `mise run oo7-login-race-test` gates it

The symptom is invisible — no error is logged on either side, and a same-boot re-login masks
it entirely — so this remains a task on the built artifact, not an investigation to redo. It
makes the daemon *win* the race deliberately: the daemon starts first, the helper appears
150 ms later. That is well outside a single connect attempt and well inside upstream's 500 ms
budget.

Pre-fix artifact:

```
==> FAIL: daemon never received the login secret (krytis#806)
    helper log:
      INFO oo7_daemon_login: Listening on /run/user/1000/oo7-daemon-login.sock
      INFO oo7_daemon_login: Timed out after 120s, no daemon connected
==> login collection Locked = b true
```

Fixed artifact (the former downstream patch and upstream `b54f8e7` have the same observable
result):

```
    INFO oo7_daemon: Connected to login helper at /run/user/1000/oo7-daemon-login.sock
    INFO oo7_daemon: Received login secret from helper
==> PASS: daemon collected the secret despite winning the race
==> login collection Locked = b false
==> oo7-login-race-test passed.
```

Two traps the task had to work around, both worth knowing before writing anything similar:

- **`OO7_PAM_SOCKET` is mandatory for isolation.** Without it the daemon under test binds the
  real `/run/user/<uid>/oo7-pam.sock`, unlinking the live daemon's listener and breaking PAM
  handoff for the rest of the boot. `XDG_DATA_HOME` alone is not enough. The rendezvous socket
  `oo7-daemon-login.sock` has no such override — both binaries hardcode it — so the task
  refuses to run when one already exists and removes its own on exit.
- **Waiting for the bus name is too early.** The daemon owns `org.freedesktop.secrets` before
  `Service::run` has set the login collection up, so a name-only wait reads back
  `Unknown object '/org/freedesktop/secrets/collection/login'`. Poll the property itself.

## oo7's collection path: `Login` on 0.6.0, `login` from 0.7.0.alpha

**Version-specific — check before hardcoding either.** On **0.6.0** oo7 derived the collection
object path from the keyring *label*, giving `/org/freedesktop/secrets/collection/Login` with a
capital L. **0.7.0.alpha uses lowercase `login`**, matching gnome-keyring, and logs
`Setting up collection 'login' (alias: default)` at startup.

**krytis is on the lowercase one.** `elements/desktop/oo7.bst` tracks oo7's release tags
(0.7.1 as of 2026-11-10; it followed `refs/heads/main` before that). Images built while it
tracked main have refs that read `v0.6.0-alpha-<n>-g<sha>`, which is not a version (see
`docs/skills/bst.md` § The track job's PR title/version). Ask the running system instead.
This works whatever the pin says, and it does not depend on journal retention:

```console
$ busctl --user --list tree org.freedesktop.secrets | grep collection/
/org/freedesktop/secrets/collection/login
/org/freedesktop/secrets/collection/login/1
…
```

Observed on `adora`, 2026-09-29, alongside the daemon's own startup line
`oo7_daemon::service: Setting up collection 'login' (alias: default).` — note the same boot
logs `creating 'Login' keyring` one line earlier: that is the keyring **label**, still
capitalised, and it is exactly what made 0.6.0 derive a capital-L path. The label did not
change; the path derivation did. So on a current image the path is
`/org/freedesktop/secrets/collection/login`, and locking it takes the full path:
`secret-tool lock --collection=/org/freedesktop/secrets/collection/login`. On libsecret
0.21.8 a bare name fails with `collection must be a full path, or the 'default' alias`
(measured 2026-10-21), so the bare-name rule below no longer holds either.
**The rest of this section is the 0.6.0 behaviour, kept as version history** —
read `Login` as `login` when running any of it against a current krytis, and read the
capital-L examples as what you will see if you ever attach to a 0.6.0-pinned image.

gnome-keyring exposes the login keyring at `/org/freedesktop/secrets/collection/login`. oo7
derives the path from the keyring *label*, so it is **`/org/freedesktop/secrets/collection/Login`**.
Anything with the lowercase path hardcoded silently fails after the swap:

```
secret-tool: No such secret collection at path: /org/freedesktop/secrets/collection/login
```

`secret-tool lock --collection=` wants the bare name, not a path — `--collection=Login` works,
`--collection=login` and `--collection=default` both fail, and passing a full object path
trips `g_dbus_connection_signal_subscribe: assertion 'object_path == NULL || …' failed`
because secret-tool prepends the prefix itself.

**Check whether the keyring is unlocked** (the answer is `b false` when unlocked):

```shell
busctl --user get-property org.freedesktop.secrets \
  /org/freedesktop/secrets/collection/Login \
  org.freedesktop.Secret.Collection Locked
```

Portable version that does not care what the collection is called, resolving the `default`
alias first:

```shell
C=$(busctl --user call org.freedesktop.secrets /org/freedesktop/secrets \
      org.freedesktop.Secret.Service ReadAlias s default | awk '{gsub(/"/,"",$2); print $2}')
busctl --user get-property org.freedesktop.secrets "$C" \
  org.freedesktop.Secret.Collection Locked
```

`Collections` on `org.freedesktop.Secret.Service` lists everything; expect the ephemeral
`…/collection/session` (always `Locked=false`) alongside `…/collection/Login`.

**Data point on the `default` alias.** On oo7 0.6.0, when the daemon *creates* the default
keyring itself (`No default collection found, creating 'Login' keyring` → `Created default
'Login' collection (locked)`), `ReadAlias default` **does** resolve to the Login path while it
is still locked. The discovered-from-disk case resolves the same way on the current pin; see
§ oo7 `default` alias on a locked collection.

## Re-locking a collection with oo7: `Lock` looks like a no-op, restart the daemon instead

`secret-tool lock --collection=Login` exits 0 and prints nothing, but the collection can stay
unlocked. Calling the D-Bus method directly shows why — oo7 0.6.0 reports **success for an
object it simultaneously says does not exist**:

```
$ busctl --user call org.freedesktop.secrets /org/freedesktop/secrets \
    org.freedesktop.Secret.Service Lock ao 1 /org/freedesktop/secrets/collection/Login
WARN oo7_daemon::service: Object: /org/freedesktop/secrets/collection/Login does not exist.
aoo 1 "/org/freedesktop/secrets/collection/Login" "/"
```

The path is returned in the "locked" array with no prompt object (`"/"`), i.e. "already
done" — while `get-property … Locked` on that same path answers fine, so the object plainly
does exist. Observed against an already-locked collection, so this is not proof that `Lock`
never works; it is enough to stop trusting a silent exit 0.

**Always confirm the state changed rather than assuming the command worked:**

```shell
secret-tool lock --collection=Login
busctl --user get-property org.freedesktop.secrets \
  /org/freedesktop/secrets/collection/Login \
  org.freedesktop.Secret.Collection Locked      # b true = it actually locked
```

**The dependable way to get back to a locked collection is to restart the daemon** —
`systemctl --user restart oo7-daemon.service`. oo7 has no FD-store/credential resume
(oo7#506), so a restart drops the unlocked state. That doubles as the mid-session re-lock
scenario worth testing anyway.

This matters when testing a prompter: **libsecret's `lookup` does request an unlock** — 
`on_lookup_searched` in `secret-methods.c` branches to the unlock path when the search returns
locked items — so "lookup did not prompt" almost always means the collection was never locked,
not that the prompter failed.

## oo7's prompter detection, and the patch krytis no longer needs

oo7 chooses between the GNOME prompter (`org.gnome.keyring.SystemPrompter`) and a CLI
prompter. When it guesses wrong, every libsecret caller gets:

```
CLI prompter failed: NameHasNoOwner: Name "org.freedesktop.secrets.CliPrompter" does not exist
```

krytis ships only oo7's `server/` and `pam/` sub-projects, not `cli/`, so nothing ever owns
that name — picking `Cli` is always fatal here, never merely suboptimal.

The old text here claimed this could not be dodged by starting the daemon later, "because the
daemon must already exist to take the login secret from the transient `oo7-daemon-login`
helper." **That is backwards, corrected 2026-09-10.** The daemon connects to the *helper*, once,
at its own startup (`server/src/main.rs`, `read_secret_from_login_helper()` ahead of
`Service::run`), and the helper holds the secret for 120 s (`server/src/login.rs`,
`HELPER_TIMEOUT_SECS`). A *modest* delay on `oo7-daemon.service` — just enough to let the helper
bind — therefore costs nothing and is one of the candidate fixes for the race in § Login
auto-unlock is lost to a race … above. Only a delay past 120 s would actually lose the login
secret.

**oo7 has now got this wrong twice, in two different ways. krytis patched the first, and
upstream fixed the second — so the tree carries no prompter-detection patch today.** All
three attempts below are history; what survives is `mise run oo7-prompter-test`, the gate.

### Attempt 1 — the daemon's own environment (`0.7.0.alpha`)

Detection read `DISPLAY`/`WAYLAND_DISPLAY` from the daemon's own process environment. Those
arrive only when the compositor imports them into the systemd user manager, but
`oo7-daemon.service` is `WantedBy=default.target`, so the manager starts it at session open —
concurrently with the compositor. A service inherits the manager environment *at start*, so
the daemon spent the whole session believing it was headless.

### Attempt 2 — the peer's logind session (upstream `9f4de634`, closing oo7#530)

Upstream replaced that with the *calling client's* session type, resolved via logind
`GetSessionByPID` → `Session.Type`. Better in principle — it answers per-caller, so a real tty
client correctly gets a CLI prompter — but **it resolves to nothing at all on a
systemd-managed session**, which is exactly what krytis runs.

A login session's cgroup (`session-N.scope`) holds only the session *leader*. The compositor
and everything it launches are user units under `user@<uid>.service`, outside that scope, so
logind cannot attribute them:

```
$ loginctl show-session 8 -p Scope -p Type
Scope=session-8.scope
Type=wayland
$ cat /proc/$(pgrep -x niri)/cgroup     # measured under niri, before #1567
0::/user.slice/user-1000.slice/user@1000.service/session.slice/niri.service
$ busctl --system call org.freedesktop.login1 /org/freedesktop/login1 \
    org.freedesktop.login1.Manager GetSessionByPID u $(pgrep -x niri)
Call failed: PID 39347 does not belong to any known session
```

Measured on a booted krytis system: the lookup succeeds **only** for PIDs inside
`session-8.scope` (greetd's `--session-worker`, → `"wayland"`) and fails for the compositor (`niri` then, `umbriel.service` now: same `session.slice` placement),
`noctalia` and `oo7-daemon` alike. `SessionType::from_logind` returns `None`,
`.unwrap_or(SessionType::Unspecified)` makes it non-graphical, and the CLI prompter is chosen
again. There is no environment fallback left in `server/src/` — the rework deleted every
`DISPLAY`/`XDG_SESSION_TYPE` reference.

**Generalise this beyond oo7:** `GetSessionByPID` is the wrong question to ask about a client
of a systemd user session. Any daemon that branches on it will mis-classify every graphical
app on a session where the compositor is a user unit (krytis, GNOME OS, uwsm-style setups).
`loginctl show-session -p Scope` versus the client's cgroup is the two-command check that
settles it.

### Attempt 3 — upstream fixed it, and krytis's patch is gone (2026-08-27)

krytis carried `patches/oo7/prompter-detect-session-type.patch` from 2026-08-16 until
2026-08-27, adding a `SessionType::from_env()` fallback that read `XDG_SESSION_TYPE`.
**It was deleted in #647 and that path no longer exists in the tree.** Upstream solved the same problem, better, in `f6a8624a`
("server: detect graphical sessions under systemd --user compositors", oo7#558).

`SessionType::detect()` now cascades, stopping at the first check that places the peer in a
session at all:

| step | source | why it exists |
|---|---|---|
| `from_logind(pid)` | `GetSessionByPID` | correct when the peer really is in a session scope |
| `from_environ(pid)` | `/proc/<pid>/environ` | per-peer `WAYLAND_DISPLAY`/`DISPLAY`, no logind needed |
| `from_systemd_user_environment()` | systemd `--user` manager's exported environment over D-Bus | session-wide last resort — exactly krytis's case |

Upstream's is strictly better than what krytis carried: it asks the *peer* first
(`/proc/<pid>/environ`) and only falls back to a session-wide answer, where krytis's patch
jumped straight to the daemon's own `XDG_SESSION_TYPE`. Their third step's doc comment
describes krytis's setup almost verbatim — "systemd-integrated compositors import
`WAYLAND_DISPLAY`/`DISPLAY` into it on startup … only consulted once `logind` can't place the
peer anywhere".

**How the patch's removal was noticed:** it stopped applying, and the `track-oo7` CI job went
red. A patch that suddenly refuses to apply is worth reading as a signal that upstream
reworked the same code, not just as a rebase chore — here the right move was to delete it,
not rebase it for a third time.

### What krytis used to carry

The patch added `SessionType::from_env()` (reading `XDG_SESSION_TYPE`, set by pam_systemd at
session open and inherited by the user manager) and used it **only** as a fallback:
`from_logind(pid).unwrap_or_else(SessionType::from_env)`. Kept here because the reasoning
still explains why the naive fix is wrong, and because the tty case below still applies.

| peer resolution | session type | prompter chosen |
|---|---|---|
| logind resolves the peer (tty scope) | `Tty` | `CliPrompter` |
| logind fails, `XDG_SESSION_TYPE=wayland` | `Wayland` | `BeginPrompting` → `org.gnome.keyring.SystemPrompter` |
| logind fails, `XDG_SESSION_TYPE` unset | `Unspecified` | `CliPrompter` |

Consequence worth knowing: an **ssh** client *does* land in a real session scope, so it now
resolves to `Tty` and gets the `CliPrompter` error instead of raising noctalia's panel on the
local desktop. That is upstream's intent and arguably correct; it is a behaviour change from
the attempt-1 patch, and it only bites if a secret is requested over ssh.

### `mise run oo7-prompter-test` gates it

Because oo7 has now broken this twice and then fixed it once, all via unrelated mechanisms,
the check is a task rather than an investigation. It runs the built `oo7-daemon` on a private
D-Bus session (`dbus-run-session`) with its own `XDG_DATA_HOME`/`XDG_RUNTIME_DIR`, stands a
stub in the prompter's place as the owner
of `org.gnome.keyring.SystemPrompter`, and stores a secret into the fresh (locked) `login`
collection to force a prompt. A pass is the stub being called; a fail is `CliPrompter`
appearing in the daemon or client log.

The isolation matters: it never takes `org.freedesktop.secrets` on the real session bus and
never locks the live login collection — which would make every read return "no such secret"
for the rest of the session (#585).

Measured A/B on the `c2aa2315` artifact, same session, only the patch differing — this is the
historical record from when the patch was still needed:

```
# without patches/oo7/prompter-detect-session-type.patch
==> FAIL: the GNOME prompter was never called
==> FAIL: daemon fell back to the CLI prompter (krytis#588)
    secret-tool: org.freedesktop.DBus.Error.Failed: CLI prompter failed:
    org.freedesktop.DBus.Error.NameHasNoOwner: Name
    "org.freedesktop.secrets.CliPrompter" does not exist

# with it
==> PASS: oo7-daemon reached org.gnome.keyring.SystemPrompter
```

**Current state, 2026-08-27, at ref `e830f53d` with no patch at all:**

```
==> Session: XDG_SESSION_TYPE=wayland
==> PASS: oo7-daemon reached org.gnome.keyring.SystemPrompter
==> oo7-prompter-test passed.
```

That is what made dropping the patch safe rather than hopeful: the same task that proved the
patch was *needed* now passes without it. Keep the task — it is the regression gate for a
behaviour upstream has already broken twice, and its value does not depend on krytis carrying
a patch.

krytis#588 was closed on this, 2026-08-27. The Upstream Gate note that used to sit here — reporting
the gap to oo7 needing an explicit go-ahead — is moot: upstream found and fixed it
independently in oo7#558.

### A caller with no Secret Service session gets the CLI prompter

oo7 decides the prompter per call, from the session the caller opened. `Prompt.Prompt`
looks up the sender's `OpenSession` peer info (`server/src/prompt/mod.rs` at
`e55a1b10`), and `prompter_type()` treats *no* peer info as non-graphical. So a client
that triggers a prompt without having called `OpenSession` lands on
`org.freedesktop.secrets.CliPrompter` even in a graphical session:
`CLI prompter failed: … Name "org.freedesktop.secrets.CliPrompter" does not exist`. That
reads exactly like a #588 regression, and it isn't one. Found 2026-11-04 when a test script
using libsecret's `Secret.Service.get_sync(LOAD_COLLECTIONS)` called `CreateCollection`.
With `OPEN_SESSION` added, the same call went to the GNOME prompter. `secret-tool` and real
applications open a session before they store, so they are unaffected. Before treating a
CLI-prompter error as a detection bug, check the daemon log for `Client … connected,
session:` from that caller; its absence means this.

## A locked oo7 collection returns "no such secret", not a prompt

`secret-tool lookup` against a locked oo7 collection returns **not found in 0s** — no prompt,
no error. The item is there; oo7 will not admit it exists.
`server/src/collection/mod.rs::search_inner_items` returns an empty vec whenever the keyring
is locked (same on the 0.6.0 tag and current `main`), because oo7 encrypts item attributes at
rest and cannot match them without the collection key. `SearchItems` therefore reports
`(0 unlocked, 0 locked)`, and libsecret's `on_lookup_searched` — which would otherwise branch
to the unlock path — sees nothing to unlock and reports failure.

Consequences when debugging:

- **A silent "secret not found" on oo7 is a lock symptom first, a missing-secret symptom
  second.** Check `Locked` on the collection before believing the lookup.
- **`store` still prompts** (writing needs the collection open), so the prompter can look
  perfectly healthy while every read quietly fails. Do not conclude "prompting works" from a
  successful store alone.
- gnome-keyring does not behave this way: it keeps attributes searchable while locked, which
  is what lets a client discover a locked item and request an unlock.
- **Returning every locked item as an unmatched candidate is not a safe fix.** libsecret's
  `on_lookup_searched` (`libsecret/secret-methods.c`, checked at 0.21.8) unlocks only
  `locked[0]`, and `on_lookup_unlocked` returns that item's secret without searching again.
  So a `locked` array of unmatched candidates hands the app some other item's secret. A
  correct fix has to match attributes while locked, and oo7's stored attribute hashes are
  MACs keyed with the keyring key. Reported as linux-credentials/oo7#614 (2026-10-21). On
  2026-10-26 a maintainer replied that the server cannot tell whether a locked item's
  attributes match. **Treat this as a lasting oo7 limit, not a pending fix** (accepted
  2026-11-02). Any fix needs an oo7 storage-format change or a libsecret change that unlocks
  and searches again, and neither was proposed as of 2026-11-02.

Full reproduction, source references and the effect on the #84 decision:
`docs/design/secrets-service.md` § *New blocker found while testing*.

**Shipped anyway, deliberately (2026-08-14).** krytis moved to oo7 with this bug accepted, on the basis that FIDO2 login is disabled so `pam_oo7 auto_start` unlocks at login and the collection is never locked in normal use. That removes the *usual* route to a locked collection, not the only one: a mid-session `systemctl --user restart oo7-daemon`, an explicit `secret-tool lock`, or an oo7 crash all re-lock it, and from that point every read is a silent "no such secret" until the session restarts. **When triaging "my saved passwords vanished", check `Locked` on the collection first.** See `docs/design/secrets-service.md` § *Decision* — for the accepted-risk table and the exit conditions.

## Manual unlock needs a GCR SystemPrompter — and since #594 nothing upstream provides one

Traced through `linux-credentials/oo7`'s prompter backend selection (`server/src/service/mod.rs::prompter_type`, 2026-08-12) to answer "what shows the unlock dialog on niri (then the session compositor; Umbriel since #1567 is in the same position), a non-GNOME/non-KDE compositor, when PAM auto-unlock doesn't apply?" (secondary/locked collections, `CreateCollection`, `ChangePassword`, or any manual `Unlock()` call).

**The backend choice is display-presence, not desktop-identity:**
```rust
let has_display = DISPLAY or WAYLAND_DISPLAY set;
if has_display {
    if plasma_feature_enabled && in_plasma_environment() { return Plasma; }
    return PrompterType::GNOME;   // ← default whenever a display exists and it isn't Plasma
}
PrompterType::Cli                 // ← only when there is NO display at all (headless/TTY)
```
The compositor sets `WAYLAND_DISPLAY`, so oo7 always resolves to `PrompterType::GNOME` there — **not** the `Cli`/`org.freedesktop.secrets.CliPrompter` fallback. There is no compositor-native or generic-wlroots prompter upstream; "GNOME" is the only GUI path offered to any Wayland session that isn't detected as Plasma.

**"GNOME" here means `gcr-prompter`, not GNOME Shell.** The GNOME path calls `org.gnome.keyring.SystemPrompter` (`server/src/gnome/prompter.rs`), which is a D-Bus-activated well-known name owned by `gcr-prompter` — a standalone GTK binary shipped by GCR, not part of gnome-shell. It works on any Wayland compositor, D-Bus-activates on demand (no `no_autostart` on this proxy, unlike the CLI one), and shows a plain GTK dialog. Confirmed by community reports for Sway/Hyprland: it works, but fails with "No Gcr System Prompter available" if `WAYLAND_DISPLAY`/`DISPLAY` aren't visible to the D-Bus session when it activates.

**krytis used to ship `gcr-prompter` transitively; since #594 it does not.** `gnome-keyring.bst` (`gnome-build-meta.bst:core/gnome-keyring.bst`) has a **runtime** `depends: sdk/gcr-3.bst` (checked against the staged junction source, not a local grep — see AGENTS.md's transitive-dependency warning), and that is how `gcr-prompter` reached the image for as long as gnome-keyring was the Secret Service. #594 replaced gnome-keyring with oo7 in `stacks/desktop.bst` and deliberately did **not** add `sdk/gcr-3.bst` back, so gcr-3 and `gcr-prompter` are out of the image — confirmed against `files/fakecap-manifest.tsv`, which carries no `gcr-prompter` binary. The hazard this paragraph used to warn about was real (gh178's plan never mentioned the dependency, so that attempt would have shipped a silently-failing manual-unlock path); it was closed not by re-adding gcr-3 but by shipping noctalia's native provider in the same PR. See § *Writing an `org.gnome.keyring.SystemPrompter` provider* below.

**`gcr-4` (`sdk/gcr.bst`) is not a substitute for `gcr-3` here — by upstream design, not by accident.** GCR's own `NEWS` file says it outright: `gcr 3.90.0` — *"All deprecated API has been removed, as well as most UI-related code."* / `gcr 3.92.0` — *"gcr4 will no longer ship UI libraries, i.e. gcr-gtk3 or gcr-gtk4."* Confirmed by diffing the actual tarballs krytis's junction pins (`gcr-4.4.0.1.tar.xz` vs `gcr-3.41.2.tar.xz`): GCR3 has a `ui/` directory that builds `executable('gcr-prompter', 'gcr-prompter-tool.c', …)` plus `gcr/org.gnome.keyring.SystemPrompter.service.in` (`Exec=@libexecdir@/gcr-prompter`) — a generic, D-Bus-activatable, desktop-agnostic prompter binary. **GCR4 dropped the `ui/` directory and the `.service.in` file entirely**, keeping only the library-side base class (`gcr-system-prompter.c`/`.h`, exposed as `Gcr.SystemPrompter`) and the D-Bus interface XML.

**The prompter didn't disappear in GCR4 — it moved into each desktop shell, which is the part that matters for a non-shell compositor.** `gnome-shell`'s `js/ui/components/keyring.js` subclasses `Gcr.SystemPrompter` directly: `class KeyringPrompter extends Gcr.SystemPrompter`, and `enable()` calls `Gio.DBus.session.own_name('org.gnome.keyring.SystemPrompter', …)` itself — gnome-shell *is* the D-Bus service under real GNOME, built on top of GCR4 as a library, not a separate process. KDE Plasma has its own equivalent (this is exactly why oo7's `Plasma` prompter type is a separate code path from `GNOME` in `prompt/mod.rs`). **niri has no such component.** There is no third-party or generic shell-level `Gcr.SystemPrompter` implementation for wlroots/smithay compositors — the only thing standing in for it is the legacy GCR3 `gcr-prompter` binary, which upstream GNOME itself no longer builds by default (GCR4 is what ships in current GNOME; GCR3 survives only as a compatibility package for consumers like gnome-keyring that still need the old prompter binary — krytis was one of those until #594, and is not any more).

**This is not a theoretical risk — it is a confirmed, still-open failure mode on a structurally similar non-shell compositor** (re-checked 2026-10-11). [pop-os/cosmic-epoch#3453](https://github.com/pop-os/cosmic-epoch/issues/3453) (COSMIC, wlroots-adjacent, no gnome-shell) reports exactly this: `gcr-prompter` (GCR3) *is* installed and its `.service` file *is* present, login-time PAM auto-unlock works fine, but a **mid-session** daemon restart (e.g. a package upgrade) leaves the login keyring locked with no path back — the prompter fails to activate in COSMIC's session D-Bus environment (reporter's suspected cause: missing `WAYLAND_DISPLAY`/`DISPLAY` in the D-Bus activation environment, unconfirmed), `gnome-keyring-daemon` times out after ~25s waiting on `create system prompt`, then **crashes**, leaving the libsecret caller wedged forever rather than returning a clean error. This downgrades the "Low risk" framing in the section above — the env-timing hazard is real and reproduced in the wild on a peer environment, not just theoretically low-probability from `import-environment` timing. **krytis passes this scenario (2026-11-04, booted published image `26.08.202611032058`, Umbriel session, nothing owning the name until activation):** `systemctl --user restart oo7-daemon` left Login locked, and the next `secret-tool store` activated `krytis-prompter.service` through the image's own activation file. The dialog appeared, a wrong password was rejected (`incorrect secret`) and re-prompted, and the right one unlocked Login and stored the item. The day before, `WAYLAND_DEBUG=client` in the journal showed the activated dialog as an overlay layer surface with keyboard focus, so the user manager's activation environment carries the display. **Still owed:** the same under niri.

**Longer-term architectural question, since answered by building one — twice.** The reasoning above lands on "krytis would depend indefinitely on a component upstream GNOME has already deprecated in favour of shell-owned prompters", and the answer krytis took was to stop depending on it: noctalia's fork reimplemented the small `org.gnome.keyring.SystemPrompter` D-Bus surface and linked only `GcrSecretExchange` from gcr-4 — see § *Writing an `org.gnome.keyring.SystemPrompter` provider* below. What stays true is the *diagnosis*: there is still no third-party or generic shell-level `Gcr.SystemPrompter` implementation for wlroots/smithay compositors. A prompter inside the shell left nothing to fall back to whenever noctalia was down, and upstream declined it anyway, so #1502 replaced it with a standalone one: `desktop/krytis-prompter.bst`, D-Bus-activated (`docs/design/secrets-service.md` § *A standalone prompter: krytis-prompter*).

**The env-timing risk documented in `docs/skills/desktop.md` § *Toolkit Vulkan / Wayland Environment* does not reach krytis-prompter.** That section warns the session launcher's import into the user manager fires too late for *early* D-Bus-activated services (pipewire, xdg-desktop-portal). krytis-prompter is D-Bus-activated through its `systemd --user` unit (`SystemdService=krytis-prompter.service`), so it gets the user manager's environment, but lazily, on the first `BeginPrompting`. That is the same timing that kept the old `gcr-prompter` safe: long after `import-environment`. Verified under Umbriel (above); niri is still owed.

## Writing an `org.gnome.keyring.SystemPrompter` provider: reply ordering is the whole game

The "eventual answer" above was built. A native prompter now exists on the noctalia fork
(`kitten-lily/noctalia`, branch `feat/system-prompter`, commit `ba821c7da`) — see
`docs/design/secrets-service.md` § *Status: implemented on a fork* — for scope and verification. Lessons that will
outlive that branch:

**The `BeginPrompting` method reply MUST reach the bus before the `PromptReady` it triggers.**
This is the one non-obvious requirement, and a hand-written test client will not catch it. gcr's
real client (`GcrSystemPrompt`, what gnome-keyring and seahorse use) sets up its pending async
result only once `BeginPrompting` returns; a `PromptReady` that overtakes that reply trips
`prompt_method_ready: assertion 'G_IS_SIMPLE_ASYNC_RESULT (self->pv->pending)' failed` and the
session then dies with the misleading *"Another prompt is already in progress"*. gcr's own
prompter gets this right by calling `g_dbus_method_invocation_return_value()` *before*
`prompt_next_ready()`. With `sdbus-c++`, a plain value-returning handler sends the reply only
*after* the handler returns, so `BeginPrompting` and `StopPrompting` must take a deferred
`sdbus::Result<>` and call `returnResults()` explicitly before dispatching anything.

**Test against `GcrSystemPrompt`, not a mock.** The bug above passed a bespoke test client and
failed the real one. Driving gcr's client in a forked child (its sync API spins its own
`GMainLoop`, so it cannot share a thread with a hand-pumped sdbus connection) while the parent
pumps the service is a cheap way to get a genuine interop assertion.

**`gcr-4` still ships `GcrSystemPrompter`, the server-side machinery** — only the *binary* and
its `.service` file were dropped, not the library class. Using it means implementing the
`GcrPrompt` GObject interface (property-heavy, async vfuncs); the native route reimplements the
small D-Bus surface instead and links only `GcrSecretExchange` for the `sx-aes-1` handshake, so
the secret is never a plaintext D-Bus argument. Either way, read `gcr/gcr-system-prompter.c` —
it is the authoritative spec for the wire behaviour, including that a cancelled password prompt
still replies through `gcr_secret_exchange_send()` with a NULL secret, and that the reply
strings are `""` / `"yes"` / `"no"`.

**Owning the name is conditional.** A prompter must not claim
`org.gnome.keyring.SystemPrompter` when gnome-shell or a live `gcr-prompter` already holds it;
treat `requestName` failure as "stay out of the way", not as an error.

**A D-Bus-activated prompter must subscribe before it claims the name.** Activation means
the call that started the process is already waiting, and the bus delivers it the moment
`RequestName` succeeds. A library that discards messages arriving with no subscriber
(zbus does) loses that `BeginPrompting` if the daemon claims first and subscribes after:
the caller never gets a reply, gcr's client fails with "Operation was cancelled", and an
idle-exiting daemon quits under it. krytis-prompter v0.1.0 shipped exactly this; its own
tests started the daemon before the client called, so only driving the artifact through
its activation file (`mise run krytis-prompter-test`, 2026-11-03) showed it. On the bus it
looks like `RequestName` → `AddMatch` → nothing → `ReleaseName` one idle-timeout later.
noctalia's fork prompter never hit this because it wasn't activated: it claimed the name at
startup, long before any caller. Fix and regression test:
[krytis-prompter § Activation](https://github.com/kitten-lily/krytis-prompter/blob/main/docs/skills/protocol.md#activation).

### Implementing `GcrPrompt` in Python (PyGObject) segfaults gcr: the user_data never arrives

Found by the #1502 Phase 0 spike (2026-11-03, krytis image `26.08.202611011748`: GLib
2.90.1, PyGObject 3.58.1, gcr 4.4.1, oo7-daemon 0.7.0-alpha). A Python class implementing
`Gcr.Prompt`, returned from `Gcr.SystemPrompter`'s `new-prompt` signal, gets every vfunc call,
every property and the GTK4 dialog right. Then **gcr segfaults in `on_prompt_password` the
moment the prompt completes**, so no answer ever reaches the caller, and `secret-tool` hangs.

- **Cause.** gcr calls `prompt_password_async(prompt, cancellable, callback, user_data)`.
  PyGObject hands the vfunc a `gi.CCallback` that stores gcr's `user_data` (the field
  type in `GcrPromptInterface` is annotated `closure=3`), and passes the `user_data`
  argument itself as `None`. But `Gio.AsyncReadyCallback`'s own `data` parameter has **no
  `(closure)` annotation**, unlike `GLib.SourceFunc`'s and `GLib.HFunc`'s `user_data`. So when
  you call the `CCallback`, PyGObject treats `data` as an ordinary nullable pointer and
  passes `NULL` instead of the stored value. That happens whether you call it directly or
  hand it to `Gio.Task.new`. gcr then dereferences `NULL` as its `ActivePrompt`. GLib `main`
  still lacks the annotation (`gio/giotypes.h`, checked 2026-11-03), so the gap will
  outlive a GLib bump. It hits **any** Python implementation of a GIO-style
  `*_async` vfunc that C code calls, not just gcr.
- **Proof, not a fix.** If you read the stored pointer out of PyGObject's private
  `PyGICCallback` struct (`ctypes.c_void_p.from_address(id(callback) + 32)`) and pass it as
  the third argument, the whole path works: gcr's own `GcrSystemPrompt` client gets the
  password back byte-for-byte, and oo7 unlocks, rejects a wrong password with gcr's
  *"The unlock password was incorrect"* re-prompt, and stores the item through `sx-aes-1`.
  That pins the cause, but don't ship it, because the offset depends on PyGObject's private
  layout.
- **Smaller PyGObject traps on the same path:**
  - `Gcr.SystemPrompter.new(mode, 0)`, the documented "I'll handle `new-prompt`" form, raises
    `ValueError: Invalid GType`. Use `Gcr.SystemPrompter(mode=…)`, which is what the C
    constructor's `prompt_type == 0` branch does.
  - `Gcr.SecretExchange.get_secret()` segfaults. It's bound as a list of strings.
    `begin()`, `receive()` and `send()` work, and those are the only calls a *prompter*
    needs. Only the caller side reads the secret, and a test can use `Gcr.SystemPrompt`
    for that.
- **What the spike confirmed works.** `Gcr-4.typelib`, `Gtk-4.0.typelib` and PyGObject are
  already in the image (`gnome-build-meta.bst:sdk/gcr.bst` installs the typelib, checked with
  `bst artifact list-contents`). gcr's property sync, queueing and `sx-aes-1` all behave
  once the callback fires.
- **Test-harness notes for a private bus.**
  - Set `GDK_DEBUG=no-portals`, or GTK activates a whole `xdg-desktop-portal` stack on the
    `dbus-run-session` bus.
  - With a scratch `XDG_RUNTIME_DIR`, make `WAYLAND_DISPLAY` an absolute path so the dialog
    still reaches the compositor.
  - In a fresh oo7 home, the first `store` raises an **unlock** prompt, not a
    `password-new` one. Whatever you type becomes the Login password.
  - After a dismissed unlock, oo7 correctly emits `Completed(true)`, but `secret-tool store`
    then sits idle until it is killed. So a cancel test must assert on the prompt traffic,
    not on `secret-tool` exiting.

### A Rust prompter (zbus + gtk4-rs + gtk4-layer-shell) passes against oo7 and gcr's client

This was the #1502 Phase 0 Rust spike (2026-11-03, same image as above), built after the
Python route failed. It implements the three `org.gnome.keyring.internal.Prompter` methods
by hand. It was run twice with two `sx-aes-1` backends, and both pass the same checks:
gcr's `GcrSystemPrompt` gets the password back byte for byte, oo7 unlocks, re-prompts after
a wrong password and stores the item, and `dbus-monitor` shows 11 `[sx-aes-1]` payloads and
no plaintext password. What it takes:

- **Get `sx-aes-1` from libgcr-4 over FFI, not a Rust port.** A prompter needs only
  `gcr_secret_exchange_new(NULL)`, `_begin`, `_receive` and `_send(secret | NULL, len)`.
  These are plain C calls returning transfer-full `gchar *` (free them with `g_free`), with
  no callbacks, so the PyGObject failure above can't happen here. That's about 20 lines of
  `extern "C"` behind `#[link(name = "gcr-4")]`, and the image already ships
  `libgcr-4.so.4` through `gnome-build-meta.bst:sdk/gcr.bst`. It's also what the noctalia
  fork links. The alternative is porting it, as the first run did: DH over the RFC 2409
  1536-bit group, HKDF-SHA256 and AES-128-CBC on RustCrypto crates, from oo7's
  `server/src/gnome/{crypto,secret_exchange}.rs`. That port matched oo7's known-answer
  vector, but krytis then owns the DH code. It also can't come from the `oo7` crate, whose
  public (`unstable`) crypto uses the 1024-bit Secret Service group: its prime is 128
  bytes, where `sx-aes-1` needs 192.
- **Don't use zbus's `#[interface]`/`ObjectServer` for the prompter object.** Those
  methods reply only when the handler returns, so they can't guarantee the
  `BeginPrompting` reply goes out before the `PromptReady` it triggers (see reply ordering
  above). Read method calls from `zbus::MessageStream`, then call
  `conn.reply(&header, &()).await` and only after that spawn `PromptReady`. Checked in
  `dbus-monitor`: on every session the reply went out before `PromptReady`. In zbus 6 the
  `ObjectServer` only starts on `Connection::object_server()` or `Builder::serve_at()`,
  so a raw stream doesn't race it.
- **Use one DH keypair per prompting session**, and put its public key in both the first
  `PromptReady` (reply `""`) and every later one. oo7 ignores the first payload and derives
  the key from the `public` field in the final `PromptReady` (`server/src/gnome/prompter.rs`
  at oo7 `27aa206`). gcr's client also reads the first one. One keypair works for both
  clients, as the spike's runs showed. A cancel replies `"no"` with a public-only payload,
  which is what gcr's own prompter sends (seen in `dbus-monitor`).
- **gtk4-layer-shell needs no introspection from Rust.** The `gtk4-layer-shell` crate links
  the C library directly, and krytis's `desktop/gtk4-layer-shell.bst` (`-Dintrospection=false`)
  is enough. With `WAYLAND_DEBUG=client` you can see
  `get_layer_surface(…, 3 /* overlay */, "krytis-prompter")`,
  `set_keyboard_interactivity(1)` and a `wl_keyboard.enter` on that surface. This was
  checked on **umbriel** (the session the spike ran in). To check a layer surface,
  use `WAYLAND_DEBUG=client`.
- **Footprint.** With the gcr FFI, `Cargo.lock` has 113 crates (zbus 6.2.1, gtk4 0.11.5,
  gtk4-layer-shell 0.8.1, zeroize). The RustCrypto port needed 147 crates and gave a 3.9 MB
  release binary. zbus 6 doesn't pull in tokio. Those are the crates a `cargo2`-vendored
  element has to carry.
- **Building without a dev image.** The host ships no headers or `pkg-config`. An Arch
  container with the same GTK 4.24.1, gtk4-layer-shell 1.3.0 and glibc 2.44 as the image
  builds a binary that `ldd` resolves entirely against the host's `/usr/lib`. It then runs
  on the host, next to the host's oo7.
- **Not covered by the spike:** the caller-vanished cleanup, the idle exit and theming.

## oo7 v0→v1 keyring migration is destructive on rollback

When oo7-daemon first starts, it migrates the existing gnome-keyring `login.keyring` (v0 format) to `~/.local/share/keyrings/v1/login.keyring` (oo7 v1 format) and removes the original file.

**Rolling back to gnome-keyring after oo7 has run:**
1. `~/.local/share/keyrings/login.keyring` is gone — gnome-keyring sees no Login keyring.
2. The data is in `v1/login.keyring` in oo7's format — gnome-keyring cannot read it.
3. If the secrets are not important: `rm -rf ~/.local/share/keyrings/v1/` and log out/in — PAM recreates a fresh `login.keyring`.
4. If secrets matter: run oo7-daemon temporarily (e.g. from a container with the old image), unlock the Login collection, then `secret-tool search --all ""` to extract before deleting v1/.

## gnome-keyring-daemon rescan after new login.keyring

gnome-keyring-daemon may start before PAM writes a new `login.keyring` (race condition on first login after rollback). Symptom: `ReadAlias("login")` resolves to a path, but the object at that path doesn't exist on D-Bus — the collection is listed but not mounted.

Fix: `pkill -f gnome-keyring-daemon` — it restarts via D-Bus activation, rescans the keyrings directory, and mounts the Login collection.

Note: `pkill gnome-keyring-daemon` fails silently on Linux — the process name exceeds 15 chars. Always use `pkill -f`.

## oo7 CreateCollection panics on wrong property key

Upstream bug: passing the wrong property key to `CreateCollection` causes an `unwrap()` panic instead of returning an error. Originally seen at `client/src/dbus/api/properties.rs:84:78`; the file has since been restructured (deserialization now branches on `contains_key(COLLECTION_PROPERTY_LABEL)` first), but the underlying bug is unchanged as of 2026-08-12 — the wrong key falls into the item-properties branch and panics on `map.get(ITEM_PROPERTY_LABEL).unwrap()` instead, since neither the correct nor the attempted key is present there. Re-verify the exact panic line against current `main` before citing it, not this note.

Correct key: `org.freedesktop.Secret.Collection.Label` (capital S, singular Secret)  
Wrong key: `org.freedesktop.secrets.collection.Label` (lowercase, plural) → panic

## noctalia-greeter: PAM_TEXT_INFO (FIDO2 cue) display — fixed upstream

`driveAuthConversation` in `greeter_surface.cpp` used to ACK `Info` messages with an empty response but not call `updateStatus` for them — the "Please touch your security key" cue was silently dropped. Krytis carried a local patch at `files/noctalia-greeter/0001-show-pam-info-cue.patch` (#133/#202; **deleted in #254, that directory no longer exists**) fixing this via `updateStatus` for both Info/Error, a `layoutScene` `hasStatus` check, and a `commitImmediateFrame(true)` before the blocking `postAuthData("")` recv (same pattern as `tryAuthenticate()`).

Merged upstream in noctalia-dev/main commit `26865dae` ("always allow empty passwords and surface PAM info messages"), and #254 dropped both the patch and the `kitten-lily` fork pin. `desktop/noctalia-greeter.bst` then briefly pinned upstream `main`; since #299 it uses `git_repo` with `track: v*`, i.e. upstream **release tags** — `ref: v1.5.0-0-g5a450b89` as of this writing. If a future `bst source track` update on this element regresses the cue, check whether `26865dae`'s equivalent logic survived the change.

## polkit's sandboxed PAM helper hides the FIDO2 token (polkit ≥ 127)

**PAM chain**: `polkit-1` → `system-auth` → `pam_u2f.so`. The polkit meson.build defaults to `system-auth` for non-SUSE/non-BSD Linux builds. `/etc/pam.d/polkit-1` does not exist in krytis — the file lives at `/usr/lib/pam.d/polkit-1` (pam 1.7 vendor dir); look there before concluding the service file is missing.

**polkit 127 runs that chain inside a systemd sandbox, and the sandbox makes `pam_u2f` incapable of succeeding.** Since upstream polkit#501, polkitd no longer fork/execs the setuid helper per authentication: it hands the conversation to a socket-activated unit, `polkit-agent-helper.socket` → `polkit-agent-helper@.service`. Two of that unit's hardening options are fatal for `pam_u2f`:

|Option|Effect on `pam_u2f`|
|---|---|
|`PrivateDevices=yes` (+ `DevicePolicy=strict`, `DeviceAllow=/dev/null rw`)|Private `/dev` with pseudo devices only. `/dev/hidraw*` is absent, libfido2 enumerates **zero** tokens, `pam_u2f` returns `PAM_AUTHINFO_UNAVAIL`.|
|`ProtectHome=yes`|systemd chases the `/home -> var/home` symlink when building the namespace, so **`/var/home` is inaccessible too** — the per-user authfile `~/.config/Yubico/u2f_keys` cannot be opened.|

Both fail silently. The auth phase falls through to `pam_unix` and the user sees a password prompt; `pam_u2f` itself logs nothing either way (see lesson 3 below), so the only trace is the fallthrough:

```
polkit-agent-helper-1[16850]: pam_unix(polkit-1:auth): authentication failure; ... user=lily
polkitd[912]: Operator of unix-session:3 FAILED to authenticate to gain authorization for
              action org.freedesktop.systemd1.manage-units for system-bus-name::1.165 [run0]
```

Reproduce either blocker without touching polkit, by running something under the unit's own options:

```bash
systemd-run --user -P -p PrivateDevices=yes -p DevicePolicy=strict \
    -p DeviceAllow='/dev/null rw' fido2-token -L        # no output = zero tokens
systemd-run --user -P -p ProtectHome=yes \
    wc -c ~/.config/Yubico/u2f_keys                     # Permission denied
```

**Fix (#871): `elements/config/polkit-agent-sandbox.bst`** ships `/usr/lib/systemd/system/polkit-agent-helper@.service.d/50-krytis-fido2.conf` with `PrivateDevices=no`, `DevicePolicy=closed`, `DeviceAllow=char-hidraw rw`, `ProtectHome=read-only` — and nothing else. `PrivateDevices=no` is unavoidable (a cgroup `DeviceAllow` cannot re-materialise a node that a private `/dev` never created); `DevicePolicy=closed` keeps a whitelist instead of opening `/dev` wholesale; `read-only` is all `pam_u2f` needs, since it only reads the authfile. `NoNewPrivileges`, `SystemCallFilter=@system-service`, `ProtectSystem=strict`, `RestrictAddressFamilies=AF_UNIX`, `PrivateNetwork` and the rest stay as upstream ships them. Confirm a candidate relaxation with a real CTAPHID transaction, not just enumeration: `fido2-token -I /dev/hidraw2` under the same `-p` flags.

`mise run boot-test` asserts the four merged properties on the booted image (`systemctl show 'polkit-agent-helper@boottest.service' -p PrivateDevices -p ProtectHome -p DevicePolicy -p DeviceAllow`; a template instance resolves without being started). The VM has no token, so the merged unit properties *are* the testable contract — and a drop-in is silently dead if upstream renames or restructures the unit.

**Scope of the blast radius.** Only the polkit path is affected: `sudo`, `run0`'s own PAM stack, the greeter and console login do not go through this helper. So a key that works for `sudo` looks broken for polkit, for `run0` (which authorizes via polkit), and for every GUI privilege prompt. The same sandbox breaks any PAM module needing devices, `$HOME` or an agent socket — upstream polkit#633 was filed for `pam_ssh_agent`, #622/#623 for neighbouring cases. `SSH_AUTH_SOCK` in particular is dropped deliberately and will not come back.

**The override is permanent: upstream says the drop-in *is* the fix** (as of 2026-10-02). On [polkit#622](https://github.com/polkit-org/polkit/issues/622), polkit's maintainer (jrybar-rh, 2026-05-11) reported that no solution he explored was "a way to go": each was "either … just a migration of the same problem to another part of polkit, or it would require a brand new broker-daemon for PAM which doesn't exist yet". The way forward he named is helping projects that ship such PAM modules "by providing a drop-in override for polkit". bluca, on the same issue, called Arch's `pam-u2f` package shipping `polkit-agent-helper@.service.d/pam-u2f.conf` "the correct way to solve these issues". [polkit#626](https://github.com/polkit-org/polkit/pull/626), which would have relaxed device access in the upstream unit itself, was closed unmerged. Arch's drop-in is equivalent to ours (`ProtectHome=read-only`, `PrivateDevices=no`, `DeviceAllow=char-hidraw rw` plus an explicit `/dev/urandom r`, which our `DevicePolicy=closed` already allows). #874 tracked an upstream fix and was closed on this evidence.

**Two changes look like a reason to delete the override, and are not.** polkit dropping the setuid helper entirely (polkit#704, setuid-less `pkexec`) removes the *fallback* while leaving the sandbox. Anything that merely stops `polkit-agent-helper.socket` being enabled just routes prompts back down the setuid path by accident of preset ordering. The override is what makes FIDO2 work on **both** paths. What *does* warrant re-reading it:

- a junction bump that moves polkit past 127: re-diff `polkit-agent-helper@.service` against the drop-in. `boot-test`'s assertion catches a renamed unit, not a new hardening option that blocks the token another way;
- a second PAM module in `system-auth` that needs devices, `$HOME` or a socket (see the audit-trail paragraph below for `AF_NETLINK`);
- NFC/PCSC FIDO2 tokens, which `DeviceAllow=char-hidraw rw` does not cover.

**Which path a prompt takes is decided in the agent, not in polkitd.** noctalia's polkit agent calls `polkit_agent_session_new()` / `polkit_agent_session_initiate()` (`src/dbus/polkit/polkit_agent.cpp`), i.e. libpolkit-agent-1 — and since polkit 127 that library connects to `/run/polkit/agent-helper.socket` when it is there, falling back to exec'ing the setuid `/usr/lib/polkit-1/polkit-agent-helper-1` only when it is not. So the sandbox applies exactly when the socket unit is running. On krytis it always is: the socket has an `[Install]` section and no preset rule, so the image build's `preset-all` enables it — the symlink ships in the image's own `/etc/systemd/system/sockets.target.wants/polkit-agent-helper.socket` (checked in three separate builds; it is **not** in `/usr/lib/systemd/system/sockets.target.wants/` or in `/usr/share/factory/etc/`, so do not go looking there). This is the #711 fall-through pattern that `mise run vt-owners-test` guards for kmscon, reappearing in an upstream unit.

Diagnosing the socket-vs-setuid question on a live system: `journalctl -g 'Starting polkit-agent-helper@'`. A unit start whose instance encodes the **agent's** PID (`polkit-agent-helper@0-1-<agentpid>_<n>-1000.service`) means the socket path, and therefore the sandbox. No such line around a prompt means the setuid path, where `pam_u2f` has the whole system's `/dev` and `$HOME`.

**The sandbox also silences the audit trail, which is why this is so hard to reconstruct after the fact.** `RestrictAddressFamilies=AF_UNIX` blocks `AF_NETLINK`, so libaudit inside the helper cannot reach the kernel audit socket: `polkit-agent-helper-1` emits **no** `AUDIT1100`/`AUDIT1110` PAM records at all, for success or failure. Every other consumer does — on this machine `journalctl -g 'grantors=.*pam_u2f'` returns 91 records over a month, all `exe="/usr/bin/sudo"`, `"/usr/bin/greetd"` or `"/usr/bin/login"`, and none from the polkit helper, because the helper cannot write any. So `grantors=` is a reliable way to prove *which module* granted a `sudo` or greeter authentication, and is useless for polkit until the sandbox is relaxed. Restoring those records would need `AF_NETLINK` added to `RestrictAddressFamilies`; #871 deliberately does not, since it only relaxes what `pam_u2f` needs.

**Three lessons, all paid for here:**

1. **A code audit of the agent says nothing about the helper.** This section used to read "noctalia polkit agent: FIDO2 works out of the box … No krytis config change needed for polkit FIDO2. Verified by code audit against polkit `9e4894c` and noctalia `78e528b` (issue #137)." The agent half is right and still is — noctalia wires `show-info` → `showInfoCallback` → `setSupplementary(text, false)` for the touch cue and `request` → `handleRequest` for the PIN round, so a multi-round FIDO2 conversation renders correctly. But the audit read conversation code and never ran an authentication, so it could not have caught a helper that never gets as far as a conversation. "Works out of the box" needs a live attempt behind it.
2. **`pam_u2f` reachability has bitten twice, from opposite directions.** #784 was stack ordering (`pam_systemd_home`'s `success=done` short-circuit meant `pam_u2f` never ran); #871 is process environment (`pam_u2f` runs, finds no device). "The module is in the stack and the key is enrolled" implies nothing about either.
3. **Do not read success or failure out of the absence of log lines.** `pam_u2f` logs nothing on success *and* nothing on a clean `PAM_AUTHINFO_UNAVAIL` fall-through, and polkitd logs only `FAILED to authenticate`, never the successful authorizations — so a journal with no `pam_u2f` lines and no polkitd successes is equally consistent with "worked fine for months" and "never once ran". An early draft of this section concluded from exactly that silence that polkit FIDO2 had never worked in krytis; the user had been using it. Establish which path a prompt took from the `polkit-agent-helper@` unit starts above, and establish reachability from the sandbox itself (`systemd-run` replication, `systemctl show`), not from what the journal fails to say.

## PAM file path in Freedesktop SDK

fdsdk uses an arch-specific libdir: `/usr/lib/x86_64-linux-gnu`. PAM modules must be installed to `/usr/lib/x86_64-linux-gnu/security/`. In BST variables: `pam_moduledir=%{libdir}/security`.

Do not assume `/usr/lib/security/` — that path does not exist in fdsdk images.

## `nullok_secure` is plain `nullok` on fdsdk's Linux-PAM

*Source: dakota `f95532b` (projectbluefin/dakota#1939), mined 2026-12-08. Status: open
decision, krytis unchanged as of 2026-12-08.*

`nullok_secure` is a Debian patch to `pam_unix`. Upstream Linux-PAM, which fdsdk builds,
matches `pam_unix` options by prefix (`_set_ctrl` in `modules/pam_unix/support.c`
compares each argument against the option table with `strncmp` over the option's length),
so `nullok_secure` silently means `nullok`: **any account with an empty password can
authenticate**, on every TTY and service, not only the "secure" ones the Debian option
restricts it to. freedesktop-sdk's own `linux-pam-config` `system-auth` and `password-auth` (files in
the fdsdk junction, not in this repo) use it, and krytis copied the stock lines into both files written by
`elements/config/u2f-config.bst` (the `auth … pam_unix.so try_first_pass nullok_secure`
lines).

dakota switched the **auth** lines to `nullresetok`, which accepts an empty password only
while a password change is enforced (what GNOME's "set a password at next login" uses),
and left the `password` lines alone. krytis hasn't, because the live ISO depends on the
current behaviour: the seed's `live` account has an empty password and is in `wheel`
(`live-iso.md` § Known limits), and the live session runs this same image's PAM stack.
dakota-iso had to switch its live image back to plain `nullok` after dakota's change
(dakota-iso `40fafc2f`). So adopting `nullresetok` here needs a live-only override at the
same time, tracked on #479. Until then, `nullok` is also what would let a `live` account
that survived a failed cleanup log in on an installed system.

## `pam_securetty.so` blocks root login on the kmscon VTs — because kmscon logs in over a pty

fdsdk's `/etc/pam.d/login` (from `components/shadow.bst`, `files/fakecap-manifest.tsv:535`) opens with `auth required pam_securetty.so`. That module denies **root** on any terminal not named in `/etc/securetty`, and krytis inherits both halves from fdsdk — the module at `/usr/lib/x86_64-linux-gnu/security/pam_securetty.so` (`components/linux-pam-base.bst`, manifest `:167494`) and the list at `/etc/securetty` (`components/linux-pam.bst`, manifest `:598`). Verified on a live krytis box (`ID="krytis"`): `grep -l pam_securetty /etc/pam.d/* /usr/lib/pam.d/*` returns exactly `/etc/pam.d/login`, and `/etc/securetty` is six lines, `tty1`–`tty6`.

**The non-obvious part: the VT numbers are all listed, and root still cannot log in on vt2–4.** kmscon is a terminal emulator, not a getty — it allocates a pty (`objdump -T $(command -v kmscon)` shows `grantpt`/`ptsname_r`) and runs `/bin/login -p` on the slave side, so `login` sets `PAM_TTY` to `pts/N`. pam_securetty compares that string against `/etc/securetty`, which lists no pts devices, and returns `PAM_AUTH_ERR`. `tty2` being in the file is irrelevant; nothing on the kmscon console ever presents itself as `tty2`. Confirmed live: `systemctl list-units 'kmsconvt@*'` shows `kmsconvt@tty{2,3,4}.service` active, each `ExecStart=kmscon --vt=%I --no-switchvt` (`elements/config/kmscon.bst:58` enables exactly those three).

zirconium-hawaii hit this and stripped the module wholesale (`b248c79`, "Else logging in as root is broken. pam_securetty is also just plain obsolete, and most modern distributions disable it by default") — one `sed` in each OCI image element, across **both** PAM directories because pam 1.7 splits them, plus the same line removed from its own greetd stack:

```sh
# pam_securetty breaks root login with kmscon
sed -i '/pam_securetty.so/d' /layer/etc/pam.d/* /layer/usr/lib/pam.d/*
```

**Two corrections to the obvious reading of krytis's exposure, both re-checked here.** First, the `ReserveVT` rescue console is *not* affected: `/etc/systemd/system/autovt@.service` symlinks to `getty@.service` (krytis deliberately never enables the bare `kmsconvt@` template, which would alias `autovt@` — see `elements/config/kmscon.bst:65-71`), so vt6 is a plain agetty running `login` directly on `/dev/tty6`, which *is* in `/etc/securetty`. The escape hatch `elements/config/greetd-config.bst:273-280` documents therefore still works. Second, root ships locked (`root:!unprovisioned`), so nothing is broken on a stock image. The bite is the case krytis's own docs tell you to create: an operator who sets a root password for rescue or VM debugging (`docs/skills/bootc-vm.md` § *Temporary root password for VM testing*) and then tries it on vt2–4 gets a bare authentication failure with no explanation — the password is correct and the login is refused.

## `UsePAM yes` keeps a password path open behind `PasswordAuthentication no`

`PasswordAuthentication no` on its own does **not** disable password login when
`UsePAM yes` and `KbdInteractiveAuthentication yes` are both set — which is the
shipped combination. sshd still advertises `keyboard-interactive`, and PAM answers
it with a password prompt from `pam_unix`. Measured on the krytis image:

```
# PasswordAuthentication no, KbdInteractiveAuthentication yes, UsePAM yes
debug1: Authentications that can continue: publickey,keyboard-interactive

# PasswordAuthentication no, KbdInteractiveAuthentication no, UsePAM yes
debug1: Authentications that can continue: publickey
```

So key-only SSH requires **both** to be `no`. krytis sets both in
`elements/config/ssh-auth-policy.bst` → `/etc/ssh/sshd_config.d/10-krytis-auth.conf`
(#408). Reproduce the check with `ssh -v` against a throwaway container sshd and
read the `Authentications that can continue:` line — do not infer it from the
config file.

krytis cannot drop `UsePAM yes`: it is what gives sshd `pam_u2f` and
`pam_systemd_home`, and `openssh.bst` is built `--with-pam-service=sshd` against
linux-pam's `/etc/pam.d/sshd`.

### Priority: SSH gaps are low priority — krytis is a desktop, not a server OS

Read this before spending effort on anything in the next two sections.

SSH is **opt-in and not shipped running**. `openssh.preset` contains `disable sshd.service`, nothing pulls it into `multi-user.target`, and there is no `sshd.socket` — so on a default install there is no listener at all. Verify rather than trust this note:

```bash
podman run --rm localhost/krytis:latest sh -c \
  'grep -rn sshd /usr/lib/systemd/system-preset/; ls /usr/lib/systemd/system/multi-user.target.wants/ | grep -i ssh'
```

Consequences for how you triage:

- **Never weaken a desktop-facing posture to fix an SSH-facing gap.** Re-enabling `KbdInteractiveAuthentication` to make homed-over-SSH work would trade a shipped, always-on security property for a path most users never enable. That trade is a Security Gate decision, not a default — and in the homed case it is not even necessary (see below).
- **Never reorder work to get SSH working.** Greeter, console, sudo and polkit are the paths every user hits on every boot; they come first. An SSH-only defect is not a release blocker.
- **Lockout recovery is via console**, which is why key-only SSH is an acceptable default here at all. Same reasoning already recorded in `elements/config/ssh-auth-policy.bst`.
- SSH still has to be *correct* when someone opts in — don't ship knowingly broken config, and don't delete SSH code paths as dead (see the `password-auth` note in `elements/config/u2f-config.bst`). Low priority means "do not let it set the agenda", not "do not care".

#422 (homed SSH fallback shell) was filed under exactly this policy: a real gap, correctly diagnosed, deliberately not urgent. It turned out to need no change at all — see *Verified end to end* below.

### Two consequences of key-only SSH

**Constrains homed-managed homes, but does NOT require keyboard-interactive back.**
`pam_systemd_home` cannot unlock the home from a pubkey-only login. sshd skips the
auth phase for pubkey, but it does run *account*, and that is where the module tries:
it asks homed to acquire the home with no secret, which fails, then tries to ask for
the password through the PAM conversation, which sshd cannot service with
keyboard-interactive off, and settles for "incomplete mode". So the session starts
with no `$HOME` mounted. This is the
*normal* case now, not a corner case: `docs/design/first-boot-setup.md` makes
`krytis-firstboot.service` (which runs `homectl firstboot`) the default path for
the initial account, so a fresh krytis install has a homed-managed user from boot
one, not a classic
`useradd` account (`useradd` still works for any additional accounts created
later, with plain home directories — see docs/skills/desktop.md § `/etc/skel`).

Upstream's answer is **`systemd-home-fallback-shell`**, not re-enabling
keyboard-interactive. `homectl.c` says so outright: *"if users log into a system via
ssh … SSH doesn't allow us to ask authentication questions from the PAM session stack,
and doesn't run the PAM authentication stack … homectl can be invoked as a multi-call
binary under the name 'systemd-home-fallback-shell'."* `pam_systemd_home` sets
`XDG_SESSION_INCOMPLETE=1` and, via `fallback_shell_can_work()`, `ACQUIRE_REF_ANYWAY`
when there is no `PAM_XDISPLAY` and `PAM_TTY` has no colon — i.e. exactly a TTY/SSH
login. The fallback shell then authenticates interactively, activates the home, and
execs the real shell.

**It needs no wiring — homed substitutes it automatically.** I first wrote that "nothing
in krytis wires it up, which is the actual gap"; that was wrong. While a home area is
inactive, nss_systemd rewrites the record it serves, swapping the user's real shell for
the fallback and reporting the home as `/`. Observed on real hardware:

```
$ getent passwd fido2test          # inactive home, via NSS
fido2test:x:60097:60097:fido2test:/:/usr/bin/systemd-home-fallback-shell
$ userdbctl user fido2test | grep Shell
      Shell: /usr/bin/systemd-home-fallback-shell (fallback)
$ homectl list                     # the record's real shell, for contrast
fido2test  ... inactive ... /bin/bash
```

**Verified end to end (#422): `mise run homed-ssh-fallback-test`.** It boots the image
in a VM, creates a homed user with the first-boot wizard's own `homectl` flags (LUKS
storage), puts its SSH key in the user record only
(`homectl create --ssh-authorized-keys=@<file>`), and logs in by pubkey with a pty.
Observed on systemd 261.3:

```
Please enter password for user sshfallbacktest: (press TAB for no echo)
[sshfallbacktest@… ~]$ …
home=/home/sshfallbacktest
incomplete=[]
shell=/usr/bin/bash
mount=/dev/mapper/home-sshfallbacktest[/sshfallbacktest] btrfs
state=active
```

The prompt is the fallback shell's, inside the session: the client runs with
`BatchMode=yes -o PreferredAuthentications=publickey`, so it could not have answered
one from sshd, and its log says `Authenticated to … using "publickey"`. A wrong password
re-prompts (`Password incorrect or not sufficient, please try again.`) and never
reaches a shell; the test's negative control relies on that.

What a future reader needs from that run:

- **The key goes in the user record, not `~/.ssh`.** The image's
  `20-systemd-userdb.conf` (`AuthorizedKeysCommand /usr/bin/userdbctl
  ssh-authorized-keys %u`) serves it while the home is inactive, so
  `homectl update <user> --ssh-authorized-keys=@<file>` works without activating
  anything. A key only in `~/.ssh/authorized_keys` sits inside the encrypted image
  and is invisible until something else has activated the home.
- **Commands without a tty are refused while the home is inactive** — `ssh host cmd`,
  scp, rsync, git over ssh. The fallback shell has nowhere to prompt, prints
  `Failed to acquire password: Permission denied` and exits 1; the command never runs
  against `HOME=/`. Once the home is active (another session open, or
  `homectl activate`), NSS serves the real home and shell and the same command runs
  normally with the home mounted. Observed both ways.
- **Three scary-looking journal lines appear on every such login and are expected.**
  Before anyone has typed anything:
  ```
  systemd-homework: None of the supplied plaintext passwords unlock the user record's hashed passwords.
  pam_systemd_home(sshd:account): Conversation function failed: Conversation error
  pam_systemd_home(sshd:account): Home for user <user> acquired in incomplete mode, requires later activation.
  ```
  That is the account phase's no-secret attempt from the first paragraph, not a
  failed password or a broken PAM stack.
- **No FIDO2 variant.** #422 asked for one, but krytis stopped enrolling homed FIDO2
  login credentials in #759/#532 (see § systemd-homed users above), so the fallback
  shell only ever has a password to ask for. QEMU's `u2f-emulated` device is
  U2F-only, with no CTAP2 `hmac-secret`, so the VM could not have exercised that
  path anyway.

**No PAM-driven 2FA over SSH.** `pam_u2f` runs in the keyboard-interactive path,
so disabling it removes FIDO2-via-PAM for SSH specifically (console, sudo, polkit
and the greeter are unaffected — they do not go through sshd). The replacement is
native OpenSSH security-key auth: openssh is built `--with-security-key-builtin`
and advertises `sk-ssh-ed25519@openssh.com` and
`sk-ecdsa-sha2-nistp256@openssh.com`, which authenticate over **pubkey** and need
no keyboard-interactive path. `ssh-keygen -t ed25519-sk` is the intended second
factor for SSH.

### Key-only SSH also breaks password-driven *tooling* — override with a lower-numbered drop-in

Third consequence, found in #371: any tool that drives krytis over SSH with a
password cannot work — and krytis owns one such tool, the live-ISO installer gate.
`live/src/configure-live-krytis.sh` sets `liveuser:live` with `chpasswd` (under
`DEBUG=1` only), and `mise/tasks/iso-boot-live` plus
`scripts/iso-install-fisherman.sh` then log in as `liveuser` with
`-o PreferredAuthentications=password`. Against a live session still carrying the
image's pubkey-only policy that login fails, and the failure looks like a boot or
network problem rather than a policy decision:

```
$ ssh -o PreferredAuthentications=none liveuser@127.0.0.1 -p 2224
debug1: Remote protocol version 2.0, remote software version OpenSSH_10.3
debug1: Authentications that can continue: publickey
liveuser@127.0.0.1: Permission denied (publickey).
```

sshd was up and listening the entire time — `10-krytis-auth.conf`'s two `no`s simply left
`publickey` as the only method, so a readiness probe that logs in never succeeds and the
harness reports a timeout. **Read a "SSH timeout" against a krytis guest as an auth-policy
question first, not a boot failure.** Confirm with `PreferredAuthentications=none`, which
makes sshd list the methods it will actually accept.

**No client-side mechanism rescues this.** `scripts/e2e-lib.sh`'s
`e2e_ssh_auth_init` uses `sshpass -p live` when that binary is present and
otherwise writes a private `SSH_ASKPASS` shim, exporting
`SSH_ASKPASS_REQUIRE=force` (OpenSSH 8.4+) and passing
`-o NumberOfPasswordPrompts=1`. A krytis host always takes the fallback: it is a
bootc image with no dnf and no apt, so `sshpass` cannot be installed and is
deliberately absent. Either way both mechanisms only *supply* a password —
whether sshd will accept one at all is decided server-side, so the gate still
depends on the drop-in below, not on which of the two it picked.

The intended escape hatch is the one `10-krytis-auth.conf` documents itself: `sshd_config`
`Include`s `/etc/ssh/sshd_config.d/*.conf` at line 2 and first-obtained-value wins for
these keywords, so a **lower-numbered** drop-in overrides the hardened default. For the
live ISO that is a `05-live-debug.conf` written only when the ISO is built with
`--debug`, carrying *both* keywords (`PasswordAuthentication yes` +
`KbdInteractiveAuthentication yes` — the same pairing the hardening needed, for the same
`UsePAM yes` reason). It lands in the live squashfs, never in the payload, so an installed
system stays pubkey-only and a `DEBUG=0` production ISO is unaffected.

Do **not** relax `10-krytis-auth.conf` itself to make tooling work, and do not read this as
a reason to revisit § Priority above: the fix belongs in the debug-only live environment,
which is not a krytis release artifact.

## systemd-homed disk-space management: `--auto-resize-mode` defaults to `shrink-and-grow` on LUKS2/btrfs, and an explicit `homectl resize` silently disables rebalancing

**Symptom, found on a real deployed machine (2026-09-08):** the physical disk backing
`/sysroot` was 95% full while the mounted home filesystem (`df -h /var/home/<user>`) reported
only ~90% of its own, much smaller size used. The gap was a single file,
`/sysroot/state/os/default/var/home/<user>.home` — homed's LUKS2 backing image — sized far
past what the btrfs filesystem inside it actually needed. `btrfs filesystem usage
/var/home/<user>` on the mounted fs showed a large `Device slack` figure: the btrfs
filesystem had been shrunk (by an earlier `homectl resize` or rebalance) but the *backing
loopback file* was never truncated to match, so the difference is pure dead weight on the
real disk.

**Root cause, from `man homectl`/`man homed.conf` (systemd 261):** two independent knobs, both
per-user record properties (no `homed.conf` global default exists for either — that file only
has `DefaultStorage=`/`DefaultFileSystemType=`):

- `--rebalance-weight=` (default **100**, i.e. on) makes homed periodically redistribute free
  space between active home areas and their backing storage in the background. **A resize
  turns this off**: "resizing the home area explicitly (with `homectl resize`) will implicitly
  turn off the automatic [rebalancing]" — so any one-off `homectl resize <user> <size>` an
  admin runs by hand permanently disables the self-healing background pass for that account,
  with no warning. Re-enable with `homectl update <user> --rebalance-weight=100`.
- `--auto-resize-mode=` is separate from rebalancing: `grow` expands the image to the size
  configured via `--disk-size=` on login if it is currently smaller; `shrink-and-grow`
  additionally shrinks it back on a **clean logout**, every session, to the minimum the used
  space and file system constraints permit. **It defaults to `shrink-and-grow` whenever the
  LUKS2 backend is used with btrfs inside it**, `off` otherwise — `man homectl` (systemd 261):
  *"Defaults to `shrink-and-grow`, if LUKS2/btrfs is used, otherwise is off."* krytis's homed
  accounts are exactly LUKS2 + btrfs, so every krytis home already shrinks on every clean
  logout with no configuration at all.

  **This bullet used to say the default was `off`, and that "a homed image only ever grows
  unless one of these two mechanisms is active". Both are false on systemd 261; corrected by
  #996**, which also found what the real default costs — see § A logout shrink blocks the
  next login below. The `--auto-resize-mode=shrink-and-grow` that
  `files/systemd-firstboot/firstboot-wizard.sh` passes is therefore a **no-op**: it sets the
  value homed already uses.

**Reclaiming space after the fact:** `homectl resize <user> min` (per `man homectl`, btrfs
supports this **while the user is logged in** — unlike ext4, which needs the home
deactivated/logged-out first, and xfs, which cannot shrink at all). Note this resize call
itself flips `Rebalance` to `off` per the mechanism above, so pair it with
`--rebalance-weight=100`.

**Do not "fix" this by enabling `--luks-discard=on` (online discard).** systemd's default is
`LUKS Discard: online=no offline=yes`, and its online half is right: online discard
thin-provisions the home area live, so if the *outer* filesystem fills up, the *inner* one gets
I/O errors mid-write instead of behaving like a normal disk. `--auto-resize-mode`/`--rebalance-weight`
reclaim space through explicit, bounded resize operations instead.

**The offline half is not harmless, and the wizard turns it off (#1646).** On a btrfs-hosted
image, offline discard strands space on every logout, invisibly to `du` and `stat`. See
§ Offline discard strands btrfs extents below. A home created by the first-boot wizard since
#1646 shows `online=no offline=no`. Some of the 2026-09-08 gap above may have been this too:
nothing that existed then could see it, because only the extent tree shows it.

## A logout shrink blocks the next login: "Login service stopped responding. Restart greetd."

**Symptom (`adora`, real hardware, 2026-09-29, twice — #996):** log out of the desktop, then
try to log back in at the greeter within the same boot. The password prompt accepts input,
then noctalia-greeter reports **"Login service stopped responding. Restart greetd."** Logging
in at a fresh boot always works.

**greetd is not the problem, and restarting it does not help.** `systemctl status greetd`
shows it `active (running)` the whole time. The greeter's `create_session` request blocks
inside `pam_systemd_home`, which waits on systemd-homed, which is busy running a
`systemd-homework` shrink of the user's LUKS/btrfs home image triggered by the logout that
just happened. homed serialises operations on a given home area, so the acquire cannot start
until the shrink finishes.

The diagnostic that separates the two: **a healthy `create_session` logs
`pam_systemd_home(greetd:auth): Home for user <u> successfully acquired` within about a
second.** In this failure greetd logs *nothing at all* between the greeter's request and the
greeter's own 60 s timeout:

```
09:02:01  systemd-homed:     Got notification that all sessions of user lily ended, deactivating automatically
09:02:01  systemd-homed:     lily: changing state active → deactivating
09:02:02  noctalia-greeter:  [INF] [greeter-surface] greetd: create_session for 'lily'
09:02:04  systemd-homework:  Discarded unused 11.2G.
09:02:05  systemd-homework:  Ready to resize image size 84G → 73.1G, partition size …, file system size …
          (greetd: silence)
09:03:02  noctalia-greeter:  [ERR] [greeter] greetd request 'create_session' timed out after 60100 ms
```

**Raising the greeter timeout is not a fix.** An uninterrupted shrink on the same machine
the same morning took **eleven minutes** (`08:46:49 Ready to resize image size 109G → 73.1G`
→ `08:57:48 LUKS device shrinking completed`).

**Why the shrink is that big — a per-session churn loop.** With `--disk-size=` unset, homed's
default sizing is 85% of the free space on the backing filesystem, so login grows the image
to ~109G; the `shrink-and-grow` default then shrinks it back toward the floor (~73G) at
logout. `journalctl -t systemd-homework | grep "Ready to resize"` showed the identical
`109G → 73G` line on five separate days. That is ~36 GB written and ~36 GB discarded per
session cycle, and a multi-minute window after each logout in which login is impossible.

**Diagnosing it on a live machine:**

```bash
homectl inspect <user>                          # Disk Size vs Disk Usage vs Disk Floor
journalctl -t systemd-homework -b | grep -E 'Ready to resize|shrinking completed'
journalctl -u greetd -b                         # silence == blocked in pam_systemd_home
```

**Fix, applied by #996.** Stop the oscillation rather than make the greeter wait.
`files/systemd-firstboot/firstboot-wizard.sh` now creates the initial account with:

```
--auto-resize-mode=off --rebalance-weight=off --disk-size=35%
```

On an **existing** machine the wizard has already run, so apply it by hand once (admin auth,
graphical via noctalia's polkit agent):

```bash
homectl update <user> --auto-resize-mode=off --rebalance-weight=off
homectl resize <user> <size>    # only if the current size is wrong
```

### Four facts that decide the size, and are easy to get wrong

- **`homectl update --disk-size=` does not resize anything.** homework's `update` verb
  (`src/home/homework.c`, systemd v261) never calls `home_resize`; only the `resize` verb
  does. With auto-resize off, writing `diskSize` into the record changes the image by
  nothing. The operative call is `homectl resize`.
- **`homectl resize` always needs admin auth.** `org.freedesktop.home1.resize-home` is
  `auth_admin_keep` for `allow_active` too, and there is no `resize-home-by-owner` variant.
  Nor does the update path dodge it: `diskSize` is absent from systemd's default
  `selfModifiableFields` (`src/shared/user-record.c`), so `bus_home_update_record` selects
  `update-home` (admin) rather than `update-home-by-owner` (`allow_active=yes`). This is why
  #996 shipped no GUI — see #998.
- **The LUKS2 image is allocated in full, not sparsely.** `stat` on a real
  `/var/home/<user>.home` reports allocated blocks exactly equal to apparent size, and
  growing one 84G → 150G moved `df /sysroot` used from 186G to 252G *at once*. So with
  auto-resize off the chosen size is consumed on disk immediately and nothing reclaims it.
  This is what makes homed's own 85% default unacceptable here, and it is the reverse of the
  intuition that an unused image costs nothing.
- **A percentage is relative to *free* space at creation, not to the disk.**
  `calculate_initial_image_size()` in `src/home/homework-luks.c` takes `statfs` `f_bavail` of
  the backing filesystem as the upper boundary. So `35%` self-scales and cannot over-commit,
  and it is only ever evaluated once, at creation.

**Grow and shrink are not symmetric, and the gap is three orders of magnitude.** Both
measured on `adora`, same machine, same week:

| Direction | Change | Elapsed | Why |
|---|---|---|---|
| grow | 84G → 150G | **1 s** | metadata + allocation |
| shrink | 109G → 84G | **659 s** | btrfs block-group relocation, scaling with data in use |

So guessing the size low costs a one-second `homectl resize` later; guessing high costs both
wasted disk and an 11-minute operation to undo. **Start small and grow.** That asymmetry is
the whole reason the wizard's default is well under homed's own.

### Prior art: there is no official homed tuning guide, and the only advice anyone gives is "turn it off"

Checked 2026-09-29, because this is obviously not a krytis-specific failure. **No upstream or
distro document covers homed resize performance at all:**

- [`systemd.io/HOME_DIRECTORY`](https://systemd.io/HOME_DIRECTORY/) is an on-disk *format*
  spec (LUKS2 token layout, permitted file systems). No operational guidance.
- `man homectl` is reference material: it documents what each mode does, and the one
  performance-adjacent warning it carries is about ext4 needing a logout to shrink — not
  about how long shrinking takes.
- The [ArchWiki systemd-homed page](https://wiki.archlinux.org/title/Systemd-homed) has
  installation, storage backends, SSH unlocking, rescue mounting and a Troubleshooting
  section — and **nothing** on resize or login latency.

What exists instead is a four-year trail of issue threads and forum posts that all land on
the same workaround:

| Source | Finding |
|---|---|
| [Arch BBS 281563](https://bbs.archlinux.org/viewtopic.php?id=281563) (2022, marked SOLVED) | 2.2T image / 1.2T used, login took **2 minutes**. Accepted answer: `homectl update <user> --auto-resize-mode=off --rebalance-weight=off`. Reporter: "It worked. Much faster now." This is the canonical answer for "homed login is slow". |
| [systemd#22901](https://github.com/systemd/systemd/issues/22901) | "On shutdown, homed resizes until it gets killed" — byte-for-byte the same log shape as ours, including `Allocated additional …G` and `Worker process for home <u> is still running while exiting`. Closed with no fix; the reporter's workaround was `TimeoutStopSec=infinity` drop-ins on `systemd-homed.service`/`systemd-homed-activate.service`, and he notes **the same shrink then recurs on every subsequent shutdown**. |
| [systemd#24937](https://github.com/systemd/systemd/issues/24937) | Open since 2022, still open and undiagnosed as of 2026-11-19: the image grows to fill the whole backing partition while under half full inside; reporter ran `homectl resize <u> <size>` manually "every ~week". A later commenter was **locked out** by it (`Activation failed: No space left on device`). The reporter's record shows `offline=yes` on a btrfs host, and resize-to-recover fits § Offline discard strands btrfs extents below, so it is likely the same bug mixed with auto-resize growth (#1680). |
| [systemd#27625](https://github.com/systemd/systemd/issues/27625) | Same excessive-space behaviour under `--auto-resize-mode=grow`. |
| [systemd#35719](https://github.com/systemd/systemd/issues/35719) | f2fs homes need `--auto-resize-mode=off` to activate at all. |

Two facts worth extracting, both confirmed by more than one independent report:

- **The shrink path re-allocates before it shrinks.** `Discarded unused 11.2G` → `Ready to
  resize …` → `Allocated additional 11.1G` looks like a logging bug on first read; systemd#22901
  shows the identical trio (`Discarded unused 153.2G` … `Allocated additional 153.2G`). The
  offline discard immediately before a shrink is wasted work, not a reclaim.
- **The shrink is btrfs block-group relocation**, which is why it scales with *used* data
  rather than with the amount being reclaimed. systemd#22901's kernel log shows minutes of
  `BTRFS info: relocating block group …` between the resize being announced and it
  completing. A home that is 89% full has the most data to relocate and the least to gain.

Until #996 krytis's first-boot wizard asked for the one setting every upstream thread tells
people to disable. It no longer does.

## Offline discard strands btrfs extents: a 150G home image occupied 359G

**Symptom (laptop, 2026-11-17, #1646):** the root btrfs was 95% full while `du` found only
about 235 GB. `ls`, `du` and `stat` on `/var/home/<user>.home` all said 150 GB, the home's
`Disk Size`. On disk it occupied **359 GB**: `compsize` reported 359G "Disk Usage" for 150G
"Referenced", and `filefrag` counted 559,924 extents. There were no snapshots, the file
already had the `C` (nodatacow) flag, and auto-resize had been off since #996.

**Mechanism.** systemd's default `--luks-offline-discard=yes` makes homework discard the inner
filesystem's free ranges at every deactivation (logout, shutdown). That reaches the image file
as `fallocate` punch-holes (`Discarded unused 21.7G.`). The next activation allocates the
same amount back (`Allocated additional 21.7G.`). btrfs frees an extent only when **no** byte
of it is referenced anymore. The inner filesystem's free space is scattered small ranges
inside large extents, so the punching frees almost nothing. The refill then allocates
**new** extents for the holes, while the old ones stay pinned by their still-referenced
neighbours. `nodatacow` doesn't help, because the punched ranges no longer exist to be
overwritten in place. Each cycle strands up to the discarded amount. The laptop's journal
held 78 such cycles in three months.

Unprivileged reproduction on any btrfs (`/var/tmp` on krytis):

```sh
touch img; chattr +C img
dd if=/dev/urandom of=img bs=1M count=1024 conv=fsync
for i in $(seq 0 2 255); do fallocate -p -o $((i*4))M -l 4M img; done   # punch 128 x 4M holes
for i in $(seq 0 2 255); do fallocate    -o $((i*4))M -l 4M img; done   # refill them
sudo mise run homed-image-check "$PWD/img"   # 1.0G referenced, 1.5G on disk, 137 extents
```

The punch frees **0 bytes**, and the refill takes 512 MB more. A single contiguous punch frees
space normally, because it drops whole extents. Only scattered holes strand space, and that
is exactly the pattern a filesystem's free-space discard produces.

**With auto-resize off the discard never bought anything.** The image is a fixed allocation,
and the next login refills every punched byte. So `files/systemd-firstboot/firstboot-wizard.sh`
creates the account with `--luks-offline-discard=no` since #1646. On an existing account,
`homectl update <user> --luks-offline-discard=no` stops further growth but returns nothing
already stranded.

**Seeing it.** `du` and `stat` don't show it: on the laptop both reported 150 GB, because
they count the file's own blocks, not the full extents behind them. Use:

```sh
mise run homed-image-check          # every /var/home/*.home; exit 1 above 10% overhead
homectl inspect <user> | grep 'LUKS Discard'
journalctl -t systemd-homework | grep -c 'Discarded unused'
```

`homed-image-check` reads the file's `EXTENT_DATA` items with `BTRFS_IOC_TREE_SEARCH_V2`,
the same data `compsize` reads, so it needs nothing the image doesn't ship. It re-runs itself
under sudo, because that ioctl is `CAP_SYS_ADMIN`-only. Against the reproduction above it
reports exactly the issue's `df` numbers.

**Proving the fix: `mise run homed-discard-test`.** It boots the image and creates a control
home with the default discard and a home with the wizard's flags. Both go through the same
log-in, write 16 × 24 MiB, delete every other file, log-out cycles. The control must strand
space, otherwise the VM doesn't reproduce the bug and the run fails rather than passing
vacuously. The fix home must log no discards and stay flat. First run (2026-11-19, 1 GiB
homes, 4 cycles): the control stranded 446–730 MiB per cycle and the fix home 0. The
measurement is taken after logout, with the image in its punched state, so "stranded" is
what the next login adds on top of the image's size. Measured on an active home, as on
the laptop, the same space shows up as on-disk usage above the referenced size.

**Getting the space back means rewriting the image** with the home deactivated. Done on the
laptop on 2026-11-19: copy the image to another disk, delete it, and copy it back into a
fresh `chattr +C` file. That took root free space from ~61 GB to 264 GB and the extent count
from 559,924 to 356. `btrfs filesystem defragment` on the file in ranges is the in-place
alternative; untested here. `homectl resize` to a smaller size frees only the truncated tail.

**Upstream, as of 2026-11-19:** no systemd/systemd issue diagnoses this. The closest is
[systemd#24937](https://github.com/systemd/systemd/issues/24937) (§ Prior art above), and no PR
touches homed's discard or `fallocate` handling. The watch, and the open question of whether
to report it, is #1680. systemd's policy needs any report to be human-written and
human-posted (`docs/design/upstream-ai-policies.md`).

## The lock screen authenticates through `login`, not `greetd` — and only its first password prompt is answered

**Neither this file nor `docs/skills/desktop.md` said which PAM service the locker opens
before #996.** It matters: every PAM decision made for the greeter is invisible to the lock
screen, and vice versa.

krytis ships no separate locker — no swaylock, gtklock, hyprlock or waylock is packaged or
present on a live machine. **noctalia itself is the lock screen**, an `ext-session-lock-v1`
client (`src/shell/lockscreen/lock_screen.cpp`), with umbriel as the lock server.
`noctalia.service` starts it (`elements/config/noctalia-service.bst`, #1253), and `elements/config/logind-lid.bst` states
it outright: *"Krytis ships no swayidle/hypridle/swaylock and needs none."* Lock is
reached from noctalia's own panel, the `Mod+Alt+L` keybind (`noctalia msg session lock`,
bound in `files/umbriel/binds.toml`), `loginctl lock-session`, lid close, or an idle action.

**The service name is hardcoded `"login"`** in `lock_screen.cpp` (`const std::string
pamService = "login";`), not a config key. `/etc/pam.d/login` is freedesktop-sdk's (from
`components/shadow.bst`, per `files/fakecap-manifest.tsv`) and `include`s `system-auth` in
all four phases, so the locker runs krytis's `system-auth` from
`elements/config/u2f-config.bst`. Two consequences:

- `pam_systemd_home.so` is on that path in all four phases, so homed users do unlock
  correctly.
- `auth sufficient pam_u2f.so cue pinverification` is **live on the lock screen**, unlike the
  greeter, where `elements/config/greetd-config.bst` has it commented out for #585. A FIDO2
  decision taken for `greetd` does not carry to the locker.

**[noctalia#4283](https://github.com/noctalia-dev/noctalia/issues/4283) applied to krytis as
shipped until #999.** The lock screen re-supplied the same rejected password to every
`PAM_PROMPT_ECHO_OFF`, so `pam_systemd_home`'s five retries all consumed it and a mistyped
password took 12–15 s to be reported instead of ~3 s. Upstream fixed it on 2026-10-08 in
`fbf410e2` ("prevent infinite PAM retry loops on lock screen"). That's swaylock's shape
([swaylock#447](https://github.com/swaywm/swaylock/pull/447)): a `passwordSent` flag in
`PamConversationData`, and `PAM_CONV_ERR` for any later `ECHO_OFF`. v5.2.1 predates the fix,
so krytis carried it as a backport (`07c8bc7f9`) on the `kitten-lily/noctalia` fork from
2026-10-11 until the v5.3.0 rebase on 2026-10-20. v5.3.0 contains `fbf410e2`.

**Consequence: with an enrolled FIDO2 key plugged in, the lock screen takes the PIN, not the
password.** Accepted on #999 (2026-10-11). Checked against both modules' source:

- pam_u2f runs first in `system-auth`. It sends `PAM_PROMPT_ECHO_OFF` "Please enter the PIN: "
  only when a connected authenticator matches an enrolled credential and wants a PIN
  (Yubico/pam-u2f `util.c`, `opts.pin == FIDO_OPT_TRUE`). It never sets `PAM_AUTHTOK`.
- So `pam_systemd_home` asks for "Password: " itself (`pam_systemd_home.c`, v261.3), and that
  is the second `ECHO_OFF`. The locker returns `PAM_CONV_ERR`, the module returns
  `PAM_CONV_ERR` (`default=ignore` in `system-auth`), `pam_unix` gets the same treatment, and
  the stack ends at `pam_deny`.
- With the key plugged in, type the PIN and touch the key. With no key, or no enrolled
  credential, pam_u2f doesn't prompt and the password is the first and only answer.

Before the fix, a password typed with an enrolled key plugged in was handed to the key as a
PIN. [INFERENCE, from CTAP2's PIN rules; not hardware-tested] Each such unlock spent one of the
key's PIN retries: three wrong in a row needs a replug, and eight blocks the PIN. The once-only
answer makes that case fail visibly instead.

### A FIDO2 unlock logs two account-phase errors; both are expected

Every lock-screen unlock that `pam_u2f` grants (PIN + touch) logs, from noctalia's
`pam-helper` child (#1268):

```
noctalia[…]: pam_systemd_home(login:account): Failed to acquire home for user lily: Access denied
noctalia[…]: pam_unix(login:account): setuid failed: Operation not permitted
```

The unlock succeeds and `pam_acct_mgmt` returns `PAM_SUCCESS`. Reproduced by replaying the
lock screen's account phase unprivileged (`pam_start("login", $USER)` then `pam_acct_mgmt`,
no `pam_authenticate`): `rc=0`, same two lines. Neither line is a fault:

- **`Access denied` is sd-bus, not polkit.** With no auth-phase home reference,
  `pam_systemd_home`'s account phase calls `RefHome` (`pam_systemd_home.c` `acquire_home()`,
  v261.3). `homed-manager-bus.c` registers `RefHome` with flags `0`, unlike `AcquireHome`
  (`SD_BUS_VTABLE_UNPRIVILEGED`), so sd-bus `check_access()` demands `CAP_SYS_ADMIN` and
  rejects the caller before homed sees it. `_bus_error_message()` turns any
  `SD_BUS_ERROR_ACCESS_DENIED` into the literal string "Access denied", which is why homed
  and polkitd log nothing alongside it. Reproduce with
  `busctl call org.freedesktop.home1 /org/freedesktop/home1 org.freedesktop.home1.Manager RefHome sb "$USER" false`
  as the user: `Call failed: Access denied`, home `active`. The module returns
  `PAM_SERVICE_ERR`, which `-account sufficient` ignores. This line is `LOG_ERR`, so it shows
  in `journalctl -p err`.
- **`setuid failed` is `LOG_DEBUG`.** `pam_unix`'s account phase forks to run
  `unix_chkpwd <user> chkexpiry`. The child's `setuid(0)` fails for a non-root euid, and
  linux-pam 1.7.2 logs it at debug priority in that case and carries on
  (`modules/pam_unix/pam_unix_acct.c` `_unix_run_verify_binary()`; journal `PRIORITY=7`).
  The setuid-root helper then does the expiry check and returns success.

**A password unlock logs neither line.** There the auth phase's `AcquireHome` (unprivileged)
stores `systemd-home-fd-<user>`, so the account phase short-circuits before `RefHome`, runs
homed's record checks, and ends the stack as `sufficient`. `pam_unix` account never runs. In
adora's journal, no `login:auth … successfully acquired` PID since 2026-09-01 is followed by an
account-phase line, and the first `Access denied` is 2026-09-10, the day after c2eee9f (#784)
moved `pam_u2f` ahead of `pam_systemd_home`.

**Consequence: on a FIDO2 unlock, homed's own account checks don't run.**
`pam_sm_acct_mgmt` returns at the failed `RefHome`, before `user_record_test_blocked()`, the
rate limit, and the password-change checks. The account phase then rests on `pam_nologin` and
`pam_unix` (expiry through nss_systemd's shadow view). [INFERENCE, untested: whether a homed
`expireUSec` surfaces as `sp_expire` to `unix_chkpwd`.] Accepted on #1268: the session is
already logged in, and a dedicated locker PAM service to drop one log line would need a
`kitten-lily/noctalia` fork change, since the service name is hardcoded. Note also that
noctalia's `PAM_AUTHINFO_UNAVAIL` allowance on `pam_acct_mgmt` (`src/auth/pam_authenticator.cpp`)
is never exercised on krytis: the account phase succeeds outright.

## `userdbctl` can wedge SSH pubkey auth — and any probe that only sets `ConnectTimeout`

**What:** krytis's sshd ships systemd's drop-in
`AuthorizedKeysCommand /usr/bin/userdbctl ssh-authorized-keys %u` (+
`AuthorizedKeysCommandUser root`), so **every** public-key authentication shells out to
`userdbctl`, which queries `systemd-userdbd` over varlink. When that query does not
answer, sshd blocks in the pre-auth phase indefinitely: the TCP connection is accepted,
the kex completes, the server advertises `publickey`, and then nothing. The guest is
otherwise healthy — `systemctl is-system-running` reports `running`, no jobs pending,
`sshd.service` active and listening.

Observed 2026-09-14 in QEMU while running the #843 ISO gates: three consecutive
installs (unsigned payload and sealed payload alike) wedged this way, after an earlier
identical run authenticated in seconds. Guest-side evidence, with
`systemd.journald.forward_to_console=yes` on the cmdline:

```
sshd-session[938]: Connection closed by authenticating user root 10.0.2.2 port 34014 [preauth]
```

— i.e. the *client* gave up; the server never answered the key offer. A manual
`ssh -vv` stalls at `debug1: Next authentication method: publickey` and never returns,
even after 200 s.

**Harness consequence, and the rule:** `ssh -o ConnectTimeout=N` does **not** bound this.
`ConnectTimeout` applies to the TCP connect only, which succeeds instantly here — so a
retry loop built on it never gets its iteration back, and a gate advertised as "up to 240s"
hangs forever. `mise/tasks/boot-test` sat at `[3/5] Waiting for SSH (up to 240s)` for 40+
minutes this way. Every SSH probe against a possibly-sick guest MUST carry a wall-clock cap:

```bash
timeout 10 ssh -o ConnectTimeout=2 -o BatchMode=yes …
```

and the surrounding loop MUST measure wall-clock (`date +%s` deadline), not iteration
count — iteration count silently multiplies the advertised budget by the per-probe cap.

**Undiagnosed, and no longer tracked:** why `systemd-userdbd` stops answering was never
established. #848 was closed as completed on 2026-09-15 by the harness fix below, which
routes `boot-test` around the call rather than fixing it, and no successor issue was
opened — so this is a known, untracked bug. It is not caused by
secure boot (reproduced with enforcement off), not by the sealed payload (reproduced with
the unsigned one), and not by a dirty disk (reproduced on a fresh install). Suspected
socket-activation race — it is intermittent. If a boot-test run fails with SSH never coming
up while the serial log shows a healthy `running` system, this is the first thing to check.
`AuthorizedKeysFile` alone (no `AuthorizedKeysCommand`) looked like the obvious escape hatch
for the test path — it turned out not to be enough on its own; see the next entry for why
and for the applied fix.

## `boot-test`'s SSH verdict must disable `AuthorizedKeysCommand`, not just override `AuthorizedKeysFile` (#848)

**Symptom.** `mise run boot-test` (and everything that delegates its verdict to it —
`iso-install-test`, `luks-install-test`, `upgrade-test`, `selfenroll-test`,
`tpm-boot-test`) intermittently wedged at `[3/5] Waiting for SSH`: TCP connects, kex
completes, sshd advertises `publickey`, then never answers the key offer. Reproduced
2026-09-14 running #843's ISO gates — three consecutive runs wedged after an earlier
identical run authenticated in seconds. Guest otherwise healthy
(`systemctl is-system-running` → `running`, sshd active and listening).

**Why `AuthorizedKeysFile` alone didn't rescue it.** krytis's image-wide sshd config
carries systemd's `AuthorizedKeysCommand /usr/bin/userdbctl ssh-authorized-keys` drop-in
(`20-systemd-userdb.conf`). `boot-test`'s `sshd.service` override already pointed
`AuthorizedKeysFile` at its own ephemeral credential
(`-o "AuthorizedKeysFile ${CREDENTIALS_DIRECTORY}/krytis.boottest_authorized_keys"`), which
looks like it should be sufficient — sshd normally short-circuits on the first
matching source. It wasn't: `AuthorizedKeysCommand` stays configured regardless (that
keyword is untouched by the `AuthorizedKeysFile` override — different keyword, both
active), and *some* runs of the pubkey check reach it anyway rather than resolving off
the file. The exact fallthrough trigger is unconfirmed — plausibly the same
intermittent condition that makes this reproduce at all, possibly a credential-import
race — but once `AuthorizedKeysCommand` is reached, `sshd` blocks in pre-auth
indefinitely if `systemd-userdbd`'s varlink query doesn't answer, and there is no
timeout on that call.

**Fix, applied in `mise/tasks/boot-test`'s `sshd-dropin.conf`:** add
`-o AuthorizedKeysCommand=none` alongside the existing `-o "AuthorizedKeysFile …"`, so
the command source is disabled outright for this one boot rather than merely
shadowed. `boot-test` doesn't need userdb-backed key lookup — it provisions its own
ephemeral key — so there is no cost to removing the fallthrough path entirely instead
of chasing why some runs take it. Verified: `mise run boot-test` passes clean with no
SSH stall after this change.

**Scope note:** this fixes the *test harness's* dependency on `userdbctl`, not the
underlying `systemd-userdbd` intermittency, which is a real bug for any interactive
user hitting SSH on a booted guest. #848 was closed as completed on this fix alone
(2026-09-15) and nothing tracks the underlying bug now — see the previous entry. If a
`boot-test` run still stalls at the SSH wait step after this fix, the cause is something
else — this specific fallthrough is closed.
