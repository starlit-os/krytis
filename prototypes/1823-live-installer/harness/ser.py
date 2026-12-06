#!/usr/bin/env python3
"""Talk to the #1823 VM's serial console: ser.py WAIT_FOR SEND [TIMEOUT].

Connects to /var/tmp/1823/ser.sock, sends SEND (with \\n escapes), then prints
what comes back until WAIT_FOR appears or TIMEOUT seconds pass.
"""
import socket
import sys
import time

wait_for, send = sys.argv[1], sys.argv[2]
if send.startswith("@"):
    send = open(send[1:]).read()
else:
    send = send.encode().decode("unicode_escape")
timeout = float(sys.argv[3]) if len(sys.argv) > 3 else 20
s = socket.socket(socket.AF_UNIX)
s.connect("/var/tmp/1823/ser.sock")
s.settimeout(0.5)
s.sendall(send.encode())
buf = b""
end = time.time() + timeout
while time.time() < end:
    try:
        chunk = s.recv(65536)
        if chunk:
            buf += chunk
            if wait_for and wait_for.encode() in buf:
                break
    except socket.timeout:
        pass
sys.stdout.write(buf.decode(errors="replace"))
