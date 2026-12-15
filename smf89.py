"""Extract product registration evidence from unblocked RDW z/OS SMF 89-1 records."""
import argparse
import calendar
import csv
import math
import os
import struct
import tempfile
import smf_encoding
from datetime import datetime, timedelta
from pathlib import Path

from smf70 import iter_records, RecordError

COLUMNS = ("sid", "system", "usage_start_local", "usage_end_local", "recording_start_local",
           "recording_end_local", "evidence", "owner", "name", "version", "qualifier",
           "product_id", "tcb_seconds", "srb_seconds", "usage_flags_hex")


def text_field(data):
    return smf_encoding.decode(data).rstrip(" \x00")


def local_stamp(section, offset):
    clock = int.from_bytes(section[offset:offset + 4], "big")
    packed = section[offset + 4:offset + 8].hex()
    if packed[0] != "0" or packed[-1] != "f" or not packed[:-1].isdigit():
        raise RecordError("invalid SMF 89 packed date")
    year = 1900 + int(packed[1:4])
    day = int(packed[4:7])
    if not 1 <= day <= 365 + calendar.isleap(year) or clock >= 8640000:
        raise RecordError("invalid SMF 89 local date/time")
    return (datetime(year, 1, 1) + timedelta(days=day - 1, milliseconds=10 * clock)).isoformat()


def cpu_seconds(data):
    # IBM long hexadecimal floating point: biased base-16 exponent and 56-bit fraction.
    word = int.from_bytes(data, "big")
    mantissa = word & ((1 << 56) - 1)
    if mantissa and word >> 63:
        raise RecordError("negative SMF 89 CPU time")
    exponent = ((word >> 56) & 127) - 64
    return math.ldexp(mantissa, 4 * exponent - 56) / 100


def rows(record):
    if len(record) < 6 or int.from_bytes(record[:2], "big") != len(record) or record[2:4] != bytes(2):
        raise RecordError("invalid unblocked RDW")
    if record[5] != 89:
        return
    if len(record) < 24:
        raise RecordError("truncated type 89 header")
    if record[22:24] != b"\x00\x01":
        return
    if len(record) < 52:
        raise RecordError("truncated SMF 89-1 triplets")
    declared = int.from_bytes(record[24:28], "big")
    if declared < 24 or 24 + declared > len(record):
        raise RecordError("invalid self-defining section length")
    product, system, usage = (struct.unpack_from(">IHH", record, pos) for pos in (28, 36, 44))
    spans = []
    for (offset, size, count), minimum in zip((product, system, usage), (36, 24, 72)):
        if count:
            end = offset + size * count
            if offset < max(52, 24 + declared) or size < minimum or end > len(record):
                raise RecordError("SMF 89-1 section lies outside record or is too short")
            spans.append((offset, end))
    if product[2] != 1 or system[2] != 1:
        raise RecordError("expected one record product section and one system identification section")
    spans.sort()
    if any(left[1] > right[0] for left, right in zip(spans, spans[1:])):
        raise RecordError("overlapping SMF 89-1 sections")
    p, s = product[0], system[0]
    prefix = (text_field(record[14:18]), text_field(record[s:s + 8]), local_stamp(record, s + 8),
              local_stamp(record, s + 16), local_stamp(record, p + 20), local_stamp(record, p + 28))
    offset, size, count = usage
    if not count:
        yield prefix + ("no_registration",) + ("",) * 8
    for i in range(count):
        pos = offset + i * size
        entry = record[pos:pos + size]
        identifiers = tuple(text_field(entry[a:b]) for a, b in ((0, 16), (16, 32), (32, 40), (40, 48), (48, 56)))
        yield prefix + ("registered",) + identifiers + (
            cpu_seconds(entry[56:64]), cpu_seconds(entry[64:72]), entry[72:73].hex())


def extract(inputs, output):
    destination = Path(output).resolve()
    if any(Path(path).resolve() == destination for path in inputs):
        raise RecordError("output must differ from inputs")
    temp = None
    count = 0
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                         dir=destination.parent, delete=False) as handle:
            temp = handle.name
            writer = csv.writer(handle)
            writer.writerow(COLUMNS)
            for path in inputs:
                with open(path, "rb") as stream:
                    offset = 0
                    try:
                        for record in iter_records(stream):
                            for row in rows(record):
                                writer.writerow(row)
                                count += 1
                            offset += len(record)
                    except RecordError as exc:
                        raise RecordError(f"{path}, byte {offset}: {exc}") from exc
            if not count:
                raise RecordError("no SMF 89-1 usage records found")
        os.replace(temp, destination)
        temp = None
    finally:
        if temp:
            os.unlink(temp)
    return count


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", nargs="+")
    cli.add_argument("output", help="product registration evidence CSV")
    args = cli.parse_args()
    try:
        extract(args.input, args.output)
    except (RecordError, OSError) as exc:
        cli.exit(2, f"{cli.prog}: {exc}\n")


if __name__ == "__main__":
    main()
