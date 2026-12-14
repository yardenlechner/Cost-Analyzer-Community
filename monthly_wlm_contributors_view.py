"""Portable explicit monthly WLM window comparison."""
from base64 import b64encode
from html import escape
import json

from monthly_wlm_contributors import CSV_HEADER, csv_row
from tfp_production_plan_view import STYLE, table

TITLE = "Monthly WLM workload contributors"


def download(name, label, data, content_type="application/json"):
    encoded = b64encode(data).decode("ascii")
    return f'<a download="{name}" href="data:{content_type};base64,{encoded}">{escape(label)}</a>'


def shown(value):
    return "—" if value is None else str(value)


def side_view(role, side):
    title = role.capitalize()
    billing = " · billing " + side["billing_month"] if side["billing_month"] else ""
    period = f'{side["usage_month"]}{billing} · {side["period_start"]} to {side["period_end_exclusive"]} (exclusive)'
    raw = side["raw_month_coverage"]
    coverage = ("Complete raw usage month" if side["raw_month_complete"] else "Incomplete raw usage month") + (
        f' · {raw["observed"]}/{raw["expected"]} rankable · {raw["excluded"]} fully excluded · '
        f'{raw["outside_model"]} outside model · {raw["missing_capacity"]} missing capacity · '
        f'{raw["unknown_activity"]} unknown activity')
    peak = ("No observed raw product peak" if side["selected_peak_hour"] is None else
            f'{side["raw_peak_msu"]} raw MSU · endpoint {side["selected_peak_hour"]} '
            f'({len(side["tied_peak_hours"])} tied occurrences) · {side["window_start_local"]} to '
            f'{side["window_end_exclusive_local"]} local (exclusive)')
    matches = f'{side["matched_lpar_hours"]}/{side["expected_lpar_hours"]} eligible or unresolved LPAR-hours have matched service records'
    roster = ", ".join(side["endpoint_eligible_lpars"]) or "none established"
    captured = (f'Known scope subtotal {shown(side["known_scope_gp_seconds"])} GP seconds · '
                f'measured scope total {shown(side["measured_scope_gp_seconds"])} GP seconds')
    cells = ((cell["capture_status"] not in ("measured",None),
              (cell["lpar"],cell["hour_local"],cell["hour_utc"],cell["endpoint_scope_status"],cell["scope_status"],
               cell["capture_status"],cell["service_definition"])) for cell in side["cells"])
    ledger = table(title+" hourly evidence", ("LPAR","Local hour","UTC hour","Endpoint eligibility",
                     "Window eligibility or clock","Capture status","WLM service definition"), cells)
    options = "".join(f'<option value="{escape(hour)}"{" selected" if hour == side["selected_peak_hour"] else ""}>{escape(hour)}</option>'
                      for hour in side["tied_peak_hours"])
    return (f'<section id="wlm-{role}"><h2>{title} window</h2><p>{escape(period)}</p>'
            f'<p>{escape(coverage)}</p><p>{escape(peak)}</p><p>Endpoint eligible LPARs · {escape(roster)}.</p>'
            f'<p>{escape(matches)}. {escape(captured)}.</p><label>{title} raw tie for a new selection '
            f'<select id="wlm-{role}-tie"{" disabled" if not options else ""}>{options}</select></label>'
            f'<details><summary>{title} LPAR-hour evidence</summary>{ledger}</details></section>')


def render(report, csv, structured):
    selection = report["selection"]
    rows = []
    for row in report["rows"]:
        label = " / ".join(row[k] or "—" for k in ("sysplex","policy","workload"))
        values = [row[role][key] for role in ("reference","compared")
                  for key in ("status","known_gp_seconds","gp_seconds","share_percent","rank")]
        rows.append((False, (label,*values,row["gp_seconds_change"],row["rank_move"])))
    fields = ("Workload · sysplex / policy / name", *(f"{role} {measure}" for role in ("Reference","Compared")
               for measure in ("evidence","known GP seconds","GP seconds","share %","rank")),
              "Change in GP seconds","Rank move")
    grid = table("Captured workload contributions",fields,rows,numeric=(2,3,4,5,7,8,9,10,11,12))
    source = {"selection":selection, "csvHeader": CSV_HEADER, "csvRows":[csv_row(report,row) for row in report["rows"]]}
    control = json.dumps(source,ensure_ascii=True).replace("<","\\u003c")
    audited_selection = (json.dumps(selection,indent=2)+"\n").encode("utf-8")
    options = "".join(f'<option value="{i}">{escape(row[1][0])}</option>' for i,row in enumerate(rows))
    status = ("Comparable captured contributions at selected peak occurrences" if report["comparison_status"] == "comparable"
              else "Change withheld · " + "; ".join(report["withheld_reasons"]))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE}p.links{{max-width:none;display:flex;flex-wrap:wrap;gap:1rem}}[hidden]{{display:none}}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>{escape(selection['cpc'])} · {escape(selection['product'])}. {escape(report['basis'])}</p>
<p id="wlm-comparison-status" role="status">{escape(status)}.</p>
<p>Each window is four site hours ending after the selected endpoint hour. Measured zero is distinct from missing. No ordinary or tenant report classes are added. Matching names do not verify policy revision or business equivalence.</p>
{side_view("reference",report["reference"])}{side_view("compared",report["compared"])}
<p>Use the tie controls to download another exact selection and submit it with the same model and capture. The evidence below stays scoped to the audited occurrences until a new build.</p>
<p class="links"><a id="wlm-revised" download="monthly-wlm-selection.json" href="#">Download chosen tie selection</a>
{download("monthly-wlm-selection.json","Download audited selection",audited_selection)}
{download("monthly-wlm-contributors.json","Download audit JSON",structured)}</p>
<label>Display and export workload <select id="wlm-filter"><option value="">All workloads</option>{options}</select></label>
<p id="wlm-export"><a id="wlm-csv" href="data:text/csv;charset=utf-8;base64,{b64encode(csv).decode('ascii')}"
 download="monthly-wlm-contributors.csv">Download scoped CSV</a></p>
<div id="wlm-grid">{grid}</div>
<script type="application/json" id="wlm-data">{control}</script>
<script>(()=>{{
 const get=id=>document.getElementById(id);
 const data=JSON.parse(get('wlm-data').textContent);
 const encode=(type,text)=>'data:'+type+';charset=utf-8,'+encodeURIComponent(text);
 const filter=get('wlm-filter');
 function draw(){{
   const selected=filter.value;
   Array.from(get('wlm-grid').querySelectorAll('tbody tr')).forEach((row,i)=>row.hidden=!!selected&&i!==Number(selected));
   get('wlm-csv').href=encode('text/csv','\ufeff'+data.csvHeader+
     (selected?data.csvRows[Number(selected)]:data.csvRows.join('')));
 }}
 function newSelection(){{
   const selection={{...data.selection}};
   for(const role of ['reference','compared']){{
     const value=get('wlm-'+role+'-tie').value;
     if(value)selection[role+'_peak_hour']=value;
   }}
   get('wlm-revised').href=encode('application/json',JSON.stringify(selection,null,2)+'\\n');
 }}
 filter.onchange=draw;
 get('wlm-reference-tie').onchange=get('wlm-compared-tie').onchange=newSelection;
 draw();newSelection();
}})();</script></html>"""
