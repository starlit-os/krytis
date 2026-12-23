#!/usr/bin/env python3

import os
import time


def wait_for_theme(seconds=5):
    """Krytis (#2160): wait for Noctalia to write the GTK 4 theme.

    GTK reads gtk.css once, when it opens the display, which importing Gtk already
    does. In a new session this window and Noctalia start together, and in the VM
    test the window was sometimes first and stayed unthemed. Noctalia writes gtk.css
    last. Without a theme (another desktop) the window opens after the wait."""
    config = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with open(os.path.join(config, 'gtk-4.0/gtk.css')) as f:
                if 'noctalia.css' in f.read():
                    return
        except OSError:
            pass
        time.sleep(0.1)


if __name__ == '__main__':
    wait_for_theme()

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GObject, Gio, GLib
import sys
import re
import shutil
import subprocess
import gettext
import locale

import strength

gettext.install('org.projectbluefin.Installer')
_ = gettext.gettext  # Krytis (#1941): explicit, for linters
locale.textdomain('org.projectbluefin.Installer')


gresource = Gio.Resource.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'org.projectbluefin.Installer.gresource'))
Gio.Resource._register(gresource)


def human_readable_size(size):
    for suffix in ["B", "KB", "MB", "GB", "TB"]:
        if size < 10 and suffix != "B":
            return f"{size:.1f}{suffix}"
        if size < 1024 or suffix == "TB":
            r = round(size)
            return f"{r}{suffix}"
        size /= 1024


BUS = 'org.gnome.Installer1'
# Long enough to read where the install goes next.
HAND_OVER_AFTER_SECONDS = 7
# The transient unit the daemon runs `flatpak preinstall` in, and where its
# outcome is left once systemd has forgotten the unit (daemon.py).
APPS_UNIT = 'dakota-flatpak-preinstall.service'
APPS_RESULT = '/run/dakota-installer/apps-result'


def apps_state():
    """Where the image's Flatpaks are: installing, done, failed or none.

    Asked of systemd and not of the daemon, which stops when the user
    closes the finished installer while the Flatpaks are still coming in.
    """
    r = subprocess.run(['systemctl', 'show', APPS_UNIT, '--property=LoadState', '--value'],
                       capture_output=True, text=True, check=False)
    if r.stdout.strip() == 'loaded':
        return 'installing'
    try:
        with open(APPS_RESULT) as f:
            result = f.read().strip()
    except OSError:
        return 'none'
    return 'done' if result == 'success' else 'failed'


def error_text(error):
    """What a failed call to the daemon says, without the D-Bus error name."""
    Gio.DBusError.strip_remote_error(error)
    return error.message or str(error)


class Installer:
    """The install daemon, which does everything that needs privileges.

    Krytis (#1941): a Gio.DBusProxy, not dbus-python, which Krytis doesn't
    ship. A failed call raises GLib.Error.
    """

    def __init__(self, on_finished, on_error, on_stopped):
        self._on_finished = on_finished
        self._on_error = on_error
        self._on_stopped = on_stopped
        # The proxy follows the name, so a daemon restarted after a failure
        # is called under its new address.
        self._installer = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
            None, BUS, '/org/gnome/Installer', BUS, None)
        self._installer.connect('g-signal', self._signal)
        self._installer.connect('notify::g-name-owner', self._owner_changed)
        self.on_progress = lambda step, fraction: None  # replaced by the status page
        self.encrypt = True
        self.secure_boot = True
        self.options = {}  # Krytis: passphrase, account, keymap, ... (Install's docstring)

    def _call(self, method, signature=None, args=()):
        params = GLib.Variant(signature, args) if signature else None
        reply = self._installer.call_sync(method, params, Gio.DBusCallFlags.NONE,
                                          -1, None)
        return reply.unpack() if reply is not None else ()

    def encryption_blocker(self):
        return self._call('GetEncryptionBlocker')[0]

    def encryption_options(self):
        """Whether there is a TPM 2.0, and the security keys plugged in."""
        tpm2, keys = self._call('GetEncryptionOptions')
        return tpm2, keys

    def disks(self):
        return [tuple(disk) for disk in self._call('GetDisks')[0]]

    def install(self, name, ident):
        options = {'encrypt': GLib.Variant('b', self.encrypt),
                   'secure-boot': GLib.Variant('b', self.secure_boot)}
        for key, value in self.options.items():
            options[key] = GLib.Variant('b' if isinstance(value, bool) else 's', value)
        self._call('Install', '(ssa{sv})', (name, ident, options))

    def secure_boot_state(self):
        return self._call('GetSecureBootState')

    def restart(self):
        self._call('Restart')

    def status(self):
        return self._call('GetStatus')

    def hand_over(self):
        self._call('HandOver')

    def acknowledge(self):
        self._call('Acknowledge')

    def _owner_changed(self, proxy, _pspec):
        if not proxy.get_name_owner():
            self._on_stopped()

    def _signal(self, proxy, sender, name, params):
        args = params.unpack()
        if name == 'Progress':
            self.on_progress(*args)
        elif name == 'InstallationFinished':
            self._on_finished()
        elif name == 'InstallationFailed':
            self._on_error(*args)


