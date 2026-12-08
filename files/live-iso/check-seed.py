#!/usr/bin/env python3
"""Check the seed filesystem that mkfs.btrfs wrote.

usage: check-seed.py SEED_IMAGE
       check-seed.py --self-test

Two things can go wrong without mkfs.btrfs reporting them. The filesystem
can be inconsistent, which `btrfs check` finds. And the image can carry
space nothing uses: `mkfs.btrfs --shrink` only cuts the image off after the
last allocated chunk, so an empty chunk that stays, or a chunk that was
removed in front of a used one, is paid for in every download of the ISO.

Krytis (#1944): the unused space is counted from the block groups, not from
`total_bytes - bytes_used` alone. That difference also holds the second copy
of DUP metadata, so a seed with a lot of metadata would fail although nothing
is wasted. An empty data block group fails the check outright: the shrink
patch (patches/btrfs-progs/remove-empty-block-groups-before-shrink.patch)
always removes those. An empty metadata block group may legitimately stay (the
patch keeps one when the used ones are nearly full), so it only counts toward
the limit.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys

# A filesystem packed tight still has the unused ends of its last data and
# metadata chunks. A stray 1 GiB data chunk pushes unused space past 2 GiB.
UNUSED_LIMIT = 2 * 1024**3

BLOCK_GROUP = re.compile(
    r"BLOCK_GROUP_ITEM (\d+)\).*?\n\s*block group used (\d+) .*?flags (\S+)")


def superblock(text: str) -> dict[str, int]:
    """The numeric fields of `btrfs inspect-internal dump-super`."""
    fields = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            fields[parts[0]] = int(parts[1])
    return fields


def block_groups(text: str) -> list[tuple[int, int, str]]:
    """(size, used, flags) of each block group in a `dump-tree` listing."""
    return [(int(size), int(used), flags)
            for size, used, flags in BLOCK_GROUP.findall(text)]


def unused_problem(fields: dict[str, int], groups: list[tuple[int, int, str]],
                   limit: int = UNUSED_LIMIT) -> str:
    """Why the image is larger than its content warrants, or ''."""
    empty_data = [g for g in groups if g[1] == 0 and g[2].startswith("DATA")]
    if empty_data:
        mib = sum(g[0] for g in empty_data) // 1024**2
        return (f"the seed image has {len(empty_data)} empty data block group(s), "
                f"{mib} MiB: mkfs.btrfs --shrink did not remove them")
    # Each DUP block group takes its size twice on the device; bytes_used counts it once.
    dup_copies = sum(size for size, _, flags in groups if flags.endswith("|DUP"))
    unused = fields["total_bytes"] - fields["bytes_used"] - dup_copies
    if unused <= limit:
        return ""
    return (f"the seed image holds {unused // 1024**2} MiB that nothing uses "
            f"(limit {limit // 1024**2} MiB, DUP copies not counted): mkfs.btrfs "
            "--shrink did not remove the empty block groups")


def btrfs() -> str:
    """btrfs-progs' CLI, as an absolute path."""
    path = shutil.which("btrfs")
    if not path:
        raise SystemExit("check-seed.py: btrfs not found on PATH")
    return path


def dump_block_groups(seed: str) -> str:
    """The block group items: in the block group tree when the filesystem has one
    (mkfs.btrfs 7.x enables block-group-tree), else in the extent tree."""
    for tree in ("block-group", "extent"):
        r = subprocess.run([btrfs(), "inspect-internal", "dump-tree", "-t", tree, seed],
                           capture_output=True, text=True)
        if r.returncode == 0 and "BLOCK_GROUP_ITEM" in r.stdout:
            return r.stdout
    raise RuntimeError(f"no block group items found in {seed}")


def self_test() -> int:
    """The rules above on made-up listings (#1944)."""
    item = ("item 0 key ({start} BLOCK_GROUP_ITEM {size}) itemoff 16259 itemsize 24\n"
            "\t\tblock group used {used} chunk_objectid 256 flags {flags}\n")
    mib, gib = 1024**2, 1024**3

    def listing(*groups):
        return "".join(item.format(start=n, size=s, used=u, flags=f)
                       for n, (s, u, f) in enumerate(groups))

    failures = []

    def expect(ok, what):
        if not ok:
            failures.append(what)

    tight = listing((8 * mib, 8 * mib, "DATA|single"), (256 * mib, 200 * mib, "METADATA|DUP"))
    expect(block_groups(tight) == [(8 * mib, 8 * mib, "DATA|single"),
                                   (256 * mib, 200 * mib, "METADATA|DUP")], "parsing")
    # 1.5 GiB of DUP metadata: 3 GiB on the device, but nothing wasted.
    big_meta = listing((8 * mib, 8 * mib, "DATA|single"), (1536 * mib, 1500 * mib, "METADATA|DUP"))
    fields = {"total_bytes": 8 * mib + 2 * 1536 * mib, "bytes_used": 8 * mib + 1500 * mib}
    expect(unused_problem(fields, block_groups(big_meta)) == "", "DUP copy counted as unused")
    # An empty data block group fails, however small.
    empty = listing((8 * mib, 8 * mib, "DATA|single"), (8 * mib, 0, "DATA|single"))
    expect("empty data block group" in unused_problem(
        {"total_bytes": 16 * mib, "bytes_used": 8 * mib}, block_groups(empty)),
        "empty data block group not caught")
    # An empty metadata block group may stay; it counts toward the limit.
    meta_empty = listing((8 * mib, 8 * mib, "DATA|single"), (256 * mib, 0, "METADATA|single"))
    expect(unused_problem({"total_bytes": 264 * mib, "bytes_used": 8 * mib},
                          block_groups(meta_empty)) == "", "empty metadata block group failed")
    expect("nothing uses" in unused_problem(
        {"total_bytes": 3 * gib, "bytes_used": 8 * mib}, block_groups(tight)),
        "3 GiB unused not caught")
    if failures:
        print("check-seed.py self-test FAILED: " + "; ".join(failures), file=sys.stderr)
        return 1
    print("check-seed.py self-test passed")
    return 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return self_test()
    seed = argv[1]
    subprocess.run([btrfs(), "check", "--readonly", seed], check=True,
                   stdout=subprocess.DEVNULL)
    fields = superblock(subprocess.run(
        [btrfs(), "inspect-internal", "dump-super", seed],
        check=True, capture_output=True, text=True).stdout)
    groups = block_groups(dump_block_groups(seed))
    problem = unused_problem(fields, groups)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    print(f"seed: {fields['total_bytes']} bytes, {fields['bytes_used']} used, "
          f"{len(groups)} block groups")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
