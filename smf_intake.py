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

MAX_EXPANDED = 128 * 1024**3
MAX_DIRECTORY = 1024**2
MAX_ENTRIES = 256
MAX_KEYS = 4096
PROBE = 1024**2
TYPES = (30, 70, 72, 89)
WORD = struct.Struct(">H").unpack_from
HEADER = struct.Struct(">BBI4s").unpack_from
HINT = ("Check for missing RDW headers or text conversion. For packed input, run AMATERSE UNPACK on z/OS first. "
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


def _members(raw, stats):
    magic = raw.peek(4)[:4]
    if magic[:3] == b'\x1f\x8b\x08':
        stats['compression'] = 'gzip'
        with gzip.GzipFile(fileobj=raw, mode='rb') as source:
            yield source
    elif magic in (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08'):
        stats['compression'] = 'zip'
        with zipfile.ZipFile(_ZipSource(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES:
                raise IntakeError("More than 256 ZIP entries. Split the archive.")
            if sum(e.file_size for e in entries) > MAX_EXPANDED:
                raise IntakeError("Expanded ZIP exceeds 128 GiB. Split the archive.")
            if any(e.is_dir() and e.file_size for e in entries):
                raise IntakeError("ZIP directory contains unexpected data.")
            if len({e.header_offset for e in entries}) != len(entries):
                raise IntakeError("Overlapping ZIP member offsets.")
            files = sorted((e for e in entries if not e.is_dir()), key=lambda e: e.header_offset)
            if not files:
                raise IntakeError("Empty ZIP. Supply an archive containing SMF files.")
            for i, entry in enumerate(files, 1):
                stats.update(member=i, offset=0)
                if entry.flag_bits & 1 or entry.compress_type not in (0, 8):
                    raise IntakeError("Use unencrypted stored or deflated ZIP entries.")
                # ZipExtFile otherwise silently truncates to the declared size.
                # Permit a sentinel byte and verify the actual size as well as CRC.
                checked = copy(entry)
                checked.file_size += 1
                with archive.open(checked) as source:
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
    else:
        yield raw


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
_TYPE30 = (*range(24, 104, 8), 112, 120, 128, 140, 152, 164, 176, 184)
# SMF30SOF for versions 1–3. Skip counts for subsequent records.
_TYPE30_DIRECTORIES = {
    192: _TYPE30,
    219: _TYPE30 + (192, 204),
    228: _TYPE30 + (192, 204, 220),
}


def _stripped_header(prefix):
    if len(prefix) != 14 or not _SID.match(prefix, 9):
        return False
    flags, kind = prefix[:2]
    if kind in (2, 3):
        return not flags & 64
    return kind in TYPES and (flags & 64 or (kind == 30 and flags == 0))


def _stripped(source):
    # Peek only at offset zero. A framed header at +4 would have to end
    # its packed date inside the EBCDIC SID, which is impossible. Also
    # exclude a competing first segment or conventional nested block.
    prefix = source.read(14)
    source.seek(0)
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
        block = source.read(size)
        source.seek(0)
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
    if (kind == 70 and subtype in (1, 2)) or (kind == 72 and subtype == 3):
        count = WORD(prefix, 20)[0]
        header_end = 28 + count * 8
        positions = range(28, header_end, 8)
    elif kind == 89 and subtype in (1, 2):
        header_end = max(52, 28 + int.from_bytes(prefix[20:24], 'big'))
        positions = (28, 36, 44, 56, 64, 72) if header_end >= 80 else (28, 36, 44)
        if strict and header_end != 80:
            raise IntakeError("Unsupported type 89 header length.")
    elif kind == 30 and subtype in (1, 2, 3, 4, 5):
        # SMF30SOF includes the missing RDW. Auto validates the synthetic
        # zero-offset exception below. Digest-verified restore also allows it.
        header_end = int.from_bytes(prefix[20:24], 'big')
        if header_end == 0 and (not strict or prefix[:10] == b'\x00\x1e' + bytes(8)):
            header_end = 192
        if header_end not in _TYPE30_DIRECTORIES:
            raise IntakeError("Unsupported type 30 subsystem offset.")
        positions = _TYPE30_DIRECTORIES[header_end]
    else:
        raise IntakeError("Unsupported stripped SMF layout. " + HINT)
    if len(positions) < 2 or header_end > 65535:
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
                raise IntakeError("Invalid section dimensions.")
            spans.append((offset, end))
    spans.sort()
    if not spans or any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
        raise IntakeError("Missing or overlapping sections.")
    tail_size = spans[-1][1] - header_end
    tail = source.read(tail_size)
    if len(tail) != tail_size:
        raise IntakeError("Truncated section.")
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
    if mode == 'auto' and _stripped(source):
        mode = 'stripped'
    blocked = None if mode == 'auto' else mode == 'bdw'
    offset = 0
    while True:
        stats['offset'] = offset
        if mode == 'stripped':
            prefix = source.read(14)
            if not prefix:
                return
            payload = _inferred_payload(source, prefix, strict=True)
            stats['expanded'] += len(payload)
            if stats['expanded'] > MAX_EXPANDED:
                raise IntakeError("Expanded data exceeds 128 GiB. Split the capture.")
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
        stats['expanded'] += size
        if stats['expanded'] > MAX_EXPANDED:
            raise IntakeError("Expanded data exceeds 128 GiB. Split the capture.")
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


def stream(path, *, framing='auto', stats=None):
    """Yield complete RDWs. A later error invalidates the whole import, including prior members."""
    if framing not in ('auto', 'bdw', 'rdw', 'sdw'):
        raise IntakeError("Choose auto, rdw, sdw or bdw framing.")
    if stats is None:
        stats = {}
    counts = {}
    stats.update(format=None, compression='none', records=0, spanned=0, types=counts,
                 bytes=0, start=None, end=None, expanded=0, input_bytes=0, offset=0, member=1)
    first = last = None
    formats = set()
    try:
        with open(path, 'rb', buffering=256*1024) as raw, closing(_members(raw, stats)) as members:
            for source in members:
                spanned = False
                for row, layout, span in _records(source, raw, framing, stats):
                    kind, subtype, stamp = _header(row)
                    key = str(kind) if subtype is None else f'{kind}-{subtype}'
                    if len(counts) >= MAX_KEYS and key not in counts:
                        raise IntakeError("Over 4,096 SMF type combinations. Split the capture.")
                    counts[key] = counts.get(key, 0) + 1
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
                    yield row
                formats.add(fmt)
            stats['input_bytes'] = os.fstat(raw.fileno()).st_size
    except (ValueError, OSError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error,
            struct.error, OverflowError) as error:
        reason = str(error) if isinstance(error, IntakeError) else (
            "Read or archive integrity failure. Check compression, CRC and truncation.")
        evidence = ''
        if stats['compression'] == 'none' and not stats['records']:
            try:
                with open(path, 'rb') as probe:
                    candidates = candidate_offsets(probe.read(PROBE))
                if candidates:
                    evidence = (f" Possible stripped RDWs. Found {len(candidates)} plausible SMF "
                                "header(s) in the first MiB. Boundaries uncertain, no recovery applied. " + HINT)
            except OSError:
                pass
        member = f"ZIP member {stats['member']}, " if stats['compression']=='zip' else ''
        raise IntakeError(f"{member}byte offset {stats['offset']}, {stats['records']} verified "
                          f"records before failure. {reason}{evidence}") from None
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
    operation.add_argument('--candidate-offsets', action='store_true')
    operation.add_argument('--restore', metavar='NEW_FILE')
    parser.add_argument('--sha256', help='Trusted SHA-256 of the original unblocked RDW file')
    parser.add_argument('--lengths', help='One original length including RDW per line. '
                        'Without this file, try supported internal layouts only.')
    args = parser.parse_args()
    try:
        if args.restore:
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
