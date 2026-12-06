# #1823 live installer prototype (not for merge)

The code behind the #1823 investigation, kept on this branch so the port (#1939: #1940,
#1941, #1942, #1945) has something to start from. It isn't built or tested by CI, and
this branch isn't meant to be merged. The decision and the comparison with fisherman are
in `docs/design/live-installer.md` on `main`.

## What's here

- `live-iso/`: projectbluefin/dakota's `files/live-iso/` at commit `3ca251c` (MIT,
  `live-iso/LICENSE.dakota`) with the Krytis changes from #1823 steps 3–7, plus
  `live-iso/installer/krytis/` (the step 5 account app, its root helper, polkit rule and
  `.desktop` file).
- `krytis-vs-dakota-3ca251c.diff`: the changes to Dakota's own files, as `diff -ruN`
  against that commit (the new `installer/krytis/` files aren't in it):
  - `build.py`: zram's compressor modules in the live hook, live masks for Krytis units,
    greetd autologin for the live user, the sealed UKI check and `.origin` (`boot_type = uki`);
  - `initrd/sprout`: loads those modules before `zram`;
  - `check-seed.py`: `SEED_UNUSED_WARN_ONLY=1` for btrfs-progs 7.1;
  - `installer/daemon.py`: greetd autologin removal, kernel argument filtering, the
    sealed finish (`_finish_sealed`) and the step 7 encryption (passphrase key,
    FIDO2 enrollment, opt-in TPM);
  - `installer/disks.py`: `Encrypt=key-file` unless the TPM is chosen.
- `harness/`: the scripts that drove the VM tests. They assume a scratch directory at
  `/var/tmp/1823` with the OCI layouts in `image/` and `image-sealed/`, and a build
  container `localhost/krytis:gh1823-tools` (the Krytis image).
  - `installer-tree.sh`: Dakota's `elements/iso/installer.bst` commands, run in that container;
  - `rebuild.sh <n>`: waits for an idle machine, runs `build.py`, adds a serial console to
    the live entry and boots (`IMAGE=image-sealed REF=ghcr.io/starlit-os/krytis:sealed`
    for the sealed ISO);
  - `boot.sh` / `boot-installed.sh`: QEMU for the live ISO and for the installed disk
    (Secure Boot state built with `virt-fw-vars`; `SB=off`, `MOK=no` switches; the
    serial-autologin credential needs `dropin.b64`, see `docs/skills/bootc-vm.md` §
    An interactive root shell on a sealed install with no account yet);
  - `drive-install.txt`: typed into the live session's serial shell; a stand-in `dbus`
    module and `/tmp/drive.py`, which calls the service's `_prepare()` and `_move()`
    directly (`ENC`, `PASS`, `FIDO2`, `PIN`, `TPM2` environment variables);
  - `ser.py` (serial console), `keys.py` (QEMU monitor keys and screendump),
    `find-layer.py` (extract paths from an OCI layout), `pe.py` (UKI sections and boot digest).

Results of each step are in the #1823 comments.
