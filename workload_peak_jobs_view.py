"""Pack the W02 window and exports into the ordinary product Job/STC page."""
import csv
from html import escape
from io import StringIO
import json
from pathlib import Path

from workload_peak_jobs import BUCKETS, WORKLOAD

CONTEXT = ("cpc", "product", "peak_hour_local", "selected_hour_local", "window_start_local", "window_end_exclusive_local")
JOB_COLUMNS = (*CONTEXT, *WORKLOAD, "lpar", "sid", "job", "jes_id", "reader_start_local", "evidence",
               "hour_local", "hour_utc", "intervals", "cpt_seconds", "cps_seconds", "observed_gp_msu",
               "observed_peak_contribution_msu", "smf30_writer_evidence", "conversion_issues")
COVERAGE_COLUMNS = (*CONTEXT, *WORKLOAD, "lpar", "hour_local", "hour_utc", "wlm_writer_sid", "wlm_status",
                    "wlm_gp_seconds", "wlm_million_su", *(f"{bucket}_{metric}" for bucket in BUCKETS
                    for metric in ("fragments", "cpt_seconds", "cps_seconds", "cpt_known_fragments", "cps_known_fragments")),
                    "unresolved_reasons")
UNTRUSTED = {"cpc", "product", *WORKLOAD, "lpar", "sid", "job", "jes_id", "evidence", "wlm_writer_sid"}
LEGEND = {"selected": "Confirmed selected", "other": "Confirmed other workload",
          "unresolved": "Unresolved (residual)", "captured_mapped": "All mapped to this LPAR"}
SCRIPT = Path(__file__).with_name("workload-peak-jobs-view.js")


def context(report):
    accounting = report["accounting"]
    return dict(cpc=report["cpc"], product=report["product"], peak_hour_local=report["peak_hour"],
                selected_hour_local=report["selected_hour"], window_start_local=accounting["window_start"],
                window_end_exclusive_local=accounting["window_end_exclusive"])


def workload_options(workload):
    if workload["workloads"]:
        return workload["workloads"]
    return [dict(coverage=workload["coverage_without_workload"], jobs=[])]


def writer_description(evidence):
    return " · ".join(
        (f'SMF 30 system={entry["system"] or "not recorded"}; sysplex={entry["sysplex"] or "not recorded"}'
         if entry["status"] == "recorded" else "Static SID assertion") for entry in evidence)


def export_rows(report, kind, options=None):
    base = context(report)
    options = workload_options(report["workload_jobs"]) if options is None else options
    for option in options:
        prefix = {**base, **{key: option.get(key) for key in WORKLOAD}}
        if kind == "coverage":
            for coverage in option["coverage"]:
                writer = coverage["writer"]
                buckets = {f"{bucket}_{column}": value for bucket in BUCKETS for column, value in coverage[bucket].items()}
                yield dict(**prefix, **{key: coverage[key] for key in
                          ("lpar", "hour_local", "hour_utc", "wlm_status", "wlm_gp_seconds", "wlm_million_su")},
                           wlm_writer_sid=writer["sid"] if writer else None, **buckets,
                           unresolved_reasons=reasons(coverage["unresolved_reasons"]))
        else:
            for job in option["jobs"]:
                ident = {key: job[key] for key in ("lpar", "sid", "job", "jes_id", "reader_start_local", "evidence")}
                for measured in job["matched_hours"]:
                    yield {**prefix, **ident, **measured,
                           "smf30_writer_evidence": writer_description(measured["smf30_writer_evidence"]),
                           "conversion_issues": " ".join(measured["conversion_issues"])}


def reasons(counts):
    return " · ".join(f"{key}={count}" for key, count in sorted(counts.items()))


def csv_line(values):
    stream = StringIO(newline="")
    csv.writer(stream, quoting=csv.QUOTE_ALL).writerow(values)
    return stream.getvalue()


