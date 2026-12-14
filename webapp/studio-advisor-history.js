"use strict";
globalThis.StudioAdvisorHistory = (() => {
  const D = WorkbenchView;

  // Walk consecutive usage labels, including holes, without applying browser DST.
  function label(usage, offset) {
    const date = new Date(usage + "-01T00:00:00Z");
    date.setUTCMonth(date.getUTCMonth() + offset);
    return date.toISOString().slice(0, 7);
  }

  function replay({ model, month, cpc, product }, id, percent, count) {
    const basis = month.usage_period;
    const suffix = basis === "bmc" ? "-02T00:00:00" : "-01T00:00:00";
    return Array.from({ length: count }, (_, i) => {
      const usage = label(month.usage, i + 1 - count);
      const periods = model.monthly.filter(m => m.usage === usage);
      if (!periods.length) return { usage, reason: "Missing usage period" };
      if (periods.length > 1) return { usage, reason: "Duplicate usage period" };
      const m = periods[0];
      const start = usage + suffix, end = label(usage, 1) + suffix;
      const expected = (Date.parse(end + "Z") - Date.parse(start + "Z")) / 3600000;
      if (!["bmc", "calendar"].includes(basis) || m.usage_period !== basis || m.period_start !== start ||
          (m.period_end_exclusive ?? end) !== end || m.expected_hours !== expected)
        return { usage, reason: "Inconsistent usage clock" };
      const period = { usage, start, endExclusive: end, expected };
      const hours = model.hours.filter(h => h.cpc === cpc && h.hour >= start && h.hour < end);
      if (!hours.length) return { ...period, reason: "CPC absent" };
      if (product !== null) {
        const reasons = new Set();
        for (const { product_exclusions: decisions } of hours) {
          if (!decisions || !Object.hasOwn(decisions, product)) continue;
          const { status } = decisions[product];
          if (status === "partial" || status === "excluded") reasons.add("EXCLUDE89 exclusions");
          else if (status === "missing_capacity") reasons.add("Missing capacity");
          else if (status !== "no_active_match") reasons.add("Unresolved product activity");
        }
        if (reasons.size) return { ...period, reason: [...reasons].join(", ") };
      }
      const scope = StudioOptimization.measurements(
        model, { ...m, period_end_exclusive: end }, cpc, product);
      const { rows, unverifiedHours, duplicateHours } = scope;
      period.verified = rows.length;
      if (duplicateHours) return { ...period, reason: "Duplicate site hour" };
      if (unverifiedHours) return { ...period, reason: "Unverified totals" };
      if (product !== null && !hours.some(h => Object.hasOwn(h.product_means ?? {}, product)))
        return { ...period, reason: "Product absent or unresolved" };
      if (rows.length !== expected) {
        const reasons = [];
        if (hours.length !== expected) reasons.push("Incomplete coverage");
        if (hours.some(h => !h.complete)) reasons.push("Missing capacity");
        if (product !== null && hours.some(h => h.complete && (
          !Object.hasOwn(h.product_means ?? {}, product) ||
          !Object.hasOwn(h.active_product_lpars ?? {}, product)
        ))) reasons.push("Unresolved product activity");
        return { ...period, reason: reasons.join(", ") || "Incomplete coverage" };
      }
      if (!StudioAdvisor.isComplete(scope, m))
        return { ...period, reason: "Unverified precision or site hours" };
      if (!rows.some(r => r.terms.has(id))) return { ...period, reason: "LPAR absent from scope" };
      const change = StudioOptimization.reduction(rows, id, percent);
      const limiting = rows.find(r => r.hour === change.first);
      return { ...period, ...change, contributionAtLimit: D.decimal(limiting.terms.get(id) ?? 0n) };
    });
  }

  function score(periods, target) {
    const goal = D.scaledMsu(target);
    let worst = null, hits = 0, reliable = 0;
    const byHour = new Map();
    const months = periods.map(row => {
      if (row.reason) return row;
      reliable++;
      const hour = row.first.slice(11, 16);
      byHour.set(hour, (byHour.get(hour) ?? 0) + 1);
      const diff = D.scaledMsu(row.scenario) - goal;
      if (diff <= 0n) hits++;
      else if (!worst || diff > D.scaledMsu(worst.excess))
        worst = { usage: row.usage, first: row.first, excess: D.decimal(diff) };
      return { ...row, met: diff <= 0n };
    });
    const recurrence = [...byHour].filter(([, n]) => n > 1).map(([hour, count]) => ({ hour, count }));
    return { months, hits, reliable, worst, recurrence };
  }

  function render(root, ctx) {
    const { s, month, rows, best, cpc, product, target, maxCut, esc, sel, time } = ctx;
    const state = s.advisor.history ??= { count: 3, mode: "best", open: false };
    root.innerHTML = `<details class="panel pad" ${state.open ? "open" : ""}>
      <summary>Test a reduction across usage months</summary><div class="stack"></div></details>`;
    const details = root.querySelector("details"), body = details.querySelector(".stack");
    const find = name => body.querySelector("#history-" + name);

    function controls() {
      if (target === null || maxCut === null) {
        body.textContent = "Enter a valid target and maximum cut in Peak advisor.";
        return;
      }
      const ids = [...new Set(rows.flatMap(r => [...r.terms.keys()]))].sort();
      if (!ids.length) {
        body.textContent = "No verified partitions to replay.";
        return;
      }
      state.id ??= best?.id ?? ids[0];
      state.cut ??= String(best?.percent ?? maxCut);
      const custom = !best || state.mode === "custom";
      body.innerHTML = `<p class="small">Through ${esc(month.usage)} · Same CPC and product scope. Hold membership fixed at each site hour and reduce one LPAR’s R4HA by the same percentage. Historical test only.</p>
        <div class="cluster advisor-controls">
        ${best ? sel("history-choice", [["best", "Advisor · " + best.id + " · " + best.percent + "%"], ["custom", "Custom reduction"]], state.mode, "Replay option") : ""}
        ${custom ? sel("history-lpar", ids, state.id, "Replay LPAR") +
          `<label>Cut (%)<input id="history-cut" type="text" inputmode="numeric" value="${esc(state.cut)}"></label>` : ""}
        ${sel("history-months", [1, 2, 3, 6, 12].map(n => [n, n + (n === 1 ? " month" : " months")]), state.count, "Usage months")}
        </div><div id="history-result" role="status" class="stack" style="overflow-wrap:anywhere"></div>`;
      if (best) find("choice").onchange = e => { state.mode = e.target.value; controls(); };
      if (custom) {
        find("lpar").onchange = e => { state.mode = "custom"; state.id = e.target.value; update(); };
        find("cut").oninput = e => { state.mode = "custom"; state.cut = e.target.value; update(); };
      }
      find("months").onchange = e => { state.count = Number(e.target.value); update(); };
      function update() {
        const id = custom ? state.id : best.id;
        const percent = custom ? Number(state.cut) : best.percent;
        const result = find("result");
        if (custom && (!/^\d{1,3}$/.test(state.cut) || percent > maxCut)) {
          result.textContent = `Enter a whole percentage from 0 to ${maxCut}.`;
          return;
        }
        // Advisor state is scoped to one report, CPC, product and ending month.
        const key = JSON.stringify([id, percent, state.count]);
        if (key !== state.key) {
          state.periods = replay(ctx, id, percent, state.count);
          state.key = key;
        }
        const review = score(state.periods, target);
        const { hits, reliable, months, worst, recurrence } = review;
        const repeated = recurrence.map(r => r.hour + " in " + r.count + " months").join(", ");
        result.innerHTML = `<p><b>${reliable ? hits + " of " + reliable + " reliable months met the " + target + " MSU target" : "No reliable months"}</b> · ${months.length - reliable} withheld.
          ${worst ? "Largest miss · " + worst.excess + " MSU above target in " + esc(worst.usage) + " at " + time(worst.first) + "." : ""}</p>
          ${reliable > 1 ? `<p class="small">Recurring first peak times · ${repeated || "none"}. Each month counts once, at the earliest modeled maximum.</p>` : ""}
          <div class="scroll"><table><thead><tr><th>Usage month</th><th>Result</th><th>Verified hours</th><th>Observed MSU</th><th>Modeled MSU</th><th>First modeled peak</th><th>LPAR MSU before cut at that hour</th></tr></thead>
          <tbody>${months.map(r => `<tr><td>${esc(r.usage)}</td><td>${r.reason ? "Withheld · " + r.reason : r.met ? "Met" : "Missed"}</td>
            <td>${r.verified == null ? "—" : r.verified + " / " + r.expected}</td><td>${r.observed ?? "—"}</td><td>${r.scenario ?? "—"}</td>
            <td>${time(r.first)}</td><td>${r.contributionAtLimit ?? "—"}</td></tr>`).join("")}</tbody></table></div>
          <div class="cluster"><button type="button" class="btn compact" id="history-save">Export review JSON</button>
          <span class="small">Includes CPC, product and LPAR names.</span></div>`;
        find("save").onclick = () => {
          const packet = { source: s.source === 3 ? "local" : "synthetic", cpc, product, id, percent,
            selection: custom ? "custom" : "advisor", target, maxCut, through: month.usage, lookback: state.count,
            usagePeriod: month.usage_period, units: "MSU", timestamps: "site-local",
            assumptions: "Proportional R4HA cut at every hour with fixed membership. First tied maximum. Only complete verified months without exclusions count.",
            ...review };
          const link = document.createElement("a");
          link.href = URL.createObjectURL(new Blob([JSON.stringify(packet, null, 2)], { type: "application/json" }));
          link.download = "peak-review-" + month.usage + ".json";
          link.click();
          setTimeout(() => URL.revokeObjectURL(link.href), 2000);
        };
      }
      update();
    }
    details.ontoggle = () => {
      state.open = details.open;
      if (details.open && !body.childElementCount) controls();
    };
    if (state.open) controls();
  }
  return { render, replay, score };
})();
