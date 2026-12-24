# Swap: zram0 first (half of RAM, zstd), then a disk swapfile at
# /var/swap/swapfile (half of RAM) at a lower priority. zswap is off (#510).
#
# Two earlier stacks failed on melog. zram0 with the kernel's default-on zswap in
# front and nothing behind it filled up on 2026-11-21, and the kernel OOM killer
# fired three times. Its replacement, zswap in front of the swapfile, wrote 12.5
# GiB/day to the NVMe against a 10 GiB/day cap (2026-11-25 to 2026-12-24). Here the
# swapfile is written only once zram0 is full. The data and the decisions are in
# #510 and docs/skills/swap-tuning.md.
#
#   bootc/kargs.d/50-zswap.toml   zswap off: the kernel default is on, and it would
#                                 stack on zram0
#   systemd/zram-generator.conf   zram0: ram / 2, zstd, priority 100. The generator
#                                 is freedesktop-sdk-extra's (stacks/base-initramfs)
#   sysctl.d/60-krytis-swap.conf  vm.swappiness=100, vm.page-cluster=0, pinned
#   krytis-swapfile-init(.service) creates the swapfile on first boot, in its own
#                                 btrfs subvolume (NOCOW), or skips if /var is
#                                 too small or can't hold one
#   var-swap-swapfile.swap        activates it at priority 10, wired through a static
#                                 swap.target.wants symlink so existing installs
#                                 pick it up on upgrade
#   sleep.conf.d/50-krytis-no-hibernate.conf
#                                 hibernation, hybrid sleep and suspend-then-
#                                 hibernate off (#1751): the swapfile would
#                                 otherwise make them reachable, untested, and
#                                 UPower's critical-battery Sleep() would use
#                                 suspend-then-hibernate
#
# /var/swap is created at runtime: bootc lints against /var content in the image.
# mise run swap-audit (the last gate of mise run build) checks all of the above
# in the built image, and fails if anything else overrides it.

kind: manual

sources:
- kind: local
  path: files/swap

build-depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  strip-binaries: ''

config:
  strip-commands:
  - ':'

  install-commands:
  - install -Dm644 -t "%{install-root}%{indep-libdir}/bootc/kargs.d" 50-zswap.toml
  - install -Dm644 -t "%{install-root}%{indep-libdir}/systemd" zram-generator.conf
  - install -Dm644 -t "%{install-root}%{indep-libdir}/sysctl.d" 60-krytis-swap.conf
  - install -Dm644 -t "%{install-root}%{indep-libdir}/systemd/sleep.conf.d" 50-krytis-no-hibernate.conf
  - install -Dm755 -t "%{install-root}/usr/libexec" krytis-swapfile-init
  - |
    install -Dm644 -t "%{install-root}%{indep-libdir}/systemd/system" \
      krytis-swapfile-init.service var-swap-swapfile.swap
    install -d "%{install-root}%{indep-libdir}/systemd/system/swap.target.wants"
    ln -s ../var-swap-swapfile.swap \
      "%{install-root}%{indep-libdir}/systemd/system/swap.target.wants/var-swap-swapfile.swap"
