"""Boundary, coverage, tariff and scope acceptance using ordinary report entry points."""
import csv
from datetime import datetime, timedelta
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_usage_period_demo import DECLARED, FAMILY, MAP, REGISTERED, write_inputs
from model_catalog import export, initialize, rebuild
import monthly
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page
from usage_period import Policy, site_hour


def by_scope(months):
    return {(month["usage"], row["cpc"], row.get("product")): row
            for month in months for row in month["rows"]}


def built(directory, mode="bmc", prices=False, custom_end=None):
    captures, config = write_inputs(directory)
    model = json.loads(config.read_text())
    if mode is not None:
        model["usage_period"] = mode
    else:
        model.pop("usage_period")
    if custom_end:
        model["end"] = custom_end
    config.write_text(json.dumps(model))
    report = directory / "report.zip"
    build(captures, report, config, MAP, show_prices=prices)
    return ZipFile(report)


class UsagePeriodTests(unittest.TestCase):
    def test_site_hour_distinguishes_utc_marker_from_invalid_clock(self):
        self.assertEqual(site_hour("2025-01-02"), datetime(2025, 1, 2))
        self.assertEqual(site_hour("2025-01-02 07:00:00"), datetime(2025, 1, 2, 7))
        self.assertEqual(site_hour("2025-01-02T07:00"), datetime(2025, 1, 2, 7))
        for suffix in ("Z", "+00:00", "+05:30", "-05:00"):
            with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "without a time zone"):
                site_hour("2025-01-02T07:00:00" + suffix)
        for bad in ("invalidZ", "2025-01-02Z", "2025-02-30T07:00:00Z", None):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "^expected a whole site-local hour$"):
                site_hour(bad)

    def test_calendar_default_bmc_dec_jan_and_leap_feb_boundaries(self):
        default = Policy({})
        bmc = Policy({"usage_period": "bmc"})
        boundary = ("2023-12-31T23:00:00", "2024-01-01T00:00:00", "2024-01-01T23:00:00",
                    "2024-01-02T00:00:00", "2024-02-01T23:00:00", "2024-02-02T00:00:00",
                    "2024-02-29T23:00:00", "2024-03-01T23:00:00", "2024-03-02T00:00:00")
        self.assertEqual([bmc.key(h) for h in boundary], [
            "2023-12", "2023-12", "2023-12", "2024-01", "2024-01",
            "2024-02", "2024-02", "2024-02", "2024-03"])
        self.assertEqual([default.key(h) for h in boundary],
                         [h[:7] for h in boundary])
        expected = [("2023-12", "2023-12-02", "2024-01-02", 744),
                    ("2024-01", "2024-01-02", "2024-02-02", 744),
                    ("2024-02", "2024-02-02", "2024-03-02", 696),
                    ("2025-02", "2025-02-02", "2025-03-02", 672)]
        for month, start, end, count in expected:
            with self.subTest(month=month):
                window = bmc.window(month)
                self.assertEqual((window.start.isoformat(), window.end.isoformat(), window.expected),
                                 (start+"T00:00:00", end+"T00:00:00", count))
        for hour in ("2024-02-01T00:01", "2024-02-01T00:00Z", "2024-02-01T00:00-05:00"):
            with self.assertRaisesRegex(ValueError, "whole site-local hour"):
                bmc.key(hour)
        for bad in ("calendar-month", "BMC", None, []):
            with self.assertRaisesRegex(ValueError, "usage_period"):
                Policy({"usage_period": bad})

    def test_real_synthetic_capture_month_selection_coverage_exclusions_and_mvm(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            with built(directory, prices=True) as archive:
                _, data = document(archive)
                mvm = json.loads(archive.read("mvm-monthly.json"))
                capacity = json.loads(archive.read("capacity.json"))
                raw = {name:archive.read(name) for name in ("intervals.csv","registrations.csv","product-audit.csv","hourly-msu.json")}
            with built(directory, mode="calendar", prices=True) as archive:
                _, calendar = document(archive)
                alternate = json.loads(archive.read("capacity.json"))
                self.assertEqual({name:archive.read(name) for name in raw},raw)
            with built(directory, mode=None, prices=True) as archive:
                _, legacy = document(archive)
                self.assertEqual(calendar["monthly"], legacy["monthly"])
        self.assertEqual(capacity["usage_period"], "bmc")
        self.assertEqual(capacity["hours"], alternate["hours"])
        jan, feb = data["monthly"]
        self.assertEqual((jan["usage"],jan["billing"],jan["cost_table"]),("2024-01","2024-04","Model tariffs"))
        self.assertEqual((feb["usage"],feb["billing"],feb["cost_table"]),("2024-02",None,"Renewal"))
        self.assertEqual((feb["period_start"],feb["period_end_exclusive"],feb["expected_hours"]),
                         ("2024-02-02T00:00:00","2024-03-02T00:00:00",696))
        rows = by_scope(data["monthly"])
        jan_a, feb_a = (rows[month,"CPC-A",REGISTERED] for month in ("2024-01","2024-02"))
        self.assertEqual(jan_a["levels"], [["155",["2024-02-01T23:00:00"]],["50",["2024-02-01T20:00:00"]]])
        self.assertEqual(feb_a["levels"], [["145",["2024-02-02T00:00:00"]]])
        self.assertEqual([jan_a[k] for k in ("observed","expected","excluded","missing_capacity","unknown_activity","outside_model")],
                         [2,744,0,1,1,740])
        self.assertEqual([feb_a[k] for k in ("observed","expected","excluded","missing_capacity","unknown_activity","outside_model")],
                         [1,696,1,0,0,694])
        self.assertTrue(jan_a["mvm_version"])
        self.assertNotIn("mvm_version",feb_a)
        self.assertEqual(rows["2024-01","CPC-B",REGISTERED]["levels"][0][0],"75")
        row = by_scope(calendar["monthly"])["2024-02","CPC-A",REGISTERED]
        self.assertEqual(row["levels"][0],["155",["2024-02-01T23:00:00"]])
        [mvm_jan] = mvm["months"]
        self.assertEqual((mvm_jan["usage"],mvm_jan["period_end_exclusive"]),("2024-01","2024-02-02T00:00:00"))
        self.assertEqual({r["cpc"] for r in mvm_jan["rows"]},{"CPC-A"})
        family = next(r for r in mvm_jan["rows"] if r["family"]==FAMILY and r["version"] is None)
        self.assertEqual(family["levels"][0],["250",["2024-02-01T20:00:00"]])
        self.assertEqual((family["counts"]["unknown_activity"],family["counts"]["missing_capacity"]), (1,1))
        overview = {(r["cpc"],r["product"]):r for r in data["peaks"]}
        self.assertTrue(overview["CPC-A",REGISTERED]["mvm_price_withheld"])
        self.assertNotIn("mvm_price_withheld",overview["CPC-B",REGISTERED])

    def test_full_modeled_window_tariff_billing_eligibility_and_price_visibility(self):
        # Hand-specified full leap-February grid. March 1 still uses the February cost table.
        start = datetime(2024,2,2)
        hours = []
        for i in range(696):
            time = start+timedelta(hours=i)
            value = 25 if i==695 else 10
            for cpc in ("A","B"):
                row = dict(cpc=cpc, hour=time.isoformat(), complete=True,
                           lpar_means={"L":value}, product_means={"P":value,"Q":value},
                           active_product_lpars={"P":["L"],"Q":["L"]})
                if cpc=="A" and i==0:
                    row["product_means"].pop("P")
                    row["product_exclusions"] = {"P":{"status":"excluded"}}
                elif cpc=="B" and i==1:
                    row["product_means"].pop("P")
                hours.append(row)
        price = {"bands":[{"up_to":None,"rate":"1"}]}
        model = dict(usage_period="bmc", cpcs={"A":["L"],"B":["L"]}, currency="DEMO",
                     products={"P":price,"Q":price}, billing_months={"2024-02":"2024-06"},
                     evaluation_cost_tables={"February":{"P":{"bands":[{"up_to":None,"rate":"2"}]}},"March":{"P":price}},
                     monthly_cost_table_events={"2024-02":"February","2024-03":"March"})
        result = {"hours":hours,"exclude89":[{}]}
        [feb] = monthly.build(result,model,include_prices=True)
        self.assertEqual((feb["usage"],feb["billing"],feb["cost_table"]),("2024-02","2024-06","February"))
        lookup = by_scope([feb])
        self.assertEqual(lookup["2024-02","A","P"]["charge"],"50")
        self.assertEqual(lookup["2024-02","A","P"]["levels"][0],("25",["2024-03-01T23:00:00"]))
        self.assertEqual(lookup["2024-02","A","P"]["excluded"],1)
        self.assertEqual(lookup["2024-02","B","P"]["unknown_activity"],1)
        self.assertNotIn("charge",lookup["2024-02","B","P"])
        [hidden] = monthly.build(result,model)
        self.assertFalse({"currency","cost_table"} & hidden.keys())
        self.assertNotIn("charge",by_scope([hidden])["2024-02","A","P"])
        model["mvm"]={"families":{"Family":["P","Q"]},"cpc_months":{"A":["2024-02"]}}
        opted=by_scope(monthly.build(result,model,include_prices=True))["2024-02","A","P"]
        self.assertTrue(opted["mvm_version"])
        self.assertNotIn("charge",opted)

    def test_catalog_uses_archive_policy_for_day_one_only_data(self):
        with TemporaryDirectory() as temp, sqlite3.connect(":memory:") as db:
            initialize(db)
            directory = Path(temp)
            captures, config = write_inputs(directory)
            model = json.loads(config.read_text())
            model["end"] = "2024-02-02T00:00:00"
            config.write_text(json.dumps(model))
            args = [*[str(p) for p in captures],"--model",str(config),"--map",str(MAP)]
            digest = rebuild(db,"boundary","2024-01",args)
            with self.assertRaisesRegex(ValueError,"outside"):
                rebuild(db,"boundary","2024-02",args)
            current = directory/"export.zip"
            self.assertEqual(export(db,"boundary","2024-01",current),digest)
            self.assertEqual(sha256(current.read_bytes()).hexdigest(),digest)
            model.pop("usage_period")
            config.write_text(json.dumps(model))
            rebuild(db,"legacy","2024-02",args)
            with self.assertRaisesRegex(ValueError,"outside"):
                rebuild(db,"legacy","2024-01",args)
            self.assertEqual(db.execute("SELECT month FROM reports ORDER BY month").fetchall(),[("2024-01",),("2024-02",)])


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
class UsagePeriodBrowserTests(unittest.TestCase):
    def test_use_report_scope_csv_mvm_and_print(self):
        with TemporaryDirectory() as temp, built(Path(temp),prices=False) as archive:
            page, _ = document(archive)
        probe = """<script>
const ship=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
(async()=>{
 const id=x=>document.getElementById(x);
 const change=(expected,action)=>new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>{
     removeEventListener('hashchange',changed);
     reject(new Error('Expected '+expected+' but saw '+location.hash));
   },4000);
   function changed(event){
     if(new URL(event.newURL).hash!==expected)return;
     clearTimeout(timer);removeEventListener('hashchange',changed);resolve();
   }
   addEventListener('hashchange',changed);action();
 });
 const rows=x=>Array.from(document.querySelectorAll('#'+x+' tbody tr'),row=>Array.from(row.cells,c=>c.textContent));
 const blobs=new Map(), makeURL=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const url=makeURL(blob);blobs.set(url,blob);return url};
 let csv;
 HTMLAnchorElement.prototype.click=function(){csv=blobs.get(this.href).text()};
 await change('#monthly',()=>document.querySelector('[data-view="monthly"]').click());
 await change('#monthly?usage=2024-01&cpc=CPC-A',()=>document.querySelector('#monthCpcs input[value="CPC-B"]').click());
 const jan=rows('monthReport'), family=rows('mvmReport'), janPeriod=id('monthPeriod').textContent;
 id('monthCsv').click();const janCsv=await csv;
 id('mvmCsv').click();const mvmCsv=await csv;
 let print;
 window.print=()=>{print=[document.body.classList.contains('printMonthly'),id('monthPeriod').textContent]};
 id('monthPdf').click();
 await change('#monthly?usage=2024-02&cpc=CPC-A',()=>{id('usageMonth').value='2024-02';id('usageMonth').onchange()});
 const feb=rows('monthReport'), febPeriod=id('monthPeriod').textContent;
 id('monthCsv').click();const febCsv=await csv;
 const noMvm=id('mvmCsv').disabled;
 ship({jan,janPeriod,family,janCsv,mvmCsv,feb,febPeriod,febCsv,noMvm,print});
})().catch(e=>ship({error:String(e)}));
</script>"""
        got = run_browser_page(page+probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("jan",got,got)
        self.assertEqual({r[0] for r in got["jan"]+got["feb"]},{"CPC-A"})
        self.assertIn("2024-01-02 00:00:00 inclusive to 2024-02-02 00:00:00 exclusive",got["janPeriod"])
        self.assertIn("2024-02-02 00:00:00 inclusive to 2024-03-02 00:00:00 exclusive",got["febPeriod"])
        self.assertEqual(got["print"],[True,got["janPeriod"]])
        self.assertEqual(got["family"][0][4],"250 [1]")
        self.assertTrue(got["noMvm"])
        for key, usage, peak in (("janCsv","2024-01","155 [1]"),("febCsv","2024-02","145 [1]")):
            found = list(csv.DictReader(io.StringIO(got[key].lstrip("\ufeff"))))
            self.assertEqual({row["Usage month"] for row in found},{usage})
            register = next(row for row in found if row["Scope"]==REGISTERED)
            self.assertEqual(register["Peak MSU"],peak)
            self.assertEqual(register["Usage period basis"],"BMC/SCRT usage period (site local)")
            self.assertNotIn("Cost table",register)
            self.assertNotIn("Scenario charge (DEMO)",register)
        [family, *_] = csv.DictReader(io.StringIO(got["mvmCsv"].lstrip("\ufeff")))
        self.assertEqual((family["Usage month"],family["Billing month"],family["Period end (exclusive)"]),
                         ("2024-01","2024-04","2024-02-02T00:00:00"))
        self.assertNotIn("Expected month hours",family)
        self.assertEqual(family["Expected period hours"],"744")
