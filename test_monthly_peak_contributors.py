"""Check the selected month-to-month LPAR comparison from raw input through report CSV."""
import csv
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_monthly_peak_contributors_demo import PRODUCT, SWITCH, write_inputs
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent


def report(root, variant=None):
    binary,model,mapping,activity = write_inputs(root,variant=variant)
    out = root/"report.zip"
    subprocess.run([sys.executable,str(ROOT/"cost_analyzer.py"),str(binary),"--model",str(model),"--map",str(mapping),
                    "--activity",str(activity),"--out",str(out)],check=True,capture_output=True)
    with ZipFile(out) as result:
        return result.read("summary.html").decode()


def decode_csv(text):
    return list(csv.DictReader(StringIO(text.lstrip("\ufeff"))))


PROBE = """
async function publish(p) {await fetch('/result',{method:'POST',body:JSON.stringify(p)});}
(async ()=>{
  const $=id=>document.getElementById(id);
  const chosen=(id,value)=>{const el=$(id);el.value=value;el.dispatchEvent(new Event('change',{bubbles:true}));};
  const use=scope=>chosen('contributorScope',JSON.stringify(scope));
  const snap=()=>({status:$('contributorStatus').textContent,
      compared:$('contributorComparedScope').textContent,reference:$('contributorReferenceScope').textContent,
      times:['contributorReferenceHour','contributorComparedHour'].map(id=>Array.from($(id).options,x=>x.value)),
      rows:Array.from($('contributorRows').querySelectorAll('tbody tr'),r=>Array.from(r.cells,c=>c.textContent))});
  const blobs=new Map(), makeURL=URL.createObjectURL.bind(URL);
  URL.createObjectURL=blob=>{const url=makeURL(blob);blobs.set(url,blob);return url;};
  let download;
  HTMLAnchorElement.prototype.click=function(){download=blobs.get(this.href).text();};
  const csv=async()=>{$('contributorCsv').click();return await download;};
  const goto=hash=>new Promise(resolve=>{
    if(location.hash===hash)return resolve();
    window.addEventListener('hashchange',resolve,{once:true});location.hash=hash;
  });
  await goto('#monthly?usage=2024-02');
  use(['CPC-A','DEMO-PRODUCT']);
  const original=snap(), firstCsv=await csv();
  chosen('contributorReferenceHour','2024-02-01T23:00:00');
  const tiedReference=snap(), tiedCsv=await csv();
  chosen('contributorComparedHour','2024-03-01T23:00:00');
  const tiedCompared=snap();
  use(['CPC-A','DEMO-CHANGED-SCOPE']);
  const mismatch=snap(), mismatchCsv=await csv();
  use(['CPC-B','DEMO-PRODUCT']);
  const secondCpc=snap();
  await goto('#monthly?usage=2024-01&cpc=CPC-A');
  chosen('contributorReferenceMonth','2024-02');
  use(['CPC-A','DEMO-PRODUCT']);
  const reversed=snap();
  await publish({original,firstCsv,tiedReference,tiedCsv,tiedCompared,mismatch,mismatchCsv,secondCpc,reversed});
})().catch(e=>publish({error:String(e),stack:e.stack}));
"""


