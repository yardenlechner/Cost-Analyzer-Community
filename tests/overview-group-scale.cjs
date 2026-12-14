/* Browser acceptance through the hosted build's standard Overview and upload form. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-group-scale-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
const wait = (page, selector, text) => page.waitForFunction(([selector, text]) =>
  document.querySelector(selector)?.textContent.includes(text), [selector, text], {timeout: 65000});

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
    const page = await browser.newPage({viewport: {width: 360, height: 844}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const at = selector => page.locator(selector);
    const fixture = name => join(project, 'examples', 'job-group-' + name);
    const download = async selector => {
      const pending = page.waitForEvent('download');
      await at(selector).click();
      return (await pending).path();
    };
    await page.goto(`http://127.0.0.1:${port}/#overview`);
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    const analyze = async capture => {
      await at('[data-view="analyze"]').click();
      await at('#smf-files').setInputFiles(capture);
      await at('[name=model]').setInputFiles(fixture('model.json'));
      await at('[name=mapping]').setInputFiles(fixture('sid-map.csv'));
      if (!await at('[name=workload_rollup]').isVisible()) await at('#pricing-details summary').click();
      await at('[name=workload_rollup]').check();
      await at('[name=job_windows]').check();
      await at('[name=workload_job_map]').setInputFiles(fixture('workload-map.csv'));
      await at('#run-analysis').click();
      await wait(page, '#source-name', require('node:path').basename(capture));
    };
    await analyze(fixture('capture.rdw'));
    await at('[data-view="reports"]').click();
    const original = await download('#zip-download');
    await at('[data-view="analyze"]').click();
    await at('[name=workload_job_map]').setInputFiles([]);
    const openGroup = async () => {
      await at('[data-view="overview"]').click();
      await at('#scope').selectOption({label:'DEMO <REGISTERED>'});
      await at('#peak-hour').selectOption('2025-01-10T11:00:00');
      await at('#open-wlm').click();
      await at('#wlm-table button').filter({hasText:'BATCH'}).click();
      await at('#group-scale > summary').click();
    };
    await openGroup();
    const runs = at('#scale-runs input');
    assert.equal(await runs.count(), 2);
    assert.match(await at('#scale-runs').innerText(), /MVBATCH.*BATCH.*MVSTC.*ONLINE/s);
    assert.ok(await at('#scale-save').isHidden());
    await at('#scale-preview').click();
    assert.match(await at('#scale-status').innerText(), /Select at least one/);
    for (const run of await runs.all()) await run.check();
    const preview = async (factor, scenario, work) => {
      await at('#scale-factor').fill(factor);
      assert.ok(await at('#scale-save').isHidden());
      await at('#scale-preview').click();
      await at('#scale-save').waitFor({timeout:65000});
      assert.match(await at('#scale-status').innerText(), new RegExp('40 → ' + work + ' million SU'));
      assert.deepEqual(await at('#scale-result tbody td').allTextContents(), [
        'DEMOA1 · Baseline', '110', '2025-01-10 10:00', 'DEMOA1 · Scenario', scenario, '2025-01-10 10:00']);
      assert.doesNotMatch(await at('#group-scale').innerText(), /savings|USD|\$/i);
    };
    await preview('0.5', '105', '20');
    const limit = at('#group-limit'), crossings = at('#group-crossings tbody tr');
    const crossing = end => crossings.filter({hasText:end}).locator('td').allTextContents();
    await at('#group-windows summary').click();
    await at('#group-window-scope').selectOption({label:'CPC / ' + JSON.parse(readFileSync(fixture('scale.json'))).scale.jobs[0].cpc});
    await limit.fill('187');
    assert.deepEqual(await crossing('10:00'), ['2025-01-10 10:00','190','185','Removed']);
    const keep = at('#group-keep'), alternatives = at('#group-comparison tbody tr');
    await keep.click();
    await keep.click();
    assert.equal(await alternatives.count(), 1);
    const replay = await download('#scale-save');
    const plan = JSON.parse(readFileSync(replay));
    assert.deepEqual(plan.scale.jobs, JSON.parse(readFileSync(fixture('scale.json'))).scale.jobs);
    assert.equal(plan.scale.product_membership, 'unverified');
    assert.equal(plan.scale.factor, '0.5');
    assert.ok(plan.binding.scale_sha256);
    const zip = join(root, 'replayed.zip');
    run('cost_analyzer.py', fixture('capture.rdw'), '--model', fixture('model.json'), '--map', fixture('sid-map.csv'),
      '--workload-job-map', fixture('workload-map.csv'), '--job-group-plan', replay, '--out', zip);
    const result = JSON.parse(execFileSync('unzip', ['-p', zip, 'job-group-plan.json']));
    assert.equal(result.peaks.find(row => row.name === 'DEMOA1').scenario_peak.msu, '105');
    await at('#group-operation').selectOption('shift');
    assert.ok(await at('#scale-factor').isHidden());
    assert.ok(await at('#scale-save').isHidden());
    const shift = async hours => {
      await at('#shift-hours').fill(hours);
      assert.ok(await at('#scale-save').isHidden());
      assert.equal(await at('#scale-result').textContent(), '');
      await at('#scale-preview').click();
    };
    for (const hours of ['', '0', '-1.5', '1e2', '9007199254740993']) {
      await shift(hours);
      assert.match(await at('#scale-status').innerText(), /nonzero whole number/);
    }
    await shift('+1');
    await at('#scale-save').waitFor({timeout:65000});
    assert.match(await at('#scale-status').innerText(), /\+1 h UTC.*40 million SU/);
    assert.deepEqual(await at('#scale-result tbody td').allTextContents(), [
      'DEMOA1 · Baseline', '110', '2025-01-10 10:00', 'DEMOA1 · Scenario', '102.5', '2025-01-10 11:00']);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await keep.click();
    assert.equal(await alternatives.count(), 2);
    const shiftReplay = await download('#scale-save');
    const shiftPlan = JSON.parse(readFileSync(shiftReplay));
    assert.deepEqual(shiftPlan.shift, {jobs: plan.scale.jobs, hours: 1, product_membership: 'unverified'});
    assert.ok(shiftPlan.binding.shift_sha256);
    const shiftZip = join(root, 'shift.zip');
    run('cost_analyzer.py', fixture('capture.rdw'), '--model', fixture('model.json'), '--map', fixture('sid-map.csv'),
      '--workload-job-map', fixture('workload-map.csv'), '--job-group-plan', shiftReplay, '--out', shiftZip);
    const shifted = JSON.parse(execFileSync('unzip', ['-p', shiftZip, 'job-group-plan.json']));
    const shiftedPeak = shifted.peaks.find(row => row.name === 'DEMOA1').scenario_peak;
    assert.equal(shiftedPeak.msu, '102.5');
    assert.deepEqual(shiftedPeak.window_ends_exclusive_utc, ['2025-01-10T11:00:00+00:00']);
    const inspect = at('#group-windows summary'), scope = at('#group-window-scope'), endTime = at('#group-window-end');
    await inspect.click();
    const workloadRows = at('#group-window-work tbody tr');
    const hourRows = at('#group-window-hours tbody tr');
    assert.equal(await hourRows.count(), 4);
    assert.deepEqual(await hourRows.locator('td:first-child').allTextContents(),
      ['06','07','08','09'].map(hour => '2025-01-10 ' + hour + ':00'));
    assert.match(await at('#group-window-summary').innerText(), /10:00 UTC \(exclusive\).*110 → 101.5 MSU\/h/);
    assert.deepEqual(await workloadRows.filter({hasText:'09:00'}).locator('td').allTextContents(), [
      '2025-01-10 09:00','DEMOA1','PLEX / POLICY / BATCH','160','24','6','136','142','measured',
      '2025-01-10 09:00','DEMOA1','PLEX / POLICY / ONLINE','80','10','0','70','70','measured']);
    assert.deepEqual(await workloadRows.first().locator('td').allTextContents(),
      ['2025-01-10 06:00','DEMOA1','PLEX / POLICY / BATCH','0','0','0','0','0','measured']);
    assert.equal(await scope.locator('option').filter({hasText:'Product'}).count(), 0);
    await endTime.selectOption('2025-01-10T11:00:00+00:00');
    assert.equal(await hourRows.filter({hasText:'06:00'}).count(), 0);
    assert.equal(await hourRows.filter({hasText:'10:00'}).count(), 1);
    await scope.selectOption({label:'CPC / ' + plan.scale.jobs[0].cpc});
    assert.equal(await hourRows.count(), 8);
    assert.equal(await limit.inputValue(), '');
    await limit.fill('105');
    assert.deepEqual(await crossing('13:00'), ['2025-01-10 13:00','105','106.5','New']);
    assert.deepEqual(await crossing('10:00'), ['2025-01-10 10:00','190','181.5','Continuing']);
    await limit.fill('106.49999999999999999999');
    assert.equal((await crossing('13:00')).at(-1), 'New');
    await limit.fill('106.5');
    assert.equal((await crossing('13:00')).at(-1), 'Within');
    await limit.fill('-1');
    assert.equal(await crossings.count(), 0);
    assert.match(await at('#group-limit-status').innerText(), /nonnegative/);
    assert.ok(await at('#scale-save').isVisible());
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const fixed = at('#group-fixed');
    assert.equal(await fixed.isChecked(), false);
    await fixed.check();
    assert.ok(await at('#scale-save').isHidden());
    await at('#scale-preview').click();
    await at('#scale-save').waitFor({timeout:65000});
    assert.match(await at('#scale-status').innerText(), /membership held fixed.*No charges/);
    const productRows = at('#scale-result tbody tr').filter({hasText:'DEMO <REGISTERED>'});
    const product = 'Product ' + plan.scale.jobs[0].cpc + ' / DEMO <REGISTERED>';
    assert.deepEqual(await productRows.locator('td').allTextContents(), [
      product + ' · Baseline', '110', '2025-01-10 10:00', product + ' · Scenario', '101.5', '2025-01-10 10:00']);
    assert.match(await at('#scale-result').innerText(), /DEMOA1 · Scenario\s+102.5\s+2025-01-10 11:00/);
    assert.match(await at('#scale-result').innerText(), /NEVER · Scenario\s+0\s+Inactive/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await keep.click();
    assert.match(await at('#group-compare-status').innerText(), /same runs and product membership/);
    assert.equal(await alternatives.count(), 2);
    const fixedReplay = await download('#scale-save');
    const fixedPlan = JSON.parse(readFileSync(fixedReplay));
    assert.deepEqual(fixedPlan.shift, JSON.parse(readFileSync(fixture('shift.json'))).shift);
    assert.notEqual(fixedPlan.binding.shift_sha256, shiftPlan.binding.shift_sha256);
    const fixedZip = join(root, 'fixed.zip');
    run('cost_analyzer.py', fixture('capture.rdw'), '--model', fixture('model.json'), '--map', fixture('sid-map.csv'),
      '--workload-job-map', fixture('workload-map.csv'), '--job-group-plan', fixedReplay, '--out', fixedZip);
    const replayed = JSON.parse(execFileSync('unzip', ['-p', fixedZip, 'job-group-plan.json']));
    assert.deepEqual(replayed.peaks.find(row => row.name === 'DEMO <REGISTERED>').scenario_peak,
      {msu:'101.5', window_ends_exclusive_utc:['2025-01-10T10:00:00+00:00']});
    await inspect.click();
    await scope.selectOption({label:'Product / ' + plan.scale.jobs[0].cpc + ' / NEVER'});
    assert.match(await at('#group-window-summary').innerText(), /inactive/);
    assert.equal(await workloadRows.count(), 0);
    await limit.fill('0');
    assert.equal((await crossing('10:00')).at(-1), 'Inactive');
    await fixed.uncheck();
    assert.ok(await inspect.isHidden());
    assert.equal(await at('#scale-result').textContent(), '');
    for (const [hours, outside] of [['+5', '34'], ['-3', '6']]) {
      await shift(hours);
      await wait(page, '#scale-status', 'Group shift blocked');
      assert.ok((await at('#scale-status').innerText()).includes(outside + ' million SU outside'));
      assert.ok(await at('#scale-save').isHidden());
      assert.equal(await at('#scale-result').textContent(), '');
    }
    await shift('-2');
    await at('#scale-save').waitFor({timeout:65000});
    assert.match(await at('#scale-status').innerText(), /-2 h UTC/);
    assert.deepEqual(await at('#scale-result tbody td').allTextContents(), [
      'DEMOA1 · Baseline', '110', '2025-01-10 10:00', 'DEMOA1 · Scenario', '110', '2025-01-10 10:00']);
    const rank = async values => {
      await at('#group-operation').selectOption('rank');
      await at('#rank-hours').fill(values);
      await at('#scale-preview').click();
    };
    for (const invalid of ['+1', '1, +01', '-2, 0', '-2, 1.1', '2,,3']) {
      await rank(invalid);
      assert.match(await at('#scale-status').textContent(), /distinct nonzero whole hours/);
    }
    await fixed.check();
    await rank('-3, +4, 2, +5, +3, -2, +1');
    await wait(page, '#scale-status', '5 of 7 ranked');
    const rankedRows = at('#scale-result tbody tr');
    const ranked = await rankedRows.evaluateAll(rows => rows.map(row => Array.from(row.cells, cell => cell.textContent)));
    assert.deepEqual(ranked.slice(0,5).map(row => row.slice(0,5)), [
      ['1','+2','180','2025-01-10 10:00','40'], ['1','+3','180','2025-01-10 10:00','40'],
      ['1','+4','180','2025-01-10 10:00','40'], ['4','+1','181.5','2025-01-10 10:00','40'],
      ['5','-2','190','2025-01-10 10:00','40']]);
    assert.match(ranked[5].at(-1), /outside horizon: 6 million SU/);
    assert.match(ranked[6].at(-1), /outside horizon: 34 million SU/);
    assert.equal(await at('#scale-result button').count(), 5);
    assert.ok(await at('#scale-save').isHidden());
    assert.ok(await keep.isHidden());
    const rankedReplay = await download('#scale-result button:has-text("Save +3")');
    const rankedPlan = JSON.parse(readFileSync(rankedReplay));
    assert.deepEqual(rankedPlan.shift, {...fixedPlan.shift, hours: 3});
    assert.deepEqual(Object.keys(rankedPlan).sort(), ['binding','schema','shift']);
    const rankedZip = join(root, 'ranked.zip');
    run('cost_analyzer.py', fixture('capture.rdw'), '--model', fixture('model.json'), '--map', fixture('sid-map.csv'),
      '--workload-job-map', fixture('workload-map.csv'), '--job-group-plan', rankedReplay, '--out', rankedZip);
    const selected = JSON.parse(execFileSync('unzip', ['-p', rankedZip, 'job-group-plan.json']));
    assert.equal(selected.peaks.find(row => row.scope === 'CPC').scenario_peak.msu, '180');
    assert.deepEqual(selected.plan, rankedPlan);
    await fixed.uncheck();
    assert.equal(await rankedRows.count(), 0);
    await at('#group-operation').selectOption('scale');
    assert.ok(await at('#shift-hours').isHidden());
    assert.ok(await at('#scale-save').isHidden());
    await at('#scale-factor').fill('9'.repeat(32));
    await at('#scale-preview').click();
    await wait(page, '#scale-status', '31 integer');
    assert.ok(await at('#scale-save').isHidden());
    assert.equal(await at('#scale-result').textContent(), '');
    await preview('1', '110', '40');
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const target = JSON.parse(readFileSync(fixture('move.json'))).move.target;
    const destination = target.cpc + ' / ' + target.lpar;
    await at('#group-operation').selectOption('move');
    assert.ok(await at('#scale-save').isHidden());
    assert.equal(await at('#scale-result').textContent(), '');
    assert.ok(await at('#scale-factor').isHidden());
    assert.deepEqual(await at('#group-target option').allTextContents(), ['Choose a target', destination]);
    await at('#scale-preview').click();
    await wait(page, '#scale-status', 'Choose a different modeled LPAR');
    await at('#group-target').selectOption({label: destination});
    await at('#scale-preview').click();
    await at('#scale-save').waitFor({timeout:65000});
    assert.match(await at('#scale-status').innerText(), /40 million SU moved from DEMOA1 to DEMOA2/);
    const end = '2025-01-10 10:00';
    assert.deepEqual(await at('#scale-result tbody td').allTextContents(), [
      target.cpc + ' / DEMOA1 · Baseline', '110', end, target.cpc + ' / DEMOA1 · Scenario', '100', end,
      destination + ' · Baseline', '80', end, destination + ' · Scenario', '90', end,
      'CPC ' + target.cpc + ' · Baseline', '190', end, 'CPC ' + target.cpc + ' · Scenario', '190', end]);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await keep.click();
    assert.deepEqual(await alternatives.locator('td').allTextContents(), [
      'Scale × 0.5','185','105','20','Restore',
      'Shift +1 h UTC','181.5','102.5','40','Restore',
      'Move to ' + destination,'190','100','40','Restore']);
    const moveReplay = await download('#scale-save');
    const moved = JSON.parse(readFileSync(moveReplay));
    assert.deepEqual(moved.move, {jobs:plan.scale.jobs, target, product_membership:'unverified'});
    assert.ok(moved.binding.move_sha256);
    const moveZip = join(root, 'move.zip');
    run('cost_analyzer.py', fixture('capture.rdw'), '--model', fixture('model.json'), '--map', fixture('sid-map.csv'),
      '--workload-job-map', fixture('workload-map.csv'), '--job-group-plan', moveReplay, '--out', moveZip);
    const verified = JSON.parse(execFileSync('unzip', ['-p', moveZip, 'job-group-plan.json']));
    assert.equal(verified.status, 'moved');
    assert.equal(verified.added_to_target_million_su, '40');
    assert.deepEqual(verified.peaks.filter(row => row.scope !== 'Product').map(row => row.scenario_peak.msu), ['100','90','190']);
    assert.ok(verified.peaks.filter(row => row.scope === 'Product').every(row => row.scenario_peak === null));
    await at('#group-target').selectOption('');
    assert.ok(await at('#scale-save').isHidden());
    assert.equal(await at('#scale-result').textContent(), '');
    await runs.first().uncheck();
    assert.ok(await at('#scale-save').isHidden());
    assert.equal(await at('#scale-result').textContent(), '');
    await at('#group-operation').selectOption('scale');
    await at('#scale-preview').click();
    await keep.waitFor({timeout:65000});
    await keep.click();
    assert.match(await at('#group-compare-status').innerText(), /same runs/);
    assert.equal(await alternatives.count(), 3);
    await fixed.check();
    await alternatives.nth(1).locator('button').click();
    await at('#scale-save').waitFor({timeout:65000});
    assert.equal(await at('#group-operation').inputValue(), 'shift');
    assert.equal(await at('#shift-hours').inputValue(), '1');
    assert.equal(await fixed.isChecked(), false);
    assert.equal(await at('#scale-runs input:checked').count(), 2);
    assert.deepEqual(JSON.parse(readFileSync(await download('#scale-save'))), shiftPlan);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await at('#group-forget').click();
    assert.equal(await alternatives.count(), 0);
    await keep.click();
    assert.equal(await alternatives.count(), 1);
    await at('[data-view="reports"]').click();
    assert.deepEqual(readFileSync(await download('#zip-download')), readFileSync(original));
    const usage = await download('#usage-download');
    assert.doesNotMatch(readFileSync(usage, 'utf8'), /MVBATCH|MVSTC|scale_sha256|move_sha256|shift_sha256/);
    await at('[data-view="overview"]').click();
    await at('#saved-report').setInputFiles(original);
    await wait(page, '#source-detail', 'Usage only');
    assert.ok(await at('#group-scale').isHidden());
    assert.equal(await runs.count(), 0);
    assert.equal(await alternatives.count(), 0);
    const gap = join(root, 'missing.rdw');
    run('-c', `
from pathlib import Path
import sys
from test_job_group_plan import filtered_capture
from smf72 import parse_record
def drop(row):
    item = parse_record(row)[0] if row[5] == 72 else None
    if item and item['sid'] == 'DM02' and 'T15:' in item['interval_start_local']:
        return None
    return row
filtered_capture(Path(sys.argv[1]), drop)
`, gap);
    await analyze(gap);
    await openGroup();
    for (const run of await runs.all()) await run.check();
    await at('#group-operation').selectOption('shift');
    await shift('+1');
    await at('#scale-save').waitFor({timeout:65000});
    await inspect.click();
    await scope.selectOption({label:'CPC / ' + plan.scale.jobs[0].cpc});
    assert.ok(await keep.isHidden());
    await endTime.selectOption('2025-01-10T14:00:00+00:00');
    assert.match(await at('#group-window-summary').innerText(), /Missing → Missing/);
    await limit.fill('105');
    assert.deepEqual(await crossing('14:00'), ['2025-01-10 14:00','Missing','Missing','Unknown']);
    assert.equal((await crossing('13:00')).at(-1), 'New');
    assert.deepEqual(await workloadRows.last().locator('td').allTextContents(),
      ['2025-01-10 13:00','DEMOA2','PLEX / POLICY / ONLINE','Missing','0','0','Missing','Missing','missing 72 3']);
    await rank('1, 2');
    await wait(page, '#scale-status', '0 of 2 ranked');
    assert.equal(await at('#scale-result button').count(), 0);
    assert.equal(await rankedRows.filter({hasText:'Incomplete CPC coverage (4/5 windows)'}).count(), 2);
    assert.deepEqual(errors, []);
    console.log('Mapped group scale, shift and move, bound replay, original ZIP and usage boundary passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
