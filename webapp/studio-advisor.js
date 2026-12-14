"use strict";
// Fixed hourly membership, one constant whole-percent reduction per alternative.
globalThis.StudioAdvisor = (() => {
  const D = WorkbenchView;
  const { measurements, reduction } = StudioOptimization;

  // Give the initial target two significant digits and round toward a lower peak.
  function suggestedTarget(peak) {
    const aim = peak * 95n / 100n;
    const unit = 10n ** BigInt(Math.max(0, String(aim).length - 2));
    return D.decimal(aim / unit * unit);
  }

  // Fixed-point percentage calculations need two spare decimal places.
  function supportsPercent(row) {
    // Without roster order, the cut must also stay exact at the sum's precision.
    const divisor = row.orderUnknown ? row.unit * 100n : 100n;
    for (const term of row.terms.values()) if (term % divisor !== 0n) return false;
    return true;
  }

  function isComplete(scope, month) {
    const { rows, unverifiedHours, duplicateHours } = scope;
    const start = Date.parse(month.period_start + "Z");
    return rows.length > 0 && !scope.partialExclusionHours && !unverifiedHours && !duplicateHours &&
      rows.length === month.expected_hours && rows.every((row, i) =>
        Date.parse(row.hour + "Z") === start + i * 3600000 && supportsPercent(row));
  }

  // After full coverage checks, identical ordered replays can share a
  // calculation. Keep the earliest occurrence for first-peak reporting.
  function peakRows(rows) {
    const seen = new Set();
    return rows.filter(({ replay, total, unit, terms }) => {
      if (!replay) return true;
      const key = JSON.stringify([String(total), String(unit), Array.from(terms, ([id, n]) => [id, String(n)])]);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  function evaluate(scope, month, input, maximum) {
    const { rows } = scope;
    const complete = isComplete(scope, month);
    const target = /^\d{1,16}(?:\.\d{1,64})?$/.test(input) ? input : null;
    const maxCut = /^\d{1,3}$/.test(maximum) && +maximum <= 100 ? +maximum : null;
    const observed = rows.length ? D.decimal(rows.reduce((top, r) => r.total > top ? r.total : top, 0n)) : null;
    const result = { complete, target, maxCut, observed, best: null, ranked: [], blocked: [] };
    if (!complete || target === null || maxCut === null) return result;
    const goal = D.scaledMsu(target);
    if (D.scaledMsu(observed) <= goal) return { ...result, met: true };

    const searchRows = peakRows(rows);
    const ids = new Set(searchRows.flatMap(r => [...r.terms.keys()]));
    for (const id of ids) {
      let low = 0, high = maxCut;
      let choice = reduction(searchRows, id, high);
      if (D.scaledMsu(choice.scenario) > goal) {
        result.blocked.push({ id, percent: high, ...choice });
        continue;
      }
      // Each replay step is monotone. Zero fails and high meets the goal.
      while (high - low > 1) {
        const mid = Math.floor((low + high) / 2);
        const attempt = reduction(searchRows, id, mid);
        if (D.scaledMsu(attempt.scenario) <= goal) {
          choice = attempt;
          high = mid;
        } else low = mid;
      }
      result.ranked.push({ id, percent: high, ...choice });
    }
    result.ranked.sort((a, b) => a.percent - b.percent || a.id.localeCompare(b.id, "en"));
    result.blocked.sort((a, b) => {
      const diff = D.scaledMsu(a.scenario) - D.scaledMsu(b.scenario);
      return diff === 0n ? a.id.localeCompare(b.id, "en") : diff > 0n ? 1 : -1;
    });
    result.best = result.ranked[0] ?? null;
    return result;
  }

  function message(ctx) {
    const { esc, time, rows, month, duplicateHours, unverifiedHours, complete, target, maxCut,
      observed, best, blocked, met } = ctx;
    if (!complete) return `<div><b>Incomplete evidence</b> · ${rows.length} of ${month.expected_hours} hours reconciled.
      ${duplicateHours ? duplicateHours + " duplicate readings." : ""}
      ${unverifiedHours ? unverifiedHours + " readings could not be verified." : ""}
      ${rows.some(row => !supportsPercent(row)) ? "Unverified reduction. Whole-percent cuts require more decimal precision or a verified partition order for rounding." : ""}
      Each hour needs one verified reading with no active LPAR excluded.</div>`;
    if (target === null) return "Enter a nonnegative MSU target with up to 16 whole and 64 fractional digits.";
    if (maxCut === null) return "Enter a whole percentage from 0 to 100.";
    if (met) return `<div><b>Target already met</b> · No cut needed at ${observed} MSU.</div>`;
    if (best) return `<div><b class="blue">Reduce ${esc(best.id)} by ${best.percent}%</b> · ${observed} → ${best.scenario} MSU
      <p class="small">First modeled peak · ${time(best.first)} · ${rows.length} hours checked</p></div>
      <button type="button" class="btn primary" id="advisor-apply">Apply to model</button>`;
    const floor = blocked[0];
    return `<div><b>No single LPAR meets the target within ${maxCut}%.</b>
      <p>Lowest attainable peak · ${floor.scenario} MSU at ${time(floor.first)} with ${esc(floor.id)} reduced by ${maxCut}%.
      ${floor.drop === "0" ? "The peak stays unchanged." : ""}</p></div>`;
  }

  function render(root, options) {
    const { model, month, cpc, product, s, esc, time, apply } = options;
    const scope = measurements(model, month, cpc, product);
    const peak = scope.rows.reduce((top, r) => r.total > top ? r.total : top, 0n);
    const key = JSON.stringify([s.source, cpc, month.usage, product]);
    if (s.advisor?.key !== key || s.advisor.model !== model)
      s.advisor = { model, key, input: suggestedTarget(peak), maximum: "20" };
    const state = s.advisor;
    root.innerHTML = `<section class="panel pad stack">
      <div class="head"><h2>Peak advisor</h2><span class="badge">Usage only</span></div>
      <div class="cluster advisor-controls">
        <label>Target peak (MSU)<input id="advisor-target" type="text" inputmode="decimal" value="${esc(state.input)}"></label>
        <label>Maximum cut (%)<input id="advisor-max" type="text" inputmode="numeric" value="${esc(state.maximum)}"></label>
        <p class="small grow">Find the smallest whole-percent cut to one LPAR across all hours.</p>
      </div>
      ${scope.partialExclusionHours ? `<p>Partial EXCLUDE89 exclusions in ${scope.partialExclusionHours} hours. Results cover eligible LPARs only.</p>` : ""}
      <div class="cluster between" id="advisor-result" role="status"></div>
      <details id="advisor-options"><summary>Compare LPARs and limiting hours</summary><div class="scroll"></div></details>
      </section><div id="advisor-window"></div><div id="advisor-products"></div><div id="advisor-history"></div>`;
    const find = id => root.querySelector("#advisor-" + id);
    function update() {
      state.input = find("target").value;
      state.maximum = find("max").value;
      const ctx = { ...options, ...scope, ...evaluate(scope, month, state.input, state.maximum) };
      find("target").setAttribute("aria-invalid", ctx.target === null);
      find("max").setAttribute("aria-invalid", ctx.maxCut === null);
      find("result").innerHTML = message(ctx);
      if (ctx.best) find("apply").onclick = () => apply(ctx.best);
      const details = find("options");
      details.hidden = !ctx.ranked.length && !ctx.blocked.length;
      const row = (r, feasible) => `<tr><td>${esc(r.id)}</td><td>${feasible ? r.percent + "%" : "Blocked"}</td>
        <td>${r.scenario}${r.drop === "0" ? " · unchanged" : ""}</td><td>${time(r.first)}</td>
        <td>${feasible ? `<button type="button" class="btn compact" aria-label="Apply ${esc(r.id)} at ${r.percent}%">Apply</button>` : ""}</td></tr>`;
      details.querySelector(".scroll").innerHTML = `<p class="small">Smallest cuts first. Ties are alphabetical. Blocked rows show the peak at the maximum cut.</p>
        <table><thead><tr><th>LPAR</th><th>Required cut</th><th>Peak MSU</th><th>First peak</th><th>Model</th></tr></thead>
        <tbody>${ctx.ranked.map(r => row(r, true)).join("")}${ctx.blocked.map(r => row(r, false)).join("")}</tbody></table>`;
      details.querySelectorAll("button").forEach((button, i) => button.onclick = () => apply(ctx.ranked[i]));
      globalThis.StudioAdvisorWindow?.render(find("window"), ctx);
      globalThis.StudioAdvisorProducts?.render(find("products"), ctx);
      globalThis.StudioAdvisorHistory?.render(find("history"), ctx);
    }
    find("target").oninput = find("max").oninput = update;
    update();
  }

  return { render, evaluate, isComplete, peakRows };
})();
