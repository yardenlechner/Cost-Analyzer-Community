"""Offline and hosted report for measured Job/STC CPU at two product windows."""
from usage_period import period_label
from base64 import b64encode
from html import escape
import json

from monthly_job_peak_comparison import COUNTERS, REPORT


def safe(value):
    return "—" if value is None else escape(str(value))


def table(title, headings, rows):
    header = "".join(f'<th scope="col">{safe(h)}</th>' for h in headings)
    body = "".join("<tr>" + "".join(f"<td>{safe(value)}</td>" for value in row) + "</tr>" for row in rows)
    return (f'<div class="scroll" tabindex="0" role="region" aria-label="{safe(title)}"><table>'
            f'<caption>{safe(title)}</caption><thead><tr>{header}</tr></thead><tbody>{body or empty(len(headings))}'
            '</tbody></table></div>')


def empty(columns):
    return f'<tr><td colspan="{columns}">No recorded evidence in this scope.</td></tr>'


def download(name, mime, data, label):
    return f'<a download="{name}" href="data:{mime};base64,{b64encode(data).decode()}">{label}</a>'


def clocks(writer):
    return " / ".join(writer.values()) if writer else None


def tie_controls(report):
    """Export changed endpoints without implying that the displayed report has been rebuilt."""
    if not any(len(side["tied_peak_hours"]) > 1 for side in report["windows"]):
        return ""
    inputs = []
    for side in report["windows"]:
        role = side["role"]
        choices = "".join(f'<option value="{safe(hour)}"'
                          f'{" selected" if hour == side["selected_peak_hour"] else ""}>{safe(hour)}</option>'
                          for hour in side["tied_peak_hours"])
        field = f"jobs-{role}-tie"
        inputs.append(f'<label for="{field}">{role.capitalize()} peak</label> <select id="{field}"'
                      f'{" disabled" if len(side["tied_peak_hours"]) < 2 else ""}>{choices}</select>')
    value = escape(json.dumps(report["selection"], ensure_ascii=True), quote=True)
    return f'''<details id="job-peak-tie-controls" data-selection="{value}"><summary>Choose a different tied peak</summary>
<p>Change a tied occurrence, then download the revised selection and rerun the full analysis with it. This page continues to show the selection that produced it.</p>
{' · '.join(inputs)} · <button type="button" id="job-peak-revised" disabled>Download revised selection JSON</button>
</details>''' + r'''<script>
(() => {
  const panel = document.getElementById('job-peak-tie-controls');
  const button = document.getElementById('job-peak-revised');
  const fields = [['reference_peak_hour', document.getElementById('jobs-reference-tie')],
                  ['compared_peak_hour', document.getElementById('jobs-compared-tie')]];
  const original = JSON.parse(panel.dataset.selection);
  function refresh() {
    button.disabled = !fields.some(([key, select]) => select.value && select.value !== original[key]);
  }
  panel.addEventListener('change', refresh);
  refresh();
  button.addEventListener('click', () => {
    const revised = {...original};
    fields.forEach(([key, select]) => { if (select.value) revised[key] = select.value; });
    const link = document.createElement('a');
    link.download = 'monthly-job-peak-selection.json';
    link.href = URL.createObjectURL(new Blob([JSON.stringify(revised, null, 2) + '\n'], {type:'application/json'}));
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });
})();</script>'''


