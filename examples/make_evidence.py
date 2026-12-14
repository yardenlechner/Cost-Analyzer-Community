"""Regenerate the synthetic product-evidence example that accompanies synthetic70.rdw."""
import json
from pathlib import Path
import struct
import sys
from datetime import timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from make_demo import START, SYSTEMS, smf_date, ebcdic


def record(sid, start, active):
    end = start + timedelta(hours=1)
    data = bytearray(184 + 80 * active)
    struct.pack_into(">H", data, 0, len(data))
    data[4:6] = bytes([0x5e, 89])
    data[14:18] = ebcdic(sid, 4)
    data[18:22] = ebcdic("STC", 4)
    struct.pack_into(">HI", data, 22, 1, 52)
    for pos, ptr, size, count in [(28,80,48,1), (36,128,56,1), (44,184,80,active)]:
        struct.pack_into(">IHH", data, pos, ptr, size, count)
    data[80:88], data[128:136] = ebcdic("SMF",8), ebcdic(sid+"SYS",8)
    for pos, t in ((6,end), (100,start), (108,end), (136,start), (144,end)):
        struct.pack_into(">I", data, pos, t.hour * 360000)
        data[pos+4:pos+8] = smf_date(t)
    if active:
        data[184:240] = ebcdic("DEMO",16) + ebcdic("DEMOAPP",16) + ebcdic("1",8) + ebcdic("",8) + ebcdic("DM000001",8)
    return data


def create(directory):
    model=json.loads((directory/"raw-model.json").read_text())
    model["currency"]="DEMO"
    model["registration_extract_complete"]=True
    model["registration_systems"]=[{"sid":sid, "system":sid+"SYS", "cpc":cpc, "lpar":lpar}
                                  for cpc,_,sid,lpar,_,_ in SYSTEMS]
    model["products"]={
        "DEMO-REGISTERED":{"activity":{"type":"registration89", "owner":"DEMO", "product_ids":["DM000001"]},
                           "bands":[{"up_to":None, "rate":"1"}]},
        "DEMO-DECLARED":{"activity":{"type":"no89","members":[{"cpc":"CPC-A","lpar":"DEMOA1"}]}}
    }
    model["aggregate_groups"]=[{"name":"Both synthetic CPCs","product":"DEMO-REGISTERED",
                                "cpcs":["CPC-A","CPC-B"],"bands":[{"up_to":None,"rate":"1"}]}]
    with (directory/"evidence89.rdw").open("wb") as out:
        for hour in range(4):
            for _,_,sid,_,_,_ in SYSTEMS:
                active = sid == "DM01" or (sid == "DM02" and hour >= 2) or (sid == "DM03" and hour < 2)
                out.write(record(sid, START+timedelta(hours=hour), active))
    (directory/"evidence-model.json").write_text(json.dumps(model,indent=2)+"\n")


if __name__ == "__main__":
    create(Path(__file__).parent)
