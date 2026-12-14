"""Exercise the multi-product plot through the normal SMF-to-report pipeline."""
import csv
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_evidence import record
from make_demo import QUARTER_HOUR, SYSTEMS, rdw_record
from test_product_export_browser import run_browser_page


EXAMPLES = Path(__file__).resolve().parent / "examples"
REGISTERED, DECLARED = "DEMO-REGISTERED", "DEMO-DECLARED"
PROBE = r"""<script>
(async()=>{
 const id=x=>document.getElementById(x);
 const freezeRows=()=>Array.from(id('monthCpcSeriesDetail').querySelectorAll('tbody tr'),
   r=>Array.from(r.cells,c=>c.textContent));
 const choose=(select,value)=>{id(select).value=value;id(select).dispatchEvent(new Event('change',{bubbles:true}))};
 const afterHash=change=>new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(new Error('Monthly scope did not change')),4000);
   addEventListener('hashchange',()=>{clearTimeout(timer);resolve()},{once:true});
   change();
 });
 const phase=()=>({
   hour:id('monthCpcSeriesHour').value,
   title:id('monthCpcSeriesDetailTitle').textContent,
   totals:Array.from(id('monthCpcSeriesTotals').querySelectorAll('dd'),x=>x.textContent),
   products: Object.fromEntries(freezeRows().map(([name,...fields])=>[name,fields])),
   legend:Array.from(id('monthCpcSeriesLegend').children,x=>x.textContent),
   paths:Array.from(id('monthCpcSeriesChart').querySelectorAll('path'),x=>x.getAttribute('d'))
 });
 const scope=value=>choose('monthCpcSeriesScope',value);
 const hour=value=>choose('monthCpcSeriesHour',value);
 const toggle=name=>Array.from(id('monthCpcSeriesProducts').querySelectorAll('input')).find(box=>box.value===name).click();
 const displayCpc=cpc=>Array.from(id('monthCpcs').querySelectorAll('input')).find(box=>box.value===cpc).click();
 await afterHash(()=>document.querySelector('nav button[data-view="monthly"]').click());
 @@INSPECT@@
 navigator.sendBeacon('/result',JSON.stringify(out));
})().catch(error=>navigator.sendBeacon('/result',JSON.stringify({error:String(error)})));
</script>"""


def summary_page(path, inputs, model):
    config, target = path / "model.json", path / "report.zip"
    config.write_text(json.dumps(model))
    build(inputs, target, config, mapping=EXAMPLES / "synthetic70-map.csv")
    with ZipFile(target) as report:
        return report.read("summary.html").decode()


