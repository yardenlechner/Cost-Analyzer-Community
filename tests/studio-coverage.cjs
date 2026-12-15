/* Exercise coverage from the default Studio URL with fresh, saved and ZIP reports. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, rmSync, writeFileSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'studio-coverage-'));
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
    const fits = async () => {
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        'Horizontal overflow at ' + page.viewportSize().width);
    };
    const detail = () => at('#coverage-inspector').innerText();
    const count = (scope, month) => at('#coverage button[aria-label^="' + scope + ' · ' + month + '"]');
    const cell = (scope, month = '2024-02') => count(scope, month).click();
    const select = (id, text) => at('#' + id).selectOption({label: text});
    const open = async name => {
      await click('import');
      await at('#file').setInputFiles(file(name));
      await at('main').filter({hasText: name}).waitFor();
      await click('coverageToggle');
    };
    const example = name => join(project, 'examples', name);
    run('examples/make_late_input_demo.py', root);
    run('examples/make_usage_period_demo.py', root, '--mvm-audit');
    run('examples/make_base_tier_pricing_demo.py', root);
    const zip = (name, captures, model, ...extra) => run('cost_analyzer.py', ...captures, '--model', model,
      '--map', example('synthetic70-map.csv'), ...extra, '--out', file(name));
    zip('short.zip', ['synthetic70.rdw', 'evidence89.rdw'].map(example), example('evidence-model.json'));
    zip('audit.zip', ['usage-period70.rdw', 'usage-period89.rdw'].map(file), file('usage-period-model.json'));
    zip('tier.zip', [file('base-tier-monthly.rdw')], file('base-tier-monthly-model.json'),
      '--activity', file('base-tier-activity.csv'));
    await page.goto(origin + '/');
    await click('coverage');
    assert.equal(await at('#box-title').innerText(), 'Data coverage');
    await click('close');
    async function analyze(restored) {
      await click('import');
      await click('raw');
      const files = ['without-boundary-day.rdw'];
      if (restored) files.push('late-boundary-day.rdw');
      await page.locator('#smf-files').setInputFiles(files.map(file));
      for (const [field, suffix] of Object.entries({model:'model.json', mapping:'map.csv', activity:'activity.csv'}))
        await page.locator('#analysis-form [name=' + field + ']').setInputFiles(file('contributors-' + suffix));
      await page.locator('#run-analysis').click();
      await page.locator('#source-name').filter({hasText: files.join(' + ')}).waitFor({timeout: 180000});
      if (!restored) {
        await openTool(page, 'reports');
        const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#usage-download').click()]);
        await download.saveAs(file('coverage.json'));
      }
      await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
      await click('coverageToggle');
    }
    const whole = 'CPC-A · Whole CPC', demo = 'CPC-A · DEMO-PRODUCT', registered = 'CPC-A · DEMO-REGISTERED';
    const jan = '2024-01', feb = '2024-02';
    await analyze(false);
    for (const saved of [false, true]) {
      if (saved) await open('coverage.json');
      assert.equal(await count(whole, jan).innerText(), '732/744');
      assert.equal(await count(whole, feb).innerText(), '684/696');
      assert.match(await detail(), /Missing capacity · 2024-02-01 12:00 – 2024-02-02 11:00 · 24 h · 6 scopes/);
      assert.match(await detail(), /Missing CPC readings · .*ALPHA.*BETA.*SPARE/);
      await select('coverageScope', demo);
      await select('coveragePeriod', feb);
      await at('#coverageHour').selectOption('2024-02-02T04:00:00');
      for (const [direction, hour] of [[-1,'2024-02-01T11:00:00'],[1,'2024-02-02T12:00:00']]) {
        await click('coverageJump:' + direction);
        assert.equal(await at('#hour').inputValue(), hour);
        assert.equal(await at('#scope option:checked').innerText(), 'DEMO-PRODUCT');
        await click('coverageBack');
        assert.equal(await at('#coverageHour').inputValue(), '2024-02-02T04:00:00');
        assert.equal(await at('#coverageScope option:checked').innerText(), demo);
      }
    }
    await analyze(true);
    assert.match(await detail(), /No coverage gaps/);
    assert.equal(await count(whole, jan).innerText(), '744/744');
    assert.equal(await count(whole, feb).innerText(), '696/696');
    await cell(demo);
    assert.match(await detail(), /SPARE \(0 MSU\)/);
    await open('short.zip');
    assert.match(await detail(), /4\/744 observed[\s\S]*Outside model 740/);
    assert.equal(await at('[data-act="coverageJump:1"]').count(), 0);
    await cell(whole, '2025-01');
    await at('#coverageFilter').selectOption('Measured');
    assert.equal(await at('#coverageHour option').count(), 4);
    await open('audit.zip');
    await page.setViewportSize({width:360, height:780});
    await fits();
    assert.match(await detail(), /Missing capacity · 2024-02-01 21:00/);
    await at('#coverageIssue').selectOption('1');
    assert.match(await detail(), /Unresolved registration · 2024-02-01 22:00/);
    await cell(registered, jan);
    assert.match(await detail(), /Missing capacity 1 · Unresolved registration 1 · Outside model 740 · Partial EXCLUDE89 1/);
    await at('#coverageHour').selectOption('2024-02-01T22:00:00');
    assert.match(await detail(), /Affected LPARs unknown[\s\S]*SMF 89-1/);
    await at('#coverageHour').selectOption('2024-02-01T20:00:00');
    assert.match(await detail(), /MSU retained[\s\S]*Withheld DEMOA1/);
    await click('coverageJump:0');
    assert.equal(await at('#hour').inputValue(), '2024-02-01T20:00:00');
    await click('coverageBack');
    await fits();
    await open('tier.zip');
    await cell('CPC-A · EXCLUDED');
    assert.match(await detail(), /0\/696 observed[\s\S]*Fully excluded 696/);
    for (const [h, amount] of [[22,0],[23,11]]) {
      await at('#coverageHour').selectOption('2024-03-01T' + h + ':00:00');
      assert.match(await detail(), new RegExp('Withheld DEMOA1 \\(' + amount + ' MSU\\)'));
      assert.equal(await at('[data-act^="coverageJump"]').count(), 0);
    }
    await cell('CPC-A · INACTIVE');
    assert.match(await detail(), /696\/696 observed[\s\S]*Known inactive 696/);
    await cell('CPC-B · ACTIVE-ZERO');
    assert.match(await detail(), /696\/696 observed[\s\S]*Measured zero 696/);
    await fits();
    // The whole-CPC sentinel must never inherit the exclusions of a product named "null".
    const cpc = 'CPC-A', hour = '2024-02-01T00:00:00';
    writeFileSync(file('literal-null.json'), JSON.stringify({
      format: 'workbench-usage-v1', missing: [],
      hours: [{cpc, hour, complete: true, lpar_means: {L: 30}, product_means: {},
        active_product_lpars: {'null': ['L']}, product_exclusions: {'null': {
          status: 'excluded', eligible_lpars: [], withheld_active_lpars: ['L'], raw_product_msu: 30,
        }}}],
      monthly: [{usage: feb, usage_period: 'calendar', period_start: hour,
        period_end_exclusive: '2024-03-01T00:00:00', expected_hours: 696, rows: [
          {cpc, product: null, observed: 1, outside_model: 695, levels: [[30, [hour]]]},
          {cpc, product: 'null', observed: 0, excluded: 1, outside_model: 695, levels: []},
        ]}],
    }));
    await open('literal-null.json');
    await at('#coverageIssue').selectOption('1');
    assert.match(await detail(), /Fully excluded · 2024-02-01 00:00 · 1 h · 1 scope\b/);
    await cell(whole);
    await select('coverageFilter', 'Measured (1)');
    assert.match(await detail(), /30 MSU retained · Included L \(30 MSU\)/);
    assert.doesNotMatch(await detail(), /Withheld L/);
    await cell('CPC-A · null');
    await select('coverageFilter', 'Fully excluded (1)');
    assert.match(await detail(), /Withheld L \(30 MSU\)/);
    assert.doesNotMatch(await detail(), /Included L/);
    assert.deepEqual(errors, []);
    console.log('Studio coverage passed fresh and saved reports, ZIP, navigation, privacy and mobile.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
