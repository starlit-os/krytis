#!/bin/sh
# Dakota's elements/iso/installer.bst build and install commands, run in a
# Krytis container instead of BuildStream (#1823 step 3 prototype).
set -eu
src=/w/live-iso/installer
tree=/w/installer-tree
rm -rf /w/installer-build "$tree"
cp -a "$src" /w/installer-build
cd /w/installer-build
glib-compile-resources --sourcedir=ui --target=org.gnome.Installer.gresource ui/gresources.xml
mkdir dconf.d
cp data/dconf-live.ini dconf.d/live
dconf compile dconf-user dconf.d

etc="$tree/etc" var="$tree/var"
install -Dm755 -t "$var/opt/dakota-installer" daemon.py cleanup.py ui/installer.py
install -Dm644 -t "$var/opt/dakota-installer" disks.py origin.py
install -Dm644 -t "$var/opt/dakota-installer" org.gnome.Installer.gresource
install -Dm644 -t "$etc/xdg/autostart" data/org.projectbluefin.Installer.desktop
install -Dm644 -t "$etc/dbus-1/system.d" data/org.gnome.Installer1.conf
install -Dm644 -t "$etc/systemd/system" data/dakota-installer.service data/dakota-live-cleanup.service
mkdir -p "$etc/systemd/system/multi-user.target.wants"
ln -s ../dakota-installer.service ../dakota-live-cleanup.service "$etc/systemd/system/multi-user.target.wants/"
install -Dm644 data/dakota-live.tmpfiles "$etc/tmpfiles.d/dakota-live.conf"
install -Dm644 data/accountsservice-live "$var/lib/AccountsService/users/live"
home="$var/home/live"
install -Dm644 dconf-user "$home/.config/dconf/user"
install -Dm644 -t "$home/.local/share/applications" data/org.projectbluefin.Installer.desktop
echo yes >"$home/.config/gnome-initial-setup-done"
mkdir -p "$home/.config/systemd/user"
for unit in oo7-daemon.service oo7-portal.service gnome-keyring-daemon.service \
            gnome-keyring-daemon.socket dbus-org.freedesktop.secrets.service; do
  ln -s /dev/null "$home/.config/systemd/user/$unit"
done
# Krytis (#1823 step 5): the account app, its root helper and polkit rule.
install -Dm755 -t "$var/opt/dakota-installer" krytis/account-setup.py krytis/krytis-account-finish
install -Dm644 -t "$etc/polkit-1/rules.d" krytis/50-krytis-live.rules
install -Dm644 -t "$home/.local/share/applications" krytis/dev.starlit.krytis.AccountSetup.desktop
(
  cd "$tree"
  find etc var \( -type f -o -type l \) ! -path 'var/home/live/*' -printf '/%p\n'
  echo /var/home/live
  echo /var/opt/dakota-installer
) >cleanup-paths.unsorted
LC_ALL=C sort cleanup-paths.unsorted >cleanup-paths
grep -qx /etc/systemd/system/dakota-installer.service cleanup-paths
install -Dm644 -t "$var/opt/dakota-installer" cleanup-paths
echo "installer tree: $(find "$tree" -type f | wc -l) files"
