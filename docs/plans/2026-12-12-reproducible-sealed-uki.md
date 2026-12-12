# Reproducible Sealed UKI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two `mise run seal-uki` runs on the same commit, with the same keys and no build cache, produce a byte-identical `/boot/EFI/Linux/krytis.efi`, `systemd-bootx64.efi` and `secureboot-keys/auto/*.auth` (#1582).

**Architecture:** The UKI differs only because its `.cmdline` carries the composefs digest of `sealed-base`, and that digest moves for three reasons. This plan pins all three. (1) The `EFI_TIME` in each `.auth` becomes the **source commit time** (`git log -1 --format=%ct`, the owner's decision of 2026-12-12), passed in as a build arg. (2) The random per-build signature-owner GUID becomes a fixed krytis GUID. (3) The mtimes the `sealed` stage writes are clamped with `podman build --timestamp`. A new `seal-repro-test` task seals twice and compares, so the result can't regress silently.

**Tech Stack:** `Containerfile` / `Containerfile.seal-uki` (podman/buildah), bash mise tasks, efitools `sign-efi-sig-list`, sbsigntools `sbsiglist`, `bootc container compute-composefs-digest`, `scripts/parse-efi-auth.py`.

**Spec:** issue #1582 (body plus the comments of 2026-11-10 and 2026-12-09) and the decision in its thread on 2026-12-12: the `.auth` `EFI_TIME` comes from the source commit time.

## Global Constraints

- `EFI_TIME` source is the committer time of `HEAD` (`%ct`, not `%at`). On `main`, `HEAD` is the merge commit, so its committer time is when it merged and never goes backwards across publishes. That's the property UEFI rollback protection needs for later key or full `dbx` replacements.
- The Authenticode signing time stays as #1576 set it (`SOURCE_DATE_EPOCH` = `db_crt`'s notBefore). Don't touch it.
- CI seals on `blacksmith-4vcpu-ubuntu-2404` with **podman 4.9.3 / buildah 1.33.7** (`publish.yml` `publish` job, `mise/tasks/seal-uki` header). Use only flags that version has. `--timestamp` has existed since buildah 1.20. `--source-date-epoch` and `--rewrite-timestamp` need podman 5.x, so **don't use them**.
- The mtime clamp value is `1321009871` (BuildStream's fixed `SOURCE_DATE_EPOCH`, already used by `mise/tasks/build-live-iso`). Every file from the BuildStream build already carries it, so the clamp only changes what the `sealed` stage writes.
- The fixed signature-owner GUID is `aff4e370-a0a3-4462-abe7-cf0e45636859`, stored in `files/secure-boot/owner-guid` (one line, no trailing whitespace beyond `\n`).
- `sign-efi-sig-list -t` takes `"YYYY-MM-DD HH:MM:SS"` in UTC (the format `mise/tasks/dbx-append` already uses and checks byte for byte). Convert epoch to that string with `python3` `time.gmtime`, not the image's uutils `date`; the `Containerfile` comment gives the reason.
- No `#` comments inside a `RUN` (the existing `Containerfile` note).
- Every seal and VM test is a heavy job: run it under `mise run heavy-lock --` (`AXEL.md`).
- Security Gate: the PR changes signing inputs. The owner reviews it before merge, as always.

## Review Focus

1. **A dirty tree or an uncommitted change seals with the commit time of `HEAD`.** Two seals of different content can then carry the same `EFI_TIME`. That's acceptable (nothing compares them), but `seal-uki` must still work with no git checkout at all (a tarball, `git` missing): it falls back to `SEAL_EPOCH=` unset → **fail loudly**, not seal with the wall clock. Test in Task 1.
2. **Shallow clone in CI.** `git log -1` works at depth 1, so this is only a check that `publish.yml`'s checkout still has `.git` at seal time. Covered by the CI run in Task 4.
3. **Machines enrolled from earlier images carry a wall-clock `EFI_TIME`** a few minutes to days *later* than their commit time. A future KEK-signed, non-append `db`/`dbx` replacement built from a commit made within that gap would be refused as a rollback. Nothing in the repo does a non-append user-mode write today (`dbx-append` is an append, which skips the check), so document this in `secure-boot.md` rather than code around it. Task 3.
4. **`--timestamp` on podman 4.9.3 versus 6.2 may clamp differently** (image config only, or also layer contents). Reproducibility is required per host, not across hosts, but `verify-composefs-digest` must pass on both. Task 2 runs the seal locally, Task 4 relies on the CI publish run.
5. **Build cache hides non-determinism.** A second seal that reuses podman's cache is trivially identical. `seal-repro-test` must seal with `--no-cache` both times. Task 2.

---

### Task 1: Pin the `.auth` inputs (commit time and owner GUID)

**Files:**
- Create: `files/secure-boot/owner-guid`
- Modify: `Containerfile` (the `ARG SEAL_SECURE_BOOT` line, the comment block above the sealing `RUN`, and that `RUN`: `GUID=…` and the four `sign-efi-sig-list` calls)
- Modify: `mise/tasks/seal-uki` (compute `SEAL_EPOCH`, pass it to the phase 1 build)

**Interfaces:**
- Produces: build arg `SEAL_EPOCH` (integer seconds, UTC) on `Containerfile`; `seal-uki` env override `SEAL_EPOCH` (for tests and Task 2); file `files/secure-boot/owner-guid`.

- [ ] **Step 1: Write the failing check.** Seal once on the current tree (`mise run heavy-lock -- mise run seal-uki`), then copy the four `.auth` files out of `localhost/krytis:sealed-base` (`podman run --rm -v …:/out:Z localhost/krytis:sealed-base cp -a /usr/lib/bootc/install/secureboot-keys/auto/. /out/`) and run `python3 scripts/parse-efi-auth.py` on each.
  Expected today: `timestamp` is the build wall-clock time, and the PK/KEK/db owner GUID is a random UUID. Write both values down for the PR body.
- [ ] **Step 2: Implement.**
  - `files/secure-boot/owner-guid` holds the GUID from Global Constraints.
  - `Containerfile`: add `ARG SEAL_EPOCH=` beside `ARG SEAL_SECURE_BOOT`. In the `RUN`: add a `--mount=type=bind,source=files/secure-boot/owner-guid,target=/run/owner-guid`. Fail when `SEAL_EPOCH` is empty under `SEAL_SECURE_BOOT=true` (`echo "FATAL: SEAL_EPOCH is unset …" >&2; exit 1`). Set `GUID=$(cat /run/owner-guid)`. Set `EFI_TS=$(python3 -c 'import time,sys; print(time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(int(sys.argv[1]))))' "$SEAL_EPOCH")`, and pass `-t "$EFI_TS"` to all four `sign-efi-sig-list` calls.
  - Update the comment block above the `RUN`. Name #1582, say why commit time (rollback protection must rise, so not `db_crt`'s notBefore), and say why a fixed GUID (the random one changed every `.auth`; nothing reads it back: `dbx-check`, `fetch-microsoft-dbx` and `parse-efi-auth.py` all skip it).
  - `mise/tasks/seal-uki`: before phase 1, `SEAL_EPOCH="${SEAL_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || true)}"`. If it's empty, print `==> ERROR: cannot read the commit time for the .auth EFI_TIME (#1582); run from a git checkout or set SEAL_EPOCH` and exit 1. Pass `--build-arg SEAL_EPOCH="${SEAL_EPOCH}"` to the phase 1 `podman build`.
- [ ] **Step 3: Verify.** Seal again and repeat Step 1's extraction.
  Expected: every `.auth` `timestamp` equals `date -u -d @"$(git log -1 --format=%ct)" '+%F %T'`, and every owner GUID is `aff4e370-a0a3-4462-abe7-cf0e45636859`. Then `SEAL_EPOCH= GIT_DIR=/nonexistent mise run seal-uki` must exit 1 with the error above before any `podman build` starts.
- [ ] **Step 4: Commit** (with Task 3's doc entry for this part, see the AGENTS.md skill mandate):
  `fix(secure-boot): pin .auth EFI_TIME to commit time and fix owner GUID`

### Task 2: Clamp sealed-stage mtimes and add the seal-twice gate

**Files:**
- Modify: `mise/tasks/seal-uki` (both `podman build` calls; a `--no-cache` flag)
- Create: `mise/tasks/seal-repro-test`

**Interfaces:**
- Consumes: Task 1's `SEAL_EPOCH` handling.
- Produces: `seal-uki --no-cache` (passes `--no-cache` to both builds); task `seal-repro-test` (no flags; exit 0 = identical, exit 1 = differs, printing which files differ and the dumpfile diff).

- [ ] **Step 1: Write the gate first.** `mise/tasks/seal-repro-test`, `#MISE description="Seal twice with no cache and assert byte-identical signed outputs (#1582)"`:
  - Run `mise run seal-uki --no-cache`. Extract `/boot/EFI/Linux/krytis.efi`, `/usr/lib/systemd/boot/efi/systemd-bootx64.efi` and `/usr/lib/bootc/install/secureboot-keys/auto/*.auth` from `localhost/krytis:sealed` into `$WORK/a`. Write `sealed-base`'s dumpfile to `$WORK/a.dump` with `bootc container compute-composefs-digest --write-dumpfile-to`, run the same way `verify-composefs-digest` runs it: a `/var/tmp` bind-mount checked for `O_TMPFILE`.
  - Repeat into `$WORK/b` and `$WORK/b.dump`.
  - Compare `sha256sum` of each pair. On any mismatch, print the differing names and `diff a.dump b.dump | head -40`, then exit 1. On success print `==> seal-repro-test: PASS (N files identical)`.
  - Keep `$WORK` under `/var/tmp/krytis-seal-repro-XXXXXX`; remove it on success, keep it and print its path on failure.
- [ ] **Step 2: Run it to see it fail.** `mise run heavy-lock -- mise run seal-repro-test`.
  Expected: FAIL on `krytis.efi` only (Task 1 already fixed the `.auth` files). The dumpfile diff lists the mtimes on `/tmp`, `/var`, `/var/tmp`, `/usr/lib/bootc/install/…` and `/usr/lib/systemd/boot/efi/…` that the issue records.
- [ ] **Step 3: Implement the clamp.** In `seal-uki`, add `--timestamp 1321009871` to both `podman build` calls, and parse a `--no-cache` flag into a `NO_CACHE` array passed to both. Comment why this value (BuildStream's epoch: nothing from BuildStream moves) and why not `--rewrite-timestamp` (podman 4.9.3 in CI lacks it).
- [ ] **Step 4: Run the gate to see it pass.** `mise run heavy-lock -- mise run seal-repro-test` → `PASS`.
  If it still fails, read the dumpfile diff before changing anything. Two likely causes: `--timestamp` not reaching the squashed layer, or a path whose content varies. Record what you find in `secure-boot.md`.
- [ ] **Step 5: Confirm the baked digest still verifies.** `seal-uki` step 3/3 (`verify-composefs-digest`) printed its pass line in both runs above. Also run `mise run verify-composefs-digest --image localhost/krytis:sealed` once by hand.
- [ ] **Step 6: Commit** with the doc entry: `fix(seal-uki): clamp sealed-stage mtimes and add seal-repro-test`

### Task 3: Docs and the open issue bodies

**Files:**
- Modify: `docs/skills/secure-boot.md`: the #1329 section (`## Sign with systemd-sbsign and a pinned SOURCE_DATE_EPOCH…`, which says only `systemd-bootx64.efi` is reproducible), the `.auth` recipe near line 190 (add `-t`, the fixed GUID), the `--squash-all` / digest section (the `--timestamp` clamp), and the "Updating an enrolled machine's dbx" section (enrolled machines carry wall-clock `EFI_TIME`s from earlier images, Review Focus 3).
- Modify: `docs/SKILL.md` secure-boot row (mention `mise run seal-repro-test`)
- Modify: `docs/design/secure-boot-testing.md`, if it lists boot-chain gates (add `seal-repro-test`)

- [ ] **Step 1:** Grep for the old claims before editing: `git grep -n -E 'sign-efi-sig-list|random/uuid|wall.clock|reproducib' -- docs ':!docs/plans/done'`. Edit each stale statement where it is, rather than appending a correction beside it (AGENTS.md § how rot gets in).
- [ ] **Step 2:** `gh issue list --state open --search 'EFI_TIME in:body'` and `… 'reproducible in:body'`. Fix bodies that state the old behaviour.
- [ ] **Step 3:** `mise run docs-links` → `docs-links passed.`
- [ ] **Step 4:** Fold these edits into the Task 1 and Task 2 commits, each with the code it describes. Only use a separate `docs(secure-boot): …` commit for anything not tied to either.

### Task 4: Boot-chain verification, PR, archive the plan

**Files:**
- Move: `docs/plans/2026-12-12-reproducible-sealed-uki.md` → `docs/plans/done/`

- [ ] **Step 1:** `mise run heavy-lock -- mise run enroll-test` → PASS. The `.auth` files with the new `-t` and GUID still enroll, and the signed loader boots under enforcement.
- [ ] **Step 2:** `mise run heavy-lock -- mise run luks-boot-test` → PASS. The UKI's baked digest matches the sealed image.
- [ ] **Step 3:** Build the sealed ISO and run `mise run heavy-lock -- mise run iso-install-test --secure` → PASS.
- [ ] **Step 4:** Move the plan to `docs/plans/done/` in the final commit. Open the PR (`Closes #1582`). In the body, give the before/after `parse-efi-auth.py` output, both `seal-repro-test` runs (FAIL, then PASS), and the three test results, and call out the Security Gate: a new `EFI_TIME` source and a fixed owner GUID.
- [ ] **Step 5:** Watch the PR to green per AGENTS.md (CI, Codacy, five-round cap). The first `publish.yml` run after merge is the real CI seal on podman 4.9.3. Check that its `verify-composefs-digest` step passed, and note the result on #1582.
