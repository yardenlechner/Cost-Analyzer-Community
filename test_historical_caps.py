import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
import struct

from historical_caps import build
from make_demo import SYSTEMS, START, QUARTER_HOUR, rdw_record, ebcdic


def record(i, lac=80, dc=60, wla=120, group=False, offset_hours=0, cpu_flags=None):
    rec = bytearray(rdw_record(SYSTEMS[0], START + i * QUARTER_HOUR, lac))
    product, cpu, part = (struct.unpack_from(">I", rec, p)[0] for p in (28, 36, 60))
    struct.pack_into(">q", rec, product + 60, offset_hours * 3600 * 4096000000)
    struct.pack_into(">I", rec, cpu + 32, wla)
    struct.pack_into(">I", rec, part + 52, dc)
    struct.pack_into(">I", rec, part + 96 + 52, 999)  # another partition
    if group:
        rec[part + 56] |= 0x40
        rec[part + 60:part + 68] = ebcdic("POOL", 8)
        struct.pack_into(">I", rec, part + 68, 250)
    if cpu_flags is not None:
        cpu_data = len(rec)
        rec.extend(bytes(80))
        struct.pack_into(">H", rec, 0, len(rec))
        struct.pack_into(">IHH", rec, 68, cpu_data, 80, 1)
        struct.pack_into(">H", rec, part + 10, 1)
        rec[cpu_data + 12] = cpu_flags
    return bytes(rec)


class HistoricalCapacityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "capture.rdw"

    def report(self, records, **kwargs):
        self.path.write_bytes(b"".join(records))
        return build([self.path], **kwargs)

    def test_dc_and_wla_fallback_and_group(self):
        records = [record(i, 80 + i, 60, group=True, offset_hours=2) for i in range(4)]
        records += [record(4 + i, 133, 0, 100 + 10 * i, offset_hours=2) for i in range(4)]
        result = self.report(reversed(records))
        first, second = result["rows"]
        self.assertEqual(first["hour_utc"], "2025-01-10T06:00:00+00:00")
        self.assertEqual(first["raw_lac_mean_msu"], "81.5")
        self.assertEqual(first["individual_candidate_msu"], "60")
        self.assertEqual(first["intervals"][0]["capacity_group_name"], "POOL")
        self.assertFalse(first["group_rule_applied"])
        self.assertEqual(second["individual_candidate_msu"], "115")

    def test_changed_cap_missing_interval_and_skipped_samples(self):
        rows = [record(i, dc=100 if i == 0 else 60) for i in range(4)]
        row = self.report(rows)["rows"][0]
        self.assertEqual(row["defined_capacity_values"], [60, 100])
        self.assertIsNone(row["individual_candidate_msu"])
        row = self.report(rows[1:])["rows"][0]
        self.assertIn("incomplete_hour", row["issues"])
        bad = bytearray(rows[0])
        p = struct.unpack_from(">I", bad, 28)[0]
        bad[p + 30] |= 0x40
        self.assertIn("rmf_skipped_samples", self.report([bad] + rows[1:])["rows"][0]["issues"])

    def test_absent_roster_hour_deduplication_and_hard_cap(self):
        rows = [record(i) for i in range(4)]
        report = self.report(rows + rows)
        self.assertEqual(report["duplicate_intervals_ignored"], 4)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.report(rows + [record(0, lac=90)])
        report = self.report([], start=START.replace(tzinfo=timezone.utc),
            end=(START + 4 * QUARTER_HOUR).replace(tzinfo=timezone.utc), roster={("C", "EMPTY")})
        self.assertEqual(report["rows"][0]["issues"], ["no_writer_samples"])
        row = self.report([record(i, cpu_flags=0x10) for i in range(4)])["rows"][0]
        self.assertIn("hard_cap_or_cap_change_seen", row["issues"])
        self.assertIsNone(row["individual_candidate_msu"])

    def test_crossing_boundary_is_never_used_as_a_whole_hour(self):
        first = bytearray(record(3))
        p = struct.unpack_from(">I", first, 28)[0]
        first[p + 18:p + 22] = bytes.fromhex("3000000f")
        r = self.report([record(0), record(1), record(2), first])
        self.assertEqual(r["unresolved_hours"], 2)
        self.assertTrue(all("crossing_hour" in h["issues"] for h in r["rows"]))


if __name__ == "__main__":
    unittest.main()
