"""Create three UTC hours of two synthetic 70-1 writers using IBM's PR/SM layout.

Header-relative triplets include the RDW. PFL/GNM/GMU inside PR/SM entries
follow https://www.ibm.com/docs/en/zos/3.1.0?topic=s1cpia-prsm-partition-data-section
All measurements, names, limits and membership events are invented.
"""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from make_demo import START, SYSTEMS, QUARTER_HOUR, ebcdic, rdw_record


def make_record(slot, writer):
    system = SYSTEMS[writer]
    record = bytearray(rdw_record(system, START + slot * QUARTER_HOUR, (28, 44)[writer]))
    pos, width, count = struct.unpack_from(">IHH", record, 60)
    for entry in range(count):
        base = pos + entry * width
        # Writer B leaves in the last interval. Old GNM/GMU bytes are
        # deliberately retained to test the validity bit.
        grouped = not (slot == 11 and entry == 1)
        record[base + 56] = 0x40 if grouped else 0x20
        record[base + 60:base + 68] = ebcdic("POOL", 8)
        # Writer reports disagree in hour two even for the same group.
        limit = 68 if 4 <= slot < 8 and writer == 1 else 70
        struct.pack_into(">I", record, base + 68, limit)
        record[base + 72:base + 80] = ebcdic("HARDWARE", 8)
    return bytes(record)


def capture():
    return b"".join(make_record(slot, writer) for slot in range(12) for writer in range(2))


if __name__ == "__main__":
    (ROOT / "examples" / "group-observations.rdw").write_bytes(capture())
