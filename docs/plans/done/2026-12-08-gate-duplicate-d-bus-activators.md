# Gate duplicate D-Bus activators

Tracked in [Krytis #1858](https://github.com/starlit-os/krytis/issues/1858). Background is in `docs/skills/desktop.md` § Two activation files for one D-Bus name. Revised after entrapta's review (2026-12-08), then implemented.

## Why

Two activation files with the same `Name=` install side by side under different file names. Nothing collides, and the bus then activates either one. #1649 shipped Luciole's and Nautilus's `org.freedesktop.FileManager1` activators together, and "Show in Folder" went to Luciole. #1857 (merged 2026-12-02) fixed that case: `config/file-manager-default.bst` removes Nautilus's file at compose time with plain `rm`. The next package that claims a name already in the image would bring the problem back with no warning.

## Which directories the buses search

Checked inside the tested image:

- `/usr/share/dbus-1/session.conf` uses only `<standard_session_servicedirs/>`, and `system.conf` uses only `<standard_system_servicedirs/>`. `grep -rln servicedir /usr/share/dbus-1 /etc/dbus-1` matches only those two files. `/etc/dbus-1/` holds `session.conf`, `system.conf` and `system.d/`, none of which adds a `<servicedir>`.
- The bus daemon is reference `dbus-daemon` (`/usr/bin/dbus-daemon`; no dbus-broker).
- `/usr/local` points to `/var/usrlocal` (runtime state, empty in the image). `/lib/dbus-1/system-services` and `/usr/local/share/dbus-1` don't exist.
- So in the image, the session bus searches `/usr/share/dbus-1/services`, and the system bus searches `/usr/share/dbus-1/system-services`. These two are required. `/etc` is out of scope because no shipped config searches it.
- After Codacy's review on #1982, the gate also scans dbus-daemon's other standard dirs **when they exist**: `/usr/local/share/dbus-1/services`, `/usr/local/share/dbus-1/system-services` and `/lib/dbus-1/system-services`. It compares names across every directory of a bus. None exists today, so fixtures 5 and 6 below cover the cross-directory case.

## Design (as implemented)

- `mise/tasks/dbus-activation-check`: bash, one `podman run --rm --network none --entrypoint sh`, about 1 s. Modelled on `swap-audit`.
- `--image <tag>`, default `localhost/krytis:latest`. mise passes the flag both as `usage_image` and in `"$@"`. A raw call (`./mise/tasks/dbus-activation-check --image <tag>`) only has `"$@"`, so the task parses `"$@"` as well. `mise/tasks/build` calls it raw **with no arguments**, so it gets the default. An unknown argument exits 2.
- The container runs the image **ID** taken from `podman image inspect`, not the tag, so a retag between inspect and run can't swap the scanned image (Codacy on #1982).
- In the container, the scan (`set -eu`) prints one `bus<TAB>name<TAB>file` record per `*.service` file with a `Name=` in its `[D-BUS Service]` group, then `@@END <n>`.
- **Fails on:**
  - **duplicate:** the same name declared by two or more files on one bus. It lists every file. The same name on different buses passes.
  - **scan error:** the image is missing; the container or scan exits non-zero (a missing directory, a `sed` error); a searched directory yields no `Name=`; or the record count doesn't match the `@@END` marker. A scan that fails before emitting any record is never read as "no duplicates".
- Not checked (dropped in review): a `.service` file without `Name=`, and a system-bus file name that isn't `<Name>.service`.
- Out of reach: Flatpak-exported activators (runtime state). The task header and desktop.md say so.

## Steps

- [x] Write `mise/tasks/dbus-activation-check` (executable). `bash -n` and `mise x shellcheck@0.11.0 -- shellcheck` are clean.
- [x] Wire it into `mise/tasks/build` directly after `portal-routing-check`, with a "Same cost class" comment, and add it to the `#MISE description`. `swap-audit` stays last, so "the last gate of `mise run build`" in `docs/skills/swap-tuning.md` and `elements/config/swap.bst` stays true.
- [x] Positive and negative runs, all against one immutable base image ID (below).
- [x] Docs, in the same commit:
  - `AGENTS.md` § Mandatory Gates → Verification: both gate lists;
  - `docs/skills/mise.md`: the standard-workflow block, the `--force` re-run list, the `→` chain, the "gates take it directly" `--image` list, and the Desktop / session row of the task table;
  - `docs/skills/ci-runner.md`: the list of image gates only publish runs;
  - `docs/skills/desktop.md` § Two activation files for one D-Bus name: "no gate catches it" is replaced by the gate, and a new paragraph covers the directories searched, same-bus semantics, scan errors and Flatpak exports. The manual `grep | uniq -d` is removed; the `busctl` runtime-owner check stays;
  - `docs/SKILL.md`: a router row for a `dbus-activation-check` failure.
- [x] `mise run docs-links` passes. `mise run build-changed --dry-run` lists every path as `not a BuildStream input` ("Nothing to build").
- [x] Open issues: `gh issue list --state open --search 'FileManager1 in:body'` matches #1845 and #1858. #1845's checklist line is a live-system `grep` for its trial, which is still valid, so no edit.
- [x] No `mise run build` and no `boot-test`. No image input changes: no element, `files/`, `patches/`, `include/` or `Containerfile*`. Per AGENTS.md, a change to the image gates is verified by running the changed task.
- [x] Archive this plan to `docs/plans/done/`.
- [ ] PR with `Closes #1858`. Watch CI and Codacy (AGENTS.md § After opening a PR). Merge is the owner's.

## Results (2026-12-08)

**Tested image.** `localhost/krytis:latest`, ID `321e7e859142…`, built 2026-12-07. Its `/usr/lib/os-release` has `IMAGE_VERSION=26.08.202612071420` and `KRYTIS_COMMIT=5209b1ad74ce` (#1955, on `origin/main`). The last image-input commit on `origin/main` (`git log -1 --first-parent origin/main -- <generate-image-version's IMAGE_INPUTS>`) is `de5158a82c0b` (202612081828). So the tested image is **seven image-input merges behind main**: #1954, #1935, #1959 (luciole track), #1965 (xdp-umbriel track), #1956, #1968 and #1973. `ghcr.io/starlit-os/krytis:latest` was older still (created 2026-12-05). No fresh build was made, because melog's swap was full and another thread's VM was running. None of those seven merges is expected to add a `.service` file, but this run is not proof that main's tip passes. The first `mise run build` on main after merge runs the gate.

The fixtures are one-layer images `FROM 321e7e859142`, built with `podman build --network none` and deleted afterwards. The table reflects the second pass, after the Codacy fixes (ID-based run, optional dirs). The first pass gave the same results for every run except fixtures 5 and 6, which were added in the second.

| Run | Invocation | Expect | Result |
| --- | --- | --- | --- |
| Raw, no arguments (as `build` calls it) | `./mise/tasks/dbus-activation-check` | pass | PASSED: session 32, system 30 activation files, exit 0 |
| Explicit image ID | `mise run dbus-activation-check --image 321e7e859142` | pass | PASSED, same counts, exit 0 |
| Session duplicate: adds `services/org.freedesktop.FileManager1.service` (`Name=org.freedesktop.FileManager1`), next to Luciole's | `mise run … --image localhost/krytis:gh1858-fixture1` | fail | FAILED, exit 1: "2 files declare org.freedesktop.FileManager1 on the session bus", listing `dev.noctalia.luciole.FileManager1.service` and `org.freedesktop.FileManager1.service` |
| System **duplicate declarations** in one directory: adds `system-services/fi.w1.wpa_supplicant1-dup.service` with the name of the existing `fi.w1.wpa_supplicant1.service` | `… --image …-fixture2` | fail | FAILED, exit 1: "2 files declare fi.w1.wpa_supplicant1 on the system bus", listing both files |
| Same name on different buses: adds `services/fi.w1.wpa_supplicant1.service`, while the system bus already has that name | `… --image …-fixture3` | pass | PASSED: session 33, system 30, exit 0 |
| Scan error before any record: `/usr/share/dbus-1/services` deleted | `… --image …-fixture4` | fail | FAILED, exit 1: "no directory /usr/share/dbus-1/services", then "the scan inside the image exited 3; no result to compare" |
| Cross-directory system duplicate, both filenames valid: adds `/usr/lib/dbus-1/system-services/fi.w1.wpa_supplicant1.service` (`/lib` -> `usr/lib`) next to `/usr/share/dbus-1/system-services/fi.w1.wpa_supplicant1.service` | `… --image …-fixture5` | fail | FAILED, exit 1: "2 files declare fi.w1.wpa_supplicant1 on the system bus", listing the `/usr/share` and `/lib` files |
| Optional dir present with a unique name: `/usr/lib/dbus-1/system-services/org.example.Unique1.service` | `… --image …-fixture6` | pass | PASSED: system 31, exit 0 |
| Missing image | `./mise/tasks/dbus-activation-check --image localhost/krytis:gh1858-nonexistent` | fail | FAILED, exit 1: "no such image" |
| Raw `--image=` form | first pass: `--image=…-fixture1`; second pass: `--image=321e7e859142` | fail / pass | exit 1 / PASSED, exit 0 |
| Unknown argument | `./mise/tasks/dbus-activation-check --tag x` | error | exit 2: "unknown argument '--tag'" |

## Risks

- **False positive on a legitimate pair.** No intended duplicate exists. If one ever appears, the fix is to delete one file, not an allowlist.
- **Rollback of #1857.** Reverting the #1857 commit also restores `luciole.bst`'s deletion of its own activator, so the gate stays green. A partial rollback now fails loudly.
- **A future config that adds a `<servicedir>`** (for example a drop-in under `session.d`) would put a directory outside the gate's scan. The task header and desktop.md name the two directories and why, so a change there should update the gate.
