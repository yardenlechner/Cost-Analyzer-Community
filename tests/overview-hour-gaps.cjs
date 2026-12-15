/* Browser acceptance through the hosted build's standard Overview and upload form. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-hour-gaps-'));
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
    const file = name => join(root, name);
    const rows = () => at('#gap-table tbody tr').evaluateAll(list =>
      list.map(row => [...row.cells].map(cell => cell.textContent)));
    const scope = label => at('#scope').selectOption({label});
    const month = value => at('#month').selectOption(value);
    async function analyze(captures, model, mapping, activity) {
      await openTool(page, 'analyze');
      await at('#smf-files').setInputFiles(captures.map(file));
      await at('[name=model]').setInputFiles(file(model));
      await at('[name=mapping]').setInputFiles(mapping);
      await at('[name=activity]').setInputFiles(activity ? file(activity) : []);
      await at('#run-analysis').click();
      await wait(page, '#source-name', captures.join(' + '));
      await at('#hour-gaps summary').click();
    }
    const late = (...captures) => analyze(captures, 'contributors-model.json', file('contributors-map.csv'), 'contributors-activity.csv');
    const jump = 'Go to first hour';
    run('examples/make_late_input_demo.py', root);
    run('examples/make_usage_period_demo.py', root, '--mvm-audit');
    await page.goto(`http://127.0.0.1:${port}/#overview`);
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    await late('without-boundary-day.rdw');
    for (const saved of [false, true]) {
      if (saved) {
        await openTool(page, 'reports');
        const [download] = await Promise.all([page.waitForEvent('download'), at('#usage-download').click()]);
        await download.saveAs(file('usage.json'));
        await openTool(page, 'overview');
        await at('#saved-report').setInputFiles(file('usage.json'));
        await wait(page, '#source-name', 'usage.json');
        await at('#hour-gaps summary').click();
      }
      assert.deepEqual(await rows(), [['Missing capacity', '2024-02-01 12:00', '2024-02-01 23:00', '12', jump]]);
      await at('#gap-table button').press('Enter');
      assert.equal(await at('#hour').inputValue(), '2024-02-01T12:00:00');
      assert.ok(await at('#hour:focus').count());
      await scope('DEMO-PRODUCT');
      await at('#lpar').selectOption('SPARE');
      assert.match(await at('#gap-summary').innerText(), /activity: 12 .*Measured zero: 732/);
      await month('2024-02');
      assert.deepEqual(await rows(), [['Missing capacity', '2024-02-02 00:00', '2024-02-02 11:00', '12', jump]]);
    }
    await late('without-boundary-day.rdw', 'late-boundary-day.rdw');
    for (const usage of ['2024-01', '2024-02']) {
      await month(usage);
      assert.match(await at('#gap-summary').innerText(), /activity: 0/);
      assert.deepEqual(await rows(), []);
    }
    await analyze(['usage-period70.rdw', 'usage-period89.rdw'], 'usage-period-model.json', join(project, 'examples/synthetic70-map.csv'));
    await scope('DEMO-REGISTERED');
    assert.deepEqual(await rows(), [
      ['Outside model', '2024-01-02 00:00', '2024-02-01 19:00', '740', '—'],
      ['Missing capacity', '2024-02-01 21:00', '2024-02-01 21:00', '1', jump],
      ['Unresolved product activity', '2024-02-01 22:00', '2024-02-01 22:00', '1', jump]
    ]);
    await at('#lpar').selectOption('DEMOA1');
    assert.deepEqual((await rows())[1], ['Excluded by EXCLUDE89', '2024-02-01 20:00', '2024-02-01 20:00', '1', jump]);
    await month('2024-02');
    assert.deepEqual((await rows())[0], ['Excluded by model', '2024-02-02 01:00', '2024-02-02 01:00', '1', jump]);
    assert.match(await at('#gap-summary').innerText(), /activity: 0/);
    await at('#cpc').selectOption('CPC-B');
    await scope('DEMO-REGISTERED');
    assert.match(await at('#gap-summary').innerText(), /Known inactive: 1 .*Measured zero: 0/);
    assert.deepEqual(errors, []);
    console.log('Overview gap ranges, navigation, late recovery and saved usage passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
