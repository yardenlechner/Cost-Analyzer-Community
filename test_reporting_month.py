import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import analyze
import dashboard
import monthly
from test_product_export_browser import run_browser_page


def two_months(root):
    intervals = root / "intervals.csv"
    presence = root / "presence.csv"
    samples = ["cpc,lpar,timestamp,r4ha"]
    active = ["cpc,lpar,hour,product,active"]
    for hour, levels in [("2024-01-31T23:00", (10, 5)), ("2024-02-01T00:00", (2, 1)),
                         ("2024-02-01T01:00", (0, None))]:
        for name, level in zip(("A", "B"), levels):
            if level is not None:
                samples.append(f"{name},L,{hour},{level}")
            active.append(f"{name},L,{hour},P,1")
    intervals.write_text("\n".join(samples))
    presence.write_text("\n".join(active))
    model = dict(start="2024-01-31T23:00", end="2024-02-01T02:00", interval_minutes=60,
                 cpcs={"A":["L"], "B":["L"]}, products={"P":{}}, billing_months={"2024-01":"2024-03"})
    return analyze.run(intervals, model, presence, include_job_scope=True), model


class ReportingMonthTests(unittest.TestCase):
    def test_month_boundaries_and_coverage(self):
        with TemporaryDirectory() as temp:
            result, model = two_months(Path(temp))
        jan, feb = monthly.build(result, model)
        self.assertEqual((jan["billing"], feb["billing"]), ("2024-03", None))
        self.assertEqual(jan["rows"][1]["levels"][0][0], "10")
        self.assertEqual([v for v,_ in feb["rows"][1]["levels"]], ["2", "0"])
        self.assertEqual((feb["rows"][-1]["observed"], feb["rows"][-1]["expected"]), (1, 696))

    @unittest.skipUnless(os.getenv("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
    def test_switch_and_restore_scope(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            result, model = two_months(root)
            page = dashboard.render(result, {}, root, model=model)
        probe = """<script>
        async function publish(payload) {
          const options = {method:'POST', body:JSON.stringify(payload)};
          try { await fetch('/result', options); }
          catch { await fetch('/result', options); }
        }
        (async()=>{
          const change=async(action)=>{
            const changed=new Promise(resolve=>window.addEventListener('hashchange',resolve,{once:true}));
            action();await changed;
          };
          await change(()=>document.querySelector('[data-view="monthly"]').click());
          await change(()=>{const select=document.querySelector('#usageMonth');select.value='2024-02';select.onchange()});
          await change(()=>document.querySelector('#monthCpcs input[value=B]').click());
          const scope=location.hash;
          await change(()=>{location.hash='overview'});
          await change(()=>{location.hash=scope});
          let csv;
          const images=[];
          // Retain the Blob behind each export URL. In slow headless runs
          // the production timer can revoke the URL before the test fetches it.
          const blobs=new Map(), makeURL=URL.createObjectURL.bind(URL);
          URL.createObjectURL=blob=>{const url=makeURL(blob);blobs.set(url,blob);return url};
          HTMLAnchorElement.prototype.click=function(){
            if(this.download.endsWith('.csv'))csv=blobs.get(this.href).text();
            else images.push(this.href.slice(0,30));
          };
          document.querySelector('#monthCsv').click();
          document.querySelector('#monthPng').click();
          document.querySelector('#monthJpeg').click();
          let printed=false;
          window.print=()=>{printed=document.body.classList.contains('printMonthly')};
          document.querySelector('#monthPdf').click();
          await publish({
            csv:await csv,images,printed,scope:document.querySelector('#monthScope').textContent,
            rows:Array.from(document.querySelectorAll('#monthReport tbody tr'),row=>Array.from(row.cells,c=>c.textContent)),
            title:document.querySelector('#monthTitle').textContent
          });
        })().catch(error=>publish({error:String(error)}));</script>"""
        got = run_browser_page(page+probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("csv",got,got)
        self.assertIn('"2024-02","","Site local","A","P","2 [1]"',got["csv"])
        self.assertNotIn('"B"',got["csv"])
        self.assertTrue(got["images"][0].startswith("data:image/png;base64,iVBOR"))
        self.assertTrue(got["images"][1].startswith("data:image/jpeg;base64,/9j/"))
        self.assertTrue(got["printed"])
        self.assertEqual(got["title"], "Usage month 2024-02")
        self.assertEqual(got["scope"], "Billing month unspecified · CPCs: A")
        self.assertEqual(len(got["rows"]), 2)
        self.assertEqual(got["rows"][1][2::2], ["2 [1]", "0 [1]", "2 / 696"])

    def test_modeled_price_coverage_and_marginal_band(self):
        from datetime import datetime, timedelta
        from decimal import Decimal
        start = datetime(2024, 2, 1)
        hours = [dict(hour=(start+timedelta(hours=i)).isoformat(), cpc="C", complete=True,
                      lpar_means={"L": Decimal(10)}, product_means={"P": Decimal(10), "Flat": Decimal(0)},
                      active_product_lpars={"P":["L"], "Flat":["L"]}) for i in range(696)]
        model = {"products":{"P":{"bands":[{"up_to":10,"rate":"2"},{"up_to":None,"rate":"1.5"}]},
                             "Flat":{"flat_if_active":"17"}}, "currency":"DEMO"}
        public = monthly.build({"hours":hours}, model)
        self.assertNotIn("charge",json.dumps(public))
        self.assertNotIn("DEMO",json.dumps(public))
        rows = monthly.build({"hours":hours},model,True)[0]["rows"]
        self.assertEqual((rows[1]["charge"],rows[1]["average"],rows[1]["marginal"]),("20.0","2.0","1.5"))
        self.assertEqual((rows[2]["charge"],rows[2]["average"]),("17",None))
        partial = monthly.build({"hours":hours[:-1]},model,True)[0]["rows"]
        self.assertNotIn("charge",partial[1])

    def test_cost_table_change_preserves_previous_month(self):
        from datetime import datetime, timedelta
        first = datetime(2024, 1, 1)
        hours = [dict(hour=(first+timedelta(hours=i)).isoformat(), cpc="C", complete=True,
                      lpar_means={"L":10}, product_means={"P":10}) for i in range(1440)]
        model = dict(products={"P":{"bands":[{"up_to":None,"rate":"1"}]}}, currency="D",
                     evaluation_cost_tables={"Renewal":{"P":{"bands":[{"up_to":None,"rate":"2"}]}}},
                     monthly_cost_table_events={"2024-02":"Renewal"})
        jan,feb = monthly.build({"hours":hours},model,True)
        self.assertEqual([m["rows"][1]["charge"] for m in (jan,feb)],["10","20"])
        self.assertEqual([m["cost_table"] for m in (jan,feb)],["Model tariffs","Renewal"])
        self.assertNotIn("Renewal",json.dumps(monthly.build({"hours":hours},model)))
        model["monthly_cost_table_events"]["2024-01"]="Missing"
        with self.assertRaisesRegex(ValueError,"unknown evaluation table"):
            monthly.build({"hours":hours},model)
