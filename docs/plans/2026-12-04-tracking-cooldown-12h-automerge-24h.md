# Tracking cooldown 12h, auto-merge at 24h Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tracking PRs (`auto/track-*`) leave draft 12h after their update is first seen. They merge themselves 24h after first sighting, if CI is green and nobody has merged them by then.

**Architecture:** `scripts/tracking-cooldown.sh` keeps deciding what each branch carries. Its window drops from 86400s to 43200s, and it records a new `Tracking-Merge-At` trailer.

The merge happens in a new `scripts/tracking-merge.sh`. `tracking-cooldown.sh` calls it **before** the hold/replace decision, whenever the open PR's head is past `Merge-At`. A due update therefore gets its merge chance before a cooled successor can replace it. The merge also runs before this run edits the PR, so a body edit or a ready-mark made in this run can't restart CI under a merge decision.

After a merge, the cooldown state says so. `commit-tracking-update.sh` and `tracking-pr.sh` then do nothing for that branch. The next hourly run proposes the successor, and it keeps its own First-Seen through the merged head's `Next-*` trailers.

**Tech Stack:** bash, `gh`, `jq`, GitHub Actions.

**Spec:** the owner's request on 2026-12-04 ("change tracking branch cooldown to 12 hours and auto-merge after 24") and the owner's decisions on 2026-12-05 (bottom of this file). entrapta's review of the first draft found four issues, all addressed here. Today's behaviour is described in `docs/skills/bst.md` § Tracking cooldown: 24h per update.

## Global Constraints