@Gtk.Template(resource_path="/org/projectbluefin/Installer/erase-disk.ui")
class EraseDiskAlertDialog(Adw.AlertDialog):
    """Asked before every install, with the disk named: it is about to be erased."""
    __gtype_name__ = "EraseDiskAlertDialog"

    def onResponse(self, source, result):
        if self.choose_finish(result) == "erase":
            self._app.start_install(self._row)

    def __init__(self, parent, app, row):
        super().__init__()
        self._app = app
        self._row = row
        body = _("Installing Krytis erases everything on {disk}.").format(disk=row.describe())
        if row.has_data():
            body = _("This disk contains data.") + " " + body
        if not app.installer.encrypt:
            body += " " + _("The new system will not be encrypted.")
        self.set_body(body)
        self.choose(parent, None, self.onResponse)


@Gtk.Template(resource_path="/org/projectbluefin/Installer/install-button.ui")
class InstallButton(Gtk.Button):
    __gtype_name__ = "InstallButton"

    @Gtk.Template.Callback()
    def doInstall(self, *args):
        # Krytis (#1942): "Continue" to the encryption, account and region pages.
        self._app.after_disk(self._selector.DiskList.get_selected_row())

    def __init__(self, app, selector):
        super().__init__()
        self._app = app
        self._selector = selector

@Gtk.Template(resource_path="/org/projectbluefin/Installer/install-or-live.ui")
class InstallOrLive(Adw.NavigationPage):
    __gtype_name__ = "InstallOrLive"

    StatusPage = Gtk.Template.Child()

    @Gtk.Template.Callback()
    def clicked_install(self, *args):
        self._on_install()

    @Gtk.Template.Callback()
    def clicked_try(self, *args):
        self._on_try()

    def __init__(self, on_try, on_install):
        super().__init__()
        self._on_try = on_try
        self._on_install = on_install

@Gtk.Template(resource_path="/org/projectbluefin/Installer/disk-selector.ui")
class DiskSelector(Adw.NavigationPage):
    __gtype_name__ = "DiskSelector"

    DiskList = Gtk.Template.Child()
    EncryptionRow = Gtk.Template.Child()
    SecureBootRow = Gtk.Template.Child()

@Gtk.Template(resource_path="/org/projectbluefin/Installer/status-display.ui")
class StatusDisplay(Adw.NavigationPage):
    __gtype_name__ = "StatusDisplay"

    StatusPage = Gtk.Template.Child()
    ProgressBox = Gtk.Template.Child()
    Progress = Gtk.Template.Child()
    StepLabel = Gtk.Template.Child()
    RecoveryKey = Gtk.Template.Child()
    RecoveryKeyDisplay = Gtk.Template.Child()
    CopyKey = Gtk.Template.Child()
    SecureBootNote = Gtk.Template.Child()
    SecureBootNoteRow = Gtk.Template.Child()
    AppsNote = Gtk.Template.Child()
    AppsRow = Gtk.Template.Child()
    AppsSpinner = Gtk.Template.Child()
    AppsIcon = Gtk.Template.Child()
    FinishButtons = Gtk.Template.Child()

    @Gtk.Template.Callback()
    def clicked_keep(self, *args):
        try:
            self._app.installer.acknowledge()
        except GLib.Error as error:
            self._app.alert(_("The Installer Did Not Answer"), error_text(error))
            return
        self._app.close_finished()

    @Gtk.Template.Callback()
    def clicked_restart(self, *args):
        try:
            self._app.installer.restart()
        except GLib.Error as error:
            self._app.alert(_("The Installer Did Not Answer"), error_text(error))

    @Gtk.Template.Callback()
    def clicked_copy_key(self, *args):
        self.get_clipboard().set(self.RecoveryKey.get_label())
        self.CopyKey.set_icon_name("object-select-symbolic")
        self.CopyKey.set_tooltip_text(_("Copied"))
        GLib.timeout_add_seconds(2, self._reset_copy_key)

    def _reset_copy_key(self):
        self.CopyKey.set_icon_name("edit-copy-symbolic")
        self.CopyKey.set_tooltip_text(_("Copy"))
        return False

    def __init__(self, app):
        super().__init__()
        self._app = app

@Gtk.Template(resource_path="/org/projectbluefin/Installer/installer-window.ui")
class InstallerWindow(Adw.ApplicationWindow):
    __gtype_name__ = "InstallerWindow"

    Header = Gtk.Template.Child()
    ToolbarView = Gtk.Template.Child()
    NavigationView = Gtk.Template.Child()

