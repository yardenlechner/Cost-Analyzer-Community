"""Portable evidence for a timed single-workload removal."""
from lpar_migration_view import download, table, value
from wlm_workload_removal import HOURLY, WINDOW


def _text(code):
    return code.replace("_", " ")


def render(report, replay, csv, structured, *, back=True):
    plan = report["removal"]
    source = plan["source"]
    title = "WLM workload removal plan"
    back_link = '<p><a href="summary.html">Capacity report</a></p>' if back else ""
    totals = table("Selected work at and after cutoff (million SU)",
                   ("Complete hours", "Expected hours", "Known removed subtotal", "Complete removed total"),
                   [[report[k] for k in ("complete_removal_hours", "expected_removal_hours",
                                         "known_removed_million_su", "total_removed_million_su")]], identifier="wlm-removal-totals")
    hours = table("Hourly workload accounting (million SU)",
                  ("Hour start (UTC)", "Phase", "Selected evidence", "Selected captured", "Removed", "Other workloads on LPAR",
                   "LPAR observed", "LPAR modeled", "CPC observed", "CPC modeled"),
                  ([row[HOURLY[0]], *(_text(row[k]) for k in HOURLY[1:3]), *(row[k] for k in HOURLY[3:])]
                   for row in report["hours"]), identifier="wlm-removal-hours")
    peaks = table("Observed four-hour maxima (million SU/hour)",
                  ("Scope", "Observed peak", "Observed coverage", "Observed peak UTC end(s), exclusive",
                   "Modeled peak", "Modeled coverage", "Modeled peak UTC end(s), exclusive"),
                  ([scope.upper(), *(v for side in ("baseline", "modeled")
                                    for v in (data[side]["peak_million_su_per_hour"],
                                              f'{data[side]["complete_windows"]} / {len(report["windows"])}',
                                              ", ".join(data[side]["peak_end_exclusive_utc"]) or None))]
                   for scope, data in report["peaks"].items()), identifier="wlm-removal-peaks")
    windows = table("Four-hour UTC windows (million SU/hour)",
                   ("Start", "End (exclusive)", "Hours before cutoff", "Hours at or after cutoff",
                    "Observed LPAR hours / 4", "Modeled LPAR hours / 4", "Observed CPC hours / 4", "Modeled CPC hours / 4",
                    "Observed LPAR average", "Modeled LPAR average", "Observed CPC average", "Modeled CPC average"),
                   ([row[k] for k in WINDOW] for row in report["windows"]), identifier="wlm-removal-windows")
    members = table("Observed and modeled LPAR coverage (million SU)",
                    ("Hour start (UTC)", "CPC", "LPAR", "Writer SID", "Capture status", "Paired intervals", "Observed", "Modeled"),
                    ([hour["hour_utc"], row["cpc"], row["lpar"], (row["writer"] or {}).get("sid"),
                      _text(row["capture_status"]), row["matched_intervals"], row["baseline_million_su"], row["modeled_million_su"]]
                     for hour in report["hours"] for row in hour["members"]), identifier="wlm-removal-members")
    workloads = table("Captured WLM workload and service-period detail (million SU)",
                     ("Hour start (UTC)", "CPC", "LPAR", "Sysplex", "Policy", "Workload", "Observed service periods",
                      "Capture status", "Plan action", "Observed", "Modeled"),
                     ([hour["hour_utc"], member["cpc"], member["lpar"], row["sysplex"], row["policy"], row["workload"],
                       ", ".join(f'{p["service_class"]}/{p["period"]}' for p in row["service_periods"]) or None,
                       _text(row["evidence"]), _text(row["modeled_status"]), row["baseline_million_su"], row["modeled_million_su"]]
                      for hour in report["hours"] for member in hour["members"] for row in member["workloads"]),
                     identifier="wlm-removal-workloads")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
body{{font:16px system-ui;color:#163746;max-width:1280px;margin:2rem auto;padding:0 1rem}}
p{{line-height:1.52;max-width:95ch}} a{{color:#08707a}} .scroll{{overflow:auto;margin-bottom:1rem}}
td,th{{padding:.5rem;text-align:left;border-bottom:1px solid #ccd9de}} table{{width:100%;border-collapse:collapse}}
thead{{background:#edf4f6}}caption{{text-align:left;font-weight:bold;padding:.45rem 0}} summary{{cursor:pointer;margin:.5rem 0}}
</style>
{back_link}
<h1>{title}</h1>
<p><strong>{value(source["cpc"])} / {value(source["lpar"])}</strong> ·
{value(source["sysplex"])} / {value(source["policy"])} / {value(source["workload"])}.
Removal begins at {value(plan["effective_hour_utc"])} (inclusive).</p>
<p>In the model, only this WLM workload on this LPAR is removed. The LPAR stays in place. Work on other LPARs,
other workloads on this LPAR, pre-cutoff activity, and the recorded baseline are unchanged. The plan uses
captured GP service from matched RMF service periods and their original writer rates. It does not change
the system, determine licensed MSU or product activity, or calculate charges.</p>
{totals}
<p>A dash means unavailable. A measured zero is different from the modeled absence of removed work.
Known removed work is a subtotal when any hour is missing. Retained work can still be measured if only
the removed workload has a service-period gap after the cutoff.</p>
{hours}
{peaks}
<p>Windows require four supported hours separately for each baseline and modeled scope. A window crossing
the cutoff includes earlier activity. An observed maximum is not a verified horizon maximum when any window is incomplete.</p>
{windows}
<details><summary>LPAR and WLM service-period evidence</summary>{members}{workloads}</details>
<p>{download("wlm-workload-removal.csv",csv,"text/csv","Download hourly and four-hour CSV")} ·
{download("wlm-workload-removal.json",structured,"application/json","Download complete evaluation")} ·
{download("wlm-workload-removal-input.json",replay,"application/json","Download bound replay input")}</p>
</html>"""
