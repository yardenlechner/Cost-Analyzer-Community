"""Exercise the optional CPC comparison in actual CLI-built summary reports."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.make_base_tier_pricing_demo import END, HOUR, SYSTEMS, hourly_record, write_months
from test_base_tier_pricing import BROWSER, build, build_report, document, run_browser_page


def competing_hour(path):
    capture, config, mapping, activity = write_months(path)
    hour = END - 2 * HOUR
    data = capture.read_bytes()
    for system, value in zip(SYSTEMS, [30, 9]):
        data = data.replace(hourly_record(system, hour, 0), hourly_record(system, hour, value))
    capture.write_bytes(data)
    key = f"CPC-A,DEMOA2,{hour.isoformat()},AT-TIER,"
    activity.write_text(activity.read_text().replace(key + "0", key + "1"))
    model = json.loads(config.read_text())
    model["exclude89"].append(dict(cpc="CPC-A", products=["AT-TIER"], lpars=["DEMOA1"],
                                   start=hour.isoformat(), resume=(hour+HOUR).isoformat()))
    config.write_text(json.dumps(model))
    return build_report(path / "competing.zip", capture, config, mapping, ["--activity", str(activity)], True)


@unittest.skipUnless(BROWSER, "requires browser acceptance")
class MonthlyLparPrices(unittest.TestCase):
    def report(self, builder=build, **options):
        with TemporaryDirectory() as temp, builder(Path(temp), **options) as archive:
            page, _ = document(archive)
        result = run_browser_page(page + """<script>
