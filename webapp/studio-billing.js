"use strict";
// Receives only the validated billing projection. No usage identifiers or rates.
function StudioBilling({contract, itemized, index, settings, esc, card, row, sel, link, note}) {
  const {amount, scale} = StudioEvidenceData;
  const {months} = contract, names = months.map(m => m.month), currency = esc(contract.currency);
  const abs = n => n < 0n ? -n : n;
  function decimal(n, digits = scale) {
    const text = String(abs(n)).padStart(digits + 1, "0");
    const fraction = text.slice(-digits).replace(/0+$/, "");
    return (n < 0n ? "-" : "") + text.slice(0, -digits) + (fraction ? "." + fraction : "");
  }
  const signed = n => (n > 0n ? "+" : "") + decimal(n);
  const money = n => n === null ? "Unavailable" : decimal(n) + " " + currency;
  const drill = month => link("inspectBill:" + month, month);
  const view = settings.billingView || "chart";
  const issues = itemized?.flatMap((d, i) => d.result === "reconciled" ? [] : [{...d, month: names[i]}]);
  const options = [["chart", "Monthly charges"], ["running", "Contract to date"], ["period", "Period totals"]];
  if (itemized) options.push(["changes", "Product changes"], ["issues", "Exceptions (" + issues.length + ")"]);

  function chart() {
    let low = 0n, high = 0n;
    for (const m of months) {
      for (const n of [amount(m.budget), amount(m.charge)]) {
        if (n !== null && n < low) low = n;
        if (n !== null && n > high) high = n;
      }
    }
    // Round only SVG positions. The dark tick is the month's budget.
    const x = n => 3 + Number(994n * (n - low) / (high - low || 1n));
    const zero = x(0n);
    return '<p class="small">Charge / budget in ' + currency +
      ' · Dark tick marks budget. Select a month to check its reconciliation.</p>' +
      months.map(({month, charge, status, budget}, i) => {
        const end = x(amount(charge) ?? 0n), limit = x(amount(budget));
        return `<button class="bill-month" data-act="inspectBill:${month}" ${index === i ? 'aria-current="true"' : ""}>
          <b>${month}</b><span>${status}</span>
          <svg aria-hidden="true" viewBox="0 0 1000 20" preserveAspectRatio="none">
            <rect x="0" width="1000" y="5" height="10" fill="var(--bg)"/>
            <rect x="${Math.min(zero, end)}" width="${Math.abs(end - zero)}" y="5" height="10" fill="${status === "actual" ? "var(--blue)" : "var(--teal)"}"/>
            <path d="M${zero} 2v16" stroke="var(--muted)" vector-effect="non-scaling-stroke"/>
            <path d="M${limit} 0v20" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke"/>
          </svg>
          <span>${esc(charge ?? "—")} / ${esc(budget)}</span></button>`;
      }).join("");
  }

  function range(prefix, end) {
    const start = settings[prefix + "From"] || names[0], finish = settings[prefix + "To"] || end;
    return {start, finish, controls: '<div class="cluster">From ' +
      sel(prefix + "From", names, start, "From billing month") + " to " +
      sel(prefix + "To", names, finish, "To billing month") + "</div>"};
  }

  function totals() {
    const {start, finish, controls} = view === "period" ? range("period", names.at(-1)) : {
      start: names[0], finish: names[index], controls: '<div class="cluster">From ' + names[0] +
        " through " + sel("billThrough", names, names[index], "Through billing month") + "</div>",
    };
    if (start > finish) return controls + note("Invalid period", "Choose an end month on or after the start month.", true);
    const selected = months.slice(names.indexOf(start), names.indexOf(finish) + 1);
    const missing = selected.filter(m => m.charge === null);
    const sum = status => selected.reduce((n, m) => n + (m.status === status ? amount(m.charge) : 0n), 0n);
    const actual = sum("actual"), forecast = sum("projected");
    const budget = selected.reduce((n, m) => n + amount(m.budget), 0n);
    const count = status => selected.filter(m => m.status === status).length;
    return controls + (missing.length ? note("Incomplete period", "Supply missing charges for " +
      missing.map(m => m.month).join(", ") + ". Only known amounts appear in the split.", true) : "") +
      row("Actual (" + count("actual") + ")", money(actual)) +
      row("Supplied projection (" + count("projected") + ")", money(forecast)) +
      row("Total charge", money(missing.length ? null : actual + forecast)) +
      row("Budget", money(budget)) +
      row("Variance · charge minus budget", money(missing.length ? null : actual + forecast - budget));
  }

  function percent(delta, prior) {
    if (!prior) return "No % · zero base";
    if (delta === 0n) return "0%";
    const divisor = abs(prior), numerator = abs(delta) * 10000n;
    let units = numerator / divisor;
    const twice = numerator % divisor * 2n;
    if (twice > divisor || (twice === divisor && units % 2n)) units++;
    const negative = (delta < 0n) !== (prior < 0n);
    if (units === 0n) return negative ? "&gt;−0.01%" : "&lt;0.01%";
    return (negative ? "−" : "") + decimal(units, 2) + "%";
  }

  function movements() {
    const {start, finish, controls} = range("movement", names[1] || names[0]);
    if (start >= finish) return controls + note("Choose two different months", "Select a later end month.", true);
    const lookup = month => new Map(itemized[names.indexOf(month)].products.map(p => [p.product, p]));
    const before = lookup(start), after = lookup(finish);
    const entries = [...new Set([...before.keys(), ...after.keys()])].map(product => {
      const from = before.get(product), to = after.get(product);
      const prior = amount(from?.value ?? null), next = amount(to?.value ?? null);
      const delta = prior === null || next === null ? null : next - prior;
      return {product, from, to, delta, prior, magnitude: delta === null ? -1n : abs(delta)};
    });
    entries.sort((a, b) => a.magnitude === b.magnitude ?
      (a.product < b.product ? -1 : a.product > b.product ? 1 : 0) : a.magnitude > b.magnitude ? -1 : 1);
    const size = 50, page = Number(settings.movementPage || 0);
    const pager = entries.length > size ? sel("movementPage",
      Array.from({length: Math.ceil(entries.length / size)}, (_, i) => [i, "Page " + (i + 1)]), page, "Product changes page") : "";
    const endpoint = p => !p?.charge_source ? "Not itemized" :
      esc(p.value ?? "Unknown") + " · " + p.charge_source + (p.state === "reported_credit" ? " credit" : "");
    return controls + '<p class="sub">Largest absolute changes first · ' + currency +
      '. Percent uses the signed starting charge, rounded to two places. Missing items stay unranked.</p>' +
      '<div class="cluster">Inspect ' + drill(start) + drill(finish) + pager + "</div>" +
      (entries.slice(page * size, (page + 1) * size).map(({product, from, to, delta, prior}) => {
        return row("<strong>" + esc(product) + "</strong><br>" + endpoint(from) + " → " + endpoint(to),
          delta === null ? "Unranked" : signed(delta) + "<br>" + percent(delta, prior));
      }).join("") || '<p class="sub">No product detail for either month.</p>');
  }

  function exceptions() {
    const remedy = {
      missing_control: "Supply the billing control charge.",
      missing_itemization: "Add product charges for this month.",
      partial: "Check for omitted products or understated charges.",
      unknown_components: "Fill blank product amounts, even when the residual is zero.",
      over_itemized: "Check for duplicate amounts, omitted credits or an incorrect control.",
    };
    return issues.map(({month, result, residual}) => '<div class="row"><div class="grow">' +
      drill(month) + "<b>" + result.replaceAll("_", " ") + '</b><p class="small">' + remedy[result] +
      '</p></div><b class="right">Residual<br>' + money(amount(residual)) + "</b></div>").join("") ||
      "<p>All supplied billing months reconcile.</p>";
  }

  const content = {chart, running: totals, period: totals, changes: movements, issues: exceptions};
  return '<div id="billing-analysis">' + card("Contract trends · " + esc(contract.solution),
    content[view](), sel("billingView", options, view, "Billing view")) + "</div>";
}
