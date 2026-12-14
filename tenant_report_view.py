"""Render independent tenant observations and an LPAR/class-scoped export."""
from html import escape
import json
from pathlib import Path

from tenant_report_classes import COUNT_FIELDS, CSV_FIELDS, VALUE_FIELDS

LABELS = {
    "eligible": "Eligible product LPAR/hour",
    "outside_local_period": "Outside the modeled local period",
    "incomplete_product_hour": "Product activity or capacity unavailable",
    "excluded_product_lpar": "Withheld by modeled EXCLUDE89",
    "inactive_product_lpar": "Product not active on this LPAR",
    "missing_local_hour": "No matched RMF 70-1/72-3 writer hour",
    "unaligned_local_hour": "UTC and local writer hours do not align",
    "ambiguous_local_hour": "More than one UTC hour for this local label",
    "conflicting_product_writer_clocks": "Eligible product LPAR clocks disagree",
    "ambiguous_writer_or_policy": "Ambiguous RMF writer or WLM policy",
    "ambiguous_service_definition": "Conflicting named WLM service definitions",
    "outside_scope": "Not evaluated",
    "no_tenant_observations": "No named tenant observations in this eligible window",
    "missing": "Missing tenant observations",
    "unavailable": "Unusable tenant observations",
    "partial": "Partial capture. Hour total unavailable",
    "measured": "Measured whole hour",
}
VIEW_FIELDS = (
    ("hour_local", "Site hour start"), ("lpar", "LPAR"), ("hour_utc", "Matched UTC hour"),
    ("scope_status", "Product scope"), ("policy", "WLM policy"), ("service_definition", "Service definition"),
    ("tenant_class", "Tenant report class"), ("observation_status", "Observation"),
    ("interval_coverage", "Measured / expected intervals"), ("gp_seconds", "Hour GP seconds"),
    ("million_su", "Hour million SU"), ("known_gp_seconds", "Observed GP seconds"),
    ("known_million_su", "Observed million SU"), ("issues", "Evidence issues"),
)


def cell(row, field):
    if field == "interval_coverage":
        expected, measured = row.get("expected_intervals"), row.get("measured_intervals")
        value = f"{measured} / {expected}" if expected is not None and measured is not None else "—"
    else:
        value = row.get(field)
        if field in ("scope_status", "observation_status"):
            value = LABELS[value]
        if field == "issues":
            value = ", ".join(value).replace("_", " ") or None
    return "<td>" + (escape(str(value)) if value is not None else "—") + "</td>"


def render(evidence):
    heading = '<section id="tenant-report-classes" tabindex="-1"><h2>Tenant Report Class observations</h2>'
    if evidence["status"] != "available":
        return heading + '<p>No eligible product window was established for these observations. Select another prepared interval.</p></section>'
    rows = evidence["rows"]
    options = "".join(f'<option value="{escape(label)}">{escape(label)}</option>'
                      for label in sorted({row["tenant_class"] for row in rows if row["tenant_class"] is not None}))
    headings = "".join(f'<th scope="col">{escape(title)}</th>' for _,title in VIEW_FIELDS)
    body = "".join('<tr>' + ''.join(cell(row,field) for field,_ in VIEW_FIELDS) + '</tr>' for row in rows)
    payload = dict(columns=CSV_FIELDS, numerics=(*COUNT_FIELDS,*VALUE_FIELDS), filename=evidence["export"],
                   rows=[{field:row.get(field) for field in CSV_FIELDS} for row in rows])
    data = json.dumps(payload,ensure_ascii=True,separators=(",",":")).replace("<","\\u003c")
    script = Path(__file__).with_name("tenant-report-classes-view.js").read_text(encoding="utf-8")
    return (heading + f'<p>{escape(evidence["basis"])}</p>'
            '<p>Uses the eligible LPARs at the selected product endpoint and independently verifies eligibility in each included hour. '
            'The LPAR checkboxes above also filter this table. The gross service and ordinary report-class views are separate in '
            '<a href="gp-control.html">GP capture and workloads</a>. Observed subtotals are not whole-hour totals when intervals are missing or unusable. '
            'A dash is unavailable, not zero.</p>'
            f'<p><label>Tenant report class <select id="tenant-class"><option value="">All observed classes</option>{options}</select></label> '
            '<button type="button" id="tenant-csv" disabled>Export selected tenant observations CSV</button></p>'
            f'<p role="status" id="tenant-row-count">Showing {len(rows)} evidence rows.</p>'
            f'<div class="scroll"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'
            '<noscript>The archive contains a CSV for all rows in this product window.</noscript></section>'
            f'<script type="application/json" id="tenant-source">{data}</script><script>{script}</script>')
