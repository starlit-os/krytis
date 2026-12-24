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


def newest_on_main(base):
    """First commit of main in base's first-parent history.

    That is base itself, except on a stacked PR. There GitHub merges the lower
    PRs into main and uses the result as the base. It's never on main, so main
    never has the input changes the lower PRs make (#2256).
    """
    main = set(git("rev-list", "--first-parent", "origin/main").splitlines())
    for commit in git("rev-list", "--first-parent", base).splitlines():
        if commit in main:
            return commit
    sys.exit("Cannot find a commit of main in the base's history")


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
    on_main = newest_on_main(base)
    change = last_change(on_main)
    if not change:
        sys.exit("Cannot identify the last cache-warm input change")
    # No warm can cover a lower PR's inputs before it merges. build-changed's
    # --max-builds rejects the build if they leave too much to compile.
    if last_change(base) != change:
        print("::warning::A lower PR in this stack changes cache-warm inputs. If this PR's "
              "build has too many elements to compile, merge the lower PR first.", flush=True)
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
