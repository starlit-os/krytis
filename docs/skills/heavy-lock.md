# The machine-wide heavy-job lock

Moved here from `AXEL.md` (#2047). `AXEL.md` § Builds and VM runs share the machine with
other threads keeps the rules every Axel session needs. This file holds why heavy jobs
collide, how `mise run heavy-lock` works, and the recipes for the cases it doesn't cover on
its own. The lock code is `scripts/heavy-lock-lib.sh`.

## Why heavy jobs collide

- **One image tag.** Every build loads into `localhost/krytis:latest`, and the gates,
  `load-image-root`, `generate-disk` and `boot-test` read it by default. Two builds overwrite
  each other's image without any warning (`docs/skills/mise.md` § Parallel builds on one
  machine share `localhost/krytis:latest`). `load-image-root` likewise shares the root podman
  store.
- **Fixed ports.** VM tasks forward SSH to fixed host ports: `iso-boot-live` uses 2224
  (`--ssh-port`), `tpm-install-test` 2250, the filesystem-reformat test 2260 and `boot-vm` 8006.
  A second VM on the same port fails to start. Worse, an SSH probe can reach the *other*
  thread's guest and pass or fail on it.
- **CPU and memory.** A BuildStream build uses every core. Each VM takes 2 to 4 vCPUs and
  2 to 4 GB of RAM, and `/var/tmp` holds a 24 GB sparse disk per run. A VM next to a build
  boots slowly enough to hit the SSH and boot-probe timeouts, which then look like image
  failures (compare #764, where a busy guest starved `boot-test`'s probe into a timeout). Two
  builds side by side are both slower than the same two run one after the other.

## How the lock works

Use the task rather than `flock /var/tmp/krytis-heavy.lock <cmd>`. `flock(1)` opens the file
with `O_CREAT`. With `fs.protected_regular=1` (the systemd default), the kernel refuses that
open on a file another user owns in a sticky directory such as `/var/tmp`, even when the file
already exists. The task creates the file world-writable when it's missing and opens it
read-only. It is also safe to nest: the command runs with `KRYTIS_HEAVY_LOCK_HELD=1`, and a
`heavy-lock` inside it doesn't take the lock again (`remote-build` refuses to build there; see
below). Taking it again from a
child process would wait on the parent forever. The lock is released when the command exits,
so a build that fails or is killed never leaves it stuck. Killing the wrapper with TERM, HUP or
Ctrl-C (closing its Rex pane, for instance) sends TERM to the job's whole process tree,
including QEMU or `bst` under `mise run`. The lock is released only once all of it has exited,
and anything still running after 60 s gets KILL. The job never inherits the lock's descriptor,
so a daemon it leaves behind can't hold the lock. The job runs in its own transient scope of
your systemd user manager (`krytis-heavy-<pid>-<n>.scope`, see
`systemctl --user list-units 'krytis-heavy-*'`). While stopping, the lock waits for every
process in that scope as well as the process tree, so a cleanup step that backgrounds work
and exits at once still holds it. Rootless podman's pause process (`catatonit`) is never
waited on or killed, even if it lands in the scope. Without a user manager (a bare SSH
login, CI) only the process tree is tracked, and a process that forks a child and exits
between two 0.2 s checks can orphan that child out of it. A job's own normal exit doesn't
wait for what it leaves behind, as before.
`kill -9` on the wrapper can't be forwarded:
the lock goes while the job keeps running. So stop a job by signalling the wrapper normally,
or kill the job itself. The lock code is `scripts/heavy-lock-lib.sh`, and
`mise run heavy-lock-test` (Static gates) covers it.

## Jobs the lock doesn't see

These notes are about the `pgrep` check in `AXEL.md` § Builds and VM runs share the machine
with other threads.

The brackets stop the pattern from matching itself. Without them, the command line of the
shell running `pgrep` matches too, along with any other thread's loop that waits on the
same pattern. `pgrep` sees every user's processes, so root jobs in other Rex panes show
up. QEMU counts only with `krytis` on its command line. Every krytis VM task names a
krytis disk, socket or work dir, so long-lived VMs that aren't krytis jobs, such as
materia's `bluefin-pilot-*` guests on melog, don't match. `remote-build` waits on the same
pattern.

## A VM that outlives its task

