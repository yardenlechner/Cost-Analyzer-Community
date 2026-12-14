"""Exact grouped contract-period alignment through the ordinary report build."""
from base64 import b64decode
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from test_contract_product_costs import BUDGET, EX, PRODUCTS, command, table
from test_product_export_browser import run_browser_page

REFERENCE = EX/"demo-contract-budget-events.json"
REQUEST = EX/"demo-contract-comparison.json"
COMPARISON = EX/"demo-contract-comparison-budget.csv"
NAME = "contract-period-comparison"


class ContractPeriodComparison(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.archive = self.root/"report.zip"

    def call(self, *, ref=REFERENCE, budget=BUDGET, request=REQUEST, comparison=COMPARISON, prices=True, error=None, detail=None):
        before = self.archive.read_bytes() if self.archive.exists() else None
        args = command(self.archive, config=ref, budget=budget, detail=detail, prices=prices)
        if request is not None:
            args.extend(("--contract-period-comparison", str(request)))
        if comparison is not None:
            args.extend(("--contract-comparison-budget", str(comparison)))
        proc = subprocess.run(args,capture_output=True,text=True)
        if error is not None:
            self.assertEqual(proc.returncode,2,proc.stderr)
            self.assertIn(error,proc.stderr)
            self.assertEqual(before,self.archive.read_bytes() if self.archive.exists() else None)
            return None
        self.assertEqual(proc.returncode,0,proc.stderr)
        with ZipFile(self.archive) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def request(self, callback):
        request = json.loads(REQUEST.read_bytes())
        callback(request)
        path = self.root/"request.json"
        path.write_text(json.dumps(request))
        return path

    def report(self, **opts):
        return json.loads(self.call(**opts)[NAME+".json"])

    def test_operator_terms_group_ordinal_with_exact_amounts_and_sources(self):
        base = self.call(request=None,comparison=None)
        result = self.call()
        self.assertEqual(set(result)-set(base),{NAME+suffix for suffix in (".html",".json",".csv")})
        unchanged = set(base)-{"contract.html","input-digests.json"}
        self.assertTrue(all(result[name]==base[name] for name in unchanged))
        self.assertNotIn(NAME.encode(),base["contract.html"])
        self.assertIn(f'href="{NAME}.html"'.encode(),result["contract.html"])
        report = json.loads(result[NAME+".json"])
        self.assertEqual(report["contract_scope"],"DEMO site · production contract")
        self.assertEqual(report["delta_currency"],"DEMO")
        self.assertEqual(report["comparison"]["end_billing_month"],"2027-06")
        rows = report["months"]
        self.assertEqual([row["ordinal_month"] for row in rows],list(range(1,13)))
        first = rows[0]
        self.assertEqual([first["reference"][key] for key in ("billing_month","budget","charge","variance")],
                         ["2025-01","75","75","0"])
        self.assertEqual([first["comparison"][key] for key in ("billing_month","budget","charge","variance")],
                         ["2026-07","80","90","10"])
        self.assertEqual(first["delta"]["variance"],"10")
        self.assertEqual((rows[1]["comparison"]["charge"],rows[1]["comparison"]["charge_source"]),("0","actual"))
        self.assertIsNone(rows[2]["comparison"]["charge"])
        self.assertIsNone(rows[2]["delta"]["variance"])
        self.assertEqual(rows[2]["delta"]["budget"],"5")
        april = rows[3]
        self.assertEqual((april["reference"]["budget"],april["comparison"]["budget"],april["comparison"]["variance"]),
                         ("82.50","85","-6"))
        self.assertEqual(april["comparison"]["budget_event_effective_billing_month"],"2026-10")
        self.assertEqual(april["comparison"]["charge_source"],"projected")
        self.assertEqual(april["delta"]["variance"],"-3.50")
        self.assertIsNone(april["delta"]["cumulative_variance"])
        self.assertEqual(rows[4]["comparison"]["charge"],"-5")
        self.assertEqual(rows[4]["comparison"]["variance"],"-90")
        self.assertIsNone(rows[-1]["comparison"]["cumulative_charge"])
        self.assertEqual(rows[-1]["comparison"]["cumulative_missing_billing_months"],["2026-09"])
        self.assertEqual(rows[6]["comparison"]["billing_month"],"2027-01")
        keys = dict(contract_sha256=REFERENCE,budget_sha256=BUDGET,
                    contract_period_comparison_sha256=REQUEST,contract_comparison_budget_sha256=COMPARISON)
        self.assertEqual(report["source_digests"],{key:sha256(path.read_bytes()).hexdigest() for key,path in keys.items()})
        flat = table(result[NAME+".csv"])
        self.assertEqual(len(flat),12)
        self.assertEqual((flat[0]["reference_billing_month"],flat[0]["comparison_billing_month"],flat[0]["delta_variance"]),
                         ("2025-01","2026-07","10"))
        self.assertEqual((flat[1]["comparison_charge"],flat[2]["comparison_charge"]),("0",""))
        self.assertEqual(flat[-1]["comparison_cumulative_missing_billing_months"], "2026-09")
        replay = self.call()
        for name in (NAME+".csv",NAME+".json",NAME+".html"):
            self.assertEqual(result[name],replay[name])

    def test_product_cost_to_date_and_comparison_coexist_without_narrowing(self):
        product_only = self.call(request=None,comparison=None,detail=PRODUCTS)
        compared = self.call()
        both = self.call(detail=PRODUCTS)
        for name in ("contract-product-costs", "contract-product-cost-to-date", "contract-variance"):
            self.assertEqual(both[name+".csv"],product_only[name+".csv"])
        for suffix in (".csv",".json",".html"):
            self.assertEqual(both[NAME+suffix],compared[NAME+suffix])
        for link in (b'href="#software-product-costs"',b'href="#software-product-cost-to-date"',
                     b'href="contract-period-comparison.html"'):
            self.assertIn(link,both["contract.html"])

    def test_cross_currency_never_compares_or_draws_in_one_unit(self):
        path = self.request(lambda request: request["comparison_contract"].update(currency="EUR"))
        result = self.call(request=path)
        report = json.loads(result[NAME+".json"])
        self.assertIsNone(report["delta_currency"])
        self.assertEqual((report["reference"]["currency"],report["comparison"]["currency"]),("DEMO","EUR"))
        for row in report["months"]:
            self.assertEqual(row["delta_status"],"currency_mismatch")
            self.assertTrue(all(val is None for val in row["delta"].values()))
        first = table(result[NAME+".csv"])[0]
        self.assertEqual((first["reference_charge"],first["reference_currency"],first["comparison_charge"],
                          first["comparison_currency"],first["delta_variance"]),("75","DEMO","90","EUR",""))
        self.assertIn(b'comparison-currency-mismatch',result[NAME+".html"])
        self.assertNotIn(b'id="comparison-chart-charge"',result[NAME+".html"])

    def test_opposite_decimal_extremes_and_small_signed_credits(self):
        reference = self.root/"first.csv"
        comparison = self.root/"second.csv"
        positive = "1"+"0"*450
        fractional = "0"*420+"1"
        tiny = "0."+fractional
        source = BUDGET.read_text()
        reference.write_text(source.replace("2025-01,75,75,,90",f"2025-01,0,{positive},,90"))
        comparison.write_text(COMPARISON.read_text().replace("2026-07,80,90,,",f"2026-07,0,-{tiny},,"))
        report = self.report(budget=reference,comparison=comparison)
        row = report["months"][0]
        self.assertEqual(row["reference"]["variance"],positive)
        self.assertEqual(row["comparison"]["charge"],"-"+tiny)
        self.assertEqual(row["delta"]["charge"],"-"+positive+"."+fractional)
        self.assertEqual(row["delta"]["variance"],"-"+positive+"."+fractional)

    def test_invalid_scope_overlap_visibility_and_bound_comparison_replay(self):
        self.call()
        self.call(prices=False,error="enable --show-prices")
        self.call(request=None,error="must be supplied together")
        self.call(comparison=None,error="must be supplied together")
        self.call(ref=None,error="requires the reference contract")
        self.call(request=self.request(lambda request:request.update(contract_scope="  ")), error="trimmed")
        self.call(request=self.request(lambda request:request.update(comparison_label=request["reference_label"])), error="distinct")
        self.call(request=self.request(lambda request:request["comparison_contract"].update(solution="DevTest")),error="same Production or DevTest")
        overlap = self.root/"overlap.csv"
        overlap.write_bytes(BUDGET.read_bytes())
        def align(request):
            request["comparison_contract"].update(first_billing_month="2025-01",budget_change_events=[])
        self.call(request=self.request(align),comparison=overlap,error="non-overlapping")
        path = self.request(lambda request: request["comparison_contract"].update(budget_input_sha256=sha256(COMPARISON.read_bytes()).hexdigest()))
        result = self.call(request=path)
        mutated=self.root/"different.csv"
        mutated.write_bytes(COMPARISON.read_bytes().replace(b"80,90",b"80,99",1))
        self.call(request=path,comparison=mutated,error="SHA-256 mismatch")
        self.assertIn(NAME+".csv",result)

    def test_signed_reference_control_is_opt_in_and_spreadsheet_labels_are_literal(self):
        source = self.root/"reference.csv"
        source.write_text(BUDGET.read_text().replace("2025-01,75,75,,90","2025-01,75,-10,,90"))
        self.call(budget=source,request=None,comparison=None,error="invalid nonnegative quantity")
        path = self.request(lambda request:request.update(contract_scope="@scope",comparison_label="=p"))
        result = self.call(budget=source,request=path)
        first = table(result[NAME+".csv"])[0]
        self.assertEqual((first["contract_scope"],first["comparison_label"]),("'@scope","'=p"))
        self.assertEqual((first["reference_charge"],first["reference_variance"]),("-10","-85"))
        self.assertEqual(first["delta_variance"],"95")

    def test_modeled_forecast_cannot_replace_submitted_comparison_evidence(self):
        from test_contract_cost_table_forecast import command as forecast_command, write_months

        fixture = write_months(self.root/"forecasts")
        ordinary = self.root/"forecast-alone.zip"
        subprocess.run(forecast_command(fixture,ordinary),check=True,capture_output=True)
        args = [*forecast_command(fixture,self.archive),"--contract-period-comparison",str(REQUEST),
                "--contract-comparison-budget",str(COMPARISON)]
        subprocess.run(args,check=True,capture_output=True)
        with ZipFile(ordinary) as before, ZipFile(self.archive) as after:
            evidence = json.loads(after.read(NAME+".json"))["months"]
            for member in ("contract.json","contract-variance.csv","contract-cost-table-forecast.json",
                           "contract-cost-table-forecast.csv","contract-cost-table-replay.json"):
                self.assertEqual(before.read(member),after.read(member))
            self.assertIn(b'href="#contract-cost-table-forecast"',after.read("contract.html"))
            self.assertIn(b'href="contract-period-comparison.html"',after.read("contract.html"))
        self.assertEqual([(row["reference"]["billing_month"],row["reference"]["charge"],
                           row["reference"]["charge_source"]) for row in evidence[1:4]],
                         [("2024-04",None,"unknown"),("2024-05","80","projected"),("2024-06","0","actual")])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_browser_grouped_controls_and_exact_download(self):
        result = self.call()
        view = result[NAME+".html"].decode()
        probe = """<script>
        const by=id=>document.getElementById(id), chart=by('comparison-chart-charge');
        const visibleBefore=chart.hidden;
        document.querySelector('button[data-chart=variance]').click();
        const rows=[...by('comparison-monthly').querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.textContent));
        const absent=rows[2][9], credit=rows[4][9], cvs=document.querySelector('a[download$=".csv"]').href.split(',')[1];
        fetch('/result',{method:'POST',body:JSON.stringify({visibleBefore,after:chart.hidden,
          variance:by('comparison-chart-variance').hidden, missing:chart.querySelectorAll('.missing').length,
          first:rows[0],absent,credit,cvs})});
        </script>"""
        state = run_browser_page(view+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertFalse(state["visibleBefore"])
        self.assertTrue(state["after"])
        self.assertFalse(state["variance"])
        self.assertEqual(state["missing"],1)
        self.assertEqual(state["first"][:11],["01","2025-01","75","75","0","Actual","—","2026-07","80","90","10"])
        self.assertEqual((state["absent"],state["credit"]),("—","-5"))
        self.assertEqual(b64decode(state["cvs"]),result[NAME+".csv"])
