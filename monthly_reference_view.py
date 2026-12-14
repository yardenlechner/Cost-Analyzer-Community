"""Offline, MSU-only rendering for normalized hourly reconciliation."""
from html import escape

BASIS = {
    "raw_product_r4ha": "Ordinary raw product R4HA (hourly mean LAC)",
    "exclude89_product_r4ha": "Product R4HA with modeled EXCLUDE89",
}
STATUS = {
    "value_match": "MSU match",
    "value_mismatch": "Different MSU",
    "excluded_match": "Both excluded",
    "membership_mismatch": "Different eligible LPARs",
    "state_mismatch": "Different coverage states",
    "unresolved_coverage": "Unresolved coverage",
    "missing_reference": "Reference row missing",
    "extra_reference": "Reference hour outside declared comparison range",
    "extra_workbench": "Workbench evidence outside sample",
}
CELL = {
    "measured": "Measured",
    "excluded": "Excluded",
    "unknown": "Unknown",
    "missing": "Missing evidence",
    "missing_capacity": "Missing capacity",
    "unknown_activity": "Unknown activity",
    "outside_model": "Outside modeled hours",
    "absent": "Not supplied",
}


def esc(text):
    return escape(str(text))


def table(headers, rows, row_classes=None):
    headings = "".join(f'<th scope="col">{esc(value)}</th>' for value in headers)
    body = []
    for i, row in enumerate(rows):
        css = f' class="{row_classes[i]}"' if row_classes and row_classes[i] else ""
        body.append("<tr" + css + ">" + "".join(
            f"<td>{esc(value) if value is not None else '—'}</td>" for value in row) + "</tr>")
    return '<div class="scroll"><table><thead><tr>' + headings + '</tr></thead><tbody>' + "".join(body) + '</tbody></table></div>'


def stamp(value):
    return value.replace("T", " ")


def rank(value):
    if value is None:
        return "No distinct level"
    return f"{value[0]} MSU · " + ", ".join(map(stamp, value[1]))


def contributors(cell):
    if cell["lpars"] is None:
        return None
    return ", ".join(cell["lpars"]) or "None active"


def render(report, *, back=False):
    scope, coverage, prov, counts = (report[key] for key in ("scope", "coverage", "provenance", "counts"))
    period_name = {"calendar": "Calendar month", "bmc": "BMC/SCRT usage period"}[scope["usage_period"]]
    full = coverage["kind"] == "full_period"
    display_assessment = {
        "match": "matches",
        "differences": "has differences",
        "no_measured_hours": "has no measured hours to compare",
        "not_verifiable": "could not be verified",
    }
    prefix = "Full-period scope" if full else "Sample"
    outcome = report["assessment"].removeprefix(coverage["kind"] + "_")
    links = '<a href="summary.html">Capacity report</a> · See monthly-reference.json in the report archive.' if back else ""
    content = [
        links, '<h1>Monthly reference reconciliation</h1>',
        f'<p class="callout"><strong>{prefix} {display_assessment[outcome]}.</strong> '
        + ("This is a check against the supplied reference, not independent authentication of its source."
           if full else "Sample agreement does not verify a monthly peak or billing.") + '</p>',
        f'<p>{esc(scope["usage_month"])} · {esc(scope["cpc"])} · {esc(scope["product"])} · {period_name} (site local)<br>'
        f'Usage period {stamp(scope["period_start"])} inclusive to {stamp(scope["period_end_exclusive"])} exclusive.<br>'
        f'Compared range {stamp(coverage["start_local"])} inclusive to {stamp(coverage["end_local_exclusive"])} exclusive.<br>'
        f'{esc(BASIS[scope["basis"]])}. LPAR roster {esc(", ".join(scope["lpar_roster"]))}.</p>',
        f'<p><strong>Supplied reference source</strong> {esc(prov["source"])}<br>'
        f'<strong>Supplied alignment</strong> {esc(prov["alignment"])}<br>'
        f'<strong>Reference SHA-256</strong> <code>{esc(report["reference_sha256"])}</code></p>',
        f'<h2>Coverage</h2><p>{counts["expected"]} expected hours in the comparison range of '
        f'{counts["month_expected"]} hours in the usage period. {counts["outside_comparison_range"]} period hours outside '
        f'the comparison range. {counts["compared_values"]} comparable MSU pairs. '
        f'{counts["differences"]} differences detected.</p>',
        table(["Side", "Measured", "Excluded", "Missing / not supplied", "Unknown activity or scope", "Outside model", "Outside comparison range"],
              [(name.title(), counts[name].get("measured", 0), counts[name].get("excluded", 0),
                sum(counts[name].get(key, 0) for key in ("missing", "missing_capacity", "absent")),
                sum(counts[name].get(key, 0) for key in ("unknown", "unknown_activity")),
                counts[name].get("outside_model", 0) if name == "workbench" else None,
                counts["extra_" + name]) for name in ("workbench", "reference")]),
        '<h2>Distinct peak levels and tied hours</h2>',
    ]
    if report["peaks"] is None:
        content.append("<p>Peaks withheld. The range needs compatible resolved states and eligible LPAR membership at every hour, and at least one measured pair.</p>")
    else:
        content.append(f"<p>Ranks apply only to the {'full period' if full else 'declared sample'}.</p>")
        content.append(table(["Level", "Workbench", "Reference", "Value and hour set"], [
            ("First" if row["level"] == 1 else "Second", rank(row["workbench"]), rank(row["reference"]),
             "Match" if row["match"] else "Different") for row in report["peaks"]]))
    content.append("<h2>Hourly reconciliation</h2><p>Delta is Workbench minus reference. A dash is an unavailable value, not a zero.</p>")
    entries, classes = [], []
    for row in report["hours"]:
        left, right = row["workbench"], row["reference"]
        entries.append([stamp(row["hour"]), CELL[left["state"]], left["msu"], contributors(left),
                        CELL[right["state"]], right["msu"], contributors(right), row["delta_msu"], STATUS[row["status"]]])
        classes.append("finding" if row["status"] in {"value_mismatch", "state_mismatch", "membership_mismatch", "extra_reference"} else "")
    content.append(table(["Site-local hour start", "Workbench state", "Workbench MSU", "Workbench eligible LPARs",
                          "Reference state", "Reference MSU", "Reference eligible LPARs", "Delta MSU", "Outcome"],
                         entries, classes))
    return ("<!doctype html><html lang=en><meta charset=utf-8>"
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            "<title>Monthly reference reconciliation · Cost Analyzer</title>"
            "<style>body{font:16px system-ui;color:#173444;max-width:1200px;margin:2rem auto;padding:0 1rem}"
            "a{color:#006669}.callout{background:#eaf4f4;border-left:4px solid #006669;padding:1rem}"
            ".scroll{overflow:auto;max-height:34rem}table{border-collapse:collapse;width:100%;font-size:.9rem}"
            "th,td{border-bottom:1px solid #c9d5da;text-align:left;padding:.55rem}"
            "th{position:sticky;top:0;background:#eaf0f2}.finding{background:#fff1d8}code{overflow-wrap:anywhere}</style>"
            "<main>" + "".join(content) + "</main></html>")
