"""Synthetic two-product reconstruction of IBM SCRT 30.1.0 Figure 33, PDF p145.

IBM publishes the earliest P5 peak and its contributors. Dates, peak values and
partition names are transcribed. The hourly history, individual DC, UTC offset,
registrations, NO89 scope and bytes below are invented. The source lists zero
group contribution at those peaks. This fixture uses no capacity group.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from make_demo import DELTAS, SYSTEMS, ebcdic, rdw_record
from examples.make_evidence import record as registration

START = datetime(2024, 10, 3, 14)
HOURS = 21
CPC = "3931-02-0000000000000001"
LPARS = ("LPAR1", "LPAR2", "LPAR3")
SIDS = ("TS01", "TS02", "TS03")
DB2 = "DB2 UDB for z/OS V8"
COBOL = "Enterprise COBOL V3"


def capacity_record(moment, index, level, delta, caps):
    data = bytearray(rdw_record(SYSTEMS[0], moment, level + delta))
    product = struct.unpack_from(">I", data, 28)[0]
    table, width, _ = struct.unpack_from(">IHH", data, 60)
    data.extend(bytes(width))
    struct.pack_into(">H", data, 0, len(data))
    struct.pack_into(">H", data, 66, 3)
    data[14:18] = ebcdic(SIDS[index], 4)
    data[product + 50] = index + 1
    for number, name in enumerate(LPARS):
        position = table + number * width
        data[position:position + 8] = ebcdic(name, 8)
        data[position + 8] = number + 1
        struct.pack_into(">I", data, position + 52, caps[number])
    return data


def write_inputs(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    capture = directory / "synthetic-p5.rdw"
    with capture.open("wb") as stream:
        for h in range(HOURS):
            moment = START + timedelta(hours=h)
            levels = (20, 15, 10)
            caps = (0, 0, 0)
            if h == 0:
                levels = (20, 37, 34)
            elif h == 1:
                levels, caps = (20, 100, 10), (0, 15, 0)
            elif h == HOURS - 1:
                levels = (20, 39, 10)
            for index, sid in enumerate(SIDS):
                for quarter, delta in enumerate(DELTAS):
                    stream.write(capacity_record(moment + timedelta(minutes=15 * quarter),
                                                 index, levels[index], delta, caps))
                active = (h == 0 and index in (1, 2)) or (h == 1 and index == 1)
                row = registration(sid, moment, int(active))
                if active:
                    row[232:240] = ebcdic("5625-DB2", 8)
                stream.write(row)
    end = START + timedelta(hours=HOURS)
    model = {"start": START.isoformat(), "end": end.isoformat(), "interval_minutes": 15,
             "cpcs": {CPC: list(LPARS)}, "registration_extract_complete": True,
             "registration_systems": [{"sid": sid, "system": sid + "SYS", "lpar": lpar, "cpc": CPC}
                                      for sid, lpar in zip(SIDS, LPARS)],
             "products": {
                 DB2: {"activity": {"type": "registration89", "owner": "DEMO", "product_ids": ["5625-DB2"]}},
                 COBOL: {"activity": {"type": "no89", "members": [{"cpc": CPC, "lpar": "LPAR2"}]}}},
             "planning_bounds_utc": {"start": START.replace(tzinfo=timezone.utc).isoformat(),
                                     "end": end.replace(tzinfo=timezone.utc).isoformat()}}
    config = directory / "synthetic-p5-model.json"
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return capture, config


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    write_inputs(parser.parse_args().output_directory)
