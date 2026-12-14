"""Exact billing history joins and price-gated ordinary Workbench exports."""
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

import contract
from cost_analyzer import build
from contract_product_changes import EFFECT_FIELDS, INPUT_FIELDS


ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
NAME = "contract-product-cost-changes"
FILES = tuple(EX / f"demo-product-cost-changes-{name}" for name in
              ("contract.json", "budget.csv", "detail.csv", "history.csv"))
CAPTURE = EX/"gp-control.rdw"
MODEL = EX/"committee-model.json"
SID_MAP = EX/"committee-job-map.csv"


class ContractProductChanges(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def cli(self, title, *, history=FILES[3], detail=FILES[2], config=FILES[0], prices=True):
        target = self.tmp / (title + ".zip")
        args = [sys.executable, str(ROOT/"cost_analyzer.py"), str(CAPTURE), "--model", str(MODEL),
                "--map", str(SID_MAP), "--contract", str(config), "--budget", str(FILES[1]), "--out", str(target)]
        if detail:
            args += ["--contract-product-costs", str(detail)]
        if history:
            args += ["--contract-product-history", str(history)]
        if prices:
            args += ["--show-prices"]
        return subprocess.run(args,capture_output=True,text=True), target

    def test_cli_signed_changes_projection_fixed_offsets_cpc_and_legacy_reports(self):
        plain, original = self.cli("plain",history=None)
        checked, priced = self.cli("checked")
        self.assertEqual(plain.returncode,0,plain.stderr)
        self.assertEqual(checked.returncode,0,checked.stderr)
        with ZipFile(original) as before, ZipFile(priced) as after:
            self.assertEqual(set(after.namelist()) - set(before.namelist()),{NAME+".json",NAME+".csv"})
            for filename in set(before.namelist()) - {"contract.html","input-digests.json"}:
                self.assertEqual(before.read(filename),after.read(filename),filename)
            report = json.loads(after.read(NAME+".json"))
            csv_rows = list(csv.DictReader(StringIO(after.read(NAME+".csv").decode("utf-8-sig"))))
            self.assertIn(b'id="product-cost-changes"',after.read("contract.html"))
            self.assertNotIn(b'id="product-cost-changes"',before.read("contract.html"))
        def select(product,cpc=None,month="2026-01"):
            return [row for row in report["rows"] if (row["product"],row["cpc"],row["current"]["billing_month"]) ==
                    (product,cpc,month)]
        self.assertEqual([(row["prior"]["billing_month"],row["currency_change"],row["percentage_change"])
                          for row in select("DEMO-DB")],
                         [("2025-12","20","20"),("2025-10","40","50"),("2025-01","-30","-20")])
        self.assertEqual([(row["currency_change"],row["percentage_change"],row["percentage_status"],
                           row["prior"]["status"]) for row in select("DEMO-OS")],
                         [("15","-75","credit_prior","actual_credit"),("-5",None,"zero_prior","actual_zero"),
                          (None,None,"actual_pair_unavailable","missing_product_month")])
        a = select("DEMO-DB","CPC-A")
        self.assertEqual([(row["currency_change"],row["prior"]["status"]) for row in a],
                         [("1","actual"),(None,"unknown_actual"),(None,"projected_not_actual")])
        self.assertEqual([row["prior"]["amount"] for row in select("DEMO-DB","CPC-B")],["20",None,None])
        feb = select("DEMO-DB","CPC-A","2026-02")[0]
        self.assertEqual((feb["current"]["origin"],feb["percentage_change"],feb["percentage_change_exact"],
                          feb["percentage_precision"]),("history_csv","33.3333","100/3","rounded_to_4_places"))
        tiny = select("TINY","CPC-B")[0]
        self.assertEqual((tiny["currency_change"],tiny["percentage_change"],tiny["percentage_change_exact"]),
                         ("-1","-0.0000","-1/30000"))
        self.assertEqual(select("DEMO-DB",None,"2026-02")[0]["current"]["origin"],"both_submitted_csvs")
        self.assertTrue(all(row["currency_change"] is None and row["current"]["status"]=="projected_not_actual"
                            for row in select("DEMO-DB",None,"2026-03")))
        self.assertEqual(csv_rows[0]["prior_origin"],"history_csv")
        self.assertEqual(csv_rows[0]["prior_history_line"],"14")
        failed, created = self.cli("hidden",prices=False)
        self.assertEqual(failed.returncode,2,failed.stderr)
        self.assertFalse(created.exists())

    def test_rank_uses_exact_magnitude_and_stable_product_order(self):
        history = self.tmp / "ranking.csv"
        with history.open("w") as output:
            output.write(FILES[3].read_text())
            for name, amount in (("A", "10.00000000000000000000000000001"),
                                 ("Z", "-10.00000000000000000000000000002"),
                                 ("B", "-10"), ("UNCHANGED", "0")):
                for month, value in (("2025-12", "0"), ("2026-01", amount)):
                    output.write(f"{month},{name},DEMO,actual,{value},Demo-Site,Demo-MLC,CPC-B\n")
        process, path = self.cli("ranking", history=history)
        self.assertEqual(process.returncode, 0, process.stderr)
        with ZipFile(path) as archive:
            html = archive.read("contract.html").decode()
        data = json.loads(html.split('id="product-changes-data">', 1)[1].split("</script>", 1)[0])
        rows = [row for row in data["rows"] if row["current"]["billing_month"] == "2026-01"
                and row["cpc"] == "CPC-B" and row["window"] == "MoM"]
        self.assertEqual({r["product"]: r["rank"] for r in rows},
                         {"Z": 1, "A": 2, "B": 3, "DEMO-DB": 4, "TINY": 5, "UNCHANGED": 6})
        for row in data["rows"]:
            self.assertEqual("rank" in row, row["comparison_status"] == "compared")

    def test_configured_cpc_actuals_are_independent_of_product_totals(self):
        history = self.tmp / "extended.csv"
        history.write_text(FILES[3].read_text() + """2026-01,DEMO-OS,DEMO,actual,-0.125,Demo-Site,Demo-MLC,CPC-A
2026-01,DEMO-OS,DEMO,actual,0,Demo-Site,Demo-MLC,CPC-B
2026-02,DEMO-OS,DEMO,actual,0,Demo-Site,Demo-MLC,CPC-A
2026-02,DEMO-OS,DEMO,actual,1,Demo-Site,Demo-MLC,CPC-B
2026-02,DEMO-DB,DEMO,projected,30,Demo-Site,Demo-MLC,CPC-B
2026-03,DEMO-DB,DEMO,actual,,Demo-Site,Demo-MLC,CPC-A
2026-03,DEMO-DB,DEMO,actual,0,Demo-Site,Demo-MLC,CPC-B
""")

        def comparisons(title, config):
            result, path = self.cli(title, history=history, config=config)
            self.assertEqual(result.returncode, 0, result.stderr)
            with ZipFile(path) as archive:
                rows = json.loads(archive.read(NAME+".json"))["cpc_comparisons"]
            return {(month, row["product"]): (row["billed_actual"], row["known_cpc_count"],
                                             row["known_cpc_subtotal"], row["difference"])
                    for month, products in rows.items() for row in products}

        checked = comparisons("checked", FILES[0])
        self.assertEqual(checked["2026-01", "DEMO-DB"], ("120", 2, "33", "87"))
        self.assertEqual(checked["2026-01", "DEMO-OS"], ("-5", 2, "-0.125", "-4.875"))
        self.assertEqual(checked["2026-02", "DEMO-OS"], (None, 2, "1", None))
        self.assertEqual(checked["2026-02", "DEMO-DB"], ("140", 1, "4", None))
        self.assertEqual(checked["2026-03", "DEMO-DB"], (None, 1, "0", None))
        self.assertEqual(checked["2026-04", "DEMO-DB"], (None, 0, None, None))
        config = json.loads(FILES[0].read_text())
        config["product_cost_changes"]["cpcs"].append("CPC-C")
        extended = self.tmp / "extended.json"
        extended.write_text(json.dumps(config))
        self.assertEqual(comparisons("missing", extended)["2026-01", "DEMO-DB"], ("120", 2, "33", None))

    def test_scope_and_source_collisions_are_atomic(self):
        plain = FILES[3].read_text()
        new = self.tmp/"bad-history.csv"
        for label, row, expected in (
            ("duplicate","2025-01,DEMO-DB,DEMO,actual,150,Demo-Site,Demo-MLC,","duplicate scope"),
            ("wrong_site","2025-01,P,DEMO,actual,1,demo-Site,Demo-MLC,","scope exactly"),
            ("wrong_contract","2025-01,P,DEMO,actual,1,Demo-Site,Another,","scope exactly"),
            ("wrong_currency","2025-01,P,USD,actual,1,Demo-Site,Demo-MLC,","scope exactly"),
            ("wrong_cpc","2025-01,P,DEMO,actual,1,Demo-Site,Demo-MLC,cpc-a","unknown billed CPC"),
            ("wrong_date","2025-1,P,DEMO,actual,1,Demo-Site,Demo-MLC,","invalid billing month"),
            ("future","2027-01,P,DEMO,actual,1,Demo-Site,Demo-MLC,","later than the current term"),
            ("wrong_phase","2026-03,P,DEMO,actual,1,Demo-Site,Demo-MLC,","contradicts the projected contract control"),
            ("overlap","2026-01,DEMO-DB,DEMO,actual,121,Demo-Site,Demo-MLC,","conflicting history and contract product charge"),
            ("incomplete","2025-01,P,DEMO,actual,1,Demo-Site,Demo-MLC","incomplete or ambiguous row"),
        ):
            with self.subTest(label=label):
                new.write_text(plain+row+"\n")
                failure, target = self.cli(label,history=new)
                self.assertEqual(failure.returncode,2,failure.stderr)
                self.assertIn(expected,failure.stderr)
                self.assertFalse(target.exists())
        duplicate = self.tmp/"descriptor.json"
        duplicate.write_text(FILES[0].read_text().replace('"site_id": "Demo-Site",',
            '"site_id": "Other", "site_id": "Demo-Site",'))
        failure, path = self.cli("duplicate descriptor",config=duplicate)
        self.assertEqual(failure.returncode,2,failure.stderr)
        self.assertIn("duplicate JSON key",failure.stderr)
        self.assertFalse(path.exists())

    def test_history_only_current_term_and_budget_mutation(self):
        ok, output = self.cli("history",detail=None)
        self.assertEqual(ok.returncode,0,ok.stderr)
        with ZipFile(output) as archive:
            report = json.loads(archive.read(NAME+".json"))
        row = next(row for row in report["rows"] if row["cpc"] is None and row["product"] == "DEMO-DB"
                   and row["current"]["billing_month"] == "2026-02" and row["window"] == "QoQ")
        self.assertEqual((row["currency_change"],row["current"]["origin"],row["prior"]["billing_month"]),
                         ("47","history_csv","2025-11"))
        budget = self.tmp/"budget.csv"
        budget.write_bytes(FILES[1].read_bytes())
        original_evaluate = contract.evaluate
        def swapped(*args,**kw):
            budget.write_text(budget.read_text().replace("2026-01,150,115","2026-01,151,115"))
            return original_evaluate(*args,**kw)
        path = self.tmp/"rejected.zip"
        with patch.object(contract,"evaluate",side_effect=swapped):
            with self.assertRaisesRegex(ValueError,"billing CSV changed"):
                build([CAPTURE],path,MODEL,mapping=SID_MAP,show_prices=True,contract_config=FILES[0],
                      budget=budget,contract_product_history=FILES[3])
        self.assertFalse(path.exists())

    def test_standalone_and_normal_cli_outputs_agree_even_with_empty_extension(self):
        normal, path = self.cli("report")
        self.assertEqual(normal.returncode,0,normal.stderr)
        standalone = self.tmp/"standalone.csv"
        process = subprocess.run([sys.executable,str(ROOT/"contract.py"),str(FILES[0]),str(FILES[1]),
            "--product-costs",str(FILES[2]),"--contract-product-history",str(FILES[3]),
            "--product-changes-csv",str(standalone)],capture_output=True,text=True)
        self.assertEqual(process.returncode,0,process.stderr)
        with ZipFile(path) as archive:
            self.assertEqual(standalone.read_bytes(),archive.read(NAME+".csv"))
            self.assertEqual(json.loads(process.stdout)["product_cost_changes"],json.loads(archive.read(NAME+".json")))
        empty = self.tmp/"empty.csv"
        empty.write_text(",".join(INPUT_FIELDS)+"\n")
        allowed, path = self.cli("empty history",history=empty)
        self.assertEqual(allowed.returncode,0,allowed.stderr)
        self.assertTrue(path.exists())
        blocked, path = self.cli("no charge inputs",history=empty,detail=None)
        self.assertEqual(blocked.returncode,2,blocked.stderr)
        self.assertFalse(path.exists())


class ProductUsageExplanation(unittest.TestCase):
    def setUp(self):
        from examples.make_base_tier_pricing_demo import write_months
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.capture, self.config, self.mapping, self.activity = write_months(self.root)
        self.model = json.loads(self.config.read_text())
        self.history = self.root / 'history.csv'
        self.source = (EX/'demo-product-usage-history.csv').read_text()
        self.target = self.root / 'report.zip'

    def report(self, *, prices=True, history=None):
        self.history.write_text(history or self.source)
        self.config.write_text(json.dumps(self.model))
        build([self.capture], self.target, self.config, self.mapping, self.activity, show_prices=prices,
              contract_config=EX/'demo-product-usage-contract.json', budget=EX/'demo-product-usage-budget.csv',
              contract_product_history=self.history)
        with ZipFile(self.target) as archive:
            rows = json.loads(archive.read(NAME+'.json'))['rows']
            self.csv = list(csv.DictReader(StringIO(archive.read(NAME+'.csv').decode('utf-8-sig'))))
        return next(row for row in rows if row['window']=='MoM' and row['current']['billing_month']=='2024-05')

    def test_single_mapped_actual(self):
        header, _, may = self.source.splitlines()
        for amount, expected in [('139.25','0'), ('140','0.75'), ('0','-139.25'),
                                 ('139.249999999999999999999999999999','-0.000000000000000000000000000001')]:
            with self.subTest(amount=amount):
                row = self.report(history=header+'\n'+may.replace('139.25',amount))
                check = row['tariff_check']
                self.assertEqual((check['usage_month'], check['peak_msu'], check['cost_table'],
                                  check['modeled_charge'], check['actual_minus_model']),
                                 ('2024-02', '11', 'Site renewal', '139.25', expected))
                self.assertIsNone(row['currency_change'])
                self.assertNotIn('explanation',row)
                self.assertEqual([(r['current_basis_modeled_charge'],r['current_actual_minus_model'])
                                  for r in self.csv if r['current_actual_minus_model']], [('139.25',expected)]*3)

    def test_single_charge_withheld(self):
        header, _, may = self.source.splitlines()
        history = header+'\n'+may
        for charge in ('projected,140','actual,'):
            self.assertNotIn('tariff_check',self.report(history=history.replace('actual,139.25',charge)))
            self.assertFalse(any(r['current_actual_minus_model'] for r in self.csv))

        def unavailable(status):
            check = self.report(history=history)['tariff_check']
            self.assertEqual(check['status'],status)
            self.assertNotIn('actual_minus_model',check)
            self.assertFalse(any(r['current_actual_minus_model'] for r in self.csv))

        self.model['currency'] = 'USD'
        unavailable('model_currency_mismatch')
        self.model['currency'] = 'DEMO'
        self.model['monthly_cost_table_events'] = {'2024-03':'Site scenario', '2024-04':'Site renewal'}
        unavailable('no_usage_effective_named_table')
        del self.model['billing_months']['2024-02']
        unavailable('billing_month_not_mapped')

    def assert_no_split(self, change):
        for field in EFFECT_FIELDS:
            self.assertNotIn(field, change)
            self.assertFalse(any(r[field] for r in self.csv), field)

    def test_both_orders_require_exact_reconciliation(self):
        with self.assertRaisesRegex(ValueError, 'enable --show-prices'):
            self.report(prices=False)
        self.assertFalse(self.target.exists())
        row = self.report()
        x = row['explanation']
        self.assertEqual((x['prior']['usage_month'], x['prior']['peak_msu'], x['prior']['modeled_charge']),
                         ('2024-01', '10', '120'))
        self.assertEqual((x['current']['usage_month'], x['current']['peak_msu'], x['current']['modeled_charge']),
                         ('2024-02', '11', '139.25'))
        self.assertEqual((x['current_at_prior_tariff'], x['quantity_effect'], x['tariff_effect'], row['currency_change']),
                         ('123', '3', '16.25', '19.25'))
        self.assertEqual((x['prior_at_current_tariff'], x['tariff_first_tariff_effect'],
                          x['tariff_first_quantity_effect']), ('135.00', '15', '4.25'))
        self.assertEqual([tuple(r[k] for k in EFFECT_FIELDS) for r in self.csv if r['quantity_effect']],
                         [('123','3','16.25','135.00','15','4.25')])
        for side, value in (('prior','120'), ('current','139.25')):
            history = self.source.replace(','+value+',', ','+value+'1,')
            result = self.report(history=history)['explanation']
            self.assertEqual(result[side]['status'], 'actual_charge_mismatch')
            self.assert_no_split(result)
        self.assertNotIn('explanation', self.report(history=self.source.replace('actual,120','projected,120')))

    def test_both_orders_preserve_small_decimal_changes(self):
        tail = '0'*29+'1'
        self.model['evaluation_cost_tables']['Site renewal']['AT-TIER']['base_if_active'] = '90.'+tail
        row = self.report(history=self.source.replace('139.25', '119.25'+tail[2:]))
        x = row['explanation']
        self.assertEqual(x['prior_at_current_tariff'], '115.'+tail)
        self.assertEqual(x['tariff_first_tariff_effect'], '-4.'+'9'*30)
        self.assertEqual(x['tariff_first_quantity_effect'], '4.25')
        for prefix in ('', 'tariff_first_'):
            self.assertEqual(Fraction(x[prefix+'tariff_effect']) + Fraction(x[prefix+'quantity_effect']),
                             Fraction(row['currency_change']))

    def test_missing_tariff_preserves_change_only(self):
        del self.model['evaluation_cost_tables']['Site renewal']['AT-TIER']
        row = self.report()
        self.assertEqual(row['currency_change'], '19.25')
        self.assertEqual(row['explanation']['current']['status'], 'missing_named_tariff')
        self.assert_no_split(row['explanation'])

    def test_mapping_currency_and_scope(self):
        self.model['currency'] = 'USD'
        self.assertEqual(self.report()['explanation'], {'status':'model_currency_mismatch'})
        self.model['currency'] = 'DEMO'
        self.model['billing_months']['2024-02'] = '2024-04'
        with self.assertRaisesRegex(ValueError, 'more than one usage month'):
            self.report()
        del self.model['billing_months']['2024-02']
        result = self.report()['explanation']
        self.assertEqual(result['current']['status'], 'billing_month_not_mapped')
        self.assert_no_split(result)
        with self.assertRaisesRegex(ValueError, 'distinct billed'):
            self.report(history=self.source.replace('AT-TIER','ABOVE-TIER'))

    def test_missing_hour_and_cleared_price(self):
        from examples.make_base_tier_pricing_demo import write_months
        tariff = self.model['evaluation_cost_tables']['Site renewal']['AT-TIER']
        tariff['base_if_active'] = None
        self.assertEqual(self.report()['explanation']['current']['status'], 'tariff_cleared')
        tariff['base_if_active'] = '110'
        write_months(self.root, gap=True)
        row = self.report()
        self.assertEqual(row['currency_change'], '19.25')
        self.assertEqual(row['explanation']['current']['status'], 'incomplete_usage_coverage')
        self.assertNotIn('actual_minus_model', row['tariff_check'])
        self.assert_no_split(row['explanation'])

    def test_changed_native_identity_across_complete_months(self):
        import struct
        import smf70
        from make_demo import ebcdic
        shifted = self.root/'shifted.rdw'
        with self.capture.open('rb') as source, shifted.open('wb') as output:
            for i, data in enumerate(smf70.iter_records(source)):
                record = bytearray(data)
                if i >= 744*3 and record[14:18].decode('cp037') in ('DM01','DM02'):
                    cpu = struct.unpack_from('>I', record, 36)[0]
                    record[cpu+78:cpu+94] = ebcdic(f'{9:016d}', 16)
                output.write(record)
        self.capture = shifted
        x = self.report()['explanation']
        self.assertEqual(x['status'], 'conflicting_native_identity')
        self.assert_no_split(x)
