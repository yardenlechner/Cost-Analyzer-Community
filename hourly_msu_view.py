"""Build the self-contained hourly comparison page for offline report archives."""
import json
from pathlib import Path


def render(report):
    payload = json.dumps(report, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.replace("@@SCRIPT@@", Path(__file__).with_name("hourly-msu-view.js").read_text()).replace("@@DATA@@", payload)


TEMPLATE = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hourly MSU vs R4HA · Cost Analyzer</title>
<style>
body{font:16px system-ui;color:#19333e;max-width:1120px;margin:1.5rem auto;padding:1rem}
h1{margin-bottom:.5rem}p{line-height:1.45;margin-top:0}a{color:#075d8b}
.filters{display:flex;gap:1rem;flex-wrap:wrap;margin:1.25rem 0}.filters label{display:grid;gap:.3rem}
select,button{font:inherit;padding:.35rem;max-width:100%}
#chart{width:100%;height:auto;display:block;margin-bottom:.8rem}
.legend{display:flex;gap:1rem;flex-wrap:wrap;font-size:.9rem}
.dispatch{color:#006c67}.lac{color:#864615}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
td,th{text-align:left;border-bottom:1px solid #ccd9df;padding:.45rem;vertical-align:top}
thead{background:#eef3f5}td:first-child,td:nth-child(2){white-space:nowrap}
.pager{margin-top:1rem;display:flex;gap:1rem;align-items:center}
</style>
<a href="summary.html">Capacity report</a>
<h1>Hourly MSU vs R4HA</h1>
<p><strong>Estimated hourly GP consumption</strong> uses the LPAR writer's RMF 70-1 effective shared general-purpose CP dispatch time (SMF70EDT), multiplied by each interval's physical CPU service rate (SMF70CPA) and normalized to one hour. It excludes specialty processors and partition management time. This is a dispatch-based estimate, not a direct measurement of billed or product-specific usage.</p>
<p><strong>Raw R4HA</strong> is the mean of the same hour's reported SMF70LAC samples. Those samples are already rolling averages and are not averaged over another four hours. No mobile reductions, capping, or licensing adjustments are applied.</p>
<p>Both rates are shown in millions of service units per hour (MSU/h) for the same fixed-grid hour, labeled by its site-local start. The equivalent UTC start is shown when the writer clock can be aligned. A product selection filters by known LPAR activity and does not allocate the LPAR's consumption to that product. An em dash means the value is unavailable or outside the selected scope.</p>
<div class="filters"><label>CPC <select id="comparison-cpc"></select></label>
<label>LPAR <select id="comparison-lpar"></select></label>
<label>Product context <select id="comparison-product"></select></label></div>
<p id="coverage" role="status"></p>
<div class="legend"><span class="dispatch">● Estimated hourly GP consumption</span><span class="lac">◆ Raw R4HA (mean LAC)</span></div>
<svg id="chart" viewBox="0 0 900 190" aria-hidden="true"></svg>
<div class="scroll"><table>
<thead><tr><th scope="col">Site-local hour start</th><th scope="col">Equivalent UTC start</th>
<th scope="col">Hourly GP estimate (MSU/h)</th><th scope="col">Raw R4HA (MSU/h)</th><th scope="col">Comparison status</th></tr></thead>
<tbody id="comparison-rows"></tbody></table></div>
<div class="pager"><button id="previous" type="button">Previous</button><span id="range"></span><button id="next" type="button">Next</button></div>
<noscript><p>Enable JavaScript to select a scope and view the hourly comparison, or use hourly-msu.json from the report archive.</p></noscript>
<script type="application/json" id="hourly-data">@@DATA@@</script><script>@@SCRIPT@@</script>
</html>"""
