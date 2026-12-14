"""End-to-end oracles for six UTC hours of evidence straddling midnight."""
import json
import struct
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_historical_peak_demo import make_record, write_inputs
from historical_caps import period_peaks


TIMES = ["2025-01-10T22:00:00+00:00", "2025-01-10T23:00:00+00:00",
         "2025-01-11T00:00:00+00:00", "2025-01-11T01:00:00+00:00",
         "2025-01-11T02:00:00+00:00", "2025-01-11T03:00:00+00:00"]


class HistoricalPeakAcceptance(unittest.TestCase):
    def report(self, change=None):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            capture, model = write_inputs(root)
            if change:
                with capture.open("wb") as stream:
                    for hour in range(6):
                        for quarter in range(4):
                            for writer in range(2):
                                record = make_record(hour, quarter, writer)
                                if change(record, hour, quarter, writer):
                                    stream.write(record)
            output = root / "report.zip"
            build([capture], output, model, historical=True)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                audit = json.loads(archive.read("historical-caps.json"))
                self.assertEqual(len(audit["rows"]), 12)
                self.assertEqual((audit["start_utc"], audit["end_utc_exclusive"]),
                                 (TIMES[0], "2025-01-11T04:00:00+00:00"))
                return {row["lpar"]: row for row in audit["period_peaks"]}, audit["rows"]

    def check_series(self, series, value, hits, second=None, second_hits=()):
        self.assertTrue(series["coverage_complete"])
        self.assertEqual(series["eligible_hours"], 6)
        self.assertEqual(Decimal(series["peak_msu"]), Decimal(value))
        self.assertEqual(series["peak_hours_utc"], [TIMES[i] for i in hits])
        self.assertEqual(series["first_peak_hour_utc"], TIMES[hits[0]])
        self.assertEqual(series["peak_hour_count"], len(hits))
        if second is None:
            self.assertIsNone(series["second_distinct_peak_msu"])
        else:
            self.assertEqual(Decimal(series["second_distinct_peak_msu"]), Decimal(second))
        self.assertEqual(series["second_distinct_hours_utc"], [TIMES[i] for i in second_hits])
        self.assertEqual(series["first_second_distinct_hour_utc"],
                         TIMES[second_hits[0]] if second_hits else None)
        self.assertEqual(series["second_distinct_hour_count"], len(second_hits))

    def check_withheld(self, series, eligible):
        self.assertFalse(series["coverage_complete"])
        self.assertEqual(series["eligible_hours"], eligible)
        for key in ("peak_msu", "second_distinct_peak_msu", "first_peak_hour_utc",
                    "first_second_distinct_hour_utc"):
            self.assertIsNone(series[key])
        for key in ("peak_hours_utc", "second_distinct_hours_utc"):
            self.assertEqual(series[key], [])
        for key in ("peak_hour_count", "second_distinct_hour_count"):
            self.assertEqual(series[key], 0)

    def test_utc_peak_shift_top_two_ties_and_observed_zero(self):
        peaks, hourly = self.report()
        a, b = peaks["DEMOA1"], peaks["DEMOA2"]
        rows = [row for row in hourly if row["lpar"] == "DEMOA1"]
        self.assertEqual([row["hour_utc"] for row in rows], TIMES)
        self.assertEqual([Decimal(row["raw_lac_mean_msu"]) for row in rows], [100,120,120,90,100,90])
        self.assertEqual([Decimal(row["individual_candidate_msu"]) for row in rows], [75,70,70,80,75,80])
        self.assertEqual([row["comparison_basis"] for row in rows if row["hour_utc"] in (TIMES[3], TIMES[5])],
                         ["available_capacity_mean"] * 2)
        self.assertEqual(a["expected_hours"], 6)
        self.check_series(a["raw"], 120, [1, 2], 100, [0, 4])
        self.check_series(a["individual_candidate"], 80, [3, 5], 75, [0, 4])
        self.assertEqual(Decimal(a["raw_minus_candidate_peak_msu"]), 40)
        for series in (b["raw"], b["individual_candidate"]):
            self.check_series(series, 0, range(6))
        self.assertEqual(Decimal(b["raw_minus_candidate_peak_msu"]), 0)

    def test_unusable_wla_and_changing_dc_withhold_only_candidate_peak(self):
        def missing_wla(record, hour, quarter, writer):
            if (hour, quarter, writer) == (5, 0, 0):
                cpu = struct.unpack_from(">I", record, 36)[0]
                struct.pack_into(">I", record, cpu + 32, 0)
            return True

        def changing_dc(record, hour, quarter, writer):
            if (hour, quarter, writer) == (0, 1, 0):
                partition = struct.unpack_from(">I", record, 60)[0]
                struct.pack_into(">I", record, partition + 52, 30)
            return True

        for mutate, issue in ((missing_wla, "available_capacity_unavailable"),
                              (changing_dc, "defined_capacity_changed_within_hour")):
            with self.subTest(reason=issue):
                peaks, hourly = self.report(mutate)
                a = peaks["DEMOA1"]
                self.assertEqual(sum(issue in row["issues"] for row in hourly), 1)
                self.check_series(a["raw"], 120, [1, 2], 100, [0, 4])
                self.check_withheld(a["individual_candidate"], 5)
                self.assertIsNone(a["raw_minus_candidate_peak_msu"])
                self.check_series(peaks["DEMOA2"]["individual_candidate"], 0, range(6))

    def test_missing_entire_utc_date_or_single_quarter_suppresses_both_peaks_on_one_lpar(self):
        for retain, eligible in (
                (lambda row, hour, quarter, writer: writer != 0 or hour >= 2, 4),
                (lambda row, hour, quarter, writer: (hour, quarter, writer) != (2, 1, 0), 5)):
            with self.subTest(eligible=eligible):
                peaks, _ = self.report(retain)
                a = peaks["DEMOA1"]
                self.assertEqual(a["expected_hours"], 6)
                self.check_withheld(a["raw"], eligible)
                self.check_withheld(a["individual_candidate"], eligible)
                self.assertIsNone(a["raw_minus_candidate_peak_msu"])
                self.check_series(peaks["DEMOA2"]["raw"], 0, range(6))
                self.check_series(peaks["DEMOA2"]["individual_candidate"], 0, range(6))

    def test_rounded_display_does_not_merge_close_levels_or_change_tie_order(self):
        # Exact means are 1/3000 and 1/3001. Both display as 0.000333 MSU.
        rows = [dict(cpc="C", lpar="A", hour_utc=TIMES[hour], raw_coverage_complete=True,
                     raw_lac_sum=1, observed_count=count, individual_candidate_fraction=[1, count])
                for hour, count in ((2, 3000), (0, 3001), (1, 3000))]
        peak, = period_peaks(rows, 3)
        for series in (peak["raw"], peak["individual_candidate"]):
            self.assertEqual(series["peak_msu"], "0.000333")
            self.assertEqual(series["second_distinct_peak_msu"], "0.000333")
            self.assertEqual(series["peak_msu_fraction"], [1, 3000])
            self.assertEqual(series["second_distinct_peak_msu_fraction"], [1, 3001])
            self.assertEqual(series["peak_hours_utc"], TIMES[1:3])
            self.assertEqual(series["second_distinct_hours_utc"], TIMES[:1])
