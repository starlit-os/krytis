import json, sys, tarfile, re, pathlib, fnmatch
root = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2]); pats = sys.argv[3:]
idx = json.loads((root/"index.json").read_text())
man = json.loads((root/"blobs/sha256"/idx["manifests"][0]["digest"].split(":")[1]).read_text())
for layer in man["layers"]:
    p = root/"blobs/sha256"/layer["digest"].split(":")[1]
    with tarfile.open(p, "r:*") as t:
        for m in t:
            n = m.name.lstrip("./")
            if any(fnmatch.fnmatch(n, x) for x in pats):
                print(layer["digest"][:19], m.size, n, ("-> "+m.linkname) if m.issym() or m.islnk() else "")
                if m.isfile():
                    d = out/n; d.parent.mkdir(parents=True, exist_ok=True)
                    d.write_bytes(t.extractfile(m).read())
