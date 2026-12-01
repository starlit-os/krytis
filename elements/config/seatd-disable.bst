# Disables seatd.service, which freedesktop-sdk's components/libseat.bst
# ships since 26.08.5.
#
# Up to fdsdk 26.08.4, libseat was built with -Dserver=disabled, so there was
# no seatd. 26.08.5 builds the server and installs contrib/systemd/seatd.service
# ([Install] WantedBy=multi-user.target) without a preset; fdsdk enables it
# only for its own VM images (vm/config/seatd.bst). No krytis preset named it,
# so `systemctl preset-all` enabled it (docs/skills/bootc-vm.md § A systemd unit
# that no preset rule matches is enabled). Its ExecStart is `seatd -g seat`,
# krytis has no `seat` group, so it failed and restarted until systemd gave up,
# and the boot-test VM came up `degraded`.
#
# krytis doesn't need seatd: wlroots (for Umbriel) and greetd get their seat
# from logind, through libseat's -Dlibseat-logind=systemd backend.
#
# A `disable` preset, not a mask in /etc like config/sysupdate-timer-mask.bst:
# no installed machine has ever had seatd, so there's no locally re-created
# wants symlink for a mask to defeat, and seatd stays available to anyone who
# creates the group and enables it. boot-test asserts it ships disabled.
#
# Removal condition: krytis starts using seatd (it would then need the `seat`
# group and an `enable` rule instead).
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
    install -Dm644 /dev/null "%{install-root}%{indep-libdir}/systemd/system-preset/80-krytis-seatd.preset"
    printf 'disable seatd.service\n' > "%{install-root}%{indep-libdir}/systemd/system-preset/80-krytis-seatd.preset"
