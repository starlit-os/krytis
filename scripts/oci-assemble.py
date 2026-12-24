#!/usr/bin/env python3
"""Assemble localhost/krytis-input's OCI layout from oci/krytis/image.bst (#2078).

Reads `bst artifact checkout --tar - oci/krytis/image.bst` on stdin and writes
an OCI image layout directory that `podman pull oci:<dir>` loads. This replaces
freedesktop-sdk's build-oci, which used to run inside the BuildStream sandbox.

The BuildStream CAS keeps only the executable bit, so the checkout gives every
file 0644/0755, every directory 0755 and every entry 0:0, with no xattrs.
image.bst records what that loses in `.krytis-oci-metadata.jsonl` at the root
of its artifact (files/oci-metadata/oci-metadata-dump.py). This script:

- requires that manifest as the first non-directory member (BuildStream's
  export_to_tar sorts each directory and recurses depth-first, so a dot-named
  root file comes first) and leaves it out of the layer;
- rewrites mode, uid and gid and adds SCHILY.xattr.* PAX headers for every
  listed path, the same headers build-oci wrote;
- fails if a listed path never appears or has a different type, so a partial
  layer is never loaded;
- writes the config with a fixed `created` and canonical JSON, so the same
  artifact and stamp always give the same image ID. `podman import` cannot do that: it
  stamps the current time into the config.

- writes the image version and commit from include/image-version.yml into
  usr/lib/os-release (#2065). Every image-changing commit moves that stamp, so
  baking it in during the BuildStream build rebuilt the initrd and everything
  above it each time.

Usage: oci-assemble.py <output-dir> <image-version.yml> < artifact.tar
"""

import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time

MANIFEST_NAME = ".krytis-oci-metadata.jsonl"
# BuildStream's BST_ARBITRARY_TIMESTAMP, which is also the SOURCE_DATE_EPOCH
# image.bst ran with and the mtime build-oci gave every layer member.
EPOCH = 1321009871
CREATED = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(EPOCH))

# What build-oci put in the image config (see git history of image.bst).
IMAGE_CONFIG = {
    "Labels": {
        "com.github.containers.toolbox": "true",
        "org.opencontainers.image.source": "https://github.com/starlit-os/krytis",
        "org.opencontainers.image.url": "https://github.com/starlit-os/krytis",
        "containers.bootc": "1",
    }
}
HISTORY_COMMENT = "Import Krytis layer"
REF_NAME = "localhost/krytis-input:latest"
OS_RELEASE = "usr/lib/os-release"

TYPES = {tarfile.REGTYPE: "file", tarfile.AREGTYPE: "file", tarfile.DIRTYPE: "dir", tarfile.SYMTYPE: "symlink"}


class AssembleError(Exception):
    pass


def read_stamp(path):
    """Return (version, commit) from the file generate-image-version writes."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    version = re.search(r"^image-version: '([0-9]+(?:\.[0-9]+)+)'$", text, re.M)
    commit = re.search(r"^commit: '([0-9a-f]{40})'$", text, re.M)
    if not version or not commit:
        raise AssembleError(f"{path} has no valid image-version and commit; run mise run generate-image-version")
    return version[1], commit[1]


def stamp_os_release(data, stamp):
    """Turn the graph's branch-only version ("26.08") into the image's full one."""
    version, commit = stamp
    text = data.decode("utf-8")
    base = re.findall(r'^VERSION_ID="([^"]*)"$', text, re.M)
    if len(base) != 1 or not version.startswith(f"{base[0]}."):
        raise AssembleError(f"{OS_RELEASE}: expected one VERSION_ID that {version} extends, found {base}")
    if re.search(r"^(IMAGE_VERSION|KRYTIS_COMMIT)=", text, re.M):
        raise AssembleError(f"{OS_RELEASE} already carries a stamp; the BuildStream graph must not add one (#2065)")
    text, count = re.subn(rf'^(VERSION|VERSION_ID)="{re.escape(base[0])}(?=[ "])', rf'\g<1>="{version}', text, flags=re.M)
    if count != 2 or not text.endswith("\n"):
        raise AssembleError(f"{OS_RELEASE}: VERSION and VERSION_ID must both start with {base[0]}")
    return f'{text}IMAGE_VERSION="{version}"\nKRYTIS_COMMIT="{commit}"\n'.encode()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def normalize(name):
    """Member name as build-oci wrote it: relative, no './', root is '.'."""
    while name.startswith("./"):
        name = name[2:]
    name = name.rstrip("/")
    return name or "."


class HashingWriter:
    def __init__(self, fileobj):
        self.fileobj = fileobj
        self.sha = hashlib.sha256()
        self.size = 0

    def write(self, data):
        self.sha.update(data)
        self.size += len(data)
        return self.fileobj.write(data)

    def tell(self):
        return self.size


def read_manifest(source, member):
    """Return (image, records): the header line's image facts, and records by path."""
    lines = source.extractfile(member).read().decode("utf-8").splitlines()
    header = json.loads(lines[0]) if lines else {}
    image = header.get("image")
    if not isinstance(image, dict) or not image.get("architecture"):
        raise AssembleError(f"{MANIFEST_NAME} has no image header line; rebuild image.bst with this oci-metadata-dump")
    records = {}
    for line in lines[1:]:
        record = json.loads(line)
        records[record["path"]] = record
    return image, records


