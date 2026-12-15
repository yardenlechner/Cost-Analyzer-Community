/* Hosted Studio acceptance through the default URL and the real browser analyzer. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'studio-test-'));
const file = name => join(root, name);

(async () => {
  let browser, server;
  try {
    const site = file('hosted');
    run('webapp/build.py', '--mode', 'hosted', '--out', site);
    run('examples/make_monthly_peak_contributors_demo.py', root);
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
    const trends = async () => {
      if (page.viewportSize().width === 390) await click('toggle');
      await at('#rail [data-act="nav:trends"]').click();
    };
    const rows = at('.tr-table tbody tr');
    const interval = date => at('.tr-table tr[data-start="' + date + 'T00:00:00"]');
    async function peaks(expected) {
      for (const [date, msu] of Object.entries(expected))
        assert.equal((await interval(date).locator('td').nth(1).innerText()).replaceAll(',', ''), String(msu), date);
    }

    await page.goto(origin + '/');
    await at('main h1').waitFor();
    assert.equal(await at('#cpc').inputValue(), 'CPC-01');
    assert.equal(await at('#month').inputValue(), '2025-01');
    assert.match(await text(), /1,284/);
    await fits();
    await click('nav:costs');
    assert.match(await text(), /12,297/);
    await click('costdriver:0');
    assert.match(await text(), /6,192 USD/);
    await click('nav:scenarios');
    await click('reduce:20');
    assert.equal(await at('#percent').innerText(), '20%');
    await click('nav:overview');

    const portfolio = {'2024-11-01': 1210, '2024-12-01': 1198, '2025-01-01': 1284};
    await trends();
    await fits();
    await peaks(portfolio);
    const january = interval('2025-01-01');
    const metric = at('[data-trend=metric]');
    await metric.selectOption('cost');
    assert.equal(await january.locator('td').nth(1).innerText(), '$183,519');
    assert.equal(await interval('2024-12-01').locator('td').nth(1).innerText(), '$171,222');
    await at('[data-trend=budget]').fill('180000');
    await at('[data-trend=budget]').press('Tab');
    assert.match(await january.innerText(), /\+\$3,519/);
    await metric.selectOption('peak');
    await at('#scope').selectOption({label: 'Db2 for z/OS'});
    await peaks({'2025-01-01': 933});
    await at('#scope').selectOption({label: 'Whole CPC'});
    await january.locator('[data-drill]').click();
    assert.equal(await rows.count(), 31);
    await interval('2025-01-23').locator('[data-drill]').click();
    assert.equal(await rows.count(), 24);
    assert.match(await rows.locator('td:nth-child(2)').nth(14).innerText(), /1,284/);
    await rows.nth(14).locator('[data-drill]').click();
    assert.equal(await at('#hour').inputValue(), '2025-01-23T14:00:00');
    await trends();
    assert.equal(await rows.count(), 24);
    await at('[data-trend-back]').click();
    assert.equal(await rows.count(), 31);
    await at('[data-trend-back]').click();
    await peaks(portfolio);
    await click('nav:overview');
    await page.setViewportSize({width: 390, height: 844});
    await fits();
    await trends();
    await fits();
    await peaks(portfolio);
    await page.setViewportSize(desktop);

    await click('switch');
    await click('source:2');
    await trends();
    await peaks({'2025-01-01': 155});
    assert.match(await january.innerText(), /4 \/ 744[\s\S]*Partial/);
    assert.equal(await interval('2024-12-01').locator('td').nth(1).innerText(), '—');

    // A second-day reporting month includes the first day of the next calendar month.
    await click('import');
    await click('raw');
    await page.locator('#smf-files').setInputFiles(file('contributors-capture.rdw'));
    await page.getByText('Framing and site inputs').click();
    for (const [field, suffix] of Object.entries({model: 'model.json', mapping: 'map.csv', activity: 'activity.csv'}))
      await page.locator('input[name=' + field + ']').setInputFiles(file('contributors-' + suffix));
    await page.locator('#run-analysis').click();
    await page.locator('#source-name').filter({hasText: 'contributors-capture.rdw'}).waitFor({timeout: 90000});
    await openTool(page, 'reports');
    const reports = {'#zip-download': 'report.zip', '#usage-download': 'copy.json'};
    for (const [selector, name] of Object.entries(reports)) {
      const [download] = await Promise.all([page.waitForEvent('download'), page.locator(selector).click()]);
      await download.saveAs(file(name));
    }
    await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
    async function checkLocal() {
      await at('#bar').filter({hasText: 'Local report'}).waitFor();
      assert.equal(await at('#month').inputValue(), '2024-02');
      assert.equal(await at('#cpc').inputValue(), 'CPC-A');
      assert.match(await text(), /DEMO-PRODUCT/);
      await click('nav:costs');
      assert.match(await text(), /No linked rate/);
      assert.doesNotMatch(await text(), /USD|Demo contract/);
      await trends();
      await peaks({'2024-01-02': 100, '2024-02-02': 120});
      assert.equal(await at('[data-trend=metric] option[value=cost]').count(), 0);
    }
    await checkLocal();
    // Drill into the first February hour. Both comparison hours belong to January.
    await at('#scope').selectOption({label: 'DEMO-PRODUCT'});
    for (const grain of ['month', 'day', 'hour']) {
      assert.equal(await at('[data-trend=grain]').inputValue(), grain);
      await interval('2024-02-02').locator('[data-drill]').click();
    }
    assert.equal(await at('#hour').inputValue(), '2024-02-02T00:00:00');
    await at('#range').selectOption('day');
    assert.match(await at('#comparison').innerText(), /\+109 MSU[\s\S]*vs 11 MSU on Feb 1 · 00:00/);
    await at('#range').selectOption('hour');
    assert.match(await at('#comparison').innerText(), /\+20 MSU[\s\S]*vs 100 MSU on Feb 1 · 23:00/);
    assert.match(await at('#partlist').innerText(), /BETA\s+80 MSU\s+40 MSU\s+\+40/);
    await click('switch');
    await click('source:0');
    assert.equal(await at('#cpc').inputValue(), 'CPC-01');
    await click('switch');
    await click('source:3');
    await checkLocal();

    // Reopen each locally generated report from an empty session.
    for (const name of Object.values(reports)) {
      await page.reload();
      await click('import');
      const [chooser] = await Promise.all([page.waitForEvent('filechooser'), click('choose')]);
      await chooser.setFiles(file(name));
      await checkLocal();
    }
    await click('import');
    await at('#file').setInputFiles({name: 'broken.json', mimeType: 'application/json', buffer: Buffer.from('{}')});
    await at('#importStatus').filter({hasText: /Cannot open/}).waitFor();
    await click('close');
    await click('nav:results');
    await page.locator('#source-name').filter({hasText: 'copy.json'}).waitFor();
    await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
    await click('nav:data');
    await click('forget');
    assert.equal(await at('[data-act="source:3"]').count(), 0);
    assert.doesNotMatch(await text(), /DEMO-PRODUCT|copy.json/);
    await click('nav:overview');
    const source = at('#bar .source');
    assert.doesNotMatch(await source.textContent(), /Local report|Local history/);
    assert.match(await source.innerText(), /No monthly data/);
    await page.setViewportSize({width: 390, height: 844});
    assert.match(await source.innerText(), /No data/);
    await page.setViewportSize(desktop);
    await click('nav:results');
    await page.locator('#empty-overview').waitFor();
    assert.match(await source.innerText(), /No analysis/);
    assert.equal(await page.locator('#month option').count(), 0);
    // Decimal sums 0.3 + 0 and 0.1 + 0.2 have equal peaks in the original report.
    // Both months have only two known hours, so percentage changes are unsupported.
    const cpc = '=A1;@X|+Y', product = ' -1,=2';
    const partial = {format: 'workbench-usage-v1', missing: [], hours: [], monthly: []};
    for (const [usage, end, expected, peak] of [['2024-01', '2024-02', 744, '0.2'], ['2024-02', '2024-03', 696, '0.3']]) {
      const times = ['00', '01'].map(h => usage + '-02T' + h + ':00:00');
      for (const [i, hour] of times.entries()) {
        // B remains active but is excluded from the product in the second February hour.
        const exclude = i === 1 && usage === '2024-02';
        const lpars = exclude ? {A: '0.1', B: '0.2'} : {A: peak, B: '0'};
        const product_exclusions = exclude ? {[product]: {status: 'partial', eligible_lpars: ['A'],
          withheld_active_lpars: ['B'], raw_product_msu: peak}} : {};
        partial.hours.push({cpc, hour, complete: true, lpar_means: lpars, product_means: {[product]: exclude ? '0.1' : peak},
          active_product_lpars: {[product]: ['A', 'B']}, product_exclusions});
      }
      partial.monthly.push({usage, usage_period: 'bmc', period_start: times[0],
        period_end_exclusive: end + '-02T00:00:00', expected_hours: expected,
        rows: [null, product].map(product => ({cpc, product, observed: 2, outside_model: expected - 2,
          levels: [[peak, product && usage === '2024-02' ? [times[0]] : times]]}))});
    }
    await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
    await click('import');
    await at('#file').setInputFiles({name: 'partial.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(partial))});
    await at('main').filter({hasText: 'partial.json'}).waitFor();
    assert.match(await text(), /Partial month/);
    for (const action of ['peak', 'average'])
      assert.doesNotMatch(await at('.kpi[data-act="' + action + '"]').innerText(), /%/);
    await click('peak');
    assert.equal(await at('#hour').inputValue(), '2024-02-02T00:00:00');
    assert.deepEqual(await at('#tied option').evaluateAll(options => options.map(o => o.value).filter(Boolean)),
      ['2024-02-02T00:00:00', '2024-02-02T01:00:00']);
    await at('#scope').selectOption('0');
    await at('#hour').selectOption('2024-02-02T01:00:00');
    await at('#range').selectOption('hour');
    assert.match(await at('#comparison').innerText(), /Partial exclusion/);
    const excluded = at('#partlist tbody tr').filter({hasText: /^B/});
    assert.equal(await excluded.locator('td').nth(1).innerText(), 'Excluded by model');
    await click('nav:reports');
    for (const action of ['hourCSV', 'productsCSV']) {
      const [download] = await Promise.all([page.waitForEvent('download'), click(action)]);
      const csv = readFileSync(await download.path(), 'utf8');
      assert.ok(csv.includes(String.raw`\u003dA1\u003b\u0040X\u007c\u002bY`));
      assert.ok(csv.includes(String.raw`\u0020-1\u002c\u003d2`));
      assert.doesNotMatch(csv, /[;|=+@\t]|0\.30000000000000004/);
      if (action === 'hourCSV') assert.match(csv, /"2024-02-02T01:00:00","0\.3","Observed","0\.1"/);
    }
    assert.deepEqual(errors, []);
    console.log('Studio passed desktop, mobile, trend drill-down, raw analysis, ZIP and JSON round trips.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
