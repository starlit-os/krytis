# AGENTS.md

Krytis is a [BuildStream 2](https://buildstream.build/) project producing a bootc OCI desktop image built on [Freedesktop SDK](https://gitlab.com/freedesktop-sdk/freedesktop-sdk). No RPMs. No dnf. No container package overlays. BST elements only.

Stack: **Umbriel** (Wayland compositor) + **greetd** + **noctalia-greeter** + **bootc**.

Load **[docs/SKILL.md](docs/SKILL.md)** for the full reference skill tree. Only load docs relevant to your task.

---

## The Self-Improvement Loop

> **This is the core operating model. Read it.**

Every agent session produces two outputs:
1. **The work** — the PR, fix, or improvement.
2. **The learning** — what you discovered that a future agent should know.

Output 1 without Output 2 leaves the system no smarter. **The loop only compounds if agents write back.**

```
Agent works on task
  └─ discovers pattern / workaround / convention
       └─ writes it to the relevant skill file in docs/skills/
            └─ commits in the same PR
                 └─ next agent starts smarter
                      └─ loop
```

### Skill-improvement mandate

The skill file update is part of the implementation — not a post-task step. Update `docs/skills/` **before you commit**, not after you open the PR. A learning committed as a follow-up is a failure of the loop.

**When you hit a non-obvious pattern, workaround, or convention — before your next commit:**

1. Open the relevant `docs/skills/` file (or create one).
2. Add the entry.
3. Stage it alongside your change.
4. Commit them together.

**Cross-repo exception.** Some work spans two repositories — most commonly a patch carried on a component fork (e.g. `kitten-lily/noctalia`) paired with its skill entry in this repo's `docs/skills/` tree. A single commit cannot span two repos, so "commit them together" is impossible there. It is satisfied instead when **both** hold:

- The skill entry lands in the paired PR (the two PRs are opened/updated in the same work session), and
- The code commit message references the skill entry, or the skill commit references the code commit SHA — so the pairing is traceable.

This substitution counts as same-commit compliance for item 3 of the skills check (`.claude/commands/skills-check.md`); it does **not** relax the rule for changes that are wholly within one repo.

**Before opening a PR — confirm:**

- [ ] Did I discover any workaround, non-obvious pattern, or convention?
- [ ] Is the relevant `docs/skills/` file updated and in this PR's commits?
- [ ] If no skill file exists for this area, did I create one?

### Self-diagnosis

When the user asks for a **skills check** (or runs `/skills-check` in Claude Code), follow `.claude/commands/skills-check.md`. It checks worktree naming, skill-file updates and their commit timing, and memory against skill files, and asks for a root cause for every failure.

### What counts as a learning worth writing back

Write it:
- A workaround for an upstream bug (include component + issue link)
- A non-obvious pattern required for correctness
- A convention that isn't obvious from the code
- Something you had to discover by trial and error

Don't write it:
- One-off task notes ("use commit message X for this PR")
- Obvious things any developer would know
- Ephemeral state ("currently broken, fix pending")

### Skill files rot too — prune, don't just append

The loop above describes writing lessons *in*. It does not stop growth from becoming its
own problem. An agent adding an entry should periodically check whether the section it's
touching, or a neighboring one, has drifted from what the code/workflow actually does
today, and fix or cut it in the same pass rather than only ever appending. A skill file
that only grows is heading toward the same rewrite dakota needed (`docs/skills/dakota.md`).

**Run the sweep with the `skill-rot-audit` skill** (`.claude/skills/skill-rot-audit/`),
which carries the procedure: what to sample, the **wrong / unreachable / stale-status**
classification, and the "mechanism gone but the lesson moved → re-scope, don't delete"
case. `mise run docs-links` is its mechanical half. Before a docs change that corrects a
previously documented fact, read `.claude/skills/skill-rot-audit/SKILL.md` § How rot gets in.

Two of its rules apply to every docs or issue edit:

- Any sentence stating the status of an issue or PR in another repository (open, unmerged, unreleased, no activity, nothing in flight) **links it and says "as of YYYY-MM-DD"**. An undated status reads as current forever; a dated one shows its age.
- When a PR changes a fact, grep the **open** krytis issues for it as well as `docs/` (`gh issue list --state open --search '<term> in:body'`), and edit the bodies that state the old version in the same work session.

---

## Mandatory Gates

Non-compliance = automatic rejection.

**Read-First:** Read `README.md`, `AGENTS.md`, and `docs/SKILL.md` before modifying anything. Do not assume project structure or patterns.

**Assume the user knows the system:** Default to assuming the human knows krytis and the machine they're currently on — whether that machine is actually running krytis or something else. A static grep of this repo's `.bst` files is not proof of what's on a live system: transitive dependencies (see `docs/skills/bst.md`) and out-of-repo builds both produce real gaps between "what the source says" and "what's installed." Before contradicting a user's claim about running-system state, verify against the live system itself (`systemctl`, `busctl`, `/usr/manifest.json` SBOM, binaries on disk) — not just the dependency graph in this checkout.

**Read repo state from `origin`, not the local checkout:** A question about the repo as it is now (an element's `ref:`, a junction pin, `.grype.yaml`, a task, a workflow, a doc) is a question about `origin/main`. The human's checkout may be days or hundreds of commits behind. Before answering, or before checking an issue's trigger condition, run `git fetch origin` and read with `git show origin/main:<path>` or `git grep <pattern> origin/main -- <paths>`. Then run `git rev-list --count HEAD..origin/main`. If the checkout is behind, **say so with the count**. When you start new work and the checkout is on `main` with no uncommitted changes, **pull it** with `git pull --ff-only origin main` without asking, and report how many commits it moved. Name the remote and branch: a bare `git pull` follows whatever upstream the branch has configured. In every other case ask before pulling: the checkout is on another branch, has uncommitted changes, has diverged so a fast-forward fails, or an incoming commit adds a path that exists locally as an ignored file (`git diff --name-only --diff-filter=A HEAD origin/main` against `git ls-files --others --ignored --exclude-standard`), because git overwrites ignored files without warning. Never `merge`, `reset`, `stash` or force anything to make a pull go through, because the checkout may hold uncommitted or unpushed work. On 2026-11-02 an agent reported #500's fdsdk pin as `26.08.2` from a `main` checkout 170 commits behind. `origin/main` had been on `26.08.4` since `da1ffdc`, which had already fired the issue's re-trace trigger.

**Operator accountability:** The human deploying the agent is responsible for all decisions.

**Verification:** Every PR that changes the image must confirm `mise lint` passed and the image booted. Use `mise boot-test` for automated pass/fail. No WIP PRs. `mise run build` already ends with `mise run lint` plus the image gates, so running it satisfies this gate on its own (the chain: `docs/skills/mise.md` § Standard build workflow). On the laptop, prefer `mise run remote-build` (`docs/skills/mise.md` § Building on melog: `mise run remote-build`).

**A PR that changes nothing on the image doesn't need `mise run build` or `boot-test`.** Don't run them for it. Verify what the diff does change instead, and say in the PR body why the image gates don't apply. How to decide, and the exception for changes to the build or boot pipeline itself: `docs/skills/workflow.md` § Skip `mise lint`/`boot-test` When the Diff Can't Touch the Image. Read it before skipping.

**Sudo and commit signing are not blockers:** a failed `sudo -n true` ("interactive authentication is required") does not mean you can't run `generate-disk`, `boot-test` or other root steps. Run the command in a **pty** and the human enters the FIDO2 PIN and touches the key at the prompt. Commits need less: `env -u SSH_AUTH_SOCK git commit` asks only for a key touch, with no PIN, so run it directly. It needs no pty or visible tab. The human has about 29 s to touch the key (`docs/skills/workflow.md` § `agent refused operation` is a missed touch window, not a broken setup). Never hand these steps to the human, and never fall back to a stale `--reuse-disk` image for that reason. See `docs/skills/mise.md` § Agents can run the sudo steps: use a pty. An agent running inside an Axel thread can't use its own shell for this; `AXEL.md` § Root steps run in a Rex pane, not in the agent's shell has the method.

**Mise task integrity:** All maintenance tasks must be `mise` tasks. No loose shell commands. If a task isn't covered by an existing task, add one alongside your change. Every agent action must be replicable by a human via `mise <task>`. Do not rename existing tasks without explicit human approval.

**Update path gate:** Before opening a PR that adds a new element, confirm it has an update path: (a) a tracked `git_repo`, (b) a `tarball-update` row or a bespoke `<name>-update` task, each with its CI job, or (c) `kind: anitya` in the `track` matrix. The options in full: `docs/skills/bst.md` § Update path gate options. `mise run update-path-check` (run by `checks.yml`) enforces the gate across the whole tree (#1621).

A new top-level element also needs its row in `docs/design/image-inventory.md`: run `mise run image-inventory --write`, then fill in the empty description cell. CI's Static gates (`image-inventory --check`) fail until that's done. #1650 went red on exactly this, because the gate list above didn't mention it.

**Agents MUST NOT push directly to `main`.** All changes via PR from a feature branch.

---

## Worktree & Branch Policy

Always create a worktree and branch before starting work. Exception: explicit instruction to work on an existing branch or directly on `main`.

Create both together, from a freshly fetched `origin/main` rather than whatever the local checkout's `HEAD` is:

```shell
git fetch origin
git worktree add -b <branch> <worktree-path> origin/main
```

### Worktree base

Resolved in order — use the first that exists, or create the third:

1. `<repo-root>/.worktrees/`
2. `<parent-dir>/<repo-name>.worktrees/` (e.g. `krytis.worktrees/` — already the family convention)
3. Fall back: create `<parent-dir>/<repo-name>.worktrees/`

### Worktree path

**Before constructing the path:** run `gh issue view <number>` and read the `parent:` field. A non-empty `parent:` requires the nested form — use the parent issue number, not the child's.

| Scenario | Path |
|---|---|
| Issue (top-level) | `<base>/<cc-type>/gh<number>-<slug>` |
| Issue with parent issue | `<base>/gh<parent-number>/<number>-<slug>` |
| No issue | `<base>/<branch-name>` |

`<cc-type>` is the Conventional Commits type that best describes the work: `fix`, `feat`, `ci`, `chore`, `docs`, `refactor`, etc.

Platform prefix (`gh` = GitHub, `gl` = GitLab, `bb` = Bitbucket) appears in two places: the leaf name of top-level issues (`gh<number>-<slug>`) and the parent grouping directory (`gh<parent-number>/`). It does **not** appear on the leaf name of issues that have a parent.

### Branch name

Mirrors the worktree leaf name, **without** the type prefix directory:

| Scenario | Branch |
|---|---|
| Issue (top-level) | `<number>-<slug>` (e.g. `42-fix-composefs-boot-failure`) |
| Issue with parent | `<number>-<slug>` — flat, no parent encoding in the branch name |
| No issue | descriptive name following Conventional Commits style (e.g. `feat/add-greetd-service`) |

### Issue title convention

Issue titles must be **short imperative phrases of ≤ 5 words**. Applies to both agents and humans.

Good: `Fix composefs boot failure` · `Add greetd service` · `Update mise to 2.1`

Bad: `The composefs boot is broken and needs to be fixed` (too long) · `feat: add greetd` (conventional-commit prefixes belong in commits, not issue titles)

### Effort label

Every new issue gets **exactly one** `effort:XS`/`S`/`M`/`L` label at filing (umbrellas get `tracking` instead), plus one comment saying what the work is, what blocks it and the next step. Effort is hands-on work once unblocked; gates and upstream waits go in the comment, not the size. Rules and sizes: `docs/skills/github-projects.md` § Effort labels.

### Slug derivation

Issue title → lowercase → spaces and non-alphanumeric chars → hyphens → consecutive hyphens collapsed → leading/trailing hyphens stripped. The ≤ 5-word title constraint means no truncation is needed.

Example: `Fix composefs boot failure` → `fix-composefs-boot-failure`

Worktrees are not automatically deleted — prune manually after merge or abandonment.

**Merge strategy is merge-commit-only** (#697), so ancestry checks work for anything merged since 2026-09-02 (`docs/skills/workflow.md` § Merge Strategy Is Merge-Commit-Only). **Stacked PRs** must be linked as a native GitHub stack with `gh stack link`, and never rebased with GitHub's "Rebase stack" button, whose commits are unsigned (`docs/skills/workflow.md` § Stacked PRs).

---

## Plan & Design Docs

Two directories, split by lifecycle. Pick by asking whether the document is a **living reference** or a **spent work order**.

| Directory | Naming | Contents |
|---|---|---|
| `docs/design/` | `<topic>.md` — no date | Architecture, rationale, deferred work. Edited in place as reality changes. Cited from skills, code comments, and other docs. |
| `docs/plans/` | `YYYY-MM-DD-<slug>.md` | Step-by-step execution plans with checkboxes, scoped to an issue. Obsolete once the work merges. |
| `docs/plans/done/` | `YYYY-MM-DD-<slug>.md` | Completed or superseded plans. Kept for the verification evidence they carry. |

**Decision rule:** will someone read this in six months to learn *why the system is the way it is*? → `docs/design/`. Is it a checklist that stops mattering once merged? → `docs/plans/`.

**Archive on merge.** When a plan's work lands, `git mv docs/plans/<file> docs/plans/done/` in the same PR. Do not leave spent checklists in the live directory.

**`docs/plans/done/` is frozen.** Archived plans quote past commands, commit messages, and `Result: PASS` evidence verbatim. Never rewrite paths or content inside them — doing so falsifies the record. `mise run docs-links` skips the directory for this reason.

**The `writing-plans` skill defaults to `docs/superpowers/plans/`. That path does not exist in this repo** — emit to `docs/plans/YYYY-MM-DD-<slug>.md` instead. A `PreToolUse` hook in `.claude/settings.json` blocks writes under `docs/superpowers/`.

**Before opening a PR that touches docs, run `mise run docs-links`.** It fails on any `docs/…` path reference that no longer resolves.

---

## Human Decision Points — Stop and Ask

Agents implement autonomously **except** at these gates. Stop and request human input:

| Gate | When |
|---|---|
| **Design Gate** | Architecture changes, new subsystem design, behavioral changes visible to users |
| **Security Gate** | Auth, signing, supply chain, secrets handling |
| **Breakage Gate** | Changes that affect the boot path, PAM stack, greeter session, or OCI assembly |
| **Merge Gate** | Final PR approval and merge — always human |
| **Upstream Gate** | Any interaction with a repository this project does not own — see below |
| **Toolchain Gate** | A build is about to compile freedesktop-sdk's toolchain (`bootstrap/*`, `components/llvm.bst`, `components/rust.bst`). This usually means the local or remote cache is unavailable, not that a rebuild is needed. Stop it and ask. See `docs/skills/mise.md` § Standard build workflow |

When in doubt, open a draft PR with your implementation and ask explicitly.

### Third-party repositories

**Agents MUST NOT open pull requests, issues, or comments against repositories outside
`starlit-os/` and `kitten-lily/` without an explicit instruction naming that action.**

"Fix it in <component>" is not such an instruction, even when the component lives
upstream and the fix is correct. Publishing to someone else's project speaks for the
maintainer in public, on their reputation, and it is theirs to decide — including the
timing, the framing, and whether to carry the change downstream instead.

What an agent may do unprompted:

- Fork, branch, implement, and test the change on the fork.
- Report that a fix exists, where it lives, and how it was verified.
- Propose opening the PR, and wait.

A finished branch on a fork loses nothing by waiting for a yes. An unwanted PR cannot
be unsent.

---

## Verification — Implement and Verify; Humans Approve and Merge

Do not request review without evidence. Before opening a PR for review:

- Link to a CI run, workflow run, or test output that exercises your change.
- If no automated test exists, describe how you manually verified the change.
- Skill file update must be committed in the same PR (not a follow-up).

### After opening a PR: watch it until it's green or you hit the cap

Opening the PR is not the end of the task. Keep watching it until every check passes and
every review comment is handled. Then report it ready to merge. If you hit the cap first,
stop and report.

- **What to watch:** every CI check, and the review comments. Codacy's static analysis
  re-runs a few minutes after each push, so wait for it too, rather than reporting green
  the moment CI passes. Its AI Reviewer reviews on its own only once, when the PR opens.
- **Re-request the AI Reviewer** with `mise run codacy-review <pr>` after a round that
  fixed a `HIGH RISK` finding (or anything higher), then handle what the new pass finds.
  Findings of MEDIUM and below, and a HIGH disproved with evidence, don't call for a new
  pass. Stop at five passes, or sooner when passes only find narrower edge cases of what
  earlier ones covered. The full rule, which wins if this summary disagrees:
  `docs/skills/codacy.md` § Re-requesting the AI Reviewer.
- **What "handled" means:** fix a valid comment, or reply saying why you declined it, then
  resolve the thread. Follow the PR Comment Policy below for your own comments.
- **How to wait:** use `gh pr checks <n> --watch` or a background wait that tells you when
  it finishes (`gh event listen --resource <pr-url> …`, or the agent harness's own monitor). Don't
  re-run sleep-and-poll loops.
- **The cap: five rounds of fixes.** One round is a pushed commit that responds to
  failing checks or comments, plus the AI Reviewer pass it triggers, if any. After the
  fifth round, if anything is still red or new comments keep arriving, stop. Report what is still open and what you tried. Stop early,
  without spending a round, when a failure isn't caused by the PR: a runner or GitHub
  outage, a flaky test that fails the same way on `main`, or a reviewer that needs a
  human to re-request it. Say which one it was.
- **Merging stays with the human** (Merge Gate), even when everything is green.

---

## Development Standards

### Commit format

[Conventional Commits](https://www.conventionalcommits.org/): `<type>(<scope>): <description>`

Common types: `feat` `fix` `docs` `ci` `refactor` `chore` `build`

Subject line: soft max 72 characters.

### Commit signing (enforced)

Ruleset "Main" carries `required_signatures` with **no bypass actors** (#701) — every commit reaching `main` must verify, human or bot. Nothing merges otherwise. A second ruleset, "Code owners", requires a code owner's review outside `elements/` and does have bypass actors (the admin role and Renovate). It is separate so that its bypass can't reach the signature rule (#2168, `docs/skills/workflow.md` § Code-owner review gates CI secrets).

- **Humans:** run `mise run fido2:enroll-signing` once per dev machine (#678); it sets `gpg.format=ssh`, `commit.gpgsign=true` and registers the FIDO2 resident key. If a commit lands "Unverified", the cause is almost always a repo-local `user.email` GitHub cannot map to the account — see `docs/skills/workflow.md` § Getting a Commit Signature to Show "Verified" on GitHub.
- **`renovate[bot]`:** `platformCommit: "enabled"` in `.github/renovate.json5` (#698) routes commits through the GitHub API, which signs them server-side.
- **`github-actions[bot]`:** has no key to enroll — `scripts/commit-tracking-update.sh` creates commits via the `createCommitOnBranch` GraphQL mutation instead of `git commit`/`git push` (#699). Any new workflow that writes to a branch must call that script, not raw git.

### AI attribution

```
feat(greetd): update to 0.10.4

Closes #NNN

Assisted-by: Claude Sonnet 4.6
```

### SHA pinning (CI actions)

All `uses:` references to external GitHub Actions must be pinned to a full commit SHA with a version comment. Never use floating tags.

---

## PR Comment Policy

**One comment per PR event, max.** Combine all findings into a single comment. Never post a follow-up comment for a new observation — edit the existing one instead.

**Never duplicate GitHub UI state.** Do not post CI pass/fail summaries or approval counts — GitHub already surfaces these.

**When in doubt, don't post.** If the only thing to report is "tests pass", post nothing.
