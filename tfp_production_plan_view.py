"""Portable HTML for the operator-supplied Production consumption plan."""
from usage_period import period_label
from base64 import b64encode
from html import escape
from pathlib import Path

STYLE = """
body{font:16px system-ui;color:#173441;max-width:1200px;margin:2rem auto;padding:0 1rem}
p{line-height:1.55;max-width:95ch}a{color:#076873}.scroll{overflow:auto}
table{border-collapse:collapse;width:100%;font-size:.92rem;font-variant-numeric:tabular-nums}
td,th{padding:.6rem;text-align:left;border-bottom:1px solid #cedbe0;overflow-wrap:anywhere}
thead{background:#edf3f5}.missing{background:#fff1d9}.num{text-align:right}
#tfpExperiment[open]{background:#edf7f5;padding:1rem;overflow-wrap:anywhere}
#tfpExperiment input,#tfpExperiment button{font:inherit;padding:.35rem}
#tfpExperiment input[aria-invalid=true]{outline:2px solid #a23a16}
#tfpExperiment output{font-weight:bold}
caption{text-align:left;margin-bottom:.5rem;font-weight:bold}
"""
SOURCE = {"supplied": "Operator supplied", "tfp-monthly": "Workbench monthly capture", "none": "Not supplied"}
DISTRIBUTION_SOURCE = {"default": "Default allocation of 8%, 8%, and 9% in each three-month block of the plan year.",
                       "supplied": "Operator-supplied monthly percentages, totaling exactly 100%."}


def value(item):
    return "—" if item is None else escape(str(item))


def table(caption, headers, rows, *, numeric=()):
    heading = "".join(f'<th scope="col">{escape(header)}</th>' for header in headers)
    rendered = []
    for unavailable, cells in rows:
        fields = []
        for index, cell in enumerate(cells):
            style = ' class="num"' if index in numeric else ""
            tag = 'th scope="row"' if index == 0 else 'td'
            fields.append(f"<{tag}{style}>{value(cell)}</{tag.split()[0]}>")
        row_style = ' class="missing"' if unavailable else ""
        rendered.append(f"<tr{row_style}>" + "".join(fields) + "</tr>")
    return (f'<div class="scroll"><table><caption>{escape(caption)}</caption><thead><tr>{heading}'
            f'</tr></thead><tbody>{"".join(rendered)}</tbody></table></div>')


def render_cumulative(report, cumulative_csv):
    cumulative = report['cumulative']
    selected = cumulative['default_through_usage_month']
    choices, panels = [], []
    for row in cumulative['rows']:
        through = row['through_usage_month']
        visible = through == selected
        choices.append(f'<option value="{value(through)}"{" selected" if visible else ""}>{value(through)}</option>')
        observed_months = row['observed_months']
        forecast, missing = row['forecast_usage_months'], row['missing_usage_months']
        scope = f'{observed_months} of {observed_months + len(forecast) + len(missing)} months observed.'
        if forecast:
            scope += ' Forecast months: ' + ', '.join(forecast) + '.'
        if missing:
            scope += ' Missing months: ' + ', '.join(missing) + '.'
        if row['allocated_entitlement_msu'] is None:
            scope += ' Annual entitlement unavailable: ' + report['annual']['entitlement_status'] + '.'
        amounts = table('Cumulative comparison', ('Measure', 'MSU'), (
            (False, ('Observed Production usage', row['observed_msu'])),
            (False, ('Allocated entitlement', row['allocated_entitlement_msu'])),
            (False, ('Observed minus allocated entitlement', row['observed_minus_entitlement_msu'])),
        ), numeric=(1,))
        paths = (f"Site-local window from {value(row['period_start'][:10])} up to, but not including, "
                 f"{value(row['period_end_exclusive'][:10])}.")
        panels.append(f'<div class="tfpCumulativeCheckpoint" data-through="{value(through)}"'
                      f'{"" if visible else " hidden"}><p class="tfpCumulativeWindow">{paths}</p>'
                      f'<p class="tfpCumulativeCoverage">{value(scope)}</p>{amounts}</div>')
    csv = b64encode(cumulative_csv).decode('ascii')
    return f'''<section aria-labelledby="tfpCumulativeHeading">
<h2 id="tfpCumulativeHeading">Cumulative Production entitlement comparison</h2>
<p>Compare observed Production consumption with its dated annual entitlement allocation from the first usage month through
the selected month. Production is measured in MSU, not the DevTest rate in MSU/h. Forecast amounts never enter observed usage.
If any month in the selected window is forecast or missing, the observed total and difference stay unavailable.</p>
<label for="tfpCumulativeThrough">Through usage month</label> <select id="tfpCumulativeThrough">{''.join(choices)}</select>
<div aria-live="polite">{''.join(panels)}</div>
<p>A positive difference means above the allocation. A dash means unavailable, not zero. This comparison is not an invoice,
monthly charge, or change to annual scenario overage.</p>
<p><a download="tfp-production-cumulative.csv" href="data:text/csv;charset=utf-8;base64,{csv}">Download cumulative checkpoints CSV</a>
(all 12 through-month choices).</p>
<script>
const tfpCumulativeSelect=document.getElementById('tfpCumulativeThrough');
tfpCumulativeSelect.addEventListener('change',()=>{{
 for(const section of document.querySelectorAll('.tfpCumulativeCheckpoint'))
   section.hidden=section.dataset.through!==tfpCumulativeSelect.value;
}});
</script></section>'''


