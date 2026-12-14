"""Reproduce invented, native SMF tenant report-class observations on two LPARs."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from examples.make_evidence import record as registration
from examples.make_product_jobs import A, B, CPC, PRODUCT, clock, prepare_capture
from make_demo import ebcdic
from smf70 import iter_records, parse_record
from test_workload_breakdowns import class_record


def wlm(record, name, workload, measures, *, flags=0, tenant=False, measured=True, definition='DEF1', policy='POLICY'):
    row = bytearray(class_record(record,name,workload,measures,flags=flags,tenant=tenant,measured=measured,policy=policy))
    control = struct.unpack_from('>I',row,36)[0]
    row[control+176:control+184] = ebcdic(definition,8)
    return row


def write_inputs(root):
    root.mkdir(parents=True,exist_ok=True)
    capture, model, mapping = (root/name for name in ('tenant-report-classes.rdw','tenant-report-classes-model.json',
                                                      'tenant-report-classes-map.csv'))
    with TemporaryDirectory() as temp:
        binary, settings, sids = prepare_capture(Path(temp),derive_profiles=True)
        config = json.loads(settings.read_text())
        config['exclude89'] = [dict(cpc=CPC,products=[PRODUCT],lpars=[B],start=clock(10).isoformat(),resume=clock(11).isoformat())]
        model.write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')
        mapping.write_bytes(sids.read_bytes().replace(b'\r\n',b'\n'))
        with binary.open('rb') as source, capture.open('wb') as out:
            for original in iter_records(source):
                if original[5] == 30:
                    out.write(original)
                if original[5] != 70:
                    continue
                row = bytearray(original)
                sample = parse_record(row)
                hour, minute = sample.start.hour,sample.start.minute
                a = sample.sid == 'DM01'
                cpu_control = struct.unpack_from('>I',row,36)[0]
                struct.pack_into('>I',row,cpu_control+224,160 if minute in (0,30) else 80)
                out.write(row)
                out.write(wlm(row,'AUX','BATCH',[(20, 0, 0)]))
                out.write(wlm(row,'ONLINE','ONLINE',[(10, 0, 0)]))
                out.write(wlm(row,'AUXRPT','',[(25, 0, 0)],flags=0x80))
                # Same-named service and tenant report observations deliberately overlap, while the ordinary report
                # class has its own valid distinct name. Source counters are invented, not a real installation.
                if a and hour == 10 or not a and hour == 9 and minute == 45:
                    continue  # Partial or wholly missing tenant intervals, not known zero.
                seconds = (40 if hour == 8 else 10 if hour == 9 else 0 if hour == 11 else 15) if a else 5 if hour == 9 else 20
                out.write(wlm(row,'AUX','',[(seconds, 0, 0)],flags=0x80,tenant=True,
                              measured=a or (hour,minute)!=(9,15)))
                if not a and hour in (10,11):
                    out.write(wlm(row,'OTHERTR','',[(2, 0, 0)],flags=0x80,tenant=True))
            for hour in range(8,16):
                for sid, system, active in (('DM01','SYS1',hour in (9,10,11)),('DM02','SYS2',hour in (8,9,10,11,14))):
                    row = registration(sid,clock(hour),int(active))
                    row[128:136] = ebcdic(system,8)
                    out.write(row)
    return capture,model,mapping


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('destination',type=Path)
    for path in write_inputs(cli.parse_args().destination):
        print(path)
