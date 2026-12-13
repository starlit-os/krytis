# Secure Boot + Unified Kernel Image (UKI)

Tracking epic: #16 — **closed 2026-08-02.** Everything in "What needs to happen"
below shipped; where the shipped shape differs from the design it is corrected in
place. For how to *operate* and *test* any of it, read `docs/skills/secure-boot.md`
and `docs/design/secure-boot-testing.md`.

## Threat model

**Scope:** verify the EFI boot chain (systemd-boot → UKI/kernel) using self-owned signing keys enrolled in firmware alongside Microsoft CA keys.

**Out of scope:** kernel module loading integrity. Verified against the CachyOS kernel config (`linux-cachyos/config`):

| Config | Value | Effect |
|--------|-------|--------|
| `CONFIG_MODULE_SIG_FORCE` | not set | Module signatures are not required to load modules |
| `CONFIG_LOCK_DOWN_IN_EFI_SECURE_BOOT` | absent | No auto-lockdown under secure boot |
| `CONFIG_LOCK_DOWN_KERNEL_FORCE_NONE` | `y` | Default lockdown level = none |
| `CONFIG_INTEGRITY_CA_MACHINE_KEYRING` | not set | MOK-enrolled CA certs do not enter the machine keyring |
| `CONFIG_SYSTEM_TRUSTED_KEYS` | `""` | No additional trusted keys compiled in |

`CONFIG_LOCK_DOWN_IN_EFI_SECURE_BOOT` is the option that makes a kernel auto-enter `lockdown=integrity` when it detects secure boot — it is **not present** in the CachyOS config. Combined with `LOCK_DOWN_KERNEL_FORCE_NONE=y`, the "module loading unrestricted under secure boot" claim is confirmed.

CachyOS's secure boot posture (confirmed by their docs at <https://wiki.cachyos.org/configuration/secure_boot_setup/>) is EFI-binary-verification only. Module loading is unrestricted. This is an acceptable posture — secure boot verifies the boot chain; module loading integrity is out of scope (would require a kernel rebuild with `MODULE_SIG_FORCE` + `INTEGRITY_CA_MACHINE_KEYRING`).

The CachyOS PKGBUILD's `_sign_modules()` signs modules with `certs/signing_key.x509` — an ephemeral key generated fresh during each `make` and compiled into the kernel's builtin trusted keyring. It is not shipped in the package, not published anywhere, and changes with every kernel build. There is no CachyOS-published cert to enroll. The dropped #34 was based on the false premise that one exists. See #34 for the full analysis and <https://github.com/CachyOS/linux-cachyos/issues/743> for the `INTEGRITY_CA_MACHINE_KEYRING` context.

## Key model

