"""Observed job service on the LPARs included in a raw product peak."""
import json
from datetime import datetime
from html import escape

import exclude89
import peak_jobs

NAV = '<nav><a href="peak-jobs.html">Job/STC peaks</a> · <a href="summary.html">Capacity summary</a></nav>'


def build_window(peak, selected=None, *, accounting, has_hour_evidence=True):
    """Use the validated roster at the selected hour and retain the independent period maximum."""
    product = peak["product"]
    if product is None:
        raise ValueError("product job analysis requires a product peak")
    verified = peak["coverage_complete"] and bool(peak["hours"])
    first = peak["hours"][0] if verified else None
    report = dict(cpc=peak["cpc"], product=product, status="incomplete_period",
                  peak_hour=first, raw_peak_msu=str(peak["peak_msu"]) if verified else None,
                  tied_peak_hours=list(peak["hours"]) if verified else [], active_lpars=None,
                  selected_hour=None, selected_hour_msu=None, accounting=None)
    modeled = peak.get("peak_scope") == "modeled_exclude89"
    if modeled:
        report["peak_scope"] = peak["peak_scope"]
        report["eligible_peak_msu"] = report.pop("raw_peak_msu")
        if peak["coverage_complete"] and not peak["hours"]:
            report["status"] = "excluded_period"
            report["period_fully_excluded"] = True
    if selected is None:
        return report
    hour = selected["hour"]
    report["selected_hour"] = hour
    decision = exclude89.for_product(selected, product)
    if modeled and has_hour_evidence:
        report["selected_hour_exclusion"] = decision
        raw = decision["raw_product_msu"] if decision else selected["product_means"].get(product)
        report["selected_hour_raw_product_msu"] = str(raw) if raw is not None else None
        report["evidence_active_lpars"] = selected["active_product_lpars"].get(product)
    if product not in selected["product_means"]:
        report["status"] = "excluded_hour" if decision and decision["status"] == "excluded" else "incomplete_hour"
        return report
    members = exclude89.eligible_members(selected, product)
    report.update(selected_hour_msu=str(selected["product_means"][product]), active_lpars=members)
    if not members:
        report["status"] = "no_active_lpars"
        return report
    report["accounting"] = accounting(peak["cpc"], hour, tuple(members))
    if first != hour:
        details = dict(report["accounting"])
        details["window_hour"] = details.pop("peak_hour")
        report["accounting"] = details
    report["status"] = "available"
    return report


def build(jobs_csv, mapping, peak, *, rates=None):
    """Retain the default peak-only API for callers with an existing capacity result."""
    selected = None
    if peak["coverage_complete"] and peak["hours"]:
        members = peak.get("active_lpars_at_first_peak")
        if members is None:
            raise ValueError("product peak is missing its validated LPAR membership")
        selected = dict(hour=peak["hours"][0], product_means={peak["product"]: peak["peak_msu"]},
                        active_product_lpars={peak["product"]: members})
    def accounting(cpc, hour, members):
        return peak_jobs.build(jobs_csv, mapping, cpc, datetime.fromisoformat(hour),
                               lpars=members, rates=rates)
    return build_window(peak, selected, accounting=accounting, has_hour_evidence=False)


def interval_navigation(windows, selected, base, *, default):
    links = []
    if not default:
        links.append(f'<a href="{base}.html">Change interval · overview</a>')
    for entry in windows:
        label = escape(entry["hour"])
        if entry["hour"] == selected:
            links.append(f'<span aria-current="page">{label}</span>')
        else:
            links.append(f'<a href="{escape(entry["html"])}">{label}</a>')
    if not links:
        return ""
    return '<nav id="job-intervals" aria-label="Change interval"><h2>Change interval</h2>' + " · ".join(links) + "</nav>"


