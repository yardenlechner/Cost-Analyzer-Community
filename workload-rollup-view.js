(() => {
  const pick = id => document.getElementById("rollup-" + id);
  const data = JSON.parse(pick("data").textContent);
  const cpc = pick("cpc"), hours = pick("hour"), workload = pick("workload");
  const select = (control, labels, empty, old) => {
    control.replaceChildren();
    for (const [i, label] of labels.entries()) control.add(new Option(label, String(i)));
    if (!labels.length) control.add(new Option(empty, ""));
    else if (labels.includes(old)) control.selectedIndex = labels.indexOf(old);
    control.disabled = !labels.length;
  };
  const pickedText = control => control.selectedOptions[0]?.text;
  const label = item => [item.name, item.policy, item.sysplex].join(" · ");
  const stamp = value => value.replace("T", " ").replace("+00:00", "");
  function render() {
    const scope = data.cpcs[cpc.value];
    const hour = scope?.hours[hours.value];
    const selected = scope?.workloads[workload.value];
    const observed = selected && hour?.observations[workload.value];
    const measured = observed?.measured_lpars ?? 0;
    const expected = scope?.expected_lpars.length ?? 0;
    pick("heading").textContent = selected ? "Known subtotal · " + label(selected) : "Known subtotal";
    pick("subtotal").textContent = measured ?
      observed.known_subtotal_gp_seconds + " GP seconds · " + observed.known_subtotal_million_su + " million SU" :
      "Unknown. No measured contribution for this selection.";
    pick("coverage").textContent = selected ?
      measured + " of " + expected + " expected LPARs measured" + (measured < expected ? " · Partial evidence" : "") :
      "No identifiable WLM workload in this CPC's captured evidence.";
    const body = pick("lpars");
    body.replaceChildren();
    for (const lpar of scope?.expected_lpars ?? []) {
      const info = hour?.lpars[lpar];
      const result = observed && Object.hasOwn(observed.contributions, lpar) ? observed.contributions[lpar] : undefined;
      const status = info?.status !== "measured" ? data.statuses[info?.status] :
        !selected ? "No selectable workload label" :
        data.statuses[result === null ? "unmeasured_period" : result === undefined ? "unobserved_workload" : "measured"];
      const writer = info?.writer;
      const candidates = info?.local_hour_candidates ?? [];
      const values = [
        lpar,
        writer ? [writer.sysplex, writer.system, writer.sid, "Partition " + writer.partition].join(" · ") : "Unknown",
        info?.hour_local ? stamp(info.hour_local) : candidates.length ? "Unaligned (" + candidates.map(stamp).join(", ") + ")" : "Unknown",
        info?.matched_intervals ?? "Unknown",
        status || "Unknown",
        result?.gp_seconds ?? "Unknown",
        result?.million_su ?? "Unknown",
      ];
      const tr = body.insertRow();
      for (const value of values) tr.insertCell().textContent = value;
    }
  }
  function changeCpc() {
    const scope = data.cpcs[cpc.value];
    const oldHour = pickedText(hours), oldWorkload = pickedText(workload);
    const hourLabels = scope?.hours.map(item => stamp(item.hour_utc)) ?? [];
    const workloadLabels = scope?.workloads.map(label) ?? [];
    select(hours, hourLabels, "No UTC hours", oldHour);
    if (!hourLabels.includes(oldHour)) {
      const firstMeasured = scope?.hours.findIndex(item => Object.values(item.observations).some(row => row.measured_lpars));
      if (firstMeasured >= 0) hours.selectedIndex = firstMeasured;
    }
    select(workload, workloadLabels, "No workload labels", oldWorkload);
    if (!workloadLabels.includes(oldWorkload)) {
      const observations = scope?.hours[hours.value]?.observations ?? {};
      const firstMeasured = Object.keys(observations).find(index => observations[index].measured_lpars);
      if (firstMeasured !== undefined) workload.value = firstMeasured;
    }
    render();
  }
  select(cpc, data.cpcs.map(item => item.cpc), "No configured CPCs");
  cpc.onchange = changeCpc;
  hours.onchange = workload.onchange = render;
  changeCpc();
})();
