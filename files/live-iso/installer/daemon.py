#!/usr/bin/python3
"""Install daemon for the Bluefin Dakota live session.

The running live filesystem (btrfs seed plus zram) is moved onto the
target disk, encrypted unless the user turns that off, so the live session
becomes the installed system without a restart. The installer application (ui/installer.py) drives it
over D-Bus.

Only an administrator in an active local session, or root, may call it. It
keeps running after the install, on a system that by then has real
accounts, and it can erase disks.

Krytis (#1941): the D-Bus side is GDBus (gi.repository.Gio), because Krytis
doesn't ship dbus-python. The method and signal names are Dakota's. The
service also creates the first account, right after the target disk joins
the filesystem, and encrypts with the user's passphrase (#1823 step 7).

An install has two parts. Preparing the disk can fail without harm and be
tried again. Once the session starts to move, a failure leaves the live
filesystem spread over two devices, and only a restart from the install
media recovers.
"""
import fcntl
import grp
import json
import os
import pwd
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import traceback

from gi.repository import Gio, GLib

import disks
import origin
import strength

BUS = 'org.gnome.Installer1'
OBJ = '/org/gnome/Installer'
ADMIN_GROUP = 'wheel'
CERT = '/usr/lib/dakota/secure-boot/dakota-secure-boot.der'
MOK_PASSWORD = 'dakota'
WORK = '/run/dakota-installer'
STATE = f'{WORK}/state.json'
MAPPING = 'root'
CLEANUP_MARKER = '/etc/dakota-live-cleanup-pending'
AUTOSTART = '/etc/xdg/autostart/org.projectbluefin.Installer.desktop'
# The application reads these two to tell the user when the image's Flatpaks
# are in (ui/installer.py).
APPS_UNIT = 'dakota-flatpak-preinstall'
APPS_RESULT = f'{WORK}/apps-result'
LIVE_FS = '/var'  # writable mount of the live btrfs; /sysroot is read-only
FS_IOC_ENABLE_VERITY = 0x40806685
NO_TPM = ("This computer has no TPM 2.0 security chip, or it is turned off "
          "in the firmware setup. Disk encryption needs it.")
STOPPED = ('The installer stopped unexpectedly. Restart from the install '
           'media to try again.')
# Krytis (#2166, from Dakota ac18d90): what the install keeps the computer
# from doing while it writes the disk. On battery, logind suspends on lid
# close (config/logind-lid.bst) in the live session too. The install outlives
# the session that started it, so the block is the daemon's, not a session's.
BLOCKED = ('sleep:shutdown:handle-lid-switch:handle-suspend-key:'
           'handle-hibernate-key')

# Krytis (#1989): the image's unit that gives the start-up prompt its keyboard
# layout, and the file on the ESP it reads (config/initrd-keymap.bst).
PROMPT_KEYMAP_UNIT = '/usr/lib/systemd/system/krytis-initrd-keymap.service'
PROMPT_KEYMAP_FILE = 'loader/credentials/krytis.vconsole.cred'
PROMPT_KEYMAP_LINE = re.compile(
    r'(?:KEYMAP|XKBLAYOUT|XKBMODEL|XKBVARIANT|XKBOPTIONS)=[A-Za-z0-9_.,:()+-]{1,128}')

PCR_PIN = '/usr/lib/krytis/secure-boot/tpm2-pcr-public.pem'


def signed_payload():
    if not os.path.isfile(PCR_PIN) or not os.access('/usr/libexec/krytis-verify-pcr-policy', os.X_OK):
        return False
    return quiet('/usr/libexec/krytis-verify-pcr-policy', PCR_PIN,
                 '/etc/krytis-payload-pcr.pem', '/etc/krytis-payload-pcr.json').returncode == 0


# %s is the root partition. The partition label would not do: another disk
# can carry a partition with the same label.
RESEAL_UNIT = """[Unit]
Description=Seal disk encryption to the Secure Boot state
ConditionSecurity=uefi-secureboot
ConditionPathExists=/etc/dakota-tpm-reseal-pending
After=tpm2.target

[Service]
Type=oneshot
ExecStartPre=/usr/libexec/krytis-verify-pcr-policy /usr/lib/krytis/secure-boot/tpm2-pcr-public.pem /run/systemd/tpm2-pcr-public-key.pem /run/systemd/tpm2-pcr-signature.json
ExecStart=/usr/bin/systemd-cryptenroll --unlock-tpm2-device=auto --wipe-slot=tpm2 --tpm2-device=auto --tpm2-pcrs=7 --tpm2-public-key=/usr/lib/krytis/secure-boot/tpm2-pcr-public.pem --tpm2-public-key-pcrs=11 %s
ExecStartPost=/usr/bin/rm -f /etc/dakota-tpm-reseal-pending

[Install]
WantedBy=multi-user.target
"""


class Denied(Exception):
    dbus_name = 'org.freedesktop.DBus.Error.AccessDenied'


class Refused(Exception):
    dbus_name = 'org.projectbluefin.Installer.Refused'


# Krytis (#1941): the interface Dakota's dbus-python decorators declared, as
# GDBus introspection data. GetEncryptionOptions is new.
INTERFACE = f"""
<node>
  <interface name="{BUS}">
    <method name="GetEncryptionBlocker"><arg type="s" direction="out"/></method>
    <method name="GetEncryptionOptions">
      <arg name="tpm2" type="b" direction="out"/>
      <arg name="security_keys" type="as" direction="out"/>
    </method>
    <method name="GetDisks"><arg type="a(sssstbs)" direction="out"/></method>
    <method name="GetSecureBootState">
      <arg type="b" direction="out"/><arg type="b" direction="out"/>
    </method>
    <method name="GetStatus">
      <arg name="state" type="s" direction="out"/>
      <arg name="step" type="s" direction="out"/>
      <arg name="fraction" type="d" direction="out"/>
      <arg name="key" type="s" direction="out"/>
      <arg name="mok_queued" type="b" direction="out"/>
      <arg name="message" type="s" direction="out"/>
    </method>
    <method name="Install">
      <arg name="device" type="s" direction="in"/>
      <arg name="ident" type="s" direction="in"/>
      <arg name="options" type="a{{sv}}" direction="in"/>
    </method>
    <method name="HandOver"/>
    <method name="Acknowledge"/>
    <method name="Restart"/>
    <signal name="InstallationFinished"/>
    <signal name="InstallationFailed">
      <arg name="message" type="s"/><arg name="can_retry" type="b"/>
    </signal>
    <signal name="Progress">
      <arg name="step" type="s"/><arg name="fraction" type="d"/>
    </signal>
  </interface>
</node>
"""
# The first account (#1941): what homectl and the user-name rules accept.
USER_NAME = re.compile(r'[a-z_][a-z0-9_-]{0,30}')
FIRSTBOOT_MARKER = '/var/lib/krytis/firstboot-done'


