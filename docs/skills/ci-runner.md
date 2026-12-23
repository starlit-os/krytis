# CI Runner Reference

Load when working on GitHub Actions workflows, the self-hosted runner container, or BST cache in CI.

## Self-Hosted Runner in Podman

The runner container (`Containerfile.runner`) runs as root with `--privileged` — required for bubblewrap (BST sandboxing). Managed via `mise runner:*` tasks.

### Required flags / env

| Flag / env | Why |
|---|---|
| `--privileged` | bubblewrap requires unprivileged user namespaces, which need privileged mode in podman |
| `RUNNER_ALLOW_RUNASROOT=1` | GitHub Actions runner refuses to start as root without this |
| `--replace` on `podman run` | prevents "container name already in use" errors from stale stopped containers |

### PAT requirements

Fine-grained PAT with **Administration: Read and Write** on `starlit-os/krytis`. Stored as podman secret `gh-token`. Used only for deregistration (obtaining a remove token).

### Deregistration

**Do not rely on the container's EXIT trap.** The GitHub Actions runner binary intercepts SIGTERM internally and may not exit within podman's stop timeout, preventing the trap from firing. Instead, `runner:stop` deregisters via the GitHub API directly before stopping the container:

```bash
RUNNER_ID=$(gh api repos/starlit-os/krytis/actions/runners \
    --jq ".runners[] | select(.name == \"${RUNNER_NAME}\") | .id")
gh api -X DELETE "repos/starlit-os/krytis/actions/runners/${RUNNER_ID}"
```

### Stale offline runners

After an unclean shutdown the runner stays registered as `offline`. `runner:start` auto-removes any offline registration with the same name before re-registering. To remove one manually:

```bash
gh api repos/starlit-os/krytis/actions/runners --jq '.runners[] | "\(.id) \(.name) \(.status)"'
gh api -X DELETE repos/starlit-os/krytis/actions/runners/<id>
```

### Dependencies (Ubuntu 24.04 base)

`libicu74` must be installed explicitly in the Containerfile. The runner's bundled `installdependencies.sh` doesn't work in a separate Docker layer (no apt lists). Without it the runner binary fails with "Libicu dependencies missing for .NET Core 6.0".

### The runner version is pinned in two places

| Pin | Consumed by |
|---|---|
| `mise.toml` `[env]` `RUNNER_VERSION` | `mise run runner/build`, passed as `--build-arg` |
| `ARG RUNNER_VERSION` default in `Containerfile.runner` | a direct `podman build -f Containerfile.runner` |

They must hold the same value: the `ARG` default is the only thing a build that bypasses the mise task sees, so it rots silently if only `mise.toml` is bumped. Renovate keeps them in step — the `custom.regex` manager in `.github/renovate.json5` matches both files and rewrites them in one PR (#27, see [`renovate.md`](renovate.md) § Custom regex managers). Bumping by hand means editing both.

### Rootless podman subuid/subgid

`mise run runner/build` (pulls `ubuntu:24.04`) and `mise run renovate-check`
(pulls `ghcr.io/renovatebot/renovate:latest`) both run **rootless** podman as
the invoking user, not `sudo podman`. Unpacking a multi-layer image under
rootless podman requires the user to own a subordinate UID/GID range —
`/etc/subuid`/`/etc/subgid` — so podman can remap each layer's UIDs into its
own user namespace. Accounts created without that range (or predating it)
fail with:

```
creating build container: unable to copy from source docker://ubuntu:24.04: ...
unpacking failed (error: exit status 1; output: potentially insufficient UIDs
or GIDs available in user namespace (requested 0:42 for /etc/gshadow): Check
/etc/subuid and /etc/subgid if configured locally and run "podman system
migrate": lchown /etc/gshadow: invalid argument)
```

**This is per-machine, per-user-account host state — not something the repo,
`mise.toml`, or the Containerfile can default.** It lives entirely outside
the project (`/etc/subuid`/`/etc/subgid` are shadow-utils files owned by the
host), and fixing it needs one-time interactive root:

```bash
sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 "$(id -un)"
podman system migrate
```

`runner/build` and `renovate-check` both preflight-check for the range and
print this fix before the cryptic podman error if it's missing (same pattern
as `runner/start`'s `apparmor_restrict_unprivileged_userns` warning above) —
the check surfaces the problem clearly, it doesn't auto-run `sudo` on the
user's behalf. First hit and root-caused in #703 (`docs/plans/done/2026-09-03-migrate-free-disk-space.md`
Task 7), where it blocked a local `renovate-check --dry-run` verification.

## Always-on VPS Runner (issue #794)

