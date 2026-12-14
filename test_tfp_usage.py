"""Acceptance for scoped Tailored Fit modeling and its plain report export."""
import base64
import csv
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_tfp_usage_demo import write_inputs
from test_product_export_browser import run_browser_page
from tfp_usage import Configuration, build, csv_bytes

ROOT = Path(__file__).resolve().parent


def archive(directory, edit=lambda model: None, name="report"):
    capture, config, mapping = write_inputs(directory)
    model = json.loads(config.read_text())
    edit(model)
    config.write_text(json.dumps(model), encoding="utf-8")
    target = directory / f"{name}.zip"
    subprocess.run([sys.executable, str(ROOT / "cost_analyzer.py"), str(capture),
                    "--model", str(config), "--map", str(mapping), "--out", str(target)],
                   check=True, capture_output=True)
    return ZipFile(target)


def records(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


class TfpUsageTests(unittest.TestCase):
    def test_binary_cli_dispatch_duration_simultaneous_peak_and_missing(self):
        with TemporaryDirectory() as temp, archive(Path(temp)) as report:
            data = json.loads(report.read("tfp-monthly.json"))
            first, second = data["months"]
            self.assertEqual((first["usage"], first["period_start"], first["period_end_exclusive"]),
                             ("2025-01", "2025-01-02T00:00:00", "2025-02-02T00:00:00"))
            self.assertEqual([r["known_value"] for r in first["rows"]], ["48", "38", "8"])
            self.assertEqual(first["rows"][1]["peak_hours"], ["2025-02-01T23:00:00"])
            self.assertEqual([r["unit"] for r in first["rows"]], ["MSU", "MSU/h", "MSU"])
            self.assertEqual([r["known_value"] for r in second["rows"]], ["48", "0", "8"])
            self.assertEqual([r["unresolved_lpar_hours"] for r in second["rows"]], [1, 1, 0])
            self.assertEqual([r["outside_model_lpar_hours"] for r in second["rows"]], [670,1340,670])
            self.assertTrue(all(r["complete_value"] is None and r["usage_minus_entitlement"] is None
                                for month in data["months"] for r in month["rows"]))
            self.assertEqual(first["hours"][0]["hour_utc"], "2025-02-01T20:00:00+00:00")
            self.assertEqual(first["hours"][0]["consumed_msu_estimate"], "16")
            self.assertEqual(first["hours"][0]["raw_r4ha_msu_per_hour"], "80")
            csv = records(report.read("tfp-hourly.csv"))
            self.assertEqual((csv[12]["consumed_msu_estimate"], csv[12]["raw_r4ha_msu_per_hour"]), ("", "50"))
            self.assertIn("Nonshared", csv[12]["issues"])
            self.assertEqual(csv[-1]["raw_r4ha_msu_per_hour"], "")
            self.assertIn("Missing scheduled", csv[-1]["issues"])
            ordinary = json.loads(report.read("hourly-msu.json"))
            first_hour = next(s for s in ordinary["series"] if s["lpar"] == "PROD1")["hours"][0]
            self.assertNotEqual(first_hour["dispatch_msu_per_hour"], "16")
            self.assertNotIn("dispatch_consumed_msu_fraction", first_hour)
            self.assertNotIn("raw_lac_fraction", first_hour)
            link = b'href="tfp-monthly.html"'
            self.assertIn(link, report.read("summary.html"))
            page = report.read("tfp-monthly.html")
            b64 = re.search(rb"data:text/csv;charset=utf-8;base64,([A-Za-z0-9+/=]+)", page)[1]
            self.assertEqual(base64.b64decode(b64), report.read("tfp-monthly.csv"))

    def test_optional_reassignment_unassigned_and_calendar(self):
        def expire(model):
            model["tfp_usage"]["assignments"][-1]["end_usage_month_exclusive"] = "2025-02"
        with TemporaryDirectory() as temp:
            path = Path(temp)
            with archive(path, expire) as report:
                rows = records(report.read("tfp-monthly.csv"))
                self.assertEqual((rows[1]["member_count"], rows[1]["known_value"]), ("2", "38"))
                self.assertEqual((rows[4]["member_count"], rows[4]["known_value"]), ("1", "90"))
                self.assertEqual((rows[5]["member_count"], rows[5]["known_value"]), ("2", "12"))
            with archive(path, lambda m: m["tfp_usage"].update(assignments=[])) as report:
                rows = records(report.read("tfp-monthly.csv"))
                self.assertEqual((rows[0]["member_count"], rows[0]["known_value"]), ("0", ""))
                self.assertEqual((rows[2]["member_count"], rows[2]["known_value"]), ("4", "72"))
            with archive(path, lambda m: m.update(usage_period="calendar")) as report:
                rows = records(report.read("tfp-monthly.csv"))
                self.assertEqual({r["usage_month"] for r in rows}, {"2025-02"})
                self.assertEqual([r["known_value"] for r in rows], ["96", "38", "16"])
            with archive(path, lambda m: m.pop("tfp_usage")) as report:
                self.assertFalse(any(name.startswith("tfp-") for name in report.namelist()))
                self.assertNotIn(b'href="tfp-monthly.html"', report.read("summary.html"))

    def test_exact_full_window_and_withheld_entitlement(self):
        with TemporaryDirectory() as temp:
            _, config, _ = write_inputs(Path(temp))
            model = json.loads(config.read_text())
        model.update(start="2025-02-02T00:00:00", end="2025-03-02T00:00:00")
        model["tfp_usage"]["solutions"][0]["entitlement"]["monthly"]["2025-02"] = "90"
        model["tfp_usage"]["solutions"][1]["entitlement"]["monthly"]["2025-02"] = "0.5"
        model["tfp_usage"]["assignments"].append({"cpc": "CPC-B","lpar": "SPARE","solution": "DT",
            "start_usage_month": "2025-02","end_usage_month_exclusive": "2025-03"})
        series = []
        for index, (cpc, lpar) in enumerate(Configuration(model).roster):
            hours = []
            for i in range(672):
                local = datetime.fromisoformat(model["start"]) + timedelta(hours=i)
                rate = (1, 3) if i == 0 else (1, 1) if i == 1 and index == 1 else (0, 1)
                hours.append({"hour_local": local.isoformat(), "hour_utc": (local-timedelta(hours=2)).isoformat()+"+00:00",
                              "dispatch_consumed_msu_fraction": (1, 8), "raw_lac_fraction": rate, "issues": []})
            series.append({"cpc": cpc, "lpar": lpar, "hours": hours})
        scope = Configuration(model)
        report = build(scope, {"series": series})
        prod, dev, unassigned = report["months"][0]["rows"]
        self.assertEqual((prod["complete_value"], prod["usage_minus_entitlement"]), ("84", "-6"))
        self.assertEqual((dev["complete_value"], dev["usage_minus_entitlement"]), ("1", "0.5"))
        self.assertEqual(dev["peak_hours"], ["2025-02-02T00:00:00", "2025-02-02T01:00:00"])
        self.assertIsNone(unassigned["complete_value"])
        self.assertEqual(records(csv_bytes(report))[0]["usage_minus_entitlement"], "-6")
        series[-1]["hours"].pop()
        report = build(scope, {"series": series})
        self.assertIsNone(report["months"][0]["rows"][1]["usage_minus_entitlement"])
        series[-1]["hours"][0]["hour_utc"] = "2025-02-01T21:00:00+00:00"
        report = build(scope, {"series": series})
        self.assertTrue(report["mixed_writer_clocks"])
        self.assertTrue(all(r["known_value"] is None for r in report["months"][0]["rows"]))

    def test_configuration_rejects_overlap_and_wrong_metric(self):
        with TemporaryDirectory() as temp:
            _, config, _ = write_inputs(Path(temp))
            model = json.loads(config.read_text())
        assignments = model["tfp_usage"]["assignments"]
        assignments.append(dict(assignments[0]))
        with self.assertRaisesRegex(ValueError, "overlap for CPC-A/PROD1"):
            Configuration(model)
        assignments.pop()
        model["tfp_usage"]["solutions"][1]["entitlement"]["unit"] = "MSU"
        with self.assertRaisesRegex(ValueError, "monthly values in MSU/h"):
            Configuration(model)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_browser_navigates_from_capacity_and_switches_usage_month(self):
        with TemporaryDirectory() as temp, archive(Path(temp)) as report:
            summary = report.read("summary.html").decode()
            page = report.read("tfp-monthly.html").decode()
        follow = '''<script>document.querySelector('a[href="tfp-monthly.html"]').click()</script>'''
        probe = """<script>
const known=()=>[...document.querySelectorAll('#tfp-monthly tbody tr')].map(r=>r.cells[5].textContent);
const initial=known(), select=document.querySelector('#tfp-month');
select.value='2025-02';select.dispatchEvent(new Event('change'));
const switched=known(), period=document.querySelector('#tfp-period').textContent;
const spare=[...document.querySelectorAll('#tfp-lpars tbody tr')].some(r=>r.cells[1].textContent==='SPARE'&&r.cells[2].textContent==='Unassigned');
const csv=document.querySelector('[download]').getAttribute('download');
fetch('/result',{method:'POST',body:JSON.stringify({initial,switched,period,spare,csv})});
</script>"""
        got = run_browser_page(summary+follow, os.environ["COST_ANALYZER_TEST_BROWSER"], {"/tfp-monthly.html": page+probe})
        self.assertEqual(got.get("initial"), ["48","38","8"], got)
        self.assertEqual(got["switched"], ["48","0","8"])
        self.assertIn("2025-02-02 00:00:00 inclusive", got["period"])
        self.assertTrue(got["spare"])
        self.assertEqual(got["csv"], "tfp-monthly.csv")
