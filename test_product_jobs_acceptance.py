"""Exercise product and CPC peak windows on the same two-LPAR synthetic RDW capture."""
import json
import re
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from examples.make_product_jobs import A, B, CPC, PRODUCT, build_capture, clock


class ProductJobsAcceptance(unittest.TestCase):
    def generate(self, **options):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        report = ZipFile(build_capture(Path(directory.name), **options))
        self.addCleanup(report.close)
        self.assertIsNone(report.testzip())
        manifest = json.loads(report.read("product-job-windows.json"))
        return report, {item["product"]: item for item in manifest}

    def detail(self, report, manifest, name):
        entry = manifest[name]
        detail = json.loads(report.read(entry["json"]))
        for field in ("cpc", "product", "status", "peak_hour", "raw_peak_msu",
                      "tied_peak_hours", "active_lpars"):
            self.assertEqual(entry[field], detail[field])
        return detail

    def test_product_tie_uses_first_hours_lpar_roster_and_entire_window(self):
        report, manifest = self.generate()
        peak = self.detail(report, manifest, PRODUCT)
        self.assertEqual(peak["status"], "available")
        self.assertEqual(peak["peak_hour"], clock(11).isoformat())
        self.assertEqual(peak["tied_peak_hours"], [clock(11).isoformat(), clock(14).isoformat()])
        self.assertEqual(Decimal(peak["raw_peak_msu"]), Decimal("68.75"))
        self.assertEqual(peak["active_lpars"], [A])
        accounting = peak["accounting"]
        self.assertEqual(accounting["window_start"], clock(8).isoformat())
        self.assertEqual(accounting["window_end_exclusive"], clock(12).isoformat())
        runs = {job["job"]: job for job in accounting["jobs"]}
        self.assertEqual(set(runs), {"BATCH001", "ONLINE01"})
        self.assertEqual(runs["ONLINE01"]["jes_id"], "STC00002")
        # Four quarters per hour at 0.1 million SU / CPU second, averaged over four hours.
        for name, hourly in (("BATCH001", [0, 0, 80, 80]), ("ONLINE01", [40, 40, 40, 40])):
            self.assertEqual([Decimal(row["observed_gp_msu"]) for row in runs[name]["by_hour"]], hourly)
            self.assertEqual(Decimal(runs[name]["observed_peak_contribution_msu"]), 40)
        self.assertEqual(Decimal(accounting["identified_run_sum_msu"]), 80)
        self.assertIsNone(accounting["quality"]["complete_job_capture"])
        cpc = json.loads(report.read("jobs-peak-1.json"))
        self.assertEqual(cpc["peak_hour"], clock(15).isoformat())
        self.assertEqual(Decimal(cpc["cpc_peak_context"]["raw_lac_peak_msu"]), Decimal("270.5"))
        self.assertIn("OTHERJOB", [row["job"] for row in cpc["jobs"]])
        page = report.read(manifest[PRODUCT]["html"]).decode()
        selected = page.split('<tbody id="selected-job-rows">', 1)[1].split("</tbody>", 1)[0]
        batch = next(row for row in selected.split("</tr>") if "BATCH001" in row)
        self.assertEqual(re.findall(r"<td>([^<]*)</td>", batch)[-4:], ["0", "0", "20", "20"])
        self.assertIn("ONLINE01", page)
        self.assertNotIn("OTHERJOB", page)
        self.assertIn("DEMO &lt;REGISTERED&gt;", page)
        self.assertIn(manifest[PRODUCT]["html"], report.read("peak-jobs.html").decode())

    def test_top_50_uses_converted_contribution_and_keeps_unknown_in_accounting(self):
        report, manifest = self.generate(ranking=True)
        all_lpars = self.detail(report, manifest, "DEMO-DECLARED")
        accounting = all_lpars["accounting"]
        self.assertEqual(accounting["lpars"], [A, B])
        self.assertEqual(len(accounting["jobs"]), 53)
        runs = {row["job"]: row for row in accounting["jobs"]}
        self.assertIsNone(runs["MISSINGS"]["peak_contribution_rank"])
        self.assertIsNone(accounting["identified_run_sum_msu"])
        self.assertEqual(runs["A0000011"]["peak_contribution_rank"], runs["B0000010"]["peak_contribution_rank"])
        # Use the raw CPU counters and known conversion rates, independent of report rank.
        values = {}
        for index in range(1, 27):
            values[f"A{index:07d}"] = Decimal(index) / 40
            values[f"B{index:07d}"] = Decimal(100 + index) / 400
        wanted = sorted(values, key=lambda job: (-values[job], job))
        for name, value in values.items():
            self.assertEqual(Decimal(runs[name]["observed_peak_contribution_msu"]), value)
        self.assertEqual(max(runs.values(), key=lambda job: Decimal(job["cpt_seconds"]))["job"], "B0000026")
        page = report.read(manifest["DEMO-DECLARED"]["html"]).decode()
        selected = page.split('<tbody id="selected-job-rows">', 1)[1].split("</tbody>", 1)[0]
        names = re.findall(r"<td>([AB][0-9]{7})</td>", selected)
        first_run = selected.split("</tr>", 1)[0]
        self.assertEqual(re.findall(r"<td>([^<]*)</td>", first_run)[-4:], ["0.65", "—", "—", "—"])
        self.assertEqual(names, wanted[:50])
        self.assertEqual(names[0], "A0000026")
        self.assertNotIn("MISSINGS", selected)

    def test_missing_one_registration_hour_withholds_observed_maximum(self):
        report, manifest = self.generate(missing_registration=True)
        peak = self.detail(report, manifest, PRODUCT)
        self.assertEqual(peak["status"], "incomplete_period")
        for field in ("peak_hour", "raw_peak_msu", "active_lpars", "accounting"):
            self.assertIsNone(peak[field])
        self.assertEqual(peak["tied_peak_hours"], [])
        self.assertNotIn("ONLINE01", report.read(manifest[PRODUCT]["html"]).decode())
        self.assertEqual(json.loads(report.read("jobs-peak-1.json"))["peak_hour"], clock(15).isoformat())

    def test_zero_peak_distinguishes_active_member_and_no_active_members(self):
        report, manifest = self.generate(zero_b=True)
        active = self.detail(report, manifest, "B-ONLY")
        inactive = self.detail(report, manifest, "NEVER")
        self.assertEqual(Decimal(active["raw_peak_msu"]), 0)
        self.assertEqual(Decimal(inactive["raw_peak_msu"]), 0)
        self.assertEqual(active["status"], "available")
        self.assertEqual(active["active_lpars"], [B])
        self.assertEqual(active["peak_hour"], clock(8).isoformat())
        self.assertEqual({r["lpar"] for r in active["accounting"]["jobs"]}, {B})
        self.assertEqual(inactive["status"], "no_active_lpars")
        self.assertEqual(inactive["active_lpars"], [])
        self.assertIsNone(inactive["accounting"])
