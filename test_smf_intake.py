import gzip
import hashlib
import io
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import framing
import smf_intake as intake


ROOT = Path(__file__).parent


def frame(data, flag=0):
    return struct.pack('>HBB', len(data)+4, flag, 0) + data


def archive(*members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for i, body in enumerate(members):
            z.writestr(f'private{i}', body)
    return out.getvalue()


class IntakeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'private.zip'
        self.stats = {}
        self.row = next(intake.stream(ROOT/'examples/synthetic70.rdw'))
        self.segments = [frame(self.row[4:8], 1), frame(self.row[8:25], 3), frame(self.row[25:], 2)]

    def read(self, data, mode='auto'):
        self.path.write_bytes(data)
        return b''.join(intake.stream(self.path, stats=self.stats, framing=mode))

    def test_examples(self):
        for path in (ROOT/'examples').glob('*.rdw'):
            with self.subTest(path=path):
                self.assertEqual(self.read(path.read_bytes()), path.read_bytes())
                self.assertEqual(self.stats['format'], 'RDW')
                self.assertEqual(self.stats['compression'], 'none')

    def test_block_span_and_zip(self):
        blocked = b''.join(map(frame, self.segments))
        for layout, body in [('bdw',blocked), ('sdw', b''.join(self.segments))]:
            for mode in ('auto',layout):
                self.assertEqual(self.read(gzip.compress(body), mode), self.row)
                self.assertEqual(self.stats['compression'], 'gzip')
                self.assertEqual(self.stats['format'], layout.upper())
                self.assertEqual(self.stats['spanned'], 1)
        data = archive(self.row, blocked, b''.join(self.segments))
        self.assertEqual(self.read(data), self.row*3)
        self.assertEqual(self.stats['format'], 'Mixed')
        self.assertEqual(self.stats['input_bytes'], len(data))
        self.assertEqual(self.stats['bytes'], len(self.row)*3)
        self.assertEqual(self.stats['types'], {'70-1':3})
        self.assertEqual(self.stats['start'], '2025-01-10T08:15:00.00')
        self.assertEqual(self.stats['end'], self.stats['start'])

    def test_zosmf_record_mode(self):
        rows = [row for name in ('synthetic70', 'evidence89')
                for row in intake.stream(ROOT / f'examples/{name}.rdw')]
        data = b''.join(struct.pack('>I', len(row)-4) + row[4:] for row in rows)
        for body in (data, gzip.compress(data), archive(data)):
            self.assertEqual(self.read(body), b''.join(rows))
            self.assertEqual(self.stats['format'], 'z/OSMF record')
            self.assertEqual(self.stats['types'], {'70-1': 48, '89-1': 12})
            self.assertEqual(self.stats['expanded'], len(data))
        for mode in ('rdw', 'sdw', 'bdw'):
            with self.assertRaises(intake.IntakeError):
                self.read(data, mode)
        for bad in (data[:-1], data+b'x', data+self.row, self.row+data,
                    bytes(4), struct.pack('>I', 65532), data+struct.pack('>I', 14)+bytes(14)):
            with self.subTest(size=len(bad)), self.assertRaises(intake.IntakeError):
                self.read(bad)
        with self.assertRaisesRegex(intake.IntakeError, '59 verified'):
            self.read(data[:-1])

    def test_stripped(self):
        for path in (ROOT/'examples').glob('*.rdw'):
            with self.subTest(path=path):
                data = b''.join(row[4:] for row in intake.stream(path))
                self.assertEqual(self.read(data), path.read_bytes())
                self.assertEqual(self.stats['expanded'], len(data))
                self.assertEqual(self.stats['bytes'], path.stat().st_size)
        # A header-like byte string inside a section is ordinary data.
        payload = self.row[4:-24] + self.row[4:28]
        start = bytes([30, 2]) + self.row[6:18]
        end = bytes([30, 3]) + self.row[6:18]
        data = start + payload + end
        expected = frame(start) + frame(payload) + frame(end)
        for body in (data, gzip.compress(data), archive(data)):
            self.assertEqual(self.read(body), expected)
            self.assertEqual(self.stats['format'], 'Stripped RDW (inferred)')
            self.assertEqual(self.stats['expanded'], len(data))
        self.assertEqual(self.read(archive(data, self.row)), expected+self.row)
        self.assertEqual(self.stats['format'], 'Mixed')

    def test_stripped_rejects_damage(self):
        raw = self.row[4:]
        for mode in ('rdw', 'sdw', 'bdw'):
            with self.assertRaises(intake.IntakeError):
                self.read(raw, mode)
        for data in (raw[:-1], raw+b'x', raw+self.row, self.row+raw,
                     raw+raw[:1]+b'X'+raw[2:], raw+raw[:10]+bytes(4)+raw[14:],
                     raw[:24], raw[:20]+b'\xff\xff'+raw[22:],
                     raw[:32]+raw[24:32]+raw[40:], raw[:28]+bytes(2)+raw[30:],
                     gzip.compress(raw)[:-1], archive(raw, raw[:-1])):
            with self.subTest(size=len(data)), self.assertRaises(intake.IntakeError):
                self.read(data)
        with self.assertRaisesRegex(intake.IntakeError, 'offset 600, 1 verified'):
            self.read(raw + raw[:-1])
        with patch.object(intake, 'MAX_EXPANDED', len(raw)):
            with self.assertRaises(intake.IntakeError):
                self.read(gzip.compress(raw*2))

    def test_transfer_hints_require_evidence(self):
        with self.assertRaisesRegex(intake.IntakeError, "stripped RDWs.*same control connection as RETR") as caught:
            self.read(self.row[4:-1])
        for hint in ("Zowe --record", "SITE RDW", "AMATERSE UNPACK"):
            self.assertIn(hint, str(caught.exception))
        damaged = bytearray(gzip.compress(self.row))
        damaged[-8] ^= 1
        for data, reason in [(damaged, "CRC"), (self.row + self.row[:-1], "Truncated"),
                             (self.row[:-1], "Truncated")]:
            with self.subTest(reason=reason), self.assertRaises(intake.IntakeError) as caught:
                self.read(data)
            self.assertIn(reason, str(caught.exception))
            self.assertNotIn("SITE RDW", str(caught.exception))

    def test_corrupt(self):
        data = bytearray(archive(self.row))
        data[data.index(b'PK\x01\x02')+16] ^= 1
        for bad in [data, gzip.compress(self.row)[:-1], archive(self.row,b'private'),
                    b'', b'private', self.row[:3], self.segments[0], self.segments[2],
                    self.segments[0]+self.row, frame(self.row[:-1]),
                    self.row+frame(self.row), frame(bytes(65531),1)+frame(b'x',2)]:
            with self.assertRaises(intake.IntakeError) as result:
                self.read(bad)
            self.assertNotIn('private', str(result.exception))
            self.assertIn('offset', str(result.exception))
        with self.assertRaisesRegex(intake.IntakeError, 'offset 604, 1 verified'):
            self.read(self.row+self.row[:-1])
        with self.assertRaisesRegex(intake.IntakeError, 'SDW'):
            self.read(b''.join(self.segments), 'rdw')

    def test_ambiguous(self):
        inner = frame(bytes(6) + self.row[10:14] + bytes(16))
        with self.assertRaisesRegex(intake.IntakeError, 'Ambiguous'):
            self.read(frame(inner))
        self.assertEqual(self.read(frame(inner), 'bdw'),inner)
        self.assertEqual(self.read(frame(inner), 'rdw'),frame(inner))
        for data in (self.row + frame(inner), frame(inner) + self.row):
            for mode in ('rdw', 'sdw'):
                with self.subTest(mode=mode), self.assertRaisesRegex(intake.IntakeError, 'Mixed'):
                    self.read(data, mode)

    def test_zip_deflate_end_marker(self):
        original = archive(self.row)
        directory = original.index(b'PK\x01\x02')
        compressed = struct.unpack_from('<I', original, 18)[0]
        no_final = bytearray(original)
        no_final[directory-compressed] &= 0xfe  # clear BFINAL
        with self.assertRaisesRegex(intake.IntakeError, "DEFLATE"):
            self.read(no_final)
        for delta in (-1, 1):
            # Missing final DEFLATE byte or bytes after the end marker.
            # Both variants still yield the full payload and its expected CRC.
            data = bytearray(original)
            data[directory + min(0, delta):directory] = b'x' if delta > 0 else b''
            new_directory = directory + delta
            struct.pack_into('<I', data, 18, compressed + delta)
            struct.pack_into('<I', data, new_directory + 20, compressed + delta)
            struct.pack_into('<I', data, data.index(b'PK\x05\x06') + 16, new_directory)
            with self.subTest(delta=delta), self.assertRaisesRegex(intake.IntakeError, "DEFLATE"):
                self.read(data)
        self.assertEqual(self.read(archive(self.row * 2048)), self.row * 2048)

    def test_zip_false_size_and_crc(self):
        data = bytearray(archive(self.row*2))
        pos = data.index(b'PK\x01\x02')
        # A valid CRC for just the prefix must not legitimize a hidden suffix.
        struct.pack_into('<I', data, pos+16, zipfile.crc32(self.row))
        struct.pack_into('<I', data, pos+24, len(self.row))
        with self.assertRaises(intake.IntakeError):
            self.read(data)
        data = bytearray(archive(self.row))
        pos = data.index(b'PK\x01\x02')
        struct.pack_into('<I', data, pos+24, len(self.row)+1)
        with self.assertRaises(intake.IntakeError):
            self.read(data)

    def test_limits(self):
        with patch.object(intake, 'MAX_KEYS', 1):
            with self.assertRaises(intake.IntakeError):
                self.read(self.row + self.row[:22] + b'\x00\x02' + self.row[24:])
        with patch.object(intake, 'MAX_ENTRIES', 1):
            with self.assertRaises(intake.IntakeError):
                self.read(archive(self.row,self.row))
        with patch.object(intake, 'MAX_EXPANDED', len(self.row)):
            for data in (archive(self.row*2),gzip.compress(self.row*2)):
                with self.assertRaises(intake.IntakeError):
                    self.read(data)

    def test_restore(self):
        rows = [row for name in ('synthetic70','evidence89')
                for row in intake.stream(ROOT/f'examples/{name}.rdw')]
        original = b''.join(rows)
        digest = hashlib.sha256(original).hexdigest()
        stripped = b''.join(row[4:] for row in rows)
        self.assertEqual(self.read(stripped), original)
        self.assertEqual(self.stats['format'], 'Stripped RDW (inferred)')
        lengths = self.path.with_suffix('.txt')
        output = self.path.with_suffix('.rdw')
        lengths.write_text(''.join(f'{len(row)}\n' for row in rows))
        for method in (None, lengths):
            with self.assertRaises(intake.IntakeError):
                intake.restore(self.path, output, '0'*64, method)
            self.assertFalse(output.exists())
            self.assertEqual(intake.restore(self.path, output, digest, method),60)
            self.assertEqual(output.read_bytes(), original)
            with self.assertRaises(FileExistsError):
                intake.restore(self.path, output, digest, method)
            output.unlink()
        lengths.write_text('604\n')
        with self.assertRaises(intake.IntakeError):
            intake.restore(self.path, output, digest, lengths)
        self.assertFalse(output.exists())
