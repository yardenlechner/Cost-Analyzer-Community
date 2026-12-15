/* Verify Studio evidence from fresh local analyses without reopening saved reports. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {basename, join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'fresh-evidence-'));
const file = name => join(root, name);

(async () => {
  let browser, server;
  try {
    const site = file('hosted');
    run('webapp/build.py', '--mode', 'hosted', '--out', site);
    run('examples/make_workload_peak_jobs.py', root);
    server = spawn(python, ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', site]);
    const port = await new Promise((done, reject) => {
      const timer = setTimeout(() => reject(new Error('Hosted test server did not start')), 10000);
      server.stdout.on('data', bytes => {
        const match = String(bytes).match(/port (\d+)/);
        if (match) { clearTimeout(timer); done(match[1]); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
    });
    const origin = 'http://127.0.0.1:' + port;
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const desktop = {width: 1440, height: 960};
    const page = await browser.newPage({viewport: desktop});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.context().route('**/*', route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === origin && request.method() === 'GET' && !url.search && !request.postData())
        return route.continue();
      errors.push(request.method() + ' ' + request.url());
      return route.abort();
    });
    const at = selector => page.locator('#studio-ui').locator(selector);
    const click = action => at('[data-act="' + action + '"]:visible').first().click();
    const text = () => at('main').innerText();
    const fits = async () => {
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'Horizontal overflow at ' + page.viewportSize().width);
    };
    const example = name => join(project, 'examples', name);
    const input = name => page.locator('#analysis-form input[name="' + name + '"]');
    const select = (selector, value) => at(selector).selectOption(value);
    const hour = h => '2025-01-10T' + h + ':00:00';
    const product = 'DEMO <REGISTERED>';
    const row = name => at('main table').first().locator('tbody tr').filter({hasText: name}).locator('td').allTextContents();
    async function analyze(captures, files, settings) {
      await click('import');
      await click('raw');
      await page.locator('#smf-files').setInputFiles(captures);
      for (const name of ['model', 'mapping', 'workload_job_map', 'contract_config', 'budget', 'contract_product_costs'])
        await input(name).setInputFiles(files[name] || []);
      const pricing = page.locator('#pricing-details');
      if (!await pricing.evaluate(details => details.open)) await pricing.locator('summary').click();
      for (const name of ['workload_rollup', 'job_windows', 'show_prices'])
        await input(name).setChecked(settings.includes(name));
      await page.locator('#run-analysis').click();
      await page.locator('#source-name').filter({hasText: basename(captures[0])}).waitFor({timeout: 90000});
      await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
      await at('#bar').filter({hasText: 'Local report'}).waitFor();
      await fits();
    }
    async function usageOnly() {
      await click('nav:reports');
      const [download] = await Promise.all([page.waitForEvent('download'), click('hourCSV')]);
      const csv = readFileSync(await download.path(), 'utf8');
      assert.match(csv, /2025-01-10T11:00:00/);
      assert.doesNotMatch(csv, /CROSSJOB|JOB00003|STC00002|BATCH|DEMO-DB|DEMO-OS|75 DEMO|80 DEMO|charge|contract/i);
    }
    await page.goto(origin + '/');
    await analyze([file('workload-peak-jobs.rdw')], {
      model: file('config.json'), mapping: file('map.csv'), workload_job_map: file('workload-job-map.csv')
    }, ['workload_rollup', 'job_windows']);
    assert.match(await text(), /Hourly WLM · Available.*Job\/STC windows · Available.*Contract · Missing/);
    assert.match(await text(), /Partial month · 8 of 744 hours/);
    await click('nav:workloads');
    await select('#scope', {label: product});
    await select('#hour', hour(11));
    assert.deepEqual(await row('BATCH'), ['BATCH', '800', 'DEMOA1', '2025-01-10 09:00', 'PLEX', 'POLICY', 'Measured']);
    await click('nav:jobs');
    assert.equal(await at('#hour').inputValue(), hour(11));
    assert.match(await text(), /2025-01-10 08:00 to 2025-01-10 12:00 exclusive/);
    assert.deepEqual(await row('CROSSJOB'), ['CROSSJOB', '60', '20', 'JOB00003', 'DM01', hour('08'), 'PLEX / POLICY / BATCH']);
    assert.equal((await row('NOCLASS')).at(-1), '—');
    // The crossing job is split at 11:00 and its duplicate record is counted once.
    await at('main details summary').click();
    const crossing = at('main details tbody tr').filter({hasText: 'CROSSJOB'});
    assert.deepEqual((await crossing.locator('td').allTextContents()).slice(-2), ['30 / 10', '60 / 20']);
    await select('#jobFilter', 'STC');
    assert.deepEqual((await row('ONLINE01')).slice(0, 4), ['ONLINE01', '400', '0', 'STC00002']);
    assert.deepEqual(await row('CROSSJOB'), []);
    await select('#jobFilter', 'JOB');
    assert.deepEqual(await row('ONLINE01'), []);
    assert.equal((await row('CROSSJOB'))[1], '60');
    await select('#jobFilter', 'all');

    // A measured zero, an unavailable hour and an unprepared job window are different outcomes.
    await click('nav:workloads');
    await select('#hour', hour(14));
    assert.deepEqual(await row('BATCH'), ['BATCH', '0', 'DEMOA2', '2025-01-10 12:00', 'PLEX', 'POLICY', 'Measured']);
    await select('#scope', {label: 'B-ONLY'});
    await select('#hour', hour(13));
    const gap = await row('DEMOA2');
    assert.deepEqual(gap.slice(0, 4), ['—', '—', 'DEMOA2', '2025-01-10 11:00']);
    assert.match(gap.at(-1), /roster changed/);
    await click('nav:jobs');
    assert.match(await text(), /No window for this selection/);
    assert.doesNotMatch(await text(), /CROSSJOB/);
    await at('main [data-act^="jobWindow:"]').filter({hasText: product}).click();
    assert.equal(await at('#hour').inputValue(), hour(11));
    assert.equal((await row('CROSSJOB'))[1], '60');
    await page.setViewportSize({width: 390, height: 844});
    await fits();
    await page.setViewportSize(desktop);
    await usageOnly();

    await analyze([example('synthetic70.rdw'), example('evidence89.rdw')], {
      model: example('mvm-model.json'), mapping: example('synthetic70-map.csv'),
      contract_config: join(project, 'samples/demo-contract.json'), budget: join(project, 'samples/demo-budget.csv'),
      contract_product_costs: example('demo-contract-product-costs.csv')
    }, ['show_prices']);
    assert.match(await text(), /Hourly WLM · Missing.*Job\/STC windows · Missing.*Contract · Available.*Product charges · Available/);
    assert.match(await text(), /Partial month · 4 of 744 hours/);
    await click('nav:jobs');
    assert.doesNotMatch(await text(), /CROSSJOB|STC00002/);
    await click('nav:costs');
    assert.equal(await at('#evidenceBilling').inputValue(), '2025-01');
    assert.match(await text(), /Charge status\s+Actual\s+Charge\s+75 DEMO/);
    assert.match(await text(), /reconciled\s+Known itemized subtotal\s+75 DEMO\s+Unallocated residual\s+0 DEMO/);
    assert.deepEqual(await row('DEMO-DB'), ['DEMO-DB', 'Actual', '50 DEMO', 'reported']);
    assert.deepEqual(await row('DEMO-OS'), ['DEMO-OS', 'Actual', '25 DEMO', 'reported']);
    await select('#evidenceBilling', '2025-04');
    assert.equal(await at('#month').inputValue(), '2025-01');
    assert.match(await text(), /Charge status\s+Supplied projection\s+Charge\s+80 DEMO/);
    assert.match(await text(), /partial\s+Known itemized subtotal\s+60 DEMO\s+Unallocated residual\s+20 DEMO/);
    assert.deepEqual(await row('DEMO-OS'), ['DEMO-OS', 'Unavailable', 'Unavailable', 'not itemized']);
    await select('#cpc', 'CPC-B');
    assert.equal(await at('#evidenceBilling').inputValue(), '2025-04');
    assert.deepEqual(await row('DEMO-DB'), ['DEMO-DB', 'Supplied projection', '60 DEMO', 'reported']);
    await select('#evidenceBilling', '2025-02');
    assert.deepEqual(await row('DEMO-OS'), ['DEMO-OS', 'Actual', '0 DEMO', 'reported zero']);
    await select('#evidenceBilling', '2025-05');
    assert.deepEqual(await row('DEMO-OS'), ['DEMO-OS', 'Supplied projection', 'Unavailable', 'unknown amount']);
    await page.setViewportSize({width: 390, height: 844});
    await fits();
    await page.setViewportSize(desktop);
    await usageOnly();
    assert.deepEqual(errors, []);
    console.log('Fresh Studio analysis verified hourly WLM, Job/STC windows, independent billing months and local usage-only exports.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