def render_remaining(remaining, annual):
    through = remaining["observed_through"]
    count = remaining["remaining_months"]
    text = (f'Observed through {through}: {remaining["observed_msu"]} MSU.' if through
            else "No initial observed months. Balance shown at the start of the plan.")
    balance = remaining["remaining_entitlement_msu"]
    if balance is None:
        text += " Annual balance unavailable."
    else:
        text += f" Annual balance: {balance} MSU for {count} remaining month{'s' if count != 1 else ''}."
        if balance.startswith("-"):
            text += " Observations already exceed entitlement."
    if not annual["complete"]:
        text += " Missing usage prevents a forecast total for the remaining period."
    elif count:
        if annual["observed_months"] > 12 - count:
            text += f' Later observations: {remaining["later_observed_msu"]} MSU.'
        text += (f' Forecast only: {remaining["baseline_forecast_msu"]} MSU baseline, '
                 f'{remaining["modeled_forecast_msu"]} MSU modeled.')
    return f'<p id="tfpRemaining">{value(text)}</p>'


def crossing_text(result):
    status = result["status"]
    if status == "unavailable":
        return "annual entitlement unavailable"
    if status == "incomplete":
        return f'unknown from {result["missing_usage_month"]} (missing usage)'
    if status == "within":
        return f'no crossing ({result["cumulative_msu"]} MSU for the year)'
    source = result["state"]
    if source == "observed" and result["includes_forecast"]:
        source += " month with earlier forecasts"
    text = f'{result["usage_month"]} ({source}), {result["cumulative_msu"]} MSU'
    if result["previous_usage_month"]:
        text += f' after {result["previous_msu"]} MSU in {result["previous_usage_month"]}'
    return text


def render_resets(report):
    annual = report["annual"]
    if not annual["complete"]:
        return '<p id="tfpResets">Missing usage prevents annual forecast reset comparisons.</p>'
    if not report["forecast_resets"]:
        return ""
    headings = ["Usage month", "Modeled MSU", "Baseline MSU", "Annual MSU", "Annual over/under MSU"]
    keys = ["usage_month", "modeled_msu", "baseline_msu", "annual_msu", "annual_over_under_msu"]
    if "currency" in annual:
        headings.append(f'Illustrative annual overage ({annual["currency"]})')
        keys.append("annual_overage_charge")
    amounts = table("Annual results after each independent reset", headings,
                    ((False, [row[key] for key in keys]) for row in report["forecast_resets"]),
                    numeric=range(1, len(keys)))
    return f"""<details id="tfpResets"><summary>Restore one forecast month to baseline</summary>
<p>Each row replaces only that month. All other months keep their modeled values.
Compare each result with the modeled year above. Do not add these alternatives.</p>{amounts}</details>"""


