"""Portable selected CPC chart and exact evidence table, without client-side arithmetic."""
from base64 import b64encode
from decimal import Decimal, localcontext
from fractions import Fraction
from html import escape
import json

from contract_cpc_summary import csv_bytes
from contract import month_key
from tfp_production_plan import exact

OBS = {
    "complete": "Complete raw observation",
    "partial": "Partial observation, not a billing-month peak",
    "unavailable": "No complete concurrent raw hour",
    "unverified_scope": "Unverified writer or clock scope",
    "outside_capture": "Outside the modeled capture",
}
SERIES = (
    ("observed_peak_r4ha_msu_per_hour", "Observed raw peak", "#134e68", -4, False),
    ("projected_peak_r4ha_msu_per_hour", "Site-supplied projection", "#a04d11", 4, True),
)
HEADERS = (
    "Billing month", "Usage month", "Site-local usage window", "Physical CPC / modeled LPARs", "Raw coverage",
    "Observed raw peak (MSU/h)", "Partial sample maximum (MSU/h)", "Site-supplied projection (MSU/h)",
)


def show(value):
    return "—" if value is None else escape(str(value))


def download(name, data, label):
    encoded = b64encode(data).decode("ascii")
    return f'<a download="{name}" href="data:text/csv;base64,{encoded}">{label}</a>'


def times_column(row, prefix):
    amount = row[prefix + "_peak_r4ha_msu_per_hour"]
    local = row[prefix + "_peak_hours_local"]
    utc = row[prefix + "_peak_hours_utc"]
    if amount is None:
        return "—"
    points = "".join(f'<li>{show(site)} site · {show(zulu)} UTC</li>' for site, zulu in zip(local, utc))
    label = "Peak hour" if len(local) == 1 else f"{len(local)} tied peak hours"
    return f'{show(amount)}<details><summary>{label}</summary><ul>{points}</ul></details>'


def table(rows, identifier):
    header = "".join(f'<th scope="col">{value}</th>' for value in HEADERS)
    body = []
    for i, row in enumerate(rows):
        first = f'<th scope="row">{show(row["billing_month"])}</th>'
        reasons = ", ".join(issue.replace("_", " ") for issue in row["scope_issues"])
        cells = [
            show(row["usage_month"]),
            f'{show(row["period_start"])} to {show(row["period_end_exclusive"])} exclusive',
            show(row["physical_cpc"]) + "<br>" + ", ".join(show(lpar) for lpar in row["roster_lpars"]),
            f'{row["raw_r4ha_hours"]}/{row["expected_hours"]} hours · {row["outside_model_hours"]} outside model'
            f'<br>{OBS[row["observed_status"]]}' + (f'<br>{show(reasons)}' if reasons else ""),
            times_column(row, "observed"), times_column(row, "partial_sample"),
            show(row["projected_peak_r4ha_msu_per_hour"]),
        ]
        body.append(f'<tr id="{identifier}-{i}">{first}'+ "".join(f'<td>{value}</td>' for value in cells) + "</tr>")
    return f'<div class="scroll"><table id="{identifier}"><thead><tr>{header}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def chart(rows, identifier, cpc, upper):
    plotted = [Fraction(row[key]) for row in rows for key, *_ in SERIES if row[key] is not None]
    if not plotted:
        return '<p class="empty-chart">No complete observed or supplied projected peaks for the mapped billing months.</p>'
    width = max(520, 90 + len(rows) * 63)
    svg = [f'<svg viewBox="0 0 {width} 230" width="{width}" height="230" role="group" aria-label="{show(cpc)} peak R4HA in MSU/h by billing month">']
    x_start, x_last = 73, width - 31
    x = lambda i: (x_start + x_last) / 2 if len(rows) == 1 else x_start + i * (x_last - x_start) / (len(rows)-1)
    y = lambda value: 187 - float(value / upper) * 160
    upper_text = exact(upper)
    tick = upper_text
    if len(tick) > 10:
        with localcontext() as context:
            context.prec = 6
            tick = "≈" + format(Decimal(upper.numerator) / Decimal(upper.denominator), "g")
    svg.append('<text x="57" y="14" text-anchor="end">MSU/h</text>')
    for value, label in ((upper, tick), (Fraction(), "0")):
        yy = y(value)
        svg.append(f'<line x1="64" y1="{yy:.2f}" x2="{width-14}" y2="{yy:.2f}" stroke="#91a8aa"/>'
                   f'<text x="57" y="{yy+4:.2f}" text-anchor="end"><title>{show(exact(value))} MSU/h</title>{show(label)}</text>')
    for i, row in enumerate(rows):
        month = row["billing_month"]
        svg.append(f'<text x="{x(i):.2f}" y="211" text-anchor="middle">{show(month)}</text>')
    for key, name, color, shift, projected in SERIES:
        previous = None
        marks = []
        for i, row in enumerate(rows):
            lexical = row[key]
            if lexical is None:
                previous = None
                continue
            month = row["billing_month"]
            xpos, ypos = x(i) + shift, y(Fraction(lexical))
            identity = row["physical_cpc"]
            if (previous is not None and month_key(month) == previous[0] + 1 and
                    (projected or identity == previous[3])):
                _, px, py, _ = previous
                dash = ' stroke-dasharray="5 4"' if projected else ""
                svg.append(f'<line class="{"projected-segment" if projected else "observed-segment"}" '
                           f'x1="{px:.2f}" y1="{py:.2f}" x2="{xpos:.2f}" y2="{ypos:.2f}" stroke="{color}"'
                           f' stroke-width="2"{dash}/>')
            previous = (month_key(month), xpos, ypos, identity)
            detail = f'{month} · {name} · {lexical} MSU/h'
            mark = (f'<rect x="{xpos-4:.2f}" y="{ypos-4:.2f}" width="8" height="8" fill="white" stroke="{color}" stroke-width="2"/>'
                    if projected else f'<circle cx="{xpos:.2f}" cy="{ypos:.2f}" r="4.5" fill="{color}"/>')
            kind = "projected-point" if projected else "observed-point"
            marks.append(f'<a class="{kind}" href="#{identifier}-{i}" data-peak-row="{identifier}-{i}" '
                         f'aria-label="{show(detail)}"><title>{show(detail)}</title>{mark}</a>')
        svg.extend(marks)
    return '<div class="scroll chart">' + "".join(svg) + '</svg></div>'


