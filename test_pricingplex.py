"""Effective PricingPlex scopes from the ordinary capture and monthly operator flow."""
from copy import deepcopy
import csv
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_pricingplex_demo import CHANGE, PLEX, PRODUCT, write_inputs
import pricingplex
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

EXAMPLES = Path(__file__).resolve().parent / "examples"
MAP = EXAMPLES / "synthetic70-map.csv"
A,B = "CPC-A","CPC-B"


def report(directory, *, edit=None, prices=False, **gaps):
    capture, config = write_inputs(directory, **gaps)
    if edit:
        model=json.loads(config.read_text())
        edit(model)
        config.write_text(json.dumps(model))
    archive=directory/"report.zip"
    build(capture,archive,config,MAP,show_prices=prices)
    return ZipFile(archive)


def payload(archive):
    return json.loads(archive.read("pricing-plex-monthly.json"))


class PricingPlexTests(unittest.TestCase):
    def test_boundary_membership_and_independent_coincident_peak_evidence(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with report(root,prices=True) as archive:
                evidence=payload(archive)
                _, rendered=document(archive)
                capacity=archive.read("capacity.json")
            with report(root,prices=True,edit=lambda m:m.pop("pricing_plexes")) as archive:
                _, baseline=document(archive)
                self.assertEqual(capacity,archive.read("capacity.json"))
                self.assertNotIn("pricing-plex-monthly.json",archive.namelist())
                self.assertNotIn("pricing_plex",baseline)
        self.assertEqual(rendered["groups"],baseline["groups"])
        self.assertEqual(rendered["peaks"],baseline["peaks"])
        self.assertEqual(rendered["monthly"],baseline["monthly"])
        self.assertEqual(rendered["pricing_plex"],evidence)
        self.assertIn("base fees",evidence["native_pricing"])
        self.assertNotIn("currency",json.dumps(evidence))
        jan,feb=evidence["months"]
        self.assertEqual((jan["usage"],jan["period_end_exclusive"],feb["usage"],feb["period_start"]),
                         ("2025-01",CHANGE.isoformat(),"2025-02",CHANGE.isoformat()))
        jan,feb=jan["rows"][0],feb["rows"][0]
        self.assertEqual(jan["month_members"],[A,B])
        self.assertEqual(feb["month_members"],[A])
        # Independent from the combined series: in the repeated original 70/89 pattern,
        # A contributes 70,85,155,145 and B contributes 85,76,0,0 over the four hours.
        self.assertEqual([h["contributors"][A]["msu"] for h in jan["hours"]],["70","85","155","145"])
        self.assertEqual([h["contributors"][B]["msu"] for h in jan["hours"]],["85","76","0","0"])
        self.assertEqual([h["msu"] for h in jan["hours"]],["155","161","155","145"])
        self.assertEqual(jan["levels"],[["161",["2025-02-01T21:00:00"]],["155",["2025-02-01T20:00:00","2025-02-01T22:00:00"]]])
        self.assertEqual((jan["scheduled_hours"],jan["rankable_hours"],jan["outside_model_hours"]),(744,4,740))
        self.assertEqual(feb["levels"],[["155",["2025-02-02T02:00:00"]],["145",["2025-02-02T03:00:00"]]])
        self.assertTrue(all(h["contributors"][B]==dict(status="nonmember",msu=None) for h in feb["hours"]))
        self.assertEqual(evidence["declared_schedules"][0]["membership"][1]["end"],None)
        self.assertEqual(feb["membership"][0]["end"],"2025-03-02T00:00:00")
        self.assertEqual(baseline["groups"][0]["charge"],"161")
        self.assertEqual(next(p["charge"] for p in baseline["peaks"] if p["product"]==PRODUCT and p["cpc"]==A),"155")

    def test_missing_or_unknown_expected_members_distinct_from_excluded_and_nonmembers(self):
        def exclusions(model):
            model["exclude89"]=[
                dict(cpc=B,products=[PRODUCT],start="2025-02-01T20:00:00",resume="2025-02-01T21:00:00"),
                dict(cpc=A,products=[PRODUCT],lpars=["DEMOA1"],start="2025-02-01T22:00:00",resume="2025-02-01T23:00:00"),
                dict(cpc=A,products=[PRODUCT],start="2025-02-02T00:00:00",resume="2025-02-02T01:00:00")]
        with TemporaryDirectory() as tmp, report(Path(tmp),edit=exclusions,
                missing_capacity=[("DM03",1,3),("DM03",6,3)],missing_activity=[("DM01",3)]) as archive:
            evidence=payload(archive)
        jan,feb=[month["rows"][0] for month in evidence["months"]]
        self.assertEqual([row["status"] for row in jan["hours"]],["rankable","unresolved","rankable","unresolved"])
        self.assertEqual([row["msu"] for row in jan["hours"]],["70",None,"55",None])
        self.assertEqual(jan["hours"][0]["contributors"][B],dict(status="excluded",msu=None))
        self.assertEqual(jan["hours"][1]["contributors"][B],dict(status="missing_capacity",msu=None))
        self.assertEqual(jan["hours"][3]["contributors"][A],dict(status="unknown_activity",msu=None))
        self.assertEqual(jan["unresolved_hours"],2)
        self.assertEqual(feb["hours"][0]["status"],"excluded")
        self.assertIsNone(feb["hours"][0]["msu"])
        self.assertEqual(feb["hours"][2]["msu"],"155")
        self.assertEqual(feb["hours"][2]["contributors"][B]["status"],"nonmember")
        self.assertEqual(feb["excluded_hours"],1)

    def test_calendar_vs_bmc_gap_and_known_inactive_zero(self):
        def edit(model):
            model["usage_period"]="calendar"
            model["pricing_plexes"][0]["membership"][0]["end"]="2025-02-01T21:00:00"
            model["pricing_plexes"].append(dict(name="One inactive",product="DEMO-DECLARED",
                                              membership=[dict(start="2025-02-02",cpcs=[B])]))
        with TemporaryDirectory() as tmp, report(Path(tmp),edit=edit) as archive:
            [month]=payload(archive)["months"]
        self.assertEqual(month["usage"],"2025-02")
        plex,inactive=month["rows"]
        self.assertEqual(plex["no_membership_hours"],3)
        self.assertEqual([h["status"] for h in plex["hours"][1:4]],["no_membership"]*3)
        self.assertTrue(all(h["msu"] is None for h in plex["hours"][1:4]))
        self.assertEqual(plex["levels"][0],
                         ["155",["2025-02-01T20:00:00","2025-02-02T02:00:00"]])
        self.assertEqual(inactive["rankable_hours"],4)
        self.assertEqual(inactive["levels"][0],
                         ["0",[f"2025-02-02T0{i}:00:00" for i in range(4)]])
        self.assertEqual(inactive["hours"][0]["status"],"no_membership")

    def test_schedule_validation_and_no_inferred_or_competing_membership(self):
        model=dict(cpcs={A:["A"],B:["B"]},products={"P":{},"Q":{}},
                   pricing_plexes=[dict(name="First",product="P",membership=[dict(start="2025-01-02",end="2025-02-02",cpcs=[A])])])
        for patch, message in [
            (dict(cpcs=[]),"distinct configured CPC"),
            (dict(cpcs=[A,A]),"distinct configured CPC"),
            (dict(cpcs=["not modeled"]),"distinct configured CPC"),
            (dict(start="2025-01-02T00:00:00Z"),"without a time zone"),
            (dict(start="2025-01-02T00:00:00+00:00"),"without a time zone"),
            (dict(start="2025-01-02T00:00:00+05:30"),"without a time zone"),
            (dict(end="2025-02-02T00:00:00-05:00"),"without a time zone"),
            (dict(start="2025-01-02T00:05:00"),"whole site-local hour"),
            (dict(end="2025-01-01"),"end must follow"),
            (dict(member_source="infer"),"requires start, cpcs and optional end"),
        ]:
            copy=deepcopy(model)
            copy["pricing_plexes"][0]["membership"][0].update(patch)
            with self.subTest(patch=patch),self.assertRaisesRegex(ValueError,message):
                pricingplex.configured(copy)
        original=model["pricing_plexes"][0]
        concurrent=dict(name="Second",product="P",membership=[dict(start="2025-02-01",cpcs=[A])])
        with self.assertRaisesRegex(ValueError,"competing membership"):
            pricingplex.configured(dict(model,pricing_plexes=[original,concurrent]))
        accepted=deepcopy(concurrent)
        accepted["membership"][0]["start"]="2025-02-02"
        self.assertEqual(len(pricingplex.configured(dict(model,pricing_plexes=[original,accepted]))),2)
        self.assertEqual(len(pricingplex.configured(dict(model,pricing_plexes=[original,dict(concurrent,product="Q")]))),2)
        overlap=dict(original,membership=[*original["membership"],dict(start="2025-02-01",cpcs=[B])])
        with self.assertRaisesRegex(ValueError,"overlapping membership"):
            pricingplex.configured(dict(model,pricing_plexes=[overlap]))
        duplicate=dict(original,name="first")
        with self.assertRaisesRegex(ValueError,"duplicate name and product"):
            pricingplex.configured(dict(model,pricing_plexes=[original,duplicate]))

    def test_expected_outside_model_is_not_a_missing_member_or_zero(self):
        def edit(model):
            model["pricing_plexes"][0]["membership"]=[
                dict(start="2025-01-02",end="2025-02-01",cpcs=[A]),
                dict(start="2025-04-02",cpcs=[B])]
        with TemporaryDirectory() as tmp,report(Path(tmp),edit=edit) as archive:
            jan,feb=payload(archive)["months"]
        [plex]=jan["rows"]
        self.assertEqual(plex["levels"],[])
        self.assertEqual((plex["scheduled_hours"],plex["outside_model_hours"],plex["unresolved_hours"]),(720,720,0))
        self.assertEqual(feb["rows"],[])


@unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
class PricingPlexBrowser(unittest.TestCase):
    def test_monthly_selection_and_scoped_hourly_export(self):
        with TemporaryDirectory() as tmp,report(Path(tmp)) as archive:
            page,_=document(archive)
        probe="""<script>
const send=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
(async()=>{
 const id=x=>document.getElementById(x);
 function scope(expected,action){
  return new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(new Error('Unexpected scope '+location.hash)),4000);
   function changed(event){
    if(new URL(event.newURL).hash!==expected)return;
    clearTimeout(timer);removeEventListener('hashchange',changed);resolve();
   }
   addEventListener('hashchange',changed);action();
  });
 }
 const grid=x=>Array.from(id(x).querySelectorAll('tbody tr'),tr=>Array.from(tr.cells,td=>td.textContent));
 const blobs=new Map(),url=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const address=url(blob);blobs.set(address,blob);return address};
 let csv;
 HTMLAnchorElement.prototype.click=function(){csv=blobs.get(this.href).text()};
 await scope('#monthly',()=>document.querySelector('[data-view="monthly"]').click());
 id('plexCsv').click();
 const jan={csv:await csv,peaks:grid('plexPeaks'),members:grid('plexMembership')};
 await scope('#monthly?usage=2025-01&cpc=CPC-A',()=>id('monthCpcs').querySelector('input[value="CPC-B"]').click());
 const partial={hidden:id('plexBody').hidden,disabled:id('plexCsv').disabled,note:id('plexScopeNote').textContent};
 await scope('#monthly?usage=2025-02&cpc=CPC-A',()=>{id('usageMonth').value='2025-02';id('usageMonth').onchange()});
 id('plexCsv').click();
 const feb={csv:await csv,peaks:grid('plexPeaks'),members:grid('plexMembership'),hours:grid('plexHours')};
 send({jan,partial,feb});
})().catch(e=>send({error:String(e)}));
</script>"""
        data=run_browser_page(page+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("jan",data,data)
        self.assertTrue(data["partial"]["hidden"] and data["partial"]["disabled"])
        self.assertIn(B,data["partial"]["note"])
        self.assertEqual(data["jan"]["peaks"][1],
                         ["Second distinct","155","2","2025-02-01 20:00:00, 2025-02-01 22:00:00"])
        self.assertEqual(data["feb"]["peaks"][0],["First peak","155","1","2025-02-02 02:00:00"])
        self.assertEqual(data["feb"]["members"][0],["2025-02-02 00:00:00","2025-03-02 00:00:00","CPC-A"])
        self.assertEqual(data["feb"]["hours"][2][-2:],["155 MSU · Both","Not a member"])
        for key,month,peak in (("jan","2025-01","161"),("feb","2025-02","155")):
            records=list(csv.DictReader(io.StringIO(data[key]["csv"].lstrip("\ufeff"))))
            self.assertEqual(len(records),12)
            self.assertEqual(sum(r["Evidence scope"]=="Plex aggregate" for r in records),4)
            self.assertTrue(all(r["Aggregate MSU"]=="" for r in records if r["Evidence scope"]=="CPC contribution"))
            self.assertEqual({r["Usage month"] for r in records},{month})
            self.assertEqual({r["PricingPlex"] for r in records},{PLEX})
            self.assertEqual({r["Aggregate MSU"] for r in records if r["Peak tier"]=="First peak" and r["Evidence scope"]=="Plex aggregate"},{peak})
            self.assertTrue(all("base fees" in r["Native pricing"] for r in records))
            self.assertTrue(all(r["CPC contribution MSU"]=="" for r in records if r["CPC evidence"]=="Not a member"))
