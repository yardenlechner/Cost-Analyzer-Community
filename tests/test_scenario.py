import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenario import calculate


DEMO = Path(__file__).resolve().parents[1] / "examples" / "workloads.csv"


class ScenarioTests(unittest.TestCase):
    def run_demo(self, shift, path=DEMO):
        return calculate(path, "C1", "P1", "BATCH", shift)

    def temp_data(self, inputs):
        with tempfile.NamedTemporaryFile(mode="w", newline="", suffix=".csv", delete=False) as f:
            w = csv.writer(f)
            w.writerow(["cpc", "lpar", "hour", "workload", "msu"])
            w.writerows(inputs)
        path = Path(f.name)
        self.addCleanup(path.unlink)
        return path

    def test_demo_and_usage_conservation(self):
        result = self.run_demo(6)
        self.assertEqual(result["before_peak"]["msu"], "126")
        self.assertEqual(result["after_peak"]["msu"], "86")
        self.assertEqual(result["peak_reduction_msu"], "40")
        self.assertEqual(result["workload_hourly_msu_sum_after"], "160")
        self.assertEqual(result["workload_hourly_msu_sum_after"], result["workload_hourly_msu_sum_before"])
        self.assertEqual(len(result["after_peak"]["window_ends_exclusive"]), 2)

    def test_noop(self):
        result = self.run_demo(0)
        self.assertEqual(result["before_peak"], result["after_peak"])
        self.assertEqual(result["peak_reduction_msu"], "0")

    def test_out_of_bounds(self):
        for shift in [-3, 10]:
            with self.assertRaisesRegex(ValueError, "outside"):
                self.run_demo(shift)

    def test_missing_and_duplicate(self):
        with DEMO.open(newline="") as f:
            rows = list(csv.reader(f))[1:]
        for invalid in (rows[1:], rows + rows[:1]):
            with self.assertRaises(ValueError):
                self.run_demo(0, self.temp_data(invalid))

    def test_secondary_equal_peak(self):
        data = []
        for h in range(12):
            prefix = ["C1", "P1", f"2025-01-05T{h:02}:00:00Z"]
            data.append(prefix + ["BATCH", "10.1" if h == 0 else "0"])
            data.append(prefix + ["OTHER", "10.1" if h == 11 else "0"])
        result = self.run_demo(4, self.temp_data(data))
        self.assertEqual(result["peak_reduction_msu"], "0")
        self.assertEqual(result["after_peak"]["msu"], "2.525")


if __name__ == "__main__":
    unittest.main()
