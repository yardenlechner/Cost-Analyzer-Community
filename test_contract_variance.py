"""Explicit billing months, charge provenance, gap policy and normal report exports."""
import csv
from datetime import date
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from contract import forecast, report, variance_csv
from cost_analyzer import build
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EX = ROOT/"examples"
CONFIG = EX/"demo-contract.json"
BUDGET = EX/"demo-budget.csv"
CAPTURE = EX/"gp-control.rdw"
MODEL = EX/"committee-model.json"
MAP = EX/"committee-job-map.csv"


def csv_rows(bytes_):
    return list(csv.DictReader(io.StringIO(bytes_.decode("utf-8-sig"))))


def unknown_june(path):
    path.write_text(BUDGET.read_text().replace("2025-06,75,,80,", "2025-06,75,,,"),encoding="utf-8")
    return path


class ContractVarianceTests(unittest.TestCase):
    def test_demo_preserves_annual_projection_and_splits_actual_from_projection(self):
        result = report(CONFIG,BUDGET)
        january, _, march, april, *_, december = result["months"]
        self.assertEqual((january["actual_charge"], january["projected_charge"], january["variance"]),(75,None,0))
        self.assertEqual((march["cumulative_budget"],march["cumulative_charge"],march["cumulative_variance"],
                          march["cumulative_charge_status"]),(225,225,0,"actual"))
        self.assertEqual((april["actual_charge"],april["projected_charge"],april["variance"]),(None,80,5))
        self.assertEqual((april["cumulative_budget"],april["cumulative_charge"],april["cumulative_variance"],
                          april["cumulative_charge_status"]),(300,305,5,"projected"))
        self.assertEqual((december["cumulative_budget"],december["cumulative_charge"],december["cumulative_variance"]),
                         (900,945,45))
        self.assertEqual((result["estimated_annual_consumption"],result["projected_overage_charge"],
                          result["known_charge_total"],result["contract_variance"]),(1425,Decimal("562.5"),945,45))

    def test_remaining_forecast_preserves_actuals_and_uses_effective_budget(self):
        for path, allowed, cut, percent in [(CONFIG,675,45,'6.25'),(EX/'demo-contract-budget-events.json',669,51,'7.09')]:
            result = report(path,BUDGET)
            target = result["forecast_reduction"]
            self.assertEqual(target["status"],"reduction_required")
            self.assertEqual(target["forecast_months"],[f"2025-{i:02d}" for i in range(4,13)])
            self.assertEqual((target["actual_total"],target["remaining_budget"],target["forecast_total"],
                              target["required_reduction"],target["reduction_percent_rounded_up"]),
                             (225,allowed,720,cut,Decimal(percent)))
            self.assertEqual(result["known_charge_total"],945)
            self.assertEqual([r["actual_charge"] for r in result["months"][:3]],[75]*3)

    def test_reduction_limits_and_zero_forecast(self):
        config = json.loads(CONFIG.read_text())
        rows = list(csv.DictReader(BUDGET.read_text().splitlines()))
        def target():
            return forecast(config,rows)["forecast_reduction"]
        rows[-1].update(actual_charge="0", projected_charge="")
        mixed = target()
        self.assertEqual((mixed["forecast_total"],mixed["required_reduction"],mixed["status"]),
                         (640,0,"within_budget"))
        self.assertNotIn("2025-12",mixed["forecast_months"])
        rows[-1]["actual_charge"]="675"
        self.assertEqual(target()["reduction_percent_rounded_up"],100)
        rows[-1]["actual_charge"]="675.01"
        self.assertEqual(target()["status"],"actuals_over_budget")
        self.assertNotIn("required_reduction",target())
        rows[-1]["actual_charge"]="75.000000000000000000000000000001"
        self.assertEqual(target()["reduction_percent_rounded_up"],Decimal("6.26"))
        for row in rows[3:-1]:
            row["projected_charge"]="0"
        self.assertIsNone(target()["reduction_percent_rounded_up"])
        for row in rows[3:-1]:
            row.update(actual_charge="0",projected_charge="")
        self.assertEqual(target()["forecast_months"],[])
        self.assertEqual(target()["required_reduction"],0)
        rows[5].update(actual_charge="",projected_charge="-2")
        self.assertEqual(forecast(config,rows,period_comparison=True)["forecast_reduction"],
                         {"status":"projected_credit"})

    def test_one_blank_billing_charge_withholds_this_month_and_all_later_prefixes(self):
        with tempfile.TemporaryDirectory() as directory:
            budget=unknown_june(Path(directory)/"budget.csv")
            result=report(CONFIG,budget)
        may,june,july=result["months"][4:7]
        self.assertEqual(may["cumulative_variance"],10)
        self.assertEqual((june["status"],june["charge"],june["variance"]),("unknown",None,None))
        self.assertEqual((july["status"],july["charge"],july["variance"]),("projected",80,5))
        for row, cum_budget in zip(result["months"][5:],range(450,901,75)):
            self.assertEqual(row["cumulative_budget"],cum_budget)
            self.assertEqual((row["cumulative_charge"],row["cumulative_variance"],row["cumulative_charge_status"]),
                             (None,None,"unknown"))
            self.assertEqual(row["cumulative_missing_billing_months"],["2025-06"])
        self.assertIsNone(result["contract_variance"])
        self.assertEqual(result["forecast_reduction"],{"status":"incomplete","missing_months":["2025-06"]})
        self.assertEqual(result["known_charge_total"],865)
        self.assertEqual(result["estimated_annual_consumption"],1425)
        cells=csv_rows(variance_csv(result))
        self.assertEqual([cells[5][key] for key in ("actual_charge","projected_charge","variance_to_budget",
                          "cumulative_charge","cumulative_variance")],[""]*5)
        self.assertEqual((cells[6]["variance_to_budget"],cells[6]["cumulative_variance"]),("5",""))

    def test_billing_term_crosses_year_with_cents_and_later_actuals(self):
        config=dict(first_billing_month="2024-11", currency="USD", solution="DevTest")
        monthly=[]
        for i in range(12):
            index=2024*12+10+i
            year,zero_based_month=divmod(index,12)
            label=date(year,zero_based_month+1,1).isoformat()[:7]
            actual, projected = ("74.99","") if i==0 else ("","75.02") if i==1 else ("74.96","") if i==2 else ("75","")
            monthly.append(dict(billing_month=label,budget="75.00",actual_charge=actual,projected_charge=projected,
                                consumed_msu=""))
        result=forecast(config,monthly)
        self.assertEqual([row["month"] for row in result["months"][:3]],["2024-11","2024-12","2025-01"])
        self.assertEqual([row["cumulative_variance"] for row in result["months"][:3]],
                         [Decimal("-0.01"),Decimal("0.01"),Decimal("-0.03")])
        jan = result["months"][2]
        self.assertEqual((jan["status"],jan["cumulative_charge_status"]),("actual","projected"))
        self.assertEqual(result["months"][-1]["month"],"2025-10")
        self.assertEqual(result["contract_variance"],Decimal("-0.03"))
        exported=csv_rows(variance_csv(result))
        self.assertEqual((exported[0]["variance_to_budget"],exported[2]["cumulative_variance"]),("-0.01","-0.03"))
        # Zero supplied for either source is not a missing charge.
        monthly[0]["actual_charge"]="0"
        monthly[1]["projected_charge"]="0"
        zero=forecast(config,monthly)["months"]
        self.assertEqual((zero[0]["actual_charge"],zero[0]["cumulative_charge_status"]),(0,"actual"))
        self.assertEqual((zero[1]["projected_charge"],zero[1]["cumulative_charge_status"]),(0,"projected"))
        self.assertEqual(zero[1]["cumulative_variance"],-150)

    def test_structural_month_omission_and_ragged_csv_remain_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            path=root/"budget.csv"
            path.write_text(BUDGET.read_text().replace("2025-06,75,,80,\n",""),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"12 consecutive billing-month rows"):
                report(CONFIG,path)
            path.write_text(BUDGET.read_text().replace("2025-06,75,,80,\n","2025-06,75,,80\n"),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"line 7: incomplete or ambiguous"):
                report(CONFIG,path)

    def test_cli_json_html_csv_and_normal_report_only_with_prices(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            budget=unknown_june(root/"budget.csv")
            html,csv_file=root/"standalone.html",root/"standalone.csv"
            command=subprocess.run([sys.executable,str(ROOT/"contract.py"),str(CONFIG),str(budget),
                                   "--html",str(html),"--csv",str(csv_file)],capture_output=True,text=True)
            self.assertEqual(command.returncode,0,command.stderr)
            self.assertEqual(json.loads(command.stdout)["months"][6]["variance"],"5")
            self.assertIn('id="to-date-chart"',html.read_text())
            self.assertTrue(csv_file.read_bytes().startswith(b"\xef\xbb\xbf"))
            model=root/"bmc-model.json"
            config=json.loads(MODEL.read_text())
            config.update(usage_period="bmc",billing_months={"2025-01":"2025-07"})
            model.write_text(json.dumps(config))
            out=root/"archive.zip"
            with self.assertRaisesRegex(ValueError,"enable --show-prices"):
                build([CAPTURE],out,model,MAP,contract_config=CONFIG,budget=budget)
            self.assertFalse(out.exists())
            build([CAPTURE],out,model,MAP)
            with ZipFile(out) as archive:
                self.assertFalse(any(name.startswith("contract") for name in archive.namelist()))
                self.assertNotIn(b'href="contract.html"',archive.read("summary.html"))
            build([CAPTURE],out,model,MAP,contract_config=CONFIG,budget=budget,show_prices=True)
            with ZipFile(out) as archive:
                self.assertIsNone(archive.testzip())
                self.assertIn(b'href="contract.html"',archive.read("summary.html"))
                contract=archive.read("contract.html").decode()
                self.assertIn('Billing months 2025-01 to 2025-12',contract)
                self.assertIn('href="summary.html"',contract)
                self.assertEqual(archive.read("contract-variance.csv"),csv_file.read_bytes())
                self.assertEqual(json.loads(archive.read("contract.json")),json.loads(command.stdout))

    @unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_browser_switches_to_date_chart_and_preserves_exact_monthly_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            budget=unknown_june(root/"budget.csv")
            out=root/"archive.zip"
            build([CAPTURE],out,MODEL,MAP,contract_config=CONFIG,budget=budget,show_prices=True)
            with ZipFile(out) as archive:
                summary=archive.read("summary.html").decode()
                contract=archive.read("contract.html").decode()
        entry="""<script>document.querySelector('a[href="contract.html"]').click()</script>"""
        probe="""<script>
        const monthly=document.getElementById('monthly-chart'), cumulative=document.getElementById('to-date-chart');
        const before=[monthly.hidden,cumulative.hidden];
        const option=document.getElementById('to-date-button');option.click();
        cumulative.querySelector('a[href="#billing-2025-04"] text').dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
        const focused=document.activeElement;
        const row=month=>Array.from(document.querySelectorAll('#billing-'+month+' td'),td=>td.textContent);
        navigator.sendBeacon('/result',JSON.stringify({
          before,after:[monthly.hidden,cumulative.hidden],pressed:option.getAttribute('aria-pressed'),
          focus:focused.id,highlight:focused.classList.contains('billing-selected'),
          april:row('2025-04'),june:row('2025-06'),july:row('2025-07'),
          title:cumulative.querySelector('a[href="#billing-2025-06"] title').textContent,
          monthlyJuly:monthly.querySelector('a[href="#billing-2025-07"] title').textContent
        }));
        </script>"""
        result=run_browser_page(summary+entry,os.environ["COST_ANALYZER_TEST_BROWSER"],{"/contract.html":contract+probe})
        self.assertIn("after",result,result)
        self.assertEqual([result["before"],result["after"]],[[False,True],[True,False]])
        self.assertEqual(result["pressed"],"true")
        self.assertEqual(result["focus"],"billing-2025-04")
        self.assertTrue(result["highlight"])
        self.assertEqual(result["april"],["75","—","80","Projected","+5","300","305","+5","Includes projections","None"])
        self.assertEqual(result["june"],["75","—","—","Unknown","—","450","—","—","Unknown","2025-06"])
        self.assertEqual(result["july"],["75","—","80","Projected","+5","525","—","—","Unknown","2025-06"])
        self.assertIn("Unknown",result["title"])
        self.assertIn("not zero",result["title"])
        self.assertEqual(result["monthlyJuly"],"2025-07 · Projected · +5 DEMO")
