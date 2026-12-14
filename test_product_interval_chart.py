"""Check the chart distinguishes a measured zero, a missing hour and a verified peak."""
import unittest
from xml.etree import ElementTree

from product_interval_chart import render


class IntervalChartTest(unittest.TestCase):
    def test_line_breaks_at_unknown_hour_and_links_only_prepared_reports(self):
        hours = [f"2025-01-10T0{i}:00:00" for i in range(6)]
        values = [8, 6, None, 0, 8, 7]
        rows = [{"hour": hour, "product_means": {"P": value} if value is not None else {}}
                for hour, value in zip(hours, values)]
        windows = [{"hour": hours[i], "html": f"window-{i}.html"} for i in (0, 4, 5)]
        ns = {"s": "http://www.w3.org/2000/svg"}
        doc = ElementTree.fromstring(render(rows, "P", windows, hours[4], hours[0]))
        links = doc.findall(".//s:a", ns)
        self.assertEqual([link.get("href") for link in links], [r["html"] for r in windows])
        titles = [element.text for element in doc.findall(".//s:title", ns)]
        self.assertTrue(titles[2].endswith("unavailable"))
        self.assertTrue(titles[3].endswith("0 raw MSU"))
        self.assertEqual(len(doc.findall(".//s:circle", ns)), 5)
        line = doc.find('.//s:path[@stroke="#125b75"]', ns)
        self.assertEqual([t for t in line.get("d").split() if t in {"M", "L"}],
                         ["M", "L", "M", "L", "L"])
        self.assertEqual(len(doc.findall('.//s:rect[@fill="#ffe4d9"]', ns)), 4)
        self.assertEqual(len(doc.findall('.//s:path[@stroke="#702240"]', ns)), 1)

    def test_unverified_peak_has_no_cross_and_zero_series_renders(self):
        row = {"hour": "2025-01-10T12:00:00", "product_means": {"P": 0}}
        html = render([row], "P", [], None, None)
        self.assertIn("0 raw MSU", html)
        self.assertNotIn('stroke="#702240"', html)
        self.assertNotIn('fill="#ffe4d9"', html)
