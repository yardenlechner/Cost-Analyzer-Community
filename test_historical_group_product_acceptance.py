"""Raw-to-report group limits across changing active members, including strict equality."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from examples.make_evidence import record as registration
from examples.make_product_cap_demo import CPC, LPARS, SIDS, capacity_record
from make_demo import ebcdic
from test_product_export_browser import run_browser_page


START = datetime(2025, 8, 10, 22)
TIMES = [(START + timedelta(hours=i)).replace(tzinfo=timezone.utc).isoformat() for i in range(4)]
VALUES = [(90, 70, 10), (70, 50, 10), (55, 45, 15), (40, 40, 30)]
ACTIVE = [(True, True, True), (True, False, True), (True, True, True), (False, False, False)]
GROUP_LIMITS = [60, 70, 65, 65]


def capture(directory, fault):
    binary = directory / "input.rdw"
    with binary.open("wb") as stream:
        for hour, values in enumerate(VALUES):
            moment = START + timedelta(hours=hour)
            for writer, value in enumerate(values):
                for quarter in range(4):
                    rec = capacity_record(moment + timedelta(minutes=15 * quarter), writer, value, 0,
                                          (80, 0, 0) if hour == 0 else (0, 0, 0))
                    first, width, _ = struct.unpack_from(">IHH", rec, 60)
                    for member in range(2):
                        entry = first + member * width
                        rec[entry + 56] = 0x40
                        rec[entry + 60:entry + 68] = ebcdic("FLEET", 8)
                        disagreement = fault == "cap" and hour == 0 and writer == 1
                        struct.pack_into(">I", rec, entry + 68, GROUP_LIMITS[hour] + int(disagreement))
                    stream.write(rec)
                if not (fault == "presence" and (hour, writer) == (1, 1)):
                    stream.write(registration(SIDS[writer], moment, int(ACTIVE[hour][writer])))
    end = START + timedelta(hours=4)
    config = directory / "model.json"
    config.write_text(json.dumps(dict(start=START.isoformat(), end=end.isoformat(), interval_minutes=15,
        cpcs={CPC: list(LPARS)}, registration_extract_complete=True,
        registration_systems=[dict(sid=sid, system=sid + "SYS", lpar=lpar, cpc=CPC)
                              for sid, lpar in zip(SIDS, LPARS)],
        products={"TEST": {"activity": {"type":"registration89", "owner":"DEMO", "product_ids":["DM000001"]}}},
        planning_bounds_utc=dict(start=TIMES[0], end=end.replace(tzinfo=timezone.utc).isoformat()))))
    return binary, config


def nonzero(columns):
    return {kind: {name: value for name, value in entries.items() if value != "0"}
            for kind, entries in columns.items()}


class HistoricalGroupProductAcceptance(unittest.TestCase):
    def report(self, fault=None):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            source, config = capture(directory, fault)
            out = directory / "result.zip"
            build([source], out, config, historical=True)
            with ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                p, = json.loads(z.read("historical-caps.json"))["product_period_peaks"]
                return p, z.read("historical-caps.html").decode()

    def test_peak_reorders_and_ties_with_distinct_contributors(self):
        p, page = self.report()
        self.assertEqual([h["group_candidate_msu"] for h in p["hours"]], ["70", "80", "80", "0"])
        self.assertEqual(p["raw"]["peak_msu"], "170")
        self.assertEqual(p["individual_candidate"]["peak_msu"], "160")
        g = p["group_candidate"]
        self.assertEqual((g["peak_msu"], g["peak_hours_utc"], g["second_distinct_peak_msu"]),
                         ("80", TIMES[1:3], "70"))
        self.assertEqual(nonzero(p["first_group_peak_contributors"]),
                         {"lpars":{"LPAR1":"70", "LPAR3":"10"}, "groups":{}})
        self.assertEqual(nonzero(p["hours"][2]["group_contributors"]),
                         {"lpars":{"LPAR3":"15"}, "groups":{"FLEET":"65"}})
        self.assertEqual(nonzero(p["hours"][3]["group_contributors"]), {"lpars":{}, "groups":{}})
        self.assertIn("Compare 2 tied peak hours for TEST", page)
        for i, cells in [(1, ("70", "0", "10", "0")), (2, ("0", "0", "15", "65"))]:
            link = f'<a href="#product-0-hour-{i}">{TIMES[i]}</a>'
            self.assertIn(f'<th scope="row">{link}</th>' +
                          "".join(f"<td>{cell}</td>" for cell in cells), page)

    def test_writer_disagreement_withholds_only_group_peak(self):
        p, page = self.report("cap")
        self.assertNotIn('class="tied-product-peaks"', page)
        self.assertEqual(p["individual_candidate"]["peak_msu"], "160")
        self.assertIsNone(p["group_candidate"]["peak_msu"])
        self.assertEqual(p["group_candidate"]["eligible_hours"], 3)
        self.assertIsNone(p["first_group_peak_contributors"])
        self.assertIsNone(p["hours"][0]["group_candidate_msu"])
        self.assertTrue(p["hours"][0]["group_issues"])

    def test_unknown_activity_withholds_hour_and_does_not_become_zero(self):
        p, page = self.report("presence")
        blocked = page.split("Why the TEST peak is unavailable</summary>")[1].split("</details>")[0]
        self.assertIn('href="#product-0-hour-1"', blocked)
        self.assertIn("product activity or local capacity coverage unavailable", blocked)
        self.assertNotIn("How TEST reached its peak", page)
        self.assertIsNone(p["hours"][1]["group_candidate_msu"])
        self.assertIsNone(p["group_candidate"]["peak_msu"])
        self.assertEqual(p["hours"][3]["group_candidate_msu"], "0")

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set browser to exercise tied hours")
    def test_second_group_peak_opens_its_own_hour_and_writer(self):
        _, page = self.report()
        probe = """<script>
