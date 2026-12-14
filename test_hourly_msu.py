"""Acceptance for modeled hourly GP dispatch vs raw R4HA, from binary to browser."""
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from decimal import Decimal
from examples.make_gp_control import capture
import framing
import smf70
from test_product_export_browser import run_browser_page

ROOT = Path(__file__).resolve().parent
EX = ROOT / "examples"
GP = EX / "gp-control.rdw"
CONFIG = EX / "committee-model.json"
CPC = "3931-02-0000000000000001"
GP_KEY = "dispatch_msu_per_hour"
LAC_KEY = "raw_mean_lac_msu_per_hour"


def archive(root, fixture=GP, model=CONFIG, *, mapping=EX / "committee-job-map.csv"):
    path = root / "report.zip"
    build([fixture], path, model, mapping)
    return ZipFile(path)


def data(report):
    return json.loads(report.read("hourly-msu.json"))


def cpu_fixture(root, change):
    target = root / "edited.rdw"
    with GP.open("rb") as source, target.open("wb") as out:
        ordinal = 0
        for record in smf70.iter_records(source):
            if record[5] == 70:
                record = change(record, ordinal)
                ordinal += 1
            out.write(record)
    return target


def edited(record, offset, size, number):
    row = bytearray(record)
    row[offset:offset+size] = number.to_bytes(size, "big", signed=number < 0)
    return bytes(row)


