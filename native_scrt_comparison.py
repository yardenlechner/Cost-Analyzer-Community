"""Join four independently validated sections of one operator-supplied SCRT run."""
import json
from base64 import b64encode
from datetime import datetime, timedelta
from fractions import Fraction

from native_scrt_hardware import printed_gap
from tfp_production_plan import exact
from tfp_production_plan_view import STYLE, table, value

TITLE = "Unified native SCRT comparison"


def check_scope(p5, n5, n7, e5, product):
    p, n, source, e = (report["source"] for report in (p5, n5, n7, e5))
    for key in ("sha256", "logical_rdw_sha256", "model_sha256", "machine_serial",
                "machine_type_model", "usage_month", "report_period"):
        if not source[key] or any(item[key] != source[key] for item in (p, n, e)):
            return f"Different or missing source identity ({key})."
    if p["coverage"]["H4"].get("unmatched_header"):
        return "The unified comparison does not support unmatched SMF70/89 H4 gaps."
    for section in ("H4", "H6"):
        coverage = source["coverage"][section]
        if coverage["reported_total"] != sum(g["missing_hours"] for g in coverage["gaps"]):
            return f"{section} missing-hour total unavailable or not accounted for by parsed gaps."
    if any(item["cpc"] != p5["cpc"] for item in (n5, n7, e5)):
        return "Different CPC selections."
    if product is None or product["modeled_product"] != p5["product"]:
        return "The E5 MLC map must bind the P5 product ID to the same modeled product."
    for key in ("c5_period", "m5_cpc", "model_period", "m5_lpars", "rmf_writers", "clock_basis"):
        if n[key] != source[key] or e[key] != source[key]:
            return f"Different scope ({key})."
    for prefix, key in (("usage", "c5_period"), ("m5", "m5_cpc"), ("model", "model_period")):
        if any(p[f"{prefix}_{field}"] != bound for field, bound in source[key].items()):
            return f"P5 has a different {key}."
    if source["m5_cpc"] != source["model_period"]:
        return "The modeled window covers only part of the M5 CPC input span."
    roster = {k: v for k, v in source["m5_lpars"].items() if v["sysid"]}
    if (p["m5_lpars"] != roster or
            {w["lpar"]: w["sysid"] for w in source["rmf_writers"]} != {k: v["sysid"] for k, v in roster.items()}):
        return "Incomplete or different M5 writer identities."
    offset = source["recorded_offset_seconds"]
    utc = source["model_period_utc"]
    if (offset is None or offset != n5["recorded_offset_seconds"] or offset != e["recorded_offset_seconds"]
            or utc != e["model_period_utc"] or utc != dict(start=n5["utc_start"], end_exclusive=n5["utc_end_exclusive"])):
        return "Missing or different recorded RMF clock or UTC window."
    if p5["aligned_hour_utc"]:
        aligned = datetime.fromisoformat(p5["aligned_hour_utc"]).replace(tzinfo=None) + timedelta(seconds=offset)
        if aligned.isoformat() != p5["reference_hour_local"]:
            return "The P5 hour uses a different site clock."


def signed(delta):
    if delta is None:
        return None
    return ("+" if Fraction(delta) > 0 else "") + str(delta)


LIMITS = ("Operator-supplied sample. File matches cannot authenticate the run or establish "
          "whole-month agreement, a rounding rule or a charge.")
CHECKS = ("Use the same original SCRT file and matching SMF capture. Check the B5 serial and type/model "
          "against the CPC, the C5 month, the P5 and E5 product mapping and all M5 writers. "
          "Align the model to the full M5 span using the recorded RMF offset. Reconcile H4 and H6 "
          "with the source records and rerun with complete inputs.")
UNITS = ("Compare like units and bases. Use N7 Total MSU Consumed for the span and Peak Hour "
         "Consumption in MSU/h for the printed hour. Do not substitute one for the other.")


def evidence_packets(rows, source, cpc, hours):
    scope = {key: source[key] for key in ("machine_type_model", "machine_serial", "usage_month",
             "report_period", "m5_cpc", "model_period_utc", "recorded_offset_seconds", "clock_basis")}
    scope.update(cpc=cpc, modeled_hours=hours,
                 h4_missing_lpar_hours=source["coverage"]["H4"]["reported_total"],
                 h6_missing_cpc_hours=source["coverage"]["H6"]["reported_total"])
    return [dict(schema="workbench-scrt-evidence-v1", scope=scope, **row,
                 direction="Workbench minus IBM", limitations=LIMITS) for row in rows]


