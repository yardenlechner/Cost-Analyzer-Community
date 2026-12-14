"""Generate two complete day-2 usage months of RMF with tied peaks and changing leaders."""
import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import SYSTEMS, ebcdic, packed, rdw_record, smf_date

START = datetime(2024, 1, 2)
FEBRUARY = datetime(2024, 2, 2)
END = datetime(2024, 3, 2)
HOUR = timedelta(hours=1)
HALF = timedelta(minutes=30)
WRITERS = (
    ("CPC-A","A001","ALPHA",1,1), ("CPC-A","A002","BETA",1,2), ("CPC-A","A003","SPARE",1,3),
    ("CPC-B","B001","REMOTE",2,1),
)
PRODUCT, SWITCH = "DEMO-PRODUCT", "DEMO-CHANGED-SCOPE"


def record(start, lac, writer, variant):
    _, sid, name, machine, partition = writer
    output = bytearray(rdw_record(SYSTEMS[0], start, lac))
    product = struct.unpack_from(">I",output,28)[0]
    cpu = struct.unpack_from(">I",output,36)[0]
    part = struct.unpack_from(">I",output,60)[0]
    end = start + HALF
    struct.pack_into(">I",output,6,((end.hour*60+end.minute)*60+end.second)*100)
    output[10:14] = smf_date(end)
    output[14:18] = ebcdic(sid,4)
    output[product+18:product+22] = packed("3000000")
    struct.pack_into(">I",output,product+24,1800)
    output[product+50] = partition
    offset = 7_200
    if start >= FEBRUARY and sid == "A001":
        if variant == "machine":
            machine = 9
        if variant == "clock":
            offset = 9_000
        if variant == "rename":
            name = "NEWALPHA"
    struct.pack_into(">q",output,product+60,offset*1_000_000*4096)
    output[product+88:product+96] = ebcdic("PLEX",8)
    output[product+96:product+104] = ebcdic(sid,8)
    output[cpu+78:cpu+94] = ebcdic(f"{machine:016d}",16)
    struct.pack_into(">H",output,66,1)
    output[part:part+8] = ebcdic(name,8)
    output[part+8] = partition
    return output


def write_inputs(directory, *, variant=None):
    directory.mkdir(parents=True,exist_ok=True)
    binary, config, mapping, activity = (directory / f"contributors-{name}" for name in
                                          ("capture.rdw","model.json","map.csv","activity.csv"))
    with binary.open("wb") as stream, activity.open("w",encoding="utf-8",newline="") as presence:
        writer = csv.writer(presence,lineterminator="\n")
        writer.writerow(("cpc","lpar","hour","product","active"))
        for index in range((END-START)//HOUR):
            hour = START + index*HOUR
            if hour == FEBRUARY - 2*HOUR:
                early, late = (70,30,0,24),(71,29,0,24)
            elif hour == FEBRUARY - HOUR:
                early = late = (60,40,0,90)
            elif hour == FEBRUARY:
                early = late = (40,80,0,23)
            elif hour == END-HOUR:
                early = late = (60,60,0,99)
            else:
                early = late = (6,5,0,10)
            for position, source in enumerate(WRITERS):
                cpc,_,lpar,_,_ = source
                if not (variant == "gap" and lpar=="SPARE" and hour==FEBRUARY):
                    stream.write(record(hour,early[position],source,variant))
                    stream.write(record(hour+HALF,late[position],source,variant))
                writer.writerow((cpc,lpar,hour.isoformat(),PRODUCT,1))
                writer.writerow((cpc,lpar,hour.isoformat(),SWITCH,int(lpar!="SPARE" or hour>=FEBRUARY)))
    with mapping.open("w",encoding="utf-8",newline="") as stream:
        writer = csv.writer(stream,lineterminator="\n")
        writer.writerow(("sid","cpc","lpar"))
        writer.writerows((sid,cpc,lpar) for cpc,sid,lpar,_,_ in WRITERS)
    config.write_text(json.dumps(dict(start=START.isoformat(),end=END.isoformat(),interval_minutes=30,usage_period="bmc",
        cpcs={"CPC-A":["ALPHA","BETA","SPARE"],"CPC-B":["REMOTE"]},products={PRODUCT:{},SWITCH:{}},
        billing_months={"2024-01":"2024-04","2024-02":"2024-05"}),indent=2)+"\n",encoding="utf-8")
    return binary,config,mapping,activity


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--variant",choices=("gap","machine","clock","rename"))
    args = cli.parse_args()
    for path in write_inputs(args.directory,variant=args.variant):
        print(path)
