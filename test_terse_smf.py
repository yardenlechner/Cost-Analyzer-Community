"""Deterministic offline tests, without customer data or external dependencies."""
import hashlib
import io
import os
from pathlib import Path
import struct
import unittest

from terse_smf import TerseError, compression, is_terse, open_terse


def _encode(codes):
    digits = ''.join(f'{value:03x}' for value in codes)
    return bytes.fromhex(digits + '0' * (len(digits) % 2))


def _file(version, codes, *, variable=True, length=65535):
    flags = 0x14 if variable else 0x0c
    header = struct.pack('>BBHBBHI', version, variable, 0, flags, 0, 32760, length)
    return header + _encode([*codes, 0])


def _read(data):
    with open_terse(io.BytesIO(data)) as source:
        return source.read()


class TerseTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('TERSE_TESTDATA'), 'optional upstream corpus')
    def test_upstream(self):
        # Expected Git blob IDs for reference ZOSBINARY files. Some download
        # clients try to transcode EBCDIC files, so compare Git IDs directly.
        root = Path(os.environ['TERSE_TESTDATA']) / 'TERSED'
        expected = {
            'FB.ALPHABET.TXT': '14d59dd716c298320cd1ca2b6cc2861a9754899a',
            'FB.FIELDS.C': '2103ae27efc2e036d495178329140809ea584520',
            'VB.ALICE29.TXT': '1b92928a9c80d26dd37d3d488e5d091e01b8fa93',
            'VB.ALPHABET.TXT': 'bbea4cb11b758fbc2cefa754d90da06628cc0249',
            'VB.ASYOULIK.TXT': '33053ac2be3da4b6d0a55c56a1763e2c02eb1409',
            'VB.CP.HTML': 'f3d138054d5870b402f46f9f16671247313cf5c4',
            'VB.FIELDS.C': 'c10d57cd04d0029fb2bc3cc12789c9824120bcd4',
            'VB.GRAMMAR.LSP': 'eb3c336bf784294fd3c8f9a2b046dc6d04c5f109',
        }
        for name, blob_id in expected.items():
            for method in ('PACK', 'SPACK'):
                with self.subTest(name=name, method=method):
                    output = _read((root / f'{name}.{method}').read_bytes())
                    git_blob = f'blob {len(output)}\0'.encode() + output
                    self.assertEqual(hashlib.sha1(git_blob, usedforsecurity=False).hexdigest(), blob_id)

    def test_pack(self):
        # First slot 4095 stores AB. Its suffix is assigned lazily.
        data = _file(2, [66, 67, 4095, 257, 258])
        self.assertEqual(compression(data), 'PACK')
        self.assertEqual(_read(data), b'\x00\x08\0\0ABAB\x00\x06\0\0@@')

    def test_spack(self):
        # AB, B|, |AB, then AB+B|. A phrase can contain record marks.
        data = _file(5, [66, 67, 257, 258, 259, 261])
        self.assertEqual(compression(data), 'SPACK')
        self.assertEqual(_read(data), b'\0\x06\0\0AB' + b'\0\x07\0\0ABB' * 2)

    def test_reuse(self):
        # After all slots are used, 258 is recycled for a new pair.
        data = _file(5, [1] * 3838 + [3, 4, 258], variable=False, length=3842)
        self.assertEqual(_read(data), bytes(3838) + b'\2\3\2\3')

    def test_long_variable_record(self):
        for version in (2, 5):
            payload = bytes(range(256)) * 255 + bytes(range(251))
            data = _file(version, (v + 1 for v in payload))
            self.assertEqual(_read(data), b'\xff\xff\0\0' + payload)
            with self.assertRaises(TerseError):
                _read(_file(version, [1] * 65532))

    def test_short_reads_and_ownership(self):
        class Tiny(io.BytesIO):
            def read(self, count):
                return super().read(min(count, 1))

        for version in (2, 5):
            data = _file(version, [1, 256, 257, 66])
            raw = Tiny(data.ljust(1024, b'\x80'))
            with open_terse(raw) as stream:
                self.assertEqual(stream.read(6), b'\0\6\0\0\0\xff')
                self.assertEqual(stream.read(), b'\0\5\0\0A')
            self.assertFalse(raw.closed)
            self.assertEqual(raw.tell(), 1024)

    def test_unverified_native_requires_external_unpack(self):
        data = bytes.fromhex('018969a50000') + _encode([1, 256, 0])
        self.assertFalse(is_terse(data))
        with self.assertRaises(TerseError):
            _read(data)

    def test_headers(self):
        for header in ('', '0502', '070100500c006d1000000000',
                       '090100500c006d1000000000', '020100000400000000000000',
                       '050100010c006d1000000002', '020100010100000000000000'):
            data = bytes.fromhex(header)
            self.assertFalse(is_terse(data))
            with self.assertRaises(TerseError):
                _read(data)

    def test_strict_end(self):
        for version in (2, 5):
            data = _file(version, [1, 256, 257, 66])
            for count in range(len(data)):
                with self.assertRaises(TerseError):
                    _read(data[:count])
            self.assertEqual(_read(data), _read(data.ljust(1024, b'\xff')))
            for bad in (data + b'\0', data.ljust(2048, b'\0')):
                with self.assertRaises(TerseError):
                    _read(bad)

    def test_corrupt(self):
        for bad in (_file(5, [1, 2], length=1), _file(2, [257], variable=False),
                    _file(5, [258]), _file(2, [4095]),
                    _file(5, [1], variable=False, length=2)):
            with self.assertRaises(TerseError):
                _read(bad)


if __name__ == '__main__':
    unittest.main()