def recheck(data, packets):
    """Compare the saved v1 object with a fresh download before publishing the ZIP."""
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON key in saved SCRT evidence")
        return obj

    def compare(saved, fresh, field):
        # JSON booleans and floats must not pass for integer scope fields.
        if type(saved) is not type(fresh):
            raise ValueError(f"SCRT evidence type mismatch at {field}")
        if isinstance(fresh, dict):
            if saved.keys() != fresh.keys():
                raise ValueError(f"SCRT evidence fields differ at {field}")
            for key, value in fresh.items():
                compare(saved[key], value, f"{field}.{key}")
        elif saved != fresh:
            raise ValueError(f"SCRT evidence mismatch at {field}")

    try:
        saved = json.loads(data, object_pairs_hook=unique)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("invalid saved SCRT evidence JSON") from exc
    if not isinstance(saved, dict):
        raise ValueError("expected one saved SCRT evidence object")
    fresh = next((item for item in packets if item["measure"] == saved.get("measure")), None)
    if fresh is None:
        raise ValueError("missing or unknown SCRT evidence measure")
    compare(saved, fresh, fresh["measure"])
    ibm, model = fresh["ibm"], fresh["workbench"]
    if None in (ibm["value"], model["value"], fresh["delta"]):
        raise ValueError(f'{fresh["measure"]}: numeric verification unavailable. {fresh["next_step"]}')
    return dict(status="verified", measure=fresh["measure"], locator=ibm["locator"],
                unit=fresh["unit"], ibm=ibm["value"], workbench=model["value"],
                direction=fresh["direction"], delta=fresh["delta"])


def evidence_picker(rows):
    options, panels = [], []
    for row in rows:
        key, unit = row["measure"], row["unit"]
        ibm, model = row["ibm"], row["workbench"]
        encoded = b64encode((json.dumps(row, indent=2) + "\n").encode()).decode()
        native_time = ibm["time_basis"] if key == "e5" else f'{ibm["time_basis"]} · {ibm["time"]}'
        options.append(f'<option value="{key}">{value(row["label"])} ({unit})</option>')
        action = (f'<p class="missing"><strong>Comparison withheld.</strong> {value(row["next_step"])}</p>'
                  if row["delta"] is None else "")
        panels.append(f"""<section class="scrt-evidence" data-measure="{key}"{'' if not panels else ' hidden'}>
<h3>{value(row['label'])} · Δ {value(row['delta'])} {unit} (Workbench minus IBM)</h3>
<div class="pair"><div><strong>IBM · {value(ibm['value'])} {unit}</strong>
<p>{value(ibm['locator'])} · {value(ibm['basis'])}<br>{value(native_time)}</p></div>
<div><strong>Workbench · {value(model['value'])} {unit}</strong>
<p>{value(model['basis'])}<br>{value(model['time_basis'])} · {value(model['time'])}</p></div></div>
<p>Coverage · {value(row['coverage'])}</p>{action}
<a download="scrt-evidence-{key}.json" href="data:application/json;base64,{encoded}">Download selected evidence (JSON)</a>
<details><summary>Source fingerprints (SHA-256)</summary>
<p>SCRT <code>{value(ibm['sha256'])}</code><br>Section scope <code>{value(row['scope_sha256'])}</code>
<br>Logical RDW <code>{value(model['logical_rdw_sha256'])}</code><br>Model <code>{value(model['model_sha256'])}</code></p></details>
</section>""")
    return f"""<h2>Inspect one comparison</h2>
<label for="scrt-measure">Measure</label> <select id="scrt-measure">{''.join(options)}</select>
<div aria-live="polite">{''.join(panels)}</div>
<p>The local file includes one measure, machine and applicable product identifiers, sample coverage and source fingerprints.
A dash or JSON null means unavailable. {UNITS}</p>
<script>
const picker = document.getElementById('scrt-measure');
function showEvidence() {{
  for (const panel of document.querySelectorAll('.scrt-evidence'))
    panel.hidden = panel.dataset.measure !== picker.value;
}}
document.querySelectorAll('tbody th').forEach((heading, index) => {{
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = heading.textContent;
  button.addEventListener('click', () => {{
    picker.selectedIndex = index;
    showEvidence();
    picker.focus();
    picker.scrollIntoView({{block: 'start'}});
  }});
  heading.replaceChildren(button);
}});
picker.addEventListener('change', showEvidence);
window.addEventListener('pageshow', showEvidence);
</script>"""