class MonthlyPeakContributorsTests(unittest.TestCase):
    def test_report_reuses_monthly_tied_peaks_and_keeps_native_conflicts_as_evidence(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            for variant in (None,"clock","machine","rename"):
                with self.subTest(variant=variant):
                    rendered=report(root/(variant or "complete"),variant)
                    raw=re.search(r'<script id="report" type="application/json">(.*?)</script>',rendered,re.S).group(1)
                    data=json.loads(raw)
                    months={month["usage"]:month for month in data["monthly"]}
                    jan,feb=[next(row for row in months[key]["rows"] if (row["cpc"],row["product"])==("CPC-A",PRODUCT))
                             for key in ("2024-01","2024-02")]
                    self.assertEqual(jan["levels"][0],["100.0",["2024-02-01T22:00:00","2024-02-01T23:00:00"]])
                    self.assertEqual(feb["levels"][0],["120",["2024-02-02T00:00:00","2024-03-01T23:00:00"]])
                    evidence=data["contributor_evidence"]
                    alpha=next(row for row in evidence["identities"] if row[:3]==["2024-02","CPC-A","ALPHA"])
                    if variant=="clock":
                        self.assertEqual([(month,cpc,len(times)) for month,cpc,times in evidence["clock_conflicts"]],
                                         [("2024-01","CPC-A",1),("2024-02","CPC-A",696)])
                    else:
                        self.assertEqual(evidence["clock_conflicts"],[])
                    self.assertTrue(alpha[3][0].endswith("9" if variant=="machine" else "1"))
                    self.assertEqual(alpha[4][0][2],"NEWALPHA" if variant=="rename" else "ALPHA")

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_real_report_exact_change_ties_scope_and_download(self):
        with TemporaryDirectory() as temp:
            page=report(Path(temp))
        result=run_browser_page(page+"<script>"+PROBE+"</script>",os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("original",result,result)
        observed=result["original"]
        self.assertIn("Comparable peak contributions",observed["status"])
        self.assertIn("corroborated",observed["status"])
        self.assertEqual(observed["times"],[["2024-02-01T22:00:00","2024-02-01T23:00:00"],
                                            ["2024-02-02T00:00:00","2024-03-01T23:00:00"]])
        self.assertEqual([row[:9] for row in observed["rows"]],[
            ["BETA","Measured eligible","29.5","2","Measured eligible","80","1","+50.5","+1"],
            ["ALPHA","Measured eligible","70.5","1","Measured eligible","40","2","-30.5","-1"],
            ["SPARE","Measured eligible","0","3","Measured eligible","0","3","0","0"],
        ])
        downloaded=decode_csv(result["firstCsv"])
        self.assertEqual([row["MSU change"] for row in downloaded],["+50.5","-30.5","0"])
        self.assertEqual([row["Rank move"] for row in downloaded],["+1","-1","0"])
        self.assertEqual([downloaded[0][key] for key in ("CPC","Product","Reference usage month","Reference billing month",
            "Compared usage month","Compared billing month","Reference peak hour","Compared peak hour")],
            ["CPC-A",PRODUCT,"2024-01","2024-04","2024-02","2024-05","2024-02-01T22:00:00","2024-02-02T00:00:00"])
        self.assertEqual([row[7] for row in result["tiedReference"]["rows"]],["+40","-20","0"])
        self.assertEqual(decode_csv(result["tiedCsv"])[0]["Reference peak hour"],"2024-02-01T23:00:00")
        self.assertEqual([row[0] for row in result["tiedCompared"]["rows"]],["ALPHA","BETA","SPARE"])
        self.assertEqual([row[6] for row in result["tiedCompared"]["rows"]],["1","1","3"])
        self.assertIn("different eligible LPARs",result["mismatch"]["status"])
        self.assertEqual(result["mismatch"]["rows"][-1][1:9],["Known inactive","—","—","Measured eligible","0","3","—","—"])
        self.assertTrue(all(not row["MSU change"] and not row["Rank move"] for row in decode_csv(result["mismatchCsv"])))
        self.assertEqual([row[0] for row in result["secondCpc"]["rows"]],["REMOTE"])
        self.assertEqual(result["secondCpc"]["rows"][0][7],"+9")
        self.assertEqual([row[7] for row in result["reversed"]["rows"]],["+30.5","-50.5","0"])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"),"requires browser acceptance")
    def test_gap_and_positive_native_conflicts_withhold_change(self):
        for variant,why in (("gap","incomplete usage-month"),("machine","conflicting recorded native"),
                            ("clock","conflicting recorded writer clocks")):
            with self.subTest(variant=variant), TemporaryDirectory() as temp:
                page=report(Path(temp),variant)
                result=run_browser_page(page+"<script>"+PROBE+"</script>",os.environ["COST_ANALYZER_TEST_BROWSER"])
                self.assertIn("original",result,result)
                self.assertIn(why,result["original"]["status"])
                if variant=="gap":
                    self.assertIn("1 missing capacity",result["original"]["compared"])
                    self.assertEqual(result["original"]["times"][1],["2024-03-01T23:00:00"])
                    self.assertEqual(result["original"]["rows"][-1][5],"0")
                self.assertTrue(all(not row["MSU change"] and not row["Rank move"] for row in decode_csv(result["firstCsv"])))
