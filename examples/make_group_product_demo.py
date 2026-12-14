"""Reconstruct IBM SCRT 30.1 Table 61 / Figure 277 with synthetic SMF 70/89.

Figure 277 is conditional on hour 80 being the earliest product peak. This
three-hour history puts its published values at the central hour. Other hours,
UTC assignment, processor, product registrations and input bytes are invented.
The three z/OS partitions are represented. LPAR3's physical limit is modelled
by an individual DC of 44 solely to reproduce the published individual input
to group comparison. Partition eligibility is represented by group membership.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.make_evidence import record as registration
from examples.make_product_cap_demo import CPC, LPARS, SIDS, capacity_record
from make_demo import DELTAS, ebcdic

FIRST = datetime(2024, 10, 5, 7)
MEMBERS = {
    "Db2": ("5625-DB2", (1, 2)),
    "CICS": ("5655-M15", (0, 1, 2)),
    "MQ": ("5655-L82", (1, 2)),
    "IMS": ("5655-C56", (0, 1, 2)),
    "Domino": ("5655-N14", (2,)),
    "WebSphere Application Server": ("5655-N01", (1, 2)),
    "WebSphere MQ Workflow": ("5655-BPM", (1, 2)),
}


def group_record(moment, writer, raw, delta):
    row = capacity_record(moment, writer, raw, delta, (0, 28, 44))
    offset, width, _ = struct.unpack_from(">IHH", row, 60)
    for index in (1, 2):
        start = offset + index * width
        row[start + 56] |= 0x40
        row[start + 60:start + 68] = ebcdic("LGRPA", 8)
        struct.pack_into(">I", row, start + 68, 70)
    return row


def registrations(moment, writer):
    ids = [pid for pid, members in MEMBERS.values() if writer in members]
    row = registration(SIDS[writer], moment, len(ids))
    template = row[184:264]
    for i, pid in enumerate(ids):
        start = 184 + i * 80
        row[start:start + 80] = template
        row[start + 48:start + 56] = ebcdic(pid, 8)
    return row


def write_inputs(directory, *, tied_demo=False):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    capture = directory / "synthetic-group-p5.rdw"
    with capture.open("wb") as stream:
        # In the interactive demo the last hour is an invented tie at the group limit.
        last_hour = (25, 26, 44) if tied_demo else (10, 15, 20)
        for hour, levels in enumerate(((12, 12, 18), (25, 32, 45), last_hour)):
            start = FIRST + timedelta(hours=hour)
            for writer, raw in enumerate(levels):
                for quarter, delta in enumerate(DELTAS):
                    stream.write(group_record(start + timedelta(minutes=15*quarter), writer, raw, delta))
                stream.write(registrations(start, writer))

    products = {name: {"activity": {"type": "registration89", "owner": "DEMO", "product_ids": [pid]}}
                for name, (pid, _) in MEMBERS.items()}
    for name, members in (("z/OS", LPARS), ("File Manager", LPARS[:2])):
        products[name] = {"activity": {"type": "no89", "members": [
            {"cpc": CPC, "lpar": lpar} for lpar in members]}}
    end = FIRST + timedelta(hours=3)
    model = {"start": FIRST.isoformat(), "end": end.isoformat(), "interval_minutes": 15,
             "cpcs": {CPC: list(LPARS)}, "products": products,
             "registration_extract_complete": True,
             "registration_systems": [{"sid": sid, "system": sid+"SYS", "cpc": CPC, "lpar": lpar}
                                      for sid, lpar in zip(SIDS, LPARS)],
             "planning_bounds_utc": {"start": FIRST.replace(tzinfo=timezone.utc).isoformat(),
                                     "end": end.replace(tzinfo=timezone.utc).isoformat()}}
    config = directory / "synthetic-group-p5-model.json"
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return capture, config


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_directory", type=Path)
    write_inputs(parser.parse_args().output_directory)
