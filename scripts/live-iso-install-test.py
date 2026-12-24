#!/usr/bin/env python3
"""Install from the seed-and-migrate live ISO in QEMU and check the result (#1945).

    live-iso-install-test.py --iso ISO --work DIR --code OVMF_CODE --vars OVMF_VARS
                             [--encrypt] [--media disk|dvd] [--keep-vm]

Run by `mise run live-iso-install-test`, which resolves the firmware and the work
directory. Two boots:

  live       the ISO with Secure Boot off (its live kernel isn't signed until #1943)
             and an empty 40 GB target disk. Drives the installer service over D-Bus
             (gdbus), the way the screens will (#1942): refusals first, then an
             install with an account, keymap and time zone, plain or encrypted.
  installed  the target disk alone, on the live boot's varstore (so the NVRAM entry
             and the MOK request the installer made are there) with Microsoft's keys,
             Secure Boot ENFORCING and Krytis's certificate in MokList: the state
             after MokManager enrollment. Checks the retirement criteria in
             docs/design/live-installer.md: a UKI boot through shim, no change from
             `bootc upgrade --check`, no failed units.

Both boots get a root shell on the serial port from SMBIOS credentials
(getty.ttys.serial plus an autologin drop-in), so the signed command line isn't
touched. That shell is unauthenticated: disposable VMs only, and the socket lives
in the 0700 work directory (docs/skills/bootc-vm.md § An interactive root shell on
a sealed install with no account yet).

Exit status: 0 when every check passed, 1 otherwise. Each check prints
"CHECK PASS|FAIL: <name>".
"""
import argparse
import base64
import json
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time

# Throwaway credentials for a disposable VM, made fresh for each run. They only
# reach the guest through Serial.secret(), which never prints the command.
# y and z trade places between US and German keyboards; type_keys() knows no "_".
PASSPHRASE = "yz" + secrets.token_urlsafe(18).replace("_", "-")
ACCOUNT_SECRET = secrets.token_urlsafe(18)
SHORT_SECRET = secrets.token_hex(2)       # 4 characters: under the 8 the service wants
VALID_SECRET = secrets.token_urlsafe(12)
SHIM_LOCK_GUID = "605dab50-e046-4300-abb6-3dd810dd8b23"
# EFI_CERT_X509_GUID (a5c059a1-94e4-4aa7-87b5-ab155c2bf072) as stored, mixed-endian.
EFI_CERT_X509 = bytes.fromhex("a159c0a5e494a74a87b5ab155c2bf072")
CALL = ("gdbus call --system -d org.gnome.Installer1 -o /org/gnome/Installer "
        "-m org.gnome.Installer1.")
AUTOLOGIN = ("[Service]\nExecStart=\nExecStart=-/usr/bin/agetty --autologin root --noclear "
             "--keep-baud 115200,57600,38400,9600 %I $TERM\n")

results = []

# #2165: what a disk that was in use carries, put on the target before the real
# install, as Dakota's install test does (projectbluefin/dakota
# scripts/iso_install_guest.py USED_DISK). Run with the disk as $1 and the prefix
# of its partitions as $2. Two programs then keep it busy: a working directory on
# the mounted filesystem, and the plain volume held open.
USED_DISK = """set -eu
disk=$1 part=$2
mkdir -p /run/used/plain /run/used/raid /run/used/volume
parted --script "$disk" mklabel gpt mkpart plain 1MiB 1GiB mkpart raid-a 1GiB 2GiB \\
    mkpart raid-b 2GiB 3GiB mkpart luks 3GiB 6GiB mkpart lvm 6GiB 9GiB
udevadm settle
mkfs.ext4 -q -F "${part}1"
mount "${part}1" /run/used/plain
mdadm --create /dev/md/used --run --quiet --level=1 --raid-devices=2 --metadata=1.2 "${part}2" "${part}3"
udevadm settle
mkfs.ext4 -q -F /dev/md/used
mount /dev/md/used /run/used/raid
printf used | cryptsetup luksFormat --batch-mode --pbkdf pbkdf2 --pbkdf-force-iterations 1000 "${part}4" -
printf used | cryptsetup open "${part}4" used-luks -
pvcreate -q -ff -y /dev/mapper/used-luks
vgcreate -q used-on-luks /dev/mapper/used-luks
lvcreate -q -y -L 1G -n root used-on-luks
lvcreate -q -y -L 512M -n swap used-on-luks
mkfs.ext4 -q -F /dev/used-on-luks/root
mount /dev/used-on-luks/root /run/used/volume
mkswap -q /dev/used-on-luks/swap
swapon /dev/used-on-luks/swap
pvcreate -q -ff -y "${part}5"
vgcreate -q used-plain "${part}5"
lvcreate -q -y -L 1G -n data used-plain
udevadm settle
(cd /run/used/plain && setsid -f sleep 7777 </dev/null >/dev/null 2>&1)
setsid -f sh -c 'exec 3</dev/used-plain/data; exec sleep 7778' </dev/null >/dev/null 2>&1
"""


def use_disk(ser, disk):
    """Put USED_DISK on /dev/<disk>. False when the guest couldn't build it."""
    script = base64.b64encode(USED_DISK.encode()).decode()
    st, out = ser.sh(f"echo {script} | base64 -d > /run/used-disk.sh && "
                     f"bash /run/used-disk.sh /dev/{disk} /dev/{disk} 2>&1 | tail -5", timeout=300,
                     show=False)
    st2, types = ser.sh(f"lsblk -ln -o TYPE /dev/{disk} | sort | uniq -c | tr -s ' \\n' ' '; "
                        "pgrep -c -f 'sleep 777[78]'")
    return check("target made into a used disk: mounts, RAID, LVM on LUKS with swap, "
                 "plain LVM, two programs holding it (#2165)",
                 st == 0 and "raid1" in types and "crypt" in types and "lvm" in types
                 and types.strip().endswith("2"), (out.strip() + " | " + types.strip())[-300:])


