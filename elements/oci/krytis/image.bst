kind: script

build-depends:
  - freedesktop-sdk.bst:components/fakecap.bst
  - freedesktop-sdk.bst:components/glib.bst
  - freedesktop-sdk.bst:components/fontconfig.bst
  - freedesktop-sdk.bst:vm/prepare-image.bst
  - oci/krytis/init-scripts.bst
  - oci/krytis/metadata-dump.bst
  - filename: oci/krytis/filesystem.bst
    config:
      location: /layer
  - filename: oci/os-release.bst
    config:
      location: /layer

environment:
  LD_PRELOAD: /usr/libexec/fakecap/fakecap.so
  FAKECAP_DB: /fakecap

variables:
  sysroot-seed: 042dab3d-c024-448b-a70e-927daef22a59
  # The artifact is the fixed-up root filesystem itself, not an OCI layout
  # (#2078). load-image turns it into localhost/krytis-input with
  # scripts/oci-assemble.py, which re-applies the metadata the last command
  # below records. Staging filesystem.bst at the install root also lets the
  # CAS reuse every file this script leaves untouched.
  install-root: /layer

config:
  commands:
    - mkdir /fakecap

    - |
      prepare-image.sh \
         --sysroot /layer \
         --initscripts /initial_scripts \
         --seed "%{sysroot-seed}" \
         --noroot --noboot >/dev/null

    - systemd-sysusers --root /layer

    - |
      # Use our issue file from core/os-release.bst, not the fdsdk default
      rm /layer/usr/share/factory/etc/issue
      cp /layer/etc/issue /layer/usr/share/factory/etc/issue

    - |
      # Remove pam factory files that conflict with our PAM config
      rm -f /layer/usr/share/factory/etc/pam.d/other
      rm -f /layer/usr/share/factory/etc/pam.d/system-auth

    - |
      # Prevent users from changing their login shell — see
      # https://tim.siosm.fr/blog/2023/12/22/dont-change-defaut-login-shell/
      rm /layer/usr/bin/chsh

    - |
      # glibc ships a Makefile into /var/db for regenerating database files;
      # it has no runtime purpose and bootc flags non-dir files in /var.
      rm -f /layer/var/db/Makefile

    - |
      # gst-plugins-rs's spotify plugin (spotifyaudiosrc) is the only path to
      # rustls-webpki 0.102.8 in its vendored workspace (#500, .grype.yaml
      # Class 2). No host element uses it, and Flatpaks load their runtime's
      # GStreamer, never this one. Plain `rm`, no -f, so the build fails if
      # fdsdk stops shipping or moves the plugin: then drop this command and
      # the 0.102.8 ignore together.
      rm /layer%{libdir}/gstreamer-1.0/libgstspotify.so

    - |
      # Installed test suites (#1866): gnome-desktop (-Dinstalled_tests=true
      # in overrides/gnome-desktop.bst, kept to match upstream's element),
      # fwupd and rtkit ship ~8 MB of tests under these two directories.
      # Nothing runs them on a user's machine. Plain `rm -r`, no -f, so the
      # build fails if they stop shipping and this command can go; the find
      # fails it if a suite turns up under another prefix.
      rm -r /layer/usr/libexec/installed-tests /layer/usr/share/installed-tests
      found=$(find /layer -name installed-tests)
      if [ -n "$found" ]; then
        echo "installed-tests still in the image (#1866):" >&2
        echo "$found" >&2
        exit 1
      fi

    - glib-compile-schemas /layer/usr/share/glib-2.0/schemas

    - |
      # Rebuild the shared library linker cache for the sysroot.
      # Mesa installs libgbm, libEGL, and DRI drivers under
      # %{libdir}/GL/default/lib — a non-standard path that ldconfig
      # does not search by default. Without this, any binary linking
      # against mesa libs (umbriel, noctalia-greeter, etc.) fails
      # at runtime with "cannot open shared object file". The same
      # applies to config/codecs-extra-ldconfig.bst, which drops an
      # /etc/ld.so.conf.d entry for codecs-extra's H.264-enabled ffmpeg.
      #
      # Two glibc -r quirks make the obvious invocation a silent no-op
      # (see docs/skills/bst.md § ldconfig -r):
      #
      #   1. ldconfig only keeps opt_chroot set when the real chroot()
      #      syscall fails — which it does in the unprivileged BST
      #      sandbox. So every path, including -f, is resolved INSIDE
      #      /layer. The old `-f /layer/etc/ld.so.conf` therefore looked
      #      for /layer/layer/etc/ld.so.conf, missed, and exited 0 with a
      #      cache holding only the default trusted dirs.
      #   2. With opt_chroot set, parse_conf_include() rejects a relative
      #      `include` pattern outright. fdsdk's /etc/ld.so.conf ships
      #      `include ld.so.conf.d/*.conf`, so pointing -f at it fails
      #      with "need absolute file name for configuration file".
      #
      # Hence a build-only config carrying the absolute include. The
      # shipped /etc/ld.so.conf is left untouched (it is correct for the
      # unchrooted ldconfig that runs on a booted system).
      printf 'include /etc/ld.so.conf.d/*.conf\n' > /layer/etc/ld.so.conf.build
      ldconfig -r /layer -f /etc/ld.so.conf.build
      rm /layer/etc/ld.so.conf.build

    - |
      # Bake fontconfig cache into image so fc-list and font selectors work
      # on first boot without requiring manual fc-cache.
      # FONTCONFIG_SYSROOT makes fc-cache read /layer/etc/fonts/fonts.conf,
      # scan /layer/usr/share/fonts/, and write to /layer/usr/lib/fontconfig/cache/.
      # Running here (not in stack.bst integration commands) ensures all font
      # files are present in the assembled sysroot before the cache is built.
      FONTCONFIG_SYSROOT=/layer fc-cache -f

    - |
      # Last, after every command that can change a mode, owner or
      # capability: record what the BuildStream CAS will drop (setuid bits,
      # 0400 /etc/shadow, newuidmap's security.capability) into
      # /layer/.krytis-oci-metadata.jsonl. fakecap (LD_PRELOAD above) answers
      # the xattr reads for capabilities the initial scripts set. load-image's
      # scripts/oci-assemble.py re-applies it and drops the file (#2078).
      # The image config's architecture comes from here too, as it did for
      # build-oci.
      %{libexecdir}/krytis/oci-metadata-dump --architecture "%{go-arch}" /layer
