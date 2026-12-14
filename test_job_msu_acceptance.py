"""Independent numerical acceptance from the mixed, binary committee capture."""
import json
import struct
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import peak_jobs
import smf30
from job_rates import RateIndex
from cost_analyzer import build
from smf70 import iter_records, parse_record

EXAMPLES = Path(__file__).resolve().parent / "examples"


class JobMsuAcceptance(unittest.TestCase):
    def run_case(self, change=None):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            capture = root / "capture.rdw"
            with (EXAMPLES / "committee.rdw").open("rb") as source, capture.open("wb") as output:
                for record in iter_records(source):
                    edited = bytearray(record)
                    if change:
                        change(edited)
                    output.write(edited)
            report = root / "report.zip"
            build([capture], report, EXAMPLES / "committee-model.json",
                  mapping=EXAMPLES / "committee-job-map.csv", job_windows=True)
            with ZipFile(report) as result:
                self.assertIsNone(result.testzip())
                page = result.read("jobs-peak-1.html").decode()
                data = json.loads(result.read("jobs-peak-1.json"))
                return data, {row["job"]: row for row in data["jobs"]}, page

    def test_archived_peak_window_numerical_oracle(self):
        report, jobs, page = self.run_case()
        self.assertEqual(report["peak_hour"], "2025-01-10T12:00:00")
        context = report["cpc_peak_context"]
        self.assertEqual(Decimal(context["raw_lac_peak_msu"]), 75)
        self.assertEqual(Decimal(context["identified_run_sum_msu"]), Decimal("72.5"))
        self.assertEqual(context["unconvertible_runs"], 0)
        # 0.1 million SU/s. R4HA contribution = recorded million SU / 4 h.
        expected = {"BATCH001": ([0, 80, 80, 0], 40),
                    "ONLINE01": ([40, 40, 40, 10], Decimal("32.5"))}
        for name, (hours, peak) in expected.items():
            with self.subTest(name=name):
                job = jobs[name]
                self.assertEqual([Decimal(cell["observed_gp_msu"]) for cell in job["by_hour"]], hours)
                self.assertEqual([Decimal(cell["observed_peak_contribution_msu"]) for cell in job["by_hour"]],
                                 [Decimal(value) / 4 for value in hours])
                self.assertEqual(Decimal(job["observed_peak_contribution_msu"]), peak)
        self.assertIn("32.5", page)
        self.assertIsNone(report["quality"]["complete_job_capture"])

    def test_started_task_with_and_without_reader_identity(self):
        def started_task(record, anonymous):
            if record[5] != 30:
                return
            ident = struct.unpack_from(">I", record, 32)[0]
            if record[ident:ident+8] == "ONLINE01".encode("cp037"):
                record[ident+32:ident+40] = "STC00002".encode("cp037")
                if anonymous:
                    record[ident+68:ident+72] = bytes(4)

        report, jobs, _ = self.run_case(lambda raw: started_task(raw, False))
        self.assertEqual(jobs["ONLINE01"]["jes_id"], "STC00002")
        self.assertEqual(jobs["ONLINE01"]["observed_peak_contribution_msu"], "32.5")
        report, jobs, _ = self.run_case(lambda raw: started_task(raw, True))
        self.assertNotIn("ONLINE01", jobs)
        self.assertEqual(report["quality"]["unassigned"]["missing_run_identity"]["rows"], 16)
        self.assertEqual(report["cpc_peak_context"]["identified_run_sum_msu"], "40")

    def test_srb_plus_cpt_with_distinct_software_rate(self):
        def patch(record):
            if record[5] == 70:
                control = struct.unpack_from(">I", record, 36)[0]
                struct.pack_into(">II", record, control + 224, 1600, 1)
            if record[5] == 30:
                # Add 25 SRB seconds per quarter on both jobs.
                cpu = struct.unpack_from(">I", record, 56)[0]
                struct.pack_into(">I", record, cpu + 8, 2500)
        _, jobs, _ = self.run_case(patch)
        # BATCH: (1,600 CPT + 16 x 25 SRB) * 0.01 / 4 = 5
        # ONLINE: (1,300 CPT + 16 x 25 SRB) * 0.01 / 4 = 4.25
        self.assertEqual([cell["observed_cpt_plus_cps_seconds"] for cell in jobs["BATCH001"]["by_hour"]],
                         ["100", "900", "900", "100"])
        self.assertEqual(Decimal(jobs["BATCH001"]["observed_peak_contribution_msu"]), 5)
        self.assertEqual(Decimal(jobs["ONLINE01"]["observed_peak_contribution_msu"]), Decimal("4.25"))

    def test_hourly_rate_change_reverses_msu_rank(self):
        def patch(record):
            if record[5] == 70 and parse_record(record).start.hour == 9:
                control = struct.unpack_from(">I", record, 36)[0]
                struct.pack_into(">II", record, control + 224, 16, 1)
        _, jobs, _ = self.run_case(patch)
        # ONLINE at 09h: 400 seconds at 1, plus 900 seconds at 0.1.
        # BATCH had no recorded CPU at 09h, so its value remains 40.
        online, batch = jobs["ONLINE01"], jobs["BATCH001"]
        self.assertEqual(Decimal(online["observed_peak_contribution_msu"]), Decimal("122.5"))
        self.assertEqual(Decimal(batch["observed_peak_contribution_msu"]), 40)
        self.assertEqual((online["rank"], online["peak_contribution_rank"]), (2, 1))
        self.assertEqual((batch["rank"], batch["peak_contribution_rank"]), (1, 2))

    def test_rate_change_flag_withholds_job_conversion(self):
        def change(record):
            if record[5] == 70:
                cpu=struct.unpack_from(">I",record,36)[0]
                record[cpu+5] |= 0x40
        _, jobs, _ = self.run_case(change)
        self.assertIsNone(jobs["ONLINE01"]["observed_peak_contribution_msu"])
        self.assertEqual(jobs["ONLINE01"]["cpt_seconds"],"1300")

    def test_missing_rate_preserves_raw_seconds(self):
        def patch(record):
            if record[5] == 70:
                control = struct.unpack_from(">I", record, 36)[0]
                struct.pack_into(">I", record, control + 224, 0)
        _, jobs, _ = self.run_case(patch)
        for job in jobs.values():
            self.assertIsNone(job["observed_peak_contribution_msu"])
            self.assertTrue(all(cell["observed_gp_msu"] is None for cell in job["by_hour"]))
            self.assertTrue(all(cell["conversion_issues"] for cell in job["by_hour"]))
        self.assertEqual(jobs["ONLINE01"]["cpt_seconds"], "1300")
        self.assertEqual([cell["observed_cpt_plus_cps_seconds"] for cell in jobs["ONLINE01"]["by_hour"]],
                         ["400", "400", "400", "100"])

    def test_one_invalid_timer_only_blocks_affected_run(self):
        def patch(record):
            if record[5] != 30:
                return
            ident = struct.unpack_from(">I", record, 32)[0]
            cpu = struct.unpack_from(">I", record, 56)[0]
            if (record[ident:ident+8] == "ONLINE01".encode("cp037") and
                    struct.unpack_from(">I", record, cpu + 36)[0] == 10 * 3600 * 100):
                # Validity flags active, SRB timer invalid.
                record[cpu+2] = 0xa0
        _, jobs, _ = self.run_case(patch)
        online = jobs["ONLINE01"]
        self.assertIsNone(online["observed_peak_contribution_msu"])
        self.assertIsNone(online["by_hour"][1]["observed_gp_msu"])
        self.assertIsNone(online["by_hour"][1]["observed_cpt_plus_cps_seconds"])
        self.assertTrue(online["by_hour"][1]["conversion_issues"])
        self.assertEqual(Decimal(online["by_hour"][0]["observed_gp_msu"]), 40)
        self.assertEqual(online["cpt_seconds"], "1300")
        self.assertEqual(Decimal(jobs["BATCH001"]["observed_peak_contribution_msu"]), 40)

    def test_binary_rates_for_long_job_interval(self):
        # One 30-minute job record, two RMF intervals. Exercise coverage
        # even when the two 15-minute calibrations do not agree.
        with (EXAMPLES / "committee.rdw").open("rb") as stream:
            all_records = list(iter_records(stream))
        def rmf_at(hour, minute):
            return next(record for record in all_records if record[5] == 70
                        and (parse_record(record).start.hour, parse_record(record).start.minute) == (hour, minute))
        def job_at(hour, minute):
            start = f"2025-01-10T{hour:02}:{minute:02}:00"
            job = bytearray(next(record for record in all_records if record[5] == 30
                                 and smf30.parse_record(record)["interval_start_local"] == start))
            ident = struct.unpack_from(">I", job, 32)[0]
            cpu = struct.unpack_from(">I", job, 56)[0]
            initial = struct.unpack_from(">Q", job, ident+148)[0]
            struct.pack_into(">Q", job, ident+156, initial + 1800 * 4096000000)
            struct.pack_into(">II", job, cpu+4, 20000, 0)
            return job
        first, second = rmf_at(9, 0), rmf_at(9, 15)
        changed = bytearray(second)
        cpu = struct.unpack_from(">I", changed, 36)[0]
        struct.pack_into(">I", changed, cpu + 224, 320)
        job = job_at(9, 0)
        cases = [
            ("constant", [first, second], job, "5", None),
            ("repeat", [first, second, second], job, "5", None),
            ("gap", [first], job, None, "rate_coverage_missing"),
            ("overlap", [first, second, changed], job, None, "rate_coverage_overlaps"),
            ("changed", [first, changed], job, None, "rate_or_writer_changed"),
            # Peak at 12h starts its window at 09h. 08:45–09:00 is outside
            # it. The remaining 100 of 200 observed seconds convert to 2.5.
            ("clipped", [first], job_at(8, 45), "2.5", None),
        ]
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            capture, csv = root / "case.rdw", root / "jobs.csv"
            for label, rates, recorded_job, expected, reason in cases:
                with self.subTest(label=label):
                    capture.write_bytes(b"".join([*rates, recorded_job]))
                    smf30.convert([capture], csv)
                    report = peak_jobs.build(csv, peak_jobs.load_mapping(EXAMPLES / "committee-job-map.csv"),
                                             "3931-02-0000000000000001", "2025-01-10T12:00:00",
                                             rates=RateIndex.from_inputs([capture]))
                    run, = report["jobs"]
                    self.assertEqual(run["observed_peak_contribution_msu"], expected)
                    self.assertEqual(run["conversion_issues"], [reason] if reason else [])
