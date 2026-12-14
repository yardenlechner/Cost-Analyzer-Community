"""EXCLUDE89 changes only the modeled captured-GP cost baseline, not plan activity."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_product_jobs import build_capture
from scenario_pricing import product_context
import planning
from smf70 import iter_records
from smf89 import rows
from test_product_export_browser import run_browser_page

EXAMPLES = Path(__file__).resolve().parent / "examples"
CONFIG = EXAMPLES / "planning-exclude89-model.json"
CAPTURE = EXAMPLES / "gp-control.rdw"
MAP = EXAMPLES / "committee-job-map.csv"
DECLARED = "DEMO-DECLARED"
REGISTERED = "DEMO-REGISTERED"
CPC = "3931-02-0000000000000001"
A, B = "DEMOA1", "DEMOA2"


def model():
    return json.loads(CONFIG.read_text())


def report(temp, config, *, capture=CAPTURE, mapping=MAP, prices=True):
    path = temp / "settings.json"
    path.write_text(json.dumps(config))
    out = temp / "report.zip"
    build([capture], out, path, mapping, derive_profiles=True, show_prices=prices)
    with ZipFile(out) as handle:
        return {name:handle.read(name) for name in handle.namelist()}


def payload(report):
    return json.loads(re.search(r"^const data=(.+);$",report["planning.html"].decode(),re.M)[1])


def scope(data, name=DECLARED):
    return next(g for g in data["products"]["groups"] if g["product"] == name)


def boundary_profiles(root, *, include_prices):
    first = datetime(2025,2,1,20)
    local = [first+timedelta(hours=i) for i in range(9)]
    utc = [(t-timedelta(hours=2)).replace(tzinfo=timezone.utc) for t in local]
    site = model()
    site.update(start=local[0].isoformat(),end=(local[-1]+timedelta(hours=1)).isoformat(),
        planning_bounds_utc={"start":utc[0].isoformat(),"end":(utc[-1]+timedelta(hours=1)).isoformat()},
        monthly_cost_table_events={"2025-02":"Alternate"},
        mvm={"families":{"Family":[REGISTERED,DECLARED]},"cpc_months":{CPC:["2025-01"]}})
    site["exclude89"][0].update(start="2025-02-01T23:00:00",resume="2025-02-02T00:00:00")
    control={"hours":[dict(cpc=CPC,lpar=A,hour_utc=u.isoformat(),hour_local=t.isoformat()) for u,t in zip(utc,local)]}
    activity=root/"activity.csv"
    activity.write_text("cpc,lpar,hour,product,active\n"+"".join(
        f"{CPC},{A},{t.isoformat()},{p},1\n" for t in local for p in site["products"]))
    profiles=root/"hourly.csv"
    profiles.write_text("cpc,lpar,hour,workload,msu\n"+"".join(f"{CPC},{A},{t.isoformat()},ONLINE,20\n" for t in utc))
    return product_context(site,activity,control=control,include_prices=include_prices), profiles


class PlanningExclusions(unittest.TestCase):
    def test_standard_capture_keeps_raw_measurements_series_and_membership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scoped = report(root, model())
            original = model()
            original.pop("exclude89")
            plain = report(root, original)
            hidden = report(root, model(), prices=False)
        for name in ("intervals.csv","activity.csv","product-audit.csv","hourly-workloads.csv","hourly-msu.json"):
            self.assertEqual(plain[name],scoped[name],name)
        data = payload(scoped)
        self.assertEqual(payload(plain)["series"],data["series"])
        declared = scope(data)
        self.assertEqual(declared["membership"], [[A]]*8)
        self.assertEqual(scope(payload(plain),REGISTERED)["membership"],scope(data,REGISTERED)["membership"])
        self.assertEqual([e["status"] for e in declared["baseline"]], ["excluded"]*3+["unchanged"]*2)
        self.assertEqual(declared["baseline"][0],dict(status="excluded",members=None,withheld=[A],rules=[1]))
        self.assertEqual(data["hours"][3],"2025-01-10T09:00:00+00:00")
        policy=data["products"]["planning_policy"]
        self.assertEqual(policy["endpoint_hours_local"][0],"2025-01-10T11:00:00")
        self.assertEqual(policy["months"][0]["usage_period"],"bmc")
        self.assertNotEqual(data["model_digest"],payload(plain)["model_digest"])
        suppressed=payload(hidden)
        self.assertNotIn("currency", suppressed["products"])
        self.assertNotIn("cost_tables", suppressed["products"])
        self.assertNotIn("cost_table", suppressed["products"]["planning_policy"]["months"][0])
        self.assertNotIn("Alternate",hidden["planning.html"].decode())
        self.assertEqual(suppressed["series"],data["series"])

    def test_irrelevant_rules_and_mvm_keep_legacy_context_and_replay_identity(self):
        original = model()
        original.pop("exclude89")
        disabled=model()
        disabled["exclude89"][0]["active"]=False
        outside=model()
        outside["exclude89"][0].update(start="2025-01-10T08:00:00",resume="2025-01-10T11:00:00")
        nonmatch=model()
        nonmatch["exclude89"][0].update(products=[REGISTERED],start="2025-01-10T12:00:00",
                                        resume="2025-01-10T16:00:00")
        nonmatch["cpcs"][CPC].append(B)
        nonmatch["exclude89"][0]["lpars"]=[B]
        # Capture contains both members; for DECLARED it proves B is inactive.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            legacy = payload(report(directory, original))
            mvm = json.loads(json.dumps(original))
            mvm["mvm"] = {"families":{"Family":[REGISTERED,DECLARED]},"cpc_months":{CPC:["2025-02"]}}
            for config in (disabled,outside,mvm):
                self.assertEqual(payload(report(directory,config)),legacy)
            build_capture(directory,derive_profiles=True)
            two = json.loads((directory/"config.json").read_text())
            two["products"][DECLARED]["activity"]={"type":"no89","members":[{"cpc":CPC,"lpar":A}]}
            unfiltered = payload(report(directory,two,capture=directory/"two-lpars.rdw",mapping=directory/"map.csv"))
            two["exclude89"]=[dict(nonmatch["exclude89"][0],products=[DECLARED])]
            self.assertEqual(payload(report(directory,two,capture=directory/"two-lpars.rdw",mapping=directory/"map.csv")),
                             unfiltered)

    def test_partial_capture_retains_other_contributor_and_overlap_applies_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            build_capture(directory,derive_profiles=True)
            config=json.loads((directory/"config.json").read_text())
            config["exclude89"]=model()["exclude89"]*2
            files=report(directory,config,capture=directory/"two-lpars.rdw",mapping=directory/"map.csv")
        declared=scope(payload(files))
        self.assertEqual(declared["membership"],[[A,B]]*8)
        self.assertEqual(declared["baseline"][0],dict(members=[B],status="partial",withheld=[A],rules=[1,2]))

    def test_unknown_activity_is_not_excluded_or_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            capture=root/"unknown.rdw"
            with CAPTURE.open("rb") as source, capture.open("wb") as output:
                for raw in iter_records(source):
                    if raw[5]==89 and next(rows(raw))[2]=="2025-01-10T11:00:00":
                        raw=bytearray(raw)
                        raw[int.from_bytes(raw[44:48],"big")+72]=0x80
                    output.write(raw)
            config=model()
            config["exclude89"][0]["products"]=[REGISTERED]
            files=report(root,config,capture=capture)
            unaligned=model()
            unaligned.update(start="2025-01-10T09:00:00",end="2025-01-10T17:00:00")
            shifted=payload(report(root,unaligned))
        record=scope(payload(files),REGISTERED)
        self.assertIsNone(record["membership"][3])
        self.assertEqual(record["baseline"][0],{"status":"unknown_activity","members":None,"rules":[1]})
        self.assertEqual(scope(shifted)["baseline"][0],{"status":"unknown_clock","members":None})

    def test_site_usage_tariff_lookup_mvm_and_utc_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, _ = boundary_profiles(Path(tmp), include_prices=True)
        policy=result["planning_policy"]
        self.assertEqual(policy["endpoint_months"],["2025-01"]+["2025-02"]*5)
        self.assertEqual([m["cost_table"] for m in policy["months"]],["Model tariffs","Alternate"])
        self.assertEqual(policy["endpoint_hours_local"][:2],["2025-02-01T23:00:00","2025-02-02T00:00:00"])
        declared=scope({"products":result})
        self.assertEqual([x["status"] for x in declared["baseline"][:2]],["excluded","unchanged"])
        self.assertEqual(declared["membership"][3:5],[[A],[A]])
        self.assertEqual(declared["mvm_months"],["2025-01"])


@unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
class PlanningExclusionsBrowser(unittest.TestCase):
    def test_noop_edit_ties_price_override_export_restore_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            config=model()
            config["products"]["Never active"]={"activity":{"type":"no89","members":"NONE"},
                "flat_if_active":"8"}
            config["products"]["Untariffed"]={"activity":{"type":"no89","members":"ALL"}}
            config["products"]["All excluded"]={"activity":{"type":"no89","members":"ALL"},
                "flat_if_active":"19"}
            config["exclude89"].append(dict(config["exclude89"][0],products=["All excluded"],
                resume="2025-01-10T16:00:00"))
            page=report(Path(tmp),config)["planning.html"].decode()
        probe="""<script>
