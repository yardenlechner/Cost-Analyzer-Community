/* Recurring site-hour sensitivity in hosted Studio. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'studio-window-'));
const run = (...args) => execFileSync(python, args, {cwd: project});
require('../webapp/analysis.js');
require('../webapp/studio-optimization.js');
require('../webapp/studio-advisor-window.js');
const {evaluate} = StudioAdvisorWindow;
const {scaledMsu, decimal} = WorkbenchView;
const plan = {id:'A', percent:50, start:22, end:2, days:'Weekdays'};
const friday = ['03T21','03T22','04T01','04T02','04T22','05T00','06T01'].map(stamp => ({
  hour:'2025-01-' + stamp + ':00:00', total:scaledMsu('20'), terms:new Map([['A', scaledMsu('20')]]),
}));
const overnight = evaluate(friday, '10', plan);
assert.deepEqual(overnight.inside, {hours:2, before:2, after:0});
assert.deepEqual(overnight.outside, {hours:5, before:5, after:5});
assert.equal(overnight.binding.hour, friday[0].hour);
assert.equal(overnight.inspect.filter(r => r.after === overnight.binding.after).length, 5);
assert.equal(evaluate(friday, '10', {...plan, days:'Weekends'}).inside.hours, 3);
assert.equal(evaluate(friday, '10', {...plan, days:'All days', end:22}).inside.hours, 7);
const third = '0.3333333333333333333333333333';
const precise = StudioOptimization.readings({hours:[{
  hour:friday[1].hour, cpc:'C', complete:true, lpar_means:{A:'100', B:third},
}]}, {period_start:friday[0].hour, period_end_exclusive:friday[2].hour}, 'C', null);
const replay = evaluate(precise, third, {...plan, percent:100});
assert.equal(decimal(replay.binding.after), third);
assert.equal(replay.inside.after, 0);
assert.equal(evaluate(precise, '0.3333333333333333333333333332', {...plan, percent:100}).inside.after, 1);
assert.equal(evaluate(precise, '0', {...plan, id:'absent'}).changed, 0);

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
    const errors = [];
    for (const width of [1360, 390]) {
      const page = await browser.newPage({viewport:{width, height:850}, timezoneId:'America/Los_Angeles'});
      page.on('pageerror', e => errors.push(e.message));
      const studio = selector => page.locator('#studio-ui').locator(selector);
      const select = (key, value) => studio('#window-' + key).selectOption(value);
      const result = () => studio('#window-result').innerText();
      await page.goto(`http://127.0.0.1:${port}/`);
      if (width < 600) await studio('.bottombar [data-act="toggle"]').click();
      await studio('#rail [data-act="nav:scenarios"]').click();
      await studio('#scope').selectOption({label:'z/OS'});
      await studio('#advisor-target').fill('1200');
      await studio('#advisor-max').fill('50');
      await studio('#advisor-window > details > summary').click();
      await select('id', 'PROD01');
      await select('percent', '50');
      await select('start', '14');
      await select('end', '15');
      assert.match(await result(), /Target met · Monthly peak 1284 → 1189 MSU/);
      assert.match(await result(), /Inside · 31 hours · 2 → 0 above target/);
      assert.match(await result(), /Jan 23 · 13:00 · Outside window · 1189 → 1189/);
      await studio('#window-result summary').click();
      assert.match(await result(), /1284\s+1051\.5/);
      assert.ok(await studio('#advisor-window').evaluate(e => e.scrollWidth <= e.clientWidth));
      await select('days', 'Weekdays');
      assert.match(await result(), /Inside · 23 hours/);
      await select('days', 'Weekends');
      assert.match(await result(), /Inside · 8 hours/);
      await select('days', 'All days');
      await select('start', '22');
      await select('end', '2');
      assert.match(await result(), /Target missed · Monthly peak 1284 → 1284 MSU/);
      assert.match(await result(), /Inside · 124 hours · 0 → 0 above target/);
      assert.match(await result(), /Outside · 620 hours · 2 → 2 above target/);
      await studio('#advisor-target').fill('-1');
      assert.equal(await studio('#window-result').count(), 0);
      await studio('#advisor-target').fill('1284');
      assert.match(await result(), /Target met.*1284 → 1284/);
      await studio('#advisor-max').fill('0');
      assert.equal(await studio('#window-percent').inputValue(), '0');
      await studio('#advisor-max').fill('50');
      assert.equal(await studio('#window-percent').inputValue(), '50');
      await studio('#scope').selectOption({label:'Db2 for z/OS'});
      assert.equal(await studio('#window-result').count(), 0);
      // A gap, excluded active member or unverifiable reading blocks a month-wide conclusion.
      const blocked = await page.evaluate(() => {
        const month = {period_start:'2025-01-01T00:00:00', expected_hours:1};
        const rows = [{hour:month.period_start, total:0n}];
        return [{rows:[]}, {rows, partialExclusionHours:1}, {rows, unverifiedHours:1}].map(scope => {
          const node = document.createElement('div');
          const ctx = StudioAdvisor.evaluate(scope, month, '1', '50');
          StudioAdvisorWindow.render(node, {...ctx, ...scope, s:{advisor:{window:{open:true}}}});
          return node.textContent.includes('Window test unavailable') && !node.querySelector('#window-result');
        });
      });
      assert.deepEqual(blocked, [true, true, true]);
      await page.close();
    }
    assert.deepEqual(errors, []);
    console.log('Studio window boundaries, exact replay, desktop and mobile passed.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive:true, force:true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
