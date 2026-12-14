"""Invented individual DC/WLA and LAC histories for two synthetic RMF 70-1 writers.

Writer A has tied raw maxima under a positive defined capacity. Its largest
individual comparisons occur later, when WLA supplies the comparison limit.
Writer B records valid zero usage in every quarter. Timestamps use UTC+02.
"""
import json
import struct
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from make_demo import DELTAS, QUARTER_HOUR, SYSTEMS, rdw_record

LOCAL = datetime(2025, 1, 11)
UTC = datetime(2025, 1, 10, 22, tzinfo=timezone.utc)
CPC = "3931-02-0000000000000001"
RAW = [100, 120, 120, 90, 100, 90]
DC = [75, 70, 70, 0, 75, 0]


def make_record(hour, quarter, writer):
    local = LOCAL + timedelta(hours=hour) + quarter * QUARTER_HOUR
    raw = RAW[hour] + DELTAS[quarter] if writer == 0 else 0
    record = bytearray(rdw_record(SYSTEMS[writer], local, raw))
    product = struct.unpack_from(">I", record, 28)[0]
    cpu = struct.unpack_from(">I", record, 36)[0]
    part, width, _ = struct.unpack_from(">IHH", record, 60)
    struct.pack_into(">q", record, product + 60, 7200 * 1000000 * 4096)
    # Set both entries just as another writer would see them on the CPC.
    struct.pack_into(">I", record, part + 52, DC[hour])
    struct.pack_into(">I", record, part + width + 52, 150)
    wla = 80 + DELTAS[quarter] if writer == 0 and DC[hour] == 0 else 200
    struct.pack_into(">I", record, cpu + 32, wla)
    return record


def write_inputs(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    capture = directory / "historical-peak-shift.rdw"
    with capture.open("wb") as stream:
        for hour in range(6):
            for quarter in range(4):
                for writer in range(2):
                    stream.write(make_record(hour, quarter, writer))
    config = directory / "historical-peak-shift-model.json"
    model = dict(start=LOCAL.isoformat(), end=(LOCAL + timedelta(hours=6)).isoformat(),
                 interval_minutes=15, cpcs={CPC: ["DEMOA1", "DEMOA2"]}, products={},
                 planning_bounds_utc=dict(start=UTC.isoformat(),
                                          end=(UTC + timedelta(hours=6)).isoformat()))
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return capture, config


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output_directory", type=Path)
    write_inputs(cli.parse_args().output_directory)