# #1294: btrfs-progs' mkfs wiped old signatures with buffered writes and then discarded
# the disk, which dropped them from the page cache. On a disk that ignores the discard,
# as QEMU's does by default, both LUKS2 headers survived next to the new btrfs, and a
# reinstall over an encrypted disk failed. elements/overrides/btrfs-progs.bst has the fix.
# Run with the disk as $1. "trimmed" says mkfs took the discard path; without it the
# check proves nothing.
OLD_LUKS = """set -u
printf pw | cryptsetup luksFormat -q --type luks2 --pbkdf pbkdf2 --pbkdf-force-iterations 1000 --key-file=- "$1"
echo "before=$(blkid -p -o value -s TYPE "$1")"
mkfs.btrfs -f -L root "$1" 2>&1 | grep -q 'Performing full device TRIM' && echo trimmed=yes || echo trimmed=no
echo 3 >/proc/sys/vm/drop_caches
echo "after=$(blkid -p -o value -s TYPE "$1" 2>&1)"
echo "luks=$(wipefs -n "$1" | grep -c crypto_LUKS)"
wipefs -aq "$1"
"""


def old_luks_erased(ser, disk):
    script = base64.b64encode(OLD_LUKS.encode()).decode()
    _, out = ser.sh(f"echo {script} | base64 -d | bash -s /dev/{disk}", timeout=120, show=False)
    facts = dict(re.findall(r"^(\w+)=(.*?)\r?$", out, flags=re.M))
    check("mkfs.btrfs erases an old LUKS signature on a disk that ignores discards (#1294)",
          facts == {"before": "crypto_LUKS", "trimmed": "yes", "after": "btrfs", "luks": "0"},
          str(facts) if facts else out.strip()[-300:])


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"CHECK {'PASS' if ok else 'FAIL'}: {name} {detail}".rstrip(), flush=True)
    return ok


# ---------------------------------------------------------------- serial shell

class Serial:
    """A root shell on the VM's serial socket."""

    def __init__(self, path, timeout=60):
        end = time.time() + timeout
        while True:
            try:
                self.s = socket.socket(socket.AF_UNIX)
                self.s.connect(path)
                break
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(1)
        self.s.settimeout(1)
        self.buf = b""
        self.n = 0

    def read(self):
        try:
            data = self.s.recv(65536)
        except socket.timeout:
            return b""
        self.buf += data
        return data

    def send(self, text):
        self.s.sendall(text.encode())

    def wait(self, pattern, timeout):
        rx = re.compile(pattern.encode())
        end = time.time() + timeout
        while time.time() < end:
            m = rx.search(self.buf)
            if m:
                out = self.buf[:m.end()]
                self.buf = self.buf[m.end():]
                return out.decode(errors="replace")
            if not self.read():
                time.sleep(0.2)
        raise TimeoutError(f"no {pattern!r} after {timeout}s; tail: {self.buf[-600:]!r}")

    def _run(self, cmd, timeout):
        self.n += 1
        tag = f"ZZ{self.n}QQ"
        # The quotes keep the echoed command line from matching the tag.
        self.send(f"{cmd}; echo {tag[:2]}''{tag[2:]} $?\r")
        out = self.wait(rf"{tag} (\d+)\r?\n", timeout)
        status = int(re.search(rf"{tag} (\d+)", out).group(1))
        body = out[:out.rfind(tag)]
        body = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", body)  # OSC 3008 marks
        body = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", body)
        body = re.sub(r"^\[root@[^\]]*\][#$] ?", "", body, flags=re.M)
        return status, body

    def sh(self, cmd, timeout=120, show=True):
        """Run cmd in the root shell; return (exit status, output)."""
        status, body = self._run(cmd, timeout)
        if show:
            print(f"$ {cmd}\n{body.rstrip()}\n[exit {status}]", flush=True)
        return status, body

    def secret(self, label, cmd, timeout=120):
        """Like sh() for a command that carries a credential: only label is printed.
        The shell runs with echo off (root_prompt), so the output doesn't repeat it."""
        status, body = self._run(cmd, timeout)
        print(f"$ {label}\n{body.rstrip()}\n[exit {status}]", flush=True)
        return status, body

    def root_prompt(self, timeout=400):
        """Wait for the autologin shell, then make it quiet and wide."""
        self.wait(r"root@[^\n]*[#$] ", timeout)
        self.send("stty -echo cols 250; export PAGER=cat SYSTEMD_PAGER=cat "
                  "SYSTEMD_COLORS=0 TERM=dumb\r")
        time.sleep(1)
        self.read()
        self.buf = b""


# ---------------------------------------------------------------- the VM

def executable(name):
    """The absolute path of a tool on PATH, or exit."""
    path = shutil.which(name)
    if not path or not os.path.isabs(path) or not os.access(path, os.X_OK):
        sys.exit(f"ERROR: {name} not found on PATH")
    return os.path.realpath(path)


def regular_file(path):
    path = os.path.realpath(path)
    if not stat.S_ISREG(os.stat(path).st_mode):
        sys.exit(f"ERROR: {path} is not a regular file")
    return path


def private_dir(path):
    """The work directory: ours, 0700, not a symlink (it holds a root shell's socket)."""
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        sys.exit(f"ERROR: {path} must be a directory owned by you with mode 0700")
    return os.path.realpath(path)