def log(message):
    print(message, file=sys.stderr, flush=True)


def run(*args, **kwargs):
    r = subprocess.run(args, capture_output=True, text=True, **kwargs)
    if r.returncode != 0:
        output = (r.stderr or r.stdout).strip()
        log(f"{' '.join(args)}: exit {r.returncode}\n{output}")
        lines = output.splitlines() or ['failed']
        # The last line is often a follow-on message; prefer the failure.
        failed = [l for l in lines if 'ailed' in l or 'rror' in l]
        raise RuntimeError(f"{args[0]}: {(failed or lines)[-1]}")
    return r.stdout


def quiet(*args, **kwargs):
    """Run a command whose failure does not matter."""
    return subprocess.run(args, capture_output=True, text=True, **kwargs)



SEALED_MARKER = 'dakota-sealed-uki'  # in the seed's top directory (build.py)


def sealed_marker(target):
    """The UKI's composefs object if the image is sealed, else None."""
    os.makedirs(f'{WORK}/fs', exist_ok=True)
    run('mount', '-o', 'ro', target, f'{WORK}/fs')
    try:
        with open(f'{WORK}/fs/{SEALED_MARKER}') as f:
            return f.read().strip()
    except FileNotFoundError:
        return None
    finally:
        quiet('umount', f'{WORK}/fs')