Three key hierarchies (PK, KEK, db), matching the [sbctl](https://man.archlinux.org/man/sbctl.8.en) model. The developer's existing keys are sbctl-generated (RSA 4096), shared with CachyOS and the Fedora sealed desktop images.

| Key | Role |
|-----|------|
| PK | Firmware Platform Key (root of trust) |
| KEK | Firmware Key Exchange Key (updates db) |
| db | Signs both the UKI (#32) and `systemd-boot` (#33); enrolled in firmware |

One key (db) signs all EFI binaries — same as `sbctl sign`. No separate VENDOR, SYSEXT, or linux-module-cert keys: VENDOR merged into db (sbctl model), SYSEXT not in current scope, linux-module-cert dropped with #34 (CachyOS module signing handled by kernel builtin keyring).

Keys live in `files/boot-keys/` (gitignored) when on disk:

```
files/boot-keys/
├── PK.key
├── PK.crt
├── KEK.key
├── KEK.crt
├── db.key
├── db.crt
└── extra-db/       # empty dir (for Microsoft certs included in db.auth)
```

### Key retrieval: Proton Pass via fnox (#311)

Keys are stored as custom hidden fields in a Proton Pass vault item (e.g. an item "Secure Boot Keys" with fields `PK.key`, `PK.crt`, `KEK.key`, etc.). A committed `fnox.toml` maps secret names to `pass://` references — it contains only references, no actual secrets.

`fnox` wraps the Proton Pass CLI (`pass-cli`) and resolves the references at retrieval time. The developer logs in once with `pass-cli login` (browser-based); after that `mise run pull-keys` retrieves all 6 key/cert files (3 key pairs) and validates them with openssl.

This is the preferred path for an existing key set. The `generate-keys` task (#31) remains as a fallback for generating fresh keys on a clean checkout without Proton Pass configured.

### Key lifecycle

```
pass-cli login (one time, browser-based)
  └─ mise run pull-keys (#311) → fnox get → files/boot-keys/ (6 files, validated)
       └─ mise run seal-uki (#32) → podman build --secret … (keys never enter the image layer)
            └─ keys exist only during the RUN step (podman --secret mounts)
```

Private keys are passed via podman `--secret` mounts and exist only during the `RUN` step — they never enter the image layer. This replaces the earlier `shred -u` approach (unreliable on COW filesystems). Certs (`.crt`) are public.

Enrollment bundles Microsoft's well-known CA certs (2011 + 2023) in the db.auth signature list (for third-party EFI binary support). OEM-specific keys from `dbDefault` are not generically preserved — see #309 for the limitation.

## Architecture decisions (resolved)

All design gates are resolved. The decisions below were verified against bootc v1.16.3 source (`crates/lib/src/ukify.rs`, `docs/src/man/bootc-container-ukify.8.md`), the bootc `contrib/packaging/seal-uki` script, the bootc `bootc install` man page, the fnox Proton Pass provider docs (<https://fnox.jdx.dev/providers/proton-pass.html>), and the systemd-boot man page.

### 0. Key retrieval: Proton Pass via fnox (#311)

**Decision:** Retrieve signing keys from Proton Pass via `fnox get` in a `mise run pull-keys` task. Not stored persistently on disk by default.

Keys are stored as custom hidden fields in a Proton Pass vault item. A committed `fnox.toml` maps secret names to `pass://vault/item/field` references (no secrets in the repo). `fnox` wraps `pass-cli` to resolve them.

`pull-keys` writes all 6 key/cert files (3 key pairs: PK, KEK, db) to `files/boot-keys/` and validates each with `openssl rsa -check` / `openssl x509 -noout`. Private keys are `chmod 600`; certs are `chmod 644`.

The `generate-keys` task (#31) remains as a fallback for fresh key generation when Proton Pass is not configured.

**Rejected alternatives:**

| Alternative | Why rejected |
|-------------|--------------|
| Store keys as GitHub Actions secrets | Works for CI but clutters secret management. One Proton Pass token replaces all key files. |
| Keys persist on disk only | Keys sit on disk between signing sessions. Proton Pass retrieval allows pulling on demand. |

### 1. UKI build + bootloader signing: expanded Containerfile (#32, #33)

**Decision:** Build and sign the UKI inside the krytis image via an expanded `Containerfile`, not as a host mise task and not as a BST element.

The existing `Containerfile` already does `FROM localhost/krytis-input:latest` → `RUN bootc container lint` → produces `localhost/krytis:latest`. This is the correct pattern — `FROM` preserves all bootc metadata (`containers.bootc=1`, `CMD ["/sbin/init"]`, `STOPSIGNAL SIGRTMIN+3`), and the UKI is added as a clean layer. No manual OCI extraction/repackaging.

Expanding it with a conditional signing step (gated by a `SEAL_SECURE_BOOT` build arg) keeps everything in one file and runs `bootc container ukify` / `sbsign` from inside the image, where bootc v1.16.3, `ukify`, and `sbsign` all live.

```dockerfile
FROM localhost/krytis-input:latest

# Existing: bootc container lint
RUN bootc container lint

# Conditional secure boot sealing — gated by build arg.
# mise build (unsigned) skips this; mise run seal-uki enables it.
ARG SEAL_SECURE_BOOT=false

RUN --mount=type=secret,id=db_key --mount=type=secret,id=db_crt \
    --mount=type=secret,id=kek_key --mount=type=secret,id=kek_crt \
    --mount=type=secret,id=pk_key --mount=type=secret,id=pk_crt \
    if [ "$SEAL_SECURE_BOOT" = "true" ]; then \
        mkdir -p /boot/EFI/Linux && \
        bootc container ukify -- \
            --secureboot-private-key /run/secrets/db_key \
            --secureboot-certificate /run/secrets/db_crt \
            --signtool sbsign \
            --output /boot/EFI/Linux/krytis.efi && \
        sbsign --key /run/secrets/db_key --cert /run/secrets/db_crt \
            --output /boot/EFI/systemd/systemd-bootx64.efi \
            /boot/EFI/systemd/systemd-bootx64.efi \
    ; fi
```

**Keys via `--secret` mounts:** keys exist only during the `RUN` step and never enter the image layer. The `mise run seal-uki` task passes `--secret` flags from `files/boot-keys/` (pulled by `mise run pull-keys`).

**`bootc container ukify`** (bootc v1.16.3) natively handles:
1. Finds the kernel in the rootfs
2. Computes the composefs digest via `compute_composefs_digest()` — `/boot` is **outside the composefs-verified tree** (the UKI is signed and verified by secure boot, not composefs)
3. Reads `kargs.d/*.toml` and resolves them into a cmdline string (`get_kargs_in_root()`)
4. Appends `composefs=<digest>` to the cmdline automatically
5. Invokes `ukify build` with `--linux`, `--initrd`, `--uname`, `--cmdline`, `--os-release` — all computed

**Why not a host mise task (Blocker 1):** `bootc container ukify` v1.16.3 lives in the krytis image, not on the host. A host mise task would depend on whatever bootc the developer has installed. Running inside the image guarantees the correct version.

**Why not manual OCI extraction (Blocker 2):** `podman export`/`import` flattens layers and drops image config — losing `containers.bootc=1`. `FROM` in a Containerfile preserves all metadata.

**Rejected alternatives:**

| Alternative | Why rejected |
|-------------|--------------|
| BST element (`core/uki.bst`) | Circular dep: UKI in the filesystem → digest depends on UKI. Manual cmdline resolution (no bootc in BST sandbox). High complexity for no benefit. |
| Host mise task (`bootc container ukify` on host) | Wrong bootc version (host may not have v1.16.3). Keys on host filesystem. |
| Manual OCI extraction/repackaging | Flattens layers, drops `containers.bootc=1` / `CMD` / `STOPSIGNAL`. Bootc image becomes non-bootable. |
| Install-time only (`bootc install` generates UKI) | Not reproducible across machines. UKI not in the image. |

**Flow:**

```
mise build           → load-image (BST) + lint (Containerfile, SEAL_SECURE_BOOT=false) → localhost/krytis:latest
mise run seal-uki    → podman build --build-arg SEAL_SECURE_BOOT=true --secret … → localhost/krytis:sealed
mise run generate-disk → bootc install to-disk (from sealed image)
```

**Runtime deps added to the image:** `freedesktop-sdk.bst:components/systemd-ukify.bst` (provides `ukify` + EFI stub) and `freedesktop-sdk.bst:components/sbsigntools-maybe.bst` (provides `sbsign`), both in `stacks/bootc.bst`. efitools turned out **not** to be available from the junction — freedesktop-sdk removed every EFI element in `b39e7194` ("Remove EFI elements"), so krytis vendors it as `elements/core/efitools.bst` (patched for c99 and gcc15) for `sign-efi-sig-list` (#309). The EFI stub (`/usr/lib/systemd/boot/efi/linuxx64.efi.stub`) is present — `systemd-ukify.bst` is a filter over `systemd-base.bst`, which builds with `-Defi=true -Dbootloader=true` on x86_64.

### kargs immutability

With a UKI, the kernel cmdline is **frozen inside the signed PE**. `bootc kargs` and editing `kargs.d` post-install have **no effect** on a UKI boot. Currently krytis ships `kargs.d/10-root-rw.toml` (`rw`), `20-plymouth.toml` (`quiet splash`), `30-fido2-luks.toml` (`rd.luks.options=fido2-device=auto`) and `40-btrfs-compress.toml` (`rootflags=compress=zstd:1`, #1719) — these are baked into the UKI at seal time by `bootc container ukify`'s `get_kargs_in_root()`. Confirm this picks up krytis's `kargs.d` correctly.

If users need runtime karg changes, signed UKI addons (`.addon.efi` in `loader/addons/` or `<uki>.efi.extra.d/`) are the mechanism (travier documents this). Out of scope for this epic but noted for future.

### 2. Bootloader signing and the boot chain: shim on every install (#33, #1822)

**Decision:** Sign `systemd-boot` during the seal step (`systemd-sbsign` with
`SOURCE_DATE_EPOCH` pinned since #1329; see `docs/skills/secure-boot.md` § Sign with
`systemd-sbsign` and a pinned `SOURCE_DATE_EPOCH`, not `sbsign` (#1329)), and boot it
through Fedora's Microsoft-signed shim on every sealed install:
shim → Krytis-signed systemd-boot (installed as `grubx64.efi`) → sealed UKI. This replaced
the original "no shim" decision on 2026-11-30 (owner direction on #1364, scope in #1822).

- **Why shim now.** Stock firmware trusts Microsoft's keys, so Secure Boot works without
  firmware Setup Mode or replacing PK/KEK/db: the user confirms the Krytis key once in
  MokManager. Dakota ships this end to end, and the #1364 VM run showed the chain works for
  Krytis.
- **One layout on every install**, fully enrolled machines included: shim verifies the loader
  against firmware `db` as well as MokList, and the Microsoft UEFI CA that signs shim is in
  our `db.auth` (#464), so both trust modes boot the same chain and the same `:sealed` image.
- **Who maintains the ESP.** `bootc install --bootloader systemd` still writes systemd-boot to
  `\EFI\systemd\` and `\EFI\BOOT\BOOTX64.EFI`; bootc never rewrites ESP loaders later.
  `krytis-secure-boot-update.service` (`config/secure-boot-chain.bst`) installs the chain in
  A/B slots under `\EFI\krytis\` plus `\EFI\BOOT\`, keeps the `StarlitOS Krytis` boot
  entries, and migrates installs made before #1822. The live installer does the same at
  install time (#1822 part 3), because factory firmware refuses a Krytis-signed systemd-boot
  before any service could run. This is the "fights bootc's install-time model" cost the
  original decision rejected; Dakota shows it is manageable.
- **Costs accepted** (#1822 "Consequences"): Fedora's vendor certificate is trusted wherever
  shim runs; the firmware must trust the Microsoft UEFI CA that signed this shim (some
  Secured-core PCs disable the third-party CA); MOK enrollment changes PCR 7, so any future
  TPM unlock needs a reseal; and revocation has two paths. Shim applies SBAT and `MokListX`
  to what it loads, while firmware applies `dbx` to shim itself. On MOK machines `dbx`
  updates come through fwupd/LVFS (Microsoft KEK); on fully enrolled machines through
  `dbx-append` (#1060, Krytis KEK). `krytis-secure-boot status` reports which applies.

**Rejected alternative (2026-11-30):** merging keys in Setup Mode (#1364 option A). It keeps
Krytis's PK but still needs Setup Mode and per-machine key sets; it's revisited only if a
machine hits an OEM `db` or option-ROM loss that the MOK path can't serve.

### 3. Key enrollment: systemd-boot native (#309)

See `docs/secure-boot-enrollment.md` for the real-hardware step-by-step.

**Decision:** The default since #1822 is the MOK path (decision 2): `krytis-secure-boot enroll`
queues the Krytis db certificate with `mokutil`, and the user confirms it once in MokManager.
Full enrollment through systemd-boot's native `loader/keys/` stays as the advanced,
"own your machine" path, unchanged, and is what the rest of this section describes.
It's automated by bootc's `/usr/lib/bootc/install/secureboot-keys` mechanism.

bootc documents this flow (`bootc install` man page, "Secure Boot Keys" section): place signed EFI signature lists (`.auth` files) at `/usr/lib/bootc/install/secureboot-keys/auto/` in the image. At `bootc install --bootloader systemd` time, bootc copies them to `ESP/loader/keys/auto/`. systemd-boot enrolls them at first boot.

**`.auth` file generation** was designed around efitools (`cert-to-efi-sig-list` + `sign-efi-sig-list`) — NOT `efi-keytool` from `efivar`, an incorrect tool identification in an earlier draft. Half of that survived contact with reality: #438 found that `cert-to-efi-sig-list` takes PEM, and given DER writes a well-formed but **empty** signature list and exits 0, so every `.auth` krytis shipped before #438 enrolled an allow-list containing no certificates. The shipped split is therefore deliberate and asymmetric: signature **lists** come from sbsigntools' `sbsiglist`, signature **wrapping** from efitools' `sign-efi-sig-list` (sbsigntools' `sbvarsign` writes the `EFI_TIME` month from a 0-based `tm_mon`). efitools is also not in the junction — freedesktop-sdk removed its EFI elements, so krytis vendors `elements/core/efitools.bst`. Full reasoning in `Containerfile`'s `sealed` stage header and `docs/skills/secure-boot.md`.

**Enrollment replaces, not merges.** systemd-boot's `loader/keys/auto` enrollment **replaces** PK/KEK/db with exactly what's in the `.auth` files — it is not `sbctl enroll-keys --microsoft --firmware-builtin`, which merges the firmware's existing `dbDefault`/`KEKDefault`. Microsoft's CA certs (2011 + 2023) **can** be retained by explicitly bundling them into the `db.auth` signature list. OEM-specific keys from `dbDefault` **cannot** be generically preserved (they're per-machine). Bundling Microsoft's well-known CAs is sufficient for most users (Option ROMs, third-party bootloaders).

**`secure-boot-enroll` in `loader.conf`:** systemd-boot does **not** auto-enroll on real hardware by default. The default `secure-boot-enroll=if-safe` only auto-enrolls in recognized VMs. On real hardware, the user must manually select the key set in the boot menu, or enrollment is a silent no-op. Set `secure-boot-enroll manual` in `loader.conf` and document the firmware-setup-mode + boot-menu flow.

**`mokutil` ships since #1822**, from the junction (`gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/mokutil.bst`), for the MOK path. `sbctl` is still not needed: build-time signing uses `systemd-sbsign`/`ukify`, and full enrollment is handled by systemd-boot natively.

**`secure-boot-enroll manual` cannot be baked into `/usr`.** `loader.conf` lives on the ESP, which `bootc install` writes. `elements/config/secureboot-loader-conf.bst` ships a first-boot oneshot (`secure-boot-enroll.service`) that appends the line to `/boot/loader/loader.conf` instead — which is why the enrollment policy a guest reads back can post-date the firmware's own decision (trap T-4 in `docs/design/secure-boot-testing.md`). Since bootc v1.17.4 an image *can* ship an install-time `loader.conf` at `/usr/lib/bootc/install/systemd-boot/loader.conf`; whether krytis should is open (`docs/skills/secure-boot.md` § `secure-boot-enroll manual` works — but not on the first boot after install).

**QEMU testing:** Use `virt-fw-vars --secure-boot --set-pk … --add-kek … --add-db …` to bake keys directly into an OVMF vars file (reference: travier `generate-ovmf-vars` recipe). This is the test path; `loader/keys/` is the real-hardware path.

**Rejected alternatives:**

| Alternative | Why rejected |
|-------------|--------------|
| `mokutil --import` | Rejected for #309; adopted as the default path in #1822 (decision 2). It's in the junction after all (gnome-build-meta's freedesktop-sdk-extra), and the MokManager prompt is a one-time confirmation. |
| `sbctl enroll-keys` | Not in fdsdk junction (would need new element). Manual command from running system. Not bootc-integrated. |

#### Additive enrollment investigation (#1364)

**Superseded (2026-11-30):** the owner chose shim + MOK on every install with full
enrollment kept as the advanced path (decision 2, #1822). The recommendation below is the
investigation's record, kept as written.

**Recommendation for the Design and Security Gates (2026-11-26):** pursue merging in Setup
Mode (A), subject to the OEM firmware check in #536. Krytis retains its PK,
sealed UKI, and existing key rotation and dbx append paths. Preserving OEM and
Microsoft KEKs delegates authority to those holders to update db and dbx,
including Microsoft-signed dbx servicing. The enrolled db also inherits the
machine's existing trust, and dbx retains its existing revocations. Capture the
live KEK, db and dbx before entering Setup Mode. Firmware defaults may survive
a reset, but they can omit updates applied after manufacture.

**A, VM result.** On QEMU 10.2.4 with Secure Boot-capable OVMF, the sealed
image's systemd-boot enrolled a manually selected `loader/keys/merged/` set.
The fixture appended a distinct synthetic OEM certificate to each shipped
KEK, db and dbx list. An unrelated throwaway key signed those three AUTH_2
updates, and the fixture reused the shipped PK.auth. The enrolled lists
matched the input payloads byte for byte (2,096, 9,722 and 24,137 bytes).
OVMF enabled Secure Boot and restarted the signed loader. A subsequent boot
using the same enrolled varstore refused an unsigned copy of that loader.
This confirms enrollment and enforcement on this OVMF build. An OEM run still
needs to verify the pre-reset capture and post-enrollment results on hardware.

**B, VM result.** Fedora shim 16.1-7 booted Krytis's signed systemd-boot and
sealed UKI into dracut when the Krytis db certificate was present in MokList.
With the MOK absent, shim refused systemd-boot. With the MOK present and only
the UKI signature removed, systemd-boot reported a security violation loading
the UKI. PK, KEK, db and dbx were byte-identical to the starting Microsoft-key
OVMF fixture in all three runs. The fixture seeded MokList directly, used a
placeholder dbx, and had only an ESP attached. MokManager enrollment, current
OEM revocation state and the installed root were outside this VM test.
Krytis would take on shim and SBAT updates and inherit the Fedora vendor
certificate's trust. Its firmware dbx append path would also lose the Krytis
KEK it requires. That cost makes A the preferred path for preserving the
current architecture.

### 4. CI signing strategy: prerequisite for registry publishes — **shipped (#448, #450)**

**CI signing is a hard prerequisite for publishing to a registry that secure-boot users track.** If CI publishes unsigned images, a secure-boot user who runs `bootc upgrade` pulls an unsigned UKI → firmware rejects it → unbootable. This is not a "future nicety" — it's required from day one.

**Resolution:** CI signs using a single Proton Pass personal access token, stored as a secret of the GitHub Actions environment `publish`. That environment deploys only from `main`, so no other branch, and no workflow that doesn't name the environment, can read it. `publish.yml` runs `pass-cli login --pat "${PROTON_PASS_PAT}"` → `mise run pull-keys` → `mise run seal-uki` → publishes the **signed** image. One token instead of 6 key files. The secret shipped as `PROTON_PASS_PAT`, not the longer `PROTON_PASS_PERSONAL_ACCESS_TOKEN` this design sketched, and the sealed leg runs on every publish (its `publish_sealed=false` opt-out was removed in #2084).

Both images are published: the unsigned one first (`:latest` + a version tag), then the sealed one (`:sealed`) only after the first is pushed, signed and verified — deliberately last, so a failure in the newer sealed path cannot cost the primary artifact.

**The sealed live ISO's UKI is signed here too (D1, #1822 part 4, owner decision 2026-12-02).**
A sealed ISO boots shim → Krytis-signed systemd-boot → a signed live UKI (live kernel, the
live container's dmsquash-live initramfs, the live command line). That UKI needs the db
key, so `publish.yml` builds it right after the sealed image is pushed and signed
(`mise run seal-live-uki --attach`) and attaches it to that exact manifest as an OCI
referrer (`application/vnd.starlit.krytis.live-uki.v1`), before `:sealed` is promoted, so
no `:sealed` exists without one. `build-iso --sealed` finds it by the payload's digest, so
ISO builds keep needing no key (#862). Its signed `.krytis` section names the payload's
config digest, the kernel version, the unsigned `vmlinuz` hash and a module-tree digest
(`scripts/live-uki-id.py`), and `build-iso` refuses a UKI whose values don't match the live
root it assembled. Rejected: giving `build-iso.yml` the Proton Pass token (reverses #862, a
second keyed workflow); a version tag instead of a referrer (ambiguous across rebuilds);
signing only the kernel (leaves the initramfs and command line modifiable). A local,
unpublished sealed image has no referrer; `build-iso --sealed --seal-live-uki` signs one
locally with the keys from `mise run pull-keys`.

The fallback rule that applied until this shipped: if CI signing were not ready, the unsigned image must **not** be published to the public registry. That is no longer the operating state — both `:latest` and `:sealed` are published, and `:latest` is deliberately *not* signed with a UKI (it is the unsealed stream).

### 5. Breakage gate: fido2-luks / TPM (#312) — RESOLVED

**Resolution: gate cleared. No code changes required.**

**Verified fleet state:** all deployed krytis LUKS volumes are passphrase-only or FIDO2-enrolled (`systemd-cryptenroll --fido2-device=auto`). **Zero TPM-bound volumes exist.** No TPM kargs (`tpm2-device=`, `tpm2-pcrs=`) are shipped anywhere in the repo; the only LUKS karg is `30-fido2-luks.toml`'s `rd.luks.options=fido2-device=auto`. The image carries `tpm2-tss`/`tpm2-tools`/`tpm2-pkcs11` in the base stack but ships no TPM enrollment tooling — nothing in krytis produces a TPM-bound slot, so the population stays empty unless a user hand-runs `systemd-cryptenroll --tpm2-device`.

**Why PCR changes are harmless here:** PCR measurements (PCR 4 = boot manager, PCR 7 = secure boot policy, PCR 11 = UKI sections) are only read by TPM-bound unseal operations. Both unlock paths krytis actually uses ignore them:

- **FIDO2** unlock runs the LUKS2-token-plugin path (`attach_luks2_by_fido2_via_plugin()` — see `docs/skills/fido2.md`) — a challenge-response with the security key, no TPM involvement at any point.
- **Passphrase** unlock is a plain KDF against the LUKS header — cryptographically independent of PCR state.

Enabling secure boot and switching to a signed UKI flips PCR 7 (and changes PCR 4's extension sequence) — with no TPM-bound enrollments, nothing observes the change. No re-enrollment, no lockout risk on seal.

**`ukify --measure`: not added.** `--measure` exists to populate PCR 11 for TPM-based attestation/unlock flows. With no TPM-bound volumes and no TPM feature on the roadmap it buys nothing, and it would make PCR 11 part of the boot contract that a future TPM design must inherit. Re-evaluate inside a future TPM-LUKS issue, where PCR selection (7+11 vs others) can be designed as a whole.

**`systemd-tpm2-*` service masking: not applied.** travier masks `systemd-tpm2-setup-early.service`, `systemd-tpm2-setup.service`, `systemd-pcrphase.service`, `systemd-pcrproduct.service` to work around specific hardware TPM hangs across a large Fedora Atomic fleet. krytis has no observed failures from these units; masking four units "just in case" is a cargo-culted workaround a future TPM feature would have to unmask and debug. Escalation rule: if sealed-boot verification or real hardware shows any `systemd-tpm2-*`/`systemd-pcr*` unit failing or hanging, mask per travier's list and fold the finding into the future TPM-LUKS issue.

**Residual verification (folded into #32's acceptance criteria):** the real regression risk for FIDO2 under a UKI is the cmdline bake, not PCRs — `rd.luks.options=fido2-device=auto` must appear inside the signed PE's `.cmdline` section (`ukify inspect` / `objdump -s -j .cmdline`), and FIDO2 unlock must be confirmed on a sealed deployment on real hardware (enroll via `mise fido2:enroll-luks`, reboot, key-touch unlock with no passphrase fallback). Also confirm no `systemd-tpm2-*`/`systemd-pcr*` unit enters `systemctl --failed` under the sealed flow.

**Forward guidance:** TPM-bound LUKS support is deferred to a dedicated backlog issue (PCR selection, `--measure` re-evaluation, re-enrollment UX after key/db rotation or firmware updates, travier-mask re-evaluation, swtpm QEMU testing). Until that lands, users must not enroll TPM slots on krytis volumes — a db key rotation or UKI layout change would invalidate PCR policy and require re-enrollment.

## Status in sibling / reference projects

- **fdsdk** (`vm/minimal-secure/`): complete reference implementation — `ukify build` + `sbsign` for shim/bootloader. Good signing-mechanics reference, but **different boot flow** (standalone disk image, not bootc + composefs). Uses build-time signing and replaces firmware keys entirely — not the model here. Note fdsdk has since removed its EFI elements entirely (`b39e7194`), which is why krytis vendors `core/efitools.bst`.
- **travier / fedora-atomic-desktops-sealed** (<https://github.com/travier/fedora-atomic-desktops-sealed>): **primary analog** — bootc + composefs + UKI + secure boot. Uses `Containerfile.uki` with `FROM` the base image, `--secret` mounts for keys, `bootc container ukify` + `sbsign` inside the container. See that repo's `scripts/uki.sh`, `Containerfile.uki` and `justfile` — none of those paths exist in krytis. Note: travier's `uki.sh` marks `bootc container ukify` as FIXME/disabled — that was an older bootc; v1.16.3 makes it production-ready.
- **zirconium-hawaii**: key scaffolding only (`files/boot-keys/` gitignored, `core/linux-module-cert.bst`), signing never wired up on the branch krytis tracks. Its `generate-keys` Justfile recipe was the reference for #31; krytis's own `mise/tasks/generate-keys` has long since outgrown it (it pulls from Proton Pass via fnox first and only generates as a fallback).
- **dakota**: no secure boot. Uses `bluefin/unsigned-modules.bst` (extracts fdsdk kernel modules as-is).
- **bootc** (`contrib/packaging/seal-uki`, `contrib/packaging/finalize-uki`): bootc's own reference scripts for sealed UKI images. `seal-uki` wraps `bootc container ukify` as a one-liner.

## What needs to happen

### 1. Key retrieval (`mise run pull-keys`) — #311

Retrieve keys from Proton Pass via `fnox get` into `files/boot-keys/`. Validate with openssl. See `fnox.toml` for the reference mapping.

### 2. Key generation (`mise run generate-keys`) — #31

Fallback for fresh key generation when Proton Pass is not configured. Keys live in `files/boot-keys/` (already `.gitignore`d). Idempotent task generating 3 key pairs (PK, KEK, db), RSA 4096 to match sbctl:

```bash
openssl req -new -x509 -newkey rsa:4096 -subj "/CN=Krytis <KEY>/" \
    -keyout files/boot-keys/<KEY>.key -out files/boot-keys/<KEY>.crt \
    -days 3650 -nodes -sha256
```

Keys needed: `PK`, `KEK`, `db`.

Guard: skip generation if `.key` + `.crt` already exist (reuse developer's existing keys). Also ensure `extra-db/` subdirectory exists (for Microsoft certs included in db.auth during enrollment — see #309).

### 3. UKI assembly + bootloader signing (`mise run seal-uki`) — #32, #33

Shipped as **two** Containerfiles, not one expanded `Containerfile`: the `sealed` stage in `Containerfile` does `systemd-sbsign` on systemd-boot (sbsign until #1329, which pinned the signing time so the signed binaries are reproducible) plus `.auth` generation and the `assert_esl` gate, and `Containerfile.seal-uki` runs `bootc container ukify` in a throwaway stage. Running ukify in the final image makes install fail with "The UKI has the wrong composefs= parameter" (#443). Keys are passed via `--secret` mounts in both.

**Runtime deps added:** `components/systemd-ukify.bst`, `components/sbsigntools-maybe.bst` (both from the junction, in `stacks/bootc.bst`) and the vendored `core/efitools.bst`. EFI stub (`linuxx64.efi.stub`) confirmed present.

### 4. Firmware key enrollment — #309

Generate `.auth` files from the PEM keys — `sbsiglist` for the signature lists, `sign-efi-sig-list` to sign them (see decision 3 for why the toolkits are split). Bundle Microsoft's five db CAs. Place at `/usr/lib/bootc/install/secureboot-keys/auto/` — done in the Containerfile's `sealed` stage, not a BST element, because it needs the PK/KEK private keys. `secure-boot-enroll manual` is written to the ESP's `loader.conf` by `config/secureboot-loader-conf.bst`'s first-boot oneshot. bootc + systemd-boot handle the rest at install/boot time.

For QEMU testing: `virt-fw-vars` to bake keys into OVMF vars.

#### Which Microsoft CAs `db` carries — decided #464, option 1

**All five certificates Microsoft publishes for `db`**, fetched from
`microsoft/secureboot_objects` by `mise run fetch-microsoft-certs`:

| certificate | signs |
|---|---|
| Microsoft Corporation UEFI CA 2011 | shims, most third-party option ROMs |
| Microsoft Windows Production PCA 2011 | `bootmgfw.efi` on essentially every current Windows install |
| Microsoft UEFI CA 2023 | newer third-party binaries |
| Microsoft Option ROM UEFI CA 2023 | option ROMs on the 2023 chain |
| Windows UEFI CA 2023 | Windows binaries on the 2023 chain |

Enrollment **replaces** the OEM's `db` rather than merging with it, so anything the
firmware trusted and krytis does not stops verifying the moment the keys are enrolled.
Shipping fewer than five was therefore not a neutral "narrower trust" position: it
silently broke dual-boot and 2023-chain option ROMs on machines that had worked
minutes earlier, with no diagnostic beyond a firmware refusing to boot something.

What makes trusting Microsoft's CAs defensible is that `dbx` is enrolled alongside
them (#446): binaries Microsoft has revoked are refused, so the allow-list is not
open-ended. Trusting the CAs *without* the revocation list would be the indefensible
combination, and that was the state before #446.

Rejected alternatives: four certificates omitting Windows Production PCA 2011
(deliberately refuses Windows — defensible for an appliance, hostile to dual-booters,
and krytis is a desktop image); and keeping the original two with a documentation
warning (narrowest trust, but the documentation cannot un-break a user's Windows
install).

Both `db.auth` in the image and `.ovmf-vars-secure.fd` for QEMU glob
`files/microsoft-uefi-certs/*.der`, so the tested key set cannot drift from the
shipped one — see `docs/skills/secure-boot.md` for the size table and the drift guard.

### 5. fido2-luks / TPM Breakage Gate — #312 ✅ RESOLVED

Gate cleared: no TPM-bound deployments exist, so signed-UKI PCR changes cannot lock out LUKS unlock (FIDO2/passphrase paths ignore PCRs). No `--measure`, no `systemd-tpm2-*` masking. Residual verification (cmdline bake + hardware FIDO2 check) folded into #32. TPM-bound LUKS support is deferred to a backlog issue. See decision 5 above.

### 6. ~~CachyOS kernel module signing~~ — dropped (#34)

~~MOK enrolment of CachyOS's signing cert.~~ Closed as based on a false premise — see "Threat model" above and #34 for the full analysis.

## Element / task layout — as shipped

The sketch in earlier drafts named three new elements and one Containerfile. What
actually landed is different in every one of those places:

```
# BST elements
elements/core/efitools.bst             # vendored (fdsdk removed its EFI elements);
                                       #   systemd-ukify + sbsigntools-maybe come
                                       #   straight from the junction. There is no
                                       #   core/secure-boot-tools.bst — the three
                                       #   deps sit directly in stacks/bootc.bst.
elements/config/secureboot-loader-conf.bst
                                       # NOT the sketched config/loader-config.bst.
                                       #   Ships secure-boot-enroll.service, a
                                       #   first-boot oneshot that appends
                                       #   `secure-boot-enroll manual` to the ESP's
                                       #   loader.conf — the ESP is written by
                                       #   `bootc install`, so the file cannot be
                                       #   baked into /usr.

# No config/secureboot-keys.bst exists. The .auth files are generated at seal time
# in the Containerfile's `sealed` stage, straight into
# /usr/lib/bootc/install/secureboot-keys/auto/, because they need the PK/KEK private
# keys — which only exist inside a `--secret` mount, never in a BST source.

# Config (committed — references only, no secrets)
fnox.toml                              # #311 — Proton Pass secret references

# Containerfiles — two, not one
Containerfile                          # lint + the `sealed` stage: sbsign on
                                       #   systemd-boot, .auth generation, assert_esl
Containerfile.seal-uki                 # `bootc container ukify` in a throwaway stage.
                                       #   Split out because running ukify in the final
                                       #   image makes install fail with "The UKI has
                                       #   the wrong composefs= parameter" (#443)

# Mise tasks
mise/tasks/pull-keys                   # #311 — fnox get → files/boot-keys/ (validated)
mise/tasks/generate-keys               # #31 — pull-or-generate, idempotent
mise/tasks/seal-uki                    # #32 + #33 — drives both Containerfiles
mise/tasks/fetch-microsoft-certs       # #464 — the five db CAs
mise/tasks/fetch-microsoft-dbx         # #446 — the revocation list
```

`stacks/bootc.bst` carries `config/secureboot-loader-conf.bst` and the three signing
tools; `oci/krytis/stack.bst` pulls the stack in.

## CI signing strategy — resolved (#448, #450)

**Prerequisite for registry publishes**, and it is met. `publish.yml` builds and
publishes the sealed image after the unsigned one is pushed, signed and verified,
on every publish (the per-run `publish_sealed=false` opt-out was removed in #2084). Key
custody took the *variant* of the plan in decision 4 above: the six UEFI keys are
**not** GitHub secrets — they stay in the Proton
Pass vault `fnox.toml` points at, and CI holds one `PROTON_PASS_PAT` to reach them.
Keys touch the runner's disk only inside that job and are shredded `always()`.
`verify-sealed.yml` (#457) then runs `mise run enroll-test` against the published
`:sealed` tag. See `docs/design/secure-boot-testing.md` § G-1.
