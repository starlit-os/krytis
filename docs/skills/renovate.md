# Renovate

Load when changing `.github/renovate.json5`, enabling a manager, or deciding whether a dependency should auto-merge. Expansion plan and per-source rationale: [`docs/design/renovate-expansion.md`](../design/renovate-expansion.md).

## `platformCommit`

Every manager commits via the GitHub API (Contents/GraphQL) rather than a raw
git push — `"platformCommit": "enabled"` at the top level. API-authored
commits are auto-signed by GitHub regardless of caller credential, which is
what lets these PRs merge now that `main` enforces `required_signatures`
(#154, #698 — live since 2026-09-03). No other behavior changes; this is
purely how the commit object gets created. Verified on PRs #721 (`1ea80673`)
and #723 (`83df8ec3`): `committer: GitHub`, `verification.verified: true`.

`automergeStrategy` must track the repo's enabled merge method, using
**Renovate's** enum name: `"merge-commit"` since #697 disabled squash and
rebase. The allowed values are `auto`, `fast-forward`, `merge-commit`,
`rebase`, `rebase-merge` and `squash`. GitHub's REST `merge_method` value
`"merge"` is not among them. #697's follow-up wrote `"merge"` on 2026-09-03.
On 2026-10-22 the hosted app rejected the config, filed #1386 and stopped
opening PRs until the value was fixed.

A *valid* strategy that disagrees with the repo settings costs nothing:
#721 automerged as a merge commit while the config still said `squash`.
An *invalid* value halts all of Renovate. No CI job runs the validator, so
run `mise run renovate-check` before pushing any `renovate.json5` change.
It pulls the same always-latest image the hosted app uses, and it reproduced
the #1386 error on the unfixed config.

## Current coverage

| Manager | Files | Auto-merge |
|---|---|---|
| `github-actions` | `.github/workflows/*.yml` | digest/pin/patch/minor |
| `pep621` | `pyproject.toml` (+ `uv.lock`; weekly `lockFileMaintenance` re-resolves transitive deps) | patch/minor, except the packages listed below; lock maintenance never |
| `mise` | `mise.toml` `[tools]` (+ `mise.lock`) | digest/pin/patch/minor |
| `custom.regex` | `RUNNER_VERSION` in `mise.toml` and `Containerfile.runner`; the `version:` pin on every `jdx/mise-action` step | patch/minor |

Everything else is tracked by the `track-bst-sources.yml` CI matrix, not Renovate — see [`bst.md`](bst.md) § Element update path.

**Renovate holds every update until its release is 24h old (`minimumReleaseAge: "1 day"`, top level)**, and auto-merge applies only after that. Before 2026-10-11 the wait covered only the `mise` manager and `jdx/mise`, so GitHub Actions SHA bumps and pep621 patch/minor bumps auto-merged within the hour of a release. The point is supply chain, not CI health: these bumps merge unattended, so a hijacked release should not reach a build hours after publication. CI health is guarded separately: mise ≥ 2026.9.7 no longer enforces its own 24h `minimum_release_age` on a version replayed from `mise.lock` (see [`ci-runner.md`](ci-runner.md) § Pin the mise version, not just the action).

**A repo-wide `minimumReleaseAge` needs a `timestamp-optional` carve-out, or digest PRs never merge.** Under Renovate's default `minimumReleaseAgeBehaviour: "timestamp-required"`, an update without a release timestamp is held as pending. `digest` updates (a SHA pin moves while its version stays put: a re-pointed tag, a branch-tracking pin) and `pinDigest` updates (a ref pinned to a SHA for the first time) reach the branch stage without one, and so does the `github-runner` datasource (`runs-on:` labels, a hardcoded list). Their `renovate/stability-days` check would then stay yellow forever, and automerge would silently never fire ([renovatebot/renovate#45236](https://github.com/renovatebot/renovate/issues/45236), open as of 2026-10-11). Two rules set `timestamp-optional` for exactly those update and dep types. A digest has already been aged against the newest matching version's timestamp at lookup, so nothing is given up. **A version bump of a SHA-pinned action is not a digest update.** `@<sha> # v3.2.0` → `@<sha> # v3.3.0` is `patch`/`minor`/`major`. The tag carries a timestamp, so the default rule handles it and neither carve-out matches. #1231 (`actions/create-github-app-token` v3.2.0 → v3.3.0) was held until about 25h after the release, then passed `stability-days` and automerged on that path. It says nothing about whether the carve-out works, which is what #1193 is waiting to see.

## Verifying a config change

```bash
mise run renovate-check              # validate (repo config, --strict)
mise run renovate-check --explain    # resolve every rule to enabled/automerge
mise run renovate-check --dry-run    # extract + look up against the working tree
```

All three run Renovate's own code in `ghcr.io/renovatebot/renovate:latest`. Never reach for `npx renovate`: npm resolves `renovate@latest` against the host node's `engines` field, and on a node newer than the newest release supports it silently walks *back* to an ancient major — node 26 gets Renovate **37.x**, which validates against a schema years out of date and reports nothing wrong. The container also matches what the hosted Mend app runs, which is always the newest release; that is why `:latest` is deliberate here rather than a pinned digest.

### `renovate-config-validator` validates a *global* config if you pass it a path

```
$ renovate-config-validator .github/renovate.json5
 INFO: Validating .github/renovate.json5 as global config     ← wrong mode
$ renovate-config-validator                                    ← auto-discovery
 INFO: Validating .github/renovate.json5
```

An explicit path makes the validator treat the file as *global* (self-hosted admin) config and skip repo-scoped checks. Run it with no arguments from the repo root. Add `--strict` so migration warnings fail the run too — that is what caught `baseBranches` needing to become `baseBranchPatterns`.

### `--dry-run` does not tell you whether something will auto-merge

`renovate --platform=local --dry-run=full` stops after extract + lookup (`"splits": {…, "update": 0}`); branch config is never materialised, so `automerge` never appears in the log. Use `--explain`, which calls Renovate's own `applyPackageRules()` (`scripts/renovate-explain.mjs`) against the real config and prints a verdict per package per update type:

```
  pep621
    click                          digest=hold  pin=hold  patch=hold  minor=hold  major=hold
    python                         digest=off   pin=off   patch=off   minor=off   major=off
    (any other package)            digest=AUTO  pin=AUTO  patch=AUTO  minor=AUTO  major=hold
```

Subjects are derived from the config's own `matchPackageNames`, `matchDepNames` and `matchDepTypes`, so a new rule gets covered automatically. `(any other package)` is the fall-through: it proves the blanket auto-merge rule still applies to everything a rule does *not* name. A rule with no `matchManagers` shows up under every manager — that is the rule's real scope, not a display bug. What the table cannot show is `allowedVersions`: it filters candidate *versions*, so its effect is visible only in a `--dry-run`.

## `pep621`, not `uv`

There is no `uv` manager — `docs.renovatebot.com/modules/manager/uv/` is a 404. `pep621` owns `pyproject.toml` for pdm/uv/hatch/pixi projects alike and refreshes `uv.lock` by shelling out to `uv lock` when it changes a dependency, so the *direct* dependencies in the lockfile and manifest stay in step.

**Transitive dependencies in `uv.lock` never move without `lockFileMaintenance`.** A pep621 bump re-locks only the package it bumps, and nothing in `pyproject.toml` names `certifi`, `urllib3`, `idna` and the like (they arrive via `requests`). `certifi` sat on 2026.6.17, with the emSign roots whose intermediate keys were compromised (GHSA-6q48-6c7w-9gw2), until Codacy's Trivy scan of `uv.lock` flagged it on 2026-12-01. The fix is a weekly `lockFileMaintenance` (`uv lock --upgrade`). Three details of the config matter:

- **It is scoped under `"pep621": {…}`, not top level.** The `mise` manager also has `supportsLockFileMaintenance = true` (in the Renovate image, `dist/modules/manager/mise/index.js`), so a top-level setting would start re-resolving `mise.lock` too.
- **It never automerges.** The update type is `lockFileMaintenance`, which the blanket automerge rule's `matchUpdateTypes` does not list. That matters because `uv lock --upgrade` also moves the `>=` floors: `buildstream` and its plugins, which have their own human-only rule. The PR body carries a note saying so.
- **`minimumReleaseAge` doesn't apply to it; uv's `exclude-newer` does.** For lock maintenance, Renovate's uv processor runs a plain `uv lock --upgrade` (`dist/modules/manager/pep621/processors/uv.js` in the image), so nothing stops a transitive release published minutes earlier from landing. `pyproject.toml` sets `[tool.uv] exclude-newer = "1 day"`, a relative window that uv ≥ 0.13 accepts. uv records it in `uv.lock` as `[options] exclude-newer-span = "P1D"` and applies it to every `uv lock`, by hand or by Renovate. Codacy's AI reviewer caught the gap on #1836.
- **`--dry-run` doesn't show what the maintenance branch contains.** It logs only `branch=renovate/lock-file-maintenance`. To fix one package by hand, run `uv lock --upgrade-package <name>`.

**Advisory PRs come from `osvVulnerabilityAlerts`, with the 24h cooldown put back.** `pep621` can fix a transitive `uv.lock` dep from an advisory (`supportsTransitiveRemediation` in the same file), which catches a fix within the day instead of at the next weekly run. GitHub's own alerts are enabled on the repo (`gh api repos/starlit-os/krytis/vulnerability-alerts` returns 204) but never flagged `certifi`, so osv.dev is the source that adds coverage. The option is experimental in Renovate ([renovatebot/renovate#20542](https://github.com/renovatebot/renovate/issues/20542)). **Renovate's `vulnerabilityAlerts` default sets `minimumReleaseAge: null`**: read it in the image's `dist/config/options/index.js`. That silently overrides the top-level `"1 day"` for every advisory PR, at exactly the moment a hijacked "fix" release would be pushed. `"vulnerabilityAlerts": {"minimumReleaseAge": "1 day"}` restores the cooldown. Renovate merges the object key by key (`mergeable: true`), so the other defaults stay: the `[SECURITY]` suffix, immediate PR creation and the lowest fixed version. Automerge then follows the normal rules, including the click/dulwich/buildstream holds.

Two extraction behaviours that need explicit rules:

- **`requires-python` is extracted as a dependency** named `python`, `depType: "requires-python"`. `requires-python = ">=3.12"` is a *floor*; a Renovate bump to `>=3.14` drops interpreter support rather than picking anything up. Disabled via `matchDepTypes: ["requires-python"]`.
- **Direct git references are extracted as PyPI packages.** `buildstream-sbom @ git+https://gitlab.com/…@<sha>` parses through Renovate's PEP 508 regex as `packageName: buildstream-sbom`, `currentValue: "@ git+https://…"`, `datasource: pypi`. Nothing sane can come of that lookup, and if the name ever appears on PyPI Renovate would offer to replace the git ref with a release. Disabled by name.

## The `mise` manager

Reads `mise.toml` `[tools]` only — `[env]` values need a custom manager (see below) — and picks each tool's datasource out of the [mise registry](https://mise.jdx.dev/registry.html), so any registry tool on a supported backend works without configuration. It also reads `mise.lock`, reporting each tool's `lockedVersion` alongside the pin.

**The native manager auto-merges patch/minor/digest bumps, because it refreshes `mise.lock` itself.** Renovate's `mise` manager runs `mise lock <depName>` for each tool it bumps and commits the lockfile in the same commit as the `mise.toml` change (`88ee76e`, uv 0.13.5, is a typical one), so it inherits the repo's default `automerge: true`. CI's `mise install --locked` (`checks.yml`, via `jdx/mise-action`) and `Check mise.lock is in sync` still fail any PR whose lock drifted, so a bad refresh cannot merge unattended. **A `custom.regex` pin in `mise.toml` gets the refresh only by accident, and it stopped working.** Renovate runs the artifact step of every manager that extracted a changed file, so the `mise` manager's step also runs when a regex manager edits `mise.toml`. It is handed the *regex* dep, though, so it runs `mise lock <regex depName>`; for `pass-cli` that was `mise lock protonpass/pass-cli`, which is not a mise tool name. With mise `2026.10.17` that command exits 0 and changes nothing (reproduced 2026-10-23 against the old alias config). The six regex-tracked `pass-cli` bumps through 2.4.1 (`75a6267`, 2026-09-21) did carry a lock change. The three after it (`43f0dbd` 2.4.2, `ad3fb25` 2.5.0, #1391 2.5.1) did not, and each needed a manual `mise run mise-lock` push. Keep `[tools]` pins on the native manager.

**A green `mise-lock --check` at PR-creation time is not permanent — the `mise` binary CI runs on still moves.** It used to move invisibly: no `checks.yml` step pinned a `version:` input, so every run bootstrapped whatever `mise` shipped most recently. Since #897 all 31 `jdx/mise-action` steps pin one Renovate-tracked version (see § Pinning the mise version), so the move is now a commit you can point at — but it is still a move, and the PR that performs it runs `mise-lock --check` with the *new* binary against a lockfile the old one wrote. `mise/tasks/mise-lock --check` regenerates `mise.lock` with that binary and diffs it against the committed copy — so a `mise` release that changes what it *writes* to the lockfile (not what it resolves) can fail `Static gates` on a PR whose `mise.toml`/`mise.lock` diff is otherwise correct and unrelated. Observed on PR #808 (`uv` 0.12.12 → 0.12.13, 2026-09-11): `mise` v2026.9.5 started emitting a `signer = "sigstore-oidc:…"` line for `github-attestations`-provenance tools (`fnox`, `usage`) that the lockfile committed under v2026.9.4 didn't have — a diff in two tools the PR never touched. Fix is the same either way: `mise run mise-lock` (no `--check`) with the CI-current `mise` regenerates the full file correctly; commit and push it. Renovate's own PRs don't self-heal this — its `mise` manager only rewrites the entries for the dependency it's bumping, so a human/agent push onto the Renovate branch is required.

**That push ends Renovate's auto-merge for the PR.** A commit on the branch from anyone else marks it modified, and Renovate then neither rebases it nor merges it (`prAutomergeBlockReason: "BranchModified"` in `lib/workers/repository/update/pr/automerge.ts`, Renovate 44.149.1). Merge it by hand once `Static gates` is green. #1166, the CI mise bump to `2026.10.5`, went this way: see [`mise.md`](mise.md) § `mise.lock` for what that release changed and how to relock with a specific mise.

Two tools need special handling:

- **`python` is capped at `allowedVersions: "<3.13"`.** It resolves to `python/cpython` on the `github-tags` datasource, so without a ceiling Renovate offers the newest CPython tag. The pin tracks `pyproject.toml`'s `requires-python = ">=3.12"`, so patch bumps are routine and the minor boundary is a human decision.
- **`pass-cli` is not in the mise registry, so its `[tools]` key names the backend: `"github:protonpass/pass-cli" = "<version>"`.** Renovate takes the backend from the key: `depName` is the whole key, `packageName` is `protonpass/pass-cli`, and the datasource is `github-releases` (`createGithubToolConfig` in Renovate's `lib/modules/manager/mise/backends.ts`). Its lock step then runs `mise lock github:protonpass/pass-cli`, which mise accepts. Do not shorten the key to `pass-cli` through a `[tool_alias]`: Renovate does not read `[tool_alias]`, so it extracts the short name, finds nothing in the registry, and skips it with `skipReason: "unsupported-datasource"`. That is what forced the old `custom.regex` workaround and its stale lockfiles. Changing the key also renames the lock entry, and `mise lock` does not delete the orphaned old one; see [`mise.md`](mise.md) § `mise.lock`.

A tool pinned to `"latest"` is extracted with nothing to compare against, so it is invisible to the update loop. Pinning every tool (#24) is what makes this manager useful at all.

## Custom regex managers

Two pins need one: `RUNNER_VERSION`, which lives in `mise.toml`'s `[env]` block that the `mise` manager does not read; and the `version:` input on every `jdx/mise-action` step, which the `github-actions` manager *does* extract natively and then silently discards (see § Pinning the mise version). Never use one for a `[tools]` pin that the `mise` manager could own instead: the lock refresh a custom manager's bump gets passes the regex depName to `mise lock`, which silently does nothing (see § The `mise` manager). Four things about custom managers are easy to get wrong:

1. **`enabledManagers` must list `"custom.regex"`.** With an allowlist in place, `customManagers` is silently skipped otherwise — no error, no PR, nothing in the log to notice.
2. **The config keys are `customManagers` + `customType: "regex"` + `managerFilePatterns`.** `regexManagers` and `fileMatch` are the old spellings; `renovate-config-validator --strict` fails on them.
3. **Renovate uses RE2, and matches per *file*, not per line.** No lookahead, no backreferences; `^`/`$` anchor the whole file. For a line boundary use `(?:^|\r\n|\r|\n|$)`.
4. **Tag prefixes need `extractVersionTemplate`.** `actions/runner` tags releases `v2.337.0` while both pins hold the bare `2.337.0`, so `"^v(?<version>.+)$"` strips the prefix — without it every lookup mismatches the current value.

### One manager, two files, one PR

The runner version is pinned twice — `mise.toml` `[env]` (what `mise run runner/build` passes as `--build-arg`) and the `ARG RUNNER_VERSION` default in `Containerfile.runner` (what a direct `podman build -f Containerfile.runner` uses). Both `managerFilePatterns` and both `matchStrings` live in a *single* custom manager so the two deps come out with the same `depName` and `currentValue`, which puts them on one branch: Renovate rewrites both files in one PR instead of bumping one and leaving the other to rot.

If the two pins ever drift apart, Renovate will open *two* branches (one per `currentValue`) — that is the drift showing up, not a config bug.

### Prove the round trip, not just the match

A `--dry-run` showing the dep extracted only proves half of it. The other half — that the pin Renovate *writes* is one it will then read back as current — is what stops a manager opening the same PR forever. Check the `replaceString` in the debug log is the whole assignment, apply the bump by hand, and confirm the update disappears:

```bash
sed -i 's/2\.337\.0/2.338.0/' mise.toml Containerfile.runner
mise run renovate-check --dry-run --log-level debug   # actions/runner gone from "flattened updates found"
git restore mise.toml Containerfile.runner
```

Commit before simulating, and restore with `git restore` — never `git checkout <path>`, which silently discards unstaged work elsewhere in the tree.

`--dry-run` reads the *working tree*, config included: an uncommitted `renovate.json5` edit is picked up and an uncommitted new `customManagers` entry does take effect. If a manager you just added extracts nothing, dump the resolved config from the debug log (`grep -n '"customManagers"'`) and confirm your entry is in it before touching the regex — editing the file in the wrong worktree looks exactly like a non-matching pattern.

### Pinning the mise version

Every `jdx/mise-action` step pins the mise binary it installs (`version:`), because the action no-ops on a persistent runner when no version is requested — see [`ci-runner.md`](ci-runner.md) § Pin the mise version, not just the action for the CI failure that caused.

**Renovate extracts that input natively and it still needs a custom manager.** The `github-actions` manager reads known setup-action inputs as `depType: "uses-with"`: `jdx/mise` comes out on the `github-release-attachments` datasource with the right `currentValue`, and Renovate even computes the `non-major` bump. Then it drops it, because this repo sets `pinDigests: true` repo-wide and that datasource has no digest to pin:

```
DEBUG: Could not determine new digest for update.
       "packageName": "jdx/mise", "currentValue": "2026.9.5",
       "datasource": "github-release-attachments", "newValue": "2026.9.11"
...
DEBUG: 0 flattened updates found
```

A deliberately stale pin yielding *zero* proposed updates is the symptom. The custom manager routes the same pin through plain `github-releases` — the path `actions/runner` already uses — and anchors on a `# renovate: datasource=… depName=…` comment above each pin rather than on position inside the `with:` block, so reordering inputs cannot silently unhook it. With the manager in place the same stale-pin simulation reports `31 flattened updates found: jdx/mise, …` and `Returning 1 branch(es)` (`renovate/jdx-mise-2026.x`) — all 31 pins in one PR.

**Generalise:** under `pinDigests: true`, any dep whose datasource cannot supply a digest is extracted, resolved, and then silently discarded. If a dep visible in the debug config dump never yields an update, grep the log for `Could not determine new digest` before blaming the matcher.

A `/…/`-delimited `managerFilePatterns` entry may contain inner slashes — `"/^\\.github/workflows/[^/]+\\.yml$/"` matches all eight workflow files. The delimiters are stripped by first/last character, not by splitting on `/`.

## Rule ordering

`packageRules` are applied in order and later rules win, so the blanket auto-merge rule stays first and the exception rules follow it with `automerge: false`. Verify with `--explain` rather than reasoning about it.

Exceptions carry `prBodyNotes` instead of a label: the note renders in the PR body where the human deciding whether to merge is already looking, and it needs no repo label to exist first. `addLabels` would require creating the label out-of-band, which is not reproducible from the repo.

Two families are held for manual merge:

- `click`, `dulwich` — hard-pinned in `pyproject.toml` for BuildStream 2.5.x compatibility (see the comments there). A bump has to survive `mise run validate` and `mise run build`.
- `buildstream`, `buildstream-plugins`, `buildstream-plugins-community` — coupled to the junction pins in `elements/freedesktop-sdk.bst` / `elements/gnome-build-meta.bst`, which may need bumping in lockstep.

## Code-owner review: Renovate merges, not GitHub

**`platformAutomerge` is `false` since #2168.** Ruleset "Code owners" requires a code owner's review on every PR outside `elements/`, and nearly every Renovate PR touches owned files (`.github/workflows/`, `mise.toml`, `mise.lock`, Containerfiles, `uv.lock`). The Renovate app (id 2740) is a bypass actor on that ruleset. GitHub's native auto-merge, which `platformAutomerge: true` turns on, waits for the review rule instead of using a bypass, so those PRs would sit open forever. With it off, Renovate merges through the API itself on a run after the checks pass, and the merge goes through the app's bypass. The cost is latency: the merge waits for Renovate's next run instead of landing seconds after the last check. Ruleset "Main" has no bypass, so Renovate's merge still needs green required checks and signed commits (`platformCommit`, above). See `docs/skills/workflow.md` § Code-owner review gates CI secrets.

If a Renovate PR is green, past its `stability-days` check, unmodified and still open after a few Renovate runs, check that the app is still listed in that ruleset's `bypass_actors` before anything else.

## Auto-merge needs at least one check on the PR

This section predates #2168, when `platformAutomerge` was still on. Renovate's own merge also waits for passing checks, so the requirement for at least one check stands. Renovate waits for a passing status check before calling GitHub's auto-merge API (`platformAutomerge`, then `true`). A repo with **zero** checks on the PR never satisfies that and the PR sits open forever with `autoMergeRequest: null` and no error — the failure mode called out in [#14](https://github.com/starlit-os/krytis/issues/14#issuecomment-4853545174).

Two workflows now trigger on `pull_request` and run on every Renovate branch — `checks.yml` (`Static gates`) and `vuln-diff.yml` (`Diff vulnerabilities vs base`), neither `paths`-filtered — so there is always a real check to wait on. That was not true when this was first worked out: at the time nothing in `.github/workflows/` triggered on `pull_request` at all, and the only thing satisfying `platformAutomerge` was Blacksmith's app posting a single `[code]smith` check run whose `SKIPPED` conclusion counts as resolved rather than pending (verified on #420, #423, #425, #426 — bot- and human-authored alike; PR #426 went created `16:42:26Z` → auto-merge enabled `16:42:27Z` → check completed `16:42:28Z` → merged by `app/renovate` `16:42:30Z`, four seconds end to end). `checks.yml` landed the next day (#445, 2026-08-02) and `vuln-diff.yml` a month later (#689). Either way `ignoreTests` is not needed, and a new manager needs no workflow of its own to unblock merging.

Re-check this if every PR check is ever removed or `paths`-filtered off a Renovate branch: the symptom is a PR that is `MERGEABLE`/`CLEAN` with `autoMergeRequest` null indefinitely, and

```bash
gh pr view <n> --json autoMergeRequest,statusCheckRollup
```

is enough to tell the two cases apart.
