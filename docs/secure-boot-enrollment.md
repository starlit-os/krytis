# Secure Boot on krytis

Every sealed krytis install (`:sealed`) boots through Fedora's Microsoft-signed shim:
shim → Krytis-signed systemd-boot → sealed UKI (#1822, `docs/design/secure-boot-uki.md`
decision 2). Two ways to make the firmware enforce it:

- **The default: enroll the Krytis key as a MOK.** No firmware Setup Mode, no replacing
  the factory keys, one confirmation in MokManager. Start here.
- **Advanced: own your machine.** Replace the firmware's PK/KEK/db with Krytis's own keys
  (the sections from "Enrolling krytis's own keys" on). You get Krytis's PK and control of
  `dbx` writes (`dbx-append`), and lose the firmware's factory keys.

Check where a machine stands any time with `krytis-secure-boot status`: `mode` is `mok`,
`full` or `none`, `secure_boot` says whether the firmware enforces, and `revocation` says
how `dbx` updates reach it (`fwupd`, `dbx-append`, or `unknown`).

## The default: enroll the Krytis key as a MOK

1. **Installing from the live ISO** queues the key for you and shows the password in a
   notification (#1822 part 3). On an existing install, run
   `sudo krytis-secure-boot enroll --if-needed`. It prints `queued` (or `trusted` if the
   firmware already trusts the key, or `pending` if a request is already waiting). Without
   `--if-needed` it queues a new request every time.
2. **Reboot.** A blue MokManager screen appears and waits for you
   (`krytis-secure-boot enroll` sets `mokutil --timeout -1`, so it doesn't continue the
   boot on its own). Choose **Enroll MOK**, then **Continue**, then **Yes**, type the
   password **`For the honor of Grayskull`**, and choose **Reboot**. MokManager reads the
   keyboard with a US layout: on another layout, type the password as if on a US keyboard.
3. **Turn Secure Boot on** in the firmware settings if it isn't already. The firmware must
   allow the Microsoft UEFI CA ("third-party" CA) that signed shim; some Secured-core PCs
   ship with it disabled.
4. **Verify:** `krytis-secure-boot status` shows `trust=mok`, `secure_boot=enabled`,
   `booted_via_shim=yes`.

**If you skip MokManager or it fails,** nothing is enrolled. MokManager removes the queued
request from NVRAM as soon as it starts, so run `sudo krytis-secure-boot enroll` again and
reboot. With Secure Boot on and no key enrolled, shim refuses to start krytis
(`Verification failed: (0x1A) Security Violation`): turn Secure Boot off, boot, and enroll.

## Booting the live ISO with Secure Boot on

The **sealed** ISO (`krytis-live-sealed.iso`, the one https://iso.ririi.dev serves) boots
with Secure Boot on and the factory keys, through the same chain as an install: shim →
Krytis-signed systemd-boot → a signed live image (#1822). The unsealed ISO
(`krytis-live.iso`) isn't signed and needs Secure Boot off.

The first time, the PC doesn't know the Krytis key yet, so you enroll it from the ISO.
The screens, by their titles as shim 16.1 draws them (checked in a VM, 2026-12-05):

1. **`ERROR` — `Verification failed: (0x1A) Security Violation`**, with an **OK**
   button. That's shim refusing the Krytis-signed boot loader. Press **Enter**.
2. **`Shim UEFI key management`**: `Press any key to perform MOK management`, with a
   10-second countdown at the bottom (`Booting in 10 seconds`). Press a key before it
   runs out. If you miss it, the PC tries to boot, shim refuses again, and you're back
   at step 1.
3. **`Perform MOK management`**: choose **Enroll key from disk**.
4. **`Select Key`**, with a warning to make sure the key is genuine (step 5 shows how):
   the list has one volume, **`ESP`** (the ISO's boot image). Open it and choose
   **`Enroll Krytis Secure Boot key.cer`**.
5. **`[Enroll MOK]`**: choose **Continue**. **View key 0** shows the certificate first,
   if you want to check it: subject and issuer `CN=Database Key`, and a SHA-1
   `[Fingerprint]` that must equal the one `openssl x509 -inform DER -in "Enroll Krytis
   Secure Boot key.cer" -noout -fingerprint -sha1` prints for the file from the ISO.
   For the key in use since 2025-11-08 that is
   `88:3B:E3:7B:02:B4:84:9A:53:6A:39:EB:71:E2:FC:2A:B4:E1:77:B1`.
6. **`Enroll the key(s)?`**: choose **Yes**. No password: that's only for a request
   queued with `mokutil --import`.
7. **`Perform MOK management`** again, with **Reboot** now in place of Continue boot:
   choose it.

The PC now boots the live session with Secure Boot on, with no more MokManager screens.
Installing from it doesn't queue the key again: `krytis-secure-boot enroll --if-needed`
answers `trusted`, and the installed system boots through shim straight away.

**If you leave MokManager without enrolling,** or let the countdown run out, nothing is
enrolled, and every boot shows the same screens. Enroll the key, or turn Secure Boot off.

**If no shim screen appears at all** and the firmware itself refuses the USB stick, the
firmware doesn't trust Microsoft's third-party UEFI CA, which signed shim. Some
Secured-core PCs ship that way. Turn on the firmware option that allows it (often
"Allow Microsoft 3rd Party UEFI CA"), or turn Secure Boot off.

**Ventoy can't boot the ISO with Secure Boot on.** Ventoy starts the ISO's
`boot/grub/loopback.cfg`, which loads the kernel directly, not through shim. Write the
ISO to the stick as an image (`dd`, Fedora Media Writer, balenaEtcher), or turn Secure
Boot off for Ventoy.

# Enrolling krytis's own keys (advanced)

krytis ships its own PK/KEK/db keys (see `docs/design/secure-boot-uki.md`) and signs
the UKI + `systemd-boot` against them. On real hardware — unlike the QEMU test path,
which bakes keys directly into OVMF vars via `mise run generate-ovmf-vars` — you must
enroll them through the firmware's own Secure Boot setup flow. Fully enrolled machines
boot through the same shim chain; shim checks systemd-boot against firmware `db`, which
holds the Krytis key after this.

## Prerequisites

- A `bootc install`ed krytis system (from `localhost/krytis:sealed`, not `:latest` —
  an unsigned install has nothing to enroll against and secure boot must be **off**
  until enrollment completes, or the machine won't boot at all)
- Physical or remote (IPMI/vPro) access to the firmware setup screen

## 1. Put the firmware in Setup Mode

Reboot into UEFI firmware setup (varies by vendor — commonly `Del`, `F2`, or `F10` at
POST). Find the Secure Boot section (often under "Security" or "Boot"):

1. **Clear existing keys / enter Setup Mode.** Look for "Clear Secure Boot keys",
   "Reset to Setup Mode", or similar. This removes the firmware's factory PK, which
   is what allows new keys to be enrolled at all — Secure Boot cannot be enrolled
   into while the factory PK is still present and locked.
2. Some firmware requires Secure Boot to be **disabled** before you can clear keys,
   then leave Secure Boot in "Setup Mode" (not "enabled", not "disabled" — a distinct
   third state) before rebooting.
3. Save and exit. The machine reboots in Setup Mode — Secure Boot is architecturally
   present but not enforcing (any code can execute) until keys are enrolled.

## 2. Boot krytis and select the key set in the systemd-boot menu

systemd-boot shows an **"Enroll Secure Boot keys"** entry in its boot menu on every boot
while the firmware remains in Setup Mode. Setup Mode is the only hard gate: discovery runs
whenever `secure-boot-enroll != off`, and the compiled-in default is already `if-safe`, so
the entry appears on the very first boot too — before the first-boot oneshot that writes
`secure-boot-enroll manual` (`elements/config/secureboot-loader-conf.bst`) has run. See
step 3 below for the source-level detail, and `docs/skills/secure-boot.md`
§ `secure-boot-enroll manual` works — but not on the first boot after install (#444) for
why the oneshot lands late and why that is accepted.

1. At the systemd-boot menu, select **"Enroll Secure Boot keys"** (not the default
   krytis entry).
2. Confirm the enrollment when prompted — systemd-boot writes krytis's PK, KEK, db and
   dbx (from `ESP/loader/keys/auto/*.auth`, placed there by `bootc install` from the
   image's `/usr/lib/bootc/install/secureboot-keys/auto/`, where the Containerfile's
   `SEAL_SECURE_BOOT` stage writes them — see `docs/design/secure-boot-uki.md`
   § 3. Key enrollment: systemd-boot native (#309))
   into the firmware's PK/KEK/db/dbx variables.
3. Enrolling the PK exits Setup Mode and enters **User Mode** — Secure Boot begins
   enforcing immediately, including for the current boot.
4. Reboot. Confirm in the firmware setup screen (or `bootctl status` from within
   krytis) that Secure Boot now shows **enabled (user)**.

## 3. Verify

```bash
bootctl status | grep "Secure Boot"
# Expected: Secure Boot: enabled (user)
```

## What this enrollment does and doesn't preserve

**Preserved:** all five certificates Microsoft publishes for `db`
([microsoft/secureboot_objects](https://github.com/microsoft/secureboot_objects)
`PreSignedObjects/DB/Certificates/`) are bundled into `db.auth` (#464), so
Microsoft-signed EFI binaries keep verifying after enrollment:

| Microsoft's `db` certificate | signs |
|---|---|
| Microsoft Corporation UEFI CA 2011 | shims, most third-party option ROMs |
| Microsoft Windows Production PCA 2011 | `bootmgfw.efi` on essentially every current Windows 10/11 install |
| Microsoft UEFI CA 2023 | newer third-party binaries |
| Microsoft Option ROM UEFI CA 2023 | option ROMs signed under the 2023 chain |
| Windows UEFI CA 2023 | Windows binaries signed under the 2023 chain |

That includes a Windows boot manager, so dual-boot survives. It did **not** before
#464: only two of the five were shipped, and because enrollment *replaces* the OEM's
`db` rather than merging with it, enrolling silently made an existing Windows install
unbootable — a distro `shimx64.efi` kept working (its chain is
`Microsoft Windows UEFI Driver Publisher` → `Microsoft Corporation UEFI CA 2011`, one
of the two we had) while `bootmgfw.efi`, signed under Windows Production PCA 2011, did
not.

`dbx` is enrolled alongside (#446), so binaries Microsoft has *revoked* are still
refused — the allow-list is not open-ended. Widening `db` also does not make krytis's
own unsigned artifacts acceptable: verified by enrolling this key set and then
presenting an unsigned `systemd-bootx64.efi`, which the firmware refuses with
`Access Denied -- rejected probably by Secure Boot`.

Check any specific binary before trusting it — read the chain, do not ask a verifier.
It is the *issuer* that has to be in `db`, not the leaf:

```bash
sbverify --list bootx64.efi | grep -A1 subject   # the issuer CN is the answer
```

`sbverify --cert <ca> <binary>` is **not** a coverage test: it reports
`Signature verification OK` for an unrelated certificate, including krytis's own db
cert against a Microsoft-signed shim.

**NOT preserved:** enrollment via `loader/keys/auto/*.auth` **replaces** the
firmware's PK/KEK/db outright — it does not merge with whatever `dbDefault`/
`KEKDefault` your specific OEM shipped (vendor-specific option ROM signing keys,
etc.). If you rely on OEM-signed firmware components beyond what's covered by
Microsoft's CAs, they will stop verifying after this enrollment. There is no generic
per-machine fix for this — OEM defaults vary per vendor and aren't knowable at image
build time. If you hit this, you'll see a specific option ROM or add-in card refuse
to initialize under Secure Boot; the fix is case-by-case (contact the vendor for a
Secure Boot-signed firmware update, or accept running without Secure Boot for that
component).

## Recovering from a bad enrollment

If the machine fails to boot after enrollment (extremely rare — this would mean the
.auth files were malformed, which `mise run enroll-test` should have already caught in
CI before this image was published; `.github/workflows/verify-sealed.yml` runs it
against the published `ghcr.io/starlit-os/krytis:sealed`. Note it is *not*
`boot-test --secure` that covers this: that boots a varstore `virt-fw-vars` pre-enrolled
by hand and never touches `loader/keys/auto` at all — exactly the blind spot #438 hid
in): re-enter firmware setup and use the
vendor's "Restore Secure Boot to factory defaults" or "Clear Secure Boot keys" option
again. This returns the firmware to Setup Mode, from which you can either re-enroll
or leave Secure Boot disabled.

## Updating `dbx` on an already-enrolled machine

Enrollment happens once. A machine keeps the `dbx` it was enrolled with, and revocations
added to `files/microsoft-uefi-certs/dbx.esl` later never reach it (#1060). fwupd cannot
deliver them either: LVFS dbx updates are signed by Microsoft's KEK, and enrollment
replaced that with krytis's. `mise run dbx-append` appends the missing entries with a
write signed by krytis's KEK. It only adds revocations; it never removes an entry or
touches `db`/`KEK`/`PK`.

```bash
# 1. Desk side, with fnox access to the KEK. Diffs dbx.esl against this machine's live
#    dbx and signs only the missing entries. Nothing to append → exits 0, nothing signed.
mise run dbx-append sign
#    For a different machine, copy its efivars over first (they are world-readable):
#    /sys/firmware/efi/efivars/dbx-d719b2cb-3d3a-4596-a3bc-dad00e67656f
#    /sys/firmware/efi/efivars/KEK-8be4df61-93ca-11d2-aa0d-00e098032b8c
mise run dbx-append sign --against ./dbx.efivar --kek-var ./KEK.efivar

# 2. Optional, but do it before step 3 while entries are still missing: a write signed
#    by a key the firmware does not trust must be refused, and dbx left untouched.
mise run dbx-append sign --throwaway-key --out output/dbx-append-untrusted.auth
mise run dbx-append apply output/dbx-append-untrusted.auth --expect-reject

# 3. On the target (sudo). Checks the signature and signer against KEK, refuses if any
#    .efi on the booted ESP would be newly revoked, writes, reads back.
mise run dbx-append apply output/dbx-append.auth

# 4. Verify. The efivar should hold every entry of dbx.esl (same counts). It will NOT be
#    byte-identical: the firmware keeps the appended lists separate, which adds list headers.
mise run dbx-check --dbx /sys/firmware/efi/efivars/dbx-d719b2cb-3d3a-4596-a3bc-dad00e67656f <binary>

# 5. Re-applying is a no-op ("already applied", nothing written). --force sends the same
#    .auth anyway, which tests that the firmware dedupes: "byte-identical to before".
mise run dbx-append apply output/dbx-append.auth --force
```

Each `apply` saves the efivar before and after under `output/dbx-append/<timestamp>/`.
The firmware checks the signature whenever keys are enrolled, even with Secure Boot
switched off in setup, so a machine with enforcement off can be updated and then
switched on. After that, `bootctl status` should read `Secure Boot: enabled (user)`.

If the machine will not boot after an update with Secure Boot on, switch Secure Boot off
in firmware setup: the new entries are what refused it. An append cannot take entries
back out. Clearing the keys and re-enrolling, as in § Recovering from a bad enrollment,
returns to the `dbx` the machine was *installed* with, not the current image's: the
`.auth` files on the ESP are written once by `bootc install` (§ The keys never rotate
(#447)).

## The keys never rotate (#447)

Decided 2026-11-02: krytis's PK, KEK and db are permanent. Nothing on an installed machine
ever replaces `db`, `KEK` or `PK`. The only write the OS makes to Secure Boot variables is
`dbx-append` above, and it only adds revocations. Building rotation would mean signed
`db`/`KEK`/`PK` updates written from the running OS, plus a test that enrols one key set
and moves to another. That is a large piece of work for an event that, on an
owner-enrolled desktop, is better handled by reinstalling.

What follows from this:

- **Every sealed image is signed with the same db key** (`files/boot-keys/`, from Proton
  Pass). An image sealed with any other key installs and upgrades without error, but an
  enrolled machine's firmware refuses its UKI, as it refuses an unsigned one
  (`mise run boot-test --secure --expect-fail`).
- **The loader on the ESP only needs a new systemd-boot version, never a re-sign.**
  `systemd-boot-update.service` (`bootctl update`) replaces the ESP's loader only when the
  image carries a newer version. A same-version re-sign would never reach installed
  machines. With a fixed key there is never a reason for one. See #1328 for where that
  update does and doesn't run.
- **SBAT applies once shim is in the chain.** Shim applies its SBAT policy
  (`SbatLevel`) to every binary it loads: systemd-boot directly, and the UKI through the
  shim protocol. Firmware applies `dbx`, which covers shim itself; SBAT plays no part
  there. The image ships Fedora's shim 16.1-7 under `/usr/lib/krytis/secure-boot/`
  (#1822), but until the ESP chain switches to shim (#1822 part 2), installed machines
  still boot systemd-boot directly, and revocation goes only through `dbx`. The seal
  already refuses a systemd-boot or UKI without SBAT records (`scripts/sbat-check.py`).
  Today they are `systemd-boot,1` / `systemd-boot.gnome-os,1` and `systemd-stub,1` /
  `systemd-stub.gnome-os,1` (systemd 262.2 from gnome-build-meta).

### If a signing key leaks

A leak doesn't stop anything from booting. Enrolled machines keep booting krytis, but a
leaked `db.key` lets its holder sign anything those machines will boot. A leaked
`KEK.key` or `PK.key` lets them, with root on a machine, write their own certificate
into its `db`. `dbx` can't fix a leaked `db.key`: revoking the certificate also revokes
every krytis loader and UKI, because they are signed with it. Recovery is a reinstall,
machine by machine:

1. Desk side: make a new key set. `mise run generate-keys` only generates keys when Proton
   Pass isn't configured. With `fnox.toml` present, it pulls the existing set, or refuses
   if the vault is unreachable, so it never forks the trust chain by accident. Remove
   `fnox.toml` (or rename the vault items) and clear `files/boot-keys/`, generate the new
   set, then store it in Proton Pass under the same fnox names. Publish a sealed image and
   ISO signed with the new set.
2. On each machine: back up anything in `/var/home`, because the reinstall wipes the
   disk. Enter firmware setup and clear the Secure Boot keys (§ Recovering from a bad
   enrollment), which puts the firmware in Setup Mode.
3. Reinstall from the new ISO and enrol as in §§ 1–3 above.

**Clearing the keys and re-enrolling without reinstalling re-enrols the leaked set.**
The `.auth` files systemd-boot offers live in the ESP's `loader/keys/auto/`, and
`bootc install` writes them once. `bootc upgrade` writes only the UKI and loader entries
to the ESP, so a machine always holds the key set it was installed with, whatever image
it has been upgraded to since.

A machine that isn't reinstalled keeps trusting the old key. Once publishing switches to
the new key, every upgrade it stages has a UKI its firmware refuses, so in practice it
stays on the last deployment signed with the old key.

---

# T4: validating a sealed release on hardware

The per-release checklist. Everything above describes the *mechanism*; this is the
ordered procedure for confirming it on a physical machine, which is the only place
several of these can be observed at all. `docs/design/secure-boot-testing.md` § T4
tracks *why* each item exists and what automation cannot reach.

Ordered so that anything which can strand the machine comes after the cheap
observations, and so a single boot yields as many answers as possible.

## 0. Before you leave the desk

```bash
# The medium must embed the PUBLISHED image, not a local build (§ release sequence)
mise run build-iso --sealed --payload-image ghcr.io/starlit-os/krytis:sealed \
                   --compression release
sha256sum output/krytis-live-sealed.iso        # record this
podman inspect ghcr.io/starlit-os/krytis:sealed --format '{{.Digest}}'   # record this
```

Bring: the USB, a **second** USB carrying a Microsoft-signed EFI binary (step 5), the
FIDO2 key if you are testing step 7, and the vendor's key-clearing menu path.

Decide now whether this run includes **LUKS** — step 7 needs a LUKS install, and that
is chosen during step 2, not afterwards.

**Read the OEM caveat above before choosing the machine.** Enrollment *replaces*
`db`/`KEK`/`PK`; it does not merge with your vendor's defaults. On a laptop with
OEM-signed option ROMs you may lose a device until you restore factory keys. Pick a
machine where that is acceptable.

### Writing the medium

The ISO is hybrid MBR+GPT (`55 AA` at offset 510, `EFI PART` at 512), so it goes to
the device raw. Identify the stick by **transport**, not by letter — `sda` is a USB
stick on one machine and a system disk on the next:

```bash
lsblk -o NAME,SIZE,TYPE,TRAN,RM,MODEL     # want TRAN=usb, RM=1; nvme* are internal
sudo umount /dev/sdX*  2>/dev/null        # unmount partitions, not the device
sudo dd if=output/krytis-live-sealed.iso of=/dev/sdX bs=4M oflag=direct status=progress conv=fsync
sync
```

`of=/dev/sdX`, never `sdX1`. Afterwards the stick should show three partitions
(~50K, ~87M, and the payload) — that layout alone is decent evidence the write landed.

Verify byte-exactly, and let it report *where* it differs:

```bash
sudo cmp -n "$(stat -c%s output/krytis-live-sealed.iso)" \
     /dev/sdX output/krytis-live-sealed.iso && echo IDENTICAL
```

Two traps, both of which have produced a false "does not match":

- **Do not hand-compute `bs`/`count`.** The ISO is not a whole number of MiB, so
  `count=` arithmetic reads the wrong length and the hash cannot match. Take the size
  from `stat -c%s`, as above.
- **Do not use `iflag=direct` on the read-back, and never `2>/dev/null` it.** O_DIRECT
  on a raw USB device frequently fails outright; with stderr discarded the pipeline
  emits zero bytes and `sha256sum` cheerfully returns
  `e3b0c442…b855` — the hash of the empty string. That value means "read nothing",
  not "wrong data".

## 1. Record the pre-enrollment state — from the live ISO, before clearing anything

**You must install before enrollment can be triggered at all.** The `.auth` files
reach the ESP only through `bootc install`; the live ISO's own ESP has
`loader/loader.conf` and `loader/entries/` but **no `loader/keys/`** directory
(verified with `mdir` on the ISO's `EFI/efi.img`), so `secure_boot_discover_keys()`
finds nothing and the enrollment entry cannot appear in the live session. Hand-copying
the keys onto the ISO would also defeat the point: what is under test is the ESP
`bootc install` produces, which is exactly what was empty in #438.

So the live ISO has one job before the install, and this is it — capture what the OEM
shipped, while it is still there:

```bash
U=/mnt        # the second USB, mounted

# 1. sizes, for the step-4 arithmetic
for v in PK KEK db dbx dbDefault KEKDefault dbxDefault; do
  printf '%-12s %s\n' "$v" "$(stat -c%s /sys/firmware/efi/efivars/${v}-* 2>/dev/null || echo absent)"
done | tee "$U/pre-sizes.txt"
bootctl status | grep -i 'secure boot'

# 2. the variables THEMSELVES, not just their sizes. Sizes prove replaced-vs-merged;
#    only the bytes tell you WHICH certificates you are about to lose.
cd "$U"
for v in PK KEK db dbx; do sudo cat /sys/firmware/efi/efivars/${v}-* > "pre-${v}.efivar"; done
sha256sum pre-*.efivar > pre-efivars.sha256

# 3. a device baseline, so step 4's "did anything stop working?" can be a DIFF
{ ip -brief link; echo; lspci -nnk; echo; lsusb; echo
  boltctl list 2>/dev/null || echo "(boltctl absent)"; } > "$U/pre-devices.txt" 2>&1
sync
```

**Capture the bytes, not only the sizes.** Sizes answer step 4's replaced-versus-merged
question; they cannot tell you that enrollment dropped, say, `ThinkPad Product CA 2012`
and two `dbx` CA revocations. That analysis is only possible with the raw variables, and
the window closes the moment you enrol — see #502, which exists because one run captured
them and could therefore quantify the loss.

**The device baseline matters for the same reason.** Enrollment replaces `db`, so OEM
option ROMs signed by vendor CAs stop verifying. Without a pre-enrollment device list,
step 4's check can only establish "everything present has a driver and nothing is
complaining" — which is not the same as "nothing was lost". Three commands here turn
that into a diff.

Scripts on the USB: it is FAT by firmware requirement, so `./script.sh` will not execute
(`noexec`/`showexec`). Run `bash script.sh`, or work in `/tmp` and copy the results over.

Order matters, and it is easy to get backwards:

1. **Disable Secure Boot** in firmware. A factory-enforcing machine refuses the unsealed
   ISO, and boots the sealed one only through shim with the Krytis key enrolled as a MOK
   (§ Booting the live ISO with Secure Boot on), which this path doesn't use. Do **not**
   clear the keys yet.
2. Boot the live ISO and run the above. efivars are readable with Secure Boot merely
   disabled; the OEM's values are still intact.
3. Save it off the machine — photograph the screen or write to the second USB. You are
   about to overwrite these variables.

Clearing the Platform Key first would take the very values step 4 compares against.

Two states seen in practice that the obvious expectation does not cover:

- **`dbDefault` / `KEKDefault` / `dbxDefault` may all be `absent`.** Plenty of firmware
  never populates them. They are not the baseline — the live `PK`/`KEK`/`db`/`dbx`
  values you capture here are, which is the whole reason this step exists.
- **`PK absent` while `KEK`/`db`/`dbx` are still populated** means the machine is
  *already* in Setup Mode with the previous key material intact. Clearing the Platform
  Key does not necessarily clear the rest. Enrollment is armed in that state, so if you
  have not deliberately cleared it, check whether something else did before you
  continue.

## 2. Install from the ISO

Secure Boot **off** or in Setup Mode. An enforcing firmware refuses the unsealed ISO, and
boots the sealed one only through shim with the Krytis key enrolled as a MOK, which this
path doesn't use.

Choose LUKS here if step 7 is in scope. Expected: the installer completes and the
system is installed from the offline payload with no network.

*Failure signature:* `The UKI has the wrong composefs= parameter` means the embedded
payload was mutated — the ISO is bad, not the machine. Stop and rebuild.

### On a LUKS install, confirm the root partition type before you reboot

**This used to be a mandatory manual retag.** Until 2026-09-19 fisherman typed the
encrypted root with the generic `linux` GUID, and a sealed UKI cannot find an encrypted
root that way — the signed cmdline carries no `rd.luks.uuid`, `hostonly=no` means the
initrd has no `/etc/crypttab`, so `systemd-gpt-auto-generator` is the only discovery
mechanism and it needs the Discoverable Partitions root GUID. The machine booted to a
plymouth splash, waited ~90 s on `dev-gpt-auto-root.device`, then dropped to emergency
mode with **no passphrase prompt** (#473, reproduced synthetically in #474).

[tuna-os/fisherman#219](https://github.com/tuna-os/fisherman/pull/219) fixed it at the
source — the type is now written when the partition table is created — and krytis picks
it up through the `tuna-os/bootc-installer` flatpak. An ISO built after 2026-09-19 gets
it right on its own, verified end to end by `mise run luks-install-test`, which now
*fails* on the generic GUID instead of repairing it.

So this is a one-line check, not a repair:

```bash
# sudo on the lsblk call too: FSTYPE, LABEL and PARTTYPENAME come from probing the
# device, not from sysfs, so unprivileged they come back EMPTY. A blank PARTTYPENAME
# reads exactly like a failed retag. NAME/SIZE/TYPE/TRAN/RM need no root, which is why
# the USB step above works without it.
sudo lsblk -o NAME,SIZE,FSTYPE,PARTTYPENAME,PARTUUID   # want "Linux root (x86-64)"
```

- [ ] Root partition reads `Linux root (x86-64)` before the first reboot

If it reads `Linux filesystem` instead, the ISO was built against a stale installer
bundle. Retag it here — metadata only, data untouched — and then fix the ISO:

```bash
sudo sfdisk --part-type /dev/nvme0n1 3 4f68bce3-e8cd-4db1-96e7-fbcaf984b709
sudo partprobe /dev/nvme0n1
sudo lsblk -o NAME,PARTTYPENAME /dev/nvme0n1
```

Adjust the disk and **partition number** from your own `lsblk` output — the number is
the crypto_LUKS partition's, not always 3.

## 2b. The first-boot wizard — do this first, or you cannot do anything else

**This is a prerequisite for step 3, not a follow-up to it.** A fresh install has *no
way in*: no account exists in the image (nothing with uid ≥ 1000), `root` ships locked
as `root:!unprovisioned`, and the only login surfaces are greetd on vt1 — which lists no
accounts — and gettys that have no valid credentials to accept. So every command from
step 3 onward, starting with `sudo bootctl status`, is unrunnable until an account
exists.

Since #487 the initial account is created by `krytis-firstboot.service`, prompting on
**tty5**. Nothing else creates a user, so an image built before #487 gives you an
installed system that verifies its boot chain perfectly and is still unusable — which is
what makes an older `:sealed` unfit for a hardware run.

**The greeter comes up first and does not mention this.** `greetd`/`noctalia-greeter`
owns vt1 and shows a login screen immediately, with nothing to log into. That is a
known, accepted rough edge (`docs/design/first-boot-setup.md` § Consequence), not a
fault to report — the wizard is simply somewhere else:

```
Ctrl+Alt+F5
```

In order, on that VT:

1. `systemd-firstboot --prompt-keymap-auto --prompt-timezone` — a **keymap** prompt, then
   a **timezone** prompt. Before #531 neither appeared on a real install (the boot had
   already pre-set both files; see `docs/design/first-boot-setup.md` § Late first-boot
   prompts). Locale is baked (`config/locale-data.bst`) and root stays locked
   (`root:!unprovisioned`), so neither is asked. Skipping either leaves the default (US
   keymap, UTC) and asks again on the next boot until the account exists.
2. `homectl firstboot --prompt-new-user` — the initial account, created as a
   **systemd-homed** user: encrypted home, FIDO2-login-ready, and `--member-of=wheel`
   so it is the admin account. `--prompt-shell=no --prompt-groups=no` are deliberate;
   answering a groups prompt would overwrite `memberOf` wholesale.

- [ ] tty5 shows the wizard, not a bare `login:` prompt
- [ ] Keymap and timezone were both **asked** and accepted: `/etc/vconsole.conf` has the
      chosen `KEYMAP=`, and `timedatectl show -p Timezone` shows the chosen zone
- [ ] The account is created, and `homectl list` shows it
- [ ] Switching back to vt1 (Ctrl+Alt+F1) lets you log in as that user
- [ ] `getent passwd <name>` resolves, and `id <name>` shows `wheel`

**Deliberately not `ConditionFirstBoot=yes`, so an unanswered prompt is recoverable.**
`Type=exec` means the start job completes once the wizard is *running*, not once it is
answered — boot reaches `graphical.target` with the prompt still waiting, and
`mise run boot-test`'s health assertion passes on an unanswered machine. If you skip or
abort it, no marker is written and **the next boot asks again**; that is the designed
behaviour, not a retry bug.

*Failure signature:* tty5 shows a normal `login:` prompt instead of the wizard →
`krytis-firstboot.service` did not start, or a regular user already exists (`homectl
firstboot` returns without prompting once one does — systemd's `has_regular_user()`).
Check `journalctl -u krytis-firstboot`; since #523 its diagnostics go to the journal as
well as the VT, so a failure is readable after the fact rather than only visible on a
screen you have since switched away from.

## 3. The enrollment prompt — the item no VM can produce

Read from systemd-boot 260's own source rather than assumed, because the assumptions
here were wrong in two ways (`src/boot/boot.c`, `src/boot/secure-boot.c`):

**Setup Mode is the only hard gate.** `secure_boot_discover_keys()` returns
immediately unless the mode is SETUP or AUDIT:

```c
if (!IN_SET(secure_boot_mode(), SECURE_BOOT_SETUP, SECURE_BOOT_AUDIT))
        return EFI_SUCCESS;
```

No Setup Mode → **no menu entry at all**, whatever `loader.conf` says. "Secure Boot:
disabled" without `(setup)` is not enough; the firmware must have no Platform Key.

**The entry appears on the first boot too.** Discovery runs whenever
`secure-boot-enroll != off`, and the compiled-in default is `if-safe` — so the
first-boot oneshot that writes `manual` is not a prerequisite. It only removes the
auto-enroll behaviour, which on hardware cannot happen anyway:

```c
bool is_safe = in_hypervisor();
if (!is_safe && !force) return EFI_SUCCESS;    /* silent no-op on real hardware */
```

**On real hardware the semantics never actually depend on the oneshot.** `is_safe`
is only ever true `in_hypervisor()`, so on hardware `force` — set by the manual
menu selection in the next step — is what enrolls here, whether or not
`secure-boot-enroll manual` has landed on the ESP yet. The oneshot's timing gap
only matters in a VM, where `if-safe` silently auto-enrols on the very first boot,
before the oneshot writes `manual`. That is accepted as intended VM/test
behaviour, not fixed — see `docs/skills/secure-boot.md` §
`secure-boot-enroll manual` works — but not on the first boot after install for
the measurements and the rejected alternatives (#444, option 3).

**Selecting the entry is not a yes/no prompt — it is an abortable countdown.**
Menu selection calls `secure_boot_enroll_at(..., force=true)`, which prints:

```
Enrolling secure boot keys from directory: \loader\keys\auto
Warning: Enrolling custom Secure Boot keys might soft-brick your machine!
Enrolling in Ns, press any key to abort.
```

**Press nothing.** Any keypress aborts. Let it run out and it enrols, then reboots
itself (`ENROLL_ACTION_REBOOT`).

**The countdown is 15 seconds and it overwrites one line, so a photograph will always
show `0s`.** Upstream: `ENROLL_TIMEOUT_DEFAULT = 15` in `src/boot/secure-boot.h`, printed
by `src/boot/secure-boot.c` as

```c
printf("\rEnrolling in %"PRIu64"s, press any key to abort.", timeout_sec);
```

The `\r` means each second overwrites the previous, so the screen's final state — and
every photo of it — reads `Enrolling in 0s`. That is the *end* of a 15-second window, not
the absence of one. Recorded because `0s` looks alarming and reads as "there was no
chance to abort", which is wrong.

krytis sets `secure-boot-enroll manual` (`elements/config/secureboot-loader-conf.bst`)
and deliberately no `secure-boot-enroll-timeout-sec`, so the upstream 15 applies. Setting
it to `0` would mean `ENROLL_TIMEOUT_HIDDEN` — enrol with no prompt at all — which is not
what we want on hardware.

Pre-flight from the installed system before you reboot into it. **Needs the account from
step 2b** — there is no shell on a fresh install until the wizard has run:

```bash
sudo bootctl status | grep -i 'secure boot'       # want: disabled (setup)
ls /boot/loader/keys/auto/                        # PK KEK db dbx .auth must all be here
grep secure-boot-enroll /boot/loader/loader.conf  # absent on boot 1 is fine
```

Record verbatim:

- [ ] Exact wording of the menu entry (expected `Enroll Secure Boot keys: auto`)
- [ ] The countdown text and how many seconds it gave
- [ ] That it rebooted itself rather than continuing to boot

*Failure signature:* no entry at all → in order of likelihood, the firmware is not in
Setup Mode (check `bootctl status` says `(setup)`), or `\loader\keys\auto\` is missing
from the ESP. `loader.conf` is the *least* likely cause, since the default already
permits discovery.

## 4. Post-enrollment state — replaced, not merged

```bash
bootctl status | grep -i 'secure boot'      # expect: Secure Boot: enabled (user)
for v in PK KEK db dbx; do
  printf '%-5s %s\n' "$v" "$(stat -c%s /sys/firmware/efi/efivars/${v}-* 2>/dev/null || echo absent)"
done
```

Compare with step 1. Expected, in the same order as the sizes `virt-fw-vars` reports
in the VM tests: `PK` 1254, `KEK` 1263, `db` 8891, `dbx` 23304 — krytis's own, *not*
the OEM's, and `dbx` **present** (that is #446 landing on real firmware; a missing
dbx means every revoked Microsoft-signed binary still verifies).

**Add 4 to each when reading `/sys/firmware/efi/efivars/`** — efivarfs prefixes every
variable with a 32-bit attributes field, so `db` reads as 8895 there, not 8891. A
uniform 4-byte excess is the prefix, not a corrupt list.

Replaced-versus-merged is arithmetic, not judgement. Take your step 1 numbers and work
out both answers *before* you enrol, so the post-enrollment read is a lookup:

| | reads (efivars, incl. +4) |
|---|---|
| replaced | `PK` 1258 · `KEK` 1267 · `db` 8895 · `dbx` 23308 |
| merged | step-1 data size + krytis's payload + 4 |

Worked example from a real machine whose step 1 read `KEK 2549, db 8079, dbx 18352`:
`db` becomes **8895** if replaced, **16970** if merged. There is no ambiguity between
those two numbers.

**`db` may shrink or grow, and either is expected.** Since #464 krytis enrols all five
of Microsoft's `db` certificates plus its own, so on a typical machine the replaced `db`
lands *close to* what the firmware shipped — the difference is krytis's cert plus
whatever OEM-specific entries the vendor added. What matters is that it equals krytis's
payload exactly, not the direction it moved.

Before #464 krytis shipped only two of the five, so this step's expected `db` was 4357
and enrolling made a dual-boot machine's Windows unbootable. If you are reading an
older image, that is still true of it.

`dbx` normally *grows* (krytis ships 447 entries — 445 revoked image hashes plus the 2
revoked signing certificates #502 restored — typically more than the firmware shipped
with), which is the one direction where replacing is strictly an improvement. The `dbx`
size is `files/microsoft-uefi-certs/dbx.esl`'s own byte count, which `mise run enroll-test`
asserts byte-exactly (#757), so re-read it there rather than trusting the number above if
the file has moved since.

Then diff the device list against step 1's baseline, and capture the post state for the
same reason step 1 captured the pre state — the certificate-level analysis needs bytes:

```bash
U=/mnt
cd "$U"
for v in PK KEK db dbx; do sudo cat /sys/firmware/efi/efivars/${v}-* > "post-${v}.efivar"; done
sha256sum post-*.efivar > post-efivars.sha256

{ ip -brief link; echo; lspci -nnk; echo; lsusb; echo
  boltctl list 2>/dev/null || echo "(boltctl absent)"; } > post-devices.txt 2>&1
diff -u pre-devices.txt post-devices.txt && echo "IDENTICAL — nothing stopped enumerating"
sudo dmesg | grep -iE 'secure boot|option rom|verification failed|denied' | tail -20
sync
```

A PCI entry that loses its `Kernel driver in use` line, or disappears from `lspci`
entirely, is the signature of an option ROM that no longer verifies. Without the step-1
baseline this check degrades to "everything present has a driver and nothing is
complaining", which does not distinguish *nothing was lost* from *something left before
anyone looked*.

- [ ] `db` size matches krytis's, so OEM defaults were replaced not merged
- [ ] `diff pre-devices.txt post-devices.txt` is empty, or every difference is explained
- [ ] Every device still initialises — no missing NIC, GPU, or add-in card

## 5. A Microsoft-signed binary still runs

The *only* real test of bundling the Microsoft CAs into `db.auth`; no offline
MS-signed binary is available to the VM path.

**Either a distro `shimx64.efi` or a Windows boot manager should run** — since #464
krytis enrols all five of Microsoft's `db` certificates, so both chains are covered:

| binary | chains to | in `db` |
|---|---|---|
| distro `shimx64.efi` | `Microsoft Windows UEFI Driver Publisher` → `Microsoft Corporation UEFI CA 2011` | yes |
| `bootmgfw.efi` (Windows 10/11) | `Microsoft Windows Production PCA 2011` | yes, since #464 |

**A refusal here is now a defect, not the documented state.** Before #464 a Windows
entry being refused was expected — we shipped two of five and Production PCA 2011 was
one of the omissions. That is fixed, so if a Microsoft-signed binary is refused, record
which CA signed it and treat it as a finding against `db.auth`, not as a known gap.
Confirm what you have before booting it, remembering that it is the *issuer* that has
to be in `db`, not the leaf:

```bash
sbverify --list bootx64.efi | grep -A1 subject     # the issuer CN is the answer
```

### Preparing that USB — formatting the first partition is not enough

If the stick previously had a hybrid ISO written to it, `mkfs.vfat` on partition 1
leaves the *original ESP* in place, and the firmware boots that, not your new
partition. A stick in exactly that state looked prepared and was not:

```
sda1  vfat  LABEL=MSTEST   PART_ENTRY_NAME=ISO9660   type ebd0a0a2…  <- basic data
sda2  vfat  LABEL=EFI      PART_ENTRY_NAME=Appended2 type c12a7328…  <- the real ESP
sda3        PART_ENTRY_NAME=Gap1                     type ebd0a0a2…
```

The freshly-formatted `sda1` is a **basic data** partition; `sda2` carries the ESP type
GUID and a whole `shim`+`grub` stack from the old image. Two ways that ruins step 5:
the binary actually executed is one you never verified, and `grubx64.efi` sitting
beside the shim means it proceeds into GRUB instead of producing the "Not Found" that
proves the signature was accepted.

Check with udev, which needs no privileges:

```bash
for p in /dev/sdX?; do
  udevadm info --query=property --name="$p" |
    grep -E 'ID_PART_ENTRY_(TYPE|NAME)|ID_FS_(TYPE|LABEL)'
done
```

Put the shim on the partition whose type is `c12a7328-f81f-11d2-ba4b-00a0c93ec93b`, as
the **only** file in `EFI/BOOT/`, and move anything already there aside rather than
deleting it:

```bash
mkdir -p /run/media/$USER/EFI/EFI/BOOT.orig
mv /run/media/$USER/EFI/EFI/BOOT/* /run/media/$USER/EFI/EFI/BOOT.orig/
cp shimx64.efi /run/media/$USER/EFI/EFI/BOOT/BOOTX64.EFI
sync
```

Or wipe the stick and create a single `ef00` partition, which removes the question
permanently — and is what to do if the stick ever had a hybrid ISO written to it:

```bash
D=/dev/sdX                                   # CONFIRM first; sda is not a stable name
sudo umount ${D}* 2>/dev/null; true
sudo wipefs -a "$D"                          # clears iso9660 + GPT + MBR signatures
printf 'label: gpt\ntype=uefi, name="MSTEST"\n' | sudo sfdisk "$D"
sudo partprobe "$D"
sudo mkfs.vfat -F32 -n MSTEST "${D}1"

# Populate without mounting — mtools writes straight to the partition:
sudo mcopy -i "${D}1" -s /path/to/EFI ::
sudo mdir -i "${D}1" ::/EFI/BOOT             # want BOOTX64 EFI <size>
```

`sfdisk`, not `sgdisk` — util-linux is already a dependency and `gdisk` may not be
installed. `type=uefi` is sfdisk's alias for `c12a7328-f81f-11d2-ba4b-00a0c93ec93b`;
omitting `size=` fills the device.

Confirm the result with **`sudo`** — see the note in step 2: unprivileged, `FSTYPE`
and `PARTTYPENAME` come back empty and a correctly prepared stick looks unformatted.
`udevadm info --query=property --name=/dev/sdX1` reads the udev database instead and
works without root, which is a useful cross-check when the two disagree.

Boot the second USB from the firmware boot menu, under enforcement.

- [ ] The shim loads
- [ ] A Windows entry, if the machine has one, also loads — record which CA signed it

**Expected success looks like a shim error.** A standalone shim verifies, starts, then
fails to find `grubx64.efi` — `Failed to open \EFI\BOOT\grubx64.efi - Not Found`. That
message means the signature was accepted, which is the whole question. Only
`Security Violation` / `Access Denied` *before* it is a failure of this step.

*Failure signature:* `Security Violation` on either binary contradicts `db` being 8895
bytes — re-check step 4 before believing it. If step 4 checked out and a Microsoft-signed
binary is still refused, that is a real finding: capture the issuer CN and file it
against `db.auth`, since all five of Microsoft's `db` CAs are supposed to be enrolled.

## 6. A revoked binary is refused

The other half: you need a binary that is Microsoft-signed, so `db` would trust it, but
whose Authenticode hash is in the shipped `dbx`. The dbx holds PE Authenticode hashes,
not file checksums, so confirm a candidate *before* trusting the result:

```bash
# on the desk, not the test machine
mise run dbx-check candidate.efi          # exit 0 = revoked, 1 = not, 2 = error
```

**The known-good candidate is CentOS 7.2's shim**, which still sits on the CentOS vault
(#534):

```bash
curl -fLO https://vault.centos.org/7.2.1511/os/x86_64/EFI/BOOT/BOOTX64.EFI
sha256sum BOOTX64.EFI   # 1e6d991a38fe71485597585f2a1f6424bae20a8610c23668398cacc72602fd90
mise run dbx-check BOOTX64.EFI
#  authenticode sha256  EB86FA1386FE6E4533B8B938DCC1250616D2F1C14C15E2FCF80834A161018A0A
#  signer cert          … CN=Microsoft Windows UEFI Driver Publisher
#  signer cert          … CN=Microsoft Corporation UEFI CA 2011
#  REVOKED              by image hash
```

It chains exactly like the Ubuntu shim that step 5 **loads**: `Microsoft Windows UEFI
Driver Publisher` → `Microsoft Corporation UEFI CA 2011`, which `db` trusts. A refusal
therefore has only one possible cause, the dbx entry. That makes it a better candidate
than a Windows `bootmgfw.efi`, whose 149 dbx entries carry no version to source against.

**Finding another candidate.** Microsoft's
[`dbx_info_msft_latest.json`](https://github.com/microsoft/secureboot_objects/blob/main/PreSignedObjects/DBX/dbx_info_msft_latest.json)
maps every revoked hash to a company, a filename and often a source. As of 2026-10 its
445 `images.x64` entries are exactly the hashes in `files/microsoft-uefi-certs/dbx.esl`.
Pick one that names something still downloadable, fetch it, and `dbx-check` it:

```bash
curl -fsSL https://raw.githubusercontent.com/microsoft/secureboot_objects/main/PreSignedObjects/DBX/dbx_info_msft_latest.json |
  jq -r '.images.x64[] | select("\(.filename) \(.description)" | test("rpm|iso|ubuntu"; "i")) |
         "\(.authenticodeHash[:12]) \(.companyName) \(.filename) \(.description)"'
```

**On the test machine, check the firmware's live `dbx` too.** That answers "will *this*
firmware refuse it" rather than "should it", and catches an enrollment that did not
write the dbx you think it did:

```bash
mise run dbx-check --dbx /sys/firmware/efi/efivars/dbx-d719b2cb-3d3a-4596-a3bc-dad00e67656f BOOTX64.EFI
```

Boot it from a USB stick as `/EFI/BOOT/BOOTX64.EFI` via the one-time boot menu, prepared
exactly as in § *Preparing that USB* above. Never copy it to the internal ESP.

- [ ] The revoked binary is **refused** under enforcement

*Expected:* `Security Violation` / `Access Denied`, or the firmware drops straight back
to its boot menu. *Failure signature:* `Failed to open \EFI\BOOT\grubx64.efi - Not Found`.
That is the same line step 5 treats as success, and here it means the shim *ran*, so the
dbx entry was not enforced.

If you cannot run it, record that as untested rather than passed.

## 7. FIDO2 LUKS unlock under a sealed UKI

Needs the LUKS install from step 2. The root volume's FIDO2 path is verified statically —
`elements/core/initramfs.bst` asserts `libfido2.so.1`, the LUKS2 token plugin and
`krytis-fido2-root-unlock.service` are all in the initrd at build time — but the unlock
itself never has been on hardware.

**Check the image first — this step was impossible until #476.** `libfido2.so.1` was
missing from every initrd we built (dracut cannot see a `dlopen`), so FIDO2 unlock
silently fell back to a passphrase on every machine. Confirm the image you installed
actually carries it, or this step tests nothing:

```bash
# On the installed system — all must be present (the libexec wrapper since #1058):
lsinitrd /boot/EFI/Linux/*.efi 2>/dev/null |
  grep -e libfido2 -e libcryptsetup-token-systemd-fido2 \
       -e krytis-fido2-root-unlock -e 50-krytis-fido2-root -e systemd-ask-password ||
  echo "MISSING — image predates #476/#250, re-test with a newer sealed build"
```

```bash
mise fido2:enroll-luks     # then reboot
```

- [ ] Reboot unlocks with **no passphrase**: a key touch for a touch-only key, or a PIN
      prompt and then a touch for a key with a PIN set (#1058)
- [ ] With a PIN-set key, entering `-` at the PIN prompt falls through to the passphrase
      prompt, and so do two wrong PINs

`mise fido2:enroll-luks` keeps the PIN on a key that has one (`--fido2-with-client-pin`
defaults to `yes`). Images built before #1058 can't ask for it: their unit runs
`headless=yes` with no wrapper, so a PIN credential silently falls back to the passphrase.
On those images, test with a touch-only enrollment instead:

```bash
sudo systemd-cryptenroll --fido2-device=auto --fido2-with-client-pin=no /dev/<luks-partition>
```

See `docs/skills/fido2.md` § A PIN-requiring credential: the wrapper asks for the PIN itself.

*Failure signature:* a passphrase prompt has **two** possible causes, and they need
different fixes:

1. **A piece of the FIDO2 path is absent from the initrd** (#473, #250) —
   `systemd-cryptsetup` `dlopen`s `libfido2.so.1`, fails, and falls through to a
   passphrase. `cryptsetup.c` returns `EAGAIN` and clears the FIDO2 args, so the
   fallback is silent by design. The same silence applies to a missing LUKS2 token
   plugin, and to a missing `krytis-fido2-root-unlock.service` /
   `50-krytis-fido2-root.conf` pair. Check with the command above *before* suspecting
   anything else; `elements/core/initramfs.bst` asserts all four at build time, so this
   is impossible on images built after #476.
2. **No FIDO2 token is enrolled in the header on this machine** — `mise fido2:enroll-luks`
   writes it per-machine; it is not something the image can ship.

Do **not** diagnose this from `/proc/cmdline`. `rd.luks.options=fido2-device=auto`
(`files/bootc-config/30-fido2-luks.toml`) is baked into the frozen cmdline, but
`systemd-gpt-auto-generator` builds the root volume's own option string and ignores that
karg entirely — measured on hardware, where the boot log showed only
`No valid TPM2 token data found` with the karg present throughout (#250). Its presence
proves nothing about root unlock; the karg is there for non-root LUKS volumes that reach
`/etc/crypttab`. Read the boot journal for an actual FIDO2 attempt instead
(`journalctl -b -u krytis-fido2-root-unlock.service`). See `docs/skills/fido2.md`
§ `gpt-auto-generator` owns the root's crypt options, and only ever adds TPM2.

## 8. Upgrade and rollback, still enforcing

```bash
bootc upgrade && systemctl reboot
bootctl status | grep -i 'secure boot'     # still enabled (user)
systemctl is-system-running                # running, not degraded
bootc rollback && systemctl reboot
```

- [ ] Upgrade boots enforcing and healthy
- [ ] Rollback boots enforcing and healthy

The upgraded image must be *newer than the installed one* or `bootc` reports no update
and this proves nothing — check `bootc status` before and after.

## 9. If the machine will not boot

Re-enter firmware setup, use the vendor's "Clear Secure Boot keys" / "Restore factory
keys". That returns the firmware to Setup Mode, from which you can re-enrol or leave
Secure Boot off. Nothing in this procedure writes anything that survives that reset.

## Reporting

Paste into the release issue — an unrecorded pass is indistinguishable from an
untested item, which is how #438 stayed invisible for months:

```
machine:        <vendor/model, firmware version>
ISO sha256:     <from step 0>
payload:        <image digest>
step 3 prompt:  <verbatim menu text; asked / did not ask>
step 4 sizes:   PK … KEK … db … dbx …   (before: …)
step 5 MS bin:  <what you booted> → loaded / refused
step 6 revoked: <binary> → refused / could not source
step 7 FIDO2:   touch-unlock / passphrase / not in scope
step 8:         upgrade … rollback …
devices lost:   <none, or which>
```
