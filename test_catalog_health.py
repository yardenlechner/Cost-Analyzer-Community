"""Exercise inclusive catalog health through the operator CLI."""
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from examples.make_monthly_peak_contributors_demo import write_inputs
from test_saved_month_comparison import catalog, publish, require


class CatalogHealthTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "catalog.sqlite"

    def rows(self, first, last):
        output = require(catalog(self.db, "health", "site", first, last))
        return [json.loads(line) for line in output.splitlines()]

    def test_failed_rebuild_preserves_snapshot_and_gap(self):
        inputs = write_inputs(self.db.parent)
        jan, feb = [publish(self.db, month, inputs, name="site") for month in ("2024-01", "2024-02")]
        self.assertNotEqual(catalog(self.db, "build", "site", "2024-02", "absent.rdw", "--model", inputs[1], "--map", inputs[2]).returncode, 0)
        publish(self.db, "2024-02", inputs, name="other")
        before = self.db.read_bytes()
        rows = self.rows("2024-01", "2024-03")
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual([(r["month"], r["publication"], r["digest"]) for r in rows],
                         [("2024-01", "available", jan), ("2024-02", "available", feb),
                          ("2024-03", "missing", None)])
        self.assertEqual(rows[0]["latest_run"]["status"], "ok")
        self.assertEqual(rows[1]["latest_run"]["status"], "failed")
        self.assertIn("absent.rdw", rows[1]["latest_run"]["detail"])
        self.assertIsNone(rows[2]["latest_run"])
        self.assertEqual(require(catalog(self.db, "export", "site", "2024-02", self.db.with_suffix(".zip"))), feb)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE archives SET payload=x'00' WHERE digest=?", (feb,))
        self.assertEqual(self.rows("2024-02", "2024-02")[0]["publication"], "damaged")

        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE archives SET payload='not a blob' WHERE digest=?", (feb,))
        february, march = self.rows("2024-02", "2024-03")
        self.assertEqual(february["publication"], "damaged")
        self.assertEqual(march["publication"], "missing")

    def test_validation_and_failure_without_publication(self):
        self.assertNotEqual(catalog(self.db, "health", "site", "2024-01", "2024-02").returncode, 0)
        self.assertFalse(self.db.exists())
        self.assertNotEqual(catalog(self.db, "build", "site", "2024-01", "absent.rdw").returncode, 0)
        dec, jan = self.rows("2023-12", "2024-01")
        self.assertIsNone(dec["latest_run"])
        self.assertEqual(jan["publication"], "missing")
        self.assertEqual(jan["latest_run"]["status"], "failed")
        for first in ("2024-13", "2024-02", "2024-1"):
            result = catalog(self.db, "health", "site", first, "2024-01")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
