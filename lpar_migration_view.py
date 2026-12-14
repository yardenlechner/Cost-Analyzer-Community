"""Portable evaluation and downloads for a whole-LPAR planner."""
from base64 import b64encode
from html import escape

from lpar_migration import CEILING


def value(item):
    return "—" if item is None else escape(str(item))


def members(names):
    if names is None:
        return "Unknown activity or clock"
    return ", ".join(names) or "No eligible LPARs"


def table(caption, headings, rows, *, identifier=""):
    ident = f' id="{identifier}"' if identifier else ""
    cols = "".join(f'<th scope="col">{escape(name)}</th>' for name in headings)
    body = "".join("<tr>" + "".join(f"<td>{value(item)}</td>" for item in row) + "</tr>" for row in rows)
    return (f'<div class="scroll"><table{ident}><caption>{escape(caption)}</caption>'
            f'<thead><tr>{cols}</tr></thead><tbody>{body}</tbody></table></div>')


def download(name, data, mime, label):
    return (f'<a download="{name}" href="data:{mime};charset=utf-8;base64,{b64encode(data).decode("ascii")}">'
            f'{label}</a>')


def render(report, replay, csv):
    move = report["move"]
    lpar, source, destination = move["source"]["lpar"], move["source"]["cpc"], move["destination_cpc"]
    products = report["licensing"]["destination_products"]
    applied = " · ".join(products) if products else "None explicitly declared"
    known = report["known_moved_million_su"]
    demand = table("Known post-move demand (million SU)", ("Demand", "Admitted", "Unplaced", "Unresolved"),
                   [[known[key] for key in ("known_demand","admitted","unplaced","unresolved")]], identifier="migration-totals")
    hours = report["hours"]
    column_keys = ("known_source_million_su","destination_residents_million_su","destination_headroom_million_su",
                   "admitted_million_su","unplaced_million_su","known_unresolved_million_su",
                   "affected_cpcs_baseline_million_su","affected_cpcs_modeled_million_su","affected_cpcs_residual_million_su")
    hourly = table("Admission and accounting by hour (million SU)",
                   ("UTC hour start","Placement","Known source","Destination residents","Headroom",
                    "Admitted","Unplaced","Known unresolved","Before both CPCs","After both CPCs","Balance residual"),
                   ([row["hour_utc"], " · ".join(tag.replace("_"," ") for tag in row["placement_status"]), *
                     (row[key] for key in column_keys)] for row in hours), identifier="migration-hours")

    def peak(row, side):
        peak = row[f"{side}_observed_peak"]
        return peak["msu_per_hour"] if peak is not None else None

    comparisons = table("Observed four-hour maxima (million SU/hour)",
                        ("CPC", "Scope", "Baseline", "Modeled", "Baseline comparable", "Modeled comparable"),
                        ([row["cpc"],row["product"] or "CPC total",peak(row,"baseline"),peak(row,"modeled"),
                          f'{row["baseline_rankable_windows"]} / {row["expected_windows"]}',
                          f'{row["modeled_rankable_windows"]} / {row["expected_windows"]}']
                         for row in report["comparisons"]), identifier="migration-peaks")
    windows = []
    for summary in report["comparisons"]:
        label = summary["cpc"] + " · " + (summary["product"] or "CPC total")
        rows = table("Four-hour windows", ("UTC end (exclusive)","Endpoint usage month","Baseline LPARs","Modeled endpoint LPARs",
                     "Modeled window contributors","Baseline million SU/hour","Modeled million SU/hour"),
                     ([row["end_exclusive_utc"],row["endpoint_usage_month"],members(row["baseline_members"]),members(row["modeled_members"]),
                      members(row["modeled_contributors_in_window"]),row["baseline_msu_per_hour"],row["modeled_msu_per_hour"]] for row in summary["windows"]))
        ties = []
        for side in ("baseline", "modeled"):
            observed = summary[f"{side}_observed_peak"]
            stamps = ("Not observed" if observed is None else
                      ", ".join(observed["end_exclusive_utc"]) or "No active window")
            ties.append(f'<p>{side.capitalize()} peak UTC end(s), exclusive — {escape(stamps)}.</p>')
        windows.append(f'<details><summary>{escape(label)}</summary>{"".join(ties)}{rows}</details>')
    audit = table("Captured LPAR evidence", ("UTC hour start","Original CPC","LPAR","Status","Known million SU",
                  "Measured total million SU","Writer SID","Observed workloads (million SU)"),
                  ([hour["hour_utc"], member["cpc"], member["lpar"], member["status"].replace("_"," "),
                    member["known_million_su"],member["measured_million_su"],
                    member["writer"]["sid"] if member["writer"] else None,
                    " · ".join(f'{row["sysplex"]}/{row["policy"]}/{row["workload"]} = '
                               f'{row["million_su"] if row["million_su"] is not None else "unknown"}'
                               for row in member["workloads"]) or None]
                   for hour in hours for member in hour["captured_members"]))
    roster = table("LPAR placement", ("CPC", "Before", "At and after the move"),
                   ([cpc, members(before), members(report["modeled_rosters_after_effective"][cpc])]
                    for cpc,before in report["baseline_rosters"].items()))
    outcome = ("Placement evidence is incomplete. Known unresolved amounts are not zero demand." if
               not report["placement_evidence_complete"] else "All captured moved demand was admitted." if
               report["all_moved_demand_admitted"] else "Some captured moved demand does not fit the destination ceiling.")
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LPAR migration plan</title>
<style>body{{font:16px system-ui;color:#163746;max-width:1280px;margin:2rem auto;padding:0 1rem}}
p{{line-height:1.52;max-width:95ch}} a{{color:#08707a}} .scroll{{overflow:auto;margin-bottom:1rem}}
td,th{{padding:.5rem;text-align:left;border-bottom:1px solid #ccd9de}} table{{width:100%;border-collapse:collapse}}
thead{{background:#edf4f6}}caption{{text-align:left;font-weight:bold;padding:.45rem 0}} summary{{cursor:pointer;margin:.5rem 0}}
</style>
<p><a href="summary.html">Capacity report</a></p>
<h1>LPAR migration plan</h1>
<p><strong>{value(source)} / {value(lpar)} → {value(destination)}.</strong> Effective {value(move['effective_hour_utc'])}.
Modeled horizon {value(report['start_utc'])} to {value(report['end_exclusive_utc'])} exclusive.</p>
<p>{value(report['basis'])}</p>
{roster}
<p>Explicit destination product membership for {value(lpar)} — {value(applied)}.</p>
<p>Destination ceiling — <strong>{value(report['placement'][CEILING])} million SU per hour.</strong>
{value(report['physical_limit'])}</p>
<p id="migration-outcome" role="status">{outcome}</p>
{demand}
<p>Only known subtotals are shown. A dash is unavailable, not zero. Unplaced is known demand that does not fit the
modeled headroom. Unresolved is known demand that cannot be evaluated because the source or resident evidence is incomplete.</p>
{hourly}
<p>The balance residual subtracts modeled work and known unplaced demand from the combined original amount where
that comparison is complete. Neither an hourly cap nor a zero arithmetic residual verifies physical scheduling.</p>
{comparisons}
<p>The observed maxima are limited to comparable windows shown in the coverage columns. Known zero can rank,
but the highest available window is not a verified peak when another window is unknown. {value(report['product_basis'])}</p>
<h2>Window evidence by CPC and product</h2>
{"".join(windows)}
<details><summary>Captured LPAR and workload evidence</summary>{audit}</details>
<p>{download("lpar-migration.csv",csv,"text/csv","Download hourly placement CSV")} ·
{download("lpar-migration-input.json",replay,"application/json","Download bound replay input")}</p>
<p>The report archive also includes the complete structured evaluation in <code>lpar-migration.json</code>.</p>
</html>"""
