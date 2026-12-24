# Change your disk passphrase if the installer left a copy behind

**Who this affects:** machines installed from the krytis live ISO, with a TPM 2.0, where
the installer's TPM switch on the encryption page was left on (its default on TPM
hardware). Installs made with `bootc install`, installs on machines without a TPM 2.0, and
installs where the switch was turned off are not affected. (#1280)

## What happened

With the TPM switch on, the installer saved your disk passphrase to a file so a first-boot
service could set up TPM unlock. On krytis that service never runs, so nothing deleted
the file. It sat on the root partition, readable by root, at
`/sysroot/etc/fisherman/tpm2-enroll.key`.

Your disk was never decrypted by it: the file is inside the encrypted volume. But it is a
plain-text copy of a passphrase you chose, and any snapshot or backup of the root
partition taken since the install has it too.

## Check

```shell
sudo test -e /sysroot/etc/fisherman/tpm2-enroll.key && echo "still present" || echo "not present"
```

## Fix

If the file is still present, delete it. The root partition is mounted read-only, so this
makes it writable for that one command only:

```shell
sudo unshare --mount sh -c 'mount -o remount,bind,rw /sysroot && rm /sysroot/etc/fisherman/tpm2-enroll.key'
```

Images from October 2026 until fisherman was retired (#1947) deleted it at boot, through
`krytis-fisherman-cleanup.service`, so "not present" doesn't prove your machine never had it.
If you installed with the TPM switch on, change the passphrase in any case.

Deleting the file is not enough on its own: btrfs keeps the old blocks until they are
reused, and snapshots or backups keep their copy. **Change the passphrase** so every copy is
worthless:

```shell
lsblk -o NAME,FSTYPE,MOUNTPOINTS          # the crypto_LUKS partition, usually nvme0n1p2 or sda2
sudo cryptsetup luksChangeKey /dev/<that partition>
```

It asks for the current passphrase, then the new one twice. FIDO2 and any other enrolled
keyslots are untouched. If you reused the old passphrase anywhere else, change it there
too.
