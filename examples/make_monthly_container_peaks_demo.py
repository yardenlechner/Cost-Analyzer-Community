"""Derive an invented monthly peak tie from the native Tenant report-class fixture."""
import argparse
import csv
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.make_product_jobs import A, B, CPC, PRODUCT, clock
from smf70 import iter_records, parse_record
from smf72 import parse_record as parse_wlm


def write_inputs(path):
    path.mkdir(parents=True, exist_ok=True)
    examples = ROOT / "examples"
    model = json.loads((examples / "tenant-report-classes-model.json").read_text())
    model["usage_period"] = "bmc"
    model["billing_months"] = {"2025-01": "2025-03"}
    model["container_command_map"] = {"cpcs": {"3931-00001": CPC}, "lpars": {CPC: {A: A}}}
    model["container_peak_detail"] = {"reduction_component": "Container", "collocated": [
        dict(cpc=CPC, lpar=B, solution_id="Tenant-Site-B", policy="POLICY", tenant_class=label)
        for label in ("AUX", "OTHERTR", "NOCLASS")]}
    components = ["Container", "Mobile", "zCAP"]
    model["reduction_policy"] = dict(components=components, cpc_components=components,
        product_components={p: ([] if p == "NEVER" else ["Mobile"] if p == "B-ONLY" else components)
                            for p in model["products"]})
    sample, config, commands, credits = (path / file for file in
        ("monthly-container-demo.rdw", "monthly-container-demo.json", "monthly-container-demo.txt", "monthly-container-demo.csv"))
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    commands.write_text(f'CONTAINER CPC=3931-00001,IMAGE_ID={A},ID=Whole-Site-A\n'
                        'UPDATE CONTAINER,ID=Whole-Site-A,SET_NAME="Online, Central"\n', encoding="ascii")

    with (examples/"tenant-report-classes.rdw").open("rb") as source, sample.open("wb") as output:
        for original in iter_records(source):
            row = bytearray(original)
            if row[5] == 70:
                writer = parse_record(row)
                if writer.sid == "DM01" and writer.start.hour == 10:
                    cpu = struct.unpack_from(">I", row, 36)[0]
                    struct.pack_into(">I", row, cpu + 36, 69 if writer.start.minute == 0 else 70)
            if row[5] == 72:
                evidence = parse_wlm(row)[0]
                if (evidence["sid"], evidence["class_name"], evidence["interval_start_local"]) == (
                        "DM02", "OTHERTR", "2025-01-10T11:45:00"):
                    continue  # A declared Tenant class with three of four usable intervals.
            output.write(row)
    with credits.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(("cpc","lpar","hour","component","reduction_msu"))
        for lpar, hour, values in [
            (A, 10, {"Container": "0", "Mobile": "2"}),
            (A, 11, {"Mobile": "4", "zCAP": "1"}),
            (B, 11, {"Container": "0.125", "Mobile": "0.25", "zCAP": "0.5"}),
            (B, 15, {"Container": "10", "Mobile": "2", "zCAP": "3"}),
        ]:
            for component, reduction in values.items():
                writer.writerow((CPC,lpar,clock(hour).isoformat(),component,reduction))
    return sample, config, commands, credits


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    for result in write_inputs(parser.parse_args().destination):
        print(result)
