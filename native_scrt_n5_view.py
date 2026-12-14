"""Portable N5 side-by-side audit with the archive's exact CSV."""
from base64 import b64encode
from html import escape

from native_scrt_n5 import TITLE
from tfp_production_plan_view import STYLE, table

MATCH = {"matched": "Same complete hour", "native_report_gap": "Native gap",
         "no_complete_raw_hour": "No complete raw hour", "outside_modeled_window": "Outside modeled window",
         "not_printed": "Not printed"}


def render(report, download):
    source = report["source"]
    period = source["model_period"]
    m5 = source["m5_cpc"]
    h4, h6 = (source["coverage"][section]["reported_total"] for section in ("H4", "H6"))
    e = lambda value: escape(str(value)) if value is not None else "Not reported"
    rows = report["rows"]
    matches = table("Printed N5 and measured raw MSU at the same hour",
                    ("Member", "Rank", "N5 MSU", "N5 count", "First printed time (local)", "Raw MSU at printed time",
                     "Raw minus N5 (MSU)", "Match", "N5 record"),
                    ((row["match_status"] != "matched",
                      (row["member"], row["rank"], row["native_msu"], row["native_hour_count"], row["native_first_printed"],
                       row["raw_at_native_first_msu"], row["raw_minus_native_at_first_msu"], MATCH[row["match_status"]],
                       row["native_record"])) for row in rows), numeric=(1, 2, 3, 5, 6, 8))
    ranked = table("Independent raw ranking within the modeled window",
                   ("Member", "Raw rank", "Raw MSU", "Raw count", "First raw time (local)", "Complete / modeled hours"),
                   ((row["raw_rank_msu"] is None,
                     (row["member"], row["rank"], row["raw_rank_msu"], row["raw_rank_hour_count"],
                      row["raw_rank_first_local"], f"{row['raw_complete_hours']} / {row['modeled_hours']}")) for row in rows),
                   numeric=(1, 2, 3))
    gap_rows = [(False, (section, row["member"], row["start_local"], row["end_local_exclusive"], row["missing_hours"]))
                for section, block in source["coverage"].items() for row in block["gaps"]]
    gaps = table("Native gap details", ("Section", "Member", "First missing local hour", "Resolved local time (exclusive)",
                                        "Missing hours"), gap_rows, numeric=(4,)) if gap_rows else ""
    unobserved = ", ".join(name for name, entry in source["m5_lpars"].items() if entry["sysid"] is None) or "None listed"
    encoded = b64encode(download).decode("ascii")
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>Selected CPC {e(report["cpc"])} · B5 machine {e(source["machine_serial"])} / {e(source["machine_type_model"])}
· {e(source["format"])}.</p>
<p>C5 reporting period {e(source["report_period"])}. M5 CPC input span {e(m5["start_local"])} to {e(m5["end_local_exclusive"])} exclusive.
Modeled local window {e(period["start_local"])} to {e(period["end_local_exclusive"])} exclusive.
Recorded RMF offset in seconds {e(report["recorded_offset_seconds"])}. All displayed peak clock labels are site-local.</p>
<p>Reported missing hours · H4 LPAR {e(h4)} · H6 CPC {e(h6)}.
M5 LPARs without input (not treated as zero) · {e(unobserved)}.</p>
<p>{e(report["basis"])}</p>
{matches}
{ranked}
<p>A dash means unavailable or not printed, not zero. A raw ranking requires every modeled hour for the member.
A complete modeled window can still be a short sample of the native reporting month. The native report and RMF identify
the selected sources, not coverage outside the supplied inputs or IBM billing.</p>
{gaps}
<p><a download="native-scrt-n5.csv" href="data:text/csv;charset=utf-8;base64,{encoded}">Download exact CSV</a>.
The report archive also contains the source scope, raw tie times and gap evidence in <code>native-scrt-n5.json</code>.</p>
</html>"""
