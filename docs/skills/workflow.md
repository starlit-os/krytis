# Agent Workflow

Reference for setting up worktrees, branches, and following the self-improvement loop. Load this before starting any implementation task.

## Worktree & Branch Setup

Always create a worktree before touching any files — including when working on an **existing** branch. Never `git checkout <branch>` in the primary worktree; that switches HEAD away from `main` and defeats the whole point.

**Always use `git worktree add` via Bash. Never use the `EnterWorktree` tool.** The tool hardcodes `.claude/worktrees/` as the base and prefixes the branch with `worktree-` — both violate this project's convention. A `PreToolUse` hook in `.claude/settings.json` blocks it with a reminder.

**Existing branch (no `-b`):**
```shell
git worktree add <worktree-path> <existing-branch>
```

**New branch** (from a freshly fetched `origin/main`; without a start point, `git worktree add` branches from the current checkout's `HEAD`, which may be far behind, see `AGENTS.md` § Mandatory Gates):
```shell
git fetch origin
git worktree add -b <branch> <worktree-path> origin/main
```

The AGENTS.md exception — *"explicit instruction to work on an existing branch"* — means *the branch already exists, so skip `git branch` creation*. It does **not** mean *skip the worktree*. A human saying "check out X and verify it builds" is explicit instruction to use that branch, not to `git checkout` in the primary worktree.

### Step 1 — resolve the worktree base

Use the first that exists:

1. `<repo-root>/.worktrees/`
2. `<parent-dir>/<repo-name>.worktrees/` (e.g. `krytis.worktrees/`)
3. Neither exists → create option 2

### Step 2 — look up the issue (do this before constructing the path)

```shell
gh issue view <number>
```

Read the `parent:` field in the output. This determines which path form to use.

**Common failure mode:** constructing the path from the issue number alone and missing the parent. Always look up the issue first.

### Step 3 — construct the path and branch name

| Scenario | Worktree path | Branch name |
|---|---|---|
| Top-level issue | `<base>/<cc-type>/gh<number>-<slug>` | `<number>-<slug>` |
| Issue with parent | `<base>/gh<parent-number>/<number>-<slug>` | `<number>-<slug>` |
| No issue | `<base>/<branch-name>` | `<branch-name>` (Conventional Commits style) |

`<cc-type>` is the Conventional Commits type (`feat`, `fix`, `ci`, `chore`, `docs`, `refactor`, …). An **issue-backed** branch name is flat — no type prefix, no parent-number encoding; the type only ever appears in the worktree path. The no-issue row is the exception: there the branch itself carries the Conventional Commits prefix (`docs/<slug>`, `feat/add-greetd-service`), and the worktree path is that same name under the base. AGENTS.md § Branch name is the authority.

### Step 4 — trust mise in the new worktree

```shell
cd <worktree-path>
mise trust
```

Required before any `mise run` command. Every new worktree directory starts untrusted; forgetting this blocks all task execution.

### `git worktree move` after any `mise run` breaks the venv

`[deps.uv]` in `mise.toml` creates `.venv/` on the first `mise run` in a worktree, and uv writes
**absolute** shebangs into every console script. Move the worktree afterwards — the usual reason
being that work started with no issue and an issue was filed later, so the path has to be
renamed to the `gh<number>-<slug>` form — and `.venv/bin/*` still points at the old directory.

The failure names the wrong thing. `mise run bst …` reports:

```
error: Failed to spawn: `bst`
  Caused by: No such file or directory (os error 2)
```

`bst` is right there in `.venv/bin/`, and `mise deps` says everything is up to date — it checks
for `.venv/`, not for a working interpreter. The missing file is the *shebang's* python:

```shell
head -1 .venv/bin/bst   # points at the pre-move path
rm -rf .venv && mise deps
```

File the issue before creating the worktree and this never comes up. Once the venv exists,
recreating it is the only fix — nothing rewrites those shebangs in place.

### A relative edit path lands in the main checkout, silently

An agent editing a file by relative path (`docs/skills/<name>.md`) while working in a worktree
writes to **the main checkout**, because relative paths resolve against the session's cwd,
not against the worktree it was told to work in. Nothing errors. The two trees hold
byte-identical copies of an untouched file, so a content hash taken from one matches the
other, the write succeeds, and the tool reports success against the path it actually wrote.

The damage is silent and one-directional: the branch gets committed from the worktree, the
edit is not in it, and the main checkout is left dirty on `main`. Found twice within minutes
of each other during the 2026-09-24 upstream-lessons pass, by two different subagents editing
`docs/skills/{signing,dakota}.md`.

**Use an absolute worktree path in every edit when a worktree is in play**, and before
yielding, prove nothing leaked:

```shell
git -C <main-checkout> status --short -- docs/ AGENTS.md   # MUST be empty
git -C <worktree> status --short                            # your files, here
```

This bites hardest with parallel subagents: each one inherits the session cwd, so "work in
the worktree at `<path>`" in a prompt does not change where a relative write goes. State the
absolute path in the task, and have each agent report both `status` results back.

## Slug Derivation

Issue title → lowercase → spaces and non-alphanumeric chars → hyphens → consecutive hyphens collapsed → leading/trailing hyphens stripped.

Example: `Add git to base-system` → `add-git-to-base-system`

The ≤ 5-word issue title constraint means no truncation is needed.

## Merge Strategy Is Merge-Commit-Only

Moved here from `AGENTS.md` § Worktree & Branch Policy (#2047), which keeps a summary.

**Merge strategy is merge-commit-only**, enforced at the GitHub repo-settings level (`allow_merge_commit: true`, `allow_squash_merge: false`, `allow_rebase_merge: false`) and in ruleset "Main" (`allowed_merge_methods: ["merge"]`, no `required_linear_history`). Switched from squash-only in #697 so that a human can merge a bot-authored PR under signed-commit enforcement — GitHub restricts the squash path to the PR's own author once `required_signatures` is on. This matters for cleanup:
- Ancestry is real: `git branch -d <branch>`, `git branch --merged main` and `git log --merged` all tell the truth for anything merged since 2026-09-02, because the topic branch's tip is a parent of `main`'s merge commit.
- **Branches merged *before* 2026-09-02 were squashed and still have no ancestry link** — those refuse `-d` forever. `mise run prune-worktrees` keeps using `-D` for that reason; it gates on the PR state and a tip-vs-PR-head match instead of on git's ancestry check, so nothing is lost by the force.
- **Stacked PRs** (a PR based on another open PR's branch) **must be linked as a native GitHub stack** with `gh stack link <parent-pr> <child-pr>`. Merging the top PR lands the whole stack at once, with every layer's commit SHAs and signatures intact, even after `main` has moved. GitHub has made either one merge commit for the stack (stacks 1026 and 1200) or one per layer, chained in order (#2170 → #2171), so check that every layer's PR shows *Merged*, not the commit count. If GitHub ever shows "Rebase stack", **never click it**: GitHub's server-side rebase commits are unsigned, and ruleset "Main" would then refuse the stack. Rebase locally with `gh stack rebase` instead. See `docs/skills/workflow.md` § Stacked PRs.

## Cleaning Up Merged Worktrees and Branches

```shell
mise run prune-worktrees --dry-run   # report only
mise run prune-worktrees             # remove, with a confirmation prompt
mise run prune-worktrees --yes       # remove without the prompt — required from an agent shell or CI
```

**Agents: pass `--yes`.** The bare form's `read` prompt cannot be answered without a TTY. The task detects that and exits 1 telling you which flag to add — but review the printed removal list first, because `--yes` skips the only review step there is.

It removes a worktree and its branch only when GitHub says the branch's newest PR is `MERGED`. Do not hand-roll the `git worktree remove` / `git branch -D` pair — the task encodes four things that are easy to get wrong:

**Ancestry checks are trustworthy again — but only back to 2026-09-02.** Since #697 switched `main` to merge-commit-only, a merged branch's tip is a parent of `main`'s merge commit, so `git branch -d`, `git branch --merged main` and `git log --merged` all report it as merged. Anything merged *before* that date was squashed and shares no ancestry with `main`, so those branches refuse `-d` permanently. The task keeps using `-D` to cover both eras, and gates the delete on the PR state plus either a tip-vs-PR-head match **or** containment in `origin/main`.

**`include/image-version.yml` is always locally modified.** `mise generate-image-version` writes a timestamp and commit SHA into it, so any worktree that ran a build carries it dirty and `git worktree remove` refuses. The task ignores that one path and refuses on anything else, rather than blanket-forcing.

**Empty parent dirs survive their children.** Worktrees under `<cc-type>/` (`feat/`, `fix/`, …) or `gh<number>/` leave the parent directory behind. The task runs `git worktree prune` and deletes empty parents; `git worktree list` shows `prunable` next to stale entries if you are checking by hand.

**A diverged tip is held back on purpose — unless `main` already has it.** The task first tries the cheap test (local tip == the merged PR's head), then falls back to `git merge-base --is-ancestor <tip> origin/main`. A tip reachable from `origin/main` holds nothing `main` lacks, whatever commit the PR head happens to be, so it is removed and the report says why:

```
.worktrees/gh867-host-iso…    867-host-iso-downloads-via-r2 (#868, tip 7c7dd53 already in main)
```

Only a tip in *neither* is kept:

```
.worktrees/fido-dropin    tip c62ebb1 != #543 head 3e02894, and not in main (--allow-diverged to override)
```

That means the branch was reused, force-pushed, or carries unpushed commits. Verify before overriding, by whichever of these two routes applies:

- **The tip is an ancestor of a branch you are keeping.** `git merge-base --is-ancestor <tip> <kept-branch>` exiting 0 means every commit stays reachable after the delete, so nothing can be lost regardless of what the diff looks like. This is the common shape for an investigation branch whose PR merged while a longer-running branch continued from its tip. (Against `origin/main` specifically, the task now runs this for you — the manual step survives for every *other* kept branch.)
- **Otherwise, compare against `main`.** `git diff origin/main <branch>` must show only content `main` already has — deletions relative to `main`, no additions of the branch's own.

`git diff <pr-head> <tip>` **is** available, contrary to what the deleted head ref suggests: GitHub retains every PR's head commit at `refs/pull/<n>/head` after the branch is gone, for merged and closed PRs alike. Fetch it, then diff against a real local object:

```shell
git fetch origin refs/pull/543/head   # FETCH_HEAD == the PR's headRefOid
git diff FETCH_HEAD <tip>
```

Fetching the bare OID (`git fetch origin <headRefOid>`) works too. Both were verified from a clean clone against merged #584 and closed #522, whose branches were both deleted. Comparing against `main` or a kept branch remains the better check when the question is "is anything lost" — but "the head is unfetchable" is not the reason.

Then re-run with `--allow-diverged`.

**Where this check came from, and the shape to watch for.** The manual verification route above documented `git merge-base --is-ancestor` from the start; the task itself only ever compared the tip to the PR head. So the automation kept parking branches whose containment a reader was being told to confirm by hand — a whole class of false holds (#867's worktree, kept for eight days on a tip that was an ordinary `main` commit). **When a task's docs tell a human to run a check the task could run, that gap is the bug** — the prose is the specification the code drifted from, not a workaround to keep writing down.

### Abandoning a PR: extract the lessons, then delete the branch

`mise run prune-worktrees` only touches branches whose PR is `MERGED`, so an
abandoned branch is always a manual `git push origin --delete <branch>`. Do it —
but in this order, in one session:

1. **Extract first.** Every workaround, constraint and verified fact the branch
   discovered goes into `docs/skills/` or `docs/design/` (§ Self-Improvement
   Loop applies to rejected work too — arguably more, since the code will not be
   there to re-read).
2. **Record the recovery ref**, not the branch name. Cite
   `refs/pull/<n>/head` plus the SHA; a branch name that no longer exists is a
   dead pointer, and the PR number alone makes a reader hunt for the commit.
3. **Then delete the branch.** The commit is not lost — see the `refs/pull` note
   above.

Worked example: #522's gaming sysext, mined into
`docs/design/gaming-variant.md` + two skill files by #589, branch deleted, tree
still reachable at `refs/pull/522/head`.

## Opening Pull Requests

**PR body must contain `Closes #<issue>`** to create the GitHub PR→issue link. The commit message alone is not enough — GitHub only auto-closes and links the issue when the keyword appears in the PR body. Always include it as the first line of the PR body:

```
Closes #NNN

## Summary
...
```

Always run `gh pr create` from inside the feature branch worktree, not from the main repo directory:

```shell
# ❌ fails — gh detects main as both head and base
gh pr create --title "..."

# ✅ correct — cd into the worktree first
cd <worktree-path> && gh pr create --title "..."
```

Running from the main repo dir produces: `head branch "main" is the same as base branch "main"`.

**File-editing tools (read/edit/write) resolve relative paths against the session's default cwd, not the worktree, unless told otherwise.** `git worktree add` does not change what a subsequent `edit`/`write` call by a repo-relative path (under `docs/skills/`, say) touches — the agent-facing edit tool has its own notion of "current directory" that is independent of any `cd`/`bash cwd` used to create the worktree, and it silently succeeds against whatever repo checkout that resolves to. Landed a skill-doc edit on `main` in the primary checkout instead of the intended worktree branch this way *twice in one session* (2026-09-09, PR #789) — the edit itself gave no error, `git status` in the worktree simply showed the file unmodified. Fix: always pass the **absolute worktree path** to the edit tool, never a bare repo-relative one, once a worktree exists. Verify with `git status --short -- <path>` **in the worktree** immediately after; if it shows clean, the edit went somewhere else — check the primary checkout and `git checkout -- <path>` to revert it before redoing the edit against the absolute worktree path.

**`git commit -m "<message>"` inside a double-quoted Bash-tool string still lets the shell expand backticks and `$(...)` in the message body.** A Conventional Commits body that references a command in backticks — e.g. `` Run `mise lock --upgrade` to migrate... `` — gets that snippet executed as a real command *during* the `git commit` invocation, not written literally; the actual command's stdout doesn't even end up in the commit message, and if the referenced command is expensive (an actual `mise lock`, a build, etc.) it just silently reruns it as a shell side effect. Never pass a message containing backticks via inline `-m "..."`. Write the message to a temp file and use `git commit -F <path>` instead — safe regardless of backticks, `$`, or quotes in the body.

**Never pass a multi-line PR/issue body to `gh` via a heredoc (`--body "$(cat <<'EOF' ... EOF)"`) in the `bash` tool.** Hit three times now, same failure shape every time (PR #779, 2026-09-08; PR #803, 2026-09-10; PR #815/issue #794, 2026-09-11): the heredoc's terminator match breaks in transport to the persistent shell, `gh pr create` itself never runs, and the shell then reads the **leftover, unconsumed body text as fresh top-level shell input**. Every line/word that happens to look like a real path or command gets executed for real. The #779 incident ran a first-boot wizard script and kicked off an unattended `mise run build --pull` on a nearly-full disk. The #803 incident triggered `mise run bst source track` with no element filter — a full 937-element project-wide tracking sweep — which rewrote the pinned `ref:` on 7 unrelated elements (caught via `git status`, reverted with `git checkout --`, before anything leaked into the pushed branch). The #815 incident's PR body happened to contain inline-code-quoted `mise runner-vps:register`/`install` commands (documenting the very tasks the PR added) — both re-ran for real; harmless only because both are designed idempotent/safe-to-repeat (`register` failed cleanly on the missing PTY for the FIDO2 touch prompt, `install`'s package/binary steps are already guarded no-ops) and were caught and cancelled via `hub jobs`/`hub cancel` before either could do anything destructive. All three times `gh pr list` came back empty and no `gh` process existed afterward — the PR itself was never created; only the leaked body text did anything. This keeps recurring **despite being documented after the first two hits** — reading this entry is necessary but has proven insufficient; treat "does the PR/issue body contain a `--body "$(cat <<...)"` shape" as a mandatory pre-flight check on every `gh pr create`/`gh issue comment` call, not just a thing to remember. Fix, and the only fix: write the body with the `write` tool to a temp file, then `gh pr create --body-file <path>` (or `gh issue comment --body-file <path>`). Same root cause as the `git commit -m` backtick hazard directly above — any multi-line or quote-heavy content for a shell-invoked CLI goes through a temp file, never inline heredoc/quoting in the `bash` tool.

## Retargeted PRs Skip CI Without `edited` in the Workflow Trigger

*Source: dakota `cb7d1c5` — `ci: revalidate retargeted PRs and document CI-run Justfile recipes`*

A `pull_request:` event with no `types:` filter uses GitHub's defaults: `opened`, `synchronize`, `reopened`. The `edited` event fires when a PR's **base branch changes** (e.g. a PR opened against a feature branch is retargeted to `main`). Without it, the retargeted PR merges without the checks ever running against the new base.

Fix — add `edited` to every workflow that gates merge:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]
```

`.github/workflows/checks.yml` carries the fix — `types: [opened, synchronize, reopened, edited]`,
landed in `de1c304` (2026-09-14). `vuln-diff.yml` is the one merge-relevant workflow still on bare
`pull_request:`: harmless while it is report-only, but it fails the job on a new match at or above
`NEW_VULN_FAIL_ON` (`mise run vuln-gate --set <severity>`, see [`sbom.md`](sbom.md)), so give it
`types:` before arming that gate — otherwise a retargeted PR merges without the diff ever running
against the new base.

## `generate-disk` needs root: run it in a foreground pty

`mise run boot-test` step 1/5 calls `mise/tasks/generate-disk`, and `bootc install to-disk
--via-loopback` needs root. That does not block an agent. Run the task synchronously in a
pty with a long timeout, and the human answers sudo's FIDO2 PIN and touch prompt in the
session. `docs/skills/mise.md` § Agents can run the sudo steps: use a pty has the procedure
and the `--reuse-disk` loop for iterating unprivileged afterwards. `chunkify` and
`load-image-root` need root for the same reason.

This section used to say the opposite: that an agent cannot complete the gate and must hand
`generate-disk` to the maintainer as the last outstanding step of a PR. Both failures it
cited came from how the command was run, not from sudo:

- **#937 (2026-09-24):** the harness killed the call at its default 300 s, partway through
  `load-image-root`'s `podman load`. Set the call's timeout above the whole run. #1485's
  `boot-test`, install included, took 1427 s and passed in a pty with a 2400 s timeout
  (2026-11-02).
- **#986 (2026-09-28):** sudo's own `passwd_timeout` expired with `sudo: timed out`, because
  nobody was at the key when the prompt came up. The human has to be present for the run.

A backgrounded (`async`) run still fails with `sudo: A terminal is required to authenticate`,
as the `mise.md` section records.

### The ISO path needs no host root at all

`mise run boot-test` needs a human at the FIDO2 prompt. It is **not** the only way to get
install-and-boot evidence. The entire live-ISO pipeline is unprivileged end to end:

```shell
mise run build-iso --debug      # podman + the iso-tools container; no sudo
mise run iso-install-test       # QEMU install from the ISO, then the boot verdict
```

Three things that look like they need root do not:

- `mise/tasks/iso-boot-live:81-86` only reaches for `sudo` when `/dev/kvm` is
  unreadable. It is `crw-rw-rw-` on a normal desktop, so the branch never fires.
- The `sudo` calls in `scripts/iso-install-fisherman.sh` run **inside the live guest**
  over SSH, not on the host.
- `iso-install-test`'s verdict arm is `boot-test --reuse-disk` on the disk the ISO installed
  to, so it skips `generate-disk` entirely.

Run on 2026-09-24 (#940): `build-iso --debug` 12m → 4.9 GB ISO, `iso-install-test` 3m44s
→ `==> PASS`, both as detached background jobs with no human present.

**What it does and does not substitute for.** The installed system it boots carries
`localhost/krytis:latest` as the ISO's offline payload, so a green run *is* real evidence
that the current image boots. That helps when no one is around to answer the sudo prompt.
It exercises fisherman's install path, not `bootc install to-disk`, so it does not
discharge `mise run boot-test`. Cite it as corroboration and leave the owed item standing.

**Long builds must be detached, not merely backgrounded.** `hub start` without
`detached: true` ties the process to the broker: a broker restart killed a `build-iso`
run at the 8-minute mark on 2026-09-24, leaving ~20 GB of podman scratch and a half-built
payload behind (`podman image prune -f` reclaimed it). Pass `detached: true` for anything
measured in tens of minutes.

## Skip `mise lint`/`boot-test` When the Diff Can't Touch the Image

AGENTS.md § Verification requires `mise lint` and a boot only for a PR that changes the image, and says so explicitly since 2026-11-04. Both checks are `Containerfile`-driven `podman build`s (see `docs/skills/mise.md` § `mise lint` is a real multi-stage `podman build`). A diff that changes nothing `podman build -f Containerfile .` produces gets no signal from them, only a multi-minute rebuild of an image identical to `main`'s.

Confirmed 2026-09-10 on #793 (issue #656, a `track-bst-sources.yml` GitHub-App-token change plus a `docs/skills/bst.md` addition, no `.bst`/`Containerfile` touched): started `mise run lint` out of habit, was stopped mid-run — the meaningful check for that diff was already green as the PR's own "Static gates" CI job (workflow YAML/schema validation), which returns in seconds instead of minutes.

**Deciding whether a diff changes the image.** Start with `mise run build-changed --dry-run`. It classifies every changed path the way the PR build gate does: `.bst` elements by name, `files/` and `patches/` mapped to the elements that source them, `project.conf` and `include/` as graph-wide, and the rest as `not a BuildStream input`. If every row is `not a BuildStream input` and no `Containerfile*` changed, the image is unchanged. `Containerfile*` is not a BuildStream input, but it builds the image `lint` checks, and its `sealed` stage builds the published one, so a change to it always needs the gate.

A path-only rule over-counts. #1517 (2026-11-04) edited only comments in `elements/overrides/btrfs-progs.bst`, and `build-changed --dry-run` still listed that element as `build`. BuildStream leaves YAML comments out of the cache key, so compare keys for the touched elements on the branch and on `origin/main` (the main checkout, or `git worktree add --detach <dir> origin/main`):

```shell
mise run bst show --deps none --format '%{name} %{key}' overrides/btrfs-progs.bst
```

Both printed `16ac10e3`, so the image was unchanged and #1517 skipped the build. Equal keys on the touched elements are enough, because every element's key is a function of its own config, its sources and its dependencies' keys. Don't compare `oci/krytis/image.bst`. `oci/os-release.bst` bakes in the version stamp from `include/image-version.yml`, and that stamp moves on any commit that touches `elements/`, even a comment-only one. So in exactly the case this check exists for, the image's key differs. (Before #1521 the stamp moved on every commit.)

**The comment exemption covers only BuildStream YAML.** A `kind: patch` or `kind: local` source hashes the file's bytes, comment lines included, so a comment edit in `patches/**` or `files/**` changes the key and rebuilds the element. #1517 left a stale "as of" line in `patches/btrfs-progs/flush-zeroing-before-discard.patch`'s header for this reason. A dated line reads as old, not false, and it isn't worth an image rebuild.

**Scope the verification to what the diff can affect.** A PR that changes the image gets the full gate. Don't use this section to skip it. A PR that doesn't verifies what it does change: `mise run docs-links` for docs, running a changed task, or the CI job that covers a workflow, cited in the PR body along with why the image gates don't apply. A change to the build or boot pipeline itself (`load-image`, `lint`, the image gates, `generate-disk`, `boot-test`) doesn't change the image either, but it is verified by running that task, which means a build.

## Stacked PRs

Stack when the next piece of work needs a file state that only exists in an open PR — a prerequisite (#24 → #25) or the same lines of one config (#26 → #27). **Link every stack as a native GitHub stack** (`gh stack`, public preview; first used for #1022 → #1024 as GitHub stack 1026). Once linked, each PR's merge box shows the stack map, and every layer is checked against `main`'s rules even when its base branch is another PR's branch. Stack numbers share GitHub's issue/PR numbering but aren't issues or PRs, so write "stack 1026", never the number with a hash in front. A bare hash-number reads as a krytis issue, and `mise run ref-status` reports it as unresolved.

One-time setup per dev machine: `gh extension install github/gh-stack`.

### Creating a stack

krytis keeps one worktree per branch, so create the branches and PRs as usual, then link the PRs. `gh stack link` works from PR numbers alone and needs no local stack tracking:

```shell
git worktree add -b <child-branch> <base>/<path> <parent-branch>
cd <worktree-path> && gh pr create --base <parent-branch> --title "..."
gh stack link <parent-pr> <child-pr>      # bottom → top; prints "Created stack … (stack #N)"
gh stack link <N> <next-pr>               # append a later layer to stack #N
```

Also put `Stacked on #<parent>` in the child's body, so the order is readable without the stack map.

**Stacking PRs that already exist against `main`** (stack 1264: five independent fix PRs
turned into one stack, 2026-10-14). `gh stack link` only chains bases for PRs *it* creates.
For existing PRs it links them as they are and rewrites nothing, so each branch has to
contain its parent first, or merging the top would not land the layers below it. In order:

1. **Re-chain locally.** Run `git rebase <parent-branch>` in each child's worktree, bottom to
   top. A child that was branched off `main` needs `git rebase --onto <parent-branch>
   origin/main`, so it doesn't replay commits that are already in the parent.
2. **Re-sign the rewritten commits in one pass, from the top worktree.** First detach every
   other rewritten layer's worktree (`git -C <wt> switch --detach`), then run
   `git rebase --force-rebase --update-refs <bottom-branch>`. That re-signs every commit
   above the bottom branch, one touch each, and moves each middle branch ref to its
   rewritten commit. `--update-refs` silently skips a ref that another worktree has checked
   out, which is why the detach comes first. Switch the worktrees back afterwards.
3. `git push --force-with-lease` the rewritten branches, then
   `gh pr edit <child> --base <parent-branch>` for each re-based PR, then `gh stack link`
   with all PR numbers, bottom to top.

**When the FIDO2 key can't be touched yet, build the chain unsigned and sign once at the
end.** Run the step-1 rebases and any new commits with `git -c commit.gpgsign=false …`.
Step 2 then signs everything in a single sitting.

Retrying signed rebases one at a time goes wrong in a specific way. An untouched key makes
the signer fail with `Couldn't sign message (signer): agent refused operation?` after about
a minute. A rebase interrupted that way leaves the pick **applied and staged but not
committed**, so `git rebase --continue` refuses with "you have staged changes". Recover
with `git commit -C <original-sha>` and then `--continue`, or `git rebase --abort`.

**Don't stack on `auto/track-*` branches.** `track-bst-sources.yml` owns them. Each run
rebuilds the commit on the current `main` and force-moves the branch
(`scripts/commit-tracking-update.sh`, `PATCH … force=true`). It skips only when the
published commit already carries the same files *and* the same message, and the message
includes `Tracking-Next-*` trailers that change whenever upstream gains a commit during the
cooldown. For a busy upstream that means a rewrite on most runs. #1055 tried a stack of
#1648 (umbriel bump) → #1647 (portal bump) → the routing change (2026-11-17). Both bot
branches were rewritten onto the new `main` about three hours later, before the re-chained
#1647 could be pushed (`! [rejected] … (stale info)` from `--force-with-lease`). When a
change depends on a bot bump, carry the bump commits in your own branch, open one PR, and
close the bot PRs with a pointer to it.

### Merging a stack

- **Merging a PR also merges every unmerged PR below it**, in one operation. Merging the top PR lands the whole stack, so approving the top PR approves every layer under it.
- **`main` moving ahead of the bottom branch does not block the merge.** Stack 1026 (#1022 → #1024) merged on 2026-09-30, after `main` had moved from `17e06b0`, the bottom branch's fork point, to `7296d87`. There was no rebase, and nothing was rewritten. Merging the top PR produced a single merge commit, `436a89b`, with parents `7296d87` (`main`) and `ce5e735` (the top layer's head). Both PRs show that as their merge commit, and `ce5e735` kept its SHA and its *Verified* signature. A stack merge doesn't always make one commit, though. #2170 → #2171 (2026-12-18) got one merge commit per layer, one second apart: `3676f9a` merged #2170 into `main`, and `0922756` merged #2171's head on top of it, with no retarget in #2171's timeline. Both merge commits are *Verified* (GitHub's web-flow key), and the layers' own commits kept their SHAs. Either shape is a successful stack merge. Count the PRs marked *Merged*, not the merge commits. GitHub's docs describe this situation as non-linear, but under merge-commit-only it merges as-is.
- **A rebase is only needed when GitHub actually shows "Rebase stack".** Its docs name the other trigger: new commits pushed to a lower layer that the upper layers lack. **Never click that button.** GitHub's [Managing stacked pull requests](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/managing-stacked-pull-requests#rebasing-your-stack) states that its server-side cascading rebase creates *unsigned* commits. Ruleset "Main" requires signatures with no bypass, so the stack could not merge afterwards. Rebase locally instead, so your own key signs each rewritten commit (one FIDO2 touch per commit):

  ```shell
  # from the top layer's worktree
  gh stack checkout <N>                       # imports stack #N for local tracking
  git -C <other-layer-worktree> switch --detach   # once for each other layer's worktree
  gh stack rebase
  gh stack push                               # --force-with-lease per branch
  ```

  Detach the other worktrees first. `gh stack rebase` runs `git rebase --onto <new> <old> <branch>` for each layer, and that checks the branch out. Git refuses to check out a branch that another worktree holds: `fatal: '<branch>' is already used by worktree at …` (reproduced in a scratch repo).
- **Merging only the bottom PR is still unobserved.** Stack 1026 merged all at once from the top, and so did stack 1200 (#1196 → #1199, 2026-10-11, one merge commit `2e535da`, both layers still *Verified*) and #2170 → #2171 (one merge commit per layer, see above), so GitHub's "automatically rebased" retarget of the next PR never ran. The first time a stack merges bottom-first, check that the retargeted PR's commits still show *Verified*, then replace this bullet with what happened. If GitHub rewrote them, they are unsigned, so run the local rebase above.
- Merges through the API must use the asynchronous merge endpoint, because the legacy merge endpoints can't merge a stacked PR. Auto-merge is not supported for stacks.
- **Every layer has to pass the required checks on its own.** A layer whose head can't pass, because the top layer fixes it, blocks the whole stack. That includes the layer above it, whose *Diff vulnerabilities vs base* scans the broken layer as its base. Ruleset "Main" has no bypass, so don't stack a fix on a PR that is broken without it. Stack 1223 (#1211 → #1222) had to be unstacked and the fix retargeted to `main`. See `docs/skills/bst.md` § A junction bump that deletes an element surfaces in the vuln scan first.

### The parent's merge no longer breaks the child

Since #697 switched `main` to merge-commit-only, merging the parent does not rewrite its commits — their SHAs land on `main` untouched, as the second parent of the merge commit. GitHub retargets the child PR to `main` and git sees it as `MERGEABLE`, with no rebase or force-push needed. Native stacks keep this property (see § Merging a stack above).

Verified in a scratch repo (`git merge --no-ff parent` on `main`, then merging the child):

```
parent tip is ancestor of main: YES
git branch -d parent:           SUCCEEDS
merge child after parent landed: CLEAN
```

The same script against `git merge --squash` reproduces the old failure exactly — `parent tip is ancestor of main: NO`, `git branch -d parent: REFUSES`, `merge child: CONFLICT` — which is what the squash-era recipe in this section (rebase `--onto origin/main <parent-tip-sha>`, worked examples #430/#432) existed to work around. That recipe is retired; it is only needed for a child still stacked on a branch that was **squash**-merged before 2026-09-02, where the child carries a commit whose content exists on `main` under a different SHA.

### Two things stacking still costs

- **A stale base branch.** If the parent is force-pushed, the child's base moves under it. `git fetch origin --prune && git log --oneline origin/<parent-branch>..HEAD` shows what is genuinely yours.
- **Re-verification after the parent lands.** A clean auto-merge still shifts the ground the change sits on — re-run the change's own verification against the merged `main` before asking for review.

## Updating a PR Branch Behind `main`: Rebase + Force-Push

*Source: maintainer preference, set 2026-10-15. #1245 was the last PR updated with a merge
from `main` (`26c7c5e`).*

To bring your own PR branch up to date with `main`, or to clear a conflict, rebase it and
force-push. Don't merge `main` into it:

```bash
git fetch origin
git rebase origin/main            # in a pty: every replayed commit is re-signed
git push --force-with-lease origin <branch>
```

- **Signing.** A rebase rewrites every commit above the fork point, and each one is signed
  again with your key. One touch usually covers a short run of commits. If a sign fails
  mid-rebase, see § `agent refused operation` is a missed touch window, not a broken setup
  (the staged-changes and `gpg_sign_opt` traps).
- **Exceptions, which keep their own procedure:**
  - Bot-authored branches (`auto/track-*`) are updated with a merge. A local rebase strips
    the bot's server-side signature; see § Locally rebasing a bot-authored branch strips
    its signature.
  - Native stacks use `gh stack rebase`, never GitHub's "Rebase stack" button (`AGENTS.md`
    § Worktree & Branch Policy, and § Stacked PRs above).
- **After the push,** required checks re-run from scratch. `BLOCKED` right after a
  force-push means queued; see § Re-signing a commit that was already pushed unsigned. And
  re-run the change's own verification against the rebased tree: `main` moved underneath it.

## Splitting a Branch: Cherry-Pick, Never `checkout <sha> -- <paths>`

*Source: the `feat/oo7-prompter-testbed` split (#579), where this nearly shipped a silent regression.*

To move part of a stale branch onto a fresh one, the obvious move is to name the files you want:

```shell
git checkout <sha> -- path/a path/b        # ← DO NOT
```

**This reverts every main-side change to those files, silently.** `checkout <sha> -- <path>` writes
that commit's *whole file*, not its delta. A stale branch is by definition missing commits that
landed on `main` since it was cut, so any file both sides touched comes back at the old content
with no conflict, no warning, and a diff that looks plausible.

Observed: splitting a 20-commit branch that was 19 commits behind. The file-checkout form quietly
reverted `files/noctalia-skel/settings.toml` (dropping `launch_apps_as_systemd_services = true`
from the just-merged #563) and eight `jdx/mise-action` SHA pins in
`.github/workflows/track-bst-sources.yml` back to v4.2.4.

Use a no-commit cherry-pick instead, then drop what you don't want:

```shell
git cherry-pick -n <sha>                   # 3-way merge — conflicts surface
git rm --cached <paths-that-belong-elsewhere>
git commit
```

The same split with `cherry-pick -n` raised a real conflict in `elements/desktop/noctalia.bst`
(the branch pinned a fork; `main` had moved to a newer upstream tag) — the one place a human
decision was actually needed, and precisely what the file-checkout form hid.

### Prove the split kept both sides

Absolute content comparison is the *wrong* test — a branch behind `main` legitimately differs on
files it never touched. Compare **deltas**, scoped to the branch's own merge-base:

```shell
MB=$(git merge-base origin/main <old-branch>)
git diff --name-only "$MB" <old-branch>          # files the branch itself changed
git diff "$MB" <old-branch>   -- <file>          # its delta ...
git diff origin/main <new-branch> -- <file>      # ... must match here
```

Then check the other direction too — `git diff <original-sha> <new-branch> -- <file>` should show
only the main-side lines you expect to have gained. Retire the old branch only once every file it
changed is accounted for.

## Testing Scripts Shipped in the Image

Rebuilding the OCI image to test a script change takes significant time. For scripts shipped via BST elements (e.g. `files/fido2-tasks/fido2/enroll`), iterate locally first:

1. Write the script to `~/.config/mise/tasks/<path>` — mise's user-config file-task scanning picks it up as `mise <dir>:<name>` — with a `-local` suffix (e.g. `~/.config/mise/tasks/fido2/enroll-local` → `mise fido2:enroll-local`).
2. Run it directly against the live system — no image rebuild needed.
3. Once confirmed working, copy back to `files/` in the element and commit.

The `-local` suffix distinguishes the test copy from the system version (which has no suffix). On a booted Krytis the shipped copies land at `/etc/mise/tasks/fido2/<name>` and are declared task-by-task in `/etc/mise/config.toml` (`config/fido2-tasks.bst`) — the system config gets no file-task directory scanning, unlike the user and project ones. Never commit the `-local` copy to the element.

## Referencing Sister Projects (Dakota, Zirconium Hawaii)

Two sibling projects are used as references for element patterns. Locate them by checking sibling directories first (same parent as this repo). If not found, ask the user where they are.

For pulling in lessons from what's *changed* in these repos since they were last checked — rather than reading them ad hoc — see [`docs/skills/upstream-sync.md`](upstream-sync.md) and the `upstream-lessons` skill.

```shell
# Get sibling dirs — adjust the parent path to wherever this repo lives
ls "$(git rev-parse --show-toplevel)/.."
```

Look for `dakota` and `zirconium-hawaii` (or similar names) in that listing. Don't assume a path — verify it exists before reading from it.

### Dakota — built from scratch too, but keeps junction files krytis replaces

This section used to say dakota layers its elements on a pre-built bluefin RPM image that
supplies `/etc/sudoers` and `/etc/pam.d/sudo`. That is not how dakota works (checked
against dakota `45f097b`, 2026-10-14). Its rootfs is a BuildStream stack built from scratch,
the same way krytis's is: dakota's `oci/layers/bluefin-stack.bst` stacks `bluefin/deps.bst`
plus fdsdk and gnome-build-meta elements, and nothing under its `elements/oci/` pulls a
base image.

**The real difference is which junction files each project keeps.** Take sudo:

- **dakota keeps fdsdk's C sudo** (`components/sudo.bst`, staged via
  `freedesktop-sdk.bst:vm/config/sudo.bst`, which `bluefin-stack.bst` lists directly). C
  sudo owns `/etc/sudoers` and `/etc/pam.d/sudo`. dakota's `bluefin/sudo-rs.bst` installs
  only the binaries: it whitelists the `/usr/bin/sudo`/`sudoedit` overlap and depends on
  `vm/config/sudo.bst` so that sudo-rs stages last and wins — see
  `docs/skills/dakota.md` § Staging order, not the whitelist, picks the overlap winner.
- **krytis replaces C sudo outright.** `elements/freedesktop-sdk.bst` redirects
  `components/sudo.bst: core/sudo-rs.bst`, so C sudo's `make install` output never stages,
  and `elements/core/sudo-rs.bst` has to write `/etc/sudoers` and `/etc/pam.d/sudo` itself.

So a dakota element that relies on a junction component krytis has overridden or never
stages will look complete and still be missing files here.

**Verification checklist when porting from Dakota:**

1. Read the element code, then list every junction element dakota's stack stages that the
   element silently relies on (`bluefin-stack.bst`, `bluefin/deps.bst`, and the element's
   own `depends:`).
2. For each one, check krytis's `elements/freedesktop-sdk.bst` `config.overrides:` and
   `elements/stacks/`. If krytis redirects or omits it, the config files, PAM entries or
   `/etc` content it installed must come from the krytis element instead.
3. Run `mise lint` and attempt a build before concluding the port is complete.

### Zirconium Hawaii — closer analog to Krytis

Zirconium Hawaii also builds from fdsdk from scratch, and its desktop is the same shape as
krytis's (a Wayland compositor session, niri there and Umbriel here; see
`docs/skills/zirconium-hawaii.md` § What It Is), so it is
usually the **better reference than Dakota** when both have an element. It is not closer
on junction-file choices, though: it also keeps C sudo (zirconium-hawaii's
`stacks/base-system.bst` stages `components/sudo.bst`), so the checklist above applies to
it as well.

### Always read their skills docs too

When referencing Dakota or Zirconium Hawaii, read the sibling repo's own guidance — dakota's
`docs/` and `.agents/skills/`, and for zirconium-hawaii its commit bodies (it has no docs
tree; see `zirconium-hawaii.md` § Arch-derived kernel configs) — not just the element file.
Context that isn't in the element (which junction files the stack keeps, known workarounds,
build quirks) lives there.

**Don't read only the `.bst` file.** The element captures what the author needed to add on top of their stack. The rest of the stack, and the guidance docs, capture what it gets implicitly.

## Sync a Component Fork Before Branching From It (`kitten-lily/*`)

Krytis pins upstream components (`noctalia-dev/noctalia`, `noctalia-dev/noctalia-greeter`, …)
directly, so the `kitten-lily` forks are only touched when someone is actively carrying a patch.
Between those episodes they rot silently: as of 2026-08-12 `kitten-lily/noctalia`'s `main` was
**111 commits behind** upstream, and the local checkout was parked on a stale feature branch
1043 commits behind, still at `v5.0.0-beta1` while krytis pinned `v5.0.0-beta.7`.

**Before starting any work on a fork, sync it and check whether the old branch is still needed.**

```shell
cd <fork checkout>
git fetch upstream --tags && git fetch origin
# Fork-only commits on main? Empty output = clean fast-forward, safe to push.
git log --oneline upstream/main..origin/main
git push origin upstream/main:refs/heads/main
git checkout main && git merge --ff-only origin/main && git push origin --tags
```

Then branch from `upstream/main`, not from the fork's stale tip:
`git worktree add -b <branch> <path> upstream/main`. Basing a prototype on the fork's old `main`
means writing against APIs that no longer exist — `src/security/` did not exist at `beta1` but
is central at `beta.8`.

**Check whether the stale feature branch was upstreamed before assuming it still matters.** Diff
its change against current upstream rather than trusting the branch name: `fix/wifi-persist-polkit-async`
turned out to be redundant because upstream had since made the same call async
(`callMethodAsync("AddAndActivateConnection2")` in `src/dbus/network/network_manager_service.cpp`).
Report obsolete branches to the user rather than deleting them — they are the user's work.

Worktrees for fork work live beside the fork, not in krytis:
`<parent>/<fork-name>.worktrees/<branch-leaf>`.

### Writing a feature on a fork: upstream-shaped from the first commit

A feature written on a `kitten-lily/*` fork has two jobs: krytis carries it on every upstream
bump until upstream has it, and it should be a PR upstream can take without a rewrite. Both want
the same shape, so write the PR from the start rather than a krytis patch to clean up later.

- **One feature per branch, one commit per feature**, from `upstream/main` (the PR's base).
  A feature that needs another stacks on that branch and stays its own branch, PR and krytis
  patch file. Then an upstream merge deletes exactly one patch. kitten-lily/seance#2 builds on
  kitten-lily/seance#1 this way.
- **Split a general mechanism from the one use krytis needs.** If a feature designed for one case
  works for every case, the general mechanism is its own feature, opt-in, and the krytis case
  stacks on it. Restoring omp after a seance restart turned out to be session restore for every
  agent: kitten-lily/seance#11 holds that mechanism, and kitten-lily/seance#3 is only omp's
  resume command on top of it and kitten-lily/seance#1. Upstream can take the general one even
  if it never wants omp.
- **Copy upstream's own pattern for the same kind of change.** A new seance agent follows the
  OpenCode / Antigravity integration (wrapper, resources, `AgentConfig`, Settings toggle, tests,
  README/CONTRIBUTING). Use upstream's formatter, test layout and commit style. Read its
  CONTRIBUTING and `docs/design/upstream-ai-policies.md`'s row before the first commit; seance
  wants an issue or Discussion before a larger feature.
- **No krytis in the fork.** No krytis paths, issue numbers, mise tasks or image layout in code,
  comments or commit messages. krytis policy (defaults, seeded config) stays in krytis elements
  and `files/`. Under AGENTS.md's cross-repo exception, the krytis commit cites the fork SHA, not
  the other way round.
- **Stay additive at the hot spots.** New logic goes in new files. Upstream's shared tables
  (seance: `ctl.zig`'s agent table, `pane.zig`'s `env_vars` array, `settings.zig`) get the
  smallest edit that wires it in, because every upstream addition touches them and they conflict
  on each rebase.
- **Don't change behaviour for anyone else** beyond what the feature needs. A side improvement
  (seance: lowercase tool names in `toolDescription`, which also helps Pi) is a separate commit,
  so upstream can take or drop it on its own.
- **If the pinned release lags `upstream/main`, carry a second branch.** The PR branch stays on
  `main`; a rebase onto the pinned tag is what krytis builds. noctalia did this: it proposed
  `feat/native-system-prompter` (on `main`) while `elements/desktop/noctalia.bst` pinned
  `feat/system-prompter` (on v5.3.0) until #1502 retired the pin; see
  `docs/design/carried-patches.md` § Historical carries.

**Fork CI may be off.** `kitten-lily/seance` has its workflows disabled (by the owner,
2026-10-21). Run upstream's CI commands locally before calling a branch green, and never push a
`v*` tag to a fork whose `release.yml` you re-enable.

**Review with the other model family.** The owner's rule for seance work (2026-10-22): changes
written with a Claude model are reviewed by GPT-5.6 Sol, and changes written with a GPT model
by Claude Opus 5.5. omp's `task` tool only takes a `model` for the `seance` agent, so run the
reviewer as its own headless omp in the fork checkout:
`omp -p --no-session --model openai-codex/gpt-5.6-sol "$(cat prompt.md)" > review.md`.
On this workstation the provider is `openai-codex` (the ChatGPT login); `openai/gpt-5.6-sol`
fails with `No API key found for openai`. A `usage_limit_reached` error means the Codex quota
is spent until it resets. Ask for evidence per finding (source line plus reproduction) and
verify each one against the real tool before fixing. On `feat/omp-integration` the attempted
fix for a blocked `ask` looked right in the omp source and was disproved by real omp.

### Auditing the fork inventory (which forks are live, and how far they've drifted)

"Which forks are we on?" is answered by the element sources, not by the fork list: a fork
only matters if some `sources:` entry names it. Every fork pin krytis builds has a row in
`docs/design/carried-patches.md`, and `mise run patch-inventory-check` keeps that list in
step with the elements. The commands below also cover what the check can't see: forks
nothing points at, and how far a carried branch has drifted.

```shell
# Forks that exist, in both orgs we own.
gh repo list kitten-lily --limit 100 --json name,isFork,parent \
  --jq '.[] | select(.isFork) | "\(.name)\tparent=\(.parent.owner.login)/\(.parent.name)"'
# Forks krytis actually builds from.
grep -rn 'url: github:kitten-lily\|url: github:starlit-os' elements/
# Drift of a carried branch, in both directions at once.
gh api repos/<upstream-owner>/<repo>/compare/main...<fork-owner>:<branch> \
  --jq '"status=\(.status) ahead=\(.ahead_by) behind=\(.behind_by)"'
```

Compare the carried branch against the **release tag** as well as `main`
(`compare/v5.1.0...<fork>:<branch>`). Against `main` a branch is always hundreds behind and
the number means little; against the newest tag it states exactly how many releases the
image is missing — which is the number that decides whether a rebase is due.

**A fork nothing points at is dead weight, but check for unique commits before deleting it.**
`compare` reports `ahead_by` for the fork's `main` too, and those commits can be unrelated
work that was never upstreamed — `starlit-os/sysext-bakery` looked like an unused fork of
`flatcar/sysext-bakery` (0 references anywhere in this repo) yet carried three hand-written
komodo-periphery commits that exist nowhere else. `ahead_by: 0` on every branch is the only
safe-to-delete signal; otherwise ask.

**`ahead_by > 0` on a fork branch doesn't make it ours either.** A fork copies every
upstream branch that exists when it's created. `kitten-lily/omarchy-mxcontrol` showed
`cursor/plain-hid-adapter-names-088d` 1 ahead and `cursor/private-runtime-dir-5bd0` 2 ahead
of upstream `main`, and both looked like unpushed work. They were zachwilke's own PR branches
for zachwilke/omarchy-mxcontrol#1 and #2, already merged: each tip SHA equalled the upstream
branch of the same name and the PR's `headRefOid`. They were deleted on 2026-10-20. Compare
`gh api repos/<fork>/branches` against `gh api repos/<upstream>/branches` before treating a
fork branch as krytis work. Deleting a branch needs only the default `repo` scope:
`gh api -X DELETE repos/<fork>/git/refs/heads/<branch>`.

Deleting the fork repo itself is not possible with the usual credentials: the standard `gh` token scope set
(`repo`, `workflow`, `read:org`, …) has no `delete_repo`, and the API returns 403 until
`gh auth refresh -h github.com -s delete_repo` is run interactively by the human.

### Rebasing a carried fork branch: verify the *introduced hunks*, not the tips

After rebasing a carried branch onto a moved upstream, the useful question is "did my change
survive intact?" — and a tip-to-tip diff cannot answer it, because it also contains every
upstream commit you just absorbed. Comparing `old-tip` against `new-tip` for the 2026-08-17
noctalia rebase reported 285 files and +14624/-3523, which says nothing at all.

Compare each side's diff *against its own base* instead, normalised to just the changed lines:

```shell
OLD_BASE=8403cb987 OLD_TIP=fcaf05e84      # what the branch was rebased from
NEW_BASE=87b203c68 NEW_TIP=47c1df893      # what it now sits on
for f in <files the branch touches>; do
  a=$(git diff $OLD_BASE $OLD_TIP -- "$f" | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | md5sum)
  b=$(git diff $NEW_BASE $NEW_TIP -- "$f" | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | md5sum)
  [ "$a" = "$b" ] && echo "$f IDENTICAL" || echo "$f DIFFERS"
done
```

Stripping `+++`/`---` and `@@` context is what makes it work — line numbers move even when the
change does not. Files the branch owns outright can be compared directly
(`git diff $OLD_TIP $NEW_TIP -- <paths>`, expect empty).

This turned a vague "it rebased cleanly and compiles" into: all 9 modified upstream files carry
byte-identical hunks, and all 6 branch-owned files are byte-identical. That is what licenses
reusing the *previous* runtime verification instead of re-doing it.

Use full 40-char SHAs in scripted loops. Abbreviated revs failed to resolve inside a `$(…)`
loop while `git rev-parse` resolved them fine a moment later, and the loop silently compared two
empty strings — reporting `IDENTICAL` for everything. Any comparison loop that can pass by
comparing nothing must print the hash it compared, so an empty compare is visible.

**Carrying an upstream commit that hasn't reached a release yet:** cherry-pick it onto the
carried branch with `git cherry-pick -x` and keep the upstream author, as the noctalia
`fbf410e2` backport did for #999. The `(cherry picked from commit …)` line means
`git log --grep <sha>` finds it. When the branch is next rebased onto a tag that already
contains the upstream commit, `git rebase` skips the copy because its patch-id matches, the
same way the redundant BUILDING.md commit was dropped on 2026-09-25. Check the rebase output
for the skip, then delete the carry's entry from the element header and
`docs/design/carried-patches.md`. If the rebase *conflicts* on it instead, upstream changed the
fix before releasing it. Take upstream's version and drop the cherry-pick.

## Re-run a Parked Upstream Draft Before Filing It

An "upstream-ready" report left in a krytis issue while it waits for the Upstream Gate
goes stale in ways a re-read won't show. #585's 2026-08-15 draft for oo7 had picked up
two errors by the time it was filed as linux-credentials/oo7#614 on 2026-10-21:

- **A command that no longer runs.** `secret-tool lock --collection=login` fails on
  libsecret 0.21.8 with `collection must be a full path, or the 'default' alias`. Only
  running the repro found it.
- **A suggested fix that was wrong from the start.** "Return locked items as unmatched
  candidates" would make libsecret hand an app another item's secret. Reading the client
  code the draft itself quoted (`on_lookup_unlocked`) shows this.

Before filing: run every command in the draft against current upstream `main` on an
isolated bus or scratch directory, and read the code path behind any proposed fix
through to the caller. Then fix the krytis docs and issue comments that repeated the
draft, in the same session.

## Archiving an Upstream Freezes Its PRs — Deleting the Head Fork Is the Only Exit

A PR whose **base** repo gets archived becomes immutable for everyone, author included.
Not a permissions problem — GitHub locks the whole issue/PR surface:

```console
$ gh pr close 19 --repo projectbluefin/fisherman --comment "superseded by …"
GraphQL: Repository was archived so is read-only and unable to create comment
  because issue is locked (addComment)

$ gh pr close 19 --repo projectbluefin/fisherman
API call failed: GraphQL: Repository was archived so is read-only (closePullRequest)
```

So "close it with a pointer to the superseding fix" is not available, and neither is
leaving a comment saying where the work went. The PR sits `OPEN` forever against a repo
that can never merge it.

**Deleting the head fork does close it.** `projectbluefin/fisherman#19` flipped to
`CLOSED` the moment `starlit-os/fisherman` was deleted (2026-09-24), despite the archived
base refusing the direct close a few minutes earlier. Deleting the head *branch* alone
does not — the PR just renders "head ref deleted" and stays open.

Two consequences worth planning around:

- **Record the supersession somewhere you own.** The pointer cannot live on the PR, so it
  belongs in the skill file that describes the fix — here, `docs/skills/secure-boot.md`
  § A sealed UKI's frozen cmdline, which names both PR copies and the `tuna-os/fisherman#219`
  that replaced them.
- **Check for open PRs before deleting a fork**, since deletion is how they get closed and
  the tombstone is all that remains: `gh search prs --author <you> --state open` across
  every repo, not just the one you are thinking about.

## When a Repo Went Public

**The events API's `PublicEvent.created_at` is wrong. Order by event `id` instead.**
kitten-lily/presence-bridge's `PublicEvent` reports `created_at` `2026-10-09T08:26:48Z`,
which is the repo's own `created_at` to the second. Its `id` (`16934366227`) falls between
two events stamped `2026-10-11T08:16:04Z` and `08:16:52Z`, and event ids increase
monotonically. So the repo went public around 08:16Z on 2026-10-11, not at creation. The
repo's own docs agree: on 2026-10-10 it still behaved as private on the free plan, with
rulesets unenforced and `allow_auto_merge` refusing to stick. #1152 first shipped
"public since 2026-10-09", taken from `created_at`. To date the change:

```shell
gh api 'repos/<owner>/<repo>/events?per_page=100' --paginate \
  -q '.[] | [.id, .created_at, .type] | @tsv' | sort -n | grep -C2 PublicEvent
```

The events API lists only recent events, so record the date while the event is still
listed.

## Public-Repo Settings Live Outside the Tree (#1183)

krytis went public on 2026-10-11. #1183 compared its settings with
kitten-lily/presence-bridge's. The files went in through PRs: `LICENSE` (MIT, covering
only krytis's own files; built components keep their own licenses), `SECURITY.md` and
`CONTRIBUTING.md`. The rest are repo settings, enabled on 2026-11-15. They are
admin-only and Security Gate changes, so no PR can carry them, and nothing in CI
notices if one is switched off. Read them back when a file depends on one:

```shell
R=repos/starlit-os/krytis
gh api $R/private-vulnerability-reporting            # {"enabled":true}
gh api $R --jq .security_and_analysis                 # secret_scanning + _push_protection: enabled
gh api $R/actions/permissions/workflow                # can_approve_pull_request_reviews: false
gh api $R/code-scanning/default-setup --jq '{state,languages}'   # configured, [actions, python]
```

- **Private vulnerability reporting** is what `SECURITY.md`'s
  `/security/advisories/new` link opens. With it off, the link leads nowhere and the
  "report privately" instruction has no channel.
- **CodeQL default setup covers only `actions` and `python`.** GitHub also detects
  c-cpp and javascript-typescript, but that code is vendored or patched upstream source,
  not code krytis writes. Its runs come from GitHub's dynamic workflow, which still has
  to get past the Actions allow-list. See `docs/skills/ci-runner.md` § Org allowlist.
- **Workflows can't approve PRs.** Nothing in `.github/`, `scripts/` or `mise/` used
  that permission. A workflow that needs it has to turn the setting back on first.

### Code-owner review gates CI secrets

Every workflow in a PR that runs on `main` can read the repo's secrets, and two bots can open PRs without a human: Renovate and the tracking bot (`krytis-tracking-bot`), which merges its own PRs through `scripts/tracking-merge.sh` once "CI passed" is green. #2168 closed the gap with review rather than environments. That's why `.github/CODEOWNERS` exists and why there are two rulesets on `main`:

- **"Main"** (id 18107161) keeps its signed-commit rule, required checks and **no bypass actors** (#701). A bypass actor on a ruleset bypasses *every* rule in it, so the review rule could not go there without also exempting someone from `required_signatures`.
- **"Code owners"** (id 30101587) holds only a `pull_request` rule with `require_code_owner_review: true` and `required_approving_review_count: 0`. Its bypass actors are the repository admin role and the Renovate app (id 2740), both in `pull_request` mode, so they can merge an unreviewed PR but can't push past the rule.

`.github/CODEOWNERS` owns everything (`* @kitten-lily`) except `/elements/`, which has no owner. A tracking PR that only touches elements therefore needs no review and still merges on its own. One that touches anything else (`patches/`, `docs/design/carried-patches.md`, or `CODEOWNERS` itself) waits for the owner. The tracking bot is deliberately **not** a bypass actor: its token has `contents: write`, so it could edit any file. What a non-owner PR may change *inside* `elements/` is limited by the required "Tracking diff guard" check: see `docs/skills/ci-runner.md` § Tracking diff guard.

Code owners are read from the **base** branch, so a PR that edits `CODEOWNERS` is judged by `main`'s copy. **A PR whose author is a code owner needs no code-owner review.** The owner's own PRs, and agent PRs opened from the owner's account, merge normally with no bypass. Only a non-owner author is held, which is the case this ruleset is for. Both halves were tested on 2026-12-21:

- #2205, from the owner's account and touching only `scripts/`, showed `reviewDecision: null` and `mergeStateStatus: CLEAN` once its checks were green.
- #2207, the same kind of change opened as `krytis-tracking-bot` by a throwaway workflow, got an automatic review request to `@kitten-lily` and stayed `BLOCKED` with all 9 checks passing.

`reviewDecision` stayed `null` on the bot's PR too, so read `mergeStateStatus` with the checks green, not `reviewDecision`, to tell whether the rule is holding a PR. `required_approving_review_count: 0` doesn't switch the code-owner requirement off. Read both rulesets back with:

```shell
gh api repos/starlit-os/krytis/rulesets --jq '.[] | [.id, .name, .enforcement] | @tsv'
gh api repos/starlit-os/krytis/rulesets/30101587 --jq '{bypass_actors, rules: [.rules[].parameters]}'
```

## Where Plan and Design Docs Go

`docs/design/<topic>.md` for living reference (architecture, rationale, deferred work — undated, edited in place). `docs/plans/YYYY-MM-DD-<slug>.md` for dated execution plans, `git mv`'d to `docs/plans/done/` in the PR that lands the work. Full rule and decision test in `AGENTS.md` § Plan & Design Docs.

**The `writing-plans` skill emits to `docs/superpowers/plans/` by default.** That directory was removed in #393 — the tool's brand name has no business in the durable doc tree. A `PreToolUse` hook (`.claude/hooks/block-superpowers-path.sh`, wired in `.claude/settings.json`) rejects writes under it, the same way `EnterWorktree` is blocked. Prose in `AGENTS.md` alone did not reliably beat a skill default; the hook is what actually enforces it.

**`docs/plans/done/` is frozen.** Archived plans reproduce past `git commit -m` bodies, `grep` invocations and `**Result: PASS.** Present at <path>:<line>` evidence verbatim. Rewriting a path inside one — even a correct-looking rename — falsifies a record of what was true when the check ran. When a migration renames files, update references everywhere *except* there, and let the stale paths stand.

**So fix the plan's header in the commit that moves it.** A plan's top-of-file `Status:` line
is written while the work is in flight ("verification pending", "kept for rollback"), and it
freezes with whatever it says at the moment of the `git mv`. Rewrite it to the final state in
the same commit; the step evidence below stays as recorded. #1214 archived the #1145 plan with
"verification (step 5) pending" still in its header. Correcting that afterwards needed an
explicit exception, made only to the status line and noted inline (#1056 item 33).

**Live plans quote content destined for other files.** A plan that says "add this row to `docs/SKILL.md`" embeds the row with a relative link target of `skills/foo.md` — correct in `docs/SKILL.md`'s frame, broken in the plan's. Do not "fix" these. `mise run docs-links` excludes `docs/plans/` from markdown-link checking for exactly this reason, while still checking its repo-root-relative `docs/…` paths.

**Run `mise run docs-links` before opening any PR that touches docs.** It resolves five classes of reference: repo-root-relative `docs/….md` paths (including those in `.bst` files, mise tasks, and Containerfile comments — several exist), markdown inline links, backticked repo-relative paths under `elements/ files/ include/ live/ mise/ patches/ quadlet/ scripts/ .github/`, backticked `mise run <task>` names, and `<path>.md § <anchor>` section citations. The last three landed with the #860 rot audit; `.claude/skills/skill-rot-audit/` documents what each one can and cannot prove. It is standalone, not wired into `mise lint`: `lint` is a full `podman build` of the image, and a text check has no business behind a container build.

When citing a section, **delimit the anchor** — `docs/skills/pam.md § *Login auto-unlock is lost to a race*` — so the checker can tell the heading text from the sentence that continues after it. An anchor may be a heading or a `**bold paragraph lead**`; both are cited in this repo and both resolve.

Three categories may go in `docs/.links-ignore`: docs a design doc forward-references but that nobody has written yet; paths belonging to an upstream repo (freedesktop-sdk, dakota, dakota-iso, zirconium-hawaii, bootc) quoted as a source citation; and paths or tasks this repo deliberately cites as *absent* — deleted on purpose, or proposed and never built, where the citation is the record of that decision. Anything else is rot — fix the reference.

**Prefer writing an upstream `docs/…` path as one contiguous `owner/repo/docs/…` token over adding it to `docs/.links-ignore`.** Example: `projectbluefin/common/docs/skills/bazaar.md`, not the repo name in one code span followed by the bare path in another. The path check's negative lookbehind (`mise/tasks/docs-links`) refuses to match `docs/` straight after a `/`, so the qualified form is skipped. The bare form fails the check even when the owning repo is named right next to it. The qualified form also names the owning repo inline, which AGENTS.md § *What the first sweep learned about how rot gets in* asks for. An ignore entry is global: an entry for Bluefin's skill path would mask a future broken reference to a krytis file with the same path. Upstreams share this repo's `docs/skills/` layout, so that collision is likely. Keep `.links-ignore` for references that can't be rewritten, such as quotes and code comments.

## Self-Improvement Loop

Before committing — when you hit a non-obvious pattern, workaround, or convention:

1. Open the relevant `docs/skills/` file (or create one if none exists for the area).
2. Add the entry.
3. Stage it alongside your change.
4. Commit them together.

The skill file update must be in the same commit as the change that produced the learning. A follow-up commit is a failure of the loop.

**Standalone skill updates** (not tied to any element change) still require a branch and PR — never commit directly to `main`. Create a no-issue worktree (`<base>/docs/<slug>`) and open a PR the same as any other change.

See `AGENTS.md` § Self-improvement loop for the full mandate and `/skills-check` for a compliance self-diagnosis.

## Getting a Commit Signature to Show "Verified" on GitHub

**This is enforced, not cosmetic.** Ruleset "Main" carries `required_signatures` with zero bypass actors since 2026-09-03 (#701) — an unverified commit makes the PR unmergeable for everyone, including a maintainer. Check before asking for review:

```bash
gh pr view <n> --json commits --jq '.commits[].oid' \
  | xargs -I{} gh api repos/starlit-os/krytis/commits/{} \
      --jq '[.sha[0:8], (.commit.verification.verified|tostring), .commit.verification.reason] | @tsv'
```

Three things must line up, and a valid local signature proves only the first:

1. The signature verifies locally — `git verify-commit HEAD` prints `Good "git" signature`.
2. The public key is registered on the account **as a Signing Key**, not an Authentication Key (the dropdown at `github.com/settings/ssh/new` defaults to the wrong one).
3. The **committer** email is an address GitHub can map to that account.

### `agent refused operation` is a missed touch window, not a broken setup

An `ED25519-SK` signing key fails like this when the token has not been touched:

```
Couldn't sign message (signer): agent refused operation?
fatal: failed to write commit object
```

With `env -u SSH_AUTH_SOCK` (signing straight from the key file, as AGENTS.md says to), the
same missed touch prints a different and more misleading line, for a key that has no
passphrase:

```
Couldn't sign message: incorrect passphrase supplied to decrypt private key?
fatal: failed to write commit object
```

Seen 2026-11-19 (#1646): three attempts failed this way, one of them in a real pty, and the
retry loop below then signed at once. So this line doesn't mean a missing tty, a PIN problem
or a broken key. Treat it exactly like `agent refused operation`.

Two behaviours make this read as a configuration fault when it isn't. The refusal is
**instant** (2–4 s) once the token has stopped waiting, so it looks like a hard "no" rather
than a timeout; and after one touch the key signs *without* further prompting for a short
window, so an unrelated command run in that window succeeds and the next one fails. Chasing
it as config burns turns: `git config --show-origin --get-all user.signingkey`, a scratch-repo
`git commit -S` probe and `GIT_TRACE=1` all come back clean, because the invocation really is
`ssh-keygen -Y sign -n git -f <key> <buffer>` in both the working and failing cases.

Don't retry by hand — the odds of landing inside the window are poor. Loop, so any touch in
the next two minutes lands the commit:

```bash
for i in $(seq 1 60); do
  git commit -q -F /tmp/msg.txt 2>/dev/null && { echo "signed on attempt $i"; break; }
  sleep 2
done
```

Same shape for `git rebase --continue`. One extra trap there: `git rebase` records the
`--gpg-sign` option in `.git/rebase-merge/gpg_sign_opt` when the rebase *starts*, so a later
`git -c commit.gpgsign=false rebase --continue` still tries to sign. Delete that file to
override. And when a sign fails mid-rebase the changes stay **staged** — `rebase --continue`
then refuses with "changes are staged"; commit them with `git commit -C <original-sha>` to
preserve author and message, then continue.

### Check registration without the `admin:ssh_signing_key` scope

`gh api user/ssh_signing_keys` needs a scope the default `gh` token does not carry, and `gh auth refresh` drags in a device-code flow to get it. Skip both — the per-user list is public and unauthenticated:

```bash
curl -sS https://api.github.com/users/<login>/ssh_signing_keys
```

`[]` means the key is not on that account, whatever the browser appeared to say. Compare the returned `key` field against `cut -d' ' -f1,2 <keyfile>.pub` — GitHub stores type + blob and drops the comment, so a whole-line comparison always reports a spurious mismatch.

If you genuinely need the scope, the device code expires after 15 minutes: do not start `gh auth refresh` until you are ready to authorize immediately, and close any stale `github.com/login/device` tab first. A second run will happily land on the old tab, and authorizing an expired code reports nothing to the waiting terminal — `gh` just keeps polling until the code times out.

### A repo-local `user.email` silently kills the badge

GitHub awards the badge on the committer email. Verify an address is attached to the account rather than assuming:

```bash
gh api repos/<owner>/<repo>/commits/<sha> \
  --jq '"\(.commit.author.email) → \(.author.login // "UNMATCHED")"'
```

`UNMATCHED` means GitHub cannot map that address to any account, so a cryptographically perfect signature still renders **Unverified**. The `<id>+<login>@users.noreply.github.com` form always maps.

Linked worktrees share one `.git/config`, so a single `git config --local --unset user.email` fixes every worktree of the repo at once — confirm `git config --get extensions.worktreeConfig` is unset first, otherwise per-worktree overrides survive it.

The hardware-key enrollment side lives in `docs/skills/fido2.md` § Signing git commits with the same key.

### Locally rebasing a bot-authored branch strips its signature

`auto/track-*` and similar bot branches get their commit created via the `createCommitOnBranch` GraphQL mutation (see `AGENTS.md` § Commit signing) — server-signed, author *and* committer `github-actions[bot]`, verified. If that branch falls behind `main` (a sibling PR merged) and a human brings it up to date with `git rebase origin/main` + force-push instead of a merge, the rebase replays the bot's commit as a *new* object: new parent SHA invalidates the original signature, and the committer identity flips to the local git user. Nothing re-signs the replay automatically, so the pushed tip lands `verified: false, reason: "unsigned"` even though the human's own commits sign fine — and ruleset "Main" (`required_signatures`, no bypass actors) then reports `mergeStateStatus: BLOCKED` while every status check is green and `mergeable: MERGEABLE`. That combination (checks pass, still blocked) is the signature diagnostic:

```bash
gh pr view <n> --json mergeable,mergeStateStatus,statusCheckRollup
gh api repos/starlit-os/krytis/commits/<tip-sha> \
  --jq '{verified: .commit.verification.verified, reason: .commit.verification.reason, committer: .commit.committer.name}'
```

A committer that isn't `github-actions[bot]` on a commit whose message/author still says the bot is the tell that a local rebase touched it. Fix by updating the branch with a merge instead of a rebase (`git merge main` — preserves the bot's signed commit, adds a new human-signed merge commit on top), or by re-running the tracking workflow so `commit-tracking-update.sh` regenerates the commit server-side against current `main`.

### Signing YubiKey not plugged in: commit server-side instead of stalling

`required_signatures` has no bypass, so a commit that cannot be signed cannot be made
at all — `git commit` aborts with `fatal: failed to write commit object`. Distinguish
the cause before doing anything — three produce the same `fatal`, and only one of them is
unfixable locally:

```bash
ssh-add -l                                         # key listed by the agent?
env -u SSH_AUTH_SOCK ssh-keygen -Y sign \
  -f ~/.ssh/id_ed25519_sk_rk_Signing -n git /tmp/probe
```

- `agent refused operation` **plus** `Couldn't sign message: device not found` from the
  direct probe → the token holding the resident credential is physically absent (a
  *different* YubiKey being plugged in still lists fine via the agent, since the agent
  lists key handles, not devices). No local workaround exists.
- `agent refused operation` but the direct probe prompts for presence → an agent is
  refusing a key it can see. Bypass every agent instead of hunting for a better one:
  `env -u SSH_AUTH_SOCK git commit …` makes `ssh-keygen -Y sign` open the token directly,
  which works because `user.signingkey` is a key **file path** — check
  `git config user.signingkey` before relying on it, since a `key::`-style value or a bare
  public key would need the agent.

- `device not found` from a direct `env -u SSH_AUTH_SOCK` sign while `fido2-token -L`
  **does** list the YubiKey, often right after an `invalid format?` failure → the token is
  wedged, not absent. Retries keep failing, and only a physical re-plug clears it. Seen twice
  on melog on 2026-11-20, both times after the key had sat idle for a while; each time the
  first signature after the re-plug worked. Ask the operator to unplug and replug, and don't
  spend more retries before that.

Do not bother retrying against the inner plain agent gcr spawns
(`ps -eo args | grep ssh-agent` → `-a <gcr-base-dir>/.ssh`, note the leading dot). On
2026-09-24 both the gcr proxy at `$SSH_AUTH_SOCK` and that inner agent refused the same
key, 58 s apiece, while direct file signing succeeded in 10 s. Derive the base dir from
`$SSH_AUTH_SOCK` if you do look — it is `/run/user/<uid>/gcr`, and the uid is not always
`1000` (it was `60339` on that host).

**A third cause, and the common one: nobody touched the key.** `Confirm user presence for
key …` prints, ~29 s pass, and it fails with `Couldn't sign message: incorrect passphrase
supplied to decrypt private key?` — which has nothing to do with a passphrase. That is
simply how OpenSSH reports an `sk` key's presence timeout. If the operator is away from the
token, every retry costs another 29 s and looks like a new fault each time.

The tell is the **fixed ~29 s** plus passphrase wording on a key that has no passphrase. An
agent refusal says `agent refused operation`; an absent token says `device not found`. A
timeout says neither — it says "passphrase", and means "ask the human to touch".

*Do not repeat the mis-diagnosis this entry originally carried.* On 2026-09-24 one attempt
was retried under a PTY, succeeded, and the PTY was written up here as the fix. It was not:
the next PTY-allocated commit failed identically at 29 s. The confound was the operator —
the successes were the two attempts they happened to be at the key for. One success after
one change is not a cause; before recording a fix, re-run the *failing* configuration and
confirm it still fails.

**`createCommitOnBranch` cannot carry a file mode.** The mutation's `FileAddition` has
`path` and `contents` and nothing else, so a new file lands `100644`. That makes the
server-side escape unusable for anything under `mise/tasks/` — mise will not run a
non-executable file task — and for any new hook or script. Found while landing #936, whose
new `mise/tasks/qemu-image-update` had to come from a real `git commit` (mode `100755`)
rather than the mutation. For a docs- or config-only change the mutation is still fine.

For the first case, `createCommitOnBranch` is not bot-only: GitHub signs **any** commit it
creates through that mutation, so a human with an authenticated `gh` can land a verified
commit with no key present. Unlike `scripts/commit-tracking-update.sh` — which resets the
branch to `main` first and is therefore wrong for a feature branch — pass the branch's own
tip as `expectedHeadOid` and only the changed files as `additions` (base64 `contents`,
full post-change file, not a diff):

```bash
gh api graphql -f query='mutation($repo:String!,$branch:String!,$oid:GitObjectID!,
    $headline:String!,$body:String!,$additions:[FileAddition!]!){
  createCommitOnBranch(input:{branch:{repositoryNameWithOwner:$repo,branchName:$branch},
    message:{headline:$headline,body:$body}, expectedHeadOid:$oid,
    fileChanges:{additions:$additions}}){commit{oid url}}}' ...
git fetch origin <branch> && git reset --hard FETCH_HEAD
```

The local reset afterwards is mandatory — the commit exists only on the remote until then,
and the still-dirty worktree will otherwise be re-committed as a duplicate. Author/committer
are the `gh` token's account (`Lily`, `verified: true`, reason `valid`), *not*
`github-actions[bot]`, so this does not muddy the bot-commit conventions above. Verified on
`c83b6c7` (PR #785).

### Re-signing a commit that was already pushed unsigned

The other outcome of an absent key: the commit was made with signing off
(`-c commit.gpgsign=false`, the escape hatch for "I'm afk, key is away") and pushed, so the
PR sits `mergeStateStatus: BLOCKED` with `verified: false, reason: "unsigned"` while every
check is green. Once the key is back, re-sign in place — do **not** re-do the work:

```bash
git commit --amend --no-edit -S          # one touch; author and message untouched
git rev-parse <old-sha>^{tree} <new-sha>^{tree}   # MUST print the same tree twice
git push --force-with-lease=refs/heads/<branch>:<old-sha> origin <branch>
```

`--amend` rewrites the committer (name, email, date) but preserves the **author**, which is
what keeps a Renovate commit attributed to `renovate[bot]` after a human amends it — see
`docs/skills/renovate.md`. Spell `--force-with-lease` with the explicit `<ref>:<old-sha>`
form: the bare flag compares against a remote-tracking ref that a stale `git fetch` can
make meaningless.

Comparing tree SHAs rather than `git diff` is the cheap proof that re-signing changed
nothing — `git diff` between the two also prints empty for a genuinely reordered or
partially-staged amend. Required checks re-run from scratch on the force-push even though
the tree is identical, so `BLOCKED` immediately afterward means "queued", not "failed";
re-check with `gh pr view <n> --json mergeStateStatus,statusCheckRollup`.

Applied on PR #902 (`2dcefe9` unsigned → `75a6267` `verified: true, reason: "valid"`).

**The unsigned commit is not always the tip, and not always yours from this machine.** A
commit made in a remote agent session (claude.ai/code — it leaves a `Claude-Session:`
trailer) is pushed with no access to the FIDO2 key, so it lands unsigned even though its
author is you. If others were then stacked on top of it, `--amend` cannot reach it; replay
everything from its parent instead, signing each commit (one touch per commit):

```bash
git rebase --force-rebase --gpg-sign <parent-of-first-unsigned>
git rev-parse <old-tip>^{tree} <new-tip>^{tree}   # MUST print the same tree twice
git push --force-with-lease=<branch>:<old-tip>
```

`--force-rebase` is load-bearing: without it, a rebase onto the commit's own parent is a
no-op ("up to date") and nothing is re-signed. Commits *below* that parent keep their SHAs
and signatures. Applied on PR #1109: `54378f1` (unsigned, from a remote session) and the
signed `9c05a06` above it → `9aca936`, `f612cea`, all three `verified: true`; trees
identical at both rewritten commits.

**GitHub's "Update branch → Update with rebase" produces the same unsigned state, on any
PR, not just stacks.** The button rewrites the PR's commits server-side without a
signature. On #1101 it turned signed `b040dc1` into unsigned `055f002`, and the PR then sat
on "Checking for the ability to merge automatically" (`mergeable: null`) with green
checks. Don't use it. Rebase locally, or re-sign what it produced with the recipe above
(`055f002` → `ce532ab`, identical tree `d546019`).

**Don't close and reopen to un-stick mergeability.** GitHub refuses to reopen a PR whose
branch was force-pushed after it was closed ("state cannot be changed. The … branch was
force-pushed or recreated"), and re-signing *is* a force-push. #1101 ended up replaced by
#1102. Re-sign and push first; mergeability recomputes on the push.
