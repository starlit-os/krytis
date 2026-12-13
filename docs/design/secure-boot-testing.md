# Secure Boot & Sealed Image — End-to-End Testing Plan

How to convince yourself a boot-chain change actually works, what each gate can and
cannot prove, and what is still untested. Written after #371 and #438, where two
separate gates were green while the thing they appeared to test was broken.

**The governing lesson:** every gate here has a blind spot, and the blind spots are
not obvious from the command name. `boot-test --secure` passed for months against an
image whose own key files enrolled nothing, because it never used them. Read the
"cannot prove" column before trusting a pass.

---

## 1. Change → what to run

Find the row that describes your change and run everything in it. Tiers are defined
in §2.

| You changed | Run | Why |
|---|---|---|
| Docs only | T0 | `docs-links` catches dead `docs/…` references, dead backticked repo paths, and `mise run <task>` names that no longer exist |
| A `mise` task, `scripts/` | T0 + whatever that task gates | Task flags are silently ignorable — see trap T-6 |
| An element that is not kernel/systemd/bootc | T1 | Composition and lint |
| `elements/core/systemd*`, `elements/stacks/bootc.bst`, the kernel | T1 + T2 + T3 | systemd-boot and systemd-stub change, so the whole signed chain changes |
| `Containerfile` (the `sealed` stage), `files/boot-keys/`, `files/microsoft-uefi-certs/` | T1 + **T2 in full** | This is the `.auth`/signing surface. #438 lived here |
| `Containerfile.seal-uki`, anything affecting the composefs digest | T1 + T2 + T3 | The digest is verified at install time, not build time |
| `elements/config/secureboot-loader-conf.bst`, `loader.conf` handling | T2 (`enroll-test`) + T4 | Enrollment policy is firmware-visible; the VM answer differs from hardware |
| `mise/tasks/{build-iso,iso-container-build,verify-iso-payload}`, `scripts/iso-sd-boot.sh`, `live/` | T3 | The ISO is the only artifact that exercises the offline payload (the `/OCI` layout and its `media-input.json` receipt) |
| Kernel cmdline / `files/bootc-config/*.toml` | T1 + T2 + T4 | A UKI freezes the cmdline; FIDO2 unlock depends on it (trap T-9) |
| Publishing (`push`, `publish.yml`) | T1 (CI now runs `enroll-test` against the published `:sealed` tag automatically — the sealed-publishing part of G-1 is resolved, see §6) | `publish.yml` builds and pushes sealed since #450, on every publish since #2084 |
| Nothing — periodic confidence check | T0 + T1 + T2 | ~10 minutes, catches drift from dependency bumps |

---

## 2. Tiers

Runtimes are measured on the dev box (8-core Zen 3, KVM, btrfs), not estimated.

| Tier | Scope | Cost | Root? |
|---|---|---|---|
| **T0** | Static checks | seconds | no |
| **T1** | Build gates | ~6 min | no |
| **T2** | VM boot gates | ~1–10 min | mostly no |
| **T3** | Full ISO install E2E | ~20–40 min | no |
| **T4** | Real hardware | manual | physical access |

Prerequisites for T2/T3: `/dev/kvm` readable and writable, `qemu-system-x86_64`,
`edk2-ovmf` **secboot** variant, `virt-fw-vars`, `mtools`, `unsquashfs`, `python3`.
On a Krytis host `sshpass`, `socat` and `xorriso` are absent by design — the tooling
already routes around all three (`scripts/e2e-lib.sh` falls back to OpenSSH's
`SSH_ASKPASS_REQUIRE=force` and a python HMP client; `xorriso` runs from the
`iso-tools` container). `mksquashfs`/`unsquashfs` *are* present, from
`stacks/dev-tools.bst`'s `squashfs-tools`.
T3 needs ~60 GB free on `/var/tmp`
(4.5 GB ISO, 7 GB payload archive, a 64 GB sparse install disk, a 16 GB scratch disk).

---

## 3. The gates

### T0 — static (seconds, no VM)

