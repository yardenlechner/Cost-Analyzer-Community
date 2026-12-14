"""Contract report panel for a separate, explicitly targeted cost-table scenario."""
from usage_period import period_label
from base64 import b64encode
from html import escape

from contract_cost_table_forecast import money

MONTH_STATUS = {
    "not_selected": "Not selected",
    "actual_protected": "Submitted actual protected",
    "supplied_projection_protected": "Supplied projection protected",
    "unmapped_billing_month": "No explicit usage-month mapping",
    "usage_outside_model": "No captured usage month",
    "insufficient_pricing_basis": "Incomplete or ineligible pricing basis",
    "modeled_forecast": "Modeled projection",
}
SCOPE_STATUS = {
    "usage_scope_absent": "No modeled CPC/product scope",
    "conflicting_recorded_clocks": "Conflicting recorded clocks",
    "conflicting_native_cpc_scope": "Conflicting or duplicate native CPC/LPAR identity",
    "modeled_mvm_version": "Modeled MVM version (withheld)",
    "incomplete_usage_coverage": "Incomplete usage coverage",
    "fully_excluded": "Fully excluded, no peak basis",
    "unknown_eligible_activity": "Unknown eligible activity",
    "missing_named_tariff": "No tariff in the selected table",
    "eligible": "Complete eligible pricing basis",
}
SOURCE = {
    "modeled_forecast": "Modeled projection",
    "supplied_actual": "Submitted actual",
    "supplied_projected": "Supplied projection",
    "unknown": "Unknown",
}


def show(value):
    return "—" if value is None else escape(str(money(value)))


def cells(items):
    return "".join(f"<td>{show(val)}</td>" for val in items)


def download(name, data, kind, label):
    return (f'<a class="download" download="{name}" href="data:{kind};base64,{b64encode(data).decode("ascii")}">'
            + label + "</a>")


def view_scope(data):
    evidence = [
        f'{data["rankable_hours"]}/{show(data["expected_hours"])} rankable',
        f'{data["excluded_hours"]} excluded',
    ]
    for key,label in (("outside_model_hours","outside model"),("missing_capacity_hours","missing capacity"),
                      ("unknown_activity_hours","unknown activity")):
        if data[key]:
            evidence.append(f'{data[key]} {label}')
    return cells([data["cpc"],data["product"],data["eligible_activity"],data["peak_msu"],
                  " · ".join(data["peak_hours"]) or None,", ".join(evidence),SCOPE_STATUS[data["basis_status"]],
                  data["tariff_basis"],data["modeled_scope_charge"]])


def delay_panel(months, currency):
    options = []
    for row, following in zip(months, months[1:]):
        if "prior_table_preview" in row:
            event = row["effective_event_billing_month"]
            target = following["billing_month"]
            options.append(f'<option value="{event}/{target}">{show(row["selected_cost_table"])} · {event} → {target}</option>')
    if not options:
        return "<p>No later billing month is available before the next event or term end.</p>"

    rows = []
    for row in months:
        billing = row["billing_month"]
        event = row["effective_event_billing_month"] or ""
        original = row["modeled_projected_charge"]
        prior = row.get("prior_table_preview", {})
        preview = prior.get("modeled_projected_charge")
        status = row["forecast_status"]
        if row["scopes"]:
            status = "modeled_forecast" if preview is not None else "insufficient_pricing_basis"

        def choice(current, delayed):
            return f'<td data-original="{show(current)}" data-delayed="{show(delayed)}">{show(current)}</td>'

        rows.append(f'<tr data-delay-month="{billing}" data-event="{event}"><th scope="row">{billing}</th>'
                    + cells([row["supplied_actual_charge"], row["supplied_projected_charge"], original])
                    + choice(row["selected_cost_table"], prior.get("cost_table"))
                    + choice(original, preview)
                    + choice(MONTH_STATUS[row["forecast_status"]], MONTH_STATUS[status]) + "</tr>")
    return f'''<h3>Delay a tariff change</h3>
<p>Keep the preceding table until the new billing month. Choose one change within the term, before the next event.
Only this preview changes. Usage pricing, scenario totals and downloads keep their original dates.</p>
<label>Forecast event and new billing month
<select id="forecast-delay" style="font:inherit;padding:.35rem"><option value="">Original schedule</option>{"".join(options)}</select></label>
<div class="scroll"><table id="forecast-delay-months"><caption>Forecast comparison ({show(currency)})</caption>
<thead><tr><th>Billing month</th><th>Submitted actual</th><th>Submitted projection</th><th>Original model</th>
<th>Preview table</th><th>Preview projection</th><th>Preview status</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>
''' + """<script>
(() => {
  const picker = document.getElementById('forecast-delay');
  function refresh() {
    const [event, target] = picker.value.split('/');
    for (const row of document.querySelectorAll('#forecast-delay-months tbody tr')) {
      const delayed = event && row.dataset.event === event && row.dataset.delayMonth < target;
      for (const cell of row.querySelectorAll('[data-delayed]')) {
        cell.textContent = delayed ? cell.dataset.delayed : cell.dataset.original;
      }
    }
  }
  picker.addEventListener('change', refresh);
  refresh();
})();
</script>"""


