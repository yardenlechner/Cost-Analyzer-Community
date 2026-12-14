"""Compare indexed candidate selection with the full exact-TOD accounting path."""
import csv
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from peak_jobs import WindowIndex, build
from test_peak_jobs import sample


class JobWindowIndexTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "jobs.csv"
        self.mapping = {"A": ("C", "LA"), "B": ("C", "LB")}

    def write(self, rows):
        with self.path.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)

    def test_exact_crossing_duplicate_zero_and_unmapped_match_full_scan(self):
        carry = sample("2025-01-10T07:00:00")
        carry["interval_end_tod_hex"] = f'{int(carry["interval_end_tod_hex"],16)+1:016x}'
        zero = sample("2025-01-10T08:00:00", 0, cpu="0", srb="0")
        other = sample("2025-01-10T11:59:00", 600, sid="B")
        rows = [carry, carry, zero, other, dict(other, sid="X"), sample("2025-01-15T10:00:00")]
        self.write(rows)
        with closing(sqlite3.connect(":memory:")) as db:
            index = WindowIndex(db, self.path)
            for end_hour in ("2025-01-10T11:00:00", "2025-01-10T12:00:00"):
                for scope in (["LA"], ["LB"], ["LA", "LB"]):
                    with self.subTest(end=end_hour, scope=scope):
                        direct = build(self.path, self.mapping, "C", end_hour, lpars=scope)
                        self.assertEqual(build(index, self.mapping, "C", end_hour, lpars=scope), direct)
                        self.assertEqual(direct["quality"]["input_rows"], len(rows))
                        if end_hour.endswith("11:00:00") and "LA" in scope:
                            self.assertEqual(direct["quality"]["exact_duplicate_rows"], 1)
                            self.assertEqual(direct["quality"]["zero_duration_rows"], 1)

    def test_index_rejects_invalid_tod_outside_requested_period(self):
        invalid = sample("2025-03-20T03:00:00")
        invalid["interval_end_tod_hex"] = "invalid"
        self.write([sample("2025-01-10T09:00:00"), invalid])
        with closing(sqlite3.connect(":memory:")) as db:
            with self.assertRaisesRegex(ValueError, "invalid TOD hex"):
                WindowIndex(db, self.path)
        with self.assertRaisesRegex(ValueError, "invalid TOD hex"):
            build(self.path, self.mapping, "C", "2025-01-10T11:00:00")
