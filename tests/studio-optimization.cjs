/* Hosted Studio reduction sensitivity and live shift handoff to the existing GP planner. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'studio-opt-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
const wait = (page, selector, text) => page.waitForFunction(([selector, text]) =>
  document.querySelector(selector)?.textContent.includes(text), [selector, text], {timeout: 65000});


require('../webapp/analysis.js');
require('../webapp/studio-optimization.js');
const {compare, jobCounts, readings} = globalThis.StudioOptimization;
const third = '0.3333333333333333333333333333';
const precise = ['100', '99'].map((A, i) => ({
  cpc:'C', hour:'2025-01-01T0' + i + ':00:00', complete:true, lpar_means:{A, B:third},
}));
const inputs = readings({hours:precise}, {
  period_start:precise[0].hour, period_end_exclusive:'2025-01-01T02:00:00',
}, 'C', null);
const firstPeak = compare(inputs, ['A'], 100).alternatives[0];
assert.equal(firstPeak.scenario, third);
assert.equal(firstPeak.first, precise[0].hour);
const row = (hour, values) => {
  const terms = new Map(Object.entries(values).map(([id, n]) => [id, WorkbenchView.scaledMsu(n)]));
  return {hour, terms, total: [...terms.values()].reduce((sum, n) => sum+n, 0n)};
};
const rows = [
  row('2025-01-01T00', {A: 80, B: 20}),
  row('2025-01-01T01', {B: 99}),
  row('2025-01-02T00', {A: 30, B: 40, C: 10, D: 10, E: 5}),
  row('2025-01-02T01', {A: 95}),
];
const {alternatives, highs} = compare(rows, ['A', 'B', 'C', 'D', 'E'], 50);
assert.equal(highs.length, 3);
const zeroDay = [row('2025-01-03T00', {A:0}), row('2025-01-03T01', {A:0})];
const zeroTies = compare(zeroDay, ['A'], 20);
assert.deepEqual(zeroTies.highs, zeroDay);
assert.equal(zeroTies.alternatives[0].highHours, 0);
assert.deepEqual(alternatives.map(r => [r.id, r.highHours, r.drop]),
  [['B', 2, '5'], ['A', 3, '1'], ['C', 1, '0'], ['D', 1, '0'], ['E', 0, '0']]);
assert.equal(alternatives[0].first, '2025-01-02T01');
const job = (job, gp) => ({job, sid:'S', lpar:'L', by_hour:[{observed_gp_msu: gp}]});
assert.deepEqual([...jobCounts([{jobs:[job('J', 4), job('J', 2)]}, {jobs:[job('J', 7), job('K', null)]}]).values()], [2]);

(async () => {
  let server, browser;
  try {
    const dist = join(root, 'hosted');
    run('webapp/build.py', '--mode', 'hosted', '--out', dist);
    server = spawn(python, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', dist]);
    const port = await new Promise((done, reject) => {
      const timer = setTimeout(() => reject(new Error('Hosted test server did not start')), 10000);
      server.stdout.on('data', bytes => {
        const match = String(bytes).match(/port (\d+)/);
        if (match) { clearTimeout(timer); done(match[1]); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
    });
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER, headless: true, args: ['--no-proxy-server']});
    const page = await browser.newPage({viewport: {width: 1360, height: 940}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const at = selector => page.locator(selector);
    const fixture = name => join(project, 'examples', 'job-group-' + name);
    const download = async selector => {
      const pending = page.waitForEvent('download');
      await at(selector).click();
      return (await pending).path();
    };
    await page.goto(`http://127.0.0.1:${port}/`);
    const studio = selector => at('#studio-ui').locator(selector);
    const optimize = () => studio('#rail [data-act="nav:scenarios"]').click();
    await optimize();
    await studio('#scope').selectOption({label:'z/OS'});
    await studio('#scenarioPart').selectOption({label:'PROD01'});
    await studio('[data-act="reduce:20"]').click();
    assert.deepEqual(await studio('#opt-summary b').allTextContents(),
      ['1,284 MSU', '1,191 MSU', 'Jan 23 · 14:00', '93 MSU']);
    const rate = studio('#opt-rate'), amount = studio('#opt-amount');
    assert.equal(await amount.innerText(), 'Usage only.');
    for (const invalid of ['0', '-1', '1e20', '0.0000001']) {
      await rate.fill(invalid);
      assert.match(await amount.innerText(), /positive rate/);
    }
    await rate.fill('3.125');
    await studio('#opt-currency').selectOption('EUR');
    assert.match(await amount.innerText(), /^PROD01 · 93 MSU decrease × 3\.125 EUR\/MSU ≈ 290\.63 EUR\./);
    await rate.fill('0.105');
    assert.match(await amount.innerText(), /93 MSU decrease × 0\.105 EUR\/MSU ≈ 9\.77 EUR/);
    await rate.fill('0.104999');
    assert.match(await amount.innerText(), /≈ 9\.76 EUR/);
    const exported = JSON.parse(readFileSync(await download('#studio #opt-save')));
    assert.equal(exported.product, 'z/OS');
    assert.equal(exported.percent, 20);
    assert.equal(exported.selected, 'PROD01');
    assert.deepEqual(exported.alternatives[0], {
      id:'PROD01', highHours:31, affected:true, observed:'1284', scenario:'1191',
      first:'2025-01-23T14:00:00', drop:'93',
    });
    const cics = exported.selectedProducts.find(r => r.product === 'CICS TS');
    assert.deepEqual([cics.observed, cics.scenario, cics.drop, cics.first],
      ['682', '588.8', '93.2', '2025-01-15T14:00:00']);
    assert.equal(exported.observedHours, 744);
    assert.equal(exported.dailyPeakHours.length, 31);
    assert.doesNotMatch(JSON.stringify(exported), /EUR|rate|estimate/i);
    assert.ok(exported.selectedProducts.length > 1);
    assert.ok(exported.alternatives.every((r, i, a) => !i || Number(a[i-1].drop) >= Number(r.drop)));
    await studio('#scope').selectOption({label:'Db2 for z/OS'});
    assert.equal(await rate.inputValue(), '');
    assert.equal(await studio('#opt-plan').count(), 0);
    await page.setViewportSize({width:390, height:844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.setViewportSize({width:1360,height:940});
    await studio('#opt-shift [data-act="raw"]').click();
    await at('#smf-files').setInputFiles(fixture('capture.rdw'));
    await at('[name=model]').setInputFiles(fixture('model.json'));
    await at('[name=mapping]').setInputFiles(fixture('sid-map.csv'));
    if (!await at('[name=workload_rollup]').isVisible()) await at('#pricing-details summary').click();
    await at('[name=workload_rollup]').check();
    await at('[name=job_windows]').check();
    await at('[name=workload_job_map]').setInputFiles(fixture('workload-map.csv'));
    await at('#run-analysis').click();
    await wait(page, '#source-name', 'job-group-capture.rdw');
    await at('#rail .navbtn[data-act="nav:overview"]').click();
    await optimize();
    await studio('#scope').selectOption({label:'DEMO <REGISTERED>'});
    assert.equal(await rate.count(), 0);
    assert.equal(await amount.count(), 0);
    assert.match(await studio('#optimization').innerText(), /Usage only.*complete hourly product coverage/);
    assert.match(await studio('#opt-shift').innerText(), /MVBATCH.*MVSTC/s);
    await studio('#opt-plan').click();
    assert.equal(await at('#group-operation').inputValue(), 'shift');
    assert.ok(await at('#group-fixed').isChecked());
    assert.equal(await at('#scale-runs input:checked').count(), 2);
    assert.match(await at('#jobs-scope').innerText(), /DEMO <REGISTERED>.*DEMOA1.*11:00/);
    await at('#shift-hours').fill('0.5');
    await at('#scale-preview').click();
    assert.match(await at('#scale-status').innerText(), /whole number/);
    await at('#shift-hours').fill('+1');
    await at('#scale-preview').click();
    await at('#scale-save').waitFor({timeout:65000});
    assert.match(await at('#scale-status').innerText(), /40 million SU.*190 → 181.5 MSU\/h.*No charges/);
    assert.match(await at('#scale-result').innerText(), /DEMO <REGISTERED> · Scenario\s+101\.5/);
    const replay = JSON.parse(readFileSync(await download('#scale-save')));
    assert.deepEqual(replay.shift, JSON.parse(readFileSync(fixture('shift.json'))).shift);
    assert.ok(replay.binding.shift_sha256);
    await at('#group-operation').selectOption('rank');
    await at('#rank-hours').fill('-3, +1, +2, +3, +4, +5');
    await at('#scale-preview').click();
    await wait(page, '#scale-status', '4 of 6 ranked');
    const ranked = await at('#scale-result tbody tr').evaluateAll(rows =>
      rows.map(row => Array.from(row.cells, cell => cell.textContent)));
    assert.deepEqual(ranked.slice(0,4).map(r=>r.slice(0,3)),
      [['1','+2','180'],['1','+3','180'],['1','+4','180'],['4','+1','181.5']]);
    assert.match(ranked[4].at(-1), /outside horizon: 6 million SU/);
    assert.match(ranked[5].at(-1), /outside horizon: 34 million SU/);
    await openTool(page, 'reports');
    const usage = await download('#usage-download');
    await openTool(page, 'overview');
    await at('#saved-report').setInputFiles(usage);
    await wait(page, '#source-detail', 'Usage only');
    await at('#rail .navbtn[data-act="nav:overview"]').click();
    await optimize();
    await studio('#scope').selectOption({label:'DEMO <REGISTERED>'});
    assert.equal(await studio('#opt-plan').count(), 0);
    assert.doesNotMatch(await studio('#opt-shift').innerText(), /MVBATCH|MVSTC/);
    // Fully observed CPC. Only the first hour excludes LPARs from each product.
    // Partial still has 744 numeric product observations, so coverage alone is insufficient.
    // A tiny discrepancy passes the usage reader's relative tolerance but cannot support a reduction.
    const mismatch = '30.000000001';
    const cpc = 'CPC', members = ['A', 'B'];
    const hours = Array.from({length:744}, (_, i) => {
      const hour = new Date(Date.UTC(2025, 0, 1, i)).toISOString().slice(0,19);
      const total = i === 0 ? '30' : i === 1 ? '20' : '10';
      return {cpc, hour, complete:true, lpar_means:{A:'5', B:String(Number(total)-5)},
        active_product_lpars:{Partial:members, Excluded:members, Mismatch:members},
        product_means:i ? {Partial:total, Excluded:total, Mismatch:total} : {Partial:'5', Mismatch:mismatch},
        product_exclusions:i ? {} : {
          Partial:{status:'partial', eligible_lpars:['A'], withheld_active_lpars:['B'], raw_product_msu:total},
          Excluded:{status:'excluded', eligible_lpars:[], withheld_active_lpars:members, raw_product_msu:total},
        }};
    });
    const monthly = [{usage:'2025-01', usage_period:'calendar', period_start:hours[0].hour,
      period_end_exclusive:'2025-02-01T00:00:00', expected_hours:744,
      rows:[null, 'Partial', 'Excluded'].map(product => ({cpc, product, outside_model:0,
        observed:product === 'Excluded' ? 743 : 744, excluded:product === 'Excluded' ? 1 : 0,
        levels:[[product ? '20' : '30', [hours[product ? 1 : 0].hour]]]}))}];
    monthly[0].rows.push({cpc, product:'Mismatch', observed:744, outside_model:0,
      levels:[[mismatch, [hours[0].hour]]]});
    await studio('[data-act="import"]').first().click();
    await studio('#file').setInputFiles({name:'exclusions.json', mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify({format:'workbench-usage-v1', missing:[], hours, monthly}))});
    await studio('main').filter({hasText:'exclusions.json'}).waitFor();
    await optimize();
    for (const label of ['Partial', 'Excluded', 'Mismatch']) {
      await studio('#scope').selectOption({label});
      assert.equal(await studio('#opt-summary b').first().innerText(), '20 MSU');
      assert.equal(await rate.count(), 0);
      assert.equal(await amount.count(), 0);
      assert.match(await studio('#optimization').innerText(), /Usage only.*no active LPARs excluded/);
      if (label === 'Partial') {
        assert.match(await studio('#opt-summary').innerText(), /partial EXCLUDE89 exclusions: 1/);
        const report = JSON.parse(readFileSync(await download('#studio #opt-save')));
        assert.equal(report.observedHours, 744);
        assert.equal(report.partialExclusionHours, 1);
        assert.equal(report.usagePeriod, 'calendar');
        assert.equal(report.periodStart, hours[0].hour);
        assert.equal(report.periodEndExclusive, '2025-02-01T00:00:00');
        assert.equal(report.selectedProducts.find(r => r.product === label).partialExclusionHours, 1);
        assert.equal(report.selectedProducts.find(r => r.product === 'Mismatch').unverifiedHours, 1);
        assert.doesNotMatch(JSON.stringify(report), /EUR|rate|estimate/i);
      } else if (label === 'Mismatch') {
        assert.match(await studio('#opt-summary').innerText(), /Reported hours omitted: 1.*source precision/);
      }
    }
    assert.deepEqual(errors, []);
    console.log('Studio comparison, usage-only JSON and bound GP shift/ranking passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
