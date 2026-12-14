"""Portable removal report with exact evidence and bound request downloads."""
from lpar_migration_view import download, members, table, value


def scope_label(product):
    return f"Product · {product}" if product is not None else "CPC total"


def render(report, replay, csv, structured, *, back=True):
    rule = report["removal"]
    source = rule["source"]
    back_link = '<p><a href="summary.html">Capacity report</a></p>' if back else ""
    roster = table("Affected CPC roster", ("Before cutoff", "At and after cutoff"),
                   [[members(report["baseline_roster"]), members(report["modeled_roster_after_effective"])]])
    totals = table("Removed work coverage (million SU)",
                   ("Fully quantified hours", "Expected hours", "Known removed subtotal", "Complete removed amount"),
                   [[report[key] for key in ("complete_removal_hours", "expected_removal_hours",
                                             "known_removed_million_su", "total_removed_million_su")]], identifier="removal-totals")
    fields = ("selected_source_million_su", "known_removed_million_su", "removed_million_su",
              "retained_million_su", "baseline_cpc_million_su", "modeled_cpc_million_su", "baseline_less_modeled_million_su")
    hours = table("Hourly accounting (million SU)",
                  ("Hour start (UTC)", "Phase", "Selected evidence", "Retained evidence", "Selected captured", "Known removed",
                   "Complete removed", "Retained captured", "CPC observed", "CPC modeled", "Baseline less modeled"),
                  ([row["hour_utc"],row["phase"].replace("_"," "),row["selected_source_status"].replace("_"," "),
                    row["retained_status"].replace("_"," "),*(row[key] for key in fields)] for row in report["hours"]),
                  identifier="removal-hours")
    peaks = table("Observed four-hour peaks (million SU/hour)",
                  ("Scope", "Baseline", "Modeled", "Baseline comparable windows", "Modeled comparable windows"),
                  ([scope_label(row["product"]),
                    *((row[f"{side}_observed_peak"] or {}).get("msu_per_hour") for side in ("baseline","modeled")),
                    *(f'{row[f"{side}_rankable_windows"]} / {row["expected_windows"]}' for side in ("baseline","modeled"))]
                   for row in report["comparisons"]), identifier="removal-peaks")
    windows = []
    for scope in report["comparisons"]:
        peak_times = []
        for side in ("baseline", "modeled"):
            peak = scope[f"{side}_observed_peak"]
            stamps = "None observed" if peak is None else ", ".join(peak["end_exclusive_utc"]) or "No active window"
            peak_times.append(f'<p>{side.capitalize()} peak end(s), UTC exclusive — {value(stamps)}.</p>')
        detail = table("Four-hour windows",
                       ("End (UTC, exclusive)", "Baseline usage month", "Modeled usage month", "Baseline endpoint LPARs",
                        "Modeled endpoint LPARs", "Modeled contributors in window", "Earlier selected activity",
                        "Baseline million SU/hour", "Modeled million SU/hour"),
                       ([row["end_exclusive_utc"],row["baseline_usage_month"],row["modeled_usage_month"],
                         members(row["baseline_members"]),members(row["modeled_endpoint_members"]),
                         members(row["modeled_contributors_in_window"]),row["selected_history_status"].replace("_"," "),
                         row["baseline_msu_per_hour"],row["modeled_msu_per_hour"]] for row in scope["windows"]))
        windows.append(f'<details><summary>{value(scope_label(scope["product"]))}</summary>{"".join(peak_times)}{detail}</details>')
    captured = table("Observed LPAR evidence (million SU)", ("Hour start (UTC)", "LPAR", "Evidence", "Complete", "Known subtotal"),
                     ([hour["hour_utc"], row["lpar"], row["status"].replace("_", " "),row["measured_million_su"],row["known_million_su"]]
                      for hour in report["hours"] for row in hour["captured_members"]))
    workloads = table("Selected LPAR workload evidence (million SU)",
                      ("Hour start (UTC)", "Writer SID", "Sysplex", "Policy", "Workload", "Evidence", "Known subtotal"),
                      ([hour["hour_utc"],(hour["selected_writer"] or {}).get("sid"),row["sysplex"],row["policy"],
                        row["workload"],row["amount_status"].replace("_"," "),row["known_million_su"]]
                       for hour in report["hours"] for row in hour["selected_workloads"]))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LPAR removal plan</title>
<style>
body{{font:16px system-ui;color:#163746;max-width:1280px;margin:2rem auto;padding:0 1rem}}
p{{line-height:1.52;max-width:95ch}} a{{color:#08707a}} .scroll{{overflow:auto;margin-bottom:1rem}}
td,th{{padding:.5rem;text-align:left;border-bottom:1px solid #ccd9de}} table{{width:100%;border-collapse:collapse}}
thead{{background:#edf4f6}}caption{{text-align:left;font-weight:bold;padding:.45rem 0}} summary{{cursor:pointer;margin:.5rem 0}}
</style>
{back_link}
<h1>LPAR removal plan</h1>
<p><strong>{value(source["cpc"])} / {value(source["lpar"])}.</strong>
Effective {value(rule["effective_hour_utc"])}. The observed baseline and original model are unchanged.</p>
<p>Modeled horizon {value(report["start_utc"])} to {value(report["end_exclusive_utc"])} exclusive.
{value(report["basis"])}</p>
{roster}
{totals}
<p>A dash is unavailable, not zero. The removed subtotal may be only part of the captured profile. A missing
selected source hour can make the removed amount unknown even if the retained roster is fully measured.
An empty roster after the cutoff is a modeled absence, not a measured zero on the original system.</p>
{hours}
{peaks}
<p>Observed peaks use comparable windows only and may not be verified horizon maxima. {value(report["product_basis"])}</p>
<h2>Window evidence by scope</h2>{"".join(windows)}
<details><summary>Observed LPAR and WLM evidence</summary>{captured}{workloads}</details>
<p>{download("lpar-removal.csv",csv,"text/csv","Download hourly removal CSV")} ·
{download("lpar-removal-input.json",replay,"application/json","Download bound replay input")} ·
{download("lpar-removal.json",structured,"application/json","Download complete evaluation")}</p>
</html>"""
