"""Preserve distinct RMF evidence and check the small mixed-input benchmark."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import cost_analyzer
from make_demo import SYSTEMS, ebcdic, rdw_record

ROOT = Path(__file__).resolve().parent


class CaptureStorage(unittest.TestCase):
    def test_equal_measurement_retains_distinct_native_identity_evidence(self):
        start = datetime(2025, 1, 31, 23)
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "mixed.rdw"
            with source.open("wb") as capture:
                for i in range(8):
                    instant = start + timedelta(minutes=15*i)
                    record = bytearray(rdw_record(SYSTEMS[0], instant, 5))
                    product = struct.unpack_from(">I", record, 28)[0]
                    cpu = struct.unpack_from(">I", record, 36)[0]
                    struct.pack_into(">q", record, product+60, 2*3600*1_000_000*4096)
                    record[product+88:product+96] = ebcdic("PLEX", 8)
                    record[product+96:product+104] = ebcdic("DM01SYS", 8)
                    if i == 0:
                        record[product+30] |= 0x40  # No writer clock or writer identity in hourly comparison.
                        alternate = bytearray(record)
                        alternate[cpu+78:cpu+94] = ebcdic("0000000000000009", 16)
                        capture.write(alternate)
                        capture.write(alternate)
                    capture.write(record)
            config, mapping, activity = (directory / label for label in ("model.json", "aliases.csv", "activity.csv"))
            config.write_text(json.dumps(dict(start=start.isoformat(), end=(start+timedelta(hours=2)).isoformat(),
                                              interval_minutes=15, cpcs={"CPC-A":["DEMOA1"]}, products={"P": {}})))
            mapping.write_text("sid,cpc,lpar\nDM01,CPC-A,DEMOA1\n")
            activity.write_text("cpc,lpar,hour,product,active\n"
                                "CPC-A,DEMOA1,2025-01-31T23:00:00,P,1\n"
                                "CPC-A,DEMOA1,2025-02-01T00:00:00,P,1\n")
            output = directory / "report.zip"
            cost_analyzer.build([source], output, config, mapping, activity)
            with ZipFile(output) as archive:
                capacity = json.loads(archive.read("capacity.json"))
                hourly = json.loads(archive.read("hourly-msu.json"))["series"][0]["hours"]
                body = archive.read("summary.html").decode()
                payload = json.loads(re.search(r'<script id="report" type="application/json">(.*?)</script>', body, re.S).group(1))
        self.assertEqual(capacity["duplicates"], 2)
        self.assertEqual([r["lpar_means"]["DEMOA1"] for r in capacity["hours"]], ["5", "5"])
        self.assertIn("Incomplete writer clock evidence", hourly[0]["issues"])
        self.assertNotIn("Conflicting writer interval observations", hourly[0]["issues"])
        self.assertEqual(hourly[1]["hour_utc"], "2025-01-31T22:00:00+00:00")
        machines = ["3931-02-0000000000000001", "3931-02-0000000000000009"]
        self.assertEqual(payload["contributor_evidence"]["identities"], [
            ["2025-01", "CPC-A", "DEMOA1", machines, [[machine, 1, "DEMOA1"] for machine in machines], 0],
            ["2025-02", "CPC-A", "DEMOA1", machines[:1], [[machines[0], 1, "DEMOA1"]], 0],
        ])

    @unittest.skipUnless(hasattr(os, "wait4"), "the opt-in benchmark measures Unix child process resources")
    def test_small_benchmark_uses_mixed_cli_and_hand_checked_ties(self):
        with TemporaryDirectory() as tmp:
            output = subprocess.check_output([sys.executable, "-B", "examples/benchmark_month_capture.py", "--hours", "4",
                                              "--writers", "4", "--scratch", tmp], cwd=ROOT, text=True)
        metrics, result = map(json.loads, output.splitlines())
        self.assertEqual((metrics["type_70_records"], metrics["type_89_records"]), (192,16))
        self.assertEqual(result["peaks"]["BENCH"]["msu"], "22")
        self.assertEqual(result["peaks"]["BENCH REGISTERED"], dict(msu="10", hours=["2025-01-01T02:00:00", "2025-01-01T03:00:00"]))
        self.assertGreater(result["peak_rss_bytes"], 0)
