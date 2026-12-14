"""Generate invented site Container activity and known native comparator inputs."""
import argparse
import csv
from datetime import timedelta, timezone
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.make_monthly_container_peaks_demo import CPC, A, B, clock
from examples.make_monthly_peak_contributors_demo import START, FEBRUARY, HOUR, HALF, record
from monthly_container_activity import FIELDS, UNIT

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = "DEMO-PRODUCT"
LPAR = "SHARED"


def write_activity(path, observations):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        for cpc, lpar, solution, hour, value in observations:
            utc = (hour - 2*HOUR).replace(tzinfo=timezone.utc)
            writer.writerow((cpc,lpar,solution,hour.isoformat(),utc.isoformat(),UNIT,value))
    return path


def write_portable_activity(path):
    return write_activity(path, (
        (CPC,A,"Whole-Site-A",clock(8),"38.125"), (CPC,A,"Whole-Site-A",clock(9),"38.125"),
        (CPC,A,"Whole-Site-A",clock(10),"3"), (CPC,A,"Whole-Site-A",clock(11),"2"),
        (CPC,B,"Tenant-Site-B",clock(8),"0"), (CPC,B,"Tenant-Site-B",clock(11),"0"),
    ))


def write_inputs(directory, *, variant="complete"):
    directory.mkdir(parents=True,exist_ok=True)
    capture, model, mapping, activity, declarations, reductions, given = (
        directory / f"container-{suffix}" for suffix in
        ("capture.rdw","model.json","map.csv","product.csv","declarations.txt","reductions.csv","activity-r4ha.csv"))
    cpcs = {"CPC-A":[LPAR],"CPC-B":[LPAR]}
    end = FEBRUARY + 4*HOUR  # Show the day-two cutoff and partial next month.
    config = dict(start=START.isoformat(),end=end.isoformat(),interval_minutes=30,usage_period="bmc",
        cpcs=cpcs,products={PRODUCT:{}},billing_months={"2024-01":"2024-04","2024-02":"2024-05"},
        container_command_map={"cpcs":{"3931-00001":"CPC-A"}, "lpars":{"CPC-A":{LPAR:LPAR}}},
        container_peak_detail={"reduction_component":"Container", "collocated":[
            dict(cpc="CPC-B",lpar=LPAR,solution_id="Tenant-B",policy="POLICY",tenant_class="TENANT")]},
        reduction_policy={"components":["Container"],"cpc_components":["Container"],
                          "product_components":{PRODUCT:["Container"]}})
    if variant == "alias":
        cpcs["CPC-B"].append("NEXT")
        config["container_peak_detail"]["collocated"].append(
            dict(cpc="CPC-B",lpar="NEXT",solution_id="Tenant-Next",policy="POLICY",tenant_class="LATER"))
    model.write_text(json.dumps(config,indent=2)+"\n",encoding="utf-8")
    declarations.write_text(f'CONTAINER CPC=3931-00001,IMAGE_ID={LPAR},ID=Whole-A\n'
                            'UPDATE CONTAINER,ID=Whole-A,SET_NAME="Online, Central"\n', encoding="ascii")
    writers = (("CPC-A","A001",LPAR,1,1),("CPC-B","B001",LPAR,2,1))
    solutions = {"CPC-A":"Whole-A","CPC-B":"Tenant-B"}
    map_rows = "".join(f"{sid},{cpc},{lpar}\n" for cpc,sid,lpar,*_ in writers)
    if variant == "alias":
        map_rows += "B002,CPC-B,NEXT\n"
    mapping.write_text("sid,cpc,lpar\n"+map_rows,encoding="ascii")
    observations = []
    with capture.open("wb") as output, activity.open("w",newline="",encoding="ascii") as presence, \
            reductions.open("w",newline="",encoding="ascii") as credits:
        register,cost = (csv.writer(stream,lineterminator="\n") for stream in (presence,credits))
        register.writerow(("cpc","lpar","hour","product","active"))
        cost.writerow(("cpc","lpar","hour","component","reduction_msu"))
        for index in range((end-START)//HOUR):
            hour = START + index*HOUR
            for cpc,sid,lpar,machine,part in writers:
                model_alias = "NEXT" if variant == "alias" and cpc == "CPC-B" and 48 <= index else lpar
                if model_alias != lpar:
                    sid = "B002"
                raw = (160 if 12 <= index <= 16 else 124 if index in (8,9) else 10) if cpc == "CPC-A" else 30 if cpc == "CPC-B" and 18 <= index <= 21 else 10
                source = (cpc,sid,lpar,9 if variant == "handoff" and cpc == "CPC-B" and 60 <= index < 100 else machine,part)
                for stamp in (hour,hour+HALF):
                    output.write(record(stamp,raw,source,None))
                register.writerow((cpc,model_alias,hour.isoformat(),PRODUCT,int(not (cpc == "CPC-A" and index == 16 and variant == "inactive"))))
                if index in (15,16):
                    cost.writerow((cpc,model_alias,hour.isoformat(),"Container","1.25" if index == 15 else "3.5"))
                if variant == "missing" and cpc == "CPC-B" and index == 66:
                    continue
                solution = "Tenant-Next" if model_alias == "NEXT" else solutions[cpc]
                if variant == "membership" and cpc == "CPC-A" and index == 67:
                    solution = "Future-Term"
                amount = "123.00000000000000000007" if cpc == "CPC-A" and index in (8,9) else "0"
                observations.append((cpc,model_alias,solution,hour,amount))
    observations.append(("CPC-A",LPAR,"Whole-A",START-HOUR,"9999"))
    write_activity(given,observations)
    return capture,model,mapping,activity,declarations,reductions,given


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--variant",default="complete",choices=("complete","missing","membership","handoff","alias","inactive"))
    options = parser.parse_args()
    for result in write_inputs(options.directory,variant=options.variant):
        print(result)
