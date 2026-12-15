/* Hosted Studio acceptance through the default URL and the real browser analyzer. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync} = require('node:fs');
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
    const detail = at('#machine-detail');
    const a = '2024-02-01T22:00:00', b = '2024-02-01T23:00:00';
    const c = '2024-02-02T00:00:00', d = '2024-03-01T23:00:00';
    async function load() {
      await page.goto(origin + '/');
      await click('import');
      await click('raw');
      await page.locator('#smf-files').setInputFiles(file('contributors-capture.rdw'));
      await page.getByText('Framing and site inputs').click();
      for (const [field, suffix] of Object.entries({model: 'model.json', mapping: 'map.csv', activity: 'activity.csv'}))
        await page.locator('input[name=' + field + ']').setInputFiles(file('contributors-' + suffix));
      await page.locator('#run-analysis').click();
      await page.locator('#source-name').filter({hasText: 'contributors-capture.rdw'}).waitFor({timeout: 90000});
      await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
      await trends();
      await at('#scope').selectOption({label: 'DEMO-PRODUCT'});
      await click('machines');
    }
    async function capacity(index, hour) {
      await at('[data-inspect="' + index + '"]').click();
      assert.equal(await at('#hour').inputValue(), hour);
      assert.equal(await at('#month').inputValue(), hour === a || hour === b ? '2024-01' : '2024-02');
      assert.equal(await at('#cpc').inputValue(), index ? 'CPC-B' : 'CPC-A');
      assert.equal(await at('#scope option:checked').innerText(), 'DEMO-PRODUCT');
      await at('main [data-act="nav:trends"]').filter({hasText:'Back to CPC comparison'}).click();
      assert.equal(await at('#machine-hour').inputValue(), hour);
      assert.equal(await at('#cpc').inputValue(), 'CPC-A');
      assert.equal(await at('#month').inputValue(), '2024-02');
      assert.equal(await at('#scope option:checked').innerText(), 'DEMO-PRODUCT');
      assert.equal(await at('#machine-order').inputValue(), 'pct');
    }

    await page.goto(origin + '/');
    await trends();
    await click('machines');
    assert.match(await rows.first().innerText(), /CPC-01[\s\S]*1,210 MSU[\s\S]*1,198 MSU[\s\S]*1,284 MSU/);
    await at('#machine-from').selectOption('2024-12');
    assert.doesNotMatch(await rows.first().innerText(), /1,210 MSU/);
    await click('machines');
    await at('[data-trend=metric]').waitFor();
    await load();
    assert.match(await rows.first().innerText(), /CPC-A[\s\S]*100 MSU[\s\S]*120 MSU[\s\S]*\+20 MSU\s+\+20%/);
    assert.match(await rows.last().innerText(), /CPC-B[\s\S]*90 MSU[\s\S]*99 MSU[\s\S]*\+9 MSU\s+\+10%/);
    await at('#machine-1').uncheck();
    assert.equal(await rows.count(), 1);
    await at('#machine-1').check();
    await at('#machine-order').selectOption('pct');
    await at('[data-peak="0:0"]').click();
    const ties = () => at('#machine-tie option').evaluateAll(list => list.map(o => o.value));
    assert.deepEqual(await ties(), [a,b]);
    assert.match(await detail.innerText(), /100 MSU · At peak[\s\S]*24 MSU · 66 MSU below 90 MSU peak/);
    await capacity(1, a);
    await at('#machine-tie').selectOption(b);
    assert.match(await detail.innerText(), /90 MSU · At peak/);
    await capacity(0, b);
    await page.setViewportSize({width:390,height:780});
    await at('[data-peak="0:1"]').click();
    await fits();
    assert.deepEqual(await ties(), [c,d]);
    assert.match(await detail.innerText(), /120 MSU · At peak[\s\S]*23 MSU · 76 MSU below 99 MSU peak/);
    await capacity(1,c);
    await at('#machine-tie').selectOption(d);
    assert.match(await detail.innerText(), /99 MSU · At peak/);
    await at('[data-peak="1:1"]').click();
    assert.deepEqual(await ties(), [d]);
    await capacity(0,d);
    assert.match(await detail.innerText(), /CPC-B · Feb 2024/);
    await fits();
    await page.setViewportSize(desktop);
    run('examples/make_monthly_peak_contributors_demo.py', root, '--variant', 'gap');
    await load();
    assert.match(await rows.first().innerText(), /CPC-B[\s\S]*\+9 MSU\s+\+10%/);
    assert.match(await rows.last().innerText(), /CPC-A[\s\S]*695\/696 hours · Partial[\s\S]*Withheld/);
    await at('[data-peak="1:1"]').click();
    await at('#machine-hour').selectOption(c);
    assert.match(await detail.innerText(), /No measured value/);
    assert.equal(await at('[data-inspect="0"]').count(), 0);
    assert.equal(await at('[data-inspect="1"]').count(), 1);
    // A zero baseline still supports an MSU change. The largest positive
    // percentage can belong to a smaller absolute increase.
    const report = {format: 'workbench-usage-v1', missing: [], hours: [], monthly: []};
    for (const [usage, end, expected, values] of [
      ['2024-01', '2024-02', 744, ['0', '50', '1']],
      ['2024-02', '2024-03', 696, ['10', '55', '2']],
    ]) {
      const start = usage + '-02T00:00:00';
      const times = Array.from({length: expected}, (_, h) =>
        new Date(Date.parse(start + 'Z') + h * 3600000).toISOString().slice(0, 19));
      const summary = values.map((peak, index) => {
        const cpc = 'CPC-' + index;
        for (const hour of times)
          report.hours.push({cpc, hour, complete: true, lpar_means: {LP: peak},
            product_means: {}, active_product_lpars: {}, product_exclusions: {}});
        return {cpc, product: null, observed: expected, outside_model: 0, levels: [[peak, times]]};
      });
      // Identical raw usage in both months. In February EXCLUDE89 withholds
      // Y on CPC-3 throughout and both partitions on CPC-4 at the first hour.
      for (const cpc of ['CPC-3', 'CPC-4']) {
        const partial = usage === '2024-02' && cpc === 'CPC-3';
        const excluded = usage === '2024-02' && cpc === 'CPC-4';
        const peak = partial ? '10' : '100';
        for (const hour of times) {
          const withheld = excluded && hour === times[0];
          report.hours.push({cpc, hour, complete: true, lpar_means: {X:'10', Y:'90'},
            active_product_lpars: {P:['X','Y']}, product_means: withheld ? {} : {P:peak},
            product_exclusions: withheld || partial ? {P: {status: withheld ? 'excluded' : 'partial',
              eligible_lpars: withheld ? [] : ['X'], withheld_active_lpars: withheld ? ['X','Y'] : ['Y'],
              raw_product_msu: '100'}} : {}});
        }
        summary.push({cpc, product: null, observed: expected, outside_model: 0, levels: [['100', times]]},
          {cpc, product: 'P', observed: expected - Number(excluded), excluded: Number(excluded), outside_model: 0,
            levels: [[peak, excluded ? times.slice(1) : times]]});
      }
      report.monthly.push({usage, usage_period: 'bmc', period_start: start, expected_hours: expected,
        period_end_exclusive: end + '-02T00:00:00', rows: summary});
    }
    await click('import');
    await at('#file').setInputFiles({name:'zero.json', mimeType:'application/json', buffer:Buffer.from(JSON.stringify(report))});
    await at('main').filter({hasText:'zero.json'}).waitFor();
    await trends();
    await click('machines');
    assert.match(await rows.first().innerText(), /CPC-0[\s\S]*\+10 MSU\s+Zero baseline/);
    await at('#machine-order').selectOption('pct');
    assert.match(await rows.first().innerText(), /CPC-2[\s\S]*\+1 MSU\s+\+100%/);
    assert.match(await rows.last().innerText(), /CPC-0[\s\S]*Zero baseline/);
    assert.doesNotMatch(await at('.tr-table').innerText(), /EXCLUDE89/);
    await at('#cpc').selectOption('CPC-3');
    await at('#scope').selectOption({label:'P'});
    const partial = rows.filter({hasText:'CPC-3'});
    assert.match(await partial.innerText(), /696\/696 hours\s+696 hours with partial EXCLUDE89 exclusions\s+−90 MSU\s+−90%/);
    assert.doesNotMatch(await partial.locator('td').nth(1).innerText(), /EXCLUDE89/);
    await at('[data-peak="3:1"]').click();
    assert.match(await detail.innerText(), /10 MSU · At peak · Partial exclusion · EXCLUDE89/);
    assert.match(await detail.innerText(), /Excluded by EXCLUDE89 · No measured value/);
    assert.equal(await at('[data-inspect="3"]').count(), 1);
    assert.equal(await at('[data-inspect="4"]').count(), 0);
    await at('#machine-hour').selectOption('2024-02-02T01:00:00');
    assert.doesNotMatch(await detail.innerText(), /Excluded by EXCLUDE89/);
    assert.equal(await at('[data-inspect="4"]').count(), 1);
    assert.deepEqual(errors, []);
    console.log('Studio CPC comparisons passed for complete and partial months, desktop and phone.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
