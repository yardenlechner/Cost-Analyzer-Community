/* Propose an ordinary Workbench model from reviewed SMF 70/89 identities. */
(function (root) {
  "use strict";

  const MINUTE = 60000, HOUR = 60 * MINUTE;
  const steps = Array.from({length: 60}, (_, index) => index + 1).filter(minutes => 60 % minutes === 0);
  const key = (...fields) => JSON.stringify(fields);
  const time = value => Number.isFinite(value) ? new Date(value).toISOString().slice(0, 19) : null;
  const clean = value => typeof value === "string" && Boolean(value.trim()) &&
    value === value.trim() && !/[\u0000-\u001f\u007f-\u009f]/.test(value);

  function summarize(capacity, registrations, mapping = null, errors = {}) {
    const issues = new Set(), bySid = new Map(), byMember = new Map(), byPhysical = new Map();
    const siteForMachine = new Map(), machineAtSite = new Map(), intervalChoices = new Set(), offsets = new Set();
    let missingClock = 0;

    if (!capacity.length) issues.add("No supported RMF 70-1 capacity intervals were decoded.");
    if (errors[70] || errors[89]) issues.add("Resolve the RMF 70 or SMF 89 decoder errors before exporting a model.");

    for (const row of capacity) {
      const {sid, lpar: nativeLpar, cpc: nativeCpc, partitionCandidates, identity, rmfSystem, start, utc, duration, skipped, lac} = row;
      const mapped = mapping?.get(sid);
      const [cpc, lpar] = mapping ? (mapped || [null, null]) : [nativeCpc, nativeLpar];
      const label = sid || "Unidentified writer";
      if (partitionCandidates > 1) issues.add(`${label}: multiple native PR/SM partition identities in one record.`);
      if (!clean(sid) || !clean(cpc) || !clean(lpar)) {
        issues.add(`${label}: CPC / LPAR unresolved. Supply a complete authoritative SID map or correct the capture.`);
      }
      const minutes = steps.find(step => Math.abs(duration - step * MINUTE) < 1000);
      intervalChoices.add(minutes);
      if (skipped || (row.partFlags & 0x80)) {
        issues.add(`${label}: RMF reports a skipped interval or a partition activation change.`);
      }
      if (utc === null) missingClock++;
      else offsets.add(start - utc);

      if (!bySid.has(sid)) {
        bySid.set(sid, {sid, cpc, lpar, nativeCpc, nativeLpar, rmfSystem, source: mapped ? "SID map" : "RMF 70-1",
                       identity, starts: new Map()});
      }
      const writer = bySid.get(sid);
      if (writer.identity !== identity || writer.nativeCpc !== nativeCpc || writer.nativeLpar !== nativeLpar) {
        issues.add(`${label}: conflicting native writer identities. Isolate the capture for one writer per SID.`);
      }
      if (nativeCpc && nativeLpar) {
        const physical = key(nativeCpc, nativeLpar);
        if (byPhysical.has(physical) && byPhysical.get(physical) !== sid) {
          issues.add(`${nativeCpc} / ${nativeLpar}: multiple SIDs share the same observed physical partition.`);
        }
        byPhysical.set(physical, sid);
      }
      if (mapping && nativeCpc && cpc) {
        if ((siteForMachine.has(nativeCpc) && siteForMachine.get(nativeCpc) !== cpc) ||
            (machineAtSite.has(cpc) && machineAtSite.get(cpc) !== nativeCpc)) {
          issues.add(`${cpc} / ${nativeCpc}: the SID map splits or combines observed physical CPCs.`);
        }
        siteForMachine.set(nativeCpc, cpc);
        machineAtSite.set(cpc, nativeCpc);
      }
      if (cpc && lpar) {
        const member = key(cpc, lpar);
        const previous = byMember.get(member);
        if (previous !== undefined && previous !== sid) {
          issues.add(`${cpc} / ${lpar}: conflicting SIDs ${previous || "(empty)"} and ${label}. Resolve the SID map or capture.`);
        }
        byMember.set(member, sid);
      }
      const previous = writer.starts.get(start);
      if (previous && (previous.duration !== duration || previous.lac !== lac || previous.utc !== utc)) {
        issues.add(`${label}: conflicting RMF 70-1 records at ${time(start)} local.`);
      }
      writer.starts.set(start, {duration, lac, utc});
    }

    const interval = intervalChoices.size === 1 && !intervalChoices.has(undefined) ? [...intervalChoices][0] : null;
    if (capacity.length && interval === null) issues.add("A single supported nominal interval dividing an hour could not be established.");
    if (offsets.size > 1) issues.add("Recorded RMF clock offsets differ. A model requires an unambiguous local time window.");
    const offset = missingClock === 0 && offsets.size === 1 ? [...offsets][0] : null;
    const step = interval === null ? 0 : interval * MINUTE;

    let start = Infinity, end = -Infinity;
    const writers = [...bySid.values()].sort((a, b) => a.sid.localeCompare(b.sid)).map(writer => {
      const times = [...writer.starts.keys()].sort((a, b) => a - b);
      const first = times[0], last = times.at(-1);
      const stop = step ? last + step : null;
      start = Math.min(start, first);
      if (stop !== null) end = Math.max(end, stop);
      if (step && times.some((stamp, i) => stamp % step !== 0 || (i && stamp !== times[i - 1] + step))) {
        issues.add(`${writer.sid || "Unidentified writer"}: RMF 70-1 intervals are discontinuous or off the nominal grid.`);
      }
      const {starts, identity, ...publicWriter} = writer;
      return {...publicWriter, start: first, end: stop, intervals: times.length,
              aligned: Boolean(step && times.every(stamp => stamp % step === 0))};
    });
    if (step && writers.some(writer => writer.start !== start || writer.end !== end)) {
      issues.add("The observed partitions have different start or end bounds.");
    }
    if (step && (start % HOUR || end % HOUR)) issues.add("The observed window must start and end on whole local hours.");
    // Count absent starts only on a shared grid, across the observed local span.
    // Repeated measurements at one start cannot fill another slot.
    const expected = writers.length && writers.every(writer => writer.aligned) ? (end - start) / step : null;
    for (const writer of writers) {
      writer.expected = expected;
      writer.missing = expected === null ? null : expected - writer.intervals;
    }
    const utcBounds = !issues.size && offset !== null && (start - offset) % HOUR === 0
      ? {start: `${time(start - offset)}Z`, end: `${time(end - offset)}Z`} : null;

    const registration = summarizeRegistrations(registrations, bySid, start, end);
    return {
      issues: [...issues], writers: writers.map(writer => ({...writer, start: time(writer.start), end: time(writer.end)})),
      start: time(start), end: time(end), interval, offsetsMinutes: [...offsets].sort((a, b) => a - b).map(value => value / MINUTE),
      intervalsWithoutClock: missingClock, utcBounds, usesMapping: Boolean(mapping), ...registration
    };
  }

  function coveredRecordingHours(hours) {
    let full = 0;
    for (const [hour, spans] of hours) {
      let cursor = hour;
      for (const [start, end] of [...spans.values()].sort((a, b) => a[0] - b[0])) {
        if (start > cursor) break;
        cursor = Math.max(cursor, end);
      }
      if (cursor === hour + HOUR) full++;
    }
    return full;
  }

  function summarizeRegistrations(rows, bySid, start, end) {
    const pairs = new Map(), systemsBySid = new Map(), products = new Map();
    let unidentifiedRegistrations = 0;
    const modeledHours = Number.isFinite(start) && Number.isFinite(end) && start % HOUR === 0 && end % HOUR === 0
      ? (end - start) / HOUR : null;
    for (const row of rows) {
      const {sid, system, owner, productId, name, flags, usageStart, usageEnd, recordingStart, recordingEnd} = row;
      const pairKey = key(sid, system);
      const inWindow = usageStart < end && usageEnd > start;
      if (!pairs.has(pairKey)) pairs.set(pairKey, {sid, system, inWindow: 0, valid: true, hours: new Map()});
      const pair = pairs.get(pairKey);
      if (inWindow) {
        pair.inWindow++;
        if (usageStart % HOUR || usageEnd !== usageStart + HOUR || recordingEnd <= recordingStart) {
          pair.valid = false;
        } else {
          const left = Math.max(usageStart, recordingStart);
          const right = Math.min(usageEnd, recordingEnd);
          if (left < right) {
            if (!pair.hours.has(usageStart)) pair.hours.set(usageStart, new Map());
            pair.hours.get(usageStart).set(key(left, right), [left, right]);
          }
        }
        if (!systemsBySid.has(sid)) systemsBySid.set(sid, new Set());
        systemsBySid.get(sid).add(system);
      }

      if (row.evidence !== "registered") continue;
      if (inWindow && (!clean(owner) || !clean(productId))) unidentifiedRegistrations++;
      const productKey = key(owner, productId);
      if (!products.has(productKey)) products.set(productKey, {owner, productId, names: new Set(), flags: new Set(),
                                                               writers: new Set(), inWindow: false, supportedFlag: false});
      const item = products.get(productKey);
      if (clean(name)) item.names.add(name);
      item.flags.add(flags || "(unprinted)");
      if (inWindow) {
        item.inWindow = true;
        item.writers.add(pairKey);
        if (flags === "00") item.supportedFlag = true;
      }
    }

    const bound = new Set();
    const registrationWriters = [...pairs.entries()].sort().map(([pairKey, pair]) => {
      const writer = bySid.get(pair.sid);
      let status;
      if (modeledHours === null) status = "Unresolved RMF window";
      else if (!pair.inWindow) status = "Outside the observed RMF window";
      else if (!writer?.cpc || !writer?.lpar || !clean(pair.sid) || !clean(pair.system)) status = "Missing writer mapping";
      else if (systemsBySid.get(pair.sid).size > 1) status = "Conflicting systems for this SID";
      else if (writer.rmfSystem && writer.rmfSystem !== pair.system) status = "Recording system differs from RMF";
      else if (!pair.valid) status = "Unsupported SMF 89 interval";
      else {
        status = "Mapped to the RMF writer";
        bound.add(pairKey);
      }
      return {sid: pair.sid, system: pair.system, cpc: writer?.cpc || null, lpar: writer?.lpar || null,
              status, mapped: bound.has(pairKey), fullHours: pair.inWindow && pair.valid ? coveredRecordingHours(pair.hours) : null};
    });

    const observedSids = new Set(registrationWriters.map(writer => writer.sid));
    for (const {sid, cpc, lpar} of bySid.values()) {
      if (!observedSids.has(sid)) registrationWriters.push({
        sid, cpc, lpar, system: null, fullHours: null, status: "No SMF 89 writer observed", mapped: false
      });
    }
    const comparableSids = new Set(registrationWriters
      .filter(writer => writer.mapped && writer.fullHours === modeledHours).map(writer => writer.sid));
    const missingRegistrationCoverage = [...bySid.keys()].filter(sid => !comparableSids.has(sid)).sort();

    const candidates = [...products.entries()].sort().map(([id, item]) => {
      const names = [...item.names].sort();
      let status = null;
      if (!clean(item.owner) || !clean(item.productId)) status = "Missing exact owner or product ID";
      else if (modeledHours === null) status = "Unresolved RMF window";
      else if (!item.inWindow) status = "Outside the observed RMF window";
      else if ([...item.writers].some(pair => !bound.has(pair))) status = "Review writer mapping before adding this product";
      else if (!item.supportedFlag) status = "No registered entry with the supported 00 flag";
      return {key: id, owner: item.owner, productId: item.productId, names, flags: [...item.flags].sort(), status,
              suggestedName: names.length === 1 ? names[0] : [item.owner, item.productId].filter(Boolean).join(" "),
              writers: [...item.writers].sort().map(pair => JSON.parse(pair).join(" / "))};
    });

    return {registrationWriters, candidates, modeledHours, missingRegistrationCoverage, unidentifiedRegistrations};
  }

  function approve(proposal, selected, {confirmed, attested, useUtc}) {
    if (!confirmed) throw new Error("Confirm the observed roster, local window and interval.");
    if (proposal.issues.length || !proposal.interval || !proposal.writers.length) {
      throw new Error("Resolve the capacity evidence issues before saving a model.");
    }
    const groups = new Map();
    for (const {cpc, lpar} of proposal.writers) {
      if (!groups.has(cpc)) groups.set(cpc, []);
      groups.get(cpc).push(lpar);
    }

    const names = new Set(), choices = [];
    for (const candidate of proposal.candidates) {
      if (!selected.has(candidate.key)) continue;
      if (candidate.status) throw new Error("A selected product has unresolved registration evidence.");
      const name = selected.get(candidate.key);
      if (!clean(name) || names.has(name)) throw new Error("Enter distinct names for the selected model products.");
      names.add(name);
      choices.push([name, {activity: {type: "registration89", owner: candidate.owner, product_ids: [candidate.productId]}}]);
    }
    if (choices.length !== selected.size) throw new Error("Review each selected product against the captured registrations.");
    if (choices.length && attested && proposal.unidentifiedRegistrations) {
      throw new Error("Resolve registered entries with unidentified owners or product IDs before attesting completeness.");
    }

    const model = {start: proposal.start, end: proposal.end, interval_minutes: proposal.interval,
                   cpcs: Object.fromEntries([...groups].sort().map(([cpc, lpars]) => [cpc, lpars.sort()])),
                   products: Object.fromEntries(choices)};
    if (useUtc && proposal.utcBounds) model.planning_bounds_utc = proposal.utcBounds;
    if (choices.length) {
      model.registration_systems = proposal.registrationWriters.filter(row => row.mapped)
        .map(({sid, system, cpc, lpar}) => ({sid, system, cpc, lpar}));
      model.registration_extract_complete = Boolean(attested);
    }
    return model;
  }

  const api = {summarize, approve};
  if (typeof module !== "undefined") module.exports = api;
  else root.SiteModelProposal = api;
})(globalThis);
