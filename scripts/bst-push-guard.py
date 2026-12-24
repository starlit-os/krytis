#!/usr/bin/env python3
"""Run a bst command, and stop it once uploads are all it has left to wait for.

    bst-push-guard.py --limit-minutes 60 -- bst build ...

cache-warm needs a 24h timeout for toolchain rebuilds. Without a separate limit
on uploads, a slow link to bow holds the only VPS runner for all of it (#2233).
"""

import argparse
import os
import re
import selectors
import signal
import subprocess
import sys
import time

STALLED = 75  # EX_TEMPFAIL: the artifacts are cached locally, a later run resumes
PUSHES = {"push", "src-push"}
ANSI = re.compile(rb"\x1b\[[0-9;]*m")
# A job's own START and SUCCESS carry its log path; nested steps such as "START
# Running commands" don't. SKIPPED and FAILURE print a message instead, and either
# one ends the job.
JOB = re.compile(
    rb"\]\[\s*([a-z-]+):(\S+)\s*\] (?:(START|SUCCESS)\s+\S+\.log\s*$|(SKIPPED|FAILURE|BUG)\b)"
)


class Jobs:
    """Track which bst jobs run, and since when only pushes have."""

    def __init__(self):
        self.running = set()
        self.push_only_since = None

    def feed(self, line, now):
        match = JOB.search(ANSI.sub(b"", line))
        if not match:
            return
        job = (match[1].decode(), match[2].decode())
        if match[3] == b"START":
            self.running.add(job)
        else:
            self.running.discard(job)
        # A gap between two jobs leaves nothing running; it doesn't end the
        # push-only stretch, or a queue of slow uploads would never reach the limit.
        if any(action not in PUSHES for action, _ in self.running):
            self.push_only_since = None
        elif self.running and self.push_only_since is None:
            self.push_only_since = now

    def push_only_for(self, now):
        return 0 if self.push_only_since is None else now - self.push_only_since


def stop(child, grace):
    # bst handles SIGTERM by ending its own jobs.
    child.terminate()
    try:
        # Keep reading, so a full pipe can't block bst's own shutdown.
        rest, _ = child.communicate(timeout=grace)
        sys.stdout.buffer.write(rest)
        sys.stdout.buffer.flush()
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def run(command, limit, grace=120, poll=5):
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda received, _: child.send_signal(received))
    jobs = Jobs()
    pending = b""
    with selectors.DefaultSelector() as ready:
        ready.register(child.stdout, selectors.EVENT_READ)
        while True:
            if ready.select(poll):
                chunk = os.read(child.stdout.fileno(), 65536)
                if not chunk:
                    break
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
                *lines, pending = (pending + chunk).split(b"\n")
                for line in lines:
                    jobs.feed(line, time.monotonic())
            if jobs.push_only_for(time.monotonic()) >= limit:
                uploads = ", ".join(sorted(element for _, element in jobs.running))
                print(
                    f"::error::Nothing but uploads to bow has run for {limit / 60:g} min, "
                    f"so this run was stopped to free the runner. Check bow and the "
                    f"network path to it. Built artifacts stay in the local cache. "
                    f"Still uploading: {uploads or 'between jobs'}",
                    flush=True,
                )
                stop(child, grace)
                return STALLED
    code = child.wait()
    return 128 - code if code < 0 else code


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit-minutes", type=float, required=True)
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    return run(args.command, args.limit_minutes * 60)


if __name__ == "__main__":
    sys.exit(main())
