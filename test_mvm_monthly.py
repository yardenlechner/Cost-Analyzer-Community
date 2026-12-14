"""Modeled MVM family union, version attribution, coverage and monthly browser scope."""
import csv
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from zipfile import ZipFile

import analyze
from cost_analyzer import build
import monthly
import mvm
from test_product_export_browser import run_browser_page

EX = Path(__file__).resolve().parent / "examples"
CONFIG = EX / "mvm-model.json"
REG = "DEMO-REGISTERED"
DECL = "DEMO-DECLARED"
FAMILY = "DEMO FAMILY"


def modeled():
    return json.loads(CONFIG.read_text())


def archive(root, config, show_prices=False, **options):
    path = root / "model.json"
    path.write_text(json.dumps(config))
    out = root / "report.zip"
    build([EX/"synthetic70.rdw", EX/"evidence89.rdw"], out, path, EX/"synthetic70-map.csv",
          show_prices=show_prices, **options)
    return ZipFile(out)


def mvm_rows(archive):
    report = json.loads(archive.read("mvm-monthly.json"))
    return {(month["usage"], row["cpc"], row["version"]): row
            for month in report["months"] for row in month["rows"]}


def document(archive):
    html = archive.read("summary.html").decode()
    payload = re.search(r'<script id="report" type="application/json">(.*?)</script>', html, re.S)
    return html, json.loads(payload[1])


