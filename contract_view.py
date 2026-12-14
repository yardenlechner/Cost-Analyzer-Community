"""Render the billing-month and cumulative contract budget views without external assets."""
from base64 import b64encode
from decimal import Decimal
from html import escape

STATUS = dict(actual="Actual", projected="Projected", unknown="Unknown")
CUMULATIVE = dict(actual="Actual only", projected="Includes projections", unknown="Unknown")
COLORS = dict(over="#a12840", under="#0a694f", even="#405963")


def text(value):
    return "—" if value is None else escape(str(value))


def signed(value):
    if value is None or not value:
        return "—" if value is None else "0"
    return ("+" if value > 0 else "") + str(value)


def outcome(value):
    return "unknown" if value is None else "over" if value > 0 else "under" if value < 0 else "even"


def chart(months, currency, *, cumulative=False):
    tag = "to-date" if cumulative else "monthly"
    title = "Cost variance to date" if cumulative else "Cost variance by billing month"
    field = "cumulative_variance" if cumulative else "variance"
    source = "cumulative_charge_status" if cumulative else "status"
    names = CUMULATIVE if cumulative else STATUS
    values = [r[field] for r in months if r[field] is not None]
    top = max(Decimal(0), *values) if values else Decimal(0)
    bottom = min(Decimal(0), *values) if values else Decimal(0)
    labels = [top, Decimal(0), bottom] if top > 0 > bottom else [top, bottom] if top != bottom else [top]
    if top == bottom:
        top, bottom = Decimal(1), Decimal(-1)  # Center the zero marker when there is no range.

    def y(value):
        return 27 + float((top - value) / (top - bottom)) * 149

    baseline = y(Decimal(0))
    svg = [f'<svg viewBox="0 0 900 225" role="img" aria-labelledby="{tag}-title {tag}-desc">'
           f'<title id="{tag}-title">{title} ({text(currency)})</title>'
           f'<desc id="{tag}-desc">Charge minus budget. Solid actual, striped with projection, crossed marker unknown. '
           'All exact amounts and evidence status are available in the table.</desc><defs>']
    for key, color in COLORS.items():
        svg.append(f'<pattern id="{tag}-{key}" width="6" height="6" patternUnits="userSpaceOnUse" '
                   f'patternTransform="rotate(40)"><rect width="6" height="6" fill="#fff"/>'
                   f'<path d="M0 0v6" stroke="{color}" stroke-width="3"/></pattern>')
    svg.append('</defs>')
    for value in labels:
        spot = y(value)
        svg.append(f'<line x1="115" x2="888" y1="{spot:.2f}" y2="{spot:.2f}" '
                   f'stroke="{"#526973" if not value else "#d4dee1"}"/>'
                   f'<text x="106" y="{spot + 4:.2f}" text-anchor="end">{text(signed(value))}</text>')
    for i, row in enumerate(months):
        value, status = row[field], row[source]
        month = row["month"]
        x = 147 + 63 * i
        svg.append(f'<a href="#billing-{month}"><title>{month} · {text(names[status])} · '
                   f'{text(signed(value))} {text(currency) if value is not None else "(not zero)"}</title>')
        if value is None:
            svg.append(f'<path d="M{x-5} {baseline-5:.2f}l10 10m0 -10l-10 10" '
                       'stroke="#586c74" stroke-width="2" fill="none"/>')
        else:
            key = outcome(value)
            color = COLORS[key]
            fill = f"url(#{tag}-{key})" if status == "projected" else color
            if value == 0:
                svg.append(f'<circle cx="{x}" cy="{baseline:.2f}" r="4" fill="{fill}" stroke="{color}"/>')
            else:
                position = y(value)
                svg.append(f'<rect x="{x-15}" y="{min(position, baseline):.2f}" width="30" '
                           f'height="{max(abs(position-baseline),0.8):.2f}" fill="{fill}" stroke="{color}"/>')
        svg.append(f'<text x="{x}" y="209" text-anchor="middle">{month}</text></a>')
    return ''.join(svg) + '</svg>'


