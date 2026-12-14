import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from smf70 import iter_records

ROOT = Path(__file__).resolve().parent


class FilterRdwTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "input.rdw"
        self.output = Path(temp.name) / "subset.rdw"
        self.original = (ROOT / "examples/committee.rdw").read_bytes()
        self.source.write_bytes(self.original)

    def run_cli(self, *pairs):
        return subprocess.run([sys.executable, ROOT / "filter_rdw.py", self.source,
                               "--out", self.output, "--keep", *pairs], capture_output=True, text=True)

    def test_committee(self):
        run = self.run_cli("70-1", "89-1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), {
            "records_read": 200, "records_written": 40,
            "kept": {"70-1": 32, "89-1": 8}, "omitted": {"72-3": 96, "30-2": 64},
            "omitted_families": {"WLM": 96, "Job/STC": 64}})
        with self.source.open("rb") as stream:
            expected = b"".join(r for r in iter_records(stream) if r[5] in (70, 89))
        self.assertEqual(self.output.read_bytes(), expected)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_subtypes_order_and_duplicates(self):
        with self.source.open("rb") as stream:
            job = next(r for r in iter_records(stream) if r[5] == 30)
        end = job[:22] + b"\x00\x03" + job[24:]
        other = job[:5] + b"\x06" + job[6:]
        self.source.write_bytes(end + job + other + end)
        run = self.run_cli("30-3", "30-3")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["omitted"], {"30-2": 1, "6": 1})
        self.assertEqual(self.output.read_bytes(), end + end)

    def test_source_aliases(self):
        self.output.hardlink_to(self.source)
        for path in (self.output, self.source.with_suffix(".link"), self.source):
            if not path.exists():
                path.symlink_to(self.source)
            self.output = path
            run = self.run_cli("70-1")
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("must differ", run.stderr)
            self.assertEqual(self.source.read_bytes(), self.original)
            self.assertTrue(path.samefile(self.source))

    def test_errors_keep_previous_output(self):
        self.output.write_bytes(b"previous")
        for pair, data, message in [
            ("70-x", self.original, "TYPE-SUBTYPE"),
            ("30-3", self.original, "no matching"),
            ("70-1", self.original[:-1], "truncated"),
            ("70-1", self.original + b"\x00\x06\x00\x00\x00\x46", "missing subtype"),
        ]:
            self.source.write_bytes(data)
            run = self.run_cli(pair)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(message, run.stderr)
            self.assertEqual(run.stdout, "")
            self.assertEqual(self.output.read_bytes(), b"previous")
