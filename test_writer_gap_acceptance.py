"""Independent binary acceptance for exact UTC writer-interval gaps."""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import historical_caps
from cost_analyzer import build
from examples.make_coverage_gap_demo import write_inputs
from make_demo import HEADER_LENGTH, SYSTEMS, packed, rdw_record

START = "2025-01-10T23:00:00+00:00"
MID = "2025-01-11T00:00:00+00:00"
END = "2025-01-11T02:00:00+00:00"
MINUTE = 60_000_000


class WriterGapAcceptance(unittest.TestCase):
    def test_gap_crosses_midnight_and_an_expected_writer_never_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            path, model = write_inputs(directory)
            target = Path(directory) / "report.zip"
            build([path], target, model, historical=True)
            with ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())
                report = json.loads(archive.read("historical-caps.json"))
        self.assertEqual(report["duplicate_intervals_ignored"], 1)
        writers = {w["lpar"]: w for w in report["coverage_gaps"]}
        expected = {
            "DEMOA1": ("partial", 135, 45, ["DM01"], [
                ("2025-01-10T23:45:00+00:00", "2025-01-11T00:30:00+00:00", 45 * MINUTE)]),
            "DEMOA2": ("complete", 180, 0, ["DM02"], []),
            "ABSENT": ("absent", 0, 180, [], [(START, END, 180 * MINUTE)]),
        }
        self.assertEqual(set(expected), set(writers))
        for lpar, (status, covered, missing, sids, spans) in expected.items():
            with self.subTest(lpar=lpar):
                writer = writers[lpar]
                self.assertEqual((writer["status"], writer["window_microseconds"],
                                  writer["covered_microseconds"], writer["missing_microseconds"]),
                                 (status, 180 * MINUTE, covered * MINUTE, missing * MINUTE))
                self.assertEqual(writer["observed_sids"], sids)
                self.assertEqual(writer["gap_count"], len(spans))
                self.assertEqual([(g["start_utc"], g["end_utc_exclusive"], g["duration_microseconds"])
                                  for g in writer["gaps"]], spans)
                self.assertEqual(writer["overlap_hours_utc"], [])
                self.assertEqual(writer["skipped_sample_hours_utc"], [MID] if lpar == "DEMOA2" else [])
        a = [row for row in report["rows"] if row["lpar"] == "DEMOA1"]
        self.assertEqual([r["temporal_missing_microseconds"] for r in a],
                         [15 * MINUTE, 30 * MINUTE, 0])
        self.assertEqual([r["temporal_coverage"] for r in a], ["partial", "partial", "complete"])
        b = next(r for r in report["rows"] if r["hour_utc"] == MID and r["lpar"] == "DEMOA2")
        self.assertEqual(b["temporal_coverage"], "complete")
        self.assertIn("rmf_skipped_samples", b["issues"])
        self.assertFalse(b["raw_coverage_complete"])

    def test_fractional_gap_nested_overlap_and_clipping(self):
        # 1.250 seconds from just before the requested window covers the first
        # 250 ms. Nothing covers the next 750 ms. The final interval extends
        # beyond midnight and the nested record repeats already-covered time.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "irregular.rdw"
            with path.open("wb") as stream:
                for start, duration in [
                    ((23, 20, 0), "4500000"), ((22, 59, 59), "0001250"),
                    ((23, 0, 1), "1959000"), ((23, 10, 0), "0500000"),
                ]:
                    record = bytearray(rdw_record(SYSTEMS[0], datetime(2025, 1, 10, *start), 40))
                    record[HEADER_LENGTH + 18:HEADER_LENGTH + 22] = packed(duration)
                    stream.write(record)
            report = historical_caps.build(path, start=datetime.fromisoformat(START), end=datetime.fromisoformat(MID))
        writer, = report["coverage_gaps"]
        self.assertEqual(writer["missing_microseconds"], 750_000)
        self.assertEqual(writer["covered_microseconds"], 3_599_250_000)
        self.assertEqual(writer["gaps"], [{
            "start_utc": "2025-01-10T23:00:00.250000+00:00",
            "end_utc_exclusive": "2025-01-10T23:00:01+00:00", "duration_microseconds": 750_000}])
        self.assertEqual(writer["overlap_hours_utc"], [START])
        self.assertEqual(writer["skipped_sample_hours_utc"], [])
        self.assertEqual(report["rows"][0]["temporal_missing_microseconds"], 750_000)

    def test_full_temporal_coverage_can_coexist_with_overlapping_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "overlap.rdw"
            with path.open("wb") as stream:
                for minute in (0, 15, 30, 45, 7):
                    stamp = datetime(2025, 1, 10, 23, minute)
                    stream.write(rdw_record(SYSTEMS[0], stamp, 40))
            report = historical_caps.build(path, start=datetime.fromisoformat(START), end=datetime.fromisoformat(MID))
        writer, = report["coverage_gaps"]
        self.assertEqual((writer["status"], writer["covered_microseconds"], writer["gaps"]),
                         ("complete", 60 * MINUTE, []))
        self.assertEqual(writer["overlap_hours_utc"], [START])
        self.assertIn("overlap", report["rows"][0]["issues"])
        self.assertFalse(report["period_peaks"][0]["raw"]["coverage_complete"])
