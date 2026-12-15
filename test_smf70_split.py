"""Invented RMF split records. No captured data required."""
from io import BytesIO
from struct import pack_into
import unittest

from make_demo import HEADER_LENGTH, PRODUCT_LENGTH, SYSTEMS, START, rdw_record
from smf70 import RecordError, SampleAssembler, iter_samples, parse_record


AREA = HEADER_LENGTH + PRODUCT_LENGTH


def pieces(system=0):
    whole = rdw_record(SYSTEMS[system], START, 67)
    result = []
    for seq in (1, 2):
        # 16 information blocks follow the 16-byte reassembly header.
        piece = bytearray(whole[:AREA]) + bytearray(80)
        pack_into('>IHH', piece, HEADER_LENGTH + 68, PRODUCT_LENGTH, 80, 1)
        pack_into('>HHIHH', piece, AREA, 2, seq, 16, 4, 16)
        pack_into('>IHH', piece, 28, HEADER_LENGTH, PRODUCT_LENGTH + 80, 1)
        pack_into('>HH', piece, AREA + 16, 1, int(seq == 1))
        pack_into('>HH', piece, AREA + 20, 1, int(seq == 1))
        if seq == 1:
            pack_into('>IHH', piece, 36, len(piece), 128, 1)
            piece.extend(whole[AREA:AREA + 128])
        else:
            pack_into('>IHH', piece, 36, 0, 0, 0)
        pack_into('>HH', piece, AREA + 32, 2, seq)
        pack_into('>IHH', piece, 60, len(piece), 96, 1)
        start = AREA + 128 + (seq - 1) * 96
        piece.extend(whole[start:start + 96])
        pack_into('>H', piece, 0, len(piece))
        result.append(piece)
    return whole, *result


class SplitTests(unittest.TestCase):
    def test_interleaved_reverse_and_mapping(self):
        a, first, last = pieces()
        b, other, end = pieces(1)
        stream = BytesIO(last + other + end + first)
        self.assertEqual(list(iter_samples(stream)), [parse_record(b), parse_record(a)])
        mapping = {'DM01': ('A', 'WRITER')}
        self.assertEqual(list(iter_samples(BytesIO(first + last), mapping)), [parse_record(a, mapping)])

    def test_repeated_complete_sections(self):
        whole, first, last = pieces(1)
        # Both pieces contribute the full product and CPU but different partitions.
        pack_into('>HHHH', last, AREA + 16, 1, 1, 1, 1)
        cpu = len(last)
        pack_into('>IHH', last, 36, cpu, 128, 1)
        last.extend(whole[AREA:AREA + 128])
        pack_into('>H', last, 0, len(last))
        self.assertEqual(list(iter_samples(BytesIO(first + last))), [parse_record(whole)])
        last[cpu + 39] ^= 1
        with self.assertRaisesRegex(RecordError, 'conflicting'):
            list(iter_samples(BytesIO(first + last)))

    def test_three_parts_larger_than_a_single_rdw(self):
        whole, first, last = pieces(1)
        middle = bytearray(first)
        # Repeated controls and two split arrays. A logical record can exceed
        # 65,535 bytes even though its physical pieces have ordinary RDWs.
        for seq, piece in enumerate((first, middle, last), 1):
            pack_into('>HH', piece, AREA, 3, seq)
            pack_into('>HH', piece, AREA + 32, 3, seq)
            pack_into('>HH', piece, AREA + 36, 750, 1 + (seq - 1) * 250)
            pack_into('>IHH', piece, 68, len(piece), 100, 250)
            piece.extend(bytes(25000))
            pack_into('>H', piece, 0, len(piece))
        self.assertEqual(list(iter_samples(BytesIO(last + middle + first))), [parse_record(whole)])
        pack_into('>H', middle, AREA + 38, 250)
        with self.assertRaisesRegex(RecordError, 'overlapping'):
            list(iter_samples(BytesIO(first + middle + last)))

    def test_incomplete(self):
        _, first, last = pieces()
        with self.assertRaisesRegex(RecordError, 'requires reassembly'):
            parse_record(first)
        with self.assertRaisesRegex(RecordError, 'incomplete'):
            list(iter_samples(BytesIO(last)))
        decoder = SampleAssembler()
        self.assertIsNone(decoder.feed(first))
        self.assertEqual(list(decoder.pending_records()), [first])
        self.assertEqual(decoder.finish(), 1)
        self.assertEqual(decoder.finish(), 0)

    def test_bad_directory_sequence_and_overlap(self):
        _, first, last = pieces()
        for index, value in [(HEADER_LENGTH + 74, 2), (AREA + 2, 0), (AREA + 2, 1),
                             (AREA + 8, 2), (AREA + 10, 5), (AREA + 34, 1),
                             (AREA + 34, 3), (AREA + 32, 3)]:
            with self.subTest(index=index, value=value):
                bad = bytearray(last)
                pack_into('>H', bad, index, value)
                with self.assertRaises(RecordError):
                    list(iter_samples(BytesIO(first + bad)))
