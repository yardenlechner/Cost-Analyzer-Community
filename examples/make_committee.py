"""Build a shared, entirely synthetic 8-hour example for the four decoders."""
import json
import struct
import sys
from datetime import datetime, timedelta
from pathlib import Path

BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
from make_evidence import record
from make_demo import START, ebcdic, smf_date
from test_smf30 import fixture

def create():
    cpc="3931-02-0000000000000001"
    model=json.loads((BASE/"evidence-model.json").read_text())
    model.update(start=START.isoformat(),end=(START+timedelta(hours=8)).isoformat(),cpcs={cpc:["DEMOA1"]})
    model.pop("aggregate_groups")
    model["planning_bounds_utc"]={"start":"2025-01-10T06:00:00Z","end":"2025-01-10T14:00:00Z"}
    model["registration_systems"]=[dict(cpc=cpc,lpar="DEMOA1",sid="DM01",system="SYS1")]
    model["products"]["DEMO-DECLARED"]["activity"]["members"]="ALL"
    (BASE/"committee-model.json").write_text(json.dumps(model,indent=2)+"\n")
    with (BASE/"committee.rdw").open("wb") as out:
        out.write((BASE/"attribution.rdw").read_bytes())
        for hour in range(8):
            start=START+timedelta(hours=hour)
            reg=record("DM01",start,int(hour in (2,3)))
            reg[128:136]=ebcdic("SYS1",8)
            out.write(reg)
            for q in range(4):
                local=start+timedelta(minutes=q*15)
                for j,(name,seconds) in enumerate((("BATCH001",200 if hour in (2,3) else 0),("ONLINE01",100 if hour<4 else 25))):
                    job=fixture()
                    job[14:18]=ebcdic("DM01",4)
                    job[240:248]=ebcdic(name,8)
                    job[256:264]=ebcdic("STEP01",8)
                    job[272:280]=ebcdic("JOB0000"+str(j+1),8)
                    struct.pack_into(">I",job,304,START.hour*3600*100)
                    job[308:312]=smf_date(START)
                    ut=local-timedelta(hours=2)-datetime(1900,1,1)
                    tod=(ut.days*86400+ut.seconds)*1000000*4096
                    struct.pack_into(">QQ",job,388,tod,tod+900*1000000*4096)
                    struct.pack_into(">II",job,424,seconds*100,0)
                    struct.pack_into(">I",job,456,(local.hour*3600+local.minute*60)*100)
                    job[460:464]=smf_date(local)
                    out.write(job)
if __name__=="__main__":
    create()
