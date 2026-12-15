/* Read only the inert data block. No archive bytes or pages go to the UI. */
"use strict";
importScripts("./smf-engine.js", "./analysis.js", "./studio-evidence-data.js");

function check(ok) {
  if (!ok) throw new Error("Incompatible report");
}
const nameOK = value => typeof value === "string" && value.trim().length > 0;
const record = value => value && typeof value === "object" && !Array.isArray(value);
const msu = value => (typeof value === "number" || (typeof value === "string" && /^\d+(\.\d+)?([Ee][+-]?\d+)?$/.test(value))) &&
  Number(value) >= 0 && Number(value) <= Number.MAX_SAFE_INTEGER;
const same = (a, b) => Math.abs(a - b) <= Math.max(1, a, b) * 1e-10;

// Check ties without rounding distinct readings into the same peak. With 1,024
// partitions this bound also keeps the sum within the engine's 28 decimal digits.
// For higher precision retain the supplied times and validate each as before.
function exactSum(values) {
  let sum = 0n;
  for (const value of values) {
    if (!/^\d{1,12}(\.\d{1,12})?$/.test(value)) return null;
    const [whole, fraction = ""] = String(value).split(".");
    sum += BigInt(whole + fraction.padEnd(12, "0"));
  }
  return sum;
}

function readHour({cpc, hour, complete, lpar_means, product_means, active_product_lpars = {}, product_exclusions = {}}) {
  check(nameOK(cpc) && typeof hour === "string" && /^\d{4}-\d\d-\d\dT\d\d:00:00$/.test(hour) &&
    new Date(hour + "Z").toISOString() === hour + ".000Z" && typeof complete === "boolean");
  check(record(lpar_means) && record(product_means) && record(active_product_lpars) && record(product_exclusions));
  const lpars = Object.keys(lpar_means);
  check((!complete || lpars.length) && lpars.every(key => nameOK(key) && msu(lpar_means[key])));
  const members = list => Array.isArray(list) && new Set(list).size === list.length &&
    list.every(key => nameOK(key) && Object.hasOwn(lpar_means, key));
  const total = list => list.reduce((sum, key) => sum + Number(lpar_means[key]), 0);
  for (const [product, list] of Object.entries(active_product_lpars)) {
    check(complete && nameOK(product) && members(list) &&
      (Object.hasOwn(product_means, product) || product_exclusions[product]?.status === "excluded"));
  }
  const decisions = Object.create(null);
  for (const [product, {status, eligible_lpars, withheld_active_lpars, raw_product_msu}] of Object.entries(product_exclusions)) {
    check(nameOK(product) && members(withheld_active_lpars));
    if (status === "unknown_activity" || status === "missing_capacity") {
      check(complete === (status === "unknown_activity") && !Object.hasOwn(active_product_lpars, product) &&
        !withheld_active_lpars.length && eligible_lpars === null && raw_product_msu === null);
    } else {
      check(["excluded", "partial", "no_active_match"].includes(status) && members(eligible_lpars) && msu(raw_product_msu));
      const active = active_product_lpars[product], combined = [...eligible_lpars, ...withheld_active_lpars];
      check(Array.isArray(active) && members(combined) && active.length === combined.length &&
        active.every(key => combined.includes(key)) && same(total(active), raw_product_msu));
      check((status === "excluded") === !Object.hasOwn(product_means, product));
      if (status === "excluded") check(!eligible_lpars.length);
      else check((status === "partial") === Boolean(withheld_active_lpars.length) && (!withheld_active_lpars.length || eligible_lpars.length));
    }
    decisions[product] = {status, eligible_lpars, withheld_active_lpars, raw_product_msu};
  }
  for (const [product, value] of Object.entries(product_means)) {
    const list = decisions[product] ? decisions[product].eligible_lpars : active_product_lpars[product];
    check(complete && nameOK(product) && msu(value) && members(list) && same(total(list), value));
  }
  return {cpc, hour, complete, lpar_means, product_means, active_product_lpars, product_exclusions: decisions};
}