class ModeledMvmTests(unittest.TestCase):
    def test_binary_fixture_shares_a_writer_once_and_preserves_scope(self):
        with tempfile.TemporaryDirectory() as temp, archive(Path(temp), modeled()) as report:
            rows = mvm_rows(report)
            html, data = document(report)
        self.assertEqual(set(rows), {("2025-01", "CPC-A", v) for v in (None, REG, DECL)})
        family, registered, declared = (rows["2025-01", "CPC-A", version] for version in (None, REG, DECL))
        self.assertEqual(family["levels"], [["155", ["2025-01-10T10:00:00"]], ["145", ["2025-01-10T11:00:00"]]])
        hour = 2
        self.assertEqual([r["hours"][hour]["msu"] for r in (family, registered, declared)], ["155", "155", "100"])
        self.assertEqual(family["hours"][hour]["lpars"], {"DEMOA1": "100", "DEMOA2": "55"})
        self.assertEqual(declared["hours"][hour]["lpars"], {"DEMOA1": "100"})
        self.assertEqual((family["rankable"], family["expected"], family["outside_model"]), (4, 744, 740))
        self.assertNotIn("hours", data["mvm"]["months"][0]["rows"][0])
        self.assertIn('id="mvmPanel"', html)

    def test_exclude89_is_per_version_before_union(self):
        model = modeled()
        model["exclude89"] = [
            {"cpc":"CPC-A","start":"2025-01-10T09:00","resume":"2025-01-10T10:00"},
            {"cpc":"CPC-A","start":"2025-01-10T10:00","resume":"2025-01-10T11:00",
             "products":[REG],"lpars":["DEMOA2"]},
            {"cpc":"CPC-A","start":"2025-01-10T11:00","resume":"2025-01-10T12:00",
             "products":[DECL],"lpars":["DEMOA1"]},
        ]
        with tempfile.TemporaryDirectory() as temp, archive(Path(temp), model) as report:
            rows = mvm_rows(report)
        family, registered, declared = (rows["2025-01", "CPC-A", version] for version in (None, REG, DECL))
        self.assertEqual([(r["hours"][1]["status"],r["hours"][1]["msu"]) for r in (family, registered, declared)],
                         [("excluded",None)]*3)
        self.assertEqual([r["hours"][2]["msu"] for r in (family, registered, declared)], ["100","100","100"])
        self.assertEqual(family["hours"][2]["lpars"], {"DEMOA1":"100"})
        self.assertEqual((family["hours"][3]["msu"], declared["hours"][3]["status"]), ("145","excluded"))
        self.assertEqual(family["counts"]["excluded"], 1)
        self.assertEqual(declared["counts"]["excluded"], 2)
        self.assertEqual(family["levels"], [["145", ["2025-01-10T11:00:00"]], ["100", ["2025-01-10T10:00:00"]]])

    def test_imported_exclude89_matches_inline_version_scope_without_hiding_shared_lpar(self):
        model = json.loads((EX/"exclude89-command-model.json").read_text())
        model["mvm"] = modeled()["mvm"]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with archive(root, model, exclude89_commands=EX/"exclude89-commands.txt") as report:
                imported = mvm_rows(report)
                self.assertIn("exclude89-commands.txt",report.namelist())
            model["exclude89"] = [{"cpc":"CPC-A","lpars":["DEMOA1"],"products":[REG],
                                     "start":"2025-01-10T10:00","resume":"2025-01-10T11:00"}]
            with archive(root, model) as report:
                self.assertEqual(mvm_rows(report),imported)
        family, registered, declared = (imported["2025-01", "CPC-A", v] for v in (None, REG, DECL))
        self.assertEqual([r["hours"][2]["msu"] for r in (family, registered, declared)], ["155","55","100"])
        self.assertEqual(family["hours"][2]["lpars"], {"DEMOA1":"100", "DEMOA2":"55"})

    def test_inactive_zero_unknown_and_missing_capacity_are_distinct(self):
        model = modeled()
        model["mvm"]["cpc_months"] = {"CPC-B":["2025-01"]}
        model["end"] = "2025-01-10T13:00"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with archive(root, model) as report:
                known = mvm_rows(report)
            model["registration_extract_complete"] = False
            with archive(root, model) as report:
                uncertain = mvm_rows(report)
        family = known["2025-01", "CPC-B", None]
        self.assertEqual([(r["status"], r["msu"]) for r in family["hours"]],
                         [("active","85"),("active","76"),("inactive","0"),("inactive","0"),("missing_capacity",None)])
        self.assertEqual(known["2025-01", "CPC-B", DECL]["levels"],
                         [["0", [f"2025-01-10T{i:02d}:00:00" for i in range(8,12)]]])
        undecidable = uncertain["2025-01", "CPC-B", None]
        self.assertEqual([(r["status"], r["msu"]) for r in undecidable["hours"][2:]],
                         [("unknown_activity",None),("unknown_activity",None),("missing_capacity",None)])
        self.assertEqual(uncertain["2025-01", "CPC-B", DECL]["counts"]["unknown_activity"], 4)

    def test_absent_feature_changes_neither_existing_rows_nor_opt_in_schema(self):
        config = json.loads((EX/"evidence-model.json").read_text())
        with tempfile.TemporaryDirectory() as temp, archive(Path(temp), config) as report:
            html, data = document(report)
            self.assertNotIn("mvm-monthly.json", report.namelist())
        self.assertNotIn('id="mvmPanel"', html)
        self.assertNotIn("mvm", data)
        self.assertTrue(all("mvm_version" not in r for month in data["monthly"] for r in month["rows"]))
        self.assertIsNone(mvm.build({}, config))

    def test_version_ids_and_cpc_months_must_be_explicit(self):
        errors = [
            ({"families":{FAMILY:[REG,"NOT-IN-MODEL"]}}, "configured version products"),
            ({"families":{FAMILY:[REG,REG]}}, "must occur once"),
            ({"families":{FAMILY:[REG,DECL],"another":[REG,DECL]}}, "must occur once"),
            ({"cpc_months":{"MISSING":["2025-01"]}}, "configured CPC"),
            ({"cpc_months":{"CPC-A":["2025-13"]}}, "YYYY-MM"),
            ({"cpc_months":{"CPC-A":["2025-01","2025-01"]}}, "duplicate usage"),
            ({"tariff":10}, "requires families and cpc_months"),
        ]
        for update, message in errors:
            with self.subTest(update=update):
                config = modeled()
                config["mvm"].update(update)
                with self.assertRaisesRegex(ValueError, message):
                    mvm.Scope(config)

    def test_one_registration_cannot_activate_two_named_versions(self):
        config = modeled()
        config["products"][DECL]["activity"] = {
            "type":"registration89", "owner":"DEMO", "product_ids":["DM000001"], "accepted_flags":["00"]
        }
        with self.assertRaisesRegex(ValueError, "must not activate two versions"):
            mvm.Scope(config)
        config["products"][DECL]["activity"]["accepted_flags"] = ["01"]
        self.assertTrue(mvm.Scope(config).applies("CPC-A","2025-01"))

    def test_calendar_boundary_includes_the_first_day_of_the_selected_month(self):
        hours = []
        for hour, value in [("2025-01-31T23:00:00",100),("2025-02-01T00:00:00",10)]:
            hours.append(dict(cpc="CPC-A", hour=hour, complete=True, lpar_means={"DEMOA1":value},
                              product_means={REG:value, DECL:value},
                              active_product_lpars={REG:["DEMOA1"],DECL:["DEMOA1"]}))
        model = modeled()
        model["mvm"]["cpc_months"]["CPC-A"] = ["2025-02"]
        report = mvm.build({"hours":hours},model)
        self.assertIn("first day inclusive", report["clock_basis"])
        [feb] = report["months"]
        self.assertEqual(feb["usage"],"2025-02")
        family = feb["rows"][0]
        self.assertEqual(family["levels"], [["10", ["2025-02-01T00:00:00"]]])
        self.assertEqual((family["expected"],family["outside_model"]), (672,671))

    def test_normal_priced_archive_withholds_impacted_overview_and_group_charges(self):
        config = modeled()
        config["products"][DECL]["flat_if_active"] = "444"
        config["aggregate_groups"] = json.loads((EX/"evidence-model.json").read_text())["aggregate_groups"]
        with tempfile.TemporaryDirectory() as temp, archive(Path(temp), config, show_prices=True) as report:
            capacity = json.loads(report.read("capacity.json"))
            _, html_data = document(report)
        priced = {(r["cpc"],r["product"]):r for r in capacity["peaks"] if r["product"]}
        self.assertIsNone(priced["CPC-A",REG]["estimated_period_peak_charge"])
        self.assertTrue(priced["CPC-A",REG]["mvm_price_withheld"])
        self.assertIsNone(priced["CPC-A",DECL]["estimated_period_peak_charge"])
        self.assertEqual(priced["CPC-B",REG]["estimated_period_peak_charge"],"85")
        [group] = capacity["group_peaks"]
        self.assertEqual(group["observed_peak_msu"],"161")
        for key in ("estimated_period_peak_charge","cost_delta_if_peak_increases_one_msu",
                    "savings_if_peak_decreases_one_msu"):
            self.assertIsNone(group[key])
        [displayed] = html_data["groups"]
        self.assertTrue(displayed["mvm_price_withheld"])
        self.assertIsNone(displayed["charge"])
        html_prices = {(r["cpc"],r["product"]):r for r in html_data["peaks"] if r["product"]}
        self.assertTrue(html_prices["CPC-A",DECL]["mvm_price_withheld"])
        self.assertIsNone(html_prices["CPC-A",DECL]["charge"])
        self.assertEqual(html_prices["CPC-B",REG]["charge"],"85")

    def test_independent_peaks_tie_and_nonoverlapping_version_members_combine(self):
        intervals, activity = ["cpc,lpar,timestamp,r4ha"], ["cpc,lpar,hour,product,active"]
        for offset, (a, b, v1, v2) in enumerate([(40,20,1,1),(25,35,1,1),(99,50,0,1),(50,99,1,0)]):
            hour = f"2025-01-01T0{offset}:00"
            intervals.extend([f"C,A,{hour},{a}", f"C,B,{hour},{b}"])
            activity.extend([f"C,A,{hour},V1,{v1}", f"C,B,{hour},V1,0", f"C,A,{hour},V2,0", f"C,B,{hour},V2,{v2}"])
        config = dict(start="2025-01-01T00:00", end="2025-01-01T04:00", interval_minutes=60,
                      cpcs={"C":["A","B"]}, products={"V1":{},"V2":{}},
                      mvm={"families":{FAMILY:["V1","V2"]},"cpc_months":{"C":["2025-01"]}})
        with tempfile.TemporaryDirectory() as temp:
            measurements, presence = Path(temp)/"i.csv", Path(temp)/"a.csv"
            measurements.write_text("\n".join(intervals))
            presence.write_text("\n".join(activity))
            analysis = analyze.run(measurements,config,presence,include_job_scope=True)
        family, v1, v2 = mvm.build(analysis,config)["months"][0]["rows"]
        self.assertEqual(family["levels"], [["60", ["2025-01-01T00:00:00","2025-01-01T01:00:00"]],
                                            ["50", ["2025-01-01T02:00:00","2025-01-01T03:00:00"]]])
        self.assertEqual([row["levels"][0][0] for row in (v1,v2)], ["50","50"])
        self.assertEqual(family["hours"][0]["lpars"], {"A":"40","B":"20"})

    def test_price_suppression_applies_only_to_explicit_month_and_cpc(self):
        periods = [("2025-01-01","2025-02-01"),("2025-02-01","2025-03-01")]
        hours = []
        for start, end in periods:
            time, end = datetime.fromisoformat(start), datetime.fromisoformat(end)
            while time < end:
                for cpc in ("ON","OFF"):
                    hours.append(dict(cpc=cpc, hour=time.isoformat(), complete=True,
                                      lpar_means={"L":10}, product_means={"V1":10,"V2":10},
                                      active_product_lpars={"V1":["L"],"V2":["L"]}))
                time += timedelta(hours=1)
        price = {"flat_if_active":"12"}
        config = dict(cpcs={"ON":["L"],"OFF":["L"]}, currency="DEMO", products={"V1":price,"V2":price},
                      mvm={"families":{FAMILY:["V1","V2"]},"cpc_months":{"ON":["2025-01"]}})
        results = monthly.build({"hours":hours},config,include_prices=True)
        lookup = {(month["usage"], row["cpc"], row["product"]):row
                  for month in results for row in month["rows"] if row["product"]}
        self.assertEqual(lookup["2025-01","ON","V1"]["mvm_version"], True)
        self.assertNotIn("charge",lookup["2025-01","ON","V1"])
        self.assertEqual(lookup["2025-02","ON","V1"]["charge"],"12")
        self.assertEqual(lookup["2025-01","OFF","V1"]["charge"],"12")

        config["mvm"]["cpc_months"]["ON"].append("2025-02")
        config["mvm"]["version_months"] = {FAMILY:{"2025-01":["V1","V2"], "2025-02":["V2"]}}
        _, feb = monthly.build({"hours":hours},config,include_prices=True)
        on = {row["product"]: row for row in feb["rows"] if row["cpc"] == "ON"}
        self.assertEqual(on["V1"]["charge"], "12")
        self.assertNotIn("mvm_version", on["V1"])
        self.assertTrue(on["V2"]["mvm_version"])
        self.assertNotIn("charge", on["V2"])

    @unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_normal_monthly_scope_filters_mvm_rows_and_csv(self):
        config = modeled()
        config["end"] = "2025-02-01T01:00"
        config["mvm"]["cpc_months"]["CPC-B"] = ["2025-02"]
        with tempfile.TemporaryDirectory() as temp, archive(Path(temp), config, show_prices=True) as report:
            page, _ = document(report)
        probe = """<script>
        const setScope = (action, expected) => new Promise((resolve, reject) => {
          function changed(event) {
            if (new URL(event.newURL).hash === expected) {
              clearTimeout(timer); removeEventListener('hashchange', changed); resolve();
            }
          }
          const timer = setTimeout(()=>reject(new Error('Unexpected scope: '+location.hash)), 4000);
          addEventListener('hashchange',changed);
          action();
        });
        const ship = payload => navigator.sendBeacon('/result', JSON.stringify(payload));
        (async () => {
          const rows = () => Array.from(document.querySelectorAll('#mvmReport tbody tr'),
            row => Array.from(row.cells, cell => cell.textContent));
          const isDisabled = () => document.getElementById('mvmCsv').disabled;
          const scope = () => document.getElementById('mvmScope').textContent;
          const makeBlob = Blob, parts = new WeakMap(), urls = new Map(), actualURL = URL.createObjectURL.bind(URL);
          window.Blob = class extends makeBlob {
            constructor(source, options) {super(source, options); parts.set(this, source);}
          };
          URL.createObjectURL=blob=>{const url=actualURL(blob);urls.set(url,blob);return url;};
          let download;
          HTMLAnchorElement.prototype.click=function(){download={file:this.download,text:parts.get(urls.get(this.href)).join('')};};
          await setScope(()=>document.querySelector('[data-view="monthly"]').click(),'#monthly');
          const january = rows(), janScope = scope(), priceNotice = !document.getElementById('mvmPriceNote').hidden;
          document.getElementById('mvmCsv').click();
          const csvJan = download;
          await setScope(()=>document.querySelector('#monthCpcs input[value="CPC-A"]').click(),'#monthly?usage=2025-01&cpc=CPC-B');
          const janOther = [rows(),isDisabled(),scope()];
          await setScope(()=>{
            const month = document.getElementById('usageMonth'); month.value='2025-02'; month.onchange();
          },'#monthly?usage=2025-02&cpc=CPC-B');
          const february = rows(), febScope = scope();
          document.getElementById('mvmCsv').click();
          ship({january,janScope,priceNotice,csvJan,janOther,february,febScope,csvFeb:download});
        })().catch(error=>ship({error:String(error)}));
        </script>"""
        result = run_browser_page(page+probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("january",result,result)
        self.assertEqual(result["janScope"],"Site-local calendar usage month 2025-01 · CPCs: CPC-A")
        self.assertEqual(result["febScope"],"Site-local calendar usage month 2025-02 · CPCs: CPC-B")
        self.assertEqual([r[:5] for r in result["january"]], [
            ["CPC-A",FAMILY,"Family total","—","155 [1]"],
            ["CPC-A",FAMILY,"Version",REG,"155 [1]"],
            ["CPC-A",FAMILY,"Version",DECL,"100 [1]"],
        ])
        self.assertEqual([r[0] for r in result["february"]],["CPC-B"]*3)
        self.assertTrue(all(r[4]=="—" and r[-2]=="1" for r in result["february"]))
        self.assertTrue(result["priceNotice"])
        self.assertEqual(result["janOther"][:2],[[],True])
        for key, usage, cpc in (("csvJan","2025-01","CPC-A"),("csvFeb","2025-02","CPC-B")):
            item=result[key]
            self.assertEqual(item["file"],f"mvm-summary-{usage}.csv")
            records=list(csv.DictReader(io.StringIO(item["text"].lstrip("\ufeff"))))
            self.assertEqual(len(records),3)
            self.assertEqual({r["Site-local calendar usage month"] for r in records},{usage})
            self.assertEqual({r["CPC"] for r in records},{cpc})
            self.assertNotIn("Scenario charge (DEMO)", records[0])
            self.assertNotIn("Expected period hours", records[0])
            self.assertEqual({r["Expected month hours"] for r in records}, {"744" if usage=="2025-01" else "672"})
            self.assertTrue(all(r["Clock basis"] == mvm.CLOCK_BASIS for r in records))
