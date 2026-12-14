# SBOM Generation & Vulnerability Scanning

Load when working on `mise run sbom`, `mise run vuln-scan`, `mise run push`'s SBOM/vuln-scan attach steps, `scripts/enrich-sbom-purls.py`, or the `buildstream-sbom`/grype pins.

## What It Is

Krytis generates an SPDX 2.3 Software Bill of Materials for `oci/krytis/image.bst` using [`buildstream-sbom`](https://gitlab.com/BuildStream/buildstream-sbom), reads BST element metadata directly (`bst show` under the hood), and attaches the result to the published image as an OCI referrer via `oras attach`. Implements #40.

**Format choice — SPDX over CycloneDX:** `buildstream-sbom` only emits SPDX 2.3; no BST-native CycloneDX generator exists. The alternative (Syft against the built rootfs) was rejected — Syft only fingerprints binaries in the filesystem and misses source-built junction packages (GNOME/systemd/etc. pulled in via `freedesktop-sdk.bst`/`gnome-build-meta.bst`), producing a near-empty SBOM on a BST image. `buildstream-sbom` captures the full ~7,300-element krytis graph including junction dependencies.

**Precedent:** dakota (`../dakota`, sibling fork building on the same BST2 + freedesktop-sdk foundation) runs this exact tool in its `publish-sbom` CI job (`just sbom` in dakota's `Justfile`). Krytis mirrors dakota's SPDX/tool/pin choice but generates **natively** via the project's `uv` venv rather than always shelling into the bst2 podman container — `buildstream>=2.5.0` and now `buildstream-sbom` are both project Python dependencies (`pyproject.toml`), and `buildstream-sbom` just needs a `bst` binary on `PATH`, which `uv run` already provides from `.venv/bin/bst`. `--container` mode (mirroring dakota's always-container approach) is available as a fallback via `mise run sbom --container`.

## `buildstream-sbom` Pin

Not published to PyPI — installed from a pinned git commit:

```
buildstream-sbom @ git+https://gitlab.com/BuildStream/buildstream-sbom.git@0706fec3bedf6f73bd9d2fed32c2aed585feef8d
```

This is the same commit dakota pins (verified working there, includes element names in SPDX output — dakota's own note references a fix for their issue #9). Bump deliberately by editing `pyproject.toml`, `uv lock`, and the `0706fec3...` reference in `mise/tasks/sbom` (native pin is implicit via `uv.lock`; container-mode pin is a literal string in the script) — then re-run `mise run sbom` and `mise run sbom --container` and confirm `.packages` count and `spdxVersion` are sane before committing.

## `mise run sbom`

```bash
mise run sbom                       # native, uv run buildstream-sbom → krytis.spdx.json
mise run sbom --container           # bst2 podman container instead
mise run sbom --output foo.json     # custom output path
```

Verified locally (container mode, 2026-07-29): 7,301 packages, `spdxVersion: SPDX-2.3`, correct `documentNamespace` (`https://github.com/starlit-os/krytis/sbom/<git-sha>`). One informational warning is expected and harmless:

```
Can't extract a package name from source info {'kind': 'docker', ...}
```

This is `buildstream-sbom` not knowing how to name an `oci-image`-medium source (freedesktop-sdk's binary-seed bootstrap image) — cosmetic, doesn't affect the rest of the manifest.

### Known limitation: junction elements without source provenance

Elements from the `freedesktop-sdk` junction that predate BST 2's source provenance API emit, during element resolution:

```
Dependency "<element>.bst" from project "freedesktop-sdk" doesn't use the source provenance API
```

These elements appear in the SBOM as packages with no recorded upstream URL/commit/checksum (`sourceInfo` gap) — not missing entirely, just provenance-incomplete. This is outside krytis's control; it resolves as freedesktop-sdk adopts the API across its elements over time. See `docs/skills/bst.md` § BST Source Provenance API Warning for the build-time warning itself.

### Reuse within one publish attempt (#2097)

Only the native pre-build scan in `publish.yml` produces a reusable document.
`scripts/sbom_reuse.py` captures the pinned frontend's successful
`run_bst_show` result during generation. Both pushes rerun that same probe.
When upgrading the pin, check that `frontend.main` still consumes one such
result and run `mise run sbom-reuse-test`. Use `--benchmark` on a prepared native
checkout with staged junctions to time and byte-compare the three calls under
heavy-lock without signing or publishing. An extra graph walk at production
would cost most of the saving.

The pre-build step passes the private runner-temp directory name and SHA-256
digests of inputs, graph and raw SPDX through its step output. Keep this
output within the job. A writable sidecar could be replaced along with the
document. Each hit restores the checked bytes atomically, retaining the
original creation time. Never use a previous checkout output as evidence.

The fingerprint brackets generation and each probe. It covers the run,
attempt, job, HEAD (read via the locked Dulwich library), namespace, generated image stamp (which can name an older
commit), arguments, tools, config, elements, staged junctions and local
sources. Follow declared local paths including `cosign.pub`. Walking all of
`files/` would read sealing keys and invalidate hits when chunkify compiles
its helper. Unsupported sources, workspaces, missing evidence and probe or
integrity failures fall back to generation. Local and container calls stay
independent.

Sealing changes the OCI subject after BuildStream. Only the graph document
can be shared. Keep three enrichment and Critical Grype gates and separate
attachments, signatures and verification for each image digest.

## `mise run push` Integration

`mise run push` prepares the SBOM (and, unless `--skip-vuln-scan`, the enriched SBOM and Grype report) *before* logging in, tagging, or pushing anything (#392) — a `--fail-on` breach aborts there, before any registry interaction. Once the image is actually pushed, the already-generated `krytis.spdx.json`/`krytis.grype.json` files are attached to the just-pushed image digest as OCI referrers (`application/vnd.spdx+json` / `application/vnd.grype.report+json`) — no regeneration at attach time. Both the version and `:latest` tags share one content-addressed manifest digest (same source image, tagged twice), so each referrer is attached exactly once per push, covering both tags. `oras login` reuses the same GHCR token/user already resolved for `podman login` earlier in the task.

Skip with `mise run push --skip-sbom` for fast local iteration.

**Signing is handled separately**: `mise run sign` (#60, see `docs/skills/signing.md`) signs the pushed image and both OCI referrers by digest after `mise run push` completes. It isn't built into `mise/tasks/sbom`/`mise/tasks/push` because it needs the three manifest digests `push` writes to `krytis-push-digests.env`, and CI runs it in two parts: the image signature gates moving `:latest`/`:sealed`, while a referrer (SBOM or vulnerability report) that fails to sign fails the run only after promotion (#1458, `docs/skills/signing.md` § Promotion gates on the image signature (#1458)).

## CI Build Pipeline (#380)

`.github/workflows/publish.yml` (#380; weekday cron plus `workflow_dispatch`) wraps `mise run build` → `mise run push --version-only` → `mise run sign` → `mise run promote` as krytis's automated build→publish pipeline. SBOM generation and the vulnerability scan run there exactly as they do for a human running `mise run push` locally, since `publish.yml` is a thin orchestration layer around the same `mise` tasks, not a reimplementation. `publish.yml` runs `mise/tasks/sbom` in **native** mode (no `--container`, `BST_CONTAINER` unset in that workflow), so the crun/runc gotcha below does not currently apply to it — it only matters if a `--container`-mode SBOM run is ever added to a GitHub Actions job.

### crun 1.21+ breaks `buildstream-sbom`'s internal `bst show` on some runners

*Source: dakota `docs/skills/ci-reference.md` — hit on GHA Ubuntu 26.04 (resolute) runners with `crun` 1.21.*

`buildstream-sbom` shells out to `bst show ...` as a subprocess (`frontend.py::run_bst_show`). Inside a podman container, crun 1.21 has two failure modes that break this call:

1. **seccomp BPF linkat EPERM** — crun caches compiled seccomp BPF programs via `linkat()`; some kernels/namespaces block the hard-link, producing `crun: linkat ...: Permission denied`.
2. **systemd probe EACCES** — crun probes systemd presence and caches the result under `$XDG_RUNTIME_DIR`; an uninitialized or wrong-owner runtime dir causes `crun: opendir ...: Permission denied`.

**Fix:** pass `--runtime runc` to the `podman run` invocation. `mise/tasks/sbom --container` already does this **conditionally** — only when a `runc` binary is present on the host (`command -v runc`). Don't hardcode `--runtime runc` unconditionally: not every podman host ships runc alongside crun (confirmed: this fails outright with `Error: default OCI runtime "runc" not found` on a host with no runc at all), and plain crun works fine outside the specific GHA image dakota hit this on. If krytis ever runs `mise run sbom --container` in GH Actions, verify the runner image ships `runc` (Ubuntu 24.04 GHA runners do, per dakota) or install it explicitly.

**Do not** reach for `--security-opt seccomp=unconfined` instead — it only fixes failure mode 1, not 2.


## Vulnerability Scanning (#41)

`mise run vuln-scan` (and `mise run push`, unless `--skip-vuln-scan`) scans the SBOM above with [Grype](https://github.com/anchore/grype) and attaches the JSON report as a second OCI referrer (`application/vnd.grype.report+json`).

**Scanner choice — Grype over Trivy:** tested both against a real, unmodified krytis SBOM. Trivy found **zero** vulnerabilities and printed `Supported files for scanner(s) not found` — its own docs say why: *"Passing SBOMs generated by tools other than Trivy may result in inaccurate detection because Trivy relies on custom properties in SBOM for accurate scanning."* Grype found 285 matches on the same file with no flags needed — its architecture (Anchore docs) includes a CPE-generation fallback for packages lacking purls, which is exactly what `buildstream-sbom` output needs (see "What It Is" above: no `externalRefs` of type `purl`/`cpe23Type` at all). Image-mode scanning (`grype <image>`) was never viable for either tool — BST builds from source, so there's no rpm/dpkg/apk database for an OS-package scanner to read (same reason Syft was rejected for SBOM generation).

### `scripts/enrich-sbom-purls.py`

The raw SBOM needs preprocessing before scanning — verified empirically, not by inspection alone. Grype's *unscoped* CPE fallback (used for every package without a purl) turned out to be the source of two distinct false-positive classes:

1. **Element-wrapper packages (no version) — the dominant noise source.** `buildstream-sbom` emits one package per BST *element* (`SPDXID` with no `-N` suffix: no `versionInfo`, `downloadLocation: NOASSERTION`) in addition to one numbered sub-package per actual *source*. With no version to bound a match, Grype flags the bare element name against **any** loosely-matching advisory — including from an unrelated ecosystem. Confirmed case: `freedesktop-sdk.bst:components/openssl.bst` (the **C** OpenSSL library) matched a **Rust** `openssl` *crate* GHSA advisory purely by name collision, reported "Critical" with a blank installed version. Every single blank-version "N/A confidence" Critical/High hit in a raw scan traced back to a wrapper package this way (`libidn2`, `libproxy`, `ncurses`, `nlohmann-json`, `shaderc`, `protobuf`, `warp`, ...). **Fix:** drop any package missing `versionInfo`. Verified safe — in a real krytis SBOM, 0 packages have real component data (`sourceInfo`) without also having `versionInfo`; the fields are 1:1. 847 of 7,301 packages are wrapper packages.
2. **Hash-shaped `versionInfo`.** Some `local`/`tar`-sourced elements (krytis's own config, and vendored blobs like `desktop-ghostty.bst`'s deps) pin by content hash instead of semver — e.g. `6b4cfc216043fac5212e301085d1baf7e09ae6e7871d3fa8a8288b6fe43d39cd/101`. Grype's CPE fallback treats the hash string as if it were a real version and produces the same kind of spurious match (confirmed case: `openldap` "matched" against real openldap CVE ranges using a 40-char hex hash as the installed version — a hash can never satisfy a semver constraint, so this can never be a true positive). **Fix:** drop packages whose `versionInfo` matches `^[0-9a-fA-F]{32,64}(/\d+)?$`. 309 of the remaining 6,454 packages hit this — mostly krytis's own `local`-sourced config (expected: it has no upstream CVE surface at all) plus the ghostty-vendored blobs (a genuine, disclosed coverage gap — check ghostty's own upstream advisories manually for those).
3. **Purl enrichment for precision, not noise reduction.** Adds `pkg:cargo/<name>@<version>` / `pkg:pypi/<name>@<version>` externalRefs for `cargo2`/`pypi`-sourced sub-packages (~74%/0.1% of the graph respectively) — the only `sourceInfo` kinds with an unambiguous 1:1 purl mapping. This makes Grype match them ecosystem-scoped (`rust-crate`/`python` typed, real fixed-in versions, EPSS scores) instead of via the same unscoped CPE fallback. In practice this changed *match quality*, not the *match count* on the specific SBOM snapshot tested — none of the enriched crate/version pairs happened to have an outstanding advisory at scan time. Verified the purl path itself works via an isolated minimal-SPDX repro (a deliberately vulnerable `time@0.1.42` crate) before trusting a zero-diff result on the real SBOM.

Deliberately **not** enriched: `git_repo`, `remote`, `patch`, `patch_queue`, `git_module`, `cpan` sourceInfo — no reliable 1:1 purl mapping (a GitHub repo could be any ecosystem or none; CPAN distribution names don't always match module names). These keep relying on Grype's CPE fallback same as before — this is a known, disclosed scope limit, not silently swept under the enrichment step.

**Also drops any `relationships` entries** referencing a removed package's SPDXID, so the enriched output stays internally consistent (it's a scan-only intermediate — the canonical `krytis.spdx.json` artifact from `mise run sbom` is never mutated).

### Verified before/after (same underlying SBOM, Grype 0.116.0)

| | Raw SBOM | Enriched |
|---|---|---|
| Total matches | 285 | 125 |
| Blank-version (wrapper false positives) | dozens, incl. 5+ "Critical/N/A confidence" | **0** |
| Purl-scoped (`rust-crate`/`python` typed) matches | 0 | present (`gix`, `rand`, `tokio`, `rustls-webpki`, `pyo3`, ...) |


### Mitigated: Grype `stock-matcher` cross-ecosystem false positives via `.grype.yaml` ignore rules

`enrich-sbom-purls.py` closes the *wrapper-package* and *hash-version* false-positive
classes above, but a **third** class survives enrichment because it doesn't fit either
filter: a real (non-wrapper, non-hash) `versionInfo`, from a `sourceInfo` kind the
enrichment script deliberately doesn't purl-scope (the package **is** the BST element
itself — e.g. `freedesktop-sdk.bst:components/tar.bst` — not a `cargo2`/`pypi`
*dependency of* one). Confirmed on a real scan (2026-08-05, Grype 0.116.1, 111 matches):
every affected package has `.artifact.purl == null` and `matchDetails[0].matcher ==
"stock-matcher"` with `searchedBy.namespace` set to a GHSA *language* namespace that does
**not** match the artifact's real ecosystem — Grype's fallback for purl-less packages
checks the bare name against every GHSA language namespace, not just a plausible one:

| Package (version at first triage) | Real identity | Matched against |
|---|---|---|
| `tar` 1.35 | GNU tar (C, `tar.bst`) | `github:language:javascript` — npm `tar`/`node-tar` (17 distinct GHSAs, `fixed-in` values like `7.5.21` that GNU tar's own versioning has never reached) |
| `libidn2` 2.3.8 | GNU libidn2 (C) | `github:language:javascript` |
| `zlib` 1.3.1 | zlib (C) | `github:language:ruby` |
| `json` 3.12.0 | nlohmann/json (C++) | `github:language:javascript` |
| `shaderc` 2025.3 | Google shaderc (C++) | `github:language:javascript` |
| `markdown` 3.10.2 | Python-Markdown (`python3-markdown.bst`) | `github:language:javascript` (wrong *language*, despite the artifact genuinely being a Python package) |
| `networkx` 3.6.1 | NetworkX (`python3-networkx.bst`) | `github:language:javascript` |
| `paste` 1.0.14 | vendored copy in `desktop/mesa-all-codecs.bst` | `github:language:python` — PyPI `Paste` WSGI framework |

42 of 111 matches in that scan (~38%) traced to these 8 packages — including 3 of the
scan's "Critical" hits (`libidn2`, `networkx`, `shaderc`, all reported with `EPSS: N/A`,
the same "no real CVE behind this" signal as the already-documented wrapper-package
false positives). `tar` alone was double-counted on top of the ecosystem mismatch:
krytis's SBOM lists GNU tar as **two** separate unscoped packages at the same version
(`bootstrap/base-sdk/tar.bst` and `components/tar.bst`), so every one of its 17 wrong
GHSAs was matched twice (34 raw matches).

**Fix — `.grype.yaml` ignore rules, not enrichment-script changes.** Broader purl/CPE
enrichment for every BST-element-is-the-package case would cover most of the C/C++/
non-cargo/non-pypi graph — too large and too risky (a wrong CPE assignment reintroduces
the same class of mismatch) for the confirmed instances actually found. Instead,
`mise/tasks/vuln-scan` passes `grype --config .grype.yaml`, and the repo-root
`.grype.yaml` lists each confirmed instance as an `ignore:` rule (Grype's own
suppression mechanism, documented in `grype config`). Grep the file rather than
trusting a count here.

**Class-1 rules are keyed on (`vulnerability`, `package.name`, `namespace`) with no
`package.version`** — changed 2026-09-29, see § *Version pins were the wrong guard for
class 1* below. The defect is that a native/Python artifact was searched in a foreign
language namespace; that is a property of the name and the namespace, never of the
version, so a version pin guarded nothing and merely guaranteed the rule went inert on
the next dependency bump. `namespace` is the guard instead, and it is strictly tighter
than the version pin it replaced: a *correctly*-namespaced advisory against the same
package still reports. Proven in-tree — GNU `tar`'s 17 npm GHSAs are suppressed via
`github:language:javascript` while the Rust `tar` crate's `GHSA-3pv8-6f4r-ffg2`
(`github:language:rust`) is not.

**This does not generalize.** Any *new* purl-less BST-element package that happens to
share a name with an unrelated ecosystem's advisory will still false-positive the same
way — `.grype.yaml` only suppresses instances already found and verified. Treat any
`stock-matcher` match with no purl (`jq '.matches[] | select(.matchDetails[0].matcher=="stock-matcher"
and .artifact.purl==null)'` on the Grype JSON report) as needing the same manual
ecosystem cross-check before trusting it or adding it to the ignore list.

### A second `stock-matcher` namespace: `bitnami`, and a "fixed-in is stale" variant

Re-verified 2026-09-01 (Grype 0.118.0) after the freedesktop-sdk 26.08rc merge. Two
*new* purl-less false-positive instances surfaced that don't fit the "wrong ecosystem
entirely" shape above — Grype's `bitnami` namespace (a separate stock-matcher source
from the `github:language:*` ones already documented) matched `sqlite`/`Pillow` against
real CVEs for those *exact* projects, but whose cited fix version is far *below* the
actually-installed version (e.g. `BIT-sqlite-2025-6965` cites a fix at 3.50.2; krytis
ships 3.53.4). Same root cause as the `github:language:*` case — no purl/CPE to bound
the match by version range, so Grype's fallback flags the bare name regardless — just a
different Grype data source. Check `matchDetails[0].searchedBy.namespace == "bitnami"`
the same way as the GHSA-language case; the same manual "is the cited fixed-in version
actually below what's installed" verification applies before ignoring.

### Version pins were the wrong guard for class 1 (but stay correct for class 2 and `bitnami`)

Version-pinned class-1 rules broke on **every** routine dependency bump, three times
over: `markdown` 3.10.2→3.10.3 and `shaderc` 2025.3→2026.3 (2026-09-01 re-scan, Grype
0.118.0), then `networkx` 3.6.1→3.7 and `shaderc` 2026.3→2026.4 on the freedesktop-sdk
26.08.1→26.08.2 junction bump (PR #993, 2026-09-29), where both re-flagged as **new
Critical** matches and blocked the `Vulnerability Diff` gate on a PR whose only change
was a junction ref. There is no automated drift check for this the way
`mise run btrfs-progs-check`/`gnome-disk-utility-check` cover the mirrored overrides, so
each recurrence cost a manual triage round-trip to re-derive a conclusion already
reached.

Fixed by dropping `package.version` from class-1 rules and adding `namespace:` (see the
class-1 section above for why that is tighter, not looser). Verified against Grype
0.119.0 with a synthetic SPDX document: `networkx` at both 3.6.1 and 3.7 ignored,
`markdown` at a never-yet-shipped 3.11.0 ignored, Rust `tar` 0.4.45 still reported.

**The pin is still right for class 2 and the `bitnami` entries**, and they keep it.
Those judgments are claims about one specific version — "this crate version is
unreachable from every enabled build target", "the installed version already postdates
the cited fix" — so a bump *must* re-open the question. A class-2 rule going inert on a
version bump is the mechanism working, not upkeep debt. Treat a `bitnami`- or
`rust-matcher`-namespaced finding whose name already appears in `.grype.yaml` as "stale
pin, re-verify and bump the version"; a class-1 name appearing there now means
something genuinely new, because those rules no longer expire.

Grype's rule semantics this depends on, read from `grype/match/ignore.go`
(`getIgnoreConditionsForRule`) at v0.119.0: every populated field is an AND-ed
condition and an empty one imposes none, so an omitted `version` matches any version;
`package.version` is exact string equality with no glob or range support; `namespace`
is compared against the match's `.vulnerability.namespace`.

### A stale rule can also go *permanently* dead, not just re-flag (package rename, not a version bump)

Confirmed 2026-09-10 vuln-scan-triage pass: the `zlib`/`GHSA-g857-hhfv-j68w`/`1.3.1`
rule (class 1, table above) produced **zero** matches — not in `.matches`, not in
`.ignoredMatches` either — meaning it wasn't just failing to suppress (the version-bump
case above), it was suppressing *nothing at all*. Root cause, found investigating issue
#79 (zlib-rs adoption, since closed) the same day: upstream fdsdk replaced the bare `zlib`
package with `zlib-ng` 2.3.3 at the bootstrap level sometime in the 26.08 cycle —
freedesktop-sdk's `elements/components/zlib.bst` collapsed from a real build to a
`kind: stack` depending on its new `elements/bootstrap/zlib-ng.bst` (both paths are in
fdsdk's tree, not krytis's). The SBOM package is now named `zlib-ng`, so
the old rule's `package.name: zlib` pin can never match again regardless of version.

**Distinguishing this from the routine version-bump case:** a version-bumped class-2 or
`bitnami` rule still shows up in a fresh scan's `.matches` (unignored, same name, new
version) — that's the "re-verify and bump the version" signal above, and it no longer
applies to class 1, whose rules carry no version. Rename is now the *only* way a
class-1 rule can go dead, which makes this check the one to run on them. A
**renamed/replaced** package shows up
*nowhere* in either `.matches` or `.ignoredMatches` for that name — check the enriched
SBOM (`jq '.packages[] | select(.name == "<old-name>")'`) before assuming "clean, nothing
to do"; a zero-hit name can mean "genuinely fixed" or "renamed and still just as
(ir)relevant", and only the SBOM lookup tells them apart. Removed from `.grype.yaml`
rather than re-pinned to `zlib-ng`, since `zlib-ng` produced no stock-matcher false
positive of its own in this scan — nothing to suppress until one actually appears.

### Mitigated: dependency-graph-proven unreachable crate versions (rust-matcher, not stock-matcher)

A distinct, narrower ignore-rule class from the `stock-matcher` cases above — this one
has a real purl (`rust-matcher`-typed, ecosystem-scoped by construction) and genuinely
matches a vulnerable crate *version* that is really present in an SBOM vendor snapshot.
It's still safe to ignore when the vendor snapshot is workspace-wide (shared across many
optional build targets, e.g. a Cargo `[[workspace]]`) but the specific crate version is
provably reachable only from (a) targets krytis never builds or (b) a built artifact
that krytis deletes from the shipped image.

First instance: `rustls-webpki` in `freedesktop-sdk.bst:components/gstreamer-plugins-rs.bst`
(issue #500, 2026-09-01). fdsdk's `cargo2` vendor block for `gst-plugins-rs` is generated
once from `cargo generate-lockfile` against the **entire** upstream workspace (~65
GStreamer plugins), not scoped to which plugins krytis's meson flags actually enable
(`rtp`/`gif`/`hlssink3`/`dav1d`/`spotify`) — so disabled plugins' dependencies still show
up as "installed" in the SBOM and trigger real, purl-scoped Grype matches. Three
`rustls-webpki` versions coexist in the vendor snapshot (0.101.7/0.102.8 vulnerable,
0.103.x fixed — verified against GHSA-965h-392x-2mh5/GHSA-xgp8-3hg3-c2mh's own patched
ranges, `>=0.103.12`). The BST element itself carries no dependency graph (just flat
`{name, version, sha}` triples for vendoring), so resolving reachability required fetching
the real upstream `Cargo.lock` at the pinned git ref directly from
`gitlab.freedesktop.org/gstreamer/gst-plugins-rs`, parsing it (`tomllib`), and doing a
forward BFS from each of the 5 enabled plugins' package nodes through the `dependencies =
[...]` edges to see which reach `rustls-webpki`:

Re-traced 2026-11-02 against gst-plugins-rs `0.15.4-0-g1afff37` (fdsdk `26.08.4`, bumped
in by `da1ffdc`); first traced on `0.15.3-0-g6302bea`. Both vulnerable rows are unchanged
between the two refs:

| `rustls-webpki` version | rustls | CVE status | Reachable from |
|---|---|---|---|
| 0.101.7 | 0.21.12 | vulnerable | `aws`, `webrtc` only — **both disabled** |
| 0.102.8 | 0.22.4 | vulnerable | `spotify` only — built, but `libgstspotify.so` is deleted in `oci/krytis/image.bst` (#500; `librespot-core -> hyper-proxy2/rustls -> hyper-rustls 0.26 -> rustls 0.22.4`) |
| 0.103.15 | 0.23.45 | fixed | `spotify` (direct `rustls` dep) + 15 other disabled plugins |

**fdsdk's vendored crate set isn't the upstream lockfile.** The element carries fdsdk's
[`0001-Update-Cargo.lock-for-non-git-dependencies.patch`](https://gitlab.com/freedesktop-sdk/freedesktop-sdk/-/blob/freedesktop-sdk-26.08.4/patches/gstreamer-plugins-rs/0001-Update-Cargo.lock-for-non-git-dependencies.patch),
so at 0.15.4, 52 of its 1118 `cargo2` crates differ in version from upstream's `Cargo.lock`. They
are all gtk-rs/gstreamer-rs binding crates, and none reaches `rustls-webpki`. The
upstream lock's graph is only valid for the trace if the patch leaves the crates on the
path alone. Check that the patch doesn't name them (`grep -ciE 'rustls|hyper|librespot'`
on it gave 0 here), and diff the element's `cargo2` `{name, version}` set against the
lock's registry packages before trusting the BFS.

`0.101.7` is ignored in `.grype.yaml` (class 2 there) — proven unreachable from every
plugin cdylib krytis actually builds. `0.102.8` is reachable from a plugin that *is* built:
`spotify` enables `librespot-core`'s `rustls-tls-native-roots` feature, which (confirmed
from `librespot-core`'s own `Cargo.toml.orig` on crates.io) unconditionally turns on
`hyper-proxy2/rustls`, so the vulnerable path is compiled in regardless of runtime proxy
usage. Until 2026-11-21 it stayed flagged for that reason. #500 then dropped the plugin
from the image: `oci/krytis/image.bst` deletes `libgstspotify.so` at assembly time, so
the version reaches nothing that ships, and `.grype.yaml` ignores it with the same
class-2 justification under case (b). A grep for `spotifyaudiosrc` on 2026-11-21 found
no consumer in `elements/`, `files/` or `mise/tasks/`. Flatpaks load their runtime's
GStreamer, never the host's.

**Deleting the artifact is the cheap way to make a built target unreachable.** Disabling
the meson feature in an override mirror would rebuild the whole Rust workspace on every
fdsdk bump, and it wouldn't shrink the SBOM anyway, because the `cargo2` vendor block
lists the whole workspace either way. The `rm` in `image.bst` is deliberately plain
`rm`, not `rm -f`: if fdsdk stops shipping or moves the plugin, the image build fails, and
the `rm` and the 0.102.8 ignore are removed together rather than leaving an ignore whose
justification no longer has a check behind it.

**When this class applies.** Walk the *entire* build-target dependency graph from
source to show that the vulnerable version is reachable only from (a) targets krytis
never builds or (b) a built artifact deleted from the shipped image. Case (b) requires
a build-time check that the artifact is gone. Here, plain `rm` without `-f` fails the
image build if it cannot delete `libgstspotify.so`. A scan suppression alone never
proves removal. Don't extend an existing rule's `package.version` to a sibling version
without re-walking the
graph for that specific version; different versions of the same crate can easily sit on
different dependency chains (confirmed here: `0.101.7` and `0.102.8` have completely
disjoint reachable-plugin sets).

**Second instance: `zip` 8.6.0 / 8.5.1 (2026-11-01).** GHSA-m665-v7pm-7grj (Critical,
published 2026-10-28) blocked publish run 41326214673 at the pre-build gate. Four more zip
advisories followed the next day. One version was in two vendor snapshots, so both had to
be walked before 8.6.0 could be ignored:

| `zip` | Element | Why it isn't shipped |
|---|---|---|
| 8.6.0 | `core/uutils-coreutils.bst` (uutils 0.12.0) | `dep:zip` behind the `uudoc` feature only |
| 8.6.0 | fdsdk `components/gstreamer-plugins-rs.bst` (0.15.4) | only `burn-store` → `gst-plugin-burn`, not built |
| 8.5.1 | fdsdk `components/python3-maturin.bst` | build-only element, not in the image |

Two shortcuts made this quicker than #500's hand-written BFS:

- **Let cargo resolve the element's own feature set.** Clone the pinned tag, then run
  `cargo tree --locked -e normal,build <the element's cargo flags> -i <crate>`. "Did not
  match any packages" proves the crate is compiled out. Run a control that adds the
  feature you suspect (`uudoc` here) to show that the query can find the crate at all.
  `--all-features` on a big workspace like gst-plugins-rs fails with `--locked`, because
  upstream's lockfile doesn't cover every feature. For those, walk the reverse edges of
  `Cargo.lock` with `tomllib` (a superset of any feature selection).
- **`buildstream-sbom --deps all` includes build-only elements.** A build tool such as
  maturin compiles the crate in but never ships. Check the image itself: the element is
  absent from `/usr/manifest.json` and none of its files are in the image. That counts
  as not reachable from anything krytis ships, which is the same judgment this class
  makes, so it is pinned the same way.

  **Second instance, which first got the wrong fix: ruby 4.0.6 (2026-11-19).**
  BIT-ruby-2026-97229 (`bitnami`, Critical, KEV) blocked publish from 2026-11-18. The first
  PR (#1683) took it for a shipped dependency of `components/opencl.bst` and overrode
  fdsdk's `components/ruby.bst` with 4.0.10. That invalidated the cache of 96 fdsdk elements
  that build-depend on ruby, most of the image among them. A full build then showed no
  ruby at all: no binary, no libruby, no `.rb`/`.gem`, no `/usr/manifest.json` entry.
  `opencl.bst` only build-depends on ruby. `asciidoctor.bst` does runtime-depend on it, but
  asciidoctor is itself only a build tool (man pages), and the image had no `.rb` file at
  all. The override was replaced by a version-pinned `.grype.yaml` rule. **Before carrying
  a newer version of a junction element, check that it ships, in the image itself:** grep
  `/usr/manifest.json`, or look for the element's files in any recent image. A graph check
  has to recurse until it reaches something that ships. One hop is not enough, because a
  runtime dependency of a build tool is still build-only. And `bst show --deps run
  oci/krytis/runtime.bst` lists nothing but the element itself, because that compose
  element pulls the stack in as build dependencies. A `bitnami` match says nothing about
  runtime reachability.

  **The same package kept collecting advisories, one pin each.** Two days later
  (2026-11-20) nine GHSA entries from ruby-lang's 2026-11-18 Regexp/String batch
  (`github:language:binary`) reached the Grype DB and blocked publish run 44638046960 at
  the pre-build gate. The judgment was the same, so they joined the existing ruby group in
  `.grype.yaml` with the same `package.version` pin. Rules are per vulnerability ID, so
  every new advisory against a pinned build-only package blocks once. Re-check that the
  package still doesn't ship before adding to the group, rather than copying the reason
  forward.


### A `cargo update -p X` "fix" is only real if it clears the advisory's actual range

Caught by this same 2026-09-01 re-scan: `elements/desktop/greetd.bst`'s
`bump-tokio-bytes-drop-agreety-deps.patch` (#501/#496) bumped `tokio` 1.37.0->1.42.1
believing that closed GHSA-rr8g-9fpq-6wmg — it didn't. The advisory's patched ranges are
`>=1.44.0,<1.44.2`, `>=0.2.5,<1.38.2`, and `>=1.39.0,<1.43.1`; 1.42.1 falls inside the
third range, so the crate was still vulnerable for four weeks of `main` history despite
the commit message and #483's inventory both stating the CVE was fixed. Root cause: the
original fix reasoned from "bumped past the version the CVE was reported against" rather
than checking the advisory's actual patched-version ranges (GitHub Advisory Database
entries list them explicitly — grep the `Patched versions` field, don't eyeball the
version delta). Fixed by `patches/greetd/bump-tokio-1.43.1.patch` (tokio -> 1.43.1,
tokio-macros -> 2.5.0 for tokio's own `~2.5.0` requirement). **Lesson: after any
`cargo update -p <crate>` vuln fix, re-run `mise run vuln-scan` against the result before
trusting it closed — don't infer closure from the version bump alone.**

### A genuine Critical in a junction component: run fdsdk's pending bump as an override

2026-10-21: the scheduled publish stopped at the pre-build gate on GHSA-8g5g-8vmr-9782
(Pillow ≤ 12.3.0, Critical, published the evening before; fixed in 13.0.0). It was
no false positive: Pillow is a `python3-*` element matched under the python namespace,
and the live image has `/usr/lib/python3.14/site-packages/pillow-12.3.0.dist-info`. So
the fix is a version bump, never a `.grype.yaml` rule. What worked:

- **Find the consumer first.** `bst show --format '%{runtime-deps}'` prints each
  dependency list as multi-line YAML, so a line-oriented filter finds nothing. Prefix
  each record with a sentinel (`--format '@@%{name}|||%{runtime-deps}|||%{build-deps}'`)
  and split on `@@`. For Pillow the only dependent was fdsdk's `components/fwupd.bst`,
  a runtime dependency. If every dependent lists it under `%{build-deps}` only, it doesn't
  ship. Stop here and pin it instead (ruby, § Mitigated: dependency-graph-proven
  unreachable crate versions).
- **fdsdk's autoupdater has usually done the bump already.** It opens one MR per
  branch, master and `release/<series>`, titled `Update components/<name>.bst`. Search
  with `https://gitlab.com/api/v4/projects/freedesktop-sdk%2Ffreedesktop-sdk/merge_requests?search=<name>&state=all`.
  Here master had merged it (!35018) and the 26.08 one (!35059) was waiting on approval.
  A merged master MR with a green pipeline is the evidence that consumers still build.
- **Mirror the MR head, patches included.** Take the element and any `patches/<name>/`
  file from the MR's head SHA (`/-/raw/<sha>/…`). Pillow's carried `drop-pybind.patch`
  had to be regenerated for 13.0.0, so the junction's copy would not have applied. The
  layout matches fdsdk's, so `path: patches/<name>/…` is the same string in both, and
  only the `freedesktop-sdk.bst:` prefixes differ.
- **Gate the exit, not just drift.** The `python3-pil-check` task diffed everything
  except `ref:`. It also failed once the junction's
  version reaches the held one. Without that, the override would quietly pin Pillow
  *behind* the next fdsdk bump.
- **Re-pin the version-pinned rules for that package in the same PR.** The bump made
  `.grype.yaml`'s two `bitnami` Pillow rules, pinned to 12.3.0, match nothing, and both
  CVEs came back at 13.0.0 (Medium/High, so the Critical gate still passed). The
  false-positive judgment has to be re-checked against the new version, not carried
  over: `gh api "/advisories?cve_id=<CVE>"` gives `first_patched_version` (10.3.0 and
  11.3.0, both below 13.0.0), and only then is the pin moved. That change still needs
  the human approval that `vuln-scan-triage` requires.

The patch counts as a carry, so it needs a row in `docs/design/carried-patches.md`
and the element path in the freedesktop-sdk row of `docs/design/upstream-ai-policies.md`.
A new `overrides:` entry also needs its row in `docs/design/image-inventory.md`: run
`mise run image-inventory --write`, then fill in the empty description cell. CI's
`image-inventory --check` fails until that's done, and none of the other checks above
notice the missing row.

**How it ended.** The exit fired on the next junction point release: fdsdk 26.08.5
(#1819) ships Pillow 13.0.0, and `python3-pil-check` failed with "delete" against the
bump branch before anyone looked. Upstream's 13.0.0 element dropped the
`drop-pybind.patch` mirrored here and build-depends on `components/python3-bind11.bst`
instead, so the junction element is not the mirror minus a `ref:`. Removal took the
element, its patch directory, the task, the `overrides:` line, the `update-path-check`
`DERIVED` entry, the rows in `carried-patches.md`, `image-inventory.md` and
`upstream-ai-policies.md`, and a rename of the element's rows in
`files/fakecap-manifest.tsv` to `components/python3-pil.bst` (path column included:
debug-source paths carry the element name). The version-pinned `.grype.yaml` rules stay,
since the version did not move. Run the cleanup on top of the bump branch, so its
CI builds against the junction that makes the override redundant.

### `--fail-on` / severity gating

Both `mise run vuln-scan --fail-on <severity>` and `mise run push --fail-on <severity>` pass straight through to Grype's own `-f/--fail-on` flag (`negligible|low|medium|high|critical`) — Grype exits 2 when a match at or above that severity exists; the wrapping task turns that into a normal non-zero exit. **No flag = warn-only** (report generated and attached either way, never blocks). **`mise run push`'s ordering (#392):** SBOM generation and the vuln scan run *before* login/tag/push — a `--fail-on` breach aborts there, before anything reaches the registry. This is possible because `buildstream-sbom` reads static element/source metadata via `bst show`, which does not require the image to be built (verified: `bst show` reports `oci/krytis/image.bst waiting` — not cached — in a checkout that still produces a complete, accurate SBOM). `.github/workflows/publish.yml` additionally runs `mise run vuln-scan --fail-on <severity>` as its own standalone step *before* `mise run build`, so a blocking finding skips the ~20-25 minute BST build entirely, not just the push — `mise run push`'s own scan-before-push is the defense-in-depth guarantee for the case where that earlier gate is skipped or `mise run push` is run standalone. Before #392, the image was already pushed by the time the scan ran, so `--fail-on` only failed the job after the fact (the same non-blocking shape as dakota's `publish-sbom` job, `continue-on-error: true`) — that ordering is no longer how this works.

### Known bug found and fixed while wiring this: `mise/tasks/sbom` leaked `--output` through env inheritance

`mise/tasks/bst` already documents this pattern (`docs/skills/mise.md` § Propagating flags through tasks that call other tasks) but `mise/tasks/sbom` (#40) missed it: when a *calling* task also declares its own `--output`/`--container` `#USAGE` flag with a different default, mise sets `usage_output`/`usage_container` in the **caller's** environment — and a plain `./mise/tasks/sbom --output foo` subprocess call inherits that env var, since mise only parses `#USAGE` headers for `mise run <task>` invocations, not direct script calls. Without an explicit argv-parsing fallback, the inherited (wrong) value silently wins over the literal flag. Hit for real: `mise run vuln-scan` (its own `--output` default is `krytis.grype.json`) called `./mise/tasks/sbom --output krytis.spdx.json`, and the SBOM silently got written to `krytis.grype.json` instead. Fixed by giving `mise/tasks/sbom` the same literal-argv-consuming loop `mise/tasks/bst` already has for `--container`/`--push`/`--pull`. **Any task that calls another task's script directly and both declare an overlapping flag name is at risk of this** — check for it when adding a new `#USAGE` flag to a task with callers.

## CI: standalone vulnerability-report/diff workflows

Two workflows layer on top of `mise run vuln-scan` without going anywhere near
`publish.yml`'s 420-minute build pipeline, because `bst show` (what
`buildstream-sbom` actually shells out to) reads static element/source
metadata only — confirmed by timing a real run in this repo (2026-09-01,
clean worktree, no artifact cache primed): `mise run vuln-scan` end-to-end
(SBOM generation + enrichment + Grype scan over the full ~7,600-package
graph) took **70.6s**. That number is what makes both of these viable as
fast, isolated jobs on a plain GitHub-hosted runner (both are `runs-on:
ubuntu-26.04`) instead of piggybacking on a real publish run.

- **`.github/workflows/vuln-scan.yml`** — periodic report. `schedule` (weekly)
  + `workflow_dispatch` only, deliberately not `pull_request`: `checks.yml`
  keeps every-PR gates BST-free by design (see its own header comment), and
  this is a *reporting* workflow, not a gate. Writes two things: an inline
  GitHub Actions job summary (`scripts/vuln-summary.py` renders the Grype
  JSON report as Markdown to `$GITHUB_STEP_SUMMARY` — readable in the Actions
  UI with no download) and the raw SBOM/Grype JSON as a workflow artifact
  (`actions/upload-artifact`, 90-day retention) for anything that wants the
  machine-readable form.

- **`.github/workflows/vuln-diff.yml`** — PR gate answering "does this PR
  introduce a *new* vulnerability match versus its base commit?"
  `scripts/vuln-diff.py` diffs two Grype JSON reports on `(vulnerability.id,
  artifact.name, artifact.version)` — the same identity `.grype.yaml`'s own
  ignore rules use, so a PR that adds/removes an ignore rule (like #500/#688)
  shows up as fixed/new exactly like a real dependency change would; each
  report reflects its own commit's own `.grype.yaml`, not a shared baseline.
  Deliberately scans **both** commits fresh, instead of comparing against a
  stored baseline from the periodic report: a PR's base is often not
  tip-of-main (stacked PRs, older base commits, rebases), and a stale stored
  baseline would misreport. Since #1157 the two scans are **parallel jobs**
  (`Scan head for vulnerabilities`, `Scan base for vulnerabilities`), each
  checking out its own commit. They hand their JSON to the `Diff
  vulnerabilities vs base` job as artifacts. That job runs `if: always()` and
  fails when a scan did not succeed. A *skipped* required check counts as
  passing, so letting it skip would make a PR with a broken scan mergeable.
  Its name is the required check in ruleset "Main" and must not change.

  **Both scans are skipped when no scan input changed (2026-11-04).** An
  `inputs` job runs `git diff --name-only base.sha head.sha` over the paths
  that can change a Grype report:
  - the BuildStream graph (`elements/`, `files/`, `patches/`, `project.conf`,
    `include/`);
  - the scan pipeline (`.grype.yaml`, `mise.toml`/`mise.lock` for grype,
    `pyproject.toml`/`uv.lock` for buildstream-sbom, the `vuln-scan`, `sbom` and
    `generate-image-version` tasks, `scripts/enrich-sbom-purls.py`);
  - the gate itself (`vuln-diff.yml`, `scripts/vuln-diff.py`).

  If none of these changed, both sides would produce the same report against
  the same database, so `scan` is skipped. `Diff vulnerabilities vs base` then
  passes and writes the reason to the job summary. It still fails if `inputs`
  didn't succeed, so a broken input check can't wave a PR through. Compare
  against `base.sha`, not the merge base, because the base scan checks out
  `base.sha`. **The path list is now part of the gate's correctness.** A new
  input to the scan pipeline that isn't listed lets a real change skip the
  scan, so add it to the list in the same PR. A workflow path filter
  (`on.pull_request.paths`) can't do this job: it skips the whole workflow,
  and a required check that never reports leaves the PR blocked, not passed.
  The skip was checked locally against #1518 (docs only, `scan=false`) and
  #1517 (an element comment edit, `scan=true`).

  **Grype's database comes from the Actions cache (#1156).** Every fresh
  runner used to download and import the ~3 GB database on its first Grype
  call: ~73s of the head scan, against ~8s for the base scan that reused it
  in the same job. Measured on a workstation (2026-10-09), the download
  (179 MiB) is the small part at 27s. `grype db import`, which decompresses and
  installs it, takes 94s. Restoring the installed `~/.cache/grype/db` from a
  ~0.5 GB cache tarball takes seconds. `grype-db-cache.yml` refreshes it
  daily **on main**, because an entry a PR run saves is visible to that PR
  alone. vuln-diff only restores (`actions/cache/restore`, key
  `grype-db-v6-<date>`, falling back to the newest), and the writer deletes
  superseded entries, so the cache holds one copy. A day-old copy is still
  safe: Grype checks for a newer database (at most every 2h) and downloads
  it, and refuses one older than 5 days.

  **The gate is ARMED at `critical` (since 2026-09-03, #690).** A PR that
  introduces a new match at Critical severity fails the `Diff
  vulnerabilities vs base` check and cannot merge. The floor matches
  `publish.yml`'s own pre-build `mise run vuln-scan --fail-on critical`
  gate, which was the one existing blocking precedent in this repo — one
  bar, not two. Below Critical stays report-only, matching `mise run
  vuln-scan --fail-on`'s "no flag = warn-only" philosophy (§ `--fail-on` /
  severity gating above): the job summary lists every new/fixed match at any
  severity, and only the Critical ones block.

  **When a PR is blocked and has to land anyway,** the first move is a
  `.grype.yaml` ignore rule via the triage flow in § Mitigated: Grype
  `stock-matcher`… — it leaves an auditable, reviewed record in the tree,
  and `vuln-diff.yml` scans each commit with its own `.grype.yaml`, so the
  rule takes effect on the same PR that adds it. `mise run vuln-gate
  --clear` is the emergency escape hatch, not the routine path: it disarms
  the gate repo-wide for every PR, invisibly, until someone re-arms it. If
  you use it, re-arm in the same session.

  **The floor is the repository variable `NEW_VULN_FAIL_ON`, not a value in
  the workflow file** (#730) — flipping the gate, raising the floor, or
  reverting to report-only takes no PR:

  ```bash
  mise run vuln-gate                  # show current posture
  mise run vuln-gate --set critical   # block on new Critical matches
  mise run vuln-gate --clear          # back to report-only
  ```

  Two consequences of moving a security-relevant value out of the reviewed
  tree, both handled rather than assumed away:

  - **A typo has no code review to catch it.** `severity_at_least()` treats
    any severity outside Grype's scale as "never trips the floor", so
    `hgih` — or a trailing space — would leave the gate configured and dead.
    `scripts/vuln-diff.py` therefore validates the floor up front and exits
    **2** on an unrecognized value (1 stays "the gate fired", 0 "clean"),
    and `mise run vuln-gate --set` refuses anything off the list before
    writing it.
  - **Repository variables are not passed to `pull_request` runs from a
    fork** ([community discussion 44322](https://github.com/orgs/community/discussions/44322)),
    so on a fork PR the floor reads empty and this gate cannot block,
    however it is set. `pull_request_target` would see the variable and is
    deliberately not used — it runs fork-authored code with the base repo's
    token. `vuln-diff.yml`'s `Report gate posture` step says so in the job
    summary instead of failing open silently.

Both scan-output JSON files are written outside the repo tree (`$RUNNER_TEMP`
/ the default `krytis.grype.json` in the job workspace), the pattern to watch
for if either workflow grows a step that switches git refs: any Grype/SBOM
output living *inside* the repo tree does not survive a later
`actions/checkout` with its default `clean: true`.

**This bit for real, and not just for output.** `vuln-diff.yml`'s first CI
run (PR #689) failed with `python3: can't open file '.../scripts/
vuln-diff.py': No such file or directory`. The missing file was the
*diffing tool itself*, not the JSON outputs. The job then checked out base
after head, and base (`main` before that PR merged) had no
`scripts/vuln-diff.py`; `clean: true` removed it. The workflow's own tooling
must always run HEAD's version, never whatever (or nothing) the base commit
carries, the same way the base scan must always use *base's own*
`.grype.yaml`. Since #1157 no job switches refs mid-job: the `diff` job
checks out head (sparse, just the script) and gets both reports as
artifacts. **Lesson: when a step is going to check out a different ref
mid-job, everything the *rest of the job* still needs (scripts, generated
data, anything) must already be outside the repo tree before that step
runs, not just the final report output.**
