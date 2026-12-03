# Cage 0.3.0 — wlroots kiosk compositor, used by noctalia-greeter-session.
# Upstream moved from sr.ht/Hjdskes/cage to cage-kiosk/cage (GitHub) as of
# 2026-04-11. Use the cage-kiosk org URL.
kind: meson

build-depends:
- freedesktop-sdk.bst:public-stacks/buildsystem-meson.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:components/wayland.bst
- freedesktop-sdk.bst:components/wayland-protocols.bst
- freedesktop-sdk.bst:extensions/mesa/mesa.bst
- freedesktop-sdk.bst:extensions/mesa/libdrm.bst
# mesa-headers.bst: since desktop/wlroots.bst enables the gles2 renderer, its
# wlroots-0.20.pc carries `Requires.private: … egl, gbm, glesv2 …`, and
# pkg-config refuses to resolve wlroots-0.20 at all when those .pc files are
# missing. Without this, meson's `dependency('wlroots-0.20', fallback: …)`
# silently falls through to the wlroots subproject wrap and dies with
# "Attempted to resolve subproject without subprojects directory present".
# gbm.pc comes from mesa's GL/default split via prepend-mesa-env below.
- freedesktop-sdk.bst:components/mesa-headers.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-gnu.bst
- freedesktop-sdk.bst:components/wayland.bst
- freedesktop-sdk.bst:components/libxkbcommon.bst
# No runtime mesa: cage links nothing from it, and wlroots (which links libgbm)
# brings it (#573; bst.md § Don't hardcode `mesa.bst` as a runtime dep for apps).
- desktop/wlroots.bst

variables:
  mesa-gl-dir: '%{libdir}/GL/default/lib'
  prepend-mesa-env: |
    export PKG_CONFIG_PATH="%{mesa-gl-dir}/pkgconfig:${PKG_CONFIG_PATH:-}"; export LIBRARY_PATH="%{mesa-gl-dir}:${LIBRARY_PATH:-}"; export LD_LIBRARY_PATH="%{mesa-gl-dir}:${LD_LIBRARY_PATH:-}"
  meson: '%{prepend-mesa-env}; meson setup %{conf-root} %{build-dir} %{meson-args}'
  meson-build: '%{prepend-mesa-env}; ninja -v -j ${JOBS} -C %{build-dir}'
  meson-install: '%{prepend-mesa-env}; env DESTDIR="%{install-root}" meson install -C %{build-dir} --no-rebuild'
  meson-local: >-
    -Dman-pages=disabled

sources:
- kind: tar
  url: github_files:cage-kiosk/cage/releases/download/v0.3.1/cage-0.3.1.tar.gz
  ref: edafc173b6f56a3e1564933e272a54aaa9fe158d330e6a415d57b44ab880fe2b
