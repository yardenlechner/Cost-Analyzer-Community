"""Build a portable, read-only workspace from one decoded analysis run."""
from html import escape
import csv
import json
from itertools import islice
from pathlib import Path
import monthly
import mvm

PREVIEW_ROWS = 250
EVIDENCE = {
    "workloads": ("WLM classes", "SMF 72-3", ("interval_start_local", "sid", "system", "workload", "class_type", "class_name", "period", "tcb_su", "srb_su", "ziip_su"),
                  "Service and report classes can overlap. The counters retain their recorded service units."),
    "jobs": ("Jobs and started tasks", "SMF 30-2/3", ("interval_start_local", "sid", "job", "jes_id", "step", "step_cpu_seconds", "step_srb_seconds"),
             "CPU and SRB values are interval seconds. Matching jobs to CPC peaks requires a time-valid system map."),
    "registrations": ("Product registrations", "SMF 89-1", ("usage_start_local", "usage_end_local", "sid", "system", "evidence", "owner", "name", "product_id", "tcb_seconds", "srb_seconds"),
                      "Registrations describe product evidence for the recorded bucket. Product peak scope comes from supplied activity or configured product-registration and declaration rules.")
}


def evidence_preview(directory, counts):
    sections = {}
    for key, (title, record_type, columns, note) in EVIDENCE.items():
        path = directory / (key + ".csv")
        sample = []
        if path.is_file():
            with path.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                for row in islice(reader, PREVIEW_ROWS):
                    sample.append([row.get(column, "") for column in columns])
        sections[key] = dict(title=title, record=record_type, columns=columns, note=note,
                             total=counts.get(key, 0), rows=sample)
    return sections


def no89_import_panel(lines):
    if not lines:
        return ""
    rows = []
    for row in lines:
        native = row["product_id"] + (":" + row["feature_code"] if row["feature_code"] else "")
        members = row["activity"]["members"]
        scope = ("All modeled LPARs" if members == "ALL" else
                 ", ".join(f'{pair["cpc"]} / {pair["lpar"]}' for pair in members))
        cells = "".join(f"<td>{escape(str(value))}</td>" for value in (row["line"],native,row["product"],scope))
        rows.append(f"<tr>{cells}</tr>")
    return ('<details class="panel" id="no89-import"><summary>Imported NO89 product membership</summary>'
            '<p class="hint">Membership is declared, not observed installation or pricing eligibility. '
            'Hourly decisions still require mapped, complete 89-1 recording coverage. '
            'Missing capacity still withholds an affected peak candidate. See SMF evidence for hourly decisions. '
            'The report ZIP contains no89-commands.txt, no89-import.json and input-digests.json.</p>'
            '<div class="scroll"><table><thead><tr><th>Input line</th><th>IBM product / feature</th>'
            '<th>Modeled product</th><th>Declared members</th></tr></thead><tbody>'
            + "".join(rows) + '</tbody></table></div></details>')


