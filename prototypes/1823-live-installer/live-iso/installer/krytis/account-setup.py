#!/usr/bin/env python3
"""Create the first account from the live session (#1823 step 5 prototype).

Dakota hands over to GNOME's initial setup while the session moves to the
disk. Krytis has no GDM and no gnome-initial-setup, so this small GTK4 /
libadwaita app asks for the account instead and creates it with
`homectl create`, using the same settings krytis-firstboot's wizard uses
(files/systemd-firstboot/firstboot-wizard.sh): a homed LUKS2 home in wheel.

The live filesystem is the one being installed, so an account created here
is on the installed system. Root work (the homed account, the first-boot
marker, dropping the live autologin) goes through
krytis-account-finish via pkexec; the live polkit rule lets the live user
run it without a password, the same way Dakota's daemon trusts wheel in the
active session.
"""
import os
import re
import subprocess
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

HELPER = "/var/opt/dakota-installer/krytis-account-finish"
USERNAME = re.compile(r"^[a-z_][a-z0-9_-]{0,30}$")
RESERVED = {"root", "live", "greeter", "nobody"}


def suggest_username(full_name: str) -> str:
    """'Ada Lovelace' -> 'ada', the way GNOME's initial setup suggests one."""
    first = full_name.strip().split(" ")[0].lower() if full_name.strip() else ""
    return re.sub(r"[^a-z0-9_-]", "", first)[:31]


def problem(full_name: str, username: str, password: str, confirm: str) -> str:
    """Why the form can't be submitted yet, or '' when it can."""
    if not full_name.strip():
        return "Enter your name."
    if not USERNAME.fullmatch(username):
        return "The username can use lowercase letters, digits, - and _, and must start with a letter."
    if username in RESERVED:
        return f"{username} is reserved. Choose another username."
    if len(password) < 8:
        return "Use a password of at least 8 characters."
    if password != confirm:
        return "The passwords don't match."
    return ""


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Create your account")
        self.set_default_size(520, 560)
        self._username_edited = False
        self._syncing = False  # set while the form fills in the username itself

        page = Adw.PreferencesPage()
        intro = Adw.PreferencesGroup(
            title="Create your account",
            description="This is the account you log in with once Krytis is installed. "
                        "It's an administrator account.")
        page.add(intro)

        form = Adw.PreferencesGroup()
        self.full_name = Adw.EntryRow(title="Full name")
        self.username = Adw.EntryRow(title="Username")
        self.password = Adw.PasswordEntryRow(title="Password")
        self.confirm = Adw.PasswordEntryRow(title="Confirm password")
        for row in (self.full_name, self.username, self.password, self.confirm):
            form.add(row)
            row.connect("changed", self._changed)
        self.username.connect("changed", self._username_changed)
        # Enter in the last field submits, as in GNOME's initial setup.
        self.confirm.connect("entry-activated",
                             lambda *_: self.create.get_sensitive() and self._create(None))
        page.add(form)

        actions = Adw.PreferencesGroup()
        self.status = Gtk.Label(wrap=True, xalign=0)
        self.status.add_css_class("dim-label")
        self.create = Gtk.Button(label="Create account", halign=Gtk.Align.END)
        self.create.add_css_class("suggested-action")
        self.create.add_css_class("pill")
        self.create.connect("clicked", self._create)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(self.status)
        box.append(self.create)
        actions.add(box)
        page.add(actions)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(page)
        self.set_content(toolbar)
        self._changed()

    def _username_changed(self, row):
        if self._syncing:
            return
        if row.get_text() != suggest_username(self.full_name.get_text()):
            self._username_edited = True

    def _changed(self, *_):
        if self._syncing:
            return
        if not self._username_edited:
            suggested = suggest_username(self.full_name.get_text())
            if self.username.get_text() != suggested:
                # set_text emits "changed" (more than once: delete, then
                # insert), which would re-enter here and count as an edit.
                self._syncing = True
                try:
                    self.username.set_text(suggested)
                finally:
                    self._syncing = False
        reason = problem(self.full_name.get_text(), self.username.get_text(),
                         self.password.get_text(), self.confirm.get_text())
        self.status.set_text(reason)
        self.create.set_sensitive(not reason)

    def _create(self, _button):
        self.create.set_sensitive(False)
        self.status.set_text("Creating the account…")
        # The password goes on stdin, never on a command line or in the journal.
        proc = subprocess.Popen(
            ["pkexec", HELPER, self.username.get_text(), self.full_name.get_text()],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        proc.stdin.write(self.password.get_text() + "\n")
        proc.stdin.close()
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, proc.pid, self._done, proc)

    def _done(self, _pid, status, proc):
        output = proc.stdout.read().strip()
        if os.waitstatus_to_exitcode(status) == 0:
            self.status.set_text(f"Account {self.username.get_text()} created. "
                                 "Restart into Krytis and log in with it.")
            self.create.set_label("Done")
            self.create.connect("clicked", lambda *_: self.get_application().quit())
            self.create.set_sensitive(True)
        else:
            self.status.set_text(f"The account couldn't be created: {output or 'unknown error'}")
            self._changed()


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="dev.starlit.krytis.AccountSetup")

    def do_activate(self):
        (self.props.active_window or Window(self)).present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
