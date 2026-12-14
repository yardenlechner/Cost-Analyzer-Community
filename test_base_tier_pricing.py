"""Normal reports, exact arithmetic, and usage-month scope for composite tariffs."""
import csv
from datetime import datetime, timedelta
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_tables import BASE, catalog, composite_metrics
from examples.make_base_tier_pricing_demo import (
    ABOVE, AT_TIER, EXCLUDED, FIRST, FLAT, INACTIVE, NEXT, OMITTED, ZERO, rule, write_months, write_planning)
import monthly
import planning
from scenario_pricing import product_context
from test_mvm_monthly import document
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
BROWSER = os.getenv("COST_ANALYZER_TEST_BROWSER")


def build(path,kind="monthly",*,prices=True,gap=False,name="report"):
    if kind=="monthly":
        capture,config,mapping,activity=write_months(path,gap=gap)
        args=["--activity",str(activity)]
    else:
        capture,config,mapping=write_planning(path)
        args=["--derive-profiles"]
    return build_report(path/(name+".zip"),capture,config,mapping,args,prices)


def build_report(output,capture,config,mapping,args,prices):
    command=[sys.executable,str(ROOT/"cost_analyzer.py"),str(capture),"--model",str(config),"--map",str(mapping),
             "--out",str(output),*args]
    if prices:
        command.append("--show-prices")
    subprocess.run(command,check=True,capture_output=True)
    return ZipFile(output)


def data_by_key(data):
    return {(month["usage"],row["cpc"],row["product"]):row for month in data["monthly"] for row in month["rows"]}


def read_export(payload):
    return list(csv.DictReader(io.StringIO(payload.lstrip("\ufeff"))))


