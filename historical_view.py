"""Render the historical LPAR period comparison and its hourly evidence."""
from collections import defaultdict
from html import escape
from fractions import Fraction
from datetime import datetime

from historical_caps import string_amount
from historical_cap_hours import render_cap_hours
from historical_peak_view import render as render_peak_comparison


def text(value):
    return "—" if value is None else escape(str(value))


def table(headers, body):
    headings = "".join(f'<th scope="col">{text(name)}</th>' for name in headers)
    return f'<div class="scroll"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'


def rank_cells(series, value_key, hours_key, anchors):
    hours = series[hours_key]
    if not hours:
        return "<td>—</td><td>—</td><td>—</td>"
    # The first UTC label links to the hourly inputs used for this value.
    first = hours[0]
    return (f'<td>{text(series[value_key])}</td><td>{len(hours)}</td>'
            f'<td><a href="#{anchors[first]}">{text(first)}</a></td>')


def ranking_table(peak, anchors, labels, *, compare_maxima=False):
    ranks = []
    for key, label in zip(("raw", "individual_candidate", "group_candidate"), labels):
        series = peak[key]
        coverage = f'{series["eligible_hours"]}/{peak["expected_hours"]}'
        ranks.append(f'<tr><th scope="row">{label}</th><td>{coverage}</td>'
                     + rank_cells(series, "peak_msu", "peak_hours_utc", anchors)
                     + rank_cells(series, "second_distinct_peak_msu", "second_distinct_hours_utc", anchors)
                     + (f'<td>{text(series["sum_of_lpar_maxima_msu"])}</td>' if compare_maxima else "")
                     + "</tr>")
    comparison = ("Sum of separate LPAR maxima (MSU)",) if compare_maxima else ()
    return table(("Measure", "Usable hours", "Highest MSU", "Hours at highest", "Earliest UTC",
                  "2nd highest MSU", "Hours at 2nd", "Earliest UTC at 2nd", *comparison), "".join(ranks))


def cpc_section(number, peak, writer_evidence):
    anchors = {row["hour_utc"]: f"cpc-{number}-hour-{i}" for i, row in enumerate(peak["hours"])}
    ranks = ranking_table(peak, anchors, ("Sum of raw LAC means", "Sum of individual cap candidates"), compare_maxima=True)
    detail = []
    for row in peak["hours"]:
        hour = row["hour_utc"]
        values = (hour, row["raw_msu"], row["individual_candidate_msu"],
                  ", ".join(row["raw_unresolved_lpars"]) or "None",
                  ", ".join(row["individual_unresolved_lpars"]) or "None")
        cells = "".join(f"<td>{text(value)}</td>" for value in values)
        links = []
        for lpar in peak["lpars"]:
            target, source = writer_evidence[peak["cpc"], lpar, hour]
            raw = source["raw_lac_mean_msu"] if source["raw_coverage_complete"] else None
            tooltip = f'Raw: {text(raw)} MSU · Individual candidate: {text(source["individual_candidate_msu"])} MSU'
            links.append(f'<a href="#{target}" title="{tooltip}">{text(lpar)}</a>')
        detail.append(f'<tr id="{anchors[hour]}">{cells}<td>{", ".join(links)}</td></tr>')
    evidence = table(("Hour start (UTC)", "Raw sum (MSU)", "Individual candidate sum (MSU)",
                      "Missing raw evidence", "Missing individual evidence", "LPAR measurements"), "".join(detail))
    return (f'<section class="cpc-coincident" id="cpc-{number}"><h2>Simultaneous LPAR totals · {text(peak["cpc"])}</h2>'
            f'<p>Roster: {text(", ".join(peak["lpars"]))}. Each hourly value requires all listed LPARs. '
            'The last column adds each LPAR’s own period maximum, which may occur in a different hour. '
            'Individual candidates reflect recorded individual limits. Capacity groups, product activity '
            'and billing adjustments are outside this comparison.</p>' + ranks
            + f'<details><summary>CPC hourly evidence ({len(anchors)} hours)</summary>{evidence}</details></section>')


