"""Reconstruct two rows from IBM SCRT 30.1.0, Figure 33 (Product Max Contributors)."""
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_product_cap_demo import COBOL, DB2, LPARS, write_inputs


class ProductCapOracle(unittest.TestCase):
    def test_published_db2_and_cobol_earliest_peaks_and_partition_contributions(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            capture, config = write_inputs(directory)
            report = directory / "report.zip"
            counts = build([capture], report, config, historical=True)
            self.assertEqual(counts["records_read"], 315)
            with ZipFile(report) as z:
                results = json.loads(z.read("historical-caps.json"))["product_period_peaks"]
        products = {p["product"]: p for p in results}
        for name, cutoff, printed_peak, printed_lpars in [
            (DB2, "2024-10-03T14:00:00+00:00", "71", {"LPAR1": "0", "LPAR2": "37", "LPAR3": "34"}),
            (COBOL, "2024-10-04T10:00:00+00:00", "39", {"LPAR1": "0", "LPAR2": "39", "LPAR3": "0"}),
        ]:
            with self.subTest(product=name):
                product = products[name]
                peak = product["individual_candidate"]
                self.assertTrue(peak["coverage_complete"])
                self.assertEqual((peak["peak_msu"], peak["first_peak_hour_utc"]), (printed_peak, cutoff))
                selected, = [h for h in product["hours"] if h["hour_utc"] == cutoff]
                self.assertEqual(set(selected["active_lpars"]),
                                 {lpar for lpar, value in printed_lpars.items() if value != "0"})
                contributions = {r["lpar"]: r["individual_candidate_msu"]
                                 for r in product["first_peak_contributors"]}
                for lpar in LPARS:
                    if lpar not in selected["active_lpars"]:
                        contributions.setdefault(lpar, "0")
                self.assertEqual(contributions, printed_lpars)
                # Raw fields are invented and are not printed in Figure 33.
                self.assertEqual(product["raw"]["peak_msu"], "100")
                self.assertEqual(product["raw"]["first_peak_hour_utc"], "2024-10-03T15:00:00+00:00")
