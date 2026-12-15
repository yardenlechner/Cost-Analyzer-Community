"""Extract CPU accounting fields from unblocked RDW SMF 30-2/3 records."""
import argparse
import calendar
import csv
import os
import struct
import tempfile
import smf_encoding
from datetime import datetime, timedelta
from pathlib import Path

FIELDS = ("sid", "subtype", "job", "jes_id", "step", "step_number",
          "interval_start_local", "interval_start_tod_hex", "interval_end_tod_hex",
          "step_cpu_seconds", "step_srb_seconds", "timer_flags_hex", "reader_start_local")
WORKLOAD_WRITER_FIELDS = ("native_system", "native_sysplex", "native_writer_status")


def number(data):
    return int.from_bytes(data, "big")


def text(data):
    return smf_encoding.decode(data).rstrip(" \x00")


def section(record, pos, minimum):
    offset, size, count = struct.unpack_from(">IHH", record, pos)
    if count != 1 or size < minimum or offset < 64 or offset + size > len(record):
        raise ValueError(f"missing or invalid section at triplet {pos}")
    return offset, offset + size


def stamp(date_bytes, time_bytes):
    digits = date_bytes.hex()
    ticks = number(time_bytes)
    if digits[0] != "0" or digits[-1] != "f" or not digits[:-1].isdigit():
        raise ValueError("invalid SMF date")
    year = 1900 + int(digits[1:4])
    day = int(digits[4:7])
    if not 1 <= day <= 365 + calendar.isleap(year) or ticks >= 8640000:
        raise ValueError("invalid SMF date or clock")
    return (datetime(year, 1, 1) + timedelta(days=day - 1, milliseconds=ticks * 10)).isoformat()


def reader_stamp(ident):
    # Optional run identity. Some work units do not provide a JES reader date.
    try:
        return stamp(ident[68:72], ident[64:68])
    except ValueError:
        return None


def workload_writer_evidence(record):
    """Optional SMF30SYN/SYP identity, kept out of the public legacy jobs CSV."""
    offset, width, count = struct.unpack_from(">IHH", record, 24)
    if not (offset or width or count):
        return "", "", "not_recorded"
    if count == 0:
        # A product can describe a section size without supplying an instance.
        return "", "", "not_recorded"
    if count != 1 or offset < 64 or width < 38 or offset + width > len(record):
        return "", "", "malformed"
    identity = section(record, 32, 164)
    processor = section(record, 56, 44)
    if any(max(offset, left) < min(offset + width, right) for left, right in (identity, processor)):
        return "", "", "malformed"
    system = text(record[offset+22:offset+30]).lstrip(" \x00")
    sysplex = text(record[offset+30:offset+38]).lstrip(" \x00")
    return system, sysplex, "recorded" if system or sysplex else "not_recorded"


def native_writer_issue(writer, native_writers):
    if any(state == "malformed" for _, _, state in native_writers):
        return "invalid_smf30_subsystem"
    if any((system and system != writer["system"]) or (sysplex and sysplex != writer["sysplex"])
           for system, sysplex, _ in native_writers):
        return "writer_subsystem_mismatch"
    return None


def seconds(counter):
    value = number(counter)
    return f"{value // 100}.{value % 100:02d}"


def parse_record(record):
    if len(record) < 6 or number(record[:2]) != len(record) or record[2:4] != bytes(2):
        raise ValueError("invalid length or segmented RDW")
    if record[5] != 30:
        return None
    if len(record) < 24:
        raise ValueError("truncated type 30 header")
    subtype = number(record[22:24])
    if subtype not in (2, 3):
        return None
    if len(record) < 64:
        raise ValueError("truncated type 30 triplets")
    # Identification is repeated on continuation records. Only a record
    # containing processor accounting can contribute its counters.
    if number(record[62:64]) == 0:
        return None
    i, j = section(record, 32, 164)
    a, b = section(record, 56, 44)
    if max(i, a) < min(j, b):
        raise ValueError("overlapping identification and processor sections")
    ident, cpu = record[i:j], record[a:b]
    start, end = ident[148:156], ident[156:164]
    if not any(start) or end < start:
        raise ValueError("invalid interval TOD fields")
    flags = number(cpu[2:4])
    active = bool(flags & 0x8000)
    return dict(sid=text(record[14:18]), subtype=subtype, job=text(ident[:8]),
                jes_id=text(ident[32:40]), step=text(ident[16:24]), step_number=number(ident[40:42]),
                interval_start_local=stamp(cpu[40:44], cpu[36:40]), interval_start_tod_hex=start.hex(),
                reader_start_local=reader_stamp(ident),
                interval_end_tod_hex=end.hex(), timer_flags_hex=f"{flags:04x}",
                step_cpu_seconds=None if active and flags & 0x4000 else seconds(cpu[4:8]),
                step_srb_seconds=None if active and flags & 0x2000 else seconds(cpu[8:12]))


def convert(inputs, output):
    destination = Path(output).resolve()
    if any(Path(value).resolve() == destination for value in inputs):
        raise ValueError("output collides with input")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=destination.parent, delete=False) as out:
            temp = out.name
            rows = csv.DictWriter(out, fieldnames=FIELDS)
            rows.writeheader()
            count = 0
            for source in inputs:
                with open(source, "rb") as stream:
                    pos = 0
                    while True:
                        header = stream.read(4)
                        if not header:
                            break
                        length = number(header[:2])
                        if len(header) != 4 or length < 6:
                            raise ValueError(f"{source} at byte {pos}: invalid RDW")
                        try:
                            row = parse_record(header + stream.read(length - 4))
                        except ValueError as exc:
                            raise ValueError(f"{source} at byte {pos}: {exc}") from exc
                        if row is not None:
                            rows.writerow(row)
                            count += 1
                        pos += length
            if not count:
                raise ValueError("no supported SMF 30-2/3 processor accounting sections found")
        os.replace(temp, destination)
        temp = None
        return count
    finally:
        if temp:
            os.unlink(temp)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="+")
    parser.add_argument("output")
    args = parser.parse_args()
    try:
        print(f"{convert(args.input, args.output)} interval records extracted")
    except (ValueError, OSError) as err:
        parser.exit(2, f"{parser.prog}: {err}\n")
