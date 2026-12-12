# Reproducible Sealed UKI Implementation Plan

> **For agentic workers:** Work task by task and tick each checkbox (`- [ ]`) as you go. Where the harness offers it, superpowers:subagent-driven-development or superpowers:executing-plans fits this plan; neither is required.

**Goal:** Two `mise run seal-uki` runs on the same commit, with the same keys and no build cache, produce a byte-identical `/boot/EFI/Linux/krytis.efi`, `systemd-bootx64.efi` and `secureboot-keys/auto/{PK,KEK,db,dbx}.auth` (#1582). Nothing that already depends on the sealed image breaks.

**Architecture:** The UKI differs between seals only because its `.cmdline` carries the composefs digest of `sealed-base`, and three inputs to that digest change on every seal:

1. The `EFI_TIME` in each `.auth` becomes the **source commit time** (`git log -1 --format=%ct`, the owner's decision of 2026-12-12), passed in as a build arg.
2. The random per-build signature-owner GUID becomes a fixed krytis GUID.
3. The mtimes in the sealed image are rewritten with `podman build --timestamp`.

`--timestamp` also sets the image's `Created` time, and `scripts/ensure-sealed-image.sh` decides whether `:sealed` is out of date by comparing `Created`. So the freshness check moves to an image label that records which `localhost/krytis-input:latest` the seal was built from (the `Containerfile`'s `FROM`), and both seal phases are pinned to the image IDs `seal-uki` captured. A new `seal-repro-test` task seals twice and compares, so reproducibility can't regress silently.

**Tech Stack:** `Containerfile` / `Containerfile.seal-uki` (podman/buildah), bash mise tasks, `scripts/ensure-sealed-image.sh`, efitools `sign-efi-sig-list`, sbsigntools `sbsiglist`, `bootc container compute-composefs-digest`, `scripts/parse-efi-auth.py`, `.github/workflows/publish.yml`.

**Spec:** issue #1582 (body plus the comments of 2026-11-10 and 2026-12-09), the owner's decision on 2026-12-12 that the `.auth` `EFI_TIME` comes from the source commit time, the reviews on PR #2045 (entrapta and Codacy), and the owner's scope decisions of 2026-12-12: no publish-time `EFI_TIME` ordering check, and CI seals on Ubuntu 26.04 (PR #2050).

## Global Constraints

- **`EFI_TIME` source** is `max(%ct of HEAD, EFI_TIME_FLOOR)`. `%ct` is the committer time, not `%at`, and the owner chose it on 2026-12-12. The floor is a constant committed in `files/secure-boot/efi-time-floor`. Why the order of published times matters:
  - **Replay.** In User Mode, firmware accepts any correctly signed full (non-append) write whose time is later than the time stored with the variable (UEFI §8.2). Anyone with root can write EFI variables. So a KEK-signed `db.auth` or `dbx.auth` from an *older* image can be replayed over a newer enrollment if its time is later. A replayed old `dbx.auth` rolls the revocation list back. Content must therefore never get older while the time gets later.
  - **Commit time keeps that order on `main`.** `publish.yml` publishes `main` only, with no override: #2053 removes `allow_branch_publish`, and it must merge before this plan's PR. `main` takes no direct pushes (ruleset "Main": a `pull_request` rule, merge commits only, no bypass actors; checked with `gh api repos/starlit-os/krytis/rulesets/18107161` on 2026-12-12), so `HEAD` is a merge commit created by GitHub, and its committer time is GitHub's clock at merge. It doesn't go backwards. A backdated commit can't reach `HEAD` of `main`.
  - **The floor covers the transition.** Images published before this change carry wall-clock build times, a few minutes to days *later* than their commit times. Without a floor, the first commit-time images would carry earlier times than the last wall-clock ones, and those older `.auth` files could be replayed over them. Set `EFI_TIME_FLOOR` to the UTC epoch of the merge day plus 7 days, in the final commit before merge (Task 5). Then every new image's time is at least every legacy time. Images published before the floor passes share the floor value. Equal times aren't "later", so they can't be replayed over each other.
  - **Appends.** `dbx-append` writes with `EFI_TIME` 2010-03-06 (`mise/tasks/dbx-append`), which never raises the stored time. A future full rotation (`db`, `KEK` or `dbx` in User Mode) must use a time **strictly later** than every time the target machines may have stored: `max(current wall-clock time, EFI_TIME_FLOOR, the newest published EFI_TIME) + 1`. While the floor is still in the future, that sum is the floor + 1, not the wall clock. A rotation must also **raise `EFI_TIME_FLOOR` to the time it used** and merge that change. The floor is then the persisted high-water mark, so the next rotation and every later seal land strictly above it, and consecutive rotations can't collide. Task 4 documents this. No rotation procedure exists yet, and the one that adds it must follow the rule.
  - **Only the tip of `main` publishes.** #2053 makes `publish.yml` refuse any ref but `refs/heads/main`, and any run whose commit is no longer `main`'s tip. So a re-run of an older run can't publish older content after newer. The `krytis-publish` concurrency group serializes the rest.
  - **So no separate ordering check** (owner decision, 2026-12-12). Together, the merge time, the tip-only gate and the floor keep published times from ever going backwards, which is the property the replay point needs. Equal times occur only under the floor, and equal times can't be replayed over each other.
- **`SEAL_EPOCH` contract.** A git checkout supplies the default, `max(%ct of HEAD, EFI_TIME_FLOOR)`. An explicit `SEAL_EPOCH` (a positive decimal integer) is allowed for local seals from a source archive. In CI (`GITHUB_ACTIONS=true`) an explicit value is refused, so a published seal always uses the commit time. A missing, empty or malformed value fails **before** `pull-keys` and before any `podman build`.
- **Authenticode signing time** stays as #1576 set it (`SOURCE_DATE_EPOCH` = `db_crt`'s notBefore). Don't touch it.
- **CI's podman.** PR #2050 moves the publish job to `blacksmith-4vcpu-ubuntu-2604`: **podman 5.7.0 / buildah 1.42.1** per GitHub's runner-image readme (2026-12-12), confirmed by that job's "Record runner size" step. **#2050 must be merged, and one publish on it must have passed, before Task 5's CI run.** Workstations run 6.2. Use `--timestamp`: both engines have it, and it rewrites every nonzero timestamp in the squashed layer, inherited files included, and also sets `Created`. `--rewrite-timestamp` would also work on both now, but switching flags isn't needed.
- **Timestamp value** is `1321009871` (BuildStream's `SOURCE_DATE_EPOCH`, also used by `mise/tasks/build-live-iso`). Both `seal-uki` phases use the same value. Keep the two-phase build and both composefs digest checks in `verify-composefs-digest` as they are.
- **Fixed signature-owner GUID** is `aff4e370-a0a3-4462-abe7-cf0e45636859`, stored in `files/secure-boot/owner-guid`. It applies to the entries krytis generates: PK, KEK, and every db entry, including the Microsoft certificates added to db. `dbx.auth` signs `files/microsoft-uefi-certs/dbx.esl` as it is, so its entries keep Microsoft's owner GUIDs. That's unchanged.
- **Pinned inputs.** `seal-uki` captures `SOURCE_ID` (`podman image inspect --format '{{.Id}}' localhost/krytis-input:latest`) before phase 1, and `BASE_ID` (the ID of the `:sealed-base` it just built) after phase 1. `Containerfile` gets `ARG BASE_IMAGE=localhost/krytis-input:latest` before its first `FROM`, which becomes `FROM ${BASE_IMAGE} AS base`. `Containerfile.seal-uki` gets `ARG SEALED_BASE=localhost/krytis:sealed-base`, used in both `FROM` lines and in the `--mount=type=bind,from=` source. `seal-uki` passes `--build-arg BASE_IMAGE=$SOURCE_ID` and `--build-arg SEALED_BASE=$BASE_ID`. The defaults keep `mise/tasks/lint`'s unsigned build unchanged.
- **New image label** `org.starlit-os.krytis.seal-inputs`, set on both `seal-uki` phases. It replaces the `seal-source` label of an earlier draft; nothing reads `seal-source`, so nothing needs migrating. The label is: the sha256 of a canonical list of everything that changes the seal's output:
  - `SOURCE_ID` (phase 1 builds `FROM` that ID)
  - the resolved `SEAL_EPOCH`
  - the sha256 of each public certificate `files/boot-keys/{PK,KEK,db}.crt`. The certificates identify the keys, and the private keys are never hashed.
  - the sha256 of `Containerfile`, `Containerfile.seal-uki`, `mise/tasks/seal-uki`, `files/secure-boot/owner-guid`, `files/secure-boot/efi-time-floor` and `files/microsoft-uefi-certs/*`
  - the `--timestamp` value

  One function, `seal_inputs` in a new `mise/lib/seal-inputs.sh`, computes it for both `seal-uki` and `ensure-sealed-image.sh`, so they can't disagree. `chunkify` carries it over, because it passes the source config through (`CHUNKAH_CONFIG_STR`) and drops only the `ostree.*` labels.
- **`sign-efi-sig-list -t`** takes `"YYYY-MM-DD HH:MM:SS"` in UTC, the format `mise/tasks/dbx-append` already uses and checks byte for byte. Convert the epoch with `python3` `time.gmtime`, not uutils `date`.
- **Containerfile rule:** no `#` comments inside a `RUN`.
- **Heavy jobs:**
  - Run every seal, build and VM test under `mise run heavy-lock --`.
  - Tag issue images inside the same locked command (`localhost/krytis:gh1582`, `:gh1582-sealed`).
  - Run root steps in a Rex pane (`AXEL.md` § Root steps run in a Rex pane).
- **Gates:** Security Gate (new signing inputs) and Breakage Gate (boot path and OCI assembly) both apply. Stop for the owner at the PR, before merge.

## Review Focus

1. **Every caller of `ensure-sealed-image.sh` must still work:** `push --sealed`, `build-iso --sealed`, and `publish.yml`'s seal → `chunkify` → `push --sealed` sequence. With `--timestamp`, `Created` is 2011, so the old check would re-seal on every run. In `publish.yml` that means pushing a single-layer image instead of the rechunked one that was verified. Task 2 owns this.
2. **Image tags are mutable**, and another thread can load over `:latest` or `:sealed` mid-test. `seal-repro-test` compares image IDs it captured itself, and holds the heavy lock through both seals. Task 3.
3. **A comparison can pass when both runs omit the same file.** `seal-repro-test` requires its seven outputs by name and checks that each is nonempty. Task 3.
4. **Legacy images versus new ones.** Images published before this change carry wall-clock times that are later than their commit times. `EFI_TIME_FLOOR` keeps every new time at or above them, so an older `dbx.auth` can't be replayed over a new enrollment. Task 1 tests the floor; Task 5 sets its value.
5. **CI's engine differs from the workstation's** (5.7 against 6.2). Reproducibility is required on each, not across them. Task 5 runs the comparison on CI.

---

### Task 1: Pin the `.auth` inputs (commit time and owner GUID)

**Files:**
- Create: `files/secure-boot/owner-guid`
- Create: `files/secure-boot/efi-time-floor` (one decimal epoch; a placeholder until Task 5 sets the real value)
- Modify: `Containerfile` (`ARG` lines; the comment block and the sealing `RUN`: `GUID=…`, the four `sign-efi-sig-list` calls)
- Modify: `mise/tasks/seal-uki` (resolve and validate `SEAL_EPOCH` first, pass it as `--build-arg`)
- Modify: `scripts/parse-efi-auth.py` (add a `--owners` flag that prints each entry's owner GUID)

**Interfaces:**
- Produces: build arg `SEAL_EPOCH` on `Containerfile`; the `seal-uki` environment override `SEAL_EPOCH`; `files/secure-boot/owner-guid`; `parse-efi-auth.py --owners <file>`, which prints one line per signature entry: `owner <guid> type <x509|sha256>`.

- [ ] **Step 1: Record the baseline.** First load the intended input:

  ```shell
  mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1582-base'
  ```

  Then, under the lock, run `seal-uki` and copy the four `.auth` files out of `localhost/krytis:sealed-base`. Run `parse-efi-auth.py` on each (timestamps) and `parse-efi-auth.py --owners` (after Step 2's parser change, or with a throwaway one-liner for now). Keep the output for the PR body.
- [ ] **Step 2: Implement.**
  - **`owner-guid` file:** holds the GUID from Global Constraints.
  - **`Containerfile`:**
    - Add `ARG SEAL_EPOCH=` beside `ARG SEAL_SECURE_BOOT`.
    - Bind-mount `files/secure-boot/owner-guid` at `/run/owner-guid`.
    - Under `SEAL_SECURE_BOOT=true`, fail unless `SEAL_EPOCH` matches `^[1-9][0-9]*$`.
    - Set `GUID=$(cat /run/owner-guid)`, set `EFI_TS` from `SEAL_EPOCH` using `time.gmtime`, and pass `-t "$EFI_TS"` to all four `sign-efi-sig-list` calls.
    - Rewrite the comment block above the `RUN`. Name #1582. Say the commit time is for reproducibility and is ordered by GitHub's merge time on `main`, plus the floor for the transition (Global Constraints: replay). Say why the GUID is fixed: the random one changed every `.auth`, and `dbx-check`, `fetch-microsoft-dbx` and `parse-efi-auth.py` all skip it by default.
  - **`seal-uki`:** at the very top, before the `pull-keys` call:
    - If `SEAL_EPOCH` is set and `GITHUB_ACTIONS=true`, fail with `==> ERROR: SEAL_EPOCH can't be overridden in CI (#1582)`.
    - If `SEAL_EPOCH` is unset (`[ -z "${SEAL_EPOCH+set}" ]`), set it to the larger of `git log -1 --format=%ct 2>/dev/null` and the value in `files/secure-boot/efi-time-floor`. If the commit time can't be read, leave it empty so it fails below. If it is set, use it as given. An explicitly empty `SEAL_EPOCH=` is therefore validated and fails; it never falls back to the commit time.
    - Validate it against `^[1-9][0-9]*$`. On failure, exit with `==> ERROR: no valid commit time for the .auth EFI_TIME (#1582); run from a git checkout or set SEAL_EPOCH=<seconds>`.
    - Pass `--build-arg SEAL_EPOCH="${SEAL_EPOCH}"` to the phase 1 build.
  - **`parse-efi-auth.py`:** with `--owners`, print the owner GUID of each entry in the payload's signature lists. Without the flag, the output stays as it is (other callers depend on it).
- [ ] **Step 3: Verify.** Seal again under the lock, then check:
  - All four `.auth` timestamps equal `max(%ct, floor)` formatted with `python3 -c 'import time;print(time.strftime("%Y-%m-%d %H:%M:%S",time.gmtime(<epoch>)))'`. Check once with the placeholder floor below `%ct` (the result is `%ct`), and once with a temporary floor above it (the result is the floor).
  - `--owners` on `PK.auth`, `KEK.auth` and `db.auth` prints only `aff4e370-a0a3-4462-abe7-cf0e45636859`.
  - The payload of `dbx.auth` is byte-identical to `files/microsoft-uefi-certs/dbx.esl`, and its owners are unchanged.
  - Each of these exits 1 with the error above before `pull-keys` runs (no `==> [1/3]` line):
    - `GIT_DIR=/nonexistent mise run seal-uki`
    - `SEAL_EPOCH= mise run seal-uki` (set but empty)
    - `SEAL_EPOCH=abc mise run seal-uki`
    - `SEAL_EPOCH=0 mise run seal-uki`
    - `GITHUB_ACTIONS=true SEAL_EPOCH=1 mise run seal-uki`
- [ ] **Step 4: Commit**, with the matching `secure-boot.md` edits (Task 4 lists them): `fix(secure-boot): pin .auth EFI_TIME to commit time and fix owner GUID`

### Task 2: Rewrite timestamps and move the freshness check to a label

**Files:**
- Modify: `mise/tasks/seal-uki` (capture `SOURCE_ID` and `BASE_ID`; both builds: `--timestamp 1321009871`, the `seal-inputs` label, the pinning build args, a `--no-cache` flag)
- Create: `mise/lib/seal-inputs.sh` (`seal_inputs`, which prints the fingerprint)
- Modify: `Containerfile` (`ARG BASE_IMAGE`, `FROM ${BASE_IMAGE} AS base`)
- Modify: `Containerfile.seal-uki` (`ARG SEALED_BASE` in both `FROM` lines and the bind mount)
- Modify: `scripts/ensure-sealed-image.sh` (compare labels instead of `Created`)
- Modify: `.github/workflows/publish.yml` (the comment on "Build sealed image", which says freshness relies on `Created`)

**Interfaces:**
- Consumes: the `SEAL_EPOCH` value resolved in Task 1.
- Produces:
  - `seal-uki --no-cache`
  - `seal_inputs <source-id> <seal-epoch>`, which prints a hex sha256.
  - Label `org.starlit-os.krytis.seal-inputs=<that hex>` on `:sealed-base` and `:sealed`.
  - `ensure-sealed-image.sh` rule: `:sealed` is fresh when its `seal-inputs` label equals `seal_inputs` computed now, from the current `localhost/krytis-input:latest` ID and the epoch `seal-uki` would resolve. A missing label or a mismatch triggers a re-seal.

- [ ] **Step 1: Write the freshness checks first.** Add `mise/tasks/ensure-sealed-image-test`, a light static task with no seal, using throwaway images built `FROM scratch` with labels and a stub `seal-uki` on `PATH`, all in the private podman store described under the pinning case. Cases:
  - (a) Label equals the current fingerprint → no re-seal.
  - (b) A different `krytis-input` ID → re-seal.
  - (b2) The same `krytis-input` ID, but one other input changed → re-seal. Cover each: a certificate, `SEAL_EPOCH` (a new commit), `efi-time-floor`, `Containerfile.seal-uki`.
  - (c) No `:sealed` image → re-seal.
  - (d) `:sealed` without the label (an image from before this change) → re-seal.
  - (e) `:sealed` with `Created` in 2011 but a matching label → no re-seal. This is the regression case.

  Run it and confirm (a), (b2) and (e) fail against the current script.
- [ ] **Step 2: Implement.**
  - **`seal-uki`:** capture `SOURCE_ID` before phase 1 and `BASE_ID` after it, failing if either is empty. Build phase 1 with `--build-arg BASE_IMAGE=$SOURCE_ID` and phase 2 with `--build-arg SEALED_BASE=$BASE_ID`. On both builds, add `--timestamp 1321009871` and the `seal-inputs` `--label`. Parse `--no-cache` and pass it to both builds. Comment why this timestamp (every file from BuildStream already has it) and that the same value goes on both phases so the baked digest still matches.
  - **`ensure-sealed-image.sh`:** replace the `created_epoch` comparison with the label rule. Keep the explicit-ref path and the UKI-presence guard as they are.
  - **`publish.yml`:** update the step comment to say `push --sealed` skips re-sealing because the label matches, and that `chunkify` carries the label over.
- [ ] **Step 3: Verify.**
  - `mise run ensure-sealed-image-test` → all cases pass.
  - Under the lock: seal, then `mise run chunkify --tag localhost/krytis:sealed`, then confirm with `podman inspect` that the `seal-inputs` label survives.
  - Run `./scripts/ensure-sealed-image.sh` and confirm it does **not** re-seal and the image ID is unchanged.
  - Pinning, as a case in `ensure-sealed-image-test` (no keys needed, `SEAL_SECURE_BOOT=false`):
    - Build two runnable fixture images, A and B. `FROM scratch` won't do, because the real `Containerfile`s have `RUN` steps that need a shell. Each is `busybox` pinned by digest, plus:
      - `/usr/lib/clock-epoch` holding `1321009871` (the base stage checks it)
      - an executable `/usr/bin/bootc` stub that exits 0 (the base stage runs `bootc container lint`)
      - `/marker-A` or `/marker-B`

      With `SEAL_SECURE_BOOT=false`, the sealing `RUN`s in both files are no-ops, so the busybox shell is enough.
    - Tag the B image as both `localhost/krytis-input:latest` and `localhost/krytis:sealed-base`.
    - Build `Containerfile.seal-uki` with `--build-arg SEALED_BASE=<A's ID>` → the result contains `/marker-A` and not `/marker-B`.
    - Do the same for `Containerfile` (`--target sealed`) with `--build-arg BASE_IMAGE=<A's ID>`.
    - These tags are the real shared ones, so the whole test runs in a private podman store: export `CONTAINERS_STORAGE_CONF` pointing at a temporary `storage.conf` with its own `graphroot`/`runroot` under `mktemp -d`, removed on exit. It never touches the tags other threads use, and it needs no heavy lock.
  - `verify-composefs-digest --image localhost/krytis:sealed` passes before and after `chunkify`.
- [ ] **Step 4: Wire `ensure-sealed-image-test` into Static gates** (`checks.yml`, next to `tracking-scripts-test`). Commit with the `secure-boot.md` and `mise.md` edits: `fix(seal-uki): rewrite timestamps and track sealed freshness by label`

### Task 3: `seal-repro-test`

**Files:**
- Create: `mise/tasks/seal-repro-test`

**Interfaces:**
- Consumes: `seal-uki --no-cache` (Task 2).
- Produces: `mise run seal-repro-test [--keep]`, which exits 0 when identical and 1 otherwise. `--keep` keeps `$WORK` on success too and prints its path.

- [ ] **Step 1: Write the task.** `#MISE description="Seal twice with no cache and assert byte-identical signed outputs (#1582)"`.
  - Re-exec under `heavy-lock` if `KRYTIS_HEAVY_LOCK_HELD` isn't set, so both seals and every comparison run under one lock.
  - `seal-uki` always writes `localhost/krytis:sealed-base` and `:sealed`. Before the first seal, record the image ID each tag points at (or that it doesn't exist). An `EXIT` trap puts each tag back on its recorded ID, or removes the tag if there was none, whether the test passes, fails or is interrupted. The task header says so. While the test runs, nothing else can use those tags, because the lock is held. The two runs' images stay in storage, untagged, until `podman image prune`.
  - For each run, `a` then `b`:
    - Run `seal-uki --no-cache`.
    - Capture `ID_<run>_SEALED` and `ID_<run>_BASE` (`podman image inspect --format '{{.Id}}'`) right away. Fail if either is empty.
    - From those **IDs**, never the tags, extract these seven outputs into `$WORK/<run>/`:
      - `krytis.efi`
      - `systemd-bootx64.efi`
      - `PK.auth`, `KEK.auth`, `db.auth`, `dbx.auth`
      - `base.dump`, written by `compute-composefs-digest --write-dumpfile-to` with the same read-only image mount, `/var/tmp` bind and `--erofs-version` that `verify-composefs-digest` uses.
  - Fail if any of the seven is missing or empty, or if any extraction or dump command fails.
  - Compare each pair with `sha256sum`. On a mismatch, print the names that differ and `diff a/base.dump b/base.dump | head -40`, keep `$WORK` and print its path, then exit 1.
  - On success, print `==> seal-repro-test: PASS (7 outputs identical)` and remove `$WORK` unless `--keep` was given.
- [ ] **Step 2: See it fail without the timestamp rewrite.** At the tip, delete the two `--timestamp 1321009871` arguments from `mise/tasks/seal-uki` in the working tree only. Run the task and expect a FAIL on `krytis.efi` and `base.dump`, with a dump diff showing mtimes only. Restore the file with `git checkout -- mise/tasks/seal-uki`; `git status` must show it clean.
- [ ] **Step 3: See it pass at the tip.** `mise run seal-repro-test --keep` → `PASS (7 outputs identical)`. Keep the printed path for Step 4.
- [ ] **Step 4: Record what `--timestamp` changed.** Diff `base.dump` from Step 2's failing run (kept, because the test failed) against the one from Step 3 (kept by `--keep`). Then delete both work directories. Note in `secure-boot.md` whether inherited BuildStream files changed: they shouldn't, because they already carry `1321009871`. Note any path that did.
- [ ] **Step 5: Commit** with the doc entry: `test(seal-uki): add seal-repro-test`

### Task 4: Docs and the open issue bodies

**Files:**
- Modify `docs/skills/secure-boot.md`:
  - the #1329 section (it says only `systemd-bootx64.efi` is reproducible)
  - the `.auth` recipe near line 190 (`-t`, the fixed GUID)
  - the `--squash-all` / digest section (`--timestamp` and what it rewrites)
  - the section near line 483 that ties freshness to `Created` (now the label)
  - the dbx-update section: the replay risk for full writes, why commit time on `main` plus `EFI_TIME_FLOOR` keeps published times ordered, that only `main` can publish (#2053), and the rotation rule: `max(wall clock, EFI_TIME_FLOOR, newest published EFI_TIME) + 1`
- Modify: `docs/skills/mise.md` (the new tasks, and any freshness wording)
- Modify: `docs/SKILL.md` (the secure-boot row: `seal-repro-test`)
- Modify: `docs/design/secure-boot-testing.md` (add the new gates if it lists gates)

- [ ] **Step 1:** Find the claims that are now stale:

  ```shell
  git grep -n -E 'sign-efi-sig-list|random/uuid|wall.clock|reproducib|Created|ensure-sealed' -- docs ':!docs/plans/done'
  ```

  Edit each one where it stands instead of adding a correction beside it.
- [ ] **Step 2:** Check open issues for the old wording: `gh issue list --state open --search '<term> in:body'` for `EFI_TIME`, `reproducible` and `ensure-sealed`. Fix any body that states the old behaviour.
- [ ] **Step 3:** `mise run docs-links` → `docs-links passed.`
- [ ] **Step 4:** Put each edit in the commit of the code it describes (Tasks 1–3). Only use a separate `docs(secure-boot): …` commit for anything left over.

### Task 5: Full verification, the CI engine, PR

**Files:**
- Move: `docs/plans/2026-12-12-reproducible-sealed-uki.md` → `docs/plans/done/`

- [ ] **Step 1: Run the standard gate:**

  ```shell
  mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1582'
  ```

  The build runs lint and the image gates. Then run `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1582` → PASS.
- [ ] **Step 2: Seal that image and tag it, under one lock:** `seal-uki && podman tag localhost/krytis:sealed localhost/krytis:gh1582-sealed`. Then run each of these with `--image localhost/krytis:gh1582-sealed` where the task takes one; root steps go in a Rex pane:
  - `enroll-test` → PASS
  - `luks-boot-test` → PASS
  - `build-iso --sealed` + `iso-install-test --secure` → PASS
- [ ] **Step 3: Add the CI reproducibility switch.** Add a `workflow_dispatch` input `repro_test` (default false) to `publish.yml`. When it's set, the job runs `pull-keys` and `mise run seal-repro-test`, then stops before any push or promote. Only `main` can run the workflow (#2053), so this runs after merge (Step 5). The PR states that CI reproducibility isn't proven until then.
- [ ] **Step 4: Open the PR.**
  - In the final commit, set `files/secure-boot/efi-time-floor` to the UTC epoch of the expected merge day plus 7 days. If the merge slips past that day, raise it again before merging.
  - Move the plan to `docs/plans/done/` in the final commit.
  - Open the PR with `Closes #1582`.
  - In the body, include:
    - the baseline and final `parse-efi-auth.py` output
    - the local `seal-repro-test` FAIL and PASS runs
    - the `ensure-sealed-image-test` cases
    - the boot and test results from Steps 1–2
  - State the **Security Gate** (`EFI_TIME` source, `EFI_TIME_FLOOR` and replay, owner GUID) and the **Breakage Gate** (sealed-image freshness and the publish sequence) for the owner.
- [ ] **Step 5: Watch the PR to green** per AGENTS.md (CI, Codacy, five-round cap). After merge, the first real `publish.yml` run must:
  - keep the rechunked image (`push --sealed` logs no re-seal)
  - pass `verify-composefs-digest`

  Then dispatch `gh workflow run publish.yml --ref main -f repro_test=true` → `PASS (7 outputs identical)`, with "Record runner size" showing podman 5.7 (#2050). Note both runs on #1582. If the CI comparison fails, published images are still correct (`verify-composefs-digest` guards that). Reopen #1582 with the dump diff.
