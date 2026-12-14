"""Synthetic SMF 70 and 89 records with different raw and individual product peaks."""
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
from make_demo import SYSTEMS, rdw_record
from test_product_export_browser import run_browser_page

CPC = "3931-02-0000000000000001"
A, B = "DEMOA1", "DEMOA2"
LOCAL = datetime(2025, 2, 4)
UTC = datetime(2025, 2, 3, 22, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
TIMES = [(UTC + i * HOUR).isoformat() for i in range(4)]


def fixture(directory, fault):
    levels = ((160, 60, 25, 10), (20, 80, 110, 10))
    limits = ((30, 0, 0, 0), (0, 40, 100, 0))
    roster = ((True, False), (True, True), (False, True), (False, False))
    capture = directory / "capture.rdw"
    with capture.open("wb") as stream:
        for hour, active in enumerate(roster):
            start = LOCAL + hour * HOUR
            for writer, system in enumerate(SYSTEMS[:2]):
                offset_seconds = 3600 if fault == "different_writer_offset" and writer == 1 else 7200
                for q in range(4):
                    if fault == "absent_active" and hour == 1 and writer == 0:
                        continue
                    rec = bytearray(rdw_record(system, start + timedelta(minutes=q*15), levels[writer][hour]))
                    prod = struct.unpack_from(">I", rec, 28)[0]
                    cpu = struct.unpack_from(">I", rec, 36)[0]
                    part, width, _ = struct.unpack_from(">IHH", rec, 60)
                    struct.pack_into(">q", rec, prod + 60, offset_seconds * 1_000_000 * 4096)
                    for index in (0, 1):
                        struct.pack_into(">I", rec, part + width * index + 52, limits[index][hour])
                    if (hour, writer) == (0, 1) or (fault == "wla" and (hour, writer) == (1, 0)):
                        struct.pack_into(">I", rec, cpu + 32, 0)
                    stream.write(rec)
                if fault != "unknown_89" or (hour, writer) != (0, 1):
                    stream.write(registration(system[2], start, int(active[writer])))
    # A mismatch shifts the UTC window by one hour while the records retain +02:00.
    first = UTC + HOUR if fault == "offset" else UTC
    model = {"start": LOCAL.isoformat(), "end": (LOCAL + 4*HOUR).isoformat(),
             "interval_minutes": 15, "cpcs": {CPC: [A, B]}, "registration_extract_complete": True,
             "registration_systems": [{"sid": x[2], "system": x[2]+"SYS", "cpc": CPC, "lpar": x[3]}
                                      for x in SYSTEMS[:2]],
             "products": {"DEMO": {"activity": {"type": "registration89", "owner": "DEMO",
                                                 "product_ids": ["DM000001"]}}},
             "planning_bounds_utc": {"start": first.isoformat(), "end": (first+4*HOUR).isoformat()}}
    config = directory / "model.json"
    config.write_text(json.dumps(model))
    return capture, config


class HistoricalProductAcceptance(unittest.TestCase):
    def report(self, fault=None):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            capture, model = fixture(base, fault)
            output = base/"out.zip"
            build([capture], output, model, historical=True)
            with ZipFile(output) as z:
                self.assertIsNone(z.testzip())
                product, = json.loads(z.read("historical-caps.json"))["product_period_peaks"]
                return product, z.read("historical-caps.html").decode()

    def test_registered_roster_and_individual_cap_change_peak(self):
        p, _ = self.report()
        self.assertEqual(p["raw"]["peak_msu"], "160")
        self.assertEqual(p["raw"]["peak_hours_utc"], TIMES[:1])
        self.assertEqual(p["individual_candidate"]["peak_msu"], "100")
        self.assertEqual(p["individual_candidate"]["peak_hours_utc"], TIMES[1:3])
        self.assertEqual(p["individual_candidate"]["second_distinct_peak_msu"], "30")
        self.assertEqual([h["active_lpars"] for h in p["hours"]], [[A], [A,B], [B], []])
        self.assertEqual([h["raw_msu"] for h in p["hours"]], ["160","140","110","0"])
        self.assertEqual([h["individual_candidate_msu"] for h in p["hours"]], ["30","100","100","0"])
        self.assertEqual([h["hour_local"] for h in p["hours"]], [(LOCAL + i*HOUR).isoformat() for i in range(4)])
        self.assertEqual([(r["lpar"], r["individual_candidate_msu"]) for r in p["first_peak_contributors"]],
                         [(A,"60"), (B,"40")])

    def test_missing_candidate_cannot_suppress_independent_raw_result(self):
        p, _ = self.report("wla")
        self.assertEqual(p["raw"]["peak_msu"], "160")
        self.assertIsNone(p["individual_candidate"]["peak_msu"])
        self.assertEqual(p["individual_candidate"]["eligible_hours"], 3)
        self.assertIsNone(p["first_peak_contributors"])

    def test_unknown_presence_missing_writer_or_misaligned_clock_withhold_period_result(self):
        for fault in ("unknown_89","absent_active","offset","different_writer_offset"):
            with self.subTest(fault=fault):
                p, _ = self.report(fault)
                for measure in ("raw","individual_candidate"):
                    self.assertFalse(p[measure]["coverage_complete"])
                    self.assertIsNone(p[measure]["peak_msu"])
                self.assertIsNone(p["first_peak_contributors"])
                if fault in ("offset", "different_writer_offset"):
                    self.assertEqual(p["raw"]["eligible_hours"], 0)
                elif fault == "unknown_89":
                    self.assertIsNone(p["hours"][0]["active_lpars"])
                    self.assertIsNone(p["hours"][0]["raw_msu"])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set browser for drill-down")
    def test_first_candidate_peak_opens_same_hour_writer_evidence(self):
        _, page = self.report()
        probe = """<script>
try {
  const product = document.querySelector('section.product-historical');
  product.querySelector('tbody').rows[1].querySelector('a').click();
  const hour = document.activeElement;
  hour.querySelector('a[href^="#writer-1-hour-"]').click();
  const writer = document.activeElement;
  fetch('/result', {method:'POST',body:JSON.stringify({
    hour:hour.id, writer:writer.id, utc:writer.cells[0].textContent,
    raw:writer.cells[2].textContent, candidate:writer.cells[6].textContent,
    hourOpen:hour.closest('details').open, writerOpen:writer.closest('details').open
  })});
} catch(error) {
  fetch('/result', {method:'POST',body:JSON.stringify({error:String(error)})});
}
</script>"""
        result = run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(result, {"hour":"product-0-hour-1", "writer":"writer-1-hour-1",
                                  "utc":TIMES[1], "raw":"80", "candidate":"40",
                                  "hourOpen":True, "writerOpen":True})
