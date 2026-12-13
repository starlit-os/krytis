# Codacy

Codacy ([app.codacy.com/gh/starlit-os/krytis](https://app.codacy.com/gh/starlit-os/krytis))
analyses `main` and every PR (the "Codacy Static Code Analysis" check) with Trivy,
Semgrep, Bandit, ESLint, PyLint, flawfinder, shellcheck, markdownlint and Agentlinter.
It runs on Codacy's default coding standard; the repo has no `.codacy.yaml`.

## Reading it: `mise run codacy-issues`

```bash
mise run codacy-issues                      # open issues on main, worst first
mise run codacy-issues --severity Critical  # Critical, High, Medium, Minor
mise run codacy-issues --ignored            # what was ignored, with reason and comment
```

It wraps the Codacy cloud CLI, which is not a repo tool (CI never runs it). Install it
with `mise use -g npm:@codacy/codacy-cloud-cli` and run `codacy login` once.
`codacy issues`' own table truncates the file and message columns. The task prints the
ID, `file:line`, the pattern and the flagged source line, which a verdict needs. The
"Security" issues also appear in `codacy findings`, with due dates. Ignored issues
don't appear there.

**Codacy's severity tells you nothing about how real an issue is.** In the first
triage (2026-12-01), 13 of the 14 Critical issues were scanner pattern matches. The
real ones were a High and a Medium alongside the one real Critical, all three Trivy
results on `uv.lock`.

## Re-requesting the AI Reviewer

Besides the static analysis, Codacy's AI Reviewer (`codacy-production[bot]`) posts a PR
review: a summary plus inline comments labelled `HIGH RISK`, `MEDIUM RISK` or lower. It
reviews a PR **on its own only once**, when the PR opens. Pushing fixes doesn't trigger
another pass, and neither does `codacy pr --reanalyze`, which re-runs only the static
analysis. On #1916 (2026-12-05), its second pass found three more HIGH and MEDIUM gaps in
the fixes for its first pass. A fix pushed without a re-review is only checked by the
person who wrote it.

**Rule:** request another pass whenever the previous pass raised a `HIGH RISK` comment (or
a label above HIGH, if the reviewer ever uses one; across 80 PRs up to 2026-12-08 it has
only used HIGH, MEDIUM and LOW) and you pushed a fix for it. At most **five** re-requested
passes per PR:

```bash
mise run codacy-review <pr>
```

- **`HIGH RISK`:** fix it, then request a pass. One re-requested pass covers every HIGH
  fixed since the last one. A HIGH you disprove with evidence needs no pass: reply and
  resolve it.
- **`MEDIUM RISK` and below:** fix it or reply, then resolve the thread. That alone doesn't
  call for another pass.
- **After five re-requested passes,** stop asking. Triage what's left: fix what is real and
  cheap, reply with evidence where the reviewer is wrong or the case is already guarded, and
  file a follow-up issue for anything structural. Link the issue in the reply. Then resolve
  the threads and merge on the usual gates. A real bug that breaks something or loses data
  still blocks the merge: fix it, or get the owner to accept it, whatever the pass count.
  Only gaps that are guarded, narrow, or need a redesign go to follow-ups.
- **Stop sooner** when a pass only finds narrower edge cases of a mechanism the earlier passes
  already covered. That pattern doesn't converge; a follow-up issue does.

Why the cap: each pass reads the new fixes and finds the next edge case in them. #1916 took
eight passes and was split, and the lock it split out (#1925) took five more. Some findings
were wrong (a symlink check it called missing was already there and tested) or were
already guarded (a retag the ID check catches). The real gaps left by pass five went to
#1929 and #1930. The cap does give up some coverage: on #1925 a deadlock between two machines
only came up in pass four. The owner raised the cap from two passes to five on
2026-12-08. Ask the owner before going past five.

The task calls `triggerPullRequestAiReview` (`POST /api/v3/analysis/organizations/gh/starlit-os/repositories/krytis/pull-requests/<n>/ai-reviewer/trigger`)
through the CLI's own bundled API client and auth: `CODACY_API_TOKEN`, or the token from
`codacy login`. The CLI has no command for it. The only other way to request a pass is the
"Run reviewer" link in the bot's summary comment, which needs a browser login. The new
pass reads its earlier comments, so it doesn't repeat points on code that hasn't changed.
It shows up as a new review on the PR, against the head commit
(`gh api repos/starlit-os/krytis/pulls/<n>/reviews`).

## Ignoring an issue

```bash
codacy issue <resultDataId> --ignore -R <reason> -m "<why, in one sentence>"
codacy repository --reanalyze   # the open list only drops ignored issues after a new analysis
```

Ignore issues one at a time, by ID. `codacy issues --ignore` ignores **everything that
matches the filters**, which is too coarse for a per-line verdict. Pick the reason
that's true: `FalsePositive` means the tool is wrong, `AcceptedUse` means the tool is
right about the pattern but the use is deliberate, and `TestCode` covers test-only
fixtures. Ignoring writes to Codacy's shared dashboard, so an agent asks before doing
it.

**An issue that exists only on an open PR needs the PR command.** `codacy issue <id>`
looks the ID up on the default branch's latest commit, so a finding new in the PR fails
with `Result data not found for id … (HTTP 404)`. Ignore it on the PR instead, with the
same `resultDataId` (#2080, 2026-12-13):

```bash
codacy pull-request gh starlit-os krytis <pr> -I <resultDataId> -R <reason> -m "<why>"
codacy pull-request gh starlit-os krytis <pr> --reanalyze-and-wait
```

The IDs come from the PR's issue list
(`/api/v3/analysis/organizations/gh/starlit-os/repositories/krytis/pull-requests/<pr>/issues`,
field `commitIssue.resultDataId`).

**The verdicts live in Codacy, not in the repo.** `--ignored` reads them back, with
the comment. When an ignored line is rewritten, Codacy may raise it again as a new
issue, so re-check the table below before ignoring it a second time.

## Triage verdicts, by pattern

| Pattern | Where | Verdict |
|---|---|---|
| `Trivy_vulnerability_*` | `uv.lock` | **Real.** Fix with `uv lock --upgrade-package <name>`. `certifi` and `urllib3` were transitive (via `requests`), so pep621 never moved them. Renovate now covers that ([`renovate.md`](renovate.md) § `pep621`, not `uv`). Nothing else scans `uv.lock`: vuln-diff re-runs when it changes only because it pins `buildstream-sbom`, and Grype scans the image SBOM. |
| `markdownlint_MD051` | `docs/**` | **Real.** A heading was renamed and a same-file `#anchor` link wasn't updated. `mise run docs-links` checks `<path>.md § <heading>` citations, not in-file `#fragment` links, so this is the only check that catches them. GitHub's slug keeps a double hyphen where an em dash was: `## 6. mise tasks — **x**` becomes `#6-mise-tasks--x`. |
| `Semgrep_codacy.yaml.security.hard-coded-tokens` | workflows | False positive. `id-token: write` is the OIDC permission scope, and `access-token: ${TOKEN_FILE}` is a path to a `chmod 600` file in `$RUNNER_TEMP`. |
| `Semgrep_codacy.bash.security.hard-coded-password` | `scripts/e2e-lib.sh` | Test code. `live` is the published live-ISO password. |
| Semgrep `dangerous-subprocess-use-*`, Bandit `B404`/`B603`/`B607` | `scripts/*.py`, `mise/lib/zig_zon.py` | Accepted. Every call is a fixed argv list with no shell (`./mise/tasks/bst`, `tar`, `openssl`). The variable parts are element names or paths passed as list arguments. |
| gitleaks `hashicorp-tf-password` (Critical) | `scripts/mokmanager.py` | False positive. It fires on any `password = …`-shaped assignment: here `data = password if key == "PASSWORD" else KEYS[key]` picks what to type into MokManager. The value typed is the published MOK test password. |
| CodeQL `py/clear-text-logging-sensitive-data`, `py/clear-text-storage-sensitive-data` | `files/secure-boot-chain/krytis-secure-boot`, `mise/tasks/shim-boot-test` | Won't fix (GitHub code scanning, not Codacy). The MOK password is public by design: it only confirms an enrollment at MokManager, which needs someone at the machine, and only root can queue the request. `status` shows it only while a request is pending, and the motd copy is in `/run`, so the reboot that enrolls clears it. |
| Bandit `B310` (`urlopen`) | `mise/lib/zig_zon.py` | Accepted. The URLs come from the pinned upstream's `build.zig.zon`, in a human-run update task. |
| `flawfinder_strlen` | `files/fakecap/fakecap-restore.c` | False positive. `fgets` terminates `line`, the parser writes `\0` at each tab, and the `interval` default is a literal. |
| ESLint/Semgrep non-literal `require` and `readFileSync` | `scripts/renovate-explain.mjs` | Accepted. Loading Renovate's own modules from `RENOVATE_HOME` inside the Renovate container is the script's job, and the config path is its CLI argument. |
| `PyLintPython3_W0102` (mutable default) | `zig_zon.render_sources(preserved=[])` | Accepted. The function only iterates `preserved` and never mutates it. |
| `shellcheck_SC2034` (unused variable) | `scripts/e2e-lib.sh`, `scripts/qemu-hostfwd.sh` | False positive. These files are *sourced*: `E2E_SSH_WRAP`, `E2E_SSH_AUTH_OPTS` and `SSH_PORT` are read by the tasks that source them (`iso-boot-live`, `mkfs-reformat-test`, `boot-test`). The unused `for i in $(seq …)` counter is a retry loop. |
| `shellcheck_SC2001` | `scripts/ci-rollup.sh` | Accepted. `sed 's/^/  /'` indents every line, which a single `${var//…}` expansion can't anchor. |
| Semgrep `dangerous-subprocess-use-*`, Bandit `B404`/`B603`/`B607` | `files/live-iso/**` | Accepted. Dakota's ISO builder and installer (#1940) run fixed argv lists with no shell. The variable parts are paths, device names and options the code itself builds. |
| Pyflakes `F821` undefined `_` | `files/live-iso/installer/ui/installer.py` | False positive. `gettext.install()` puts `_` in builtins. |
| `hard-coded-password` on `MOK_PASSWORD = 'dakota'` | `files/live-iso/installer/daemon.py` | Not exploitable on Krytis. It is only used for Dakota's own key (`CERT`, `/usr/lib/dakota/secure-boot/`), which Krytis doesn't ship, so `want_sb` is always false. The sealed finish uses `krytis-secure-boot`'s MOK password, which is public by design (CodeQL row above). |
| `hard-coded-password` on the `live:x:900:…` passwd line | `files/live-iso/build.py` | False positive. It is an `/etc/passwd` entry; the empty-password live account is removed on first boot (`docs/skills/live-iso.md`). |
| Unreachable code | `HandOver()` in `daemon.py`, `_maybe_hand_over()` in `installer.py` | Accepted. Dakota's body is kept below the Krytis early exit so the diff against upstream stays small (#1940). |
| `Agentlinter_consistency_referenced-files-exist` | `AGENTS.md` → `AXEL.md` | False positive. `AXEL.md` is a tracked file at the repo root, and the linter still reports it missing. |
