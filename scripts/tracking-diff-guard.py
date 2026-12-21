#!/usr/bin/env python3
"""Fail a PR whose diff is more than a tracking update (#2198).

The tracking bot merges its own PRs, and ruleset "Code owners" lets a PR that
touches only elements/ merge without review. This check limits what such a PR
may change inside elements/:

- Only existing elements/**.bst files may be modified. No file is added,
  deleted, renamed or touched outside elements/.
- Each changed element is compared as parsed YAML, so comments are free.
  Anywhere in the tree a `ref:` may change; a `url:` may change only within
  the same origin (see origin()); under `variables:`, only the names in
  VERSION_VARIABLES may change. Anything else that differs fails.
- A changed git ref must name a commit reachable from one of the upstream's
  own branches or tags. GitHub serves a fork's commits through the parent
  repo's URL, so a commit that only exists in a fork would otherwise pass
  under the upstream's `url:`. The same check applies to a commit SHA inside a
  forge tarball URL (`archive/<sha>.tar.gz`).

The workflow runs main's copy of this script against the PR's commits, so a
PR can't loosen its own guard. See docs/skills/ci-runner.md § Tracking diff
guard.
"""

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import yaml

VERSION_VARIABLES = {"version", "pkgrel"}
GIT_KINDS = {"git_repo", "git", "git_tag", "git_module"}
# Hosts where the first two path segments name the project (owner/repo).
FORGE_HOSTS = {
    "github.com",
    "raw.githubusercontent.com",
    "gitlab.com",
    "codeberg.org",
    "gitlab.freedesktop.org",
    "gitlab.gnome.org",
    "git.sr.ht",
}
SHA = re.compile(r"^[0-9a-f]{40}$")
DESCRIBE = re.compile(r"^(?P<tag>.+)-(?P<n>\d+)-g(?P<sha>[0-9a-f]{40})$")
VERSIONISH = re.compile(r"^v?\d[\w.+~-]*$")
URL_SHA = re.compile(r"(?<![0-9a-f])([0-9a-f]{40})(?![0-9a-f])")


class Violation(Exception):
    pass


# URLs come from the PR. Only https may reach a remote, whatever the URL says.
REMOTE_ONLY_HTTPS = ["-c", "protocol.allow=never", "-c", "protocol.https.allow=always"]


def git(*args, cwd=None, env=None):
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    ).stdout


def remote(url):
    """A URL that is safe to hand to git as a remote argument."""
    if not url.startswith("https://"):
        raise Violation(f"only https upstreams can be checked, not {url!r}")
    return url


def load_aliases(rev):
    text = git("show", f"{rev}:include/aliases.yml")
    return yaml.safe_load(text).get("aliases", {})


def resolve(url, aliases):
    alias, sep, rest = url.partition(":")
    if sep and alias in aliases and not rest.startswith("//"):
        return aliases[alias] + rest
    return url


def origin(url, aliases):
    """The part of a URL that a tracking update must not change."""
    alias, sep, rest = url.partition(":")
    full = resolve(url, aliases)
    parts = urlsplit(full)
    segments = [s for s in parts.path.split("/") if s]
    base = urlsplit(aliases[alias]) if sep and alias in aliases else None
    skip = len([s for s in base.path.split("/") if s]) if base else 0
    if parts.hostname in FORGE_HOSTS:
        # owner/repo (GNOME/repo for the gnome: alias, ~user/repo on sourcehut).
        # Anything inside that project (a release asset, a tag archive) is fine;
        # a commit SHA in the path is checked separately (check_refs).
        return (parts.scheme, parts.hostname, tuple(segments[:2]))
    tail = segments[skip:]
    name = tail[-1] if tail else ""
    if parts.hostname == "files.pythonhosted.org":
        # packages/<hash>/<hash>/<file>: the directories are a content hash,
        # so only the project name in the filename identifies the package.
        project = re.split(r"-\d", name, maxsplit=1)[0]
        return (parts.scheme, parts.hostname, "pypi", re.sub(r"[-_.]+", "_", project.lower()))
    # Other hosts: every directory that isn't a version (glib/2.80/,
    # crates/<name>/, packages/shim/15.8/3/x86_64/) and the filename up to its
    # first digit (glib-, tailscale_) must stay the same.
    dirs = tuple("*" if VERSIONISH.match(s) else s for s in tail[:-1])
    stem = re.match(r"[^0-9]*", name).group(0)
    return (parts.scheme, parts.hostname, tuple(segments[:skip]), dirs, stem)


def same_origin(old, new, aliases):
    return origin(old, aliases) == origin(new, aliases)


def compare(old, new, where, aliases, changes):
    """Walk two parsed elements; collect allowed changes, raise on others."""
    if isinstance(old, dict) and isinstance(new, dict):
        if set(old) != set(new):
            added = sorted(map(str, set(new) - set(old)))
            removed = sorted(map(str, set(old) - set(new)))
            raise Violation(f"{where}: keys changed (added {added}, removed {removed})")
        for key in old:
            here = f"{where}.{key}"
            a, b = old[key], new[key]
            if a == b:
                continue
            if key == "ref":
                changes.append(("ref", here, old, new))
            elif key == "url" and isinstance(a, str) and isinstance(b, str):
                if not same_origin(a, b, aliases):
                    raise Violation(f"{here}: url moved to another origin: {a} -> {b}")
                changes.append(("url", here, old, new))
            elif where.endswith(".variables") and key in VERSION_VARIABLES:
                if not all(isinstance(v, (str, int, float)) for v in (a, b)):
                    raise Violation(f"{here}: version variable is not a scalar")
            else:
                compare(a, b, here, aliases, changes)
        return
    if isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            raise Violation(f"{where}: list length changed ({len(old)} -> {len(new)})")
        for i, (a, b) in enumerate(zip(old, new)):
            if a != b:
                compare(a, b, f"{where}[{i}]", aliases, changes)
        return
    if old != new:
        raise Violation(f"{where}: changed ({old!r} -> {new!r})")


