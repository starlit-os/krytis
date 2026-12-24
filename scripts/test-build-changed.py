"""Offline regression tests for PR build planning and cache gates."""

import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

task = runpy.run_path("mise/tasks/build-changed")
plan = task["plan"]
gbm = task["GBM"]


class PortalPlan(unittest.TestCase):
    def targets(self, paths, sources=()):
        inputs = iter(sources)
        with patch.dict(os.environ, {"OO7_PORTAL_PLANNED": ""}), patch.dict(plan.__globals__, {
            "changed_paths": lambda base: [("M", path) for path in paths],
            "git": lambda *args: "old junction",
            "source_owners": lambda: [],
            "oo7_sources": lambda junction: next(inputs),
        }):
            build, _, _, _, portal = plan("base")
            return build, portal

    def test_repin_limits_graph_wide_build_to_test_inputs(self):
        self.assertEqual(
            self.targets([gbm, "project.conf", "elements/stacks/desktop.bst"], ["0.7.1", "0.7.3"]),
            (["gnome-build-meta.bst:core-deps/oo7-daemon.bst",
              "gnome-build-meta.bst:core-deps/oo7-portal.bst"], True),
        )

    def test_identical_sources_preserve_skip(self):
        self.assertEqual(self.targets([gbm], ["same", "same"]), ([], False))

    def test_unrelated_changes_never_fetch_or_build_oo7(self):
        self.assertEqual(self.targets(["docs/SKILL.md"]), ([], False))
        self.assertEqual(self.targets(["elements/stacks/desktop.bst"]), (["stacks/desktop.bst"], False))

    def test_recipe_only_change_and_in_place_patch(self):
        def read(rev, portal):
            with patch("subprocess.run") as fetch:
                fetch.side_effect = [
                    SimpleNamespace(stdout=text)
                    for text in ("github:linux-credentials/oo7.git", "core-deps/oo7.inc",
                                 "core-deps/oo7.inc\n" + portal)
                ]
                return task["oo7_sources"]("  ref: 51.2-1-g" + rev * 40)

        self.assertEqual(read("a", ""), read("b", ""))
        self.assertNotEqual(read("a", ""), read("b", "config: {}"))
        self.assertNotEqual(read("a", "- kind: patch"), read("b", "- kind: patch"))

    def test_invalid_source_response_blocks_planning(self):
        with patch("subprocess.run") as fetch:
            fetch.return_value.stdout = "<html>Access denied</html>"
            with self.assertRaises(SystemExit):
                task["oo7_sources"]("  ref: 51.2-1-g" + "0" * 40)

    def test_runner_uses_plan_without_another_request(self):
        with patch.dict(os.environ, {"OO7_PORTAL_PLANNED": "true"}), patch("subprocess.run") as fetch:
            self.assertTrue(task["needs_portal_test"]({gbm}, "base"))
            fetch.assert_not_called()

    def test_portal_test_edit_exercises_the_gate(self):
        self.assertEqual(self.targets(["mise/tasks/oo7-portal-test"]), (task["OO7_TARGETS"], True))


wait = runpy.run_path("scripts/wait-cache-warm.py")["wait"]
cache = runpy.run_path("scripts/bow-cache-check.py")["main"]