def apply_record(info, record):
    kind = TYPES.get(info.type)
    if kind != record["type"]:
        raise AssembleError(f"{info.name}: manifest says {record['type']}, artifact has {kind or info.type!r}")
    info.mode = record["mode"]
    info.uid = record["uid"]
    info.gid = record["gid"]
    for name, value in record["xattrs"].items():
        # build-oci's encoding: raw bytes through surrogateescape, which
        # tarfile writes back out byte for byte in the PAX header.
        info.pax_headers[f"SCHILY.xattr.{name}"] = bytes.fromhex(value).decode("utf-8", "surrogateescape")


def write_layer(source_stream, layer_file, stamp):
    source = tarfile.open(fileobj=source_stream, mode="r|")
    writer = HashingWriter(layer_file)
    out = tarfile.open(fileobj=writer, mode="w|", format=tarfile.PAX_FORMAT)
    try:
        return _copy_members(source, out, writer, stamp)
    except BaseException:
        # Close the half-written stream now, while the caller's file is still
        # open; otherwise tarfile flushes it from __del__ into a closed file.
        with contextlib.suppress(Exception):
            out.close()
        raise


def _copy_members(source, out, writer, stamp):
    manifest = None
    stamped = False
    seen_root = False
    for member in source:
        name = normalize(member.name)
        if manifest is None:
            if name == MANIFEST_NAME:
                image, manifest = read_manifest(source, member)
                continue
            if member.isdir() and name == ".":
                continue
            raise AssembleError(
                f"{MANIFEST_NAME} must be the first member of the artifact, found {member.name!r} first; "
                "did image.bst run oci-metadata-dump?"
            )
        if name == ".":
            continue
        if not seen_root:
            # build-oci started the layer with the root directory itself.
            root = tarfile.TarInfo(".")
            root.type = tarfile.DIRTYPE
            root.mode = 0o755
            root.mtime = EPOCH
            if "." in manifest:
                apply_record(root, manifest.pop("."))
            out.addfile(root)
            seen_root = True
        if name == MANIFEST_NAME:
            raise AssembleError(f"{MANIFEST_NAME} appears twice in the artifact")
        info = tarfile.TarInfo(name)
        info.type = member.type
        info.mode = member.mode
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mtime = EPOCH
        info.linkname = member.linkname
        info.size = member.size if member.isreg() else 0
        record = manifest.pop(name, None)
        if record is not None:
            apply_record(info, record)
        if name == OS_RELEASE and member.isreg():
            data = stamp_os_release(source.extractfile(member).read(), stamp)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
            stamped = True
        elif member.isreg():
            out.addfile(info, source.extractfile(member))
        elif member.isdir() or member.issym():
            out.addfile(info)
        else:
            raise AssembleError(f"{member.name}: unexpected member type {member.type!r} in the artifact")
    if manifest is None:
        raise AssembleError(f"{MANIFEST_NAME} not found: the artifact is empty or image.bst did not record metadata")
    if manifest:
        missing = ", ".join(sorted(manifest)[:10])
        raise AssembleError(f"{len(manifest)} manifest entries never appeared in the artifact: {missing}")
    if not stamped:
        raise AssembleError(f"{OS_RELEASE} is not a regular file in the artifact, so the image would have no version")
    out.close()
    source.close()
    return writer.sha.hexdigest(), writer.size, image


def write_blob(blobs, data):
    digest = hashlib.sha256(data).hexdigest()
    with open(os.path.join(blobs, digest), "wb") as f:
        f.write(data)
    return {"digest": f"sha256:{digest}", "size": len(data)}


def assemble(source_stream, outdir, stamp):
    blobs = os.path.join(outdir, "blobs", "sha256")
    os.makedirs(blobs)
    tmp_layer = os.path.join(blobs, ".layer.tmp")
    with open(tmp_layer, "wb") as layer_file:
        layer_digest, layer_size, image = write_layer(source_stream, layer_file, stamp)
    os.rename(tmp_layer, os.path.join(blobs, layer_digest))

    config = {
        "created": CREATED,
        # From image.bst's %{go-arch}, as build-oci used it.
        "architecture": image["architecture"],
        "os": "linux",
        "config": IMAGE_CONFIG,
        "rootfs": {"type": "layers", "diff_ids": [f"sha256:{layer_digest}"]},
        # build-oci wrote the history entry with a comment and no timestamp.
        "history": [{"comment": HISTORY_COMMENT}],
    }
    config_desc = write_blob(blobs, canonical(config))
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {"mediaType": "application/vnd.oci.image.config.v1+json", **config_desc},
        "layers": [
            {
                "mediaType": "application/vnd.oci.image.layer.v1.tar",
                "digest": f"sha256:{layer_digest}",
                "size": layer_size,
            }
        ],
    }
    manifest_desc = write_blob(blobs, canonical(manifest))
    index = {
        "schemaVersion": 2,
        "manifests": [
            {
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                **manifest_desc,
                "annotations": {"org.opencontainers.image.ref.name": REF_NAME},
            }
        ],
    }
    with open(os.path.join(outdir, "index.json"), "wb") as f:
        f.write(canonical(index))
    with open(os.path.join(outdir, "oci-layout"), "wb") as f:
        f.write(canonical({"imageLayoutVersion": "1.0.0"}))
    return config_desc["digest"]


def main(argv):
    if len(argv) != 3:
        sys.exit(f"usage: {argv[0]} <output-dir> <image-version.yml> < artifact.tar")
    try:
        config_digest = assemble(sys.stdin.buffer, argv[1], read_stamp(argv[2]))
    except (AssembleError, FileNotFoundError) as error:
        sys.exit(f"oci-assemble: {error}")
    print(f"oci-assemble: image ID {config_digest.split(':', 1)[1]}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv)