class HourlyMsuTests(unittest.TestCase):
    def test_normal_report_pairs_independent_dispatch_and_lac_sequences(self):
        self.assertEqual(capture(), GP.read_bytes())
        with tempfile.TemporaryDirectory() as temp, archive(Path(temp)) as report:
            self.assertIsNone(report.testzip())
            self.assertIn(b'href="hourly-msu.html"', report.read("summary.html"))
            exported = data(report)
            self.assertEqual(exported["unit"], "MSU/h")
            [scope] = exported["series"]
            self.assertEqual((scope["cpc"], scope["lpar"]), (CPC, "DEMOA1"))
            hours = scope["hours"]
            # Four synthetic quarters per hour. Writer CP seconds = 125,125,250,300,25,50,100.
            # Multiply their hourly sum by 16 * 1/160. The other LPAR's CP, the
            # writer's zIIP, and two seconds of management per quarter must not enter.
            self.assertEqual([row[GP_KEY] for row in hours], ["50","50","100","120","10","20","40",None])
            self.assertEqual([row[LAC_KEY] for row in hours],
                             ["6.25","16.25","38.75","68.75","75","68","47.75","20.5"])
            self.assertEqual([(r[GP_KEY], r[LAC_KEY]) for r in hours[3:5]], [("120","68.75"),("10","75")])
            self.assertEqual((hours[0]["hour_local"], hours[0]["hour_utc"]),
                             ("2025-01-10T08:00:00", "2025-01-10T06:00:00+00:00"))
            self.assertEqual(hours[-1]["issues"], ["Nonshared or unknown cp weight"])
            self.assertNotIn("DEMO-REGISTERED", hours[0]["active_products"])
            self.assertIn("DEMO-REGISTERED", hours[2]["active_products"])
            self.assertEqual(hours[0]["unknown_products"], [])

    def test_missing_and_conflicting_evidence_never_becomes_zero(self):
        def mutate(record, i):
            if i == 0:
                return b""  # Missing quarter at 08:00.
            if i == 4:
                # Same start, duration, identity and LAC but contradictory dispatch.
                logical, width = struct.unpack_from(">IH", record, 68)
                cpu = struct.unpack_from(">I", record, 36)[0]
                duplicate = edited(record, logical + 2*width + 16, 8, 62_500_000)
                # Double the service rate so that the conflicting dispatch
                # counter would otherwise produce the exact same MSU estimate.
                return record + edited(duplicate, cpu + 224, 4, 80)
            if i == 8:
                # Move only the first quarter of 10:00 to offset +01:59.
                product = struct.unpack_from(">I", record, 28)[0]
                return edited(record, product + 60, 8, (3600 + 59 * 60) * 1_000_000 * 4096)
            if i == 12:
                cpu = struct.unpack_from(">I", record, 36)[0]
                return edited(record, cpu + 224, 4, 0)
            if i == 16:
                return record + record  # An identical repeat carries no new evidence.
            return record

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with archive(root, cpu_fixture(root, mutate)) as report:
                hours = data(report)["series"][0]["hours"]
        self.assertEqual([(r[GP_KEY], r[LAC_KEY], r["issues"]) for r in hours[:5]], [
            (None, None, ["Missing scheduled RMF 70-1 samples"]),
            (None, None, ["Conflicting writer interval observations"]),
            (None, None, ["Writer UTC offset changed within the hour"]),
            (None, "68.75", ["Stable physical CPU adjustment factor unavailable"]),
            ("10", "75", []),
        ])
        self.assertTrue(all(row["hour_utc"] is None for row in hours[:3]))

    def test_overlapping_utc_hours_are_withheld_without_requiring_whole_utc_hours(self):
        def utc_offset(record, seconds):
            product = struct.unpack_from(">I", record, 28)[0]
            return edited(record, product + 60, 8, seconds * 1_000_000 * 4096)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fixture = cpu_fixture(root, lambda record, i: utc_offset(record, 10800) if 4 <= i < 8 else record)
            with archive(root, fixture) as report:
                first, second, third = data(report)["series"][0]["hours"][:3]
            half_hour = cpu_fixture(root, lambda record, _: utc_offset(record, 9000))
            with archive(root, half_hour) as report:
                shifted = data(report)["series"][0]["hours"][0]
        for row in (first, second):
            self.assertEqual((row["hour_utc"], row[GP_KEY], row[LAC_KEY]), (None, None, None))
            self.assertEqual(row["issues"], ["Overlapping UTC windows across site-local hours"])
        self.assertEqual((third["hour_utc"], third[GP_KEY]), ("2025-01-10T08:00:00+00:00", "100"))
        self.assertEqual((shifted["hour_utc"], shifted[GP_KEY]), ("2025-01-10T05:30:00+00:00", "50"))

    def test_partial_or_mixed_offset_hour_can_invalidate_a_complete_hour(self):
        def mutate(record, i, partial):
            if i == 4:
                product = struct.unpack_from(">I", record, 28)[0]
                return edited(record, product + 60, 8, 10800 * 1_000_000 * 4096)
            return b"" if partial and 5 <= i < 8 else record

        for partial in (True, False):
            with self.subTest(partial=partial), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                fixture = cpu_fixture(root, lambda r, i: mutate(r, i, partial))
                with archive(root, fixture) as report:
                    conflict, conflicting_evidence, next_hour = data(report)["series"][0]["hours"][:3]
                for row in (conflict, conflicting_evidence):
                    self.assertEqual((row["hour_utc"], row[GP_KEY], row[LAC_KEY]), (None, None, None))
                    self.assertIn("Overlapping UTC windows across site-local hours", row["issues"])
                gap_issue = "Missing scheduled RMF 70-1 samples" if partial else "Writer UTC offset changed within the hour"
                self.assertIn(gap_issue, conflicting_evidence["issues"])
                self.assertEqual((next_hour["hour_utc"], next_hour[GP_KEY]), ("2025-01-10T08:00:00+00:00", "100"))

    def test_conversion_uses_each_interval_rate_not_the_first_rate(self):
        def mutate(record, i):
            if i != 1:
                return record
            cpu = struct.unpack_from(">I", record, 36)[0]
            return edited(record, cpu + 224, 4, 320)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with archive(root, cpu_fixture(root, mutate)) as report:
                first = data(report)["series"][0]["hours"][0]
        # Three quarters at 16/160 plus one at 16/320, all 125 effective CP s.
        self.assertEqual((first[GP_KEY], first[LAC_KEY]), ("43.75", "6.25"))

    def test_subsecond_grid_durations_and_skipped_measurements(self):
        def mutate(record, i):
            product = struct.unpack_from(">I", record, 28)[0]
            if i == 0:
                # 14 minutes, 59.500 seconds. Within the existing nominal-grid tolerance.
                return edited(record, product + 18, 4, int("1459500f", 16))
            if i == 4:
                return edited(record, product + 30, 1, record[product + 30] | 0x40)
            return record

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with archive(root, cpu_fixture(root, mutate)) as report:
                first, second = data(report)["series"][0]["hours"][:2]
        normalized = (Decimal(50) * 3600 / Decimal("3599.5")).quantize(Decimal(".000000001"))
        self.assertEqual((Decimal(first[GP_KEY]), first[LAC_KEY]), (normalized, "6.25"))
        self.assertEqual((second[GP_KEY], second[LAC_KEY]), (None, None))
        self.assertIn("Skipped samples or writer clock/identity unavailable", second["issues"])

    def test_browser_from_capacity_report_with_product_and_lpar_filters(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = json.loads(CONFIG.read_text())
            model["cpcs"][CPC].append("UNOBSERVED")
            model["cpcs"]["EMPTY-CPC"] = ["NO-SAMPLES"]
            model["registration_extract_complete"] = False
            config = root / "model.json"
            config.write_text(json.dumps(model))
            with archive(root, model=config) as report:
                pages = {name: report.read(name).decode() for name in ("summary.html", "hourly-msu.html")}
        entry = """<script>document.querySelector('a[href="hourly-msu.html"]').click()</script>"""
        probe = """<script>
        const select = (id, value) => {
          const element = document.getElementById('comparison-' + id);
          element.value = value;
          element.dispatchEvent(new Event('change'));
        };
        const matrix = () => Array.from(document.querySelectorAll('#comparison-rows tr'),
          row => Array.from(row.cells, cell => cell.textContent));
        const first = matrix(), points = document.querySelectorAll('#chart circle').length;
        select('product', '0');
        const filtered = matrix();
        select('product', '');
        select('lpar', 'UNOBSERVED');
        const unsupported = matrix();
        select('cpc', 'EMPTY-CPC');
        const cpc = document.getElementById('comparison-lpar').value;
        fetch('/result', {method:'POST',body:JSON.stringify({first,points,filtered,unsupported,cpc})});
        </script>"""
        result = run_browser_page(pages["summary.html"] + entry, os.environ["COST_ANALYZER_TEST_BROWSER"],
                                  {"/hourly-msu.html": pages["hourly-msu.html"] + probe})
        self.assertIn("first", result, result)
        self.assertEqual(result["points"], 7)
        self.assertEqual(result["first"][3:5], [
            ["2025-01-10 11:00:00", "2025-01-10 09:00:00", "120", "68.75", "Compared"],
            ["2025-01-10 12:00:00", "2025-01-10 10:00:00", "10", "75", "Compared"],
        ])
        self.assertEqual(result["first"][7][2:], ["—","20.5","Nonshared or unknown cp weight"])
        self.assertEqual(result["filtered"][0][2:], ["—","—","Product activity unknown"])
        # Missing evidence on the other LPAR cannot hide a known active partition.
        self.assertEqual(result["filtered"][2][2:], ["100","38.75","Compared"])
        self.assertEqual(result["unsupported"][0][1:], ["—","—","—","Missing scheduled RMF 70-1 samples"])
        self.assertEqual(result["cpc"], "NO-SAMPLES")
