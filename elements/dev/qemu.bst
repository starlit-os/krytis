kind: autotools

# QEMU: headless x86_64 system emulator for mise's boot-vm/boot-test tasks
# (native KVM+UEFI VM boot testing). Not the GNOME-facing GTK/SDL desktop
# virt machinery — this is CI-style headless testing tooling for krytis
# itself, hence elements/dev/ not elements/desktop/. See docs/skills/bst.md
# § Never install payload content under /opt for the related secure-boot
# testing context this unblocks.
#
# Deliberately does not depend on gnome-build-meta's qemu recipe (since
# gnome-build-meta eaa10b21: gnome-build-meta.bst:freedesktop-sdk-extra.bst:
# components/qemu.bst) — that build enables GTK+SDL+spice+virglrenderer
# +usbredir+smartcard+pipewire for an interactive desktop VM viewer, none of
# which mise's boot-test/boot-vm tasks use (`-nographic`, virtio-net user
# networking, a monitor socket). Building against freedesktop-sdk's own
# components directly avoids pulling that entire GUI stack into the image
# for a headless testing tool.
#
# Consequence, worth knowing before you reach for `mise run boot-vm`: with every
# display backend disabled above, `qemu-system-x86_64 -display help` on a krytis
# host reports only `none` and `dbus`. There is no window to type into, so
# interactive in-guest work (answering a VT prompt, driving a greeter) is NOT
# possible against this build — drive the console over the HMP monitor
# (`sendkey`, `screendump`) instead, or use real hardware. boot-vm used to
# hardcode `-display gtk` against this build and could therefore never run at
# all; it now negotiates. If interactive VM testing becomes a real requirement,
# adding `--enable-gtk` here (gtk3 is already in the image) is the change to
# make, and it reverses the deliberate decision above — so raise it rather than
# assuming. See docs/skills/bootc-vm.md § boot-vm is headless on a krytis host.
build-depends:
- freedesktop-sdk.bst:components/perl.bst          # configure/build scripts
- freedesktop-sdk.bst:components/python3.bst        # meson invoked via configure
- freedesktop-sdk.bst:public-stacks/buildsystem-make.bst
- freedesktop-sdk.bst:public-stacks/buildsystem-meson.bst

depends:
- freedesktop-sdk.bst:components/dtc.bst             # meson subproject check, unconditional on target-list
- freedesktop-sdk.bst:components/elfutils.bst        # libdw.so.1 is linked (#573)
- freedesktop-sdk.bst:components/glib.bst
- freedesktop-sdk.bst:components/libslirp.bst       # -netdev user (boot-test's SSH port-forward)
- freedesktop-sdk.bst:components/liburing.bst
- freedesktop-sdk.bst:components/pixman.bst
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst

variables:
  # The autotools plugin's default `MAKEFLAGS: -j%{max-jobs}` doesn't reach
  # QEMU's build: `make` just invokes `ninja -C build` as a single recipe,
  # and ninja doesn't participate in GNU make's jobserver protocol, so it
  # fell back to serial. Force it explicitly.
  make-args: -j$(nproc)

  targets: --target-list=x86_64-softmmu

  conf-local: >-
    --disable-werror
    --enable-system
    --disable-user
    --enable-kvm
    --enable-slirp
    --enable-linux-io-uring
    --disable-gtk
    --disable-sdl
    --disable-vnc
    --disable-spice
    --disable-curses
    --disable-usb-redir
    --disable-smartcard
    --disable-virglrenderer
    --disable-brlapi
    --audio-drv-list=

  # --exec-prefix --disable-static are not accepted
  conf-args: >-
    %{targets}
    --prefix="%{prefix}"
    --bindir="%{bindir}"
    --sbindir="%{sbindir}"
    --sysconfdir="%{sysconfdir}"
    --datadir="%{datadir}"
    --includedir="%{includedir}"
    --libdir="%{libdir}"
    --libexecdir="%{libexecdir}"
    --localstatedir="%{localstatedir}"
    --sharedstatedir="%{sharedstatedir}"
    --mandir="%{mandir}"
    --infodir="%{infodir}"
    --localstatedir=/
    --host=%{triplet}
    --build=%{triplet}
    %{conf-local}

config:
  install-commands:
    (>):
    # hppa-firmware*.img cause errors with freedesktop-sdk-stripper, same
    # exclusion gnome-build-meta's former core-deps/qemu.bst applied. We don't even
    # build the hppa target, but the shared firmware blobs still land here.
    - rm -f '%{install-root}'/usr/share/qemu/hppa-firmware*.img

sources:
- kind: tar
  # Held to the 10.x series (mise/tasks/qemu-update's glob), not the newest
  # release: QEMU 11.x's configure/meson step requires the `qemu.qmp` PyPI
  # package for QAPI codegen and tries to fetch it over the network, which
  # fails in BST's offline build sandbox ("Could not provide build dependency
  # 'qemu.qmp==0.0.5'"). 10.x predates the qemu.qmp requirement. Revisit once
  # freedesktop-sdk ships a python3-qemu-qmp component (none exists as of
  # this writing).
  url: qemu:qemu-10.2.4.tar.xz
  ref: 821b545b92f165e57dddccac5077d76d4d436a226595b8813ad59306bbfd0746
