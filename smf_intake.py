"""Stream verified SMF framing. Consume to EOF before committing any results."""
import argparse
import calendar
import gzip
import hashlib
import tempfile
from contextlib import closing, nullcontext
from copy import copy
from pathlib import Path
import json
import os
import re
import struct
import zipfile
import zlib
from datetime import date, timedelta
from functools import lru_cache

import terse_smf

MAX_EXPANDED = 128 * 1024**3
MAX_DIRECTORY = 1024**2
MAX_ENTRIES = 256
MAX_KEYS = 4096
PROBE = 1024**2
TYPES = (30, 70, 72, 89)
FRAMINGS = ('auto', 'bdw', 'rdw', 'sdw', 'nordw')
WORD = struct.Struct(">H").unpack_from
HEADER = struct.Struct(">BBI4s").unpack_from
HINT = ("Check for missing RDW headers or text conversion. For unsupported packed data, try AMATERSE UNPACK on z/OS. "
        "Download the SMF data set with Zowe --record and select Auto in History, or use z/OS FTP in Binary mode "
        "and verify SITE RDW succeeded on the same control connection as RETR. Binary mode alone does not preserve RDWs.")


class IntakeError(ValueError):
    """Safe diagnostic for display without path or record contents."""


@lru_cache(maxsize=1024)
def _date(packed):
    digits = packed.hex()
    if digits[0] == '0' and digits[-1] == 'f' and digits[1:-1].isdigit():
        year = 1900 + int(digits[1:4])
        day = int(digits[4:7])
        if 1 <= day <= 365 + calendar.isleap(year):
            return (date(year, 1, 1) + timedelta(days=day-1)).isoformat()
    return None


def _header(data, pos=4):
    if len(data) < pos + 14:
        raise IntakeError("Short SMF header.")
    flags, kind, ticks, packed = HEADER(data, pos)
    subtype = None
    if flags & 64 or kind in TYPES:
        if len(data) < pos + 20:
            raise IntakeError("Short SMF subtype header.")
        subtype = WORD(data, pos+18)[0]
    if ticks == 0 and packed == b'\0'*4 and kind in TYPES:
        return kind, subtype, None
    day = _date(packed)
    if not day or ticks >= 8640000:
        raise IntakeError("Invalid SMF date or time.")
    return kind, subtype, (day, ticks)


def _stamp(pair):
    if pair:
        day, ticks = pair
        seconds, fraction = divmod(ticks, 100)
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{day}T{hours:02}:{minutes:02}:{seconds:02}.{fraction:02}"


# Standard timestamp ending in packed F (or a synthetic blank), then EBCDIC SID.
_SID = re.compile(rb'(?=(?:[\x0f\x1f\x2f\x3f\x4f\x5f\x6f\x7f\x8f\x9f]|\x00)'
                  rb'[\xc1-\xc9\xd1-\xd9\xe2-\xe9\xf0-\xf9\x5b\x7b\x7c]'
                  rb'[\x40\xc1-\xc9\xd1-\xd9\xe2-\xe9\xf0-\xf9\x5b\x7b\x7c]{3})')


def candidate_offsets(sample):
    """Hypotheses only. Never synthesize records, boundaries or descriptor bytes."""
    sample = sample[:PROBE]
    offsets = []
    minimum = 0
    for match in _SID.finditer(sample):
        pos = match.start()-9
        if pos < minimum:
            continue
        if pos - (offsets[-1] if offsets else 0) > 65531 or (not offsets and pos):
            break
        try:
            _, subtype, _ = _header(sample, pos)
        except IntakeError:
            continue
        offsets.append(pos)
        minimum = pos + (20 if subtype is not None else 14)
        if len(offsets) == MAX_KEYS:
            break
    return offsets


class _ZipSource:
    """Bound directory reads before ZipFile allocates its in-memory index."""
    def __init__(self, raw):
        self.raw = raw
        self.seek = raw.seek
        self.tell = raw.tell
        self.seekable = raw.seekable
        self.size = os.fstat(raw.fileno()).st_size

    def read(self, n=-1):
        if (self.size-self.tell() if n < 0 else n) > MAX_DIRECTORY:
            raise IntakeError("ZIP directory exceeds 1 MiB. Split the archive.")
        return self.raw.read(n)