def render(report, csv_bytes, replay):
    cfg = report["plan"]
    currency = report["currency"]
    events="".join("<tr>"+cells([e["effective_billing_month"],e["cost_table"]])+"</tr>" for e in cfg["events"])
    scopes=", ".join(f'{record["cpc"]}/{record["product"]}' for record in cfg["scopes"])
    rows=[]
    scope_tables=[]
    for row in report["months"]:
        billing = row["billing_month"]
        stamp = row["effective_event_billing_month"]
        effective_table = row["selected_cost_table"]+" · "+(f'event {stamp}' if stamp else "explicit default")
        rows.append(f'<tr data-forecast-billing="{show(billing)}"><th scope="row">{show(billing)}</th>'+
                    cells([row["mapped_usage_month"],effective_table,row["budget"],row["supplied_actual_charge"],
                           row["supplied_projected_charge"],row["modeled_projected_charge"],row["effective_charge"],
                           SOURCE[row["effective_charge_source"]],row["effective_variance_to_budget"],
                           row["effective_cumulative_charge"],row["effective_cumulative_variance"],
                           MONTH_STATUS[row["forecast_status"]]])+"</tr>")
        if row["scopes"]:
            items = "".join("<tr>"+view_scope(entry)+"</tr>" for entry in row["scopes"])
            detail = (f'<p>{show(period_label(row["usage_period"]))} · {show(row["period_start"])} to '
                      f'{show(row["period_end_exclusive"])} exclusive, site local · {show(effective_table)}</p>')
            scope_tables.append(f'<details data-forecast-scope="{show(billing)}"><summary>{show(billing)} · usage '
                                f'{show(row["mapped_usage_month"])} · pricing scope</summary>{detail}'
                                '<div class="scroll"><table><thead><tr><th>CPC</th><th>Product</th><th>Eligible activity</th>'
                                '<th>Peak MSU</th><th>Tied local peak hours</th><th>Coverage</th>'
                                f'<th>Basis status</th><th>Standalone tariff</th><th>Modeled scope charge ({show(currency)})</th></tr></thead>'
                                f'<tbody>{items}</tbody></table></div></details>')
    totals=report["scenario_totals"]
    replacement=("Selected supplied projections can be replaced in this scenario when all selected scopes have verified pricing basis."
                 if cfg["replace_supplied_projections"] else "Only selected blank charges can receive a modeled projection.")
    csv_link=download("contract-cost-table-forecast.csv",csv_bytes,"text/csv","Download forecast evidence CSV")
    replay_link=download("contract-cost-table-replay.json",replay,"application/json","Download bound forecast replay")
    return f'''<section id="contract-cost-table-forecast"><h2>Cost-table forecast scenario</h2>
<p>{show(report["basis"])} Currency: <strong>{show(currency)}</strong>.</p>
<p id="forecast-plan-scope">Explicit default table: <strong>{show(cfg["default_cost_table"])}</strong> ·
Selected billing months: {show(", ".join(cfg["target_billing_months"]))} · Pricing scope: {show(scopes)}.</p>
<p>{replacement} No actual charge is recalculated. The standalone tariffs do not apply any SVC terms or waivers. A dash means unavailable or inapplicable, not zero.</p>
<h3>Effective billing-month events</h3>
<div class="scroll"><table id="forecast-events"><thead><tr><th>Effective billing month</th><th>Named cost table</th>
</tr></thead><tbody>{events}</tbody></table></div>
{delay_panel(report["months"], currency)}
<p>{csv_link} {replay_link}</p>
<h3>Scenario forecast and variance</h3>
<p id="forecast-scenario-totals">Term budget {show(totals["budget"])} · Known scenario charges {show(totals["known_charge_total"])}
· Complete term variance {show(totals["contract_variance"])}.</p>
<div class="scroll"><table id="forecast-scenario-months"><thead><tr>
<th>Billing month</th><th>Mapped usage month</th><th>Selected cost table</th><th>Budget</th><th>Submitted actual</th>
<th>Submitted projection</th><th>Modeled projection</th><th>Scenario charge</th><th>Scenario source</th><th>Scenario variance</th>
<th>Scenario charge to date</th><th>Scenario variance to date</th><th>Forecast status</th>
</tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<h3>Usage evidence for selected modeled rows</h3>{"".join(scope_tables)}
</section>
'''