@Gtk.Template(resource_path="/org/projectbluefin/Installer/disk-row.ui")
class DiskRow(Adw.ActionRow):
    __gtype_name__ = "DiskRow"

    def __init__(self, name, ident, model, transport, size, has_data, problem):
        super().__init__()
        self._name = name
        self._ident = ident
        self._model = model or _("Disk")
        self._size = size
        self._has_data = has_data
        self.set_title(self._model)
        self.set_subtitle(f"{human_readable_size(size)} · {name}")
        if problem:
            self.set_selectable(False)
            self.add_suffix(ErrorIcon(GLib.markup_escape_text(problem)))
        elif has_data:
            self.add_suffix(WarningIcon(_("<b>This disk contains data.</b>")))
        icon = 'drive-harddisk-usb-symbolic' if transport == 'usb' else 'drive-harddisk-symbolic'
        self.add_prefix(Gtk.Image.new_from_icon_name(icon))

    def get_device_name(self):
        return self._name

    def get_ident(self):
        return self._ident

    def has_data(self):
        return self._has_data

    def describe(self):
        return f"{self._model} ({human_readable_size(self._size)}, {self._name})"

@Gtk.Template(resource_path="/org/projectbluefin/Installer/warning-icon.ui")
class WarningIcon(Gtk.Box):
    __gtype_name__ = "WarningIcon"

    WarningLabel = Gtk.Template.Child()

    def __init__(self, text):
        super().__init__()
        self.WarningLabel.set_markup(text)


@Gtk.Template(resource_path="/org/projectbluefin/Installer/error-icon.ui")
class ErrorIcon(Gtk.Box):
    __gtype_name__ = "ErrorIcon"

    ErrorLabel = Gtk.Template.Child()

    def __init__(self, text):
        super().__init__()
        self.ErrorLabel.set_markup(text)


# ---------------------------------------------------------------- Krytis pages (#1942)
#
# After the disk: encryption (when it is on), the account, then keyboard and time
# zone. Each page checks its own fields; the service checks everything again
# before it erases anything (Install's docstring in daemon.py).

USER_NAME = re.compile(r'[a-z_][a-z0-9_-]{0,30}')


def user_name_from(full_name):
    """The suggested user name: the first word of the full name, in lowercase ASCII."""
    word = (full_name.strip().split() or [''])[0].lower()
    word = re.sub(r'[^a-z0-9_-]', '', word)
    if word and not re.match(r'[a-z_]', word):
        word = '_' + word
    return word[:31]


def _listing(tool, verb):
    """The words `tool verb --no-pager` prints, or [] when it is missing or fails."""
    path = shutil.which(tool)
    if not path:
        return []
    r = subprocess.run([path, verb, '--no-pager'], capture_output=True, text=True, check=False)
    return r.stdout.split() if r.returncode == 0 else []


def list_keymaps():
    """The console keymaps the service accepts (its keymaps() runs the same command)."""
    return _listing('localectl', 'list-keymaps')


def list_timezones():
    """The time zones the service accepts (its timezones() runs the same command)."""
    return _listing('timedatectl', 'list-timezones')


KBD_MODEL_MAP = '/usr/share/systemd/kbd-model-map'


# Krytis (#1989): the image's unit that gives the disk's start-up prompt its layout.
PROMPT_KEYMAP_UNIT = '/usr/lib/systemd/system/krytis-initrd-keymap.service'


def mapped_layout(keymap):
    """The XKB (layout, variant) for a console keymap, from the table systemd-firstboot
    and localed use to turn KEYMAP= into XKBLAYOUT=. None if it isn't there."""
    try:
        with open(KBD_MODEL_MAP) as f:
            for line in f:
                fields = line.split()
                if len(fields) >= 4 and not fields[0].startswith('#') and fields[0] == keymap:
                    return fields[1], '' if fields[3] == '-' else fields[3]
    except OSError:
        pass
    return None


def xkb_layout(keymap):
    """mapped_layout(), or the keymap's own name as the best guess."""
    return mapped_layout(keymap) or (keymap, '')


def prompt_follows(keymap):
    """Whether the disk's start-up prompt will have this keymap's layout (#1989), or US.

    US for a keymap outside the table: no XKBLAYOUT is written for it, and Plymouth,
    which draws the prompt, reads nothing else. The same rule as the service's
    _prompt_keymap(); if they differ, a non-US passphrase can't be typed at start-up."""
    return os.path.exists(PROMPT_KEYMAP_UNIT) and mapped_layout(keymap) is not None


