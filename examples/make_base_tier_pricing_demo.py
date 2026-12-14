"""Generate complete day-2 usage months and a separate captured-GP planning model."""
import argparse
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import struct
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from make_demo import SYSTEMS, packed, rdw_record, smf_date

EXAMPLES = Path(__file__).resolve().parent
START = datetime(2024,1,2)
FEBRUARY = datetime(2024,2,2)
END = datetime(2024,3,2)
HOUR = timedelta(hours=1)
AT_TIER = "AT-TIER"
ABOVE = "ABOVE-TIER"
ZERO = "ACTIVE-ZERO"
INACTIVE = "INACTIVE"
EXCLUDED = "EXCLUDED"
FLAT = "LEGACY-FLAT"
OMITTED = "NOT-IN-NAMED-TABLE"
FIRST = "Site scenario"
NEXT = "Site renewal"


def rule(base="100", first="2", extra="3"):
    return {"base_if_active":base,"bands":[{"up_to":"10","rate":first},{"up_to":None,"rate":extra}]}


def hourly_record(system, hour, msu):
    """Extend the project's explicit synthetic Type 70 layout to a whole hour."""
    data = bytearray(rdw_record(system,hour,msu))
    end = hour + HOUR
    struct.pack_into(">I",data,6,((end.hour*60+end.minute)*60+end.second)*100)
    data[10:14] = smf_date(end)
    product = struct.unpack_from(">I",data,28)[0]
    data[product+18:product+22] = packed("6000000")
    struct.pack_into(">I",data,product+24,3600)
    return data


def write_months(root, *, gap=False, product_copy=False):
    root.mkdir(parents=True,exist_ok=True)
    capture, config, activity = (root / f"base-tier-{suffix}" for suffix in ("monthly.rdw","monthly-model.json","activity.csv"))
    products = {key:{} for key in (AT_TIER,ABOVE,ZERO,INACTIVE,EXCLUDED,FLAT,OMITTED)}
    products[AT_TIER]["bands"] = [{"up_to":None,"rate":"1"}]
    products[OMITTED]["bands"] = [{"up_to":None,"rate":"7"}]
    scopes = {AT_TIER:{"DM01"},ABOVE:{"DM02"},ZERO:{"DM03"},INACTIVE:set(),EXCLUDED:{"DM01"},
              FLAT:{"DM01"},OMITTED:{"DM01"}}
    with capture.open("wb") as output, activity.open("w",newline="",encoding="utf-8") as stream:
        writer = csv.writer(stream,lineterminator="\n")
        writer.writerow(("cpc","lpar","hour","product","active"))
        for index in range((END-START)//HOUR):
            hour = START + index*HOUR
            # February 1 at 23:00 is January in the site's day-2 basis; March 1
            # at 23:00 is February. Other hourly utilization is known zero.
            peak = (10,11,0) if hour==FEBRUARY-HOUR else (11,10,0) if hour==END-HOUR else (0,0,0)
            for system, msu in zip(SYSTEMS,peak):
                cpc,_,sid,lpar,*_ = system
                if not (gap and sid=="DM01" and hour==FEBRUARY):
                    output.write(hourly_record(system,hour,msu))
                writer.writerows((cpc,lpar,hour.isoformat(),product,int(sid in members)) for product,members in scopes.items())
    model = dict(start=START.isoformat(),end=END.isoformat(),interval_minutes=60,
        usage_period="bmc",cpcs={"CPC-A":["DEMOA1","DEMOA2"],"CPC-B":["DEMOB1"]},currency="DEMO",products=products,
        evaluation_cost_tables={
            FIRST:{**{key:rule() for key in scopes if key not in (FLAT,OMITTED)},FLAT:{"flat_if_active":"7"}},
            NEXT:{**{key:rule("110","2.50","4.25") for key in scopes if key not in (FLAT,OMITTED)},FLAT:{"flat_if_active":"8"}},
        },
        monthly_cost_table_events={"2024-01":FIRST,"2024-02":NEXT},
        billing_months={"2024-01":"2024-04","2024-02":"2024-05"},
        exclude89=[dict(cpc="CPC-A",products=[EXCLUDED],start=START.isoformat(),resume=END.isoformat())]
    )
    if product_copy:
        model["evaluation_cost_tables"][FIRST][ABOVE] = rule("55", "4", "7")
        model["evaluation_cost_tables"][FIRST][ABOVE]["bands"][0]["up_to"] = "8"
    config.write_text(json.dumps(model,indent=2)+"\n",encoding="utf-8")
    return capture,config,EXAMPLES/"synthetic70-map.csv",activity


def write_planning(root, *, product_copy=False):
    root.mkdir(parents=True,exist_ok=True)
    config = root/"base-tier-planning-model.json"
    model = json.loads((EXAMPLES/"committee-model.json").read_text(encoding="utf-8"))
    model["products"][INACTIVE] = {"activity":{"type":"no89","members":"NONE"}}
    model.update(evaluation_cost_tables={
        FIRST:{key:rule() for key in model["products"]},
        NEXT:{key:rule("110","2.50","4.25") for key in model["products"]},
    },monthly_cost_table_events={"2025-01":FIRST,"2025-02":NEXT})
    if product_copy:
        model["evaluation_cost_tables"][FIRST]["DEMO-DECLARED"] = rule("55", "4", "7")
        model["evaluation_cost_tables"][FIRST]["DEMO-DECLARED"]["bands"][0]["up_to"] = "8"
    config.write_text(json.dumps(model,indent=2)+"\n",encoding="utf-8")
    return EXAMPLES/"gp-control.rdw",config,EXAMPLES/"committee-job-map.csv"


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory",type=Path)
    cli.add_argument("--gap",action="store_true",help="leave an unresolved capacity sample in February")
    cli.add_argument("--product-copy",action="store_true",help="give the copy example's target different original rates and a breakpoint")
    arguments=cli.parse_args()
    for path in (*write_months(arguments.directory,gap=arguments.gap,product_copy=arguments.product_copy),
                 *write_planning(arguments.directory,product_copy=arguments.product_copy)):
        print(path)
