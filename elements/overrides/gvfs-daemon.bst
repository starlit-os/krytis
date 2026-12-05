kind: filter

# Mirrors gnome-build-meta's core/gvfs-daemon.bst for #1865.
# Follow the junction pin and verify changes with mise run gtk3-mirror-check.

build-depends:
- gnome-build-meta.bst:sdk-deps/gvfs.bst

runtime-depends:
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
- gnome-build-meta.bst:sdk/gvfs-client.bst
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
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst

variables:
  project_licensedir: "%{licensedir}/gnome"

config:
  exclude:
  - gvfs-client

public:
  bst:
    overlap-whitelist:
    - "%{project_licensedir}/gvfs"
    - "%{project_licensedir}/gvfs/**"
