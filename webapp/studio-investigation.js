// Site-local hour labels use the same uniform hour grid as Workbench.
globalThis.StudioInvestigation = (() => {
  "use strict";
  const D = WorkbenchView;
  const stamp = (hour) => hour.slice(0, 16).replace("T", " ");
  const label = (n) => String(n).replace(/^([+-]?\d+)(.*)$/, (_, whole, fraction) =>
    whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + fraction);

  function increases(points) {
    const changes = [];
    let previous = null;
    for (const p of points) {
      const total = p.value == null ? null : D.exactReading(p);
      if (total == null) {
        previous = null;
        continue;
      }
      const start = Date.parse(p.hour + "Z");
      if (previous && start - previous.start === 3600000 && total > previous.total)
        changes.push({ hour: p.hour, amount: total - previous.total });
      previous = { start, total };
    }
    return changes.sort((a, b) => a.amount === b.amount ? 0 : a.amount > b.amount ? -1 : 1);
  }

  function productsForHour({ s, chosen, esc, btn, shift }, lpar = null) {
    // Limit the lookup to this CPC-hour, including unknown products in the month.
    const read = (partition) => D.productsAtHour({ hours: [chosen] }, {
      ...s.m,
      period_end_exclusive: s.m.period_end_exclusive ?? shift(s.m.period_start, s.m.expected_hours),
      rows: s.products.map((product) => ({ product, cpc: s.cpc })),
    }, s.cpc, chosen.hour, partition);
    // Filtering changes partition membership and status only. The drill-down
    // opens the whole product, including all eligible partitions at this hour.
    const totals = read(null);
    const products = lpar === null ? totals : read(lpar);
    return products.map((p, i) => {
      const value = totals[i].value == null ? null : D.scaledMsu(chosen.product_means[p.product]);
      const members = p.value == null ? [] : p.contributors
        .filter(({ name }) => lpar === null || name === lpar)
        .map(({ name, source }) => esc(name) + " (" + esc(label(source)) + ")");
      const withheld = p.withheldReadings
        .filter((_, i) => lpar === null || p.withheld[i] === lpar).map(esc).join(", ");
      return `<div class="between cluster">
        <div class="grow"><b>${esc(p.product)}</b> · ${p.status}
        <p class="small">${members.join(", ")}${withheld ? " · Withheld " + withheld : ""}</p></div>
        ${value == null ? "—" : btn("atHour:" + i, label(D.decimal(value)) + " MSU", "", "btn compact",
          "Inspect " + p.product + " at " + stamp(chosen.hour))}</div>`;
    }).join("") || "No product evidence for this CPC.";
  }

  function inspect({ model, s, stats, chosen, vs, shift, sel, esc, btn, time }) {
    const product = s.products[s.prod] ?? null;
    const period = (m) => ({
      ...m,
      period_end_exclusive: m.period_end_exclusive ?? shift(m.period_start, m.expected_hours),
    });
    const month = period(s.m);
    const observed = (m) => D.observedHours(model, m, s.cpc, product, null);
    const points = observed(month).sort((a, b) => a.hour.localeCompare(b.hour));
    const selected = points.find((p) => p.hour === chosen.hour);
    const prior = vs && vs.hour < month.period_start ? observed(period(s.mPrev)) : points;
    const change = vs && D.hourChange(prior, selected, null,
      (Date.parse(chosen.hour + "Z") - Date.parse(vs.hour + "Z")) / 3600000);
    const second = D.secondPeak(points, [stats.sourceMax, stats.peaks.map((p) => p.hour)]);
    const jumps = increases(points);
    const jumpOptions = jumps.map(({hour, amount}) => [hour, "+" + label(D.decimal(amount)) + " · " + time(hour)]);
    const gap = second?.value != null ? D.decimal(D.scaledMsu(stats.sourceMax) - D.scaledMsu(second.value)) : null;
    const next = !second ? "Next peak unverified" : !second.hours.length ? "No lower level observed" :
      sel("second", [["", "Next level · " + label(second.value) + " MSU (" + second.hours.length + ")"],
        ...second.hours.map((hour) => [hour, time(hour)])], "", "Inspect a next-highest hour") +
        '<span class="small">Gap · ' + label(gap) + ' MSU</span>';
    const guide = `<div class="cluster" id="peak-guide">
      <b>Observed peak · ${esc(label(stats.sourceMax))} MSU</b>${next}
      ${jumpOptions.length ? sel("rise", [["", "Largest rise · +" + label(D.decimal(jumps[0].amount)) + " MSU"],
        ...jumpOptions], "", "Ranked increases between consecutive hours in this month, MSU")
        : '<span class="small">No verified consecutive rise</span>'}</div>`;
    const machine = product === null ? selected : D.observedHours(model, month, s.cpc, null, null)
      .find((p) => p.hour === chosen.hour);
    const total = machine?.value == null ? null : D.exactReading(machine);
    const lpars = Object.keys(chosen.lpar_means).sort();
    const detail = `<details id="hour-products" class="panel pad">
      <summary><b>Products at ${time(chosen.hour)}</b> · ${esc(s.cpc)} · ${total == null ? "Unverified" : label(D.decimal(total)) + " MSU"}</summary>
      <div class="stack sub"><p class="small">Eligible LPARs (MSU) can overlap. Never add product values.
        The CPC total counts each LPAR once. Buttons show product totals across eligible partitions.</p>
      ${s.products.length ? sel("membership", [["", "All LPARs"], ...lpars.map((id) => [id, id])], "", "Product membership by LPAR") : ""}
      <div id="hour-members" aria-live="polite" class="stack">${productsForHour({ s, chosen, esc, btn, shift })}</div>
      ${product !== null ? btn("atHour:-1", "Whole CPC at this hour", "", "btn compact") : ""}</div></details>`;
    return { guide, detail, change };
  }

  function context({ s, chosen, esc, link }) {
    if (!chosen) return "";
    const scope = [s.cpc, s.products[s.prod] ?? "Whole CPC", stamp(chosen.hour)].map(esc).join(" · ");
    return `<div class="panel pad cluster between"><b class="sub">${scope} · Site time</b>
      <div class="cluster">${link("nav:capacity", "Back to hour")}
      ${s.view === "workloads" ? link("nav:scenarios", "Test a reduction") : link("nav:workloads", "Workload evidence")}</div></div>`;
  }
  return { inspect, productsForHour, context, label };
})();