def set_session_layout(layout, variant=''):
    """Switch this Umbriel session's keyboard layout, as an in-memory override
    (`umbriel config set`, nothing written). Best effort: outside Umbriel it does nothing."""
    umbriel = shutil.which('umbriel')
    if not umbriel:
        return
    for key, value in (('layout', layout), ('variant', variant)):
        subprocess.run([umbriel, 'config', 'set', f'input.keyboard.{key}', f"'{value}'"],
                       capture_output=True, check=False)


class SetupPage(Adw.NavigationPage):
    """One page of the install flow: settings, a hint for what's missing, and a button."""

    def __init__(self, title, button_label, on_continue):
        super().__init__(title=title)
        self.prefs = Adw.PreferencesPage()
        self.prefs.set_vexpand(True)
        self.hint = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, visible=False)
        self.hint.add_css_class('dim-label')
        self.button = Gtk.Button(label=button_label, halign=Gtk.Align.CENTER)
        self.button.add_css_class('suggested-action')
        self.button.add_css_class('pill')
        self.button.connect('clicked', lambda *_: on_continue())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_bottom=24)
        for child in (self.prefs, self.hint, self.button):
            box.append(child)
        self.set_child(box)

    def group(self, title, description=None):
        group = Adw.PreferencesGroup(title=title)
        if description:
            group.set_description(description)
        self.prefs.add(group)
        return group

    def set_problem(self, problem):
        """Disable the button and say why, or enable it."""
        self.hint.set_label(problem or '')
        self.hint.set_visible(bool(problem))
        self.button.set_sensitive(not problem)


class EncryptionPage(SetupPage):
    """The passphrase is the disk's key and always works. A security key and the
    TPM are extra ways in (docs/skills/live-iso.md § The installer service)."""

    def __init__(self, installer, on_continue):
        super().__init__(_("Encryption"), _("Continue"), on_continue)
        self._installer = installer
        group = self._passphrase_group = self.group(_("Passphrase"))
        self._layout = None
        self.passphrase = Adw.PasswordEntryRow(title=_("Passphrase"))
        self.confirm = Adw.PasswordEntryRow(title=_("Passphrase again"))
        group.add(self.passphrase)
        group.add(self.confirm)
        group = self.group(_("Other ways to unlock"))
        self.fido2 = Adw.SwitchRow(title=_("Security key"))
        self.pin = Adw.PasswordEntryRow(title=_("Security key PIN, if it has one"))
        self.tpm2 = Adw.SwitchRow(title=_("This computer's security chip (TPM)"))
        self.tpm2.set_subtitle(_("Starts without a passphrase on this computer, while its "
                                 "start-up software stays the same."))
        recheck = Gtk.Button(icon_name='view-refresh-symbolic', valign=Gtk.Align.CENTER,
                             tooltip_text=_("Look for security keys again"))
        recheck.add_css_class('flat')
        recheck.connect('clicked', lambda *_: self.refresh())
        self.fido2.add_suffix(recheck)
        for row in (self.fido2, self.pin, self.tpm2):
            group.add(row)
        for row in (self.passphrase, self.confirm, self.pin):
            row.connect('changed', lambda *_: self.check())
        self.fido2.connect('notify::active', self._fido2_toggled)
        self.refresh()

    def set_prompt_layout(self, layout, follows):
        """Krytis (#1989): say which layout the start-up prompt has. A passphrase typed
        in another one may not be typeable there (Cyrillic, then US), so it's dropped."""
        if self._layout not in (None, layout):
            self.passphrase.set_text('')
            self.confirm.set_text('')
        self._layout = layout
        self._passphrase_group.set_description(
            _("You type it when the computer starts, unless a security key or the security "
              "chip unlocks it. Without it, a lost key means a lost disk.") + "\n\n" +
            (_("The start-up prompt uses the keyboard layout you chose, and so does this page.")
             if follows else
             _("The start-up prompt uses the US keyboard layout, and so does this page.")))

    def _fido2_toggled(self, *_):
        # The row stays sensitive so its refresh button works with no key plugged in;
        # the switch itself only stays on with exactly one key.
        if self.fido2.get_active() and len(self._keys) != 1:
            self.fido2.set_active(False)
        self.check()

    def refresh(self):
        try:
            tpm2, keys = self._installer.encryption_options()
        except GLib.Error:
            tpm2, keys = False, []
        self._keys = list(keys)
        self.tpm2.set_visible(bool(tpm2))
        if len(self._keys) == 1:
            self.fido2.set_subtitle(_("Touch the key when the install starts."))
        else:
            self.fido2.set_active(False)
            self.fido2.set_subtitle(_("Unplug all security keys but the one to use, then look again.")
                                    if self._keys else
                                    _("Plug in a security key, then look again."))
        self.check()

    def check(self):
        self.pin.set_visible(self.fido2.get_active())
        text = self.passphrase.get_text()
        weak = strength.refusal(text) if text else ''
        if not text:
            problem = _("Choose a passphrase.")
        elif weak:
            problem = weak + '.'
        elif text != self.confirm.get_text():
            problem = _("The two passphrases are different.")
        elif self.fido2.get_active() and len(self._keys) != 1:
            problem = _("Plug in exactly one security key, or turn security key unlock off.")
        else:
            problem = ''
        self.set_problem(problem)
        return not problem

    def options(self):
        return {'passphrase': self.passphrase.get_text(),
                'fido2': self.fido2.get_active(),
                'fido2-pin': self.pin.get_text() if self.fido2.get_active() else '',
                'tpm2': self.tpm2.get_visible() and self.tpm2.get_active()}