def render_limits(report):
    if not report["annual"]["forecast_months"]:
        return ""
    if not report["forecast_limits"]:
        reason = "missing usage" if not report["annual"]["complete"] else "annual entitlement unavailable"
        return f'<p id="tfpLimits">Forecast limits unavailable ({reason}).</p>'
    choices, panels = [], []
    for item in report["forecast_limits"]:
        month = value(item["usage_month"])
        choices.append(f'<option>{month}</option>')
        text = (f'Modeled for {month}: {item["modeled_msu"]} MSU. '
                f'Other months combined: {item["other_months_msu"]} MSU. ')
        if item["feasible"]:
            text += f'Maximum for {month}: {item["maximum_msu"]} MSU.'
        else:
            text += "Even zero usage this month would exceed annual entitlement."
        panels.append(f'<p data-month="{month}"{" hidden" if panels else ""}>{value(text)}</p>')
    return f"""<details id="tfpLimits"><summary>Find a forecast limit within annual entitlement</summary>
<p>Keep all other months at modeled usage. This limit is independent of monthly entitlement allocations.</p>
<label for="tfpLimitMonth">Forecast month</label> <select id="tfpLimitMonth">{''.join(choices)}</select>
<div aria-live="polite">{''.join(panels)}</div>
<script>
document.getElementById('tfpLimitMonth').addEventListener('change', event => {{
  for (const panel of document.querySelectorAll('#tfpLimits [data-month]'))
    panel.hidden = panel.dataset.month !== event.target.value;
}});
</script></details>"""


def render_experiment(report):
    annual = report["annual"]
    if not annual["forecast_months"]:
        return ""
    if not annual["complete"]:
        return '<p id="tfpExperiment">Missing usage prevents an annual forecast experiment.</p>'
    terms = ""
    if annual["entitlement_msu"] is not None:
        terms = f' data-entitlement="{value(annual["entitlement_msu"])}"'
    if annual.get("overage_status") == "available":
        terms += f' data-rate="{value(annual["overage_per_msu"])}" data-currency="{value(annual["currency"])}"'
    rows = []
    for row in report["months"]:
        if row["state"] != "forecast":
            continue
        month = value(row["usage_month"])
        baseline = value(row["baseline_msu"])
        percent = value(row["scale_forecast_percent"] or "100")
        rows.append(f"""<tr><th scope="row">{month}</th><td class="num">{baseline}</td>
<td class="num"><input aria-label="{month} forecast percent" inputmode="decimal" autocomplete="off"
size="12" data-msu="{baseline}" value="{percent}"></td><td class="num">—</td></tr>""")
    script = Path(__file__).with_name("tfp-forecast.js").read_text(encoding="utf-8")
    return f"""<details id="tfpExperiment" data-baseline="{value(annual['baseline_msu'])}"{terms}>
<summary>Try different forecast percentages</summary>
<p>Edit one or more months locally. Each percentage applies to that month's baseline.
Each field requires a percentage. Enter 100 to keep the baseline. Observations stay fixed. The original report and downloads stay unchanged.</p>
<div class="scroll"><table><caption>Local forecast experiment</caption>
<thead><tr><th>Usage month</th><th class="num">Baseline MSU</th><th class="num">Scale (%)</th>
<th class="num">Experimental MSU</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p><output></output></p><button type="button">Reset to modeled percentages</button>
<noscript>Enable JavaScript to try forecast changes.</noscript>
<script>{script}</script></details>"""


