# Working on krytis under Axel

This file is for agents run by [Axel](https://axel.md). The project's real instructions are
`AGENTS.md` (which `CLAUDE.md` includes) and `docs/SKILL.md`. Read those first. Because the
repo already has its own `CLAUDE.md` and `AGENTS.md`, Axel doesn't link this file in their
place. It appends this file to the agent's system prompt instead. This file holds only what
differs when an agent runs inside an Axel thread.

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
