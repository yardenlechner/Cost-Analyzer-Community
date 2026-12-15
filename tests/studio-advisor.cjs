/* Exact goal search and the hosted Studio workflow. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'studio-advisor-'));
const run = (...args) => execFileSync(python, args, {cwd: project});

require('../webapp/analysis.js');
require('../webapp/studio-optimization.js');
require('../webapp/studio-advisor.js');
const {measurements, reduction} = StudioOptimization;
const {evaluate} = StudioAdvisor;
const hour = i => new Date(Date.UTC(2025, 0, 1, i)).toISOString().slice(0, 19);
const month = {period_start:hour(0), period_end_exclusive:hour(2), expected_hours:2};
const scopeOf = (...values) => measurements({hours:values.map((lpar_means, i) =>
  ({cpc:'C', hour:hour(i), complete:true, lpar_means}))}, month, 'C', null);
const tied = scopeOf({B:50,A:50,C:0}, {B:0,A:0,C:90});
const result = evaluate(tied, month, '90', '20');
assert.deepEqual(result.ranked.map(r => [r.id, r.percent, r.first]), [['A',20,hour(0)],['B',20,hour(0)]]);
assert.equal(result.blocked[0].drop, '0');
assert.equal(evaluate(tied, month, '90', '19').best, null);
assert.equal(evaluate(tied, month, '89.99', '100').blocked[0].first, hour(1));
assert.equal(evaluate(tied, month, '100', '0').met, true);
assert.equal(evaluate(scopeOf({A:0},{A:0}), month, '0', '0').met, true);
assert.equal(evaluate(scopeOf({A:1},{A:0}), month, '0', '100').best.percent, 100);
for (const bad of [scopeOf({A:100}), {...tied, partialExclusionHours:1}, {...tied, unverifiedHours:1},
  {...tied, duplicateHours:1}, {...tied, rows:[tied.rows[0],tied.rows[0]]}]) {
  const answer = evaluate(bad, month, '90', '20');
  assert.equal(answer.complete, false);
  assert.equal(answer.best, null);
}
// A 1% cut must not truncate a positive reading to zero at the fixed-point boundary.
const january = {period_start:hour(0), period_end_exclusive:hour(744), expected_hours:744};
const tiny = measurements({hours:Array.from({length:744}, (_, i) =>
  ({cpc:'C', hour:hour(i), complete:true, lpar_means:{A:'1e-64'}}))}, january, 'C', null);
assert.equal(tiny.rows.length, 744);
assert.equal(StudioAdvisor.isComplete(tiny, january), false);
assert.equal(evaluate(tiny, january, '0', '1').best, null);
const supported = scopeOf({A:'1e-62'}, {A:'1e-62'});
assert.equal(StudioAdvisor.isComplete(supported, month), true);
assert.equal(evaluate(supported, month, '0', '100').best.percent, 100);

// A cut can introduce rounding even when the original total was exact.
const numeric = {A:'10', B:'1e-25', '1':'300.0000000000000000000000001'};
const unordered = scopeOf(numeric, numeric);
assert.equal(unordered.rows[0].replay, false);
assert.equal(StudioAdvisor.isComplete(unordered, month), false);
const roundingGoal = '160.0000000000000000000000001';
assert.equal(evaluate(unordered, month, roundingGoal, '50').best, null);
const ordered = measurements({contributor_roster:{C:['A','B','1']}, hours:[0,1].map(i =>
  ({cpc:'C', hour:hour(i), complete:true, lpar_means:numeric}))}, month, 'C', null);
assert.equal(StudioAdvisor.isComplete(ordered, month), true);
assert.equal(evaluate(ordered, month, roundingGoal, '50').blocked[0].scenario,'160.0000000000000000000000002');
assert.equal(evaluate(scopeOf({'1':10},{'1':10}), month, '5', '50').best.percent, 50);

// Replaying the ordered sum preserves the residual instead of subtracting from a rounded total.
const third = '0.3333333333333333333333333333';
const precise = scopeOf({A:100,B:third}, {A:99,B:third});
assert.equal(precise.rows[0].replay, true);
assert.equal(evaluate(precise, month, third, '100').best.scenario, third);
assert.equal(evaluate(precise, month, third.slice(0,-1)+'2', '100').best, null);
assert.equal(reduction(precise.rows, 'A', 99).scenario,'1.333333333333333333333333333');

// Repeated replay rows retain the earliest tied hour and full source coverage.
const repeated = Object.fromEntries(Array.from({length:48}, (_, i) => ['L'+i, '1.333333333333333333333333333']));
const wide = measurements({hours:Array.from({length:744}, (_, i) =>
  ({cpc:'C', hour:hour(i), complete:true, lpar_means:repeated}))}, january, 'C', null);
assert.equal(wide.rows[0].replay, true);
const choices = evaluate(wide, january, '63.9', '20').ranked;
assert.equal(choices.length, 48);
assert.ok(choices.every(r => r.percent === 8 && r.first === hour(0)));
assert.equal(wide.rows.length, 744);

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

    const target = studio('#advisor-target'), max = studio('#advisor-max'), result = studio('#advisor-result');
    const apply = studio('#advisor-apply');
    assert.equal(await target.inputValue(), '1200');
    assert.equal(await max.inputValue(), '20');
    assert.match(await result.innerText(), /PROD01 by 19%.*1195[.]65/);
    await max.fill('10');
    assert.match(await result.innerText(), /Lowest attainable peak.*1237[.]5/);
    await max.fill('100');
    await studio('#advisor-options summary').click();
    assert.deepEqual(await studio('#advisor-options tbody td:nth-child(2)').allTextContents(),
      ['19%', '27%', '41%', '58%', '59%']);
    await studio('#advisor-options summary').click();
    await target.fill('818');
    assert.match(await result.innerText(), /Lowest attainable peak.*819 MSU.*Jan 23.*14:00/);
    await target.fill('1200');
    await max.fill('18');
    assert.match(await result.innerText(), /Lowest attainable peak.*1200[.]3.*Jan 23.*14:00/);
    assert.equal(await apply.count(), 0);
    for (const bad of ['-1', '101', '2.5', '']) {
      await max.fill(bad);
      assert.match(await result.innerText(), /whole percentage/);
    }
    await max.fill('20');
    for (const bad of ['-1', '1e2', '', '1.2.3']) {
      await target.fill(bad);
      assert.match(await result.innerText(), /nonnegative/);
    }
    await target.fill('1284');
    assert.match(await result.innerText(), /already met/);
    await target.fill('0');
    assert.equal(await apply.count(), 0);
    await studio('#scenarioPart').selectOption({label:'PROD02'});
    await target.fill('1191');
    assert.match(await result.innerText(), /PROD01 by 20%.*1191/);
    await apply.click();
    assert.equal(await target.inputValue(), '1191');
    assert.equal(await studio('#scenarioPart option:checked').textContent(), 'PROD01');
    assert.equal(await studio('#reduce').inputValue(), '20');
    assert.deepEqual(await studio('#opt-summary b').allTextContents(),
      ['1,284 MSU', '1,191 MSU', 'Jan 23 · 14:00', '93 MSU']);
    assert.match(await studio('#optimization').innerText(), /CICS TS.*588[.]8/);
    await page.setViewportSize({width:390, height:844});
    await studio('#advisor-options summary').click();
    assert.equal(await studio('#advisor-options tbody tr').count(), 5);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await target.fill('1275');
    const alternative = studio('#advisor-options button').nth(1);
    assert.match(await alternative.getAttribute('aria-label'), /Apply PROD02/);
    await alternative.click();
    assert.equal(await studio('#scenarioPart option:checked').textContent(), 'PROD02');
    await studio('#scope').selectOption({label:'Db2 for z/OS'});
    assert.notEqual(await target.inputValue(), '1275');
    await target.fill('11');
    await studio('#month').selectOption('2024-12');
    assert.notEqual(await target.inputValue(), '11');
    await target.fill('12');
    await studio('#cpc').selectOption('CPC-02');
    assert.notEqual(await target.inputValue(), '12');
    await page.setViewportSize({width:1360, height:940});
    await studio('[data-act="switch"]').first().click();
    await studio('[data-act="source:2"]').first().click();
    await optimize();
    assert.match(await result.innerText(), /Incomplete evidence.*4 of 744/s);
    assert.equal(await apply.count(), 0);
    assert.deepEqual(errors, []);
    console.log('Studio peak advisor exact search, limits, apply and mobile layout passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
