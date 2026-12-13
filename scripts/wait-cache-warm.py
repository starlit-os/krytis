"""Keep PR builds off the VPS until main's shared inputs have been warmed."""

import json
import os
import shutil
import subprocess
import sys
import time

# Match cache-warm.yml's push paths. Git directory pathspecs are recursive.
INPUTS = (
    "elements/freedesktop-sdk.bst", "elements/gnome-build-meta.bst", "project.conf",
    "patches/freedesktop-sdk", "patches/gnome-build-meta", "elements/overrides",
    "pyproject.toml", "uv.lock",
)


def executable(name):
    path = shutil.which(name)
    if not path or not os.path.isabs(path):
        sys.exit(f"Cannot resolve {name} to an absolute executable path")
    return path


GIT = executable("git")
GH = executable("gh")


def git(*args):
    return subprocess.check_output([GIT, *args], text=True).strip()


def last_change(ref):
    return git("log", "-1", "--first-parent", "--format=%H", ref, "--", *INPUTS)


def runs():
    data = subprocess.check_output([
        GH, "api", "repos/{owner}/{repo}/actions/workflows/cache-warm.yml/runs?branch=main&per_page=100",
        "--jq", ".workflow_runs",
    ])
    return json.loads(data)


def check_head():
    if number := os.environ.get("PR_NUMBER"):
        head = subprocess.check_output([
            GH, "api", f"repos/{{owner}}/{{repo}}/pulls/{int(number)}", "--jq", ".head.sha",
        ], text=True).strip()
        if head != os.environ["PR_HEAD"]:
            sys.exit("A newer PR head superseded this build.")


def wait(base, timeout=285 * 60):
    change = last_change(base)
    if not change:
        sys.exit("Cannot identify the last cache-warm input change")
    print(f"Waiting for cache-warm covering {change}", flush=True)
    start = time.monotonic()
    inactive_since = None
    while time.monotonic() - start < timeout:
        # A pending push can be replaced by another push, schedule or dispatch.
        # Re-read the list, including reruns, instead of watching one run ID.
        candidates = runs()
        # A replacement may have landed after checkout. Main is public.
        git("fetch", "--quiet", "--filter=blob:none", "origin", "main:refs/remotes/origin/main")
        if last_change("origin/main") != change:
            sys.exit("Newer cache inputs superseded this base. Update the PR against main.")
        eligible = set(git("rev-list", "--first-parent", f"{change}^..origin/main").splitlines())
        matching = [r for r in candidates if r["head_sha"] in eligible]
        for run in matching:
            if run["status"] == "completed" and run["conclusion"] == "success":
                check_head()
                print("Cache warmed by", run["html_url"])
                return
        active = [r for r in matching if r["status"] != "completed"]
        if active:
            inactive_since = None
            print("Waiting on", active[0]["html_url"], flush=True)
        elif inactive_since is None:
            inactive_since = time.monotonic()
        elif time.monotonic() - inactive_since >= 120:
            reason = "no matching run"
            if matching:
                reason = f'{matching[0]["conclusion"]} {matching[0]["html_url"]}'
            sys.exit(f"cache-warm: {reason}. Warm main and re-run this check.")
        time.sleep(60)
    sys.exit("Timed out waiting for cache-warm. Re-run after main is warm.")


if __name__ == "__main__":
    wait("HEAD^1")
