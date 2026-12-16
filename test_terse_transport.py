"""Synthetic transfer framing around literal TERSE codes."""
import io
from pathlib import Path
import struct
import tempfile
import unittest

import smf_intake
import terse_smf


def packed(version):
    payload = bytes([0, 70]) + bytes(16) + b'\0\1' + bytes(range(256)) * 4
    header = struct.pack('>BBHBBHI', version, 1, 32760, 0x1c, 0, 28000, 0)
    symbols = [byte + 1 for byte in payload] + [257, 0]
    data = header + bytes.fromhex(''.join(f'{code:03x}' for code in symbols))
    data += b'\xaa' * (-len(data) % 1024)
    framed = b''.join(b'\x04\x04\0\0' + data[i:i+1024] for i in range(0, len(data), 1024))
    return struct.pack('>HH', len(payload) + 4, 0) + payload, data, framed


class TransportTest(unittest.TestCase):
    def test_stream(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'capture'
            for version, method in ((2, 'PACK'), (5, 'SPACK')):
                expected, bare, framed = packed(version)
                for body in (bare, framed):
                    path.write_bytes(body)
                    stats = {}
                    self.assertEqual(list(smf_intake.stream(path, stats=stats)), [expected])
                    self.assertEqual(stats['compression'], method)
                    self.assertEqual(stats['input_bytes'], len(body))
                    self.assertEqual(stats['expanded'], len(expected))
                    self.assertTrue(stats['complete'])

    def test_short_reads_and_ownership(self):
        class ShortReader(io.BytesIO):
            def read(self, n=-1):
                return super().read(min(n, 3))

        expected, _, framed = packed(5)
        source = ShortReader(framed)
        with terse_smf.open_terse(source) as reader:
            self.assertEqual(reader.read(), expected)
        self.assertFalse(source.closed)

    def test_invalid_transport(self):
        _, _, framed = packed(5)
        for body in (framed[:-1], framed[:1028], framed + b'\x04', framed + framed[:1028],
                     framed[:1030] + b'\x01' + framed[1031:], framed[:1028] + framed[1032:]):
            with self.subTest(length=len(body)), self.assertRaises(terse_smf.TerseError):
                with terse_smf.open_terse(io.BytesIO(body)) as reader:
                    reader.read()

    def test_rdw_alone_is_insufficient(self):
        row = b'\x04\x04\0\0\0\x46' + bytes(16) + b'\0\1' + bytes(1004)
        self.assertIsNone(terse_smf.compression(row))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'ordinary.rdw'
            path.write_bytes(row)
            self.assertEqual(list(smf_intake.stream(path)), [row])