- **Ready (out of draft)** at First-Seen + 12h (`TRACKING_COOLDOWN_SECONDS`, default `43200`).
- **Auto-merge** from First-Seen + 24h (`TRACKING_MERGE_AFTER_SECONDS`, default `86400`). The clock is per update content, like `Ready-At`.
- **First-party (exempt) updates** are ready immediately and auto-merge as soon as CI is green: `Merge-At` = First-Seen.
- **Opt-out.** `TRACKING_AUTOMERGE: "false"` in the job-level `env:` of `track-linux-cachyos`, `track-core-junctions`, `track-microsoft-dbx` and `track-installer-bundle`, and no other jobs.
- **Merge gate.** `CI passed` must be `pass`, and every other check on the head must be `pass` or `skipping`. `CI passed` (`scripts/ci-rollup.sh`) already waits for every pull_request workflow, including `Build changed elements`. That workflow concludes skipped only when its planner found no targets. Its planner failing, or its build failing, fails the rollup. The broader filter covers external checks (CodeQL, Codacy). `Proof` is legitimately `skipping` on live tracking PRs (#1899).
- **Merge command:** `gh pr merge <n> --merge --match-head-commit <sha>`, with the tracking App token the job already holds. Merge commits only, because the ruleset allows only `merge`.
- **The PR note holds only stable policy and dates:** `Ready-At`, `Merge-At`, and whether the job is opted out. Transient blockers go to the workflow log, never the PR body. Every body change is an `edited` event that re-runs `checks.yml` and `ci-passed.yml`.
- **Docs in the same commit.** Each task's commit carries its own `docs/skills/bst.md` edit (AGENTS.md § Skill-improvement mandate).
- **Merge Gate sign-off.** The owner's request is the Merge Gate sign-off for auto-merging tracking PRs. Renovate already auto-merges under the same ruleset.
- **No image change.** No `mise run build` or `boot-test`. Say so in the PR body.

## Review Focus

1. **CI is pending or red at Merge-At.** This includes `Build changed elements` queued behind cache-warm on the VPS. Expected: no merge, a log line naming the blocking checks, no PR edit, and a retry on the next hourly run. (Task 2 harness; Task 3 smoke)
2. **The head moves between the read and the merge.** Expected: GitHub refuses because of `--match-head-commit`. The job warns and exits 0, the PR stays open, and the hold/replace decision continues as if nothing merged. (Task 3 smoke, with the head moved after it was read)
3. **The held update and a cooled successor both become eligible on the same run.** Expected: the held update merges first. The run commits nothing for that branch. The next run proposes the successor with its own Next-First-Seen. (Task 2 harness)
4. **The merge is refused for any other reason** (conflict, ruleset, token). Expected: a warning, exit 0, and the replace logic proceeds. A red held update must not block a cooled successor forever. (Task 2 harness)
5. **An opted-out job, or a head committed before this change** (no `Merge-At`). Expected: never merged automatically. The PR note says the job needs a manual merge, or that the head has no `Merge-At`. (Task 2 harness)

---

### Task 1: 12h cooldown and the `Tracking-Merge-At` trailer

**Files:**
- Modify: `scripts/tracking-cooldown.sh` (header; `COOLDOWN_SECONDS`; `write_state`)
- Modify: `scripts/tracking-pr.sh` (header; trailer reads; the note text)
- Modify: `docs/skills/bst.md` § Tracking cooldown, plus every citer of its heading: `scripts/commit-tracking-update.sh`, `docs/skills/dakota.md`, and `bst.md` "24 h cooldown" (~2056)

**Interfaces:**
- Produces: the trailer `Tracking-Merge-At: <UTC>`, set to First-Seen + `MERGE_AFTER_SECONDS` when the update is cooling and to First-Seen when it is exempt. It follows `Tracking-Ready-At` or `Tracking-Cooldown`.
- Unchanged: `Tracking-Next-*`. `Next-Ready-At` = Next-First-Seen + `COOLDOWN_SECONDS`.

- [ ] **Step 1: Build the offline harness** described in `bst.md` § Tracking cooldown → *Offline harness*. Its fake `gh` also answers `pr checks` and `pr merge` from files, for Task 2. Keep it in `/var/tmp/tracking-harness/`.
- [ ] **Step 2: Run the baseline on unmodified scripts.** Expected: `Ready-At` = First-Seen + 86400, and no `Merge-At`.
- [ ] **Step 3: Implement the defaults and the trailer in `write_state`.** `COOLDOWN_SECONDS` defaults to `43200`, and `MERGE_AFTER_SECONDS="${TRACKING_MERGE_AFTER_SECONDS:-86400}"`.
- [ ] **Step 4: Run the harness.** Expected:
  - new: `Ready-At` − First-Seen = 43200, and `Merge-At` − First-Seen = 86400;
  - held with Next: the held trailers are unchanged, and `Next-Ready-At` − `Next-First-Seen` = 43200;
  - cooled Next replaces: First-Seen is Next's, and there are no `Next-*` trailers;
  - merge carry-over: First-Seen is the merged head's `Next-First-Seen`;
  - first-party: `Merge-At` = First-Seen;
  - unchanged rerun: identical trailers, and no push.
- [ ] **Step 5: Update the `tracking-pr.sh` note.** The cooling note reads "draft until ${READY_AT}; auto-merges from ${MERGE_AT} once CI passes". The cooled note reads "ready since ${READY_AT}; auto-merges from ${MERGE_AT} once CI passes". A head without `Merge-At` gets "not auto-merged: head predates `Tracking-Merge-At`". With `TRACKING_AUTOMERGE=false`, the note ends with "Not auto-merged: this job needs a manual merge." No hard-coded "24h" remains anywhere in the note.
- [ ] **Step 6: Update `bst.md`.** Rename the heading to `Tracking cooldown: ready at 12h, auto-merge at 24h`, and fix every citer. Then update:
  - the first paragraph;
  - the trailer example (add `Merge-At`);
  - the table row "≥24h", which becomes 12h;
  - "Effective delay";
  - Testing: add `TRACKING_MERGE_AFTER_SECONDS`.
- [ ] **Step 7: Check.** Run `shellcheck` on both scripts, then `mise run docs-links`.
- [ ] **Step 8: Commit:** `ci(track): cool tracking updates for 12h and record Tracking-Merge-At`

### Task 2: Merge due updates before the hold/replace decision

**Files:**
- Create: `scripts/tracking-merge.sh`
- Modify: `scripts/tracking-cooldown.sh` (after `MESSAGE` and `trailer()` are read, before `CAND_SEEN`)
- Modify: `scripts/commit-tracking-update.sh` and `scripts/tracking-pr.sh` (exit 0 on `TRACKING_MERGED=1`)
- Modify: `.github/workflows/track-bst-sources.yml`: `TRACKING_AUTOMERGE: "false"` on the three jobs, and the header comment about auto-merge being "not yet". `.github/workflows/cache-warm.yml:8` has the same comment.
- Modify: `docs/skills/bst.md`: an **Auto-merge** bullet, and an update to "How fast movers behave"

**Interfaces:**
- Produces: `scripts/tracking-merge.sh <pr-number> <head-sha>`.
  - It exits 0 only when GitHub merged the PR.
  - It exits 1 when the PR was not merged: checks were blocking (the blockers are logged) or the merge was refused (logged as `::warning::`).
  - It never edits the PR.
  - It needs `GITHUB_REPOSITORY` and a `GH_TOKEN` that can merge.
- Produces: the state file line `TRACKING_MERGED=1`, written by `tracking-cooldown.sh` after a merge. `commit-tracking-update.sh` and `tracking-pr.sh` source the state file and exit 0 with a log line when it is set. `tracking-pr.sh` does not read the state file today, so it gains the same path computation.

- [ ] **Step 1: Extend the harness with the new cases.** In each, the fake `gh` records whether `pr merge` was called:
  - (a) due, CI green: merges. The state has `TRACKING_MERGED=1`, and the commit script and `tracking-pr.sh` exit 0 without calling `gh` write APIs;
  - (b) due, `CI passed` pending: no merge, and the log names it;
  - (c) due, CI green, `TRACKING_AUTOMERGE=false`: no merge;
  - (d) not due: no merge;
  - (e) no `Merge-At` trailer: no merge;
  - (f) due and the Next is cooled on the same run: merges, and the following run (the PR now MERGED) proposes C with First-Seen = Next-First-Seen;
  - (g) due, fake `pr merge` fails: exit 1 with a warning, and the cooled successor replaces as before;
  - (h) due, `Proof` is `skipping` and everything else passes: merges.
- [ ] **Step 2: Run the harness.** Expected: (a)–(h) fail, because the script doesn't exist yet.
- [ ] **Step 3: Implement `tracking-merge.sh`.** Gate on `gh pr checks <n> --json name,bucket`: `CI passed` must be present and `pass`, and every row must be `pass` or `skipping`. A failed lookup counts as blocked. Then run `gh pr merge <n> -R "$REPO" --merge --match-head-commit <sha>`.
- [ ] **Step 4: Call it from `tracking-cooldown.sh`.** When `PR_STATE=OPEN`, `TRACKING_AUTOMERGE` != `false`, `trailer Tracking-Merge-At` is non-empty and now ≥ it, run `scripts/tracking-merge.sh "$PR_NUMBER" "$HEAD_SHA"`. On exit 0, write the state with `TRACKING_MERGED=1` and exit 0. On exit 1, fall through unchanged.
- [ ] **Step 5: Run the harness.** Expected: (a)–(h) pass, and the Task 1 cases still pass.
- [ ] **Step 6: Opt out the three jobs and rewrite the workflow comments.** Tracking PRs now merge on any hourly pass, and cache-warm at 01:41 builds whatever has merged by then.
- [ ] **Step 7: Update `bst.md`.**
  - Add an **Auto-merge** bullet covering:
    - where the merge runs and why it runs before the hold/replace decision (entrapta review, points 1 and 4);
    - the gate, and why `CI passed` is enough for `Build changed elements`;
    - `--match-head-commit`;
    - that a merge failure is a warning and doesn't fail the job;
    - the opt-out jobs and the reason for each;
    - that the note holds no transient blockers;
    - that heads from before this change never auto-merge.
  - Fast movers: the held PR now merges at 24h.
- [ ] **Step 8: Check.** Run `shellcheck` on all three scripts, `actionlint` on both workflows, and `mise run docs-links`.
- [ ] **Step 9: Commit:** `ci(track): auto-merge tracking PRs from Tracking-Merge-At when CI passes`

### Task 3: Live smoke with the tracking App, sweep, PR

**Files:**
- A throwaway branch `smoke/tracking-automerge-runner`, based on this branch and **never merged**. It holds `.github/workflows/smoke-tracking-automerge.yml`, which runs `on: push` to that branch.
- Modify: the bodies of open krytis issues that state the 24h tracking cooldown or "no auto-merge"
- Move: this plan to `docs/plans/done/`

- [ ] **Step 1: Write the smoke workflow.** It mints the token the same way as `track-bst-sources.yml` (`actions/create-github-app-token`, `TRACKING_APP_CLIENT_ID`), so branch creation, the commit, the check lookup and the merge all use the App path. It sets `TRACKING_COOLDOWN_SECONDS=300` and `TRACKING_MERGE_AFTER_SECONDS=600`. The update is a comment line in a third-party element (`elements/core/gum.bst`), so it isn't exempt and `Build changed elements` has a target to plan. The branch is `auto/track-smoke`. One job runs the three scripts, then reruns `tracking-cooldown.sh` + `tracking-pr.sh` every 5 minutes for up to 3 hours, which covers the VPS queue. It logs each phase.
- [ ] **Step 2: Push the runner branch and watch the run.** Expected:
  1. a draft PR whose note shows `Ready-At` and `Merge-At`;
  2. after 300s, the PR is ready and nothing is merged;
  3. after 600s, while `CI passed` is pending: no merge, the log names the pending check, and the PR's `updatedAt` doesn't change;
  4. once green: a merge commit on `main`. Check it with `gh api repos/{o}/{r}/commits/<sha> --jq .commit.verification.verified`, which should print `true`.
- [ ] **Step 3: Stale-head smoke**, as a second job in the same workflow on a second disposable PR. Read `HEAD_SHA`, push a new commit to the branch, then call `tracking-merge.sh <n> <old sha>`. Expected: GitHub refuses, `::warning::`, exit 1, and the PR is still open. Close it with `--delete-branch`.
- [ ] **Step 4: Clean up.** Open a revert PR for the smoke's `gum.bst` comment and leave it for the owner to merge. Delete `smoke/tracking-automerge-runner`.
- [ ] **Step 5: Record the smoke.** Add its run URL, PR numbers and dates to `bst.md` § Tracking cooldown → Testing. Commit with `docs(track): record the tracking auto-merge smoke`.
- [ ] **Step 6: Sweep open issues.** Run `gh issue list --state open --search 'cooldown in:body'` and `--search 'auto-merge in:body'`, and edit the bodies that state the old behaviour. Then run `grep -rnE "Tracking cooldown: 24h|24 ?h cooldown|86400s window" --exclude-dir={.git,plans}`, which should find nothing.
- [ ] **Step 7: Archive this plan** (`git mv` to `docs/plans/done/`), run `mise run docs-links`, commit, and open the PR. The PR body has the smoke evidence, the opt-out list, and why the image gates don't apply.

## Owner decisions (2026-12-05)

1. The opt-out list is `track-linux-cachyos`, `track-core-junctions` and `track-microsoft-dbx`, plus `track-installer-bundle`, added after implementation found its ISO-test requirement.
2. First-party updates auto-merge as soon as CI passes.
3. The owner's request is the Merge Gate sign-off for auto-merging tracking PRs.
