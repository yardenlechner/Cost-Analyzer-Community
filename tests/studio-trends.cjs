"use strict";
const assert = require("node:assert/strict");
require("../webapp/trends.js");
const { source, range, buckets, summarize } = globalThis.StudioTrends;
const stamp = (d) => new Date(d).toISOString().slice(0, 19);
function period(usage, usage_period = "calendar") {
  const start = new Date(usage + (usage_period === "bmc" ? "-02" : "-01") + "T00:00:00Z");
  const end = new Date(start);
  end.setUTCMonth(end.getUTCMonth() + 1);
  return {
    usage,
    usage_period,
    period_start: stamp(start),
    period_end_exclusive: stamp(end),
    expected_hours: (end - start) / 3600000,
  };
}
function readings(m, v) {
  const start = Date.parse(m.period_start + "Z");
  return Array.from({ length: m.expected_hours }, (_, i) => ({
    hour: stamp(start + i * 3600000),
    cpc: "C",
    complete: true,
    lpar_means: { A: String(v), B: 0 },
    product_means: { P: v, Q: v },
    active_product_lpars: { P: ["A"], Q: ["A"] },
  }));
}
function make(monthly, hours, extra = {}) {
  return source({ model: { monthly, hours }, cpc: "C", month: monthly.at(-1).usage, ...extra });
}
function series(src, overrides = {}) {
  return buckets(src, {
    ...range(src, "3"),
    grain: "month",
    metric: "peak",
    compare: "previous",
    ...overrides,
  });
}

// Explicit gaps, a known zero, non-coincident product peaks and another CPC.
const months = ["2024-01", "2024-11", "2024-12", "2025-01"].map((m) => period(m));
const hours = months.flatMap((m, i) => readings(m, [60, 0, 100, 120][i]));
hours.at(-1).product_means.P = 0;
hours.push({ ...hours[0], cpc: "Other", lpar_means: { C: 999 } });
const rates = { P: 2, Q: 3 };
const s = make(months, hours, { rates });
const rows = series(s);
assert.deepEqual(
  rows.map((r) => r.value),
  [0, 100, 120],
);
assert.deepEqual(
  rows.map((r) => r.change),
  [null, null, 20],
);
assert.deepEqual(
  series(s, { metric: "cost" }).map((r) => r.value),
  [null, null, null],
);
const demo = make(months, hours, { demo: true, rates });
assert.deepEqual(
  series(demo, { metric: "cost" }).map((r) => r.value),
  [0, 500, 600],
);
const yr = series(s, { ...range(s, "12"), compare: "year" });
assert.equal(yr.length, 12);
assert.equal(yr.at(-1).change, 100);
assert.ok(yr.slice(0, 9).every((r) => r.n === 0 && r.value === null));
assert.equal(summarize(s, rows[0].start, rows[2].end, "average").value, (744 * 220) / 2208);
assert.equal(series(s, { grain: "week", ...range(s, "week") })[0].expected, 168);
assert.equal(series(s, { grain: "hour", ...range(s, "day") }).length, 24);
assert.equal(series(demo, { metric: "cost", start: rows[2].start + 24 })[0].value, null);

const clipped = series(s, { start: rows[2].start + 24 })[0];
assert.equal(clipped.clipped, true);
assert.equal(clipped.complete, false);
assert.equal(clipped.change, null);
assert.equal(clipped.value, 120);

// SCRT includes the first day of the following calendar month, even in leap years.
const scrt = ["2024-01", "2024-02"].map((m) => period(m, "bmc"));
const data = scrt.flatMap((m, i) => readings(m, 100 + i));
data[743].lpar_means.A = 119;
data[744].lpar_means.A = 120;
const bmc = make(scrt, data);
assert.deepEqual(
  series(bmc).map((r) => r.value),
  [null, 119, 120],
);
assert.equal(bmc.usage(bmc.end - 1), "2024-02");
assert.equal(bmc.end - bmc.start, 696);
const days = series(bmc, { grain: "day", compare: "year", ...range(bmc, "1") });
assert.equal(days.length, 29);
assert.equal(days[27].prior, null);
assert.equal(days[28].expected, 24);

// Neither incomplete capacity nor unknown product membership implies zero usage.
const sparse = data.slice(744, 751);
sparse[0].complete = false;
sparse[1].product_means.P = null;
sparse[2].active_product_lpars.P = null;
sparse[3].product_means.P = 0;
sparse[3].active_product_lpars.P = [];
sparse[4].product_exclusions = { P: { status: "excluded", eligible_lpars: [] } };
sparse[5].product_exclusions = { P: { status: "partial", eligible_lpars: ["A"] } };
sparse.push(sparse[6]);
const product = make(scrt, sparse, { product: "P", rates, demo: true });
const partial = series(product, { metric: "average" }).at(-1);
assert.equal(partial.unknown, 4);
assert.equal(partial.excluded, 1);
assert.equal(partial.partial, 1);
assert.equal(partial.n, 2);
assert.equal(partial.value, 50.5);
assert.equal(partial.change, null);
assert.equal(series(product, { metric: "cost" }).at(-1).value, null);

// A new Trends root is mounted on every Studio scope change.
const { render, reset } = globalThis.StudioTrends;
const model = {
  monthly: months,
  hours: hours.concat({ ...hours.at(-2), cpc: "D", hour: "2025-01-09T14:00:00" }),
};
function mount(props = {}) {
  const root = { querySelector: () => null };
  render(root, { model, month: "2025-01", cpc: "C", demo: true, rates, ...props });
  root.select = (trend, value) =>
    root.onchange({ target: { dataset: { trend }, value, reportValidity: () => true } });
  return root;
}
let view = mount();
view.select("range", "day");
view.select("metric", "average");
view.select("compare", "year");
view = mount({ cpc: "D" });
assert.match(view.innerHTML, /Average MSU by hour/);
assert.match(view.innerHTML, /2025-01-09T14:00:00/);
assert.match(view.innerHTML, /value="year" selected/);
view.select("range", "custom");
view = mount({ product: "P" });
assert.match(view.innerHTML, /2025-01-09T14:00:00/);
view.select("metric", "cost");
view.select("range", "1");
view.select("budget", "500");
view = mount();
assert.match(view.innerHTML, /Illustrative USD by month/);
assert.doesNotMatch(view.innerHTML, /value="500"/);
view = mount({ demo: false, local: true });
assert.match(view.innerHTML, /Peak MSU by month/);
assert.match(view.innerHTML, /LAC\/R4HA/);
assert.doesNotMatch(view.innerHTML, /Illustrative USD/);
assert.match(mount({ model: { ...model } }).innerHTML, /value="3" selected/);
reset();
assert.match(mount().innerHTML, /value="3" selected/);
console.log("Studio trends passed");
