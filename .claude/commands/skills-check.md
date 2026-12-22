# Skills check

Moved here from `AGENTS.md` § Self-diagnosis (#2047), which now points to this file.

The user may request a compliance check at any time by asking for a **skills check** (or running `/skills-check` in Claude Code). When asked, run the following diagnosis and report pass/fail per item with specific evidence. Offer to fix failures in place.

**1. Worktree & branch naming**
- Get the current branch: `git branch --show-current`.
- If the branch addresses a GitHub issue, run `gh issue view <number>` and read the `parent:` field.
- Verify the worktree path (`git worktree list`) matches the AGENTS.md convention for top-level issue, issue-with-parent, or no-issue.

**2. Skill file updates**
- List areas touched: `git diff main...HEAD -- '*.bst' mise/ .github/ docs/`.
- List skill file changes: `git diff main...HEAD -- docs/skills/`.
- For each touched area, confirm the corresponding `docs/skills/` file was updated. Flag any gap, and note whether a skill file exists for that area.

**3. Skill file commit timing**
- List commits: `git log main...HEAD --oneline`.
- Confirm skill file updates appear in the same commit as the change that produced the learning — not in a later commit.
- **Cross-repo work** (e.g. a `kitten-lily/*` component-fork change paired with a skill entry here): apply the *Cross-repo exception* in `AGENTS.md` § Skill-improvement mandate. Pass when the skill entry is in the paired PR **and** the two commits cross-reference each other; do not flag the unavoidable two-repo split as a failure.

**4. Memory vs skill file**
- Recall any lessons written to the memory system this session.
- For each, confirm a corresponding `docs/skills/` entry exists. Memory is supplementary; the skill file is the authoritative record.

**Verdict:** summarise Pass / Fail / N/A per item. If any failures, offer to fix them before the PR is opened (or add a commit to the branch if the PR is already open).

**5. Root-cause introspection (required for every failure)**

For each failure found above, answer:
- *What specifically was skipped or missed?*
- *Why wasn't the discipline applied at the time?* Choose the most accurate:
  - **Oversight** — knew the rule, had the information, didn't act on it
  - **Misjudgement** — incorrectly decided this pattern wasn't worth writing back
  - **Rule gap** — the rule as written didn't clearly cover this case
  - **Sequencing error** — planned to do it later; later never came
- *What would have triggered correct behaviour?* (e.g. "checking before committing", "recognising this pattern type earlier")

This step is not optional. A failure reported without a root cause is itself a compliance failure.
