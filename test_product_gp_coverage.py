"""Trace selected local product windows to independent GP evidence."""
from datetime import timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from examples.make_product_jobs import A, B, CPC, PRODUCT, build_capture, clock
from gp_control import local_clock
from product_gp_coverage import CoverageIndex
from test_product_export_browser import run_browser_page


class ProductGPCoverage(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def archive(self, derive=True, **options):
        output = build_capture(self.root, job_hours=[clock(hour) for hour in (8, 12, 14)],
                               derive_profiles=derive, **options)
        archive = ZipFile(output)
        self.addCleanup(archive.close)
        return archive

    def selected(self, archive, product, hour=None):
        manifest = json.loads(archive.read("product-job-windows.json"))
        entry = next(row for row in manifest if row["product"] == product)
        if hour is not None:
            entry = next(row for row in entry["interval_windows"] if row["hour"] == clock(hour).isoformat())
        return (json.loads(archive.read(entry["json"])), archive.read(entry["html"]).decode())

    def test_binary_signed_coverage_at_first_peak_and_switched_tied_peak(self):
        archive = self.archive()
        first, html = self.selected(archive, PRODUCT)
        a = first["gp_coverage"]["rows"]
        self.assertEqual([row["lpar"] for row in a], [A] * 4)
        self.assertEqual([row["hour_local"] for row in a], [clock(h).isoformat() for h in range(8, 12)])
        self.assertEqual([row["hour_utc"] for row in a], [clock(h).replace(tzinfo=timezone.utc).isoformat()
                                                         for h in range(6, 10)])
        self.assertEqual([row["captured_gp_seconds"] for row in a], ["400", "400", "1200", "1200"])
        self.assertEqual([row["dispatch_gp_seconds"] for row in a], ["500", "500", "1000", "1200"])
        self.assertEqual([row["total_dispatch_gp_seconds"] for row in a], ["508", "508", "1008", "1208"])
        self.assertEqual(a[2]["difference_seconds"], "-200")
        self.assertEqual(Decimal(a[2]["ibm_capture_percent"]),
                         (Decimal(120000)/Decimal(1008)).quantize(Decimal(".000000001")))
        self.assertIn('href="#product-gp-coverage"', html)
        self.assertIn('href="gp-control.html"', html)
        self.assertIn('GP capture % of total dispatch', html)
        later, _ = self.selected(archive, PRODUCT, 14)
        b = later["gp_coverage"]["rows"]
        self.assertEqual([row["lpar"] for row in b], [B] * 4)
        self.assertEqual([row["hour_local"] for row in b], [clock(h).isoformat() for h in range(11, 15)])
        self.assertEqual([row["total_dispatch_gp_seconds"] for row in b], ["2808", "2808", "2808", None])
        self.assertEqual(b[-1]["captured_gp_seconds"], "100")
        self.assertIsNone(b[-1]["ibm_capture_percent"])
        self.assertEqual(b[-1]["status"], "unresolved")
        self.assertEqual(later["peak_hour"], first["peak_hour"])

    def test_unavailable_is_distinct_from_zero_and_no_product_roster(self):
        archive = self.archive()
        early, _ = self.selected(archive, PRODUCT, 8)
        self.assertEqual([r["status"] for r in early["gp_coverage"]["rows"]],
                         ["outside_local_period"] * 3 + ["compared"])
        for row in early["gp_coverage"]["rows"][:3]:
            self.assertIsNone(row["captured_gp_seconds"])
            self.assertIsNone(row["hour_utc"])
        empty, html = self.selected(archive, PRODUCT, 12)
        self.assertEqual(empty["status"], "no_active_lpars")
        self.assertNotIn("gp_coverage", empty)
        self.assertNotIn('id="product-gp-coverage"', html)
        unresolved, _ = self.selected(self.archive(missing_registration=True), PRODUCT)
        self.assertEqual(unresolved["status"], "incomplete_period")
        self.assertNotIn("gp_coverage", unresolved)

    def test_no_gp_claim_without_derived_evidence(self):
        archive = self.archive(derive=False)
        report, html = self.selected(archive, PRODUCT)
        self.assertNotIn("gp_coverage", report)
        self.assertNotIn("gp-control.html", archive.namelist())
        self.assertNotIn("View GP coverage for this window", html)

    def test_unaligned_repeated_and_different_writer_not_joined(self):
        hour = clock(8).isoformat()
        utc, local = clock(6).replace(tzinfo=timezone.utc), clock(8)
        self.assertEqual(local_clock([(utc, local, timedelta(hours=1))]), (hour, []))
        self.assertEqual(local_clock([(utc, local + timedelta(minutes=30), timedelta(hours=1))]),
                         (None, [hour, clock(9).isoformat()]))
        self.assertEqual(local_clock([(utc, local, timedelta(minutes=30)),
                                     (utc + timedelta(minutes=30), local + timedelta(hours=1),
                                      timedelta(minutes=30))]), (None, [hour, clock(9).isoformat()]))
        baseline = dict(cpc=CPC, lpar=A, hour_local=hour, local_hour_candidates=[], hour_utc=utc.isoformat())
        second = dict(baseline, hour_utc=clock(7).replace(tzinfo=timezone.utc).isoformat())
        unaligned = dict(baseline, lpar=B, hour_local=None, local_hour_candidates=[hour])
        unrelated = dict(baseline, cpc="OTHER", lpar=B)
        report = CoverageIndex(dict(hours=[baseline, second, unaligned, unrelated]), {hour})
        a, b = report.window(dict(cpc=CPC, hours=[hour], lpars=[A, B]))["rows"]
        self.assertEqual(a["status"], "ambiguous_local_hour")
        self.assertEqual(len(a["candidate_utc_hours"]), 2)
        self.assertEqual(b["status"], "unaligned_local_hour")
        self.assertIsNone(b["dispatch_gp_seconds"])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set browser for GUI acceptance")
    def test_gp_table_follows_exact_ranking_selection(self):
        _, html = self.selected(self.archive(), "DEMO-DECLARED", 12)
        probe = r"""<script>
        const checks = [...document.querySelectorAll('#product-ranking input')];
        const visible = () => [...document.querySelectorAll('[data-gp-lpar]:not([hidden])')].map(x => x.dataset.gpLpar);
        const states = [visible()];
        document.querySelector('a[href="#product-gp-coverage"]').click();
        const focus = document.activeElement.id;
        checks[0].click(); states.push(visible());
        checks[1].click(); states.push(visible());
        checks[0].click(); states.push(visible());
        fetch('/result', {method:'POST', body: JSON.stringify({states, focus})});
        </script>"""
        result = run_browser_page(html.replace("</html>", probe + "</html>"), os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(result, dict(states=[[A, B] * 4, [B] * 4, [], [A] * 4], focus="product-gp-coverage"))


if __name__ == "__main__":
    unittest.main()