class WarmWait(unittest.TestCase):
    def simulate(self, snapshots, latest="bump", timeout=600):
        clock = Mock()
        clock.monotonic.return_value = 0

        def advance(seconds):
            clock.monotonic.return_value += seconds

        clock.sleep.side_effect = advance
        with patch.dict(os.environ, {"PR_NUMBER": ""}), patch.dict(wait.__globals__, {
            "time": clock, "runs": Mock(side_effect=snapshots),
            "last_change": lambda ref: latest if ref == "origin/main" else "bump",
            "git": lambda *args: "later\nbump",
        }):
            wait("base", timeout)

    def run_info(self, sha, conclusion=None):
        return {"head_sha": sha, "status": "completed" if conclusion else "queued",
                "conclusion": conclusion, "html_url": sha}

    def test_registration_delay_and_replacement(self):
        old = self.run_info("before", "success")
        cancelled = self.run_info("bump", "cancelled")
        self.simulate([[old], [self.run_info("bump")], [cancelled],
                       [self.run_info("later"), cancelled], [self.run_info("later", "success")]])

    def test_missing_failed_cancelled_and_stale_fail_closed(self):
        for result in ("failure", "cancelled", "skipped", "timed_out"):
            with self.assertRaisesRegex(SystemExit, result):
                self.simulate([[self.run_info("bump", result)]] * 3)
        with self.assertRaisesRegex(SystemExit, "no matching"):
            self.simulate([[self.run_info("old", "success")]] * 3)
        with self.assertRaisesRegex(SystemExit, "superseded"):
            self.simulate([[self.run_info("bump", "success")]], latest="new")
        with self.assertRaisesRegex(SystemExit, "Timed out"):
            self.simulate([[self.run_info("bump")]], timeout=60)

    def test_first_poll_refreshes_main_before_accepting_success(self):
        refs = {"base": "bump", "origin/main": "bump"}

        def git(*args):
            if args[0] == "fetch":
                refs["origin/main"] = "new"
            return "bump"

        with patch.dict(wait.__globals__, {
            "last_change": refs.get, "git": git,
            "newest_on_main": lambda ref: ref,
            "runs": lambda: [self.run_info("bump", "success")],
        }), self.assertRaisesRegex(SystemExit, "superseded"):
            wait("base")

    def test_stacked_pr_waits_for_mains_last_input_change(self):
        """A stacked PR's base is a synthetic merge of the lower PRs into main (#2256)."""
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "PR_NUMBER": "", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
            **{f"GIT_{who}_{what}": "test@example.invalid"
               for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")},
        }):
            def git(*args):
                return subprocess.check_output(["git", "-C", tmp, *args], text=True).strip()

            def commit(name, text):
                (Path(tmp) / name).write_text(text)
                git("add", name)
                git("commit", "-qm", text)
                return git("rev-parse", "HEAD")

            def synthetic(name, onto, head):
                git("switch", "-qc", name, onto)
                git("merge", "-q", "--no-ff", "-m", name, head)
                return git("rev-parse", "HEAD")

            git("init", "-qb", "main")
            git("remote", "add", "origin", tmp)
            commit("README", "root")
            warmed = commit("project.conf", "main input")
            commit("README", "unrelated")
            git("switch", "-qc", "lower")
            commit("project.conf", "lower input")
            git("switch", "-qc", "middle")
            commit("other", "middle")
            one = synthetic("base-one", "main", "lower")
            two = synthetic("base-two", one, "middle")
            git("update-ref", "refs/remotes/origin/main", "main")

            previous = os.getcwd()
            self.addCleanup(os.chdir, previous)
            os.chdir(tmp)
            runs = {"runs": lambda: [self.run_info(warmed, "success")]}
            with patch.dict(wait.__globals__, runs):
                for base in (one, two):
                    with self.subTest(base=base), patch("builtins.print") as output:
                        wait(base)
                        self.assertIn("merge the lower PR first", str(output.mock_calls))
                with patch("builtins.print") as output:
                    wait("origin/main")
                    self.assertNotIn("lower PR", str(output.mock_calls))
                # The lower PR lands while the upper one waits.
                git("switch", "-q", "main")
                git("merge", "-q", "--no-ff", "-m", "land lower", "lower")
                with patch("builtins.print"), self.assertRaisesRegex(SystemExit, "superseded"):
                    wait(one)
            os.chdir(previous)

    def test_superseded_head_cannot_queue(self):
        with patch.dict(os.environ, {"PR_NUMBER": "42", "PR_HEAD": "old"}), \
                patch("subprocess.check_output", return_value="new"):
            with self.assertRaisesRegex(SystemExit, "newer PR head"):
                wait.__globals__["check_head"]()

    def test_push_filter_matches(self):
        workflow = Path(".github/workflows/cache-warm.yml").read_text()
        paths = workflow.split("    paths:\n", 1)[1].split("  schedule:", 1)[0]
        self.assertEqual({line.strip()[2:].removesuffix("/**") for line in paths.splitlines()
                          if line.strip().startswith("- ")}, set(wait.__globals__["INPUTS"]))


class LocalCache(unittest.TestCase):
    def check(self, state, ceiling=25):
        graph = "@@ target\n[]\n##\n- runtime\n@@ runtime\n[]\n##\n[]"
        states = f"cached target\n{state} runtime"
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "local"
            with patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}), \
                    patch("sys.argv", ["check", "--local-marker", str(marker), "target", str(ceiling)]), \
                    patch.dict(cache.__globals__, {"bst": Mock(side_effect=[graph, states, states])}):
                return cache(), marker.exists()

    def test_local_only(self):
        self.assertEqual(self.check("cached"), (0, True))
        for state in ("available", "failed", "not cached"):
            self.assertEqual(self.check(state), (0, False))
        self.assertEqual(self.check("unknown"), (2, False))
        self.assertEqual(self.check("failed", 0), (1, False))

    def test_build_order(self):
        main = task["main"]
        for local, storage, expected in [(True, 0, 1), (False, 1, 2), (False, 0, 3)]:
            def invoke(cmd, **kwargs):
                if "--local-marker" in cmd and local:
                    Path(cmd[cmd.index("--local-marker") + 1]).touch()
                return SimpleNamespace(returncode=storage if "toolchain-cache-check" in cmd[0] else 0)

            with patch.dict(os.environ, {"usage_max_builds": "25"}, clear=True), \
                    patch.dict(main.__globals__, {"git": lambda *args: ".", "sys": Mock(),
                               "plan": lambda base: (["target"], [], [], [], False)}), \
                    patch("subprocess.run", side_effect=invoke) as calls:
                main.__globals__["sys"].executable = "python"
                self.assertEqual(main(), storage)
                self.assertEqual(calls.call_count, expected)
                if expected == 3:
                    self.assertIn("--retry-failed", calls.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
