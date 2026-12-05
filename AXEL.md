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
(`docs-links`, `update-path-check`, `tracking-scripts-test`) and short `compositor-smoke`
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

**Before a heavy job, check for one already running:**

```shell
pgrep -af '[p]odman build --squash-all|[b]st .*build|[m]ise/tasks/(build|load-image|remote-build|build-iso|chunkify|generate-disk|boot-test|boot-vm|iso-|[a-z0-9-]+-test)|[q]emu-system.*krytis'
```

The brackets stop the pattern from matching itself. Without them, the command line of the
shell running `pgrep` matches too, along with any other thread's loop that waits on the same
pattern. `pgrep` sees every user's processes, so root jobs in other Rex panes show up. QEMU
counts only with `krytis` on its command line. Every krytis VM task names a krytis disk,
socket or work dir, so long-lived VMs that aren't krytis jobs, such as materia's
`bluefin-pilot-*` guests on melog, don't match. Also look at `axel thread ls`: a `working`
thread on the krytis project may be about to start one.

**If something is running, wait for it.** Don't start a second heavy job alongside it. Wait in
the background until it exits (a `run_in_background` Bash command looping on that `pgrep` with
a sleep), then start yours. Prefer light work while you wait. A check followed by a start can
still race when two threads find the machine idle at the same moment. A machine-wide lock that
closes that gap is #1923. Until it lands, a tag of your own (below) is what protects your image.

**Stop the VMs you start.** `iso-boot-live` starts QEMU with `-daemonize` and returns, so its
VM keeps running, and keeps its port and memory, after the task exits. When your checks are done,
stop it with `. scripts/e2e-lib.sh; e2e_qemu_stop /tmp/krytis-qemu-live.sock`. That sends
`quit` on the monitor and waits for QEMU to exit, falling back to KILL. Use the matching path
if you passed `--monitor`.

**You can't message another thread's agents.** `send` reaches only agents on your own
thread. If another thread's job has to pause, or looks stuck, tell the owner. Give them the
thread ID from `axel thread ls` and the PID `pgrep` printed, and let them decide. Don't kill
another thread's processes or VMs.

**Tag your image in the same command as the build:**

```shell
mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh<issue>
```

Then check its `IMAGE_VERSION` against your build log, and use that tag for every later step:
`--image` for `boot-test` and `load-image-root`, and for the gates (`docs/skills/mise.md`
§ Parallel builds on one machine share `localhost/krytis:latest`). Nothing else writes your
tag, so it can't change under you.

**Clean up after a VM run.** Keep `--debug-keep` work dirs only while you need them, so the
next job gets the disk space back.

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

So split a Rex pane beside the thread's stream pane and run the task there. Verified with
`mise run boot-test` on 2026-11-29 (#1567). The owner entered the PIN and touched the key in
the new pane, and the test passed.

1. Find the stream pane. Its label is the thread's opening prompt:

   ```shell
   rex session ls --json                        # the session labelled "axel"
   rex session inspect <session-id> --json      # the block whose label starts with the prompt
   ```

2. Split beside it. Run the task from the worktree, keep the pane open when it exits, and
   tee to a log the agent can read:

   ```shell
   rex split -s <session-id> -b <stream-block-id> --split=right --ratio 45 \
     --label "boot-test #<issue>" --keep-open --focus=false -c <worktree> --json -- \
     sh -c 'mise run boot-test 2>&1 | tee /var/tmp/<branch>-boot-test.log; echo "exit=$?" >>/var/tmp/<branch>-boot-test.log'
   ```

   In `sh` the `$?` after the pipeline is `tee`'s status, so judge the run by the task's own
   `==> boot-test PASSED` / `FAILED` line, not by `exit=`.

   Always pass `--focus=false`. `rex split` focuses the new pane by default, which switches
   the owner to the axel tab from whatever they were doing. Every pane, PIN prompts included,
   opens in the background. The owner goes to it when told it is waiting.

3. Tell the owner the pane is waiting for the PIN, and name it by its label. Then follow the log (a Monitor on
   `tail -F` of the log, filtered to the `==> [n/5]` stage lines and PASS/FAIL), rather than
   polling `rex capture`.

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

`iso-boot-live` needs root for `/dev/kvm`, so it goes in a pane too. Build the ISO with
`--debug` first, or the live session has no sshd to wait for. Chain both in one pane, split
below the boot-test pane or beside the stream. Put `echo exit=$?` inside the braces so it
reports the chain's status, not `tee`'s:

```shell
rex split -s <session-id> -b <anchor-block-id> --split=below \
  --label "iso-boot-live #<issue>" --keep-open --focus=false -c <worktree> --json -- \
  sh -c '{ mise run build-iso --debug && mise run iso-boot-live; echo "exit=$?"; } 2>&1 | tee /var/tmp/<branch>-iso.log'
```

`iso-boot-live` daemonizes QEMU and returns once SSH answers, leaving the VM up. The agent
then checks the live session from its own shell, with no root needed: liveuser's password is
`live` (`scripts/e2e-lib.sh`), and SSH listens on port 2224.

The same pattern fits `generate-disk`, and a `git commit` whose signing touch the owner keeps
missing from the agent's shell.
