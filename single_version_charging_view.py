"""Portable Single Version Charging declaration audit and replay downloads."""
from base64 import b64encode
from html import escape

from tfp_production_plan_view import STYLE

TITLE = "Single Version Charging declarations"


def link(filename, data, label, content_type="application/json"):
    encoded = b64encode(data).decode("ascii")
    return f'<a download="{filename}" href="data:{content_type};base64,{encoded}">{escape(label)}</a>'


def term_text(term):
    if term is None:
        return "—"
    return f'{term["start_usage_month"]} inclusive to {term["end_usage_month_exclusive"]} exclusive'


def render(report, saved, replay, csv, audit):
    rows = report["rows"]
    operation = report["operation"]
    if operation is None:
        action = "Review saved declarations. No edit was applied."
    else:
        term = operation["term"]
        label = "Linked" if operation["action"] == "link" else "Cleared"
        action = f'{label} {term["newer_product"]} → {term["older_product"]} for {term_text(term)}.'
    links = [link("svc-terms.json", saved, "Download saved terms"),
             link("svc-audit.csv", csv, "Download all audit months CSV", "text/csv;charset=utf-8"),
             link("svc-audit.json", audit, "Download structured audit")]
    if replay is not None:
        links.append(link("svc-edit-input.json", replay, "Download bound edit"))
    labels = sorted({row["usage_month"] for row in rows})
    if rows:
        default = operation["term"]["start_usage_month"] if operation else next(
            (row["usage_month"] for row in rows if row["in_model"]), labels[0])
        selection = ''.join(f'<option value="{label}"{" selected" if label == default else ""}>{label}</option>'
                            for label in labels)
        controls = f'<label>Usage month <select id="svc-month">{selection}</select></label>'
    else:
        controls = '<p>No current or prior terms in this audit.</p>'
    outline = []
    for row in rows:
        newer, older = row["newer_product"], row["older_product"]
        mvm = ", ".join(row["concurrent_modeled_mvm_cpcs"]) or "—"
        evidence = row["modeled_family"] or "Not corroborated"
        bounds = f'{row["period_start"].replace("T", " ")} to {row["period_end_exclusive"].replace("T", " ")}'
        cells = [row["usage_month"], bounds, "In model" if row["in_model"] else "Outside model",
                 newer, older, row["phase"].capitalize(), (row["edit_phase"] or "—").capitalize(),
                 "Linked" if row["state_before"] == "linked" else "Not linked",
                 "Linked" if row["state_after"] == "linked" else "Not linked",
                 row["transition"].capitalize(), term_text(row["term_before"]), term_text(row["term_after"]),
                 evidence, mvm, "Not verified", "Unknown"]
        fields = ''.join(f'<td>{escape(cell)}</td>' for cell in cells)
        outline.append(f'<tr data-month="{row["usage_month"]}">{fields}</tr>')
    table = ""
    if outline:
        headers = ("Usage month", "Site-local period [start, end)", "Model window", "Newer product ID",
                   "Older product ID", "Relation to all terms", "Relative to edited term", "Before edit", "After edit", "Edit result",
                   "Previous term", "Saved term", "Modeled family", "Concurrent MVM CPCs", "Eligibility", "Waiver")
        headings = ''.join(f'<th scope="col">{heading}</th>' for heading in headers)
        table = (f'<div class="scroll"><table id="svc-rows"><caption>Site declaration audit</caption>'
                 f'<thead><tr>{headings}</tr></thead><tbody>{"".join(outline)}</tbody></table></div>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>{escape(report['basis'])}</p>
<p>{escape(report['clock_basis'])} A month in the model is not evidence of complete usage. Rows also include term boundaries outside the model.</p>
<p>Concurrent modeled MVM can coexist in this declaration audit. It does not validate either rule, combine rates or waive charges.
PricingPlex evidence does not establish CMP licensing.</p>
<p id="svc-action">{escape(action)}</p>
<p>{' · '.join(links)}</p>
<p>Load the saved terms without an edit to review the new state. To reproduce this edit, load the original model and prior terms with the bound edit.
Repeat any model-changing inputs, such as a coefficient adjustment or NO89/EXCLUDE89 commands.</p>
{controls}{table}
<script>
(() => {{
 const month = document.getElementById('svc-month');
 if (!month) return;
 const rows = document.querySelectorAll('#svc-rows tbody tr');
 function draw() {{ for (const row of rows) row.hidden = row.dataset.month !== month.value; }}
 month.addEventListener('change', draw); draw();
}})();
</script></html>"""
