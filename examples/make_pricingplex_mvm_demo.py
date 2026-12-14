"""Build invented SMF 70/89 evidence for a dated, coincident MVM family peak."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_evidence import record
from make_demo import DELTAS, QUARTER_HOUR, SYSTEMS, ebcdic, rdw_record

EXAMPLES = Path(__file__).resolve().parent
START = datetime(2025, 2, 1, 20)
CHANGE = datetime(2025, 2, 2)
A, B = "CPC-A", "CPC-B"
FAMILY, PLEX = "Demo Versions", "Demo East"
FIRST, SECOND = "DEMO-REGISTERED", "DEMO-V2"


def registrations(sid, hour, ids):
    result = record(sid, hour, 0)
    for identifier in ids:
        item = record(sid, hour, 1)[184:264]
        item[48:56] = ebcdic(identifier, 8)
        result.extend(item)
    struct.pack_into(">HH", result, 48, 80, len(ids))
    struct.pack_into(">H", result, 0, len(result))
    return result


def write_inputs(destination, *, missing_capacity=(), missing_activity=(), clock_offsets=None, missing_clocks=()):
    destination.mkdir(parents=True, exist_ok=True)
    clock_offsets = {} if clock_offsets is None else clock_offsets
    capacity, activity, config = (destination / name for name in (
        "pricingplex-mvm-70.rdw", "pricingplex-mvm-89.rdw", "pricingplex-mvm-model.json"))
    with capacity.open("wb") as raw, activity.open("wb") as registration_stream:
        for i in range(8):
            hour = START + i * timedelta(hours=1)
            pattern = i % 4
            for system in SYSTEMS:
                sid = system[2]
                lac = (130, 115, 100, 107)[pattern] if sid == "DM03" else system[5][pattern]
                for q, delta in enumerate(DELTAS):
                    if (sid, i, q) not in missing_capacity:
                        binary = bytearray(rdw_record(system, hour + q * QUARTER_HOUR, lac + delta))
                        if sid not in missing_clocks:
                            product = struct.unpack_from(">I", binary, 28)[0]
                            offset_seconds = clock_offsets.get((sid,i,q), clock_offsets.get(sid,7200))
                            struct.pack_into(">q", binary, product + 60, offset_seconds * 1_000_000 * 4096)
                            binary[product+88:product+96] = ebcdic("DEMOPLEX",8)
                            binary[product+96:product+104] = ebcdic(sid+"SYS",8)
                        raw.write(binary)
                if (sid, i) in missing_activity:
                    continue
                v1 = sid == "DM01" or (sid == "DM02" and pattern == 3) or (sid == "DM03" and pattern in (0, 1))
                v2 = pattern == 2
                ids = [identifier for identifier, active in (("DM000001", v1), ("DM000002", v2)) if active]
                registration_stream.write(registrations(sid, hour, ids))
    model = json.loads((EXAMPLES / "evidence-model.json").read_text())
    model["products"][SECOND] = dict(activity=dict(type="registration89", owner="DEMO", product_ids=["DM000002"]))
    model['products'][SECOND]['bands'] = [dict(up_to=None, rate="7")]
    schedule = [dict(start="2025-01-02", end=CHANGE.isoformat(), cpcs=[A, B]),
                dict(start=CHANGE.isoformat(), cpcs=[A])]
    model.update(start=START.isoformat(), end=(START+timedelta(hours=8)).isoformat(), usage_period="bmc",
                 mvm=dict(families={FAMILY:[FIRST,SECOND]}, cpc_months={A:["2025-01","2025-02"], B:["2025-01","2025-02"]}),
                 pricing_plexes=[dict(name=PLEX,family=FAMILY,membership=schedule),
                                 dict(name=PLEX,product=FIRST,membership=schedule)])
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return [capacity, activity], config


if __name__ == "__main__":
    write_inputs(Path(sys.argv[1]) if len(sys.argv) > 1 else EXAMPLES)
