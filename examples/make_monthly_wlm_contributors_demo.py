"""Add sparse genuine-layout 72-3 service evidence to the two-month raw peak fixture."""
import argparse
from datetime import timedelta
import json
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_monthly_peak_contributors_demo import END, FEBRUARY, HOUR, PRODUCT, START, write_inputs as raw_inputs
from make_demo import ebcdic, packed, smf_date
from smf70 import iter_records, parse_record
from test_workload_breakdowns import class_record


def wlm(record, service, workload, seconds, *, definition="DEFWLM", report=False, tenant=False, measured=True):
    result = bytearray(class_record(record, service, workload, [(seconds,0,0)], flags=0x80 if report else 0,
                                    tenant=tenant, policy="MONTHLY", measured=measured))
    offset = struct.unpack_from(">I", result, 36)[0]
    result[offset+176:offset+184] = ebcdic(definition,8)
    return result


def wrong_local_clock(record, start):
    section = struct.unpack_from(">I",record,28)[0]
    shifted = start + timedelta(minutes=30)
    record[section+10:section+14] = packed("0"+shifted.strftime("%H%M%S"))
    record[section+14:section+18] = smf_date(shifted)
    struct.pack_into(">q",record,section+60,9000*1_000_000*4096)
    return record


def write_inputs(directory, *, variant=None, exclude_spare=True):
    base, config, mapping, activity = raw_inputs(directory,variant="machine" if variant=="machine" else None)
    data = json.loads(config.read_text())
    if exclude_spare:
        data["exclude89"] = [dict(cpc="CPC-A",lpars=["SPARE"],products=[PRODUCT],
                                  start=START.isoformat(),resume=END.isoformat())]
    if variant == "eligibility":
        data.setdefault("exclude89",[]).append(dict(cpc="CPC-A",lpars=["BETA"],products=[PRODUCT],
                                          start=(FEBRUARY-HOUR).isoformat(),resume=FEBRUARY.isoformat()))
    if variant == "partial_month":
        data["start"],data["end"] = (FEBRUARY-6*HOUR).isoformat(),(FEBRUARY+2*HOUR).isoformat()
        start, stop = data["start"], data["end"]
        source = activity.read_text().splitlines()
        activity.write_text("\n".join([source[0], *(row for row in source[1:] if start <= row.split(",")[2] < stop)])+"\n")
    config.write_text(json.dumps(data,indent=2)+"\n")
    binary = directory/"monthly-wlm-capture.rdw"
    with base.open("rb") as source, binary.open("wb") as stream:
        for native in iter_records(source):
            sample = parse_record(native)
            stamp, sid = sample.start, sample.sid
            hour = stamp.replace(minute=0,second=0,microsecond=0)
            if variant == "partial_month" and not FEBRUARY-6*HOUR <= hour < FEBRUARY+2*HOUR:
                continue
            stream.write(native)
            if not (FEBRUARY-5*HOUR <= hour <= FEBRUARY or END-4*HOUR <= hour < END) or sid=="B001":
                continue
            selected = sid=="A001" and stamp==FEBRUARY
            if variant=="gap" and selected:
                continue
            if hour < FEBRUARY-3*HOUR:
                batch, online = 10, 1
            elif hour < FEBRUARY-HOUR:
                batch = online = 5
            elif hour <= FEBRUARY:
                batch, online = 1, 10
            else:
                batch, online = 1, 3
            if sid=="A003":
                batch = online = 0
            definition = "OTHERDEF" if variant=="definition" and selected else "DEFWLM"
            records = [wlm(native,"BTCH","BATCH",batch,definition=definition),
                       wlm(native,"AUX","BATCH",0,definition=definition),
                       wlm(native,"ONLINE","ONLINE",online,definition=definition),
                       wlm(native,"ZERO","ZERO",0,definition=definition,measured=not (variant=="unmeasured" and selected))]
            for row in records:
                stream.write(wrong_local_clock(row,stamp) if variant=="clock" and selected else row)
            if variant=="duplicate" and selected:
                stream.write(records[0])
            stream.write(wlm(native,"BTCHRPT","BATCH",99,report=True))
            stream.write(wlm(native,"TENANT","ONLINE",99,report=True,tenant=True))
    base.unlink()
    return binary, config, mapping, activity


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--variant",choices=("gap","clock","machine","definition","unmeasured","duplicate",
                                             "eligibility","partial_month"))
    args = parser.parse_args()
    for path in write_inputs(args.directory,variant=args.variant):
        print(path)