def commit_of(ref):
    if not isinstance(ref, str):
        return None
    m = DESCRIBE.match(ref)
    if m:
        return m.group("sha")
    return ref if SHA.match(ref) else None


class Upstream:
    """Answers whether a commit is reachable from an upstream's heads or tags."""

    def __init__(self):
        self._tips = {}
        self._fetched = {}
        self._tmp = tempfile.TemporaryDirectory(prefix="tracking-diff-guard-")

    def tips(self, url):
        if url not in self._tips:
            out = git(*REMOTE_ONLY_HTTPS, "ls-remote", "--", remote(url), "refs/heads/*", "refs/tags/*")
            self._tips[url] = {line.split("\t")[0] for line in out.splitlines() if line}
        return self._tips[url]

    def reachable(self, url, sha):
        if sha in self.tips(url):
            return True
        repo = self._fetched.get(url)
        if repo is None:
            repo = os.path.join(self._tmp.name, str(len(self._fetched)))
            git("init", "-q", "--bare", repo)
            # Branches and tags only: refs/pull/* carries fork commits.
            # tree:0 fetches every commit but no trees or blobs.
            git(
                *REMOTE_ONLY_HTTPS, "fetch", "-q", "--no-tags", "--filter=tree:0",
                "--", remote(url),
                "+refs/heads/*:refs/remotes/upstream/*", "+refs/tags/*:refs/tags/*",
                cwd=repo,
            )
            self._fetched[url] = repo
        # A partial clone fetches a missing object on demand, which would
        # fetch the fork commit by SHA. Forbid that.
        env = dict(os.environ, GIT_NO_LAZY_FETCH="1")
        probe = subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo, env=env,
            capture_output=True,
        )
        return probe.returncode == 0


def check_refs(path, changes, aliases, upstream):
    for kind, where, old_src, new_src in changes:
        if kind == "ref":
            src_kind = new_src.get("kind")
            if src_kind not in GIT_KINDS:
                continue  # a tarball checksum or a crate list: the url check covers it
            sha = commit_of(new_src["ref"])
            if not sha:
                raise Violation(f"{path} {where}: git ref {new_src['ref']!r} names no commit")
            url = resolve(new_src.get("url", ""), aliases)
            if not url:
                raise Violation(f"{path} {where}: git source has no url")
            if not upstream.reachable(url, sha):
                raise Violation(
                    f"{path} {where}: {sha} is not on any branch or tag of {url}"
                )
        elif kind == "url":
            new_url = new_src["url"]
            full = resolve(new_url, aliases)
            parts = urlsplit(full)
            if parts.hostname not in FORGE_HOSTS:
                continue
            for sha in URL_SHA.findall(parts.path):
                if sha in old_src.get("url", ""):
                    continue
                owner, repo = [s for s in parts.path.split("/") if s][:2]
                host = "github.com" if parts.hostname == "raw.githubusercontent.com" else parts.hostname
                project = f"https://{host}/{owner}/{repo.removesuffix('.git')}.git"
                if not upstream.reachable(project, sha):
                    raise Violation(
                        f"{path} {where}: {sha} in {new_url} is not on any branch or tag of {project}"
                    )


def changed_files(base, head):
    out = git("diff", "--name-status", "--no-renames", f"{base}...{head}")
    for line in out.splitlines():
        status, _, name = line.partition("\t")
        yield status, name


def guard(base, head):
    """Return a list of violations; empty means the diff is a tracking update."""
    problems = []
    merge_base = git("merge-base", base, head).strip()
    aliases = load_aliases(merge_base)
    upstream = Upstream()
    for status, name in changed_files(base, head):
        p = PurePosixPath(name)
        if status != "M":
            problems.append(f"{name}: status {status}; only modifying an existing element is allowed")
            continue
        if p.parts[0] != "elements" or p.suffix != ".bst":
            problems.append(f"{name}: outside elements/**.bst")
            continue
        try:
            old = yaml.safe_load(git("show", f"{merge_base}:{name}"))
            new = yaml.safe_load(git("show", f"{head}:{name}"))
            changes = []
            compare(old, new, "", aliases, changes)
            check_refs(name, changes, aliases, upstream)
        except Violation as e:
            problems.append(f"{name}{e}" if str(e).startswith(".") else f"{name}: {e}")
        except (yaml.YAMLError, subprocess.CalledProcessError) as e:
            problems.append(f"{name}: could not check ({e})")
    return problems


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", required=True, help="base commit (the PR's target)")
    ap.add_argument("--head", required=True, help="head commit (the PR's tip)")
    args = ap.parse_args()
    problems = guard(args.base, args.head)
    if problems:
        print("Not a pure tracking update:")
        for p in problems:
            print(f"  - {p}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error::{p}")
        return 1
    print("OK: only refs, same-origin urls and version variables changed in existing elements.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
