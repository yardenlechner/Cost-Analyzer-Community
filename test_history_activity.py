"""Hourly Studio History evidence from real archive ingestion."""
from contextlib import contextmanager
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import history_activity
import site_store
from test_smf30 import fixture
from test_smf72 import synthetic72


COMMITTEE = Path(__file__).resolve().parent / "examples/committee.rdw"


@unittest.skipUnless(find_spec("duckdb"), "optional DuckDB dependency")
class HistoryActivityTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "sid=FAKE" / "store's data"

    def ingest(self, source):
        site_store.ingest(self.root, [source])
        return site_store._snapshot(self.root)[1]

    def test_private_spill_directory_lifetime(self):
        parts = self.ingest(COMMITTEE)
        connect = site_store._engine
        observed = []

        @contextmanager
        def monitor():
            with connect() as engine:
                try:
                    yield engine
                finally:
                    path, = engine.execute("SELECT current_setting('temp_directory')").fetchone()
                    observed.append(Path(path))
                    self.assertEqual(Path(path).parent, self.root.resolve())
                    self.assertTrue(Path(path).is_dir())

        with patch.object(site_store, "_engine", monitor):
            history_activity.build(self.root, parts)
            with self.assertRaises(ValueError):
                history_activity.build(self.root, [("missing.parquet", "jobs", "2025-01")])
        self.assertEqual(len(set(observed)), 2)
        self.assertFalse(any(path.exists() for path in observed))

    def test_mixed_archive_and_local_window(self):
        parts = self.ingest(COMMITTEE)
        result = history_activity.build(self.root, parts)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["counts"], dict(workloads=96, jobs=64, products=8))
        self.assertEqual(result["overlaps"], {"workloads": 0, "jobs": 0})
        self.assertEqual(result["groups"], dict(workloads=24, jobs=16, products=2))
        self.assertFalse(any(result["truncated"].values()))
        self.assertNotIn("serviceTotals", result)
        self.assertEqual([r["product"] for r in result["products"]], ["DM000001"] * 2)
        hour = "2025-01-10T08:00:00"
        result = history_activity.build(self.root, parts, hour, "2025-01-10T09:00:00")
        self.assertEqual(result["counts"], dict(workloads=12, jobs=8, products=1))
        self.assertEqual(result["products"], [])
        for row in result["workloads"] + result["jobs"]:
            self.assertEqual((row["sid"], row["hour"], row["rows"]), ("DM01", hour, 4))
        workloads = {(r["class_type"], r["workload"]): r["tcb_su"] for r in result["workloads"]}
        self.assertEqual(workloads[("service", "BATCH")], 8000)
        self.assertEqual(workloads[("report", "OVERLAP")], 8008000)
        self.assertEqual([(r["job_id"], r["cpu_seconds"]) for r in result["jobs"]],
                         [("JOB00002", 400), ("JOB00001", 0)])

    def test_bounded_groups_preserve_counts(self):
        parts = self.ingest(COMMITTEE)
        with patch.object(history_activity, "MAX_GROUPS", 1):
            result = history_activity.build(self.root, parts)
        self.assertEqual(result["counts"], dict(workloads=96, jobs=64, products=8))
        self.assertEqual(result["groups"], dict(workloads=24, jobs=16, products=2))
        for family, truncated in result["truncated"].items():
            self.assertTrue(truncated)
            self.assertEqual(len(result[family]), 1)
        self.assertEqual(result["jobs"][0]["cpu_seconds"], 800)
        self.assertEqual(result["workloads"][0]["class_type"], "service")
        totals = result["serviceTotals"]
        self.assertIsNone(totals["workload"])
        self.assertIsNone(totals["class_name"])
        self.assertEqual(totals["importance"][0]["rows"], 64)

    def test_selected_and_represented_subtypes(self):
        self.ingest(COMMITTEE)
        with patch.object(history_activity, "MAX_GROUPS", 1):
            result = site_store.query_auto(self.root, summarize=history_activity.build)["historyActivity"]
        self.assertEqual(result["workloadReason"], "")
        self.assertIn(dict(type=72, subtype=3, observed=96, decoded=96, stored=96, selected=96, displayed=4),
                      result["stages"])
        self.assertIn(dict(type=89, subtype=1, observed=8, decoded=8, stored=8, selected=8, displayed=1),
                      result["stages"])
        self.assertIn(dict(type=30, subtype=2, observed=64, decoded=64, stored=64, selected=64, displayed=4),
                      result["stages"])

    def test_service_totals_cover_full_window_without_reports(self):
        parts = self.ingest(COMMITTEE)
        with patch.object(history_activity, "MAX_GROUPS", 2):
            result = history_activity.build(self.root, parts, end="2025-01-10T10:00:00")
        totals = result["serviceTotals"]
        for key in ("workload", "class_name"):
            self.assertEqual({r[key]: r["tcb_su"] for r in totals[key]},
                             {"BATCH": 16000, "ONLINE": 8016000})
        self.assertEqual(totals["importance"], [dict(sysplex="PLEX", policy="POLICY",
                                                     importance=0, rows=16, tcb_su=8032000, srb_su=0,
                                                     gp_seconds=800)])

    def test_gp_seconds_with_legacy_and_mixed_partitions(self):
        parts = self.ingest(COMMITTEE)
        path = next(self.root / path for path, family, _ in parts if family == "workloads")
        legacy = ("legacy.parquet", "workloads", "2025-01")
        current = ("current.parquet", "workloads", "2025-01")
        with site_store._engine() as engine:
            for part, field, selector in ((legacy, "", "= 0"), (current, ", '1.25' AS gp_seconds", "> 0")):
                engine.execute(f"""
                    COPY (SELECT sid, sysplex, system, policy, workload, class_type, class_name,
                                 period, importance, tcb_su, srb_su, local_start, duration_ms {field}
                          FROM read_parquet(?, hive_partitioning=false)
                          WHERE minute(local_start) {selector}) TO ? (FORMAT PARQUET)
                """, [str(path), str(self.root / part[0])])
        for selection, expected in (([legacy], None), ([current], 3.75), ([legacy, current], None)):
            with self.subTest(selection=selection), patch.object(history_activity, "MAX_GROUPS", 2):
                result = history_activity.build(self.root, selection, end="2025-01-10T09:00:00")
                self.assertEqual(result["overlaps"]["workloads"], 0)
                self.assertEqual([r["gp_seconds"] for r in result["workloads"]], [expected] * 2)
                totals = result["serviceTotals"]
                self.assertEqual([r["gp_seconds"] for r in totals["workload"]], [expected] * 2)
                self.assertEqual(totals["importance"][0]["gp_seconds"], None if expected is None else 7.5)

    def test_incomplete_service_totals(self):
        source = self.root.parent.parent / "partial.rdw"
        missing = synthetic72()
        missing[14:18] = "T002".encode("cp037")
        missing[196] = 0x60
        source.write_bytes(synthetic72() + missing)
        parts = self.ingest(source)
        with patch.object(history_activity, "MAX_GROUPS", 1):
            totals = history_activity.build(self.root, parts)["serviceTotals"]
        self.assertIsNone(totals["importance"])
        for key in ("workload", "class_name"):
            row, = totals[key]
            self.assertEqual(row["rows"], 4)
            self.assertIsNone(row["tcb_su"])
            self.assertIsNone(row["srb_su"])

    def test_header_changes_do_not_double_activity(self):
        source = self.root.parent.parent / "repeat.rdw"
        job, workload = fixture(), synthetic72()
        job[9] ^= 1
        workload[9] ^= 1
        report = synthetic72()
        report[196] = 0x80
        source.write_bytes(fixture() + job + synthetic72() + workload + report)
        parts = self.ingest(source)
        with patch.object(history_activity, "MAX_GROUPS", 1):
            result = history_activity.build(self.root, parts)
        self.assertEqual(result["overlaps"], {"jobs": 2, "workloads": 4})
        self.assertEqual(result["counts"], dict(jobs=2, workloads=6, products=0))
        self.assertIsNone(result["jobs"][0]["cpu_seconds"])
        self.assertTrue(result["truncated"]["workloads"])
        for row in [result["workloads"][0], *(rows[0] for rows in result["serviceTotals"].values())]:
            self.assertEqual(row["rows"], 4)
            self.assertIsNone(row["gp_seconds"])
            self.assertIsNone(row["tcb_su"])
            self.assertIsNone(row["srb_su"])

    def test_partial_overlap_across_hours_and_different_steps(self):
        source = self.root.parent.parent / "partial-jobs.rdw"
        first = fixture()
        first[456:460] = (16 * 360000 + 55 * 6000).to_bytes(4, "big")
        first[388:396] = (int.from_bytes(first[388:396], "big") - (300000000 << 12)).to_bytes(8, "big")
        other = fixture()
        other[280:282] = (2).to_bytes(2, "big")
        source.write_bytes(first + fixture() + other)
        parts = self.ingest(source)
        result = history_activity.build(self.root, parts)
        self.assertEqual(result["overlaps"]["jobs"], 2)
        self.assertEqual([r["cpu_seconds"] for r in result["jobs"]], [None, None])
        scoped = history_activity.build(self.root, parts, start="2026-07-19T17:00:00")
        self.assertEqual(scoped["overlaps"]["jobs"], 0)
        self.assertEqual(scoped["jobs"][0]["cpu_seconds"], 3.54)

    def test_workload_overlap_uses_whole_second_start_precision(self):
        source = self.root.parent.parent / "clock.rdw"
        records = []
        for sid, duration, next_start in (("OK01", "0100002f", "0080100f"),
                                         ("BAD1", "0101000f", "0080100f"),
                                         ("BAD2", "0000002f", "0080000f")):
            for start, span in (("0080000f", duration), (next_start, "0100000f")):
                row = synthetic72()
                row[14:18] = sid.encode("cp037")
                row[102:106] = bytes.fromhex(start)
                row[110:114] = bytes.fromhex(span)
                records.append(row)
        source.write_bytes(b"".join(records))
        result = history_activity.build(self.root, self.ingest(source))
        self.assertEqual(result["overlaps"]["workloads"], 8)
        self.assertEqual({row["sid"]: row["tcb_su"] for row in result["workloads"]},
                         {"OK01": 64, "BAD1": None, "BAD2": None})

    def test_unavailable_counters_and_month_pruning(self):
        source = self.root.parent.parent / "missing.rdw"
        missing = fixture(3)
        missing[422] = 0xc0
        other = fixture()
        other[240:248] = "OTHER   ".encode("cp037")
        report = synthetic72()
        report[196] = 0xe0
        source.write_bytes(fixture() + missing + other + synthetic72() + report)
        parts = self.ingest(source)
        result = history_activity.build(self.root, parts)
        jobs = {r["job"]: r for r in result["jobs"]}
        self.assertEqual(jobs["OTHER"]["cpu_seconds"], 1.77)
        self.assertEqual(jobs["DEMOJOB"]["rows"], 2)
        self.assertIsNone(jobs["DEMOJOB"]["cpu_seconds"])
        classes = {r["class_type"]: r for r in result["workloads"]}
        self.assertEqual(classes["service"]["tcb_su"], 32)
        for field in ("importance", "tcb_su", "srb_su"):
            self.assertIsNone(classes["report"][field])
        parts.append(("missing.parquet", "jobs", "2024-03"))
        result = history_activity.build(self.root, parts, end="2024-03-01T00:00:00")
        self.assertEqual(result["counts"], dict(workloads=4, jobs=0, products=0))
