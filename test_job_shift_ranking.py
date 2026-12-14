"""Compare the Overview worker's batch with ordinary single-plan CLI replays."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import cost_analyzer
import job_group_plan
import smf70
from smf72 import parse_record
from test_job_group_plan import FIXTURE, filtered_capture, peak_row, report
from test_job_group_shift import SHIFT


class ShiftRanking(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def compare(self, offsets, capture=FIXTURE[0]):
        path = self.root / "batch.zip"
        cost_analyzer.build([capture], path, FIXTURE[1], mapping=FIXTURE[2], workload_job_map=FIXTURE[3],
                            job_group_plan=SHIFT, additional_job_shifts=offsets)
        with ZipFile(path) as archive:
            return json.loads(archive.read("job-group-plan.json"))["shift_ranking"]

    def test_batch_reads_once_and_matches_every_bound_cli_replay(self):
        with patch("smf70.iter_records", wraps=smf70.iter_records) as raw, \
                patch("job_group_plan.job_intervals", wraps=job_group_plan.job_intervals) as jobs:
            rows = self.compare([-3, 4, 2, 5, 3, -2])
            self.assertEqual((raw.call_count, jobs.call_count), (1, 1))
        self.assertEqual([(r["plan"]["shift"]["hours"], r["rank"], r["peak"] and r["peak"]["msu"],
                           r["retained_million_su"], r["placement"]["known_outside_horizon_million_su"])
                          for r in rows], [
            (2, 1, "180", "40", "0"), (3, 1, "180", "40", "0"), (4, 1, "180", "40", "0"),
            (1, 4, "181.5", "40", "0"), (-2, 5, "190", "40", "0"),
            (-3, None, None, None, "6"), (5, None, None, None, "34")])
        for row in rows:
            plan = self.root / "selected.json"
            plan.write_text(json.dumps(row["plan"]))
            single = report(self.root / "replay.zip", plan=plan)
            self.assertNotIn("shift_ranking", single)
            self.assertEqual(row["peak"], peak_row(single, "CPC", None)["scenario_peak"])
            for key in ("blockers", "placement", "plan", "status"):
                self.assertEqual(row[key], single[key])
            self.assertNotIn("workload_hours", row)

    def test_unrelated_missing_lpar_observation_blocks_ranking(self):
        def omit(record):
            row = parse_record(record)[0] if record[5] == 72 else None
            if row and row["sid"] == "DM02" and row["class_type"] == "service" and "T15:" in row["interval_start_local"]:
                return None
            return record

        rows = self.compare([2], filtered_capture(self.root / "gap.rdw", omit))
        for row in rows:
            self.assertEqual((row["status"], row["rank"], row["complete_windows"], row["total_windows"]),
                             ("incomplete_cpc_windows", None, 4, 5))
            self.assertEqual(row["retained_million_su"], "40")

    def test_invalid_choices_and_exact_order(self):
        for offsets in ([], [1], [3, 3], [0], [True], [2.5], [10**10], list(range(2, 26))):
            with self.subTest(offsets=offsets), self.assertRaises(ValueError):
                self.compare(offsets)
        rows = [dict(status="shifted", peak=dict(msu=value), plan=dict(shift=dict(hours=i)))
                for i, value in enumerate(("1.00000000000000000001", "1", "3/3"), 1)]
        self.assertEqual([(r["plan"]["shift"]["hours"], r["rank"]) for r in job_group_plan.rank_shifts(rows)],
                         [(2, 1), (3, 1), (1, 3)])
