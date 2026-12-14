"""Imported reduction pairs in the ordinary site-month report and its scoped CSV."""
import csv
from datetime import timedelta
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_usage_period_demo import START, END, write_inputs
from make_demo import SYSTEMS
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

EX = Path(__file__).resolve().parent / "examples"
MAP = EX / "synthetic70-map.csv"
MODEL = EX / "reductions-model.json"
CREDITS = EX / "reductions.csv"
REG, DECL = "DEMO-REGISTERED", "DEMO-DECLARED"
FIELDS = ("cpc", "lpar", "hour", "component", "reduction_msu")


def configured(root, config=MODEL, credits=CREDITS, captures=(EX/"synthetic70.rdw", EX/"evidence89.rdw"), *, prices=False):
    out = root / "report.zip"
    build(captures,out,config,MAP,credits=credits,show_prices=prices)
    return ZipFile(out)


def rollover(root, *, mode="bmc"):
    captures, config = write_inputs(root)
    model = json.loads(config.read_text())
    model["usage_period"] = mode
    model["reduction_policy"] = json.loads(MODEL.read_text())["reduction_policy"]
    config.write_text(json.dumps(model))
    credits = root / "credits.csv"
    with credits.open("w",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(FIELDS)
        for index in range((END-START)//timedelta(hours=1)):
            for cpc, _, _, lpar, _, _ in SYSTEMS:
                for component in ("Mobile","zCAP"):
                    if component=="Mobile" and (lpar,index) in (("DEMOA1",0),("DEMOA2",3),("DEMOA2",5)):
                        continue
                    # A selected credit on the first hour in the next day-2 month.
                    value = 2 if component=="Mobile" and (lpar,index)==("DEMOA1",4) else 0
                    writer.writerow((cpc,lpar,(START+timedelta(hours=index)).isoformat(),component,value))
    return configured(root,config,credits,captures)


def month_rows(data):
    return {(month["usage"],row["cpc"],row["product"]):row for month in data["monthly"] for row in month["rows"]}


class MonthlyReductions(unittest.TestCase):
    def test_exact_local_fixture_peak_times_and_values_plus_fully_unchanged_baseline(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with configured(root,prices=True) as archive:
                _, data=document(archive)
                adjustment=json.loads(archive.read("adjustments.json"))
                source={name:archive.read(name) for name in ("capacity.json","activity.csv","intervals.csv","mvm-monthly.json")
                        if name in archive.namelist()}
            with configured(root,credits=None,prices=True) as archive:
                _, plain=document(archive)
                self.assertTrue(all(archive.read(name)==value for name,value in source.items()))
                self.assertNotIn("monthly_adjustment_basis",plain)
                self.assertNotIn("adjustments.json",archive.namelist())
        original=json.loads((EX/"reductions-expected.json").read_text())
        self.assertEqual(adjustment["peaks"],original["peaks"])
        self.assertEqual(data["monthly_adjustment_basis"],original["basis"])
        scopes=month_rows(data)
        for peak in original["peaks"]:
            with self.subTest(cpc=peak["cpc"],product=peak["product"]):
                row=scopes["2025-01",peak["cpc"],peak["product"]]
                paired=row.pop("adjustment")
                self.assertEqual(row,month_rows(plain)["2025-01",peak["cpc"],peak["product"]])
                self.assertEqual(row["levels"][0],[peak["gross_observed_peak_msu"],peak["gross_peak_hours"]])
                self.assertEqual(paired["levels"][0],[peak["adjusted_observed_peak_msu"],peak["adjusted_peak_hours"]])
                self.assertEqual(paired["components"],peak["applied_components"])
                self.assertEqual((paired["rankable"],row["expected"]),(4,744))
        self.assertEqual(adjustment["basis"],original["basis"])

    def test_rollover_eligibility_unknown_missing_and_fully_excluded_remain_separate(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with rollover(root) as archive:
                _, data=document(archive)
                hourly=json.loads(archive.read("adjustments.json"))["hours"]
                gross_families=archive.read("mvm-monthly.json")
                exported_families=archive.read("mvm-monthly.csv")
                self.assertIn(b"; gross before imported reductions",exported_families)
            with configured(root,root/"usage-period-model.json",None,
                            (root/"usage-period70.rdw",root/"usage-period89.rdw")) as archive:
                self.assertEqual(archive.read("mvm-monthly.json"),gross_families)
                self.assertEqual(archive.read("mvm-monthly.csv"),
                                 exported_families.replace(b"; gross before imported reductions",b""))
            with rollover(root,mode="calendar") as archive:
                _, calendar=document(archive)
        scoped=month_rows(data)
        jan=scoped["2024-01","CPC-A",REG]
        feb=scoped["2024-02","CPC-A",REG]
        self.assertEqual(jan["levels"][0],["155",["2024-02-01T23:00:00"]])
        self.assertEqual(jan["adjustment"]["levels"],[["50",["2024-02-01T20:00:00"]]])
        self.assertEqual((jan["adjustment"]["rankable"],jan["adjustment"]["missing_component"],
                          jan["adjustment"]["missing_capacity"],jan["adjustment"]["unknown_activity"],jan["outside_model"]),
                         (1,1,1,1,740))
        self.assertEqual(feb["levels"][0],["145",["2024-02-02T00:00:00"]])
        self.assertEqual(feb["adjustment"]["levels"],[["143",["2024-02-02T00:00:00"]]])
        self.assertEqual((feb["adjustment"]["excluded"],feb["adjustment"]["missing_component"],feb["expected"]),(1,0,696))
        self.assertEqual(feb["adjustment"]["at_adjusted_peak"],[dict(hour="2024-02-02T00:00:00",reduction_msu="2")])
        rec={r["hour"]:r for r in hourly if (r["cpc"],r["product"])==("CPC-A",REG)}
        self.assertEqual(rec["2024-02-01T20:00:00"]["adjusted_status"],"rankable")
        self.assertEqual(rec["2024-02-01T20:00:00"]["reduction_msu"],"0")
        self.assertEqual(rec["2024-02-01T23:00:00"]["missing_components"],[{"lpar":"DEMOA2","component":"Mobile"}])
        self.assertEqual(rec["2024-02-02T01:00:00"]["adjusted_status"],"excluded")
        self.assertIsNone(rec["2024-02-02T01:00:00"]["adjusted_msu"])
        chronological=month_rows(calendar)["2024-02","CPC-A",REG]
        self.assertEqual(chronological["levels"][0],jan["levels"][0])
        self.assertEqual(chronological["adjustment"]["levels"][0],feb["adjustment"]["levels"][0])
        # Existing MVM archive remains a pre-reduction union of version scopes.
        self.assertTrue(jan["mvm_version"])
        family=json.loads(gross_families)["months"][0]["rows"][0]
        self.assertIsNone(family["version"])
        self.assertEqual(family["levels"][0],["250",["2024-02-01T20:00:00"]])
        self.assertNotIn("adjustment",family)

    def test_known_inactive_product_can_rank_zero_without_supplied_components(self):
        config=json.loads(MODEL.read_text())
        config["reduction_policy"]["product_components"][DECL]=["Mobile"]
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            model, credits=(root/name for name in ("model.json","reduction.csv"))
            model.write_text(json.dumps(config))
            credits.write_text("".join(line for line in CREDITS.read_text().splitlines(keepends=True)
                                       if not (line.startswith("CPC-B,") and ",Mobile," in line)))
            with configured(root,model,credits) as archive:
                _, data=document(archive)
        rows=month_rows(data)
        b=rows["2025-01","CPC-B",DECL]["adjustment"]
        self.assertEqual((b["rankable"],b["missing_component"],b["levels"][0][0]),(4,0,"0"))
        self.assertEqual([r["reduction_msu"] for r in b["at_adjusted_peak"]],["0"]*4)
        self.assertEqual(rows["2025-01","CPC-B",None]["adjustment"]["missing_component"],4)

    def test_fully_excluded_month_has_no_peak_even_without_reduction_input_rows(self):
        config=json.loads(MODEL.read_text())
        config["exclude89"]=[dict(cpc="CPC-A",products=[REG],start=config["start"],resume=config["end"])]
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            model, credits=(root/name for name in ("model.json","reduction.csv"))
            model.write_text(json.dumps(config))
            credits.write_text(",".join(FIELDS)+"\n")
            with configured(root,model,credits) as archive:
                _, data=document(archive)
        scopes=month_rows(data)
        all_excluded=scopes["2025-01","CPC-A",REG]
        self.assertEqual(all_excluded["levels"],[])
        self.assertEqual(all_excluded["adjustment"]["levels"],[])
        self.assertEqual(all_excluded["adjustment"]["at_adjusted_peak"],[])
        self.assertEqual((all_excluded["adjustment"]["excluded"],all_excluded["adjustment"]["missing_component"]),(4,0))
        self.assertEqual(scopes["2025-01","CPC-A",None]["adjustment"]["missing_component"],4)


@unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
class MonthlyReductionsBrowser(unittest.TestCase):
    def test_cpc_filter_export_and_adjusted_ties_in_the_normal_monthly_view(self):
        with TemporaryDirectory() as tmp:
            pages=[]
            for prices in (False,True):
                with configured(Path(tmp),prices=prices) as archive:
                    pages.append(document(archive)[0])
        probe="""<script>
const ship=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
(async()=>{
 const id=x=>document.getElementById(x);
 const navigate=async(expected,action)=>{
   await new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>reject(new Error('Unexpected scope '+location.hash)),4000);
     function changed(event){
       if(new URL(event.newURL).hash!==expected)return;
       clearTimeout(timer);removeEventListener('hashchange',changed);resolve();
     }
     addEventListener('hashchange',changed);action();
   });
 };
 await navigate('#monthly',()=>document.querySelector('[data-view="monthly"]').click());
 await navigate('#monthly?usage=2025-01&cpc=CPC-A',()=>document.querySelector('#monthCpcs input[value="CPC-B"]').click());
 const rows=Array.from(document.querySelectorAll('#monthAdjustmentTable tbody tr'),row=>Array.from(row.cells,c=>c.textContent));
 const blobs=new Map(),make=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const url=make(blob);blobs.set(url,blob);return url};
 let download;
 HTMLAnchorElement.prototype.click=function(){download=blobs.get(this.href).text()};
 id('monthCsv').click();
 ship({rows,csv:await download,scope:id('monthScope').textContent,gross:id('monthGrossNote').textContent});
})().catch(e=>ship({error:String(e)}));
</script>"""
        for prices, page in zip((False,True),pages):
            with self.subTest(show_prices=prices):
                result=run_browser_page(page+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
                self.assertIn("rows",result,result)
                self.assertEqual({r[0] for r in result["rows"]},{"CPC-A"})
                self.assertIn("before imported reductions",result["gross"])
                exported=list(csv.DictReader(io.StringIO(result["csv"].lstrip("\ufeff"))))
                self.assertEqual({r["Usage month"] for r in exported},{"2025-01"})
                self.assertEqual({r["CPC"] for r in exported},{"CPC-A","Selected CPCs"} if prices else {"CPC-A"})
                if prices:
                    self.assertIn("Scenario charge (DEMO)",exported[0])
                    self.assertEqual({r["Scenario charge basis"] for r in exported},
                                     {"Gross before imported reductions; no adjusted pricing"})
                    self.assertTrue(all(r["Adjusted peak MSU"]=="" for r in exported if r["CPC"]=="Selected CPCs"))
                else:
                    self.assertNotIn("Scenario charge (DEMO)",exported[0])
                    self.assertNotIn("Scenario charge basis",exported[0])
                cpc,reg,decl=(r for r in exported if r["CPC"]=="CPC-A")
                self.assertEqual((cpc["Gross peak MSU"],cpc["Adjusted peak MSU"]),("155 [1]","140 [2]"))
                self.assertEqual(cpc["Adjusted peak hour(s)"],"2025-01-10 09:00:00, 2025-01-10 11:00:00")
                self.assertEqual(cpc["Same-hour reductions at adjusted peak (MSU)"],"2025-01-10 09:00:00 → 5 MSU, 2025-01-10 11:00:00 → 5 MSU")
                self.assertEqual((reg["Gross peak MSU"],reg["Adjusted peak MSU"],reg["Adjusted peak hour(s)"]),
                                 ("155 [1]","145 [1]","2025-01-10 11:00:00"))
                self.assertEqual(reg["Same-hour reductions at adjusted peak (MSU)"],"2025-01-10 11:00:00 → 0 MSU")
                self.assertEqual((decl["Eligible reduction components"],decl["Adjusted missing component hours"]),("None eligible","0"))

    def test_bmc_month_switch_preserves_scope_and_mvm_is_labeled_gross(self):
        with TemporaryDirectory() as tmp, rollover(Path(tmp)) as archive:
            page,_=document(archive)
        probe="""<script>
const ship=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
(async()=>{
 const id=x=>document.getElementById(x);
 function at(expected,action){
   return new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>reject(new Error('Unexpected scope '+location.hash)),4000);
     function changed(event){
       if(new URL(event.newURL).hash!==expected)return;
       clearTimeout(timer);removeEventListener('hashchange',changed);resolve();
     }
     addEventListener('hashchange',changed);action();
   });
 }
 const row=()=>Array.from(document.querySelectorAll('#monthAdjustmentTable tbody tr'),
     tr=>Array.from(tr.cells,c=>c.textContent)).find(r=>r[0]==='CPC-A'&&r[1]==='DEMO-REGISTERED');
 const blobs=new Map(),make=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const url=make(blob);blobs.set(url,blob);return url};
 let download;
 HTMLAnchorElement.prototype.click=function(){download=blobs.get(this.href).text()};
 await at('#monthly?usage=2024-01&cpc=CPC-A',()=>{location.hash='monthly?usage=2024-01&cpc=CPC-A'});
 const jan=row(),janPeriod=id('monthPeriod').textContent,mvmNote=id('mvmAdjustmentNote').hidden;
 id('mvmCsv').click();const mvmCsv=await download;
 await at('#monthly?usage=2024-02&cpc=CPC-A',()=>{id('usageMonth').value='2024-02';id('usageMonth').onchange()});
 const feb=row(),mvmNoteFeb=id('mvmAdjustmentNote').hidden;
 id('monthCsv').click();const febCsv=await download;
 ship({jan,janPeriod,mvmNote,mvmCsv,feb,mvmNoteFeb,febCsv});
})().catch(e=>ship({error:String(e)}));
</script>"""
        result=run_browser_page(page+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("jan",result,result)
        self.assertEqual(result["jan"][2],"MVM version (not family)")
        self.assertEqual(result["jan"][4:8],["155 [1]","2024-02-01 23:00:00","50 [1]","2024-02-01 20:00:00"])
        self.assertIn("2024-02-02 00:00:00 exclusive",result["janPeriod"])
        self.assertFalse(result["mvmNote"])
        self.assertTrue(result["mvmNoteFeb"])
        self.assertIn("gross before imported reductions",result["mvmCsv"])
        self.assertEqual(result["feb"][4:8],["145 [1]","2024-02-02 00:00:00","143 [1]","2024-02-02 00:00:00"])
        exported=list(csv.DictReader(io.StringIO(result["febCsv"].lstrip("\ufeff"))))
        self.assertEqual({r["CPC"] for r in exported},{"CPC-A"})
        self.assertEqual({r["Usage month"] for r in exported},{"2024-02"})
        product=next(r for r in exported if r["Scope"]==REG)
        self.assertEqual((product["Adjusted rankable hours"],product["Adjusted excluded hours"],product["Adjusted expected hours"]),
                         ("1","1","696"))
