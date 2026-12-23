kind: manual

public:
  bst:
    overlap-whitelist:
      - /etc/os-release
      - /etc/system-release
      - /etc/issue
      - /usr/lib/os-release
      - /usr/lib/system-release

build-depends:
  - core/os-release.bst
  - freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ""

config:
  install-commands:
    - |
      install -Dm0644 %{indep-libdir}/os-release -t %{install-root}%{indep-libdir}
      install -Dm0644 %{indep-libdir}/system-release -t %{install-root}%{indep-libdir}
      install -Dm0644 %{sysconfdir}/issue -t %{install-root}%{sysconfdir}

    - |
      mkdir -p %{install-root}%{sysconfdir}/
      ln -sf ../usr/lib/os-release %{install-root}%{sysconfdir}/os-release
      ln -sf ../usr/lib/system-release %{install-root}%{sysconfdir}/system-release
