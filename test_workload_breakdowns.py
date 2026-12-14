"""W01 acceptance from bytes through the modeled GP capture report."""
import csv
import io
import json
from decimal import Decimal
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from cost_analyzer import build
from smf70 import iter_records
from test_attribution import encoded_integer, write_name

EX = Path(__file__).resolve().parent / "examples"
GP = EX / "gp-control.rdw"
MODEL = EX / "committee-model.json"
IDENTITY = EX / "committee-job-map.csv"


def class_record(cpu_record, name, workload, gp, *, flags=0, tenant=False, policy="CLASSIFY", measured=True):
    """Independently populate the WLM control/period sections for one 70-1 interval."""
    product = struct.unpack_from(">I", cpu_record, 28)[0]
    start, control, periods, width = 92, 196, 444, 568
    buf = bytearray(periods + width * len(gp))
    struct.pack_into(">H", buf, 0, len(buf))
    buf[4:6] = bytes((0xc0, 72))
    buf[14:22] = cpu_record[14:22]
    struct.pack_into(">HH", buf, 22, 3, 8)
    for i, section in enumerate(((start, 104, 1), (control, 248, 1), (0, 0, 0), (0, 0, 0),
                                 (periods, width, len(gp)))):
        struct.pack_into(">IHH", buf, 28 + 8*i, *section)
    buf[start:control] = cpu_record[product:product+104]
    buf[control:control+2] = bytes((flags, 4 if tenant else 0))
    for offset, text in ((4, policy), (80, workload), (120, name)):
        write_name(buf, control + offset, text)
    for offset, value in ((52, 10000), (64, 20000), (172, 1600), (240, 384), (244, 512)):
        struct.pack_into(">I", buf, control + offset, value)
    struct.pack_into(">H", buf, control + 160, len(gp))
    for number, (tcb, srb, misc_us) in enumerate(gp, 1):
        at = periods + width*(number-1)
        if flags & 0x80 and name == "AUX":
            buf[at+6] = 0x80  # Heterogeneous report period spans two service classes.
        buf[at+7] = 0x80 if measured else 0
        buf[at+8] = number
        # Distinct normalization factors for 1000 zIIP and 200 zAAP units.
        # The 2300 normalized units are already present in the raw TCB.
        for offset, value in ((32, 10000*tcb+2300), (56, 20000*srb), (152, misc_us), (544, 1000), (560, 200)):
            buf[at+offset:at+offset+8] = encoded_integer(value)
    return bytes(buf)


def discriminator(path, condition="ordinary"):
    i = 0
    with GP.open("rb") as source, path.open("wb") as target:
        for record in iter_records(source):
            if record[5] == 72:
                continue
            if record[5] != 70:
                target.write(record)
                continue
            # Alternate 0.1/0.2 million SU/s. The dispatch timestamps/control
            # stay physically from gp-control.rdw, including the final unsupported hour.
            rec = bytearray(record)
            adjustment = struct.unpack_from(">I", rec, 36)[0]
            struct.pack_into(">I", rec, adjustment + 224, 80 if i % 2 else 160)
            target.write(rec)

            # Each quarter counts 30 seconds. TWOPART = (2 + 1) + (6 + 1).
            # AUX = (14 + 0 + 1) and OTHER = 5.
            target.write(class_record(rec, "TWOPART", "SHARED", [(2, 1, 0), (6, 1, 0)]))
            target.write(class_record(rec, "AUX", "SHARED", [(14, 0, 1000000)]))
            target.write(class_record(rec, "OTHER", "SEPARATE", [(5, 0, 0)]))
            if condition == "none":
                i += 1
                continue
            # One ordinary report class spanning both SHARED classes. Its own
            # label deliberately matches AUX, and no report workload is supplied.
            overlap = class_record(rec, "AUX", "", [(24, 0, 1000000)], flags=0x80)
            target.write(class_record(rec, "ZERORPT", "", [(0, 0, 0)], flags=0x80))
            if condition == "partial" and i == 0:
                target.write(class_record(rec, "UNKNOWN", "", [(0, 0, 0)], flags=0x80, measured=False))
            target.write(class_record(rec, "TENANT", "", [(25, 0, 0)], flags=0x80, tenant=True))
            if condition == "partial" and i < 4:
                if i == 0:
                    target.write(overlap)
                if i == 1:
                    target.write(overlap + overlap)
                if i == 2:
                    target.write(class_record(rec, "AUX", "", [(25, 0, 0)], flags=0xc0))
                if i == 3:
                    target.write(class_record(rec, "AUX", "", [(25, 0, 0)], flags=0x80, policy="FOREIGN"))
                    # Same UTC interval but not this writer.
                    wrong_writer = bytearray(overlap)
                    wrong_writer[92+50] ^= 0x10
                    target.write(wrong_writer)
            else:
                target.write(overlap)
            i += 1


def archive(root, capture):
    destination = root / "report.zip"
    build([capture], destination, MODEL, mapping=IDENTITY, derive_profiles=True)
    return ZipFile(destination)


def named(rows):
    return {row["name"]: row for row in rows}