(async()=>{
 const get=id=>document.getElementById(id);
 const change=action=>new Promise(resolve=>{
   addEventListener('hashchange',resolve,{once:true});
   action();
 });
 await change(()=>document.querySelector('[data-view="monthly"]').click());
 await change(()=>{get('usageMonth').value='2024-02';get('usageMonth').onchange()});
 const panel=get('monthImpact'),result=get('monthImpactResult'),input=get('monthImpactLimit');
 const send=data=>fetch('/result',{method:'POST',body:JSON.stringify(data)});
 const savings=get('monthSavingsResult');
 if(!panel.offsetWidth)return send({hidden:true,empty:!result.textContent&&!savings.textContent&&!d.monthly_comparison});
 get('monthComparison').querySelector('summary').click();
 const prices=()=>Array.from(savings.querySelectorAll('tbody tr'),tr=>Array.from(tr.cells,c=>c.textContent));
 panel.querySelector('summary').click();
 const select=(id,value)=>{get(id).value=value;get(id).dispatchEvent(new Event('change',{bubbles:true}))};
 const run=value=>{
   input.value=value;input.dispatchEvent(new Event('input',{bubbles:true}));
   if(result.textContent||savings.textContent)throw Error('Stale comparison');
   panel.querySelector('button').click();
   return Array.from(result.querySelectorAll('tbody tr'),tr=>Array.from(tr.cells,c=>c.textContent));
 };
 select('monthPricingScope','["CPC-A","AT-TIER"]');
 select('monthImpactLpar','DEMOA1');
 select('monthPriceA','Site scenario');
 select('monthPriceB','Site renewal');
 const rows=run('10'),scope=get('monthImpactStatus').textContent;
 const costs={normal:prices(),scope:get('monthSavingsScope').textContent};
 select('monthPriceA','Site renewal');
 costs.same=prices();
 select('monthPriceB','Site scenario');
 costs.reversed=prices();
 select('monthPriceA','Site scenario');
 select('monthPriceB','Site renewal');
 const zero=run('0');
 costs.zero=prices();
 const fraction=run('10.0000000000000000001');
 costs.fraction=prices();
 const invalid=run('-1'),message=get('monthImpactStatus').textContent;
 const excessive=run('1.1234567890123456789012345678');
 // The engine rounded 2/3 + 10 before exporting it. Rebuild the changed
 // hour in member order, including half-even rounding after each term.
 const measured='10.66666666666666666666666667';
 const hour={complete:true,lpar_means:{A:'0.6666666666666666666666666667',B:'10'},
   active_product_lpars:{P:['A','B']},product_means:{P:measured}};
 const row={...monthSelection().month.rows.find(r=>r.cpc==='CPC-A'&&r.product==='AT-TIER'),
   product:'P',levels:[[measured]],charge:'137.8333333333333333333333333475'};
 const precision=monthlyImpactRow(row,monthlyLimitedPeak([hour],'P','A','0'));
 const rounded=['0.000000000000000000000000005','0.000000000000000000000000015','1'].map(
   limit=>monthlyLimitedPeak([hour],'P','A',limit));
 hour.lpar_means.A='0.3333333333333333333333333333';
 hour.product_means.P='10.33333333333333333333333333';
 const near=monthlyLimitedPeak([hour],'P','A','0.3333333333333333333333333332');
 select('monthImpactLpar','DEMOA2');
 const other=run('9');
 select('monthImpactLpar','DEMOA1');
 for(const product of ['INACTIVE','LEGACY-FLAT','NOT-IN-NAMED-TABLE']){
   select('monthPricingScope',JSON.stringify(['CPC-A',product]));
   if(savings.textContent)throw Error('Stale savings after product change');
   if(product==='NOT-IN-NAMED-TABLE')select('monthPriceA','Model tariffs');
   run('10');
   costs[product]=prices();
 }
 select('monthPriceA','Site scenario');
 select('monthPricingScope','["CPC-B","ACTIVE-ZERO"]');
 const reset=[result.textContent,input.value,get('monthImpactLpar').value];
 const b=run('0');costs.activeZero=prices();
 await change(()=>{get('usageMonth').value='2024-01';get('usageMonth').onchange()});
 return send({costs,rows,scope,zero,fraction,invalid,message,excessive,precision,rounded,near,other,reset,b,cleared:!result.textContent&&!savings.textContent});
})().catch(error=>navigator.sendBeacon('/result',JSON.stringify({error:String(error)})));
</script>""", BROWSER)
        self.assertNotIn('error', result)
        return result

    def test_all_products_on_selected_cpc(self):
        got = self.report()
        self.assertEqual(got["scope"], "2024-02 · CPC-A · DEMOA1 · 10 MSU · Site renewal · DEMO")
        costs = got["costs"]
        self.assertEqual(costs["scope"], "2024-02 · CPC-A · AT-TIER · DEMOA1 ≤ 10 MSU · 11 → 10 MSU · DEMO")
        self.assertEqual(costs["normal"], [["Site scenario","123","120","3",""],
                                           ["Site renewal","139.25","135","4.25",""]])
        self.assertEqual(costs["same"], [])
        self.assertEqual(costs["reversed"], costs["normal"][::-1])
        self.assertEqual(costs["fraction"][1][2:4], ["135.000000000000000000425","4.249999999999999999575"])
        self.assertEqual(costs["zero"][1][2:4], ["110","29.25"])
        self.assertEqual(costs["INACTIVE"][0][1:], ["0","0","0","Known inactive"])
        self.assertEqual(costs["LEGACY-FLAT"][1][1:], ["8","8","0",""])
        self.assertEqual(costs["activeZero"][1][1:], ["110.00","110.00","0",""])
        self.assertEqual(costs["NOT-IN-NAMED-TABLE"], [["Model tariffs","77","70","7",""],
                                                      ["Site renewal","—","—","—","No tariff"]])
        self.assertCountEqual(got["rows"], [
            ["AT-TIER","11","10","139.25","135","-4.25",""],
            ["ABOVE-TIER","10","10","135.00","135.00","0",""],
            ["LEGACY-FLAT","11","10","8","8","0",""],
            ["NOT-IN-NAMED-TABLE","11","10","—","—","—","No tariff in this table"],
            ["INACTIVE","0","0","0","0","0",""],
            ["ACTIVE-ZERO","0","0","0","0","0",""],
            ["EXCLUDED","—","—","—","—","—","Fully excluded"],
        ])
        self.assertIn(["AT-TIER","11","0","139.25","110","-29.25",""], got["zero"])
        self.assertIn(["LEGACY-FLAT","11","0","8","8","0",""], got["zero"])
        self.assertIn(["AT-TIER","11","10.0000000000000000001","139.25","135.000000000000000000425",
                       "-4.249999999999999999575",""], got["fraction"])
        self.assertEqual(got["invalid"], [])
        self.assertEqual(got["excessive"], [])
        self.assertEqual(got["precision"][2:6], ["10", "137.8333333333333333333333333475", "135",
                                                  "-2.8333333333333333333333333475"])
        self.assertEqual(got["near"], "10.33333333333333333333333333")
        self.assertEqual(got["rounded"], ["10", "10.00000000000000000000000002", "10.66666666666666666666666667"])
        self.assertIn("nonnegative", got["message"])
        self.assertIn(["ABOVE-TIER","10","9","135.00","132.5","-2.5",""], got["other"])
        self.assertEqual(got["reset"], ["","","DEMOB1"])
        self.assertIn(["ACTIVE-ZERO","0","0","110.00","110.00","0",""], got["b"])
        self.assertTrue(got["cleared"])

    def test_second_hour_wins_with_exclusion_and_changing_scope(self):
        # At 22:00 both LPARs are active, but only DEMOA2's 9 MSU count.
        # At 23:00 only DEMOA1 is active, with 11 MSU before the limit.
        got = self.report(competing_hour)
        self.assertIn(["AT-TIER","11","9","139.25","132.5","-6.75",""], got["zero"])

    def test_missing_hour_and_visibility(self):
        gap = self.report(gap=True)
        self.assertIn(["AT-TIER","11","10","—","—","—","Incomplete usage evidence"], gap["rows"])
        self.assertEqual(gap["costs"]["normal"], [])
        self.assertEqual(self.report(prices=False), {"hidden":True, "empty":True})
