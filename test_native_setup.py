"""Offline preparation and strict preflight with synthetic inputs only."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import native_setup
import start


ROOT = native_setup.PROJECT


class NativeSetupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def text_copy(self):
        for folder in ("examples", "samples"):
            (self.root / folder).mkdir()
        for name in (*native_setup.TEXT, "examples/make_evidence.py",
                     "examples/make_committee.py", "examples/make_gp_control.py"):
            shutil.copyfile(ROOT / name, self.root / name)

    def test_restore_from_text_only_and_leave_existing_files_alone(self):
        self.text_copy()
        with self.assertRaisesRegex(ValueError, "native_setup.py"):
            native_setup.verify(self.root)
        original = self.root / "samples/gp-control.rdw"
        shutil.copyfile(ROOT / "samples/gp-control.rdw", original)
        before = original.stat().st_mtime_ns
        native_setup.prepare(self.root)
        native_setup.prepare(self.root)
        self.assertEqual(before, original.stat().st_mtime_ns)
        for name in native_setup.DEMOS:
            self.assertEqual((self.root / name).read_bytes(), (ROOT / name).read_bytes())

    def test_unrecognized_file_aborts_before_generation(self):
        self.text_copy()
        existing = self.root / "samples/gp-control.rdw"
        existing.write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            native_setup.prepare(self.root)
        self.assertEqual(existing.read_bytes(), b"unexpected")
        self.assertFalse((self.root / "examples/synthetic70.rdw").exists())

    def test_reject_generator_drift_before_publish(self):
        self.text_copy()
        with (self.root / "examples/make_gp_control.py").open("a") as script:
            script.write('\n(ROOT / "examples/gp-control.rdw").write_bytes(b"wrong")\n')
        with self.assertRaisesRegex(ValueError, "Generator SHA-256"):
            native_setup.prepare(self.root)
        self.assertFalse(any((self.root / name).exists() for name in native_setup.DEMOS))

    def test_duckdb_optional_only_for_basic_check(self):
        with patch.dict(sys.modules, duckdb=None):
            start.check_duckdb(self.root)
            with self.assertRaisesRegex(SystemExit, "requires DuckDB"):
                start.check_duckdb(self.root, native_setup.DUCKDB)
        with patch.dict(sys.modules, duckdb=type("Other", (), {"__version__": "0"})):
            with self.assertRaisesRegex(SystemExit, "found 0"):
                start.check_duckdb(self.root, native_setup.DUCKDB)

    def test_site_check_uses_temporary_store(self):
        try:
            import duckdb
        except ImportError:
            self.skipTest("requires the site wheel")
        if duckdb.__version__ != native_setup.DUCKDB or sys.version_info < (3, 11):
            self.skipTest("requires site runtime")
        history = self.root / "untouched"
        result = subprocess.run([sys.executable, ROOT / "start.py", "--check-site", "--store", history],
                                text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("48 intervals, 12 registrations in Store and Studio", result.stdout)
        self.assertFalse(history.exists())


if __name__ == "__main__":
    unittest.main()
