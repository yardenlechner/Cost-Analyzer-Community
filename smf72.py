"""Decode unsegmented z/OS RMF SMF 72-3 interval counters. See SMF72.md."""
import argparse
import calendar
import csv
import math
import os
import struct
import sys
import tempfile
import smf_encoding
from datetime import datetime, timedelta
from pathlib import Path

COLUMNS = ("sysplex", "system", "sid", "interval_start_local", "duration_ms",
           "policy", "workload", "class_type", "class_name", "period", "importance",
           "activity_available", "policy_available", "tcb_su", "srb_su",
           "ziip_su", "zaap_su")


def hfp64(data):
    """IBM 64-bit hexadecimal floating point (7-bit excess-64 exponent)."""
    value = int.from_bytes(data, "big")
    magnitude = math.ldexp(value & ((1 << 56) - 1), 4 * (((value >> 56) & 127) - 64) - 56)
    if value >> 63 and magnitude:
        raise ValueError("negative service-unit counter")
    return magnitude


def name(data):
    return smf_encoding.decode(data).rstrip(" \x00")


def packed(data):
    digits = data.hex()
    if digits[-1] != "f" or not digits[:-1].isdigit():
        raise ValueError("invalid unsigned packed RMF timestamp or duration")
    return digits[:-1]


def timestamp(product):
    d, t, span = (packed(product[n:n + 4]) for n in (14, 10, 18))
    year = 1900 + int(d[1:4])
    day = int(d[4:])
    if d[0] != "0" or t[0] != "0" or not 1 <= day <= 365 + calendar.isleap(year):
        raise ValueError("invalid RMF date/time")
    start = datetime(year, 1, 1, int(t[1:3]), int(t[3:5]), int(t[5:])) + timedelta(days=day - 1)
    duration = (int(span[:2]) * 60 + int(span[2:4])) * 1000 + int(span[4:])
    if int(span[2:4]) >= 60 or not duration:
        raise ValueError("invalid RMF interval duration")
    return start.isoformat(), duration


def parse_record(record, *, include_goal_flags=False):
    """Return CSV rows for one logical record including RDW. Ignore unrelated types."""
    if len(record) < 6 or int.from_bytes(record[:2], "big") != len(record):
        raise ValueError("invalid RDW record length")
    if record[2:4] != bytes(2):
        raise ValueError("segmented records require reassembly")
    if record[5] != 72:
        return []
    if len(record) < 24:
        raise ValueError("incomplete type 72 header")
    if record[22:24] != b"\x00\x03":
        return []
    if len(record) < 68:
        raise ValueError("incomplete type 72-3 triplets")
    count = int.from_bytes(record[24:26], "big")
    header_end = 28 + 8 * count
    if count < 5 or header_end > len(record):
        raise ValueError("invalid triplet directory")
    sections = []
    for i in range(count):
        offset, size, number = struct.unpack_from(">IHH", record, 28 + i * 8)
        if number and (not size or offset < header_end or offset + size * number > len(record)):
            raise ValueError("invalid section offset, length or repetition count")
        sections.append((offset, size, number))
    ranges = sorted((o, o + s * n) for o, s, n in sections if n)
    if any(end > start for (_, end), (start, _) in zip(ranges, ranges[1:])):
        raise ValueError("overlapping sections")

    def section(index, minimum):
        offset, size, number = sections[index]
        if number != 1 or size < minimum:
            raise ValueError("missing, repeated or undersized required section")
        return record[offset:offset + size]

    product = section(0, 104)
    if product[74:76] != bytes(2):
        raise ValueError("RMF broken logical records require reassembly")
    control = section(1, 128)
    start, duration = timestamp(product)
    flags = control[0]
    kind = "tenant_report" if control[1] & 4 else ("report" if flags & 128 else "service")
    activity = not bool(flags & 64)
    policy = not bool(flags & 32)
    common = dict(sysplex=name(product[88:96]), system=name(product[96:104]),
                  sid=name(record[14:18]), interval_start_local=start, duration_ms=duration,
                  workload=name(control[80:88]), policy=name(control[4:12]),
                  class_type=kind, class_name=name(control[120:128]),
                  activity_available=activity, policy_available=policy)
    offset, size, number = sections[4]
    if not number or size < 64:
        raise ValueError("missing or undersized period section")
    rows = []
    for i in range(number):
        period = record[offset + i * size:offset + (i + 1) * size]
        row = dict(common, period=period[8], importance=int.from_bytes(period[18:20], "big") if policy else None)
        if include_goal_flags:
            row["goal_flags"] = period[10] if policy else None  # R723CRGF; not part of the legacy workload CSV.
        actuals = activity and (kind != "tenant_report" or bool(period[7] & 0x80))  # R723CRCA
        for label, field in (("tcb_su", 32), ("srb_su", 56), ("ziip_su", 544), ("zaap_su", 560)):
            try:
                row[label] = hfp64(period[field:field + 8]) if actuals and field + 8 <= size else None
            except ValueError:
                if kind != "tenant_report":
                    raise
                # Optional tenant actuals can be unusable without invalidating the independent service capture.
                row[label] = None
        rows.append(row)
    return rows


def convert(source, destination):
    from smf70 import iter_records
    count = 0
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=destination.parent,
                                     delete=False) as out:
        temp = Path(out.name)
    try:
        with source.open("rb") as stream, temp.open("w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, COLUMNS)
            writer.writeheader()
            for idx, record in enumerate(iter_records(stream), 1):
                try:
                    rows = parse_record(record)
                except ValueError as error:
                    raise ValueError(f"record {idx}: {error}") from error
                writer.writerows(rows)
                count += len(rows)
            if not count:
                raise ValueError("no SMF 72-3 class periods found")
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)
    return count


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    try:
        if args.input.resolve() == args.output.resolve():
            raise ValueError("input and output paths must differ")
        print(f"{convert(args.input, args.output)} class periods", file=sys.stderr)
    except (ValueError, OSError) as error:
        cli.exit(1, f"{error}\n")
