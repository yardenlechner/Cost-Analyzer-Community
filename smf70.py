"""Read IBM RMF 70-1 unblocked RDW streams. Python 3.9+, standard library.

IBM z/OS SMF reference, record type 70: the header/self-defining section,
RMF product section, CPU control section, and PR/SM partition data section.
https://www.ibm.com/docs/en/zos/3.1.0?topic=records-record-type-70-x46-rmf-processor-activity
https://www.ibm.com/docs/en/zos/3.2.0?topic=mapping-rmf-product-section

iter_samples assembles RMF 70-1 pieces within a single input. Supply binary transfers
with RDWs retained and block descriptors removed. Does not reassemble VBS
or GRBSMFR zero-length RDWs. Local interval starts have no UTC offset in the CSV; retain separate files across
ambiguous clock changes unless explicitly normalized. CLI emits raw LAC;
WLA is informational, not a group or individual capping implementation.
"""
import argparse
import calendar
import csv
from io import BufferedReader, FileIO, StringIO
import os
import struct
import tempfile
import smf_encoding
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


@dataclass(frozen=True)
class Sample:
    sid: str
    cpc: str
    lpar: str
    start: datetime
    duration: timedelta
    r4ha: int
    available_msu: int


def matches_nominal_seconds(measured, nominal):
    # RMF interval starts have whole-second precision; durations retain milliseconds.
    # Used only for samples starting on a known fixed measurement grid.
    return abs(measured - nominal) < 1


class RecordError(ValueError):
    pass


def _packed(data, field):
    digits = data.hex()
    if digits[-1] != 'f' or not digits[:-1].isdigit():
        raise RecordError(f'invalid packed decimal in {field}')
    return digits[:-1]


def _timing(product):
    date = _packed(product[14:18], 'SMF70DAT')
    clock = _packed(product[10:14], 'SMF70IST')
    length = _packed(product[18:22], 'SMF70INT')
    year = 1900 + int(date[1:4])
    day = int(date[4:])
    if date[0] != '0' or clock[0] != '0' or not 1 <= day <= 365 + calendar.isleap(year):
        raise RecordError('invalid RMF date/time')
    try:
        start = datetime(year, 1, 1, int(clock[1:3]), int(clock[3:5]), int(clock[5:])) + timedelta(days=day - 1)
    except ValueError as exc:
        raise RecordError('invalid RMF measurement clock') from exc
    seconds = int(length[2:4])
    duration = timedelta(minutes=int(length[:2]), seconds=seconds, milliseconds=int(length[4:]))
    if not duration or seconds >= 60:
        raise RecordError('invalid RMF interval duration')
    return start, duration


def _text(data):
    value = smf_encoding.decode(data).strip(' ')
    return value if value.isprintable() else ''


def _sections(record):
    count = int.from_bytes(record[24:26], 'big')
    header_end = 28 + 8 * count
    if count < 2 or header_end > len(record):
        raise RecordError('invalid SMF70TRN or truncated triplet table')
    sections, spans = [], []
    for pos in range(28, header_end, 8):
        offset, size, n = struct.unpack_from('>IHH', record, pos)
        end = offset + size * n
        if n:
            if not size or offset < header_end or end > len(record):
                raise RecordError(f'invalid section dimensions at header offset {pos}')
            spans.append((offset, end))
        sections.append((offset, size, n))
    spans.sort()
    if any(first[1] > second[0] for first, second in zip(spans, spans[1:])):
        raise RecordError('overlapping SMF sections')
    return sections


def _single(record, triplet, minimum, description):
    offset, size, n = triplet
    if n != 1 or size < minimum:
        raise RecordError(f'missing, repeated or short {description}')
    return record[offset:offset + size]


def _machine(cpu):
    if len(cpu) < 94:
        return ''
    plant, serial = _text(cpu[74:78]), _text(cpu[78:94])
    if not plant.isalnum() or not serial.isalnum() or not serial.strip('0') or cpu[:2] == b'\x00\x00':
        return ''
    return f'{cpu[:2].hex().upper()}-{plant}-{serial}'


def parse_record(record, mapping=None):
    """Return Sample or None for a different type/subtype; mapping maps SID -> (CPC,LPAR).

    Supply mapping per input identity domain (SIDs are not globally unique).
    When supplied it is authoritative, must cover all selected records and
    may provide site aliases. Without mapping, the writer partition number
    and unique CPC configuration identity must both be present.
    """
    return _parse_record(record, mapping, None)


