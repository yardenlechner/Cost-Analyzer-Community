"""Exercise the reconstruction check independently of the Studio server."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

import verify_reports


class ReferenceReports(unittest.TestCase):
    def test_reproduce(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(verify_reports.main(), 0)
        self.assertIn("OK generated capacity (14 files)", output.getvalue())
        self.assertIn("OK generated operations (32 files)", output.getvalue())

    def test_missing_unexpected_changed(self):
        before = {"jobs.csv": "a", "counts.json": "b", "summary.html": "c"}
        after = {"jobs.csv": "d", "extra.csv": "e", "summary.html": "c"}
        self.assertEqual(list(verify_reports.differences(before, after)), [
            "counts.json missing", "extra.csv unexpected", "jobs.csv SHA-256 mismatch",
        ])

    def test_hash_only_normalizes_line_endings(self):
        digest = verify_reports.digest
        self.assertEqual(digest(b"a\r\nb"), digest(b"a\nb"))
        self.assertNotEqual(digest(b"a\nb"), digest(b"a\nb "))
