kind: meson

# Mirrors gnome-build-meta's sdk-deps/gvfs.bst for #1865.
# Follow the junction pin and verify changes with mise run gtk3-mirror-check.

sources:
- kind: tar
  url: gnome_downloads:gvfs/1.62/gvfs-1.62.0.tar.xz
  ref: dd8e6c255fd3bed5eeb190b59027c88b38e63c1be0932ddce9cfeb48f3c43d0f
build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-meson.bst
- gnome-build-meta.bst:core-deps/libbluray.bst
- gnome-build-meta.bst:core-deps/libcdio-paranoia.bst
- gnome-build-meta.bst:core-deps/libimobiledevice.bst
- gnome-build-meta.bst:core-deps/libmtp.bst
- gnome-build-meta.bst:core-deps/libnfs.bst
- gnome-build-meta.bst:core-deps/libplist.bst
- gnome-build-meta.bst:core-deps/udisks2.bst
- gnome-build-meta.bst:sdk/gcr.bst
- gnome-build-meta.bst:sdk/glib.bst
- gnome-build-meta.bst:sdk/gsettings-desktop-schemas.bst
- gnome-build-meta.bst:sdk/libsecret.bst
- gnome-build-meta.bst:sdk/libsoup.bst
- gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/libgphoto2.bst
- gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/samba.bst
- freedesktop-sdk.bst:components/avahi.bst
- freedesktop-sdk.bst:components/dbus.bst
- freedesktop-sdk.bst:components/fuse3.bst
- freedesktop-sdk.bst:components/libarchive.bst
- freedesktop-sdk.bst:components/libgudev.bst
- freedesktop-sdk.bst:components/libusb.bst
- freedesktop-sdk.bst:components/openssh.bst
- freedesktop-sdk.bst:components/polkit.bst
- freedesktop-sdk.bst:components/systemd-libs.bst
- freedesktop-sdk.bst:components/systemd.bst
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  meson-global: >-
    --buildtype=plain
    --auto-features=enabled
    --wrap-mode=nodownload
  project_licensedir: "%{licensedir}/gnome"
  meson-local: >-
    -Dgoogle=false
    -Dgoa=false
    -Donedrive=false

public:
  bst:
    split-rules:
      gvfs-client:
      - '%{includedir}'
      - '%{includedir}/**'
      - '%{libdir}/gio/**'
      - '%{libdir}/gvfs/libgvfscommon.so'
      - '%{debugdir}%{libdir}/gio/**'
      - '%{debugdir}%{libdir}/gvfs/libgvfscommon.so.debug'
      - '%{debugdir}/dwz/**'
      - '%{sourcedir}/%{element-name}/common/**'
      - '%{sourcedir}/%{element-name}/client/**'
      gvfs-license:
      - '%{project_licensedir}'
      - '%{project_licensedir}/**'
