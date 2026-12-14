"""Normal binary analysis carries independent product capacity into planning."""
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from smf70 import iter_records
from smf89 import rows

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"


class ProductPlanning(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def report(self, capture=EX / "committee.rdw", config=EX / "committee-model.json", **options):
        target = self.root / "report.zip"
        build([capture], target, config, mapping=EX / "committee-job-map.csv", derive_profiles=True, **options)
        with ZipFile(target) as z:
            summary = z.read("summary.html").decode()
            page = z.read("planning.html").decode()
        payload = json.loads(re.search(r"const data=(.+);", page)[1])
        return payload["products"], summary, page

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run planning interactions")
    def test_peak_shift_and_undo_with_or_without_prices(self):
        for show in (True, False):
            with self.subTest(show_prices=show):
                model = json.loads((EX / "committee-model.json").read_text())
                model["evaluation_cost_tables"] = {"Alternative": {"DEMO-REGISTERED": {"flat_if_active":"31"}}}
                config = self.root / "two-tables.json"
                config.write_text(json.dumps(model))
                context, summary, page = self.report(config=config,show_prices=show)
                self.assertEqual("Alternative" in page,show)
                self.assertIn('href="planning.html">Model product peaks', summary)
                self.assertEqual("currency" in context, show)
                self.assertEqual(["tariff" in x for x in context["groups"]], [show, False])
                if not show:
                    self.assertNotIn('"currency":', page)
                    self.assertNotIn('"rate":', page)
                self.assertEqual(context["groups"][1]["membership"], [["DEMOA1"]] * 8)
                display = self.root / "planning.html"
                display.write_text(page)
                result = subprocess.run(["node", str(ROOT / "tests/planning-ui.cjs"),
                                         str(display), "priced" if show else "hidden"], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unreviewed_registration_flag_only_withholds_affected_product(self):
        capture = self.root / "gap.rdw"
        with (EX / "committee.rdw").open("rb") as source, capture.open("wb") as output:
            for record in iter_records(source):
                if record[5] == 89 and next(rows(record))[2] == "2025-01-10T11:00:00":
                    record = bytearray(record)
                    usage = int.from_bytes(record[44:48], "big")
                    record[usage + 72] = 0x80
                output.write(record)
        context, _, _ = self.report(capture)
        registered, fixed = context["groups"]
        self.assertEqual(registered["product"], "DEMO-REGISTERED")
        self.assertIsNone(registered["membership"][3])
        self.assertTrue(registered["coverage_issues"])
        self.assertEqual(fixed["membership"][3], ["DEMOA1"])
        self.assertFalse(fixed["coverage_issues"])

    def test_unverified_local_clock_never_yields_projected_product_peak(self):
        config = self.root / "different-local-clock.json"
        model = json.loads((EX / "committee-model.json").read_bytes())
        model.update(start="2025-01-10T09:00:00", end="2025-01-10T17:00:00")
        config.write_text(json.dumps(model))
        context, summary, page = self.report(config=config)
        self.assertIn('href="planning.html">Model product peaks', summary)
        self.assertIn('<h2>Modeled peak by CPC</h2>', page)
        for group in context["groups"]:
            self.assertEqual(group["membership"], [None]*8)
            self.assertEqual(group["coverage_issues"], ["Local product hours cannot be aligned to the captured GP clock."])


if __name__ == "__main__":
    unittest.main()
