"use strict";
// Reduction sensitivity uses reported R4HA. Physical work is shifted only by the GP planner.
globalThis.StudioOptimization = (() => {
  const D = WorkbenchView;

  function measurements(model, month, cpc, product) {
    const hours = D.observedHours(model, month, cpc, product, null);
    const rows = [], seen = new Set();
    let duplicateHours = 0;
    let partialExclusionHours = 0, unverifiedHours = 0;
    for (const point of hours) {
      if (seen.has(point.hour)) duplicateHours++;
      seen.add(point.hour);
      const reading = D.reconcileHour(point);
      if (reading?.total == null) {
        if (point.value != null) unverifiedHours++;
        continue;
      }
      if (point.exclusionStatus === "partial") partialExclusionHours++;
      rows.push({ hour: point.hour, total: reading.total, terms: reading.contributions,
        replay: reading.replay, unit: reading.unit, orderUnknown: point.cpcOrder === null,
        exclusionStatus: point.exclusionStatus });
    }
    rows.sort((a, b) => a.hour.localeCompare(b.hour));
    return { rows, partialExclusionHours, unverifiedHours, duplicateHours };
  }

  function readings(model, month, cpc, product) {
    return measurements(model, month, cpc, product).rows;
  }

  // Multiply as integers, reject amounts above the supported cent limit and round half up once.
  function estimateAmount(drop, rate) {
    if (!/^\d{1,9}(\.\d{1,6})?$/.test(rate)) return null;
    const [units, fraction = ""] = rate.split(".");
    const multiplier = BigInt(units + fraction);
    if (!multiplier) return null;
    const numerator = D.scaledMsu(drop) * multiplier * 100n;
    const denominator = D.scaledMsu("1") * 10n ** BigInt(fraction.length);
    if (numerator > BigInt(Number.MAX_SAFE_INTEGER) * denominator) return null;
    const cents = (numerator + denominator / 2n) / denominator;
    return (cents / 100n).toLocaleString("en-US") + "." + String(cents % 100n).padStart(2, "0");
  }

  // Count all tied daily high hours, including all ties for third place.
  function dailyHighs(rows) {
    const peaks = new Map();
    for (const { hour, total } of rows) {
      const day = hour.slice(0, 10);
      if (total > (peaks.get(day) ?? -1n)) peaks.set(day, total);
    }
    return rows.filter(({ hour, total }) => total === peaks.get(hour.slice(0, 10)));
  }

  function recurring(windows) {
    const counts = new Map();
    for (const { terms } of windows) {
      const third = [...terms.values()].sort((a, b) => a === b ? 0 : a > b ? -1 : 1)[2] ?? 0n;
      for (const [id, value] of terms)
        if (value > 0n && value >= third) counts.set(id, (counts.get(id) ?? 0) + 1);
    }
    return counts;
  }

  function reduction(rows, id, percent, visit = null) {
    let before = 0n, after = -1n, first = null, affected = false;
    const retained = BigInt(100 - percent);
    for (const { hour, total, terms, replay, unit } of rows) {
      const term = terms.get(id) ?? 0n;
      if (term > 0n) affected = true;
      // Subtract only from exact sums. A percentage can itself introduce
      // additional significant digits, requiring the same ordered replay.
      const reduced = term * retained / 100n;
      const value = term === reduced ? total : replay || (unit && reduced % unit)
        ? D.rosterSum(terms, undefined, new Map([[id, reduced]]))
        : total - term + reduced;
      visit?.(hour, total, value, term, reduced);
      if (total > before) before = total;
      if (value > after) {
        after = value;
        first = hour;
      }
    }
    if (!first || after < 0n) return null;
    return { affected, observed: D.decimal(before), scenario: D.decimal(after), first, drop: D.decimal(before - after) };
  }

  function compare(rows, ids, percent) {
    const highs = dailyHighs(rows);
    const counts = recurring(highs);
    const alternatives = ids.map(id => ({
      id, highHours: counts.get(id) ?? 0, ...reduction(rows, id, percent),
    })).filter(row => row.first).sort((a, b) => {
      const diff = D.scaledMsu(b.drop) - D.scaledMsu(a.drop);
      return diff === 0n ? b.highHours - a.highHours : diff > 0n ? 1 : -1;
    });
    return { alternatives, highs };
  }

  function jobCounts(windows) {
    // Aggregate distinct runs by name within each prepared product window, never across LPARs.
    return recurring(windows.map(({ jobs }) => {
      const terms = new Map();
      for (const job of jobs) {
        const id = JSON.stringify([job.lpar, job.sid, job.job]);
        for (const row of job.by_hour) {
          const gp = D.scaledMsu(row.observed_gp_msu);
          if (gp != null) terms.set(id, (terms.get(id) ?? 0n) + gp);
        }
      }
      return { terms };
    }));
  }

  function render(root, { model, s, selected, chosen, row, summary, jobs, historyActivity, openShift, esc, fmt, time, card, sel, shift, btn }) {
    const product = s.products[s.prod] ?? null;
    const month = { ...s.m, period_end_exclusive: s.m.period_end_exclusive ?? shift(s.m.period_start, s.m.expected_hours) };
    const scope = measurements(model, month, s.cpc, product);
    const { rows, partialExclusionHours, unverifiedHours } = scope;
    const percent = s.limit ?? 10;
    const ids = [...new Set(rows.flatMap(row => [...row.terms.keys()]))];
    const { alternatives, highs } = compare(rows, ids, percent);
    const current = alternatives.find(r => r.id === selected);
    if (!current) {
      summary.textContent = "Unverified readings.";
      root.textContent = "Cannot verify source precision or partition order for comparison.";
      return;
    }
    const table = (headers, data) => `<div class="scroll"><table><thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${data.map(row => `<tr>${row.map(cell => `<td>${esc(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    const num = n => fmt(Number(n), 4);
    summary.innerHTML = row(unverifiedHours ? "Verified peak" : "Observed peak", num(current.observed) + " MSU") +
      row("Recalculated peak", num(current.scenario) + " MSU") +
      row("First new peak", time(current.first)) +
      row("Peak reduction", num(current.drop) + " MSU");
    if (unverifiedHours) summary.innerHTML +=
      `<p class="small">Reported hours omitted: ${unverifiedHours}. The partition totals could not be verified at source precision. The verified peak may differ from the reported peak.</p>`;
    if (partialExclusionHours) summary.innerHTML +=
      `<p class="small">Hours with partial EXCLUDE89 exclusions: ${partialExclusionHours}. Only eligible LPARs contribute.</p>`;
    const expected = month.expected_hours;
    const affected = [];
    let unverified = 0;
    for (const name of s.products) {
      const { rows: points, partialExclusionHours, unverifiedHours } =
        name === product ? scope : measurements(model, month, s.cpc, name);
      const change = reduction(points, selected, percent);
      if (change?.affected) affected.push({ product: name, hours: points.length, partialExclusionHours, unverifiedHours, ...change });
      else if (points.length !== expected) unverified++;
    }
    // A known eligible subtotal can still omit active LPARs under EXCLUDE89.
    const canPrice = product != null && rows.length === expected &&
      rows.every(r => !r.exclusionStatus || r.exclusionStatus === "no_active_match");
    const assumptions = canPrice
      ? '<label class="small">Optional flat rate per peak MSU for this product <input id="opt-rate" type="number" min="0" step="any" placeholder="Usage only"></label>' + sel("opt-currency", ["USD", "EUR", "GBP"], "USD", "Estimate currency") + '<p class="small" id="opt-amount" role="status"></p>'
      : '<p class="small">Usage only. A flat-rate estimate requires complete hourly product coverage with no active LPARs excluded.</p>';
    root.innerHTML = card("Compare partition reductions",
      `<p class="small">Each alternative reduces one partition by ${percent}% across the same ${rows.length} of ${expected} hours. Largest peak decrease first. High hours count top-three positive contributions at ${highs.length} observed daily peak hours, including ties. Values shown to four decimals. The export includes partition and product names but omits financial estimates.</p>` +
      table(["Partition", "High hours", "Observed MSU", "What-if MSU", "Decrease MSU", "First new peak"],
        alternatives.map(r => [r.id, r.highHours, num(r.observed), num(r.scenario), num(r.drop), time(r.first)])) + assumptions,
      '<button type="button" class="btn compact" id="opt-save">Export usage JSON</button>') +
      card("Products with measured usage on " + esc(selected),
        `<p class="small">Membership stays fixed at each hour. Coverage is out of ${expected} hours. Product changes can overlap. ${unverified ? unverified + " other product scopes lack complete evidence." : ""}</p>` +
        (affected.length ? table(["Product", "Verified hours", "Partial exclusions", "Unverified hours", "Observed MSU", "What-if MSU", "Decrease MSU", "First new peak"],
          affected.map(r => [r.product, r.hours, r.partialExclusionHours, r.unverifiedHours, num(r.observed), num(r.scenario), num(r.drop), time(r.first)])) : "No eligible product observations.")) +
      '<div id="opt-shift"></div>';
    const find = selector => root.querySelector(selector);
    if (canPrice) {
      const input = find("#opt-rate");
      input.oninput = () => {
        const rate = input.value;
        const amount = input.validity.valid ? estimateAmount(current.drop, rate) : null;
        const currency = find("#opt-currency").value;
        find("#opt-amount").textContent = amount != null
          ? `${selected} · ${current.drop} MSU decrease × ${rate} ${currency}/MSU ≈ ${amount} ${currency}. Illustrative only. Contract tiers and minimums are excluded.`
          : input.value || input.validity.badInput ? "Use a positive rate up to nine digits and six decimal places within the supported amount range." : "Usage only.";
      };
      find("#opt-currency").onchange = input.oninput;
      input.oninput();
    }
    find("#opt-save").onclick = () => {
      const payload = { scenario: "Hypothetical R4HA reduction, fixed membership by hour", usage: month.usage,
        source: s.source === 3 ? "local" : "synthetic", cpc: s.cpc, product, percent, selected,
        usagePeriod: month.usage_period, periodStart: month.period_start, periodEndExclusive: month.period_end_exclusive,
        observedHours: rows.length, expectedHours: expected, partialExclusionHours, unverifiedHours,
        dailyPeakHours: highs.map(row => row.hour),
        units: "MSU", timestamps: "site-local", alternatives, selectedProducts: affected };
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }));
      link.download = "peak-alternatives-" + month.usage + ".json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    };

    const targets = new Set(highs.map(row => row.hour));
    if (historyActivity) {
      // Hourly inventory spans every SID. It cannot supply mapped planner runs.
      const preview = (key, title, columns, cells) => {
        const rows = historyActivity[key].filter(r => targets.has(r.hour));
        const message = historyActivity.truncated[key] ? "History detail is truncated. Matches may be missing." :
          !historyActivity.counts[key] ? "No interval rows in this selection. Review record coverage in History." :
          !rows.length ? "No intervals start in these hours. Review the full selection and check site times." : "";
        return card(title, (message ? '<p class="small">' + message + "</p>" : "") +
          (rows.length ? table(["Site hour", "SID", ...columns], rows.slice(0, 5).map(r =>
            [time(r.hour), r.sid, ...cells(r)])) : ""),
          btn("nav:" + key, "Review " + key, "", "btn compact"));
      };
      find("#opt-shift").innerHTML = card("History activity at observed daily highs",
        '<p class="small">Up to five groups per source, matched by local start hour across all systems. A shared hour does not link activity to the selected CPC, partition or product. Missing counters are shown as a dash. Shifting work requires individual runs mapped to partitions and workloads.</p>') +
        preview("jobs", "SMF 30-2/3 · Jobs and STCs", ["Job/STC", "JES ID", "CPU seconds"],
          r => [r.job, r.job_id || "—", fmt(r.cpu_seconds, 4)]) +
        preview("workloads", "SMF 72-3 · WLM", ["Workload", "Class type", "Class", "GP seconds"],
          r => [r.workload, r.class_type, r.class_name, fmt(r.gp_seconds, 4)]);
      return;
    }
    const windows = product == null ? [] : jobs.filter(w => w.cpc === s.cpc && w.product === product &&
      w.hour >= month.period_start && w.hour < month.period_end_exclusive);
    const peaks = windows.filter(w => targets.has(w.hour));
    const counts = [...jobCounts(peaks)].sort((a, b) => b[1] - a[1]);
    const groups = (openShift ? windows : []).flatMap(w => [...new Set(w.candidates.map(c => c.run.lpar))].map(lpar => ({
      hour: w.hour, lpar, candidates: w.candidates.filter(c => c.run.lpar === lpar),
    })));
    const preferred = groups.findIndex(g => g.hour === chosen?.hour && g.lpar === selected);
    const details = counts.length
      ? `<p class="small">Top three job names by known SMF 30 GP service in ${peaks.length} prepared windows ending at daily highs. Includes ties. Coverage may be partial. Presence does not prove product use.</p>` +
        table(["LPAR", "SID", "Job/STC", "High windows"], counts.map(([id, count]) => [...JSON.parse(id), count]))
      : '<p class="small">No measured job contributions at prepared daily highs in this scope.</p>';
    find("#opt-shift").innerHTML = card("Shift measured Job/STC runs", details +
      (groups.length ? `<p class="small">Choose a site-local endpoint and partition. Review mapped runs and enter whole UTC hours in Analysis results. The planner shifts all eligible intervals of selected runs within the planning horizon, including intervals outside the displayed window. It recalculates four-hour GP peaks and can rank and export alternatives. Product membership is initially held fixed. No charges estimated.</p>
      <div class="cluster">${sel("opt-window", groups.map((g, i) => [i, time(g.hour) + " · " + g.lpar + " · " + g.candidates.length + " runs"]), Math.max(0, preferred), "Shift window and partition")}
      <button class="btn" type="button" id="opt-plan">Review shift in Analysis results</button></div>`
        : '<p class="small">Select a product with mapped runs. Analyze files with a site model, SID map, WLM workloads, Job/STC peak windows and a run-to-workload map. Usage copies contain no runs.</p>' + btn("raw", "Analyze files", "", "btn compact")));
    if (groups.length) find("#opt-plan").onclick = () => openShift(model, month.usage, product, groups[find("#opt-window").value]);
  }

  return { render, readings, measurements, reduction, estimateAmount, compare, jobCounts };
})();
