#!/usr/bin/env python3
"""keys.py TEXT... : type into the #1823 VM through the QEMU monitor.

Each argument is typed as text, except {tab}, {enter}, {esc}, which are keys.
Ends with a screendump to /var/tmp/1823/keys.ppm.
"""
import socket
import sys
import time

NAMES = {" ": "spc", "-": "minus", "_": "shift-minus", ".": "dot", "!": "shift-1", "@": "shift-2"}
s = socket.socket(socket.AF_UNIX)
s.connect("/var/tmp/1823/mon.sock")
s.settimeout(0.3)


def send(key):
    s.sendall(f"sendkey {key}\n".encode())
    time.sleep(0.12)
    try:
        s.recv(65536)
    except socket.timeout:
        pass


for arg in sys.argv[1:]:
    if arg.startswith("{") and arg.endswith("}"):
        send(arg[1:-1])
        continue
    for ch in arg:
        if ch in NAMES:
            send(NAMES[ch])
        elif ch.isupper():
            send(f"shift-{ch.lower()}")
        else:
            send(ch)
time.sleep(1.5)
s.sendall(b"screendump /var/tmp/1823/keys.ppm\n")
time.sleep(2)