const ship=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
(async()=>{
 const id=x=>document.getElementById(x);
 const cells=(section,product)=>[...document.querySelectorAll('#'+section+' tr')]
   .map(row=>[...row.cells].map(c=>c.textContent)).find(fields=>fields[0].endsWith(' / '+product));
 const summary=product=>cells('policy-peaks',product);
 const price=product=>cells('policy-money',product);
 const declared=()=>summary('DEMO-DECLARED'), charge=()=>price('DEMO-DECLARED');
 const result={before:declared(),money:charge(),allExcluded:[summary('All excluded'),price('All excluded')],
   inactive:[summary('Never active'),price('Never active')],unpriced:price('Untariffed')};
 id('policy-details').open=true;
 id('policy-scope').value='1';id('policy-scope').onchange();
 result.evidence=[...document.querySelectorAll('#policy-hours tr')].map(r=>[...r.cells].map(c=>c.textContent));
 const selectWorkload=(name,op,value)=>{
   id('source').value=[...id('source').options].find(o=>JSON.parse(o.value)[2]===name).value;
   id('op').value=op;id('op').onchange();id('n').value=String(value);id('apply').click();
 };
 const original=id('source').value;
 selectWorkload('BATCH','shift',3);
 result.edited=[declared(),charge(),cells('policy-peaks','DEMO-REGISTERED')];
 const blobs=new Map(),url=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const address=url(blob);blobs.set(address,blob);return address};
 let saved;
 HTMLAnchorElement.prototype.click=function(){if(this.download==='workload-plan.json')saved=blobs.get(this.href).text()};
 id('policy-evaluation-table').value='Alternate';id('policy-evaluation-table').onchange();
 result.alternate=charge();
 id('download').click();const json=await saved;result.saved=JSON.parse(json);
 id('resetplan').click();id('policy-evaluation-table').value='';id('policy-evaluation-table').onchange();
 const status=new Promise((resolve,reject)=>{
   const trace=new MutationObserver(()=>{if(id('planstatus').textContent.includes('restored')){trace.disconnect();resolve()}});
   trace.observe(id('planstatus'),{childList:true,subtree:true});setTimeout(()=>reject(new Error('restore did not complete')),4000);
 });
 const source=new DataTransfer();
 source.items.add(new File([json],'workload-plan.json',{type:'application/json'}));
 id('openplan').files=source.files;id('openplan').dispatchEvent(new Event('change'));await status;
 result.restored=[declared(),charge(),id('policy-evaluation-table').value];
 id('resetplan').click();id('source').value=original;
 selectWorkload('BATCH','scale',0);selectWorkload('ONLINE','scale',0);
 result.ties=declared();
 ship(result);
})().catch(e=>ship({error:String(e)}));
</script>"""
        got=run_browser_page(page+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("before",got,got)
        self.assertEqual(got["before"][1:7],["80","37.5","80","2025-01-10 10:00","2025-01-10 13:00","2025-01-10 10:00"])
        self.assertEqual(got["money"][1:],["210 DEMO","82.5 DEMO","210 DEMO","-127.5 DEMO","0 DEMO"])
        self.assertEqual(got["edited"][0][1:4],["80","37.5","57.5"])
        self.assertEqual(got["edited"][1][1:],["210 DEMO","82.5 DEMO","142.5 DEMO","-127.5 DEMO","-67.5 DEMO"])
        self.assertEqual(got["edited"][2][1:4],["80","80","40"])
        self.assertEqual(got["evidence"][0],["2025-01-10 11:00:00","2025-01-10 10:00",A,"80","Fully excluded","80","Fully excluded · rules 1 · withheld "+A])
        self.assertEqual(got["evidence"][3][3:6],["37.5","37.5","37.5"])
        self.assertEqual(got["allExcluded"][1][1:],["19 DEMO","Fully excluded","19 DEMO","—","0 DEMO"])
        self.assertEqual(got["inactive"][0][1:7],["0","0","0","—","—","—"])
        self.assertEqual(got["inactive"][1][1:],["0 DEMO"]*5)
        self.assertEqual(got["unpriced"][1:],["No tariff","No tariff","No tariff","—","—"])
        self.assertEqual(got["alternate"][1:],["240 DEMO","112.5 DEMO","172.5 DEMO","-127.5 DEMO","-67.5 DEMO"])
        self.assertEqual(got["restored"],[got["edited"][0],got["alternate"],"Alternate"])
        self.assertEqual(got["saved"]["evaluation_table"],"Alternate")
        self.assertEqual(got["saved"]["usage_month"],"2025-01")
        self.assertEqual(got["saved"]["steps"][0]["n"],3)
        self.assertEqual(got["ties"][3],"0")
        self.assertEqual(got["ties"][6],", ".join(f"2025-01-10 {x}:00" for x in range(10,15)))

    def test_mvm_price_suppression_and_effective_table_on_actual_browser(self):
        probe="""<script>
