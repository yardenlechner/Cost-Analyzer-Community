"""Evaluate explicit, UTC-aligned product and group evidence across a selected period."""
import argparse
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import escape
from pathlib import Path
import group_history


def utc(value):
    if not isinstance(value,str):
        raise ValueError("expected a UTC timestamp")
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.utcoffset()!=timedelta() or dt.minute or dt.second or dt.microsecond:
        raise ValueError("expected whole UTC hour")
    return dt.astimezone(timezone.utc)


def evaluate(data):
    start,end=utc(data["start"]),utc(data["end"])
    products=data["products"]
    if (start>=end or not isinstance(products,list) or not products or
            any(not isinstance(p,str) or not p.strip() for p in products) or len(set(products))!=len(products)):
        raise ValueError("invalid period or product roster")
    cpc=data["cpc"]
    if not isinstance(cpc,str) or not cpc.strip() or not isinstance(data["hours"],list):
        raise ValueError("expected a named CPC and list of evidence hours")
    supplied={}
    for evidence in data["hours"]:
        t=utc(evidence["hour_utc"])
        if t in supplied or not start<=t<end or evidence["cpc"]!=cpc or set(evidence["products"])!=set(products):
            raise ValueError("mismatched scope, timestamp, duplicate hour or product roster")
        supplied[t]=group_history.compare(evidence)
    peaks=[]
    for product in products:
        values=[]
        unknown=[]
        t=start
        while t<end:
            matching=next((r for r in supplied.get(t,{}).get("results",[]) if r["product"]==product),None)
            if matching and matching["status"]=="calculated":
                values.append((Decimal(matching["adjusted_msu"]),t.isoformat()))
            else:
                unknown.append(t.isoformat())
            t+=timedelta(hours=1)
        top=max((v for v,_ in values),default=None)
        peaks.append(dict(product=product,observed=None if top is None else str(top),complete_peak=None if unknown else str(top),
                          tied_observed_hours=[h for v,h in values if v==top],unknown_hours=unknown))
    return dict(cpc=cpc,start=start.isoformat(),end=end.isoformat(),peaks=peaks,hours=[supplied[t] for t in sorted(supplied)])


def html(report):
    def row(values,tag="td"):
        return "<tr>"+"".join(f"<{tag}>"+escape("Unknown" if x is None else str(x))+f"</{tag}>" for x in values)+"</tr>"
    sections=[]
    summary=[]
    for index,peak in enumerate(report["peaks"]):
        product=peak["product"]
        rows=[]
        peak_times=set(peak["tied_observed_hours"])
        for hour in report["hours"]:
            result=next(item for item in hour["results"] if item["product"]==product)
            sources=result["contributors"] or {}
            contributors=", ".join(f"{name} ({kind}): {value}" for kind,values in sources.items()
                                   for name,value in values.items() if Decimal(value)!=0)
            detail=", ".join(result["reasons"]) or contributors or "0"
            label=hour["hour_utc"]+(" · observed peak" if hour["hour_utc"] in peak_times else "")
            rows.append(row([label,result["individual_sum_msu"],result["adjusted_msu"],detail]))
        summary.append(f'<tr><td><a href="#product-{index}">'+escape(product)+'</a></td>'+
                       ''.join('<td>'+escape(str(value) if value is not None else "Unknown")+'</td>'
                               for value in (peak["observed"],peak["complete_peak"],len(peak["unknown_hours"])))+'</tr>')
        missing=(', '.join(escape(t) for t in peak["unknown_hours"]))
        sections.append(f'<section id="product-{index}"><h3>'+escape(product)+'</h3>'+
                        ('<p>Unresolved hours: '+missing+'</p>' if missing else '')+
                        '<table>'+row(["UTC hour","Before group (MSU)","After group (MSU)","Contributors / unresolved reason"],"th")+
                        ''.join(rows)+'</table><p><a href="#peaks">Return to peaks</a></p></section>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Product group capacity</title>'
            '<style>body{font:16px system-ui;max-width:1050px;margin:2rem auto;color:#193039;padding:0 1rem}section{overflow:auto}table{border-collapse:collapse;width:100%}th,td{padding:.6em;text-align:left;border-bottom:1px solid #ced8dd}th{background:#eef3f3}</style>'
            '<h1>Product group capacity</h1><p>'+escape(report["cpc"])+' · '+escape(report["start"])+' to '+escape(report["end"])+' (exclusive)</p>'
            '<p>Declared hourly eligibility, individual MSUs and group membership. Group limits apply to the active members for each product.</p><section id="peaks"><h2>Period peaks</h2><table>'+
            row(["Product","Observed MSU","Complete-period peak MSU","Unknown hours"],"th")+
            "".join(summary)+'</table></section><h2>Hourly contributors</h2>'+''.join(sections)+'</html>')


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input",type=Path)
    cli.add_argument("--html",type=Path)
    args=cli.parse_args()
    try:
        result=evaluate(json.loads(args.input.read_text(),object_pairs_hook=group_history.unique_pairs))
        if args.html:
            if args.html.resolve()==args.input.resolve():
                raise ValueError("output collides with input")
            args.html.write_text(html(result),encoding="utf-8")
        print(json.dumps(result,indent=2))
    except (KeyError,TypeError,ValueError,OSError,ArithmeticError) as exc:
        cli.exit(2,f"{exc}\n")