class VM:
    def __init__(self, args):
        self.a = args
        self.w = private_dir(args.work)
        self.iso = regular_file(args.iso)
        self.code = regular_file(args.code)
        self.template = regular_file(args.vars)
        self.qemu = executable("qemu-system-x86_64")
        self.fw_vars = executable("virt-fw-vars")
        self.tpm = None
        self.cert = None
        self.live_secure_boot = False
        self.prompt_keymap = False

    def path(self, name):
        return os.path.join(self.w, name)

    def vars(self, *edits, src=None):
        subprocess.run([self.fw_vars, "-i", src or self.template, "-o", self.path("vars.fd"), *edits],
                       check=True, capture_output=True)

    def start(self, name, with_iso, graphical=False):
        """graphical: the root shell on a USB serial adapter. OVMF makes a serial port or
        a virtio console one of its own consoles, the system then uses it as one too, and
        Plymouth shows its prompt as text, which real machines don't."""
        tty = "ttyUSB0" if graphical else "ttyS0"
        for f in ("ser.sock", "mon.sock", "serial-" + name + ".log", "qemu.pid"):
            if os.path.exists(self.path(f)):
                os.unlink(self.path(f))
        dropin = base64.b64encode(AUTOLOGIN.encode()).decode()
        cmd = [
            self.qemu, "-name", f"krytis-live-iso-test-{name}",
            "-machine", "q35,smm=on,accel=kvm",
            "-global", "driver=cfi.pflash01,property=secure,value=on",
            "-cpu", "host", "-smp", "4", "-m", "6144",
            "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={self.code}",
            "-drive", f"if=pflash,format=raw,unit=1,file={self.path('vars.fd')}",
        ]
        if self.a.tpm:
            # A fresh process per QEMU connection, preserving the TPM's NV state.
            state = self.path("state")
            os.makedirs(state, exist_ok=True)
            sock = self.path("swtpm.sock")
            if os.path.exists(sock):
                os.unlink(sock)
            self.tpm = subprocess.Popen([executable("swtpm"), "socket", "--tpm2",
                                         "--tpmstate", f"dir={state}",
                                         "--ctrl", f"type=unixio,path={sock}"])
            for _ in range(100):
                if os.path.exists(sock):
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError("swtpm socket did not appear")
            cmd += ["-chardev", f"socket,id=tpm,path={sock}",
                    "-tpmdev", "emulator,id=tpm0,chardev=tpm", "-device", "tpm-tis,tpmdev=tpm0"]
        if with_iso:
            if self.a.media == "dvd":
                # A SATA DVD drive, as virtual machine apps attach an ISO: 2048-byte
                # sectors, so the kernel can't read the partition table (#1947).
                cmd += ["-drive", f"if=none,id=iso,media=cdrom,format=raw,readonly=on,file={self.iso}",
                        "-device", "ide-cd,drive=iso,bootindex=1"]
            else:
                cmd += ["-drive", f"if=virtio,format=raw,readonly=on,file={self.iso}"]
        cmd += [
            "-drive", f"if=virtio,format=raw,file={self.path('target.raw')}",
            "-device", "virtio-vga", "-display", "none",
            "-chardev", f"socket,id=ser0,path={self.path('ser.sock')},server=on,wait=off,"
                        f"logfile={self.path('serial-' + name + '.log')}",
            *(["-serial", "none", "-device", "qemu-xhci",
               "-device", "usb-serial,chardev=ser0"] if graphical else ["-serial", "chardev:ser0"]),
            "-smbios", f"type=11,value=io.systemd.credential:getty.ttys.serial={tty}",
            "-smbios", "type=11,value=io.systemd.credential.binary:"
                       f"systemd.unit-dropin.serial-getty@{tty}.service={dropin}",
            "-monitor", f"unix:{self.path('mon.sock')},server,nowait",
            "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0",
            "-daemonize", "-pidfile", self.path("qemu.pid"),
        ]
        subprocess.run(cmd, check=True)
        return Serial(self.path("ser.sock"))

    def screenshot(self, name):
        """The VM's screen as a PPM in the work directory, kept with --keep."""
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(self.path("mon.sock"))
            s.sendall(f"screendump {self.path(name)}\n".encode())
            time.sleep(2)

    def type_keys(self, text, german):
        """Press the keys that give text on a German or US keyboard, then Enter: a real
        keyboard's way in, through the guest's own layout. Letters, digits and '-'."""
        moved = {"y": "z", "z": "y", "-": "slash"} if german else {"-": "minus"}
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(self.path("mon.sock"))
            for c in text:
                key = moved.get(c.lower(), c.lower())
                s.sendall(f"sendkey {'shift-' if c.isupper() else ''}{key}\n".encode())
                time.sleep(0.2)
            s.sendall(b"sendkey ret\n")
            time.sleep(0.5)

    def pid(self):
        try:
            return int(open(self.path("qemu.pid")).read())
        except (OSError, ValueError):
            return None

    def wait_off(self, timeout=180):
        pid = self.pid()
        end = time.time() + timeout
        while pid and os.path.exists(f"/proc/{pid}") and time.time() < end:
            time.sleep(2)
        self.stop()

    def stop(self):
        pid = self.pid()
        if pid and os.path.exists(f"/proc/{pid}"):
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(self.path("mon.sock"))
                s.sendall(b"quit\n")
                s.close()
            except OSError:
                os.kill(pid, 15)
            time.sleep(2)
        if self.tpm:
            self.tpm.terminate()
            self.tpm.wait()
            self.tpm = None


def options(**kw):
    """A GVariant a{sv} literal for gdbus."""
    def v(x):
        return ("<true>" if x else "<false>") if isinstance(x, bool) else "<'" + x + "'>"
    return '"{' + ", ".join(f"'{k}': {v(x)}" for k, x in kw.items()) + '}"'


# ---------------------------------------------------------------- the two boots

