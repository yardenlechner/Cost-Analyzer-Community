"""Render the TFP Solution Usage sheet as a portable report page."""
from base64 import b64encode
import json
from pathlib import Path

TEMPLATE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>TFP monthly solution usage</title>
<style>
body{font:16px system-ui;color:#173441;max-width:1280px;margin:2rem auto;padding:0 1rem}a{color:#076873}
p{line-height:1.5}select{font:inherit;padding:.3rem}.scroll{overflow:auto;max-height:32rem}
table{border-collapse:collapse;width:100%;font-size:.92rem;font-variant-numeric:tabular-nums}
td,th{padding:.55rem;text-align:left;border-bottom:1px solid #cedbe0}thead{background:#edf3f5}
th{position:sticky;top:0}.actions{display:flex;align-items:center;flex-wrap:wrap;gap:1rem}
#tfp-clock{background:#fff1d9;padding:.65rem}
</style>
<a href="summary.html">Capacity report</a>
<h1>TFP monthly solution usage</h1>
<p>Site-declared LPAR membership and modeled usage evidence. These are not IBM TFP metered totals or charges. Monthly entitlements are input quantities. The signed comparison is usage minus the supplied entitlement in the same unit, and is shown only with complete coverage. No price or vendor overage is inferred.</p>
<p><strong>Production and unassigned consumption.</strong> Sum of measured interval effective shared-GP dispatch seconds (RMF 70-1 SMF70EDT) multiplied by the contemporaneous physical service rate. No normalized hourly rate or rolling value is substituted.</p>
<p><strong>DevTest raw peak.</strong> Highest simultaneous sum of the writers' hourly mean rolling SMF70LAC rates. Already rolling, unadjusted, and never summed across time as consumed MSU.</p>
<div class="actions"><label>Usage month <select id="tfp-month"></select></label>
<a download="tfp-monthly.csv" href="data:text/csv;charset=utf-8;base64,@@CSV@@">Download all months CSV</a></div>
<p id="tfp-period" role="status"></p><p id="tfp-clock" hidden>Observed writers do not share one fixed site-local to UTC offset. Scoped usage and peaks are withheld.</p>
@@FIXED_COST@@
<p>A known estimate is the subtotal of supported LPAR-hours. A known DevTest peak is the highest comparable hour, not a certified monthly peak when coverage is incomplete. A dash is unavailable, not observed zero.</p>
<div id="tfp-monthly" class="scroll"></div>
<h2>LPAR assignment and evidence</h2>
<div id="tfp-lpars" class="scroll"></div>
<p>The archive also includes <code>tfp-monthly.json</code> and <code>tfp-hourly.csv</code> with the site-local hour evidence.</p>
<noscript>Enable JavaScript for the interactive tables, or use the report CSV and JSON.</noscript>
<script type="application/json" id="tfp-data">@@DATA@@</script>
<script>@@SCRIPT@@</script></html>"""

FIXED_COST = """<section id="tfp-devtest-fixed-cost" aria-labelledby="tfp-cost-heading">
<h2 id="tfp-cost-heading">DevTest fixed monthly cost</h2>
<p>Site-supplied fee only. It is independent of peak entitlement, captured usage, or missing RMF evidence.
This is not an invoice, usage-based price, or prorated amount.</p>
<p id="tfp-cost-month" role="status"></p>
</section>"""


def render(report, csv):
    preview = {**report, "months": [{key: value for key, value in month.items() if key != "hours"}
                                    for month in report["months"]]}
    data = json.dumps(preview, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return (TEMPLATE.replace("@@CSV@@", b64encode(csv).decode("ascii"))
            .replace("@@FIXED_COST@@\n", FIXED_COST + "\n" if "devtest_fixed_cost_source" in report else "")
            .replace("@@SCRIPT@@", Path(__file__).with_name("tfp-usage-view.js").read_text(encoding="utf-8"))
            .replace("@@DATA@@", data))
