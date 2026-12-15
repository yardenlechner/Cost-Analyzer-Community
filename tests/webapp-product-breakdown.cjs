/* Browser acceptance through the hosted build's standard Overview and upload form. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const example = file => join(project, 'examples', file);
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const root = mkdtempSync(join(tmpdir(), 'site-product-breakdown-'));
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
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const cells = product => page.locator('#product-breakdown tr')
      .filter({has: page.getByRole('button', {name: product, exact: true})}).locator('td').allTextContents();
    const focused = id => page.locator(id).evaluate(element => element === document.activeElement);

    await page.goto(`http://127.0.0.1:${port}/#products`);
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    assert.equal(await focused('#products-title'), true);
    assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T10:00:00');
    assert.deepEqual(await cells('DEMO-REGISTERED'), ['DEMO-REGISTERED', '155', '155', 'Observed']);
    assert.deepEqual(await cells('DEMO-DECLARED'), ['DEMO-DECLARED', '100', '100', 'Observed']);
    assert.ok(await page.locator('#product-breakdown').evaluate(element => element.scrollWidth <= element.clientWidth));
    await page.locator('#hour').selectOption('2025-01-10T09:00:00');
    await page.getByRole('button', {name: 'DEMO-DECLARED', exact: true}).focus();
    await page.keyboard.press('Enter');
    assert.equal(await focused('#contributors-title'), true);
    assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T09:00:00');
    assert.match(await page.locator('#contributor-time').innerText(), /CPC-A · DEMO-DECLARED/);
    assert.match(await page.locator('#contributors').innerText(), /DEMOA1\s+85 MSU/);
    assert.doesNotMatch(await page.locator('#contributors').innerText(), /DEMOA2/);

    await page.locator('#daily-panel summary').press('Enter');
    const firstDay = page.locator('#daily-table tbody tr').first();
    await firstDay.waitFor();
    assert.deepEqual((await firstDay.locator('td').allTextContents()).slice(0, 3), ['2025-01-01', '0 / 24', '—']);
    assert.equal(await firstDay.locator('select').count(), 0);
    const demoDay = page.locator('#daily-table tr').filter({hasText: '2025-01-10'});
    assert.deepEqual((await demoDay.locator('td').allTextContents()).slice(0, 3), ['2025-01-10', '4 / 24', '100']);
    await demoDay.locator('select').press('Home');
    assert.equal(await focused('#contributors-title'), true);
    assert.equal(await page.locator('#hour').inputValue(), '2025-01-10T10:00:00');

    await page.locator('#product-finder summary').press('Enter');
    const query = page.locator('#product-query');
    await page.locator('#lpar').selectOption('DEMOA1');
    const selection = () => page.evaluate(() => ['month', 'cpc', 'scope', 'lpar', 'hour'].map(id =>
      document.getElementById(id).selectedOptions[0].label));
    const before = await selection();
    await query.fill('unknown product');
    assert.match(await page.locator('#product-matches').innerText(), /No matching products/);
    assert.deepEqual(await selection(), before);
    await query.fill(' registered ');
    assert.deepEqual(await page.locator('#product-matches tbody td').allTextContents(), [
      'DEMO-REGISTERED', 'CPC-A', '155', '2025-01-10 10:00', '4 / 744',
      'DEMO-REGISTERED', 'CPC-B', '85', '2025-01-10 08:00', '4 / 744'
    ]);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    for (const [cpc, hour] of [['CPC-B', '08'], ['CPC-A', '10']]) {
      await page.getByRole('button', {name: 'Inspect DEMO-REGISTERED peak on ' + cpc}).press('Enter');
      assert.equal(await focused('#contributors-title'), true);
      assert.deepEqual(await selection(), ['January 2025', cpc, 'DEMO-REGISTERED', 'All LPARs in this scope', '2025-01-10 ' + hour + ':00']);
    }
    await page.getByRole('button', {name: /View product costs/}).click();
    assert.equal(await focused('#product-cost-title'), true);
    assert.match(await page.locator('#product-cost-note').innerText(), /January 2025 · CPC-A.*mvm-model\.json/);
    assert.match(await page.locator('#product-cost-table').innerText(), /Withheld for modeled MVM/);
    await page.getByRole('button', {name: /View supplied billing by product/}).click();
    assert.equal(await focused('#itemized-cost-title'), true);
    assert.match(await page.locator('#itemized-cost-table').innerText(), /DEMO-DB\s+Supplied actual\s+50 DEMO.*DEMO-OS\s+Supplied actual\s+25 DEMO/s);
    await page.locator('#billing-month-products').selectOption('2025-05');
    assert.match(await page.locator('#itemized-cost-table').innerText(), /DEMO-OS\s+Supplied projection\s+—\s+Unknown amount/);
    assert.match(await page.locator('#itemized-control-note').innerText(), /Some submitted amounts are unknown.*Residual 0 DEMO/);
    await page.locator('#billing-month-products').selectOption('2025-06');
    assert.match(await page.locator('#itemized-control-note').innerText(), /Known subtotal exceeds control.*Residual -1 DEMO/);
    await page.getByRole('button', {name: 'Back to products'}).click();
    assert.equal(await focused('#products-title'), true);
    assert.ok(page.url().endsWith('/#products'));

    const chooseFiles = async files => {
      await openTool(page, 'analyze');
      await page.locator('#smf-files').setInputFiles(files);
    };
    const submit = () => page.getByRole('button', {name: 'Analyze in browser'}).click();
    const setModel = async (model, mapping = example('synthetic70-map.csv')) => {
      const input = page.locator('input[name="model"]');
      if (!await input.isVisible()) await page.getByText('Framing and site inputs').click();
      await input.setInputFiles(model);
      await page.locator('input[name="mapping"]').setInputFiles(mapping);
    };

    await chooseFiles([example('synthetic70.rdw'), example('evidence89.rdw')]);
    await submit();
    await wait(page, '#registration-table', 'DEMOAPP');
    assert.deepEqual(await page.locator('#registration-table tbody td').allTextContents(), ['DEMOAPP', 'DEMO', 'DM000001', '8', 'DM01, DM02, DM03']);
    assert.match(await page.locator('#registration-note').innerText(), /not measured MSU/);
    assert.equal(await page.locator('#product-breakdown').textContent(), '');
    await page.getByRole('button', {name: 'Add a site model'}).click();
    assert.ok(await page.locator('#configuration-title').isVisible());
    assert.equal(await focused('input[name="model"]'), true);
    assert.ok(await page.locator('#inspect-rmf').isHidden());
    await openTool(page, 'analyze');
    assert.ok(await page.locator('#analyze-title').isVisible());
    assert.match(await page.locator('#file-list').innerText(), /synthetic70\.rdw.*evidence89\.rdw/s);

    // Counting or clearing preflight evidence must preserve the open quick report.
    const registered = await page.locator('#registration-table').textContent();
    await page.locator('#inspect-rmf').check();
    await page.locator('#scan-rdw').click();
    await wait(page, '#scan-registration-table', 'DM01SYS');
    assert.equal(await page.locator('#registration-table').textContent(), registered);
    await page.locator('#inspect-rmf').uncheck();
    assert.equal(await page.locator('#scan-registration-table').textContent(), '');
    assert.equal(await page.locator('#registration-table').textContent(), registered);

    const onlyEmpty = join(root, 'empty89.rdw');
    run('-c', 'import sys; from pathlib import Path; from make_demo import START; from examples.make_evidence import record; Path(sys.argv[1]).write_bytes(record("DM01", START, False))', onlyEmpty);
    await chooseFiles(onlyEmpty);
    await submit();
    await wait(page, '#registration-note', 'No registered product entries were decoded');
    assert.equal(await page.locator('#registration-table').textContent(), '');
    await chooseFiles(example('synthetic70.rdw'));
    await submit();
    await wait(page, '#registration-note', 'No SMF 89-1 records were found');

    run('examples/make_usage_period_demo.py', root);
    await chooseFiles([join(root, 'usage-period70.rdw'), join(root, 'usage-period89.rdw')]);
    await setModel(join(root, 'usage-period-model.json'));
    await submit();
    await wait(page, '#product-breakdown', 'DEMO-REGISTERED');
    assert.deepEqual(await cells('DEMO-REGISTERED'), ['DEMO-REGISTERED', '50', '250', 'Partially excluded by EXCLUDE89']);
    const inspectA1 = async status => {
      await page.locator('#contributors').getByRole('button', {name: 'Products for DEMOA1'}).click();
      const row = page.locator('#lpar-products tbody tr').filter({hasText: 'DEMO-REGISTERED'});
      assert.deepEqual(await row.locator('td').allTextContents(), ['DEMO-REGISTERED', '—', status]);
    };
    await inspectA1('Excluded by EXCLUDE89');
    assert.deepEqual(await cells('DEMO-DECLARED'), ['DEMO-DECLARED', '200', '200', 'Observed']);
    await page.locator('#hour').selectOption('2024-02-01T21:00:00');
    assert.deepEqual(await cells('DEMO-REGISTERED'), ['DEMO-REGISTERED', '—', '—', 'Missing capacity']);
    await inspectA1('Missing capacity');
    await page.locator('#hour').selectOption('2024-02-01T22:00:00');
    assert.deepEqual(await cells('DEMO-REGISTERED'), ['DEMO-REGISTERED', '—', '—', 'Unresolved product activity']);
    await inspectA1('Unresolved product activity');
    await page.locator('#month').selectOption('2024-02');
    await page.locator('#hour').selectOption('2024-02-02T01:00:00');
    assert.deepEqual(await cells('DEMO-REGISTERED'), ['DEMO-REGISTERED', '—', '200', 'Excluded by model']);
    await inspectA1('Excluded by model');
    await page.getByRole('button', {name: /View product costs/}).click();
    assert.match(await page.locator('#product-cost-note').innerText(), /February 2024 · CPC-A.*usage-period-model\.json/);
    assert.match(await page.locator('#product-cost-table').innerText(), /Amounts hidden/);
    assert.match(await page.locator('#itemized-cost-note').innerText(), /No visible product billing details/);

    run('examples/make_monthly_locale_demo.py', root);
    await chooseFiles([join(root, 'monthly-locale.rdw'), join(root, 'monthly-locale89.rdw')]);
    await setModel(join(root, 'monthly-locale-model.json'));
    if (!await page.locator('#pricing-details').evaluate(el => el.open))
      await page.getByText('Optional cost inputs and analysis settings').click();
    await page.getByLabel('Include cost amounts in the analysis').check();
    await submit();
    await wait(page, '#product-breakdown', 'FIXED');
    await page.locator('#month').selectOption('2024-02');
    assert.deepEqual(await cells('FIXED'), ['FIXED', '100.75', '100.75', 'Observed']);
    await page.getByRole('button', {name: /View product costs/}).click();
    assert.match(await page.locator('#product-cost-table').innerText(), /9007199254740993\.125 DEMO\s+Modeled estimate/);

    await chooseFiles(example('synthetic70.rdw'));
    await setModel(example('raw-model.json'));
    await submit();
    await wait(page, '#product-breakdown', 'No products are configured');
    assert.equal(await page.locator('#product-breakdown button').count(), 0);
    assert.deepEqual(errors, []);
    console.log('Hosted Overview product breakdown, billing provenance, raw SMF registrations, and modeled upload gap/price cases passed.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