def as_live(cmd):
    """cmd in the live user's session, for the root shell."""
    script = base64.b64encode(cmd.encode()).decode()
    return ("systemd-run --quiet --pipe --wait --collect --uid=live "
            "-E XDG_RUNTIME_DIR=/run/user/900 "
            "-E DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/900/bus "
            f"bash -c 'eval \"$(echo {script} | base64 -d)\"' 2>&1")


def live_desktop(vm, ser):
    """The live session looks like a new account's, and can't lock (#2160)."""
    home = "/var/home/live"
    out = ""
    for _ in range(24):  # Noctalia writes the theme once the session is up
        st, out = ser.sh(f"cat {home}/.config/gtk-4.0/gtk.css {home}/.config/gtk-4.0/noctalia.css "
                         f"{home}/.config/umbriel/config.toml", show=False)
        if st == 0 and "[include.optional]" in out:
            break
        time.sleep(5)
    # #ea9a97 is Rose Pine Moon's primary colour (files/noctalia-skel).
    check("Noctalia wrote Krytis's GTK 4 theme for the live user (#2160)",
          "noctalia.css" in out and "#ea9a97" in out.lower(), out.strip()[:200])
    check("Umbriel includes Noctalia's palette in the live session",
          "/etc/xdg/umbriel/config.toml" in out and '"noctalia.toml"' in out)
    # Noctalia answers only after it has started. This VM has no Bluetooth, where a
    # synchronous BlueZ call used to hold that up for 25 s (#2231).
    ser.sh("for i in $(seq 90); do ls /run/user/900/noctalia-wayland-*.sock 2>/dev/null && break; "
           "sleep 1; done", timeout=120)
    # From the process's start to its IPC socket, which it opens once it's ready.
    st, out = ser.sh("sock=$(stat -c %Y /run/user/900/noctalia-wayland-*.sock) && "
                     "age=$(ps -o etimes= -p $(pgrep -o -x noctalia)) && "
                     "echo started-in=$((sock - $(date +%s) + age))")
    took = re.search(r"started-in=(-?\d+)", out)
    check("Noctalia starts without waiting for Bluetooth (#2231)",
          took and int(took.group(1)) < 20, out.strip()[-200:])
    st, out = ser.sh(as_live("noctalia msg session lock"))
    check("the live session can't be locked", "lock screen disabled" in out, out.strip()[:200])
    # GTK reads the theme once, at start, so a window that opened too early keeps
    # Adwaita's colours. #232136 is the themed window background.
    themed = 0
    for _ in range(12):
        vm.screenshot("live-desktop.ppm")
        with open(vm.path("live-desktop.ppm"), "rb") as f:
            shot = f.read()
        pixels = shot.split(b"\n", 3)[-1]  # after P6, the size and the depth
        themed = sum(pixels[i:i + 3] == b"\x23\x21\x36" for i in range(0, len(pixels), 3))
        if themed > 100000:
            break
        time.sleep(5)
    check("the installer window is open, in Noctalia's colours", themed > 100000,
          f"{themed} pixels of #232136")