def _parse_record(record, mapping, assembler):
    if len(record) < 6 or int.from_bytes(record[:2], 'big') != len(record):
        raise RecordError('invalid RDW length')
    if record[2:4] != b'\x00\x00':
        raise RecordError('segmented input is unsupported')
    if record[5] != 70:
        return None
    if len(record) < 24:
        raise RecordError('truncated type 70 header')
    if record[22:24] != b'\x00\x01':
        return None
    if len(record) < 44 or _text(record[18:22]) != 'RMF':
        raise RecordError('expected an IBM RMF 70-1 header')
    sections = _sections(record)
    product = _single(record, sections[0], 76, 'RMF product section')
    if int.from_bytes(product[74:76], 'big'):
        if assembler is None:
            raise RecordError('split RMF record requires reassembly')
        return assembler._piece(record, sections, product)
    cpu = _single(record, sections[1], 40, 'CPU control section')
    parts = _partitions(record, sections[4], product[50]) if mapping is None and len(sections) > 4 else []
    return _sample(_text(record[14:18]), product, cpu, parts, mapping)


def _partitions(record, triplet, writer):
    offset, size, n = triplet
    if n and size < 9:
        raise RecordError('PR/SM partition section is too short')
    parts = []
    for i in range(n):
        p = offset + i * size
        if record[p + 8] == writer:
            name = _text(record[p:p + 8])
            if name and name != 'PHYSICAL':
                parts.append(name)
    return parts


def _sample(sid, product, cpu, parts, mapping):
    if not cpu[5] & 0x10:
        raise RecordError('unsupported legacy SMF70LAC semantics (SMF70STF bit 3 is off)')
    start, duration = _timing(product)
    if mapping is not None:
        if sid not in mapping:
            raise RecordError(f'no supplied identity mapping for SID {sid!r}')
        cpc, lpar = mapping[sid]
    else:
        cpc = _machine(cpu)
        if not cpc or len(parts) != 1:
            raise RecordError(f'cannot identify CPC and writer LPAR uniquely for SID {sid!r}; supply --map')
        lpar = parts[0]
    return Sample(sid, cpc, lpar, start, duration, int.from_bytes(cpu[36:40], 'big'), int.from_bytes(cpu[32:36], 'big'))


def _reassembly(product, sections):
    offset, length, flag = struct.unpack_from('>IHH', product, 68)
    if flag != 1 or offset < 76 or length < 16 or offset + length > len(product):
        raise RecordError('invalid split RMF reassembly area')
    total, seq, first, stride, count = struct.unpack_from('>HHIHH', product, offset)
    if (total < 2 or not 1 <= seq <= total or first < 16 or stride < 4
            or count != len(sections) or first + count * stride > length):
        raise RecordError('invalid split RMF reassembly header')
    blocks = []
    for i, (_, size, n) in enumerate(sections):
        original, pos = struct.unpack_from('>HH', product, offset + first + i * stride)
        # SMF70RPP zero means this copy does not contribute to the logical record.
        if pos and (not n or pos + n - 1 > original):
            raise RecordError('invalid split RMF section position')
        blocks.append((original, pos))
    return total, seq, offset, blocks


class SampleAssembler:
    """Decode one stream. Only complete groups yield a sample."""

    def __init__(self, mapping=None):
        self.mapping = mapping
        self._groups = {}
        self._bytes = 0

    def feed(self, record):
        return _parse_record(record, self.mapping, self)

    def pending_records(self):
        for group in self._groups.values():
            yield from group.values()

    def finish(self):
        """Discard dangling groups and return their physical record count."""
        count = sum(map(len, self._groups.values()))
        self._groups.clear()
        self._bytes = 0
        return count

    def _piece(self, record, sections, product):
        total, seq, offset, blocks = _reassembly(product, sections)
        _timing(product)
        key = bytes(record[14:18]), bytes(product[:offset])
        group = self._groups.setdefault(key, {})
        if seq in group:
            raise RecordError('duplicate split RMF sequence number')
        self._bytes += len(record)
        if self._bytes > 64 * 1024 * 1024:
            raise RecordError('unresolved split RMF records exceed 64 MiB')
        group[seq] = bytes(record)
        if len(group) < total:
            return None
        del self._groups[key]
        self._bytes -= sum(map(len, group.values()))

        # Check the original section ranges without constructing an oversized RDW.
        ranges = [[] for _ in sections]
        counts = [original for original, _ in blocks]
        repeated = {}
        cpu, parts = None, []
        for piece in group.values():
            table = _sections(piece)
            info = _single(piece, table[0], 76, 'RMF product section')
            expected, _, _, entries = _reassembly(info, table)
            if expected != total or counts != [original for original, _ in entries]:
                raise RecordError('inconsistent split RMF group')
            for i, (_, pos) in enumerate(entries):
                if not pos:
                    continue
                start, size, n = table[i]
                # RMF may repeat complete sections (including CPU control)
                # while splitting other section arrays. Product equality is
                # already enforced by the key up to the reassembly area.
                if n == counts[i]:
                    payload = info[:offset] if i == 0 else piece[start:start + size * n]
                    if i in repeated:
                        if repeated[i] != payload:
                            raise RecordError('conflicting repeated split RMF section')
                        continue
                    repeated[i] = payload
                ranges[i].append((pos, size, n))
                if i == 1:
                    cpu = _single(piece, table[i], 40, 'CPU control section')
                elif i == 4 and self.mapping is None:
                    parts.extend(_partitions(piece, table[i], product[50]))
        for original, spans in zip(counts, ranges):
            next_pos = 1
            for pos, size, n in sorted(spans):
                if pos != next_pos or size != spans[0][1]:
                    raise RecordError('overlapping, missing or inconsistent split RMF sections')
                next_pos += n
            if next_pos != original + 1:
                raise RecordError('missing split RMF sections')
        if counts[1] != 1 or cpu is None:
            raise RecordError('missing or repeated split RMF CPU control section')
        return _sample(_text(key[0]), product, cpu, parts, self.mapping)