def ranking_panel(report):
    """Render initial top 50 and allow re-ranking locally on any contributing LPAR subset."""
    accounting = report["accounting"]
    jobs = sorted((row for row in accounting["jobs"] if row["peak_contribution_rank"] is not None),
                  key=lambda row: (row["peak_contribution_rank"], row["lpar"], row["sid"], row["job"],
                                   row["jes_id"], row["reader_start_local"]))
    at_peak = report["selected_hour"] in report["tied_peak_hours"]
    contribution = "Observed peak contribution (MSU)" if at_peak else "Observed four-hour contribution (MSU)"
    filename = "product-peak-jobs.csv" if at_peak else "product-window-jobs.csv"
    headings = ("Rank in selection", "LPAR", "SID", "Job", "JES ID", "Reader start",
                contribution, *accounting["hours"])
    rows = []
    for row in jobs:
        rank = row["peak_contribution_rank"]
        fields = [rank, row["lpar"], row["sid"], row["job"], row["jes_id"],
                  row["reader_start_local"], row["observed_peak_contribution_msu"],
                  *(cell["observed_peak_contribution_msu"] for cell in row["by_hour"])]
        cells = "".join("<td>" + (escape(str(value)) if value is not None else "—") + "</td>" for value in fields)
        other_metrics = {metric: [hour.get(metric) for hour in row["by_hour"]]
                         for metric in ("observed_gp_msu", "observed_cpt_plus_cps_seconds")}
        rows.append(f'<tr data-lpar="{escape(row["lpar"])}" data-rank="{rank}" '
                    f'data-hourly-values="{escape(json.dumps(other_metrics))}">{cells}</tr>')
    no_rows = f'<tr><td colspan="{len(headings)}">No convertible job runs on the selected LPARs.</td></tr>'
    checks = " ".join(f'<label><input type="checkbox" checked value="{escape(lpar)}"> {escape(lpar)}</label>'
                      for lpar in accounting["lpars"])
    headers = "".join("<th>" + escape(h) + "</th>" for h in headings)
    excluded = len(accounting["jobs"]) - len(jobs)
    modeled = report.get("peak_scope") == "modeled_exclude89"
    context = {
        "cpc": report["cpc"],
        "product": report["product"],
        "peak_hour_local": report["peak_hour"],
        ("eligible_product_peak_msu" if modeled else "raw_product_peak_msu"): report.get("eligible_peak_msu" if modeled else "raw_peak_msu"),
        "selected_hour_local": report["selected_hour"],
        ("selected_hour_eligible_product_msu" if modeled else "selected_hour_raw_product_msu"): report["selected_hour_msu"],
        "window_start_local": accounting["window_start"],
        "window_end_exclusive_local": accounting["window_end_exclusive"],
    }
    if modeled:
        exclusion = report.get("selected_hour_exclusion")
        context.update(peak_scope="modeled_exclude89",
                       selected_hour_raw_product_msu=report.get("selected_hour_raw_product_msu"),
                       withheld_active_lpars=json.dumps(exclusion["withheld_active_lpars"] if exclusion else []))
    return f"""<section id="product-ranking" data-context="{escape(json.dumps(context))}" data-filename="{filename}"><h2>Top 50 job runs by {contribution.lower()}</h2>
<p>Choose contributing LPARs to rank their measured runs. Equal contributions share a rank.
At the 50-run boundary, ties are ordered by LPAR, SID and run identity. Rank always follows the observed four-hour contribution. A dash marks an hour without a measurement.</p>
<fieldset><legend>LPARs in the ranking</legend>{checks}</fieldset>
<p><label>Hourly metric <select id="hourly-job-metric">
<option value="observed_peak_contribution_msu">{contribution}</option>
<option value="observed_gp_msu">Observed GP usage (MSU)</option>
<option value="observed_cpt_plus_cps_seconds">Observed CPT + CPS (seconds)</option>
</select></label> <button type="button" id="export-job-ranking" disabled>Export selected ranking to CSV</button></p>
<p aria-live="polite" id="shown-jobs">Showing {min(len(rows), 50)} of {len(rows)} convertible runs in the selection.</p>
<div class="scroll"><table><caption id="hourly-job-caption">Hourly values · {contribution}</caption><thead><tr>{headers}</tr></thead><tbody id="selected-job-rows">
{''.join(rows[:50]) or no_rows}</tbody></table></div>
<template id="candidate-runs"><table><tbody>{''.join(rows)}</tbody></table></template>
<p>Across all contributing LPARs, {excluded} identified runs have unresolved conversions. The SMF 30 accounting tables cover all contributing LPARs.</p>
<noscript>The initial ranking includes every contributing LPAR. Enable JavaScript to change the selection or export a CSV.</noscript>
</section>""" + RANKING_SCRIPT


