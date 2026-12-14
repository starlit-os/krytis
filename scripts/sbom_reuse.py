"""Private, same-attempt BuildStream SPDX reuse for publish.yml (#2097)."""

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys
import tempfile

import yaml
from buildstream_sbom import frontend


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("unverified SBOM inputs")


def check_sources(data, records):
    """Only accept the project's known pinned and in-tree source forms."""
    element = yaml.load(data, Loader=yaml.CSafeLoader)
    # Conditional source lists and includes need a resolver before we can
    # claim coverage. Only architecture-specific URL/ref pairs occur today.
    require(not {"(@)", "(?)"} & element.keys())
    for source in element.get("sources", []):
        kind = source["kind"]
        require("(@)" not in source)
        if "(?)" in source:
            require(kind in ("tar", "zip", "remote"))
        if kind in ("local", "patch"):
            path = Path(source["path"])
            require(path.parts[0] in ("files", "patches") or path == Path("cosign.pub"))
            require(path != Path("files") and path.parts[:2] != ("files", "boot-keys"))
            require(".." not in path.parts and not any(p.is_symlink() for p in path.parents))
            tree(path, records)
        elif kind == "cargo2":
            require(source["ref"])
            for crate in source["ref"]:
                field = {"git": "commit", "registry": "sha"}[crate["kind"]]
                require(re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", crate[field]))
        elif kind == "git_repo":
            require(re.search("[0-9a-f]{40}$", source["ref"]))
        else:
            require(kind in ("tar", "zip", "remote"))
            variants = source.get("(?)", [{"default": source}])
            require(variants)
            for variant in variants:
                require(len(variant) == 1)
                for spec in variant.values():
                    require(re.fullmatch("[0-9a-f]{64}", spec["ref"]))


def tree(path, records, *, staged=False):
    mode = path.lstat().st_mode
    if stat.S_ISDIR(mode):
        records.append((str(path), mode))
        for child in sorted(path.iterdir()):
            if child.name == "__pycache__" and (staged or path.is_absolute()):
                continue
            require(child.name != "workspaces.yml")
            tree(child, records, staged=staged)
    elif staged and stat.S_ISLNK(mode):
        # Junctions include filesystem layout symlinks, even absolute ones.
        records.append((str(path), mode, os.readlink(path)))
    else:
        require(stat.S_ISREG(mode))
        data = path.read_bytes()
        if path.parts[0] == "elements" and path.suffix == ".bst":
            check_sources(data, records)
        records.append((str(path), mode, digest(data)))


def fingerprint(config):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    require(head == os.environ["GITHUB_SHA"])
    require(config.spdx_namespace == f"https://github.com/starlit-os/krytis/sbom/{head}")
    records = ["native-v1", head, platform.machine(), sys.version, sys.argv[1:]]
    for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB", "RUNNER_TEMP"):
        require(os.environ[key])
        records.append(os.environ[key])
    for name in (".bst2/workspaces.yml", ".bst/workspaces.yml", "project.refs", "junction.refs"):
        require(not os.path.lexists(name))
    config_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    for name in ("buildstream2.conf", "buildstream.conf"):
        path = config_dir / name
        if os.path.lexists(path):
            tree(path, records)
    for name in ("project.conf", "elements", "patches", "include",
                 "uv.lock", "pyproject.toml", "mise/tasks/sbom", __file__,
                 frontend.get_hosttool("bst")):
        tree(Path(name), records)
    tree(Path(".bst/staged-junctions"), records, staged=True)
    site = Path(frontend.__file__).parent.parent
    for name in ("buildstream", "buildstream_plugins", "buildstream_plugins_community",
                 "buildstream_sbom"):
        tree(site / name, records)
    stamp = yaml.safe_load(Path("include/image-version.yml").read_bytes())
    require(stamp["image-version"] and re.fullmatch("[0-9a-f]{40}", stamp["commit"]))
    return digest(json.dumps(records).encode())


def validate(raw, config):
    doc = json.loads(raw)
    require(doc["spdxVersion"] == "SPDX-2.3" and doc["SPDXID"] == "SPDXRef-DOCUMENT")
    require(doc["name"] == config.spdx_name and doc["documentNamespace"] == config.spdx_namespace)
    require(doc["creationInfo"]["creators"] == config.spdx_creators and doc["creationInfo"]["created"])
    for key, fields in (
        ("packages", ("name", "SPDXID")),
        ("relationships", ("spdxElementId", "relationshipType", "relatedSpdxElement")),
    ):
        require(isinstance(doc[key], list) and doc[key])
        require(all(all(item[field] for field in fields) for item in doc[key]))


def atomic_write(path, data):
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        tmp = Path(temp) / "raw"
        tmp.write_bytes(data)
        os.replace(tmp, path)


def reuse(config, output, before, ticket):
    # All four fields come from the trusted producer step, never a sidecar.
    directory, inputs, graph, document = ticket.split(":")
    require(re.fullmatch(r"sbom-[a-z0-9_]+", directory) and before == inputs)
    path = Path(os.environ["RUNNER_TEMP"]) / directory / "raw"
    require(stat.S_ISREG(path.lstat().st_mode))
    raw = path.read_bytes()
    require(digest(raw) == document)
    validate(raw, config)
    result = frontend.run_bst_show(config)
    require(digest(result.stdout.encode()) == graph)
    require(fingerprint(config) == before)
    atomic_write(output, raw)
    print("==> Reused verified BuildStream SBOM")


def generate(config, output):
    # The frontend opens --output during argument parsing. Only give it a
    # private path, so even a failed regeneration cannot follow a stale link.
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        generated = Path(temp) / "generated"
        sys.argv.extend(["--output", str(generated)])
        try:
            frontend.main()
        finally:
            del sys.argv[-2:]
        raw = generated.read_bytes()
        validate(raw, config)
        os.replace(generated, output)
        return raw


def produce(config, output, before):
    # Capture the exact successful show result consumed by the pinned frontend.
    show = frontend.run_bst_show
    graphs = []

    def capture(args):
        result = show(args)
        graphs.append(digest(result.stdout.encode()))
        return result

    frontend.run_bst_show = capture
    try:
        raw = generate(config, output)
    finally:
        frontend.run_bst_show = show

    try:
        require(len(graphs) == 1 and fingerprint(config) == before)
        directory = Path(tempfile.mkdtemp(prefix="sbom-", dir=os.environ["RUNNER_TEMP"]))
        atomic_write(directory / "raw", raw)
        with open(os.environ["GITHUB_OUTPUT"], "a") as step:
            print(f"sbom_ticket={directory.name}:{before}:{graphs[0]}:{digest(raw)}", file=step)
    except Exception as error:
        print(f"==> SBOM reuse unavailable ({type(error).__name__})", file=sys.stderr)


def main():
    output = Path(sys.argv.pop(1))
    config = frontend.configure()
    try:
        before = fingerprint(config)
        if os.environ.get("KRYTIS_SBOM_PRODUCE") != "1":
            reuse(config, output, before, os.environ["KRYTIS_SBOM_TICKET"])
            return
    except Exception as error:
        print(f"==> Generating fresh SBOM ({type(error).__name__})", file=sys.stderr)
        generate(config, output)
        return
    produce(config, output, before)


if __name__ == "__main__":
    main()
