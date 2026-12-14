"""Selected product windows exercised from synthetic RDW through the CLI and browser."""
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from html import escape
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_product_jobs import A, B, PRODUCT, build_capture, clock
from test_product_export_browser import run_browser_page


class SelectedJobHours(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "windows.zip"

    def capture(self, **fixture_options):
        build_capture(self.root, **fixture_options)

    def archive(self, **options):
        build([self.root / "two-lpars.rdw"], self.output, self.root / "config.json",
              mapping=self.root / "map.csv", job_windows=True, **options)
        return ZipFile(self.output)

    def command(self, *options):
        return subprocess.run(
            [sys.executable, str(Path(__file__).with_name("cost_analyzer.py")),
             str(self.root / "two-lpars.rdw"), "--model", str(self.root / "config.json"),
             "--out", str(self.output), "--map", str(self.root / "map.csv"), *options],
            capture_output=True, text=True)

    def product(self, report, name):
        return next(row for row in json.loads(report.read("product-job-windows.json"))
                    if row["product"] == name)

    def interval(self, report, entry, hour):
        match, = [row for row in entry["interval_windows"] if row["hour"] == clock(hour).isoformat()]
        self.assertIn(match["html"], report.namelist())
        return json.loads(report.read(match["json"]))

    def test_repeated_cli_hours_switch_tied_peak_lpar_and_preserve_earliest_peak(self):
        self.capture()
        result = self.command("--peak-jobs", "--job-hour", clock(14).isoformat(),
                              "--job-hour", clock(12).isoformat(), "--job-hour", clock(14).isoformat(),
                              "--job-hour", clock(8).isoformat())
        self.assertEqual(result.returncode, 0, result.stderr)
        with ZipFile(self.output) as report:
            self.assertIsNone(report.testzip())
            entry = self.product(report, PRODUCT)
            self.assertEqual(entry["peak_hour"], clock(11).isoformat())
            self.assertEqual(entry["active_lpars"], [A])
            earlier = json.loads(report.read(entry["json"]))["accounting"]
            self.assertEqual(Decimal(earlier["identified_run_sum_msu"]), 80)
            later = self.interval(report, entry, 14)
            self.assertEqual(later["active_lpars"], [B])
            self.assertEqual(later["tied_peak_hours"], [clock(11).isoformat(), clock(14).isoformat()])
            self.assertEqual(later["selected_hour"], clock(14).isoformat())
            self.assertEqual(later["peak_hour"], clock(11).isoformat())
            self.assertEqual(Decimal(later["selected_hour_msu"]), Decimal("68.75"))
            jobs = later["accounting"]
            self.assertEqual(jobs["window_hour"], clock(14).isoformat())
            self.assertNotIn("peak_hour", jobs)
            self.assertEqual(jobs["hours"], [clock(h).isoformat() for h in range(11, 15)])
            self.assertEqual({row["job"] for row in jobs["jobs"]}, {"OTHERJOB"})
            # Raw fixture: 4 quarters/hour at 0.1 MSU per GP second. The two runs
            # record 800 and 700 seconds respectively inside this four-hour window.
            self.assertEqual({r["jes_id"]: Decimal(r["observed_peak_contribution_msu"])
                              for r in jobs["jobs"]}, {"JOB00001": 20, "JOB00002": Decimal("17.5")})
            self.assertEqual(Decimal(jobs["identified_run_sum_msu"]), Decimal("37.5"))
            inactive = self.interval(report, entry, 12)
            self.assertEqual(inactive["status"], "no_active_lpars")
            self.assertEqual(inactive["active_lpars"], [])
            self.assertEqual(Decimal(inactive["selected_hour_msu"]), 0)
            self.assertIsNone(inactive["accounting"])
            first_hour = self.interval(report, entry, 8)
            early = first_hour["accounting"]
            self.assertEqual((early["window_start"], early["window_end_exclusive"]),
                             (clock(5).isoformat(), clock(9).isoformat()))
            only_service = next(r for r in early["jobs"] if r["jes_id"] == "JOB00002")
            measured = [cell["observed_gp_msu"] for cell in only_service["by_hour"]]
            self.assertEqual(measured[:3], [None, None, None])
            self.assertEqual(Decimal(measured[3]), 40)
            self.assertEqual(Decimal(early["identified_run_sum_msu"]), 10)
            self.assertIsNone(early["quality"]["complete_job_capture"])

    def test_incomplete_period_allows_known_hour_and_withholds_unknown_hour(self):
        self.capture(missing_registration=True)
        with self.archive(all_job_hours=True) as report:
            entry = self.product(report, PRODUCT)
            self.assertEqual(entry["status"], "incomplete_period")
            self.assertEqual(sorted(row["hour"] for row in entry["interval_windows"]),
                             [clock(h).isoformat() for h in range(8, 16)])
            unknown = self.interval(report, entry, 9)
            self.assertEqual(unknown["status"], "incomplete_hour")
            for key in ("accounting", "active_lpars", "selected_hour_msu", "peak_hour", "raw_peak_msu"):
                self.assertIsNone(unknown[key])
            known = self.interval(report, entry, 14)
            self.assertEqual(known["status"], "available")
            self.assertEqual(known["active_lpars"], [B])
            self.assertIsNone(known["peak_hour"])
            self.assertIsNone(known["raw_peak_msu"])
            self.assertEqual(Decimal(known["accounting"]["identified_run_sum_msu"]), Decimal("37.5"))

    def test_invalid_requests_preserve_existing_report(self):
        self.capture()
        prior = b"prior output"
        self.output.write_bytes(prior)
        for options in (("--job-hour", clock(14).isoformat()),
                        ("--peak-jobs", "--job-hour", clock(16).isoformat()),
                        ("--peak-jobs", "--job-hour", "2025-01-10T08:15:00"),
                        ("--peak-jobs", "--job-hour", "2025-01-10T08:00:00Z"),
                        ("--peak-jobs", "--job-hour", "bad")):
            with self.subTest(options=options):
                result = self.command(*options)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.output.read_bytes(), prior)

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set browser for GUI acceptance")
    def test_browser_selects_nonpeak_window_and_exports_its_lpar_metric_and_period_reference(self):
        self.capture()
        with self.archive(job_hours=[clock(14).isoformat()]) as report:
            entry = self.product(report, "DEMO-DECLARED")
            target, = [r for r in entry["interval_windows"] if r["hour"] == clock(14).isoformat()]
            initial = report.read(entry["html"]).decode()
            page = report.read(target["html"]).decode()
        click_target = """
<script>
const selector = 'a[href="' + TARGET + '"]';
const target = document.querySelector('svg ' + selector);
if (target && document.querySelector('#job-intervals ' + selector)) {
  target.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true, view:window}));
}
else fetch('/result', {method:'POST', body:JSON.stringify({error:'Missing interval link'})});
</script>""".replace("TARGET", json.dumps(target["html"]))
        export_csv = """
<script>
(async () => {
  try {
    document.querySelector('#product-ranking input[value="DEMOA1"]').click();
    const metric = document.querySelector('#hourly-job-metric');
    metric.value = 'observed_gp_msu';
    metric.dispatchEvent(new Event('change', {bubbles:true}));
    HTMLAnchorElement.prototype.click = async function() {
      const body = await (await fetch(this.href)).text();
      await fetch('/result', {method:'POST',body:JSON.stringify({csv:body, path:location.pathname, file:this.download})});
    };
    document.querySelector('#export-job-ranking').click();
  } catch (error) {
    await fetch('/result', {method:'POST', body:JSON.stringify({error:String(error)})});
  }
})();
</script>"""
        path = "/" + target["html"]
        result = run_browser_page(initial + click_target, os.environ["COST_ANALYZER_TEST_BROWSER"],
                                  {path: page + export_csv})
        self.assertIn("csv", result, result)
        self.assertEqual(result["path"], path)
        self.assertEqual(result["file"], "product-window-jobs.csv")
        rows = list(csv.DictReader(io.StringIO(result["csv"].lstrip("\ufeff"), newline=""), strict=True))
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(json.loads(row["selected_lpars"]), [B])
            self.assertEqual(row["selected_hour_local"], clock(14).isoformat())
            self.assertEqual(row["peak_hour_local"], clock(15).isoformat())
            self.assertEqual(Decimal(row["selected_hour_raw_product_msu"]), Decimal("116.5"))
            self.assertEqual(Decimal(row["raw_product_peak_msu"]), Decimal("270.5"))
            self.assertEqual(row["window_start_local"], clock(11).isoformat())
            self.assertEqual(row["window_end_exclusive_local"], clock(15).isoformat())
        columns = ["observed_gp_msu_" + clock(h).isoformat() for h in range(11, 15)]
        self.assertEqual({r["jes_id"]: [Decimal(r[c]) for c in columns] for r in rows},
                         {"JOB00001": [80, 0, 0, 0], "JOB00002": [40, 10, 10, 10]})

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set browser for GUI acceptance")
    def test_portable_demo_changes_visible_sandbox_to_selected_interval(self):
        demo = Path(__file__).with_name("Start.html").read_text()
        # Sandboxed pages have distinct origins. Interact inside each frame and
        # observe navigation from the parent, as a user's two clicks would do.
        child = """
<script>
addEventListener('message', event => {
  if (event.data === 'choose-14') {
    const link = Array.from(document.querySelectorAll('#job-intervals a')).find(
      element => element.textContent === '2025-01-10T14:00:00');
    if (link) link.click();
    else parent.postMessage({error:'missing demo hour'}, '*');
  } else if (event.data === 'inspect-hour') {
    const context = document.querySelector('#product-ranking')?.dataset.context;
    const members = Array.from(document.querySelectorAll('#product-ranking input:checked'), b => b.value);
    const jobs = Array.from(document.querySelectorAll('#selected-job-rows tr[data-rank]'), r => r.cells[3].textContent);
    parent.postMessage({context:context && JSON.parse(context), members, jobs}, '*');
  }
});
</script>"""
        demo = re.sub(r'"( hidden)?></iframe>', lambda end: escape(child, quote=True) + end.group(), demo)
        parent = """
<script>
const start = document.querySelector('iframe[title="Change Job/STC interval"]');
addEventListener('load', () => {
  document.querySelector('nav a[href="#' + start.id + '"]').click();
  start.contentWindow.postMessage('choose-14', '*');
});
addEventListener('hashchange', () => {
  const frame = document.getElementById(location.hash.slice(1));
  if (frame && frame !== start) frame.contentWindow.postMessage('inspect-hour', '*');
});
addEventListener('message', e => {
  if (!e.data || typeof e.data !== 'object') return;
  const frame = Array.from(document.querySelectorAll('iframe')).find(f => f.contentWindow === e.source);
  if (frame) fetch('/result', {method:'POST',body:JSON.stringify({...e.data,visible:!frame.hidden})});
});
</script>"""
        result = run_browser_page(demo + parent, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertIn("context", result, result)
        self.assertTrue(result["visible"])
        self.assertEqual(result["context"]["selected_hour_local"], clock(14).isoformat())
        self.assertEqual(result["context"]["peak_hour_local"], clock(11).isoformat())
        self.assertEqual(Decimal(result["context"]["selected_hour_raw_product_msu"]), Decimal("68.75"))
        self.assertEqual(result["members"], [B])
        self.assertEqual(result["jobs"], ["OTHERJOB", "OTHERJOB"])
