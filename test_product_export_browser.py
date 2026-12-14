"""Offline browser acceptance. Set COST_ANALYZER_TEST_BROWSER to a local GUI browser executable."""
import base64
import csv
from html import escape
from html.parser import HTMLParser
import io
import json
import os
import struct
import subprocess
import tempfile
import time
import unittest
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from smf70 import iter_records
from examples.make_product_jobs import A, B, CPC, build_capture, clock


PRODUCT = '=TEST, "Café"\nRésumé'
METRICS = ("observed_peak_contribution_msu", "observed_gp_msu", "observed_cpt_plus_cps_seconds")

PROBE = r"""
<script>
(async () => {
  const select = document.getElementById('hourly-job-metric');
  const button = document.getElementById('export-job-ranking');
  const checks = Array.from(document.querySelectorAll('#product-ranking input:checked'));
  const files = [];
  let captured;
  // Inspect the bytes handed to the browser while allowing its original download to proceed.
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function() {
    captured = fetch(this.href).then(async response => {
      const bytes = new Uint8Array(await response.arrayBuffer());
      files.push({name: this.download, data: btoa(String.fromCharCode(...bytes))});
    });
    return click.call(this);
  };
  try {
    button.click(); await captured;
    checks[0].click();
    for (const value of ['observed_gp_msu', 'observed_cpt_plus_cps_seconds']) {
      select.value = value;
      select.dispatchEvent(new Event('change', {bubbles: true}));
      button.click(); await captured;
    }
    checks[1].click();
    button.click();
    await fetch('/result', {method: 'POST', body: JSON.stringify({files, disabled: button.disabled})});
  } catch(error) {
    await fetch('/result', {method: 'POST', body: JSON.stringify({error: String(error)})});
  }
})();
</script>"""


def page_with_oracle_fixture(root):
    build_capture(root, ranking=True)
    model_path = root / "config.json"
    config = json.loads(model_path.read_text())
    config["products"][PRODUCT] = config["products"].pop("DEMO-DECLARED")
    model_path.write_text(json.dumps(config))
    # Give A26 a measured zero at 13:00; two following hour slots have no measurement.
    fixture = root / "zero.rdw"
    with (root / "two-lpars.rdw").open("rb") as source, fixture.open("wb") as output:
        for record in iter_records(source):
            output.write(record)
            if record[5] != 30:
                continue
            ident = struct.unpack_from(">I", record, 32)[0]
            if record[ident:ident+8] != "A0000026".encode("cp037"):
                continue
            row = bytearray(record)
            control = struct.unpack_from(">I", row, 56)[0]
            struct.pack_into(">II", row, control + 4, 0, 0)
            struct.pack_into(">I", row, control + 36, 13 * 360000)
            for field in (148, 156):
                previous = struct.unpack_from(">Q", row, ident + field)[0]
                struct.pack_into(">Q", row, ident + field, previous + (3600 * 1000000 << 12))
            output.write(row)
    archive = root / "export.zip"
    build([fixture], archive, model_path, mapping=root / "map.csv", job_windows=True)
    with ZipFile(archive) as report:
        manifest = json.loads(report.read("product-job-windows.json"))
        entry = next(item for item in manifest if item["product"] == PRODUCT)
        return report.read(entry["html"]).decode()