def compare_sections(p5, n5, n7, e5, series):
    source = n7["source"]
    pid = p5["source"]["product_id"]
    product = next((r for r in e5["rows"] if r["section"] == "MLC" and r["native_product_id"] == pid), None)
    issue = check_scope(p5, n5, n7, e5, product)
    if issue:
        return issue, []

    peak = next(r for r in n5["rows"] if r["member"] == "CPC" and r["rank"] == 1)
    dispatch = next(r for r in n7["rows"] if r["member"] == "CPC")
    totals = p5["totals"]
    local = p5["reference_hour_local"]
    gap = printed_gap(source, "CPC", local, p5["active_lpars"] or [])
    raw = totals["raw_msu"]
    delta = None
    if not gap and p5["assessment"] == "conditional_comparison" and raw is not None:
        # The historical page displays six decimals. Subtract before formatting.
        hour = next(h for item in series if (item["cpc"], item["product"]) == (p5["cpc"], p5["product"])
                    for h in item["hours"] if h["hour_local"] == local)
        amount = Fraction(*hour["raw_fraction"])
        raw = exact(amount)
        delta = exact(amount - Fraction(totals["reference_p5_msu"]))
    p5_status = f"{gap} gap" if gap else (" · ".join(p5["blockers"]) or "Conditional hour match")
    count = f'{dispatch["complete_hours"]}/{dispatch["modeled_hours"]} hours'
    if not dispatch["total_comparable"]:
        count += " · incomplete dispatch or native gap"

    def measure(key, label, unit, stamp, ibm, model, difference, coverage, report, locator,
                native_basis, model_basis, model_time, next_step):
        row = dict(measure=key, label=label, unit=unit, scope_sha256=report["source"]["scope_sha256"],
                   ibm=dict(locator=locator, basis=native_basis, time=stamp,
                            time_basis={"e5": "No printed time", "n7-total": "Period"}.get(key, "Site local"),
                            value=None if ibm is None else str(ibm),
                            sha256=source["sha256"], release=source["release"]),
                   workbench=dict(basis=model_basis, time=model_time, value=None if model is None else str(model),
                                  time_basis={"e5": "Site local", "n7-total": "Period"}.get(key, "UTC"),
                                  logical_rdw_sha256=source["logical_rdw_sha256"], model_sha256=source["model_sha256"]),
                   delta=signed(difference), coverage=coverage.replace("_", " "))
        if key in ("p5", "e5"):
            row.update(product_id=pid, modeled_product=p5["product"])
        if difference is None:
            row["next_step"] = next_step
        return row

    def record(section, item):
        number = item["native_record"]
        return f"Native CSV {section} record {number}" if number is not None else f"{section} row absent"

    dispatch_check = ("Check H4/H6 and restore aligned RMF 70-1 dispatch for every scoped LPAR "
                      "over the selected period. Keep MSU totals separate from MSU/h rates.")
    rows = [
        measure("p5", "P5 product · raw LAC", "MSU", local, totals["reference_p5_msu"], raw, delta,
                p5_status, p5, p5["source"]["locator"], f"{pid} printed product peak",
                f'{p5["product"]} raw active LPAR mean LAC sum before caps', p5["aligned_hour_utc"],
                "Check the printed P5 contributor cells and H4/H6 gaps. Restore SMF 70 and activity evidence "
                "for the printed site hour and verify the RMF offset and U5 group membership."),
        measure("n5", "N5 CPC · raw LAC", "MSU", peak["native_first_local"], peak["native_msu"],
                peak["raw_at_native_first_msu"], peak["raw_minus_native_at_first_msu"],
                f'{peak["match_status"]} · {peak["raw_complete_hours"]}/{peak["modeled_hours"]} hours',
                n5, record("N5", peak), "CPC Highest · first printed hour",
                "Coincident uncapped LPAR mean LAC sum", peak["matched_raw_utc"],
                "Check H4/H6 and restore RMF 70-1 samples for every CPC writer at the first printed hour."),
        measure("n7-total", "N7 CPC · dispatch total", "MSU", "M5 span", dispatch["native_total_msu"],
                dispatch["known_consumed_msu"] if dispatch["total_comparable"] else None,
                dispatch["same_span_minus_native_msu"], count, n7, record("N7", dispatch),
                "CPC Total MSU Consumed", "RMF 70-1 shared GP dispatch estimate over complete hours",
                "M5 span", dispatch_check),
        measure("n7-rate", "N7 CPC · dispatch rate", "MSU/h", dispatch["native_first_local"],
                dispatch["native_peak_msu_per_hour"], dispatch["estimated_at_native_peak_msu_per_hour"],
                dispatch["at_native_peak_minus_native_msu_per_hour"], dispatch["native_peak_match"],
                n7, record("N7", dispatch), "CPC Peak Hour Consumption · first printed hour",
                "RMF 70-1 shared GP dispatch estimate normalized by recorded duration",
                dispatch["matched_smf_hour_utc"], dispatch_check),
        measure("e5", "E5 product · Tool vs eligible peak", "MSU", "No timestamp", product["native_tool_msu"],
                product["eligible_peak_msu"], product["eligible_minus_tool_msu"],
                f'{product["comparison_status"]} · {product["known_raw_hours"]}/{e5["modeled_hours"]} known hours',
                e5, record("E5", product), f"{pid} MLC Tool MSUs",
                f'{p5["product"]} eligible sample peak after local EXCLUDE89 ({product["activity_basis"]})',
                ", ".join(product["eligible_peak_times_local"]) or None,
                "Check the MLC Tool cell, H4/H6, product activity, coverage and EXCLUDE89 across M5. "
                "E5 has no printed hour. Do not borrow a P5 time."),
    ]
    return None, evidence_packets(rows, source, p5["cpc"], e5["modeled_hours"])


