"""Count distinct UTC hours in which an individual or group comparison reduced a product."""
from fractions import Fraction
from html import escape


def reduction_counts(hours, lpars, groups):
    """Rank neither peaks nor MSU. Each hour contributes at most once to each named column."""
    cells = {kind: {name: {"reduced_hours_utc": [], "unresolved_hours_utc": []}
                    for name in sorted(names)}
             for kind, names in (("lpars", lpars), ("groups", groups))}
    # The historical pipeline provides one observation per product, CPC and UTC hour.
    for row in hours:
        clock = row["hour_utc"]
        contributors = row["contributors"]
        by_lpar = {c["lpar"]: c for c in contributors or []}
        for name, cell in cells["lpars"].items():
            if contributors is None:
                cell["unresolved_hours_utc"].append(clock)
                continue
            part = by_lpar.get(name)
            if part is None:
                continue  # Known product activity excludes this LPAR.
            raw, individual = part["raw_fraction"], part["individual_candidate_fraction"]
            if raw is None or individual is None:
                cell["unresolved_hours_utc"].append(clock)
            elif Fraction(*individual) < Fraction(*raw):
                if part["individual_comparison_basis"] == "configured_defined_capacity":
                    cell["reduced_hours_utc"].append(clock)
                else:
                    # A WLA maximum can lower the candidate without proving a configured cap.
                    cell["unresolved_hours_utc"].append(clock)
        for name, cell in cells["groups"].items():
            state = row["group_reductions"].get(name, False if row["active_group_membership_known"] else None)
            if state is None:
                cell["unresolved_hours_utc"].append(clock)
            elif state:
                cell["reduced_hours_utc"].append(clock)

    for columns in cells.values():
        for cell in columns.values():
            cell["observed_reduced_hours"] = len(cell["reduced_hours_utc"])
            cell["period_reduced_hours"] = (None if cell["unresolved_hours_utc"]
                                            else cell["observed_reduced_hours"])
    return cells


def render_cap_hours(peak, anchors):
    """Link counted and unresolved hours to the underlying product arithmetic."""
    cells = peak.get("cap_reduction_hours")
    if cells is None:
        return ""

    def links(times):
        if not times:
            return "0"
        return (f'<details><summary>{len(times)}</summary>'
                + " · ".join(f'<a href="#{escape(anchors[t], quote=True)}">{escape(t)}</a>' for t in times)
                + '</details>')

    rows = []
    for kind, label in (("lpars", "LPAR"), ("groups", "Group")):
        for name, cell in cells[kind].items():
            total = cell["period_reduced_hours"]
            rows.append(f'<tr><th scope="row">{label} · {escape(name)}</th>'
                        f'<td>{total if total is not None else "—"}</td>'
                        f'<td>{links(cell["reduced_hours_utc"])}</td>'
                        f'<td>{links(cell["unresolved_hours_utc"])}</td></tr>')
    return ('<section class="cap-reduction-hours"><h3>Hours reduced by a candidate limit</h3>'
            '<p>Each column of the source calculation counts a UTC hour once. An LPAR counts when its '
            'configured defined capacity reduces its raw MSU. A reduction from an available-capacity ' 
            'fallback alone leaves individual enforcement unresolved. A group counts when its active members still '
            'exceed the group limit after individual reductions. The same hour can appear in both. '
            'Counts combine SYSIDs by LPAR. A dash means the period total is unresolved.</p>'
            '<div class="scroll"><table><thead><tr><th scope="col">Limit</th><th scope="col">Period hours reduced</th>'
            '<th scope="col">Observed hours reduced</th><th scope="col">Unresolved hours</th>'
            '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></div></section>')
