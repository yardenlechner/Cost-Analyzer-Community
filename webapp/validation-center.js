/* Validation is independent of the open report and its download links. */
function ValidationCenter($, chosenFiles, downloadBlob, native, intake) {
  "use strict";
  const get = id => $("validation-" + id);
  const reference = get("reference");
  const modes = ["full", "basic", "demo"];
  const fields = $("analysis-form").elements;
  let worker;
  const support = () => ({
    model: fields.model.files[0], mapping: fields.mapping.files[0],
    activity: fields.activity.files[0], monthly_reference: reference.files[0]
  });
  function selection() {
    const extras = Object.entries(support()).filter(([, file]) => file)
      .map(([key]) => key.replace("_", " "));
    get("selection").textContent = chosenFiles().length + " capture(s) selected · " +
      (extras.length ? extras.join(", ") : "No optional files") + " · 32 MiB combined optional file limit";
  }
  function stop() {
    worker?.terminate();
    worker = null;
    get("cancel").hidden = true;
    for (const id of modes) get(id).disabled = false;
  }
  function clear(message = "") {
    stop();
    get("status").textContent = message;
    get("result").hidden = true;
    get("checks").replaceChildren();
    for (const id of ["metrics", "preview"]) {
      get(id).open = false;
      get(id).querySelector("pre").textContent = "";
    }
    get("private").onclick = get("export").onclick = null;
    selection();
  }
  function reset() {
    reference.value = "";
    clear();
  }
  function show(label, {report, sanitized}) {
    const {checks, metrics, status} = report;
    const totals = ["PASS", "WARNING", "FAIL", "NOT_TESTED"].map(key =>
      checks.filter(row => row.status === key).length + " " + key.replace("_", " ").toLowerCase());
    get("status").textContent = label + " · " + status + " — " + totals.join(" · ") +
      " · Records read " + (metrics.records_read ?? "—") + " · Seconds " + (metrics.seconds ?? "—");
    // Keep both exports in their original order.
    const priority = ["FAIL", "WARNING", "NOT_TESTED", "PASS"];
    const ordered = [...checks].sort((a, b) => priority.indexOf(a.status) - priority.indexOf(b.status));
    for (const row of ordered) {
      const item = document.createElement("details");
      const heading = document.createElement("summary");
      const badge = document.createElement("span");
      badge.dataset.status = badge.textContent = row.status;
      const title = row.code === "VALIDATION_RUN"
        ? "Engine execution (VALIDATION_RUN) · Completion alone cannot confirm file validity."
        : row.code.replaceAll("_", " ");
      heading.append(badge, " " + title);
      item.open = row === ordered[0] && ["FAIL", "WARNING"].includes(row.status);
      item.append(heading);
      for (const [title, value] of [["Evidence", row.detail], ["Source", row.source], ["Next step", row.action]]) {
        if (!value) continue;
        const line = document.createElement("p");
        line.textContent = title + " — " + value;
        item.append(line);
      }
      get("checks").append(item);
    }
    const save = (body, name) => downloadBlob(new Blob([body], {type: "application/json"}), name);
    const body = JSON.stringify(sanitized, null, 2);
    get("metrics").querySelector("pre").textContent = JSON.stringify(metrics, null, 2);
    get("preview").querySelector("pre").textContent = body;
    get("private").onclick = () => save(JSON.stringify(report, null, 2), "private-validation.json");
    get("export").onclick = () => {
      if (get("preview").open) save(body, "sanitized-diagnostics.json");
    };
    get("result").hidden = false;
  }
  function start(mode) {
    clear();
    const demo = mode === "demo", full = mode !== "basic";
    const files = demo ? [] : chosenFiles(), extras = demo ? {} : full ? support() : {mapping: support().mapping};
    const size = files => files.reduce((total, file) => total + (file?.size || 0), 0);
    if (!demo && !files.length) return clear(native ? "Choose captures in Load SMF files first." : "Choose one or more RDW captures first.");
    if (full && !demo && !extras.model) return clear("Full validation requires a site model. Add a model or choose Basic scan.");
    if (!native && !demo && !["auto", "rdw"].includes($("framing").value))
      return clear("Validation requires unblocked RDW. Check capture framing in Framing and site inputs.");
    if (!native && size(files) > 128 * 1024 ** 2) return clear("Over 128 MiB. Use validate_site.py locally.");
    if (size(Object.values(extras)) > 32 * 1024 ** 2) return clear("Optional files exceed 32 MiB.");
    const label = demo ? "Synthetic demo" : full ? "Full validation" : "Basic scan";
    get("status").textContent = label + " · Starting local engine…";
    for (const id of modes) get(id).disabled = true;
    get("cancel").hidden = false;
    const fail = () => clear("Validation unavailable. Check the local runtime and files, then retry.");
    try {
      const current = worker = native ? new Worker("./native-worker.js", {name: "validation"}) : new Worker("./validation-worker.js");
      current.onerror = event => {
        event.preventDefault();
        if (worker === current) fail();
      };
      current.onmessage = ({data}) => {
        if (worker !== current) return;
        if (data.error) return native && data.message ? clear(data.message) : fail();
        if (data.running) {
          get("status").textContent = label + " · Checking records…";
          return;
        }
        stop();
        show(label, data);
      };
      current.postMessage({demo, full, files, extras, intake: native && !demo ? intake() : undefined});
    } catch { fail(); }
  }
  get("choose").onclick = () => $("guided-choose").click();
  get("site").onclick = () => $("add-model").click();
  get("cancel").onclick = () => clear(native ? "Validation canceled. Local Python may still be finishing the request." : "Validation canceled. Choose a check to retry.");
  reference.onchange = reference.oncancel = () => clear();
  for (const id of modes) get(id).onclick = () => start(id);
  selection();
  return {clear, reset};
}