def render(p5, n7, e5, issue, rows):
    source = n7["source"]
    pid = p5["source"]["product_id"]
    header = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{TITLE}</title>
<style>{STYLE} body{{overflow-wrap:anywhere}}select{{font:inherit;max-width:100%;padding:.4rem}}
.pair{{display:grid;gap:.7rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr))}}
.pair div{{background:#edf3f5;padding:1rem}}.pair p{{margin:.4rem 0 0}}details{{margin-top:1rem}}
summary{{cursor:pointer}}table{{min-width:48rem}}td:nth-child(2){{white-space:nowrap}}
button{{cursor:pointer;font:inherit;background:none;border:0;padding:0;text-align:left;color:#076873;text-decoration:underline}}
</style>
<nav><a href="summary.html">Capacity report</a> · <a href="historical-caps.html">P5 contributors</a> ·
<a href="native-scrt-n5.html">N5 hardware</a> · <a href="native-scrt-n7.html">N7 dispatch</a> ·
<a href="native-scrt-e5.html">E5 products</a></nav><h1>{TITLE}</h1>"""
    if issue:
        return header + f"""<h2>Comparison withheld</h2><p>{value(issue)} Review the individual reports above.</p>
<p>{CHECKS}</p><p>{UNITS}</p></html>"""

    grid = table("Sample comparisons", ("Measure", "Unit", "SCRT time (site local)", "IBM", "Workbench",
                 "Δ", "Coverage"), ((r["delta"] is None, (r["label"], r["unit"], r["ibm"]["time"],
                 r["ibm"]["value"], r["workbench"]["value"], r["delta"], r["coverage"])) for r in rows),
                 numeric=(3, 4, 5))
    span, utc = source["model_period"], source["model_period_utc"]
    return header + f"""
<p>{value(p5["product"])} · {value(pid)} · CPC {value(p5["cpc"])} · {value(source["machine_type_model"])}
/ {value(source["machine_serial"])} · usage month {value(source["usage_month"])}</p>
<p>M5 and modeled sample ({e5["modeled_hours"]} hours) from {value(span["start_local"])} to
{value(span["end_local_exclusive"])} site local, equivalent to {value(utc["start"])} to
{value(utc["end_exclusive"])} UTC. Start times are inclusive and end times exclusive. RMF offset {source["recorded_offset_seconds"]:+} seconds.</p>
<p><strong>Δ = Workbench minus IBM</strong> within each row. A positive value means the model is higher.
A dash indicates unavailable evidence. Highlighted rows have no comparison.</p>
{grid}
{evidence_picker(rows)}
<p>P5 uses raw product LAC at the printed hour. Its separate contributor report subtracts the after-group
candidate from IBM. The N5 peak and N7 rate use the first printed hour for each measure. E5 compares the eligible
sample peak after local EXCLUDE89 with Tool MSUs. E5 has no printed peak time.</p>
<h2>Coverage and source</h2>
<p>C5 reporting period {value(source["report_period"])}. Reported missing time across that period includes
H4 {value(p5["source"]["missing_lpar_hours"])} LPAR-hours and H6 {value(p5["source"]["missing_cpc_hours"])} CPC-hours.
The sample cannot establish whole-month agreement, a rounding rule or a bill.</p>
<p>Operator-supplied SCRT {value(source["release"])} · SHA-256 <code>{value(source["sha256"])}</code>.
Matching file identities do not independently authenticate the run.</p></html>"""
