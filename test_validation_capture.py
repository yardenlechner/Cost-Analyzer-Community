"""Local capture preflight, including corrupt and repeated evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import smf70
from validation_capture import scan

EXAMPLES = Path(__file__).parent / "examples"
CPU = EXAMPLES / "synthetic70.rdw"
REG = EXAMPLES / "evidence89.rdw"
MAP = EXAMPLES / "synthetic70-map.csv"


def checks(result):
    return {item["code"]: item for item in result["checks"]}


class CaptureTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "private.rdw"
        with CPU.open("rb") as stream:
            self.records = list(smf70.iter_records(stream))

    def test_clean(self):
        result = scan([str(CPU), REG], MAP)
        json.dumps(result, allow_nan=False)
        self.assertEqual(len(checks(result)), 7)
        self.assertEqual({c["status"] for c in result["checks"]}, {"PASS"})
        metrics = result["metrics"]
        self.assertEqual(metrics["counts"], {"70-1": 48, "89-1": 12})
        self.assertEqual(metrics["decoded"], metrics["counts"])
        self.assertEqual(metrics["input_bytes"], 30304)
        self.assertEqual(metrics["records_read"], 60)
        self.assertGreaterEqual(metrics["elapsed_seconds"], 0)

    def test_all_layouts(self):
        with (EXAMPLES / "job-group-capture.rdw").open("rb") as stream:
            job = next(r for r in smf70.iter_records(stream) if r[5] == 30)
        self.path.write_bytes(job[:23] + b"\x03" + job[24:])
        result = scan([EXAMPLES / "job-group-capture.rdw", self.path])
        self.assertEqual(result["metrics"]["decoded"],
                         {"70-1": 64, "72-3": 192, "89-1": 16, "30-2": 6, "30-3": 1})

    def test_truncated(self):
        self.path.write_bytes(REG.read_bytes()[:-1])
        result = scan([CPU, self.path])
        error = checks(result)["RDW_BOUNDARIES"]
        self.assertEqual(error["status"], "FAIL")
        self.assertIn("file 2 offset 2664", error["detail"])
        self.assertEqual(result["metrics"]["records_read"], 59)
        self.assertEqual(result["metrics"]["input_bytes"], 30303)
        self.assertNotIn(self.path.name, json.dumps(result))

    def test_empty_segmented_and_missing(self):
        for data in (None, b"", b"\x00", b"\x00\x06\x01\x00\x00\x00"):
            if data is not None:
                self.path.write_bytes(data)
            report = checks(scan(self.path))
            self.assertEqual(report["RDW_BOUNDARIES"]["status"], "FAIL")
            self.assertEqual(report["MEASUREMENT_START"]["status"], "NOT_TESTED")

    def test_unsupported_and_malformed(self):
        record = self.records[0]
        opaque = record[:23] + b"\x02" + record[24:]
        self.path.write_bytes(opaque)
        report = checks(scan(self.path))
        self.assertEqual(report["RECORD_INVENTORY"]["status"], "WARNING")
        self.assertEqual(report["SUPPORTED_DECODE"]["status"], "FAIL")
        self.assertIn("Parser errors 0", report["SUPPORTED_DECODE"]["detail"])
        self.path.write_bytes(opaque + record)
        self.assertEqual(checks(scan(self.path))["SUPPORTED_DECODE"]["status"], "PASS")
        self.path.write_bytes(record + record[:24] + bytes(len(record)-24))
        report = checks(scan(self.path))
        self.assertEqual(report["RDW_BOUNDARIES"]["status"], "PASS")
        self.assertEqual(report["SUPPORTED_DECODE"]["status"], "FAIL")
        self.assertIn("file 1 offset 604", report["SUPPORTED_DECODE"]["detail"])

    def test_gap_repeats_and_conflicts(self):
        record = self.records.pop(24)
        self.path.write_bytes(b"".join(reversed(self.records)) + self.records[0] * 52)
        report = checks(scan(self.path))
        self.assertIn("2025-01-10T10:00:00", report["MEASUREMENT_START"]["detail"])
        self.assertEqual(report["DUPLICATE_INTERVALS"]["status"], "WARNING")
        self.assertLess(len(report["DUPLICATE_INTERVALS"]["detail"]), 350)
        self.assertEqual(report["CONFLICTING_INTERVALS"]["status"], "PASS")
        lac = int.from_bytes(record[36:40], "big") + 36
        self.assertEqual(int.from_bytes(record[lac:lac+4], "big"), 97)
        self.path.write_bytes(record[:lac] + (98).to_bytes(4, "big") + record[lac+4:])
        report = checks(scan([CPU, self.path]))
        self.assertEqual(report["DUPLICATE_INTERVALS"]["status"], "PASS")
        self.assertEqual(report["CONFLICTING_INTERVALS"]["status"], "FAIL")
        self.assertIn("file 1 offset 13728 and file 2 offset 0", report["CONFLICTING_INTERVALS"]["detail"])

    def test_map_and_limit(self):
        self.path.write_bytes(b"sid,cpc,lpar\nDM01,C,L\n")
        self.assertEqual(checks(scan(CPU, self.path))["SID_MAPPING"]["status"], "FAIL")
        self.path.write_bytes(b"invalid")
        self.assertEqual(checks(scan(CPU, self.path))["SID_MAPPING"]["status"], "FAIL")
        with patch("validation_capture.MAX_STARTS", 1):
            result = scan(CPU)
            self.assertEqual(result["metrics"]["records_read"], 48)
            self.assertEqual(checks(result)["CONFLICTING_INTERVALS"]["status"], "WARNING")

    def test_native_sid_conflict_after_start_limit(self):
        first, second = self.records[:2]
        self.path.write_bytes(first + second[:14] + first[14:18] + second[18:])
        with patch("validation_capture.MAX_STARTS", 1):
            identity = checks(scan(self.path))["SID_MAPPING"]
        self.assertEqual(identity["status"], "FAIL")
        self.assertIn("file 1 offset 604", identity["detail"])

    def test_writer_limit_fails_closed(self):
        with patch("validation_capture.MAX_WRITERS", 1):
            identity = checks(scan(CPU))["SID_MAPPING"]
        self.assertEqual(identity["status"], "FAIL")
        self.assertIn("SID index limit", identity["detail"])
