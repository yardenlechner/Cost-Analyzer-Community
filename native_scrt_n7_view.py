"""Portable usage/rate comparison and exact evidence downloads."""
from base64 import b64encode
from html import escape

from native_scrt_n7 import TITLE
from tfp_production_plan_view import STYLE, table

MATCH = {"matched":"Same complete hour", "native_report_gap":"Native gap", "outside_modeled_window":"Outside modeled window",
         "no_complete_dispatch":"No complete dispatch"}


def link(name, data, label, kind="text/csv"):
    return f'<a download="{name}" href="data:{kind};base64,{b64encode(data).decode("ascii")}">{label}</a>'


def render(report, summary, hourly, structured, scope):
    source = report["source"]
    period, utc, m5 = (source[field] for field in ("model_period", "model_period_utc", "m5_cpc"))
    h4, h6 = (source["coverage"][section]["reported_total"] for section in ("H4", "H6"))
    def e(value):
        return escape(str(value)) if value is not None else "Not reported"
    volume = table("Total consumption compared with the known SMF hours",
        ("Member", "N7 total (MSU)", "Known SMF total (MSU)", "Complete / modeled hours",
         "Difference for complete M5 span (MSU)", "N7 record"),
        ((not r["total_comparable"], (r["member"], r["native_total_msu"], r["known_consumed_msu"],
            f"{r['complete_hours']} / {r['modeled_hours']}", r["same_span_minus_native_msu"], r["native_record"]))
         for r in report["rows"]), numeric=(1,2,4,5))
    peak = table("Peak hourly rate and rate at the first printed hour",
        ("Member", "N7 peak (MSU/h)", "First printed time (local)", "Matched SMF time (UTC)", "SMF rate at printed time (MSU/h)",
         "SMF minus N7 (MSU/h)", "Observed SMF peak (MSU/h)", "Observed SMF peak time(s) (local)", "Match"),
        ((r["native_peak_match"] != "matched", (r["member"], r["native_peak_msu_per_hour"], r["native_first_printed"],
          r["matched_smf_hour_utc"], r["estimated_at_native_peak_msu_per_hour"], r["at_native_peak_minus_native_msu_per_hour"],
          r["observed_peak_msu_per_hour"], ", ".join(t["local"] for t in r["observed_peak_times"]) or None,
          MATCH[r["native_peak_match"]])) for r in report["rows"]), numeric=(1,4,5,6))
    gap_rows = [(False, (section, row["member"], row["start_local"], row["end_local_exclusive"], row["missing_hours"]))
                for section, block in source["coverage"].items() for row in block["gaps"]]
    gaps = table("Native gap details", ("Section", "Member", "First missing local hour", "Resolved local time (exclusive)",
                                        "Missing hours"), gap_rows, numeric=(4,)) if gap_rows else ""
    omitted = ", ".join(name for name, entry in source["m5_lpars"].items() if entry["sysid"] is None) or "None listed"
    links = " · ".join((link("native-scrt-n7.csv", summary, "Download comparison CSV"),
        link("native-scrt-n7-hours.csv", hourly, "Download hourly evidence CSV"),
        link("native-scrt-n7.json", structured, "Download structured audit", "application/json"),
        link("native-scrt-n7-scope.json", scope, "Download original scope JSON", "application/json")))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>Selected CPC {e(report["cpc"])} · B5 machine {e(source["machine_serial"])} / {e(source["machine_type_model"])}
· {e(source["format"])}.</p>
<p>C5 reporting period {e(source["report_period"])}. M5 CPC input span {e(m5["start_local"])} to {e(m5["end_local_exclusive"])} exclusive.
Modeled local span {e(period["start_local"])} to {e(period["end_local_exclusive"])} exclusive.
Declared UTC span {e(utc["start"])} to {e(utc["end_exclusive"])} exclusive.
Recorded RMF site offset in seconds {e(source["recorded_offset_seconds"])}.</p>
<p>Reported missing hours · H4 LPAR {e(h4)} · H6 CPC {e(h6)}.
M5 LPARs without input (not treated as zero) · {e(omitted)}.</p>
<p>{e(report["basis"])}</p>
<p>Dispatch amounts are estimates, not rolling LAC, product usage, or billing. A dash means unavailable, not zero.
Volume differences are withheld unless every modeled hour is known, the window exactly covers that member's M5 span,
and no reported native gap conflicts. Peak-rate differences use only the same complete hour. Observed SMF peak times can
tie and need not be a native peak. N7 does not list its other tie times.</p>
{volume}
{peak}
<p>Differences are SMF minus N7. Estimated display values are rounded to nine decimal places; the downloads also include
their exact fractions. Display precision is not an IBM rounding rule or a tolerance.</p>
{gaps}
<p>{links}.</p>
</html>"""