class BaseTierPricing(unittest.TestCase):
    def test_cli_complete_selected_usage_periods_and_unchanged_legacy_periods(self):
        with TemporaryDirectory() as temp, build(Path(temp)) as visible, build(Path(temp),prices=False,name="hidden") as hidden:
            _, public=document(hidden)
            _, shown=document(visible)
            raw=json.loads(hidden.read("capacity.json"))
            self.assertEqual(visible.read("capacity.json"),hidden.read("capacity.json"))
            self.assertNotIn(FIRST,hidden.read("summary.html").decode())
            self.assertNotIn(NEXT,hidden.read("summary.html").decode())
            self.assertNotIn(BASE,hidden.read("summary.html").decode())
            self.assertFalse(any(FIRST.encode() in hidden.read(member) for member in hidden.namelist()))
        self.assertNotIn("monthly_comparison",public)
        jan,feb=shown["monthly"]
        self.assertEqual([(m["usage"],m["billing"],m["cost_table"],m["period_end_exclusive"]) for m in (jan,feb)],
                         [("2024-01","2024-04",FIRST,"2024-02-02T00:00:00"),("2024-02","2024-05",NEXT,"2024-03-02T00:00:00")])
        shown_by_key,public_by_key=data_by_key(shown),data_by_key(public)
        at=shown_by_key["2024-01","CPC-A",AT_TIER]
        above=shown_by_key["2024-01","CPC-A",ABOVE]
        renewal=shown_by_key["2024-02","CPC-A",AT_TIER]
        self.assertEqual(at["levels"][0],["10",["2024-02-01T23:00:00"]])
        self.assertEqual(above["levels"][0],["11",["2024-02-01T23:00:00"]])
        self.assertEqual(renewal["levels"][0],["11",["2024-03-01T23:00:00"]])
        for row, charge in ((at,("100","20","120","3")),(above,("100","23","123","3")),
                            (renewal,("110","29.25","139.25","4.25"))):
            self.assertEqual(tuple(row[k] for k in ("base_charge","usage_charge","charge","marginal")),charge)
            self.assertEqual(row["tariff_status"],"Active")
        self.assertEqual(at["average"],"12")
        for p,cpc,expected,active in ((ZERO,"CPC-B","100","Active"),(INACTIVE,"CPC-A","0","Known inactive")):
            result=shown_by_key["2024-01",cpc,p]
            self.assertEqual(result["levels"][0][0],"0")
            self.assertEqual(result["charge"],expected)
            self.assertEqual(result["usage_charge"],"0")
            self.assertEqual(result["tariff_status"],active)
            self.assertEqual(result["marginal"],"2" if active=="Active" else "0")
            self.assertIsNone(result["average"])
        excluded=shown_by_key["2024-01","CPC-A",EXCLUDED]
        self.assertEqual((excluded["levels"],excluded["tariff_status"]),([],"Fully excluded"))
        self.assertNotIn("tier_details",excluded)
        self.assertNotIn(EXCLUDED,shown["monthly_comparison"]["prices"]["2024-01"]["CPC-A"])
        self.assertNotIn("tier_details",shown_by_key["2024-01","CPC-A",OMITTED])
        self.assertNotIn("charge",excluded)
        self.assertNotIn("charge",shown_by_key["2024-01","CPC-A",OMITTED])
        self.assertEqual(shown_by_key["2024-01","CPC-A",FLAT]["charge"],"7")
        self.assertEqual(shown_by_key["2024-02","CPC-A",FLAT]["charge"],"8")
        self.assertEqual(public_by_key["2024-01","CPC-A",AT_TIER]["levels"],at["levels"])
        for row in public_by_key.values():
            self.assertFalse(set(row)&{"charge","base_charge","usage_charge","average","marginal","tariff_basis","tariff_status","tier_details","target_available"})
        legacy=next(p for p in raw["peaks"] if (p["product"],p["cpc"])==(AT_TIER,"CPC-A"))
        self.assertEqual(legacy["estimated_period_peak_charge"],"11")
        omitted=next(p for p in raw["peaks"] if (p["product"],p["cpc"])==(OMITTED,"CPC-A"))
        self.assertEqual(omitted["estimated_period_peak_charge"],"77")

    def test_missing_capacity_does_not_charge_an_observed_active_peak(self):
        with TemporaryDirectory() as temp, build(Path(temp),gap=True) as archive:
            _, model=document(archive)
        rows=data_by_key(model)
        affected=rows["2024-02","CPC-A",AT_TIER]
        self.assertEqual(affected["levels"][0][0],"11")
        self.assertEqual(affected["missing_capacity"],1)
        self.assertNotIn(AT_TIER,model["monthly_comparison"]["prices"]["2024-02"].get("CPC-A",{}))
        self.assertEqual(affected["tariff_status"],"Incomplete usage evidence")
        self.assertFalse(affected.keys()&{"charge","base_charge","usage_charge","tier_details","target_available"})
        self.assertEqual(rows["2024-01","CPC-A",AT_TIER]["charge"],"120")
        self.assertEqual(rows["2024-02","CPC-B",ZERO]["charge"],"110.00")

    def test_unknown_activity_and_mvm_do_not_inherit_composite_prices(self):
        start=datetime(2025,1,1)
        hours=[dict(cpc="A",hour=(start+timedelta(hours=i)).isoformat(),complete=True,
                    lpar_means={"L":10},product_means={"P":10,"Q":10},
                    active_product_lpars={"P":["L"],"Q":["L"]}) for i in range(744)]
        hours[10]["product_means"].pop("Q")
        model={"cpcs":{"A":["L"]},"products":{"P":{},"Q":{}},"currency":"DEMO",
               "evaluation_cost_tables":{"Rated":{"P":rule(),"Q":rule()}},
               "monthly_cost_table_events":{"2025-01":"Rated"},
               "mvm":{"families":{"Product family":["P","Q"]},"cpc_months":{"A":["2025-01"]}}}
        comparison={}
        _,p,q=monthly.build({"hours":hours},model,True,comparison=comparison)[0]["rows"]
        self.assertTrue(p["mvm_version"])
        self.assertEqual(comparison["prices"],{})
        self.assertEqual(p["tariff_status"],"Withheld (modeled MVM)")
        self.assertFalse(p.keys()&{"charge","base_charge","usage_charge","tier_details","target_available"})
        model.pop("mvm")
        _,p,q=monthly.build({"hours":hours},model,True)[0]["rows"]
        self.assertEqual(p["charge"],"120")
        self.assertEqual((q["unknown_activity"],q["tariff_status"]),(1,"Incomplete usage evidence"))
        self.assertFalse(q.keys()&{"charge","base_charge","usage_charge","tier_details","target_available"})
        model["products"]["P"]["bands"] = [{"up_to": None, "rate": "2"}]
        hours[0]["active_product_lpars"].pop("P")
        _,p,_=monthly.build({"hours":hours},model,True,comparison=comparison)[0]["rows"]
        self.assertEqual(p["tariff_status"],"Unknown eligible activity")
        self.assertEqual(comparison["prices"]["2025-01"]["A"]["P"]["Rated"],{"status":"Unknown eligible activity"})
        self.assertEqual(comparison["prices"]["2025-01"]["A"]["P"]["Model tariffs"],
                         {"status":"Unknown eligible activity"})
        self.assertNotIn("charge",p)

    def test_default_tiers_do_not_round_past_the_bound_at_a_ten_msu_peak(self):
        bound="9."+"9"*29
        with TemporaryDirectory() as temp:
            path=Path(temp)
            capture,config,mapping,activity=write_months(path)
            model=json.loads(config.read_text())
            model.pop("monthly_cost_table_events")
            model.pop("evaluation_cost_tables")
            model["products"][AT_TIER]["bands"]=[{"up_to":bound,"rate":"1"},{"up_to":None,"rate":"2"}]
            config.write_text(json.dumps(model))
            for prices in (True,False):
                with build_report(path/"default.zip",capture,config,mapping,["--activity",str(activity)],prices) as archive:
                    html,data=document(archive)
                row=data_by_key(data)["2024-01","CPC-A",AT_TIER]
                self.assertEqual(row["levels"][0][0],"10")
                if not prices:
                    self.assertNotIn(bound,html)
                    self.assertFalse(row.keys()&{"charge","tier_details","target_available"})
                    continue
                first,last=row["tier_details"]
                self.assertEqual((first["upper"],first["quantity"],first["charge"]),(bound,bound,bound))
                self.assertEqual((last["lower"],Decimal(last["quantity"]),Decimal(last["charge"])),
                                 (bound,Decimal("1e-29"),Decimal("2e-29")))
                self.assertEqual(row["charge"],"10."+"0"*28+"1")
                self.assertEqual(Decimal(row["marginal"]),2)

    def test_fractional_tiers_keep_exact_quantities_and_charge_only_the_current_peak(self):
        peak=Decimal("1.25000000000000000001")
        config={BASE:"9007199254740993", "bands":[
            {"up_to":"0.25","rate":"0"},
            {"up_to":"1.25","rate":"2.50"},
            {"up_to":None,"rate":"100000000000000000000"}]}
        details=[]
        metrics=composite_metrics(peak,config,True,details=details)
        self.assertEqual(Decimal(metrics["charge"]),Decimal("9007199254740996.50"))
        self.assertEqual([Decimal(t["quantity"]) for t in details],[Decimal("0.25"),1,Decimal("1e-20")])
        self.assertEqual([Decimal(t["charge"]) for t in details],[0,Decimal("2.50"),1])
        self.assertEqual([t["upper"] for t in details],["0.25","1.25",None])

    def test_invalid_scope_precise_inputs_and_exact_terminating_average(self):
        terms={"P":rule()}
        default=dict(products={"P":{}},currency="D",evaluation_cost_tables={"R":terms},
                     monthly_cost_table_events={"2024-01":"R"})
        for patch in ({ "monthly_cost_table_events":{} },
                      { "products":{"P":rule()} },
                      { "aggregate_groups":[{BASE:"2"}] }):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                catalog({**default,**patch})
        for invalid in (rule("-1"),rule("0","2","-1"),{"flat_if_active":"-1"},
                        {"bands":[{"up_to":"5","rate":"2"},{"up_to":"4","rate":"0"},{"up_to":None,"rate":"3"}]},
                        rule("1e3"),rule(1.5),rule(True),rule("100",first=1.1),
                        rule("100",extra="NaN"),{**rule(),"flat_if_active":"7"},
                        {BASE:"10","bands":[{"up_to":10,"rate":1}]},
                        {BASE:"10","bands":[{"up_to":None,"rate":1},{"up_to":None,"rate":1}]}):
            with self.subTest(rule=invalid), self.assertRaises(ValueError):
                catalog({**default,"evaluation_cost_tables":{"R":{"P":invalid}}})
        value="90071992547409930000000000001.00000000000000000007"
        large=rule(value,"0.00000000000000000002","2")
        charge=composite_metrics(Decimal(1),large,True)
        self.assertEqual(charge["charge"],"90071992547409930000000000001.00000000000000000009")
        self.assertEqual(charge["charge"],charge["average"])
        self.assertEqual(charge["marginal"],"0.00000000000000000002")
        self.assertEqual(catalog({**default,"evaluation_cost_tables":{"R":{"P":rule(9007199254740993)}}})[0]["R"]["P"][BASE],
                         "9007199254740993")

    @unittest.skipUnless(BROWSER,"requires browser acceptance")
    def test_ordinary_monthly_view_and_csv_show_same_components_following_usage_month(self):
        extra={"A precise":{AT_TIER:{"flat_if_active":"9007199254740993.00000000000000000001"}},
               "B precise":{AT_TIER:{"flat_if_active":"9007199254740993.00000000000000000002"}},
               "Cleared":{AT_TIER:{"flat_if_active":None}}}
        with TemporaryDirectory() as temp:
            path=Path(temp)
            capture,config,mapping,activity=write_months(path)
            model=json.loads(config.read_text())
            model["evaluation_cost_tables"].update(extra)
            plateau=rule("0","0","2")
            plateau["bands"][0]["up_to"]="9."+"9"*29
            model["evaluation_cost_tables"][FIRST][ABOVE]=plateau
            model["products"][AT_TIER]["bands"]=[{"up_to":"9."+"9"*29,"rate":"1"},{"up_to":None,"rate":"2"}]
            config.write_text(json.dumps(model))
            with build_report(path/"compare.zip",capture,config,mapping,["--activity",str(activity)],True) as archive:
                page,_=document(archive)
        probe="""<script>
const get=id=>document.getElementById(id);
const changed=(hash,action)=>new Promise((resolve,reject)=>{
  const timeout=setTimeout(()=>reject(new Error(location.hash)),5000);
  function next(){if(location.hash!==hash)return; clearTimeout(timeout);removeEventListener('hashchange',next);resolve()}
  addEventListener('hashchange',next); action();
});
(async()=>{
 let captured; const make=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{captured=blob;return make(blob)};HTMLAnchorElement.prototype.click=function(){};
 const grab=async()=>{
   get('monthCsv').click();
   const rows=[...document.querySelectorAll('#monthReport tbody tr')].map(row=>[...row.cells].map(c=>c.textContent));
   return {csv:await captured.text(), rows,note:!get('monthCompositeNote').hidden,scope:get('monthScope').textContent};
 };
 await changed('#monthly',()=>document.querySelector('[data-view="monthly"]').click());
 const pricing=get('monthPricingScope');
 const detail=(product,cpc='CPC-A')=>{
   if(product){pricing.value=JSON.stringify([cpc,product]);pricing.dispatchEvent(new Event('change'))}
   if(!get('monthPricing').offsetWidth)throw new Error('Missing pricing panel');
   return {basis:get('monthPricingBasis').textContent,total:get('monthPricingTotal').textContent,
     rows:Array.from(get('monthPricingTiers').querySelectorAll('tbody tr'),r=>Array.from(r.cells,c=>c.textContent))};
 };
 const panel=get('monthComparison');
 panel.querySelector('summary').click();
 if(!get('monthPriceB').offsetWidth)throw new Error('Missing comparison');
 const compare=(a,b)=>{
   for(const [id,value] of [['monthPriceA',a],['monthPriceB',b]]){
     if(value){get(id).value=value;get(id).dispatchEvent(new Event('change'))}
   }
   return Array.from(get('monthComparisonResult').querySelectorAll('tbody tr'),r=>Array.from(r.cells,c=>c.textContent));
 };
 get('monthTarget').querySelector('summary').click();
 const input=get('monthCeiling');
 const target=value=>{
   if(!input.offsetWidth)throw new Error('Missing spending ceiling');
   input.value=value;input.dispatchEvent(new Event('input'));
   return get('monthTargetResult').textContent;
 };
 const zero=detail('ACTIVE-ZERO','CPC-B');zero.target=target('100');zero.prices=compare('Site scenario','Site renewal');
 await changed('#monthly?usage=2024-01&cpc=CPC-A',()=>document.querySelector('#monthCpcs input[value=CPC-B]').click());
 const inactive=detail('INACTIVE');inactive.prices=compare();inactive.target=target("10");
 const flat=detail('LEGACY-FLAT');flat.prices=compare();flat.targets=["6","7"].map(target);
 const missing=detail('NOT-IN-NAMED-TABLE');missing.prices=compare('Model tariffs','Site renewal');
 missing.target=target('500');
 detail('ABOVE-TIER');
 const plateau=['0','0.'+'0'.repeat(28)+'2'].map(target);
 detail('AT-TIER');
 target('135');
 const fractional=compare('Model tariffs','Site scenario');
 const prices=compare('Site scenario','Site renewal');
 const jan=await grab();jan.detail=detail();jan.prices=prices;jan.fractional=fractional;jan.plateau=plateau;
 jan.target=get('monthTargetResult').textContent;
 await changed('#monthly?usage=2024-02&cpc=CPC-A',()=>{get('usageMonth').value='2024-02';get('usageMonth').onchange()});
 const feb=await grab();feb.detail=detail();feb.prices=compare();
 feb.reversed=compare('Site renewal','Site scenario');
 feb.exact=compare('A precise','B precise');
 feb.cleared=compare('Cleared','Site scenario');
 feb.target=get('monthTargetResult').textContent;
 feb.targets=['109','110','134.99999999999999999999','139.25','999','-1','1e2',''].map(target);
 feb.after=(await grab()).csv;
 feb.fractionalPeak=monthlyTarget({levels:[['10.99999999999999999']],charge:'7'},'7','DEMO');
 await fetch('/result',{method:'POST',body:JSON.stringify({jan,feb,zero,inactive,flat,missing})});
})().catch(error=>navigator.sendBeacon('/result',JSON.stringify({error:String(error)})));
</script>"""
        got=run_browser_page(page+probe,BROWSER)
        self.assertIn("jan",got,got)
        self.assertIn("Maximum whole peak 10 MSU · Reduction from observed peak 0.99999999999999999 MSU",
                      got["feb"]["fractionalPeak"])
        self.assertEqual(got["feb"]["after"],got["feb"]["csv"])
        self.assertIn("Maximum whole peak 10 MSU",got["jan"]["target"])
        self.assertEqual(got["feb"]["target"],
                         "Maximum whole peak 10 MSU · Reduction from observed peak 1 MSU · Scenario charge 135 DEMO")
        self.assertIn("Even at 0 MSU the active product costs 110 DEMO",got["feb"]["targets"][0])
        for result,peak in zip(got["feb"]["targets"][1:5],[0,9,11,11]):
            self.assertIn(f"Maximum whole peak {peak} MSU",result)
        self.assertTrue(all("nonnegative decimal" in value for value in got["feb"]["targets"][5:7]))
        self.assertEqual(got["feb"]["targets"][-1],"")
        self.assertIn("Maximum whole peak 9 MSU",got["jan"]["plateau"][0])
        self.assertIn("Maximum whole peak 10 MSU",got["jan"]["plateau"][1])
        self.assertIn("0."+"0"*28+"2 DEMO",got["jan"]["plateau"][1])
        self.assertIn("Maximum whole peak 0 MSU",got["zero"]["target"])
        self.assertIn("No feasible target",got["flat"]["targets"][0])
        self.assertIn("Maximum whole peak 10 MSU",got["flat"]["targets"][1])
        for key in ("inactive","missing"):
            self.assertIn("Target unavailable",got[key]["target"])
        for key,expected in (("jan",["120","135.00","+15"]),("feb",["123","139.25","+16.25"]),
                             ("zero",["100","110.00","+10"]),("inactive",["0","0","0"]),
                             ("flat",["7","8","+1"]),("missing",["70","—","—"])):
            self.assertEqual([r[1] for r in got[key]["prices"]],expected)
        self.assertEqual([r[1] for r in got["jan"]["fractional"]],
                         ["10."+"0"*28+"1","120","+109."+"9"*29])
        self.assertEqual(got["feb"]["exact"][-1][1],"+0.00000000000000000001")
        self.assertEqual(got["feb"]["cleared"][0],["Cleared","—","Metric cleared"])
        self.assertEqual([r[1] for r in got["feb"]["cleared"]],["—","123","—"])
        self.assertEqual(got["missing"]["prices"][1],[NEXT,"—","No tariff"])
        self.assertEqual(got["feb"]["reversed"][-1][:2],["B minus A","-16.25"])
        self.assertEqual(got["jan"]["detail"]["rows"],[["0","10","10","2","20"],["10","No limit","0","3","0"]])
        self.assertEqual(got["feb"]["detail"]["rows"],[["0","10","10","2.50","25.00"],["10","No limit","1","4.25","4.25"]])
        for key,status,charge in (("zero","Active","100"),("inactive","Known inactive","0")):
            self.assertIn(status,got[key]["basis"])
            self.assertIn("Applied base "+charge+" DEMO",got[key]["total"])
            self.assertEqual([r[2] for r in got[key]["rows"]],["0","0"])
        self.assertEqual(got["flat"]["rows"],[])
        self.assertIn("Flat fee",got["flat"]["total"])
        self.assertEqual(got["missing"]["rows"],[])
        self.assertIn("Charge unavailable",got["missing"]["total"])
        for key,usage,billing,table,base,tiers,total in (
                ("jan","2024-01","2024-04",FIRST,"100","20","120"),
                ("feb","2024-02","2024-05",NEXT,"110","29.25","139.25")):
            state=got[key]
            self.assertIn(f"{usage} · CPC-A · AT-TIER · {table}",state["detail"]["basis"])
            self.assertEqual(state["detail"]["total"],f"Applied base {base} DEMO · Tiered usage {tiers} DEMO · Total {total} DEMO")
            row=next(item for item in read_export(state["csv"]) if item["CPC"]=="CPC-A" and item["Scope"]==AT_TIER)
            self.assertEqual([row[k] for k in ("Usage month","Billing month","Cost table","Applied base charge (DEMO)",
                                             "Tiered usage charge (DEMO)","Scenario charge (DEMO)")],
                             [usage,billing,table,base,tiers,total])
            shown=next(item for item in state["rows"] if item[:2]==["CPC-A",AT_TIER])
            self.assertIn(total,shown)
            self.assertIn("Active",shown)
            self.assertIn("Fixed base plus tiered usage",shown)
            self.assertIn(table,state["scope"])
            self.assertTrue(state["note"])

    @unittest.skipUnless(BROWSER,"requires browser acceptance")
    def test_ordinary_planning_respects_activity_shift_override_and_masking(self):
        with TemporaryDirectory() as temp, build(Path(temp),"planning") as shown, \
                build(Path(temp),"planning",prices=False,name="hidden") as masked:
            page=shown.read("planning.html").decode()
            raw=masked.read("planning.html").decode()
            self.assertNotIn(FIRST,raw)
            self.assertNotIn(NEXT,raw)
            self.assertIn('"exact_profiles": true',raw)
            self.assertNotIn('"cost_tables":',raw)
        probe="""<script>
const id=x=>document.getElementById(x);
const charge=product=>[...document.querySelectorAll('#policy-money tr')]
 .map(row=>[...row.cells].map(c=>c.textContent)).find(fields=>fields[0].endsWith(' / '+product)).slice(1);
const result={initial:charge('DEMO-REGISTERED'),inactive:charge('INACTIVE'),basis:id('policy-table-note').textContent};
function step(wl,operation,value){
 id('source').value=[...id('source').options].find(o=>JSON.parse(o.value)[2]===wl).value;
 id('op').value=operation;id('op').onchange();id('n').value=value;id('apply').click();
}
step('BATCH','shift','3');result.shifted=charge('DEMO-REGISTERED');
id('resetplan').click();step('BATCH','scale','0');step('ONLINE','scale','0');result.activeZero=charge('DEMO-REGISTERED');
id('policy-evaluation-table').value='Site renewal';id('policy-evaluation-table').onchange();
result.renewal=charge('DEMO-REGISTERED');fetch('/result',{method:'POST',body:JSON.stringify(result)});
</script>"""
        got=run_browser_page(page+probe,BROWSER)
        self.assertEqual(got["initial"],["330 DEMO","330 DEMO","330 DEMO","0 DEMO","0 DEMO"])
        self.assertEqual(got["inactive"],["0 DEMO","0 DEMO","0 DEMO","0 DEMO","0 DEMO"])
        self.assertIn(FIRST,got["basis"])
        self.assertEqual(got["shifted"][2],"210 DEMO")
        self.assertEqual(got["activeZero"][2],"100 DEMO")
        self.assertEqual(got["renewal"][2],"110 DEMO")

    @unittest.skipUnless(BROWSER,"requires browser acceptance")
    def test_exact_planning_roundtrip_preserves_scale_lexeme_and_tier_boundary(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)
            profiles,activity=path/"profile.csv",path/"activity.csv"
            start=datetime(2025,2,1,20)
            end=start+timedelta(hours=5)
            lines=["cpc,lpar,hour,workload,msu"]
            activity_lines=["cpc,lpar,hour,product,active"]
            control={"hours":[]}
            for i in range(5):
                local=(start+timedelta(hours=i)).isoformat()
                utc=(start+timedelta(hours=i+4)).isoformat()+"+00:00"
                lines += [f"A,L,{utc},BATCH,0.1",f"A,L,{utc},ONLINE,0.2"]
                activity_lines += [f"A,L,{local},P,1"]
                control["hours"].append(dict(cpc="A",lpar="L",hour_utc=utc,hour_local=local))
            profiles.write_text("\n".join(lines))
            activity.write_text("\n".join(activity_lines))
            tariff={BASE:"1","bands":[{"up_to":"0.3","rate":"1"},{"up_to":None,"rate":"1000000000000000000"}]}
            model=dict(start=start.isoformat(),end=end.isoformat(),usage_period="bmc",cpcs={"A":["L"]},
                       products={"P":{}},currency="D",
                       planning_bounds_utc={"start":"2025-02-02T00:00:00+00:00","end":"2025-02-02T05:00:00+00:00"},
                       evaluation_cost_tables={"A": {"P":tariff},"Next":{"P":{**tariff,BASE:"2"}}},
                       monthly_cost_table_events={"2025-01":"A","2025-02":"Next"})
            page=planning.render(profiles,products=product_context(model,activity,include_prices=True,control=control))
        probe="""<script>
(async()=>{
 const id=x=>document.getElementById(x);
 const money=()=>[...document.querySelector('#policy-money tr').cells].map(c=>c.textContent).slice(1);
 const initial=money();
 id('op').value='scale';id('op').onchange();id('n').value='100.000000000000001';id('apply').click();
 const edited=money();
 let blob;URL.createObjectURL=v=>{blob=v;return 'blob:test'};HTMLAnchorElement.prototype.click=function(){};
 id('download').click();
 const exported=JSON.parse(await blob.text());
 id('resetplan').click();openSavedPlan(exported);
 const restored=money();
 id('policy-usage').value='2025-02';id('policy-usage').onchange();
 const feb=money(), note=id('policy-table-note').textContent,modelPeriod=id('policy-period').textContent;
 const tiny='0.'+'0'.repeat(120)+'1', source=exported.steps[0].key;
 const scaled=Array.from({length:3},()=>({n:tiny,op:'scale',key:source}));
 const shift={n:1,op:'shift',key:source};
 openSavedPlan({...exported,steps:[...scaled,shift]});
 const refused=id('error').textContent, remaining=id('steps').children.length;
 fetch('/result',{method:'POST',body:JSON.stringify({initial,edited,restored,feb,input:exported.steps[0].n,
   note,modelPeriod,refused,remaining})});
})().catch(e=>navigator.sendBeacon('/result',JSON.stringify({error:String(e)})));
</script>"""
        got=run_browser_page(page+probe,BROWSER)
        self.assertIn("initial",got,got)
        self.assertEqual(got["initial"],["1.3 D","1.3 D","1.3 D","0 D","0 D"])
        self.assertEqual(got["edited"],["1.3 D","1.3 D","2.3 D","0 D","1 D"])
        self.assertEqual(got["input"],"100.000000000000001")
        self.assertEqual(got["restored"],got["edited"])
        self.assertEqual(got["feb"],["2.3 D","2.3 D","3.3 D","0 D","1 D"])
        self.assertIn("Next",got["note"])
        self.assertIn("2025-02-02 00:00:00 inclusive",got["modelPeriod"])
        self.assertIn("Nonzero work would leave the supplied period",got["refused"])
        self.assertEqual(got["remaining"],1)