def partial_group_evidence(row):
    explanations = []
    for name, bound in row.get("group_reduction_bounds", {}).items():
        amount = Fraction(*bound["known_member_sum_fraction"])
        known = ", ".join(bound["known_members"])
        unknown = ", ".join(bound["unresolved_members"])
        status = "Reduction proved" if row["group_reductions"][name] else "Reduction unresolved"
        explanation = (f'<strong>{text(name)} · {status}</strong>. Known subtotal {amount} MSU'
                       + (f' from {text(known)}' if known else "")
                       + f'. Group limit {text(bound["limit_msu"])} MSU.')
        if unknown:
            explanation += f' Unresolved member amounts for {text(unknown)}.'
        if not row.get("active_group_membership_known", True):
            explanation += ' Some active LPAR memberships are unresolved.'
        explanations.append(explanation)
    return explanations


def product_section(number, peak, writer_evidence):
    anchors = {r["hour_utc"]: f"product-{number}-hour-{i}" for i, r in enumerate(peak["hours"])}
    labels = ["Active LPAR raw sum", "Active LPAR individual cap sum"]
    has_groups = "group_candidate" in peak
    if has_groups:
        labels.append("After observed group limits")
    ranks = ranking_table(peak, anchors, labels)
    rows = []
    for row in peak["hours"]:
        hour = row["hour_utc"]
        parts = []
        for item in row["contributors"] or []:
            lpar = item["lpar"]
            target, _ = writer_evidence[peak["cpc"], lpar, hour]
            parts.append(f'<a href="#{target}">{text(lpar)}</a> '
                         f'({text(item["raw_msu"])} / {text(item["individual_candidate_msu"])})')
        roster = ", ".join(parts) or ("No active LPARs" if row["active_lpars"] == [] else "Unknown")
        values = (hour, row["hour_local"], row["raw_msu"], row["individual_candidate_msu"])
        cells = "".join(f"<td>{text(value)}</td>" for value in values)
        group_cells = ""
        if has_groups:
            explanation = [f'{text(item["group"])}: {text(item["member_sum_msu"])} MSU, '
                           f'limit {text(item["limit_msu"])} ({("binding" if item["binding"] else "nonbinding")})'
                           for item in row["group_details"]]
            explanation.extend(partial_group_evidence(row))
            explanation.extend(text(issue) for issue in row["group_issues"])
            group_cells = (f'<td>{text(row["group_candidate_msu"])}</td>'
                           f'<td>{"<br>".join(explanation) or "No active group"}</td>')
        rows.append(f'<tr id="{anchors[hour]}">{cells}<td>{roster}</td>'
                    f'<td>{text("; ".join(row["issues"]) or "Complete")}</td>{group_cells}</tr>')
    evidence = table(("UTC hour", "Local activity hour", "Raw MSU", "Individual cap sum (MSU)",
                      "Active LPARs (raw / individual MSU)", "Evidence status",
                      *(("After group limits (MSU)", "Group evidence") if has_groups else ())), "".join(rows))
    return (f'<section class="product-historical" id="product-{number}"><h2>{text(peak["product"])} · {text(peak["cpc"])}</h2>'
            '<p>Each hour includes the partitions active for this product. The individual cap sum is a '
            'conditional comparison before group limits. The group series assumes traditional native z/OS eligibility and applies observed limits before pricing adjustments.</p>'
            + ranks + render_cap_hours(peak, anchors)
            + f'<details><summary>Hourly product contributors ({len(anchors)} hours)</summary>'
            + evidence + '</details></section>')


def peak_calculation(product, row, hour_link, writer_evidence):
    """Explain an already ranked hour using the same exact inputs and allocation."""
    final = row["group_contributors"]
    groups = {name: group["group"] for group in row["group_details"] for name in group["active_lpars"]}
    amounts = {}
    lines = []
    for part in row["contributors"]:
        name = part["lpar"]
        target, writer = writer_evidence[product["cpc"], name, row["hour_utc"]]
        raw = Fraction(*part["raw_fraction"])
        individual = amounts[name] = Fraction(*part["individual_candidate_fraction"])
        configured = part["individual_comparison_basis"] == "configured_defined_capacity"
        basis = "Defined capacity" if configured else "Mean WLA fallback"
        decision = ("Binding" if configured else "Fallback reduced candidate") if raw > individual else "Nonbinding"
        fields = (part["raw_msu"], f'{basis} · {writer["comparison_limit_msu"]}', decision,
                  string_amount(raw - individual), part["individual_candidate_msu"],
                  groups.get(name, "Ungrouped"), final["lpars"][name])
        lines.append(f'<tr><th scope="row"><a href="#{target}">{text(name)}</a></th>'
                     + "".join(f'<td>{text(value)}</td>' for value in fields) + '</tr>')
    writers = table(("Active LPAR", "Raw", "Individual limit", "Decision", "Reduction",
                     "After individual limit", "Group", "Final LPAR MSU"), "".join(lines)) if lines else "<p>No active LPARs.</p>"

    comparisons = []
    for group in row["group_details"]:
        name = group["group"]
        terms = [amounts[lpar] for lpar in group["active_lpars"]]
        subtotal = sum(terms)
        limit = group["limit_msu"]
        decision = "Binding · group only" if group["binding"] else "Nonbinding · retained by LPARs"
        fields = (" + ".join(map(string_amount, terms)), group["member_sum_msu"], limit,
                  decision, string_amount(max(0, subtotal - limit)), final["groups"][name])
        comparisons.append(f'<tr><th scope="row">{text(name)}</th>'
                           + "".join(f'<td>{text(value)}</td>' for value in fields) + '</tr>')
    limits = table(("Group", "Active members after individual limits", "Subtotal", "Limit", "Decision",
                    "Reduction", "Final group MSU"), "".join(comparisons)) if comparisons else ""
    return (f'<div class="peak-calculation"><h4>{hour_link} · MSU</h4>{writers}{limits}'
            f'<p><strong>Product total</strong> · Raw {text(row["raw_msu"])} → after individual limits '
            f'{text(row["individual_candidate_msu"])} → after group limits {text(row["group_candidate_msu"])}.</p></div>')


