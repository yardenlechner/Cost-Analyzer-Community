"""Portable hourly GP capture evidence and alternative contributor views."""
from base64 import b64encode
from html import escape

from gp_control import importance_csv

ISSUES = {
    "report_policy_or_class_identity_unavailable": "Report policy or class identity unavailable.",
    "duplicate_report_class_interval": "Duplicate report class for a writer interval. Neither copy is counted.",
    "report_activity_unavailable": "Report activity unavailable, skipped, or not from IBM RMF.",
    "invalid_report_period_or_gp_fields": "Report periods or GP conversion fields are invalid or unavailable.",
    "report_policy_does_not_match_service_policy": "Report policy does not match the service policy in that interval.",
}
IMPORTANCE_ISSUES = {
    "missing_goal_metadata": "Missing goal metadata",
    "ambiguous_goal_type": "Conflicting goal flags",
    "importance_outside_documented_range": "Raw value outside 0–5",
    "importance_conflicts_with_goal_type": "Raw value conflicts with the goal type",
}


def table(headers, rows, *, main=False):
    def cells(values, tag):
        return "".join(f"<{tag}>" + ("—" if value is None else escape(str(value))) +
                       f"</{tag}>" for value in values)

    def comparison_row(values):
        index, stamp, *rest = values
        _, cpc, lpar, *_ = rest
        label = escape(f"Open {stamp} UTC · {cpc} · {lpar}", quote=True)
        return (f'<tr><td><button type="button" data-hour="{index}" aria-controls="hour-{index}" '
                f'aria-label="{label}" aria-expanded="false">{escape(stamp)}</button></td>' + cells(rest, "td") + '</tr>')

    return ('<div class="scroll"><table><thead><tr>' + cells(headers, "th") + '</tr></thead><tbody>' +
            ''.join(comparison_row(row) if main else '<tr>' + cells(row, "td") + '</tr>' for row in rows) +
            '</tbody></table></div>')


def contributors(row, dimension):
    by_workload = dimension == "workload_name"
    names = ["WLM workload", "WLM policy"] if by_workload else ["Service class", "WLM policy", "WLM workload"]
    measures = ["GP seconds", "Million SU", "% of captured GP seconds", "% of total dispatch seconds"]
    output = []
    for contributor in row["breakdowns"][dimension]:
        labels = (contributor["name"], contributor["policy"])
        if not by_workload:
            labels += (", ".join(contributor["workloads"]),)
        output.append(labels + tuple(contributor[key] for key in ("gp_seconds", "million_su", "captured_percent", "total_dispatch_percent")))
    output.append(("Captured total", "—") + (() if by_workload else ("—",)) +
                  (row["captured_gp_seconds"], row["captured_million_su"],
                   "100" if row["captured_gp_seconds"] != "0" else None, row["ibm_capture_percent"]))
    return table(names + measures, output)


def report_classes(row):
    breakdowns = row["breakdowns"]
    reports = breakdowns["report_class"]
    issues = breakdowns["report_class_issues"]
    content = ('<p>Report classes can describe work already counted in service classes. Do not add these rows '
               'to either captured total or use them to split the dispatch difference. The interval count covers usable '
               'observations only. Unobserved intervals may be inactive or missing, not measured zero.</p>')
    if reports:
        columns = ["Report class", "WLM policy", "Observed GP seconds", "Observed million SU", "Observed intervals"]
        content += table(columns, [(item["name"], item["policy"], item["gp_seconds"], item["million_su"],
                                   f'{item["observed_intervals"]} of {row["intervals"]}') for item in reports])
    if not any(item["observed_intervals"] for item in reports):
        content += '<p>No usable ordinary report-class observations matched this LPAR hour.</p>'
    messages = [ISSUES[issue] for issue in issues]
    for item in reports:
        messages.extend(f'{item["name"]} ({item["policy"]}) · {ISSUES[issue]}' for issue in item.get("issues", ()))
    if messages:
        content += '<ul>' + ''.join('<li>' + escape(message) + '</li>' for message in messages) + '</ul>'
    return content


def importance(row):
    measure_keys = ("gp_seconds", "million_su", "captured_percent", "total_dispatch_percent")
    output = []
    for item in row["breakdowns"]["importance"]:
        level = item["importance"]
        label = "Unknown" if level is None else "0 (raw)" if level == 0 else str(level)
        issues = "; ".join(IMPORTANCE_ISSUES[issue] for issue in item["issues"])
        raw_values = ", ".join(map(str, item["raw_importance_values"])) or None
        output.append((label, item["policy"], *[item[k] for k in measure_keys],
                       item["period_observations"], raw_values, issues or "Recorded"))
    output.append(("Captured total", None, row["captured_gp_seconds"], row["captured_million_su"],
                   "100" if row["captured_gp_seconds"] != "0" else None, row["ibm_capture_percent"], None, None, None))
    data = b64encode(importance_csv([row])).decode("ascii")
    return ('<p>Levels 1–5 use the recorded service-period goal importance (1 is highest). Raw 0 groups explicit '
            'discretionary or system-specified goals without distinguishing them. Unknown is captured service-class work '
            'without confirmed importance. It stays in captured totals and is not the difference between dispatch and capture.</p>' +
            table(["Importance", "WLM policy", "GP seconds", "Million SU", "% of captured GP seconds", "% of total dispatch seconds",
                   "Period observations", "Raw values", "Evidence"], output) +
            f'<p><a download="gp-importance-hour.csv" href="data:text/csv;base64,{data}">Download this hour’s importance CSV</a>. '
            'The report ZIP contains <code>gp-importance.csv</code> for all hours.</p>')


