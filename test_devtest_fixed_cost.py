"""Verify date-effective DevTest fees through the standard binary report build."""
import base64
from copy import deepcopy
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
from examples.make_tfp_plan_demo import plan_inputs
from test_product_export_browser import run_browser_page
from test_tfp_usage import records

ROOT = Path(__file__).resolve().parent
TFP_FILES = ("tfp-monthly.json", "tfp-monthly.csv", "tfp-monthly.html", "tfp-hourly.csv")


class DevTestFixedCostTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.input, self.config, self.mapping = write_inputs(self.dir, devtest_fixed_cost=True)
        self.model = json.loads(self.config.read_text())
        self.destination = self.dir / "report.zip"

    def run_cli(self, model, *, prices=True, success=True):
        body = model if isinstance(model, str) else json.dumps(model)
        self.config.write_text(body, encoding="utf-8")
        command = [sys.executable, str(ROOT / "cost_analyzer.py"), str(self.input),
                   "--model", str(self.config), "--map", str(self.mapping), "--out", str(self.destination)]
        result = subprocess.run(command + (["--show-prices"] if prices else []), capture_output=True)
        if not success:
            self.assertEqual(result.returncode, 2, result.stderr)
            return result.stderr.decode()
        self.assertEqual(result.returncode, 0, result.stderr)
        with ZipFile(self.destination) as archive:
            return {key: archive.read(key) for key in archive.namelist()}

    @staticmethod
    def fixed_cost(model):
        return model["tfp_usage"]["solutions"][1]["fixed_cost"]

    @staticmethod
    def devtest(report):
        return [next(r for r in m["rows"] if r["kind"] == "DevTest")
                for m in json.loads(report["tfp-monthly.json"])["months"]]

    def test_normal_cli_applies_usage_terms_without_changing_meter_or_production(self):
        self.model["tfp_production_plan"] = plan_inputs()
        priced = self.run_cli(self.model)
        bare = deepcopy(self.model)
        del bare["tfp_usage"]["solutions"][1]["fixed_cost"]
        legacy = self.run_cli(bare)
        masked = self.run_cli(self.model, prices=False)
        masked_legacy = self.run_cli(bare, prices=False)
        self.assertEqual({key: masked[key] for key in TFP_FILES},
                         {key: masked_legacy[key] for key in TFP_FILES})
        for key in ("tfp-hourly.csv", "hourly-msu.json", "capacity.json", "tfp-production-plan.json",
                    "tfp-production-plan.csv"):
            self.assertEqual(priced[key], legacy[key], key)
        self.assertTrue(all(b"1250.75" not in data and b"1375.20" not in data for data in masked.values()))
        data = json.loads(priced["tfp-monthly.json"])
        self.assertIn("Not calculated from usage", data["devtest_fixed_cost_source"])
        first, second = self.devtest(priced)
        self.assertEqual([(r["known_value"], r["unit"], r["complete_value"], r["usage_minus_entitlement"])
                          for r in (first, second)], [("38", "MSU/h", None, None), ("0", "MSU/h", None, None)])
        first_cost, second_cost = first["fixed_cost"], second["fixed_cost"]
        self.assertEqual(first_cost, dict(status="applied", start_usage_month="2025-01",
                                         end_usage_month_exclusive="2025-02", currency="USD", amount="1250.75"))
        self.assertEqual(second_cost, dict(status="applied", start_usage_month="2025-02",
                                          end_usage_month_exclusive="2025-03", currency="USD", amount="1375.20"))
        other = [r for month in data["months"] for r in month["rows"] if r["kind"] != "DevTest"]
        self.assertTrue(other and all("fixed_cost" not in row for row in other))
        self.assertEqual(data["months"][0]["period_end_exclusive"], "2025-02-02T00:00:00")
        self.assertEqual(data["months"][1]["period_start"], "2025-02-02T00:00:00")
        rows = records(priced["tfp-monthly.csv"])
        self.assertEqual([r["devtest_fixed_cost_amount"] for r in rows], ["", "1250.75", "", "", "1375.20", ""])
        self.assertEqual(rows[1]["devtest_fixed_cost_currency"], "USD")
        self.assertEqual(rows[4]["devtest_fixed_cost_end_usage_month_exclusive"], "2025-03")
        self.assertNotIn(b"875.10", priced["tfp-monthly.json"])
        self.assertNotIn(b"EUR", priced["tfp-monthly.csv"])
        b64 = re.search(rb"data:text/csv;charset=utf-8;base64,([A-Za-z0-9+/=]+)", priced["tfp-monthly.html"])[1]
        self.assertEqual(base64.b64decode(b64), priced["tfp-monthly.csv"])

    def test_gap_explicit_zero_calendar_and_no_assigned_members(self):
        terms = self.fixed_cost(self.model)["periods"]
        terms[0]["amount"] = "0.00"
        priced = self.run_cli(self.model)
        self.assertEqual(self.devtest(priced)[1]["fixed_cost"]["amount"], "0.00")
        self.assertEqual(records(priced["tfp-monthly.csv"])[4]["devtest_fixed_cost_amount"], "0.00")
        terms.pop(0)
        priced = self.run_cli(self.model)
        self.assertEqual(self.devtest(priced)[1]["fixed_cost"], dict(
            status="not supplied", currency=None, amount=None, start_usage_month=None, end_usage_month_exclusive=None))
        rows = records(priced["tfp-monthly.csv"])
        self.assertEqual((rows[4]["devtest_fixed_cost_status"], rows[4]["devtest_fixed_cost_amount"]),
                         ("not supplied", ""))
        self.model["usage_period"] = self.fixed_cost(self.model)["usage_period"] = "calendar"
        self.model["tfp_usage"]["assignments"] = []
        amount = "12345678909876543210123456789.0190"
        terms.append(dict(start_usage_month="2025-02",end_usage_month_exclusive="2025-03",currency="CAD",amount=amount))
        priced = self.run_cli(self.model)
        dev = self.devtest(priced)[0]
        self.assertEqual((dev["member_count"], dev["known_value"], dev["fixed_cost"]["amount"]), (0, None, amount))
        month, = json.loads(priced["tfp-monthly.json"])["months"]
        self.assertEqual((month["usage"], month["period_start"]), ("2025-02", "2025-02-01T00:00:00"))
        self.assertEqual(records(priced["tfp-monthly.csv"])[1]["devtest_fixed_cost_currency"], "CAD")

    def test_rejects_ambiguous_invalid_and_competing_terms_even_when_masked(self):
        def add_term(model, **changes):
            periods = self.fixed_cost(model)["periods"]
            periods.append(dict(periods[0], **changes))

        def wrong_solution(model):
            model["tfp_usage"]["solutions"][0]["fixed_cost"] = self.fixed_cost(model)

        def another_devtest(model):
            model["tfp_usage"]["solutions"].append(dict(model["tfp_usage"]["solutions"][1], id="OTHER"))

        def changed_term(key, value):
            return lambda model: self.fixed_cost(model)["periods"][0].update({key: value})

        baseline = self.run_cli(self.model)
        original = self.destination.read_bytes()
        variants = [
            (lambda m: add_term(m), "periods overlap"),
            (lambda m: add_term(m, start_usage_month="2025-01", end_usage_month_exclusive="2025-04"), "periods overlap"),
            (changed_term("end_usage_month_exclusive", "2025-02"), "increasing usage-month bounds"),
            (changed_term("start_usage_month", "2025-2"), "YYYY-MM usage month"),
            (changed_term("currency", "usd"), "uppercase three-letter currency"),
            (changed_term("currency", "=1"), "uppercase three-letter currency"),
            *((changed_term("amount", value), "nonnegative decimal string")
              for value in (-1, 0, "1e-1000030", "-0", "X"*145, "0"*129, "1.0\n")),
            (lambda m: self.fixed_cost(m).update(usage_period="calendar"), "model's usage_period"),
            (lambda m: self.fixed_cost(m).update(periods=[]), "at least one effective period"),
            (wrong_solution, "only allowed for DevTest"),
            (another_devtest, "permits one DevTest"),
        ]
        for edit, message in variants:
            with self.subTest(message=message, edit=edit):
                model = deepcopy(self.model)
                edit(model)
                self.assertIn(message, self.run_cli(model, prices=False, success=False))
                self.assertEqual(self.destination.read_bytes(), original)
        raw = json.dumps(self.model).replace('"amount": "1375.20"', '"amount": "1", "amount": "1375.20"')
        self.assertIn("duplicate JSON key: 'amount'", self.run_cli(raw, prices=False, success=False))
        self.assertEqual(self.destination.read_bytes(), original)
        self.assertEqual(self.run_cli(self.model), baseline)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_normal_browser_month_selection_and_masking(self):
        browser = os.environ["COST_ANALYZER_TEST_BROWSER"]
        follow = '<script>document.querySelector(\'a[href="tfp-monthly.html"]\').click()</script>'
        for prices in (True, False):
            with self.subTest(prices=prices):
                report = self.run_cli(self.model, prices=prices)
                probe = """<script>
const state=()=>document.querySelector('#tfp-cost-month')?.textContent??null;
const initial=state(), select=document.querySelector('#tfp-month');
select.value='2025-02'; select.dispatchEvent(new Event('change'));
const selected=state(), known=document.querySelector('#tfp-monthly tbody tr:nth-child(2) td:nth-child(6)').textContent;
fetch('/result',{method:'POST',body:JSON.stringify({initial,selected,known})});
</script>"""
                got = run_browser_page(report["summary.html"].decode()+follow, browser,
                                       {"/tfp-monthly.html": report["tfp-monthly.html"].decode()+probe})
                self.assertEqual(got["known"], "0")
                if prices:
                    self.assertIn("1250.75 USD", got["initial"])
                    self.assertIn("1375.20 USD", got["selected"])
                    self.assertIn("2025-03 exclusive", got["selected"])
                else:
                    self.assertIsNone(got["initial"])
                    self.assertIsNone(got["selected"])
