"""Use the pinned SPDX generator with only bst show stubbed."""

import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

import sbom_reuse as sbom


HEAD = "a" * 40
GRAPH = "---\ntest.bst\n---\nmanual\n---\n[]\n---\n[]\n---\n[]\n---\n{}\n---\n{}\n---\n{}\n"


class ReuseTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(root))
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_SHA": HEAD, "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_JOB": "publish", "RUNNER_TEMP": root, "GITHUB_OUTPUT": "step",
            "KRYTIS_SBOM_PRODUCE": "1", "XDG_CONFIG_HOME": root,
        }))
        self.repo = self.enterContext(sbom.Repo.init("."))
        self.repo.refs[b"HEAD"] = HEAD.encode()
        self.show = self.enterContext(patch.object(sbom.frontend, "run_bst_show",
                                                   return_value=Mock(stdout=GRAPH)))
        self.args = ["reuse", "out", "--spdx-name", "krytis", "--spdx-namespace",
                     f"https://github.com/starlit-os/krytis/sbom/{HEAD}",
                     "--spdx-creator", "Tool: buildstream-sbom", "--deps", "all",
                     "-o", "x86_64_v3", "true", "test.bst"]
        for directory in ("elements", "files/local", "patches", "include", "mise/tasks",
                          ".bst/staged-junctions"):
            Path(directory).mkdir(parents=True)
        for name in ("project.conf", "pyproject.toml", "uv.lock", "mise/tasks/sbom",
                     "cosign.pub", "files/local/file", ".bst/staged-junctions/source"):
            Path(name).write_text("initial")
        Path("include/image-version.yml").write_text(f"image-version: '1'\ncommit: '{HEAD}'")
        Path("elements/test.bst").write_text(
            "sources:\n- kind: local\n  path: files/local\n- kind: local\n  path: cosign.pub\n"
            f"- kind: git_repo\n  ref: {HEAD}\n")
        self.invoke()
        self.assertEqual(self.show.call_count, 1)
        ticket = Path("step").read_text().strip().split("=")[1]
        self.raw = Path(ticket.split(":")[0]) / "raw"
        self.original = self.raw.read_bytes()
        os.environ.pop("KRYTIS_SBOM_PRODUCE")
        os.environ["KRYTIS_SBOM_TICKET"] = ticket
        self.generate = self.enterContext(patch.object(sbom.frontend, "main", wraps=sbom.frontend.main))

    def invoke(self):
        with patch.object(sys, "argv", self.args.copy()):
            sbom.main()

    def miss(self):
        self.generate.reset_mock()
        Path("out").write_text("stale")
        self.invoke()
        self.generate.assert_called_once()
        self.assertTrue(json.loads(Path("out").read_bytes())["packages"])

    def test_both_subjects(self):
        for path in ("files/fakecap", "files/boot-keys"):
            Path(path).mkdir()
            (Path(path) / "ignored").touch()
            Path("out").write_text("stale")
            self.invoke()
            self.assertEqual(Path("out").read_bytes(), self.original)
        self.generate.assert_not_called()
        self.assertEqual(self.show.call_count, 3)

    def test_sources(self):
        self.repo.refs[b"HEAD"] = b"b" * 40
        self.miss()
        self.repo.refs[b"HEAD"] = HEAD.encode()
        for name in ("uv.lock", "cosign.pub", "include/image-version.yml",
                     ".bst/staged-junctions/source", "elements/test.bst", "mise/tasks/sbom"):
            with self.subTest(name=name):
                path = Path(name)
                old = path.read_text()
                path.write_text(old.replace(HEAD, "b" * 40) + "\n")
                self.miss()
                path.write_text(old)
        new = Path("files/local/new")
        new.touch()
        self.miss()
        new.unlink()
        new.symlink_to("file")
        self.miss()
        new.unlink()
        Path("files/local/file").chmod(0o755)
        self.miss()
        Path("cosign.pub").unlink()
        self.miss()

    def test_unpinned_and_workspaces(self):
        Path(".bst2").mkdir()
        Path(".bst2/workspaces.yml").touch()
        self.miss()
        Path(".bst2/workspaces.yml").unlink()
        Path("elements/test.bst").write_text("sources: [{kind: tar}]")
        with self.assertRaises(KeyError):
            sbom.fingerprint(sbom.frontend.argparse.Namespace(spdx_namespace=self.args[5]))
        self.miss()

    def test_ticket_and_document(self):
        for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB", "KRYTIS_SBOM_TICKET"):
            with patch.dict(os.environ, {key: "changed"}):
                self.miss()
        altered = self.original.replace(b"test.bst", b"evil.bst")
        self.raw.write_bytes(altered)
        self.raw.with_suffix(".sha256").write_text(sbom.digest(altered))
        self.miss()
        self.raw.write_bytes(b"{")
        self.miss()
        self.raw.unlink()
        self.miss()

    def test_options_namespace_and_probe(self):
        for index in (5, -2):
            old = self.args[index]
            self.args[index] += "changed"
            self.miss()
            self.args[index] = old
        self.show.return_value.stdout = GRAPH + "\n"
        self.miss()
        self.show.side_effect = [OSError(), Mock(stdout=GRAPH)]
        self.miss()

    def test_changed_during_probe_and_generation_failure(self):
        def mutate(config):
            Path("cosign.pub").write_text("changed")
            return Mock(stdout=GRAPH)
        self.show.side_effect = mutate
        self.miss()
        self.generate.side_effect = SystemExit(1)
        with self.assertRaises(SystemExit):
            self.invoke()


if __name__ == "__main__":
    unittest.main()