def boundary_fixture(path):
    # The day-one 23:00 row still belongs to January on the day-2 basis.
    start, boundary = datetime(2025,2,1,19), datetime(2025,2,2)
    totals = [(100,55,12),(90,65,18),(10,20,14),(60,40,17),(0,0,0),(25,15,90),(5,5,40)]
    model = json.loads((EXAMPLES/"evidence-model.json").read_text())
    model.update(start=start.isoformat(), end=(boundary+timedelta(hours=2)).isoformat(), usage_period="bmc",
        exclude89=[
            dict(cpc="CPC-A", lpars=["DEMOA1"], products=[REGISTERED],
                 start="2025-02-01T20:00:00", resume="2025-02-01T21:00:00"),
            dict(cpc="CPC-A", lpars="*ALL", products=[REGISTERED],
                 start=boundary.isoformat(), resume="2025-02-02T01:00:00"),
        ])
    capture, registration = path / "70.rdw", path / "89.rdw"
    with capture.open("wb") as cpu, registration.open("wb") as usage:
        for offset, hour_totals in enumerate(totals):
            time = start + timedelta(hours=offset)
            for system, msu in zip(SYSTEMS,hour_totals):
                cpc, _, sid, *_ = system
                for quarter in range(4):
                    if offset == 2 and sid == "DM02" and quarter == 3:
                        continue
                    cpu.write(rdw_record(system,time+quarter*QUARTER_HOUR,msu))
                entry = record(sid,time,active=cpc=="CPC-A")
                if offset == 3 and sid == "DM02":
                    entry[184+72] = 0x40  # Unreviewed usage flag, not an inactive registration.
                usage.write(entry)
    return summary_page(path,[capture,registration],model)


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
class MonthlyCpcProductSeriesTests(unittest.TestCase):
    def inspect(self, page, code):
        result = run_browser_page(page + PROBE.replace("@@INSPECT@@",code), os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertTrue(result,"No result from browser acceptance")
        self.assertNotIn("error",result,result)
        return result

    def test_overlapping_product_lines_do_not_alter_the_cpc_or_summary_csv(self):
        with TemporaryDirectory() as temp:
            model = json.loads((EXAMPLES / "evidence-model.json").read_text())
            page = summary_page(Path(temp),[EXAMPLES/"synthetic70.rdw",EXAMPLES/"evidence89.rdw"],model)
        result = self.inspect(page,"""
 const blobs=new Map(), make=URL.createObjectURL.bind(URL);
 URL.createObjectURL=blob=>{const url=make(blob);blobs.set(url,blob);return url};
 let downloaded;
 HTMLAnchorElement.prototype.click=function(){downloaded=blobs.get(this.href).text()};
 id('monthCsv').click(); const before=await downloaded;
 const initial=phase();
 toggle('DEMO-REGISTERED'); const one=phase();
 toggle('DEMO-DECLARED'); const none=phase();
 id('monthCsv').click(); const after=await downloaded;
 const chart=id('monthCpcSeriesChart');
 const location=new DOMPoint(930,100).matrixTransform(chart.getScreenCTM());
 chart.dispatchEvent(new MouseEvent('click',{clientX:location.x,clientY:location.y}));
 const picked=phase();
 scope('CPC-B'); const other=phase();
 scope('CPC-A'); const restored=phase();
 await afterHash(()=>displayCpc('CPC-A'));
 const restricted=Array.from(id('monthCpcSeriesScope').options,o=>o.value);
 await afterHash(()=>displayCpc('CPC-B'));
 const hidden=id('monthCpcSeriesPanel').hidden;
 const out={initial,one,none,picked,other,restored,before,after,restricted,hidden};
""")
        initial = result["initial"]
        self.assertEqual((initial["hour"],initial["totals"]),("2025-01-10T10:00:00",["155","Observed"]))
        self.assertEqual(initial["products"][REGISTERED],["155","155","Observed","First","Yes"])
        self.assertEqual(initial["products"][DECLARED],["100","100","Observed","First","Yes"])
        self.assertEqual(initial["legend"],["Raw CPC total",REGISTERED+" · raw",DECLARED+" · raw"])
        for stage in ("one","none","restored"):
            self.assertEqual(result[stage]["totals"],initial["totals"])
            self.assertEqual(result[stage]["paths"][0],initial["paths"][0])
        self.assertEqual(result["one"]["legend"],["Raw CPC total",DECLARED+" · raw"])
        self.assertEqual(result["none"]["legend"],["Raw CPC total"])
        self.assertEqual(result["none"]["products"][REGISTERED],["155","155","Observed","First","No"])
        self.assertEqual(result["picked"]["hour"],"2025-01-10T11:00:00")
        self.assertEqual(result["other"]["totals"],["107","Observed"])
        self.assertEqual(result["other"]["products"][DECLARED],["0","0","Known inactive","First","Yes"])
        self.assertEqual(result["restricted"],["CPC-B"])
        self.assertTrue(result["hidden"])
        self.assertEqual(result["before"],result["after"])
        header = next(csv.reader(io.StringIO(result["after"].lstrip("\ufeff"))))
        self.assertEqual(header[:5],["Usage month","Billing month","Clock basis","CPC","Scope"])

    def test_rollover_ties_gaps_unknown_exclusions_and_zero(self):
        with TemporaryDirectory() as temp:
            page = boundary_fixture(Path(temp))
        result = self.inspect(page,"""
 const initial=phase();
 hour('2025-02-01T20:00:00'); const partial=phase();
 hour('2025-02-01T21:00:00'); const missing=phase();
 hour('2025-02-01T22:00:00'); const unknown=phase();
 hour('2025-02-01T23:00:00'); const zero=phase();
 const january=Array.from(id('monthCpcSeriesHour').options,o=>o.value);
 await afterHash(()=>choose('usageMonth','2025-02'));
 const feb=phase(), february=Array.from(id('monthCpcSeriesHour').options,o=>o.value);
 scope('CPC-B'); const other=phase();
 await afterHash(()=>choose('usageMonth','2025-01'));
 const otherJanuary=phase();
 const out={initial,partial,missing,unknown,zero,january,feb,february,other,otherJanuary};
""")
        for phase in ("initial","partial"):
            self.assertEqual(result[phase]["totals"],["155","Observed"])
            self.assertIn("First raw CPC peak",result[phase]["title"])
        self.assertEqual(result["initial"]["products"][REGISTERED],["155","155","Observed","First","Yes"])
        self.assertEqual(result["partial"]["products"][REGISTERED],["155","65","Partially excluded","Second distinct","Yes"])
        self.assertEqual(result["partial"]["products"][DECLARED],["90","90","Observed","Second distinct","Yes"])
        self.assertEqual(result["missing"]["totals"],["—","Missing capacity"])
        self.assertEqual(result["missing"]["products"][DECLARED],["—","—","Missing capacity","—","Yes"])
        self.assertEqual(result["unknown"]["totals"],["100","Observed"])
        self.assertEqual(result["unknown"]["products"][REGISTERED],["—","—","Unknown activity","—","Yes"])
        self.assertEqual(result["unknown"]["products"][DECLARED],["60","60","Observed","—","Yes"])
        self.assertEqual(result["unknown"]["paths"][0].count("M"),2)
        self.assertEqual(result["zero"]["totals"],["0","Observed"])
        self.assertEqual(result["zero"]["products"][REGISTERED],["0","0","Observed","—","Yes"])
        self.assertEqual(result["january"],[f"2025-02-01T{hour}:00:00" for hour in range(19,24)])
        self.assertEqual(result["february"],["2025-02-02T00:00:00","2025-02-02T01:00:00"])
        self.assertEqual(result["feb"]["totals"],["40","Observed"])
        self.assertEqual(result["feb"]["products"][REGISTERED],["40","—","Fully excluded","—","Yes"])
        self.assertIn(REGISTERED+" · eligible",result["feb"]["legend"])
        self.assertEqual(result["other"]["totals"],["90","Observed"])
        self.assertEqual(result["otherJanuary"]["totals"],["18","Observed"])
