# Build krytis-prompter on Krytis (#2215)

**Goal** — Run the native Rust checks and graphical live check on a Krytis host using its shipped libraries. Keep the existing runtime split and D-Bus exceptions intact.

At 924e6f5c on x86_64, cached artifact sizes suggest 11.99 MiB for 1,503 selected files and symlinks, 71.39 MiB for complete provider devel splits and 154.22 MiB for the direct dependency approach. These are uncompressed estimates. The first 12.32 MiB count included 11 regular .so files from Cairo tracing and GLib tests. Restricting .so to symlinks removed them. The updated probe passed with original symlinks and host runtime targets staged separately. The actual image must prove that original links work.

## 1. Capture the failure

- [x] Extend mise/tasks/devel-exceptions-check inside its existing image harness. Preserve the D-Bus checks. Run pkg-config --exists and --cflags --libs for gtk4 gtk4-layer-shell-0 gcr-4 together. Parse every -lNAME from the dynamic --libs output. Require libNAME.so in the image linker search paths and verify each symlink resolves inside the image. Report the missing flag and path. Private static archives such as sysprof-capture stay excluded.
- [x] Compile the following with gcc and the returned flags after the source. Run headlessly and check all three results. Run mise run devel-exceptions-check --image <baseline-tag> against a recorded main image. Confirm it fails on missing GUI metadata.

```c
#define GCR_API_SUBJECT_TO_CHANGE
#include <gtk/gtk.h>
#include <gtk4-layer-shell.h>
#include <gcr/gcr.h>
int main(void) {
    return !(gtk_get_major_version() == 4 &&
             gtk_layer_get_major_version() >= 1 &&
             gcr_certificate_get_type() != 0);
}
```

- [x] Add ./mise/tasks/devel-exceptions-check after swap-audit in mise/tasks/build so each image build catches dependency drift. Update the task description and build gate list in docs/skills/mise.md. Verify a missing private provider causes the check to fail.

## 2. Package only the selected paths

- [x] Create one core filter under elements/dev/prompter/ per provider below. Use the provider basename, a single build dependency, include [devel], include-orphans false and no runtime dependencies. Check for collisions before naming. The existing GCC closure supplies zlib. The 53 modules include private requirements. Set PKG_CONFIG_LIBDIR to the staged multiarch and shared pkgconfig directories and unset PKG_CONFIG_PATH. Run `pkg-config --static --solution gtk4 gtk4-layer-shell-0 gcr-4`, drop virtual:world and map each module to its source artifact. Check each root with --print-requires and --print-requires-private. The pinned gtk4.pc has no private entries for epoxy or xkbcommon. Despite GDK_RENDERING_VULKAN, gcc -H on the probe shows GTK Vulkan wrappers without vulkan/vulkan.h. Recheck on bumps. Use ordinary dynamic flags for linking.

The selection script saves about 59 MiB over shipping whole provider splits at the cost of maintaining the path rules.

| Provider | Required pkg-config modules |
| --- | --- |
| `desktop/gtk4-layer-shell.bst` | gtk4-layer-shell-0 |
| `freedesktop-sdk.bst:bootstrap/pcre2.bst` | libpcre2-8 |
| `freedesktop-sdk.bst:components/brotli.bst` | libbrotlidec libbrotlicommon |
| `freedesktop-sdk.bst:components/expat.bst` | expat |
| `freedesktop-sdk.bst:components/fontconfig.bst` | fontconfig |
| `freedesktop-sdk.bst:components/freetype.bst` | freetype2 |
| `freedesktop-sdk.bst:components/fribidi.bst` | fribidi |
| `freedesktop-sdk.bst:components/graphite2.bst` | graphite2 |
| `freedesktop-sdk.bst:components/harfbuzz.bst` | harfbuzz-gobject harfbuzz |
| `freedesktop-sdk.bst:components/libdatrie.bst` | datrie-0.2 |
| `freedesktop-sdk.bst:components/libeconf.bst` | libeconf |
| `freedesktop-sdk.bst:components/libffi.bst` | libffi |
| `freedesktop-sdk.bst:components/libpng.bst` | libpng |
| `freedesktop-sdk.bst:components/libseccomp.bst` | libseccomp |
| `freedesktop-sdk.bst:components/libthai.bst` | libthai |
| `freedesktop-sdk.bst:components/p11-kit.bst` | p11-kit-1 |
| `freedesktop-sdk.bst:components/pixman.bst` | pixman-1 |
| `freedesktop-sdk.bst:components/shared-mime-info.bst` | shared-mime-info |
| `freedesktop-sdk.bst:components/util-linux-libs.bst` | mount blkid |
| `freedesktop-sdk.bst:components/vulkan-icd-loader.bst` | vulkan |
| `freedesktop-sdk.bst:components/wayland.bst` | wayland-client |
| `freedesktop-sdk.bst:components/xorg-lib-x11.bst` | x11 |
| `freedesktop-sdk.bst:components/xorg-lib-xau.bst` | xau |
| `freedesktop-sdk.bst:components/xorg-lib-xcb.bst` | xcb-render xcb-shm xcb |
| `freedesktop-sdk.bst:components/xorg-lib-xext.bst` | xext |
| `freedesktop-sdk.bst:components/xorg-lib-xrender.bst` | xrender |
| `freedesktop-sdk.bst:components/xorg-proto-xorgproto.bst` | xextproto renderproto kbproto xproto |
| `gnome-build-meta.bst:sdk/cairo.bst` | cairo-gobject cairo |
| `gnome-build-meta.bst:sdk/gcr.bst` | gcr-4 gck-2 |
| `gnome-build-meta.bst:sdk/gdk-pixbuf.bst` | gdk-pixbuf-2.0 |
| `gnome-build-meta.bst:sdk/glib.bst` | gio-2.0 gmodule-no-export-2.0 gobject-2.0 glib-2.0 |
| `gnome-build-meta.bst:sdk/graphene.bst` | graphene-gobject-1.0 graphene-1.0 |
| `gnome-build-meta.bst:sdk/gtk.bst` | gtk4 |
| `gnome-build-meta.bst:sdk/libglycin.bst` | glycin-2 |
| `gnome-build-meta.bst:sdk/pango.bst` | pangocairo pangoft2 pango |
| `gnome-build-meta.bst:sdk/sysprof-minimal.bst` | sysprof-capture-4 |

