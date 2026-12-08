# Restore missing element license files

Tracked in [Krytis #1976](https://github.com/starlit-os/krytis/issues/1976). The rule is in `docs/skills/bst.md` § Overriding `install-commands` on a buildsystem element replaces the real install step.

## Why

freedesktop-sdk's project-wide `elements: <kind>: config: install-commands: (>):` block appends `%{install-extra}` (the license harvester from freedesktop-sdk's own `include/install-extra.yml`) to the **default** `install-commands` of `cmake`, `autotools`, `make`, `makemaker`, `meson` and `pyproject`. A plain `install-commands:` list replaces that default, harvest included. `kind: manual` never gets the append. Either way the artifact has no `/usr/share/licenses/krytis/<name>/`, with no warning.

## What the survey found (2026-12-08, `origin/main` `fe1a9376`)

Method: parse every `elements/**/*.bst` as YAML (so comments don't count), and list those whose `config: install-commands` doesn't contain `install-extra`. Then classify each by kind, whether it's a plain list or `(>):`, its source kinds, and whether it reaches the image (`mise run bst show --deps run --format '%{name}' oci/krytis/stack.bst`). The image check used `localhost/krytis:latest` (built 2026-12-07): `ls /usr/share/licenses/krytis/` has 41 directories and none for any element listed below.

**A. Buildsystem kind with a plain list. Same bug as the issue. Four elements, not three. Fixed in this PR:**

| Element | Kind | In image | Notes |
| --- | --- | --- | --- |
| `core/sudo-rs.bst` | `make` | yes | Also the junction override for `freedesktop-sdk.bst:components/sudo.bst` (`elements/freedesktop-sdk.bst`) |
| `core/uutils-coreutils.bst` | `make` | yes | |
| `desktop/xdg-utils.bst` | `autotools` | yes | |
| `desktop/ananicy-cpp.bst` | `cmake` | yes | **Missed by the issue.** Its `config:` comment (lines 107-113) says the harvest "is auto-appended after this whole list … so it must NOT be listed here too". That's the old, wrong claim. `mise run bst show --deps none --format '%{config}' desktop/ananicy-cpp.bst` shows no `COPYING*`/`LICEN*` loop, while `desktop/nlohmann-json.bst` has one. bst.md's inventory missed it because its grep dropped files containing the string `install-extra`, and this element only has it in a comment. |

The `(>):` elements (`core/openssh.bst`, `desktop/kmscon.bst`, `desktop/mesa-all-codecs.bst`, `desktop/solaar.bst`, `dev/qemu.bst`, `overrides/plymouth.bst`) are fine, because they extend the default list.

**B. `kind: manual` with third-party sources, in the image, no `%{install-extra}`. Nine elements.** bst.md line ~218 already says "Always end a `kind: manual` element's `install-commands` with `- "%{install-extra}"`". These break that rule. They're deferred to [#1981](https://github.com/starlit-os/krytis/issues/1981):

`core/efitools.bst` (git), `core/fedora-shim.bst` (rpm, unpacked in install-commands), `core/pangolin-cli.bst` (remote binary), `desktop/falcond.bst` (tar), `desktop/ghostty.bst` (tar + ~100 vendored deps), `desktop/noctalia-plugin-mx-control.bst` (git), `desktop/oo7.bst` (git + cargo2), `desktop/scx-loader.bst` (tar + cargo2), `desktop/zen-browser.bst` (tar).

**C. Not worth changing:** 26 `config/*`, `core/composefs-loop-udisks-ignore.bst` and `oci/os-release.bst` (local krytis files only, or no sources, so nothing to harvest), `dev/ovmf.bst` (no sources; it copies fdsdk's OVMF), `desktop/stb.bst`, `desktop/zig.bst`, `desktop/zig-0.16.bst` (build-only, not in the runtime closure), and `iso/installer.bst` (local, ISO only).

The cargo2 crates aren't harvested in practice: `greetd` (cargo2 + `%{install-extra}`) ships only 2 license files. So the added trees stay small, except `ghostty`, whose vendored tarballs sit in the build dir.

## Scope

- **In this PR:** group A, the four buildsystem elements: `core/sudo-rs.bst`, `core/uutils-coreutils.bst`, `desktop/xdg-utils.bst` and `desktop/ananicy-cpp.bst`. The issue lists three; ananicy-cpp is the fourth.
- **Follow-up [#1981](https://github.com/starlit-os/krytis/issues/1981):** group B (the nine manual elements) and a static `license-harvest-check` task. Both are out of scope here.
- **No other inventory edits:** no element is added and no patch changes, so neither `update-path-check` (no source change) nor `docs/design/image-inventory.md` / `docs/design/carried-patches.md` need touching.

## Steps

### 1. Fix the four elements

- [x] `elements/core/sudo-rs.bst`: append `- "%{install-extra}"` as the last `install-commands` entry, after the `pam.d/sudo` heredoc. Keep the plain list: it installs a binary the `make` default can't produce (`cargo build`, no `make install`).
- [x] `elements/core/uutils-coreutils.bst`: append `- "%{install-extra}"` after the symlink loop. Same reason. Leave the in-script TOCTOU comment for #1158, as the header says. This diff only adds the harvest.
- [x] `elements/desktop/xdg-utils.bst`: append `- "%{install-extra}"` after `make -j1 -C scripts … install`. Not `(>):`: the default autotools install runs from the top level with `build-dir: ""`, and the element deliberately installs only `scripts`.
- [x] `elements/desktop/ananicy-cpp.bst`: append `- "%{install-extra}"` as the last entry, and **rewrite the `config:` comment** above `install-commands`. The comment said fdsdk appends the harvest after this list "so it must NOT be listed here too". That's wrong. Leaving it above the fix would repeat the rot pattern in AGENTS.md § Skill files rot too.

### 2. Confirm the harvest statically (light)

- [x] `mise run bst show --deps none --format '%{name}%{config}' core/sudo-rs.bst core/uutils-coreutils.bst desktop/xdg-utils.bst desktop/ananicy-cpp.bst | grep -c 'usr/share/licenses/krytis'` prints `4`.
- [x] Re-run the YAML survey. No buildsystem-kind element has a plain `install-commands` list without `install-extra`.
- [x] `mise run build-changed --dry-run` lists exactly the four elements as `build`, and the `docs/` paths as `not a BuildStream input`.

### 3. Build and boot (this changes the image; the coordinator schedules it)

Heavy steps. Check load and other threads first (`AXEL.md` § Builds and VM runs share the machine with other threads), then run under the lock.

- [ ] **Toolchain preflight:** `mise run toolchain-cache-check --pull`. `core/sudo-rs.bst` overrides `components/sudo.bst`, so its new key reaches every fdsdk/gnome-build-meta element that depends on that. `bst show` can't prove the cache will serve an artifact; only this check asks bow's storage (`docs/skills/mise.md` § Standard build workflow). If it lists any toolchain element, **stop and ask the owner (Toolchain Gate)**.
- [ ] Build with `--pull`: `mise run heavy-lock -- bash -c 'mise run build --pull 2>&1 | tee /var/tmp/1976-build.log; [ "${PIPESTATUS[0]}" = 0 ] && podman tag localhost/krytis:latest localhost/krytis:gh1976'`. From the laptop, use `mise run remote-build --tag localhost/krytis:gh1976`. All image gates must pass.
- [ ] **Image provenance:** the build log's `==> Updated include/image-version.yml: <sdk>.<version> @ <commit>` must match the tag's `/usr/lib/os-release`: `podman run --rm --entrypoint sh localhost/krytis:gh1976 -c '. /usr/lib/os-release; echo "$IMAGE_VERSION $KRYTIS_COMMIT"'`. If they differ, another build replaced `latest` before the tag. Re-run under the lock.
- [ ] **Content assertions** (exit non-zero on any failure, not an `ls` that can pass on an empty tree). Save the script below as `/var/tmp/1976-content-check.sh` and run `podman run --rm --network none -v /var/tmp/1976-content-check.sh:/check.sh:ro,Z --entrypoint sh localhost/krytis:gh1976 /check.sh`. Expect exit 0. On the pre-fix image from 2026-12-07 (`26.08.202612071420`, `5209b1ad`), only the four license lines failed, which shows the other assertions hold today:

  ```sh
  set -u
  st=0
  fail() { echo "FAIL: $*"; st=1; }
  for d in sudo-rs uutils-coreutils xdg-utils ananicy-cpp; do
    n=$(find "/usr/share/licenses/krytis/$d" -type f \( -iname 'COPYING*' -o -iname 'LICEN[CS]E*' -o -iname 'COPYRIGHT*' \) 2>/dev/null | wc -l)
    [ "$n" -ge 1 ] && echo "ok: $d has $n harvested license file(s)" || fail "$d has no harvested license file"
  done
  [ "$(stat -c %a /usr/bin/sudo)" = 4755 ] && echo "ok: sudo 4755" || fail "sudo mode $(stat -c %a /usr/bin/sudo)"
  [ -f /etc/sudoers ] && [ -f /etc/pam.d/sudo ] && echo "ok: sudoers, pam.d/sudo" || fail "sudoers or pam.d/sudo missing"
  [ "$(readlink -f /usr/bin/ls)" = /usr/bin/uutils-coreutils ] && echo "ok: ls -> uutils" || fail "ls -> $(readlink -f /usr/bin/ls)"
  [ "$(readlink -f /usr/bin/cp)" != /usr/bin/uutils-coreutils ] && echo "ok: cp stays GNU" || fail "cp -> uutils"
  [ -x /usr/bin/xdg-open ] && echo "ok: xdg-open executable" || fail "xdg-open missing or not executable"
  u=/usr/lib/systemd/system/ananicy-cpp.service
  grep -qx 'Environment=ANANICY_CPP_CONFDIR=/usr/share/ananicy.d' "$u" && grep -qx 'Environment=ANANICY_CPP_CONF=/var/lib/ananicy-cpp/ananicy.conf' "$u" && echo "ok: ananicy unit Environment=" || fail "ananicy unit lost its Environment= lines"
  exit $st
  ```

- [ ] `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1976` in a Rex pane (`AXEL.md` § Root steps run in a Rex pane). Tell the owner the pane is waiting for the PIN.

### 4. Docs and skill updates (same commit as the element edits)

- [x] `docs/skills/bst.md` § Overriding `install-commands` on a buildsystem element: replace the dated "three elements … Found with `grep -rl …`" inventory with the lasting detection method. Parse the YAML, or read `bst show`'s `%{config}`. Don't grep: a comment that mentions `install-extra` hides the element, which is how `desktop/ananicy-cpp.bst` was missed. Link #1981 for the manual elements and the planned check.
- [x] `mise run docs-links`.
- [ ] `gh issue list --state open --search 'install-extra in:body'` before the PR. On 2026-12-08 it matched #1976 and the new #1981.

### 5. PR (after the build and boot-test)

- [x] Commit: `fix(elements): restore license harvest on plain install-commands lists`, with `Closes #1976` and the `Assisted-by:`/`Co-Authored-By:` trailers. The skill and comment edits are in the same commit.
- [ ] PR body: the four elements, why `ananicy-cpp` was missed, a link to #1981, the gate and boot-test evidence, and the content-check output.
- [ ] Watch CI and Codacy until green (AGENTS.md § After opening a PR). Merge is the owner's.
- [ ] Archive: `git mv docs/plans/2026-12-08-restore-missing-element-license-files.md docs/plans/done/` in the PR before merge, with the results filled in.

## Risks

- **Rebuild cost.** Rebuilds uutils-coreutils (Rust, ~300 crates) and sudo-rs, plus anything across the junction that depends on `components/sudo.bst`. CI publish rebuilds them too. The toolchain preflight in step 3 is the stop point.
- **Wider harvests than expected.** The harvest globs `{.,**}/COPYING* … [Ll]icen*` over the whole build dir. A source file named `license*` would be copied too. That's harmless, but glance at the tree sizes when running the content check.
- **Behaviour.** The harvest only writes under `/usr/share/licenses/krytis/<name>/`. Step 3's assertions prove that the sudo setuid bit, sudoers and PAM file, the uutils symlinks (with `cp` still GNU), `xdg-open` and the ananicy unit are unchanged.
- **Label mismatch.** #1976 is `effort:XS` ("no image build"), but the work needs a build and a boot-test. `effort:S` fits better (`docs/skills/github-projects.md` § Effort labels).

## Decisions taken

- Group B and the static check moved to #1981 (review by entrapta, 2026-12-08).
- The uutils in-script comment stays as is until #1158.
