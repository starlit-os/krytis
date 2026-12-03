# noctalia-greeter — Quickshell-style login greeter for greetd.
# Upstream noctalia-dev/noctalia-greeter. Releases tagged v*; the `ref:` below
# is the authoritative statement of which one is pinned -- do not restate it
# here. git_repo + track: v* lets bst source track follow tags.
#
# The greeter runs inside Cage (kiosk wlroots compositor) via the
# noctalia-greeter-session wrapper script that greetd calls.
# gbm.pc and libdrm.pc live in mesa's non-standard GL/default path;
# the prepend-mesa-env pattern handles PKG_CONFIG_PATH for all three
# meson stages.
kind: meson

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-meson.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:components/wayland.bst
- freedesktop-sdk.bst:components/wayland-protocols.bst
- freedesktop-sdk.bst:components/scdoc.bst
- freedesktop-sdk.bst:extensions/mesa/mesa.bst
- freedesktop-sdk.bst:extensions/mesa/libdrm.bst
# mesa-headers.bst: desktop/wlroots.bst enables the gles2 renderer, so
# wlroots-0.20.pc now has `Requires.private: … egl, gbm, glesv2 …` and
# pkg-config cannot resolve wlroots-0.20 without those .pc files present
# (see desktop/cage.bst for the failure mode). Side effect: upstream's
# `dependency('egl', required: false)` / `dependency('glesv2', required: false)`
# now succeed instead of falling back to libepoxy, so the greeter compositor
# links libEGL.so.1/libGLESv2.so.2 directly — both already ship via
# extensions/mesa/mesa.bst -> components/libglvnd.bst. The greeter still
# renders with pixman: elements/config/greetd-config.bst pins WLR_RENDERER.
- freedesktop-sdk.bst:components/mesa-headers.bst
# stb and nlohmann-json are genuinely header-only (no .so in either
# artifact), so compile-time only — same call as in desktop/noctalia.bst.
# Required by upstream meson.build:43 and :60 as of v1.1.0 (#412).
- desktop/stb.bst
- desktop/nlohmann-json.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/wayland.bst
- freedesktop-sdk.bst:components/wayland-protocols.bst
- freedesktop-sdk.bst:components/cairo.bst
- freedesktop-sdk.bst:components/pango.bst
- freedesktop-sdk.bst:components/freetype.bst
- freedesktop-sdk.bst:components/fontconfig.bst
- freedesktop-sdk.bst:components/libwebp.bst
# libjxl: JPEG XL wallpaper decoding. Upstream meson.build:66-67 requires
# both libjxl and libjxl_threads as of v1.7.0; fdsdk's libjxl.bst ships
# them as shared libraries (and both .pc files), so `depends`, not
# `build-depends`.
- freedesktop-sdk.bst:components/libjxl.bst
- freedesktop-sdk.bst:components/libxkbcommon.bst
- freedesktop-sdk.bst:components/librsvg.bst
- freedesktop-sdk.bst:components/glib.bst
# No libepoxy: it is upstream's fallback when egl/glesv2 aren't found, and
# mesa-headers.bst above makes them found (see that comment; #573).
# tomlplusplus: fdsdk builds it as a shared library (libtomlplusplus.so.3),
# so it goes in `depends`, not `build-depends` — same call as in
# desktop/noctalia.bst. Required by upstream meson.build:42 as of v1.1.0;
# #400's ref bump landed without it and broke `mise build` on main (#412).
- freedesktop-sdk.bst:components/tomlplusplus.bst
- gnome-build-meta.bst:sdk/librsvg.bst
# libEGL.so.1/libGLESv2.so.2 (see the mesa-headers.bst comment above). No
# runtime mesa: the greeter links nothing from it, and wlroots brings it (#573).
- freedesktop-sdk.bst:components/libglvnd.bst
- desktop/wlroots.bst

variables:
  mesa-gl-dir: '%{libdir}/GL/default/lib'
  prepend-mesa-env: |
    export PKG_CONFIG_PATH="%{mesa-gl-dir}/pkgconfig:${PKG_CONFIG_PATH:-}"; export LIBRARY_PATH="%{mesa-gl-dir}:${LIBRARY_PATH:-}"; export LD_LIBRARY_PATH="%{mesa-gl-dir}:${LD_LIBRARY_PATH:-}"
  meson: '%{prepend-mesa-env}; meson setup %{conf-root} %{build-dir} %{meson-args}'
  meson-build: '%{prepend-mesa-env}; ninja -v -j ${JOBS} -C %{build-dir}'
  meson-install: '%{prepend-mesa-env}; env DESTDIR="%{install-root}" meson install -C %{build-dir} --no-rebuild'

sources:
- kind: git_repo
  url: github:noctalia-dev/noctalia-greeter.git
  track: v*
  exclude:
  - '*rc*'
  - '*alpha*'
  - '*beta*'
  ref: v1.7.1-0-g2726e75375d95d5458d021f76c330ab14f6a5d03

# Hides the one-entry session picker once Umbriel is the only session (#1588).
# Carried: docs/design/carried-patches.md.
- kind: patch
  path: patches/noctalia-greeter/hide-single-session-selector.patch
