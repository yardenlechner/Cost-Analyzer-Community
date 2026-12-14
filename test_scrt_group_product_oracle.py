"""Nine z/OS product rows from SCRT 30.1.0 Figure 277, Table 61 hour 80."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_group_product_demo import write_inputs


class GroupedProductOracle(unittest.TestCase):
    def test_binary_to_archive_matches_zos_product_totals_and_contributor_columns(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            capture, config = write_inputs(root)
            output = root / "report.zip"
            counts = build([capture], output, config, historical=True)
            self.assertEqual(counts["records_read"], 45)
            with ZipFile(output) as z:
                self.assertIsNone(z.testzip())
                result = json.loads(z.read("historical-caps.json"))
        products = {r["product"]: r for r in result["product_period_peaks"]}
        # Published Figure 277 columns LPAR1, LPAR2, LPAR3 and GROUP LGRPA.
        # LPAR4 runs z/VSE and is outside the fixture.
        rows = [
            ("z/OS", 95, (25, 0, 0), 70), ("Db2", 70, (0, 0, 0), 70),
            ("CICS", 95, (25, 0, 0), 70), ("MQ", 70, (0, 0, 0), 70),
            ("IMS", 95, (25, 0, 0), 70), ("Domino", 44, (0, 0, 44), 0),
            ("File Manager", 53, (25, 28, 0), 0),
            ("WebSphere Application Server", 70, (0, 0, 0), 70),
            ("WebSphere MQ Workflow", 70, (0, 0, 0), 70),
        ]
        self.assertEqual(len(products), len(rows))
        for product, total, lpars, group in rows:
            with self.subTest(product=product):
                p = products[product]
                summary = p["group_candidate"]
                self.assertTrue(summary["coverage_complete"])
                self.assertEqual(summary["peak_msu"], str(total))
                self.assertEqual(summary["first_peak_hour_utc"], "2024-10-05T08:00:00+00:00")
                self.assertEqual(p["first_group_peak_contributors"], {
                    "lpars": dict(zip(("LPAR1", "LPAR2", "LPAR3"), map(str, lpars))),
                    "groups": {"LGRPA": str(group)}})
        db2 = products["Db2"]
        self.assertEqual(db2["raw"]["peak_msu"], "77")
        self.assertEqual(db2["individual_candidate"]["peak_msu"], "72")
        self.assertEqual(db2["group_candidate"]["peak_msu"], "70")
