"""Synthetic layout fixtures with independently specified expected IBM HFP values."""
import csv
import struct
import tempfile
import unittest
from pathlib import Path

import smf89


def fixture(count=2):
    def eb(value, size):
        return value.ljust(size).encode("cp037")

    record = bytearray(184 + count * 80)
    struct.pack_into(">H", record, 0, len(record))
    record[4:6] = bytes([0x5E, 89])
    record[14:18], record[18:22] = eb("TST", 4), eb("STC", 4)
    struct.pack_into(">HI", record, 22, 1, 52)
    for pos, ptr, size, n in [(28, 80, 48, 1), (36, 128, 56, 1), (44, 184, 80, count)]:
        struct.pack_into(">IHH", record, pos, ptr, size, n)
    record[80:88], record[128:136] = eb("SMF", 8), eb("TESTSYS", 8)
    for p, minutes in ((100, 15), (108, 30), (136, 0), (144, 60)):
        struct.pack_into(">I", record, p, minutes * 6000)
        record[p + 4:p + 8] = bytes.fromhex("0126030f")
    for i in range(count):
        p = 184 + 80 * i
        record[p:p + 56] = eb("DEMO", 16) + eb(f"PRODUCT{i}", 16) + eb("1", 8) + eb("", 8) + eb(f"DMO0000{i}", 8)
        if i == 0:
            record[p + 56:p + 64] = bytes.fromhex("4264000000000000")  # 100 hundredths
            record[p + 64:p + 72] = bytes.fromhex("4232000000000000")  # 50 hundredths
            record[p + 72] = 0x40
    return bytes(record)


class TestSMF89(unittest.TestCase):
    def test_registration_bucket_and_evidence(self):
        first, other = [dict(zip(smf89.COLUMNS, r)) for r in smf89.rows(fixture())]
        self.assertEqual(first["usage_end_local"], "2026-01-30T01:00:00")
        self.assertEqual(first["recording_end_local"], "2026-01-30T00:30:00")
        self.assertEqual((first["tcb_seconds"], first["srb_seconds"], first["usage_flags_hex"]), (1, .5, "40"))
        self.assertEqual((other["name"], other["tcb_seconds"], other["evidence"]), ("PRODUCT1", 0, "registered"))
        self.assertEqual(len(other), len(smf89.COLUMNS))

    def test_missing_registrations_and_other_subtype(self):
        record, = smf89.rows(fixture(0))
        self.assertEqual((len(record), record[6]), (len(smf89.COLUMNS), "no_registration"))
        buf = bytearray(fixture())
        buf[23] = 2
        self.assertEqual(list(smf89.rows(buf)), [])

    def test_invalid_dates_and_triplets(self):
        for offset, value in [(140, b"\xff"), (44, b"\xff"), (38, b"\x00\x51")]:
            buf = bytearray(fixture())
            buf[offset:offset + len(value)] = value
            with self.assertRaises(smf89.RecordError):
                list(smf89.rows(buf))

    def test_atomic_and_multi_record(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "records.rdw"
            target = Path(root) / "report.csv"
            source.write_bytes(fixture() + fixture(0))
            self.assertEqual(smf89.extract([source], target), 3)
            original = target.read_bytes()
            with target.open() as stream:
                self.assertEqual(len(list(csv.DictReader(stream))), 3)
            source.write_bytes(fixture() + fixture()[:-10])
            with self.assertRaises(smf89.RecordError):
                smf89.extract([source], target)
            self.assertEqual(original, target.read_bytes())


if __name__ == "__main__":
    unittest.main()