def live(vm, ser, encrypt):
    ser.root_prompt()
    if vm.live_secure_boot:
        st, out = ser.sh("mokutil --sb-state; bootctl status 2>/dev/null | grep -E 'Stub:|Current Entry'")
        check("live session booted with Secure Boot enforcing", "SecureBoot enabled" in out,
              out.strip()[:200])
        check("live session booted the signed live UKI", "krytis-live.efi" in out, out.strip()[:200])
    # The volume docs/secure-boot-enrollment.md tells people to pick in MokManager.
    st, out = ser.sh("lsblk -nro FSTYPE,LABEL | grep vfat")
    check("the ISO's boot volume is named KRYTIS", "vfat KRYTIS" in out, out.strip()[:200])
    if vm.a.media == "dvd":
        # One loop device on the drive, still after switch-root: a second one would
        # carry the same labels and PARTUUIDs.
        st, out = ser.sh("udevadm settle; losetup -l -n -O NAME,BACK-FILE; "
                         "findmnt -no SOURCE /sysroot; readlink -f /dev/disk/by-label/dakota-live")
        # The backing file reads "/sr0": its path inside devtmpfs.
        attached = re.findall(r"/dev/loop\d+ +\S*/sr0\b", out)
        check("the disc is attached exactly once", len(attached) == 1, out.strip()[:300])
    # #510: zram0 is the live root's writable device, and the image's own
    # zram-generator.conf names it as swap. LIVE_MASKS has to keep the two apart.
    # From sysfs: / is a composefs mount, which btrfs-progs refuses.
    st, out = ser.sh("ls -d /sys/fs/btrfs/*/devices/zram0")
    check("zram0 is part of the live root's btrfs", st == 0, out.strip()[:200])
    st, out = ser.sh("tail -n +2 /proc/swaps")
    check("the live session has no swap", st == 0 and not out.strip(), out.strip()[:200])
    st, out = ser.sh("systemctl show -P LoadState dev-zram0.swap systemd-zram-setup@zram0.service")
    check("zram0's swap units are masked", out.split() == ["masked", "masked"], out.strip()[:200])
    st, out = ser.sh("gdbus introspect --system -d org.gnome.Installer1 "
                     "-o /org/gnome/Installer | grep -E 'Get|Install'")
    check("service answers introspection", st == 0 and "GetEncryptionOptions" in out)
    st, out = ser.sh(f"{CALL}GetDisks")
    m = re.search(r"\('(vd[a-z])', '([^']*)'", out)
    if not check("GetDisks lists the target", st == 0 and m, out.strip()[:200]):
        return False
    disk, ident = m.group(1), m.group(2)

    live_desktop(vm, ser)

    # Krytis's db certificate, from the live root (the same image the disk gets),
    # for the installed boot's MokList.
    st, out = ser.sh("base64 -w0 /usr/lib/krytis/secure-boot/krytis-db.cer", show=False)
    cert = re.sub(r"\s", "", out)
    der = base64.b64decode(cert)
    with open(vm.path("krytis-db.cer"), "wb") as f:
        f.write(der)
    vm.cert = der
    check("Krytis db certificate read from the live root", st == 0 and len(cert) > 100)

    # Authorization and refusals, before anything is erased.
    nobody = "setpriv --reuid=65534 --regid=65534 --clear-groups "
    st, out = ser.sh(f"{nobody}{CALL}GetStatus 2>&1")
    check("a non-admin caller is refused", st != 0 and "AccessDenied" in out, out.strip()[:160])
    # The destructive call, with a valid disk identity: refused before the disk is touched.
    st, out = ser.sh(f"{nobody}{CALL}Install {disk} '{ident}' {options(encrypt=False)} 2>&1")
    check("a non-admin Install is refused", st != 0 and "AccessDenied" in out, out.strip()[:160])
    st, out = ser.sh(f"lsblk -nro NAME /dev/{disk} | wc -l")
    check("the target is still untouched", out.strip() == "1", out.strip())
    st, out = ser.sh(f"{CALL}Install {disk} 'x|y|z|1' {options(encrypt=False)} 2>&1")
    check("a changed disk identity is refused", st != 0 and "changed" in out, out.strip()[:160])
    st, out = ser.secret("Install, encrypted, with a 4-character passphrase",
                         f"{CALL}Install {disk} '{ident}' "
                         f"{options(encrypt=True, passphrase=SHORT_SECRET, fido2=False)} 2>&1")
    check("a short passphrase is refused", st != 0 and "8 characters" in out, out.strip()[:160])
    # homectl would refuse it too, but only once the disk is erased (#2161).
    st, out = ser.secret("Install with a 4-character account password",
                         f"{CALL}Install {disk} '{ident}' "
                         + options(encrypt=False, password=SHORT_SECRET, **{"user-name": "ada"})
                         + " 2>&1")
    check("a weak account password is refused", st != 0 and "8 characters" in out,
          out.strip()[:160])
    st, out = ser.secret("Install, encrypted, with FIDO2 and no security key",
                         f"{CALL}Install {disk} '{ident}' "
                         f"{options(encrypt=True, passphrase=VALID_SECRET, fido2=True)} 2>&1")
    check("FIDO2 without a security key is refused", st != 0 and "security key" in out,
          out.strip()[:160])

    old_luks_erased(ser, disk)
    if not use_disk(ser, disk):
        return False

    opts = options(encrypt=encrypt, passphrase=PASSPHRASE if encrypt else "", fido2=False,
                   tpm2=vm.a.tpm, keymap="de", timezone="Europe/Stockholm",
                   **{"user-name": "ada", "real-name": "Ada Lovelace",
                      "password": ACCOUNT_SECRET})
    start = time.time()
    st, out = ser.secret(f"Install {'encrypted' if encrypt else 'plain'}, account ada, "
                         "keymap de, Europe/Stockholm", f"{CALL}Install {disk} '{ident}' {opts} 2>&1")
    if not check("Install accepted", st == 0, out.strip()[:160]):
        return False
    state = ""
    inhibited = None  # #2166: the daemon's sleep/shutdown lock, seen while it works
    while time.time() - start < 1500:
        time.sleep(15)
        st, out = ser.sh(f"{CALL}GetStatus", show=False)
        m = re.search(r"\('(\w+)', '([^']*)', ([\d.]+)", out)
        if m:
            state = m.group(1)
            print(f"  {int(time.time() - start):4d}s {state} {float(m.group(3)):.2f} {m.group(2)}",
                  flush=True)
        if inhibited is None and state in ("preparing", "installing"):
            st, out = ser.sh("systemd-inhibit --list --no-pager", show=False)
            inhibited = out
        if state in ("finished", "failed") or (state == "idle" and time.time() - start > 30):
            break
    minutes = (time.time() - start) / 60
    ser.sh(f"{CALL}GetStatus")
    if not check("install finished", state == "finished", f"in {minutes:.1f} min"):
        ser.sh("journalctl -b -u dakota-installer --no-pager | tail -40")
        return False
    check("sleep and shutdown blocked while installing (#2166)",
          inhibited is not None and "Krytis installer" in inhibited
          and "handle-lid-switch" in inhibited and "block" in inhibited,
          (inhibited or "never sampled").strip()[-300:])
    if vm.a.media == "dvd":
        st, out = ser.sh("losetup -l -n -O NAME,BACK-FILE; eject /dev/sr0 && echo EJEC''TED")
        check("the disc is released and can be ejected",
              "/sr0" not in out and "EJECTED" in out, out.strip()[:300])
    st, out = ser.sh("systemd-inhibit --list --no-pager")
    check("the block is gone once the install finished", "Krytis installer" not in out)
    st, out = ser.sh("pgrep -a -f 'sleep 777[78]'; journalctl -b -u dakota-installer "
                     "--no-pager -o cat | grep -E '^ended '")
    check("the programs holding the used disk were ended (#2165)",
          "sleep 7777" not in out and "sleep 7778" not in out and out.count("ended ") >= 2,
          out.strip()[-300:])
    st, out = ser.sh(f"lsblk -ln -o NAME,TYPE /dev/{disk}; ls /dev/md 2>&1; "
                     "vgs --noheadings -o vg_name 2>/dev/null")
    check("nothing of the used disk is left",
          not re.search(r"raid1|used-|md/used", out) and "lvm" not in out, out.strip()[-300:])
    st, out = ser.sh("homectl list --no-legend")
    check("account ada created", "ada" in out)
    # What the last page's apps note reads (#2161): the unit while it runs, then its result.
    st, out = ser.sh("systemctl show dakota-flatpak-preinstall.service -p LoadState --value; "
                     "cat /run/dakota-installer/apps-result")
    check("the image's apps are being installed, or their result is recorded",
          re.search(r"^(loaded|success)\s*$", out, flags=re.M), out.strip()[:200])
    st, out = ser.sh("cat /etc/vconsole.conf; readlink /etc/localtime")
    check("keymap and time zone written", "KEYMAP=de" in out and "Europe/Stockholm" in out)
    # #1989: the start-up prompt's layout, on the ESP. An image from before it has a US prompt.
    st, _ = ser.sh("test -e /usr/lib/systemd/system/krytis-initrd-keymap.service")
    vm.prompt_keymap = st == 0
    if vm.prompt_keymap:
        st, out = ser.sh(f"d=$(mktemp -d); mount -r /dev/{disk}1 $d && "
                         "cat $d/loader/credentials/krytis.vconsole.cred; umount $d; rmdir $d")
        # A plain install has no passphrase prompt, so the installer writes no layout for one.
        if encrypt:
            check("start-up prompt's keymap on the ESP",
                  "KEYMAP=de" in out and "XKBLAYOUT=de" in out, out.strip()[:200])
        else:
            check("no start-up prompt keymap on the ESP of a plain install",
                  "No such file or directory" in out and "KEYMAP=" not in out, out.strip()[:200])
    else:
        print("  this image has no krytis-initrd-keymap: the start-up prompt is US", flush=True)
    st, out = ser.sh(f"cryptsetup isLuks /dev/{disk}2")
    check("root is LUKS" if encrypt else "root is not LUKS", (st == 0) == encrypt)
    st, out = ser.sh("efibootmgr | grep -i krytis")
    check("firmware entry for the shim chain", "StarlitOS Krytis" in out, out.strip()[:200])
    # The installer queued exactly Krytis's certificate for MokManager. The installed
    # boot stands in for the user enrolling it (MokNew dropped, MokList set).
    # MokNew is an EFI_SIGNATURE_LIST sequence: compare the certificate bytes and count
    # the X.509 entries, rather than trusting a fingerprint.
    var = f"/sys/firmware/efi/efivars/MokNew-{SHIM_LOCK_GUID}"
    st, out = ser.sh(f"if [ -e {var} ]; then base64 -w0 {var}; else echo ABSENT; fi", show=False)
    if st == 0 and out.strip() == "ABSENT":
        mok_new = b""
    else:
        # Present: it has to be readable and decodable, or the check fails.
        try:
            mok_new = base64.b64decode(re.sub(r"\s", "", out), validate=True)[4:] if st == 0 else None
        except ValueError:
            mok_new = None
        if not mok_new:
            mok_new = None
    x509_lists = (mok_new or b"").count(EFI_CERT_X509)
    if vm.live_secure_boot:
        # Krytis's certificate is already in MokList (--live-secure-boot), so the
        # installer must see the machine as trusted and queue nothing.
        check("no MOK request: Krytis's certificate is already trusted",
              mok_new == b"", "absent" if mok_new == b"" else "present or unreadable")
    else:
        check("MOK request queued for Krytis's certificate",
              mok_new and vm.cert is not None and vm.cert in mok_new and x509_lists == 1,
              f"{len(mok_new or b'')} bytes, {x509_lists} X.509 list(s)")
    ser.send("sync; systemctl poweroff\r")
    return True


