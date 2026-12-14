"""Verify billing-effective cost-table scenarios through the ordinary CLI and report."""
from base64 import b64decode
import csv
from io import StringIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_base_tier_pricing_demo import AT_TIER, FIRST, FLAT, NEXT, write_months
from make_demo import ebcdic
import smf70
from test_product_export_browser import run_browser_page

ROOT=Path(__file__).resolve().parent
EX=ROOT/"examples"
CONTRACT=EX/"demo-contract-cost-table-forecast.json"
BUDGET=EX/"demo-contract-cost-table-budget.csv"
REPORT="contract-cost-table-forecast"
REPLAY="contract-cost-table-replay.json"


def command(inputs,out, *, config=CONTRACT,budget=BUDGET,prices=True,products=None):
    raw,model,mapping,activity=inputs
    args=[sys.executable,str(ROOT/"cost_analyzer.py"),str(raw),"--model",str(model),"--map",str(mapping),
          "--activity",str(activity),"--contract",str(config),"--budget",str(budget),"--out",str(out)]
    if prices:
        args.append("--show-prices")
    if products is not None:
        args.extend(["--contract-product-costs",str(products)])
    return args


def run(inputs,out,**kw):
    subprocess.run(command(inputs,out,**kw),check=True,capture_output=True)


def overlay(archive):
    return {row["billing_month"]:row for row in json.loads(archive.read(REPORT+".json"))["months"]}


def configured(path, changes=None):
    config=json.loads(CONTRACT.read_text())
    if changes is not None:
        changes(config)
    path.write_text(json.dumps(config))
    return path