def product_peak_matrix(report, products, writer_evidence):
    """Show the earliest group-adjusted peak and the contributors at each tied hour."""
    products_by_cpc = defaultdict(list)
    groups_by_cpc = defaultdict(set)
    for i, product in enumerate(products):
        if "group_candidate" in product:
            products_by_cpc[product["cpc"]].append((i, product))
    if not products_by_cpc:
        return ""
    for row in report["rows"]:
        groups_by_cpc[row["cpc"]].update(s["capacity_group_name"] for s in row["intervals"]
                                         if s.get("capacity_group_name"))
    sections = []
    for cpc in report["cpc_period_peaks"]:
        machine = cpc["cpc"]
        if machine not in products_by_cpc:
            continue
        lpars = cpc["lpars"]
        groups = sorted(groups_by_cpc[machine])
        contributor_headers = [*("LPAR · " + name for name in lpars),
                               *("Group · " + name for name in groups)]

        def contribution_cells(contributions):
            cells = []
            for kind, names in (("lpars", lpars), ("groups", groups)):
                for name in names:
                    value = contributions[kind].get(name, "0") if contributions is not None else None
                    cells.append(f"<td>{text(value)}</td>")
            return "".join(cells)

        headers = ["Product", "Peak after group limits (MSU)", "First UTC hour", *contributor_headers]
        rows = []
        for i, product in products_by_cpc[machine]:
            rank = product["group_candidate"]
            peak_hours = set(rank["peak_hours_utc"])
            ties = []
            calculations = []
            blockers = []
            for j, hour_row in enumerate(product["hours"]):
                hour = hour_row["hour_utc"]
                if hour in peak_hours or hour_row["group_candidate_fraction"] is None:
                    link = f'<a href="#product-{i}-hour-{j}">{text(hour)}</a>'
                    if hour in peak_hours:
                        ties.append((link, contribution_cells(hour_row["group_contributors"])))
                        calculations.append(peak_calculation(product, hour_row, link, writer_evidence))
                    else:
                        reasons = "; ".join(hour_row["group_issues"])
                        blockers.append(f'<li>{link} · {text(reasons)}</li>')
            first_link, first_cells = ties[0] if ties else ("—", contribution_cells(None))
            product_name = text(product["product"])
            rows.append(f'<tr><th scope="row"><a href="#product-{i}">{product_name}</a></th>'
                        f'<td>{text(rank["peak_msu"])}</td><td>{first_link}</td>{first_cells}</tr>')
            if len(ties) > 1:
                tie_rows = "".join(f'<tr><th scope="row">{link}</th>{cells}</tr>' for link, cells in ties)
                comparison = table(("Peak hour (UTC)", *contributor_headers), tie_rows)
                rows.append(f'<tr><td colspan="{len(headers)}"><details class="tied-product-peaks">'
                            f'<summary>Compare {len(ties)} tied peak hours for {product_name}</summary>'
                            f'{comparison}</details></td></tr>')
            if calculations:
                title = f"How {product_name} reached its peak"
                content = ("<p>Select an active LPAR for its writer evidence. A binding group receives the entire "
                           "limited amount. At or below the limit, members keep their individual amounts. "
                           "A mean WLA fallback does not establish a configured cap. Decisions use exact values "
                           "before display rounding.</p>" + "".join(calculations))
            else:
                title = f"Why the {product_name} peak is unavailable"
                content = "<p>Final attribution is unresolved in these UTC hours. Select an hour for evidence.</p><ul>" + "".join(blockers) + "</ul>"
            rows.append(f'<tr><td colspan="{len(headers)}"><details class="peak-stages">'
                        f'<summary>{title}</summary>{content}</details></td></tr>')
        sections.append(f'<section class="product-peak-matrix"><h2>Product peak contributors · {text(machine)}</h2>'
                        '<p>Products are listed at their earliest peak after group limits. Contributions are in MSU. A dash means the period peak '
                        'could not be established. Select a UTC hour to inspect its measurements.</p>'
                        + table(headers, "".join(rows)) + '</section>')
    return "".join(sections)


