/* Presentation adapter for the original Workbench report, not a pricing engine. */
"use strict";
globalThis.WorkbenchView = (() => {
  const present = value => value !== null && value !== undefined;
  const own = (map, key) => map && Object.hasOwn(map, key) ? map[key] : undefined;
  const valueOf = value => present(value) && value !== "" && Number.isFinite(Number(value)) ? Number(value) : null;

  function reportEvidence(html) {
    const data = html.match(/<script id="report" type="application\/json">([^<]*)<\/script>/);
    if (!data) throw new Error("Could not read the original Workbench capacity evidence.");
    return JSON.parse(data[1]);
  }

  // The input here is the archive just produced by the engine, not an uploaded ZIP.
  async function archiveJson(archive, members) {
    const buffer = new DataView(archive.buffer, archive.byteOffset, archive.byteLength);
    const u16 = i => buffer.getUint16(i, true), u32 = i => buffer.getUint32(i, true);
    const end = archive.length - 22;
    if (end < 0 || u32(end) !== 0x06054b50) throw new Error("Invalid Workbench report ZIP.");
    const count = u16(end + 10), decoder = new TextDecoder();
    let offset = u32(end + 16);
    const result = {};
    for (let i = 0; i < count; i++) {
      if (offset + 46 > end || u32(offset) !== 0x02014b50) throw new Error("Invalid Workbench report index.");
      const nameSize = u16(offset + 28), name = decoder.decode(archive.subarray(offset + 46, offset + 46 + nameSize));
      if (members.includes(name)) {
        const local = u32(offset + 42), size = u32(offset + 20), method = u16(offset + 10);
        if (u32(local) !== 0x04034b50) throw new Error("Missing Workbench report header.");
        const start = local + 30 + u16(local + 26) + u16(local + 28);
        const bytes = archive.subarray(start, start + size);
        if (method === 0) result[name] = JSON.parse(decoder.decode(bytes));
        else if (method === 8) {
          const content = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
          result[name] = JSON.parse(await new Response(content).text());
        } else throw new Error("Unknown Workbench report compression.");
      }
      offset += 46 + nameSize + u16(offset + 30) + u16(offset + 32);
    }
    return result;
  }

  // JavaScript enumerates array-index property names before other keys,
  // so the source object's order cannot be recovered for numeric aliases.
  function numericRosterOrder(report, cpc, roster) {
    if (![...roster].some(name => String(name >>> 0) === name && name !== "4294967295")) return undefined;
    const order = own(report.contributor_roster, cpc);
    return Array.isArray(order) && order.length === roster.size && new Set(order).size === roster.size &&
      order.every(name => roster.has(name)) ? order : null;
  }

  function observedHours(report, month, cpc, product, lpar) {
    const cpcHours = report.hours.filter(point => point.cpc === cpc && point.hour >= month.period_start && point.hour < month.period_end_exclusive);
    const roster = new Set(cpcHours.flatMap(point => Object.keys(point.lpar_means)));
    for (const missing of report.missing || []) if (missing.cpc === cpc && missing.lpar) roster.add(missing.lpar);
    const names = [...roster].sort();
    const order = numericRosterOrder(report, cpc, roster);
    return cpcHours.map(point => {
      const reading = observation(point, product, lpar, names);
      if (product === null && lpar === null) {
        reading.cpcMeans = point.lpar_means;
        reading.cpcOrder = order;
      }
      // Preserve the source decimals for inclusive comparisons, including CPC sums.
      if (reading.value !== null) reading.terms = lpar !== null ? [point.lpar_means[lpar]] :
        product !== null ? [point.product_means[product]] : Object.values(point.lpar_means);
      return reading;
    });
  }

  // Fixed point with room for the engine's 28 significant digits. Bound both
  // input length and exponent before expanding any saved-report decimal.
  const msuScale = 64;
  function scaledMsu(value) {
    const text = String(value);
    if (text.length > 96) return null;
    const match = text.match(/^(\d+)(?:\.(\d+))?(?:[Ee]([+-]?\d+))?$/);
    if (!match) return null;
    const fraction = match[2] || "";
    const shift = msuScale + Number(match[3] || 0) - fraction.length;
    if (shift < 0 || shift > 80) return null;
    return BigInt(match[1] + fraction) * 10n ** BigInt(shift);
  }

  // analyze.py adds nonnegative means in roster order under Decimal's
  // 28-significant-digit, round-half-even context. Removing a term can
  // change later rounding, so replay those sums instead of subtracting.
  function decimalUnit(value) {
    return 10n ** BigInt(Math.max(0, String(value).length - 28));
  }

  function rosterSum(contributions, omit, bounds) {
    let total = 0n;
    for (const [name, value] of contributions) {
      if (name === omit) continue;
      const bound = bounds?.get(name);
      const sum = total + (bound !== undefined && bound < value ? bound : value), unit = decimalUnit(sum);
      const remainder = sum % unit, lower = sum - remainder;
      const up = remainder * 2n > unit || (remainder * 2n === unit && lower / unit % 2n === 1n);
      total = up ? lower + unit : lower;
    }
    return total;
  }

  function decimal(value) {
    const digits = String(value).padStart(msuScale + 1, "0");
    const fraction = digits.slice(-msuScale).replace(/0+$/, "");
    return digits.slice(0, -msuScale) + (fraction ? "." + fraction : "");
  }

  function reconcileHour(point) {
    if (point.value === null) return null;
    const contributions = new Map();
    let exact = 0n;
    // The product list is ordered. Whole-CPC contributors are displayed
    // alphabetically, so use the explicit roster or original map instead.
    const entries = point.cpcOrder ? point.cpcOrder.map(name => [name, own(point.cpcMeans, name)]) :
      point.cpcMeans ? Object.entries(point.cpcMeans) : point.contributors.map(({name, source}) => [name, source]);
    for (const [name, source] of entries) {
      const value = scaledMsu(source);
      if (value === null) break;
      contributions.set(name, value);
      exact += value;
    }
    if (contributions.size !== point.contributors.length) return null;
    // If every term is exact at the full sum's precision, every subset
    // sum is exact too. Keep this common case linear in the roster size.
    const unit = decimalUnit(exact);
    const replay = [...contributions.values()].some(value => value % unit !== 0n);
    if (replay && point.cpcOrder === null) return {unordered: true};
    const total = replay ? rosterSum(contributions) : exact;
    // Withhold conclusions for unsupported precision or inconsistent evidence.
    if (point.terms.length === 1 && scaledMsu(point.terms[0]) !== total) return null;
    return {contributions, replay, total, unit};
  }

  function exactReading(point) {
    return point.cpcMeans ? reconcileHour(point)?.total : scaledMsu(point.terms[0]);
  }

  function hourChange(points, selected, lpar, hoursBack = 1) {
    const prior = new Date(Date.parse(selected.hour + "Z") - hoursBack * 3600000).toISOString().slice(0, 19);
    const previous = points.find(point => point.hour === prior);
    if (!previous || previous.value === null || selected.value === null)
      return {prior, reason: selected.value === null ? `Selected hour · ${selected.status}` :
        `${hoursBack === 24 ? "Previous day" : "Previous hour"} · ${previous?.status ?? "Outside this usage window or model"}`};
    const reading = point => {
      if (!lpar) return reconcileHour(point);
      const total = exactReading(point);
      return {total, contributions: new Map([[lpar, total]])};
    };
    const before = reading(previous), after = reading(selected);
    if (before?.total == null || after?.total == null)
      return {prior, reason: "Cannot verify the totals at source precision and partition order"};
    const delta = (a, b) => b > a ? "+" + decimal(b - a) : b < a ? "-" + decimal(a - b) : "0";
    const names = new Set([...before.contributions.keys(), ...after.contributions.keys()]);
    const member = (point, name) => point.withheld.includes(name) ? "Withheld" : "Outside scope";
    const rows = [...names].sort().map(name => {
      const a = before.contributions.get(name), b = after.contributions.get(name);
      return [name, a == null ? member(previous, name) : decimal(a),
        b == null ? member(selected, name) : decimal(b), delta(a ?? 0n, b ?? 0n)];
    });
    return {prior, before: decimal(before.total), after: decimal(after.total),
      change: delta(before.total, after.total), rows};
  }

  function usageDays(month) {
    // Use UTC arithmetic only to step through the model's site-local labels.
    const start = Date.parse(month.period_start + "Z"), days = new Map();
    for (let i = 0; i < month.expected_hours; i += 24) {
      const date = new Date(start + i * 3600000).toISOString().slice(0, 10);
      days.set(date, {date, observed: 0, expected: Math.min(24, month.expected_hours - i), hours: []});
    }
    return days;
  }

  function dailyPeaks(points, month) {
    const days = usageDays(month);
    for (const day of days.values()) day.peak = null;
    for (const point of points) {
      if (point.value === null) continue;
      const day = days.get(point.hour.slice(0, 10));
      day.observed++;
      if (day.unverified) continue;
      const value = exactReading(point);
      if (value == null) {
        day.unverified = true;
        day.hours = [];
        day.peak = null;
        continue;
      }
      if (day.peak === null || value > day.peak) {
        day.peak = value;
        day.hours = [];
      }
      if (value === day.peak) day.hours.push(point.hour);
    }
    return [...days.values()].map(day => ({...day, peak: day.peak === null ? null : decimal(day.peak)}));
  }

  // Usage copies retain only the first level. Verify that level against the
  // hourly source values before offering a distinct, lower set of hours.
  function secondPeak(points, [peak, times]) {
    const highest = scaledMsu(peak), first = new Set(times);
    let second = null;
    const hours = [];
    for (const point of points) {
      if (point.value === null) continue;
      const value = exactReading(point);
      if (value == null || highest === null || value > highest) return null;
      if (value === highest) {
        if (!first.delete(point.hour)) return null;
        continue;
      }
      if (second === null || value > second) {
        second = value;
        hours.length = 0;
      }
      if (value === second) hours.push(point.hour);
    }
    if (first.size) return null;
    return {hours, value: second === null ? null : decimal(second)};
  }

  function adjustedTotal(row, bounds) {
    return row.inWindow ? rosterSum(row.contributions, undefined, bounds) : row.total;
  }

  // The peak is monotone in the common limit, including round-half-even
  // at each addition. Search whole MSU between zero and the unchanged case.
  function commonLimit(readings, selected, goal) {
    const over = readings.filter(row => row.total > goal);
    if (!over.length) return {message: "Target already met without reductions."};
    const bounds = new Map();
    const meets = limit => {
      for (const name of selected) bounds.set(name, limit);
      return over.every(row => adjustedTotal(row, bounds) <= goal);
    };
    if (!meets(0n)) return {bounds, message: "Target impossible even with a common limit of 0 MSU."};
    let largest = 0n;
    for (const row of over) {
      for (const [name, value] of row.contributions) {
        if (selected.has(name) && value > largest) largest = value;
      }
    }
    const one = scaledMsu("1");
    let low = 0n, high = (largest + one - 1n) / one;
    while (high - low > 1n) {
      const mid = (low + high) / 2n;
      if (meets(mid * one)) low = mid;
      else high = mid;
    }
    const next = high * one;
    for (const name of selected) bounds.set(name, next);
    const miss = over.reduce((peak, row) => {
      const value = adjustedTotal(row, bounds);
      return value > peak ? value : peak;
    }, 0n);
    for (const name of selected) bounds.set(name, low * one);
    return {bounds, message: `Highest common limit: ${low} MSU. At ${high} MSU the peak is ${decimal(miss)} MSU.`};
  }

  // Limit only the eligible terms of this product. Preserve their order
  // even when the new values change the precision needed during addition.
  function productSensitivity(points, month, limits, target, selected = null, interval = null) {
    const parse = text => /^\d{1,16}(?:\.\d{1,28})?$/.test(text) ? scaledMsu(text) : null;
    const goal = target ? parse(target) : null;
    if ((target || selected) && goal === null) return null;
    const bounds = new Map();
    for (const [name, text] of limits) {
      const value = parse(text);
      if (value === null || value % decimalUnit(value) !== 0n) return null;
      bounds.set(name, value);
    }
    const readings = [];
    for (const point of points) {
      const reading = reconcileHour(point);
      const inWindow = !interval || (interval.first <= point.hour && point.hour <= interval.last);
      if (reading && !reading.unordered) readings.push({hour: point.hour, inWindow, ...reading});
    }
    const complete = readings.length === month.expected_hours;
    if (selected && !complete) return {complete, checked: readings.length, rows: []};
    const solution = selected ? commonLimit(readings, selected, goal) : null;
    const rows = [];
    let original = 0n, above = 0;
    for (const row of readings) {
      const {hour, total} = row;
      const adjusted = adjustedTotal(row, solution?.bounds ?? bounds);
      if (total > original) original = total;
      if (goal !== null && adjusted > goal) above++;
      rows.push({hour, total, adjusted});
    }
    rows.sort((a, b) => a.adjusted === b.adjusted ? a.hour.localeCompare(b.hour) : a.adjusted > b.adjusted ? -1 : 1);
    const peak = rows[0]?.adjusted;
    return {
      complete, checked: readings.length, above, message: solution?.message,
      original: decimal(original), peak: rows.length ? decimal(peak) : null,
      ties: rows.filter(row => row.adjusted === peak).length,
      rows: rows.map(({hour, total, adjusted}) => [hour, decimal(total), decimal(adjusted), decimal(total - adjusted)])
    };
  }

  function singleLparCheck(points, month, candidates, target) {
    if (!/^\d{1,16}$/.test(target)) return null;
    const limit = scaledMsu(target);
    const rows = candidates.map(name => ({name}));
    let checked = 0, above = 0, maximum = limit, unordered = 0;
    for (const point of points) {
      const reading = reconcileHour(point);
      if (!reading) continue;
      if (reading.unordered) { unordered++; continue; }
      const {contributions, replay, total} = reading;
      checked++;
      if (total <= limit) continue;
      above++;
      if (total > maximum) maximum = total;
      for (const row of rows) {
        if (row.hour) continue;
        // Outside this hour's eligible roster the candidate cannot help.
        const ownValue = contributions.get(row.name) ?? 0n;
        const others = replay && ownValue ? rosterSum(contributions, row.name) : total - ownValue;
        if (others > limit) {
          row.hour = point.hour;
          row.others = decimal(others);
        }
      }
    }
    return {checked, above, unordered, rows, excess: decimal(maximum - limit), complete: checked === month.expected_hours};
  }

  function thresholdEpisodes(points, threshold, month) {
    const minimum = scaledMsu(threshold);
    if (!/^\d+(?:\.\d+)?$/.test(threshold) || minimum === null) return null;
    const episodes = [], days = usageDays(month);
    let previous = null, unavailable = 0;
    for (const point of points) {
      if (point.value === null) continue;
      const terms = point.terms.map(scaledMsu);
      if (terms.includes(null)) { unavailable++; continue; }
      const day = days.get(point.hour.slice(0, 10));
      day.observed++;
      if (terms.reduce((sum, term) => sum + term, 0n) < minimum) continue;
      day.hours.push(point.hour);
      // Interpret site-local labels on a uniform clock, independent of browser DST.
      const time = Date.parse(point.hour + "Z");
      if (previous === null || time - previous !== 3600000) episodes.push([]);
      episodes.at(-1).push(point.hour);
      previous = time;
    }
    const ranked = [], partial = [];
    for (const day of days.values()) (day.observed === day.expected ? ranked : partial).push(day);
    // Stable sort keeps ties in site-date order. Partial days stay chronological.
    ranked.sort((a, b) => b.hours.length - a.hours.length);
    return {episodes, unavailable, ranked, partial};
  }

  function observation(point, product, lpar, roster = []) {
    const means = point.lpar_means;
    // Whole CPC uses null. A product can have the literal name "null".
    const productField = fields => product === null ? undefined : own(fields, product);
    const productValue = valueOf(productField(point.product_means));
    const decision = productField(point.product_exclusions);
    const members = decision ? decision.eligible_lpars : productField(point.active_product_lpars);
    const rawProduct = product === null ? null : decision ? valueOf(decision.raw_product_msu) : productValue;
    const withheld = decision?.withheld_active_lpars || [];
    const eligible = product === null ? roster : members;
    let value = null, status = "Missing capacity";
    if (product === null && lpar !== null) {
      value = valueOf(own(means, lpar));
      if (value !== null) status = "Observed";
    } else if (point.complete) {
      if (product === null) {
        value = Object.values(means).reduce((total, n) => total + Number(n), 0);
        status = "Observed";
      } else if (decision?.status === "excluded") {
        status = lpar === null || withheld.includes(lpar) ? "Excluded by model" : "Outside this product scope";
      } else if (productValue === null || !Array.isArray(members)) {
        status = "Unresolved product activity";
      } else if (lpar === null) {
        value = productValue;
        status = decision?.status === "partial" ? "Partially excluded by EXCLUDE89" : members.length ? "Observed" : "Known inactive";
      } else if (withheld.includes(lpar)) {
        status = "Excluded by EXCLUDE89";
      } else if (!members.includes(lpar)) {
        status = "Outside this product scope";
      } else {
        value = valueOf(own(means, lpar));
        status = value === null ? "Missing capacity" : "Observed";
      }
    }
    const contributors = Array.isArray(eligible) ? eligible.map(name => {
      const source = own(means, name);
      return {name, value: valueOf(source), source};
    }) : [];
    const withheldReadings = withheld.map(name => name + " (" + own(means, name) + " MSU)");
    return {hour: point.hour, value, status, contributors, rawProduct, withheld, withheldReadings,
      exclusionStatus: decision?.status, eligibleProduct: productValue, hasExclusion: Boolean(decision)};
  }

  // Keep ordinary identifiers readable. Escape controls, quotes, formula
  // prefixes and alternate spreadsheet separators as UTF-16 code units.
  // Escape backslashes too so the transformation can be reversed.
  function csvName(name) {
    return (name ?? "").replace(/^[ .-]|[^\p{L}\p{N}_. -]/gu, token =>
      token.split("").map(unit => "\\u" + unit.charCodeAt(0).toString(16).padStart(4, "0")).join(""));
  }

  function hourlyCsv(points, month, cpc, product, lpar) {
    const scope = [month.usage, month.usage_period, cpc, product, lpar];
    // Do not amplify an oversized saved label across the whole month.
    if (scope.some(name => name?.length > 1024)) return null;
    const prefix = scope.map(csvName).join(",");
    const lines = ["usage_month,usage_period,cpc,product,lpar,site_local_hour,msu,evidence_status"];
    for (const [hour, point] of usageHours(points, month)) {
      const observed = point && point.value !== null;
      const value = observed ? exactReading(point) : null;
      const status = observed && value == null ? "Cannot verify source precision or roster order" :
        point?.status ?? "Outside model";
      lines.push([prefix, hour, value == null ? "" : decimal(value), status].join(","));
    }
    return lines.join("\r\n") + "\r\n";
  }

  function* usageHours(points, month) {
    const byHour = new Map(points.map(point => [point.hour, point]));
    // Advance wall-clock labels independently of the browser's time zone.
    const start = Date.parse(month.period_start + "Z");
    for (let i = 0; i < month.expected_hours; i++) {
      const hour = new Date(start + i * 3600000).toISOString().slice(0, 19);
      yield [hour, byHour.get(hour)];
    }
  }

  function hourGaps(points, month) {
    const runs = [];
    let missing = 0, inactive = 0, zeros = 0, run;
    for (const [hour, point] of usageHours(points, month)) {
      if (point && point.value !== null) {
        if (point.status === "Known inactive") inactive++;
        else if (point.value === 0) zeros++;
        run = null;
        continue;
      }
      const reason = point?.status ?? "Outside model";
      if (reason === "Missing capacity" || reason === "Unresolved product activity") missing++;
      if (run?.reason !== reason) {
        run = {reason, first: hour, count: 0, modeled: Boolean(point)};
        runs.push(run);
      }
      run.last = hour;
      run.count++;
    }
    return {runs, missing, inactive, zeros};
  }

  // Mirror WorkloadHours.hour. Repeated and straddling local hours cannot
  // identify a single UTC measurement, even if one candidate is complete.
  function workloadRows(rollup, cpc, local, lpars) {
    const scope = rollup.cpcs.find(item => item.cpc === cpc);
    return lpars.flatMap(lpar => {
      const matches = [], rows = [];
      let unaligned = false;
      for (const hour of scope?.hours || []) {
        const member = own(hour.lpars, lpar);
        if (member?.hour_local === local) matches.push(hour);
        if (member?.local_hour_candidates.includes(local)) unaligned = true;
      }
      if (unaligned || matches.length !== 1) {
        return [{lpar, reason: unaligned || matches.length ? "Ambiguous or unaligned local hour" : "No matching local hour"}];
      }
      const hour = matches[0], utc = hour.hour_utc, member = hour.lpars[lpar];
      if (member.status !== "measured") return [{lpar, utc, reason: rollup.statuses[member.status]}];
      for (const [index, observation] of Object.entries(hour.observations)) {
        const contribution = own(observation.contributions, lpar);
        if (contribution === undefined) continue;
        rows.push({lpar, utc, ...scope.workloads[index], seconds: contribution?.gp_seconds,
          reason: contribution === null ? rollup.statuses.unmeasured_period : null});
      }
      return rows.length ? rows : [{lpar, utc, reason: "No workloads observed"}];
    });
  }

  async function workloadJobs(archive, member, cpc, product, hour, row) {
    const window = (await archiveJson(archive, [member]))[member];
    if (window?.status !== "available" || window.cpc !== cpc || window.product !== product ||
        window.selected_hour !== hour || !window.active_lpars.includes(row.lpar)) return null;
    const evidence = window.workload_jobs;
    const group = evidence?.workloads.find(item => item.sysplex === row.sysplex &&
      item.policy === row.policy && item.workload === row.name);
    if (!group) return null;
    const coverage = group.coverage.filter(item => item.lpar === row.lpar);
    if (!coverage.some(item => item.hour_local === hour && item.hour_utc === row.utc && item.wlm_status === "measured")) return null;
    return {start: window.accounting.window_start, end: window.accounting.window_end_exclusive,
      mapped: evidence.map_supplied, statuses: evidence.statuses, coverage,
      candidates: evidence.workloads.flatMap(item => item.jobs
        .filter(job => job.cpc === cpc && job.lpar === row.lpar && job.matched_hours.length)
        .map(({sid, job, jes_id, reader_start_local}) => ({
          workload: [item.sysplex, item.policy, item.workload].join(" / "),
          run: {cpc, lpar: row.lpar, sid, job, jes_id, reader_start_local}
        }))),
      jobs: group.jobs.filter(job => job.cpc === cpc && job.lpar === row.lpar)};
  }

  function productsAtHour(report, month, cpc, hour, lpar = null) {
    const point = hour && hour >= month.period_start && hour < month.period_end_exclusive ?
      report.hours.find(item => item.cpc === cpc && item.hour === hour) : null;
    return month.rows.filter(row => row.cpc === cpc && row.product !== null).map(({product}) =>
      point ? {product, ...observation(point, product, lpar)} : {product, value: null, rawProduct: null, status: "No hour selected"});
  }

  function chartSample(points, preferredHour, limit = 110) {
    if (points.length <= limit) return points;
    // Retain local minima/maxima and missing spans rather than averaging away peaks.
    const stride = Math.ceil(points.length / (limit / 3)), selected = new Set([0, points.length - 1]);
    for (let i = 0; i < points.length; i += stride) {
      let low, high, missing;
      for (let j = i; j < Math.min(i + stride, points.length); j++) {
        const point = points[j];
        if (point.hour === preferredHour) selected.add(j);
        if (point.value === null) { missing ??= j; continue; }
        if (low === undefined || point.value < points[low].value) low = j;
        if (high === undefined || point.value > points[high].value) high = j;
      }
      for (const index of [low, high, missing]) if (index !== undefined) selected.add(index);
    }
    return [...selected].sort((a, b) => a - b).map(i => points[i]);
  }

  return {scaledMsu, decimal, exactReading, reconcileHour, rosterSum, csvName, reportEvidence, archiveJson, numericRosterOrder, hourGaps, hourlyCsv, observedHours, hourChange, dailyPeaks, secondPeak, singleLparCheck, productSensitivity, thresholdEpisodes, workloadRows, workloadJobs, productsAtHour, chartSample, valueOf};
})();
