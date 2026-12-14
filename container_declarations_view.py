"""Portable declaration audit and reproducible command downloads."""
from base64 import b64encode
from html import escape

from tfp_production_plan_view import STYLE, table

TITLE = "LPAR container declarations"


def link(filename, data, label, content_type):
    encoded = b64encode(data).decode("ascii")
    return f'<a download="{filename}" href="data:{content_type};base64,{encoded}">{escape(label)}</a>'


def render(report, original, canonical, archive_json, archive_csv):
    rows = ((False, (row["solution_id"], row["native_cpc"], row["mapped_serial"], row["native_image_id"],
                      row["cpc"], row["lpar"], row["line"], row["end_line"], row["solution_name"])) for row in report["rows"])
    evidence = table("Declared whole-LPAR members", ("Solution ID", "Command CPC", "Mapped CPU serial",
                     "Native IMAGE_ID", "Modeled CPC", "Modeled LPAR", "Source line", "Last source line", "Site display name"), rows)
    updates = report["name_updates"]
    names = table("Explicit solution names", ("Solution ID", "Site display name", "Update source line", "Last source line"),
                  ((False, (row["solution_id"], row["solution_name"], row["line"], row["end_line"])) for row in updates)) if updates else ""
    docs = [link("container-input.txt", original, "Download original task input", "text/plain;charset=utf-8"),
            link("container-commands.txt", canonical, "Download normalized CONTAINER commands", "text/plain;charset=utf-8"),
            link("container-declarations.csv", archive_csv, "Download audit CSV", "text/csv;charset=utf-8"),
            link("container-declarations.json", archive_json, "Download structured audit", "application/json")]
    scope = report["model_scope"]
    embedded = ", ".join(name.upper() for name in report["embedded_directives"]) or "None"
    maps = ", ".join(report["site_map_sources"])
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{TITLE}</title><style>{STYLE}</style>
<p><a href="summary.html">Capacity report</a></p><h1>{TITLE}</h1>
<p>{escape(report['basis'])}</p>
<p>Model site-local scope {escape(scope['start'])} inclusive to {escape(scope['end_exclusive'])} exclusive.
The commands do not state effective dates. This audit applies only as metadata supplied for this build.</p>
<p>Site map sources · {escape(maps)}. Other directives in the same input · {escape(embedded)}.</p>
{evidence}
{names}
<p>{' · '.join(docs)}</p>
<p>Use the original task input to reproduce the complete import and source lines. The normalized commands retain the declarations and explicit solution names.
Reuse the same model, SMF, and any separate NO89 or EXCLUDE89 files to reproduce the full report.</p>
<p>Display names are labels, not solution keys. Raw peaks and standalone charges are not changed by a declaration.
Independently supplied reductions retain their own evidence and scope.</p>
</html>"""