def render(report, csv, structured, selection):
    chosen = report["selection"]
    reasons = ('Change withheld where indicated. ' + ' · '.join(report["reasons"])) if report["reasons"] else (
        'Compare numeric changes by LPAR. A dash in a change field means the evidence does not support that change.')
    counters = ("CPT sec", "CPS sec", "CPT + CPS sec")
    totals = table("Observed window totals and supported changes by LPAR",
                   ("LPAR", *(f"{role} {unit}" for role in ("Reference", "Compared", "Change") for unit in counters), "Withheld because"),
                   [(item["lpar"], *(item[role][key] for role in ("reference", "compared", "change") for key in COUNTERS),
                     " · ".join(item["reasons"]) or "—") for item in report["partitions"]])
    sections = []
    for side in report["windows"]:
        counts = side["month_coverage"]
        role = side["role"].capitalize()
        hours = table(f"{role} · observed counters by LPAR and hour",
                      ("LPAR", "Site-local hour", "RMF UTC hour", "RMF plex / system / SID", "Interval fragments", *counters, "Evidence issues"),
                      [(row["lpar"], row["hour_local"], row["hour_utc"], clocks(row["rmf_writer"]), row["interval_fragments"],
                        *(row[key] for key in COUNTERS), " · ".join(x.replace('_', ' ') for x in row["issues"]) or "—")
                       for row in side["cells"]])
        runs = table(f"{role} · recorded run-hours (not matched across windows)",
                     ("LPAR", "SID", "Job/STC name", "JES ID", "Reader start (local)", "Site-local hour", *counters),
                     [(row["lpar"], row["sid"], row["job"], row["jes_id"], row["reader_start_local"], row["hour_local"],
                       *(row[key] for key in COUNTERS)) for row in side["run_hours"]])
        unassigned = table(f"{role} · intervals without an assigned scope or run identity",
                           ("Reason", "Intervals", "CPT sec", "CPS sec"),
                           [(reason.replace('_', ' '), row["rows"], row["cpt_seconds"], row["srb_seconds"])
                            for reason, row in sorted(side["unassigned"].items())])
        basis = "Modeled EXCLUDE89" if side["peak_basis"] == "modeled_exclude89" else "Ordinary raw LAC"
        mvm = ' Standalone MVM version, not the family.' if side['mvm_version'] else ''
        sections.append(f'''<section id="{side['role']}"><h2>{role} · usage {safe(side['usage_month'])}</h2>
<p>{safe(period_label(side['usage_period']))} usage period {safe(side['period_start'])} to {safe(side['period_end_exclusive'])} exclusive.
Billing label {safe(side['billing_month'])}. {counts['observed']}/{counts['expected']} rankable hours, {counts['excluded']} fully excluded,
{counts['missing_capacity']} missing capacity, {counts['unknown_activity']} unknown activity, {counts['outside_model']} outside model.{mvm}</p>
<p>{basis} peak candidate {safe(side['peak_msu'])} MSU at {safe(side['selected_peak_hour'])} site time.
Tied occurrences ({len(side['tied_peak_hours'])}) {safe(', '.join(side['tied_peak_hours']) or None)}.
Endpoint eligible LPARs {safe(', '.join(side['eligible_lpars'] or ()) or None)}.</p>
<p>Job/STC window {safe(side['window_start_local'])} to {safe(side['window_end_exclusive_local'])} exclusive, site time.
{side['exact_duplicate_rows']} exact duplicates ignored and {side['prorated_rows']} intervals apportioned.</p>
{hours}<details><summary>Inspect recorded Job/STC run-hours ({len(side['run_hours'])})</summary>{runs}</details>{unassigned}</section>''')
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Monthly Job/STC peak window comparison</title>
<style>body{{font:15px system-ui;color:#17323d;background:#f5f7f8;max-width:1400px;margin:auto;padding:clamp(12px,3vw,40px)}}
section{{background:white;border:1px solid #ced8dd;border-radius:8px;padding:16px;margin:12px 0}}p{{line-height:1.5}}
.scroll{{overflow:auto;margin:12px 0;max-height:450px}}table{{width:100%;border-collapse:collapse}}caption{{text-align:left;font-weight:bold;padding:.5rem}}
th,td{{text-align:left;padding:.55rem;white-space:nowrap;border-bottom:1px solid #dce5e8}}th{{background:#e8f2f2;position:sticky;top:0}}td:last-child{{white-space:normal}}</style>
<nav><a href="summary.html">Capacity report</a> · <a href="#reference">Reference window</a> · <a href="#compared">Compared window</a></nav>
<h1>Monthly Job/STC peak window comparison</h1><p><strong>{safe(chosen['cpc'])} · {safe(chosen['product'])}</strong></p>
<p>{safe(report['basis'])} A numeric zero requires explicit timer evidence. Individual CPT and CPS totals are known subtotals if a timer or hour is missing. Combined window totals require all four supported hours. SMF 30 intervals crossing a boundary are apportioned by elapsed time.</p>
<p>{download(REPORT+'.csv','text/csv',csv,'Download evidence CSV')} ·
{download(REPORT+'.json','application/json',structured,'Download report JSON')} ·
{download('monthly-job-peak-selection.json','application/json',selection,'Download resolved selection JSON')}</p>
{tie_controls(report)}
<section><h2>Compared minus reference</h2><p id="job-peak-comparison-status">{safe(reasons)}</p>{totals}</section>
{''.join(sections)}</html>'''
