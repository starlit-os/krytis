---
name: upstream-lessons
description: Sync the dakota, zirconium-hawaii and dakota-iso upstream repos, mine the commits/docs/AI-guidance that changed since the last check, and turn anything applicable into docs/skills/ or AGENTS.md updates for krytis. Use whenever the user asks to sync upstreams, check dakota, zirconium-hawaii or dakota-iso for lessons, mine upstream, "run the upstream check", or references docs/upstreams.yml or GitHub issue #141. Also the right tool if the user just says something like "see what's new in dakota" or "has zirconium-hawaii changed anything we should steal".
---

# Upstream Lessons

Krytis shares its foundation (Freedesktop SDK, BST, bootc, greetd) with two upstream
projects — `dakota` (projectbluefin/dakota) and `zirconium-hawaii`
(zirconium-dev/zirconium-hawaii) — and forked its live-ISO pipeline out of a third,
`dakota-iso` (projectbluefin/dakota-iso, tracked since #841). All three regularly solve
problems krytis will hit too — a workaround for an FDSDK quirk, a BST element gotcha, a
convention that isn't obvious until you've been burned by it. This skill is how those
lessons get pulled into krytis's `docs/skills/` instead of being independently
rediscovered later.

The tracking state lives in `docs/upstreams.yml` — one entry per repo, recording the
upstream, which local branch to follow, and `last_checked_sha`: the upstream commit that
was HEAD the last time this skill finished mining it. Read that file first; it's the
source of truth for what "new" means on this run.

## Workflow

### 1. Sync

Run `mise upstream-sync` (optionally `mise upstream-sync <name>` for just one repo) to
fetch and fast-forward the local checkout from upstream and report the commit range since
`last_checked_sha`. No push is involved — `origin` in the local checkout points directly
to the upstream repo.

If you want to preview without syncing, `mise upstream-sync --check` fetches and reports
the pending range without updating the local checkout.

The cadence is **every two weeks, or sooner at 50 unmined commits** (#304). Each repo's
output line shows how long ago it was last mined. A repo with new commits is flagged `DUE`
when its last pass is 14 or more days old or its range is 50 or more commits, and the `DUE` line says
which. Mine the `DUE` repos; mining a non-due repo early is fine, but not required. See
`docs/skills/upstream-sync.md` § Cadence.

### 2. Bootstrap case

If a repo has no prior state to diff against — this is the very first run, or
`last_checked_sha` is missing — there's nothing to mine yet. Just record the current HEAD
into `docs/upstreams.yml` as the baseline and say so. Mining starts from the *next* run.
Don't invent lessons from the entire history on a bootstrap pass; that's a firehose, not a
diff.

### 3. Mine the range

For each repo with a nonempty `last_checked_sha..HEAD`:

- `git -C <sibling-dir>/<repo> log <old>..<new> --oneline` for the full commit list.
- Triage by relevance to krytis: BST element patterns, mesa/GPU config, greetd or
  compositor (wlroots; zirconium-hawaii's niri lessons only where they generalise) behavior, bootc/composefs, PAM, environment/systemd
  quirks, CI conventions. Read `git show` on anything that looks substantive rather than
  guessing from the subject line — the interesting part of a fix is usually in the diff or
  commit body, not the title.
- Also diff the repo's own guidance files over that range — `AGENTS.md`, `CLAUDE.md`,
  `README.md`, and anything under a `docs/` or `skills/`-shaped directory. These are
  *already-distilled* lessons from that project's own agents; they're often higher
  signal than raw commits and easy to miss if you only look at `git log`.

Sort every commit worth a second look into three buckets, not two:

- **Accept-candidate** — non-obvious, and krytis's current architecture can hit it today
  (a workaround for an upstream bug, a convention you'd only learn by getting bitten, a
  pattern not inferable from reading the code cold). Goes to step 4's proposal list.
- **Deferred** — the lesson itself is genuinely good (same bar as accept-candidate: not
  obvious, not a routine bump) but doesn't apply to krytis *yet* because krytis lacks the
  subsystem it addresses — e.g. an NVIDIA-variant fix when krytis has no NVIDIA element, a
  gaming-variant/aarch64/remote-execution pattern krytis doesn't build, a merge-queue
  convention krytis's human-approved squash-merge flow doesn't use. Don't write these into
  `docs/skills/` or `AGENTS.md`, and don't file them onto
  [issue #479](https://github.com/starlit-os/krytis/issues/479) ("Track deferred upstream
  lessons") automatically either — they're proposals for step 4, same as accept-candidates,
  not a foregone conclusion. Carry source commit SHA + repo, a one-or-two-sentence summary,
  and the krytis precondition that would make it relevant (e.g. "krytis ships an NVIDIA
  variant") into the presentation step.
- **Rejected outright** — routine version bumps, formatting, one-off project-specific
  fixes with no transferable idea, or something krytis already handles (verify against the
  current `docs/skills/` file and element tree before assuming it's new — krytis may have
  already solved it, sometimes with a different approach worth noting as such). Leave
  these out of both lists entirely; don't pad either one.

### 4. Present candidates, don't just apply them

List every accept-candidate in the conversation: source commit SHA (or file), a
one-or-two-sentence summary, and which krytis file it belongs in — usually the matching
`docs/skills/<repo-name>.md` — `dakota.md`, `zirconium-hawaii.md` and `dakota-iso.md` all
already exist and show the shape to follow — but route
genuinely cross-cutting workflow/process lessons to `AGENTS.md` instead. Ask the user which
to accept. This mirrors issue #141's design — human judgment decides what's worth carrying
forward, this skill just makes the candidates cheap to review.

Always also present the deferred list from step 3 in the same message, as its own section
— even when empty, say so explicitly rather than omitting the section — and explicitly ask
the user which deferred items to file onto issue #479 (a checklist entry per item: source
SHA + repo, summary, precondition). Don't assume "all of them" or "none of them" — the user
may want a subset (e.g. skipping one that's lower-priority or already covered elsewhere).
File only what they approve. This is what lets the human decide "not yet" versus "actually,
do this one" versus "not worth tracking at all" without re-mining the range later; it is
also not an invitation to write anything back into `docs/skills/`/`AGENTS.md` for a
deferred item unless the user explicitly promotes it to an accept-candidate instead.

If issue #479 already has an open item whose precondition just became true (e.g. krytis
gained the subsystem it was waiting on), say so explicitly and ask whether to promote it to
an accept-candidate this run — don't silently leave it deferred forever.

Only write the accepted ones. Match the target file's existing structure (headings,
tables, code blocks) rather than appending a flat log of commits.

### 5. Advance the ref and commit together

Update `docs/upstreams.yml` for every repo you synced — `last_checked_sha` to the new HEAD,
`last_checked_date` to today — regardless of how many lessons were accepted. "Checked and
found nothing worth porting" is still a completed check; the ref should move so the next
run doesn't re-mine the same commits.

Commit the skill-file edits and the `upstreams.yml` update together, in the same commit —
this *is* the self-improvement-loop mandate from `AGENTS.md`: the learning and the record
of having looked land as one unit, not a follow-up.

### 6. Pay down what this run just added

Mining is **append**-shaped by construction: step 5 writes accepted lessons into
`docs/skills/` and moves `last_checked_sha` forward. Nothing in the loop ever re-reads the
older sections of the file being appended to, which is exactly how a skill file grows past
the point where anyone rereads it — dakota reached 5385 lines of CI documentation, stale in
places and contradicted by the workflow YAML in others, before needing an emergency prune
to ~450 lines (see `docs/skills/dakota.md`, and `AGENTS.md` § Skill files rot too).

So close every run that wrote anything by running a rot pass over **the files this run
appended to** — not the whole tree, and not as a separate follow-up PR. Use the
`skill-rot-audit` skill (`.claude/skills/skill-rot-audit/`): sample the claims in those
files that name a concrete artifact (path, mise task, flag, `#USAGE` default, config key),
check each against the tree, and classify **wrong / unreachable / stale-status**. Fold any
fix into the same commit as the lessons, which is where it belongs — the mining run created
the growth, so the mining run pays for it.

If the run accepted nothing, there is nothing to pay down; skip this step and say so.

### 7. PR, don't merge

Follow `AGENTS.md`'s worktree/branch policy for the commit (this is "no issue" maintenance
work unless the user ties a specific run to a GitHub issue — branch name like
`chore/sync-upstream-lessons-<date>`). Open a PR summarizing what was accepted, what was
deferred (and the precondition that would revisit it, linking issue #479), what was
rejected outright and why, and the new tracked SHAs. For each mined repo, state which
trigger made it due (`14 days`, `50 commits`, or `not due, mined early`), copied from the
`DUE` line. If the count trigger has fired more often than the time one over recent
mining PRs, say so in the PR: that is the signal to revisit the cadence
(`docs/skills/upstream-sync.md` § Cadence). Check off any issue #479 item promoted
to accepted this run. Merging is the human's call per the Merge Gate — don't merge it
yourself even if CI is green.

## Reference

See `docs/skills/upstream-sync.md` for the `docs/upstreams.yml` schema and the
`mise upstream-sync` task's behavior in more detail.
