/* Inventory whole unblocked records with optional RMF inspection and no capture retention. */
"use strict";
importScripts("./smf-engine.js", "./daily-coverage.js");
const CHUNK = 1024 * 1024, MAX_KEYS = 4096;
const u16 = (bytes, offset) => bytes[offset] * 256 + bytes[offset + 1];

function countRecord(record, counts, writers) {
  const type = record[5];
  const hasSubtype = SMF.hasSubtype(record);
  if (record.length < (hasSubtype ? 24 : 18)) throw new Error("Short SMF header.");
  const subtype = hasSubtype ? u16(record, 22) : null;
  const key = type + "/" + subtype;
  if (!counts.has(key)) {
    if (counts.size >= MAX_KEYS) throw new Error("More than 4,096 type and subtype combinations. Split the capture.");
    counts.set(key, {type, subtype, key, records: 0, bytes: 0});
  }
  const row = counts.get(key);
  row.records++;
  row.bytes += record.length;
  if (writers && type === 70 && subtype === 1) {
    const sid = SMF.writerSid(record);
    if (!writers.has(sid) && writers.size >= MAX_KEYS) throw new Error("More than 4,096 writer IDs. Split the capture.");
    writers.set(sid, (writers.get(sid) || 0) + 1);
  }
  return key;
}

async function scan(file, buffer, counts, writers, base, visit) {
  let offset = 0, read = 0, remaining = 0;
  try {
    if (!file.size) throw new Error("Empty file.");
    while (read < file.size) {
      const end = Math.min(read + CHUNK, file.size);
      const bytes = new Uint8Array(await file.slice(read, end).arrayBuffer());
      if (bytes.length !== end - read) throw new Error("Incomplete file read.");
      buffer.set(bytes, remaining);
      read = end;
      const available = remaining + bytes.length;
      let pos = 0;
      while (available - pos >= 4) {
        const size = u16(buffer, pos);
        if (!offset && size === 0x504b && buffer[pos + 2]) throw new Error("Extract the ZIP and choose whole RDW files.");
        if (buffer[pos + 2] || buffer[pos + 3]) throw new Error("Invalid RDW flags. Normalize spanned input first.");
        if (size < 6) throw new Error("Invalid RDW length.");
        if (size > available - pos) break;
        const record = buffer.subarray(pos, pos + size);
        if (!offset && SMF.looksBlocked(record)) throw new Error("Possible BDW block. Normalize blocked input first.");
        const key = countRecord(record, counts, writers);
        visit(key, record, offset);
        pos += size;
        offset += size;
      }
      remaining = available - pos;
      buffer.copyWithin(0, pos, available);
      if (read < file.size) self.postMessage({progress: base + read});
    }
    if (remaining) throw new Error("Truncated RDW record or descriptor.");
  } catch (error) {
    throw new Error(`${file.name} at byte offset ${offset}: ${error.message}`);
  }
}

// Compare local wall clocks on a neutral timeline, independent of browser timezone.
function hour(value) {
  if (typeof value !== "string" || !/^[0-9]{4}-\d\d-\d\dT\d\d:00(:00)?$/.test(value) || value.startsWith("0000")) throw new Error();
  const time = Date.parse(value + "Z");
  if (SMF.iso(time).slice(0, value.length) !== value) throw new Error();
  return time;
}

async function readModel(model) {
  if (!model) return undefined;
  try {
    if (model.size > 1024 * 1024) return null;
    return JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(await model.arrayBuffer()));
  } catch { return null; }
}

