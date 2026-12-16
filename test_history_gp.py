"""Optional service-period GP observations in the local archive."""
from collections import Counter
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import site_store
import smf70
import smf72
import workload_rollup


EX = Path(__file__).resolve().parent / "examples"
MODEL = EX / "committee-model.json"
INPUT = EX / "committee.rdw"


@unittest.skipUnless(find_spec("duckdb"), "optional DuckDB dependency")
class HistoryGPTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.root = self.base / "store"
        with INPUT.open("rb") as stream:
            self.records = [record for record in smf70.iter_records(stream) if record[5] == 72]

    def test_measured_service_matches_workload_rollup(self):
        reference = workload_rollup.Capture(json.loads(MODEL.read_text()), None)
        for record in self.records:
            reference.add_72(record, smf72.parse_record(record))
        expected = Counter()
        for periods in reference.periods.values():
            for workload, seconds in periods.values():
                expected[workload] += seconds
        site_store.ingest(self.root, [INPUT])
        part, = self.root.glob("*/workloads/*/*.parquet")
        with site_store._engine() as db:
            rows = db.execute("""
                SELECT workload, hour(local_start), sum(gp_seconds::DOUBLE), count(gp_seconds)
                FROM read_parquet(?) GROUP BY ALL
            """, [str(part)]).fetchall()
        actual = Counter()
        by_hour = {}
        for name, hour, seconds, count in rows:
            if name == "OVERLAP":
                self.assertEqual((seconds, count), (None, 0))
            else:
                self.assertEqual(count, 4)
                actual[name] += seconds
            by_hour[name, hour] = seconds
        self.assertEqual(actual, expected)
        self.assertEqual(by_hour["BATCH", 8], 0)
        self.assertEqual(by_hour["BATCH", 10], 800)
        self.assertIsNone(by_hour["OVERLAP", 10])

    def test_invalid_optional_fields_retain_workload_row(self):
        record = self.records[0]
        product, control, period = (int.from_bytes(record[i:i+4], "big") for i in (28, 36, 60))
        for pos, value in ((18, 0), (product + 30, 0x40), (control, 0x20), (control, 0x40),
                           (control + 161, 0), (period + 7, 0), (period + 8, 0)):
            with self.subTest(offset=pos, value=value):
                changed = bytearray(record)
                changed[pos] = value
                (family, row), = site_store._decode(changed, None, None, None)
                self.assertEqual(family, "workloads")
                self.assertIsNone(row[-1])

    def test_incremental_ingest_with_legacy_workloads(self):
        first = self.base / "first.rdw"
        first.write_bytes(self.records[0])
        site_store.ingest(self.root, [first])
        part, = self.root.glob("*/workloads/*/*.parquet")
        legacy = self.base / "legacy.parquet"
        with site_store._engine() as db:
            db.execute("""COPY (SELECT * EXCLUDE (gp_seconds) FROM read_parquet(?, hive_partitioning=false))
                          TO ? (FORMAT PARQUET)""", [str(part), str(legacy)])
        legacy.replace(part)
        site_store.ingest(self.root, [INPUT])
        self.assertEqual(site_store.query(self.root, MODEL)["counts"]["workloads"], 96)
        self.assertEqual(site_store.HEADERS["workloads"], smf72.COLUMNS)