class ContractCostTableForecastTests(unittest.TestCase):
    def test_billing_event_overlay_and_submitted_ledger_stays_byte_identical(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            legacy,with_plan=root/"legacy.zip",root/"overlay.zip"
            plain=configured(root/"plain.json",lambda cfg:cfg.pop("cost_table_forecast"))
            product_config=root/"products.csv"
            product_config.write_text("billing_month,product,currency,charge_source,amount\n2024-05,Operator line,DEMO,projected,7\n")
            run(inputs,legacy,config=plain,products=product_config)
            run(inputs,with_plan,products=product_config)
            with ZipFile(legacy) as base,ZipFile(with_plan) as new:
                self.assertEqual(set(new.namelist())-set(base.namelist()),{REPLAY,REPORT+".csv",REPORT+".json"})
                for name in set(base.namelist())-{"contract.html","input-digests.json"}:
                    self.assertEqual(base.read(name),new.read(name),name)
                rows=overlay(new)
                self.assertIn(b'Cost-table forecast scenario',new.read("contract.html"))
                original=json.loads(new.read("contract-product-costs.json"))["months"][2]
                self.assertEqual((original["control_total"],original["unallocated_residual"]),("80","73"))
                csv_rows=list(csv.DictReader(StringIO(new.read(REPORT+".csv").decode("utf-8-sig"))))
            april,may,june,july,aug,sep=[rows[f"2024-{month:02}"] for month in range(4,10)]
            self.assertEqual((april["mapped_usage_month"],april["selected_cost_table"],april["modeled_projected_charge"]),
                             ("2024-01",FIRST,"120"))
            self.assertEqual(april["scopes"][0]["peak_hours"],["2024-02-01T23:00:00"])
            self.assertEqual((may["mapped_usage_month"],may["selected_cost_table"],may["effective_event_billing_month"],
                              may["supplied_projected_charge"],may["modeled_projected_charge"],may["effective_cumulative_charge"]),
                             ("2024-02",NEXT,"2024-05","80","139.25","334.25"))
            self.assertEqual((june["forecast_status"],june["effective_charge"],june["modeled_projected_charge"]),
                             ("actual_protected","0",None))
            self.assertEqual(may["prior_table_preview"], {"cost_table":FIRST,"modeled_projected_charge":"123"})
            self.assertIsNone(june["prior_table_preview"]["modeled_projected_charge"])
            self.assertIn("4.25/MSU",may["scopes"][0]["tariff_basis"])
            self.assertEqual(july["effective_charge"],"88")
            self.assertEqual((aug["forecast_status"],aug["effective_charge"]),("unmapped_billing_month",None))
            self.assertEqual((sep["effective_charge"],sep["effective_cumulative_charge"]),("90",None))
            self.assertTrue(any(r["row_kind"]=="scope" and r["modeled_scope_charge"]=="139.25" and
                                r["selected_cost_table"]==NEXT for r in csv_rows))

    def test_delay_uses_preceding_event_without_crossing_next_change(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            out=root/"output.zip"
            def changes(cfg):
                cfg["cost_table_forecast"].update(default_cost_table=NEXT,events=[
                    dict(effective_billing_month="2024-07",cost_table=FIRST),
                    dict(effective_billing_month="2024-05",cost_table=NEXT),
                    dict(effective_billing_month="2024-04",cost_table=FIRST)])
            config=configured(root/"events.json",changes)
            run(inputs,out,config=config)
            with ZipFile(out) as archive:
                rows=overlay(archive)
                page=archive.read("contract.html")
            self.assertIn(b'value="2024-05/2024-06"',page)
            self.assertNotIn(b'value="2024-05/2024-07"',page)
            self.assertNotIn("prior_table_preview",rows["2024-04"])
            self.assertEqual(rows["2024-05"]["prior_table_preview"]["modeled_projected_charge"],"123")
            model=json.loads(inputs[1].read_text())
            del model["evaluation_cost_tables"][FIRST][AT_TIER]
            inputs[1].write_text(json.dumps(model))
            run(inputs,out,config=config)
            with ZipFile(out) as archive:
                may=overlay(archive)["2024-05"]
            self.assertEqual(may["modeled_projected_charge"],"139.25")
            self.assertIsNone(may["prior_table_preview"]["modeled_projected_charge"])

    def test_billing_change_uses_its_own_events_not_usage_effective_defaults(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            model=json.loads(inputs[1].read_text())
            model["monthly_cost_table_events"]={"2024-01":NEXT,"2024-02":FIRST}
            inputs[1].write_text(json.dumps(model))
            out=root/"output.zip"
            run(inputs,out)
            with ZipFile(out) as archive:
                rows=overlay(archive)
            self.assertEqual((rows["2024-04"]["selected_cost_table"],rows["2024-04"]["modeled_projected_charge"]),
                             (FIRST,"120"))
            self.assertEqual((rows["2024-05"]["selected_cost_table"],rows["2024-05"]["modeled_projected_charge"]),
                             (NEXT,"139.25"))

    def test_complete_zero_and_default_protection_with_exact_replay(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            model=json.loads(inputs[1].read_text())
            model["evaluation_cost_tables"][NEXT][AT_TIER]={"flat_if_active":"0.00"}
            inputs[1].write_text(json.dumps(model))
            out=root/"overlay.zip"
            run(inputs,out)
            with ZipFile(out) as archive:
                row=overlay(archive)["2024-05"]
                self.assertEqual((row["modeled_projected_charge"],row["effective_charge"],row["effective_charge_source"]),
                                 ("0","0","modeled_forecast"))
                expected={name:archive.read(name) for name in (REPLAY,REPORT+".csv",REPORT+".json")}
            replay=root/"replay.json"
            replay.write_bytes(expected[REPLAY])
            run(inputs,out,config=replay)
            with ZipFile(out) as archive:
                self.assertEqual({name:archive.read(name) for name in expected},expected)
            protect=configured(root/"protected.json", lambda cfg:cfg["cost_table_forecast"].pop("replace_supplied_projections"))
            run(inputs,out,config=protect)
            with ZipFile(out) as archive:
                row=overlay(archive)["2024-05"]
            self.assertEqual((row["forecast_status"],row["effective_charge"],row["modeled_projected_charge"]),
                             ("supplied_projection_protected","80",None))
            self.assertIsNone(row["prior_table_preview"]["modeled_projected_charge"])
            model["evaluation_cost_tables"][NEXT][AT_TIER]={"flat_if_active":"1"}
            inputs[1].write_text(json.dumps(model))
            attempt=subprocess.run(command(inputs,out,config=replay),capture_output=True)
            self.assertEqual(attempt.returncode,2)
            self.assertIn(b"requires the original model, capture, SID map, activity and billing CSV",attempt.stderr)

    def test_missing_partial_excluded_and_omitted_tariff_do_not_price(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root,gap=True)
            out=root/"output.zip"
            run(inputs,out)
            with ZipFile(out) as archive:
                rows=overlay(archive)
            may=rows["2024-05"]
            self.assertEqual((may["modeled_projected_charge"],may["effective_charge"],may["scopes"][0]["rankable_hours"]),
                             (None,"80",695))
            self.assertIsNone(may["prior_table_preview"]["modeled_projected_charge"])
            self.assertEqual(may["scopes"][0]["basis_status"],"incomplete_usage_coverage")
            for product,expected in [("EXCLUDED","fully_excluded"),("NOT-IN-NAMED-TABLE","missing_named_tariff")]:
                config=configured(root/"missing.json",lambda cfg:cfg["cost_table_forecast"].update(scopes=[{"cpc":"CPC-A","product":product}]))
                run(inputs,out,config=config)
                with ZipFile(out) as archive:
                    april=overlay(archive)["2024-04"]
                self.assertEqual((april["effective_charge"],april["scopes"][0]["basis_status"]),(None,expected))
            model=json.loads(inputs[1].read_text())
            model["billing_months"]={"2024-03":"2024-04"}
            inputs[1].write_text(json.dumps(model))
            run(inputs,out)
            with ZipFile(out) as archive:
                april=overlay(archive)["2024-04"]
            self.assertEqual((april["forecast_status"],april["effective_charge"]),("usage_outside_model",None))

    def test_exact_scope_and_ledger_sums_under_core_decimal_precision(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            model=json.loads(inputs[1].read_text())
            big="100000000000000000000000000."
            small="0."+"0"*32+"1"
            model["evaluation_cost_tables"][FIRST][AT_TIER]={"flat_if_active":big+"1"}
            model["evaluation_cost_tables"][FIRST][FLAT]={"flat_if_active":small}
            inputs[1].write_text(json.dumps(model))
            config=configured(root/"exact.json",lambda cfg:cfg["cost_table_forecast"].update(scopes=[
                {"cpc":"CPC-A","product":AT_TIER},{"cpc":"CPC-A","product":FLAT}]))
            out=root/"output.zip"
            run(inputs,out,config=config)
            with ZipFile(out) as archive:
                april=overlay(archive)["2024-04"]
            self.assertEqual(april["modeled_projected_charge"],big+"1"+"0"*31+"1")
            self.assertEqual(april["effective_cumulative_charge"],"100000000000000000000000075."+"1"+"0"*31+"1")
            self.assertEqual(april["effective_variance_to_budget"],"99999999999999999999999900."+"1"+"0"*31+"1")

    def test_ambiguous_keys_validation_and_approved_price_gate(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            out,custom=root/"output.zip",root/"custom.json"
            out.write_bytes(b"prior")
            def rejects(error, **kw):
                inspected=subprocess.run(command(inputs,out,**kw),capture_output=True)
                self.assertEqual(inspected.returncode,2)
                self.assertIn(error.encode(),inspected.stderr)
                self.assertEqual(out.read_bytes(),b"prior")
            rejects("enable --show-prices",prices=False)
            for changes,error in [
                (lambda cfg:cfg.update(currency="USD"),"same explicit currency"),
                (lambda cfg:cfg["cost_table_forecast"].update(target_billing_months=["2024-04","2024-04"]),"duplicate target"),
                (lambda cfg:cfg["cost_table_forecast"]["events"].extend(cfg["cost_table_forecast"]["events"]),"duplicate contract forecast event"),
                (lambda cfg:cfg["cost_table_forecast"]["scopes"].extend(cfg["cost_table_forecast"]["scopes"]),"duplicate CPC/product"),
                (lambda cfg:cfg["cost_table_forecast"]["events"][0].update(effective_billing_month="2026-01"),"outside the contract term"),
                (lambda cfg:cfg["cost_table_forecast"]["events"][0].update(cost_table="Model tariffs"),"exact named evaluation cost table"),
            ]:
                with self.subTest(error=error):
                    rejects(error,config=configured(custom,changes))
            base=json.loads(inputs[1].read_text())
            duplicate=dict(base,billing_months={"2024-01":"2024-04","2024-02":"2024-04"})
            inputs[1].write_text(json.dumps(duplicate))
            rejects("maps to more than one")
            text=json.dumps(base).replace('"2024-01": "2024-04"','"2024-01": "2024-03", "2024-01": "2024-04"')
            inputs[1].write_text(text)
            rejects("duplicate JSON key")
            inputs[1].write_text(json.dumps(base))
            custom.write_text(CONTRACT.read_text().replace('"currency": "DEMO"', '"currency": "USD", "currency": "DEMO"'))
            rejects("duplicate JSON key",config=custom)
            base["evaluation_cost_tables"][FIRST][AT_TIER]={"bands":[{"up_to":None,"rate":"1","discount":"90"}]}
            inputs[1].write_text(json.dumps(base))
            rejects("each tariff tier requires exactly up_to and rate")
            base["evaluation_cost_tables"][FIRST][AT_TIER]={"flat_if_active":0.1}
            inputs[1].write_text(json.dumps(base))
            rejects("use exact plain decimal strings or integers")
            off=configured(custom,lambda cfg:cfg.pop("cost_table_forecast"))
            run(inputs,out,config=off)
            solo=subprocess.run([sys.executable,str(ROOT/"contract.py"),str(CONTRACT),str(BUDGET)],capture_output=True)
            self.assertIn(b"requires captured usage evidence",solo.stderr)

    def test_affirmative_clock_and_native_machine_conflict_withholds_full_charge(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            inputs=write_months(root)
            raw,model,mapping,activity=inputs
            for fault,status in (("clock","conflicting_recorded_clocks"),("native","conflicting_native_cpc_scope")):
                source=root/f"{fault}.rdw"
                with raw.open("rb") as stream,source.open("wb") as output:
                    for data in smf70.iter_records(stream):
                        record=bytearray(data)
                        sid=record[14:18].decode("cp037").strip()
                        product=struct.unpack_from(">I",record,28)[0]
                        cpu=struct.unpack_from(">I",record,36)[0]
                        if fault=="clock":
                            record[product+88:product+96]=ebcdic("PLEX",8)
                            record[product+96:product+104]=ebcdic(sid,8)
                            struct.pack_into(">q",record,product+60,(3600 if sid=="DM02" else 7200)*1000000*4096)
                        elif sid=="DM03":
                            record[cpu+78:cpu+94]=ebcdic(f"{1:016d}",16)
                        output.write(record)
                out=root/f"{fault}.zip"
                run((source,model,mapping,activity),out)
                with ZipFile(out) as archive:
                    april=overlay(archive)["2024-04"]
                self.assertEqual((april["forecast_status"],april["modeled_projected_charge"],april["scopes"][0]["basis_status"]),
                                 ("insufficient_pricing_basis",None,status))

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_normal_contract_panel_focus_and_exact_downloads(self):
        with TemporaryDirectory() as temp:
            out=Path(temp)/"report.zip"
            run(write_months(Path(temp)),out)
            with ZipFile(out) as archive:
                summary=archive.read("summary.html").decode()
                contract=archive.read("contract.html").decode()
                expected={name:archive.read(name) for name in (REPLAY,REPORT+".csv")}
        start="""<script>document.querySelector('a[href="contract.html"]').click()</script>"""
        probe="""<script>
(async()=>{
 document.querySelector('a[href="#contract-cost-table-forecast"]').click();
 const focus=document.activeElement.id;
 const row=[...document.querySelector('[data-forecast-billing="2024-05"]').cells].map(e=>e.textContent);
 const scope=document.querySelector('details[data-forecast-scope="2024-05"]');
 scope.querySelector('summary').click();
 const scoped=scope.open && scope.textContent.includes('139.25');
 const urls=[...document.querySelectorAll('#contract-cost-table-forecast a[download]')];
 const files=await Promise.all(urls.map(async a=>[a.download,btoa(String.fromCharCode(...new Uint8Array(await(await fetch(a.href)).arrayBuffer())))]));
 await fetch('/result',{method:'POST',body:JSON.stringify({focus,row,scoped,files})});
})();
</script>"""
        result=run_browser_page(summary+start,os.environ["COST_ANALYZER_TEST_BROWSER"],{"/contract.html":contract+probe})
        self.assertEqual(result["focus"],"contract-cost-table-forecast")
        self.assertEqual(result["row"][:9],["2024-05","2024-02","Site renewal · event 2024-05","100","—","80","139.25","139.25","Modeled projection"])
        self.assertTrue(result["scoped"])
        self.assertEqual({name:b64decode(value) for name,value in result["files"]},expected)
