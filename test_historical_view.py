"""Follow the two different historical peaks into their hourly measurements."""
import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_historical_peak_demo import write_inputs
from test_product_export_browser import run_browser_page


@unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set a GUI browser to test the report links")
class HistoricalView(unittest.TestCase):
    def test_peak_links_open_the_corresponding_hour(self):
        with tempfile.TemporaryDirectory() as directory:
            capture, config = write_inputs(directory)
            output = Path(directory) / "report.zip"
            build([capture], output, config, historical=True)
            with ZipFile(output) as archive:
                page = archive.read("historical-caps.html").decode()
        probe = """<script>
const writer = document.querySelector('section');
const peaks = writer.querySelectorAll('tbody')[0].rows;
const followed = Array.from(peaks, peak => {
  const link = peak.querySelector('a');
  link.click();
  const hour = document.activeElement;
  return [hour.cells[0].textContent, hour.cells[2].textContent, hour.cells[6].textContent,
          hour.closest('details').open];
});
fetch('/result', {method:'POST',body:JSON.stringify({followed})});
</script>"""
        result = run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(result.get("followed"), [
            ["2025-01-10T23:00:00+00:00", "120", "70", True],
            ["2025-01-11T01:00:00+00:00", "90", "80", True],
        ])

    def test_gap_link_opens_hour_and_its_uncovered_time(self):
        from examples.make_coverage_gap_demo import write_inputs as gap_inputs

        with tempfile.TemporaryDirectory() as directory:
            capture, config = gap_inputs(directory)
            output = Path(directory) / "gaps.zip"
            build([capture], output, config, historical=True)
            with ZipFile(output) as archive:
                page = archive.read("historical-caps.html").decode()
        probe = """<script>
const writer = Array.from(document.querySelectorAll('section')).find(section => section.querySelector('h2').textContent.startsWith('DEMOA1'));
const partial = writer.querySelector('details.partial-hours');
partial.open = true;
const cells = partial.querySelectorAll('tbody tr')[1].cells;
cells[0].querySelector('a').click();
const row = document.activeElement;
fetch('/result',{method:'POST',body:JSON.stringify({time:row.cells[0].textContent,
  missing:row.cells[row.cells.length-1].textContent,open:row.closest('details').open,
  total:writer.querySelector('strong').textContent})});
</script>"""
        self.assertEqual(run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"]),
                         dict(time="2025-01-11T00:00:00+00:00", missing="30 min", open=True, total="45 min"))
