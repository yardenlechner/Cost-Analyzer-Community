"""Render one independent contributor row inside the ordinary historical report."""
from html import escape


def text(value):
    return "—" if value is None else escape(str(value))


def table(headers, values):
    head = "".join(f'<th scope="col">{text(label)}</th>' for label in headers)
    rows = []
    for label, fields in values:
        cells = "".join(f'<td>{text(value)}</td>' for value in fields)
        rows.append(f'<tr><th scope="row">{label}</th>{cells}</tr>')
    return '<div class="scroll"><table><thead><tr>' + head + '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>'


def render(report, anchors, writer_links):
    source = report["source"]
    utc = report["aligned_hour_utc"]
    source_detail = (
        "Supplied published-example reference, not an authenticated native capture. The source and alignment are declared."
    )

    native_detail = ""
    supplied = source["kind"] == "supplied_native"
    if supplied:
        source_detail = "Operator-supplied native report, not independently authenticated. This is not full-period verification."
        h4, h6 = (source["coverage"][name] for name in ("H4", "H6"))

        def count(coverage, units):
            if coverage["reported_total"] is None:
                return f"Unknown {units} ({'total not reported' if coverage['section_present'] else 'section absent'}; not zero)"
            return f'{coverage["reported_total"]} missing {units}'

        report_identity = (
            f'SCRT {text(source["release"])} · printed run {text(source["run_date_time"])} · '
            f'{text(source["product_name"])} / {text(source["product_id"])} · B5 machine '
            f'{text(source["machine_type_model"])} / {text(source["machine_serial"])}')
        raw_machines = ", ".join(source["rmf_writer_machines"]) or "Not corroborated"
        native_detail = (
            f'<p>{report_identity}. Physical RMF writer machine(s): {text(raw_machines)}. '
            'The B5 model suffix is checked against the selected scope, not the RMF hardware model.</p>'
            f'<p>Native usage month {text(source["usage_month"])}. C5 reporting period: {text(source["report_period"])}. '
            f'M5 CPC input span: {text(source["m5_start_local"])} to {text(source["m5_end_local_exclusive"])}. '
            f'Modeled span: {text(source["model_start_local"])} to {text(source["model_end_local_exclusive"])}. '
            'Span ends are exclusive, in the declared site clock.</p>'
            f'<p>Reported coverage: H4 · {count(h4, "LPAR-hours")}. H6 · {count(h6, "CPC-hours")}. '
            'The two counts are different measures. Gap records are retained in the comparison JSON.</p>')

    def hour_link(value):
        if value in anchors:
            return f'<a href="#{anchors[value]}">{text(value)}</a>'
        return text(value)

    def stage_row(stage):
        keys = ("reference_p5_msu", "raw_msu", "individual_candidate_msu", "group_candidate_msu",
                "reference_minus_group_msu")
        return [stage[key] for key in keys]

    contributions = [("Product total", stage_row(report["totals"]))]
    contributions.extend((text(("LPAR " if row["kind"] == "lpar" else "Group ") + row["name"]), stage_row(row))
                         for row in report["contributors"])
    headers = ("Contributor", "Reported P5 (MSU)", "Raw (MSU)", "Individual candidate (MSU)",
               "After-group candidate (MSU)", "P5 minus after-group (MSU)")
    rank_labels = ("Raw candidate", "Individual candidate", "Group-adjusted candidate")
    own_peaks = []
    for label, series in zip(rank_labels, report["modeled_peaks"].values()):
        own_peaks.append((text(label), [
            series["peak_msu"], hour_link(series["first_peak_hour_utc"]), len(series["peak_hours_utc"]),
            f'{series["eligible_hours"]}/{report["expected_modeled_hours"]}']))
    # Peak UTC cells are known-safe anchor markup; all other values are escaped.
    ranks = '<div class="scroll"><table><thead><tr><th>Modeled series</th><th>Peak MSU</th><th>Earliest UTC</th><th>Tied hours</th><th>Usable hours</th></tr></thead><tbody>'
    for label, (peak, first, tied, usable) in own_peaks:
        ranks += f'<tr><th scope="row">{label}</th><td>{text(peak)}</td><td>{first}</td><td>{tied}</td><td>{text(usable)}</td></tr>'
    ranks += '</tbody></table></div>'
    def effect(value):
        return "Unresolved" if value is None else "Binding" if value else "Nonbinding"

    group_status = "; ".join(
        f'{group["group"]}: {group["member_sum_msu"]} MSU from {", ".join(group["active_lpars"])}'
        f' versus {group["limit_msu"]} MSU ({effect(group["binding"]).lower()})'
        for group in report["groups_at_hour"])
    notes = "".join(f"<li>{text(note)}</li>" for note in report["blockers"])
    writers = []
    for writer in report["writer_evidence"]:
        name = writer["lpar"]
        target = writer_links.get(name)
        link = f'<a href="#{target}">{text(name)}</a>' if target else text(name)
        writers.append((link, [writer["samples"], ", ".join(writer["capacity_issues"]) or "None",
                               writer["group_status"], ", ".join(writer["group_issues"]) or "None"]))
    groups = [(text(g["group"]), [g["status"], ", ".join(g["members"]) or "None",
               ", ".join(g["uncertain_writers"]) or "None", ", ".join(map(str,g["observed_limits"])) or "None",
               ", ".join(g["issues"]) or "None"]) for g in report["group_evidence"]]
    source_fields = [("Original P5 export SHA-256" if supplied else
                      "Supplied reference JSON SHA-256", source["sha256"])]
    if supplied:
        source_fields.extend([("Native format", source["format"]), ("Supplied scope JSON SHA-256", source["scope_sha256"])])
    if supplied:
        source_fields.extend([("Logical input SHA-256", source["logical_rdw_sha256"]),
                              ("Canonical model SHA-256", source["model_sha256"])])
    proof = "".join(f"{text(key)} <code>{text(value)}</code><br>" for key, value in source_fields)
    return (f'<section id="historical-peak-reference"><h2>Contributor comparison at the reported P5 hour</h2>'
            f'<p>{text(report["product"])} · {text(report["cpc"])} · {text(source["title"])}. {source_detail}</p>'
            f'{native_detail}<p>Printed reference hour: <strong>{text(source["printed_hour"])}</strong>. Aligned site-local hour: '
            f'{text(report["reference_hour_local"])}. Matched UTC writer hour: {hour_link(utc)}.</p>'
            f'<p>Individual limits: {effect(report["individual_binding"])}. Group limits: {effect(report["group_binding"])}. '
            f'{text(group_status) if group_status else ""}</p>'
            '<p>Historical individual and group stages assume the documented traditional z/OS eligibility and recorded limits. '
            'They are not billed or rounded SCRT figures. Deltas are reported P5 minus the unrounded conditional after-group candidate, '
            'shown to six decimal places. A dash means unknown or not applicable, not zero. '
            'A nonbinding replay tests alignment and arithmetic, not an enforced cap.</p>'
            + ('<p><strong>After-group contributor comparison withheld.</strong></p><ul>' + notes + '</ul>' if notes else '')
            + table(headers, contributions)
            + '<h3>Workbench winning hours in this modeled period</h3><p>These stage-specific maxima do not select the hour used above.</p>'
            + ranks
            + '<h3>Writer and group evidence at the reported hour</h3>'
            + table(("LPAR", "Samples", "Capacity issues", "Group status", "Group issues"), writers)
            + (table(("Group", "Status", "Observed writers", "Uncertain writers", "Observed limits", "Group issues"), groups) if groups else "")
            + f'<details><summary>Reference provenance</summary><p>{text(source["locator"])}<br>{text(source["alignment"])}<br>'
              f'{proof}The comparison is also in <code>historical-peak-comparison.json</code>.</p></details></section>')
