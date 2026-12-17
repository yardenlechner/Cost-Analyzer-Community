"use strict";
// The classic tools and Studio share a validated report and a single tab.
function createStudio({ native, clearWorkspace, openReport, openShift, showTool, visit, oneTime, selectCaptures }) {
  const D = WorkbenchView,
    icons = studioIcons,
    demos = studioDemos;
  const host = document.getElementById("studio"),
    root = host.attachShadow({ mode: "open" });
  root.append(document.getElementById("studio-template").content.cloneNode(true));
  const session = document.querySelector(".session > a.session-action, .session > form");
  let triage, coverageReturn;
  let machines = {},
    unavailable = "",
    trendReturn = null;
  const $ = (s) => root.querySelector(s),
    all = (s) => [...root.querySelectorAll(s)];
  const esc = (v) =>
    String(v).replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const ic = (n) => '<svg viewBox="0 0 24 24" class="ic" aria-hidden="true">' + icons[n] + "</svg>";
  const colors = ["#315ffd", "#8660ef", "#0bb6a0", "#f6a537", "#5c99ff", "#ed768f", "#578590", "#9c8da9"];
  const mark = (name, c = 0) =>
    `<span class="mark" style="--tone:${colors[c]};--wash:${colors[c]}16">${ic(name)}</span>`;
  const fmt = (n, d = 2) => (n == null ? "—" : n.toLocaleString("en-US", { maximumFractionDigits: d })),
    money = (n) => (n == null ? "—" : "$" + fmt(n)),
    signed = (n) => (n == null ? "—" : (n > 0 ? "+" : "") + fmt(n));
  const sum = (a) => a.reduce((s, x) => s + x, 0),
    pad = (n) => String(n).padStart(2, "0"),
    idx = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)),
    date = (s) => new Date(s + "Z"),
    day = (h) => h.slice(0, 10);
  const months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" "),
    monthName = (m) => months[+m.slice(5) - 1] + " " + m.slice(0, 4),
    longMonth = (m) =>
      new Date(m + "-01T00:00Z").toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }),
    short = (h) => (h ? months[+h.slice(5, 7) - 1] + " " + Number(h.slice(8, 10)) : "—"),
    time = (h) => (h ? short(h) + " · " + h.slice(11, 16) : "—"),
    shift = (h, v) => new Date(+date(h) + 3600000 * v).toISOString().slice(0, 19);
  const btn = (act, txt, icon = "", cls = "btn", title = txt) =>
    `<button type="button" class="${cls}" data-act="${esc(act)}" aria-label="${esc(title)}" title="${esc(title)}">${icon ? ic(icon) : ""}${txt}</button>`;
  const link = (act, txt) => btn(act, txt + " " + ic("arrow-right"), "", "link", txt),
    ib = (a, n, t) => btn(a, "", n, "iconbtn", t);
  const sel = (id, items, val, label, icon = "") =>
    `<label class="select">${icon ? ic(icon) : ""}<select aria-label="${label}" id="${id}">${items
      .map((x) => {
        let [v, t] = Array.isArray(x) ? x : [x, x];
        return `<option value="${esc(v)}" ${v == val ? "selected" : ""}>${esc(t)}</option>`;
      })
      .join("")}</select></label>`;
  const badge = (t, cls = "", ico = "") => `<span class="badge ${cls}">${ico ? ic(ico) : ""}${t}</span>`;
  const note = (h, t, w = false) =>
    `<div class="callout ${w ? "caution" : ""}">${ic(w ? "circle-alert" : "info")}<div><b>${h}</b><p>${t}</p></div></div>`;
  const row = (a, b) => `<div class="row"><span class="muted">${a}</span><b class="right">${b}</b></div>`;
  const card = (h, t, btn = "") =>
    `<section class="panel pad stack"><div class="head"><h2>${h}</h2>${btn}</div><div>${t}</div></section>`;
  const action = (act, ico, title, sub, selected = false, c = 0) =>
    `<button class="actioncard ${selected ? "selected" : ""}" data-act="${act}">${mark(ico, c)}<div class="grow"><h3>${title}</h3><p>${sub}</p></div>${ic(selected ? "circle-check" : "chevron-right")}</button>`;
  const logo =
    '<svg viewBox="0 0 34 34" aria-hidden="true"><path d="M1 22 17 13 33 22 17 31Z" fill="#94b9ff"/><path d="M1 16 17 7 33 16 17 25Z" fill="#5486ff" stroke="white" stroke-width="1.6"/><path d="M1 10 17 1 33 10 17 19Z" fill="#254fee" stroke="white" stroke-width="1.6"/></svg>';
  function art() {
    const rack = (x, y, h, c) =>
      `<g transform="translate(${x},${y})"><path fill="#dbe8ff" stroke="#96b6f9" d="M-21 0 0 -11 21 0 0 11Z"/><path fill="url(#${c})" d="M-21 0 0 11V${h + 11}L-21 ${h}Z"/><path fill="url(#side)" d="M0 11 21 0V${h}L0 ${h + 11}Z"/><path d="M-18 6 -3 14v${h - 7}L-18 ${h - 1}Z" fill="#1839ae" opacity=".64"/>${idx(Math.floor((h - 8) / 5), (i) => `<path d="M-16 ${10 + 5 * i}l11 5.7" stroke="#83c6ff" stroke-width="1.2"/><circle cx="-15" cy="${10 + 5 * i}" r="1" fill="#baf8ff"/>`).join("")}<path d="M3 13 17 5M3 17 17 9" stroke="#8aa9fc" stroke-width="1.4"/></g>`;
    return `<svg aria-hidden="true" class="art" viewBox="0 0 200 116"><defs><linearGradient id="front" x2="0" y2="1"><stop stop-color="#3268f9"/><stop offset="1" stop-color="#2140bb"/></linearGradient><linearGradient id="side" x2="1" y2=".6"><stop stop-color="#739fff"/><stop offset="1" stop-color="#dceaff"/></linearGradient></defs>
 ${idx(15, (i) => `<path d="M${i * 20 - 150} 4l220 111m${-i * 20 + 190} -111L${120 - i * 20 + 150} 115" stroke="#b2cafe" opacity=".24" fill="none" stroke-width=".6"/>`).join("")}
 <path d="M-6 48l41 21h40m-85 32 50-25 57 29 60-30 54 27M92 70l62-32h30M36 92l35-18m69 9 43-22h26" stroke="#91b5ff" fill="none" stroke-width="1.2"/>
 ${[
   [35, 69],
   [184, 38],
   [183, 61],
   [37, 92],
   [157, 75],
 ]
   .map(([x, y]) => `<circle cx="${x}" cy="${y}" r="2.3" stroke="#79a4fd" fill="white"/>`)
   .join("")}
 <path d="M34 72 104 35 170 70 100 108Z" fill="#759dfa" opacity=".18"/><path d="M42 69 100 40 158 69 100 100Z" fill="white" stroke="#a2c0ff"/>
 ${rack(76, 33, 34, "front")}${rack(121, 22, 45, "front")}${rack(98, 44, 39, "front")}</svg>`;
  }
  const views = {
    overview: ["Overview", "layout-dashboard"],
    capacity: ["Capacity", "activity"],
    trends: ["Trends", "trending-up"],
    workloads: ["Workloads", "layers"],
    jobs: ["Jobs & STCs", "server"],
    products: ["Product registrations", "layers"],
    costs: ["Cost analysis", "circle-dollar-sign"],
    scenarios: ["Optimization", "sliders-horizontal"],
    results: ["Analysis results", "server"],
    validation: ["Validation", "shield-check"],
    configuration: ["Configuration", "settings"],
    pricing: ["Costs and sources", "circle-dollar-sign"],
    jcl: ["Generate JCL", "database"],
    raw: [native ? "One-time analysis" : "Analyze SMF files", "database"],
    exports: ["Reports & export", "file-chart-column"],
    data: ["Data sources", "database"],
    ...(native ? {history: ["History", "clock"]} : {}),
    reports: ["Reports", "file-chart-column"],
  };
  let state = {
      view: "overview",
      source: 0,
      prod: -1,
      metric: "peak",
      compare: true,
      range: "day",
      bill: 1,
      search: "",
      lpar: 0,
      sort: 0,
    },
    imported,
    evidence,
    canShift = false,
    filename = "",
    reportOrigin = "",
    model,
    prevM,
    points,
    prev,
    stats,
    series,
    prior,
    chosen,
    tableRows = [],
    timer;
  const s = state;
  const names = ["z/OS", "Db2 for z/OS", "CICS TS", "IMS", "IBM MQ"],
    members = [
      [0, 1, 2, 3, 4],
      [0, 1, 3],
      [0, 2],
      [1, 4],
      [2, 3],
    ],
    rates = [72, 49, 36, 28, 22],
    parts = ["PROD01", "PROD02", "DB2A", "SYS01", "BATCH"];
  const daily = [
    [
      830, 812, 911, 987, 886, 756, 932, 1008, 875, 817, 914, 1018, 1122, 1054, 890, 925, 1089, 980, 1068, 969,
      1001, 1159, 1210, 1024, 888, 947, 1058, 1121, 1005, 1101, 1128,
    ],
    [
      830, 904, 772, 962, 979, 851, 741, 891, 974, 1059, 938, 905, 1105, 1029, 884, 954, 1056, 1102, 967, 882, 940,
      1095, 1198, 1094, 931, 857, 958, 1073, 999, 1076, 1138,
    ],
    [
      934, 964, 857, 1002, 1126, 1019, 938, 995, 1184, 1102, 1059, 953, 989, 1137, 1205, 1089, 973, 1066, 1110,
      1014, 1098, 1158, 1284, 1177, 1031, 987, 1118, 1159, 1042, 1091, 1180,
    ],
  ];
  function portfolio(m, ci) {
    const mi = ["2024-11", "2024-12", "2025-01"].indexOf(m),
      count = mi === 0 ? 720 : 744,
      cpc = ["CPC-01", "CPC-02"][ci],
      start = m + "-01T00:00:00";
    return idx(count, (i) => {
      let a = Math.floor(i / 24),
        h = i % 24,
        v = Math.round(
          daily[mi][a] *
            (ci ? 0.68 : 1) *
            (h === 14
              ? 1
              : 0.62 +
                0.28 * Math.exp(-((h - 14) ** 2) / 36) +
                0.035 * Math.sin(i * 1.12) +
                0.02 * Math.sin(i * 0.7)),
        );
      let f = [
        0.362 + 0.025 * Math.sin(a),
        0.268 + 0.018 * Math.sin(i / 8),
        0.177 + 0.015 * Math.cos(a),
        0.115 + 0.009 * Math.cos(i),
      ];
      let vals = f.map((x) => Math.round(v * x));
      vals.push(v - sum(vals));
      const lpar_means = Object.fromEntries(parts.map((p, j) => [p, vals[j]])),
        product_means = {},
        active_product_lpars = {};
      names.forEach((p, k) => {
        product_means[p] = sum(members[k].map((j) => vals[j]));
        active_product_lpars[p] = members[k].map((j) => parts[j]);
      });
      return { hour: shift(start, i), cpc, lpar_means, product_means, active_product_lpars, complete: true };
    });
  }
  const modelMonths = ["2025-01", "2024-12", "2024-11"];
  const portfolioData = {
    monthly: modelMonths.map((usage) => ({
      usage,
      expected_hours: usage === "2024-11" ? 720 : 744,
      usage_period: "calendar",
      period_start: usage + "-01T00:00:00",
    })),
    hours: modelMonths.flatMap((m) => [0, 1].flatMap((c) => portfolio(m, c))),
  };
  const cpcs = (m) => [
    ...new Set(
      m.rows
        ? m.rows.map((r) => r.cpc)
        : model.hours
            .filter((h) => h.hour >= m.period_start && h.hour < shift(m.period_start, m.expected_hours))
            .map((h) => h.cpc),
    ),
  ];
  function getHours(m) {
    if (!m) return [];
    let end = shift(m.period_start, m.expected_hours);
    return model.hours
      .filter((p) => p.cpc === s.cpc && p.hour >= m.period_start && p.hour < end)
      .sort((a, b) => a.hour.localeCompare(b.hour));
  }
  function resetSource(src) {
    if (native) library.cancelActivation();
    triage = coverageReturn = null;
    window.StudioTrends.reset();
    machines = {};
    unavailable = "";
    trendReturn = null;
    s.source = src;
    s.bill = 1;
    s.billingMonth = null;
    s.billing = {};
    s.range = "day";
    model = src === 0 ? portfolioData : src === 3 ? imported : demos[src - 1];
    if (src === 3 && historyActivity && !model.monthly.length) {
      s.m = s.cpc = stats = null;
      unavailable = "No usable SMF 70-1 intervals. Add matching capacity records to calculate MSU peaks, trends and capacity scenarios.";
      return;
    }
    s.m = model.monthly.slice().sort((a, b) => b.usage.localeCompare(a.usage))[0];
    s.cpc = cpcs(s.m)[0];
    s.view = "overview";
    resetSelection();
  }
  function resetSelection() {
    points = getHours(s.m);
    s.mPrev = model.monthly.find((m) => m.usage === shift(s.m.usage + "-01T00:00:00", -1).slice(0, 7));
    prev = getHours(s.mPrev);
    s.products = [
      ...new Set([
        ...points.flatMap((p) => Object.keys(p.product_means)),
        ...(s.m.rows || []).filter((r) => r.cpc === s.cpc && r.product != null).map((r) => r.product),
      ]),
    ];
    if (s.range === "month" && !prev.length) s.range = "day";
    s.prod = -1;
    s.evidenceLpar = null;
    s.lpar = 0;
    s.search = "";
    s.metric = "peak";
    s.sort = 0;
    s.chosen = null;
    s.limit = null;
    s.advisor = null;
  }
  function exclusion(point, product) {
    const decisions = point?.product_exclusions;
    return decisions && Object.hasOwn(decisions, product) ? decisions[product] : null;
  }
  function reading(p, k = -1) {
    if (!p?.complete) return null;
    if (k < 0) {
      const terms = Object.values(p.lpar_means);
      return terms.length ? sum(terms.map(Number)) : null;
    }
    const n = s.products[k];
    if (!Object.hasOwn(p.product_means, n)) return null;
    const decision = exclusion(p, n);
    const members = decision ? decision.eligible_lpars : p.active_product_lpars?.[n];
    return decision?.status !== "excluded" && Array.isArray(members) ? Number(p.product_means[n]) : null;
  }
  function active(p, k) {
    if (reading(p, k) == null) return [];
    let n = s.products[k],
      roster =
        k < 0 ? Object.keys(p.lpar_means) : exclusion(p, n)?.eligible_lpars || p.active_product_lpars[n] || [];
    return roster.map((id) => ({ id, v: Number(p.lpar_means[id]) })).sort((a, b) => b.v - a.v);
  }
  function level(ps, k = -1) {
    const valid = ps.filter((p) => reading(p, k) != null);
    // Monthly report rows preserve the engine's exact decimal ranking. Comparing
    // rounded chart values can both create and lose ties (0.1 + 0.2 versus 0.3).
    const month = ps === points ? s.m : ps === prev ? s.mPrev : null;
    const product = s.products[k] ?? null;
    const row = month?.rows?.find((r) => r.cpc === s.cpc && r.product === product);
    const [sourceMax, times] = row?.levels?.[0] ?? [];
    const tied = times && new Set(times);
    const max =
      sourceMax != null ? Number(sourceMax) : valid.length ? Math.max(...valid.map((p) => reading(p, k))) : null;
    return {
      max,
      sourceMax: sourceMax ?? max,
      peaks: valid.filter((p) => (tied ? tied.has(p.hour) : reading(p, k) === max)),
      n: valid.length,
      mean: valid.length ? sum(valid.map((p) => reading(p, k))) / valid.length : null,
    };
  }
  function productStats(ps) {
    return s.products.map((name, k) => {
      let v = level(ps, k);
      return { name, k, ...v, cost: s.source === 0 && v.max != null ? v.max * rates[k] : null };
    });
  }
  function calc() {
    const k = (["overview", "data", "reports"].includes(s.view) || (s.view === "costs" && s.source !== 3)) ? -1 : s.prod;
    stats = level(points, k);
    chosen = points.find((p) => p.hour === s.chosen && reading(p, k) != null) || stats.peaks[0];
    tableRows = productStats(points);
    prevM = productStats(prev);
  }
  function comparable(current, prior) {
    return current.n === s.m.expected_hours && prior.n === s.mPrev?.expected_hours;
  }
  function delta(a, b, caption = "", cost = false) {
    if (a == null || !b) return "";
    let n = (100 * (a - b)) / b;
    return (
      badge(
        n === 0 ? "No change" : fmt(Math.abs(n), 1) + "%",
        n > 0 ? (cost ? "warn" : "up") : n < 0 ? (cost ? "up" : "neutral") : "neutral",
        n > 0 ? "arrow-up-right" : n < 0 ? "arrow-down-right" : "",
      ) + caption
    );
  }
  const coverage = (n = stats.n) => fmt(n) + " of " + fmt(s.m.expected_hours) + " hours";
  const allCost = (rows) =>
    s.source === 0 && rows.length && rows[0].cost != null ? sum(rows.map((p) => p.cost)) : null;
  const sourceNames = ["Portfolio demo", "BENCH demo", "SMF demo · 4 hours", "Local report"];
  // Existing bookmarks address the live analysis tools. Keep dashboard paths distinct.
  const tools = {results: "overview", raw: native ? "advanced" : "analyze", jcl: "jcl", validation: "validation",
    configuration: "configuration", pricing: "costs", exports: "reports"};
  const toolGroups = [["data", "jcl", ...(native ? [] : ["raw"])], ["configuration", "pricing"], ["reports", "exports"]];
  function toolNav() {
    const group = toolGroups.find(keys => keys.includes(s.view));
    if (!group) return "";
    return '<nav class="tool-nav" aria-label="Related tools">' + group.map(key => {
      const action = ["raw", "pricing", "exports"].includes(key) ? key : "nav:" + key;
      const label = key === "reports" ? "Report summaries" : views[key][0];
      return `<button data-act="${action}" ${s.view === key ? 'aria-current="page"' : ""}>${esc(label)}</button>`;
    }).join("") + "</nav>";
  }
  // The SMF run and its exports stay available while exploring a dashboard demo.
  let runLabel = ["No analysis", "Empty"];
  function dashboardLabel() {
    return unavailable && historyActivity ? "History · Activity only" : unavailable ? "No monthly data" : sourceNames[s.source];
  }
  function sourceControl() {
    const tool = tools[s.view];
    const [label, compact] = tool ? runLabel :
      [dashboardLabel(), unavailable && historyActivity ? "History" : unavailable ? "No data" : s.source === 3 ? "Local" : "Demo"];
    const demo = tool ? compact === "Demo" : !unavailable && s.source !== 3;
    const content = ic(demo ? "flask-conical" : "hard-drive") +
      `<span class="hide-m">${label}</span><span class="mnav" style="font-size:12px;letter-spacing:0">${compact}</span>`;
    return tool ? `<span class="source flex" title="Analysis results">${content}</span>` :
      `<button class="source flex" data-act="switch" title="Switch data source">${content}${ic("chevron-down")}</button>`;
  }
  const narrow = matchMedia("(max-width: 1000px)");
  let drawerOpener = null;
  function syncDrawer() {
    const open = Boolean(drawerOpener);
    host.classList.toggle("show", open);
    $("#workspace").inert = open;
    for (const button of all('#bar [data-act="toggle"]')) {
      button.setAttribute("aria-controls", "rail");
      button.setAttribute("aria-expanded", String(narrow.matches ? open : !host.classList.contains("fold")));
    }
    if (open) $('#rail [aria-current="page"]').focus();
  }
  function closeDrawer(restore = false) {
    if (!drawerOpener) return;
    const opener = drawerOpener;
    drawerOpener = null;
    syncDrawer();
    if (restore) opener.focus({preventScroll: true});
  }
  narrow.addEventListener("change", () => {
    drawerOpener = null;
    syncDrawer();
  });
  function chrome() {
    const fromBottom = drawerOpener?.closest(".bottombar");
    const current = native && s.view === "raw" ? "history" :
      toolGroups.find(keys => keys.includes(s.view))?.[0] || s.view;
    const nav = (key, label) =>
      `<button class="navbtn" data-act="nav:${key}" title="${views[key][0]}" aria-label="${views[key][0]}" ${current === key ? 'aria-current="page"' : ""}>${ic(views[key][1])}<span>${label || views[key][0]}</span></button>`;
    $("#rail").innerHTML =
      `<button class="brand" data-act="nav:overview" aria-label="Cost Analyzer home">${logo}<span>Cost Analyzer</span></button><nav><div class="group">WORKSPACE</div>${["overview", "capacity", "trends", "workloads", ...(s.source === 3 ? ["jobs"] : []), ...(s.source === 3 && historyActivity ? ["products"] : []), "costs", "scenarios", "results"].map((k) => nav(k)).join("")}<div class="group">MANAGE</div>${nav("data")}${nav("configuration")}${nav("validation")}${native ? nav("history") : ""}${nav("reports")}</nav><div class="railbase"><button class="local" data-act="privacy">${art()}<div class="flex"><i class="dot" style="--dot:#17ad87"></i><b>${native ? "Local Python" : "Local processing"}</b></div><div class="small">Files stay on this device</div></button>${btn("help", "<span>Help & guide</span>", "circle-help", "navbtn", "Help & guide")}${btn("settings", "<span>Display settings</span>", "settings", "navbtn", "Display settings")}</div>`;
    if (session) $("#rail .railbase").append(session.cloneNode(true));
    $("#bar").innerHTML =
      `<div class="flex">${ib("toggle", "panel-left", "Toggle navigation")}<div class="mnav flex">${logo}Cost Analyzer</div><div class="crumb flex"><span class="divider"></span>Workspace ${ic("chevron-right")}<b>${views[s.view][0]}</b></div></div>
 <div class="flex">${sourceControl()}<span class="divider"></span>${btn("import", native ? "Open report" : "Load data", "upload", native ? "btn" : "btn primary")}</div>
 <div class="bottombar">${["overview", "capacity", "costs", "reports"].map((k) => nav(k, k === "costs" ? "Costs" : null)).join("")}${btn("toggle", "More", "menu", "", "More")}</div>`;
    // A background analysis can refresh the header while the drawer is open.
    if (drawerOpener) drawerOpener = $(fromBottom ? '.bottombar [data-act="toggle"]' : '#bar [data-act="toggle"]');
    syncDrawer();
  }
  function heading(title, desc = "") {
    const months = model.monthly
      .map((m) => [m.usage, longMonth(m.usage)])
      .sort()
      .reverse();
    return `<div class="heading"><div><h1>${title}</h1>${desc ? "<p>" + desc + "</p>" : ""}</div><div class="cluster filters">${sel("cpc", cpcs(s.m), s.cpc, "Central processor complex", "server")}${sel("month", months, s.m.usage, "Usage month", "calendar-days")}${s.view === "trends" ? scopeSelect() : ""}${btn("export", "Export", "download")}</div></div><p class="sourceprint" hidden>${sourceNames[s.source]} · ${esc(s.cpc)} · ${longMonth(s.m.usage)} · ${coverage()} · ${s.source === 0 ? "Illustrative estimates only" : "Observed usage only"}</p>`;
  }
  function aggregate(ps, k, metric) {
    let map = new Map();
    for (const p of ps) {
      let d = metric === "hour" ? p.hour : day(p.hour);
      if (!map.has(d)) map.set(d, []);
      map.get(d).push(p);
    }
    return [...map].map(([d, g]) => {
      let m = level(g, k);
      return { d, h: m.peaks[0]?.hour || g[0].hour, v: metric === "avg" ? m.mean : m.max };
    });
  }
  function curve(coords) {
    return coords
      .map(([x, y], i) => {
        if (!i) return "M" + x + "," + y;
        const [a, b] = coords[i - 1];
        let dx = (x - a) * 0.38;
        return "C" + (a + dx) + "," + b + " " + (x - dx) + "," + y + " " + x + "," + y;
      })
      .join(" ");
  }
  function spark(arr, c = 0, id = "spark", bars = false) {
    const valid = arr.filter((v) => v != null);
    if (valid.length < 2 || valid.length !== arr.length) return "";
    const min = Math.min(...valid),
      max = Math.max(...valid),
      color = colors[c],
      pts = valid.map((v, i) => [
        (i * 96) / (valid.length - 1),
        max === min ? 20 : 31 - ((v - min) / (max - min)) * 25,
      ]),
      path = curve(pts);
    return `<svg viewBox="-2 0 100 40" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop stop-color="${color}" stop-opacity=".22"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>${bars ? pts.map(([x, y]) => `<rect x="${x - 2}" y="${y * 0.78}" width="4.4" height="${36 - y * 0.78}" rx="1.5" fill="${color}" opacity=".75"/>`).join("") : `<path d="${path}L96 40H0Z" fill="url(#${id})"/><path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`}</svg>`;
  }
  function kpi(title, value, u, foot, ico, c, action, sp = "") {
    return `<button class="kpi" data-act="${action}"><div class="flex label">${mark(ico, c)}${title}</div><div class="value ${value.length > 9 ? "long" : ""}">${value}${u ? '<span class="unit">' + u + "</span>" : ""}</div><div class="flex kfoot">${foot}</div>${sp ? '<div class="spark">' + sp + "</div>" : ""}</button>`;
  }
  function coveragePanel() {
    if (s.source !== 3) return "";
    return triage?.render() ?? `<section id="coverage" class="panel pad cluster between">
      <div><h2>Usage coverage</h2><p class="small">Compare CPCs and products across months and investigate gaps.</p></div>
      ${btn("coverageToggle", "Review coverage", "", "btn compact")}</section>`;
  }
  function coverageAction(action, value) {
    triage ??= StudioCoverage(model, {esc, btn, sel, shift, inspect(month, cpc, product, hour) {
      coverageReturn = {month: s.m, cpc: s.cpc};
      s.m = month;
      s.cpc = cpc;
      resetSelection();
      s.prod = s.products.indexOf(product);
      s.chosen = hour;
      go("capacity");
    }});
    if (action === "coverageBack") {
      s.m = coverageReturn.month;
      s.cpc = coverageReturn.cpc;
      resetSelection();
      go("overview");
    } else {
      triage.act(action, value);
      if (action === "coverageJump") return;
      $("#coverage").outerHTML = triage.render();
    }
    const target = $("#" + action) ?? $("#coverage-inspector") ?? $('[data-act="coverageToggle"]');
    target.focus({preventScroll: true});
    target.scrollIntoView({block: "nearest"});
  }
  function loadSMF() {
    return native ? '<section class="panel pad between cluster">' +
      btn("nav:history", "Load SMF files", "upload", "btn primary") +
      '<span class="small">Inspect files or analyze saved History. No site model required.</span></section>' : "";
  }
  function overview() {
    const before = level(prev),
      n = stats.n,
      tot = s.m.expected_hours,
      full = n === tot,
      cost = allCost(tableRows),
      last = allCost(prevM),
      peaks = aggregate(points, -1, "peak").map((p) => p.v),
      avg = aggregate(points, -1, "avg").map((p) => p.v),
      count = full ? 100 : Math.floor((n / tot) * 1000) / 10;
    const monthlyCost =
      s.source === 0
        ? peaks.map((_, i) =>
            sum(tableRows.map((r) => level(points.slice(i * 24, i * 24 + 24), r.k).max * rates[r.k])),
          )
        : [];
    const change = (a, b, alt) =>
      comparable(stats, before) && b ? delta(a, b, " vs " + monthName(s.mPrev.usage)) : alt;
    return (
      heading(
        "Monthly overview",
        s.source === 3
          ? reportOrigin + " · " + esc(filename)
          : "Synthetic data · " + (s.source === 0 ? "Illustrative USD rates" : "Usage example"),
      ) +
      loadSMF() +
      (s.source === 3 ? historyActivity ? historySummary() : localEvidence().summary() : "") +
      (!full
        ? note(
            "Partial month · " + coverage(),
            `${points.length} hours in the model, ${tot - points.length} outside it and ${points.length - n} unavailable inside it. The observed peak may be lower than the full month’s peak.`,
            true,
          )
        : "") +
      coveragePanel() +
      `<div class="kpis">
 ${kpi("Peak usage", fmt(stats.max), "MSU", change(stats.max, before.max, time(chosen?.hour)), "activity", 0, "peak", spark(peaks.slice(-17), 0, "a"))}
 ${kpi("Average usage", fmt(stats.mean == null ? null : s.source === 0 ? Math.round(stats.mean) : stats.mean, 1), "MSU", change(stats.mean, before.mean, "Across observed hours"), "chart-column", 1, "average", spark(avg.slice(-17), 1, "b"))}
 ${kpi("Estimated cost", cost == null ? "Unavailable" : money(cost), "", cost == null ? (s.source === 2 ? "MVM · no estimate" : "No linked pricing") : last && comparable(stats, before) ? delta(cost, last, " vs " + monthName(s.mPrev.usage), true) : "Illustrative rates", "wallet", 2, "nav:costs", cost ? spark(monthlyCost.slice(-17), 2, "c") : "")}
 ${kpi(
   "Data coverage",
   fmt(count, 1) + "%",
   "",
   badge(full ? "Complete" : "Partial", full ? "up" : "warn") + " " + fmt(n) + " / " + fmt(tot) + " hrs",
   "shield-check",
   full ? 0 : 3,
   "coverage",
   full
     ? spark(
         idx(15, () => 1),
         0,
         "d",
         true,
       )
     : "",
 )}
 </div><div class="grid">${chartPanel(-1)}${donutPanel(stats.peaks[0], -1)}</div>${productsTable()}`
    );
  }
  function chartPanel(k) {
    const metric = s.metric,
      ex = points.length && day(points[0].hour) === day(points.at(-1).hour),
      mode = ex ? "hour" : metric;
    series = aggregate(points, k, mode);
    prior = mode !== "hour" ? aggregate(prev, k, mode) : [];
    return `<section class="panel pad chartpanel"><div class="head"><div class="flex"><h2>Capacity trend</h2>${ib("measure", "info", "How is usage measured?")}</div>${
      ex
        ? badge("Hourly · MSU", "neutral")
        : sel(
            "metric",
            [
              ["peak", "Daily peak"],
              ["avg", "Daily average"],
              ["hour", "Hourly"],
            ],
            mode,
            "Chart measure",
          )
    }</div>
 <div class="legend"><span class="flex"><i class="line"></i>${monthName(s.m.usage)} · MSU</span>${prior.length ? `<button data-act="compare" aria-pressed="${s.compare}"><i class="line dashed"></i>${monthName(s.mPrev.usage)}</button>` : ""}</div>
 <div class="plot" role="group" aria-label="Usage timeline. Use arrow keys and Enter to inspect a time." tabindex="0"></div>
 <div class="between footlink"><span class="caption">${mode === "avg" ? "Select a day to inspect its peak" : stats.max != null ? "Peak · " + time(stats.peaks[0].hour) + (stats.peaks.length > 1 ? " · " + stats.peaks.length + " ties" : "") : "No measured peak"}</span>${link("nav:trends", "Trends")}${link("peak", "Explore peak")}</div></section>`;
  }
  let cursor = 0;
  function draw() {
    const el = $(".plot");
    if (!el) return;
    if (!series.length) {
      el.textContent = "No measured hours for this selection.";
      return;
    }
    const w = el.clientWidth,
      h = el.clientHeight;
    if (!w || !h) return;
    const vals = [...series, ...(s.compare ? prior : [])].map((p) => p.v).filter((v) => v != null);
    if (!vals.length) {
      el.innerHTML = '<p class="empty">No measured hours for this selection.</p>';
      return;
    }
    let min = Math.min(...vals),
      max = Math.max(...vals),
      step = Math.max((max - min) / 3.8, max * 0.035, 0.1),
      mag = 10 ** Math.floor(Math.log10(step));
    step = ([1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((k) => k * mag >= step) || 10) * mag;
    let lo = Math.max(0, Math.floor(min / step) * step),
      hi = Math.max(lo + step * 3, Math.ceil(max / step) * step);
    if (max - lo < step) lo = Math.max(0, lo - 2 * step);
    const l = hi >= 10000 ? 53 : 42,
      r = 15,
      b = h - 30,
      t = 30,
      len = series.length;
    const x = (i) => l + (len === 1 ? 0.5 : i / (len - 1)) * (w - l - r),
      y = (v) => b - ((b - t) * (v - lo)) / (hi - lo);
    let a = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="area" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#366bff" stop-opacity=".24"/><stop offset="1" stop-color="#477cff" stop-opacity=".01"/></linearGradient></defs>`;
    for (let i = 0; i <= Math.round((hi - lo) / step); i++) {
      let v = lo + i * step;
      a += `<path d="M${l} ${y(v)}H${w - r}" stroke="#dce4f0" stroke-dasharray="3 4"/><text x="${l - 10}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`;
    }
    let cnt = Math.min(len, Math.max(3, Math.min(7, Math.floor(w / 82))));
    for (let j = 0; j < cnt; j++) {
      const i = Math.round((j * (len - 1)) / (cnt - 1 || 1)),
        v = series[i];
      a += `<text x="${x(i)}" y="${h - 5}" text-anchor="${i === len - 1 ? "end" : "middle"}">${day(series[0].h) === day(series.at(-1).h) ? v.h.slice(11, 16) : short(v.h)}</text>`;
    }
    const line = (arr, old) => {
      let pts = [];
      function finish() {
        if (!pts.length) return;
        const d = curve(pts);
        if (!old) a += `<path d="${d} L${pts.at(-1)[0]} ${b}H${pts[0][0]}Z" fill="url(#area)"/>`;
        a += `<path d="${d}" fill="none" stroke="${old ? "#a7b9d9" : "#315ffd"}" stroke-width="${old ? "2" : "2.7"}" stroke-linecap="round" ${old ? 'stroke-dasharray="5 5"' : ""}/>`;
        if (pts.length === 1) a += `<circle cx="${pts[0][0]}" cy="${pts[0][1]}" r="3" fill="#315ffd"/>`;
        pts = [];
      }
      arr.slice(0, len).forEach((p, i) => {
        if (p.v == null || (i && shift(arr[i - 1].h, p.d.length > 10 ? 1 : 24).slice(0, p.d.length) !== p.d))
          finish();
        if (p.v != null) pts.push([x(i), y(p.v)]);
      });
      finish();
    };
    if (s.compare) line(prior, true);
    line(series, false);
    let p = series.reduce((j, v, i) => (v.v != null && (j < 0 || v.v > series[j].v) ? i : j), -1);
    const highlight = s.view === "capacity" ? chosen : s.metric !== "avg" && stats.peaks[0];
    if (highlight) {
      let hit = series.findIndex((z) => highlight.hour.startsWith(z.d));
      if (hit !== -1) p = hit;
    }
    cursor = Math.max(0, p);
    if (p >= 0) {
      let px = x(p),
        py = y(series[p].v),
        label = fmt(series[p].v) + " MSU",
        ww = label.length * 7 + 17,
        bx = Math.min(w - ww, Math.max(l - 5, px - ww / 2)),
        by = Math.max(0, py - 39);
      a += `<path d="M${px} ${py}V${b}" stroke="#7196ff" stroke-dasharray="4 4"/><circle cx="${px}" cy="${py}" r="10" fill="#315ffd21"/><circle cx="${px}" cy="${py}" r="5.3" stroke="white" stroke-width="2" fill="#315ffd"/><g transform="translate(${bx},${by})"><rect width="${ww}" height="25" rx="6" fill="#1b3156"/><text class="peak-tag" y="17" x="${ww / 2}" text-anchor="middle">${label}</text></g>`;
    }
    el.innerHTML =
      a + '<path id="cross" stroke="#7a8eb5" stroke-dasharray="3 3"/></svg><div class="tip" hidden></div>';
    const tip = el.querySelector(".tip"),
      cross = el.querySelector("#cross");
    const show = (i) => {
      cursor = Math.max(0, Math.min(len - 1, i));
      let v = series[cursor],
        o = prior[cursor];
      tip.hidden = false;
      tip.innerHTML =
        "<b>" +
        (v.d.length > 10 ? time(v.h) : short(v.h)) +
        "</b> · " +
        (v.v == null ? "Unavailable" : fmt(v.v) + " MSU") +
        (s.compare && o ? "<br><small>" + short(o.h) + " · " + fmt(o.v) + " MSU</small>" : "");
      tip.style.left = Math.max(83, Math.min(w - 83, x(cursor))) + "px";
      tip.style.top = (y(v.v ?? lo) > 94 ? y(v.v ?? lo) - 72 : y(v.v ?? lo) + 13) + "px";
      cross.setAttribute("d", "M" + x(cursor) + " " + t + "V" + b);
    };
    const inspect = () => {
      let a = series[cursor];
      if (a?.v == null) return toast("No measured value for this time.");
      s.chosen = a.h;
      if (s.view === "overview") s.prod = -1;
      go("capacity");
    };
    el.style.cursor = "crosshair";
    el.onpointermove = (e) =>
      show(Math.round(((e.clientX - el.getBoundingClientRect().left - l) / (w - l - r)) * (len - 1)));
    el.onpointerleave = el.onblur = () => {
      tip.hidden = true;
      cross.removeAttribute("d");
    };
    el.onclick = (e) => {
      el.onpointermove(e);
      inspect();
    };
    el.onkeydown = (e) => {
      if (e.key === "Enter") inspect();
      if (e.key.startsWith("Arrow")) {
        e.preventDefault();
        show(cursor + (["ArrowRight", "ArrowUp"].includes(e.key) ? 1 : -1));
      }
    };
  }
  function donutPanel(p, k) {
    if (reading(p, k) == null) return card("Peak contributors", "<p>No measured hours for this selection.</p>");
    const items = active(p, k),
      total = reading(p, k),
      display =
        items.length <= 5
          ? items
          : [
              ...items.slice(0, 4),
              { id: "Other (" + (items.length - 4) + ")", v: sum(items.slice(4).map((a) => a.v)) },
            ];
    let off = 0;
    const arcs = display
      .map((r, i) => {
        const pct = total ? (r.v / total) * 100 : 0,
          part = `<circle cx="80" cy="80" r="68" pathLength="100" stroke="${colors[i]}" stroke-dasharray="${Math.max(0, pct - (display.length > 1 ? 0.65 : 0))} 100" stroke-dashoffset="-${off}" />`;
        off += pct;
        return part;
      })
      .join("");
    return `<section class="panel pad ringpanel"><div class="head"><div class="flex"><h2>${k < 0 && s.view === "overview" ? "Peak contributors" : "LPAR contributions"}</h2>${ib("share", "info", "How are shares calculated?")}</div></div>
 <div class="small" style="margin-top:7px">${time(p?.hour)} · Site time</div>
 <div class="ringgroup"><div class="donut"><svg viewBox="0 0 160 160"><g fill="none" stroke-width="19" transform="rotate(-90 80 80)"><circle cx="80" cy="80" r="68" stroke="#eff3fa"/>${arcs}</g></svg><div class="total" style="font-size:${fmt(total).length > 7 ? "14px" : ""}">${fmt(total)}<span class="unit">MSU</span></div></div>
 <div class="grow">${display.map((r, i) => `<button class="dotrow flex" data-act="inspect:${i}" title="${esc(r.id)} · ${fmt(r.v)} MSU"><i class="dot" style="--dot:${colors[i]}"></i><span class="grow">${esc(r.id)}</span><b>${total ? fmt((100 * r.v) / total, 1) + "%" : "—"}</b></button>`).join("") || "<p>No active LPARs</p>"}</div></div>
 <div class="chartnote">${items.length && total ? `<strong>${esc(items[0].id)}</strong> contributed ${fmt(items[0].v)} of ${fmt(total)} MSU at this hour.` : "No positive usage at this hour."}</div>
 <div class="between footlink"><span class="caption">${items.length} contributing LPARs</span>${link("allparts", "View breakdown")}</div></section>`;
  }
  function productsTable() {
    const order = [...tableRows].sort((a, b) =>
      s.sort === 1
        ? a.name.localeCompare(b.name)
        : s.sort === 2
          ? (b.cost || 0) - (a.cost || 0)
          : (b.max ?? -1) - (a.max ?? -1),
    );
    const cols = ["Product", "Peak MSU", "Peak time", "Trend", "Estimated cost", "vs prior month"];
    return `<section class="panel"><div class="head tablehead"><div class="flex"><h2>Software products</h2>${badge(String(order.length), "neutral")}</div>
 <div class="cluster"><label class="search">${ic("search")}<input type="search" id="query" aria-label="Find a product" placeholder="Find a product" value="${esc(s.search)}"></label>${ib("sort", "list-filter", "Sort products")}</div></div>
 <div class="scroll"><table class="responsive"><thead><tr>${cols.map((c) => "<th>" + c + "</th>").join("")}<th class="go"></th></tr></thead><tbody id="prodrows">${order
   .map((r) => {
     let col = [0, 1, 2, 3, 5][r.k % 5],
       v = prevM[r.k];
     return `<tr data-index="${r.k}" data-act="prod:${r.k}"><td><div class="flex">${mark(["server", "database", "boxes", "layers", "workflow"][r.k % 5], col)}<button class="name">${esc(r.name)}</button></div></td><td data-label="Peak MSU"><b>${fmt(r.max)}</b></td><td data-label="Peak time">${time(r.peaks[0]?.hour)}${r.peaks.length > 1 ? " +" + (r.peaks.length - 1) : ""}</td><td class="trend"><div class="mini">${spark(
       aggregate(points, r.k, points.length < 24 ? "hour" : "peak")
         .map((p) => p.v)
         .slice(-18),
       col,
       "row" + r.k,
     )}</div></td><td data-label="Estimated cost">${r.cost == null ? '<span class="small">' + (s.source === 2 ? "MVM · withheld" : "No linked rate") + "</span>" : money(r.cost)}</td><td data-label="Cost vs prior month">${(comparable(r, v) && delta(r.cost, v.cost, "", true)) || "—"}</td><td class="go">${ic("chevron-right")}</td></tr>`;
   })
   .join("")}</tbody></table><p id="nomatch" class="empty" hidden>No matching products in this report.</p></div>
 <p class="small" style="padding:13px 21px;border-top:1px solid var(--line)">Products can share LPARs. Their peaks cannot be added. ${s.source === 0 ? "Estimates use illustrative USD rates." : "No product charges are inferred from usage."}</p></section>`;
  }
  function scopeSelect() {
    return sel(
      "scope",
      [[-1, "Whole CPC"], ...s.products.map((n, k) => [k, n])],
      s.prod,
      "Product or whole CPC",
      "layers",
    );
  }
  const scopeName = () => (s.prod < 0 ? "Whole CPC" : s.products[s.prod]);
  function scopeBar(extra = "") {
    return `<div class="panel pad between cluster"><div class="cluster">${scopeSelect()}${extra}</div><span class="small">${coverage()} · Site time ${stats.n < s.m.expected_hours ? badge("Partial", "warn") : ""}</span></div>`;
  }
  function hourSelect() {
    const p = points.filter((q) => reading(q, s.prod) != null);
    if (!p.length) return badge("No hours", "warn");
    const days = [...new Set(p.map((q) => day(q.hour)))],
      same = p.filter((q) => day(q.hour) === day(chosen.hour));
    return (
      sel(
        "day",
        days.map((d) => [d, short(d)]),
        day(chosen.hour),
        "Day",
        "calendar-days",
      ) +
      sel(
        "hour",
        same.map((q) => [q.hour, q.hour.slice(11, 16)]),
        chosen.hour,
        "Hour",
        "clock",
      )
    );
  }
  const hourOptions = () =>
    stats.peaks.length > 1
      ? sel(
          "tied",
          [["", "Peak hours (" + stats.peaks.length + ")"], ...stats.peaks.map((q) => [q.hour, time(q.hour)])],
          "",
          "Jump to a peak hour",
        )
      : btn("peak", "Go to peak", "trending-up", "btn compact");
  const tone = (n) => (n === null ? "neutral" : n > 0 ? "warn" : n < 0 ? "up" : "neutral");
  function localEvidence() {
    return StudioEvidence({s, chosen, evidence, historyActivity, tableRows, stats, native, members: active(chosen, s.prod), esc, note, card, row,
      sel, btn, link, heading, hourSelect, scopeBar, scopeName, views, fmt});
  }
  function capacity() {
    let top = heading("Capacity explorer") + scopeBar(hourSelect() + hourOptions());
    if (coverageReturn) top += btn("coverageBack", "Back to coverage queue");
    if (trendReturn?.machines) top += link("nav:trends", "Back to CPC comparison");
    if (s.source === 3) top += localEvidence().context();
    if (!chosen)
      return (
        top +
        note("No measured hours", "Check the model and registration evidence for the selected product.", true)
      );
    const comparisonHour = shift(chosen.hour, s.range === "week" ? -168 : s.range === "day" ? -24 : -1);
    const p = chosen,
      k = s.prod,
      v = reading(p, k),
      vs =
        s.range === "month"
          ? level(prev, k).peaks[0]
          : (points.find((q) => q.hour === comparisonHour) ?? prev.find((q) => q.hour === comparisonHour)),
      { guide, detail, change } = StudioInvestigation.inspect({ model, s, stats, chosen, vs, shift, sel, esc, btn, time }),
      exact = StudioInvestigation.label,
      before = change?.before == null ? null : Number(change.before),
      delta = before == null ? null : Number(change.change),
      differences = new Map(change?.rows?.map(([id, , , diff]) => [id, diff])),
      nowParts = active(p, k),
      priorParts = active(vs, k);
    // EXCLUDE89 can remove an active partition's contribution without a change
    // in its measured load. Distinguish model eligibility from activity.
    const decision = (point) => (k < 0 ? null : exclusion(point, s.products[k]));
    const currentDecision = decision(p),
      previousDecision = decision(vs);
    const excluded = new Set(currentDecision?.withheld_active_lpars ?? []);
    const priorExcluded = new Set(previousDecision?.withheld_active_lpars ?? []);
    const names = [
      ...new Set([...nowParts.map((z) => z.id), ...priorParts.map((z) => z.id), ...excluded, ...priorExcluded]),
    ];
    let rows = names
      .map((id) => {
        let a = nowParts.find((x) => x.id === id),
          b = priorParts.find((x) => x.id === id);
        return {
          id,
          now: a?.v ?? 0,
          old: b?.v ?? 0,
          change: before == null ? null : differences.get(id) ?? "0",
          diff: before == null ? null : Number(differences.get(id) ?? 0),
          member: a != null,
          former: b != null,
        };
      })
      .sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff) || b.now - a.now);
    const interval =
      s.range === "month" ? "prior peak" : s.range === "week" ? "the previous week" : s.range === "day" ? "the previous day" : "the previous hour";
    const same = rows.length > 1 && rows.every((x) => x.change === rows[0].change);
    let narrative =
      before == null && s.range === "month"
        ? "No prior peak for this product."
        : before == null
          ? "No measurement for " +
            time(comparisonHour) +
            ". " +
            (s.range === "day" ? "Try the previous hour or a different date." : "Select another hour.")
          : !delta
            ? "Total usage was unchanged. Individual LPARs can still move."
            : same
              ? "All " + rows.length + " LPARs changed by " + exact(rows[0].change) + " MSU each."
              : rows.length
                ? "Largest movement · " + esc(rows[0].id) + " (" + exact(rows[0].change) + " MSU)."
                : "No contributing LPARs.";
    if (change?.reason && reading(vs, k) != null) {
      narrative = "Cannot verify totals at source precision and partition order.";
    } else if (currentDecision?.status === "partial" || previousDecision?.status === "partial") {
      narrative =
        "Partial exclusion · EXCLUDE89 withholds active LPARs. Changes compare eligible contributions only.";
    } else if (previousDecision?.status === "excluded") {
      narrative = "The model excluded this product at the comparison hour.";
    }
    return (
      top +
      `<section class="panel pad stack" id="comparison"><div class="head"><h2>What changed?</h2>${sel("range", [["hour", "Previous hour"], ["day", "Same hour yesterday"], ["week", "Same hour last week"], ...(prev.length ? [["month", "Prior month peak"]] : [])], s.range, "Comparison period")}</div>
 <div class="cluster"><span class="big">${change?.after ? exact(change.after) : fmt(v)} MSU</span>${before == null ? badge("No comparison", "neutral") : badge(exact(change.change) + " MSU", tone(delta))}<span class="muted">${time(p.hour)} ${before == null ? "" : "vs " + exact(change.before) + " MSU on " + time(vs.hour) + (vs.hour.slice(0, 4) === p.hour.slice(0, 4) ? "" : " · " + vs.hour.slice(0, 4))}</span></div>
 ${s.range === "month" && s.source === 0 && k >= 0 && before != null && v === stats.max ? `<div class="chartnote"><b>${signed(delta * rates[k])} USD</b> in estimated cost · ${signed(delta)} MSU at ${money(rates[k])} per MSU. ${link("nav:costs", "Back to cost analysis")}</div>` : ""}
 <div class="between cluster"><span>${narrative}</span>${link("allparts", "Explain by LPAR")}
 ${s.source === 3 ? "" : link("nav:workloads", "Workloads")}</div>
 ${guide}</section>${detail}
 <div class="grid">${chartPanel(k)}${donutPanel(p, k)}</div>
 <section class="panel" id="partlist"><div class="tablehead head"><h2>LPAR breakdown</h2>${s.source === 3 ? "" : btn("nav:scenarios", "Test a reduction", "sliders-horizontal", "btn compact")}</div>
 <div class="scroll"><table class="responsive"><thead><tr><th>LPAR</th><th>Selected hour</th><th>From ${interval}</th><th>Change</th><th>Share</th></tr></thead><tbody>${rows
   .map(
     (x, i) =>
       `<tr><td><div class="flex"><i class="dot" style="--dot:${
         colors[
           nowParts.findIndex((o) => o.id === x.id) < 0
             ? 7
             : Math.min(
                 4,
                 nowParts.findIndex((o) => o.id === x.id),
               )
         ]
       }"></i><b>${esc(x.id)}</b></div></td><td data-label="Selected hour">${excluded.has(x.id) ? "Excluded by model" : x.member ? fmt(x.now) + " MSU" : "Inactive"}</td><td data-label="From ${interval}">${priorExcluded.has(x.id) ? "Excluded by model" : before == null ? "—" : x.former ? fmt(x.old) + " MSU" : "Inactive"}</td><td data-label="Change">${badge(x.change == null ? "—" : exact(x.change), tone(x.diff))}</td><td data-label="Share">${v ? fmt((x.now / v) * 100, 1) + "%" : "—"}</td></tr>`,
   )
   .join("")}</tbody></table></div>
 <p class="small pad">Each row measures the contribution to ${esc(scopeName())} during the selected hour. Inactive partitions contribute zero to that product. Unavailable comparisons are marked with a dash.</p></section>`
    );
  }
  const families = {
    workloads: {
      title: "Workloads", source: "SMF 72-3",
      description: "Use GP seconds to compare general processor time derived from SMF 72-3. TCB and SRB measure WLM service units (SU). Keep these measures separate from capacity MSU. Older imports and incomplete records may lack GP seconds (—). Totals include only service classes because report classes can describe the same work.",
      filters: ["workload", "class_type", "class_name", "importance", "sysplex", "policy"],
      fields: ["workload", "class_name", "class_type", "importance", "gp_seconds", "tcb_su", "srb_su", "sid", "hour", "policy", "system", "sysplex"],
    },
    jobs: {
      title: "Jobs & STCs", source: "SMF 30-2/3",
      description: "Ranked by captured CPU seconds (step CPU plus step SRB) within each job, SID and hour. Job names alone do not identify a run.",
      filters: ["job", "job_id"],
      fields: ["job", "job_id", "cpu_seconds", "sid", "hour"],
    },
    products: {
      title: "Product registrations", source: "SMF 89",
      description: "Registration records identify reported products. They do not establish licensed usage, prices or charges. Rows without a registration are excluded from the table.",
      filters: ["product", "owner"],
      fields: ["product", "name", "owner", "sid", "system", "hour"],
    },
  };
  const activityLabels = {
    sid: "SID", hour: "Local start hour", workload: "Workload", class_type: "Class type",
    class_name: "Class", importance: "Importance", policy: "Policy", system: "System",
    sysplex: "Sysplex", gp_seconds: "GP seconds", tcb_su: "TCB SU", srb_su: "SRB SU", job: "Job / STC",
    job_id: "Job ID", cpu_seconds: "CPU seconds", product: "Product", name: "Name",
    owner: "Owner", rows: "Rows", stamp: "Written (local)", step: "Step", subtype: "Event",
  };
  let historyActivity;
  function activityStatus(data, key) {
    const n = data.counts[key], family = families[key];
    const summary = !n ? "No " + family.source + " rows in this selection" :
      fmt(n) + " " + family.source + " rows · " + (data.groups[key] ? fmt(data.groups[key]) + " hourly groups" :
        key === "products" ? "No product registrations" : "No hourly detail");
    return key === "jobs" && data.terminationCount ? summary + " · " + fmt(data.terminationCount) + " terminations" : summary;
  }
  function stageSummary(data, analysis = false) {
    if (!data.stages?.length) return "";
    const stages = ["Observed", "Decoded", "Stored", ...(analysis ? ["Selected", "Displayed"] : [])];
    return '<details class="history-stages"><summary>Record coverage by stage</summary>' +
      '<p class="small">Whole library at the time of this result. Observed counts records across distinct sources, including overlaps. Decoded counts unique records. Stored counts rows. ' +
      (analysis ? 'Selected counts rows in the analysis. Displayed counts rows represented in the returned detail before page filters, including accepted capacity intervals for 70-1. ' : '') +
      'One record can produce several rows. A dash means unavailable.</p>' +
      data.stages.map(item => {
        const id = item.type + (item.subtype == null ? "" : "-" + item.subtype);
        return '<div class="cluster"><b>SMF ' + esc(id) + '</b>' + stages.map(label =>
          '<span>' + label + ' · ' + esc(fmt(item[label.toLowerCase()])) + '</span>').join("") + '</div>';
      }).join("") + (data.stagesTruncated ? "<p>Additional types omitted.</p>" : "") + "</details>";
  }
  function workloadGap(data) {
    if (data.workloadReason) return esc(data.workloadReason);
    if (data.workloads.length) return "";
    const missing = !data.inventoryTruncated && data.inventory &&
      !data.inventory.some(item => item.type === 72 && item.subtype === 3);
    return missing ? "No SMF 72-3 records in this library. Import SMF 72-3 for the same systems and hours as SMF 70-1." :
      "No SMF 72-3 detail in this result. Inspect the source files and analyze saved records again to check coverage.";
  }
  function inventorySummary(data) {
    if (!data.inventory?.length) return stageSummary(data, true);
    const names = {"30-2": "Interval", "30-3": "Last interval", "30-4": "Step termination",
      "30-5": "Job termination", "70-1": "CPU", "72-3": "WLM", "89-1": "Product usage"};
    return stageSummary(data, true) + '<details><summary>Unique records · All saved dates</summary><p class="small">Counts by type and subtype cover the entire library. Only SMF 30-2 and 30-3 contribute job CPU. Termination records are counted separately.</p>' +
      data.inventory.map(r => {
        const id = r.type + (r.subtype == null ? "" : "-" + r.subtype);
        return row("SMF " + esc(id) + (names[id] ? " · " + names[id] : ""), fmt(r.records));
      }).join("") + (data.inventoryTruncated ? "<p>Additional record types omitted.</p>" : "") + "</details>";
  }
  function historySummary() {
    return card("Captured activity", '<p class="sub">Whole History selection, independent of the capacity month and CPC. Activity identifiers stay out of usage CSV exports.</p>' +
      Object.entries(families).map(([key, family]) =>
        row(link("nav:" + key, family.title),
          activityStatus(historyActivity, key))).join("") + inventorySummary(historyActivity));
  }

  // Use the same inventory controls when History has no capacity report to open.
  function mountActivity(container, data, initial) {
    let key = initial || Object.keys(families).find(k => data[k].length || (k === "jobs" && data.terminations?.length)) || "workloads";
    const peakHour = initial && stats?.peaks[0]?.hour;
    let terminationPage = 0;
    let filters = {}, page = 0, group = "";
    function serviceTotals(rows) {
      const totals = new Map();
      for (const r of rows) {
        if (r.class_type !== "service") continue;
        const {sysplex, policy} = r;
        const id = JSON.stringify([sysplex, policy, r[group]]);
        if (!totals.has(id)) totals.set(id, {sysplex, policy, [group]: r[group], gp_seconds: 0, tcb_su: 0, srb_su: 0, rows: 0});
        const total = totals.get(id);
        for (const field of ["gp_seconds", "tcb_su", "srb_su"]) {
          total[field] = total[field] == null || r[field] == null ? null : total[field] + r[field];
        }
        total.rows += r.rows;
      }
      const units = r => r.tcb_su == null || r.srb_su == null ? -1 : r.tcb_su + r.srb_su;
      return [...totals.values()].sort((a,b) => units(b) - units(a));
    }
    const label = (field, value) => field === "subtype" ? (+value === 4 ? "Step end · 30-4" : "Job end · 30-5") :
      field === "stamp" ? value?.replace("T", " ") || "—" :
      field === "hour" ? value.replace("T", " ").slice(0, 16) :
      value == null || value === "" ? "—" : typeof value === "number" ? fmt(value, 6) : value;
    const token = value => String(value ?? "—");
    const size = 50;
    function activityTable(fields, rows, index) {
      return '<div class="scroll"><table class="responsive"><thead><tr>' +
        fields.map(field => "<th>" + activityLabels[field] + "</th>").join("") +
        "</tr></thead><tbody>" + rows.slice(index * size, (index + 1) * size).map(r =>
          "<tr>" + fields.map(field => '<td data-label="' + activityLabels[field] + '">' +
            esc(label(field, r[field])) + "</td>").join("") + "</tr>").join("") +
        "</tbody></table></div>";
    }
    function terminations() {
      const rows = data.terminations;
      const partial = data.terminationInventory > data.terminationAvailable ?
        note("Incomplete termination detail", fmt(data.terminationAvailable) + " of " + fmt(data.terminationInventory) +
          " termination records across all saved dates have usable details.", true) : "";
      if (!rows?.length) return partial;
      const pages = Math.ceil(rows.length / size);
      return '<section class="panel" id="activity-terminations" tabindex="-1"><div class="tablehead stack">' +
        '<div class="between cluster"><h2>Step and job terminations · ' + fmt(rows.length) + '</h2>' +
        (pages > 1 ? sel("termination-page", idx(pages, i => [i, "Page " + (i + 1) + " of " + pages]),
          terminationPage, "Termination page") : "") +
        '</div><p class="sub">Times show when SMF wrote each record. These events are independent of the CPU filters and contribute no CPU seconds.</p>' +
        partial + (data.terminationsTruncated ? note("Partial termination list", "Showing " + fmt(rows.length) +
          " of " + fmt(data.terminationCount) + " events in this selection.", true) : "") +
        '</div>' + activityTable(["job", "job_id", "step", "subtype", "sid", "stamp"], rows, terminationPage) + '</section>';
    }
    function peakControl(rows) {
      if (!initial || key === "products") return "";
      if (!peakHour) return '<p class="small">No observed monthly peak in the selected capacity scope.</p>';
      const found = rows.some(r => r.hour === peakHour);
      return '<div class="cluster"><button type="button" class="btn compact" id="activity-peak"' +
        (found ? "" : " disabled") + '>View observed peak hour</button><span class="small">' +
        esc(s.cpc + " · " + scopeName() + " · " + label("hour", peakHour)) +
        (found ? " · Matches the local start hour across all SIDs. A time match alone cannot establish which work caused the peak." :
          " · No matching intervals in the available hourly detail.") + '</span></div>';
    }
    function update() {
      const family = families[key], rows = data[key];
      const fields = group ? [group, "sysplex", "policy", "gp_seconds", "tcb_su", "srb_su", "rows"] : [...family.fields, "rows"];
      const wholeSelection = group && data.truncated[key];
      const selectors = wholeSelection ? [] : ["sid", "hour", ...family.filters].map(field => {
        const choices = [...new Set(rows.map(r => r[field]))].sort();
        const title = activityLabels[field];
        return sel("activity-" + field, [["", title + " · All"], ...choices.map(v =>
          [token(v), title + " · " + label(field, v)])], filters[field] || "", title);
      });
      let scope = "";
      if (key === "workloads") {
        const options = [["workload", "By workload"], ["class_name", "By service class"], ["importance", "By importance"]];
        const available = options.filter(([field]) => !data.truncated[key] || Array.isArray(data.serviceTotals?.[field]));
        if (available.length) selectors.unshift(sel("activity-group", [["", "Hourly detail"], ...available], group, "Group workloads"));
        if (wholeSelection) scope = note("Service class totals for the full selection",
          "All systems and hours in the saved selection. Hourly filters do not apply to these totals.");
        else if (data.truncated[key]) scope = '<p class="small">' +
          (available.length ? "Choose a grouping for complete totals across the saved selection. " : "") +
          (available.length < options.length ? "Groupings without complete totals are unavailable." : "") + "</p>";
      }
      const active = Object.entries(filters).filter(([, value]) => value);
      let matches = rows.filter(r => active.every(([field, value]) => token(r[field]) === value));
      const filtered = matches.length;
      const gap = key === "workloads" && workloadGap(data);
      if (group) matches = wholeSelection ? data.serviceTotals[group] : serviceTotals(matches);
      if (key === "jobs") matches.sort((a, b) => (b.cpu_seconds ?? -1) - (a.cpu_seconds ?? -1));
      const pages = Math.ceil(matches.length / size);
      const pager = pages > 1 ? sel("activity-page", idx(pages, i =>
        [i, "Page " + (i + 1) + " of " + pages]), page, "Activity page") : "";
      const tabs = Object.entries(families).map(([k, f]) =>
        `<button type="button" class="btn compact${k === key ? " primary" : ""}" data-family="${k}" aria-pressed="${k === key}">${esc(f.title)} · ${fmt(data.counts[k])}${k === "jobs" && data.terminationCount ? " CPU rows · " + fmt(data.terminationCount) + " terminations" : ""}</button>`).join("");
      container.innerHTML = '<div id="history-activity-panel" class="stack"><div class="cluster">' + tabs +
        '</div>' + inventorySummary(data) + '<p class="small">Whole History selection · ' + activityStatus(data, key) +
        '. Each interval is assigned to its local start hour, even when it spans multiple hours.</p>' +
        (data.overlaps?.[key] ? note("Overlapping intervals · " + fmt(data.overlaps[key]) + " affected rows",
          (key === "jobs" ? "CPU" : "GP seconds and service unit") +
          " totals are unavailable (—) for groups with overlapping intervals. Summing those intervals could count the same work twice.", true) : "") +
        (key === "jobs" && data.terminations?.length ? '<div><button type="button" class="link" id="show-terminations">View step and job terminations · ' +
          fmt(data.terminationCount ?? data.terminations.length) + '</button></div>' : "") +
        (gap ? note("SMF 72-3 coverage", gap, true) : "") +
        peakControl(rows) + scope + (data.truncated[key] && !wholeSelection ? note("Partial activity table", "Showing " + fmt(rows.length) + " of " +
          fmt(data.groups[key]) + " hourly groups. Filters and rankings apply only to the displayed subset.", true) : "") +
        (rows.length ? '<div class="cluster">' + selectors.join("") +
          (wholeSelection ? "" : '<button type="button" class="btn compact" id="activity-reset">Reset filters</button>') + "</div>" : "") +
        '<section class="panel"><div class="tablehead stack"><div class="between cluster"><h2>' +
        (key === "jobs" ? "Top jobs & STCs" : family.title) + " · " + fmt(matches.length) +
        '</h2>' + pager + '</div><p class="sub">' + family.description +
        (group ? " Each sysplex and policy has separate totals. A dash indicates an incomplete counter." : "") +
        '</p></div>' +
        (matches.length ? '<p class="pad small">Displaying ' + fmt(page * size + 1) + '–' +
          fmt(Math.min((page + 1) * size, matches.length)) + ' of ' + fmt(matches.length) +
          ' groups · ' + fmt(sum(matches.map(item => item.rows))) + ' source rows represented across these groups.</p>' +
          activityTable(fields, matches, page) : '<p class="pad">' +
            (!rows.length ? activityStatus(data, key) :
              group && (wholeSelection || filtered) ? "No service classes match. Choose Hourly detail to include report classes." :
              key === "workloads" ? "No SMF 72-3 groups match these filters. Reset filters to see available systems, hours and classes." :
              "No matching groups. Reset filters to see all available rows.") + "</p>") +
        "</section>" + (key === "jobs" ? terminations() : "") + "</div>";
    }
    const body = document.createElement("div");
    container.replaceChildren(body);
    container = body;
    container.onchange = event => {
      const {id, value} = event.target;
      if (id === "activity-page") page = +value;
      else if (id === "termination-page") terminationPage = +value;
      else {
        if (id === "activity-group") group = value;
        else filters[id.slice("activity-".length)] = value;
        page = 0;
      }
      update();
      container.querySelector("#" + id)?.focus({preventScroll: true});
    };
    container.onclick = event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.id === "show-terminations") {
        const table = container.querySelector("#activity-terminations");
        table.focus();
        table.scrollIntoView({block: "center"});
        return;
      }
      const next = button.dataset.family;
      if (initial && next && next !== s.view) return go(next);
      key = next || key;
      group = "";
      page = 0;
      const peak = button.id === "activity-peak";
      filters = peak ? {hour: peakHour} : {};
      update();
      container.querySelector(next ? '[aria-pressed="true"]' : peak ? "#activity-peak" : "#activity-reset").focus({preventScroll: true});
    };
    update();
  }

  function workloads() {
    if (s.source === 3 && historyActivity)
      return '<div class="heading"><div><h1>Captured activity</h1><p>' + esc(filename) +
        '</p></div>' + link("nav:overview", "Monthly overview") + '</div><div id="activity-container"></div>';
    if (s.source === 3) return localEvidence().activity();
    let top = heading("Workloads") + scopeBar(hourSelect());
    top += StudioInvestigation.context({ s, chosen, esc, link });
    if (!chosen) return top + note("No workload context", "Pick an observed hour in another scope.");
    const list = active(chosen, s.prod);
    let blocks = list
      .map(
        (r, i) =>
          `<div class="dotrow barrow"><span class="grow" title="${esc(r.id)}">${esc(r.id)}</span><div class="rank"><i style="width:${(100 * r.v) / (list[0].v || 1)}%;background:${colors[i % 5]}"></i></div><b>${fmt(r.v)}</b></div>`,
      )
      .join("");
    if (!list.length) return top + note("No active LPARs", "Select a different hour or product.");
    let split = ["Online transactions", "Database services", "Batch processing", "System services"],
      mix = [0.44, 0.29, 0.19, 0.08],
      q = list[Math.min(s.lpar, list.length - 1)],
      f = s.source === 0;
    return (
      top +
      (f
        ? note(
            "Illustrative workload mix",
            "The portfolio assigns example shares to each partition. Actual WLM attribution requires matched SMF 72-3 records.",
          )
        : note(
            "Workload evidence unavailable",
            "This view has partition usage only. To investigate actual workloads, include SMF 72-3 and enable WLM in Configuration.",
            true,
          )) +
      `<div class="grid equal">${card("LPAR usage · MSU", '<div class="barlist">' + blocks + "</div>", badge(time(chosen.hour), "neutral"))}
 ${card(
   f ? "Example workload split" : "Workload inputs",
   f
     ? `<div class="stack"><p>${fmt(q.v)} MSU at ${time(chosen.hour)} · ${esc(scopeName())}</p>${split.map((t, i) => row(t, fmt(q.v * mix[i]) + " MSU · " + fmt(mix[i] * 100) + "%")).join("")}<p class="small">Illustrative allocation only. A workload’s share does not establish its impact on licensing costs.</p></div>`
     : '<div class="stack">' +
         row("Partition measurements", "SMF 70-1") +
         row("Service classes", "SMF 72-3") +
         row("Jobs and started tasks", "SMF 30") +
         link(native ? "nav:history" : "import", "Prepare a new analysis") +
         "</div>",
   f
     ? sel(
         "part",
         list.map((q, i) => [i, q.id]),
         Math.min(s.lpar, list.length - 1),
         "Partition",
       )
     : "",
 )}</div>`
    );
  }
  function costs() {
    if (s.source === 3) return localEvidence().costs();
    const cost = allCost(tableRows),
      before = allCost(prevM),
      demo = s.source === 0,
      partial = s.source === 2;
    let header =
      heading("Cost analysis") +
      note(
        demo
          ? "Illustrative estimate · USD"
          : partial
            ? "No price for these usage products"
            : "Usage only · no charges available",
        demo
          ? "Each product uses its own observed peak and a flat example rate. These synthetic estimates exclude contract adjustments. No invoice is linked."
          : partial
            ? "The product estimate is withheld for modeled multiple versions (MVM). The billing example below uses different product IDs and is independent of this CPC."
            : "Studio displays usage only. Check Configuration → Costs and sources for available cost evidence. Missing amounts cannot be treated as zero.",
        !demo,
      );
    let rows = tableRows
      .map(
        (r) =>
          `<tr data-act="costdriver:${r.k}"><td><button class="link">${esc(r.name)} ${ic("arrow-up-right")}</button></td><td data-label="Observed peak">${fmt(r.max)} MSU</td><td data-label="Rate per MSU">${demo ? money(rates[r.k]) : "—"}</td><td data-label="Estimate">${demo ? money(r.cost) : "—"}</td><td data-label="Status or change">${demo ? (before ? badge(signed(r.cost - prevM[r.k].cost) + " USD", tone(r.cost - prevM[r.k].cost)) : "Estimate") : badge(partial ? "MVM · withheld" : "No linked rate", "neutral")}</td></tr>`,
      )
      .join("");
    let bill = demos?.[2].filter((x) => x.billing_month === "2025-" + pad(s.bill)) || [];
    const most =
      demo && before
        ? [...tableRows].sort((a, b) => Math.abs(b.cost - prevM[b.k].cost) - Math.abs(a.cost - prevM[a.k].cost))[0]
        : null;
    return (
      header +
      `<div class="grid equal">${card("Usage month · " + longMonth(s.m.usage), '<div class="value">' + money(cost) + "</div><p>" + (demo ? "Estimated for " + esc(s.cpc) : "No supported estimate for this selection") + "</p>", badge(demo ? "Estimated" : "Unavailable", demo ? "" : "neutral"))}
 ${card("Change from prior month", '<div class="value">' + (before ? signed(cost - before) + " USD" : "—") + "</div><p>" + (before ? "Compared with " + money(before) + " in " + longMonth(s.mPrev.usage) : "No comparable estimate") + "</p>", before ? badge(fmt((Math.abs(cost - before) / before) * 100, 1) + "%", tone(cost - before)) : "")}</div>
 ${most ? `<section class="panel pad between cluster"><div><h2>Largest cost driver · ${esc(most.name)}</h2><p class="sub">Peak moved from ${fmt(prevM[most.k].max)} to ${fmt(most.max)} MSU at ${money(rates[most.k])} per MSU. Estimated change · <b>${signed(most.cost - prevM[most.k].cost)} USD</b></p></div>${btn("costdriver:" + most.k, "Explain change", "activity")}</section>` : ""}
 <section class="panel"><div class="head tablehead"><h2>Product estimates</h2>${demo ? link("nav:scenarios", "Test a scenario") : link("coverage", "Check data")}</div><div class="scroll"><table class="responsive"><thead><tr><th>Product</th><th>Peak</th><th>Rate / MSU</th><th>Estimate</th><th>${before ? "Change" : "Status"}</th></tr></thead><tbody>${rows}</tbody></table></div></section>` +
      (partial
        ? card(
            "Separate billing example · Demo contract",
            `<p class="sub">Billing month · ${longMonth("2025-" + pad(s.bill))}. All amounts are in DEMO currency. This selection does not affect the usage month.</p>${bill.map((x) => row(esc(x.product) + " · " + x.charge_source, x.amount === "" ? "Unknown" : esc(x.amount) + " DEMO")).join("")}${row(s.bill < 4 ? "Contract actual" : "Supplied projection", s.bill < 4 ? "75 DEMO" : "80 DEMO")}${row("Budget", "75 DEMO")}<p class="sub">Product detail may be incomplete or differ from the contract total.</p>`,
            sel(
              "bill",
              idx(6, (i) => [i + 1, months[i] + " 2025"]),
              s.bill,
              "Billing month",
            ),
          )
        : "")
    );
  }
  function scenarioRoster(ps, k) {
    return [...new Set(ps.flatMap((q) => active(q, k).map((r) => r.id)))];
  }
  function scenarios() {
    const k = s.prod,
      ps = points.filter((p) => reading(p, k) != null),
      roster = scenarioRoster(ps, k),
      index = Math.min(roster.length - 1, s.lpar),
      peak = stats.max;
    const top = heading("Optimization") + scopeBar() + StudioInvestigation.context({ s, chosen, esc, link }) +
      '<div id="advisor" class="stack"></div>';
    if (!ps.length) return top + note("No measured hours to model", "Choose another scope.");
    if (!roster.length || !peak) return top + note("No positive usage to model", "Choose another scope.");
    const amount = s.limit ?? 10, partial = ps.length < s.m.expected_hours;
    return (
      top +
      note(
        partial ? "Partial period · result applies only to observed hours" : "What if one partition used less?",
        "Reduce the selected LPAR’s contribution at every measured hour, keep product membership fixed and recalculate the maximum. This does not simulate a physical cap.",
        partial,
      ) +
      `<div class="grid equal"><section class="panel pad stack"><h2>Model a reduction</h2><label class="srlabel">Partition</label>${sel(
        "scenarioPart",
        roster.map((n, i) => [i, n]),
        index,
        "Partition",
      )}<div class="between"><b>Reduction</b><span class="big blue" id="percent">${amount}%</span></div><input id="reduce" type="range" min="0" max="100" step="1" value="${amount}" aria-label="Percent reduction"><div class="between small"><span>0%</span><span>50%</span><span>100%</span></div><div class="cluster">${[0, 5, 10, 20, 30].map((i) => btn("reduce:" + i, i ? i + "%" : "Reset", "", "btn compact")).join("")}</div></section>
 ${card("Scenario result", '<div id="opt-summary"></div>', badge("What-if"))}</div><div class="stack" id="optimization"></div>`
    );
  }
  function showAdvisor() {
    const product = s.products[s.prod] ?? null;
    const month = { ...s.m, period_end_exclusive: s.m.period_end_exclusive ?? shift(s.m.period_start, s.m.expected_hours) };
    StudioAdvisor.render($("#advisor"), {
      model, month, cpc: s.cpc, product, s, esc, sel, btn, fmt, time, card, shift,
      apply({ id, percent }) {
        const picker = $("#scenarioPart");
        const index = [...picker.options].findIndex(option => option.textContent === id);
        if (index < 0) return;
        s.lpar = picker.selectedIndex = index;
        s.limit = percent;
        $("#reduce").value = percent;
        $("#percent").textContent = percent + "%";
        showOptimization();
        picker.focus();
      },
    });
  }
  function showOptimization() {
    const root = $("#optimization");
    if (!root) return;
    const selected = $("#scenarioPart").selectedOptions[0].textContent;
    StudioOptimization.render(root, {
      model, s, selected, chosen, row, summary: $("#opt-summary"), jobs: s.source === 3 ? (evidence?.jobs ?? []) : [],
      historyActivity: s.source === 3 ? historyActivity : null,
      openShift: canShift ? openShift : null, esc, fmt, time, card, sel, shift, btn,
    });
  }
  const srcInfo = [
    "Illustrative usage and flat USD rates · Two CPCs · Nov 2024 to Jan 2025",
    "744 hours · 34 LPARs · Two equal product peaks · Jan 2025",
    "CPC-A and CPC-B · Partial January 2025 · Separate billing example",
    "Usage only · This tab",
  ];
  function sourceList() {
    return sourceNames
      .map((name, i) =>
        i === 3 && !imported
          ? ""
          : action(
              "source:" + i,
              ["layers", "server", "clock", "hard-drive"][i],
              name,
              i === 3 ? esc(filename) : srcInfo[i],
              i === s.source,
              i,
            ),
      )
      .join("");
  }
  function dataPage() {
    return (
      heading("Data sources") +
      loadSMF() +
      (s.source === 3 ? historyActivity ? historySummary() : localEvidence().summary(true) : "") +
      `<div class="grid equal"><section class="panel stack pad"><h2>Choose a workspace</h2>${sourceList()}${native ? "" : btn("import", "Load data", "upload", "btn primary")}</section>
 <div class="stack">${card("Measurement coverage", row("Usage month", longMonth(s.m.usage)) + row("Measurement window", fmt(points.length) + " hours in model") + row("Complete CPC hours", fmt(level(points).n) + " of " + points.length) + row("Outside the model", fmt(s.m.expected_hours - points.length) + " hours") + row("First record", time(points[0]?.hour)) + row("Last record", time(points.at(-1)?.hour)) + row("Period rule", s.m.usage_period === "bmc" ? "2nd through 1st" : "Calendar month") + row("Pricing", s.source === 0 ? "Illustrative USD rates" : "No linked rates"), badge(level(points).n === s.m.expected_hours ? "Complete" : "Partial", level(points).n === s.m.expected_hours ? "up" : "warn"))}
 ${note("Local workspace", native && imported ?
   "Clearing this workspace removes file selections and results from this tab only. Saved History stays on disk and submitted History jobs continue." :
   s.source === 3 ? "This report stays in memory in this tab. Clearing the workspace removes all local files and analysis results." : "All built-in datasets are synthetic. Open a report ZIP or usage JSON to explore your own measurements.")}${imported ? btn("forget", native ? "Clear this tab’s workspace" : "Clear local workspace", "x") : ""}</div></div>`
    );
  }
  function reports() {
    return (
      heading("Reports") +
      card(
        "Current analysis",
        row("Source", esc(s.source === 3 ? filename : sourceNames[s.source])) +
          row("Usage month", longMonth(s.m.usage)) +
          row("Coverage · whole CPC", coverage(level(points).n)) +
          row("Peak · whole CPC", fmt(level(points).max) + " MSU") +
          row("Price basis", s.source === 0 ? "Illustrative USD rates" : "Usage only"),
        link("nav:overview", "View summary"),
      ) +
      `<div class="grid equal"><div class="stack">${exportsHtml()}</div>${note("Before sharing", "CSV files include identifiers for the selected CPC and products. Hourly data uses site time. Empty values are unavailable. Identifiers with special characters use Unicode escapes. The product summary includes illustrative prices only for the portfolio demo.")}</div>`
    );
  }
  function exportsHtml() {
    return (
      action("print", "printer", "Print monthly overview", "Open a print preview or save as PDF.") +
      action(
        "productsCSV",
        "sheet",
        "Product summary · CSV",
        "Peak times, coverage and price basis by product.",
        false,
        2,
      ) +
      action(
        "hourCSV",
        "activity",
        "Hourly usage · CSV",
        esc(s.cpc) + " · Whole CPC and all products · No prices.",
        false,
        1,
      )
    );
  }
  function toast(message) {
    clearTimeout(timer);
    $("#toast").textContent = message;
    timer = setTimeout(() => ($("#toast").textContent = ""), 3600);
  }
  function modal(title, body) {
    const box = $("#box");
    box.innerHTML =
      '<div class="head"><h2 id="box-title">' +
      title +
      "</h2>" +
      ib("close", "x", "Close") +
      '</div><div class="pad stack">' +
      body +
      "</div>";
    if (!box.open) box.showModal();
  }
  function info(a) {
    switch (a) {
      case "switch":
        modal("Choose data", sourceList() + link("import", "Load another report"));
        break;
      case "help":
        modal(
          "Explore Cost Analyzer",
          `<p>Studio uses site-local time. Choose a synthetic demo to try a guided investigation.</p>` +
            action(
              "tour:0",
              "activity",
              "Investigate a monthly peak",
              "Open January 23 at 14:00 and see which LPARs contributed.",
            ) +
            action(
              "tour:1",
              "chart-column",
              "Explain a 408 MSU increase",
              "Compare a BENCH product at 22:00 with the day before.",
              false,
              1,
            ) +
            action(
              "tour:2",
              "shield-check",
              "Check a partial month",
              "Inspect why 4 of 4 measured hours can still be an incomplete month.",
              false,
              2,
            ) +
            link("measure", "What do the metrics mean?"),
        );
        break;
      case "privacy":
        modal(
          "Local processing",
          note(
            native ? "Local Python on this device" : "Your files stay in this tab",
            native ? "Cost Analyzer sends inputs to Python on this computer for modeled analysis, validation, source checks and file hashes. History keeps decoded records and results on disk when you opt in. Clearing the tab leaves History intact. No data is sent to a remote service." :
            "The saved report is read by a browser worker. No report is uploaded or stored in an account. Refreshing clears the loaded data.",
          ) +
            "<p>The three demo sources contain synthetic data only. Files you download remain on your device. Follow your organization’s rules for internal data.</p>",
        );
        break;
      case "measure":
        modal(
          "Understanding usage",
          row("CPC", "Mainframe computer") +
            row("LPAR", "Logical partition") +
            row("MSU", "Million service units") +
            "<p>Capacity reports use hourly means of recorded LAC, a four-hour rolling measure. A peak is the largest observed value in the selected scope. It is not automatically a billing peak.</p><p>Daily peak shows the highest observed hour of each day. Selecting a day opens its peak hour. Average usage is the mean of measured hours only.</p><p>Portfolio values and rates are illustrative. Arrows show direction, not whether a change is good or bad.</p>",
        );
        break;
      case "settings":
        modal(
          "Display settings",
          `<label class="flex"><input id="setting" type="checkbox" ${s.compare ? "checked" : ""}> Show the prior month when available</label><p>Settings apply to this tab. The time zone follows the site’s report.</p>` +
            action("switch", "database", "Data source", dashboardLabel()) +
            link("privacy", "Local processing details"),
        );
        break;
      case "sort":
        modal(
          "Sort products",
          ["Highest observed peak", "Product name", "Highest estimate"]
            .map((t, i) =>
              action(
                "order:" + i,
                "list-filter",
                t,
                i && i === 2 ? "Available with portfolio estimates." : "",
                s.sort === i,
              ),
            )
            .join(""),
        );
        break;
      case "share":
        modal(
          "Same-hour contributions",
          "<p>Each slice is one LPAR’s share of the total in the selected hour. Only eligible LPARs contribute to a product. Individual partition peaks at different hours are never added together.</p>" +
            link("allparts", "Open all contributors"),
        );
        break;
      case "coverage":
        modal(
          "Data coverage",
          row("Observed CPC hours", fmt(level(points).n) + " / " + fmt(s.m.expected_hours)) +
            row("Outside model", fmt(s.m.expected_hours - points.length)) +
            row("Incomplete in model", fmt(points.length - level(points).n)) +
            "<p>Zero is a measured value. Hours outside the model and incomplete hours are excluded from the observed average. A partial month cannot establish the final monthly peak.</p>" +
            link("nav:data", "Inspect source"),
        );
        break;
      case "export":
        modal(
          "Export · " + esc(s.cpc),
          "<p>" +
            longMonth(s.m.usage) +
            " · " +
            sourceNames[s.source] +
            ". Exports include product and machine names. Check before sharing.</p>" +
            exportsHtml(),
        );
        break;
      case "import":
        modal(
          native ? "Open report" : "Load data",
          `<button class="drop" id="drop" data-act="choose">${mark("file-up")}<b>Open a saved report</b><span class="small">Drop a report ZIP or usage JSON here · Up to 128 MiB</span><span class="link">Browse files</span></button><label><input type="checkbox" id="includeActivity"> Include WLM and Job/STC identifiers from ZIP</label><label><input type="checkbox" id="includeBilling"> Include contract amounts and product charges from ZIP</label><p id="importStatus" role="status">Usage only by default. Optional evidence stays in Studio on this device. Usage JSON has no extra evidence. A successful import replaces all local files and analysis results in this tab.</p>` +
            (native ? "" : action("raw", "database", "Start with raw SMF files",
              "Check records or add a site model for monthly usage.", false, 1)) +
            link("switch", "Choose a demo instead"),
        );
        const target = $("#drop");
        target.ondragover = (e) => {
          e.preventDefault();
          target.classList.add("drag");
        };
        target.ondragleave = () => target.classList.remove("drag");
        target.ondrop = (e) => {
          e.preventDefault();
          target.classList.remove("drag");
          if (e.dataTransfer.files[0]) loadFile(e.dataTransfer.files[0]);
        };
        break;
    }
  }
  let reader;
  function cancelRead() {
    if (reader) {
      reader.terminate();
      reader = null;
    }
  }
  function loadFile(file) {
    if (!file) return;
    let msg = $("#importStatus");
    if (!msg) return;
    cancelRead();
    if (file.size > 134217728) {
      msg.textContent = "The report exceeds 128 MiB. Select a smaller usage report.";
      return;
    }
    msg.textContent = "Checking report and reading coverage…";
    try {
      const task = (reader = new Worker("./saved-worker.js"));
      task.onerror = () => {
        if (task !== reader) return;
        msg.textContent = "The report reader could not start in this browser.";
        cancelRead();
      };
      task.onmessage = ({ data }) => {
        if (task !== reader) return;
        cancelRead();
        if (!data.report) {
          msg.textContent = data.error;
          return;
        }
        $("#box").close();
        openReport(data.report, file.name, data.studioEvidence);
        go("overview");
        toast("Report opened · " + (data.studioEvidence?.activity || data.studioEvidence?.billing ? "Check Data sources for coverage" : "Usage only"));
      };
      task.postMessage({ file, studio: {activity: $("#includeActivity").checked, billing: $("#includeBilling").checked} });
    } catch {
      cancelRead();
      msg.textContent = "This browser cannot open a local report.";
    }
  }
  function csvDecimal(source) {
    if (source == null) return null;
    const exact = D.scaledMsu(source);
    return exact == null ? null : D.decimal(exact);
  }
  function saveCsv(type) {
    if ([s.cpc, ...s.products].some((label) => label.length > 1024))
      return toast("CSV unavailable · a report identifier exceeds 1,024 characters.");
    const first = ["Source", "Month", "CPC"],
      prefix = [s.source === 3 ? reportOrigin : sourceNames[s.source], s.m.usage, D.csvName(s.cpc)];
    // Use the same roster-order checks and decimal replay as Workbench hourly CSV.
    const cpcValues = new Map();
    if (type === "hourCSV") {
      const month = {
        ...s.m,
        period_end_exclusive: s.m.period_end_exclusive ?? shift(s.m.period_start, s.m.expected_hours),
      };
      for (const point of D.observedHours(model, month, s.cpc, null, null)) {
        if (point.value === null) continue;
        const value = D.exactReading(point);
        if (value != null) cpcValues.set(point.hour, D.decimal(value));
      }
    }
    const lookup = new Map(points.map((q) => [q.hour, q]));
    let list =
      type === "productsCSV"
        ? [
            [
              ...first,
              "Product",
              "Observed peak MSU",
              "First peak (site time)",
              "Observed hours",
              "Expected hours",
              "Illustrative estimate USD",
            ],
            ...tableRows.map((z) => [
              ...prefix,
              D.csvName(z.name),
              csvDecimal(z.sourceMax),
              z.peaks[0]?.hour,
              z.n,
              s.m.expected_hours,
              z.cost,
            ]),
          ]
        : [
            [...first, "Hour (site time)", "CPC MSU", "Coverage", ...s.products.map(D.csvName)],
            ...idx(s.m.expected_hours, (i) => {
              let h = shift(s.m.period_start, i),
                p = lookup.get(h);
              return [
                ...prefix,
                h,
                cpcValues.get(h),
                !p
                  ? "Outside model"
                  : !p.complete
                    ? "Incomplete"
                    : cpcValues.has(h)
                      ? "Observed"
                      : "Cannot verify source precision or roster order",
                ...s.products.map((name, k) => (reading(p, k) == null ? null : csvDecimal(p.product_means[name]))),
              ];
            }),
          ];
    const csv = list
      .map((r) =>
        r
          .map((raw) => {
            const a = String(raw ?? "");
            return '"' + a.replaceAll('"', '""') + '"';
          })
          .join(","),
      )
      .join("\r\n");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(["\uFEFF" + csv], { type: "text/csv" }));
    link.download = "CostAnalyzer-" + type.replace("CSV", "") + "-" + s.m.usage + ".csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
    toast("CSV prepared");
  }
  function focusRows() {
    const el = $("#partlist");
    el?.scrollIntoView({ block: "start" });
  }
  function peak() {
    s.chosen = null;
    if (s.view === "overview") s.prod = -1;
    go("capacity");
  }
  root.addEventListener("click", (e) => {
    if (e.target.getRootNode() !== root) return;
    const hit = e.target.closest("[data-act]");
    if (!hit) return;
    let [a, key] = hit.dataset.act.split(":"),
      n = +key;
    if (a === "coverageBack" || hit.closest("#coverage")) return coverageAction(a, key);
    if (a === "toggle") {
      if (narrow.matches) drawerOpener = hit;
      else host.classList.toggle("fold");
      syncDrawer();
      return;
    }
    closeDrawer(true);
    if (a === "choose") return $("#file").click();
    if ($("#box").open) {
      cancelRead();
      $("#box").close();
    }
    switch (a) {
      case "close":
        break;
      case "registrations":
        go("products");
        break;
      case "inspectBill":
        s.billingMonth = key;
        s.evidencePage = 0;
        render();
        $("#evidenceBilling").focus({preventScroll: true});
        $("#evidenceBilling").closest("section").scrollIntoView({block: "start"});
        break;
      case "nav":
        if (key === "overview") {
          s.prod = -1;
          s.chosen = null;
        }
        if (key === "scenarios") s.limit = null;
        go(key);
        break;
      case "average":
        s.prod = -1;
        s.metric = "avg";
        s.chosen = null;
        go("capacity");
        break;
      case "source":
        resetSource(n);
        go("overview");
        break;
      case "tour":
        resetSource(n);
        if (n === 1) {
          s.prod = 0;
          s.range = "day";
          s.chosen = "2025-01-31T22:00:00";
        }
        go(n === 2 ? "data" : "capacity");
        break;
      case "forget":
        clearWorkspace();
        break;
      case "raw":
        if (native) go("history");
        else visit("analyze");
        break;
      case "pricing":
      case "exports":
        visit(tools[a]);
        break;
      case "jobWindow": {
        const window = evidence.jobs[n];
        s.prod = s.products.indexOf(window.product);
        s.chosen = window.hour;
        go("jobs");
        break;
      }
      case "costdriver":
        s.range = prev.length ? "month" : "day";
        s.metric = "peak";
        s.prod = n;
        s.chosen = null;
        s.lpar = 0;
        go("capacity");
        break;
      case "atHour":
        s.prod = n;
        s.chosen = chosen.hour;
        s.lpar = 0;
        go("capacity");
        break;
      case "prod":
        s.prod = n;
        s.chosen = null;
        s.lpar = 0;
        go("capacity");
        break;
      case "machines":
        machines.open = !machines.open;
        render();
        $('[data-act="machines"]').focus();
        break;
      case "peak":
        peak();
        break;
      case "order":
        s.sort = n;
        render();
        $("#prodrows").closest("section").scrollIntoView({ block: "nearest" });
        break;
      case "allparts":
      case "inspect":
        if (s.view !== "capacity") peak();
        focusRows();
        if (a === "inspect") {
          let list = all("#partlist tbody tr"),
            p = active(chosen, s.prod)[n];
          if (p && !(n === 4 && list.length > 5)) {
            let found = list.find((el) => el.querySelector("b").textContent === p.id);
            if (found) {
              found.scrollIntoView({ block: "center" });
              found.style.background = "#e9f0ff";
            }
          }
        }
        break;
      case "reduce":
        s.limit = n;
        render();
        break;
      case "compare":
        s.compare = !s.compare;
        render();
        break;
      case "productsCSV":
      case "hourCSV":
        saveCsv(a);
        break;
      case "print":
        s.search = "";
        go("overview");
        requestAnimationFrame(() => {
          draw();
          window.print();
        });
        break;
      default:
        info(a);
    }
  });
  root.addEventListener("change", (e) => {
    if (e.target.getRootNode() !== root) return;
    const t = e.target,
      v = t.value;
    if (t.closest("#coverage")) return coverageAction(t.id, v);
    if (t.id !== "evidencePage") s.evidencePage = 0;
    switch (t.id) {
      case "month":
        trendReturn = null;
        s.m = model.monthly.find((m) => m.usage === v);
        if (!cpcs(s.m).includes(s.cpc)) s.cpc = cpcs(s.m)[0];
        resetSelection();
        break;
      case "cpc":
        trendReturn = null;
        s.cpc = v;
        resetSelection();
        break;
      case "scope":
        s.advisor = null;
        trendReturn = null;
        s.prod = +v;
        s.chosen = null;
        s.lpar = 0;
        break;
      case "metric":
        s.metric = v;
        break;
      case "day":
        s.chosen =
          points.find(
            (q) => day(q.hour) === v && q.hour.slice(11) === chosen.hour.slice(11) && reading(q, s.prod) != null,
          )?.hour ||
          level(
            points.filter((p) => day(p.hour) === v),
            s.prod,
          ).peaks[0].hour;
        break;
      case "membership":
        $("#hour-members").innerHTML = StudioInvestigation.productsForHour({ s, chosen, esc, btn, shift }, v || null);
        return;
      case "rise":
        if (!v) return;
        s.range = "hour";
        s.chosen = v;
        break;
      case "second":
      case "hour":
      case "tied":
        if (!v) return;
        s.chosen = v;
        break;
      case "range":
        s.range = v;
        if (v === "month") s.chosen = null;
        break;
      case "evidencePage":
        s.evidencePage = +v;
        break;
      case "billingView":
      case "periodFrom":
      case "periodTo":
      case "movementFrom":
      case "movementTo":
      case "movementPage":
        s.billing[t.id] = v;
        if (t.id !== "movementPage") delete s.billing.movementPage;
        break;
      case "billThrough":
      case "evidenceBilling":
        s.billingMonth = v;
        break;
      case "evidenceLpar":
        s.evidenceLpar = active(chosen, s.prod)[+v].id;
        break;
      case "jobFilter":
        s.jobFilter = v;
        break;
      case "bill":
        s.bill = +v;
        break;
      case "part":
      case "scenarioPart":
        s.lpar = +v;
        break;
      case "reduce":
        s.limit = +v;
        return;
      case "file":
        loadFile(t.files[0]);
        t.value = "";
        return;
      case "setting":
        s.compare = t.checked;
        break;
      default:
        return;
    }
    render();
    if (!$("#box").open) root.getElementById(t.id)?.focus({ preventScroll: true });
  });
  root.addEventListener("input", (e) => {
    if (e.target.getRootNode() !== root) return;
    if (e.target.id === "reduce") {
      s.limit = +e.target.value;
      $("#percent").textContent = s.limit + "%";
      showOptimization();
    }
    if (e.target.id === "query") {
      s.search = e.target.value;
      filter();
    }
  });
  $("#shade").onclick = () => closeDrawer(true);
  $("#box").addEventListener("cancel", cancelRead);
  $("#box").addEventListener("click", (e) => {
    if (e.target === $("#box")) {
      const r = e.target.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) {
        cancelRead();
        e.target.close();
      }
    }
  });
  document.addEventListener("keydown", (e) => {
    if (!drawerOpener) return;
    if (e.key === "Escape") {
      e.preventDefault();
      closeDrawer(true);
    } else if (e.key === "Tab") {
      const items = all("#rail button:enabled, #rail a[href]").filter(el => el.getClientRects().length);
      const index = items.indexOf(root.activeElement);
      if (index < 0 || (e.shiftKey ? index === 0 : index === items.length - 1)) {
        e.preventDefault();
        items[e.shiftKey ? items.length - 1 : 0].focus();
      }
    }
  });
  window.addEventListener("beforeprint", draw);
  window.addEventListener("afterprint", draw);
  const library = native && SiteHistory({esc, ic, badge, fmt, mountActivity, oneTime, selectCaptures, stageSummary, open(report, name, destination) {
    const {historyActivity, ...capacity} = report;
    openReport({monthly: [], hours: [], ...capacity}, name, historyActivity ? {historyActivity} : undefined, true);
    if (destination) go(destination);
  }});
  function render() {
    if (host.hidden) return;
    watch.disconnect();
    chrome();
    if (native && s.view === "history") {
      document.title = "History · Cost Analyzer";
      library.show($("#studio-main"));
      return;
    }
    if (native) library.hide();
    if (unavailable && historyActivity && (!tools[s.view] || ["results", "pricing", "exports"].includes(s.view))) {
      document.title = views[s.view][0] + " · Cost Analyzer";
      const activity = Object.hasOwn(families, s.view);
      $("#studio-main").innerHTML = toolNav() +
        '<div class="heading"><div><h1>' + esc(views[s.view][0]) + '</h1><p>' + esc(filename) + '</p></div>' +
        btn("nav:history", "Review History", "upload") + '</div>' +
        note("Capacity unavailable", esc(unavailable), true) +
        (["costs", "pricing"].includes(s.view) ?
          note("Charges unavailable", "SMF 89 records show product registrations. Product peaks require capacity and modeled product activity. Charges require pricing inputs.") :
          s.view === "scenarios" ? note("Partition reductions unavailable", "Review captured jobs and workloads below. To model a reduction, include measured SMF 70-1 hours.") : "") +
        (activity ? '<div id="activity-container"></div>' : historySummary()) +
        (s.view === "data" ? card("Choose a workspace", sourceList()) + btn("forget", "Clear this tab’s workspace", "x") : "");
      if (activity) mountActivity($("#activity-container"), historyActivity, s.view);
      return;
    }
    if (tools[s.view]) {
      document.title = views[s.view][0] + " · Cost Analyzer";
      $("#studio-main").innerHTML = toolNav() + '<slot name="tools"></slot>';
      return;
    }
    if (unavailable) {
      $("#studio-main").innerHTML =
        toolNav() + "<h1>Local workspace</h1>" + loadSMF() +
        note("Monthly usage unavailable", esc(unavailable), true) +
        action("nav:results", "server", "Analysis results", "Review results and analysis inputs.") +
        (native ? "" : action("raw", "database", "Analyze files", "Add a site model for monthly usage.")) +
        card("Choose a synthetic demo", sourceList());
      document.title = "Local workspace · Cost Analyzer";
      return;
    }
    calc();
    if (s.view === "trends") {
      const choices = [...new Set(model.monthly.flatMap(cpcs))].sort();
      const toggle = choices.length > 1 ? '<div class="cluster">' +
        btn("machines", machines.open ? "Single CPC trends" : "Compare CPCs", "layers") + "</div>" : "";
      $("#studio-main").innerHTML = heading("Trends") + toggle + '<div id="trends"></div>';
      const renderTrends = machines.open ? StudioMachines.render : StudioTrends.render;
      renderTrends($("#trends"), {
        machines, choices, shift, monthName, esc, sel,
        model,
        cpc: s.cpc,
        month: s.m.usage,
        product: s.products[s.prod] ?? null,
        demo: s.source === 0,
        local: s.source === 3,
        rates: Object.fromEntries(names.map((name, i) => [name, rates[i]])),
        restore: Boolean(trendReturn),
        onInspect({ month, product, hour, cpc = s.cpc }) {
          const destination = model.monthly.find((m) => m.usage === month);
          if (!destination || !cpcs(destination).includes(cpc)) return;
          trendReturn = { m: s.m, prod: s.prod, cpc: s.cpc, machines: machines.open };
          s.cpc = cpc;
          s.m = destination;
          resetSelection();
          s.prod = s.products.indexOf(product);
          s.chosen = hour;
          go("capacity");
        },
      });
      trendReturn = null;
    } else {
      $("#studio-main").innerHTML = toolNav() + { overview, capacity, workloads, jobs: workloads, products: workloads, costs, scenarios, reports, data: dataPage }[
        s.view
      ]();
    }
    if ($("#activity-container")) mountActivity($("#activity-container"), historyActivity, s.view);
    document.title = views[s.view][0] + " · Cost Analyzer";
    if ($(".plot")) {
      draw();
      watch.observe($(".plot"));
    }
    if ($("#query")) filter();
    if (s.view === "scenarios") {
      showAdvisor();
      showOptimization();
    }
  }
  const watch = new ResizeObserver(() => draw());
  function filter() {
    let visible = 0;
    all("#prodrows tr").forEach((el) => {
      el.hidden = !s.products[el.dataset.index].toLowerCase().includes(s.search.trim().toLowerCase());
      if (!el.hidden) visible++;
    });
    $("#nomatch").hidden = !!visible;
  }
  function showLocation(hash) {
    const tool = Object.keys(tools).find(key => tools[key] === hash);
    const page = hash.startsWith("studio/") ? hash.slice(7) : "";
    const key = native && (hash === "analyze" || page === "raw") ? "history" : hash === "products" ? "results" : tool || (Object.hasOwn(views, page) ? page : "overview");
    if ($("#box").open) {
      cancelRead();
      $("#box").close();
    }
    closeDrawer();
    go(key, false);
  }
  function go(key, record = true) {
    if ((key === "jobs" && s.source !== 3) ||
        (key === "products" && !(s.source === 3 && historyActivity))) key = "workloads";
    if (record) {
      const hash = "#" + (tools[key] || (key === "overview" ? "studio" : "studio/" + key));
      if (location.hash !== hash) history.pushState(null, "", hash);
    }
    showTool(tools[key]);
    if (key !== "capacity") coverageReturn = null;
    if (!unavailable && key === "scenarios" && s.source === 3 && ["capacity", "workloads", "jobs", "costs"].includes(s.view)) {
      // The selected hour and the full usage period can have different partition orders.
      const members = active(chosen, s.prod);
      const target = members.find((r) => r.id === s.evidenceLpar) || members[0];
      s.lpar = target ? Math.max(0, scenarioRoster(points, s.prod).indexOf(target.id)) : 0;
    }
    if (key === "trends" && trendReturn) {
      const { m, prod, cpc } = trendReturn;
      s.cpc = cpc;
      s.m = m;
      resetSelection();
      s.prod = prod;
    } else if (key !== "capacity") trendReturn = null;
    s.evidencePage = 0;
    s.view = key;
    render();
    window.scrollTo(0, 0);
    const target = key === "validation" ? document.getElementById("validation-heading") : $("#studio-main");
    target.focus({ preventScroll: true });
  }

  function cleanView() {
    const keepHistory = native && s.view === "history";
    if (native && !keepHistory) library.hide();
    cancelRead();
    watch.disconnect();
    $("#box").close();
    closeDrawer();
    if (!keepHistory) $("#studio-main").replaceChildren();
    for (const id of ["#rail", "#bar", "#box", "#toast"]) $(id).replaceChildren();
  }
  function setReport(next) {
    if (native) library.cancelActivation();
    runLabel = !next ? ["No analysis", "Empty"] :
      next.demo ? ["Synthetic analysis", "Demo"] :
      next.quick ? ["Quick analysis", "Quick"] :
      next.fromHistory ? ["Local history", "History"] :
      next.saved ? ["Saved report", "Saved"] : ["SMF analysis", "SMF"];
    // Never replace the selected dashboard dataset with the bundled analysis demo.
    if (!imported && !unavailable && (next?.demo || !next)) {
      if (tools[s.view]) chrome();
      return;
    }
    const page = s.view;
    cleanView();
    triage = coverageReturn = null;
    imported = evidence = historyActivity = undefined;
    canShift = Boolean(next?.source && next.rollup);
    s.evidenceLpar = s.billingMonth = null;
    s.billing = {};
    s.jobFilter = "all";
    s.evidencePage = 0;
    filename = "";
    trendReturn = null;
    points = prev = prevM = series = prior = stats = chosen = tableRows = model = undefined;
    Object.assign(s, {
      advisor: null,
      m: null,
      mPrev: null,
      products: [],
      chosen: null,
      cpc: null,
      search: "",
      source: 3,
      view: "overview",
    });
    if ((next?.report?.monthly.length || (next?.fromHistory && next.studioEvidence?.historyActivity)) && !next.demo) {
      imported = next.report;
      historyActivity = next.fromHistory && next.studioEvidence?.historyActivity;
      evidence = next.fromHistory ? undefined : next.studioEvidence;
      filename = next.name;
      sourceNames[3] = next.fromHistory ? "Local history" : "Local report";
      reportOrigin = next.fromHistory ? "Local history" : next.saved ? (evidence?.activity || evidence?.billing ? "Imported report" : "Imported usage only") : "Modeled SMF usage";
      resetSource(3);
    } else {
      window.StudioTrends.reset();
      machines = {};
      unavailable = next?.quick
        ? "Quick analysis has no site model. Review the capture in Analysis results."
        : next?.demo
          ? "A synthetic demo is open in Analysis results. Choose a Studio demo below."
          : next?.report
            ? "The analysis contains no modeled usage months."
            : native ? "This tab’s workspace was cleared. Saved History remains on disk."
            : "Local files and results were cleared.";
    }
    s.view = page === "products" && !historyActivity ? "workloads" : page;
    render();
  }
  resetSource(0);
  return { showLocation, setReport, cancelActivation: () => native && library.cancelActivation(), clearCaptures: () => native && library.clearCaptures() };
}