def graphical_prompt(vm, ser):
    """Unlock at Plymouth's graphical prompt, whose layout comes from XKBLAYOUT. The
    text prompt in installed() has the console's, from KEYMAP (#1989)."""
    # The spinner moves until the prompt is there: the same screen for 9 s is the prompt.
    time.sleep(20)
    last, same = b"", 0
    for _ in range(40):
        vm.screenshot("prompt-graphical.ppm")
        with open(vm.path("prompt-graphical.ppm"), "rb") as f:
            shot = f.read()
        same = same + 1 if shot == last else 0
        last = shot
        if same == 3:
            break
        time.sleep(1)
    check("graphical start-up prompt shown", same == 3, "see prompt-graphical.ppm")
    vm.type_keys(PASSPHRASE, german=vm.prompt_keymap)
    ser.root_prompt(200)
    st, out = ser.sh("cat /sys/class/tty/console/active; findmnt -no SOURCE /sysroot")
    check("graphical prompt unlocked from a "
          f"{'German' if vm.prompt_keymap else 'US'} keyboard",
          not re.search(r"ttyS|hvc", out) and "/dev/mapper/root" in out, out.strip())
    ser.send("sync; systemctl poweroff\r")


def installed(vm, ser, encrypt):
    if encrypt and not vm.a.tpm:
        ser.wait(r"(?i)passphrase for", 400)
        time.sleep(2)
        vm.screenshot("prompt.ppm")
        # On the keyboard, not the serial port, which has no layout (#1989). The passphrase
        # has a y and a z, so in the wrong layout it doesn't unlock and no root prompt comes.
        vm.type_keys(PASSPHRASE, german=vm.prompt_keymap)
    ser.root_prompt(400)
    if encrypt and not vm.a.tpm:
        check("start-up prompt unlocked from a "
              f"{'German' if vm.prompt_keymap else 'US'} keyboard", True)
    st, out = ser.sh("systemctl is-system-running --wait", timeout=300)
    st, out = ser.sh("mokutil --sb-state")
    check("Secure Boot enforcing", "SecureBoot enabled" in out, out.strip())
    st, out = ser.sh("mokutil --list-new 2>&1")
    check("no MOK request left", "Fingerprint" not in out, out.strip()[:160])
    st, out = ser.sh("krytis-secure-boot status --json")
    try:
        sb = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        sb = {}
    check("booted through shim, trusted by MOK",
          sb.get("booted_via_shim") == "yes" and sb.get("trust") == "mok" and sb.get("sealed") == "yes",
          json.dumps(sb))
    st, out = ser.sh("bootc status --format=json")
    booted = {}
    try:
        booted = json.loads(out[out.index("{"):out.rindex("}") + 1])["status"]["booted"]
        boot_type = booted.get("composefs", {}).get("bootType")
        image = booted["image"]["image"]["image"]
    except (ValueError, KeyError, TypeError):
        boot_type, image = None, None
    check("bootc: UKI boot of the sealed image", boot_type == "Uki" and image and "sealed" in image,
          f"{boot_type} {image}")
    if vm.a.tpm:
        # A disposable PCR key requires a local test build. Its manifest
        # differs from the public update channel by construction.
        with open(regular_file(os.path.splitext(vm.iso)[0] + ".json")) as metadata:
            expected = json.load(metadata)
        check("installed manifest matches the TPM fixture",
              booted.get("image", {}).get("imageDigest") == expected["manifest_digest"])
        check("installed verity digest matches the TPM fixture",
              booted.get("composefs", {}).get("verity") == expected["image_id"])
    else:
        st, out = ser.sh("bootc upgrade --check 2>&1 | tail -3", timeout=300)
        check("bootc upgrade --check: no changes", "No changes in" in out, out.strip())
    st, out = ser.sh("systemctl --failed --no-legend --plain")
    failed = out.strip()
    if failed:
        # The disk is gone after the run: say why here.
        ser.sh("for u in $(systemctl --failed --no-legend --plain | cut -d' ' -f1); do "
               "systemctl status --no-pager -n0 $u; journalctl -b --no-pager -u $u; done; "
               "coredumpctl list --no-pager; journalctl -b --no-pager | "
               "grep -iE 'segfault|plymouth|traps:' | tail -40")
    check("no failed units", st == 0 and not failed, failed)
    st, out = ser.sh("homectl list --no-legend; getent passwd live || echo NO-LIVE")
    check("ada exists and the live user is gone", "ada" in out and "NO-LIVE" in out)
    st, out = ser.sh("cat /etc/vconsole.conf; timedatectl show -p Timezone --value")
    check("keymap and time zone kept", "KEYMAP=de" in out and "Europe/Stockholm" in out)
    # The graphical side of the keymap (#1957). Umbriel takes the layout from localed's
    # X11Layout, and noctalia-greeter's compositor from XKBLAYOUT in /etc/vconsole.conf;
    # systemd-firstboot --keymap writes both.
    st, out = ser.sh("localectl status | grep -i 'X11 Layout'")
    check("localed's X11 layout is de", re.search(r"X11 Layout:\s*de\b", out), out.strip())
    # Umbriel itself: a headless instance, in its own runtime directory, logs the keymap
    # it chose at its default log level. timeout ends it; it reads the keymap at startup.
    st, out = ser.sh("d=$(mktemp -d) && timeout 15 env XDG_RUNTIME_DIR=$d WLR_BACKENDS=headless "
                     "WLR_LIBINPUT_NO_DEVICES=1 umbriel 2>&1 | grep -m1 'keymap:'; rm -rf $d",
                     timeout=60)
    check("Umbriel uses layout de", "layout='de'" in out, out.strip()[:200])
    # The greeter's compositor names the keymap it loaded only at WLR_LOG=info; its
    # default is errors only. Restart greetd once with that added to the greeter's
    # command line (test VM only, before the account is ever logged in), then read the
    # journal from after the restart, for up to 60 s.
    st, cursor = ser.sh("journalctl -n0 --show-cursor --no-pager | sed -n 's/^-- cursor: //p'")
    st, out = ser.sh("sed -i 's/^command = \"env /command = \"env WLR_LOG=info /' "
                     "/etc/greetd/config.toml && systemctl restart greetd && "
                     "systemctl is-active greetd")
    check("greetd restarted with WLR_LOG=info", st == 0 and "active" in out, out.strip())
    out = ""
    for _ in range(12):
        st, out = ser.sh(f"journalctl --after-cursor='{cursor.strip()}' --no-pager -o cat "
                         "| grep -m1 'keyboard: loaded system XKB config'", show=False)
        if "keyboard:" in out:
            break
        time.sleep(5)
    check("noctalia-greeter loaded layout de", "layout=de" in out, out.strip()[:200])
    st, out = ser.sh("ls -d /var/opt/dakota-installer /etc/dakota-live-cleanup-pending 2>&1")
    check("live leftovers cleaned", out.count("No such file") == 2, out.strip())
    st, out = ser.sh("echo ETC=$(find /etc -xdev ! -uid 0 | wc -l)")
    check("/etc all owned by root", "ETC=0" in out, out.strip())
    st, out = ser.sh("systemctl is-active greetd")
    check("greetd active", out.strip().startswith("active"), out.strip())
    if encrypt:
        st, out = ser.sh("findmnt -no SOURCE /sysroot")
        check("root unlocked as /dev/mapper/root", "/dev/mapper/root" in out, out.strip())
    ser.send("systemctl poweroff\r")
    time.sleep(2)  # Keep the serial connection open until the shell reads the command.