class _Bounded:
    """Account for actual bytes once, before probing, across all members."""
    def __init__(self, source, stats, limit):
        self.source, self.stats, self.limit = source, stats, limit
        self.member = stats['members'][-1]

    def read(self, n):
        remaining = self.limit - self.stats['expanded']
        data = self.source.read(min(n, remaining + 1))
        if len(data) > remaining:
            raise IntakeError("Cumulative expanded data limit exceeded. Split the delivery.")
        self.stats['expanded'] += len(data)
        self.member['expanded'] += len(data)
        return data


def _begin(stats, size=None):
    number = len(stats['members']) + 1
    stats.update(member=number, offset=0, unread=size)
    stats['members'].append(dict(member=number, format=None, compression=stats['compression'],
                                 types={}, unknown={}, records=0, offset=0, expanded=0,
                                 complete=False, size=size, unread=size))


def _finish(stats):
    stats['members'][-1].update(complete=True, offset=stats['offset'], unread=0)
    stats['unread'] = 0


def _zip_directory(raw):
    """Check absolute positions before ZipFile can compensate for a prefix."""
    size = os.fstat(raw.fileno()).st_size
    raw.seek(max(0, size - 65557))  # 22-byte end record + maximum comment
    tail = raw.read(65557)
    end = tail.rfind(b'PK\x05\x06')
    if end < 0 or len(tail)-end < 22:
        raise IntakeError("Missing or truncated ZIP end record.")
    disk, start, here, count, length, offset, comment = struct.unpack_from('<4H2IH', tail, end+4)
    if len(tail)-end != 22 + comment:
        raise IntakeError("Invalid ZIP end record, truncated comment or trailing data.")
    boundary = size - 22 - comment
    if boundary >= 20:
        raw.seek(boundary - 20)
        sig, volume, location, disks = struct.unpack('<4sIQI', raw.read(20))
        if sig == b'PK\x06\x07':
            if volume or disks != 1 or location + 56 > boundary - 20:
                raise IntakeError("Invalid or multi-volume ZIP64 locator.")
            raw.seek(location)
            sig, extent, _, _, d, first, n, total, span, base = struct.unpack('<4sQHHII4Q', raw.read(56))
            if (sig != b'PK\x06\x06' or location + extent + 12 != boundary - 20
                    or d or first or n != total or here not in (n, 65535) or count not in (total, 65535)
                    or length not in (span, 0xffffffff) or offset not in (base, 0xffffffff)):
                raise IntakeError("Conflicting ZIP64 directory metadata.")
            here, count, length, offset, boundary = n, total, span, base, location
    if disk or start or here != count or offset + length != boundary:
        raise IntakeError("Conflicting ZIP directory, prepended data or gap. Supply a single archive.")
    if count > MAX_ENTRIES or length > MAX_DIRECTORY:
        raise IntakeError("ZIP directory exceeds 256 entries or 1 MiB. Split the archive.")
    # ZipFile tolerates a truncated final name, extra field or comment.
    raw.seek(offset)
    for _ in range(count):
        head = raw.read(46)
        if len(head) != 46 or not head.startswith(b'PK\x01\x02'):
            raise IntakeError("Invalid ZIP central entry count or signature.")
        name, extra, note, volume = struct.unpack_from('<4H', head, 28)
        if volume or raw.tell() + name + extra + note > boundary:
            raise IntakeError("Invalid ZIP central entry bounds or volume.")
        raw.seek(name + extra + note, 1)
    if raw.tell() != boundary:
        raise IntakeError("ZIP directory count or length mismatch.")
    return offset, count


def _zip_local(raw, entry, boundary):
    """Account for every byte up to the next header, including data descriptors."""
    raw.seek(entry.header_offset)
    sig, flags, method, crc, packed, size, name, extra = struct.unpack('<4s2xHH4xIIIHH', raw.read(30))
    if sig != b'PK\x03\x04' or flags != entry.flag_bits or method != entry.compress_type:
        raise IntakeError("Conflicting ZIP local header.")
    raw.seek(name, 1)
    fields = raw.read(extra)
    wide = 0xffffffff in (size, packed)
    if wide:
        cursor = 0
        while cursor + 4 <= len(fields):
            tag, width = struct.unpack_from('<HH', fields, cursor)
            cursor += 4
            if tag == 1:
                values = fields[cursor:cursor+width]
                if size == 0xffffffff:
                    size, = struct.unpack_from('<Q', values)
                    values = values[8:]
                if packed == 0xffffffff:
                    packed, = struct.unpack_from('<Q', values)
                break
            cursor += width
    expected = entry.CRC, entry.compress_size, entry.file_size
    if any(x != y and not (flags & 8 and x == 0)
           for x, y in zip((crc, packed, size), expected)):
        raise IntakeError("ZIP CRC or size differs between local and central headers.")
    end = raw.tell() + entry.compress_size
    if flags & 8:
        descriptor = struct.pack('<IQQ' if wide else '<III', *expected)
        if boundary - end == len(descriptor) + 4:
            descriptor = b'PK\x07\x08' + descriptor
        raw.seek(end)
        if raw.read(len(descriptor)) != descriptor:
            raise IntakeError("Invalid ZIP data descriptor or CRC.")
        end += len(descriptor)
    if end != boundary:
        raise IntakeError("ZIP member overlap or gap.")


