"""Drive a VM's serial console, including shim's MokManager (#1822).

Used by mise/tasks/shim-boot-test (and part 4's iso-boot-live). OVMF puts its
serial terminal in ConOut and ConIn, so firmware, shim and MokManager text arrive
on the serial chardev and MokManager reads keystrokes from it. That replaces
QEMU `sendkey` plus screenshot OCR with plain text matching.

drive() connects to a QEMU `-chardev socket,...,server=on,wait=on` (QEMU waits
for us before starting the guest), logs every byte, and walks a list of steps.
Each step waits for a pattern to appear *after* the previous step's keystrokes,
then sends its keys. Matching runs on the text with ANSI escape sequences
removed, because MokManager redraws its menus with cursor movement.

The screen strings are shim 16.1's MokManager (rhboot/shim MokManager.c). If a
shim bump renames a screen, the step times out and the log shows what it said.
"""

import json
import os
import re
import socket
import subprocess
import time

PROMPT = "MOK management"

# SPACE answers "Press any key": through the serial terminal, ENTER can arrive as two
# keystrokes, and the second one picks the main menu's default ("Continue boot"),
# which drops the MOK request.
KEYS = {"DOWN": "\x1b[B", "UP": "\x1b[A", "ENTER": "\r", "SPACE": " "}

# Seconds of serial silence that mean MokManager has finished drawing a screen.
QUIET = 2.0
# Pause after a "now" step's pattern before typing.
NOW_DELAY = 0.5

# Enroll a queued MOK: the "Press any key" prompt, the main menu, the key view,
# the confirmation, the password, then reboot.
# A step is (pattern, keys) or (pattern, keys, "now"). "now" sends as soon as the
# pattern appears instead of waiting for the screen to go quiet: the "Press any key"
# screen redraws a countdown every second, so it is never quiet. Its key goes out on
# the first "Booting in" line, because MokManager only polls for input once the
# countdown runs; a key sent while "Press any key" is still drawing is lost, and one
# sent in the middle of the first "Booting in 10 seconds" line reset the VM in testing.
# So it waits for the whole line ("seconds") and then NOW_DELAY.
ENROLL_MOK = [
    # krytis-secure-boot enroll sets MokTimeout to -1, so there's no "Press any
    # key" countdown: MokManager opens on its menu ("Continue boot" first).
    ("Enroll MOK", ["DOWN", "ENTER"]),
    ("View key", ["DOWN", "ENTER"]),
    ("Yes", ["DOWN", "ENTER"]),
    # The password box (get_password -> console_print_box_at) is drawn after a console
    # mode switch whose text doesn't come through on the serial terminal, so there's
    # nothing to match: an empty pattern fires once the screen has gone quiet.
    ("", ["PASSWORD", "ENTER"]),
    ("Reboot", ["ENTER"]),
]

# Enroll the certificate from the ISO's ESP (part 4): the menu's third entry,
# then the volume, then the file, then confirm.
ENROLL_FROM_DISK = [
    ("Press any key", ["ENTER"], "now"),
    ("Enroll key from disk", ["DOWN", "DOWN", "ENTER"]),
    ("Select Key", ["ENTER"]),
    ("Enroll Krytis Secure Boot key.cer", ["DOWN", "ENTER"]),
    ("View key", ["DOWN", "ENTER"]),
    ("Yes", ["DOWN", "ENTER"]),
    ("Reboot", ["ENTER"]),
]

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Za-z0-9]|\x1b[=>]")


def clean(raw):
    return ANSI.sub("", raw).replace("\r", "")


def _send(sock, keys, password, log):
    for key in keys:
        data = password if key == "PASSWORD" else KEYS[key]
        for char in data:
            sock.sendall(char.encode())
            time.sleep(0.05)
        log.write(f"\n[mokmanager.py sent {key}]\n".encode())
        time.sleep(0.4)


