// Run with node --test webapp/test-auto-intake.cjs. No browser or site files needed.
const assert = require("node:assert/strict");
const {test} = require("node:test");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");

async function run(worker, data, progress = []) {
  let last;
  const ctx = vm.createContext({Blob, File, TextDecoder, TextEncoder,
    postMessage(message) {
      if (message.progress !== undefined) progress.push(message.progress);
      last = message;
    },
    importScripts(...paths) {
      for (const path of paths) {
        const source = path === "./smf-engine.js" ? "../browser/smf-engine.js" : path;
        vm.runInContext(readFileSync(join(__dirname, source), "utf8"), ctx, {filename: source});
      }
    }});
  ctx.self = ctx;
  ctx.importScripts(worker);
  await ctx.onmessage({data: {format: "auto", ...data}});
  return last;
}

function frame(payload, flag = 0) {
  const size = payload.length + 4;
  return Buffer.concat([Buffer.from([size >> 8, size & 255, flag, 0]), payload]);
}
const raw = readFileSync(join(__dirname, "../examples/synthetic70.rdw"));
const record = raw.subarray(0, raw.readUInt16BE(0));
const blocked = frame(record);
const spanned = Buffer.concat([frame(record.subarray(4, 20), 1), frame(record.subarray(20), 2)]);
const files = [record, blocked, spanned].map(bytes => new File([bytes], "capture"));

test("Auto counts each framing and extracts normalized logical records", async () => {
  const count = await run("scan-worker.js", {files, inspect: true});
  assert.equal(count.error, undefined);
  assert.equal(count.formats.join(","), "rdw,bdw,sdw");
  assert.equal(count.rows.length, 1);
  assert.equal(count.rows[0].records, 3);
  assert.equal(count.rows[0].key, "70/1");
  const subset = {keys: new Set(["70/1"]), bytes: record.length * 3, rows: count.rows};
  const copy = await run("scan-worker.js", {files, subset});
  assert.deepEqual(Buffer.from(await copy.blob.arrayBuffer()), Buffer.concat([record, record, record]));
});

test("Modeled Auto identifies a single blocked record", async () => {
  const result = await run("prepare-worker.js", {files, modeled: true});
  assert.equal(result.error, undefined);
  assert.equal(result.opened.map(entry => entry.format).join(","), "rdw,bdw,sdw");
  assert.equal(result.originalRdw, false);
});

test("Late truncation discards inventory", async () => {
  const result = await run("scan-worker.js", {files: [new File([blocked, blocked.subarray(0, 12)], "capture")]});
  assert.match(result.error, /Truncated/);
  assert.equal(result.rows, undefined);
});

test("Auto reports cumulative bytes across chunks and files", async () => {
  const chunk = 1024 * 1024, progress = [];
  const captures = [blocked, record].map(bytes =>
    new File([Buffer.concat(Array(Math.floor(2 * chunk / bytes.length) + 1).fill(bytes))], "capture"));
  const result = await run("scan-worker.js", {files: captures}, progress);
  const first = captures[0].size;
  assert.equal(result.error, undefined);
  assert.deepEqual(progress, [chunk, 2 * chunk, first, first + chunk, first + 2 * chunk]);
  assert.equal(result.read, first + captures[1].size);
});

for (const modeled of [false, true]) {
  test((modeled ? "Modeled" : "Quick") + " Auto rejects a block after a raw RDW", async () => {
    const mixed = new File([record, blocked], "capture");
    const result = await run("prepare-worker.js", {files: [mixed], modeled});
    assert.match(result.error, new RegExp("byte offset " + record.length + "\\b"));
    assert.equal(result.quick, undefined);
    assert.equal(result.opened, undefined);
  });
}

test("Explicit BDW resolves dual-valid headers and extracts the inner record", async () => {
  const inner = Buffer.from(record);
  inner.writeUInt32BE(0x0083001f, 6); // Also a valid packed date in the outer frame.
  const files = [new File([frame(inner)], "ambiguous")];
  for (const worker of ["scan-worker.js", "prepare-worker.js"]) {
    const auto = await run(worker, {files});
    assert.match(auto.error, /Ambiguous framing/);
    const explicit = await run(worker, {files, format: "bdw"});
    assert.equal(explicit.error, undefined);
  }
  const outer = await run("scan-worker.js", {files, format: "rdw"});
  assert.equal(outer.rows[0].type, inner.length & 255);
  assert.equal(outer.rows[0].bytes, inner.length + 4);
  const count = await run("scan-worker.js", {files, format: "bdw"});
  assert.equal(count.rows.length, 1);
  assert.equal(count.rows[0].key, "70/1");
  const subset = {keys: new Set(["70/1"]), bytes: inner.length, rows: count.rows};
  const copy = await run("scan-worker.js", {files, format: "bdw", subset});
  assert.deepEqual(Buffer.from(await copy.blob.arrayBuffer()), inner);
  const mixed = [new File([frame(inner), record], "mixed")];
  const bad = await run("scan-worker.js", {files: mixed, format: "bdw"});
  assert.match(bad.error, /BDW.*byte offset/);
  assert.equal(bad.rows, undefined);
});

test("Explicit RDW rejects a later block before reporting any inventory", async () => {
  const files = [new File([record, blocked], "mixed")];
  for (const [worker, modeled] of [["scan-worker.js", false], ["prepare-worker.js", false], ["prepare-worker.js", true]]) {
    const result = await run(worker, {files, format: "rdw", modeled});
    assert.match(result.error, new RegExp("byte offset " + record.length + ": Possible BDW"));
    assert.equal(result.rows, undefined);
    assert.equal(result.quick, undefined);
    assert.equal(result.opened, undefined);
  }
});
