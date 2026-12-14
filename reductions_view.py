"""Static, escaped audit for the supplied baseline reduction series."""
from collections import defaultdict
from html import escape


def table(headers, rows):
    def line(values, tag):
        cells = "".join(f"<{tag}>{escape(str(value) if value is not None else 'Missing')}</{tag}>"
                        for value in values)
        return f"<tr>{cells}</tr>"

    return ('<div class="scroll"><table><thead>' + line(headers, "th") + '</thead><tbody>'
            + "".join(line(row, "td") for row in rows) + '</tbody></table></div>')


def render(report):
    parts = ['''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Hourly reductions</title>
<style>
body{font:16px/1.5 system-ui;color:#19333e;max-width:1160px;margin:2rem auto;padding:1rem}
table{border-collapse:collapse;width:100%;font-size:.93rem;font-variant-numeric:tabular-nums}
td,th{padding:.45rem .65rem;text-align:left;border-bottom:1px solid #dbe3e6;vertical-align:top}
th{background:#edf4f5}.scroll{overflow:auto;margin:.7rem 0 1.5rem}
summary{cursor:pointer;padding:.6rem;color:#135e59;font-weight:600}
details{border-top:1px solid #ccd9db}details[open] summary{background:#e5f5ee}
td,summary{overflow-wrap:anywhere;white-space:pre-wrap}a{color:#135e59}
</style><a href="summary.html">Capacity report</a><h1>Hourly reductions</h1>''',
             "<p>" + escape(report["basis"]) + "</p>",
             "<h2>Site references</h2><p>Site approval is required. References are unverified. "
             "Confirm authorization, disjoint populations and contractual eligibility with the site. "
             "Validity uses the model’s local clock and excludes the end hour.</p>"]
    rules = report["component_evidence"]
    parts.append(table(["Component", "Source", "Population ID", "Valid from", "End exclusive", "Approval reference"],
                       ((name, *(rule.get(key, "Unattested") for key in
                                 ("source", "population_id", "valid_from", "end_exclusive", "approval_ref")))
                        for name, rule in rules.items())))
    parts.append("<h2>Observed peaks · R4HA MSU</h2>")
    parts.append(table(["CPC", "Scope", "Gross peak", "Adjusted peak", "Adjusted peak hours", "Adjusted coverage complete"],
                       ((r["cpc"], r["product"] or "Whole CPC", r["gross_observed_peak_msu"],
                         r["adjusted_observed_peak_msu"], "\n".join(r["adjusted_peak_hours"]) or None,
                         "Yes" if r["adjusted_coverage_complete"] else "No") for r in report["peaks"])))
    parts.append("<h2>Trace by local hour · R4HA MSU</h2><p>For each scope, match the contributing LPARs "
                 "and selected components to the supplied amounts below. Zero is explicit. A missing required "
                 "amount withholds the adjustment. A dash means unavailable.</p>")
    scopes = defaultdict(list)
    for row in report["hours"]:
        scopes[row["cpc"], row["hour"]].append(row)
    amounts = defaultdict(list)
    for row in report["lpar_hours"]:
        amounts[row["cpc"], row["hour"]].append(row)
    for cpc, hour in sorted(scopes):
        parts.append(f"<details><summary>{escape(cpc)} · {escape(hour)}</summary>")
        parts.append(table(["Scope", "Contributing LPARs", "Selected components", "Gross", "Reduction", "Adjusted", "Status"],
                           ((r["product"] or "Whole CPC",
                             "—" if r["contributing_lpars"] is None else "\n".join(r["contributing_lpars"]) or "None",
                             "\n".join(r["applied_components"]) or "None",
                             *(r[key] if r[key] is not None else "—" for key in ("gross_msu","reduction_msu","adjusted_msu")),
                             r["adjusted_status"].replace("_"," ")) for r in scopes[cpc, hour])))
        parts.append(table(["LPAR", "Gross", "Component", "Supplied amount", "Population ID", "Source", "Approval reference"],
                           ((r["lpar"], r["gross_msu"], name, value, rules[name].get("population_id", "Unattested"),
                             rules[name].get("source", "Unattested"), rules[name].get("approval_ref", "Unattested"))
                            for r in amounts[cpc, hour] for name, value in r["components"].items())))
        parts.append("</details>")
    return "".join(parts) + "</html>"