RANKING_SCRIPT = r"""<script>
(() => {
  const panel = document.getElementById('product-ranking');
  const candidates = panel.querySelector('template').content.querySelectorAll('tr');
  const body = document.getElementById('selected-job-rows');
  const metric = document.getElementById('hourly-job-metric');
  const download = document.getElementById('export-job-ranking');
  const caption = document.getElementById('hourly-job-caption');
  const columnNames = ['rank_in_selection', 'lpar', 'sid', 'job', 'jes_id',
                       'reader_start_local', 'observed_peak_contribution_msu'];
  const hours = Array.from(panel.querySelectorAll('thead th'), th => th.textContent).slice(columnNames.length);

  function selectedLpars() {
    return Array.from(panel.querySelectorAll('input:checked'), input => input.value);
  }

  function refresh() {
    const selected = new Set(selectedLpars());
    const jobs = Array.from(candidates).filter(row => selected.has(row.dataset.lpar));
    body.replaceChildren();
    let previous, rank;
    jobs.slice(0, 50).forEach((original, index) => {
      const row = original.cloneNode(true);
      if (previous !== row.dataset.rank) rank = index + 1;
      previous = row.dataset.rank;
      row.cells[0].textContent = rank;
      if (metric.value !== 'observed_peak_contribution_msu') {
        JSON.parse(row.dataset.hourlyValues)[metric.value].forEach((value, i) => {
          row.cells[columnNames.length + i].textContent = value ?? '—';
        });
      }
      body.appendChild(row);
    });
    if (!jobs.length) {
      const cell = body.insertRow().insertCell();
      cell.colSpan = columnNames.length + hours.length;
      cell.textContent = 'No convertible job runs on the selected LPARs.';
    }
    download.disabled = !jobs.length;
    caption.textContent = 'Hourly values · ' + metric.selectedOptions[0].textContent;
    document.getElementById('shown-jobs').textContent =
      'Showing ' + Math.min(jobs.length, 50) + ' of ' + jobs.length + ' convertible runs in the selection.';
    const coverage = document.getElementById('product-gp-coverage');
    if (coverage) {
      let shown = 0;
      for (const row of coverage.querySelectorAll('[data-gp-lpar]')) {
        row.hidden = !selected.has(row.dataset.gpLpar);
        if (!row.hidden) shown++;
      }
      document.getElementById('no-gp-selection').hidden = shown !== 0;
      document.getElementById('gp-selection-count').textContent = 'Showing ' + shown + ' LPAR-hours.';
    }
  }

  function csvCell(value) {
    // Preserve text identifiers when opened by spreadsheet importers that evaluate formulas.
    const text = /^(?:[\t\r\n]|\s*[=+@-])/.test(value) ? "'" + value : value;
    return '"' + text.replaceAll('"', '""') + '"';
  }

  download.addEventListener('click', () => {
    const visibleRows = body.querySelectorAll('tr[data-rank]');
    if (!visibleRows.length) return;
    const context = JSON.parse(panel.dataset.context);
    const headers = [...Object.keys(context), 'selected_lpars', ...columnNames,
                     ...hours.map(hour => metric.value + '_' + hour)];
    const scope = [...Object.values(context).map(value => value ?? ''), JSON.stringify(selectedLpars())];
    const records = [headers];
    for (const row of visibleRows) {
      const values = Array.from(row.cells, (cell, i) =>
        i >= columnNames.length && cell.textContent === '—' ? '' : cell.textContent);
      records.push([...scope, ...values]);
    }
    const csv = records.map(fields => fields.map(csvCell).join(',')).join('\r\n') + '\r\n';
    const url = URL.createObjectURL(new Blob(['\uFEFF', csv], {type: 'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.download = panel.dataset.filename;
    link.href = url;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  panel.addEventListener('change', refresh);
  refresh();
})();
</script>"""


