# initrd-keymap.bst: the disk's start-up prompt in the user's keyboard layout (#1989).
#
# The initrd is sealed in the signed UKI and the same on every machine, so it has no
# /etc/vconsole.conf and its prompts were US on every install. systemd-stub copies
# loader/credentials/*.cred from the ESP to /.extra/global_credentials/ in the initrd.
# The live installer puts the chosen layout there as krytis.vconsole.cred, and this
# unit turns it into the initrd's /etc/vconsole.conf before anything reads it.
#
# Why not systemd's own vconsole.keymap credential: only systemd-vconsole-setup reads
# it. It sets the console, but Plymouth draws the prompt and has its own XKB layout,
# from /etc/vconsole.conf or the (signed) command line (plymouth 26.134.222,
# ply-device-manager.c parse_vconsole_conf()).
#
# Why the file is plain text and not an encrypted credential: with Secure Boot on and a
# TPM, systemd only accepts one encrypted to that TPM. A cleared TPM or a new mainboard
# would then turn the prompt back to US, just when the passphrase is needed. The file
# holds no secret, and the script lets nothing but checked keyboard settings through.
# PID 1 also imports it, as an "untrusted credential" no unit asks for.
#
# Both files and the sysinit.target.wants link have to be in the INITRD:
# core/initramfs.bst names them in install_items.
kind: manual

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'

  install-commands:
  - |
    units="%{install-root}%{indep-libdir}/systemd/system"
    install -Dm644 -t "$units" krytis-initrd-keymap.service
    mkdir -p "$units/sysinit.target.wants"
    ln -s ../krytis-initrd-keymap.service "$units/sysinit.target.wants/"
    install -Dm755 -t "%{install-root}%{libexecdir}" krytis-initrd-keymap
  - "%{install-extra}"

sources:
- kind: local
  path: files/initrd-keymap
