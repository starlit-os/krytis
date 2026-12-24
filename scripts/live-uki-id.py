#!/usr/bin/env python3
"""Read the PE sections of a UKI without objcopy.

  section <uki.efi> <name>
      Print one PE section (e.g. .krytis, .cmdline), as objcopy would extract it.
  check-live <uki.efi>
      Fail if a live UKI carries a .pcrsig section, which would unlock an
      installed system's root.

Neither verifies a signature: run sbverify for that.
"""

import argparse
import struct
import sys


def pe_sections(path):
    """{name: bytes} for every section of a PE image (a UKI is one)."""
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:2] != b"MZ":
        raise ValueError(f"{path} is not a PE image (no MZ header)")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError(f"{path} is not a PE image (no PE signature)")
    count, = struct.unpack_from("<H", data, pe + 6)
    optional_size, = struct.unpack_from("<H", data, pe + 20)
    table = pe + 24 + optional_size
    sections = {}
    for i in range(count):
        name, vsize, _vaddr, raw_size, raw_ptr = struct.unpack_from("<8sIIII", data, table + 40 * i)
        size = min(vsize, raw_size) if vsize else raw_size
        sections[name.rstrip(b"\0").decode("ascii", "replace")] = data[raw_ptr:raw_ptr + size]
    return sections


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    live = sub.add_parser("check-live")
    live.add_argument("uki")
    section = sub.add_parser("section")
    section.add_argument("uki")
    section.add_argument("name")
    args = parser.parse_args(argv)

    if args.command == "check-live":
        if ".pcrsig" in pe_sections(args.uki):
            raise SystemExit("Live UKI must not carry a root unlock signature")
        return 0

    sections = pe_sections(args.uki)
    if args.name not in sections:
        print(f"{args.uki} has no {args.name} section", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(sections[args.name])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
