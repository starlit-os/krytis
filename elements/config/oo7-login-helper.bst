kind: manual

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

config:
  strip-commands:
  - ':'
  install-commands:
  - |
    # krytis#806: pam_oo7.so auto_start spawns the transient oo7-daemon-login
    # helper from the same PAM session stack that starts oo7-daemon.service,
    # one module after pam_systemd.so. Before upstream b54f8e7 (oo7#615), the
    # daemon read the helper's socket once at startup; if it won the race, the
    # login secret was dropped with no error logged on either side.
    #
    # b54f8e7 retries asynchronously for 500 ms. Keep this drop-in as an
    # independent ordering guarantee: it waits before the daemon starts, so a
    # future retry regression cannot silently restore the race. The two 500 ms
    # budgets stack only when no helper is coming, such as a manual
    # `systemctl --user restart oo7-daemon`; nothing blocks on this unit.
    install -dm755 \
      "%{install-root}%{indep-libdir}/systemd/user/oo7-daemon.service.d"
    cat > "%{install-root}%{indep-libdir}/systemd/user/oo7-daemon.service.d/10-krytis-login-helper-wait.conf" <<'EOF'
    [Service]
    ExecStartPre=/usr/bin/sh -c 'i=0; while [ ! -S %t/oo7-daemon-login.sock ] && [ $i -lt 50 ]; do sleep 0.01; i=$((i+1)); done; exit 0'
    EOF
