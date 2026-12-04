#!/usr/bin/env python3
"""Copy a live ISO's EFI boot files out of both places firmware looks (#1822).

live/src/build-iso.sh writes the same EFI layout twice: into EFI/efi.img, the
FAT image El Torito points at, and onto the ISO9660 root's EFI/, the fallback
path Proxmox OVMF and Ventoy use. mise/tasks/verify-iso-payload checks both, so
this extracts both, unprivileged and without a loop mount: the ISO9660 side
through scripts/iso-oci-layout.py's Joliet reader, the FAT side with mtools.

  iso-efi-layout.py <iso> <out-dir>

Writes <out-dir>/iso/<path> and <out-dir>/esp/<path> for each of PATHS that
exists, and prints {"iso": [...], "esp": [...]}, the paths found in each.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile

PATHS = (
    "EFI/BOOT/BOOTX64.EFI",
    "EFI/BOOT/mmx64.efi",
    "EFI/BOOT/grubx64.efi",
    "EFI/Linux/krytis-live.efi",
    "Enroll Krytis Secure Boot key.cer",
    "loader/loader.conf",
    "loader/entries/krytis-live.conf",
)


def load_iso_reader():
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("iso_oci_layout", os.path.join(here, "iso-oci-layout.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Iso


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def main(iso_path, out):
    iso = load_iso_reader()(iso_path)
    found = {"iso": [], "esp": []}
    for path in PATHS:
        try:
            data = iso.read(path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        write(os.path.join(out, "iso", path), data)
        found["iso"].append(path)

    try:
        esp = iso.read("EFI/efi.img")
    except FileNotFoundError:
        sys.exit("ERROR: the ISO has no EFI/efi.img, so El Torito has no ESP to boot")
    with tempfile.NamedTemporaryFile(suffix=".img") as image:
        image.write(esp)
        image.flush()
        env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
        for path in PATHS:
            dest = os.path.join(out, "esp", path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            result = subprocess.run(["mcopy", "-n", "-i", image.name, f"::/{path}", dest],
                                    env=env, capture_output=True)
            if result.returncode == 0:
                found["esp"].append(path)
    json.dump(found, sys.stdout)
    print()
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
