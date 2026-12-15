# System-wide lid policy for the greeter, console and desktop (#1783).
kind: manual

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    install -Dm644 90-krytis-lid-unplug-suspend.rules -t "%{install-root}%{indep-libdir}/udev/rules.d"
    install -Dm644 krytis-lid-unplug-suspend.service -t "%{install-root}%{indep-libdir}/systemd/system"
    install -Dm755 lid-unplug-resume -t "%{install-root}%{indep-libdir}/systemd/system-sleep"
    install -Dm755 lid-unplug-suspend.sh -t "%{install-root}/usr/libexec/krytis"

sources:
- kind: local
  path: files/lid-unplug-suspend
