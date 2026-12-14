"""Repeat the declared synthetic 70-1 and 89-1 patterns across a day-2 usage boundary."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import DELTAS, QUARTER_HOUR, SYSTEMS, rdw_record
from examples.make_evidence import record

EXAMPLES = Path(__file__).resolve().parent
START = datetime(2025, 2, 1, 20)
CHANGE = datetime(2025, 2, 2)
PRODUCT = "DEMO-REGISTERED"
PLEX = "Demo East"


def write_inputs(destination, *, missing_capacity=(), missing_activity=()):
    destination.mkdir(parents=True, exist_ok=True)
    capacity, registrations, config = (destination / name for name in (
        "pricing-plex70.rdw", "pricing-plex89.rdw", "pricing-plex-model.json"))
    with capacity.open("wb") as raw, registrations.open("wb") as activity:
        for i in range(8):
            site_hour = START + timedelta(hours=i)
            pattern = i % 4
            for system in SYSTEMS:
                sid = system[2]
                for q, delta in enumerate(DELTAS):
                    if (sid, i, q) not in missing_capacity:
                        raw.write(rdw_record(system, site_hour + q * QUARTER_HOUR, system[5][pattern] + delta))
                active = sid == "DM01" or (sid == "DM02" and pattern >= 2) or (sid == "DM03" and pattern < 2)
                if (sid, i) not in missing_activity:
                    activity.write(record(sid, site_hour, active))
    model = json.loads((EXAMPLES / "evidence-model.json").read_text())
    model.update(start=START.isoformat(), end=(START+timedelta(hours=8)).isoformat(), usage_period="bmc",
                 pricing_plexes=[dict(name=PLEX, product=PRODUCT, membership=[
                     dict(start="2025-01-02", end=CHANGE.isoformat(), cpcs=["CPC-A","CPC-B"]),
                     dict(start=CHANGE.isoformat(), cpcs=["CPC-A"]),
                 ])])
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return [capacity, registrations], config


if __name__ == "__main__":
    write_inputs(Path(sys.argv[1]) if len(sys.argv)>1 else EXAMPLES)
