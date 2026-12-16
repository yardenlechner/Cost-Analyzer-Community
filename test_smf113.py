import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

import smf_intake as intake


def record(subtype, size):
    row = bytearray(120 + size)
    struct.pack_into('>HxxBBI4s4s4sHxxH', row, 0, len(row), 0xde, 113, 123456,
                     bytes.fromhex('0124001f'), 'TEST'.encode('cp037'),
                     'HIS '.encode('cp037'), subtype, 24)
    for pos, start, length in ((28, 52, 20), (36, 72, 48), (44, 120, size)):
        struct.pack_into('>IHH', row, pos, start, length, 1)
    return row


class Type113Test(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'sample'

    def test_round_trip(self):
        first, second = record(1, 1024), record(2, 256)
        first[120:120+len(second)-4] = second[4:]  # Embedded header is data.
        self.path.write_bytes(first[4:] + second[4:])
        for mode in ('auto', 'nordw'):
            stats = {}
            self.assertEqual(list(intake.stream(self.path, framing=mode, stats=stats)),
                             [first, second])
            self.assertEqual(stats['versions'], {'113 SDL 24': 2})
            self.assertEqual(stats['types'], {'113-1': 1, '113-2': 1})
            self.assertTrue(stats['complete'])
        output = self.path.with_suffix('.rdw')
        digest = hashlib.sha256(first + second).hexdigest()
        self.assertEqual(intake.restore(self.path, output, digest), 2)
        self.assertEqual(output.read_bytes(), first + second)

    def test_invalid(self):
        good = record(1, 512)[4:]
        for pos, value in ((22, 3), (26, 16), (30, 53), (32, 0), (34, 2),
                           (38, 71), (42, 0), (46, 121), (48, 65535), (50, 2)):
            with self.subTest(pos=pos):
                bad = record(2, 512)
                struct.pack_into('>H', bad, pos, value)
                self.path.write_bytes(good + bad[4:] + good)
                stats = {}
                with self.assertRaises(intake.IntakeError):
                    list(intake.stream(self.path, stats=stats))
                self.assertFalse(stats['complete'])
                self.assertEqual(stats['offset'], len(good))
        for length in (23, 47, len(good)-1):
            self.path.write_bytes(good[:length])
            with self.assertRaises(intake.IntakeError):
                list(intake.stream(self.path))
