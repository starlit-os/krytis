# Working on krytis under Axel

This file is for agents run by [Axel](https://axel.md). The project's real instructions are
`AGENTS.md` (which `CLAUDE.md` includes) and `docs/SKILL.md`. Read those first. Because the
repo already has its own `CLAUDE.md` and `AGENTS.md`, Axel doesn't link this file in their
place. It appends this file to the agent's system prompt instead. This file holds only what
differs when an agent runs inside an Axel thread.

## Builds and VM runs share the machine with other threads

Other threads may be using the same machine to build krytis or to run VMs. Run only one
heavy job per machine at a time. Coordinate before you start one, both so the jobs don't
interfere with each other and so the machine's resources go to one job at a time.

**Heavy jobs** are `mise run build`, `load-image`, `remote-build` (it occupies melog),
`build-iso`, `chunkify`, `generate-disk`, and anything that boots a VM. That includes
`boot-test`, `boot-vm`, `iso-boot-live`, `iso-e2e-test`, `oomd-test`, `upgrade-test`, and the
`tpm-*`, `luks-*`, `shim-*` and other `*-test` tasks that start QEMU. Static checks
(`docs-links`, `update-path-check`, `tracking-scripts-test`, `heavy-lock-test`) and short `compositor-smoke`
runs are light and can overlap.

**Why they collide:**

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

**Run every heavy job under one machine-wide lock.** Looking for running jobs and then
starting your own is not enough: two threads can both find the machine idle and start
together. `mise run heavy-lock` takes `/var/tmp/krytis-heavy.lock` atomically with `flock`,
and waits until it is free without polling:

```shell
mise run heavy-lock -- sh -c \
  'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh<issue>'
mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh<issue>
```

Tag inside the same locked command as the build. A job waiting for the lock starts as soon as
your command exits, and it can load over `latest` before a separate `podman tag` runs.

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

Put `mise run heavy-lock --` in front of the `mise run …` inside a Rex pane too, so
root steps queue the same way. The task prints `another heavy job holds … waiting` when it
queues. Tell the owner the pane is queued, so they don't wait at a PIN prompt that hasn't
appeared. To see whether the lock is free without queueing, run
`{ flock -n 9 && echo free || echo held; } 9</var/tmp/krytis-heavy.lock`.

The lock only covers jobs started under it. Two gaps remain:

- **A job started without the lock,** such as a build the owner started by hand or an older
  thread that doesn't know about the lock. Before you start, check for one:

  ```shell
  pgrep -af '[p]odman build --squash-all|[b]st .*build|[m]ise/tasks/(build|load-image|build-iso|chunkify|generate-disk|boot-test|boot-vm|iso-|[a-z0-9-]+-test)|[q]emu-system.*krytis'
  ```

  The brackets stop the pattern from matching itself. Without them, the command line of the
  shell running `pgrep` matches too, along with any other thread's loop that waits on the
  same pattern. `pgrep` sees every user's processes, so root jobs in other Rex panes show
  up. QEMU counts only with `krytis` on its command line. Every krytis VM task names a
  krytis disk, socket or work dir, so long-lived VMs that aren't krytis jobs, such as
  materia's `bluefin-pilot-*` guests on melog, don't match. `remote-build` waits on the same
  pattern.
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

**You can't message another thread's agents.** `send` reaches only agents on your own
thread. If another thread's job has to pause, or looks stuck, tell the owner. Give them the
thread ID from `axel thread ls` and the PID `pgrep` printed, and let them decide. Don't kill
another thread's processes or VMs.

**Tag your image right after `build` finishes** (`localhost/krytis:gh<issue>`), check its
`IMAGE_VERSION` against your build log, and use that tag for every later step: `--image` for
`boot-test` and `load-image-root`, and for the gates (`docs/skills/mise.md` § Parallel builds on
one machine share `localhost/krytis:latest`). A tag of your own protects the image even
where the lock doesn't reach.

**Clean up after a VM run.** Stop the VMs you started, and keep `--debug-keep` work dirs only
while you need them, so the next job finds the ports free and the disk space back.

**When another heavy job overlapped yours anyway,** say so in the PR. Re-run the gates against
your tag. Re-run a VM test that timed out during the overlap before treating the timeout as
a failure.

## Root steps run in a Rex pane, not in the agent's shell

AGENTS.md § Mandatory Gates says sudo is not a blocker: run `boot-test`, `generate-disk` and
the other root steps in a pty, and the human enters the FIDO2 PIN and touches the key.
Under Axel that pty can't be the agent's own shell. Axel's guard refuses any command that
contains the word `sudo` (`axel guard: sudo`), even when the word only appears in an
argument, a grep pattern or a file being written. `REX_BLOCK` is also unset, because the
agent isn't running in a Rex pane of its own.

**Use a visible split in the same Rex tab as the owner's conversation.** Never
open a separate tab for a prompt. A worker thread without its own visible pane
uses the coordinating conversation's tab. Pass its session and stream block IDs
to the worker. If the anchor is unclear, ask the coordinator for those IDs.

1. Find the large conversation pane in the `axel` session. Its label can be
   `thread` or the beginning of the opening prompt. Both the tab and pane
   labels may be truncated. Use a short, distinctive prefix.

   ```shell
   S=$(rex session ls --json | jq -r '.sessions[] | select(.label=="axel") | .session_id')
   rex session inspect "$S" --json | jq -r --arg p "<start of the opening prompt>" '
     .windows[] | select(.label | startswith($p)) as $w
     | $w.layers[].blocks[]
     | select(.label=="thread" or (.label | startswith($p)))
     | [.block_id, $w.window_id, $w.label] | @tsv'
   ```

   Verify a unique match before splitting. The focused block can be the small
   `compose` box or `tokens` bar. **Keep at most two task panes visible whenever
   possible**, shared across all workers in the conversation. The coordinator
   assigns the slots. Check the current layout before opening or moving a pane.

   - **First pane** — split right of the conversation with
     `-b <thread-block-id> --split=right --ratio 45`. Save the new block ID.
   - **Second pane** — split below the first task pane with
     `-b <first-task-block-id> --split=below --ratio 50`. This keeps the
     conversation at full height.
   - **Both occupied** — defer the next interactive step until a pane closes.
     Wait outside `heavy-lock`, without opening another tab or starting an
     authentication timeout. Continue independent work that needs no pane.
     Recheck the surviving block ID before splitting below it.

   To move a running pane into the first slot, use
   `rex block move <pane-id> right <stream-id> -s "$S" --ratio 45`.
   For the second slot, use
   `rex block move <pane-id> below <first-task-block-id> -s "$S" --ratio 50`.

2. **Wait for Enter only before an operation that needs sudo.** Check the actual
   command, flags and host. Start unprivileged work immediately, including builds,
   signing touches and `boot-test --reuse-disk` on an appropriate existing disk.
   Heavy jobs still take the lock. For a mixed sequence, finish unprivileged
   preparation and release its lock before waiting for the privileged step.

   A fresh `boot-test` installs a disk with sudo. For both first attempts and
   retries, wait before taking the lock so other jobs can run while the owner
   is away (#2068, #2096, #2098).

   The examples show the first slot. Substitute the second split above when
   applicable. Replace the placeholders and use a fresh log path and your
   own image tag, since another build can replace `latest` while the pane waits.

   ```shell
   rex split -s "$S" -b <thread-block-id> --split=right --ratio 45 \
     --label "boot-test #<issue> ready" --keep-open --focus=false -c <worktree> --json -- \
     bash -c '
       read -rp "Press Enter when ready for the FIDO2 PIN and key touch. " || exit 1
       set -o pipefail
       mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh<issue> 2>&1 | tee /var/tmp/<issue>-boot-<attempt>.log
     '
   ```

   Keep the read outside both `heavy-lock` and the logged pipeline. Closing the pane before Enter
   or reaching EOF must leave the job unstarted. `--focus=false` preserves keyboard
   focus while the split remains visible beside the conversation.

3. **Tell the owner which action is due.** Give the host and exact pane label.

   - **Ready** — “Press Enter in `boot-test #2068 ready` on melog when available.
     Enter your PIN and touch the key only when prompted.” Leave the pane idle
     until the owner presses Enter. Never send the keystroke for them.
   - **Queued** — If `heavy-lock` reports a wait, tell the owner the lock is busy
     and no PIN is due yet. Follow the attempt log with `tail -F`.
   - **Authenticating** — Alert the owner when the task reaches authentication.
     Keep credentials in the pane. Never ask for a PIN in chat or capture a live
     credential prompt.
   - **Running** — Follow stage messages and the final pass or failure in the log.

4. Close the pane yourself once it has nothing left to show, with
   `rex block close <block-id>`. `--keep-open` is there so a pane outlives its command, not so
   it stays open for good, and stale panes pile up beside the stream:
   - **The task finished cleanly:** read what you need from the log first, then close it. The
     tee'd log keeps the output.
   - **It failed before doing any work:** `sudo: timed out` at the PIN prompt, a missed key
     touch (`incorrect passphrase supplied` from an `sk` key), or a `rex split` that pointed at
     a closed anchor. Close it and open a fresh pane for the retry, so only the live attempt
     is on screen.
   - **It failed for a real reason** (a test `FAILED`, a build error): leave it open and say
     so, because the owner may want to scroll it. Close it once they have seen it, or when they
     ask.

   Close only panes you opened. The stream pane and the owner's own panes stay.

### `iso-boot-live` the same way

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

Use the Enter prompt for `generate-disk`, which needs sudo. A signing touch
alone never calls for an Enter prompt.