try {
  const disclosure = document.querySelector('details.tied-product-peaks');
  disclosure.querySelector('summary').click();
  const selected = disclosure.querySelector('tbody').rows[1];
  const values = Array.from(selected.cells, cell => cell.textContent);
  selected.querySelector('a').click();
  const hour = document.activeElement;
  Array.from(hour.querySelectorAll('a')).find(link => link.textContent === 'LPAR3').click();
  const writer = document.activeElement;
  fetch('/result', {method:'POST', body:JSON.stringify({
    values, hour:hour.id, writer:writer.id, candidate:writer.cells[6].textContent,
    open: disclosure.open && hour.closest('details').open && writer.closest('details').open
  })});
} catch(e) {fetch('/result', {method:'POST',body:JSON.stringify({error:String(e)})});}
</script>"""
        self.assertEqual(run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"]), {
            "values": [TIMES[2], "0", "0", "15", "65"], "hour": "product-0-hour-2",
            "writer": "writer-2-hour-2", "candidate": "15", "open": True})

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set browser to exercise evidence links")
    def test_group_peak_opens_hour_and_writer_in_browser(self):
        _, page = self.report()
        probe = """<script>
try {
  const group = document.querySelector('section.product-historical tbody').rows[2];
  group.querySelector('a').click();
  const hour = document.activeElement;
  const writer = Array.from(hour.querySelectorAll('a')).find(a => a.textContent === 'LPAR3');
  writer.click();
  const row = document.activeElement;
  fetch('/result', {method:'POST',body:JSON.stringify({
    hour:hour.id, utc:row.cells[0].textContent, candidate:row.cells[6].textContent,
    open:hour.closest('details').open && row.closest('details').open
  })});
} catch(e) {fetch('/result', {method:'POST',body:JSON.stringify({error:String(e)})});}
</script>"""
        self.assertEqual(run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"]),
                         {"hour":"product-0-hour-1", "utc":TIMES[1], "candidate":"10", "open":True})
