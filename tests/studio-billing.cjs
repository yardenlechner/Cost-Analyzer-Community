/* Verify the independent contract views through Studio’s hosted ZIP entry point. */
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {mkdtempSync, writeFileSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const root = mkdtempSync(join(tmpdir(), 'studio-billing-'));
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
    run('cost_analyzer.py', 'examples/synthetic70.rdw', 'examples/evidence89.rdw', '--model', 'examples/mvm-model.json',
      '--map', 'examples/synthetic70-map.csv', '--contract', 'samples/demo-contract.json', '--budget', 'samples/demo-budget.csv',
      '--contract-product-costs', 'examples/demo-contract-product-costs.csv', '--show-prices', '--out', file('billing.zip'));
    const credits = readFileSync(join(project, 'examples/demo-contract-product-costs.csv'), 'utf8')
      .replace('2025-02,DEMO-OS,DEMO,actual,0', '2025-02,DEMO-OS,DEMO,actual,-5');
    writeFileSync(file('credits.csv'), credits);
    run('cost_analyzer.py', 'examples/synthetic70.rdw', 'examples/evidence89.rdw', '--model', 'examples/mvm-model.json',
      '--map', 'examples/synthetic70-map.csv', '--contract', 'samples/demo-contract.json', '--budget', 'samples/demo-budget.csv',
      '--contract-product-costs', file('credits.csv'), '--show-prices', '--out', file('credits.zip'));
    const budget = readFileSync(join(project, 'samples/demo-budget.csv'), 'utf8')
      .replace('2025-01,75,75', '2025-01,75,9007199254740993.01')
      .replace('2025-02,75,75', '2025-02,75,0.02')
      .replace('2025-03,75,75', '2025-03,75,');
    writeFileSync(file('gap.csv'), budget);
    run('cost_analyzer.py', 'examples/synthetic70.rdw', 'examples/evidence89.rdw', '--model', 'examples/mvm-model.json',
      '--map', 'examples/synthetic70-map.csv', '--contract', 'samples/demo-contract.json', '--budget', file('gap.csv'),
      '--show-prices', '--out', file('gap.zip'));
    await page.goto(origin + '/');
    const open = async (name, activity = false, billing = false) => {
      await click('import');
      assert.equal(await at('#includeBilling').isChecked(), false);
      assert.equal(await at('#includeActivity').isChecked(), false);
      if (activity) await at('#includeActivity').check();
      if (billing) await at('#includeBilling').check();
      await at('#file').setInputFiles(file(name));
      await at('#box').waitFor({state: 'hidden', timeout: 10000});
      assert.ok((await text()).includes(name));
    };
    const select = (id, value) => at('#' + id).selectOption(value);
    const panel = at('#billing-analysis');
    const content = async () => (await panel.innerText()).replace(/\s+/g, ' ');
    const view = key => select('billingView', key);
    await open('billing.zip');
    await click('nav:costs');
    assert.equal(await panel.count(), 0);
    for (const viewport of [desktop, {width: 390, height: 844}]) {
      await open('billing.zip', false, true);
      await page.setViewportSize(viewport);
      await click('nav:costs');
      assert.equal(await panel.locator('.bill-month svg').count(), 12);
      assert.match(await content(), /2025-01 actual 75 \/ 75.*2025-04 projected 80 \/ 75/);
      await fits();
      await click('inspectBill:2025-04');
      assert.equal(await at('#evidenceBilling').inputValue(), '2025-04');
      assert.equal(await at('#month').inputValue(), '2025-01');
      assert.match(await text(), /partial.*60 DEMO.*20 DEMO/s);
      await view('running');
      assert.match(await content(), /Total charge 305 DEMO Budget 300 DEMO Variance .* 5 DEMO/);
      await select('billThrough', '2025-03');
      assert.match(await content(), /Actual \(3\) 225 DEMO.*Total charge 225 DEMO Budget 225 DEMO/);
      assert.equal(await at('#evidenceBilling').inputValue(), '2025-03');
      await fits();
      await view('period');
      assert.match(await content(), /225 DEMO.*720 DEMO.*945 DEMO.*900 DEMO.*45 DEMO/);
      await select('periodFrom', '2025-04');
      await select('periodTo', '2025-03');
      assert.match(await content(), /Invalid period/);
      await select('periodTo', '2025-06');
      assert.match(await content(), /Actual \(0\) 0 DEMO.*240 DEMO.*225 DEMO.*15 DEMO/);
      await fits();
      await view('changes');
      assert.match(await content(), /DEMO-DB.*50 · actual → 75 · actual.*\+25.*50%.*DEMO-OS.*25 · actual → 0 · actual.*-25.*100%/);
      await select('movementTo', '2025-03');
      await select('movementFrom', '2025-02');
      assert.match(await content(), /DEMO-OS.*0 · actual → -5 · actual credit.*-5.*No % · zero base/);
      await select('movementTo', '2025-05');
      await select('movementFrom', '2025-04');
      assert.match(await content(), /DEMO-DB.*\+20.*33.33%.*DEMO-OS.*Not itemized → Unknown · projected.*Unranked/);
      await fits();
      await view('issues');
      assert.equal(await panel.locator('[data-act^="inspectBill:"]').count(), 9);
      assert.match(await content(), /2025-04.*partial.*20 DEMO.*2025-05.*unknown components.*0 DEMO.*2025-06.*over itemized.*-1 DEMO.*2025-07.*missing itemization/);
      await fits();
      await click('inspectBill:2025-05');
      assert.equal(await at('#evidenceBilling').inputValue(), '2025-05');
      assert.match(await text(), /DEMO-OS.*unknown amount/s);
      await page.setViewportSize(desktop);
    }
    await open('credits.zip', false, true);
    await click('nav:costs');
    await view('changes');
    await select('movementTo', '2025-03');
    await select('movementFrom', '2025-02');
    assert.match(await content(), /DEMO-OS -5 · actual credit → -5 · actual credit 0 0%/);
    await open('gap.zip', false, true);
    await click('nav:costs');
    assert.equal(await panel.locator('#billingView option').count(), 3);
    await view('running');
    await select('billThrough', '2025-02');
    assert.match(await content(), /Total charge 9007199254740993.03 DEMO/);
    await select('billThrough', '2025-04');
    assert.match(await content(), /Incomplete period.*2025-03.*Total charge Unavailable Budget 300 DEMO Variance .* Unavailable/);
    await view('period');
    assert.match(await content(), /Incomplete period.*Total charge Unavailable Budget 900 DEMO/);
    await open('billing.zip');
    await click('nav:costs');
    assert.doesNotMatch(await text(), /9007199254740993|Production|DEMO-DB/);
    assert.deepEqual(errors, []);
    console.log('Studio billing passed hosted monthly, cumulative, period, movements, exceptions and privacy checks.');
  } finally {
    await browser?.close();
    server?.kill();
    rmSync(root, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