class WorkloadBreakdownTests(unittest.TestCase):
    def test_checked_in_gp_and_committee_records(self):
        for binary in (GP, EX / "committee.rdw"):
            with self.subTest(binary=binary.name), TemporaryDirectory() as temp, archive(Path(temp), binary) as z:
                control = json.loads(z.read("gp-control.json"))
                self.assertEqual(control, json.loads(z.read("attribution-quality.json"))["gp_control"])
                hour = control["hours"][2]
                groups = hour["breakdowns"]
                self.assertEqual((hour["hour_utc"], hour["hour_local"], hour["lpar"]),
                                 ("2025-01-10T08:00:00+00:00", "2025-01-10T10:00:00", "DEMOA1"))
                # Four physically present quarters of (BATCH 200, ONLINE 100)
                # at 0.1 million SU/s. OVERLAP separately records 200 per quarter.
                for basis in ("workload_name", "service_class"):
                    self.assertEqual([(r["name"], r["gp_seconds"], r["million_su"]) for r in groups[basis]],
                                     [("BATCH", "800", "80"), ("ONLINE", "400", "40")])
                self.assertEqual(groups["report_class"], [
                    dict(name="OVERLAP", policy="POLICY", gp_seconds="800", million_su="80", observed_intervals=4)])
                if binary == GP:
                    # The only eligible CP records EDT=250 and PDT=252 per quarter.
                    self.assertEqual((hour["dispatch_gp_seconds"], hour["total_dispatch_gp_seconds"],
                                      hour["difference_seconds"], hour["total_difference_seconds"]),
                                     ("1000", "1008", "-200", "-192"))
                    self.assertEqual(hour["status"], "captured_exceeds_dispatch")
                else:
                    self.assertIsNone(hour["dispatch_gp_seconds"])
                    self.assertIsNone(hour["total_dispatch_gp_seconds"])
                    self.assertIsNone(hour["difference_seconds"])
                    self.assertIsNone(groups["workload_name"][0]["total_dispatch_percent"])

    def test_same_hour_double_count_trap_and_interval_software_rate(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root/"double-count.rdw"
            discriminator(path)
            with archive(root, path) as z:
                data = json.loads(z.read("gp-control.json"))
                profiles = list(csv.DictReader(io.StringIO(z.read("hourly-workloads.csv").decode())))
                html = z.read("gp-control.html").decode()
        first, last = data["hours"][0], data["hours"][-1]
        groups = first["breakdowns"]
        self.assertEqual((first["captured_gp_seconds"], first["captured_million_su"]), ("120", "18"))
        self.assertEqual((first["dispatch_gp_seconds"], first["total_dispatch_gp_seconds"],
                          first["difference_seconds"], first["difference_million_su"]), ("500", "508", "380", "57"))
        self.assertEqual([(r["name"], r["gp_seconds"], r["million_su"]) for r in groups["workload_name"]],
                         [("SHARED", "100", "15"), ("SEPARATE", "20", "3")])
        self.assertEqual([(r["name"], r["workloads"], r["gp_seconds"], r["million_su"]) for r in groups["service_class"]],
                         [("AUX", ["SHARED"], "60", "9"), ("TWOPART", ["SHARED"], "40", "6"),
                          ("OTHER", ["SEPARATE"], "20", "3")])
        aux = groups["service_class"][0]
        self.assertEqual(aux["captured_percent"], "50")
        self.assertEqual(Decimal(aux["total_dispatch_percent"]), (Decimal(6000)/508).quantize(Decimal(".000000001")))
        self.assertEqual(groups["report_class"], [
            dict(name="AUX", policy="CLASSIFY", gp_seconds="100", million_su="15", observed_intervals=4),
            dict(name="ZERORPT", policy="CLASSIFY", gp_seconds="0", million_su="0", observed_intervals=4)])
        # Summing the overlap would falsely produce 220 seconds and 33 million SU.
        self.assertEqual(sum(Decimal(item["gp_seconds"]) for item in groups["report_class"]) + Decimal(first["captured_gp_seconds"]), 220)
        self.assertEqual({r["workload"]: r["msu"] for r in profiles if r["hour"] == first["hour_utc"]},
                         {"SEPARATE": "3.000000000", "SHARED": "15.000000000"})
        self.assertIsNone(last["difference_seconds"])
        self.assertIsNone(last["breakdowns"]["service_class"][0]["total_dispatch_percent"])
        self.assertEqual(last["breakdowns"]["service_class"][0]["captured_percent"], "50")
        self.assertIn("Suites, subsystem address spaces and tenant report classes", html)

    def test_missing_duplicate_unavailable_and_unmatched_report_intervals(self):
        for case in ("none", "partial"):
            with self.subTest(case=case), TemporaryDirectory() as temp:
                root = Path(temp)
                path = root/"report-evidence.rdw"
                discriminator(path, case)
                with archive(root, path) as z:
                    first, second, *_ = json.loads(z.read("gp-control.json"))["hours"]
                    html = z.read("gp-control.html").decode()
                self.assertEqual(first["captured_gp_seconds"], "120")
                self.assertEqual(first["difference_seconds"], "380")
                groups = first["breakdowns"]
                if case == "none":
                    self.assertEqual(groups["report_class"], [])
                    self.assertIn("No usable ordinary report-class observations", html)
                else:
                    # Only the first quarter remains. The wrong writer and
                    # mismatched policy never supply the fourth quarter.
                    observed = named(groups["report_class"])
                    self.assertEqual((observed["AUX"]["gp_seconds"], observed["AUX"]["million_su"],
                                      observed["AUX"]["observed_intervals"]), ("25", "2.5", 1))
                    self.assertEqual(observed["ZERORPT"]["observed_intervals"], 4)
                    self.assertEqual((observed["UNKNOWN"]["gp_seconds"], observed["UNKNOWN"]["observed_intervals"]), (None, 0))
                    self.assertEqual(set(observed["AUX"]["issues"]), {
                        "duplicate_report_class_interval", "report_activity_unavailable"})
                    self.assertEqual(observed["UNKNOWN"]["issues"], ["invalid_report_period_or_gp_fields"])
                    self.assertEqual(set(groups["report_class_issues"]), {
                        "report_policy_does_not_match_service_policy"})
                    self.assertEqual(named(second["breakdowns"]["report_class"])["AUX"]["observed_intervals"], 4)
                    self.assertIn("1 of 4", html)