def event_summary(events):
    if not events:
        return ""
    rows = []
    for event in events:
        month = text(event["effective_billing_month"])
        rows.append(f'<tr><th scope="row"><a href="#billing-{month}">{month}</a></th>'
                    f'<td>{text(event["monthly_budget"])}</td><td>{text(event.get("label"))}</td></tr>')
    return ('<h2 id="budget-events">Budget change events</h2>'
            '<p>The replacement monthly budget applies from the start of its billing month until the next event takes '
            'effect or the term ends. Earlier budgets, actual charges and supplied projections are not changed.</p>'
            '<div class="scroll"><table><thead><tr><th scope="col">Effective billing month</th>'
            '<th scope="col">Replacement monthly budget</th><th scope="col">Event label</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>\n')


def compare_budgets(months, currency):
    rows = []
    for row in months:
        month = text(row["month"])
        cells = [
            STATUS[row["status"]], text(row["charge"]),
            signed(row["baseline_variance"]), signed(row["variance"]),
            CUMULATIVE[row["cumulative_charge_status"]], text(row["cumulative_charge"]),
            signed(row["cumulative_baseline_variance"]), signed(row["cumulative_variance"]),
        ]
        rows.append(f'<tr><th scope="row"><a href="#billing-{month}">{month}</a></th>'
                    + "".join(f"<td>{value}</td>" for value in cells) + "</tr>")
    return f"""<h3>Variance against original and revised budgets ({text(currency)})</h3>
<p>Both comparisons use the same charges. Positive means over budget. A missing charge leaves both
variances to date unknown from that month onward. Select a month to check its budgets and active event.</p>
<div class="scroll"><table id="budget-comparison"><thead><tr>
<th scope="col">Billing month</th><th scope="col">Source</th><th scope="col">Charge</th>
<th scope="col">Original variance</th><th scope="col">Revised variance</th>
<th scope="col">To-date source</th><th scope="col">Charge to date</th>
<th scope="col">Original variance to date</th><th scope="col">Revised variance to date</th>
</tr></thead><tbody>{"".join(rows)}</tbody></table></div>"""


def reduction_panel(report):
    target = report["forecast_reduction"]
    status = target["status"]
    heading = '<h2 id="forecast-reduction">Reduction needed in the remaining forecast</h2>'
    if status == "incomplete":
        gaps = ", ".join(target["missing_months"])
        return heading + f"<p>Annual target unavailable. Missing billing charges for {text(gaps)}.</p>"
    if status == "projected_credit":
        return heading + "<p>Annual target unavailable for forecasts containing credits.</p>"
    months = target["forecast_months"]
    if status == "actuals_over_budget":
        advice = "Actual charges alone exceed the budget. Even a zero forecast cannot close the gap."
    elif status == "within_budget":
        advice = "No reduction needed."
    else:
        advice = (f'Reduce the combined forecast by <strong>{text(target["required_reduction"])} '
                  f'{text(report["currency"])}</strong>. The smallest uniform cut in steps of 0.01% is '
                  f'<strong>{text(target["reduction_percent_rounded_up"])}%</strong> (rounded up).')
    return heading + f"""<p>{advice}</p>
<p>Annual budget of {text(report["budget"])} less fixed actual charges of {text(target["actual_total"])}
leaves {text(target["remaining_budget"])} {text(report["currency"])} against a supplied forecast
of {text(target["forecast_total"])} across {len(months)} projected months.</p>
<p class="scope">Projected billing months: {text(", ".join(months) or "None")}.
This planning calculation leaves all charges unchanged and assumes no monthly rounding.</p>"""


