#!/usr/bin/env python3
"""The parts of the signed live UKI that come from the live ISO build (#1943).

usage: live-uki-parts.py cmdline ROOT IMAGE_ID   the live kernel command line
       live-uki-parts.py hook MODULES_DIR ROOT OUT  the live.cpio hook (sprout, zram, disc start)

ROOT is an extracted image root (for /usr/lib/bootc/kargs.d, systemd-dissect and
systemd-loop@.service); MODULES_DIR is the
image's /usr/lib/modules/<version>. Both come from build.py's own functions, so the
signed UKI boots exactly what the unsigned live entry boots.
"""
import platform
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402


def main(argv):
    if len(argv) == 4 and argv[1] == "cmdline":
        arguments = build.kernel_arguments(Path(argv[2]) / "usr/lib/bootc/kargs.d",
                                           platform.machine())
        print(build.live_options(argv[3], arguments))
        return 0
    if len(argv) == 5 and argv[1] == "hook":
        with tempfile.TemporaryDirectory() as work:
            build.live_hook(Path(argv[2]), Path(argv[3]), Path(work), Path(argv[4]))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
