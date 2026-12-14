import unittest
from io import BytesIO
from framing import records

def hdr(data,flag=0):
    return (len(data)+4).to_bytes(2,"big")+bytes([flag,0])+data

class FramingTests(unittest.TestCase):
    def test_multiblock(self):
        source=hdr(hdr(b'ab',1))+hdr(hdr(b'c',3))+hdr(hdr(b'de',2)+hdr(b'fg'))
        self.assertEqual(list(records(BytesIO(source))),[hdr(b'abcde'),hdr(b'fg')])
    def test_corruption(self):
        for data in (hdr(hdr(b'a',2)),hdr(hdr(b'ab',1)),hdr(hdr(b'ab'))[:-1]):
            with self.assertRaises(ValueError):
                list(records(BytesIO(data)))

    def test_unblocked_segments(self):
        stream = hdr(b'ab', 1) + hdr(b'c', 3) + hdr(b'de', 2) + hdr(b'fg')
        self.assertEqual(list(records(BytesIO(stream), blocked=False)),
                         [hdr(b'abcde'), hdr(b'fg')])
        with self.assertRaises(ValueError):
            list(records(BytesIO(stream[:-1]), blocked=False))