def render(report):
    details = []
    summary = []
    for index, row in enumerate(report["hours"], 1):
        stamp, cpc, lpar = row["hour_utc"], row["cpc"], row["lpar"]
        label = f"{stamp} UTC · {cpc} · {lpar}"
        summary.append((index, stamp, row["hour_local"], cpc, lpar, row["captured_gp_seconds"],
                        row["dispatch_gp_seconds"], row["total_dispatch_gp_seconds"], row["difference_seconds"],
                        row["ibm_capture_percent"], row["status"].replace("_", " ")))
        issues = ", ".join(row["issues"]).replace("_", " ")
        local = row["hour_local"] or "not aligned to one local hour"
        details.append(f'<details class="hour-detail" id="hour-{index}"><summary>' + escape(label) + '</summary>' +
                       f'<p>Writer-local hour <strong>{escape(local)}</strong> · {row["intervals"]} matched RMF intervals</p>' +
                       ('<p>Dispatch comparison unavailable · ' + escape(issues) + '</p>' if issues else '') +
                       table(["Dispatch comparison", "GP seconds", "Million SU", "Dispatch minus captured (GP seconds)",
                              "Dispatch minus captured (million SU)", "Captured % of dispatch"],
                             [("Effective dispatch (EDT)", row["dispatch_gp_seconds"], row["dispatch_million_su"],
                               row["difference_seconds"], row["difference_million_su"], row["capture_percent"]),
                              ("Total dispatch (PDT)", row["total_dispatch_gp_seconds"], row["total_dispatch_million_su"],
                               row["total_difference_seconds"], row["total_difference_million_su"], row["ibm_capture_percent"])]) +
                       '<p>The workload-name, service-class and importance views group the same captured periods. Compare them '
                       'as alternatives, not as additional activity.</p>' +
                       '<details data-view="workload-name" open><summary>WLM workload name</summary>' +
                       contributors(row, "workload_name") + '</details>' +
                       '<details data-view="service-class"><summary>Service class</summary>' +
                       contributors(row, "service_class") + '</details>' +
                       '<details data-view="importance"><summary>WLM Importance</summary>' +
                       importance(row) + '</details>' +
                       '<details data-view="report-class"><summary>Report class · overlapping observations</summary>' +
                       report_classes(row) + '</details></details>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>GP capture by LPAR</title><style>body{font:16px system-ui;color:#19343e;margin:2rem auto;padding:0 1rem;max-width:1280px}'
            'table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:.55em;border-bottom:1px solid #ccd5d9}'
            'th{background:#eef4f3}.scroll{overflow:auto}details{padding:.6em 0;border-bottom:1px solid #dce2e5}'
            'summary,button{cursor:pointer}button{font:inherit;color:#185a65;background:white;border:1px solid #a0b4ba;border-radius:4px}'
            '.hour-detail[open]{padding:.8em;margin-block:.6em;border:1px solid #a0b4ba;border-radius:6px}</style>'
            '<a href="summary.html">Capacity overview</a><h1>GP capture by LPAR</h1><p>' + escape(report["scope"]) + '</p>'
            '<h2>Hourly comparison</h2><p>Capture % is WLM service-class GP seconds divided by total dispatch seconds on shared general processors. '
            'Effective dispatch excludes partition-management time. The signed difference is effective dispatch minus captured GP seconds. '
            'A negative difference means captured GP seconds exceed the comparator. When dispatch is unknown, both the difference and percentages '
            'against dispatch are unknown (—). Neither case assigns a residual to any workload. A local hour is shown only when the original writer '
            'clock aligns this whole UTC hour to one local hour.</p>' +
            table(["Hour start (UTC)", "Hour start (writer-local)", "CPC", "LPAR", "Captured GP s", "Effective dispatch s",
                   "Total dispatch s", "Effective minus WLM s", "GP capture %", "Status"], summary, main=True) +
            '<h2>Workload breakdowns by CPC, LPAR and hour</h2><p>Choose a UTC hour above or expand it below. '
            'GP seconds come from RMF 72-3 class periods after removing normalized zIIP and zAAP service. Do not use these figures for '
            'captures with zCBP execution, which this report cannot detect. Million SU is GP seconds multiplied '
            'by the matching RMF 70-1 software rate per interval, then summed. Suites, subsystem address spaces and tenant report classes '
            'are not produced by this comparison. Service-derived totals retain the profile checks. Ordinary report-class observations '
            'also require measured resource consumption on every recorded period.</p>' + ''.join(details) +
            """<script>
document.querySelectorAll("button[data-hour]").forEach(button => {
  const panel = document.getElementById(button.getAttribute("aria-controls"));
  panel.addEventListener("toggle", () => button.setAttribute("aria-expanded", String(panel.open)));
  button.addEventListener("click", () => {
    panel.open = true;
    panel.querySelector("summary").focus({preventScroll:true});
    panel.scrollIntoView({block:"start"});
  });
});
</script></html>""")
