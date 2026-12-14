"""A two-CPC binary oracle for simultaneous UTC hour sums and independent coverage."""
import json
import os
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build
from make_demo import SYSTEMS, rdw_record
from test_product_export_browser import run_browser_page


START = datetime(2025, 2, 2, 22)
TIMES = [(START + timedelta(hours=i)).replace(tzinfo=timezone.utc).isoformat() for i in range(6)]
CPC_A = "3931-02-0000000000000001"
CPC_B = "3931-02-0000000000000002"
BASES = ((121, 100, 55, 70, 0, 70), (10, 35, 70, 65, 0, 65), (0,) * 6)
CAPS = ((70, 80, 60, 65, 50, 65), (12, 44, 0, 60, 75, 60), (0,) * 6)


def write_fixture(directory, fault=None):
    capture = directory / "capture.rdw"
    with capture.open("wb") as stream:
        for hour in range(6):
            for quarter in range(4):
                for writer, system in enumerate(SYSTEMS):
                    if fault == "gap" and (writer, hour, quarter) == (1, 2, 2):
                        continue
                    lac = BASES[writer][hour]
                    if writer < 2 and hour == 1 and quarter == 0:
                        lac += 1
                    if writer == 1 and hour in (3, 5) and quarter < 2:
                        lac += 1
                    local = START + timedelta(hours=hour, minutes=15 * quarter)
                    record = bytearray(rdw_record(system, local, lac))
                    partition, width, count = struct.unpack_from(">IHH", record, 60)
                    for index in range(count):
                        capacity = CAPS[index if writer < 2 else 2][hour]
                        struct.pack_into(">I", record, partition + width * index + 52, capacity)
                    if fault == "wla" and (writer, hour, quarter) == (1, 2, 2):
                        cpu = struct.unpack_from(">I", record, 36)[0]
                        struct.pack_into(">I", record, cpu + 32, 0)
                    stream.write(record)
    config = directory / "model.json"
    model = {"start": START.isoformat(), "end": (START + timedelta(hours=6)).isoformat(),
             "interval_minutes": 15, "cpcs": {CPC_A: ["DEMOA1", "DEMOA2"], CPC_B: ["DEMOB1"]},
             "products": {}, "planning_bounds_utc": {"start": TIMES[0], "end": "2025-02-03T04:00:00Z"}}
    config.write_text(json.dumps(model))
    return capture, config


class CoincidentAcceptance(unittest.TestCase):
    def report(self, fault=None):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            capture, config = write_fixture(root, fault)
            output = root / "report.zip"
            build([capture], output, config, historical=True)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                audit = json.loads(archive.read("historical-caps.json"))
                return {r["cpc"]: r for r in audit["cpc_period_peaks"]}, archive.read("historical-caps.html").decode()

    def test_hour_alignment_distinct_rank_and_second_cpc(self):
        machines, _ = self.report()
        machine = machines[CPC_A]
        self.assertEqual(machine["lpars"], ["DEMOA1", "DEMOA2"])
        hours = machine["hours"]
        self.assertEqual([h["hour_utc"] for h in hours], TIMES)
        self.assertEqual([Decimal(h["raw_msu"]) for h in hours], [131, 135.5, 125, 135.5, 0, 135.5])
        self.assertEqual([Decimal(h["individual_candidate_msu"]) for h in hours], [80, 115.25, 125, 125, 0, 125])
        for key, high, hits, second, second_hits in [
            ("raw", [271, 2], (1, 3, 5), [131, 1], (0,)),
            ("individual_candidate", [125, 1], (2, 3, 5), [461, 4], (1,)),
        ]:
            series = machine[key]
            self.assertEqual(Decimal(series["sum_of_lpar_maxima_msu"]), 191 if key == "raw" else 150)
            self.assertEqual(series["peak_msu_fraction"], high)
            self.assertEqual(series["first_peak_hour_utc"], TIMES[hits[0]])
            self.assertEqual(series["peak_hours_utc"], [TIMES[i] for i in hits])
            self.assertEqual(series["second_distinct_peak_msu_fraction"], second)
            self.assertEqual(series["second_distinct_hours_utc"], [TIMES[i] for i in second_hits])
            self.assertEqual(machines[CPC_B][key]["sum_of_lpar_maxima_fraction"], [0, 1])
            self.assertEqual(machines[CPC_B][key]["peak_msu_fraction"], [0, 1])
            self.assertEqual(machines[CPC_B][key]["peak_hours_utc"], TIMES)

    def test_candidate_only_fault_and_missing_writer_quarter(self):
        for fault in ("wla", "gap"):
            with self.subTest(fault=fault):
                machines, _ = self.report(fault)
                machine = machines[CPC_A]
                broken = machine["hours"][2]
                self.assertEqual(broken["individual_unresolved_lpars"], ["DEMOA2"])
                self.assertIsNone(broken["individual_candidate_msu"])
                self.assertFalse(machine["individual_candidate"]["coverage_complete"])
                self.assertEqual(machine["individual_candidate"]["eligible_hours"], 5)
                self.assertIsNone(machine["individual_candidate"]["peak_msu"])
                self.assertIsNone(machine["individual_candidate"]["sum_of_lpar_maxima_msu"])
                if fault == "wla":
                    self.assertEqual(broken["raw_unresolved_lpars"], [])
                    self.assertEqual(Decimal(broken["raw_msu"]), 125)
                    self.assertEqual(machine["raw"]["peak_msu_fraction"], [271, 2])
                else:
                    self.assertEqual(broken["raw_unresolved_lpars"], ["DEMOA2"])
                    self.assertIsNone(broken["raw_msu"])
                    self.assertIsNone(machine["raw"]["peak_msu"])
                self.assertTrue(machines[CPC_B]["individual_candidate"]["coverage_complete"])

    @unittest.skipUnless(os.environ.get("COST_ANALYZER_TEST_BROWSER"), "set a browser for drill-down")
    def test_peak_to_cpc_hour_to_writer_hour(self):
        _, page = self.report()
        probe = """<script>
try {
  const peak = document.querySelector('section.cpc-coincident tbody');
  peak.rows[1].querySelector('a').click();
  const group = document.activeElement;
  const totals = Array.from(group.cells).slice(0, 3).map(c => c.textContent.trim());
  const link = group.querySelector('a[href^="#writer-1-hour-"]');
  link.click();
  const writer = document.activeElement;
  fetch('/result', {method:'POST',body:JSON.stringify({totals,writer:writer.id,
    raw:writer.cells[2].textContent,candidate:writer.cells[6].textContent,
    groupOpen:group.closest('details').open,writerOpen:writer.closest('details').open})});
} catch(error) { fetch('/result', {method:'POST',body:JSON.stringify({error:String(error)})}); }
</script>"""
        output = run_browser_page(page + probe, os.environ["COST_ANALYZER_TEST_BROWSER"])
        self.assertEqual(output, {"totals": [TIMES[2], "125", "125"], "writer": "writer-1-hour-2",
                                  "raw": "70", "candidate": "70", "groupOpen": True, "writerOpen": True})
