"use strict";
// Site timestamps are civil hour labels. UTC arithmetic keeps the browser's time zone out.
globalThis.StudioAdvisorWindow = (() => {
  const { scaledMsu, decimal } = WorkbenchView;

  function includes(hour, { start, end, days }) {
    const h = Number(hour.slice(11, 13));
    if (start < end ? h < start || h >= end : h < start && h >= end) return false;
    if (days === "All days") return true;
    const date = new Date(hour + "Z");
    if (h < start) date.setUTCDate(date.getUTCDate() - 1);
    const day = date.getUTCDay();
    return (day === 0 || day === 6) === (days === "Weekends");
  }

  function evaluate(rows, target, plan) {
    const goal = scaledMsu(target);
    const inside = { hours: 0, before: 0, after: 0 }, outside = { ...inside };
    let peak = -1n, changed = 0;
    const points = rows.map(row => {
      const inWindow = includes(row.hour, plan);
      const count = inWindow ? inside : outside;
      const term = row.terms.get(plan.id) ?? 0n;
      // Reuse the engine-order replay for each eligible hour, including decimal ties.
      const after = inWindow && term > 0n
        ? scaledMsu(StudioOptimization.reduction([row], plan.id, plan.percent).scenario)
        : row.total;
      count.hours++;
      if (row.total > goal) count.before++;
      if (after > goal) count.after++;
      if (after !== row.total) changed++;
      if (after > peak) peak = after;
      return { hour: row.hour, inWindow, term, before: row.total, after };
    });
    const binding = points.find(p => p.after === peak);
    const inspect = points.filter(p => p.before > goal || p.after === peak);
    return { inside, outside, changed, binding, inspect };
  }

  function result(ctx, plan) {
    const { rows, target, observed, esc, time } = ctx;
    const { inside, outside, changed, binding, inspect } = evaluate(rows, target, plan);
    const goal = scaledMsu(target);
    const explanation = p => !p.inWindow ? "Outside window" : !p.term ? "No eligible contribution" :
      p.before === p.after ? "Inside · unchanged" : "Inside · reduced";
    const count = (name, group) => `${name} · ${group.hours} hours · ${group.before} → ${group.after} above target`;
    return `<p><b>${inside.after + outside.after ? "Target missed" : "Target met"}</b> · Monthly peak ${observed} → ${decimal(binding.after)} MSU
      · Target ${esc(target)} MSU</p>
      <p class="small">${count("Inside", inside)}<br>${count("Outside", outside)}<br>${changed} hourly totals changed.</p>
      <p>First limiting hour · ${time(binding.hour)} · ${explanation(binding)} · ${decimal(binding.before)} → ${decimal(binding.after)} MSU</p>
      <details><summary>Inspect original breaches and new peak hours (${inspect.length})</summary>
      <div class="scroll"><table><thead><tr><th>Site hour</th><th>Window</th><th>${esc(plan.id)} MSU before</th>
        <th>Total MSU before</th><th>Total MSU after</th><th>Above target after</th></tr></thead>
      <tbody>${inspect.map(p => `<tr><td>${time(p.hour)}${p.after === binding.after ? " · Peak" : ""}</td>
        <td>${explanation(p)}</td><td>${decimal(p.term)}</td><td>${decimal(p.before)}</td>
        <td>${decimal(p.after)}</td><td>${p.after > goal ? "Yes" : "No"}</td></tr>`).join("")}</tbody></table></div></details>`;
  }

  function render(root, ctx) {
    const { s, sel, rows, best, target, maxCut, complete, partialExclusionHours } = ctx;
    const state = s.advisor.window ??= {};
    root.innerHTML = `<details class="panel pad" ${state.open ? "open" : ""}>
      <summary>Test a recurring reduction window</summary>
      <div class="stack" style="margin-top:12px;overflow-wrap:anywhere"></div></details>`;
    const details = root.firstElementChild;
    const body = details.querySelector(".stack");
    function show() {
      if (!complete || partialExclusionHours) {
        body.textContent = "Window test unavailable. Every hour needs a verified total with no active LPARs excluded.";
        return;
      }
      if (target === null || maxCut === null) {
        body.textContent = "Enter a valid target and maximum cut above.";
        return;
      }
      const ids = [...new Set(rows.flatMap(row => [...row.terms.keys()]))];
      if (!ids.length) {
        body.textContent = "No eligible partitions.";
        return;
      }
      const peak = rows.reduce((a, b) => b.total > a.total ? b : a);
      const start = +peak.hour.slice(11, 13);
      const saved = state.plan ??= { id: best?.id ?? ids[0], percent: best?.percent ?? maxCut,
        days: "All days", start, end: (start + 1) % 24 };
      const plan = { ...saved, percent: Math.min(saved.percent, maxCut) };
      const hours = Array.from({ length: 24 }, (_, i) => [i, String(i).padStart(2, "0") + ":00"]);
      const field = (key, label, options) => `<div style="max-width:100%">${label}<br>${sel("window-" + key, options, plan[key], "Window " + label)}</div>`;
      body.innerHTML = `<div class="cluster">
        ${field("id", "LPAR", ids)}
        ${field("percent", "Cut", Array.from({ length: maxCut + 1 }, (_, i) => [i, i + "%"]))}
        ${field("days", "Start days", ["All days", "Weekdays", "Weekends"])}
        ${field("start", "From", hours)}${field("end", "Until", hours)}</div>
        <p class="small">Site time includes the start and excludes the end. Equal times span 24 hours.
        Overnight hours belong to the start day. Only eligible R4HA inside this window changes.
        No work moves and no charges are calculated.</p>
        <div id="window-result" class="stack" role="status"></div>`;
      const output = body.querySelector("#window-result");
      body.onchange = event => {
        const key = event.target.id.slice("window-".length);
        saved[key] = plan[key] = typeof plan[key] === "number" ? +event.target.value : event.target.value;
        output.innerHTML = result(ctx, plan);
      };
      output.innerHTML = result(ctx, plan);
    }
    details.ontoggle = () => {
      state.open = details.open;
      if (details.open && !body.hasChildNodes()) show();
    };
    if (details.open) show();
  }

  return { render, evaluate };
})();