def panel(report, cpc, i, upper):
    rows = [row for row in report["rows"] if row["cpc"] == cpc]
    billed = [row for row in rows if row["row_kind"] == "billing"]
    unmapped = [row for row in rows if row["row_kind"] == "unmapped_usage"]
    physical = sorted({row["physical_cpc"] for row in billed if row["observed_status"] == "complete"})
    drift = ('<p class="diagnostic">Different verified physical CPCs appear under this alias. '
             'The observed line is broken at every identity change.</p>' if len(physical) > 1 else "")
    scope = f'cpc-billing-{i}'
    billed_output = table(billed, scope) if billed else "<p>No billing months are mapped explicitly for this report.</p>"
    audit = ("<h3>Observed usage without a billing mapping</h3>"
             "<p>These rows remain available as usage evidence. They are not on the billing trend.</p>" +
             table(unmapped, f"cpc-unmapped-{i}")) if unmapped else ""
    return f'''<section id="cpc-trend-{i}" data-cpc-panel>
<h2>{show(cpc)}</h2>
{drift}{chart(billed, scope, cpc, upper) if billed else ""}
{billed_output}{audit}
</section>'''


def render(report, archive_csv):
    choices = "".join(f'<label><input type="checkbox" value="{i}" checked data-cpc-choice> {show(cpc)}</label>'
                      for i, cpc in enumerate(report["cpcs"]))
    upper = max((Fraction(row[key]) for row in report["rows"] if row["row_kind"] == "billing"
                 for key, *_ in SERIES if row[key] is not None), default=Fraction()) or Fraction(1)
    panels = "".join(panel(report, cpc, i, upper) for i, cpc in enumerate(report["cpcs"]))
    all_csv = download("contract-cpc-summary.csv", archive_csv, "Download all CPCs CSV")
    header = archive_csv.decode("utf-8-sig").partition("\r\n")[0] + "\r\n"
    records = [csv_bytes(report, cpc).decode("utf-8-sig").partition("\r\n")[2] for cpc in report["cpcs"]]
    csv_data = json.dumps([header, records]).replace("<", r"\u003c")
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Contract CPC summary</title>
<style>
body{{margin:2rem auto;padding:0 1.2rem;max-width:94rem;font:1rem/1.45 system-ui;color:#17313a;background:#f4f8f8}}
a{{color:#145773}} header{{max-width:93ch}} .scroll{{overflow:auto}}
.cpc-panels{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,34rem),1fr));gap:1.4rem}}
.cpc-panels>section{{min-width:0}}
table{{border-collapse:collapse;background:white}} th,td{{text-align:left;vertical-align:top;border:1px solid #c8d9d9;padding:.55rem}}
th{{background:#e4efee}} td ul{{margin:.4rem 0;padding-left:1.2rem;min-width:15rem}} summary{{cursor:pointer}}
svg{{font:12px system-ui;fill:#17313a;display:block;background:white}} svg a:focus{{outline:2px solid #153a75}}
tr:focus{{outline:2px solid #175d63}} .diagnostic{{background:#fff1d3;padding:.6rem}} label{{margin-right:1rem}}
.legend strong:first-child{{color:#134e68}} .legend strong:last-child{{color:#a04d11}}
</style></head><body><main>
<header><a href="summary.html">Capacity report</a><h1>Contract CPC summary</h1>
<p>{show(report["basis"])}</p>
<p class="legend"><strong>● Observed raw peak</strong> · <strong>□ Site-supplied projection</strong>. Charts share a scale and show only explicit billing labels. A partial maximum or an unknown value does not get an observed point. No line crosses an omitted billing month or a different physical CPC.</p>
</header>
<fieldset id="contract-cpc-picker"><legend>Displayed CPCs</legend>{choices}
<button type="button" id="contract-cpc-select-all">Select all</button>
<button type="button" id="contract-cpc-select-none">Clear all</button></fieldset>
<p><a id="contract-cpc-selected-csv" download="contract-cpc-summary-selected.csv">Download selected CPCs CSV</a> · {all_csv}</p>
<p id="contract-cpc-no-selection" hidden>Choose at least one CPC to display and download a selection.</p>
<div class="cpc-panels">{panels}</div>
<section><h2>Observation scope</h2><p>{show(report["denominator_basis"])}</p><p>{show(report["coverage_basis"])}</p>
<p>Projections are explicitly submitted values in MSU/h on modeled CPC aliases. They are not derived or validated from the capture and are never substituted for observations. A measured or submitted zero is a value.</p></section>
</main><script>
const [csvHeader,csvRecords]={csv_data};
const choices=[...document.querySelectorAll('[data-cpc-choice]')];
const selectedCsv=document.getElementById('contract-cpc-selected-csv');
const sync=()=>{{
 const selected=[];
 for(const checkbox of choices){{
   const index=Number(checkbox.value);
   document.getElementById('cpc-trend-'+index).hidden=!checkbox.checked;
   if(checkbox.checked)selected.push(csvRecords[index]);
 }}
 if(selectedCsv.href.startsWith('blob:'))URL.revokeObjectURL(selectedCsv.href);
 selectedCsv.hidden=!selected.length;
 document.getElementById('contract-cpc-no-selection').hidden=!!selected.length;
 if(selected.length)selectedCsv.href=URL.createObjectURL(new Blob(['\uFEFF',csvHeader,...selected],{{type:'text/csv;charset=utf-8'}}));
 else selectedCsv.removeAttribute('href');
}};
document.getElementById('contract-cpc-picker').addEventListener('change',sync);
for(const [button,value] of [['contract-cpc-select-all',true],['contract-cpc-select-none',false]]){{
 document.getElementById(button).addEventListener('click',()=>{{
   for(const checkbox of choices)checkbox.checked=value;
   sync();
 }});
}}
sync();
document.addEventListener('click',event=>{{
 const link=event.target.closest('[data-peak-row]');
 if(!link)return;
 const row=document.getElementById(link.dataset.peakRow);
 if(!row)return;
 event.preventDefault();row.tabIndex=-1;row.focus({{preventScroll:true}});row.scrollIntoView({{block:'nearest'}});
}});
</script></body></html>'''
