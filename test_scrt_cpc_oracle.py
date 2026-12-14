"""N5 Figure 96 published values, counts and hour labels for two LPARs and CPC."""
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_cpc_peak_demo import write_inputs


class ScrtCpcOracle(unittest.TestCase):
    def test_reconstructed_binary_matches_all_three_printed_summary_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            capture, config = write_inputs(directory)
            output = directory / "report.zip"
            build([capture], output, config, historical=True)
            with ZipFile(output) as archive:
                report = json.loads(archive.read("historical-caps.json"))

        summaries = {row["lpar"]: row["individual_candidate"] for row in report["period_peaks"]}
        cpc, = report["cpc_period_peaks"]
        summaries["CPC"] = cpc["individual_candidate"]
        # Printed fields from SCRT 30.1.0, Figure 96, dated Jan 12 2024.
        for label, highest, first, second, next_hour in [
                ("LPAR1", "1611", "16", "1594", "17"),
                ("LPAR2", "1619", "17", "1607", "18"),
                ("CPC", "3213", "17", "3200", "16")]:
            with self.subTest(label=label):
                row = summaries[label]
                self.assertTrue(row["coverage_complete"])
                self.assertEqual((row["peak_msu"], row["peak_hour_count"], row["first_peak_hour_utc"]),
                                 (highest, 1, f"2024-01-12T{first}:00:00+00:00"))
                self.assertEqual((row["second_distinct_peak_msu"], row["second_distinct_hour_count"],
                                  row["first_second_distinct_hour_utc"]),
                                 (second, 1, f"2024-01-12T{next_hour}:00:00+00:00"))
        self.assertEqual(cpc["individual_candidate"]["sum_of_lpar_maxima_msu"], "3230")
        # These two raw fields describe only the invented cap scenario.
        self.assertEqual(cpc["raw"]["peak_msu"], "3389")
        self.assertEqual(cpc["raw"]["first_peak_hour_utc"], "2024-01-12T16:00:00+00:00")
