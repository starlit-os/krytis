#!/usr/bin/env python3
"""Fail unless a PE image carries the SBAT records Krytis requires for COMPONENT.

    sbat-check.py FILE COMPONENT        e.g. sbat-check.py systemd-bootx64.efi systemd-boot

Shim (the first stage of the shim + MOK chain, #1822) applies its SBAT policy to
every binary it loads: systemd-boot directly, and the UKI through the shim
protocol. A binary whose .sbat shim can't parse is refused at boot. The seal
steps in Containerfile and Containerfile.seal-uki run this before an image is
sealed, so a systemd bump that loses or breaks the records fails the build
instead of the first boot.

What it checks, following shim 16.1's parser (rhboot/shim sbat.c,
parse_sbat_section / verify_single_entry):
  - the first record is the `sbat,1,...` header
  - every record has exactly six fields, none of them empty (shim rejects an
    empty field in any column)
  - every generation is ASCII digits only and fits a UINT16 (0-65535), which is
    what shim's atoi() reads and compares
  - a `COMPONENT,<gen>,...` record exists
  - a vendor record `COMPONENT.<vendor>,<gen>,...` exists. That last rule is
    Krytis's packaging requirement (gnome-build-meta's systemd ships
    `systemd-boot.gnome-os` / `systemd-stub.gnome-os`), not something shim
    itself demands.

What it can't check: whether the generations are at or above the SbatLevel a
given machine enforces. That's revocation policy, applied by shim at boot.

Runs inside the image (python3-pefile is part of it). Exit 0 on success, 1 with
a message on stderr otherwise.
"""

import sys

import pefile


def records(path):
    pe = pefile.PE(path, fast_load=True)
    for section in pe.sections:
        if section.Name.rstrip(b"\0") == b".sbat":
            text = section.get_data().split(b"\0", 1)[0].decode("utf-8", "strict")
            return [line for line in text.splitlines() if line.strip()]
    return None


ASCII_DIGITS = frozenset("0123456789")


def check_records(lines, component):
    """Return a problem description, or None when the records meet the rules above."""
    if not lines:
        return ".sbat section is empty"
    rows = [line.split(",") for line in lines]
    for number, row in enumerate(rows, 1):
        if len(row) != 6:
            return f".sbat record {number} has {len(row)} fields, want 6: {lines[number - 1]!r}"
        empty = [index + 1 for index, field in enumerate(row) if field == ""]
        if empty:
            return f".sbat record {number} has empty field(s) {empty}: {lines[number - 1]!r}"
        generation = row[1]
        if not set(generation) <= ASCII_DIGITS or int(generation) > 0xFFFF:
            return f".sbat record {number} generation {generation!r} is not an ASCII integer in 0-65535"
    if rows[0][:2] != ["sbat", "1"]:
        return f"first .sbat record is {lines[0]!r}, want the 'sbat,1,...' header"
    names = [row[0] for row in rows]
    if component not in names:
        return f"no '{component},<gen>,...' record (have: {', '.join(names)})"
    if not any(name.startswith(component + ".") for name in names):
        return f"no vendor record '{component}.<vendor>,...', which Krytis requires (have: {', '.join(names)})"
    return None


def check(path, component):
    lines = records(path)
    if lines is None:
        return f"{path}: no .sbat section"
    problem = check_records(lines, component)
    return f"{path}: {problem}" if problem else None


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    problem = check(argv[1], argv[2])
    if problem:
        print(f"FATAL: {problem}", file=sys.stderr)
        print("       The binary doesn't meet Krytis's SBAT record requirements for the shim chain (#1822).",
              file=sys.stderr)
        return 1
    print(f"==> {argv[1]}: SBAT records for {argv[2]} present")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
