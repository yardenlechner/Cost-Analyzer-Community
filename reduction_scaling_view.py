"""Portable reduction scaling plan and exact component/hour evidence."""
from usage_period import period_label
from base64 import b64encode
from collections import defaultdict
from fractions import Fraction
from html import escape

from reduction_scaling_plan import fixed

STATUS = {
    "rankable": "Observed", "excluded": "Fully excluded", "missing_capacity": "Missing gross capacity",
    "unknown_activity": "Unknown product activity", "missing_component": "Missing required component",
}
EVIDENCE = {
    "missing_component": "Component absent, not zero", "gross_unavailable": "Modeled input only, gross unavailable",
    "known_zero": "Explicit zero", "scaled": "Scaled supplied amount",
}
SERIES = (
    ("gross_msu", "Gross", "#184560"),
    ("baseline_adjusted_msu", "Baseline adjusted", "#947034"),
    ("modeled_adjusted_msu", "Modeled adjusted", "#047456"),
)


def show(value):
    return "—" if value is None else escape(str(fixed(value)))


def download(payload, name, label, mime="text/csv"):
    data = b64encode(payload).decode("ascii")
    return f'<a href="data:{mime};base64,{data}" download="{name}">{label}</a>'


def table(headers, rows, identifier):
    heading = "".join(f'<th scope="col">{show(value)}</th>' for value in headers)
    body = "".join("<tr>" + "".join(f"<td>{show(value)}</td>" for value in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table id="{identifier}"><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table></div>'


def chart(rows, title):
    values = [Fraction(row[key]) for row in rows for key, _, _ in SERIES if row[key] is not None]
    if not values:
        return '<p>No rankable hours for this scope.</p>'
    maximum = max(values) or Fraction(1)
    n = len(rows)
    x = lambda i: 67 + 704 * i / max(1,n-1)
    y = lambda value: 168 - float(Fraction(value)/maximum)*140
    svg = [f'<svg viewBox="0 0 800 205" role="img" aria-label="{show(title)} site-local R4HA series in MSU">',
           '<path d="M67 18v150h704" fill="none" stroke="#91a4a7"/>',
           '<text x="60" y="172" text-anchor="end">0</text>',
           '<text x="60" y="15" text-anchor="end">MSU</text>']
    for key, _, color in SERIES:
        path, marks, previous = [], [], False
        for i,row in enumerate(rows):
            value = row[key]
            if value is None:
                previous = False
                continue
            xpos,ypos = x(i),y(value)
            path.append(f'{"L" if previous else "M"} {xpos:.2f} {ypos:.2f}')
            if n <= 72:
                marks.append(f'<circle cx="{xpos:.2f}" cy="{ypos:.2f}" r="2.3" fill="{color}"/>')
            previous = True
        svg.append(f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="2"/>')
        svg.extend(marks)
    svg.append(f'<text x="67" y="193">{show(rows[0]["hour"].replace("T"," "))}</text>')
    if n > 1:
        svg.append(f'<text x="771" y="193" text-anchor="end">{show(rows[-1]["hour"].replace("T"," "))}</text>')
    return '<div class="figure">' + "".join(svg) + '</svg></div>'


def render(report, evidence_csv, replay, effective):
    plan = report["plan"]
    windows = defaultdict(list)
    for row in report["hours"]:
        windows[row["usage_month"],row["cpc"],row["product"]].append(row)
    scoped = lambda row: row["product"] if row["product"] is not None else "CPC total"
    peak_records, panels, choices = [], [], []
    default = next((i for i,row in enumerate(report["peaks"]) if row["cpc"] == plan["cpc"]
                    and row["product"] is None and row["period_start"] <= plan["start"] < row["period_end_exclusive"]),0)
    for i, row in enumerate(report["peaks"]):
        usage,cpc = row["usage_month"],row["cpc"]
        scope = scoped(row)
        title = f"{usage} · {cpc} · {scope}"
        choices.append(f'<option value="{i}"{" selected" if i==default else ""}>{show(title)}</option>')
        series = windows[usage,cpc,row["product"]]
        raw = row["gross_msu"]
        changed = row["modeled_minus_baseline_msu"]
        times = lambda name: " · ".join(row[name]) or None
        coverage = (f'{row["modeled_rankable_hours"]}/{row["expected_hours"]} rankable, '
                    f'{row["excluded_hours"]} excluded, {row["outside_model_hours"]} outside model')
        if row["recorded_clock_conflict"]:
            coverage += " · conflicting recorded clocks"
        if row["full_usage_month"]:
            coverage += " · full modeled usage month"
        peak_records.append((usage,cpc,scope,raw,row["baseline_adjusted_msu"],row["modeled_adjusted_msu"],changed,
                             times("gross_peak_hours"),times("baseline_peak_hours"),times("modeled_peak_hours"),coverage))
        hour_records = [(h["hour"],h["gross_msu"],h["baseline_adjusted_msu"],h["modeled_adjusted_msu"],
                         h["modeled_minus_baseline_msu"], STATUS[h["modeled_status"]],
                         ", ".join(x["lpar"] + "/" + x["component"] for x in h["missing_components"]) or None)
                        for h in series]
        rows = table(("Site-local hour","Gross MSU","Baseline adjusted MSU","Modeled adjusted MSU","Change (MSU)",
                      "Modeled evidence","Missing LPAR/components"),hour_records,f"scaling-hours-{i}")
        panels.append(f'<section data-scaling-panel id="scaling-window-{i}"{"" if i==default else " hidden"}>'
                      f'<h3>{show(title)}</h3><p>{show(period_label(row["usage_period"]))} · {show(row["period_start"])} '
                      f'to {show(row["period_end_exclusive"])} exclusive · {show(coverage)}</p>'
                      + chart(series,title) + rows + "</section>")
    peaks = table(("Usage month","CPC","Scope","Gross MSU","Baseline adjusted MSU","Modeled adjusted MSU",
                   "Observed peak change (MSU)","Gross peak hours","Baseline peak hours","Modeled peak hours","Coverage"),
                  peak_records,"scaling-peaks")
    target = table(("Site-local hour","Usage month","Gross LPAR MSU","Supplied component MSU","Modeled component MSU","Evidence"),
                   [(row["hour"],row["usage_month"],row["gross_msu"],row["baseline_component_msu"],
                     row["modeled_component_msu"],EVIDENCE[row["component_evidence"]]) for row in report["component_hours"]],
                   "scaling-component")
    links = " · ".join((
        download(evidence_csv,"reduction-scaling.csv","Download scenario evidence CSV"),
        download(replay,"reduction-scaling-plan.json","Download bound replay JSON","application/json"),
        download(effective,"reduction-scaling-effective.csv","Download modeled components CSV"),
    ))
    conflicts = ", ".join(f'{row["cpc"]}/{row["hour"]}' for row in report["recorded_clock_conflicts"][:5])
    clock_warning = ('<p class="warning">Recorded conflicting writer clocks outside the chosen operation scope are shown as '
                     f'site-label evidence only. Some affected hours: {show(conflicts)}.</p>') if conflicts else ""
    legend = " · ".join(f'<strong style="color:{color}">{name}</strong>' for _,name,color in SERIES)
    percent = signed_percent(plan["percent"])
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Reduction scaling plan</title>
<style>
body{{margin:2rem auto;padding:0 1.2rem;max-width:100rem;font:1rem/1.5 system-ui;color:#183039;background:#f7fafa}}
header{{max-width:92ch}} a{{color:#155c72}} .scroll{{overflow:auto;max-height:34rem}}
table{{border-collapse:collapse;background:white}} th,td{{text-align:left;vertical-align:top;border:1px solid #c9d7d9;padding:.55rem}}
th{{background:#e8f0f1}} svg{{font:12px system-ui;display:block;width:100%;height:auto;background:white}}
.figure{{max-width:52rem}} .warning{{background:#fff0cc;padding:.55rem}}
</style></head><body><main><header><a href="summary.html">Capacity report</a><h1>Reduction scaling plan</h1>
<p id="scaling-scope">{show(plan["cpc"])} · {show(plan["lpar"])} · {show(plan["component"])} ·
{show(percent)}% (factor {show(report["factor"])}) · <time>{show(plan["start"])}</time> to
<time>{show(plan["end_exclusive"])}</time> exclusive, site local</p><p>{show(report["basis"])}</p>
<p>{links}</p></header>
<h2>Gross and adjusted usage-month peaks</h2>
<p>Peak changes compare the two observed adjusted maxima and may move to another hour. Partial months do not
establish a full usage-month change. A dash is not zero. Hours use the supplied site-local convention, not an
independently verified UTC meter. No scenario charge is computed.</p>
{clock_warning}{peaks}
<h2>Hourly evidence</h2><label>Usage month, CPC and product <select id="scaling-scope-picker">{"".join(choices)}</select></label>
<p>{legend}</p>{"".join(panels)}
<h2>Selected LPAR/component input</h2>
<p>An absent component stays absent, even at −100%. A numeric modeled input with unavailable gross capacity
does not establish an adjusted result. Other components and out-of-window values are unchanged.</p>{target}
</main><script>
document.getElementById('scaling-scope-picker').addEventListener('change',event=>{{
 for(const panel of document.querySelectorAll('[data-scaling-panel]'))panel.hidden=panel.id!=='scaling-window-'+event.target.value;
}});
</script></body></html>'''


def signed_percent(value):
    return value if value.startswith("-") or not Fraction(value) else "+" + value
