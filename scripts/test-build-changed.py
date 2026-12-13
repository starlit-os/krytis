"""Offline regression tests for the oo7 exception to graph-wide skips (#2092)."""

import os
import runpy
import unittest
from types import SimpleNamespace
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
