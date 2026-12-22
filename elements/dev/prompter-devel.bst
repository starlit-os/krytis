kind: script

# Isolate the providers from the tools. The provider filters have no runtime
# dependencies, so unrelated headers from the SDK cannot enter the selection.
build-depends:
  - freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
  - freedesktop-sdk.bst:components/findutils.bst
  - filename: dev/prompter/gtk4-layer-shell.bst
    config: {location: /input}
  - filename: dev/prompter/pcre2.bst
    config: {location: /input}
  - filename: dev/prompter/brotli.bst
    config: {location: /input}
  - filename: dev/prompter/expat.bst
    config: {location: /input}
  - filename: dev/prompter/fontconfig.bst
    config: {location: /input}
  - filename: dev/prompter/freetype.bst
    config: {location: /input}
  - filename: dev/prompter/fribidi.bst
    config: {location: /input}
  - filename: dev/prompter/graphite2.bst
    config: {location: /input}
  - filename: dev/prompter/harfbuzz.bst
    config: {location: /input}
  - filename: dev/prompter/libdatrie.bst
    config: {location: /input}
  - filename: dev/prompter/libeconf.bst
    config: {location: /input}
  - filename: dev/prompter/libffi.bst
    config: {location: /input}
  - filename: dev/prompter/libpng.bst
    config: {location: /input}
  - filename: dev/prompter/libseccomp.bst
    config: {location: /input}
  - filename: dev/prompter/libthai.bst
    config: {location: /input}
  - filename: dev/prompter/p11-kit.bst
    config: {location: /input}
  - filename: dev/prompter/pixman.bst
    config: {location: /input}
  - filename: dev/prompter/shared-mime-info.bst
    config: {location: /input}
  - filename: dev/prompter/util-linux-libs.bst
    config: {location: /input}
  - filename: dev/prompter/vulkan-icd-loader.bst
    config: {location: /input}
  - filename: dev/prompter/wayland.bst
    config: {location: /input}
  - filename: dev/prompter/xorg-lib-x11.bst
    config: {location: /input}
  - filename: dev/prompter/xorg-lib-xau.bst
    config: {location: /input}
  - filename: dev/prompter/xorg-lib-xcb.bst
    config: {location: /input}
  - filename: dev/prompter/xorg-lib-xext.bst
    config: {location: /input}
  - filename: dev/prompter/xorg-lib-xrender.bst
    config: {location: /input}
  - filename: dev/prompter/xorg-proto-xorgproto.bst
    config: {location: /input}
  - filename: dev/prompter/cairo.bst
    config: {location: /input}
  - filename: dev/prompter/gcr.bst
    config: {location: /input}
  - filename: dev/prompter/gdk-pixbuf.bst
    config: {location: /input}
  - filename: dev/prompter/glib.bst
    config: {location: /input}
  - filename: dev/prompter/graphene.bst
    config: {location: /input}
  - filename: dev/prompter/gtk.bst
    config: {location: /input}
  - filename: dev/prompter/libglycin.bst
    config: {location: /input}
  - filename: dev/prompter/pango.bst
    config: {location: /input}
  - filename: dev/prompter/sysprof-minimal.bst
    config: {location: /input}

config:
  commands:
  # Some devel splits include demos, installed tests and GIR data. Only .so
  # symlinks are linker inputs here. Regular .so files include test plugins.
  - |
    set -eu
    cd /input
    lib=usr/lib/x86_64-linux-gnu
    find usr \( -type f -o -type l \) \( \
      -path 'usr/include/*' -o \
      -path "$lib/glib-2.0/include/*" -o \
      -path "$lib/graphene-1.0/include/*" -o \
      -path "$lib/pkgconfig/*.pc" -o \
      -path 'usr/share/pkgconfig/*.pc' -o \
      \( -type l -path "$lib/*.so" \) \
    \) -exec cp -a --parents -t %{install-root} {} +
