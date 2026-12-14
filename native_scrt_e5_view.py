"""Portable E5 comparison and source-control downloads."""
from base64 import b64encode
from html import escape

from native_scrt_e5 import TITLE
from tfp_production_plan_view import STYLE, table

STATUS = {"compared_sample":"Compared model sample", "unmapped":"No site mapping", "not_printed":"Not printed in MLC E5",
          "no_tool_msu":"Tool MSUs not printed", "partial_m5_span":"Model does not cover the M5 span",
          "native_report_gap":"Native gap in sample", "incomplete_modeled_evidence":"Incomplete modeled evidence",
          "no_eligible_peak":"No modeled eligible peak", "ipla_not_compared":"IPLA, not compared"}
ACTIVITY = {"observed":"Observed","fully_excluded":"Fully excluded","known_inactive":"Known inactive",
            "partial":"Partial","unavailable":"Unavailable"}
MAPPING = {"registration89":"Exact SMF 89 model ID", "no89":"Site NO89", "site_activity":"Site activity"}


def link(name, data, label, kind):
    return f'<a download="{name}" href="data:{kind};base64,{b64encode(data).decode("ascii")}">{label}</a>'


def render(report, csv, structured, scope):
    source = report["source"]
    m5, local, utc = (source[field] for field in ("m5_cpc", "model_period", "model_period_utc"))
    mlc = [r for r in report["rows"] if r["section"] == "MLC"]
    ipla = [r for r in report["rows"] if r["section"] == "IPLA"]
    def e(value):
        return escape(str(value)) if value is not None else "Not reported"
    comparison = table("MLC product peak comparison",
        ("Native product ID", "Native name", "Tool MSUs", "Modeled product", "Raw MSU peak", "Modeled eligible peak (MSU)",
         "Eligible minus tool (MSU)", "Scope status"),
        ((r["comparison_status"]!="compared_sample", (r["native_product_id"], r["native_product_name"], r["native_tool_msu"],
            r["modeled_product"], r["raw_peak_msu"], r["eligible_peak_msu"], r["eligible_minus_tool_msu"],
            STATUS[r["comparison_status"]])) for r in mlc), numeric=(2,4,5,6)) if mlc else "<p>No MLC rows or mapped MLC IDs.</p>"
    owners = table("Printed MLC customer fields (separate from Tool MSUs)",
        ("Native product ID", "Customer MSUs", "Customer Comments", "Source record"),
        ((False, (r["native_product_id"], r["customer_msu"], r["customer_comments"], r["native_record"]))
         for r in mlc if r["native_record"] is not None), numeric=(1,3)) if any(r["native_record"] for r in mlc) else ""
    modeled = table("Modeled evidence for mapped MLC products",
        ("Modeled product", "Binding", "Activity", "Known raw / modeled hours", "Eligible hours",
         "Missing capacity / clock / activity", "Full / partial exclusion hours", "Eligible peak hour(s), site local"),
        ((r["modeled_activity"] in ("partial","unavailable"), (r["modeled_product"], MAPPING[r["activity_basis"]],
           ACTIVITY[r["modeled_activity"]], f"{r['known_raw_hours']} / {report['modeled_hours']}", r["eligible_hours"],
           f"{r['missing_capacity_hours']} / {r['missing_clock_hours']} / {r['unknown_activity_hours']}",
           f"{r['fully_excluded_hours']} / {r['partly_excluded_hours']}", ", ".join(r["eligible_peak_times_local"]) or None))
         for r in mlc if r["modeled_product"] is not None), numeric=(4,)) if any(r["modeled_product"] for r in mlc) else ""
    other = table("IPLA rows (not MLC and not compared)",
        ("Native product ID", "Native name", "Tool MSUs", "Customer MSUs", "Customer Comments", "Source record"),
        ((False, (r["native_product_id"], r["native_product_name"], r["native_tool_msu"], r["customer_msu"],
            r["customer_comments"], r["native_record"])) for r in ipla), numeric=(2,3,5)) if ipla else (
        "<p>No IPLA rows printed.</p>" if report["ipla_header_present"] else "<p>No IPLA section reported.</p>")
    h4,h6 = (source["coverage"][key]["reported_total"] for key in ("H4","H6"))
    omitted = ", ".join(name for name, item in source["m5_lpars"].items() if item["sysid"] is None) or "None listed"
    links = " · ".join((link("native-scrt-e5.csv",csv,"Download comparison CSV","text/csv"),
        link("native-scrt-e5.json",structured,"Download structured audit","application/json"),
        link("native-scrt-e5-scope.json",scope,"Download original scope JSON","application/json")))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>Selected CPC {e(report["cpc"])} · B5 machine {e(source["machine_serial"])} / {e(source["machine_type_model"])}
· {e(source["format"])}.</p>
<p>C5 reporting period {e(source["report_period"])}. M5 CPC input span {e(m5["start_local"])} to {e(m5["end_local_exclusive"])} exclusive.
Modeled local window {e(local["start_local"])} to {e(local["end_local_exclusive"])} exclusive.
Modeled UTC window {e(utc["start"])} to {e(utc["end_exclusive"])} exclusive. Recorded offset in seconds {e(source["recorded_offset_seconds"])}.</p>
<p>Reported missing hours · H4 LPAR {e(h4)} · H6 CPC {e(h6)}.
M5 LPARs with no input (not treated as zero) · {e(omitted)}.</p>
<p>{e(report["basis"])}</p>
{comparison}
<p>A dash means missing, unprinted, or not applicable, not zero. A difference requires complete modeled evidence across
the M5 span with no conflicting reported gap. The modeled eligible peak times are not times reported by E5.</p>
{owners}
{modeled}
{other}
<p>{links}.</p>
</html>"""
