# Krytis Skill Router

Agent entry point. Load only the skill for your current task — do not load everything.

## Task → Skill

| I need to... | Load |
|---|---|
| Understand BST element syntax and patterns | [`docs/skills/bst.md`](skills/bst.md) |
| Add a package to Krytis | [`docs/skills/bst.md`](skills/bst.md) § Adding a Package |
| Remove a package from Krytis | [`docs/skills/bst.md`](skills/bst.md) § Removing an element touches more than the element |
| Debug a build failure | [`docs/skills/bst.md`](skills/bst.md) § *A cached failed artifact is replayed, not rebuilt* |
| Recover from builds that all die in `Query cache` with a casd `FetchTree`/`FindMissingBlobs` error, after the disk under `~/.cache/buildstream` crashed (`mise run bst-cache-repair`) | [`docs/skills/bst.md`](skills/bst.md) § Repairing the local cache after the filesystem under it crashed |
| Write or debug an element's `integration-commands`, or a `mise run cracklib-dict-check` failure | [`docs/skills/bst.md`](skills/bst.md) § An integration command's tools are not implied by the element that ships it |
| Understand the OCI assembly pipeline | [`docs/skills/bst.md`](skills/bst.md) § OCI Assembly Pipeline |
| Ship headers or `.pc` files on the host for local native builds (a devel exception such as libdbus for `libdbus-sys`), or check them (`mise run devel-exceptions-check`) | [`docs/skills/bst.md`](skills/bst.md) § Shipping one element's devel split |
| Package a Rust project | [`docs/skills/bst.md`](skills/bst.md) § Rust / Cargo Projects |
| Package a Zig project, or regenerate a `build.zig.zon` dep list | [`docs/skills/bst.md`](skills/bst.md) § Zig Projects |
| Package a Python project (`kind: pyproject`), including a C extension | [`docs/skills/bst.md`](skills/bst.md) § Python Projects (`kind: pyproject`) |
| Package a prebuilt desktop app — choose `.deb` vs portable tarball, defuse an Electron self-updater | [`docs/skills/bst.md`](skills/bst.md) § Electron self-updaters on a read-only image |
| Backport a patch onto a release pinned by a junction | [`docs/skills/bst.md`](skills/bst.md) § Mirroring a junction element to patch its *source* |
| Add, drop or audit a carried patch or fork pin (`mise run patch-inventory-check`) | [`docs/design/carried-patches.md`](design/carried-patches.md), [`docs/skills/bst.md`](skills/bst.md) § Mirroring a junction element to patch its *source* |
| Find out whether an upstream accepts AI-assisted patches, issues or comments before proposing one (and how its rules treat krytis's `Assisted-by:` trailer), or add a row after a new carry or upstream citation (`mise run upstream-policy-check`) | [`docs/design/upstream-ai-policies.md`](design/upstream-ai-policies.md) |
| List what krytis adds to the image outside freedesktop-sdk/gnome-build-meta, or update that list after adding/removing an element (`mise run image-inventory`) | [`docs/design/image-inventory.md`](design/image-inventory.md) |
| Change sleep on AC unplug with the lid shut | [`docs/skills/desktop.md`](skills/desktop.md) § Lid policy per power source |
| Work with greetd / noctalia-greeter / wlroots rendering | [`docs/skills/desktop.md`](skills/desktop.md) |
| Debug a `mise run dbus-activation-check` failure (two packages claim one D-Bus name), or remove a junction element's activation file without mirroring it | [`docs/skills/desktop.md`](skills/desktop.md) § Two activation files for one D-Bus name |
| Change which terminal `Mod+Return` opens, or which one runs commands for other apps (`xdg-terminal-exec`, noctalia's `Terminal=true` entries) — they are wired separately | [`docs/skills/desktop.md`](skills/desktop.md) § TerminalEmulator is a category, not a capability |
| PAM stack, keyring integration, FIDO2 auth flow | [`docs/skills/pam.md`](skills/pam.md) |
| Understand why krytis runs oo7 rather than gnome-keyring, and what the cutover cost (#84, closed 2026-09-04) | [`docs/design/secrets-service.md`](design/secrets-service.md) |
| Re-pin oo7, or check whether an upstream oo7 fix actually helps krytis (`mise run oo7-prompter-test`, `mise run oo7-login-race-test`, `mise run passwd-keyring-test`) | [`docs/skills/pam.md`](skills/pam.md) § *oo7's prompter detection, and the patch krytis no longer needs*, § *Login auto-unlock is lost to a race* |
| Implement `org.gnome.keyring.SystemPrompter` outside a shell (#1502): why PyGObject's `GcrPrompt` segfaults gcr, what the Rust (zbus + gtk4-rs) prompter needs, and how to drive either on a private bus | [`docs/skills/pam.md`](skills/pam.md) § Implementing `GcrPrompt` in Python (PyGObject) segfaults gcr, § A Rust prompter (zbus + gtk4-rs + gtk4-layer-shell) passes against oo7 and gcr's client |
| Change or re-pin `desktop/krytis-prompter.bst`, the standalone D-Bus-activated SystemPrompter (#1502), or debug a prompt that never appears (`mise run krytis-prompter-test`) | [`docs/design/secrets-service.md`](design/secrets-service.md) § A standalone prompter: krytis-prompter; [`docs/skills/pam.md`](skills/pam.md) § Writing an `org.gnome.keyring.SystemPrompter` provider: reply ordering is the whole game |
| Change SSH config, sshd auth policy, or make SSH work for some account type (`mise run homed-ssh-fallback-test` for systemd-homed users) | [`docs/skills/pam.md`](skills/pam.md) § `UsePAM yes` — **read the priority note first: SSH is opt-in and not a release blocker** |
| Find out why the root disk is full when `du` can't account for it, check whether a systemd-homed image strands btrfs space (`mise run homed-image-check`), or prove the offline-discard fix in a VM (`mise run homed-discard-test`) | [`docs/skills/pam.md`](skills/pam.md) § Offline discard strands btrfs extents |
| Debug a login that fails right after a logout ("Login service stopped responding. Restart greetd." — greetd is not the cause), or size a systemd-homed home area | [`docs/skills/pam.md`](skills/pam.md) § A logout shrink blocks the next login |
| Stop a lock-screen click or key from re-running an action on wake (the click that woke the laptop pressed Suspend), or change noctalia's wake guard | [`docs/skills/desktop.md`](skills/desktop.md) § A wake click must not press a lock-screen button |
| Change or debug **lock screen** authentication — note it runs the `login` stack, so `greetd` decisions do not apply to it; the `Access denied` / `setuid failed` account-phase lines on a FIDO2 unlock are expected | [`docs/skills/pam.md`](skills/pam.md) § The lock screen authenticates through `login`, not `greetd` |
| Change what the first-boot wizard prompts for or creates (initial account, keymap, timezone) | [`docs/design/first-boot-setup.md`](design/first-boot-setup.md) |
| Secure boot, signed UKI, reproducible seal and `EFI_TIME` ordering (`mise run seal-uki`, `seal-repro-test`), TPM/PCR interaction with LUKS | [`docs/skills/secure-boot.md`](skills/secure-boot.md) |
| Generate or debug the firmware key-enrollment `.auth` files, refresh the dbx revocation list, or check whether a binary is revoked (`mise run enroll-test`, `mise run fetch-microsoft-dbx`, `mise run dbx-check`, `scripts/parse-efi-auth.py`) | [`docs/skills/secure-boot.md`](skills/secure-boot.md) § Every shipped `.auth` enrolled an empty allow-list |
| Bring an already-enrolled machine's dbx up to date (`mise run dbx-append`) | [`docs/skills/secure-boot.md`](skills/secure-boot.md) § Updating an enrolled machine's dbx is a KEK-signed append (#1060) |
| Decide which boot-chain tests to run for a change, or find what is still untested | [`docs/design/secure-boot-testing.md`](design/secure-boot-testing.md) |
| Debug an update that rebooted into the old image, or `bootc status` failing with `Opening ref 'streams/oci-manifest-sha256:…'`; change how `starlit-update` runs `bootc upgrade` | [`docs/skills/bootc-vm.md`](skills/bootc-vm.md) § A second staged update breaks bootc until the orphan is removed |
| Work on gaming support, or wonder why there is no native Steam/gamescope/sysext | [`docs/design/gaming-variant.md`](design/gaming-variant.md) |
| Make Discord show games a flatpak Discord can't detect (WoW under Faugus), or package presence-bridge (kitten-lily/presence-bridge) | [`docs/design/presence-bridge.md`](design/presence-bridge.md), [`docs/skills/bst.md`](skills/bst.md) § Flatpak sandboxing: Discord RPC and game detection |
| Stop a Wine/Proton game (WoW, Hearthstone) locking the pointer to its window on umbriel, or edit a running Faugus prefix's registry | [`docs/skills/desktop.md`](skills/desktop.md) § Wine games lock the pointer to their window on umbriel: set `GrabPointer=N` |
| Make a browser extension reach its desktop app (KeePassXC, 1Password, Bitwarden) from a **Flatpak** browser, or wonder whether Proton Pass's `me.proton.pass.nm.json` does anything on Linux (it doesn't) | [`docs/design/native-messaging-proxy.md`](design/native-messaging-proxy.md) |
| Replace native Proton Pass with the Flathub `me.proton.Pass`, or debug a sandboxed app whose copy button shows "copied" but pastes the old clipboard | [`docs/design/proton-pass-flatpak.md`](design/proton-pass-flatpak.md), [`docs/skills/desktop.md`](skills/desktop.md) § Sandboxed apps can't reach the clipboard through Xwayland without an X11 window in focus |
| Debug the Zed Flatpak (`dev.zed.Zed`): toolchains, terminal, git signing, where its settings live, why there's no `zed` command | [`docs/skills/desktop.md`](skills/desktop.md) § Zed's Flatpak runs on the host, not in its sandbox |
| Add a Flatpak to what krytis preinstalls, including on existing installs | [`docs/skills/bst.md`](skills/bst.md) § Flatpak Pre-install Service Pattern |
| Change krytis's swap (zswap, the `/var/swap` swapfile, swappiness), read why zram was dropped, or debug a `mise run swap-audit` failure | [`docs/skills/swap-tuning.md`](skills/swap-tuning.md) |
| Use or extend mise tasks and tool installation | [`docs/skills/mise.md`](skills/mise.md) |
| Reference or borrow from the sibling zirconium-hawaii project | [`docs/skills/zirconium-hawaii.md`](skills/zirconium-hawaii.md) |
| Build, change or debug the seed-and-migrate live ISO (`mise run build-live-iso`, `files/live-iso/`, `elements/iso/`), the second ISO next to fisherman's (#1939) | [`docs/skills/live-iso.md`](skills/live-iso.md), decision: [`docs/design/live-installer.md`](design/live-installer.md) |
| Reference the upstream live-ISO/installer project krytis's ISO pipeline was forked out of | [`docs/skills/dakota-iso.md`](skills/dakota-iso.md) |
| Debug an ISO install that fails over a previously used disk (`unknown filesystem type 'crypto_LUKS'` after the OS is written), or change the carried btrfs-progs patch (`mise run mkfs-reformat-test`, `mise run btrfs-progs-check`) | [`docs/skills/krytis-live-config.md`](skills/krytis-live-config.md) § A reinstall over an encrypted disk kept the old LUKS headers |
| File or triage an issue (pick its `effort:*` label, `mise run labels-sync --check`), move one to a `kitten-lily/*` fork, or manage the GitHub Project board, milestones, or issue hierarchy | [`docs/skills/github-projects.md`](skills/github-projects.md) — issues: § Effort labels; moves: § Move an issue to a `kitten-lily/*` fork |
| Set up a worktree / branch, or follow the self-improvement loop | [`docs/skills/workflow.md`](skills/workflow.md) |
| Write a feature on a `kitten-lily/*` fork so krytis can carry it and upstream can take it | [`docs/skills/workflow.md`](skills/workflow.md) § Writing a feature on a fork: upstream-shaped from the first commit |
| Sync the dakota/zirconium-hawaii/dakota-iso mirrors and mine them for lessons | [`docs/skills/upstream-sync.md`](skills/upstream-sync.md), skill: `.claude/skills/upstream-lessons/` |
| Refresh Bluefin's Bazaar curated app list as Flatpak candidates (#245, `mise run bazaar-recommends-diff`) | [`docs/design/bazaar-curated-candidates.md`](design/bazaar-curated-candidates.md), skill: `.claude/skills/bluefin-bazaar-recommends/` |
| Change Bazaar's curated page, blocklist, or its `/etc` access permission (`files/bazaar/`, `config/bazaar-config.bst`), or test them without a rebuild | [`docs/skills/bst.md`](skills/bst.md) § Bazaar curated config and the host-etc permission |
| Triage Codacy's issues on main or a PR, decide whether a Codacy finding is real before ignoring it (`mise run codacy-issues`), or request another AI Reviewer pass after a HIGH fix, at most twice per PR (`mise run codacy-review`) | [`docs/skills/codacy.md`](skills/codacy.md) |
| Audit a skill/design doc for rot, or fact-check a claim that sent you hunting for a file that isn't there (`mise run docs-links`) | skill: `.claude/skills/skill-rot-audit/`, [`AGENTS.md`](../AGENTS.md) § Skill files rot too |
| Run a build or VM job alongside other Axel threads, or work out why `heavy-lock` waits, releases or refuses (`mise run heavy-lock`) | [`AXEL.md`](../AXEL.md) § Builds and VM runs share the machine with other threads, [`docs/skills/heavy-lock.md`](skills/heavy-lock.md) |
| Generate/attach the SBOM or run the Grype vuln scan (`mise run sbom`, `mise run vuln-scan`, `mise run push`) | [`docs/skills/sbom.md`](skills/sbom.md) |
| Re-check Grype vuln-scan false positives, or update `.grype.yaml`'s ignore list | [`docs/skills/sbom.md`](skills/sbom.md) § Mitigated: Grype `stock-matcher`..., skill: `.claude/skills/vuln-scan-triage/` |
| Change `.github/renovate.json5`, enable a manager, or decide what auto-merges (`mise run renovate-check`) | [`docs/skills/renovate.md`](skills/renovate.md) |
| Sign the published image/SBOM/vuln report with cosign, move or roll back `:latest`/`:sealed`, or work on the publish workflow (`mise run sign`, `mise run promote`, `.github/workflows/publish.yml`) | [`docs/skills/signing.md`](skills/signing.md) |
| Set up FIDO2-backed **git commit** signing, or fix a commit showing Unverified on GitHub | [`docs/skills/fido2.md`](skills/fido2.md) § Signing git commits with the same key, [`docs/skills/workflow.md`](skills/workflow.md) § Getting a Commit Signature to Show "Verified" |
| Write a design doc or an implementation plan | [`AGENTS.md`](../AGENTS.md) § Plan & Design Docs — `docs/design/` vs `docs/plans/` |

## Reference Docs

| Topic | File |
|---|---|
| Agent workflow, decision gates, skill mandate | [`AGENTS.md`](../AGENTS.md) |
| Enroll secure boot keys on real hardware | [`docs/secure-boot-enrollment.md`](secure-boot-enrollment.md) |
| User notice: the installer left a plain-text disk passphrase on TPM-machine installs; what the image removes and why to change the passphrase (#1280) | [`docs/disk-passphrase-leak.md`](disk-passphrase-leak.md) |
| Architecture, rationale, deferred work | [`docs/design/`](design/) |
| Live execution plans (dated) | [`docs/plans/`](plans/) — completed ones in [`done/`](plans/done/) |

## Full Skill Index

Skills are added to `docs/skills/` as they are written. Check that directory for the current list.
