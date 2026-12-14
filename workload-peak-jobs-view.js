(() => {
  const panel = document.getElementById("workload-job-drilldown");
  const ranking = document.getElementById("product-ranking");
  const data = JSON.parse(document.getElementById("workload-job-data").textContent);
  const choice = panel.querySelector("select");
  const jobs = panel.querySelector("#workload-matched-jobs tbody");
  const coverage = panel.querySelector("#workload-job-coverage tbody");
  const jobDownload = panel.querySelector("#workload-job-download");
  const coverageDownload = panel.querySelector("#workload-coverage-download");
  const checks = () => new Set([...ranking.querySelectorAll("input[type=checkbox]:checked")].map(input => input.value));
  const selected = () => data.options[Number(choice.value)];
  const display = value => value === null || value === undefined || value === "" ? "—" : value;
  function cells(target, rows) {
    const body = document.createDocumentFragment();
    for (const values of rows) {
      const tr = document.createElement("tr");
      for (const value of values) tr.insertCell().textContent = display(value);
      body.append(tr);
    }
    target.replaceChildren(body);
  }
  function refresh() {
    const scope = checks(), option = selected();
    const runs = option.jobs.filter(job => scope.has(job.lpar));
    const matched = runs.flatMap(job => job.matched_hours.map(hour => [
      job.job, job.jes_id, job.reader_start_local, job.lpar, job.sid, hour.hour_local, hour.hour_utc, hour.intervals,
      hour.cpt_seconds, hour.cps_seconds, hour.observed_gp_msu, hour.observed_peak_contribution_msu, job.evidence,
      hour.smf30_writer_evidence.map(entry => entry.status === "recorded" ?
        `SMF 30 system=${entry.system || "not recorded"}; sysplex=${entry.sysplex || "not recorded"}` : "Static SID assertion").join(" · "),
      hour.conversion_issues.map(key => key.replaceAll("_", " ")).join(" · ")
    ]));
    const info = panel.querySelector("#workload-job-status");
    info.textContent = scope.size === 0 ? "Choose an LPAR above." : matched.length === 0 ?
      "No supported linked job hours for this workload and LPAR selection. Check the coverage below." :
      `${runs.length} linked runs, ${matched.length} matched run-hours. ${runs.reduce((n, run) => n + run.withheld_hours.length, 0)} additional run-hours withheld.`;
    cells(jobs, matched);
    const evidence = option.coverage.filter(row => scope.has(row.lpar));
    cells(coverage, evidence.map(row => [
      row.hour_local, row.lpar, row.hour_utc, row.writer?.sid, data.status[row.wlm_status], row.wlm_gp_seconds,
      ...data.buckets.map(key => {
        const b = row[key];
        const timer = (amount, known) => {
          if (amount === null) return "—";
          return known === b.fragments ? amount : `${amount} (${known}/${b.fragments} known)`;
        };
        return `${b.fragments} · ${timer(b.cpt_seconds, b.cpt_known_fragments)} · ${timer(b.cps_seconds, b.cps_known_fragments)}`;
      }),
      Object.entries(row.unresolved_reasons).sort().map(([key, count]) => `${data.status[key]} (${count})`).join(" · ")
    ]));
    jobDownload.disabled = !matched.length;
    coverageDownload.disabled = !evidence.length;
  }
  function download(kind) {
    const scope = checks();
    const body = selected()[kind + "_csv"].filter(row => scope.has(row.lpar)).map(row => row.line);
    if (!body.length) return;
    const url = URL.createObjectURL(new Blob(["\ufeff", data[kind + "_header"], ...body], {type:"text/csv;charset=utf-8"}));
    const anchor = document.createElement("a");
    anchor.download = kind === "job" ? "workload-peak-jobs.csv" : "workload-peak-coverage.csv";
    anchor.href = url;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  jobDownload.addEventListener("click", () => download("job"));
  coverageDownload.addEventListener("click", () => download("coverage"));
  choice.addEventListener("change", refresh);
  ranking.addEventListener("change", refresh);
  refresh();
})();
