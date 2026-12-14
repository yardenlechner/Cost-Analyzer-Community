"""Check the visible period peaks and the selected CPC's complete downloadable grid."""
import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from test_product_export_browser import run_browser_page

EXAMPLES = Path(__file__).parent / "examples"


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "requires browser acceptance")
class MonthlySummaryTests(unittest.TestCase):
    def test_counts_and_export_after_switching_cpc(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = json.loads((EXAMPLES / "evidence-model.json").read_text())
            model["end"] = "2025-01-10T13:00:00"  # One additional missing hour.
            product = '=Test, "declared"'
            model["products"][product] = model["products"].pop("DEMO-DECLARED")
            config = root / "model.json"
            config.write_text(json.dumps(model))
            archive = root / "report.zip"
            build([EXAMPLES / "synthetic70.rdw", EXAMPLES / "evidence89.rdw"],
                  archive, config, mapping=EXAMPLES / "synthetic70-map.csv")
            with ZipFile(archive) as report:
                page = report.read("summary.html").decode()
        probe = """<script>
        async function publish(payload) {
          const options = {method:'POST', body:JSON.stringify(payload)};
          try { await fetch('/result', options); }
          catch { await fetch('/result', options); }
        }
        (async () => {
          function read(id) {
            return Array.from(document.querySelectorAll('#'+id+' tbody tr'),
              row => Array.from(row.cells, cell => cell.textContent));
          }
          const first = read('peaks');
          const rows = Array.from(document.querySelectorAll('#peaks tbody tr'));
          const registered = rows.find(r => r.cells[0].textContent === 'DEMO-REGISTERED');
          registered.cells[2].querySelector('button').click();
          const contributors = read('contributors');
          const product = document.getElementById('gridproduct');
          product.value = 'DEMO-REGISTERED';
          product.dispatchEvent(new Event('change'));
          const breakdown = read('productgrid');
          let downloaded;
          // Read the actual export Blob even after the temporary URL is revoked.
          const blobs = new Map(), makeURL = URL.createObjectURL.bind(URL);
          URL.createObjectURL = blob => { const url = makeURL(blob); blobs.set(url, blob); return url; };
          HTMLAnchorElement.prototype.click = function() { downloaded = blobs.get(this.href).text(); };
          document.getElementById('exportproducts').click();
          const byLpar = await downloaded;
          const select = document.getElementById('cpc');
          select.value = 'CPC-B';
          select.dispatchEvent(new Event('change'));
          const declared = Array.from(document.querySelectorAll('#peaks tbody tr')).at(-1);
          const tied = declared.cells[2].querySelectorAll('button');
          const reset = document.getElementById('peakdistribution').hidden;
          tied[3].click();
          const last = document.getElementById('distributiontitle').textContent;
          document.getElementById('exportproducts').click();
          await publish({
            first, contributors, reset, last, breakdown, byLpar, second:read('peaks'), grid:read('productgrid'), csv:await downloaded
          });
        })().catch(error=>publish({error:String(error)}));
        </script>"""
        result = run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("first", result, result)
        self.assertEqual(result["first"][0][1:4:2], ["155 [1]", "145 [2]"])
        self.assertEqual(result["contributors"], [["DEMOA1", "100", "64.52%"], ["DEMOA2", "55", "35.48%"]])
        self.assertTrue(result["reset"])
        self.assertIn("2025-01-10 11:00:00", result["last"])
        by_lpar = list(csv.reader(io.StringIO(result["byLpar"].lstrip("\ufeff"))))
        self.assertEqual(by_lpar[0][-3:], ["Total MSU", "DEMOA1", "DEMOA2"])
        self.assertEqual([r[-3:] for r in by_lpar[1:]], [
            ["70", "70", ""], ["85", "85", ""], ["155", "100", "55"],
            ["145", "80", "65"], ["", "", ""]])
        self.assertEqual(result["breakdown"], [[v or "—" for v in r] for r in by_lpar[1:]])
        row = next(r for r in result["second"] if r[0] == product)
        self.assertEqual((row[1], row[3], row[5]), ("0 [4]", "—", "Incomplete"))
        exported = list(csv.reader(io.StringIO(result["csv"].lstrip("\ufeff"))))
        self.assertEqual(exported[0], ["CPC", "Site hour start", "DEMO-REGISTERED", "'" + product])
        self.assertEqual([row[2:] for row in exported[1:]],
                         [["85", "0"], ["76", "0"], ["0", "0"], ["0", "0"], ["", ""]])
        self.assertEqual(result["grid"], [[v or "—" for v in row] for row in exported[1:]])

    def test_tied_hours_have_their_own_distribution(self):
        from analyze import run
        from dashboard import render

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            intervals = root / "intervals.csv"
            activity = root / "activity.csv"
            samples = ["cpc,lpar,timestamp,r4ha"]
            registrations = ["cpc,lpar,hour,product,active"]
            for hour, levels in enumerate([(10, 30), (20, 20), (0, 0)]):
                clock = f"2025-01-01T{hour:02d}:00:00"
                for lpar, value in zip(("A", "B"), levels):
                    samples.append(f"C,{lpar},{clock},{value}")
                    registrations.append(f"C,{lpar},{clock},P,1")
            intervals.write_text("\n".join(samples))
            activity.write_text("\n".join(registrations))
            model = dict(start="2025-01-01T00:00", end="2025-01-01T03:00", interval_minutes=60,
                         cpcs={"C": ["A", "B"]}, products={"P": {}})
            result = run(intervals, model, activity, include_job_scope=True)
            page = render(result, {}, root)
        probe = """<script>
          const row = document.querySelectorAll('#peaks tbody tr')[1];
          const distributions = Array.from(row.querySelectorAll('button'), button=>{
            button.click();
            return Array.from(document.querySelectorAll('#contributors tbody tr'),
              r=>Array.from(r.cells, c=>c.textContent));
          });
          fetch('/result',{method:'POST',body:JSON.stringify({distributions})});
        </script>"""
        result = run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(result["distributions"], [
            [["A", "10", "25.00%"], ["B", "30", "75.00%"]],
            [["A", "20", "50.00%"], ["B", "20", "50.00%"]],
            [["A", "0", "—"], ["B", "0", "—"]],
        ])
