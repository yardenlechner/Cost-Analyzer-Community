"""Self-contained offline comparison over the projected saved monthly summaries."""
import json


def render(model, snapshots):
    identities = {}
    months = []
    for snapshot in snapshots:
        cpcs = {}
        for cpc, evidence in snapshot["cpcs"].items():
            public = dict(evidence["identity"])
            for dimension in ("binding", "slots"):
                key = public.get(dimension)
                if key is not None:
                    # Only equivalence within this report reaches the browser.
                    public[dimension] = identities.setdefault((dimension, key), len(identities) + 1)
            cpcs[cpc] = dict(evidence, identity=public)
        months.append(dict(snapshot, cpcs=cpcs))
    data = json.dumps({"model": model, "months": months}, ensure_ascii=True, separators=(",", ":"))
    for original, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
        data = data.replace(original, escaped)
    return PAGE.replace("@@SAVED_COMPARISON@@", data)


PAGE = r'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Compare saved usage months</title>
<style>
body{margin:0;background:#f3f7f8;color:#19353e;font:15px system-ui,sans-serif}main{max-width:1200px;margin:auto;padding:clamp(14px,3vw,38px)}
section{background:white;border:1px solid #d6e2e5;border-radius:8px;padding:18px;margin:16px 0}h1{font-size:clamp(24px,4vw,38px);margin:0}h2{font-size:20px}p{line-height:1.5}.selectors{display:flex;gap:1.25rem;flex-wrap:wrap}.selectors>div{display:grid;gap:4px}.selectors label{font-weight:600}
select{background:white;color:inherit;border:1px solid #7895a0;border-radius:4px;padding:.4rem .65rem;font:inherit;max-width:100%}
#status{border-left:4px solid #2b7469;padding-left:12px;font-weight:600}ul{padding-left:2rem}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;min-width:620px}th,td{border-bottom:1px solid #dbe5e8;padding:.48rem .7rem;text-align:left;vertical-align:top;overflow-wrap:anywhere}thead{background:#e7f3f1}tbody th{width:25%}td{max-width:340px;white-space:pre-wrap}td:last-child{min-width:85px}
.selectors>div{min-width:0;max-width:100%}select{min-width:0}section,header{overflow-wrap:anywhere}
a{color:#14645f}#first-peak a{display:block;margin-top:4px}#contributors:target{border-color:#2b7469}
#contributors table{min-width:0;table-layout:fixed;font-variant-numeric:tabular-nums}
#contributors td:last-child{min-width:0}
#contributor-status{font-weight:600}
button{background:#14645f;color:white;border:0;border-radius:4px;padding:.55rem .85rem;font:inherit;cursor:pointer}
button:disabled{background:#e7edef;color:#4b6068;cursor:default}
#selection-status{font-weight:600}
@media(max-width:550px){section{padding:10px}#contributors :is(th,td){padding:6px 3px;font-size:13px}}
</style>
<main><header><h1>Compare saved usage months</h1><p id="model"></p></header>
<section aria-label="Comparison selectors"><div class="selectors">
<div><label for="reference-month">Reference usage month</label><select id="reference-month"></select></div>
<div><label for="compared-month">Compared usage month</label><select id="compared-month"></select></div>
<div><label for="comparison-scope">CPC and product</label><select id="comparison-scope"></select></div>
</div></section>
<section><h2>Saved peak evidence</h2><p id="status" role="status"></p><ul id="comparison-reasons" hidden></ul>
<div class="scroll" role="region" aria-label="Saved usage month comparison" tabindex="0"><table>
<thead><tr><th scope="col">Measure</th><th scope="col" id="reference-heading">Reference</th><th scope="col" id="compared-heading">Compared</th><th scope="col">Change</th></tr></thead>
<tbody id="results"></tbody></table></div>
<p>Usage dates and peak occurrences follow the site-local reporting clock. Billing labels are shown when supplied. The comparison uses the archived capacity and product scope, with change calculated as compared minus reference.</p>
<noscript>Enable JavaScript to select the saved usage periods.</noscript></section>
<section id="contributors" tabindex="-1" aria-labelledby="contributor-title">
<h2 id="contributor-title">First peak by LPAR</h2>
<p id="contributor-scope"></p>
<div class="selectors">
<div><label for="reference-hour">Reference peak hour</label><select id="reference-hour"></select></div>
<div><label for="compared-hour">Compared peak hour</label><select id="compared-hour"></select></div>
</div>
<p id="contributor-status" aria-live="polite"></p>
<table aria-label="Selected first peak contributions in MSU">
<thead><tr><th scope="col">LPAR</th><th scope="col">Reference (MSU)</th><th scope="col">Compared (MSU)</th><th scope="col">Change (MSU)</th></tr></thead>
<tbody id="contributor-rows"></tbody></table>
<p>Numbers show eligible mean LAC at each selected site-local hour. A measured zero counts. These observations alone cannot establish the cause of a workload or billing change.</p>
<h3>Analyze the selected product peaks locally</h3>
<p>Download the CPC, product, usage months and exact site-local hours. Rerun <code>cost_analyzer.py</code> with the same model, SID map, activity and source records covering both four-hour windows. The saved summaries alone cannot establish workload or job activity.</p>
<div class="selectors">
<div><button id="wlm-selection" disabled>Download WLM selection</button>
<code>--monthly-wlm-contributors monthly-wlm-selection.json</code></div>
<div><button id="job-selection" disabled>Download Job/STC selection</button>
<code>--peak-jobs --monthly-job-peak-comparison monthly-job-peak-selection.json</code></div>
</div>
<p id="selection-status" aria-live="polite"></p>
<a href="#first-peak">Back to first peak</a></section></main>
<script id="saved-comparison-data" type="application/json">@@SAVED_COMPARISON@@</script>
<script>
(() => {
  const find = id => document.getElementById(id);
  const data = JSON.parse(find('saved-comparison-data').textContent);
  const ref = find('reference-month'), comp = find('compared-month'), scope = find('comparison-scope');
  const missing = '—';
  const key = row => JSON.stringify([row.cpc, row.product]);
  const month = selection => data.months.find(item => item.usage === selection.value);
  const policyLabel = value => value === 'bmc' ? 'Usage month · starts on day two' : 'Calendar · starts on day one';
  const isComplete = row => row && row.coverage.observed + row.coverage.excluded === row.coverage.expected &&
    !row.coverage.missing_capacity && !row.coverage.unknown_activity && !row.coverage.outside_model;

  function exactChange(before, after) {
    function scaled(value) {
      const [whole, fraction = ''] = value.split('.');
      return [BigInt(whole + fraction), fraction.length];
    }
    const [a, aPlaces] = scaled(before), [b, bPlaces] = scaled(after);
    const places = Math.max(aPlaces, bPlaces);
    const delta = b * 10n ** BigInt(places - bPlaces) - a * 10n ** BigInt(places - aPlaces);
    if (!delta) return '0';
    const sign = delta < 0n ? '-' : '+';
    const digits = (delta < 0n ? -delta : delta).toString().padStart(places + 1, '0');
    if (!places) return sign + digits;
    const whole = digits.slice(0, -places), fraction = digits.slice(-places).replace(/0+$/, '');
    return sign + whole + (fraction ? '.' + fraction : '');
  }

  function availability(left, right, a, b) {
    const why = [];
    if (left.usage === right.usage) why.push('Choose two different saved usage months.');
    if (left.policy !== right.policy) why.push('Usage-period policies differ (calendar versus day 2).');
    if (!a || !b) return [...why, 'The selected CPC/product is absent from one saved month.'];
    if (!isComplete(a) || !isComplete(b)) why.push('Monthly coverage is incomplete for the selected scope.');
    const ac = left.cpcs[a.cpc], bc = right.cpcs[b.cpc];
    if (JSON.stringify(ac.roster) !== JSON.stringify(bc.roster)) why.push('The modeled CPC/LPAR rosters differ.');
    if (a.basis !== b.basis || a.version !== b.version) why.push('The saved product peak policies differ (EXCLUDE89 or MVM scope).');
    if (a.exclusion_scope !== b.exclusion_scope) why.push('EXCLUDE89 scopes differ between the saved usage periods.');
    if (a.product !== null && (!a.membership_complete || !b.membership_complete)) why.push('The eligible product roster is unverified.');
    if (a.product !== null && (a.cohort !== b.cohort || JSON.stringify(a.roster) !== JSON.stringify(b.roster))) {
      why.push('Eligible product LPAR rosters differ in the saved usage periods.');
    }
    if (a.levels[0] && b.levels[0] && a.peak_scopes[0] !== b.peak_scopes[0]) {
      why.push('Eligible LPAR rosters differ at the first peak occurrences.');
    }
    if (ac.identity.status === 'conflict' || bc.identity.status === 'conflict') {
      why.push('A saved month has conflicting native CPC or LPAR identities.');
    } else if (ac.identity.status === 'slot_unverified' || bc.identity.status === 'slot_unverified') {
      why.push('A saved month lacks the native RMF partition number. Rebuild it with current Workbench and monthly evidence readiness.');
    } else if (ac.identity.status !== 'corroborated' || bc.identity.status !== 'corroborated') {
      why.push('Native CPC/LPAR identity is unverified in one or both saved months. Rebuild from source with monthly evidence readiness to retain this evidence.');
    } else if (ac.identity.binding !== bc.identity.binding || ac.identity.slots !== bc.identity.slots) {
      why.push('Recorded native CPC or LPAR identities differ between the saved months.');
    }
    if (ac.clock.status === 'conflict' || bc.clock.status === 'conflict') {
      why.push('A saved month has conflicting site-local and UTC writer clocks.');
    } else if (ac.clock.status !== 'corroborated' || bc.clock.status !== 'corroborated') {
      why.push('A fixed site UTC offset is unverified for the entire selected scope.');
    } else if (ac.clock.offset !== bc.clock.offset) {
      why.push('The saved site UTC offsets differ. Check the reporting timezone or daylight-saving change.');
    }
    if (!a.levels[0] || !b.levels[0]) why.push('An observed first peak is unavailable in one or both usage months.');
    return why;
  }

  function formatList(values) {return values?.length ? values.join('\n') : missing;}
  function formatRoster(values) {return values ? values.join(', ') || 'No eligible LPARs' : missing;}
  function evidence(status) {return ({corroborated: 'Corroborated', conflict: 'Conflicting evidence', unverified: 'Unverified',
                                      slot_unverified: 'Native partition number unavailable'})[status] ?? missing;}
  function coverage(row) {
    if (!row) return missing;
    const v = row.coverage;
    return `${v.observed}/${v.expected} rankable · ${v.excluded} excluded · ${row.partial_exclusions} partially excluded\n${v.missing_capacity} missing capacity · ${v.unknown_activity} unknown activity · ${v.outside_model} outside model`;
  }
  function configureDownloads(row, before, after, reasons) {
    const wlm = find('wlm-selection'), jobs = find('job-selection');
    const status = find('selection-status');
    wlm.disabled = jobs.disabled = true;
    wlm.onclick = jobs.onclick = null;
    if (row?.product == null || reasons.length) {
      status.textContent = row?.product === null ? 'Choose a product to download a selection.' :
        'Downloads require compatible peak evidence. See the LPAR comparison above.';
      return;
    }
    const pair = {
      cpc: row.cpc, product: row.product,
      reference_usage_month: ref.value, compared_usage_month: comp.value,
      reference_peak_hour: before, compared_peak_hour: after
    };
    function enable(button, schema, filename) {
      button.disabled = false;
      button.onclick = () => {
        const json = JSON.stringify({schema, ...pair}, null, 2) + '\n';
        const link = document.createElement('a');
        link.href = URL.createObjectURL(new Blob([json], {type:'application/json'}));
        link.download = filename;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      };
    }
    enable(wlm, 'workbench-monthly-wlm-contributors-v1', 'monthly-wlm-selection.json');
    // Both months have the same verified fixed offset. Ignore the browser's timezone.
    const distance = Math.abs(Date.parse(before + 'Z') - Date.parse(after + 'Z'));
    if (distance >= 4 * 3600000) {
      enable(jobs, 'workbench-monthly-job-peak-comparison-v1', 'monthly-job-peak-selection.json');
      status.textContent = 'Use SMF 72-3 for WLM or SMF 30-2/3 for Job/STC.';
    } else {
      status.textContent = 'Job/STC windows overlap. Choose peaks at least four hours apart. WLM remains available with SMF 72-3.';
    }
  }

  function showContributors(a, b, ac, bc, why) {
    const before = find('reference-hour'), after = find('compared-hour');
    const roster = [...new Set([...(ac?.roster ?? []), ...(bc?.roster ?? [])])].sort();
    const label = row => row?.levels[0] ? row.levels[0][0] + ' MSU' : 'No observed peak';
    const change = why.length ? 'Monthly change withheld' : 'Monthly change ' + exactChange(a.levels[0][0], b.levels[0][0]) + ' MSU';
    find('contributor-scope').textContent = scope.selectedOptions[0].text +
      ` · ${ref.value} (${label(a)}) → ${comp.value} (${label(b)}) · ${change}`;
    for (const [choice, row] of [[before, a], [after, b]]) {
      const hours = row?.levels[0]?.[1] ?? [];
      choice.replaceChildren(...hours.map(hour => new Option(hour.replace('T', ' '), hour)));
      choice.disabled = hours.length === 0;
      if (choice.disabled) choice.add(new Option('No observed peak', ''));
      choice.onchange = update;
    }

    function display(endpoint, cpc, name) {
      if (!cpc) return 'Scope absent';
      if (!cpc.roster.includes(name)) return 'Outside roster';
      if (!endpoint) return 'Unavailable';
      if (endpoint.withheld.includes(name)) return 'Excluded (EXCLUDE89)';
      return Object.hasOwn(endpoint.values, name) ? endpoint.values[name] : 'Inactive';
    }

    function update() {
      const x = a?.contributors[before.value], y = b?.contributors[after.value];
      const reasons = [...why];
      if (x && y) {
        const joined = Object.keys(y.values).filter(name => !Object.hasOwn(x.values, name));
        const left = Object.keys(x.values).filter(name => !Object.hasOwn(y.values, name));
        if (joined.length) reasons.push('Joined eligible scope at selected hours · ' + joined.join(', ') + '.');
        if (left.length) reasons.push('Left eligible scope at selected hours · ' + left.join(', ') + '.');
        if (!Object.keys(x.values).length || !Object.keys(y.values).length) reasons.push('No eligible LPARs at one or both hours.');
        if (JSON.stringify(x.withheld) !== JSON.stringify(y.withheld)) reasons.push('EXCLUDE89 differs at the selected hours.');
        if (!x.reconciled || !y.reconciled) reasons.push('Eligible measurements do not sum exactly to the saved peak.');
      } else {
        reasons.push('Selected peak evidence is unavailable.');
      }
      find('contributor-status').textContent = reasons.length ? 'LPAR changes withheld. ' + reasons.join(' ') :
        'Eligible LPAR changes · compared minus reference';
      configureDownloads(a, before.value, after.value, reasons);
      const table = find('contributor-rows');
      table.replaceChildren();
      for (const name of roster) {
        const tr = table.insertRow(), th = document.createElement('th');
        th.scope = 'row'; th.textContent = name; tr.append(th);
        tr.insertCell().textContent = display(x, ac, name);
        tr.insertCell().textContent = display(y, bc, name);
        tr.insertCell().textContent = !reasons.length && Object.hasOwn(x.values, name)
          ? exactChange(x.values[name], y.values[name]) : missing;
      }
    }
    update();
  }

  function renderComparison() {
    const left = month(ref), right = month(comp);
    const a = left.rows.find(row => key(row) === scope.value), b = right.rows.find(row => key(row) === scope.value);
    const ac = a && left.cpcs[a.cpc], bc = b && right.cpcs[b.cpc];
    const why = availability(left, right, a, b);
    const canCompare = why.length === 0;
    const canCompareSecond = canCompare && a.levels[1] && b.levels[1] && a.peak_scopes[1] === b.peak_scopes[1];
    find('status').textContent = canCompare ? 'The first peaks have compatible saved evidence.' : 'Change withheld.';
    const reasons = find('comparison-reasons');
    reasons.replaceChildren();
    reasons.hidden = canCompare;
    for (const reason of why) {
      const item = document.createElement('li'); item.textContent = reason; reasons.append(item);
    }
    find('reference-heading').textContent = `Reference · ${left.usage}`;
    find('compared-heading').textContent = `Compared · ${right.usage}`;
    const table = find('results');
    table.replaceChildren();
    function line(id, label, previous, current, change = missing) {
      const tr = table.insertRow(); tr.id = id;
      const th = document.createElement('th'); th.scope = 'row'; th.textContent = label; tr.append(th);
      for (const value of [previous, current, change]) tr.insertCell().textContent = value ?? missing;
    }
    line('policy', 'Usage-period policy', policyLabel(left.policy), policyLabel(right.policy));
    line('usage-window', 'Usage window, end exclusive', `${left.period_start}\n${left.period_end_exclusive}`, `${right.period_start}\n${right.period_end_exclusive}`);
    line('billing-month', 'Billing month', left.billing, right.billing);
    line('cpc-roster', 'Modeled CPC/LPAR roster', formatRoster(ac?.roster), formatRoster(bc?.roster));
    if (a?.product != null || b?.product != null) line('product-roster', 'Observed eligible product LPARs', formatRoster(a?.roster), formatRoster(b?.roster));
    line('identity', 'Native CPC/LPAR evidence', evidence(ac?.identity.status), evidence(bc?.identity.status));
    line('utc-offset', 'Site reporting clock', ac?.clock.offset ?? evidence(ac?.clock.status), bc?.clock.offset ?? evidence(bc?.clock.status));
    line('coverage', 'Hourly coverage', coverage(a), coverage(b));
    const basis = row => row ? row.basis + (row.version ? ' · standalone MVM version' : '') : missing;
    line('peak-basis', 'Peak basis', basis(a), basis(b));
    line('first-peak', 'First peak (MSU)', a?.levels[0]?.[0], b?.levels[0]?.[0], canCompare ? exactChange(a.levels[0][0], b.levels[0][0]) : missing);
    const link = document.createElement('a');
    link.href = '#contributors'; link.textContent = 'Compare LPARs by hour';
    find('first-peak').querySelector('th').append(link);
    showContributors(a, b, ac, bc, why);
    line('first-ties', 'First peak occurrences', formatList(a?.levels[0]?.[1]), formatList(b?.levels[0]?.[1]));
    line('second-peak', 'Second distinct peak (MSU)', a?.levels[1]?.[0], b?.levels[1]?.[0],
      canCompareSecond ? exactChange(a.levels[1][0], b.levels[1][0]) : canCompare && a.levels[1] && b.levels[1] ? 'Second-peak rosters differ' : missing);
    line('second-ties', 'Second peak occurrences', formatList(a?.levels[1]?.[1]), formatList(b?.levels[1]?.[1]));
    line('archive-digest', 'Verified saved archive SHA-256', left.digest, right.digest);
  }

  function refreshScopes() {
    const previous = scope.value, available = new Map();
    for (const row of [...month(ref).rows, ...month(comp).rows]) {
      available.set(key(row), `${row.cpc} · ${row.product ?? 'All LPARs'}`);
    }
    scope.replaceChildren(...[...available].map(([value, text]) => new Option(text, value)));
    if (available.has(previous)) scope.value = previous;
    renderComparison();
  }
  find('model').textContent = `Catalog model ${data.model}`;
  for (const choice of [ref, comp]) choice.replaceChildren(...data.months.map(item => new Option(item.usage, item.usage)));
  ref.selectedIndex = data.months.length - 2;
  comp.selectedIndex = data.months.length - 1;
  ref.addEventListener('change', refreshScopes);
  comp.addEventListener('change', refreshScopes);
  scope.addEventListener('change', renderComparison);
  refreshScopes();
})();
</script></html>'''
