"""Offline TERSE binary reader. Read to EOF to validate the complete container.

Python adaptation of Open Mainframe Project TerseDecompress (PACK, SPACK
and header logic). Copyright Contributors to the TerseDecompress Project.
SPDX-License-Identifier: Apache-2.0
See LICENSE-TERSE.txt and TERSE.md for changes and scope.
"""
from collections import OrderedDict
import io
import struct

_HEADER = struct.Struct('>BBHBBHI')
_FB_RDW = b'\x04\x04\0\0'  # 1024 payload bytes plus a four-byte descriptor
_MARK = 257
_FIRST = 258
_SIZE = 4096


class TerseError(ValueError):
    """Invalid or unsupported TERSE data. Safe for display."""


def compression(prefix: bytes):
    """Identify supported formats by header fields, independent of filename."""
    if prefix.startswith(_FB_RDW):
        prefix = prefix[4:]
    if len(prefix) < _HEADER.size:
        return None
    version, variable, short, flags, ratio, block, long = _HEADER.unpack_from(prefix)
    if version not in (2, 5) or variable > 1:
        return None
    if not (short or long) or long > 65535 or (short and long and short != long):
        return None
    # Limit recognition to sequential data sets with a known DCB.
    if flags not in (0x0c, 0x14, 0x1c) or not 1 <= block <= 32760:
        return None
    return 'PACK' if version == 2 else 'SPACK'


def is_terse(prefix: bytes) -> bool:
    return compression(prefix) is not None


def _codes(source, offset):
    """Read high-nibble-first code pairs. Physical EOF alone is insufficient."""
    carry = b''
    while True:
        data = carry + source.read(49152)
        if len(data) <= len(carry):
            raise TerseError('Missing TERSE end marker or truncated code.')
        stop = len(data) - len(data) % 3
        for pos in range(0, stop, 3):
            mid = data[pos + 1]
            first = (data[pos] << 4) | (mid >> 4)
            second = ((mid & 15) << 8) | data[pos + 2]
            if first:
                yield first
                if second:
                    yield second
                    continue
            end = pos + (3 if first else 2)
            break
        else:
            carry = data[stop:]
            if len(carry) != 2 or carry[0] or carry[1] >> 4:
                offset += stop
                continue
            end = stop + 2

        # AMATERSE fills the last FB 1024 record with arbitrary bytes.
        # A compact transfer can also end exactly at the end marker.
        padding = -(offset + end) % 1024
        trailing = len(data) - end
        while trailing <= padding:
            more = source.read(padding + 1 - trailing)
            if not more:
                break
            trailing += len(more)
        if trailing not in (0, padding):
            raise TerseError('Truncated TERSE padding or unexpected trailing data.')
        return


def _pack(codes):
    # Initial phrases are runs of EBCDIC spaces. The last slot in the
    # recency list is recycled for the previous phrase + next initial.
    parent = [0] * _FIRST + [65] + list(range(_FIRST, _SIZE - 1))
    suffix = [65] * _SIZE
    recent = OrderedDict.fromkeys(range(_FIRST, _SIZE))
    previous = 0
    for code in codes:
        slot, _ = recent.popitem()
        path = []
        start = code
        while start >= _FIRST:
            if start == slot or len(path) >= _SIZE:
                raise TerseError('Invalid TERSE PACK dictionary reference.')
            path.append(start)
            start = parent[start]
        suffix[previous] = start
        yield start
        recent[slot] = None
        recent.move_to_end(slot, last=False)
        for index in path:
            recent.move_to_end(index, last=False)
        for index in reversed(path):
            yield suffix[index]
        parent[slot] = code
        previous = slot