def elapsed(microseconds):
    minutes, remainder = divmod(microseconds, 60_000_000)
    if not remainder:
        return f"{minutes} min"
    seconds, micros = divmod(remainder, 1_000_000)
    tail = f"{seconds}.{micros:06d}".rstrip("0").rstrip(".")
    return f"{minutes} min {tail} s"


def coverage_panel(coverage, hourly, anchors):
    def hour_link(hour, label):
        return f'<a href="#{anchors[hour]}">{text(label)}</a>'

    gaps = []
    for gap in coverage["gaps"]:
        start = datetime.fromisoformat(gap["start_utc"])
        first_hour = start.replace(minute=0, second=0, microsecond=0).isoformat()
        gaps.append('<tr><td>' + hour_link(first_hour, gap["start_utc"]) + '</td>'
                    + f'<td>{text(gap["end_utc_exclusive"])}</td><td>{elapsed(gap["duration_microseconds"])}</td></tr>')
    missing = elapsed(coverage["missing_microseconds"])
    header = f'<h3>SMF 70-1 time coverage</h3><p>Uncovered time: <strong>{missing}</strong> · Continuous gaps: {len(gaps)}</p>'
    flagged = []
    for key, label in (("skipped_sample_hours_utc", "RMF skipped samples"),
                       ("overlap_hours_utc", "Overlapping writer intervals")):
        if coverage[key]:
            links = ", ".join(hour_link(hour, hour) for hour in coverage[key])
            flagged.append(f"<li>{label}: {links}</li>")
    if flagged:
        header += "<ul>" + "".join(flagged) + "</ul>"
    if not gaps:
        return header
    runs = table(("Gap start (UTC)", "Gap end, exclusive (UTC)", "Duration"), "".join(gaps))
    partial = []
    for row in hourly:
        if row["temporal_coverage"] == "partial":
            partial.append('<tr><td>' + hour_link(row["hour_utc"], row["hour_utc"]) + '</td>'
                           + f'<td>{text(", ".join(row["observed_sids"]))}</td>'
                           + f'<td>{elapsed(row["temporal_missing_microseconds"])}</td></tr>')
    if not partial:
        return header + runs
    return (header + runs + '<details class="partial-hours"><summary>Partially observed hours ('
            + str(len(partial)) + ')</summary>'
            + table(("UTC hour", "Observed writer SID(s)", "Uncovered time"), "".join(partial)) + '</details>')


