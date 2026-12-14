"""Generate an offline workload planning view from hourly GP series."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from scenario import format_msu, read_profiles


def render(path, label="Hourly GP workload input", products=None):
    with Path(path).open(newline="",encoding="utf-8-sig") as stream:
        cpcs=sorted({r["cpc"] for r in csv.DictReader(stream)})
    series=[]
    exact_values=[] if products and products.get("exact_profiles") else None
    common=None
    for cpc in cpcs:
        hours, profiles=read_profiles(path,cpc)
        if common is not None and hours!=common:
            raise ValueError("cross-CPC planning requires identical time coverage")
        common=hours
        for (lpar,wl),hourly in sorted(profiles.items()):
            series.append(dict(cpc=cpc,lpar=lpar,workload=wl,values=[float(hourly[h]) for h in hours]))
            if exact_values is not None:
                exact_values.append([format_msu(hourly[h]) for h in hours])
    if not series:
        raise ValueError("planning requires workload data")
    if products and products["hours"] != [h.isoformat() for h in common]:
        raise ValueError("product hours and captured GP hours do not align")
    data = dict(products=products, hours=[h.isoformat() for h in common], series=series)
    if exact_values is not None:
        data["exact_values"] = exact_values
    data["model_digest"] = sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
    data["label"] = label
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    return (Path(__file__).with_name("planning-template.html").read_text()
            .replace("/*EXACT_SCRIPT*/", Path(__file__).with_name("planning-exact.js").read_text())
            .replace("/*POLICY_SCRIPT*/", Path(__file__).with_name("planning-policy.js").read_text())
            .replace("/*INPUT_DATA*/",payload))

if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    if args.input.resolve()==args.output.resolve():
        cli.error("output collides with input")
    args.output.write_text(render(args.input),encoding="utf-8")
