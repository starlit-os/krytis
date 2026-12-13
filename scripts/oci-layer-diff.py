#!/usr/bin/env python3
"""Compare two podman images entry by entry (#2078). Run inside `podman unshare`.

For every path in either image's root filesystem it compares type, mode, uid,
gid, size, mtime, symlink target, every xattr's raw bytes and the content
sha256 of regular files. It also compares the full `getcap -r` output and the
image configs, and fails if either image still contains image.bst's metadata
manifest. Exit 0 only when nothing differs.

Usage: oci-layer-diff.py <old-image> <new-image>
"""

import hashlib
import json
import os
import stat
import subprocess
import sys

MANIFEST = ".krytis-oci-metadata.jsonl"
CONFIG_FIELDS = ("Architecture", "Os", "Created", "Config", "History")


def podman(*args):
    return subprocess.run(["podman", *args], check=True, capture_output=True, text=True).stdout


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def xattrs(path):
    # An unreadable xattr must fail the comparison, not read as "none".
    return {n: os.getxattr(path, n, follow_symlinks=False).hex() for n in sorted(os.listxattr(path, follow_symlinks=False))}


def walk_error(error):
    raise error


def snapshot(root):
    entries = {}
    for dirpath, dirnames, filenames in os.walk(root, onerror=walk_error):
        for name in [None] + dirnames + filenames:
            path = dirpath if name is None else os.path.join(dirpath, name)
            if name is None and dirpath != root:
                continue
            rel = os.path.relpath(path, root)
            st = os.lstat(path)
            entry = {
                "type": stat.filemode(st.st_mode)[0],
                "mode": oct(stat.S_IMODE(st.st_mode)),
                "uid": st.st_uid,
                "gid": st.st_gid,
                "mtime": int(st.st_mtime),
                "xattrs": xattrs(path),
            }
            if stat.S_ISREG(st.st_mode):
                entry["size"] = st.st_size
                entry["sha256"] = sha256(path)
            elif stat.S_ISLNK(st.st_mode):
                entry["target"] = os.readlink(path)
            entries[rel] = entry
    return entries


def getcap(root):
    out = subprocess.run(["getcap", "-r", root], check=True, capture_output=True, text=True).stdout
    return sorted(line.replace(root, "", 1) for line in out.splitlines())


def config(image):
    data = json.loads(podman("image", "inspect", image))[0]
    return {k: data.get(k) for k in CONFIG_FIELDS}


def main(argv):
    if len(argv) != 3:
        sys.exit(f"usage: {argv[0]} <old-image> <new-image>")
    # Resolve both tags once, so a tag moved mid-run can't mix two images.
    old, new = (podman("image", "inspect", "--format", "{{.Id}}", ref).strip() for ref in argv[1:3])
    print(f"old {argv[1]} = {old[:12]}, new {argv[2]} = {new[:12]}")
    problems = []
    roots = {}
    try:
        for image in (old, new):
            roots[image] = podman("image", "mount", image).strip()
        snaps = {image: snapshot(root) for image, root in roots.items()}
        caps = {image: getcap(root) for image, root in roots.items()}
    finally:
        for image in roots:
            subprocess.run(["podman", "image", "unmount", image], capture_output=True)

    for image in (old, new):
        if MANIFEST in snaps[image]:
            problems.append(f"{image}: still contains {MANIFEST}")
    a, b = snaps[old], snaps[new]
    for path in sorted(set(a) | set(b)):
        if path not in a:
            problems.append(f"only in new: {path}")
        elif path not in b:
            problems.append(f"only in old: {path}")
        elif a[path] != b[path]:
            fields = sorted(k for k in set(a[path]) | set(b[path]) if a[path].get(k) != b[path].get(k))
            problems.append(f"{path}: " + "; ".join(f"{k} {a[path].get(k)!r} -> {b[path].get(k)!r}" for k in fields))
    if caps[old] != caps[new]:
        problems.append(f"getcap -r differs:\n  old: {caps[old]}\n  new: {caps[new]}")
    cold, cnew = config(old), config(new)
    for key in CONFIG_FIELDS:
        if cold[key] != cnew[key]:
            problems.append(f"config {key}: {cold[key]!r} -> {cnew[key]!r}")

    print(f"compared {len(a)} / {len(b)} entries; getcap: {len(caps[new])} capabilities")
    for line in caps[new]:
        print(f"  {line}")
    if problems:
        print(f"{len(problems)} difference(s):")
        for p in problems[:200]:
            print(f"  {p}")
        sys.exit(1)
    print("identical: contents, metadata, xattrs, capabilities and config")


if __name__ == "__main__":
    main(sys.argv)
