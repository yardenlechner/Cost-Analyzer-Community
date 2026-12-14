"""Build a reproducible SMF 70-1/72-3 capture with known and unknown WLM importance."""
import argparse
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from smf70 import iter_records
from test_workload_breakdowns import GP, class_record


def with_goals(record, *definition):
    row = bytearray(record)
    start, width, count = struct.unpack_from('>IHH', row, 60)
    if len(definition) != count:
        raise ValueError('each service period needs a fixture goal')
    for i, (flags, value) in enumerate(definition):
        offset = start + i * width
        row[offset + 10] = flags
        struct.pack_into('>H', row, offset + 18, value)
    return row


def write(path):
    with GP.open('rb') as source, path.open('wb') as out:
        index = 0
        for raw in iter_records(source):
            if raw[5] == 72:
                continue
            if raw[5] != 70:
                out.write(raw)
                continue
            row = bytearray(raw)
            cpu_control = struct.unpack_from('>I', row, 36)[0]
            struct.pack_into('>I', row, cpu_control + 224, 160 if index % 2 == 0 else 80)
            out.write(row)
            # Re-use the W01 class layout with independently set raw goal flags and levels.
            q = index % 4
            out.write(with_goals(class_record(row, 'TWOPART', 'SHARED', [(2, 1, 0), (6, 1, 0)]),
                                 (0x20, 4 if q == 1 else 1), (0x40, 4)))
            out.write(with_goals(class_record(row, 'AUX', 'SHARED', [(14, 0, 1000000)]),
                                 (0x10 if q % 2 == 0 else 0x08, 0)))
            out.write(with_goals(class_record(row, 'OTHER', 'SEPARATE', [(5, 0, 0)]),
                                 [(0, 0), (0x20, 65535), (0xc0, 4), (0x10, 5)][q]))
            out.write(with_goals(class_record(row, 'ZEROSVC', 'SEPARATE', [(0, 0, 0)]), (0x80, 5)))
            out.write(with_goals(class_record(row, 'AUX', '', [(24, 0, 1000000)], flags=0x80), (0x20, 2)))
            out.write(with_goals(class_record(row, 'TENANT', '', [(25, 0, 0)], flags=0x80, tenant=True), (0x20, 3)))
            index += 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    write(parser.parse_args().destination)
