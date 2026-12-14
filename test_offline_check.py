"""Offline rebuild and synthetic-only replay acceptance tests."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import offline_check
import replay_fixture


class OfflineTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def run_script(self, *args):
        return subprocess.run([sys.executable, "-B", *args], cwd=self.work, check=True,
                              stdout=subprocess.PIPE, text=True).stdout

    def test_full_rebuild_from_another_working_directory(self):
        output = self.run_script(offline_check.ROOT / "offline_check.py")
        self.assertIn("PASS engine", output)
        self.assertIn("match manifest.json", output)
        self.assertIn("PASS runtime", output)
        self.assertFalse(list(self.work.iterdir()))

    def test_text_only_instructions(self):
        # REBUILD.md's text-only route must not require any imported binary.
        for glob in ("*.py", "*.js", "*.json", "*-panel.html", "planning-template.html"):
            for source in offline_check.ROOT.glob(glob):
                shutil.copyfile(source, self.work / source.name)
        (self.work / "examples").mkdir()
        for name in ("make_evidence.py", "raw-model.json", "mvm-model.json"):
            shutil.copyfile(offline_check.ROOT / "examples" / name, self.work / "examples" / name)
        self.run_script("make_demo.py", "examples")
        self.run_script("examples/make_evidence.py")
        output = self.run_script("offline_check.py", "--engine-only")
        self.assertIn("CPC-A 155, CPC-B 107", output)
        self.run_script("validate_site.py", "examples/synthetic70.rdw", "examples/evidence89.rdw",
                        "--model", "examples/mvm-model.json", "--mapping", "examples/synthetic70-map.csv",
                        "--report", "baseline.json")
        checks = json.loads((self.work / "baseline.json").read_bytes())["checks"]
        self.assertEqual([c["status"] for c in checks if c["code"] == "VALIDATION_RUN"], ["PASS"])

    def test_replays_leave_only_synthetic_inputs(self):
        for code, status in replay_fixture.CASES.items():
            with self.subTest(code=code):
                output = self.run_script(offline_check.ROOT / "replay_fixture.py", code, code)
                self.assertIn(f"REPRODUCED {code} {status}", output)
                files = {p.name: p.read_bytes() for p in (self.work / code).iterdir()}
                self.assertEqual(files, replay_fixture.example(code))
                self.assertEqual(files.keys(), offline_check.FIXTURES.keys())

    def test_refuse_changed_example_or_existing_directory(self):
        (self.work / "examples").mkdir()
        (self.work / "examples/synthetic70.rdw").write_bytes(b"private")
        target = self.work / "output"
        with patch.object(offline_check, "ROOT", self.work):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                replay_fixture.replay("RDW_BOUNDARIES", target)
        self.assertFalse(target.exists())
        target.mkdir()
        sentinel = target / "synthetic70.rdw"
        sentinel.write_bytes(b"prior output")
        with self.assertRaises(FileExistsError):
            replay_fixture.replay("RDW_BOUNDARIES", target)
        self.assertEqual(sentinel.read_bytes(), b"prior output")

    def test_unexpected_check_never_published(self):
        with patch.dict(replay_fixture.CASES, RDW_BOUNDARIES="WARNING"):
            with self.assertRaisesRegex(ValueError, "not reproduced"):
                replay_fixture.replay("RDW_BOUNDARIES", self.work / "output")
        self.assertFalse(list(self.work.iterdir()))
