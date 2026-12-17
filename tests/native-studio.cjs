/* Exercise the source launcher, signed-in Studio and native Python through Chromium. */
const openTool = require('./studio-navigation.cjs');
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {createHash} = require('node:crypto');
const {mkdtempSync, readFileSync, rmSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {chromium} = require('playwright');

const project = resolve(__dirname, '..');
const python = process.env.COST_ANALYZER_TEST_PYTHON || 'python3';
const run = (...args) => execFileSync(python, args, {cwd: project});
const example = name => join(project, 'examples', name);
const captures = ['synthetic70.rdw', 'evidence89.rdw'].map(example);
const model = example('mvm-model.json'), mapping = example('synthetic70-map.csv');

function checkCounts({records_read, intervals, registrations}) {
  assert.deepEqual([records_read, intervals, registrations], [60, 48, 12]);
}

// ZIP timestamps and compression may differ. Compare every member's original bytes.
function contents(path) {
  return JSON.parse(run('-c', `
import hashlib, json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as archive:
    print(json.dumps(sorted((entry.filename, hashlib.sha256(archive.read(entry)).hexdigest())
                            for entry in archive.infolist())))
`, path));
}

(async () => {
  const trial = mkdtempSync(join(tmpdir(), 'native-studio-'));
  let browser, server;
  try {
    server = spawn(python, [join(project, 'start.py'), '--port', '0', '--no-browser'],
      {cwd: trial, stdio: ['ignore', 'pipe', 'inherit']});
    const [origin, code] = await new Promise((done, reject) => {
      let output = '';
      const timer = setTimeout(() => reject(new Error('Native launcher did not start')), 15000);
      server.stdout.on('data', bytes => {
        output += bytes;
        const match = output.match(/(http:\/\/127\.0\.0\.1:\d+)[\r\n]+Access code: (\S+)[\r\n]/);
        if (match) { clearTimeout(timer); done(match.slice(1)); }
      });
      server.on('error', error => { clearTimeout(timer); reject(error); });
      server.on('exit', status => { clearTimeout(timer); reject(new Error('Launcher exited: ' + status)); });
    });
    browser = await chromium.launch({executablePath: process.env.COST_ANALYZER_TEST_BROWSER,
      headless: true, args: ['--no-proxy-server']});
    const page = await browser.newPage({viewport: {width: 1440, height: 960}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.context().route('**/*', route => {
      const request = route.request(), url = new URL(request.url());
      const allowed = request.method() === 'GET' ||
        (request.method() === 'POST' && ['/login', '/api/run', '/logout'].includes(url.pathname));
      if (allowed && url.origin === origin && !url.search &&
          !/runtime-assets|pyodide|\.wasm|browser-workbench-worker/i.test(url.pathname)) return route.continue();
      errors.push(request.method() + ' ' + request.url());
      return route.abort();
    });
    async function execute(selector, expectedStatus = 200) {
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === origin + '/api/run' && r.request().method() === 'POST'),
        page.locator(selector).click()
      ]);
      assert.equal(response.status(), expectedStatus, selector + ' returned ' + response.status());
    }
    async function compareReport(name, ...options) {
      await openTool(page, 'reports');
      await page.frameLocator('#report-frame').getByRole('heading', {name: 'Capacity overview'}).waitFor();
      const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#zip-download').click()]);
      const actual = join(trial, name + '.zip'), expected = join(trial, 'cli.zip');
      await download.saveAs(actual);
      checkCounts(JSON.parse(run('cost_analyzer.py', ...captures, '--model', model, '--map', mapping,
        ...options, '--out', expected)));
      assert.deepEqual(contents(actual), contents(expected));
    }

    await page.goto(origin + '/');
    assert.equal(page.url(), origin + '/login');
    await page.getByLabel('Access code').fill(code);
    await page.getByRole('button', {name: 'Sign in'}).click();
    const studio = page.locator('#studio');
    await studio.locator('#rail [data-act="nav:validation"]').click();
    await execute('#validation-demo');
    await page.locator('#validation-result').waitFor();
    const metrics = JSON.parse(await page.locator('#validation-metrics pre').textContent());
    checkCounts(metrics);
    for (const [product, expected] of [[null, ['155', '107']], ['DEMO-REGISTERED', ['155', '85']]]) {
      assert.deepEqual(['CPC-A', 'CPC-B'].map(cpc =>
        metrics.peaks.find(p => p.cpc === cpc && p.product === product).peak_msu), expected);
    }
    const {checks} = JSON.parse(await page.locator('#validation-preview pre').textContent());
    const status = Object.fromEntries(checks.map(row => [row.code, row.status]));
    assert.equal(status.VALIDATION_RUN, 'PASS');
    assert.equal(status.MONTHLY_PEAKS, 'PASS');
    assert.equal(status.EXTERNAL_REFERENCE, 'NOT_TESTED');

    await page.locator('#rail .navbtn[data-act="nav:overview"]').click();
    assert.equal(await studio.locator('[data-act=raw]').count(), 0);
    await page.evaluate(() => { location.hash = 'analyze'; });
    await studio.locator('#history-pick').waitFor();
    assert.equal(await page.locator('#smf-files, #additional-captures').count(), 0);
    await studio.locator('#history-files').setInputFiles({
      name: 'sample.gz', mimeType: 'application/gzip', buffer: require('node:zlib').gzipSync(readFileSync(captures[0]))
    });
    await studio.locator('#rail [data-act="nav:configuration"]').click();
    await execute('#run-analysis');
    await page.locator('#quick').waitFor();
    await page.locator('#rail [data-act="nav:history"]').click();
    await studio.locator('#history-files').setInputFiles(captures);
    await studio.locator('#history-advanced summary').click();
    await studio.locator('#history-once').click();
    assert.equal(await page.locator('#run-analysis').innerText(), 'Analyze locally');
    assert.equal(await page.locator('#file-list li').count(), 2);
    await page.locator('#source-hashes summary').click();
    await execute('#hash-files');
    for (const file of captures) {
      const digest = createHash('sha256').update(readFileSync(file)).digest('hex');
      await page.locator('#hash-results').filter({hasText: digest}).waitFor();
    }
    await page.getByText('Framing and site inputs').click();
    await page.locator('input[name=mapping]').setInputFiles(mapping);
    const modelInput = page.locator('input[name=model]');
    await modelInput.setInputFiles({name: 'broken.json', mimeType: 'application/json', buffer: Buffer.from('{')});
    await execute('#run-analysis', 422);
    await page.locator('#run-progress.error').waitFor();
    assert.ok(await page.locator('#run-analysis').isEnabled());

    await modelInput.setInputFiles(model);
    await openTool(page, 'analyze');
    const siteFiles = () => page.locator('input[name=model], input[name=mapping]')
      .evaluateAll(inputs => inputs.map(input => input.files.length));
    assert.deepEqual(await siteFiles(), [1, 1]);
    await execute('#run-analysis');
    await page.locator('#source-name').filter({hasText: 'synthetic70.rdw + evidence89.rdw'}).waitFor();
    assert.equal(await page.locator('#source-detail').textContent(), 'Modeled analysis · Local Python on this device');
    await page.locator('#trace-panel summary').press('Enter');
    await page.selectOption('#lpar', 'DEMOA1');
    await page.selectOption('#hour', '2025-01-10T10:00:00');
    await execute('#trace-run');
    await page.locator('#trace-status').filter({hasText: 'Mean LAC 100 MSU'}).waitFor();
    assert.equal(await page.locator('#trace-records tbody tr').count(), 4);
    await page.selectOption('#lpar', '');
    for (const [cpc, whole, product] of [['CPC-A', 155, 155], ['CPC-B', 107, 85]]) {
      await page.locator('#cpc').selectOption(cpc);
      for (const [label, peak] of [['Whole CPC', whole], ['DEMO-REGISTERED', product]]) {
        await page.locator('#scope').selectOption({label});
        assert.match(await page.locator('#stats').innerText(), new RegExp('\\b' + peak + ' MSU'));
      }
    }
    await compareReport('import', '--label', 'synthetic70.rdw + evidence89.rdw');
    await openTool(page, 'analyze');
    const previous = await page.locator('#zip-download').getAttribute('href');
    await page.getByText('Check this workstation').click();
    await execute('#check-engine');
    await page.locator('#check-engine:enabled').waitFor();
    assert.match(await page.locator('#engine-status').innerText(), /Passed.*CPC-A 155 = 100 \+ 55 MSU.*CPC-B 85 MSU/);
    assert.equal(await page.locator('#zip-download').getAttribute('href'), previous);

    await execute('#demo-from-form');
    await page.locator('#source-name').filter({hasText: 'Synthetic demonstration'}).waitFor();
    await compareReport('demo', '--label', 'Synthetic demonstration', '--contract', join(project, 'samples/demo-contract.json'),
      '--budget', join(project, 'samples/demo-budget.csv'), '--contract-product-costs',
      example('demo-contract-product-costs.csv'), '--show-prices');
    await openTool(page, 'analyze');
    const [specialized] = await Promise.all([
      page.context().waitForEvent('page'),
      page.getByRole('link', {name: /Open the advanced model form/}).click()
    ]);
    specialized.on('pageerror', error => errors.push(error.message));
    await specialized.locator('.privacy').filter({hasText: 'Local Python'}).waitFor();
    assert.equal(await specialized.locator('#files').count(), 0);
    await specialized.locator('#results').waitFor();
    await specialized.locator('#advanced summary').first().click();
    await specialized.locator('#model').setInputFiles(model);
    await specialized.locator('#full-form input[name=mapping]').setInputFiles(mapping);
    await specialized.locator('[name=monthly_usage_efficiency]').check();
    await specialized.locator('#run-full').click();
    await specialized.locator('#full-links').waitFor();
    assert.ok(await specialized.locator('#full-links option[value="monthly-usage-efficiency.html"]').count());
    await specialized.close();
    await studio.locator('#rail [data-act="nav:history"]').click();
    await studio.locator('#history-files').setInputFiles(captures[0]);
    await studio.locator('#history-once').click();
    assert.deepEqual(await siteFiles(), [0, 0]);
    await page.getByRole('button', {name: 'Sign out'}).click();
    assert.equal(page.url(), origin + '/login');
    assert.deepEqual(errors, []);
    console.log('Native Studio validation, hashes, error recovery, import, trace, engine check, demo and specialized form passed with CLI ZIP parity and local requests only.');
  } finally {
    if (browser) await browser.close();
    if (server) server.kill('SIGINT');
    rmSync(trial, {recursive: true, force: true});
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