const ship=payload=>navigator.sendBeacon('/result',JSON.stringify(payload));
try{
 const id=x=>document.getElementById(x);
 const costs=()=>[...id('policy-money').rows].map(r=>[...r.cells].map(c=>c.textContent));
 const peaks=()=>[...id('policy-peaks').rows].map(r=>[...r.cells].map(c=>c.textContent));
 const January=[id('policy-period').textContent,costs(),peaks()];
 id('policy-usage').value='2025-02';id('policy-usage').onchange();
 ship({January,February:[id('policy-period').textContent,costs(),peaks()],pricingHidden:id('policy-pricing').hidden});
}catch(e){ship({error:String(e)})}
</script>"""
        with tempfile.TemporaryDirectory() as tmp:
            for show in (False,True):
                with self.subTest(show_prices=show):
                    context, profiles = boundary_profiles(Path(tmp),include_prices=show)
                    page=planning.render(profiles,products=context)
                    got=run_browser_page(page+probe,os.environ["COST_ANALYZER_TEST_BROWSER"])
                    self.assertIn("January",got,got)
                    self.assertEqual(got["pricingHidden"],not show)
                    self.assertIn("2025-01-02 00:00:00",got["January"][0])
                    self.assertIn("2025-03-02 00:00:00",got["February"][0])
                    self.assertEqual(got["January"][2][1][1:4],["20","Fully excluded","20"])
                    self.assertEqual(got["February"][2][1][1:4],["20","20","20"])
                    if show:
                        self.assertEqual(got["January"][1][1][1:4],["Withheld (modeled MVM)"]*3)
                        self.assertEqual(got["February"][1][1][1:4],["60 DEMO"]*3)
                    else:
                        self.assertEqual(got["January"][1]+got["February"][1],[])
