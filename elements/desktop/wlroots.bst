# wlroots 0.20.2 — Wayland compositor library.
# Pinned to 0.20.x: noctalia-greeter's meson.build uses
# dependency('wlroots-0.20'), an exact-match pcname, not >=0.20.
# wlroots 0.21+ would require a source edit in noctalia-greeter.
#
# All transitive C sub-deps are in fdsdk — libseat, libinput, libdrm,
# pixman, libdisplay-info, wayland, wayland-protocols, xcb-util-*.
# hwdata: build-depends only (needed for DRM backend configure; overlaps pciutils at runtime).
# Source: https://gitlab.freedesktop.org/wlroots/wlroots/-/archive/0.20.2/wlroots-0.20.2.tar.gz
kind: meson

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-meson.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:components/wayland.bst
- freedesktop-sdk.bst:components/wayland-protocols.bst
# mesa libdrm.pc lives in %{libdir}/GL/default/lib/pkgconfig, not the default
# pkgconfig path. Must depend on extensions/mesa/libdrm.bst DIRECTLY in
# addition to mesa.bst — the .pc file is in libdrm's runtime split, which
# bst only stages when libdrm.bst is explicitly in the dep graph.
# Without this, meson falls through to the subprojects/libdrm.wrap
# fallback and fails (no network in the sandbox).
- freedesktop-sdk.bst:extensions/mesa/mesa.bst
- freedesktop-sdk.bst:extensions/mesa/libdrm.bst
- freedesktop-sdk.bst:components/libxkbcommon.bst
# hwdata.pc is required by wlroots' DRM backend at configure time, but
# gnome-build-meta:core-deps/hwdata.bst overlaps pciutils (in base-system)
# at runtime. Build-depends only keeps it out of the final image staging.
- gnome-build-meta.bst:core-deps/hwdata.bst
# Vulkan renderer: vulkan-headers for Vulkan API, glslang to compile GLSL
# shaders to SPIR-V at build time. vulkan-icd-loader provides libvulkan.so
# for linking; it is also a runtime dep (wlroots Vulkan backend dlopen's it).
- freedesktop-sdk.bst:components/vulkan-headers.bst
- freedesktop-sdk.bst:components/vulkan-icd-loader.bst
- freedesktop-sdk.bst:components/glslang.bst
# mesa-headers.bst regenerates egl.pc/glesv2.pc/gl.pc (+ EGL/GLES2/KHR headers)
# at the standard %{libdir}/pkgconfig, which fdsdk's mesa deliberately does not
# ship (components/libglvnd.bst rm's them). Required for -Drenderers=gles2:
# wlroots' GLES2 renderer does a plain dependency('egl')/dependency('glesv2').
# libEGL.so.1/libGLESv2.so.2 themselves come from components/libglvnd.bst,
# already a runtime dep of extensions/mesa/mesa.bst below.
- freedesktop-sdk.bst:components/mesa-headers.bst
# xwayland.pc gates wlroots' whole Xwayland feature: xwayland/meson.build does
# dependency('xwayland', required: get_option('xwayland')) and subdir_done()s
# on a miss, before it even looks at the xcb libs below. Without this build-dep
# -Dxwayland=auto compiled Xwayland out silently (WLR_HAS_XWAYLAND=0) until
# desktop/umbriel.bst started refusing to configure against it (#1040). The
# Xwayland binary itself ships through stacks/desktop.bst; wlroots bakes the
# path from xwayland.pc and execs it lazily on the first X11 client.
- freedesktop-sdk.bst:components/xwayland.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/wayland.bst
- freedesktop-sdk.bst:components/wayland-protocols.bst
- freedesktop-sdk.bst:components/libinput.bst
# libxkbcommon.so.0 is linked, so `depends` as well as `build-depends` (#573).
# xcb-util-image and xcb-util-keysyms were dropped then: wlroots 0.20's
# xwayland/meson.build asks for neither.
- freedesktop-sdk.bst:components/libxkbcommon.bst
- freedesktop-sdk.bst:components/libseat.bst
- freedesktop-sdk.bst:components/libdrm.bst
- freedesktop-sdk.bst:components/pixman.bst
# Use fdsdk's libdisplay-info — gnome-build-meta also ships it and the two
# overlap, so using gnome-build-meta's copy would produce a non-whitelisted
# overlap at oci/krytis/runtime.bst. fdsdk's is 0.4.0 since the 0.3.0 hold
# (overrides/libdisplay-info.bst, which only niri needed, #305) went with
# niri (#1567). Same story for hwdata: pciutils (in base-system)
# ships pci.ids which overlaps gnome-build-meta:core-deps/hwdata.bst.
- freedesktop-sdk.bst:components/libdisplay-info.bst
- freedesktop-sdk.bst:components/xorg-lib-xcb.bst
- freedesktop-sdk.bst:components/xcb-util-wm.bst
- freedesktop-sdk.bst:components/xcb-util-renderutil.bst
- freedesktop-sdk.bst:extensions/mesa/mesa.bst
- freedesktop-sdk.bst:components/vulkan-icd-loader.bst

