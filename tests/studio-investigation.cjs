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
    const inspect = async (id, hour) => {
      await at('#' + id).selectOption(hour);
      assert.equal(await at('#hour').inputValue(), hour);
    };
    const options = id => at('#' + id + ' option').evaluateAll(items => items.map(o => o.value).filter(Boolean));
    await page.goto(origin + '/');
    await click('peak');
    await at('#day').selectOption('2025-01-01');
    await at('#range').selectOption('week');
    assert.match(await at('#comparison').innerText(), /Dec 25 · 14:00 · 2024/);

    await click('switch');
    await click('source:1');
    await click('peak');
    await at('#scope').selectOption({label: 'BENCH REGISTERED'});
    const jan = h => '2025-01-31T' + h + ':00:00';
    assert.deepEqual(await options('tied'), [jan(22), jan(23)]);
    assert.deepEqual(await options('second'), [jan(20), jan(21)]);
    assert.match(await at('#peak-guide').innerText(), /12,920 MSU[\s\S]*Gap · 34 MSU/);
    await at('#range').selectOption('week');
    assert.match(await at('#comparison').innerText(), /\+2,856 MSU[\s\S]*10,064 MSU on Jan 24 · 22:00/);
    assert.match(await at('#partlist').innerText(), /LP34\s+776 MSU\s+608 MSU\s+\+168/);
    await inspect('second', jan(21));
    assert.match(await at('#comparison').innerText(), /12,886 MSU/);
    assert.equal((await options('rise')).length, 371);
    await inspect('rise', jan(22));
    assert.equal(await at('#range').inputValue(), 'hour');
    assert.match(await at('#comparison').innerText(), /\+34 MSU/);
    await page.setViewportSize({width: 360, height: 780});
    await at('#hour-products summary').click();
    await fits();
    await page.setViewportSize(desktop);

    await click('import');
    await click('raw');
    const sample = name => join(project, 'examples', name);
    await page.locator('#smf-files').setInputFiles(['synthetic70.rdw', 'evidence89.rdw'].map(sample));
    await page.getByText('Framing and site inputs').click();
    for (const [field, name] of Object.entries({model: 'evidence-model.json', mapping: 'synthetic70-map.csv'}))
      await page.locator('input[name=' + field + ']').setInputFiles(sample(name));
    await page.locator('#run-analysis').click();
    await page.locator('#source-name').filter({hasText: 'synthetic70.rdw'}).waitFor({timeout: 90000});
    await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
    await click('peak');
    const h = t => '2025-01-10T' + t + ':00:00';
    assert.match(await text(), /4 of 744 hours[\s\S]*Partial/);
    assert.deepEqual(await options('second'), [h('09'), h(11)]);
    assert.deepEqual(await options('rise'), [h('09'), h(10)]);
    await inspect('rise', h(10));
    assert.match(await at('#comparison').innerText(), /\+10 MSU/);
    await at('#hour-products summary').click();
    const detail = await at('#hour-products').innerText();
    assert.match(detail, /CPC-A · 155 MSU/);
    assert.match(detail, /DEMO-DECLARED · Observed\s+DEMOA1 \(100\)\s+100 MSU/);
    assert.match(detail, /DEMO-REGISTERED · Observed\s+DEMOA1 \(100\), DEMOA2 \(55\)\s+155 MSU/);
    await at('#membership').selectOption('DEMOA2');
    const members = await at('#hour-members').innerText();
    assert.match(members, /DEMO-DECLARED · Outside this product scope\s+100 MSU/);
    assert.match(members, /DEMO-REGISTERED · Observed\s+DEMOA2 \(55\)\s+155 MSU/);
    assert.doesNotMatch(members, /DEMOA1/);
    await at('#hour-products button').filter({hasText: '155 MSU'}).click();
    assert.deepEqual(await options('rise'), [h(10), h('09')]);
    // A manual evidence choice must survive the route into optimization,
    // even if the previous scenario used a different LPAR.
    await at('#evidenceLpar').selectOption('1');
    for (const view of ['capacity', 'workloads', 'jobs', 'costs']) {
      if (view !== 'capacity') await at('main [data-act="nav:' + view + '"]').click();
      assert.match(await at('#evidenceLpar option:checked').innerText(), /DEMOA2/);
      await at('main [data-act="nav:scenarios"]').click();
      assert.equal(await at('#scenarioPart option:checked').innerText(), 'DEMOA2');
      await at('#scenarioPart').selectOption({label: 'DEMOA1'});
      await at('main [data-act="nav:capacity"]').click();
      assert.equal(await at('#hour').inputValue(), h(10));
    }
    await inspect('rise', h('09'));
    assert.match(await at('#comparison').innerText(), /\+15 MSU/);
    await at('#range').selectOption('week');
    assert.match(await at('#comparison').innerText(), /No comparison/);
    await at('main [data-act="nav:workloads"]').click();
    assert.match(await text(), /DEMO-REGISTERED/);
    await at('main [data-act="nav:scenarios"]').click();
    assert.match(await text(), /CPC-A · DEMO-REGISTERED · 2025-01-10 09:00/);
    await at('main [data-act="nav:capacity"]').click();
    assert.equal(await at('#hour').inputValue(), h('09'));
    assert.equal(await at('#scope option:checked').textContent(), 'DEMO-REGISTERED');
    assert.equal(await at('#cpc').inputValue(), 'CPC-A');
    // The saved report retains only the first level. Reconstruct the next one
    // exactly, without treating an unknown, a withheld value or a gap as zero.
    const cpc = 'EDGE';
    const edge = (hour, A, B = '0') => ({
      cpc, hour: h(hour), complete: true, lpar_means: {A, B},
      product_means: {P: A}, active_product_lpars: {P: ['A']},
    });
    const unknown = {...edge(10, '1'), product_means: {}, active_product_lpars: {}};
    const excluded = {...edge(11, '2'), product_means: {}, product_exclusions: {
      P: {status: 'excluded', eligible_lpars: [], withheld_active_lpars: ['A'], raw_product_msu: '2'},
    }};
    const partial = {...edge(12, '3', '1'), active_product_lpars: {P: ['A', 'B']}, product_exclusions: {
      P: {status: 'partial', eligible_lpars: ['A'], withheld_active_lpars: ['B'], raw_product_msu: '4'},
    }};
    const hours = [edge('08', '0.1', '0.2'), edge('09', '0.3'), unknown, excluded, partial,
      edge(14, '10'), {...edge(15, '11'), complete: false, lpar_means: {A: '11'},
        product_means: {}, active_product_lpars: {}}, edge(16, '12')];
    const report = {format: 'workbench-usage-v1', hours, missing: [], monthly: [{
      usage: '2025-01', usage_period: 'calendar', period_start: '2025-01-01T00:00:00',
      period_end_exclusive: '2025-02-01T00:00:00', expected_hours: 744,
      rows: [null, 'P'].map(product => ({cpc, product, observed: product ? 5 : 7,
        excluded: product ? 1 : 0, outside_model: 744 - hours.length, levels: [['12', [h(16)]]]})),
    }]};
    await click('import');
    await at('#file').setInputFiles({name: 'edge.json', mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(report))});
    await at('main').filter({hasText: 'edge.json'}).waitFor();
    await click('peak');
    assert.deepEqual(await options('rise'), [h(12), h(11), h(10)]);
    for (const [hour, expected] of [[10, /Unresolved product activity/], [11, /Excluded by model/],
      [12, /Partially excluded by EXCLUDE89[\s\S]*Withheld B \(1 MSU\)/]]) {
      await inspect('hour', h(hour));
      await at('#hour-products summary').click();
      assert.match(await at('#hour-products').innerText(), expected);
      await at('#membership').selectOption('B');
      if (hour === 12) {
        assert.match(await at('#hour-members').innerText(), /Excluded by EXCLUDE89.*Withheld B \(1 MSU\)\s+3 MSU/s);
        assert.equal(await at('#hour-members button').innerText(), '3 MSU');
      } else {
        assert.equal(await at('#hour-members button').count(), 0);
      }
    }
    await at('#scope').selectOption({label: 'P'});
    assert.deepEqual(await options('second'), [h(14)]);
    assert.deepEqual(await options('rise'), [h('09')]);
    await inspect('rise', h('09'));
    assert.match(await at('#comparison').innerText(), /\+0\.2 MSU/);
    assert.deepEqual(errors, []);
    console.log('Studio investigation passed peak ties, exact increases, product overlap, week and navigation.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
