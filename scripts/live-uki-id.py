#!/usr/bin/env python3
"""The identity a sealed ISO's live UKI carries in its signed .krytis section (#1822).

The live UKI is signed once, at publish (mise run seal-live-uki), but the ISO's
live squashfs is assembled later by build-iso from the same payload. Its kernel
has to load that squashfs's modules, so the UKI records, from its unsigned
inputs, what it was built for, and build-iso recomputes the same values from the
live root it just assembled and refuses any difference.

ukify --sign-kernel embeds a *signed copy* of the kernel, so .linux can't be
compared with the squashfs's vmlinuz; the original's hash is recorded instead.

  compute <modules-dir> [--payload-config sha256:…]
      Print the key=value identity for /usr/lib/modules/<uname>.
  check <uki.efi> <modules-dir> --payload-config sha256:…
      Compare the UKI's .krytis and .uname sections with the identity of
      <modules-dir>. Exit 1 naming each differing value. This reads the
      sections; it does not verify the signature, so run sbverify first.
  section <uki.efi> <name>
      Print one PE section (e.g. .krytis, .cmdline), as objcopy would extract it.

The module-tree digest is the SHA-256 of the sorted "<sha256>  <path>" lines of
every regular file and symlink under <modules-dir>, paths relative to it, except
the top-level initramfs.img: the live container replaces that file with its own
Debian-built initramfs, so it never matches the payload's (and the UKI carries its
own initramfs anyway).
"""

import argparse
import hashlib
import os
import struct
import sys

EXCLUDED = {"initramfs.img"}
KEYS = ("payload_config", "uname", "vmlinuz_sha256", "modules_sha256")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def module_tree_digest(root):
    lines = []
    for directory, dirs, files in os.walk(root):
        dirs.sort()
        for name in files + [d for d in dirs if os.path.islink(os.path.join(directory, d))]:
            path = os.path.join(directory, name)
            relative = os.path.relpath(path, root)
            if relative in EXCLUDED:
                continue
            if os.path.islink(path):
                lines.append(f"link:{os.readlink(path)}  {relative}")
            elif os.path.isfile(path):
                lines.append(f"{sha256_file(path)}  {relative}")
    lines.sort()
    return hashlib.sha256("".join(line + "\n" for line in lines).encode()).hexdigest(), len(lines)


def identity(modules_dir, payload_config):
    modules_dir = os.path.normpath(modules_dir)
    digest, count = module_tree_digest(modules_dir)
    values = {
        "payload_config": payload_config or "",
        "uname": os.path.basename(modules_dir),
        "vmlinuz_sha256": sha256_file(os.path.join(modules_dir, "vmlinuz")),
        "modules_sha256": digest,
    }
    return values, count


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


def parse(text):
    values = {}
    for line in text.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    compute = sub.add_parser("compute")
    compute.add_argument("modules_dir")
    compute.add_argument("--payload-config", default="")
    check = sub.add_parser("check")
    check.add_argument("uki")
    check.add_argument("modules_dir")
    check.add_argument("--payload-config", required=True)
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

    if args.command == "section":
        sections = pe_sections(args.uki)
        if args.name not in sections:
            print(f"{args.uki} has no {args.name} section", file=sys.stderr)
            return 1
        sys.stdout.buffer.write(sections[args.name])
        return 0

    if args.command == "compute":
        values, count = identity(args.modules_dir, args.payload_config)
        for key in KEYS:
            print(f"{key}={values[key]}")
        print(f"# {count} files hashed into modules_sha256", file=sys.stderr)
        return 0

    sections = pe_sections(args.uki)
    if ".krytis" not in sections:
        print(f"{args.uki} has no .krytis section: it wasn't built by mise run seal-live-uki", file=sys.stderr)
        return 1
    recorded = parse(sections[".krytis"].decode("utf-8", "replace"))
    uname = sections.get(".uname", b"").decode("utf-8", "replace").strip("\0").strip()
    actual, _ = identity(args.modules_dir, args.payload_config)
    problems = []
    for key in KEYS:
        if recorded.get(key, "") != actual[key]:
            problems.append(f"{key}: the UKI says {recorded.get(key) or '(missing)'}, this ISO has {actual[key]}")
    if uname != actual["uname"]:
        problems.append(f".uname: the UKI says {uname or '(missing)'}, this ISO has {actual['uname']}")
    if problems:
        print("live UKI identity mismatch: it was not built for this ISO's live root and payload", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"live UKI identity matches ({actual['uname']}, payload {actual['payload_config']})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