function usageReport(data, keepOrder = false, compareIndex = null) {
  check(data.hours.length && data.monthly.length && data.monthly.length <= 1200);
  const hours = data.hours.map(readHour);
  // Limit the hour × roster expansion and option lists built by Overview.
  const rosters = new Map();
  for (const {cpc, lpar_means} of hours) {
    if (!rosters.has(cpc)) rosters.set(cpc, new Set());
    for (const key of Object.keys(lpar_means)) rosters.get(cpc).add(key);
  }
  const missing = data.missing.map(({cpc, lpar}) => {
    check(nameOK(cpc) && nameOK(lpar));
    rosters.get(cpc).add(lpar);
    return {cpc, lpar};
  });
  // Index each site-local hour once, including day-2 windows that cross calendar months.
  const basis = data.monthly[0].usage_period;
  check(basis === "calendar" || basis === "bmc");
  const groups = new Map();
  for (const point of hours) {
    const size = rosters.get(point.cpc).size;
    check(size && size <= 1024 && point.complete === (Object.keys(point.lpar_means).length === size));
    const usage = new Date(Date.parse(point.hour + "Z") - (basis === "bmc" ? 24 * SMF.HOUR : 0)).toISOString().slice(0, 7);
    if (!groups.has(usage)) groups.set(usage, new Map());
    const byCpc = groups.get(usage);
    if (!byCpc.has(point.cpc)) byCpc.set(point.cpc, []);
    const series = byCpc.get(point.cpc);
    check(!series.length || series.at(-1).hour < point.hour);
    series.push(point);
  }
  const monthly = data.monthly.map(({usage, usage_period, period_start, period_end_exclusive, expected_hours, rows}) => {
    const series = groups.get(usage);
    check(series && rows.length <= 10000 && usage_period === basis && period_start === usage + (basis === "bmc" ? "-02" : "-01") + "T00:00:00");
    const end = new Date(period_start + "Z");
    end.setUTCMonth(end.getUTCMonth() + 1);
    check(typeof period_end_exclusive === "string" && end.toISOString() === period_end_exclusive + ".000Z" && expected_hours === (end - Date.parse(period_start + "Z")) / SMF.HOUR);
    groups.delete(usage);
    if (compareIndex) compareIndex.series.set(usage, series);
    const scopes = new Set();
    const scopeKey = (cpc, product) => JSON.stringify([cpc, product]);
    const summary = rows.map(({cpc, product, observed, excluded = 0, outside_model, levels}) => {
      const points = series.get(cpc), key = scopeKey(cpc, product);
      check(points && (product === null || nameOK(product)) && !scopes.has(key) && outside_model === expected_hours - points.length);
      scopes.add(key);
      const values = new Map();
      let withheld = 0;
      for (const point of points) {
        if (!point.complete) continue;
        if (product === null) values.set(point.hour, Object.values(point.lpar_means).reduce((n, v) => n + Number(v), 0));
        else if (Object.hasOwn(point.product_means, product)) values.set(point.hour, Number(point.product_means[product]));
        else if (point.product_exclusions[product]?.status === "excluded") withheld++;
      }
      check(observed === values.size && excluded === withheld && Array.isArray(levels) && Boolean(levels.length) === Boolean(observed));
      if (observed) {
        check(Array.isArray(levels[0]) && levels[0].length === 2);
        const [peak, times] = levels[0];
        check(msu(peak) && same(Math.max(...values.values()), peak) && Array.isArray(times) && times.length && times.length <= observed &&
          times.every((time, i) => (!i || times[i - 1] < time) && same(values.get(time), peak)));
        const target = exactSum([peak]), listed = new Set(times);
        if (target !== null) for (const point of points) {
          if (!same(values.get(point.hour), peak)) continue;
          const total = exactSum(product === null ? Object.values(point.lpar_means) : [point.product_means[product]]);
          if (total !== null) check(total <= target && (total === target) === listed.has(point.hour));
        }
      }
      return {cpc, product, observed, excluded, outside_model, levels: observed ? [levels[0]] : []};
    });
    for (const [cpc, points] of series) {
      check(scopes.has(scopeKey(cpc, null)));
      for (const point of points) for (const product of Object.keys(point.product_means)) check(scopes.has(scopeKey(cpc, product)));
    }
    return {usage, usage_period, period_start, period_end_exclusive, expected_hours, rows: summary};
  });
  check(!groups.size);
  if (compareIndex) compareIndex.roster = rosters;
  const report = {hours, missing, monthly};
  // Preserve validated numeric roster order from a ZIP without widening
  // the usage-only export allowlist.
  if (keepOrder) {
    report.contributor_roster = Object.fromEntries([...rosters].map(([cpc, roster]) =>
      [cpc, WorkbenchView.numericRosterOrder(data, cpc, roster)]).filter(([, order]) => order));
  }
  return report;
}

