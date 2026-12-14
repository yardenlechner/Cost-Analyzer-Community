"""Generate a short capture spanning a day-2 boundary with zero, missing, and excluded chart points."""
import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import QUARTER_HOUR, SYSTEMS, rdw_record

PRODUCT = '=R&D "Équipe", DB2'
OTHER = "OVERLAP"
MEMBERS = ("A1", '=B, "café"', "REMOTE")
START = datetime(2025, 2, 1, 23)
HOUR = timedelta(hours=1)


def write_inputs(directory):
    directory.mkdir(parents=True, exist_ok=True)
    capture, model, mapping, activity = (directory / f"chart-export.{suffix}" for suffix in
                                         ("rdw", "json", "map.csv", "activity.csv"))
    # DM01 quarter-hour samples vary only at February 00:00 and 04:00.
    amounts = ((10,20,40), (100,55,11), (80,65,0), (None,12,5), (0,0,7), (1200,30,9))
    with capture.open("wb") as rdw, activity.open("w", encoding="utf-8", newline="") as presence:
        writer = csv.writer(presence)
        writer.writerow(("cpc","lpar","hour","product","active"))
        for index, levels in enumerate(amounts):
            stamp = START + index * HOUR
            for position, (system, lpar, value) in enumerate(zip(SYSTEMS, MEMBERS, levels)):
                if value is not None:
                    for quarter in range(4):
                        extra = int(position == 0 and index in (1,5) and quarter == 3)
                        rdw.write(rdw_record(system,stamp + quarter * QUARTER_HOUR,value + extra))
                writer.writerow((system[0],lpar,stamp.isoformat(),PRODUCT,1))
                writer.writerow((system[0],lpar,stamp.isoformat(),OTHER,int(position == 0)))
    with mapping.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("sid","cpc","lpar"))
        for system, lpar in zip(SYSTEMS, MEMBERS):
            writer.writerow((system[2],system[0],lpar))
    model.write_text(json.dumps(dict(start=START.isoformat(), end=(START + len(amounts) * HOUR).isoformat(),
        interval_minutes=15, usage_period="bmc", cpcs={"CPC-A":list(MEMBERS[:2]),"CPC-B":[MEMBERS[2]]},
        products={PRODUCT:{},OTHER:{}}, exclude89=[
            dict(cpc="CPC-A",lpars=[MEMBERS[0]],products=[PRODUCT],
                 start=(START+HOUR).isoformat(),resume=(START+2*HOUR).isoformat()),
            dict(cpc="CPC-A",lpars="*ALL",products=[PRODUCT],
                 start=(START+2*HOUR).isoformat(),resume=(START+3*HOUR).isoformat()),
        ]), ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return capture, model, mapping, activity


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    write_inputs(cli.parse_args().directory)
