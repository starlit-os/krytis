#!/usr/bin/env python3
"""Record the file metadata the BuildStream CAS cannot store (#2078).

The CAS keeps one mode bit per file (executable or not), no owner and no
xattrs: `bst artifact checkout --tar` emits files as 0644/0755, directories
as 0755 and everything as 0:0. oci/krytis/image.bst runs this as its last
command, inside the sandbox where the real metadata still exists, and writes
one JSON line per entry the CAS would lose. scripts/oci-assemble.py re-applies
it when load-image builds the OCI layer.

Run it under the same LD_PRELOAD=fakecap.so / FAKECAP_DB environment as the
rest of image.bst: fakecap answers listxattr/getxattr for the capabilities the
initial scripts set. The calls (os.lstat, then os.listxattr/os.getxattr with
follow_symlinks=False) are the ones freedesktop-sdk's build-oci made, so the
result is what build-oci used to write into the layer.

Usage: oci-metadata-dump.py <root>   (writes <root>/.krytis-oci-metadata.jsonl)
"""

import errno
import json
import os
import stat
import sys

MANIFEST_NAME = ".krytis-oci-metadata.jsonl"

# What `bst artifact checkout --tar` produces with no help.
CAS_FILE_MODES = {0o644, 0o755}
CAS_DIR_MODE = 0o755


def entry_type(st):
    if stat.S_ISREG(st.st_mode):
        return "file"
    if stat.S_ISDIR(st.st_mode):
        return "dir"
    if stat.S_ISLNK(st.st_mode):
        return "symlink"
    return None


def read_xattrs(path):
    try:
        names = os.listxattr(path, follow_symlinks=False)
    except OSError as error:
        if error.errno in (errno.ENOTSUP, errno.ENODATA):
            return {}
        raise
    return {name: os.getxattr(path, name, follow_symlinks=False).hex() for name in sorted(names)}


def needs_record(kind, st, xattrs):
    mode = stat.S_IMODE(st.st_mode)
    if st.st_uid != 0 or st.st_gid != 0 or xattrs:
        return True
    if kind == "file":
        return mode not in CAS_FILE_MODES
    if kind == "dir":
        return mode != CAS_DIR_MODE
    return False


def raise_walk_error(error):
    raise error


def dump(root):
    """Return the manifest records for the tree at root, sorted by path."""
    records = []
    errors = []
    # A directory os.walk can't read would otherwise drop out of the manifest
    # silently, and its files would ship without their metadata.
    for dirpath, dirnames, filenames in os.walk(root, onerror=raise_walk_error):
        dirnames.sort()
        names = [(dirpath, None)] if dirpath == root else []
        names += [(os.path.join(dirpath, n), n) for n in sorted(dirnames + filenames)]
        for path, _ in names:
            rel = os.path.relpath(path, root)
            if rel == MANIFEST_NAME:
                continue
            st = os.lstat(path)
            kind = entry_type(st)
            if kind is None:
                errors.append(f"{rel}: {stat.filemode(st.st_mode)[0]!r} entries cannot be stored in the BuildStream CAS")
                continue
            if kind == "file" and st.st_nlink > 1:
                errors.append(f"{rel}: hardlinked ({st.st_nlink} links); the CAS cannot keep the link")
                continue
            xattrs = read_xattrs(path)
            if needs_record(kind, st, xattrs):
                records.append(
                    {
                        "path": rel,
                        "type": kind,
                        "mode": stat.S_IMODE(st.st_mode),
                        "uid": st.st_uid,
                        "gid": st.st_gid,
                        "xattrs": xattrs,
                    }
                )
    if errors:
        raise SystemExit("oci-metadata-dump: refusing to drop metadata:\n  " + "\n  ".join(errors))
    records.sort(key=lambda r: r["path"])
    return records


def main(argv):
    if len(argv) != 4 or argv[1] != "--architecture" or not argv[2]:
        sys.exit(f"usage: {argv[0]} --architecture <oci-arch> <root>")
    architecture, root = argv[2], argv[3]
    records = dump(root)
    with open(os.path.join(root, MANIFEST_NAME), "w", encoding="utf-8") as out:
        # Header line: image-level facts the assembler can't read off the tree.
        out.write(json.dumps({"image": {"architecture": architecture}}, sort_keys=True) + "\n")
        for record in records:
            out.write(json.dumps(record, sort_keys=True) + "\n")
    print(f"oci-metadata-dump: recorded {len(records)} entries for {architecture} in {MANIFEST_NAME}")


if __name__ == "__main__":
    main(sys.argv)
