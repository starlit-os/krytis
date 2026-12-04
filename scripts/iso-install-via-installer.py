# scripts/iso-install-via-installer.py
# Runs INSIDE the installer Flatpak in the live VM, as liveuser, with the recipe
# on stdin. scripts/iso-install-fisherman.sh starts it when
# FISHERMAN_VIA_INSTALLER=1:
#
#   flatpak run --command=python3 \
#     --env=BOOTC_FISHERMAN_PATH=/run/host/etc/bootc-installer/krytis-fisherman \
#     org.bootcinstaller.Installer /tmp/iso-install-via-installer.py < recipe.json
#
# It reaches fisherman exactly the way the GUI does, using the GUI's own code
# (bootc_installer/utils/fisherman_runner.py): stage BOOTC_FISHERMAN_PATH on the
# host with its byte check, then `flatpak-spawn --host bash -c 'pkexec <staged
# copy> - >log'` with the recipe on stdin. Only the clicking is skipped. This is
# the path an SSH `fisherman <recipe.json>` never exercises (#1822, part 3).
import os
import subprocess
import sys

sys.path.insert(0, "/app/share/org.bootcinstaller.Installer")
from bootc_installer.utils import fisherman_runner as runner  # noqa: E402

if not runner.IN_FLATPAK:
    sys.exit("not inside the installer Flatpak")
source = os.environ.get("BOOTC_FISHERMAN_PATH", "")
print(f"==> Staging {source or '/app/bin/fisherman'} as the GUI does -> {runner.HOST_PATH}", flush=True)
if not runner.stage_on_host():
    sys.exit("staging failed: the sandbox can't read BOOTC_FISHERMAN_PATH, or the host saw different bytes")

argv = runner.build_argv()
print(f"==> {' '.join(argv)}", flush=True)
# The point of this test is the GUI's own path: pkexec on the staged copy,
# recipe on stdin. Refuse anything else (BOOTC_TEST's other escalation, a
# changed upstream argv) rather than pass with a different command.
expected = f'pkexec "{runner.HOST_PATH}" - >'
if len(argv) != 5 or argv[:4] != ["flatpak-spawn", "--host", "bash", "-c"] or not argv[4].startswith(expected):
    sys.exit(f"unexpected installer command {argv!r}: expected flatpak-spawn --host bash -c '{expected}...'")
rc = subprocess.run(argv, stdin=sys.stdin, check=False).returncode
try:
    with open(runner.LOG_PATH, encoding="utf-8", errors="replace") as log:
        print(log.read(), end="")
except OSError as error:
    print(f"(no installer log: {error})")
print(f"==> fisherman via the installer's path exited {rc}", flush=True)
sys.exit(rc)