function registrationCheck() {
  const writers = new Map();
  const key = (sid, system) => JSON.stringify([sid, system]);
  const valid = (text, length) => typeof text === "string" && text.length <= length &&
    text && text.trim() === text && !/[\x00-\x1f\x7f-\xa0\xad]/.test(text);
  let count = 0, error;

  function observe(record) {
    if (error) return;
    // A record with several usage sections still represents one writer hour.
    let row;
    try { [row] = SMF.parse89(record); }
    catch { error = "Unreadable 89-1 record."; return; }
    const {sid, system, usageStart: start, usageEnd: end, recordingStart, recordingEnd} = row;
    if (!valid(sid, 4) || !valid(system, 8) || start % SMF.HOUR || end !== start + SMF.HOUR ||
        recordingStart > start || recordingEnd < end) {
      error = "Invalid 89-1 writer or unsupported interval. Use whole local hours with full recording spans.";
      return;
    }
    const id = key(sid, system);
    if (++count > 350000 || (!writers.has(id) && writers.size >= MAX_KEYS)) {
      error = "Over 350,000 observed hours or 4,096 registration writers.";
      return;
    }
    if (!writers.has(id)) writers.set(id, {sid, system, times: new Map()});
    const times = writers.get(id).times;
    if (times.has(start)) {
      error = "Repeated 89-1 writer hour for " + sid + " / " + system + " at " + SMF.iso(start) + ".";
      return;
    }
    times.set(start, row.evidence === "registered");
  }

  function finish(config) {
    if (error) return {message: error + " Registration comparison withheld."};
    if (config === undefined) {
      const rows = [];
      for (const {sid, system, times} of writers.values()) {
        let positive = 0;
        for (const value of times.values()) if (value) positive++;
        rows.push({sid, system, positive, empty: times.size - positive});
      }
      return {rows, message: "Observed hours only. Select a site model with registration_systems to check for missing hours."};
    }
    try {
      const {registration_systems: roster, cpcs} = config;
      const start = hour(config.start), end = hour(config.end);
      if (start >= end || !Array.isArray(roster) || !roster.length || !cpcs ||
          typeof cpcs !== "object" || Array.isArray(cpcs)) throw new Error();
      if (roster.length > MAX_KEYS || roster.length * ((end - start) / SMF.HOUR) > 350000) {
        return {message: "Over 4,096 registration writers or 350,000 expected writer hours."};
      }
      const members = new Map();
      for (const [cpc, lpars] of Object.entries(cpcs)) {
        if (!cpc.trim() || !Array.isArray(lpars) || !lpars.length ||
            lpars.some(name => typeof name !== "string" || !name.trim()) ||
            new Set(lpars).size !== lpars.length) throw new Error();
        members.set(cpc, new Set(lpars));
      }
      const seen = new Set(), rows = [];
      let excluded = count;
      for (const {sid, system, cpc, lpar} of roster) {
        const id = key(sid, system);
        if (!valid(sid, 4) || !valid(system, 8) || seen.has(id) ||
            !members.get(cpc)?.delete(lpar)) throw new Error();
        seen.add(id);
        const times = writers.get(id)?.times;
        const row = {sid, system, positive: 0, empty: 0, missing: 0, examples: []};
        for (let t = start; t < end; t += SMF.HOUR) {
          if (!times?.has(t)) {
            row.missing++;
            if (row.examples.length < 12) row.examples.push(t);
          } else {
            excluded--;
            if (times.get(t)) row.positive++;
            else row.empty++;
          }
        }
        rows.push(row);
      }
      return {rows, message: config.start + " to " + config.end + " (exclusive). " +
        excluded + (excluded === 1 ? " hour" : " hours") + " outside the registration roster or window."};
    } catch {
      return {message: "Check the site model (up to 1 MiB), local hour bounds and unique registration_systems assignments."};
    }
  }
  return {observe, finish};
}

function expectedStarts(config, mapping, writers, limited) {
  if (limited) return {message: "Start limit exceeded. Model comparison unavailable."};
  if (config === undefined || mapping === undefined) return {message: "Select a site model and SID map, then count again to check for missing starts."};
  if (!mapping) return {message: "Cannot compare starts. Check the SID map."};
  try {
    const {interval_minutes: minutes, cpcs} = config;
    const start = hour(config.start), end = hour(config.end);
    if (start >= end || !Number.isInteger(minutes) || minutes < 1 || 60 % minutes ||
        !DailyCoverage.matchesRoster(cpcs, mapping)) throw new Error();
    const expected = (end - start) / (minutes * 60000);
    const rows = [];
    for (const [sid, member] of mapping) {
      if ((rows.length + 1) * expected > 350000) return {message: "Over 350,000 expected starts. Shorten the model window."};
      const times = writers.get(sid)?.times;
      const missing = [];
      let found = 0;
      for (let t = start; t < end; t += minutes * 60000) {
        if (times?.has(t)) found++;
        else if (missing.length < 12) missing.push(t);
      }
      rows.push({sid, member, found, missing});
    }
    return {rows, expected, message: `${config.start} to ${config.end} (exclusive), every ${minutes} min. Exact mapped local starts only. This check does not verify duration, value or readiness for analysis.`};
  } catch {
    return {message: "Check the site model (up to 1 MiB), local hour bounds, interval and one SID per modeled CPC/LPAR."};
  }
}

