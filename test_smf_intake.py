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
import smf30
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

    def test_terse_streams(self):
        # Literal 12-bit symbols, variable record marker, end marker.
        for version, method in ((2, 'PACK'), (5, 'SPACK')):
            header = struct.pack('>BBHBBHI', version, 1, 0, 0x14, 0, 32760, 65535)
            symbols = [byte + 1 for byte in self.row[4:]] + [257, 0]
            body = header + bytes.fromhex(''.join(f'{code:03x}' for code in symbols))
            self.assertEqual(self.read(body), self.row)
            self.assertEqual(self.stats['compression'], method)
            self.assertEqual(self.stats['expanded'], len(self.row))
            self.assertEqual(self.stats['input_bytes'], len(body))
            with self.assertRaisesRegex(intake.IntakeError, f'AMATERSE {method}'):
                self.read(body[:-1])

    def test_block_with_terse_like_prefix(self):
        # The descriptor 05 00 00 00 can resemble a version 5 TERSE file.
        row = frame(bytes(2) + self.row[6:18] + bytes(1258))
        self.assertEqual(self.read(frame(row)), row)
        self.assertEqual(self.stats['compression'], 'none')
        self.assertEqual(self.stats['format'], 'BDW')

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

    def type30_payload(self, start):
        # Build with RDW-relative positions, then remove the descriptor.
        row = bytearray(start + 62)
        row[4:6] = bytes([64, 30])
        row[6:18] = self.row[6:18]
        struct.pack_into('>H', row, 22, 2)
        struct.pack_into('>IHH', row, 24, start, 38, 1)
        struct.pack_into('>IHH', row, 32, start+38, 24, 1)
        if start in (219, 228, 240):
            struct.pack_into('>IHHI', row, 192, 4096, 16, 0, 2)
            struct.pack_into('>IHHI', row, 204, 4096, 16, 0, 3)
        if start in (228, 240):
            struct.pack_into('>IHH', row, 220, 4096, 16, 0)
        if start == 240:
            struct.pack_into('>IHHI', row, 228, 4096, 16, 0, 7)
        row[-24:] = self.row[4:28]
        return bytes(row[4:])

    def test_stripped_type30_directories(self):
        rows = [self.type30_payload(start) for start in (228, 192, 219)]
        for start in (219, 228):
            payload = bytearray(self.type30_payload(start))
            for pos, count in ((192, 2), (204, 1), (220, 1)):
                if pos < start:
                    struct.pack_into('>IHH', payload, pos-4, len(payload)+4, 10, count)
                    payload.extend(bytes(10 * count))
            rows.append(bytes(payload))
        rows.append(self.row[4:])
        data = b''.join(rows)
        expected = b''.join(map(frame, rows))
        for body in (gzip.compress(data), archive(data), data):
            self.assertEqual(self.read(body), expected)
            self.assertEqual(self.stats['records'], len(rows))
        output = self.path.with_suffix('.rdw')
        self.assertEqual(intake.restore(self.path, output, hashlib.sha256(expected).hexdigest()), len(rows))
        self.assertEqual(output.read_bytes(), expected)

    def test_v4_directory_and_diagnostics(self):
        # The number in subsequent records is nonzero even for absent sections.
        first = self.type30_payload(240)
        active = bytearray(first)
        struct.pack_into('>H', active, 22-4, 6)
        struct.pack_into('>IHH', active, 228-4, len(first)+4, 14, 2)
        active.extend(self.row[4:32])
        data = first + active + self.row[4:]
        expected = frame(first) + frame(active) + self.row
        for body in (data, gzip.compress(data), archive(data)):
            for mode in ('auto', 'nordw'):
                self.assertEqual(self.read(body, mode), expected)
                self.assertEqual(self.stats['versions'], {'30 V4': 2, '70 (16 triplets)': 1})
                self.assertEqual(self.stats['quality'], {'Inferred boundaries': 3})
        for bad in (active[:-1], first[:235], first[:220], self.row, b''):
            with self.assertRaises(intake.IntakeError):
                self.read(bad, 'nordw')
        self.assertEqual(self.read(expected), expected)
        self.assertEqual(self.stats['quality'], {})
        with self.assertRaisesRegex(intake.IntakeError, 'member 2, byte offset 0, 1 verified.*SMF30SOF=242'):
            self.read(archive(first, self.type30_payload(242)))
        struct.pack_into('>I', active, 228-4, 230)
        with self.assertRaisesRegex(intake.IntakeError, 'triplet 228'):
            self.read(active)

    def test_stripped_type30_invalid_directory(self):
        payload = self.type30_payload(228)
        for data in (self.type30_payload(224), payload[:223], payload[:-1]):
            with self.assertRaises(intake.IntakeError):
                self.read(data)
        bad = bytearray(payload)
        struct.pack_into('>IHH', bad, 220-4, len(payload)+4, 10, 2)
        with self.assertRaisesRegex(intake.IntakeError, "container"):
            self.read(bad + bytes(20))
        # Extensions outside the record, missing or repeated subsystem,
        # overlap and a gap with an otherwise exact record length.
        for pos, value in ((198, 1), (210, 1), (226, 1),
                           (30, 0), (30, 2), (28, 39), (28, 37)):
            bad = bytearray(payload)
            struct.pack_into('>H', bad, pos-4, value)
            with self.subTest(pos=pos, value=value), self.assertRaises(intake.IntakeError):
                self.read(bad)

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

    def test_reported_dump_offsets_synthetic(self):
        # Independent byte layout, including the missing four-byte descriptor.
        dump = bytes([0, 2]) + self.row[6:18]
        record = bytearray(1652)
        record[4:6] = b'\x40\x1e'
        record[6:18] = self.row[6:18]
        struct.pack_into('>H', record, 22, 3)
        struct.pack_into('>IHH', record, 24, 228, 38, 1)
        struct.pack_into('>IHH', record, 32, 266, 256, 1)
        struct.pack_into('>IHH', record, 56, 522, 113, 1)
        struct.pack_into('>IHH', record, 64, 635, 1017, 1)
        struct.pack_into('>QQ', record, 266+148, 10, 20)
        struct.pack_into('>I', record, 522+4, 1234)
        record[522+36:522+44] = self.row[6:14]
        record[266:274] = 'SYNJOB01'.encode('cp037')
        payload = dump + record[4:] + self.row[4:]
        self.assertEqual(intake.candidate_offsets(payload), [0, 14, 1662])
        self.path.write_bytes(payload)
        rows = list(intake.stream(self.path, stats=self.stats))
        self.assertEqual(rows, [frame(dump), frame(record[4:]), self.row])
        self.assertEqual(self.stats['types'], {'2': 1, '30-3': 1, '70-1': 1})
        self.assertEqual(self.stats['versions']['30 V3'], 1)
        self.assertEqual(rows[1][266:274].decode('cp037'), 'SYNJOB01')
        parsed = smf30.parse_record(rows[1])
        self.assertEqual(parsed['job'], 'SYNJOB01')
        self.assertEqual(parsed['step_cpu_seconds'], '12.34')
        self.assertEqual(parsed['interval_start_local'], '2025-01-10T08:15:00')
        for pos in (24, 32, 56, 64):
            start, size, count = struct.unpack_from('>IHH', rows[1], pos)
            self.assertGreaterEqual(start, 228)
            self.assertLessEqual(start + size * count, len(rows[1]))
        # The next plausible SID does not rescue a bad section bound.
        struct.pack_into('>I', record, 56, 521)
        with self.assertRaisesRegex(intake.IntakeError, 'offset 14, 1 verified.*overlapping'):
            self.read(dump + record[4:] + self.row[4:])

    def test_per_member_completion_and_failure(self):
        raw = self.row[4:]
        self.read(archive(self.row, raw))
        self.assertTrue(self.stats['complete'])
        self.assertEqual([m['format'] for m in self.stats['members']], ['RDW', 'Stripped RDW (inferred)'])
        self.assertTrue(all(m['complete'] and m['unread'] == 0 for m in self.stats['members']))
        with self.assertRaisesRegex(intake.IntakeError, 'member 2, byte offset 604, 2 verified.*3 bytes.*1 later'):
            self.read(archive(self.row, self.row+b'bad', self.row))
        self.assertFalse(self.stats['complete'])
        first, second = self.stats['members']
        self.assertTrue(first['complete'])
        self.assertFalse(second['complete'])
        self.assertEqual(second['unread'], 3)
        self.assertEqual(second['types'], {'70-1': 1})
        with self.assertRaisesRegex(intake.IntakeError, 'Unread remainder: unknown'):
            self.read(gzip.compress(self.row)[:-1])
        self.assertFalse(self.stats['complete'])
        self.assertIsNone(self.stats['unread'])

    def test_cumulative_limits_and_incomplete_iterator(self):
        self.path.write_bytes(archive(self.row, self.row))
        with patch.object(intake, 'MAX_EXPANDED', len(self.row)*2):
            with self.assertRaisesRegex(intake.IntakeError, 'member 2.*Cumulative'):
                list(intake.stream(self.path, stats=self.stats, expanded_before=1))
            self.assertEqual(self.stats['expanded'], len(self.row))
            self.assertFalse(self.stats['complete'])
            self.assertEqual(self.read(self.path.read_bytes()), self.row*2)
        result = intake.stream(self.path, stats=self.stats)
        self.assertEqual(next(result), self.row)
        result.close()
        self.assertFalse(self.stats['complete'])
        self.assertFalse(self.stats['members'][0]['complete'])
        for version in (2, 5):
            header = struct.pack('>BBHBBHI', version, 1, 0, 0x14, 0, 32760, 65535)
            symbols = [byte+1 for byte in self.row[4:]] + [257, 0]
            data = header + bytes.fromhex(''.join(f'{code:03x}' for code in symbols))
            with patch.object(intake, 'MAX_EXPANDED', len(self.row)-1):
                with self.assertRaisesRegex(intake.IntakeError, 'Cumulative'):
                    self.read(data)
                self.assertFalse(self.stats['complete'])

    def test_unknown_inventory_and_recovery(self):
        future = self.type30_payload(242)
        other = self.row[:22] + b'\x00\x07' + self.row[24:]
        self.read(archive(frame(future), other))
        self.assertEqual(self.stats['unknown'], {'30-2': 1, '70-7': 1})
        self.assertEqual(self.stats['members'][0]['unknown'], {'30-2': 1})
        with self.assertRaisesRegex(intake.IntakeError, 'SMF30SOF=242.*--lengths.*--sha256'):
            self.read(future)
        with self.assertRaisesRegex(intake.IntakeError, 'AMATERSE UNPACK'):
            self.read(bytes.fromhex('018969a50000') + bytes(1024))

    def test_archive_tail_and_final_crc(self):
        data = bytearray(archive(self.row, self.row))
        with self.assertRaisesRegex(intake.IntakeError, 'trailing data'):
            self.read(data + b'x')
        data[data.rindex(b'PK\x01\x02')+16] ^= 1
        with self.assertRaisesRegex(intake.IntakeError, 'member 2.*CRC'):
            self.read(data)
        self.assertFalse(self.stats['complete'])
        self.assertTrue(self.stats['members'][0]['complete'])
        self.assertFalse(self.stats['members'][1]['complete'])

    def test_terse_candidate_conflicts_with_rdw(self):
        # Packed date 0125001f, conventional 512-byte RDW and plausible
        # 12-byte sequential header. No automatic choice is safe.
        prefix = bytes.fromhex('020000000c00006400000125001f')
        with self.assertRaisesRegex(intake.IntakeError, 'Ambiguous raw'):
            self.read(prefix.ljust(512, b'\0'))

    def test_sequential_short_length_header(self):
        symbols = [byte+1 for byte in self.row[4:]] + [257, 0]
        body = bytes.fromhex(''.join(f'{code:03x}' for code in symbols))
        header = struct.pack('>BBHBBHI', 2, 1, 32760, 0x1c, 0, 28000, 0)
        self.assertEqual(self.read(header + body), self.row)

    def test_zip_absolute_offsets_and_counts(self):
        original = archive(self.row)
        directory = original.index(b'PK\x01\x02')
        end = original.rindex(b'PK\x05\x06')
        with self.assertRaisesRegex(intake.IntakeError, 'prepended'):
            self.read(original + original)
        # All offsets updated to point to the right bytes, but there is an
        # unclaimed gap between the compressed data and central directory.
        gap = bytearray(original[:directory] + b'x' + original[directory:])
        struct.pack_into('<I', gap, end+1+16, directory+1)
        with self.assertRaisesRegex(intake.IntakeError, 'gap'):
            self.read(gap)
        for pos in (end+8, end+10, end+12, end+16, directory+42, directory+32):
            bad = bytearray(original)
            bad[pos] ^= 1
            with self.subTest(pos=pos), self.assertRaises(intake.IntakeError):
                self.read(bad)
        with self.assertRaisesRegex(intake.IntakeError, 'ZIP directory'):
            self.read(original[:end+8] + bytes(4) + original[end+12:])

    def test_zip64_and_streamed_descriptors(self):
        class Stream(io.BytesIO):
            def seek(self, *args):
                raise io.UnsupportedOperation

        for wide in (False, True):
            output = Stream()
            with patch.object(zipfile, 'ZIP64_LIMIT', 100 if wide else 2**31-1):
                with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as z:
                    z.writestr('folder/', b'')
                    z.writestr('folder/a', self.row)
                    z.writestr('folder/b', self.row)
                    z.comment = b'valid comment'
            data = output.getvalue()
            self.assertEqual(self.read(data), self.row*2)
            self.assertEqual(self.stats['member_count'], 2)
            descriptor = data.rindex(b'PK\x07\x08')
            bad = bytearray(data)
            bad[descriptor+4] ^= 1
            with self.assertRaisesRegex(intake.IntakeError, 'member 2.*descriptor'):
                self.read(bad)
            if wide:
                for pos in (data.rindex(b'PK\x06\x07')+8, data.rindex(b'PK\x06\x06')+32,
                            data.rindex(b'PK\x06\x06')+48, data.rindex(b'PK\x05\x06')+10):
                    bad = bytearray(data)
                    bad[pos] ^= 1
                    with self.subTest(pos=pos), self.assertRaises(intake.IntakeError):
                        self.read(bad)
