/* Local RMF coverage. Workers retain distinct observations only until the
   end of a scan. The view receives one summary per observed writer hour. */
const DailyCoverage = (() => {
  "use strict";
  const HOUR = 3600000, LIMIT = 350000;
  const iso = t => new Date(t).toISOString().slice(0, 19);

  // The daily audit and expected-start count must agree on the exact roster.
  function matchesRoster(cpcs, mapping) {
    if (!cpcs || typeof cpcs !== "object" || Array.isArray(cpcs) || !mapping?.size) return false;
    const expected = new Set();
    for (const [cpc, lpars] of Object.entries(cpcs)) {
      if (!cpc.trim() || !Array.isArray(lpars) || !lpars.length) return false;
      for (const lpar of lpars) {
        const key = JSON.stringify([cpc, lpar]);
        if (typeof lpar !== "string" || !lpar.trim() || expected.has(key)) return false;
        expected.add(key);
        if (expected.size > mapping.size) return false;
      }
    }
    for (const member of mapping.values()) if (!expected.delete(JSON.stringify(member))) return false;
    return !expected.size;
  }

  function collector() {
    const writers = new Map(), durations = new Set();
    let error, count = 0;
    function observe(row) {
      if (error) return;
      const {sid, identity, cpc, lpar, start, duration, lac, utc} = row;
      if (!sid || row.partitionCandidates > 1 || /[\x00-\x1f\x7f-\x9f]/.test(sid)) {
        error = "Resolve the missing or ambiguous 70-1 writer identity.";
        return;
      }
      const native = JSON.stringify([identity, cpc, lpar]);
      if (!writers.has(sid)) writers.set(sid, {native, cpc, lpar, slots: new Map()});
      const writer = writers.get(sid);
      if (writer.native !== native) {
        error = "Writer identity changes within a SID. Separate captures before checking coverage.";
        return;
      }
      const flagged = row.skipped || Boolean(row.partFlags & 128);
      const key = JSON.stringify([duration, lac, utc, flagged]);
      let slot = writer.slots.get(start);
      if (!slot) {
        slot = {key, duration, flagged, repeats: 0};
        writer.slots.set(start, slot);
        count++;
      } else if (key === slot.key || slot.others?.has(key)) {
        slot.repeats++;
      } else {
        if (slot.duration !== duration) slot.durationConflict = true;
        (slot.others ??= new Set()).add(key);
        count++;
      }
      if (count > LIMIT || writers.size > 4096) error = "Over 350,000 distinct observations or 4,096 writers.";
    }

    function finish(mapping, config, invalid) {
      if (invalid) return {error: "Resolve unreadable 70-1 records before checking daily coverage."};
      if (error) return {error};
      if (!writers.size) return {error: "No 70-1 intervals found."};
      if (mapping === null || config === null) return {error: "Check the selected SID map or site model."};
      // A conflicting duration at one slot must not redefine the whole grid.
      for (const {slots} of writers.values()) {
        for (const slot of slots.values()) {
          if (!slot.durationConflict) durations.add(Math.round(slot.duration / 60000));
        }
      }
      if (config !== undefined && (!config || typeof config.start !== "string" || typeof config.end !== "string" ||
          !["bmc", "calendar", undefined].includes(config.usage_period))) {
        return {error: "Verify the site model bounds and usage period."};
      }
      if (config) {
        const assignments = mapping ?? new Map([...writers].map(([sid, writer]) => [sid, [writer.cpc, writer.lpar]]));
        if (!matchesRoster(config.cpcs, assignments)) {
          return {error: "Supply a complete SID map matching every modeled CPC and LPAR exactly once."};
        }
      }
      const minutes = config?.interval_minutes ?? (durations.size === 1 ? [...durations][0] : null);
      if (!Number.isInteger(minutes) || minutes < 1 || 60 % minutes) {
        return {error: "Supply a single interval dividing an hour or specify interval_minutes in a site model."};
      }
      const step = minutes * 60000;
      let first = Infinity, last = -Infinity;
      const rows = [], members = new Set(), physical = new Set();
      const siteForMachine = new Map(), machineAtSite = new Map();
      const ids = new Set([...writers.keys(), ...(mapping?.keys() || [])]);
      for (const sid of [...ids].sort()) {
        if (sid.length > 4 || /[\x00-\x1f\x7f-\x9f]/.test(sid)) return {error: "Check the four-character writer IDs in the SID map."};
        const writer = writers.get(sid);
        const member = mapping ? mapping.get(sid) : [writer.cpc, writer.lpar];
        if (!member || member.every(Boolean) && members.has(JSON.stringify(member))) {
          return {error: "Use a complete SID map with one writer per partition."};
        }
        if (writer?.cpc && writer.lpar) {
          const partition = JSON.stringify([writer.cpc, writer.lpar]);
          if (physical.has(partition)) return {error: "Multiple SIDs share the same physical partition. Verify the 70-1 identities."};
          physical.add(partition);
        }
        if (mapping && writer?.cpc) {
          const site = member[0];
          if ((siteForMachine.has(writer.cpc) && siteForMachine.get(writer.cpc) !== site) ||
              (machineAtSite.has(site) && machineAtSite.get(site) !== writer.cpc)) {
            return {error: "The SID map splits or combines observed physical CPCs. Verify the site assignments."};
          }
          siteForMachine.set(writer.cpc, site);
          machineAtSite.set(site, writer.cpc);
        }
        members.add(JSON.stringify(member));
        const hours = new Map();
        for (const [start, slot] of writer?.slots || []) {
          const t = Math.floor(start / HOUR) * HOUR;
          first = Math.min(first, t);
          last = Math.max(last, t + HOUR);
          if (!hours.has(t)) hours.set(t, {valid: 0, repeats: 0, conflicts: 0, invalid: 0});
          const hour = hours.get(t);
          hour.repeats += slot.repeats;
          if (slot.others) hour.conflicts++;
          else if (start % step || Math.abs(slot.duration - step) >= 1000 || slot.flagged) hour.invalid++;
          else hour.valid++;
        }
        rows.push({sid, member, native: writer?.native, hours});
      }
      return {rows, minutes, start: config?.start ?? iso(first), end: config?.end ?? iso(last),
        modeled: Boolean(config), cycle: config?.usage_period === "bmc" ? "2" : "1"};
    }
    return {observe, finish};
  }

  function calculate(data, start, end, cycle) {
    const expected = (end - start) / HOUR;
    if (!Number.isInteger(expected) || expected < 1 || start % HOUR || end % HOUR) {
      throw new Error("Choose whole local hours with the end after the start.");
    }
    if (expected * data.rows.length > LIMIT) throw new Error("Shorten the window to 350,000 writer hours or fewer.");
    const gaps = [], missing = new Set(), rows = [];
    const scope = JSON.stringify([start, end, cycle, data.minutes, data.rows.map(r => [r.sid, r.member, r.native])]);
    for (const {sid, member, hours} of data.rows) {
      let repeats = 0, conflicts = 0, absent = 0;
      for (let t = start; t < end; t += HOUR) {
        const hour = hours.get(t);
        repeats += hour?.repeats || 0;
        conflicts += hour?.conflicts || 0;
        const reason = hour?.conflicts ? "Conflicting 70-1 readings" :
          hour?.invalid ? "Off-grid or flagged 70-1 intervals" :
          hour?.valid !== 60 / data.minutes ? "Missing 70-1 intervals" : null;
        if (!reason) continue;
        absent++;
        missing.add(sid + "/" + t);
        // In day-2 mode, local day 1 belongs to the preceding usage month.
        const usageMonth = iso(t - (cycle === "2" ? 24 * HOUR : 0)).slice(0, 7);
        const previous = gaps.at(-1);
        if (previous?.sid === sid && previous.usageMonth === usageMonth && previous.reason === reason && previous.end === iso(t)) {
          previous.end = iso(t + HOUR);
          previous.hours++;
        } else {
          gaps.push({usageMonth, sid, start: iso(t), end: iso(t + HOUR), hours: 1, reason});
        }
      }
      rows.push([sid, (expected - absent) + " / " + expected, absent, repeats, conflicts, ...member]);
    }
    return {scope, missing, rows, expected, report: {start: iso(start), end: iso(end),
      usagePeriod: cycle === "2" ? "bmc" : "calendar", intervalMinutes: data.minutes, gaps}};
  }

  function view($, table, download) {
    const panel = $("daily-coverage-panel"), from = $("daily-start"), to = $("daily-end"), cycle = $("daily-cycle");
    const pin = $("daily-pin"), forget = $("daily-forget"), repair = $("daily-repair");
    const summary = $("daily-summary"), json = $("daily-export"), csv = $("daily-csv");
    const fields = ["usageMonth", "sid", "start", "end", "hours", "reason"];
    let data, current, baseline;

    function render() {
      current = null;
      pin.disabled = json.disabled = csv.disabled = true;
      forget.hidden = !baseline;
      repair.textContent = baseline ? "Baseline retained. Check the same writers and window again." : "";
      $("daily-rows").replaceChildren();
      $("daily-gaps").replaceChildren();
      if (!data) return;
      if (data.error) {
        summary.textContent = data.error;
        return;
      }
      try {
        current = calculate(data, from.valueAsNumber, to.valueAsNumber, cycle.value);
      } catch (error) {
        summary.textContent = error.message;
        return;
      }
      const {missing, expected, rows, report} = current;
      const affected = new Set(report.gaps.map(gap => gap.sid)).size;
      const changed = Date.parse(data.start + "Z") !== from.valueAsNumber || Date.parse(data.end + "Z") !== to.valueAsNumber;
      summary.textContent = expected + " expected hours per writer · " + data.minutes + "-minute intervals · " +
        missing.size + " missing or unusable writer hours · " + affected + " of " + rows.length +
        " writers affected · " + report.gaps.length + " gap windows." +
        (changed ? " The analysis window is different. Verify its bounds before running." : "");
      table($("daily-rows"), ["SID", "Covered hours", "Missing hours", "Identical repeats", "Conflicting starts", "CPC", "LPAR"], rows);
      table($("daily-gaps"), ["Usage month", "SID", "Start", "End exclusive", "Hours", "Reason"],
        report.gaps.map(gap => fields.map(name => gap[name])), "No gaps in this window.");
      pin.disabled = !!baseline;
      csv.disabled = json.disabled = !report.gaps.length;
      if (!baseline) return;
      if (baseline.scope !== current.scope) {
        repair.textContent = "Cannot compare. Match the baseline window, usage cycle, writers, partitions and interval.";
        return;
      }
      let restored = 0;
      for (const key of baseline.missing) if (!missing.has(key)) restored++;
      const lost = missing.size - (baseline.missing.size - restored);
      repair.textContent = "Compared with baseline · " + restored + " restored · " + lost + " lost · " +
        missing.size + " still unavailable. Run analysis to verify product peaks.";
    }

    pin.onclick = () => {
      baseline = {scope: current.scope, missing: current.missing, start: from.value, end: to.value, cycle: cycle.value};
      render();
    };
    forget.onclick = () => { baseline = null; render(); };
    json.onclick = () => download(new Blob([JSON.stringify(current.report, null, 2) + "\n"], {type: "application/json"}), "coverage-gaps.json");
    csv.onclick = () => {
      const quote = value => '"' + String(value).replace(/^[\s]*[=+@'-]/, "'$&").replaceAll('"', '""') + '"';
      const lines = current.report.gaps.map(gap => fields.map(name => quote(gap[name])).join(","));
      download(new Blob([[fields.join(","), ...lines, ""].join("\r\n")], {type: "text/csv;charset=utf-8"}), "coverage-gaps.csv");
    };
    for (const control of [from, to, cycle]) control.oninput = render;

    function show(next, location) {
      data = next;
      $(location).append(panel);
      panel.hidden = false;
      $("daily-options").hidden = !!data.error;
      from.value = baseline?.start ?? data.start ?? "";
      to.value = baseline?.end ?? data.end ?? "";
      cycle.value = baseline?.cycle ?? data.cycle ?? "1";
      $("daily-source").textContent = baseline ? "Using the retained window." :
        data.modeled ? "Initial bounds come from the selected model." : "Initial bounds span observed hours. Check for missing first and last days.";
      render();
    }
    function reset(clear = false) {
      if (clear) baseline = null;
      data = null;
      from.value = to.value = summary.textContent = "";
      panel.hidden = true;
      $("daily-intake").append(panel);
      render();
    }
    return {show, reset};
  }
  return {collector, matchesRoster, view};
})();