function productUsage(report, {usage, cpc, product}) {
  const month = report.monthly.find(item => item.usage === usage);
  check(month && nameOK(product));
  const rows = month.rows.filter(row => row.cpc === cpc && (row.product === null || row.product === product));
  check(rows.length === 2);
  const onlyProduct = values => Object.hasOwn(values, product) ? {[product]: values[product]} : {};
  const hours = [], roster = new Set();
  for (const point of report.hours) {
    if (point.cpc !== cpc) continue;
    const included = point.hour >= month.period_start && point.hour < month.period_end_exclusive;
    for (const name of Object.keys(point.lpar_means)) roster.add(name);
    if (included) hours.push({...point, product_means: onlyProduct(point.product_means),
      active_product_lpars: onlyProduct(point.active_product_lpars), product_exclusions: onlyProduct(point.product_exclusions)});
  }
  // A partition seen only in another month still belongs to the CPC roster.
  for (const item of report.missing) if (item.cpc === cpc) roster.add(item.lpar);
  // The full copy's missing pairs lack timestamps. Rebuild only this window's gaps.
  const missing = [];
  for (const lpar of roster) {
    if (hours.some(point => !point.complete && !Object.hasOwn(point.lpar_means, lpar))) missing.push({cpc, lpar});
  }
  return usageReport({hours, missing, monthly: [{...month, rows}]});
}

// Only called on a validated, single-product projection. Rebuild every
// identifier-bearing field, then run the saved-report checks on the result.
function aliasProduct({hours, missing, monthly: [month]}, source) {
  const roster = new Set(hours.flatMap(point => Object.keys(point.lpar_means)));
  for (const {lpar} of missing) roster.add(lpar);
  const original = new Set([...roster, hours[0].cpc, ...month.rows.map(row => row.product)]);
  const nextName = prefix => {
    let index = 0;
    return () => {
      let name;
      do { name = prefix + (++index); } while (original.has(name));
      return name;
    };
  };
  const cpc = nextName("Machine-")(), product = nextName("Product-")();
  // Preserve known engine order. If numeric keys already lost that order,
  // keep numeric aliases so Overview still withholds order-sensitive rankings.
  const order = WorkbenchView.numericRosterOrder(source, hours[0].cpc, roster);
  const nextLpar = nextName(order === null ? "" : "Partition-");
  const names = new Map([...roster].map(name => [name, nextLpar()]));
  const rename = name => names.get(name);
  const one = (map, convert) => {
    const values = Object.values(map);
    return values.length ? {[product]: convert(values[0])} : {};
  };
  const rows = month.rows.map(row => ({...row, cpc, product: row.product === null ? null : product}));
  return usageReport({
    monthly: [{...month, rows}],
    missing: missing.map(item => ({cpc, lpar: rename(item.lpar)})),
    hours: hours.map(({hour, complete, lpar_means, product_means, active_product_lpars, product_exclusions}) => ({
      cpc, hour, complete,
      lpar_means: Object.fromEntries((order && complete ? order : Object.keys(lpar_means)).map(name => [rename(name), lpar_means[name]])),
      product_means: one(product_means, value => value),
      active_product_lpars: one(active_product_lpars, list => list.map(rename)),
      product_exclusions: one(product_exclusions, ({status, eligible_lpars, withheld_active_lpars, raw_product_msu}) => ({
        status, eligible_lpars: eligible_lpars === null ? null : eligible_lpars.map(rename),
        withheld_active_lpars: withheld_active_lpars.map(rename), raw_product_msu
      }))
    }))
  });
}

const format = "workbench-usage-v1";
const limit = "Choose a smaller report. The JSON, ZIP and expanded summary must each fit within 128 MiB.";

async function sha256(bytes) {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("");
}

async function readReport(bytes, studio) {
  const decoder = new TextDecoder("utf-8", {fatal: true});
  if (bytes[0] !== 0x50 || bytes[1] !== 0x4b) {
    const copy = JSON.parse(decoder.decode(bytes));
    check(copy.format === format);
    return {report: usageReport(copy)};
  }
  const entries = await SMF.zipEntries(bytes, name => name === "summary.html");
  check(entries.length === 1);
  const html = decoder.decode(entries[0].data);
  check(html.split('<script id="report" type="application/json">', 3).length === 2);
  const data = WorkbenchView.reportEvidence(html), report = usageReport(data, true);
  const studioEvidence = studio && await StudioEvidenceData.read(bytes, report,
    studio.activity === true, studio.billing === true, data.prices === true, SMF.MAX_BYTES - entries[0].data.length);
  return {report, studioEvidence};
}

// Compare the same site-local hour grid and roster even when coverage differs.
async function comparisonInput(file) {
  const copy = JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer()));
  check(copy.format === format);
  const index = {series: new Map()};
  index.monthly = usageReport(copy, false, index).monthly;
  return index;
}

