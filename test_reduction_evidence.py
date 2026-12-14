"""Site references in the ordinary Workbench reduction archive and its linked report."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
MODEL = EX / "reductions-evidence-model.json"
CSV = EX / "reductions.csv"
BROWSER = os.environ.get("COST_ANALYZER_TEST_BROWSER")
REGISTERED = "DEMO-REGISTERED"


class ReductionEvidence(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "report.zip"
        self.model = self.root / "model.json"
        self.credits = self.root / "credits.csv"

    def cli(self, model=MODEL, credits=CSV, *extra, error=None):
        proc = subprocess.run([sys.executable, ROOT / "cost_analyzer.py", EX / "synthetic70.rdw",
                               EX / "evidence89.rdw", "--map", EX / "synthetic70-map.csv",
                               "--model", model, "--reductions", credits, "--out", self.out, *extra],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0 if error is None else 2, proc.stderr)
        if error is not None:
            self.assertIn(error, proc.stderr)
            self.assertEqual(self.out.read_bytes(), b"previous report")
            return
        with ZipFile(self.out) as archive:
            return json.loads(archive.read("adjustments.json"))

    def gap(self):
        self.credits.write_text(CSV.read_text().replace("CPC-A,DEMOA2,2025-01-10T11:00:00,zCAP,5\n", ""))

    def test_cli_references_replay_scaling_and_legacy(self):
        report = self.cli(MODEL, CSV, "--reduction-scaling-plan", EX / "demo-reduction-scaling-plan.json")
        self.assertEqual(report["peaks"], json.loads((EX / "reductions-expected.json").read_text())["peaks"])
        for name, rule in json.loads(MODEL.read_text())["reduction_policy"]["evidence"].items():
            self.assertEqual(report["component_evidence"][name], dict(rule, status="site_reference_unverified"))
        at_ten = {r["product"]: r for r in report["hours"] if r["cpc"] == "CPC-A" and "T10:" in r["hour"]}
        self.assertEqual(at_ten[None]["adjusted_msu"], "115")
        self.assertEqual(at_ten[REGISTERED]["adjusted_msu"], "120")
        self.assertEqual(at_ten[REGISTERED]["contributing_lpars"], ["DEMOA1", "DEMOA2"])
        self.assertEqual(at_ten[REGISTERED]["applied_components"], ["Mobile"])
        with ZipFile(self.out) as archive:
            for name in ("capacity.json", "activity.csv"):
                archive.extract(name, self.root)
        replay = subprocess.check_output([sys.executable, ROOT / "reductions.py", self.root / "capacity.json",
                                          MODEL, CSV, "--activity", self.root / "activity.csv"])
        self.assertEqual(json.loads(replay), report)
        legacy = self.cli(EX / "reductions-model.json")
        self.assertEqual(legacy.pop("component_evidence"), {k: {"status": "unattested"} for k in ("Mobile","zCAP")})
        report.pop("component_evidence")
        self.assertEqual(legacy, report)
        with ZipFile(self.out) as archive:
            self.assertIn(b"Unattested", archive.read("adjustments.html"))

    def test_missing_component_withholds_only_affected_scope(self):
        self.gap()
        report = self.cli(MODEL, self.credits)
        rows = {r["product"]: r for r in report["hours"] if r["cpc"] == "CPC-A" and "T11:" in r["hour"]}
        self.assertEqual(rows[None]["missing_components"], [{"lpar":"DEMOA2","component":"zCAP"}])
        self.assertIsNone(rows[None]["adjusted_msu"])
        self.assertEqual(rows[REGISTERED]["reduction_msu"], "0")
        self.assertEqual(rows[REGISTERED]["adjusted_msu"], "145")
        peaks = {r["product"]:r for r in report["peaks"] if r["cpc"] == "CPC-A"}
        self.assertIsNone(peaks[None]["period_peak_reduction_msu"])
        self.assertEqual(peaks[REGISTERED]["period_peak_reduction_msu"], "10")

    def test_reject_ambiguous_or_invalid_rules_before_replacing_archive(self):
        self.out.write_bytes(b"previous report")
        for patch, error in [
            ({"population_id":"z-02"}, "duplicate reduction population"),
            ({"source":" "}, "source"), ({"approval_ref":False}, "approval_ref"),
            ({"unexpected":1}, "requires exactly"),
            ({"valid_from":"2025-01-10T09:00:00"}, "entire model period"),
            ({"end_exclusive":"2025-01-10T11:00:00"}, "entire model period"),
            ({"end_exclusive":"2025-01-10T12:30:00"}, "local whole hour"),
            ({"valid_from":"2025-01-10T08:00:00Z"}, "local whole hour")
        ]:
            with self.subTest(patch=patch):
                model = json.loads(MODEL.read_text())
                model["reduction_policy"]["evidence"]["Mobile"].update(patch)
                self.model.write_text(json.dumps(model))
                self.cli(self.model, error=error)
        self.model.write_text(MODEL.read_text().replace('"source":', '"source":"second", "source":'))
        self.cli(self.model, error="duplicate JSON key")
        for value in (None, {}, {"Mobile":{}}, {"Mobile":{}, "zCAP":{}, "Other":{}}):
            model = json.loads(MODEL.read_text())
            model["reduction_policy"]["evidence"] = value
            self.model.write_text(json.dumps(model))
            self.cli(self.model, error="exactly the declared components")

    def test_csv_integrity_and_precision(self):
        self.out.write_bytes(b"previous report")
        for original, replacement, error in [
            ("reduction_msu", "reduction_msu,reduction_msu", "expected columns"),
            ("reduction_msu", "reduction_msu,source", "expected columns"),
            ("Mobile,35", 'Mobile,"3"5', "malformed CSV"),
            ("Mobile,35", "Mobile,3__5", "invalid reduction decimal"),
            ("T10:00:00", "T10:00:00.0000001", "local YYYY"),
        ]:
            self.credits.write_text(CSV.read_text().replace(original, replacement))
            self.cli(MODEL, self.credits, error=error)
        self.credits.write_text(CSV.read_text().replace("Mobile,35", "Mobile,1e-32"))
        report = self.cli(MODEL, self.credits)
        row = next(r for r in report["hours"] if r["cpc"] == "CPC-A" and "T10:" in r["hour"]
                   and r["product"] == REGISTERED)
        self.assertEqual(row["reduction_msu"], "1E-32")
        self.assertEqual(row["adjusted_msu"], "154." + "9"*32)

    @unittest.skipUnless(BROWSER, "set COST_ANALYZER_TEST_BROWSER for linked report acceptance")
    def test_linked_hourly_trace(self):
        self.gap()
        self.model.write_text(MODEL.read_text().replace("DEMO extract R17", "<b>R17</b> & source"))
        self.cli(self.model, self.credits)
        with ZipFile(self.out) as archive:
            summary, detail = [archive.read(name + ".html").decode() for name in ("summary","adjustments")]
        probe = """<script>
const result={references:document.querySelector('table').innerText};
for(const row of document.querySelectorAll('details')){
  const button=row.querySelector('summary');
  button.click();
  result[button.innerText]=row.innerText;
}
fetch('/result',{method:'POST',body:JSON.stringify(result)});
</script>"""
        click = """<script>document.querySelector('a[href="adjustments.html"]').click()</script>"""
        page = run_browser_page(summary + click, BROWSER, {"/adjustments.html": detail + probe})
        for label in ("<b>R17</b> & source", "M-01", "Z-02", "DEMO review 42", "T08:00:00", "T12:00:00"):
            self.assertIn(label, page["references"])
        ten = page["CPC-A · 2025-01-10T10:00:00"]
        self.assertIn("Mobile\t35\tM-01", ten)
        self.assertIn("zCAP\t5\tZ-02", ten)
        self.assertIn("155\t40\t115", ten)
        self.assertIn("155\t35\t120", ten)
        eleven = page["CPC-A · 2025-01-10T11:00:00"]
        self.assertIn("zCAP\tMissing\tZ-02", eleven)
        self.assertIn("Mobile\t0\tM-01", eleven)
        self.assertIn("missing component", eleven)