class AccountPage(SetupPage):
    """The first account, made by the service while the data moves (#1941)."""

    def __init__(self, on_continue):
        super().__init__(_("Your Account"), _("Install"), on_continue)
        group = self.group(_("Your Account"), _("You log in with it once Krytis is installed. "
                                                "It is an administrator account. You type the "
                                                "password with the keyboard layout you chose, as "
                                                "at the login screen."))
        self.real_name = Adw.EntryRow(title=_("Full name"))
        self.user_name = Adw.EntryRow(title=_("User name"))
        self.password = Adw.PasswordEntryRow(title=_("Password"))
        self.confirm = Adw.PasswordEntryRow(title=_("Password again"))
        for row in (self.real_name, self.user_name, self.password, self.confirm):
            group.add(row)
            row.connect('changed', self._changed)
        self._suggested = ''
        self._syncing = False
        self.check()

    def _changed(self, row):
        if self._syncing:
            return
        if row is self.real_name and self.user_name.get_text() in ('', self._suggested):
            # Fill in the user name until the user types their own.
            self._suggested = user_name_from(self.real_name.get_text())
            self._syncing = True
            self.user_name.set_text(self._suggested)
            self._syncing = False
        self.check()

    def check(self):
        name = self.user_name.get_text()
        password = self.password.get_text()
        weak = strength.refusal(password, name or None) if password else ''
        if not name:
            problem = _("Choose a user name.")
        elif not USER_NAME.fullmatch(name):
            problem = _('A user name starts with a lowercase letter and has at most 31 '
                        'lowercase letters, digits, "-" and "_".')
        elif any(c in self.real_name.get_text() for c in ':\n'):
            problem = _('A full name cannot contain ":".')
        elif not password:
            problem = _("Choose a password.")
        elif weak:
            problem = weak + '.'
        elif password != self.confirm.get_text():
            problem = _("The two passwords are different.")
        else:
            problem = ''
        self.set_problem(problem)
        return not problem

    def options(self):
        return {'user-name': self.user_name.get_text(),
                'real-name': self.real_name.get_text().strip() or self.user_name.get_text(),
                'password': self.password.get_text()}


class RegionPage(SetupPage):
    """Keyboard layout and time zone, which krytis-firstboot asked for before.
    The keymap reaches the console, the greeter and Umbriel (#1957)."""

    def __init__(self, on_continue):
        super().__init__(_("Keyboard and Time Zone"), _("Continue"), on_continue)
        group = self.group(_("Keyboard and Time Zone"))
        self._keymaps = list_keymaps() or ['us']
        self._zones = list_timezones() or ['UTC']
        self.keymap = self._combo(_("Keyboard layout"), self._keymaps, self._current_keymap())
        self.timezone = self._combo(_("Time zone"), self._zones, self._current_zone())
        group.add(self.keymap)
        group.add(self.timezone)
        self.set_problem('')

    @staticmethod
    def _combo(title, values, current):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(values), enable_search=True)
        expression = Gtk.PropertyExpression.new(Gtk.StringObject, None, 'string')
        row.set_expression(expression)
        if current in values:
            row.set_selected(values.index(current))
        return row

    @staticmethod
    def _current_keymap():
        try:
            with open('/etc/vconsole.conf') as f:
                for line in f:
                    key, _sep, value = line.strip().partition('=')
                    if key == 'KEYMAP' and value:
                        return value.strip('"')
        except OSError:
            pass
        return 'us'

    @staticmethod
    def _current_zone():
        target = os.path.realpath('/etc/localtime')
        marker = '/zoneinfo/'
        return target.split(marker, 1)[1] if marker in target else 'UTC'

    def options(self):
        return {'keymap': self.keymap.get_selected_item().get_string(),
                'timezone': self.timezone.get_selected_item().get_string()}