def html(report, navigation="", chart=""):
    selected = report["selected_hour"]
    first = report["peak_hour"]
    title = ("Jobs at the product peak" if selected == first else "Jobs at the selected hour") + " · " + report["product"]
    modeled = report.get("peak_scope") == "modeled_exclude89"
    if modeled and report.get("period_fully_excluded"):
        peak_note = "All period candidates were excluded by modeled EXCLUDE89. There is no product peak."
    else:
        peak_note = "Period peak unavailable because capacity or product presence is incomplete."
    if first:
        ties = ", ".join(escape(hour) for hour in report["tied_peak_hours"])
        label = "EXCLUDE89-scoped product peak" if modeled else "Raw product peak"
        amount = report["eligible_peak_msu" if modeled else "raw_peak_msu"]
        peak_note = f'{label}: {escape(amount)} MSU. Hours at this maximum: {ties}.'
    selected_note = ""
    if selected:
        amount = escape(report["selected_hour_msu"]) + " MSU" if report["selected_hour_msu"] is not None else "unavailable"
        label = "Eligible product R4HA" if modeled else "Raw product utilization"
        selected_note = f'<p>Selected local hour: {escape(selected)}. {label}: {amount}.</p>'
        if report.get("selected_hour_exclusion"):
            decision = report["selected_hour_exclusion"]
            withheld = ", ".join(decision["withheld_active_lpars"]) or "none"
            selected_note += f'<p>Modeled EXCLUDE89 withheld active LPARs: {escape(withheld)}.</p>'
    scope = (f'<section><h2>Product window scope</h2><p>{peak_note}</p>{selected_note}'
             '<p>The four-hour window includes the selected hour and its three preceding hours. The scope includes '
             'all recorded jobs on the product contributors in the selected hour, including jobs in earlier hours '
             'with different product activity. These records do not identify which jobs used the product or establish a charge.</p></section>')
    panel = NAV + navigation + chart + scope
    tenant_panel = ""
    if "tenant_report_classes" in report:
        from tenant_report_view import render
        tenant_panel = render(report["tenant_report_classes"])
        if report["status"] == "available":
            panel += ('<p><a href="#tenant-report-classes" onclick="document.getElementById(\'tenant-report-classes\').focus();'
                      'return false;">View Tenant Report Class observations</a></p>')
    if report["status"] == "available":
        coverage = ""
        if "gp_coverage" in report:
            from product_gp_coverage import render
            coverage = render(report["gp_coverage"])
            panel += ('<p><a href="#product-gp-coverage" onclick="document.getElementById(\'product-gp-coverage\').focus();'
                      'return false;">View GP coverage for this window</a></p>')
        workload_panel = ""
        if "workload_jobs" in report:
            from workload_peak_jobs_view import render
            panel += ('<p><a href="#workload-job-drilldown" onclick="document.getElementById(\'workload-job-drilldown\').focus();'
                      'return false;">Filter Job/STC runs by WLM workload</a></p>')
            workload_panel = render(report)
        return peak_jobs.html(report["accounting"], title=title,
                              scope_panel=panel + ranking_panel(report) + workload_panel + coverage + tenant_panel)
    reason = {
        "incomplete_period": "Capacity samples or product presence are incomplete for this period. A period peak cannot be selected.",
        "excluded_period": "No eligible product peak candidate remains for this period.",
        "excluded_hour": "Modeled EXCLUDE89 excludes this product hour from the peak calculation. Raw evidence is retained.",
        "incomplete_hour": "Capacity samples or product presence are incomplete for the selected hour. Its LPAR scope is unknown.",
        "no_active_lpars": "No LPAR was active for this product during the selected hour.",
    }[report["status"]]
    heading = escape(title)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{heading}</title><h1>{heading}</h1><p>CPC {escape(report["cpc"])}</p>{panel}<p>{reason}</p>{tenant_panel}</html>')
