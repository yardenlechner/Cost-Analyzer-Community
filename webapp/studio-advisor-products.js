"use strict";
// Compare the primary advisor's choices before applying one to the reduction model.
globalThis.StudioAdvisorProducts = (() => {
  const D = WorkbenchView;
  const { measurements, reduction, estimateAmount } = StudioOptimization;

  function choices(ctx, scope, ceiling) {
    // Each hourly total is monotone. The larger of the two minimum cuts
    // is the first whole percent that satisfies both limits on this LPAR.
    const other = ceiling === "" ? null :
      StudioAdvisor.evaluate(scope, ctx.month, ceiling, String(ctx.maxCut));
    if (other && other.target === null) return null;
    const minimums = new Map(other?.ranked.map(row => [row.id, row]));
    const results = [];
    // Reuse peak-only rows across LPARs. Explanations still visit every hour.
    let primaryRows, secondaryRows;
    for (const primary of ctx.ranked) {
      const { id } = primary;
      const secondary = minimums.get(id);
      if (other && !other.met && !secondary) continue;
      const percent = Math.max(primary.percent, secondary?.percent ?? 0);
      const peak = percent === primary.percent ? primary :
        reduction(primaryRows ??= StudioAdvisor.peakRows(ctx.rows), id, percent);
      const impact = percent === secondary?.percent ? secondary :
        reduction(secondaryRows ??= StudioAdvisor.peakRows(scope.rows), id, percent);
      results.push({ id, percent, peak: peak.scenario, impact });
    }
    return results.sort((a, b) => {
      const diff = D.scaledMsu(b.impact.drop) - D.scaledMsu(a.impact.drop);
      return diff === 0n ? a.percent - b.percent || a.id.localeCompare(b.id, "en") : diff > 0n ? 1 : -1;
    });
  }

  function explain(rows, choice, time) {
    const { id, percent, impact } = choice;
    const before = D.scaledMsu(impact.observed), after = D.scaledMsu(impact.scenario);
    let oldCount = 0, newCount = 0, common = 0, firstOld, firstNew;
    reduction(rows, id, percent, (hour, total, value, term, reduced) => {
      const detail = () => `${time(hour)} · LPAR contribution ${D.decimal(term)} → ${D.decimal(reduced)} MSU`;
      if (total === before) {
        oldCount++;
        firstOld ??= detail();
      }
      if (value === after) {
        newCount++;
        firstNew ??= detail();
        if (total === before) common++;
      }
    });
    const reason = !impact.affected ? "No positive contribution to this product." :
      before === after ? "The peak stays unchanged." :
      !common ? "The peak shifts to a different hour." :
      common === newCount && common === oldCount ? "The peak stays at the same time." :
      "Some peak hours remain, but the ties change.";
    const count = n => n + (n === 1 ? " peak hour" : " peak hours");
    return `<p><b>${reason}</b> ${count(common)} in common.</p>
      <p class="small">Before · ${count(oldCount)} · first at ${firstOld}<br>
      After · ${count(newCount)} · first at ${firstNew}</p>`;
  }

  function render(root, ctx) {
    const { model, month, cpc, product, s, esc, sel, time, best, complete, maxCut } = ctx;
    const products = s.products.filter(name => name !== product);
    const find = id => root.querySelector("#impact-" + id);
    const previous = find("product")?.value ?? "";
    const open = root.querySelector("details")?.open;
    root.innerHTML = `<details class="panel pad" ${open ? "open" : ""}>
      <summary>Compare another product before applying</summary>
      <div class="stack">
      <p class="small">Check each feasible cut on ${esc(cpc)} in ${esc(month.usage)}. Product membership stays fixed at each hour. Changes can overlap. Do not add product decreases or amounts.</p>
      ${products.length ? sel("impact-product", [["", "Choose another product"], ...products.map((name, i) => [String(i), name])],
        previous, "Comparison product") : "<p>No other products in this scope.</p>"}
      <div id="impact-body" class="stack"></div></div></details>`;
    if (!products.length) return;

    function selectProduct() {
      const body = find("body");
      body.replaceChildren();
      const index = find("product").value;
      if (index === "") return;
      if (ctx.met) {
        body.textContent = `The primary target is already met. If ${products[index]} needs a reduction, choose it as the primary product and set its target.`;
        return;
      }
      if (!complete || !best) {
        body.textContent = "Choose a primary target with a feasible cut and complete, unexcluded evidence first.";
        return;
      }
      const name = products[index];
      const scope = measurements(model, month, cpc, name);
      if (!StudioAdvisor.isComplete(scope, month)) {
        body.textContent = `Comparison unavailable for ${name}. ${scope.rows.length} of ${month.expected_hours} hours verified. Hours with partial EXCLUDE89 exclusions · ${scope.partialExclusionHours}. ${scope.unverifiedHours} unverified and ${scope.duplicateHours} duplicate readings. Each hour needs one verified reading with no active LPAR excluded.`;
        return;
      }
      const input = (id, label) => `<label>${label}<input type="text" inputmode="decimal" id="impact-${id}" autocomplete="off" placeholder="Optional"></label>`;
      body.innerHTML = `<div class="cluster advisor-controls">
        ${input("limit", "Second peak limit (MSU)")}
        ${input("rate", "Comparison rate per peak MSU")}
        ${sel("impact-currency", ["USD", "EUR", "GBP"], "USD", "Comparison currency")}
        </div><div id="impact-results" class="stack"></div>`;
      function update() {
        const limit = find("limit"), result = find("results");
        find("rate").oninput = find("currency").onchange = null;
        find("rate").removeAttribute("aria-invalid");
        const rows = choices(ctx, scope, limit.value);
        limit.setAttribute("aria-invalid", rows === null);
        if (!rows) {
          result.textContent = "Use a nonnegative peak limit with up to 16 whole and 64 fractional digits.";
          return;
        }
        if (!rows.length) {
          result.textContent = `No single LPAR meets both targets within ${maxCut}%. Try a higher second peak limit or clear it.`;
          return;
        }
        const headers = ["LPAR", "Cut", "Primary peak", "Second peak", "Second decrease", "Review", "Model"];
        result.innerHTML = `<p><b>${esc(name)} · ${rows[0].impact.observed} MSU observed</b> · ${rows.length} of ${ctx.ranked.length} primary choices qualify for ${esc(product ?? "whole CPC")} ≤ ${ctx.target} MSU${limit.value ? " and " + esc(name) + " ≤ " + esc(limit.value) + " MSU" : ""}.</p>
          <p class="small">Smallest whole cut per LPAR meeting the active limits. Largest decrease for ${esc(name)} first, then smaller cuts and LPAR name. Peaks and decreases in MSU. Apply updates the reduction model only.</p>
          <div class="scroll"><table><thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead>
          <tbody>${rows.map(row => `<tr><td>${esc(row.id)}</td><td>${row.percent}%</td><td>${row.peak}</td>
            <td>${row.impact.scenario}</td><td>${row.impact.drop}</td>
            <td><button type="button" class="btn compact" aria-label="Inspect ${esc(row.id)}">Inspect</button></td>
            <td><button type="button" class="btn compact" aria-label="Model ${esc(row.id)} at ${row.percent}%">Apply</button></td></tr>`).join("")}</tbody></table></div>
          <div role="status" id="impact-detail"></div>`;
        function inspect(row) {
          find("detail").innerHTML = `<b>${esc(name)} · ${esc(row.id)} at ${row.percent}% · ${row.impact.observed} → ${row.impact.scenario} MSU</b>
            ${explain(scope.rows, row, time)}<p class="small" id="impact-amount"></p>`;
          function price() {
            const rate = find("rate"), currency = find("currency").value;
            const amount = estimateAmount(row.impact.drop, rate.value);
            rate.setAttribute("aria-invalid", !!rate.value && amount === null);
            find("amount").textContent = !rate.value ? "Usage only. The optional rate applies to the inspected product alone." :
              amount === null ? "Enter a positive rate with up to nine whole and six fractional digits within the supported amount range." :
              `${name} only · ${row.impact.drop} MSU × ${rate.value} ${currency}/MSU ≈ ${amount} ${currency}. Illustrative only. Excludes contract tiers and minimums. Rates and amounts are not saved or exported.`;
          }
          find("rate").oninput = find("currency").onchange = price;
          price();
        }
        result.querySelectorAll("tbody tr").forEach((tr, i) => {
          const [review, apply] = tr.querySelectorAll("button");
          review.onclick = () => inspect(rows[i]);
          apply.onclick = () => ctx.apply(rows[i]);
        });
        inspect(rows[0]);
      }
      find("limit").value = root.dataset.ceiling ?? "";
      find("limit").oninput = () => {
        root.dataset.ceiling = find("limit").value;
        update();
      };
      update();
    }
    find("product").onchange = () => {
      delete root.dataset.ceiling;
      selectProduct();
    };
    selectProduct();
  }

  return { render };
})();
