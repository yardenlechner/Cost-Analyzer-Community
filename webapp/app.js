(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const D = WorkbenchView;
  const native = Boolean(document.querySelector('meta[name="native-engine"][content="1"]'));
  const captureControl = $("smf-files");
  const intake = () => ({framing: $("framing").value, encoding: $("capture-encoding").value});
  const canceled = text => native ? text + " Local Python may still be finishing the request." : text;
  const analysisWorker = () => new Worker(native ? "./native-worker.js" : "./browser-workbench-worker.js");
  if (native) {
    captureControl.remove();
    $("drop-zone").hidden = true;
    $("add-captures").hidden = $("guided-large").hidden = true;
    $("stream-capture").closest(".checks").hidden = $("stream-help").hidden = true;
    $("framing").disabled = true;
    $("capture-inputs").querySelector("h2").textContent = "Selected files";
    $("native-selection").hidden = false;
    $("guided-choose").textContent = $("validation-choose").textContent = "Load SMF files";
    $("size-guidance").textContent = "For larger captures, use History or the CLI.";
    $("analyze-title").textContent = "One-time analysis";
    for (const button of document.querySelectorAll('.overview-actions [data-open="analyze"], [data-panel="jcl"] [data-open="analyze"], #empty-reports [data-open="analyze"], #configuration-intro [data-open="analyze"]')) {
      button.dataset.open = "studio/history";
      button.textContent = "Load SMF files";
    }
    for (const id of ["clear-session", "clear-saved"]) $(id).textContent = "Clear files and results from this tab";
    for (const element of document.querySelectorAll("[data-native]")) element.textContent = element.dataset.native;
  }
  const fmt = new Intl.NumberFormat("en-US", {maximumFractionDigits: 4});
  const num = n => n === null || n === undefined || n === "" ? "—" : fmt.format(Number(n));
  const stamp = hour => hour ? hour.replace("T", " ").slice(0, 16) : "—";
  const money = (n, currency) => n === null || n === undefined ? "—" : `${n}${currency ? ` ${currency}` : ""}`;
  const titleMonth = code => code ? new Intl.DateTimeFormat("en-US", {month: "long", year: "numeric", timeZone: "UTC"}).format(new Date(`${code}-01T00:00:00Z`)) : "—";
  const own = (data, key) => data && Object.hasOwn(data, key) ? data[key] : undefined;
  let state = null, active = "overview", worker = null, runId = 0, archiveUrl = null, reportNav = null;
  let analysisBusy = false;
  const generatedModels = new WeakSet();
  let proposalChoices = new Map();
  let points = [], selectedHour = null, currentProduct = null, reportPage = null, billingMonth = null;

  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== null && text !== undefined) element.textContent = String(text);
    if (className) element.className = className;
    return element;
  }
  function svg(tag, attributes = {}) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
    return element;
  }
  function field(id, options, previous) {
    const element = $(id);
    element.replaceChildren(...options.map(([value, label]) => {
      const option = new Option(label, value); option.dir = "auto"; return option;
    }));
    if (options.some(([value]) => value === previous)) element.value = previous;
    element.disabled = !options.length;
  }
  function stat(title, value, description, highlight = false) {
    const card = node("div", null, "stat" + (highlight ? " highlight" : ""));
    card.append(node("span", title), node("strong", value), node("small", description));
    return card;
  }
  function table(root, headers, rows, empty) {
    root.replaceChildren();
    if (!rows.length) { root.append(node("p", empty, "caption")); return; }
    const wrap = node("div", null, "tablescroll"), table = node("table"), head = node("thead"), tr = node("tr"), body = node("tbody");
    for (const text of headers) { const cell = node("th", text); cell.scope = "col"; tr.append(cell); }
    head.append(tr);
    table.append(head, body); wrap.append(table); root.append(wrap);
    let offset = 0;
    const draw = () => {
      body.replaceChildren(...rows.slice(offset, offset + 40).map(values => {
        const row = node("tr");
        values.forEach(value => {
          const cell = node("td", value instanceof Node ? null : value ?? "—"); cell.dir = "auto";
          if (value instanceof Node) cell.append(value);
          row.append(cell);
        });
        return row;
      }));
    };
    draw();
    if (rows.length > 40) {
      const bar = node("div", null, "actions"), back = node("button", "Previous", "secondary"), next = node("button", "Next", "secondary"), text = node("span", null, "caption");
      back.type = next.type = "button";
      const update = () => { back.disabled = !offset; next.disabled = offset + 40 >= rows.length; text.textContent = `${offset + 1}–${Math.min(offset + 40, rows.length)} of ${rows.length}`; draw(); };
      back.onclick = () => { offset -= 40; update(); };
      next.onclick = () => { offset += 40; update(); };
      bar.append(back, text, next); root.append(bar); update();
    }
  }
  function message(text, error = false) {
    if (text && !$("site-model-proposal").hidden) $("proposal-status").textContent = text;
    const element = $("announcement");
    element.hidden = !text;
    element.textContent = text;
    element.classList.toggle("error", error);
    // Mirror the live region next to Cancel on long forms and narrow screens.
    const progress = $("run-progress");
    progress.hidden = !text;
    progress.textContent = text;
    progress.classList.toggle("error", error);
  }
  // Keep a single live form, selection and set of preview frames across all routes.
  const shell = document.querySelector(".shell");
  function showTool(name) {
    const configuration = name === "configuration";
    active = configuration || name === "advanced" ? "analyze" : name;
    shell.hidden = !name;
    shell.dataset.tool = name || "";
    for (const panel of shell.querySelectorAll("[data-panel]")) panel.hidden = panel.dataset.panel !== active;
    $("capture-intro").hidden = $("capture-inputs").hidden = configuration;
    $("configuration-intro").hidden = !configuration;
    $("analysis-form").closest("section").setAttribute("aria-labelledby", configuration ? "configuration-title" : "analyze-title");
    if (configuration) $("framing").closest("details").open = $("pricing-details").open = true;
    if (active === "costs") renderCosts();
    if (active === "reports") openReport();
  }
  function visit(name) {
    if (location.hash !== "#" + name) history.pushState(null, "", "#" + name);
    followLocation();
  }
  function focusSection(id) {
    $(id).focus({preventScroll: true});
    ($(id).closest("article") || $(id)).scrollIntoView({block: "start"});
  }
  function goToProducts() {
    visit("products");
  }
  function focusProducts() {
    if (state?.quick) focusSection("registrations-title");
    else if (state?.report?.monthly.length) focusSection("products-title");
  }
  function followLocation() {
    const hash = location.hash.slice(1);
    studio.showLocation(hash);
    if (hash === "products") focusProducts();
  }
  function selectedMonth() { return state?.report?.monthly.find(item => item.usage === $("month").value); }
  function selectedProduct(month, cpc) {
    const scopes = month.rows.filter(row => row.cpc === cpc).map(row => row.product);
    return scopes[Number($("scope").value)] ?? null;
  }
  function setupModeled() {
    const months = state.report.monthly;
    field("month", months.map(item => [item.usage, titleMonth(item.usage)]));
    setCpcs(null, state.demo ? "DEMO-REGISTERED" : null);
  }
  function setCpcs(previous, product = null, hour = null, lpar) {
    const month = selectedMonth();
    const keys = [...new Set((month?.rows || []).map(row => row.cpc))];
    field("cpc", keys.map(name => [name, name]), previous);
    setScopes(product, hour, lpar);
    findProducts();
  }
  function findProducts() {
    const query = $("product-query").value.trim().toLowerCase();
    const results = $("product-matches");
    results.replaceChildren();
    if (!query) return;
    const month = selectedMonth();
    const matches = month.rows.filter(row => row.product?.toLowerCase().includes(query));
    table(results, ["Product", "CPC", "Observed peak (MSU)", "First peak (site time)", "Coverage"], matches.map(row => {
      const [peak, hours] = row.levels[0] || [];
      let target = row.cpc;
      if (hours?.length) {
        target = node("button", row.cpc, "product-name");
        target.type = "button";
        target.setAttribute("aria-label", `Inspect ${row.product} peak on ${row.cpc}`);
        target.onclick = () => {
          $("cpc").value = row.cpc;
          $("lpar").value = "";
          setScopes(row.product, hours[0]);
          focusSection("contributors-title");
        };
      }
      return [row.product, target, num(peak), stamp(hours?.[0]), `${row.observed} / ${month.expected_hours}`];
    }), "No matching products in this usage month.");
  }
  function setScopes(previous = null, hour = null, lpar) {
    const month = selectedMonth(), cpc = $("cpc").value;
    const rows = (month?.rows || []).filter(row => row.cpc === cpc);
    const selected = rows.findIndex(row => row.product === previous);
    field("scope", rows.map((row, i) => [String(i), row.product ?? "Whole CPC"]), String(selected));
    setLpars(hour, lpar);
  }
  function setLpars(hour = null, lpar = $("lpar").value) {
    const month = selectedMonth(), cpc = $("cpc").value;
    const list = month ? D.observedHours(state.report, month, cpc, null, null) : [];
    const names = [...new Set(list.flatMap(point => point.contributors.map(row => row.name)))].sort();
    field("lpar", [["", "All LPARs in this scope"], ...names.map(value => [value, value])], lpar);
    renderCapacity(hour);
  }

  function drawLine(root, source, opts = {}) {
    root.replaceChildren();
    const measured = source.filter(item => item.value !== null);
    if (!source.length || !measured.length) { root.append(node("p", "No observable values for this selection.", "empty")); return; }
    const width = 680, height = 220, left = 48, right = 17, top = 15, bottom = 27;
    const graph = svg("svg", {viewBox: `0 0 ${width} ${height}`, role: opts.inspect ? "group" : "img", "aria-label": opts.label || "Observed capacity in MSU"});
    const first = Date.parse(source[0].hour + "Z"), last = Date.parse(source.at(-1).hour + "Z");
    const span = last - first, axis = height - bottom;
    const max = measured.reduce((peak, item) => Math.max(peak, item.value), 0);
    const step = Math.max(1, Math.ceil(max / 4 / (max >= 80 ? 10 : 1)) * (max >= 80 ? 10 : 1));
    const x = point => span ? left + (Date.parse(point.hour + "Z") - first) / span * (width - left - right) : (width + left - right) / 2;
    const y = value => axis - value / (step * 4) * (axis - top);
    for (let tick = 0; tick <= 4; tick++) {
      const at = y(tick * step), label = svg("text", {x: left - 8, y: at + 4, "text-anchor": "end", class: "svg-label"});
      label.textContent = num(tick * step);
      graph.append(svg("line", {x1: left, x2: width - right, y1: at, y2: at, class: "svg-grid"}), label);
    }
    const items = D.chartSample(source, opts.hour), dateLabels = span >= 86400000;
    const axisPoints = [source[0], source[Math.floor(source.length / 2)], source.at(-1)].filter((item, i, all) => all.indexOf(item) === i);
    axisPoints.forEach((point, i) => {
      const label = svg("text", {x: x(point), y: height - 8, "text-anchor": axisPoints.length === 1 ? "middle" : i === 0 ? "start" : i === axisPoints.length - 1 ? "end" : "middle", class: "svg-label"});
      label.textContent = dateLabels ? stamp(point.hour).slice(5) : stamp(point.hour).slice(11);
      graph.append(label);
    });
    let segment = [], previousIndex = null;
    const indices = new Map(source.map((point, i) => [point, i]));
    const gaps = [0];
    for (const point of source) gaps.push(gaps.at(-1) + Number(point.value === null));
    function drawSegment() {
      if (!segment.length) return;
      const line = segment.map(point => `${x(point)},${y(point.value)}`).join(" ");
      if (segment.length > 1) {
        graph.append(svg("polygon", {class: "svg-area", points: `${x(segment[0])},${axis} ${line} ${x(segment.at(-1))},${axis}`}));
        graph.append(svg("polyline", {class: "svg-line", points: line}));
      }
      segment = [];
    }
    for (const point of items) {
      const index = indices.get(point);
      if (point.value === null || (previousIndex !== null && gaps[index] > gaps[previousIndex + 1])) drawSegment();
      if (point.value !== null) segment.push(point);
      previousIndex = index;
    }
    drawSegment();
    for (const point of items) {
      if (point.value === null) continue;
      const dot = svg("circle", {cx: x(point), cy: y(point.value), r: opts.hour === point.hour ? 6 : items.length > 30 ? 3 : 4.5, class: "svg-dot"});
      const label = `${stamp(point.hour)} · ${num(point.value)} MSU`, title = svg("title");
      title.textContent = label;
      dot.append(title);
      if (opts.inspect) {
        dot.setAttribute("role", "button"); dot.setAttribute("tabindex", "0"); dot.setAttribute("aria-label", label);
        dot.setAttribute("data-hour", point.hour); dot.setAttribute("aria-pressed", String(opts.hour === point.hour));
        dot.addEventListener("click", () => opts.inspect(point.hour));
        dot.addEventListener("keydown", event => {
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); opts.inspect(point.hour, true); }
        });
      } else { dot.style.cursor = "default"; }
      graph.append(dot);
    }
    root.append(graph);
  }

  function renderCapacity(hour = null) {
    const month = selectedMonth(), cpc = $("cpc").value, lpar = $("lpar").value || null;
    if (!month || !cpc) return;
    const product = selectedProduct(month, cpc), row = month.rows.find(item => item.cpc === cpc && item.product === product);
    currentProduct = product;
    $("usage-selection").textContent = product === null ? "Choose a usage month, CPC and product in Analysis results to enable this download." :
      `Usage month ${month.usage} · CPC ${cpc} · Product ${product}`;
    $("alias-download").disabled = $("product-download").disabled = product === null || $("usage-download").disabled;
    points = D.observedHours(state.report, month, cpc, product, lpar);
    const known = points.filter(point => point.value !== null);
    // Monthly levels rank the whole CPC or product, never a filtered LPAR.
    const peakHours = lpar === null ? row?.levels?.[0]?.[1] ?? [] : [];
    const preferred = peakHours[0];
    const peak = points.find(item => item.hour === preferred) || known.reduce((best, item) => !best || item.value > best.value ? item : best, null);
    selectedHour = points.some(point => point.hour === hour) ? hour : peak?.hour || points[0]?.hour || null;
    const count = lpar === null ? row?.observed ?? known.length : known.length;
    const excluded = lpar === null ? row?.excluded || 0 : 0;
    const complete = count + excluded === month.expected_hours;
    const selectedScope = lpar || product || cpc;
    $("stats").replaceChildren(
      stat("Observed peak", peak ? `${num(peak.value)} MSU` : "—", peak ? `${stamp(peak.hour)} · site time` : "No comparable reading", true),
      stat("Rankable hours", `${num(count)} / ${num(month.expected_hours)}`, complete ? "Complete usage window" : `${num(row?.outside_model ?? 0)} hour(s) outside the model`),
      stat("Selected scope", selectedScope, lpar ? `${cpc} · scoped LPAR` : product ? `${cpc} · modeled product` : "All CPC partitions"),
      stat("Cost evidence", state.contract ? "Available" : row?.charge != null ? "Estimate" : state.report.prices ? "Unavailable" : "Hidden", state.contract ? "Separate billing-month inputs" : row?.charge != null ? "From an explicit model tariff" : "Usage does not determine billing")
    );
    const basis = month.usage_period === "bmc" ? "Day-2 usage period" : "Calendar usage month";
    $("chart-period").textContent = `${titleMonth(month.usage)} · ${basis} · ${scopeLabel(cpc, product, lpar)}`;
    $("chart-title").textContent = product === null ? "Hourly mean of recorded LAC" : "Hourly LAC for eligible product LPARs";
    $("chart-note").textContent = product === null ? "Raw hourly mean of recorded LAC R4HA, in site-local time. Gaps are not zero. Peaks from partial windows are observed, not final billing peaks." :
      "Raw hourly mean of recorded LAC R4HA for eligible LPARs, after any modeled EXCLUDE89 rules. Site-local time. Gaps are not zero and these are not billing peaks.";
    field("hour", points.map(item => [item.hour, stamp(item.hour)]), selectedHour);
    renderExclusions();
    renderHourGaps(month);
    renderDays();
    setPeakHours(peakHours, peakHours.length ? D.secondPeak(points, row.levels[0]) : null);
    renderThreshold();
    renderSingleLpar();
    setupSensitivity();
    renderHour();
    const raw = product !== null && lpar === null && points.some(item => item.hasExclusion);
    $("hour-export-status").textContent = "";
    $("hour-precision").textContent = "Values are displayed to up to four decimal places. The original report ZIP retains the source precision.";
    table($("hour-table"), ["Site-local hour", product === null ? "Raw mean LAC (MSU)" : "Eligible mean LAC (MSU)",
      ...(raw ? ["Product before EXCLUDE89 (MSU)"] : []), "Evidence status"], points.map(item => [stamp(item.hour), num(item.value),
        ...(raw ? [num(item.rawProduct)] : []), item.status]), "No hours are modeled in this scope.");
  }
  $("hour-download").onclick = () => {
    const month = selectedMonth();
    if (!month || analysisBusy) return;
    const csv = D.hourlyCsv(points, month, $("cpc").value, currentProduct, $("lpar").value);
    if (csv === null) {
      $("hour-export-status").textContent = "CSV unavailable. A selected identifier exceeds 1,024 characters.";
      return;
    }
    downloadBlob(new Blob([csv], {type: "text/csv;charset=utf-8"}), "workbench-hourly.csv");
    $("hour-export-status").textContent = `Prepared ${month.expected_hours} hourly rows for ${$("chart-period").textContent}.`;
  };

  function renderExclusions() {
    const root = $("exclusion-table"), summary = $("exclusion-summary");
    root.replaceChildren();
    summary.textContent = "";
    if (!$("exclusion-panel").open || !state?.report) return;
    if (currentProduct === null) {
      summary.textContent = "Choose a product to inspect its EXCLUDE89 decisions.";
      return;
    }
    const lpar = $("lpar").value;
    const affected = points.filter(point => point.withheld.length && (!lpar || point.withheld.includes(lpar)));
    const full = affected.filter(point => point.exclusionStatus === "excluded").length;
    const inactive = points.filter(point => point.exclusionStatus === "excluded" && !point.withheld.length).length;
    const missing = points.filter(point => point.exclusionStatus === "missing_capacity").length;
    const unknown = points.filter(point => point.exclusionStatus === "unknown_activity").length;
    summary.textContent = `${$("chart-period").textContent} · Affected hours: ${affected.length} (${full} full, ${affected.length - full} partial). Active zero readings count. ` +
      `Other product decisions outside the list: ${inactive} full exclusions without active LPARs, ${missing} missing capacity, ${unknown} unresolved activity. ` +
      (lpar ? "Only hours withholding this LPAR are listed. Rows show the whole product." : "");
    table(root, ["Site-local hour ↓", "Product exclusion", "Withheld active LPARs", "Raw product (MSU)", "Eligible product (MSU)"],
      affected.reverse().map(point => {
        const jump = node("button", stamp(point.hour), "product-name");
        jump.type = "button";
        jump.onclick = () => { selectHour(point.hour); focusSection("contributors-title"); };
        return [jump, point.exclusionStatus === "excluded" ? "Full" : "Partial",
          point.withheldReadings.join(", "), num(point.rawProduct), num(point.eligibleProduct)];
      }), "No active LPARs were reported withheld in this scope.");
  }
  $("exclusion-panel").ontoggle = renderExclusions;
  function renderDays() {
    $("daily-table").replaceChildren();
    $("daily-scope").textContent = $("chart-period").textContent;
    if (!$("daily-panel").open || !state?.report) return;
    const days = D.dailyPeaks(points, selectedMonth());
    table($("daily-table"), ["Site date", "Coverage", "Observed peak (MSU)", "Inspect peak"], days.map(day =>
      [day.date, `${day.observed} / ${day.expected}`, day.unverified ? "Unverified" : day.peak, dayPicker(day, "Peak")]),
      "No usage days available.");
  }
  function dayPicker(day, label) {
    if (!day.hours.length) return null;
    const jump = node("select");
    jump.setAttribute("aria-label", `${label} hours on ${day.date}`);
    const prompt = new Option(`${day.hours.length} hour(s)`, "");
    prompt.disabled = true;
    jump.append(prompt, ...day.hours.map(time => new Option(stamp(time).slice(11), time)));
    jump.value = "";
    jump.onchange = () => {
      selectHour(jump.value);
      jump.value = "";
      focusSection("contributors-title");
    };
    return jump;
  }
  $("daily-panel").ontoggle = renderDays;
  function renderHourGaps(month) {
    const {runs, missing, inactive, zeros} = D.hourGaps(points, month);
    $("gap-summary").textContent = `${$("chart-period").textContent} · Hours with missing capacity or unresolved activity: ${missing} · Known inactive: ${inactive} · Measured zero: ${zeros}. Site-local ranges include both endpoints.`;
    table($("gap-table"), ["Reason", "First hour", "Last hour", "Hours", "Inspect"], runs.map(run => {
      let jump = null;
      if (run.modeled) {
        jump = node("button", "Go to first hour", "secondary");
        jump.type = "button";
        jump.setAttribute("aria-label", `Go to first hour · ${stamp(run.first)} · ${run.reason}`);
        jump.onclick = () => { selectHour(run.first); $("hour").focus(); };
      }
      return [run.reason, stamp(run.first), stamp(run.last), run.count, jump];
    }), "All hours are available in this scope.");
  }
  function renderSingleLpar() {
    const input = $("single-target"), status = $("single-status"), results = $("single-results");
    $("single-scope").textContent = $("chart-period").textContent;
    results.replaceChildren();
    input.disabled = Boolean($("lpar").value);
    status.textContent = input.disabled ? "Choose All LPARs in this scope to check the full total." : "";
    if (input.disabled || !input.value.trim()) return;
    const candidates = Array.from($("lpar").options, option => option.value).filter(Boolean);
    const month = selectedMonth();
    const result = D.singleLparCheck(points, month, candidates, input.value.trim());
    if (!result) {
      status.textContent = "Enter a nonnegative whole number with up to 16 digits, without commas.";
      return;
    }
    const {checked, above, rows, complete} = result;
    status.textContent = `Checked ${checked} of ${month.expected_hours} hours. ${above} above target.`;
    if (above) status.textContent += ` Largest observed excess: ${result.excess} MSU.`;
    if (!complete) status.textContent += " Incomplete evidence. Only observed counterexamples are conclusive.";
    else if (!above) status.textContent += " Target already met.";
    if (result.unordered) status.textContent += ` Skipped ${result.unordered} hour(s) requiring the original numeric LPAR order for rounding.`;
    if (!above) return;
    table(results, ["LPAR", "Single-LPAR check", "First counterexample (site local)", "Other LPARs (MSU)"],
      rows.map(row => [row.name, row.hour ? "Ruled out" : complete ? "Not ruled out" : "Unknown",
        stamp(row.hour), row.others ?? "—"]));
  }
  $("single-target").oninput = renderSingleLpar;

  // Keep the fingerprint operation separate from analysis. Edits and scope changes
  // invalidate outstanding reads as well as the previous download action.
  let assumptionWorker;
  function clearAssumptions() {
    assumptionWorker?.terminate();
    assumptionWorker = null;
    $("assumptions-status").textContent = "";
    $("assumptions-save").disabled = true;
    $("assumptions-save").onclick = null;
  }

  function setupSensitivity() {
    clearAssumptions();
    const unavailable = currentProduct === null || Boolean($("lpar").value);
    $("sensitivity-scope").textContent = $("chart-period").textContent;
    $("sensitivity-controls").hidden = unavailable;
    $("assumptions").hidden = unavailable;
    $("sensitivity-target").value = "";
    $("sensitivity-month-option").hidden = state.report.monthly.length < 2;
    $("sensitivity-months").checked = false;
    $("sensitivity-months").disabled = false;
    $("sensitivity-comparison").replaceChildren();
    $("sensitivity-results").replaceChildren();
    const limits = $("sensitivity-limits");
    limits.replaceChildren();
    $("sensitivity-selection").replaceChildren();
    $("sensitivity-window").checked = false;
    $("sensitivity-hours").hidden = true;
    field("sensitivity-first", []);
    field("sensitivity-last", []);
    $("sensitivity-solve").checked = false;
    $("sensitivity-manual").hidden = false;
    $("sensitivity-auto").hidden = true;
    $("sensitivity-status").textContent = unavailable ? "Choose a product and All LPARs in this scope." : "";
    if (unavailable) return;
    for (const option of $("lpar").options) {
      if (!option.value) continue;
      const label = node("label", option.value, "inline-select"), input = node("input");
      input.name = option.value;
      input.inputMode = "decimal";
      input.autocomplete = "off";
      input.placeholder = "Unchanged";
      label.append(input);
      limits.append(label);
      const choice = node("label", option.value), check = node("input");
      check.type = "checkbox";
      check.name = option.value;
      choice.prepend(check);
      $("sensitivity-selection").append(choice);
    }
  }

  function compareSensitivity(month, result, limits, target) {
    const root = $("sensitivity-comparison"), cpc = $("cpc").value;
    const rows = state.report.monthly.map(item => {
      const coverage = count => `${count} / ${item.expected_hours}`;
      if (!item.rows.some(row => row.cpc === cpc && row.product === currentProduct)) {
        return [item.usage, coverage(0), null, null, null, "Scope unavailable", null];
      }
      const hours = item === month ? points : D.observedHours(state.report, item, cpc, currentProduct, null);
      const check = item === month ? result : D.productSensitivity(hours, item, limits, target);
      const eligible = new Set(hours.flatMap(hour => hour.contributors.map(row => row.name)));
      const absent = [...limits.keys()].filter(name => !eligible.has(name));
      let status = check.complete ? target ? check.above ? "Above target" : "Target met" : "Complete" : "Incomplete";
      if (absent.length) status += " · No eligible contribution found for " + absent.join(", ");
      if (!check.rows.length) return [item.usage, coverage(0), null, null, null, status, null];
      const peaks = check.rows.filter(([, before, after]) => before === check.original || after === check.peak);
      const details = node("details"), grid = node("div");
      details.append(node("summary", `Peak hours (${peaks.length})`), grid);
      table(grid, ["Site time", "Before", "After"], peaks.map(([hour, before, after]) => [stamp(hour), before, after]));
      return [item.usage, coverage(check.checked), check.original, check.peak, stamp(check.rows[0][0]), status, details];
    });
    const grid = node("div");
    root.append(node("h3", `${cpc} · ${currentProduct} · Usage months`),
      node("p", "Observed peaks in MSU. Expand each month for all original and adjusted peak hours. Incomplete months cannot confirm a target.", "caption"), grid,
      node("h3", `${month.usage} · Hourly results`));
    table(grid, ["Usage", "Checked hours", "Before", "After", "First adjusted peak (site time)", "Evidence", "Ties and changes"], rows);
  }

  function populateInterval() {
    if ($("sensitivity-first").options.length) return;
    const hours = points.map(point => point.hour).sort().map(hour => [hour, stamp(hour)]);
    field("sensitivity-first", hours);
    field("sensitivity-last", hours, hours.at(-1)?.[0]);
  }

  $("sensitivity-controls").oninput = () => {
    clearAssumptions();
    const solve = $("sensitivity-solve").checked;
    $("sensitivity-manual").hidden = solve;
    $("sensitivity-auto").hidden = !solve;
    const selected = solve ? new Set(Array.from($("sensitivity-selection").querySelectorAll(":checked"), input => input.name)) : null;
    const limits = new Map();
    if (!solve) for (const input of $("sensitivity-limits").querySelectorAll("input")) {
      if (input.value.trim()) limits.set(input.name, input.value.trim());
    }
    const month = selectedMonth(), target = $("sensitivity-target").value.trim();
    const status = $("sensitivity-status"), results = $("sensitivity-results");
    results.replaceChildren();
    status.textContent = "";
    const windowed = $("sensitivity-window").checked;
    const compare = $("sensitivity-months");
    compare.disabled = solve || windowed;
    if (compare.disabled) compare.checked = false;
    $("sensitivity-comparison").replaceChildren();
    $("sensitivity-hours").hidden = !windowed;
    let interval = null;
    if (windowed) {
      populateInterval();
      const first = $("sensitivity-first").value, last = $("sensitivity-last").value;
      if (!first || !last || first > last) {
        status.textContent = "Choose an available first hour at or before the last hour.";
        return;
      }
      interval = {first, last};
      status.textContent = `Limits apply from ${stamp(first)} through ${stamp(last)} inclusive (site time). `;
    }
    if (solve ? !selected.size || !target : !limits.size) return;
    const result = D.productSensitivity(points, month, limits, target, selected, interval);
    if (!result) {
      status.textContent = "Use nonnegative decimals without commas, up to 16 integer and 28 fractional digits. Limits support 28 significant digits.";
      return;
    }
    if (!solve && result.complete) {
      $("assumptions-save").disabled = false;
      $("assumptions-save").onclick = () => shareLimits({limits: [...limits], target, interval});
    }
    if (compare.checked) compareSensitivity(month, result, limits, target);
    const {rows, original, peak, ties, complete, above} = result;
    status.textContent += `Checked ${result.checked} of ${month.expected_hours} hours.`;
    if (result.message) status.textContent += " " + result.message;
    if (!complete) status.textContent += " Incomplete evidence. Target attainment cannot be confirmed.";
    if (!rows.length) return;
    status.textContent += ` Observed peak ${original} MSU. Adjusted peak ${peak} MSU across ${ties} hour(s).`;
    if (target) status.textContent += above ? ` ${above} hour(s) above target.` : complete ? " Target met in this scenario." : "";
    table(results, ["Site-local hour", "Observed (MSU)", "Adjusted (MSU)", "Reduction (MSU)"],
      rows.map(([hour, ...values]) => [stamp(hour), ...values]));
  };

  function applyLimits(plan, binding) {
    const {limits, target, interval} = plan;
    const decimal = value => typeof value === "string" && /^\d+(?:\.\d+)?$/.test(value);
    const inputs = new Map(Array.from($("sensitivity-limits").querySelectorAll("input"), input => [input.name, input]));
    if (Object.keys(plan).length !== Object.keys(binding).length + 3 ||
        !Object.entries(binding).every(([key, value]) => plan[key] === value) ||
        (target !== "" && !decimal(target)) || !Array.isArray(limits) || !limits.length || limits.length > inputs.size ||
        !limits.every(pair => Array.isArray(pair) && pair.length === 2 && inputs.has(pair[0]) && decimal(pair[1])) ||
        new Map(limits).size !== limits.length) return false;
    if (interval !== null) {
      const hours = new Set(points.map(point => point.hour));
      if (!interval || Object.keys(interval).length !== 2 || !hours.has(interval.first) ||
          !hours.has(interval.last) || interval.first > interval.last) return false;
      populateInterval();
      $("sensitivity-window").checked = true;
      $("sensitivity-first").value = interval.first;
      $("sensitivity-last").value = interval.last;
    }
    $("sensitivity-target").value = target;
    for (const [name, limit] of limits) inputs.get(name).value = limit;
    $("sensitivity-controls").oninput();
    return !$("assumptions-save").disabled;
  }

  const maxAssumptionBytes = 1024 * 1024;
  function shareLimits(values, file) {
    const status = $("assumptions-status");
    const scope = {usage: selectedMonth().usage, cpc: $("cpc").value, product: currentProduct};
    const job = new Worker("./saved-worker.js");
    assumptionWorker?.terminate();
    assumptionWorker = job;
    status.textContent = "Checking selected product usage…";
    job.onerror = () => {
      if (job === assumptionWorker) status.textContent = "Could not check usage in this browser.";
      job.terminate();
    };
    job.onmessage = async ({data}) => {
      job.terminate();
      if (job !== assumptionWorker) return;
      if (!data.sha256) {
        status.textContent = "Could not fingerprint the selected usage. Use HTTPS or the local launcher.";
        return;
      }
      const binding = {format: "workbench-limits-v1", ...scope, sha256: data.sha256};
      if (!file) {
        const blob = new Blob([JSON.stringify({...binding, ...values})], {type: "application/json"});
        if (blob.size > maxAssumptionBytes) {
          status.textContent = "Assumptions must fit within 1 MiB.";
          return;
        }
        downloadBlob(blob, "workbench-limits.json");
        status.textContent = "Assumptions downloaded.";
        return;
      }
      let plan;
      try {
        if (file.size <= maxAssumptionBytes) plan = JSON.parse(await file.text());
      } catch { /* Reject unreadable files like any other invalid plan. */ }
      if (job !== assumptionWorker) return;
      if (plan && applyLimits(plan, binding)) status.textContent = "Assumptions loaded and recalculated.";
      else {
        setupSensitivity();
        status.textContent = "Cannot apply assumptions. Check the file and select the matching complete month, CPC and product.";
      }
    };
    job.postMessage({report: state.report, scope, assumptions: true});
  }
  $("assumptions-open").onclick = () => $("assumptions-file").click();
  $("assumptions-file").onchange = event => {
    const [file] = event.target.files;
    if (!file) return;
    event.target.value = "";
    setupSensitivity();
    shareLimits(null, file);
  };

  function renderThreshold() {
    const input = $("threshold").value.trim(), status = $("threshold-status"), results = $("threshold-results");
    $("threshold-scope").textContent = $("chart-period").textContent;
    const days = $("threshold-days");
    days.replaceChildren();
    results.replaceChildren();
    status.textContent = "";
    if (!input) return;
    const matches = D.thresholdEpisodes(points, input, selectedMonth());
    if (!matches) {
      status.textContent = "Enter a nonnegative number such as 12886 or 69.75, without commas.";
      return;
    }
    const {episodes, unavailable} = matches;
    const count = episodes.reduce((total, hours) => total + hours.length, 0);
    status.textContent = count ? `${count} matching hour${count === 1 ? "" : "s"} in ${episodes.length} run${episodes.length === 1 ? "" : "s"}.` : "No matching hours.";
    if (unavailable) status.textContent += ` Skipped ${unavailable} reading(s) outside supported precision.`;
    function showDays(title, rows) {
      if (!rows.length) return;
      const grid = node("div");
      days.append(node("h3", title), grid);
      table(grid, ["Site date", "Hours at or above minimum", "Coverage", "Inspect"], rows.map(day =>
        [day.date, day.observed ? day.hours.length : null, `${day.observed} / ${day.expected}`, dayPicker(day, "Matching")]));
    }
    showDays("Complete days by matching hours", matches.ranked);
    showDays("Partial days · observed matches only, unranked", matches.partial);
    if (!count) return;
    table(results, ["First hour", "Last hour", "Hours", "Inspect"], episodes.map(hours => {
      const jump = node("select");
      jump.setAttribute("aria-label", "Inspect a matching hour from " + stamp(hours[0]));
      jump.append(new Option("Jump to hour", ""), ...hours.map(hour => new Option(stamp(hour), hour)));
      jump.onchange = () => {
        if (!jump.value) return;
        selectHour(jump.value);
        jump.value = "";
        focusSection("contributors-title");
      };
      return [stamp(hours[0]), stamp(hours.at(-1)), hours.length, jump];
    }));
  }
  $("threshold").oninput = renderThreshold;

  function setPeakHours(hours, second = null) {
    setTiedComparison([]);
    $("peak-navigation").hidden = !hours.length;
    $("peak-count").textContent = hours.length ? `${hours.length} site-local hour${hours.length === 1 ? "" : "s"}` : "";
    peakOptions("peak-hour", hours);
    const lower = second?.hours || [];
    $("second-navigation").hidden = !lower.length;
    $("second-count").textContent = lower.length ? `${second.value} MSU · ${lower.length} site-local hour(s)` : "";
    $("second-note").hidden = !hours.length || Boolean(lower.length);
    $("second-note").textContent = !hours.length || lower.length ? "" : second ?
      "No second distinct observed value." : "Cannot verify a second peak from the available precision or partition order.";
    peakOptions("second-hour", lower);
  }
  function peakOptions(id, hours) {
    field(id, hours.map(time => [time, stamp(time)]));
    if (hours.length) {
      const prompt = new Option("Choose a peak hour", "");
      prompt.disabled = prompt.hidden = true;
      $(id).prepend(prompt);
    }
  }
  function scopeLabel(cpc, product, lpar) {
    return [cpc, product === null ? "Whole CPC" : `Product ${product}`,
      lpar ? `LPAR ${lpar}` : "All LPARs"].join(" · ");
  }
  const savedPoints = new Set();
  $("save-point").onclick = () => {
    if (!selectedHour) return;
    const month = $("month").value, cpc = $("cpc").value, product = currentProduct;
    const lpar = $("lpar").value, hour = selectedHour;
    const key = JSON.stringify([month, cpc, product, lpar, hour]);
    if (savedPoints.has(key)) {
      $("point-status").textContent = "This selection is already saved.";
      return;
    }
    savedPoints.add(key);
    const label = [titleMonth(month), scopeLabel(cpc, product, lpar), stamp(hour)].join(" · ");
    const item = node("div", null, "actions");
    const restore = node("button", "Restore", "secondary"), remove = node("button", "Delete", "link-button");
    restore.type = remove.type = "button";
    restore.setAttribute("aria-label", "Restore " + label);
    remove.setAttribute("aria-label", "Delete " + label);
    restore.onclick = () => {
      $("month").value = month;
      setCpcs(cpc, product, hour, lpar);
      focusSection("contributors-title");
    };
    remove.onclick = () => {
      savedPoints.delete(key);
      item.remove();
      $("point-status").textContent = "Selection deleted.";
      $("save-point").focus();
    };
    item.append(node("span", label, "caption"), restore, remove);
    $("saved-points").append(item);
    $("point-status").textContent = "Saved " + label;
  };

  let traceWorker = null;
  function resetTrace(message) {
    traceWorker?.terminate();
    traceWorker = null;
    $("trace-cancel").hidden = true;
    $("trace-records").replaceChildren();
    const cpc = $("cpc").value, lpar = $("lpar").value, hour = selectedHour;
    const point = state?.trace && state.report.hours.find(item => item.cpc === cpc && item.hour === hour);
    const mean = own(point?.lpar_means, lpar);
    const reason = state?.saved ? "Source records unavailable in saved reports. Analyze the original RDW files with the site model." :
      !state?.trace ? (native ? "Analyze unblocked RDW files with a site model using local Python to inspect source records." :
        "Analyze unblocked RDW files with a site model in this tab to inspect source records.") :
      !$("pending-inputs").hidden ? "Inputs changed. Restore the original selection or run the analysis again." :
      analysisBusy ? "Wait for the current analysis to finish." :
      !lpar || !hour ? "Choose an LPAR and a site-local hour above." :
      mean == null ? "Missing capacity for this LPAR and hour. No complete mean to verify." : "";
    const label = cpc + " · " + lpar + " · " + stamp(hour);
    $("trace-status").textContent = reason || message || label;
    $("trace-run").disabled = Boolean(reason);
    $("trace-run").onclick = reason ? null : () => findRecords({cpc, lpar, hour, mean}, label);
  }
  $("trace-cancel").onclick = () => resetTrace(canceled("Search canceled."));
  async function findRecords(selection, label) {
    const {files, supplied} = state.source, trace = {...state.trace, ...selection};
    const status = $("trace-status");
    resetTrace("Reading original RDW files…");
    $("trace-run").disabled = true;
    $("trace-cancel").hidden = false;
    let reader;
    try {
      reader = traceWorker = analysisWorker();
      reader.onerror = () => {
        if (reader === traceWorker) resetTrace("Could not start the local source reader.");
      };
      reader.onmessage = ({data}) => {
        if (reader !== traceWorker) return;
        if (data.phase === "reading") status.textContent = "Checking source · " + num(data.read) + " bytes read";
        if (data.phase === "error") resetTrace("Source check failed. " + data.message);
        if (data.phase !== "complete") return;
        resetTrace(label + " · " + data.starts + " distinct starts · Mean LAC " + data.mean + " MSU");
        table($("trace-records"), ["File #", "Original file", "Byte offset", "SID", "RMF start (site time)", "Seconds", "LAC (MSU)", "Use"],
          data.rows.map(([index, offset, sid, start, duration, lac, duplicate]) =>
            [index + 1, node("bdi", files[index].name), offset, sid, start.replace("T", " "), duration, lac, duplicate ? "Duplicate" : "Counted"]));
      };
      // Probe each original File before entering WORKERFS. An edited file can
      // fail its first synchronous read inside WebAssembly, and an entire
      // one-block BDW can look like a single valid RDW in Auto mode.
      for (const [index, file] of files.entries()) {
        const prefix = new Uint8Array(await file.slice(0, 32767).arrayBuffer());
        if (reader !== traceWorker) return;
        const length = prefix[0] * 256 + prefix[1];
        if (length <= prefix.length && SMF.looksBlocked(prefix.subarray(0, length))) {
          resetTrace(`File ${index + 1} may contain a BDW block. Normalize blocked input to RDW and rerun the analysis.`);
          return;
        }
      }
      const parameters = supplied.mapping ? {mapping: new Uint8Array(await supplied.mapping.arrayBuffer())} : {};
      if (reader === traceWorker) reader.postMessage({trace, intake: state.source.intake, files: files.map(data => ({data, format: "rdw"})), parameters, trackProgress: true});
    } catch {
      if (!reader || reader === traceWorker) resetTrace("Could not reopen the original inputs. Re-select them and rerun the analysis.");
    }
  }

  function renderHour() {
    resetTrace();
    $("save-point").disabled = !selectedHour;
    $("point-status").textContent = "";
    const peaks = $("peak-hour");
    for (const picker of [peaks, $("second-hour")]) {
      picker.value = selectedHour;
      if (picker.selectedIndex < 0) picker.value = "";
    }
    drawLine($("capacity-chart"), points, {hour: selectedHour, inspect: selectHour, label: "Observed hourly R4HA in MSU. Select a point to inspect LPAR contributions."});
    renderContributors();
    setTiedComparison(currentProduct !== null && peaks.value ?
      Array.from(peaks.options, option => option.value).filter(time => time && time !== selectedHour) : []);
    renderPeakPair();
    renderProducts();
  }
  function selectHour(hour, refocus = false) {
    selectedHour = hour; $("hour").value = hour;
    renderHour();
    if (refocus) [...$("capacity-chart").querySelectorAll("[data-hour]")].find(dot => dot.getAttribute("data-hour") === hour)?.focus();
  }
  function productButton(product) {
    const button = node("button", product, "product-name");
    button.type = "button";
    button.onclick = () => {
      $("lpar").value = "";
      setScopes(product, selectedHour);
      focusSection("contributors-title");
    };
    return button;
  }
  function showLparProducts(name) {
    const panel = $("lpar-products"), title = node("h3", `${name} · ${$("cpc").value} · ${stamp(selectedHour)} site time`);
    const results = node("div");
    title.tabIndex = -1;
    panel.replaceChildren(title, node("p", "Products can overlap. Read each contribution separately. Choose a product to inspect all its LPARs at this hour.", "caption"), results);
    const rows = D.productsAtHour(state.report, selectedMonth(), $("cpc").value, selectedHour, name);
    table(results, ["Product", "LPAR contribution (MSU)", "Membership"], rows.map(row => [
      productButton(row.product), num(row.value), row.status === "Observed" ? "Included" : row.status
    ]), "No products configured for this CPC.");
    title.focus();
  }
  function savedUsageNotice({studioEvidence}, fallback) {
    if (studioEvidence?.historyActivity)
      return "Analysis results show usage only. Studio’s Workloads and Jobs & STCs tabs show the History inventory and any available activity identifiers.";
    return studioEvidence?.activity || studioEvidence?.billing ?
      "Analysis results show usage only. Studio retains any optional evidence loaded in this tab." :
      fallback;
  }
  function renderProducts() {
    const month = selectedMonth(), cpc = $("cpc").value;
    const rows = D.productsAtHour(state.report, month, cpc, selectedHour);
    table($("product-breakdown"), ["Product", "Eligible (MSU)", "Raw before EXCLUDE89 (MSU)", "Usage evidence"], rows.map(row => {
      return [productButton(row.product), node("strong", num(row.value), "product-reading"), num(row.rawProduct), row.status];
    }), "No products are configured for this month and CPC. Add product activity rules or declarations to the site model, then rerun the analysis.");
    $("overview-pricing-note").textContent = state.saved ? savedUsageNotice(state, "Only usage data was opened.") + " Full report ZIPs may contain prices and sensitive inputs." : !state.report.prices ?
      "Cost amounts are hidden. Monthly estimates use site model tariffs. Supplied product charges are separate billing evidence." :
      "Monthly estimates use tariffs from the site model. Supplied product charges are separate billing evidence.";
  }
  let pair = null, pairRunId = null;
  function closePairResult() {
    if (pairRunId === runId && worker) $("cancel-run").click();
    pairRunId = null;
    clearSuiteResult();
    $("pair-suites").hidden = true;
    $("suite-file").value = "";
    $("suite-window").onchange = $("suite-file").onchange = $("suite-run").onclick = null;
    field("suite-window", []);
    $("suite-scope").textContent = "";
    $("pair-result").hidden = true;
    $("pair-frame").removeAttribute("srcdoc");
    delete $("pair-frame").dataset.report;
  }
  function resetPeakPair() {
    pair = null;
    closePairResult();
    $("peak-pair").hidden = true;
    $("pair-month").onchange = $("pair-hour").onchange = null;
    $("pair-note").textContent = $("pair-scope").textContent = "";
    for (const id of ["pair-month", "pair-hour"]) field(id, []);
  }
  function renderPeakPair() {
    const month = selectedMonth(), cpc = $("cpc").value, product = currentProduct;
    const previousMonth = $("pair-month").value, previousHour = $("pair-hour").value;
    resetPeakPair();
    if (!state.source || !product || $("lpar").value || !$("peak-hour").value) return;
    const candidates = state.report.monthly.filter(item => item !== month).map(item => ({
      usage: item.usage, row: item.rows.find(row => row.cpc === cpc && row.product === product)
    })).filter(item => item.row?.levels[0]?.[1].length);
    if (!candidates.length) return;
    $("peak-pair").hidden = false;
    $("pair-scope").textContent = `Reference · ${product} · ${cpc} · usage month ${month.usage} · ${stamp(selectedHour)} site local`;
    field("pair-month", candidates.map(item => [item.usage, titleMonth(item.usage)]), previousMonth);
    const update = () => {
      closePairResult();
      const compared = candidates.find(item => item.usage === $("pair-month").value);
      const hours = compared.row.levels[0][1];
      field("pair-hour", hours.map(hour => [hour, stamp(hour)]), $("pair-hour").value || previousHour);
      pair = {cpc, product, reference_usage_month: month.usage, compared_usage_month: compared.usage,
        reference_peak_hour: selectedHour, compared_peak_hour: $("pair-hour").value};
      updatePairActions(analysisBusy);
    };
    $("pair-month").onchange = $("pair-hour").onchange = update;
    update();
  }
  function updatePairActions(busy) {
    if (!pair) return;
    const {supplied, options} = state.source, notes = [];
    const overlap = Math.abs(Date.parse(pair.reference_peak_hour + "Z") - Date.parse(pair.compared_peak_hour + "Z")) < 4 * 3600000;
    if (!supplied.mapping) notes.push("Analyze with an explicit SID map to compare activity.");
    else {
      notes.push("WLM requires matching RMF 72-3 records. Missing evidence can prevent comparisons.");
      if (!options.job_windows) notes.push("For Job/STC, analyze with Include Job/STC peak windows and SMF 30-2/3.");
      if (overlap) notes.push("Job/STC windows overlap. Choose peaks at least four hours apart.");
    }
    $("pair-note").textContent = notes.join(" ");
    $("suite-run").disabled = busy || !$("suite-file").files.length;
    $("suite-window").disabled = $("suite-file").disabled = busy;
    $("pair-wlm").disabled = busy || !supplied.mapping;
    $("pair-jobs").disabled = busy || !supplied.mapping || !options.job_windows || overlap;
  }
  function comparePair(jobs) {
    const selection = pair, source = state.source;
    const page = jobs ? "monthly-job-peak-comparison" : "monthly-wlm-contributors";
    const parameter = page.replaceAll("-", "_");
    const request = {schema: `workbench-${page}-v1`, ...selection};
    const extra = {[parameter]: new TextEncoder().encode(JSON.stringify(request))};
    const supplied = Object.fromEntries(Object.entries(source.supplied).filter(([key]) => ["model", "mapping", "activity"].includes(key)));
    closePairResult();
    const id = initializeRun("Preparing the selected monthly comparison…");
    pairRunId = id;
    $("pair-note").textContent = "Preparing the selected monthly comparison…";
    prepareAnalysis(id, {...source, supplied, options: {job_windows: jobs}}, extra, async data => {
      if (selection !== pair) return;
      const name = page + ".html", html = own(data.pages, name);
      const file = jobs ? "monthly-job-peak-selection.json" : "monthly-wlm-selection.json";
      const report = page + ".json";
      const evidence = await D.archiveJson(data.archive, jobs ? [file, report] : [file]);
      const resolved = evidence[file];
      if (!html || !Object.keys(request).every(key => resolved?.[key] === request[key])) {
        throw new Error("The report did not resolve both selected peaks. Check the capture and SID map.");
      }
      const current = () => id === runId && selection === pair;
      await previewReport($("pair-frame"), name, html, current);
      if (!current()) return;
      if (jobs) setupSuites(evidence[report].windows, selection, supplied);
      $("pair-result").hidden = false;
      if (active === "overview") focusSection("pair-back");
    });
  }
  $("pair-wlm").onclick = () => comparePair(false);
  $("pair-jobs").onclick = () => comparePair(true);
  $("pair-back").onclick = () => { closePairResult(); focusSection("pair-title"); };

  function clearSuiteResult() {
    $("suite-result").hidden = true;
    $("suite-status").textContent = "";
    $("suite-frame").removeAttribute("srcdoc");
    delete $("suite-frame").dataset.report;
    $("pair-frame").hidden = false;
  }
  $("suite-back").onclick = () => { clearSuiteResult(); $("suite-window").focus(); };

  function setupSuites(windows, selection, supplied) {
    const choices = windows.filter(w => w.eligible_lpars?.length && !w.outside_model_hours.length &&
      w.selected_peak_hour === selection[w.role + "_peak_hour"]);
    if (!choices.length) return;
    $("pair-suites").hidden = false;
    field("suite-window", choices.map(w => [w.role, w.role + " · " + stamp(w.selected_peak_hour)]));
    const selected = () => choices.find(w => w.role === $("suite-window").value);
    const update = () => {
      clearSuiteResult();
      $("suite-scope").textContent = selection.cpc + " · " + selected().eligible_lpars.join(", ");
      $("suite-run").disabled = !$("suite-file").files.length;
    };
    $("suite-window").onchange = $("suite-file").onchange = update;
    update();
    $("suite-run").onclick = () => {
      clearSuiteResult();
      const w = selected(), file = $("suite-file").files[0];
      if (file.size + Object.values(supplied).reduce((n, item) => n + item.size, 0) > 32 * 1024 * 1024) {
        $("suite-status").textContent = "Model and auxiliary inputs exceed the 32 MiB combined limit.";
        return;
      }
      const scope = {schema: "workbench-job-stc-suites-v1", cpc: selection.cpc,
        endpoint_local: w.selected_peak_hour, lpars: w.eligible_lpars};
      // Keep the original bytes so the Suite engine can reject duplicate JSON keys.
      const job_stc_suites = new Blob([JSON.stringify(scope).slice(0, -1), ',"suites":', file, '}']);
      const id = pairRunId = initializeRun("Analyzing Job/STC Suites…");
      const current = () => id === runId && selection === pair;
      prepareAnalysis(id, {...state.source, supplied: {...supplied, job_stc_suites}, options: {job_windows: true}}, {}, async data => {
        const name = "job-stc-suites.html", replay = "job-stc-suites-selection.json";
        const resolved = (await D.archiveJson(data.archive, [replay]))[replay];
        if (!own(data.pages, name) || !Object.keys(scope).every(k => JSON.stringify(resolved?.[k]) === JSON.stringify(scope[k]))) {
          throw new Error("The Suite report did not resolve the selected window and LPARs.");
        }
        await previewReport($("suite-frame"), name, data.pages[name], current);
        if (!current()) return;
        $("pair-frame").hidden = true;
        $("suite-result").hidden = false;
        if (active === "overview") focusSection("suite-back");
      });
    };
  }

  let scaleRequest = null;
  function clearScale() {
    if (scaleRequest === runId) {
      runId++; stopWorker(); setBusy(false); message("");
    }
    scaleRequest = null;
    $("scale-save").hidden = true;
    $("scale-save").onclick = null;
    $("group-keep").hidden = true;
    $("group-keep").onclick = null;
    $("group-compare-status").textContent = "";
    $("scale-result").replaceChildren();
    $("group-limit").oninput = null;
    $("group-limit").value = "";
    $("group-limit-status").textContent = "";
    $("group-crossings").replaceChildren();
    $("group-windows").hidden = true;
    $("group-windows").open = false;
    for (const id of ["group-window-scope", "group-window-end", "group-window-summary", "group-window-hours", "group-window-work"]) {
      $(id).onchange = null;
      $(id).replaceChildren();
    }
    $("scale-status").textContent = "";
  }

  function updateGroupOperation() {
    const operation = $("group-operation").value;
    for (const item of $("group-scale").querySelectorAll("[data-operation]")) {
      item.hidden = item.dataset.operation !== operation;
    }
    $("scale-preview").textContent = operation === "rank" ? "Rank UTC shifts" : "Preview group " + operation;
  }
  $("group-operation").onchange = updateGroupOperation;

  function groupAlternative(report, operation) {
    const {plan, source} = report;
    const action = plan[operation];
    const findPeak = (scope, cpc, name) => report.peaks.find(row =>
      row.scope === scope && row.cpc === cpc && row.name === name)?.scenario_peak?.msu;
    const cpc = findPeak("CPC", source.cpc, null);
    const lpar = findPeak("LPAR", source.cpc, source.lpar);
    if (cpc == null || lpar == null) return null;
    const label = operation === "move" ? "Move to " + action.target.cpc + " / " + action.target.lpar :
      operation === "scale" ? "Scale × " + action.factor : "Shift " + (action.hours > 0 ? "+" : "") + action.hours + " h UTC";
    const service = report.selected_scenario_million_su ?? report.shifted_within_lpar_million_su ?? report.added_to_target_million_su;
    return {operation, plan, label, cpc, lpar, service};
  }

  function setupGroupComparison(restore) {
    // One open Job/STC detail, one original analysis. Each preview already passed the source digest check.
    const alternatives = [];
    const status = $("group-compare-status");
    $("group-forget").onclick = () => {
      alternatives.length = 0;
      $("group-alternatives").hidden = true;
      $("group-comparison").replaceChildren();
      $("group-compare-scope").textContent = "";
      status.textContent = "";
    };
    function keep(item) {
      const {jobs, product_membership} = item.plan[item.operation];
      const first = alternatives[0];
      if (first) {
        const original = first.plan[first.operation];
        if (JSON.stringify(original.jobs) !== JSON.stringify(jobs) || original.product_membership !== product_membership) {
          status.textContent = "Select the same runs and product membership or clear the comparison first.";
          return;
        }
        if (alternatives.some(row => row.operation === item.operation &&
          row.plan.binding[item.operation + "_sha256"] === item.plan.binding[item.operation + "_sha256"])) {
          status.textContent = "Already in the comparison.";
          return;
        }
      }
      alternatives.push(item);
      status.textContent = "";
      $("group-alternatives").hidden = false;
      $("group-compare-scope").textContent = jobs.map(job => [job.job, job.jes_id, job.sid, job.reader_start_local].join(" ")).join(" · ") +
        " · Product membership " + product_membership + ". Source peaks in MSU/h. Restore reruns the original files. Leaving this detail clears the list.";
      table($("group-comparison"), ["Alternative", "Source CPC", "Source LPAR", "Selected million SU retained", "Preview"],
        alternatives.map(row => {
          const button = node("button", "Restore", "secondary");
          button.type = "button";
          button.onclick = () => { if (!$("scale-preview").disabled) restore(row); };
          return [row.label, row.cpc, row.lpar, row.service, button];
        }));
    }
    return item => {
      if (!item) {
        status.textContent = "Complete source CPC and LPAR peaks are required for comparison.";
        return;
      }
      $("group-keep").hidden = false;
      $("group-keep").onclick = () => keep(item);
    };
  }

  function setupScale(candidates, includeAll = false) {
    if (!state.source || !candidates.length) return;
    $("group-scale").hidden = false;
    const {cpc, lpar} = candidates[0].run;
    $("scale-scope").textContent = cpc + " · " + lpar;
    const targets = state.rollup.cpcs.flatMap(scope => scope.expected_lpars
      .filter(name => scope.cpc !== cpc || name !== lpar)
      .map(name => ({cpc: scope.cpc, lpar: name})));
    field("group-target", [["", targets.length ? "Choose a target" : "No other modeled LPAR"],
      ...targets.map((target, i) => [String(i), target.cpc + " / " + target.lpar])]);
    const choices = candidates.map(({run, workload}) => {
      const input = node("input");
      input.type = "checkbox";
      input.checked = includeAll;
      input.setAttribute("aria-label", [run.job, run.jes_id, run.reader_start_local, run.sid, workload].join(" · "));
      return {run, workload, input};
    });
    table($("scale-runs"), ["Include", "Job/STC", "JES ID", "Reader start (local)", "SID", "Sysplex / Policy / Workload"],
      choices.map(({input, run, workload}) => [input, run.job, run.jes_id || "—", run.reader_start_local.replace("T", " "), run.sid, workload]));
    const compare = setupGroupComparison(({operation, plan}) => {
      clearScale();
      const action = plan[operation];
      const identity = run => JSON.stringify([run.cpc, run.lpar, run.sid, run.job, run.jes_id, run.reader_start_local]);
      const selected = new Set(action.jobs.map(identity));
      for (const {input, run} of choices) input.checked = selected.has(identity(run));
      $("group-fixed").checked = action.product_membership === "fixed";
      $("group-operation").value = operation;
      updateGroupOperation();
      if (operation === "scale") $("scale-factor").value = action.factor;
      if (operation === "shift") $("shift-hours").value = action.hours;
      if (operation === "move") $("group-target").value = targets.findIndex(target =>
        target.cpc === action.target.cpc && target.lpar === action.target.lpar);
      preview(plan, operation);
    });
    $("scale-preview").onclick = () => {
      clearScale();
      const jobs = choices.filter(({input}) => input.checked).map(({run}) => run);
      const operation = $("group-operation").value;
      const action = {jobs, product_membership: $("group-fixed").checked ? "fixed" : "unverified"};
      if (!jobs.length) {
        $("scale-status").textContent = "Select at least one run.";
        return;
      }
      if (operation === "rank") {
        const tokens = $("rank-hours").value.split(",").map(token => token.trim());
        const offsets = tokens.map(Number);
        if (tokens.length < 2 || tokens.length > 24 || new Set(offsets).size !== tokens.length ||
            tokens.some((token, i) => !/^[+-]?[0-9]+$/.test(token) || !Number.isSafeInteger(offsets[i]) || !offsets[i])) {
          $("scale-status").textContent = "Enter 2 to 24 distinct nonzero whole hours separated by commas.";
          return;
        }
        action.hours = offsets[0];
        preview({schema: "workbench-job-group-plan-v1", shift: action}, "shift", offsets.slice(1));
        return;
      }
      if (operation === "scale") {
        action.factor = $("scale-factor").value.trim();
        if (!/^(0|[1-9][0-9]*)(\.[0-9]+)?$/.test(action.factor)) {
          $("scale-status").textContent = "Enter a nonnegative decimal factor such as 0.5.";
          return;
        }
      } else if (operation === "move") {
        action.target = targets[$("group-target").value];
        if (!action.target) {
          $("scale-status").textContent = "Choose a different modeled LPAR as the target.";
          return;
        }
      } else if (operation === "shift") {
        const value = $("shift-hours").value.trim();
        const hours = Number(value);
        if (!/^[+-]?[0-9]+$/.test(value) || !Number.isSafeInteger(hours) || hours === 0) {
          $("scale-status").textContent = "Enter a nonzero whole number of hours, such as +1 or -2.";
          return;
        }
        action.hours = hours;
      }
      const plan = {schema: "workbench-job-group-plan-v1", [operation]: action};
      preview(plan, operation);
    };
    function preview(plan, operation, additionalShifts) {
      const {files, format, direct, intake} = state.source;
      const supplied = Object.fromEntries(Object.entries(state.source.supplied)
        .filter(([key]) => ["model", "mapping", "workload_job_map", "activity"].includes(key)));
      const original = state.archive;
      const id = scaleRequest = initializeRun("Recomputing captured GP for the selected runs…");
      const options = additionalShifts ? {additional_job_shifts: additionalShifts} : {};
      prepareAnalysis(id, {name: state.name, files, format, direct, intake, supplied, options},
        {job_group_plan: new TextEncoder().encode(JSON.stringify(plan))}, async ({archive}) => {
          const [evidence, baseline] = await Promise.all([
            D.archiveJson(archive, ["job-group-plan.json"]), D.archiveJson(original, ["input-digests.json"])
          ]);
          if (id !== runId) return;
          scaleRequest = null;
          const report = evidence["job-group-plan.json"];
          const digests = baseline["input-digests.json"];
          const keys = ["model_sha256", "logical_rdw_sha256", "map_sha256", "workload_job_map_sha256", "activity_sha256"];
          if (keys.some(key => report.plan.binding[key] !== digests[key])) {
            $("scale-status").textContent = "Preview inputs differ from the original analysis. Analyze the files again.";
            return;
          }
          if (additionalShifts) {
            showShiftRanking(report.shift_ranking);
            return;
          }
          showScale(report, operation);
          if (!$("scale-save").hidden) compare(groupAlternative(report, operation));
        });
    }
  }

  // GP quantities in the replay are exact decimals or numerator/denominator pairs.
  function groupRatio(value) {
    if (value.includes("/")) return value.split("/").map(BigInt);
    const [whole, fraction = ""] = value.split(".");
    return [BigInt(whole + fraction), 10n ** BigInt(fraction.length)];
  }

  function checkGroupLimit(windows) {
    const limit = $("group-limit").value.trim();
    const status = $("group-limit-status"), result = $("group-crossings");
    result.replaceChildren();
    status.textContent = "";
    if (!limit) return;
    if (!/^[0-9]+(\.[0-9]+)?$/.test(limit)) {
      status.textContent = "Enter a nonnegative decimal threshold.";
      return;
    }
    const [numerator, denominator] = groupRatio(limit);
    function exceeds(value) {
      const [n, d] = groupRatio(value);
      return n * denominator > numerator * d;
    }
    const counts = {New: 0, Removed: 0, Continuing: 0, Within: 0, Unknown: 0, Inactive: 0};
    const rows = windows.map(({members, window_end_exclusive_utc: end, baseline_msu: before, scenario_msu: after}) => {
      let change;
      if (!members || before == null || after == null) change = "Unknown";
      else if (!members.length) change = "Inactive";
      else if (exceeds(before)) change = exceeds(after) ? "Continuing" : "Removed";
      else change = exceeds(after) ? "New" : "Within";
      counts[change]++;
      return [stamp(end), before ?? "Missing", after ?? "Missing", change];
    });
    if (!rows.length) {
      status.textContent = "No four-hour windows to check.";
      return;
    }
    status.textContent = "Equality allowed. " + Object.entries(counts).map(([key, count]) => key + " " + count).join(" · ");
    table(result, ["UTC end (exclusive)", "Baseline MSU/h", "Scenario MSU/h", "Above threshold"], rows);
  }

  function setupGroupWindows(report, operation) {
    const {source, plan} = report;
    const scopes = report.peaks.filter(row =>
      (row.cpc === source.cpc || row.cpc === plan.move?.target.cpc) &&
      (row.scope !== "Product" || plan[operation].product_membership === "fixed"));
    const initial = scopes.findIndex(row => row.scope === "LPAR" && row.cpc === source.cpc && row.name === source.lpar);
    const scope = $("group-window-scope"), end = $("group-window-end");
    field(scope.id, scopes.map((row, index) => [String(index),
      [row.scope, row.cpc, row.name].filter(Boolean).join(" / ")]), String(initial));
    const [out, incoming, retained] = {
      shift: ["selected_shift_out", "selected_shift_in", "unshifted"],
      scale: ["selected_baseline", "selected_scenario", "unchanged"],
      move: ["selected_debit", "selected_credit", "unmoved"]
    }[operation].map(key => key + "_million_su");
    function draw() {
      const peak = scopes[scope.value];
      const windowRow = peak.windows.find(row => row.window_end_exclusive_utc === end.value);
      const summary = $("group-window-summary"), hours = $("group-window-hours"), work = $("group-window-work");
      hours.replaceChildren();
      work.replaceChildren();
      if (!windowRow || !windowRow.members?.length) {
        summary.textContent = !windowRow ? "No four-hour window available." :
          windowRow.members ? "Product inactive at this endpoint." : "Product membership unknown at this endpoint.";
        return;
      }
      const start = Date.parse(end.value) - 4 * 3600000;
      const members = new Set(windowRow.members);
      const included = row => row.cpc === peak.cpc && members.has(row.lpar) &&
        Date.parse(row.hour_utc) >= start && Date.parse(row.hour_utc) < Date.parse(end.value);
      const value = amount => amount ?? "Missing";
      summary.textContent = `${stamp(new Date(start).toISOString())} to ${stamp(end.value)} UTC (exclusive) · ` +
        `${value(windowRow.baseline_msu)} → ${value(windowRow.scenario_msu)} MSU/h · Hourly service in million SU`;
      table(hours, ["UTC start", "LPAR", "Baseline", "Scenario", "Evidence"],
        report.lpar_hours.filter(included).map(row => [stamp(row.hour_utc), row.lpar,
          value(row.baseline_million_su), value(row.scenario_million_su), row.evidence_status.replaceAll("_", " ")]),
        "Missing LPAR measurements.");
      table(work, ["UTC start", "LPAR", "Sysplex / Policy / Workload", "Baseline",
        operation === "scale" ? "Selected before" : "Out", operation === "scale" ? "Selected after" : "In",
        "Retained", "Scenario", "Evidence"],
        report.workload_hours.filter(included).map(row => [stamp(row.hour_utc), row.lpar,
          [row.sysplex, row.policy, row.workload].join(" / "), value(row.baseline_million_su),
          value(row[out]), value(row[incoming]), value(row[retained]), value(row.scenario_million_su),
          row.evidence_status.replaceAll("_", " ")]), "Missing workload measurements.");
    }
    $("group-limit").oninput = () => checkGroupLimit(scopes[scope.value].windows);
    scope.onchange = () => {
      const peak = scopes[scope.value];
      checkGroupLimit(peak.windows);
      field(end.id, peak.windows.map(row => {
        const date = row.window_end_exclusive_utc;
        const tags = [];
        if (peak.baseline_peak?.window_ends_exclusive_utc.includes(date)) tags.push("baseline peak");
        if (peak.scenario_peak?.window_ends_exclusive_utc.includes(date)) tags.push("scenario peak");
        return [date, [stamp(date), ...tags].join(" · ")];
      }), end.value || peak.baseline_peak?.window_ends_exclusive_utc[0]);
      draw();
    };
    end.onchange = draw;
    scope.onchange();
    $("group-windows").hidden = false;
  }

  function saveGroupPlan(plan) {
    downloadBlob(new Blob([JSON.stringify(plan, null, 2) + "\n"],
      {type: "application/json"}), "job-group-plan-input.json");
  }

  function showShiftRanking(rows) {
    const count = rows.filter(row => row.rank !== null).length;
    const baseline = rows[0].baseline_peak?.msu;
    $("scale-status").textContent = `${count} of ${rows.length} ranked by lowest four-hour CPC GP peak. ` +
      (baseline == null ? "Baseline unavailable." : `Baseline ${baseline} MSU/h.`) +
      " Equal peaks share a rank. Save one shift to replay it.";
    table($("scale-result"), ["Rank", "UTC hours", "CPC MSU/h", "UTC ends (exclusive)", "Retained million SU", "Bound replay"],
      rows.map(row => {
        const hours = row.plan.shift.hours;
        const label = (hours > 0 ? "+" : "") + hours;
        let action;
        if (row.rank !== null) {
          const plan = row.plan;
          action = node("button", "Save " + label, "secondary");
          action.type = "button";
          action.onclick = () => saveGroupPlan(plan);
        } else if (row.status === "incomplete_cpc_windows") {
          action = `Incomplete CPC coverage (${row.complete_windows}/${row.total_windows} windows)`;
        } else {
          action = "Blocked. " + row.blockers.map(item => item.reason || item.run.job + " " + item.reasons.join(", "))
            .join(" · ").replaceAll("_", " ");
          if (row.placement.accounting_pieces_by_status.outside_horizon) {
            action += `. Known outside horizon: ${row.placement.known_outside_horizon_million_su} million SU.`;
          }
          if (row.placement.pieces_with_unknown_measured_service) action += " Some work is unmeasured.";
        }
        return [row.rank, label, row.peak?.msu, row.peak?.window_ends_exclusive_utc.map(stamp).join(", "),
          row.retained_million_su, action];
      }));
  }

  function showScale(report, operation) {
    const status = $("scale-status");
    const expected = {scale: "scaled", move: "moved", shift: "shifted"}[operation];
    if (report.status !== expected) {
      const issues = report.blockers.map(item => item.reason || item.run.job + " " + item.reasons.join(", "));
      status.textContent = "Group " + operation + " blocked. " + issues.join(" · ").replaceAll("_", " ");
      if (operation === "shift" && report.placement.accounting_pieces_by_status.outside_horizon) {
        const {pieces_with_unknown_measured_service, known_outside_horizon_million_su} = report.placement;
        const work = pieces_with_unknown_measured_service ? "some work" : known_outside_horizon_million_su + " million SU";
        status.append(`. The shift would place ${work} outside the planning horizon. No runs shifted.`);
      }
      return;
    }
    const {plan, source} = report;
    const lparPeak = member => report.peaks.find(row =>
      row.scope === "LPAR" && row.cpc === member.cpc && row.name === member.lpar);
    const peaks = [lparPeak(source)];
    let summary;
    if (operation === "move") {
      const {target} = plan.move;
      peaks.push(lparPeak(target));
      for (const cpc of new Set([source.cpc, target.cpc])) {
        peaks.push(report.peaks.find(row => row.scope === "CPC" && row.cpc === cpc));
      }
      summary = `${plan.move.jobs.length} selected · ${report.moved_from_source_million_su} million SU moved from ${source.lpar} to ${target.lpar}`;
    } else if (operation === "shift") {
      const {jobs, hours} = plan.shift;
      summary = `${jobs.length} selected · ${hours > 0 ? "+" : ""}${hours} h UTC · ${report.shifted_within_lpar_million_su} million SU shifted on ${source.lpar}`;
    } else {
      summary = `${plan.scale.jobs.length} selected × ${plan.scale.factor} · ${report.selected_baseline_million_su} → ${report.selected_scenario_million_su} million SU`;
    }
    status.textContent = `${summary} over ${stamp(report.start_utc)} to ${stamp(report.end_exclusive_utc)} UTC (exclusive).`;
    if (operation === "shift") {
      const cpc = report.peaks.find(row => row.scope === "CPC" && row.cpc === source.cpc);
      status.append(cpc?.baseline_peak && cpc.scenario_peak ?
        ` CPC four-hour GP peak: ${cpc.baseline_peak.msu} → ${cpc.scenario_peak.msu} MSU/h.` :
        " CPC four-hour GP peak unavailable.");
    }
    setupGroupWindows(report, operation);
    if (peaks.some(peak => !peak?.baseline_peak || !peak.scenario_peak)) {
      status.append(" Four-hour GP peak unavailable. Check capture coverage.");
      return;
    }
    if (plan[operation].product_membership === "fixed") {
      const products = report.peaks.filter(row => row.scope === "Product" &&
        (row.cpc === source.cpc || row.cpc === plan.move?.target.cpc));
      peaks.push(...products);
      status.append(" Product membership held fixed at each window end. No charges estimated.");
      if (!products.length) status.append(" No product evidence available.");
    }
    table($("scale-result"), ["Four-hour captured GP peak", "MSU/h", "UTC ends (exclusive)"],
      peaks.flatMap(peak => {
        const label = peak.scope === "Product" ? "Product " + peak.cpc + " / " + peak.name :
          peak.scope === "CPC" ? "CPC " + peak.cpc :
          operation === "move" ? peak.cpc + " / " + peak.name : peak.name;
        return [["Baseline", peak.baseline_peak], ["Scenario", peak.scenario_peak]].map(([phase, value]) =>
          [label + " · " + phase, value?.msu ?? "Unavailable",
            value ? value.window_ends_exclusive_utc.map(stamp).join(", ") || "Inactive" : "Check membership and GP coverage"]);
      }));
    $("scale-save").hidden = false;
    $("scale-save").onclick = () => saveGroupPlan(plan);
  }

  $("group-scale").oninput = event => {
    if (!$("group-windows").contains(event.target)) clearScale();
  };

  let jobButton = null;
  function resetJobs() {
    clearScale();
    $("group-forget").onclick?.();
    $("group-forget").onclick = null;
    $("group-scale").hidden = true;
    $("group-scale").open = false;
    $("group-fixed").checked = false;
    $("group-operation").value = "scale";
    $("group-target").replaceChildren();
    updateGroupOperation();
    $("scale-factor").value = "1";
    $("shift-hours").value = "+1";
    $("rank-hours").value = "";
    $("scale-scope").textContent = "";
    $("scale-runs").replaceChildren();
    $("scale-preview").onclick = null;
    jobButton = null;
    $("jobs-detail").hidden = true;
    for (const id of ["jobs-scope", "jobs-status", "jobs-coverage", "jobs-runs"]) $(id).replaceChildren();
  }

  async function openJobs(button, member, cpc, product, hour, row) {
    closeRemoval();
    resetJobs();
    jobButton = button;
    $("open-wlm").setAttribute("aria-expanded", "false");
    $("wlm-detail").hidden = true;
    $("jobs-detail").hidden = false;
    $("jobs-scope").textContent = product + " · " + cpc + " · " + row.lpar + " · " +
      [row.sysplex, row.policy, row.name].join(" / ") + " · " + stamp(hour) + " site-local endpoint";
    $("jobs-status").textContent = "Reading Job/STC window…";
    focusSection("jobs-title");
    const data = await D.workloadJobs(state.archive, member, cpc, product, hour, row).catch(() => null);
    if (jobButton !== button) return;
    if (!data) {
      $("jobs-status").textContent = "Matching Job/STC evidence unavailable for this selection.";
      return;
    }
    $("jobs-scope").append(" · " + stamp(data.start) + " to " + stamp(data.end) + " (exclusive)");
    $("jobs-status").textContent = !data.mapped ?
      "No workload map supplied. Add the Job/STC runs to WLM workload map in Configuration to identify runs." :
      data.jobs.length ? "Matched runs use the supplied map and corroborating writer evidence." :
      "No confirmed runs for this workload on this LPAR.";
    table($("jobs-coverage"), ["Local hour", "Selected CPT", "Selected CPS", "Unresolved CPT", "Unresolved CPS", "WLM evidence"],
      data.coverage.map(item => [stamp(item.hour_local), item.selected.cpt_seconds, item.selected.cps_seconds,
        item.unresolved.cpt_seconds, item.unresolved.cps_seconds, data.statuses[item.wlm_status]]));
    if (data.mapped) setupScale(data.candidates);
    if (data.jobs.length) {
      table($("jobs-runs"), ["Job/STC", "Local hour", "CPT", "CPS", "JES ID", "Reader start (local)", "SID"],
        data.jobs.flatMap(job => job.matched_hours.map(item => [job.job, stamp(item.hour_local), item.cpt_seconds,
          item.cps_seconds, job.jes_id || "—", job.reader_start_local.replace("T", " "), job.sid])));
    }
  }

  let removalRun = null;
  function closeRemoval() {
    if (removalRun === runId && worker) $("cancel-run").click();
    removalRun = null;
    $("removal-result").hidden = true;
    $("removal-frame").removeAttribute("srcdoc");
    delete $("removal-frame").dataset.report;
  }
  $("removal-back").onclick = () => { closeRemoval(); focusSection("wlm-title"); };

  function previewRemoval(cpc, row) {
    if (worker && removalRun !== runId) return;
    closeRemoval();
    const {lpar, sysplex, policy, name: workload, utc} = row;
    const source = {cpc, lpar, sysplex, policy, workload};
    const plan = {schema: "workbench-wlm-workload-removal-v1", removal: {source, effective_hour_utc: utc}};
    const {files, format, direct, intake, supplied: {model, mapping, activity}} = state.source;
    const supplied = {model, mapping};
    if (activity) supplied.activity = activity;
    const original = state.archive;
    const id = removalRun = initializeRun(`Recomputing captured GP without ${workload} on ${lpar} from ${stamp(utc)} UTC…`);
    prepareAnalysis(id, {name: state.name, files, format, direct, intake, supplied, options: {}},
      {wlm_workload_removal: new TextEncoder().encode(JSON.stringify(plan))}, async ({archive, pages}) => {
        const current = () => removalRun === id && runId === id;
        const file = "wlm-workload-removal-input.json", page = "wlm-workload-removal.html";
        const [baseline, preview] = await Promise.all([
          D.archiveJson(original, ["input-digests.json"]), D.archiveJson(archive, [file])
        ]);
        if (!current()) return;
        const replay = preview[file], digests = baseline["input-digests.json"];
        if (!pages[page] || replay?.removal.effective_hour_utc !== utc ||
            Object.keys(source).some(key => source[key] !== replay.removal.source[key]) ||
            ["model_sha256", "map_sha256", "logical_rdw_sha256"].some(key => !digests[key] || replay.binding[key] !== digests[key])) {
          throw new Error("Removal preview does not match the original selection. Analyze the files again.");
        }
        await previewReport($("removal-frame"), page, pages[page], current);
        if (!current()) return;
        $("removal-result").hidden = false;
        if (active === "overview") focusSection("removal-back");
      });
  }

  function resetWlm() {
    closeRemoval();
    $("removal-enable").checked = false;
    $("removal-enable").onchange = null;
    $("removal-note").textContent = "";
    resetJobs();
    $("wlm-detail").hidden = $("open-wlm").hidden = $("wlm-note").hidden = true;
    $("open-wlm").setAttribute("aria-expanded", "false");
    for (const id of ["wlm-table", "wlm-note", "wlm-scope", "jobs-note"]) $(id).replaceChildren();
  }

  function prepareWlm(point, available) {
    if (state.saved || currentProduct === null || point.value === null || !available.length) return;
    const note = $("wlm-note");
    if (!state.rollup) {
      note.textContent = "For WLM activity, rerun Analyze SMF files with Include WLM workloads and matching SMF 70-1 and 72-3 service records.";
      note.hidden = false;
      return;
    }
    const cpc = $("cpc").value;
    const rows = D.workloadRows(state.rollup, cpc, point.hour, available.map(row => row.name));
    if (rows.some(row => row.reason)) {
      note.textContent = [...new Set(rows.filter(row => row.reason).map(row => `${row.lpar}: ${row.reason}.`))].join(" ") +
        " Check SMF 70-1 and 72-3 service intervals, writer mapping and planning_bounds_utc for this hour.";
      note.hidden = false;
    }
    if (!rows.some(row => row.seconds != null)) return;
    $("wlm-scope").textContent = `${currentProduct} · ${cpc} · ${stamp(point.hour)} site-local hour`;
    const product = currentProduct;
    const member = state.jobWindows?.find(entry => entry.cpc === cpc && entry.product === product)
      ?.interval_windows.find(item => item.hour === point.hour)?.json;
    $("jobs-note").textContent = member ? "Select a workload to inspect its four-hour Job/STC window." :
      state.jobWindows ? "Job/STC window not prepared. Rerun with " + point.hour + " in Additional Job/STC hours." :
      "For run details, also enable Include Job/STC peak windows in Configuration.";
    function workload(row) {
      if (!member || row.seconds == null) return row.name;
      const button = node("button", row.name, "link-button");
      button.type = "button";
      button.setAttribute("aria-label", [row.name, row.lpar, row.sysplex, row.policy, "Job/STC runs"].join(" · "));
      button.onclick = () => openJobs(button, member, cpc, product, point.hour, row);
      return button;
    }
    const enabled = $("removal-enable");
    $("removal-option").hidden = !state.source?.supplied.mapping;
    function drawRows() {
      closeRemoval();
      $("removal-note").textContent = $("removal-option").hidden ? "Supply a SID map to preview workload removal." :
        enabled.checked ? "Preview one measured workload on its LPAR from the displayed UTC hour onward. This reruns the original files locally and leaves the report ZIP unchanged." : "";
      const headers = ["LPAR", "Workload", "GP seconds", "UTC hour", "Sysplex", "Policy", "Evidence"];
      if (enabled.checked) headers.splice(3, 0, "Scenario");
      table($("wlm-table"), headers, rows.map(row => {
        const cells = [row.lpar, workload(row), row.seconds, stamp(row.utc), row.sysplex, row.policy, row.reason || "Measured"];
        if (enabled.checked) {
          const button = node("button", "Preview removal", "link-button");
          button.type = "button";
          button.setAttribute("aria-label", ["Preview removal", row.name, row.lpar, row.sysplex, row.policy].join(" · "));
          button.onclick = () => previewRemoval(cpc, row);
          cells.splice(3, 0, row.seconds == null ? null : button);
        }
        return cells;
      }));
    }
    enabled.onchange = drawRows;
    drawRows();
    $("open-wlm").hidden = false;
  }

  // Compare eligible members of two exact report peaks, independent of chart sampling.
  function setTiedComparison(others) {
    const picker = $("tied-hour"), summary = $("tied-summary"), grid = $("tied-table");
    $("tied-lpars").hidden = !others.length;
    $("tied-reference").textContent = "";
    summary.textContent = "";
    grid.replaceChildren();
    picker.replaceChildren();
    picker.onchange = null;
    if (!others.length) return;
    const reference = points.find(point => point.hour === selectedHour);
    $("tied-reference").textContent = `${selectedMonth().usage} usage · ${$("cpc").value} · ${currentProduct} · Selected ${stamp(selectedHour)} (site local) · ${num(reference.value)} MSU`;
    field("tied-hour", [["", "Choose a second hour"], ...others.map(time => [time, stamp(time)])]);
    picker.onchange = () => {
      const compared = points.find(point => point.hour === picker.value);
      grid.replaceChildren();
      summary.textContent = "";
      if (!compared) return;
      const members = point => new Map(point.contributors.map(row => [row.name, row.value]));
      const before = members(reference), after = members(compared);
      const names = [...new Set([...before.keys(), ...after.keys()])].sort();
      const shared = before.size + after.size - names.length;
      summary.textContent = `Compared ${stamp(compared.hour)} · ${num(compared.value)} MSU · ${before.size - shared} left · ${after.size - shared} entered · ${shared} shared. Change is compared minus selected, only for LPARs measured in both eligible sets. A dash means unavailable.`;
      const rows = names.map(name => {
        const a = before.get(name), b = after.get(name);
        const status = !before.has(name) ? "Entered" : !after.has(name) ? "Left" : "Shared";
        return [name, status, num(a), num(b), a == null || b == null ? null : num(b - a)];
      });
      table(grid, ["LPAR", "Eligibility", "Selected MSU", "Compared MSU", "Change (MSU)"], rows,
        "Neither peak has eligible LPARs.");
    };
  }

  function renderChange(point, lpar, prefix, hoursBack) {
    const summary = $(prefix + "-summary"), grid = $(prefix + "-table");
    grid.replaceChildren();
    if (!point) { summary.textContent = "No hour selected."; return; }
    const result = D.hourChange(points, point, lpar, hoursBack);
    const scope = scopeLabel($("cpc").value, currentProduct, lpar);
    const first = stamp(result.prior), last = stamp(point.hour);
    summary.textContent = scope + " · " + (result.reason ?
      `${first} → ${last} · No comparison. ${result.reason}.` :
      `${first} · ${result.before} MSU → ${last} · ${result.after} MSU · Change ${result.change} MSU`);
    if (!result.reason) table(grid, ["LPAR", first + " (MSU)", last + " (MSU)", "Change (MSU)"],
      result.rows, "No eligible LPARs in either hour.");
  }

  function renderContributors() {
    resetWlm();
    $("lpar-products").replaceChildren();
    const root = $("contributors"), point = points.find(item => item.hour === selectedHour), lpar = $("lpar").value;
    root.replaceChildren();
    renderChange(point, lpar, "change", 1);
    renderChange(point, lpar, "day-change", 24);
    $("contributor-time").textContent = point ? `${stamp(point.hour)} · site-local hour · ${$("cpc").value} · ${currentProduct ?? "Whole CPC"}${lpar ? ` · ${lpar}` : ""}` : "No observed hour selected";
    if (point && point.value !== null) $("contributor-time").textContent += ` · ${num(point.value)} MSU`;
    $("contributor-note").textContent = "The partition values are from the same hour. Individual LPAR peaks are never added across different hours.";
    if (point?.withheld.length) $("contributor-note").textContent = `EXCLUDE89 withheld active LPARs ${point.withheldReadings.join(", ")}.${point.rawProduct !== null ? ` The raw product at this hour was ${num(point.rawProduct)} MSU.` : ""}`;
    if (!point) return;
    if (["Excluded by model", "Unresolved product activity"].includes(point.status) || (point.value === null && !point.contributors.length)) {
      root.append(node("p", point.status, "caption"));
      return;
    }
    const rows = lpar ? point.contributors.filter(item => item.name === lpar) : point.contributors;
    const available = rows.filter(row => row.value !== null);
    prepareWlm(point, available);
    if (!rows.length) { root.append(node("p", point.status, "caption")); }
    else {
      const list = node("div", null, "bar-list");
      const max = available.reduce((value, row) => Math.max(value, row.value), 0);
      for (const row of rows) {
        const item = node("div", null, "bar-item"), labels = node("div"), track = node("div", null, "bar-track"), bar = node("i");
        const link = node("button", null, "product-name");
        link.type = "button";
        link.append(node("span", row.name));
        link.setAttribute("aria-label", `Products for ${row.name}`);
        link.onclick = () => showLparProducts(row.name);
        labels.append(link, node("strong", row.value === null ? "Missing" : `${num(row.value)} MSU`));
        bar.style.width = row.value !== null && max ? `${row.value / max * 100}%` : "0";
        track.setAttribute("aria-hidden", "true"); track.append(bar); item.append(labels, track); list.append(item);
      }
      root.append(list);
    }
    if (point.value !== null) {
      const total = node("div", null, "breakdown-total");
      total.append(node("span", available.length > 1 ? `${num(point.value)} = ${available.map(row => num(row.value)).join(" + ")} MSU` : `${num(point.value)} MSU`), node("small", "Observed value in this scope"));
      root.append(total);
    }
  }

  function renderReadiness(q) {
    const rows = [
      ["70-1", "Capacity", q.capacity, "intervals", "Supply RMF 70-1 from every partition for the same whole local hours. Check writer identities below."],
      ["89-1", "Products", q.registeredEntries, "registrations", "Include SMF 89-1 for each recording system and hour. Empty records alone cannot establish product use."],
      ["72-3", "WLM", q.workload, "WLM rows", "For workload reports, add matching RMF 72-3 service records and verify UTC bounds."],
      ["30-2", "Jobs", q.decodedJobs["30-2"], "job intervals", "For job and started task analysis, include SMF 30-2 interval records overlapping the peak window."],
      ["30-3", "Jobs", q.decodedJobs["30-3"], "job intervals", "Include SMF 30-3 final intervals for jobs ending in the window. A missing final interval does not establish zero CPU."]
    ];
    $("readiness").hidden = false;
    $("capture-readiness").replaceChildren(...rows.map(([key, title, decoded, units, remedy]) => {
      const count = q.inventory[key] || 0;
      const type = key.split("-")[0], errors = q.errorTypes[type] || 0;
      const status = !count ? "Missing" : !decoded ? "No rows" : errors ? "Check errors" : "Decoded";
      const details = node("details"), summary = node("summary");
      details.dataset.record = key;
      summary.append(node("strong", key + " · " + title), node("span", num(count) + " records"),
        node("span", num(decoded) + " " + units), node("strong", status, decoded && !errors ? "observed" : "review"));
      const warning = errors ? `Type ${type} has ${num(errors)} decoder error(s). Check framing and record layout. ` : "";
      details.append(summary, node("p", warning + remedy, "caption"));
      return details;
    }));
  }

  function resetProposal() {
    proposalChoices = new Map();
    $("site-model-proposal").hidden = $("readiness").hidden = true;
    $("review-proposal").hidden = true;
    for (const field of ["proposal-confirm", "proposal-attest", "proposal-utc"]) $(field).checked = false;
    $("proposal-advanced").disabled = $("proposal-save").disabled = $("proposal-run").disabled = true;
    $("proposal-select-all").onclick = $("proposal-select-none").onclick = null;
    for (const id of ["proposal-roster", "proposal-systems", "proposal-products", "proposal-issues", "proposal-window", "proposal-89-gap",
                      "proposal-count", "proposal-status", "proposal-summary", "capture-readiness"]) $(id).replaceChildren();
  }

  function approvedModel() {
    if ($("site-model-proposal").hidden || inputsChanged(state.selection)) {
      throw new Error("Inputs changed. Restore the original inputs or analyze again before applying this model.");
    }
    return SiteModelProposal.approve((state.quick || state.guided).proposal, proposalChoices, {
      confirmed: $("proposal-confirm").checked, attested: $("proposal-attest").checked, useUtc: $("proposal-utc").checked
    });
  }

  function updateProposal() {
    if ($("site-model-proposal").hidden) return;
    const proposal = (state.quick || state.guided).proposal;
    $("proposal-attest").disabled = !proposalChoices.size || Boolean(proposal.unidentifiedRegistrations);
    if ($("proposal-attest").disabled) $("proposal-attest").checked = false;
    $("proposal-count").textContent = proposalChoices.size ? num(proposalChoices.size) + " selected" : "Capacity only";
    $("proposal-select-none").disabled = !proposalChoices.size;
    let issue = "";
    try { approvedModel(); } catch (error) { issue = error.message; }
    $("proposal-status").textContent = proposal.issues.length ? "Resolve the capacity issues above before running." : issue;
    $("proposal-advanced").disabled = $("proposal-save").disabled = $("proposal-run").disabled = analysisBusy || Boolean(issue);
  }

  function runProposal(advanced) {
    if (analysisBusy) return;
    try {
      const model = new File([JSON.stringify(approvedModel())], "site-model.json", {type: "application/json"});
      const {name, selection, inputs} = state;
      const mapping = selection.values.get($("analysis-form").elements.mapping);
      if (model.size + (mapping?.size || 0) > 32 * 1024 * 1024) throw new Error("The model and SID map exceed 32 MiB.");
      if (advanced) {
        const input = $("analysis-form").elements.model;
        try {
          setInputFiles(input, [model]);
          if (!input.files.length) throw new Error();
        } catch {
          $("proposal-status").textContent = "This browser cannot prefill a file. Download the site model JSON and select it in Configuration.";
          return;
        }
        generatedModels.add(input.files[0]);
        changedCaptureInput({target: input});
        visit("configuration");
        input.closest("details").open = $("pricing-details").open = true;
        $("pricing-details").querySelector("summary").focus();
        message("Your approved site model is selected. Choose optional settings and run " + $("run-analysis").textContent + ". Changing the capture, framing or SID map clears this model.");
        return;
      }
      const source = {name, intake: native ? intake() : undefined, files: selection.files, format: selection.values.get($("framing")), direct: false,
        supplied: mapping ? {model, mapping} : {model}, options: {}};
      const guided = {proposal: (state.quick || state.guided).proposal, choices: new Map(proposalChoices)};
      if (native) studio.cancelActivation();
      const id = ++runId;
      setBusy(true);
      message("Reading the reviewed capture and applying your model…");
      prepareAnalysis(id, source, {}, null, {name, selection, guided, inputs: {...inputs, model: model.name}});
    } catch (error) {
      $("proposal-status").textContent = error.message;
    }
  }

  function renderProposal(proposal) {
    $("site-model-proposal").hidden = false;
    $("review-proposal").hidden = false;
    const bound = proposal.writers.filter(row => row.cpc && row.lpar);
    const cpcs = new Set(bound.map(row => row.cpc));
    const lpars = new Set(bound.map(row => JSON.stringify([row.cpc, row.lpar])));
    const eligible = proposal.issues.length ? 0 : proposal.candidates.filter(row => !row.status).length;
    $("proposal-summary").replaceChildren(
      stat("CPCs", num(cpcs.size), "Distinct site machines"),
      stat("LPARs", num(lpars.size), num(proposal.writers.length) + " observed writers"),
      stat("Products", num(eligible), "Eligible of " + num(proposal.candidates.length) + " registered IDs"),
      stat("Local hours", num(proposal.modeledHours), "Observed span, including gaps"));
    if (proposal.daily) daily.show(proposal.daily, "daily-review");
    $("proposal-remedy").hidden = !proposal.issues.length;
    const span = proposal.start && proposal.end ? `${stamp(proposal.start)} to ${stamp(proposal.end)} exclusive, site local` : "Local bounds unresolved";
    const interval = proposal.interval ? `${proposal.interval}-minute intervals` : "Interval unresolved";
    const utc = proposal.utcBounds ? `Recorded UTC bounds ${proposal.utcBounds.start} to ${proposal.utcBounds.end} exclusive` : "No single verified UTC window";
    const offsets = proposal.offsetsMinutes.length ? `RMF offset(s) in minutes ${proposal.offsetsMinutes.map(num).join(", ")}` : "RMF offset unavailable";
    const unbound = proposal.intervalsWithoutClock ? ` · ${num(proposal.intervalsWithoutClock)} interval(s) without recorded clock` : "";
    $("proposal-window").textContent = `${span} · ${interval} · ${utc} · ${offsets}${unbound}.`;
    $("proposal-issues").hidden = !proposal.issues.length;
    $("proposal-issues").replaceChildren(...proposal.issues.map(issue => node("li", issue)));
    $("proposal-map").hidden = !proposal.usesMapping;
    $("proposal-utc-choice").hidden = !proposal.utcBounds;
    $("proposal-utc").disabled = !proposal.utcBounds;
    $("proposal-confirm").disabled = Boolean(proposal.issues.length);
    table($("proposal-roster"), ["Site CPC", "Site LPAR", "SID", "RMF system", "Native CPC / LPAR", "Binding", "First interval", "End exclusive", "Unique starts / expected", "Missing starts"],
      proposal.writers.map(row => [row.cpc, row.lpar, row.sid, row.rmfSystem || null, [row.nativeCpc, row.nativeLpar].filter(Boolean).join(" / ") || null,
        row.source, stamp(row.start), stamp(row.end), `${num(row.intervals)} / ${num(row.expected)}`, num(row.missing)]), "No RMF 70-1 writers were decoded.");
    $("proposal-attest-note").hidden = !proposal.unidentifiedRegistrations;
    const gaps = proposal.missingRegistrationCoverage;
    $("proposal-coverage").open = Boolean(gaps.length);
    $("proposal-89-gap").hidden = !gaps.length;
    $("proposal-89-gap").textContent = proposal.modeledHours === null && gaps.length
      ? "Resolve the RMF window before checking SMF 89 coverage for " + gaps.join(", ") + "."
      : gaps.length ? `Full SMF 89 recording coverage is unavailable for ${gaps.join(", ")}. Supply matching 89-1 for the missing hours or check the writer mapping. Attestation leaves those gaps unresolved.`
      : "";
    table($("proposal-systems"), ["Recording SID", "Recording system", "Site CPC", "Site LPAR", "Binding status", "Full recording hours / modeled hours"],
      proposal.registrationWriters.map(row => [row.sid, row.system, row.cpc, row.lpar, row.status,
        row.fullHours === null ? null : `${row.fullHours} / ${proposal.modeledHours ?? "unresolved"}`]), "No SMF 89-1 recording systems were decoded.");
    const controls = [];
    const rows = proposal.candidates.map(candidate => {
      const description = `${candidate.owner || "Unknown owner"} / ${candidate.productId || "Unknown ID"}`;
      const select = node("input"), name = node("input");
      select.type = "checkbox";
      select.dataset.proposalProduct = candidate.key;
      select.setAttribute("aria-label", `Include ${description}`);
      select.disabled = Boolean(candidate.status || proposal.issues.length);
      name.type = "text";
      name.dataset.proposalName = candidate.key;
      name.setAttribute("aria-label", `Model name for ${description}`);
      name.value = proposalChoices.get(candidate.key) ?? candidate.suggestedName;
      select.checked = proposalChoices.has(candidate.key);
      name.disabled = !select.checked;
      const include = checked => {
        select.checked = checked;
        name.disabled = !select.checked;
        if (select.checked) proposalChoices.set(candidate.key, name.value.trim());
        else proposalChoices.delete(candidate.key);
      };
      if (!select.disabled) controls.push(include);
      select.onchange = () => { include(select.checked); updateProposal(); };
      name.oninput = () => { include(select.checked); updateProposal(); };
      return [select, candidate.owner, candidate.productId, candidate.names.join(", ") || null,
        candidate.writers.join(", ") || null, candidate.flags.join(", "), candidate.status || (proposal.issues.length ? "Resolve capacity first" : "Available to select"), name];
    });
    // The table paginates. Include eligible rows on every page.
    $("proposal-select-all").disabled = !controls.length;
    for (const [id, checked] of [["proposal-select-all", true], ["proposal-select-none", false]]) {
      $(id).onclick = () => {
        controls.forEach(include => include(checked));
        updateProposal();
      };
    }
    table($("proposal-products"), ["Include", "Owner", "Product ID", "Recorded names", "Recording SID / system", "Flags", "Evidence", "Local model name"],
      rows, "No registered product entries were decoded. You can save a capacity-only model when the roster and bounds are supported.");
    updateProposal();
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const anchor = node("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function setupJcl() {
    const source = $("jcl-source"), output = $("jcl-output"), profile = $("jcl-profile");
    const preview = $("jcl-preview"), download = $("jcl-download");

    function readDsn(field) {
      // Check ASCII before case conversion. Textareas preserve pasted line breaks for rejection.
      const value = field.value;
      const valid = value.length <= 44 && !/^NULLFILE$/i.test(value) &&
        value.split(".").every(part => /^[A-Za-z@#$][A-Za-z0-9@#$-]{0,7}$/.test(part));
      field.setAttribute("aria-invalid", String(Boolean(value) && !valid));
      return valid ? value.toUpperCase() : "";
    }

    function update() {
      const job = own(studioJcl, profile.value);
      const full = profile.value === "full";
      const types = full ? "30, 70, 72 and 89" : "70 and 89";
      $("jcl-types").textContent = "Types " + types + " · All subtypes, systems and dates in the dump.";
      $("jcl-subtypes").textContent = "70-1 for capacity and 89-1 for products" +
        (full ? ", plus 72-3 for WLM and 30-2 and 30-3 for jobs and STCs" : "");
      const input = readDsn(source), target = readDsn(output);
      let error = "";
      if (!job) error = "Choose an analysis.";
      else if (source.value && !input) error = "Invalid source DSN. Check the naming rules.";
      else if (output.value && !target) error = "Invalid output DSN. Check the naming rules.";
      else if (!input || !target) error = "Enter both data set names to preview the job.";
      else if (input === target) {
        output.setAttribute("aria-invalid", "true");
        error = "Choose a new output DSN different from the source.";
      }
      $("jcl-status").textContent = error || job.name;
      download.disabled = preview.hidden = Boolean(error);
      preview.textContent = error ? "" : job.before + input + job.middle + target + job.after;
      return error ? null : job.name;
    }

    function reset() {
      source.value = output.value = "";
      profile.value = "base";
      update();
    }
    source.oninput = output.oninput = profile.onchange = update;
    $("jcl-reset").onclick = reset;
    download.onclick = () => {
      const name = update();
      if (name) downloadBlob(new Blob([preview.textContent], {type: "text/plain"}), name);
    };
    reset();
    return reset;
  }
  const resetJcl = setupJcl();

  function downloadProposal() {
    try {
      if ($("site-model-proposal").hidden) return;
      const model = approvedModel();
      const body = JSON.stringify(model, null, 2) + "\n";
      downloadBlob(new Blob([body], {type: "application/json"}), "site-model.json");
      $("proposal-status").textContent = "Site model downloaded. Select it under Framing and site inputs to replay.";
    } catch (error) {
      $("proposal-status").textContent = error.message;
    }
  }

  function renderQuick() {
    const q = state.quick;
    $("registration-note").textContent = q.registrations.length ?
      "Counts are decoded registration entries across this capture. They are not measured MSU, billable usage or charges. Use matching capacity data and a site model for usage." :
      !q.inventory["89-1"] ? "No SMF 89-1 records were found. Include SMF 89-1 from the relevant systems, then rerun with your site model for usage." :
      q.emptyRegistrationRecords ? "No registered product entries were decoded. Empty SMF 89-1 intervals do not establish usage. Check the capture coverage before running a site model." :
      "SMF 89-1 records were found but no registration entries could be decoded. Check the capture and record framing before running a site model.";
    $("registration-alternative").hidden = Boolean(q.registrations.length);
    if (q.registrations.length) table($("registration-table"), ["Registered product", "Owner", "Product ID", "Registration entries", "Recording SIDs"],
      q.registrations.map(row => [row.name || "—", row.owner || "—", row.productId || "—", num(row.count), row.sids.join(", ") || "—"]));
    const root = $("quick-inventory"); root.replaceChildren();
    const stats = node("div", null, "stats");
    stats.append(stat("SMF records", num(q.records), native ? "Normalized RDW" : q.formats.map(item => item.toUpperCase()).join(" · "), true), stat("WLM rows", num(q.workload), "Decoded RMF 72-3"), stat("Registration entries", num(q.registeredEntries), "Decoded SMF 89-1"), stat("Job intervals", num(q.jobs), "Decoded SMF 30-2/3"));
    root.append(stats);
    const wrap = node("div"); root.append(wrap);
    table(wrap, ["Record type", "Records"], Object.entries(q.inventory).sort((a, b) => a[0].localeCompare(b[0], undefined, {numeric: true})), "No SMF records found.");
    field("quick-series", q.series.map((series, i) => [String(i), `${series.cpc || "Unmapped CPC"} / ${series.lpar || "Unmapped LPAR"}${series.sid ? ` · ${series.sid}` : ""}`]));
    $("quick-note").textContent = `${num(q.errorCount)} record decoder error(s) · ${num(q.skipped)} equivalent ZIP companion stream(s) skipped.`;
    renderQuickChart();
    renderReadiness(q);
    renderProposal(q.proposal);
  }
  function renderQuickChart() {
    const series = state?.quick.series[Number($("quick-series").value)];
    drawLine($("quick-chart"), series?.points || [], {label: "Recorded LAC capacity samples in MSU"});
  }

  function contractChart(months, currency) {
    const root = $("cost-chart"); root.replaceChildren();
    if (!months.length) return;
    let lower = 0, upper = 0;
    for (const row of months) for (const input of [row.budget, row.charge]) {
      const value = D.valueOf(input);
      if (value !== null) { lower = Math.min(lower, value); upper = Math.max(upper, value); }
    }
    const span = upper - lower || 1;
    const scale = amount => upper === 0 && lower === 0 ? 100 : (upper - amount) * 100 / span;
    const baseline = scale(0);
    const chart = node("div", null, "cost-bars"), legend = node("div", null, "cost-key");
    legend.append(node("span", "Budget (left)"), node("b", "Actual charge (right)"), node("span", "Supplied projection (right, lighter)"), node("span", "Hatched = unavailable"));
    for (const row of months) {
      const caption = `${row.month} · budget ${money(row.budget, currency)} · ${row.status === "unknown" ? "charge unavailable" : `${row.status} ${money(row.charge, currency)}`}`;
      const button = node("button"), bars = node("span", null, "cost-columns"), label = node("span", row.month, "cost-month-label");
      button.type = "button"; button.dataset.month = row.month; button.title = caption; button.setAttribute("aria-label", caption);
      button.setAttribute("aria-pressed", String(row.month === billingMonth));
      bars.setAttribute("aria-hidden", "true");
      const base = node("b"); base.style.top = `${Math.min(baseline, 99)}%`; bars.append(base);
      for (const [input, role] of [[row.budget, "budget-bar"], [row.charge, row.status === "projected" ? "projection" : "actual"]]) {
        const value = D.valueOf(input), bar = node("i", null, role);
        if (value === null) bar.classList.add("missing");
        else if (value < 0) bar.classList.add("negative");
        bar.style.top = `calc(${value === null ? Math.max(0, baseline - 10) : Math.min(baseline, scale(value))}% - ${value === 0 ? 2 : 0}px)`;
        bar.style.height = value === null ? "8px" : `max(2px, ${Math.abs(scale(value) - baseline)}%)`;
        bars.append(bar);
      }
      button.append(bars, label);
      button.addEventListener("click", () => {
        billingMonth = row.month;
        renderCosts();
        [...root.querySelectorAll("button")].find(item => item.dataset.month === billingMonth)?.focus();
      });
      chart.append(button);
    }
    root.append(legend, chart);
  }
  function renderCosts() {
    const contract = state?.contract, months = contract?.months || [], modelMonth = selectedMonth(), cpc = $("cpc").value;
    if (!months.some(item => item.month === billingMonth)) billingMonth = months[0]?.month ?? null;
    field("billing-month", months.map(item => [item.month, item.month]), billingMonth);
    const chosen = months.find(item => item.month === billingMonth);
    const currency = contract?.currency, inputs = state?.inputs || {};
    const source = contract ? `${inputs.budget} · ${inputs.contract_config}` : "No visible billing inputs for this run";
    $("cost-stats").replaceChildren(
      stat("Billing month", chosen?.month || "—", "Independent of the usage-month filter"),
      stat("Contract charge", chosen ? money(chosen.charge, currency) : "—", chosen?.status === "actual" ? "Supplied actual" : chosen?.status === "projected" ? "Supplied projection" : "Unavailable · not zero", true),
      stat("Budget", chosen ? money(chosen.budget, currency) : "—", chosen ? "Contract / billing CSV" : "No budget value shown"),
      stat("Charge source", state?.demo ? "Synthetic" : contract ? "Supplied" : "Unavailable", state?.demo ? "Demonstration only" : contract ? "User-provided billing evidence" : "Enable amounts and provide evidence")
    );
    $("contract-note").textContent = contract ? `Source files · ${source}. Billing months and currency come from the supplied contract inputs.` :
      state?.report?.prices ? "No billing evidence was included. Provide both a contract JSON and budget/charges CSV." : "Amounts are not enabled for this run. Add the billing inputs and enable cost amounts if appropriate.";
    contractChart(months, currency);
    table($("contract-table"), ["Billing month", "Budget", "Actual", "Supplied projection", "Charge status", "Variance"],
      chosen ? [[chosen.month, money(chosen.budget, currency), money(chosen.actual_charge, currency), money(chosen.projected_charge, currency), chosen.status === "unknown" ? "Unavailable" : chosen.status === "actual" ? "Actual" : "Supplied projection", money(chosen.variance, currency)]] : [], "No contract rows to display.");
    $("back-to-products").hidden = !modelMonth;
    $("product-cost-note").textContent = modelMonth ? `${titleMonth(modelMonth.usage)} · ${cpc} · selected in Analysis results. Monthly estimates use explicit site model tariffs${modelMonth.cost_table ? ` (${modelMonth.cost_table})` : ""}. They are not billed amounts.${inputs.model ? ` Site model file ${inputs.model}.` : ""}` : "A modeled usage run is required. Amounts do not come from SMF alone.";
    const productRows = (modelMonth?.rows || []).filter(row => row.cpc === cpc && row.product !== null);
    const pricingStatus = row => {
      if (!state.report.prices) return "Amounts hidden";
      if (row.charge !== undefined && row.charge !== null) return "Modeled estimate";
      if (row.tariff_status) return row.tariff_status;
      if (row.mvm_version) return "Withheld for modeled MVM";
      if (row.observed + (row.excluded || 0) !== row.expected) return "Incomplete usage evidence";
      return "No applicable price supplied";
    };
    table($("product-cost-table"), ["Product", "Observed usage peak", "Monthly estimate", "Amount status"], productRows.map(row => [row.product,
      row.levels.length ? `${num(row.levels[0][0])} MSU` : "—", state.report.prices ? money(row.charge, modelMonth.currency) : "—", pricingStatus(row)]), "No modeled products are available in this scope.");
    renderItemizedCosts();
  }
  function renderItemizedCosts() {
    const detail = state?.itemized, months = detail?.months || [];
    const chosen = months.find(item => item.billing_month === billingMonth);
    $("products-billing-picker").hidden = !months.length;
    field("billing-month-products", months.map(row => [row.billing_month, row.billing_month]), billingMonth);
    $("itemized-cost-note").textContent = detail ? `${state.demo ? "Synthetic billing example. " : ""}Contract ${detail.solution} · ${detail.currency} · source file ${state.inputs.contract_product_costs}. Billing products may differ from the products in the site model. These charges and projections are independent of the Analysis results usage month and CPC.` :
      "No visible product billing details for this run. Provide the product charge evidence CSV along with the contract and billing CSV, and enable cost amounts.";
    const labels = {reported: "Reported", reported_zero: "Reported zero", reported_credit: "Reported credit", unknown_amount: "Unknown amount", not_itemized: "Not itemized"};
    table($("itemized-cost-table"), ["Billing product", "Source", "Amount", "Evidence"], (chosen?.products || []).map(row => [row.product,
      row.charge_source === "actual" ? "Supplied actual" : row.charge_source === "projected" ? "Supplied projection" : "—", money(row.amount, detail.currency), labels[row.status]]), "No billing product rows for this selection.");
    const controlStatus = {reconciled: "Submitted amounts match control", partial: "Partially itemized", over_itemized: "Known subtotal exceeds control",
      missing_control: "Billing control unavailable", missing_itemization: "No product detail submitted", unknown_components: "Some submitted amounts are unknown"};
    $("itemized-control-note").textContent = chosen ? `${controlStatus[chosen.reconciliation_status]}. Billing control ${money(chosen.control_total, detail.currency)} · Known product subtotal ${money(chosen.known_itemized_total, detail.currency)} · Residual ${money(chosen.unallocated_residual, detail.currency)}.` : "";
  }

  async function openReport() {
    if (!state?.pages || !reportPage || $("report-frame").dataset.report === reportPage) return;
    const current = state, requested = reportPage, frame = $("report-frame");
    try {
      await previewReport(frame, requested, current.pages[requested],
        () => state === current && requested === reportPage && active === "reports");
    } catch (error) {
      message(`${error.message} Download the original report ZIP to review the pages.`, true);
    }
  }
  async function previewReport(frame, page, source, stillCurrent) {
    try {
      reportNav ||= fetch("./report-nav.js", {credentials: "same-origin"}).then(response => {
        if (!response.ok) throw new Error("Report navigation is unavailable.");
        return response.text();
      });
      const script = await reportNav;
      if (!stillCurrent()) return;
      const html = new DOMParser().parseFromString(source, "text/html");
      // Standalone ZIP navigation does not apply inside the one-window preview.
      if (frame === $("suite-frame")) html.querySelector("nav")?.remove();
      const policy = html.createElement("meta");
      policy.httpEquiv = "Content-Security-Policy";
      policy.content = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'";
      html.head.prepend(policy);
      const nav = html.createElement("script"); nav.textContent = script; html.body.append(nav);
      frame.setAttribute("sandbox", "allow-scripts allow-downloads" + (page === "summary.html" ? " allow-modals" : ""));
      frame.dataset.report = page;
      frame.srcdoc = "<!doctype html>" + html.documentElement.outerHTML;
    } catch (error) {
      reportNav = null;
      throw error;
    }
  }
  function releaseReport() {
    if (archiveUrl) URL.revokeObjectURL(archiveUrl);
    archiveUrl = null; reportPage = null; billingMonth = null;
    $("zip-download").removeAttribute("href");
    const frame = $("report-frame"); frame.removeAttribute("srcdoc"); delete frame.dataset.report;
  }
  function setState(next) {
    resetDiagnosis();
    resetScan();
    clearAssumptions();
    releaseReport(); resetProposal(); resetWlm(); resetPeakPair(); state = next;
    updatePendingInputs();
    points = []; selectedHour = currentProduct = null;
    setPeakHours([]);
    $("product-finder").open = false;
    $("product-query").value = "";
    $("product-matches").replaceChildren();
    savedPoints.clear();
    $("saved-points").replaceChildren();
    $("point-status").textContent = "";
    $("save-point").disabled = true;
    $("investigations").open = false;
    $("exclusion-panel").open = false;
    $("exclusion-table").replaceChildren();
    $("exclusion-summary").replaceChildren();
    $("daily-panel").open = false;
    $("daily-table").replaceChildren();
    $("daily-scope").replaceChildren();
    $("hour-gaps").open = false;
    $("gap-summary").replaceChildren();
    $("gap-table").replaceChildren();
    $("single-target").value = "";
    $("single-panel").open = false;
    $("sensitivity-panel").open = false;
    $("sensitivity-target").value = "";
    $("threshold").value = "";
    $("threshold-panel").open = false;
    for (const id of ["month", "cpc", "scope", "lpar", "hour", "sensitivity-first", "sensitivity-last", "quick-series", "billing-month", "billing-month-products", "report-page"]) field(id, []);
    for (const id of ["usage-selection", "stats", "chart-period", "capacity-chart", "chart-note", "change-summary", "change-table", "day-change-summary", "day-change-table", "contributor-time", "contributors", "lpar-products",
      "sensitivity-scope", "sensitivity-comparison", "sensitivity-limits", "sensitivity-selection", "sensitivity-status", "sensitivity-results",
      "single-scope", "single-status", "single-results",
      "threshold-scope", "threshold-status", "threshold-results", "threshold-days", "contributor-note", "hour-precision", "hour-export-status", "hour-table", "quick-inventory", "quick-chart", "quick-note", "cost-stats", "contract-note",
      "cost-chart", "contract-table", "product-cost-note", "product-cost-table", "product-breakdown", "overview-pricing-note",
      "registration-note", "registration-table", "itemized-cost-note", "itemized-cost-table", "itemized-control-note"]) $(id).replaceChildren();
    $("modeled").hidden = !next?.report?.monthly.length;
    $("quick").hidden = !next?.quick;
    $("guided-result").hidden = !next?.guided;
    $("empty-overview").hidden = Boolean(next?.report?.monthly.length || next?.quick);
    $("jump-products").hidden = !$("empty-overview").hidden;
    $("source-name").textContent = next?.name || "No analysis loaded";
    const activityOnly = next?.fromHistory && !next.report.monthly.length;
    $("empty-overview").querySelector("h2").textContent = activityOnly ? "Activity only" : "No analysis loaded";
    $("empty-overview").querySelector("p").textContent = activityOnly ?
      "Open Workloads or Jobs for the recorded activity. No modeled capacity is available." :
      "Open a CLI ZIP or usage-only JSON, analyze an SMF capture or reload the synthetic demo.";
    $("source-detail").textContent = next?.fromHistory ? "Local History" : next?.saved ? "Saved report · " + savedUsageNotice(next, "Usage only") + " · No SMF reprocessing" :
      next?.demo ? "Synthetic fixtures · no customer data" :
      !next ? "Choose your SMF files or reload the synthetic demo." :
      native && next.report ? "Modeled analysis · Local Python on this device" :
      native ? "Quick analysis · Local Python and browser" :
      `${next.report ? "Modeled analysis" : "Quick analysis"} · Your files stay in this tab`;
    $("zip-download").hidden = $("report-card").hidden = !next?.pages;
    $("usage-copy").hidden = !next?.report?.monthly.length;
    $("usage-source").textContent = next?.report ? next.name : "";
    $("empty-reports").hidden = Boolean(next?.pages);
    $("report-status").textContent = next?.saved ? "Saved reports open in Analysis results without previews or a full ZIP download" : "No report ZIP yet";
    $("view-product-costs").hidden = Boolean(next?.saved);
    $("clear-saved").hidden = !next?.saved;
    studio.setReport(next);
    if (next?.report?.monthly.length) setupModeled();
    if (next?.quick) renderQuick();
    if (next?.pages) {
      const pages = Object.keys(next.pages).sort((a, b) => a === "summary.html" ? -1 : b === "summary.html" ? 1 : a.localeCompare(b));
      reportPage = pages[0] ?? null;
      const names = {"summary.html": "Capacity overview and monthly summary", "contract.html": "Contract and consumption", "hourly-msu.html": "Hourly MSU vs R4HA", "planning.html": "Scenario planner"};
      field("report-page", pages.map(value => [value, names[value] || value.replace(/\.html$/, "").replaceAll("-", " ")]));
      archiveUrl = URL.createObjectURL(new Blob([next.archive], {type: "application/zip"}));
      $("zip-download").href = archiveUrl;
    }
    if (active === "costs") renderCosts();
    if (active === "reports") openReport();
    if (active === "overview" && location.hash === "#products") focusProducts();
  }
  function complete(id, next) {
    if (id !== runId) return;
    stopWorker(); setBusy(false); message(""); setState(next);
    if (!next.demo && active === "analyze") visit("overview");
    if (next.guided && active === "overview") window.scrollTo(0, 0);
  }
  function fail(id, error) {
    if (id !== runId) return;
    if (scaleRequest === id) {
      scaleRequest = null;
      $("scale-status").textContent = error?.message || String(error);
    }
    stopWorker(); setBusy(false); message(error?.message || String(error), true);
    if (id === pairRunId) {
      $($("pair-suites").hidden ? "pair-note" : "suite-status").textContent = $("announcement").textContent;
    }
    if (!state) setState(null);
  }
  function stopWorker() { if (worker) { worker.terminate(); worker = null; } }
  function setBusy(busy) {
    analysisBusy = busy;
    $("proposal-fields").disabled = busy;
    $("proposal-edit").disabled = busy || !$("pending-inputs").hidden;
    $("proposal-cancel").hidden = !busy;
    updateProposal();
    resetTrace();
    checkInputSizes();
    for (const id of ["load-demo", "demo-from-form", "usage-download", "hour-download", "scale-preview"]) $(id).disabled = busy;
    $("alias-download").disabled = $("product-download").disabled = busy || currentProduct === null;
    $("cancel-run").hidden = !busy;
    updatePairActions(busy);
  }
  function initializeRun(text) {
    if (native) studio.cancelActivation();
    resetProposal();
    const id = ++runId;
    stopWorker(); setBusy(true); message(text);
    return id;
  }
  function runFull(id, files, parameters, options, next, onComplete) {
    if (id !== runId) return;
    stopWorker();
    try { worker = analysisWorker(); }
    catch (error) { fail(id, error); return; }
    const trackProgress = Boolean(next.source && !onComplete);
    const normalized = !next.source?.direct && files.some(file => file.format === "bdw" || file.format === "sdw");
    const total = files.reduce((sum, file) => sum + (file.data.size ?? file.data.byteLength), 0);
    worker.onmessage = async ({data}) => {
      if (id !== runId || data.id !== id) return;
      if (data.phase === "loading") message("Starting the packaged analysis engine in this browser…");
      if (data.phase === "analyzing") message("Analyzing capture and building analysis reports…");
      if (data.phase === "reading") {
        const file = files[data.index - 1];
        const bytes = normalized ? num(data.read) + " normalized RDW bytes" : num(data.read) + " of " + num(total) + " bytes";
        message(`Reading file ${data.index} of ${files.length} · ${file.name || file.data.name} · ${bytes} read in total`);
      }
      if (data.phase === "processing") message("Processing extracted measurements and building reports…");
      if (data.phase === "writing") message("Writing report ZIP…");
      if (data.phase === "opening") message("Opening report and checking evidence…");
      if (data.phase === "error") {
        const file = files[data.index - 1];
        if (!file) return fail(id, new Error(data.message));
        const name = file.name || file.data.name;
        const reason = data.message.replace(/\/workbench-(?:run|captures)\/(?:in-\d+\.bin|normalized-\d+\.rdw):?\s*/, "");
        return fail(id, new Error(`File ${data.index} of ${files.length} · ${name} · ${reason}`));
      }
      if (data.phase === "complete") {
        try {
          if (onComplete) {
            await onComplete(data);
            if (id === runId) { stopWorker(); setBusy(false); message(""); }
            return;
          }
          const report = D.reportEvidence(data.pages["summary.html"]);
          const members = report.prices ? ["contract.json", "contract-product-costs.json"] : [];
          if (options.workload_rollup) members.push("workload-rollup.json");
          if (options.workload_rollup && options.job_windows) members.push("product-job-windows.json");
          const evidence = members.length ? await D.archiveJson(data.archive, members) : {};
          // Studio also supports independent Job/STC windows and capture-wide WLM inventories.
          const studioEvidence = next.demo ? undefined : await StudioEvidenceData.read(
            data.archive, report, true, options.show_prices === true, report.prices === true
          ).catch(() => ({state: {}, error: true}));
          complete(id, {...next, report, studioEvidence, trace: data.trace, rollup: evidence["workload-rollup.json"],
            jobWindows: evidence["product-job-windows.json"],
            contract: evidence["contract.json"], itemized: evidence["contract-product-costs.json"], pages: data.pages, archive: data.archive});
        } catch (error) { fail(id, error); }
      }
    };
    worker.onerror = () => fail(id, new Error("The local analysis engine could not start. Reload the page and try again."));
    const transfer = [...new Set([...files.filter(file => file.data instanceof Uint8Array).map(file => file.data.buffer), ...Object.values(parameters).map(bytes => bytes.buffer)])];
    worker.postMessage({id, files, intake: next.source?.intake, parameters, options, trackProgress, bindTrace: trackProgress && next.originalRdw, label: next.name}, transfer);
  }
  function verifyDemoPeaks(report) {
    const product = "DEMO-REGISTERED";
    const month = report.monthly.find(item => item.usage === "2025-01");
    function matches(cpc, hour, peak, members) {
      const time = `2025-01-10T${hour}:00:00`;
      const row = month.rows.find(item => item.cpc === cpc && item.product === product);
      const [value, times] = row.levels[0];
      const point = report.hours.find(item => item.cpc === cpc && item.hour === time);
      const active = point.active_product_lpars[product];
      return value === peak && times.length === 1 && times[0] === time &&
        point.product_means[product] === peak && active.length === Object.keys(members).length &&
        Object.entries(members).every(([name, msu]) => active.includes(name) && point.lpar_means[name] === msu);
    }
    return matches("CPC-A", "10", "155", {DEMOA1: "100", DEMOA2: "55"}) &&
      matches("CPC-B", "08", "85", {DEMOB1: "85"});
  }

  // Keep diagnostic inputs, worker and output independent of the analysis session.
  $("check-engine").onclick = async () => {
    const button = $("check-engine"), status = $("engine-status");
    button.disabled = true;
    const controller = new AbortController();
    let job, stage = "Loading demo files";
    const timer = setTimeout(() => controller.abort(), 120000);
    status.textContent = stage + "…";
    try {
      const load = async name => {
        const response = await fetch(`./demo/${name}`, {mode: "same-origin", redirect: "error",
          cache: "no-store", signal: controller.signal});
        if (!response.ok) throw new Error();
        return new Uint8Array(await response.arrayBuffer());
      };
      const [first, second, model, mapping] = await Promise.all(
        ["synthetic70.rdw", "evidence89.rdw", "mvm-model.json", "synthetic70-map.csv"].map(load));
      stage = "Starting the packaged engine";
      status.textContent = stage + "…";
      job = analysisWorker();
      const pages = await new Promise((resolve, reject) => {
        controller.signal.addEventListener("abort", reject, {once: true});
        job.onerror = job.onmessageerror = reject;
        job.onmessage = ({data}) => {
          if (data.phase === "error") reject();
          if (data.phase === "analyzing") {
            stage = "Analyzing the demo";
            status.textContent = stage + "…";
          }
          if (data.phase === "complete") resolve(data.pages);
        };
        job.postMessage({id: "check", label: "Engine check", options: {}, parameters: {model, mapping},
          files: [first, second].map(data => ({format: "rdw", data}))});
      });
      stage = "Verifying product peaks";
      if (!verifyDemoPeaks(D.reportEvidence(pages["summary.html"]))) throw new Error();
      status.textContent = "Passed · DEMO-REGISTERED · CPC-A 155 = 100 + 55 MSU · CPC-B 85 MSU.";
    } catch {
      status.textContent = native ? `${stage} failed. Check your local Python session and packaged demo files.` : `${stage} failed. Check your session and browser support for workers and WebAssembly. Restore the packaged demo and runtime files, then retry.`;
    } finally {
      clearTimeout(timer);
      controller.abort();
      job?.terminate();
      button.disabled = false;
    }
  };

  async function loadDemo() {
    const id = initializeRun("Loading the checked-in synthetic fixtures…");
    const list = {model: "mvm-model.json", mapping: "synthetic70-map.csv", contract_config: "demo-contract.json", budget: "demo-budget.csv", contract_product_costs: "demo-contract-product-costs.csv"};
    try {
      const load = async name => {
        const response = await fetch(`./demo/${name}`, {credentials: "same-origin"});
        if (!response.ok) throw new Error(`The bundled synthetic fixture ${name} is unavailable.`);
        return new Uint8Array(await response.arrayBuffer());
      };
      const [first, second, ...inputs] = await Promise.all([load("synthetic70.rdw"), load("evidence89.rdw"), ...Object.values(list).map(load)]);
      const values = Object.fromEntries(Object.keys(list).map((key, i) => [key, inputs[i]]));
      runFull(id, [first, second].map(data => ({data, format: "rdw"})), values, {show_prices: true}, {demo: true, name: "Synthetic demonstration", inputs: list});
    } catch (error) { fail(id, error); }
  }
  function chosenFiles() { return [...captureControl.files]; }
  // Retain File references from submission, including for quick analysis. Two
  // different selections may have identical names, sizes and timestamps.
  function inputSnapshot() {
    const controls = [...$("analysis-form").elements].filter(input => input.name || input.id === "framing" || input.id === "stream-capture" || input.id === "capture-encoding");
    return {files: chosenFiles(), values: new Map(controls.map(input => [input,
      input.type === "file" ? input.files[0] : input.type === "checkbox" ? input.checked : input.value]))};
  }
  const emptyInputs = inputSnapshot();
  const selectedFiles = new Map();
  function inputsChanged(original) {
    const current = inputSnapshot();
    return original.files.length !== current.files.length ||
      original.files.some((file, i) => file !== current.files[i]) ||
      [...original.values].some(([input, value]) => current.values.get(input) !== value);
  }
  function updatePendingInputs() {
    const changed = state && !state.fromHistory && inputsChanged(state.selection || emptyInputs);
    $("proposal-edit").disabled = analysisBusy || Boolean(changed);
    updateProposal();
    $("pending-inputs").hidden = !changed;
    resetTrace();
    const original = state?.selection;
    $("restore-inputs").hidden = !original || native && (
      original.files.length !== chosenFiles().length || original.files.some((file, i) => file !== captureControl.files[i]) ||
      original.values.get($("framing")) !== intake().framing || original.values.get($("capture-encoding")) !== intake().encoding);
    $("pending-message").textContent = changed
      ? `Inputs changed. Results and report downloads still use the ${state.saved ? "saved report" : state.demo ? "demo" : "last successful analysis"} (${state.name}). The pending selection has not been applied to the report.`
      : "";
  }
  const validation = ValidationCenter($, chosenFiles, downloadBlob, native, intake);
  function setInputFiles(input, files) {
    const transfer = new DataTransfer();
    for (const file of files) transfer.items.add(file);
    input.files = transfer.files;
    selectedFiles.set(input, files);
    validation.clear();
  }
  $("restore-inputs").onclick = () => {
    const original = state.selection;
    setInputFiles(captureControl, original.files);
    for (const [input, value] of original.values) {
      if (input.type === "file") setInputFiles(input, value ? [value] : []);
      else if (input.type === "checkbox") input.checked = value;
      else input.value = value;
    }
    listFiles();
    updatePendingInputs();
    cancelChangedRun();
    if (state.quick && $("site-model-proposal").hidden) {
      renderReadiness(state.quick);
      renderProposal(state.quick.proposal);
    }
    message("Original inputs restored. The displayed analysis is unchanged.");
  };
  function supportInputs() {
    return [...$("analysis-form").elements].filter(input => input.type === "file" && input.name && input.files.length);
  }
  function checkInputSizes() {
    const capture = chosenFiles().reduce((total, file) => total + file.size, 0);
    const support = supportInputs().reduce((total, input) => total + input.files[0].size, 0);
    const over = (bytes, limit) => bytes > limit * 1024 * 1024;
    const describe = (bytes, limit) => `${num(bytes)} bytes / ${limit} MiB${over(bytes, limit) ? " (over limit)" : ""}`;
    const direct = $("stream-capture").checked;
    const format = $("framing").value, fields = $("analysis-form").elements;
    const reread = fields.historical.checked || fields.derive_profiles.checked || fields.job_windows.checked;
    const archive = chosenFiles().some(file => /\.(zip|gz|gzip)$/i.test(file.name));
    const issue = over(support, 32) ? "Reduce model and support inputs to 32 MiB combined." :
      native && capture + support >= 8 * 1024 ** 3 ? "The local Python request must fit within 8 GiB including metadata. Use the CLI for larger inputs." :
      native ? "" :
      !direct ? (over(capture, 128) ? "Over 128 MiB. For one-time analysis, extract any archives, choose Read large captures directly and add a site model with explicit framing." : "") :
      archive ? "Extract compressed files before direct reading." :
      format === "auto" ? "Select RDW, BDW or SDW framing for direct reading." :
      format !== "rdw" && reread ? "For direct BDW or SDW reading, clear historical capacity, GP profiles and Job/STC peak windows or use the CLI." :
      !$("analysis-form").elements.model.files.length ? "Add a site model for direct reading." : "";
    const guidance = $("capture-guidance");
    guidance.textContent = issue || (!native && archive ? "Extract compressed files before counting or diagnosing. For one-time analysis, extract gzip first." : "");
    guidance.hidden = !guidance.textContent;
    if (native) $("native-selection").textContent = chosenFiles().length + (chosenFiles().length === 1 ? " file · " : " files · ") +
      intake().framing.toUpperCase() + " · " + (intake().encoding === "auto" ? "CP037" : intake().encoding.toUpperCase()) +
      " · Change files, framing and code page in Load SMF files. Model proposals support 128 MiB of normalized records.";
    const size = native ? num(capture) + " bytes" : direct ? `${num(capture)} bytes (direct)` : describe(capture, 128);
    $("input-sizes").textContent = `SMF captures · ${size} · Model and support files · ${describe(support, 32)} ${issue}`;
    const allowed = !issue;
    $("size-guidance").hidden = allowed;
    $("run-analysis").disabled = analysisBusy || !allowed;
    return allowed;
  }
  async function inventoryMap(file) {
    if (file.size > 1024 * 1024) throw new Error();
    const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    // readMap splits on commas. Quoted fields could hide empty or duplicate values.
    if (text.includes('"')) throw new Error();
    // Bound the parser's line array before constructing the map.
    if (/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(text) || text.split("\n", 4099).length > 4098) throw new Error();
    const mapping = SMF.readMap(text);
    if (mapping.size > 4096) throw new Error();
    return mapping;
  }
  const daily = DailyCoverage.view($, table, downloadBlob);
  let diagnosticWorker;
  const diagnoseButton = $("diagnose-smf"), cancelDiagnosis = $("diagnose-cancel");
  const diagnosisStatus = $("diagnose-status"), diagnosisResults = $("diagnose-results");
  function resetDiagnosis(text = "") {
    diagnosticWorker?.terminate();
    diagnosticWorker = null;
    cancelDiagnosis.hidden = true;
    diagnoseButton.disabled = chosenFiles().length !== 1;
    diagnosisResults.replaceChildren();
    diagnosisStatus.textContent = text;
  }
  function showDiagnosis(file, result) {
    const {rows, format, blocks, spanned, blank} = result;
    const total = rows.reduce((n, row) => n + row.bytes, 0);
    const records = rows.reduce((n, row) => n + row.records, 0);
    const subset = rows.reduce((n, row) => n + (["70/1","89/1"].includes(row.key) ? row.bytes : 0), 0);
    const count = key => num(rows.find(row => row.key === key)?.records || 0);
    const detail = file.size <= SMF.MAX_BYTES ? "Use Auto to count or analyze the original file." :
      native ? "Over 128 MiB. Use History, or add a site model for a one-time report within the 8 GiB request limit." :
      "Over 128 MiB. Choose Read large captures directly, select " + format + " and add a site model, or load a smaller RDW copy.";
    resetDiagnosis(file.name + " · " + num(file.size) + " bytes · " + format + " · " +
      num(records) + " logical records · " + num(total) + " RDW bytes · " +
      num(blocks) + " blocks · " + num(spanned) + " spanned records · " +
      "70-1: " + count("70/1") + " · 89-1: " + count("89/1") + ". " + detail +
      (blank ? " Warning: " + num(blank) + " blank timestamps." : ""));
    const counts = node("div"), actions = node("div", null, "actions");
    table(counts, ["SMF type", "Subtype", "Logical records", "RDW bytes"],
      rows.map(row => [row.type, row.subtype, num(row.records), num(row.bytes)]));
    diagnosisResults.append(actions);
    function offer(label, size, filtered) {
      const button = node("button", label + " · " + num(size) + " bytes", "secondary");
      button.type = "button";
      button.onclick = () => runDiagnosis(file, {expected: result, filtered, size});
      actions.append(button);
    }
    if (format !== "RDW" && total <= SMF.MAX_BYTES) offer("Download normalized RDW", total, false);
    if (subset && subset < total && subset <= SMF.MAX_BYTES) {
      offer("Download only 70-1 and 89-1 as RDW", subset, true);
      diagnosisResults.append(node("p", "The filtered copy drops every other type and subtype, including WLM and Job/STC records.", "caption"));
    }
    if (total > SMF.MAX_BYTES && (format !== "RDW" || subset > SMF.MAX_BYTES)) {
      const cli = format === "RDW" ? "python filter_rdw.py INPUT --out NEW.rdw --keep 70-1 89-1" :
        "python framing.py INPUT NEW.rdw --input-format " + format.toLowerCase();
      diagnosisResults.append(node("p", "Full copy exceeds 128 MiB. Use a new output path with the local CLI. " + cli, "caption"));
    }
    diagnosisResults.append(counts);
  }
  function runDiagnosis(file, diagnosis) {
    resetDiagnosis();
    const action = diagnosis.expected ? "Preparing RDW" : "Diagnosing";
    const progress = bytes => diagnosisStatus.textContent =
      action + " · " + num(bytes) + " of " + num(file.size) + " bytes read";
    progress(0);
    diagnoseButton.disabled = true;
    cancelDiagnosis.hidden = false;
    const fail = text => resetDiagnosis(file.name + " · " + text);
    try {
      const reader = diagnosticWorker = new Worker("./scan-worker.js");
      reader.onerror = () => {
        if (reader === diagnosticWorker) fail("Cannot run local diagnosis. Reload Studio and retry.");
      };
      reader.onmessage = ({data}) => {
        if (reader !== diagnosticWorker) return;
        if (data.error) return fail(data.error);
        if (data.progress) return progress(data.progress);
        if (data.blob) {
          downloadBlob(data.blob, diagnosis.filtered ? "only-70-1-89-1.rdw" : "normalized.rdw");
          showDiagnosis(file, diagnosis.expected);
          diagnosisStatus.append(" Download requested.");
        } else showDiagnosis(file, data.result);
      };
      reader.postMessage({files: [file], diagnosis, encoding: intake().encoding});
    } catch { fail("Cannot start the local worker. Check browser support and reload Studio."); }
  }
  diagnoseButton.onclick = () => runDiagnosis(chosenFiles()[0], {});
  cancelDiagnosis.onclick = () => resetDiagnosis("Diagnosis or download canceled.");

  let scanner = null, scannedWriters = null;
  function updateWriterTemplate() {
    const button = $("writer-template"), status = $("template-status");
    button.hidden = true;
    button.onclick = null;
    status.textContent = "";
    if (!scannedWriters?.size) return;
    const writers = [...scannedWriters.keys()].sort();
    // Never silently omit, quote or prefix a SID. The map reader splits on
    // commas, but spreadsheet imports can also split on semicolons or pipes.
    if (writers.some(sid => !sid || /[",;|]|^[=+@'-]/.test(sid))) {
      status.textContent = "Template unavailable. A writer ID is blank, invalid or unsafe in unquoted CSV. Check the source IDs.";
      return;
    }
    status.textContent = "Blank template for all detected 70-1 writers. Keep SID values as text. Fill every CPC and LPAR from site records, then select the completed CSV under Framing and site inputs.";
    button.hidden = false;
    button.onclick = () => {
      const text = "sid,cpc,lpar\r\n" + writers.map(sid => sid + ",,\r\n").join("");
      downloadBlob(new Blob([text], {type: "text/csv;charset=utf-8"}), "sid-map-template.csv");
    };
  }
  async function compareWriters() {
    const writers = scannedWriters, status = $("writer-status"), target = $("writer-counts");
    target.replaceChildren();
    status.textContent = "";
    if (!writers) return;
    if (!writers.size) {
      status.textContent = "No 70-1 records. Writer coverage is unknown.";
      return;
    }
    const input = $("analysis-form").elements.namedItem("mapping"), file = input.files[0];
    let mapping = null;
    status.textContent = "Select a SID map under Framing and site inputs to check 70-1 writers.";
    if (file) {
      status.textContent = "Checking the SID map…";
      const current = () => scannedWriters === writers && input.files[0] === file;
      try {
        mapping = await inventoryMap(file);
        if (!current()) return;
      } catch {
        if (!current()) return;
        mapping = null;
        status.textContent = "Cannot check the SID map. Use unquoted UTF-8 sid,cpc,lpar CSV with unique SIDs, up to 1 MiB and 4,096 rows.";
      }
    }
    const rows = [];
    let missing = 0, unused = 0;
    for (const sid of [...writers.keys()].sort()) {
      const count = writers.get(sid), match = mapping?.get(sid);
      if (!match) missing += count;
      rows.push([sid || "Blank or invalid", num(count), !mapping ? "Unchecked" : match ? "Mapped" : "Missing", ...(match || [null, null])]);
    }
    if (mapping) {
      for (const [sid, member] of mapping) {
        if (writers.has(sid)) continue;
        unused++;
        rows.push([sid, "0", "Unused", ...member]);
      }
      status.textContent = `${num(missing)} unmapped 70-1 ${missing === 1 ? "record" : "records"} · ${num(unused)} unused map ${unused === 1 ? "row" : "rows"}. Header matches only. Verify site identities separately.`;
    }
    table(target, ["Writer SID", "70-1 records", "Map check", "CPC", "LPAR"], rows);
  }
  function showComparisons(comparisons, files) {
    const status = $("repeat-status");
    if (!comparisons) {
      status.textContent = "Start limit exceeded. Comparison unavailable.";
      return;
    }
    const labels = {conflict: "LAC conflict", duration: "Duration differs", repeat: "Matching LAC and duration"};
    const messages = [], rows = [];
    const source = ({index, offset, lac, duration}) => [index + 1, node("bdi", files[index].name), offset, lac, duration];
    for (const [key, label] of Object.entries(labels)) {
      const {count, examples} = comparisons[key];
      messages.push(label + " · " + num(count));
      for (const {sid, start, first, next} of examples) {
        rows.push([label, sid, SMF.iso(start).replace("T", " "), ...source(first), ...source(next)]);
      }
    }
    status.textContent = messages.join(" · ");
    if (rows.length) {
      const columns = ["File #", "Name", "Byte offset", "LAC", "Duration (ms)"];
      table($("repeat-table"), ["Comparison", "Writer SID", "Local start",
        ...columns.map(name => "First · " + name), ...columns.map(name => "Later · " + name)], rows);
    }
  }
  function showMeasurements({registration, slots, rows, invalid, decoded, limited, maxStarts, comparisons}, files) {
    showComparisons(comparisons, files);
    $("registration-status").textContent = registration.message;
    if (registration.rows?.length) {
      table($("scan-registration-table"), ["Writer SID", "System", "With registration", "Empty", "Missing", "First 12 missing local hours"],
        registration.rows.map(row => [row.sid, row.system, num(row.positive), num(row.empty),
          row.missing === undefined ? null : num(row.missing),
          row.examples?.map(t => SMF.iso(t).replace("T", " ")).join(", ") || null]));
    }
    $("measurement-results").hidden = false;
    const summary = [`${num(decoded)} decoded measurements`, `${num(invalid)} unreadable or invalid SID`];
    if (limited) {
      summary.push(`Over ${num(maxStarts)} distinct writer starts. Ranges unavailable. Count smaller groups of files.`);
    } else if (!rows.length) {
      summary.push("No usable 70-1 measurements.");
    } else {
      summary.push(`${num(rows.length)} writers`, "RMF local starts, independent of header write times. Spacing uses consecutive distinct starts in time order. Ranges do not prove continuous coverage.");
      const time = value => SMF.iso(value).replace("T", " ");
      const spacing = gaps => gaps === null ? "Over 12 different spacings" :
        gaps.map(seconds => seconds % 60 ? seconds + " s" : seconds / 60 + " min").join(", ") || null;
      table($("measurement-table"), ["Writer SID", "Measurements", "Distinct starts", "First start", "Last start", "Start spacing", "Shortest duration (ms)", "Longest duration (ms)"],
        rows.map(row => [row.sid, num(row.count), num(row.distinct), time(row.first), time(row.last), spacing(row.gaps), num(row.min), num(row.max)]));
    }
    $("measurement-status").textContent = summary.join(" · ");
    $("slot-status").textContent = slots.message;
    if (slots.rows) {
      table($("slot-table"), ["Writer SID", "CPC", "LPAR", "Distinct starts / expected", "Missing", "First 12 missing local starts"],
        slots.rows.map(row => [row.sid, ...row.member, num(row.found) + " / " + num(slots.expected),
          num(slots.expected - row.found), row.missing.map(t => SMF.iso(t).replace("T", " ")).join(", ") || null]));
    }
  }
  function resetScan(text = "") {
    daily.reset();
    scanner?.terminate();
    scanner = null;
    scannedWriters = null;
    updateWriterTemplate();
    compareWriters();
    $("scan-results").hidden = true;
    $("scan-counts").replaceChildren();
    $("measurement-results").hidden = true;
    $("measurement-table").replaceChildren();
    $("slot-status").textContent = "";
    $("scan-registration-table").replaceChildren();
    $("registration-status").textContent = "";
    $("repeat-table").replaceChildren();
    $("repeat-status").textContent = "";
    $("slot-table").replaceChildren();
    $("measurement-status").textContent = "";
    $("source-details").open = false;
    $("source-counts").replaceChildren();
    $("subset-omitted").replaceChildren();
    $("subset-status").textContent = "";
    $("subset-download").onclick = null;
    $("subset-download").disabled = true;
    $("scan-status").textContent = text;
    $("cancel-scan").hidden = true;
    $("daily-check").disabled = $("scan-rdw").disabled = !chosenFiles().length;
  }
  function showSubset(files, rows) {
    const download = $("subset-download");
    const checks = rows.map(row => {
      const input = node("input");
      input.type = "checkbox";
      input.setAttribute("aria-label", "Keep SMF " + row.type + (row.subtype === null ? "" : "-" + row.subtype));
      input.onchange = event => {
        event.stopPropagation(); // This selection does not change analysis inputs.
        preview();
      };
      return input;
    });
    function preview() {
      const omitted = [], keys = new Set();
      let records = 0, bytes = 0, skipped = 0;
      rows.forEach((row, i) => {
        if (checks[i].checked) {
          keys.add(row.key);
          records += row.records;
          bytes += row.bytes;
        } else {
          skipped += row.records;
          const family = {30: "Job/STC", 70: "RMF", 72: "WLM", 89: "Product usage"}[row.type];
          omitted.push([row.type, row.subtype, family, num(row.records)]);
        }
      });
      $("subset-status").textContent = `Keep ${num(records)} records · ${num(bytes)} bytes · omit ${num(skipped)} records.` +
        (bytes > SMF.MAX_BYTES ? " Over 128 MiB. Select fewer rows or use filter_rdw.py for supported types." : "");
      if (records && skipped) table($("subset-omitted"), ["SMF type", "Subtype", "Family", "Omitted records"], omitted);
      else $("subset-omitted").replaceChildren();
      download.disabled = !bytes || bytes > SMF.MAX_BYTES;
      download.onclick = () => {
        for (const check of checks) check.disabled = true;
        download.disabled = true;
        runScan(files, {keys, bytes, rows}, () => {
          for (const check of checks) check.disabled = false;
          preview();
        });
      };
    }
    table($("scan-counts"), ["SMF type", "Subtype", "Records", "Keep"],
      rows.map((row, i) => [row.type, row.subtype, num(row.records), checks[i]]));
    $("scan-results").hidden = false;
    preview();
  }
  $("cancel-scan").onclick = () => resetScan($("scan-results").hidden ? "Count canceled." : "Extraction canceled.");
  $("daily-check").onclick = () => {
    $("inspect-rmf").checked = true;
    $("scan-rdw").click();
  };
  $("scan-rdw").onclick = () => {
    resetScan();
    runScan(chosenFiles());
  };
  async function runScan(files, subset, complete) {
    const total = files.reduce((sum, file) => sum + file.size, 0);
    const action = subset ? "Extracting" : "Counting";
    const fail = text => resetScan((subset ? "Extraction" : "Count") + " failed. " + text);
    $("scan-status").textContent = action + " RDW records…";
    $("cancel-scan").textContent = subset ? "Cancel extraction" : "Cancel count";
    try {
      const reader = scanner = new Worker("./scan-worker.js");
      $("daily-check").disabled = $("scan-rdw").disabled = true;
      $("cancel-scan").hidden = false;
      reader.onerror = reader.onmessageerror = () => {
        if (reader === scanner) fail("Check the files and reload the page.");
      };
      reader.onmessage = ({data}) => {
        if (reader !== scanner) return;
        if (data.error) return fail(data.error);
        if (data.progress !== undefined) {
          $("scan-status").textContent = `${action}… ${num(data.progress)} of ${num(total)} bytes read`;
          return;
        }
        if (subset) {
          if (data.blob?.size !== subset.bytes) return fail("Incomplete copy.");
          reader.terminate();
          scanner = null;
          $("daily-check").disabled = $("scan-rdw").disabled = false;
          $("cancel-scan").hidden = true;
          complete();
          try {
            downloadBlob(data.blob, "selected-records.rdw");
            $("scan-status").textContent = `RDW download requested · ${num(subset.bytes)} bytes`;
          } catch { fail("Could not download the RDW copy."); }
          return;
        }
        const records = data.rows.reduce((sum, row) => sum + row.records, 0);
        resetScan(`Count complete · ${num(records)} records · ${num(data.read)} bytes · ${[...new Set(data.formats)].join(", ").toUpperCase()}`);
        scannedWriters = data.writers;
        updateWriterTemplate();
        compareWriters();
        table($("source-counts"), ["File #", "Name", "SMF type", "Subtype", "Records", "Bytes incl. RDW"],
          (data.sources || []).map(({index, type, subtype, records, bytes}) =>
            [index + 1, node("bdi", files[index].name), type, subtype, num(records), num(bytes)]),
          "Breakdown unavailable above 4,096 file and type/subtype combinations. Count smaller groups of files.");
        if (data.measurements) {
          daily.show(data.measurements.daily, "daily-intake");
          showMeasurements(data.measurements, files);
        }
        showSubset(files, data.rows);
      };
      const inspect = !subset && $("inspect-rmf").checked;
      let model, mapping;
      if (inspect) {
        const inputs = $("analysis-form").elements;
        model = inputs.model.files[0];
        const file = inputs.mapping.files[0];
        if (file) {
          try { mapping = await inventoryMap(file); }
          catch { mapping = null; }
          if (reader !== scanner) return;
        }
      }
      reader.postMessage({files, subset, inspect, model, mapping, encoding: intake().encoding, format: $("framing").value});
    } catch (error) { fail("Could not start the RDW reader."); }
  }
  let hashWorker = null;
  function resetHashes(status = "") {
    hashWorker?.terminate();
    hashWorker = null;
    $("hash-results").replaceChildren();
    $("hash-status").textContent = status;
    $("hash-files").disabled = !chosenFiles().length;
    $("cancel-hash").hidden = true;
  }
  function showHash(file, index, digest) {
    const row = node("li"), label = node("label", `Expected SHA-256 for file ${index + 1} `);
    const input = node("input"), result = node("p");
    input.autocomplete = "off";
    result.setAttribute("role", "status");
    label.append(input);
    function compare() {
      const expected = input.value.trim().toLowerCase();
      result.textContent = !expected ? "Calculated only. No expected value supplied." :
        !/^[a-f0-9]{64}$/.test(expected) ? "Enter 64 hexadecimal digits." :
        expected === digest ? "SHA-256 matches the supplied value." : "SHA-256 mismatch. Check the source file.";
    }
    // Comparison text is independent of the submitted analysis inputs.
    input.oninput = event => { event.stopPropagation(); compare(); };
    input.onchange = event => { event.stopPropagation(); compare(); };
    input.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
    compare();
    row.append(node("bdi", file.name), ` · ${num(file.size)} bytes`, node("p", digest), label, result);
    $("hash-results").append(row);
  }
  $("cancel-hash").onclick = () => resetHashes(canceled("Calculation canceled."));
  $("hash-files").onclick = () => {
    const files = chosenFiles();
    resetHashes("Loading the local SHA-256 calculator…");
    const fail = () => resetHashes("Could not calculate SHA-256. Check the files and local runtime.");
    try {
      const reader = hashWorker = native ? new Worker("./native-worker.js", {name: "hash"}) : new Worker("./hash-worker.js");
      $("hash-files").disabled = true;
      $("cancel-hash").hidden = false;
      reader.onerror = () => { if (reader === hashWorker) fail(); };
      reader.onmessage = ({data}) => {
        if (reader !== hashWorker) return;
        if (data.error) return data.message ? resetHashes(data.message) : fail();
        if (data.digests) {
          resetHashes("Calculation complete. Compare each file below.");
          files.forEach((file, i) => showHash(file, i, data.digests[i]));
        } else {
          $("hash-status").textContent = `File ${data.index + 1} of ${files.length} · ${num(data.offset)} of ${num(files[data.index].size)} bytes read`;
        }
      };
      reader.postMessage(files);
    } catch { fail(); }
  };

  function listFiles() {
    resetDiagnosis();
    resetHashes();
    if ($("run-progress").classList.contains("error")) message("");
    resetScan();
    checkInputSizes();
    const files = chosenFiles();
    const list = $("file-list");
    list.replaceChildren();
    $("no-captures").hidden = !!files.length;
    files.forEach((file, index) => {
      const item = node("li"), remove = node("button", "Remove", "link-button");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove file ${index + 1} · ${file.name}`);
      remove.onclick = () => {
        editCaptures(files.filter((_, i) => i !== index));
        const buttons = list.querySelectorAll("button");
        (buttons[index] || buttons[index - 1] || $("add-captures")).focus();
      };
      item.append(node("bdi", file.name), ` (${num(file.size)} bytes) `);
      if (!native) item.append(remove);
      list.append(item);
    });
  }
  function editCaptures(files) {
    setInputFiles(captureControl, files);
    listFiles();
    changedCaptureInput();
  }
  const additions = $("additional-captures");
  if (native) additions.remove();
  $("add-captures").onclick = () => additions.click();
  additions.onchange = () => {
    if (!additions.files.length) return;
    const files = [...chosenFiles(), ...additions.files];
    additions.value = "";
    editCaptures(files);
  };
  async function analyze(event) {
    event.preventDefault();
    const files = chosenFiles(), form = event.currentTarget;
    if (!files.length) {
      if (native) return visit("studio/history");
      if (shell.dataset.tool === "configuration") visit("analyze");
      message("Choose an SMF capture first.", true);
      $("smf-files").focus();
      return;
    }
    const fields = [...form.elements];
    if (!checkInputSizes()) return;
    const uploads = supportInputs();
    const modeled = uploads.some(input => input.name === "model"), options = {};
    for (const input of fields) if (input.type === "checkbox" && input.name) options[input.name] = input.checked;
    const hours = form.elements.job_hours.value.split(/[\s,]+/).filter(Boolean);
    if (hours.length && !options.job_windows) {
      message("Enable Job/STC peak windows to prepare additional hours.", true); return;
    }
    if (hours.length) options.job_hours = hours;
    if (uploads.some(input => input.name === "workload_job_map") &&
        (!options.workload_rollup || !options.job_windows || !uploads.some(input => input.name === "mapping"))) {
      message("The workload map requires a SID map, WLM workloads and Job/STC peak windows.", true); return;
    }
    if (!modeled && (uploads.some(input => input.name !== "mapping") || Object.values(options).some(Boolean))) {
      message("Add a site model to use cost inputs or optional reports, or clear those settings for a quick analysis.", true); return;
    }
    if (uploads.some(input => input.name === "contract_config") !== uploads.some(input => input.name === "budget")) {
      message("Select both the contract JSON and billing CSV for contract charges.", true); return;
    }
    if (uploads.some(input => input.name === "contract_product_costs") && !uploads.some(input => input.name === "contract_config")) {
      message("Select both the contract JSON and billing CSV to use the product charge evidence.", true); return;
    }
    if (uploads.some(input => input.name === "contract_config") && !options.show_prices) {
      message("Enable cost amounts to analyze contract and billing inputs.", true); return;
    }
    const id = initializeRun(native ? "Preparing SMF capture for local Python…" : "Reading SMF capture in this browser…"), name = files.map(file => file.name).join(" + ");
    const next = {demo: false, name, selection: inputSnapshot(), inputs: Object.fromEntries(uploads.map(input => [input.name, input.files[0].name]))};
    const supplied = Object.fromEntries(uploads.map(input => [input.name, input.files[0]]));
    const source = {name, files, intake: native ? intake() : undefined, direct: $("stream-capture").checked, format: $("framing").value, supplied, options};
    prepareAnalysis(id, source, {}, null, next);
  }
  function prepareAnalysis(id, source, extra, onComplete, next = {name: source.name}) {
    const {files, format, supplied, options} = source, modeled = Boolean(supplied.model);
    try {
      worker = new Worker("./prepare-worker.js");
      worker.onerror = () => fail(id, new Error("The SMF capture reader could not start."));
      worker.onmessage = async ({data}) => {
        if (id !== runId) return;
        if (data.error) { fail(id, new Error(data.error)); return; }
        if (!modeled) { complete(id, {...next, quick: data.quick}); return; }
        try {
          const values = await Promise.all(Object.values(supplied).map(async file => new Uint8Array(await file.arrayBuffer())));
          if (id !== runId) return;
          const parameters = Object.fromEntries(Object.keys(supplied).map((key, i) => [key, values[i]]));
          runFull(id, data.opened, {...parameters, ...extra}, options, {...next, source, originalRdw: data.originalRdw}, onComplete);
        } catch (error) { fail(id, error); }
      };
      worker.postMessage({files, format, intake: source.intake, mapping: supplied.mapping, modeled, direct: source.direct});
    } catch (error) { fail(id, error); }
  }

  for (const button of document.querySelectorAll("[data-open]")) button.onclick = () => visit(button.dataset.open);
  if (native) {
    // Only an explicitly opened, same-origin form receives a snapshot of this selection.
    const forms = new WeakMap();
    for (const link of document.querySelectorAll('a[href="./SMF-Workbench.html"]')) {
      link.onclick = event => {
        event.preventDefault();
        const files = chosenFiles();
        if (!files.length) return visit("studio/history");
        const form = window.open(link.href, "_blank");
        if (form) forms.set(form, {files, intake: intake()});
        else message("Allow the specialized form to open in a new tab.", true);
      };
    }
    window.addEventListener("message", event => {
      if (event.origin !== location.origin || event.data !== "studio-selection" || !forms.has(event.source)) return;
      event.source.postMessage(forms.get(event.source), location.origin);
      forms.delete(event.source);
    });
  }
  window.addEventListener("hashchange", followLocation);
  $("product-query").oninput = findProducts;
  $("month").onchange = () => setCpcs($("cpc").value, currentProduct);
  $("cpc").onchange = () => setScopes(currentProduct);
  $("scope").onchange = () => setLpars(selectedHour);
  $("lpar").onchange = () => renderCapacity(selectedHour);
  $("hour").onchange = () => selectHour($("hour").value);
  $("peak-hour").onchange = () => selectHour($("peak-hour").value);
  $("second-hour").onchange = () => {
    selectHour($("second-hour").value);
    focusSection("contributors-title");
  };
  $("back-jobs").onclick = () => {
    const button = jobButton;
    $("open-wlm").setAttribute("aria-expanded", "true");
    resetJobs();
    $("wlm-detail").hidden = false;
    button.focus();
  };
  $("open-wlm").onclick = () => {
    resetJobs();
    $("wlm-detail").hidden = false;
    $("open-wlm").setAttribute("aria-expanded", "true");
    focusSection("wlm-title");
  };
  $("back-wlm").onclick = () => {
    closeRemoval();
    $("wlm-detail").hidden = true;
    $("open-wlm").setAttribute("aria-expanded", "false");
    focusSection("open-wlm");
  };
  $("jump-contributors").onclick = () => focusSection("contributors-title");
  $("quick-series").onchange = renderQuickChart;
  $("billing-month").onchange = () => { billingMonth = $("billing-month").value; renderCosts(); };
  $("billing-month-products").onchange = () => { billingMonth = $("billing-month-products").value; renderCosts(); };
  $("load-demo").onclick = loadDemo;
  $("demo-from-form").onclick = () => { visit("overview"); loadDemo(); };
  $("add-costs").onclick = () => { visit("configuration"); $("pricing-details").open = true; $("pricing-details").querySelector("summary").focus(); };
  $("jump-products").onclick = goToProducts;
  $("view-product-costs").onclick = () => { visit("costs"); focusSection("product-cost-title"); };
  $("back-to-products").onclick = goToProducts;
  $("view-itemized-costs").onclick = () => focusSection("itemized-cost-title");
  $("add-model").onclick = () => {
    visit("configuration");
    const input = $("analysis-form").elements.model;
    input.closest("details").open = true; input.focus();
  };
  $("guided-choose").onclick = () => native ? visit("studio/history") : captureControl.click();
  $("guided-manual").onclick = $("add-model").onclick;
  $("guided-large").onclick = () => {
    $("framing").closest("details").open = true;
    $("stream-capture").focus();
    $("stream-capture").scrollIntoView({block: "center"});
  };
  $("proposal-run").onclick = () => runProposal(false);
  $("proposal-advanced").onclick = () => runProposal(true);
  $("proposal-cancel").onclick = () => $("cancel-run").click();
  $("proposal-edit").onclick = () => {
    if (!state?.guided || inputsChanged(state.selection)) return;
    if ($("site-model-proposal").hidden) {
      proposalChoices = new Map(state.guided.choices);
      renderProposal(state.guided.proposal);
    }
    focusSection("proposal-title");
  };
  $("review-proposal").onclick = () => focusSection("proposal-title");
  $("proposal-replay").onclick = $("add-model").onclick;
  $("proposal-confirm").onchange = updateProposal;
  $("proposal-save").onclick = downloadProposal;
  $("analysis-form").onsubmit = analyze;
  function changedCaptureInput(event) {
    const input = event?.target;
    if (input?.id === "inspect-rmf") return resetScan();
    if (input?.type === "file") {
      // Chromium can replace File objects on same-path reselection and emit
      // only cancel. A genuine picker dismissal leaves all references intact.
      const previous = selectedFiles.get(input) || [];
      const files = [...input.files];
      if (event.type === "cancel" && previous.length === files.length &&
          previous.every((file, i) => file === files[i])) return;
      selectedFiles.set(input, files);
      if (input.id === "smf-files") listFiles();
    }
    if (!event || ["smf-files", "framing"].includes(input.id) || input.name === "mapping") {
      const model = $("analysis-form").elements.model;
      if (generatedModels.has(model.files[0])) {
        model.value = "";
        selectedFiles.delete(model);
        message("The generated model was cleared. Review the updated capture before applying a new model.");
      }
      resetProposal();
    }
    updatePendingInputs();
    if (!event || input?.type === "file" || input?.id === "framing") validation.clear();
    if (event?.target.id === "framing") {
      resetDiagnosis();
      resetScan();
    }
    if ($("inspect-rmf").checked && ["mapping", "model"].includes(input?.name)) resetScan();
    if (event?.target.name === "mapping") compareWriters();
    checkInputSizes();
    cancelChangedRun();
  }
  function cancelChangedRun() {
    if (!worker) return;
    runId++;
    stopWorker();
    setBusy(false);
    message("Capture inputs changed. Run the analysis with the new selection.");
  }
  $("analysis-form").addEventListener("input", event => {
    updatePendingInputs();
    if (event.target.type === "text") cancelChangedRun();
  });
  $("analysis-form").addEventListener("change", changedCaptureInput);
  $("analysis-form").addEventListener("cancel", changedCaptureInput);
  const drop = $("drop-zone");
  drop.addEventListener("dragover", event => { event.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", event => {
    event.preventDefault(); drop.classList.remove("over");
    if (!native && event.dataTransfer.files.length) editCaptures([...event.dataTransfer.files]);
  });
  $("cancel-run").onclick = () => { runId++; stopWorker(); setBusy(false); message(canceled("Analysis canceled.")); };
  let coverageWorker = null, coverageBefore, coverageAfter;
  const beforeFile = $("coverage-before"), afterFile = $("coverage-after");
  function resetCoverage() {
    coverageWorker?.terminate();
    coverageWorker = null;
    coverageBefore = beforeFile.files[0];
    coverageAfter = afterFile.files[0];
    $("coverage-status").textContent = "";
    $("coverage-summary").replaceChildren();
    $("coverage-changes").replaceChildren();
    $("coverage-run").disabled = !beforeFile.files.length || !afterFile.files.length;
  }
  function clearCoverage() {
    beforeFile.value = afterFile.value = "";
    resetCoverage();
  }
  beforeFile.onchange = afterFile.onchange = resetCoverage;
  beforeFile.oncancel = afterFile.oncancel = () => {
    if (coverageBefore !== beforeFile.files[0] || coverageAfter !== afterFile.files[0]) resetCoverage();
  };
  $("coverage-clear").onclick = clearCoverage;
  $("coverage-run").onclick = () => {
    resetCoverage();
    const before = beforeFile.files[0], after = afterFile.files[0];
    if (!before || !after) return;
    const status = $("coverage-status");
    status.textContent = "Checking both usage copies locally…";
    $("coverage-run").disabled = true;
    const finish = (job, data) => {
      if (job !== coverageWorker) return;
      resetCoverage();
      if (before !== beforeFile.files[0] || after !== afterFile.files[0]) return;
      if (data.error) { status.textContent = data.error; return; }
      status.textContent = data.period + " · Rankable product hours. Zero counts as measured. A dash means unavailable, including excluded hours. Changed values were measured in both copies.";
      table($("coverage-summary"), ["Usage month", "CPC", "Product", "Before", "After", "Regained", "Lost", "Changed"], data.summary);
      table($("coverage-changes"), ["Usage month", "CPC", "Product", "Site-local hour", "Change", "Before MSU", "After MSU"],
        data.changes, "No product hours gained, lost or changed.");
    };
    const failure = {error: "Could not run the local comparison."};
    try {
      const job = coverageWorker = new Worker("./saved-worker.js");
      job.onmessage = event => finish(job, event.data);
      job.onerror = () => finish(job, failure);
      job.postMessage({before, after});
    } catch {
      finish(coverageWorker, failure);
    }
  };

  let digestWorker = null, digestFile = null, digest = "";
  function resetDigest() {
    digestWorker?.terminate();
    digestWorker = null;
    digestFile = $("digest-file").files[0];
    digest = "";
    $("digest-value").textContent = $("digest-status").textContent = "";
    $("digest-open").disabled = true;
    $("digest-check").disabled = !$("digest-file").files.length;
  }
  function compareDigest() {
    if (!digest) return;
    const expected = $("digest-expected").value.trim().toLowerCase();
    $("digest-open").disabled = Boolean(expected && expected !== digest);
    $("digest-status").textContent = !expected ? "Calculated only. No expected SHA-256 supplied." :
      !/^[0-9a-f]{64}$/.test(expected) ? "Enter exactly 64 hexadecimal characters for the expected SHA-256." :
      expected === digest ? "SHA-256 matches the supplied value." : "SHA-256 mismatch. Check the file and the expected value before opening.";
  }
  $("digest-file").onchange = resetDigest;
  $("digest-file").oncancel = () => {
    if (digestFile !== $("digest-file").files[0]) resetDigest();
  };
  $("digest-expected").oninput = compareDigest;
  $("digest-check").onclick = () => {
    resetDigest();
    const [file] = $("digest-file").files;
    if (!file) return;
    $("digest-check").disabled = true;
    $("digest-status").textContent = "Calculating SHA-256 locally…";
    function finish(reader, data) {
      if (reader !== digestWorker) return;
      resetDigest();
      if (file !== $("digest-file").files[0]) return;
      if (data.error) { $("digest-status").textContent = data.error; return; }
      digest = data.sha256;
      $("digest-value").textContent = digest;
      compareDigest();
    }
    try {
      const reader = digestWorker = new Worker("./saved-worker.js");
      reader.onmessage = ({data}) => finish(reader, data);
      reader.onerror = () => finish(reader, {error: "Could not start the local digest check."});
      reader.postMessage({file, digestOnly: true});
    } catch {
      finish(digestWorker, {error: "Could not start the local digest check."});
    }
  };
  $("digest-open").onclick = () => {
    compareDigest();
    if ($("digest-open").disabled || digestFile !== $("digest-file").files[0]) return;
    const request = {file: digestFile, checkedDigest: digest};
    clearWorkspace();
    savedReport(request);
  };
  function clearWorkspace() {
    if (native) studio.clearCaptures();
    resetJcl();
    daily.reset(true);
    clearCoverage();
    $("digest-file").value = $("digest-expected").value = "";
    resetDigest();
    runId++; stopWorker(); setBusy(false);
    selectedFiles.clear();
    transferredInputs.clear();
    captureControl.value = "";
    $("capture-encoding").value = "auto";
    $("analysis-form").reset(); $("saved-report").value = ""; listFiles(); setState(null);
    validation.reset();
  }
  $("clear-saved").onclick = $("clear-session").onclick = () => {
    clearWorkspace();
    message(native ? "This tab’s workspace was cleared. Saved History remains on disk and submitted History jobs continue." :
      "Local files and analysis results were cleared.");
  };
  $("open-saved").onclick = () => $("saved-report").click();
  $("saved-report").onchange = () => {
    const [file] = $("saved-report").files;
    if (!file) return;
    clearWorkspace();
    savedReport({file});
  };
  $("usage-download").onclick = () => {
    if (state?.report?.monthly.length && !$("usage-download").disabled) savedReport({report: state.report});
  };
  $("product-download").onclick = () => downloadProduct(false);
  $("alias-download").onclick = () => downloadProduct(true);
  function downloadProduct(aliases) {
    const month = selectedMonth(), cpc = $("cpc").value;
    if (!month || $("product-download").disabled) return;
    const product = selectedProduct(month, cpc);
    if (product !== null) savedReport({report: state.report, scope: {usage: month.usage, cpc, product}, aliases});
  }
  function savedReport(request) {
    const id = initializeRun(request.file ? "Opening saved usage data in this browser…" : "Preparing usage-only copy…");
    try {
      worker = new Worker("./saved-worker.js");
      worker.onerror = () => fail(id, new Error("The report reader could not start. Reload Cost Analyzer and try again."));
      worker.onmessage = ({data}) => {
        if (id !== runId) return;
        if (data.error) return fail(id, new Error(data.error));
        if (request.file) return complete(id, {saved: true, name: request.file.name, report: data.report});
        stopWorker(); setBusy(false); message("");
        downloadBlob(data.copy, request.aliases ? "workbench-product-aliases.json" :
          request.scope ? "workbench-product-usage.json" : "workbench-usage.json");
      };
      worker.postMessage(request);
    } catch (error) { fail(id, error); }
  }
  $("report-page").onchange = () => { reportPage = $("report-page").value; openReport(); };
  window.addEventListener("message", event => {
    if (event.source === $("removal-frame").contentWindow && event.data?.kind === "smf-report-nav" &&
        event.data.href === "summary.html" && !$("removal-result").hidden) {
      $("removal-back").click();
      return;
    }
    if (event.source === $("pair-frame").contentWindow && event.data?.kind === "smf-report-nav" &&
        event.data.href === "summary.html" && !$("pair-result").hidden) {
      $("pair-back").click();
      return;
    }
    const frame = $("report-frame");
    if (event.source !== frame.contentWindow || event.data?.kind !== "smf-report-nav" || typeof event.data.href !== "string") return;
    const [path] = event.data.href.split("#");
    if (own(state?.pages, path)) { reportPage = path; $("report-page").value = path; openReport(); }
  });
  // File identity distinguishes a replacement from a return to the same selection.
  // A History input transfers once. Subsequent one-time edits take precedence
  // until that History input changes or a new set of captures is selected.
  const transferredInputs = new Map();
  function selectCaptures(files, framing, encoding) {
    const current = chosenFiles();
    const replaced = current.length !== files.length || current.some((file, i) => file !== files[i]);
    if (!replaced && intake().framing === framing && intake().encoding === encoding) return;
    if (replaced) {
      transferredInputs.clear();
      if (current.length) {
        for (const name of ["model", "activity", "mapping"])
          setInputFiles($("analysis-form").elements[name], []);
      }
    }
    $("framing").value = framing;
    $("capture-encoding").value = encoding;
    editCaptures(files);
  }
  const studio = createStudio({native, showTool, visit, selectCaptures,
    oneTime(files, framing, extras, encoding) {
      if (files.length) {
        selectCaptures(files, framing, encoding);
        for (const [name, selected] of Object.entries(extras)) {
          const previous = transferredInputs.get(name);
          if (previous === selected[0]) continue;
          transferredInputs.set(name, selected[0]);
          const input = $("analysis-form").elements[name];
          if (!selected.length && input.files[0] !== previous) continue;
          setInputFiles(input, selected);
          changedCaptureInput({target: input});
        }
      }
      visit("advanced");
    },
    openShift(report, usage, product, {hour, lpar, candidates}) {
      if (!state?.source || report !== state.report || !state.rollup || !candidates.length) return;
      const cpc = candidates[0].run.cpc;
      history.pushState(null, "", "#overview");
      followLocation();
      $("month").value = usage;
      setCpcs(cpc, product, hour, "");
      resetJobs();
      jobButton = $("open-wlm");
      $("jobs-detail").hidden = false;
      $("jobs-scope").textContent = [product, cpc, lpar, stamp(hour) + " site-local endpoint"].join(" · ");
      $("jobs-status").textContent = "Mapped runs from Studio. Review the selection before previewing.";
      setupScale(candidates, true);
      $("group-scale").open = true;
      $("group-fixed").checked = true;
      $("group-operation").value = "shift";
      updateGroupOperation();
      $("shift-hours").focus({preventScroll: true});
      $("group-scale").scrollIntoView();
    },
    clearWorkspace,
    openReport(report, name, studioEvidence, fromHistory = false) {
      // Only replace the current workspace after the shared reader validates the file.
      if (fromHistory) {
        runId++; stopWorker(); setBusy(false);
      } else clearWorkspace();
      message("");
      setState({saved: true, name, report, studioEvidence, fromHistory});
    }
  });
  $("studio").hidden = false;
  document.querySelector(".skip-link").onclick = event => {
    event.preventDefault();
    $("studio").shadowRoot.getElementById("studio-main").focus();
  };
  setState(null);
  followLocation();
  // Preserve the bundled example on direct links to the original analysis panels.
  if (!(native && location.hash === "#analyze") && ["#overview", "#products", "#reports", "#costs", "#analyze"].includes(location.hash)) loadDemo();
})();
