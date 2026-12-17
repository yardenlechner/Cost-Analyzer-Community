"use strict";

// Only instantiated by native Studio. The server owns jobs beyond the tab's lifetime.
function SiteHistory({esc, ic, badge, fmt, open, mountActivity, oneTime, selectCaptures, stageSummary}) {
  const endpoint = "/api/history";
  const page = document.createElement("div");
  page.id = "site-history";
  page.className = "stack";
  page.innerHTML = `
    <div class="heading"><div><h1>Load SMF files</h1>
      <p>History combines new captures with saved records on this device. Inspect files without saving, or import to analyze the whole library.</p>
    </div></div>
    <section id="history-detail" class="panel pad stack" hidden>
      <div class="head"><h2 id="history-detail-title" tabindex="-1"></h2>
        <button type="button" id="history-close" class="btn compact">Close activity</button></div>
      <p class="small">No usable SMF 70-1 intervals. Capacity and trends are unavailable for this result.</p>
      <div id="history-detail-body"></div>
    </section>
    <div class="grid equal">
      <form class="panel pad stack">
        <div class="head"><h2>SMF captures</h2>${badge("On this device", "neutral", "lock-keyhole")}</div>
        <fieldset class="stack">
          <div class="stack" id="history-import">
            <div class="history-picker stack" id="history-picker">
              <div class="cluster">
                <button type="button" class="btn primary" id="history-pick">${ic("files")}Choose files</button>
                <button type="button" class="btn" id="history-browse">${ic("folder-open")}Choose folder</button>
                <button type="button" class="link" id="history-clear">Clear selection</button>
              </div>
              <input id="history-files" type="file" multiple hidden>
              <input id="history-folder" type="file" webkitdirectory multiple hidden>
              <p id="history-count" role="status" class="small"></p>
              <p class="small">Drop files here to replace the selection. Auto checks each member for framing. RDW, BDW, SDW, gzip, ZIP and supported TERSE PACK / SPACK files · up to 64 GiB per request.</p>
              <p class="small">Folder search includes .raw, .lengths, .normalized.sha256, .smf, .rdw, .bdw, .sdw, .gz, .gzip, .zip, .trs and .terse in subfolders.</p>
              <p class="small">For verified recovery in Auto, select matching .raw, .lengths and .normalized.sha256 files together. Use trusted lengths including the RDW and the original RDW digest. Each lengths file can be up to 16 MiB.</p>
              <div class="cluster">
                <button type="button" class="btn" id="history-inspect">${ic("search")}Inspect files</button>
                <p class="small grow">Optional scan · no model needed. Nothing saved. Import reads files again.</p>
              </div>
              <div id="history-scan" role="status"></div>
              <div id="history-report" class="stack" hidden></div>
            </div>
            <label class="history-check"><input type="checkbox" id="history-reuse">Use saved records only</label>
            <p class="small" id="history-legacy" hidden>The last result you opened has no activity details. Select “Use saved records only” and submit to analyze the current library. The original result stays unchanged.</p>
            <p class="small" id="history-auto">No model needed. Explore SMF 72-3 workloads, 30-2 and 30-3 jobs and started tasks, 30-4 and 30-5 ending details, and 89-1 product records, including registration status. SMF 70-1 enables capacity estimates and trends. Check coverage before using peaks.</p>
            <details id="history-advanced">
              <summary>Advanced settings · site model, CSVs &amp; one-time analysis <span id="history-settings"></span></summary>
              <div class="stack">
                <div class="stack" id="history-transfer">
                  <div class="cluster">
                    <label>Record framing<select id="history-framing">
                      <option value="auto">Auto per member</option><option value="rdw">RDW</option>
                      <option value="bdw">BDW</option><option value="sdw">SDW</option>
                    </select></label>
                    <label>EBCDIC code page<select id="history-encoding">
                      <option value="auto">Auto (CP037)</option>
                      ${["037", "500", "1047", "424", "1140"].map(code => `<option value="cp${code}">CP${code}</option>`).join("")}
                    </select></label>
                  </div>
                  <p class="small">Transfer in binary mode with record descriptors intact. Avoid text conversion and padding. Overrides apply to all selected files. Keep one code page per store.</p>
                  <p class="small">For a report ZIP or model proposal without saving to History, use one-time analysis. It uses the selected code page and supports the same capture formats. Allow up to 8 GiB per request including model inputs, or 128 MiB of normalized data for model proposals. For hourly workloads, enable Include WLM workloads and supply matching 70-1 and 72-3.</p>
                  <button type="button" id="history-once" class="btn">One-time analysis</button>
                  <p class="small" id="history-handoff"></p>
                  <label>SID to CPC / LPAR map (CSV, optional)
                    <input id="history-mapping" type="file" accept=".csv">
                    <small>Use the same map for every import in this store.</small></label>
                  <label class="history-check"><input id="history-only" type="checkbox">Import only · skip analysis</label>
                </div>
                <label><span id="history-label"></span><input id="history-model" type="file" accept=".json"></label>
                <label>Hourly product activity (CSV, requires a site model)<input id="history-activity" type="file" accept=".csv"></label>
              </div>
            </details>
          </div>
          <div class="history-notice stack">
            <p class="small">History keeps decoded records, identifiers and results in a local DuckDB and Parquet store even after you clear the tab. Use a private store for each site. Raw uploads and site input files are temporary.</p>
            <label class="history-check"><input id="history-consent" type="checkbox" required>I agree to save data and results locally.</label>
          </div>
          <button id="history-submit" class="btn primary"></button>
        </fieldset>
        <progress id="history-upload" aria-label="Uploading to local Python" hidden></progress>
        <p role="status" id="history-message"></p>
      </form>
      <section class="panel pad stack">
        <div class="head"><h2>Saved results</h2>
          <button class="btn compact" id="history-refresh">${ic("refresh-cw")}Refresh</button></div>
        <p class="small">Analysis updates the workspace automatically. Workloads, jobs and registrations are available even without capacity. Opening a saved result replaces the analysis. Validation and one-time analysis use the files selected here, even when viewing an older result.</p>
        <p role="status" id="history-load"></p>
        <p role="alert" id="history-error"></p>
        <div id="history-jobs" class="stack"></div>
      </section>
    </div>`;
  const field = id => page.querySelector("#history-" + id);
  const form = page.querySelector("form"), inputs = form.querySelector("fieldset");
  const message = field("message"), jobs = field("jobs"), load = field("load");
  const reuse = field("reuse"), only = field("only"), upload = field("upload");
  let captures = [], timer, listing, opening, inspecting, preflight;
  const report = field("report"), scan = field("scan");
  const size = n => n < 1024 ? fmt(n) + " B" : n < 1048576 ? fmt(n / 1024) + " KiB" : n < 1024 ** 3 ? fmt(n / 1048576) + " MiB" : fmt(n / 1024 ** 3) + " GiB";
  const date = job => job.created ? new Date(job.created).toLocaleString() : "Unknown date";

  function analysis() {
    const model = field("model");
    const skip = !reuse.checked && only.checked;
    model.disabled = field("activity").disabled = skip;
    model.required = !skip && !!field("activity").files.length;
    field("auto").hidden = skip || model.required || !!model.files.length;
    field("once").disabled = skip || reuse.checked;
    field("label").textContent = model.required ? "Site model (JSON, required)" : "Site model (JSON, optional)";
    field("submit").textContent = reuse.checked ? "Analyze saved records" :
      skip ? "Import records" : "Import and analyze";
  }

  const sidecar = file => /\.(lengths|normalized\.sha256)$/i.test(file.name);
  function selection() {
    const folder = Array.from(field("folder").files);
    const raw = folder.filter(f => /\.(raw|lengths|normalized\.sha256|rdw|smf|bdw|sdw|gz|gzip|zip|trs|terse)$/i.test(f.name));
    captures = [...field("files").files, ...raw];
    field("count").textContent = fmt(captures.length) + (captures.length === 1 ? " file selected · " : " files selected · ") +
      size(captures.reduce((total, f) => total + f.size, 0)) +
      (captures.length ? " · " + captures.slice(0, 3).map(file => file.name).join(", ") + (captures.length > 3 ? "…" : "") : "") +
      (folder.length ? " · " + fmt(folder.length - raw.length) + " excluded from folder" : "");
    field("clear").hidden = !captures.length && !folder.length;
    field("picker").hidden = field("transfer").hidden = field("settings").hidden = reuse.checked;
    field("inspect").disabled = !captures.length;
    field("handoff").textContent = captures.length ?
      "Uses these files, framing and code page. New model and CSV selections here transfer to one-time analysis. One-time edits persist until you change captures or replace those inputs here." :
      "Opens your current one-time inputs in this tab.";
    const encoding = field("encoding").value, framing = field("framing").value;
    field("settings").textContent = " · " + (framing === "auto" ? "Auto" : framing.toUpperCase()) +
      " / " + (encoding === "auto" ? "CP037" : encoding.toUpperCase());
    analysis();
  }
  function invalidate(change = true) {
    scan.textContent = message.textContent = "";
    report.replaceChildren();
    report.hidden = true;
    field("consent").checked = false;
    selection();
    if (change) selectCaptures?.(captures, field("framing").value, field("encoding").value);
  }
  field("once").onclick = () => oneTime(captures, field("framing").value,
    Object.fromEntries(["model", "activity", "mapping"].map(key => [key, [...field(key).files]])), field("encoding").value);
  field("pick").onclick = () => field("files").click();
  field("browse").onclick = () => field("folder").click();
  const picker = field("picker");
  picker.ondragover = event => {
    event.preventDefault();
    event.dataTransfer.dropEffect = inputs.disabled ? "none" : "copy";
  };
  picker.ondrop = event => {
    event.preventDefault();
    if (inputs.disabled) return;
    const drop = event.dataTransfer;
    if (!drop.files.length || Array.from(drop.items).some(item => item.webkitGetAsEntry?.()?.isDirectory)) {
      scan.textContent = "Use Choose folder for directories. Your selection has not changed.";
      return;
    }
    field("files").files = drop.files;
    field("folder").value = "";
    invalidate();
  };
  field("clear").onclick = () => {
    field("files").value = field("folder").value = "";
    invalidate();
  };
  field("files").onchange = field("folder").onchange = reuse.onchange =
    field("framing").onchange = field("encoding").onchange = invalidate;
  field("model").oninvalid = () => { field("advanced").open = true; };
  only.onchange = field("model").onchange = field("activity").onchange = analysis;

  function entry(job) {
    const running = job.status === "running", complete = job.status === "complete";
    const activityOnly = complete && job.activityOnly;
    const stored = complete && job.phase === "Imported" && !activityOnly;
    const coverage = job.activityCounts;
    const activity = coverage ? `<p class="small">Workload rows · ${fmt(coverage.workloads)} / Job and STC rows · ${fmt(coverage.jobs)} / SMF 89-1 rows · ${fmt(coverage.products)}</p>` : "";
    const status = stored ? badge("Imported", "up", "database") : running ? badge("Running", "", "clock") : complete ?
      badge("Complete", "up", "circle-check") : badge("Failed", "down", "circle-alert");
    const counts = job.files ? `${fmt(Number(job.files))} ${job.files === 1 ? "file" : "files"} · ${size(Number(job.bytes))} of ${size(Number(job.totalBytes))} · ${fmt(Number(job.records))} records` : "Saved records";
    const action = (target, title, icon) =>
      `<button class="btn compact" data-open="${target}" data-id="${esc(job.id)}">${ic(icon)}${title}</button>`;
    return `<article class="stack" data-status="${esc(job.status)}">
      <div class="head"><h3>${esc(date(job))}</h3>${status}</div>
      <div><b>${job.files ? (job.status === "failed" && !job.imported ? "Import failed" : "Import") : "New query"}${running ? " · " + esc(job.phase) : ""}</b>
        <p class="small">${counts}${job.duplicates ? " · " + fmt(Number(job.duplicates)) + " duplicate files" : ""}</p></div>
      ${job.restored ? `<p>Verified RDW recovery · ${fmt(Number(job.restored))}</p>` : ""}
      ${job.intake?.encoding ? `<p class="small">EBCDIC · ${esc(job.intake.warning || String(job.intake.encoding).toUpperCase())}</p>` : ""}
      ${job.inputs?.length || job.inputsTruncated ? `<details><summary>Imported files and members</summary>
        <p class="small">Observed counts all records in this upload. Decoded counts records producing new rows after duplicate removal. Split SMF 70 records count at completion.</p>
        ${job.inputs.map((input, index) => memberSummary(input, index, true)).join("")}
        ${job.inputsTruncated ? "<p>Additional member detail omitted. Inspect the files for a full list.</p>" : ""}</details>` : ""}
      ${stageSummary(job)}
      ${activity}
      ${complete && !stored && !activityOnly && !coverage ? '<p class="small">This older result has no activity details. Choose “Use saved records only” for a new analysis of the current library.</p>' : ""}
      ${activityOnly ? '<p>No usable SMF 70-1 capacity found. View the record inventory and any available activity.</p>' : job.autoAnalyze ? `<p class="small">Automatic capacity analysis · ${stored ? "No usable SMF 70-1 capacity found. Records saved." : esc(job.basis || "Based on saved SMF 70-1 records.")}</p>` : ""}
      ${!job.autoAnalyze && job.basis ? `<p class="small">${esc(job.basis)}</p>` : ""}
      ${job.excludedSplits ? `<p>The library has excluded ${fmt(Number(job.excludedSplits))} SMF 70 records from incomplete RMF splits. Check coverage and supply complete captures if needed.</p>` : ""}
      ${job.partialCoverage ? "<p>Partial monthly coverage. Observed peaks may be lower than the full month’s peaks.</p>" : ""}
      ${running ? '<progress aria-label="Processing" ' + (job.totalBytes && job.bytes < job.totalBytes ?
        `value="${Number(job.bytes)}" max="${Number(job.totalBytes)}"` : "") + '></progress>' :
        activityOnly ? `<div class="cluster">${action("workspace", "Open in Studio", "layout-dashboard")}${action("activity", "View activity", "database")}</div>` :
        stored ? '<p>Choose “Use saved records only” to analyze the library. A site model is optional.</p>' :
        complete ? `<div class="cluster">${action("overview", "Open in Studio", "layout-dashboard")}${action("trends", "Open in Trends", "trending-up")}</div>` :
          `<p>${esc(job.error || "Analysis failed.")} ${job.imported ? "Use saved records only to retry the analysis." : "Check the inputs and submit again."}</p>`}
    </article>`;
  }
  async function get(path, signal) {
    const response = await fetch(endpoint + path, {signal, mode: "same-origin", cache: "no-store", redirect: "error"});
    if (!response.ok) throw new Error();
    return response.json();
  }
  // Only the latest submission in this tab may update the workspace. Browsing
  // existing jobs, refreshing the list or inspecting a file never selects a run.
  let generation = 0, pending, activating = false, updated = "";
  function cancelActivation() {
    // A synchronous workspace reset while installing this result must not
    // invalidate a newer upload that is already in flight.
    if (activating) return;
    generation++;
    pending = null;
    updated = "";
  }
  async function activate(list, signal) {
    if (!pending) return;
    const job = list.find(item => item.id === pending);
    if (!job || job.status === "running") return;
    if (job.status !== "complete" || (job.phase === "Imported" && !job.activityOnly)) {
      pending = null;
      return;
    }
    try {
      const result = await get("/" + encodeURIComponent(job.id) + "/capacity", signal);
      if (signal.aborted || pending !== job.id) return;
      if (job.activityOnly ? !result.historyActivity : !result.monthly?.length || !result.hours?.length) throw new Error();
      activating = true;
      try {
        open(result, "History · " + date(job));
      } finally {
        activating = false;
      }
      pending = null;
      updated = "Workspace updated · " + date(job);
      if (!inputs.disabled) message.textContent = "";
    } catch {
      if (signal.aborted || pending !== job.id) return;
      pending = null;
      updated = "Could not update the workspace. Open the saved result to retry.";
    }
  }
  async function refresh() {
    clearTimeout(timer);
    listing?.abort();
    const request = listing = new AbortController();
    try {
      const {jobs: list} = await get("", request.signal);
      if (request.signal.aborted) return;
      await activate(list, request.signal);
      if (request.signal.aborted || !page.isConnected) return;
      // A background import should not replace a focused Open button.
      const focus = jobs.querySelector("button:focus");
      jobs.innerHTML = list.map(entry).join("") ||
        '<p id="history-empty">No saved results yet. Import SMF files to start your library.</p>';
      if (focus) {
        Array.from(jobs.querySelectorAll("button")).find(button =>
          button.dataset.id === focus.dataset.id && button.dataset.open === focus.dataset.open
        )?.focus({preventScroll: true});
      }
      const running = list.find(job => job.status === "running");
      const status = running ? running.phase + "…" : updated;
      if (load.textContent !== status) load.textContent = status;
    } catch {
      if (request.signal.aborted) return;
      jobs.replaceChildren();
      load.textContent = "Cannot read History. Check the local Python session and refresh.";
    } finally {
      if (!request.signal.aborted && (pending || (page.isConnected && jobs.querySelector('[data-status="running"]'))))
        timer = setTimeout(refresh, 1200);
    }
  }
  field("refresh").onclick = refresh;
  const detail = field("detail"), detailBody = field("detail-body");
  function clearDetail() {
    detail.hidden = true;
    detailBody.onclick = detailBody.onchange = null;
    detailBody.replaceChildren();
    field("detail-title").textContent = "";
  }
  field("close").onclick = () => {
    clearDetail();
    field("refresh").focus();
  };
  jobs.onclick = async event => {
    const button = event.target.closest("[data-open]");
    if (!button) return;
    clearDetail();
    if (button.dataset.open !== "activity") cancelActivation();
    opening?.abort();
    const request = opening = new AbortController();
    const error = field("error");
    error.textContent = "Opening saved result…";
    try {
      const report = await get("/" + encodeURIComponent(button.dataset.id) + "/capacity", request.signal);
      if (request.signal.aborted) return;
      const dateLabel = button.closest("article").querySelector("h3").textContent;
      if (button.dataset.open === "activity") {
        if (!report.historyActivity) throw new Error();
        mountActivity(detailBody, report.historyActivity);
        field("detail-title").textContent = "Saved activity · " + dateLabel;
        field("legacy").hidden = true;
        detail.hidden = false;
        error.textContent = "";
        field("detail-title").focus();
        return;
      }
      if (button.dataset.open === "workspace") {
        if (!report.historyActivity) throw new Error();
        open(report, "History · " + dateLabel, "overview");
        return;
      }
      if (!report.monthly?.length || !report.hours?.length) throw new Error();
      field("legacy").hidden = !!report.historyActivity;
      open(report, "History · " + dateLabel, button.dataset.open);
    } catch {
      if (!request.signal.aborted) error.textContent = "Could not open this result. Check the local session and try a new analysis.";
    }
  };

  function memberSummary(file, index, imported = false) {
    // Split pieces can span ZIP members. Report exclusions once per input.
    const excluded = file.incomplete_split_records;
    const warning = excluded ? `<p><b>File ${index + 1} · Incomplete RMF splits</b> · ${fmt(excluded)} SMF 70-1 ${excluded === 1 ? "record" : "records"} excluded.
      Supply all pieces of each split group together in one input file.</p>` : "";
    return warning + (file.members || []).map(member => {
      const counts = Object.entries(member.types || {}).map(([type, count]) => {
        const issue = member.issues?.[type], unsupported = member.unsupported?.[type], unknown = member.unknown?.[type];
        return `<p>SMF ${esc(type)} · Observed ${fmt(count)}${unsupported ? " · Inventory only " + fmt(unsupported) : ""}
          ${unknown ? " · Unrecognized layout " + fmt(unknown) : ""}
          ${member.decoded && unsupported !== count ? " · Decoded " + fmt(member.decoded[type] ?? 0) : ""}
          ${member.rows && unsupported !== count ? (imported ? " · Newly stored " : " · Preview rows ") + fmt(member.rows[type] ?? 0) : ""}
          ${issue ? " · " + esc(issue) : ""}</p>`;
      }).join("");
      return `<div class="history-member"><b>File ${index + 1} · Member ${esc(member.member)}</b> · ${esc(member.compression)} · ${esc(member.format)}
        <p>${member.complete ? "Verified" : "Incomplete"} · ${fmt(member.records)} ${member.records === 1 ? "record" : "records"} · Byte offset ${fmt(member.offset)} · Unread ${member.unread == null ? "unknown" : fmt(member.unread) + " bytes"}</p>
        ${counts}</div>`;
    }).join("");
  }
  function showScan({files, encoding, warning}) {
    const sources = captures.filter(file => !sidecar(file));
    if (!files.length || files.length !== sources.length || files.some(file =>
      !file.complete || !file.members?.length || file.members.length !== file.member_count || file.members.some(member => !member.complete)))
      throw new Error("Incomplete inspection");
    const has = type => files.some(file => file.types[type] > 0);
    const usable = type => files.some(file => file.rows?.[type] > 0);
    // Keep site wall time intact, even across local daylight-saving transitions.
    const local = value => esc(value.replace("T", " ").replace(/\.0+$/, ""));
    const features = [
      ["Capacity", "70-1"], ["Job intervals", "30-2", "30-3"],
      ["Step endings", "30-4"], ["Job endings", "30-5"],
      ["Workloads", "72-3"], ["SMF 89-1", "89-1"]
    ];
    report.innerHTML = `
      <h3>Record types found</h3>
      <div class="cluster">${features.map(([title, ...types]) => {
        const available = types.some(usable);
        return badge(title + (available ? " · preview rows" : types.some(has) ? " · no preview rows" : " · absent"),
          available ? "up" : "neutral", available ? "circle-check" : "circle-alert");
      }).join("")}</div>
      ${has("70-1") && !has("72-3") ? "<p>SMF 70-1 covers capacity. For Workloads, include SMF 72-3 for the same systems and hours in History.</p>" : ""}
      ${has("72-3") && !usable("72-3") ? "<p>No workload rows decoded. Check the SMF 72-3 member details and supply complete WLM intervals.</p>" : ""}
      <p>${warning ? "Auto uses " : "Manual selection · "}<b>${esc(encoding.toUpperCase())}</b>.
        Sampled names can be ambiguous. Confirm the source code page before switching in Advanced settings.</p>
      <div class="history-files stack">${files.map((file, index) => `
        <article>
          <b>File ${index + 1} · ${esc(sources[index].name)}</b> · ${file.restored ? "Verified RDW recovery · " : ""}${esc(file.format)} · ${file.compression === "none" ? "uncompressed" : esc(file.compression)}
          <p>${fmt(file.records)} ${file.records === 1 ? "record" : "records"} · ${fmt(file.supported)} supported · ${fmt(file.spanned)} spanned</p>
          <p>${file.start ? local(file.start) + " – " + local(file.end || file.start) + " · site local" : "Dates unavailable"}</p>
          <div class="cluster">${Object.entries(file.types).map(([type, count]) =>
            `<span>SMF ${esc(type)} · <b>${fmt(count)}</b></span>`).join("")}</div>
          ${[file.versions, file.quality].map(group => Object.entries(group || {}).map(([title, count]) =>
            `<p>${esc(title)} · ${fmt(count)}</p>`).join("")).join("")}
          ${memberSummary(file, index)}
          ${file.suggested ? `<p>Suggested code page · ${esc(file.suggested.toUpperCase())}.
            ${esc((file.message || "").split(". ")[0])}.</p>` : ""}
        </article>`).join("")}</div>
      <p>Decoded counts records that yield rows. Split SMF 70 records count at completion. Preview rows exclude SID mapping and deduplication. Unsupported schemas can be counted but lack metrics.
        ${!files.some(file => file.supported) ? "For detailed analysis, choose captures with SMF 70-1, 30-2, 30-3, 30-4, 30-5, 72-3 or 89-1." :
          usable("70-1") ? "Import and analyze can estimate capacity without a site model." :
          "Review available activity without a model. Include SMF 70-1 in the library for capacity analysis."}</p>`;
    report.hidden = false;
  }

  field("inspect").onclick = () => send(true);
  form.onsubmit = event => {
    event.preventDefault();
    if (field("consent").checked) send(false);
  };
  async function send(inspect) {
    if (inputs.disabled) return;
    if (inspect) {
      report.hidden = true;
      report.replaceChildren();
      message.textContent = "";
    }
    const status = inspect ? scan : message;
    if (!reuse.checked && !captures.length) {
      status.textContent = "Choose at least one SMF file or use saved records only.";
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
      // Pair within a directory locally. Only anonymous group numbers and suffixes leave the picker.
      const groups = new Map(), recover = captures.some(sidecar);
      for (const file of captures) {
        add("smf", file);
        const suffix = recover && file.name.match(/\.(raw|lengths|normalized\.sha256)$/i);
        if (suffix) {
          if (!suffix.index) {
            status.textContent = "Recovery files need a shared name before the extension.";
            return;
          }
          const stem = (file.webkitRelativePath || file.name).slice(0, -suffix[0].length);
          if (!groups.has(stem)) groups.set(stem, groups.size);
          files[files.length - 1].name = groups.get(stem) + suffix[0].toLowerCase();
        }
      }
    }
    if (!inspect) {
      if (!reuse.checked) add("mapping", field("mapping").files[0]);
      if (reuse.checked || !only.checked) {
        add("model", field("model").files[0]);
        add("activity", field("activity").files[0]);
      }
    }
    if (files.length > 4096 || files.some(file => file.key !== "smf" && file.size > 16 * 1024 ** 2)) {
      status.textContent = "Choose up to 4,096 files in total. Each model or CSV must fit within 16 MiB.";
      return;
    }
    const intake = reuse.checked ? undefined : {
      framing: field("framing").value, encoding: field("encoding").value
    };
    const descriptor = {files, intake};
    if (!inspect && (reuse.checked || !only.checked) && !field("model").files.length) descriptor.autoAnalyze = true;
    const header = new TextEncoder().encode(JSON.stringify(descriptor));
    const prefix = new DataView(new ArrayBuffer(4));
    prefix.setUint32(0, header.length);
    const body = new Blob([prefix, header, ...parts], {type: "application/octet-stream"});
    if (body.size > 64 * 1024 ** 3) {
      status.textContent = "This request exceeds 64 GiB. Import the captures in smaller batches.";
      return;
    }
    if (!inspect) {
      const request = preflight = new AbortController();
      inputs.disabled = true;
      status.textContent = "Checking DuckDB in local Python…";
      try {
        const check = await get("/preflight", request.signal);
        if (request.signal.aborted) return;
        if (check.ready !== true) {
          status.textContent = check.error || "History is unavailable. Check the local Python session.";
          return;
        }
      } catch {
        if (!request.signal.aborted) status.textContent = "Cannot check History. Check the local session and retry.";
        return;
      } finally {
        if (preflight === request) {
          preflight = null;
          inputs.disabled = false;
        }
      }
    }
    const submitted = generation;
    const xhr = new XMLHttpRequest();
    if (inspect) {
      inspecting = xhr;
      scan.before(upload);
    } else form.insertBefore(upload, message);
    xhr.open("POST", endpoint + (inspect ? "/inspect" : reuse.checked ? "/query" : ""));
    inputs.disabled = true;
    upload.hidden = false;
    upload.max = body.size;
    upload.value = 0;
    status.textContent = "Uploading to local Python…";
    xhr.upload.onprogress = e => {
      upload.value = e.loaded;
      status.textContent = "Uploading · " + size(e.loaded) + " of " + size(body.size);
    };
    xhr.upload.onload = () => {
      upload.removeAttribute("value");
      status.textContent = inspect ? "Checking members and records…" : "Submitting…";
    };
    xhr.onloadend = () => {
      upload.hidden = true;
      inputs.disabled = false;
      if (xhr.status) upload.value = upload.max;
      const error = xhr.getResponseHeader("Content-Type")?.startsWith("text/plain") && xhr.responseText;
      if (inspect) {
        inspecting = null;
        if (xhr.status === 200) {
          try {
            showScan(JSON.parse(xhr.responseText));
            scan.textContent = "Inspection complete · nothing saved";
          } catch {
            scan.textContent = "Inspection incomplete. Check the local session and retry. Nothing saved.";
          }
        } else {
          scan.textContent = "Inspection failed. Nothing saved. " + (error || "Check the local session and retry.");
        }
        return;
      }
      if (xhr.status === 202) {
        if (submitted !== generation) {
          if (page.isConnected) refresh();
          return;
        }
        try {
          pending = JSON.parse(xhr.responseText).id;
          updated = "";
          opening?.abort();
          clearDetail();
        } catch {
          pending = null;
          updated = "Open the saved result to update the workspace.";
        }
        field("legacy").hidden = true;
        field("error").textContent = "";
        reuse.checked = false;
        invalidate(false);
        message.textContent = "Submitted. Check Saved results for progress.";
        if (page.isConnected) field("refresh").focus();
      } else {
        message.textContent = error ||
          "Upload interrupted. Check Saved results before retrying.";
      }
      if (page.isConnected || pending) refresh();
    };
    xhr.send(body);
  }
  function hide() {
    if (!pending) {
      clearTimeout(timer);
      listing?.abort();
    }
    opening?.abort();
    inspecting?.abort();
    if (preflight) {
      preflight.abort();
      preflight = null;
      inputs.disabled = false;
    }
    clearDetail();
    field("consent").checked = false;
    jobs.replaceChildren();
    field("error").textContent = "";
    if (!inputs.disabled) message.textContent = "";
    page.remove();
  }
  function show(main) {
    if (page.parentNode === main) return;
    main.replaceChildren(page);
    selection();
    load.textContent = "Checking local history…";
    refresh();
  }
  function clearCaptures() {
    cancelActivation();
    form.reset();
    invalidate(false);
  }
  return {show, hide, clearCaptures, cancelActivation};
}
