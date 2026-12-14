/* Site-local timestamps use a uniform hour grid, independent of browser DST. */
globalThis.StudioTrends = (() => {
  "use strict";
  const HOUR = 3600000;
  const stamp = (h) => new Date(h * HOUR).toISOString().slice(0, 19);
  const date = (h) => stamp(h).slice(0, 10);
  const hour = (s) => Date.parse(s + "Z") / HOUR;
  const midnight = (s) => hour(s + "T00:00:00");
  const startDay = (h) => Math.floor(h / 24) * 24;
  const monthLabel = (h) =>
    new Date(h * HOUR).toLocaleString("en-US", {
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  function shiftMonth(h, offset) {
    const d = new Date(h * HOUR);
    d.setUTCMonth(d.getUTCMonth() + offset);
    return +d / HOUR;
  }
  const own = (map, key) => (map && Object.hasOwn(map, key) ? map[key] : null);
  const valid = (n) =>
    (typeof n === "number" || (typeof n === "string" && n.trim())) && Number.isFinite(+n) && +n >= 0;

  function reading(point, product) {
    if (!point?.complete) return null;
    if (product !== null) {
      const decision = own(point.product_exclusions, product);
      const members = decision ? decision.eligible_lpars : own(point.active_product_lpars, product);
      const n = own(point.product_means, product);
      return decision?.status !== "excluded" && Array.isArray(members) && valid(n) ? +n : null;
    }
    const terms = Object.values(point.lpar_means || {});
    return terms.length && terms.every(valid) ? terms.reduce((a, n) => a + +n, 0) : null;
  }

  function source({ model, cpc, month, product = null, demo, rates }) {
    const current = model.monthly.find((m) => m.usage === month);
    const periods = new Map();
    const offset = current.usage_period === "bmc" ? 24 : 0;
    for (const m of model.monthly) {
      if (m.usage_period !== current.usage_period) continue;
      const start = hour(m.period_start);
      const end = m.period_end_exclusive ? hour(m.period_end_exclusive) : start + m.expected_hours;
      periods.set(m.usage, { start, end });
    }
    const usage = (h) => date(h - offset).slice(0, 7);
    const bounds = (h) => {
      const key = usage(h);
      const start = midnight(key + "-01") + offset;
      return periods.get(key) || { start, end: shiftMonth(start, 1) };
    };
    const slots = new Map();
    const { start, end } = periods.get(month);
    let latest = null;
    for (const point of model.hours) {
      if (point.cpc !== cpc) continue;
      const h = hour(point.hour);
      const period = periods.get(usage(h));
      if (!period || h < period.start || h >= period.end) continue;
      if (h >= start && h < end && (latest === null || h > latest)) latest = h;
      slots.set(h, slots.has(h) ? null : point);
    }
    const products = product === null ? Object.keys(rates || {}) : [product];
    const priced = demo === true && products.length && products.every((p) => valid(own(rates, p)));
    return { slots, usage, bounds, start, end, latest, product, products, rates, priced, offset };
  }

  function summarize(src, start, end, metric) {
    let n = 0,
      total = 0,
      peak = null,
      peakHour = null,
      unknown = 0,
      partial = 0,
      excluded = 0;
    const costs = metric === "cost" && src.priced ? new Map() : null;
    for (let h = start; h < end; h++) {
      const point = src.slots.get(h);
      const value = reading(point, src.product);
      if (value === null) {
        if (src.product !== null && own(point?.product_exclusions, src.product)?.status === "excluded")
          excluded++;
        else if (src.slots.has(h)) unknown++;
        continue;
      }
      n++;
      if (src.product !== null && own(point.product_exclusions, src.product)?.status === "partial") partial++;
      total += value;
      if (peak === null || value > peak) {
        peak = value;
        peakHour = h;
      }
      if (costs)
        for (const p of src.products) {
          const v = reading(point, p);
          costs.set(p, v === null ? NaN : Math.max(costs.get(p) ?? 0, v));
        }
    }
    const expected = end - start;
    const complete = n === expected;
    const average = n ? total / n : null;
    let value = metric === "average" ? average : peak;
    if (metric === "cost") {
      const period = src.bounds(start);
      value =
        costs && complete && start === period.start && end === period.end
          ? [...costs].reduce((sum, [p, v]) => sum + v * src.rates[p], 0)
          : null;
      if (!Number.isFinite(value)) value = null;
    }
    return { start, end, n, expected, unknown, partial, excluded, complete, peakHour, average, value };
  }

  function range(src, key) {
    if (key === "day" || key === "week") {
      const end = startDay(src.latest ?? src.end - 1) + 24;
      return { start: end - (key === "day" ? 24 : 168), end };
    }
    return { start: shiftMonth(src.start, 1 - Number(key)), end: src.end };
  }

  function baseline(src, start, end, grain, compare) {
    if (compare === "none") return null;
    if (grain === "month") {
      return src.bounds(shiftMonth(start, compare === "year" ? -12 : -1));
    }
    const prior =
      compare === "year" ? shiftMonth(start, -12) : start - { hour: 1, day: 24, week: 168 }[grain];
    // Feb 29 has no anniversary in the previous year.
    if (compare === "year" && date(prior).slice(5) !== date(start).slice(5)) return null;
    return { start: prior, end: prior + end - start };
  }

  function buckets(src, { start, end, grain, metric, compare }) {
    const rows = [];
    while (start < end) {
      const stop = Math.min(
        end,
        grain === "month" ? src.bounds(start).end : start + { hour: 1, day: 24, week: 168 }[grain],
      );
      if (!(stop > start)) throw new Error("Invalid report period");
      const row = summarize(src, start, stop, metric);
      const period = src.bounds(start);
      row.clipped =
        grain === "month"
          ? period.start !== start || period.end !== stop
          : grain === "week" && stop - start < 168;
      if (row.clipped) row.complete = false;
      const b = row.clipped ? null : baseline(src, start, stop, grain, compare);
      row.prior = b && summarize(src, b.start, b.end, metric);
      row.change =
        row.complete && row.value !== null && row.prior?.complete && row.prior.value > 0
          ? (100 * (row.value - row.prior.value)) / row.prior.value
          : null;
      rows.push(row);
      start = stop;
    }
    return rows;
  }

  const esc = (v) =>
    String(v).replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const nf = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
  const fmt = (n) => (n == null ? "—" : nf.format(n));
  const percent = (n) => (n == null ? "—" : (n > 0 ? "+" : "") + fmt(n) + "%");
  const span = (start, end) => date(start) + (end - start > 24 ? " – " + date(end - 1) : "");
  const ranges = {
    day: "Day",
    week: "Week",
    1: "1 month",
    3: "3 months",
    6: "6 months",
    12: "12 months",
    custom: "Custom",
  };
  const grains = { hour: "Hour", day: "Day", week: "Week", month: "Month" };
  const metrics = {
    peak: "Peak MSU",
    average: "Average MSU",
    change: "Peak change %",
    cost: "Illustrative USD",
  };
  const comparisons = { previous: "Previous period", year: "Last year", none: "None" };
  const maxRows = { hour: 24, day: 31, week: 26, month: 12 };
  // Cache view settings by report identity only. The weak key cannot keep a
  // cleared report alive, and switching datasets starts a fresh session.
  let saved = new WeakMap();
  function reset() {
    saved = new WeakMap();
  }

  function render(root, context) {
    const src = source(context);
    const last = saved.get(context.model);
    const history = last?.month === context.month ? last : null;
    function restore(view) {
      const next = { ...view };
      // Relative presets follow the selected CPC's last recorded site day.
      // Explicit dates (including drill-down) remain fixed for comparison.
      if (next.range !== "custom") Object.assign(next, range(src, next.range));
      if (!src.priced && next.metric === "cost") next.metric = "peak";
      if (!src.priced || history.cpc !== context.cpc || history.product !== src.product) next.budget = "";
      return next;
    }
    let state = history
      ? restore(history.state)
      : {
          ...range(src, "3"),
          range: "3",
          grain: "month",
          metric: "peak",
          compare: "previous",
          budget: "",
          page: 0,
        };
    const stack = history ? history.stack.map(restore) : [];
    function control(key, title, options) {
      return `<label>${title}<select data-trend="${key}" aria-label="${title}">${Object.entries(options)
        .map(
          ([value, label]) =>
            `<option value="${value}" ${value === state[key] ? "selected" : ""}>${label}</option>`,
        )
        .join("")}</select></label>`;
    }
    function draw(focus) {
      saved.set(context.model, {
        month: context.month,
        cpc: context.cpc,
        product: src.product,
        state,
        stack,
      });
      const { start, end, grain, metric, compare, budget, page } = state;
      const cost = metric === "cost",
        change = metric === "change";
      const rows = buckets(src, state);
      const overall = summarize(src, start, end, "average");
      const size = maxRows[grain],
        pages = Math.ceil(rows.length / size);
      const visible = rows.slice(page * size, (page + 1) * size);
      const number = (v) => (v == null ? "—" : cost ? (v < 0 ? "-$" : "$") + fmt(Math.abs(v)) : fmt(v));
      const measure = (r) => (change ? r.change : r.value);
      const display = (r) => (change ? percent(r.change) : number(r.value));
      const label = (r) =>
        grain === "month"
          ? monthLabel(src.bounds(r.start).start)
          : grain === "hour"
            ? stamp(r.start).slice(0, 16).replace("T", " ")
            : span(r.start, r.end);
      const action = grain === "hour" ? "Open Capacity" : grain === "day" ? "Show hours" : "Show days";
      const compareBars = !change && compare !== "none";
      const values = visible
        .flatMap((r) => [measure(r), compareBars ? r.prior?.value : null])
        .filter(Number.isFinite);
      const limit = Math.max(1, ...values.map(Math.abs));
      const bar = (v, prior = false) =>
        v == null
          ? '<i class="tr-absent">—</i>'
          : `<i class="tr-bar ${prior ? "tr-prior" : ""}" style="height:${(Math.abs(v) / limit) * (change ? 49 : 98)}%;bottom:${change ? Math.min(50, 50 + (49 * v) / limit) : 0}%"></i>`;
      function chartPoint(r, i) {
        const title = `${label(r)} · ${display(r)}${compareBars ? " / " + number(r.prior?.value) : ""} · ${fmt(r.n)}/${fmt(r.expected)} hours`;
        return `<button type="button" data-drill="${i}" ${!r.n ? "disabled" : ""} title="${title}" aria-label="${action} · ${title}">
          <b>${display(r)}${!r.complete && r.n ? "*" : ""}</b>
          <span>${bar(measure(r))}${compareBars ? bar(r.prior?.value, true) : ""}</span>
          <small>${grain === "hour" ? label(r).slice(11) : label(r)}</small></button>`;
      }
      const columns = [
        "Period",
        metrics[metric],
        ...(change ? ["Peak MSU"] : []),
        ...(compare === "none" ? [] : [comparisons[compare], ...(change ? [] : ["Change"])]),
        ...(cost && budget !== "" ? ["Over / under budget"] : []),
        "Known hours",
        "Coverage",
      ];
      function tableRow(r, i) {
        const p = r.prior;
        const coverage = r.complete
          ? "Complete"
          : r.n
            ? "Partial"
            : r.unknown
              ? "Unknown"
              : r.excluded
                ? "Excluded"
                : "Missing";
        const cells = [
          `<b>${display(r)}</b>`,
          ...(change ? [number(r.value)] : []),
          ...(compare === "none"
            ? []
            : [
                p
                  ? number(p.value) +
                    `<small>${label(p)}${p.complete ? "" : p.n ? " · Partial" : " · Unavailable"}</small>`
                  : "—",
                ...(change ? [] : [percent(r.change)]),
              ]),
          ...(cost && budget !== ""
            ? [r.value == null ? "—" : (r.value > +budget ? "+" : "") + number(r.value - +budget)]
            : []),
          `${fmt(r.n)} / ${fmt(r.expected)}`,
          `<span class="tr-status ${r.complete ? "tr-ok" : ""}">${coverage}</span>` +
            (r.clipped ? `<small>Selected part of ${grain}</small>` : "") +
            (r.excluded ? `<small>${fmt(r.excluded)} excluded</small>` : "") +
            (r.unknown ? `<small>${fmt(r.unknown)} unknown</small>` : "") +
            (r.partial ? `<small>${fmt(r.partial)} with exclusions</small>` : ""),
        ];
        return `<tr data-start="${stamp(r.start)}"><td>${r.n ? `<button class="tr-open" type="button" data-drill="${i}" aria-label="${action} · ${label(r)}">${label(r)} ›</button>` : label(r)}
          ${grain === "month" ? `<small>${span(r.start, r.end)}</small>` : ""}</td>
          ${cells.map((v, j) => `<td data-label="${columns[j + 1]}">${v}</td>`).join("")}</tr>`;
      }
      const custom = state.range === "custom";
      const first = Math.min(
        ...context.model.monthly.map((m) => hour(m.period_start)),
        shiftMonth(src.start, -11),
      );
      const last = Math.max(...context.model.monthly.map((m) => hour(m.period_start) + m.expected_hours));
      const dateField = (key, text, h) =>
        `<label>${text}<input type="date" data-trend="${key}" required min="${date(first)}" max="${date(last - 1)}" value="${date(h)}"></label>`;
      root.innerHTML = `<div class="tr-view stack"><section class="panel pad stack">
        <div class="tr-fields">
          ${control("range", "Range", ranges)}
          ${custom ? dateField("start", "From", start) + dateField("end", "Through", end - 1) : ""}
          ${control("grain", "Group by", cost ? { month: "Month" } : grains)}
          ${control("metric", "Measure", src.priced ? metrics : { peak: metrics.peak, average: metrics.average, change: metrics.change })}
          ${control("compare", "Compare with", change ? { previous: comparisons.previous, year: comparisons.year } : comparisons)}
          ${cost ? `<label>Monthly budget (USD)<input type="number" data-trend="budget" min="0" step="0.01" value="${esc(budget)}" placeholder="Optional"></label>` : ""}
        </div>
        <div class="cluster tr-heading">${stack.length ? '<button type="button" class="btn" data-trend-back>← Back</button>' : ""}
        <div class="grow"><h2 tabindex="-1">${metrics[metric]} by ${grain}</h2>
          <p class="small">${esc(context.cpc)} · ${esc(src.product ?? "All LPARs")} · ${span(start, end)} · Site‑local ${src.offset ? "BMC/SCRT (2nd to 1st)" : "calendar"}</p></div>
        <div class="tr-key"><span>${change ? "Change" : metrics[metric]}</span>${compareBars ? `<span>${comparisons[compare]}</span>` : ""}</div></div>
        <div class="tr-chart ${change ? "tr-signed" : ""}" role="group" aria-label="${metrics[metric]} by ${grain}">${visible.map(chartPoint).join("")}</div>
        <div class="cluster"><p class="small grow" aria-live="polite">${fmt(overall.n)} of ${fmt(overall.expected)} known hours · Range average ${fmt(overall.average)} MSU</p>
        ${pages > 1 ? `<button type="button" class="btn" data-page="-1" ${!page ? "disabled" : ""}>Earlier</button> ${page + 1} / ${pages} <button type="button" class="btn" data-page="1" ${page + 1 === pages ? "disabled" : ""}>Later</button>` : ""}</div>
        <p class="small">${cost ? "Example USD rates × each product’s monthly peak. Only complete usage months qualify. " : ""}
        ${grain === "week" ? "Weeks start on the first selected day. " : ""}
        ${compare === "previous" ? `Each ${grain} compares with the preceding ${grain}. ` : ""}
        * Partial periods use known hours only. Changes require complete observations and a nonzero baseline. Select a period to ${action.toLowerCase()}.</p>
        </section><section class="panel"><div class="tablehead"><h2>Period details</h2></div>
        <div class="scroll"><table class="tr-table responsive"><thead><tr>${columns.map((c) => `<th>${c}</th>`).join("")}</tr></thead>
        <tbody>${visible.map(tableRow).join("")}</tbody></table></div></section>
        <p class="small">${context.local ? "Hourly readings are means of reported four-hour rolling averages (LAC/R4HA)." : "Demo MSU values are illustrative."} CPC totals sum simultaneous LPAR readings. The range average weights every known hour equally. Unknown or missing hours stay blank. ${src.priced ? "" : "No illustrative rates are applied to this report."}</p></div>`;
      root.onchange = (event) => {
        const field = event.target,
          key = field.dataset.trend;
        if (!key) return;
        if (!field.reportValidity()) return;
        const value = field.value;
        if (key === "start" || key === "end") {
          const h = midnight(value);
          if (key === "start") {
            state.start = h;
            state.end = Math.max(h + 24, end);
          } else {
            state.end = h + 24;
            state.start = Math.min(start, h);
          }
        } else state[key] = value;
        if (key === "range" && value !== "custom") {
          Object.assign(state, range(src, value));
          state.grain = value === "day" ? "hour" : ["week", "1"].includes(value) ? "day" : "month";
          if (cost && value === "1") state.grain = "month";
          if (cost && state.grain !== "month") state.metric = "peak";
        }
        if (state.metric === "cost") state.grain = "month";
        if (state.metric === "change" && state.compare === "none") state.compare = "previous";
        if (key !== "budget") state.page = 0;
        draw(`[data-trend="${key}"]`);
      };
      root.onclick = (event) => {
        const button = event.target.closest("button");
        if (!button || button.disabled) return;
        if (button.hasAttribute("data-trend-back")) state = stack.pop();
        else if (button.dataset.page) state.page += Number(button.dataset.page);
        else if (button.dataset.drill !== undefined) {
          const r = visible[+button.dataset.drill];
          if (grain === "hour") {
            context.onInspect({ month: src.usage(r.start), product: src.product, hour: stamp(r.start) });
            return;
          }
          stack.push(state);
          state = {
            ...state,
            start: r.start,
            end: r.end,
            range: "custom",
            grain: grain === "day" ? "hour" : "day",
            metric: cost ? "peak" : metric,
            page: 0,
          };
        } else return;
        draw("h2");
      };
      if (focus) root.querySelector(focus)?.focus();
    }
    draw();
  }
  return { render, reset, source, range, summarize, buckets };
})();