class InstallerApp(Adw.Application):
    def __init__(self, mainloop, **kwargs):
        super().__init__(**kwargs)
        self.connect('activate', self.on_activate)
        self.install_action = Gio.SimpleAction.new('install', None)
        self.install_action.connect('activate', self.on_activate_installer)
        self.add_action(self.install_action)
        self.mainloop = mainloop
        self._status_content = None
        self._handed_over = True
        self._done = False
        self._apps = None           # the last apps_state() shown
        self._apps_watched = False
        self._window_closed = False
        self._region_page = None    # made by after_disk(), then kept
        self._encryption_page = None

    def _on_finished(self):
        self._done = True
        self._forget_secrets()
        state, step, fraction, key, mok_queued, warning = self.installer.status()
        page = self._status_content
        page.ProgressBox.set_visible(False)
        page.StatusPage.set_icon_name("object-select-symbolic")
        page.StatusPage.set_title(_("Krytis Is Installed"))
        page.StatusPage.set_description(_("You are running from your disk now. You can remove the install media."))
        # No key: the disk is not encrypted.
        page.RecoveryKey.set_label(key)
        page.RecoveryKeyDisplay.set_visible(bool(key))
        if mok_queued:
            # Krytis (#1942): the service's message names the MOK password.
            page.SecureBootNoteRow.set_subtitle(warning or _(
                "On the next restart choose \"Enroll MOK\", then Continue, then Yes, and "
                "enter the password the installer showed."))
            page.SecureBootNote.set_visible(True)
        elif warning:
            page.SecureBootNoteRow.set_title(_("Please note"))
            page.SecureBootNoteRow.set_subtitle(warning)
            page.SecureBootNote.set_visible(True)
        page.FinishButtons.set_visible(True)
        self._watch_apps()

    def _watch_apps(self):
        """Say when the image's Flatpaks are being installed, and when they are in.

        Until then there is no browser and no app store, and nothing else
        tells the user why. The final page says it while it is open. Once it
        is closed, notifications do.
        """
        # Every window that shows the final page, not only the first one.
        self.win.connect('close-request', self._on_close_request)
        if self._apps_watched:
            # Still watching from before. The page is new: say what is known.
            self._show_apps(self._apps)
            return
        self._apps_watched = True
        if self._update_apps():
            GLib.timeout_add_seconds(3, self._update_apps)

    def _update_apps(self):
        state = apps_state()
        if state != self._apps:
            self._apps = state
            if self._window_closed:
                self._notify_apps(state)
            else:
                self._show_apps(state)
        if state == 'installing':
            return True
        if self._window_closed:
            self.release()
        return False

    @staticmethod
    def _apps_text(state):
        return {
            'installing': (_("Your Apps Are Being Installed"),
                           _("Your browser and the app store appear when this finishes. Restarting now is safe.")),
            'done': (_("Your Apps Are Ready"),
                     _("Everything Krytis comes with is installed.")),
            'failed': (_("Some Apps Could Not Be Installed"),
                       _("Krytis tries again the next time it starts with a network connection.")),
        }.get(state)

    def _show_apps(self, state):
        text = self._apps_text(state)
        if text is None:
            return
        page = self._status_content
        page.AppsRow.set_title(text[0])
        page.AppsRow.set_subtitle(text[1])
        page.AppsSpinner.set_visible(state == 'installing')
        page.AppsIcon.set_from_icon_name(
            'object-select-symbolic' if state == 'done' else 'dialog-warning-symbolic')
        page.AppsIcon.set_visible(state != 'installing')
        page.AppsNote.set_visible(True)

    def _notify_apps(self, state):
        text = self._apps_text(state)
        if text is None:
            return
        notification = Gio.Notification.new(text[0])
        notification.set_body(text[1])
        self.send_notification('apps', notification)

    def _leave_window(self):
        """The final page is going away while the Flatpaks are still coming
        in: stay around without a window, and say the rest in notifications."""
        self.hold()
        self._window_closed = True
        self._notify_apps('installing')

    def _on_close_request(self, window):
        if self._apps == 'installing' and not self._window_closed:
            self._leave_window()
        return False

    def close_finished(self):
        """Close the finished installer ("Keep Using Krytis")."""
        if self._apps != 'installing':
            self.quit()
            return
        self._leave_window()
        self.win.destroy()

    def _on_error(self, message, can_retry=False):
        if can_retry:
            # Nothing was moved: back to the disk list, with the reason.
            self.win.NavigationView.pop_to_page(self._disk_selector)
            self._status_content = None
            self.win.Header.pack_end(self._install_button)
            self._load_disks()
            self.alert(_("Installation Could Not Start"), message)
            return
        self._done = True
        self._forget_secrets()
        page = self._status_content
        page.ProgressBox.set_visible(False)
        page.RecoveryKeyDisplay.set_visible(False)
        page.StatusPage.set_icon_name("computer-fail-symbolic")
        page.StatusPage.set_title(_("Installation Failed"))
        page.StatusPage.set_description(message)

    def _on_stopped(self):
        # The daemon went away. It is restarted and reports what became of
        # the install; show that when it is back.
        if self._status_content is None or self._done:
            return
        GLib.timeout_add_seconds(3, self._after_restart)

    def _after_restart(self):
        try:
            state, step, fraction, key, mok_queued, message = self.installer.status()
        except GLib.Error as error:
            state, message = 'failed', error_text(error)
        if state == 'finished':
            self._on_finished()
        elif state != 'installing':
            self._on_error(message or _("The installer stopped unexpectedly."))
        return False

    def alert(self, heading, body):
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("close", _("Close"))
        dialog.present(self.win)

    def _on_progress(self, step, fraction):
        if self._status_content is None:
            return
        self._status_content.Progress.set_fraction(fraction)
        self._status_content.StepLabel.set_label(step)
        # Kept until now: preparing the disk can fail and be tried again, with
        # the pages still showing what was typed (Dakota 0d1d08d).
        if self.installer.options and self.installer.status()[0] == 'installing':
            self._forget_secrets()
        self._maybe_hand_over()

    def _maybe_hand_over(self):
        """Hand over to account setup once the session is moving to the disk.

        Not earlier: until then the install can still fail and be tried
        again, and the user has to be here for that.
        """
        # Krytis (#1940): no hand-over (see HandOver in daemon.py); the window
        # stays to show the result.
        return False
        if self._handed_over or GLib.get_monotonic_time() < self._hand_over_from:
            return False
        if self.installer.status()[0] != 'installing':
            return False
        self._handed_over = True
        self.installer.hand_over()
        return False

    def start_install(self, row):
        try:
            self.installer.install(row.get_device_name(), row.get_ident())
        except GLib.Error as error:
            self._load_disks()
            self.alert(_("Installation Could Not Start"), error_text(error))
            return
        self.win.Header.remove(self._install_button)
        self._status_content = StatusDisplay(self)
        self.installer.on_progress = self._on_progress
        page = self._status_content
        page.set_can_pop(False)  # the setup pages are spent; nothing to go back to
        page.RecoveryKeyDisplay.set_visible(False)
        page.StatusPage.set_title(_("Installing Krytis"))
        page.StatusPage.set_description(_("Krytis moves to your disk while it keeps running. "
                                          "Your account is made on the way."))
        self.win.NavigationView.push(page)
        self._handed_over = False
        self._hand_over_from = GLib.get_monotonic_time() + HAND_OVER_AFTER_SECONDS * 1000000
        GLib.timeout_add_seconds(HAND_OVER_AFTER_SECONDS, self._maybe_hand_over)

    def _forget_secrets(self):
        """The service has the passphrase and password now: drop this window's copies."""
        self.installer.options = {}
        for page in (getattr(self, '_encryption_page', None), getattr(self, '_account_page', None)):
            if page is None:
                continue
            for row in (getattr(page, 'passphrase', None), getattr(page, 'confirm', None),
                        getattr(page, 'pin', None), getattr(page, 'password', None)):
                if row is not None:
                    row.set_text('')

    def after_disk(self, row):
        """The disk is chosen: on to the pages that collect Install's options.

        Keyboard first, so the rest is typed in the right layout. The live session
        follows the page: the chosen layout everywhere, as at the installed system's
        login screen (#1957) and usually the disk's start-up prompt (#1989). Where that
        prompt stays US (prompt_follows()), the Encryption page is US too and says so.
        """
        self._row = row
        self.installer.options = {}
        if self._region_page is not None:
            # Krytis (#2161): back from a disk that could not be prepared, or
            # from the first page. The pages keep what was typed.
            self._encryption_page.refresh()
            self.win.NavigationView.push(self._region_page)
            return
        self._region_page = RegionPage(self._after_region)
        self._encryption_page = EncryptionPage(self.installer, self._after_encryption)
        self._account_page = AccountPage(self._after_account)
        self._encryption_page.connect('showing', lambda *_: self._apply_prompt_layout())
        self._account_page.connect('showing', lambda *_: self._apply_chosen_layout())
        self._region_page.connect('showing', lambda *_: self._apply_chosen_layout())
        self.win.NavigationView.push(self._region_page)

    def _apply_chosen_layout(self):
        set_session_layout(*xkb_layout(self._region_page.options()['keymap']))

    def _apply_prompt_layout(self):
        keymap = self._region_page.options()['keymap']
        follows = prompt_follows(keymap)
        layout = xkb_layout(keymap) if follows else ('us', '')
        self._encryption_page.set_prompt_layout(layout, follows)
        set_session_layout(*layout)

    def _after_region(self):
        self._apply_chosen_layout()
        if self.installer.encrypt:
            self.win.NavigationView.push(self._encryption_page)
        else:
            self.win.NavigationView.push(self._account_page)

    def _after_encryption(self):
        if self._encryption_page.check():
            self.win.NavigationView.push(self._account_page)

    def _after_account(self):
        if not self._account_page.check():
            return
        options = {}
        if self.installer.encrypt:
            options.update(self._encryption_page.options())
        options.update(self._account_page.options())
        options.update(self._region_page.options())
        self.installer.options = options
        EraseDiskAlertDialog(self._account_page.button, self, self._row)

    def resume(self, state, step, fraction, message):
        # New account's session: show where the install is.
        self._status_content = StatusDisplay(self)
        self.installer.on_progress = self._on_progress
        page = self._status_content
        page.RecoveryKeyDisplay.set_visible(False)
        page.Progress.set_fraction(fraction)
        page.StepLabel.set_label(step)
        self.win.NavigationView.push(page)
        if state == 'finished':
            self._on_finished()
        elif state == 'failed':
            self._on_error(message)

    def _load_disks(self):
        """Fill the disk list from the daemon. Without it there is no list."""
        disk_list = self._disk_selector.DiskList
        disk_list.remove_all()
        self._install_button.set_can_target(False)
        try:
            disks = self.installer.disks()
        except GLib.Error as error:
            self.alert(_("The Disks Could Not Be Read"), error_text(error))
            return
        for disk in disks:
            disk_list.append(DiskRow(*disk))

    def _disk_selected(self, from_list, selected):
        self._install_button.set_can_target(selected is not None)

    def on_activate(self, app):
        self.install_action.activate(None)

    def on_activate_installer(self, app, parameter):
        if os.getuid() >= 60000:
            # initial setup and greeter sessions never show the installer
            self.quit()
            return
        # The application has one instance. Starting it again, or clicking
        # one of its notifications, lands here a second time.
        window = self.get_active_window()
        if window is not None:
            window.present()
            return
        try:
            self.installer = Installer(self._on_finished, self._on_error, self._on_stopped)
            state, step, fraction, key, mok, message = self.installer.status()
        except GLib.Error:
            if self._window_closed:
                # "Keep Using Krytis" has dismissed the install, and the
                # application is only still here to say when the apps are
                # in. Quitting now would lose that notification.
                return
            # No install daemon (an installed system), or this user may not
            # use it.
            self.quit()
            return
        if self._window_closed:
            # The final page was closed with the apps still coming in, and
            # is being opened again. From here a window keeps the
            # application alive.
            self._window_closed = False
            self.release()

        self.win = InstallerWindow()
        self.win.set_application(self)
        if state not in ('idle', 'preparing'):
            self.resume(state, step, fraction, message)
            self.win.present()
            return
        self._disk_selector = DiskSelector()
        self._disk_selector.DiskList.connect("row-selected", self._disk_selected)
        self._install_button = InstallButton(self, self._disk_selector)
        # Krytis (#1942): the header button belongs to the disk page; the later
        # pages have their own button, and this one would start the flow over.
        def on_page_changed(view, _pspec):
            self._install_button.set_visible(view.get_visible_page() is self._disk_selector)
        self.win.NavigationView.connect('notify::visible-page', on_page_changed)
        # Krytis (#1942): no Secure Boot switch. A sealed image always gets the
        # shim chain and a MOK request (_finish_sealed in daemon.py); Dakota's
        # switch was about enrolling Dakota's own key.
        self._disk_selector.SecureBootRow.set_visible(False)
        encryption = self._disk_selector.EncryptionRow
        blocker = self.installer.encryption_blocker()
        if blocker:
            encryption.set_active(False)
            encryption.set_sensitive(False)
            encryption.set_subtitle(blocker)
        def on_encryption_toggled(*args):
            self.installer.encrypt = encryption.get_active()
        encryption.connect("notify::active", on_encryption_toggled)
        self.installer.encrypt = encryption.get_active()
        def on_try():
            # "Install Krytis" in the app launcher opens the installer again.
            self.quit()
        def on_install():
            self._load_disks()
            self.win.Header.pack_end(self._install_button)
            self.win.NavigationView.push(self._disk_selector)
        install_or_live = InstallOrLive(on_try, on_install)
        logo = '/usr/share/pixmaps/img-logo-icon.svg'
        if os.path.exists(logo):
            from gi.repository import Gdk
            install_or_live.StatusPage.set_paintable(Gdk.Texture.new_from_filename(logo))
        self.win.NavigationView.push(install_or_live)
        self.win.present()

if __name__ == '__main__':
    mainloop = GLib.MainLoop()
    # A window's application ID on Wayland is the program name, which for a
    # script is its file name. The desktop matches the window to the desktop
    # entry by that ID, so it has to be the application's.
    GLib.set_prgname("org.projectbluefin.Installer")
    app = InstallerApp(mainloop, application_id="org.projectbluefin.Installer")
    app.run(sys.argv)
