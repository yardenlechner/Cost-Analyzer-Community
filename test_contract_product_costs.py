"""Billing-ledger attachment, exact controls and operator-facing product costs."""
from base64 import b64decode
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
MODEL = EX / "committee-model.json"
BUDGET = EX / "demo-budget.csv"
CONTRACT = EX / "demo-contract.json"
PRODUCTS = EX / "demo-contract-product-costs.csv"
PREFIX = "contract-product-costs"


def command(output, *, budget=BUDGET, config=CONTRACT, detail=PRODUCTS, prices=True):
    args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(EX/"gp-control.rdw"),
            "--model", str(MODEL), "--map", str(EX/"committee-job-map.csv"), "--out", str(output)]
    if config is not None:
        args += ["--contract", str(config), "--budget", str(budget)]
    if detail is not None:
        args += ["--contract-product-costs", str(detail)]
    if prices:
        args += ["--show-prices"]
    return args


def run(*args, **kwargs):
    return subprocess.run(command(*args, **kwargs),capture_output=True,check=True)


def table(raw):
    return list(csv.DictReader(StringIO(raw.decode("utf-8-sig"))))


def data(report):
    return {row["billing_month"]:row for row in json.loads(report.read(PREFIX + ".json"))["months"]}


class ContractProductCostTests(unittest.TestCase):
    def test_normal_archive_with_and_without_product_detail(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            baseline, detailed = root/"baseline.zip", root/"detail.zip"
            config=EX/"demo-contract-budget-events.json"
            run(baseline,config=config,detail=None)
            run(detailed,config=config)
            with ZipFile(baseline) as legacy, ZipFile(detailed) as priced:
                added={PREFIX+".csv",PREFIX+".json", "contract-product-cost-to-date.csv", "contract-product-cost-to-date.json"}
                self.assertEqual(set(priced.namelist())-set(legacy.namelist()),added)
                for name in set(legacy.namelist())-{"contract.html","input-digests.json"}:
                    with self.subTest(name=name):
                        self.assertEqual(priced.read(name),legacy.read(name))
                self.assertNotIn(b"DEMO-DB",legacy.read("contract.html"))
                self.assertIn(b'Software cost by product',priced.read("contract.html"))
                orig=json.loads(legacy.read("input-digests.json"))
                new=json.loads(priced.read("input-digests.json"))
                self.assertEqual(new.pop("contract_product_costs_sha256"),sha256(PRODUCTS.read_bytes()).hexdigest())
                self.assertEqual(new,orig)
                export=table(priced.read(PREFIX+".csv"))
                months=data(priced)
            jan,feb,march,april,may,june,july = [months[f"2025-{i:02}"] for i in range(1,8)]
            for row, source, total, subtotal, residual, status in [
                (jan,"actual","75","75","0","reconciled"),(april,"projected","80","60","20","partial"),
                (may,"projected","80","80","0","unknown_components"),
                (june,"projected","80","81","-1","over_itemized"),(july,"projected","80",None,"80","missing_itemization"),
            ]:
                self.assertEqual(tuple(row[k] for k in ("control_source","control_total","known_itemized_total",
                    "unallocated_residual","reconciliation_status")),(source,total,subtotal,residual,status))
            self.assertEqual(feb["products"][1]["status"],"reported_zero")
            self.assertEqual((march["products"][1]["status"],march["products"][1]["amount"]),("reported_credit","-5"))
            self.assertEqual(april["products"][1]["status"],"not_itemized")
            self.assertEqual((may["products"][1]["status"],may["products"][1]["amount"]),("unknown_amount",None))
            self.assertEqual(len([row for row in export if row["row_kind"]=="control"]),12)
            self.assertTrue(all(not row["control_total"] for row in export if row["row_kind"]=="product"))

    def test_standalone_writes_exact_totals_and_preserves_known_detail_on_missing_control(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            budget, detail, exported, out = (root / path for path in ("budget.csv","cost.csv","export.csv","contract.html"))
            big="1000000000000000000000000000000000."
            full=big+"0000000000000000000000000000000003"
            part=big+"0000000000000000000000000000000002"
            small="0."+"0"*33+"1"
            source=BUDGET.read_text().replace("2025-09,75,,80,","2025-09,75,,,").replace("2025-10,75,,80,",f"2025-10,75,,{full},")
            budget.write_text(source)
            detail.write_text("billing_month,product,currency,charge_source,amount\n"+
                f"2025-09,=CREDIT(),DEMO,actual,-7.25\n2025-10,A,DEMO,projected,{part}\n2025-10,B,DEMO,projected,{small}\n")
            result=subprocess.run([sys.executable,str(ROOT/"contract.py"),str(CONTRACT),str(budget),
                "--product-costs",str(detail),"--product-csv",str(exported),"--html",str(out)],capture_output=True,check=True)
            product=json.loads(result.stdout)["product_costs"]
            sep,oct=product["months"][8:10]
            self.assertEqual((sep["control_source"],sep["control_total"],sep["known_itemized_total"],sep["itemization_source"],
                              sep["unallocated_residual"],sep["reconciliation_status"]),
                             ("unknown",None,"-7.25","actual",None,"missing_control"))
            self.assertEqual(oct["known_itemized_total"],full)
            self.assertEqual(oct["unallocated_residual"],"0."+"0"*34)
            self.assertEqual(oct["products"][2]["amount"],small)
            sheet=table(exported.read_bytes())
            self.assertIn(small,out.read_text())
            self.assertTrue(any(row["product"]=="'=CREDIT()" and row["amount"]=="-7.25" for row in sheet))

    def test_explicit_net_zero_and_no_detail_under_known_zero_control(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            out,budget,detail=root/"report.zip",root/"budget.csv",root/"detail.csv"
            budget.write_text(BUDGET.read_text().replace("2025-07,75,,80,","2025-07,75,0,,")
                              .replace("2025-08,75,,80,","2025-08,75,0,,"))
            header="billing_month,product,currency,charge_source,amount\n"
            detail.write_text(header+"2025-07,A,DEMO,actual,5.25\n2025-07,B,DEMO,actual,-5.25\n")
            run(out,budget=budget,detail=detail)
            with ZipFile(out) as report:
                rows=data(report)
            july,aug=(rows[month] for month in ("2025-07","2025-08"))
            self.assertEqual((july["control_total"],july["known_itemized_total"],july["unallocated_residual"],
                              july["reconciliation_status"]),("0","0.00","0.00","reconciled"))
            self.assertEqual((aug["control_total"],aug["known_itemized_total"],aug["unallocated_residual"],
                              aug["reconciliation_status"]),("0",None,"0","missing_itemization"))
            detail.write_text(header)
            run(out,budget=budget,detail=detail)
            with ZipFile(out) as report:
                exported=table(report.read(PREFIX+".csv"))
                self.assertEqual(len(exported),12)
                self.assertTrue(all(row["row_kind"]=="control" for row in exported))
                self.assertEqual(json.loads(report.read(PREFIX+".json"))["products"],[])

    def test_invalid_keys_sources_currency_and_visibility_do_not_write_an_archive(self):
        header="billing_month,product,currency,charge_source,amount\n"
        payload="2025-01,A,DEMO,actual,1\n"
        examples = [
            (payload+payload,"duplicate product"),
            ("2024-12,A,DEMO,actual,1\n","not in the contract"),
            ("2025-01,A,USD,actual,1\n","currency must match"),
            ("2025-01,A,DEMO,projected,1\n","contradicts the actual control"),
            ("2025-01,A,DEMO,actual,NaN\n","signed plain decimal"),
            ("2025-01,A,DEMO,actual\n","incomplete or ambiguous"),
            ("2025-01,A,DEMO,unknown,0\n","actual or projected"),
        ]
        with TemporaryDirectory() as temp:
            root=Path(temp)
            output,detail,budget = (root/name for name in ("existing.zip","bad.csv","missing-control.csv"))
            output.write_bytes(b"prior archive")
            for text, error in examples:
                with self.subTest(error=error):
                    detail.write_text(header+text)
                    attempt=subprocess.run(command(output,detail=detail),capture_output=True,text=True)
                    self.assertEqual(attempt.returncode,2)
                    self.assertIn(error,attempt.stderr)
                    self.assertEqual(output.read_bytes(),b"prior archive")
            budget.write_text(BUDGET.read_text().replace("2025-09,75,,80,","2025-09,75,,,"))
            detail.write_text(header+"2025-09,A,DEMO,actual,1\n2025-09,B,DEMO,projected,1\n")
            attempt=subprocess.run(command(output,detail=detail,budget=budget),capture_output=True,text=True)
            self.assertEqual(attempt.returncode,2)
            self.assertIn("cannot mix actual and projected",attempt.stderr)
            for opts, error in [({"prices":False},"enable --show-prices"),({"config":None},"requires the contract")]:
                attempt=subprocess.run(command(output,**opts),capture_output=True,text=True)
                self.assertEqual(attempt.returncode,2)
                self.assertIn(error,attempt.stderr)
                self.assertEqual(output.read_bytes(),b"prior archive")
            original=detail.read_bytes()
            collision=subprocess.run(command(detail,detail=detail),capture_output=True,text=True)
            self.assertEqual(collision.returncode,2)
            self.assertIn("output collides with an input",collision.stderr)
            self.assertEqual(original,detail.read_bytes())

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_contract_browser_navigation_and_exact_product_download(self):
        with TemporaryDirectory() as temp:
            archive=Path(temp)/"report.zip"
            run(archive)
            with ZipFile(archive) as report:
                summary = report.read("summary.html").decode()
                view = report.read("contract.html").decode()
                expected = report.read(PREFIX+".csv")
        entry = """<script>document.querySelector('a[href="contract.html"]').click()</script>"""
        probe = """<script>
        async function run(){
          document.querySelector('a[href="#software-product-costs"]').click();
          const focused=document.activeElement.id;
          const $=id=>document.getElementById(id);
          const rows=q=>[...document.querySelectorAll(q)].map(r=>[...r.cells].map(c=>c.textContent));
          const visible=()=>rows('#product-cost-details tbody tr:not([hidden])');
          const month=$('product-cost-month'), product=$('product-cost-product');
          const select=(el,value)=>{el.value=value;el.dispatchEvent(new Event('change'))};
          const jan=visible(), totals=rows('#product-cost-controls tbody tr');
          select(month,'2025-04');
          const apr=visible();
          select(product,'1');
          const filtered=visible();
          select(month,'');
          const across=visible();
          const csv=$('product-cost-download').href.split(',')[1];
          const after=rows('#product-cost-controls tbody tr');
          await fetch('/result',{method:'POST',body:JSON.stringify({focused,jan,apr,filtered,across,totals,after,csv})});
        }
        run();
        </script>"""
        result=run_browser_page(summary+entry,os.environ["COST_ANALYZER_TEST_BROWSER"],{"/contract.html":view+probe})
        self.assertEqual(result["focused"],"software-product-costs")
        self.assertEqual(result["jan"],[["2025-01","DEMO-DB","Actual","50","Reported"],
                                        ["2025-01","DEMO-OS","Actual","25","Reported"]])
        self.assertEqual(result["apr"],[["2025-04","DEMO-DB","Projected","60","Reported"],
                                        ["2025-04","DEMO-OS","—","—","Not itemized"]])
        self.assertEqual(result["filtered"],[result["apr"][1]])
        self.assertEqual(len(result["across"]),12)
        self.assertEqual(result["totals"],result["after"])
        self.assertEqual(result["totals"][3][:7],["2025-04","Projected","80","Projected","60","20","Partially itemized"])
        self.assertEqual(b64decode(result["csv"]),expected)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_actual_control_comparison_exact_pairs_and_absent_detail(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            detail = root/"charges.csv"
            detail.write_text("""billing_month,product,currency,charge_source,amount
2025-01,A,DEMO,actual,9007199254740993.030000000000000000001
2025-02,A,DEMO,actual,9007199254740993.03
2025-01,B,DEMO,actual,-0.2
2025-02,B,DEMO,actual,0
2025-01,C,DEMO,actual,20
2025-04,C,DEMO,projected,80
""")
            run(root/"priced.zip",detail=detail)
            with ZipFile(root/"priced.zip") as report:
                view = report.read("contract.html").decode()
        probe = """<script>
        const select=document.getElementById('control-from');
        const summary=()=>document.getElementById('control-summary').textContent;
        const none=summary();
        select.value='2025-01';
        document.getElementById('control-to').value='2025-02';
        select.dispatchEvent(new Event('change'));
        const values=[...document.querySelectorAll('#control-comparison td')].map(cell=>cell.textContent);
        fetch('/result',{method:'POST',body:JSON.stringify({none,values,pairs:summary()})});
        </script>"""
        result = run_browser_page(view+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(result["none"],"Control 75 → 75 (0) · Comparable products (0 of 3) none · Unexplained 0")
        self.assertEqual(result["pairs"],"Control 75 → 75 (0) · Comparable products (2 of 3) +0.199999999999999999999 · Unexplained -0.199999999999999999999")
        self.assertEqual(result["values"][3:],["-0.000000000000000000001","B","-0.2","0","+0.2",
                                               "C","20","Not itemized","Unavailable"])
