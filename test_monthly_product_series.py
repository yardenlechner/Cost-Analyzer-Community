"""Exercise the normal Monthly Summary's hourly evidence and visual controls."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from analyze import run
from cost_analyzer import build
from dashboard import render
from test_product_export_browser import run_browser_page

EXAMPLES = Path(__file__).parent / "examples"
PROBE = r"""<script>
(async () => {
 const $id=id=>document.getElementById(id);
 const text=id=>$id(id).textContent;
 const readRows=id=>Array.from($id(id).querySelectorAll('tbody tr'),
   row=>Array.from(row.cells,c=>c.textContent));
 const choose=(id,value)=>{
   $id(id).value=value;
   $id(id).dispatchEvent(new Event('change',{bubbles:true}));
 };
 const afterHash=change=>new Promise(resolve=>{
   addEventListener('hashchange',resolve,{once:true});
   change();
 });
 const hour=(day,h)=>choose('monthSeriesHour','2025-01-'+day+'T'+h+':00:00');
 const scope=(cpc,product)=>choose('monthSeriesScope',JSON.stringify([cpc,product]));
 const legend=()=>Array.from($id('monthSeriesLegend').children,li=>li.textContent);
 const paths=()=>Array.from($id('monthSeriesChart').querySelectorAll('path'),node=>node.getAttribute('d'));
 const snapshot=()=>({
   hour:$id('monthSeriesHour').value,
   title:text('monthSeriesDetailTitle'),
   totals:Array.from($id('monthSeriesTotals').querySelectorAll('dd'),node=>node.textContent),
   rows:readRows('monthSeriesDetail'),
   legend:legend(),
   paths:paths()
 });
 await afterHash(()=>document.querySelector('nav button[data-view="monthly"]').click());
 @@CHECK@@
 await fetch('/result',{method:'POST',body:JSON.stringify(out)});
})().catch(error=>fetch('/result',{method:'POST',body:JSON.stringify({error:String(error)})}));
</script>"""


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
class MonthlyProductSeries(unittest.TestCase):
    def check(self, page, script):
        outcome = run_browser_page(page + PROBE.replace("@@CHECK@@", script),
                                   os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertTrue(outcome, "The browser did not return the inspection")
        self.assertNotIn("error", outcome, outcome)
        return outcome

    def fixture(self, excluded=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = json.loads((EXAMPLES / ("exclude89-model.json" if excluded else "evidence-model.json")).read_text())
            model["end"] = "2025-01-10T13:00:00"
            if excluded:
                model["exclude89"].append(dict(model["exclude89"][0], lpars="*ALL",
                                               start="2025-01-10T11:00:00", resume="2025-01-10T12:00:00"))
            source, archive = root / "model.json", root / "report.zip"
            source.write_text(json.dumps(model))
            build([EXAMPLES / "synthetic70.rdw", EXAMPLES / "evidence89.rdw"], archive, source,
                  mapping=EXAMPLES / "synthetic70-map.csv")
            with ZipFile(archive) as report:
                return report.read("summary.html").decode()

    def test_product_and_lpar_share_one_axis_without_rescoping(self):
        outcome = self.check(self.fixture(), """
          scope('CPC-A','DEMO-REGISTERED');
          const initial=snapshot();
          $id('monthSeriesLpars').querySelector('input[value=DEMOA2]').click();
          const hidden=snapshot();
          hour('10','12');
          const gap=snapshot();
          const chart=$id('monthSeriesChart');
          const click=new DOMPoint(497,100).matrixTransform(chart.getScreenCTM());
          chart.dispatchEvent(new MouseEvent('click',{clientX:click.x,clientY:click.y}));
          const picked=snapshot();
          await afterHash(()=>$id('monthCpcs').querySelector('input[value="CPC-A"]').click());
          const choices=Array.from($id('monthSeriesScope').options,o=>o.textContent);
          scope('CPC-B','DEMO-DECLARED');
          const zero=snapshot();
          await afterHash(()=>$id('monthCpcs').querySelector('input[value="CPC-B"]').click());
          const panelHidden=$id('monthSeriesPanel').hidden;
          const out={initial,hidden,gap,picked,choices,zero,panelHidden};
        """)
        self.assertEqual(outcome["initial"]["hour"], "2025-01-10T10:00:00")
        self.assertEqual(outcome["initial"]["totals"], ["155", "155", "Observed"])
        self.assertEqual(outcome["initial"]["rows"], [
            ["DEMOA1", "Active and eligible", "100", "100", "Yes"],
            ["DEMOA2", "Active and eligible", "55", "55", "Yes"]])
        self.assertEqual(outcome["hidden"]["totals"], outcome["initial"]["totals"])
        self.assertEqual(outcome["hidden"]["rows"][1], ["DEMOA2", "Active and eligible", "55", "55", "No"])
        self.assertEqual(outcome["hidden"]["legend"], ["Raw product total", "DEMOA1"])
        self.assertEqual(outcome["hidden"]["paths"], outcome["initial"]["paths"][:2])
        self.assertEqual(outcome["gap"]["totals"], ["—", "—", "Missing capacity"])
        self.assertTrue(all(row[2:4] == ["—", "—"] for row in outcome["gap"]["rows"]))
        self.assertEqual(outcome["picked"]["hour"], "2025-01-10T10:00:00")
        self.assertEqual(outcome["choices"], ["CPC-B · DEMO-REGISTERED", "CPC-B · DEMO-DECLARED"])
        self.assertEqual(outcome["zero"]["totals"], ["0", "0", "Known inactive"])
        self.assertEqual(outcome["zero"]["rows"], [["DEMOB1", "Inactive", "—", "—", "Yes"]])
        self.assertTrue(outcome["zero"]["paths"][0])
        self.assertEqual(outcome["zero"]["paths"][1], "")
        self.assertTrue(outcome["panelHidden"])

    def test_exclusions_keep_raw_and_eligible_distinct(self):
        outcome = self.check(self.fixture(excluded=True), """
          scope('CPC-A','DEMO-REGISTERED');
          hour('10','10');
          const partial=snapshot();
          hour('10','11');
          const excluded=snapshot();
          hour('10','12');
          const missing=snapshot();
          const out={partial,excluded,missing};
        """)
        self.assertEqual(outcome["partial"]["legend"],
                         ["Raw product total", "Eligible product total", "DEMOA1", "DEMOA2"])
        self.assertEqual(outcome["partial"]["totals"], ["155", "55", "Partially excluded"])
        self.assertEqual(outcome["partial"]["rows"][0], ["DEMOA1", "Active, excluded", "100", "—", "Yes"])
        self.assertEqual(outcome["partial"]["rows"][1], ["DEMOA2", "Active and eligible", "55", "55", "Yes"])
        self.assertEqual(outcome["excluded"]["totals"], ["145", "—", "Fully excluded"])
        self.assertEqual(outcome["excluded"]["rows"][1], ["DEMOA2", "Active, excluded", "65", "—", "Yes"])
        self.assertEqual(outcome["missing"]["totals"], ["—", "—", "Missing capacity"])

    def test_distinct_tied_hours_active_zero_and_unresolved_gaps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            samples = ["cpc,lpar,timestamp,r4ha"]
            registrations = ["cpc,lpar,hour,product,active"]
            for hour, levels in enumerate([(10, 30), None, (20, 20), (0, 0), (30, 30)]):
                if levels is None:
                    continue
                clock = f"2025-01-02T{hour:02d}:00:00"
                for lpar, value in zip(("A", "B"), levels):
                    samples.append(f"C,{lpar},{clock},{value}")
                    if hour != 4 or lpar == "A":
                        registrations.append(f"C,{lpar},{clock},P,1")
            intervals, activity = root / "intervals.csv", root / "activity.csv"
            intervals.write_text("\n".join(samples))
            activity.write_text("\n".join(registrations))
            model = dict(start="2025-01-02T00:00", end="2025-01-02T05:00", interval_minutes=60,
                         usage_period="bmc", cpcs={"C": ["A", "B"]}, products={"P": {}})
            report = run(intervals, model, activity, include_job_scope=True, allow_unknown_activity=True)
            page = render(report, {}, root, model=model)
        outcome = self.check(page, """
          const first=snapshot();
          hour('02','02');
          const tied=snapshot();
          hour('02','03');
          const zero=snapshot();
          hour('02','04');
          const unknown=snapshot();
          const out={first,tied,zero,unknown,period:text('monthPeriod')};
        """)
        for point in ["first", "tied"]:
            self.assertEqual(outcome[point]["totals"], ["40", "40", "Observed"])
            self.assertIn("First eligible peak", outcome[point]["title"])
        self.assertEqual([r[2] for r in outcome["first"]["rows"]], ["10", "30"])
        self.assertEqual([r[2] for r in outcome["tied"]["rows"]], ["20", "20"])
        self.assertEqual(outcome["first"]["paths"][0].count("M"), 2)
        self.assertEqual(outcome["zero"]["totals"], ["0", "0", "Observed"])
        self.assertEqual([r[2:4] for r in outcome["zero"]["rows"]], [["0", "0"], ["0", "0"]])
        self.assertEqual(outcome["unknown"]["totals"], ["—", "—", "Unknown activity"])
        self.assertIn("2025-01-02 00:00:00 inclusive", outcome["period"])
