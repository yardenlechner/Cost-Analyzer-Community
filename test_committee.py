import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from cost_analyzer import build
EX=Path(__file__).parent/"examples"
class CommitteeIntegration(unittest.TestCase):
    def test_from_four_raw_types(self):
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp)/"report.zip"
            counts=build([EX/"committee.rdw"],out,EX/"committee-model.json",mapping=EX/"committee-job-map.csv",historical=True,job_windows=True,derive_profiles=True,cap=EX/"defined-capacity.json",show_prices=True,contract_config=EX/"demo-contract.json",budget=EX/"demo-budget.csv")
            self.assertEqual(counts["records_read"],200)
            with ZipFile(out) as z:
                for view in ("summary.html","planning.html","cap.html","contract.html","historical-caps.html","jobs-peak-1.html","peak-jobs.html"):
                    self.assertIn(view,z.namelist())
                self.assertEqual(json.loads(z.read("cap-evaluation.json"))["after_peak_msu"],"65")
                self.assertEqual(json.loads(z.read("attribution-quality.json"))["matched_writer_intervals"],32)
    def test_multi_cpc_and_reductions(self):
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp)/"report.zip"
            build([EX/"synthetic70.rdw",EX/"evidence89.rdw"],out,EX/"reductions-model.json",EX/"synthetic70-map.csv",credits=EX/"reductions.csv")
            with ZipFile(out) as z:
                a=json.loads(z.read("capacity.json"))
                self.assertEqual(a["group_peaks"][0]["observed_peak_msu"],"161")
                b=json.loads(z.read("adjustments.json"))
                peak=next(p for p in b["peaks"] if p["cpc"]=="CPC-A" and p["product"] is None)
                self.assertEqual(peak["adjusted_observed_peak_msu"],"140")
