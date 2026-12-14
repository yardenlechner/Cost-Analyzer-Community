"""Scope original GP control rows to the selected product Job/STC window."""
from collections import defaultdict
from html import escape


STATUSES = {
    "compared": "Compared",
    "captured_exceeds_dispatch": "WLM exceeds effective dispatch",
    "unresolved": "Dispatch unresolved",
    "outside_local_period": "Before the modelled local period",
    "missing_local_hour": "No matched 70-1/72-3 hour",
    "unaligned_local_hour": "UTC and local hours do not align",
    "ambiguous_local_hour": "More than one UTC hour for this local label",
}
MEASURES = (
    ("captured_gp_seconds", "WLM GP seconds"),
    ("dispatch_gp_seconds", "Effective dispatch seconds"),
    ("total_dispatch_gp_seconds", "Total dispatch seconds"),
    ("difference_seconds", "Effective minus WLM seconds"),
    ("ibm_capture_percent", "GP capture % of total dispatch"),
)


class CoverageIndex:
    def __init__(self, control, local_period):
        self.local_period = local_period
        self.aligned = defaultdict(list)
        self.unaligned = defaultdict(list)
        for row in control["hours"]:
            identity = row["cpc"], row["lpar"]
            if row["hour_local"] is not None:
                self.aligned[(*identity, row["hour_local"])].append(row)
            for hour in row["local_hour_candidates"]:
                self.unaligned[(*identity, hour)].append(row["hour_utc"])

    def window(self, accounting):
        rows = []
        for hour in accounting["hours"]:
            for lpar in accounting["lpars"]:
                cpc = accounting["cpc"]
                key = cpc, lpar, hour
                aligned = self.aligned.get(key, ())
                unaligned = self.unaligned.get(key, ())
                if hour not in self.local_period:
                    status = "outside_local_period"
                elif len(aligned) == 1 and not unaligned:
                    rows.append(aligned[0])
                    continue
                elif aligned:
                    status = "ambiguous_local_hour"
                elif unaligned:
                    status = "unaligned_local_hour"
                else:
                    status = "missing_local_hour"
                rows.append(dict(cpc=cpc, lpar=lpar, hour_local=hour, hour_utc=None,
                                 candidate_utc_hours=sorted({i["hour_utc"] for i in aligned} | set(unaligned)),
                                 status=status, issues=[], **dict.fromkeys(key for key, _ in MEASURES)))
        return dict(hours_local=accounting["hours"], lpars=accounting["lpars"], rows=rows)


def render(coverage):
    def cell(value):
        return "<td>" + ("—" if value is None else escape(str(value))) + "</td>"
    headings = ("Hour (local)", "LPAR", "Matched hour (UTC)", *(label for _, label in MEASURES),
                "Evidence status")
    columns = "".join(f'<th scope="col">{escape(label)}</th>' for label in headings)
    rows = []
    for row in coverage["rows"]:
        status = STATUSES[row["status"]]
        notes = [issue.replace("_", " ") for issue in row["issues"]]
        if row.get("candidate_utc_hours"):
            notes.append("Candidate UTC hours " + ", ".join(row["candidate_utc_hours"]))
        label = status + (" · " + " · ".join(notes) if notes else "")
        fields = (row["hour_local"], row["lpar"], row["hour_utc"],
                  *(row[k] for k, _ in MEASURES), label)
        rows.append(f'<tr data-gp-lpar="{escape(row["lpar"])}" data-gp-status="{row["status"]}">'
                    + "".join(cell(field) for field in fields) + "</tr>")
    rows.append(f'<tr id="no-gp-selection" hidden><td colspan="{len(headings)}">'
                'Choose an LPAR above to show GP evidence.</td></tr>')
    return ('<section id="product-gp-coverage" tabindex="-1"><h2>GP coverage for this four-hour window</h2>'
            '<p>This view follows the LPAR checkboxes above. It matches each local hour to its original '
            'RMF writer clock. SMF 72-3 WLM GP service is compared with SMF 70-1 shared GP dispatch. '
            'Capture % uses total dispatch. The signed difference uses effective dispatch minus WLM seconds. '
            'A dash means the measurement is unavailable. No total is inferred from partial rows.</p>'
            '<p>These are independent LPAR measurements, not a reconciliation to the SMF 30 job list, '
            'product CPU or billed MSU. <a href="gp-control.html">Open full GP evidence and workloads</a>.</p>'
            f'<p id="gp-selection-count" aria-live="polite">Showing {len(coverage["rows"])} LPAR-hours.</p>'
            '<div class="scroll"><table><thead><tr>' + columns + '</tr></thead><tbody>' +
            "".join(rows) + '</tbody></table></div></section>')