def block_sleep():
    """Krytis (#2166): keep the computer from sleeping or shutting down
    until unblock().

    The lock lives as long as the returned process. If the daemon dies,
    systemd ends the process with it and the lock goes too.
    """
    try:
        return subprocess.Popen(
            ['systemd-inhibit', f'--what={BLOCKED}', '--mode=block',
             '--who=Krytis installer', '--why=Installing Krytis',
             'sleep', 'infinity'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log(f'could not block sleep: {e}')
        return None


def unblock(process):
    if process is None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def os_release():
    out = {}
    with open('/usr/lib/os-release') as f:
        for line in f:
            k, sep, v = line.strip().partition('=')
            if sep:
                out[k] = v.strip('"')
    return out


def has_tpm2():
    try:
        with open('/sys/class/tpm/tpm0/tpm_version_major') as f:
            return f.read().strip() == '2'
    except OSError:
        return False


def fido2_devices():
    """The FIDO2 security keys plugged in, as systemd-cryptenroll lists them."""
    r = quiet('systemd-cryptenroll', '--fido2-device=list')
    if r.returncode != 0:
        return []
    return [l.split()[0] for l in r.stdout.splitlines()[1:] if l.startswith('/dev/')]


def live_esp():
    """Mount point of the install media's ESP, mounting it if needed.

    systemd-boot records the partition it was started from, which also
    covers optical media, where the ESP is a partition of a loop device.
    """
    # An automount point counts as a mount even when nothing can be mounted
    # there, so ask for the filesystem.
    if quiet('findmnt', '-n', '-t', 'vfat', '/boot').returncode == 0:
        return '/boot'
    target = f'{WORK}/live-esp'
    if os.path.ismount(target):
        return target
    var = ('/sys/firmware/efi/efivars/'
           'LoaderDevicePartUUID-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f')
    with open(var, 'rb') as f:
        uuid = f.read()[4:].decode('utf-16-le').strip('\0').lower()
    os.makedirs(target, exist_ok=True)
    run('mount', '-o', 'ro', f'/dev/disk/by-partuuid/{uuid}', target)
    return target


def release_media(devices):
    """Let go of the install media once nothing is read from it any more.

    An optical disc is used through a loop device that systemd attached
    (systemd-loop@.service). It would stay attached, and the disc locked in
    the drive, until the next restart.
    """
    quiet('umount', f'{WORK}/live-esp')
    for dev in devices:
        parent = quiet('lsblk', '-no', 'PKNAME', dev).stdout.strip()
        if not parent.startswith('loop'):
            continue
        try:
            with open(f'/sys/block/{parent}/loop/backing_file') as f:
                backing = f.read().strip()
            unit = subprocess.run(
                ['systemd-escape', '--template=systemd-loop@.service',
                 '--path', backing], capture_output=True, text=True,
                check=True).stdout.strip()
            quiet('systemctl', 'stop', unit)
        except (OSError, subprocess.CalledProcessError):
            pass
        if os.path.exists(f'/sys/block/{parent}/loop/backing_file'):
            quiet('losetup', '-d', f'/dev/{parent}')


def secure_boot_enabled():
    r = quiet('mokutil', '--sb-state')
    return 'SecureBoot enabled' in r.stdout + r.stderr


def key_enrolled():
    r = quiet('mokutil', '--ignore-keyring', '--test-key', CERT)
    return 'already enrolled' in r.stdout + r.stderr


def fs_devices():
    """Return {path: used_bytes} for the live filesystem's devices."""
    out = run('btrfs', 'filesystem', 'show', '--raw', LIVE_FS)
    return {m.group(2): int(m.group(1))
            for m in re.finditer(r'used (\d+) path (\S+)', out)}


def swap_files():
    """The swap files in use. Swap on a device is not one of them."""
    with open('/proc/swaps') as f:
        entries = [line.split() for line in f.read().splitlines()[1:]]
    return [entry[0] for entry in entries if entry[1] == 'file']


def devices_in_use():
    """Kernel names of the devices the session runs from."""
    paths = list(fs_devices())
    paths += quiet('findmnt', '-no', 'SOURCE', live_esp()).stdout.split()
    names = set()
    for path in paths:
        names.update(quiet('lsblk', '-no', 'KNAME', path).stdout.split())
        names.add(os.path.basename(path))
    return names


def installable_disks():
    return disks.describe(disks.lsblk(), devices_in_use(), disks.candidates())


def strip_autologin():
    # Krytis (#1823): greetd's live autologin is its [initial_session].
    greetd = '/etc/greetd/config.toml'
    if os.path.exists(greetd):
        out, skip = [], False
        with open(greetd) as f:
            for line in f:
                if line.startswith('['):
                    skip = line.strip() == '[initial_session]'
                if not skip:
                    out.append(line)
        with open(greetd, 'w') as f:
            f.writelines(out)
    conf = '/etc/gdm/custom.conf'
    if not os.path.exists(conf):
        return
    with open(conf) as f:
        lines = [l for l in f
                 if not l.startswith(('AutomaticLogin', 'InitialSetupEnable'))]
    with open(conf, 'w') as f:
        f.writelines(lines)


def enable_unit(name, text):
    with open(f'/etc/systemd/system/{name}', 'w') as f:
        f.write(text)
    wants = '/etc/systemd/system/multi-user.target.wants'
    os.makedirs(wants, exist_ok=True)
    link = os.path.join(wants, name)
    if not os.path.lexists(link):
        os.symlink(f'../{name}', link)


def start_flatpak_preinstall():
    """Install the image's preinstalled Flatpaks now that /var is on the disk.

    flatpak-preinstall.service is masked for the whole live boot, from the
    kernel command line, so it cannot be started here: the same command runs
    as a transient unit with that service's settings. It needs a network and
    gives up without one. The installed system's first boot runs the real
    service, which then installs whatever is still missing.
    """
    # An image whose Flatpak has no preinstall command has nothing to run.
    if quiet('flatpak', 'preinstall', '--help').returncode != 0:
        return
    # The unit is collected when it ends, so its outcome is written down for
    # the application: the last attempt's result is the one that stays.
    try:
        os.unlink(APPS_RESULT)
    except FileNotFoundError:
        pass
    record = f"/bin/sh -c 'echo \"$$SERVICE_RESULT\" >{APPS_RESULT}'"
    r = quiet('systemd-run', f'--unit={APPS_UNIT}', '--no-block',
              '--collect', '--description=Preinstall Flatpaks after the install',
              '-p', 'Type=oneshot', '-p', 'After=network-online.target',
              '-p', 'Wants=network-online.target', '-p', 'Restart=on-failure',
              '-p', 'RestartSec=30', '-p', 'StartLimitIntervalSec=600',
              '-p', 'StartLimitBurst=3', '-p', f'ExecStopPost={record}',
              '/usr/bin/flatpak', 'preinstall', '-y')
    if r.returncode != 0:
        log(f'flatpak preinstall not started: {(r.stderr or r.stdout).strip()}')


def end_users(disk):
    """End the programs that keep the disk in use. Returns what was ended.

    Krytis (#2165): from Dakota 0d1d08d.

    The user has confirmed that the disk is to be erased. A terminal left
    in a folder on it, or a document opened from it, must not be what stops
    the install.
    """
    tree = json.loads(run('lsblk', '--json', '--output', disks.RELEASE_COLUMNS,
                          disk))['blockdevices'][0]
    devices = disks.device_numbers(tree)
    with open('/proc/self/mountinfo') as f:
        filesystems = disks.filesystems_on(devices, f.read())

    def holding():
        return disks.users(filesystems, devices,
                           spare=frozenset({os.getpid()}))
    ended = holding()
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in holding():
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        for _ in range(30):
            if not holding():
                break
            time.sleep(0.1)
    for pid, name in ended.items():
        log(f'ended {name} ({pid}): it kept {disk} in use')
    return ended


def release_disk(disk):
    """Take the disk out of use and make the kernel forget its partitions.

    Krytis (#2165): Dakota 0d1d08d's version. The one ported at 3ca251c only
    unmounted and turned swap off, so a disk with LVM, RAID or LUKS on it
    could not be installed to.

    A disk that was in use before carries more than filesystems: the
    desktop mounts a partition when the user opens it in Files, and the
    live session activates the volume groups and RAID arrays it finds. Any
    of them keeps the kernel from letting go of a partition, and
    systemd-repart cannot create one while the kernel still has an old one
    under the same number. Erasing first would not help: it would leave an
    empty disk that still cannot be partitioned.

    A program that still has a file open on the disk is ended. This runs
    after the user confirmed the erase.
    """
    def tree():
        return json.loads(run('lsblk', '--json', '--output',
                              disks.RELEASE_COLUMNS, disk))['blockdevices'][0]
    groups = disks.parse_groups(quiet(
        'pvs', '--noheadings', '-o', 'pv_name,vg_name').stdout)
    for step in disks.release_steps(tree(), groups):
        try:
            run(*step)
        except RuntimeError:
            if not end_users(disk):
                raise
            run('udevadm', 'settle')
            run(*step)
    run('udevadm', 'settle')
    now = tree()
    left = disks.stacked(now)
    if left:
        raise RuntimeError(f'{", ".join(left)} is still in use')
    # The signatures inside the partitions first: they outlive the table,
    # and a new partition that starts where an old one did would be taken
    # for a physical volume or a RAID member again.
    for path in disks.partitions(now) + [disk]:
        run('wipefs', '--all', '--quiet', path)
    run('udevadm', 'settle')
    left = run('lsblk', '-ln', '-o', 'PATH', disk).split()[1:]
    if left:
        raise RuntimeError(f'{", ".join(left)} is still in use')


def account_options(options):
    """Krytis (#1941): the first account from Install's options, checked.

    None when no user name is given: the installed system's first boot then
    asks for the account (krytis-firstboot), as before.
    """
    name = str(options.get('user-name', ''))
    if not name:
        return None
    if not USER_NAME.fullmatch(name):
        raise Refused('A user name starts with a lowercase letter and has at '
                      'most 31 lowercase letters, digits, "-" and "_".')
    try:
        pwd.getpwnam(name)
        raise Refused(f'The user name {name} is taken by a system account.')
    except KeyError:
        pass
    password = str(options.get('password', ''))
    if not password:
        raise Refused('Choose a password for your account.')
    weak = strength.refusal(password, name)
    if weak:
        raise Refused(f'Choose another password for your account. {weak}.')
    real_name = str(options.get('real-name', '')) or name
    if any(c in real_name for c in ':\n'):
        raise Refused('A full name cannot contain ":" or a line break.')
    return {'user-name': name, 'real-name': real_name, 'password': password}


def keymaps():
    return set(quiet('localectl', 'list-keymaps', '--no-pager').stdout.split())


def timezones():
    return set(quiet('timedatectl', 'list-timezones', '--no-pager').stdout.split())


def create_account(account):
    """Krytis (#1941): the first account, as krytis-firstboot makes it.

    The settings are files/systemd-firstboot/firstboot-wizard.sh's. It runs
    once the target disk is part of the filesystem: --disk-size=35% is of
    the free space at creation, and on zram plus the seed that would be a
    tiny home. The password goes to homectl in its environment
    (NEWPASSWORD, which only root can read), never on the command line.
    """
    env = dict(os.environ, NEWPASSWORD=account['password'])
    run('homectl', 'create', account['user-name'],
        f'--real-name={account["real-name"]}',
        '--member-of=wheel',
        '--auto-resize-mode=off', '--rebalance-weight=off', '--disk-size=35%',
        '--luks-offline-discard=no', env=env)
    os.makedirs(os.path.dirname(FIRSTBOOT_MARKER), exist_ok=True)
    open(FIRSTBOOT_MARKER, 'w').close()


def check_disk(name, ident):
    """Krytis (#1941): the disk about to be erased is still the confirmed one.

    Install checks the identity when it is called; this checks it again just
    before the wipe, with the kernel's disk sequence number, which changes
    whenever a disk is attached. A disk swapped in between is refused.

    Returns /dev/disk/by-diskseq/<seq>, the path every destructive command
    gets from here on. The kernel name (/dev/sdb) is reused by the next disk
    plugged in; this link names only the instance that was checked, and is
    gone once that disk is, so a later command fails instead of erasing a
    replacement.
    """
    seq = ident.split('|', 1)[0]
    try:
        with open(f'/sys/block/{os.path.basename(name)}/diskseq') as f:
            now = f.read().strip()
    except OSError:
        now = ''
    if not seq or now != seq:
        raise RuntimeError('The disks of this computer changed. Choose the disk again.')
    disks.choose(installable_disks(), os.path.basename(name), ident)
    path = f'/dev/disk/by-diskseq/{seq}'
    if os.path.realpath(path) != f'/dev/{os.path.basename(name)}':
        raise RuntimeError('The disks of this computer changed. Choose the disk again.')
    return path


def close_mapping():
    """Close a LUKS mapping left by an install that did not get to the move."""
    if not os.path.exists(f'/dev/mapper/{MAPPING}'):
        return
    if f'/dev/mapper/{MAPPING}' in fs_devices():
        raise RuntimeError('The session already runs from an installed disk.')
    run('/usr/bin/systemd-cryptsetup', 'detach', MAPPING)


class Installer:
    def __init__(self, loop):
        self._conn = None
        self._loop = loop
        self._lock = threading.Lock()
        self._state = 'idle'
        self._step = ''
        self._fraction = 0.0
        self._key = ''  # Krytis: always empty, the passphrase is the key
        self._mok_queued = False
        self._message = ''  # the error of a failed install, or a warning
        self._settings = {}  # Install's checked options, for the install thread
        self._restore()

    # -- the bus (Krytis #1941: GDBus) -------------------------------------
    def register(self, conn):
        self._conn = conn
        info = Gio.DBusNodeInfo.new_for_xml(INTERFACE).interfaces[0]
        conn.register_object(OBJ, info, self._on_call, None, None)

    def _on_call(self, conn, sender, path, interface, method, params, invocation):
        handlers = {
            'GetEncryptionBlocker': ('(s)', self.GetEncryptionBlocker),
            'GetEncryptionOptions': ('(bas)', self.GetEncryptionOptions),
            'GetDisks': ('(a(sssstbs))', self.GetDisks),
            'GetSecureBootState': ('(bb)', self.GetSecureBootState),
            'GetStatus': ('(ssdsbs)', self.GetStatus),
            'Install': (None, self.Install),
            'HandOver': (None, self.HandOver),
            'Acknowledge': (None, self.Acknowledge),
            'Restart': (None, self.Restart),
        }
        signature, handler = handlers[method]
        try:
            self._authorize(sender)
            result = handler(*params.unpack())
        except (Denied, Refused) as error:
            invocation.return_dbus_error(error.dbus_name, str(error))
            return
        except Exception as error:  # a bug: say so instead of hanging the caller
            traceback.print_exc()
            invocation.return_dbus_error('org.freedesktop.DBus.Error.Failed',
                                         str(error) or type(error).__name__)
            return
        if signature is None:
            invocation.return_value(None)
            return
        if not isinstance(result, tuple):  # a single out argument
            result = (result,)
        invocation.return_value(GLib.Variant(signature, result))

    def _emit(self, name, signature=None, args=()):
        value = GLib.Variant(signature, args) if signature else None
        self._conn.emit_signal(None, OBJ, BUS, name, value)
        return False

    def _bus_call(self, name, path, interface, method, args, reply):
        return self._conn.call_sync(
            name, path, interface, method, args, GLib.VariantType(reply),
            Gio.DBusCallFlags.NONE, 5000, None).unpack()

    def _property(self, path, interface, prop):
        return self._bus_call('org.freedesktop.login1', path,
                              'org.freedesktop.DBus.Properties', 'Get',
                              GLib.Variant('(ss)', (interface, prop)), '(v)')[0]

    def _caller_session(self, uid, pid):
        """The logind session the caller runs in, or its user's display session.

        Apps started by a compositor often run as user services outside any
        session, so GetSessionByPID can fail for a legitimate caller. The
        user's display session is then the one that must be local and active.

        That fallback can't tell who started the process: the same user
        logged in over SSH could start a user service too. So it is refused
        while the user has any remote session (Codacy AI Reviewer, #1955).
        """
        manager = ('org.freedesktop.login1', '/org/freedesktop/login1',
                   'org.freedesktop.login1.Manager')
        try:
            return self._bus_call(*manager, 'GetSessionByPID',
                                  GLib.Variant('(u)', (pid,)), '(o)')[0]
        except GLib.Error:
            pass
        try:
            user = self._bus_call(*manager, 'GetUser',
                                  GLib.Variant('(u)', (uid,)), '(o)')[0]
            display = self._property(user, 'org.freedesktop.login1.User', 'Display')
            sessions = self._property(user, 'org.freedesktop.login1.User', 'Sessions')
            if any(self._property(path, 'org.freedesktop.login1.Session', 'Remote')
                   for _, path in sessions):
                log(f'uid {uid} has a remote session; not falling back to its display session')
                return None
        except GLib.Error:
            return None
        return display[1] if display and display[1] != '/' else None

    def _authorize(self, sender):
        """Root, or an administrator whose session is active and local.

        Krytis (#1941): Dakota checked only that the user had an active
        session somewhere; this checks the caller's own session.
        """
        creds = self._bus_call('org.freedesktop.DBus', '/org/freedesktop/DBus',
                               'org.freedesktop.DBus', 'GetConnectionCredentials',
                               GLib.Variant('(s)', (sender,)), '(a{sv})')[0]
        uid = creds['UnixUserID']
        if uid == 0:
            return
        try:
            user = pwd.getpwuid(uid)
            admin = grp.getgrnam(ADMIN_GROUP).gr_gid
            is_admin = admin in os.getgrouplist(user.pw_name, user.pw_gid)
        except KeyError:
            is_admin = False
        session = self._caller_session(uid, creds.get('ProcessID', 0))
        local = False
        if session:
            try:
                iface = 'org.freedesktop.login1.Session'
                local = (self._property(session, iface, 'Active')
                         and not self._property(session, iface, 'Remote'))
            except GLib.Error:
                local = False
        if not is_admin or not local:
            log(f'refused a call from uid {uid}')
            raise Denied('Only an administrator in the active session may '
                         'use the installer.')

    # -- state ------------------------------------------------------------
    def _save(self):
        """Keep the outcome where a restarted daemon finds it."""
        os.makedirs(WORK, exist_ok=True)
        fd = os.open(f'{STATE}.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                     0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump({'state': self._state, 'key': self._key,
                       'mok_queued': self._mok_queued,
                       'message': self._message}, f)
        os.replace(f'{STATE}.new', STATE)

    def _warn(self, text):
        """Krytis (#1941): add a warning to the result instead of replacing
        an earlier one (an account that couldn't be created, then a Secure
        Boot step)."""
        self._message = f'{self._message} {text}'.strip()

    def _restore(self):
        try:
            with open(STATE) as f:
                saved = json.load(f)
        except (OSError, ValueError):
            return
        self._state = saved['state']
        self._key = saved['key']
        self._mok_queued = saved['mok_queued']
        self._message = saved['message']
        if self._state == 'preparing':
            self._state, self._key = 'idle', ''
        elif self._state == 'installing':
            self._state, self._message = 'failed', STOPPED
        log(f'restarted; the install is {self._state}')
        self._save()

    # -- signals ----------------------------------------------------------
    def InstallationFinished(self):
        GLib.idle_add(self._emit, 'InstallationFinished')

    def InstallationFailed(self, message, can_retry):
        GLib.idle_add(self._emit, 'InstallationFailed', '(sb)', (message, can_retry))

    def _progress(self, step, fraction):
        if step != self._step:
            log(step)
        self._step, self._fraction = step, float(fraction)
        GLib.idle_add(self._emit, 'Progress', '(sd)', (step, float(fraction)))

    # -- methods ----------------------------------------------------------
    def GetEncryptionBlocker(self):
        """Why the disk cannot be encrypted on this computer, or ''.

        Krytis (#1823 step 7): nothing; a passphrase always works.
        """
        return ''

    def GetEncryptionOptions(self):
        """Krytis (#1941): whether a TPM 2.0 is there, and the security keys
        plugged in, for the encryption page to offer."""
        return has_tpm2() and signed_payload(), fido2_devices()

    def GetDisks(self):
        return [(d.name, d.ident, d.model, d.transport, d.size,
                 d.has_data, d.problem) for d in installable_disks()]

    def GetSecureBootState(self):
        return secure_boot_enabled(), key_enrolled()

    def GetStatus(self):
        """state, step, fraction, recovery key, MOK enrolment queued, message.

        The state is idle, preparing, installing, finished or failed. The
        key is always empty on Krytis: the user's passphrase is the key.
        """
        key = self._key if self._state == 'finished' else ''
        return (self._state, self._step, self._fraction, key,
                self._mok_queued, self._message)

    def Install(self, device, ident, options):
        """Erase the disk `device` and install on it.

        `ident` is the identity GetDisks gave for it, so a disk that took
        over the name since then is not erased in its place.

        Options (Krytis, #1823 step 7 and #1941):
          encrypt      b  encrypt the disk (default true)
          passphrase   s  the LUKS passphrase, at least 8 characters
          fido2        b  enrol the plugged-in security key (default: one is)
          fido2-pin    s  its PIN, if it has one
          tpm2         b  also unlock with the TPM (default false)
          user-name    s  the first account; without it the installed
          real-name    s    system asks on its first boot instead
          password     s
          keymap       s  console and X keymap, such as "de" (optional)
          timezone     s  such as "Europe/Berlin" (optional)
        """
        with self._lock:
            if self._state != 'idle':
                raise Refused('An installation is already running.')
            encrypt = bool(options.get('encrypt', True))
            keys = fido2_devices() if encrypt else []
            settings = {
                'passphrase': str(options.get('passphrase', '')),
                'fido2': encrypt and bool(options.get('fido2', bool(keys))),
                'fido2-pin': str(options.get('fido2-pin', '')),
                'tpm2': encrypt and bool(options.get('tpm2', False)),
                'account': account_options(options),
                'keymap': str(options.get('keymap', '')),
                'timezone': str(options.get('timezone', '')),
            }
            # The image's password policy, as for the account password.
            weak = strength.refusal(settings['passphrase']) if encrypt else ''
            if weak:
                raise Refused(f'Choose another passphrase. {weak}.')
            if settings['tpm2'] and not signed_payload():
                raise Refused('TPM unlock requires a PCR-signed installed image.')
            if settings['tpm2'] and not has_tpm2():
                raise Refused(NO_TPM)
            if settings['fido2'] and not keys:
                raise Refused('Plug in your security key, or turn off security key unlock.')
            if settings['fido2'] and len(keys) > 1:
                # systemd-cryptenroll --fido2-device=auto needs exactly one,
                # and the disk would already be erased when it found out.
                raise Refused('Unplug all security keys but the one to use, or '
                              'turn off security key unlock.')
            settings['fido2-device'] = keys[0] if settings['fido2'] else ''
            if settings['keymap'] and settings['keymap'] not in keymaps():
                raise Refused(f'Unknown keymap: {settings["keymap"]}')
            if settings['timezone'] and settings['timezone'] not in timezones():
                raise Refused(f'Unknown time zone: {settings["timezone"]}')
            try:
                disk = disks.choose(installable_disks(), str(device),
                                    str(ident))
            except disks.Refused as refusal:
                raise Refused(str(refusal))
            # An unsigned image carries no key to enrol.
            want_sb = (bool(options.get('secure-boot', True))
                       and os.path.exists(CERT))
            self._settings = settings
            self._state = 'preparing'
            self._message = ''
            self._key = ''
            self._mok_queued = want_sb and not key_enrolled()
            self._save()
        log(f'installing on {disk.name} ({disk.model}, {disk.size} bytes), '
            f'{"encrypted" if encrypt else "not encrypted"}')
        threading.Thread(target=self._install, daemon=True,
                         args=(f'/dev/{disk.name}', disk.ident, encrypt,
                               want_sb)).start()

    def HandOver(self):
        """Dakota: end the live session so GDM runs initial setup.

        Krytis: refused. There is no GDM initial setup to hand over to, and
        this service creates the account itself (#1941), so the live
        session stays to show the result.
        """
        raise Refused('Handing over to account setup is not available on Krytis.')

    def Acknowledge(self):
        """The user has seen the result: forget it and stop."""
        if self._state != 'finished':
            raise Refused('The installation has not finished.')
        for path in (AUTOSTART, STATE):
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
        self._key = ''
        log('acknowledged; stopping')
        # After the reply is on its way.
        GLib.timeout_add(500, self._loop.quit)

    def Restart(self):
        if self._state in ('preparing', 'installing'):
            raise Refused('The installation is still running.')
        subprocess.Popen(['systemctl', 'reboot'])

    # -- the install ------------------------------------------------------
    def _install(self, disk, ident, encrypt, want_sb):
        blocker = block_sleep()  # Krytis (#2166)
        try:
            self._install_blocked(disk, ident, encrypt, want_sb)
        finally:
            unblock(blocker)

    def _install_blocked(self, disk, ident, encrypt, want_sb):
        try:
            esp, root, target = self._prepare(disk, ident, encrypt)
        except Exception as e:  # report every failure to the UI
            self._failed(e, can_retry=True)
            return
        try:
            self._state = 'installing'
            self._save()
            self._move(esp, root, target, want_sb)
        except Exception as e:
            self._failed(e, can_retry=False)
            return
        self._state = 'finished'
        self._save()
        log('finished')
        # The system is installed whether or not this works.
        start_flatpak_preinstall()
        self.InstallationFinished()

    def _failed(self, error, can_retry):
        traceback.print_exc()
        message = str(error) or type(error).__name__
        if can_retry:
            # Nothing of the session is on the disk yet.
            try:
                close_mapping()
            except Exception:
                traceback.print_exc()
            self._state, self._key = 'idle', ''
        else:
            message += '. Restart from the install media to try again.'
            self._state, self._message = 'failed', message
        self._step, self._fraction = '', 0.0
        self._save()
        log(f'failed: {message}')
        self.InstallationFailed(message, can_retry)

    def _prepare(self, disk, ident, encrypt):
        """Partition the disk, and encrypt and unlock it. Safe to repeat.

        Returns the ESP, the root partition and the device the filesystem
        goes on: the unlocked mapping, or the root partition itself when
        the disk is not encrypted.
        """
        self._progress('Preparing the disk', 0.02)
        # btrfs cannot remove a device that holds an active swap file, and
        # the session moves by removing the devices it runs from.
        for path in swap_files():
            run('swapoff', path)
        os.makedirs(f'{WORK}/repart.d', exist_ok=True)
        close_mapping()
        # Krytis (#1941): from here on the disk is its by-diskseq link.
        disk = check_disk(disk, ident)
        release_disk(disk)
        quiet('systemctl', 'stop', 'flatpak-preinstall.service')
        with open(f'{WORK}/repart.d/10-esp.conf', 'w') as f:
            f.write('[Partition]\nType=esp\nFormat=vfat\nSizeMinBytes=2G\n'
                    f'SizeMaxBytes=2G\nCopyFiles={live_esp()}:/\n')
        tpm2 = encrypt and self._settings['tpm2']
        fido2 = encrypt and self._settings['fido2']
        with open(f'{WORK}/repart.d/50-root.conf', 'w') as f:
            f.write(disks.root_partition(encrypt, tpm2))
        repart = ['systemd-repart', '--dry-run=no', '--empty=force',
                  f'--definitions={WORK}/repart.d', '--no-pager']
        if not encrypt:
            run(*repart, disk)
            run('udevadm', 'settle')
            esp, root = self._partitions(disk)
            return esp, root, root
        keyfile = f'{WORK}/key'
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            # Exactly the passphrase: no newline, or typing it would not match.
            os.write(fd, self._settings['passphrase'].encode())
            os.close(fd)
            if tpm2:
                # With Secure Boot off the late reseal must still unlock
                # outside enter-initrd. Only the replacement slot gets PCR 11.
                policy = (['--tpm2-pcrs=7', f'--tpm2-public-key={PCR_PIN}',
                           '--tpm2-public-key-pcrs=11'] if secure_boot_enabled()
                          else ['--tpm2-pcrs='])
                run(*repart, f'--key-file={keyfile}', '--tpm2-device=auto',
                    *policy, disk)
            else:
                run(*repart, f'--key-file={keyfile}', disk)
            run('udevadm', 'settle')
            esp, root = self._partitions(disk)
            if fido2:
                self._progress('Touch your security key', 0.08)
                self._enroll_fido2(root, keyfile)
            self._progress('Unlocking the new disk', 0.12)
            run('/usr/lib/systemd/systemd-cryptsetup', 'attach', MAPPING, root,
                keyfile, 'headless=1')
        finally:
            if os.path.exists(keyfile):
                os.unlink(keyfile)
        return esp, root, f'/dev/mapper/{MAPPING}'

    def _partitions(self, disk):
        """The ESP and root partition repart made, with grow-at-boot cleared."""
        parts = run('lsblk', '-ln', '-o', 'PATH', disk).split()[1:]
        if len(parts) != 2:
            raise RuntimeError(f'expected two partitions on {disk}, '
                               f'found {len(parts)}')
        # systemd-repart flags a root partition to be grown at boot, also
        # with GrowFileSystem=no. The filesystem fills it already, and on
        # an unencrypted root systemd-growfs-root.service would fail on
        # every boot: / is the composefs image, which cannot be grown.
        run('sfdisk', '--part-attrs', disk, '2', '')
        run('udevadm', 'settle')
        # Krytis (#1941): the partitions by instance too. /dev/sdb2 is reused
        # by the next disk plugged in; by-diskseq/<seq>-part2 names only this
        # disk's and disappears with it, so the enrollment, the move and the
        # ESP writes can't reach a replacement's partition.
        links = [f'{disk}-part{n}' for n in (1, 2)]
        for link, part in zip(links, parts):
            if os.path.realpath(link) != os.path.realpath(part):
                raise RuntimeError(f'{link} is not {part}; the disks of this '
                                   'computer changed.')
        return links

    def _enroll_fido2(self, root, keyfile):
        """Krytis (#1823 step 7): add a FIDO2 token to the root's LUKS header.

        The PIN, if the key has one, goes to systemd-cryptenroll as the
        cryptenroll.fido2-pin credential, never on the command line
        (docs/plans/2026-08-06-fido2-installer-enrollment.md). The initrd's
        krytis-fido2-root-unlock tries the token before the passphrase.
        """
        pin = self._settings['fido2-pin']
        creds = f'{WORK}/creds'
        os.makedirs(creds, mode=0o700, exist_ok=True)
        env = dict(os.environ)
        try:
            if pin:
                fd = os.open(f'{creds}/cryptenroll.fido2-pin',
                             os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o400)
                os.write(fd, pin.encode())
                os.close(fd)
                env['CREDENTIALS_DIRECTORY'] = creds
            run('systemd-cryptenroll', f'--unlock-key-file={keyfile}',
                f'--fido2-device={self._settings["fido2-device"]}',
                f'--fido2-with-client-pin={"yes" if pin else "no"}',
                '--fido2-with-user-presence=yes', root, env=env)
        finally:
            for name in os.listdir(creds):
                os.unlink(f'{creds}/{name}')

    def _finish_sealed(self, e, esp, target, digest, entry, rel, os_id, version):
        """Krytis (#1823 step 6): the ESP of a sealed install.

        What bootc install --bootloader systemd writes for a UKI image
        (bootc 1.17 setup_composefs_uki_boot): the UKI as
        EFI/Linux/bootc/bootc_composefs-<id>.efi, a "uki" entry, systemd-boot
        and the install-time loader.conf and Secure Boot keys. Then the shim
        chain and MOK request that krytis-fisherman's wrapper adds
        (live/src/krytis/secure-boot/krytis-post-install-secure-boot.sh).
        """
        image_id = digest.split(':', 1)[1]
        name = f'bootc_composefs-{image_id}.efi'
        run('mount', target, f'{WORK}/fs')
        try:
            uki = open(f'{WORK}/fs/{SEALED_MARKER}').read().strip()
            os.makedirs(f'{e}/EFI/Linux/bootc', exist_ok=True)
            shutil.copyfile(f'{WORK}/fs/composefs/objects/{uki}',
                            f'{e}/EFI/Linux/bootc/{name}.tmp')
            os.sync()
            os.rename(f'{e}/EFI/Linux/bootc/{name}.tmp', f'{e}/EFI/Linux/bootc/{name}')
            os.unlink(f'{WORK}/fs/{SEALED_MARKER}')
        finally:
            quiet('umount', f'{WORK}/fs')
        # The live kernel and initramfs: the UKI carries its own. The ISO has
        # either an unsigned live entry's directory or, since #1943, the signed
        # live UKI, which systemd-boot would otherwise list on the installed system.
        for d in os.listdir(f'{e}/EFI/Linux'):
            if d.startswith('bootc_composefs-'):
                shutil.rmtree(f'{e}/EFI/Linux/{d}')
        if os.path.exists(f'{e}/EFI/Linux/krytis-live.efi'):
            os.unlink(f'{e}/EFI/Linux/krytis-live.efi')
        with open(entry, 'w') as f:
            f.write(f'title {rel.get("PRETTY_NAME", rel.get("NAME", "Linux"))}\n'
                    f'version {version}\n'
                    f'uki /EFI/Linux/bootc/{name}\n'
                    f'sort-key bootc-{os_id.replace("_", "-")}-0\n')
        loader = '/usr/lib/systemd/boot/efi/systemd-bootx64.efi'
        os.makedirs(f'{e}/EFI/systemd', exist_ok=True)
        shutil.copyfile(loader, f'{e}/EFI/systemd/systemd-bootx64.efi')
        shutil.copyfile(loader, f'{e}/EFI/BOOT/BOOTX64.EFI')
        conf = '/usr/lib/bootc/install/systemd-boot/loader.conf'
        if os.path.exists(conf):
            shutil.copyfile(conf, f'{e}/loader/loader.conf')
        keys = '/usr/lib/bootc/install/secureboot-keys'
        if os.path.isdir(keys):
            shutil.copytree(keys, f'{e}/loader/keys', dirs_exist_ok=True)
        os.sync()
        # The shim chain, the firmware entry and the MOK request. A failure
        # here leaves a system that boots with Secure Boot off.
        disk = '/dev/' + run('lsblk', '-dno', 'PKNAME', esp).strip()
        part = run('lsblk', '-dno', 'PARTN', esp).strip()
        try:
            run('krytis-secure-boot', 'update', '--esp', e,
                '--loader', f'{e}/EFI/systemd/systemd-bootx64.efi',
                '--disk', disk, '--part', part, '--boot-next')
            word = run('krytis-secure-boot', 'enroll', '--if-needed', '--esp', e).strip()
            log(f'krytis-secure-boot enroll: {word}')
            if word in ('queued', 'pending'):
                self._mok_queued = True  # the screens show the note (#1942)
                status = json.loads(run('krytis-secure-boot', 'status', '--json', '--esp', e))
                self._warn('On the next start, choose "Enroll MOK" and type the '
                           f'password: {status.get("mok_password", "")}')
        except Exception as error:  # the install itself is complete
            log(f'krytis-secure-boot: {error}')
            self._warn("Secure Boot setup didn't finish. Turn Secure Boot off "
                             'before restarting, and run "sudo krytis-secure-boot update '
                             '&& sudo krytis-secure-boot enroll" once started.')
        os.sync()

    def _create_account(self):
        """Krytis (#1941): the first account, while the data moves.

        A failure doesn't stop the install: the installed system's first boot
        asks for the account instead (krytis-firstboot), and the message says
        so.
        """
        account = self._settings.get('account')
        if not account:
            return
        self._progress('Creating your account', 0.16)
        try:
            create_account(account)
            log(f'created account {account["user-name"]}')
        except Exception as error:
            log(f'account: {error}')
            self._warn("Your account couldn't be created. The computer "
                       'asks for it on its first start.')
        finally:
            account.pop('password', None)

    def _apply_locale(self):
        """Krytis (#1941): the keymap and time zone, written to the /etc the
        installed system keeps. Optional: without them the image's defaults
        stay, as krytis-firstboot leaves them when skipped.

        systemd-firstboot writes the files itself, as krytis-firstboot does.
        localectl and timedatectl don't work here: in the VM test timedated
        answered "Access denied" to this root service and localed wrote
        nothing. --force replaces the image's defaults (the factory
        vconsole.conf, the absolute link to UTC); without a value for the
        other settings it writes nothing else.
        """
        args = []
        if self._settings.get('keymap'):
            args.append(f'--keymap={self._settings["keymap"]}')
        if self._settings.get('timezone'):
            args.append(f'--timezone={self._settings["timezone"]}')
        if not args:
            return
        r = quiet('systemd-firstboot', '--force', '--welcome=no', *args)
        if r.returncode != 0:
            log(f'systemd-firstboot {" ".join(args)}: {(r.stderr or r.stdout).strip()}')

    def _prompt_keymap(self, esp):
        """Krytis (#1989): the chosen layout for the disk's start-up prompt.

        The initrd is sealed and the same everywhere, so its layout comes from
        the ESP. The screens take the passphrase in this layout, so a failure
        must not go unnoticed: the prompt would then be US.

        Plymouth needs XKBLAYOUT, which systemd-firstboot writes only for a keymap
        in kbd-model-map. For any other keymap the prompt stays US, and so does
        the screens' Encryption page (prompt_follows() there).
        """
        if not self._settings.get('keymap') or not os.path.exists(PROMPT_KEYMAP_UNIT):
            return
        try:
            with open('/etc/vconsole.conf') as f:
                lines = [l.strip().replace('"', '') for l in f]
            lines = [l for l in lines if PROMPT_KEYMAP_LINE.fullmatch(l)]
            # _apply_locale() only logs a failure; an old layout must not pass for the new.
            if f'KEYMAP={self._settings["keymap"]}' not in lines:
                raise RuntimeError('/etc/vconsole.conf has another keymap')
            if not any(l.startswith('XKBLAYOUT=') for l in lines):
                log('start-up prompt keymap: no XKB layout for this keymap; it stays US')
                return
            run('mount', esp, f'{WORK}/esp')
            try:
                path = f'{WORK}/esp/{PROMPT_KEYMAP_FILE}'
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w') as f:
                    f.write('\n'.join(lines) + '\n')
                os.sync()
            finally:
                quiet('umount', f'{WORK}/esp')
        except (OSError, RuntimeError) as error:
            log(f'start-up prompt keymap: {error}')
            self._warn("The start-up prompt's keyboard layout couldn't be set. "
                       'Type your passphrase as on a US keyboard.')

    def _move(self, esp, root, target, want_sb):
        self._progress('Moving this session to your disk', 0.15)
        before = fs_devices()
        run('btrfs', 'device', 'add', '-f', target, LIVE_FS)
        zram = [d for d in before if 'zram' in d]
        seed = [d for d in before if 'zram' not in d]
        for d in zram:
            run('btrfs', 'device', 'remove', d, LIVE_FS)
        self._create_account()
        for d in seed:
            total = max(before[d], 1)
            p = subprocess.Popen(['btrfs', 'device', 'remove', d, LIVE_FS],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True)
            while p.poll() is None:
                time.sleep(2)
                try:
                    left = fs_devices().get(d, 0)
                except RuntimeError:
                    continue
                done = 1 - min(left / total, 1)
                self._progress('Moving this session to your disk',
                               0.17 + 0.60 * done)
            if p.returncode != 0:
                raise RuntimeError('btrfs: ' + p.stderr.read().strip())
        run('btrfs', 'filesystem', 'label', LIVE_FS, 'root')
        for d in zram:
            try:
                with open(f'/sys/block/{os.path.basename(d)}/reset', 'w') as f:
                    f.write('1')
            except OSError:
                pass

        self._progress('Protecting system files', 0.78)
        os.makedirs(f'{WORK}/fs', exist_ok=True)
        run('mount', target, f'{WORK}/fs')
        try:
            repo = f'{WORK}/fs/composefs'
            objects = [os.path.join(d, name)
                       for d, _, files in os.walk(repo) for name in files]
            arg = struct.pack('IIIIQIIQ88x', 1, 2, 4096, 0, 0, 0, 0, 0)
            for n, p in enumerate(objects):
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                f = os.open(p, os.O_RDONLY)
                try:
                    fcntl.ioctl(f, FS_IOC_ENABLE_VERITY, arg)
                except FileExistsError:
                    pass
                finally:
                    os.close(f)
                if n % 4000 == 0:
                    self._progress('Protecting system files',
                                   0.78 + 0.12 * n / len(objects))
            run('bootc', 'internals', 'cfs', '--repo', repo,
                '--require-verity', 'fsck')
            for old_ref, new_ref in origin.configure_target(f'{WORK}/fs'):
                log(f'no NVIDIA GPU detected: switched update origin from '
                    f'{old_ref} to {new_ref}')
        finally:
            quiet('umount', f'{WORK}/fs')

        self._progress('Setting up startup', 0.92)
        with open('/proc/cmdline') as f:
            cmdline = f.read().split()
        digest = next(a for a in cmdline if a.startswith('composefs.digest='))
        digest = digest.split('=', 1)[1].lstrip('?')
        kargs = [a for a in cmdline
                 if not a.startswith(('initrd=', 'systemd.mask=', 'root=',
                                      'rootfstype=',
                                      'composefs.digest=', 'BOOT_IMAGE='))
                 # Krytis (#1823): keep rootflags=compress (#1719); the live
                 # entry's systemd.firstboot=no and serial consoles stay live-only.
                 and not a.startswith(('systemd.firstboot=', 'console='))
                 and a not in ('dakota.live', 'ro', 'rw')]
        kargs.insert(0, 'rw')
        kargs.append(f'composefs.digest={digest}')
        os.makedirs(f'{WORK}/esp', exist_ok=True)
        run('mount', esp, f'{WORK}/esp')
        try:
            e = f'{WORK}/esp'
            # Krytis (#1943): an ISO with the signed live UKI has no unsigned live
            # entry and no kernel directory, only EFI/Linux/krytis-live.efi.
            bootdir = next((d for d in os.listdir(f'{e}/EFI/Linux')
                            if d.startswith('bootc_composefs-')), None)
            junk = [f'{e}/loader/entries/dakota-live.conf',
                    f'{e}/Enroll Dakota Secure Boot key.cer',
                    f'{e}/Enroll Krytis Secure Boot key.cer']
            if bootdir:
                junk.append(f'{e}/EFI/Linux/{bootdir}/live.cpio')
            for path in junk:
                if os.path.exists(path):
                    os.unlink(path)
            os.makedirs(f'{e}/loader/entries', exist_ok=True)
            rel = os_release()
            os_id = rel.get('ID', 'bluefin').replace('-', '_')
            version = rel.get('VERSION_ID', '0')
            entry = f'{e}/loader/entries/bootc_{os_id}-{version}-0.conf'
            if sealed_marker(target):
                # Krytis (#1823 step 6): boot the image's signed UKI, as
                # bootc install does for a sealed image.
                self._finish_sealed(e, esp, target, digest, entry, rel, os_id, version)
            else:
                if not bootdir:
                    raise RuntimeError('The install media has no kernel for an unsealed '
                                       'image: its ESP holds only a signed live UKI.')
                with open(entry, 'w') as f:
                    f.write(f'title {rel.get("NAME", "Krytis")}\n'
                            f'version {version}\n'
                            f'linux /EFI/Linux/{bootdir}/vmlinuz\n'
                            f'initrd /EFI/Linux/{bootdir}/initrd\n'
                            f'options {" ".join(kargs)}\n'
                            f'sort-key bootc-{os_id.replace("_", "-")}-0\n')
        finally:
            quiet('umount', f'{WORK}/esp')

        self._progress('Finishing', 0.96)
        # The installed system must not log the live user in or start the
        # installer: dakota-live-cleanup.service removes them on its first
        # boot. This comes before the steps below, which may fail without
        # making the install any less complete.
        open(CLEANUP_MARKER, 'w').close()
        strip_autologin()
        self._apply_locale()
        if target != root:
            self._prompt_keymap(esp)
        if target != root and self._settings['tpm2'] and not secure_boot_enabled():
            partuuid = run('lsblk', '-dno', 'PARTUUID', root).strip()
            open('/etc/dakota-tpm-reseal-pending', 'w').close()
            enable_unit('dakota-tpm-reseal.service',
                        RESEAL_UNIT % f'/dev/disk/by-partuuid/{partuuid}')
        os.sync()
        release_media(seed)
        if want_sb and not key_enrolled():
            r = quiet('mokutil', '--ignore-keyring', '--import', CERT,
                      input=f'{MOK_PASSWORD}\n{MOK_PASSWORD}\n')
            if r.returncode == 0:
                quiet('mokutil', '--timeout', '-1')
            else:
                # The system is installed and boots; only the key is missing.
                log(f'mokutil --import: {(r.stderr or r.stdout).strip()}')
                self._mok_queued = False
                self._warn("Bluefin's Secure Boot key could not be "
                                 'queued for enrolment. Run "ujust '
                                 'enroll-secure-boot-key" after the restart.')
        self._progress('Done', 1.0)


def main():
    loop = GLib.MainLoop()
    installer = Installer(loop)

    def lost(conn, name):
        log(f'lost the bus name {name}')
        loop.quit()

    # Register the object before the name is ours, so no call finds it missing.
    Gio.bus_own_name(Gio.BusType.SYSTEM, BUS, Gio.BusNameOwnerFlags.NONE,
                     lambda conn, name: installer.register(conn), None, lost)
    loop.run()


if __name__ == '__main__':
    main()