| Gate | Proves | Cannot prove |
|---|---|---|
| `mise run ensure-sealed-image-test` | `scripts/ensure-sealed-image.sh` re-seals when the `seal-inputs` label is missing or differs and not otherwise, and both seal `FROM`s follow their build args (busybox fixtures, private podman store, no keys or root; #1582) | that a real seal's label matches what the script computes — only a seal does |
| `mise run docs-links` | every `docs/…` reference, markdown link, backticked repo-relative path and backticked `mise run <task>` resolves | nothing about behaviour |
| `scripts/parse-efi-auth.py <f.auth>` | each signature list carries a parseable certificate, and prints its subject | that the firmware will *accept* the file (signature, timestamp ordering, variable name) |
| `mise run generate-ovmf-vars` | the test varstore's db matches the sealed image's `db.auth` byte count, and refuses to finish when it does not | that either one is *correct* — only that they agree |
| `mise run verify-iso-payload` | the ISO's `/OCI` layout is intact (every blob's digest and size) and its config digest is the exact image ID expected; the `media-input.json` receipt pins that layout; the baked installer recipe's `image`/`imgref`/`targetImgref` equal the receipt's `image` (#1248, #1479) | that the image boots |

`parse-efi-auth.py` is the cheapest gate that would have caught #438: the shipped
files reported `SignatureSize=16` on all five entries.

### T1 — build gates (~6 min, no VM)

| Gate | Time | Proves | Cannot prove |
|---|---|---|---|
| `mise run lint` | ~2 min | the Containerfile builds; `bootc container lint` passes | anything about the sealed stage (`SEAL_SECURE_BOOT=false` there) |
| `mise run seal-repro-test` | two full seals (long) | two `--no-cache` seals of one tree give byte-identical `krytis.efi`, `systemd-bootx64.efi`, `.auth` files and `:sealed-base` dumpfile (#1582) | that the output is the same on another machine or after an input changes; it also doesn't check the `EFI_TIME` ordering |
| `mise run seal-uki` | ~3.5 min | the two-phase sealed build succeeds; `systemd-sbsign` signs the loader (signing time pinned to db's notBefore, #1329); `assert_esl` confirms every signature list is non-empty; `bootc container ukify` computes a digest | that the digest *matches at install time* — only T3 checks that |

`assert_esl` is a build-time gate, so a regression of #438 fails here rather than in
firmware. It reads each list's `SignatureSize` field; 16 means no certificate.

### T2 — VM boot gates (no root except where noted)

| Gate | Time | Proves | Cannot prove |
|---|---|---|---|
| `mise run enroll-test` | **8 s** | the image's **own** `.auth` files enrol into a setup-mode firmware, and the firmware then verifies the signed loader | anything about the OS, the UKI, composefs, or the installer — it boots an ESP with three files on it |
| `mise run boot-test` | ~3 min ⚠ root | image → disk install, boots, reaches `running`, SSH health assertions | nothing about the ISO path or enrollment |
| `mise run boot-test --secure` | ~3 min ⚠ root | the signed image boots against a **pre-enrolled** varstore | **it never touches `loader/keys/auto`** — this is exactly the blind spot that hid #438 |
| `mise run boot-test --secure --expect-fail` | ~8 min ⚠ root | enforcement refuses the unsigned image, asserted on the firmware's own rejection line | that the *signature* is what was refused (any failure in that image looks the same) — the byte-flip variant isolates it |
| `mise run boot-test --reuse-disk <disk> [--secure]` | 20 s–4 min | boot + health on an already-installed disk, unprivileged | any first-boot behaviour: host keys, `systemd-firstboot`, `/etc` writability, and enrollment policy (trap T-4) |
| `mise run upgrade-test` | ~3 min + pull | `bootc upgrade` on an installed sealed system, then a reboot into the result, still enforcing and healthy | anything about a *newer* image — it follows whatever the configured stream holds (previously broken, see the closed G-2) |
| `mise run selfenroll-test` | **66 s** | the full chain on a real installed disk against a pristine firmware — see T3 below, where it belongs in the sequence | the manual enrollment prompt (a VM auto-enrols) |
| `mise run esp-update-test` | ~1 min | on an **encrypted** installed disk, `systemd-boot-update.service` finds the ESP (`config/esp-automount.bst`) and replaces an older planted systemd-boot with the image's own on one boot (#1328) | enforcement: it boots without Secure Boot, because `boot-test` can't answer the LUKS prompt under it |

The last three need an installed disk: T3's `iso-install-test` leaves one behind at
`/var/tmp/krytis-install.img`, and `esp-update-test` needs the encrypted one
`luks-install-test --keep` leaves at the same path. All three boot a *copy* of it, so
the disk stays a first-boot disk and can be reused (trap T-4).

⚠ = `generate-disk` needs `CAP_SYS_ADMIN` for loop devices and a real mount; no
rootless path exists. On a host without passwordless sudo, use T3 instead — it
installs inside a VM and needs no host root at all.

`enroll-test` and `boot-test --secure` answer *different questions* and neither
substitutes for the other. Run both.

### T3 — full ISO install E2E (no root)

```bash
mise run build-iso --sealed --debug        # ~6-8 min, runs verify-iso-payload itself
mise run iso-install-test --secure         # ~4 min, install + enforced boot
mise run build-iso --debug                 # ~11 min, the unsigned control
mise run iso-install-test --secure --expect-fail   # ~11 min, negative
```

| Gate | Proves | Cannot prove |
|---|---|---|
| `build-iso --sealed` | the payload is embedded with its content unchanged (layout config digest equals `:sealed`'s image ID; layers are gzip-recompressed, which leaves the config and diff_ids alone) | that the composefs digest survives — inferred from config-digest identity, confirmed at install |
| `iso-install-test --secure` | ISO → live session → fisherman → `bootc install` → boot under enforcement, plus `recipe.json`/`media-input.json`/`/OCI` layout/`targetImgref` all working | first-boot **self**-enrollment (the varstore is pre-enrolled here) |
| `iso-install-test --secure --expect-fail` | an unsigned install is refused under enforcement | same signature-isolation caveat as T2 |

`--debug` is mandatory for both install tests: the installer is driven over SSH and
krytis is pubkey-only without the debug drop-in. The task refuses a non-debug ISO in
0.2 s rather than timing out (trap T-7).

**Self-enrollment on the real artifact** is the strongest single check that exists,
and it is `mise run selfenroll-test` — **66 s**, no root. Run it after
`iso-install-test`, which leaves the installed disk behind for it:

```
mise run iso-install-test --secure     # ~4 min, leaves /var/tmp/krytis-install.img
mise run selfenroll-test               # 66 s
```

It boots a *copy* of that disk against a **pristine** varstore — setup mode, no keys,
i.e. a machine that has never seen krytis. `.ovmf-vars-secure.fd` would defeat the
point: the keys are already in it, so nothing would need enrolling and
`boot-test --secure` covers that case already.

A pass looks like this, and every line of it is load-bearing:

```
BdsDxe: starting Boot0002 …                     <- setup mode, nothing enforced yet
Enrolling secure boot keys from directory: \loader\keys\auto
Custom Secure Boot keys successfully enrolled, rebooting the system now!
BdsDxe: starting Boot0002 …                     <- enforcing now, and it still starts
state: running
sb: Secure Boot: enabled (user)
image: ghcr.io/starlit-os/krytis:sealed
failed-units:
```

The `systemd-boot@…` and `systemd-stub@…` lines that used to sit under each of those
`BdsDxe: starting` lines were EFI_DEBUG output, not part of a release build, and are
gone from the shipped image — see
[`docs/skills/secure-boot.md`](../skills/secure-boot.md) § The systemd-boot@ serial
banner is a debug artefact. The firmware's line is what carries "loaded and entered",
and the probe's own output carries the rest.

The task distinguishes four failure modes rather than reporting one "it broke":
never enrolled, enrolled-then-refused (#438's shape), enrolled and enforcing but not
healthy, and reached `running` without Secure Boot actually on. The last one matters —
a boot that comes up fine with enforcement silently off proves nothing.

| Proves | Cannot prove |
|---|---|
| the whole chain on a real install: ESP layout, `.auth` files, UKI, composefs, first-boot units, all of it | the **manual** enrollment prompt — a VM is "safe" to systemd-boot, so `if-safe` enrols without asking (trap T-4, #444). The prompt path is T4 only |

### T4 — real hardware (manual, per release)

Executed once, on one machine: a Lenovo ThinkPad (MTM 21HES06C1G, UEFI N3QET52W 1.52)
against `ghcr.io/starlit-os/krytis:sealed` `sha256:398829f8…`, 2026-08-07. The full run
record, measured certificate deltas and per-step evidence are on #535. One firmware is
still one firmware (G-6): a pass here is a data point, not coverage of the class.

This list is the *inventory* — what is uncovered and why. The ordered procedure for
actually running it, with expected values and failure signatures, is
[`docs/secure-boot-enrollment.md`](../secure-boot-enrollment.md) § T4.

- [x] Firmware in Setup Mode, `secure-boot-enroll manual`: the systemd-boot menu
      offers the key set, the user selects it, enrollment succeeds, the machine boots
      enforcing. (In a VM `if-safe` auto-enrols and never shows the prompt, so this is
      T4-only.) #535: prompt text matched the runbook verbatim, self-rebooted, and the
      TPM PCR barrier ran and succeeded on the next boot. The menu-entry wording itself
      was not captured.
- [x] OEM keys are replaced, not merged — confirm the documented limitation is what
      users actually see, and that the machine still boots. #535: every variable size
      matched the prediction to the byte; `db` lost both Lenovo CAs with no observable
      device loss. That run had no pre-enrollment device list to diff against; #536
      added the baseline to step 1.
- [x] A Microsoft-signed EFI binary still runs (Option ROM, UEFI shell, or a Windows
      dual-boot entry) — this is the *only* real test of bundling the MS CAs into
      `db.auth`. No offline MS-signed binary is available for the VM path. #535: Ubuntu
      shim 15.8 (MS Corporation UEFI CA 2011) loaded.
- [ ] A revoked binary is **refused** under enforcement. Untested in #535: no revoked
      binary could be sourced. A verified candidate now exists (CentOS 7.2's shim,
      confirmed with `mise run dbx-check`); only the hardware boot remains. Tracked in
      #534 (see also G-5).
- [x] FIDO2 LUKS unlock under a sealed UKI. The original #535 run failed because
      `systemd-gpt-auto-generator` builds the root volume's options itself and ignores
      `rd.luks.options=`; #543/#544 added `krytis-fido2-root-unlock.service`, and
      `elements/core/initramfs.bst` asserts its runtime pieces. Completed on the ThinkPad
      with a PIN-set key on 2026-11-11 for #1574: correct PIN + touch unlocked before the
      generated passphrase unit, a rejected PIN path reached the disk passphrase, and the
      explicit `-` fallback logged `Passphrase fallback selected` at 12:11:26 before
      `systemd-cryptsetup@root.service` started at the same timestamp and unlocked normally.
      See `docs/skills/fido2.md` § A PIN-requiring credential: the wrapper asks for the PIN
      itself.
- [x] `bootc upgrade` to a newer sealed image, then reboot, still enforcing. #535.
- [x] `bootc rollback` under enforcement. #535.

---

## 4. Release sequence for a sealed image

Ordered so each step's failure is cheap and unambiguous.

1. `mise run lint` — Containerfile sane.
2. `mise run seal-uki` — sealed build, `assert_esl` passes.
3. `scripts/parse-efi-auth.py` on the image's three `.auth` files — expect
   `CN=Database Key` + all five Microsoft CAs, `CN=Key Exchange Key`, `CN=Platform Key`.
4. `mise run generate-ovmf-vars` — must report `Matches …db.auth (8891 bytes)`.
5. `mise run enroll-test` — 8 s, the image's own keys work.
6. `mise run boot-test --secure` (or T3 if no root) — the signed image boots enforcing.
7. `mise run build-iso --sealed --debug` — embed gate passes.
8. `mise run iso-install-test --secure` — real install path.
9. `mise run selfenroll-test` — the scenario a user actually hits: a machine with no
   keys, enrolling krytis's own, then booting enforcing.
10. `mise run iso-install-test --secure --expect-fail` — the negative still fires.
11. Build the medium you will actually carry to hardware, around the **published**
    image rather than this checkout's:

    ```bash
    podman pull ghcr.io/starlit-os/krytis:sealed
    mise run build-iso --sealed --payload-image ghcr.io/starlit-os/krytis:sealed \
                       --compression release          # note: no --debug
    ```

    Steps 7–8 embed *local* bits wearing the published name, which is right for
    iterating and wrong for release validation: a sealed image's UKI bakes a digest
    of its own rootfs, so local bits prove nothing about whether the artifact users
    install is self-consistent (the G-2 failure mode). `build-iso` verifies the
    embed byte-for-byte either way.

12. **You cannot install-test the medium from step 11.** `iso-install-test` drives
    the installer over SSH, which needs a `--debug` ISO, and a release medium must
    not ship a live session with sshd enabled. Test a debug twin of the same
    payload instead, then carry the non-debug one:

    ```bash
    mise run build-iso --sealed --payload-image ghcr.io/starlit-os/krytis:sealed \
                       --debug --output-dir output-debug
    mise run iso-install-test --secure --payload-image ghcr.io/starlit-os/krytis:sealed
    ```

    The twin differs from the release ISO only in the live session's sshd drop-in;
    the embedded payload is the same object, and both runs assert that.

13. T4 checklist on at least one physical machine before calling a sealed image
    releasable.

**Order of steps 2 and 6 doesn't matter any more:** `scripts/ensure-sealed-image.sh` used to
compare `Created` with `:latest`, so a `mise run lint` after the seal made `:sealed` look
stale. Since #1582 it compares the seal's `seal-inputs` label with the current
`krytis-input` and seal inputs, which `lint` doesn't touch (`docs/skills/secure-boot.md`
§ Sealed-image freshness is a label, not `Created`).

---

## 5. Traps that have already produced wrong conclusions

Each of these cost real debugging time. They are ranked by how convincingly they lie.

- **T-1 · A sealed system cannot be judged from the serial console.** `console=ttyS0`
  is a kernel argument and a UKI freezes those, so a sealed guest prints nothing after
  the firmware's own `BdsDxe: starting` line. A serial grep for `Reached target
  Graphical Interface` reports a timeout for a perfectly healthy boot. Use SMBIOS
  type-11 systemd credentials, which need no cmdline. *"Nothing after `BdsDxe:
  starting`" means the harness went blind, not that the boot failed.*
- **T-2 · `boot-test --secure` says nothing about the image's own keys.** It boots a
  varstore `virt-fw-vars` pre-enrolled, bypassing `loader/keys/auto` entirely. Pair it
  with `enroll-test`, always.
- **T-3 · A silent guest is INCONCLUSIVE, never a rejection.** Negative tests must
  assert the firmware's `Access Denied`/`Security Violation` line. "SSH never answered"
  is true of every broken image.
- **T-4 · An install disk stays a first-boot disk forever.** `boot-test` always boots a
  *copy*, so the source is never mutated. Reading `/boot/loader/loader.conf` inside such
  a guest shows `secure-boot-enroll manual` written seconds earlier by the first-boot
  oneshot — long after the firmware already chose. That is how "manual doesn't work"
  got into the skill file, wrongly.
- **T-5 · Header counts are not contents.** `sig-list-to-certs` reported three X509
  headers in a `db.esl` that contained three *empty* lists, and the zero-byte
  extractions were written off as a tool quirk. Arithmetic is the check: one entry is
  `28 + 16 + len(DER)` bytes, so anything near 44 is empty.
- **T-6 · Task flags can be silently dropped at a task → task boundary.** mise does not
  parse a child script's `#USAGE` annotations when one task invokes another directly, as
  `iso-e2e-test` does for `iso-boot-live`/`iso-boot-installed`/`iso-verify-boot` — the
  flags must be forwarded as positional args and the child needs its own argc fallback.
  The same class of bug arrived the other way round before #840: a `just` recipe's
  `VAR={{var}}` prefix shadowed the environment `mise/tasks/build-iso` exported, so every
  `build-iso` flag (`--output-dir`, `--workdir`, `--compression`, `--debug`) was a silent
  no-op for months. That specific mechanism is gone with the `just` delegation, the class
  is not. Assert the effect of a flag; do not trust that it arrived.
- **T-7 · An ISO without `--debug` is not drivable.** krytis is pubkey-only, so the
  installer's password login is refused and the readiness probe times out looking like
  a network fault.
- **T-8 · "Keys enrolled, Secure Boot off" is not representable in OVMF.** It derives
  Secure Boot from PK presence and `virt-fw-vars` has no disable switch. To test an
  unenforced boot, delete `loader/keys` from the *fixture's* ESP with `mtools`.
- **T-9 · The UKI cmdline is a signing-time decision.** `bootc kargs` and `kargs.d`
  edits do nothing on a sealed system. Anything a test needs to inject must arrive as
  a credential, not a karg.
- **T-10 · (Resolved by #840.) A stale sibling `dakota-iso` checkout silently built a
  broken sealed ISO.** `iso-sd-boot.sh` ignores env vars it does not know, so a sibling
  checkout predating `PAYLOAD_SEALED`/`PAYLOAD_REF` produced a mutated payload whose
  composefs digest no longer matched the UKI, failing late in the install. The build engine
  is now in-repo (`scripts/iso-sd-boot.sh`), versioned with the task that calls it, so the
  two cannot drift apart. Kept as a record of *why* the cutover happened; no out-of-repo
  checkout is consulted by any gate in this document.

---

## 6. Coverage gaps, ranked

### G-1 · CI coverage — partly closed, boot gates still manual

**Originally (2026-08): "No CI runs any of this", the highest-risk gap.** At the
time `.github/workflows/` held only `publish.yml`, `track-bst-sources.yml` and
`cache-warm.yml`, and nothing ran `lint`, `seal-uki`, `boot-test`, `enroll-test` or
`build-iso`.

**Today three of those gates run in CI:**

- `checks.yml` (#445) runs the T0 static gates on every PR and push:
  `mise run docs-links`, `mise run mise-lock --check`, `mise run mise-pin-check`,
  plus shell and python syntax checks.
- `verify-sealed.yml` (#457) runs `mise run enroll-test` against the **published**
  `ghcr.io/starlit-os/krytis:sealed` after every successful `publish.yml` run that
  actually published. A run whose `check` job skipped the publish leaves `:sealed`
  unchanged, so the test is skipped too (since 2026-11-04). It installs
  QEMU/OVMF/virt-firmware and `chmod`s `/dev/kvm` exactly as the
  KVM probe below predicted.
- `build-iso.yml` runs `mise run build-iso` on the always-on VPS runner, on
  `workflow_dispatch`. `build-iso` ends with `verify-iso-payload` itself (ID + recipe-name
  check when sealed, `--names-only` when unsealed, #1261).

**Still human-remembered:** every root-requiring boot gate — `boot-test` (and its
`--secure`/`--expect-fail` arms), `iso-install-test`, `selfenroll-test`,
`upgrade-test`, `luks-install-test`, `tpm-boot-test`. Those remain the real edge of
this gap.

**Resolved (#448, option A): `publish.yml` now builds and publishes the sealed image**
after the unsigned one is pushed, signed and verified — deliberately last, because the
sealed path is newer and a failure in it must not cost the primary artifact. Every run that
publishes refreshes `:sealed` too; the per-run `publish_sealed=false` opt-out was removed
in #2084. A run with nothing new to publish, or a `repro_test` run, publishes neither tag.

Key custody took the variant, not the letter, of option A. The six UEFI keys are **not**
GitHub secrets: they stay in the Proton Pass vault `fnox.toml` already points at, and CI
holds one credential — a Proton Pass PAT — to reach them. That leaves raw private key
material out of the repository's secret store, makes rotation a vault operation rather
than six secret edits, and means a leaked CI secret exposes a revocable token instead of
the keys. Keys touch the runner's disk only inside that job and are shredded on the way
out, `always()`.

The gap this closed was live, not theoretical: before it, no automation ever produced a
sealed image, so `ghcr.io/starlit-os/krytis:sealed` existed only because someone ran
`mise run push --sealed` by hand — and a sealed ISO bakes that tag as `targetImgref`, so
installed systems tracked a manually refreshed tag.

That is not hypothetical drift. The published tag as of 2026-08-02, pulled and
inspected:

```
$ podman inspect ghcr.io/starlit-os/krytis:sealed --format '{{.Created}}'
2026-07-28 20:29:15 +0000 UTC
$ podman run --rm --entrypoint="" ghcr.io/starlit-os/krytis:sealed \
      sh -c 'ls /boot/EFI/Linux/; ls /usr/lib/bootc/install/'
krytis.efi          <- signed UKI present
                    <- /usr/lib/bootc/install/ is EMPTY: no secureboot-keys at all
```

So the sealed image users can actually pull is five days old and predates #309
entirely: it boots signed but enrols nothing, leaving a machine to have keys placed
by hand. Anyone installing from a sealed ISO built against that tag inherits it as
their upgrade target. Automating sealed publishing is therefore not a tidiness
question — the manual tag is already behind the feature work by two issues.

What could move to CI, and what since has, in order of value per minute:

| Candidate | Feasible on a GitHub runner? |
|---|---|
| T0 static gates + `parse-efi-auth.py` | **done** — `checks.yml` (#445). `parse-efi-auth.py` itself is still only run by hand |
| `mise run lint` | **no** — it builds the Containerfile `FROM localhost/krytis-input`, which only exists after `mise run build`. That is publish.yml's 420-minute BST job, not a PR gate |
| `mise run seal-uki` + `assert_esl` | **done, in `publish.yml`** — the Proton Pass PAT (not raw key secrets) cleared the Security Gate; see #448 above |
| `mise run enroll-test` | **done** — `verify-sealed.yml` (#457), against the published `:sealed` tag |
| `boot-test --secure` | needs KVM (available) **and** root for `generate-disk` — still manual |
| T3 ISO E2E | needs KVM (available) + ~60 GB scratch + ~40 min — `build-iso.yml` builds the ISO but does not install-test it |

**KVM is usable on both runner types — measured, not assumed** (PR #445's probe step, since deleted from the workflow). On `ubuntu-24.04` and `blacksmith-8vcpu-ubuntu-2404` alike:
`/dev/kvm` exists as `crw-rw---- root:kvm`, the runner user is **not** in the `kvm`
group, and `qemu-system-x86_64 -enable-kvm` works **under sudo**. A
`sudo chmod 0666 /dev/kvm` (or an ACL) in a setup step is enough, after which the
mise tasks run unprivileged exactly as they do locally. Note the distinction that
made this worth probing: "Permission denied" means the device is there and reachable
with a permission fix, where "No such file" would have meant no KVM at all.

`enroll-test` was the standout candidate and it is now the gate that runs: 8 seconds,
no root, guarding the failure mode that actually shipped. What unblocked it was
publishing a current sealed image (#448/#450) — before that,
`podman pull ghcr.io/starlit-os/krytis:sealed` fetched a 2026-07-28 build carrying the
UKI but an *empty* `/usr/lib/bootc/install/`, predating #309, so pointing CI at it
would have reported a real problem for the wrong reason. `verify-sealed.yml` triggers
on `workflow_run` after `publish.yml`, which is what keeps the tested artifact and the
published one the same object.

### G-2 · ~~`bootc upgrade` on the published sealed stream~~ — closed (#448, #456)

`mise run upgrade-test` (T2, no root) boots an installed sealed disk under
enforcement with the enrolled varstore, lets the guest run `bootc upgrade` against
its own `targetImgref`, reboots into the result and asserts enforcing + healthy. It
self-sequences across the reboot: SMBIOS credentials are re-supplied each boot, so
the same probe upgrades on the first pass and reports on the second.

**First real run failed, correctly.** `bootc upgrade` against the then-published
sealed stream:

```
error: Upgrading composefs: … Writing krytis.efi to ESP:
  The UKI has the wrong composefs= parameter
  (is 'sha512:69b1f9e6…', should be 'sha512:6b7180ec…')
```

The published image's baked digest did not match its own rootfs, so bootc refused
to deploy it — every machine installed from a sealed ISO was on a stream it could
not upgrade from. Locally built sealed images were fine (`iso-install-test
--secure` installs one and install runs the same verification), so this was
specific to the published artifact, which predated #443's two-phase seal fix.
#448 (closed 2026-08-05) covered this along with that tag's other two problems (stale, key-less).

**Pass path since confirmed** (#456), against a sealed image `publish.yml` (#450)
had published minutes earlier (`ghcr.io/starlit-os/krytis:sealed`, created
`2026-08-02T18:26`):

```
===KRYTIS-UPGRADE phase=post===
state: running
sb: Secure Boot: enabled (user)
failed-units:
==> PASS: bootc upgrade completed and the upgraded system booted healthy
    under Secure Boot enforcement.
```

That is the gate that could not pass before — the published stream was stale,
key-less and undeployable; it now upgrades and boots enforcing. One honest caveat
carried forward from #456: the gate's `digest:`/`was:` lines read `none` (`bootc
status --json` doesn't surface `imageDigest` for this install type), so the verdict
never depended on them — a no-op upgrade is separately detected from bootc's own
"no update available" message and exits `SKIP (2)`, not `PASS`. Worth strengthening
later into an explicit before/after digest assertion; not silently relied on today.

A second sealed build differing only in `include/image-version.yml` would let the
test run entirely locally, but that version stamp comes from the BST build, so
producing one costs a `mise run build` rather than a re-seal.

### G-3 · ~~Self-enrollment is a manual recipe, not a task~~ — closed

Now `mise run selfenroll-test` (§3 T3): 66 s, no root, four distinguishable failure
modes. The remaining piece of this scenario is the **manual enrollment prompt**,
which no VM can exercise — systemd-boot treats a VM as "safe" and enrols without
asking. That is T4, and #444 tracks the first-boot policy question behind it.

### G-4 · ~~There is no key rotation *mechanism* to test~~ — decided: keys never rotate, #447

Investigated rather than assumed. `loader/keys/auto` is a one-shot bootstrap:
systemd-boot only offers enrollment while the firmware is in Setup Mode. Measured by
booting the same ESP twice against the same varstore:

```
boot 1: pristine varstore (setup mode)      enrolled-this-boot=1
boot 2: same varstore, keys now enrolled    enrolled-this-boot=0   (no enrollment line at all)
```

So shipping new `.auth` files in a future image does nothing for existing installs —
they keep trusting the old `db` forever, and a leaked `db.key` has no remedy short of
a per-machine trip through firmware setup. Rotation would need the OS to write
authenticated variable updates signed by the *current* KEK/PK. bootc does not do it,
and krytis's only such write is for `dbx`. `mise run dbx-append` (#1060) signs an
`APPEND_WRITE` of the entries a machine's live `dbx` lacks with the KEK, and applies it
by hand (`docs/secure-boot-enrollment.md` § Updating `dbx` on an already-enrolled
machine). An append can only add revocations, so it changes what is refused, never what
is trusted. Replacing `db`/`KEK`/`PK` is still unbuilt.

Measured on the #535 ThinkPad (UEFI N3QET52W 1.52), 2026-10-14. The writes ran with
Secure Boot off in setup but keys enrolled; enforcement was switched on afterwards:

```
throwaway-key append      write() EACCES, dbx byte-identical           (KEK check holds in User Mode)
KEK-signed append         443 → 445 sha256 + 2 x509, 21296 → 23336 bytes
same .auth, --force       accepted, dbx byte-identical                 (firmware dedupes)
Secure Boot on, reboot    boots; bootctl "enabled (user)", SecureBoot=1, dbx unchanged (23336 bytes)
```

A test needs a mechanism, so #447 asked the prior question: does krytis support
rotation at all? **Decided 2026-11-02: no.** PK/KEK/db are permanent, and a key
compromise means reinstalling each machine. The accepted limitation and the recovery
procedure are in `docs/secure-boot-enrollment.md` § The keys never rotate (#447). With
no mechanism there is nothing to test, so G-4 is closed. If the decision is ever
reversed, whoever builds rotation inherits the `sbvarsign` `tm_mon` trap
(`docs/skills/secure-boot.md` § *Every shipped `.auth` enrolled an empty allow-list*),
which is cosmetic today and becomes silent update rejection under rollback protection.

### G-5 · ~~`dbx` is empty while the Microsoft CAs are trusted~~ — closed, #446

krytis now enrols Microsoft's revocation list. Post-enrollment varstore on a machine
that came from Setup Mode, before and after:

```
before:  PK 1254   KEK 1263   db 4353   dbx — absent
after:   PK 1254   KEK 1263   db 4353   dbx 21292 (443 revoked sha256 hashes)
```

The gap mattered because #443 made the Microsoft CAs *real* in `db` — before that
every list was empty, so trusting them was theoretical. Once real, an absent `dbx`
meant every Microsoft-signed binary ever revoked still verified, worst for exactly
the users who follow #309's instructions (clearing firmware keys to reach Setup Mode
usually clears `dbx` too).

Two things were worth learning here:

- **Microsoft's `DBXUpdate.bin` cannot be shipped as-is.** It is already an
  `EFI_VARIABLE_AUTHENTICATION_2` signed by *Microsoft's KEK*, and krytis enrols only
  its own KEK plus Microsoft's *db* CAs. Firmware accepts a `dbx` update only when a
  KEK it trusts signed it, so Microsoft's signature is useless to us. `mise run
  fetch-microsoft-dbx` keeps the payload and the Containerfile re-signs it with
  krytis's KEK.
- **systemd-boot does enrol `dbx` from `loader/keys/auto`** — verified, not assumed.
  That was the open question, and `mise run enroll-test` now asserts it: it fails when
  the image ships a `dbx.auth` that does not end up in the firmware.

Staleness is the remaining hazard, and it is the same shape as every other pinned
dependency: Microsoft adds revocations on their own schedule, and an old `dbx`
silently keeps trusting what it should not. `track-bst-sources.yml` grew a
`track-microsoft-dbx` job that refreshes it and opens a PR describing the delta
("443 → N revocations").

What is still untested is whether a revoked binary is actually *refused*. That is a
T4/hardware item alongside "a Microsoft-signed EFI binary still runs". Sourcing the
binary is no longer the obstacle: `mise run dbx-check` confirms a candidate against
`dbx.esl` (or a machine's live efivar), and CentOS 7.2's vault shim is a verified one.
See `docs/secure-boot-enrollment.md` § *6. A revoked binary is refused*.

### G-6 · One firmware, one architecture

Everything is OVMF on x86_64. No aarch64 (krytis is x86_64-only today) and no real
firmware variety, which is where enrollment quirks live.

### G-7 · ~~No gate had a TPM, and the image reboot-looped because of it~~ — found on hardware, #466

Every QEMU gate ran without a TPM, which is not merely thin coverage — it silently
disabled the check. `systemd-pcrphase-initrd.service` is guarded by
`ConditionSecurity=measured-uki`, satisfiable only when systemd-stub measured the UKI,
which needs a TPM. No TPM → condition false → unit **skipped** → green.

On a machine with a TPM the condition passes, `systemd-pcrextend` dies because
`libtss2-tcti-device.so.0` is `dlopen`ed and dracut therefore never put it in the
initrd, and the unit's `FailureAction=reboot-force` turns that into a reboot loop.
T1, T2, T3 and CI all passed on an image that could not boot.

The lesson generalises past TPMs: **a `Condition*=` that our test bed never satisfies
converts a test into a no-op that still reports success.** Worth auditing the other
units we rely on for conditions the VMs cannot meet.

`mise run tpm-boot-test` closes it — swtpm in a container, the UKI booted from a
synthetic ESP, and a `--no-tpm` control whose passing *demonstrates* the blind spot
rather than describing it.

### G-8 · ~~No gate installed to an encrypted root, and a second dlopen'ed library was missing~~ — found on hardware, #473

Same shape as G-7, one layer up. Every install gate — `boot-test`,
`iso-install-test`, `selfenroll-test`, `upgrade-test` — used an **unencrypted** disk,
so nothing exercised the passphrase prompt, `rd.luks.options=` being honoured, or
plymouth's interaction with `systemd-ask-password`. `libfido2.so.1` was absent from
the initrd for the same `dlopen` reason as G-7's TCTI, and survived undetected
because no gate ever reached an unlock at all.

`mise run luks-install-test` closes the install half: encrypted install via the ISO
chain, then `boot-test --luks-passphrase` detects the prompt on the serial console and
answers it by writing to a socket chardev. It asserts the prompt **appeared** — the
hardware symptom was a splash that never yielded one, so "the disk unlocked" would be
the wrong assertion. `mise run luks-boot-test` (#474) covers the boot half
synthetically, with no installer. Both mechanisms and the traps in them are in
`docs/skills/bootc-vm.md` § A sealed image's console goes to tty0.

The gate carried a `--strict-installer` arm while fisherman typed the encrypted root
with the generic GUID: by default it repaired the disk and booted on, and the flag was
how to check whether the upstream fix had landed. It landed on 2026-09-19
([tuna-os/fisherman#219](https://github.com/tuna-os/fisherman/pull/219), v0.4.0), so
the repair and the flag are gone — the discoverable GUID is now a hard assertion, and
a generic one means the ISO carries a stale installer bundle. Verified end to end on
2026-09-19 against an ISO built from `tuna-os/bootc-installer`: `sfdisk` reports
`Created a new partition 2 of type 'Linux root (x86-64)'` during the install, and the
encrypted disk boots, prompts, and unlocks.

#### FIDO2 unlock stays a T4-only item — deliberately

The remaining acceptance item from #473 was "a FIDO2 unlock path exercised somewhere".
It is **not** gated in QEMU, and that is a decision rather than an omission: a FIDO2
unlock needs a real USB HID security key, and QEMU can only reach one by passing
through physical hardware (`-device usb-host`), which no CI runner has and which would
make the gate depend on a key being plugged into a particular machine. A software
emulator would test our plumbing against a fake, and the two bugs in this area were
both *missing libraries*, which the build-time assertion now catches directly and far
more cheaply.

So FIDO2 unlock remains T4 step 7 on real hardware — which is now *possible* for the
first time, because `libfido2.so.1` is in the initrd. Before this it could not have
passed on any machine.

#### Auditing the dlopen set — and why the ELF notes are not enough

G-7's lesson said the class was worth auditing. Doing it properly: systemd records
each `dlopen` in a `.note.dlopen` ELF note, so the initrd can be audited mechanically
rather than one library at a time.

```bash
objdump -s -j .note.dlopen <binary>    # JSON: soname, priority, feature
```

Result against the initrd, after this fix — 440 ELFs, 19 declared sonames, and the
only absences are `priority: suggested` features that have no business in an initrd
(`libarchive`, `libbpf`, `libdw`, `libelf`).

Two traps in reading it:

- **A note lists ALTERNATIVE sonames.** `{"feature":"crypt", "soname":
  ["libcrypt.so.2","libcrypt.so.1","libcrypt.so.1.1"]}` is satisfied by *any* one of
  them. Auditing per-soname reports two false gaps here; audit per note.
- **The notes would NOT have caught G-7.** `libtss2-tcti-device.so.0` is `dlopen`ed by
  `libtss2-tctildr`, not by systemd, so no systemd note declares it. A note-driven
  audit is necessary and insufficient — which is why `elements/core/initramfs.bst`
  keeps an explicit named list with an assertion per entry, rather than deriving the
  list from the notes.

### G-9 · No install gate used the installer's TPM default — #1276

Every encrypted install gate wrote `encryption.type = luks-passphrase`, while the GUI
writes `tpm2-luks-passphrase` on any machine with a TPM 2.0 (tuna-os/bootc-installer
`bootc_installer/defaults/encryption.py`), and no install gate attached a TPM. So
whatever fisherman does on TPM hardware, which is most of the hardware krytis targets,
was never run.

`mise run tpm-install-test` installs with that recipe and boots the result twice
against one persistent swtpm state (`tpm-boot-test`'s container approach, one swtpm
process per boot). The first full run, 2026-10-15, against a sealed ISO built from
`main` with tuna-os/bootc-installer v2026.10.09-9f2b0199 (fisherman `b0348d9`):

- fisherman logs "TPM2 auto-unlock will be enrolled on first boot" and exits 0;
- on the installed system, `fisherman-tpm2-enroll.service` is `not-found`, the root
  keeps one passphrase keyslot and no `systemd-tpm2` token, and both boots prompt;
- the unit, its `multi-user.target.wants` link and `/etc/fisherman/tpm2-enroll.key`
  all exist under `/sysroot`, the physical root, where a composefs deployment never
  mounts them as `/usr` or `/etc`. The key file is the LUKS passphrase (its sha256
  matches), mode 600, and with the unit never running nothing shreds it.

Outcome `not-staged`. The install part only reports by default; `--expect` turns it
into a gate once #368 decides which outcome is correct. #1276's own decision (TPM2
enrollment off until #368) is gated separately and always: step `[0b]` boots the
live ISO with swtpm and fails unless the kernel sees the TPM and `fisherman probe`
(the installer's TPM check) reports it unusable. The live-only udev rule that does
that is in `docs/skills/krytis-live-config.md`. `--probe-only` runs just that step,
in about 2 minutes.

Facts it records that a fix will need: the image's running system has
`libcryptsetup-token-systemd-tpm2.so`, the initrd only the FIDO2 one, yet
`systemd-cryptsetup@root` in the initrd tries TPM2 natively ("No valid TPM2 token data
found") before prompting, so the missing plugin is not what would stop a TPM unlock.

---

## 7. Cross-references

- `docs/skills/secure-boot.md` — the failure modes and their evidence, including the
  `.auth` root cause, the digest rules and the negative-test discipline
- `docs/skills/bootc-vm.md` § Two install paths, two tests — `boot-test` vs
  `iso-install-test`
- `docs/skills/pam.md` § Key-only SSH — why a debug ISO is required
- `docs/design/secure-boot-uki.md` — the original design and its rejected alternatives
- `docs/plans/done/2026-08-01-add-sealed-payload-to-iso.md` — the ISO work and its
  verification record