async function compareUsage(before, after) {
  if (before.size + after.size > 32 * 1024 * 1024) return {error: "Choose two usage JSON files totaling at most 32 MiB."};
  const left = await comparisonInput(before), right = await comparisonInput(after);
  const basis = left.monthly[0].usage_period;
  check(basis === right.monthly[0].usage_period && left.monthly.length === right.monthly.length);
  for (const [cpc, roster] of left.roster) {
    const other = right.roster.get(cpc);
    check(other?.size === roster.size && [...roster].every(name => other.has(name)));
  }
  const months = new Map(right.monthly.map(month => [month.usage, month]));
  const summary = [], changes = [];
  const key = row => JSON.stringify([row.cpc, row.product]);
  const reading = (point, product) => Object.hasOwn(point.product_means, product) ? point.product_means[product] : null;
  for (const {usage, rows} of left.monthly) {
    const month = months.get(usage);
    check(month && rows.length === month.rows.length);
    for (const [cpc, a] of left.series.get(usage)) {
      const b = right.series.get(usage).get(cpc);
      check(a.length === b?.length && a.every((point, i) => point.hour === b[i].hour));
    }
    const matches = new Map(month.rows.map(row => [key(row), row]));
    for (const row of rows) {
      const {cpc, product} = row, match = matches.get(key(row));
      check(match);
      const a = left.series.get(usage).get(cpc), b = right.series.get(usage).get(cpc);
      if (product === null) continue;
      let regained = 0, lost = 0, changed = 0;
      for (let i = 0; i < a.length; i++) {
        const oldValue = reading(a[i], product), newValue = reading(b[i], product);
        if (oldValue === newValue) continue;
        let change;
        if (oldValue === null) { regained++; change = "Regained"; }
        else if (newValue === null) { lost++; change = "Lost"; }
        else {
          const x = WorkbenchView.scaledMsu(oldValue), y = WorkbenchView.scaledMsu(newValue);
          check(x !== null && y !== null);
          if (x === y) continue;
          changed++;
          change = "Changed";
        }
        changes.push([usage, cpc, product, a[i].hour.slice(0, 16).replace("T", " "), change, oldValue, newValue]);
        if (changes.length > 50000) return {error: "More than 50,000 differences. Compare smaller usage copies."};
      }
      summary.push([usage, cpc, product, row.observed, match.observed, regained, lost, changed]);
    }
  }
  check(summary.length);
  return {summary, changes, period: basis === "bmc" ? "Day-2 usage months" : "Calendar months"};
}

self.onmessage = async ({data: {before, after, file, report, scope, aliases, assumptions, digestOnly, checkedDigest, studio}}) => {
  try {
    if (before && after) return self.postMessage(await compareUsage(before, after));
    if (report) {
      // Rebuild the same allowlist even for a previously opened report.
      const usage = usageReport(report);
      const selected = scope ? productUsage(usage, scope) : usage;
      if (aliases) check(scope && !assumptions);
      const copy = new Blob([JSON.stringify({format, ...(aliases ? aliasProduct(selected, report) : selected)})], {type: "application/json"});
      if (copy.size > SMF.MAX_BYTES) return self.postMessage({error: limit});
      if (assumptions && scope) {
        return self.postMessage({sha256: await sha256(await copy.arrayBuffer())});
      }
      self.postMessage({copy});
    } else {
      if (file.size > SMF.MAX_BYTES) return self.postMessage({error: limit});
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (digestOnly || checkedDigest) {
        if (!self.crypto?.subtle) return self.postMessage({error: "SHA-256 is unavailable. Use HTTPS or the local launcher in a supported browser."});
        const digest = await sha256(bytes);
        if (digestOnly) return self.postMessage({sha256: digest});
        // Check the same bytes that will be parsed, even if the file changed on disk.
        if (digest !== checkedDigest) return self.postMessage({error: "The report changed after calculation. Check the file again."});
      }
      const opened = await readReport(bytes, studio);
      self.postMessage({report: {...opened.report, prices: false}, studioEvidence: opened.studioEvidence});
    }
  } catch (error) {
    if (before && after) return self.postMessage({error: "Cannot compare. Use valid Cost Analyzer usage JSON copies with matching usage periods, modeled hours, CPCs, LPAR rosters and products."});
    self.postMessage({error: report ? "Cannot create a usage copy. Check the report’s usage data and coverage." :
      digestOnly ? "Cannot calculate SHA-256. Check the file and select it again." :
      error.message.includes("128 MiB") ? limit :
      "Cannot open this report. Choose a Cost Analyzer usage-only JSON or an intact ZIP from the current cost_analyzer.py CLI with one summary.html, or use Analyze SMF files for captures."});
  }
};
