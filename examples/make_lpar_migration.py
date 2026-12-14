"""Generate a two-CPC whole-LPAR migration from the checked-in paired GP records."""
import argparse
import csv
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_product_jobs import A as LPAR, B as RESIDENT, prepare_capture
from lpar_migration import SCHEMA
from make_demo import ebcdic
from smf70 import iter_records
from smf72 import parse_record

SOURCE = "3931-02-0000000000000001"
TARGET = "3931-02-0000000000000002"
SOURCE_PRODUCT = "SOURCE-LICENSED"
TARGET_PRODUCT = "TARGET-LICENSED"
INACTIVE = "NO-ACTIVITY"
START = "2025-01-10T09:00:00Z"


def write_inputs(root, *, gap=None):
    root.mkdir(parents=True, exist_ok=True)
    binary, config, mapping, plan = (root/f"lpar-migration-{suffix}" for suffix in
                                     ("capture.rdw", "model.json", "sid-map.csv", "plan.json"))
    with TemporaryDirectory() as temp:
        source, original_model, _ = prepare_capture(Path(temp), derive_profiles=True)
        model = json.loads(original_model.read_text(encoding="utf-8"))
        model["cpcs"] = {SOURCE:[LPAR], TARGET:[RESIDENT]}
        model["registration_systems"] = [
            dict(cpc=SOURCE, sid="DM01", lpar=LPAR, system="SYS1"),
            dict(cpc=TARGET, sid="DM02", lpar=RESIDENT, system="SYS2"),
        ]
        model["products"] = {
            SOURCE_PRODUCT:{"activity":{"type":"no89","members":[{"cpc":SOURCE,"lpar":LPAR}]}},
            TARGET_PRODUCT:{"activity":{"type":"no89","members":[{"cpc":TARGET,"lpar":RESIDENT}]}},
            INACTIVE:{"activity":{"type":"no89","members":"NONE"}},
        }
        with source.open("rb") as raw, binary.open("wb") as output:
            for record in iter_records(raw):
                if record[5] == 30:
                    continue  # No Job/STC selection is required to move the whole LPAR.
                row = bytearray(record)
                sid = record[14:18].decode("cp037")
                if record[5] == 70 and sid == "DM02":
                    control = struct.unpack_from(">I", row, 36)[0]
                    row[control+78:control+94] = ebcdic("0000000000000002",16)
                if gap and record[5] == 72:
                    sample = parse_record(record)[0]
                    when = sample["interval_start_local"]
                    if gap == "destination" and sid == "DM02" and when.endswith("13:15:00"):
                        continue  # A missing service interval on an otherwise known resident.
                    if (gap == "source" and sid == "DM01" and sample["class_type"] == "service"
                            and sample["workload"] == "BATCH" and "T12:" in when):
                        period = struct.unpack_from(">I", row, 60)[0]
                        row[period+7] &= 0x7f  # Known other service remains; BATCH is not a measured zero.
                output.write(row)
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    with mapping.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerows([("sid","cpc","lpar"), ("DM01",SOURCE,LPAR), ("DM02",TARGET,RESIDENT)])
    request = dict(schema=SCHEMA, move=dict(source=dict(cpc=SOURCE,lpar=LPAR),destination_cpc=TARGET,
                                          effective_hour_utc=START),
                   placement=dict(destination_hourly_ceiling_million_su="180"),
                   licensing=dict(destination_products=[TARGET_PRODUCT]))
    plan.write_text(json.dumps(request,indent=2) + "\n", encoding="utf-8")
    return binary, config, mapping, plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--gap", choices=("source","destination"))
    args = cli.parse_args()
    for path in write_inputs(args.directory, gap=args.gap):
        print(path)
