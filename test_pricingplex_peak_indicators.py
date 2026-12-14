"""Measured individual and coincident highs, evidence and markers via normal report builds."""
import csv
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_mvm_monthly import document
from test_pricingplex_mvm import A, B, FIRST, family, payload, report
from test_product_export_browser import run_browser_page


def time(hour):
    return f"2025-02-01T{hour:02}:00:00"


def product(month):
    return next(row for row in month["rows"] if row.get("product") == FIRST)


class PricingPlexPeakIndicators(unittest.TestCase):
    def test_demo_multiplex_maximum_is_not_the_sum_of_individual_maxima(self):
        with TemporaryDirectory() as temp, report(Path(temp)) as archive:
            jan,feb=payload(archive)["months"]
        interval=family(jan)
        self.assertEqual(interval["levels"][0],["255",[time(22)]])
        self.assertEqual([row["peak_msu"] for row in interval["cpc_peaks"].values()],["155","130"])
        self.assertEqual((interval["cpc_peaks"][A]["first_peak_hour"],interval["cpc_peaks"][B]["first_peak_hour"]),
                         (time(22),time(20)))
        self.assertEqual([row["cpc_peak_indicators"] for row in interval["hours"]],
                         [{B:"cpc_peak"},{},{A:"both",B:"multiplex_peak"},{}])
        at_peak=interval["hours"][2]
        self.assertEqual(at_peak["peak_indicator"],"multiplex_peak")
        self.assertEqual(at_peak["contributors"][B]["msu"],"100")
        self.assertEqual(interval["peak_coverage"],"partial")
        self.assertEqual((interval["cpc_peaks"][B]["rankable_hours"],interval["cpc_peaks"][B]["outside_model_hours"]),(4,740))
        february=family(feb)
        self.assertNotIn(B,february["cpc_peaks"])
        self.assertTrue(all(B not in hour["cpc_peak_indicators"] for hour in february["hours"]))
        self.assertEqual(february["hours"][2]["cpc_peak_indicators"],{A:"both"})

    def test_tied_aggregate_levels_and_individual_zero_peaks(self):
        def add_zero_plex(model):
            model["pricing_plexes"].append(dict(name="Known zero",
                    product="DEMO-DECLARED",membership=[dict(start="2025-02-01T20:00:00",
                    end="2025-02-02T00:00:00",cpcs=[B])]))
        with TemporaryDirectory() as temp, report(Path(temp),edit=add_zero_plex) as archive:
            jan=payload(archive)["months"][0]
        scope=product(jan)
        self.assertEqual(scope["levels"][0],["200",[time(20),time(21)]])
        self.assertEqual([row["cpc_peak_indicators"] for row in scope["hours"]],
                         [{A:"multiplex_peak",B:"both"},{A:"multiplex_peak",B:"multiplex_peak"},{},{A:"cpc_peak"}])
        self.assertEqual([row["contributors"][B]["msu"] for row in scope["hours"][:2]],["130","115"])
        zero=next(item for item in jan["rows"] if item["name"]=="Known zero")
        self.assertEqual(zero["cpc_peaks"][B]["peak_hours"],[time(hour) for hour in range(20,24)])
        self.assertEqual((zero["cpc_peaks"][B]["peak_msu"],zero["cpc_peaks"][B]["first_peak_hour"]),("0",time(20)))
        self.assertEqual(zero["cpc_peaks"][B]["coverage"],"full")
        self.assertTrue(all(row["cpc_peak_indicators"]=={B:"both"} for row in zero["hours"]))

    def test_missing_peer_withholds_coincidence_but_not_other_individual_peak(self):
        with TemporaryDirectory() as temp,report(Path(temp),missing_capacity=[("DM03",2,1)]) as archive:
            jan=family(payload(archive)["months"][0])
        hour=jan["hours"][2]
        self.assertEqual(hour["status"],"unresolved")
        self.assertIsNone(hour["peak_indicator"])
        self.assertEqual(hour["cpc_peak_indicators"],{A:"cpc_peak"})
        self.assertEqual(jan["levels"][0],["200",[time(20),time(21)]])
        self.assertEqual(jan["cpc_peaks"][B]["unresolved_hours"],1)

    def test_cross_cpc_and_individual_clock_conflicts_have_different_effects(self):
        with TemporaryDirectory() as temp,report(Path(temp),clock_offsets={"DM03":10800}) as archive:
            month=payload(archive)["months"][0]
        for scope in (family(month),product(month)):
            self.assertEqual(scope["levels"],[])
            self.assertEqual(scope["writer_clock_conflict_hours"],4)
            self.assertTrue(all(row["peak_indicator"] is None for row in scope["hours"]))
            self.assertEqual(scope["hours"][2 if "family" in scope else 3]["cpc_peak_indicators"],{A:"cpc_peak"})
            self.assertEqual(scope["hours"][0]["cpc_peak_indicators"],{B:"cpc_peak"})
            self.assertEqual(scope["cpc_peaks"][A]["writer_clock_conflict_hours"],0)
        with TemporaryDirectory() as temp,report(Path(temp),clock_offsets={("DM02",2,3):3600}) as archive:
            scope=family(payload(archive)["months"][0])
        self.assertEqual(scope["cpc_peaks"][A]["writer_clock_conflict_hours"],2)
        self.assertEqual(scope["cpc_peaks"][A]["peak_msu"],"85")
        self.assertEqual(scope["hours"][1]["cpc_peak_indicators"],{A:"both",B:"multiplex_peak"})
        self.assertNotIn(A,scope["hours"][2]["cpc_peak_indicators"])
        with TemporaryDirectory() as temp,report(Path(temp),missing_clocks=["DM03"]) as archive:
            scope=family(payload(archive)["months"][0])
        self.assertEqual(scope["levels"][0],["255",[time(22)]])
        self.assertEqual(scope["cpc_peaks"][B]["rankable_on_declared_clock_hours"],4)
        self.assertEqual(scope["hours"][2]["cpc_peak_indicators"],{A:"both",B:"multiplex_peak"})
        self.assertIsNone(scope["hours"][2]["cpc_clocks"][B]["hour_utc"])

    def test_scheduled_exclusions_are_counted_separately_from_missing(self):
        def change(model):
            for plex in model["pricing_plexes"]:
                plex["membership"][0]["start"]="2025-02-01T20:00:00"
            model["exclude89"]=[dict(cpc=B,products=[FIRST],start=time(20),resume=time(21))]
        with TemporaryDirectory() as temp, report(Path(temp),edit=change) as archive:
            jan=product(payload(archive)["months"][0])
        peak=jan["cpc_peaks"][B]
        self.assertEqual(peak["coverage"],"partial")
        self.assertEqual((peak["excluded_hours"],peak["outside_model_hours"],peak["unresolved_hours"]),(1,0,0))
        self.assertNotIn(B,jan["hours"][0]["cpc_peak_indicators"])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_normal_monthly_view_indicator_table_exact_export_and_scope_interlock(self):
        with TemporaryDirectory() as temp, report(Path(temp)) as archive:
            html,_=document(archive)
        probe="""<script>
const send=data=>navigator.sendBeacon('/result',JSON.stringify(data));
(async()=>{
  const id=x=>document.getElementById(x), grid=x=>[...id(x).querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.textContent));
  const scopeChanged=(expected,action)=>new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(new Error('Unexpected scope '+location.hash)),4000);
   function changed(event){if(new URL(event.newURL).hash===expected){clearTimeout(timer);removeEventListener('hashchange',changed);resolve()}}
   addEventListener('hashchange',changed);action();
  });
  const blobs=new Map(),url=URL.createObjectURL.bind(URL);
  URL.createObjectURL=blob=>{const address=url(blob);blobs.set(address,blob);return address};
  let file;
  HTMLAnchorElement.prototype.click=function(){file=blobs.get(this.href).text()};
  await scopeChanged('#monthly',()=>document.querySelector('[data-view="monthly"]').click());
  id('plexCsv').click();
  const family=await file, peaks=grid('plexCpcPeaks'), contributions=grid('plexPeakContributions'), hours=grid('plexHours');
  const scope=id('plexScope');scope.selectedIndex=1;scope.onchange();
  id('plexCsv').click();
  const product=await file, productContributions=grid('plexPeakContributions');
  await scopeChanged('#monthly?usage=2025-01&cpc=CPC-A',()=>id('monthCpcs').querySelector('input[value="CPC-B"]').click());
  send({family,peaks,contributions,hours,product,productContributions,blocked:id('plexCsv').disabled&&id('plexBody').hidden});
})().catch(error=>send({error:String(error)}));
</script>"""
        state=run_browser_page(html+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("family",state,state)
        self.assertTrue(state["blocked"])
        self.assertEqual([row[:3] for row in state["peaks"]],[[A,"155","2025-02-01 22:00:00"],[B,"130","2025-02-01 20:00:00"]])
        self.assertEqual([row[1:] for row in state["contributions"]],
                         [[A,"155","Rankable (active)","Both"],[B,"100","Rankable (active)","Multiplex peak"]])
        self.assertEqual(len(state["productContributions"]),4)
        self.assertIn("130 MSU · CPC peak",state["hours"][0][-1])
        for typ in ("family","product"):
            rows=list(csv.DictReader(StringIO(state[typ].lstrip("\ufeff"))))
            self.assertEqual(len(rows),12)
            self.assertTrue(all(None not in row for row in rows))
            self.assertEqual(len([r for r in rows if r["Peak indicator"]=="Multiplex peak"
                                  and r["Evidence scope"]=="Plex aggregate"]),1 if typ=="family" else 2)
            whose=next(r for r in rows if r["CPC"]==B and r["Site hour start"]=="2025-02-01 22:00:00")
            self.assertEqual(whose["CPC highest observed MSU"],"130")
            self.assertEqual(whose["CPC first peak site hour"],"2025-02-01 20:00:00")
            self.assertEqual(whose["CPC peak coverage"],"Observed from partial rank coverage")
            self.assertEqual(whose["Peak indicator"],"Multiplex peak" if typ=="family" else "")

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_clock_conflict_export_blanks_only_the_incompatible_cpc_amount(self):
        with TemporaryDirectory() as temp, report(Path(temp),clock_offsets={("DM02",2,3):3600}) as archive:
            html,_=document(archive)
        probe="""<script>
const send=data=>navigator.sendBeacon('/result',JSON.stringify(data));
(async()=>{
 let done=false;
 addEventListener('hashchange',()=>{
  if(done||location.hash!=='#monthly')return;
  done=true;
  let blob;
  const make=URL.createObjectURL.bind(URL);
  URL.createObjectURL=data=>{blob=data;return make(data)};
  HTMLAnchorElement.prototype.click=function(){blob.text().then(csv=>send({csv}))};
  document.getElementById('plexCsv').click();
 });
 document.querySelector('[data-view="monthly"]').click();
})();
</script>"""
        result=run_browser_page(html+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        records=list(csv.DictReader(StringIO(result["csv"].lstrip("\ufeff"))))
        hour=[row for row in records if row["Site hour start"]=="2025-02-01 22:00:00"]
        a,b=(next(row for row in hour if row["CPC"]==cpc) for cpc in (A,B))
        self.assertEqual(a["CPC evidence"],"Withheld due to conflicting writer clocks")
        self.assertEqual((a["CPC contribution MSU"],a["Eligible LPAR contributions MSU"],a["Peak indicator"]),("","",""))
        self.assertEqual((b["CPC contribution MSU"],b["CPC evidence"]),("100","Rankable (active)"))
        self.assertTrue(all(not row["Aggregate MSU"] for row in hour))
