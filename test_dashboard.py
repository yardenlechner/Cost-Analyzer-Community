import json
import re
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from dashboard import PREVIEW_ROWS, render


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.result = {
            "hours": [{"cpc": "A", "hour": "2025-01-01T00:00:00", "lpar_means": {"L": Decimal("11.5")}, "complete": True}],
            "peaks": [{"cpc": "A", "product": "P", "peak_msu": Decimal("11.5"), "hours": ["2025-01-01T00:00:00"],
                       "coverage_complete": True, "estimated_period_peak_charge": Decimal("999.21"), "currency": "PRIVATE"}],
            "missing": [], "duplicates": 0, "basis": "Test fixture"
        }

    def data(self, html):
        return json.loads(re.search(r'<script id="report" type="application/json">(.*?)</script>', html, re.S)[1])

    def test_prices_really_omitted(self):
        html = render(self.result, {}, self.directory)
        self.assertNotIn("999.21", html)
        self.assertNotIn("PRIVATE", html)
        self.assertNotIn("charge", self.data(html)["peaks"][0])
        self.assertEqual(self.data(render(self.result, {}, self.directory, include_prices=True))["peaks"][0]["charge"], "999.21")

    def test_preview_and_scope(self):
        (self.directory / "jobs.csv").write_text("job,sid\n" + "</script>,A\n" * (PREVIEW_ROWS+2))
        html = render(self.result, {"jobs": PREVIEW_ROWS+2}, self.directory, source_label="<test & demo>")
        data = self.data(html)
        self.assertEqual(data["source"], "<test & demo>")
        self.assertNotIn("<test & demo>", html)
        self.assertEqual(len(data["evidence"]["jobs"]["rows"]), PREVIEW_ROWS)
        self.assertEqual(data["evidence"]["jobs"]["total"], PREVIEW_ROWS+2)
        self.assertIn("</script>", data["evidence"]["jobs"]["rows"][0])
        self.assertEqual(data["hours"][0]["lpar_means"]["L"], "11.5")
        self.assertNotIn('href="planning.html"', html)
        (self.directory / "planning.html").touch()
        self.assertIn('href="planning.html"', render(self.result, {}, self.directory))

    def test_unknown_scope_is_distinct_from_capacity_gaps_and_prices(self):
        self.result["unknown_product_hours"] = [{"cpc": "A", "hour": "2025-01-01T00:00:00", "product": "P"}]
        self.result["peaks"][0].update(second_distinct_peak_msu=Decimal("10.125"),
                                       second_distinct_hours=["2025-01-01T01:00:00"])
        group = dict(group="Together", product="P", cpcs=["A","B"], coverage_complete=True,
                     observed_peak_msu=100, observed_peak_hours=[], second_distinct_msu=80,
                     second_distinct_hours=[], missing_hours=[], hourly=[], estimated_period_peak_charge="600.88",
                     currency="PRIVATE")
        self.result["group_peaks"] = [group]
        (self.directory / "product-audit.csv").write_text("cpc,lpar,hour,product,active,reason\nA,L,2025-01-01T00:00:00,P,unknown,no_coverage\n")
        data = self.data(render(self.result, {}, self.directory))
        self.assertEqual(data["evidence"]["activity"]["rows"][0][-1], "no_coverage")
        self.assertEqual(len(data["unknown"]), 1)
        self.assertEqual(data["missing"], [])
        self.assertEqual(data["peaks"][0]["second_distinct_peak_msu"], "10.125")
        self.assertNotIn("charge", data["groups"][0])
        self.assertNotIn("currency", data["groups"][0])
        self.assertEqual(self.data(render(self.result, {}, self.directory, include_prices=True))["groups"][0]["charge"], "600.88")
