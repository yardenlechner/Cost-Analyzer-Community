"""Reframe the published arithmetic fixture as synthetic 70-1 records for the normal report."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import QUARTER_HOUR, SYSTEMS, rdw_record

EXAMPLES = Path(__file__).resolve().parent


def write_inputs(destination):
    destination.mkdir(parents=True, exist_ok=True)
    capacity = destination / "published-hourly-synthetic70.rdw"
    config = destination / "published-hourly-model.json"
    mapping = destination / "published-hourly-map.csv"
    systems = dict(zip(("A", "B"), SYSTEMS[:2]))
    with (EXAMPLES/"published-hours.csv").open(newline="", encoding="utf-8") as source, capacity.open("wb") as out:
        for row in csv.DictReader(source):
            start = datetime.fromisoformat(row["timestamp"])
            for i in range(4):
                out.write(rdw_record(systems[row["lpar"]], start + i * QUARTER_HOUR, int(row["r4ha"])))
    with mapping.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("sid", "cpc", "lpar"))
        writer.writerows((system[2], "CPC1", lpar) for lpar, system in systems.items())
    model = json.loads((EXAMPLES/"model.json").read_text(encoding="utf-8"))
    model["interval_minutes"] = 15
    config.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return capacity, config, mapping


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    write_inputs(cli.parse_args().directory)
