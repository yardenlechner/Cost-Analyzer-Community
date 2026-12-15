/* Verify site clocks, evidence gates and hosted replay. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'history-'));
const run = (...args) => execFileSync(python, args, {cwd: project});

require('../webapp/analysis.js');
require('../webapp/studio-optimization.js');
require("../webapp/studio-advisor.js");
require('../webapp/studio-advisor-history.js');
const {replay, score} = StudioAdvisorHistory;
const month = {usage:'2024-02', usage_period:'bmc', period_start:'2024-02-02T00:00:00',
  period_end_exclusive:'2024-03-02T00:00:00', expected_hours:696};
const hours = Array.from({length:696}, (_, i) => ({
  cpc:'C', hour:new Date(Date.UTC(2024, 1, 2, i)).toISOString().slice(0,19), complete:true,
  lpar_means:{A:'10', B:i === 695 ? '2' : '1'}, active_product_lpars:{P:['A','B']},
  product_means:{P:i === 695 ? '12' : '11'},
}));
const replayMonth = (points = hours, m = month, product = 'P', id = 'A') =>
  replay({model:{monthly:[m],hours:points}, month, cpc:'C', product}, id, 20, 1)[0];
const valid = replayMonth();
assert.deepEqual([valid.observed, valid.scenario, valid.first], ['12','10','2024-03-01T23:00:00']);
assert.equal(score([valid], '10').hits, 1);
assert.equal(score([valid], '9.99999999999999999999').worst.excess, '0.00000000000000000001');
const replace = fields => [{...hours[0], ...fields}, ...hours.slice(1)];
const bad = [
  [replayMonth([]), /CPC absent/],
  [replayMonth(hours, month, 'Missing'), /Product absent/],
  [replayMonth(hours, month, 'P', 'Missing'), /LPAR absent/],
  [replayMonth(hours.slice(1)), /^Incomplete coverage$/],
  [replayMonth(replace({complete:false})), /^Missing capacity$/],
  [replayMonth(replace({complete:false, product_means:{}, active_product_lpars:{}})), /^Missing capacity$/],
  [replayMonth(replace({product_means:{}, active_product_lpars:{}})), /^Unresolved product activity$/],
  [replayMonth(replace({active_product_lpars:{}})), /^Unresolved product activity$/],
  [replayMonth(replace({hour:hours[1].hour})), /Duplicate/],
  [replayMonth(replace({hour:'2024-02-02T00:01:00'})), /site hours/],
  [replayMonth(hours, {...month,usage_period:'calendar'}), /clock/],
  [replayMonth(hours, {...month,expected_hours:695}), /clock/],
  [replayMonth(replace({product_means:{P:'11.000000001'}})), /Unverified/],
];
const tiny = '0.' + '0'.repeat(63) + '1';
bad.push([replayMonth(replace({lpar_means:{A:tiny,B:'0'}}), month, null), /Unverified precision/]);
for (const [status, reason] of [['unknown_activity', 'Unresolved product activity'], ['missing_capacity', 'Missing capacity']]) {
  const unresolved = replace({complete:status === 'unknown_activity', active_product_lpars:{},
    product_means:{}, product_exclusions:{P:{status}}});
  assert.equal(replayMonth(unresolved).reason, reason);
}
for (const status of ['partial','excluded']) {
  const excluded = replace({product_exclusions:{P:{status, eligible_lpars:status === 'partial' ? ['A'] : []}},
    product_means:status === 'partial' ? {P:'10'} : {}});
  bad.push([replayMonth(excluded), /EXCLUDE89/]);
  assert.equal(replayMonth(excluded, month, null).scenario, '10');
}
for (const [row, reason] of bad) {
  assert.match(row.reason, reason);
  assert.equal(row.scenario, undefined);
}
assert.equal(score(bad.map(([row]) => row), '100').reliable, 0);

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
    await page.goto(`http://127.0.0.1:${port}/`);
    const studio = selector => at('#studio-ui').locator(selector);
    const optimize = () => studio('#rail [data-act="nav:scenarios"]').click();
    await optimize();
    await studio('#scope').selectOption({label:'z/OS'});
    const target = studio('#advisor-target');
    const history = studio('#advisor-history');
    const result = studio('#history-result');
    await target.fill('1191');
    await history.locator('summary').click();
    await studio('#history-choice').waitFor();
    assert.match(await result.innerText(), /3 of 3 reliable/);
    await studio('#history-choice').selectOption('custom');
    await studio('#history-lpar').selectOption('PROD02');
    assert.match(await result.innerText(), /Missed/);
    await studio('#history-lpar').selectOption('PROD01');
    for (const value of ['21','', '-1', '1.5', '1e1']) {
      await studio('#history-cut').fill(value);
      assert.equal(await studio('#history-save').count(), 0);
    }
    await studio('#history-cut').fill('20');
    await target.fill('1150');
    assert.match(await result.innerText(), /2 of 3 reliable.*41 MSU.*2025-01.*Jan 23.*14:00/);
    await studio('#opt-rate').fill('3.125');
    const download = page.waitForEvent('download');
    await studio('#history-save').click();
    const packet = JSON.parse(readFileSync(await (await download).path()));
    assert.deepEqual([packet.cpc, packet.product, packet.id, packet.percent, packet.target, packet.selection],
      ['CPC-01','z/OS','PROD01',20,'1150','custom']);
    assert.deepEqual(packet.months.map(m => [m.usage,m.scenario,m.met]), [
      ['2024-11','1122.4',true], ['2024-12','1111.4',true], ['2025-01','1191',false],
    ]);
    assert.equal(packet.months[2].contributionAtLimit, '465');
    assert.deepEqual(packet.worst, {usage:'2025-01',first:'2025-01-23T14:00:00',excess:'41'});
    assert.ok(packet.recurrence.length);
    assert.doesNotMatch(JSON.stringify(packet), /job|cost|rate|3\.125|USD|estimate/i);
    await page.setViewportSize({width:390, height:844});
    await studio('#history-months').selectOption('6');
    assert.match(await result.innerText(), /2 of 3 reliable.*3 withheld/);
    assert.equal(await result.locator('tr').filter({hasText:'Missing usage period'}).count(), 3);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await studio('#history-months').selectOption('1');
    assert.match(await result.innerText(), /0 of 1 reliable/);
    await target.fill('');
    assert.equal(await studio('#history-save').count(), 0);
    await target.fill('1150');
    await studio('#month').selectOption('2024-12');
    await history.locator('summary').click();
    await result.waitFor();
    assert.doesNotMatch(await result.innerText(), /2025-01/);
    assert.deepEqual(errors, []);
    console.log('Studio historical replay, evidence gates, usage review JSON and mobile layout passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
