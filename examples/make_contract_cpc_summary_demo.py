"""Invent full raw CPC peaks at different hours and a third CPC reporting true zero."""
import argparse
import csv
from datetime import timedelta
import json
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_monthly_usage_efficiency_demo import END, FEBRUARY, HOUR, ROOT, START, WRITERS, hourly_record
from make_demo import ebcdic
from smf70 import iter_records


def write_inputs(directory, *, variant=None):
    directory.mkdir(parents=True, exist_ok=True)
    binary, model, mapping = (directory / f"cpc-trend.{suffix}" for suffix in ("rdw","json","csv"))
    with (ROOT/"examples"/"gp-control.rdw").open("rb") as stream:
        template = next(row for row in iter_records(stream) if row[5]==70)
    with binary.open("wb") as output:
        for index in range((END-START)//HOUR):
            hour = START + index * HOUR
            if hour == FEBRUARY - HOUR:
                a = (90,10)
            elif hour == FEBRUARY - 2 * HOUR:
                a = (10,80)
            elif hour == FEBRUARY:
                a = (25,15)
            else:
                a = (18,19)
            b = 125 if hour == START + 36 * HOUR else 145 if hour == FEBRUARY + 36 * HOUR else 22
            for position, lac in enumerate((*a,b,0)):
                if variant == "gap" and hour == FEBRUARY and position == 1:
                    continue
                row = hourly_record(template,position,hour,lac,100)
                product = struct.unpack_from(">I",row,28)[0]
                cpu = struct.unpack_from(">I",row,36)[0]
                engines,width = struct.unpack_from(">IH",row,68)
                if position == 3 or (variant == "move" and position < 2 and hour >= FEBRUARY):
                    serial = 3 if position == 3 else 9
                    row[cpu+78:cpu+94] = ebcdic(f"{serial:016d}",16)
                if variant == "clock" and position == 1 and hour >= FEBRUARY:
                    struct.pack_into(">Q",row,product+60,3_600*1_000_000*4096)
                # Raw R4HA is supported even though dedicated GP dispatch is unavailable.
                struct.pack_into(">H",row,engines+2*width+10,65535)
                output.write(row)
    with mapping.open("w",newline="",encoding="utf-8") as stream:
        writer = csv.writer(stream,lineterminator="\n")
        writer.writerow(("sid","cpc","lpar"))
        writer.writerows((sid,cpc if i<3 else "CPC-C",lpar) for i,(cpc,sid,lpar,_,_) in enumerate(WRITERS))
    billing = {"2024-01":"2024-04","2024-02":"2024-05","2024-03":"2024-06"}
    if variant == "unmapped":
        billing.pop("2024-02")
    model.write_text(json.dumps(dict(start=START.isoformat(),end=END.isoformat(),interval_minutes=60,
        usage_period="bmc",cpcs={"CPC-A":["PROD1","TEST1"],"CPC-B":["TEST2"],"CPC-C":["SPARE"]},
        products={},billing_months=billing),indent=2)+"\n",encoding="utf-8")
    return binary,model,mapping


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    cli.add_argument("--variant",choices=("gap","move","clock","unmapped"))
    args=cli.parse_args()
    for path in write_inputs(args.directory,variant=args.variant):
        print(path)
