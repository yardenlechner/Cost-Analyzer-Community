/* Browser acceptance through the hosted build's standard Overview and upload form. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, readFileSync, copyFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-overview-wlm-'));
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
    const local = hour => `2025-01-10T${hour}:00:00`;
    const product = 'DEMO <REGISTERED>';
    const chooseProduct = label => at('#scope').selectOption({label});
    const open = at('#open-wlm');
    const batch = () => at('#wlm-table tbody tr').filter({hasText: 'BATCH'}).locator('td').allTextContents();
    const analyze = async name => {
      await at('[data-view="analyze"]').click();
      await at('#smf-files').setInputFiles(file(name));
      await at('[name="model"]').setInputFiles(file('config.json'));
      await at('[name="mapping"]').setInputFiles(file('map.csv'));
      await at('#pricing-details').evaluate(element => { element.open = true; });
      await at('[name="workload_rollup"]').check();
      await at('#run-analysis').click();
      await wait(page, '#source-name', name);
      await chooseProduct(product);
      await at('#peak-hour').selectOption(local(11));
    };
    run('examples/make_workload_peak_jobs.py', root);
    await page.goto(`http://127.0.0.1:${port}/#overview`);
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    assert.ok(await open.isHidden());
    assert.match(await at('#wlm-note').innerText(), /Include WLM workloads.*72-3/);
    assert.ok(!await at('[name="workload_rollup"]').isChecked());
    assert.ok(!await at('[name=job_windows]').isChecked());
    await analyze('workload-peak-jobs.rdw');
    await open.press('Enter');
    assert.ok(await at('#wlm-title').evaluate(el => el === document.activeElement));
    assert.match(await at('#wlm-scope').innerText(), /DEMO <REGISTERED>.*3931-02-0000000000000001.*2025-01-10 11:00/);
    assert.deepEqual(await batch(), ['DEMOA1', 'BATCH', '800', '2025-01-10 09:00', 'PLEX', 'POLICY', 'Measured']);
    assert.doesNotMatch(await at('#wlm-table').innerText(), /DEMOA2/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.ok(await at('#wlm-table .tablescroll').evaluate(wrap =>
      [...wrap.querySelectorAll('td:nth-child(-n+3)')].every(cell => {
        const range = document.createRange();
        range.selectNodeContents(cell);
        return range.getClientRects().length === 1 && cell.getBoundingClientRect().right <= wrap.getBoundingClientRect().right;
      })), 'LPAR, workload and GP seconds must fit without scrolling or split values');
    await at('#back-wlm').press('Enter');
    assert.ok(await open.evaluate(el => el === document.activeElement));
    assert.equal(await at('#peak-hour').inputValue(), local(11));
    assert.equal(await at('#scope option:checked').textContent(), product);
    await at('#peak-hour').selectOption(local(14));
    await open.click();
    assert.deepEqual(await batch(), ['DEMOA2', 'BATCH', '0', '2025-01-10 12:00', 'PLEX', 'POLICY', 'Measured']);
    await chooseProduct('B-ONLY');
    assert.ok(await at('#wlm-detail').isHidden());
    await at('#hour').selectOption(local(13));
    assert.ok(await open.isHidden());
    assert.match(await at('#wlm-note').innerText(), /DEMOA2.*roster changed.*72-3/);
    await chooseProduct('DEMO-DECLARED');
    await open.click();
    assert.match(await at('#wlm-table').innerText(), /DEMOA1.*DEMOA2.*roster changed/s);
    await at('#hour').selectOption(local(11));
    await open.click();
    assert.equal((await batch()).length, 14);
    await at('#lpar').selectOption('DEMOA2');
    await open.click();
    assert.deepEqual(await batch(), ['DEMOA2', 'BATCH', '800', '2025-01-10 09:00', 'PLEX', 'POLICY', 'Measured']);
    await at('#back-wlm').click();
    assert.equal(await at('#lpar').inputValue(), 'DEMOA2');
    await chooseProduct(product);
    assert.ok(await open.isHidden());
    await at('#lpar').selectOption('');
    await open.click();
    assert.equal(await at('#wlm-table button').count(), 0);
    const map = at('[name=workload_job_map]');
    const jobWindows = at('[name=job_windows]');
    const runAgain = async name => {
      copyFileSync(file('workload-peak-jobs.rdw'), file(name));
      await analyze(name);
      await open.click();
    };
    const workload = (name, lpar = 'DEMOA1') => at('#wlm-table tr').filter({hasText: lpar})
      .locator('button').filter({hasText: name});
    const inspect = async (name, lpar) => {
      await workload(name, lpar).press('Enter');
      await at('#jobs-coverage tbody').waitFor({timeout: 5000});
    };
    const coverage = hour => at('#jobs-coverage tbody tr').filter({hasText: hour}).locator('td').allTextContents();
    const runs = at('#jobs-runs');
    await at('[data-view=analyze]').click();
    await map.setInputFiles(file('workload-job-map.csv'));
    await at('#run-analysis').click();
    await wait(page, '#announcement', 'requires a SID map');
    await jobWindows.check();
    await runAgain('mapped.rdw');
    await inspect('BATCH');
    assert.ok(await at('#jobs-title').evaluate(el => el === document.activeElement));
    assert.equal(await open.getAttribute("aria-expanded"), "false");
    assert.match(await at('#jobs-scope').innerText(), /DEMO <REGISTERED>.*3931-02-0000000000000001.*DEMOA1.*PLEX.*POLICY.*BATCH.*11:00.*08:00.*12:00/);
    assert.deepEqual(await coverage('11:00'), ['2025-01-10 11:00', '60', '20', '37', '3', 'Measured']);
    assert.match(await runs.innerText(), /BATCH001.*JOB00001.*08:00:00.*DM01/);
    assert.doesNotMatch(await runs.innerText(), /ONLINE01|11:00:00|OTHERJOB/);
    assert.deepEqual(await runs.locator('tbody tr').filter({hasText:'CROSSJOB'}).evaluateAll(rows =>
      rows.map(row => [...row.cells].slice(1,4).map(cell => cell.textContent))),
      [['2025-01-10 10:00', '30', '10'], ['2025-01-10 11:00', '60', '20']]);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await at('#back-jobs').press('Enter');
    assert.ok(await workload('BATCH').evaluate(el => el === document.activeElement));
    assert.equal(await open.getAttribute("aria-expanded"), "true");
    assert.equal(await at('#peak-hour').inputValue(), local(11));
    assert.equal(await at('#scope option:checked').textContent(), product);
    await inspect('ONLINE');
    assert.match(await runs.innerText(), /BATCH001.*JOB00001.*11:00:00/);
    assert.match(await runs.innerText(), /ONLINE01/);
    assert.doesNotMatch(await runs.innerText(), /CROSSJOB/);
    await at('#peak-hour').selectOption(local(14));
    assert.equal(await runs.textContent(), '');
    await open.click();
    assert.equal(await at('#wlm-table button').count(), 0);
    assert.match(await at('#jobs-note').innerText(), /not prepared.*14:00/);
    await chooseProduct('B-ONLY');
    await at('#hour').selectOption(local(15));
    await open.click();
    await inspect('BATCH', 'DEMOA2');
    assert.equal(await runs.locator('tbody tr').count(), 3);
    assert.match(await runs.innerText(), /OTHERJOB/);
    assert.deepEqual((await coverage('15:00')).slice(1,3), ['0','0']);
    assert.deepEqual((await coverage('13:00')).slice(1,3), ['—','—']);
    assert.match((await coverage('13:00')).at(-1), /roster changed/);
    await chooseProduct('DEMO-DECLARED');
    await at('#hour').selectOption(local(15));
    await open.click();
    await inspect('BATCH');
    assert.equal(await runs.textContent(), '');
    assert.equal(await at('#jobs-coverage tbody tr').count(), 4);
    await at('#lpar').selectOption('DEMOA2');
    await open.click();
    await inspect('BATCH', 'DEMOA2');
    assert.match(await runs.innerText(), /OTHERJOB/);
    await at('#back-jobs').click();
    assert.equal(await at('#lpar').inputValue(), 'DEMOA2');
    await at('[data-view="reports"]').click();
    for (const [selector, name] of [['#zip-download', 'full.zip'], ['#usage-download', 'usage.json']]) {
      const [download] = await Promise.all([page.waitForEvent('download'), at(selector).click()]);
      await download.saveAs(file(name));
    }
    assert.doesNotMatch(readFileSync(file('usage.json'), 'utf8'), /BATCH|gp_seconds|workload-rollup|CROSSJOB|workload_jobs/);
    await at('[data-view="overview"]').click();
    for (const name of ['full.zip', 'usage.json']) {
      await at('#saved-report').setInputFiles(file(name));
      await wait(page, '#source-name', name);
      await chooseProduct(product);
      await at('#peak-hour').selectOption(local(11));
      assert.ok(await open.isHidden());
      assert.equal(await at('#wlm-table').textContent(), '');
      assert.equal(await at('#jobs-coverage').textContent(), '');
      assert.equal(await runs.textContent(), '');
      assert.equal(await at('#report-frame').getAttribute('srcdoc'), null);
    }
    await at('[data-view=analyze]').click();
    await jobWindows.check();
    await at('[name=job_hours]').fill(local(14));
    await runAgain('unmapped.rdw');
    await inspect('BATCH');
    assert.match(await at('#jobs-status').innerText(), /No workload map supplied/);
    assert.equal(await runs.textContent(), '');
    assert.deepEqual((await coverage('11:00')).slice(1,5), ['—','—','1297','23']);
    await at('#peak-hour').selectOption(local(14));
    await open.click();
    await inspect('BATCH', 'DEMOA2');
    assert.match(await at('#jobs-scope').innerText(), /DEMOA2.*14:00.*11:00.*15:00/);
    await at('[data-view=analyze]').click();
    await at('#clear-session').click();
    assert.equal(await at('#jobs-coverage').textContent(), '');
    assert.equal(await at('[name=job_hours]').inputValue(), '');
    assert.ok(!await jobWindows.isChecked());
    run('-c', `from smf70 import iter_records
import sys
with open(sys.argv[1], 'rb') as src, open(sys.argv[2], 'wb') as dest:
    dest.writelines(row for row in iter_records(src) if row[5] != 72)`, file('workload-peak-jobs.rdw'), file('no72.rdw'));
    await analyze('no72.rdw');
    assert.match(await at('#wlm-note').innerText(), /DEMOA1.*No matching RMF 72-3.*Check SMF/);
    assert.ok(await open.isHidden());
    await at('[data-view="analyze"]').click();
    await at('#clear-session').click();
    assert.equal(await at('#wlm-note').textContent(), '');
    assert.ok(!await at('[name="workload_rollup"]').isChecked());
    assert.deepEqual(errors, []);
    console.log('Overview WLM and Job/STC selection, missing evidence, keyboard return and usage-only boundaries passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
