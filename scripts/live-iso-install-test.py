#!/usr/bin/env python3
"""Install from the seed-and-migrate live ISO in QEMU and check the result (#1945).

    live-iso-install-test.py --iso ISO --work DIR --code OVMF_CODE --vars OVMF_VARS
                             [--encrypt] [--keep-vm]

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
import socket
import subprocess
import sys
import time

PASSPHRASE = "krytis-test-1945"
ACCOUNT_PASSWORD = "correct horse battery staple"
SHIM_LOCK_GUID = "605dab50-e046-4300-abb6-3dd810dd8b23"
CALL = ("gdbus call --system -d org.gnome.Installer1 -o /org/gnome/Installer "
        "-m org.gnome.Installer1.")
AUTOLOGIN = ("[Service]\nExecStart=\nExecStart=-/usr/bin/agetty --autologin root --noclear "
             "--keep-baud 115200,57600,38400,9600 %I $TERM\n")

results = []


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

    def sh(self, cmd, timeout=120, show=True):
        """Run cmd in the root shell; return (exit status, output)."""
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
        if show:
            print(f"$ {cmd}\n{body.rstrip()}\n[exit {status}]", flush=True)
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

class VM:
    def __init__(self, args):
        self.a = args
        self.w = args.work

    def path(self, name):
        return os.path.join(self.w, name)

    def vars(self, *edits, src=None):
        subprocess.run(["virt-fw-vars", "-i", src or self.a.vars, "-o", self.path("vars.fd"), *edits],
                       check=True, capture_output=True)

    def start(self, name, with_iso):
        for f in ("ser.sock", "mon.sock", "serial-" + name + ".log", "qemu.pid"):
            if os.path.exists(self.path(f)):
                os.unlink(self.path(f))
        dropin = base64.b64encode(AUTOLOGIN.encode()).decode()
        cmd = [
            "qemu-system-x86_64", "-name", f"krytis-live-iso-test-{name}",
            "-machine", "q35,smm=on,accel=kvm",
            "-global", "driver=cfi.pflash01,property=secure,value=on",
            "-cpu", "host", "-smp", "4", "-m", "6144",
            "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={self.a.code}",
            "-drive", f"if=pflash,format=raw,unit=1,file={self.path('vars.fd')}",
        ]
        if with_iso:
            cmd += ["-drive", f"if=virtio,format=raw,readonly=on,file={self.a.iso}"]
        cmd += [
            "-drive", f"if=virtio,format=raw,file={self.path('target.raw')}",
            "-device", "virtio-vga", "-display", "none",
            "-chardev", f"socket,id=ser0,path={self.path('ser.sock')},server=on,wait=off,"
                        f"logfile={self.path('serial-' + name + '.log')}",
            "-serial", "chardev:ser0",
            "-smbios", "type=11,value=io.systemd.credential:getty.ttys.serial=ttyS0",
            "-smbios", "type=11,value=io.systemd.credential.binary:"
                       f"systemd.unit-dropin.serial-getty@ttyS0.service={dropin}",
            "-monitor", f"unix:{self.path('mon.sock')},server,nowait",
            "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0",
            "-daemonize", "-pidfile", self.path("qemu.pid"),
        ]
        subprocess.run(cmd, check=True)
        return Serial(self.path("ser.sock"))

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


def options(**kw):
    """A GVariant a{sv} literal for gdbus."""
    def v(x):
        return ("<true>" if x else "<false>") if isinstance(x, bool) else "<'" + x + "'>"
    return '"{' + ", ".join(f"'{k}': {v(x)}" for k, x in kw.items()) + '}"'


# ---------------------------------------------------------------- the two boots

def live(vm, ser, encrypt):
    ser.root_prompt()
    st, out = ser.sh("gdbus introspect --system -d org.gnome.Installer1 "
                     "-o /org/gnome/Installer | grep -E 'Get|Install'")
    check("service answers introspection", st == 0 and "GetEncryptionOptions" in out)
    st, out = ser.sh(f"{CALL}GetDisks")
    m = re.search(r"\('(vd[a-z])', '([^']*)'", out)
    if not check("GetDisks lists the target", st == 0 and m, out.strip()[:200]):
        return False
    disk, ident = m.group(1), m.group(2)

    # Krytis's db certificate, from the live root (the same image the disk gets),
    # for the installed boot's MokList.
    st, out = ser.sh("base64 -w0 /usr/lib/krytis/secure-boot/krytis-db.cer", show=False)
    cert = re.sub(r"\s", "", out)
    with open(vm.path("krytis-db.cer"), "wb") as f:
        f.write(base64.b64decode(cert))
    check("Krytis db certificate read from the live root", st == 0 and len(cert) > 100)

    # Authorization and refusals, before anything is erased.
    st, out = ser.sh(f"setpriv --reuid=65534 --regid=65534 --clear-groups {CALL}GetStatus 2>&1")
    check("a non-admin caller is refused", st != 0 and "AccessDenied" in out, out.strip()[:160])
    st, out = ser.sh(f"{CALL}Install {disk} 'x|y|z|1' {options(encrypt=False)} 2>&1")
    check("a changed disk identity is refused", st != 0 and "changed" in out, out.strip()[:160])
    st, out = ser.sh(f"{CALL}Install {disk} '{ident}' "
                     f"{options(encrypt=True, passphrase='short', fido2=False)} 2>&1")
    check("a short passphrase is refused", st != 0 and "8 characters" in out, out.strip()[:160])
    st, out = ser.sh(f"{CALL}Install {disk} '{ident}' "
                     f"{options(encrypt=True, passphrase='long-enough-1', fido2=True)} 2>&1")
    check("FIDO2 without a security key is refused", st != 0 and "security key" in out,
          out.strip()[:160])

    opts = options(encrypt=encrypt, passphrase=PASSPHRASE if encrypt else "", fido2=False,
                   tpm2=False, keymap="de", timezone="Europe/Stockholm",
                   **{"user-name": "ada", "real-name": "Ada Lovelace",
                      "password": ACCOUNT_PASSWORD})
    start = time.time()
    st, out = ser.sh(f"{CALL}Install {disk} '{ident}' {opts} 2>&1")
    if not check("Install accepted", st == 0, out.strip()[:160]):
        return False
    state = ""
    while time.time() - start < 1500:
        time.sleep(15)
        st, out = ser.sh(f"{CALL}GetStatus", show=False)
        m = re.search(r"\('(\w+)', '([^']*)', ([\d.]+)", out)
        if m:
            state = m.group(1)
            print(f"  {int(time.time() - start):4d}s {state} {float(m.group(3)):.2f} {m.group(2)}",
                  flush=True)
        if state in ("finished", "failed") or (state == "idle" and time.time() - start > 30):
            break
    minutes = (time.time() - start) / 60
    ser.sh(f"{CALL}GetStatus")
    if not check("install finished", state == "finished", f"in {minutes:.1f} min"):
        ser.sh("journalctl -b -u dakota-installer --no-pager | tail -40")
        return False
    st, out = ser.sh("homectl list --no-legend")
    check("account ada created", "ada" in out)
    st, out = ser.sh("cat /etc/vconsole.conf; readlink /etc/localtime")
    check("keymap and time zone written", "KEYMAP=de" in out and "Europe/Stockholm" in out)
    st, out = ser.sh(f"cryptsetup isLuks /dev/{disk}2")
    check("root is LUKS" if encrypt else "root is not LUKS", (st == 0) == encrypt)
    st, out = ser.sh("efibootmgr | grep -i krytis; mokutil --list-new 2>&1 | grep -c 'Subject:'")
    check("firmware entry for the shim chain", "StarlitOS Krytis" in out, out.strip()[:200])
    ser.send("sync; systemctl poweroff\r")
    return True


def installed(vm, ser, encrypt):
    if encrypt:
        ser.wait(r"(?i)passphrase for", 400)
        time.sleep(2)
        ser.send(PASSPHRASE + "\r")
        check("LUKS passphrase prompt reached and answered", True)
    ser.root_prompt(400)
    st, out = ser.sh("systemctl is-system-running --wait", timeout=300)
    st, out = ser.sh("mokutil --sb-state")
    check("Secure Boot enforcing", "SecureBoot enabled" in out, out.strip())
    st, out = ser.sh("krytis-secure-boot status --json")
    try:
        sb = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except ValueError:
        sb = {}
    check("booted through shim, trusted by MOK",
          sb.get("booted_via_shim") == "yes" and sb.get("trust") == "mok" and sb.get("sealed") == "yes",
          json.dumps(sb))
    st, out = ser.sh("bootc status --format=json")
    try:
        booted = json.loads(out[out.index("{"):out.rindex("}") + 1])["status"]["booted"]
        boot_type = booted.get("composefs", {}).get("bootType")
        image = booted["image"]["image"]["image"]
    except (ValueError, KeyError, TypeError):
        boot_type, image = None, None
    check("bootc: UKI boot of the sealed image", boot_type == "Uki" and image and "sealed" in image,
          f"{boot_type} {image}")
    st, out = ser.sh("bootc upgrade --check 2>&1 | tail -3", timeout=300)
    check("bootc upgrade --check: no changes", "No changes in" in out, out.strip())
    st, out = ser.sh("systemctl --failed --no-legend --plain")
    check("no failed units", st == 0 and not out.strip(), out.strip())
    st, out = ser.sh("homectl list --no-legend; getent passwd live || echo NO-LIVE")
    check("ada exists and the live user is gone", "ada" in out and "NO-LIVE" in out)
    st, out = ser.sh("cat /etc/vconsole.conf; timedatectl show -p Timezone --value")
    check("keymap and time zone kept", "KEYMAP=de" in out and "Europe/Stockholm" in out)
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


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--iso", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--vars", required=True)
    p.add_argument("--encrypt", action="store_true")
    args = p.parse_args()
    vm = VM(args)
    mode = "encrypted" if args.encrypt else "plain"
    print(f"==> live-iso-install-test ({mode}): {args.iso}", flush=True)
    with open(vm.path("target.raw"), "wb") as f:
        f.truncate(40 << 30)
    try:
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
    except (TimeoutError, OSError, subprocess.CalledProcessError) as error:
        check("test ran to the end", False, str(error)[:400])
    finally:
        vm.stop()
    passed = sum(ok for _, ok in results)
    verdict = "PASS" if results and all(ok for _, ok in results) else "FAIL"
    print(f"==> RESULT ({mode}): {verdict} {passed}/{len(results)}", flush=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
