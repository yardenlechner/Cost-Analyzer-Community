"""SMF 30 ending records are identity evidence, never interval counters."""
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import history_activity
import site_store
from test_smf30 import fixture


def ending(subtype, hour):
    row = fixture(subtype)
    row[6:10] = (hour * 360000).to_bytes(4, "big")
    row[10:14] = bytes.fromhex("0125010f")
    row[256:264] = "STEP001 ".encode("cp037")
    row[272:280] = "JOB00001".encode("cp037")
    return row


@unittest.skipUnless(find_spec("duckdb"), "requires DuckDB")
class EndingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "store"
        self.capture = Path(temp.name) / "events.rdw"

    def ingest(self, *records):
        self.capture.write_bytes(b"".join(records))
        return site_store.ingest(self.root, [self.capture], framing="rdw")

    def auto(self):
        return site_store.query_auto(self.root, summarize=history_activity.build)["historyActivity"]

    def test_endings_only_deduplicated_and_incomplete(self):
        invalid = ending(4, 10)
        invalid[32:36] = (450).to_bytes(4, "big")
        self.ingest(ending(5, 9), ending(4, 8), ending(5, 9), invalid)
        self.assertEqual(site_store.inspect_inputs([self.capture])["files"][0]["supported"], 4)
        self.ingest(ending(4, 8))
        result = self.auto()
        self.assertEqual(result["terminationInventory"], 3)
        self.assertEqual(result["terminationAvailable"], 2)
        self.assertEqual(result["terminationCount"], 2)
        self.assertFalse(result["terminationsTruncated"])
        self.assertEqual(result["terminations"], [
            dict(stamp=f"2025-01-10T0{hour}:00:00", sid="TST1", job="DEMOJOB",
                 job_id="JOB00001", step="STEP001", subtype=subtype)
            for subtype, hour in ((4, 8), (5, 9))])
        self.assertEqual(result["counts"]["jobs"], 0)
        self.assertEqual(result["jobs"], [])

    def test_legacy_and_rollback(self):
        self.ingest(ending(4, 8))
        with self.assertRaises(ValueError):
            self.ingest(ending(5, 9), b"\x00\x40\0\0\0")
        self.assertEqual(self.auto()["terminationAvailable"], 1)
        with closing(sqlite3.connect(self.root / "catalog.sqlite")) as db:
            db.execute("DROP TABLE terminations")
        result = self.auto()
        self.assertEqual(result["terminationInventory"], 1)
        self.assertEqual(result["terminationAvailable"], 0)
        self.assertEqual(result["terminations"], [])

    @patch.object(site_store, "MAX_TERMINATIONS", 1)
    def test_window_before_limit(self):
        capture = Path(__file__).resolve().parent / "examples" / "committee.rdw"
        self.ingest(ending(4, 7), ending(5, 8), ending(4, 9), capture.read_bytes())
        result = self.auto()
        self.assertTrue(result["terminationsTruncated"])
        self.assertEqual(result["counts"]["jobs"], 64)
        model = dict(start="2025-01-10T08:00:00", end="2025-01-10T09:00:00",
                     interval_minutes=15, cpcs=site_store._infer(self.root, site_store._snapshot(self.root)[1])[0]["cpcs"])
        report = site_store.query(self.root, model, summarize=history_activity.build)["historyActivity"]
        self.assertEqual(report["terminationCount"], 1)
        self.assertFalse(report["terminationsTruncated"])
        self.assertEqual(report["terminations"][0]["subtype"], 5)
