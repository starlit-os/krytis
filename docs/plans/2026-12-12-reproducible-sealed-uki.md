# Reproducible Sealed UKI Implementation Plan

> **For agentic workers:** Work task by task and tick each checkbox (`- [ ]`) as you go. Where the harness offers it, superpowers:subagent-driven-development or superpowers:executing-plans fits this plan; neither is required.

**Goal:** Two `mise run seal-uki` runs on the same commit, with the same keys and no build cache, produce a byte-identical `/boot/EFI/Linux/krytis.efi`, `systemd-bootx64.efi` and `secureboot-keys/auto/{PK,KEK,db,dbx}.auth` (#1582). Nothing that already depends on the sealed image breaks.

**Architecture:** The UKI differs between seals only because its `.cmdline` carries the composefs digest of `sealed-base`, and three inputs to that digest change on every seal:

1. The `EFI_TIME` in each `.auth` becomes the **source commit time** (`git log -1 --format=%ct`, the owner's decision of 2026-12-12), passed in as a build arg.
2. The random per-build signature-owner GUID becomes a fixed krytis GUID.
3. The mtimes in the sealed image are rewritten with `podman build --timestamp`.

`--timestamp` also sets the image's `Created` time, and `scripts/ensure-sealed-image.sh` decides whether `:sealed` is out of date by comparing `Created`. So the freshness check moves to an image label that records which `:latest` the seal was made from. A new `seal-repro-test` task seals twice and compares, so reproducibility can't regress silently.

**Tech Stack:** `Containerfile` / `Containerfile.seal-uki` (podman/buildah), bash mise tasks, `scripts/ensure-sealed-image.sh`, efitools `sign-efi-sig-list`, sbsigntools `sbsiglist`, `bootc container compute-composefs-digest`, `scripts/parse-efi-auth.py`, `.github/workflows/publish.yml`.

**Spec:** issue #1582 (body plus the comments of 2026-11-10 and 2026-12-09), the owner's decision on 2026-12-12 that the `.auth` `EFI_TIME` comes from the source commit time, and the reviews on PR #2045 (entrapta and Codacy).

## Global Constraints

- **`EFI_TIME` source** is the committer time of `HEAD` (`%ct`, not `%at`). That makes seals reproducible, and the time *normally* rises from one publish to the next. **It is not guaranteed to rise.** Git allows equal or backdated committer times, and an older revision can be republished. UEFI §8.2 requires a strictly newer time for an authenticated non-append write, so Task 3 enforces the ordering at publish rather than assuming it.
- **`SEAL_EPOCH` contract.** A git checkout supplies the default (`%ct` of `HEAD`). An explicit `SEAL_EPOCH` (a positive decimal integer) is allowed for local seals from a source archive. In CI (`GITHUB_ACTIONS=true`) an explicit value is refused, so a published seal always uses the commit time. A missing, empty or malformed value fails **before** `pull-keys` and before any `podman build`.
- **Authenticode signing time** stays as #1576 set it (`SOURCE_DATE_EPOCH` = `db_crt`'s notBefore). Don't touch it.
- **CI's podman.** CI seals on `blacksmith-4vcpu-ubuntu-2404` with **podman 4.9.3 / buildah 1.33.7**. Use only flags that version has: `--timestamp` yes; `--source-date-epoch` and `--rewrite-timestamp` no. In buildah 1.33.7, `--timestamp` rewrites every nonzero timestamp in the squashed layer, inherited files included, and also sets `Created`.
- **Timestamp value** is `1321009871` (BuildStream's `SOURCE_DATE_EPOCH`, also used by `mise/tasks/build-live-iso`). Both `seal-uki` phases use the same value. Keep the two-phase build and both composefs digest checks in `verify-composefs-digest` as they are.
- **Fixed signature-owner GUID** is `aff4e370-a0a3-4462-abe7-cf0e45636859`, stored in `files/secure-boot/owner-guid`. It applies to the entries krytis generates: PK, KEK, and every db entry, including the Microsoft certificates added to db. `dbx.auth` signs `files/microsoft-uefi-certs/dbx.esl` as it is, so its entries keep Microsoft's owner GUIDs. That's unchanged.
- **New image labels:**
  - `org.starlit-os.krytis.seal-source`: the image ID of the `localhost/krytis:latest` that was sealed.
  - `org.starlit-os.krytis.efi-time`: the `SEAL_EPOCH` used for the `.auth` files.
  - `org.starlit-os.krytis.seal-revision`: `git rev-parse HEAD`, or `unknown` when sealing from a source archive. Published images carry no revision label today (`skopeo inspect --config` on `ghcr.io/starlit-os/krytis:sealed`, 2026-12-12), so this one is new.
  - `org.starlit-os.krytis.auth-sha256`: `sha256sum` of `PK.auth`, `KEK.auth`, `db.auth` and `dbx.auth` concatenated in that order. Phase 2 sets it, from the files in `:sealed-base`.

  The first three are set on both `seal-uki` phases; `auth-sha256` is set on phase 2 only. `chunkify` carries them over, because it passes the source config through (`CHUNKAH_CONFIG_STR`) and drops only the `ostree.*` labels.
- **`sign-efi-sig-list -t`** takes `"YYYY-MM-DD HH:MM:SS"` in UTC, the format `mise/tasks/dbx-append` already uses and checks byte for byte. Convert the epoch with `python3` `time.gmtime`, not uutils `date`.
- **Containerfile rule:** no `#` comments inside a `RUN`.
- **Heavy jobs:**
  - Run every seal, build and VM test under `mise run heavy-lock --`.
  - Tag issue images inside the same locked command (`localhost/krytis:gh1582`, `:gh1582-sealed`).
  - Run root steps in a Rex pane (`AXEL.md` § Root steps run in a Rex pane).
- **Gates:** Security Gate (new signing inputs) and Breakage Gate (boot path and OCI assembly) both apply. Stop for the owner at the PR, before merge.

## Review Focus

1. **Every caller of `ensure-sealed-image.sh` must still work:** `push --sealed`, `build-iso --sealed`, and `publish.yml`'s seal → `chunkify` → `push --sealed` sequence. With `--timestamp`, `Created` is 2011, so the old check would re-seal on every run. In `publish.yml` that means pushing a single-layer image instead of the rechunked one that was verified. Task 2 owns this.
2. **Ordering of published `EFI_TIME`s:** equal or backdated commit times, a republished older revision, and a manual `SEAL_EPOCH`. Task 3 owns this.
3. **Image tags are mutable**, and another thread can load over `:latest` or `:sealed` mid-test. `seal-repro-test` compares image IDs it captured itself, and holds the heavy lock through both seals. Task 4.
4. **A comparison can pass when both runs omit the same file.** `seal-repro-test` requires its seven outputs by name and checks that each is nonempty. Task 4.
5. **Machines enrolled from earlier images** carry wall-clock `EFI_TIME`s, usually minutes to days later than their commit time. Task 3's publish check compares against the last published `efi-time` label. Images from before this change have no label, and the check can't see their wall-clock times. Task 5 documents that transition: any future non-append rotation has to prove its time is later than the last accepted one.

---

### Task 1: Pin the `.auth` inputs (commit time and owner GUID)

**Files:**
- Create: `files/secure-boot/owner-guid`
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
    - Rewrite the comment block above the `RUN`. Name #1582. Say the commit time is for reproducibility and isn't guaranteed to rise (Task 3 enforces that). Say why the GUID is fixed: the random one changed every `.auth`, and `dbx-check`, `fetch-microsoft-dbx` and `parse-efi-auth.py` all skip it by default.
  - **`seal-uki`:** at the very top, before the `pull-keys` call:
    - If `SEAL_EPOCH` is set and `GITHUB_ACTIONS=true`, fail with `==> ERROR: SEAL_EPOCH can't be overridden in CI (#1582)`.
    - If `SEAL_EPOCH` is unset (`[ -z "${SEAL_EPOCH+set}" ]`), set it from `git log -1 --format=%ct 2>/dev/null || true`. If it is set, use it as given. An explicitly empty `SEAL_EPOCH=` is therefore validated and fails; it never falls back to the commit time.
    - Validate it against `^[1-9][0-9]*$`. On failure, exit with `==> ERROR: no valid commit time for the .auth EFI_TIME (#1582); run from a git checkout or set SEAL_EPOCH=<seconds>`.
    - Pass `--build-arg SEAL_EPOCH="${SEAL_EPOCH}"` to the phase 1 build.
  - **`parse-efi-auth.py`:** with `--owners`, print the owner GUID of each entry in the payload's signature lists. Without the flag, the output stays as it is (other callers depend on it).
- [ ] **Step 3: Verify.** Seal again under the lock, then check:
  - All four `.auth` timestamps equal `python3 -c 'import time;print(time.strftime("%Y-%m-%d %H:%M:%S",time.gmtime(<%ct>)))'`.
  - `--owners` on `PK.auth`, `KEK.auth` and `db.auth` prints only `aff4e370-a0a3-4462-abe7-cf0e45636859`.
  - The payload of `dbx.auth` is byte-identical to `files/microsoft-uefi-certs/dbx.esl`, and its owners are unchanged.
  - Each of these exits 1 with the error above before `pull-keys` runs (no `==> [1/3]` line):
    - `GIT_DIR=/nonexistent mise run seal-uki`
    - `SEAL_EPOCH= mise run seal-uki` (set but empty)
    - `SEAL_EPOCH=abc mise run seal-uki`
    - `SEAL_EPOCH=0 mise run seal-uki`
    - `GITHUB_ACTIONS=true SEAL_EPOCH=1 mise run seal-uki`
- [ ] **Step 4: Commit**, with the matching `secure-boot.md` edits (Task 5 lists them): `fix(secure-boot): pin .auth EFI_TIME to commit time and fix owner GUID`

### Task 2: Rewrite timestamps and move the freshness check to a label

**Files:**
- Modify: `mise/tasks/seal-uki` (both builds: `--timestamp 1321009871`, both labels, a `--no-cache` flag)
- Modify: `scripts/ensure-sealed-image.sh` (compare labels instead of `Created`)
- Modify: `.github/workflows/publish.yml` (the comment on "Build sealed image", which says freshness relies on `Created`)

**Interfaces:**
- Consumes: the `SEAL_EPOCH` value resolved in Task 1.
- Produces:
  - `seal-uki --no-cache`
  - Labels `org.starlit-os.krytis.seal-source=<podman image inspect --format '{{.Id}}' localhost/krytis:latest>` and `org.starlit-os.krytis.efi-time=<SEAL_EPOCH>` and `org.starlit-os.krytis.seal-revision=<sha|unknown>` on `:sealed-base` and `:sealed`, plus `org.starlit-os.krytis.auth-sha256=<hex>` on `:sealed`.
  - `ensure-sealed-image.sh` rule: `:sealed` is fresh when its `seal-source` label equals the current `:latest` image ID. A missing label or a mismatch triggers a re-seal.

- [ ] **Step 1: Write the freshness checks first.** Add `mise/tasks/ensure-sealed-image-test`, a light static task with no seal, using throwaway images built `FROM scratch` with labels and a stub `seal-uki` on `PATH`. Cases:
  - (a) Label equals the `:latest` ID → no re-seal.
  - (b) Label differs → re-seal.
  - (c) No `:sealed` image → re-seal.
  - (d) `:sealed` without the label (an image from before this change) → re-seal.
  - (e) `:sealed` with `Created` in 2011 but a matching label → no re-seal. This is the regression case.

  Run it and confirm (a) and (e) fail against the current script.
- [ ] **Step 2: Implement.**
  - **`seal-uki`:** read the `:latest` ID before phase 1. On both builds, add `--timestamp 1321009871` and the three `--label`s. After phase 1, hash the four `.auth` files out of `:sealed-base` and add `auth-sha256` to phase 2. Parse `--no-cache` and pass it to both builds. Comment why this timestamp (every file from BuildStream already has it) and why not `--rewrite-timestamp` (podman 4.9.3).
  - **`ensure-sealed-image.sh`:** replace the `created_epoch` comparison with the label rule. Keep the explicit-ref path and the UKI-presence guard as they are.
  - **`publish.yml`:** update the step comment to say `push --sealed` skips re-sealing because the label matches, and that `chunkify` carries the label over.
- [ ] **Step 3: Verify.**
  - `mise run ensure-sealed-image-test` → all five cases pass.
  - Under the lock: seal, then `mise run chunkify --tag localhost/krytis:sealed`, then confirm with `podman inspect` that all four labels survive.
  - Run `./scripts/ensure-sealed-image.sh` and confirm it does **not** re-seal and the image ID is unchanged.
  - `verify-composefs-digest --image localhost/krytis:sealed` passes before and after `chunkify`.
- [ ] **Step 4: Wire `ensure-sealed-image-test` into Static gates** (`checks.yml`, next to `tracking-scripts-test`). Commit with the `secure-boot.md` and `mise.md` edits: `fix(seal-uki): rewrite timestamps and track sealed freshness by label`

### Task 3: Enforce `EFI_TIME` ordering at publish

**Files:**
- Create: `mise/tasks/efi-time-order-check`
- Modify: `.github/workflows/publish.yml` (a step after "Build sealed image" and before "Push sealed version tag")

**Interfaces:**
- Consumes: the `org.starlit-os.krytis.efi-time`, `seal-revision` and `auth-sha256` labels from Task 2.
- Produces: `mise run efi-time-order-check --image <local> --published <ref>`, which exits 0 or 1.

**Policy:**
- Pass when the new `efi-time` is **greater** than the `efi-time` of the published `ghcr.io/starlit-os/krytis:sealed`.
- Also pass when the two are **equal, the `seal-revision` labels match, and the `auth-sha256` labels match**. That's a reproducible rebuild: the same commit and byte-identical authenticated updates. `unknown` never counts as a matching revision. The same commit sealed with rotated keys gives a different `auth-sha256`, so it fails.
- Pass, with a warning that names Review Focus 5, when the published image has no `efi-time` label (published before this change).
- Fail in every other case, printing both times and both revisions.
- **Recovery** from a failure is a new merge to `main`, which gets a fresh committer time. Document that in the task header and in `secure-boot.md`.

- [ ] **Step 1: Write the check's own test first.** Add a `--self-test` mode with label-only `FROM scratch` images covering newer; equal + same revision + same `auth-sha256`; equal + same revision + different `auth-sha256` (rotated keys); equal + different revision; older; and published without the labels. Run it and see it fail.
- [ ] **Step 2: Implement the task.** Read the published labels with `skopeo inspect --config docker://…`, and the local ones with `podman inspect`.
- [ ] **Step 3: Verify.**
  - `mise run efi-time-order-check --self-test` → all cases pass.
  - Then run it against the real published `:sealed` with a local seal → pass (the warning case, the first time).
- [ ] **Step 4: Add the `publish.yml` step**, gated on `env.PUBLISH_SEALED == 'true'`. Commit: `ci(publish): refuse a sealed publish whose EFI_TIME goes backwards`

### Task 4: `seal-repro-test`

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

### Task 5: Docs and the open issue bodies

**Files:**
- Modify `docs/skills/secure-boot.md`:
  - the #1329 section (it says only `systemd-bootx64.efi` is reproducible)
  - the `.auth` recipe near line 190 (`-t`, the fixed GUID)
  - the `--squash-all` / digest section (`--timestamp` and what it rewrites)
  - the section near line 483 that ties freshness to `Created` (now the label)
  - the dbx-update section (`EFI_TIME` ordering, the Task 3 check, and the transition for machines enrolled from images before this change)
- Modify: `docs/skills/mise.md` (the new tasks, and any freshness wording)
- Modify: `docs/SKILL.md` (the secure-boot row: `seal-repro-test`, `efi-time-order-check`)
- Modify: `docs/design/secure-boot-testing.md` (add the new gates if it lists gates)

- [ ] **Step 1:** Find the claims that are now stale:

  ```shell
  git grep -n -E 'sign-efi-sig-list|random/uuid|wall.clock|reproducib|Created|ensure-sealed' -- docs ':!docs/plans/done'
  ```

  Edit each one where it stands instead of adding a correction beside it.
- [ ] **Step 2:** Check open issues for the old wording: `gh issue list --state open --search '<term> in:body'` for `EFI_TIME`, `reproducible` and `ensure-sealed`. Fix any body that states the old behaviour.
- [ ] **Step 3:** `mise run docs-links` → `docs-links passed.`
- [ ] **Step 4:** Put each edit in the commit of the code it describes (Tasks 1–4). Only use a separate `docs(secure-boot): …` commit for anything left over.

### Task 6: Full verification, the CI engine, PR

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
- [ ] **Step 3: Test reproducibility on CI's podman before merge.** Add a `workflow_dispatch` input `repro_test` to `publish.yml`. When it's set, the job runs `pull-keys` and `mise run seal-repro-test`, then stops before any push. Run it on the branch with `gh workflow run publish.yml --ref 1582-make-sealed-uki-reproducible -f repro_test=true` → `PASS (7 outputs identical)` on podman 4.9.3.
- [ ] **Step 4: Open the PR.**
  - Move the plan to `docs/plans/done/` in the final commit.
  - Open the PR with `Closes #1582`.
  - In the body, include:
    - the baseline and final `parse-efi-auth.py` output
    - the `seal-repro-test` FAIL and PASS runs, both local and CI
    - the five `ensure-sealed-image-test` cases
    - `efi-time-order-check --self-test`
    - the boot and test results from Steps 1–2
  - State the **Security Gate** (`EFI_TIME` source, owner GUID, publish ordering check) and the **Breakage Gate** (sealed-image freshness and the publish sequence) for the owner.
- [ ] **Step 5: Watch the PR to green** per AGENTS.md (CI, Codacy, five-round cap). After merge, the first real `publish.yml` run must:
  - keep the rechunked image (`push --sealed` logs no re-seal)
  - pass `efi-time-order-check`
  - pass `verify-composefs-digest`

  Note the run on #1582.