def _spack(codes):
    # A phrase is a pair of earlier codes. Recycle the oldest phrase
    # without incoming references only after using all unused slots.
    pairs = [None] * _SIZE
    refs = [0] * _SIZE
    lengths = [1] * _SIZE
    free = OrderedDict()
    previous = None
    unused = _FIRST
    for code in codes:
        if code >= _FIRST and pairs[code] is None:
            raise TerseError('Undefined TERSE SPACK dictionary reference.')
        if previous is not None:
            if unused < _SIZE:
                index = unused
                unused += 1
            else:
                if not free:
                    raise TerseError('Corrupt TERSE SPACK dictionary.')
                index, _ = free.popitem(last=False)
                for child in pairs[index]:
                    if child >= _FIRST:
                        refs[child] -= 1
                        if not refs[child]:
                            free[child] = None
            if index in (previous, code):
                raise TerseError('Recursive TERSE SPACK dictionary reference.')
            pairs[index] = previous, code
            lengths[index] = lengths[previous] + lengths[code]
            for child in pairs[index]:
                if child >= _FIRST:
                    refs[child] += 1
                    free.pop(child, None)
            free[index] = None

        if lengths[code] > 65535:
            raise TerseError('TERSE SPACK phrase exceeds the supported size.')
        if code < _FIRST:
            yield code
        else:
            stack = [code]
            while stack:
                item = stack.pop()
                if item < _FIRST:
                    yield item
                else:
                    left, right = pairs[item]
                    stack.extend((right, left))
        previous = code


def _chunks(symbols, variable, length):
    buf = bytearray()
    if variable:
        buf.extend(bytes(4))
    for symbol in symbols:
        if symbol == _MARK:
            if not variable:
                raise TerseError('Unexpected variable record mark in fixed-length data.')
            struct.pack_into('>H', buf, 0, len(buf))
            yield buf
            buf = bytearray(4)
        else:
            buf.append(symbol - 1)
            if variable and len(buf) > min(length + 4, 65535):
                raise TerseError('TERSE variable record exceeds the declared length or RDW limit.')
            if not variable and len(buf) == length:
                yield buf
                buf = bytearray()
    if variable and len(buf) > 4:
        struct.pack_into('>H', buf, 0, len(buf))
        yield buf
    elif not variable and buf:
        raise TerseError('Incomplete TERSE fixed-length record.')


class _Reader(io.RawIOBase):
    def __init__(self, chunks):
        self.chunks = chunks
        self.pending = memoryview(b'')

    def readable(self):
        return True

    def readinto(self, buffer):
        if not self.pending:
            self.pending = memoryview(next(self.chunks, b''))
        size = min(len(buffer), len(self.pending))
        buffer[:size] = self.pending[:size]
        self.pending = self.pending[size:]
        return size

    def close(self):
        self.chunks.close()
        super().close()


def _exact(source, count, label='header'):
    parts = bytearray()
    while len(parts) < count:
        part = source.read(count - len(parts))
        if not part:
            raise TerseError(f'Truncated TERSE {label}.')
        parts.extend(part)
    return bytes(parts)


def _fb_records(source):
    """First descriptor already consumed. Strip only complete FB 1024 records."""
    while True:
        yield _exact(source, 1024, 'FB 1024 record')
        first = source.read(1)
        if not first:
            return
        if first + _exact(source, 3, 'transport RDW') != _FB_RDW:
            raise TerseError('Invalid TERSE transport RDW. Expected a whole FB 1024 record.')


def open_terse(source):
    """Return a buffered binary reader. The caller owns the input stream."""
    first = _exact(source, 4)
    if first == _FB_RDW:
        source = io.BufferedReader(_Reader(_fb_records(source)))
        header = _exact(source, _HEADER.size)
    else:
        header = first + _exact(source, _HEADER.size - 4)
    method = compression(header)
    if not method:
        raise TerseError('Invalid TERSE header or unsupported data set. Use sequential PACK or SPACK.')
    variable = header[1] == 1
    fields = _HEADER.unpack(header)
    length = fields[2] or fields[6]
    decode = _pack if method == 'PACK' else _spack
    return io.BufferedReader(_Reader(_chunks(decode(_codes(source, len(header))), variable, length)))
