"use strict";
// Studio owns the usage selection. Billing has an independent month and never
// supplies a rate, usage estimate or scenario input.
function StudioEvidence({s, chosen, evidence, historyActivity, stats, tableRows, native, members, esc, note, card, row, sel, btn, link,
  heading, hourSelect, scopeBar, scopeName, views, fmt}) {
  const state = key => evidence?.state[key] ?? (evidence?.error ? "Could not load" : "Usage only");
  const lpar = members.find(m => m.id === s.evidenceLpar) || members[0];
  const stamp = value => value?.replace("T", " ").slice(0, 16) || "—";
  const prepare = () => '<div class="cluster">' + link("import", "Reopen a report ZIP") +
    (native ? s.view === "data" ? "" : link("nav:history", "Load SMF files") : link("raw", "Analyze files")) + "</div>";
  const options = [
    ["rollup", "Hourly WLM"], ["inventory", "WLM inventory"], ["jobs", "Job/STC windows"],
    ["contract", "Contract"], ["itemized", "Product charges"],
  ];
  function summary(full = false) {
    if (!full) return '<section class="panel pad between cluster"><span class="small">' +
      options.map(([key, name]) => name + " · " + state(key)).join(" &nbsp; / &nbsp; ") +
      "</span>" + link("nav:data", "Evidence details") + "</section>";
    return card("Local evidence", row("Usage", "Available") +
      options.map(([key, name]) => row(name, state(key))).join("") +
      '<p class="sub">Reopen the ZIP with optional evidence selected to load omitted sections. Invalid sections are withheld. Only open reports from a trusted source. These checks cannot establish authenticity. Usage exports omit optional evidence.</p>' + prepare());
  }

  function context() {
    const picker = lpar ? sel("evidenceLpar", members.map((m,i) => [i, m.id + " · " + fmt(m.v) + " MSU"]),
      members.indexOf(lpar), "Evidence LPAR") : "No eligible LPAR";
    return '<section class="panel pad stack"><div class="between cluster"><b>' +
      esc([s.m.usage, s.cpc, scopeName(), stamp(chosen?.hour) + " site time"].join(" · ")) +
      "</b>" + picker + '</div><div class="cluster">' +
      ["capacity", "workloads", "jobs", "costs", "scenarios"].filter(key => key !== s.view)
        .map(key => btn("nav:" + key, views[key][0], views[key][1], "btn compact")).join("") +
      "</div></section>";
  }

  function table(title, columns, rows, controls = "", showPager = true) {
    const size = 100, pages = Math.ceil(rows.length / size), page = Math.min(s.evidencePage || 0, Math.max(0, pages - 1));
    const pager = pages > 1 && showPager ? sel("evidencePage", Array.from({length: pages}, (_, i) =>
      [i, "Page " + (i + 1) + " of " + pages]), page, "Evidence page") : "";
    return '<section class="panel"><div class="head tablehead cluster"><h2>' + title + "</h2>" + controls + pager +
      '</div><div class="scroll"><table class="responsive"><thead><tr>' +
      columns.map(name => "<th>" + name + "</th>").join("") + "</tr></thead><tbody>" +
      rows.slice(page * size, (page + 1) * size).map(values => "<tr>" + values.map((value, i) =>
        '<td data-label="' + columns[i] + '">' + esc(value ?? "—") + "</td>").join("") + "</tr>").join("") +
      "</tbody></table></div>" + (!rows.length ? '<p class="pad">No matching rows. Missing measurements are unknown.</p>' : "") + "</section>";
  }

  function activity() {
    const header = heading(views[s.view][0]) + scopeBar(hourSelect()) + context();
    if (s.view === "jobs") return header + jobTable();
    if (evidence?.rollup && lpar) {
      const rows = WorkbenchView.workloadRows(evidence.rollup, s.cpc, chosen.hour, [lpar.id]);
      return header + note("SMF 72-3 · Captured GP seconds",
        "Measured across the selected LPAR for this hour. Workloads can serve multiple products. These seconds do not allocate product MSU or charges. A dash means unavailable.") +
        (!rows.length ? note("No SMF 72-3 match for this LPAR and hour",
          "Choose another measured hour or partition. Check the SID map and time alignment of 70-1 and 72-3 records. Missing activity does not mean zero CPU.", true) : "") +
        table("Hourly WLM activity", ["Workload", "GP seconds", "LPAR", "Hour UTC", "Sysplex", "Policy", "Evidence"],
          rows.map(r => [r.name, r.seconds, r.lpar, stamp(r.utc), r.sysplex, r.policy, r.reason || "Measured"])) +
        (rows.some(r => r.reason) ? note("Check coverage", "Check SMF 70-1 and 72-3 intervals, writer identity and local clock alignment.", true) : "");
    }
    const remedy = note(lpar ? "Hourly WLM · " + state("rollup") : "No eligible LPAR",
      !lpar ? "Pick a measured hour and active partition." :
        state("rollup") === "Not loaded" ? "Reopen the report ZIP with Include WLM and Job/STC identifiers selected." :
        (native ? "Use History to explore SMF 72-3 directly. For a one-time report, open Advanced settings and " : "For a report, ") +
        "analyze matching SMF 70-1 and 72-3 with Include WLM workloads enabled.", true);
    const inventory = evidence?.inventory;
    return header + remedy + (inventory?.length ?
      note("Entire capture · workloads.csv", "Counts include all systems and hours. This inventory has no CPC or LPAR link. Overlapping report classes are separate from service classes. Selection filters above do not apply.") +
      table("WLM inventory · " + inventory.reduce((n, item) => n + item.rows, 0) + " records",
        ["Workload", "Class type", "Sysplex", "Policy", "Rows"], inventory.map(({key: [plex, policy, workload, type], rows}) =>
          [workload, type, plex, policy, rows])) : "") + prepare();
  }

  function jobTable() {
    const choices = (evidence?.jobs || []).filter(w => w.cpc === s.cpc && w.hour >= s.m.period_start && w.hour < s.m.period_end_exclusive);
    const window = choices.find(w => w.product === s.products[s.prod] && w.hour === chosen?.hour);
    if (!window || !lpar) {
      const title = s.prod < 0 ? "Select a product" : "No window for this selection";
      return note(title + " · Job/STC evidence · " + state("jobs"),
        "Include WLM and Job/STC identifiers on import. For new analysis use SMF 30-2/3, a SID map and Include Job/STC peak windows. Add the selected site hour under Additional Job/STC hours for a non-peak window.", true) +
        (choices.length ? card("Prepared windows for this CPC and usage month", '<div class="cluster">' +
          choices.map(w => btn("jobWindow:" + evidence.jobs.indexOf(w), esc(w.product + " · " + stamp(w.hour)), "", "btn compact", "Inspect " + w.product + " at " + stamp(w.hour))).join("") + "</div>") : "") + prepare();
    }
    const filter = sel("jobFilter", [["all", "All runs"], ["JOB", "Jobs · JOB prefix"], ["STC", "Started tasks · STC prefix"]],
      s.jobFilter, "JES ID filter");
    const runs = window.jobs.filter(run => run.lpar === lpar.id &&
      (s.jobFilter === "all" || run.jes_id.startsWith(s.jobFilter)));
    return note("SMF 30 · " + stamp(window.start) + " to " + stamp(window.end) + " exclusive",
      "Four site hours on the selected product’s contributing LPAR. All identified runs are in scope, including earlier activity. Product membership does not establish which job used the product. Capture completeness is unknown. A dash means unavailable.") +
      table("Selected hour · " + stamp(window.hour), ["Job/STC", "CPT seconds", "CPS seconds", "JES ID", "SID", "Reader start · local", "Matched WLM"],
        runs.map(run => {
          const cell = run.by_hour[3];
          return [run.job, cell.cpt_seconds, cell.cps_seconds, run.jes_id || "—", run.sid, run.reader_start_local, cell.workload];
        }), filter) +
      '<details class="stack"><summary>Four-hour run detail · CPT / CPS seconds</summary>' +
      table("Site time · by run", ["Job/STC", "JES ID", "SID", "Reader start · local", ...window.jobs[0]?.by_hour.map(h => stamp(h.hour)) || []],
        runs.map(run => [run.job, run.jes_id || "—", run.sid, run.reader_start_local,
          ...run.by_hour.map(h => (h.cpt_seconds ?? "—") + " / " + (h.cps_seconds ?? "—"))]), "", false) + "</details>" +
      note("Workload matching", "Matched WLM labels require the Job/STC runs to WLM workload map and corroborating hourly evidence. An unresolved run has no assigned workload.");
  }

  function historyCosts() {
    const {products, counts, truncated} = historyActivity;
    const registered = products.length
      ? "Registration groups across all systems and dates in this History selection. " +
        (truncated.products ? "The returned list is incomplete. " : "") +
        "Registration alone does not establish licensed usage or a price."
      : counts.products ? "SMF 89 observations contain no registrations in this selection."
      : "No SMF 89 observations. Check the History date range and product registration coverage.";
    return card("Usage month · " + esc(scopeName()),
      row("Measured hours", fmt(stats.n) + " / " + fmt(s.m.expected_hours)) +
      row("Observed peak", stats.max == null ? "Unavailable" : fmt(stats.max, 4) + " MSU") +
      row("First peak · site time", stamp(stats.peaks[0]?.hour)) +
      row("Charge", "Unavailable")) +
      (tableRows.length ? table("Product usage · " + esc(s.cpc),
        ["Product", "Measured hours", "Observed peak MSU", "First peak · site time"],
        tableRows.map(r => [r.name, fmt(r.n), fmt(r.max, 4), stamp(r.peaks[0]?.hour)])) :
        note("No modeled products", "To calculate product peaks, analyze saved History with a site model and product activity.")) +
      card("SMF 89 · " + fmt(counts.products) + " observations",
        '<p class="small">' + registered + "</p>" +
        products.slice(0, 5).map(r => row(esc(r.product + " · " + r.sid), stamp(r.hour))).join(""),
        link("registrations", "Review registrations")) +
      note("No linked pricing", "SMF does not supply contract charges. To review billing separately, open a report ZIP with contract amounts selected. Missing amounts are unknown.") +
      '<div class="cluster">' + link("import", "Open report ZIP") + link("nav:history", "Review saved History") + "</div>";
  }

  function costs() {
    const header = heading("Cost analysis") + scopeBar(hourSelect()) + context();
    if (historyActivity) return header + historyCosts();
    const usage = header + note("Usage month · No linked rate", "Usage selection is retained for investigation. Supplied contract charges are independent of the usage month, CPC, product and LPAR. No product price is inferred from usage.");
    const contract = evidence?.contract;
    if (!contract) return usage + note("Contract · " + state("contract"),
      "Reopen the ZIP with contract amounts selected, or enable cost amounts and provide the contract JSON and billing CSV in Analyze files. Missing amounts are unknown.", true) + prepare();
    const index = Math.max(0, contract.months.findIndex(m => m.month === s.billingMonth));
    const month = contract.months[index], detail = evidence.itemized?.[index];
    const money = value => value === null ? "Unavailable" : value + " " + contract.currency;
    const status = key => key === "actual" ? "Actual" : key === "projected" ? "Supplied projection" : "Unavailable";
    return usage + StudioBilling({contract, itemized: evidence.itemized, index, settings: s.billing,
      esc, card, row, sel, link, note}) + card("Billing month · " + esc(contract.solution),
      row("Budget", esc(money(month.budget))) + row("Charge status", status(month.status)) +
      row("Charge", esc(money(month.charge))) + row("Variance · charge minus budget", esc(money(month.variance))),
      sel("evidenceBilling", contract.months.map(m => m.month), month.month, "Billing month")) +
      (detail ? card("Product reconciliation · " + detail.result.replaceAll("_", " "),
        row("Known itemized subtotal", esc(money(detail.subtotal))) +
        row("Unallocated residual", esc(money(detail.residual))) +
        '<p class="sub">Residual equals the control charge less known items. Unknown amounts and products with no itemization remain unresolved.</p>') +
        table("Billing products", ["Product", "Source", "Amount", "Status"],
          detail.products.map(p => [p.product, status(p.charge_source), money(p.value), p.state.replaceAll("_", " ")])) :
        note("Product charges · " + state("itemized"), "Include product charge evidence CSV with the contract inputs for reconciliation."));
  }
  return {summary, context, activity, costs};
}
