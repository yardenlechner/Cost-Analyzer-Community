import csv
import json
from pathlib import Path
import tempfile
import unittest

import attribution
import cap_plan
from scenario import read_profiles

BASE = Path(__file__).parent / "examples"


class CapacityPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.csv = self.folder / "captured.csv"
        attribution.build_profiles(BASE / "attribution.rdw", self.csv)
        self.plan = json.loads((BASE / "defined-capacity.json").read_text())
        self.lpar = "DEMOA1"

    def test_golden_deferral(self):
        report = cap_plan.run(self.csv, BASE / "defined-capacity.json", self.folder / "result")
        self.assertEqual((report["before_peak_msu"], report["after_peak_msu"],
                          report["comparable_within_window_peak_reduction_msu"]), ("80", "65", "15"))
        first = {row["workload"]: row for row in report["hours"][0]["workloads"]}
        self.assertEqual(first["ONLINE"]["queued_end_million_su"], "0")
        self.assertEqual(first["BATCH"]["queued_end_million_su"], "60")
        hours, profiles = read_profiles(self.folder / "result" / "after.csv", self.plan["cpc"])
        self.assertEqual(len(hours), 8)
        self.assertEqual(sum(profiles[self.lpar, "BATCH"].values()), 160)
        self.assertTrue(report["queue_cleared_at_end"])
        self.assertEqual(json.loads((self.folder / "result" / "evaluation.json").read_text()), report)
        with self.assertRaisesRegex(ValueError, "new output"):
            cap_plan.run(self.csv, BASE / "defined-capacity.json", self.folder / "result")

    def test_boundary_and_cap_change(self):
        self.plan["defined_capacity"][self.lpar] = 1
        self.plan.pop("max_backlog")
        _, report = cap_plan.simulate(self.csv, self.plan)
        self.assertGreater(int(report["backlog_end_million_su"]), 0)
        self.assertIsNone(report["comparable_within_window_peak_reduction_msu"])
        self.assertTrue(report["hours"][0]["legacy_window_exceeds_new_limit"])
        self.assertEqual(report["hours"][0]["workloads"][0]["executed_million_su"], "0")
        self.plan["max_backlog"] = 1
        with self.assertRaisesRegex(ValueError, "max_backlog"):
            cap_plan.simulate(self.csv, self.plan)

    def test_peak_prior_to_plan_remains_in_global_comparison(self):
        self.plan["effective_hour"] = "2025-01-10T13:00:00Z"
        _, report = cap_plan.simulate(self.csv, self.plan)
        self.assertEqual(report["before_peak_msu"], "10")
        self.assertEqual(report["all_complete_input_windows_after_peak_msu"], "80")
        self.assertEqual(report["all_complete_input_windows_before_peak_msu"], "80")

    def test_spill_outside_or_warmup(self):
        self.plan["effective_hour"] = "2025-01-10T08:00:00Z"
        with self.assertRaisesRegex(ValueError, "three preceding"):
            cap_plan.simulate(self.csv, self.plan)
        self.plan["effective_hour"] = "2025-01-10T09:00:00Z"
        self.plan["importance"].pop()
        with self.assertRaisesRegex(ValueError, "every workload"):
            cap_plan.simulate(self.csv, self.plan)

    def test_group_priorities_across_lpars(self):
        with self.csv.open(newline="") as s:
            rows = list(csv.DictReader(s))
        for row in rows:
            if row["workload"] == "BATCH":
                row["lpar"] = "B"
        with self.csv.open("w", newline="") as s:
            writer = csv.DictWriter(s, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        self.plan["importance"][1]["lpar"] = "B"
        self.plan["defined_capacity"] = {"B": 200}
        self.plan["group_capacity"] = {"G": {"members": [self.lpar, "B"], "cap": 65}}
        _, report = cap_plan.simulate(self.csv, self.plan)
        self.assertEqual(report["after_peak_msu"], "65")
        self.assertTrue(all(float(h["group_r4_msu"]["G"]) <= 65 for h in report["hours"]))
        self.assertEqual(report["hours"][0]["workloads"][1]["queued_end_million_su"], "60")
        self.plan["group_capacity"]["G2"] = {"members": ["B"], "cap": 300}
        with self.assertRaisesRegex(ValueError, "disjoint"):
            cap_plan.simulate(self.csv, self.plan)

    def test_invalid_caps_and_missing_zero(self):
        self.plan["defined_capacity"][self.lpar] = 0
        with self.assertRaisesRegex(ValueError, "positive"):
            cap_plan.simulate(self.csv, self.plan)
        self.plan["defined_capacity"][self.lpar] = 100
        lines = self.csv.read_text().splitlines()
        self.csv.write_text("\n".join(lines[:-1]) + "\n")
        with self.assertRaisesRegex(ValueError, "incomplete"):
            cap_plan.simulate(self.csv, self.plan)


if __name__ == "__main__":
    unittest.main()
