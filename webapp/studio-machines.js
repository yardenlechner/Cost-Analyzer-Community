// Compare observed R4HA levels on the report's site clock. Keep exact fixed-point
// values through tie detection, ranking and subtraction, including whole CPCs.
globalThis.StudioMachines = (() => {
  "use strict";
  const D = WorkbenchView;
  const msu = value => StudioInvestigation.label(D.decimal(value));
  const stamp = hour => hour.slice(0, 16).replace("T", " ");
  const sign = value => value > 0n ? "+" : value < 0n ? "−" : "";
  const abs = value => value < 0n ? -value : value;
  function percent(delta, base) {
    const hundredths = (abs(delta) * 10000n + base / 2n) / base;
    if (!hundredths && delta) return sign(delta) + "<0.01%";
    return sign(delta) + (Number(hundredths) / 100).toLocaleString("en-US") + "%";
  }

  function summarize(model, period, cpc, product) {
    const readings = new Map(), partial = new Set(), excluded = new Set();
    for (const point of D.observedHours(model, period, cpc, product, null)) {
      const value = point.value == null || !point.terms.length ? null : D.exactReading(point);
      readings.set(point.hour, readings.has(point.hour) ? null : value);
      if (product !== null && point.exclusionStatus === "partial" && value != null) partial.add(point.hour);
      if (product !== null && point.exclusionStatus === "excluded") excluded.add(point.hour);
    }
    let peak = null, ties = [], count = 0;
    for (const [hour, value] of readings) {
      if (value == null) continue;
      count++;
      if (peak == null || value > peak) {
        peak = value;
        ties = [];
      }
      if (value === peak) ties.push(hour);
    }
    const expected = period.expected_hours;
    return { peak, ties: ties.sort(), readings, partial, excluded, count, expected, complete: count === expected };
  }

  function rank(a, b, byPercent) {
    const comparable = r => r.delta != null && (!byPercent || r.base > 0n);
    if (!comparable(a) || !comparable(b)) return Number(comparable(b)) - Number(comparable(a));
    const diff = byPercent ? b.delta * a.base - a.delta * b.base : b.delta - a.delta;
    return diff < 0n ? -1 : diff > 0n ? 1 : 0;
  }

  function render(root, context) {
    const { model, machines: state, choices, month, cpc, product, shift, monthName, esc, sel, onInspect } = context;
    const months = model.monthly.filter(m => m.usage <= month).sort((a, b) => a.usage.localeCompare(b.usage))
      .map(m => ({ ...m, period_end_exclusive: m.period_end_exclusive ?? shift(m.period_start, m.expected_hours) }));
    if (state.month !== month || state.product !== product || state.cpc !== cpc) {
      state.hour = null;
      state.anchor = null;
      if (state.month !== month) state.from = months[Math.max(0, months.length - 3)].usage;
      Object.assign(state, { month, product, cpc });
    }
    state.selected ??= new Set(choices);
    state.selected.add(cpc);
    state.order ??= "msu";
    const periods = months.filter(m => m.usage >= state.from);
    // Index once per scope, so changing a tie or ranking doesn't scan the report again.
    const hours = new Map(choices.map(name => [name, []]));
    for (const p of model.hours) hours.get(p.cpc)?.push(p);
    const rows = choices.map((name, index) => {
      const report = { ...model, hours: hours.get(name) };
      const cells = periods.map(m => summarize(report, m, name, product));
      const first = cells[0], last = cells.at(-1);
      const delta = cells.length > 1 && first.complete && last.complete ? last.peak - first.peak : null;
      return { name, index, cells, delta, base: first.peak };
    });
    const comparing = periods.length > 1;
    function draw(focus) {
      const selected = rows.filter(r => state.selected.has(r.name)).sort((a, b) => rank(a, b, state.order === "pct"));
      const limit = Math.max(1, ...selected.map(r => Math.max(...r.cells.map(cell => Number(cell.peak)))));
      const checks = rows.map(({ name, index }) => `<label class="flex">
        <input type="checkbox" id="machine-${index}" data-machine="${index}"
          ${state.selected.has(name) ? "checked" : ""} ${name === cpc ? "disabled" : ""}>${esc(name)}</label>`).join("");
      function cell({ peak, count, expected, complete, ties, partial, excluded }, i, row) {
        const title = monthName(periods[i].usage);
        const button = peak == null ? "Unavailable" : `<button type="button" class="tr-open"
          aria-label="Inspect ${esc(row.name)} · ${title} · ${ties.length} peak hours" data-peak="${row.index}:${i}">
          ${msu(peak)} MSU · ${ties.length} ${ties.length === 1 ? "hour" : "ties"} ›</button>
          <div class="machine-track"><div style="width:${100 * Number(peak) / limit}%"></div></div>`;
        return `<td data-label="${title}">${button}<small>${count}/${expected} hours ${complete ? "" : "· Partial"}</small>
          ${partial.size ? `<small class="tr-status">${partial.size} ${partial.size === 1 ? "hour" : "hours"} with partial EXCLUDE89 exclusions</small>` : ""}
          ${excluded.size ? `<small>${excluded.size} ${excluded.size === 1 ? "hour" : "hours"} excluded by EXCLUDE89</small>` : ""}</td>`;
      }
      const body = selected.map(row => {
        const { name, cells, delta, base } = row;
        const change = delta == null ? "Withheld" : sign(delta) + msu(abs(delta)) + " MSU";
        const pct = delta == null ? "—" : base ? percent(delta, base) : "Zero baseline";
        return `<tr><td><b>${esc(name)}</b></td>${cells.map((v, i) => cell(v, i, row)).join("")}
          ${comparing ? `<td data-label="Change"><b>${change}</b></td><td data-label="Change %">${pct}</td>` : ""}</tr>`;
      }).join("");
      const options = months.slice(0, -1).map(m => [m.usage, monthName(m.usage)]);
      root.innerHTML = `<div class="tr-view stack">
        <section class="panel stack"><div class="pad stack">
          <div class="cluster between"><div><h2>Monthly peaks by CPC</h2>
            <p class="small">${esc(product ?? "Whole CPC")} · R4HA in MSU · ${periods[0].usage_period === "bmc" ? "Usage months (2nd through 1st)" : "Calendar months"}</p></div>
            ${comparing ? `<div class="cluster">From ${sel("machine-from", options, state.from, "First usage month")}
              through ${monthName(month)} ${sel("machine-order", [["msu", "Largest MSU change"], ["pct", "Largest % change"]], state.order, "Rank CPCs by")}</div>` : ""}</div>
          <div class="cluster" role="group" aria-label="CPCs to compare">${checks}</div>
          <p class="small">Select a peak to compare site hours. ${comparing ? "Changes need complete first and last months. Percentages need a positive baseline." : "Select a later usage month to compare changes."}</p>
          ${selected.some(r => r.cells.some(cell => cell.partial.size)) ?
            '<p class="small">EXCLUDE89 withholds active LPARs. Changes compare eligible contributions only.</p>' : ""}</div>
          <div class="scroll"><table class="tr-table responsive" aria-label="Monthly peaks by CPC">
            <thead><tr><th>CPC</th>${periods.map(m => "<th>" + monthName(m.usage) + "</th>").join("")}
            ${comparing ? "<th>Change</th><th>Change %</th>" : ""}</tr></thead><tbody>${body}</tbody></table></div></section>
        ${state.anchor ? detail(selected) : ""}</div>`;
      root.querySelector(focus || "#machine-detail")?.focus({ preventScroll: !focus });
    }

    function detail(selected) {
      const { index, i } = state.anchor;
      const reference = rows[index], period = periods[i], peaks = reference.cells[i].ties;
      const options = peaks.map(hour => [hour, stamp(hour)]);
      const labels = Array.from({ length: period.expected_hours }, (_, h) => shift(period.period_start, h));
      return `<section class="panel pad stack" id="machine-detail" tabindex="-1">
        <h2>${esc(reference.name)} · ${monthName(period.usage)} · ${msu(reference.cells[i].peak)} MSU observed peak</h2>
        <div class="cluster">Peak hours (${peaks.length})
          ${sel("machine-tie", peaks.includes(state.hour) ? options : [["", "Choose peak"], ...options], state.hour, "Reference peak hours")}
          Site hour ${sel("machine-hour", labels.map(h => [h, stamp(h)]), state.hour, "Compare at site hour")}</div>
        <p class="small">Matching site-clock labels may represent different instants. Each gap uses that CPC’s observed monthly peak. No combined peak or charge is inferred.</p>
        <div class="stack" aria-live="polite">${selected.map(({ name, index, cells }) => {
          const { peak, readings, complete, partial, excluded } = cells[i], value = readings.get(state.hour);
          const text = excluded.has(state.hour) ? "Excluded by EXCLUDE89 · No measured value" :
            value == null ? "No measured value" :
            `${msu(value)} MSU · ${peak === value ? "At peak" : msu(peak - value) + " MSU below " + msu(peak) + " MSU peak"}`;
          return `<div class="cluster between"><div><b>${esc(name)}</b><p class="sub">${text}${partial.has(state.hour) ? " · Partial exclusion · EXCLUDE89" : ""}${complete ? "" : " · Partial month"}</p></div>
            ${value == null ? "" : `<button type="button" class="btn compact" data-inspect="${index}"
              aria-label="Open ${esc(name)} in Capacity at ${stamp(state.hour)}">Open Capacity ›</button>`}</div>`;
        }).join("")}</div></section>`;
    }

    root.onchange = ({ target }) => {
      const { id, value } = target;
      if (id === "machine-from") {
        state.from = value;
        state.anchor = null;
        render(root, context);
        root.querySelector("#machine-from").focus();
        return;
      }
      if (id === "machine-order") state.order = value;
      else if (target.dataset.machine != null) {
        const row = rows[+target.dataset.machine];
        if (target.checked) state.selected.add(row.name);
        else state.selected.delete(row.name);
        if (!target.checked && state.anchor?.index === row.index) state.anchor = null;
      } else if (value && (id === "machine-hour" || id === "machine-tie")) state.hour = value;
      draw("#" + id);
    };
    root.onclick = event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.dataset.peak) {
        const [index, i] = button.dataset.peak.split(":").map(Number);
        state.anchor = { index, i };
        state.hour = rows[index].cells[i].ties[0];
        draw("#machine-detail");
      } else if (button.dataset.inspect != null) {
        const row = rows[+button.dataset.inspect], i = state.anchor.i;
        if (row.cells[i].readings.get(state.hour) != null)
          onInspect({ cpc: row.name, month: periods[i].usage, product, hour: state.hour });
      }
    };
    draw();
  }
  return { render };
})();
