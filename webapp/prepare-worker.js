/* Keep capture validation and quick decoding off the UI thread. */
"use strict";
importScripts("./smf-engine.js", "./site-model.js", "./daily-coverage.js", "./diagnose.js");
// Preserve the decoder's own errors and progress for malformed descriptors.
// A complete block can pass ordinary RDW checks, so test every whole frame.
function rejectBlocks(bytes, name) {
  for (let pos = 0; pos + 4 <= bytes.length;) {
    const size = u16(bytes, pos);
    if (size < 5 || pos + size > bytes.length || bytes[pos + 3] || bytes[pos + 2] > 3) return;
    if (!bytes[pos + 2] && possibleBlock(bytes.subarray(pos, pos + size), bytes.length))
      throw new Error(name + " at byte offset " + pos + ": Possible BDW block. Check the framing override.");
    pos += size;
  }
}

function summarizeRegistrations(products) {
  const groups = new Map();
  let registeredEntries = 0;
  for (const {evidence, name, owner, productId, sid} of products) {
    if (evidence !== "registered") continue;
    registeredEntries++;
    const key = JSON.stringify([name, owner, productId]);
    if (!groups.has(key)) groups.set(key, {name, owner, productId, count: 0, sids: new Set()});
    const group = groups.get(key);
    group.count++;
    if (sid) group.sids.add(sid);
  }
  const registrations = [...groups.values()].map(row => ({...row, sids: [...row.sids].sort()}))
    .sort((a, b) => a.name.localeCompare(b.name) || a.owner.localeCompare(b.owner) || a.productId.localeCompare(b.productId));
  return {registrations, registeredEntries, emptyRegistrationRecords: products.length - registeredEntries};
}
self.onmessage = async ({data: {files, format, mapping, modeled, direct, intake}}) => {
  try {
    if (!files.length) throw new Error("Choose an SMF capture first.");
    if (intake) {
      const captures = files.map(data => ({data, format}));
      if (modeled) {
        self.postMessage({opened: captures, originalRdw: true}); // Python verifies trace eligibility.
        return;
      }
      importScripts("./native-worker.js");
      const {bytes, characters} = await request({files: captures, intake, proposal: true});
      const quickMapping = mapping ? SMF.readMap(await mapping.text()) : null;
      summarize([SMF.decode(bytes, "rdw", null, characters)], quickMapping, 0);
      return;
    }
    if (direct) {
      if (!modeled || !["rdw", "bdw", "sdw"].includes(format)) throw new Error("Direct reading requires explicit RDW, BDW or SDW framing and a site model.");
      for (const file of files) {
        const header = new Uint8Array(await file.slice(0, 4).arrayBuffer());
        // An SDW can start with PK and a segment flag, followed by zero.
        if (/\.zip$/i.test(file.name) || (header[0] === 80 && header[1] === 75 && (header[3] || (format !== "sdw" && header[2])))) {
          throw new Error("Extract ZIPs before direct reading, or turn it off for ZIP input up to 128 MiB.");
        }
      }
      self.postMessage({originalRdw: format === "rdw", opened: files.map(data => ({data, format}))});
      return;
    }
    if (files.reduce((total, file) => total + file.size, 0) > SMF.MAX_BYTES) {
      throw new Error("Selected capture files exceed the 128 MiB limit.");
    }
    const opened = [], decoded = [];
    let expanded = 0, skipped = 0, originalRdw = true;
    const quickMapping = !modeled && mapping ? SMF.readMap(await mapping.text()) : null;
    for (const file of files) {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const imported = await SMF.importBytes(bytes, file.name);
      if (imported.files.length !== 1 || imported.files[0].data !== bytes) originalRdw = false;
      skipped += imported.skipped;
      for (const entry of imported.files) {
        expanded += entry.data.byteLength;
        if (expanded > SMF.MAX_BYTES) throw new Error("Expanded capture files exceed the 128 MiB limit.");
        if (format === "rdw" || format === "sdw") rejectBlocks(entry.data, entry.name);
        if (modeled && format !== "auto") {
          opened.push({name: entry.name, data: entry.data, format});
        } else {
          let result;
          try {
            // Check all frames in each member, including blocks after a raw RDW.
            const framing = format === "auto"
              ? await diagnose(new Blob([entry.data]), {detectOnly: true}) : format;
            result = SMF.decode(entry.data, framing);
          } catch (error) {
            throw new Error(`${entry.name} is not a readable SMF stream. Check the framing, transfer mode and ZIP contents. ${error.message}`);
          }
          if (modeled) opened.push({name: entry.name, data: entry.data, format: result.format});
          else decoded.push(result);
        }
      }
    }
    if (modeled) {
      self.postMessage({opened, originalRdw: originalRdw && opened.every(entry => entry.format === "rdw")}, [...new Set(opened.map(entry => entry.data.buffer))]);
      return;
    }
    summarize(decoded, quickMapping, skipped);
  } catch (error) {
    self.postMessage({error: String(error.message || error)});
  }
};
function summarize(decoded, quickMapping, skipped) {
    const {records, inventory, capacity, workload, products, jobs, errorCount, errorTypes, format: formats} = SMF.merge(decoded);
    const proposal = SiteModelProposal.summarize(capacity, products, quickMapping, errorTypes);
    const daily = DailyCoverage.collector();
    for (const row of capacity) daily.observe(row);
    proposal.daily = daily.finish(quickMapping || undefined, undefined, errorTypes[70]);
    const chartSamples = quickMapping ? capacity.flatMap(row => {
      const member = quickMapping.get(row.sid);
      return member ? [{...row, cpc: member[0], lpar: member[1]}] : [];
    }) : capacity;
    const incompleteMap = capacity.length - chartSamples.length;
    const grouping = SMF.groupBy(chartSamples, r => JSON.stringify([r.cpc, r.lpar, r.cpc && r.lpar ? null : r.sid]));
    const series = [...grouping.entries()].map(([key, entries]) => {
      const [cpc, lpar, sid] = JSON.parse(key);
      const ordered = entries.sort((a, b) => a.start - b.start), points = [];
      ordered.forEach((entry, i) => {
        const previous = ordered[i - 1];
        if (previous && (Math.abs(previous.start + previous.duration - entry.start) >= 1000 || previous.skipped || entry.skipped)) {
          points.push({hour: SMF.iso(entry.start), value: null});
        }
        points.push({hour: SMF.iso(entry.start), value: entry.lac});
      });
      return {cpc, lpar, sid, points};
    });
    const decodedJobs = {"30-2": 0, "30-3": 0};
    for (const job of jobs) decodedJobs[`30-${job.subtype}`]++;
    self.postMessage({quick: {records, inventory, series, decodedJobs, errorTypes, capacity: capacity.length, workload: workload.length, ...summarizeRegistrations(products),
      jobs: jobs.length, errorCount: errorCount + incompleteMap, skipped, formats: [...formats], proposal}});
}