A second, distinct self-hosted runner, registered under the name `krytis-vps`. Since
2026-10-09 (#1145) it is a **one.com Cloud server L**: Debian 13 (trixie), 8 vCPU,
15.6 GiB RAM (`MemTotal` 15 GiB), 394 GB disk, OS hostname `krytis-runner` (one.com's
`cloud-server-10673574` until 2026-10-12; § Host-native says why it changed). From #794
until then it was a Contabo Cloud VPS 6 (6 vCPU/12 GB, 11 GiB `MemTotal`/200 GB,
host `krytis-build`); a cold full build took 31h29m there against 12h19m on L (#1126).
It exists to take `cache-warm.yml`'s scheduled cron run off Blacksmith: a
`schedule`-triggered workflow can never satisfy a `workflow_dispatch`-only opt-in
condition, so that job was architecturally stuck paying Blacksmith overage no matter
how much manually-dispatched work got routed to the local container runner by hand.
See #794 for the original cost/sizing rationale and #1145 for the move.

Besides daily and manual runs, pushes to `main` that touch a core junction,
its patches, overrides, project configuration or BuildStream dependencies trigger
`cache-warm.yml` (#2059). Keep the path filter narrow. Even a version stamp
change alone can occupy the shared VPS for about 15 minutes. All three triggers
share the same concurrency group, so an active warm finishes while only the
latest pending run waits. PR builds can still start before the cache is warm (#2060).

### Host-native, not a container — the local runner's design doesn't apply here

`Containerfile.runner`'s privileged-Podman-container design exists
specifically to isolate the runner from **other humans on a shared local dev
workstation**. This VPS has no second human tenant — one unprivileged `debian`
(uid 1000) account exists with no active session, and `loginctl list-users`
shows only root — so the runner is installed directly on the host
(`/opt/actions-runner`, `RUNNER_ALLOW_RUNASROOT=1`, supervised by the binary's
own `svc.sh`-generated systemd unit) rather than containerized. No
`--privileged` flag, no podman run wrapper, nothing analogous to
`mise runner:start`/`stop` for the container lifecycle — this is a persistent
host service, closer in shape to the Buildbarn Quadlet precedent (always up,
restarts with the box) than to the local runner's manually start/stop
container.

**It was not, however, a single-*workload* box, and an earlier version of this
section said it was** ("no other tenant — the VM itself is the isolation
boundary"), which `files/runner-vps/gc.sh`'s own header has contradicted since
#938 ("Shared box: it also carries …"). Measured on the Contabo box 2026-09-25; the
shape matters more than the count. The one.com box started without either service
and got both back on 2026-10-12 (#1154, kitten-lily/materia#144):

- `beszel-agent` (`docker.io/henrygd/beszel-agent`, monitoring) runs as an
  always-on **root** quadlet beside the runner. `Privileged=false`, but it binds
  `/run/podman/podman.sock`. A read-only bind of that socket is not a read-only
  capability: anything that can talk to it can start a privileged container with
  `/` mounted, so socket access is **root-equivalent on the host**.
- `materia-update.container` runs `ghcr.io/stryan/materia:stable` — a **floating
  tag**, `Network=host`, with `/run/podman/podman.sock`, `/etc/systemd/system`,
  `/etc/containers/systemd` and `/usr/local/bin` all mounted read-write. That is
  the box's config-management agent, so the access is by design, but it means
  the host's trust boundary includes whatever that tag resolves to on any given
  day.

Everything here (runner, quadlets, builds) is uid 0, and two third-party
images held root-equivalent access to the same kernel. That is inert for a build
job, which has no secrets. It is decisive for anything that writes secret
material to this disk, and it is why **#824 option B was declined**: sealed
publishes put six UEFI private keys in the workspace for the duration of the
build, and this is not a host that can hold them. `publish.yml` stays on
Blacksmith. Evidence and the full measurement in
`docs/plans/done/2026-09-25-publish-on-krytis-vps-verification.md` § V0. Tenancy on the VPS

**Both services belong to `kitten-lily/materia`, not this repo.** materia knows the box as
server `krytis-runner`, an "adopted" host: its four bootstrap files come from the materia
repo's `server:adopt-render --server-name krytis-runner` task, copied over by hand, because L
never went through Ignition. Change the agent in materia, not on the box: the next
`materia-update` run (daily at 05:00 UTC and 2 min after boot) rewrites
`/etc/containers/systemd/beszel-agent/`.

**The OS hostname is load-bearing.** materia picks its `MANIFEST.toml` `Hosts.<name>`
entry by the box's hostname. If the hostname matches no entry, the run logs `Nothing to
do` and exits `success`, so a renamed box loses monitoring without any error. That is
why L was renamed from one.com's `cloud-server-10673574`, and why
`/etc/cloud/cloud.cfg.d/99-preserve-hostname.cfg` sets `preserve_hostname: true`
(Debian's `cloud.cfg` ships `false`, so cloud-init would restore the metadata name at
boot). The hostname is not the GitHub runner's name, which stays `krytis-vps`
(`RUNNER_VPS_NAME`). It is also unrelated to the local container `krytis-runner` from
`mise runner:start`. A replacement box must take the same hostname before materia
runs on it, or it needs its own `Hosts.` entry.

Managed via `mise runner-vps:{install,register,deregister,status}`
(`mise/tasks/runner-vps/`, provisioning script in `files/runner-vps/provision.sh`).
`install` is idempotent and re-runnable (apt install + binary download are
both guarded); `register`/`deregister` call the GitHub API directly, same
pattern as `runner:start`/`stop`.

**`deregister` must remove the box's local registration, not just GitHub's.** Until #1145
it deleted the runner through the API and uninstalled the service, but left
`/opt/actions-runner/.runner`, `.credentials` and `.credentials_rsaparams`. `register`
treats an existing `.runner` as "already configured" and reuses it, so a deregister
followed by a register brought back a registration GitHub had already deleted: the
service starts and the runner never comes online. It also left register's
`actions.runner.*.service.d` OOM drop-in, which outlived the unit on the Contabo box
(seen in its 2026-10-09 inventory). `deregister` now removes all three files and the
drop-in directory, and each step tolerates being already done.

### Debian, not Ubuntu — sidesteps an AppArmor default that doesn't apply here

`kernel.apparmor_restrict_unprivileged_userns` (the sysctl `runner/start`
warns about, and `cache-warm.yml`'s "Enable unprivileged user namespaces"
step still sets, a no-op here) is an
**Ubuntu-specific** AppArmor default, not a general Linux one. Confirmed
absent on this box: `/proc/sys/kernel/apparmor_restrict_unprivileged_userns`
doesn't exist at all on Debian 13, and `kernel.unprivileged_userns_clone=1`
(the more fundamental gate, historically 0 on some Debian configs) is
already enabled by default — bubblewrap works with zero sysctl changes.

### The PAT never lives on the VPS

`register`/`deregister` mint the GitHub registration/removal token from the
**operator's already-authenticated local `gh` session**, then SSH only that
short-lived (1h), single-use token to the box to feed `config.sh`. The
fine-grained Administration:Read-and-Write PAT itself never has to be
stored on this always-reachable external host — an improvement over the
local container runner's design (which does store that PAT there, as a
podman secret, but that box is a mostly-off local workstation, a smaller
exposure window than an always-on VPS).

`RUNNER_VPS_HOST`/`RUNNER_VPS_SSH_KEY`
are resolved by `scripts/runner-vps-host.sh`, which every `runner-vps` task
sources. Resolution order: `RUNNER_VPS_HOST` already in the environment
(`.mise.local.toml`, or an ad-hoc override), else **fnox**, joining the
`Krytis` vault item "Krytis Build VPS"'s `Username` and `IP Address` fields
(`fnox.toml`'s `RUNNER_VPS_USER`/`RUNNER_VPS_IP`). The address of
externally-reachable infra still doesn't belong committed to a public repo —
but `.mise.local.toml` alone made every `runner-vps` task unrunnable on any
machine where that gitignored file had never been hand-populated, which is
exactly how the 2026-09-12 outage below stayed undiagnosed while the box was
up and reachable the whole time. The vault already held the address; nothing
in the checkout knew how to ask. fnox has no template provider, so the join
happens in the script rather than vault-side.

SSH access is a per-host FIDO2 resident key following the convention in
`docs/skills/fido2.md` (`id_ed25519_sk_rk_<HostName>`), not a password —
root password SSH is disabled on this box (see `docs/skills/fido2.md` §
Remote host SSH login for the cloud-init `ssh_pwauth` gotcha hit doing that).

### Distinct label — avoids nondeterministic routing against the local runner

The local container runner and this VPS runner both satisfy
`runs-on: [self-hosted, linux, x64]` if given identical labels — GitHub
would then pick whichever happens to be online with no way to target one
specifically. `RUNNER_VPS_LABELS` (`mise.toml`) adds a distinct `krytis-vps`
label; `cache-warm.yml`'s `runs-on` targets
`["self-hosted","linux","x64","krytis-vps"]` specifically, so it always
lands on this box regardless of whether the local container runner also
happens to be up. There is **no hosted fallback** since 2026-10-09 (#1127). The
`force_blacksmith` input is gone: a cold full build (12h19m on this box, #1126) does not
fit a hosted runner's 6h limit, and its mise-cache branch was the last `actions/cache`
user here. If the VPS is down, cache-warm waits for it.

### podman is installed but deliberately not version-pinned

Issue #794 proposed pinning podman to 4.9.3 — "the version that actually
built and boot-tested every shipped sealed image (#524/#527)". That premise
was already superseded before this runner existed: the 2026-08-12
composefs-digest verification
(`docs/plans/done/2026-08-12-verify-baked-composefs-digest.md`) found 4.9.3
and 5.8.2 both produce byte-identical, correctly-booting sealed images once
`verify-composefs-digest` checks the digest directly, and #527 already
reverted the `podman >= 5` assertion #524 had added on that now-disproven
premise. `provision.sh` installs whatever Debian trixie's apt carries
(5.4.2 as of setup). When first installed, this was moot in practice:
`cache-warm.yml` was the only workflow on this box and never invoked
podman — it was added purely for parity against a possible future
`publish.yml` migration, which issue #794 explicitly left out of scope.
`build-iso.yml` (#844) is that future arriving: it runs `podman run
--privileged` directly on this host (see "nftables must be installed
explicitly" below for the gap that surfaced once podman was actually
exercised here).

### nftables must be installed explicitly — podman's `--no-install-recommends` misses it

`provision.sh` installs `podman` with `apt-get install
--no-install-recommends`. On Debian, `nftables` is only a **Recommends** of
`netavark` (podman's default rootful network backend), not a hard
`Depends`, so `--no-install-recommends` never pulls in the `nft` binary.
netavark has dropped iptables support and defaults to the nftables
firewall driver, so `nft` is required even for the simplest case — a
plain `podman run --privileged` with no custom network. Without it:

```
Error: netavark: nftables error: unable to execute nft: No such file or directory (os error 2)
```

This went undetected from the runner's original setup (podman installed,
never exercised) until `build-iso.yml`'s "Verify privileged podman works"
step actually ran a container here for the first time (issue #882,
2026-09-17). Fixed by adding `nftables` explicitly to `provision.sh`'s apt
package list — the same "don't trust Recommends" lesson as
`libicu74`/`installdependencies.sh` above, just on the VPS runner instead
of the container one. **Generalisable:** a host-level tool dependency that
only bites on a rarely-exercised code path (here: the first `podman run`
on a box that installed podman for parity months earlier) can sit latent
through multiple provisioning runs before anything triggers it.

### Build concurrency is `builders` x `max-jobs` — size the product, not either half

`max-jobs` was raised from a hardcoded 4 to `$(nproc)` (d5bf7f6, 2026-09-11)
to stop leaving cores idle on single-element compiles, while
`scheduler.builders` was deliberately left at 4 pending "a representative
load to measure against." That load arrived the same day and the answer was
unambiguous: **4 builders x 6 jobs = up to 24 concurrent compilers on a
6-vCPU/11GiB box**, and the runner was OOM-killed twice inside 24h.

```
Sep 11 21:24:18  actions.runner...service: Failed with result 'oom-kill'.
                 Consumed 14h 6min CPU time, 11.4G memory peak.
Sep 12 14:55:14  actions.runner...service: Failed with result 'oom-kill'.
                 Consumed 27min CPU time, 11.1G memory peak.
kernel: oom-kill:...task=cc1plus...  Killed process 7960 (cc1plus) anon-rss:1541128kB
```

Neither knob is wrong on its own — their *product* is what has to fit in
RAM, and nothing was bounding it. `cache-warm.yml` now derives both from the
runner it lands on: one slot per core, one slot per 2 GiB of RAM (cc1plus
peaked at 1.5G RSS in the kill log), whichever is lower; `builders` fixed at
2 so the scheduler can still overlap a slow element with a fast one; and
`max-jobs` = slots / builders, **rounded up**. That yielded **2 x 3 = 6** on the Contabo VPS
(was 24) and yields **2 x 4 = 8** on the one.com box since #1145.

The rounding means the product overshoots the slot budget by one whenever the slot count
is odd. `MAX_JOBS=$(( (SLOTS + BUILDERS - 1) / BUILDERS ))` with `BUILDERS=2` gives
`2 x ceil(SLOTS/2)`. The Contabo box had 11 GiB `MemTotal`, so 5 slots, yet ran 6
compilers; the one.com box has 15 GiB, so 7 slots, and runs 8 (its log line reads
`builders=2 max-jobs=4 (<=7 concurrent compilers)`). Found while planning
`docs/plans/done/2026-10-07-vps-cold-build-benchmark.md`. Left as is: the 8G swap is the
backstop, and the cold benchmark measured the formula as production runs it. On
2026-10-09, after two cache-warms that built 23 elements (noctalia, bootc, …), the
runner unit reported a 12G memory peak and a 980M swap peak: the backstop is in use, not
idle.

No cache-key cost, then or now: `max-jobs`'s runtime env vars are excluded
from the cache key (see § `max-jobs` does NOT affect cache keys), which is
what made per-runner sizing safe in the first place. That holds only while no element
inlines `%{max-jobs}` into a command (same section, caveat).

**The budget only binds compilers that read `max-jobs`.** `cargo build` without `--jobs`
runs one job per logical CPU, and `$(nproc)` does the same by construction. As of
2026-10-14 that is nine cargo elements plus `desktop/oo7.bst` and `dev/qemu.bst`; the list
and the fix are in `docs/skills/bst.md` § Job Parallelism in `kind: manual`.

**The generalisable lesson: an idle-cache verification run proves nothing
about RAM.** #794's verification run landed almost entirely bow cache hits,
showed >10G free, and was correctly identified in this file as "not evidence
either way" — but the sizing change shipped anyway. When a knob's risk is
peak RAM, the run that clears it has to actually compile.

### …but that sizing only reaches callers that use the *default* user config

`cache-warm.yml` writes `~/.config/buildstream.conf` and then runs `uv run bst`
directly. Until #1507, anything that built through `mise/tasks/bst --pull`/`--push`
did **not** inherit it: that script writes a temporary config and passes it as
`bst --config`, and `--config` *replaces* the default user configuration rather than
merging with it. Since #1507 the native path layers the temporary config over the
default one (`scripts/bst-merge-user-config.py`), so the box's `scheduler:` sizing now
reaches `--pull` builds too. The history below is why that matters.

Verified empirically against BuildStream 2.7.0 (the pin at the time), not inferred from the
`--config FILE  Configuration file to use` help text: with
`XDG_CONFIG_HOME/buildstream.conf` containing an unknown key, a bare `bst` command
dies with `Error loading user configuration: … Unexpected key: bogus_key_xyz`,
while the same command plus `--config <other file>` never reads it at all — it
gets past user-config loading and fails later, on the project.

That matters because the bow config sets `build: max-jobs: 4` and no `scheduler:`
block, so BuildStream's own default `builders: 4` (`data/userconfig.yaml`) applies:
**4 x 4 = up to 16 concurrent compilers**, 2.7x the 6-slot budget derived above, on
any job that builds with `--pull` on this box. `cache-warm.yml` is unaffected
because it never calls `mise/tasks/bst`. Any `--pull` build on a
RAM-constrained host hits it, which is why the sizing belongs in
`mise/tasks/bst` (one formula, every caller) rather than being copied into each
workflow that builds. Found while investigating #824 option B, which was then
declined for unrelated reasons — see
`docs/plans/done/2026-09-25-publish-on-krytis-vps-verification.md` § Findings that outlive this decision.

`mise run build-changed`, the one `--pull` caller that runs on this box, sidesteps it by
passing `--builders`/`--max-jobs` as bst global options, which take precedence over the
config file. That is a workaround for one caller, not the fix this section asks for (§ PR
build gate: `build-changed.yml` (#743)).

### An OOM must not decommission the runner

`svc.sh install`'s generated unit carries **no `Restart=` at all** and
inherits systemd's default `OOMPolicy=stop`. So one OOM-killed compiler
stopped the whole unit, the runner went offline, and nothing brought it
back: the 2026-09-11 kill went unnoticed for **18 hours**, during which
every dispatch sat queued against an offline runner while the box itself was
up, healthy and reachable. The failure also reads misleadingly in the job
log — GitHub reports it as
`The runner has received a shutdown signal`, which looks like a manual
stop or a provider reboot, not an OOM. `journalctl -u actions.runner.*` on
the box is the ground truth; `systemctl show -p OOMPolicy -p Restart` is
how to check the drop-in is in effect.

`mise runner-vps:register` now writes
`/etc/systemd/system/<unit>.d/10-krytis-oom.conf` with
`OOMPolicy=continue` + `Restart=always` + `RestartSec=30`, so a build that
outruns RAM fails its own job and leaves the runner listening. Both
properties are consulted at event time, so `daemon-reload` alone applies
them — no restart of a live runner needed.

### The box ships with no swap

Contabo's Debian image had **zero swap**, which is what turned a RAM spike
into an immediate kill rather than a slowdown. Whether one.com's image ships swap was
not recorded before `provision.sh` ran there; on 2026-10-09 the only swap on L is
`provision.sh`'s `/swapfile`. `provision.sh` creates an
idempotent 8G `/swapfile` (fstab entry + `vm.swappiness=10`, so it stays
emergency headroom rather than a paging tier a long build lives in). This is
a backstop for whatever the concurrency estimate above misses, not a
substitute for it.

**`free-disk-space` would have silently undone this.** `hastd/free-disk-space` runs
`swapoff -a && rm -f /mnt/swapfile`. That is correct for a throwaway GitHub-hosted VM
reclaiming its preallocated swap, and catastrophic on a persistent box whose swap is
deliberate OOM headroom: it would disable the backstop at the start of every run. Its path
deletions are equally pointless here. cache-warm ran it only on its Blacksmith branch, and
that branch is gone since 2026-10-09 (#1127). `publish.yml`, which stays on Blacksmith,
still uses it.

**Generalisable:** any action whose job is "reclaim space on a disposable
runner" needs a second look before it runs on a persistent one. It is
written on the assumption that nothing on the box outlives the job.

### A killed build leaves FUSE mounts that break every later `df`

`buildbox-fuse` mounts under `~/.cache/buildstream/cas/staging/` do not
survive their server being killed, but the *mountpoints* do. Afterwards any
`df` traversing them exits 1:

```
df: /root/.cache/buildstream/cas/staging/cas-tmpdir0Z2arA: Transport endpoint is not connected
```

That is enough to fail a step outright — run 34696760836 died in
`Maximize build space` (which runs `df -h`) before it ever reached the
build, with four such mounts left by the previous OOM kill. On an ephemeral
runner this is invisible; on this box it persists until something unmounts
it, and now that `OOMPolicy=continue` keeps the runner alive across a kill,
the residue is *guaranteed* to reach the next job. `scripts/clear-stale-fuse-mounts.sh`,
run first by every job that builds on this box (`cache-warm.yml`, `build-changed.yml`),
probes each buildstream FUSE mountpoint with `stat -f` and `umount -l`s (falling back to
`fusermount -u`) the dead ones. Both halves of that ordering are corrections to the
sweep's first version, below.

**But cleaning up at job start is not sufficient, and that was the more
useful finding.** Run 34723320921 cleared one stale mount at 22:39:16 and
then died at 22:39:49 on a *different* one that had gone stale in between,
created by a step that ran after the cleanup. The mounts are transient by
nature, so there is no moment at which "all stale mounts are gone" is a
durable fact. The actual defect was that a **diagnostic** step could fail
the job at all: `Print disk usage before build` is there to print numbers,
and it was deciding whether the build ran. Both disk-usage steps now use
`df -h -x fuse || true`, which skips FUSE mounts entirely and cannot fail.

**Generalisable:** on a persistent runner, ask of every step "does this
decide anything?" If it only reports, it must not be able to fail the job.
Two separate runs (34696760836, 34723320921) were lost to a `df` that
nobody intended as a gate.

**`stat` is not a liveness probe for a FUSE mount — `stat -f` is.** The
sweep's first version tested each mountpoint with `stat` and reported
`Cleared 0` on run 34746389718 while `df` failed on a mount listed right
there in `/proc/self/mounts`:

```
$ stat  /root/.cache/buildstream/cas/staging/cas-tmpdirGx614d   # succeeds
  File: ...  Size: 3840   directory
$ df -h
df: /root/.cache/buildstream/cas/staging/cas-tmpdirGx614d: Transport endpoint is not connected
```

A dead FUSE mount still answers `stat()` from the dentry cache; only
`statfs()` — what `df` calls, and what `stat -f` exposes — returns
ENOTCONN. The earlier run where the sweep *did* clear a mount was luck:
that dentry had been evicted. Use `stat -f`.

Related: **`fusermount` is not installed on the VPS.** Debian only ships it
with the `fuse` package, and buildbox-fuse carries its own binary, so
`fusermount -u` always failed and only the `umount -l` fallback ever ran.
The order is now reversed so the working call is tried first.

### A killed casd leaks `cas/tmp`, and it is the box's disk ratchet (#938)

Same failure family as the stale FUSE mounts above — killed process,
residue nothing later cleans — but it consumes disk instead of failing
`df`, so it accumulated silently for weeks before anyone looked.

Measured 2026-09-24 with no build running:

```
/root/.cache/buildstream/cas/objects   47G
/root/.cache/buildstream/cas/tmp       24G
/root/.cache/buildstream/cas/staging   56K
```

**`objects/` is fine and must never be touched by hand.** 47G sits under the
`cache: quota: 50G` that `cache-warm.yml` writes into
`~/.config/buildstream.conf`, so casd is enforcing its cap exactly as
configured. It held only what the target needs to assemble: 685 of 917
elements cached after run 36978838734 (2026-10-02). Since #1077 cache-warm builds
with `--deps all`, so the toolchain and every other build-only dependency are
cached here too, and krytis-vps's quota went to **100G** in the same change
(§ casd quota).

It is content-addressed storage: deleting a blob some artifact
still references breaks the "referenced digest is present" invariant, and
the damage surfaces later as a corrupt-cache error in an unrelated build.
There is no safe incremental command either — see § Clearing the CAS, BST
has no `artifact gc`.

**`tmp/` is casd's per-session scratch, and 24G of it was orphaned.** casd
unlinks these on clean shutdown; a killed casd never does, and nothing else
ever will. This box has a documented history of precisely that (§ An OOM
must not decommission the runner: two OOM kills inside 24h). That 24G
accounts for essentially the entire ratchet visible in the `Print disk
usage` steps — 91G used on 2026-09-17, 115G by 2026-09-24, never falling.

**First real run, 2026-09-24: 49424 MB reclaimed, 115G → 71G used (38%).**
`cas/objects` still read 47G afterwards, which is the check that matters —
it proves the `find` stayed inside `tmp/`. The journal vacuum freed `0B`,
correctly, since 137M is under its 200M cap; a maintenance script that
"reclaims" something every time it runs is usually lying about one of its
targets.

One number in that report is not a sum: `podman image prune -f` deleted 19
layer IDs while only 4 dangling images were listed, because pruning an
untagged leaf cascades to parents it was the last reference for. The
per-image sizes podman prints are cumulative and share layers, so adding
them up overcounts. Treat the dangling listing as "what will go", not as
"how much".

The lesson generalises past this one directory: **when a diagnosis says
"the quota is not holding", check whether the thing that grew is even
inside the quota's accounting.** The obvious reading of "74G cache, 50G
quota" is a broken cap, and it is wrong — the cap works, and a sibling
directory outside it was the entire overage. Splitting the `du` one level
deeper was the difference between the real fix and a plausible non-fix.

`files/runner-vps/gc.sh` clears `tmp/` only when `pgrep -x buildbox-casd`
finds nothing, and deletes its *contents* rather than the directory, which
casd expects to exist with its own owner and mode.

### Weekly GC on the VPS runner (#938)

`.github/workflows/runner-vps-gc.yml` (`cron: '27 4 * * 0'`) runs
`files/runner-vps/gc.sh`; `mise run runner-vps:gc` runs the identical script
over SSH, copy-and-run, exactly as `runner-vps:install` ships `provision.sh`.
`mise run runner-vps:gc -- --dry-run` reports without deleting.

Two design points worth not relitigating:

**It is a workflow job, not a systemd timer on the box.** A self-hosted
runner executes one job at a time, so a GC *job* cannot overlap a build. A
timer can, and would eventually delete casd scratch out from under a live
BuildStream.

**That argument does not cover `mise run runner-vps:gc`**, which arrives
over SSH and knows nothing about the runner's scheduling — and the gap bit
immediately. The very first dry run, executed while an ISO build was in
flight, correctly proposed deleting `localhost/krytis-installer:latest` and
`localhost/iso-tools:latest`, both of which that build had just created and
was still using. Only the dry run's existence prevented it. The script now
refuses to delete when `pgrep -f 'Runner\.Worker'` finds a job running,
unless `GITHUB_ACTIONS=true` says the worker in question is its own. Worth
generalising: a safety property that holds because of *how something is
scheduled* stops holding the moment a second entry point exists, and the
second entry point here was one this very change added.

**It never runs `podman system prune -a`.** This box is shared — it also
carries `ghcr.io/stryan/materia:stable`, `henrygd/beszel-agent`,
`fedora-minimal`, `debian:bookworm` and `busybox`. A blanket prune deletes
another project's images. The script prunes *dangling* images only, plus
krytis-owned tags named explicitly.

**It prunes unused mise tool versions, and only with the runner checkout trusted (#1127).**
With mise-action's cache off on every VPS job (§ PR build gate: `build-changed.yml` (#743),
the `cache: false` bullet), nothing else drops old versions from `/root/.local/share/mise`.
`mise prune --tools` keeps the versions some *tracked* config names, but it skips configs
that are not *trusted*. The runner checkout's `mise.toml`
(`/opt/actions-runner/_work/krytis/krytis`) is tracked yet untrusted outside a job. The first
dry run on the box therefore listed all eleven installed tools as prunable, current `grype`
included. With `MISE_TRUSTED_CONFIG_PATHS` set to the checkout for that one process, it listed
exactly `grype@0.120.0`, which `main` had replaced. The script also refuses to prune unless
`mise ls --current` in the checkout succeeds and lists tools. **Generalisable: any mise
command that judges "unused" must be shown the config that defines "used", and must not
trust a blank answer.**

The first real run (`runner-vps-gc.yml` 37930363709, 2026-10-09) removed `grype@0.120.0`,
taking installs from 637M to 551M, yet logged "nothing to prune". `mise prune` words its
output differently with and without `--dry-run`, and the filter had been written against the
dry-run wording. The script now reports the difference between `mise ls --installed` before
and after the prune, which does not depend on mise's wording.

Sunday GC and the daily cache warm can queue together. The single
`krytis-vps` runner serializes them even when GitHub delays one of the
runs (§ Scheduled Workflow Cron Delay). Keep both on that single runner
so GC cannot remove blobs during a build.

### `register` is re-runnable

It used to be a strict one-shot — `config.sh` refuses with
`Cannot configure the runner because it is already configured` when
`.runner` exists (`--replace` only covers a same-named registration on
GitHub's side, not local state), and `svc.sh install` fails once the unit
file exists. That is the wrong shape for the task you reach for to bring a
runner back. It now skips `config.sh` when the box is already configured and
skips `svc.sh install` when the unit exists, so re-running it just
re-asserts the service and the drop-in.

**`deregister` does not clear that local state, so "deregister, then register" does not
re-key** (found 2026-10-08, #1145). `deregister` deletes the GitHub registration and runs
`svc.sh stop`/`uninstall`, but leaves `/opt/actions-runner/.runner` and `.credentials*`
in place. The next `register` sees `.runner`, skips `config.sh`, and starts a service on a
registration GitHub no longer has. On the one.com bench box that would also bring back its
old name and labels. Until `deregister` removes those files (#1145 step 2), delete them by
hand before registering a box under a new name or label set.

**GitHub will not delete a runner that is still finishing a job**, even a cancelled one. The
delete returns HTTP 422 "Runner … is currently running a job and cannot be deleted" until the
cancelled job's `if: always()` cleanup steps have run. GitHub's run status may already say
`completed cancelled` while `busy` is still `true`. Wait for `busy=false` in
`gh api repos/starlit-os/krytis/actions/runners`, then deregister (#1145 cutover, 2026-10-09).

### Jobs here run with no `HOME`

Jobs on this box get no `HOME` in their environment. The likely cause, not yet checked on
the box, is that the runner's system service sets no `User=`, so systemd sets no `HOME`.
Most of the stack doesn't notice:
bash's `~` and Python's `os.path.expanduser` (which BuildStream uses for
`~/.cache/buildstream` and `~/.config`) fall back to the passwd entry, `/root`. That is why
cache-warm, which writes `~/.config/buildstream.conf` and runs `uv run bst`, always worked.
A bash task that reads `${HOME}` under `set -u` dies instead. The first `build-changed.yml`
run on this box failed with `./mise/tasks/bst: line 184: HOME: unbound variable` (run
37589150439). `mise/tasks/bst` now resolves `HOME` from `getent passwd` when it is unset.
Any new bash task that reads `${HOME}` and can run here needs the same fallback.

## `build-iso.yml` — ISO Build CI Job (issue #844)

Manual trigger only (`workflow_dispatch`, no push/schedule) as of #844. Runs
`mise run build-iso` on this same `krytis-vps` runner, not Blacksmith — the
VPS is the only runner provisioned with the host tools the job needs
(`squashfs-tools`, `mtools`, `dosfstools`, plus `rclone` for the R2
publish path — all in `provision.sh`), and
provisioning an ephemeral Blacksmith runner for those on every dispatch would
repeat work the always-on box doesn't have to.

### Builds from the published image, not a fresh BST build

`build-iso` needs `localhost/krytis:latest` to already exist locally. Rather
than running `mise run build` first (publish.yml's own multi-hour job), the
workflow pulls the already-published `ghcr.io/starlit-os/krytis:latest` and
re-tags it — same tradeoff `verify-sealed.yml` makes for `:sealed`: exercise
the next pipeline stage against what publish.yml already produced, don't
re-derive it.

### Disk-exhaustion pitfall is closed by `actions/checkout`'s default `clean: true`, not a manual step

Issue #844 flagged that `_ns_build_squashfs`'s own EXIT trap only removes
the squashfs staging tree (`${TARGET}-sfs-root`) on a normal in-process
failure — an OOM or job-timeout kill leaves it behind to fill the volume on
the next run. `build-iso.yml` uses `build-iso`'s default `output/` dir
(relative to the checkout), which is untracked — `actions/checkout`'s
default `clean: true` runs `git clean -ffdx` at the *start* of every run and
wipes it regardless of how the previous run died. No dedicated wipeable
volume or explicit pre-build cleanup step needed as long as `--output-dir`/
`--workdir` stay inside the checkout; pointing them outside it (e.g. to
survive between runs for caching) would reopen this gap and need its own
cleanup step.

### Provisioning gap found while implementing #844

`provision.sh`'s original package list (podman + BST's native-dep set) had
no ISO-build tools at all — `mksquashfs`, `mkfs.fat`, and `mcopy`/`mmd` are
not used by `cache-warm.yml`, the only workflow the VPS ran before this one.
Added `squashfs-tools`, `mtools`, `dosfstools` and re-ran
`mise runner-vps:install` against the live box (2026-09-16) — provisioning
isn't retroactive, so the already-registered VPS needed the explicit re-run
to pick the new packages up; confirmed by the task's own `apt-get install`
step completing clean and "Provisioning complete" on stdout. `xorriso` and
`implantisomd5` are deliberately NOT added: `ISO_TOOLS_IMAGE` routes both
through the iso-tools container `build-iso` builds itself, so the host
never needs them (see the issue's own "not needed on the host" note).

### `podman run --privileged` preflight

The `podman run --privileged` OCI-layout conversion inside `_ns_build_squashfs`
(the VFS-store import before #1479) and its overlay mount need `CAP_SYS_ADMIN` even
under rootful podman (this job runs as root, matching the rest of the VPS
runner design). Some hosting providers or seccomp profiles block it anyway.
`build-iso.yml` runs `podman run --rm --privileged busybox true` as its own
step — issue #844's own suggested verification — so a blocked capability
fails in seconds with an unambiguous step name instead of ~15 minutes into
the build inside `_ns_build_squashfs`.

### Sealed variant needs no signing-key access at all (issue #862)

`sealed: true` (`workflow_dispatch` boolean input, default `false`) pulls
`ghcr.io/starlit-os/krytis:sealed` and passes it straight through to
`mise run build-iso --sealed --payload-image ghcr.io/starlit-os/krytis:sealed`.
That flag matters: `--payload-image <ref>` makes `scripts/ensure-sealed-image.sh`
take its **explicit-ref branch**, which skips `mise run seal-uki` entirely and
just requires the ref to already exist locally (pull it, don't build it) —
the same "release validation" path the T4 hardware checklist uses. It still
asserts the pulled image is genuinely sealed (`/boot/EFI/Linux/krytis.efi`
present) before proceeding, so a corrupted or accidentally-unsigned `:sealed`
tag fails loudly instead of silently shipping an ISO that looks sealed but
isn't. No Proton Pass authentication, no `pull-keys`, no UEFI key material
ever touches this job — that machinery stays confined to `publish.yml`,
which is what actually produces `:sealed` in the first place.

`build-iso` ends with `verify-iso-payload` in both modes (`mise/tasks/build-iso`'s own
tail), so `build-iso.yml` has no separate verify step. Sealed builds get the image-ID digest
gate plus the layout, `media-input.json` receipt and installer-recipe checks. Unsealed builds
get those checks without the ID gate (`--names-only`).

**An ID check on an unsealed ISO can only fail.** `live/iso-tools/payload-prep.sh` injects
two files into an unsealed payload and re-commits it with `buildah commit --squash`, which
gives it a new image ID. The workflow used to run exactly that check, as an unsealed-only
"Verify ISO payload" step against `localhost/krytis:latest`. Every dispatch through
2026-10-10 was sealed, so the step was skipped every time and the bug never surfaced
(#1261).

### R2 publish (`publish_r2`, issue #867)

`publish_r2: true` uploads the sealed ISO to the `krytis-iso` Cloudflare R2
bucket, which is what `https://iso.ririi.dev/krytis-live-sealed.iso` serves.
Design rationale, cost model and the credential inventory live in
`docs/design/iso-distribution.md`; what follows is only what matters when
editing this workflow.

**It is a separate input from `sealed`, and `publish_r2` without `sealed`
fails the job in its first step — before checkout.** There is no
unsealed-to-R2 path: the unsealed ISO installs an image whose UKI is not
signed by the project's Secure Boot keys, and a user cannot tell the two
apart from the filename. The gate runs ahead of checkout deliberately, so an
invalid dispatch costs seconds rather than ~40 minutes of build before
failing at the upload step. Keeping the inputs independent also means a
sealed *test* dispatch does not overwrite the public download.

**Credentials are GitHub Actions secrets in environment `iso-publish`**
(`R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`), not Proton Pass/fnox. Proton Pass is
for credentials a human also needs locally (signing keys, Buildbarn tokens, the VPS SSH
host), and nothing outside this workflow ever uploads to this bucket. `R2_ACCOUNT_ID`
is a repository **variable**: it only names the endpoint.

**The upload is its own job, `publish-r2`, on a GitHub-hosted runner** (#2168). The VPS
job builds the ISO, writes its `.sha256`, and uploads both as the run's artifact.
`publish-r2` runs only for `sealed && publish_r2`, in `iso-publish`, whose branch policy
allows only `main`. It downloads the artifact, checks the checksum, uploads with `rclone`
(a `[tools]` pin, installed by mise-action), verifies the public URL, then deletes the
artifact. So the R2 credentials never reach the persistent VPS, and a dispatch from another
branch still builds and keeps its ISO but can't publish. `rclone` still gets the
credentials as `RCLONE_CONFIG_R2_*` variables scoped to the one upload step, so no
`rclone.conf` is written. Before the split, the VPS held them through the whole build.

**Repository-scoped means readable from any branch.** `workflow_dispatch` runs the
copy of `build-iso.yml` on whichever branch is picked, and a push can add a workflow
that reads secrets, so the R2 token is only as safe as the least-trusted branch push.
Only an environment secret behind a `main`-only deployment branch policy is gated, which
is how `PROTON_PASS_PAT` is held (`publish.yml`, `environment: publish`). As of
2026-12-21, `BUILDBARN_PULL_TOKEN` is the only repository secret left (`gh secret
list`); the R2 keys live in environment `iso-publish`. The pull token stays one on purpose: PR builds (`build-changed.yml`) and branch
live-ISO builds need it, and it can only read the cache. `TRACKING_APP_PRIVATE_KEY` moved
to environment `tracking`, which allows only `main`, the same policy as `publish`.

**`BUILDBARN_PUSH_TOKEN` lives in two environments,** because the cache it writes is what
`publish` signs from, yet a junction-bump branch still has to warm its toolchain before
merge (`docs/skills/mise.md`). `cache-warm.yml`'s only job picks one by ref:

- `cache-push`, allowing only `main`, for pushes, the daily schedule and `publish.yml`'s
  `workflow_call`; unattended.
- `cache-push-branch`, allowing any branch, with the owner as required reviewer
  (self-review allowed), for `gh workflow run cache-warm.yml --ref <branch>`. The run
  waits for the owner's approval in the Actions UI.

A branch copy of the workflow can only name `cache-push-branch` and wait for approval, or
`cache-push` and be refused. `publish.yml` still passes the token by name. GitHub requires
the caller to pass a secret even when it exists only in the callee job's environment, and
the environment's copy wins (["Reuse workflows"](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows)).
The job never uses `publish`, whose `PROTON_PASS_PAT` must not reach this persistent box.
`publish-workflow-test` asserts both points.

**`deployment: false` keeps the branch policy.** `environment: {name: tracking,
deployment: false}` exposes the environment's secrets without writing a deployment record,
which matters for `track-bst-sources.yml`: 23 jobs running hourly would otherwise add
about 550 records a day. GitHub's docs say required reviewers and wait timers still apply
but don't say the same of branch policies, so it was tested on 2026-12-21. A throwaway
branch ran one job with `deployment: false` and one without, both reading a dummy
environment secret. Both were refused before their first step: `Branch
"test/tracking-env-canary" is not allowed to deploy to tracking due to environment
protection rules.` The option doesn't work with custom deployment protection rules
(GitHub Apps), which fail the job.

**A job can still read a repository secret of the same name.** An environment secret
overrides a repository one, and a job that has no environment, or whose environment
lacks the name, gets the repository copy. Moving a secret is therefore done only once
the repository copy is deleted, after the first green run from `main`.
projectbluefin/dakota-iso made this move for its R2 credentials (`2bf350d2`) and hit
three traps:

- `environment:` is valid on a job only. A step-level one makes GitHub reject the whole
  workflow file, and both of its publish workflows silently stopped running.
- GitHub creates a missing environment on first use, with no protection rules. Create
  it and its branch policy before the workflow change merges.
- The repository copies have to be deleted after the first publish from `main`, or the
  environment protects nothing. Rotation (`docs/design/iso-distribution.md`) then has to
  write the environment secret.

An `if: github.ref == 'refs/heads/main'` beside the environment stops accidental
dispatches only; a branch copy of the workflow can delete it. That is why `build-iso.yml`
puts the R2 credentials in a separate upload job instead: branch ISO builds keep working,
and only the upload job is limited to `main`.

**A job that calls a reusable workflow can't take `environment:`, and its `permissions:`
cap the callee's.** `publish.yml`'s `warm` job calls `cache-warm.yml` with
`permissions: contents: read` and passes `BUILDBARN_*` explicitly (`b2a87015`). That works
because `cache-warm.yml` asks for no more. A callee job that asks for more than the caller
grants (`pull-requests: write` against `read`) doesn't start when called, while the
scheduled and dispatched runs of the same file still pass. An environment for these
secrets has to go on the callee's job (projectbluefin/dakota-iso `74bd985`).

**`RCLONE_CONFIG_R2_NO_CHECK_BUCKET: "true"` is required, not a
transaction-count optimisation.** rclone checks that a bucket exists —
and would create it — before its first upload. Those are bucket-level
calls, which an **Object** Read & Write token cannot make; that scope
covers objects only. rclone's own S3 documentation states it under
Cloudflare R2: *"For R2 tokens with the 'Object Read & Write' permission,
you may also need to add `no_check_bucket = true` for object uploads to
work correctly."* Drop the setting and the publish fails **after** the
~40-minute build, at the upload step. The alternative — widening the
token to Admin Read & Write so the check succeeds — trades a one-line
config for a CI credential that can delete buckets, which is the wrong
trade.

**The job verifies its own publish before going green**, comparing both the
published object's `content-length` and the published `.sha256` against the
ISO it just built. Both checks, not one: a size match with a checksum
mismatch means Cloudflare served an equally-sized *older* object, which is
precisely what a size-only check cannot see.

**Expect `ERROR : … Failed to copy: NotImplemented: Not Implemented` (HTTP 501) on every
upload, then `Attempt 2/3 succeeded`.** Both rclone calls (the ISO and its `.sha256`) log
this at the end of the first attempt, after all 4.375 GiB have been sent. The second attempt
finishes in the same second with `Checks: 1 / 1`, which means rclone found the object already
present and matching, and so the bytes did land. Seen on run 35999308963 (Contabo,
2026-09-24) and run 38090707517 (one.com L, 2026-10-10). Which R2 call answers 501 is not
known; the size-plus-checksum check above is what proves the publish, not rclone's
output. A 501 that does *not* end in `Attempt 2/3 succeeded` is a real failure.

**A successful publish suppresses the artifact upload, and the `failure()`
clause in that condition is not decoration.** The step carries
`if: ${{ !(inputs.sealed && inputs.publish_r2) || failure() }}`. Skipping
is the point — once `iso.ririi.dev` serves those bytes the artifact is a
redundant 4.5 GB copy billed against Actions storage — but GitHub steps
run on success by default, so the skip condition alone would *also*
discard the ISO whenever the upload or the public-download check failed.
That is the expensive case: ~40 minutes of build, and the next run's
`git clean -ffdx` wipes `output/` before a retry could reuse it. Every
other path still uploads: the unsealed build has no other route off the
runner, and a sealed dispatch with `publish_r2=false` is a test that must
stay retrievable.

**Do not use DNS resolution or a bare 200 to decide whether
`iso.ririi.dev` is wired up.** The `ririi.dev` zone carries a wildcard
`*.ririi.dev` A record pointing at materia, so the hostname resolved and
answered requests before the R2 Custom Domain existed at all. The R2
dashboard's "Active" status, or a `content-type:
application/x-iso9660-image` on the response, is what distinguishes the
bucket from the wildcard.

**If the bucket is ever recreated, recreate its lifecycle rule too.**
Unfinished multipart uploads bill as storage and are invisible in the
object listing, so a cancelled run or a dead runner strands ~4.5 GB
indefinitely while the bucket still shows exactly two objects. The rule
(abort incomplete multipart uploads after 1 day) is the only thing keeping
a repeatedly-failing publish from quietly eating the 10 GB-month free tier.

## PR build gate: `build-changed.yml` (#743)

`Checks` never compiles anything, so an element that stops building used to pass every PR
gate: #735 broke `core/sudo-rs.bst` with every check green, and `publish` found it about
two hours after merge. `build-changed.yml` runs `mise run build-changed --base HEAD^1 --max-builds 25` on
every same-repo PR, on `krytis-vps`. The task builds the elements the PR changes and pulls
everything else, so a human gets the same answer locally with `mise run build-changed`.

**What it builds.** The diff between the merge base and the working tree, plus untracked
files:

| Change | Result |
|---|---|
| `elements/**/*.bst` | built |
| `files/**`, `patches/**` | the elements whose `kind: local`/`kind: patch` source `path:` contains the file are built; an unreferenced file (e.g. `files/runner-vps/`) is ignored |
| `elements/oci/**` | not built: image assembly is `publish`'s job |
| `project.conf`, `include/**`, a `kind: junction` element, a non-`.bst` file under `elements/` | general build skipped, with the oo7 exception below |
| anything else | not a BuildStream input, ignored |

**oo7 portal gate (#2092).** For a GNOME junction change, compare the pinned
`core-deps/oo7.inc`, daemon and portal recipes on GNOME GitLab. Unreadable
inputs fail planning. A recipe using local files or patches triggers the test on
each GNOME bump because their contents can change at the same path.
A changed input builds the daemon and portal even on a graph-wide
diff. Changes to the portal test, checkout script or login drop-in exercise the
same gate. The VPS packages just the three executables for the hosted Ubuntu
job, which runs `mise run oo7-portal-test` on a private D-Bus session.
A failure fails the workflow and therefore `CI passed`. Fork PRs skip this
workflow, so obtain local test evidence before merging an oo7 change from a fork.

**Wait on the hosted runner (#2060).** For main PRs with targets, the plan job
uses first-parent history from the merge commit's base to identify the last change
matching the push paths in `cache-warm.yml`. A successful main warm at that commit
or a later first-parent commit with the same inputs releases the build. A schedule
or manual dispatch can replace a cancelled push. Sharing the warm concurrency
group would let a pending PR displace the warm itself.
Refresh `origin/main` before accepting a warm on every poll, including the first.
A new input change can land between checkout and the first successful lookup.

`scripts/wait-cache-warm.py` allows two minutes for a missing or replacement run
to appear and waits up to 285 minutes for active runs, leaving time for the VPS
build within the six-hour rollup. Failures fail planning so the rollup stays red.
Warm main and re-run the workflow after a failure or timeout. If main changed
those inputs again, update the PR against main. A superseded head cannot queue
after the wait. Keep the push filters and the script's Git pathspecs in sync.

**Local hits (#2064).** With `--max-builds`, check the combined plan first.
Only a zero-compilation plan with every target and runtime dependency reported
as `cached` lets the native task skip both the toolchain check and build.
`available` only proves an index hit (#1094). Keep `toolchain-cache-check --pull`
and the real build for pulls, including oo7 inputs needed by artifact checkout.
The container path always builds because the probe uses native BST.
The plan counts shared dependencies once. More than 25 compilations fails CI
with an annotation directing operators to dispatch `cache-warm.yml`.
The 26.08.6 junction bump left the toolchain warm but two PR jobs planned 65 and
166 compilations. The PR ceiling catches those plans before they can occupy the
runner for the full 45-minute timeout. The timeout still bounds slow individual builds
and pulls. Builds use `--retry-failed` so cached failures are counted as compilations.

**A green run does not mean the image builds.** The deliberate blind spots:

1. **Reverse dependencies are not built.** That is the 420-minute `publish` job. The gate
   targets an element's own build: install-commands, refs, missing dependencies.
   Compose and file-overlap regressions still surface only in `publish`.
2. **Graph-wide changes are skipped.** A change to `project.conf`, `include/` or a junction
   can change every cache key, so building the changed elements could compile most of the
   graph. `mise run validate` still resolves it.
3. **Fork PRs are skipped.** They get no secrets, so no bow token. That is why the gate is
   not a required check on its own. It is in the floor of the `CI passed` rollup (#1562),
   which accepts the skipped run a fork PR produces; see § One required check:
   `ci-passed.yml` (#1562).
4. **The image gates never run.** `mise run build` ends with `lint`,
   `umbriel-config-validate`, `cracklib-dict-check`, `portal-routing-check`,
   `dbus-activation-check`, `sigpolicy-check` and `swap-audit`, and all of
   them need the assembled image, so only `publish` runs them. A bump that breaks shipped
   config therefore merges green. The umbriel bump in #1450 (`auto/track-umbriel`, 2026-11-01)
   passed every check and broke publish run 41437757676 the next morning (fixed in #1485).
   For a component whose config krytis ships, run the gate locally before merging its bump.
   `docs/skills/desktop.md` § Validating the shipped Umbriel config shows how for umbriel.

Also not covered: retargeting a PR to a new base. Only `opened`, `synchronize` and
`reopened` trigger the gate (see below).

**Why the workflow is shaped this way:**

- **Plan before reserving the VPS.** The GitHub-hosted job invokes the task's dry-run
  path with Git, Python and curl, and exports whether any targets can be built.
  Both jobs use the event's merge commit and compare against its first parent.
  Changes without targets finish without waiting for the VPS. A failed
  preflight fails the workflow, which `CI passed` reads as a single result.
- **Its own workflow, not a `checks.yml` job.** `checks.yml` also runs on `edited`
  (`docs/skills/workflow.md` § Retargeted PRs Skip CI Without `edited` in the Workflow
  Trigger), and its run-level `cancel-in-progress` would kill a build here on every
  PR-description edit.
- **Serialize VPS jobs per PR.** Concurrency applies to the build job so the hosted
  planner can run while an older build is active. Each build entering the group
  replaces the pending build, and the active build finishes with
  `cancel-in-progress: false`. Killing an active build can leave dead FUSE mounts
  and leaked `cas/tmp` behind (§ A killed build leaves FUSE mounts that break every
  later `df`; § A killed casd leaks `cas/tmp`, and it is the box's disk ratchet (#938)).
- **Build on `krytis-vps`.** cache-warm builds `--deps all` there, so the local
  CAS already holds the closure and most dependencies are local hits. There is only one
  such runner, so a PR build queues behind a running cache-warm, which can take hours after
  a junction bump. `timeout-minutes: 45` stops a runaway build from holding the box.
- **`BST_CACHE_QUOTA: 200G`.** Until #1507, `mise/tasks/bst --pull` wrote its own config with
  `quota: ${BST_CACHE_QUOTA:-50G}`, which replaced cache-warm's quota. BuildStream passes the
  quota to casd as `--quota-high`, so a 50G quota on a CAS that holds more would expire the
  warm artifacts every later job relies on. The task now layers its config over the box's
  `~/.config/buildstream.conf` and sets no quota itself (`docs/skills/mise.md` § BST CAS
  quota); the explicit value stays as a guard.
- **`--builders`/`--max-jobs` on the command line.** The same `--config` replacement drops
  cache-warm's concurrency sizing (§ …but that sizing only reaches callers that use the
  *default* user config). The task computes the same formula (2 GiB per compiler, at most
  one per core, two builders) and passes it as bst global options, which override the
  config file. On a 12-core, 30 GiB laptop that gives 2 builders × 6 jobs.
- **Checkout at depth 2, `--base HEAD^1`.** The default `pull_request` ref is the PR merged
  into its base, so `HEAD^1` is the base and the diff is exactly the PR.
- **`cache: false` on `jdx/mise-action`, on every VPS job (#1127).** On this persistent box
  the tools already live in `/root/.local/share/mise`, so the action's default
  `actions/cache` round trip installs nothing. A **hit** downloads a 621 MB tarball and
  extracts it over identical tools (1m44s of a 1m45s step, run 37588594526, after which
  `mise install --locked` reported all 11 tools "already installed"). A **miss**, after any
  `mise.lock` or mise-version change, tars and uploads the whole directory (5m13s of
  cache-warm's 5m19s `Setup mise`, run 37515434814). The `self-hosted` entries also grew
  503 → 621 MB in a week and pushed the repo's Actions cache past GitHub's 10 GB limit.
  `build-changed.yml`, `build-iso.yml` and `bench-cold-build.yml` set `cache: false`.
  `cache-warm.yml` set it only on the VPS path while it still had a Blacksmith fallback;
  with the fallback removed (2026-10-09) it is a plain `cache: false` too. Old versions are
  pruned by the weekly GC instead (§ Weekly GC on the VPS runner (#938)).

**Security.** The job runs PR-authored code (the task, the workflow, every element's
commands) as root on a persistent host. That is acceptable only because it is limited to
same-repo branches, whose authors already have write access, and it only gets the
**pull** token, so a PR can't write to bow. The `if:` guard protects this job only. A fork
PR can edit any workflow to target `krytis-vps`, as it could before this gate existed. What
stops that is the repository's fork-PR approval policy. It was `first_time_contributors`,
which lets a returning outside contributor's fork PR run with no approval. With this gate,
it was changed on 2026-10-07 to `all_external_contributors`, so every outside contributor's
fork PR waits for a maintainer to approve the run. Check it with `gh api
repos/starlit-os/krytis/actions/permissions/fork-pr-contributor-approval`. **Approving a
fork PR's run approves whatever workflow that PR contains**, so read its `.github/` diff
before clicking.

Verified 2026-10-07 against current `main`, re-applying #735's `-Dm440` to
`core/sudo-rs.bst`, then #740's form forced to rebuild, each together with a
`files/xdg-terminals/` edit:

| Where | #735 break | #740 form |
|---|---|---|
| laptop, `mise run build-changed` | fails with `/buildstream-install/etc/sudoers: Permission denied`, 77 s (toolchain check ~40 s) | both elements built, 47 s |
| `krytis-vps`, throwaway PR #1123 | same failure, whole job 2m17s (run 37601402591) | passes, whole job 2m03s (run 37601748225) |

On the VPS all 67 toolchain artifacts were local hits, and checkout plus setup took under
10 s once `cache: false` was in. A PR touching no BuildStream input finishes in seconds
(run 37588594526). The first two VPS runs queued for 1h45m behind a dispatched cache-warm.

## One required check: `ci-passed.yml` (#1562)

`CI passed` waits for every other `pull_request` workflow run on the PR's head SHA and
passes only when each one concluded `success`, `skipped` or `neutral`. The logic is
`scripts/ci-rollup.sh`, which runs locally too: `GH_TOKEN=… scripts/ci-rollup.sh <head-sha>`
gives the same verdict. The point is that ruleset "Main" can require this one check
instead of a hand-kept list. Swapping the ruleset to it is a repo-settings change for a
maintainer, not part of a PR.

- **Poll workflow runs, not check runs.** A job behind `needs:` has no check run until
  the jobs it waits on finish. Between vuln-diff's two `scan` jobs ending and its `diff`
  job being queued, every check run that exists is complete, so a check-run poll can pass
  a PR whose required gate hasn't started. A workflow run stays `in_progress` until its
  last job ends. (`actions/runs?head_sha=<sha>&event=pull_request` gives them.)
- **Keep a floor of required names anyway.** The rollup can poll before GitHub has
  created a sibling run for the same event. The workflow passes `Checks`,
  `Vulnerability Diff` and `Build changed elements` as names that must appear, and fails
  if one hasn't within `CI_ROLLUP_GRACE` (600 s). Any other PR workflow is included with
  no edit, so a new gate is covered as soon as it exists.
- **Only the newest run per workflow counts.** `checks.yml` also runs on `edited` and
  cancels its older run, so an older `cancelled` run is superseded, not a failure. The
  rollup follows the same event types for the same reason.
- **Why a polling workflow, not dakota's gate job.** dakota `1713308` makes a sometimes-skipped
  check requirable with an `always()` gate job that `needs:` the conditional jobs (deferred in
  #479 until krytis had such a check). That only works inside one workflow, because `needs:`
  can't cross workflow files, and krytis's gates are three separate workflows on purpose
  (`build-changed.yml` stays out of `checks.yml` so an `edited` event can't cancel a VPS build).
  So the rollup reads the runs instead. Inside a single workflow, prefer dakota's pattern; the
  `diff` job in `vuln-diff.yml` is already one (`if: always()`).
- **A job re-run does not re-run the rollup.** Re-run `CI passed` after the fixed job
  goes green, or push again.
- **It can sit for hours.** `Build changed elements` has one VPS runner and queues behind
  cache-warm (1h45m observed, above), so the rollup runs with GitHub-hosted's 360-minute
  maximum. It polls every 30 s with the workflow's own token (`actions: read`), which
  is far under the API limit.

Verified 2026-11-10 against existing PR heads: #1569 and #1564 (all green → exit 0), a
head whose `Checks` failed (exit 1, names it), a head with a cancelled `Vulnerability Diff`
(exit 1), and a required name that never appears (exit 1 after the grace period).

## Tracking diff guard

`tracking-diff-guard.yml` (#2198) is required by ruleset "Code owners". That ruleset lets
a PR that touches only `elements/` merge with no review, so the guard limits what such a
PR may change there. It runs on every PR except the code owner's (`kitten-lily`) and
Renovate's (a bypass actor anyway), and a skipped run counts as passing. It fails unless:

- every changed file is an existing `elements/**.bst`, modified (no add, delete or rename);
- the parsed YAML differs only in `ref:` values, `url:` values that keep their origin, and
  the `version`/`pkgrel` variables (comments don't count: they aren't in the parse);
- every new git ref, and every new commit SHA in a forge tarball URL, is reachable from
  one of the upstream's own branches or tags.

**A URL keeps its origin** when its scheme and host are unchanged and:
- on a forge (GitHub, GitLab, Codeberg, sourcehut), its owner/repo is unchanged;
- on PyPI, the project name in the filename is unchanged, because the directories are a
  content hash;
- anywhere else, every directory that isn't a version (`glib/`, `crates/serde/`) and the
  filename up to its first digit are unchanged.

**Why reachability needs a fetch, not `git fetch <sha>`.** GitHub serves a commit from any
fork through the parent repo's URL. On 2026-12-21, `git fetch
https://github.com/noctalia-dev/noctalia.git 5e2cedc3…` fetched a commit that exists only
in `kitten-lily/noctalia`. So the guard first compares the SHA with the tips from `git
ls-remote <url> 'refs/heads/*' 'refs/tags/*'`. Failing that, it fetches only those refs
(never `refs/pull/*`, which carries fork commits) with `--filter=tree:0` and asks whether
the commit arrived. That probe runs with `GIT_NO_LAZY_FETCH=1`, because a partial clone
otherwise fetches a missing object on demand, which is exactly the fork-commit fetch. Every URL the guard hands to git comes from the PR, so it goes after `--` and must be
`https://`, and git runs with `protocol.allow=never` plus `protocol.https.allow=always`.

**The PR never supplies the guard's code.** The job checks out the base commit, fetches
`refs/pull/<n>/head` only as data to diff, and runs `main`'s script and lockfile. The
workflow file itself comes from the PR, which is safe only while no actor that can edit
workflows is subject to the check: the tracking bot's token has no `workflows`
permission.

**A legitimate PR it fails** (a human commit pushed onto a bot branch, a new source, a
URL moving host) merges through the owner's ruleset bypass. Run it locally with `mise run
tracking-diff-guard --base origin/main --head <branch>`. Its unit tests (`mise run
tracking-diff-guard --test`) run in Static gates. Before it was turned on, a replay over the
bot commits of the last 150 tracking PRs passed all of them. The slowest took 8 s, which was
a full commit fetch for a describe-style ref.

**Open PRs need a fresh event after a new required check lands.** A PR opened before the
workflow existed never gets a run, so the ruleset holds it forever. Close and reopen it to
send a `reopened` event, but not in the first moments after the workflow's PR merges.
GitHub runs `pull_request` workflows from the PR's merge ref, and rebuilds that ref lazily.
On 2026-12-21, #2203 and #2204 were reopened 33 s after #2210 merged. Every other workflow
ran, but the guard didn't, because the merge ref still predated it. A second reopen a few
minutes later ran the guard on both PRs, and both passed. Check that the ref has the file
first:
`git fetch origin refs/pull/<n>/merge && git cat-file -e FETCH_HEAD:.github/workflows/<file>`.

## Cold-build benchmark: `bench-cold-build.yml` (#1126)

Times a **cold** build on one runner: an empty local cache and no artifact remote at all,
the build a junction bump forces on cache-warm. Dispatch-only, and kept after #1126 for the
next runner evaluation (plan D8). The plan, decisions and results live in
`docs/plans/done/2026-10-07-vps-cold-build-benchmark.md`.

**Measured 2026-10-07/09 (#1126).** These are build-step wall times, and the full row
excludes a 4h44m hung-download stall on krytis-vps:

| | Toolchain (159) | Rest (758) | Cold full (917) |
|---|---|---|---|
| krytis-vps (Contabo, 6 vCPU, 2 × 3) | 13h43m | 17h46m | **31h29m** |
| one.com Cloud server L (8 vCPU, 2 × 4) | 5h50m | 6h29m | **12h19m** |

Per element, krytis-vps took 2.2–3.2× as long (2.54× over the 141 shared elements ≥1 min).
That is far more than the core ratio (1.33×), and neither box showed steal or meaningful
iowait. A cold full build on krytis-vps does not fit cache-warm's 24h `timeout-minutes`;
on L it does. The move is #1145.

- **Two phases per runner.** `phase=toolchain` wipes `~/.cache/buildstream` and builds
  `components/llvm.bst`, `components/rust.bst` and `bootstrap/go.bst` with `--deps all`:
  159 elements, all freedesktop-sdk, 67 of them the Toolchain Gate's set. `llvm` and
  `rust` alone cover only 66 of the 67; `bootstrap/go.bst` is in `oci/krytis/image.bst`'s
  closure but not theirs (`bst show --deps all`, 2026-10-07). `phase=full` never wipes,
  refuses to start unless that whole closure is cached locally, and builds the image
  closure. Cold full time is the sum of the two walls.
- **No remote cache, then checked.** The workflow's `buildstream.conf` lists no servers, so
  no bow token reaches a bench box. It also sets `override-project-caches: true` for
  artifacts and sources. Without that, freedesktop-sdk's `project.conf` still points the
  build at `cache.freedesktop-sdk.io`, which served 33 of the toolchain phase's 159
  elements to the first smoke run (§ Why every freedesktop-sdk artifact pull missed, the
  correction at its end). The "Cold check" step (`scripts/bench-compare.py check`) fails
  the run if any element was pulled. It did fail that smoke run, as designed.
- **Same sizing as cache-warm.** The `builders`/`max-jobs` formula is copied unchanged,
  overshoot included (§ Build concurrency is `builders` x `max-jobs`), so a result says
  what production would get on that box. Quota is 100G on every runner.
- **What it records.** `bench.env` (runner, phase, commit, CPU, RAM, sizing), `timing.txt`
  (epoch START/END of the build step and its exit status), `host.txt`, `vmstat.log`
  (`vmstat -n -t 30`, started and killed inside the build step so it cannot outlive it),
  `oom.txt` (kernel log since START), `states.tsv` and `bst-build.log`, uploaded as
  `bench-<runner>-<phase>-<run>-<attempt>`. `vmstat` comes from `procps`, which
  `provision.sh` installs because Debian does not count it as `required`.
- **No `concurrency:` group.** Each runner takes one job at a time already. A group would
  keep one pending run and drop a second dispatch silently (§ `concurrency:` without
  `queue: max` silently drops queued runs, not just cancels in-progress ones).
- **`resume=true`** keeps the cache on a toolchain run, to continue one that died on an
  upstream fetch. Without bow's source cache, every source comes from upstream.
- **`phase=full` pre-fetches the seven VideoLAN-hosted sources** (fdsdk's `dav1d`, `x264`,
  `nv-codec-headers`; gnome's `libdvdcss`, `libdvdread`, `libbluray`) with real git through
  a local `git daemon`. Anubis on VideoLAN's forges intermittently crashes the dulwich-based
  `git_repo` fetch with a `BUG` that aborts the build (docs/skills/bst.md § `git_repo`
  (dulwich) fetches can be blocked by Anubis, and abort the whole build). Those sources
  are missing from the bench's fetch timings.

Compare runs with `mise run bench-compare <run> <run>`, one argument per column, `+` to join
a resumed run's attempts (`111+222`). It prints wall time, the sums of per-element build and
fetch times, CPU steal and iowait (mean and p95), peak swap, OOM kills, and per-element times
for the 67 toolchain elements plus the 20 slowest others.

**The window.** `mise run bench-window open` disables `publish.yml` and every workflow on
`origin/main` whose `runs-on` names `krytis-vps`, deriving the list each time (on 2026-10-07:
`build-changed.yml`, `build-iso.yml`, `cache-warm.yml`, `runner-vps-gc.yml`). It refuses to
open unless the fork-PR approval policy is `all_external_contributors`. What it disabled is
stored in the repository variable `BENCH_WINDOW_DISABLED`, so `close` works from any machine
and re-enables exactly that list, never a workflow a human had already turned off.
`bench-window status` shows all of it; `--dry-run` prints the `gh` calls instead.

**A scheduled run that falls inside the window is skipped, not deferred.** Disabling a
workflow drops the cron events that fire while it is disabled. Re-enabling does not replay
them. #1126's window closed at 06:52 UTC on 2026-10-09, and that day's 01:41 cache-warm
never ran, not even late (GitHub usually delivers it around 07:40). After `bench-window
close`, dispatch whatever scheduled job the window swallowed.

**A bench box registers with `RUNNER_VPS_NO_DEFAULT_LABELS=true`.** `runner-vps:register`
then passes `--no-default-labels` (present in actions/runner 2.338.0's `config.sh`, which
requires `--labels` alongside it), and checks the labels GitHub reports before starting the
service. It fails if they are not exactly `RUNNER_VPS_LABELS`. The check is there because a
box that already has a `.runner` file reuses its old registration and never sees the flag.

## Scheduled Workflow Cron Delay

`cache-warm.yml` and `track-bst-sources.yml` were both `cron: '0 6 * * ...'`
— same trigger minute, no relation to each other otherwise (different
jobs, different runners, `track-bst-sources.yml` runs on GitHub-hosted
`ubuntu-26.04` with no self-hosted/concurrency-group involvement at all).
Investigated 2026-09-11 after their actual fire times (`created_at` on the
`schedule`-event run) looked "inconsistent." They weren't inconsistent —
they were **delayed, in lockstep, by a growing amount**:

```
2026-09-11  cache-warm 10:08:17   track-bst-sources 10:08:58
2026-09-10  cache-warm 10:11:17   track-bst-sources 10:11:42
2026-09-09  cache-warm 10:17:37   track-bst-sources 10:18:16
2026-09-08  cache-warm 10:13:18   track-bst-sources 10:13:38
2026-09-07  cache-warm 10:56:19   track-bst-sources 10:57:03
```

Both workflows landing within ~40 seconds of each other, every single day,
rules out anything in either workflow's own config (concurrency group,
runner assignment, job steps) — the delay is upstream of all of that, at
GitHub's own scheduler. The gap from the intended `06:00 UTC` grew over
several weeks rather than staying constant noise: ~20–30min in mid-August,
~1–2h by late August, a consistent ~4–5h by September. GitHub's own docs
acknowledge scheduled workflows can be delayed under load and specifically
call out the top of the hour (`:00`) as worst — every cron everywhere piles
up there — but a *sustained* multi-hour daily delay is well beyond the
"occasional few minutes" their docs describe; this reads as scheduler
backlog specific to this repo/account, not routine jitter.

Moving off the hour reduced exposure to top-of-hour contention, but
GitHub still created scheduled cache warms at 02:32–23:22 UTC, typically
around 08:45, in the [#2054 sample starting 2026-11-01](https://github.com/starlit-os/krytis/issues/2057#issuecomment-7649083484).
Creation time precedes any wait for the VPS runner.

Treat `cache-warm.yml` (`41 1 * * *`) as a backstop sometime each day,
including weekends (#2063). Its nominal 01:41 UTC slot guarantees no
ordering with hourly tracking (`13 * * * *`) or weekday publish
(`30 3 * * 1-5`). Publish checks cache coverage independently.

### Adding `schedule:` to a dispatch-only workflow silently disables every `if: inputs.*` step

On a `schedule` event there are no inputs at all — every `inputs.<name>` is
null, including ones declared with `default: true`. A `default:` belongs to the
`workflow_dispatch` form, not to the workflow. So a step guarded by
`if: inputs.publish_sealed` did not run on the cron trigger, and nothing
reports an error: the step shows as skipped, the job is green, and the artifact
that step produced is simply never refreshed.

#824 added `schedule: '30 3 * * 1-5'` to `publish.yml`, whose five sealed-image
steps were all `if: inputs.publish_sealed` with `default: true`. Left alone,
every scheduled run would have republished `:latest` and never touched `:sealed`
— the tag users actually boot under Secure Boot — while looking entirely
healthy. `verify-sealed.yml` would have kept passing too, because it tests
whatever `:sealed` currently is, not whether this run produced it.

The fix then was a workflow-level `PUBLISH_SEALED: ${{ github.event_name ==
'schedule' || inputs.publish_sealed }}` tested by each sealed step. #2084 removed
the input instead: every publish now has a sealed half, so there is nothing to
resolve. Where an input must stay, resolve it once in `env:` like that, not at
each guard, so the sites cannot drift apart.

**Audit every input when adding a trigger, not just the one you came for.** The
null default is only wrong where falsy is not the safe answer. `publish.yml`'s
remaining inputs, `force_publish` and `repro_test`, are both safe when null.
Only a `default: true` input is a live trap.

---

## BST Cache in CI

### casd quota

`cache.quota` in `buildstream.conf` controls the local CAS size. **4G is too small** for a full build — casd fills it, can't evict active blobs, and crashes:

```
OutOfSpaceException: disk usage above maximum quota and no inactive blobs are available for deletion
terminate called after throwing an instance of 'std::system_error'
```

Use **50G** for a full `cache-warm` build of the image's runtime closure. **krytis-vps
uses 200G since #1155** (100G from #1077), because `--deps all` also keeps the whole build
closure (toolchain included). It is the one.com Cloud server L since #1145, with a 394G
disk; 83G was in use at cutover, 63G of it the CAS. 200G of CAS leaves about 110G for the
OS, `cas/tmp` scratch space (§ A killed casd leaks `cas/tmp`, and it is the box's disk
ratchet (#938)) and `build-iso`'s podman storage. On the old 197G Contabo box the quota was
100G. `cache-warm.yml` sets it directly, since the job only runs on `krytis-vps`.
**`build-changed.yml` and `bench-cold-build.yml` set the same 200G** because they share
this CAS. A job writing a lower quota makes casd evict down to it, throwing away the warm
closure every later job relies on.

### A toolchain rebuild does not fit in 6 hours

With `--deps all`, the first cache-warm after a junction bump compiles freedesktop-sdk's
toolchain on the VPS. Run 37003574522's first attempt hit the old `timeout-minutes: 360`
(GitHub's default) after building 123 elements (`bootstrap/build/gcc-stage2` 61 min,
`bootstrap/gcc` 70 min) without reaching `components/llvm.bst` or `components/rust.bst`.
Nothing was lost: every artifact pushes to bow as it finishes, so a re-run resumes from
there. But one rebuild needed several manual restarts. `cache-warm.yml` now sets 1440
minutes (self-hosted jobs may run up to 5 days). A hosted runner's 6h limit is one reason
its Blacksmith fallback was dropped (#1127).

### A slow bow must not hold the runner: `bst-push-guard.py`

`timeout-minutes` can't tell a toolchain rebuild from a stuck upload. On 2026-12-20, run
50594167278 finished its last build 8 minutes in, then spent the rest of the 24h pushing to
bow at about 0.4 MB/s. Three PR builds waited about 12h40 behind it, and a publish 21h. bow
had just moved hosts, so its cache was empty and every artifact had to be sent again, over a
path that dropped full-size packets. Once that was fixed, run 50783014518 sent 317 artifacts
and 584 sources in 10 minutes.

cache-warm now runs `bst` through `scripts/bst-push-guard.py --limit-minutes 60`, which stops
it once push jobs are all that has run for an hour (#2233) and fails the job with an error
that names the uploads still going. The local cache keeps everything built, so the next warm
resumes. **When you see that error, check bow and the network path to it, not the build.**

The guard reads bst's log. As of bst 2.8.2 a job's own `START` and `SUCCESS` lines end in its
`.log` path, but `SKIPPED` and `FAILURE` print a message instead (`SKIPPED Pull`). A pattern
that expects the path everywhere leaves every skipped pull "running", and the guard then never
fires. Replay a real run's log after changing it; `mise run bst-push-guard-test` covers both
forms offline.

### Reading a cache-warm run: the cache report

cache-warm writes a job summary rendered by `scripts/cache-summary.py`, the same way
`vuln-scan.yml` writes its report with `scripts/vuln-summary.py`. It also uploads
`krytis-cache-report-<run>-<attempt>` (90 days), which holds the summary, `states.tsv`
(`bst show --deps all` state, full key and name of every element after the build) and
the teed `bst-build.log`. The summary shows:

- **`N of TOTAL` elements cached** for the whole build closure, plus the toolchain count
  (`bootstrap/*`, `llvm`, `rust`, the Toolchain Gate's set);
- a cached/total table per project (krytis, freedesktop-sdk, gnome-build-meta);
- **this run**: how many elements it built, pulled, pushed and failed, read from the
  closing `[HH:MM:SS][key][op:element] SUCCESS <element log>` line bst writes per
  element. The key resolves the name, because the element column is truncated on a narrow
  terminal. Elements built but **not pushed** are listed explicitly, since the runner's
  cache will evict them. A pull the remote cannot serve ends `SKIPPED Pull`, not
  `SUCCESS`, so it is not counted as pulled. `fetch:` operations are parsed too (#1126), so
  a failed source fetch is counted under failed. Only operations that **never** reached
  their closing `SUCCESS` count, though. bst also logs a `FAILURE` line for one attempt
  inside an operation, for example one mirror URL during a fetch that then succeeds from
  another (bench run 37664669187, `components/bison.bst`);
- the built elements, slowest first. Against run 37003574522's first attempt, the slowest
  was `components/grpc.bst` at 1h21m, ahead of `bootstrap/gcc` at 70m;
- every uncached element with its state and key, toolchain first.

The build step tees bst's output under `set -o pipefail`. Without pipefail, the step's
`bash -e` shell would take `tee`'s exit code and a failed build would go green, undoing
#741.

### `actions/cache` path spec determines the version hash

`actions/cache` computes an internal **version** from the `path:` input (a hash of paths + compression). This version is part of every lookup — including restore-key prefix matching. **Changing the path spec invalidates all prior cache entries, even those with matching key prefixes.**

```yaml
# These two configs produce different version hashes and cannot restore from each other:
path: ~/.cache/buildstream

path: |
  ~/.cache/buildstream
  !~/.cache/buildstream/sources
```

When changing `path:`, expect a cold-start run. Subsequent runs will find the cache.

### What to cache

The BST cache directory layout:

| Path | Content | Cache? |
|---|---|---|
| `cas/objects/` | Built artifact blobs | ✅ yes |
| `artifacts/` | Artifact refs (34 MB) | ✅ yes |
| `cas/tmp/` | casd staging (~18 GB) | ❌ no — transient |
| `logs/` | Build logs | ❌ no |
| `sources/` | Fetched source archives | ❌ no |
| `elementsources/` | Element source metadata | ❌ no |

When using `actions/cache`, pin the paths to exactly `cas/objects` and `artifacts`:

```yaml
path: |
  ~/.cache/buildstream/cas/objects
  ~/.cache/buildstream/artifacts
```

The self-hosted runner with a volume mount already persists the CAS between runs — `actions/cache` is only needed when a GitHub-hosted runner job will consume the cache.

### Clearing the CAS

BST has no native `artifact gc` command. To fully clear the cache:

```bash
bst artifact delete '**'          # remove all artifact refs
rm -rf ~/.cache/buildstream/cas/objects/ ~/.cache/buildstream/cas/tmp/
mkdir -p ~/.cache/buildstream/cas/objects/
```

### Freedesktop SDK remote cache errors

`cache.freedesktop-sdk.io:11001` (their BuildGrid CAS) occasionally returns:

```
OutOfSpaceException: Insufficient storage quota
```

This is a server-side error on their infrastructure — their CAS is full. BST logs it as `WARNING`/`FAILURE` for the cache pull but falls back to fetching sources from upstream and building locally. The build continues; it's just slower. No action needed on our side.

**A blob timeout on a *source* pull is fatal, not a fallback.** Seen on melog on
2026-11-30, building the fdsdk 26.08.5 bump (#1819) with `--push`: the index lookup on
`cache.freedesktop-sdk.io:11001` hit, then the blob download sat until gRPC status 4
(`Failed to download blob <digest>: 4`, five minutes each). On an *artifact* pull bst
gave up and built the element. On a *source* pull (`Failed to pull source: Failed to
download blob …`, `bootstrap/gawk.bst` and `bootstrap/glibc.bst`) the fetch failed
outright, with no fallback to the upstream URL. The build stopped after 58 minutes without
compiling anything (`Fetch Queue: … failed 2`). Rerunning with that cache dropped fixed
it, as `mise.md` § Standard build workflow describes (`override-project-caches`).

### Publish refuses a cold bow cache

`publish.yml` builds on Blacksmith with `mise run build --pull` and is only cheap
because `cache-warm.yml` (VPS, `push: true`) already compiled the same tree into
bow. When that assumption breaks it does not "build slower" — run
[36552776326](https://github.com/starlit-os/krytis/actions/runs/36552776326) started
after a junction bump (#993) had merged behind that day's cache-warm, found 37 of
916 elements in bow (`Pull Queue: processed 37, skipped 879`), compiled 878 for
4h55m and then died at `oci/krytis/image.bst` on `Insufficient storage quota` in the
local CAS. Nothing published, five Blacksmith hours spent.

The `Gate on warm bow cache` step runs `mise run bow-cache-check` before the build
and fails above 100 elements to compile. It has no override: the `allow_cold_cache`
dispatch input that skipped it was removed in #2084, so a cold tree is never compiled
on the publish runner. Inspect the warm job and bow storage before dispatching publish again.

**It runs after the toolchain gate and covers what that gate can't.**
`toolchain-cache-check` only asks whether `bootstrap/*`, `llvm` and `rust` can be
pulled. Since #1077, cache-warm pushes the toolchain, so a gnome-build-meta bump,
or a freedesktop-sdk bump whose toolchain is already in bow, passes it and can
still leave hundreds of elements to compile. The two gates also check bow
differently. `bst artifact show` asks only bow's **index**, which outlived
evicted llvm and rust data in #1094, so this count can come out too low when
storage has been evicted under the index. The toolchain gate checks storage too,
which is why it stays the gate for the expensive part.

**What it counts is bst's build plan, not the missing part of the closure.** `bst
build`'s default `--deps run` requires the target plus its runtime closure; a
required element that is cached or `available` remotely is only pulled, and only an
element that has to be *built* drags its build-deps (with their runtime closures)
into the plan (`Element._set_required`, `__schedule_assembly_when_necessary` in
BuildStream 2.7). `scripts/bow-cache-check.py` replays exactly that walk over
`bst show --format '%{build-deps}'/'%{runtime-deps}'` and `bst artifact show`
states. Counting every `not cached` line of `bst artifact show --deps all` instead
would call a warm tree cold whenever bow has evicted deps underneath a still-cached
stack — those are never pulled, so nothing refreshes them.

**`bst show`'s `%{state}` cannot answer this.** It reflects the local cache only
(the local-vs-remote caveat on "zero cache hits" further down this file), which is always empty
on an ephemeral runner. `bst artifact show` is the command that queries remotes, and
it does so serially, one round trip per element: ~3 min for the full closure. So the
task queries `--deps run` first and only falls back to `--deps all` when the target
is not already available — a publish after cache-warm on the same commit costs one
query.

Why 100: measured on the checkout it guards (2026-09-29, empty local cache):

| Tree | Would build | Wall |
|---|---|---|
| `0c0735a` — the commit that day's cache-warm built | 0 of 915 | 24s |
| `7fbaf3b` — five element bumps merged behind it, no junction change | 18 (all krytis) | 1m39s |
| `2539677` — after the #993 junction bump, never warmed | 579 of 918 (388 freedesktop-sdk, 119 gnome-build-meta, 72 krytis) — **fails** | 3m02s |

On `2539677` the whole closure shows 734 `not cached` lines in `bst artifact show
--deps all`; the plan is 579. That gap is the evicted-underneath case above.

Publish's own history agrees: every successful run since 2026-09-06 compiled 0–13
elements (`Build Queue: processed N`). A change to krytis's own elements can
invalidate at most krytis's 115 (junction elements never depend on krytis's), so
hundreds means a junction bump nobody warmed. Keys depend on
`include/image-version.yml`, so the task regenerates it first exactly as
`load-image` does — skip that and the check answers for a different key than the
build uses.

---

## uv sync in CI

Mise's experimental `[deps.uv]` feature (`outputs = [".venv/"]`) skips `uv sync` on re-runs if `.venv/` already exists. On a persistent self-hosted runner this means retried jobs find the venv but without the expected packages if the first run was incomplete.

**Fix:** add an explicit `uv sync` step after `mise bootstrap`:

```yaml
- name: Install Python dependencies
  run: uv sync
```

Don't rely on `[deps.uv]` auto-run for correctness in CI.

### `bst` is not on PATH — use `uv run bst`

`bst` is installed by `uv sync` into the project `.venv`; it is not placed on PATH. CI steps that call the bare `bst` binary fail with `bst: command not found` (exit 127). This bit the `cache-warm` workflow, which invoked `bst build …` / `bst show …` directly while `track-bst-sources.yml` correctly used `uv run bst …`.

**Convention:** every CI step that runs BuildStream must invoke it as `uv run bst …` (or `mise bst …`, which wraps the same thing). Never assume `bst` is on PATH.

---

## GitHub Actions: SHA Pinning and Org Allowlist

### SHA pinning — do it by hand; `mise lint` does not auto-pin

`mise lint` (`mise/tasks/lint`) only runs `podman build` + `bootc container lint` against the `Containerfile` — it does **not** run `actionlint` and does not touch `.github/workflows/` at all (verified by reading `mise/tasks/lint` and `mise.toml`'s `[tools]`: no `actionlint` tool or task exists anywhere in this repo as of 2026-07-30). An earlier version of this doc claimed `mise lint` auto-upgrades floating action tags to pinned SHAs — that was wrong; there is no such safety net. Pin every new `uses:` reference to a full commit SHA with a version comment yourself before committing (`uses: actions/checkout@<sha> # v7`), by copying an existing pinned reference to the same action elsewhere in `.github/workflows/` when one exists, or resolving the tag to its commit SHA via `gh api repos/<owner>/<repo>/commits/<tag>` (or the GitHub UI) otherwise — use the `commits/<tag>` endpoint, not `git/refs/tags/<tag>`: the latter returns the tag *object's* own SHA for an annotated tag (not a valid pin target), while `commits/<tag>` resolves either an annotated or lightweight tag straight to the underlying commit SHA.

### Org allowlist

krytis restricts which external actions may run (`allowed_actions: selected`, with
`sha_pinning_required: true`). Any `uses:` that matches no pattern on the list is blocked at
runtime: the workflow fails with `startup_failure` and creates no jobs.

**The list is readable without org admin, at repo level** (verified 2026-10-09): `gh api
repos/starlit-os/krytis/actions/permissions/selected-actions` returns `patterns_allowed`. The
org-level endpoint below needs `admin:org`, but this one does not. A maintainer's token can
also `PUT` it, which is a Security Gate change: ask first. Check a new `uses:` against it
before opening the PR, not after the first run fails.

**`*` in a pattern does not cross `/`, so `owner/repo@*` does not cover a sub-path action
in that repo.** `actions/cache@*` was on the list, yet `actions/cache/restore@<sha>` and
`actions/cache/save@<sha>` failed vuln-diff's first run on #1160 (2026-10-09). Their own
patterns (`actions/cache/restore@*`, `actions/cache/save@*`) had to be added. Match the
**full path** of every `uses:` against the list.

**CodeQL default setup needs only `github/codeql-action/*@*`.** krytis keeps
`github_owned_allowed: false`, so default setup's dynamic workflow (#1183) would be blocked
without that pattern. Its `actions/checkout` was already allowed. Default setup was
enabled on 2026-11-15 with that one pattern added, and the first run (actions + python)
passed. `github_owned_allowed` stayed off. It isn't needed, and turning it on would
allow every `actions/*` and `github/*` action, not only CodeQL.

**Easy to miss when adding a *new* action, not just re-pinning an existing one.**
Hit for real in PR #689: two new workflows added `actions/checkout` and
`jdx/mise-action` (both already used elsewhere in this repo, already
allowlisted — fine) alongside `actions/upload-artifact` (genuinely new,
zero prior uses anywhere in `.github/workflows/`) without flagging the
latter for an allowlist check at all, until the user asked directly. This
section used to say an agent could not check membership at all, because the
org endpoint (`orgs/<org>/actions/permissions/selected-actions`) needs
`admin:org`. The repo endpoint above answers the same question. **Checklist
for any new `uses:` line:** match its full `owner/repo[/path]` against
`patterns_allowed`. If nothing matches, call it out in the PR description and
ask the user before adding a pattern. Do not assume "it's a well-known action"
is the same as "it's allowlisted".

**Hit a second time in PR #793 (issue #656), post-merge this time — the checklist above was skipped, not just missed by oversight.** `actions/create-github-app-token` was genuinely new to `.github/workflows/track-bst-sources.yml` (0 prior uses in the repo), landed in a plan (#710) and PR (#793) that never called out the allowlist question, and merged clean — `Static gates` doesn't run `actionlint` or touch workflow policy at all (see § SHA pinning above), so nothing in CI catches this before merge. The break only surfaces on the next real dispatch, as `startup_failure` with **zero jobs created** — no job logs, no check-run for the workflow, `gh api .../actions/runs/<id>/logs` 404s. The only place the actual reason appears is the run's web UI **Annotations** panel, reachable by opening `https://github.com/<org>/<repo>/actions/runs/<id>` in a real browser (`gh run view`/`gh api` surface nothing beyond the generic `startup_failure` conclusion):

```
The action <owner>/<repo>@<sha> is not allowed in <org>/<repo> because all actions
must be from a repository owned by <org> or match one of the patterns: <allowlist>.
```

Fix is entirely org-side (Settings → Actions → General → Allow select actions, on the org, not the repo) and needs an org admin — confirmed via `gh api orgs/<org>/actions/permissions/selected-actions` returning 403 even from an authenticated `gh` session. **Since nothing in CI catches this before merge, do not treat a clean `Static gates` run as proof a new third-party action will actually execute** — grep for prior use and ask before merging, the same discipline #689 already called for, now with a second confirmed cost of skipping it.

### `remove-unwanted-software` → `free-disk-space` migration (#703)

`ublue-os/remove-unwanted-software` had no push since 2025-10-10 and no `v10`
tag was ever cut (tags stop at `v9`), so Renovate's `github-tags` datasource
couldn't resolve a digest for the pinned commit `695eb75b…` used in
`cache-warm.yml`/`publish.yml`. Replaced with `hastd/free-disk-space`
(properly tagged, actively maintained, same action `zirconium-hawaii` already
uses), first at `78ec0490f953d89f024c95d0c293e6307ceac02e # v0.1.1` and now
at `68572aeaadb7f76bd408246328e95926323402b5 # v0.1.2` — see the lag note
below for why it landed one release behind on purpose.

**The old action's per-tool boolean inputs were dead code.** Reading
`action.yml` at the pinned commit shows the composite step reads only
`extra-squeeze`; `cache-warm.yml`'s `remove-dotnet`/`remove-android`/
`remove-haskell`/`remove-codeql` inputs were silently ignored the entire time
(composite actions warn, not error, on unrecognized inputs) — it ran the same
fixed `rm -rf` list as `publish.yml` without `extra-squeeze`. If a similar
action's inputs ever look suspicious, read the composite `action.yml` at the
exact pinned SHA rather than trusting the input names in the calling
workflow.

**`hastd/free-disk-space`'s bare defaults (no `with:` block) are a superset**
of what the old action + `extra-squeeze: true` ever removed — its default
path list already includes `/opt/hostedtoolcache/{CodeQL,PyPy,Python,Ruby,
go,node}` and `/usr/share/miniconda` (the old `extra-squeeze` set) alongside
`/usr/share/dotnet`, `/usr/local/.ghcup`, `/usr/local/lib/android`,
`/usr/lib/{firefox,llvm-*}`, `/opt/{az,google,microsoft,pipx}`, etc. Neither
krytis workflow uses `actions/setup-python`/`setup-node` (both install
Python via `uv`/mise), so the extra paths the new default also clears
(`/opt/hostedtoolcache/Python`, `/usr/local/lib/node_modules`, …) are safe.
Net: both workflows now run the *identical* input-free step, and it frees
more than either did before — no `include:`/`exclude:` mapping needed.

**The deliberate one-release lag was the proof, and it paid out.** `v0.1.1`
was pinned on purpose, one release behind newest. Diffing `v0.1.1...v0.1.2`
via GitHub's compare API showed the only functional change is an opt-in
`skip-if-available` input (default empty, unused here) — the default
path-removal list is byte-identical between the two tags — so the older pin
cost nothing behaviorally and left Renovate a real minor bump to open. That
bump was the actual end-to-end proof, which `mise run renovate-check
--dry-run` cannot give: a dry run proves extraction succeeds, not that
Renovate can open and auto-merge a real PR for the dependency. It did.
`83df8ec` (`chore(deps): update hastd/free-disk-space action to v0.1.2`,
renovate[bot], 2026-09-03) auto-merged under the blanket
`digest`/`pin`/`patch`/`minor` rule with no exception needed, and both
workflows now carry the v0.1.2 SHA. #703 closed the same day.

### Pin the mise version, not just the action

`jdx/mise-action` is SHA-pinned like every other action, but until this was
fixed the *mise binary it installs* was not pinned at all — and the action
only installs or self-updates when a `version:` input is present. Its
`setupMise()` logic is:

- no mise binary on the box → install latest (or `version:` if given);
- binary present **and** `version:` requested → `mise self-update <version> -y`
  when the installed one differs;
- binary present and **no** `version:` requested → do nothing at all.

On an ephemeral runner the third case never happens. On the persistent
`krytis-vps` box it happens on every run forever: whatever mise version first
landed there stays, silently, while `Setup mise` still reports success. The
box sat on 2026.9.5 (2026-09-10) for nine days while hosted runners moved to
2026.9.11.

That skew broke [run 35461887730](https://github.com/starlit-os/krytis/actions/runs/35461887730):

```
mise ✗ usage@6.10.0 failed: packslip release was recorded by the transparency
log at 2026-09-19T13:40:28Z, after the allowed cutoff 2026-09-18T18:39:35Z;
refusing to bypass minimum_release_age
```

mise defaults `minimum_release_age` to **24h**, and 2026.9.5 applied that
cutoff even to an exact version replayed from `mise.lock`.
[jdx/mise#13128](https://github.com/jdx/mise/pull/13128) (2026.9.7) stopped
the cutoff from rejecting locked versions, and
[jdx/mise#13251](https://github.com/jdx/mise/pull/13251) (2026.9.10) did the same for
an exact `packslip:` pin. Renovate merged `usage` 6.10.0 three hours after
release; every runner on ≥ 2026.9.7 installed it, the VPS refused. The
`Static gates` job on that same PR passed — hosted runner, current mise — so
the bump looked safe to auto-merge.

Reproduced and fixed locally against the same tree and the same `mise.lock`:

```bash
mise install --locked usage            # 2026.9.6  → refuses
/tmp/mise/bin/mise install --locked    # 2026.9.11 → installs usage 6.10.0
```

So every `jdx/mise-action` step now carries a pinned `version:` (31 of them
across 8 workflows), Renovate-tracked — see [`renovate.md`](renovate.md)
§ Pinning the mise version. Two rules follow:

- **Never add a `jdx/mise-action` step without `version:`.** Without it the
  step is a no-op on any persistent runner, which is exactly where a stale
  toolchain is hardest to notice. `mise run mise-pin-check` enforces this in
  `Static gates`: every step must pin, every pin must carry the `# renovate:`
  annotation the custom manager anchors on, all 31 must agree, and none may
  sit below 2026.9.10 (the first release that installs an exact `mise.lock`
  pin inside the `minimum_release_age` window). Nothing else notices the
  regression — the drift is silent by construction, which is why the gate
  exists rather than just the convention.
- **A hosted-runner check passing says nothing about the VPS toolchain.**
  When a tool install fails there for a reason that makes no sense elsewhere,
  read the version line the action prints (`2026.9.11 linux-x64 (…)`) first.

### CI installs only the mise tools a job runs

Every `jdx/mise-action` step has an `install_args` list of the `[tools]` its job
actually runs. Before this, all 11 tools were installed in every job, so a bad download
of a tool the job never runs could fail it. On 2026-12-01 that happened in several runs
with `bat` (used only by `mise run runner/logs`), `usage` and `fnox`.

| Tool set | Jobs | `install_args` |
|---|---|---|
| base | bench, build-changed, build-iso, cache-warm, Static gates, verify-sealed | `python uv` |
| track | every `track-*` job in `track-bst-sources.yml` | `python uv jq` (`scripts/tracking-*.sh`, `commit-tracking-update.sh`) |
| scan | vuln-diff, vuln-scan | `python uv jq grype` |
| publish | publish | `python uv jq grype oras cosign fnox github:protonpass/pass-cli` (`push`, `sign`, `pull-keys`) |
| (own) | grype-db-cache | `grype` |

`bat`, `gum` and `usage` are installed in no CI job. mise parses a task's `#USAGE`
flags itself, so the `usage` binary isn't needed. `gum` appears in `track-gum` only as a
string. `mise/tasks/bst` falls back to `fnox` only when a cache token is missing from the
environment, and CI always sets it.

**`install_args` alone saves nothing. Two more settings are needed:**

- **`MISE_TASK_RUN_AUTO_INSTALL: "false"`** in each workflow's top-level `env:`. mise's
  `task.run_auto_install` defaults to `true`, and the first `mise run` then installs every
  missing `[tools]` entry before the task starts. Verified against an empty `MISE_DATA_DIR`
  with only `jq` installed: `mise run mise-pin-check` started installing all 11.
- **`mise bootstrap --yes --update --only packages,task`.** `mise bootstrap` is mise's own
  command (the repo's `bootstrap` task is its last part), and its `tools` part installs all
  of `[tools]`. `--only packages,task` keeps the apt packages and the task.

**A job that starts calling a new tool needs that tool added to its `install_args`.**
Otherwise it fails with `command not found`. Jobs that keep the action cache get their own
`cache_key_prefix` per tool set (`mise-v1-base`, `-track`, `-scan`, `-publish`). With one
shared key, whichever job saved first would decide what every other job restores.

**Static gates still resolves every tool.** `mise run mise-lock --check` runs `mise lock`,
which fetches release metadata for every `[tools]` entry, installed or not; that is the
check's job. It can still fail on a bad download of a tool no job installs.

### A `Setup mise` checksum mismatch: compare the `Actual` hash with GitHub's digest before suspecting the release

On 2026-12-01, `Setup mise` failed in two runs with the same `mise.lock`. Checks on
`main` at `a461b62` ([run 46703673393](https://github.com/starlit-os/krytis/actions/runs/46703673393))
and #1837's Vulnerability Diff ([run 46704145514](https://github.com/starlit-os/krytis/actions/runs/46704145514))
both stopped with:

```
aqua:sharkdp/bat@0.27.0: lockfile entry for bat@0.27.0 on linux-x64 locks https://github.com/sharkdp/bat/releases/download/v0.27.0/...: Checksum mismatch
Expected: sha256:0ac86f41…
Actual:   sha256:24219b44…   (the other run: cea9193b…)
```

The second run also failed `fnox`'s packslip check. Three facts showed this was a
bad download on the runner, not a re-uploaded release:

- **GitHub's own digest matched the lock.**
  `gh api repos/sharkdp/bat/releases/tags/v0.27.0 --jq '.assets[] | "\(.name) \(.digest)"'`
  gave `0ac86f41…`, and a local download hashed the same.
- **The `Actual` hash differed between the two runs**, and neither matched any bat
  release asset. A tampered asset gives the same wrong hash every time.
- **Re-running the failed jobs passed** with no change to the lock.

In the `main` run, bat failed 85 ms in, too fast for a download. That suggests the
bad file was already on the runner. The cause wasn't found.

Since #1838 a job installs only its own tools (§ CI installs only the mise tools a job
runs, above), so this now hits only a tool the job needs, or Static gates' `mise-lock
--check`, which still resolves every tool.

So: if the lock matches GitHub's digest and the `Actual` hash moves between runs,
re-run the job. If the same wrong `Actual` hash appears on every run, or GitHub's
digest no longer matches the lock, the release asset changed: stop there, because
that is the Security Gate.

## Buildbarn CAS (Quadlet)

krytis owns a Buildbarn deployment (`bb-storage` + `bb-remote-asset`) on the
self-hosted runner box, providing both a source cache (fixes upstream churn
like #233's CachyOS 404) and an artifact cache for krytis-specific elements.
See #234 and its sub-issues for the design rationale.

### Why Quadlet instead of `podman run` (unlike the runner)

The self-hosted runner (`mise runner:*`) is manually started/stopped around
CI activity — a `podman run` wrapper fits that lifecycle. Buildbarn is a
**persistent** host service that should survive reboots and restart on
failure, so it's modeled as Podman Quadlet units (`quadlet/buildbarn/`)
instead: `systemctl --user start/stop bb-storage bb-asset` after
`mise buildbarn:install` copies the units into
`~/.config/containers/systemd/` and reloads the user systemd manager.
There's no `buildbarn:start`/`buildbarn:stop` mise task — quadlet-generated
`.service` units already give us that via `systemctl`, and duplicating it in
a mise task would just be a less capable wrapper around the thing systemd
already provides.

### Quadlet-generated units cannot be `systemctl enable`d

`systemctl --user enable --now bb-storage.service` fails with:

```
Failed to enable unit: Unit /run/user/1000/systemd/generator/bb-storage.service is transient or generated
```

Quadlet units aren't real unit files on disk — they're generated into
`/run/user/<uid>/systemd/generator/` (or the system equivalent) by
`podman-system-generator` at every `daemon-reload`, and `systemctl enable`
only works on persisted unit files it can symlink. The `[Install]` section's
`WantedBy=` is instead honored **by the generator itself**, which creates
the `default.target.wants/bb-storage.service -> ../bb-storage.service`
symlink directly inside `/run` as part of generation — confirm with
`ls /run/user/<uid>/systemd/generator/default.target.wants/`. So the correct
lifecycle is just `systemctl --user start`/`stop`; there is no `enable`/
`disable` step, and `mise buildbarn:install` no longer attempts one.

### Rootless (`--user`), and it stayed that way

The units target **rootless, user-level** Quadlet
(`~/.config/containers/systemd/`, `WantedBy=default.target`,
`systemctl --user`) rather than system-level
(`/etc/containers/systemd/`, `WantedBy=multi-user.target`, `sudo systemctl`)
— deliberately, so this could be brought up and torn down on a normal dev
box with `mise buildbarn:install` / `buildbarn:uninstall` with no `sudo`
required while the design was being verified. The "system-level later" half
never happened and is not planned: the design *was* verified here (§ First-
deploy verification), and production then went to **bow**
(§ Deployed remote: bow), not to a system-level service on a krytis runner
box. `mise/tasks/buildbarn/install` still installs to `$HOME` only. So these
units are the local dev/test instance, full stop.

If that ever changes, `%h` in a Quadlet unit resolves to the *running user's*
home directory in both modes, so the unit files themselves would not need to
change — only the install destination, `WantedBy=` target, and the
`systemctl`/`journalctl` invocation (drop `--user`). Re-run the
`quadlet -dryrun` check (below) against both modes if so, since the generator
resolves `%h` differently for a system unit (root's home, not the invoking
user's) when the service has no explicit `User=`.

Rootless user services stop when the login session ends unless
`loginctl enable-linger <user>` has been run — not needed for interactive
local testing, but required before this is useful unattended even in
user-mode.

### mTLS: SAN-based push/pull split, not CN

Buildbarn's `AuthenticationPolicy.tlsClientCertificate` supports a
`validation_jmespath_expression`, but its docs explicitly recommend using it
for **authentication** decisions, not **authorization** — a failed match
returns `UNAUTHENTICATED`, not `PERMISSION_DENIED`, so gating write access
this way muddies the error semantics of a not-yet-registered pull cert vs. a
valid pull cert trying to push. Instead: one CA signs two client certs (SAN
`spiffe://krytis/ci-push` for CI, `spiffe://krytis/pull` for everyone else),
and the actual push/pull split is enforced per-operation via `putAuthorizer`/
`pushAuthorizer` (`jmespathExpression` matching the SAN) vs. `getAuthorizer`/
`fetchAuthorizer` (`allow: {}` for any cert signed by the CA). CN was
considered and rejected — SAN is what Buildbarn's own docs use for this kind
of identity check.

### Volume naming for Quadlet-referenced `.volume` units

A `.container` unit's `Volume=` line referencing a sibling `.volume` unit
must keep the **`.volume` suffix** — `Volume=buildbarn-storage-cas.volume:/data/storage-cas`.
Dropping the suffix (`Volume=buildbarn-storage-cas:/data/storage-cas`) looks
plausible but silently breaks unit-reference detection: `/usr/libexec/podman/quadlet
-dryrun` shows the generated `ExecStart=` falls back to treating the name as
a literal podman volume (`-v buildbarn-storage-cas:...`) instead of the
managed `systemd-<name>` volume the sibling `.volume` unit actually creates
(`-v systemd-buildbarn-storage-cas:...`) — two different volumes, one of
which is never created by the `-volume.service` unit. Always dry-run new
quadlet units with `QUADLET_UNIT_DIRS=<dir> /usr/libexec/podman/quadlet
-dryrun -no-kmsg-log` and grep the `ExecStart=` line for the `systemd-`
prefix on every volume reference before trusting the unit.

### Rootless bridge networking needs nft/iptables — use `Network=host` instead

A custom Quadlet `.network` unit (`podman network create`, netavark backend)
failed on this dev box with:

```
Error: netavark: code: 3, msg: modprobe: ERROR: could not insert 'ip_tables': Operation not permitted
iptables v1.8.13 (legacy): can't initialize iptables table `nat': Table does not exist
```

Rootless bridge networking needs NAT (iptables/nftables) support in the
user namespace, which isn't guaranteed to be available (missing `nft`
binary, restricted kernel module loading, etc.). Buildbarn's own two
services don't need a bridge network's DNS-by-container-name convenience
badly enough to justify that fragility for local/dev use: `bb-storage` and
`bb-asset` both use `Network=host` and reach each other over `localhost`
at their published ports instead of a `bb-storage:8981`-style container DNS
name. This does mean the two services can no longer share port `8981`
internally — each needs a distinct host-facing port baked directly into
its own `grpcServers.listenAddresses` (no publish-time remapping exists
under `Network=host`).

If the shared runner box turns out to support rootless bridge networking
fine, reintroducing a `.network` unit there is a reasonable follow-up —
just re-run the `modprobe ip_tables`/`nft` check first rather than assuming
it'll work because it works elsewhere.

### `Exec=` takes the config path positionally, not as `-config <path>`

`Exec=-config /config/storage.jsonnet` produces `Usage: bb_storage
bb_storage.jsonnet` and exits — both `bb_storage` and `bb_remote_asset`
take the jsonnet config path as a bare positional argument. `-config` looks
like a plausible flag by analogy with other Buildbarn-adjacent tooling but
isn't one here.

### TLS server cert: `serverKeyPair.files`, not `serverCertificate`/`serverPrivateKey`, and `refreshInterval` is mandatory

The `tls.proto` `ServerConfiguration` message **reserves** the old flat
`server_certificate`/`server_private_key` fields (present in some outdated
examples floating around) in favor of a `server_key_pair` oneof:
`inline: {certificate, privateKey}` (raw PEM strings — forces
`importstr`, see below) or `files: {certificatePath, privateKeyPath,
refreshInterval}`. Use `files` — it also means the daemon can hot-reload a
rotated cert without a restart. `refreshInterval` looks optional but isn't:
leaving it unset produces `Failed to parse refresh interval: proto: invalid
nil Duration`. Set it explicitly even for a cert that's never rotated
(e.g. `'3600s'`).

### jsonnet `importstr`/`import` require a string literal path

`importstr certDir + '/ca.crt'` (concatenating a local variable) fails with
`RUNTIME ERROR: Computed imports are not allowed`. The path has to be
written out in full at each call site — no path-prefix variable, no
helper function wrapping it.

### mTLS authorization requires an explicit metadata-extraction expression — it isn't automatic

Setting `tlsClientCertificate.clientCertificateAuthorities` is enough to
*authenticate* a connection (verify the client cert against the CA), but on
its own it does **not** populate `AuthenticationMetadata` for any later
Authorizer to read. `AuthorizerConfiguration`'s `jmespath_expression`
variant runs against `{authenticationMetadata, files, instanceName}` — if
`authenticationMetadata.public`/`.private` were never populated, an
expression like `contains(authenticationMetadata.public.uris, ...)`
simply evaluates against a null/missing field. The
`tlsClientCertificate` policy needs its own
`metadataExtractionJmespathExpression` (e.g. `` `{public: {uris: uris}}` ``
— same `{dnsNames, emailAddresses, uris}` SAN context as the validation
expression) to actually carry the cert's SAN into
`AuthenticationMetadata.public` where the per-operation Authorizer can see
it. Two separate jmespath expressions, two separate jobs: validation
decides *whether* the handshake authenticates; metadata-extraction decides
*what* gets handed to authorization.

### A raw TLS handshake succeeding without a client cert doesn't mean mTLS isn't enforced

`openssl s_client -connect host:port` (no `-cert`/`-key`) completing with
`Verify return code: 0 (ok)` only proves the *server's* cert validated —
it says nothing about whether the connection would be authorized to make an
actual gRPC call. Buildbarn's TLS client-cert policy operates at the gRPC
interceptor layer (per the client-cert config's own docs: a validation
failure returns gRPC `UNAUTHENTICATED`, not a TLS handshake abort) so the
TCP/TLS layer deliberately completes even for an unauthenticated peer.
Confirming the push/pull split actually holds requires a real gRPC call, not
a bare `openssl s_client` probe — which is what § First-deploy verification
below did with `bst source push`/`bst artifact push` against a hand-written
user-config override. `project.conf` was never the vehicle for it and now
deliberately declares no krytis-owned remote at all (§ `project.conf`
deliberately omits bow entries).

### Freshly created named volumes need `persistent_state` pre-created

Neither `bb_storage` nor `bb_remote_asset` create their own
`persistent_state` subdirectory inside a brand-new (empty) data volume —
first start fails with `Failed to open persistent state directory ...: no
such file or directory`. `mise buildbarn:install` seeds each of the four
named volumes with an empty `persistent_state/` dir via a throwaway
`busybox` container before starting the services; skip this step and a
fresh volume will not come up.

### Server cert SAN must include the actual connecting hostname

A client connecting to `https://<host>:<port>` fails with `Peer name <host>
is not in peer certificate` if the server cert's SAN list only has the
in-container aliases (`localhost`, `bb-storage`, `bb-asset`, `127.0.0.1`)
and not the hostname clients actually dial. `mise buildbarn:certs-init`
now adds `$(hostname)`/`$(hostname -f)` to the SAN automatically. If the
CA already exists (the common case — `certs-init` is idempotent and skips
everything once `ca.crt` is present), the server cert has to be **manually
reissued** with the corrected SAN using the existing `ca.key`/`server.key`
— reissuing the leaf server cert doesn't invalidate the CA or any already-
issued client cert, only the CA rotation would.

### `project.conf`'s `source-caches:`/`artifacts:` need separate `type: index` / `type: storage` entries

A single unsplit cache entry (the implicit `type: all`) assumes **one**
endpoint serves both the remote-asset index and the CAS storage. Buildbarn
splits these across two services/ports (`bb-asset` = index, `bb-storage` =
storage) — pointing a single `type: all`-implied entry at `bb-asset` alone
fails every push with `UNIMPLEMENTED: unknown service
build.bazel.remote.execution.v2.ContentAddressableStorage` (bb-asset simply
doesn't implement the CAS API). Fix: two entries per cache list, one
`type: index` at the `bb-asset` port, one `type: storage` at the
`bb-storage` port — matches the shape of Buildbarn's own docker-compose
reference example almost exactly.

### bb-remote-asset's HTTP fetcher can't serve `FetchDirectory` — use the `error` fetcher for a pure cache

BuildStream's source cache pushes/fetches multi-file sources as CAS
Directory trees, not single blobs. `fetcher: { http: {} }` (the shape used
in every Buildbarn reference example) can only serve blob fetches over
HTTP, and every push fails with `PERMISSION_DENIED: FetchDirectory: 7: HTTP
Fetching of directories is not supported!` — the asset service tries an
existence-check `FetchDirectory` internally as part of handling `Push`,
hits the unsupported path, and aborts the whole push. This is also simply
the wrong fetcher for krytis's use case: `bb-asset` is meant to be a *pure
cache* (krytis's own `bst` invocations do the real upstream fetch and push
the result here) — it should never reach out on its own. `fetcher.proto`
has a purpose-built `error` variant for exactly this ("can be wrapped by
CachingFetcher for a Push/Fetch service without any server side
downloads"): `fetcher: { 'error': { code: 5, message: '...' } }` (code `5`
= `NOT_FOUND`) makes a cache miss behave like an empty cache instead of
attempting a doomed live fetch. Note the quotes around `'error'` — it's a
jsonnet/Go-reserved-adjacent keyword and parses as a syntax error unquoted.

### First-deploy verification

All of the above was found and fixed by actually running
`mise buildbarn:certs-init` → `mise buildbarn:install` →
`mise buildbarn:status` end-to-end on a rootless dev box, not by reading
docs alone. Full round trip verified against #339's `project.conf` wiring:
with `~/.cache/buildstream` **completely wiped**, `bst source push
core/linux-cachyos.bst` succeeded against the local remote, and a
subsequent `bst source fetch core/linux-cachyos.bst` pulled the source
entirely from `melog:7981`/`melog:7982` — zero requests to the upstream
CachyOS CDN. This is the actual #233 resilience scenario, proven working
end-to-end, not just plausible from reading the design.

CI-side push wiring shipped — but never against *this* deployment, and not
with a cert. The `ci-push`-cert design above assumed Buildbarn would be
redeployed on the shared runner box; what actually happened is that krytis
pointed at bow instead, whose auth model is a JWT bearer token (see
§ Deployed remote: bow). `cache-warm.yml`'s "Configure BuildStream" step
generates the push-enabled `buildstream.conf` from `BUILDBARN_PUSH_TOKEN`,
falling back to `BUILDBARN_PULL_TOKEN` — see § `cache-warm.yml` wires bow
via push token. The Security Gate part of the deferral held either way: both
secrets were provisioned by a human through the repo settings UI, not wired
silently. Local verification of the mTLS design used a hand-written
`~/.config/buildstream.conf` user-config override (not committed) with
`type: index`/`type: storage` split entries mirroring `project.conf`,
pointed at the same `ci-push` cert `certs-init` already generates locally.

### Artifacts need the same `type: index`/`type: storage` split as sources

Unlike the initial assumption ("artifacts only need CAS + ActionCache,
both served by `bb-storage` alone"), BuildStream's artifact protocol also
resolves artifact refs via the Remote Asset Fetch service, same as
sources. A single unsplit entry against `bb-storage` alone fails
immediately with `Configured remote does not implement the Remote Asset
Fetch service. Please check remote configuration.` — `project.conf`'s
`artifacts:` needs the identical `type: index` (at `bb-asset`) /
`type: storage` (at `bb-storage`) pair as `source-caches:` (#339), not the
single-entry shape shown in BuildStream's own "Global caches" user-config
docs example (that example assumes one combined server, which isn't our
topology).

### Artifact cache verified live: real pushes into the krytis remote during a bootstrap build

With `~/.cache/buildstream` wiped (left over from #339's source-cache
wipe test) and `mise bst build core/linux-cachyos.bst` running, the log
shows real `Pushed artifact <key> -> https://melog:7981` /
`Pushed data from artifact <key> -> https://melog:7982` lines for elements
as they complete (e.g. `freedesktop-sdk.bst:bootstrap/build/python3.bst`,
`freedesktop-sdk.bst:bootstrap/base-sdk/binary-seed.bst`) — confirming the
write path (mTLS push auth, `type: index`/`type: storage` routing) works
under real build load, not just a synthetic single-element push/pull like
#339's test. A one-off `UNAUTHENTICATED: Client provided no X.509 client
certificate` warning appeared on the very first remote-init attempt and
self-resolved on retry — treat a single transient auth warning at startup
as noise if subsequent pushes succeed; only worry if it repeats per-element.

## Deployed remote: bow, JWT bearer token instead of mTLS

The design above (mTLS: CA + per-role client certs) was the **local
dev-test** design, verified against a Buildbarn instance on the dev
workstation. krytis's own `project.conf` now points at a real deployed
instance instead — `bst-cache.werewolf-stonecat.ts.net:7981`/`:7982`, on `bow`.
Since 2026-12-19 its config lives in `kitten-lily/home-network` (private),
`cluster/workloads/buildbarn/`. Before that it was in `materia`, whose
`specs/plans/issue-28-bst-cache-krytis.md` and
`specs/plans/issue-28-krytis-handoff.md` still hold the original server-side
design and handoff. "The materia side" below means that original deployment. **The auth model changed** during that
deployment — not a preference, a hard constraint discovered live:

### HS256 (mTLS's originally-planned JWT successor) doesn't work — Buildbarn requires an asymmetric algorithm

Buildbarn's JWT signature validator only accepts asymmetric public keys.
go-jose v3's `JSONWebKey.Valid()` has no `case []byte:` (returns `false`
for symmetric/`oct` keys — go-jose issue #314), and
`bb-storage`'s `NewSignatureValidatorFromJSONWebKeySet` type switch only
handles `*ecdsa.PublicKey` / `ed25519.PublicKey` / `*rsa.PublicKey` — no
symmetric case either. An HS256 JWKS (`kty: oct`) crashes `bb-storage`
with `Invalid JSON Web Key at index 0` on startup. This is a fundamental
incompatibility, not a config mistake — confirmed by an actual crash on
live deployment, not caught by local dry-run testing since the local mTLS
design never touched JWT at all.

The materia-side fix: switched to **EdDSA (Ed25519)** — one keypair, no
CA, no per-role client certs (closer in spirit to krytis's original mTLS
design than HS256 would have been, just with one keypair instead of a CA
+ 2 client certs). If krytis ever needs to mint or verify a token
client-side for debugging, it's Ed25519 signatures (`openssl pkeyutl
-sign/-verify -rawin`, not HMAC) — the JWT header is
`{"alg":"EdDSA","typ":"JWT"}`.

### `auth:` config shape — `access-token`, not `client-cert`/`client-key`

BuildStream's project-config `auth:` block still only needs
`server-cert` (unchanged — Buildbarn still terminates its own TLS,
server-only, for confidentiality through the tunnel; there's no client
cert anymore, but the connection is still TLS and still needs a
trusted server cert). What changes is the **user-config** side
(CI/local `buildstream.conf`, never committed to this repo):

```yaml
# OLD (local mTLS dev-test design, PRs #341–#343's original local testing) — remove:
auth:
  server-cert: /path/to/ca.crt
  client-cert: /path/to/ci-push.crt
  client-key:  /path/to/ci-push.key

# NEW (JWT/EdDSA against the deployed bow instance):
auth:
  server-cert: /path/to/bow-server.crt   # quadlet/buildbarn/certs/bow-server.crt in this repo
  access-token: /path/to/token            # file containing the minted push or pull JWT string
```

BuildStream's own docs describe `access-token` as "path to a token for
optional HTTP bearer authentication" — sent as `Authorization: Bearer
<token>`, exactly what Buildbarn's `jwt` `AuthenticationPolicy` expects.
Tokens are minted on the materia side (`mise buildbarn:mint-token
--role push|pull`, run from the materia repo with vault access) — not
something krytis mints or stores; the `push` token goes into krytis's
GitHub Actions secrets (e.g. `BUILDBARN_PUSH_TOKEN`), written to a file
at CI workflow start, path passed as `access-token`.

### Two other live-deploy-only gotchas (materia side, documented here for anyone debugging a connection failure from the krytis side)

- The JWT policy's claim-validation field is `claims_validation_jmespath_expression`
  (`claimsValidationJmespathExpression` in jsonnet) — **not**
  `validationJmespathExpression` like the x509/mTLS policy used above.
  Different Buildbarn config messages, same concept, different field
  name (a `claims_` prefix the x509 one doesn't have). A live crash
  (`unknown field validationJmespathExpression`) caught this on the
  materia side — irrelevant to krytis's own config, but explains why the
  two policies in this doc don't look symmetric if you go compare them.
- `cacheReplacementPolicy` (e.g. `LEAST_RECENTLY_USED`) is a **required**
  field on the JWT policy's token-validation cache, not optional — the
  proto3 zero value is `UNKNOWN`, which `bb-storage` rejects outright.

None of the above requires a krytis-side code change beyond the
`auth:` shape swap — they're Buildbarn/materia-side config details,
included here because a connection failure investigated from krytis's
side (`UNAUTHENTICATED`, `PERMISSION_DENIED`) could plausibly be
misdiagnosed as a krytis-side problem without this context.

### bow's CAS size and layout live in home-network, and its index can outlive its data

**home-network's config is the source of truth for bow** (since 2026-12-19):
`cluster/workloads/buildbarn/config/storage.jsonnet`. materia's copy is the old host's.
krytis's `quadlet/buildbarn/` is the local dev/test instance, and its sizes say
nothing about bow. #1094's first draft read the dev file and called bow's CAS 64 GiB;
it was 150 GiB.

As of 2026-12-23 the CAS **blocks file** is 200 GiB, in 8 old / 16 current / 3 new /
3 spare blocks of 6.67 GiB each, which is also the largest blob it can hold. The
key-location map is 544 MiB. The move started with an empty cache.

On the old host it was 600 GiB in Buildbarn's recommended 8/24/3/3 (materia#137). Before
that, BUG-006 had cut the layout to 2/5/2/1 at 150 GiB. Buildbarn's
`blobstore.proto` warns that too few "old" blocks make the store FIFO instead of
LRU-like: data is only refreshed into new blocks when it is read from an old one.
krytis's toolchain is pushed once and never read back from bow, because cache-warm
keeps it in its own casd. On 2026-10-03, llvm `ba3c0fc3` and rust `55eef370` were
gone from storage while bb-asset's index still listed them, and cache-warm run
37108048862 rebuilt both (4h12m, 1h04m).

**Index and storage can disagree, and BuildStream only asks the index.**
`bst artifact show` reports `available` from the index remote
(`_artifactcache.py` `check_remotes_for_element`); only an actual pull touches
storage. That is why `mise run toolchain-cache-check` doesn't use it.
`scripts/bow-artifact-check.py` checks the index and then storage itself (#1094). Two
bb-storage specifics it has to work around: `GetTree` answers `UNIMPLEMENTED`
("does not support downloading directory trees"), so it walks Directory protos with
`BatchReadBlobs`; and the artifact name's project part is each project's
`project.conf` `name:`, not the junction's name (gnome-build-meta's elements are
`gnome/…`). For a nested junction it is the *innermost* project's: an element named
`gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/toolbox.bst` is
`freedesktop-sdk-extra/components-toolbox/<key>`, so the script keys `PROJECTS` on the last
junction in the name. A resize that wipes only the CAS creates an index-without-storage state for
everything at once. materia's plan for #137 wipes the CAS, AC, FSAC and bb-asset's
index together for that reason.

**Is the key-location map big enough?** Read bb-storage's Prometheus endpoint on
`:9981` (it is not tunneled). This is the old host's command; since 2026-12-19 bb-storage
runs in a cluster pod, so query that pod's port 9981 with the same filter:

```shell
sudo podman run --rm --network newt-net docker.io/curlimages/curl -s http://bb-storage:9981/metrics \
  | grep -E '^buildbarn_blobstore_hashing_key_location_map_(put_too_many_iterations_total|get_too_many_attempts_total|put_iterations_count)'
```

Every `…_too_many_…_total` series and every `put_iterations_count{outcome="TooManyAttempts"}`
series must be 0; nonzero means entries are being displaced early. The counters reset
on restart, so read them after a full cache-warm. **The metric name depends on the
bb-storage version.** bow's pinned image exports `buildbarn_blobstore_hashing_key_location_map_*`.
Upstream renamed it to `buildbarn_lossymap_hash_map_*` on 2026-09-29 (bb-storage
`677f49d418`), and Buildbarn's current docs use the new name, so a grep for that finds
nothing on bow and looks like a pass. Measured on the old host on 2026-10-05 after the 916-artifact repopulate:
CAS `Inserted` 532,658, `TooManyAttempts` 0, all `too_many` totals 0. [INFERENCE] At
about 60–70 bytes per record, the 1600 MiB map is about 2% full.

### Local push/pull verification against the deployed bow remote (#340)

Done with a hand-written user-config override (not committed, same pattern
as the earlier local mTLS verification) pointed at `bst-cache.ririi.dev`
with `push`/`pull` JWTs pulled from Proton Pass (Krytis vault, "Buildbarn"
item). `bst source push`/`fetch` round-tripped cleanly against
`core/gum.bst` (small `kind: tar` GitHub-release source — reliable to
re-fetch on demand, unlike `core/linux-cachyos.bst`, whose upstream tarball
was returning a 404 at time of testing: the exact #233 resilience scenario
this cache exists to solve, but unhelpful as a push-test fixture since a
cold-cache push needs a successful upstream fetch first).

Two gotchas surfaced that aren't covered above:

- **Combining `artifacts:` and `source-caches:` overrides in one user-config
  file crashes `bst source push`** with `AssertionError: Trying to add task
  group 'Fetch' to {'Fetch': ...}` — BuildStream's scheduler double-registers
  the Fetch queue when both cache types are configured together for a
  source-only operation. Not a Buildbarn-side issue — a BuildStream 2.7.0
  scheduler bug. Workaround: use separate single-purpose config files (one
  with only `source-caches:` for source push/fetch, one with only
  `artifacts:` for artifact push/pull) rather than one combined file, even
  though the deployed-remote urls/auth are otherwise identical between them.
- **`mise run bst --container -- --config <path> <subcommand> ...` fails**
  with `Error: No such command '--config'` — the task's `FLAGS` (always
  prepended) vs. the trailing `"$@"` ordering means a `--config` placed in
  the trailing args after `--container --` doesn't parse as a top-level bst
  option the way it looks like it should. Pass it via `BST_FLAGS="--config
  <path>"` instead (already prepended ahead of the subcommand by the task):
  `BST_FLAGS="--config /src/.buildbarn-test/push.conf" mise run bst
  --container -- source push core/gum.bst`.

**Artifact push/pull is now verified end-to-end** against bow, and
#348 (freedesktop-sdk artifact cache appeared empty) has a confirmed root
cause — see below.

### Why every freedesktop-sdk artifact pull missed (#348) — not a broken cache, an `x86_64_v3` cache-key divergence

Initial diagnosis (#348) assumed `cache.freedesktop-sdk.io:11001` had lost
its artifact index since it served every bootstrap **source** but zero
bootstrap **artifacts**. Retested against `gbm.gnome.org:11003` directly
(`bst build core/gum.bst` with only that remote configured): same result
— every single FDSDK bootstrap/component artifact pull was skipped
("does not have artifact cached"), across the *entire* dependency chain, not
just bootstrap. That ruled out "one broken mirror" and pointed at something
structural common to every krytis build.

krytis's `project.conf` sets the freedesktop-sdk `x86_64_v3` option to
`true` project-wide (`elements/freedesktop-sdk.bst`, `project.conf`) —
AVX2 (`-march=x86-64-v3`) codegen for the whole SDK. Public FDSDK caches
almost certainly serve the upstream default (baseline `x86_64`, no AVX2).
BuildStream's cache key for a compiled element incorporates every variable
that affects its build output, so `x86_64_v3=true` changes the cache key of
**every single compiled element in the graph**, all the way down to
`bootstrap/gcc.bst` itself — while leaving *sources* (tarballs/git
checkouts, which don't depend on compiler flags) completely unaffected.
That's exactly the pattern observed: 100% source hits, 0% artifact hits,
regardless of which public remote was tried.

Confirmed empirically: `bst build -o x86_64_v3 false core/gum.bst` against
`gbm.gnome.org:11003` alone pulled all 16 required FDSDK bootstrap/component
artifacts cleanly (0 built) and finished in 67s total — versus the >500s,
still-incomplete from-scratch build under `x86_64_v3=true` attempted
earlier. **Conclusion: krytis can never get artifact-cache hits from any
public FDSDK cache for compiled elements as long as `x86_64_v3` stays
enabled** — every cold build rebuilds the whole SDK from scratch, and bow's
Buildbarn cache (populated by krytis's own `x86_64_v3` builds via
`cache-warm.yml`) is the *only* cache that will ever have matching keys.
This isn't a bug to fix; it's the reason the Buildbarn cache work (#234)
exists in the first place.

**Correction (2026-10-07, #1126): not every compiled element diverges.** The first cold-build
smoke run (37661631325) had no bow configured, and still pulled 33 artifacts from
`cache.freedesktop-sdk.io` with `x86_64_v3=true` before it was cancelled, 32 of them
toolchain. They were the bootstrap's host-side stages: `bootstrap/base-sdk/*` (m4, autoconf,
perl, bison, …), the `bootstrap/build/*` stage1 tools, `gnu-config`, `linux-headers` and
`bootstrap/go.bst`. Their keys do not depend on the option, so freedesktop-sdk's own cache
holds them. The target-side toolchain (`bootstrap/gcc`, `llvm`, `rust`) and everything above
it still diverge. The #348 test missed this because it requested `core/gum.bst`, whose
needed artifacts were all target-side. Consequences:

- A build with no bow is **not** cold. It still pulls those artifacts through
  freedesktop-sdk's `project.conf`. To measure a truly cold build, set
  `override-project-caches: true` under both `artifacts:` and `source-caches:` in the user
  config. That drops every project's recommended remotes, junctions included
  (`_resolve_specs_for_project` in `buildstream/_context.py`). `bench-cold-build.yml` does
  this. With it, `bst artifact pull freedesktop-sdk.bst:bootstrap/gnu-config.bst` fails with
  "No artifact caches available for pulling artifacts"; without it, the same pull succeeds.
- The rest of this section's conclusion still holds for everything that costs real build
  time. bow is the only cache with krytis's keys for gcc, llvm, rust and up.

**"with only that remote configured" means a user-config override, and that
distinction matters.** Both tests here pointed at `gbm.gnome.org:11003` through
a hand-written `--config` file, whose top-level `artifacts:`/`source-caches:`
list BuildStream applies to *every* loaded project — which is why a gnome
remote answered for `freedesktop-sdk.bst:` elements. It is not evidence that a
`project.conf` entry reaches junctioned elements; that list is project-scoped
and never inherited downward (`docs/skills/bst.md` § Remote cache declarations
in `project.conf` are project-scoped). krytis's own top-level gbm entries were
removed in #942 for exactly that reason.

### `max-jobs` does NOT affect cache keys — a prior fix's stated reason was wrong (corrected 2026-07-29)

A second cache-key divergence was investigated when testing `cache-warm.yml`
on a Blacksmith-hosted runner (`blacksmith-8vcpu-ubuntu-2404`) after it had
already been populating bow from the self-hosted runner (`VM_CPUS=4`): the
Blacksmith run initially showed **zero** cache hits against bow for the
entire build, even though it built the exact same commit the self-hosted
runner had just successfully pushed to bow from.

**Caveat on "zero cache hits" as a diagnostic signal:** the *initial*
pipeline table (`waiting`/`fetch needed`/`cached` counts printed right after
"Query cache") only reflects the **local** BuildStream cache, which is
always empty on a fresh CI runner regardless of runner identity — it does
**not** indicate remote (bow) hit/miss. The real signal is the per-element
`pull:<element>` log lines that appear as the build actually processes each
element (`INFO Pulled artifact X <- https://...` vs `INFO ... does not have
artifact X cached`). Don't conflate the two when diagnosing a similar report.

**The original diagnosis (`max-jobs` bakes into a cache-key-affecting
`LTOJOBS`/`JOBS` environment variable) is FALSE — verified and retracted.**
Confirmed directly against the pinned `freedesktop-sdk-25.08.14-0-...` ref's
own `meson-conf.yml`, and against the upstream `buildstream_plugins`
package's `autotools.yaml`/`meson.yaml` (the actual source of the `autotools`
and `meson` element kinds), that the parallelism variable is *deliberately*
excluded from the cache key in every case:

```yaml
# buildstream_plugins/elements/autotools.yaml
environment:
  MAKEFLAGS: -j%{max-jobs}
environment-nocache:
- MAKEFLAGS
- V

# buildstream_plugins/elements/meson.yaml
environment:
  JOBS: "%{max-jobs}"
environment-nocache:
- JOBS

# freedesktop-sdk's own include/_private/meson-conf.yml
environment:
  LTOJOBS: "%{max-jobs}"
environment-nocache:
  (>):
  - LTOJOBS
```

Every one of these variables is declared under `environment:` **and then
explicitly re-listed under `environment-nocache:`** — the opposite of what
the original write-up claimed. Upstream's own comment on the autotools/meson
files states the intent directly: "And dont consider MAKEFLAGS/JOBS as
something which may affect build output." `-j4` vs `-j8` produces
byte-identical build *output*, just different build *time*; excluding it
from the cache key is correct BuildStream plugin design, not an oversight.

**Verified empirically**, not just by reading YAML: `bst show --format
'%{full-key}'` against `freedesktop-sdk.bst:components/m4.bst`,
`freedesktop-sdk.bst:bootstrap/build/gcc-stage1.bst` (autotools), and
`freedesktop-sdk.bst:components/systemd-ukify.bst` (meson) all produced
**byte-identical keys** at `build.max-jobs` values of 1, 4, 8, and 32. This
also directly answers #337 (FDSDK artifact cache misses): `max-jobs` is not
and cannot be the explanation there either — #337's own confirmed root cause
(krytis reads the public, apparently-unpopulated `cache.freedesktop-sdk.io:11001`,
while FDSDK's own CI writes to the authenticated `:11004`) stands unchanged.

**What this means for the Blacksmith-vs-self-hosted investigation:** the
stated mechanism was wrong, so whatever actually caused the original
"zero cache hits" report is back to unexplained. Two candidates, neither
confirmed:

1. The report was itself a misread of the local-vs-remote-cache caveat
   documented above — plausible, since that exact confusion is what this
   section now leads with as a warning.
2. `build.max-jobs: 4` was pinned as part of a `buildstream.conf` rewrite
   that also changed something else (scheduler settings, `cache.quota`,
   generation order) which was the real fix, misattributed to the `max-jobs`
   line specifically because it was the one deliberately added.

The pin itself is gone. `cache-warm.yml` no longer writes a fixed
`build: { max-jobs: 4 }` — it derives `builders` and `max-jobs` from the
cores and RAM of whichever runner it lands on (§ Build concurrency is
`builders` x `max-jobs`), which is only safe *because* of this finding: if
`max-jobs` fed the cache key, per-runner sizing would cache-bust every
build. Do not cite "matches bow's cache key shape" as a reason to pin it,
and do not treat changing it as cache-busting.

**Caveat: this holds only for `max-jobs` that reaches the build through a nocache
environment variable.** (Added 2026-10-14 from dakota `1a1a7f4`/`b0c2874`.) Everything
above is about the plugins' `MAKEFLAGS`/`JOBS`/`LTOJOBS`, which are declared under
`environment:` and re-listed under `environment-nocache:`. An element that writes
`%{max-jobs}` straight into a command (`./b2 -j%{max-jobs}`, `ninja -j%{max-jobs}`) gets the
value expanded into the command text, and the command text **is** cache-keyed.

dakota hit this with `boost.bst`. It builds at `max-jobs: 8` and exports at `max-jobs: 1`, so
boost and every reverse dependency, up to the final OCI element, got a different key in
each stage. Every publish failed with `No artifacts to stage`.

Krytis is exposed the same way: `cache-warm.yml` sizes `max-jobs` per runner, while
`publish.yml` inherits `mise/tasks/bst`'s `max-jobs: 4` (§ Workflow Runner Choices,
below). One inlined `%{max-jobs}` would make publish miss every artifact cache-warm pushed
for that element and everything above it. As of 2026-10-14 no element does
(`grep -rn 'max-jobs' elements` finds only `overrides/libdecor.bst`'s nocache `LTOJOBS`).
The safe pattern is in `docs/skills/bst.md` § Job Parallelism in `kind: manual`.

**The "829/837 elements now match" and `expat.bst` findings below remain
useful data points** (a real cache-key diff was run, real numbers came out
of it) but their causal link to the `max-jobs` pin specifically should be
treated as unconfirmed, not "verified effective," per the above.

**Verified** by a full element-by-element cache-key diff between
a self-hosted run and a post-fix Blacksmith run (same commit, `runs-on:`
the only difference): **829 of 837 elements (99%) computed byte-identical
keys.** The 8 that differed are *expected, not a bug*:

```
core/os-release.bst, oci/os-release.bst, core/initramfs.bst,
oci/krytis/stack.bst, oci/krytis/manifest.bst, oci/krytis/runtime.bst,
oci/krytis/filesystem.bst, oci/krytis/image.bst
```

All 8 sit downstream of `mise run generate-image-version`'s stamp in
`include/image-version.yml`. `core/os-release.bst` and `oci/os-release.bst`
bake it in, and the other six depend on them. Those two runs were at
different stamps. **Since 2026-11-04 the stamp is the last commit that changed
the image, not HEAD.** It is the newest first-parent commit that touches
`elements/`, `files/`, `patches/`, `project.conf`, `include/`, a `Containerfile`
or the BuildStream install (`pyproject.toml`/`uv.lock`), and it records that
commit's date and SHA (`KRYTIS_COMMIT`). Two builds at the same image inputs now get the
same keys for these 8 too. That includes a docs- or CI-only commit on top of `main`
and a cache-warm run followed by a publish run. The old wording here ("a build
timestamp", "can never cache-match across separate runs") was wrong even before:
the stamp was HEAD's commit date, never wall-clock time.

Since 2026-11-04 the publish is skipped when there is nothing new to publish.
After the main-tip gate, `publish.yml`'s `check` job runs `mise run publish-check`, which
reports `publish=false` only when `:<version>` is pushed **and** `:latest`
resolves to the same digest (with the sealed half, the same holds for
`:<version>-sealed` and `:sealed`). It doesn't stop at "the tag exists": a
run that pushed the version tag and then failed to sign or promote leaves
`:latest` on the old digest, and skipping then would strand it until the next
image change. A positive skip decision suppresses both warming and publishing.
A failed lookup or `force_publish` still allows warming.

Dispatch publish once from main (#2061). Except in repro mode, an eligible
run calls `cache-warm.yml` on the VPS at the event SHA with only contents
read access and the two Buildbarn tokens. The called workflow uses a separate
concurrency group because a standalone push can replace a pending warm even
with `cancel-in-progress: false`. Standalone pushes keep their workflow identity.
The VPS checks main again before checkout so a long queue cannot start a
stale build. Publish calls require a push token even though standalone runs
can build without one. A successful warm is mandatory. The hosted gate checks main again before
Blacksmith starts. Blacksmith repeats that check before checkout in case
someone retries only the publish job. If main moved, dispatch a fresh run.
Both cache checks still run because bow can evict artifacts after warming.

Two consequences:
- A skipped run concludes **success**, which fires `verify-sealed.yml`
  (`workflow_run` on success). Its `published` job reads the run's jobs
  through the API and skips the enrollment test when the `publish` job
  concluded `skipped`. It skips only on that positive answer: an API error
  or a renamed `publish` job leaves the test running. Seen working on
  2026-11-04: publish run 41804057030 (`publish: skipped`) gave
  `skipped=true`; real publish run 41709771737 (`publish: success`) gave
  nothing, so the test runs.
- After a manual rollback (`mise run promote --image-digest <older>`),
  `:latest` no longer matches `:<version>`, so the next scheduled publish
  re-promotes the current version, as every scheduled publish did before.

The check job calls the task raw (no mise setup: it needs only git, curl and
jq), so it passes `--sealed` as `usage_sealed` in the step's `env`. A raw call
gets no flag parsing, and a task reads its flags from those variables.

**A shallow clone breaks the match.** In a depth-1 clone the only commit looks
like it added every path, so the task stamps HEAD and prints a warning. The
keys then differ from a full-history build at the same tree.
`cache-warm.yml`, `publish.yml` and `bench-cold-build.yml` check out with
`fetch-depth: 0` and `filter: blob:none` for that reason. A path-limited `git log`
reads trees, not blobs, and the full history is about 33 MiB packed. A workflow that only reads the graph
(`vuln-scan`, `vuln-diff`, `build-changed`, the track jobs) can stay shallow:
nothing it does depends on the stamp's value.

**A third, unrelated failure mode looks identical in the log but isn't a
key mismatch at all:** a `does not have artifact <hash> cached` message
doesn't by itself prove a key divergence — confirm the hash actually differs
from a known-good run before assuming the environment is at fault. Case in
point: `freedesktop-sdk.bst:components/expat.bst` (`b07b1a0a...`) reported
as a bow miss on Blacksmith even after the `max-jobs` pin, but its key was
confirmed byte-identical to the self-hosted run's key for the same element.
The actual cause: the self-hosted run's log showed `expat.bst` as `cached`
**before any build/pull activity even ran**, meaning it came from
self-hosted's persistent local disk cache (volume-mounted across runs, see
above), not from bow — so BuildStream never triggered a build+push cycle for
it on self-hosted, and bow's remote CAS genuinely never received that
artifact. This is an incremental cache-population gap (bow hasn't been
fully warmed yet), not a correctness bug; it resolves as future `cache-warm`
runs actually build and push whatever's still missing.


### Full artifact push/pull round-trip verified against bow

Using the `-o x86_64_v3 false` override purely as a way to get a *fast*
artifact build for the test (not a project-wide change — real krytis builds
still use `x86_64_v3=true`): built `core/gum.bst` in 67s pulling FDSDK
deps from `gbm.gnome.org`, then `bst artifact push core/gum.bst` against
bow (push token) succeeded, then wiped `~/.cache/buildstream` completely
and `bst artifact pull core/gum.bst` against bow (pull token) pulled it
back in ~7s — confirming both `type: index` (bb-asset) and `type: storage`
(bb-storage) round-trip correctly for artifacts, matching the source-cache
verification above.

One more command-composition gotcha found doing this: `BST_FLAGS` (additive,
appended after the task's `DEFAULT_FLAGS`) isn't reliable for overriding an
already-set flag like `-o x86_64_v3 true` — use `BST_FLAGS_OVERRIDE` instead
to fully replace the default flag set when a test needs to override
something the task sets by default:
```bash
BST_FLAGS_OVERRIDE="-o x86_64_v3 false --no-interactive --config /src/.buildbarn-test/pull-artifact-only.conf" \
  mise run bst --container -- artifact pull core/gum.bst
```

### `project.conf` deliberately omits bow entries — bearer auth means a token-less entry can never work

`bst-cache.werewolf-stonecat.ts.net` (bow) requires a JWT bearer token for **every** RPC,
read or write — not just push. Buildbarn's `jwt` `AuthenticationPolicy`
gates the connection itself; there's no anonymous-read carve-out. Since no
token is ever committed to this repo, a `project.conf` entry for bow with
only `server-cert` (no `access-token`) can *never* authenticate — it isn't
a fallback that degrades gracefully, it's permanently dead. The original
#339/#340 wiring declared bow in `project.conf` anyway (reasoning: "a
read-only default, override with a token for write access"), which seemed
right by analogy to `gbm.gnome.org`/`cache.projectbluefin.io` (genuinely
anonymous-read remotes) but doesn't hold for bow — the result was two
permanent `UNAUTHENTICATED` warnings per cache type, on every single build,
forever, confirmed live in a `cache-warm` run even with a valid push token
configured (BuildStream doesn't dedupe user-config and project.conf entries
for the same URL — both get tried, and the token-less one always fails).

**Fix:** removed the `bst-cache.ririi.dev` entries from both `artifacts:`
and `source-caches:` in `project.conf` entirely. bow is now reached *only*
via a user-config override that supplies `access-token` — `cache-warm.yml`
is the only current consumer (see below). Anyone who wants local bow access
adds their own `~/.config/buildstream.conf` override with a minted token,
same as the local push/pull verification did.

### `cache-warm.yml` wires bow via push token, falling back to a pull-only token

`cache-warm.yml`'s original scope (#340) included wiring the warm-cache
build to *push* krytis-built sources/artifacts into bow as it builds, not
just pull from it. The mechanism: BuildStream pushes each artifact to any
push-enabled remote as soon as that element finishes building, so a normal
`cache-warm` run incrementally populates bow over the course of the build
— no separate "push everything at the end" step needed.

Since `project.conf` no longer declares bow at all (see above), the
"Configure BuildStream" step is the *only* place bow gets wired, and it now
prefers `BUILDBARN_PUSH_TOKEN` over `BUILDBARN_PULL_TOKEN`:

- **Push token present:** used for both `artifacts:` and `source-caches:`,
  `push: true` on both `type: index`/`type: storage` entries. A
  push-capable connection also serves reads (verified live — the same run
  that pushed also queried the cache successfully), so this alone covers
  both directions.
- **Push token absent, pull token present:** falls back to the same entries
  with `push: false`, so `cache-warm` still benefits from whatever's
  already in bow (faster builds) even when push isn't configured — e.g. the
  push secret isn't provisioned yet, or got rotated out. Push and pull are
  minted as **separate JWT roles** (materia's `mise buildbarn:mint-token
  --role push|pull`) — a push-role token isn't guaranteed to authorize
  reads by design, even though it happened to work in the live test above,
  so don't assume one token covers both; wire the role you actually need.
- **Neither present:** no bow entries in user config at all — `cache-warm`
  runs cleanly with no warnings (`project.conf` doesn't declare bow either),
  but since #942/#954 removed krytis's own `project.conf` cache entries there
  is then *no* remote cache for krytis elements at all, and the junctions'
  caches (fdsdk's, gbm's) serve only their own elements. Such a run rebuilds
  everything krytis owns from scratch.

The token file is written to `$RUNNER_TEMP` with `printf '%s'` (not `echo`,
to avoid a trailing newline in the token). Both secrets have to be added by
a human through the GitHub repo settings UI — provisioning a production
secret is a Security Gate item per AGENTS.md, not something to wire or set
autonomously.

### Measuring bow throughput per client (#1128)

BuildStream's logs do not separate transfer time from everything else, so measure bow's
storage endpoint directly with ByteStream from each client. Write fresh `os.urandom`
blobs to `uploads/<uuid>/blobs/<sha256>/<size>`; random bytes guarantee bow does not
already hold them, because a push of known content is skipped and measures nothing. Then
read the same blobs back from `blobs/<sha256>/<size>`. Use the project venv's Python
(`buildstream._protos.google.bytestream`), the push token, port 7982 and
`quadlet/buildbarn/certs/bow-server.crt`, as `scripts/bow-artifact-check.py` does. A
remote box needs no checkout of its own: pipe the token and the script over one SSH
session (`{ fnox get BUILDBARN_PUSH_TOKEN; echo; cat probe.py; } | ssh … 'read -r
BOW_TOKEN; export BOW_TOKEN; <runner checkout>/.venv/bin/python3 - <cert>'`), which keeps
the token out of argv. Keep the blobs small (the 2026-10-09 run wrote 264 MiB per
client). They land in bow's size-bounded CAS and can evict real artifacts
(§ bow's CAS size and layout live in home-network, and its index can outlive its data).

Measured on the old host on 2026-10-09, single stream of 128 MiB and 4 parallel streams of 32 MiB, in Mbit/s:

| Client | Write | Read |
|---|---|---|
| workstation | 199–202 | 291–315 |
| one.com L (`krytis-vps`) | 158–176 | 458–465 |
| Contabo (old `krytis-vps`) | 160–249 | **51–55** |

Writes land between about 160 and 250 Mbit/s from all three clients, which points at bow's
side (its downlink or bb-storage's write path) as the write limit. Reads differ by 9x
between clients, so the read limit is the client's path. Contabo's ~53 Mbit/s reads made
every pull on the old runner slow. Four parallel streams were no faster than one on any
client, so neither direction is limited per connection. Caveat: the read-back blobs had just
been written, so bow probably served them from page cache, and this does not measure
bb-storage's SSD.

## Workflow Runner Choices

| Workflow | Runner | Rationale |
|---|---|---|
| `cache-warm.yml` | `[self-hosted, linux, x64, krytis-vps]`, no override | Blacksmith was the default from #351 until #794 inverted it. A `schedule`-triggered job can never satisfy a `workflow_dispatch`-only opt-in, so the cron run, the one that actually recurs, was stuck paying Blacksmith overage no matter how much dispatched work got routed elsewhere by hand. The `force_blacksmith` fallback that #794 left was removed on 2026-10-09 (#1127): a cold full build is 12h19m on the VPS (#1126), over a hosted runner's 6h. See § Always-on VPS Runner |
| `publish.yml` | `blacksmith-4vcpu-ubuntu-2604`, no override (`8vcpu` until 2026-10-07, see § Sizing the `publish.yml` runner; Ubuntu 24.04 until 2026-12, see § Where sealed images are actually built) | Blacksmith-default, and deliberately *not* inverted alongside `cache-warm.yml` even though #824 gave this job a `schedule:` (`30 3 * * 1-5`) — the unattended run is exactly the one that must stay on an ephemeral host, because a sealed publish puts the six UEFI private keys in the workspace. Routing it to `krytis-vps` was investigated and declined (§ Host-native, not a container; `docs/plans/done/2026-09-25-publish-on-krytis-vps-verification.md`). A `force_self_hosted` escape hatch to `[self-hosted, linux, x64]` existed until #1688 dropped it: it made every self-hosted runner with GitHub's default labels eligible to hold the UEFI keys. The sealed steps needed their own treatment for the cron run: `inputs.publish_sealed` is null on `schedule` too, so the job resolves `env.PUBLISH_SEALED` once from `github.event_name == 'schedule' \|\| inputs.publish_sealed`, or the nightly run would publish `:latest` and never refresh `:sealed`. **Sealed builds belong on Blacksmith** |
| `build-iso.yml` | `[self-hosted, linux, x64, krytis-vps]`, no override | The VPS is the only runner provisioned with the host tools the job needs (`squashfs-tools`, `mtools`, `dosfstools`, `rclone`); provisioning an ephemeral runner for those on every dispatch repeats work the always-on box has already done. See § `build-iso.yml` |
| `build-changed.yml` | `[self-hosted, linux, x64, krytis-vps]`, no override | Same-repo PRs only. The VPS's local CAS already holds the closure cache-warm built, so the whole job for a rebuilt `core/sudo-rs.bst` takes about 2 minutes; a hosted runner would pull the closure from bow first. See § PR build gate: `build-changed.yml` (#743) |
| `bench-cold-build.yml` | `workflow_dispatch` input `runner`: `[self-hosted, linux, x64, krytis-vps]`, or a bench box's own single label, added to the input's options while that box exists (#1126's `bench-onecom-l` became `krytis-vps` and was removed from the options, #1145) | Benchmarks the runner itself, so the input is the subject, not an override. A bench box carries no default labels, so nothing aimed at `[self-hosted, linux, x64]` reaches it. See § Cold-build benchmark: `bench-cold-build.yml` (#1126) |
| `track-bst-sources.yml` | `ubuntu-26.04` | Lightweight; must run when local machine is off |
| `checks.yml`, `vuln-scan.yml`, `vuln-diff.yml`, `verify-sealed.yml`, `grype-db-cache.yml` | `ubuntu-26.04` | Static gates, SBOM/Grype scans, the daily Grype database cache refresh and the QEMU enrollment gate. None of them runs a BST build, so a hosted runner is enough and nothing needs the VPS's provisioned toolchain. Moving `vuln-diff.yml` to `krytis-vps` was considered on 2026-10-09 and declined. It would queue behind `build-changed`/cache-warm on the one runner slot, and it runs fork-PR code (after approval) as root on a persistent box. Its ~73s first-Grype-call cost was the database import, which the Actions cache now removes on hosted runners (#1156) |

`cache-warm.yml` derives `builders`/`max-jobs` from the runner it lands on (§ Build concurrency is `builders` x `max-jobs`), which does not affect cache-key matching because `max-jobs` is excluded from cache keys (see above) — as long as no element inlines `%{max-jobs}` into a command, which *would* key it (§ `max-jobs` does NOT affect cache keys, caveat). `publish.yml` does not: it inherits `mise/tasks/bst`'s `max-jobs: 4` and BuildStream's default `builders: 4` on every runner size.

**`runs-on: [self-hosted, linux, x64]` reaches every runner that carries GitHub's default
labels.** `config.sh` adds exactly those three labels to every runner unless it is given
`--no-default-labels`, so a job aimed at them can land on krytis-vps, the local container
runner, or any box registered later for a trial. `publish.yml`'s `force_self_hosted` input
targeted those labels, which made every one of those runners eligible for a sealed publish and
its six UEFI private keys. That is why #1688 removed it. Give a runner that must never see a
particular job `--no-default-labels` and its own label only, and keep any key-holding job on
an ephemeral hosted runner.

**Fork PRs can name any self-hosted label, so the fork-PR approval policy is
`all_external_contributors`.** A `pull_request` run uses the workflow file from the PR, so a
fork PR can add a job with `runs-on: [krytis-vps]` (or any other runner's label), whatever is
disabled on `main`. GitHub's public-repo default, `first_time_contributors`, lets anyone with one
previously approved contribution run without approval. The policy was changed to
`all_external_contributors` on 2026-10-07, so every outside PR now waits for a maintainer.
**Do not loosen it back:** it is the only check between a fork PR and root on a self-hosted
runner. It does not slow Renovate or the tracking bot, which push same-repo branches. Check it
with `gh api repos/starlit-os/krytis/actions/permissions/fork-pr-contributor-approval`.

### Sizing the `publish.yml` runner — the label is not the size

`publish.yml` moved from `blacksmith-8vcpu-ubuntu-2404` to `blacksmith-4vcpu-ubuntu-2404` on
2026-10-07 to measure what half the cores costs. Read the numbers with three facts in mind:

- **Blacksmith can silently upgrade a job.** Its docs ("Free Upgrades",
  [Instance Types](https://docs.blacksmith.sh/blacksmith-runners/overview), checked 2026-10-07)
  say a `4vcpu` job may run on an `8vcpu` VM when the fleet has spare capacity, billed at the
  4vcpu rate. A 4vcpu run that looks as fast as an 8vcpu one may simply *have been* an 8vcpu
  one. The job's "Record runner size" step prints `nproc`, RAM and `df -h /`; compare runs on
  that, not on `runs-on:` or the runner name.
- **Documented disk is a floor, not the size.** Blacksmith documents 160 GB for `8vcpu`; run
  37450736296's `Maximize build space` step showed a 246G root, 23G used after cleanup. `4vcpu`
  is documented at 80 GB, but publish run 44579083328 (2026-11-19, 4vcpu) had a 150G root: 25G
  used after cleanup, 64G at the end of the job, 79G still free. `mise/tasks/bst` sets a 50G CAS
  quota and podman storage holds the plain and sealed images on top of it. Since #1688 each image
  also gets rechunked, which briefly holds a root-store copy, the chunked copy and an overlay
  upper dir; `chunkify --drop-root-copy` streams the result into the rootless store and
  drops the root input after promotion. The job's last diagnostic step, "Record disk usage after build",
  reports how close a run came to the limit.
- **Parallelism does not shrink with the runner.** 4 builders × `max-jobs: 4` = up to 16
  compilers either way (§ Build concurrency is `builders` x `max-jobs` budgets 2 GiB per
  slot). On 32 GB that fit; on 16 GB it does not, so a publish that has to compile a heavy
  element can be OOM-killed. Most publishes pull nearly everything from bow, which is why this
  is a risk, not a known failure.

8vcpu baseline from the last three successful publishes (`gh run view <id> --json jobs`):

| Run | Build `oci/krytis/image.bst` | Build and push sealed image | Whole job |
|---|---|---|---|
| 37450736296 (2026-10-06, schedule) | 1388s | 272s | 36 min |
| 37365206411 (2026-10-05, dispatch) | 540s | 299s | 22 min |
| 36992672170 (2026-10-02, schedule) | 1340s | 287s | 33 min |

The build step swings 2.5× with how much bow already has cached, so compare runs on the same
cache state. The sealed step barely changes.

### Blacksmith container caching — not applicable here (evaluated 2026-08-06)

Blacksmith rolled out free org-wide "container caching" (a persistent,
org-scoped disk cache for images pulled by GitHub Actions' own
`container:`/`services:` job keys, so the "Initialize containers" step
doesn't re-pull on every run). **No krytis workflow uses `container:` or
`services:`** — every job runs steps directly on the runner VM; image
pulls/builds happen *inside* those steps via `podman`/`mise run
build`/`bst` (BuildStream's own source/artifact fetching), not via GitHub
Actions' job-container mechanism. Blacksmith's feature has nothing to
attach to, so it's a genuine no-op for this repo, not a missed
opportunity — don't re-evaluate this without a workflow actually adding
a `container:`/`services:` key first.

## The self-hosted runner container has no podman

`Containerfile.runner` is `FROM ubuntu:24.04` and installs bubblewrap, bzip2, curl,
git, jq, mise and the Actions runner — **not podman**. `mise/tasks/runner/start` mounts
only `~/.cache/buildstream`, so nothing supplies the host's podman either. Any job that
shells out to podman therefore dies on the self-hosted runner with:

```
./mise/tasks/load-image: line 69: podman: command not found      # exit 127
```

`verify-sealed.yml` carries a guarded install for that reason:

```yaml
run: command -v podman >/dev/null || sudo apt-get install -y -qq podman
```

The `command -v` guard keeps it a no-op on a runner that already has podman. `publish.yml`
had the same step for its `force_self_hosted` escape hatch until #1688 removed both: it only
runs on Blacksmith, whose image ships podman.

A red herring in those logs: `dnf: 6 package(s) skipped (dnf not found)` is expected on
Ubuntu — `[bootstrap.packages]` lists `apt:` and `dnf:` variants and only the matching
set applies. Unrelated to any failure.

### Where sealed images are actually built — and a version guard that was wrong

**Only this workflow publishes sealed images (#1582).** `mise run push --sealed` refuses outside CI (`GITHUB_ACTIONS=true`). The `krytis-publish` concurrency group serializes publish runs, and a local push would bypass it: it could publish a newer commit while a run that passed its tip gate at an older commit is still building, and that run would then promote `:sealed` backwards. See `docs/skills/signing.md` § Verifying a Signature (the sealed `EFI_TIME` bullet).

**Every sealed image published before December 2026 was built on Blacksmith, with podman
4.9.3 / buildah 1.33.7** (its image mirrors GitHub's `ubuntu-24.04`). In December 2026 the
`publish` job moved to `blacksmith-4vcpu-ubuntu-2604`, so its engine is close to a
workstation's 5.x/6.x and supports `--rewrite-timestamp`/`--source-date-epoch`, which the #1582
reproducible-seal work needs. GitHub's `Ubuntu2604-Readme.md` in `actions/runner-images` lists
**podman 5.7.0 / buildah 1.42.1** (checked 2026-12-12). Blacksmith mirrors that image, but read
the real versions from the job's "Record runner size" step rather than trusting the label. `publish.yml` has
used Blacksmith since #388; #511 only *added* a `force_self_hosted` input, which #1688 removed.

#524 asserted `podman >= 5` in `seal-uki`, reasoning that the two-phase squash was only
ever verified on 5.x, and routed sealed runs to self-hosted to satisfy it. Both halves
were wrong, and #527 reverted them:

- The engine that built the validated artifacts **is** 4.9.3. The 2026-08-04 `:sealed`
  image passed `tpm-boot-test`, `luks-install-test`, `iso-install-test --secure` and
  `selfenroll-test` — the first boots that exact UKI, so a wrong composefs digest could
  not have passed. 4.9.3 and 5.8.2 both work.
- Routing sealed builds to self-hosted moved them to the runner *without* podman, then
  apt-installed 4.9.3 there, which the new guard rejected. The default dispatch
  (`publish_sealed=true`) broke outright.

**The method error is the part worth keeping.** `RUNNER_IMAGE` and `RUNNER_VERSION`
appear in every job's env because they are workflow-level `env:`, not evidence of which
runner ran. Ask the API:

```bash
gh api repos/starlit-os/krytis/actions/runs/<id>/jobs --jq '.jobs[] | "\(.runner_name) \(.labels)"'
# krytis-local  ["self-hosted","linux","x64"]
# blacksmith-…  ["blacksmith-8vcpu-ubuntu-2404"]
```

Before asserting that a toolchain version is required, check what version built the
artifacts you have already validated. The engine-sensitivity of the squash is real; the
fix is to **verify the baked digest** rather than to guess at version numbers.

### Checking seal reproducibility in CI: `repro_test` (#1582)

`seal-repro-test` passing on a workstation says nothing about the engine that seals the
published `:sealed`. To run it on the publish runner, dispatch from `main`:

```bash
gh workflow run publish.yml --ref main -f repro_test=true
```

The run publishes nothing. `publish.yml`'s `publish` job carries `!inputs.repro_test` in its
job-level `if:`, so it is skipped whole, and a separate `repro` job runs instead: the same
runner, `publish` environment and setup steps, the toolchain and warm-cache gates, `mise run
build --pull`, then Proton Pass login, `mise run pull-keys`, `mise run seal-repro-test` and the
`always()` key wipe. It has no vulnerability scan, rechunk, push, sign, attach or promote
step, and its `permissions:` grant no `packages: write`. Look for `PASS (7 outputs
identical)` in the "Seal twice and compare" step and the podman version in "Record runner
size".

Why a job rather than a guard on each publish step: the `publish` job has ten steps that
push, sign, attach or promote, and a step added there later without its own guard would
run in repro mode. A job-level skip fails closed. The cost is repeating the setup and build
steps in `repro`, so a change to those in `publish` belongs in `repro` too.

- `repro` needs `gate` only, not `check`: it runs even when the version is already
  published, which is the usual case for a reproducibility check. `check` still runs and
  its answer is ignored.
- The warm-cache gate applies as in the publish job; `force_publish` is ignored.
- `inputs.repro_test` is null on `schedule`, so the cron run never takes this path
  (§ Adding `schedule:` to a dispatch-only workflow silently disables every `if: inputs.*` step).
- The run still concludes success, so `verify-sealed.yml` fires. Its `published` job sees
  the `publish` job `skipped` and skips the enrollment test, as for an already-live version.
- `seal-repro-test` takes the heavy lock itself (`/var/tmp/krytis-heavy.lock`, created
  world-writable when missing). Nothing else on the ephemeral runner holds it, and without a
  user systemd manager `heavy-lock` tracks the job by its process tree
  (`scripts/heavy-lock-lib.sh`).
- A repro run uses its own concurrency group, `krytis-publish-repro`
  (`krytis-publish${{ inputs.repro_test && '-repro' || '' }}`), so it neither queues behind
  a publish nor displaces a pending one (§ `concurrency:` without `queue: max` silently
  drops queued runs, not just cancels in-progress ones). Two repro runs still share their
  group. The heavy lock is per runner, and each job gets its own ephemeral runner.

## `max-jobs` should only be set high when remote-execution is on

*Source: zirconium-hawaii `aceeb13` — `fix: set max-jobs to 12 only when remote-execution is on`*

Setting `max-jobs` high (e.g. 12–32) on a local GitHub Actions runner **without** remote CAS causes problems — the runner doesn't have the CPU/RAM to actually parallelize that many local builds, and they contend for resources. Only raise `max-jobs` when remote-execution is enabled (the actual builds happen on the CAS server cluster). Gate the `max-jobs` setting on the remote-execution flag rather than setting it unconditionally.

## `concurrency:` without `queue: max` silently drops queued runs, not just cancels in-progress ones

*Source: dakota `0aa3804` — "ci(build): queue runs FIFO with stale-run gate, detach source tracker"*

`cancel-in-progress: false` only protects a run that has already **started**. GitHub
Actions' default `queue:` behavior (`single`, undocumented as a default) still keeps only
**one pending** run per concurrency group — a new run entering the group cancels whatever
was queued behind the running one, with no error surfaced anywhere. Dakota lost a real
multi-hour build this way: a `testing`-branch push queued behind an in-progress build, then
a `next`-branch sync push landed ~40s later in the *same* concurrency group and silently
discarded the queued `testing` run.

Fix: set `queue: max` (holds every pending run FIFO instead of superseding) paired with a
cheap `stale-check` job that skips the expensive build step if a *newer* run for the same
branch is already queued behind it — this is what actually collapses a burst of pushes to
one real build, since `queue: max` alone would otherwise build every single push in order:

```yaml
concurrency:
  group: dakota-bst-build-global
  cancel-in-progress: false
  queue: max

jobs:
  stale-check:
    if: github.event_name == 'push'
    runs-on: ubuntu-24.04
    permissions:
      actions: read
    outputs:
      stale: ${{ steps.check.outputs.stale }}
    steps:
      - id: check
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
        run: |
          newer=0
          for status in queued pending; do
            n=$(gh run list --repo "${{ github.repository }}" --workflow build.yml \
              --branch "${{ github.ref_name }}" --event push --status "$status" \
              --json databaseId \
              --jq "[.[] | select(.databaseId > ${{ github.run_id }})] | length")
            newer=$((newer + n))
          done
          [ "$newer" -gt 0 ] && echo "stale=true" >> "$GITHUB_OUTPUT" || echo "stale=false" >> "$GITHUB_OUTPUT"

  build:
    needs: [stale-check]
    if: needs.stale-check.outputs.stale != 'true'
    # ...
```

`actionlint` versions ≤1.7.12 don't know the `queue:` key and need a `# actionlint-ignore`
comment (or an upgrade) on the `concurrency:` block.

**Krytis exposure:** `publish.yml` (`group: krytis-publish`), `cache-warm.yml`
(`group: krytis-cache-warm`), `build-iso.yml` (`group: krytis-build-iso`) and
`verify-sealed.yml` (`group: verify-sealed`) all use `cancel-in-progress: false`
with no `queue: max` — the identical landmine. The PR-triggered workflows
(`checks.yml`, `vuln-diff.yml`, `vuln-scan.yml`) are not exposed: they set
`cancel-in-progress: true`, where superseding a queued run is the intent.
`publish.yml` and `build-iso.yml` are `workflow_dispatch`-only today, so the
exposure is currently "two manual dispatches close together, or a scheduled
`cache-warm` racing a manual one, silently drops the earlier run with zero
error surfaced." Add `queue: max` (+ a stale-check gate if/when these workflows
trigger on `push` rather than only `workflow_dispatch`/`schedule`) before that
becomes a real incident instead of a documented risk.

## Use smaller/less-privileged CAS config for no-push phase

*Source: zirconium-hawaii `4a9b19c` — `chore: Use smaller config for no-push phase`*

When running a build phase that doesn't push to CAS (e.g. a validation-only or no-push CI phase), don't specify the key/auth/mTLS config. Use a smaller, less-privileged CAS client config that authenticates read-only or anonymously. Less privilege = smaller blast radius if the config leaks, and fewer moving parts that can fail on a phase that doesn't need push capability.

## `track-bst-sources.yml` per-job gotchas

Each `track-<element>` job in this workflow is hand-written (no shared template), so two requirements don't propagate automatically when copy-pasting a new job:

- **`gh` needs `GH_TOKEN` on the specific step that calls it.** `gh api`/`gh` CLI calls fail with `gh: To use GitHub CLI in a GitHub Actions workflow, set the GH_TOKEN environment variable` if the `env:` block is missing on that step — the job-level `permissions:` block does not supply it. Check whether the underlying `mise run <x>-update` task shells out to `gh` before assuming it's not needed (e.g. `falcond-profiles-update` uses `gh api` to get the latest commit SHA since the upstream repo has no releases; `falcond-update` also needs it now that it reads `PikaOS-Linux/falcond`'s releases via `gh api` — see the Cloudflare bullet below for why it moved off a raw `curl` call to git.pika-os.com).
- **`bst source track` needs bubblewrap.** Only jobs that run `mise bootstrap --yes --update --only packages,task` (an "Install system dependencies" step) have `bwrap` on the runner. If a `<x>-update` mise task starts invoking `bst source track` (e.g. `scx-loader-update` added this to refresh a `cargo2` crate list), the job needs that step added — otherwise it fails with `Could not find bubblewrap command "bwrap"`.
- **git.pika-os.com's Cloudflare 403s GitHub's own hosted-runner IP range, not just a User-Agent.** `falcond-update` sent a real, identifying `curl -A` User-Agent — the same request succeeds from an unrelated network — and still got a persistent (not flaky) 403 on every GitHub-hosted scheduled run, four days running. `bst source track`/fetch of the same host from `blacksmith-8vcpu-ubuntu-2404` (`publish.yml`'s build runner at the time, and `cache-warm.yml`'s Blacksmith fallback) and self-hosted runners is unaffected, which is what points at the GH-hosted runner's IP/ASN rather than the request itself. Don't spend more time tuning the User-Agent if this recurs on another `git.pika-os.com`-sourced element — check whether a verified GitHub mirror exists (same annotated tag object id as the Gitea origin) and route through that instead; `falcond.bst`'s own source and the vendored `falcond-profiles` source in it both do (`github_files:` alias, `elements/desktop/falcond.bst`).
- **Scope every version-detecting `grep` to the `url:` line, not the whole element.** `mise/tasks/tarball-update`'s `cur=$(grep -oP "..." "$element" | head -1)` originally scanned the whole file. wlroots' header comment still said "0.20.1" after PR #652 hand-bumped the `url:`/`ref:` pair to 0.20.2 (a doc omission, not a script bug by itself) — `head -1` picked up the comment's stale "0.20.1" as `cur`, and the later rewrite then found no `url:` line containing "0.20.1" to replace and failed outright (`no url line matching '0.20.1'`). Fixed by adding a `url_lines()` helper that isolates `^\s*url:\s*` lines first; every provider's `cur=` extraction (and the `gitlab-fdo-tag` tag-prefix sniff) greps that instead of the raw file. `falcond-update`'s own `CURRENT_TAG` extraction does the same.