def csv_text(item, key):
    value = item.get(key)
    if (key in UNTRUSTED and isinstance(value, str) and
            (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t","\r","\n")))):
        return "'" + value
    return value


def csv_rows(report, kind, options=None):
    keys = COVERAGE_COLUMNS if kind == "coverage" else JOB_COLUMNS
    return [dict(lpar=item["lpar"], line=csv_line(csv_text(item, key) for key in keys))
            for item in export_rows(report, kind, options)]


def csv_bytes(report, kind):
    keys = COVERAGE_COLUMNS if kind == "coverage" else JOB_COLUMNS
    return (csv_line(keys) + "".join(row["line"] for row in csv_rows(report, kind))).encode("utf-8-sig")


def render(report):
    workload = report["workload_jobs"]
    options = workload_options(workload)
    selectors = []
    for index, item in enumerate(options):
        label = " · ".join(item[k] for k in reversed(WORKLOAD)) if "workload" in item else "No WLM workload observed in this window"
        selectors.append(f'<option value="{index}">{escape(label)}</option>')
    outside = workload["outside_mapped_scope"]
    outside_text = "; ".join(f'{key.replace("_", " ")}: {row["rows"]} interval rows, '
                             f'CPT {row["cpt_seconds"] if row["cpt_seconds"] is not None else "—"} s, '
                             f'CPS {row["srb_seconds"] if row["srb_seconds"] is not None else "—"} s'
                             for key, row in sorted(outside.items()))
    mapping_note = ("Membership comes from the site's supplied full-run assignments." if workload["map_supplied"] else
                    "No run-to-workload map was supplied. Captured work is not assigned to a WLM workload.")
    data = dict(status=workload["statuses"], buckets=BUCKETS, coverage_header=csv_line(COVERAGE_COLUMNS),
                job_header=csv_line(JOB_COLUMNS), options=[
                    {**item, "job_csv": csv_rows(report, "jobs", [item]),
                     "coverage_csv": csv_rows(report, "coverage", [item])} for item in options])
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    headings = ("Job", "JES ID", "Reader start (local)", "LPAR", "SID", "Local hour", "UTC hour",
                "Interval fragments", "CPT seconds", "CPS seconds", "Observed MSU", "Four-hour contribution (MSU)",
                "Mapping evidence", "SMF 30 writer evidence", "Conversion notes")
    coverage_headings = ("Local hour", "LPAR", "Matched UTC hour", "RMF writer SID", "WLM evidence",
                         "WLM GP seconds", *(LEGEND[key] + " (fragments · CPT s · CPS s)" for key in BUCKETS),
                         "Unresolved fragment reasons")
    job_headers = "".join(f'<th scope="col">{heading}</th>' for heading in headings)
    coverage_headers = "".join(f'<th scope="col">{heading}</th>' for heading in coverage_headings)
    return f"""
<section id="workload-job-drilldown" tabindex="-1"><h2>Job/STC runs by WLM workload</h2>
<p>{mapping_note} An hour qualifies only where the matched 70-1/72-3 writer, clock and measured workload
corroborate that selection. Native SMF 30 system/sysplex evidence must agree when recorded. Otherwise the
site's static SID assertion applies. This does not independently identify which jobs used the product, or establish a charge.
The LPAR checkboxes above also filter this view.</p>
<p><label>WLM workload <select id="workload-job-choice">{"".join(selectors)}</select></label>
<button id="workload-job-download" type="button">Download selected jobs CSV</button>
<button id="workload-coverage-download" type="button">Download selected coverage CSV</button></p>
<p id="workload-job-status" aria-live="polite"></p>
<div class="scroll"><table id="workload-matched-jobs"><caption>Matched observed job hours</caption>
<thead><tr>{job_headers}</tr></thead><tbody></tbody></table></div>
<p>A dash means no supported value. The MSU columns use the existing writer-rate conversion and the four-hour
contribution rule, not product use. A partly matched run can contribute in only some hours.</p>
<div class="scroll"><table id="workload-job-coverage"><caption>Workload and Job/STC evidence by LPAR-hour</caption>
<thead><tr>{coverage_headers}</tr></thead><tbody></tbody></table></div>
<p>Within matched SMF 30 SID/LPAR scope, the captured buckets are selected, confirmed other, and unresolved.
Their counters are known CPT and CPS subtotals and may omit invalid timers. An unresolved bucket is the captured
SMF 30 residual, not the difference from RMF 72-3 or an estimate of unobserved work. WLM GP is an independent
measurement and cannot be reconciled to these job counters by subtraction.</p>
<p>Separate window-wide evidence outside the mapped scope (could not place on a selected LPAR):
{escape(outside_text) if outside_text else "none observed"}. Capture completeness cannot be inferred.</p>
<noscript>Enable JavaScript to filter the report, or use the separate workload jobs and coverage CSVs in the archive.</noscript>
<script type="application/json" id="workload-job-data">{payload}</script>
<script>{SCRIPT.read_text(encoding="utf-8")}</script></section>"""