def render(report, monthly_csv, cumulative_csv):
    annual = report["annual"]
    totals = []
    if not annual["complete"]:
        totals.append((False, ("Known months only (MSU)", annual["known_baseline_msu"], annual["known_modeled_msu"], None)))
    totals.extend([
        (not annual["complete"], ("12-month consumption (MSU)", annual["baseline_msu"], annual["modeled_msu"], annual["change_msu"])),
        (False, ("12-month over/under entitlement (MSU)", annual["baseline_over_under_msu"], annual["modeled_over_under_msu"], None)),
    ])
    if annual.get("overage_status") == "available":
        totals.append((False, (f"Illustrative annual overage ({annual['currency']})", annual["baseline_overage_charge"],
                               annual["modeled_overage_charge"], annual["change_in_overage_charge"])))
    annual_table = table("Annual comparison", ("Measure", "Baseline", "Modeled", "Change"), totals, numeric=(1, 2, 3))
    columns = ("baseline_msu", "modeled_msu", "change_msu", "scale_forecast_percent")
    month_table = table("Monthly Production plan", ("Usage month", "State", "Source", "Baseline MSU",
                        "Modeled MSU", "Change MSU", "Forecast scale (%)"),
                        ((row["state"] == "missing", (row["usage_month"], row["state"].capitalize(),
                          SOURCE[row["source"]], *(row[key] for key in columns))) for row in report["months"]),
                        numeric=(3, 4, 5, 6))
    first, last = report["months"][0], report["months"][-1]
    status = "Complete 12-month series." if annual["complete"] else "Incomplete year. Known months are subtotals."
    entitlement = (f'{value(annual["entitlement_msu"])} MSU' if annual["entitlement_msu"] is not None
                   else value(annual["entitlement_status"]))
    charge_status = ""
    if "overage_status" in annual and annual["overage_status"] != "available":
        charge_status = f'<p>Illustrative annual overage unavailable ({value(annual["overage_status"])}).</p>'
    distribution_source = annual["entitlement_distribution_source"]
    if distribution_source is None:
        distribution = '<p>No applicable annual entitlement to distribute.</p>'
    else:
        allocation = table("Monthly entitlement allocation", ("Usage month", "Local period starts", "Local period ends (exclusive)",
                           "Share (%)", "Allocated MSU"),
                           ((False, (row["usage_month"], row["period_start"][:10], row["period_end_exclusive"][:10],
                                     row["entitlement_percent"], row["allocated_entitlement_msu"]))
                            for row in report["months"]), numeric=(3, 4))
        distribution = f'<p>{DISTRIBUTION_SOURCE[distribution_source]}</p>{allocation}'
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>TFP Production plan</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a> · <a href="tfp-monthly.html">TFP monthly solution usage</a></p>
<h1>TFP Production plan</h1>
<h2>{value(report['solution_name'])} ({value(report['solution_id'])})</h2>
<p>{value(first['usage_month'])} through {value(last['usage_month'])} on the {value(period_label(report['usage_period']))} usage-month basis.
Site-local window from {value(first['period_start'][:10])} up to, but not including, {value(last['period_end_exclusive'][:10])}.</p>
<p>Compare the supplied baseline with a change to selected forecast quantities for this Production solution.
DevTest and unassigned LPARs are outside this comparison. This is not an IBM licensed meter, statistical forecast,
vendor bill, or estimate of individual job or STC changes.</p>
<p>{status} {annual['observed_months']} observed, {annual['forecast_months']} forecast,
{len(annual['missing_usage_months'])} missing. Annual entitlement: {entitlement}.</p>
{render_remaining(report["remaining"], annual)}
<p id="tfpCrossing"><strong>First cumulative usage above annual entitlement</strong><br>
Baseline: {value(crossing_text(report["first_crossing"]["baseline"]))}.<br>
Modeled: {value(crossing_text(report["first_crossing"]["modeled"]))}.</p>
{annual_table}
{charge_status}
<p>Change is modeled minus baseline. A dash means unavailable or not applicable, not zero. For over/under entitlement,
a positive amount is above entitlement. Recurring decimals are shown as exact fractions. Any illustrative annual overage
is the positive excess over the matched entitlement times the supplied rate. It excludes base charges and other contract terms.</p>
{month_table}
{render_resets(report)}
{render_limits(report)}
{render_experiment(report)}
<p>Workbench observations require complete monthly coverage. Supplied observations are operator-declared.
In the original monthly plan, an empty forecast scale leaves that month unchanged.</p>
<h2>Annual entitlement distribution</h2>
<p>These shares allocate the supplied annual entitlement. They are not observed or forecast consumption,
monthly charges, or inputs to the illustrative annual overage. An allocation can exist for a month with missing usage.</p>
{distribution}
<p><a download="tfp-production-plan.csv" href="data:text/csv;charset=utf-8;base64,{b64encode(monthly_csv).decode('ascii')}">Download monthly plan CSV</a>.
The report archive also includes the annual evaluation and cumulative checkpoints in <code>tfp-production-plan.json</code>.</p>
{render_cumulative(report,cumulative_csv)}</html>
"""
