"""Independent acceptance for the 70-1 writer-group evidence workflow."""
import json
import struct
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from cost_analyzer import build

import historical_caps
import raw_groups
from examples.make_group_observations import capture, make_record

EXAMPLES = Path(__file__).resolve().parent / "examples"


def evaluate(records):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "writer.rdw"
        path.write_bytes(b"".join(records))
        return raw_groups.evaluate(historical_caps.build(path))


class RawGroupAcceptance(unittest.TestCase):
    def test_bundled_example_and_three_hour_oracle(self):
        self.assertEqual((EXAMPLES / "group-observations.rdw").read_bytes(), capture())
        result = raw_groups.evaluate(historical_caps.build(EXAMPLES / "group-observations.rdw"))
        rows = sorted(result["rows"], key=lambda row: (row["hour_utc"], row["lpar"]))
        self.assertEqual(len(rows), 6)
        self.assertEqual([row["status"] for row in rows],
                         ["member", "member", "member", "member", "member", "unresolved"])
        pools = sorted(result["groups"], key=lambda row: row["hour_utc"])
        self.assertEqual(len(pools), 3)
        self.assertEqual(pools[0]["group"], "POOL")
        self.assertEqual(sorted(pools[0]["members"]), ["DEMOA1", "DEMOA2"])
        self.assertEqual(pools[0]["status"], "consistent_observations")
        self.assertEqual(int(pools[0]["limit_msu"]), 70)
        for pool in pools[1:]:
            self.assertEqual(pool["status"], "unresolved")
            self.assertIsNone(pool["limit_msu"])

    def test_clear_validity_flag_ignores_stale_and_hardware_names(self):
        records = []
        for slot in range(4):
            rec = bytearray(make_record(slot, 1))
            pos, width, _ = struct.unpack_from(">IHH", rec, 60)
            # Writer B is the second partition. First still belongs to POOL.
            rec[pos + width + 56] = 0x80
            records.append(rec)
        result = evaluate(records)
        self.assertEqual(result["rows"][0]["status"], "ungrouped")
        self.assertIsNone(result["rows"][0]["group"])
        self.assertFalse(result["groups"])

    def test_incomplete_or_skipped_hour(self):
        records = [make_record(i, 0) for i in range(4)]
        for subset in (records[:1] + records[2:], records + [records[0]]):
            row = evaluate(subset)["rows"][0]
            self.assertEqual(row["status"], "unresolved" if len(subset) == 3 else "member")
        mixed = bytearray(records[0])
        product = struct.unpack_from(">I", mixed, 28)[0]
        mixed[product + 30] |= 0x40
        self.assertEqual(evaluate([mixed] + records[1:])["rows"][0]["status"], "unresolved")

    def test_blank_name_and_zero_capacity(self):
        originals = [make_record(i, 0) for i in range(4)]
        for offset, value in [(60, bytes.fromhex("40") * 8), (68, bytes(4))]:
            records = []
            for item in originals:
                rec = bytearray(item)
                start = struct.unpack_from(">I", rec, 60)[0] + offset
                rec[start:start+len(value)] = value
                records.append(rec)
            with self.subTest(field=offset):
                self.assertEqual(evaluate(records)["rows"][0]["status"], "unresolved")

    def test_normal_report_contains_hourly_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cost.zip"
            counts = build([EXAMPLES / "group-observations.rdw"], output,
                           EXAMPLES / "group-observations-model.json", historical=True)
            self.assertEqual(counts["intervals"], 24)
            with ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                audit = json.loads(archive.read("capacity-groups.json"))
                self.assertEqual([r["observed_limits"] for r in audit["groups"]],
                                 [[70], [68, 70], [70]])
                html = archive.read("capacity-groups.html").decode()
                self.assertIn("DEMOA1", html)
                self.assertIn("DEMOA2", html)
                self.assertIn("POOL", html)
                self.assertIn("inconsistent_group_limits", html)
                self.assertEqual(html.count("<details>"), 3)

    def test_changed_join_stamp_with_unchanged_member_name(self):
        rows = []
        for i in range(4):
            rec = bytearray(make_record(i, 0))
            cpu = struct.unpack_from(">I", rec, 36)[0]
            # Two distinct nonzero STCK observations under the same group name.
            struct.pack_into(">Q", rec, cpu + 66, 0xDE00000000000000 + (i >= 2) * 4096)
            rows.append(rec)
        result = evaluate(rows)
        self.assertIn("group_join_leave_stamp_changed", result["rows"][0]["issues"])
        self.assertEqual(result["groups"][0]["status"], "unresolved")
