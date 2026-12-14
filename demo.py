"""Run and verify all three bundled case studies; no network or site inputs."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
EX = BASE / "examples"

def execute(script, *args):
    return subprocess.check_output([sys.executable,str(BASE/script),*map(str,args)],text=True)

def main():
    with tempfile.TemporaryDirectory() as temp:
        intervals=Path(temp)/"intervals.csv"
        execute("smf70.py",EX/"synthetic70.rdw",intervals,"--map",EX/"synthetic70-map.csv")
        raw=json.loads(execute("analyze.py",intervals,EX/"raw-model.json"))
    expected=json.loads((EX/"synthetic70-expected.json").read_text())
    peaks={p["cpc"]:int(p["peak_msu"]) for p in raw["peaks"] if p["coverage_complete"]}
    if peaks != expected["peak_msu"]:
        raise ValueError("binary fixture peak mismatch")
    for h in raw["hours"]:
        i=expected["hour_start_labels"].index(h["hour"][11:16])
        for l,v in h["lpar_means"].items():
            if int(v)!=expected["lpar_hourly_msu"][l][i]:
                raise ValueError("hourly LPAR fixture mismatch")
    priced=json.loads(execute("analyze.py",EX/"published-hours.csv",EX/"model.json","--activity",EX/"presence.csv"))
    p={row["product"]:row for row in priced["peaks"]}
    if (p["zOS"]["peak_msu"],p["Db2"]["peak_msu"],p["zOS"]["estimated_period_peak_charge"])!=("130","75","230"):
        raise ValueError("published example or illustrative tariff mismatch")
    scenario=json.loads(execute("scenario.py",EX/"workloads.csv","--cpc","C1","--lpar","P1","--workload","BATCH","--shift-hours","6"))
    print("Synthetic binary (48 records):",peaks)
    print("IBM published illustration (five visible hours): z/OS 130; Db2 75.")
    print("Invented progressive tariff on z/OS peak: 230 DEMO units.")
    print("Synthetic workload shift:",json.dumps({k:v for k,v in scenario.items() if k!="windows" and not isinstance(v,list)},ensure_ascii=False))

if __name__ == "__main__":
    main()
