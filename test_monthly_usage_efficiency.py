"""Raw, full-usage-grid and portable acceptance for monthly usage efficiency."""
from base64 import b64decode
import csv
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_monthly_usage_efficiency_demo import write_inputs
import framing
import smf70
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
REPORT = "monthly-usage-efficiency"


def named(report):
    return {(r["usage_month"],r["cpc"]):r for r in json.loads(report.read(f"{REPORT}.json"))["rows"]}


class MonthlyUsageEfficiencyTests(unittest.TestCase):
    def test_normal_cli_complete_bmc_months_calendar_and_default_archive(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary, config, mapping = write_inputs(root)
            base = [sys.executable,str(ROOT/"cost_analyzer.py"),str(binary),"--map",str(mapping),"--model",str(config)]
            for name, opts in (("bmc", ["--monthly-usage-efficiency"]), ("normal", [])):
                subprocess.run(base+["--out",str(root/f"{name}.zip"),*opts],check=True,capture_output=True)
            with ZipFile(root/"bmc.zip") as report, ZipFile(root/"normal.zip") as legacy:
                rows = named(report)
                sheet = list(csv.DictReader(StringIO(report.read(f"{REPORT}.csv").decode("utf-8-sig"))))
                self.assertFalse(any(name.startswith(REPORT) for name in legacy.namelist()))
                for name in ("hourly-msu.json","capacity.json"):
                    self.assertEqual(legacy.read(name),report.read(name))
                hourly = json.loads(report.read("hourly-msu.json"))["series"][0]["hours"]
                self.assertGreater(float(hourly[743]["dispatch_msu_per_hour"]), 30)
                self.assertIn(b'href="monthly-usage-efficiency.html"',report.read("summary.html"))
            january, february = (rows[month,"CPC-A"] for month in ("2024-01","2024-02"))
            self.assertEqual((january["expected_hours"],january["paired_hours"],january["billing_month"]),(744,744,"2024-04"))
            self.assertEqual((february["expected_hours"],february["paired_hours"],february["billing_month"]),(696,696,None))
            self.assertEqual((january["monthly_average_dispatch_msu_per_hour"],january["monthly_peak_raw_r4ha_msu_per_hour"],
                              january["monthly_ratio"]),("40","100","0.4"))
            self.assertEqual(january["monthly_peak_hours_local"],["2024-02-01T23:00:00"])
            self.assertEqual(january["hours"][-1]["dispatch_consumed_msu"],"40")
            self.assertEqual((february["monthly_average_dispatch_msu_per_hour"],february["monthly_peak_raw_r4ha_msu_per_hour"],
                              february["monthly_ratio"],february["monthly_ratio_above_one"]),("60","40","1.5",True))
            self.assertEqual(february["monthly_peak_hours_local"],["2024-02-02T00:00:00"])
            zero = rows["2024-02","CPC-B"]
            self.assertEqual((zero["monthly_average_dispatch_msu_per_hour"],zero["monthly_peak_raw_r4ha_msu_per_hour"],
                              zero["monthly_ratio"],zero["status"]),("10","0",None,"zero_raw_peak"))
            self.assertEqual([item["monthly_ratio"] for item in sheet],["0.4","","1.5",""])
            model = json.loads(config.read_text())
            model.pop("usage_period")
            config.write_text(json.dumps(model))
            subprocess.run(base+["--out",str(root/"calendar.zip"),"--monthly-usage-efficiency"],check=True,capture_output=True)
            with ZipFile(root/"calendar.zip") as report:
                feb = named(report)["2024-02","CPC-A"]
            self.assertEqual((feb["expected_hours"],feb["monthly_peak_raw_r4ha_msu_per_hour"],
                              feb["monthly_peak_hours_local"]), (696,"100",["2024-02-01T23:00:00"]))

    def test_missing_roster_writer_withholds_full_month_and_excludes_unpaired_peak(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary, config, mapping = write_inputs(root,gap=True)
            out = root/"report.zip"
            build([binary],out,config,mapping,monthly_usage_efficiency=True)
            with ZipFile(out) as report:
                rows = named(report)
        feb = rows["2024-02","CPC-A"]
        self.assertEqual((feb["modeled_hours"],feb["outside_model_hours"],feb["paired_hours"]),(696,0,695))
        self.assertEqual((feb["monthly_ratio"],feb["paired_sample_basis"],feb["paired_sample_peak_raw_r4ha_msu_per_hour"]),
                         (None,"paired_hours_only","37"))
        self.assertEqual(feb["paired_sample_ratio"],"60/37")
        self.assertEqual(feb["hours"][0]["contributors"][1]["documented_intervals"],0)
        self.assertIsNone(feb["hours"][0]["contributors"][1]["raw_r4ha_msu_per_hour"])

    def test_raw_peak_remains_known_but_cannot_leak_into_paired_sample(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary, config, mapping = write_inputs(root,dispatch_unknown=True)
            out = root/"report.zip"
            build([binary],out,config,mapping,monthly_usage_efficiency=True)
            with ZipFile(out) as report:
                feb = named(report)["2024-02","CPC-A"]
        self.assertEqual((feb["dispatch_hours"],feb["raw_r4ha_hours"],feb["paired_hours"]),(695,696,695))
        self.assertEqual((feb["monthly_average_dispatch_msu_per_hour"],feb["monthly_peak_raw_r4ha_msu_per_hour"],
                          feb["monthly_ratio"]),(None,"40",None))
        self.assertEqual((feb["paired_sample_peak_raw_r4ha_msu_per_hour"],feb["paired_sample_ratio"]),("37","60/37"))

    def test_conflicting_clocks_reject_month_sample_and_do_not_spill_over(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary, config, mapping = write_inputs(root,short=True,clock_change=True)
            out = root/"report.zip"
            build([binary],out,config,mapping,monthly_usage_efficiency=True)
            with ZipFile(out) as report:
                rows = named(report)
        self.assertIn("site_utc_offset_changed_or_conflicts",rows["2024-02","CPC-A"]["scope_issues"])
        self.assertIsNone(rows["2024-02","CPC-A"]["paired_sample_ratio"])
        self.assertEqual(rows["2024-01","CPC-A"]["paired_sample_ratio"],"0.4")
        self.assertFalse(rows["2024-02","CPC-B"]["scope_issues"])

    def test_browser_from_capacity_report_and_same_csv_bytes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            binary, config, mapping = write_inputs(root)
            out = root/"report.zip"
            build([binary],out,config,mapping,monthly_usage_efficiency=True)
            with ZipFile(out) as report:
                index = report.read("summary.html").decode()
                view = report.read(f"{REPORT}.html").decode()
                expected = report.read(f"{REPORT}.csv")
        entry = f"""<script>document.querySelector('a[href="{REPORT}.html"]').click()</script>"""
        probe = """<script>
const trs=Array.from(document.querySelectorAll('#efficiency-months tbody tr'));
trs[2].querySelector('summary').click();
fetch('/result',{method:'POST',body:JSON.stringify({
  text:trs.map(r=>Array.from(r.cells,c=>c.textContent)),
  csv:document.querySelector('#efficiency-csv').href.split(',')[1],
  expanded:trs[2].querySelector('details').open
})});
</script>"""
        result = run_browser_page(index+entry,os.environ["COST_ANALYZER_TEST_BROWSER"],{f"/{REPORT}.html":view+probe})
        self.assertTrue(result["expanded"])
        self.assertEqual(result["text"][0][6:9],["40","100","0.4"])
        self.assertIn("above 1, diagnostic",result["text"][2][8])
        self.assertEqual(b64decode(result["csv"]),expected)
