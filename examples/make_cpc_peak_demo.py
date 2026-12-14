"""Reconstruct the summary fields in IBM SCRT 30.1.0 Figure 96 with synthetic 70-1.

https://www.ibm.com/docs/en/SSLTBW_3.1.0/pdf/scrt-30-1-0.pdf#page=244
LPAR2 at 16:00 is inferred from 3200 - 1611. LPAR1 at 18:00 is invented.
Interval variation, UTC, the 16:00 individual cap and all binary records are
synthetic. The IBM figure supplies summary rows, not an input trace.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from make_demo import DELTAS, QUARTER_HOUR, SYSTEMS, ebcdic, rdw_record

START = datetime(2024, 1, 12, 16, tzinfo=timezone.utc)
END = START + timedelta(hours=3)
CPC = "3931-02-0000000000000001"


def write_inputs(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    capture = directory / "synthetic-n5-cpc.rdw"
    with capture.open("wb") as stream:
        for hour, levels in enumerate(((1800, 1589), (1594, 1619), (1500, 1607))):
            for quarter, delta in enumerate(DELTAS):
                moment = START + timedelta(hours=hour) + quarter * QUARTER_HOUR
                for writer, level in enumerate(levels):
                    record = bytearray(rdw_record(SYSTEMS[writer], moment, level + delta))
                    control = struct.unpack_from(">I", record, 36)[0]
                    part, width, _ = struct.unpack_from(">IHH", record, 60)
                    struct.pack_into(">I", record, control + 32, 2500)
                    for index, label in enumerate(("LPAR1", "LPAR2")):
                        pos = part + index * width
                        record[pos:pos + 8] = ebcdic(label, 8)
                        if hour == 0 and index == 0:
                            struct.pack_into(">I", record, pos + 52, 1611)
                    stream.write(record)
    model = {"start": START.replace(tzinfo=None).isoformat(),
             "end": END.replace(tzinfo=None).isoformat(),
             "interval_minutes": 15, "cpcs": {CPC: ["LPAR1", "LPAR2"]}, "products": {},
             "planning_bounds_utc": {"start": START.isoformat(), "end": END.isoformat()}}
    config = directory / "synthetic-n5-cpc-model.json"
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return capture, config


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    write_inputs(parser.parse_args().output_directory)