// Keep scalar evidence for the first observation of each start, never record views.
// Compare against that observation in file order without resolving any conflict.
function measurementCheck() {
  const writers = new Map(), maxStarts = 350000;
  let starts = 0, invalid = 0, decoded = 0, limited = false;

  const registrations = registrationCheck(), daily = DailyCoverage.collector();
  const comparisons = {
    repeat: {count: 0, examples: []},
    duration: {count: 0, examples: []},
    conflict: {count: 0, examples: []}
  };

  function observe(record, index, offset) {
    const sid = SMF.writerSid(record);
    let sample;
    try { sample = SMF.parse70(record); }
    catch { invalid++; return; }
    if (!sid || sid !== sample.sid) { invalid++; return; }
    daily.observe(sample);
    decoded++;
    if (limited) return;
    if (!writers.has(sid)) {
      writers.set(sid, {times: new Map(), count: 0, min: Infinity, max: 0});
    }
    const writer = writers.get(sid);
    if (!writer.times.has(sample.start) && ++starts > maxStarts) {
      limited = true;
      writers.clear();
      return;
    }
    const {start, lac, duration} = sample;
    const first = writer.times.get(start);
    if (first) {
      const group = lac !== first.lac ? comparisons.conflict :
        duration !== first.duration ? comparisons.duration : comparisons.repeat;
      group.count++;
      if (group.examples.length < 40) {
        group.examples.push({sid, start, first, next: {index, offset, lac, duration}});
      }
    } else {
      writer.times.set(start, {index, offset, lac, duration});
    }
    writer.count++;
    writer.min = Math.min(writer.min, sample.duration);
    writer.max = Math.max(writer.max, sample.duration);
  }

  async function finish(model, mapping) {
    const rows = [];
    for (const sid of [...writers.keys()].sort()) {
      const {times, count, min, max} = writers.get(sid);
      const sorted = [...times.keys()].sort((a, b) => a - b);
      const gaps = new Set();
      for (let i = 1; i < sorted.length && gaps.size <= 12; i++) {
        gaps.add((sorted[i] - sorted[i - 1]) / 1000);
      }
      rows.push({sid, count, distinct: sorted.length, first: sorted[0], last: sorted.at(-1),
        min, max, gaps: gaps.size > 12 ? null : [...gaps].sort((a, b) => a - b)});
    }
    const config = await readModel(model);
    const slots = expectedStarts(config, mapping, writers, limited);
    return {daily: daily.finish(mapping, config, invalid), registration: registrations.finish(config), rows, invalid, decoded, limited, maxStarts, slots, comparisons: limited ? null : comparisons};
  }
  return {observe, finish, observe89: registrations.observe};
}

self.onmessage = async ({data: {files, subset, inspect, model, mapping, diagnosis}}) => {
  try {
    if (diagnosis) {
      importScripts("./diagnose.js");
      return await diagnose(files[0], diagnosis);
    }
    // One exact-sized output buffer. Never retain views into input chunks.
    let output, written = 0;
    if (subset) {
      if (!subset.keys.size || !(subset.bytes > 0 && subset.bytes <= SMF.MAX_BYTES)) {
        throw new Error("Choose records totaling up to 128 MiB.");
      }
      output = new Uint8Array(subset.bytes);
    }
    function copy(key, record) {
      if (!subset.keys.has(key)) return;
      output.set(record, written);
      written += record.length;
    }
    const buffer = new Uint8Array(CHUNK + 65535);
    const counts = new Map(), writers = new Map();
    const check = inspect && !subset ? measurementCheck() : null;
    let read = 0, sources = new Map();
    for (const [index, file] of files.entries()) {
      function inventory(key, record, offset) {
        if (check && key === "70/1") check.observe(record, index, offset);
        if (check && key === "89/1") check.observe89(record);
        if (!sources) return;
        const id = index + ":" + key;
        if (!sources.has(id)) {
          // Preserve aggregate counts without publishing a partial breakdown.
          if (sources.size >= MAX_KEYS) { sources = null; return; }
          const {type, subtype} = counts.get(key);
          sources.set(id, {index, type, subtype, records: 0, bytes: 0});
        }
        const row = sources.get(id);
        row.records++;
        row.bytes += record.length;
      }
      try {
        await scan(file, buffer, counts, writers, read, subset ? copy : inventory);
      } catch (error) {
        throw new Error(`File ${index + 1} · ${error.message}`);
      }
      read += file.size;
      if (file !== files.at(-1)) self.postMessage({progress: read});
    }
    const rows = [...counts.values()].sort((a, b) => a.type - b.type || a.subtype - b.subtype);
    if (subset) {
      if (written !== output.length || rows.length !== subset.rows.length ||
          rows.some(({key, records, bytes}, i) => {
            const expected = subset.rows[i];
            return key !== expected.key || records !== expected.records || bytes !== expected.bytes;
          })) throw new Error("The capture changed. Count again.");
      self.postMessage({blob: new Blob([output], {type: "application/octet-stream"})});
    } else {
      self.postMessage({rows, read, writers, measurements: await check?.finish(model, mapping), sources: sources && [...sources.values()]});
    }
  } catch (error) {
    self.postMessage({error: error.message});
  }
};
