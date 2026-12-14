"""Generate an invented RMF fixture for monthly TFP usage, not a licensed meter."""
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from make_demo import QUARTER_HOUR, ebcdic, packed, smf_date
from smf70 import iter_records

START = datetime(2025, 2, 1, 22)
END = START + timedelta(hours=4)
# CPC, SID, LPAR, hourly raw LAC readings, per-quarter effective CP seconds.
WRITERS = (
    ("CPC-A", "CP01", "PROD1", (80, 70, 60, 50), (40, 80, 120, 160)),
    ("CPC-A", "DT01", "TEST1", (20, 8, 0, 90), (10, 10, 10, 10)),
    ("CPC-B", "DT02", "TEST2", (8, 30, 0, 50), (10, 10, 10, 10)),
    ("CPC-B", "UN01", "SPARE", (3, 4, 5, 6), (10, 10, 10, 10)),
)


def fixed_cost_example():
    # Inventions for documentation. The ended term must not be carried into January.
    return {"usage_period": "bmc", "periods": [
        {"start_usage_month": "2025-02", "end_usage_month_exclusive": "2025-03",
         "currency": "USD", "amount": "1375.20"},
        {"start_usage_month": "2024-12", "end_usage_month_exclusive": "2025-01",
         "currency": "EUR", "amount": "875.10"},
        {"start_usage_month": "2025-01", "end_usage_month_exclusive": "2025-02",
         "currency": "USD", "amount": "1250.75"},
    ]}


def record(template, position, hour, quarter):
    cpc, sid, _, lacs, dispatch = WRITERS[position]
    half_second = position == hour == quarter == 0
    start = START + timedelta(hours=hour) + quarter * QUARTER_HOUR
    end = start + QUARTER_HOUR - timedelta(seconds=.5 if half_second else 0)
    output = bytearray(template)
    p = struct.unpack_from(">I", output, 28)[0]
    cpu = struct.unpack_from(">I", output, 36)[0]
    part, part_width = struct.unpack_from(">IH", output, 60)
    engines, engine_width = struct.unpack_from(">IH", output, 68)
    hundredths = ((end.hour * 60 + end.minute) * 60 + end.second) * 100 + end.microsecond // 10000
    struct.pack_into(">I", output, 6, hundredths)
    output[10:14] = smf_date(end)
    output[14:18] = ebcdic(sid, 4)
    output[p+10:p+14] = packed("0" + start.strftime("%H%M%S"))
    output[p+14:p+18] = smf_date(start)
    output[p+18:p+22] = packed("1459500" if half_second else "1500000")
    output[p+50] = position % 2 + 1
    output[p+96:p+104] = ebcdic(sid, 8)
    output[cpu+78:cpu+94] = ebcdic("000000000000000" + ("1" if cpc == "CPC-A" else "2"), 16)
    struct.pack_into(">I", output, cpu + 36, lacs[hour])
    for i, writer in enumerate(WRITERS[position//2*2:position//2*2+2]):
        at = part + i * part_width
        output[at:at+8] = ebcdic(writer[2], 8)
        output[at+8] = i + 1
        struct.pack_into(">HI", output, at+10, *( (2,1) if i == position%2 else (1,0) ))
    cp = engines + 2 * engine_width
    struct.pack_into(">Q", output, cp, (dispatch[hour] + 2) * 1000000)
    struct.pack_into(">Q", output, cp + 16, dispatch[hour] * 1000000)
    if position == 0 and hour == 3:
        struct.pack_into(">H", output, cp + 10, 65535)  # Unsupported dedicated GP.
    return output


def write_inputs(directory, *, devtest_fixed_cost=False):
    directory.mkdir(parents=True, exist_ok=True)
    binary, config, mapping = (directory / f"tfp-usage.{suffix}" for suffix in ("rdw", "json", "csv"))
    with (ROOT/"examples"/"gp-control.rdw").open("rb") as source:
        template = next(r for r in iter_records(source) if r[5] == 70)
    with binary.open("wb") as source:
        for hour in range(4):
            for quarter in range(4):
                for i in range(len(WRITERS)):
                    if i == 2 and hour == 3 and quarter == 3:
                        continue
                    source.write(record(template, i, hour, quarter))
    with mapping.open("w", newline="", encoding="utf-8") as source:
        writer = csv.writer(source)
        writer.writerow(("sid", "cpc", "lpar"))
        writer.writerows((sid,cpc,lpar) for cpc,sid,lpar,_,_ in WRITERS)
    model = {
        "start": START.isoformat(), "end": END.isoformat(), "interval_minutes": 15,
        "usage_period": "bmc", "cpcs": {"CPC-A": ["PROD1", "TEST1"], "CPC-B": ["TEST2", "SPARE"]},
        "products": {},
        "tfp_usage": {
            "solutions": [
                {"id": "PRD", "name": "Core production", "kind": "Production",
                 "entitlement": {"unit": "MSU", "monthly": {"2025-01": "100", "2025-02": "100"}}},
                {"id": "DT", "name": "Development and test", "kind": "DevTest",
                 "entitlement": {"unit": "MSU/h", "monthly": {"2025-01": "30", "2025-02": "30"}}},
            ],
            "assignments": [{"cpc": cpc, "lpar": lpar, "solution": "PRD" if i == 0 else "DT",
                             "start_usage_month": "2025-01", "end_usage_month_exclusive": "2025-03"}
                            for i, (cpc,_,lpar,_,_) in enumerate(WRITERS[:3])],
        },
    }
    if devtest_fixed_cost:
        model["tfp_usage"]["solutions"][1]["fixed_cost"] = fixed_cost_example()
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return binary, config, mapping


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--devtest-fixed-cost", action="store_true",
                     help="include an invented fixed cost schedule for DevTest")
    args = cli.parse_args()
    write_inputs(args.directory, devtest_fixed_cost=args.devtest_fixed_cost)
