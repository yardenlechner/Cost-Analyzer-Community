/* A separate projection from usageReport. Never forward pages, links, free-form
   evidence notes, model tariffs or arbitrary archive fields to Studio. */
"use strict";
globalThis.StudioEvidenceData = (() => {
  const rollup = "workload-rollup.json", csv = "workloads.csv", manifest = "product-job-windows.json",
    contract = "contract.json", detail = "contract-product-costs.json";
  const windowName = /^product-jobs-[1-9]\d{0,5}(-hour-\d{10})?\.json$/;
  function check(ok) {
    if (!ok) throw new Error("Inconsistent report evidence");
  }
  function label(value) {
    check(typeof value === "string" && value.trim() && value.length <= 256 && !/[\x00-\x1f]/.test(value));
    return value;
  }
  function local(value) {
    check(/^\d{4}-\d\d-\d\dT\d\d:00:00$/.test(label(value)) &&
      new Date(value + "Z").toISOString() === value + ".000Z");
    return value;
  }
  function unique(items, key) {
    check(Array.isArray(items) && items.length <= 100000 && new Set(items.map(key)).size === items.length);
    return items;
  }
  function measure(value) {
    check(typeof value === "string" && value.length <= 64 &&
      /^\d+(\.\d+)?([Ee][+-]?\d+)?$/.test(value) && Number(value) <= Number.MAX_SAFE_INTEGER);
    return value;
  }
  const optional = value => value === null ? null : measure(value);
  const index = (...parts) => JSON.stringify(parts);
  const sameMembers = (left, right) => {
    const names = new Set(left);
    return left.length === right.length && unique(right, label).every(item => names.has(item));
  };

  function workloads(data) {
    const statuses = Object.fromEntries(Object.entries(data.statuses).map(([k,v]) => [label(k), label(v)]));
    check(statuses.measured === "Measured" && statuses.unmeasured_period);
    const cpcs = unique(data.cpcs, item => label(item.cpc)).map(({cpc, workloads, hours}) => {
      const labels = unique(workloads, w => index(w.sysplex, w.policy, w.name))
        .map(({sysplex, policy, name}) => ({sysplex: label(sysplex), policy: label(policy), name: label(name)}));
      check(labels.length <= 4096);
      return {cpc, workloads: labels, hours: unique(hours, h => label(h.hour_utc)).map(({hour_utc, lpars, observations}) => {
        check(hour_utc.endsWith("+00:00"));
        local(hour_utc.slice(0, -6));
        const members = Object.fromEntries(Object.entries(lpars).map(([lpar, {hour_local, local_hour_candidates, status}]) => {
          check(Object.hasOwn(statuses, status) && typeof status === "string");
          return [label(lpar), {status, hour_local: hour_local === null ? null : local(hour_local),
            local_hour_candidates: local_hour_candidates.map(local)}];
        }));
        return {hour_utc, lpars: members, observations: Object.fromEntries(Object.entries(observations).map(([i, observation]) => {
          check(/^\d+$/.test(i) && Object.hasOwn(labels, i));
          const contributions = Object.fromEntries(Object.entries(observation.contributions).map(([lpar, value]) => {
            check(Object.hasOwn(members, lpar) && members[lpar].status === "measured");
            return [lpar, value === null ? null : {gp_seconds: measure(value.gp_seconds), million_su: measure(value.million_su)}];
          }));
          return [i, {contributions}];
        }))};
      })};
    });
    return {statuses, cpcs};
  }

  // Capture-wide inventory only. Service and overlapping report classes stay separate.
  function inventory(text) {
    const lines = text.trimEnd().split(/\r?\n/);
    check(lines.shift() === "sysplex,system,sid,interval_start_local,duration_ms,policy,workload,class_type,class_name,period,importance,activity_available,policy_available,tcb_su,srb_su,ziip_su,zaap_su");
    check(lines.length <= 200000);
    const counts = new Map();
    for (const line of lines) {
      check(line.length <= 4096);
      const fields = [];
      const token = /,("(?:[^"]|"")*"|[^",]*)/gy;
      // Prefix a delimiter so an empty first field also consumes a character.
      const source = "," + line;
      token.lastIndex = 0;
      for (let i = 0; i < 17; i++) {
        const match = token.exec(source);
        check(match);
        fields.push(match[1].replace(/^"|"$/g, "").replaceAll('""', '"'));
      }
      check(token.lastIndex === source.length);
      const key = [fields[0], fields[5], fields[6], fields[7]].map(label);
      const id = JSON.stringify(key);
      if (!counts.has(id)) counts.set(id, {key, rows: 0});
      counts.get(id).rows++;
      check(counts.size <= 4096);
    }
    return [...counts.values()];
  }

  function jobs(report, manifestRows, read, rollup) {
    const points = new Map(report.hours.map(h => [index(h.cpc, h.hour), h]));
    const windows = [], seen = new Set(), files = new Set(), matches = new Map();
    function corroborated(cpc, lpar, match, group) {
      const key = index(cpc, lpar, match.hour_local);
      if (!matches.has(key)) {
        const rows = WorkbenchView.workloadRows(rollup, cpc, match.hour_local, [lpar]);
        matches.set(key, new Set(rows.filter(r => !r.reason && r.seconds != null)
          .map(r => index(r.utc, r.sysplex, r.policy, r.name))));
      }
      return matches.get(key).has(index(match.hour_utc, group.sysplex, group.policy, group.workload));
    }
    const runKey = j => index(j.lpar, j.sid, j.job, j.jes_id, j.reader_start_local);
    for (const {cpc, product, interval_windows} of manifestRows) {
      label(cpc);
      label(product);
      for (const {hour, json} of interval_windows) {
        const key = index(cpc, product, local(hour));
        check(!seen.has(key) && !files.has(json) && windowName.test(label(json)));
        seen.add(key);
        files.add(json);
        const w = read(json);
        check(w.cpc === cpc && w.product === product && w.selected_hour === hour);
        if (w.status !== "available") continue;
        const point = points.get(index(cpc, hour)), a = w.accounting;
        check(point?.complete && Object.hasOwn(point.product_means, product) &&
          String(point.product_means[product]) === measure(w.selected_hour_msu));
        const members = point.product_exclusions?.[product]?.eligible_lpars ?? point.active_product_lpars[product];
        check(members.length && sameMembers(members, w.active_lpars) && sameMembers(members, a.lpars) &&
          a.cpc === cpc && (a.window_hour ?? a.peak_hour) === hour &&
          !(Object.hasOwn(a, "window_hour") && Object.hasOwn(a, "peak_hour")));
        const offset = n => new Date(Date.parse(hour + "Z") + n * 3600000).toISOString().slice(0, 19);
        check(a.window_start === offset(-3) && a.window_end_exclusive === offset(1) &&
          a.hours.length === 4 && a.hours.every((value, i) => value === offset(i - 3)));
        const jobs = unique(a.jobs, runKey).map(({lpar, sid, job, jes_id, reader_start_local, by_hour}) => {
          check(members.includes(lpar) && by_hour.length === 4 && typeof jes_id === "string" &&
            /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?$/.test(label(reader_start_local)) &&
            Number.isFinite(Date.parse(reader_start_local + "Z")));
          return {lpar, sid: label(sid), job: label(job), jes_id: jes_id ? label(jes_id) : "",
            reader_start_local: label(reader_start_local),
            by_hour: by_hour.map((value, i) => ({hour: a.hours[i], cpt_seconds: optional(value.cpt_seconds),
              cps_seconds: optional(value.srb_seconds), observed_gp_msu: optional(value.observed_gp_msu)}))};
        });
        const runs = new Map(jobs.map(j => [runKey(j), j])), candidates = [];
        if (rollup && w.workload_jobs?.map_supplied === true) {
          const mapped = new Set();
          for (const group of w.workload_jobs.workloads) {
            const workload = [group.sysplex, group.policy, group.workload].map(label).join(" / ");
            for (const j of group.jobs) {
              const run = runs.get(runKey(j));
              check(run && j.cpc === cpc && !mapped.has(run) && j.matched_hours.length);
              mapped.add(run);
              const {lpar, sid, job, jes_id, reader_start_local} = run;
              for (const match of j.matched_hours) {
                const cell = run.by_hour.find(h => h.hour === match.hour_local);
                check(cell && !cell.workload && cell.cpt_seconds === match.cpt_seconds &&
                  cell.cps_seconds === match.cps_seconds && corroborated(cpc, lpar, match, group));
                cell.workload = workload;
              }
              candidates.push({run: {cpc, lpar, sid, job, jes_id, reader_start_local}, workload});
            }
          }
        }
        windows.push({cpc, product, hour, start: a.window_start, end: a.window_end_exclusive, jobs, candidates});
      }
    }
    return windows;
  }

  // Compare decimal amounts as integers at a common scale, including credits.
  const scale = 140;
  function amount(value) {
    if (value === null) return null;
    const parts = /^(-?)(\d{1,40})(?:\.(\d{1,40}))?(?:[Ee]([+-]?\d{1,2}))?$/.exec(label(value));
    check(parts);
    const [, sign, units, fraction = "", exponent = "0"] = parts;
    return BigInt(sign + units + fraction) * 10n ** BigInt(scale + Number(exponent) - fraction.length);
  }
  function ledger({currency, solution, months}) {
    check(months.length && months.length <= 1200);
    let previous;
    return {currency: label(currency), solution: label(solution),
      months: unique(months, m => label(m.month)).map(({month, budget, charge, status, variance, actual_charge, projected_charge}) => {
        check(/^\d{4}-(0[1-9]|1[0-2])$/.test(month) && amount(budget) !== null && amount(budget) >= 0n);
        const ordinal = Number(month.slice(0, 4)) * 12 + Number(month.slice(5));
        check(previous === undefined || ordinal === previous + 1);
        previous = ordinal;
        check((actual_charge === null || projected_charge === null) && charge === (actual_charge ?? projected_charge) &&
          status === (actual_charge !== null ? "actual" : projected_charge !== null ? "projected" : "unknown") &&
          amount(variance) === (charge === null ? null : amount(charge) - amount(budget)));
        return {month, budget, charge, status, variance};
      })};
  }
  function itemized(data, billing) {
    check(data.currency === billing.currency && data.solution === billing.solution && data.months.length === billing.months.length);
    return data.months.map((m, i) => {
      const {month, status, charge} = billing.months[i];
      check(m.billing_month === month && m.control_source === status && amount(m.control_total) === amount(charge));
      let sum = 0n, known = 0, unknown = 0;
      const products = unique(m.products, p => label(p.product)).map(({product, amount: value, charge_source, status: state}) => {
        const n = amount(value);
        if (state === "not_itemized") check(n === null && charge_source === null);
        else {
          check(["actual", "projected"].includes(charge_source) && charge_source === m.itemization_source &&
            (status === "unknown" || charge_source === status));
          if (n === null) { check(state === "unknown_amount"); unknown++; }
          else {
            check(state === (n < 0n ? "reported_credit" : n === 0n ? "reported_zero" : "reported"));
            sum += n;
            known++;
          }
        }
        return {product, value, charge_source, state};
      });
      const residual = charge === null ? null : amount(charge) - sum;
      const result = residual === null ? "missing_control" : !known && !unknown ? "missing_itemization" :
        residual < 0n ? "over_itemized" : unknown ? "unknown_components" : residual > 0n ? "partial" : "reconciled";
      check(amount(m.known_itemized_total) === (known ? sum : null) && amount(m.unallocated_residual) === residual &&
        result === m.reconciliation_status);
      return {products, result, subtotal: m.known_itemized_total, residual: m.unallocated_residual};
    });
  }

  async function read(bytes, report, activity, billing, prices, remaining = SMF.MAX_BYTES) {
    const names = new Set(), invalid = new Set();
    // SMF.zipEntries applies the ZIP count/size, decompression and CRC checks.
    // Inspect names without expanding any optional member in usage-only mode.
    const entries = await SMF.zipEntries(bytes, name => {
      if (![rollup, csv, manifest, contract, detail].includes(name) && !windowName.test(name)) return false;
      if (names.has(name)) invalid.add(name);
      names.add(name);
      if (name === contract || name === detail) return billing && prices;
      return activity;
    });
    const decoder = new TextDecoder("utf-8", {fatal: true});
    const files = new Map(entries.map(entry => [entry.name, entry.data]));
    if (entries.reduce((sum, entry) => sum + entry.data.length, 0) > remaining)
      throw new Error("Expanded report exceeds 128 MiB");
    const content = name => {
      check(!invalid.has(name) && files.has(name));
      return decoder.decode(files.get(name));
    };
    const json = name => JSON.parse(content(name));
    const state = {}, result = {state, activity, billing};
    function project(key, member, enabled, parse) {
      const status = !names.has(member) ? "Missing" : !enabled ? "Not loaded" : "";
      if (status) { state[key] = status; return; }
      try {
        result[key] = parse();
        state[key] = result[key].length === 0 ? "No rows" : "Available";
      } catch {
        state[key] = "Invalid or inconsistent";
      }
    }
    project("rollup", rollup, activity, () => workloads(json(rollup)));
    project("inventory", csv, activity && !result.rollup, () => inventory(content(csv)));
    project("jobs", manifest, activity, () => jobs(report, json(manifest), json, result.rollup));
    project("contract", contract, billing && prices, () => ledger(json(contract)));
    project("itemized", detail, !!result.contract, () => itemized(json(detail), result.contract));
    if (billing && !prices) state.contract = "Amounts disabled in source";
    return result;
  }
  return {read, amount, scale};
})();
