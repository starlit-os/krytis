"""Offline tests for bst-push-guard.py: fake bst processes and a simulated clock."""

import importlib
import subprocess
import sys
import time
import unittest
from pathlib import Path

guard = importlib.import_module("bst-push-guard")


def job(action, element, status):
    """One job line as bst 2.8.2 prints it: only START and SUCCESS show the log path."""
    clock = "--:--:--" if status == "START" else "00:00:09"
    text = {
        "SKIPPED": action.capitalize(),
        "FAILURE": "Try #1 failed, retrying",
    }.get(status, f"proj/{element}/17d93d0b-{action}.20261220-190416.log")
    return f"[{clock}][17d93d0b][{action:>8}:{element:<28}] {status:<7} {text}\n".encode()


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.jobs = guard.Jobs()

    def test_push_beside_a_build_does_not_count(self):
        self.jobs.feed(job("build", "a.bst", "START"), 0)
        self.jobs.feed(job("push", "b.bst", "START"), 10)
        self.assertEqual(self.jobs.push_only_for(9000), 0)
        self.jobs.feed(job("build", "a.bst", "SUCCESS"), 9000)
        self.assertEqual(self.jobs.push_only_for(9060), 60)

    def test_nested_success_does_not_end_the_build(self):
        self.jobs.feed(job("build", "a.bst", "START"), 0)
        self.jobs.feed(
            b"[00:00:05][17d93d0b][   build:a.bst        ] SUCCESS Running commands\n", 5
        )
        self.jobs.feed(job("push", "b.bst", "START"), 10)
        self.assertEqual(self.jobs.push_only_for(9000), 0)

    def test_consecutive_pushes_are_one_stretch(self):
        for start in (0, 100, 200):
            self.jobs.feed(job("push", f"{start}.bst", "START"), start)
            self.jobs.feed(job("push", f"{start}.bst", "SKIPPED"), start + 99)
        self.assertEqual(self.jobs.push_only_for(300), 300)

    def test_skipped_and_failed_jobs_end(self):
        self.jobs.feed(job("pull", "a.bst", "START"), 0)
        self.jobs.feed(job("fetch", "b.bst", "START"), 0)
        self.jobs.feed(job("push", "c.bst", "START"), 0)
        self.jobs.feed(job("pull", "a.bst", "SKIPPED"), 5)
        self.assertEqual(self.jobs.push_only_for(6), 0)
        self.jobs.feed(job("fetch", "b.bst", "FAILURE"), 10)
        self.assertEqual(self.jobs.push_only_for(20), 10)

    def test_new_work_resets_the_stretch(self):
        self.jobs.feed(job("src-push", "a.bst", "START"), 0)
        self.jobs.feed(job("pull", "b.bst", "START"), 50)
        self.assertEqual(self.jobs.push_only_for(60), 0)

    def test_coloured_output(self):
        line = job("push", "a.bst", "START").replace(b"START", b"\x1b[32mSTART\x1b[0m")
        self.jobs.feed(line, 0)
        self.assertEqual(self.jobs.push_only_for(5), 5)


class RunTest(unittest.TestCase):
    def run_fake(self, script, limit, grace=5):
        """Run through the real CLI entry's process, so stdout is a real pipe."""
        code = (
            "import importlib,sys;"
            f"sys.path.insert(0,{str(Path(__file__).parent)!r});"
            "g=importlib.import_module('bst-push-guard');"
            f"sys.exit(g.run([sys.executable,'-uc',{script!r}],{limit},{grace},0.05))"
        )
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, timeout=30, check=False
        )
        return result.returncode, result.stdout, time.monotonic() - started

    def test_stops_a_stalled_upload(self):
        code, out, _ = self.run_fake(
            f"import sys,time;sys.stdout.write({job('push', 'gcc.bst', 'START').decode()!r});"
            "sys.stdout.flush();time.sleep(25)",
            0.3,
        )
        self.assertEqual(code, guard.STALLED)
        self.assertIn(b"::error::", out)
        self.assertIn(b"gcc.bst", out)

    def test_kills_a_child_that_ignores_sigterm(self):
        code, _, took = self.run_fake(
            "import signal,sys,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);"
            f"sys.stdout.write({job('push', 'a.bst', 'START').decode()!r});"
            "sys.stdout.flush();time.sleep(25)",
            0.3,
            grace=0.3,
        )
        self.assertEqual(code, guard.STALLED)
        self.assertLess(took, 15)

    def test_leaves_a_long_build_alone(self):
        code, _, _ = self.run_fake(
            f"import sys,time;sys.stdout.write({job('build', 'a.bst', 'START').decode()!r});"
            f"sys.stdout.write({job('push', 'b.bst', 'START').decode()!r});"
            "sys.stdout.flush();time.sleep(1)",
            0.3,
        )
        self.assertEqual(code, 0)

    def test_passes_output_and_exit_code_through(self):
        code, out, _ = self.run_fake(
            "import sys;print('out');print('err',file=sys.stderr);sys.exit(3)", 5
        )
        self.assertEqual((code, out), (3, b"out\nerr\n"))


if __name__ == "__main__":
    unittest.main()
