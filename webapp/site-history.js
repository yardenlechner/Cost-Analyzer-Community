"use strict";

// Only instantiated by native Studio. The server owns jobs beyond the tab's lifetime.
function SiteHistory({esc, ic, badge, fmt, open}) {
  const endpoint = "/api/history";
  const page = document.createElement("div");
  page.id = "site-history";
  page.className = "stack";
  page.innerHTML = `
    <div class="heading"><div><h1>History</h1>
      <p>Build a local library from SMF captures. Reopen a result or apply a new model to all saved records.</p>
    </div></div>
    <div class="grid equal">
      <section class="panel pad stack">
        <div class="head"><h2>Saved results</h2>
          <button class="btn compact" id="history-refresh">${ic("refresh-cw")}Refresh</button></div>
        <p class="small">Opening a result replaces the current files and analysis in this tab. Use the same store after a restart to find these results again.</p>
        <p role="status" id="history-load"></p>
        <p role="alert" id="history-error"></p>
        <div id="history-jobs" class="stack"></div>
      </section>
      <form class="panel pad stack">
        <div class="head"><h2>New analysis</h2>${badge("On this device", "neutral", "lock-keyhole")}</div>
        <fieldset class="stack">
          <label class="history-check"><input type="checkbox" id="history-reuse">Use saved records only</label>
          <div class="stack" id="history-import">
            <div><h3>Raw SMF · unblocked RDW only</h3>
              <p class="small">Choose files or a folder. Folders include only .rdw files, including subfolders. Extract archives first.</p></div>
            <div class="cluster">
              <button type="button" class="btn" id="history-pick">${ic("files")}Choose files</button>
              <button type="button" class="btn" id="history-browse">${ic("folder-open")}Choose folder</button>
              <button type="button" class="link" id="history-clear">Clear RDW selection</button>
            </div>
            <input id="history-files" type="file" multiple hidden>
            <input id="history-folder" type="file" webkitdirectory multiple hidden>
            <p id="history-count" role="status" class="small"></p>
            <label>SID to CPC / LPAR map (CSV, optional)
              <input id="history-mapping" type="file" accept=".csv">
              <small>Keep the same map across imports. For a different writer roster, restart with a separate <code>--store</code>.</small></label>
          </div>
          <label>Site model (JSON, required)<input id="history-model" type="file" accept=".json" required></label>
          <label>Hourly product activity (CSV, optional)<input id="history-activity" type="file" accept=".csv"></label>
          <div class="history-notice stack">
            <p class="small">DuckDB and Parquet keep decoded records, identifiers and results on this computer, even after you clear the tab. Use a private store. Raw uploads and site input files are temporary.</p>
            <label class="history-check"><input id="history-consent" type="checkbox" required>I agree to save data and results locally.</label>
          </div>
          <button id="history-submit" class="btn primary"></button>
        </fieldset>
        <progress id="history-upload" aria-label="Uploading to local Python" hidden></progress>
        <p role="status" id="history-message"></p>
      </form>
    </div>`;
  const field = id => page.querySelector("#history-" + id);
  const form = page.querySelector("form"), inputs = form.querySelector("fieldset");
  const message = field("message"), jobs = field("jobs"), load = field("load");
  const reuse = field("reuse"), upload = field("upload");
  let captures = [], timer, listing, opening;
  const size = n => n < 1024 ? fmt(n) + " B" : n < 1048576 ? fmt(n / 1024) + " KiB" : fmt(n / 1048576) + " MiB";
  const date = job => job.created ? new Date(job.created).toLocaleString() : "Unknown date";

  function selection() {
    const folder = Array.from(field("folder").files);
    const raw = folder.filter(f => /\.rdw$/i.test(f.name));
    captures = [...field("files").files, ...raw];
    field("count").textContent = fmt(captures.length) + " files selected · " +
      size(captures.reduce((total, f) => total + f.size, 0)) +
      (folder.length ? " · " + fmt(folder.length - raw.length) + " excluded from folder" : "");
    field("clear").hidden = !captures.length && !folder.length;
    field("import").hidden = reuse.checked;
    field("submit").textContent = reuse.checked ? "Analyze saved records" : "Import and analyze";
  }
  field("pick").onclick = () => field("files").click();
  field("browse").onclick = () => field("folder").click();
  field("clear").onclick = () => {
    field("files").value = field("folder").value = "";
    field("consent").checked = false;
    selection();
  };
  field("files").onchange = field("folder").onchange = reuse.onchange = selection;

  function entry(job) {
    const running = job.status === "running", complete = job.status === "complete";
    const status = running ? badge("Running", "", "clock") : complete ?
      badge("Complete", "up", "circle-check") : badge("Failed", "down", "circle-alert");
    const counts = job.files ? `${fmt(Number(job.files))} ${job.files === 1 ? "file" : "files"} · ${size(Number(job.bytes))} of ${size(Number(job.totalBytes))} · ${fmt(Number(job.records))} records` : "Saved records";
    const action = (target, title, icon) =>
      `<button class="btn compact" data-open="${target}" data-id="${esc(job.id)}">${ic(icon)}${title}</button>`;
    return `<article class="stack" data-status="${esc(job.status)}">
      <div class="head"><h3>${esc(date(job))}</h3>${status}</div>
      <div><b>${job.files ? "Import" : "New query"}${running ? " · " + esc(job.phase) : ""}</b>
        <p class="small">${counts}${job.duplicates ? " · " + fmt(Number(job.duplicates)) + " duplicate files" : ""}</p></div>
      ${running ? '<progress aria-label="Processing" ' + (job.totalBytes && job.bytes < job.totalBytes ?
        `value="${Number(job.bytes)}" max="${Number(job.totalBytes)}"` : "") + '></progress>' :
        complete ? `<div class="cluster">${action("overview", "Open in Studio", "layout-dashboard")}${action("trends", "Open in Trends", "trending-up")}</div>` :
          `<p>${esc(job.error || "Analysis failed.")} ${job.imported ? "Use saved records only to retry the analysis." : "Check the inputs and submit again."}</p>`}
    </article>`;
  }
  async function get(path, signal) {
    const response = await fetch(endpoint + path, {signal, mode: "same-origin", cache: "no-store", redirect: "error"});
    if (!response.ok) throw new Error();
    return response.json();
  }
  async function refresh() {
    clearTimeout(timer);
    listing?.abort();
    const request = listing = new AbortController();
    try {
      const {jobs: list} = await get("", request.signal);
      if (request.signal.aborted) return;
      // A background import should not replace a focused Open button.
      const focus = jobs.querySelector("button:focus");
      jobs.innerHTML = list.map(entry).join("") ||
        '<p id="history-empty">No saved results yet. Import RDW files with a site model to get started.</p>';
      if (focus) {
        Array.from(jobs.querySelectorAll("button")).find(button =>
          button.dataset.id === focus.dataset.id && button.dataset.open === focus.dataset.open
        )?.focus({preventScroll: true});
      }
      const running = list.find(job => job.status === "running");
      const status = running ? running.phase + "…" : "";
      if (load.textContent !== status) load.textContent = status;
      if (running) timer = setTimeout(refresh, 1200);
    } catch {
      if (request.signal.aborted) return;
      jobs.replaceChildren();
      load.textContent = "Cannot read History. Check the local Python session and refresh.";
    }
  }
  field("refresh").onclick = refresh;
  jobs.onclick = async event => {
    const button = event.target.closest("[data-open]");
    if (!button) return;
    opening?.abort();
    const request = opening = new AbortController();
    const error = field("error");
    error.textContent = "Opening saved result…";
    try {
      const report = await get("/" + encodeURIComponent(button.dataset.id) + "/capacity", request.signal);
      if (request.signal.aborted) return;
      if (!report.monthly?.length || !report.hours?.length) throw new Error();
      open(report, "History · " + button.closest("article").querySelector("h3").textContent, button.dataset.open);
    } catch {
      if (!request.signal.aborted) error.textContent = "Could not open modeled usage. Check the local session and try a new analysis.";
    }
  };

  form.onsubmit = event => {
    event.preventDefault();
    if (inputs.disabled || !field("consent").checked) return;
    if (!reuse.checked && !captures.length) {
      message.textContent = "Choose at least one RDW file or use saved records only.";
      return;
    }
    // Keep original File parts intact. Only the anonymous descriptor is encoded here.
    const files = [], parts = [];
    function add(key, file) {
      if (!file) return;
      files.push({key, size: file.size});
      parts.push(file);
    }
    if (!reuse.checked) {
      for (const file of captures) add("smf", file);
      add("mapping", field("mapping").files[0]);
    }
    add("model", field("model").files[0]);
    add("activity", field("activity").files[0]);
    if (files.length > 4096 || files.some(file => file.key !== "smf" && file.size > 16 * 1024 ** 2)) {
      message.textContent = "Choose up to 4,096 files in total. Each model or CSV must fit within 16 MiB.";
      return;
    }
    const header = new TextEncoder().encode(JSON.stringify({files}));
    const prefix = new DataView(new ArrayBuffer(4));
    prefix.setUint32(0, header.length);
    const body = new Blob([prefix, header, ...parts], {type: "application/octet-stream"});
    if (body.size > 8 * 1024 ** 3) {
      message.textContent = "This request exceeds 8 GiB. Import the captures in smaller batches.";
      return;
    }
    const xhr = new XMLHttpRequest();
    xhr.open("POST", endpoint + (reuse.checked ? "/query" : ""));
    inputs.disabled = true;
    upload.hidden = false;
    upload.max = body.size;
    upload.value = 0;
    message.textContent = "Uploading to local Python…";
    xhr.upload.onprogress = e => {
      upload.value = e.loaded;
      message.textContent = "Uploading · " + size(e.loaded) + " of " + size(body.size);
    };
    xhr.onloadend = () => {
      upload.hidden = true;
      inputs.disabled = false;
      if (xhr.status === 202) {
        form.reset();
        selection();
        message.textContent = "Submitted. Check Saved results for progress.";
        if (page.isConnected) field("refresh").focus();
      } else {
        message.textContent = xhr.getResponseHeader("Content-Type")?.startsWith("text/plain") && xhr.responseText ||
          "Upload interrupted. Check Saved results before retrying.";
      }
      if (page.isConnected) refresh();
    };
    xhr.send(body);
  };
  function hide() {
    clearTimeout(timer);
    listing?.abort();
    opening?.abort();
    form.reset();
    selection();
    jobs.replaceChildren();
    field("error").textContent = "";
    if (!inputs.disabled) message.textContent = "";
    page.remove();
  }
  function show(main) {
    main.replaceChildren(page);
    selection();
    load.textContent = "Checking local history…";
    refresh();
  }
  return {show, hide};
}