variables:
  # Mesa installs under %{libdir}/GL/default — a non-standard prefix.
  # bst runs each meson stage (configure, build, install) in a separate
  # sh -c, so env exports must be prepended to every stage variable.
  mesa-gl-dir: '%{libdir}/GL/default/lib'
  prepend-mesa-env: |
    export PKG_CONFIG_PATH="%{mesa-gl-dir}/pkgconfig:${PKG_CONFIG_PATH:-}"; export LIBRARY_PATH="%{mesa-gl-dir}:${LIBRARY_PATH:-}"; export LD_LIBRARY_PATH="%{mesa-gl-dir}:${LD_LIBRARY_PATH:-}"
  meson: '%{prepend-mesa-env}; meson setup %{conf-root} %{build-dir} %{meson-args}'
  meson-build: '%{prepend-mesa-env}; ninja -v -j ${JOBS} -C %{build-dir}'
  meson-install: '%{prepend-mesa-env}; env DESTDIR="%{install-root}" meson install -C %{build-dir} --no-rebuild'
  # Valid options for wlroots 0.20.1 (from meson.options):
  # examples, backends (drm/libinput/x11/auto), xwayland, xcb-errors,
  # renderers, allocators, session, color-management, libliftoff.
  # NOT valid: -Dtests (removed since 0.18), -Dlibcap-ng (hard dep),
  # -Dbackends=wayland (wayland is not a wlroots backend choice).
  # Vulkan renderer requires vulkan-headers + vulkan-icd-loader + glslang
  # (glslang compiles GLSL shaders to SPIR-V at build time). Default build
  # omits vulkan — must be listed explicitly in -Drenderers.
  # pixman is NOT a valid -Drenderers value in 0.20.1 (allowed: auto, gles2,
  # vulkan) — pixman renderer is always compiled in unconditionally.
  # gles2 is required by desktop/umbriel.bst: umbrielfx (its SceneFX fork) is a
  # GLES2-only renderer that includes <wlr/render/egl.h>, and wlroots'
  # include/meson.build drops render/egl.h + render/gles2.h from install_subdir
  # unless the gles2-renderer feature is on. Enabling it needs mesa-headers.bst
  # above — under -Drenderers=auto gles2 was silently skipped because egl.pc is
  # not in the sandbox pkgconfig path. This does not change what the greeter
  # renders with: elements/config/greetd-config.bst pins WLR_RENDERER=pixman on
  # the session command.
  # xwayland=enabled, not auto: desktop/umbriel.bst hard-requires
  # WLR_HAS_XWAYLAND (#1040), and auto hid the missing xwayland.pc for the
  # element's whole life. Its xcb libs add no element: xcb-composite/-res are
  # in xorg-lib-xcb and xcb-ewmh/-icccm in xcb-util-wm, both already in
  # depends above. cage picks it up via wlroots' have_xwayland
  # pkg-config variable and gains a lazy X socket; nothing starts Xwayland
  # until an X11 client connects.
  meson-local: >-
    -Dexamples=false
    -Dbackends=libinput,drm,x11
    -Drenderers=gles2,vulkan
    -Dxwayland=enabled

sources:
- kind: tar
  url: freedesktop_files:wlroots/wlroots/-/archive/0.20.2/wlroots-0.20.2.tar.gz
  ref: 972c7ac44b17828f4702bfae7cd8347346a3fb5b2c1076cfa2c3fcedac5ec343
