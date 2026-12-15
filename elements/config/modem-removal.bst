kind: stack

# Removes cellular (WWAN) modem support from the image (#2128). krytis's only
# laptop, adora (ThinkPad T14 Gen 4), shipped without a WWAN module, so the
# eSIM work in #1083 had no hardware to run on and the owner dropped cellular
# support. Nothing here installs files: the integration commands below delete
# what other elements staged.
#
# How it gets in: gnome-build-meta.bst:core-deps/NetworkManager.bst (declared
# in stacks/base-system.bst) runtime-depends on freedesktop-sdk's
# components/modemmanager.bst, which pulls in libmbim, libqmi and
# libqrtr-glib, and on core-deps/mobile-broadband-provider-info.bst. Mirroring
# NetworkManager and building it with -Dmodem_manager=false would rebuild it
# in krytis's scope and bring a drift check, an update-path entry and an
# inventory row. Instead, delete the modem-only files at compose time, the
# same way config/file-manager-default.bst drops Nautilus's FileManager1
# activation file (docs/skills/desktop.md § Two activation files for one
# D-Bus name). Integration commands run when oci/krytis/runtime.bst composes
# the stack, and the compose drops every file they remove. That is before
# oci/krytis/image.bst runs the presets, so no multi-user.target.wants or
# dbus-org.freedesktop.ModemManager1.service link is made for the unit.
#
# Kept on purpose:
# - libmm-glib and its ModemManager-1.0 typelib. NetworkManager's
#   libnm-wwan.so links libmm-glib, and libnm-device-plugin-bluetooth.so links
#   libnm-wwan.so (Bluetooth DUN). Deleting either breaks Bluetooth
#   networking. Only the WWAN device plugin goes.
# - modemmanager's license directory, for the same libmm-glib.
# - ppp (gnome-build-meta.bst:freedesktop-sdk-extra.bst:components/ppp.bst):
#   NetworkManager's ppp plugin also serves PPPoE.
#
# Plain `rm`, not `rm -f`, so a file an upstream bump renames fails the build
# here instead of quietly coming back. A glob that matches nothing stays
# literal and fails the same way.

depends:
- gnome-build-meta.bst:core-deps/NetworkManager.bst
- gnome-build-meta.bst:core-deps/mobile-broadband-provider-info.bst
- freedesktop-sdk.bst:components/modemmanager.bst
- freedesktop-sdk.bst:components/libmbim.bst
- freedesktop-sdk.bst:components/libqmi.bst
- freedesktop-sdk.bst:components/libqrtr-glib.bst

public:
  bst:
    integration-commands:
    # ModemManager: daemon, CLI, plugins, unit, D-Bus activation and policy,
    # polkit action, udev port-type rules, FCC-unlock and helper scripts.
    - rm "%{bindir}/ModemManager" "%{bindir}/mmcli"
    - rm -r "%{libdir}/ModemManager" "%{datadir}/ModemManager"
    - rm "%{indep-libdir}/systemd/system/ModemManager.service"
    - rm "%{datadir}/dbus-1/system-services/org.freedesktop.ModemManager1.service"
    - rm "%{sysconfdir}/dbus-1/system.d/org.freedesktop.ModemManager1.conf"
    - rm "%{datadir}"/dbus-1/interfaces/org.freedesktop.ModemManager1.*xml
    - rm "%{datadir}/polkit-1/actions/org.freedesktop.ModemManager1.policy"
    - rm "%{indep-libdir}"/udev/rules.d/77-mm-*.rules "%{indep-libdir}/udev/rules.d/80-mm-candidate.rules"
    - rm "%{datadir}/icons/hicolor/22x22/apps/ModemManager.png"
    - rm "%{datadir}"/locale/*/LC_MESSAGES/ModemManager.mo
    - rm "%{mandir}/man1/mmcli.1" "%{mandir}/man8/ModemManager.8" "%{datadir}/bash-completion/completions/mmcli"
    # libmbim, libqmi, libqrtr-glib: only ModemManager, lpac and their own
    # tools link them.
    - rm "%{bindir}/mbimcli" "%{bindir}/mbim-network" "%{libexecdir}/mbim-proxy"
    - rm "%{bindir}/qmicli" "%{bindir}/qmi-firmware-update" "%{bindir}/qmi-network" "%{libexecdir}/qmi-proxy"
    - rm "%{libdir}"/libmbim-glib.so.* "%{libdir}"/libqmi-glib.so.* "%{libdir}"/libqrtr-glib.so.*
    - rm "%{libdir}/girepository-1.0/Mbim-1.0.typelib" "%{libdir}/girepository-1.0/Qmi-1.0.typelib" "%{libdir}/girepository-1.0/Qrtr-1.0.typelib"
    - rm "%{mandir}/man1/mbimcli.1" "%{mandir}/man1/mbim-network.1" "%{mandir}/man1/qmicli.1" "%{mandir}/man1/qmi-firmware-update.1" "%{mandir}/man1/qmi-network.1"
    - rm "%{datadir}/bash-completion/completions/mbimcli" "%{datadir}/bash-completion/completions/qmicli"
    - rm -r "%{datadir}/licenses/freedesktop-sdk/libmbim" "%{datadir}/licenses/freedesktop-sdk/libqmi" "%{datadir}/licenses/freedesktop-sdk/libqrtr-glib"
    # NetworkManager's WWAN device plugin, and the carrier database only its
    # mobile-broadband setup reads.
    - rm "%{libdir}"/NetworkManager/*/libnm-device-plugin-wwan.so
    - rm -r "%{datadir}/mobile-broadband-provider-info" "%{datadir}/licenses/gnome/mobile-broadband-provider-info"