def render(report, *, standalone=False):
    rows_by_writer = defaultdict(list)
    for row in report["rows"]:
        rows_by_writer[row["cpc"], row["lpar"]].append(row)
    coverage_by_writer = {(c["cpc"], c["lpar"]): c for c in report["coverage_gaps"]}
    sections = []
    writer_evidence = {}
    for number, peak in enumerate(report["period_peaks"]):
        hourly = rows_by_writer[peak["cpc"], peak["lpar"]]
        anchors = {row["hour_utc"]: f"writer-{number}-hour-{i}" for i, row in enumerate(hourly)}
        for row in hourly:
            hour = row["hour_utc"]
            writer_evidence[peak["cpc"], peak["lpar"], hour] = anchors[hour], row
        ranks_table = ranking_table(peak, anchors, ("Raw mean LAC", "Individual cap candidate"))
        detail = []
        for row in hourly:
            values = (row["hour_utc"], row["observed_count"], row["raw_lac_mean_msu"],
                      "Complete" if row["raw_coverage_complete"] else "Incomplete",
                      row["comparison_limit_msu"], row["comparison_basis"], row["individual_candidate_msu"],
                      ", ".join(row["issues"]) or "Individual comparison only", elapsed(row["temporal_missing_microseconds"]))
            cells = "".join(f"<td>{text(value)}</td>" for value in values)
            detail.append(f'<tr id="{anchors[row["hour_utc"]]}">{cells}</tr>')
        evidence = table(("Hour start (UTC)", "Samples", "Observed LAC mean", "Raw coverage",
                          "Comparison limit", "Limit source", "Candidate MSU", "Status or issues", "Uncovered time"), "".join(detail))
        geometry = coverage_panel(coverage_by_writer[peak["cpc"], peak["lpar"]], hourly, anchors)
        sections.append(f'<section><h2>{text(peak["lpar"])} · {text(peak["cpc"])}</h2>{ranks_table}{geometry}'
                        f'<details><summary>Hourly evidence ({len(hourly)} hours)</summary>{evidence}</details></section>')
    cpcs = report.get("cpc_period_peaks", [])
    cpc_links = " · ".join(f'<a href="#cpc-{i}">{text(peak["cpc"])}</a>' for i, peak in enumerate(cpcs))
    navigation = f'<p>Simultaneous CPC totals: {cpc_links}</p>' if cpc_links else ""
    sections.extend(cpc_section(i, peak, writer_evidence) for i, peak in enumerate(cpcs))
    products = report.get("product_period_peaks", [])
    if products:
        links = " · ".join(f'<a href="#product-{i}">{text(p["product"])} ({text(p["cpc"])})</a>'
                           for i, p in enumerate(products))
        if "product_peak_scope" in report:
            navigation += f'<p>{text(report["product_peak_scope"])}</p>'
        navigation += f"<p>Product peak contributors: {links}</p>"
        sections.extend(product_section(i, peak, writer_evidence) for i, peak in enumerate(products))
    comparison = ""
    if "historical_peak_comparison" in report:
        ref = report["historical_peak_comparison"]
        index, product = next((i, p) for i, p in enumerate(products)
                              if (p["cpc"],p["product"]) == (ref["cpc"],ref["product"]))
        anchors = {row["hour_utc"]: f"product-{index}-hour-{i}" for i, row in enumerate(product["hours"])}
        writer_links = {row["lpar"]: writer_evidence[ref["cpc"],row["lpar"],ref["aligned_hour_utc"]][0]
                        for row in ref["writer_evidence"]}
        comparison = render_peak_comparison(ref,anchors,writer_links)
    return ('''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Historical LPAR capacity</title><style>body{font:16px system-ui;color:#183440;background:#f4f7f7;max-width:90rem;margin:auto;padding:1.5rem}
section{background:white;border:1px solid #c4d5d6;border-radius:.5rem;padding:1rem;margin:1rem 0}
a{color:#065b61}table{border-collapse:collapse;font-size:.88rem;width:100%}.scroll{overflow-x:auto}th,td{text-align:left;padding:.6rem;border-bottom:1px solid #d9e1e2}thead{background:#edf3f3}summary{cursor:pointer;padding:.7rem 0}tr:focus{outline:3px solid #078078}h2{font-size:1.2rem}</style>
'''+ ('' if standalone else '<a href="summary.html">Capacity summary</a>') + '''<h1>Historical LPAR capacity</h1>'''
            + f'<p>{text(report["start_utc"])} to {text(report["end_utc_exclusive"])} (end exclusive). '
              f'{text(report["period_source"])} · {text(report["roster_source"])}</p>'
            + '<p>Each series ranks its own hourly values. A period maximum requires usable data for every hour. '
              'The second highest is the next distinct value. Select an earliest hour to inspect its measurements.</p>'
            + "<p>Time coverage uses the union of recorded writer intervals. Overlap and skipped-sample flags appear in hourly evidence. Fully absent hours appear in the gap ranges.</p>"
            + comparison + navigation + product_peak_matrix(report, products, writer_evidence) + "".join(sections) + '<p>' + text(report["scope"]) + '''</p><script>
document.addEventListener('click', event => {
  const link = event.target.closest('a[href^="#writer-"],a[href^="#cpc-"],a[href^="#product-"]');
  if (!link) return;
  const row = document.getElementById(link.hash.slice(1));
  if (!row) return;
  event.preventDefault();
  const details = row.closest('details');
  if (details) details.open = true;
  row.tabIndex = -1;
  row.focus();
  row.scrollIntoView({block:'center'});
});
</script></html>''')