def discount_panel(report):
    heading = '<h2 id="forecast-discount">Try a forecast discount</h2>'
    target = report["forecast_reduction"]
    if target["status"] == "incomplete":
        return heading + "<p>Discount unavailable. Missing charges for " + text(", ".join(target["missing_months"])) + ".</p>"
    if target["status"] == "projected_credit":
        return heading + "<p>Discount unavailable for forecasts containing credits.</p>"
    if not target["forecast_months"]:
        return heading + "<p>No projected charges to discount.</p>"

    months = report["months"]
    # Use a common unit for BigInt arithmetic, including charges in exponent notation.
    places = max(0, *(-value.as_tuple().exponent for value in
                      [report["budget"], *(row["charge"] for row in months)]))

    def units(value):
        return format(value, f".{places}f").replace(".", "")

    options = "".join(f'<option>{text(row["month"])}</option>' for row in months)
    rows = "".join(
        f'<tr data-units="{units(row["charge"])}" data-source="{row["status"]}">'
        f'<th scope="row">{text(row["month"])}</th><td>{STATUS[row["status"]]}</td>'
        f'<td>{text(row["charge"])}</td><td></td></tr>' for row in months)
    return heading + f"""
<p>Only supplied projections in the inclusive billing range change here. Actual charges stay fixed.
No monthly rounding. The report and downloads keep their original values.</p>
<div id="discount-controls" class="actions">
<label>From <select id="discount-start">{options}</select></label>
<label>Through <select id="discount-end">{options}</select></label>
<label>Discount (%) <input id="discount-rate" inputmode="decimal" size="10" placeholder="0 to 100"></label>
<button type="button" id="discount-reset">Reset</button></div>
<p id="discount-status" role="status"></p>
<div class="scroll" id="discount-result" hidden>
<table data-places="{places}" data-budget="{units(report["budget"])}">
<caption>Charges in {text(report["currency"])}</caption>
<thead><tr><th>Billing month</th><th>Source</th><th>Original</th><th>Scenario</th></tr></thead>
<tbody>{rows}</tbody>
<tfoot><tr><th colspan="2">Annual charges</th><td>{text(report["known_charge_total"])}</td><td></td></tr>
<tr><th colspan="2">Variance against budget of {text(report["budget"])}</th>
<td>{text(signed(report["contract_variance"]))}</td><td></td></tr></tfoot></table></div>
""" + DISCOUNT_SCRIPT


DISCOUNT_SCRIPT = r"""<script>
(()=>{
 const controls=document.getElementById('discount-controls');
 const start=controls.querySelector('#discount-start'), end=controls.querySelector('#discount-end');
 const rate=controls.querySelector('#discount-rate'), status=document.getElementById('discount-status');
 const result=document.getElementById('discount-result'), table=result.querySelector('table');
 const rows=Array.from(table.tBodies[0].rows);
 function update(){
   result.hidden=true;
   const input=rate.value.trim();
   if(!input){status.textContent='Enter a percentage to compare charges.';return;}
   if(!/^\d{1,3}(?:\.\d{1,12})?$/.test(input)){
     status.textContent='Use 0 to 100 with up to 12 decimal places.';return;
   }
   const digits=(input.split('.')[1]||'').length+2;
   const denominator=10n**BigInt(digits), cut=BigInt(input.replace('.',''));
   if(cut>denominator){status.textContent='Discount must be between 0 and 100%.';return;}
   if(start.value>end.value){status.textContent='Choose an end month on or after the start.';return;}
   const places=Number(table.dataset.places)+digits;
   function amount(value){
     const raw=(value<0n?-value:value).toString().padStart(places+1,'0');
     const fraction=raw.slice(-places).replace(/0+$/,'');
     return (value<0n?'-':'')+raw.slice(0,-places)+(fraction?'.'+fraction:'');
   }
   let total=0n, count=0;
   for(const [i,row] of rows.entries()){
     const selected=row.dataset.source==='projected' && i>=start.selectedIndex && i<=end.selectedIndex;
     if(selected) count++;
     const charge=BigInt(row.dataset.units)*(selected?denominator-cut:denominator);
     row.cells[3].textContent=amount(charge);
     total+=charge;
   }
   if(!count){status.textContent='Choose a range containing a projected charge.';return;}
   const variance=total-BigInt(table.dataset.budget)*denominator;
   table.tFoot.rows[0].cells[2].textContent=amount(total);
   table.tFoot.rows[1].cells[2].textContent=(variance>0n?'+':'')+amount(variance);
   status.textContent=count+' projected month(s) selected. Annual charges are '+
     (variance===0n?'on budget':amount(variance<0n?-variance:variance)+(variance<0n?' under':' over')+' budget')+'.';
   result.hidden=false;
 }
 function reset(){
   start.selectedIndex=0;
   end.selectedIndex=rows.length-1;
   rate.value='';
   update();
 }
 controls.addEventListener('input',update);
 controls.querySelector('#discount-reset').addEventListener('click',reset);
 reset();
})();
</script>"""


