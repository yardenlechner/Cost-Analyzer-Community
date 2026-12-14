"""Portable whole-LPAR clone report and attached evidence downloads."""
from lpar_migration_view import download, members, table, value


def render(report, replay, csv, structured):
    operation = report["clone"]
    source, target = operation["source"], operation["target"]
    products = ", ".join(report["licensing"]["target_products"]) or "None explicitly declared"
    horizons = table("Copy coverage (million SU)", ("Complete active hours", "Expected active hours", "Known copied subtotal",
                     "Complete additional work"), [[report["complete_clone_hours"], report["expected_clone_hours"],
                     report["known_additional_million_su"], report["additional_million_su"]]], identifier="clone-totals")
    roster = table("Planning roster", ("CPC", "Before", "At and after the effective hour"),
                   ([cpc, members(before), members(report["modeled_rosters_after_effective"][cpc])]
                    for cpc, before in report["baseline_rosters"].items()))
    fields = ("source_million_su", "source_modeled_million_su", "known_additional_million_su", "additional_million_su",
              "target_baseline_million_su", "target_modeled_million_su", "affected_cpcs_delta_million_su")
    hourly = table("Hourly accounting (million SU)",
                   ("Hour start (UTC)", "Source evidence", "Target resident evidence", "Source before", "Source after",
                    "Known copy", "Complete copy", "Target CPC before", "Target CPC after", "Affected CPCs delta"),
                   ([row["hour_utc"], row["source_status"].replace("_", " "), row["target_resident_status"],
                     *(row[key] for key in fields)] for row in report["hours"]), identifier="clone-hours")
    coverage = table("Observed four-hour peaks (million SU/hour)",
                     ("CPC", "Scope", "Baseline", "Modeled", "Baseline comparable windows", "Modeled comparable windows"),
                     ([row["cpc"], row["product"] or "CPC total",
                       *((row[f"{side}_observed_peak"] or {}).get("msu_per_hour") for side in ("baseline", "modeled")),
                       *(f'{row[f"{side}_rankable_windows"]} / {row["expected_windows"]}' for side in ("baseline", "modeled"))]
                      for row in report["comparisons"]), identifier="clone-peaks")
    windows = []
    for summary in report["comparisons"]:
        label = summary["cpc"] + " · " + (summary["product"] or "CPC total")
        rows = table("Four-hour windows", ("UTC end (exclusive)", "Endpoint usage month", "Baseline endpoint LPARs",
                    "Modeled endpoint LPARs", "Baseline million SU/hour", "Modeled million SU/hour"),
                     ([row["end_exclusive_utc"], row["endpoint_usage_month"], members(row["baseline_members"]),
                       members(row["modeled_members"]), row["baseline_msu_per_hour"], row["modeled_msu_per_hour"]]
                      for row in summary["windows"]))
        peaks = []
        for side in ("baseline", "modeled"):
            peak = summary[f"{side}_observed_peak"]
            ends = "None observed" if peak is None else ", ".join(peak["end_exclusive_utc"]) or "No active window"
            peaks.append(f'<p>{side.capitalize()} peak end(s), UTC exclusive — {value(ends)}.</p>')
        windows.append(f'<details><summary>{value(label)}</summary>{"".join(peaks)}{rows}</details>')
    audit = table("Source workload evidence (million SU)", ("Hour start (UTC)", "Writer SID", "Sysplex", "Policy",
                  "Workload", "Evidence", "Source", "Known source", "Clone", "Known clone"),
                  ([hour["hour_utc"], (hour["source_writer"] or {}).get("sid"), row["sysplex"], row["policy"],
                    row["workload"], row["status"].replace("_", " "), row["source_million_su"], row["known_source_million_su"],
                    row["clone_million_su"], row["known_clone_million_su"]]
                   for hour in report["hours"] for row in hour["source_workloads"]))
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LPAR clone plan</title>
<style>body{{font:16px system-ui;color:#163746;max-width:1280px;margin:2rem auto;padding:0 1rem}}
p{{line-height:1.52;max-width:95ch}} a{{color:#08707a}} .scroll{{overflow:auto;margin-bottom:1rem}}
td,th{{padding:.5rem;text-align:left;border-bottom:1px solid #ccd9de}} table{{width:100%;border-collapse:collapse}}
thead{{background:#edf4f6}}caption{{text-align:left;font-weight:bold;padding:.45rem 0}} summary{{cursor:pointer;margin:.5rem 0}}
</style>
<p><a href="summary.html">Capacity report</a></p>
<h1>LPAR clone plan</h1>
<p><strong>{value(source['cpc'])} / {value(source['lpar'])} → {value(target['cpc'])} / {value(target['lpar'])}.</strong>
Effective {value(operation['effective_hour_utc'])}. The original LPAR stays in place and its workload is unchanged.</p>
<p>Modeled horizon {value(report['start_utc'])} to {value(report['end_exclusive_utc'])} exclusive.
{value(report['basis'])}</p>
{roster}
<p>Explicit modeled product membership for {value(target['lpar'])} — {value(products)}.</p>
{horizons}
<p>A dash means unavailable, not zero. A known subtotal may cover only part of the copied profile. Before the
effective hour the new LPAR is absent and contributes zero. If resident evidence is incomplete, target totals may
be unavailable even when the copied workload is known. No captured result is changed.</p>
{hourly}
{coverage}
<p>The peaks use comparable windows only. They are not verified horizon maxima when coverage is incomplete.
{value(report['product_basis'])}</p>
<h2>Window evidence by CPC and product</h2>
{"".join(windows)}
<details><summary>Source workload evidence</summary>{audit}</details>
<p>{download("lpar-clone.csv", csv, "text/csv", "Download hourly clone CSV")} ·
{download("lpar-clone-input.json", replay, "application/json", "Download bound replay input")} ·
{download("lpar-clone.json", structured, "application/json", "Download complete evaluation")}</p>
</html>"""