def render(result, counts, directory, *, include_prices=False, source_label=None,
           product_planning=False, model=None, mvm_report=None, exclusion_source_lines=None, reference_scope=None,
           adjustments=None, plex_report=None, supplied_native_p5=False, no89_source_lines=None, job_group_operation=None,
           contributor_identities=None, cost_edit_operation=None, container_peak_report=None, activity_trace=None):
    """Return one offline HTML file. Only approved report fields enter the payload."""
    directory = Path(directory)
    templates = []
    peaks = []
    for peak in result["peaks"]:
        cleaned = {k: peak[k] for k in ("cpc", "product", "peak_msu", "hours", "coverage_complete")}
        cleaned["second_distinct_peak_msu"] = peak.get("second_distinct_peak_msu")
        cleaned["second_distinct_hours"] = peak.get("second_distinct_hours", [])
        if "excluded_hours" in peak:
            cleaned["excluded_hours"] = peak["excluded_hours"]
        if include_prices and "estimated_period_peak_charge" in peak:
            cleaned.update(currency=peak["currency"], charge=peak["estimated_period_peak_charge"])
            if peak.get("mvm_price_withheld"):
                cleaned["mvm_price_withheld"] = True
        if "job_window_page" in peak:
            page = peak["job_window_page"]
            template_id = f"job-window-{len(templates)}"
            cleaned["job_window_template"] = template_id
            templates.append(f'<template id="{template_id}"><a href="{page}.html">Job/STC details</a></template>')
        peaks.append(cleaned)
    report = dict(hours=result["hours"], peaks=peaks, missing=result["missing"],
                  unknown=result.get("unknown_product_hours", []), duplicates=result["duplicates"], basis=result["basis"], prices=bool(include_prices),
                  records=counts.get("records_read"), source=source_label,
                  evidence=evidence_preview(directory, counts))
    if activity_trace:
        # Whitelist only the fields needed to explain each rule. Never embed tariffs.
        lines = {row["product"]: row["line"] for row in no89_source_lines or ()}
        rules = []
        for name in activity_trace["products"]:
            rule = model["products"][name]["activity"]
            if rule["type"] == "registration89":
                rules.append(dict(owner=rule["owner"], ids=rule["product_ids"],
                                  flags=rule.get("accepted_flags", ["00"])))
            else:
                scope = rule["members"]
                rules.append(dict(line=lines.get(name), members=scope if isinstance(scope, str)
                                  else [[m["cpc"], m["lpar"]] for m in scope]))
        report["activity_trace"] = dict(activity_trace, rules=rules)
    if result.get("exclude89"):
        report["exclude89"] = result["exclude89"]
    if exclusion_source_lines:
        report["exclusion_source_lines"] = {
            row["rule"]: (str(row["line"]) if row["line"] == row["end_line"] else f'{row["line"]}–{row["end_line"]}')
            for row in exclusion_source_lines}
    report["groups"] = []
    for group in result.get("group_peaks", []):
        group_fields = ("group", "product", "cpcs", "coverage_complete", "observed_peak_msu", "observed_peak_hours",
                        "second_distinct_msu", "second_distinct_hours", "missing_hours", "hourly")
        row = {key: group[key] for key in group_fields}
        if "excluded_hours" in group:
            row["excluded_hours"] = group["excluded_hours"]
        if include_prices and "estimated_period_peak_charge" in group:
            row.update(currency=group["currency"], charge=group["estimated_period_peak_charge"])
            if group.get("mvm_price_withheld"):
                row["mvm_price_withheld"] = True
        report["groups"].append(row)
    audit = directory / "product-audit.csv"
    if audit.is_file():
        columns = ("cpc", "lpar", "hour", "product", "active", "reason")
        with audit.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            sample = [[row.get(column, "") for column in columns] for row in islice(reader, PREVIEW_ROWS)]
            total = len(sample) + sum(1 for _ in reader)
        report["evidence"]["activity"] = dict(title="Product activity decisions", record="Product-scope audit",
            columns=columns, note="Hourly model decisions and the recorded reason for each decision.", total=total, rows=sample)
    comparison = {}
    report["monthly"] = monthly.build(
        result, model or {"products": dict.fromkeys(p["product"] for p in peaks if p["product"] is not None)},
        include_prices=include_prices, adjustments=adjustments, comparison=comparison)
    if comparison:
        report["monthly_comparison"] = comparison
    compare_contributors = len(report["monthly"]) > 1 and any(
        row["product"] is not None for month in report["monthly"] for row in month["rows"])
    if compare_contributors:
        report["contributor_evidence"] = contributor_identities or {}
        report["contributor_roster"] = (model or {}).get("cpcs", {})
    if adjustments is not None:
        report["monthly_adjustment_basis"] = adjustments["basis"]
    if plex_report is not None:
        report["pricing_plex"] = plex_report
    if mvm_report is None and model and "mvm" in model:
        mvm_report = mvm.build(result, model)
    if mvm_report is not None:
        report["mvm"] = mvm.preview(mvm_report, gross_before_reductions=adjustments is not None)
    if container_peak_report is not None:
        from monthly_container_peaks import CSV_FIELDS
        report["container_peak_report"] = dict(container_peak_report, csv_fields=CSV_FIELDS)
    payload = json.dumps(report, default=str, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    # Keep records such as </script> inside the JSON data element.
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    efficiency_link = (directory / "monthly-usage-efficiency.html").is_file()
    reduction_scaling_link = (directory / "reduction-scaling.html").is_file()
    svc_link = (directory / "svc-audit.html").is_file()
    container_link = (directory / "container-declarations.html").is_file()
    wlm_link = (directory / "monthly-wlm-contributors.html").is_file()
    suites_link = (directory / "job-stc-suites.html").is_file()
    cpc_summary_link = (directory / "contract-cpc-summary.html").is_file()
    coefficient_link = include_prices and (directory / "cost-coefficients.html").is_file()
    planning = '<a href="planning.html">Scenario planner ↗</a>' if (directory / "planning.html").is_file() else ""
    if (directory / "contract.html").is_file():
        planning += '<a href="contract.html">Contract and consumption ↗</a>'
    if (directory / "tfp-production-plan.html").is_file():
        planning += '<a href="tfp-production-plan.html">TFP Production plan ↗</a>'
    if (directory / "lpar-migration.html").is_file():
        planning += '<a href="lpar-migration.html">LPAR migration plan ↗</a>'
    if (directory / "lpar-clone.html").is_file():
        planning += '<a href="lpar-clone.html">LPAR clone plan ↗</a>'
    if (directory / "wlm-workload-removal.html").is_file():
        planning += '<a href="wlm-workload-removal.html">WLM workload removal plan ↗</a>'
    unified_scrt_link = (directory / "native-scrt-comparison.html").is_file()
    if unified_scrt_link:
        planning += '<a href="native-scrt-comparison.html">Unified native SCRT comparison ↗</a>'
    if (directory / "native-scrt-n5.html").is_file():
        planning += '<a href="native-scrt-n5.html">Native SCRT N5 peak comparison ↗</a>'
    if (directory / "input-overlap-audit.json").is_file():
        planning += '<a href="input-overlap-audit.json">Overlapping input audit ↗</a>'
    if (directory / "monthly-evidence-readiness.html").is_file():
        planning += '<a href="monthly-evidence-readiness.html">Monthly evidence readiness ↗</a>'
    if (directory / "native-scrt-n7.html").is_file():
        planning += '<a href="native-scrt-n7.html">Native SCRT N7 dispatch comparison ↗</a>'
    if (directory / "native-scrt-e5.html").is_file():
        planning += '<a href="native-scrt-e5.html">Native SCRT E5 product comparison ↗</a>'
    if (directory / "lpar-removal.html").is_file():
        planning += '<a href="lpar-removal.html">LPAR removal plan ↗</a>'
    if (directory / "job-group-plan.html").is_file():
        kind = job_group_operation if job_group_operation in ("move", "scale", "shift") else "move"
        planning += f'<a href="job-group-plan.html">Job/STC group {kind} ↗</a>'
    for filename,title in (("tfp-monthly.html","TFP monthly solution usage"),("hourly-msu.html","Hourly MSU vs R4HA"),("peak-jobs.html","Jobs in peak window"),("historical-caps.html","Historical caps"),("capacity-groups.html","Capacity group history"),("gp-control.html","GP capture by LPAR and workload"),("workload-rollup.html","Cross-LPAR workloads"),("cap.html","Defined Capacity"),("adjustments.html","Hourly reductions")):
        if (directory/filename).is_file():
            planning += f'<a href="{filename}">{title} ↗</a>'
    reference_link = ""
    if reference_scope:
        context = " · ".join(reference_scope[key] for key in ("usage_month", "cpc", "product"))
        reference_link = '<p><a href="monthly-reference.html">Monthly reference reconciliation</a> · ' + escape(context) + '</p>'
    if (directory / "monthly-job-peak-comparison.html").is_file():
        reference_link += '<p><a href="monthly-job-peak-comparison.html">Monthly Job/STC peak window comparison</a></p>'
    if suites_link:
        planning = '<a href="job-stc-suites.html">Job/STC Suites ↗</a>' + planning
    if efficiency_link:
        planning = '<a href="monthly-usage-efficiency.html">Monthly usage efficiency ↗</a>' + planning
    if coefficient_link:
        from cost_coefficient_adjustment import OPERATION_TITLES
        title = OPERATION_TITLES.get(cost_edit_operation, "Scenario cost coefficient adjustment")
        planning = f'<a href="cost-coefficients.html">{title} ↗</a>' + planning
    if cpc_summary_link:
        planning = '<a href="contract-cpc-summary.html">Contract CPC summary ↗</a>' + planning
    if reduction_scaling_link:
        planning = '<a href="reduction-scaling.html">Reduction scaling plan ↗</a>' + planning
    if svc_link:
        planning = '<a href="svc-audit.html">Single Version Charging declarations ↗</a>' + planning
        if include_prices:
            planning += '<p>Scenario prices shown here are standalone and not adjusted for SVC declarations.</p>'
    if container_link:
        planning = '<a href="container-declarations.html">LPAR container declarations ↗</a>' + planning
    if (directory / "monthly-container-activity-max.html").is_file():
        planning = '<a href="monthly-container-activity-max.html">Monthly Container activity MAX R4HA ↗</a>' + planning
    if wlm_link:
        planning = '<a href="monthly-wlm-contributors.html">Monthly WLM workload contributors ↗</a>' + planning
    template = TEMPLATE.replace("<aside>", '<aside style="overflow:auto">', 1) if efficiency_link or coefficient_link or cpc_summary_link or reduction_scaling_link or svc_link or container_link or wlm_link or suites_link or unified_scrt_link else TEMPLATE
    return (template.replace("@@MONTHLY_PANEL@@", Path(__file__).with_name("monthly-panel.html").read_text())
            .replace("@@MONTHLY_REFERENCE_LINK@@",reference_link)
            .replace("@@ACTIVITY_JS@@", Path(__file__).with_name("activity-evidence.js").read_text() if activity_trace else "")
            .replace("@@ACTIVITY_PANEL@@", ACTIVITY_PANEL if activity_trace else "")
            .replace("@@MONTHLY_JS@@", Path(__file__).with_name("monthly-view.js").read_text()).replace(
                "@@CONTAINER_PEAK_REFRESH@@", "\n drawMonthlyContainerPeaks(month,cpcs);" if container_peak_report is not None else "")
            .replace("@@MONTHLY_SERIES_JS@@", Path(__file__).with_name("monthly-series.js").read_text())
            .replace("@@MONTHLY_CHART_EXPORT_JS@@", Path(__file__).with_name("monthly-chart-export.js").read_text())
            .replace("@@CONTAINER_PEAK_PANEL@@", Path(__file__).with_name("monthly-container-peaks-panel.html").read_text()
                     if container_peak_report is not None else "")
            .replace("@@CONTAINER_PEAK_JS@@", Path(__file__).with_name("monthly-container-peaks.js").read_text()
                     if container_peak_report is not None else "")
            .replace("@@CONTRIBUTOR_PANEL@@", Path(__file__).with_name("monthly-contributors-panel.html").read_text() if compare_contributors else "")
            .replace("@@CONTRIBUTOR_JS@@", Path(__file__).with_name("monthly-contributors.js").read_text() if compare_contributors else "")
            .replace("@@PRICING_PLEX_PANEL@@", Path(__file__).with_name("pricingplex-panel.html").read_text() if plex_report is not None else "")
            .replace("@@PRICING_PLEX_JS@@", Path(__file__).with_name("pricingplex-view.js").read_text() if plex_report is not None else "")
            .replace("@@MVM_PANEL@@", Path(__file__).with_name("mvm-panel.html").read_text() if mvm_report is not None else "")
            .replace("@@MVM_JS@@", Path(__file__).with_name("mvm-view.js").read_text() if mvm_report is not None else "")
            .replace("@@JOB_LINKS@@", "".join(templates)).replace("@@PLANNING@@", planning)
            .replace("@@PRODUCT_PLAN@@", '<p class="hint"><a href="planning.html">Model product peaks in Workload planning</a></p>'
                     if product_planning else "")
            .replace("@@NATIVE_P5_LINK@@", '<p class="hint"><a href="historical-caps.html">'
                     'Compare contributors from supplied native P5</a></p>' if supplied_native_p5 else "")
            .replace("@@NO89_IMPORT@@", no89_import_panel(no89_source_lines))
            .replace("@@DATA@@", payload))


ACTIVITY_PANEL = """
<section id="activityEvidence">
<div class="tools"><h3 class="subhead">Product activity and peak eligibility</h3>
<label>Product<select id="activityProduct"></select></label>
<button type="button" id="activityExport">Export selected hour CSV</button></div>
<p id="activityRule" class="hint"></p><p id="activityOutcome"></p><div id="activityRows"></div>
<p class="hint">Each row shows the LPAR’s raw mean LAC. A candidate requires capacity and known activity across the CPC.
EXCLUDE89 changes peak eligibility only. A matching registration can establish activity with partial coverage.
NO89 membership and absence of registration require full mapped recording and a confirmed complete extract.
Check product-audit.csv by CPC, LPAR, site hour and product. Recording references use registrations.csv by SID, system and usage hour.</p>
</section>"""


TEMPLATE = '''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Capacity analysis · Cost Analyzer</title>
<style>
:root{font-family:Inter,Arial,sans-serif;color:#152c3b;background:#f4f6f7;font-size:15px;--navy:#122b3b;--teal:#006c67;--line:#ced8dd;--muted:#4d626e}
*{box-sizing:border-box}body{margin:0}aside{position:fixed;inset:0 auto 0 0;width:205px;background:var(--navy);color:white;padding:30px 14px}
.brand{font-size:20px;font-weight:750;letter-spacing:-.7px;margin:0 9px 40px}nav{display:grid;gap:6px}nav button,nav a{font:inherit;text-align:left;padding:12px;border:0;border-radius:5px;color:#d9e6e9;background:transparent;text-decoration:none;cursor:pointer}nav [aria-current=page]{background:#274753;color:white;box-shadow:inset 3px 0 #6ed8bf}nav button:hover,nav a:hover{background:#234250}
main{margin-left:205px;max-width:1580px;padding:32px clamp(18px,3vw,52px) 48px}h1{font-size:clamp(25px,3vw,43px);letter-spacing:-1.5px;margin:0 0 6px}h2{font-size:19px;letter-spacing:-.4px;margin:0}p{line-height:1.5;margin:5px 0 12px}header p,.hint,.empty,footer{color:var(--muted)}.top,.tools{display:flex;align-items:flex-end;flex-wrap:wrap;justify-content:space-between;gap:14px}.top{margin-bottom:22px}.tools{margin-bottom:15px}.group{display:flex;flex-wrap:wrap;gap:10px}label{font-size:12px;display:grid;gap:4px;color:var(--muted);font-weight:650}select,input,button.page{font:inherit;font-size:14px;padding:8px 10px;border:1px solid #aabcc2;border-radius:5px;background:white;color:var(--navy)}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px;margin-bottom:15px}.card,.panel{background:white;border:1px solid var(--line);border-radius:8px}.card{padding:16px}.card>span{display:block;font-size:13px;color:var(--muted)}.card strong{display:block;font-size:28px;margin:8px 0 1px;font-variant-numeric:tabular-nums}.panel{padding:18px;margin-bottom:14px;min-width:0}.hint{font-size:13px;margin-top:5px}.scroll{overflow:auto;max-height:410px}.smallscroll{max-height:325px}table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px 10px;white-space:nowrap;border-bottom:1px solid #e3e9ed}th{position:sticky;top:0;background:#eef3f4;z-index:1;font-weight:650}tbody tr:nth-child(even){background:#f8fafa}button.page{cursor:pointer}button:disabled{opacity:.45;cursor:default}.status{font-size:12px;color:var(--muted)}.pager{display:flex;align-items:center;gap:9px;margin-top:10px}.nowrap{white-space:nowrap}.plot{height:220px;width:100%;display:block}.key{font-size:13px;color:var(--teal)}.subhead{font-size:16px;margin:16px 0 8px}.tag{color:var(--teal);font-size:13px;font-weight:650}.empty{padding:12px 2px}.source{color:#633f0c;background:#fff4d8;border-radius:5px;padding:7px 12px;font-size:13px;display:inline-block;overflow-wrap:anywhere}button:focus-visible,a:focus-visible,input:focus-visible,select:focus-visible{outline:3px solid #db8a00;outline-offset:2px}footer{font-size:12px;line-height:1.5;margin-top:18px}
@media(max-width:790px){aside{position:static;width:auto;padding:12px 15px}.brand{margin:0 6px 7px;font-size:17px}nav{display:flex;flex-wrap:wrap;gap:3px}nav button,nav a{padding:7px 10px;font-size:13px}main{margin:0;padding:20px 12px}.panel{padding:13px}.cards{gap:7px;grid-template-columns:repeat(2,minmax(0,1fr))}.card{padding:12px}.card strong{font-size:23px}.top{margin-bottom:16px}.plot{height:180px}}
</style></head><body>
<aside><p class="brand">Cost Analyzer</p><nav aria-label="Report sections">
<button data-view="overview" aria-current="page">Capacity overview</button><button data-view="monthly">MLC Monthly Summary</button><button data-view="evidence">SMF evidence</button><button data-view="jobs">Job ranking</button><button data-view="quality">Data quality</button>@@PLANNING@@
</nav></aside><main><header class="top"><div><h1 id="title">Capacity overview</h1><p id="period"></p></div><span id="source" class="source" hidden></span></header>
<noscript>This report requires JavaScript for interactive tables. Full numeric results are included in capacity.json and the decoded CSV files.</noscript>
<section id="overview">
<div class="panel"><div class="tools"><div><h2>Hourly capacity</h2><p class="hint">Raw hourly mean LAC from SMF 70-1.</p></div><div class="group"><label>CPC<select id="cpc"></select></label><label>LPAR<select id="lpar"></select></label></div></div>
<div id="cards" class="cards"></div><canvas class="plot" id="plot" aria-label="Hourly capacity in MSU. Exact values are available in the hourly observations table." role="img"></canvas><p class="hint" id="plotnote"></p></div>
<div class="panel"><h2>Period peaks</h2><p class="hint">CPC and configured product peaks across complete CPC-hours. Brackets count observed hours at each value. Times are hour-start labels in the site clock.</p><p class="hint" id="peakScope" hidden>Modeled EXCLUDE89 applies to product peaks, not CPC totals. Coverage distinguishes missing evidence from fully excluded hours.</p><div id="peaks"></div><section id="peakdistribution" hidden><h3 id="distributiontitle"></h3><div id="contributors"></div></section>@@PRODUCT_PLAN@@</div>
@@NATIVE_P5_LINK@@
@@NO89_IMPORT@@
<div class="panel" id="productpanel" hidden><div class="tools"><h2>Hourly product MSU</h2><label>View<select id="gridproduct"></select></label><button id="exportproducts" type="button">Export CSV</button></div><p class="hint">Choose a product for its hourly LPAR contributions. A blank contribution indicates an inactive LPAR or unresolved hour. The product total is blank for unresolved hours.</p><p class="hint" id="productScope" hidden>When EXCLUDE89 applies, the total and LPAR columns show eligible values. Select a product to see its raw total and withheld LPARs. An excluded hour is not zero.</p><div id="productgrid"></div></div>
<div class="panel" id="grouppanel" hidden><div class="tools"><div><h2>Coincident CPC group peaks</h2><p class="hint">Configured groups across CPCs. Each total uses one product at the same hour across the selected machines.</p></div><label>Group<select id="group"></select></label></div><div id="groupcards" class="cards"></div><p class="hint" id="groupmeta"></p><div id="grouptable"></div></div>
<div class="panel"><h2>Hourly observations</h2><p class="hint">Select an hour to inspect the recorded LPAR means.</p><label>Hour<select id="hour"></select></label><div id="detail"></div>@@ACTIVITY_PANEL@@<h3 class="subhead">Selected series</h3><div id="series"></div></div>
</section>
@@MONTHLY_PANEL@@
<section id="evidence" hidden><div class="panel"><div class="tools"><div><h2>Decoded records</h2><p class="hint">Evidence from all input streams. Records use their original system identities.</p></div><label>Record family<select id="family"></select></label></div><p class="tag" id="record"></p><p id="evnote" class="hint"></p><label>Filter preview by any field<input id="search" type="search" placeholder="Job, WLM class, product or system"></label><p id="evcount" class="hint"></p><div id="evtable"></div></div></section>
<section id="jobs" hidden><div class="panel"><h2>Rank job intervals</h2><p class="hint">Recorded SMF 30 interval values, ranked separately by CPU or SRB seconds. Time filters use the interval start on the source system clock. Each row represents one decoded step interval.</p><div class="group"><label>Metric<select id="jobmetric"><option value="step_cpu_seconds">Step CPU · CPT</option><option value="step_srb_seconds">Step SRB · CPS</option></select></label><label>System ID<select id="jobsid"></select></label><label>From (inclusive)<input type="datetime-local" step="1" id="jobfrom"></label><label>Until (exclusive)<input type="datetime-local" step="1" id="jobuntil"></label></div><p class="hint" id="jobscope"></p><div id="jobtable"></div></div></section>
<section id="quality" hidden><div class="panel"><h2>Capture coverage</h2><div id="qualitycards" class="cards" style="margin-top:12px"></div><p class="hint">Missing expected capacity samples are grouped by LPAR-hour across all CPCs.</p><div id="gaps"></div><h3 class="subhead">Unresolved product scope</h3><p class="hint">These CPC and product hours have complete capacity samples and unresolved product activity on at least one LPAR.</p><div id="unknown"></div></div><div class="panel" id="exclusionPanel" hidden><h2>Modeled EXCLUDE89</h2><p class="hint">These rules affect product peak candidates only. Raw capacity, decoded records and the activity audit remain unchanged.</p><div id="exclusionRules"></div><h3 class="subhead">Hourly decisions</h3><div id="exclusionAudit"></div></div><div class="panel"><h2>Calculation scope</h2><p id="basis"></p><p id="pricebasis"></p></div></section>
<footer>Local report · site-clock hour starts · exact reported MSU values are preserved in the tables.</footer>
</main>@@JOB_LINKS@@<script id="report" type="application/json">@@DATA@@</script><script>
'use strict';
const d=JSON.parse(document.getElementById('report').textContent), $=id=>document.getElementById(id);
const stamp=value=>String(value).replace('T',' '), fmt=value=>value==null?'—':String(value), cpcs=[...new Set(d.hours.map(x=>x.cpc).concat(d.peaks.map(x=>x.cpc)))];
const sections={overview:'Capacity overview',monthly:'MLC Monthly Summary',evidence:'SMF evidence',jobs:'Job ranking',quality:'Data quality'};
function element(tag,value){const e=document.createElement(tag);if(value!=null)e.textContent=String(value);return e}
function options(id,items){const select=$(id);select.replaceChildren(...items.map(([value,label])=>new Option(label,value)))}
function cards(id,items){$(id).replaceChildren(...items.map(([name,value])=>{const e=element('div');e.className='card';e.append(element('span',name),element('strong',fmt(value)));return e}))}
function table(id,headers,rows,empty){
 const root=$(id);let page=0;const size=35;
 function draw(){root.replaceChildren();if(!rows.length){const p=element('p',empty);p.className='empty';root.append(p);return}
 const scroll=element('div');scroll.className='scroll';const t=element('table'),head=t.createTHead().insertRow();headers.forEach(s=>{const cell=element('th',s);cell.scope='col';head.append(cell)});const body=t.createTBody();
 rows.slice(page*size,(page+1)*size).forEach(r=>{let row=body.insertRow();r.forEach(v=>{const cell=row.insertCell();if(v instanceof HTMLTemplateElement)cell.append(v.content.cloneNode(true));else if(v instanceof HTMLElement)cell.append(v);else cell.textContent=fmt(v)})});scroll.append(t);root.append(scroll);
 if(rows.length>size){let pager=element('div');pager.className='pager';const back=element('button','Previous'),next=element('button','Next');[back,next].forEach(b=>b.className='page');back.disabled=page===0;next.disabled=(page+1)*size>=rows.length;back.onclick=()=>{page--;draw()};next.onclick=()=>{page++;draw()};pager.append(back,element('span',(page*size+1)+'–'+Math.min((page+1)*size,rows.length)+' of '+rows.length),next);root.append(pager)}}
 draw()
}
function navigate(view){view=view.split('?')[0];if(!Object.hasOwn(sections,view))view='overview';for(const key of Object.keys(sections))$(key).hidden=key!==view;
 document.querySelectorAll('nav button').forEach(b=>{if(b.dataset.view===view)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});
 $('title').textContent=sections[view];$('period').hidden=view==='monthly';if(view==='monthly' && monthlyReports.length)restoreMonth();if(view==='overview')paint()}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{location.hash=b.dataset.view==='monthly'?monthlyLocation:b.dataset.view});window.addEventListener('hashchange',()=>navigate(location.hash.slice(1)));
const clocks=[...new Set(d.hours.map(x=>x.hour))].sort();
$('period').textContent=clocks.length?stamp(clocks[0])+' to '+stamp(clocks[clocks.length-1])+' · selected hour starts':'No capacity hours';
if(d.source){$('source').hidden=false;$('source').textContent=d.source}else $('source').remove();
options('cpc',cpcs.map(c=>[c,c]));let selected=[],points=[];
const hasExclusions=Boolean(d.exclude89?.length);
const decisionFor=(point,product)=>point?.product_exclusions && Object.hasOwn(point.product_exclusions,product) ? point.product_exclusions[product] : null;
function eligibleMembers(point,product){
 const decision=decisionFor(point,product);
 const scope=point?.active_product_lpars ?? {};
 return decision ? decision.eligible_lpars : (Object.hasOwn(scope,product) ? scope[product] : null);
}
const decisions={excluded:'Excluded',partial:'Partially excluded',no_active_match:'No active LPAR matched',unknown_activity:'Unknown activity',missing_capacity:'Missing capacity'};
$('peakScope').hidden=$('productScope').hidden=$('exclusionPanel').hidden=!hasExclusions;
if(hasExclusions){
 const lines=d.exclusion_source_lines;
 table('exclusionRules',['Rule',...(lines?['Command lines']:[]),'CPC','LPARs','Products','Start (inclusive)','Resume (exclusive)','Active'],
    d.exclude89.map(r=>[r.rule,...(lines?[lines[r.rule]]:[]),r.cpc,[r.lpars].flat().join(', '),[r.products].flat().join(', '),stamp(r.start),stamp(r.resume),r.active?'Yes':'No']),
    'No exclusion rules configured.');
 table('exclusionAudit',['CPC','Site hour start','Product','Rule matches','Decision','Raw product MSU','Withheld active LPARs','Unknown activity LPARs','Missing capacity LPARs'],
    d.hours.flatMap(h=>Object.entries(h.product_exclusions ?? {}).map(([p,r])=>[h.cpc,stamp(h.hour),p,
    Object.entries(r.matches).map(([n,lpars])=>n+' ('+lpars.join(', ')+')').join(', '),decisions[r.status],r.raw_product_msu,
    r.withheld_active_lpars.join(', '),r.unknown_activity_lpars.join(', '),r.missing_capacity_lpars.join(', ')])),
    'No active exclusion rule matched the model period.');
}
function peakWithCount(value,hours){return value==null ? null : value+' ['+hours.length+']'}
function peakHours(peak,hours){
 if(peak.product==null || !hours.length)return hours.map(stamp).join(', ')||'—';
 const links=element('span');
 for(const hour of hours){
   const button=element('button',stamp(hour));button.type='button';
   button.onclick=()=>{
     const point=selected.find(h=>h.hour===hour);
     const members=eligibleMembers(point,peak.product);
     const total=point?.product_means?.[peak.product];
     $('distributiontitle').textContent=peak.cpc+' · '+peak.product+' · '+stamp(hour);
     const rows=Array.isArray(members) ? members.map(lpar=>{
       const msu=point.lpar_means[lpar];
       const share=Number(total)>0 ? (Number(msu)*100/Number(total)).toFixed(2)+'%' : null;
       return [lpar,msu,share];
     }) : [];
     table('contributors',[hasExclusions?'Eligible LPAR':'Active LPAR','Raw MSU','Share of product MSU'],rows,
       Array.isArray(members)?'No active LPARs at this hour.':'Contributor detail unavailable for this hour.');
     $('peakdistribution').hidden=false;
   };
   links.append(button,' ');
 }
 return links;
}
function showHourlyProducts(cpc,products){
 const panel=$('productpanel');
 panel.hidden=products.length===0;
 if(panel.hidden)return;
 const selector=$('gridproduct');
 options('gridproduct',[['','All products on CPC'],...products.map(p=>[p,p])]);
 function drawGrid(){
   const product=selector.value;
   const lpars=Array.from($('lpar').options,option=>option.value).filter(Boolean);
   const headers=product
     ? ['CPC','Site hour start','Product',...(hasExclusions?['Eligible MSU','Raw product MSU','Peak scope','Withheld active LPARs']:['Total MSU']),...lpars]
     : ['CPC','Site hour start',...products.flatMap(p=>hasExclusions?[p+' · eligible MSU',p+' · peak scope']:[p])];
   const rows=selected.map(h=>{
     const totals=h.product_means ?? {};
     const total=name=>Object.hasOwn(totals,name) ? totals[name] : null;
     const context=[cpc,stamp(h.hour)];
     const status=p=>decisions[decisionFor(h,p)?.status] ?? (total(p)!=null?'Unchanged':(h.complete?'Unknown activity':'Missing capacity'));
     if(!product)return [...context,...products.flatMap(p=>hasExclusions?[total(p),status(p)]:[total(p)])];
     const active=eligibleMembers(h,product) ?? [];
     const rule=decisionFor(h,product);
     const scope=hasExclusions?[rule ? rule.raw_product_msu : total(product),status(product),rule?.withheld_active_lpars.join(', ')]:[];
     return [...context,product,total(product),...scope,...lpars.map(l=>total(product)!=null && active.includes(l) ? h.lpar_means[l] : null)];
   });
   table('productgrid',headers,rows,'No product hours.');
   $('exportproducts').onclick=()=>downloadCsv(headers,rows,'hourly-product-msu.csv');
 }
 selector.onchange=drawGrid;
 drawGrid();
}
function downloadCsv(headers,rows,filename){
   function csvCell(value){
     let text=String(value ?? '');
     if(/^\\s*[=+@-]|^[\\t\\r\\n]/.test(text))text="'"+text;
     return '"'+text.replaceAll('"','""')+'"';
   }
   const csv=[headers,...rows].map(row=>row.map(csvCell).join(',')).join('\\r\\n')+'\\r\\n';
   downloadCsvText(csv,filename);
}
function downloadCsvText(csv,filename){
   const url=URL.createObjectURL(new Blob(['\\uFEFF',csv],{type:'text/csv;charset=utf-8'}));
   const link=element('a');link.href=url;link.download=filename;
   document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function selectCpc(){const c=$('cpc').value;selected=d.hours.filter(h=>h.cpc===c).sort((a,b)=>a.hour.localeCompare(b.hour));
 const members=new Set(selected.flatMap(h=>Object.keys(h.lpar_means)));for(const gap of d.missing)if(gap.cpc===c)members.add(gap.lpar);
 options('lpar',[['','All LPARs'],...[...members].sort().map(l=>[l,l])]);options('hour',selected.map((h,i)=>[i,stamp(h.hour)]));
 const peaks=d.peaks.filter(p=>p.cpc===c),peak=peaks.find(p=>p.product==null);
 if(peak?.hours?.length){const i=selected.findIndex(h=>h.hour===peak.hours[0]);if(i>=0)$('hour').value=String(i)}
 $('peakdistribution').hidden=true;
 showHourlyProducts(c,peaks.filter(p=>p.product!=null).map(p=>p.product));
 const fields=['Scope','Peak MSU','Peak hour(s)','Second distinct MSU','Second hour(s)','Coverage'];if(hasExclusions)fields.push('Excluded hours');if(d.prices)fields.push('Illustrative charge');
 const hasWindows=peaks.some(p=>p.job_window_template);if(hasWindows)fields.push('Job/STC window');
 table('peaks',fields,peaks.map(p=>{const cells=[p.product??'All LPARs',peakWithCount(p.peak_msu,p.hours),peakHours(p,p.hours),peakWithCount(p.second_distinct_peak_msu,p.second_distinct_hours),peakHours(p,p.second_distinct_hours),p.coverage_complete?'Complete':'Incomplete'];if(hasExclusions)cells.push(p.product==null?null:(p.excluded_hours?.length ?? 0));if(d.prices)cells.push(p.mvm_price_withheld?'Withheld (modeled MVM)':p.charge==null?'—':p.charge+' '+p.currency);if(hasWindows)cells.push(p.job_window_template?$(p.job_window_template):null);return cells}),'No peaks available.');
 series();detail()}
function series(){const l=$('lpar').value;
 points=selected.map(h=>[h.hour,l?(Object.hasOwn(h.lpar_means,l)?h.lpar_means[l]:null):(h.complete?sumValues(Object.values(h.lpar_means)):null)]);
 const valid=points.filter(p=>p[1]!=null);let peak=null;for(const [,v] of valid)if(peak===null||Number(v)>Number(peak))peak=v;
 cards('cards',[['Observed peak · MSU',peak],['Hours with a value',valid.length+' / '+selected.length],['Series',l||'CPC total']]);table('series',['Hour start','Mean LAC · MSU'],points.map(p=>[stamp(p[0]),p[1]]),'No capacity observations.');
 $('plotnote').textContent='Gaps mark hours without a complete value for the selected series.';paint()}
function sumValues(values){if(!values.length)return null;
 // Decimal-string addition keeps the displayed CPC sum identical to the source means.
 const parts=values.map(v=>String(v).toLowerCase().split('e')).map(([m,e])=>{let [a,b='']=m.split('.');return [BigInt(a+b),b.length-Number(e||0)]});
 const scale=Math.max(0,...parts.map(p=>p[1]));const sum=parts.reduce((s,[n,k])=>s+n*10n**BigInt(scale-k),0n);
 if(!scale)return String(sum);const digits=String(sum).padStart(scale+1,'0');return digits.slice(0,-scale)+'.'+digits.slice(-scale)}
@@ACTIVITY_JS@@
function detail(){const h=selected[Number($('hour').value)];if(!h){table('detail',[],[],'No hour selected.');return}
 if(d.activity_trace)showActivity(h,Number($('hour').value));
 const missing=d.missing.filter(m=>m.cpc===h.cpc&&m.timestamps.some(t=>t.slice(0,13)===h.hour.slice(0,13))).map(m=>m.lpar);
 table('detail',['LPAR','Mean LAC · MSU','Samples'],[...Object.entries(h.lpar_means).map(([l,v])=>[l,v,'Complete']),...missing.map(l=>[l,null,'Incomplete'])],'No LPAR evidence.')}
function paint(){const canvas=$('plot');if(canvas.offsetWidth===0)return;const w=canvas.clientWidth,h=canvas.clientHeight,scale=window.devicePixelRatio||1;canvas.width=w*scale;canvas.height=h*scale;let ctx=canvas.getContext('2d');if(!ctx)return;ctx.scale(scale,scale);
 const finite=points.map(p=>p[1]==null?null:Number(p[1]));const max=finite.reduce((v,p)=>p!=null&&Number.isFinite(p)?Math.max(v,p):v,0)||1;const left=54,right=w-12,top=12,bottom=h-28;const x=i=>finite.length===1?(right+left)/2:left+i*(right-left)/Math.max(1,finite.length-1);const y=v=>bottom-v/max*(bottom-top);
 ctx.font='11px Arial';ctx.textAlign='right';for(let i=0;i<5;i++){const v=max*i/4;ctx.strokeStyle='#d9e4e7';ctx.beginPath();ctx.moveTo(left,y(v));ctx.lineTo(right,y(v));ctx.stroke();ctx.fillStyle='#49606c';ctx.fillText(Number(v.toPrecision(3)),left-6,y(v)+3)}
 ctx.fillStyle='#49606c';ctx.textAlign='left';if(points.length)ctx.fillText(stamp(points[0][0]).slice(0,16),left,h-6);ctx.textAlign='right';if(points.length>1&&w>305)ctx.fillText(stamp(points.at(-1)[0]).slice(0,16),right,h-6);
 ctx.strokeStyle='#00746c';ctx.lineWidth=2;ctx.beginPath();let prev=false;finite.forEach((v,i)=>{if(v==null||!Number.isFinite(v)){prev=false;return}if(prev)ctx.lineTo(x(i),y(v));else ctx.moveTo(x(i),y(v));prev=true});ctx.stroke();
 ctx.fillStyle='#00746c';finite.forEach((v,i)=>{if(v!=null&&Number.isFinite(v)&&(finite.length<=60||(finite[i-1]==null&&finite[i+1]==null))){ctx.beginPath();ctx.arc(x(i),y(v),3,0,Math.PI*2);ctx.fill()}})}
function evidence(){const s=d.evidence[$('family').value],q=$('search').value.trim().toLowerCase();const rows=s.rows.filter(r=>!q||r.some(v=>String(v).toLowerCase().includes(q)));
 $('record').textContent=s.record;$('evnote').textContent=s.note;$('evcount').textContent=s.total+' decoded rows · '+s.rows.length+' in preview · '+rows.length+' matching';
 table('evtable',s.columns.map(c=>c.replaceAll('_',' ')),rows,q?'No preview rows match the filter.':'No evidence rows for this record family.')}
options('family',Object.entries(d.evidence).map(([k,s])=>[k,s.title]));$('family').onchange=()=>{$('search').value='';evidence()};$('search').oninput=evidence;
function showGroup(){
 if(!d.groups.length)return;
 const g=d.groups[Number($('group').value)], summary=[['Observed peak · MSU',g.observed_peak_msu],['Second distinct · MSU',g.second_distinct_msu],['Missing hours',g.missing_hours.length]];
 if(hasExclusions)summary.push(['Fully excluded group hours',g.excluded_hours?.length ?? 0]);
 if(d.prices&&g.mvm_price_withheld)summary.push(['Illustrative group charge','Withheld (modeled MVM)']);
 else if(d.prices&&g.charge!=null)summary.push(['Illustrative group charge',g.charge+' '+g.currency]);
 cards('groupcards',summary);$('groupmeta').textContent=g.product+' · Peak hour(s): '+(g.observed_peak_hours.map(stamp).join(', ')||'—');
 table('grouptable',['Hour start',hasExclusions?'Eligible group MSU':'Group MSU',...g.cpcs,...(hasExclusions?['Excluded CPCs']:[])],
    g.hourly.map(h=>[stamp(h.hour),h.msu,...g.cpcs.map(c=>h.cpc_product_msu[c]),...(hasExclusions?[h.excluded_cpcs?.join(', ')]:[])]),'No group hours.');
}
if(d.groups.length){$('grouppanel').hidden=false;options('group',d.groups.map((g,i)=>[i,g.group]));$('group').onchange=showGroup;showGroup()}
function rankedJobs(){
 const jobs=d.evidence.jobs, ix=k=>jobs.columns.indexOf(k), metric=$('jobmetric').value, sid=$('jobsid').value, from=$('jobfrom').value, until=$('jobuntil').value;
 const norm=t=>t.length===16?t+':00':t;
 const within=jobs.rows.filter(row=>{const t=row[ix('interval_start_local')];return (!sid||row[ix('sid')]===sid)&&(!from||t>=norm(from))&&(!until||t<norm(until))});
 const valid=within.filter(r=>r[ix(metric)]!==''&&Number.isFinite(Number(r[ix(metric)]))).sort((a,b)=>Number(b[ix(metric)])-Number(a[ix(metric)]));
 const truncated=jobs.total>jobs.rows.length;
 $('jobscope').textContent=(truncated?'Partial ranking: first '+jobs.rows.length+' of '+jobs.total+' decoded intervals.':jobs.total+' decoded intervals in this run.')+' '+valid.length+' intervals have a valid selected timer in this scope. '+(within.length-valid.length)+' omitted for missing timers. These seconds measure one accounting component.';
 table('jobtable',['Rank','SID','Job','JES ID','Step','Interval start',metric==='step_cpu_seconds'?'CPT seconds':'CPS seconds'],valid.map((r,i)=>[i+1,...['sid','job','jes_id','step','interval_start_local',metric].map(k=>r[ix(k)]||'—')]),from&&until&&norm(from)>=norm(until)?'Select an end later than the start.':'No matching intervals with a valid timer.');
}
const jobData=d.evidence.jobs;const sids=[...new Set(jobData.rows.map(r=>r[jobData.columns.indexOf('sid')]).filter(Boolean))].sort();
options('jobsid',[['','All systems'],...sids.map(sid=>[sid,sid])]);for(const key of ['jobmetric','jobsid','jobfrom','jobuntil'])$(key).onchange=rankedJobs;rankedJobs();
cards('qualitycards',[['Records read',d.records],['Incomplete LPAR-hours',d.missing.length],['Duplicate capacity samples',d.duplicates],['Unresolved CPC/product hours',d.unknown.length]]);
table('gaps',['CPC','LPAR','Missing sample starts'],d.missing.map(g=>[g.cpc,g.lpar,g.timestamps.map(stamp).join(', ')]),'No missing expected capacity samples.');
table('unknown',['CPC','Product','Hour start'],d.unknown.map(r=>[r.cpc,r.product,stamp(r.hour)]),'No unresolved product activity among hours with complete capacity.');
$('basis').textContent=d.basis;$('pricebasis').textContent=d.prices?'Configured illustrative prices are visible in this HTML.':'This HTML omits price values. Access to the other archive files is managed separately.';
@@CONTAINER_PEAK_JS@@@@MONTHLY_JS@@@@MONTHLY_SERIES_JS@@@@MONTHLY_CHART_EXPORT_JS@@
@@CONTRIBUTOR_JS@@
@@MVM_JS@@
@@PRICING_PLEX_JS@@
$('cpc').onchange=selectCpc;$('lpar').onchange=series;$('hour').onchange=detail;window.addEventListener('resize',paint);selectCpc();evidence();navigate(location.hash.slice(1));
</script></body></html>'''