def _members(raw, stats, limit):
    prefix = raw.peek(32)[:32]
    magic = prefix[:4]
    packing = terse_smf.compression(prefix)
    # A BDW followed by an RDW can resemble a TERSE header. Check the
    # complete conventional block before interpreting the wrapper.
    if packing and not any(prefix[2:4]):
        size = WORD(prefix)[0]
        if 9 <= size <= 32767:
            block = raw.peek(size)[:size]
            if len(block) == size and _nested(block):
                packing = None
    if packing:
        if prefix[2:4] in (bytes(2), b'\x01\x00') and len(raw.peek(1281)) >= WORD(prefix)[0]:
            try:
                _header(prefix)
            except IntakeError:
                pass
            else:
                raise IntakeError("Ambiguous raw RDW/SDW and compressed header. Use a framed export.")
        stats['compression'] = packing
        _begin(stats)
        with terse_smf.open_terse(raw) as source:
            yield source
    elif magic == b'\x01\x89\x69\xa5' or (
            len(prefix) >= 12 and prefix[0] in (2, 5, 7, 9) and prefix[1] <= 1
            and (prefix[2] > 3 or prefix[3])):
        raise IntakeError("Unsupported or damaged container. For packed data, external AMATERSE "
                          "UNPACK is required. Write a new data set and transfer with RDWs.")
    elif magic[:3] == b'\x1f\x8b\x08':
        stats['compression'] = 'gzip'
        _begin(stats)
        with gzip.GzipFile(fileobj=raw, mode='rb') as source:
            yield source
    elif magic in (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08'):
        stats['compression'] = 'zip'
        directory, count = _zip_directory(raw)
        with zipfile.ZipFile(_ZipSource(raw)) as archive:
            entries = sorted(archive.infolist(), key=lambda e: e.header_offset)
            if len(entries) != count or archive.start_dir != directory or (entries and entries[0].header_offset):
                raise IntakeError("ZIP directory mismatch or prepended data.")
            stats['member_count'] = sum(not entry.is_dir() for entry in entries)
            if not stats['member_count']:
                raise IntakeError("Empty ZIP. Supply an archive containing SMF files.")
            for index, entry in enumerate(entries):
                boundary = entries[index+1].header_offset if index+1 < count else directory
                if not entry.is_dir():
                    _begin(stats, entry.file_size)
                _zip_local(raw, entry, boundary)
                if entry.file_size > limit - stats['expanded']:
                    raise IntakeError("Cumulative expanded ZIP limit exceeded. Split the delivery.")
                if entry.flag_bits & 1 or entry.compress_type not in (0, 8):
                    raise IntakeError("Use unencrypted stored or deflated ZIP entries.")
                # ZipExtFile otherwise silently truncates to the declared size.
                # Permit a sentinel byte and verify the actual size as well as CRC.
                checked = copy(entry)
                checked.file_size += 1
                with archive.open(checked) as source:
                    if entry.is_dir():
                        if entry.file_size or source.read(1):
                            raise IntakeError("ZIP directory contains unexpected data.")
                    else:
                        yield source
                    if entry.compress_type == zipfile.ZIP_DEFLATED:
                        # ZipExtFile accepts exhausted compressed input as EOF even
                        # without the last DEFLATE block. Neither CRC nor length
                        # catches this. Fail closed if the runtime hides zlib state.
                        decoder = getattr(source, '_decompressor', None)
                        if (not getattr(decoder, 'eof', False) or decoder.unused_data
                                or getattr(source, '_compress_left', None) != 0):
                            raise IntakeError("Incomplete or trailing ZIP DEFLATE data.")
                    if source.tell() != entry.file_size:
                        raise IntakeError("ZIP member length mismatch.")
                if not entry.is_dir():
                    _finish(stats)
        return
    else:
        _begin(stats, os.fstat(raw.fileno()).st_size)
        yield raw
    _finish(stats)


def _nested(frame):
    if len(frame) > 32767 or frame[2]:
        return False
    pos = 4
    while pos < len(frame):
        if pos+4 > len(frame) or frame[pos+2] > 3 or frame[pos+3]:
            return False
        size = WORD(frame, pos)[0]
        if size < 5:
            return False
        pos += size
    return pos == len(frame)


# Offsets include the missing RDW. The type 30 directory also contains
# continuation counters, so it cannot be walked at a constant stride.
_SUBTYPES = {30: (1, 2, 3, 4, 5, 6), 70: (1, 2), 72: (3,), 89: (1, 2), 113: (1, 2)}
_TYPE30 = (*range(24, 104, 8), 112, 120, 128, 140, 152, 164, 176, 184)
# SMF30SOF for versions 1–4. Skip counts for subsequent records.
_TYPE30_DIRECTORIES = {
    192: _TYPE30,
    219: _TYPE30 + (192, 204),
    228: _TYPE30 + (192, 204, 220),
    240: _TYPE30 + (192, 204, 220, 228),  # LE statistics. SMF30LSA at 236 is subsequent.
}


def _stripped_header(prefix):
    if len(prefix) != 14 or not _SID.match(prefix, 9):
        return False
    flags, kind = prefix[:2]
    if kind in (2, 3):
        return not flags & 64
    return kind in _SUBTYPES and (flags & 64 or (kind == 30 and flags == 0))


def _type113_end(payload):
    """IBM SMF113SDL and SOF/IOF/DOF triplets. Return the RDW-inclusive end."""
    if len(payload) < 48 or WORD(payload, 22)[0] != 24:
        raise IntakeError("Invalid type 113 directory. Expected SMF113SDL=24.")
    end = 52
    for pos in (28, 36, 44):
        offset, size, count = struct.unpack_from('>IHH', payload, pos-4)
        if offset != end or not size or count != 1 or offset + size > 65535:
            raise IntakeError(f"Unsupported type 113 section at triplet {pos}.")
        end += size
    return end


class _Probe:
    """Replay a bounded framing probe even on a non-seekable decompressor."""
    def __init__(self, source):
        self.source = source
        self.prefix = b''

    def peek(self, n):
        if n > len(self.prefix):
            self.prefix += self.source.read(n-len(self.prefix))
        return self.prefix[:n]

    def read(self, n):
        if not self.prefix:
            return self.source.read(n)
        head, self.prefix = self.prefix[:n], self.prefix[n:]
        return head if len(head) == n else head + self.source.read(n-len(head))


def _stripped(source):
    # Peek only at offset zero. A framed header at +4 would have to end
    # its packed date inside the EBCDIC SID, which is impossible. Also
    # exclude a competing first segment or conventional nested block.
    prefix = source.peek(14)
    if not _stripped_header(prefix):
        return False
    # Reject a false signature in a legitimate block or spanned record
    # before making any framing decision.
    _, _, ticks, packed = HEADER(prefix)
    if (ticks or any(packed)) and (ticks >= 8640000 or not _date(packed)):
        return False
    size = WORD(prefix)[0]
    if prefix[2:4] == b'\x01\x00':
        raise IntakeError("Ambiguous stripped SMF and SDW framing.")
    if 9 <= size <= 32767 and prefix[2:4] == bytes(2):
        block = source.peek(size)
        if len(block) == size and _nested(block):
            raise IntakeError("Ambiguous stripped SMF and BDW framing.")
    return True


def _inferred_payload(source, prefix, *, strict=False):
    """Read exactly one payload from a 14-byte prefix, never scan for an end."""
    if strict and not _stripped_header(prefix):
        raise IntakeError("Invalid or unsupported stripped SMF header. " + HINT)
    if len(prefix) == 14 and prefix[1] not in (2, 3):
        prefix += source.read(10)
    kind, subtype, _ = _header(prefix, 0)
    if kind in (2, 3) and subtype is None:
        return prefix
    if len(prefix) != 24:
        raise IntakeError("Short self-defining header.")
    if subtype not in _SUBTYPES.get(kind, ()):
        raise IntakeError("Unsupported stripped SMF layout. " + HINT)
    if kind == 113:
        header = prefix + source.read(24)
        size = _type113_end(header) - 52
        tail = source.read(size)
        if len(tail) != size:
            raise IntakeError("Truncated type 113 section.")
        return header + tail
    if kind in (70, 72):
        count = WORD(prefix, 20)[0]
        header_end = 28 + count * 8
        positions = range(28, header_end, 8)
    elif kind == 89:
        declared = int.from_bytes(prefix[20:24], 'big')
        header_end = max(52, 28 + declared)
        positions = (28, 36, 44, 56, 64, 72) if header_end >= 80 else (28, 36, 44)
        if strict and header_end != 80:
            raise IntakeError(f"Unsupported type 89 SMF89SDL={declared}. Expected 52.")
    else:
        # SMF30SOF includes the missing RDW. Auto validates the synthetic
        # zero-offset exception below. Digest-verified restore also allows it.
        header_end = int.from_bytes(prefix[20:24], 'big')
        if header_end == 0 and (not strict or prefix[:10] == b'\x00\x1e' + bytes(8)):
            header_end = 192
        if header_end not in _TYPE30_DIRECTORIES:
            raise IntakeError(f"Unsupported type 30 subsystem offset SMF30SOF={header_end}. "
                              "Expected 192, 219, 228 or 240. Transfer with record descriptors.")
        positions = _TYPE30_DIRECTORIES[header_end]
    if not 2 <= len(positions) <= 128 or header_end > 65535:
        raise IntakeError("Invalid self-defining section length.")
    header = prefix + source.read(header_end-28)
    if len(header) != header_end-4:
        raise IntakeError("Truncated triplet table.")
    spans = []
    for pos in positions:
        offset, size, number = struct.unpack_from('>IHH', header, pos-4)
        if kind == 30 and pos == 220 and number > 1:
            raise IntakeError("Multiple type 30 container sections.")
        # SMF30ALN covers all variable-length accounting fields.
        end = offset + (size if kind == 30 and pos == 64 else size*number)
        if number:
            if not size or offset < header_end or end > 65535:
                raise IntakeError(f"Invalid section dimensions at triplet {pos} "
                                  f"(offset {offset}, length {size}, count {number}).")
            spans.append((offset, end))
    spans.sort()
    if not spans or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        raise IntakeError("Missing or overlapping sections.")
    tail_size = spans[-1][1] - header_end
    tail = source.read(tail_size)
    if len(tail) != tail_size:
        raise IntakeError(f"Truncated section. Expected {tail_size} bytes, received {len(tail)}.")
    if strict:
        product = struct.unpack_from('>IHH', header, positions[0]-4)
        if kind == 30 and product == (0, 0, 0) and prefix[:10] == b'\x00\x1e' + bytes(8):
            # Synthetic interval records omit the product and have alignment gaps.
            if (subtype not in (2, 3) or len(spans) != 2 or WORD(header, 34)[0] != 1
                    or WORD(header, 58)[0] != 1 or any(tail[:spans[0][0]-header_end])
                    or any(tail[spans[0][1]-header_end:spans[1][0]-header_end])):
                raise IntakeError("Invalid type 30 interval sections.")
        elif (product[0] != header_end or product[2] != 1
              or any(a[1] != b[0] for a, b in zip(spans, spans[1:]))):
            raise IntakeError("Missing product or gap between sections.")
    return header + tail


def _segments(source, raw, mode, stats):
    if mode == 'auto':
        source = _Probe(source)
        if _stripped(source):
            mode = 'nordw'
    blocked = None if mode == 'auto' else mode == 'bdw'
    offset = 0
    while True:
        stats['offset'] = offset
        if mode == 'nordw':
            prefix = source.read(14)
            if not prefix:
                if not offset:
                    raise IntakeError("Empty SMF input.")
                return
            try:
                payload = _inferred_payload(source, prefix, strict=True)
            except IntakeError as error:
                if len(prefix) >= 14 and _SID.match(prefix, 9):
                    raise IntakeError(f"No RDW, type {prefix[1]}. {error} "
                                      "Use --restore with trusted --lengths and original RDW --sha256, "
                                      "or obtain a framed export.") from None
                raise
            stats['input_bytes'] = raw.tell()
            yield struct.pack('>Hxx', len(payload)+4) + payload, 'Stripped RDW (inferred)'
            offset += len(payload)
            continue
        desc = source.read(4)
        if not desc:
            if offset == 0:
                raise IntakeError("Empty SMF input.")
            return
        if len(desc) != 4:
            raise IntakeError("Truncated descriptor.")
        size = WORD(desc)[0]
        # A zero first halfword is impossible for RDW, SDW and BDW.
        # Lock the framing per member, never resynchronize after a bad prefix.
        if mode == 'auto' and offset == 0 and size == 0:
            mode = 'zosmf'
        if mode == 'zosmf':
            length = int.from_bytes(desc, 'big')
            if not 1 <= length <= 65531:
                raise IntakeError("Invalid z/OSMF record length or mixed framing.")
            size = length + 4
            desc = struct.pack('>Hxx', size)
        elif size < 5 or desc[2] > 3 or desc[3]:
            raise IntakeError("Invalid descriptor length or flags.")
        frame = desc + source.read(size-4)
        if len(frame) != size:
            raise IntakeError("Truncated record or block.")
        stats['input_bytes'] = raw.tell()
        # A confirmed single RDW may also parse as a block. In a longer
        # stream that interpretation can silently turn a BDW into a fake type.
        if mode in ('rdw', 'sdw') and _nested(frame) and (offset or source.read(1)):
            raise IntakeError("Mixed or ambiguous RDW/BDW framing. Split the input.")
        if mode == 'auto' and not blocked:
            nested = _nested(frame)
            if nested:
                if blocked is False:
                    raise IntakeError("Mixed or ambiguous RDW/BDW framing. Split the input.")
                try:
                    _header(frame)
                except IntakeError:
                    pass
                else:
                    raise IntakeError("Ambiguous RDW/BDW. Specify the confirmed source framing.")
            blocked = nested
        if blocked:
            if size > 32767 or desc[2]:
                raise IntakeError("Invalid or extended BDW. Use conventional blocks.")
            pos = 4
            while pos < size:
                stats['offset'] = offset + pos
                if pos + 4 > size or frame[pos+2] > 3 or frame[pos+3]:
                    raise IntakeError("Invalid segment descriptor inside BDW.")
                length = WORD(frame, pos)[0]
                if length < 5 or pos + length > size:
                    raise IntakeError("Invalid segment length at block boundary.")
                yield frame[pos:pos+length], 'BDW'
                pos += length
        else:
            if mode == 'rdw' and desc[2]:
                raise IntakeError("Segment flag in RDW. Check for SDW framing.")
            yield frame, 'z/OSMF record' if mode == 'zosmf' else 'RDW'
        offset += size


def _records(source, raw, mode, stats):
    pending = None
    for segment, layout in _segments(source, raw, mode, stats):
        flag = segment[2]
        if flag < 2 and pending is not None:
            raise IntakeError("New record before the last segment.")
        if flag == 0:
            yield segment, layout, False
        elif flag == 1:
            origin = stats['offset']
            pending = bytearray(segment)
        else:
            if pending is None:
                raise IntakeError("Continuation without a first segment.")
            if len(pending)+len(segment)-4 > 65535:
                raise IntakeError("Logical record exceeds 65,535 bytes.")
            pending.extend(segment[4:])
            if flag == 2:
                stats['offset'] = origin
                pending[:4] = struct.pack('>Hxx', len(pending))
                yield bytes(pending), layout, True
                pending = None
    if pending is not None:
        stats['offset'] = origin
        raise IntakeError("Incomplete final spanned record.")


_DIRECTORY_VERSIONS = {192: '30 V1', 219: '30 V2', 228: '30 V3', 240: '30 V4'}


def directory_label(row, kind, subtype):
    """Use the same directory recognition for inventory and metric eligibility."""
    if kind in (2, 3):
        return "dump" if subtype is None and len(row) == 18 else None
    if subtype not in _SUBTYPES.get(kind, ()):
        return None
    if kind == 113:
        try:
            if _type113_end(row[4:52]) == len(row):
                return "113 SDL 24"
        except IntakeError:
            pass
        return "113 unknown directory"
    if kind == 30:
        offset = int.from_bytes(row[24:28], 'big')
        label = _DIRECTORY_VERSIONS.get(offset, '30 unknown directory') if offset <= len(row) else '30 unknown directory'
        # The bundled interval and termination fixtures use a zero
        # subsystem triplet. Ending records carry a nonzero header clock.
        if (not offset and row[4] == 0 and subtype in (2, 3, 4, 5)
                and len(row) == 464 and row[24:32] == bytes(8)
                and row[56:62] == bytes.fromhex('000001a4002c')):
            label = '30 synthetic'
    elif kind == 89:
        label = '89 SDL 52' if len(row) >= 80 and row[24:28] == b'\x00\x00\x00\x34' else '89 unknown directory'
    else:
        count = WORD(row, 24)[0] if len(row) >= 28 else 0
        label = (f'{kind} ({count} triplets)' if 2 <= count <= 128 and 28 + 8*count <= len(row)
                 else f'{kind} unknown directory')
    return label


def known_layout(row, kind, subtype):
    label = directory_label(row, kind, subtype)
    return label is not None and not label.endswith('unknown directory')


def _observe(stats, row, kind, subtype, stamp, layout):
    """Count structural observations without collecting identifiers or payloads."""
    quality = stats['quality']
    if layout == 'Stripped RDW (inferred)':
        quality['Inferred boundaries'] = quality.get('Inferred boundaries', 0) + 1
    if not stamp:
        quality['Missing timestamp'] = quality.get('Missing timestamp', 0) + 1
    label = directory_label(row, kind, subtype)
    if label is None or label == 'dump':
        return label is not None
    if label.endswith('unknown directory'):
        quality['Unrecognized directory'] = quality.get('Unrecognized directory', 0) + 1
    versions = stats['versions']
    versions[label] = versions.get(label, 0) + 1
    return not label.endswith('unknown directory')


def stream(path, *, framing='auto', stats=None, expanded_before=0):
    """Yield complete RDWs. A later error invalidates the whole import, including prior members."""
    if framing not in FRAMINGS:
        raise IntakeError("Choose auto, rdw, sdw, bdw or nordw framing.")
    if stats is None:
        stats = {}
    limit = MAX_EXPANDED - expanded_before
    if not 0 <= limit <= MAX_EXPANDED:
        raise IntakeError("Invalid cumulative expansion allowance.")
    counts = {}
    stats.update(complete=False, members=[], member_count=1, unknown={}, unread=None)
    stats.update(format=None, compression='none', records=0, spanned=0, types=counts, versions={}, quality={},
                 bytes=0, start=None, end=None, expanded=0, input_bytes=0, offset=0, member=1)
    first = last = None
    formats = set()
    try:
        with open(path, 'rb', buffering=256*1024) as raw, closing(_members(raw, stats, limit)) as members:
            for source in members:
                member = stats['members'][-1]
                source = _Bounded(source, stats, limit)
                spanned = False
                for row, layout, span in _records(source, raw, framing, stats):
                    kind, subtype, stamp = _header(row)
                    key = str(kind) if subtype is None else f'{kind}-{subtype}'
                    if len(counts) >= MAX_KEYS and key not in counts:
                        raise IntakeError("Over 4,096 SMF type combinations. Split the capture.")
                    counts[key] = counts.get(key, 0) + 1
                    member['types'][key] = member['types'].get(key, 0) + 1
                    member['records'] += 1
                    member['offset'] = stats['offset']
                    if member['size'] is not None:
                        stats['unread'] = member['unread'] = max(0, member['size'] - stats['offset'])
                    if not _observe(stats, row, kind, subtype, stamp, layout):
                        for unknown in (stats['unknown'], member['unknown']):
                            unknown[key] = unknown.get(key, 0) + 1
                    if stamp:
                        if first is None or stamp < first:
                            first = stamp
                        if last is None or stamp > last:
                            last = stamp
                    stats['records'] += 1
                    stats['spanned'] += span
                    stats['bytes'] += len(row)
                    spanned |= span
                    fmt = 'SDW' if layout == 'RDW' and spanned else layout
                    stats['format'] = 'Mixed' if len(formats) > 1 or (formats and fmt not in formats) else fmt
                    member['format'] = fmt
                    yield row
                formats.add(fmt)
            stats['input_bytes'] = os.fstat(raw.fileno()).st_size
        stats['complete'] = True
    except (ValueError, OSError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error,
            struct.error, OverflowError) as error:
        reason = str(error) if isinstance(error, IntakeError) else (
            "Read or archive integrity failure. Check compression, CRC and truncation.")
        if isinstance(error, terse_smf.TerseError):
            reason = f"AMATERSE {stats['compression']}. {error}"
        evidence = ''
        if stats['compression'] == 'none' and not stats['records']:
            try:
                with open(path, 'rb') as probe:
                    candidates = candidate_offsets(probe.read(PROBE))
                if candidates:
                    evidence = (f" Possible stripped RDWs. Found {len(candidates)} plausible SMF "
                                "header(s) in the first MiB. Boundaries uncertain. Use --restore with trusted --lengths and original RDW --sha256. " + HINT)
            except OSError:
                pass
        if stats['members']:
            current = stats['members'][-1]
            current['offset'] = stats['offset']
            if current['size'] is not None:
                stats['unread'] = current['unread'] = max(0, current['size'] - stats['offset'])
        unread = 'unknown' if stats['unread'] is None else f"{stats['unread']} bytes from this offset"
        remainder = stats['member_count'] - stats['member']
        if stats['compression'] in ('PACK', 'SPACK'):
            reason += " External AMATERSE UNPACK required. Use a new destination and transfer with RDWs."
        member = f"ZIP member {stats['member']}, " if stats['compression']=='zip' else ''
        raise IntakeError(f"{member}byte offset {stats['offset']}, {stats['records']} verified "
                          f"records before failure. Unread remainder: {unread}, {remainder} later members. {reason}{evidence}") from None
    finally:
        stats.update(start=_stamp(first), end=_stamp(last))


def restore(path, output, sha256, lengths=None):
    """Publish only when a trusted original digest verifies every reconstructed byte."""
    if not re.fullmatch("[a-fA-F0-9]{64}", sha256):
        raise IntakeError("Supply the original unblocked RDW SHA-256 (64 hex digits).")
    digest = hashlib.sha256()
    count = 0
    with tempfile.TemporaryDirectory(dir=Path(output).parent) as directory:
        staged = Path(directory) / 'staged'
        with open(path, 'rb') as source, staged.open('wb') as target, (
                open(lengths, 'rb') if lengths else nullcontext()) as sizes:
            while True:
                if sizes is None:
                    prefix = source.read(14)
                    if not prefix:
                        break
                    payload = _inferred_payload(source, prefix)
                else:
                    line = sizes.readline(16)
                    if not line:
                        if source.read(1):
                            raise IntakeError("Lengths do not cover the full input.")
                        break
                    if not re.fullmatch(rb'[0-9]{1,5}\r?\n?', line) or not 18 <= int(line) <= 65535:
                        raise IntakeError("Supply one full RDW length (18 to 65535) per line.")
                    payload = source.read(int(line)-4)
                    if len(payload) != int(line)-4:
                        raise IntakeError("Lengths exceed the input.")
                    _header(payload, 0)
                row = struct.pack('>Hxx', len(payload)+4) + payload
                target.write(row)
                digest.update(row)
                count += 1
        if not count or digest.hexdigest() != sha256.lower():
            raise IntakeError("Original SHA-256 mismatch or empty capture. No output published.")
        # Same filesystem, atomic and no replacement even if another process publishes first.
        os.link(staged, output)
    return count


def main():
    parser = argparse.ArgumentParser(description="Inspect or verify stripped binary SMF.")
    parser.add_argument('path')
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument('--inspect', action='store_true', help='Validate through EOF and print a JSON summary.')
    parser.add_argument('--framing', choices=FRAMINGS, help='Override framing for --inspect.')
    operation.add_argument('--candidate-offsets', action='store_true')
    operation.add_argument('--restore', metavar='NEW_FILE')
    parser.add_argument('--sha256', help='Trusted SHA-256 of the original unblocked RDW file')
    parser.add_argument('--lengths', help='One original length including RDW per line. '
                        'Without this file, try supported internal layouts only.')
    args = parser.parse_args()
    try:
        if args.framing and not args.inspect:
            parser.error("--framing requires --inspect.")
        if args.inspect:
            if args.sha256 or args.lengths:
                parser.error("--sha256 and --lengths require --restore.")
            stats = {}
            for _ in stream(args.path, framing=args.framing or 'auto', stats=stats):
                pass
            print(json.dumps(stats, sort_keys=True))
        elif args.restore:
            count = restore(args.path, args.restore, args.sha256 or '', args.lengths)
            print(f"Verified {count} records against original SHA-256.")
        else:
            if args.sha256 or args.lengths:
                parser.error("--sha256 and --lengths require --restore.")
            with open(args.path, 'rb') as source:
                data = source.read(PROBE)
            print(json.dumps(dict(warning="Unverified candidate headers only. Record boundaries unknown.",
                                  inspected_bytes=len(data), candidate_offsets=candidate_offsets(data))))
    except IntakeError as error:
        parser.error(str(error))
    except OSError:
        parser.error("Check input, permissions and space. Output must be new and support hard links.")


if __name__ == '__main__':
    main()
