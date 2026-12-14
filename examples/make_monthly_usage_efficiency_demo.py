"""Generate two invented usage months of RMF 70-1, with an optional coverage gap."""
import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import packed, smf_date
from examples.make_tfp_usage_demo import ROOT, WRITERS, record
from smf70 import iter_records

START = datetime(2024, 1, 2)
FEBRUARY = datetime(2024, 2, 2)
END = datetime(2024, 3, 2)
HOUR = timedelta(hours=1)


def hourly_record(template, position, hour, lac, gp_seconds):
    out = record(template, position, 0, 0)
    product = struct.unpack_from(">I", out, 28)[0]
    cpu = struct.unpack_from(">I", out, 36)[0]
    engines, width = struct.unpack_from(">IH", out, 68)
    # The measured dispatch counter is unchanged by this tolerated short interval.
    short = position == 0 and hour == FEBRUARY - HOUR
    end = hour + HOUR - timedelta(milliseconds=500 if short else 0)
    stamp = ((end.hour*60+end.minute)*60+end.second)*100+end.microsecond//10_000
    struct.pack_into(">I", out, 6, stamp)
    out[10:14] = smf_date(end)
    out[product+10:product+14] = packed("0"+hour.strftime("%H%M%S"))
    out[product+14:product+18] = smf_date(hour)
    out[product+18:product+22] = packed("5959500" if short else "6000000")
    struct.pack_into(">I", out, product+24, 3600)
    struct.pack_into(">I", out, cpu+36, lac)
    gp = engines + 2*width
    struct.pack_into(">Q", out, gp, (gp_seconds+2)*1_000_000)
    struct.pack_into(">Q", out, gp+16, gp_seconds*1_000_000)
    return out


def write_inputs(directory, *, gap=False, short=False, clock_change=False, dispatch_unknown=False):
    directory.mkdir(parents=True, exist_ok=True)
    binary, model, mapping = (directory / f"efficiency.{suffix}" for suffix in ("rdw","json","csv"))
    with (ROOT/"examples"/"gp-control.rdw").open("rb") as stream:
        template = next(record for record in iter_records(stream) if record[5]==70)
    start, end = (FEBRUARY-2*HOUR,FEBRUARY+2*HOUR) if short else (START,END)
    with binary.open("wb") as output:
        for index in range((end-start)//HOUR):
            hour = start + index*HOUR
            if hour == FEBRUARY-HOUR:
                lac = (90,10,0)
            elif hour == FEBRUARY-2*HOUR:
                lac = (10,80,0)
            elif hour == FEBRUARY:
                lac = (25,15,0)
            else:
                lac = (18,19,0)
            dispatch = (300,100,100) if hour < FEBRUARY else (500,100,100)
            for position in range(3):
                if gap and position==1 and hour==FEBRUARY:
                    continue
                row = hourly_record(template, position, hour, lac[position], dispatch[position])
                if clock_change and position == 1 and hour == FEBRUARY:
                    product = struct.unpack_from(">I",row,28)[0]
                    struct.pack_into(">Q",row,product+60,3_600*1_000_000*4096)
                if dispatch_unknown and position == 1 and hour == FEBRUARY:
                    engines, width = struct.unpack_from(">IH",row,68)
                    struct.pack_into(">H",row,engines+2*width+10,65535)  # Unsupported dedicated GP.
                output.write(row)
    with mapping.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream,lineterminator="\n")
        writer.writerow(("sid","cpc","lpar"))
        writer.writerows((sid,cpc,lpar) for cpc,sid,lpar,_,_ in WRITERS[:3])
    model.write_text(json.dumps(dict(start=start.isoformat(),end=end.isoformat(),interval_minutes=60,
        usage_period="bmc",cpcs={"CPC-A":["PROD1","TEST1"],"CPC-B":["TEST2"]},products={},
        billing_months={"2024-01":"2024-04"}),indent=2)+"\n",encoding="utf-8")
    return binary, model, mapping


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--gap", action="store_true")
    cli.add_argument("--short", action="store_true", help="write only four boundary hours for quick preview")
    args = cli.parse_args()
    for path in write_inputs(args.directory, gap=args.gap, short=args.short):
        print(path)