def tpm_cycle(vm):
    # The first installed boot may have used the temporary installer token.
    # Require another boot with no passphrase before changing the db.
    for name in ("signed", "drift", "recovered"):
        if name == "drift":
            os.replace(vm.path("vars.fd"), vm.path("vars-before-drift.fd"))
            vm.vars("--add-db-hash", SHIM_LOCK_GUID, "ab" * 32,
                    src=vm.path("vars-before-drift.fd"))
        ser = vm.start(name, False)
        if name == "drift":
            ser.wait(r"(?i)passphrase for", 400)
            time.sleep(2)
            ser.send(PASSPHRASE + "\r")
        ser.root_prompt()
        check(f"{name} reached root shell", True)
        if name == "drift":
            ser.send("mise tpm:enroll-luks && echo RE''ENROLLED\r")
            ser.wait(r"(?i)passphrase for[^\r\n]*:", 90)
            # A tty mode change can flush input sent while the prompt is printed.
            time.sleep(2)
            ser.send(PASSPHRASE + "\r")
            ser.wait("REENROLLED", 120)
        st, out = ser.sh("mise tpm:status")
        check(f"{name} sees signed boot policy", st == 0 and "signed PCR 11 policy present" in out)
        st, out = ser.sh("cryptsetup luksDump --dump-json-metadata /dev/vda2 | "
                         "jq -e '[.tokens[] | select(.type==\"systemd-tpm2\")] | "
                         "length==1 and .[0].\"tpm2-pcrs\"==[7] and .[0].tpm2_pubkey_pcrs==[11]'")
        check(f"{name} has exactly one TPM slot with PCR 7 and signed 11", st == 0, out.strip())
        if name == "recovered":
            ser.send("mise tpm:wipe-luks && echo WI''PED\r")
            ser.wait(r"(?i)passphrase for[^\r\n]*:", 90)
            # A tty mode change can flush input sent while the prompt is printed.
            time.sleep(2)
            ser.send(PASSPHRASE + "\r")
            ser.wait("WIPED", 120)
            st, out = ser.sh("cryptsetup luksDump --dump-json-metadata /dev/vda2 | "
                             "jq -e '(.keyslots|length)>0 and all(.tokens[]; .type!=\"systemd-tpm2\")'")
            check("wipe preserves recovery slot and removes TPM", st == 0, out.strip())
        ser.send("systemctl poweroff\r")
        time.sleep(2)
        vm.wait_off()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--iso", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--vars", required=True)
    p.add_argument("--tpm", action="store_true")
    p.add_argument("--encrypt", action="store_true")
    p.add_argument("--media", choices=("disk", "dvd"), default="disk")
    # #1943: boot the live ISO through shim with Secure Boot on. MOK holds Krytis's
    # db certificate (for systemd-boot) and any --extra-mok, such as the throwaway
    # certificate a test live UKI was signed with.
    p.add_argument("--live-secure-boot", action="store_true")
    p.add_argument("--krytis-cert", default="")
    p.add_argument("--extra-mok", action="append", default=[])
    # The installed disk for upgrade-test, selfenroll-test and esp-update-test.
    p.add_argument("--save-disk", default="")
    args = p.parse_args()
    vm = VM(args)
    mode = "encrypted" if args.encrypt else "plain"
    print(f"==> live-iso-install-test ({mode}): {args.iso}", flush=True)
    with open(vm.path("target.raw"), "wb") as f:
        f.truncate(40 << 30)
    try:
        if args.live_secure_boot:
            print("==> live boot (Secure Boot enforcing, Microsoft keys, Krytis MOK)", flush=True)
            moks = []
            for cert in [args.krytis_cert, *args.extra_mok]:
                moks += ["--add-mok", SHIM_LOCK_GUID, regular_file(cert)]
            vm.vars("--enroll-microsoft", "--sb", *moks)
            vm.live_secure_boot = True
        else:
            print("==> live boot (Secure Boot off)", flush=True)
            vm.vars("--set-false", "SecureBootEnable")
        if live(vm, vm.start("live", True), args.encrypt):
            vm.wait_off()
            print("==> installed boot (Secure Boot enforcing, Microsoft keys, Krytis MOK)", flush=True)
            # The live boot's NVRAM, keeping the entry the installer wrote. The queued
            # MOK request is dropped and its certificate put in MokList directly.
            os.replace(vm.path("vars.fd"), vm.path("vars-live.fd"))
            vm.vars("--enroll-microsoft", "--sb", "-d", "SecureBootEnable",
                    "-d", "MokNew", "-d", "MokAuth",
                    "--add-mok", SHIM_LOCK_GUID, vm.path("krytis-db.cer"),
                    src=vm.path("vars-live.fd"))
            installed(vm, vm.start("installed", False), args.encrypt)
            vm.wait_off()
            if args.tpm:
                tpm_cycle(vm)
            elif args.encrypt:
                print("==> installed boot with a graphical prompt", flush=True)
                # The firmware remembers the serial port of the boots before.
                os.replace(vm.path("vars.fd"), vm.path("vars-installed.fd"))
                vm.vars("-d", "ConOut", "-d", "ConIn", "-d", "ErrOut",
                        src=vm.path("vars-installed.fd"))
                graphical_prompt(vm, vm.start("graphical", False, graphical=True))
                vm.wait_off()
    except (TimeoutError, OSError, subprocess.CalledProcessError) as error:
        check("test ran to the end", False, str(error)[:400])
    finally:
        vm.stop()
    passed = sum(ok for _, ok in results)
    verdict = "PASS" if results and all(ok for _, ok in results) else "FAIL"
    print(f"==> RESULT ({mode}): {verdict} {passed}/{len(results)}", flush=True)
    if args.save_disk and verdict == "PASS":
        os.replace(vm.path("target.raw"), args.save_disk)
        # Of a disposable VM: esp-update-test types it to unlock a copy of the disk.
        secret = args.save_disk + ".passphrase"
        if os.path.lexists(secret):
            os.unlink(secret)
        if args.encrypt:
            fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(PASSPHRASE)
        print(f"==> saved the installed disk as {args.save_disk}", flush=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