class _MeteredCapture(FileIO):
    """Count physical reads below the buffer without seeking or polling per record."""

    def __init__(self, path, on_read):
        super().__init__(path, "rb")
        self.on_read = on_read

    def readinto(self, buffer):
        size = super().readinto(buffer)
        if size:
            self.on_read(size)
        return size


def open_capture(path, on_read=None):
    """Buffer sequential reads to amortize synchronous browser File slices."""
    if on_read is not None:
        return BufferedReader(_MeteredCapture(path, on_read), buffer_size=1_000_000)
    return Path(path).open("rb", buffering=1_000_000)


def iter_records(stream):
    """Yield whole RDW-framed SMF records, including the four-byte RDW."""
    offset = 0
    while True:
        head = stream.read(4)
        if not head:
            return
        size = int.from_bytes(head[:2], 'big')
        if len(head) != 4 or size < 6 or head[2:4] != bytes(2):
            raise RecordError(f'offset {offset}: invalid, segmented or truncated RDW')
        body = stream.read(size - 4)
        if len(body) != size - 4:
            raise RecordError(f'offset {offset}: truncated record body')
        yield head + body
        offset += size


def iter_samples(stream, mapping=None):
    """Yield 70-1 samples from a binary stream with errors localized by offset."""
    offset = 0
    assembler = SampleAssembler(mapping)
    for record in iter_records(stream):
        try:
            sample = assembler.feed(record)
        except RecordError as exc:
            raise RecordError(f'offset {offset}: {exc}') from exc
        if sample is not None:
            yield sample
        offset += len(record)
    pending = assembler.finish()
    if pending:
        raise RecordError(f'offset {offset}: incomplete split RMF group ({pending} unresolved pieces)')


def _read_mapping(handle):
    result = {}
    rows = csv.DictReader(handle)
    if rows.fieldnames != ['sid', 'cpc', 'lpar']:
        raise RecordError('mapping CSV header must be sid,cpc,lpar')
    for row in rows:
        if None in row or not all(row.values()):
            raise RecordError(f'incomplete mapping row {rows.line_num}')
        sid, cpc, lpar = (row[key].strip() for key in rows.fieldnames)
        if not sid or not cpc or not lpar or sid in result:
            raise RecordError(f'empty or duplicate SID mapping on row {rows.line_num}')
        result[sid] = cpc, lpar
    return result


def read_mapping(path):
    with open(path, newline='', encoding='utf-8-sig') as handle:
        return _read_mapping(handle)


def read_mapping_bytes(data):
    with StringIO(data.decode("utf-8-sig"), newline="") as handle:
        return _read_mapping(handle)


def convert(inputs, output, mapping=None):
    """Atomically replace output after all inputs were decoded successfully."""
    destination = Path(output).resolve()
    if destination in [Path(path).resolve() for path in inputs]:
        raise RecordError('output must differ from the input files')
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', newline='', encoding='utf-8', dir=destination.parent, delete=False) as out:
            tmp = out.name
            writer = csv.writer(out)
            writer.writerow(['cpc', 'lpar', 'timestamp', 'r4ha', 'duration_seconds'])
            count = 0
            for path in inputs:
                with open(path, 'rb') as stream:
                    try:
                        for item in iter_samples(stream, mapping):
                            writer.writerow((item.cpc, item.lpar, item.start.isoformat(), item.r4ha,
                                             item.duration.total_seconds()))
                            count += 1
                    except RecordError as exc:
                        raise RecordError(f'{path}: {exc}') from exc
            if not count:
                raise RecordError('no supported IBM RMF 70-1 records found')
        os.replace(tmp, destination)
        tmp = None
        return count
    finally:
        if tmp:
            os.unlink(tmp)


def main():
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument('input', nargs='+', help='one or more binary RDW inputs')
    cli.add_argument('output', help='interval CSV')
    cli.add_argument('--map', help='authoritative sid,cpc,lpar CSV for this input domain')
    args = cli.parse_args()
    try:
        if args.map and Path(args.output).resolve() == Path(args.map).resolve():
            raise RecordError('output must differ from the mapping file')
        mapping = read_mapping(args.map) if args.map else None
        convert(args.input, args.output, mapping)
    except (OSError, ValueError, csv.Error) as exc:
        cli.exit(2, f'{cli.prog}: {exc}\n')


if __name__ == '__main__':
    main()
