"""Normal CLI and exact contract-prefix evidence in three charge scopes."""
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import os
import subprocess
import sys
import unittest

from test_contract_product_costs import BUDGET, CONTRACT, PREFIX, PRODUCTS, ROOT, command, run, table
from test_product_export_browser import run_browser_page

TO_DATE = "contract-product-cost-to-date"


def scope(report, end, name):
    return next(view for month in report["months"] if month["through_billing_month"] == end
                for view in month["scopes"] if view["scope"] == name)


def product(view, name):
    return next(row for row in view["products"] if row["product"] == name)


def amounts(row):
    return tuple(row[key] for key in ("amount_status", "known_subtotal", "complete_amount"))


class ContractProductCostToDate(unittest.TestCase):
    def test_demo_actual_forecast_and_combined_control_with_signed_credit(self):
        with TemporaryDirectory() as temp:
            archive = Path(temp)/"report.zip"
            run(archive)
            with ZipFile(archive) as output:
                report = json.loads(output.read(TO_DATE + ".json"))
                exported = table(output.read(TO_DATE + ".csv"))
                html = output.read("contract.html")
            self.assertIn(b'Products: Cost to Date', html)
            self.assertIn(b'contract-product-cost-to-date.csv', html)
            self.assertEqual((report["currency"], report["first_billing_month"]), ("DEMO", "2025-01"))
            january = scope(report, "2025-01", "projected")
            self.assertEqual(amounts(product(january, "DEMO-DB")), ("not_applicable", None, None))
            february = scope(report, "2025-02", "actual")
            self.assertEqual(amounts(product(february, "DEMO-OS")), ("complete", "25", "25"))
            self.assertEqual(product(february, "DEMO-OS")["known_month_count"], 2)
            march = scope(report, "2025-03", "actual")
            self.assertEqual(amounts(product(march, "DEMO-DB")), ("complete", "205", "205"))
            self.assertEqual(amounts(product(march, "DEMO-OS")), ("complete", "20", "20"))
            self.assertEqual(amounts(march["control"]), ("complete", "225", "225"))
            self.assertEqual(march["control"]["submitted_reconciliation_status"], "reconciled")
            april = scope(report, "2025-04", "combined")
            self.assertEqual(amounts(april["control"]), ("complete", "305", "305"))
            self.assertEqual(april["control"]["known_itemized_subtotal"], "285")
            self.assertEqual(april["control"]["control_minus_known_itemized"], "20")
            self.assertEqual(april["control"]["submitted_reconciliation_status"], "partial")
            self.assertEqual(april["control"]["reconciled_month_count"], 3)
            self.assertEqual(amounts(product(april, "DEMO-DB")), ("complete", "265", "265"))
            self.assertEqual(amounts(product(april, "DEMO-OS")), ("partial", "20", None))
            self.assertEqual(product(april, "DEMO-OS")["not_itemized_month_count"], 1)
            projected = scope(report, "2025-04", "projected")
            self.assertEqual(amounts(product(projected, "DEMO-DB")), ("complete", "60", "60"))
            self.assertEqual(amounts(product(projected, "DEMO-OS")), ("unavailable", None, None))
            self.assertEqual(product(scope(report, "2025-05", "combined"), "DEMO-OS")["unknown_month_count"], 1)
            self.assertEqual(scope(report, "2025-04", "actual")["control"], march["control"])
            self.assertEqual(len(exported), 12*3*3)
            keys = {(row["through_billing_month"], row["scope"], row["product"]) for row in exported}
            self.assertEqual(len(keys), len(exported))
            row = next(row for row in exported if row["through_billing_month"] == "2025-04"
                       and row["scope"] == "combined" and row["product"] == "DEMO-OS")
            self.assertEqual((row["known_subtotal"], row["complete_amount"], row["known_itemized_subtotal"]),
                             ("20", "", ""))
            self.assertEqual(row["through_month_phase"], "projected")

    def test_missing_phase_and_earlier_details_withhold_later_complete_amounts(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            files = (folder/"charges.csv", folder/"ledger.csv", folder/"contract.json", folder/"report.zip")
            detail, budget, config, out = files
            config.write_text('{"currency":"EUR","first_billing_month":"2025-11","solution":"Production"}')
            months = [f"2025-{m:02}" for m in (11, 12)] + [f"2026-{m:02}" for m in range(1,11)]
            charges = ["0,", ",4", ",", ",", "4,", ",6"]
            budget.write_text("billing_month,budget,actual_charge,projected_charge,consumed_msu\n" +
                              "".join(f"{month},0,{charges[i] if i < len(charges) else ',0'},\n"
                                      for i,month in enumerate(months)))
            detail.write_text("billing_month,product,currency,charge_source,amount\n" +
                              "\n".join(("2025-11,@D,EUR,actual,-0.00", "2025-12,P,EUR,projected,4",
                                         "2026-02,P,EUR,projected,2", "2026-02,@D,EUR,projected,",
                                         "2026-03,@D,EUR,actual,-3", "2026-04,P,EUR,projected,6")) + "\n")
            run(out,budget=budget,config=config,detail=detail)
            with ZipFile(out) as output:
                report = json.loads(output.read(TO_DATE + ".json"))
                exported = table(output.read(TO_DATE + ".csv"))
            self.assertEqual(report["currency"],"EUR")
            self.assertEqual(amounts(product(scope(report,"2025-11","actual"),"@D")),("complete","0.00","0.00"))
            self.assertEqual(amounts(product(scope(report,"2025-12","combined"),"P")),("partial","4",None))
            gap = scope(report,"2026-01","actual")
            self.assertEqual(amounts(gap["control"]),("partial","0",None))
            self.assertEqual(gap["control"]["unclassified_month_count"],1)
            self.assertEqual(gap["control"]["scope_month_count"],1)
            self.assertEqual(amounts(product(gap,"@D")),("partial","0.00",None))
            declared = scope(report,"2026-02","projected")
            self.assertEqual(amounts(declared["control"]),("partial","4",None))
            self.assertEqual(declared["control"]["unknown_month_count"],1)
            self.assertEqual(declared["control"]["known_itemized_subtotal"],"6")
            self.assertIsNone(declared["control"]["control_minus_known_itemized"])
            self.assertEqual(product(declared,"@D")["unknown_month_count"],1)
            self.assertEqual(amounts(product(declared,"P")),("partial","6",None))
            later = scope(report,"2026-04","combined")
            self.assertEqual(amounts(later["control"]),("partial","14",None))
            self.assertEqual(later["control"]["unclassified_month_count"],1)
            self.assertEqual(later["control"]["scope_month_count"],6)
            self.assertEqual(amounts(product(later,"@D")),("partial","-3.00",None))
            self.assertTrue(any(row["product"]=="'@D" and row["currency"]=="EUR" for row in exported))

    def test_exact_cancellation_never_repairs_monthly_reconciliation(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            detail, budget, archive, csv_file = (directory/name for name in ("detail.csv","budget.csv","report.zip","out.csv"))
            amount = "10000000000000000000000000000000." + "0"*32
            tiny = "0." + "0"*31 + "1"
            rows = ["billing_month,product,currency,charge_source,amount",
                    "2025-01,DB,DEMO,actual," + amount[:-1] + "1",
                    "2025-02,DB,DEMO,actual,-" + amount]
            detail.write_text("\n".join(rows)+"\n")
            budget.write_text(BUDGET.read_text().replace("2025-01,75,75,,90",f"2025-01,75,{tiny},,90")
                              .replace("2025-02,75,75,,100","2025-02,75,0,,100"))
            run(archive,budget=budget,detail=detail)
            with ZipFile(archive) as output:
                report = json.loads(output.read(TO_DATE + ".json"))
                fixture_csv = output.read(TO_DATE + ".csv")
                monthly_csv = output.read(PREFIX + ".csv")
            feb = scope(report, "2025-02", "actual")
            self.assertEqual(amounts(product(feb,"DB")),("complete",tiny,tiny))
            self.assertEqual(feb["control"]["complete_amount"],tiny)
            self.assertEqual(feb["control"]["control_minus_known_itemized"],"0."+"0"*32)
            self.assertEqual(feb["control"]["submitted_reconciliation_status"],"partial")
            self.assertEqual(feb["control"]["reconciled_month_count"],0)
            own = subprocess.run([sys.executable, str(ROOT/"contract.py"), str(CONTRACT), str(budget),
                    "--product-costs", str(detail), "--product-to-date-csv", str(csv_file)], capture_output=True, check=True)
            self.assertEqual(csv_file.read_bytes(), fixture_csv)
            self.assertEqual(json.loads(own.stdout)["product_costs_to_date"], report)
            self.assertIn(amount.encode(),monthly_csv)

    def test_prefix_keeps_opposite_exponents_of_individually_valid_months(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            detail, budget, archive = (directory/name for name in ("detail.csv","budget.csv","report.zip"))
            months = [f"2025-{m:02}" for m in range(1,13)]
            integer = "1" + "0"*499
            fraction = "0"*497 + "1"
            expected = integer + "." + fraction
            charges = [integer, "0." + fraction] + ["0"]*10
            budget.write_text("billing_month,budget,actual_charge,projected_charge,consumed_msu\n" +
                              "".join(f"{month},0,0,,\n" for month in months))
            detail.write_text("billing_month,product,currency,charge_source,amount\n" +
                              "".join(f"{month},DB,DEMO,actual,{amount}\n" for month,amount in zip(months,charges)))
            run(archive,budget=budget,detail=detail)
            with ZipFile(archive) as workbook:
                report = json.loads(workbook.read(TO_DATE + ".json"))
                rows = table(workbook.read(TO_DATE + ".csv"))
            term = scope(report,"2025-12","actual")
            self.assertEqual(amounts(product(term,"DB")),("complete",expected,expected))
            self.assertEqual(term["control"]["known_itemized_subtotal"],expected)
            self.assertEqual(term["control"]["control_minus_known_itemized"],"-"+expected)
            self.assertIn(expected,{row["complete_amount"] for row in rows})

    def test_exports_require_detail_and_prices_in_the_full_report(self):
        with TemporaryDirectory() as temp:
            archive=Path(temp)/"report.zip"
            run(archive,detail=None)
            with ZipFile(archive) as output:
                self.assertNotIn(TO_DATE+".json",output.namelist())
                self.assertNotIn(b"product-to-date",output.read("contract.html"))
            before = archive.read_bytes()
            blocked = subprocess.run(command(archive,prices=False),capture_output=True)
            self.assertNotEqual(blocked.returncode,0)
            self.assertIn(b"--show-prices",blocked.stderr)
            self.assertEqual(archive.read_bytes(),before)
            invalid = subprocess.run([sys.executable, str(ROOT/"contract.py"), str(CONTRACT),str(BUDGET),
                     "--product-to-date-csv", str(archive)], capture_output=True)
            self.assertNotEqual(invalid.returncode,0)
            self.assertIn(b"--product-to-date-csv requires --product-costs",invalid.stderr)
            self.assertEqual(archive.read_bytes(),before)
            empty = Path(temp)/"empty.csv"
            empty.write_text(PRODUCTS.read_text().splitlines()[0]+"\n")
            run(archive,detail=empty)
            with ZipFile(archive) as output:
                rows=table(output.read(TO_DATE+".csv"))
                self.assertEqual(len(rows),36)
                self.assertTrue(all(row["row_kind"]=="control" and not row["known_itemized_subtotal"] for row in rows))
                self.assertIn(b"No product codes were submitted",output.read("contract.html"))

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_operator_scopes_and_filters_do_not_change_control_or_download(self):
        with TemporaryDirectory() as temp:
            archive=Path(temp)/"report.zip"
            run(archive)
            with ZipFile(archive) as output:
                view=output.read("contract.html").decode()
                expected=output.read(TO_DATE+".csv")
        probe = """<script>
        const $=id=>document.getElementById(id), pick=(el,value)=>{el.value=value;el.dispatchEvent(new Event('change'))};
        function visible(id) {
          return [...$(id).querySelectorAll('tbody tr:not([hidden])')].map(row=>[...row.cells].map(c=>c.textContent));
        }
        const controls=()=>visible('product-to-date-controls'), products=()=>visible('product-to-date-details');
        document.querySelector('a[href="#software-product-cost-to-date"]').click();
        const focused=document.activeElement.id, month=$('product-to-date-month');
        const initial=month.value, scope=$('product-to-date-scope'), product=$('product-to-date-product');
        pick(scope,'actual'); const actual=products();
        pick(month,'2025-04'); pick(scope,'combined'); const combined=products(), whole=controls();
        pick(product,'1'); const narrowed=products(), unchanged=controls();
        pick(scope,'projected'); const projected=products();
        const csv=$('product-to-date-download').href.split(',')[1];
        fetch('/result',{method:'POST',body:JSON.stringify({focused,initial,actual,combined,whole,narrowed,unchanged,projected,csv})});
        </script>"""
        result=run_browser_page(view+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(result["focused"],"software-product-cost-to-date")
        self.assertEqual(result["initial"],"2025-03")
        self.assertEqual([row[:4] for row in result["actual"]],
                         [["DEMO-DB","205","205","Complete"],["DEMO-OS","20","20","Complete"]])
        self.assertEqual([row[:4] for row in result["combined"]],
                         [["DEMO-DB","265","265","Complete"],["DEMO-OS","20","—","Partial"]])
        self.assertEqual(result["whole"],result["unchanged"])
        self.assertEqual(result["whole"][0][:4],["2025-04","305","305","Complete"])
        self.assertEqual(result["narrowed"],[result["combined"][1]])
        self.assertEqual(result["projected"][0][:4],["DEMO-OS","—","—","Unavailable"])
        self.assertEqual(b64decode(result["csv"]),expected)