def render(report, csv_bytes, *, back=False, replay=None, product_panel="", cpc_summary_link=False, cost_forecast_panel="", period_comparison_link=False, product_changes_panel="", product_shares_panel=""):
    months, currency = report["months"], report["currency"]
    download = b64encode(csv_bytes).decode("ascii")
    month_links = (f'<a href="summary.html">Capacity report</a> · ' if back else "")
    events = report.get("budget_change_events", ())
    product_link = (' · <a href="#software-product-costs">Software cost by product</a> · '
                    '<a href="#software-product-cost-to-date">Products: Cost to Date</a>') if product_panel else ""
    cpc_link = ' · <a href="contract-cpc-summary.html">Contract CPC summary</a>' if cpc_summary_link else ""
    forecast_link = ' · <a href="#contract-cost-table-forecast">Cost-table forecast scenario</a>' if cost_forecast_panel else ""
    forecast_anchor = ',a[href="#contract-cost-table-forecast"]' if cost_forecast_panel else ""
    period_link = (' · <a href="contract-period-comparison.html">Contract period comparison</a>'
                   if period_comparison_link else "")
    changes_link = ' · <a href="#product-cost-changes">Product cost changes</a>' if product_changes_panel else ""
    changes_anchor = ',a[href="#product-cost-changes"]' if product_changes_panel else ""
    shares_link = ' · <a href="#product-cost-shares">Product Summary: cost shares</a>' if product_shares_panel else ""
    shares_anchor = ',a[href="#product-cost-shares"]' if product_shares_panel else ""
    product_anchor = ',a[href="#software-product-costs"],a[href="#software-product-cost-to-date"]' if product_panel else ""
    event_headers = ""
    if events:
        event_headers = "".join(f'<th scope="col">{name}</th>' for name in
                                ("Original budget","Budget change","Original budget to date","Active budget event"))
    replay_link = ""
    if replay is not None:
        encoded = b64encode(replay).decode("ascii")
        replay_link = (f'<a class="download" download="contract-replay.json" href="data:application/json;base64,{encoded}">'
                       'Download replay configuration</a>')
    rows = []
    for row in months:
        monthly = row["variance"]
        cumulative = row["cumulative_variance"]
        gaps = ", ".join(row["cumulative_missing_billing_months"])
        cells = [
            text(row["budget"]), text(row["actual_charge"]), text(row["projected_charge"]),
            text(STATUS[row["status"]]), f'<span class="{outcome(monthly)}">{text(signed(monthly))}</span>',
            text(row["cumulative_budget"]), text(row["cumulative_charge"]),
            f'<span class="{outcome(cumulative)}">{text(signed(cumulative))}</span>',
            text(CUMULATIVE[row["cumulative_charge_status"]]),
            text(gaps or "None"),
        ]
        if events:
            active = row["budget_event_effective_billing_month"]
            label = row["budget_event_label"]
            active_name = (f"{active} · {label}" if label else active) if active else None
            cells.extend([text(row["baseline_budget"]), text(signed(row["budget_change"])),
                          text(row["cumulative_baseline_budget"]), text(active_name)])
        rows.append(f'<tr id="billing-{row["month"]}"><th scope="row">{text(row["month"])}</th>'
                    + "".join(f"<td>{value}</td>" for value in cells) + "</tr>")
    annual = [
        ("Annual budget", report["budget"]),
        ("Known charges", report["known_charge_total"]),
        ("Annual variance", report["contract_variance"]),
        ("Observed consumption months", report["observed_consumption_months"]),
        ("Projected consumption (MSU)", report["estimated_annual_consumption"]),
        ("Modeled production overage", report["projected_overage_charge"]),
    ]
    if events:
        annual[1:1] = [("Original annual budget",report["baseline_budget"]),
                       ("Annual budget change",signed(report["budget_change"]))]
    annual_rows = "".join(f'<tr><th scope="row">{label}</th><td>{text(value)}</td></tr>' for label, value in annual)
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Contract and consumption</title><style>
body{{font:16px system-ui;max-width:76rem;margin:2rem auto;padding:0 1rem;color:#19343f}}
a{{color:#075b72}} h1{{margin-bottom:.4rem}} h2{{margin-top:1.5rem}}
p{{line-height:1.5}} .scope{{color:#415b69}} .actions{{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap}}
button{{font:inherit;padding:.4rem .7rem;border:1px solid #516d77;border-radius:.25rem;background:#fff;color:#19343f}}
button[aria-pressed=true]{{background:#16495b;color:white}} .download{{margin-left:.6rem}}
.scroll{{overflow:auto}} table{{border-collapse:collapse;font-variant-numeric:tabular-nums;width:100%}}
th,td{{text-align:left;padding:.55rem;border-bottom:1px solid #ccd8d5}}
thead{{background:#edf2f4}} td{{white-space:nowrap}} tr.billing-selected{{background:#fff0cf}}
figure{{margin:.7rem 0}} figure svg{{display:block;min-width:46rem;width:100%;height:auto;font-size:12px;fill:#293f4c}}
.legend{{font-size:.9rem;color:#415b69}} .over{{color:#961c36;font-weight:650}} .under{{color:#056342;font-weight:650}}
svg a:hover text,svg a:focus text{{font-weight:bold;text-decoration:underline}}
@media print{{ .actions,.back{{display:none}} figure[hidden]{{display:block}} .scroll{{overflow:visible}} table{{font-size:.76rem}} th,td{{padding:.25rem;white-space:normal}} }}
</style><main>
<p class="back">{month_links}<a href="#variance-table">Billing-month table</a>{product_link}{cpc_link}{forecast_link}{period_link}{changes_link}{shares_link}</p>
<h1>Contract and consumption</h1>
<p class="scope">{text(report["solution"])} · <strong>{text(currency)}</strong> · Billing months {text(months[0]["month"])} to {text(months[-1]["month"])}</p>
<h2>Budget variance</h2>
<p>Variance is charge minus budget. A positive value is over budget; a negative value is under budget. To-date figures start at the first billing month of this contract. A dash means unavailable or not applicable, not a zero charge.</p>
<div class="actions"><button id="monthly-button" type="button" aria-pressed="true" aria-controls="monthly-chart">By billing month</button>
<button id="to-date-button" type="button" aria-pressed="false" aria-controls="to-date-chart">To date</button>
<a class="download" download="contract-variance.csv" href="data:text/csv;charset=utf-8;base64,{download}">Export variance CSV</a>{replay_link}</div>
<p class="legend">Solid: actual only. Striped: uses a supplied projection. ×: unknown, not zero.
<span class="under">Under budget</span> · <span class="over">Over budget</span>.</p>
<figure class="scroll" id="monthly-chart">{chart(months,currency)}</figure>
<figure class="scroll" id="to-date-chart" hidden>{chart(months,currency,cumulative=True)}</figure>
{reduction_panel(report)}{discount_panel(report)}{event_summary(events)}{compare_budgets(months, currency) if events else ""}<h2 id="variance-table">Billing-month budget and variance to date</h2>
<p>The chart and table use only operator-supplied charges for billing months, not usage periods or measured MSU. One missing charge withholds the cumulative charge and variance from that month onward. Later known monthly values and the cumulative budget remain available. If a prior month uses a projection, the cumulative series includes projections even when a later row has an actual charge.</p>
<div class="scroll"><table><thead><tr>
<th scope="col">Billing month</th><th scope="col">Budget</th><th scope="col">Actual charge</th><th scope="col">Projected charge</th>
<th scope="col">Charge source</th><th scope="col">Monthly variance</th><th scope="col">Budget to date</th>
<th scope="col">Charge to date</th><th scope="col">Variance to date</th><th scope="col">To-date source</th>
<th scope="col">Missing charges to date</th>{event_headers}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>
{product_panel}{cost_forecast_panel}{product_changes_panel}{product_shares_panel}<h2>Annual projection</h2><table><tbody>{annual_rows}</tbody></table>
<p><small>Known charges may be a partial subtotal. The separate consumption scenario uses the mean of observed consumption and the configured future percentage. Supplied charges are not derived from that scenario or validated against an invoice.</small></p>
</main><script>
for(const selected of ['monthly','to-date']){{
 document.getElementById(selected+'-button').addEventListener('click',()=>{{
  for(const view of ['monthly','to-date']){{
   document.getElementById(view+'-chart').hidden=view!==selected;
   document.getElementById(view+'-button').setAttribute('aria-pressed',String(view===selected));
  }}
 }});
}}
document.addEventListener('click',event=>{{
 const link=event.target.closest('a[href^="#billing-"],a[href="#variance-table"]{product_anchor}{forecast_anchor}{changes_anchor}{shares_anchor}');
 if(!link)return;
 const target=document.getElementById(link.getAttribute('href').slice(1));
 if(!target)return;
 event.preventDefault();
 document.querySelector('.billing-selected')?.classList.remove('billing-selected');
 if(target.matches('tr'))target.classList.add('billing-selected');
 target.tabIndex=-1;
 target.focus({{preventScroll:true}});
 target.scrollIntoView({{block:'center'}});
}});
</script></html>'''
