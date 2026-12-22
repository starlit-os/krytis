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

**Why they collide:** every build shares the one `localhost/krytis:latest` tag, VM tasks
forward SSH to fixed host ports, and a build and a VM starve each other of CPU and memory.
Details: `docs/skills/heavy-lock.md` § Why heavy jobs collide.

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

Use the task, never `flock /var/tmp/krytis-heavy.lock <cmd>` directly. Stop a job by
signalling the wrapper normally (TERM, HUP, Ctrl-C, closing its pane) or by killing the job
itself. Never use `kill -9` on the wrapper: the lock goes while the job keeps running. How
the lock works: `docs/skills/heavy-lock.md` § How the lock works.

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

  The brackets stop the pattern from matching itself (`docs/skills/heavy-lock.md` § Jobs
  the lock doesn't see).
- **A VM that outlives its task.** `iso-boot-live` starts QEMU with `-daemonize` and returns,
  so a lock around `mise run iso-boot-live` alone would be released while the VM is still up.
  Hold the lock until QEMU exits: `docs/skills/heavy-lock.md` § A VM that outlives its task.

`remote-build` takes the lock itself. Tag its image with `--tag localhost/krytis:gh<issue>`.
Don't wrap `remote-build` in `heavy-lock`; it refuses to build under it
(`docs/skills/heavy-lock.md` § `remote-build` and the lock).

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

Use the Enter prompt for `generate-disk`, which needs sudo. A signing touch
alone never calls for an Enter prompt.

### `iso-boot-live` the same way

The pane recipe for the debug ISO and the live VM, with the lock held until the VM exits:
`docs/skills/heavy-lock.md` § `iso-boot-live` in a Rex pane.
