"""Portable monthly usage evidence report."""
from usage_period import period_label
from base64 import b64encode
from html import escape



STATUSES = {
    "complete": "Complete and comparable",
    "zero_raw_peak": "Complete, but raw R4HA peak is zero",
    "incomplete_coverage": "Incomplete coverage",
    "unverified_month_scope": "Unverified month scope",
}
SAMPLES = {"same_as_full_month": "Same hours as the full month", "paired_hours_only": "Partial, paired hours only",
           "unavailable": "No comparable sample"}


def show(value):
    if value is None or value == []:
        return "—"
    if isinstance(value, list):
        return ", ".join(escape(item) for item in value)
    return escape(str(value))


def ratio(value, above_one):
    return show(value) + (' <strong>(above 1, diagnostic)</strong>' if above_one else '')


def row(item):
    scope = show([issue.replace("_", " ") for issue in item["scope_issues"]])
    site, expected = item["utc_offset_site_minus_utc_seconds"], item["expected_hours"]
    summary = [
        show(item["usage_month"]),
        show(item["billing_month"]),
        show(item["cpc"]),
        show(item["physical_cpc"]) + "<br>" + show(item["roster_lpars"]),
        f'{show(item["period_start"])} to {show(item["period_end_exclusive"])} (exclusive)<br>'
        f'{show(period_label(item["usage_period"]))} · site minus UTC {show(site)} seconds',
        f'{item["paired_hours"]}/{expected} paired, {item["dispatch_hours"]}/{expected} GP, '
        f'{item["raw_r4ha_hours"]}/{expected} raw R4HA<br>{item["outside_model_hours"]} outside model'
        f'<br>{STATUSES[item["status"]]}<br>{scope}',
        show(item["monthly_average_dispatch_msu_per_hour"]),
        show(item["monthly_peak_raw_r4ha_msu_per_hour"]),
        ratio(item["monthly_ratio"], item["monthly_ratio_above_one"]),
        f'<details><summary>{SAMPLES[item["paired_sample_basis"]]}</summary>'
        f'<div>Average GP: {show(item["paired_sample_average_dispatch_msu_per_hour"])}</div>'
        f'<div>Raw R4HA peak: {show(item["paired_sample_peak_raw_r4ha_msu_per_hour"])}</div>'
        f'<div>Ratio: {ratio(item["paired_sample_ratio"], item["paired_sample_ratio_above_one"])}</div></details>',
    ]
    return "<tr>" + "".join(f"<td>{cell}</td>" for cell in summary) + "</tr>"


def render(report, csv):
    header = ("Usage month", "Mapped billing month", "CPC", "Physical CPC and LPARs", "Site-local window",
              "Whole-month coverage", "Monthly average GP (MSU/h)", "Monthly peak raw R4HA (MSU/h)",
              "Monthly ratio", "Paired sample")
    headings = "".join(f'<th scope="col">{value}</th>' for value in header)
    rows = "".join(row(item) for item in report["rows"])
    csv_b64 = b64encode(csv).decode()
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Monthly usage efficiency</title>
<style>
body{{margin:2rem auto;padding:0 1.2rem;max-width:100rem;font:1rem/1.5 system-ui;color:#172e31;background:#f4f8f7}}
a{{color:#056557}} header{{max-width:78ch}} .wrap{{overflow:auto}} table{{border-collapse:collapse;background:white}}
th,td{{text-align:left;vertical-align:top;border:1px solid #cddedb;padding:.7rem;overflow-wrap:anywhere}}
th{{background:#e2f0e9}} summary{{cursor:pointer}} p{{margin:.65rem 0}} .note{{max-width:86ch}}
</style></head><body><main>
<header><a href="summary.html">Capacity report</a><h1>Monthly usage efficiency</h1><p>{escape(report["basis"])}</p></header>
<p><a id="efficiency-csv" href="data:text/csv;base64,{csv_b64}" download="monthly-usage-efficiency.csv">Download monthly usage efficiency CSV</a></p>
<div class="wrap"><table id="efficiency-months"><thead><tr>{headings}</tr></thead><tbody>{rows}</tbody></table></div>
<section class="note"><h2>How to read the evidence</h2>
<p>{escape(report["numerator_basis"])}</p><p>{escape(report["denominator_basis"])}</p><p>{escape(report["coverage_basis"])}</p>
<p>A paired sample compares only hours with both measurements for the complete CPC roster. It describes those paired hours only and must not be read as a full-month ratio. A zero raw peak makes the ratio undefined. A dash means a value was not established or the
billing month was not explicitly mapped. Values above 1 are shown unchanged, as a diagnostic from two independent
metering bases. They are not an optimization target or a billing finding.</p>
<p>The report ZIP includes exact values, tied site-local peak hours and per-hour writer evidence in
<code>monthly-usage-efficiency.json</code>. The CSV contains the monthly and paired summaries.</p>
</section></main></body></html>"""
