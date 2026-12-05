#!/usr/bin/env python3
"""Copy a live ISO's EFI boot files out of the ISO9660 tree (#1822).

live/src/build-iso.sh writes the same EFI layout twice: into EFI/efi.img, the
FAT image El Torito points at, and onto the ISO9660 root's EFI/, the fallback
path Proxmox OVMF and Ventoy use. mise/tasks/verify-iso-payload checks both.
This reads the ISO9660 side, unprivileged and without a loop mount, through
scripts/iso-oci-layout.py's Joliet reader, and writes out EFI/efi.img itself;
the caller reads the FAT image with mtools.

  iso-efi-layout.py <iso> <out-dir>

Writes <out-dir>/iso/<path> for each of PATHS on the ISO root, and
<out-dir>/efi.img. Prints the PATHS found, one per line.
"""

import importlib.util
import os
import sys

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
    for path in PATHS:
        try:
            data = iso.read(path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        write(os.path.join(out, "iso", path), data)
        print(path)
    try:
        write(os.path.join(out, "efi.img"), iso.read("EFI/efi.img"))
    except FileNotFoundError:
        sys.exit("ERROR: the ISO has no EFI/efi.img, so El Torito has no ESP to boot")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
