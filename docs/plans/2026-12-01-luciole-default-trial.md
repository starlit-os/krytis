# Trial Luciole as Krytis’s default file manager

Implementation and graphical testing are tracked in [Krytis #1845](https://github.com/starlit-os/krytis/issues/1845).

Use a test image and a fresh Umbriel login. Keep both file managers installed. Put the default changes and their check expectations in a single revertible commit. This plan reads “revert the override” as undoing the packaging change that kept Luciole from taking “Open Folder” and “Show in Folder” requests. Folder launching, item reveal, and Open/Save dialogs have separate entry points.

## Changes for the test image

Implemented on branch `1845-trial-luciole-as-default`. The MIME default and the Nautilus activation-file deletion live in `elements/config/file-manager-default.bst`. The deletion is a compose-time integration command, not a mirror of gnome-build-meta's `core/nautilus.bst` (`docs/skills/desktop.md` § Two activation files for one D-Bus name).

| Entry point | Change for Luciole | Rollback |
| --- | --- | --- |
| Folder MIME default | Ship an `[Default Applications]` entry in `/usr/share/applications/umbriel-mimeapps.list` with `inode/directory=dev.noctalia.luciole.desktop;org.gnome.Nautilus.desktop;`. Stage it through a Krytis config element in the desktop stack. Luciole’s desktop entry already declares `inode/directory`. Existing user and admin settings take precedence. | Remove the trial MIME defaults file or restore its prior entry. Restore any user overrides changed during the trial. |
| D-Bus folder and item reveal | Remove the install-time deletion of Luciole’s `dev.noctalia.luciole.FileManager1.service` in `elements/desktop/luciole.bst`. In the same commit, exclude Nautilus’s `/usr/share/dbus-1/services/org.freedesktop.FileManager1.service` in a Krytis packaging override for the GNOME Build Meta Nautilus element. Preserve its app-specific activation and desktop entry. | Restore Nautilus’s activation file and reinstate the install-time deletion of Luciole’s. |
| Portal Open/Save and folder picker | Add `org.freedesktop.impl.portal.FileChooser=luciole;gnome;` under `[preferred]` in `files/xdg-desktop-portal/umbriel-portals.conf`. Update the Umbriel FileChooser expectation in `mise/tasks/portal-routing-check`. Keep the existing routing for the other interfaces. | Remove the FileChooser entry and restore the check’s `gnome` expectation. |
| Umbriel’s Mod+E | Change the direct Nautilus launch in `files/umbriel/binds.toml` to `spawn luciole` so the shortcut follows the trial. Check for local keybind overrides. | Restore `spawn nautilus`. |

The MIME entry is Umbriel-scoped, as are the chooser and keybind changes. FileManager1 activation applies to any session using the trial image. See the [MIME Apps lookup order](https://specifications.freedesktop.org/mime-apps/latest-single/) and the [pinned Luciole desktop entry](https://github.com/noctalia-dev/luciole/blob/f321d906fef2cd6c904fd135671f50ab61c7e7b2/assets/desktop/dev.noctalia.luciole.desktop).

Krytis commit [e551c7c](https://github.com/starlit-os/krytis/commit/e551c7c55f282fa6f143fda49e83aa658e27d823) removed Luciole’s activation file because both packages advertised the same `Name=org.freedesktop.FileManager1`. Luciole’s file starts `luciole --file-manager-service`. The two-file swap is necessary for predictable **cold activation**. The first running process can still take the name. Luciole windows request it, and Nautilus also requests it at runtime. Start the initial validation with both apps closed and no owner. Then repeat with Nautilus launched first and with GNOME FileChooser forced for a separate test. If either can take the name and the trial needs Luciole to receive reveal calls while both apps run, disable Nautilus’s runtime FileManager1 claim in the same trial packaging override and retest. Check GNOME chooser fallback before accepting that patch. [Luciole’s pinned service implementation](https://github.com/noctalia-dev/luciole/blob/f321d906fef2cd6c904fd135671f50ab61c7e7b2/src/app/file_manager_service.cpp), [Nautilus’s FileManager1 implementation](https://github.com/GNOME/nautilus/blob/main/src/nautilus-freedesktop-dbus.c).

Krytis’s existing `default=umbriel;gnome;gtk;` already resolves FileChooser to GNOME and shadows the upstream Umbriel preference for Luciole. The explicit per-interface key selects Luciole and keeps GNOME as the next eligible backend when Luciole is unavailable at selection time. Test actual Open and Save requests because the routing check cannot show whether a selected backend answers successfully. [FileChooser portal interface](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.impl.portal.FileChooser.html).

A Flatpak browser’s “Show in Folder” can use the separate `org.freedesktop.portal.OpenURI.OpenDirectory` method. The portal tries FileManager1’s `ShowItems` and can fall back to opening the containing directory through OpenURI when the service is absent. Exercise this path independently of the chooser. [OpenDirectory API](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.OpenURI.html).

## Verify and roll back

1. Build the trial image with `mise run build` and boot-test it with `mise run boot-test`. Confirm the Umbriel FileChooser row in `mise run portal-routing-check` reads `luciole`.
2. In a fresh graphical test login, check which files advertise the bus name. Include any user activation overrides when diagnosing a mismatch. Issue the D-Bus calls before opening a file manager. Use a known file in place of `/etc/os-release` if needed.

   ```sh
   grep -lFx 'Name=org.freedesktop.FileManager1' /usr/share/dbus-1/services/*.service
   busctl --user call org.freedesktop.FileManager1 /org/freedesktop/FileManager1 \
     org.freedesktop.FileManager1 ShowItems ass 1 file:///etc/os-release ''
   busctl --user status org.freedesktop.FileManager1
   busctl --user call org.freedesktop.FileManager1 /org/freedesktop/FileManager1 \
     org.freedesktop.FileManager1 ShowFolders ass 1 file:///etc ''
   ```

   Expect one system activation file, a Luciole owner, the file selected by ShowItems, and the folder opened by ShowFolders. Repeat from a separate fresh login with Nautilus started first to test runtime ownership.

3. Check `gio mime inode/directory`, `xdg-open "$HOME"`, and Mod+E. In a Flatpak browser, download a test file and use “Show in Folder” to confirm it is selected. From a portal-using app, open a file, save a file, select a folder, and cancel a dialog. For a test account that already has overrides, record the effective and on-disk MIME and portal settings before changing them. For a local FileChooser smoke test, copy the full active Umbriel config to `${XDG_CONFIG_HOME:-$HOME/.config}/xdg-desktop-portal/umbriel-portals.conf` if no user file exists, add the trial key, and start a fresh session. Back up an existing user file before editing it. This smoke test covers only the chooser.
4. To return to Nautilus, revert the trial commit and boot the rebuilt image, or boot the pre-trial deployment. Restore the exact pre-test user config for any MIME, portal, or keybind overrides changed during testing, including removing files created solely for the test. Check whether a local edit under `/etc/xdg` survived deployment rollback. Start a fresh session and repeat the checks. Expect Nautilus cold activation, GNOME FileChooser, the original effective folder association, and the original Mod+E behavior. If the original GIO preference was already Luciole and the rollback decision is to make Nautilus explicit, set the test account’s `inode/directory` default to `org.gnome.Nautilus.desktop` and verify it with `gio mime inode/directory`.

## Investigation evidence

Checked `origin/main` at `8764985` and inspected the installed configuration on the current StarlitOS machine. GIO already reports `dev.noctalia.luciole.desktop` for directories, Nautilus is the only installed system FileManager1 activator, and the installed Umbriel portal routing has no explicit FileChooser key. These checks cover files and MIME resolution. Cold activation, chooser requests, and browser behavior still need the graphical-session trial above.