- [x] Create elements/dev/prompter-devel.bst as a core script. Stage runtime-gnu and freedesktop-sdk.bst:components/findutils.bst at / and the 36 filters at /input via dependency config.location. Copy only files and symlinks under usr/include and the glib-2.0 and graphene-1.0 include directories under the multiarch libdir, plus .pc files in the libdir and share pkgconfig directories and unversioned .so symlinks in the libdir from /input into %{install-root}. Use relative paths from /input, find -exec with cp -a --parents and batched arguments. Never follow symlinks. A broad include glob also matches 21 Graphene debug source paths. No runtime dependencies.
- [x] Build dev/prompter-devel.bst. Check bst show --deps run lists only itself. Inspect the checked-out artifact and compare the complete output against the path predicate. Fail on any extra path, including GIR, demos, installed tests, archives or versioned libraries. Record counts and logical bytes. Check gtk4.pc, glibconfig.h, graphene-1.0/include/graphene-config.h and the libpng.pc symlink explicitly.
- [x] Add only dev/prompter-devel.bst to elements/oci/krytis/filesystem.bst build-depends. Regenerate the inventory with mise run image-inventory, describe dev/prompter-devel.bst in docs/design/image-inventory.md and run mise run image-inventory --check. Update docs/skills/bst.md with the selection, private dependencies, refresh procedure and size evidence. Run mise run docs-links and mise run build-changed --dry-run. Commit the probe, elements and skill together.

## 3. Verify and hand off

- [ ] Run `mise run heavy-lock -- sh -c "mise run build && podman tag localhost/krytis:latest localhost/krytis:gh2215"`. Use localhost/krytis:gh2215 for the candidate. Compare /usr file paths and logical bytes to the published baseline verified against the base commit (build that revision if unavailable). Explain every extra path or overlap. Run mise run devel-exceptions-check --image <candidate-tag>. Check for broken symlinks in added paths and resolve failures before proceeding.
- [ ] On a disposable graphical Krytis VM booted from the candidate, verify the image identity and check out starlit-os/krytis-apps origin/main. In krytis-prompter run pkg-config --exists gtk4 gtk4-layer-shell-0 gcr-4, mise run lint ::: test and mise run live-check without --container. Record both SHAs and results. Keep #2215 open if any host check is pending.
- [ ] In a separate krytis-apps change update krytis-prompter/mise/tasks/live-check and the prompter UI skill (ui.md) for native support. Preserve explicit container fallback on older hosts. Retest both paths. Record verification in this plan and move it to docs/plans/done/ in the implementation PR.

## Verification record

- On melog the baseline image 26.08.202612180530 failed on all three pkg-config
  roots. Removing wayland-client.pc from a separate staging tree also failed
  pkg-config through gtk4-layer-shell-0's private dependency.
- All 36 filters and the script built from 924e6f5c with these changes.
  The checkout matched the selection exactly at 1,503 paths and 12,570,361
  logical bytes. The runtime dependency list contained only the script.
  The C checks passed with that checkout copied into a disposable container
  based on the older image.
- With the checkout staged as a pkg-config sysroot on melog and runtime
  targets supplied by the host, krytis-apps 4cdd878 passed lint and five
  headless tests using /usr/bin/pkg-config. The native interactive test with
  the paired live-check change (4add5e5) passed the GTK round trip and idle
  exit. The fallback command routing was checked with a Podman stub.
  This exercise did not boot the candidate.
