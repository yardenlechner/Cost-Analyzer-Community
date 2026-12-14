"""Offline Suite and observed SMF 30 residual report."""
from job_stc_suites import BUCKETS, COUNTERS, INPUT, REPORT
from monthly_job_peak_comparison_view import download, safe, table

UNIT_HEADERS = ("Known CPT sec", "Known CPS sec", "CPT + CPS sec", "Fragments", "CPT observations", "CPS observations")
STATUS = {"observed": "Observed", "partial": "Partial", "unobserved": "Unobserved run", "unavailable": "Unavailable",
          "unverified": "Withheld from Suite", "attributed": "Attributed", "withheld": "Withheld from Suite"}


def quantities(amounts):
    return tuple(amounts[key] for key in (*COUNTERS, "fragments", "cpt_observations", "cps_observations"))


def render(report, csv, structured, selection):
    suite_rows = [(suite["name"], STATUS[suite["status"]], *quantities(suite["totals"])) for suite in report["suites"]]
    suite_table = table("Suite totals", ("Suite", "Evidence", *UNIT_HEADERS), suite_rows)
    sections = []
    for idx, suite in enumerate(report["suites"], 1):
        suite_lpars = table("Attributed Suite totals by LPAR", ("LPAR", *UNIT_HEADERS),
                            [(lpar, *quantities(total)) for lpar, total in suite["by_lpar"].items()])
        run_totals = table("Declared runs and observed attribution",
                           ("LPAR", "SID", "Job/STC name", "JES ID", "Reader start local", "Site evidence",
                            "Status", "Withheld fragments", *UNIT_HEADERS),
                           [(run["lpar"], run["sid"], run["job"], run["jes_id"], run["reader_start_local"], run["evidence"],
                             STATUS[run["status"]], run["withheld_fragments"], *quantities(run["totals"]))
                            for run in suite["members"]])
        run_hours = table("Declared members' raw observed run-hours",
                          ("LPAR", "SID", "Job/STC name", "JES ID", "Reader start local", "Hour local", "Hour UTC",
                           "Status", *UNIT_HEADERS),
                          [(run["lpar"], run["sid"], run["job"], run["jes_id"], run["reader_start_local"],
                            h["hour_local"], h["hour_utc"], STATUS[h["status"]], *quantities(h["observed"]))
                           for run in suite["members"] for h in run["hours"]])
        sections.append(f'<details id="suite-{idx}"><summary>{safe(suite["name"])}</summary>{suite_lpars}'
                        f'{run_totals}{run_hours}</details>')
    lpars = table("Captured SMF 30 balance by LPAR", ("LPAR", "Counter scope", *UNIT_HEADERS),
                  [(lpar, label, *quantities(totals[key])) for lpar, totals in report["lpar_totals"].items()
                   for key, label in BUCKETS])
    hours = table("LPAR-hour capture and balance",
                  ("LPAR", "Hour local", "RMF hour UTC", "RMF sysplex / system / SID", "Capture issues", "Counter scope", *UNIT_HEADERS),
                  [(cell["lpar"], cell["hour_local"], cell["hour_utc"],
                    " / ".join(cell["rmf_writer"].values()) if cell["rmf_writer"] else None,
                    " · ".join(text.replace('_', ' ') for text in cell["issues"]) or None,
                    label, *quantities(cell["totals"][key]))
                   for cell in report["lpar_hours"] for key, label in BUCKETS])
    remaining_runs = table("Identified run-hours outside attributed Suites",
                           ("LPAR", "SID", "Job/STC name", "JES ID", "Reader start local", "Hour local", "Hour UTC",
                            "Residual scope", *UNIT_HEADERS),
                           [(row["lpar"], row["sid"], row["job"], row["jes_id"], row["reader_start_local"],
                             row["hour_local"], row["hour_utc"], dict(BUCKETS)[row["bucket"]], *quantities(row["observed"]))
                            for row in report["residual_run_hours"]])
    outside = table("Intervals outside confirmed CPC/LPAR scope", ("Reason", "Intervals", "Known CPT sec", "Known CPS sec"),
                    [(reason.replace('_', ' '), row["rows"], row["cpt_seconds"], row["srb_seconds"])
                     for reason, row in sorted(report["outside_mapped_scope"].items())])
    quality = report["quality"]
    return f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Job/STC Suites</title>
<style>body{{font:15px system-ui;color:#17323d;background:#f5f7f8;max-width:1420px;margin:auto;padding:clamp(12px,3vw,40px)}}
section,details{{background:white;border:1px solid #ced8dd;border-radius:8px;padding:16px;margin:12px 0}}p{{line-height:1.5}}
.scroll{{overflow:auto;margin:12px 0;max-height:450px}}table{{width:100%;border-collapse:collapse}}caption{{text-align:left;font-weight:bold;padding:.5rem}}
th,td{{text-align:left;padding:.55rem;white-space:nowrap;border-bottom:1px solid #dce5e8}}th{{background:#e8f2f2;position:sticky;top:0}}</style>
<nav><a href="summary.html">Capacity report</a> · <a href="peak-jobs.html">Jobs in peak window</a></nav>
<h1>Job/STC Suites</h1><p><strong>{safe(report['cpc'])}</strong> · {safe(', '.join(report['lpars']))}</p>
<p>Four-hour site-local window {safe(report['window_start_local'])} to {safe(report['window_end_exclusive_local'])} exclusive.
The last included hour starts {safe(report['endpoint_local'])}.</p>
<p>{safe(report['basis'])} A zero comes from a recorded counter. A dash means unavailable, including an empty bucket.
Known CPT or CPS may be a subtotal. Combined Suite seconds require usable timers for all attributed fragments and some qualified evidence for every declared run.
Even a fully observed Suite does not establish continuous SMF collection or complete lifetime CPU for its members.</p>
<p>{download(REPORT+'.csv','text/csv',csv,'Download Suite and coverage CSV')} ·
{download(REPORT+'.json','application/json',structured,'Download report JSON')} ·
{download(INPUT,'application/json',selection,'Download selection JSON')}</p>
<section><h2>Measured Suite workload</h2>{suite_table}</section>{''.join(sections)}
<section><h2>LPAR residual and measurement coverage</h2><p>The captured CPT/CPS subtotal is partitioned into assigned and residual fragments before display rounding.
The residual consists of identified jobs outside every Suite, unidentified runs, and records withheld from assignment when timing or writer evidence is unverified.
When writer or clock evidence is missing or contradictory, the affected LPAR-hour stays in the unverified residual.
Unmapped intervals are separate. The difference against all LPAR activity cannot be calculated from these SMF 30 timers.</p>
<p>{quality['mapped_interval_rows']} mapped intervals · {quality['exact_duplicate_rows']} exact repeats ignored · {quality['prorated_rows']} intervals apportioned by elapsed time · {quality['other_cpc_or_lpar_rows']} mapped records outside the selected CPC/LPARs ignored.</p>
{lpars}<details><summary>Inspect coverage and residual by hour</summary>{hours}</details>
<details><summary>Inspect identified residual runs</summary>{remaining_runs}</details>{outside}</section></html>'''