def drive(sock_path, log_path, steps, stop, deadline, password):
    """Run the guest until a stop pattern, socket close, or the deadline. Returns cleaned text."""
    start = time.monotonic()
    while not os.path.exists(sock_path):
        if time.monotonic() - start > 30:
            raise RuntimeError(f"QEMU never created {sock_path}")
        time.sleep(0.1)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    while True:  # QEMU creates the socket file a moment before it listens
        try:
            sock.connect(str(sock_path))
            break
        except ConnectionRefusedError:
            if time.monotonic() - start > 30:
                raise
            time.sleep(0.1)
    sock.settimeout(0.25)
    raw, steps, mark, stopped_at = "", list(steps or []), 0, None
    last_output = time.monotonic()
    with open(log_path, "wb") as log:
        while time.monotonic() - start < deadline:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                chunk = None
            except BlockingIOError:
                chunk = None
            if chunk == b"":
                break
            if chunk:
                log.write(chunk)
                log.flush()
                raw += chunk.decode("utf-8", "replace")
            text = clean(raw)
            if chunk:
                last_output = time.monotonic()
            # Type only once the screen has finished drawing: MokManager resets ConIn
            # when it opens a menu, so keys sent mid-draw are thrown away. "Finished"
            # is QUIET seconds with no serial output after the pattern appeared.
            immediate = bool(steps) and len(steps[0]) > 2 and steps[0][2] == "now"
            if (steps and steps[0][0] in text[mark:]
                    and (immediate or time.monotonic() - last_output >= QUIET)):
                pattern, keys = steps.pop(0)[:2]
                if immediate:
                    time.sleep(NOW_DELAY)
                _send(sock, keys, password, log)
                mark = len(clean(raw))
                last_output = time.monotonic()
            if stopped_at is None and any(s in text for s in stop):
                stopped_at = time.monotonic()
            # After a stop pattern, keep reading briefly so the full message is logged.
            if stopped_at is not None and time.monotonic() - stopped_at > 5:
                break
        if steps:
            log.write(f"\n[mokmanager.py: steps left undone: {[s[0] for s in steps]}]\n".encode())
    sock.close()
    return clean(raw)


def esp_offset(disk):
    table = json.loads(subprocess.run(["sfdisk", "-J", str(disk)], check=True, capture_output=True,
                                      text=True).stdout)
    for part in table["partitiontable"]["partitions"]:
        if part["type"].upper() == "C12A7328-F81F-11D2-BA4B-00A0C93EC93B":
            return int(part["start"]) * 512
    raise RuntimeError(f"no EFI System Partition in {disk}")


def find_uki(disk):
    """The ESP path of the disk's UKI. bootc puts a composefs install's at
    EFI/Linux/bootc/bootc_composefs-<digest>.efi."""
    image = f"{disk}@@{esp_offset(disk)}"
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    listing = subprocess.run(["mdir", "-/", "-b", "-i", image, "::/EFI/Linux"], capture_output=True, text=True,
                             env=env).stdout.split()
    found = [path[3:] for path in listing if path.lower().endswith(".efi")]
    if len(found) != 1:
        raise RuntimeError(f"expected one UKI under EFI/Linux on {disk}, found {found}")
    return found[0]


def strip_uki_signature(disk, work):
    """Remove the Authenticode signature from the disk's UKI, in place."""
    image = f"{disk}@@{esp_offset(disk)}"
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    path = find_uki(disk)
    uki = os.path.join(work, "krytis.efi")
    subprocess.run(["mcopy", "-n", "-o", "-i", image, f"::{path}", uki], check=True, env=env)
    # sbattach comes from the image (sbsigntools), not the host.
    subprocess.run(["podman", "run", "--rm", "-v", f"{work}:/w:Z", "localhost/krytis:latest",
                    "sbattach", "--remove", "/w/krytis.efi"], check=True)
    subprocess.run(["mcopy", "-o", "-i", image, uki, f"::{path}"], check=True, env=env)


def set_oneshot(varstore, entry, work):
    """Set systemd-boot's LoaderEntryOneShot, as picking the entry from the menu would."""
    spec = os.path.join(work, "oneshot.json")
    with open(spec, "w") as handle:
        json.dump({"version": 2, "variables": [{
            "name": "LoaderEntryOneShot",
            "guid": "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f",
            "attr": 7,
            "data": f"{entry}\0".encode("utf-16-le").hex(),
        }]}, handle)
    subprocess.run(["virt-fw-vars", "--inplace", str(varstore), "--set-json", spec], check=True,
                   capture_output=True)