- **A VM that outlives its task.** `iso-boot-live` starts QEMU with `-daemonize` and returns,
so a lock around `mise run iso-boot-live` alone would be released while the VM is still up.
Hold the lock until the VM exits by waiting on QEMU's pidfile inside the locked command:

```shell
mise run heavy-lock -- bash -c '. scripts/e2e-lib.sh
  sock=/tmp/krytis-qemu-live.sock
  trap "e2e_qemu_stop $sock \"live VM\"; exit 143" TERM INT HUP
  mise run iso-boot-live || { e2e_qemu_stop "$sock" "live VM"; exit 1; }
  pid=$(cat "$sock.pid" 2>/dev/null) || true
  [ -n "$pid" ] || { echo "no QEMU pidfile at $sock.pid" >&2; exit 1; }
  while [ -d "/proc/$pid" ]; do sleep 5 & wait $!; done'
```

Check `/proc/<pid>`, not `kill -0`. When QEMU runs as root, `kill -0` from your user
fails with EPERM, and the loop would end and release the lock straight away. A missing or
empty pidfile ends the command instead of waiting on `/proc/` forever. The QEMU process
has daemonized out of the job's process tree, so the trap stops it. The trap is set before
`iso-boot-live` starts, and a failed start stops QEMU too, so a VM that daemonized before
the start failed or was interrupted doesn't outlive the lock. `e2e_qemu_stop` does nothing
when no VM is up. Closing the pane or stopping `heavy-lock` runs it. That sends `quit` on the monitor and
waits for QEMU to exit, falling back to KILL. Only then is the lock released. Run the
command in its own Rex pane, do your checks from your shell, and stop the VM the same way
when you're done: `. scripts/e2e-lib.sh; e2e_qemu_stop /tmp/krytis-qemu-live.sock`. The loop
then ends and the lock is released. The pidfile is `<monitor>.pid`, so use the matching path
if you passed `--monitor`.

## `remote-build` and the lock

`remote-build` takes the lock itself. On the build host it holds the lock for the whole build.
On the machine you run it from, it holds the lock from its check for other jobs through the
`podman load` of the shipped image, so a local build can't replace `latest` in between. Both
sections stop like `heavy-lock`: closing the build's tab on the build host, or interrupting
`remote-build` during the load, keeps that machine's lock until the build or the load has
exited. Interrupting `remote-build` while the remote build runs doesn't stop that build: it
runs on in its own tab there and keeps the build host's lock until it finishes. Tag the
shipped image with `--tag`, which tags it by ID inside the locked load:

```shell
mise run remote-build --tag localhost/krytis:gh<issue>
```

Don't wrap `remote-build` in `heavy-lock`; it refuses to build under it. The wrapper would
hold this machine's lock for the whole remote build. Two machines doing that to each other
(or one doing it to itself) would each wait for the other's lock forever. Only
`--ship-only`, which takes no lock on the build host, runs under `heavy-lock`.

## `iso-boot-live` in a Rex pane


Build the debug ISO immediately under its own lock. The debug flag enables
sshd. On hosts where the current user can read `/dev/kvm`, start the live VM
immediately too. Otherwise `iso-boot-live` tries sudo, so pause just before
the second lock. Keep that lock until the daemonized VM exits.

```shell
rex split -s "$S" -b <thread-block-id> --split=right --ratio 45 \
  --label "iso-boot-live #<issue>" --keep-open --focus=false -c <worktree> --json -- \
  bash -c '
    set -eo pipefail
    mise run heavy-lock -- mise run build-iso --debug 2>&1 | tee /var/tmp/<issue>-iso-<attempt>.log
    if [[ ! -r /dev/kvm ]]; then
      read -rp "Press Enter when ready for the FIDO2 PIN and key touch. " || exit 1
    fi
    mise run heavy-lock -- bash /var/tmp/<issue>-iso-live.sh 2>&1 | tee -a /var/tmp/<issue>-iso-<attempt>.log
  '
```

Here `/var/tmp/<issue>-iso-live.sh` holds the `bash -c` body of that command. The pane stays
busy while the VM is up, and stopping the VM as described there ends it and releases the lock.

`iso-boot-live` daemonizes QEMU and returns once SSH answers, leaving the VM up. The agent
then checks the live session from its own shell, with no root needed: liveuser's password is
`live` (`scripts/e2e-lib.sh`), and SSH listens on port 2224.
