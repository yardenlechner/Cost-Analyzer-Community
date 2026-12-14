"""Exact Product Summary shares from the ordinary priced contract and product detail."""
import csv
from fractions import Fraction
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from contract_product_shares import csv_bytes, percentage
from cost_analyzer import build
import model_commands


ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
NAME = "contract-product-cost-shares"
CONFIG = EX / "demo-contract.json"
BUDGET = EX / "demo-budget.csv"
DETAIL = EX / "demo-contract-product-shares.csv"


class ContractProductShares(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def cli(self, label, *, config=CONFIG, budget=BUDGET, detail=DETAIL, enabled=True, prices=True):
        target = self.tmp/(label+".zip")
        args = [sys.executable,str(ROOT/"cost_analyzer.py"),str(EX/"gp-control.rdw"),
                "--model",str(EX/"committee-model.json"),"--map",str(EX/"committee-job-map.csv"),
                "--contract",str(config),"--budget",str(budget),"--out",str(target)]
        if detail is not None:
            args += ["--contract-product-costs",str(detail)]
        if prices:
            args += ["--show-prices"]
        if enabled:
            args += ["--contract-product-shares"]
        return subprocess.run(args,capture_output=True,text=True),target

    def report(self, label, **kwargs):
        result,path = self.cli(label,**kwargs)
        self.assertEqual(result.returncode,0,result.stderr)
        with ZipFile(path) as report:
            return json.loads(report.read(NAME+".json"))

    def test_ordinary_scope_and_fixed_controls_with_exact_credit_partial_and_zero(self):
        off, baseline = self.cli("disabled",enabled=False)
        on, with_shares = self.cli("enabled")
        self.assertEqual(off.returncode,0,off.stderr)
        self.assertEqual(on.returncode,0,on.stderr)
        with ZipFile(baseline) as prior, ZipFile(with_shares) as later:
            self.assertEqual(set(later.namelist())-set(prior.namelist()),{NAME+".json",NAME+".csv"})
            for name in set(prior.namelist()) - {"contract.html"}:
                self.assertEqual(prior.read(name),later.read(name),name)
            report = json.loads(later.read(NAME+".json"))
            self.assertEqual(csv_bytes(report),later.read(NAME+".csv"))
            self.assertIn(b'id="product-cost-shares"',later.read("contract.html"))
            self.assertNotIn(b'id="product-cost-shares"',prior.read("contract.html"))
        self.assertEqual(report["default_billing_month"],"2025-03")
        actual, april, term = report["actual"][2], report["actual"][3], report["full_term"]
        self.assertEqual([(r["control"]["denominator_amount"],r["control"]["unallocated_residual"]) for r in (actual,april,term)],
                         [("225","9"),(None,None),("945","108")])
        self.assertEqual(april["control"]["control_known_subtotal"],"225")
        self.assertEqual(april["control"]["projected_control_months"],["2025-04"])
        a = {row["product"]:row for row in actual["products"]}
        t = {row["product"]:row for row in term["products"]}
        self.assertEqual((a["DEMO-DB"]["complete_amount"],a["DEMO-DB"]["share_exact"]),("205","820/9"))
        self.assertEqual((t["DEMO-DB"]["complete_amount"],t["DEMO-DB"]["share_percent"]),("756","80"))
        self.assertEqual((t["DEMO-DB"]["known_actual"],t["DEMO-DB"]["known_projected"]),("205","551"))
        self.assertEqual((a["DEMO-CREDIT"]["complete_amount"],a["DEMO-CREDIT"]["share_percent"]),("-9","-4"))
        self.assertEqual((t["DEMO-CREDIT"]["share_exact"],t["DEMO-CREDIT"]["share_percent"]),("-20/21","-0.9524"))
        self.assertEqual((t["DEMO-ZERO"]["complete_amount"],t["DEMO-ZERO"]["share_percent"]),("0","0"))
        os = t["DEMO-OS"]
        self.assertEqual((os["amount_status"], os["known_subtotal"],os["complete_amount"],os["share_status"],
                          os["unknown_amount_months"],os["not_itemized_months"]),
                         ("partial","90",None,"incomplete_product",["2025-05"],["2025-06"]))
        for visible, count in [({"DEMO-DB"},4),(set(),2)]:
            chosen = csv_bytes(report,through="2025-03",products=visible).decode("utf-8-sig")
            rows = list(csv.DictReader(StringIO(chosen)))
            self.assertEqual(len(rows),count)
            self.assertEqual([row["denominator_amount"] for row in rows if row["row_kind"]=="control"],["225","945"])
            self.assertTrue(all(not row["denominator_amount"] and not row["unallocated_residual"]
                                for row in rows if row["row_kind"]=="product"))

    def test_zero_or_missing_control_not_a_share_or_scenario_price(self):
        zero = self.tmp/"zero.csv"
        zero.write_text(BUDGET.read_text().replace("2025-01,75,75,","2025-01,75,0,"))
        actual = self.report("zero",budget=zero)["actual"][0]
        self.assertEqual((actual["control"]["denominator_amount"],actual["control"]["control_status"]),("0","complete"))
        self.assertEqual({(r["share_status"],r["share_percent"]) for r in actual["products"]},{("zero_control",None)})
        missing = self.tmp/"missing.csv"
        missing.write_text(BUDGET.read_text().replace("2025-04,75,,80,","2025-04,75,,,"))
        term = self.report("missing",budget=missing)["full_term"]
        self.assertEqual((term["control"]["control_status"],term["control"]["denominator_amount"],
                          term["control"]["control_known_subtotal"],term["control"]["missing_control_months"]),
                         ("partial",None,"865",["2025-04"]))
        db = next(r for r in term["products"] if r["product"]=="DEMO-DB")
        self.assertEqual((db["complete_amount"],db["share_status"],db["share_percent"]),("756","incomplete_control",None))

    def test_exact_stats_use_authoritative_monthly_amounts_not_rounded_ledger_total(self):
        large = "1234567890123456789012345678901234567890"
        tiny = "0.0000000000000000000000000000000000000001"
        exact_budget = self.tmp/"budget.csv"
        exact_budget.write_text(BUDGET.read_text().replace("2025-01,75,75,",f"2025-01,75,{large},").replace(
            "2025-02,75,75,",f"2025-02,75,{tiny},"))
        report = self.report("precise",budget=exact_budget)
        scope = report["actual"][2]
        control = int(large) + Fraction(tiny) + 75
        self.assertEqual(Fraction(scope["control"]["denominator_amount"]),control)
        db = next(r for r in scope["products"] if r["product"]=="DEMO-DB")
        self.assertEqual(Fraction(db["share_exact"]),20500/control)
        self.assertEqual(percentage(-20,10)["share_percent"],"-50")

    def test_strict_opt_in_validation_and_standalone_parity(self):
        config = self.tmp/"duplicate.json"
        config.write_text(CONFIG.read_text().replace('"currency": "DEMO"','"currency": "USD", "currency": "DEMO"'))
        for label, opts, diagnostic in [
            ("hidden",{"prices":False},"enable --show-prices"),
            ("missing-detail",{"detail":None},"requires --contract-product-costs"),
            ("duplicate",{"config":config},"duplicate JSON key"),
        ]:
            with self.subTest(label=label):
                result,path = self.cli(label,**opts)
                self.assertEqual(result.returncode,2,result.stderr)
                self.assertIn(diagnostic,result.stderr)
                self.assertFalse(path.exists())
        legacy, _ = self.cli("legacy",config=config,enabled=False)
        self.assertEqual(legacy.returncode,0,legacy.stderr)
        valid, path = self.cli("workbench")
        self.assertEqual(valid.returncode,0,valid.stderr)
        standalone = self.tmp/"standalone.csv"
        result = subprocess.run([sys.executable,str(ROOT/"contract.py"),str(CONFIG),str(BUDGET),"--product-costs",
                                 str(DETAIL),"--contract-product-shares","--product-shares-csv",str(standalone)],
                                capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        with ZipFile(path) as archive:
            self.assertEqual(standalone.read_bytes(),archive.read(NAME+".csv"))
            self.assertEqual(json.loads(result.stdout)["product_cost_shares"],json.loads(archive.read(NAME+".json")))


    def test_strict_source_does_not_switch_to_later_ambiguous_configuration(self):
        config = self.tmp/"contract.json"
        config.write_bytes(CONFIG.read_bytes())
        output = self.tmp/"shares.zip"
        output.write_bytes(b"prior published test sentinel")
        ordinary = model_commands.load

        def replace_config(*args,**kwargs):
            config.write_text(config.read_text().replace('"currency": "DEMO"','"currency": "USD", "currency": "DEMO"'))
            return ordinary(*args,**kwargs)

        with patch.object(model_commands,"load",side_effect=replace_config):
            with self.assertRaisesRegex(ValueError,"configuration changed while building product cost shares"):
                build([EX/"gp-control.rdw"],output,EX/"committee-model.json",mapping=EX/"committee-job-map.csv",
                      contract_config=config,budget=BUDGET,contract_product_costs=DETAIL,
                      contract_product_shares=True,show_prices=True)
        self.assertEqual(output.read_bytes(),b"prior published test sentinel")
