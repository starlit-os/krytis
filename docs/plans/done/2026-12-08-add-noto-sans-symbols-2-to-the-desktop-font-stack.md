# Add Noto Sans Symbols 2 to the desktop font stack

Tracked in [Krytis #1950](https://github.com/starlit-os/krytis/issues/1950).

## Why

U+23F5 (⏵, in Claude Code's `⏵⏵ auto mode on`) renders as tofu in Rex Rune 0.16.0. Rune's
`rune-text` serves script-less symbols only from a fixed family list: DejaVu Sans, Noto Sans,
Noto Sans Symbols 2, Noto Sans Symbols, DejaVu Sans Mono and Noto Color Emoji. Of those,
krytis ships only DejaVu and Noto Color Emoji, and neither covers U+23F5. The only installed
font that does is Adwaita Mono, and it isn't on Rune's list.

Coverage was checked 2026-12-08 on the release font
(`fc-query --format=%{charset}` on `NotoSansSymbols2/hinted/ttf/NotoSansSymbols2-Regular.ttf`
from the v2.008 zip). U+23F4, U+23F5, U+23F6, U+23F7, U+25B0 and U+25B1 are all present, and
the font's family name is `Noto Sans Symbols 2`.

## What the junctions offer

- **gnome-build-meta and freedesktop-sdk-extra:** nothing. No element there mentions
  Symbols 2. `gnomeos-deps/noto-cjk.bst` is CJK only.
- **freedesktop-sdk `components/noto-fonts.bst`:** ships the font, but only as part of every
  hinted Noto TTF. It is `kind: manual` over a `git_repo` of
  `github:notofonts/notofonts.github.io.git` (`track: noto-monthly-release-*`, ref
  `noto-monthly-release-2026.12.01`), and its install step copies `fonts/*/hinted/ttf/*.tt[fc]`
  into `%{datadir}/fonts/noto`. Only fdsdk's `components.bst` lists it. `platform.bst` does
  not. Two ways to reuse it:
  1. **Add it to the stack as-is.** This installs every Noto script family: hundreds of files,
     probably hundreds of MB, and the fontconfig fallback changes for every script. That is a
     different issue from this one, and a Design Gate question.
  2. **Repackage one file from it** with a sourceless `kind: manual` element that
     build-depends on `noto-fonts.bst` and installs only `NotoSansSymbols2-Regular.ttf`, the
     way `dev/ovmf.bst` repackages `ovmf-maybe.bst`. The update path would come free with the
     junction. The cost is building `noto-fonts.bst`, and that means cloning
     `notofonts.github.io`. GitHub reports that repo at about 1.5 GB
     (`gh api repos/notofonts/notofonts.github.io --jq .size` → 1588298 KB). No remote cache
     can serve it, because x86_64_v3 changes fdsdk keys and krytis's own bow cache needs a
     token (`project.conf` comment). The first build, every cold CI runner and every
     cache-warm would pay for that fetch to install a 672 KB file.

**Recommendation:** a krytis element from the upstream release zip (below). Option 2 stays
the fallback if the owner prefers zero update machinery to a 1.5 GB cold fetch.

## Upstream release

- Repo: [notofonts/symbols](https://github.com/notofonts/symbols). It's a multi-family repo
  with releases tagged per family (`NotoSansSymbols2-v*` and `NotoSansSymbols-v*`). The git
  tree holds only font *sources*, with no built `fonts/` directory, so a `git_repo` source
  would mean building with fontmake. That rules out option (a).
- Latest: [`NotoSansSymbols2-v2.008`](https://github.com/notofonts/symbols/releases/tag/NotoSansSymbols2-v2.008)
  (2023-10-13). The newest release in the repo overall is still that one as of 2026-12-08.
- Asset:
  `https://github.com/notofonts/symbols/releases/download/NotoSansSymbols2-v2.008/NotoSansSymbols2-v2.008.zip`
  (2,331,441 bytes).
- `sha256: 346c930bbe8eb946701a05c54e9c11a2094dee1d93c387bf1771c0a3e335688f`, computed
  2026-12-08 from a download. `bst source track` is a no-op on `zip`, so this is the `ref:`.
  Re-check it at implementation time.
- Zip layout: several top-level entries (`NotoSansSymbols2/{googlefonts,full,unhinted,hinted}/…`,
  `OFL.txt`, `AUTHORS.txt`, …), so the source needs `base-dir: ""`. Use
  `NotoSansSymbols2/hinted/ttf/NotoSansSymbols2-Regular.ttf` (671,568 bytes). fdsdk's
  noto-fonts picks the hinted TTFs too. `full/ttf` is 1.2 MB and only adds hinting
  instructions that FreeType's default autohinter ignores.

## Update path gate: option (b), a new `tarball-update` provider

The existing providers don't fit. Option (a) needs built fonts in git, and there are none.
Option (c), `anitya`, is tar-only and has no `base-dir` (AGENTS.md § Update path gate). Of the
(b) providers, `github-release` expects `<prefix>-<ver>.tar.gz` under a `v<ver>` tag, and a
bare `{tag}.zip` template in `scripts/github-release-with-assets.sh` would also match a
`NotoSansSymbols-v*` (Symbols 1) release. The day Symbols 1 releases after Symbols 2, the
updater would switch families without any error.

So:

1. **`scripts/github-release-with-assets.sh`:** add `--tag-prefix PREFIX`. Skip releases
   whose `tag_name` doesn't start with PREFIX: they can be neither chosen nor matched against
   `--current`, even at the same version number. Set `{ver}` = tag minus PREFIX (applied
   instead of the `ltrimstr("v")`). The helper reads only the newest 30 releases across the
   whole repo, and other families can crowd those out. So in prefix mode it pages through
   `releases?per_page=100&page=N` until it finds a qualifying release or the `--current`
   one, or a page comes back empty. With no flag, the behaviour stays exactly as it was: one
   read of `per_page=30`, the same `{ver}`, `--strip-suffix` and the same error message.
   Usage line and header comment updated.

   **Fixtures:** a new `mise run github-release-assets-test` (stub `gh` serving per-page
   JSON, wired into `checks.yml`'s Static gates next to `tracking-scripts-test`). It covers:
   - plain mode skipping an asset-less release, reading only one unpaged page, `--current`,
     `--strip-suffix`, and still giving up after 30;
   - prefix mode with a **newer sibling family at the same numeric version as `--current`**,
     where the sibling is ignored;
   - a sibling whose asset matches a `{tag}.zip` template;
   - a **newer matching release that lacks its asset**, which is skipped and reported;
   - a newer matching release with its asset beating `--current`;
   - stopping after the page that matched;
   - paging past a full page of siblings;
   - running out of releases.
2. **`mise/tasks/tarball-update`:** new provider `github-release-family`, documented in the
   row-format comment:

   ```text
   github-release-family  locator=<owner/repo>  extra=<family>
       Monorepo with one release stream per family: tag <family>-v<ver>,
       asset <family>-v<ver>.zip.
   ```

   ```bash
   github-release-family)
     cur=$(url_lines "$element" | grep -oP "/${extra}-v\K[0-9][0-9.]*(?=\.zip)" | head -1)
     local tag; tag=$(scripts/github-release-with-assets.sh --current "$cur" \
         --tag-prefix "${extra}-v" "$locator" "${extra}-v{ver}.zip")
     new="${tag#"${extra}"-v}"
     url="https://github.com/${locator}/releases/download/${tag}/${tag}.zip"
     elem="github_files:${locator}/releases/download/${tag}/${tag}.zip"
     ;;
   ```

   TARGETS row:

   ```text
   "noto-sans-symbols2|elements/desktop/noto-sans-symbols2.bst|github-release-family|notofonts/symbols|NotoSansSymbols2"
   ```

3. **`.github/workflows/track-bst-sources.yml`:** add `- noto-sans-symbols2` to the
   `track-tarball` job's `matrix.name` list. The job itself is generic, so nothing else
   changes.

`mise run update-path-check` then finds the element covered, because the workflow runs
`mise run tarball-update` and that task names the element path.

Cheaper alternative, if the owner doesn't want the script flag: a bespoke
`noto-sans-symbols2-update` task modelled on `mise/tasks/symbols-nerd-font-update`, plus a
`track-noto-sans-symbols2` job copied from `track-symbols-nerd-font`. That's more YAML and a
second near-copy of a script. bst.md § Element update path says to write bespoke tasks only
when no provider fits, and a 10-line provider does fit.

## Changes

| File | Change |
| --- | --- |
| `elements/desktop/noto-sans-symbols2.bst` | New element (sketch below). |
| `elements/stacks/desktop.bst` | Fonts block, after `dejavu-fonts.bst`: add `desktop/noto-sans-symbols2.bst` with a comment. |
| `scripts/github-release-with-assets.sh` | `--tag-prefix`, paging through releases in prefix mode. |
| `mise/tasks/github-release-assets-test` | New fixture test for the helper (stub `gh`, no network). |
| `.github/workflows/checks.yml` | Static gates: run `mise run github-release-assets-test`. |
| `mise/tasks/tarball-update` | `github-release-family` provider, its doc comment and the TARGETS row. |
| `.github/workflows/track-bst-sources.yml` | `track-tarball` matrix entry. |
| `docs/design/image-inventory.md` | `mise run image-inventory --write`, then fill in the new `stacks/desktop.bst` row: `Noto Sans Symbols 2 (hinted TTF): Misc Technical, Geometric Shapes and arrow fallback for terminal UIs.` |
| `docs/skills/bst.md` | § Element update path table: add `github-release-family` next to the other providers, and note `--tag-prefix` where `github-release-with-assets.sh` is described (§ `releases/latest` is not "the latest source release"). |
| `docs/skills/desktop.md` | Font section: why Symbols 2 ships (apps with a fixed symbol-family list, such as Rune, don't consult fontconfig for script-less codepoints), and the `fc-list ':charset=…'` check. |

Element sketch (layout follows `desktop/symbols-nerd-font.bst`):

```yaml
# Noto Sans Symbols 2 — symbol fallback for terminal UIs (#1950).
# Covers Miscellaneous Technical (U+23F4–23F7 ⏴⏵⏶⏷), Geometric Shapes
# (U+25B0/25B1) and arrows that DejaVu and Noto Color Emoji miss. Rex Rune
# serves script-less symbols only from a fixed family list that names
# "Noto Sans Symbols 2" and doesn't fall back through fontconfig there, so
# fontconfig's charset matching alone doesn't help it.
#
# Why not freedesktop-sdk.bst:components/noto-fonts.bst: it installs every
# hinted Noto family, and filtering one file out of it still means cloning
# notofonts.github.io (~1.5 GB) on every cold build (#1950).
#
# Update path: tarball-update `noto-sans-symbols2` (github-release-family).
kind: manual

sources:
- kind: zip
  url: github_files:notofonts/symbols/releases/download/NotoSansSymbols2-v2.008/NotoSansSymbols2-v2.008.zip
  base-dir: ""
  ref: 346c930bbe8eb946701a05c54e9c11a2094dee1d93c387bf1771c0a3e335688f

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ""
  # %{install-extra}'s default globs (COPYING*, COPYRIGHT*, [Cc]opyright*,
  # LICEN*, [Ll]icen*) don't match OFL.txt; fdsdk's noto-fonts.bst names its
  # licence the same way.
  license-files-extra: OFL.txt

config:
  strip-commands:
  - ":"
  install-commands:
  - |
    install -Dm644 NotoSansSymbols2/hinted/ttf/NotoSansSymbols2-Regular.ttf \
      "%{install-root}%{datadir}/fonts/noto-sans-symbols2/NotoSansSymbols2-Regular.ttf"
  - "%{install-extra}"
```

The font goes in its own directory, `fonts/noto-sans-symbols2/`, not fdsdk's `fonts/noto/`.
If `noto-fonts.bst` is ever added, the two then hold duplicate files at different paths
instead of tripping a BuildStream overlap error. Fontconfig de-duplicates by family and
version. No fontconfig conf is needed: fc-cache picks up any directory under
`/usr/share/fonts` when the OCI build runs it (desktop.md § Fontconfig: fc-cache in the OCI
Build), and charset-based fallback then finds the font for any fontconfig client.

`license-files-extra` is honoured. Checked 2026-12-08: in
`mise run bst show --deps none --format '%{config}' desktop/noto-sans-symbols2.bst`, the
expanded harvest loop reads `for pattern in {.,**}/COPYING* {.,**}/COPYRIGHT* {.,**}/[Cc]opyright* {.,**}/LICEN*{/*,} {.,**}/[Ll]icen* OFL.txt`
and installs to `/usr/share/licenses/krytis/noto-sans-symbols2/`. The tagged image must also
contain the file. See Verification.

## Steps

Done on 2026-12-08 (no builds, per the coordinator; melog was under memory pressure):

- [x] `git fetch origin`: the branch is on `origin/main`, and `NotoSansSymbols2-v2.008` is
      still the newest Symbols 2 release.
- [x] `--tag-prefix` with paging in `scripts/github-release-with-assets.sh`, plus
      `mise run github-release-assets-test` and its `checks.yml` step. 12/12 pass. Against
      the `origin/main` helper, the 5 plain-mode cases still pass and 6 of the 7 prefix
      cases fail (the seventh, "stops paging once it has a match", passes vacuously there),
      so the tests do test the change.
- [x] Provider and TARGETS row in `mise/tasks/tarball-update`, and the `track-tarball` matrix
      entry.
- [x] Element written with a stale v2.007 URL and a zero ref. `mise run tarball-update noto-sans-symbols2`
      rewrote it to v2.008 and `346c930b…`, and the result was byte-identical to the
      hand-written element. A second run said `already up to date`. Against live GitHub,
      `--tag-prefix NotoSansSymbols-v` returns `NotoSansSymbols-v2.003`, so the filter
      separates the families. As a regression check, symbols-nerd-font's call
      (`--current 3.5.1 ryanoasis/nerd-fonts NerdFontsSymbolsOnly.tar.xz`) returns `v3.5.1`
      with both the old and the new helper.
- [x] `mise run tarball-update --list` shows the row. `mise run update-path-check` passes.
- [x] Stack entry. `mise run validate` and `bst show` pass, and the harvest includes `OFL.txt`.
- [x] `mise run image-inventory --write`, row filled in, `mise run image-inventory --check`.
- [x] `mise run docs-links`. `shellcheck` is clean on the touched scripts.
- [x] Skill updates (bst.md, desktop.md) in the same commit as the code.

Left for a scheduled heavy run:

- [ ] Toolchain preflight: `mise run toolchain-cache-check --pull`. If it fails, stop and
      ask (Toolchain Gate). There is no separate element build: the image build covers it
      with `--pull`. If one is wanted anyway, run
      `mise run heavy-lock -- mise run bst --pull build desktop/noto-sans-symbols2.bst`.
- [ ] Full build, tagged inside the lock:
      `mise run heavy-lock -- sh -c 'mise run build --pull && podman tag localhost/krytis:latest localhost/krytis:gh1950'`
      (or `mise run remote-build --tag localhost/krytis:gh1950`). Check the load first and say
      why the run is needed (memory note "check load before heavy runs").
- [ ] Image checks against the tag (Verification §1), including the OFL file.
- [ ] Boot test in a Rex pane, queued behind other heavy jobs:
      `mise run heavy-lock -- mise run boot-test --image localhost/krytis:gh1950`.
      The owner enters the PIN and touches the key. Judge the run by `==> boot-test PASSED`.
- [ ] In the booted PR image, the six charset checks (Verification §2), then the owner's Rune
      check (§3).
- [ ] Note the size impact in the PR body.
- [ ] `git mv docs/plans/2026-12-08-add-noto-sans-symbols-2-to-the-desktop-font-stack.md docs/plans/done/`
      in the same PR.
- [ ] Open the PR (`Closes #1950`) and watch it until it's green.

## Verification

### 1. An agent can run these against the tagged image (no VM, no root)

fc-cache runs at OCI build time, so `fc-list` inside the image container is the same
answer a booted system gives. The command asserts its results and exits non-zero on any miss:

```shell
podman run --rm --entrypoint sh localhost/krytis:gh1950 -c '
  fail=0
  for cp in 23f4 23f5 23f6 23f7 25b0 25b1; do
    fams=$(fc-list ":charset=$cp" family | sort -u | paste -sd";")
    echo "U+$cp: $fams"
    case ";$fams;" in *";Noto Sans Symbols 2;"*) ;; *) echo "FAIL: U+$cp"; fail=1 ;; esac
  done
  m=$(fc-match -f "%{file}" "Noto Sans Symbols 2"); echo "fc-match: $m"
  [ "$m" = /usr/share/fonts/noto-sans-symbols2/NotoSansSymbols2-Regular.ttf ] || { echo "FAIL: fc-match"; fail=1; }
  lic=/usr/share/licenses/krytis/noto-sans-symbols2/OFL.txt
  if [ -s "$lic" ] && grep -q "SIL Open Font License" "$lic"; then echo "OFL: $lic"; else echo "FAIL: $lic"; fail=1; fi
  du -h /usr/share/fonts/noto-sans-symbols2/* "$lic"
  [ "$fail" = 0 ] && echo PASS'
```

`boot-test` then proves the image still boots. It can't render text.

### 2. In the booted PR image, before the Rune check

Run the same six charset checks on the booted system: in the owner's session after
`bootc switch` and a reboot, or over SSH into the boot-test VM if it's kept up. Use the body
of the command above, without `podman run`. Each line must list `Noto Sans Symbols 2`. This
separates "font missing" from "Rune doesn't pick it up" before anyone looks at Rune.

### 3. The owner checks this

- With the PR image booted, open Rex Rune with no fallback-font setting (remove the
  Adwaita Mono workaround first) and check that the Claude Code status line shows `⏵⏵`.
  This is a visual check, so the owner's eyes decide (memory note "visual checks: owner is
  truth").

### Size impact

About 672 KB for the TTF plus about 4 KB for the licence. Quote the `du` output in the PR.

## Risks

- **Upstream releases rarely.** The last Symbols 2 release was 2023-10-13. The tracking job
  will mostly do nothing, and that's expected. A rename of the asset or tag scheme shows up
  as "no release carries …" from `github-release-with-assets.sh`, in the step summary.
- **Fallback-order side effects.** With a new font present, fontconfig may pick Symbols 2
  over DejaVu for codepoints both fonts cover (arrows, geometric shapes) in apps that use
  fontconfig fallback. DejaVu's `fontconfig` conf and the default ordering normally keep
  DejaVu first. Ghostty and the noctalia UI glyphs should look unchanged. The owner's
  session check covers that, and any visible change needs owner sign-off.
- **The `--tag-prefix` change touches a shared script** that seven update tasks use. With no
  flag, behaviour must not change. The fixture test's plain-mode cases pass against both
  the old and the new helper, and symbols-nerd-font's live call returns the same tag with
  both.

## Open questions and Human Decision gates

1. **Design Gate (packaging), decided 2026-12-08:** no owner decision came, so the
   coordinator went with the recommendation: own element from the release zip with the new
   `tarball-update` provider. The sourceless repackage of fdsdk's `noto-fonts.bst` was
   rejected because of its ~1.5 GB uncached clone.
2. **Noto Sans Symbols (1):** left out, per the same decision (Symbols 2 only). If a missing
   glyph points at it later, it needs its own element and a second TARGETS row
   (`NotoSansSymbols`, latest `NotoSansSymbols-v2.003`).
3. **Merge Gate:** as always.
