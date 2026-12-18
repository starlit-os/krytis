kind: manual

sources:
- kind: local
  path: files/bootc-config

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  install-commands:
  - install -Dm644 -t "%{install-root}%{indep-libdir}/ostree/" prepare-root.conf
  - install -Dm644 -t "%{install-root}%{indep-libdir}/tmpfiles.d" 10-bootc.conf
  - install -Dm644 -t "%{install-root}%{indep-libdir}/bootc/kargs.d" 10-root-rw.toml
  - install -Dm644 -t "%{install-root}%{indep-libdir}/bootc/kargs.d" 20-plymouth.toml
  - install -Dm644 -t "%{install-root}%{indep-libdir}/bootc/kargs.d" 30-fido2-luks.toml
  - install -Dm644 -t "%{install-root}%{indep-libdir}/bootc/kargs.d" 40-btrfs-compress.toml
  - install -Dm644 -t "%{install-root}%{indep-libdir}/bootc/kargs.d" 50-root-device-timeout.toml
  - "%{install-extra}"
