"""Render the selected CPC/hour/workload coverage from the canonical roll-up JSON."""
from html import escape
import json
from pathlib import Path


def render(report):
    payload = json.dumps(report, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    script = Path(__file__).with_name("workload-rollup-view.js").read_text(encoding="utf-8")
    notes = "".join("<p>" + escape(report[key]) + "</p>" for key in ("basis", "dimension", "scope_limit"))
    return ('''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cross-LPAR workloads</title>
<style>
body{font:16px system-ui;color:#19343e;margin:2rem auto;padding:0 1rem;max-width:1150px}
.controls{display:flex;gap:1rem;flex-wrap:wrap;margin:1.2rem 0}label{display:grid;gap:.25rem}
select{font:inherit;color:inherit;max-width:100%;padding:.35em .5em}
.summary{background:#edf5f5;border-left:4px solid #356a71;padding:.75rem 1rem}.summary p{margin:.4rem 0}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.55em;border-bottom:1px solid #ccd5d9}
th{background:#eef4f3}.numeric{white-space:nowrap}
</style>
<a href="summary.html">Capacity overview</a><h1>Cross-LPAR workloads</h1>
''' + notes + '''
<p>Select one CPC, one whole UTC hour and one workload label. Every configured LPAR on the CPC is listed.
  Missing evidence or an absent label is unknown, not zero. The subtotal includes measured contributions only.
  Full measured coverage here means all configured LPARs had an eligible contribution for the selected label, not
  that the entire CPC's GP activity was captured.</p>
<div class="controls">
<label>CPC<select id="rollup-cpc"></select></label>
<label>Hour start (UTC)<select id="rollup-hour"></select></label>
<label>WLM workload · policy · sysplex<select id="rollup-workload"></select></label>
</div>
<section class="summary" aria-live="polite">
<h2 id="rollup-heading">Known subtotal</h2><p id="rollup-subtotal"></p><p id="rollup-coverage"></p>
</section>
<h2>Expected LPARs and their contributions</h2>
<div class="scroll"><table><thead><tr>
<th scope="col">LPAR</th><th scope="col">Writer</th><th scope="col">Writer-local hour</th><th scope="col">Paired RMF intervals</th>
<th scope="col">Evidence</th><th scope="col">GP seconds</th><th scope="col">Million SU</th>
</tr></thead><tbody id="rollup-lpars"></tbody></table></div>
<p>Machine-readable evidence for all selections is included as <code>workload-rollup.json</code> in the report ZIP.</p>
<noscript>JavaScript is required for on-page selection. The report ZIP also contains the underlying JSON.</noscript>
<script type="application/json" id="rollup-data">''' + payload + "</script><script>" + script + "</script></html>")
