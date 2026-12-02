#!/usr/bin/env python3
"""Fail unless a PE image carries SBAT records shim will accept for COMPONENT.

    sbat-check.py FILE COMPONENT        e.g. sbat-check.py systemd-bootx64.efi systemd-boot

Shim (the first stage of the shim + MOK chain, #1822) applies its SBAT policy to
every binary it loads: systemd-boot directly, and the UKI through the shim
protocol. A binary without SBAT, or with records shim can't parse, is refused at
boot. The seal steps in Containerfile and Containerfile.seal-uki run this before
an image is sealed, so a systemd bump that loses the records fails the build
instead of the first boot.

The check is structural and semantic, not just "has a .sbat section":
  - the first record is the `sbat,1,...` header
  - every record has six comma-separated fields with an integer generation
  - a `COMPONENT,<gen>,...` record exists
  - a vendor record `COMPONENT.<vendor>,<gen>,...` exists (gnome-build-meta's
    systemd ships `systemd-boot.gnome-os` / `systemd-stub.gnome-os`)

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


def check(path, component):
    lines = records(path)
    if lines is None:
        return f"{path}: no .sbat section"
    if not lines:
        return f"{path}: .sbat section is empty"
    rows = [line.split(",") for line in lines]
    for number, row in enumerate(rows, 1):
        if len(row) != 6:
            return f"{path}: .sbat record {number} has {len(row)} fields, want 6: {lines[number - 1]!r}"
        if not row[1].isdigit():
            return f"{path}: .sbat record {number} generation {row[1]!r} is not an integer"
    if rows[0][:2] != ["sbat", "1"]:
        return f"{path}: first .sbat record is {lines[0]!r}, want the 'sbat,1,...' header"
    names = [row[0] for row in rows]
    if component not in names:
        return f"{path}: no '{component},<gen>,...' record (have: {', '.join(names)})"
    if not any(name.startswith(component + ".") for name in names):
        return f"{path}: no vendor record '{component}.<vendor>,...' (have: {', '.join(names)})"
    return None


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    problem = check(argv[1], argv[2])
    if problem:
        print(f"FATAL: {problem}", file=sys.stderr)
        print("       Shim's SBAT policy would refuse this binary at boot (#1822).", file=sys.stderr)
        return 1
    print(f"==> {argv[1]}: SBAT records for {argv[2]} present")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