def run_browser_page(page, executable, linked_pages=None):
    pages = {"/": page, **(linked_pages or {})}
    outcome = {}

    class LocalHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            payload = pages.get(self.path, "").encode()
            self.send_response(200 if payload else 404)
            self.send_header("Content-Type", "text/html; charset=UTF-8")
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            if self.path != "/result":
                self.send_error(404)
                return
            outcome.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler) as server:
        server.timeout = .5
        process = subprocess.Popen([executable, f"http://127.0.0.1:{server.server_port}/"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 25
            while not outcome and time.monotonic() < deadline and process.poll() is None:
                server.handle_request()
        finally:
            process.terminate()
            process.wait(timeout=5)
    return outcome


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set COST_ANALYZER_TEST_BROWSER to run GUI acceptance")
class ProductExportBrowser(unittest.TestCase):
    def test_browser_exports_current_top_50_subset_metrics_context_and_escaping(self):
        with tempfile.TemporaryDirectory() as name:
            page = page_with_oracle_fixture(Path(name))
            result = run_browser_page(page + PROBE, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("files", result, result)
        self.assertTrue(result["disabled"])
        self.assertEqual(len(result["files"]), 3)
        scores = {f"A{i:07d}": Decimal(i) / 40 for i in range(1, 27)}
        scores.update({f"B{i:07d}": Decimal(100 + i) / 400 for i in range(1, 27)})
        for metric, item in zip(METRICS, result["files"]):
            with self.subTest(metric=metric):
                self.assertEqual(item["name"], "product-peak-jobs.csv")
                raw = base64.b64decode(item["data"])
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
                self.assertTrue(raw.endswith(b"\r\n"))
                rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True))
                scope = [A, B] if metric == METRICS[0] else [B]
                wanted = sorted((job for job in scores if (A if job.startswith("A") else B) in scope),
                                key=lambda job: (-scores[job], job))[:50]
                self.assertEqual([r["job"] for r in rows], wanted)
                columns = [metric + "_" + clock(hour).isoformat() for hour in range(12, 16)]
                self.assertEqual(list(rows[0])[-4:], columns)
                for row in rows:
                    self.assertEqual((row["product"], row["cpc"]), ("'" + PRODUCT, CPC))
                    self.assertEqual(json.loads(row["selected_lpars"]), scope)
                    self.assertEqual(row["peak_hour_local"], clock(15).isoformat())
                    self.assertEqual(Decimal(row["raw_product_peak_msu"]), Decimal("270.5"))
                    self.assertEqual(row["window_start_local"], clock(12).isoformat())
                    self.assertEqual(row["window_end_exclusive_local"], clock(16).isoformat())
                    score = scores[row["job"]]
                    self.assertEqual(int(row["rank_in_selection"]), 1 + sum(scores[j] > score for j in wanted))
                    self.assertEqual(Decimal(row["observed_peak_contribution_msu"]), score)
                    scale = {METRICS[0]: 1, METRICS[1]: 4, METRICS[2]: 400}[metric]
                    self.assertEqual(Decimal(row[columns[0]]), score * scale)
                    self.assertEqual([row[key] for key in columns[1:]],
                                     ["0" if row["job"] == "A0000026" else "", "", ""])


    def test_packaged_demo_download_from_sandboxed_two_lpar_view(self):
        class RankingFrame(HTMLParser):
            def handle_starttag(self, tag, attrs):
                attributes = dict(attrs)
                if tag == "iframe" and attributes.get("title") == "Two-LPAR job ranking":
                    self.source = attributes["srcdoc"]
                    self.sandbox = attributes["sandbox"]

        demo = Path(__file__).with_name("Start.html").read_text()
        frame = RankingFrame()
        frame.feed(demo)
        self.assertEqual(set(frame.sandbox.split()), {"allow-scripts", "allow-downloads"})
        probe = r"""
<script>
addEventListener('message', async event => {
  if (event.data !== 'exercise-export') return;
  try {
    const metric = document.querySelector('#hourly-job-metric');
    metric.value = 'observed_gp_msu';
    metric.dispatchEvent(new Event('change', {bubbles:true}));
    document.querySelector('#product-ranking input:checked').click();
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function() {
      fetch(this.href).then(r => r.arrayBuffer()).then(bytes => {
        parent.postMessage({data: btoa(String.fromCharCode(...new Uint8Array(bytes)))}, '*');
      });
      return click.call(this);
    };
    document.querySelector('#export-job-ranking').click();
  } catch(error) { parent.postMessage({error:String(error)}, '*'); }
});
</script>"""
        demo = demo.replace(escape(frame.source, quote=True), escape(frame.source + probe, quote=True), 1)
        navigation = r"""
<script>
const target = document.querySelector('iframe[title="Two-LPAR job ranking"]');
addEventListener('load', () => {
  document.querySelector('nav a[href="#' + target.id + '"]').click();
  setTimeout(() => target.contentWindow.postMessage('exercise-export','*'), 0);
});
addEventListener('message', async e => {
  if (e.source !== target.contentWindow || !e.data || (!e.data.data && !e.data.error)) return;
  await fetch('/result', {method:'POST',body:JSON.stringify({...e.data, visible:!target.hidden})});
});
</script>"""
        result = run_browser_page(demo + navigation, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("data", result, result)
        self.assertTrue(result["visible"])
        exported = base64.b64decode(result["data"]).decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(exported, newline=""), strict=True))
        self.assertEqual(len(rows), 26)
        self.assertEqual({r["product"] for r in rows}, {"DEMO-DECLARED"})
        self.assertEqual({r["lpar"] for r in rows}, {B})
        self.assertEqual(rows[0]["job"], "B0000026")
        self.assertEqual(Decimal(rows[0]["observed_gp_msu_" + clock(12).isoformat()]), Decimal("1.26"))
