"""Parser and atomic failure checks against the independently generated binary demo."""
import csv
import io
import struct
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from smf70 import RecordError, convert, iter_records, iter_samples, parse_record

DEMO = Path(__file__).parent / 'examples' / 'synthetic70.rdw'


class SMF70Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with DEMO.open('rb') as stream:
            cls.first = next(iter_records(stream))

    def test_binary(self):
        sample = parse_record(self.first)
        self.assertEqual((sample.cpc, sample.lpar, sample.r4ha), ('3931-02-0000000000000001', 'DEMOA1', 67))
        self.assertEqual(sample.start, datetime(2025, 1, 10, 8))
        self.assertEqual(sample.duration, timedelta(minutes=15))
        self.assertEqual(len(list(iter_samples(io.BytesIO(DEMO.read_bytes())))), 48)

    def test_mapping(self):
        sample = parse_record(self.first)
        mapped = parse_record(self.first, {sample.sid: ('A', 'WRITER')})
        self.assertEqual((mapped.cpc, mapped.lpar), ('A', 'WRITER'))
        with self.assertRaises(RecordError):
            parse_record(self.first, {})

    def test_skips_other_types(self):
        other = bytearray(self.first)
        other[5] = 72
        self.assertEqual(list(iter_samples(io.BytesIO(other + self.first))), [parse_record(self.first)])

    def test_invalid_record(self):
        offset = struct.unpack_from('>I', self.first, 28)[0]
        cpu = struct.unpack_from('>I', self.first, 36)[0]
        for loc, replacement in [
                (28, bytes.fromhex('00000002')), (42, bytes.fromhex('0002')),
                (2, bytes.fromhex('0100')), (offset+74, bytes.fromhex('0001')),
                (offset+14, bytes.fromhex('0125366f')), (offset+10, bytes.fromhex('0240000f')),
                (offset+18, bytes.fromhex('00af000f')), (cpu+5, bytes(1))]:
            with self.subTest(loc=loc):
                broken = bytearray(self.first)
                broken[loc:loc+len(replacement)] = replacement
                with self.assertRaises(RecordError):
                    list(iter_samples(io.BytesIO(broken)))

    def test_reject_truncated_without_overwriting_previous_output(self):
        with tempfile.TemporaryDirectory() as folder:
            input_path = Path(folder) / 'bad'
            output_path = Path(folder) / 'out.csv'
            input_path.write_bytes(self.first + self.first[:-1])
            output_path.write_text('prior output')
            with self.assertRaisesRegex(RecordError, 'truncated'):
                convert([input_path], output_path)
            self.assertEqual(output_path.read_text(), 'prior output')
            input_path.write_bytes(self.first)
            self.assertEqual(convert([input_path], output_path), 1)
            with output_path.open() as stream:
                row = next(csv.DictReader(stream))
                self.assertEqual(row['r4ha'], '67')
                self.assertEqual(float(row['duration_seconds']), 900.0)


if __name__ == '__main__':
    unittest.main()
