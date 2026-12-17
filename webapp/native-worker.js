/* One request per worker. Keep the existing report, trace, validation and hash
   message formats so terminating a worker also discards any late result. */
"use strict";

async function demoAsset(name) {
  const response = await fetch("./demo/" + name, {mode: "same-origin", redirect: "error"});
  if (!response.ok) throw new Error();
  return response.blob();
}

async function request(payload) {
  const {id, trace, options = {}, label = "", bindTrace = false} = payload;
  const {intake, proposal} = payload;
  const validate = self.name === "validation", hash = self.name === "hash";
  let captures = payload.files, parameters = payload.parameters || {};
  if (validate) {
    parameters = payload.extras;
    if (payload.demo) {
      captures = await Promise.all([demoAsset("synthetic70.rdw"), demoAsset("evidence89.rdw")]);
      parameters = {model: await demoAsset("mvm-model.json"), mapping: await demoAsset("synthetic70-map.csv")};
    }
    self.postMessage({running: true});
  }
  if (hash || validate) captures = (hash ? payload : captures).map(data => ({data, format: "rdw"}));
  const files = [], parts = [];
  function add(key, name, data) {
    files.push({name, key, size: data.size ?? data.byteLength});
    parts.push(data);
  }
  const groups = new Map();
  captures.forEach(({data}, index) => {
    let name = "capture-" + index;
    const suffix = intake && data.name?.match(/\.(raw|lengths|normalized\.sha256)$/i);
    if (suffix) {
      const stem = (data.webkitRelativePath || data.name).slice(0, -suffix[0].length);
      if (!groups.has(stem)) groups.set(stem, groups.size);
      name = (suffix.index ? groups.get(stem) : "") + suffix[0].toLowerCase();
    }
    add("smf", name, data);
  });
  for (const [key, data] of Object.entries(parameters)) if (data) add(key, key, data);
  const header = new TextEncoder().encode(JSON.stringify({
    files, intake, proposal, formats: captures.map(file => file.format), options, label, bindTrace, trace,
    direct: captures.some(file => file.data instanceof Blob), validate, full: payload.full, hash
  }));
  const prefix = new DataView(new ArrayBuffer(4));
  prefix.setUint32(0, header.length);
  // Direct reads keep File parts intact instead of allocating a combined buffer.
  const body = new Blob([prefix, header, ...parts], {type: "application/octet-stream"});
  if (body.size > 8 * 1024 ** 3 || files.length > 4096) {
    if (proposal) throw new Error("The local intake request exceeds its limits.");
    self.postMessage({id, phase: "error", error: true, message: "The local Python request exceeds 8 GiB or 4,096 files including site inputs. Use the CLI."});
    return;
  }
  if (!hash && !validate && !proposal) self.postMessage({id, phase: "analyzing"});
  const response = await fetch("/api/run", {
    method: "POST", mode: "same-origin", credentials: "same-origin", redirect: "error", cache: "no-store", body
  });
  if (!response.ok) {
    const message = response.headers.get("content-type")?.startsWith("text/plain") && await response.text();
    if (proposal) throw new Error(message || "Local intake failed.");
    self.postMessage({id, phase: "error", error: true, message: message || "Check the local Python session and try again."});
    return;
  }
  const bytes = await response.arrayBuffer();
  const end = 4 + new DataView(bytes).getUint32(0);
  const result = JSON.parse(new TextDecoder().decode(new Uint8Array(bytes, 4, end - 4)));
  if (proposal) return {...result, bytes: new Uint8Array(bytes, end)};
  if (validate || hash || trace) {
    self.postMessage({...result, id, phase: "complete"});
    return;
  }
  if (end === bytes.byteLength || !result.pages?.["summary.html"]) throw new Error();
  const archive = new Uint8Array(bytes, end);
  self.postMessage({...result, id, phase: "complete", archive}, [bytes]);
}

self.onmessage = ({data}) => {
  request(data).then(result => {
    if (data.proposal) self.postMessage(result, [result.bytes.buffer]);
  }).catch(() => self.postMessage({
    id: data.id, phase: "error", error: true, message: "Could not complete the request. Check the local Python session and selected files."
  }));
};
