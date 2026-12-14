"""Generate short synthetic SMF captures bracketing the leap-February day-2 usage boundary."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import QUARTER_HOUR, SYSTEMS, rdw_record
from examples.make_evidence import record

START = datetime(2024, 2, 1, 20)
END = datetime(2024, 2, 2, 2)
HOURLY = [(200, 50, 60), (40, 20, 65), (80, 40, 70), (100, 55, 75), (80, 65, 90), (100, 100, 95)]
REGISTERED = "DEMO-REGISTERED"
DECLARED = "DEMO-DECLARED"
FAMILY = "Demo application All"
EXAMPLES = Path(__file__).resolve().parent
MAP = EXAMPLES / "synthetic70-map.csv"


def write_inputs(destination, *, mvm_audit=False):
    destination.mkdir(parents=True, exist_ok=True)
    capacity, registrations, config = (destination / name for name in (
        "usage-period70.rdw", "usage-period89.rdw", "usage-period-model.json"))
    with capacity.open("wb") as binary, registrations.open("wb") as activity:
        for offset, values in enumerate(HOURLY):
            hour = START + timedelta(hours=offset)
            for system, msu in zip(SYSTEMS, values):
                sid = system[2]
                for i in range(4):
                    # One missing capacity observation at February 1 21:00.
                    if sid == "DM02" and offset == 1 and i == 3:
                        continue
                    binary.write(rdw_record(system, hour + i * QUARTER_HOUR, msu))
                # A separate 89-1 coverage gap at 22:00, without a CPU sample gap.
                if sid != "DM02" or offset != 2:
                    active = not (mvm_audit and sid == "DM03" and hour == END - timedelta(hours=1))
                    activity.write(record(sid, hour, active=active))
    model = json.loads((EXAMPLES / "evidence-model.json").read_text())
    model.update(start=START.isoformat(), end=END.isoformat(), usage_period="bmc",
                 billing_months={"2024-01": "2024-04"},
                 monthly_cost_table_events={"2024-02": "Renewal"},
                 evaluation_cost_tables={"Renewal": {REGISTERED: {"bands": [{"up_to": None, "rate": "2"}]}}},
                 mvm={"families": {FAMILY: [REGISTERED, DECLARED]}, "cpc_months": {"CPC-A": ["2024-01"]}},
                 exclude89=[
                    dict(cpc="CPC-A", lpars=["DEMOA1"], products=[REGISTERED],
                         start=START.isoformat(), resume=(START + timedelta(hours=1)).isoformat()),
                    dict(cpc="CPC-A", lpars="*ALL", products=[REGISTERED],
                         start=(END - timedelta(hours=1)).isoformat(), resume=END.isoformat()),
                 ])
    if mvm_audit:
        # Reuse the standard MVM roster, opting different CPCs into the two usage labels.
        family = json.loads((EXAMPLES / "mvm-model.json").read_text(encoding="utf-8"))["mvm"]["families"]
        model["mvm"] = {"families":family, "cpc_months":{"CPC-A":["2024-01","2024-02"], "CPC-B":["2024-02"]}}
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return [capacity, registrations], config


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path, nargs="?", default=EXAMPLES)
    cli.add_argument("--mvm-audit", action="store_true", help="use both usage labels and an observed CPC-B zero")
    args = cli.parse_args()
    write_inputs(args.destination, mvm_audit=args.mvm_audit)
