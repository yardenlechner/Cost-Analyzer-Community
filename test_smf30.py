import struct
import unittest
from smf30 import parse_record


def fixture(subtype=2):
    data = bytearray(464)
    struct.pack_into(">H", data, 0, len(data))
    data[5] = 30
    data[14:18] = "TST1".encode("cp037")
    struct.pack_into(">H", data, 22, subtype)
    struct.pack_into(">IHH", data, 32, 240, 164, 1)
    struct.pack_into(">IHH", data, 56, 420, 44, 1)
    data[240:248] = "DEMOJOB ".encode("cp037")
    struct.pack_into(">QQ", data, 388, 0xdc00000000000000, 0xdc00000000000000 + (900000000 << 12))
    struct.pack_into(">II", data, 424, 127, 50)
    struct.pack_into(">I", data, 456, 6120000)
    data[460:464] = bytes.fromhex("0126200f")
    return data


class IntervalTests(unittest.TestCase):
    def test_formats_and_subtypes(self):
        for sub in (2, 3):
            row = parse_record(fixture(sub))
            self.assertEqual((row["sid"], row["job"], row["subtype"]), ("TST1", "DEMOJOB", sub))
            self.assertEqual(row["interval_start_local"], "2026-07-19T17:00:00")
            self.assertEqual((row["step_cpu_seconds"], row["step_srb_seconds"]), ("1.27", "0.50"))
        self.assertIsNone(parse_record(fixture(4)))

    def test_invalid_timer_and_section(self):
        record = fixture()
        record[422] = 0xc0
        self.assertIsNone(parse_record(record)["step_cpu_seconds"])
        self.assertEqual(parse_record(record)["step_srb_seconds"], "0.50")
        record[60:62] = bytes(2)
        with self.assertRaises(ValueError):
            parse_record(record)

    def test_cpu_section_absent(self):
        record = fixture()
        record[62:64] = bytes(2)
        self.assertIsNone(parse_record(record))

    def test_bad_tod(self):
        record = fixture()
        record[396:404] = bytes(8)
        with self.assertRaises(ValueError):
            parse_record(record)

    def test_binary_to_csv_and_failed_rename_protection(self):
        import csv
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from smf30 import convert

        with TemporaryDirectory() as directory:
            source = Path(directory) / "input.rdw"
            output = Path(directory) / "decoded.csv"
            source.write_bytes(fixture(4) + fixture(2) + fixture(3))
            self.assertEqual(convert([source], output), 2)
            with output.open(newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual([row["subtype"] for row in rows], ["2", "3"])
            expected = output.read_bytes()
            source.write_bytes(fixture(2) + fixture(3)[:-1])
            with self.assertRaises(ValueError):
                convert([source], output)
            self.assertEqual(output.read_bytes(), expected)
