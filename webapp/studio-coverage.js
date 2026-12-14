// The queue spans adjacent usage months. Matrix cells retain the original month boundaries.
"use strict";
function StudioCoverage(model, {esc, btn, sel, shift, inspect}) {
  const missing = "Missing capacity", unresolved = "Unresolved registration",
    outside = "Outside model", excluded = "Fully excluded", partial = "Partial EXCLUDE89",
    inactive = "Known inactive", zero = "Measured zero", measured = "Measured";
  const advice = new Map([
    [missing, "Check SMF 70-1 intervals and writer mapping. Add the missing records and rerun with the same site model."],
    [unresolved, "Capacity is present. Check SMF 89-1 recording coverage, product mappings or explicit hourly activity, then rerun."],
    [outside, "Check the site model dates and usage period. Extend the model and supply matching records if these hours should be included."],
    [excluded, "Review the EXCLUDE89 scope and resume time. Full exclusions have no eligible reading, even when withheld usage is zero."],
  ]);
  const stamp = h => h.slice(0, 16).replace("T", " ");
  const name = ({cpc, product}) => cpc + " · " + (product ?? "Whole CPC");
  const months = [...model.monthly].sort((a, b) => a.usage.localeCompare(b.usage));
  const machines = new Map(), scopes = new Map(), groups = new Map(), cells = [];
  for (const point of model.hours) {
    if (!machines.has(point.cpc)) machines.set(point.cpc, {hours: new Map(), roster: new Set()});
    const machine = machines.get(point.cpc);
    machine.hours.set(point.hour, point);
    for (const id of Object.keys(point.lpar_means)) machine.roster.add(id);
  }
  for (const {cpc, lpar} of model.missing ?? []) if (lpar) machines.get(cpc)?.roster.add(lpar);

  function classify(point, product) {
    if (!point) return outside;
    if (!point.complete) return missing;
    if (product === null) return Object.values(point.lpar_means).every(v => Number(v) === 0) ? zero : measured;
    const decision = Object.hasOwn(point.product_exclusions ?? {}, product) && point.product_exclusions[product];
    if (decision?.status === "excluded") return excluded;
    if (!Object.hasOwn(point.product_means, product)) return unresolved;
    if (decision?.status === "partial") return partial;
    if (!point.active_product_lpars[product].length) return inactive;
    return Number(point.product_means[product]) === 0 ? zero : measured;
  }

  function finish(scope) {
    const run = scope.run;
    if (!run) return;
    const key = JSON.stringify([run.reason, run.first, run.last]);
    if (!groups.has(key)) groups.set(key, {...run, affected: []});
    groups.get(key).affected.push(scope);
    scope.run = null;
  }
  for (const month of months) {
    const hours = Array.from({length: month.expected_hours}, (_, i) => shift(month.period_start, i));
    for (const {cpc, product, observed} of month.rows) {
      const key = JSON.stringify([cpc, product]);
      if (!scopes.has(key)) scopes.set(key, {cpc, product, machine: machines.get(cpc), periods: new Map()});
      const scope = scopes.get(key);
      const cell = {scope, month, observed, hours, counts: new Map(), id: cells.length};
      cells.push(cell);
      scope.periods.set(month, cell);
      for (const h of hours) {
        const reason = classify(scope.machine.hours.get(h), product);
        cell.counts.set(reason, (cell.counts.get(reason) ?? 0) + 1);
        if (scope.run && (scope.run.reason !== reason || shift(scope.run.last, 1) !== h)) finish(scope);
        if (advice.has(reason)) {
          scope.run ??= {reason, first: h, count: 0};
          scope.run.last = h;
          scope.run.count++;
        }
      }
    }
  }
  for (const scope of scopes.values()) finish(scope);
  const priority = [...advice.keys()];
  const issues = [...groups.values()].sort((a, b) =>
    priority.indexOf(a.reason) - priority.indexOf(b.reason) || b.count - a.count || a.first.localeCompare(b.first));
  const rows = [...scopes.values()];
  const countLabel = (n, unit) => n + " " + unit + (n === 1 ? "" : "s");
  const describe = issue => issue.reason + " · " + stamp(issue.first) +
    (issue.count > 1 ? " – " + stamp(issue.last) : "") + " · " + issue.count + " h · " + countLabel(issue.affected.length, "scope");
  let issue = issues[0], scope = issue?.affected[0] ?? rows[0], hour = issue?.first ?? cells[0].hours[0];
  let page = 0, expanded = false, filter = "";
  const pageSize = 20;
  const period = (h) => [...scope.periods.values()].find(c => h >= c.hours[0] && h <= c.hours.at(-1));
  const status = h => classify(scope.machine.hours.get(h), scope.product);
  // Never allow Capacity's ordinary peak fallback to stand in for an unavailable hour.
  function target(direction) {
    if (!direction) return advice.has(status(hour)) ? null : hour;
    const periods = [...scope.periods.values()];
    if (direction < 0) periods.reverse();
    for (const cell of periods) {
      if (!cell.observed) continue;
      const match = direction < 0 ? cell.hours.findLast(h => h < hour && !advice.has(status(h))) :
        cell.hours.find(h => h > hour && !advice.has(status(h)));
      if (match) return match;
    }
  }
  function evidence(point, reason) {
    if (!point) return "";
    if (reason === missing) {
      const absent = [...scope.machine.roster].filter(id => !Object.hasOwn(point.lpar_means, id));
      return absent.length ? "Missing CPC readings · " + absent.map(esc).join(", ") : "Affected LPARs unknown";
    }
    if (reason === unresolved) return "Affected LPARs unknown";
    const {product} = scope;
    const reading = WorkbenchView.observedHours({hours: [point], contributor_roster: model.contributor_roster}, period(hour).month, scope.cpc, product, null)[0];
    const amount = reading.value == null ? null : WorkbenchView.exactReading(reading);
    const eligible = reading.contributors.map(r => esc(r.name) + " (" + esc(r.source) + " MSU)");
    return [amount == null ? "" : WorkbenchView.decimal(amount) + " MSU retained",
      eligible.length ? "Included " + eligible.join(", ") : "",
      reading.withheldReadings.length ? "Withheld " + reading.withheldReadings.map(esc).join(", ") : ""]
      .filter(Boolean).join(" · ");
  }
  function inspector() {
    const cell = period(hour), reason = status(hour), point = scope.machine.hours.get(hour);
    const hours = issue ? cell.hours.filter(h => h >= issue.first && h <= issue.last) :
      filter ? cell.hours.filter(h => status(h) === filter) : cell.hours;
    const picks = issue ? issue.affected : [scope];
    const spans = issue ? [...scope.periods.values()].filter(c => c.hours[0] <= issue.last && c.hours.at(-1) >= issue.first) : [cell];
    const jump = (direction, label) => {
      const h = target(direction);
      return h ? btn("coverageJump:" + direction, label + " · " + stamp(h), "", "btn compact") : "";
    };
    const actions = advice.has(reason) ? jump(-1, "Previous measured") + jump(1, "Next measured") : jump(0, "Open Capacity");
    const counts = [...priority, zero, inactive, partial, measured].filter(k => cell.counts.has(k))
      .map(k => k + " " + cell.counts.get(k)).join(" · ");
    return `<div class="stack" id="coverage-inspector" tabindex="-1">
      ${issues.length ? `<div><h3>Issue queue</h3><p class="small">${priority.map(k =>
        k + " · " + issues.filter(g => g.reason === k).length).join(" &nbsp; / &nbsp; ")}</p></div>` : ""}
      ${issues.length ? sel("coverageIssue", [["all", "Choose an issue"], ...issues.map((g,i) => [i, describe(g)])],
        issue ? issues.indexOf(issue) : "all", "Coverage issue") : "<b>No coverage gaps</b>"}
      ${issue ? `<div><b>${describe(issue)}</b><p class="small">${picks.slice(0,6).map(s => esc(name(s))).join(" • ")}${picks.length > 6 ? " …" : ""}</p></div>` : ""}
      <div class="cluster">
      ${picks.length > 1 ? sel("coverageScope", picks.map((s,i) => [i,name(s)]), picks.indexOf(scope), "Affected scope") : ""}
      ${spans.length > 1 ? sel("coveragePeriod", spans.map(c => [c.id,c.month.usage]), cell.id, "Affected usage month") : ""}
      ${!issue && cell.counts.size > 1 ? sel("coverageFilter", [["", "All hour statuses"],
        ...Array.from(cell.counts, ([k,n]) => [k, k + " (" + n + ")"])], filter, "Filter hours by status") : ""}
      ${sel("coverageHour", hours.map(h => [h, stamp(h) + " · " + status(h)]), hour, "Site hour")}
      </div>
      <div><b>${esc(name(scope))} · ${cell.month.usage} · ${cell.observed}/${cell.hours.length} observed</b>
      <p class="small">${counts}</p></div>
      <div><b>${stamp(hour)} · ${reason}</b><p>${evidence(point, reason)}</p>
      <p>${advice.get(reason) ?? "This hour counts toward observed coverage."}</p></div>
      <div class="cluster">${actions || "No measured hour for this scope in the report."}</div></div>`;
  }
  function matrix() {
    const body = rows.slice(page * pageSize, (page + 1) * pageSize).map(s => {
      const columns = months.map(m => {
        const c = s.periods.get(m);
        if (!c) return "<td>—</td>";
        const value = c.observed + "/" + m.expected_hours;
        return "<td>" + btn("coverageCell:" + c.id, value, "", c.observed < m.expected_hours ? "btn compact" : "link",
          name(s) + " · " + m.usage + " · " + value) + "</td>";
      });
      return `<tr><th scope="row">${esc(s.cpc)}<br>${esc(s.product ?? "Whole CPC")}</th>${columns.join("")}</tr>`;
    });
    return `<div class="cluster"><h3>Observed / expected hours</h3>
      ${rows.length > pageSize ? sel("coveragePage", Array.from({length: Math.ceil(rows.length / pageSize)},
        (_,i) => [i, "Page " + (i+1)]), page, "Coverage page") : ""}</div>
      <p class="small">Select a count to review any hour. A dash means the scope was not reported.</p>
      <div class="scroll"><table aria-label="Usage month coverage"><thead><tr><th>CPC / Product</th>
      ${months.map(m => "<th>" + esc(m.usage) + "</th>").join("")}</tr></thead><tbody>${body.join("")}</tbody></table></div>`;
  }
  function render() {
    return `<section class="panel pad stack" id="coverage" style="overflow-wrap:anywhere">
      <div class="cluster between"><div><h2>Usage coverage</h2>
      <p class="small">${countLabel(rows.length, "scope")} · ${countLabel(months.length, "usage month")} · ${countLabel(issues.length, "issue span")}</p></div>
      ${btn("coverageToggle", expanded ? "Hide coverage" : "Review coverage", "", "btn compact")}</div>
      ${expanded ? `<p class="small">${months[0].usage_period === "bmc" ? "Day 2 through day 1" : "Calendar months"} · Site time, both endpoints included.
      Issues group identical spans by cause. Check capacity and registration before dates and exclusions.</p>
      ${inspector()}${matrix()}` : ""}</section>`;
  }
  function act(action, value) {
    switch (action) {
      case "coverageToggle": expanded = !expanded; break;
      case "coveragePage": page = +value; break;
      case "coverageIssue":
        if (value !== "all") {
          filter = "";
          issue = issues[+value];
          scope = issue.affected[0];
          hour = issue.first;
        }
        break;
      case "coverageScope": scope = issue.affected[+value]; break;
      case "coveragePeriod": hour = cells[+value].hours.find(h => h >= issue.first); break;
      case "coverageFilter":
        filter = value;
        if (filter) hour = period(hour).hours.find(h => status(h) === filter);
        break;
      case "coverageHour": hour = value; break;
      case "coverageCell": {
        issue = null;
        filter = "";
        const cell = cells[+value];
        scope = cell.scope;
        const first = priority.find(k => cell.counts.has(k));
        hour = first ? cell.hours.find(h => status(h) === first) : cell.hours[0];
        break;
      }
      case "coverageJump": {
        const h = target(+value);
        if (h) inspect(period(h).month, scope.cpc, scope.product, h);
        return;
      }
    }
  }
  return {render, act};
}
